"""Compare candidate selection on writer-disjoint development and evaluation reports."""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from statistics import mean

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.style_eval_protocol import assert_disjoint_cohorts, digest, write_json


@dataclass(frozen=True)
class Shape:
    mask: np.ndarray
    distance: np.ndarray
    components: int
    holes: int


@dataclass(frozen=True)
class Candidate:
    name: str
    paddle_text: str
    paddle_confidence: float
    reference_distance: float
    topology_delta: int
    heldout_iou: float | None
    heldout_distance: float | None


def read_shape(path: Path) -> Shape | None:
    if not path.is_file():
        return None
    with Image.open(path) as image:
        mask = np.asarray(image.convert("L")) < 128
    if not mask.any():
        return None
    ink = mask.astype(np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    min_area = max(4, round(mask.size * .00065))
    components = int(np.count_nonzero(stats[1:count, cv2.CC_STAT_AREA] >= min_area))
    contours, hierarchy = cv2.findContours(ink, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    holes = sum(1 for item, contour in zip(hierarchy[0], contours)
                if item[3] != -1 and cv2.contourArea(contour) >= min_area) if hierarchy is not None else 0
    distance = cv2.distanceTransform((~mask).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    return Shape(mask, distance, components, holes)


def trimmed_distance(first: Shape, second: Shape) -> float:
    """Trim the longest 5% of ink distances in each direction, normalized by canvas size."""
    def trimmed(values):
        keep = max(1, math.ceil(len(values) * .95))
        return np.partition(values, keep - 1)[:keep].mean()

    if first.mask.shape != second.mask.shape:
        raise ValueError("Candidate and reference masks must use the same normalized canvas")
    return float((trimmed(second.distance[first.mask]) + trimmed(first.distance[second.mask]))
                 / (2 * max(first.mask.shape)))


def make_candidate(name, shape, reference, row, truth=None):
    if not row["nonblank"] or shape is None or reference is None:
        return None
    ocr = row.get("ocr")
    if ocr is None:
        raise ValueError("Evaluation reports need cached PaddleOCR results, rerun with --with-ocr")
    return Candidate(name, ocr["text"], ocr["confidence"], trimmed_distance(shape, reference),
                     abs(shape.components - reference.components) + abs(shape.holes - reference.holes),
                     row["iou"] if truth else None, trimmed_distance(shape, truth) if truth else None)


def read_reports(directory: Path, support_count: int | None):
    rows = []
    for path in sorted(directory.rglob("report.json")):
        report = json.loads(path.read_text(encoding="utf-8"))
        if not report.get("learned_vs_analytical") or (support_count is not None and report["support_count"] != support_count):
            continue
        rows.append((path, report))
    if not rows:
        raise ValueError(f"No paired learned/analytical reports found under {directory}")
    return rows


def cohort_records(reports):
    return [{"writer": report["writer"], "source_sha256": [source["sha256"] for source in report["provenance"]["sources"]]}
            for _, report in reports]


def load_cohort(reports):
    writers = []
    for path, report in reports:
        folder = path.parent
        labels = report["held_out"]
        methods = ("truth", "reference", "personal_style", "analytical_style")
        by_method = {method: {item["char"]: item for item in report["methods"][method]["glyphs"]} for method in methods}
        shapes = {method: {char: read_shape(folder / method / f"U+{ord(char):04X}.png") for char in labels}
                  for method in methods}
        pairs, controls, unsupported = [], [], []
        truth_shapes = {char: shape for char, shape in shapes["truth"].items() if shape is not None}
        for char in labels:
            truth = truth_shapes.get(char)
            reference = shapes["reference"][char]
            if truth is None:
                raise ValueError(f"Ground truth for {char} is missing: {path}")
            if reference is None:
                unsupported.append(char)
                pairs.append((char, None, None))
                continue

            candidates = [make_candidate(name, shapes[method][char], reference, by_method[method][char], truth)
                          for name, method in (("learned", "personal_style"), ("analytical", "analytical_style"))]
            pairs.append((char, *candidates))
            positive = make_candidate("real_same_char", truth, reference, by_method["truth"][char])
            # Known wrong label. Choose the geometrically closest other real glyph, without inspecting PaddleOCR.
            alternatives = [(trimmed_distance(shape, reference), negative)
                            for negative, shape in truth_shapes.items() if negative != char]
            if alternatives:
                _, negative = min(alternatives)
                negative_candidate = make_candidate("real_wrong_char", truth_shapes[negative], reference, by_method["truth"][negative])
                controls.append((char, positive, negative, negative_candidate))
        writers.append({"writer": report["writer"], "report": str(path), "report_sha256": digest(path),
                        "checkpoint_sha256": report["shared_checkpoint"]["sha256"],
                        "support_count": report["support_count"], "pairs": pairs, "controls": controls,
                        "unsupported_reference": unsupported})
    return writers


def accepts(rule, threshold, candidate, target):
    if candidate is None:
        return False
    if rule == "always":
        return True
    if rule == "paddle":
        return candidate.paddle_text == target and candidate.paddle_confidence >= threshold
    if rule == "shape":
        return candidate.reference_distance <= threshold[0] and candidate.topology_delta <= threshold[1]
    raise ValueError(f"Unknown rule: {rule}")


def choose(rule, threshold, target, learned, analytical):
    return next((item for item in (learned, analytical) if accepts(rule, threshold, item, target)), None)


def stats(values):
    return mean(values) if values else None


def score_policy(writers, rule, threshold, *, baseline=None, analytical_backstop=False, details=False):
    selected_all = []
    summary = []
    for writer in writers:
        picked = []
        for char, learned, analytical in writer["pairs"]:
            if baseline == "learned":
                candidate = learned
            elif baseline == "analytical":
                candidate = analytical
            else:
                candidate = choose(rule, threshold, char, learned, analytical)
                if candidate is None and analytical_backstop and analytical is not None:
                    candidate = replace(analytical, name="analytical_without_pass")
            picked.append((char, candidate))
        selected = [(char, candidate) for char, candidate in picked if candidate is not None]
        selected_all.extend(selected)
        good_controls = sum(accepts(rule, threshold, good, char) for char, good, _, _ in writer["controls"])
        wrong_controls = sum(accepts(rule, threshold, bad, char) for char, _, _, bad in writer["controls"])
        correct_exacts = sum(char == item.paddle_text for char, item in selected)
        item = {"writer": writer["writer"], "targets": len(picked), "selected": len(selected),
                "coverage": len(selected) / len(picked), "selection_sources": dict(Counter(item.name for _, item in selected)),
                "paddle_disagreements": len(selected) - correct_exacts,
                "paddle_proxy_risk": (len(selected) - correct_exacts) / len(selected) if selected else None,
                "heldout_ink_iou_all": sum(item.heldout_iou for _, item in selected) / len(picked),
                "heldout_ink_iou_selected": stats([item.heldout_iou for _, item in selected]),
                "heldout_trimmed_distance_selected": stats([item.heldout_distance for _, item in selected]),
                "controls_total": len(writer["controls"]), "known_correct_ink_accepted": good_controls,
                "known_wrong_label_accepted": wrong_controls,
                "known_correct_ink_acceptance": good_controls / len(writer["controls"]) if writer["controls"] else None,
                "known_wrong_label_acceptance": wrong_controls / len(writer["controls"]) if writer["controls"] else None}
        if details:
            item["targets_detail"] = [{"target": char, "choice": cand.name if cand else "abstain",
                                       "paddle_text": cand.paddle_text if cand else None,
                                       "heldout_ink_iou": cand.heldout_iou if cand else None,
                                       "reference_distance": cand.reference_distance if cand else None,
                                       "topology_delta": cand.topology_delta if cand else None}
                                      for char, cand in picked]
            item["controls_detail"] = [{"target": char, "wrong_label": wrong, "passed_wrong_control": accepts(rule, threshold, trap, char)}
                                       for char, _, wrong, trap in writer["controls"]]
        summary.append(item)
    keys = ("coverage", "paddle_proxy_risk", "heldout_ink_iou_all", "heldout_ink_iou_selected",
            "heldout_trimmed_distance_selected", "known_correct_ink_acceptance", "known_wrong_label_acceptance")
    return {"targets": sum(writer["targets"] for writer in summary), "selected": len(selected_all),
            "paddle_disagreements": sum(char != item.paddle_text for char, item in selected_all),
            "known_correct_ink_accepted": sum(writer["known_correct_ink_accepted"] for writer in summary),
            "known_wrong_label_accepted": sum(writer["known_wrong_label_accepted"] for writer in summary),
            "controls_total": sum(writer["controls_total"] for writer in summary),
            "selected_sources": dict(Counter(item.name for _, item in selected_all)),
            "writer_macro": {key: stats([item[key] for item in summary if item[key] is not None]) for key in keys},
            **({"writers": summary} if details else {})}


def calibration_choice(writers, rule, thresholds, max_wrong_acceptance):
    curve = [{"threshold": threshold, **score_policy(writers, rule, threshold)} for threshold in thresholds]
    qualified = [point for point in curve if point["writer_macro"]["known_wrong_label_acceptance"] <= max_wrong_acceptance]
    if not qualified:
        return None, curve
    best = max(qualified, key=lambda point: (
        point["writer_macro"]["coverage"], point["writer_macro"]["known_correct_ink_acceptance"],
        point["writer_macro"]["heldout_ink_iou_all"], -point["writer_macro"]["known_wrong_label_acceptance"],
    ))
    return best["threshold"], curve


def add_independent_content_scores(policies, writers, report):
    by_writer = {item["writer"]: item for item in report["per_writer"]}
    expected = {item["writer"]: item for item in writers}
    if len(by_writer) != len(report["per_writer"]) or by_writer.keys() != expected.keys():
        raise ValueError("Independent content report must cover exactly the routing test writers")
    choices = {"learned": "personal_style", "analytical": "analytical_style",
               "analytical_without_pass": "analytical_style"}
    for writer, evidence in by_writer.items():
        if evidence["report_sha256"] != expected[writer]["report_sha256"]:
            raise ValueError(f"Independent content report uses different glyph provenance for {writer}")
        labels = {char for char, _, _ in expected[writer]["pairs"]}
        for method in set(choices.values()):
            if evidence["methods"][method]["glyph_predictions"].keys() != labels:
                raise ValueError(f"Independent content report uses different target labels for {writer}")

    for policy in policies.values():
        top1 = top3 = 0
        for writer in policy["writers"]:
            methods = by_writer[writer["writer"]]["methods"]
            for result in writer["targets_detail"]:
                method = choices.get(result["choice"])
                predictions = methods[method]["glyph_predictions"][result["target"]] if method else []
                top1 += result["target"] in predictions[:1]
                top3 += result["target"] in predictions[:3]
        targets, selected = policy["targets"], policy["selected"]
        policy["independent_content"] = {
            "top1_correct": top1, "top3_correct": top3,
            "top1_accuracy_all": top1 / targets, "top3_accuracy_all": top3 / targets,
            "top1_accuracy_selected": top1 / selected if selected else None,
            "top3_accuracy_selected": top3 / selected if selected else None,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--develop", type=Path, required=True, help="Fixed development cohort reports")
    parser.add_argument("--test", type=Path, required=True, help="Do not use these untouched writers for calibration")
    parser.add_argument("--support-count", type=int, help="Required when a directory contains multiple tiers per writer")
    parser.add_argument("--expected-development-writers", type=int)
    parser.add_argument("--expected-test-writers", type=int)
    parser.add_argument("--require-matched-protocol", action="store_true",
                        help="Require same checkpoint, geometry mode, support tier and fixed target labels in both cohorts")
    parser.add_argument("--max-wrong-control", type=float, default=.05)
    parser.add_argument("--independent-content-report", type=Path,
                        help="Optional same-cohort output from score_closed_set_content.py")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 0 <= args.max_wrong_control <= 1:
        parser.error("--max-wrong-control must be between 0 and 1")

    development_reports = read_reports(args.develop, args.support_count)
    test_reports = read_reports(args.test, args.support_count)
    for cohort, authors, expected in (("development", development_reports, args.expected_development_writers),
                                      ("test", test_reports, args.expected_test_writers)):
        if expected is not None and len(authors) != expected:
            raise ValueError(f"Expected {expected} {cohort} writer reports, found {len(authors)}")
    assert_disjoint_cohorts(development=cohort_records(development_reports), test=cohort_records(test_reports))
    checkpoints = {report["shared_checkpoint"]["sha256"] for _, report in development_reports + test_reports}
    modes = {report.get("learned_geometry", "native") for _, report in development_reports + test_reports}
    target_sets = {tuple(sorted(report["held_out"])) for _, report in development_reports + test_reports}
    support_counts = {report["support_count"] for _, report in development_reports + test_reports}
    ocr_protocols = {json.dumps(report.get("ocr"), sort_keys=True) for _, report in development_reports + test_reports}
    protocols = (checkpoints, modes, target_sets, support_counts, ocr_protocols)
    if args.require_matched_protocol and not all(len(values) == 1 for values in protocols):
        raise ValueError("Development and test cohorts do not use the same model and evaluation protocol")
    development = load_cohort(development_reports)
    if not all(writer["controls"] for writer in development):
        raise ValueError("Each calibration writer must have at least two usable targets for wrong-label controls")
    grids = {"paddle": [0, .7, .85, .9, .95, .98, .99, .995, .999, 1],
             "shape": [(limit / 1000, topology) for limit in range(10, 101, 5) for topology in (0, 1, 2, 4, 8)]}
    calibration = {rule: calibration_choice(development, rule, candidates, args.max_wrong_control)
                   for rule, candidates in grids.items()}
    # Never use test glyphs or their scores in the threshold search above.
    test = load_cohort(test_reports)
    policies = {
        "always_learned": score_policy(test, "always", None, baseline="learned", details=True),
        "always_analytical": score_policy(test, "always", None, baseline="analytical", details=True),
    }
    for rule, (threshold, _) in calibration.items():
        if threshold is not None:
            policies[f"prefer_learned_then_analytical_{rule}"] = score_policy(test, rule, threshold, details=True)
            if rule == "paddle":
                policies["paddle_with_unverified_analytical_backstop"] = score_policy(
                    test, rule, threshold, analytical_backstop=True, details=True,
                )
    output = {
        "development_writers": len(development), "test_writers": len(test), "source_and_writer_disjoint": True,
        "same_checkpoint": len(checkpoints) == 1, "same_learned_geometry": len(modes) == 1,
        "same_target_labels": len(target_sets) == 1, "same_support_count": len(support_counts) == 1,
        "same_ocr_protocol": len(ocr_protocols) == 1, "ocr_protocols": [json.loads(item) for item in sorted(ocr_protocols)],
        "max_calibration_wrong_label_control_acceptance": args.max_wrong_control,
        "objective": "Among thresholds below the development wrong-label-control limit, maximize candidate coverage, then known-real acceptance, then held-out IoU. Test only fixed policies.",
        "evidence": {
            "paddle_proxy_risk": "Diagnostic disagreement among selected outputs. It is zero by construction when Paddle exact output selects the glyph.",
            "analytical_without_pass": "The optional full-coverage backstop emits an analytical candidate even if neither passes. Control acceptance measures the guard itself, not the unverified backstop.",
            "known_wrong_label_acceptance": "Closest alternative real handwriting label from the same writer and held-out set. These are deliberate wrong-codepoint substitutions, not estimates of production error.",
            "trimmed_distance": "Symmetric mean shortest ink distance after trimming the furthest 5 percent on a common canonical canvas. It measures geometry only.",
            "heldout_ink_iou": "Shape agreement with independently labelled same-writer held-out handwriting. All-target IoU counts abstention as zero. Neither shape nor agreement certifies reading accuracy or writer identity.",
        },
        "development": [{key: value for key, value in writer.items() if key not in ("pairs", "controls")} for writer in development],
        "test": [{key: value for key, value in writer.items() if key not in ("pairs", "controls")} for writer in test],
        "calibration": {rule: {"threshold": threshold, "curve": curve} for rule, (threshold, curve) in calibration.items()},
        "test_policies": policies,
    }
    if args.independent_content_report is not None:
        path = args.independent_content_report
        independent = json.loads(path.read_text(encoding="utf-8"))
        add_independent_content_scores(policies, test, independent)
        output["independent_content"] = {
            "report": str(path), "report_sha256": digest(path),
            "recognizer": independent["recognizer"], "scope": independent["scope"],
            "denominators": "All-target accuracy counts abstentions as misses. Selected-only accuracy counts emitted glyphs.",
        }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_json(args.output, output)
    for policy, result in policies.items():
        summary = {"chosen": result["selected_sources"], **result["writer_macro"]}
        if "independent_content" in result:
            summary["independent_content"] = result["independent_content"]
        print(policy, json.dumps(summary, ensure_ascii=False), flush=True)
    print(f"Wrote {args.output}", flush=True)


if __name__ == "__main__":
    main()
