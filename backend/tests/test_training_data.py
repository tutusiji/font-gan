"""Exercise real paired dataset directories without loading or training a model."""

import tempfile
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.engines.hanzigen import HanziGenEngine
from core.pipeline import FontPipeline
from datasets.image_dataset import PairedGlyphImageDataset


class HanziGenTrainingDataTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.pipeline = FontPipeline(Path(temporary.name))
        self.project = self.pipeline.create_project("training-directory")
        image = np.full((80, 100, 3), 180, dtype=np.uint8)
        image[10:30, 15:25] = 10
        image[20:50, 55:65] = 30
        source = self.pipeline.uploads_dir / self.project.id / "source.png"
        self.assertTrue(cv2.imwrite(str(source), image))
        self.project.uploaded_images.append(source.name)
        self.output_dir = self.pipeline.generated_dir / self.project.id / "training"
        self.engine = HanziGenEngine(device="cpu")
        # Only font rendering is mocked; image writes, directory reuse, dataset
        # discovery, paired filenames and loading tensors all use the real code.
        render = patch.object(self.engine, "_render_char", side_effect=lambda char, font, size:
                              Image.new("L", size, color=ord(char) % 255))
        self.addCleanup(render.stop)
        render.start()

    def save(self, characters):
        boxes = [
            {"x": index * 40, "y": 0, "w": 40, "h": 60,
             "text": char, "confidence": 0.9}
            for index, char in enumerate(characters)
        ]
        self.pipeline.save_annotations(self.project.id, "source.png", boxes)

    def prepare(self):
        samples = {char: info.image for char, info in self.project.recognized_chars.items()}
        return self.engine.prepare_training_data(
            samples, self.output_dir, reference_font_path="synthetic-reference.ttf",
            img_size=(64, 64),
        )

    def test_deleted_character_is_absent_from_real_dataset_on_second_prepare(self):
        self.save("甲乙")
        target, reference = self.prepare()
        dataset = PairedGlyphImageDataset(target, reference)
        self.assertEqual(len(dataset), 2)
        self.assertEqual(set(dataset.get_img_names()), {f"{ord(char):05X}" for char in "甲乙"})
        marker = self.output_dir / "unrelated.txt"
        marker.write_text("keep this file", encoding="utf-8")

        self.save("乙")
        next_target, next_reference = self.prepare()
        self.assertEqual((next_target, next_reference), (target, reference))
        dataset = PairedGlyphImageDataset(next_target, next_reference)
        self.assertEqual(len(dataset), 1)
        self.assertEqual(dataset.get_img_names(), [f"{ord('乙'):05X}"])
        sample = dataset[0]
        self.assertEqual(sample["img_name"], f"{ord('乙'):05X}")
        self.assertEqual(tuple(sample["tgt_img"].shape), (1, 64, 64))
        self.assertEqual(tuple(sample["ref_img"].shape), (1, 64, 64))
        self.assertEqual({path.name for path in target.iterdir()}, {f"{ord('乙'):05X}.png"})
        self.assertEqual({path.name for path in reference.iterdir()}, {f"{ord('乙'):05X}.png"})
        self.assertEqual(marker.read_text(encoding="utf-8"), "keep this file")

    def test_prepare_removes_unpaired_old_image_extensions(self):
        self.save("甲")
        target, reference = self.prepare()
        Image.new("L", (64, 64)).save(target / "stale.jpg")
        Image.new("L", (64, 64)).save(reference / "another-stale.jpeg")
        self.prepare()
        dataset = PairedGlyphImageDataset(target, reference)
        self.assertEqual(len(dataset), 1)
        self.assertEqual(dataset.get_img_names(), [f"{ord('甲'):05X}"])
        self.assertFalse((target / "stale.jpg").exists())
        self.assertFalse((reference / "another-stale.jpeg").exists())

    def test_empty_current_samples_leave_no_old_pairs(self):
        self.save("甲乙")
        self.prepare()
        self.save("")
        target, reference = self.prepare()
        self.assertEqual(list(target.iterdir()), [])
        self.assertEqual(list(reference.iterdir()), [])
        self.assertEqual(len(PairedGlyphImageDataset(target, reference)), 0)


if __name__ == "__main__":
    unittest.main()
