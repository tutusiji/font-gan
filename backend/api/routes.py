"""
API routes for the font generation service.
"""

import asyncio
import logging
from collections import defaultdict, deque
from contextlib import contextmanager
from pathlib import Path

import cv2
import numpy as np
from fastapi import APIRouter, File, UploadFile, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute

from core.annotations import AnnotationBusyError, validate_boxes
from core.grid import detect_grid
from core.ocr import _is_chinese, align_characters_to_cells

from .schemas import (
    ProjectCreate, ProjectResponse, UploadResponse,
    GenerateRequest, GenerateResponse, GenerationReport, ReviewExportRequest,
    CharacterUpdate, CharacterListResponse, ErrorResponse,
    RecognizeBatchRequest, RecognizeBatchResponse,
    RecognizeGridRequest, RecognizeGridResponse,
    DetectTextResponse, AnnotationSaveRequest, AnnotationResponse,
)

logger = logging.getLogger(__name__)


class AnnotationRoute(APIRoute):
    """Keep annotation validation errors directly displayable by the editor."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request):
            try:
                return await handler(request)
            except RequestValidationError as e:
                detail = "; ".join(
                    f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
                    for error in e.errors()
                )
                raise HTTPException(422, detail) from e

        return handle


router = APIRouter(prefix="/api", tags=["fontgen"])
annotation_router = APIRouter(route_class=AnnotationRoute)


@contextmanager
def _annotation_errors(project_id: str):
    try:
        yield
    except HTTPException:
        raise
    except KeyError:
        raise HTTPException(404, f"Project {project_id} not found")
    except AnnotationBusyError as e:
        raise HTTPException(409, str(e)) from e
    except FileNotFoundError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except Exception as e:
        logger.exception("Annotation operation failed")
        raise HTTPException(500, str(e)) from e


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
    except HTTPException:
        raise
    except AnnotationBusyError as e:
        raise HTTPException(409, str(e)) from e
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(422, str(e)) from e
    except Exception as e:
        logger.exception("Upload failed")
        raise HTTPException(500, str(e))


@router.post("/projects/{project_id}/generate", response_model=GenerateResponse)
async def generate_font(project_id: str, req: GenerateRequest):
    """Start a background personal style generation job."""
    try:
        project = pipeline.get_project(project_id)
        pipeline.ensure_editable(project_id)
        if len(project.recognized_chars) < 2:
            raise ValueError("至少需要两个不同的已标注汉字")
        # Reserve the samples before scheduling so edits cannot race startup.
        from core.pipeline import TaskStatus
        project.status = TaskStatus.PROCESSING

        # Start generation in background
        async def run_generation():
            try:
                await pipeline.generate_personal_font(
                    project_id=project_id,
                    mode=req.mode,
                    target_text=req.target_text,
                    reference_font_path=req.reference_font_path,
                )
            except Exception:
                logger.exception("Generation failed")

        asyncio.create_task(run_generation())

        return GenerateResponse(
            project_id=project_id,
            status="processing",
            message="已开始提取个人笔迹并生成未写字",
        )

    except KeyError:
        raise HTTPException(404, f"Project {project_id} not found")
    except AnnotationBusyError as e:
        raise HTTPException(409, str(e)) from e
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

        char_info = project.recognized_chars.get(char)
        if char_info is None:
            raise HTTPException(404, f"Character '{char}' not found")

        success, buf = cv2.imencode('.png', char_info.image)
        if not success:
            raise HTTPException(500, "Failed to encode character image")
        return Response(content=buf.tobytes(), media_type="image/png",
                        headers={"Cache-Control": "no-store"})

    except KeyError:
        raise HTTPException(404, f"Project {project_id} not found")


@router.post("/projects/{project_id}/detect-text", response_model=DetectTextResponse)
async def detect_text_regions(
    project_id: str,
    source_image: str = Query(...),
    sensitivity: int = Query(5, ge=1, le=10, description="Detection sensitivity: 1=coarse, 10=fine"),
):
    """Detect individual character bounding boxes using contour analysis."""
    with _annotation_errors(project_id):
        img = pipeline.get_source_image(project_id, source_image)
        detected = _detect_char_boxes(img, sensitivity)
        return {"boxes": detected}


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
    with _annotation_errors(project_id):
        image_path = pipeline.get_source_image_path(project_id, filename)
        return FileResponse(path=image_path, headers={"Cache-Control": "no-store"})


@annotation_router.get("/projects/{project_id}/annotations", response_model=AnnotationResponse)
async def get_annotations(project_id: str, source_image: str = Query(...)):
    """Read all saved boxes for one uploaded source image."""
    with _annotation_errors(project_id):
        return pipeline.get_annotations(project_id, source_image)


@annotation_router.put("/projects/{project_id}/annotations", response_model=AnnotationResponse)
async def save_annotations(project_id: str, req: AnnotationSaveRequest):
    """Validate and replace a source's complete annotation before returning."""
    with _annotation_errors(project_id):
        return pipeline.save_annotations(
            project_id, req.source_image, [box.model_dump() for box in req.boxes],
        )


