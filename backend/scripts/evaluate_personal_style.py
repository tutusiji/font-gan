"""Evaluate a personal style engine on reviewed handwriting photos."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from contextlib import nullcontext
from dataclasses import dataclass, replace
from hashlib import sha256
from importlib.metadata import version
import itertools
import json
from pathlib import Path
import random
import sys
from time import perf_counter
from unittest.mock import patch

import cv2
import numpy as np
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from core.font_builder import build_ttf_from_images
from core.ocr import OCRService, _is_chinese
from core.preprocessor import normalize_glyph
from scripts.style_eval_protocol import audit_checkpoint, digest, read_target_labels, write_json

SIZE = 128
INK_SIZE = 102
PILOT = BACKEND_DIR / "storage" / "handwriting-pilot" / "ground-truth.json"
DEFAULT_REFERENCE = Path("C:/Windows/Fonts/simsun.ttc")
DEFAULT_OUTPUT = BACKEND_DIR / "storage" / "personal-style-experiment"


@dataclass
class WriterSamples:
    writer: str
    provenance: dict
    annotations: dict[str, np.ndarray]
    truth: dict[str, np.ndarray]
    records: list[tuple[str, np.ndarray]]


def ink_mask(marks: np.ndarray) -> np.ndarray:
    """Crop to ink, scale its longest dimension to 102 px and center it."""
    x, y, width, height = cv2.boundingRect(marks)
    output = np.zeros((SIZE, SIZE), dtype=bool)
    if not width or not height:
        return output
    scale = INK_SIZE / max(width, height)
    w, h = max(1, round(width * scale)), max(1, round(height * scale))
    crop = marks[y:y + height, x:x + width]
    left, top = (SIZE - w) // 2, (SIZE - h) // 2
    output[top:top + h, left:left + w] = cv2.resize(crop, (w, h), interpolation=cv2.INTER_AREA) >= 128
    return output


def canonical(image: np.ndarray) -> np.ndarray:
    return ink_mask(np.where(image < 128, 255, 0).astype(np.uint8))


def as_raster(mask: np.ndarray) -> np.ndarray:
    return np.where(mask, 0, 255).astype(np.uint8)


def iou(first: np.ndarray, second: np.ndarray) -> float:
    intersection, union = np.count_nonzero(first & second), np.count_nonzero(first | second)
    return float(intersection / union) if union else 0.0


def split_labels(labels, seed: int, count: int) -> tuple[list[str], list[str]]:
    unique = sorted(set(labels))
    if not 0 < count < len(unique):
        raise ValueError(f"Holdout size must be between 1 and {len(unique) - 1}")
    held_out = sorted(random.Random(seed).sample(unique, count))
    return sorted(set(unique).difference(held_out)), held_out


def writer_split(samples, seed, holdout_count, fixed_targets=None, support_count=None):
    if fixed_targets is None:
        train, held_out = split_labels(samples.annotations, seed, holdout_count)
    else:
        absent = set(fixed_targets).difference(samples.annotations)
        if absent:
            raise ValueError(f"Writer {samples.writer!r} lacks fixed target labels: {''.join(sorted(absent))}")
        held_out = fixed_targets
        train = sorted(set(samples.annotations).difference(held_out))
    if support_count is not None:
        if support_count > len(train):
            raise ValueError(f"Writer {samples.writer!r} has fewer than {support_count} non-target labels")
        random.Random(seed).shuffle(train)
        train = sorted(train[:support_count])
    if len(train) < 2:
        raise ValueError(f"Writer {samples.writer!r} needs at least two non-target support labels")
    return train, held_out


def load_writer(manifest_path: Path) -> WriterSamples:
    """Keep all local crops for fitting and the first per label for comparison."""
    manifest_path = manifest_path.resolve()
    doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    sources = doc.get("sources") or [doc["source"]]
    writer = doc.get("writer")
    if writer is None and len(sources) == 1:
        writer = Path(sources[0]["filename"]).stem
    if not isinstance(writer, str) or not writer.strip():
        raise ValueError(f"Manifest needs a writer identifier: {manifest_path}")
    writer = writer.strip()

    photos = {}
    provenance = {"manifest_sha256": sha256(manifest_path.read_bytes()).hexdigest(), "sources": []}
    for entry in sources:
        filename = entry["filename"]
        path = (manifest_path.parent / filename).resolve()
        if not path.is_relative_to(manifest_path.parent) or filename in photos:
            raise ValueError(f"Invalid or duplicate source filename: {filename}")
        encoded = path.read_bytes()
        image = cv2.imdecode(np.frombuffer(encoded, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
        if image is None:
            raise ValueError(f"Invalid grayscale image: {filename}")
        height, width = image.shape
        if width != entry.get("width", width) or height != entry.get("height", height):
            raise ValueError(f"Manifest dimensions differ from decoded pixels: {filename}")
        digest = sha256(encoded).hexdigest()
        if entry.get("sha256", digest) != digest:
            raise ValueError(f"Source image does not match its expected SHA-256: {filename}")
        photos[filename] = image
        provenance["sources"].append({
            "filename": filename, "sha256": digest, "width": width, "height": height,
            "url": entry.get("url"), "license": entry.get("license"),
        })

    annotations, truth, records = {}, {}, []
    for entry in doc["glyphs"]:
        char = entry.get("char", entry.get("text"))
        if not isinstance(char, str) or len(char) != 1 or not _is_chinese(char):
            raise ValueError(f"Expected a single reviewed Hanzi, got {char!r}")
        filename = entry.get("file")
        if filename is None and len(photos) == 1:
            filename = next(iter(photos))
        if filename not in photos:
            raise ValueError(f"Unknown source for {char!r}: {filename}")
        image = photos[filename]
        x, y, w, h = (entry[key] for key in ("x", "y", "w", "h"))
        if not all(isinstance(n, int) for n in (x, y, w, h)):
            raise ValueError(f"Crop coordinates must be integers: {char!r}")
        if not (0 <= x < x + w <= image.shape[1] and 0 <= y < y + h <= image.shape[0]):
            raise ValueError(f"Crop is outside {filename} for {char!r}")
        crop = image[y:y + h, x:x + w]
        _, ink = cv2.threshold(crop, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
        mask = ink_mask(ink)
        if not mask.any():
            raise ValueError(f"The reviewed crop is blank: {char!r}")
        normalized = normalize_glyph(crop)
        records.append((char, normalized))
        if char not in annotations:
            annotations[char] = normalized
            truth[char] = mask

    return WriterSamples(writer, provenance, annotations, truth, records)


def centered_font_image(font, char: str, *, canvas: int = SIZE) -> np.ndarray:
    image = Image.new("L", (canvas, canvas), 255)
    draw = ImageDraw.Draw(image)
    left, top, right, bottom = draw.textbbox((0, 0), char, font=font)
    draw.text(((canvas - right - left) / 2, (canvas - bottom - top) / 2), char,
              font=font, fill=0)
    return np.asarray(image)


def transform_reference(mask: np.ndarray, width_scale: float, shear: float, ink_delta: int) -> np.ndarray:
    """Preserve the original pilot's affine and stroke-weight control."""
    dimension = SIZE + 64
    center = (SIZE - 1) / 2
    origin = (dimension - 1) / 2
    transform = np.array([
        [width_scale, shear, origin - (width_scale + shear) * center],
        [0, 1, origin - center],
    ])
    raster = cv2.warpAffine(mask.astype(np.uint8) * 255, transform,
                            (dimension, dimension), flags=cv2.INTER_LINEAR)
    _, raster = cv2.threshold(raster, 127, 255, cv2.THRESH_BINARY)
    if ink_delta:
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        adjust = cv2.dilate if ink_delta > 0 else cv2.erode
        raster = adjust(raster, kernel, iterations=abs(ink_delta))
    return ink_mask(raster)


