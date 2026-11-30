"""Transfer a writer's local component geometry without transplanting bitmap strokes."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np

from .base import GeneratedGlyph
from .personal import PersonalStyle, PersonalStyleEngine
from .personal_raster import SIZE, StyleGeometry, content_distance, handwriting_mask

Bounds = tuple[float, float, float, float]
ComponentKey = tuple[str, str]
_Y, _X = np.indices((SIZE, SIZE), dtype=np.float32)
_AREA = 18


@dataclass(frozen=True)
class ComponentBox:
    """Component label, structural role and normalized (left, top, right, bottom)."""

    component: str
    role: str
    bounds: Bounds

    def __post_init__(self):
        left, top, right, bottom = self.bounds
        if (not self.component or not self.role or not 0 <= left < right <= 1
                or not 0 <= top < bottom <= 1):
            raise ValueError("A component needs an identity, role, and nonempty normalized bounds")

    @property
    def key(self) -> ComponentKey:
        return self.component, self.role


@dataclass(frozen=True)
class ComponentAdjustment:
    """Local shift and stretch in units of the reference component's dimensions."""

    dx: float
    dy: float
    stretch_x: float
    stretch_y: float
    evidence: int
    weight: float
    reference_chars: tuple[str, ...] = ()


@dataclass(frozen=True)
class ComponentStyle:
    base_style: PersonalStyle
    components: Mapping[ComponentKey, ComponentAdjustment]


def _snap_splits(mask: np.ndarray, candidates: Sequence[ComponentBox], axis: int) -> dict[float, int]:
    # In a font raster, a low-ink valley helps position the structural split.
    # Never move it far enough to exchange component order.
    length = mask.shape[axis]
    projection = mask.sum(axis=1 - axis)
    positions = sorted({0., 1., *(box.bounds[index] for box in candidates for index in (1 - axis, 3 - axis))})
    raster_positions = {positions[0]: 0, positions[-1]: length}
    for index, position in enumerate(positions[1:-1], start=1):
        expected = position * length
        closest = min(position - positions[index - 1], positions[index + 1] - position)
        radius = max(1, round(min(.10, closest * .28) * length))
        left, right = max(1, round(expected) - radius), min(length - 1, round(expected) + radius)
        search = np.arange(left, right + 1)
        offset_penalty = np.abs(search - expected) * (max(1, projection.max()) * .04 / radius)
        score = projection[search] + offset_penalty
        raster_positions[position] = int(search[np.argmin(score)])
    return raster_positions


def align_component_boxes(reference: np.ndarray, ink_boxes: Sequence[ComponentBox]) -> tuple[ComponentBox, ...]:
    """Map approximate IDS proportions onto the ink bounds of a reference raster.

    This uses horizontal/vertical whitespace projections. It aligns regions,
    so nested or interleaved strokes can still cross the estimated boundaries.
    """
    if not ink_boxes:
        return ()
    x, y, width, height = cv2.boundingRect(reference)
    if min(width, height) < 8:
        return ()
    crop = reference[y:y + height, x:x + width]
    xs, ys = _snap_splits(crop, ink_boxes, 1), _snap_splits(crop, ink_boxes, 0)
    result = []
    for box in ink_boxes:
        left, top, right, bottom = box.bounds
        if xs[right] - xs[left] >= 8 and ys[bottom] - ys[top] >= 8:
            canvas_box = ((x + xs[left]) / SIZE, (y + ys[top]) / SIZE,
                          (x + xs[right]) / SIZE, (y + ys[bottom]) / SIZE)
            result.append(ComponentBox(box.component, box.role, canvas_box))
    return tuple(result)