@annotation_router.post("/projects/{project_id}/recognize-batch", response_model=RecognizeBatchResponse)
async def recognize_batch(project_id: str, req: RecognizeBatchRequest):
    """Recognize requested boxes and preserve saved labels if OCR cannot replace them."""
    with _annotation_errors(project_id):
        pipeline.ensure_editable(project_id)
        img = pipeline.get_source_image(project_id, req.source_image)
        boxes = validate_boxes([
            dict(box.model_dump(), text="", confidence=0.0) for box in req.boxes
        ], img.shape)
        saved_boxes = defaultdict(deque)
        for box in pipeline.get_annotations(project_id, req.source_image)["boxes"]:
            saved_boxes[tuple(box[key] for key in ("x", "y", "w", "h"))].append(box)

        results = []
        successful_calls = 0
        for box in boxes:
            bbox = tuple(box[key] for key in ("x", "y", "w", "h"))
            x, y, w, h = bbox
            previous = saved_boxes.get(bbox)
            result = {"char": "", "confidence": 0.0}
            if previous:
                saved = previous.popleft()
                result = {"char": saved["text"], "confidence": saved["confidence"]}
            try:
                recognized = pipeline._ocr.recognize_crop(img[y:y + h, x:x + w])
                if recognized:
                    text, confidence = recognized
                    char = next((c for c in text if _is_chinese(c)), "")
                    if char:
                        if not 0 <= confidence <= 1:
                            raise ValueError("Invalid OCR confidence")
                        result = {"char": char, "confidence": round(float(confidence), 3)}
                successful_calls += 1
            except Exception as e:
                logger.warning("OCR failed for box (%s,%s,%s,%s): %s", x, y, w, h, e)
            box.update(text=result["char"], confidence=result["confidence"])
            results.append(result)
        if boxes and not successful_calls:
            raise HTTPException(503, "OCR could not process any boxes. Saved annotations were kept.")
        pipeline.save_annotations(project_id, req.source_image, boxes)
        return {"results": results}


@annotation_router.post("/projects/{project_id}/recognize-grid", response_model=RecognizeGridResponse)
def recognize_grid(project_id: str, req: RecognizeGridRequest):
    """Suggest labels and source boxes for grid cells without saving them."""
    with _annotation_errors(project_id):
        image = pipeline.get_source_image(project_id, req.source_image)
        grid = detect_grid(image, corners=req.corners, rule_color=req.rule_color, row_layout=req.row_layout)
        boxes = []
        for row in grid.rows:
            occupied = [cell for cell in row.cells if cell.occupied]
            if not occupied:
                continue
            try:
                tokens = pipeline._ocr.recognize_aligned_line(row.original_image)
                if not tokens:
                    tokens = pipeline._ocr.recognize_aligned_line(row.image)
            except Exception as e:
                logger.exception("Grid OCR failed for project %s, row %d", project_id, row.index)
                raise HTTPException(503, "方格文字识别暂不可用，请重试") from e

            width = row.image.shape[1] / grid.columns
            bounds = [((cell.column - 1) * width, cell.column * width) for cell in occupied]
            labels = align_characters_to_cells(tokens, bounds)
            for cell, label in zip(occupied, labels, strict=True):
                x, y, w, h = cell.ink_bbox or cell.bbox
                recognized = label is not None and _is_chinese(label.char)
                boxes.append({
                    "x": x, "y": y, "w": w, "h": h,
                    "row": row.index, "column": cell.column,
                    "text": label.char if recognized else "",
                    "confidence": round(label.confidence, 3) if recognized else 0.0,
                })
        return {"rows": len(grid.rows), "columns": grid.columns, "boxes": boxes}


