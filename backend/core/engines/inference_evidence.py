"""Reproducible sample provenance and writer-held-out profile diagnostics."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from hashlib import sha256
import random

import numpy as np

from .personal_raster import handwriting_mask

_INITIAL_TRIAL_POINT = 64
_MINIMUM_HOLDOUT_SUPPORT = 5


def fingerprint_samples(samples: Iterable[tuple[str, np.ndarray]]) -> str:
    """Fingerprint the exact annotated rasters used to fit a profile."""
    rows = []
    for char, image in samples:
        array = np.asarray(image)
        digest = sha256()
        digest.update(char.encode("utf-8"))
        digest.update(array.dtype.str.encode("ascii"))
        digest.update(repr(array.shape).encode("ascii"))
        digest.update(np.ascontiguousarray(array).tobytes())
        rows.append((char, digest.digest()))
    root = sha256(b"fontgen.personal-samples.v1\0")
    for char, digest in sorted(rows):
        root.update(char.encode("utf-8"))
        root.update(b"\0")
        root.update(digest)
    return root.hexdigest()


def assess_personal_style(engine, samples: Mapping[str, np.ndarray] | Iterable[tuple[str, np.ndarray]]) -> dict:
    """Estimate held-out glyph shape agreement without claiming writer-style fidelity."""
    supplied = samples.items() if isinstance(samples, Mapping) else samples
    usable = []
    grouped = {}
    for char, image in supplied:
        if not engine.supports(char):
            continue
        try:
            mask = handwriting_mask(image)
        except ValueError:
            continue
        usable.append((char, image))
        grouped.setdefault(char, mask)
    labels = sorted(grouped)
    result = {
        "assessment_status": "insufficient_data",
        "metric": "writer_held_out_shape_iou",
        "shape_iou_mean": None,
        "shape_iou_ci95": None,
        "style_fidelity_score": None,
        "style_fidelity_status": "not_calibrated",
        "evidence_characters": len(labels),
        "support_characters": 0,
        "holdout_characters": 0,
        "initial_trial_point": _INITIAL_TRIAL_POINT,
        "trial_point_status": ("below" if len(labels) < _INITIAL_TRIAL_POINT else "at_or_above"),
        "model_weight_adaptation": "not_performed",
    }
    if len(labels) < _MINIMUM_HOLDOUT_SUPPORT:
        result["note"] = "需要至少 5 个可用不同字才能进行留出诊断；64 字仅是首轮试验点。"
        return result

    holdout_count = max(1, min(round(len(labels) * .2), len(labels) - 2))
    held_out = sorted(random.Random(2026).sample(labels, holdout_count))
    held_set = set(held_out)
    support = [(char, image) for char, image in usable if char not in held_set]
    profile = engine.fit_style(support)
    predictions = {item.char: item.glyph for item in engine.infer(profile, held_out)}
    scores = []
    for char in held_out:
        glyph = predictions.get(char)
        if glyph is None:
            scores.append(0.0)
            continue
        expected = grouped[char] != 0
        actual = np.asarray(glyph.image) < 128
        intersection = np.count_nonzero(expected & actual)
        union = np.count_nonzero(expected | actual)
        scores.append(float(intersection / union) if union else 0.0)

    values = np.asarray(scores, dtype=np.float64)
    rng = np.random.default_rng(2026)
    bootstraps = np.mean(rng.choice(values, size=(2000, len(values)), replace=True), axis=1)
    low, high = np.percentile(bootstraps, (2.5, 97.5))
    result.update(
        assessment_status="estimated",
        shape_iou_mean=float(values.mean()),
        shape_iou_ci95=[float(low), float(high)],
        support_characters=len(labels) - len(held_out),
        holdout_characters=len(held_out),
        note=("该分数只表示未见目标字的栅格形状重合度，不等于经盲评校准的个人风格还原分。"
              "需在按书写者隔离的多书写者测试集上校准后，才能设定样本充分阈值。"),
    )
    return result


def validate_assessment(assessment: Mapping[str, object]) -> None:
    if assessment.get("assessment_status") not in {"insufficient_data", "estimated"}:
        raise ValueError("Invalid personal quality assessment status")
    for key in ("evidence_characters", "support_characters", "holdout_characters"):
        value = assessment.get(key)
        if type(value) is not int or value < 0:
            raise ValueError("Invalid personal quality assessment counts")
    score = assessment.get("shape_iou_mean")
    if score is not None and (type(score) not in (int, float) or not 0 <= score <= 1):
        raise ValueError("Invalid held-out shape IoU")
    interval = assessment.get("shape_iou_ci95")
    if interval is not None and (
        not isinstance(interval, (list, tuple)) or len(interval) != 2
        or any(type(value) not in (int, float) or not 0 <= value <= 1 for value in interval)
        or interval[0] > interval[1]
    ):
        raise ValueError("Invalid held-out shape IoU interval")
    if assessment.get("style_fidelity_status") != "not_calibrated" or assessment.get("style_fidelity_score") is not None:
        raise ValueError("Uncalibrated writer-style scores must remain unset")
    if score is None and assessment.get("assessment_status") == "estimated":
        raise ValueError("An estimated assessment requires a held-out score")
