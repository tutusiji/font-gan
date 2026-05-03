"""
API routes for the font generation service.
"""

import asyncio
import logging
from pathlib import Path

import cv2
import numpy as np
from fastapi import APIRouter, File, UploadFile, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse

from .schemas import (
    ProjectCreate, ProjectResponse, UploadResponse,
    GenerateRequest, GenerateResponse,
    CharacterUpdate, CharacterListResponse, ErrorResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["fontgen"])

# Pipeline instance - set by main.py
pipeline = None


def set_pipeline(p):
    global pipeline
    pipeline = p


@router.post("/projects", response_model=ProjectResponse)
async def create_project(req: ProjectCreate):
    """Create a new font generation project."""
    project = pipeline.create_project(req.name)
    status = pipeline.get_project_status(project.id)
    return ProjectResponse(**status)


@router.get("/projects/{project_id}", response_model=ProjectResponse)
async def get_project(project_id: str):
    """Get project status."""
    try:
        status = pipeline.get_project_status(project_id)
        return ProjectResponse(**status)
    except KeyError:
        raise HTTPException(404, f"Project {project_id} not found")


@router.post("/projects/{project_id}/upload", response_model=list[UploadResponse])
async def upload_images(
    project_id: str,
    files: list[UploadFile] = File(...),
):
    """Upload one or more handwriting images."""
    try:
        results = []
        for file in files:
            # Read image
            contents = await file.read()
            nparr = np.frombuffer(contents, np.uint8)
            image = cv2.imdecode(nparr, cv2.IMREAD_COLOR)

            if image is None:
                raise HTTPException(400, f"Invalid image: {file.filename}")

            result = await pipeline.process_upload(project_id, image, file.filename)
            results.append(UploadResponse(**result))

        return results

    except KeyError:
        raise HTTPException(404, f"Project {project_id} not found")
    except Exception as e:
        logger.exception("Upload failed")
        raise HTTPException(500, str(e))


@router.post("/projects/{project_id}/generate", response_model=GenerateResponse)
async def generate_font(project_id: str, req: GenerateRequest):
    """Start font generation (trains HanziGen model then generates characters)."""
    try:
        project = pipeline.get_project(project_id)

        # Start generation in background
        async def run_generation():
            try:
                await pipeline.train_and_generate(
                    project_id=project_id,
                    mode=req.mode,
                    vqvae_epochs=req.vqvae_epochs,
                    ldm_epochs=req.ldm_epochs,
                    batch_size=req.batch_size,
                    reference_font_path=req.reference_font_path,
                )
            except Exception as e:
                logger.exception("Generation failed")

        asyncio.create_task(run_generation())

        return GenerateResponse(
            project_id=project_id,
            status="processing",
            message=f"Started training + generation ({req.mode} mode, {req.vqvae_epochs}+{req.ldm_epochs} epochs)",
        )

    except KeyError:
        raise HTTPException(404, f"Project {project_id} not found")
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/projects/{project_id}/characters", response_model=CharacterListResponse)
async def list_characters(project_id: str):
    """List all recognized characters in the project."""
    try:
        project = pipeline.get_project(project_id)
        chars = [
            {
                "char": c.char,
                "unicode": f"U+{ord(c.char):04X}",
                "confidence": round(c.confidence, 3),
                "source": c.source_image,
            }
            for c in project.recognized_chars.values()
        ]
        return CharacterListResponse(total=len(chars), characters=chars)
    except KeyError:
        raise HTTPException(404, f"Project {project_id} not found")


@router.put("/projects/{project_id}/characters")
async def update_character(project_id: str, update: CharacterUpdate):
    """Correct a misrecognized character."""
    try:
        project = pipeline.get_project(project_id)

        if update.char not in project.recognized_chars:
            raise HTTPException(404, f"Character '{update.char}' not found")

        # Move the character data to the corrected key
        char_info = project.recognized_chars.pop(update.char)
        char_info.char = update.corrected_char
        char_info.unicode_code = ord(update.corrected_char)
        project.recognized_chars[update.corrected_char] = char_info

        # Rename glyph file
        old_path = pipeline.glyphs_dir / project_id / f"U+{ord(update.char):04X}.png"
        new_path = pipeline.glyphs_dir / project_id / f"U+{ord(update.corrected_char):04X}.png"
        if old_path.exists():
            old_path.rename(new_path)

        return {"status": "ok", "message": f"Corrected '{update.char}' → '{update.corrected_char}'"}
    except KeyError:
        raise HTTPException(404, f"Project {project_id} not found")


@router.get("/projects/{project_id}/download")
async def download_font(project_id: str):
    """Download the generated TTF font file."""
    try:
        project = pipeline.get_project(project_id)

        if not project.font_path or not Path(project.font_path).exists():
            raise HTTPException(404, "Font not yet generated")

        return FileResponse(
            path=project.font_path,
            media_type="font/ttf",
            filename=f"{project.name}.ttf",
        )
    except KeyError:
        raise HTTPException(404, f"Project {project_id} not found")


@router.get("/projects/{project_id}/preview", response_class=HTMLResponse)
async def preview_font(project_id: str, text: str = Query("", description="Preview text")):
    """Get an HTML preview of the generated font."""
    try:
        project = pipeline.get_project(project_id)

        if not project.font_path or not Path(project.font_path).exists():
            raise HTTPException(404, "Font not yet generated")

        from ..core.font_builder import get_font_preview_html
        html = get_font_preview_html(project.font_path, text)
        return HTMLResponse(content=html)

    except KeyError:
        raise HTTPException(404, f"Project {project_id} not found")


@router.delete("/projects/{project_id}")
async def delete_project(project_id: str):
    """Delete a project and its files."""
    try:
        project = pipeline.get_project(project_id)

        # Clean up files
        import shutil
        for subdir in [pipeline.uploads_dir, pipeline.glyphs_dir,
                       pipeline.generated_dir, pipeline.fonts_dir]:
            dir_path = subdir / project_id
            if dir_path.exists():
                shutil.rmtree(dir_path)

        del pipeline._projects[project_id]
        return {"status": "ok", "message": f"Project {project_id} deleted"}

    except KeyError:
        raise HTTPException(404, f"Project {project_id} not found")
