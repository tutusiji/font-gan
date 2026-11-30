"""Grid suggestions use the normal annotation save path after review."""

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api import routes
from core.ocr import AlignedCharacter
from core.pipeline import FontPipeline


class GridAPITests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.pipeline = FontPipeline(Path(directory))
        self.enterContext(patch.object(routes, "pipeline", self.pipeline))
        app = FastAPI()
        app.include_router(routes.router)
        self.client = self.enterContext(TestClient(app))
        project = self.client.post("/api/projects", json={"name": "grid"}).json()
        self.url = f"/api/projects/{project['id']}"
        self.source = "作文.png"
        image = np.full((80, 120, 3), 255, dtype=np.uint8)
        cv2.line(image, (10, 8), (10, 14), (0, 0, 0), thickness=2)
        _, encoded = cv2.imencode(".png", image)
        upload = self.client.post(
            self.url + "/upload", params={"skip_ocr": True},
            files={"files": (self.source, encoded.tobytes(), "image/png")},
        )
        self.assertEqual(upload.status_code, 200, upload.text)

    def recognize(self, **options):
        return self.client.post(self.url + "/recognize-grid", json={"source_image": self.source, **options})

    def annotations(self):
        return self.client.get(self.url + "/annotations", params={"source_image": self.source}).json()

    def test_preview_preserves_saved_annotations_until_user_saves_suggestions(self):
        original = [{"x": 2, "y": 40, "w": 9, "h": 9, "text": "丙", "confidence": 1.0}]
        save = self.client.put(self.url + "/annotations", json={"source_image": self.source, "boxes": original})
        self.assertEqual(save.status_code, 200, save.text)
        cleaned, raw = np.zeros((20, 100), np.uint8), np.full((20, 100), 255, np.uint8)
        cells = [
            SimpleNamespace(column=1, bbox=(0, 0, 25, 20), ink_bbox=(6, 5, 12, 12), occupied=True),
            SimpleNamespace(column=2, bbox=(25, 0, 25, 20), ink_bbox=(30, 7, 6, 6), occupied=True),
            SimpleNamespace(column=3, bbox=(50, 0, 25, 20), ink_bbox=None, occupied=False),
            SimpleNamespace(column=4, bbox=(75, 0, 25, 20), ink_bbox=None, occupied=True),
        ]
        row = SimpleNamespace(index=1, image=cleaned, original_image=raw, cells=cells)
        grid = SimpleNamespace(rows=[row], columns=4)
        tokens = [AlignedCharacter("甲", 12.5, 0.9), AlignedCharacter("，", 37.5, 0.9)]
        with patch.object(routes, "detect_grid", return_value=grid) as detect:
            with patch.object(self.pipeline._ocr, "recognize_aligned_line", side_effect=[[], tokens]) as ocr:
                response = self.recognize(
                    corners=[[0, 0], [120, 0], [120, 80], [0, 80]], rule_color="red", row_layout="guttered",
                )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(detect.call_args.kwargs, {
            "corners": [(0, 0), (120, 0), (120, 80), (0, 80)], "rule_color": "red", "row_layout": "guttered",
        })
        self.assertIs(ocr.call_args_list[0].args[0], raw)
        self.assertIs(ocr.call_args_list[1].args[0], cleaned)
        expected = [
            {"x": 6, "y": 5, "w": 12, "h": 12, "text": "甲", "confidence": 0.9, "row": 1, "column": 1},
            {"x": 30, "y": 7, "w": 6, "h": 6, "text": "", "confidence": 0.0, "row": 1, "column": 2},
            {"x": 75, "y": 0, "w": 25, "h": 20, "text": "", "confidence": 0.0, "row": 1, "column": 4},
        ]
        self.assertEqual(response.json(), {"rows": 1, "columns": 4, "boxes": expected})
        self.assertEqual(self.annotations()["boxes"], original)
        saved = self.client.put(self.url + "/annotations", json={"source_image": self.source, "boxes": expected})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(self.annotations()["recognized_chars"], 1)
        samples = self.client.get(self.url + "/characters").json()["characters"]
        self.assertEqual([(item["char"], item["bbox"]) for item in samples], [("甲", [6, 5, 12, 12])])

    def test_invalid_inputs_and_grid_errors_keep_saved_annotations(self):
        with patch.object(routes, "detect_grid", side_effect=ValueError("No grid lines found")) as detect:
            missing = self.recognize(source_image="missing.png")
            fewer = self.recognize(corners=[[0, 0], [1, 1], [1, 0]])
            fractional = self.recognize(corners=[[0, 0], [120, 0], [120, 80.5], [0, 80]])
            no_grid = self.recognize()
        self.assertEqual([r.status_code for r in (missing, fewer, fractional, no_grid)], [404, 422, 422, 422])
        detect.assert_called_once()
        self.assertEqual(no_grid.json()["detail"], "No grid lines found")
        self.assertEqual(self.annotations()["boxes"], [])

    def test_no_ink_returns_empty_candidates_without_loading_ocr(self):
        grid = SimpleNamespace(rows=[SimpleNamespace(cells=[SimpleNamespace(occupied=False)])], columns=1)
        with patch.object(routes, "detect_grid", return_value=grid):
            with patch.object(self.pipeline._ocr, "recognize_aligned_line") as ocr:
                response = self.recognize()
        ocr.assert_not_called()
        self.assertEqual(response.json(), {"rows": 1, "columns": 1, "boxes": []})
