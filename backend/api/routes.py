"""
API routes for the font generation service.
"""

import asyncio
import logging
from pathlib import Path

import cv2
import numpy as np
from fastapi import APIRouter, File, UploadFile, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, Response

from .schemas import (
    ProjectCreate, ProjectResponse, UploadResponse,
    GenerateRequest, GenerateResponse,
    CharacterUpdate, CharacterListResponse, ErrorResponse,
    RecognizeBatchRequest, RecognizeBatchResponse,
    DetectTextResponse,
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
    skip_ocr: bool = Query(False, description="Skip auto OCR, use manual annotation instead"),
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

            result = await pipeline.process_upload(project_id, image, file.filename, skip_ocr=skip_ocr)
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
                "bbox": list(c.bbox) if c.bbox else None,
            }
            for c in project.recognized_chars.values()
        ]
        return CharacterListResponse(total=len(chars), characters=chars)
    except KeyError:
        raise HTTPException(404, f"Project {project_id} not found")


@router.get("/projects/{project_id}/characters/{char}/image")
async def get_character_image(project_id: str, char: str):
    """Get the cropped glyph image for a recognized character."""
    try:
        project = pipeline.get_project(project_id)

        if char not in project.recognized_chars:
            raise HTTPException(404, f"Character '{char}' not found")

        # Try the pre-saved glyph file first
        glyph_path = pipeline.glyphs_dir / project_id / f"U+{ord(char):04X}.png"
        if glyph_path.exists():
            return FileResponse(path=str(glyph_path), media_type="image/png")

        # Fallback: crop from original image
        char_info = project.recognized_chars[char]
        source_path = pipeline.uploads_dir / project_id / char_info.source_image
        if not source_path.exists():
            raise HTTPException(404, "Source image not found")

        import cv2
        img = cv2.imread(str(source_path))
        x, y, w, h = char_info.bbox
        crop = img[y:y+h, x:x+w]

        # Encode to PNG bytes
        _, buf = cv2.imencode('.png', crop)
        return Response(content=buf.tobytes(), media_type="image/png")

    except KeyError:
        raise HTTPException(404, f"Project {project_id} not found")


@router.post("/projects/{project_id}/detect-text", response_model=DetectTextResponse)
async def detect_text_regions(
    project_id: str,
    source_image: str = Query(...),
    sensitivity: int = Query(5, ge=1, le=10, description="Detection sensitivity: 1=coarse, 10=fine"),
):
    """Detect individual character bounding boxes using contour analysis."""
    try:
        pipeline.get_project(project_id)
        image_path = pipeline.uploads_dir / project_id / source_image
        if not image_path.exists():
            raise HTTPException(404, f"Image '{source_image}' not found")

        img = cv2.imread(str(image_path))
        if img is None:
            raise HTTPException(400, "Failed to read image")

        detected = _detect_char_boxes(img, sensitivity)
        return {"boxes": detected}

    except KeyError:
        raise HTTPException(404, f"Project {project_id} not found")


