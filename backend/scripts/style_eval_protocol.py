"""Audit identical sources, writer IDs and fixed target labels across cohorts."""

from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path

from core.ocr import _is_chinese


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        hash_value = sha256()
        while chunk := stream.read(1024 * 1024):
            hash_value.update(chunk)
    return hash_value.hexdigest()


def write_json(path: Path, payload) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def manifest_records(samples):
    return [{
        "writer": sample.writer,
        "manifest_sha256": sample.provenance["manifest_sha256"],
        "source_sha256": sorted({source["sha256"] for source in sample.provenance["sources"]}),
    } for sample in samples]


def assert_disjoint_cohorts(**cohorts) -> None:
    """Reject repeated writers or identical source bytes assigned to different writers."""
    writers, sources = {}, {}
    for cohort, records in cohorts.items():
        for record in records:
            writer = record["writer"]
            owner = f"{cohort}:{writer}"
            if writer in writers:
                raise ValueError(f"Writer {writer!r} appears in both {writers[writer]!r} and {cohort!r}")
            writers[writer] = cohort
            hashes = record["source_sha256"]
            if not hashes or any(not isinstance(value, str) or len(value) != 64 for value in hashes):
                raise ValueError(f"Missing or invalid source hashes for {owner}")
            for source in hashes:
                previous = sources.setdefault(source, owner)
                if previous != owner:
                    raise ValueError(f"Identical source image assigned to {previous!r} and {owner!r}")


def read_target_labels(path: Path | None) -> list[str] | None:
    if path is None:
        return None
    content = path.read_text(encoding="utf-8-sig")
    raw = json.loads(content)["held_out_chars"] if path.suffix.lower() == ".json" else list(content)
    if not isinstance(raw, list) or any(not isinstance(char, str) or len(char) != 1 for char in raw):
        raise ValueError("Target file must contain individual Hanzi")
    labels = list(dict.fromkeys(char for char in raw if not char.isspace()))
    if not labels or not all(_is_chinese(char) for char in labels):
        raise ValueError("Target file must contain Hanzi separated by optional whitespace")
    return labels


def checkpoint_sidecar(checkpoint: Path) -> Path:
    return checkpoint.with_name(checkpoint.name + ".split.json")


def audit_checkpoint(checkpoint: Path | None, reference: Path, test_samples, tuning_samples=(),
                     *, require_provenance=False, strict_targets=None) -> dict:
    cohorts = {"test": manifest_records(test_samples), "tuning": manifest_records(tuning_samples)}
    audit = {"scope": "checkpoint provenance unavailable", "cohorts": cohorts,
             "writer_disjoint": None, "source_disjoint": None, "pretraining_targets_disjoint": None}
    if checkpoint is None:
        assert_disjoint_cohorts(**cohorts)
        audit.update(scope="analytical only; no shared checkpoint", writer_disjoint=True, source_disjoint=True)
        return audit

    checkpoint_hash = digest(checkpoint)
    audit["checkpoint_sha256"] = checkpoint_hash
    sidecar_path = checkpoint_sidecar(checkpoint)
    if not sidecar_path.is_file():
        if require_provenance or strict_targets is not None:
            raise ValueError(f"Checkpoint split provenance required: {sidecar_path}")
        assert_disjoint_cohorts(**cohorts)
        return audit

    sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
    if (sidecar.get("version") != 1 or sidecar.get("checkpoint_sha256") != checkpoint_hash
            or sidecar.get("reference_sha256") != digest(reference)):
        raise ValueError(f"Checkpoint split provenance does not match weight/reference files: {sidecar_path}")
    train = sidecar.get("training_writers")
    trained_labels = sidecar.get("training_characters")
    if not isinstance(train, list) or len(train) < 2 or not isinstance(trained_labels, list) or not trained_labels:
        raise ValueError(f"Incomplete training split provenance: {sidecar_path}")
    if not all(isinstance(char, str) and len(char) == 1 and _is_chinese(char) for char in trained_labels):
        raise ValueError(f"Invalid training character list: {sidecar_path}")
    cohorts["train"] = train
    assert_disjoint_cohorts(**cohorts)
    if strict_targets is not None:
        overlap = set(trained_labels).intersection(strict_targets)
        if overlap:
            raise ValueError("Strict held-out targets appeared in pretraining: " + "".join(sorted(overlap)))
    audit.update(scope="checked against local checkpoint split records", writer_disjoint=True, source_disjoint=True,
                 pretraining_targets_disjoint=True if strict_targets is not None else None,
                 sidecar_sha256=digest(sidecar_path))
    return audit
