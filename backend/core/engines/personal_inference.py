"""Reusable personal style profiles and deterministic glyph inference provenance."""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence, Set
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType
from typing import Callable, Literal

import numpy as np

from .base import GeneratedGlyph
from .inference import Fallback, GeometryMode, GlyphInference, GlyphProvenance, InferenceMethod, MatchedComponent
from .inference_evidence import fingerprint_samples
from .personal import PersonalStyle, PersonalStyleEngine
from .personal_components import ComponentAdjustment, ComponentBox, ComponentKey, ComponentStyle, ComponentStyleEngine
from .personal_raster import StyleGeometry, calibrate_geometry, estimate_geometry, handwriting_mask

_FORMAT = "fontgen.personal-inference"
_PROFILE_VERSION = 1
_LAYOUT_VERSION = 1
_INFERENCE_BATCH = 16
_NEUTRAL_GEOMETRY = StyleGeometry(1, 0, 0)
GeometryMode = Literal["robust", "calibrated"]
Fallback = Literal["none", "partial_reference", "no_reference", "shape_guard", "no_effect",
                   "unsupported_template", "empty_candidate", "unexportable_outline"]


@dataclass(frozen=True)
class PersonalInferenceProfile:
    """Persist fitted personal style and the effective inference configuration."""

    base_style: PersonalStyle
    style_mode: InferenceMethod
    geometry_mode: GeometryMode
    deformation_strength: float
    component_strength: float
    component_metadata_fingerprint: str | None
    component_layout_fingerprint: str | None
    reference_characters: tuple[str, ...]
    components: Mapping[ComponentKey, ComponentAdjustment]
    profile_version: int = _PROFILE_VERSION
    sample_fingerprint: str | None = None
    config_fingerprint: str | None = None
    quality_assessment: Mapping[str, object] | None = None

    def __post_init__(self):
        object.__setattr__(self, "components", MappingProxyType(dict(self.components)))
        if self.quality_assessment is not None:
            object.__setattr__(self, "quality_assessment", MappingProxyType(dict(self.quality_assessment)))

    @property
    def mode(self) -> InferenceMethod:
        return self.style_mode

    @property
    def component_enabled(self) -> bool:
        return self.component_strength > 0

    @property
    def sample_count(self) -> int:
        return self.base_style.sample_count

    @property
    def unique_characters(self) -> int:
        return self.base_style.unique_characters

    @property
    def reference_fingerprint(self) -> str:
        return self.base_style.reference_fingerprint

    @property
    def checkpoint_fingerprint(self) -> str | None:
        return self.base_style.checkpoint_fingerprint

    def save(self, path: str | Path) -> None:
        payload = {
            "format": _FORMAT,
            "version": self.profile_version,
            "style_mode": self.style_mode,
            "geometry_mode": self.geometry_mode,
            "deformation_strength": self.deformation_strength,
            "component_strength": self.component_strength,
            "component_metadata_fingerprint": self.component_metadata_fingerprint,
            "component_layout_fingerprint": self.component_layout_fingerprint,
            "reference_characters": self.reference_characters,
            "base_style": asdict(self.base_style),
            "sample_fingerprint": self.sample_fingerprint,
            "config_fingerprint": self.config_fingerprint,
            "quality_assessment": dict(self.quality_assessment) if self.quality_assessment is not None else None,
            "components": [
                {"component": component, "role": role, **asdict(adjustment)}
                for (component, role), adjustment in sorted(self.components.items())
            ],
        }
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        encoded = json.dumps(payload, ensure_ascii=True, allow_nan=False, indent=2) + "\n"
        with TemporaryDirectory(prefix=".personal-style-", dir=destination.parent) as directory:
            temporary = Path(directory) / "profile.json"
            temporary.write_text(encoded, encoding="utf-8")
            temporary.replace(destination)


