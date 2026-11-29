"""Load the versioned NaPTAN extract of NET stations and platforms."""

from __future__ import annotations

import csv
from pathlib import Path


def load_naptan(root: Path) -> dict[str, dict]:
    """``stop_key`` → ``{"parent": row, "platforms": [rows]}`` from ``data/sources/naptan-net-stops.csv``."""
    stations: dict[str, dict] = {}
    with (root / "data" / "sources" / "naptan-net-stops.csv").open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            station = stations.setdefault(row["stop_key"], {"parent": None, "platforms": []})
            if row["stop_type"] == "MET":
                station["parent"] = row
            elif row["stop_type"] == "PLT":
                station["platforms"].append(row)
    for station in stations.values():
        station["platforms"].sort(key=lambda row: row["atco"])
    return stations
