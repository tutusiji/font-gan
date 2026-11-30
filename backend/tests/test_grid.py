"""Exercise grid geometry and manuscript crops without OCR or external fixtures."""

import sys
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.grid import detect_grid


class GridDetectionTests(unittest.TestCase):
    def test_axis_aligned_neutral_grid_preserves_ink_and_rejects_empty_cells(self):
        pitch = 32
        left, top = 14, 14
        columns, rows = 8, 6
        right, bottom = left + columns * pitch, top + rows * pitch
        page = np.full((bottom + 15, right + 15), 255, np.uint8)
        for y in range(top, bottom + 1, pitch):
            cv2.line(page, (left, y), (right, y), color=50, thickness=1)
        for x in range(left, right + 1, pitch):
            cv2.line(page, (x, top), (x, bottom), color=50, thickness=1)
        cv2.line(page, (left + 7, top + 8), (left + 20, top + 20), color=5, thickness=3)
        cv2.line(page, (right - 15, bottom - 26), (right - 12, bottom - 7), color=5, thickness=3)

        result = detect_grid(page)

        self.assertEqual((len(result.rows), result.columns), (rows, columns))
        cells = [cell for row in result.rows for cell in row.cells]
        self.assertEqual({(cell.row, cell.column) for cell in cells if cell.occupied}, {(1, 1), (rows, columns)})
        first_row = result.rows[0]
        self.assertEqual(first_row.index, 1)
        self.assertEqual(first_row.image.shape, first_row.original_image.shape)
        self.assertEqual(first_row.image.shape, (pitch, columns * pitch))
        self.assertTrue(np.array_equal(first_row.image, np.hstack([cell.image for cell in first_row.cells])))
        self.assertTrue(np.all(first_row.cells[1].image == 255))
        self.assertIsNone(first_row.cells[1].ink_bbox)
        self.assertLess(np.min(first_row.cells[0].image), 30)
        self.assert_bbox_contains_ink(first_row.cells[0], (left + 7, top + 8))
        self.assert_bbox_contains_ink(first_row.cells[0], (left + 20, top + 20))

    def test_guttered_colored_grid_rectifies_projected_cells(self):
        width, row_height, gutter = 34, 35, 24
        columns, rows = 11, 5
        panel_width, panel_height = columns * width, rows * row_height + (rows - 1) * gutter
        flat = np.full((panel_height + 1, panel_width + 1, 3), 255, np.uint8)
        for row in range(rows):
            top = row * (row_height + gutter)
            bottom = top + row_height
            # Such composition paper has vertical boundaries only inside writing bands.
            for y in (top, bottom):
                cv2.line(flat, (0, y), (panel_width, y), (25, 25, 200), 2)
            for col in range(columns + 1):
                x = col * width
                cv2.line(flat, (x, top), (x, bottom), (25, 25, 200), 2)
        cv2.line(flat, (11, 10), (25, 25), (0, 0, 0), 3)
        cv2.circle(flat, (8 * width + 12, 3 * (row_height + gutter) + 20), 2, (0, 0, 0), -1)
        flat_corners = np.float32([(0, 0), (panel_width, 0), (panel_width, panel_height), (0, panel_height)])
        corners = np.float32([(31, 23), (404, 42), (433, 323), (14, 301)])
        transform = cv2.getPerspectiveTransform(flat_corners, corners)
        photo = cv2.warpPerspective(flat, transform, (455, 350), borderValue=(255, 255, 255))

        result = detect_grid(photo, corners=corners, rule_color="red", row_layout="guttered")

        self.assertEqual((len(result.rows), result.columns), (rows, columns))
        cells = [cell for row in result.rows for cell in row.cells]
        self.assertEqual({(cell.row, cell.column) for cell in cells if cell.occupied}, {(1, 1), (4, 9)})
        flat_point = np.float32([[(3 * width, 2 * (row_height + gutter))]])
        expected = cv2.perspectiveTransform(flat_point, transform)[0, 0]
        actual = result.rows[2].cells[3].source_quad[0]
        np.testing.assert_allclose(actual, expected, atol=3.0)
        for cell in cells:
            x, y, w, h = cell.bbox
            self.assertGreaterEqual(min(x, y), 0)
            self.assertLessEqual(x + w, photo.shape[1])
            self.assertLessEqual(y + h, photo.shape[0])
        self.assertTrue(np.all(result.rows[0].cells[1].image == 255))

    def test_invalid_panel_and_empty_paper_fail_before_cropping(self):
        page = np.full((180, 180), 255, np.uint8)
        bad_corners = [
            [(0, 0), (180, 0), (0, 180), (180, 180)],  # Crossed.
            [(0, 0), (180, 0), (181, 180), (0, 180)],  # Outside.
            [(0, 0), (180, 0), (180, 180), (np.nan, 180)],
        ]
        for corners in bad_corners:
            with self.subTest(corners=corners), self.assertRaises(ValueError):
                detect_grid(page, corners=corners)
        with self.assertRaisesRegex(ValueError, "No repeating"):
            detect_grid(page)
        with self.assertRaisesRegex(ValueError, "color image"):
            detect_grid(page, rule_color="green")

    def assert_bbox_contains_ink(self, cell, point):
        self.assertIsNotNone(cell.ink_bbox)
        x, y, w, h = cell.ink_bbox
        self.assertLessEqual(x, point[0])
        self.assertLessEqual(y, point[1])
        self.assertGreater(x + w, point[0])
        self.assertGreater(y + h, point[1])
        left, top, width, height = cell.bbox
        self.assertLess(left, x)
        self.assertLess(top, y)
        self.assertGreater(left + width, x + w)
        self.assertGreater(top + height, y + h)


if __name__ == "__main__":
    unittest.main()
