"""
Pydantic models for API request/response schemas.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator


class ProjectCreate(BaseModel):
    """Request to create a new font project."""
    name: str = Field(..., min_length=1, max_length=100, description="Project name")


class ComponentReference(BaseModel):
    component: str
    role: str


class ComponentEvidence(ComponentReference):
    evidence: int
    reference_chars: list[str] = Field(default_factory=list)


class GlyphInference(BaseModel):
    method: Literal["analytical", "learned", "component"] | None
    matched_components: list[ComponentEvidence] = Field(default_factory=list)
    layout_components: int = 0
    eligible_components: int = 0
    applied_components: int = 0
    evidence_status: Literal["unverified", "local_reference", "prior_compensation", "unavailable"] = "unverified"
    fallback: Literal["none", "partial_reference", "no_reference", "shape_guard",
                      "no_effect", "unsupported_template", "empty_candidate", "unexportable_outline"]


class SampleSuggestion(BaseModel):
    char: str
    components: list[ComponentReference]


class QualityAssessment(BaseModel):
    assessment_status: Literal["not_assessed", "insufficient_data", "estimated"]
    metric: str
    shape_iou_mean: float | None = Field(None, ge=0, le=1)
    shape_iou_ci95: list[float] | None = None
    style_fidelity_score: float | None = None
    style_fidelity_status: Literal["not_calibrated"] = "not_calibrated"
    evidence_characters: int = Field(ge=0)
    support_characters: int = Field(ge=0)
    holdout_characters: int = Field(ge=0)
    initial_trial_point: int = Field(ge=1)
    trial_point_status: Literal["below", "at_or_above"]
    model_weight_adaptation: Literal["not_performed"]
    note: str | None = None


class InferenceReport(BaseModel):
    profile_version: int
    component_enabled: bool
    component_dictionary_sha256: str | None
    geometry_mode: Literal["robust", "calibrated"]
    deformation_strength: float
    component_strength: float
    methods: dict[Literal["analytical", "learned", "component"], int]
    sample_suggestions: list[SampleSuggestion] = Field(default_factory=list)
    model_manifest: dict = Field(default_factory=dict)
    quality_assessment: QualityAssessment | None = None
    compensation: dict = Field(default_factory=dict)


class GlyphProvenance(BaseModel):
    char: str
    source: Literal["original", "inferred", "missing"]
    status: Literal["exported", "needs_review", "missing", "excluded"]
    included: bool
    inference: GlyphInference | None = None


class GenerationReport(BaseModel):
    method: Literal["analytical", "learned"]
    target: Literal["preview", "gb2312", "custom"]
    revision: str
    base_revision: str | None = None
    samples: int
    unique_samples: int
    target_count: int
    traced_count: int
    inferred_count: int
    review_count: int
    missing_count: int
    excluded_count: int = 0
    coverage_count: int
    style_score: float | None
    status: Literal["unverified"]
    glyphs: list[GlyphProvenance]
    requested_chars: str
    elapsed_seconds: float
    inference: InferenceReport | None = None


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
    generation: GenerationReport | None = None


class UploadResponse(BaseModel):
    """Response after uploading an image."""
    filename: str
    characters_found: int
    unique_characters: int
    characters: list[dict]


class GenerateRequest(BaseModel):
    """Request a personal style preview or a GB2312 generation."""
    mode: Literal["preview", "full"] = "preview"
    target_text: str | None = Field(None, min_length=1, max_length=512)
    vqvae_epochs: int = Field(100, ge=10, le=500, description="VQ-VAE training epochs")
    ldm_epochs: int = Field(250, ge=50, le=1000, description="LDM training epochs")
    batch_size: int = Field(8, ge=1, le=32, description="Training batch size")
    reference_font_path: str | None = Field(None, description="Path to reference TTF font (auto-detected if None)")

    @field_validator("target_text")
    @classmethod
    def clean_target_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        from core.ocr import _is_chinese

        chars = "".join(dict.fromkeys(char for char in value if not char.isspace()))
        if not chars or not all(_is_chinese(char) for char in chars):
            raise ValueError("自选字表需要包含汉字，可用空格或换行分隔")
        return chars


class GenerateResponse(BaseModel):
    """Response after starting generation."""
    project_id: str
    status: str
    message: str


class ReviewExportRequest(BaseModel):
    """Publish the complete selection of excluded inferred glyphs in a new revision."""
    revision: str = Field(pattern=r"^[0-9a-f]{32}$")
    excluded_chars: str = Field(max_length=10000)


class CharacterUpdate(BaseModel):
    """Update a character's recognition result."""
    char: str = Field(..., min_length=1, max_length=1)
    corrected_char: str = Field(..., min_length=1, max_length=1)

    @field_validator("char", "corrected_char")
    @classmethod
    def non_whitespace_character(cls, value: str) -> str:
        if value.isspace():
            raise ValueError("Character must not be whitespace")
        return value


class CharacterListResponse(BaseModel):
    """List of recognized characters."""
    total: int
    characters: list[dict]


class ErrorResponse(BaseModel):
    """Error response."""
    detail: str


class BBox(BaseModel):
    """A bounding box for character recognition."""
    x: int = Field(..., strict=True, ge=0)
    y: int = Field(..., strict=True, ge=0)
    w: int = Field(..., strict=True, gt=0)
    h: int = Field(..., strict=True, gt=0)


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


class AnnotationBox(BBox):
    """One saved box, including duplicate or unrecognized characters."""
    text: str = Field(..., strict=True, max_length=1)
    confidence: float = Field(..., strict=True, ge=0, le=1, allow_inf_nan=False)

    @field_validator("text")
    @classmethod
    def single_character_or_empty(cls, value: str) -> str:
        if value.isspace():
            raise ValueError("text must be empty or one non-whitespace character")
        return value


class AnnotationSaveRequest(BaseModel):
    """Replace all annotations belonging to one uploaded image."""
    source_image: str
    boxes: list[AnnotationBox]


class AnnotationResponse(AnnotationSaveRequest):
    """Saved boxes and the project's total number of unique training samples."""
    recognized_chars: int


SourceCoordinate = Annotated[int, Field(strict=True, ge=0)]


class RecognizeGridRequest(BaseModel):
    """Locate occupied cells in a horizontal composition and suggest labels."""

    source_image: str
    corners: list[tuple[SourceCoordinate, SourceCoordinate]] | None = Field(
        None, min_length=4, max_length=4, description="Source image corners in TL, TR, BR, BL order",
    )
    rule_color: Literal["neutral", "red", "green"] = "neutral"
    row_layout: Literal["continuous", "guttered"] = "continuous"


class GridAnnotationBox(AnnotationBox):
    row: int = Field(ge=1)
    column: int = Field(ge=1)


class RecognizeGridResponse(BaseModel):
    """Unsaved annotation candidates in row order."""

    rows: int = Field(ge=1)
    columns: int = Field(ge=1)
    boxes: list[GridAnnotationBox]
