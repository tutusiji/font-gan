"""Cross-check character identity with handwritten templates outside the model and PaddleOCR."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from evaluate_personal_style import as_raster, load_writer, verify_ttf
from style_eval_protocol import assert_disjoint_cohorts, digest, manifest_records, read_target_labels, write_json


class HandwritingTemplates:
    """Classify among the fixed experimental targets by normalized HOG similarity."""

    def __init__(self, writers, labels):
        self.labels = labels
        self.descriptor = cv2.HOGDescriptor((64, 64), (16, 16), (8, 8), (8, 8), 9)
        self.template_features = np.asarray([
            [self.features(writer.truth[char]) for char in labels] for writer in writers
        ], dtype=np.float32)

    def features(self, mask):
        view = cv2.resize(as_raster(mask), (64, 64), interpolation=cv2.INTER_AREA)
        description = self.descriptor.compute(view)
        return description / max(np.linalg.norm(description), 1e-6)

    def predict(self, masks):
        if not masks:
            return {}
        chars = list(masks)
        embeddings = np.stack([self.features(masks[char]) for char in chars])
        templates = self.template_features.reshape(-1, embeddings.shape[-1])
        similarities = (embeddings @ templates.T).reshape(len(chars), -1, len(self.labels))
        # Average the two closest exemplars of each class so a single template
        # cannot dominate when handwriting from another writer resembles it.
        scores = np.sort(similarities, axis=1)[:, -2:, :].mean(axis=1)
        ranked = np.argsort(-scores, axis=1, kind="stable")[:, :3]
        return {char: [self.labels[index] for index in order]
                for char, order in zip(chars, ranked, strict=True)}


def score_predictions(labels, observed):
    return {
        "glyph_count": len(labels), "nonblank_count": len(observed),
        "top1_correct": sum(char in observed and observed[char][0] == char for char in labels),
        "top3_correct": sum(char in observed.get(char, []) for char in labels),
        "glyph_predictions": {char: observed.get(char, []) for char in labels},
    }


def read_candidate_masks(directory, labels):
    masks = {}
    for char in labels:
        path = directory / f"U+{ord(char):04X}.png"
        if path.is_file():
            image = cv2.imdecode(np.frombuffer(path.read_bytes(), dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
            if image is None:
                raise ValueError(f"Could not decode {path}")
            mask = image < 128
            if mask.any():
                masks[char] = mask
    return masks


def prepare_reports(args, labels, templates):
    reports = []
    seen = set()
    candidates = ["truth", "reference", "analytical_style", "personal_style"]
    for path in sorted(args.results.glob("writer-*/**/report.json")):
        report = json.loads(path.read_text(encoding="utf-8"))
        if args.support_count is not None and args.support_count != report["support_count"]:
            continue
        writer = report["writer"]
        if writer in seen or report["held_out"] != labels:
            raise ValueError(f"Expected one matching target report per writer, got {path}")
        audit = report.get("split_audit") or {}
        if not audit.get("writer_disjoint") or not audit.get("pretraining_targets_disjoint"):
            raise ValueError(f"Expected verified writer- and label-disjoint model evaluation: {path}")
        folder = path.parent
        masks = {method: read_candidate_masks(folder / method, labels) for method in candidates}
        ttf = folder / "unseen.ttf"
        if ttf.is_file():
            _, masks["unseen_ttf"] = verify_ttf(ttf, labels, {})
        truth = masks["truth"]
        if set(truth) != set(labels):
            raise ValueError(f"Missing independent true glyphs for {writer}")
        # An intentionally incorrect next label is a negative check on memorized
        # expected targets or fallback masquerading as recognition.
        shifted = labels[1:] + labels[:1]
        masks["wrong_label_control"] = {char: truth[other]
                                        for char, other in zip(labels, shifted, strict=True)}
        scores = {method: score_predictions(labels, templates.predict(images))
                  for method, images in masks.items()}
        reports.append({
            "writer": writer, "report": str(path), "report_sha256": digest(path),
            "support_count": report["support_count"],
            "source_sha256": sorted({entry["sha256"] for entry in report["provenance"]["sources"]}),
            "methods": scores,
        })
        seen.add(writer)
    if not reports:
        raise ValueError("No matching independently evaluated writer reports")
    return reports


def run(args):
    labels = read_target_labels(args.held_out_file)
    if labels is None or len(labels) < 4:
        raise ValueError("The content check requires at least four held-out labels")
    development = [load_writer(path) for path in args.development_writer_manifest]
    if len(development) < 3 or any(not set(labels) <= writer.truth.keys() for writer in development):
        raise ValueError("Need at least three development writers with labeled true examples for every target")
    development_records = manifest_records(development)
    assert_disjoint_cohorts(development=development_records)
    leave_one_out = []
    for index, writer in enumerate(development):
        model = HandwritingTemplates(development[:index] + development[index + 1:], labels)
        predictions = model.predict({char: writer.truth[char] for char in labels})
        leave_one_out.append(score_predictions(labels, predictions))

    model = HandwritingTemplates(development, labels)
    reports = prepare_reports(args, labels, model)
    if args.expected_writers is not None and len(reports) != args.expected_writers:
        raise ValueError(f"Expected {args.expected_writers} complete writer reports, got {len(reports)}")
    assert_disjoint_cohorts(development=development_records, test=reports)
    aggregate = {}
    for result in reports:
        for method, scores in result["methods"].items():
            totals = aggregate.setdefault(method, dict.fromkeys(
                ("glyph_count", "nonblank_count", "top1_correct", "top3_correct"), 0
            ))
            for metric in totals:
                totals[metric] += scores[metric]
    payload = {
        "recognizer": "64 px HOG, average two closest cosine templates per target class",
        "scope": "Development truth is the only training data. This ignores PaddleOCR entirely and "
                 "measures fixed-set retrieval only; it cannot detect substitutions outside the target set.",
        "labels": labels, "development_writers": len(development), "test_writers": len(reports),
        "development_leave_one_writer_out_top1": sum(row["top1_correct"] for row in leave_one_out),
        "development_count": len(development) * len(labels), "methods": aggregate, "per_writer": reports,
    }
    write_json(args.output, payload)
    print(json.dumps({k: v for k, v in payload.items() if k not in {"labels", "per_writer"}}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--development-writer-manifest", type=Path, action="append", required=True)
    parser.add_argument("--held-out-file", type=Path, required=True)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--support-count", type=int)
    parser.add_argument("--expected-writers", type=int)
    parser.add_argument("--output", type=Path, required=True)
    run(parser.parse_args())