def fit_affine(train: list[str], reference: Mapping[str, np.ndarray], truth: Mapping[str, np.ndarray]):
    if not train:
        return (1.0, 0.0, 0), 0.0
    best = (1.0, 0.0, 0)
    best_score = float(np.mean([iou(reference[char], truth[char]) for char in train]))
    candidates = itertools.product((0.75, 0.85, 0.95, 1.0, 1.05, 1.15, 1.25),
                                   (-0.25, -0.125, 0.0, 0.125, 0.25), (-2, -1, 0, 1, 2))
    for candidate in candidates:
        score = float(np.mean([iou(transform_reference(reference[c], *candidate), truth[c]) for c in train]))
        if score > best_score:
            best, best_score = candidate, score
    return best, best_score


def verify_ttf(path: Path, labels: list[str], rasters: Mapping[str, np.ndarray]):
    with TTFont(path, checkChecksums=2) as font:
        font.ensureDecompiled()
        cmap = font.getBestCmap()
        extra = [chr(code) for code in sorted(cmap) if code != 32 and chr(code) not in labels]
        counts = {char: font["glyf"][cmap[ord(char)]].numberOfContours if ord(char) in cmap else None
                  for char in labels}
    renderer = ImageFont.truetype(str(path), SIZE)
    renders = {char: canonical(centered_font_image(renderer, char, canvas=2 * SIZE))
               for char, contours in counts.items() if contours}
    records = [{"char": char, "mapped": counts[char] is not None,
                "outline": bool(counts[char]), "renders_ink": bool(renders.get(char, np.zeros(1)).any()),
                "input_to_ttf_iou": iou(canonical(rasters[char]), renders[char])
                if char in renders and char in rasters else None} for char in labels]
    return {
        "file": path.name, "bytes": path.stat().st_size, "sha256": sha256(path.read_bytes()).hexdigest(),
        "requested": len(labels),
        "cmap_chars": [chr(code) for code in sorted(cmap)],
        "extra_nonspace_chars": extra,
        "mapped": sum(row["mapped"] for row in records),
        "outlined": sum(row["outline"] for row in records),
        "rendered": sum(row["renders_ink"] for row in records),
        "glyphs": records,
    }, renders


