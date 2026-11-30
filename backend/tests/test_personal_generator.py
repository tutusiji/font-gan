"""Unit tests for the opt-in content-conditioned personal glyph generator."""

import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.engines.personal import HandwritingRecord, PersonalStyleEngine, train_shared_model
from core.engines.personal_model import (
    GlobalStyleModel, PersonalGlyphGenerator, RasterConditionedStyleModel, SharedStyleModel,
)
from core.font_builder import build_ttf


def _outline(index):
    left = 8 + index * 4
    return [[(left, 12), (78, 12), (78, 82), (left, 82)],
            [(20, 42 + index), (65, 42 + index), (65, 48 + index), (20, 48 + index)]]


def _support(batch=3):
    pairs = torch.zeros(batch, 2, 128, 128)
    pairs[:, 0, 20:24, 24:96] = 1
    pairs[:, 1, 20:25, 24:96] = 1
    return pairs


class PersonalGlyphGeneratorTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.font = self.root / "reference.ttf"
        build_ttf({char: _outline(index) for index, char in enumerate("甲乙丙丁")}, self.font)

    def test_v1_v2_v3_checkpoints_still_load(self):
        base = PersonalStyleEngine(self.font)
        legacy_models = (
            GlobalStyleModel(), SharedStyleModel(), RasterConditionedStyleModel(),
        )
        for version, model in enumerate(legacy_models, start=1):
            checkpoint = self.root / f"legacy-v{version}.pt"
            torch.save({
                "version": version,
                "reference_fingerprint": base.reference.fingerprint,
                "model": model.state_dict(),
            }, checkpoint)
            with self.subTest(version=version):
                engine = PersonalStyleEngine(self.font, checkpoint_path=checkpoint)
                self.assertIsInstance(engine.model, type(model))

    def test_shape_finite_gradients_strength_zero_and_distant_residual_ink(self):
        torch.manual_seed(17)
        model = PersonalGlyphGenerator()
        memory = model.encode_support(_support()).flatten(0, 1).unsqueeze(0).expand(2, -1, -1)
        content = torch.full((2, 1, 128, 128), -4.0)
        content[:, :, 32:36, 38:88] = 3.0

        logits, field = model(content, memory)
        self.assertEqual(tuple(logits.shape), (2, 1, 128, 128))
        self.assertEqual(tuple(field.shape), (2, 3, 128, 128))
        self.assertTrue(torch.isfinite(logits).all())
        self.assertTrue(torch.isfinite(field).all())

        baseline, _ = model(content, memory, strength=0)
        torch.testing.assert_close(baseline, 3 * content, rtol=0, atol=0)
        (logits.square().mean() + field.square().mean()).backward()
        gradients = [parameter.grad for parameter in model.parameters()]
        self.assertTrue(all(gradient is not None for gradient in gradients))
        self.assertTrue(all(torch.isfinite(gradient).all() for gradient in gradients))
        self.assertGreater(model.residual_head.weight.grad.abs().sum().item(), 0)

        # An unrestricted residual can add pixels well outside the template and
        # can also cancel existing ink; it is not multiplied by a contour band.
        distant_content = torch.full((1, 1, 128, 128), -12.0)
        distant_content[:, :, 22:27, 25:90] = 3.0
        one_memory = memory[:1]
        with torch.no_grad():
            model.residual_head.bias[0] = 40
            added, _ = model(distant_content, one_memory)
            self.assertGreater(added[0, 0, 100, 100].item(), 0)
            model.residual_head.bias[0] = -40
            removed, _ = model(distant_content, one_memory)
            self.assertLess(removed[0, 0, 24, 50].item(), 0)

    def test_v4_checkpoint_and_profile_roundtrip_and_reference_cap(self):
        base = PersonalStyleEngine(self.font)
        model = PersonalGlyphGenerator()
        checkpoint = self.root / "generator.pt"
        torch.save({
            "version": 4,
            "reference_fingerprint": base.reference.fingerprint,
            "model": model.state_dict(),
        }, checkpoint)
        engine = PersonalStyleEngine(self.font, checkpoint_path=checkpoint, max_style_references=128)
        self.assertIsInstance(engine.model, PersonalGlyphGenerator)
        samples = {
            char: np.where(base.reference.raster(char), 0, 255).astype(np.uint8)
            for char in "甲乙"
        }
        style = engine.fit_style(samples)
        profile_path = self.root / "style.json"
        style.save(profile_path)
        restored = engine.load_style(profile_path)
        self.assertEqual(restored, style)
        before = engine.generate_batch(style, "丙", deformation_strength=1)
        after = engine.generate_batch(restored, "丙", deformation_strength=1)
        self.assertEqual([item.char for item in before], [item.char for item in after])
        np.testing.assert_array_equal(before[0].image, after[0].image)
        zero_strength = engine.generate_batch(restored, "丙", deformation_strength=0)
        analytical = base.generate_batch(base.fit_style(samples), "丙")
        np.testing.assert_array_equal(zero_strength[0].image, analytical[0].image)

    def test_trainer_keeps_v3_default_and_only_emits_v4_when_opted_in(self):
        base = PersonalStyleEngine(self.font)
        records = [
            (writer, char, np.where(base.reference.raster(char), 0, 255).astype(np.uint8))
            for writer in ("writer-a", "writer-b") for char in "甲乙"
        ]
        records = [HandwritingRecord(writer, char, image) for writer, char, image in records]
        options = dict(epochs=1, support_size=2, query_size=1, writers_per_batch=2)
        bounded = train_shared_model(records, self.font, self.root / "bounded.pt", **options)
        generative = train_shared_model(
            records, self.font, self.root / "generative.pt", architecture="generative", **options,
        )
        self.assertEqual((bounded["architecture"], bounded["model_version"]), ("bounded", 3))
        self.assertEqual((generative["architecture"], generative["model_version"]), ("generative", 4))
        bounded_checkpoint = torch.load(self.root / "bounded.pt", map_location="cpu", weights_only=True)
        generator_checkpoint = torch.load(self.root / "generative.pt", map_location="cpu", weights_only=True)
        self.assertEqual(bounded_checkpoint["version"], 3)
        self.assertEqual(generator_checkpoint["version"], 4)


if __name__ == "__main__":
    unittest.main()
