"""Generate new glyphs and a TTF from an exported personal profile without manuscript photos."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from fontTools.ttLib import TTFont

from core.data.charsets import get_full_charset, get_preview_charset
from core.font_builder import build_ttf_from_images
from core.inference_workflow import (
    PersonalInferenceConfig, create_inference_engine, report_glyph, summarize_inference,
)
from core.ocr import _is_chinese


def run(args):
    text = args.target_text if args.target_text is not None else args.target_file.read_text(encoding="utf-8-sig")
    targets = tuple(dict.fromkeys(char for char in text if not char.isspace()))
    if not targets or len(targets) > 10000 or not all(_is_chinese(char) for char in targets):
        raise ValueError("Provide between 1 and 10,000 distinct Hanzi")
    if args.output.exists():
        raise FileExistsError(f"Use a new output directory: {args.output}")

    config = PersonalInferenceConfig.from_environment(reference_font=args.reference_font).with_overrides(
        shared_checkpoint=args.shared_checkpoint,
        dictionary_path=args.component_dictionary,
        component_strength=args.component_strength,
        deformation_strength=args.deformation_strength,
        max_style_references=args.max_style_references,
        geometry_mode=args.geometry_mode,
        device=args.device,
    )
    engine = create_inference_engine(config=config)
    style = engine.load_style(args.profile)
    results = engine.infer(style, targets)
    glyph_images = {item.char: item.glyph.image for item in results if item.glyph is not None}
    if not glyph_images:
        raise ValueError("The selected reference font could not produce any requested glyph")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as temporary:
        staging = Path(temporary) / "output"
        staging.mkdir()
        ttf = staging / "personal-inferred.ttf"
        build_ttf_from_images(glyph_images, ttf, "PersonalInference", "Personal Inferred")
        with TTFont(ttf) as font:
            cmap = font.getBestCmap()
            included = {chr(code) for code, name in cmap.items()
                        if font["glyf"][name].numberOfContours != 0}
        glyphs = [report_glyph(item.char, False, item.char in included, item) for item in results]
        metadata = summarize_inference(
            engine, style, targets, glyphs,
            suggestion_candidates=(get_preview_charset(300) + get_full_charset())
            if style.component_strength > 0 else (),
        )
        report = {
            "requested_chars": "".join(targets), "coverage_count": len(included),
            "missing_count": len(targets) - len(included),
            "style_score": None, "inference": metadata, "glyphs": glyphs,
        }
        (staging / "generation-report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
        )
        os.replace(staging, args.output)
    print(json.dumps({"font": str(args.output / ttf.name), "coverage_count": len(included),
                      "missing_count": report["missing_count"],
                      "methods": metadata["methods"]}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", required=True, type=Path)
    parser.add_argument("--reference-font", required=True, type=Path)
    parser.add_argument("--shared-checkpoint", type=Path)
    parser.add_argument("--component-dictionary", type=Path)
    parser.add_argument("--component-strength", type=float)
    parser.add_argument("--deformation-strength", type=float)
    parser.add_argument("--max-style-references", type=int)
    parser.add_argument("--geometry-mode", choices=("robust", "calibrated"))
    parser.add_argument("--device")
    parser.add_argument("--output", required=True, type=Path)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--target-text")
    target.add_argument("--target-file", type=Path)
    run(parser.parse_args())
