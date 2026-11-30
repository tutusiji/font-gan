"""Fetch pinned Make Me a Hanzi dictionary data and measure component coverage."""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Mapping, Sequence
from hashlib import sha256
import json
from pathlib import Path
import random
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from core.data.component_dictionary import (
    ARITY,
    DEFAULT_DICTIONARY,
    DEFAULT_DIRECTORY,
    PARTITIONS,
    Component,
    load_component_dictionary,
)


UPSTREAM = "https://github.com/skishore/makemeahanzi"
REVISION = "bddc96d41bef78427ed0e034e9f7e31d71fd1b92"
FILES = {
    "dictionary.txt": (2570140, "744bb05d5b0742e9ee35c37791f94d56a173349b3367569e7ca11e510364d203"),
    "COPYING": (1016, "26fa6b699b32401de4b75a4af574c2e0a99b3df6cb12df9313d257ee4634359c"),
    "LGPL": (9767, "eeb6fd06beac4a94a12ffb66876ecd6af68d5b6f38650d5f11aa90125933098b"),
}
def load_component_labels(path: Path | str = DEFAULT_DICTIONARY) -> dict[str, list[Component]]:
    """Return component layouts as mutable lists for existing research callers."""
    return {char: list(parts) for char, parts in load_component_dictionary(path).labels.items()}


def _write_atomic(path: Path, data: bytes) -> None:
    with TemporaryDirectory(dir=path.parent) as directory:
        staged = Path(directory) / path.name
        staged.write_bytes(data)
        staged.replace(path)


def fetch_dictionary(directory: Path = DEFAULT_DIRECTORY) -> Path:
    """Install the pinned dictionary and accompanying license files locally."""
    directory.mkdir(parents=True, exist_ok=True)
    sources = {}
    for name, (expected_size, expected_hash) in FILES.items():
        path = directory / name
        url = f"https://raw.githubusercontent.com/skishore/makemeahanzi/{REVISION}/{name}"
        present = path.is_file()
        if present:
            data = path.read_bytes()
        else:
            with urlopen(url, timeout=30) as response:
                data = response.read(expected_size + 1)
        if len(data) != expected_size or sha256(data).hexdigest() != expected_hash:
            raise ValueError(f"Size or SHA-256 mismatch for {path}")
        if not present:
            _write_atomic(path, data)
        sources[name] = {"url": url, "bytes": expected_size, "sha256": expected_hash}
    provenance = {
        "upstream": UPSTREAM,
        "revision": REVISION,
        "license": "LGPL-3.0-or-later",
        "files": sources,
    }
    _write_atomic(directory / "source.json", (json.dumps(provenance, indent=2) + "\n").encode("utf-8"))
    return directory / "dictionary.txt"


def coverage(
    labels: Mapping[str, Sequence[Component]],
    support: list[str],
    targets: list[str],
    *,
    min_evidence: int = 1,
) -> dict:
    """Count potential reuse at a distinct supporting character threshold."""
    if min_evidence < 1:
        raise ValueError("A component requires at least one supporting character")

    def summarize(characters: list[str]) -> dict:
        return {
            "characters": len(characters),
            "dictionary_entries": sum(char in labels for char in characters),
            "characters_with_regions": sum(bool(labels.get(char)) for char in characters),
            "regions": sum(len(labels.get(char, ())) for char in characters),
        }

    supported_chars, supported_roles = Counter(), Counter()
    for char in set(support):
        parts = labels.get(char, ())
        supported_chars.update({part.char for part in parts})
        supported_roles.update({(part.char, part.role) for part in parts})

    def matches(predicate) -> dict:
        all_matches = [[predicate(part) for part in labels.get(char, ())] for char in targets]
        return {
            "targets_with_match": sum(any(parts) for parts in all_matches),
            "targets_with_all_regions_matched": sum(bool(parts) and all(parts) for parts in all_matches),
            "target_regions_matched": sum(sum(parts) for parts in all_matches),
        }

    return {
        "support": summarize(support),
        "targets": summarize(targets),
        "component_identity": matches(lambda part: supported_chars[part.char] >= min_evidence),
        "component_and_role": matches(lambda part: supported_roles[part.char, part.role] >= min_evidence),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_DIRECTORY)
    parser.add_argument("--split", type=Path, help="Measure coverage on a prepared CASIA split.json")
    parser.add_argument("--support-count", type=int, help="Use this many labels from the seeded support order")
    parser.add_argument("--min-evidence", type=int, default=1,
                        help="Minimum number of distinct support characters with the matching component")
    args = parser.parse_args()
    if args.split is None and (args.support_count is not None or args.min_evidence != 1):
        parser.error("--support-count and --min-evidence require --split")
    if args.min_evidence < 1:
        parser.error("--min-evidence must be positive")
    path = fetch_dictionary(args.output)
    dictionary = load_component_dictionary(path)
    if args.split is None:
        print(f"Verified {len(dictionary.labels)} dictionary entries: {path}")
        return
    source = args.split.read_bytes()
    split = json.loads(source)
    support = sorted(split["test_support_chars"])
    if args.support_count is not None:
        if not 1 <= args.support_count <= len(support):
            parser.error(f"--support-count must be between 1 and {len(support)}")
        random.Random(split["seed"]).shuffle(support)
        support = support[:args.support_count]
    report = coverage(dictionary.labels, support, split["held_out_chars"], min_evidence=args.min_evidence)
    if args.min_evidence > 1:
        report["minimum_distinct_support_characters"] = args.min_evidence
    report["seed"] = split["seed"]
    report["dictionary_sha256"] = dictionary.sha256
    report["split_sha256"] = sha256(source).hexdigest()
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
