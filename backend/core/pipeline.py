"""
Main pipeline orchestration for font generation.

Coordinates: OCR → segmentation → training → generation → vectorization → TTF building.
Manages async tasks and progress tracking.
"""

import asyncio
import json
import logging
import os
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path

import cv2
import numpy as np
from fontTools.ttLib import TTFont

from .annotations import AnnotationStore, validate_filename, write_image
from .ocr import OCRService, CharacterInfo
from .engines.base import BaseFontEngine, GeneratedGlyph, GenerationParams
from .engines.hanzigen import HanziGenEngine
from .engines.fontdiffuser import FontDiffuserEngine
from .font_builder import build_ttf_from_images, subset_ttf

logger = logging.getLogger(__name__)


class TaskStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class GenerateMode(str, Enum):
    PREVIEW = "preview"
    FULL = "full"


@dataclass
class FontProject:
    """A font generation project."""
    id: str
    name: str
    created_at: str
    status: TaskStatus = TaskStatus.PENDING
    progress: float = 0.0
    message: str = ""

    # Character data
    uploaded_images: list[str] = field(default_factory=list)
    recognized_chars: dict[str, CharacterInfo] = field(default_factory=dict)
    annotations: dict[str, list[dict]] | None = None

    # Training state
    checkpoint_path: str | None = None
    reference_font_path: str | None = None
    training_data_dir: str | None = None

    # Generation results
    generated_chars: dict[str, GeneratedGlyph] = field(default_factory=dict)
    font_path: str | None = None
    generation: dict | None = None
    generation_report_path: str | None = None
    style_model_path: str | None = None

    def invalidate_training_results(self):
        """Previously trained/generated artifacts no longer match the samples."""
        self.checkpoint_path = None
        self.reference_font_path = None
        self.training_data_dir = None
        self.generated_chars = {}
        self.font_path = None
        self.generation = None
        self.generation_report_path = None
        self.style_model_path = None
        self.progress = 0.0
        self.status = TaskStatus.PENDING
        self.message = "Samples changed. Generate the font again."


