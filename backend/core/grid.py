"""Locate and crop cells from a ruled handwriting panel."""

from dataclasses import dataclass, field
from typing import Literal, Sequence

import cv2
import numpy as np

RuleColor = Literal["neutral", "red", "green"]
RowLayout = Literal["continuous", "guttered"]

_MAX_WORKING_SIDE = 2048
_MAX_CELLS = 6400


@dataclass(frozen=True)
class GridCell:
    """A rectified cell and its position in the unmodified source image.

    ink_bbox is a tighter annotation candidate when significant ink is present.
    bbox and source_quad retain the full cell geometry.
    """

    row: int
    column: int
    bbox: tuple[int, int, int, int]
    source_quad: tuple[tuple[float, float], ...]
    occupied: bool
    ink_bbox: tuple[int, int, int, int] | None
    image: np.ndarray = field(repr=False)


@dataclass(frozen=True)
class GridRow:
    """A horizontal sequence of fixed-width cells with and without printed rules."""

    index: int
    image: np.ndarray = field(repr=False)
    original_image: np.ndarray = field(repr=False)
    cells: list[GridCell]


@dataclass(frozen=True)
class GridDetection:
    """Rows and columns in geometric image order, including empty cells."""

    columns: int
    rows: list[GridRow]


def detect_grid(
    image: np.ndarray,
    *,
    corners: Sequence[Sequence[float]] | None = None,
    rule_color: RuleColor = "neutral",
    row_layout: RowLayout = "continuous",
) -> GridDetection:
    """Detect a ruled panel given source corners in top-left clockwise order.

    Without corners, use the full image as an axis-aligned panel. Cell positions
    refer to the input image, while row images are grayscale rectified crops.
    """
    if (not isinstance(image, np.ndarray) or image.dtype != np.uint8
            or not (image.ndim == 2 or (image.ndim == 3 and image.shape[2] == 3))
            or not image.size):
        raise ValueError("Grid detection requires a grayscale or BGR uint8 image")
    if rule_color not in ("neutral", "red", "green"):
        raise ValueError("Unsupported grid rule color")
    if row_layout not in ("continuous", "guttered"):
        raise ValueError("Unsupported grid row layout")
    if rule_color != "neutral" and image.ndim != 3:
        raise ValueError("Colored grid detection requires a color image")

    panel, panel_to_source = _rectify(image, corners)
    gray = cv2.cvtColor(panel, cv2.COLOR_BGR2GRAY) if panel.ndim == 3 else panel
    threshold_size = max(15, round(min(gray.shape) * .07) | 1)
    ink = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C,
                                cv2.THRESH_BINARY_INV, threshold_size, 9)
    color_mask = _colored_rules(panel, rule_color) if rule_color != "neutral" else None
    ruling = ink if color_mask is None else color_mask

    if row_layout == "guttered":
        row_bands, row_height = _guttered_rows(ruling)
    else:
        row_edges, row_height = _line_curves(ruling)
        row_bands = list(zip(row_edges[:-1], row_edges[1:]))
    col_edges, col_width = _line_curves(ruling.T.copy())
    columns = len(col_edges) - 1
    if columns * len(row_bands) > _MAX_CELLS:
        raise ValueError("Grid has too many cells to process")

    cell_size = (round(col_width), round(row_height))
    minimum_cell_area = col_width * row_height * .45
    rows = []
    for row_index, (top, bottom) in enumerate(row_bands, start=1):
        cells = []
        originals = []
        for col_index, (left, right) in enumerate(zip(col_edges[:-1], col_edges[1:]), start=1):
            cell_corners = np.float32([
                _intersection(top, left), _intersection(top, right),
                _intersection(bottom, right), _intersection(bottom, left),
            ])
            if cv2.contourArea(cell_corners, oriented=True) < minimum_cell_area:
                raise ValueError("Grid cell boundaries overlap. Check the panel corners and row layout.")
            original, cleaned, occupied, ink_corners = _extract_cell(gray, ink, color_mask, cell_corners, cell_size)
            source_quad = _project_points(cell_corners, panel_to_source, image.shape[:2])
            ink_bbox = None
            if ink_corners is not None:
                ink_quad = _project_points(ink_corners, panel_to_source, image.shape[:2])
                ink_bbox = cv2.boundingRect(ink_quad)
            cells.append(GridCell(
                row=row_index, column=col_index, bbox=cv2.boundingRect(source_quad),
                source_quad=tuple(map(tuple, source_quad.tolist())),
                occupied=occupied, ink_bbox=ink_bbox, image=cleaned,
            ))
            originals.append(original)
        rows.append(GridRow(row_index, np.hstack([cell.image for cell in cells]), np.hstack(originals), cells))
    return GridDetection(columns, rows)


