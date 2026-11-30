"""Evaluate same-writer component transfer on fixed held-out Hanzi."""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import replace
import json
from math import fsum
from pathlib import Path
from statistics import mean
from time import perf_counter

import numpy as np

from evaluate_personal_style import (
    ResearchOcrCache, as_raster, canonical, contact_sheet, iou, load_writer,
    score_method, verify_ttf, writer_split,
)
from score_closed_set_content import HandwritingTemplates, score_predictions
from style_eval_protocol import audit_checkpoint, digest, read_target_labels, write_json
from core.engines.personal import PersonalStyleEngine
from core.engines.personal_components import ComponentBox, ComponentStyleEngine
from core.font_builder import build_ttf_from_images
from core.ocr import OCRService
from PIL import ImageFont


def images_by_char(glyphs):
    return {glyph.char: glyph.image for glyph in glyphs}


def masks_by_char(images):
    return {char: canonical(image) for char, image in images.items()}


def matched_ink_iou(truth, raster):
    return iou(truth, raster) if raster is not None else 0.0


def writer_bootstrap(values, seed):
    if not values:
        return None
    values = np.asarray(values)
    draws = np.random.default_rng(seed).choice(values, size=(4000, len(values))).mean(axis=1)
    return {"mean": float(values.mean()), "writers": len(values),
            "95_interval": np.quantile(draws, [.025, .975]).tolist()}


def choose_support_for_components(candidates, targets, layouts, limit):
    """Choose labels by requested component coverage before seeing any handwriting."""
    demand = Counter(box.key for char in targets for box in layouts.get(char, ()))
    evidence = Counter()
    support = []
    available = {char: {box.key for box in layouts.get(char, ()) if box.key in demand}
                 for char in candidates}
    while available and len(support) < limit:
        def gain(char):
            return fsum(demand[key] / (1 + evidence[key]) ** 2 for key in available[char])

        selected = max(available, key=gain)
        support.append(selected)
        evidence.update(available.pop(selected))
    return sorted(support)


def fit_writer(writer, args, labels, engine, analytical):
    requested_count = args.support_count if args.support_selection == "seeded" else None
    support, _ = writer_split(writer, args.seed, len(labels), labels, requested_count)
    if args.support_selection == "component-coverage":
        support = choose_support_for_components(support, labels, engine.layouts, args.support_count)
    support_set = set(support)
    records = [(char, image) for char, image in writer.records if char in support_set]
    start = perf_counter()
    base = engine.base_engine.fit_style(records)
    base = replace(base, geometry=analytical.fit_style(records).geometry)
    style = engine.fit_style(records, base_style=base)
    return support, style, perf_counter() - start


def swap_conditioning(engine, target_style, other_style, labels, truth, strength):
    shared_keys = target_style.components.keys() & other_style.components.keys()
    if not shared_keys:
        return []
    correct = replace(target_style, components={key: target_style.components[key] for key in shared_keys})
    switched = replace(target_style, components={key: other_style.components[key] for key in shared_keys})
    first, first_meta = engine.generate_with_report(correct, labels, component_strength=strength)
    second, second_meta = engine.generate_with_report(switched, labels, component_strength=strength)
    first_images, second_images = images_by_char(first), images_by_char(second)
    first_masks, second_masks = masks_by_char(first_images), masks_by_char(second_images)
    output = []
    for char in labels:
        if (first_meta.get(char, {}).get("applied_components", 0)
                and second_meta.get(char, {}).get("applied_components", 0)):
            reference = iou(truth[char], first_masks[char])
            swapped = iou(truth[char], second_masks[char])
            region = engine.component_region(char, target_style.base_style.geometry, shared_keys)
            local_truth = truth[char] & region
            first_local = (first_images[char] < 128) & region
            second_local = (second_images[char] < 128) & region
            output.append({"char": char, "matched_iou": reference, "swapped_iou": swapped,
                           "delta": reference - swapped,
                           "local_delta": iou(local_truth, first_local) - iou(local_truth, second_local),
                           "changed": not np.array_equal(first_masks[char], second_masks[char])})
    return output