def score_method(expected, masks, truth, ocr, images=None):
    predictions = {}
    if ocr is not None:
        labels = [char for char in expected if char in masks and masks[char].any()]
        crops = [cv2.cvtColor(as_raster(masks[char]) if images is None else images[char],
                              cv2.COLOR_GRAY2BGR) for char in labels]
        predictions = dict(zip(labels, ocr.recognize_crops(crops), strict=True))
    records = []
    for char in expected:
        mask = masks.get(char)
        nonblank = mask is not None and bool(mask.any())
        record = {"char": char, "present": mask is not None, "nonblank": nonblank,
                  "iou": iou(truth[char], mask) if nonblank else 0.0}
        if ocr is not None:
            text, confidence = predictions.get(char) or ("", 0.0)
            hanzi = next((token for token in text if _is_chinese(token)), "")
            record["ocr"] = {"text": text, "hanzi": hanzi, "confidence": confidence,
                             "hanzi_match": hanzi == char, "exact": text == char}
        records.append(record)
    result = {"count": len(expected), "available": sum(row["present"] for row in records),
              "nonblank": sum(row["nonblank"] for row in records),
              "mean_iou": float(np.mean([row["iou"] for row in records])), "glyphs": records}
    if ocr is not None:
        result["ocr_exact"] = sum(row["ocr"]["exact"] for row in records)
        result["ocr_hanzi_match"] = sum(row["ocr"]["hanzi_match"] for row in records)
    return result


class ResearchOcrCache:
    """Reuse predictions for identical input rasters used by multiple writers."""

    def __init__(self, recognizer):
        self.recognizer = recognizer
        self._predictions = {}

    def recognize_crops(self, crops):
        keys = [(crop.shape, sha256(crop.tobytes()).digest()) for crop in crops]
        unseen = {key: crop for key, crop in zip(keys, crops, strict=True)
                  if key not in self._predictions}
        if unseen:
            self._predictions.update(zip(unseen, self.recognizer.recognize_crops(list(unseen.values())),
                                         strict=True))
        return [self._predictions[key] for key in keys]


