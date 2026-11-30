"""Few-shot handwriting generation with a reusable shared deformation model."""

from __future__ import annotations

import json
import math
import random
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Callable

import numpy as np
import torch
from torch.nn import functional as F

from .base import GeneratedGlyph
from .personal_model import (
    EMBEDDING_SIZE, MEMORY_SIZE, PATCHES, GlobalStyleModel, PersonalGlyphGenerator,
    RasterConditionedStyleModel, SharedStyleModel,
)
from .personal_raster import (
    SIZE, ReferenceRasterizer, StyleGeometry, calibrate_geometry, content_distance, estimate_geometry,
    handwriting_mask,
)

_PROFILE_VERSION = 1
_MODEL_VERSION = 3
_GENERATIVE_MODEL_VERSION = 4
_GENERATE_BATCH_SIZE = 16
_MAX_STYLE_REFERENCES = 32
_MAX_V3_STYLE_REFERENCES = 128
_MODEL_BY_VERSION = {
    1: GlobalStyleModel, 2: SharedStyleModel, 3: RasterConditionedStyleModel, 4: PersonalGlyphGenerator,
}


@dataclass(frozen=True)
class PersonalStyle:
    """Reusable multi-reference profile. The embedding belongs to one checkpoint."""

    mode: str
    sample_count: int
    unique_characters: int
    reference_fingerprint: str
    checkpoint_fingerprint: str | None
    geometry: StyleGeometry
    embedding: tuple[float, ...] = ()
    memory: tuple[tuple[float, ...], ...] = ()

    def save(self, path: str | Path) -> None:
        payload = {"version": _PROFILE_VERSION, **asdict(self)}
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        encoded = json.dumps(payload, allow_nan=False, indent=2) + "\n"
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=destination.parent, delete=False) as file:
            temporary = Path(file.name)
            file.write(encoded)
        try:
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)


@dataclass(frozen=True)
class HandwritingRecord:
    """A writer identifier, independently verified single character and its raster."""

    writer: str
    char: str
    image: np.ndarray


def _support_tensor(pairs: list[tuple[np.ndarray, np.ndarray]], device: torch.device) -> torch.Tensor:
    return torch.as_tensor(np.asarray(pairs), dtype=torch.float32, device=device)


def _validate_char(char: str) -> None:
    if not isinstance(char, str) or len(char) != 1 or char.isspace() or 0xD800 <= ord(char) <= 0xDFFF:
        raise ValueError("Each glyph label must be one non-whitespace Unicode character")