def _rectify(image, corners):
    source_height, source_width = image.shape[:2]
    if min(source_height, source_width) < 40:
        raise ValueError("The writing panel is too small to detect")
    if corners is None:
        if max(source_width, source_height) <= _MAX_WORKING_SIDE:
            return image, np.eye(3)
        corners = [(0, 0), (source_width - 1, 0), (source_width - 1, source_height - 1), (0, source_height - 1)]
    try:
        quad = np.asarray(corners, dtype=np.float32)
    except (ValueError, TypeError, OverflowError) as error:
        raise ValueError("Panel corners must be four numeric points") from error
    bounds = (source_width, source_height)
    if quad.shape != (4, 2) or not np.isfinite(quad).all() or np.any(quad < 0) or np.any(quad > bounds):
        raise ValueError("Panel corners must be four points within the source image")
    quad = np.float32(np.clip(quad, (0, 0), (source_width - 1, source_height - 1)))
    width = (np.linalg.norm(quad[1] - quad[0]) + np.linalg.norm(quad[2] - quad[3])) / 2
    height = (np.linalg.norm(quad[3] - quad[0]) + np.linalg.norm(quad[2] - quad[1])) / 2
    if min(width, height) < 39 or not cv2.isContourConvex(quad) or cv2.contourArea(quad, oriented=True) < 1500:
        raise ValueError("Select a convex writing panel in top-left clockwise order")
    scale = min(1, (_MAX_WORKING_SIDE - 1) / max(width, height))
    width, height = round(width * scale) + 1, round(height * scale) + 1
    target = np.float32([(0, 0), (width - 1, 0), (width - 1, height - 1), (0, height - 1)])
    source_to_panel = cv2.getPerspectiveTransform(quad, target)
    panel_to_source = cv2.getPerspectiveTransform(target, quad)
    panel = cv2.warpPerspective(image, source_to_panel, (width, height), borderMode=cv2.BORDER_REPLICATE)
    return panel, panel_to_source


def _colored_rules(panel, color):
    blue, green, red = cv2.split(panel.astype(np.int16))
    dominant, other = (red, green) if color == "red" else (green, red)
    # Colored printed lines are brighter than black ink at their intersections.
    return np.uint8(((dominant - np.maximum(blue, other)) >= 3) & (dominant > 100)) * 255


