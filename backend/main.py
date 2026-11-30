"""
Handwriting Font Generation Web Service

FastAPI application that provides:
- Image upload and OCR processing
- Personal style extraction and reference-conditioned glyph generation
- TTF font output and preview
"""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from config import STORAGE_DIR, CORS_ORIGINS, HOST, PORT
from api.routes import router, set_pipeline
from core.pipeline import FontPipeline

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan: initialize pipeline on startup."""
    logger.info("Initializing Font Generation Pipeline...")
    pipeline = FontPipeline(storage_dir=STORAGE_DIR)
    set_pipeline(pipeline)
    logger.info("Pipeline ready")
    yield
    logger.info("Shutting down...")


app = FastAPI(
    title="Handwriting Font Generator",
    description="Generate Chinese handwriting fonts from uploaded photos",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# API routes
app.include_router(router)

# Serve generated fonts as static files
fonts_dir = STORAGE_DIR / "fonts"
fonts_dir.mkdir(parents=True, exist_ok=True)
app.mount("/static/fonts", StaticFiles(directory=str(fonts_dir)), name="fonts")


@app.get("/")
async def root():
    return {
        "service": "Handwriting Font Generator",
        "version": "1.0.0",
        "docs": "/docs",
    }


@app.get("/health")
async def health():
    return {"status": "ok"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host=HOST, port=PORT, reload=True)
