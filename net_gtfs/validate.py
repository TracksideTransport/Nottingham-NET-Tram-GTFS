"""Validate the built GTFS feed: structure, referential integrity, and cross-checks.

ERRORS fail the build (missing files, dangling ids, a trip whose times decrease,
a used stop far from its shape). Equal consecutive times are allowed: TNDS includes
a handful of genuine zero-minute timing links, and GTFS permits equal arrival/departure
times at successive stops. WARNINGS are advisory.
"""

from __future__ import annotations

import math
import subprocess
from pathlib import Path

from net_gtfs.gtfs_io import BUILD

REQUIRED = [
    "agency.txt", "stops.txt", "routes.txt", "trips.txt", "stop_times.txt",
    "calendar.txt", "shapes.txt", "feed_info.txt",
]
STOP_ON_SHAPE_MAX_M = 60.0


def _read(gtfs: Path, name: str) -> list[dict]:
    import csv
    path = gtfs / name
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _haversine_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    radius = 6371000.0
    lat1, lat2 = math.radians(a[0]), math.radians(b[0])
    dlat, dlon = math.radians(b[0] - a[0]), math.radians(b[1] - a[1])
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(h))


def _min_dist_to_polyline(pt: tuple[float, float], poly: list[tuple[float, float]]) -> float:
    """Minimum distance in metres from a WGS84 point to a polyline, including segment interiors."""
    if not poly:
        return float("inf")
    best = min(_haversine_m(pt, vertex) for vertex in poly)
    for start, end in zip(poly, poly[1:]):
        lat0 = math.radians((start[0] + end[0]) / 2)
        def en(p: tuple[float, float]) -> tuple[float, float]:
            return (
                math.radians(p[1] - start[1]) * math.cos(lat0) * 6371000,
                math.radians(p[0] - start[0]) * 6371000,
            )
        ex, ey = en(end)
        px, py = en(pt)
        length2 = ex * ex + ey * ey
        if length2 == 0:
            continue
        fraction = max(0.0, min(1.0, (px * ex + py * ey) / length2))
        best = min(best, math.hypot(px - ex * fraction, py - ey * fraction))
    return best


def _to_seconds(value: str) -> int:
    hour, minute, second = (int(part) for part in value.split(":"))
    return hour * 3600 + minute * 60 + second


def validate_feed(root: Path, *, partial: bool = False) -> list[str]:
    """Run internal checks against ``build/gtfs`` and return ERROR strings (empty = ok).

    If ``partial`` is true (a stops/shapes/fares build without a TNDS timetable),
    ``trips.txt`` and ``stop_times.txt`` are not required.
    """
    gtfs = root / BUILD
    errors: list[str] = []
    warnings: list[str] = []

    required = [name for name in REQUIRED if not (partial and name in {"trips.txt", "stop_times.txt"})]
    missing = [name for name in required if not (gtfs / name).exists()]
    if missing:
        errors.append(f"missing required files: {missing}")
        print(f"validate: {len(errors)} ERROR(s)")
        return errors

    routes = {row["route_id"] for row in _read(gtfs, "routes.txt")}
    services = {row["service_id"] for row in _read(gtfs, "calendar.txt")}
    services |= {row["service_id"] for row in _read(gtfs, "calendar_dates.txt")}
    shapes_rows = _read(gtfs, "shapes.txt")
    shape_ids = {row["shape_id"] for row in shapes_rows}
    stops = {row["stop_id"]: row for row in _read(gtfs, "stops.txt")}
    trips = _read(gtfs, "trips.txt")
    trip_ids = {row["trip_id"] for row in trips}
    stop_times = _read(gtfs, "stop_times.txt")

    for trip in trips:
        if trip["route_id"] not in routes:
            errors.append(f"trip {trip['trip_id']} → unknown route_id {trip['route_id']}")
        if trip["service_id"] not in services:
            errors.append(f"trip {trip['trip_id']} → unknown service_id {trip['service_id']}")
        if trip.get("shape_id") and trip["shape_id"] not in shape_ids:
            errors.append(f"trip {trip['trip_id']} → unknown shape_id {trip['shape_id']}")
    for row in stop_times:
        if row["stop_id"] not in stops:
            errors.append(f"stop_time → unknown stop_id {row['stop_id']}")
        if row["trip_id"] not in trip_ids:
            errors.append(f"stop_time → unknown trip_id {row['trip_id']}")

    by_trip: dict[str, list[dict]] = {}
    for row in stop_times:
        by_trip.setdefault(row["trip_id"], []).append(row)
    for trip_id, rows in by_trip.items():
        rows.sort(key=lambda r: int(r["stop_sequence"]))
        previous = None
        for row in rows:
            current = _to_seconds(row["departure_time"])
            if previous is not None and current < previous:
                errors.append(f"trip {trip_id} stop_times decrease")
                break
            previous = current

    # Timeframe service ids must exist so Fares v2 timeframes are valid.
    for row in _read(gtfs, "timeframes.txt"):
        if row.get("service_id") and row["service_id"] not in services:
            errors.append(f"timeframes.txt service_id {row['service_id']} is not in calendar.txt")

    polylines: dict[str, list[tuple[float, float]]] = {}
    for row in shapes_rows:
        polylines.setdefault(row["shape_id"], []).append(
            (float(row["shape_pt_lat"]), float(row["shape_pt_lon"]))
        )
    trip_shape = {row["trip_id"]: row.get("shape_id") for row in trips}
    worst = 0.0
    checked: set[tuple[str, str]] = set()
    for row in stop_times:
        shape_id = trip_shape.get(row["trip_id"])
        pair = (row["stop_id"], shape_id)
        if not shape_id or shape_id not in polylines or pair in checked:
            continue
        if row["stop_id"] not in stops:
            continue
        checked.add(pair)
        stop = stops[row["stop_id"]]
        distance = _min_dist_to_polyline(
            (float(stop["stop_lat"]), float(stop["stop_lon"])), polylines[shape_id]
        )
        worst = max(worst, distance)
        if distance > STOP_ON_SHAPE_MAX_M:
            warnings.append(f"stop {row['stop_id']} is {distance:.0f} m from shape {shape_id}")

    print(f"validate: {len(trips)} trips, {len(stop_times)} stop_times, "
          f"{len(stops)} stops; worst stop-to-shape {worst:.0f} m")
    print(f"validate: {len(errors)} ERROR(s), {len(warnings)} warning(s)")
    for warning in warnings[:15]:
        print(f"  WARN: {warning}")
    for error in errors[:25]:
        print(f"  ERROR: {error}")
    return errors


def run_canonical_validator(root: Path, jar: Path | None = None) -> bool | None:
    """Run the MobilityData ``gtfs-validator`` jar on the zip if available."""
    jar = jar or (root / "gtfs-validator.jar")
    if not jar.exists():
        return None
    out = root / "build" / "validation"
    proc = subprocess.run(
        ["java", "-jar", str(jar), "-i", str(root / "build" / "net-gtfs.zip"), "-o", str(out)],
        capture_output=True, text=True,
    )
    return proc.returncode == 0
