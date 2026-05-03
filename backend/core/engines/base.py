"""
Abstract base class for font generation engines.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np


@dataclass
class GenerationParams:
    """Parameters for font generation."""
    stroke_width: float = 1.0  # Stroke width multiplier
    slant: float = 0.0  # Character slant angle in degrees
    smoothing: float = 0.5  # Edge smoothing (0-1)
    batch_size: int = 32


@dataclass
class GeneratedGlyph:
    """A generated character glyph."""
    char: str
    unicode_code: int
    image: np.ndarray  # Generated image (grayscale, target_size x target_size)


class BaseFontEngine(ABC):
    """Abstract base class for font generation engines."""

    def __init__(self, device: str = "cuda"):
        self.device = device
        self._loaded = False

    @property
    @abstractmethod
    def name(self) -> str:
        """Engine name (e.g., 'hanzigen', 'fontdiffuser')."""
        ...

    @property
    @abstractmethod
    def description(self) -> str:
        """Human-readable description."""
        ...

    @abstractmethod
    def load_model(self) -> None:
        """Load model weights. Call once before generation."""
        ...

    @abstractmethod
    def extract_style(
        self, reference_images: dict[str, np.ndarray]
    ) -> object:
        """
        Extract style features from reference character images.

        Args:
            reference_images: dict mapping character -> grayscale image (96x96)

        Returns:
            Style embedding/feature object (engine-specific)
        """
        ...

    @abstractmethod
    def generate_batch(
        self,
        style: object,
        target_chars: list[str],
        params: GenerationParams | None = None,
        progress_callback: Callable | None = None,
    ) -> list[GeneratedGlyph]:
        """
        Generate a batch of characters in the extracted style.

        Args:
            style: Style features from extract_style()
            target_chars: Characters to generate
            params: Generation parameters
            progress_callback: Called with (current, total) on each batch

        Returns:
            List of GeneratedGlyph
        """
        ...

    def generate(
        self,
        reference_images: dict[str, np.ndarray],
        target_chars: list[str],
        params: GenerationParams | None = None,
        progress_callback: Callable | None = None,
    ) -> list[GeneratedGlyph]:
        """
        Full generation pipeline: extract style then generate all characters.
        """
        if not self._loaded:
            self.load_model()

        style = self.extract_style(reference_images)
        return self.generate_batch(style, target_chars, params, progress_callback)

    def unload(self) -> None:
        """Unload model to free GPU memory."""
        self._loaded = False
