"""Station pathways for the two elevated NET stops, from licence-clean sources.

Queen's Medical Centre and Nottingham Station sit above street level and have
their own exits. Street-level stops are not given pathways. The graph follows
the usual GTFS pattern: a parent station, platforms, entrances, generic nodes,
levels, and walk / stair / lift (and, at Nottingham Station, escalator) pathways.

Coordinates and pathway endpoints come only from the config CSVs in
``data/config``, which cite Open Government Licence sources (NaPTAN and
Nottingham City Council Public Rights of Way) or community-maintained facts.
OpenStreetMap geometry is not used. Entrance ``stop_name`` values are neutral
descriptive names until a local survey confirms the wording on the station
signs (see ``sign_status`` / ``sign_text`` in the config CSV). Sign wording
is not written to the feed until it is confirmed.
"""

from __future__ import annotations

import math
from pathlib import Path

from net_gtfs.gtfs_io import read_config

# pathway_mode: 1 walkway, 2 stairs, 4 escalator, 5 elevator.
WALK, STAIRS, ESCALATOR, ELEVATOR = 1, 2, 4, 5
DEFAULT_SECONDS = {WALK: None, STAIRS: 45, ESCALATOR: 40, ELEVATOR: 60}
WALK_SPEED_MPS = 1.1


def _haversine_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    radius = 6371000.0
    dlat, dlon = math.radians(b[0] - a[0]), math.radians(b[1] - a[1])
    h = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(a[0])) * math.cos(math.radians(b[0])) * math.sin(dlon / 2) ** 2
    )
    return 2 * radius * math.asin(math.sqrt(h))


def _walk_seconds(length_m: float) -> int:
    return max(10, round(length_m / WALK_SPEED_MPS))


def _by_bound(naptan: dict[str, dict], stop_key: str, bound: str) -> str:
    """Pick the platform whose indicator contains ``bound`` as a compass token."""
    token = f"{bound.upper()}-BOUND"
    platforms = naptan[stop_key]["platforms"]
    matches = [p["atco"] for p in platforms if token in (p.get("indicator") or "").upper()]
    if len(matches) != 1:
        raise ValueError(f"expected one {bound}-bound platform at {stop_key}, found {matches}")
    return matches[0]


def _parent_atco(naptan: dict[str, dict], stop_key: str) -> str:
    parent = naptan[stop_key]["parent"]
    if not parent:
        raise ValueError(f"no NaPTAN parent for {stop_key}")
    return parent["atco"]


def resolve_endpoint(token: str, naptan: dict[str, dict]) -> str:
    """Resolve a pathway end, including ``platform:<stop_key>:<bound>`` tokens."""
    if token.startswith("platform:"):
        parts = token.split(":")
        if len(parts) != 3:
            raise ValueError(f"bad platform token: {token!r}")
        return _by_bound(naptan, parts[1], parts[2])
    return token


def load_station_access(root: Path) -> dict[str, list[dict]]:
    """Read the station-access config CSVs."""
    return {
        "levels": read_config(root, "levels"),
        "entrances": read_config(root, "entrances"),
        "nodes": read_config(root, "nodes"),
        "pathways": read_config(root, "pathways"),
    }


def in_feed_entrances(rows: list[dict]) -> list[dict]:
    """Entrances that have coordinates and can be written to the feed."""
    ready = []
    for row in rows:
        if (row.get("stop_lat") or "").strip() and (row.get("stop_lon") or "").strip():
            ready.append(row)
    return ready


def _point(row: dict) -> tuple[float, float]:
    return (float(row["stop_lat"]), float(row["stop_lon"]))


def _extra_stop(stop_id: str, row: dict, location_type: int, parent: str) -> dict:
    return {
        "stop_id": stop_id,
        "stop_name": row["stop_name"],
        "stop_desc": row.get("stop_desc") or "",
        "stop_lat": f"{float(row['stop_lat']):.8f}",
        "stop_lon": f"{float(row['stop_lon']):.8f}",
        "location_type": location_type,
        "parent_station": parent,
        "wheelchair_boarding": int(row.get("wheelchair_boarding") or 0),
        "platform_code": "",
        "level_id": row.get("level_id") or "",
    }


def extra_stops(access: dict[str, list[dict]], naptan: dict[str, dict]) -> list[dict]:
    """Entrance and generic-node rows for ``stops.txt`` (only in-feed entrances)."""
    extras: list[dict] = []
    for row in access["nodes"]:
        extras.append(_extra_stop(row["node_id"], row, 3, _parent_atco(naptan, row["parent_key"])))
    for row in in_feed_entrances(access["entrances"]):
        extras.append(
            _extra_stop(row["entrance_id"], row, 2, _parent_atco(naptan, row["parent_key"]))
        )
    return extras


