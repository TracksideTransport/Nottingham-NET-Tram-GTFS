"""Stops builder: fifty NaPTAN stations and their platforms, no OSM entrances."""

from pathlib import Path

from net_gtfs.stops import build_stops

ROOT = Path(__file__).resolve().parent.parent


def test_all_fifty_stations_use_naptan_parents_and_platforms():
    stops = build_stops(ROOT)
    parents = [s for s in stops if s.location_type == 1]
    platforms = [s for s in stops if s.location_type == 0]
    assert len(parents) == 50
    assert all(s.stop_id.startswith("9400ZZNO") and len(s.stop_id) == 11 for s in parents)
    assert all(s.stop_id.startswith("9400ZZNO") and s.parent_station for s in platforms)
    assert all(s.wheelchair_boarding == 1 for s in platforms)
    assert any(s.stop_id == "9400ZZNORUD" for s in parents)
    assert not any(s.stop_id.startswith("3390") for s in stops)
    # Entrances and generic nodes are a known gap (previously OSM / ODbL).
    assert not any(s.location_type in (2, 3) for s in stops)


def test_platform_coordinates_come_from_naptan():
    clifton = next(s for s in build_stops(ROOT) if s.stop_id == "9400ZZNOCLS1")
    assert abs(clifton.stop_lat - 52.89667) < 1e-3
    assert abs(clifton.stop_lon - (-1.19269)) < 1e-3
