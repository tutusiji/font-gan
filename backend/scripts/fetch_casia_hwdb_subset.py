"""Fetch the fixed CASIA-HWDB1.1 academic-research writer subsets by ZIP byte ranges."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from hashlib import sha256
import io
import json
from pathlib import Path, PurePosixPath
import re
import struct
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo
import zlib

import requests


BASE = "https://nlpr.ia.ac.cn/databases"
ARCHIVES = f"{BASE}/Download/Offline/CharData"
TERMS = f"{BASE}/handwriting/Application_form.html"
STORAGE = Path(__file__).resolve().parents[1] / "storage"
TRAIN_PART_1 = "Gnt1.1TrainPart1.zip"
TRAIN_PART_2 = "Gnt1.1TrainPart2.zip"
TEST_ARCHIVE = "Gnt1.1Test.zip"
SUBSETS = {
    "pilot": ((TRAIN_PART_1, range(1001, 1009)), (TRAIN_PART_2, range(1121, 1125)),
              (TEST_ARCHIVE, range(1241, 1247))),
    "extension": ((TRAIN_PART_1, range(1009, 1015)), (TRAIN_PART_2, range(1125, 1131)),
                  (TEST_ARCHIVE, range(1247, 1255))),
    "v3": ((TRAIN_PART_1, range(1015, 1027)), (TRAIN_PART_2, range(1131, 1143)),
           (TEST_ARCHIVE, range(1255, 1271))),
    "v4": ((TEST_ARCHIVE, range(1271, 1283)),),
}
DEFAULT_DIRECTORY = {
    "pilot": "casia-hwdb11-sparse", "extension": "casia-hwdb11-extension",
    "v3": "casia-hwdb11-v3", "v4": "casia-hwdb11-v4",
}
MAX_RANGE_BYTES = 16 * 1024 * 1024
MAX_WRITER_BYTES = 40 * 1024 * 1024
ZIP_HEADER = struct.Struct("<4s5H3I2H")
GNT_HEADER = struct.Struct("<I2sHH")


def read_range(url: str, start: int, end: int, archive_bytes: int | None = None) -> tuple[bytes, int]:
    length = end - start + 1
    if not 0 < length <= MAX_RANGE_BYTES:
        raise ValueError(f"Refusing a {length}-byte request for {url}")
    headers = {"Range": f"bytes={start}-{end}", "Accept-Encoding": "identity"}
    for attempt in range(3):
        try:
            with requests.get(url, headers=headers, stream=True, timeout=(10, 30)) as response:
                response.raise_for_status()
                actual = response.headers.get("Content-Range", "")
                match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", actual)
                if response.status_code != 206 or match is None:
                    raise ValueError(f"{url} did not honor the byte range ({response.status_code}: {actual!r})")
                first, last, total = map(int, match.groups())
                if (first, last) != (start, end) or (archive_bytes is not None and total != archive_bytes):
                    raise ValueError(f"Unexpected byte range returned by {url}: {actual!r}")
                content = bytearray()
                for chunk in response.iter_content(64 * 1024):
                    if len(content) + len(chunk) > length:
                        raise ValueError(f"Oversized range returned by {url}: {actual!r}")
                    content.extend(chunk)
                if len(content) != length:
                    raise ValueError(f"Incomplete range returned by {url}: {actual!r}")
                return bytes(content), total
        except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError):
            if attempt == 2:
                raise
    raise RuntimeError("Unreachable range retry state")


class RangeReader(io.RawIOBase):
    """Expose only requested official ZIP spans to zipfile's central-directory parser."""

    def __init__(self, url: str):
        self.url = url
        self.position = 0
        _, self.size = read_range(url, 0, 0)

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        position = (0, self.position, self.size)[whence] + offset
        if position < 0:
            raise OSError("Seek before the ZIP start")
        self.position = position
        return position

    def read(self, length=-1):
        end = self.size if length < 0 else min(self.size, self.position + length)
        if end <= self.position:
            return b""
        data, _ = read_range(self.url, self.position, end - 1, self.size)
        self.position = end
        return data


@dataclass(frozen=True)
class WriterEntry:
    split: str
    url: str
    archive_bytes: int
    member: ZipInfo
    next_offset: int

    @property
    def filename(self):
        return PurePosixPath(self.member.filename).name


def archive_entries(archive: str, ids: range) -> list[WriterEntry]:
    url = f"{ARCHIVES}/{archive}"
    split = "test" if archive == TEST_ARCHIVE else "train"
    reader = RangeReader(url)
    with ZipFile(reader) as bundle:
        ordered = sorted(bundle.infolist(), key=lambda info: info.header_offset)
        offsets = [info.header_offset for info in ordered[1:]] + [bundle.start_dir]
        requested = {f"{writer}-f.gnt" for writer in ids}
        selected = [WriterEntry(split, url, reader.size, info, end)
                    for info, end in zip(ordered, offsets, strict=True)
                    if PurePosixPath(info.filename).name in requested]
    missing = requested - {entry.filename for entry in selected}
    if missing or len(selected) != len(requested):
        raise ValueError(f"Missing or duplicated official ZIP members in {archive}: {sorted(missing)}")
    for entry in selected:
        member = entry.member
        if not isinstance(getattr(member, "CRC", None), int):
            raise ValueError(f"No CRC in the official ZIP index for {member.filename}")
        if not 0 < member.file_size <= MAX_WRITER_BYTES:
            raise ValueError(f"Unexpected GNT member size for {member.filename}: {member.file_size}")
    return selected