def measure_writer(args, writer, support, style, fit_seconds, engine,
                   comparison_styles, labels, output, classifier, ocr):
    truth = {char: canonical(as_raster(writer.truth[char])) for char in labels}
    baseline = images_by_char(engine.base_engine.generate_batch(style.base_style, labels))
    started = perf_counter()
    glyphs, coverage = engine.generate_with_report(style, labels, component_strength=args.component_strength)
    timings = {"fit_seconds": round(fit_seconds, 3), "component_generation_seconds": round(perf_counter() - started, 3)}
    generated = images_by_char(glyphs)
    rasters = {"baseline": baseline, "components": generated}
    methods = {"truth": truth}
    fonts = {}
    for name, images in rasters.items():
        mask = masks_by_char(images)
        methods[name] = mask
        path = output / f"{name}.ttf"
        build_ttf_from_images(images, path, f"ComponentStudy-{name}-{writer.writer}", f"Component Study {name}")
        fonts[name], methods[name + "_ttf"] = verify_ttf(path, labels, images)
    comparison = output / "comparison.png"
    contact_sheet(comparison, labels, methods, ImageFont.truetype(str(args.reference_font), 18))
    scores = {name: score_method(labels, masks, truth, ocr, rasters.get(name))
              for name, masks in methods.items()}
    if classifier:
        recognition = {name: score_predictions(labels, classifier.predict(mask)) for name, mask in methods.items()}
    else:
        recognition = None
    applied = [char for char in labels if coverage.get(char, {}).get("applied_components", 0)]
    matched = [char for char in labels if coverage.get(char, {}).get("matched_components", 0)]
    deltas = {char: matched_ink_iou(truth[char], methods["components"].get(char))
              - matched_ink_iou(truth[char], methods["baseline"].get(char)) for char in labels}
    swaps = [{"writer": name, "shared": swap_conditioning(engine, style, swapped, labels, truth,
                                                         args.component_strength)}
             for name, swapped in comparison_styles]
    for points in swaps:
        if points["shared"]:
            points["mean_delta"] = mean(row["delta"] for row in points["shared"])
            points["mean_local_delta"] = mean(row["local_delta"] for row in points["shared"])
    report = {
        "writer": writer.writer, "support": support, "targets": labels,
        "component_keys": len(style.components), "coverage": coverage, "applied_chars": applied,
        "matched_chars": matched, "deltas": deltas, "scores": scores, "content_templates": recognition,
        "fonts": fonts, "writer_swaps": swaps, "timings": timings,
    }
    if hasattr(style, "save"):
        style.save(output / "style.json")
    write_json(output / "report.json", report)
    return report


def aggregate(reports, labels, args, audit):
    compared = len(labels) * len(reports)
    methods = {}
    for name in reports[0]["scores"]:
        table = {
            "mean_iou": mean(report["scores"][name]["mean_iou"] for report in reports),
            "nonblank": sum(report["scores"][name]["nonblank"] for report in reports),
        }
        if args.with_ocr:
            table["paddle_exact"] = sum(report["scores"][name]["ocr_exact"] for report in reports)
        if reports[0]["content_templates"] is not None:
            table["closed_set_exact"] = sum(report["content_templates"][name]["top1_correct"] for report in reports)
        methods[name] = table
    swaps = [[row["mean_delta"] for row in report["writer_swaps"] if row["shared"]] for report in reports]
    local_swaps = [[row["mean_local_delta"] for row in report["writer_swaps"] if row["shared"]]
                   for report in reports]
    return {
        "writers": len(reports), "targets_per_writer": len(labels), "writer_target_pairs": compared,
        "support_count": args.support_count, "support_selection": args.support_selection,
        "component_strength": args.component_strength,
        "targets": labels, "audit": audit, "methods": methods,
        "layout_targets": sum(bool(row["layout_components"]) for report in reports for row in report["coverage"].values()),
        "matched_targets": sum(len(report["matched_chars"]) for report in reports),
        "applied_targets": sum(len(report["applied_chars"]) for report in reports),
        "component_ttf_rendered": sum(report["fonts"]["components"]["rendered"] for report in reports),
        "components_minus_baseline_all": writer_bootstrap(
            [mean(report["deltas"].values()) for report in reports], args.seed),
        "components_minus_baseline_applied": writer_bootstrap(
            [mean(report["deltas"][char] for char in report["applied_chars"])
             for report in reports if report["applied_chars"]], args.seed),
        "same_writer_minus_swapped": writer_bootstrap([mean(item) for item in swaps if item], args.seed),
        "same_writer_minus_swapped_component_region": writer_bootstrap(
            [mean(item) for item in local_swaps if item], args.seed),
        "swap_glyph_pairs": sum(len(row["shared"]) for report in reports for row in report["writer_swaps"]),
        "swap_pairs_changed": sum(point["changed"] for report in reports for row in report["writer_swaps"]
                                  for point in row["shared"]),
        "mean_fit_seconds": mean(report["timings"]["fit_seconds"] for report in reports),
    }


