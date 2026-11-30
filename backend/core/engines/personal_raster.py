"""Reference rendering and bounded style transforms for handwriting glyphs."""

from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from itertools import product
from pathlib import Path

import cv2
import numpy as np
from fontTools.ttLib import TTFont
from PIL import ImageFont

SIZE = 128
INK_EXTENT = 102


@dataclass(frozen=True)
class StyleGeometry:
    width_scale: float
    shear: float
    stroke_shift: float


class ReferenceRasterizer:
    """Rasterize only Unicode characters present in the chosen reference font."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        with self.path.open("rb") as file:
            digest = sha256()
            for chunk in iter(lambda: file.read(1024 * 1024), b""):
                digest.update(chunk)
            self.fingerprint = digest.hexdigest()
        with TTFont(self.path, fontNumber=0) as font:
            self._codepoints = frozenset(
                code for code, glyph in (font.getBestCmap() or {}).items() if glyph != ".notdef"
            )
        self._font = ImageFont.truetype(str(self.path), size=INK_EXTENT)
        self.raster = lru_cache(maxsize=256)(self._raster)

    def supports(self, char: str) -> bool:
        return len(char) == 1 and not char.isspace() and ord(char) in self._codepoints

    def _raster(self, char: str) -> np.ndarray:
        if not self.supports(char):
            raise ValueError(f"Reference font does not contain {char!r}")
        mask = self._font.getmask(char, "L")
        height, width = mask.size[1], mask.size[0]
        if not width or not height:
            raise ValueError(f"Reference glyph {char!r} is blank")
        ink = np.asarray(mask, dtype=np.uint8).reshape(height, width)
        return _centered_mask(ink >= 128)


def handwriting_mask(image: np.ndarray) -> np.ndarray:
    """Normalize grayscale dark ink on paper or a zero-padded annotation crop."""
    if not isinstance(image, np.ndarray) or image.dtype != np.uint8 or image.ndim not in (2, 3) or not image.size:
        raise ValueError("A handwriting sample must be a grayscale or BGR uint8 image")
    if image.ndim == 3:
        if image.shape[2] != 3:
            raise ValueError("A color handwriting sample must use BGR")
        image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    # The existing annotation normalization puts a grayscale crop in a black frame.
    if not (image[0].any() or image[-1].any() or image[:, 0].any() or image[:, -1].any()):
        x, y, w, h = cv2.boundingRect(image)
        image = image[y:y + h, x:x + w]
    if not image.size or np.ptp(image) < 8:
        raise ValueError("The handwriting sample is blank")
    _, ink = cv2.threshold(image, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    return _centered_mask(ink != 0)


def _centered_mask(ink: np.ndarray) -> np.ndarray:
    mask = np.uint8(ink)
    x, y, width, height = cv2.boundingRect(mask)
    if not width or not height:
        raise ValueError("The glyph is blank")
    scale = INK_EXTENT / max(width, height)
    size = max(1, round(width * scale)), max(1, round(height * scale))
    resize_mode = cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
    resized = cv2.resize(mask[y:y + height, x:x + width].astype(np.float32), size, interpolation=resize_mode)
    centered = np.zeros((SIZE, SIZE), dtype=np.uint8)
    left, top = (SIZE - size[0]) // 2, (SIZE - size[1]) // 2
    centered[top:top + size[1], left:left + size[0]] = resized >= .5
    if not centered.any():
        raise ValueError("No ink survived glyph normalization")
    return centered


def _shear(mask: np.ndarray) -> float:
    moments = cv2.moments(mask, binaryImage=True)
    return moments["mu11"] / max(1, moments["mu02"])


def _stroke_radius(mask: np.ndarray) -> float:
    distances = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    ridge = (distances > 0) & (distances >= cv2.dilate(distances, np.ones((3, 3), np.uint8)))
    return float(np.median(distances[ridge])) if ridge.any() else 0.0


def _affine(mask: np.ndarray, width: float, shear: float) -> np.ndarray:
    center = (SIZE - 1) / 2
    matrix = np.float32([[width, shear, center * (1 - width - shear)], [0, 1, 0]])
    warped = cv2.warpAffine(mask.astype(np.float32), matrix, (SIZE, SIZE), flags=cv2.INTER_LINEAR)
    warped = np.uint8(warped >= .5)
    return warped if warped.any() else mask


def estimate_geometry(pairs: list[tuple[np.ndarray, np.ndarray]]) -> StyleGeometry:
    """Fit a robust global scale, horizontal slant and stroke radius shift."""
    widths, shears = [], []
    for reference, handwritten in pairs:
        _, _, rw, rh = cv2.boundingRect(reference)
        _, _, hw, hh = cv2.boundingRect(handwritten)
        # Extremely thin strokes and compact punctuation offer weak shape evidence.
        if min(rw, rh, hw, hh) < INK_EXTENT * .18:
            continue
        widths.append(np.clip((hw / hh) / (rw / rh), .72, 1.18))
        shears.append(np.clip(_shear(handwritten) - _shear(reference), -.17, .17))
    width = float(np.median(widths)) if widths else 1.0
    shear = float(np.median(shears)) if shears else 0.0
    stroke_shifts = [
        _stroke_radius(handwritten) - _stroke_radius(_affine(reference, width, shear))
        for reference, handwritten in pairs
    ]
    return StyleGeometry(width, shear, float(np.clip(np.median(stroke_shifts), -1.0, 2.0)))


def calibrate_geometry(grouped: dict[str, list[tuple[np.ndarray, np.ndarray]]]) -> StyleGeometry:
    """Choose low-dimensional parameters by paired overlap on the writer's support only."""
    # Favor varied characters, even when an input contains many repeats of one glyph.
    identities = sorted(grouped)
    if len(identities) > 48:
        indices = np.rint(np.linspace(0, len(identities) - 1, 48)).astype(int)
        identities = [identities[index] for index in indices]
    examples = [(grouped[char][0][0], grouped[char][:3]) for char in identities]
    initial = estimate_geometry([pairs[0] for _, pairs in examples])
    if len(identities) < 2:
        return initial

    def score(geometry):
        weighted = []
        for reference, targets in examples:
            mask = content_distance(reference, geometry) > 0
            if not mask.any():
                weighted.append(0.0)
                continue
            candidate = _centered_mask(mask) != 0
            scores = []
            for _, handwritten in targets:
                truth = handwritten != 0
                scores.append(np.count_nonzero(candidate & truth) / np.count_nonzero(candidate | truth))
            weighted.append(np.mean(scores))
        return float(np.mean(weighted))

    best, best_score = initial, score(initial)
    settings = product((.75, .85, .95, 1., 1.05, 1.15), (-.125, 0., .125), (-1., 0., 1., 2.))
    for values in settings:
        trial = StyleGeometry(*values)
        value = score(trial)
        if value > best_score:
            best, best_score = trial, value
    return best


def content_distance(mask: np.ndarray, geometry: StyleGeometry) -> np.ndarray:
    """Positive distance is inside transformed reference strokes, in pixels."""
    adjusted = _affine(mask, geometry.width_scale, geometry.shear)
    foreground = cv2.distanceTransform(adjusted, cv2.DIST_L2, 5)
    background = cv2.distanceTransform(1 - adjusted, cv2.DIST_L2, 5)
    signed = foreground - background
    # Subtract the half-pixel gap at the binary boundary before applying stroke weight.
    centered = signed - np.copysign(.5, signed)
    # A thin reference stroke must retain an ink core after global thinning.
    stroke_shift = max(geometry.stroke_shift, .25 - float(centered.max()))
    return np.clip(centered + stroke_shift, -12, 12).astype(np.float32)
