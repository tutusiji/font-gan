"""
PaddleOCR wrapper for text detection and recognition.

Handles both text-line detection and character-level recognition.
"""

import logging
from dataclasses import dataclass
from pathlib import Path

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


class OCRService:
    """PaddleOCR service for Chinese text detection and recognition."""

    def __init__(self, lang: str = "ch", use_gpu: bool = True):
        self.lang = lang
        self.use_gpu = use_gpu
        self._ocr = None

    def _get_ocr(self):
        """Lazy initialize PaddleOCR to avoid slow startup."""
        if self._ocr is None:
            from paddleocr import PaddleOCR
            self._ocr = PaddleOCR(
                use_angle_cls=True,
                lang=self.lang,
                use_gpu=self.use_gpu,
                show_log=False,
            )
        return self._ocr

    def detect_text(self, image: np.ndarray) -> list[TextRegion]:
        """Detect text regions in an image. Returns list of bounding boxes."""
        ocr = self._get_ocr()
        results = ocr.ocr(image, cls=True)

        regions = []
        if results and results[0]:
            for line in results[0]:
                bbox = np.array(line[0])
                text = line[1][0]
                confidence = line[1][1]
                regions.append(TextRegion(bbox=bbox, text=text, confidence=confidence))

        return regions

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