def run(args):
    from component_resources import load_component_labels

    labels = read_target_labels(args.held_out_file)
    writers = [load_writer(path) for path in args.writer_manifest]
    development = [load_writer(path) for path in args.development_writer_manifest or []]
    if len(writers) < 2 or not labels:
        raise ValueError("At least two evaluation writers and a fixed target list are required")
    if args.expected_writers is not None and len(writers) != args.expected_writers:
        raise ValueError(f"Expected {args.expected_writers} evaluation writers")
    audit = audit_checkpoint(args.shared_checkpoint, args.reference_font, writers, development,
                             require_provenance=True, strict_targets=labels)
    used_labels = set().union(*(writer.annotations for writer in writers))
    layouts = {char: [ComponentBox(entry.char, entry.role, entry.bounds) for entry in records]
               for char, records in load_component_labels(args.dictionary).items() if char in used_labels}
    base_engine = PersonalStyleEngine(args.reference_font, args.shared_checkpoint, args.device,
                                      max_style_references=args.support_count)
    engine = ComponentStyleEngine(base_engine, layouts, boxes_relative_to_ink=True)
    analytical = PersonalStyleEngine(args.reference_font)
    fitted = [fit_writer(writer, args, labels, engine, analytical) for writer in writers]
    if development and (len(development) < 3 or any(not set(labels) <= writer.truth.keys() for writer in development)):
        raise ValueError("Template evidence requires at least three development writers with all target labels")
    classifier = HandwritingTemplates(development, labels) if development else None
    ocr = ResearchOcrCache(OCRService(cpu_threads=2, isolated_glyphs=True)) if args.with_ocr else None
    args.output.mkdir(parents=True, exist_ok=False)
    reports = []
    for index, (writer, (support, style, seconds)) in enumerate(zip(writers, fitted, strict=True)):
        # Pair with up to three other writers, in a fixed cyclic order.
        swaps = [(writers[j].writer, fitted[j][1]) for j in
                 ((index + offset) % len(writers) for offset in range(1, min(4, len(writers))))]
        output = args.output / f"writer-{index + 1}"
        output.mkdir()
        report = measure_writer(args, writer, support, style, seconds, engine, swaps, labels,
                                output, classifier, ocr)
        reports.append(report)
        print(json.dumps({"writer": writer.writer, "matched_targets": len(report["matched_chars"]),
                          "applied_targets": len(report["applied_chars"]),
                          "mean_delta": mean(report["deltas"].values())}, ensure_ascii=False), flush=True)
    summary = aggregate(reports, labels, args, audit)
    summary["dictionary_sha256"] = digest(args.dictionary)
    write_json(args.output / "summary.json", summary)
    print(json.dumps({k: v for k, v in summary.items() if k not in ("audit", "targets")},
                     ensure_ascii=False), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--writer-manifest", type=Path, action="append", required=True)
    parser.add_argument("--development-writer-manifest", type=Path, action="append")
    parser.add_argument("--expected-writers", type=int)
    parser.add_argument("--reference-font", type=Path, required=True)
    parser.add_argument("--shared-checkpoint", type=Path, required=True)
    parser.add_argument("--dictionary", type=Path, required=True)
    parser.add_argument("--held-out-file", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--support-count", type=int, default=128)
    parser.add_argument("--support-selection", choices=("seeded", "component-coverage"), default="seeded")
    parser.add_argument("--component-strength", type=float, default=1.0)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--with-ocr", action="store_true")
    run(parser.parse_args())
