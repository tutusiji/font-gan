"""Exercise real vectorization, TrueType compilation, and glyph rendering."""

import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.font_builder import build_ttf_from_images, get_font_preview_html


class FontOutputTests(unittest.TestCase):
    def test_mixed_resolution_rasters_keep_holes_and_detached_strokes(self):
        original = np.full((128, 128), 255, dtype=np.uint8)
        original[16:56, 32:88] = 0
        original[24:48, 40:80] = 255
        original[72:105, 96:104] = 0
        large = original.repeat(4, axis=0).repeat(4, axis=1)
        first, second = "甲", "\U00020000"

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "sample.ttf"
            build_ttf_from_images({first: large, second: 255 - original}, output, family_name="样本")
            with TTFont(output) as font:
                cmap = font.getBestCmap()
                self.assertEqual(set(cmap), {ord(" "), ord(first), ord(second)})
                glyphs = [font["glyf"][cmap[ord(char)]] for char in (first, second)]
                self.assertEqual([glyph.numberOfContours for glyph in glyphs], [3, 3])
                self.assertEqual([glyph.xMin for glyph in glyphs], [250, 250])
                self.assertEqual([glyph.xMax for glyph in glyphs], [812, 812])

            font = ImageFont.truetype(str(output), size=128)
            for char in (first, second):
                with self.subTest(char=char):
                    raster = Image.new("L", (152, 152))
                    ImageDraw.Draw(raster).text((8, 120), char, anchor="ls", font=font, fill=255)
                    self.assertEqual(raster.getpixel((43, 25)), 255)
                    self.assertEqual(raster.getpixel((64, 43)), 0)
                    self.assertEqual(raster.getpixel((107, 89)), 255)
                    self.assertEqual(raster.getpixel((64, 89)), 0)

    def test_http_preview_uses_supplied_font_url_and_escapes_sample_text(self):
        url = "/api/projects/example/font?version=2"
        html = get_font_preview_html("sample.ttf", "A&B <样式>", font_url=url)
        self.assertIn(f"src: url('{url}')", html)
        self.assertIn("A&amp;B &lt;样式&gt;", html)


if __name__ == "__main__":
    unittest.main()
