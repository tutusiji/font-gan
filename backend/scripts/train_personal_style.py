"""Pretrain the shared glyph deformer on reviewed, authorized writer manifests."""

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.engines.personal import HandwritingRecord, train_shared_model
from evaluate_personal_style import load_writer
from style_eval_protocol import assert_disjoint_cohorts, checkpoint_sidecar, digest, manifest_records, read_target_labels, write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--writer-manifest", action="append", type=Path, required=True,
                        help="One manifest per training writer, separate from evaluation writers")
    parser.add_argument("--reference-font", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument("--support-size", type=int, default=8)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--writers-per-batch", type=int)
    parser.add_argument("--query-size", type=int, default=8)
    parser.add_argument("--episodes-per-writer", type=int, default=1)
    parser.add_argument("--exclude-held-out-file", type=Path,
                        help="Never train the shared model on these explicitly held-out Hanzi")
    args = parser.parse_args()
    writers = [load_writer(path) for path in args.writer_manifest]
    cohort = manifest_records(writers)
    assert_disjoint_cohorts(train=cohort)
    excluded = set(read_target_labels(args.exclude_held_out_file) or [])
    trained = sorted({char for writer in writers for char in writer.annotations if char not in excluded})

    records = (
        HandwritingRecord(writer.writer, char, raster)
        for writer in writers for char, raster in writer.records
        if char not in excluded
    )

    def log_progress(epoch, total, metrics):
        print(json.dumps({"epoch": epoch, "epochs": total, **metrics}, ensure_ascii=False), flush=True)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as directory:
        staging = Path(directory) / "shared.pt"
        report = train_shared_model(
            records, args.reference_font, staging, epochs=args.epochs,
            support_size=args.support_size, device=args.device, seed=args.seed,
            writers_per_batch=args.writers_per_batch, query_size=args.query_size,
            episodes_per_writer=args.episodes_per_writer, progress_callback=log_progress,
        )
        audit = {
            "version": 1, "checkpoint_sha256": digest(staging),
            "reference_sha256": digest(args.reference_font), "training_writers": cohort,
            "training_characters": trained, "excluded_target_characters": sorted(excluded),
        }
        metadata = checkpoint_sidecar(staging)
        write_json(metadata, audit)
        os.replace(staging, args.output)
        os.replace(metadata, checkpoint_sidecar(args.output))
    print(json.dumps({"checkpoint": str(args.output), "split_provenance": str(checkpoint_sidecar(args.output)),
                      **report}, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
