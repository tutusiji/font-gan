import os
from pathlib import Path

# Base paths
BASE_DIR = Path(__file__).parent
STORAGE_DIR = BASE_DIR / "storage"
UPLOADS_DIR = STORAGE_DIR / "uploads"
GLYPHS_DIR = STORAGE_DIR / "glyphs"
GENERATED_DIR = STORAGE_DIR / "generated"
FONTS_DIR = STORAGE_DIR / "storage" / "fonts"

# Ensure directories exist
for d in [UPLOADS_DIR, GLYPHS_DIR, GENERATED_DIR, FONTS_DIR]:
    d.mkdir(parents=True, exist_ok=True)

# Database
DATABASE_PATH = STORAGE_DIR / "fontgen.db"

# External model repos (relative to font-gen/)
PROJECT_ROOT = BASE_DIR.parent
HANZIGEN_DIR = PROJECT_ROOT / "hanzigen"
FONTDIFFUSER_DIR = PROJECT_ROOT / "fontdiffuser"

# PaddleOCR config
OCR_LANG = "ch"
OCR_USE_GPU = False  # PaddlePaddle CPU (与 PyTorch CUDA 存在冲突，OCR 用 CPU 足够)

# Image processing defaults
IMAGE_SIZE = 96  # Target size for glyph images (96x96)
BINARY_THRESHOLD = 128  # Binarization threshold (0-255)
CLAHE_CLIP_LIMIT = 2.0
CLAHE_TILE_GRID = (8, 8)

# Generation defaults
DEFAULT_ENGINE = "hanzigen"  # "hanzigen" or "fontdiffuser"
PREVIEW_CHAR_COUNT = 300  # Number of chars in preview mode
FULL_CHAR_COUNT = 6763  # GB2312 full charset
BATCH_SIZE = 32  # GPU batch size for generation
USE_MIXED_PRECISION = True

# Font output
FONT_EM_SIZE = 1000  # Font units per em
FONT_ASCENT = 880
FONT_DESCENT = -120

# Server
HOST = "0.0.0.0"
PORT = 8000
CORS_ORIGINS = ["http://localhost:5173", "http://localhost:3000"]
