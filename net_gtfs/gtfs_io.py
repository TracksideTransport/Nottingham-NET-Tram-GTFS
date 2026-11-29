"""Read source config and write GTFS files deterministically (UTF-8, LF, stable columns)."""

from __future__ import annotations

import csv
import io
from pathlib import Path

CONFIG = "data/config"
COMMUNITY = "data/community"
BUILD = "build/gtfs"


def read_config(root: Path, name: str) -> list[dict[str, str]]:
    """Read ``data/config/<name>.csv`` into a list of row dicts (order preserved)."""
    with (root / CONFIG / f"{name}.csv").open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def read_community(root: Path, name: str) -> list[dict[str, str]]:
    """Read ``data/community/<name>.csv`` into a list of row dicts (order preserved)."""
    with (root / COMMUNITY / f"{name}.csv").open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def write_gtfs(root: Path, filename: str, fieldnames: list[str], rows: list[dict]) -> Path:
    """Write ``build/gtfs/<filename>`` with the given column order and ``\\n`` terminators."""
    out_dir = root / BUILD
    out_dir.mkdir(parents=True, exist_ok=True)
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fieldnames, lineterminator="\n", extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    path = out_dir / filename
    path.write_text(buffer.getvalue(), encoding="utf-8")
    return path


def read_gtfs(root: Path, name: str) -> list[dict[str, str]]:
    path = root / BUILD / name
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))
