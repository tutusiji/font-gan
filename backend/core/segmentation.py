"""
Character segmentation from handwriting images.

Supports two modes:
1. Grid mode (田字格/米字格) - Hough line detection + grid extraction
2. Free-form mode - Projection analysis + connected components
"""

import cv2
import numpy as np
from dataclasses import dataclass

from .preprocessor import normalize_glyph, preprocess_image


@dataclass
class SegmentedChar:
    """A segmented character image with position info."""
    image: np.ndarray  # Grayscale character image
    bbox: tuple  # (x, y, w, h) in original image
    index: int  # Order of appearance (left-to-right, top-to-bottom)


def segment_characters(
    image: np.ndarray,
    mode: str = "auto",  # "auto", "grid", "free"
    target_size: int = 96,
) -> list[SegmentedChar]:
    """
    Segment individual characters from a handwriting image.

    Args:
        image: Input image (BGR or grayscale)
        mode: Segmentation mode ("auto", "grid", "free")
        target_size: Output character image size

    Returns:
        List of SegmentedChar, ordered top-to-bottom, left-to-right
    """
    # Convert to grayscale
    if len(image.shape) == 3:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    else:
        gray = image.copy()

    # Auto-detect mode
    if mode == "auto":
        mode = _detect_mode(gray)

    if mode == "grid":
        return _segment_grid(gray, target_size)
    else:
        return _segment_free(gray, target_size)


def _detect_mode(gray: np.ndarray) -> str:
    """Auto-detect if the image contains grid lines."""
    # Edge detection
    edges = cv2.Canny(gray, 50, 150)

    # Detect lines using Hough transform
    lines = cv2.HoughLinesP(
        edges, rho=1, theta=np.pi / 180, threshold=100,
        minLineLength=100, maxLineGap=10
    )

    if lines is None:
        return "free"

    # Count horizontal and vertical lines
    h_count = 0
    v_count = 0
    for line in lines:
        x1, y1, x2, y2 = line[0]
        angle = abs(np.arctan2(y2 - y1, x2 - x1) * 180 / np.pi)
        if angle < 15 or angle > 165:
            h_count += 1
        elif 75 < angle < 105:
            v_count += 1

    # If we have enough grid lines, it's a grid image
    if h_count >= 3 and v_count >= 3:
        return "grid"
    return "free"


def _segment_grid(gray: np.ndarray, target_size: int) -> list[SegmentedChar]:
    """
    Segment characters from grid paper (田字格/米字格).

    Uses Hough line detection to find grid lines, then extracts cells.
    """
    # Preprocess
    binary = preprocess_image(gray, binary_method="otsu")

    # Detect grid lines
    edges = cv2.Canny(binary, 50, 150)
    lines = cv2.HoughLinesP(
        edges, rho=1, theta=np.pi / 180, threshold=80,
        minLineLength=50, maxLineGap=20
    )

    if lines is None:
        # Fallback to free-form
        return _segment_free(gray, target_size)

    # Separate horizontal and vertical lines
    h_lines = []
    v_lines = []
    for line in lines:
        x1, y1, x2, y2 = line[0]
        angle = abs(np.arctan2(y2 - y1, x2 - x1) * 180 / np.pi)
        if angle < 15 or angle > 165:
            h_lines.append((min(y1, y2), max(y1, y2)))
        elif 75 < angle < 105:
            v_lines.append((min(x1, x2), max(x1, x2)))

    # Cluster lines to find grid intersections
    h_positions = _cluster_positions([l[0] for l in h_lines], threshold=20)
    v_positions = _cluster_positions([l[0] for l in v_lines], threshold=20)

    if len(h_positions) < 2 or len(v_positions) < 2:
        return _segment_free(gray, target_size)

    # Extract cells
    chars = []
    index = 0
    for i in range(len(h_positions) - 1):
        for j in range(len(v_positions) - 1):
            y1 = h_positions[i]
            y2 = h_positions[i + 1]
            x1 = v_positions[j]
            x2 = v_positions[j + 1]

            # Skip tiny cells
            if (y2 - y1) < 20 or (x2 - x1) < 20:
                continue

            cell = gray[y1:y2, x1:x2]

            # Check if cell has content (not empty)
            if _cell_has_content(cell):
                normalized = normalize_glyph(cell, target_size)
                chars.append(SegmentedChar(
                    image=normalized,
                    bbox=(x1, y1, x2 - x1, y2 - y1),
                    index=index,
                ))
                index += 1

    return chars


