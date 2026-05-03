"""
Pydantic models for API request/response schemas.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class ProjectCreate(BaseModel):
    """Request to create a new font project."""
    name: str = Field(..., min_length=1, max_length=100, description="Project name")


class ProjectResponse(BaseModel):
    """Project information."""
    id: str
    name: str
    status: str
    progress: float
    message: str
    uploaded_images: int
    uploaded_filenames: list[str] = []
    recognized_chars: int
    generated_chars: int
    font_ready: bool
    checkpoint_ready: bool = False


class UploadResponse(BaseModel):
    """Response after uploading an image."""
    filename: str
    characters_found: int
    unique_characters: int
    characters: list[dict]


class GenerateRequest(BaseModel):
    """Request to generate a font (triggers training + generation for HanziGen)."""
    mode: str = Field("preview", description="Generation mode: 'preview' (300 chars) or 'full' (6763 chars)")
    vqvae_epochs: int = Field(100, ge=10, le=500, description="VQ-VAE training epochs")
    ldm_epochs: int = Field(250, ge=50, le=1000, description="LDM training epochs")
    batch_size: int = Field(8, ge=1, le=32, description="Training batch size")
    reference_font_path: str | None = Field(None, description="Path to reference TTF font (auto-detected if None)")


class GenerateResponse(BaseModel):
    """Response after starting generation."""
    project_id: str
    status: str
    message: str


class CharacterUpdate(BaseModel):
    """Update a character's recognition result."""
    char: str = Field(..., min_length=1, max_length=1)
    corrected_char: str = Field(..., min_length=1, max_length=1)


class CharacterListResponse(BaseModel):
    """List of recognized characters."""
    total: int
    characters: list[dict]


class ErrorResponse(BaseModel):
    """Error response."""
    detail: str


class BBox(BaseModel):
    """A bounding box for character recognition."""
    x: int
    y: int
    w: int
    h: int


class RecognizeBatchRequest(BaseModel):
    """Request to recognize characters in specified bounding boxes."""
    source_image: str = Field(..., description="Source image filename")
    boxes: list[BBox] = Field(..., description="Bounding boxes to recognize")


class RecognizedBox(BaseModel):
    """A recognized character in a bounding box."""
    char: str = Field("", description="Recognized character (empty if failed)")
    confidence: float = Field(0.0, description="Recognition confidence")


class RecognizeBatchResponse(BaseModel):
    """Response from batch recognition."""
    results: list[RecognizedBox]


class DetectedTextBox(BaseModel):
    """A detected text region from OCR detection."""
    x: int
    y: int
    w: int
    h: int
    text: str = ""
    confidence: float = 0.0


class DetectTextResponse(BaseModel):
    """Response from text detection."""
    boxes: list[DetectedTextBox]