class ComponentStyleEngine:
    """Add writer-local IDS component adjustments to the existing personal engine."""

    def __init__(
        self,
        base_engine: PersonalStyleEngine,
        layouts: Mapping[str, Sequence[ComponentBox]],
        *,
        boxes_relative_to_ink: bool = False,
    ):
        self.base_engine = base_engine
        self.layouts = layouts
        self.boxes_relative_to_ink = boxes_relative_to_ink
        self._glyph_boxes = lru_cache(maxsize=512)(self._get_boxes)

    @property
    def mode(self) -> str:
        return self.base_engine.mode

    def supports(self, char: str) -> bool:
        return self.base_engine.supports(char)

    def _get_boxes(self, char: str) -> tuple[ComponentBox, ...]:
        boxes = self.layouts.get(char, ())
        if not boxes or not self.supports(char):
            return ()
        if not self.boxes_relative_to_ink:
            return tuple(boxes)
        return align_component_boxes(self.base_engine.reference.raster(char), boxes)

    def component_keys(self, char: str, geometry: StyleGeometry) -> tuple[ComponentKey, ...]:
        """Return structurally usable component identities and roles for a glyph."""
        return tuple(sorted({box.key for box in self._usable_boxes(char, geometry)}))

    def _usable_boxes(self, char: str, geometry: StyleGeometry):
        for box in self._glyph_boxes(char):
            left, top, right, bottom = _registered_bounds(box, geometry)
            if min(right - left, bottom - top) >= 8:
                yield box

    def component_region(
        self, char: str, geometry: StyleGeometry, keys: Iterable[ComponentKey],
    ) -> np.ndarray:
        """Return registered target regions for the requested component keys."""
        selected = set(keys)
        region = np.zeros((SIZE, SIZE), dtype=bool)
        for box in self._glyph_boxes(char):
            if box.key not in selected:
                continue
            left, top, right, bottom = _registered_bounds(box, geometry)
            region |= (_X >= left) & (_X < right) & (_Y >= top) & (_Y < bottom)
        return region

    def fit_style(
        self,
        handwriting_images: Mapping[str, np.ndarray] | Iterable[tuple[str, np.ndarray]],
        *,
        base_style: PersonalStyle | None = None,
    ) -> ComponentStyle:
        samples = list(handwriting_images.items() if isinstance(handwriting_images, Mapping) else handwriting_images)
        base_style = base_style or self.base_engine.fit_style(samples)
        grouped = defaultdict(lambda: defaultdict(list))
        geometry = base_style.geometry

        for char, image in samples:
            try:
                boxes = self._glyph_boxes(char)
                if not boxes:
                    continue
                reference = content_distance(self.base_engine.reference.raster(char), geometry) > 0
                written = handwriting_mask(image)
            except ValueError:
                continue
            for box in boxes:
                bounds = _registered_bounds(box, geometry)
                offset = _measure(reference, written, bounds)
                if offset is not None:
                    grouped[box.key][char].append(offset)

        components = {}
        for key, by_char in grouped.items():
            observations = np.asarray([np.median(samples, axis=0) for samples in by_char.values()])
            estimate = np.median(observations, axis=0)
            if np.abs(estimate).max() < .006:
                continue
            variance = float(np.median(np.linalg.norm(observations - estimate, axis=1)))
            count = len(observations)
            weight = (count / (count + 1.0)) * (1 / (1 + variance / .12))
            components[key] = ComponentAdjustment(*map(float, estimate), count, weight, tuple(sorted(by_char)))
        return ComponentStyle(base_style, components)

    def generate_batch(
        self,
        style: ComponentStyle,
        target_chars: Iterable[str],
        progress_callback=None,
        *,
        deformation_strength: float = 1.0,
        component_strength: float = 1.0,
    ) -> list[GeneratedGlyph]:
        glyphs, _ = self.generate_with_report(
            style, target_chars, progress_callback, deformation_strength=deformation_strength,
            component_strength=component_strength,
        )
        return glyphs

    def generate_with_report(
        self,
        style: ComponentStyle,
        target_chars: Iterable[str],
        progress_callback=None,
        *,
        deformation_strength: float = 1.0,
        component_strength: float = 1.0,
    ) -> tuple[list[GeneratedGlyph], dict[str, dict[str, int | str]]]:
        if not 0 <= component_strength <= 1:
            raise ValueError("Component strength must be between zero and one")
        base = self.base_engine.generate_batch(
            style.base_style, target_chars, None, deformation_strength=deformation_strength,
        )
        rendered, report = [], {}
        for index, glyph in enumerate(base, start=1):
            boxes = self._glyph_boxes(glyph.char)
            usable = list(self._usable_boxes(glyph.char, style.base_style.geometry))
            available = [
                (box, style.components[box.key]) for box in usable if box.key in style.components
            ]
            image = glyph.image
            status = "no_reference" if not available else "disabled"
            if available and component_strength > 0:
                image, status = _deform(image, available, style.base_style.geometry, component_strength)
            rendered.append(GeneratedGlyph(glyph.char, glyph.unicode_code, image))
            report[glyph.char] = {"layout_components": len(boxes), "matched_components": len(available),
                                  "eligible_components": len(usable),
                                  "applied_components": len(available) if status == "applied" else 0,
                                  "component_status": status}
            if progress_callback:
                progress_callback(index, len(base))
        return rendered, report


