"""
TTF font builder using fonttools.

Assembles vectorized character outlines into a proper TrueType font file.
"""

import logging
from html import escape
from pathlib import Path
from urllib.parse import quote

import numpy as np
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

logger = logging.getLogger(__name__)

# Font metrics constants
EM_SIZE = 1000
ASCENT = 880
DESCENT = -120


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

    chars = sorted((char for char in glyph_outlines if char != " "), key=ord)
    cmap = {ord(" "): "space"}
    glyphs = {name: TTGlyphPen(None).glyph() for name in (".notdef", "space")}
    scale = em_size / source_image_size
    ascent = round(ASCENT * em_size / EM_SIZE)
    descent = round(DESCENT * em_size / EM_SIZE)

    for char in chars:
        code = ord(char)
        glyph_name = f"uni{code:04X}" if code <= 0xFFFF else f"u{code:05X}"
        cmap[code] = glyph_name
        pen = TTGlyphPen(None)
        for contour in glyph_outlines[char]:
            if len(contour) < 3:
                continue
            # Flip the image Y axis around the font ascent.
            scaled = [(round(x * scale), ascent - round(y * scale)) for x, y in contour]
            pen.moveTo(scaled[0])
            for point in scaled[1:]:
                pen.lineTo(point)
            pen.closePath()
        glyphs[glyph_name] = pen.glyph()

    fb = FontBuilder(em_size, isTTF=True)
    fb.setupGlyphOrder(list(glyphs))
    fb.setupCharacterMap(cmap)
    fb.setupGlyf(glyphs)
    metrics = {name: (em_size, getattr(glyph, "xMin", 0)) for name, glyph in glyphs.items()}
    metrics["space"] = (em_size // 2, 0)
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=ascent, descent=descent, lineGap=0)

    ps_name = "".join(c for c in font_name if c.isascii() and (c.isalnum() or c == "-"))
    fb.setupNameTable({
        "familyName": family_name,
        "styleName": "Regular",
        "uniqueFontIdentifier": f"{font_name} Regular",
        "fullName": f"{family_name} Regular",
        "psName": ps_name[:63] or "HandwritingFont",
        "version": "Version 1.0",
    })

    fb.setupOS2(
        version=4,
        sTypoAscender=ascent,
        sTypoDescender=descent,
        sTypoLineGap=0,
        usWinAscent=ascent,
        usWinDescent=-descent,
        sxHeight=int(em_size * 0.5),
        sCapHeight=int(em_size * 0.7),
    )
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
                height, width = img.shape[:2]
                size = max(height, width)
                offset_x = (size - width) / 2
                offset_y = (size - height) / 2
                outlines[char] = [
                    [((x + offset_x) / size, (y + offset_y) / size) for x, y in contour]
                    for contour in contours
                ]
        except Exception as e:
            logger.warning(f"Failed to process '{char}': {e}")

    if not outlines:
        raise ValueError("No valid glyph outlines generated")

    return build_ttf(outlines, output_path, font_name, family_name, source_image_size=1)


def subset_ttf(source: Path, destination: Path, included: set[str], revision: str) -> None:
    """Export selected code points with the original outlines and font metrics."""
    from fontTools import subset
    from fontTools.ttLib import TTFont

    expected = set(map(ord, included)) | {32}
    with TTFont(source) as font:
        cmap = font.getBestCmap()
        if not expected <= cmap.keys():
            raise ValueError("The review list contains glyphs absent from the original TTF")
        options = subset.Options()
        options.no_subset_tables.append("ltag")
        options.name_IDs = ["*"]
        options.name_languages = ["*"]
        selector = subset.Subsetter(options=options)
        selector.populate(unicodes=expected)
        selector.subset(font)
        for record in font["name"].names:
            # A distinct ID lets desktop apps install both versions if needed.
            if record.nameID in (3, 6):
                name = record.toUnicode()
                suffix = f"-{revision[:12]}"
                if record.nameID == 6:
                    name = name[:63 - len(suffix)]
                record.string = name + suffix
        font.save(destination)

    with TTFont(destination) as font:
        cmap = font.getBestCmap()
        if set(cmap) != expected or any(font["glyf"][cmap[ord(char)]].numberOfContours == 0
                                       for char in included):
            raise ValueError("The reviewed TTF does not match its glyph report")


def get_font_preview_html(
    ttf_path: str | Path, sample_text: str = "", *, font_url: str | None = None,
) -> str:
    """
    Generate HTML for previewing a font using @font-face.

    Args:
        ttf_path: Path to the TTF file
        sample_text: Text to display (default: common Chinese characters)
        font_url: Optional URL for serving the font to a remote browser

    Returns:
        HTML string
    """
    if not sample_text:
        sample_text = "天地玄黄宇宙洪荒日月盈昃辰宿列张寒来暑往秋收冬藏"

    sample_text = escape(sample_text)
    font_url = quote(font_url or Path(ttf_path).resolve().as_uri(), safe="/:?#[]@!$&()*+,;=%")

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
