"""Measure dependence on the correct writer's style independently of global geometry."""

from __future__ import annotations

import argparse
from dataclasses import replace
import json
from pathlib import Path
from statistics import mean

import numpy as np

from evaluate_personal_style import canonical, iou, load_writer, writer_split
from core.engines.personal import PersonalStyleEngine
from style_eval_protocol import audit_checkpoint


def generate_masks(engine, style, chars, strength=None):
    kwargs = {} if strength is None else {"deformation_strength": strength}
    return {glyph.char: canonical(glyph.image)
            for glyph in engine.generate_batch(style, chars, **kwargs)}


def compare(args):
    split = json.loads(args.split.read_text(encoding="utf-8"))
    target = split["held_out_chars"]
    tests = {item["writer"] for item in split["splits"]["test"]}
    training = {item["writer"] for item in split["splits"]["train"]}
    if training & tests or not target or set(target) & set(split["train_chars"]):
        raise ValueError("Expected a writer- and target-disjoint research split")
    writers = [load_writer(path) for path in args.writer_manifest]
    if len(writers) < 2 or len({writer.writer for writer in writers}) != len(writers):
        raise ValueError("Provide at least two distinct test writers")
    if any(writer.writer not in tests or not set(target) <= writer.truth.keys() for writer in writers):
        raise ValueError("Each manifest must contain the predefined held-out characters of a test writer")
    audit = audit_checkpoint(args.shared_checkpoint, args.reference_font, writers, [],
                             require_provenance=True, strict_targets=target)
    kwargs = {} if args.max_style_references is None else {"max_style_references": args.max_style_references}
    engine = PersonalStyleEngine(args.reference_font, args.shared_checkpoint, args.device, **kwargs)
    analytical = PersonalStyleEngine(args.reference_font)
    references = {}
    for writer in writers:
        support, _ = writer_split(writer, args.seed, len(target), target, args.support_count)
        support = set(support)
        references[writer.writer] = [(char, arr) for char, arr in writer.records if char in support]
    styles = {writer: engine.fit_style(samples) for writer, samples in references.items()}
    results = []
    for writer in writers:
        base_style = analytical.fit_style(references[writer.writer])
        matched = styles[writer.writer]
        if args.learned_geometry == "calibrated":
            matched = replace(matched, geometry=base_style.geometry)
        matched_glyphs = generate_masks(engine, matched, target, args.deformation_strength)
        matched_ious = {char: iou(writer.truth[char], matched_glyphs[char]) if char in matched_glyphs else 0
                        for char in target}
        base_masks = generate_masks(analytical, base_style, target)
        combined = (matched_glyphs if args.learned_geometry == "calibrated"
                    else generate_masks(engine, replace(matched, geometry=base_style.geometry),
                                        target, args.deformation_strength))
        base_iou = mean(iou(writer.truth[c], base_masks[c]) if c in base_masks else 0 for c in target)
        combined_iou = mean(iou(writer.truth[c], combined[c]) if c in combined else 0 for c in target)
        alternatives = []
        for name, other in styles.items():
            if name == writer.writer:
                continue
            swapped = generate_masks(engine, replace(other, geometry=matched.geometry),
                                     target, args.deformation_strength)
            alternate_ious = {char: iou(writer.truth[char], swapped[char]) if char in swapped else 0
                              for char in target}
            matches = set(matched_glyphs) & set(swapped)
            alternatives.append({
                "other_writer": name,
                "mean_iou": mean(alternate_ious.values()),
                "matched_preferred": sum(matched_ious[c] > alternate_ious[c] for c in target),
                "swapped_preferred": sum(matched_ious[c] < alternate_ious[c] for c in target),
                "changed_glyphs": sum(not (matched_glyphs[c] == swapped[c]).all() for c in matches),
            })
        matched_mean = mean(matched_ious.values())
        swapped_mean = mean(row["mean_iou"] for row in alternatives)
        results.append({
            "writer": writer.writer, "support_occurrences": matched.sample_count,
            "support_distinct_characters": matched.unique_characters,
            "matched_mean_iou": matched_mean, "swapped_mean_iou": swapped_mean,
            "matched_minus_swapped_mean_iou": matched_mean - swapped_mean,
            "analytical_iou": base_iou, "learned_with_analytical_geometry_iou": combined_iou,
            "learned_minus_analytical_same_geometry_iou": combined_iou - base_iou,
            "alternatives": alternatives,
        })
    # Glyphs from one of these writers are correlated. Resample writers, not characters.
    deltas = np.asarray([row["matched_minus_swapped_mean_iou"] for row in results], dtype=float)
    samples = np.random.default_rng(args.seed).choice(deltas, size=(4000, len(deltas))).mean(axis=1)
    return {
        "holdout_chars": target,
        "target_count": len(target),
        "test_writers": len(results),
        "learned_geometry": args.learned_geometry,
        "deformation_strength": args.deformation_strength,
        "max_style_references": args.max_style_references,
        "support_count": args.support_count,
        "checkpoint": str(args.shared_checkpoint),
        "checkpoint_sha256": engine.checkpoint_fingerprint,
        "split_audit": audit,
        "matched_macro_iou": mean(row["matched_mean_iou"] for row in results),
        "swapped_macro_iou": mean(row["swapped_mean_iou"] for row in results),
        "matched_minus_swapped_macro_iou": float(deltas.mean()),
        "matched_minus_swapped_writer_bootstrap_95_interval": np.quantile(samples, [.025, .975]).tolist(),
        "learned_minus_analytical_same_geometry_macro_iou": mean(
            row["learned_minus_analytical_same_geometry_iou"] for row in results
        ),
        "per_writer": results,
        "metric_scope": "Compare each test writer's correct learned style against other test writers' learned "
                        "styles under the correct writer's fixed global geometry. For a second ablation, "
                        "run the model on exactly the same geometry as the analytical method. Ink IoU "
                        "is a spatial diagnostic, not a human handwriting attribution score.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", type=Path, required=True)
    parser.add_argument("--writer-manifest", action="append", type=Path, required=True)
    parser.add_argument("--reference-font", type=Path, required=True)
    parser.add_argument("--shared-checkpoint", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--learned-geometry", choices=("robust", "calibrated"), default="robust")
    parser.add_argument("--deformation-strength", type=float)
    parser.add_argument("--max-style-references", type=int)
    parser.add_argument("--support-count", type=int)
    parser.add_argument("--seed", type=int, default=2026)
    args = parser.parse_args()
    result = compare(args)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k not in {"per_writer", "split_audit"}},
                     ensure_ascii=False))