def _registered_bounds(box: ComponentBox, geometry: StyleGeometry) -> Bounds:
    left, top, right, bottom = np.asarray(box.bounds) * SIZE
    center = (SIZE - 1) / 2
    mid_y = (top + bottom) / 2
    # Apply the reference's global horizontal scale and the local shear at the
    # center of this component, leaving vertical placement untouched.
    shift = geometry.shear * (mid_y - center)
    left = center + (left - center) * geometry.width_scale + shift
    right = center + (right - center) * geometry.width_scale + shift
    return max(0., left), top, min(float(SIZE), right), bottom


def _measure(reference: np.ndarray, written: np.ndarray, bounds: Bounds):
    left, top, right, bottom = bounds
    width, height = right - left, bottom - top
    if min(width, height) < 8:
        return None
    x, y = int(left), int(top)
    stop_x, stop_y = min(SIZE, round(right)), min(SIZE, round(bottom))
    # Exclude the center line of ambiguous neighboring components without
    # relying on the target writer having a clean inter-component gap.
    rx, ry = max(1, round(width * .04)), max(1, round(height * .04))
    area = np.s_[y + ry:stop_y - ry, x + rx:stop_x - rx]
    reference_points = np.argwhere(reference[area])
    writer_points = np.argwhere(written[area])
    if min(len(reference_points), len(writer_points)) < _AREA:
        return None
    if not .33 <= len(writer_points) / len(reference_points) <= 3.0:
        return None
    # Medians and interquartile spans downweight isolated grid marks and dots.
    ref_low, ref_center, ref_high = np.quantile(reference_points, [.15, .5, .85], axis=0)
    written_low, written_center, written_high = np.quantile(writer_points, [.15, .5, .85], axis=0)
    dy, dx = np.clip((written_center - ref_center) / (height, width), -.20, .20)
    sy, sx = np.clip((written_high - written_low) / np.maximum(3, ref_high - ref_low) - 1, -.22, .22)
    return dx, dy, sx, sy


def _falloff(axis: np.ndarray, low: float, high: float) -> np.ndarray:
    reach = min(10, (high - low) * .23)
    distance = np.maximum(low - axis, axis - high)
    weight = 1 - np.clip(distance / max(1, reach), 0, 1)
    return weight * weight * (3 - 2 * weight)


def _topology(image: np.ndarray) -> tuple[int, int]:
    ink = np.uint8(image < 128)
    _, _, foreground, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    _, _, background, _ = cv2.connectedComponentsWithStats(1 - ink, connectivity=4)
    x, y, width, height, area = background[1:].T
    interior = (x > 0) & (y > 0) & (x + width < image.shape[1]) & (y + height < image.shape[0])
    holes = np.count_nonzero(interior & (area >= 4))
    return int(np.count_nonzero(foreground[1:, cv2.CC_STAT_AREA] >= 4)), int(holes)


def _deform(image: np.ndarray, matches, geometry: StyleGeometry, strength: float) -> tuple[np.ndarray, str]:
    dx, dy, coverage = (np.zeros_like(_X) for _ in range(3))
    for box, adjustment in matches:
        left, top, right, bottom = _registered_bounds(box, geometry)
        width, height = right - left, bottom - top
        if min(width, height) < 8:
            continue
        window = _falloff(_X, left, right) * _falloff(_Y, top, bottom)
        dx += np.clip(adjustment.dx * width + adjustment.stretch_x * (_X - (left + right) / 2), -7, 7) * window * adjustment.weight
        dy += np.clip(adjustment.dy * height + adjustment.stretch_y * (_Y - (top + bottom) / 2), -7, 7) * window * adjustment.weight
        coverage += window
    np.maximum(coverage, 1, out=coverage)
    dx, dy = dx / coverage, dy / coverage
    if max(float(np.abs(dx).max()), float(np.abs(dy).max())) < .15:
        return image, "no_effect"
    # Limit the norm of the displacement gradient to reduce folding and sharp joins.
    dxy, dxx = np.gradient(dx)
    dyy, dyx = np.gradient(dy)
    gradient = np.sqrt(dxy ** 2 + dxx ** 2 + dyy ** 2 + dyx ** 2).max()
    strength *= min(1., .35 / max(1e-6, float(gradient)))
    topology = _topology(image)
    initial = np.count_nonzero(image < 128)
    for scale in (strength, strength * .5, strength * .25):
        moved = cv2.remap(image, _X - dx * scale, _Y - dy * scale, cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_CONSTANT, borderValue=255)
        area = np.count_nonzero(moved < 128)
        if .9 * initial <= area <= 1.1 * initial and _topology(moved) == topology:
            return (image, "no_effect") if np.array_equal(moved, image) else (moved, "applied")
    return image, "shape_guard"
