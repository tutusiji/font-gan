"""Configure the personal inference kernel and describe exported glyph provenance."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
import json
import math
import os
from pathlib import Path

from .data.component_dictionary import load_optional_component_dictionary
from .engines.inference import InferenceEngine
from .engines.personal import PersonalStyleEngine
from .engines.personal_components import ComponentBox
from .engines.personal_inference import PersonalInferenceEngine


@dataclass(frozen=True)
class PersonalInferenceConfig:
    reference_font: Path
    shared_checkpoint: Path | None = None
    device: str = "cpu"
    dictionary_path: Path | None = None
    component_strength: float = 0.0
    deformation_strength: float = 1.0
    max_style_references: int = 32
    geometry_mode: str | None = None

    def __post_init__(self):
        if not math.isfinite(self.component_strength) or not 0 <= self.component_strength <= 1:
            raise ValueError("component_strength must be between zero and one")
        if not math.isfinite(self.deformation_strength) or not 0 <= self.deformation_strength <= 1:
            raise ValueError("deformation_strength must be between zero and one")
        if type(self.max_style_references) is not int or not 1 <= self.max_style_references <= 128:
            raise ValueError("max_style_references must be between 1 and 128")
        if self.geometry_mode not in (None, "robust", "calibrated"):
            raise ValueError("geometry_mode must be robust or calibrated")

    @classmethod
    def from_environment(cls, *, reference_font: str | Path | None = None,
                         environ: Mapping[str, str] | None = None):
        environment = os.environ if environ is None else environ
        reference = reference_font or environment.get("FONTGEN_REFERENCE_FONT")
        if not reference:
            raise ValueError("未找到中文参考字体，请设置 FONTGEN_REFERENCE_FONT")
        checkpoint = environment.get("FONTGEN_SHARED_CHECKPOINT") or None
        dictionary = environment.get("FONTGEN_COMPONENT_DICTIONARY") or None
        return cls(
            reference_font=Path(reference),
            shared_checkpoint=Path(checkpoint) if checkpoint else None,
            device=environment.get("FONTGEN_MODEL_DEVICE", "cpu"),
            dictionary_path=Path(dictionary) if dictionary else None,
            component_strength=float(environment.get("FONTGEN_COMPONENT_STRENGTH", "0")),
            deformation_strength=float(environment.get("FONTGEN_DEFORMATION_STRENGTH", "1")),
            max_style_references=int(environment.get("FONTGEN_MAX_STYLE_REFERENCES", "32")),
            geometry_mode=environment.get("FONTGEN_GEOMETRY_MODE") or None,
        )

    def with_overrides(self, **values):
        return replace(self, **{key: value for key, value in values.items() if value is not None})

    def manifest(self) -> dict:
        return {
            "reference_font": str(self.reference_font),
            "shared_checkpoint": str(self.shared_checkpoint) if self.shared_checkpoint else None,
            "device": self.device,
            "dictionary_path": str(self.dictionary_path) if self.dictionary_path else None,
            "component_strength": self.component_strength,
            "deformation_strength": self.deformation_strength,
            "max_style_references": self.max_style_references,
            "geometry_mode": self.geometry_mode,
        }

    @property
    def fingerprint(self) -> str:
        settings = {key: value for key, value in self.manifest().items()
                    if key in {"component_strength", "deformation_strength", "max_style_references", "geometry_mode"}}
        payload = json.dumps(settings, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return sha256(payload.encode("utf-8")).hexdigest()


def create_inference_engine(
    reference_font: str | Path | None = None,
    *,
    config: PersonalInferenceConfig | None = None,
    shared_checkpoint: str | Path | None = None,
    device: str = "cpu",
    dictionary_path: str | Path | None = None,
    component_strength: float = 0.0,
    deformation_strength: float = 1.0,
    max_style_references: int = 32,
    geometry_mode: str | None = None,
) -> InferenceEngine:
    if config is None:
        if reference_font is None:
            raise ValueError("reference_font is required")
        config = PersonalInferenceConfig(
            reference_font=Path(reference_font),
            shared_checkpoint=Path(shared_checkpoint) if shared_checkpoint else None,
            device=device,
            dictionary_path=Path(dictionary_path) if dictionary_path else None,
            component_strength=component_strength,
            deformation_strength=deformation_strength,
            max_style_references=max_style_references,
            geometry_mode=geometry_mode,
        )
    dictionary = load_optional_component_dictionary(config.dictionary_path)
    if config.component_strength > 0 and dictionary is None:
        raise ValueError("启用偏旁推理需要可读取的本地偏旁字典")
    layouts = None
    if dictionary is not None:
        layouts = {
            char: tuple(ComponentBox(item.char, item.role, item.bounds) for item in components)
            for char, components in dictionary.labels.items() if components
        }
    base = PersonalStyleEngine(
        config.reference_font, config.shared_checkpoint, config.device,
        max_style_references=config.max_style_references,
    )
    return PersonalInferenceEngine(
        base, component_layouts=layouts,
        component_metadata_fingerprint=dictionary.sha256 if dictionary is not None else None,
        boxes_relative_to_ink=True, component_strength=config.component_strength,
        deformation_strength=config.deformation_strength, geometry_mode=config.geometry_mode,
        config_fingerprint=config.fingerprint,
    )


def assess_profile_quality(engine, profile, samples):
    """Attach a target-held-out shape diagnostic; this is not a writer-fidelity score."""
    from .engines.inference_evidence import assess_personal_style

    return replace(profile, quality_assessment=assess_personal_style(engine, samples))


def report_glyph(char: str, original: bool, included: bool, result=None) -> dict:
    if not included:
        source, status = "missing", "missing"
    elif original:
        source, status = "original", "exported"
    else:
        source, status = "inferred", "needs_review"
    inference = asdict(result.provenance) if result is not None else None
    if inference is not None and result.glyph is not None and not included:
        inference.update(method=None, fallback="unexportable_outline")
    return {"char": char, "source": source, "status": status, "included": included,
            "inference": inference}


def inference_method_counts(glyphs: Iterable[dict]) -> dict[str, int]:
    """Count exported supplement glyphs, including after review filtering."""
    totals = dict.fromkeys(("analytical", "learned", "component"), 0)
    for glyph in glyphs:
        if glyph["included"] and glyph.get("inference"):
            method = glyph["inference"]["method"]
            if method in totals:
                totals[method] += 1
    return totals


def summarize_inference(engine, profile, targets, glyphs, *, suggestion_candidates=()) -> dict:
    suggestions = []
    if suggestion_candidates and profile.component_strength > 0:
        missing = {key for items in engine.missing_components(profile, targets).values() for key in items}
        for char in engine.suggest_samples(profile, targets, suggestion_candidates):
            roles = [dict(component=component, role=role)
                     for component, role in sorted(missing.intersection(engine.component_keys(char, profile)))]
            suggestions.append(dict(char=char, components=roles))
    assessment = profile.quality_assessment or {
        "assessment_status": "not_assessed",
        "metric": "writer_held_out_shape_iou",
        "shape_iou_mean": None,
        "shape_iou_ci95": None,
        "style_fidelity_score": None,
        "style_fidelity_status": "not_calibrated",
        "evidence_characters": profile.unique_characters,
        "support_characters": 0,
        "holdout_characters": 0,
        "initial_trial_point": 64,
        "trial_point_status": "below" if profile.unique_characters < 64 else "at_or_above",
        "model_weight_adaptation": "not_performed",
    }
    return {
        "profile_version": profile.profile_version,
        "model_manifest": {
            "format": "fontgen.personal-inference",
            "base_mode": engine.base_mode,
            "reference_font_sha256": profile.reference_fingerprint,
            "shared_checkpoint_sha256": profile.checkpoint_fingerprint,
            "component_dictionary_sha256": profile.component_metadata_fingerprint,
            "sample_sha256": profile.sample_fingerprint,
            "config_sha256": profile.config_fingerprint,
            "sample_count": profile.sample_count,
            "unique_samples": profile.unique_characters,
            "maximum_style_references": getattr(engine.base_engine, "max_style_references", None),
        },
        "quality_assessment": dict(assessment),
        "compensation": {
            "strategy": "reference_conditioned_shared_prior",
            "below_initial_trial_point": profile.unique_characters < 64,
            "low_sample_count_uses_prior": True,
            "note": "低样本使用共享先验与可用部件证据补偿；64 字仅为试验点，不是已验证的质量门槛。",
        },
        "component_enabled": profile.component_enabled,
        "component_dictionary_sha256": profile.component_metadata_fingerprint,
        "geometry_mode": profile.geometry_mode,
        "deformation_strength": profile.deformation_strength,
        "component_strength": profile.component_strength,
        "methods": inference_method_counts(glyphs),
        "sample_suggestions": suggestions,
    }
