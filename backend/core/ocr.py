"""
PaddleOCR wrapper for text detection and recognition.

Handles both text-line detection and character-level recognition.
"""

import logging
from bisect import bisect_right
from collections.abc import Sequence
from copy import copy
from dataclasses import dataclass
from threading import Lock

import cv2
import numpy as np

logger = logging.getLogger(__name__)


@dataclass
class TextRegion:
    """A detected text region in the image."""
    bbox: np.ndarray  # 4 corner points [4, 2]
    text: str
    confidence: float

    @property
    def x(self) -> int:
        return int(self.bbox[:, 0].min())

    @property
    def y(self) -> int:
        return int(self.bbox[:, 1].min())

    @property
    def width(self) -> int:
        return int(self.bbox[:, 0].max() - self.bbox[:, 0].min())

    @property
    def height(self) -> int:
        return int(self.bbox[:, 1].max() - self.bbox[:, 1].min())


@dataclass
class CharacterInfo:
    """A recognized character with its image and metadata."""
    char: str
    unicode_code: int
    image: np.ndarray  # Cropped character image (grayscale)
    confidence: float
    source_image: str  # Original image filename
    bbox: tuple  # (x, y, w, h)


@dataclass(frozen=True)
class AlignedCharacter:
    """One decoded token with its horizontal position in the input image."""

    char: str
    x: float
    confidence: float  # PaddleOCR's confidence for the complete line


def align_characters_to_cells(
    tokens: Sequence[AlignedCharacter], cell_bounds: Sequence[tuple[float, float]],
) -> list[AlignedCharacter | None]:
    """Assign tokens to ordered, occupied cell intervals [left, right) in pixels."""
    candidates: list[list[AlignedCharacter]] = [[] for _ in cell_bounds]
    starts = [left for left, _ in cell_bounds]
    for token in tokens:
        index = bisect_right(starts, token.x) - 1
        if index >= 0 and token.x < cell_bounds[index][1]:
            candidates[index].append(token)

    aligned = []
    for group in candidates:
        # A quote can share a grid cell with a Hanzi. Competing Hanzi require review.
        preferred = [token for token in group if _is_chinese(token.char)] or group
        aligned.append(preferred[0] if len(preferred) == 1 else None)
    return aligned


def _all_ctc_positions(text, selection):
    """Keep punctuation and Latin tokens normally skipped by Paddle's word grouping."""
    return [list(text)], [np.flatnonzero(selection).tolist()], ["tokens"]