class PersonalInferenceEngine:
    """Use the configured base engine and optionally apply component transfers."""

    def __init__(
        self,
        base_engine: PersonalStyleEngine,
        *,
        component_layouts: Mapping[str, Sequence[ComponentBox]] | None = None,
        component_metadata_fingerprint: str | None = None,
        boxes_relative_to_ink: bool = False,
        deformation_strength: float = 1.0,
        component_strength: float = 0.0,
        geometry_mode: GeometryMode | None = None,
        config_fingerprint: str | None = None,
    ):
        self.base_engine = base_engine
        self.config_fingerprint = config_fingerprint
        self.deformation_strength = _strength(deformation_strength, "deformation_strength")
        requested = _strength(component_strength, "component_strength")
        self.component_engine: ComponentStyleEngine | None = None
        self.component_metadata_fingerprint = None
        self.component_layout_fingerprint = None
        self._component_keys: frozenset[ComponentKey] = frozenset()
        if requested and component_layouts is not None:
            if not isinstance(component_metadata_fingerprint, str) or not re.fullmatch(
                r"[0-9a-fA-F]{64}", component_metadata_fingerprint,
            ):
                raise ValueError("Enabled component metadata requires the dictionary SHA-256")
            layouts = {
                char: tuple(sorted(boxes, key=lambda box: (box.component, box.role, box.bounds)))
                for char, boxes in sorted(component_layouts.items()) if boxes
            }
            self.component_metadata_fingerprint = component_metadata_fingerprint.lower()
            self.component_layout_fingerprint = _layout_fingerprint(layouts, boxes_relative_to_ink)
            self._component_keys = frozenset(box.key for boxes in layouts.values() for box in boxes)
            self.component_engine = ComponentStyleEngine(
                base_engine, layouts, boxes_relative_to_ink=boxes_relative_to_ink,
            )
        self.component_strength = requested if self.component_engine else 0.0
        if geometry_mode not in (None, "robust", "calibrated"):
            raise ValueError("geometry_mode must be robust or calibrated")
        self._base_geometry_mode = "robust" if base_engine.mode == "learned" else "calibrated"
        self.geometry_mode = geometry_mode or ("calibrated" if self.component_enabled else self._base_geometry_mode)

    @property
    def base_mode(self) -> InferenceMethod:
        return "learned" if self.deformation_strength and self.base_engine.mode == "learned" else "analytical"

    @property
    def mode(self) -> InferenceMethod:
        return "component" if self.component_engine is not None else self.base_mode

    @property
    def style_mode(self) -> InferenceMethod:
        return self.mode

    @property
    def component_enabled(self) -> bool:
        return self.component_engine is not None

    def supports(self, char: str) -> bool:
        return self.base_engine.supports(char)

    def fit_style(
        self, handwriting_images: Mapping[str, np.ndarray] | Iterable[tuple[str, np.ndarray]],
    ) -> PersonalInferenceProfile:
        supplied = handwriting_images.items() if isinstance(handwriting_images, Mapping) else handwriting_images
        samples = list(supplied)
        sample_fingerprint = fingerprint_samples(samples)
        base = self.base_engine.fit_style(samples)
        references = {char for char, _ in samples if self.supports(char)}
        if len(references) != base.unique_characters or self.geometry_mode != self._base_geometry_mode:
            paired = defaultdict(list)
            for char, image in samples:
                if char not in references:
                    continue
                try:
                    pair = self.base_engine.reference.raster(char), handwriting_mask(image)
                except ValueError:
                    continue
                paired[char].append(pair)
            references = paired.keys()
            if self.geometry_mode != self._base_geometry_mode:
                geometry = (calibrate_geometry(paired) if self.geometry_mode == "calibrated"
                            else estimate_geometry([pairs[0] for pairs in paired.values()]))
                base = replace(base, geometry=geometry)
        components = self.component_engine.fit_style(samples, base_style=base).components if self.component_engine else {}
        return self._create_profile(
            base, tuple(sorted(references)), components, sample_fingerprint=sample_fingerprint,
        )

    def _create_profile(self, base, references=(), components=None, *, sample_fingerprint=None,
                        quality_assessment=None):
        return PersonalInferenceProfile(
            base_style=base, style_mode=self.mode, geometry_mode=self.geometry_mode,
            deformation_strength=self.deformation_strength,
            component_strength=self.component_strength,
            component_metadata_fingerprint=self.component_metadata_fingerprint,
            component_layout_fingerprint=self.component_layout_fingerprint,
            reference_characters=references, components=components or {},
            sample_fingerprint=sample_fingerprint, config_fingerprint=self.config_fingerprint,
            quality_assessment=quality_assessment,
        )

    def load_style(self, path: str | Path) -> PersonalInferenceProfile:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("Invalid personal inference profile")
        if "format" not in payload:
            if self.component_enabled or self.geometry_mode != self._base_geometry_mode:
                raise ValueError("Rebuild the legacy style profile for the current inference configuration")
            return self._create_profile(self.base_engine.load_style(path))
        if payload["format"] != _FORMAT or type(payload.get("version")) is not int or payload["version"] != _PROFILE_VERSION:
            raise ValueError("Unsupported personal inference profile format or version")
        try:
            base = _read_base_style(payload["base_style"])
            profiles = _read_components(payload["components"])
            profile = PersonalInferenceProfile(
                base_style=base, style_mode=payload["style_mode"], geometry_mode=payload["geometry_mode"],
                deformation_strength=payload["deformation_strength"], component_strength=payload["component_strength"],
                component_metadata_fingerprint=payload["component_metadata_fingerprint"],
                component_layout_fingerprint=payload["component_layout_fingerprint"],
                reference_characters=tuple(payload["reference_characters"]), components=profiles,
                profile_version=payload["version"],
                sample_fingerprint=payload.get("sample_fingerprint"),
                config_fingerprint=payload.get("config_fingerprint"),
                quality_assessment=payload.get("quality_assessment"),
            )
            self._validate_profile(profile)
        except (TypeError, KeyError, AttributeError, OverflowError) as error:
            raise ValueError("Invalid personal inference profile") from error
        return profile

    def _validate_profile(self, profile: PersonalInferenceProfile) -> None:
        if (profile.profile_version != _PROFILE_VERSION or profile.style_mode != self.mode
                or profile.geometry_mode != self.geometry_mode
                or _strength(profile.deformation_strength, "deformation_strength") != self.deformation_strength
                or _strength(profile.component_strength, "component_strength") != self.component_strength
                or profile.component_metadata_fingerprint != self.component_metadata_fingerprint
                or profile.component_layout_fingerprint != self.component_layout_fingerprint
                or (profile.config_fingerprint is not None
                    and profile.config_fingerprint != self.config_fingerprint)):
            raise ValueError("Personal inference configuration changed. Rebuild the personal style profile.")
        self.base_engine._validate_style(profile.base_style)
        for digest in (profile.sample_fingerprint, profile.config_fingerprint):
            if digest is not None and (not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
                raise ValueError("Invalid personal model fingerprint")
        if profile.quality_assessment is not None:
            from .inference_evidence import validate_assessment
            validate_assessment(profile.quality_assessment)
        references = profile.reference_characters
        if (any(not isinstance(char, str) or not self.supports(char) for char in references)
                or len(references) != len(set(references))
                or references and len(references) != profile.unique_characters):
            raise ValueError("Invalid personal inference reference characters")
        if not profile.components.keys() <= self._component_keys:
            raise ValueError("Personal inference profile contains unknown component keys")
        known = set(references)
        for adjustment in profile.components.values():
            if (type(adjustment.evidence) is not int or not 0 < adjustment.evidence <= profile.unique_characters
                    or not 0 < adjustment.weight <= 1
                    or not all(abs(delta) <= .2 for delta in (adjustment.dx, adjustment.dy))
                    or not all(abs(delta) <= .22 for delta in (adjustment.stretch_x, adjustment.stretch_y))):
                raise ValueError("Personal inference profile contains invalid component adjustments")
            source = adjustment.reference_chars
            if source and (
                any(not isinstance(char, str) or char not in known for char in source)
                or len(set(source)) != len(source) or len(source) != adjustment.evidence
            ):
                raise ValueError("Personal inference profile contains invalid component reference characters")

    def infer(
        self,
        profile: PersonalInferenceProfile,
        target_chars: Iterable[str],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> list[GlyphInference]:
        """Return a result for every distinct requested glyph, including omissions."""
        self._validate_profile(profile)
        targets = list(dict.fromkeys(target_chars))
        results = []
        component_style = ComponentStyle(profile.base_style, profile.components) if self.component_engine else None
        for start in range(0, len(targets), _INFERENCE_BATCH):
            chunk = targets[start:start + _INFERENCE_BATCH]
            if self.component_engine is not None:
                glyphs, report = self.component_engine.generate_with_report(
                    component_style, chunk, deformation_strength=self.deformation_strength,
                    component_strength=self.component_strength,
                )
            else:
                glyphs = self.base_engine.generate_batch(profile.base_style, chunk,
                                                         deformation_strength=self.deformation_strength)
                report = {}
            by_char = {glyph.char: glyph for glyph in glyphs}
            for char in chunk:
                glyph = by_char.get(char)
                if glyph is None:
                    fallback = "empty_candidate" if self.supports(char) else "unsupported_template"
                    provenance = GlyphProvenance(None, fallback, evidence_status="unavailable")
                elif char in report:
                    provenance = self._component_provenance(profile, char, report[char])
                else:
                    provenance = GlyphProvenance(self.base_mode, "none", evidence_status="prior_compensation")
                results.append(GlyphInference(char, glyph, provenance))
            if progress_callback:
                progress_callback(start + len(chunk), len(targets))
        return results

    def _component_provenance(self, profile, char, report):
        keys = self.component_keys(char, profile)
        matches = tuple(
            MatchedComponent(*key, profile.components[key].evidence, profile.components[key].reference_chars)
            for key in keys if key in profile.components
        )
        status = report["component_status"]
        method = "component" if status == "applied" else self.base_mode
        fallback = status
        if status == "applied":
            fallback = "partial_reference" if report["matched_components"] < report["eligible_components"] else "none"
        return GlyphProvenance(
            method, fallback, matches, report["layout_components"],
            report["eligible_components"], report["applied_components"],
            "local_reference" if report["applied_components"] else "prior_compensation",
        )

    def generate_batch(
        self,
        profile: PersonalInferenceProfile,
        target_chars: Iterable[str],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> list[GeneratedGlyph]:
        return [item.glyph for item in self.infer(profile, target_chars, progress_callback) if item.glyph is not None]

    def component_keys(self, char: str, profile: PersonalInferenceProfile | None = None) -> tuple[ComponentKey, ...]:
        if self.component_engine is None:
            return ()
        geometry = profile.base_style.geometry if profile else _NEUTRAL_GEOMETRY
        return self.component_engine.component_keys(char, geometry)

    def missing_components(
        self, profile: PersonalInferenceProfile, targets: Iterable[str],
    ) -> dict[str, tuple[ComponentKey, ...]]:
        self._validate_profile(profile)
        return {
            char: missing for char in dict.fromkeys(targets)
            if (missing := tuple(key for key in self.component_keys(char, profile) if key not in profile.components))
        }

    def suggest_samples(
        self,
        profile: PersonalInferenceProfile,
        targets: Iterable[str],
        candidates: Iterable[str],
        *,
        max_samples: int = 8,
    ) -> list[str]:
        if type(max_samples) is not int or max_samples < 0:
            raise ValueError("max_samples must be a nonnegative integer")
        needed = Counter(key for keys in self.missing_components(profile, targets).values() for key in keys)
        suggestions = []
        if not needed or max_samples == 0:
            return suggestions
        ordered = sorted(candidates) if isinstance(candidates, Set) else dict.fromkeys(candidates)
        known = set(profile.reference_characters)
        available = {
            char: set(self.component_keys(char, profile)) & needed.keys()
            for char in ordered if char not in known
        }
        while needed and available and len(suggestions) < max_samples:
            char = max(available, key=lambda candidate: sum(needed[key] for key in available[candidate]))
            score = sum(needed[key] for key in available[char])
            if not score:
                break
            suggestions.append(char)
            for key in available.pop(char):
                needed.pop(key, None)
        return suggestions


def _read_base_style(payload):
    fields = dict(payload)
    geometry = StyleGeometry(**fields.pop("geometry"))
    embedding = tuple(fields.pop("embedding"))
    memory = tuple(tuple(row) for row in fields.pop("memory", ()))
    return PersonalStyle(**fields, geometry=geometry, embedding=embedding, memory=memory)


def _read_components(rows) -> dict[ComponentKey, ComponentAdjustment]:
    if not isinstance(rows, list):
        raise ValueError("Invalid component adjustments")
    profiles = {}
    for row in rows:
        fields = dict(row)
        key = fields.pop("component"), fields.pop("role")
        if any(not isinstance(part, str) or not part for part in key) or key in profiles:
            raise ValueError("Invalid or duplicate component profile key")
        references = fields.pop("reference_chars", [])
        if not isinstance(references, list):
            raise ValueError("Invalid component reference characters")
        profiles[key] = ComponentAdjustment(**fields, reference_chars=tuple(references))
    return profiles


def _strength(value: float, name: str) -> float:
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not 0 <= value <= 1):
        raise ValueError(f"{name} must be between zero and one")
    return float(value)


def _layout_fingerprint(layouts, relative_to_ink):
    layout = {
        "version": _LAYOUT_VERSION,
        "boxes_relative_to_ink": relative_to_ink,
        "characters": {char: [(box.component, box.role, box.bounds) for box in boxes] for char, boxes in layouts.items()},
    }
    data = json.dumps(layout, ensure_ascii=True, allow_nan=False, separators=(",", ":"), sort_keys=True)
    return sha256(data.encode("utf-8")).hexdigest()