class FontPipeline:
    """Main font generation pipeline."""

    def __init__(self, storage_dir: Path):
        self.storage_dir = Path(storage_dir)
        self.uploads_dir = self.storage_dir / "uploads"
        self.glyphs_dir = self.storage_dir / "glyphs"
        self.generated_dir = self.storage_dir / "generated"
        self.fonts_dir = self.storage_dir / "fonts"
        self.checkpoints_dir = self.storage_dir / "checkpoints"

        for d in [self.uploads_dir, self.glyphs_dir, self.generated_dir,
                  self.fonts_dir, self.checkpoints_dir]:
            d.mkdir(parents=True, exist_ok=True)

        self._ocr = OCRService()
        self._annotations = AnnotationStore(self.uploads_dir, self.glyphs_dir)
        self._engines: dict[str, BaseFontEngine] = {}
        self._projects: dict[str, FontProject] = {}
        self._personal_jobs = asyncio.Lock()

    def get_engine(self, engine_name: str) -> BaseFontEngine:
        if engine_name not in self._engines:
            if engine_name == "hanzigen":
                self._engines["hanzigen"] = HanziGenEngine()
            elif engine_name == "fontdiffuser":
                self._engines["fontdiffuser"] = FontDiffuserEngine()
            else:
                raise ValueError(f"Unknown engine: {engine_name}")
        return self._engines[engine_name]

    def create_project(self, name: str) -> FontProject:
        project_id = str(uuid.uuid4())[:8]
        project = FontProject(
            id=project_id,
            name=name,
            created_at=datetime.now().isoformat(),
        )
        self._projects[project_id] = project

        for subdir in [self.uploads_dir, self.glyphs_dir, self.generated_dir,
                       self.fonts_dir, self.checkpoints_dir]:
            (subdir / project_id).mkdir(exist_ok=True)

        return project

    def get_project(self, project_id: str) -> FontProject:
        if project_id not in self._projects:
            raise KeyError(f"Project not found: {project_id}")
        return self._projects[project_id]

    def ensure_editable(self, project_id: str):
        self._annotations.ensure_editable(self.get_project(project_id))

    def get_source_image_path(self, project_id: str, source_image: str) -> Path:
        return self._annotations.source_path(self.get_project(project_id), source_image)

    def get_source_image(self, project_id: str, source_image: str) -> np.ndarray:
        return self._annotations.source_image(self.get_project(project_id), source_image)

    def get_annotations(self, project_id: str, source_image: str) -> dict:
        return self._annotations.read(self.get_project(project_id), source_image)

    def save_annotations(self, project_id: str, source_image: str, boxes: list[dict]) -> dict:
        return self._annotations.replace(self.get_project(project_id), source_image, boxes)

    def correct_character(self, project_id: str, char: str, corrected_char: str):
        return self._annotations.correct(self.get_project(project_id), char, corrected_char)

    async def process_upload(
        self, project_id: str, image: np.ndarray, filename: str,
        skip_ocr: bool = False,
    ) -> dict:
        """Stage an upload, then publish its full annotations and training samples."""
        project = self.get_project(project_id)
        self.ensure_editable(project_id)
        validate_filename(filename)
        upload_dir = self.uploads_dir / project_id
        upload_root = upload_dir.resolve()
        if not upload_root.is_relative_to(self.uploads_dir.resolve()):
            raise ValueError("Upload must be inside the project's uploads directory")
        save_path = upload_dir / filename
        if not save_path.suffix or not cv2.haveImageWriter(save_path.suffix):
            raise ValueError(f"Unsupported image filename extension: '{save_path.suffix}'")
        previous_status, previous_message = project.status, project.message
        project.status = TaskStatus.PROCESSING
        project.message = "Processing uploaded image..."
        old_filenames = list(project.uploaded_images)
        stage = None
        backup = save_path.parent / f".{uuid.uuid4().hex}.backup"
        installed = False
        moved_old = False
        committed = False
        try:
            fd, path = tempfile.mkstemp(suffix=save_path.suffix, dir=save_path.parent)
            os.close(fd)
            stage = Path(path)
            write_image(stage, image)
            chars = [] if skip_ocr else self._ocr.recognize_characters(image, filename)
            boxes = [
                dict(zip(("x", "y", "w", "h"), (int(v) for v in c.bbox)),
                     text=c.char, confidence=float(c.confidence))
                for c in chars
            ]
            if save_path.exists():
                # Check the existing source before replacing it (including symlinks).
                self._annotations.source_path(project, filename)
                os.replace(save_path, backup)
                moved_old = True
            os.replace(stage, save_path)
            installed = True
            if filename not in project.uploaded_images:
                project.uploaded_images.append(filename)
            self._annotations.replace(
                project, filename, boxes, allow_processing=True, source_replaced=moved_old,
            )
            committed = True
            project.status = TaskStatus.COMPLETED
            project.message = (f"Image uploaded: {filename}" if skip_ocr else
                               f"Recognized {len(chars)} characters from {filename}")
            return {
                "filename": filename,
                "characters_found": len(chars),
                "unique_characters": len(project.recognized_chars),
                "characters": [
                    {"char": c.char, "confidence": round(float(c.confidence), 3)}
                    for c in chars
                ],
            }
        except Exception:
            project.uploaded_images = old_filenames
            project.status = previous_status
            project.message = previous_message
            if moved_old:
                os.replace(backup, save_path)
                moved_old = False
            elif installed:
                save_path.unlink(missing_ok=True)
            raise
        finally:
            temporaries = (stage, backup) if committed or not moved_old else (stage,)
            for temporary in temporaries:
                if temporary is not None:
                    try:
                        temporary.unlink(missing_ok=True)
                    except OSError:
                        logger.warning("Could not remove upload temporary file %s", temporary)

    async def generate_personal_font(
        self, project_id: str, mode: str = "preview",
        target_text: str | None = None, reference_font_path: str | None = None,
    ) -> str:
        """Publish a reference-conditioned font, style model and glyph report."""
        project = self.get_project(project_id)
        project.status = TaskStatus.PROCESSING
        project.progress = 0.0
        project.message = "等待生成任务…"
        try:
            async with self._personal_jobs:
                project.message = "正在提取个人笔迹…"
                result = await asyncio.to_thread(
                    self._build_personal_font, project, mode, target_text, reference_font_path,
                )
        except Exception as e:
            project.status = TaskStatus.FAILED
            project.message = str(e)
            logger.exception("Personal font generation failed for project %s", project_id)
            raise
        project.font_path, project.style_model_path, project.generation_report_path = (
            str(path) for path in result[:3]
        )
        project.generation, project.generated_chars = result[3:]
        project.checkpoint_path = project.style_model_path
        project.progress = 1.0
        project.message = f"已打包 {project.generation['coverage_count']} 个字形"
        project.status = TaskStatus.COMPLETED
        return project.font_path

    def _build_personal_font(self, project, mode, target_text, reference_font_path):
        from .data.charsets import get_full_charset, get_preview_charset
        from .engines.personal_raster import handwriting_mask
        from .inference_workflow import (
            PersonalInferenceConfig, assess_profile_quality, create_inference_engine,
            report_glyph, summarize_inference,
        )

        started = time.perf_counter()
        originals = {char: info.image for char, info in project.recognized_chars.items()}
        exportable_originals = {}
        for char, image in originals.items():
            try:
                handwriting_mask(image)
            except ValueError:
                continue
            exportable_originals[char] = image
        if len(originals) < 2:
            raise ValueError("至少需要两个不同的已标注汉字")
        target = "custom"
        if target_text is None:
            target_text = get_full_charset() if mode == "full" else get_preview_charset(300)
            target = "gb2312" if mode == "full" else "preview"
        requested = tuple(dict.fromkeys(target_text))
        pending = [char for char in requested if char not in originals]

        configured_reference = os.environ.get("FONTGEN_REFERENCE_FONT")
        reference = reference_font_path or configured_reference
        if not reference:
            reference = self.get_engine("hanzigen")._find_system_font()
        config = PersonalInferenceConfig.from_environment(reference_font=reference)
        engine = create_inference_engine(config=config)
        samples = list(self._annotations.style_samples(project))
        from .engines.inference_evidence import fingerprint_samples
        snapshot = fingerprint_samples(samples)
        style = None
        if project.style_model_path:
            try:
                style = engine.load_style(project.style_model_path)
                if style.sample_fingerprint != snapshot:
                    style = None
            except (ValueError, OSError):
                logger.info("Rebuilding the style profile for %s", project.id)
        if style is None:
            style = engine.fit_style(samples)
        if style.quality_assessment is None:
            project.message = "正在用未见原稿字评估模型…"
            style = assess_profile_quality(engine, style, samples)
        if style.unique_characters < 2:
            raise ValueError("参考字体中至少需要两个有清晰墨迹的原稿汉字")

        project.progress = 0.12
        project.message = f"正在生成 {len(pending)} 个未写字…"

        def on_progress(current, total):
            if total:
                project.progress = 0.12 + 0.72 * current / total
                project.message = f"正在生成未写字 {current}/{total}"

        inference = {result.char: result for result in engine.infer(style, pending, on_progress)}
        inferred = {char: result.glyph for char, result in inference.items() if result.glyph is not None}
        project.progress = 0.86
        project.message = "正在打包并校验 TTF…"
        revision = uuid.uuid4().hex
        output = self.fonts_dir / project.id / revision
        artifacts = Path(tempfile.mkdtemp(prefix=".personal-", dir=output.parent))
        try:
            style_path = artifacts / "style.json"
            font_path = artifacts / "personal.ttf"
            report_path = artifacts / "generation-report.json"
            style.save(style_path)
            build_ttf_from_images(
                glyph_images={**exportable_originals, **{char: item.image for char, item in inferred.items()}},
                output_path=font_path,
                font_name=f"Handwriting-{project.id}-{revision[:8]}",
                family_name=project.name,
            )
            with TTFont(font_path) as font:
                glyph_table = font["glyf"]
                included = {chr(code) for code, name in font.getBestCmap().items()
                            if glyph_table[name].numberOfContours != 0}
            glyphs = [report_glyph(char, char in originals, char in included, inference.get(char))
                      for char in dict.fromkeys((*requested, *originals))]

            included_inferred = {char: item for char, item in inferred.items() if char in included}
            generation = {
                "method": engine.base_mode,
                "target": target,
                "revision": revision,
                "base_revision": None,
                "samples": style.sample_count,
                "unique_samples": style.unique_characters,
                "target_count": len(requested),
                "traced_count": len(included.intersection(originals)),
                "inferred_count": len(included_inferred),
                "review_count": len(included_inferred),
                "missing_count": sum(char not in included for char in requested),
                "excluded_count": 0,
                "coverage_count": len(included),
                "style_score": None,
                "status": "unverified",
                "glyphs": glyphs,
                "inference": summarize_inference(
                    engine, style, pending, glyphs,
                    suggestion_candidates=[char for char in (get_preview_charset(300) + get_full_charset())
                                           if char not in originals]
                    if style.component_strength > 0 else (),
                ),
                "requested_chars": "".join(requested),
                "elapsed_seconds": round(time.perf_counter() - started, 3),
            }
            report_path.write_text(json.dumps(generation, ensure_ascii=False, indent=2),
                                   encoding="utf-8")
            os.replace(artifacts, output)
        except Exception:
            shutil.rmtree(artifacts, ignore_errors=True)
            raise
        return (output / font_path.name, output / style_path.name, output / report_path.name,
                generation, included_inferred)

    async def export_reviewed_font(self, project_id: str, revision: str, excluded_chars: str) -> dict:
        """Publish an immutable font revision using the existing reviewed project."""
        from .annotations import AnnotationBusyError

        project = self.get_project(project_id)
        self.ensure_editable(project_id)
        current = project.generation
        if current is None:
            raise FileNotFoundError("请先生成字体")
        if current["revision"] != revision:
            raise AnnotationBusyError("字体版本已更新，请刷新后重新核对")
        excluded = set(excluded_chars)
        possible = {item["char"] for item in current["glyphs"] if item["source"] == "inferred"}
        if not excluded <= possible:
            raise ValueError("只能排除系统生成的补字")
        if excluded == {item["char"] for item in current["glyphs"] if item["status"] == "excluded"}:
            return current

        status, message = project.status, project.message
        project.status = TaskStatus.PROCESSING
        project.message = "正在按核对结果重新打包…"
        try:
            output, report = await asyncio.to_thread(
                self._write_reviewed_revision, project_id, current, excluded,
            )
        except Exception:
            project.status, project.message = status, message
            raise
        project.font_path = str(output / "personal.ttf")
        project.style_model_path = str(output / "style.json")
        project.checkpoint_path = project.style_model_path
        project.generation_report_path = str(output / "generation-report.json")
        project.generation = report
        project.progress = 1.0
        project.status = TaskStatus.COMPLETED
        project.message = f"已打包 {report['coverage_count']} 个字形"
        return report

    def _write_reviewed_revision(self, project_id: str, current: dict, excluded: set[str]):
        from .inference_workflow import inference_method_counts

        base_revision = current.get("base_revision") or current["revision"]
        root = self.fonts_dir / project_id
        base = root / base_revision
        revision = uuid.uuid4().hex
        output = root / revision
        artifacts = Path(tempfile.mkdtemp(prefix=".review-", dir=root))
        try:
            report = {**current, "revision": revision, "base_revision": base_revision}
            glyphs = []
            included = set()
            for item in current["glyphs"]:
                if item["source"] == "inferred":
                    keep = item["char"] not in excluded
                    item = {**item, "status": "needs_review" if keep else "excluded", "included": keep}
                glyphs.append(item)
                if item["included"]:
                    included.add(item["char"])
            inferred = sum(item["source"] == "inferred" and item["included"] for item in glyphs)
            report.update(glyphs=glyphs, coverage_count=len(included), excluded_count=len(excluded),
                          inferred_count=inferred, review_count=inferred)
            if report.get("inference") is not None:
                report["inference"] = {**report["inference"], "methods": inference_method_counts(glyphs)}
            subset_ttf(base / "personal.ttf", artifacts / "personal.ttf", included, revision)
            shutil.copyfile(base / "style.json", artifacts / "style.json")
            (artifacts / "generation-report.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8",
            )
            os.replace(artifacts, output)
        except Exception:
            shutil.rmtree(artifacts, ignore_errors=True)
            raise
        return output, report

    async def train_and_generate(
        self,
        project_id: str,
        mode: str = "preview",
        vqvae_epochs: int = 100,
        ldm_epochs: int = 250,
        batch_size: int = 8,
        reference_font_path: str | None = None,
        progress_callback=None,
        *,
        target_chars: list[str] | None = None,
        image_size: int = 512,
        sample_steps: int | None = None,
    ) -> str:
        """
        Full pipeline: prepare data → train → generate → build TTF.

        The optional character list, image size and sampling steps allow
        evaluating a bounded set of glyphs through the same pipeline.
        """
        from .data.charsets import get_preview_charset, get_full_charset

        project = self.get_project(project_id)
        project.status = TaskStatus.PROCESSING

        try:
            if not project.recognized_chars:
                raise ValueError("No recognized characters. Upload images first.")
            if image_size < 64 or image_size % 64:
                raise ValueError("HanziGen image_size must be a positive multiple of 64")
            if target_chars is None:
                target_text = get_preview_charset(300) if mode == "preview" else get_full_charset()
                target_chars = list(target_text)
            if not target_chars:
                raise ValueError("At least one output character is required")

            engine = self.get_engine("hanzigen")
            checkpoint_dir = self.checkpoints_dir / project_id
            training_dir = self.generated_dir / project_id / "training"

            # Step 1: Prepare training data
            project.message = "Preparing training data..."
            handwriting_images = {
                char: info.image
                for char, info in project.recognized_chars.items()
            }

            target_dir, ref_dir = engine.prepare_training_data(
                handwriting_images=handwriting_images,
                output_dir=training_dir,
                reference_font_path=reference_font_path,
                img_size=(image_size, image_size),
            )

            project.reference_font_path = reference_font_path or engine._find_system_font()
            project.training_data_dir = str(training_dir)

            # Step 2: Train model
            project.message = "Training model (this may take 30-60 minutes)..."

            def on_train_progress(phase, epoch, total_epochs, loss):
                # Overall progress: training is 0% - 70%, generation is 70% - 100%
                if phase == "vqvae":
                    phase_progress = epoch / total_epochs * 0.3  # 0% - 30%
                else:
                    phase_progress = 0.3 + epoch / total_epochs * 0.4  # 30% - 70%
                project.progress = phase_progress
                project.message = f"Training {phase}: {epoch}/{total_epochs} (loss: {loss:.4f})"
                if progress_callback:
                    progress_callback(phase, epoch, total_epochs, loss)

            checkpoint_path = engine.train(
                target_dir=target_dir,
                reference_dir=ref_dir,
                output_dir=checkpoint_dir,
                vqvae_epochs=vqvae_epochs,
                ldm_epochs=ldm_epochs,
                batch_size=batch_size,
                progress_callback=on_train_progress,
            )

            project.checkpoint_path = str(checkpoint_path)

            # Step 3: Generate full character set
            project.message = "Generating characters..."

            style = {
                "checkpoint_path": str(checkpoint_path),
                "reference_font_path": project.reference_font_path,
            }

            def on_gen_progress(current, total):
                project.progress = 0.7 + (current / total) * 0.25
                project.message = f"Generating: {current}/{total} characters"

            glyphs = engine.generate_batch(
                style=style,
                target_chars=target_chars,
                progress_callback=on_gen_progress,
                image_size=image_size,
                sample_steps=sample_steps,
            )
            project.generated_chars = {glyph.char: glyph for glyph in glyphs}

            # Step 4: Build TTF
            project.message = "Building TTF font..."
            project.progress = 0.95

            glyph_images = {g.char: g.image for g in glyphs}
            font_name = f"Handwriting-{project.name}"
            font_path = self.fonts_dir / project_id / f"{font_name}.ttf"

            build_ttf_from_images(
                glyph_images=glyph_images,
                output_path=font_path,
                font_name=font_name,
                family_name=project.name,
            )

            project.font_path = str(font_path)
            project.status = TaskStatus.COMPLETED
            project.message = f"Font generated: {len(glyphs)} characters"
            project.progress = 1.0

            return str(font_path)

        except Exception as e:
            project.status = TaskStatus.FAILED
            project.message = str(e)
            logger.exception(f"Font generation failed for project {project_id}")
            raise

    async def generate_font(
        self,
        project_id: str,
        engine_name: str = "personal",
        mode: str = "preview",
        params: dict | None = None,
        progress_callback=None,
    ) -> str:
        """
        Use personal style generation by default; retain research engines for comparisons.
        """
        if engine_name == "personal":
            return await self.generate_personal_font(project_id, mode=mode, **(params or {}))

        if engine_name == "hanzigen":
            return await self.train_and_generate(
                project_id=project_id,
                mode=mode,
                progress_callback=progress_callback,
            )

        # FontDiffuser path (requires pretrained weights)
        from .data.charsets import get_preview_charset, get_full_charset

        project = self.get_project(project_id)
        project.status = TaskStatus.PROCESSING
        project.message = f"Generating font with {engine_name}..."

        try:
            if not project.recognized_chars:
                raise ValueError("No recognized characters. Upload images first.")

            if mode == "preview":
                target_text = get_preview_charset(300)
            else:
                target_text = get_full_charset()

            target_chars = list(target_text)
            engine = self.get_engine(engine_name)

            reference_images = {
                char: info.image
                for char, info in project.recognized_chars.items()
            }

            gen_params = GenerationParams(**(params or {}))

            def on_progress(current, total):
                project.progress = current / total
                project.message = f"Generating: {current}/{total} characters"

            glyphs = engine.generate(
                reference_images=reference_images,
                target_chars=target_chars,
                params=gen_params,
                progress_callback=on_progress,
            )

            glyph_images = {g.char: g.image for g in glyphs}
            font_name = f"Handwriting-{project.name}"
            font_path = self.fonts_dir / project_id / f"{font_name}.ttf"

            build_ttf_from_images(
                glyph_images=glyph_images,
                output_path=font_path,
                font_name=font_name,
                family_name=project.name,
            )

            project.font_path = str(font_path)
            project.generated_chars = {g.char: g for g in glyphs}
            project.status = TaskStatus.COMPLETED
            project.message = f"Font generated: {len(glyphs)} characters"
            project.progress = 1.0

            return str(font_path)

        except Exception as e:
            project.status = TaskStatus.FAILED
            project.message = str(e)
            logger.exception(f"Font generation failed for project {project_id}")
            raise

    def get_project_status(self, project_id: str) -> dict:
        project = self.get_project(project_id)
        return {
            "id": project.id,
            "name": project.name,
            "status": project.status.value,
            "progress": round(project.progress, 3),
            "message": project.message,
            "uploaded_images": len(project.uploaded_images),
            "uploaded_filenames": list(project.uploaded_images),
            "recognized_chars": len(project.recognized_chars),
            "generated_chars": (project.generation["inferred_count"] if project.generation
                                else len(project.generated_chars)),
            "font_ready": project.font_path is not None,
            "checkpoint_ready": project.checkpoint_path is not None,
            "generation": project.generation,
        }
