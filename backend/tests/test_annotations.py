"""Annotation regression tests: synthetic images, temporary storage, no model loads.

Run with: python -m unittest discover -s backend/tests -v
"""

import asyncio
import copy
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api import routes
from core.annotations import AnnotationBusyError
from core.engines.base import GeneratedGlyph
from core.ocr import CharacterInfo
from core.pipeline import FontPipeline, TaskStatus
from core.preprocessor import normalize_glyph


def box(text="甲", x=2, y=3, w=20, h=30, confidence=0.8):
    return {"x": x, "y": y, "w": w, "h": h,
            "text": text, "confidence": confidence}


class AnnotationTestCase(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.pipeline = FontPipeline(Path(self.temporary.name))
        self.project = self.pipeline.create_project("annotations")
        self.project_id = self.project.id
        self.glyph_dir = self.pipeline.glyphs_dir / self.project_id
        self.upload_dir = self.pipeline.uploads_dir / self.project_id
        y, x = np.indices((100, 140))
        gray = ((x * 3 + y * 5) % 240 + 10).astype(np.uint8)
        self.image = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
        self.add_source("first.png")
        self.add_source("second.png", 255 - self.image)

    def add_source(self, filename, image=None):
        image = self.image if image is None else image
        self.assertTrue(cv2.imwrite(str(self.upload_dir / filename), image))
        self.project.uploaded_images.append(filename)

    def save(self, boxes, filename="first.png"):
        return self.pipeline.save_annotations(self.project_id, filename, boxes)

    def read(self, filename="first.png"):
        return self.pipeline.get_annotations(self.project_id, filename)

    def glyph_path(self, char):
        return self.glyph_dir / f"U+{ord(char):04X}.png"

    def snapshot(self):
        return {
            "annotations": copy.deepcopy(self.project.annotations),
            "recognized": self.project.recognized_chars,
            "sample_values": {
                char: (info.char, info.unicode_code, info.confidence,
                       info.source_image, info.bbox, info.image.copy())
                for char, info in self.project.recognized_chars.items()
            },
            "files": {path.name: path.read_bytes() for path in self.glyph_dir.iterdir()},
        }

    def assert_unchanged(self, previous):
        self.assertEqual(previous["annotations"], self.project.annotations)
        self.assertIs(previous["recognized"], self.project.recognized_chars)
        self.assertEqual(set(previous["sample_values"]), set(self.project.recognized_chars))
        for char, values in previous["sample_values"].items():
            info = self.project.recognized_chars[char]
            self.assertEqual(values[:5], (info.char, info.unicode_code, info.confidence,
                                         info.source_image, info.bbox))
            np.testing.assert_array_equal(values[5], info.image)
        self.assertEqual(previous["files"], {
            path.name: path.read_bytes() for path in self.glyph_dir.iterdir()
        })

    def seed_training_results(self):
        font = self.pipeline.fonts_dir / self.project_id / "old.ttf"
        font.write_bytes(b"previous font")
        checkpoint = self.pipeline.checkpoints_dir / self.project_id / "old.pth"
        checkpoint.write_bytes(b"previous checkpoint")
        training = self.pipeline.generated_dir / self.project_id / "training"
        training.mkdir(exist_ok=True)
        self.project.font_path = str(font)
        self.project.checkpoint_path = str(checkpoint)
        self.project.training_data_dir = str(training)
        self.project.reference_font_path = "previous-reference.ttf"
        self.project.generated_chars = {
            "甲": GeneratedGlyph("甲", ord("甲"), np.zeros((96, 96), np.uint8)),
        }
        self.project.status = TaskStatus.COMPLETED
        self.project.progress = 1.0
        self.project.message = "Font generated"
        return {key: getattr(self.project, key) for key in (
            "font_path", "checkpoint_path", "training_data_dir", "reference_font_path",
            "generated_chars", "status", "progress", "message",
        )}

    def assert_results_preserved(self, previous):
        for key, value in previous.items():
            if key == "generated_chars":
                self.assertIs(self.project.generated_chars, value)
            else:
                self.assertEqual(getattr(self.project, key), value, key)
        status = self.pipeline.get_project_status(self.project_id)
        self.assertTrue(status["font_ready"])
        self.assertTrue(status["checkpoint_ready"])
        self.assertEqual(status["generated_chars"], 1)

    def assert_results_invalidated(self):
        for key in ("font_path", "checkpoint_path", "training_data_dir", "reference_font_path"):
            self.assertIsNone(getattr(self.project, key), key)
        self.assertEqual(self.project.generated_chars, {})
        self.assertEqual(self.project.status, TaskStatus.PENDING)
        self.assertEqual(self.project.progress, 0.0)
        status = self.pipeline.get_project_status(self.project_id)
        self.assertFalse(status["font_ready"])
        self.assertFalse(status["checkpoint_ready"])
        self.assertEqual(status["generated_chars"], 0)

    def assert_sample(self, char, filename, expected_box):
        info = self.project.recognized_chars[char]
        self.assertIsInstance(info, CharacterInfo)
        self.assertEqual(info.char, char)
        self.assertEqual(info.unicode_code, ord(char))
        self.assertEqual(info.source_image, filename)
        bbox = tuple(expected_box[key] for key in ("x", "y", "w", "h"))
        self.assertEqual(info.bbox, bbox)
        original = cv2.imread(str(self.upload_dir / filename), cv2.IMREAD_GRAYSCALE)
        x, y, w, h = bbox
        expected = normalize_glyph(original[y:y + h, x:x + w])
        self.assertEqual(info.image.shape, (96, 96))
        np.testing.assert_array_equal(info.image, expected)
        np.testing.assert_array_equal(cv2.imread(str(self.glyph_path(char)), 0), expected)


class AnnotationStoreTests(AnnotationTestCase):
    def test_windows_sharing_error_retries_staged_publication(self):
        self.save([box()])
        real_replace = os.replace
        attempts = 0

        def delayed_publish(source, target):
            nonlocal attempts
            if Path(target) == self.glyph_dir:
                attempts += 1
                if attempts == 1:
                    error = PermissionError("Temporary directory sharing violation")
                    error.winerror = 5
                    raise error
            return real_replace(source, target)

        with patch("core.annotations.os.replace", side_effect=delayed_publish):
            self.save([box("乙")])
        self.assertEqual(attempts, 2)
        self.assertEqual(set(self.project.recognized_chars), {"乙"})
        self.assertTrue(self.glyph_path("乙").is_file())

    def test_new_change_move_delete_and_clear(self):
        self.assertEqual(self.read(), {
            "source_image": "first.png", "boxes": [], "recognized_chars": 0,
        })
        first = box()
        self.assertEqual(self.save([first])["recognized_chars"], 1)
        self.assert_sample("甲", "first.png", first)
        old_pixels = self.project.recognized_chars["甲"].image.copy()
        moved = box("乙", x=45, y=15, w=35, h=20, confidence=0.7)
        self.save([moved])
        self.assertNotIn("甲", self.project.recognized_chars)
        self.assertFalse(self.glyph_path("甲").exists())
        self.assert_sample("乙", "first.png", moved)
        self.assertFalse(np.array_equal(old_pixels, self.project.recognized_chars["乙"].image))
        self.save([moved, box("丙", x=90)])
        self.save([box("丙", x=90)])
        self.assertFalse(self.glyph_path("乙").exists())
        result = self.save([])
        self.assertEqual(result["boxes"], [])
        self.assertEqual(result["recognized_chars"], 0)
        self.assertEqual(self.project.recognized_chars, {})
        self.assertEqual(list(self.glyph_dir.glob("U+*.png")), [])
        self.assertEqual(json.loads((self.glyph_dir / "annotations.json").read_text()),
                         {"first.png": []})

    def test_stable_first_sample_and_fallback_across_images(self):
        second_boxes = [box("甲", x=60, confidence=0.99), box("乙", x=90)]
        self.save(second_boxes, "second.png")
        first_boxes = [box("甲", confidence=0.1), box("甲", x=40, confidence=1.0)]
        self.save(first_boxes)
        self.assertEqual(len(self.read()["boxes"]), 2)
        self.assert_sample("甲", "first.png", first_boxes[0])
        self.assert_sample("乙", "second.png", second_boxes[1])
        self.assertEqual(self.read("second.png")["boxes"], second_boxes)
        first_boxes[0]["text"] = "丙"
        self.save(first_boxes)
        self.assert_sample("甲", "first.png", first_boxes[1])
        self.save([])
        self.assert_sample("甲", "second.png", second_boxes[0])
        self.assertEqual(self.read("second.png")["boxes"], second_boxes)
        self.assertNotIn("丙", self.project.recognized_chars)
        self.save([], "second.png")
        self.assertEqual(self.project.recognized_chars, {})

    def test_empty_text_and_duplicates_round_trip_and_manifest_reload(self):
        boxes = [box(""), box("甲", x=40), box("甲", x=80), box("", y=60)]
        self.save(boxes)
        self.assertEqual(self.read()["boxes"], boxes)
        self.assertEqual(self.read()["recognized_chars"], 1)
        self.project.annotations = None
        self.assertEqual(self.read()["boxes"], boxes)
        self.assertIsNone(self.project.annotations)
        response = self.read()
        response["boxes"][0]["text"] = "乙"
        self.assertEqual(self.read()["boxes"], boxes)

    def test_legacy_samples_seed_only_their_source_boxes(self):
        info = CharacterInfo("甲", ord("甲"), np.zeros((96, 96), np.uint8),
                             0.9, "second.png", (2, 3, 20, 30))
        self.project.recognized_chars = {"甲": info}
        self.assertEqual(self.read()["boxes"], [])
        legacy_boxes = self.read("second.png")["boxes"]
        self.assertEqual(legacy_boxes, [box(confidence=0.9)])
        self.assertIsNone(self.project.annotations)
        self.save([box("乙")])
        self.assertEqual(self.read("second.png")["boxes"], legacy_boxes)
        self.assert_sample("甲", "second.png", legacy_boxes[0])

    def test_invalid_boxes_leave_all_state_unchanged(self):
        self.save([box()])
        invalid_changes = [
            {"x": -1}, {"y": -1}, {"w": 0}, {"h": -1},
            {"x": 140}, {"y": 100}, {"w": 139}, {"h": 100},
            {"x": 1.0}, {"x": True}, {"text": "甲乙"},
            {"text": " "}, {"text": "\t"}, {"text": "\u3000"}, {"text": None},
            {"text": "\ud800"},
            {"confidence": -0.1}, {"confidence": 1.1},
            {"confidence": float("nan")}, {"confidence": float("inf")},
            {"confidence": True}, {"confidence": "0.8"},
            {"confidence": 10 ** 500},
        ]
        for change in invalid_changes:
            with self.subTest(change=change):
                previous = self.snapshot()
                with self.assertRaises(ValueError):
                    self.save([box("乙"), dict(box(), **change)])
                self.assert_unchanged(previous)
        for invalid_boxes in (None, {}, [None], [{}]):
            with self.subTest(boxes=invalid_boxes):
                previous = self.snapshot()
                with self.assertRaises(ValueError):
                    self.save(invalid_boxes)
                self.assert_unchanged(previous)

    def test_only_project_uploaded_sources_are_allowed(self):
        self.save([box()])
        cv2.imwrite(str(self.upload_dir / "unlisted.png"), self.image)
        other = self.pipeline.create_project("other")
        cv2.imwrite(str(self.pipeline.uploads_dir / other.id / "other.png"), self.image)
        sources = ["unlisted.png", "other.png", "../first.png", "..\\first.png",
                   str(self.upload_dir / "first.png"), "C:\\outside.png", "", "missing.png"]
        for source in sources:
            with self.subTest(source=source):
                previous = self.snapshot()
                with self.assertRaises((ValueError, FileNotFoundError)):
                    self.save([box("乙")], source)
                with self.assertRaises((ValueError, FileNotFoundError)):
                    self.read(source)
                self.assert_unchanged(previous)
        self.project.uploaded_images.append("../first.png")
        with self.assertRaises(ValueError):
            self.save([], "../first.png")

    def test_symlink_outside_project_is_rejected(self):
        outside = Path(self.temporary.name) / "outside.png"
        cv2.imwrite(str(outside), self.image)
        link = self.upload_dir / "link.png"
        try:
            link.symlink_to(outside)
        except OSError as e:
            self.skipTest(f"Symlinks unavailable: {e}")
        self.project.uploaded_images.append(link.name)
        with self.assertRaises(ValueError):
            self.save([box()], link.name)

    def test_glyph_write_failure_preserves_data_and_files(self):
        self.save([box()])
        previous = self.snapshot()
        with patch("core.annotations.cv2.imencode", return_value=(False, None)):
            with self.assertRaises(OSError):
                self.save([box("乙")])
        self.assert_unchanged(previous)
        self.assertEqual([path.name for path in self.pipeline.glyphs_dir.iterdir()],
                         [self.project_id])

    def test_first_save_failure_does_not_initialize_partial_annotations(self):
        previous = self.snapshot()
        with patch("core.annotations.cv2.imencode", return_value=(False, None)):
            with self.assertRaises(OSError):
                self.save([box()])
        self.assert_unchanged(previous)
        self.assertIsNone(self.project.annotations)
        self.assertEqual(self.read()["boxes"], [])

    def test_boxes_may_touch_image_edges(self):
        boxes = [box("甲", x=0, y=0, w=140, h=100, confidence=0),
                 box("乙", x=139, y=99, w=1, h=1, confidence=1)]
        self.save(boxes)
        self.assert_sample("甲", "first.png", boxes[0])
        self.assert_sample("乙", "first.png", boxes[1])

    def test_manifest_write_failure_preserves_data_and_files(self):
        self.save([box()])
        previous = self.snapshot()
        with patch("core.annotations.json.dump", side_effect=OSError("manifest disk full")):
            with self.assertRaises(OSError):
                self.save([box("乙")])
        self.assert_unchanged(previous)

    def test_directory_commit_failure_rolls_back(self):
        self.save([box()])
        previous = self.snapshot()
        real_replace = os.replace

        def fail_new_directory(source, destination):
            if "-stage-" in Path(source).name and Path(destination) == self.glyph_dir:
                raise OSError("commit failed")
            return real_replace(source, destination)

        with patch("core.annotations.os.replace", side_effect=fail_new_directory):
            with self.assertRaisesRegex(OSError, "commit failed"):
                self.save([box("乙")])
        self.assert_unchanged(previous)
        self.assertEqual(list(self.pipeline.glyphs_dir.iterdir()), [self.glyph_dir])

    def test_crop_failure_preserves_data_and_files(self):
        self.save([box()])
        previous = self.snapshot()
        with patch("core.annotations.normalize_glyph", side_effect=ValueError("bad crop")):
            with self.assertRaisesRegex(ValueError, "bad crop"):
                self.save([box("乙")])
        self.assert_unchanged(previous)

    def test_clear_write_failure_preserves_samples(self):
        self.save([box()])
        previous = self.snapshot()
        with patch("core.annotations.json.dump", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.save([])
        self.assert_unchanged(previous)

    def test_correction_updates_full_annotations_and_duplicate_fallback(self):
        boxes = [box(), box(x=50), box("", x=90)]
        self.save(boxes)
        self.pipeline.correct_character(self.project_id, "甲", "乙")
        expected = [dict(boxes[0], text="乙"), boxes[1], boxes[2]]
        self.assertEqual(self.read()["boxes"], expected)
        self.assert_sample("甲", "first.png", boxes[1])
        self.assert_sample("乙", "first.png", expected[0])
        self.save(self.read()["boxes"])
        self.assertEqual(self.read()["boxes"], expected)
        self.project.annotations = None
        self.assertEqual(self.read()["boxes"], expected)

    def test_correction_collision_keeps_first_sample(self):
        boxes = [box("乙"), box("甲", x=50)]
        self.save(boxes)
        self.pipeline.correct_character(self.project_id, "甲", "乙")
        self.assertEqual(len(self.project.recognized_chars), 1)
        self.assert_sample("乙", "first.png", boxes[0])
        self.assertFalse(self.glyph_path("甲").exists())

    def test_correction_write_failure_preserves_old_character(self):
        self.save([box()])
        previous = self.snapshot()
        with patch("core.annotations.cv2.imencode", return_value=(False, None)):
            with self.assertRaises(OSError):
                self.pipeline.correct_character(self.project_id, "甲", "乙")
        self.assert_unchanged(previous)

    def test_processing_project_rejects_changes_but_allows_reads(self):
        self.save([box()])
        self.project.status = TaskStatus.PROCESSING
        previous = self.snapshot()
        with self.assertRaises(AnnotationBusyError):
            self.save([])
        with self.assertRaises(AnnotationBusyError):
            self.pipeline.correct_character(self.project_id, "甲", "乙")
        self.assertEqual(self.read()["boxes"], [box()])
        self.assert_unchanged(previous)

    def test_upload_ocr_saves_duplicates_with_normalized_training_images(self):
        chars = [CharacterInfo(text, ord(text) if text else 0,
                               np.zeros((1, 1), np.uint8), 0.9, "third.png", bbox)
                 for text, bbox in [("甲", (2, 3, 20, 30)), ("甲", (40, 3, 20, 30)),
                                    ("", (80, 3, 20, 30))]]
        with patch.object(self.pipeline._ocr, "recognize_characters", return_value=chars) as ocr:
            result = asyncio.run(self.pipeline.process_upload(
                self.project_id, self.image, "third.png"))
        ocr.assert_called_once()
        self.assertEqual(result["characters_found"], 3)
        self.assertEqual(result["unique_characters"], 1)
        self.assertEqual(len(self.read("third.png")["boxes"]), 3)
        self.assertEqual(self.read("third.png")["boxes"][-1]["text"], "")
        self.assert_sample("甲", "third.png", box(confidence=0.9))
        with patch.object(self.pipeline._ocr, "recognize_characters") as ocr:
            asyncio.run(self.pipeline.process_upload(
                self.project_id, self.image, "manual.png", skip_ocr=True))
        ocr.assert_not_called()
        self.assertEqual(self.read("manual.png")["boxes"], [])
        self.assertIn("甲", self.project.recognized_chars)

    def test_reupload_rebuilds_pixels_without_changing_source_order(self):
        self.save([box()])
        self.save([box("甲", x=50)], "second.png")
        old_order = list(self.project.uploaded_images)
        chars = [CharacterInfo("甲", ord("甲"), self.image, 0.9,
                               "first.png", (2, 3, 20, 30))]
        old_pixels = self.project.recognized_chars["甲"].image.copy()
        with patch.object(self.pipeline._ocr, "recognize_characters", return_value=chars):
            asyncio.run(self.pipeline.process_upload(
                self.project_id, 255 - self.image, "first.png"))
        self.assertEqual(self.project.uploaded_images, old_order)
        self.assert_sample("甲", "first.png", box(confidence=0.9))
        self.assertFalse(np.array_equal(old_pixels, self.project.recognized_chars["甲"].image))
        asyncio.run(self.pipeline.process_upload(
            self.project_id, self.image, "first.png", skip_ocr=True))
        self.assertEqual(self.read()["boxes"], [])
        self.assert_sample("甲", "second.png", box("甲", x=50))

    def test_upload_image_write_failure_does_not_call_ocr_or_change_samples(self):
        self.save([box()])
        previous = self.snapshot()
        old_uploaded = list(self.project.uploaded_images)
        with patch.object(self.pipeline._ocr, "recognize_characters") as ocr:
            with patch("core.annotations.cv2.imencode", return_value=(False, None)):
                with self.assertRaises(OSError):
                    asyncio.run(self.pipeline.process_upload(
                        self.project_id, self.image, "new.png"))
        ocr.assert_not_called()
        self.assert_unchanged(previous)
        self.assertEqual(self.project.uploaded_images, old_uploaded)
        self.assertFalse((self.upload_dir / "new.png").exists())

    def test_training_preparation_receives_current_normalized_sample_images(self):
        moved = box("乙", x=45, y=15, w=35, h=20)
        self.save([box()])
        self.save([moved])
        self.save([box("甲")], "second.png")
        # Stop at data preparation: no training or model initialization runs.
        with patch.object(self.pipeline, "get_engine") as get_engine:
            engine = get_engine.return_value
            engine.prepare_training_data.side_effect = RuntimeError("stop before training")
            with patch("core.pipeline.logger.exception"):
                with self.assertRaisesRegex(RuntimeError, "stop before training"):
                    asyncio.run(self.pipeline.train_and_generate(self.project_id))
            images = engine.prepare_training_data.call_args.kwargs["handwriting_images"]
            self.assertEqual(set(images), {"甲", "乙"})
            for char, image in images.items():
                self.assertIs(image, self.project.recognized_chars[char].image)
                self.assertEqual(image.shape, (96, 96))
            engine.train.assert_not_called()

    def test_failed_upload_rolls_back_source_and_samples(self):
        self.save([box()])
        previous_results = self.seed_training_results()
        previous = self.snapshot()
        old_source = (self.upload_dir / "first.png").read_bytes()
        old_uploaded = list(self.project.uploaded_images)
        chars = [CharacterInfo("乙", ord("乙"), self.image, 0.9, "", (2, 3, 20, 30))]
        for filename in ("first.png", "new.png"):
            with self.subTest(filename=filename):
                with patch.object(self.pipeline._ocr, "recognize_characters", return_value=chars):
                    with patch("core.annotations.json.dump", side_effect=OSError("disk full")):
                        with self.assertRaises(OSError):
                            asyncio.run(self.pipeline.process_upload(
                                self.project_id, 255 - self.image, filename))
                self.assert_unchanged(previous)
                self.assert_results_preserved(previous_results)
                self.assertEqual(self.project.uploaded_images, old_uploaded)
                self.assertEqual((self.upload_dir / "first.png").read_bytes(), old_source)
                self.assertFalse((self.upload_dir / "new.png").exists())
                self.assertEqual(set(path.name for path in self.upload_dir.iterdir()), set(old_uploaded))


class TrainingResultInvalidationTests(AnnotationTestCase):
    def test_character_change_invalidates_all_training_and_generation_state(self):
        self.save([box()])
        self.seed_training_results()
        self.save([box("乙")])
        self.assert_results_invalidated()

    def test_same_char_with_changed_normalized_pixels_invalidates_results(self):
        self.save([box()])
        self.seed_training_results()
        old_pixels = self.project.recognized_chars["甲"].image.copy()
        self.save([box(x=45, y=15, w=35, h=20)])
        self.assertFalse(np.array_equal(old_pixels, self.project.recognized_chars["甲"].image))
        self.assert_results_invalidated()

    def test_deleting_samples_and_clearing_all_invalidates_results(self):
        for boxes in ([box("乙", x=50)], []):
            with self.subTest(boxes=boxes):
                self.save([box(), box("乙", x=50)])
                self.seed_training_results()
                self.save(boxes)
                self.assert_results_invalidated()

    def test_repeated_identical_save_preserves_results(self):
        boxes = [box(), box("", x=50)]
        self.save(boxes)
        previous = self.seed_training_results()
        self.save(copy.deepcopy(boxes))
        self.assert_results_preserved(previous)

    def test_confidence_empty_boxes_and_unused_duplicates_preserve_results(self):
        self.save([box(), box(x=50), box("", x=90)])
        previous = self.seed_training_results()
        boxes = [box(confidence=0.1), box(x=60, confidence=1.0),
                 box("", x=95, y=50, confidence=0.3)]
        self.save(boxes)
        self.assert_results_preserved(previous)
        # Removing duplicate/unrecognized boxes also leaves the effective sample alone.
        self.save([boxes[0]])
        self.assert_results_preserved(previous)
        self.assertEqual(self.read()["boxes"], [boxes[0]])

    def test_moving_box_with_identical_pixels_preserves_results(self):
        image = np.full_like(self.image, 100)
        cv2.imwrite(str(self.upload_dir / "first.png"), image)
        self.save([box()])
        previous = self.seed_training_results()
        old_pixels = self.project.recognized_chars["甲"].image.copy()
        self.save([box(x=60)])
        np.testing.assert_array_equal(old_pixels, self.project.recognized_chars["甲"].image)
        self.assert_results_preserved(previous)
        self.assertEqual(self.project.recognized_chars["甲"].bbox[0], 60)

    def test_source_fallback_with_identical_pixels_preserves_results(self):
        cv2.imwrite(str(self.upload_dir / "second.png"), self.image)
        self.save([box()])
        self.save([box()], "second.png")
        previous = self.seed_training_results()
        self.save([])
        self.assertEqual(self.project.recognized_chars["甲"].source_image, "second.png")
        self.assert_results_preserved(previous)

    def test_failed_sample_save_keeps_previous_results(self):
        self.save([box()])
        previous = self.seed_training_results()
        old_samples = self.snapshot()
        for operation in ("core.annotations.cv2.imencode", "core.annotations.json.dump"):
            with self.subTest(operation=operation):
                with patch(operation, side_effect=OSError("disk full")):
                    with self.assertRaises(OSError):
                        self.save([box("乙")])
                self.assert_results_preserved(previous)
                self.assert_unchanged(old_samples)

    def test_failed_directory_commit_keeps_previous_results(self):
        self.save([box()])
        previous = self.seed_training_results()
        old_samples = self.snapshot()
        real_replace = os.replace

        def fail_new_directory(source, destination):
            if "-stage-" in Path(source).name and Path(destination) == self.glyph_dir:
                raise OSError("commit failed")
            return real_replace(source, destination)

        with patch("core.annotations.os.replace", side_effect=fail_new_directory):
            with self.assertRaises(OSError):
                self.save([box("乙")])
        self.assert_results_preserved(previous)
        self.assert_unchanged(old_samples)

    def test_failed_validation_does_not_invalidate_results(self):
        self.save([box()])
        previous = self.seed_training_results()
        with self.assertRaises(ValueError):
            self.save([box("乙", x=140)])
        self.assert_results_preserved(previous)


class AnnotationAPITests(AnnotationTestCase):
    def setUp(self):
        super().setUp()
        old_pipeline = routes.pipeline
        routes.set_pipeline(self.pipeline)
        self.addCleanup(routes.set_pipeline, old_pipeline)
        app = FastAPI()
        app.include_router(routes.router)
        self.client = TestClient(app, raise_server_exceptions=False)
        self.addCleanup(self.client.close)
        self.url = f"/api/projects/{self.project_id}"

    def put(self, boxes, filename="first.png"):
        return self.client.put(self.url + "/annotations", json={
            "source_image": filename, "boxes": boxes,
        })

    def test_get_put_and_clear_api_contract(self):
        response = self.client.get(self.url + "/annotations", params={"source_image": "first.png"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "source_image": "first.png", "boxes": [], "recognized_chars": 0,
        })
        self.save([box("乙")], "second.png")
        response = self.put([box(), box("", x=50), box(x=80)])
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["recognized_chars"], 2)
        self.assertEqual(response.json()["boxes"], [box(), box("", x=50), box(x=80)])
        self.assertEqual(self.client.get(self.url + "/annotations", params={
            "source_image": "first.png",
        }).json(), response.json())
        characters = self.client.get(self.url + "/characters").json()
        self.assertEqual(characters["total"], 2)
        glyph_response = self.client.get(self.url + "/characters/甲/image")
        self.assertEqual(glyph_response.status_code, 200)
        self.assertEqual(glyph_response.content, self.glyph_path("甲").read_bytes())
        response = self.put([])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["recognized_chars"], 1)
        self.assertEqual(response.json()["boxes"], [])
        self.assertEqual(self.client.get(self.url + "/characters/甲/image").status_code, 404)

    def test_glyph_response_uses_current_training_pixels(self):
        self.save([box()])
        glyph = self.glyph_path("甲")
        previous = glyph.read_bytes()
        self.save([box(x=45, y=15, w=35, h=20)])
        glyph.write_bytes(previous)
        response = self.client.get(self.url + "/characters/甲/image")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertNotEqual(response.content, previous)
        image = cv2.imdecode(np.frombuffer(response.content, np.uint8), cv2.IMREAD_GRAYSCALE)
        np.testing.assert_array_equal(image, self.project.recognized_chars["甲"].image)

    def test_api_404_and_422_have_string_detail_and_preserve_state(self):
        self.save([box()])
        requests = [
            ("get", "/api/projects/missing/annotations", {"params": {"source_image": "first.png"}}, 404),
            ("put", "/api/projects/missing/annotations", {"json": {"source_image": "first.png", "boxes": []}}, 404),
            ("get", self.url + "/annotations", {"params": {"source_image": "unknown.png"}}, 404),
            ("get", self.url + "/annotations", {}, 422),
            ("put", self.url + "/annotations", {"json": {"source_image": "first.png"}}, 422),
            ("put", self.url + "/annotations", {"json": {"source_image": "../first.png", "boxes": []}}, 422),
            ("put", self.url + "/annotations", {"json": {"source_image": "second.png", "boxes": None}}, 422),
            ("put", self.url + "/annotations", {"content": "not json", "headers": {"content-type": "application/json"}}, 422),
        ]
        for key, value in [("x", -1), ("x", 1.5), ("x", True), ("x", "1"),
                           ("w", 0), ("h", 1000), ("text", "甲乙"), ("text", " "),
                           ("text", 1), ("confidence", -1), ("confidence", 1.1),
                           ("confidence", "0.5"), ("confidence", True), ("confidence", None)]:
            requests.append(("put", self.url + "/annotations", {"json": {
                "source_image": "first.png", "boxes": [dict(box(), **{key: value})],
            }}, 422))
        for method, url, kwargs, status in requests:
            with self.subTest(method=method, url=url, kwargs=kwargs):
                previous = self.snapshot()
                response = getattr(self.client, method)(url, **kwargs)
                self.assertEqual(response.status_code, status, response.text)
                self.assertIsInstance(response.json()["detail"], str)
                self.assert_unchanged(previous)
        for invalid_number in ("NaN", "Infinity", "-Infinity"):
            payload = json.dumps({"source_image": "first.png", "boxes": [box()]}).replace(
                '"confidence": 0.8', f'"confidence": {invalid_number}')
            response = self.client.put(self.url + "/annotations", content=payload,
                                       headers={"content-type": "application/json"})
            self.assertEqual(response.status_code, 422, response.text)
            self.assertIsInstance(response.json()["detail"], str)

    def test_api_rejects_unlisted_and_cross_project_images(self):
        cv2.imwrite(str(self.upload_dir / "unlisted.png"), self.image)
        response = self.put([], "unlisted.png")
        self.assertEqual(response.status_code, 404)
        self.assertIsInstance(response.json()["detail"], str)
        self.assertEqual(self.project.recognized_chars, {})
        for endpoint, params in [("source-image", {"filename": "../first.png"}),
                                 ("detect-text", {"source_image": "../first.png"})]:
            method = self.client.get if endpoint == "source-image" else self.client.post
            response = method(self.url + "/" + endpoint, params=params)
            self.assertEqual(response.status_code, 422, response.text)

    def test_unicode_upload_can_be_displayed_detected_and_annotated(self):
        filename = "手写样本.jpg"
        encoded = cv2.imencode(".jpg", self.image)[1].tobytes()
        response = self.client.post(self.url + "/upload", params={"skip_ocr": True},
                                    files={"files": (filename, encoded, "image/jpeg")})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue((self.upload_dir / filename).is_file())
        image_response = self.client.get(self.url + "/source-image", params={"filename": filename})
        self.assertEqual(image_response.status_code, 200, image_response.text)
        self.assertEqual(image_response.headers["content-type"], "image/jpeg")
        self.assertEqual(image_response.headers["cache-control"], "no-store")
        detected = self.client.post(self.url + "/detect-text", params={"source_image": filename})
        self.assertEqual(detected.status_code, 200, detected.text)
        saved = self.put([box()], filename)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(self.read(filename)["boxes"], [box()])

    def test_invalid_upload_filenames_preserve_existing_project(self):
        self.save([box()])
        previous = self.snapshot()
        encoded = cv2.imencode(".png", self.image)[1].tobytes()
        for filename in ("CON.png", "first.png.", "unsupported.data"):
            with self.subTest(filename=filename):
                response = self.client.post(self.url + "/upload", params={"skip_ocr": True},
                                            files={"files": (filename, encoded, "image/png")})
                self.assertEqual(response.status_code, 422, response.text)
                self.assert_unchanged(previous)
        self.assertEqual({path.name for path in self.upload_dir.iterdir()}, {"first.png", "second.png"})

    def test_api_save_failure_is_500_and_keeps_old_data(self):
        self.save([box()])
        previous = self.snapshot()
        with patch("core.annotations.cv2.imencode", return_value=(False, None)):
            response = self.put([box("乙")])
        self.assertEqual(response.status_code, 500)
        self.assertIsInstance(response.json()["detail"], str)
        self.assert_unchanged(previous)

    def test_changed_samples_disable_old_font_download_and_preview(self):
        self.save([box()])
        previous = self.seed_training_results()
        self.assertEqual(self.client.get(self.url + "/download").status_code, 200)
        response = self.put([box("乙")])
        self.assertEqual(response.status_code, 200, response.text)
        self.assert_results_invalidated()
        status = self.client.get(self.url).json()
        self.assertFalse(status["font_ready"])
        self.assertFalse(status["checkpoint_ready"])
        self.assertEqual(status["generated_chars"], 0)
        for endpoint in ("download", "preview"):
            response = self.client.get(self.url + "/" + endpoint)
            self.assertEqual(response.status_code, 404, response.text)
        # Derived files can remain on disk, but project routes must not serve them.
        self.assertTrue(Path(previous["font_path"]).exists())
        self.assertTrue(Path(previous["checkpoint_path"]).exists())

    def test_metadata_only_save_keeps_font_ready_and_downloadable(self):
        self.save([box()])
        previous = self.seed_training_results()
        for boxes in ([box()], [box(confidence=0.2), box("", x=50)]):
            response = self.put(boxes)
            self.assertEqual(response.status_code, 200, response.text)
            self.assert_results_preserved(previous)
            status = self.client.get(self.url).json()
            self.assertTrue(status["font_ready"])
            self.assertTrue(status["checkpoint_ready"])
            response = self.client.get(self.url + "/download")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.content, b"previous font")

    def test_failed_api_save_keeps_old_font_ready_and_downloadable(self):
        self.save([box()])
        previous = self.seed_training_results()
        with patch("core.annotations.json.dump", side_effect=OSError("disk full")):
            with self.assertLogs("api.routes", level="ERROR"):
                response = self.put([box("乙")])
        self.assertEqual(response.status_code, 500, response.text)
        self.assert_results_preserved(previous)
        self.assertTrue(self.client.get(self.url).json()["font_ready"])
        self.assertEqual(self.client.get(self.url + "/download").status_code, 200)

    def test_correction_and_batch_ocr_also_invalidate_previous_results(self):
        for endpoint in ("characters", "recognize-batch"):
            with self.subTest(endpoint=endpoint):
                self.save([box()])
                self.seed_training_results()
                if endpoint == "characters":
                    response = self.client.put(self.url + "/characters", json={
                        "char": "甲", "corrected_char": "乙",
                    })
                else:
                    with patch.object(self.pipeline._ocr, "recognize_crop", return_value=("乙", 0.9)):
                        response = self.client.post(self.url + "/recognize-batch", json={
                            "source_image": "first.png",
                            "boxes": [{"x": 2, "y": 3, "w": 20, "h": 30}],
                        })
                self.assertEqual(response.status_code, 200, response.text)
                self.assert_results_invalidated()
                self.assertEqual(self.client.get(self.url + "/download").status_code, 404)

    def test_codec_write_exception_is_string_error_and_preserves_state(self):
        self.save([box()])
        previous = self.snapshot()
        with patch("core.annotations.cv2.imencode", side_effect=cv2.error("mock write failed")):
            with self.assertLogs("api.routes", level="ERROR"):
                response = self.put([box("乙")])
        self.assertEqual(response.status_code, 500, response.text)
        self.assertIsInstance(response.json()["detail"], str)
        self.assert_unchanged(previous)

    def test_batch_ocr_persists_every_box_and_preserves_response_shape(self):
        self.save([box("旧")])
        self.save([box("甲", confidence=0.1)], "second.png")
        rectangles = [{key: value for key, value in box(x=x).items()
                       if key in ("x", "y", "w", "h")} for x in (2, 30, 60, 90)]
        responses = [("甲乙", 0.9234), ("甲", 0.5), RuntimeError("mock OCR failed"), None]
        with patch.object(self.pipeline._ocr, "recognize_crop", side_effect=responses) as ocr:
            response = self.client.post(self.url + "/recognize-batch", json={
                "source_image": "first.png", "boxes": rectangles,
            })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(ocr.call_count, 4)
        self.assertEqual(response.json(), {"results": [
            {"char": "甲", "confidence": 0.923}, {"char": "甲", "confidence": 0.5},
            {"char": "", "confidence": 0.0}, {"char": "", "confidence": 0.0},
        ]})
        saved = self.read()["boxes"]
        self.assertEqual([item["text"] for item in saved], ["甲", "甲", "", ""])
        self.assertEqual(len(saved), 4)
        self.assert_sample("甲", "first.png", saved[0])
        self.assertNotIn("旧", self.project.recognized_chars)
        self.assertFalse(self.glyph_path("旧").exists())
        self.assertEqual(self.read("second.png")["boxes"], [box("甲", confidence=0.1)])

    def test_batch_empty_set_clears_and_falls_back_to_other_source(self):
        self.save([box()])
        self.save([box("甲", x=50)], "second.png")
        with patch.object(self.pipeline._ocr, "recognize_crop") as ocr:
            response = self.client.post(self.url + "/recognize-batch", json={
                "source_image": "first.png", "boxes": [],
            })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"results": []})
        self.assertEqual(self.read()["boxes"], [])
        self.assert_sample("甲", "second.png", box("甲", x=50))
        ocr.assert_not_called()

    def test_batch_failed_recognition_results_keep_their_empty_boxes(self):
        rectangles = [{"x": x, "y": 3, "w": 20, "h": 30} for x in (2, 30)]
        responses = [("abc", 0.9), ("甲", float("nan"))]
        with patch.object(self.pipeline._ocr, "recognize_crop", side_effect=responses):
            response = self.client.post(self.url + "/recognize-batch", json={
                "source_image": "first.png", "boxes": rectangles,
            })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"results": [
            {"char": "", "confidence": 0.0}, {"char": "", "confidence": 0.0},
        ]})
        self.assertEqual(self.read()["boxes"], [
            dict(rectangle, text="", confidence=0.0) for rectangle in rectangles
        ])
        self.assertEqual(self.project.recognized_chars, {})

    def test_batch_preserves_saved_labels_for_unrecognized_boxes(self):
        old_boxes = [box(), box("乙"), box("丙", x=50)]
        self.save(old_boxes)
        rectangles = [{key: item[key] for key in ("x", "y", "w", "h")} for item in old_boxes]
        responses = [None, RuntimeError("OCR failed"), ("丁", 0.9)]
        with patch.object(self.pipeline._ocr, "recognize_crop", side_effect=responses):
            response = self.client.post(self.url + "/recognize-batch", json={
                "source_image": "first.png", "boxes": rectangles,
            })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([result["char"] for result in response.json()["results"]], ["甲", "乙", "丁"])
        self.assertEqual(self.read()["boxes"], [*old_boxes[:2], box("丁", x=50, confidence=0.9)])

    def test_complete_ocr_failure_retains_all_saved_annotations(self):
        self.save([box(), box("乙", x=50)])
        previous = self.snapshot()
        with patch.object(self.pipeline._ocr, "recognize_crop", side_effect=RuntimeError("OCR failed")):
            response = self.client.post(self.url + "/recognize-batch", json={
                "source_image": "first.png", "boxes": [{"x": 2, "y": 3, "w": 20, "h": 30}],
            })
        self.assertEqual(response.status_code, 503, response.text)
        self.assert_unchanged(previous)

    def test_batch_validates_all_boxes_before_ocr_and_save(self):
        self.save([box()])
        previous = self.snapshot()
        with patch.object(self.pipeline._ocr, "recognize_crop") as ocr:
            response = self.client.post(self.url + "/recognize-batch", json={
                "source_image": "first.png", "boxes": [
                    {"x": 2, "y": 3, "w": 20, "h": 30},
                    {"x": 139, "y": 3, "w": 20, "h": 30},
                ],
            })
        self.assertEqual(response.status_code, 422, response.text)
        self.assertIsInstance(response.json()["detail"], str)
        ocr.assert_not_called()
        self.assert_unchanged(previous)

    def test_batch_save_failure_keeps_old_annotations(self):
        self.save([box()])
        previous = self.snapshot()
        with patch.object(self.pipeline._ocr, "recognize_crop", return_value=("乙", 0.9)):
            with patch("core.annotations.json.dump", side_effect=OSError("disk full")):
                response = self.client.post(self.url + "/recognize-batch", json={
                    "source_image": "first.png", "boxes": [{"x": 2, "y": 3, "w": 20, "h": 30}],
                })
        self.assertEqual(response.status_code, 500, response.text)
        self.assert_unchanged(previous)

    def test_character_correction_api_updates_source_annotation(self):
        self.save([box(), box("", x=50)])
        response = self.client.put(self.url + "/characters", json={
            "char": "甲", "corrected_char": "乙",
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "ok")
        boxes = self.read()["boxes"]
        self.assertEqual([item["text"] for item in boxes], ["乙", ""])
        self.assert_sample("乙", "first.png", boxes[0])
        self.assertFalse(self.glyph_path("甲").exists())
        self.assertEqual(self.put(boxes).status_code, 200)
        self.assertNotIn("甲", self.project.recognized_chars)
        response = self.client.put(self.url + "/characters", json={
            "char": "乙", "corrected_char": " ",
        })
        self.assertEqual(response.status_code, 422)
        self.assertIsInstance(response.json()["detail"], str)

    def test_processing_edits_are_409(self):
        self.save([box()])
        self.project.status = TaskStatus.PROCESSING
        previous = self.snapshot()
        responses = [self.put([]), self.client.post(self.url + "/recognize-batch", json={
            "source_image": "first.png", "boxes": [],
        }), self.client.put(self.url + "/characters", json={
            "char": "甲", "corrected_char": "乙",
        }), self.client.post(self.url + "/generate", json={})]
        for response in responses:
            self.assertEqual(response.status_code, 409, response.text)
            self.assertIsInstance(response.json()["detail"], str)
        self.assertEqual(self.client.get(self.url + "/annotations", params={
            "source_image": "first.png",
        }).status_code, 200)
        self.assert_unchanged(previous)

    def test_generation_reserves_samples_before_background_task_starts(self):
        self.save([box(), box("乙", x=45)])
        # Close the coroutine without executing training or downloading models.
        with patch("api.routes.asyncio.create_task", side_effect=lambda coro: coro.close()):
            response = self.client.post(self.url + "/generate", json={})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.project.status, TaskStatus.PROCESSING)
        self.assertEqual(self.put([]).status_code, 409)

    def test_generation_rejects_fewer_than_two_unique_samples(self):
        self.save([box(), box(x=45)])
        with patch("api.routes.asyncio.create_task") as create_task:
            response = self.client.post(self.url + "/generate", json={})
        self.assertEqual(response.status_code, 400, response.text)
        self.assertIsInstance(response.json()["detail"], str)
        self.assertEqual(self.project.status, TaskStatus.PENDING)
        create_task.assert_not_called()


if __name__ == "__main__":
    unittest.main()
