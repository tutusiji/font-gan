"""Check split integrity and font metrics without pilot assets or model downloads."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.font_builder import build_ttf_from_images
from scripts.blind_style_review import collect_questions, score_responses, write_packet
from scripts.evaluate_personal_style import load_writer, paired_deltas, split_labels, verify_ttf, writer_split
from scripts.style_eval_protocol import audit_checkpoint, checkpoint_sidecar, digest, read_target_labels, write_json


class ExperimentInputTests(unittest.TestCase):
    def test_fixed_targets_are_writer_independent_and_cannot_be_support(self):
        first = SimpleNamespace(writer="a", annotations=dict.fromkeys("一二三四五六"))
        other = SimpleNamespace(writer="b", annotations=dict.fromkeys("七八九三六四"))
        targets = ["六", "三"]
        support, held_out = writer_split(first, 2026, 16, targets, 2)
        large_support, _ = writer_split(first, 2026, 16, targets, 4)
        _, other_held_out = writer_split(other, 2026, 16, targets, 2)
        self.assertEqual(held_out, other_held_out)
        self.assertTrue(set(support).issubset(large_support))
        self.assertFalse(set(large_support).intersection(targets))
        with self.assertRaisesRegex(ValueError, "lacks fixed target"):
            writer_split(other, 2026, 16, ["五"])

    def test_checkpoint_audit_enforces_writer_source_and_target_disjointness(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            model, reference = root / "model.pt", root / "reference.ttf"
            model.write_bytes(b"model data")
            reference.write_bytes(b"font data")
            split = root / "targets.json"
            write_json(split, {"held_out_chars": ["六", "三", "六"]})
            targets = read_target_labels(split)
            self.assertEqual(targets, ["六", "三"])

            def writer(name, fingerprint):
                return SimpleNamespace(writer=name, provenance={
                    "manifest_sha256": fingerprint * 64, "sources": [{"sha256": fingerprint * 64}],
                })

            cases = [writer("test", "a")]
            self.assertIsNone(audit_checkpoint(model, reference, cases)["writer_disjoint"])
            with self.assertRaisesRegex(ValueError, "provenance required"):
                audit_checkpoint(model, reference, cases, strict_targets=targets)

            sidecar = checkpoint_sidecar(model)
            document = {"version": 1, "checkpoint_sha256": digest(model), "reference_sha256": digest(reference),
                        "training_writers": [{"writer": "one", "source_sha256": ["b" * 64]},
                                             {"writer": "two", "source_sha256": ["c" * 64]}],
                        "training_characters": ["四", "五"]}
            write_json(sidecar, document)
            self.assertTrue(audit_checkpoint(model, reference, cases, strict_targets=targets)["pretraining_targets_disjoint"])
            with self.assertRaisesRegex(ValueError, "Writer 'one' appears"):
                audit_checkpoint(model, reference, [writer("one", "d")])
            with self.assertRaisesRegex(ValueError, "Identical source image"):
                audit_checkpoint(model, reference, [writer("alias", "b")])
            with self.assertRaisesRegex(ValueError, "targets appeared in pretraining"):
                audit_checkpoint(model, reference, cases, strict_targets=["四"])
            model.write_bytes(b"different checkpoint")
            with self.assertRaisesRegex(ValueError, "does not match"):
                audit_checkpoint(model, reference, cases)

    def test_writer_keeps_repeats_but_split_is_disjoint_by_char(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            for filename in ("page-1.png", "page-2.png"):
                image = Image.new("L", (100, 40), color=255)
                draw = ImageDraw.Draw(image)
                draw.rectangle((8, 6, 15, 32), fill=0)
                draw.rectangle((52, 15, 80, 20), fill=0)
                image.save(home / filename)
            path = home / "writer.json"
            path.write_text(json.dumps({
                "writer": "writer-a",
                "sources": [{"filename": "page-1.png"}, {"filename": "page-2.png"}],
                "glyphs": [
                    {"file": "page-1.png", "x": 0, "y": 0, "w": 40, "h": 40, "char": "一"},
                    {"file": "page-2.png", "x": 0, "y": 0, "w": 40, "h": 40, "char": "一"},
                    {"file": "page-2.png", "x": 50, "y": 0, "w": 40, "h": 40, "char": "二"},
                ],
            }), encoding="utf-8")
            samples = load_writer(path)

        self.assertEqual(samples.writer, "writer-a")
        self.assertEqual(len(samples.annotations), 2)
        self.assertEqual(len(samples.records), 3)
        train, target = split_labels([char for char, _ in samples.records], 2026, 1)
        self.assertEqual((train, target), split_labels(samples.annotations, 2026, 1))
        self.assertFalse(set(train) & set(target))
        self.assertEqual(set(train + target), set(samples.annotations))

    def test_ttf_metrics_reject_missing_glyph_instead_of_rendering_fallback(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "only-one.ttf"
            raster = np.full((128, 128), 255, dtype=np.uint8)
            raster[58:66, 12:115] = 0
            build_ttf_from_images({"一": raster}, path)
            report, rendered = verify_ttf(path, ["一", "二"], {"一": raster})

        self.assertEqual((report["requested"], report["mapped"], report["rendered"]), (2, 1, 1))
        self.assertEqual(report["cmap_chars"], [" ", "一"])
        self.assertEqual(set(rendered), {"一"})
        self.assertFalse(report["glyphs"][1]["mapped"])


class BlindPacketTests(unittest.TestCase):
    def test_pairing_keeps_failed_glyphs_and_rejects_reordered_labels(self):
        def example(char, iou, exact):
            return {"char": char, "iou": iou, "nonblank": bool(iou), "ocr": {"exact": exact}}

        learned = {"count": 2, "mean_iou": .3, "nonblank": 1, "ocr_exact": 1,
                   "glyphs": [example("一", .6, True), example("二", 0, False)]}
        analytical = {"count": 2, "mean_iou": .45, "nonblank": 2, "ocr_exact": 2,
                      "glyphs": [example("一", .4, True), example("二", .5, True)]}
        result = paired_deltas(learned, analytical)
        self.assertAlmostEqual(result["mean_iou_delta"], -.15)
        self.assertEqual(result["ocr_exact_accuracy_delta"], -.5)
        self.assertFalse(result["glyphs"][1]["learned_nonblank"])
        with self.assertRaisesRegex(ValueError, "identical targets"):
            paired_deltas(learned, {**analytical, "glyphs": list(reversed(analytical["glyphs"]))})

    def test_deterministic_public_packet_and_private_scoring_keep_neither(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            trial = root / "eval" / "writer"
            trial.mkdir(parents=True)
            write_json(trial / "report.json", {"method": "learned", "support_count": 4, "writer": "private-id",
                                             "held_out": ["一", "二"], "learned_vs_analytical": {"mean_iou_delta": 0}})
            for folder in ("truth", "personal_style", "analytical_style"):
                source = trial / folder
                source.mkdir()
                for char in "一二":
                    if folder != "personal_style" or char != "二":
                        Image.new("L", (8, 8), color=100).save(source / f"U+{ord(char):04X}.png")
            questions = collect_questions(root / "eval", 4, 2, 2026)
            self.assertEqual(questions, collect_questions(root / "eval", 4, 2, 2026))
            output = root / "packet"
            write_packet(output, questions)
            public = (output / "reviewer" / "review.html").read_text(encoding="utf-8")
            self.assertNotIn("private-id", public)
            self.assertNotIn("learned_side", public)
            self.assertIn("无字形", public)
            key = json.loads((output / "answer-key.json").read_text(encoding="utf-8"))
            question, second = list(key["questions"])
            response = {"packet_id": key["packet_id"], "reviewer": "rater-01",
                        "answers": {question: key["questions"][question]["learned_side"], second: "neither"}}
            summary = score_responses(key, [response])
            self.assertEqual(summary["totals"], {"learned": 1, "analytical": 0, "tie": 0, "neither": 1})
            self.assertEqual(summary["writer_macro_preference_delta"], .5)
            with self.assertRaisesRegex(ValueError, "unique reviewer"):
                score_responses(key, [response, response])
