"""
HanziGen font generation engine wrapper.

HanziGen uses a Latent Diffusion Model (VQ-VAE + U-Net + DDIM) for
Chinese font generation. Requires 4GB VRAM.

IMPORTANT: HanziGen requires per-font training. The workflow is:
1. Prepare paired dataset (handwriting images + reference font images)
2. Train VQ-VAE (100 epochs)
3. Train LDM (250 epochs)
4. Generate full character set
"""

from __future__ import annotations

import logging
import shutil
import sys
from pathlib import Path
from typing import Callable

import cv2
import numpy as np
import torch
from PIL import Image, ImageDraw, ImageFont

from .base import BaseFontEngine, GeneratedGlyph, GenerationParams

logger = logging.getLogger(__name__)

# Add HanziGen to path
HANZIGEN_DIR = Path(__file__).parent.parent.parent.parent / "HanziGen"
if HANZIGEN_DIR.exists():
    sys.path.insert(0, str(HANZIGEN_DIR))


class HanziGenEngine(BaseFontEngine):
    """HanziGen-based font generation engine."""

    def __init__(self, model_dir: str | Path | None = None, device: str = "cuda"):
        super().__init__(device)
        self.model_dir = Path(model_dir) if model_dir else HANZIGEN_DIR
        self._ldm = None
        self._vqvae_config = None
        self._ldm_config = None
        self._font_proc_config = None
        self._inference_config = None

    @property
    def name(self) -> str:
        return "hanzigen"

    @property
    def description(self) -> str:
        return "HanziGen - Latent Diffusion Model for Chinese font generation (Apache 2.0)"

    def load_model(self) -> None:
        """Load HanziGen model configs (actual model loaded per-project after training)."""
        logger.info("Loading HanziGen configs...")

        if not self.model_dir.exists():
            raise FileNotFoundError(
                f"HanziGen directory not found: {self.model_dir}\n"
                "Please clone: git clone https://github.com/wangwenho/HanziGen.git"
            )

        from configs.vqvae_config import VQVAEModelConfig
        from configs.ldm_config import LDMModelConfig, LDMInferenceConfig
        from configs.font_processing_config import FontProcessingConfig

        self._vqvae_config = VQVAEModelConfig()
        self._ldm_config = LDMModelConfig()
        self._inference_config = LDMInferenceConfig()
        self._font_proc_config = FontProcessingConfig()

        self._loaded = True
        logger.info("HanziGen configs loaded")

    def prepare_training_data(
        self,
        handwriting_images: dict[str, np.ndarray],
        output_dir: Path,
        reference_font_path: str | None = None,
        img_size: tuple[int, int] = (512, 512),
    ) -> tuple[Path, Path]:
        """
        Prepare paired training data from handwriting images.

        Creates two directories:
        - target/: handwriting character images (512x512)
        - reference/: standard font renderings of the same characters (512x512)

        Args:
            handwriting_images: dict mapping char -> grayscale image (from OCR)
            output_dir: Root directory for training data
            reference_font_path: Path to a reference TTF (e.g., SimSun.ttf).
                                 If None, tries to find a system font.
            img_size: Target image size

        Returns:
            (target_dir, reference_dir) paths
        """
        target_dir = output_dir / "target"
        ref_dir = output_dir / "reference"

        # Find reference font
        if reference_font_path is None:
            reference_font_path = self._find_system_font()

        if reference_font_path is None:
            raise FileNotFoundError(
                "No reference font found. Please provide a TTF font path."
            )

        # Training reuses output_dir; never leave removed characters in the dataset.
        for directory in (target_dir, ref_dir):
            if directory.exists():
                shutil.rmtree(directory)
            directory.mkdir(parents=True, exist_ok=True)

        for char, img in handwriting_images.items():
            code = ord(char)
            filename = f"{code:05X}.png"

            # Save handwriting image (target)
            target_img = self._resize_to_standard(img, img_size)
            Image.fromarray(target_img).save(target_dir / filename)

            # Render reference font image
            ref_img = self._render_char(char, reference_font_path, img_size)
            ref_img.save(ref_dir / filename)

        logger.info(f"Prepared {len(handwriting_images)} paired images in {output_dir}")
        return target_dir, ref_dir

    def train(
        self,
        target_dir: Path,
        reference_dir: Path,
        output_dir: Path,
        vqvae_epochs: int = 100,
        ldm_epochs: int = 250,
        batch_size: int = 8,
        progress_callback: Callable | None = None,
    ) -> Path:
        """
        Train HanziGen model on paired data.

        This is a long-running operation (typically 30-60 minutes on RTX 2080).

        Args:
            target_dir: Directory with target character images
            reference_dir: Directory with reference character images
            output_dir: Directory to save checkpoints
            vqvae_epochs: VQ-VAE training epochs
            ldm_epochs: LDM training epochs
            batch_size: Training batch size
            progress_callback: Called with (phase, epoch, total_epochs, loss)

        Returns:
            Path to the trained LDM checkpoint
        """
        if not self._loaded:
            self.load_model()

        from configs.vqvae_config import VQVAETrainingConfig
        from configs.ldm_config import LDMTrainingConfig

        device = torch.device(self.device)
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        # Phase 1: Train VQ-VAE
        logger.info("Phase 1: Training VQ-VAE...")
        vqvae_train_config = VQVAETrainingConfig()
        vqvae_train_config.num_epochs = vqvae_epochs
        vqvae_train_config.batch_size = batch_size
        vqvae_train_config.model_save_path = str(output_dir / "vqvae.pth")

        self._train_vqvae(
            target_dir=target_dir,
            reference_dir=reference_dir,
            config=self._vqvae_config,
            train_config=vqvae_train_config,
            device=device,
            progress_callback=progress_callback,
        )

        # Phase 2: Train LDM
        logger.info("Phase 2: Training LDM...")
        ldm_train_config = LDMTrainingConfig()
        ldm_train_config.num_epochs = ldm_epochs
        ldm_train_config.batch_size = batch_size
        ldm_train_config.pretrained_vqvae_path = str(output_dir / "vqvae.pth")
        ldm_train_config.model_save_path = str(output_dir / "ldm.pth")

        self._train_ldm(
            target_dir=target_dir,
            reference_dir=reference_dir,
            vqvae_config=self._vqvae_config,
            ldm_config=self._ldm_config,
            train_config=ldm_train_config,
            device=device,
            progress_callback=progress_callback,
        )

        checkpoint_path = output_dir / "ldm.pth"
        logger.info(f"Training complete. Checkpoint: {checkpoint_path}")
        return checkpoint_path

    def generate_batch(
        self,
        style: object,
        target_chars: list[str],
        params: GenerationParams | None = None,
        progress_callback: Callable | None = None,
        *,
        image_size: int = 512,
        sample_steps: int | None = None,
    ) -> list[GeneratedGlyph]:
        """
        Generate characters using a trained HanziGen model.

        Args:
            style: dict with checkpoint_path, reference_font_path and optional
                pre-rendered reference_images from the same reference font.
            target_chars: Characters to generate
            params: Generation parameters
            progress_callback: Called with (current, total)

        Returns:
            List of GeneratedGlyph
        """
        if not self._loaded:
            self.load_model()

        checkpoint_path = style["checkpoint_path"]
        reference_images = style.get("reference_images", {})
        ref_font_path = style.get("reference_font_path") or self._find_system_font()
        sample_steps = self._inference_config.sample_steps if sample_steps is None else sample_steps
        if not 1 <= sample_steps < self._ldm_config.time_steps:
            raise ValueError("Invalid number of HanziGen sampling steps")

        from models import LDM

        device = torch.device(self.device)
        ldm = LDM(
            vqvae_model_config=self._vqvae_config,
            ldm_model_config=self._ldm_config,
            device=device,
        )

        state_dict = torch.load(checkpoint_path, map_location=device, weights_only=True)
        ldm.load_state_dict(state_dict)
        ldm.eval()

        results = []
        total = len(target_chars)

        for i, char in enumerate(target_chars):
            ref_img = reference_images.get(char)
            if ref_img is None:
                if ref_font_path is None:
                    raise FileNotFoundError("No reference font found. Please provide a TTF font path.")
                ref_img = np.array(self._render_char(char, ref_font_path, (image_size, image_size)))

            # Generate
            generated = self._generate_single(ldm, ref_img, device, image_size, sample_steps)
            results.append(GeneratedGlyph(
                char=char,
                unicode_code=ord(char),
                image=generated,
            ))

            if progress_callback:
                progress_callback(i + 1, total)

        return results

    def extract_style(
        self, reference_images: dict[str, np.ndarray]
    ) -> dict:
        """Not used directly in HanziGen - use train() + generate_batch() instead."""
        raise NotImplementedError(
            "HanziGen requires training. Use train() then generate_batch()."
        )

    @torch.no_grad()
    def _generate_single(
        self, ldm, ref_img: np.ndarray, device: torch.device, image_size: int, sample_steps: int,
    ) -> np.ndarray:
        """Generate a single character image from reference."""
        from datasets.image_dataset import create_transform

        # Match the training dataset's grayscale and [-1, 1] normalization.
        reference = Image.fromarray(ref_img).convert("L").resize((image_size, image_size))
        ref_tensor = create_transform(normalize=True)(reference).unsqueeze(0).to(device)

        # Encode reference to latent
        ref_latent = ldm._encode_to_latent(ref_tensor)
        b, c, h, w = ref_latent.shape

        # Sample random noise
        latents = ldm._sample_random_latents(b, c, (h, w), device)

        # DDIM denoise
        latents = ldm._denoise_using_ddim(
            latents=latents,
            ref_latents=ref_latent,
            sample_steps=sample_steps,
        )

        # Decode
        generated = ldm._decode_from_latent(latents)

        # Convert to numpy
        img = generated.squeeze().cpu().numpy()
        img = ((img + 1) / 2 * 255).clip(0, 255).astype(np.uint8)
        return img

    def _train_vqvae(
        self, target_dir, reference_dir, config, train_config, device, progress_callback
    ):
        """Train VQ-VAE model."""
        from models.vqvae.vqvae import VQVAE
        from datasets.image_dataset import PairedGlyphImageDataset
        from torch.utils.data import DataLoader

        model = VQVAE(model_config=config, device=device).to(device)

        # Load dataset
        dataset = PairedGlyphImageDataset(target_dir, reference_dir)
        train_loader = DataLoader(
            dataset, batch_size=train_config.batch_size, shuffle=True
        )

        optimizer = torch.optim.Adam(model.parameters(), lr=train_config.learning_rate)

        model.train()
        for epoch in range(train_config.num_epochs):
            epoch_loss = 0
            for batch in train_loader:
                tgt = batch["tgt_img"].to(device)
                ref = batch["ref_img"].to(device)
                imgs = torch.cat([tgt, ref], dim=0)

                recon, quant_loss = model(imgs)
                recon_loss = torch.nn.functional.mse_loss(recon, imgs)
                loss = recon_loss + quant_loss

                optimizer.zero_grad()
                loss.backward()
                optimizer.step()
                epoch_loss += loss.item()

            avg_loss = epoch_loss / len(train_loader)
            if progress_callback:
                progress_callback("vqvae", epoch + 1, train_config.num_epochs, avg_loss)

            if (epoch + 1) % 10 == 0:
                logger.info(f"VQ-VAE Epoch {epoch+1}/{train_config.num_epochs}, Loss: {avg_loss:.4f}")

        # Save
        Path(train_config.model_save_path).parent.mkdir(parents=True, exist_ok=True)
        torch.save(model.state_dict(), train_config.model_save_path)
        logger.info(f"VQ-VAE saved to {train_config.model_save_path}")

    def _train_ldm(
        self, target_dir, reference_dir, vqvae_config, ldm_config,
        train_config, device, progress_callback
    ):
        """Train LDM model."""
        from models import LDM
        from datasets.image_dataset import PairedGlyphImageDataset
        from torch.utils.data import DataLoader

        ldm = LDM(
            vqvae_model_config=vqvae_config,
            ldm_model_config=ldm_config,
            device=device,
        )

        # Load pretrained VQ-VAE
        ldm._load_pretrained_vqvae_checkpoint(train_config.pretrained_vqvae_path)
        ldm._freeze_vqvae()

        # Load dataset
        dataset = PairedGlyphImageDataset(target_dir, reference_dir)
        train_loader = DataLoader(
            dataset, batch_size=train_config.batch_size, shuffle=True
        )

        optimizer = torch.optim.Adam(ldm.parameters(), lr=train_config.learning_rate)

        ldm.train()
        for epoch in range(train_config.num_epochs):
            epoch_loss = 0
            for batch in train_loader:
                tgt_imgs = batch["tgt_img"].to(device)
                ref_imgs = batch["ref_img"].to(device)

                batch_size = tgt_imgs.shape[0]
                t = ldm.scheduler.sample_timesteps(batch_size)

                tgt_latents = ldm._encode_to_latent(tgt_imgs)
                x_t, noise = ldm.scheduler.add_noise(tgt_latents, t)
                ref_latents = ldm._encode_to_latent(ref_imgs)

                noise_pred = ldm(x_t, ref_latents, t)
                loss = ldm.loss_fn(noise_pred, noise)

                optimizer.zero_grad()
                loss.backward()
                torch.nn.utils.clip_grad_norm_(ldm.parameters(), max_norm=1.0)
                optimizer.step()
                epoch_loss += loss.item()

            avg_loss = epoch_loss / len(train_loader)
            if progress_callback:
                progress_callback("ldm", epoch + 1, train_config.num_epochs, avg_loss)

            if (epoch + 1) % 10 == 0:
                logger.info(f"LDM Epoch {epoch+1}/{train_config.num_epochs}, Loss: {avg_loss:.4f}")

        # Save
        Path(train_config.model_save_path).parent.mkdir(parents=True, exist_ok=True)
        torch.save(ldm.state_dict(), train_config.model_save_path)
        logger.info(f"LDM saved to {train_config.model_save_path}")

    def _resize_to_standard(self, img: np.ndarray, size: tuple) -> np.ndarray:
        """Turn a zero-padded grayscale annotation into dark ink on white."""
        x, y, w, h = cv2.boundingRect(img)
        if w == 0 or h == 0:
            raise ValueError("The handwriting sample is blank")
        crop = img[y:y + h, x:x + w]
        _, ink = cv2.threshold(crop, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
        x, y, w, h = cv2.boundingRect(ink)
        if w == 0 or h == 0:
            raise ValueError("The handwriting sample is blank")

        scale = min(size[0] / w, size[1] / h) * 0.8
        new_w, new_h = max(1, int(w * scale)), max(1, int(h * scale))
        glyph = 255 - ink[y:y + h, x:x + w]
        resized = cv2.resize(glyph, (new_w, new_h), interpolation=cv2.INTER_AREA)

        canvas = np.full((size[1], size[0]), 255, dtype=np.uint8)
        x_off = (size[0] - new_w) // 2
        y_off = (size[1] - new_h) // 2
        canvas[y_off:y_off + new_h, x_off:x_off + new_w] = resized
        return canvas

    def _render_char(self, char: str, font_path: str, size: tuple) -> Image.Image:
        """Render a character using a TTF font."""
        image = Image.new("L", size, color=255)
        draw = ImageDraw.Draw(image)
        font_size = int(size[0] * 0.8)
        font = ImageFont.truetype(font_path, size=font_size)

        bbox = draw.textbbox((0, 0), char, font=font)
        w, h = bbox[2] - bbox[0], bbox[3] - bbox[1]
        x = (size[0] - w) / 2 - bbox[0]
        y = (size[1] - h) / 2 - bbox[1]
        draw.text((x, y), char, font=font, fill=0)
        return image

    def _find_system_font(self) -> str | None:
        """Find a Chinese system font for reference rendering."""
        import os
        candidates = [
            "C:/Windows/Fonts/simsun.ttc",    # 宋体
            "C:/Windows/Fonts/simhei.ttf",    # 黑体
            "C:/Windows/Fonts/msyh.ttc",      # 微软雅黑
            "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
            "/System/Library/Fonts/PingFang.ttc",
        ]
        for path in candidates:
            if os.path.exists(path):
                return path
        return None

    def unload(self) -> None:
        """Unload models to free GPU memory."""
        self._ldm = None
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        super().unload()
