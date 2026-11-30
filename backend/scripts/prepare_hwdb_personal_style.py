"""Convert official CASIA-HWDB 1.1 GNT writers into local research manifests."""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import random
import re
from struct import Struct
import tempfile

import numpy as np
from PIL import Image


DATASET_URL = "https://nlpr.ia.ac.cn/databases/handwriting/Offline_database.html"
CONDITIONS_URL = "https://nlpr.ia.ac.cn/databases/handwriting/Application_form.html"
GNT_HEADER = Struct("<I2sHH")
WRITER_FILENAME = re.compile(r"(\d+)-[a-z]\.gnt", re.IGNORECASE)


def gb2312_level_one():
    """The 3,755 common Hanzi labels used by HWDB 1.1."""
    for first in range(0xB0, 0xD8):
        for second in range(0xA1, 0xFF):
            try:
                yield bytes((first, second)).decode("gb2312")
            except UnicodeDecodeError:
                continue


def read_selected(path: Path, labels: set[str]) -> dict[str, np.ndarray]:
    samples = {}
    with path.open("rb") as stream:
        while header := stream.read(GNT_HEADER.size):
            if len(header) != GNT_HEADER.size:
                raise ValueError(f"Truncated GNT header in {path.name}")
            record_bytes, encoded, width, height = GNT_HEADER.unpack(header)
            if not 0 < width <= 512 or not 0 < height <= 512:
                raise ValueError(f"Invalid GNT bitmap dimensions in {path.name}: {width} × {height}")
            if record_bytes != GNT_HEADER.size + width * height:
                raise ValueError(f"Invalid GNT record length in {path.name}: {record_bytes}")
            bitmap = stream.read(width * height)
            if len(bitmap) != width * height:
                raise ValueError(f"Truncated GNT bitmap in {path.name}")
            try:
                char = encoded.decode("gb2312")
            except UnicodeDecodeError:
                continue
            if char not in labels or char in samples:
                continue
            image = np.frombuffer(bitmap, dtype=np.uint8).reshape(height, width)
            if np.ptp(image) >= 8:
                samples[char] = image
    return samples


def writer_files(directory: Path, limit: int | None, seed: int):
    files = []
    for path in sorted(directory.glob("*.gnt")):
        match = WRITER_FILENAME.fullmatch(path.name)
        if not match:
            raise ValueError(f"Expected an official HWDB GNT filename: {path.name}")
        files.append((match[1], path))
    ids = {writer_id for writer_id, _ in files}
    if len(ids) != len(files):
        raise ValueError(f"Repeated writer identifiers in {directory}")
    if limit is not None:
        if len(files) < limit:
            raise ValueError(f"Found {len(files)} writers in {directory}, requested {limit}")
        files = random.Random(seed).sample(files, limit)
    return sorted(files)