class PersonalStyleEngine:
    """Reuse a learned shared model or an explicitly identified analytical baseline."""

    def __init__(
        self,
        reference_font_path: str | Path,
        checkpoint_path: str | Path | None = None,
        device: str = "cpu",
        *,
        max_style_references: int = _MAX_STYLE_REFERENCES,
    ):
        if type(max_style_references) is not int or not 1 <= max_style_references <= _MAX_V3_STYLE_REFERENCES:
            raise ValueError(f"max_style_references must be an integer between 1 and {_MAX_V3_STYLE_REFERENCES}")
        self.reference = ReferenceRasterizer(reference_font_path)
        self.device = torch.device(device)
        self.model: GlobalStyleModel | SharedStyleModel | RasterConditionedStyleModel | PersonalGlyphGenerator | None = None
        self.checkpoint_fingerprint = None
        self.max_style_references = max_style_references
        if checkpoint_path is not None:
            checkpoint = Path(checkpoint_path).read_bytes()
            payload = torch.load(BytesIO(checkpoint), map_location=self.device, weights_only=True)
            if (not isinstance(payload, dict) or payload.get("version") not in _MODEL_BY_VERSION
                    or payload.get("reference_fingerprint") != self.reference.fingerprint):
                raise ValueError("Shared model checkpoint uses an incompatible version or reference font")
            model_cls = _MODEL_BY_VERSION[payload["version"]]
            self.model = model_cls().to(self.device)
            self.model.load_state_dict(payload["model"])
            self.model.eval()
            self.checkpoint_fingerprint = sha256(checkpoint).hexdigest()
        if (max_style_references != _MAX_STYLE_REFERENCES
                and not isinstance(self.model, (RasterConditionedStyleModel, PersonalGlyphGenerator))):
            raise ValueError("A custom max_style_references requires a version 3 or 4 shared model checkpoint")

    @property
    def mode(self) -> str:
        return "learned" if self.model is not None else "analytical"

    def supports(self, char: str) -> bool:
        return self.reference.supports(char)

    @torch.inference_mode()
    def fit_style(
        self, handwriting_images: Mapping[str, np.ndarray] | Iterable[tuple[str, np.ndarray]],
    ) -> PersonalStyle:
        """Build a profile from verified samples, including repeated characters."""
        samples = handwriting_images.items() if isinstance(handwriting_images, Mapping) else handwriting_images
        grouped = defaultdict(list)
        for char, raster in samples:
            _validate_char(char)
            if not self.supports(char):
                continue
            try:
                pair = self.reference.raster(char), handwriting_mask(raster)
            except ValueError:
                continue
            grouped[char].append(pair)
        if not grouped:
            raise ValueError("No usable handwritten samples match the reference font")
        sample_count = sum(map(len, grouped.values()))
        geometry = (calibrate_geometry(grouped) if self.model is None
                    else estimate_geometry([examples[0] for examples in grouped.values()]))
        embedding = ()
        memory = ()
        if isinstance(self.model, GlobalStyleModel):
            # Weight character identities equally even if one was written many times.
            embeddings = [
                self.model.embed(_support_tensor(examples, self.device))
                for examples in grouped.values()
            ]
            embedding = tuple(torch.cat(embeddings).mean(dim=0).cpu().tolist())
        elif isinstance(self.model, (SharedStyleModel, PersonalGlyphGenerator)):
            selected = sorted(grouped)
            if len(selected) > self.max_style_references:
                indices = np.linspace(0, len(selected) - 1, self.max_style_references).round().astype(int)
                selected = [selected[index] for index in indices]
            reference_memory = []
            for start in range(0, len(selected), _MAX_STYLE_REFERENCES):
                examples = [grouped[char][:3] for char in selected[start:start + _MAX_STYLE_REFERENCES]]
                encoded = self.model.encode_support(
                    _support_tensor([item for pairs in examples for item in pairs], self.device),
                )
                averaged = torch.cat([tokens.mean(dim=0) for tokens in encoded.split(list(map(len, examples)))])
                reference_memory.extend(tuple(row) for row in averaged.cpu().tolist() if row[-1] == 1)
            memory = tuple(reference_memory)
        return PersonalStyle(self.mode, sample_count, len(grouped), self.reference.fingerprint,
                             self.checkpoint_fingerprint, geometry, embedding, memory)

    def load_style(self, path: str | Path) -> PersonalStyle:
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
            if payload.pop("version") != _PROFILE_VERSION:
                raise ValueError("Unsupported personal style version")
            geometry = StyleGeometry(**payload.pop("geometry"))
            embedding = tuple(payload.pop("embedding"))
            memory = tuple(tuple(row) for row in payload.pop("memory", ()))
            style = PersonalStyle(**payload, geometry=geometry, embedding=embedding, memory=memory)
            self._validate_style(style)
        except (TypeError, KeyError, AttributeError) as error:
            raise ValueError("Invalid personal style file") from error
        return style

    def _validate_style(self, style: PersonalStyle) -> None:
        if (style.mode != self.mode or style.reference_fingerprint != self.reference.fingerprint
                or style.checkpoint_fingerprint != self.checkpoint_fingerprint):
            raise ValueError("Personal style was created for another engine checkpoint or reference font")
        geometry = style.geometry
        expected_embedding_size = EMBEDDING_SIZE if isinstance(self.model, GlobalStyleModel) else 0
        if (not 0 < style.unique_characters <= style.sample_count
                or not .72 <= geometry.width_scale <= 1.18 or not -.17 <= geometry.shear <= .17
                or not -1 <= geometry.stroke_shift <= 2
                or len(style.embedding) != expected_embedding_size
                or any(not math.isfinite(value) or abs(value) > 1e6 for value in style.embedding)):
            raise ValueError("Personal style contains invalid parameters")
        if isinstance(self.model, (SharedStyleModel, PersonalGlyphGenerator)):
            # A profile written by a larger V3/V4 fit can be restored by a default
            # engine. The fitting limit does not truncate an existing profile.
            limit = (_MAX_V3_STYLE_REFERENCES
                     if isinstance(self.model, (RasterConditionedStyleModel, PersonalGlyphGenerator))
                     else _MAX_STYLE_REFERENCES)
            if (not 0 < len(style.memory) <= PATCHES * limit
                    or any(len(row) != MEMORY_SIZE or row[-1] != 1 for row in style.memory)
                    or any(not math.isfinite(value) or abs(value) > 1e6 for row in style.memory for value in row)):
                raise ValueError("Personal style contains invalid spatial memory")
        elif style.memory:
            raise ValueError("Personal style contains unexpected spatial memory")

    @torch.inference_mode()
    def generate_batch(
        self,
        style: PersonalStyle,
        target_chars: Iterable[str],
        progress_callback: Callable[[int, int], None] | None = None,
        *,
        deformation_strength: float = 1.0,
    ) -> list[GeneratedGlyph]:
        """Render supported glyphs. Strength zero shows the same underlying geometry."""
        self._validate_style(style)
        if not 0 <= deformation_strength <= 1:
            raise ValueError("Deformation strength must be between zero and one")
        targets = list(dict.fromkeys(target_chars))
        results = []
        conditioning = style.memory if isinstance(self.model, (SharedStyleModel, PersonalGlyphGenerator)) else style.embedding
        learned_style = (torch.as_tensor([conditioning], dtype=torch.float32, device=self.device)
                         if self.model is not None else None)
        for start in range(0, len(targets), _GENERATE_BATCH_SIZE):
            characters, content = [], []
            chunk = targets[start:start + _GENERATE_BATCH_SIZE]
            for char in chunk:
                _validate_char(char)
                if not self.supports(char):
                    continue
                try:
                    template = self.reference.raster(char)
                except ValueError:
                    continue
                characters.append(char)
                content.append(content_distance(template, style.geometry))
            if characters:
                distances = np.stack(content)
                if self.model is None or deformation_strength == 0:
                    rasters = np.uint8(np.round(255 * (1 - np.clip(distances + .5, 0, 1))))
                else:
                    inputs = torch.as_tensor(distances[:, None], device=self.device)
                    condition = learned_style.expand(inputs.size(0), -1, -1) if style.memory else learned_style
                    if isinstance(self.model, PersonalGlyphGenerator):
                        logits, _ = self.model(inputs, condition, strength=deformation_strength)
                    elif isinstance(self.model, RasterConditionedStyleModel):
                        logits, _ = self.model(inputs, condition, strength=deformation_strength)
                    else:
                        logits, _ = self.model(inputs, condition)
                        if deformation_strength != 1:
                            logits = (1 - deformation_strength) * 3 * inputs + deformation_strength * logits
                    if not torch.isfinite(logits).all():
                        raise ValueError("Shared model produced invalid glyph values")
                    rasters = (255 * (1 - logits[:, 0].sigmoid())).round().cpu().numpy().astype(np.uint8)
                for char, raster in zip(characters, rasters):
                    if (raster < 128).any():
                        results.append(GeneratedGlyph(char, ord(char), raster))
            if progress_callback:
                progress_callback(start + len(chunk), len(targets))
        return results