@annotation_router.put("/projects/{project_id}/characters")
async def update_character(project_id: str, update: CharacterUpdate):
    """Correct the selected sample and its original annotation together."""
    with _annotation_errors(project_id):
        pipeline.correct_character(project_id, update.char, update.corrected_char)
        return {"status": "ok", "message": f"Corrected '{update.char}' → '{update.corrected_char}'"}


@router.get("/projects/{project_id}/download")
async def download_font(project_id: str, revision: str | None = Query(None, pattern=r"^[0-9a-f]{32}$")):
    """Download the generated TTF font file."""
    try:
        project = pipeline.get_project(project_id)
        path = _generation_artifact_path(project, revision, "font_path", "personal.ttf")
        if path is None:
            raise HTTPException(404, "Font not yet generated")

        return FileResponse(
            path=path,
            media_type="font/ttf",
            filename=f"{project.name}.ttf",
            headers={"Cache-Control": "no-store"},
        )
    except KeyError:
        raise HTTPException(404, f"Project {project_id} not found")


@router.get("/projects/{project_id}/style-model")
async def download_style_model(project_id: str, revision: str | None = Query(None, pattern=r"^[0-9a-f]{32}$")):
    """Download the reusable personal style profile."""
    return _download_generation_json(project_id, revision, "style_model_path", "style.json")


@router.get("/projects/{project_id}/generation-report")
async def download_generation_report(project_id: str, revision: str | None = Query(None, pattern=r"^[0-9a-f]{32}$")):
    """Download glyph provenance and the measured output counts."""
    return _download_generation_json(project_id, revision, "generation_report_path", "generation-report.json")


@annotation_router.post("/projects/{project_id}/review-export", response_model=GenerationReport)
async def export_reviewed_font(project_id: str, req: ReviewExportRequest):
    """Publish a revised TTF from the user's current exclusion list."""
    with _annotation_errors(project_id):
        return await pipeline.export_reviewed_font(project_id, req.revision, req.excluded_chars)


def _generation_artifact_path(project, revision: str | None, attribute: str, filename: str):
    path = ((pipeline.fonts_dir / project.id / revision / filename)
            if revision else getattr(project, attribute))
    return Path(path) if path and Path(path).is_file() else None


def _download_generation_json(project_id: str, revision: str | None, attribute: str, filename: str):
    try:
        project = pipeline.get_project(project_id)
    except KeyError:
        raise HTTPException(404, f"Project {project_id} not found")
    path = _generation_artifact_path(project, revision, attribute, filename)
    if path is None:
        raise HTTPException(404, "Generation artifact is not available")
    return FileResponse(path=path, media_type="application/json", filename=filename,
                        headers={"Cache-Control": "no-store"})


@router.get("/projects/{project_id}/preview", response_class=HTMLResponse)
async def preview_font(project_id: str, text: str = Query("", description="Preview text")):
    """Get an HTML preview of the generated font."""
    try:
        project = pipeline.get_project(project_id)

        if not project.font_path or not Path(project.font_path).exists():
            raise HTTPException(404, "Font not yet generated")

        from core.font_builder import get_font_preview_html
        html = get_font_preview_html(
            project.font_path, text, font_url=f"/api/projects/{project_id}/download",
        )
        return HTMLResponse(content=html)

    except KeyError:
        raise HTTPException(404, f"Project {project_id} not found")


@router.delete("/projects/{project_id}")
async def delete_project(project_id: str):
    """Delete a project and its files."""
    try:
        project = pipeline.get_project(project_id)
        pipeline.ensure_editable(project_id)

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
    except AnnotationBusyError as e:
        raise HTTPException(409, str(e)) from e


router.include_router(annotation_router)