def save_writer(writer_id: str, source: Path, labels: set[str], required: set[str], destination: Path):
    samples = read_selected(source, labels)
    missing = required.difference(samples)
    if missing:
        raise ValueError(f"{source.name} is missing selected evaluation labels: {''.join(sorted(missing))}")
    if len(samples) < 2:
        raise ValueError(f"{source.name} has too few selected labels")
    writer = f"casia-hwdb11-{writer_id}"
    # Preserve the original isolated glyph bitmap in each annotated atlas cell.
    cell_width = max(image.shape[1] for image in samples.values()) + 4
    cell_height = max(image.shape[0] for image in samples.values()) + 4
    columns = 16
    rows = (len(samples) + columns - 1) // columns
    atlas = Image.new("L", (columns * cell_width, rows * cell_height), 255)
    glyphs = []
    for index, (char, bitmap) in enumerate(sorted(samples.items())):
        x = index % columns * cell_width + 2
        y = index // columns * cell_height + 2
        height, width = bitmap.shape
        atlas.paste(Image.fromarray(bitmap), (x, y))
        glyphs.append({"char": char, "x": x, "y": y, "w": width, "h": height})
    filename = f"{writer}.png"
    at_path = destination / filename
    atlas.save(at_path)
    manifest = {
        "writer": writer,
        "sources": [{
            "filename": filename, "width": atlas.width, "height": atlas.height,
            "sha256": sha256(at_path.read_bytes()).hexdigest(), "url": DATASET_URL,
            "license": f"CASIA academic research terms ({CONDITIONS_URL})",
        }],
        "glyphs": glyphs,
        "original": {"gnt": source.name, "sha256": sha256(source.read_bytes()).hexdigest()},
    }
    (destination / f"{writer}.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    return {"writer": writer, "samples": len(glyphs), **manifest["original"]}


def prepare(args):
    all_labels = list(gb2312_level_one())
    if not 2 <= args.test_support_chars <= args.train_chars:
        raise ValueError("Require at least two test support characters from the training label pool")
    if args.holdout_count < 1 or args.train_chars + args.holdout_count > len(all_labels):
        raise ValueError("Training and globally held-out labels must fit inside GB2312 Level 1")
    if any(count is not None and count < 1 for count in (args.train_writers, args.test_writers)):
        raise ValueError("Writer limits must be positive")
    if args.output.exists():
        raise FileExistsError(f"Use a new output directory: {args.output}")
    random.Random(args.seed).shuffle(all_labels)
    train_labels = set(all_labels[:args.train_chars])
    prior_split_file = getattr(args, "existing_training_split", None)
    train = []
    if prior_split_file is not None:
        prior = json.loads(prior_split_file.read_text(encoding="utf-8"))
        prior_training = prior["splits"]["train"]
        if train_labels != set(prior["train_chars"]):
            raise ValueError("The prior training labels must match --seed and --train-chars")
    else:
        if args.train_gnt_dir is None:
            raise ValueError("Provide --train-gnt-dir or --existing-training-split")
        for directory in (args.train_gnt_dir, *args.additional_train_gnt_dir):
            train.extend(writer_files(directory, None, args.seed))
        if len({writer for writer, _ in train}) != len(train):
            raise ValueError("Repeated train writer identifiers across input directories")
        if args.train_writers is not None:
            if len(train) < args.train_writers:
                raise ValueError(f"Found {len(train)} train writers, requested {args.train_writers}")
            train = sorted(random.Random(args.seed).sample(train, args.train_writers))
        prior_training = []
    test = writer_files(args.test_gnt_dir, args.test_writers, args.seed)
    tuning_dirs = getattr(args, "tuning_gnt_dir", [])
    tuning = sorted(item for directory in tuning_dirs for item in writer_files(directory, None, args.seed))
    if len(train) + len(prior_training) < 2 or not test:
        raise ValueError("Need at least two train writers and one held-out test writer")
    selected_writers = [f"casia-hwdb11-{writer}" for writer, _ in (*train, *test, *tuning)]
    selected_writers.extend(record["writer"] for record in prior_training)
    if len(set(selected_writers)) != len(selected_writers):
        raise ValueError("Train, tuning and test writer identifiers must be disjoint")

    # The dataset has occasional missing/unusable glyphs. Hold out the same labels
    # for everyone by intersecting available labels before running any model.
    test_labels = set(all_labels)
    for _, path in (*test, *tuning):
        test_labels.intersection_update(read_selected(path, test_labels))
    support_labels = set([char for char in all_labels[:args.train_chars] if char in test_labels]
                         [:args.test_support_chars])
    avoid = set()
    for path in getattr(args, "avoid_holdout_file", []):
        avoid.update(json.loads(path.read_text(encoding="utf-8"))["held_out_chars"])
    target_labels = set([char for char in all_labels[args.train_chars:] if char in test_labels and char not in avoid]
                        [:args.holdout_count])
    if len(support_labels) != args.test_support_chars or len(target_labels) != args.holdout_count:
        raise ValueError("The test writers have too few shared labels for the requested support and holdout")

    report = {
        "dataset": "CASIA-HWDB 1.1", "source_url": DATASET_URL,
        "conditions_url": CONDITIONS_URL, "seed": args.seed,
        "test_label_selection": "Common available bitmap labels across tuning and test writers before "
                                "running models. "
                                "Use the first nonblank bitmap per label.",
        "train_chars": sorted(train_labels), "test_support_chars": sorted(support_labels),
        "held_out_chars": sorted(target_labels), "splits": {},
    }
    if prior_training:
        report["splits"]["train"] = prior_training
        report["existing_training_split_sha256"] = sha256(prior_split_file.read_bytes()).hexdigest()
    if avoid:
        report["previous_holdout_chars_excluded"] = sorted(avoid)
    source_manifests = dict.fromkeys(
        directory.parent / "sources.json"
        for directory in (args.train_gnt_dir, args.test_gnt_dir, *args.additional_train_gnt_dir, *tuning_dirs)
        if directory is not None
    )
    report["download_provenance"] = [
        json.loads(path.read_text(encoding="utf-8")) for path in source_manifests if path.is_file()
    ]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as temporary:
        staging = Path(temporary) / "manifests"
        for split, writers, labels, required in (
            ("train", train, train_labels, set()),
            ("tuning", tuning, support_labels | target_labels, target_labels),
            ("test", test, support_labels | target_labels, target_labels),
        ):
            if not writers:
                continue
            folder = staging / split
            folder.mkdir(parents=True)
            split_report = report["splits"][split] = []
            for writer_id, path in writers:
                result = save_writer(writer_id, path, labels, required, folder)
                if split != "train" and result["samples"] <= len(target_labels) + 1:
                    raise ValueError(f"{path.name} has fewer than two usable support labels")
                split_report.append(result)
                print(f"{split} {result['writer']}: {result['samples']} images", flush=True)
        (staging / "split.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
        )
        os.replace(staging, args.output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    pretraining = parser.add_mutually_exclusive_group(required=True)
    pretraining.add_argument("--train-gnt-dir", type=Path)
    pretraining.add_argument("--existing-training-split", type=Path,
                             help="Reuse recorded training writers and labels without recreating their images")
    parser.add_argument("--additional-train-gnt-dir", type=Path, action="append", default=[])
    parser.add_argument("--test-gnt-dir", type=Path, required=True)
    parser.add_argument("--tuning-gnt-dir", type=Path, action="append", default=[],
                        help="Optional previously used official test writers to tune on the same labels")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--train-writers", type=int)
    parser.add_argument("--test-writers", type=int)
    parser.add_argument("--train-chars", type=int, default=256)
    parser.add_argument("--test-support-chars", type=int, default=64)
    parser.add_argument("--holdout-count", type=int, default=32)
    parser.add_argument("--avoid-holdout-file", type=Path, action="append", default=[],
                        help="Exclude previously evaluated targets in a split.json file")
    parser.add_argument("--seed", type=int, default=2026)
    prepare(parser.parse_args())
