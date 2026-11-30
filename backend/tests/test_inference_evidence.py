"""Regression tests for auditable personal-inference evidence."""

import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.engines.inference import InferenceEngine
from core.engines.inference_evidence import assess_personal_style, fingerprint_samples
from core.engines.personal import PersonalStyleEngine
from core.engines.personal_inference import PersonalInferenceEngine
from core.engines.personal_raster import handwriting_mask
from core.font_builder import build_ttf
from core.inference_workflow import PersonalInferenceConfig


def rectangle(left, top, right, bottom):
    return [(left, top), (right, top), (right, bottom), (left, bottom)]


class RecordingInferenceEngine:
    """Structural inference-engine spy that records support and predictions."""

    def __init__(self, delegate, *, omit_first_prediction=False):
        self.delegate = delegate
        self.omit_first_prediction = omit_first_prediction
        self.fit_samples = None
        self.inference_targets = None
        self.inference_results = None

    @property
    def base_mode(self):
        return self.delegate.base_mode

    def supports(self, char):
        return self.delegate.supports(char)

    def fit_style(self, samples):
        self.fit_samples = list(samples)
        return self.delegate.fit_style(self.fit_samples)

    def load_style(self, path):
        return self.delegate.load_style(path)

    def infer(self, profile, target_chars, progress_callback=None):
        self.inference_targets = list(target_chars)
        self.inference_results = self.delegate.infer(
            profile, self.inference_targets, progress_callback,
        )
        if self.omit_first_prediction and self.inference_results:
            return self.inference_results[1:]
        return self.inference_results


class InferenceEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._temporary = tempfile.TemporaryDirectory()
        root = Path(cls._temporary.name)
        cls.labels = tuple("甲乙丙丁戊己庚辛")
        build_ttf(
            {
                char: [rectangle(10, 12, 38 + index, 74),
                       rectangle(54, 15 + index, 86, 80)]
                for index, char in enumerate(cls.labels)
            },
            root / "rectangles.ttf",
        )
        base = PersonalStyleEngine(root / "rectangles.ttf")
        cls.engine = PersonalInferenceEngine(base)
        cls.samples = {
            char: np.uint8(1 - base.reference.raster(char)) * 255
            for char in cls.labels
        }

    @classmethod
    def tearDownClass(cls):
        cls._temporary.cleanup()

    def assert_no_calibrated_style_fidelity(self, assessment):
        self.assertIsNone(assessment["style_fidelity_score"])
        self.assertEqual(assessment["style_fidelity_status"], "not_calibrated")

    def test_fingerprint_is_order_independent_and_tracks_duplicates_pixels_and_labels(self):
        first = self.samples[self.labels[0]]
        second = self.samples[self.labels[1]]
        entries = [(self.labels[0], first), (self.labels[1], second)]
        baseline = fingerprint_samples(entries)

        self.assertEqual(fingerprint_samples(list(reversed(entries))), baseline)
        self.assertNotEqual(fingerprint_samples(entries + [entries[0]]), baseline)

        changed_pixels = first.copy()
        changed_pixels[0, 0] = 255 - changed_pixels[0, 0]
        self.assertNotEqual(
            fingerprint_samples([(self.labels[0], changed_pixels), entries[1]]), baseline,
        )
        self.assertNotEqual(
            fingerprint_samples([(self.labels[2], first), entries[1]]), baseline,
        )

    def test_fewer_than_five_supported_characters_are_insufficient(self):
        samples = {char: self.samples[char] for char in self.labels[:4]}
        assessment = assess_personal_style(self.engine, samples)

        self.assertEqual(assessment["assessment_status"], "insufficient_data")
        self.assertEqual(assessment["evidence_characters"], 4)
        self.assertIsNone(assessment["shape_iou_mean"])
        self.assertIsNone(assessment["shape_iou_ci95"])
        self.assert_no_calibrated_style_fidelity(assessment)

    def test_invalid_crops_do_not_satisfy_the_minimum_evidence_count(self):
        samples = [(char, self.samples[char]) for char in self.labels[:4]]
        samples.extend([
            (self.labels[4], np.full((96, 96), 255, dtype=np.uint8)),
            (self.labels[5], np.zeros((0, 0), dtype=np.uint8)),
            (self.labels[6], np.zeros((96, 96), dtype=np.float32)),
        ])
        spy = RecordingInferenceEngine(self.engine)

        assessment = assess_personal_style(spy, samples)

        self.assertEqual(assessment["assessment_status"], "insufficient_data")
        self.assertEqual(assessment["evidence_characters"], 4)
        self.assertIsNone(assessment["shape_iou_mean"])
        self.assertIsNone(spy.fit_samples)
        self.assert_no_calibrated_style_fidelity(assessment)

    def test_blank_duplicate_cannot_replace_valid_holdout_evidence(self):
        baseline = assess_personal_style(self.engine, self.samples)
        samples = [(char, np.full_like(image, 255)) for char, image in self.samples.items()]
        samples.extend(self.samples.items())
        spy = RecordingInferenceEngine(self.engine)

        assessment = assess_personal_style(spy, samples)

        self.assertEqual(assessment, baseline)
        held_out = set(spy.inference_targets)
        self.assertFalse(held_out.intersection(char for char, _ in spy.fit_samples))
        self.assertEqual(len(spy.fit_samples), len(self.labels) - len(held_out))
        for _, image in spy.fit_samples:
            self.assertGreater(np.ptp(image), 0)

    def test_unsupported_samples_are_not_passed_to_the_support_fit(self):
        samples = list(self.samples.items()) + [("外", self.samples[self.labels[0]])]
        spy = RecordingInferenceEngine(self.engine)

        assessment = assess_personal_style(spy, samples)

        self.assertEqual(assessment["assessment_status"], "estimated")
        self.assertEqual(assessment["evidence_characters"], len(self.labels))
        self.assertNotIn("外", {char for char, _ in spy.fit_samples})
        self.assertEqual(len(spy.fit_samples), assessment["support_characters"])

    def test_held_out_character_excludes_every_duplicate_support_instance(self):
        spy = RecordingInferenceEngine(self.engine)
        repeated_samples = [
            (char, self.samples[char])
            for char in self.labels
            for _ in range(2)
        ]

        assessment = assess_personal_style(spy, repeated_samples)

        self.assertEqual(assessment["assessment_status"], "estimated")
        self.assertTrue(spy.inference_targets)
        held_out = set(spy.inference_targets)
        support_counts = Counter(char for char, _ in spy.fit_samples)
        self.assertFalse(held_out.intersection(support_counts))
        self.assertEqual(
            support_counts,
            Counter({char: 2 for char in self.labels if char not in held_out}),
        )
        self.assertEqual(assessment["holdout_characters"], len(held_out))
        self.assert_no_calibrated_style_fidelity(assessment)

    def test_missing_inference_result_scores_zero_and_stays_in_denominator(self):
        spy = RecordingInferenceEngine(self.engine, omit_first_prediction=True)
        samples = {char: self.samples[char] for char in self.labels}

        assessment = assess_personal_style(spy, samples)

        self.assertEqual(assessment["assessment_status"], "estimated")
        self.assertEqual(assessment["holdout_characters"], len(spy.inference_targets))
        self.assertGreater(len(spy.inference_targets), 1)
        returned = {item.char: item for item in spy.inference_results[1:]}
        self.assertNotIn(spy.inference_targets[0], returned)
        expected_scores = []
        for char in spy.inference_targets:
            item = returned.get(char)
            if item is None or item.glyph is None:
                expected_scores.append(0.0)
                continue
            expected = handwriting_mask(samples[char]) != 0
            actual = np.asarray(item.glyph.image) < 128
            union = np.count_nonzero(expected | actual)
            expected_scores.append(
                float(np.count_nonzero(expected & actual) / union) if union else 0.0
            )
        self.assertAlmostEqual(
            assessment["shape_iou_mean"], sum(expected_scores) / len(spy.inference_targets),
        )
        self.assert_no_calibrated_style_fidelity(assessment)

    def test_inference_engine_protocol_is_satisfied_structurally(self):
        spy = RecordingInferenceEngine(self.engine)
        self.assertIsInstance(self.engine, InferenceEngine)
        self.assertIsInstance(spy, InferenceEngine)