def _detect_char_boxes(img: np.ndarray, sensitivity: int = 5) -> list[dict]:
    """Detect individual character boxes with adjustable merge distance.

    sensitivity 1 = very coarse (merge aggressively, few large boxes)
    sensitivity 10 = very fine (no merging, many small boxes)
    """
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if len(img.shape) == 3 else img.copy()
    h_img, w_img = gray.shape[:2]

    # Adaptive threshold
    binary = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 25, 12
    )

    # Morphological closing to connect nearby strokes
    # Larger kernel for lower sensitivity (more merging)
    close_size = max(3, 11 - sensitivity)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (close_size, close_size))
    binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel, iterations=1)

    # Remove small noise
    kernel_open = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel_open, iterations=1)

    # Find contours
    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    # Filter by area
    min_area = (h_img * w_img) * 0.0003
    max_area = (h_img * w_img) * 0.05
    raw_boxes = []

    for cnt in contours:
        x, y, w, h = cv2.boundingRect(cnt)
        area = w * h
        if area < min_area or area > max_area:
            continue
        if w < 6 or h < 6:
            continue
        raw_boxes.append([x, y, w, h])

    if not raw_boxes:
        return []

    # Merge nearby boxes (union-find style)
    # merge_distance scales with sensitivity: low sens = large merge distance
    median_h = sorted(b[3] for b in raw_boxes)[len(raw_boxes) // 2]
    merge_distance = int(median_h * (1.5 - sensitivity * 0.12))  # sens=1 → 1.38h, sens=10 → 0.3h
    merge_distance = max(2, merge_distance)

    merged = _merge_boxes(raw_boxes, merge_distance)

    # Sort by reading order
    if not merged:
        return []

    median_h_merged = sorted(b[3] for b in merged)[len(merged) // 2]
    row_threshold = median_h_merged * 0.6

    merged.sort(key=lambda b: b[1])
    rows: list[list[list[int]]] = []
    current_row: list[list[int]] = [merged[0]]

    for box in merged[1:]:
        if abs(box[1] - current_row[0][1]) < row_threshold:
            current_row.append(box)
        else:
            current_row.sort(key=lambda b: b[0])
            rows.append(current_row)
            current_row = [box]
    current_row.sort(key=lambda b: b[0])
    rows.append(current_row)

    detected = []
    for row in rows:
        for (x, y, w, h) in row:
            detected.append({
                "x": x, "y": y, "w": w, "h": h,
                "text": "", "confidence": 0.0,
            })

    return detected


def _merge_boxes(boxes: list[list[int]], dist: int) -> list[list[int]]:
    """Merge boxes that are within `dist` pixels of each other."""
    n = len(boxes)
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int):
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[ri] = rj

    for i in range(n):
        xi, yi, wi, hi = boxes[i]
        for j in range(i + 1, n):
            xj, yj, wj, hj = boxes[j]
            # Check if boxes are close enough to merge
            cx_i, cy_i = xi + wi / 2, yi + hi / 2
            cx_j, cy_j = xj + wj / 2, yj + hj / 2
            gap_x = abs(cx_i - cx_j) - (wi + wj) / 2
            gap_y = abs(cy_i - cy_j) - (hi + hj) / 2
            if gap_x < dist and gap_y < dist:
                union(i, j)

    # Build merged boxes
    groups: dict[int, list[int]] = {}
    for i in range(n):
        r = find(i)
        groups.setdefault(r, []).append(i)

    result = []
    for indices in groups.values():
        xs = [boxes[i][0] for i in indices]
        ys = [boxes[i][1] for i in indices]
        x2s = [boxes[i][0] + boxes[i][2] for i in indices]
        y2s = [boxes[i][1] + boxes[i][3] for i in indices]
        result.append([min(xs), min(ys), max(x2s) - min(xs), max(y2s) - min(ys)])

    return result


@router.get("/projects/{project_id}/source-image")
async def get_source_image(project_id: str, filename: str = Query(...)):
    """Get an uploaded source image."""
    try:
        pipeline.get_project(project_id)
        image_path = pipeline.uploads_dir / project_id / filename
        if not image_path.exists():
            raise HTTPException(404, f"Image '{filename}' not found")
        return FileResponse(path=str(image_path), media_type="image/png")
    except KeyError:
        raise HTTPException(404, f"Project {project_id} not found")


@router.post("/projects/{project_id}/recognize-batch", response_model=RecognizeBatchResponse)
async def recognize_batch(project_id: str, req: RecognizeBatchRequest):
    """Recognize characters in specified bounding boxes from source image."""
    try:
        project = pipeline.get_project(project_id)
        image_path = pipeline.uploads_dir / project_id / req.source_image
        if not image_path.exists():
            raise HTTPException(404, f"Source image '{req.source_image}' not found")

        img = cv2.imread(str(image_path))
        if img is None:
            raise HTTPException(400, "Failed to read source image")

        results = []
        for box in req.boxes:
            # Clamp box to image bounds
            x = max(0, box.x)
            y = max(0, box.y)
            x2 = min(img.shape[1], box.x + box.w)
            y2 = min(img.shape[0], box.y + box.h)

            if x2 <= x or y2 <= y:
                results.append({"char": "", "confidence": 0.0})
                continue

            crop = img[y:y2, x:x2]

            # Run OCR on the cropped region
            try:
                regions = pipeline._ocr.detect_text(crop)
                if regions:
                    # Take the first recognized text
                    text = regions[0].text
                    conf = regions[0].confidence
                    # Extract only Chinese characters
                    chinese_chars = [c for c in text if _is_chinese(c)]
                    if chinese_chars:
                        results.append({"char": chinese_chars[0], "confidence": round(conf, 3)})
                    else:
                        results.append({"char": "", "confidence": 0.0})
                else:
                    results.append({"char": "", "confidence": 0.0})
            except Exception as e:
                logger.warning(f"OCR failed for box ({box.x},{box.y},{box.w},{box.h}): {e}")
                results.append({"char": "", "confidence": 0.0})

        # Update project recognized_chars with the new results
        for i, (box, res) in enumerate(zip(req.boxes, results)):
            if res["char"]:
                from core.ocr import CharacterInfo
                x = max(0, box.x)
                y = max(0, box.y)
                x2 = min(img.shape[1], box.x + box.w)
                y2 = min(img.shape[0], box.y + box.h)
                crop = img[y:y2, x:x2]
                if len(crop.shape) == 3:
                    crop_gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
                else:
                    crop_gray = crop

                char_info = CharacterInfo(
                    char=res["char"],
                    unicode_code=ord(res["char"]),
                    image=crop_gray,
                    confidence=res["confidence"],
                    source_image=req.source_image,
                    bbox=(box.x, box.y, box.w, box.h),
                )
                project.recognized_chars[res["char"]] = char_info

                # Save glyph
                glyph_path = pipeline.glyphs_dir / project_id / f"U+{ord(res['char']):04X}.png"
                cv2.imwrite(str(glyph_path), crop_gray)

        return {"results": results}

    except KeyError:
        raise HTTPException(404, f"Project {project_id} not found")


def _is_chinese(char: str) -> bool:
    code = ord(char)
    return (0x4E00 <= code <= 0x9FFF) or (0x3400 <= code <= 0x4DBF) or (0x20000 <= code <= 0x2A6DF)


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

        from core.font_builder import get_font_preview_html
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
