"""Per-source annotations and transactional rebuilding of training samples."""

import copy
import json
import logging
import math
import os
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path, PureWindowsPath

import cv2
import numpy as np

from .ocr import CharacterInfo
from .preprocessor import normalize_glyph

logger = logging.getLogger(__name__)


class AnnotationBusyError(RuntimeError):
    """The project's samples are currently in use by another operation."""


def validate_filename(filename: str):
    """Uploaded sources must be simple filenames, including on Windows."""
    if (not isinstance(filename, str) or not filename or filename.endswith((".", " "))
            or any(c in '<>:"/\\|?*' or ord(c) < 32 for c in filename)
            or PureWindowsPath(filename).is_reserved()):
        raise ValueError("source_image must be an uploaded image filename")


def is_annotation_character(text: str) -> bool:
    return len(text) == 1 and not text.isspace() and not 0xD800 <= ord(text) <= 0xDFFF


def write_image(path: Path, image: np.ndarray):
    """Use Python filesystem IO so OpenCV does not reinterpret Unicode paths."""
    success, encoded = cv2.imencode(path.suffix, image)
    if not success:
        raise OSError(f"Failed to encode image '{path.name}'")
    path.write_bytes(encoded.tobytes())


def _replace_directory(source: Path, destination: Path):
    """Retry transient Windows sharing errors while publishing a staged directory."""
    for delay in (0.025, 0.05, 0.1, 0.2, None):
        try:
            os.replace(source, destination)
        except PermissionError as error:
            if delay is None or getattr(error, "winerror", None) not in {5, 32, 33}:
                raise
            time.sleep(delay)
        else:
            return


def validate_boxes(boxes: list[dict], image_shape: tuple) -> list[dict]:
    """Validate the entire annotation before cropping or changing any state."""
    if not isinstance(boxes, list):
        raise ValueError("boxes must be an array")
    height, width = image_shape[:2]
    validated = []
    for index, box in enumerate(boxes):
        if not isinstance(box, dict):
            raise ValueError(f"Box {index}: expected an object")
        coordinates = [box.get(key) for key in ("x", "y", "w", "h")]
        if any(type(value) is not int for value in coordinates):
            raise ValueError(f"Box {index}: coordinates must be integers")
        x, y, w, h = coordinates
        if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > width or y + h > height:
            raise ValueError(f"Box {index}: bounding box is outside the source image")
        text = box.get("text")
        if not isinstance(text, str) or (text and not is_annotation_character(text)):
            raise ValueError(f"Box {index}: text must be empty or one non-whitespace character")
        confidence = box.get("confidence")
        if (isinstance(confidence, bool) or not isinstance(confidence, (int, float))
                or not 0 <= confidence <= 1 or not math.isfinite(confidence)):
            raise ValueError(f"Box {index}: confidence must be a finite number between 0 and 1")
        validated.append(dict(zip(("x", "y", "w", "h"), coordinates),
                              text=text, confidence=float(confidence)))
    return validated


