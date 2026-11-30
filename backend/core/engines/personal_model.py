"""Bounded deformation models for the personal handwriting engine."""

import torch
from torch import nn
from torch.nn import functional as F

from .personal_raster import SIZE

EMBEDDING_SIZE = 24
KEY_SIZE = 12
VALUE_SIZE = 20
PATCHES = 16
MEMORY_SIZE = KEY_SIZE + VALUE_SIZE + 1


class BoundedDeformation(nn.Module):
    """Move the source outline locally and adjust its contours near existing ink."""

    def __init__(self, style_channels):
        super().__init__()
        self.deformer = nn.Sequential(
            nn.Conv2d(1 + style_channels, 24, 3, padding=1), nn.SiLU(),
            nn.Conv2d(24, 24, 3, padding=1), nn.SiLU(), nn.Conv2d(24, 3, 3, padding=1),
        )
        nn.init.zeros_(self.deformer[-1].weight)
        nn.init.zeros_(self.deformer[-1].bias)
        axis = torch.linspace(-1, 1, SIZE)
        y, x = torch.meshgrid(axis, axis, indexing="ij")
        self.register_buffer("grid", torch.stack((x, y), dim=-1).unsqueeze(0), persistent=False)

    def deform(self, content, pooled, style):
        field = self.deformer(torch.cat((pooled, style), dim=1)).tanh()
        field = F.interpolate(field, size=(SIZE, SIZE), mode="bilinear", align_corners=False)
        displacement = field[:, :2].permute(0, 2, 3, 1) * (8 / (SIZE - 1))
        warped = F.grid_sample(content, self.grid + displacement, padding_mode="border", align_corners=True)
        contour_band = (1 - warped.abs() / 4).clamp(min=0)
        logits = 3 * (warped + (1.5 * field[:, 2:] * contour_band))
        return logits, field