def train_shared_model(
    records: Iterable[HandwritingRecord],
    reference_font_path: str | Path,
    checkpoint_path: str | Path,
    *,
    epochs: int = 10,
    support_size: int = 8,
    device: str = "cpu",
    seed: int = 2026,
    writers_per_batch: int | None = None,
    query_size: int = 8,
    episodes_per_writer: int = 1,
    architecture: str = "bounded",
    progress_callback: Callable[[int, int, dict[str, float]], None] | None = None,
) -> dict:
    """Train on disjoint support/query identities within batches of different writers.

    Report training losses only. Assess generalization on separately held-out writers.
    """
    worker = torch.device(device)
    if architecture not in ("bounded", "generative"):
        raise ValueError("architecture must be 'bounded' or 'generative'")
    if writers_per_batch is None:
        writers_per_batch = 4 if worker.type == "cuda" else 2
    if min(epochs, support_size, query_size, episodes_per_writer) < 1 or writers_per_batch < 2:
        raise ValueError("Epoch and sample settings must be positive, with at least two writers per batch")
    if support_size > _MAX_STYLE_REFERENCES:
        raise ValueError(f"At most {_MAX_STYLE_REFERENCES} support characters are used at inference")

    rasterizer = ReferenceRasterizer(reference_font_path)
    writers = defaultdict(lambda: defaultdict(list))
    references = {}
    for record in records:
        _validate_char(record.char)
        if not record.writer:
            raise ValueError("Every training sample needs a writer identifier")
        if record.char not in references:
            references[record.char] = rasterizer.raster(record.char)
        target = handwriting_mask(record.image)
        writers[record.writer][record.char].append(np.packbits(target, axis=None))
    if len(writers) < 2 or any(len(samples) < 2 for samples in writers.values()):
        raise ValueError("Shared training requires at least two writers, each with two different characters")

    rng = random.Random(seed)
    model_version = _GENERATIVE_MODEL_VERSION if architecture == "generative" else _MODEL_VERSION
    with torch.random.fork_rng(devices=[]):
        torch.random.default_generator.manual_seed(seed)
        model_cls = PersonalGlyphGenerator if architecture == "generative" else RasterConditionedStyleModel
        model = model_cls().to(worker)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3)
    history = []
    order = list(sorted(writers))
    for epoch in range(1, epochs + 1):
        # Keep different writers per contrastive batch, including the final short batch.
        epoch_totals = torch.zeros(5, device=worker)
        episode_count = 0
        for _ in range(episodes_per_writer):
            rng.shuffle(order)
            for offset in range(0, len(order), writers_per_batch):
                batch = order[offset:offset + writers_per_batch]
                episodes = [_sample_episode(writers[writer], references, rng, support_size, query_size)
                            for writer in batch]
                shape, style, content, writer_margin = _batch_losses(model, episodes, worker)
                loss = shape + .55 * style + .35 * content
                if not torch.isfinite(loss):
                    raise ValueError("Personal style training produced an invalid loss")
                optimizer.zero_grad(set_to_none=True)
                loss.backward()
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1)
                optimizer.step()
                with torch.no_grad():
                    epoch_totals += len(batch) * torch.stack((loss, shape, style, content, writer_margin))
                episode_count += len(batch)
        metric_names = ("loss", "shape_loss", "style_loss", "content_loss", "writer_margin")
        metrics = dict(zip(metric_names, (epoch_totals / episode_count).tolist()))
        history.append(metrics)
        if progress_callback:
            progress_callback(epoch, epochs, metrics.copy())

    output = Path(checkpoint_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "writer_count": len(writers),
        "record_count": sum(len(pairs) for samples in writers.values() for pairs in samples.values()),
        "epochs": epochs,
        "support_size": support_size,
        "query_size": query_size,
        "writers_per_batch": writers_per_batch,
        "episodes_per_writer": episodes_per_writer,
        "seed": seed,
        "architecture": architecture,
        "model_version": model_version,
        "training_losses": [metrics["loss"] for metrics in history],
        "training_history": history,
    }
    torch.save({
        "version": model_version, "reference_fingerprint": rasterizer.fingerprint,
        "model": model.state_dict(), "training": report,
    }, output)
    return report