def _peaks(profile, threshold, distance=1):
    """Find local maxima, representing a flat maximum by its midpoint."""
    changes = np.diff(np.r_[-np.inf, profile, -np.inf])
    starts = np.flatnonzero(changes > 0)
    ends = np.flatnonzero(changes < 0)
    candidates = []
    for start in starts:
        end = np.searchsorted(ends, start, side="right")
        if end >= len(ends):
            continue
        stop = ends[end]
        if np.any(changes[start + 1:stop] > 0) or profile[start] < threshold:
            continue
        candidates.append((start + stop - 1) // 2)
    selected = []
    for index in sorted(candidates, key=lambda index: -profile[index]):
        if all(abs(index - existing) >= distance for existing in selected):
            selected.append(int(index))
    return sorted(selected)


def _periodic_positions(profile):
    # Squaring favors long printed rulings over short handwriting strokes.
    length = len(profile)
    signal = np.square(profile)
    activity = signal - signal.mean()
    lags = range(max(6, round(length * .014)), max(7, round(length * .30)))
    correlations = []
    for lag in lags:
        first, second = activity[:-lag], activity[lag:]
        magnitude = np.linalg.norm(first) * np.linalg.norm(second)
        correlations.append(np.dot(first, second) / max(1e-8, magnitude))
    peaks = _peaks(np.asarray(correlations), max(.20, max(correlations) * .70))
    if not peaks:
        raise ValueError("No repeating grid lines found. Select only the writing panel.")
    lag = lags[peaks[0]]

    axis = np.arange(length)
    smoothed = cv2.GaussianBlur(signal[:, None], (1, 5), 1).ravel()
    # Refine pitch and phase together to avoid accumulated one-pixel period errors.
    best_score = -1
    for trial_pitch in np.linspace(lag * .93, lag * 1.07, 21):
        for origin in range(round(trial_pitch)):
            trial_lines = np.arange(origin, length, trial_pitch)
            score = np.mean(np.interp(trial_lines, axis, smoothed))
            if score > best_score:
                best_score, phase, pitch = score, origin, trial_pitch

    search_radius = max(2, round(pitch * .26))
    observed = {}
    for index, position in enumerate(np.rint(np.arange(phase, length, pitch)).astype(int)):
        left, right = max(0, position - search_radius), min(length, position + search_radius + 1)
        peak = left + int(np.argmax(profile[left:right]))
        if profile[peak] >= max(.035, profile.max() * .07):
            observed[index] = peak
    if len(observed) < 4:
        raise ValueError("Too few supported grid lines found")
    begin, end = min(observed), max(observed)
    if len(observed) < (end - begin + 1) * .60:
        raise ValueError("Too many grid lines are indistinct or missing")
    period, intercept = np.polyfit(list(observed), list(observed.values()), 1)
    if not pitch * .85 <= period <= pitch * 1.15:
        raise ValueError("Grid line spacing is inconsistent")

    # Complete a border clipped near the edge of the selected panel.
    margin = period * .22
    if period * (begin - 1) + intercept >= -margin:
        begin -= 1
    if period * (end + 1) + intercept <= length - 1 + margin:
        end += 1
    positions = [
        int(np.clip(observed.get(index, round(period * index + intercept)), 0, length - 1))
        for index in range(begin, end + 1)
    ]
    return positions, float(period)


def _line_curves(ruling, positions=None):
    """Estimate a local axis position along each printed line to follow page bow."""
    height, width = ruling.shape
    length = max(7, round(min(height, width) * .03)) | 1
    horizontal = cv2.morphologyEx(ruling, cv2.MORPH_OPEN, np.ones((1, length), np.uint8))
    lines, pitch = positions or _periodic_positions((horizontal != 0).mean(axis=1))
    centers = np.linspace(0, width - 1, max(7, round(width / pitch * 1.5))).astype(int)
    half_span = max(5, round(pitch * .45))
    radius = max(3, round(pitch * .47))
    axis = np.arange(width)
    curves = []
    for position in lines:
        anchors, values, strengths = [], [], []
        top, bottom = max(0, position - radius), min(height, position + radius + 1)
        penalty = 1 - .45 * (np.abs(np.arange(top, bottom) - position) / radius) ** 2
        for center in centers:
            left, right = max(0, center - half_span), min(width, center + half_span + 1)
            support = (horizontal[top:bottom, left:right] != 0).mean(axis=1) * penalty
            index = int(np.argmax(support))
            if support[index] >= .22:
                anchors.append(center)
                values.append(top + index)
                strengths.append(support[index])
        if len(anchors) < max(4, len(centers) // 4):
            curves.append(np.full(width, position, dtype=int))
            continue
        curve = np.polynomial.Polynomial.fit(anchors, values, deg=2, w=strengths)(axis)
        curves.append(np.clip(np.rint(curve), top, bottom - 1).astype(int))
    return curves, pitch


def _guttered_rows(ruling):
    """Identify writing bands by continuous vertical ink between horizontal rules."""
    height, width = ruling.shape
    horiz = cv2.morphologyEx(ruling, cv2.MORPH_OPEN, np.ones((1, max(7, round(width * .05))), np.uint8))
    profile = (horiz != 0).mean(axis=1)
    peaks = _peaks(profile, .43 * profile.max(), max(3, round(height * .010)))
    if len(peaks) < 4:
        raise ValueError("Could not identify the boundaries of writing rows")
    vert = cv2.morphologyEx(ruling, cv2.MORPH_OPEN, np.ones((max(5, round(height * .015)), 1), np.uint8))
    vertical_support = (vert != 0).mean(axis=1)
    pairs = list(zip(peaks[:-1], peaks[1:]))
    scores = []
    for top, bottom in pairs:
        margin = int((bottom - top) * .18)
        scores.append(float(np.median(vertical_support[top + margin:bottom - margin])))
    threshold = np.percentile(scores, 85) * .55
    bands = [(top, bottom) for (top, bottom), score in zip(pairs, scores) if score >= threshold]
    if len(bands) < 2 or len(bands) >= len(pairs):
        raise ValueError("Could not distinguish writing rows from gutters")
    typical_height = float(np.median([bottom - top for top, bottom in bands]))
    positions = sorted({edge for band in bands for edge in band})
    curves, _ = _line_curves(ruling, (positions, typical_height))
    line_map = dict(zip(positions, curves))
    return [(line_map[top], line_map[bottom]) for top, bottom in bands], typical_height


def _intersection(horizontal, vertical):
    y = int(np.median(horizontal))
    for _ in range(4):
        x = vertical[y]
        y = horizontal[x]
    return x, y


def _project_points(corners, transform, image_shape):
    height, width = image_shape
    quad = cv2.perspectiveTransform(corners[None], transform)[0]
    return np.float32(np.clip(quad, (0, 0), (width - 1, height - 1)))


def _neutral_lines(ink):
    """Find straight edge strokes while leaving ink connected on the cell interior."""
    lines = np.zeros_like(ink)
    for image, mask in ((ink, lines), (ink.T, lines.T)):
        edge_band = max(1, round(image.shape[0] * .23))
        size = max(5, round(image.shape[1] * .60))
        opened = cv2.morphologyEx(image, cv2.MORPH_OPEN, np.ones((1, size), np.uint8))
        mask[:edge_band] |= opened[:edge_band]
        mask[-edge_band:] |= opened[-edge_band:]
    connected_ink = cv2.dilate(ink & cv2.bitwise_not(lines), np.ones((3, 3), np.uint8))
    return lines & cv2.bitwise_not(connected_ink)


def _extract_cell(gray, ink, color_mask, corners, size):
    width, height = size
    target = np.float32([(0, 0), (width - 1, 0), (width - 1, height - 1), (0, height - 1)])
    transform = cv2.getPerspectiveTransform(corners, target)
    original = cv2.warpPerspective(gray, transform, size, borderMode=cv2.BORDER_REPLICATE)
    cropped_ink = cv2.warpPerspective(ink, transform, size, flags=cv2.INTER_NEAREST)
    if color_mask is None:
        lines = _neutral_lines(cropped_ink)
    else:
        lines = cv2.warpPerspective(color_mask, transform, size, flags=cv2.INTER_NEAREST)
    cropped_ink[lines > 0] = 0
    cleaned = np.where(cropped_ink != 0, original, 255).astype(np.uint8)

    # Ignore border spill when deciding whether a cell is a recognition candidate.
    inset_x = max(1, round(width * .14))
    inset_y = max(1, round(height * .20))
    center = cropped_ink[inset_y:-inset_y, inset_x:-inset_x]
    count, _, stats, _ = cv2.connectedComponentsWithStats(center, connectivity=8)
    largest = int(np.max(stats[1:, cv2.CC_STAT_AREA])) if count > 1 else 0
    # Hue separation is cleaner and permits smaller marks such as punctuation.
    minimum_fraction = .0025 if color_mask is not None else .012
    occupied = largest >= max(3, round(width * height * minimum_fraction))
    ink_corners = _annotation_corners(cropped_ink, target, corners) if occupied else None
    return original, cleaned, occupied, ink_corners


def _annotation_corners(ink, target, panel_corners):
    """Map the cleaned ink bounds back to the panel, excluding the ruling fringe."""
    fringe = max(1, round(min(ink.shape) * .06))
    interior = ink[fringe:-fringe, fringe:-fringe]
    _, labels, stats, _ = cv2.connectedComponentsWithStats(interior, connectivity=8)
    keep = stats[:, cv2.CC_STAT_AREA] >= max(2, round(ink.size * .0025))
    keep[0] = False
    x, y, width, height = cv2.boundingRect(np.uint8(keep[labels]))
    if width == 0 or height == 0:
        return None
    x0, y0 = max(0, x - 1) + fringe, max(0, y - 1) + fringe
    x1 = min(interior.shape[1] - 1, x + width) + fringe
    y1 = min(interior.shape[0] - 1, y + height) + fringe
    points = np.float32([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
    to_panel = cv2.getPerspectiveTransform(target, panel_corners)
    return cv2.perspectiveTransform(points[None], to_panel)[0]
