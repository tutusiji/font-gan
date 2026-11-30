"""Exercise selection diagnostics and the blind content-review answer boundary."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.blind_content_review import make_packet, score_reviews
from scripts.evaluate_content_router import Candidate, add_independent_content_scores, calibration_choice, score_policy


class ContentRoutingTests(unittest.TestCase):
    def test_ocr_exact_gate_does_not_hide_abstentions_from_shape_output(self):
        def output(name, text, confidence, overlap):
            return Candidate(name, text, confidence, .015, 1, overlap, .01)

        writer = {"writer": "author", "report_sha256": "original-report", "pairs": [
            ("日", output("learned", "日", .95, .6), output("analytical", "日", .99, .4)),
            ("月", output("learned", "日", .94, .4), output("analytical", "月", .92, .3)),
            ("风", output("learned", "飞", .95, .4), output("analytical", "飞", .95, .3)),
        ], "controls": [("日", output("truth", "日", .95, .6), "月", output("wrong", "日", .7, .3))]}
        threshold, _ = calibration_choice([writer], "paddle", [.7, .9, .99], 0)
        self.assertEqual(threshold, .9)
        result = score_policy([writer], "paddle", threshold, details=True)
        self.assertEqual(result["selected_sources"], {"learned": 1, "analytical": 1})
        self.assertEqual(result["paddle_disagreements"], 0)
        self.assertAlmostEqual(result["writer_macro"]["heldout_ink_iou_all"], .3)
        self.assertEqual(result["writers"][0]["targets_detail"][-1]["choice"], "abstain")
        backstop = score_policy([writer], "paddle", threshold, analytical_backstop=True)
        self.assertEqual(backstop["selected_sources"]["analytical_without_pass"], 1)
        self.assertEqual(backstop["paddle_disagreements"], 1)

        def predictions(first, second):
            return {"glyph_predictions": {"日": first, "月": second, "风": ["风"]}}

        independent = {"per_writer": [{
            "writer": "author", "report_sha256": "original-report",
            "methods": {"personal_style": predictions(["日"], ["飞", "月"]),
                        "analytical_style": predictions(["日"], ["飞", "月"])},
        }]}
        add_independent_content_scores({"exact": result}, [writer], independent)
        score = result["independent_content"]
        self.assertEqual(score["top1_correct"], 1)
        self.assertEqual(score["top3_correct"], 2)
        self.assertEqual(score["top1_accuracy_all"], 1 / 3)
        self.assertEqual(score["top3_accuracy_selected"], 1)
        independent["per_writer"][0]["report_sha256"] = "different-report"
        with self.assertRaisesRegex(ValueError, "different glyph provenance"):
            add_independent_content_scores({"exact": result}, [writer], independent)

    def test_blind_content_packet_has_no_answer_key_and_counts_missing(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            glyph = root / "U+5B57.png"
            absent = root / "absent.png"
            Image.new("L", (20, 20), color=150).save(glyph)
            output = root / "packet"
            packet_id = make_packet(output, [("hidden-author", "字", "genuine", glyph),
                                             ("hidden-author", "字", "learned", absent)])
            public = (output / "reviewer" / "review.html").read_text(encoding="utf-8")
            for hidden in ("hidden-author", "U+5B57", "genuine", "answer-key.json", "Q0002"):
                self.assertNotIn(hidden, public)
            key = json.loads((output / "answer-key.json").read_text(encoding="utf-8"))
            response = {"packet_id": packet_id, "reviewer": "reader", "answers": {"Q0001": "字"}}
            report = score_reviews(key, [response])
            self.assertEqual(report["methods"]["genuine"]["accuracy"], 1)
            self.assertEqual(report["methods"]["learned"]["missing"], 1)
            routing = {"test_policies": {"policy-a": {"writers": [
                {"writer": "hidden-author", "targets_detail": [{"target": "字", "choice": "learned"}]},
            ]}}}
            self.assertEqual(score_reviews(key, [response], routing)["routing_policies"]["policy-a"]["missing"], 1)
            with self.assertRaisesRegex(ValueError, "all displayed questions"):
                score_reviews(key, [{**response, "answers": {}}])
