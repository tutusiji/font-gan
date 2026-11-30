"""Check personal profile reuse without production weights or platform fonts."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.engines.personal import PersonalStyleEngine
from core.engines.personal_components import ComponentBox
from core.engines.personal_inference import PersonalInferenceEngine
from core.font_builder import build_ttf


def rectangle(left, top, right, bottom):
    return [(left, top), (right, top), (right, bottom), (left, bottom)]


class PersonalInferenceTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = root
        reference = root / "reference.ttf"
        raster_labels = "甲乙丙丁戊己"
        build_ttf({
            char: [rectangle(12, 20, 35, 72), rectangle(57, 14 + index, 83, 77)]
            for index, char in enumerate(raster_labels)
        }, reference)
        self.base = PersonalStyleEngine(reference)
        self.samples = {}
        for char in "甲乙":
            ink = self.base.reference.raster(char).copy()
            ink[:, :57] = np.roll(ink[:, :57], 6, axis=0)
            self.samples[char] = np.uint8(1 - ink) * 255
        shared = ComponentBox("亻", "left", (0, 0, .5, 1))
        wood = ComponentBox("木", "right", (.5, 0, 1, 1))
        missing = ComponentBox("口", "right", (.5, 0, 1, 1))
        self.layouts = {"甲": (shared, wood), "乙": (shared, wood), "丙": (shared, missing),
                        "丁": (missing,), "戊": (missing,)}

    def with_components(self, digest="a" * 64, **kwargs):
        return PersonalInferenceEngine(self.base, component_layouts=self.layouts,
                                       component_metadata_fingerprint=digest, component_strength=1,
                                       boxes_relative_to_ink=True, **kwargs)

    def test_unusable_samples_do_not_leave_empty_reference_entries(self):
        samples = {**self.samples, "丙": np.full((96, 96), 255, dtype=np.uint8),
                   "丁": np.zeros((0, 0), dtype=np.uint8)}
        for engine in (PersonalInferenceEngine(self.base), self.with_components()):
            with self.subTest(components=engine.component_enabled):
                profile = engine.fit_style(samples)
                self.assertEqual(profile.reference_characters, ("乙", "甲"))
                self.assertEqual(profile.unique_characters, 2)
                path = self.root / "usable-style.json"
                profile.save(path)
                restored = engine.load_style(path)
                self.assertEqual(restored.reference_characters, ("乙", "甲"))
                self.assertIsNotNone(engine.infer(restored, "己")[0].glyph)

    def test_component_profile_roundtrip_preserves_pixels_and_provenance(self):
        engine = self.with_components()
        profile = engine.fit_style(self.samples)
        path = self.root / "style.json"
        profile.save(path)
        restored = engine.load_style(path)
        self.assertEqual(restored, profile)
        self.assertEqual(restored.reference_characters, ("乙", "甲"))
        self.assertEqual(restored.geometry_mode, "calibrated")
        self.assertEqual(restored.component_metadata_fingerprint, "a" * 64)

        targets = "丙己丙\U0010ffff"
        first = engine.infer(profile, targets)
        again = engine.infer(restored, targets)
        self.assertEqual([item.char for item in first], ["丙", "己", "\U0010ffff"])
        for before, after in zip(first, again):
            self.assertEqual(before.provenance, after.provenance)
            if before.glyph is not None:
                np.testing.assert_array_equal(before.glyph.image, after.glyph.image)
        self.assertEqual(first[0].provenance.method, "component")
        self.assertEqual(first[0].provenance.fallback, "partial_reference")
        self.assertEqual(first[0].provenance.matched_components[0].evidence, 2)
        self.assertEqual(first[0].provenance.matched_components[0].reference_chars, ("乙", "甲"))
        self.assertEqual(first[1].provenance.method, "analytical")
        self.assertEqual(first[1].provenance.fallback, "no_reference")
        self.assertIsNone(first[2].glyph)
        self.assertEqual(first[2].provenance.fallback, "unsupported_template")
        self.assertEqual(engine.suggest_samples(restored, "丙", "戊丁", max_samples=1), ["戊"])
        self.assertEqual(engine.suggest_samples(restored, "丙", {"戊", "丁"}, max_samples=1), ["丁"])

    def test_component_reference_labels_are_verified_and_optional_for_old_files(self):
        engine = self.with_components()
        path = self.root / "style.json"
        engine.fit_style(self.samples).save(path)
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["components"][0]["reference_chars"] = ["戊", "甲"]
        path.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "invalid component reference characters"):
            engine.load_style(path)
        for row in payload["components"]:
            row.pop("reference_chars")
        path.write_text(json.dumps(payload), encoding="utf-8")
        restored = engine.load_style(path)
        match = engine.infer(restored, "丙")[0].provenance.matched_components[0]
        self.assertEqual(match.evidence, 2)
        self.assertEqual(match.reference_chars, ())

    def test_legacy_base_profile_and_configuration_mismatch(self):
        initial = self.base.fit_style(self.samples)
        legacy = self.root / "legacy.json"
        initial.save(legacy)
        baseline = PersonalInferenceEngine(self.base, component_strength=.5)
        restored = baseline.load_style(legacy)
        self.assertFalse(restored.component_enabled)
        expected = self.base.generate_batch(initial, "丙")[0]
        actual = baseline.infer(restored, "丙")[0]
        self.assertEqual(actual.provenance.fallback, "none")
        np.testing.assert_array_equal(actual.glyph.image, expected.image)

        engine = self.with_components()
        with self.assertRaisesRegex(ValueError, "Rebuild the legacy"):
            engine.load_style(legacy)
        profile = self.root / "composite.json"
        engine.fit_style(self.samples).save(profile)
        for changed in (self.with_components(digest="b" * 64),
                        self.with_components(deformation_strength=.5),
                        self.with_components(geometry_mode="robust")):
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError, "configuration changed"):
                changed.load_style(profile)


if __name__ == "__main__":
    unittest.main()
