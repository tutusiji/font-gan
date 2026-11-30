"""Exercise personal style, glyph provenance and the final font together."""

import asyncio
import io
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api import routes
from core.engines.personal import PersonalStyleEngine
from core.inference_workflow import create_inference_engine
from core.pipeline import FontPipeline


class PersonalFontFlowTests(unittest.TestCase):
    def setUp(self):
        storage = tempfile.TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.pipeline = FontPipeline(Path(storage.name))
        reference = self.pipeline.get_engine("hanzigen")._find_system_font()
        if not reference:
            self.skipTest("a system CJK reference font is required")
        self.reference = reference
        environment = patch.dict(os.environ, {
            "FONTGEN_REFERENCE_FONT": reference,
            "FONTGEN_SHARED_CHECKPOINT": "",
            "FONTGEN_COMPONENT_DICTIONARY": "",
            "FONTGEN_COMPONENT_STRENGTH": "0",
            "FONTGEN_DEFORMATION_STRENGTH": "1",
            "FONTGEN_MAX_STYLE_REFERENCES": "32",
            "FONTGEN_GEOMETRY_MODE": "",
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.project = self.pipeline.create_project("笔迹验证")
        self.addCleanup(routes.set_pipeline, routes.pipeline)
        routes.set_pipeline(self.pipeline)
        app = FastAPI()
        app.include_router(routes.router)
        self.client = self.enterContext(TestClient(app))
        self.url = f"/api/projects/{self.project.id}"

        page = Image.new("RGB", (270, 90), "white")
        draw = ImageDraw.Draw(page)
        font = ImageFont.truetype(reference, 56)
        boxes = []
        for idx, char in enumerate("木水木"):
            draw.text((idx * 90 + 9, 0), char, fill="black", font=font)
            boxes.append(dict(x=idx * 90, y=0, w=88, h=88, text=char, confidence=1))
        asyncio.run(self.pipeline.process_upload(
            self.project.id, np.asarray(page), "page.png", skip_ocr=True,
        ))
        self.pipeline.save_annotations(self.project.id, "page.png", boxes)

    def completed_project(self):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            result = self.client.get(self.url).json()
            if result["status"] != "processing":
                self.assertEqual(result["status"], "completed", result)
                return result
            time.sleep(0.05)
        self.fail("Generation did not finish in 15 seconds")

    def test_generation_preserves_originals_and_publishes_actual_cmap(self):
        self.assertEqual(self.client.get(self.url + "/style-model").status_code, 404)
        response = self.client.post(self.url + "/generate", json={"target_text": " 木 林 林 \n龘 "})
        self.assertEqual(response.status_code, 200, response.text)
        project_response = self.completed_project()
        report = project_response["generation"]
        self.assertEqual(report["requested_chars"], "木林龘")
        self.assertEqual((report["samples"], report["unique_samples"]), (3, 2))
        self.assertEqual(report["method"], "analytical")
        self.assertIsNone(report["style_score"])
        glyphs = {glyph["char"]: glyph for glyph in report["glyphs"]}
        self.assertEqual(glyphs["木"]["source"], "original")
        self.assertIsNone(glyphs["木"]["inference"])
        self.assertEqual(glyphs["水"]["source"], "original")
        self.assertEqual(glyphs["林"]["status"], "needs_review")
        self.assertEqual(glyphs["林"]["inference"]["method"], "analytical")
        self.assertEqual(glyphs["林"]["inference"]["fallback"], "none")
        self.assertEqual(report["inference"]["methods"]["analytical"], report["inferred_count"])
        self.assertFalse(report["inference"]["component_enabled"])
        font = self.client.get(self.url + "/download")
        self.assertEqual(font.status_code, 200)
        with TTFont(io.BytesIO(font.content)) as exported:
            cmap = exported.getBestCmap()
            self.assertEqual(set(cmap) - {ord(" ")},
                             {ord(char) for char, entry in glyphs.items() if entry["included"]})
        self.assertEqual(self.client.get(self.url + "/generation-report").json(), report)
        profile = self.client.get(self.url + "/style-model")
        self.assertEqual(profile.status_code, 200)
        self.assertIn("attachment", profile.headers["content-disposition"])
        engine = create_inference_engine(self.reference)
        style = engine.load_style(self.project.style_model_path)
        self.assertEqual(style.unique_characters, 2)

        with patch.object(PersonalStyleEngine, "fit_style", side_effect=AssertionError("must reuse")):
            response = self.client.post(self.url + "/generate", json={"target_text": "森"})
            self.assertEqual(response.status_code, 200, response.text)
            next_result = self.completed_project()["generation"]
        self.assertNotEqual(next_result["revision"], report["revision"])
        old_font = self.client.get(self.url + "/download", params={"revision": report["revision"]})
        self.assertEqual(old_font.content, font.content)

    def test_blank_annotation_does_not_block_assessment_export_or_profile_reuse(self):
        page = Image.new("RGB", (7 * 90, 90), "white")
        draw = ImageDraw.Draw(page)
        font = ImageFont.truetype(self.reference, 56)
        boxes = []
        for index, char in enumerate("甲乙丙丁戊己庚"):
            if char != "庚":
                draw.text((index * 90 + 9, 0), char, fill="black", font=font)
            boxes.append(dict(x=index * 90, y=0, w=88, h=88, text=char, confidence=1))
        asyncio.run(self.pipeline.process_upload(
            self.project.id, np.asarray(page), "with-blank.png", skip_ocr=True,
        ))
        self.pipeline.save_annotations(self.project.id, "with-blank.png", boxes)

        response = self.client.post(self.url + "/generate", json={"target_text": "林森"})
        self.assertEqual(response.status_code, 200, response.text)
        report = self.completed_project()["generation"]
        assessment = report["inference"]["quality_assessment"]
        self.assertEqual(assessment["assessment_status"], "estimated")
        self.assertEqual(assessment["evidence_characters"], 8)
        self.assertEqual(report["unique_samples"], 8)
        self.assertEqual(assessment["support_characters"] + assessment["holdout_characters"], 8)
        engine = create_inference_engine(self.reference)
        profile = engine.load_style(self.project.style_model_path)
        self.assertNotIn("庚", profile.reference_characters)
        self.assertIsNotNone(engine.infer(profile, "森")[0].glyph)
        glyphs = {glyph["char"]: glyph for glyph in report["glyphs"]}
        self.assertFalse(glyphs["庚"]["included"])
        exported = self.client.get(self.url + "/download")
        self.assertEqual(exported.status_code, 200)
        with TTFont(io.BytesIO(exported.content)) as font:
            self.assertNotIn(ord("庚"), font.getBestCmap())
            self.assertIn(ord("林"), font.getBestCmap())

    def test_target_validation_rejects_non_hanzi(self):
        response = self.client.post(self.url + "/generate", json={"target_text": "林ABC"})
        self.assertEqual(response.status_code, 422)

    def test_review_export_excludes_restores_and_keeps_original_glyph(self):
        started = self.client.post(self.url + "/generate", json={"target_text": "林森"})
        self.assertEqual(started.status_code, 200, started.text)
        draft = self.completed_project()["generation"]
        self.assertEqual(draft["excluded_count"], 0)
        endpoint = self.url + "/review-export"
        rejected_original = self.client.post(endpoint, json={
            "revision": draft["revision"], "excluded_chars": "木",
        })
        self.assertEqual(rejected_original.status_code, 422)
        edited = self.client.post(endpoint, json={
            "revision": draft["revision"], "excluded_chars": "林森",
        })
        self.assertEqual(edited.status_code, 200, edited.text)
        edited = edited.json()
        self.assertEqual(edited["base_revision"], draft["revision"])
        self.assertEqual(edited["excluded_count"], 2)
        self.assertEqual(edited["missing_count"], draft["missing_count"])
        self.assertEqual(edited["inferred_count"], 0)
        self.assertEqual(edited["coverage_count"], 2)
        self.assertEqual(sum(edited["inference"]["methods"].values()), 0)
        self.assertEqual(self.client.get(self.url + "/generation-report").json(), edited)
        for glyph in edited["glyphs"]:
            if glyph["source"] == "inferred":
                self.assertEqual((glyph["status"], glyph["included"]), ("excluded", False))
        old_bytes = self.client.get(self.url + "/download", params={"revision": draft["revision"]}).content
        new_bytes = self.client.get(self.url + "/download", params={"revision": edited["revision"]}).content
        with TTFont(io.BytesIO(old_bytes)) as original, TTFont(io.BytesIO(new_bytes)) as final:
            old_cmap, new_cmap = original.getBestCmap(), final.getBestCmap()
            self.assertEqual(set(new_cmap), {32, ord("木"), ord("水")})
            for char in "木水":
                first, second = old_cmap[ord(char)], new_cmap[ord(char)]
                self.assertEqual(original["hmtx"][first], final["hmtx"][second])
                self.assertEqual(original["glyf"][first].coordinates, final["glyf"][second].coordinates)
        stale = self.client.post(endpoint, json={
            "revision": draft["revision"], "excluded_chars": "",
        })
        self.assertEqual(stale.status_code, 409)
        restored = self.client.post(endpoint, json={
            "revision": edited["revision"], "excluded_chars": "",
        })
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(restored.json()["coverage_count"], draft["coverage_count"])
        self.assertEqual(restored.json()["base_revision"], draft["revision"])
        self.assertEqual(restored.json()["excluded_count"], 0)


if __name__ == "__main__":
    unittest.main()
