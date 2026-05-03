"""
Image vectorization using vtracer.

Converts raster character images (PNG) to vector graphics (SVG)
for font outline generation.
"""

import logging
from pathlib import Path

import cv2
import numpy as np

logger = logging.getLogger(__name__)


def vectorize_image(
    image: np.ndarray,
    output_path: str | Path | None = None,
    colormode: str = "binary",
    hierarchical: str = "stacked",
    mode: str = "polygon",
    filter_speckle: int = 4,
    color_precision: int = 6,
    layer_difference: int = 16,
    corner_threshold: int = 60,
    length_threshold: float = 4.0,
    max_iterations: int = 10,
    splice_threshold: int = 45,
    path_precision: int = 3,
) -> str:
    """
    Vectorize a raster image to SVG.

    Args:
        image: Input image (grayscale or BGR)
        output_path: If provided, save SVG to this path
        colormode: "binary" for black/white, "color" for color
        Other params: vtracer configuration

    Returns:
        SVG string
    """
    import vtracer

    # Ensure image is in the right format
    if len(image.shape) == 2:
        # Grayscale - convert to RGBA (white bg, black fg)
        h, w = image.shape
        rgba = np.zeros((h, w, 4), dtype=np.uint8)
        # Invert: handwritten chars should be black on white
        rgba[:, :, 3] = 255  # Full opacity
        # Threshold to binary
        _, binary = cv2.threshold(image, 128, 255, cv2.THRESH_BINARY)
        rgba[:, :, 0] = 255 - binary  # Invert for dark chars
        rgba[:, :, 1] = 255 - binary
        rgba[:, :, 2] = 255 - binary
        img_bytes = rgba.tobytes()
    elif image.shape[2] == 3:
        # BGR to RGBA
        rgba = cv2.cvtColor(image, cv2.COLOR_BGR2RGBA)
        img_bytes = rgba.tobytes()
    elif image.shape[2] == 4:
        img_bytes = image.tobytes()
    else:
        raise ValueError(f"Unsupported image shape: {image.shape}")

    h, w = image.shape[:2]

    # Vectorize
    svg_str = vtracer.convert_raw_image_to_svg(
        img_bytes,
        img_width=w,
        img_height=h,
        colormode=colormode,
        hierarchical=hierarchical,
        mode=mode,
        filter_speckle=filter_speckle,
        color_precision=color_precision,
        layer_difference=layer_difference,
        corner_threshold=corner_threshold,
        length_threshold=length_threshold,
        max_iterations=max_iterations,
        splice_threshold=splice_threshold,
        path_precision=path_precision,
    )

    if output_path:
        Path(output_path).write_text(svg_str, encoding="utf-8")

    return svg_str


def vectorize_batch(
    images: dict[str, np.ndarray],
    output_dir: str | Path,
    **kwargs,
) -> dict[str, str]:
    """
    Vectorize a batch of character images.

    Args:
        images: dict mapping character -> image
        output_dir: Directory to save SVG files
        **kwargs: Additional arguments for vectorize_image

    Returns:
        dict mapping character -> SVG string
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    results = {}
    for char, img in images.items():
        try:
            code = ord(char)
            svg_path = output_dir / f"U+{code:04X}.svg"
            svg_str = vectorize_image(img, svg_path, **kwargs)
            results[char] = svg_str
        except Exception as e:
            logger.warning(f"Failed to vectorize '{char}' (U+{ord(char):04X}): {e}")

    return results


def svg_to_glyph_outline(svg_str: str) -> list[list[tuple[float, float]]]:
    """
    Parse SVG paths to extract glyph outlines for fonttools.

    Returns list of contours, each contour is a list of (x, y) points.
    """
    import re

    contours = []

    # Simple SVG path parser for M (moveTo) and L (lineTo) commands
    # This handles polygon mode output from vtracer
    path_pattern = re.compile(r'd="([^"]+)"')
    for match in path_pattern.finditer(svg_str):
        path_d = match.group(1)

        current_contour = []
        for cmd_match in re.finditer(r'([ML])\s*([\d.]+)[,\s]+([\d.]+)', path_d):
            cmd = cmd_match.group(1)
            x = float(cmd_match.group(2))
            y = float(cmd_match.group(3))

            if cmd == "M" and current_contour:
                contours.append(current_contour)
                current_contour = []

            current_contour.append((x, y))

        if current_contour:
            contours.append(current_contour)

    return contours
