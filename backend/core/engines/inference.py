"""Shared contract for reusable, profile-based glyph inference engines."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal, Protocol, TypeVar, runtime_checkable

import numpy as np

from .base import GeneratedGlyph

InferenceMethod = Literal["analytical", "learned", "component"]
GeometryMode = Literal["robust", "calibrated"]
Fallback = Literal["none", "partial_reference", "no_reference", "shape_guard", "no_effect",
                   "unsupported_template", "empty_candidate", "unexportable_outline"]


@dataclass(frozen=True)
class MatchedComponent:
    component: str
    role: str
    evidence: int
    reference_chars: tuple[str, ...] = ()


@dataclass(frozen=True)
class GlyphProvenance:
    """Describe the raster producer and local evidence, without a guessed style score."""

    method: InferenceMethod | None
    fallback: Fallback
    matched_components: tuple[MatchedComponent, ...] = ()
    layout_components: int = 0
    eligible_components: int = 0
    applied_components: int = 0
    evidence_status: Literal["unverified", "local_reference", "prior_compensation", "unavailable"] = "unverified"


@dataclass(frozen=True)
class GlyphInference:
    char: str
    glyph: GeneratedGlyph | None
    provenance: GlyphProvenance


@runtime_checkable
class InferenceProfile(Protocol):
    """A fitted inference profile that can be persisted and reused."""

    def save(self, path: str | Path) -> None: ...


ProfileT = TypeVar("ProfileT", bound=InferenceProfile)


@runtime_checkable
class InferenceEngine(Protocol[ProfileT]):
    """A backend returns one result per distinct target, including failures."""

    @property
    def base_mode(self) -> str: ...

    def supports(self, char: str) -> bool: ...

    def fit_style(
        self, handwriting_images: Mapping[str, np.ndarray] | Iterable[tuple[str, np.ndarray]],
    ) -> ProfileT: ...

    def load_style(self, path: str | Path) -> ProfileT: ...

    def infer(
        self, profile: ProfileT, target_chars: Iterable[str],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> list[GlyphInference]: ...