def contact_sheet(path, labels, rows, font):
    cell = 74
    header = 26
    label_width = 110
    columns = min(8, len(labels))
    panel_height = header + len(rows) * cell
    image = Image.new("RGB", (label_width + columns * cell,
                             panel_height * ((len(labels) + columns - 1) // columns)), "#eaf0ec")
    draw = ImageDraw.Draw(image)
    for i, char in enumerate(labels):
        block, column = divmod(i, columns)
        top = block * panel_height
        left = label_width + column * cell
        draw.text((left + (cell - 20) // 2, top + 5), char, font=font, fill="#182e26")
        for row, (name, masks) in enumerate(rows.items()):
            y = top + header + row * cell
            if column == 0:
                draw.text((6, y + cell // 2), name, fill="#182e26")
            if char in masks:
                tile = Image.fromarray(as_raster(masks[char])).resize((cell - 6, cell - 6))
                image.paste(tile, (left + 3, y + 3))
    image.save(path)


def fit_and_generate(engine, records, held_out, geometry=None, deformation_strength=None):
    start = perf_counter()
    style = engine.fit_style(records)
    if geometry is not None:
        style = replace(style, geometry=geometry)
    fit_seconds = perf_counter() - start
    start = perf_counter()
    kwargs = {} if deformation_strength is None else {"deformation_strength": deformation_strength}
    glyphs = engine.generate_batch(style, held_out, **kwargs)
    generate_seconds = perf_counter() - start
    generated = {glyph.char: glyph.image for glyph in glyphs}
    if len(generated) != len(glyphs) or not set(generated).issubset(held_out):
        raise ValueError("Unexpected or duplicate labels returned by personal style generation")
    return style, generated, {"fit_seconds": round(fit_seconds, 3),
                              "generate_seconds": round(generate_seconds, 3),
                              "used_training_occurrences": style.sample_count,
                              "used_support_labels": style.unique_characters,
                              "max_style_references": getattr(engine, "max_style_references", None)}


def paired_deltas(learned, analytical):
    if [row["char"] for row in learned["glyphs"]] != [row["char"] for row in analytical["glyphs"]]:
        raise ValueError("Paired methods must use identical targets in the same order")
    rows = []
    for candidate, baseline in zip(learned["glyphs"], analytical["glyphs"]):
        metric = {"char": candidate["char"], "iou_delta": candidate["iou"] - baseline["iou"],
                  "learned_nonblank": candidate["nonblank"], "analytical_nonblank": baseline["nonblank"]}
        if "ocr" in candidate:
            metric["ocr_exact_delta"] = int(candidate["ocr"]["exact"]) - int(baseline["ocr"]["exact"])
        rows.append(metric)
    result = {"mean_iou_delta": learned["mean_iou"] - analytical["mean_iou"],
              "nonblank_delta": learned["nonblank"] - analytical["nonblank"], "glyphs": rows}
    if "ocr_exact" in learned:
        result["ocr_exact_delta"] = learned["ocr_exact"] - analytical["ocr_exact"]
        result["ocr_exact_accuracy_delta"] = result["ocr_exact_delta"] / learned["count"]
    return result


def evaluate_writer(samples, args, engine, output: Path, ocr, support_count=None,
                    *, fixed_targets=None, analytical=None, split_audit=None):
    train, held_out = writer_split(samples, args.seed, args.holdout_count, fixed_targets, support_count)
    with TTFont(args.reference_font, fontNumber=0) as font:
        source_cmap = font.getBestCmap()
    ref_font = ImageFont.truetype(str(args.reference_font), int(SIZE * 0.8))
    templates = {char: canonical(centered_font_image(ref_font, char))
                 for char in samples.annotations if ord(char) in source_cmap}
    reference = {char: templates[char] for char in held_out if char in templates}
    supported_train = [char for char in train if char in templates]
    train_truth = {char: canonical(as_raster(samples.truth[char])) for char in train}
    # The historical pilot reapplied the same canonicalization to its truth masks.
    truth = {char: canonical(as_raster(samples.truth[char])) for char in held_out}
    fitted = None
    if not getattr(args, "skip_historical_affine", False):
        settings, fit_iou = fit_affine(supported_train, templates, train_truth)
        fitted = {char: transform_reference(mask, *settings) for char, mask in reference.items()}

    train_labels = set(train)
    train_records = [(char, image) for char, image in samples.records if char in train_labels] \
        if args.all_training_occurrences else [(char, samples.annotations[char]) for char in train]
    analytical_run = fit_and_generate(analytical, train_records, held_out) if analytical else None
    geometry_mode = getattr(args, "learned_geometry", "robust")
    geometry = analytical_run[0].geometry if analytical_run and geometry_mode == "calibrated" else None
    deformation_strength = getattr(args, "deformation_strength", None)
    style, generated, timings = fit_and_generate(engine, train_records, held_out, geometry, deformation_strength)

    output.mkdir(parents=True, exist_ok=False)
    if hasattr(style, "save"):
        style.save(output / "style.json")
    if analytical_run:
        analytical_run[0].save(output / "analytical-style.json")
    methods = {
        "truth": truth,
        "reference": reference,
        "personal_style": {char: canonical(image) for char, image in generated.items()},
    }
    if fitted is not None:
        methods["affine"] = fitted
    if analytical_run:
        methods["analytical_style"] = {char: canonical(image) for char, image in analytical_run[1].items()}
    for method, masks in methods.items():
        folder = output / method
        folder.mkdir()
        for char, mask in masks.items():
            Image.fromarray(as_raster(mask)).save(folder / f"U+{ord(char):04X}.png")

    exports = {}
    mixed = {char: as_raster(train_truth[char]) for char in train} | generated
    for filename, labels, rasters in (
        ("unseen.ttf", held_out, generated),
        ("personal-style.ttf", sorted(set(train).union(held_out)), mixed),
    ):
        path = output / filename
        if not any((image < 128).any() for image in rasters.values()):
            exports[filename] = {"requested": len(labels), "mapped": 0, "outlined": 0,
                                 "rendered": 0, "reason": "No exportable glyph ink", "cmap_chars": []}
            continue
        build_ttf_from_images(rasters, path, f"PersonalStyleEval-{path.stem}", "Personal Style Evaluation")
        exports[filename], renders = verify_ttf(path, labels, rasters)
        if filename == "unseen.ttf":
            methods["unseen_ttf"] = renders

    contact_sheet(output / "comparison.png", held_out, methods,
                  ImageFont.truetype(str(args.reference_font), 18))
    metric_rows = {
        name: score_method(held_out, masks, truth, ocr, {
            "truth": {char: as_raster(samples.truth[char]) for char in held_out},
            "personal_style": generated,
            "analytical_style": analytical_run[1] if analytical_run else None,
        }.get(name))
        for name, masks in methods.items()
    }
    results = {
        "writer": samples.writer, "provenance": samples.provenance,
        "seed": args.seed, "train": train, "held_out": held_out, "support_count": len(train),
        "method": engine.mode, "learned_geometry": geometry_mode if analytical_run else None,
        "deformation_strength": deformation_strength,
        "split_audit": split_audit,
        "reference_font": {"name": args.reference_font.name,
                           "sha256": digest(args.reference_font)},
        "shared_checkpoint": {"name": args.shared_checkpoint.name,
                              "sha256": split_audit["checkpoint_sha256"] if split_audit else digest(args.shared_checkpoint)}
        if args.shared_checkpoint else None,
        "missing_reference_chars": sorted(set(samples.annotations).difference(templates)),
        "settings": {"affine": {"width_scale": settings[0], "shear": settings[1], "ink_pixels": settings[2]}
                     if fitted is not None else None,
                     "affine_train_mean_iou": fit_iou if fitted is not None else None,
                     "training_occurrences": len(train_records),
                     **timings},
        "analytical_style_timings": analytical_run[2] if analytical_run else None,
        "metric": "Dark ink IoU, centered aspect-preserving 102px bounding box on a 128px canvas. "
                  "Photo crops use Otsu, generated/reference masks use fixed threshold 128. Missing output scores zero.",
        "ocr": {"engine": "PaddleOCR 2.x recognition-only",
                "profile": "upright isolated glyphs, 80px input width, MKL-DNN"
                if getattr(args, "ocr_upright_single_char", False) else "standard 320px input width",
                "meaning": "First Hanzi matches the original pilot score. Exact uses the whole OCR transcript."}
        if ocr else None,
        "versions": {name: version(name) for name in ("numpy", "Pillow", "fonttools")},
        "methods": metric_rows,
        "learned_vs_analytical": paired_deltas(metric_rows["personal_style"], metric_rows["analytical_style"])
        if analytical_run else None,
        "font_exports": exports,
        "scope": "Report for one held-out writer. Repeated target code points are fully excluded from fitting. "
                 "Check split_audit provenance and writer-level aggregate before claiming generalization.",
    }
    write_json(output / "report.json", results)
    return results


def run(args):
    from core.engines.personal import PersonalStyleEngine

    source_manifests = args.writer_manifest or [PILOT]
    samples = [load_writer(path) for path in source_manifests]
    fixed_targets = read_target_labels(args.held_out_file)
    if args.strict_pretraining_targets and (fixed_targets is None or args.shared_checkpoint is None):
        raise ValueError("Strict target disjointness requires --held-out-file and --shared-checkpoint")
    if args.learned_geometry == "calibrated" and args.shared_checkpoint is None:
        raise ValueError("Calibrated learned geometry requires --shared-checkpoint")
    if args.deformation_strength is not None and (args.shared_checkpoint is None or
                                                  not 0 <= args.deformation_strength <= 1):
        raise ValueError("Deformation strength requires --shared-checkpoint and a value from zero to one")
    tuning = [load_writer(path) for path in (args.tuning_writer_manifest or [])]
    split_audit = audit_checkpoint(args.shared_checkpoint, args.reference_font, samples, tuning,
                                   require_provenance=args.require_checkpoint_provenance,
                                   strict_targets=fixed_targets if args.strict_pretraining_targets else None)
    split_audit["fixed_targets"] = fixed_targets
    split_audit["held_out_file_sha256"] = digest(args.held_out_file) if args.held_out_file else None
    tiers = sorted(set(args.support_count or []))
    if tiers and tiers[0] < 2:
        raise ValueError("Every support tier must have at least two characters")
    for writer in samples:
        writer_split(writer, args.seed, args.holdout_count, fixed_targets, tiers[-1] if tiers else None)
    kwargs = {} if args.max_style_references is None else {"max_style_references": args.max_style_references}
    engine = PersonalStyleEngine(args.reference_font, checkpoint_path=args.shared_checkpoint,
                                 device=args.device, **kwargs)
    analytical = PersonalStyleEngine(args.reference_font) if args.shared_checkpoint else None
    ocr = ResearchOcrCache(OCRService(cpu_threads=args.ocr_cpu_threads,
                                    isolated_glyphs=args.ocr_upright_single_char)) if args.with_ocr else None
    guard = patch(
        "paddleocr.ppocr.utils.network.download_with_progressbar",
        side_effect=RuntimeError("The OCR models must already be present in the local cache"),
    ) if ocr else nullcontext()
    # A distinct output directory prevents a repeated experiment from leaving stale glyphs.
    if args.output.exists():
        raise FileExistsError(f"Use a new output directory: {args.output}")
    aggregate = len(samples) > 1 or bool(tiers) or analytical is not None
    if aggregate:
        args.output.mkdir(parents=True)
    summary = []
    with guard:
        for index, writer in enumerate(samples, start=1):
            output = args.output / f"writer-{index}" if len(samples) > 1 or (analytical and not tiers) else args.output
            for size in tiers or [None]:
                destination = output / f"support-{size}" if size is not None else output
                report = evaluate_writer(writer, args, engine, destination, ocr, size, fixed_targets=fixed_targets,
                                         analytical=analytical, split_audit=split_audit)
                outcome = report["methods"]["personal_style"]
                result = {"writer": writer.writer, "path": str(destination / "report.json"),
                          "method": report["method"], "support_count": report["support_count"],
                          "held_out": {key: value for key, value in outcome.items() if key != "glyphs"}}
                if analytical:
                    result["analytical"] = {key: value for key, value in report["methods"]["analytical_style"].items()
                                            if key != "glyphs"}
                    result["deltas"] = {key: value for key, value in report["learned_vs_analytical"].items()
                                        if key != "glyphs"}
                summary.append(result)
                print(json.dumps(result, ensure_ascii=False), flush=True)
    if aggregate:
        write_json(args.output / "summary.json", summary)
        if analytical:
            write_json(args.output / "paired-summary.json", {
                "split_audit": split_audit,
                "aggregation": "Arithmetic mean of per-writer paired deltas, by support count. Missing glyphs remain in denominators. "
                               "Descriptive 95% percentile intervals resample writers, not glyphs.",
                "support_tiers": summarize_paired(summary, args.seed),
            })


def summarize_paired(summary, seed):
    results = []
    rng = np.random.default_rng(seed)
    for tier in sorted({item["support_count"] for item in summary}):
        writers = [item for item in summary if item["support_count"] == tier]
        keys = writers[0]["deltas"].keys()
        size = len(writers)
        columns = np.asarray([[item["deltas"][key] for key in keys] for item in writers])
        means = columns.mean(axis=0)
        intervals = None
        if size > 1:
            indices = rng.integers(0, size, size=(2000, size))
            bounds = np.percentile(columns[indices].mean(axis=1), [2.5, 97.5], axis=0)
            intervals = {key: bounds[:, i].tolist() for i, key in enumerate(keys)}
        results.append({"support_count": tier, "writer_count": size,
                        "writer_macro_deltas": dict(zip(keys, means.tolist())),
                        "writer_bootstrap_95_intervals": intervals})
    return results


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--writer-manifest", action="append", type=Path, help="Repeat once per evaluated writer")
    parser.add_argument("--tuning-writer-manifest", action="append", type=Path,
                        help="Audit these writers as a separate development cohort; do not score them")
    parser.add_argument("--reference-font", type=Path, default=DEFAULT_REFERENCE)
    parser.add_argument("--shared-checkpoint", type=Path, help="Optional, trained independently of evaluated writers")
    parser.add_argument("--require-checkpoint-provenance", action="store_true",
                        help="Reject weights without a verified split sidecar")
    parser.add_argument("--strict-pretraining-targets", action="store_true",
                        help="Require that fixed target labels were also excluded from shared training")
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--learned-geometry", choices=("robust", "calibrated"), default="robust",
                        help="Use the geometry procedure from shared training or match the analytical baseline")
    parser.add_argument("--deformation-strength", type=float, help="Scale the learned deformation from 0 to 1")
    parser.add_argument("--max-style-references", type=int,
                        help="Maximum number of support characters stored in the V3 spatial profile")
    parser.add_argument("--with-ocr", action="store_true", help="Evaluate with the locally cached PaddleOCR")
    parser.add_argument("--ocr-cpu-threads", type=int, default=2)
    parser.add_argument("--ocr-upright-single-char", action="store_true",
                        help="Use the Paddle recognition model at 80px width with angle classification disabled")
    parser.add_argument("--skip-historical-affine", action="store_true",
                        help="Compare to the current analytical method without fitting the older affine model")
    parser.add_argument("--all-training-occurrences", action="store_true",
                        help="Fit using every training-label crop. Default uses one crop per label.")
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--holdout-count", type=int, default=16)
    parser.add_argument("--held-out-file", type=Path,
                        help="Use the same exact target Hanzi for every writer (text or JSON held_out_chars array)")
    parser.add_argument("--support-count", action="append", type=int,
                        help="Repeat for a nested support curve using the same held-out characters")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="A new output directory")
    return parser.parse_args()


if __name__ == "__main__":
    run(parse_args())