class GlobalStyleModel(BoundedDeformation):
    """The version 1 model, retained for reading existing style checkpoints."""

    def __init__(self):
        super().__init__(EMBEDDING_SIZE)
        self.encoder = nn.Sequential(
            nn.Conv2d(2, 16, 5, stride=2, padding=2), nn.SiLU(),
            nn.Conv2d(16, 24, 3, stride=2, padding=1), nn.SiLU(),
            nn.Conv2d(24, 32, 3, stride=2, padding=1), nn.SiLU(),
            nn.AdaptiveAvgPool2d(2), nn.Flatten(), nn.Linear(128, EMBEDDING_SIZE),
        )

    def embed(self, support):
        return self.encoder(support).mean(dim=0, keepdim=True)

    def forward(self, content, embedding):
        size = (SIZE // 8, SIZE // 8)
        pooled = F.adaptive_avg_pool2d(content / 12, size)
        style = embedding[:, :, None, None].expand(content.size(0), -1, *size)
        return self.deform(content, pooled, style)


def _encoder(inputs, outputs):
    return nn.Sequential(
        nn.Conv2d(inputs, 12, 5, stride=2, padding=2), nn.SiLU(),
        nn.Conv2d(12, 20, 3, stride=2, padding=1), nn.SiLU(),
        nn.Conv2d(20, outputs, 3, stride=2, padding=1),
    )


class SharedStyleModel(BoundedDeformation):
    """Retrieve locally matching style evidence from multiple reference glyph pairs."""

    def __init__(self):
        super().__init__(2 * VALUE_SIZE)
        self.content_encoder = _encoder(1, KEY_SIZE)
        self.style_encoder = _encoder(3, VALUE_SIZE)

    def encode_support(self, support):
        reference, written = support[:, :1], support[:, 1:]
        key = F.adaptive_avg_pool2d(self.content_encoder(reference), (4, 4)).flatten(2).transpose(1, 2)
        paired = torch.cat((reference, written, written - reference), dim=1)
        value = F.adaptive_avg_pool2d(self.style_encoder(paired), (4, 4)).flatten(2).transpose(1, 2)
        ink = F.adaptive_avg_pool2d(reference, (4, 4)).flatten(2).transpose(1, 2)
        return torch.cat((key, value, (ink > .005).to(support.dtype)), dim=-1)

    @staticmethod
    def writer_style(memory):
        _, values, used = memory.split((KEY_SIZE, VALUE_SIZE, 1), dim=-1)
        return (values * used).sum(dim=1) / used.sum(dim=1).clamp(min=1)

    def forward(self, content, memory):
        size = (SIZE // 8, SIZE // 8)
        pooled, style = self.condition(content, memory, size)
        return self.deform(content, pooled, style)

    def condition(self, content, memory, size):
        pooled = F.adaptive_avg_pool2d(content / 12, size)
        query = self.content_encoder((content > 0).to(content.dtype))
        query = F.adaptive_avg_pool2d(query, size).flatten(2).transpose(1, 2)
        keys, values, used = memory.split((KEY_SIZE, VALUE_SIZE, 1), dim=-1)
        similarity = F.normalize(query, dim=-1) @ F.normalize(keys, dim=-1).transpose(1, 2)
        weights = (8 * similarity).masked_fill(used.transpose(1, 2) == 0, -1e4).softmax(dim=-1)
        local = (weights @ values).transpose(1, 2).reshape(content.size(0), VALUE_SIZE, *size)
        global_style = self.writer_style(memory)[:, :, None, None].expand(-1, -1, *size)
        return pooled, torch.cat((local, global_style), dim=1)


class RasterConditionedStyleModel(SharedStyleModel):
    """Apply a coarse coherent deformation with a small contour adjustment."""

    def __init__(self):
        super().__init__()
        bands = torch.linspace(-.75, .75, 4)
        y, x = torch.meshgrid(bands, bands, indexing="ij")
        self.register_buffer("patch_locations", torch.stack((x, y), dim=-1).reshape(1, PATCHES, 2),
                             persistent=False)

    def encode_support(self, support):
        tokens = super().encode_support(support)
        reference, writing = support[:, :1], support[:, 1:]
        dx = _band_centroid_shift(reference, writing)[:, :, None].expand(-1, -1, 4)
        dy = _band_centroid_shift(reference.transpose(-1, -2), writing.transpose(-1, -2))
        dy = dy[:, None, :].expand(-1, 4, -1)
        bends = torch.stack((dx, dy), dim=-1).flatten(1, 2)
        coordinates = self.patch_locations.expand(support.size(0), -1, -1)
        return torch.cat((tokens[..., :KEY_SIZE - 2], coordinates,
                          tokens[..., KEY_SIZE:-3], bends, tokens[..., -1:]), dim=-1)

    def forward(self, content, memory, *, strength=1.0):
        size = SIZE // 16
        pooled, style = self.condition(content, memory, (size, size))
        learned = self.deformer(torch.cat((pooled, style), dim=1))
        # Give the deformer observable writer evidence before it learns a useful
        # latent space. Remove each sample's translation and linear slant first.
        # The learned field can reinforce, refine, or cancel these local shifts.
        geometric = self._writer_bends(memory, size)
        coarse = torch.cat((learned[:, :2] - geometric, learned[:, 2:]), dim=1).tanh()
        field = F.interpolate(coarse, size=(SIZE, SIZE), mode="bilinear", align_corners=False) * strength
        # Bound the norm of (dx, dy) to 2.5 pixels. A coarse field also limits
        # neighboring movements, keeping thin glyph strokes connected in most cases.
        displacement = field[:, :2].permute(0, 2, 3, 1) * (5 / (2 ** .5 * (SIZE - 1)))
        warped = F.grid_sample(content, self.grid + displacement, padding_mode="border", align_corners=True)
        contour_band = (1 - warped.abs() / 1.5).clamp(min=0)
        return 3 * (warped + .6 * field[:, 2:] * contour_band), coarse

    @staticmethod
    def _writer_bends(memory, size):
        offsets = memory[..., -3:-1]
        locations = memory[..., KEY_SIZE - 2:KEY_SIZE]
        used = memory[..., -1:]
        axis = torch.linspace(-1 + 1 / size, 1 - 1 / size, size, device=memory.device)
        # Query each axis independently: horizontal bends vary by y and vertical
        # bends by x, so sparse reference glyphs still offer transferable evidence.
        distance = axis[None, :, None, None] - locations.flip(-1)[:, None]
        weights = torch.exp(-10 * distance.square()) * used[:, None]
        average = (weights * offsets[:, None]).sum(dim=2) / weights.sum(dim=2).clamp(min=1e-6)
        dx = average[..., 0, None].expand(-1, -1, size)
        dy = average[:, None, :, 1].expand(-1, size, -1)
        return .55 * torch.stack((dx, dy), dim=1)


class PersonalGlyphGenerator(nn.Module):
    """Cross-attend to writer memory and decode unrestricted residual ink logits."""

    MODEL_DIM = 48

    def __init__(self):
        super().__init__()
        self.content_encoder = _encoder(1, KEY_SIZE)
        self.style_encoder = _encoder(3, VALUE_SIZE)
        self.query_projection = nn.Conv2d(KEY_SIZE, self.MODEL_DIM, 1)
        self.memory_projection = nn.Linear(MEMORY_SIZE, self.MODEL_DIM)
        self.cross_attention = nn.MultiheadAttention(self.MODEL_DIM, 4, batch_first=True)
        self.decoder_input = nn.Sequential(
            nn.Conv2d(2 * self.MODEL_DIM + 1, 64, 3, padding=1), nn.SiLU(),
            nn.Conv2d(64, 64, 3, padding=1), nn.SiLU(),
        )
        self.decoder_32 = _decoder_block(64, 48)
        self.decoder_64 = _decoder_block(48, 32)
        self.decoder_128 = _decoder_block(32, 24)
        self.residual_head = nn.Conv2d(24, 3, 3, padding=1)
        nn.init.zeros_(self.residual_head.weight)
        nn.init.zeros_(self.residual_head.bias)

    def encode_support(self, support):
        reference, written = support[:, :1], support[:, 1:]
        key = F.adaptive_avg_pool2d(self.content_encoder(reference), (4, 4)).flatten(2).transpose(1, 2)
        paired = torch.cat((reference, written, written - reference), dim=1)
        value = F.adaptive_avg_pool2d(self.style_encoder(paired), (4, 4)).flatten(2).transpose(1, 2)
        ink = F.adaptive_avg_pool2d(reference, (4, 4)).flatten(2).transpose(1, 2)
        return torch.cat((key, value, (ink > .005).to(support.dtype)), dim=-1)

    def forward(self, content, memory, *, strength=1.0):
        """Add a learnable full-canvas residual to the analytical signed-distance logits."""
        size = (SIZE // 8, SIZE // 8)
        query = self.content_encoder((content > 0).to(content.dtype))
        query = F.adaptive_avg_pool2d(query, size)
        query = self.query_projection(query)
        batch, channels, height, width = query.shape
        query_tokens = query.flatten(2).transpose(1, 2)
        memory_tokens = self.memory_projection(memory)
        padding_mask = memory[..., -1] <= 0
        attended, _ = self.cross_attention(
            query_tokens, memory_tokens, memory_tokens,
            key_padding_mask=padding_mask, need_weights=False,
        )
        attended = attended.transpose(1, 2).reshape(batch, channels, height, width)
        coarse_content = F.adaptive_avg_pool2d(content / 12, size)
        features = self.decoder_input(torch.cat((query, attended, coarse_content), dim=1))
        features = self.decoder_32(F.interpolate(features, scale_factor=2, mode="bilinear", align_corners=False))
        features = self.decoder_64(F.interpolate(features, scale_factor=2, mode="bilinear", align_corners=False))
        features = self.decoder_128(F.interpolate(features, scale_factor=2, mode="bilinear", align_corners=False))
        residual = self.residual_head(features)
        return 3 * content + strength * residual[:, :1], residual


def _decoder_block(inputs, outputs):
    return nn.Sequential(
        nn.Conv2d(inputs, outputs, 3, padding=1), nn.SiLU(),
        nn.Conv2d(outputs, outputs, 3, padding=1), nn.SiLU(),
    )


def _band_centroid_shift(reference, writing):
    """Estimate horizontal centroid shifts in four bands, excluding affine change."""
    size = reference.size(-1)
    grid = torch.arange(size, device=reference.device, dtype=reference.dtype)

    def centroid(image):
        ink = F.adaptive_avg_pool2d(image, (4, size)).squeeze(1)
        mass = ink.sum(dim=-1)
        return (ink * grid).sum(dim=-1) / mass.clamp(min=1e-6), mass

    base, base_ink = centroid(reference)
    written, written_ink = centroid(writing)
    valid = (base_ink >= 1) & (written_ink >= 1)
    weights = valid / valid.sum(dim=1, keepdim=True).clamp(min=1)
    position = torch.arange(4, device=reference.device, dtype=reference.dtype)
    centered = position - (position * weights).sum(dim=1, keepdim=True)
    shift = written - base
    mean = (shift * weights).sum(dim=1, keepdim=True)
    slope = (shift * centered * weights).sum(dim=1, keepdim=True)
    slope = slope / (centered.square() * weights).sum(dim=1, keepdim=True).clamp(min=1e-6)
    bend = shift - mean - slope * centered
    return valid * (bend / 2).clamp(-1, 1) * (valid.sum(dim=1, keepdim=True) >= 3)
