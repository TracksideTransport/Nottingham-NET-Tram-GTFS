"""The published feed names both NET lines and carries their official colours."""

from __future__ import annotations

import csv
from pathlib import Path

from net_gtfs.gtfs_io import BUILD, read_config
from net_gtfs.package import write_metadata

ROOT = Path(__file__).resolve().parent.parent

# Stroke colours from NET's official route-map SVG on thetram.net/network-information:
# https://www.thetram.net/hubfs/net-route-map-v2.svg
EXPECTED = {
    "1": {
        "agency_id": "NET",
        "route_short_name": "1",
        "route_long_name": "Line 1 (Green): Toton Lane – Hucknall",
        "route_type": "0",
        "route_color": "52B158",
        "route_text_color": "000000",
        "route_url": "https://www.thetram.net/network-information",
    },
    "2": {
        "agency_id": "NET",
        "route_short_name": "2",
        "route_long_name": "Line 2 (Purple): Phoenix Park – Clifton South",
        "route_type": "0",
        "route_color": "604E9B",
        "route_text_color": "FFFFFF",
        "route_url": "https://www.thetram.net/network-information",
    },
}


def test_config_describes_two_coloured_lines() -> None:
    rows = {row["route_id"]: row for row in read_config(ROOT, "routes")}
    assert set(rows) == {"1", "2"}
    for route_id, expected in EXPECTED.items():
        assert rows[route_id] == {"route_id": route_id, **expected}
        assert not rows[route_id]["route_color"].startswith("#")
        assert not rows[route_id]["route_text_color"].startswith("#")


def test_built_routes_txt_carries_line_colours() -> None:
    write_metadata(ROOT)
    path = ROOT / BUILD / "routes.txt"
    with path.open(encoding="utf-8") as handle:
        rows = {row["route_id"]: row for row in csv.DictReader(handle)}
    assert set(rows) == {"1", "2"}
    for route_id, expected in EXPECTED.items():
        got = rows[route_id]
        for key, value in expected.items():
            assert got[key] == value, f"{route_id}.{key}"