def _coords_by_id(
    access: dict[str, list[dict]], naptan: dict[str, dict]
) -> dict[str, tuple[float, float]]:
    coords: dict[str, tuple[float, float]] = {}
    for row in access["nodes"]:
        coords[row["node_id"]] = _point(row)
    for row in in_feed_entrances(access["entrances"]):
        coords[row["entrance_id"]] = _point(row)
    for key, station in naptan.items():
        if station["parent"]:
            coords[station["parent"]["atco"]] = (
                float(station["parent"]["lat"]),
                float(station["parent"]["lon"]),
            )
        for platform in station["platforms"]:
            coords[platform["atco"]] = (float(platform["lat"]), float(platform["lon"]))
    return coords


def build_pathway_rows(
    access: dict[str, list[dict]], naptan: dict[str, dict]
) -> list[dict]:
    """GTFS ``pathways.txt`` rows, skipping any link whose entrance is not in the feed."""
    in_feed = {row["entrance_id"] for row in in_feed_entrances(access["entrances"])}
    known_nodes = {row["node_id"] for row in access["nodes"]}
    coords = _coords_by_id(access, naptan)
    rows: list[dict] = []
    for raw in access["pathways"]:
        from_id = resolve_endpoint(raw["from_id"], naptan)
        to_id = resolve_endpoint(raw["to_id"], naptan)
        # Skip pathways that still point at a held-back entrance.
        if raw["from_id"] not in known_nodes and not raw["from_id"].startswith("platform:"):
            if raw["from_id"] not in in_feed:
                continue
        if raw["to_id"] not in known_nodes and not raw["to_id"].startswith("platform:"):
            if raw["to_id"] not in in_feed:
                continue
        if from_id not in coords or to_id not in coords:
            raise ValueError(f"pathway {raw['pathway_id']} has an unknown end ({from_id}, {to_id})")
        mode = int(raw["pathway_mode"])
        start, end = coords[from_id], coords[to_id]
        length_m = _haversine_m(start, end)
        if mode in (ELEVATOR, ESCALATOR, STAIRS) and length_m < 1:
            # Vertical links share a horizontal position; do not invent a shaft length.
            length_s = ""
        else:
            length_s = f"{max(length_m, 1.0):.1f}"
        if (raw.get("traversal_time") or "").strip():
            seconds: int | str = int(raw["traversal_time"])
        elif mode == WALK:
            seconds = _walk_seconds(max(length_m, 1.0))
        else:
            seconds = DEFAULT_SECONDS[mode]
        rows.append({
            "pathway_id": raw["pathway_id"],
            "from_stop_id": from_id,
            "to_stop_id": to_id,
            "pathway_mode": mode,
            "is_bidirectional": int(raw.get("is_bidirectional") or 1),
            "length": length_s,
            "traversal_time": seconds,
            "stair_count": (raw.get("stair_count") or "").strip(),
            "signposted_as": raw.get("signposted_as") or "",
            "reversed_signposted_as": "",
        })
    return rows


def pathway_graph(pathways: list[dict]) -> dict[str, set[str]]:
    """Undirected adjacency from bidirectional (and directed) pathway rows."""
    graph: dict[str, set[str]] = {}
    for row in pathways:
        a, b = row["from_stop_id"], row["to_stop_id"]
        graph.setdefault(a, set()).add(b)
        if int(row.get("is_bidirectional") or 0) == 1:
            graph.setdefault(b, set()).add(a)
        else:
            graph.setdefault(b, set())
    return graph


def reachable(graph: dict[str, set[str]], start: str) -> set[str]:
    seen = {start}
    stack = [start]
    while stack:
        node = stack.pop()
        for neighbour in graph.get(node, ()):
            if neighbour not in seen:
                seen.add(neighbour)
                stack.append(neighbour)
    return seen


def every_entrance_reaches_every_platform(
    pathways: list[dict], entrances: list[str], platforms: list[str]
) -> list[str]:
    """Return human-readable failures (empty means the graph is complete)."""
    graph = pathway_graph(pathways)
    failures: list[str] = []
    for entrance in entrances:
        seen = reachable(graph, entrance)
        for platform in platforms:
            if platform not in seen:
                failures.append(f"{entrance} cannot reach {platform}")
    return failures


def station_pathways(
    root: Path, naptan: dict[str, dict]
) -> tuple[list[dict], list[dict], list[dict]]:
    """Return ``(extra_stops, levels, pathways)`` for the elevated stations."""
    access = load_station_access(root)
    levels = [
        {"level_id": row["level_id"], "level_index": row["level_index"], "level_name": row["level_name"]}
        for row in access["levels"]
    ]
    extras = extra_stops(access, naptan)
    pathways = build_pathway_rows(access, naptan)
    return extras, levels, pathways
