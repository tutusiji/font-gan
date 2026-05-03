"""
Image preprocessing for handwriting photos.

Handles: contrast enhancement, denoising, binarization, and normalization.
"""

import cv2
import numpy as np
from PIL import Image


def preprocess_image(
    image: np.ndarray,
    target_size: int = 96,
    clahe_clip: float = 2.0,
    clahe_grid: tuple = (8, 8),
    denoise_strength: int = 10,
    binary_method: str = "adaptive",  # "adaptive", "otsu", "fixed"
    binary_threshold: int = 128,
    fix_perspective: bool = True,
) -> np.ndarray:
    """Full preprocessing pipeline for a handwriting image."""
    # Fix perspective distortion (from phone camera angle)
    if fix_perspective:
        image = auto_perspective_correction(image)

    # Convert to grayscale
    if len(image.shape) == 3:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    else:
        gray = image.copy()

    # CLAHE contrast enhancement
    enhanced = apply_clahe(gray, clahe_clip, clahe_grid)

    # Denoise
    denoised = cv2.fastNlMeansDenoising(enhanced, h=denoise_strength)

    # Binarize
    binary = binarize(denoised, binary_method, binary_threshold)

    return binary


def auto_perspective_correction(image: np.ndarray) -> np.ndarray:
    """
    Automatically detect and correct perspective distortion in photos.

    Finds the largest quadrilateral contour (likely the paper edge)
    and applies a perspective transform to get a flat, upright view.
    """
    orig = image.copy()

    # Convert to grayscale for contour detection
    if len(image.shape) == 3:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    else:
        gray = image.copy()

    # Edge detection
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blurred, 50, 150)

    # Dilate to close gaps in edges
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    edges = cv2.dilate(edges, kernel, iterations=2)

    # Find contours
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    if not contours:
        return image

    # Find the largest contour
    largest = max(contours, key=cv2.contourArea)
    area_ratio = cv2.contourArea(largest) / (gray.shape[0] * gray.shape[1])

    # If the largest contour is too small, no paper detected — skip correction
    if area_ratio < 0.3:
        return image

    # Approximate to polygon
    peri = cv2.arcLength(largest, True)
    approx = cv2.approxPolyDP(largest, 0.02 * peri, True)

    # If we found a quadrilateral, apply perspective transform
    if len(approx) == 4:
        pts = approx.reshape(4, 2).astype(np.float32)
        rect = _order_points(pts)

        # Compute target dimensions
        width = int(max(
            np.linalg.norm(rect[0] - rect[1]),
            np.linalg.norm(rect[2] - rect[3]),
        ))
        height = int(max(
            np.linalg.norm(rect[0] - rect[3]),
            np.linalg.norm(rect[1] - rect[2]),
        ))

        if width < 100 or height < 100:
            return image

        dst = np.array([
            [0, 0],
            [width - 1, 0],
            [width - 1, height - 1],
            [0, height - 1],
        ], dtype=np.float32)

        M = cv2.getPerspectiveTransform(rect, dst)
        warped = cv2.warpPerspective(orig, M, (width, height))
        return warped

    return image


def _order_points(pts: np.ndarray) -> np.ndarray:
    """Order points as: top-left, top-right, bottom-right, bottom-left."""
    rect = np.zeros((4, 2), dtype=np.float32)

    # Top-left has smallest sum, bottom-right has largest sum
    s = pts.sum(axis=1)
    rect[0] = pts[np.argmin(s)]
    rect[2] = pts[np.argmax(s)]

    # Top-right has smallest difference, bottom-left has largest difference
    d = np.diff(pts, axis=1)
    rect[1] = pts[np.argmin(d)]
    rect[3] = pts[np.argmax(d)]

    return rect


def apply_clahe(
    gray: np.ndarray, clip_limit: float = 2.0, tile_grid: tuple = (8, 8)
) -> np.ndarray:
    """Apply CLAHE (Contrast Limited Adaptive Histogram Equalization)."""
    clahe = cv2.createCLAHE(clipLimit=clip_limit, tileGridSize=tile_grid)
    return clahe.apply(gray)


def binarize(
    gray: np.ndarray, method: str = "adaptive", threshold: int = 128
) -> np.ndarray:
    """Binarize a grayscale image."""
    if method == "adaptive":
        # Adaptive threshold - good for uneven lighting
        binary = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 11, 2
        )
    elif method == "otsu":
        # Otsu's method - automatic threshold
        _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    else:
        # Fixed threshold
        _, binary = cv2.threshold(gray, threshold, 255, cv2.THRESH_BINARY_INV)

    return binary


def normalize_glyph(
    image: np.ndarray, target_size: int = 96, padding: int = 8
) -> np.ndarray:
    """Normalize a single character glyph to target size with padding."""
    # Find bounding box of the character
    coords = cv2.findNonZero(image)
    if coords is None:
        return np.zeros((target_size, target_size), dtype=np.uint8)

    x, y, w, h = cv2.boundingRect(coords)

    # Crop to bounding box
    cropped = image[y : y + h, x : x + w]

    # Calculate scaling to fit in target_size with padding
    available = target_size - 2 * padding
    scale = min(available / w, available / h)
    new_w = max(1, int(w * scale))
    new_h = max(1, int(h * scale))

    # Resize
    resized = cv2.resize(cropped, (new_w, new_h), interpolation=cv2.INTER_AREA)

    # Center in target canvas
    canvas = np.zeros((target_size, target_size), dtype=np.uint8)
    x_offset = (target_size - new_w) // 2
    y_offset = (target_size - new_h) // 2
    canvas[y_offset : y_offset + new_h, x_offset : x_offset + new_w] = resized

    return canvas


def enhance_handwriting(binary: np.ndarray) -> np.ndarray:
    """Enhance handwriting strokes (morphological operations)."""
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2, 2))
    # Slight dilation to thicken thin strokes
    dilated = cv2.dilate(binary, kernel, iterations=1)
    # Remove small noise
    cleaned = cv2.morphologyEx(dilated, cv2.MORPH_OPEN, kernel)
    return cleaned


def pil_to_cv2(pil_image: Image.Image) -> np.ndarray:
    """Convert PIL Image to OpenCV format (BGR)."""
    rgb = np.array(pil_image)
    if len(rgb.shape) == 2:
        return rgb
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def cv2_to_pil(cv_image: np.ndarray) -> Image.Image:
    """Convert OpenCV image to PIL format."""
    if len(cv_image.shape) == 2:
        return Image.fromarray(cv_image)
    return Image.fromarray(cv2.cvtColor(cv_image, cv2.COLOR_BGR2RGB))
