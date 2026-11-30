"""Read local Make Me a Hanzi IDS data and approximate rectangular layouts."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from types import MappingProxyType


DEFAULT_DIRECTORY = Path(__file__).resolve().parents[2] / "storage" / "components" / "makemeahanzi"
DEFAULT_DICTIONARY = DEFAULT_DIRECTORY / "dictionary.txt"

PARTITIONS = {
    "⿰": (0, ("left", "right")),
    "⿱": (1, ("top", "bottom")),
    "⿲": (0, ("left", "middle", "right")),
    "⿳": (1, ("top", "middle", "bottom")),
}
ARITY = {symbol: len(roles) for symbol, (_, roles) in PARTITIONS.items()}
ARITY.update(dict.fromkeys("⿴⿵⿶⿷⿸⿹⿺⿻⿼⿽㇯", 2))
ARITY.update(dict.fromkeys("⿾⿿", 1))
Bounds = tuple[float, float, float, float]


@dataclass(frozen=True)
class Component:
    """A leaf in a split layout, with bounds relative to the glyph ink box."""

    char: str
    role: str
    path: tuple[int, ...]
    bounds: Bounds


@dataclass(frozen=True)
class ComponentDictionary:
    """Parsed layout data and the SHA-256 of the original file bytes."""

    labels: Mapping[str, tuple[Component, ...]]
    sha256: str


@dataclass(frozen=True)
class _Node:
    char: str
    children: tuple[_Node, ...]


def _parse(decomposition: str) -> _Node:
    tokens = iter(decomposition)

    def node() -> _Node:
        char = next(tokens, "")
        if not char or char.isspace():
            raise ValueError("Incomplete or invalid ideographic description sequence")
        return _Node(char, tuple(node() for _ in range(ARITY.get(char, 0))))

    tree = node()
    if next(tokens, None) is not None:
        raise ValueError("Trailing tokens in ideographic description sequence")
    return tree


def _components(tree: _Node, bounds: Bounds, role: str, path: tuple[int, ...]) -> Iterator[Component]:
    if not tree.children:
        if path and tree.char != "？":
            yield Component(tree.char, role, path, bounds)
        return
    # Enclosures, overlays and transforms supply no disjoint rectangular partition.
    layout = PARTITIONS.get(tree.char)
    if layout is None:
        return
    axis, roles = layout
    start, end = bounds[axis], bounds[axis + 2]
    step = (end - start) / len(roles)
    edges = [start + i * step for i in range(len(roles))] + [end]
    for index, (child, child_role) in enumerate(zip(tree.children, roles, strict=True)):
        left, top, right, bottom = bounds
        first, last = edges[index:index + 2]
        region = (first, top, last, bottom) if axis == 0 else (left, first, right, last)
        yield from _components(child, region, child_role, path + (index,))


def load_component_dictionary(path: Path | str = DEFAULT_DICTIONARY) -> ComponentDictionary:
    """Parse local NDJSON into deterministic split regions with immutable layouts.

    Bounds are left, top, right, bottom fractions of the glyph ink bounding
    box. Equal partitions approximate component regions. Roles describe the
    immediate parent split and paths record zero-based child indices from the
    root. Entries without usable component regions have an empty tuple.
    """
    data = Path(path).read_bytes()
    labels = {}
    for number, line in enumerate(data.decode("utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError("Expected a dictionary entry")
            char, decomposition = row.get("character"), row.get("decomposition")
            if not isinstance(char, str) or len(char) != 1 or char.isspace() or char in labels:
                raise ValueError("Invalid or duplicate character")
            if not isinstance(decomposition, str):
                raise ValueError(f"Missing decomposition for {char}")
            tree = _parse(decomposition)
        except (ValueError, RecursionError) as exc:
            raise ValueError(f"Invalid component dictionary entry in {path}:{number}: {exc}") from exc
        labels[char] = tuple(_components(tree, (0.0, 0.0, 1.0, 1.0), "", ()))
    if not labels:
        raise ValueError(f"No component dictionary entries in {path}")
    return ComponentDictionary(MappingProxyType(labels), sha256(data).hexdigest())


def load_optional_component_dictionary(
    path: Path | str | None = DEFAULT_DICTIONARY,
) -> ComponentDictionary | None:
    """Return local component data if present. Propagate malformed-file errors."""
    if path is None:
        return None
    try:
        return load_component_dictionary(path)
    except FileNotFoundError:
        return None
