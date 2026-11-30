"""
Image vectorization using vtracer.

Converts raster character images (PNG) to vector graphics (SVG)
for font outline generation.
"""

import logging
from pathlib import Path
from xml.etree import ElementTree

import cv2
import numpy as np
from fontTools.misc.transform import Transform
from fontTools.pens.recordingPen import RecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.svgLib.path import parse_path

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

    if not image.size or not (image.ndim == 2 or (image.ndim == 3 and image.shape[2] in (3, 4))):
        raise ValueError(f"Unsupported image shape: {image.shape}")

    if colormode == "binary" and image.ndim == 2:
        _, image = cv2.threshold(image, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        border = np.concatenate((image[0], image[-1], image[1:-1, 0], image[1:-1, -1]))
        if np.count_nonzero(border) * 2 < border.size:
            image = cv2.bitwise_not(image)

    success, png = cv2.imencode(".png", image)
    if not success:
        raise ValueError("Could not encode glyph image")

    svg_str = vtracer.convert_raw_image_to_svg(
        png.tobytes(),
        img_format="png",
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
    """Read VTracer polygon contours, retaining their positions and winding."""
    pen = RecordingPen()
    svg = ElementTree.fromstring(svg_str)
    for path in svg.findall(".//{*}path"):
        path_pen = pen
        transform = path.get("transform")
        if transform:
            if not transform.startswith("translate(") or not transform.endswith(")"):
                raise ValueError(f"Unsupported SVG transform: {transform}")
            offsets = transform.removeprefix("translate(").removesuffix(")")
            x, *y = map(float, offsets.replace(",", " ").split())
            path_pen = TransformPen(pen, Transform().translate(x, *y))
        parse_path(path.attrib["d"], path_pen)

    contours = []
    contour = []
    for command, points in pen.value:
        if command in ("moveTo", "lineTo"):
            contour.append(points[0])
        elif command in ("closePath", "endPath"):
            if len(contour) >= 3:
                contours.append(contour)
            contour = []
        else:
            raise ValueError("Glyph vectorization requires polygon or pixel paths")
    return contours