class AnnotationStore:
    """Keep full annotations separate from the project's deduplicated samples.

    Glyphs and their annotation manifest are staged in one directory. Only after
    the directory swap succeeds do we publish the new in-memory samples.
    """

    def __init__(self, uploads_dir: Path, glyphs_dir: Path):
        self.uploads_dir = uploads_dir
        self.glyphs_dir = glyphs_dir
        self._lock = threading.RLock()

    @staticmethod
    def ensure_editable(project):
        if project.status == "processing":
            raise AnnotationBusyError("Project is processing; annotations cannot be edited")

    def source_path(self, project, source_image: str) -> Path:
        validate_filename(source_image)
        if source_image not in project.uploaded_images:
            raise FileNotFoundError(f"Source image '{source_image}' is not uploaded to this project")
        uploads_root = self.uploads_dir.resolve()
        project_root = (self.uploads_dir / project.id).resolve()
        image_path = (project_root / source_image).resolve()
        if not project_root.is_relative_to(uploads_root) or not image_path.is_relative_to(project_root):
            raise ValueError("Source image must be inside the project's uploads directory")
        if not image_path.is_file():
            raise FileNotFoundError(f"Source image '{source_image}' not found")
        return image_path

    def source_image(self, project, source_image: str):
        path = self.source_path(project, source_image)
        encoded = np.frombuffer(path.read_bytes(), dtype=np.uint8)
        image = cv2.imdecode(encoded, cv2.IMREAD_COLOR) if encoded.size else None
        if image is None:
            raise ValueError(f"Failed to read source image '{source_image}'")
        return image

    def _snapshot(self, project) -> dict[str, list[dict]]:
        if project.annotations is not None:
            return copy.deepcopy(project.annotations)
        manifest = self.glyphs_dir / project.id / "annotations.json"
        if manifest.exists():
            with manifest.open(encoding="utf-8") as file:
                annotations = json.load(file)
            if not isinstance(annotations, dict):
                raise ValueError("Invalid annotation manifest")
            return annotations

        # Projects created before annotation support only retain unique samples.
        # Bootstrap those known boxes without inventing lost duplicate boxes.
        annotations = {}
        for info in project.recognized_chars.values():
            if info.source_image in project.uploaded_images and info.bbox is not None:
                x, y, w, h = (int(value) for value in info.bbox)
                annotations.setdefault(info.source_image, []).append({
                    "x": x, "y": y, "w": w, "h": h,
                    "text": info.char, "confidence": float(info.confidence),
                })
        return annotations

    def read(self, project, source_image: str) -> dict:
        with self._lock:
            self.source_path(project, source_image)
            boxes = self._snapshot(project).get(source_image, [])
            return {
                "source_image": source_image,
                "boxes": boxes,
                "recognized_chars": len(project.recognized_chars),
            }

    def style_samples(self, project):
        """Keep repeated instances as evidence for a writer's style."""
        with self._lock:
            samples = {char: info for char, info in project.recognized_chars.items()}
            records = [(char, info.image) for char, info in samples.items()]
            seen = {(info.source_image, info.bbox, char) for char, info in samples.items()}
            for filename, boxes in self._snapshot(project).items():
                extra = []
                for box in boxes:
                    char = box["text"]
                    bbox = tuple(box[key] for key in ("x", "y", "w", "h"))
                    identity = (filename, bbox, char)
                    if char in samples and identity not in seen:
                        seen.add(identity)
                        extra.append((char, bbox))
                if extra:
                    image = self.source_image(project, filename)
                    for char, (x, y, w, h) in extra:
                        crop = image[y:y + h, x:x + w]
                        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
                        records.append((char, normalize_glyph(gray)))
            return records

    def replace(self, project, source_image: str, boxes: list[dict],
                allow_processing: bool = False, source_replaced: bool = False) -> dict:
        with self._lock:
            if not allow_processing:
                self.ensure_editable(project)
            image = self.source_image(project, source_image)
            validated = validate_boxes(boxes, image.shape)
            annotations = self._snapshot(project)
            previous = annotations.get(source_image, [])
            annotations[source_image] = validated
            samples = {}
            # Uploaded image order, then stored box order, defines sample priority.
            for filename in dict.fromkeys(project.uploaded_images):
                if filename not in annotations:
                    continue
                original = image if filename == source_image else self.source_image(project, filename)
                source_boxes = validate_boxes(annotations[filename], original.shape)
                annotations[filename] = source_boxes
                for box in source_boxes:
                    text = box["text"]
                    if not text or text in samples:
                        continue
                    x, y, w, h = (box[key] for key in ("x", "y", "w", "h"))
                    crop = original[y:y + h, x:x + w]
                    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
                    normalized = normalize_glyph(gray)
                    samples[text] = CharacterInfo(
                        char=text, unicode_code=ord(text), image=normalized,
                        confidence=box["confidence"], source_image=filename,
                        bbox=(x, y, w, h),
                    )

            samples_changed = samples.keys() != project.recognized_chars.keys() or any(
                not np.array_equal(info.image, project.recognized_chars[char].image)
                for char, info in samples.items()
            )
            if getattr(project, "generation", None) is not None:
                def labeled(boxes):
                    return {(b["text"], b["x"], b["y"], b["w"], b["h"])
                            for b in boxes if b["text"]}

                samples_changed |= labeled(previous) != labeled(validated)
                samples_changed |= source_replaced and bool(labeled(previous))
            self._commit(project.id, annotations, samples)
            project.annotations = annotations
            project.recognized_chars = samples
            if samples_changed:
                project.invalidate_training_results()
            return {
                "source_image": source_image,
                "boxes": copy.deepcopy(validated),
                "recognized_chars": len(samples),
            }

    def correct(self, project, char: str, corrected_char: str):
        """Correct the selected sample's source box, preserving all other boxes."""
        with self._lock:
            self.ensure_editable(project)
            if not isinstance(corrected_char, str) or not is_annotation_character(corrected_char):
                raise ValueError("corrected_char must be one non-whitespace character")
            if char not in project.recognized_chars:
                raise FileNotFoundError(f"Character '{char}' not found")
            info = project.recognized_chars[char]
            annotations = self._snapshot(project)
            boxes = annotations.get(info.source_image, [])
            for box in boxes:
                bbox = tuple(box[key] for key in ("x", "y", "w", "h"))
                if box["text"] == char and bbox == tuple(info.bbox):
                    box["text"] = corrected_char
                    return self.replace(project, info.source_image, boxes)
            raise ValueError("The character's source annotation was not found")

    def _commit(self, project_id: str, annotations: dict, samples: dict):
        target = self.glyphs_dir / project_id
        stage = Path(tempfile.mkdtemp(prefix=f".{project_id}-stage-", dir=self.glyphs_dir))
        backup = self.glyphs_dir / f".{project_id}-backup-{uuid.uuid4().hex}"
        moved_old = False
        try:
            if target.exists():
                shutil.copytree(target, stage, dirs_exist_ok=True)
            for glyph in stage.glob("U+*.png"):
                glyph.unlink()
            for char, info in samples.items():
                write_image(stage / f"U+{ord(char):04X}.png", info.image)
            with (stage / "annotations.json").open("w", encoding="utf-8") as file:
                json.dump(annotations, file, ensure_ascii=True)
                file.flush()
                os.fsync(file.fileno())
            if target.exists():
                _replace_directory(target, backup)
                moved_old = True
            try:
                _replace_directory(stage, target)
            except Exception:
                if moved_old:
                    _replace_directory(backup, target)
                raise
        finally:
            shutil.rmtree(stage, ignore_errors=True)
        # Cleanup failure does not turn a successful commit into a failed save.
        if moved_old:
            try:
                shutil.rmtree(backup)
            except OSError:
                logger.warning("Could not remove annotation backup %s", backup, exc_info=True)