def _sample_episode(samples, references, rng, support_size, query_size):
    identities = sorted(samples)
    rng.shuffle(identities)
    support_count = min(support_size, max(1, len(identities) // 2))

    def pairs(subset):
        return [
            (references[char], np.unpackbits(rng.choice(samples[char])).reshape(SIZE, SIZE))
            for char in subset
        ]

    support = pairs(identities[:support_count])
    query = pairs(identities[support_count:support_count + query_size])
    geometry = estimate_geometry(support)
    distances = [content_distance(reference, geometry) for reference, _ in query]
    return support, query, distances


def _batch_losses(model, episodes, device):
    supports, queries, distances = zip(*episodes)
    supports_by_writer = list(map(len, supports))
    queries_by_writer = list(map(len, queries))
    support = _support_tensor([pair for pairs in supports for pair in pairs], device)
    query = _support_tensor([pair for pairs in queries for pair in pairs], device)
    content = torch.as_tensor(np.asarray([item for group in distances for item in group])[:, None], device=device)
    query_owner = torch.as_tensor([index for index, count in enumerate(queries_by_writer) for _ in range(count)],
                                  device=device)

    # Encode each support glyph once, then gather its writer's memory for the queries.
    tokens = model.encode_support(support)
    memory = torch.nn.utils.rnn.pad_sequence(
        [group.flatten(0, 1) for group in tokens.split(supports_by_writer)], batch_first=True,
    )
    logits, field = model(content, memory[query_owner])
    expected = query[:, 1:]
    predicted = logits.sigmoid()
    matched_shape = _glyph_shape_error(predicted, expected)
    shape = .3 * F.binary_cross_entropy_with_logits(logits, expected) + matched_shape.mean()
    structure = _content_error(predicted, content, field,
                               preserve_content=not isinstance(model, PersonalGlyphGenerator))

    if len(episodes) == 1:
        zero = torch.zeros((), device=device)
        return shape, zero, structure, zero
    # Swap only the writer memory. Every query uses identical character content
    # and geometry in both predictions, and each writer is a negative for another.
    wrong_owner = (query_owner + 1) % len(episodes)
    wrong_logits, wrong_field = model(content, memory[wrong_owner])
    wrong_prediction = wrong_logits.sigmoid()
    margin = _glyph_shape_error(wrong_prediction, expected) - matched_shape
    ranking = (.035 - margin).clamp(min=0).mean()
    structure = (structure + _content_error(
        wrong_prediction, content, wrong_field,
        preserve_content=not isinstance(model, PersonalGlyphGenerator),
    )) / 2
    return shape, ranking, structure, margin.mean()


def _glyph_shape_error(predicted, expected):
    dimensions = (1, 2, 3)
    intersection = (expected * predicted).sum(dim=dimensions)
    denominator = (expected + predicted).sum(dim=dimensions)
    dice = 1 - ((2 * intersection + 1) / (denominator + 1))
    # The same character can have a different edge placement and stroke weight.
    # Normalize edge errors by the ground truth stroke length to compare glyphs.
    target_dx, target_dy = expected.diff(dim=-1), expected.diff(dim=-2)
    predicted_dx, predicted_dy = predicted.diff(dim=-1), predicted.diff(dim=-2)
    edge_length = (target_dx.abs().sum(dim=dimensions) + target_dy.abs().sum(dim=dimensions)).clamp(min=1)
    edge_error = ((target_dx - predicted_dx).abs().sum(dim=dimensions)
                  + (target_dy - predicted_dy).abs().sum(dim=dimensions)) / edge_length
    return dice + .15 * edge_error


def _content_error(predicted, content, field, *, preserve_content=True):
    # Generative residuals must be free to add/remove strokes, so only their
    # residual smoothness is regularized; bounded models retain the content prior.
    smoothness = field.diff(dim=-1).square().mean() + field.diff(dim=-2).square().mean()
    if not preserve_content:
        return .02 * smoothness
    # Protect existing stroke interiors and well-separated white areas, with
    # a softer coarse-scale term that also weighs thin reference strokes.
    ink = (content >= 1.5).to(predicted.dtype)
    paper = (content <= -3).to(predicted.dtype)
    ink_loss = (ink * (1 - predicted)).sum() / ink.sum().clamp(min=1)
    paper_loss = (paper * predicted).sum() / paper.sum().clamp(min=1)
    baseline = (3 * content).sigmoid()
    coarse = F.l1_loss(F.avg_pool2d(predicted, 8), F.avg_pool2d(baseline, 8))
    ink_density = (predicted.mean(dim=(1, 2, 3)) - baseline.mean(dim=(1, 2, 3))).abs().mean()
    return .25 * ink_loss + paper_loss + 2 * coarse + ink_density + .02 * smoothness