def _segment_free(gray: np.ndarray, target_size: int) -> list[SegmentedChar]:
    """
    Segment characters from free-form handwriting.

    Uses connected component analysis + projection-based refinement.
    """
    # Preprocess
    binary = preprocess_image(gray)

    # Connected component analysis
    num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(
        binary, connectivity=8
    )

    # Filter components by size (remove noise)
    min_area = 100  # Minimum character area
    max_area = binary.shape[0] * binary.shape[1] * 0.5  # Max 50% of image

    bboxes = []
    for i in range(1, num_labels):  # Skip background (label 0)
        area = stats[i, cv2.CC_STAT_AREA]
        if area < min_area or area > max_area:
            continue

        x = stats[i, cv2.CC_STAT_LEFT]
        y = stats[i, cv2.CC_STAT_TOP]
        w = stats[i, cv2.CC_STAT_WIDTH]
        h = stats[i, cv2.CC_STAT_HEIGHT]

        # Filter out very elongated components (likely lines, not characters)
        aspect = w / h if h > 0 else 0
        if aspect > 3 or aspect < 0.1:
            continue

        bboxes.append((x, y, w, h))

    # Merge overlapping bounding boxes
    bboxes = _merge_overlapping(bboxes)

    # Sort: top-to-bottom, left-to-right
    bboxes = _sort_bboxes(bboxes)

    # Extract characters
    chars = []
    for index, (x, y, w, h) in enumerate(bboxes):
        # Add slight padding
        pad = max(4, int(min(w, h) * 0.1))
        x1 = max(0, x - pad)
        y1 = max(0, y - pad)
        x2 = min(gray.shape[1], x + w + pad)
        y2 = min(gray.shape[0], y + h + pad)

        char_img = gray[y1:y2, x1:x2]
        if char_img.size == 0:
            continue

        normalized = normalize_glyph(char_img, target_size)
        chars.append(SegmentedChar(
            image=normalized,
            bbox=(x1, y1, x2 - x1, y2 - y1),
            index=index,
        ))

    return chars


def _cluster_positions(positions: list[int], threshold: int = 20) -> list[int]:
    """Cluster nearby positions and return sorted unique positions."""
    if not positions:
        return []

    positions = sorted(positions)
    clusters = [[positions[0]]]

    for pos in positions[1:]:
        if pos - clusters[-1][-1] <= threshold:
            clusters[-1].append(pos)
        else:
            clusters.append([pos])

    # Return average of each cluster
    return [int(np.mean(c)) for c in clusters]


def _cell_has_content(cell: np.ndarray, threshold: float = 0.02) -> bool:
    """Check if a grid cell contains handwritten content."""
    if cell.size == 0:
        return False
    # Otsu binarize
    _, binary = cv2.threshold(cell, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    # Check ratio of foreground pixels
    ratio = np.count_nonzero(binary) / binary.size
    return ratio > threshold


def _merge_overlapping(bboxes: list[tuple], overlap_thresh: float = 0.3) -> list[tuple]:
    """Merge overlapping bounding boxes."""
    if not bboxes:
        return []

    # Convert to numpy for easier manipulation
    boxes = np.array(bboxes)

    # Simple merge: if two boxes overlap significantly, merge them
    merged = []
    used = set()

    for i in range(len(boxes)):
        if i in used:
            continue

        x1, y1, w1, h1 = boxes[i]
        group = [i]

        for j in range(i + 1, len(boxes)):
            if j in used:
                continue

            x2, y2, w2, h2 = boxes[j]

            # Calculate overlap
            ix1 = max(x1, x2)
            iy1 = max(y1, y2)
            ix2 = min(x1 + w1, x2 + w2)
            iy2 = min(y1 + h1, y2 + h2)

            if ix1 < ix2 and iy1 < iy2:
                overlap_area = (ix2 - ix1) * (iy2 - iy1)
                min_area = min(w1 * h1, w2 * h2)
                if overlap_area / min_area > overlap_thresh:
                    group.append(j)

        # Merge group
        xs = [boxes[k][0] for k in group]
        ys = [boxes[k][1] for k in group]
        x2s = [boxes[k][0] + boxes[k][2] for k in group]
        y2s = [boxes[k][1] + boxes[k][3] for k in group]

        merged.append((min(xs), min(ys), max(x2s) - min(xs), max(y2s) - min(ys)))
        used.update(group)

    return merged


def _sort_bboxes(bboxes: list[tuple]) -> list[tuple]:
    """Sort bounding boxes: top-to-bottom, then left-to-right."""
    if not bboxes:
        return []

    # Group into rows based on y-position
    avg_height = np.mean([h for _, _, _, h in bboxes])
    row_threshold = avg_height * 0.5

    # Sort by y first
    sorted_boxes = sorted(bboxes, key=lambda b: b[1])

    rows = [[sorted_boxes[0]]]
    for box in sorted_boxes[1:]:
        if box[1] - rows[-1][-1][1] < row_threshold:
            rows[-1].append(box)
        else:
            rows.append([box])

    # Sort each row by x
    result = []
    for row in rows:
        result.extend(sorted(row, key=lambda b: b[0]))

    return result