class OCRService:
    """PaddleOCR service for Chinese text detection and recognition."""

    def __init__(self, lang: str = "ch", *, cpu_threads: int | None = None,
                 isolated_glyphs: bool = False):
        self.lang = lang
        self._cpu_threads = cpu_threads
        self._isolated_glyphs = isolated_glyphs
        self._ocr = None
        self._aligned_recognizer = None
        self._predictor_lock = Lock()

    def _get_ocr(self):
        """Lazy initialize PaddleOCR to avoid slow startup."""
        if self._ocr is None:
            from paddleocr import PaddleOCR
            options = {}
            if self._cpu_threads is not None:
                options["cpu_threads"] = self._cpu_threads
            if self._isolated_glyphs:
                options.update(enable_mkldnn=True, rec_image_shape="3,48,80", rec_batch_num=16)
            self._ocr = PaddleOCR(
                use_angle_cls=not self._isolated_glyphs,
                lang=self.lang,
                show_log=False,
                **options,
            )
        return self._ocr

    def detect_text(self, image: np.ndarray) -> list[TextRegion]:
        """Detect text regions in an image. Returns list of bounding boxes."""
        with self._predictor_lock:
            results = self._get_ocr().ocr(image, cls=True)

        regions = []
        if results and results[0]:
            for line in results[0]:
                bbox = np.array(line[0])
                text = line[1][0]
                confidence = line[1][1]
                regions.append(TextRegion(bbox=bbox, text=text, confidence=confidence))

        return regions

    def recognize_crop(self, image: np.ndarray) -> tuple[str, float] | None:
        """Recognize a crop that already defines the text region."""
        if image.size == 0:
            return None

        with self._predictor_lock:
            ocr = self._get_ocr()
            results = ocr.ocr(image, det=False, cls=not self._isolated_glyphs)
        if not results or not results[0]:
            return None

        text, confidence = results[0][0]
        # PaddleOCR only applies its confidence cutoff when detection is active.
        if text and confidence >= ocr.drop_score:
            return text, float(confidence)
        return None

    def recognize_crops(self, images: list[np.ndarray]) -> list[tuple[str, float] | None]:
        """Recognize preselected, nonempty BGR crops in one Paddle batch."""
        if not images:
            return []
        with self._predictor_lock:
            ocr = self._get_ocr()
            (results,) = ocr.ocr(images, det=False, cls=not self._isolated_glyphs)
        if len(results) != len(images):
            raise ValueError("OCR returned an unexpected number of glyphs")
        return [(text, float(confidence)) if text and confidence >= ocr.drop_score else None
                for text, confidence in results]

    def recognize_aligned_line(self, image: np.ndarray) -> list[AlignedCharacter]:
        """Recognize an upright horizontal row without detection or rotation."""
        if image.size == 0:
            return []

        row = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR) if image.ndim == 2 else image
        with self._predictor_lock:
            if self._aligned_recognizer is None:
                # Share the predictor but keep the usual recognition output unchanged.
                recognizer = copy(self._get_ocr().text_recognizer)
                recognizer.return_word_box = True
                recognizer.postprocess_op = copy(recognizer.postprocess_op)
                recognizer.postprocess_op.get_word_info = _all_ctc_positions
                self._aligned_recognizer = recognizer
            records, _ = self._aligned_recognizer([row])

        if not records or not records[0][0]:
            return []
        _, confidence, (steps, groups, columns, _) = records[0]
        if steps <= 0 or not 0 <= confidence <= 1:
            return []

        width = row.shape[1]
        return [
            AlignedCharacter(char, (column + 0.5) * width / steps, float(confidence))
            for group, positions in zip(groups, columns, strict=True)
            for char, column in zip(group, positions, strict=True)
            # PaddleOCR scales steps to the unpadded part of the recognizer input.
            if 0 <= column + 0.5 < steps
        ]

    def recognize_characters(self, image: np.ndarray, source_name: str = "") -> list[CharacterInfo]:
        """
        Full pipeline: detect text lines, then recognize individual characters.

        For Chinese, PaddleOCR works at text-line level. We need to further
        segment each line into individual characters.
        """
        regions = self.detect_text(image)
        characters = []

        for region in regions:
            # Crop the text line region
            x, y, w, h = region.x, region.y, region.width, region.height
            # Add some padding
            pad = 5
            x1 = max(0, x - pad)
            y1 = max(0, y - pad)
            x2 = min(image.shape[1], x + w + pad)
            y2 = min(image.shape[0], y + h + pad)
            line_img = image[y1:y2, x1:x2]

            # Match each character in the recognized text to its position
            text = region.text
            if not text:
                continue

            # Estimate character positions by dividing the line equally
            char_count = len(text)
            if char_count == 0:
                continue

            line_w = x2 - x1
            char_w = line_w // char_count

            for i, char in enumerate(text):
                if not _is_chinese(char):
                    continue

                # Extract character image
                cx1 = i * char_w
                cx2 = (i + 1) * char_w
                char_img = line_img[:, cx1:cx2]

                if char_img.size == 0:
                    continue

                # Convert to grayscale
                if len(char_img.shape) == 3:
                    char_gray = cv2.cvtColor(char_img, cv2.COLOR_BGR2GRAY)
                else:
                    char_gray = char_img

                characters.append(CharacterInfo(
                    char=char,
                    unicode_code=ord(char),
                    image=char_gray,
                    confidence=region.confidence,
                    source_image=source_name,
                    bbox=(x1 + cx1, y1, char_w, y2 - y1),
                ))

        return characters

    def extract_style_samples(
        self, image: np.ndarray, source_name: str = ""
    ) -> dict[str, CharacterInfo]:
        """
        Extract unique character samples from an image for style reference.

        Returns a dict mapping character -> CharacterInfo (keeps highest confidence
        duplicate for each character).
        """
        chars = self.recognize_characters(image, source_name)

        # Deduplicate: keep highest confidence for each character
        best = {}
        for c in chars:
            if c.char not in best or c.confidence > best[c.char].confidence:
                best[c.char] = c

        return best


def _is_chinese(char: str) -> bool:
    """Check if a character is a CJK unified ideograph."""
    code = ord(char)
    return (
        (0x4E00 <= code <= 0x9FFF)   # CJK Unified Ideographs
        or (0x3400 <= code <= 0x4DBF)  # CJK Extension A
        or (0x20000 <= code <= 0x2A6DF)  # CJK Extension B
    )