class PersonalInferenceConfigTests(unittest.TestCase):
    def test_from_environment_uses_the_supplied_mapping(self):
        environment = {
            "FONTGEN_REFERENCE_FONT": "C:/fonts/reference.ttf",
            "FONTGEN_SHARED_CHECKPOINT": "C:/models/shared.pt",
            "FONTGEN_MODEL_DEVICE": "cuda:0",
            "FONTGEN_COMPONENT_DICTIONARY": "C:/data/components.json",
            "FONTGEN_COMPONENT_STRENGTH": "0.4",
            "FONTGEN_DEFORMATION_STRENGTH": "0.7",
            "FONTGEN_MAX_STYLE_REFERENCES": "48",
            "FONTGEN_GEOMETRY_MODE": "robust",
        }

        config = PersonalInferenceConfig.from_environment(environ=environment)

        self.assertEqual(config.reference_font, Path(environment["FONTGEN_REFERENCE_FONT"]))
        self.assertEqual(config.shared_checkpoint, Path(environment["FONTGEN_SHARED_CHECKPOINT"]))
        self.assertEqual(config.device, "cuda:0")
        self.assertEqual(config.dictionary_path, Path(environment["FONTGEN_COMPONENT_DICTIONARY"]))
        self.assertEqual(config.component_strength, 0.4)
        self.assertEqual(config.deformation_strength, 0.7)
        self.assertEqual(config.max_style_references, 48)
        self.assertEqual(config.geometry_mode, "robust")

    def test_from_environment_rejects_nan_and_out_of_range_strengths(self):
        base_environment = {"FONTGEN_REFERENCE_FONT": "C:/fonts/reference.ttf"}
        cases = (
            ("FONTGEN_COMPONENT_STRENGTH", "nan"),
            ("FONTGEN_COMPONENT_STRENGTH", "-0.01"),
            ("FONTGEN_COMPONENT_STRENGTH", "1.01"),
            ("FONTGEN_DEFORMATION_STRENGTH", "nan"),
            ("FONTGEN_DEFORMATION_STRENGTH", "-0.01"),
            ("FONTGEN_DEFORMATION_STRENGTH", "1.01"),
        )
        for variable, value in cases:
            with self.subTest(variable=variable, value=value):
                environment = {**base_environment, variable: value}
                with self.assertRaises(ValueError):
                    PersonalInferenceConfig.from_environment(environ=environment)


if __name__ == "__main__":
    unittest.main()
