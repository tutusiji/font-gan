"""
TTF font builder using fonttools.

Assembles vectorized character outlines into a proper TrueType font file.
"""

import logging
from pathlib import Path

import numpy as np
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

logger = logging.getLogger(__name__)

# Font metrics constants
EM_SIZE = 1000
ASCENT = 880
DESCENT = -120
GLYPH_SIZE = 1000  # Glyph coordinate space


def build_ttf(
    glyph_outlines: dict[str, list[list[tuple[float, float]]]],
    output_path: str | Path,
    font_name: str = "HandwritingFont",
    family_name: str = "Handwriting",
    em_size: int = EM_SIZE,
    source_image_size: int = 96,
) -> str:
    """
    Build a TTF font from glyph outlines.

    Args:
        glyph_outlines: dict mapping character -> list of contours
                       Each contour is a list of (x, y) points
        output_path: Path to save the TTF file
        font_name: PostScript font name
        family_name: Font family name
        em_size: Font units per em
        source_image_size: Size of source images (for coordinate scaling)

    Returns:
        Path to the saved TTF file
    """
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Character list: .notdef + space + provided characters
    chars = sorted(glyph_outlines.keys(), key=lambda c: ord(c))
    glyph_order = [".notdef", "space"] + [f"uni{ord(c):04X}" for c in chars]
    char_to_glyph = {c: f"uni{ord(c):04X}" for c in chars}

    # Build cmap
    cmap = {}
    cmap[0x0020] = "space"  # Space
    for c in chars:
        cmap[ord(c)] = char_to_glyph[c]

    # Create font builder
    fb = FontBuilder(em_size, isTTF=True)
    fb.setupGlyphOrder(glyph_order)
    fb.setupCharacterMap(cmap)

    # Create glyph outlines
    fb.setupGlyf({})  # Initialize empty

    scale = em_size / source_image_size

    for char in chars:
        glyph_name = char_to_glyph[char]
        outlines = glyph_outlines.get(char, [])

        pen = TTGlyphPen(None)

        if not outlines:
            # Empty glyph
            pen.moveTo((0, 0))
            pen.endPath()
        else:
            for contour in outlines:
                if len(contour) < 2:
                    continue

                # Scale coordinates from image space to font space
                # Flip Y axis (font coordinates have Y going up)
                scaled = [
                    (int(x * scale), int((source_image_size - y) * scale))
                    for x, y in contour
                ]

                pen.moveTo(scaled[0])
                for point in scaled[1:]:
                    pen.lineTo(point)
                pen.closePath()

        fb.glyf[glyph_name] = {
            "numberOfContours": -1,  # Composite
            "xMin": 0,
            "yMin": 0,
            "xMax": em_size,
            "yMax": em_size,
        }

    # Setup metrics
    metrics = {}
    for glyph_name in glyph_order:
        if glyph_name == ".notdef":
            metrics[glyph_name] = (em_size, 0)
        elif glyph_name == "space":
            metrics[glyph_name] = (int(em_size * 0.5), 0)
        else:
            metrics[glyph_name] = (em_size, 0)  # Full width for CJK

    fb.setupHorizontalMetrics(metrics)

    # Setup tables
    fb.setupNameTable({
        "familyName": family_name,
        "styleName": "Regular",
    })

    fb.setupOs2(
        sTypoAscender=ASCENT,
        sTypoDescender=DESCENT,
        sTypoLineGap=0,
        usWinAscent=ASCENT,
        usWinDescent=abs(DESCENT),
        sxHeight=int(em_size * 0.5),
        sCapHeight=int(em_size * 0.7),
    )

    fb.setupHead(unitsPerEm=em_size)
    fb.setupHhea(ascent=ASCENT, descent=DESCENT, lineGap=0)
    fb.setupPost()

    # Save
    fb.font.save(str(output_path))
    logger.info(f"Font saved to {output_path} ({len(chars)} characters)")

    return str(output_path)


def build_ttf_from_images(
    glyph_images: dict[str, np.ndarray],
    output_path: str | Path,
    font_name: str = "HandwritingFont",
    family_name: str = "Handwriting",
    vectorize_params: dict | None = None,
) -> str:
    """
    Build TTF directly from character images (vectorize + build).

    Args:
        glyph_images: dict mapping character -> grayscale image
        output_path: Path to save TTF
        font_name: Font name
        family_name: Font family name
        vectorize_params: Additional params for vtracer

    Returns:
        Path to the saved TTF file
    """
    from .vectorizer import vectorize_image, svg_to_glyph_outline

    if vectorize_params is None:
        vectorize_params = {}

    outlines = {}
    for char, img in glyph_images.items():
        try:
            svg_str = vectorize_image(img, **vectorize_params)
            contours = svg_to_glyph_outline(svg_str)
            if contours:
                outlines[char] = contours
        except Exception as e:
            logger.warning(f"Failed to process '{char}': {e}")

    if not outlines:
        raise ValueError("No valid glyph outlines generated")

    return build_ttf(outlines, output_path, font_name, family_name)


def get_font_preview_html(ttf_path: str | Path, sample_text: str = "") -> str:
    """
    Generate HTML for previewing a font using @font-face.

    Args:
        ttf_path: Path to the TTF file
        sample_text: Text to display (default: common Chinese characters)

    Returns:
        HTML string
    """
    if not sample_text:
        sample_text = "天地玄黄宇宙洪荒日月盈昃辰宿列张寒来暑往秋收冬藏"

    # Convert path to file:// URL
    font_url = Path(ttf_path).as_uri()

    return f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="utf-8">
        <style>
            @font-face {{
                font-family: 'Preview';
                src: url('{font_url}') format('truetype');
            }}
            .preview {{
                font-family: 'Preview', sans-serif;
                font-size: 48px;
                line-height: 1.5;
                padding: 20px;
            }}
            .sizes {{
                font-family: 'Preview', sans-serif;
                line-height: 1.5;
            }}
        </style>
    </head>
    <body>
        <div class="preview">{sample_text}</div>
        <hr>
        <div class="sizes">
            <p style="font-size: 12px;">12px: {sample_text}</p>
            <p style="font-size: 18px;">18px: {sample_text}</p>
            <p style="font-size: 24px;">24px: {sample_text}</p>
            <p style="font-size: 36px;">36px: {sample_text}</p>
            <p style="font-size: 48px;">48px: {sample_text}</p>
        </div>
    </body>
    </html>
    """
