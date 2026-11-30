"""Exercise crop recognition without loading OCR models."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.ocr import AlignedCharacter, OCRService, align_characters_to_cells


class CropRecognitionTests(unittest.TestCase):
    def setUp(self):
        self.service = OCRService()
        self.image = np.full((24, 20, 3), 255, dtype=np.uint8)

    def test_preselected_crop_skips_detection(self):
        engine = Mock(drop_score=0.5)
        engine.ocr.return_value = [[("汉", np.float32(0.75))]]

        with patch.object(self.service, "_get_ocr", return_value=engine):
            text, confidence = self.service.recognize_crop(self.image)

        self.assertEqual(text, "汉")
        self.assertIsInstance(confidence, float)
        self.assertEqual(confidence, 0.75)
        engine.ocr.assert_called_once_with(self.image, det=False, cls=True)

    def test_missing_or_empty_result_returns_none(self):
        for output in ([], [None], [[]], [[("", 0.0)]]):
            with self.subTest(output=output):
                engine = Mock()
                engine.ocr.return_value = output
                with patch.object(self.service, "_get_ocr", return_value=engine):
                    self.assertIsNone(self.service.recognize_crop(self.image))

    def test_low_confidence_result_returns_none(self):
        engine = Mock(drop_score=0.5)
        engine.ocr.return_value = [[("汉", 0.49)]]

        with patch.object(self.service, "_get_ocr", return_value=engine):
            self.assertIsNone(self.service.recognize_crop(self.image))

    def test_empty_crop_does_not_initialize_model(self):
        with patch.object(self.service, "_get_ocr") as get_ocr:
            self.assertIsNone(self.service.recognize_crop(self.image[:0]))
            get_ocr.assert_not_called()


class FakeTextRecognizer:
    """Use the same result shape as PaddleOCR without loading any model."""

    def __init__(self, text, confidence, selection):
        self.text = text
        self.confidence = confidence
        self.selection = selection
        self.return_word_box = False
        self.postprocess_op = SimpleNamespace(get_word_info=Mock())
        self.inputs = []

    def __call__(self, images):
        self.inputs.extend(images)
        groups, columns, states = self.postprocess_op.get_word_info(self.text, self.selection)
        return [(self.text, self.confidence, (len(self.selection) / 2, groups, columns, states))], 0


class AlignedRecognitionTests(unittest.TestCase):
    def test_line_uses_ctc_positions_in_original_image_without_angle_detection(self):
        selection = np.zeros(16, dtype=bool)
        selection[[0, 1, 4, 7, 10]] = True
        original = FakeTextRecognizer("甲，a乙字", 0.75, selection)
        engine = Mock(text_recognizer=original)
        image = np.full((30, 80), 255, dtype=np.uint8)
        service = OCRService()

        with patch.object(service, "_get_ocr", return_value=engine):
            tokens = service.recognize_aligned_line(image)

        self.assertEqual(tokens, [
            AlignedCharacter("甲", 5, 0.75), AlignedCharacter("，", 15, 0.75),
            AlignedCharacter("a", 45, 0.75), AlignedCharacter("乙", 75, 0.75),
        ])
        self.assertEqual(original.inputs[0].shape, (30, 80, 3))
        engine.ocr.assert_not_called()
        self.assertFalse(original.return_word_box)
        original.postprocess_op.get_word_info.assert_not_called()

    def test_empty_input_skips_model_and_invalid_line_confidence_drops_tokens(self):
        service = OCRService()
        image = np.full((30, 80), 255, dtype=np.uint8)
        original = FakeTextRecognizer("甲", float("nan"), np.array([True, False]))
        engine = Mock(text_recognizer=original)

        with patch.object(service, "_get_ocr", return_value=engine) as get_ocr:
            self.assertEqual(service.recognize_aligned_line(image[:0]), [])
            get_ocr.assert_not_called()
            self.assertEqual(service.recognize_aligned_line(image), [])


class AlignCharactersToCellsTests(unittest.TestCase):
    def test_punctuation_and_latin_keep_their_cells_without_shifting_hanzi(self):
        first, punctuation, second, latin, last = [
            AlignedCharacter(char, x, 0.8)
            for char, x in [("甲", 4), ("，", 16), ("乙", 24), ("Z", 42), ("丙", 52)]
        ]
        self.assertEqual(align_characters_to_cells(
            [first, punctuation, second, latin, last],
            [(0, 10), (10, 20), (20, 30), (40, 50), (50, 60)],
        ), [first, punctuation, second, latin, last])

    def test_co_located_quote_yields_to_hanzi_and_conflicting_hanzi_stay_blank(self):
        first, quote, repeat, left, right, outside = [
            AlignedCharacter(char, x, 0.8)
            for char, x in [("甲", 3), ("“", 7), ("甲", 11), ("乙", 24), ("丙", 27), ("丁", 34)]
        ]
        self.assertEqual(align_characters_to_cells(
            [first, quote, repeat, left, right, outside],
            [(0, 10), (10, 20), (20, 30), (40, 50)],
        ), [first, repeat, None, None])

    def test_shared_boundary_belongs_only_to_the_next_cell(self):
        token = AlignedCharacter("甲", 10, 0.8)
        self.assertEqual(align_characters_to_cells([token], [(0, 10), (10, 20)]), [None, token])
