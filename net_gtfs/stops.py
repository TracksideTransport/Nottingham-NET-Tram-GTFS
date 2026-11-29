"""Build ``stops.txt``, ``stop_areas.txt``, ``levels.txt`` and ``pathways.txt``.

Each station is a NaPTAN metro stop (``9400ZZNO…``, ``location_type=1``). Passenger
platforms are the NaPTAN platform records (``location_type=0``) with
``parent_station`` set. Coordinates are the NaPTAN points. Queen's Medical Centre
and Nottingham Station also get entrances, generic nodes, levels and pathways
from licence-clean sources; see ``net_gtfs.pathways`` and ``LICENSING.md``.
Platform ``stop_id`` values (``9400ZZNO…``) are left unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from net_gtfs.gtfs_io import read_config, write_gtfs
from net_gtfs.pathways import station_pathways
from net_gtfs.platforms import load_naptan

STOP_FIELDS = [
    "stop_id", "stop_name", "stop_desc", "stop_lat", "stop_lon",
    "location_type", "parent_station", "wheelchair_boarding", "platform_code",
    "level_id",
]

LEVEL_BY_STATION = {
    "queen-s-medical-centre": "qmc-viaduct",
    "nottingham-station": "not-bridge",
}


@dataclass(frozen=True)
class Stop:
    stop_id: str
    stop_name: str
    stop_lat: float
    stop_lon: float
    stop_desc: str
    wheelchair_boarding: int
    location_type: int = 0
    parent_station: str = ""
    platform_code: str = ""
    level_id: str = ""


def _row(stop: Stop) -> dict:
    return {
        "stop_id": stop.stop_id,
        "stop_name": stop.stop_name,
        "stop_desc": stop.stop_desc,
        "stop_lat": f"{stop.stop_lat:.8f}",
        "stop_lon": f"{stop.stop_lon:.8f}",
        "location_type": stop.location_type,
        "parent_station": stop.parent_station,
        "wheelchair_boarding": stop.wheelchair_boarding,
        "platform_code": stop.platform_code,
        "level_id": stop.level_id,
    }


def build_stops(root: Path) -> list[Stop]:
    """Write stations and platforms from NaPTAN, plus access nodes and pathways."""
    naptan = load_naptan(root)
    meta = {row["stop_key"]: row for row in read_config(root, "stops")}
    stops: list[Stop] = []
    area_rows: list[dict] = []
    missing = [key for key in meta if key not in naptan or not naptan[key]["parent"]]
    if missing:
        raise ValueError(f"NaPTAN extract is missing stations: {missing}")

    for key, info in sorted(meta.items()):
        parent = naptan[key]["parent"]
        station_id = parent["atco"]
        desc = info.get("stop_desc", "")
        wheelchair = int(info.get("wheelchair_boarding") or 1)
        level = LEVEL_BY_STATION.get(key, "")
        stops.append(Stop(
            stop_id=station_id, stop_name=info["stop_name"],
            stop_lat=float(parent["lat"]), stop_lon=float(parent["lon"]),
            stop_desc=desc, wheelchair_boarding=wheelchair, location_type=1,
            level_id=level,
        ))
        zone = info.get("zone_id") or ""
        for platform in naptan[key]["platforms"]:
            stops.append(Stop(
                stop_id=platform["atco"], stop_name=info["stop_name"],
                stop_lat=float(platform["lat"]), stop_lon=float(platform["lon"]),
                stop_desc=desc, wheelchair_boarding=wheelchair, location_type=0,
                parent_station=station_id, platform_code=platform.get("indicator") or "",
                level_id=level,
            ))
            if zone:
                area_rows.append({"area_id": _slug(zone), "stop_id": platform["atco"]})

    extras, levels, pathways = station_pathways(root, naptan)
    for extra in extras:
        stops.append(Stop(
            stop_id=extra["stop_id"], stop_name=extra["stop_name"],
            stop_lat=float(extra["stop_lat"]), stop_lon=float(extra["stop_lon"]),
            stop_desc=extra["stop_desc"],
            wheelchair_boarding=int(extra["wheelchair_boarding"]),
            location_type=int(extra["location_type"]),
            parent_station=extra["parent_station"],
            level_id=extra["level_id"],
        ))

    write_gtfs(root, "stops.txt", STOP_FIELDS, [_row(s) for s in stops])
    write_gtfs(root, "stop_areas.txt", ["area_id", "stop_id"], area_rows)
    write_gtfs(root, "levels.txt", ["level_id", "level_index", "level_name"], levels)
    write_gtfs(
        root, "pathways.txt",
        ["pathway_id", "from_stop_id", "to_stop_id", "pathway_mode", "is_bidirectional",
         "length", "traversal_time", "stair_count", "signposted_as", "reversed_signposted_as"],
        pathways,
    )
    return stops


def _slug(text: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
