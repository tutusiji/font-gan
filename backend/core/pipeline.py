"""
Main pipeline orchestration for font generation.

Coordinates: OCR → segmentation → training → generation → vectorization → TTF building.
Manages async tasks and progress tracking.
"""

import asyncio
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path

import numpy as np

from .ocr import OCRService, CharacterInfo
from .segmentation import segment_characters
from .preprocessor import preprocess_image, normalize_glyph
from .engines.base import BaseFontEngine, GeneratedGlyph, GenerationParams
from .engines.hanzigen import HanziGenEngine
from .engines.fontdiffuser import FontDiffuserEngine
from .vectorizer import vectorize_batch
from .font_builder import build_ttf, build_ttf_from_images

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

    # Training state
    checkpoint_path: str | None = None
    reference_font_path: str | None = None
    training_data_dir: str | None = None

    # Generation results
    generated_chars: dict[str, GeneratedGlyph] = field(default_factory=dict)
    font_path: str | None = None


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
        self._engines: dict[str, BaseFontEngine] = {}
        self._projects: dict[str, FontProject] = {}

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

    async def process_upload(
        self, project_id: str, image: np.ndarray, filename: str,
        skip_ocr: bool = False,
    ) -> dict:
        """Process an uploaded handwriting image."""
        project = self.get_project(project_id)
        project.status = TaskStatus.PROCESSING
        project.message = "Processing uploaded image..."

        try:
            save_path = self.uploads_dir / project_id / filename
            import cv2
            cv2.imwrite(str(save_path), image)
            project.uploaded_images.append(filename)

            if skip_ocr:
                project.status = TaskStatus.COMPLETED
                project.message = f"Image uploaded: {filename}"
                return {
                    "filename": filename,
                    "characters_found": 0,
                    "unique_characters": len(project.recognized_chars),
                    "characters": [],
                }

            chars = self._ocr.recognize_characters(image, filename)

            for c in chars:
                if c.char not in project.recognized_chars:
                    normalized = normalize_glyph(c.image)
                    c.image = normalized
                    project.recognized_chars[c.char] = c

                    glyph_path = self.glyphs_dir / project_id / f"U+{ord(c.char):04X}.png"
                    import cv2
                    cv2.imwrite(str(glyph_path), normalized)

            project.status = TaskStatus.COMPLETED
            project.message = f"Recognized {len(chars)} characters from {filename}"

            return {
                "filename": filename,
                "characters_found": len(chars),
                "unique_characters": len(project.recognized_chars),
                "characters": [
                    {"char": c.char, "confidence": round(c.confidence, 3)}
                    for c in chars
                ],
            }

        except Exception as e:
            project.status = TaskStatus.FAILED
            project.message = str(e)
            raise

    async def train_and_generate(
        self,
        project_id: str,
        mode: str = "preview",
        vqvae_epochs: int = 100,
        ldm_epochs: int = 250,
        batch_size: int = 8,
        reference_font_path: str | None = None,
        progress_callback=None,
    ) -> str:
        """
        Full pipeline: prepare data → train → generate → build TTF.

        This is the main entry point for HanziGen.
        """
        from .data.charsets import get_preview_charset, get_full_charset

        project = self.get_project(project_id)
        project.status = TaskStatus.PROCESSING

        try:
            if not project.recognized_chars:
                raise ValueError("No recognized characters. Upload images first.")

            engine = self.get_engine("hanzigen")
            checkpoint_dir = self.checkpoints_dir / project_id
            training_dir = self.generated_dir / project_id / "training"

            # Step 1: Prepare training data
            project.message = "Preparing training data..."
            reference_images = {
                char: info.image
                for char, info in project.recognized_chars.items()
            }

            target_dir, ref_dir = engine.prepare_training_data(
                handwriting_images=reference_images,
                output_dir=training_dir,
                reference_font_path=reference_font_path,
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

            if mode == "preview":
                target_text = get_preview_charset(300)
            else:
                target_text = get_full_charset()

            target_chars = list(target_text)

            style = {
                "checkpoint_path": str(checkpoint_path),
                "reference_images": reference_images,
                "output_dir": str(self.generated_dir / project_id),
                "reference_font_path": project.reference_font_path,
            }

            def on_gen_progress(current, total):
                project.progress = 0.7 + (current / total) * 0.25
                project.message = f"Generating: {current}/{total} characters"

            glyphs = engine.generate_batch(
                style=style,
                target_chars=target_chars,
                progress_callback=on_gen_progress,
            )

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

    async def generate_font(
        self,
        project_id: str,
        engine_name: str = "hanzigen",
        mode: str = "preview",
        params: dict | None = None,
        progress_callback=None,
    ) -> str:
        """
        Generate a font. For HanziGen, delegates to train_and_generate().
        For FontDiffuser, uses direct generation (if pretrained weights exist).
        """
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
            "generated_chars": len(project.generated_chars),
            "font_ready": project.font_path is not None,
            "checkpoint_ready": project.checkpoint_path is not None,
        }