def extract_member(entry: WriterEntry) -> bytes:
    member = entry.member
    data, _ = read_range(entry.url, member.header_offset, entry.next_offset - 1, entry.archive_bytes)
    if len(data) < ZIP_HEADER.size:
        raise ValueError(f"Missing ZIP local header for {member.filename}")
    header = ZIP_HEADER.unpack_from(data)
    start = ZIP_HEADER.size + header[-2] + header[-1]
    stop = start + member.compress_size
    if header[0] != b"PK\x03\x04" or stop > len(data):
        raise ValueError(f"Invalid ZIP local header or compressed size for {member.filename}")
    compressed = data[start:stop]
    if member.compress_type == ZIP_STORED:
        return compressed
    if member.compress_type != ZIP_DEFLATED:
        raise ValueError(f"Unsupported ZIP compression for {member.filename}: {member.compress_type}")
    decompressor = zlib.decompressobj(wbits=-15)
    result = decompressor.decompress(compressed, member.file_size + 1)
    if not decompressor.eof:
        raise ValueError(f"Invalid or oversized compressed GNT member: {member.filename}")
    return result


def write_atomic(path: Path, data: bytes) -> None:
    with TemporaryDirectory(dir=path.parent) as directory:
        staged = Path(directory) / path.name
        staged.write_bytes(data)
        staged.replace(path)


def verify_entry(entry: WriterEntry, output: Path, *, verify_only: bool) -> dict:
    path = output / entry.split / entry.filename
    exists = path.is_file()
    if not exists and verify_only:
        raise FileNotFoundError(f"Missing local writer file: {path}")
    # An existing file is checked before any replacement decision.
    raw = path.read_bytes() if exists else extract_member(entry)
    member = entry.member
    if len(raw) != member.file_size or getattr(member, "CRC", None) is None or zlib.crc32(raw) != member.CRC:
        raise ValueError(f"GNT length or official ZIP CRC mismatch: {path}")
    if len(raw) < GNT_HEADER.size:
        raise ValueError(f"Missing first GNT record: {path}")
    size, tag, width, height = GNT_HEADER.unpack_from(raw)
    if not (width and height and size == GNT_HEADER.size + width * height <= len(raw)):
        raise ValueError(f"Invalid first GNT record: {path}")
    if not exists:
        write_atomic(path, raw)
    return {
        "writer": path.stem.split("-")[0], "split": entry.split,
        "archive_url": entry.url, "archive_bytes": entry.archive_bytes, "member": member.filename,
        "zip_member_crc32": f"{member.CRC:08x}", "compressed_bytes": member.compress_size,
        "raw_bytes": len(raw), "sha256": sha256(raw).hexdigest(),
        "file": f"{entry.split}/{path.name}", "first_tag_hex": tag.hex(),
    }


def run(subset: str, output: Path, *, verify_only: bool) -> None:
    start = perf_counter()
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = [entry for entries in pool.map(
            lambda archive: archive_entries(*archive), SUBSETS[subset],
        ) for entry in entries]
    print(f"{'Checking' if verify_only else 'Preparing'} {len(jobs)} official {subset} GNT files.", flush=True)
    if not verify_only:
        for split in {entry.split for entry in jobs}:
            (output / split).mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=6) as pool:
        members = list(pool.map(lambda entry: verify_entry(entry, output, verify_only=verify_only), jobs))
    elapsed = round(perf_counter() - start, 2)
    if not verify_only:
        manifest = {
            "dataset": "CASIA-HWDB1.1", "subset": subset,
            "download_page": f"{BASE}/handwriting/Download.html", "usage_terms_page": TERMS,
            "format_page": f"{BASE}/handwriting/Offline_database.html",
            "license_summary": "Academic research use only. CASIA retains sample copyright.",
            "citation": "C.-L. Liu, F. Yin, D.-H. Wang, Q.-F. Wang, CASIA online and offline Chinese "
                        "handwriting databases, Proc. 11th ICDAR, 2011, pp. 37–41.",
            "selection": "Fixed writer IDs from the official writer-disjoint train/test archives.",
            "elapsed_seconds": elapsed, "members": sorted(members, key=lambda row: row["writer"]),
        }
        write_atomic(output / "sources.json", (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    train_count = sum(row["split"] == "train" for row in members)
    print(f"Verified {train_count} train and {len(members) - train_count} test writers in {elapsed:.2f}s: {output}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, epilog=f"Terms of academic use: {TERMS}")
    parser.add_argument("--subset", choices=SUBSETS, default="pilot")
    parser.add_argument("--output", type=Path, help="Defaults to the matching directory under backend/storage")
    parser.add_argument("--verify-only", action="store_true", help="Check local files against the official ZIP index")
    args = parser.parse_args()
    try:
        run(args.subset, args.output or STORAGE / DEFAULT_DIRECTORY[args.subset], verify_only=args.verify_only)
    except (OSError, ValueError, BadZipFile, requests.RequestException, zlib.error) as error:
        print(f"CASIA subset could not be verified: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
