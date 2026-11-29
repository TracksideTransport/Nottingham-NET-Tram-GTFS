"""Stops builder: fifty NaPTAN stations, platforms unchanged, plus licence-clean access."""

from pathlib import Path

from net_gtfs.pathways import (
    build_pathway_rows,
    every_entrance_reaches_every_platform,
    in_feed_entrances,
    load_station_access,
    station_pathways,
)
from net_gtfs.platforms import load_naptan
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
    # Platform identifiers stay on the 9400ZZNO… stem; 3390 codes are sources, not stop_ids.
    assert not any(s.stop_id.startswith("3390") for s in stops)


def test_platform_coordinates_come_from_naptan():
    clifton = next(s for s in build_stops(ROOT) if s.stop_id == "9400ZZNOCLS1")
    assert abs(clifton.stop_lat - 52.89667) < 1e-3
    assert abs(clifton.stop_lon - (-1.19269)) < 1e-3


def test_platform_stop_ids_at_qmc_and_nottingham_station_are_unchanged():
    ids = {s.stop_id for s in build_stops(ROOT) if s.location_type == 0}
    assert {"9400ZZNOQMC1", "9400ZZNOQMC2", "9400ZZNONOT1", "9400ZZNONOT2"} <= ids


def test_qmc_and_nottingham_station_have_entrances_and_lifts():
    stops = build_stops(ROOT)
    entrances = {s.stop_id: s for s in stops if s.location_type == 2}
    nodes = {s.stop_id: s for s in stops if s.location_type == 3}

    assert entrances["qmc-entrance-science"].stop_name == "Queen's Medical Centre entrance (Science Road)"
    assert entrances["qmc-entrance-south-road"].stop_name == "Queen's Medical Centre entrance (South Road)"
    assert entrances["not-entrance-station-street"].stop_name == "Nottingham Station entrance (Station Street)"
    assert entrances["not-entrance-nottingham-station"].stop_name == "Nottingham Station entrance (Carrington Street)"
    assert entrances["not-entrance-car-park"].stop_name == "Nottingham Station entrance (Car Park)"
    assert entrances["not-entrance-queens-road"].stop_name == "Nottingham Station entrance (Queen's Road)"
    # Held back until a licence-clean coordinate exists.
    assert "qmc-entrance-hospital" not in entrances
    assert "qmc-entrance-treatment" not in entrances

    assert all(s.parent_station == "9400ZZNOQMC" for s in entrances.values() if s.stop_id.startswith("qmc-"))
    assert all(s.parent_station == "9400ZZNONOT" for s in entrances.values() if s.stop_id.startswith("not-"))
    assert entrances["qmc-entrance-science"].level_id == "qmc-street"
    assert entrances["qmc-entrance-south-road"].wheelchair_boarding == 1
    assert entrances["not-entrance-station-street"].wheelchair_boarding == 1

    assert nodes["qmc-lift-tram-platform"].stop_name == "QMC - Tram platform lift"
    assert nodes["qmc-lift-science"].stop_name == "QMC - A52/Science Road lift"
    assert nodes["not-lift-station-street"].stop_name == "Nottingham Station - Station Street lift"


def test_held_back_entrances_are_still_recorded_in_config():
    access = load_station_access(ROOT)
    by_id = {row["entrance_id"]: row for row in access["entrances"]}
    assert by_id["qmc-entrance-hospital"]["stop_name"] == "Queen's Medical Centre entrance (Sir Peter Mansfield Bridge)"
    assert by_id["qmc-entrance-treatment"]["stop_name"] == "Queen's Medical Centre entrance (Treatment Centre)"
    assert all(row["sign_status"] == "unconfirmed" and row.get("sign_text", "") == "" for row in access["entrances"])
    assert not by_id["qmc-entrance-hospital"]["stop_lat"]
    assert {row["entrance_id"] for row in in_feed_entrances(access["entrances"])} == {
        "qmc-entrance-science",
        "qmc-entrance-south-road",
        "not-entrance-station-street",
        "not-entrance-nottingham-station",
        "not-entrance-car-park",
        "not-entrance-queens-road",
    }


def test_pathways_connect_every_entrance_to_every_platform():
    naptan = load_naptan(ROOT)
    extras, levels, pathways = station_pathways(ROOT, naptan)
    assert {row["level_id"] for row in levels} == {
        "qmc-street", "qmc-viaduct", "not-street", "not-concourse", "not-bridge",
    }
    by_parent = {}
    for extra in extras:
        by_parent.setdefault(extra["parent_station"], {"entrances": [], "nodes": []})
        if int(extra["location_type"]) == 2:
            by_parent[extra["parent_station"]]["entrances"].append(extra["stop_id"])

    qmc_platforms = [p["atco"] for p in naptan["queen-s-medical-centre"]["platforms"]]
    not_platforms = [p["atco"] for p in naptan["nottingham-station"]["platforms"]]
    failures = every_entrance_reaches_every_platform(
        pathways,
        by_parent["9400ZZNOQMC"]["entrances"] + by_parent["9400ZZNONOT"]["entrances"],
        qmc_platforms + not_platforms,
    )
    # An entrance only needs to reach platforms of its own station.
    qmc_fail = every_entrance_reaches_every_platform(
        pathways, by_parent["9400ZZNOQMC"]["entrances"], qmc_platforms
    )
    not_fail = every_entrance_reaches_every_platform(
        pathways, by_parent["9400ZZNONOT"]["entrances"], not_platforms
    )
    assert qmc_fail == []
    assert not_fail == []
    # Cross-station links must not appear.
    assert failures  # QMC entrances cannot reach Nottingham Station platforms

    modes = {row["pathway_id"]: int(row["pathway_mode"]) for row in pathways}
    assert modes["qmc-south-road-lift"] == 5
    assert modes["qmc-south-road-stairs"] == 2
    assert modes["qmc-science-lift"] == 5
    assert modes["qmc-science-stairs"] == 2
    assert modes["not-station-street-lift"] == 5
    assert modes["not-station-street-stairs"] == 2
    assert modes["not-bridge-concourse-escalator"] == 4
    assert all(int(row["is_bidirectional"]) == 1 for row in pathways)
    # Vertical lifts share a horizontal position, so length is left blank rather than invented.
    lifts = [row for row in pathways if row["pathway_id"].endswith("-lift") and row["pathway_id"] != "not-bridge-concourse-lift"]
    assert lifts and all(row["length"] == "" for row in lifts)
    assert all(row["stair_count"] == "" for row in pathways if int(row["pathway_mode"]) == 2)
    # Exit sign wording is held back until a local survey confirms it.
    assert all((row.get("signposted_as") or "") == "" for row in pathways)


def test_config_rows_have_provenance_and_licence_columns():
    access = load_station_access(ROOT)
    for table in ("levels", "entrances", "nodes", "pathways"):
        assert access[table], table
        for row in access[table]:
            assert row.get("provenance"), (table, row)
            assert row.get("licence"), (table, row)


def test_pathway_builder_resolves_platform_tokens():
    naptan = load_naptan(ROOT)
    rows = build_pathway_rows(load_station_access(ROOT), naptan)
    by_id = {row["pathway_id"]: row for row in rows}
    assert by_id["qmc-platform-sw"]["from_stop_id"] == "9400ZZNOQMC2"
    assert by_id["qmc-platform-ne"]["from_stop_id"] == "9400ZZNOQMC1"
    assert by_id["not-platform-n"]["from_stop_id"] == "9400ZZNONOT1"
    assert by_id["not-platform-s"]["from_stop_id"] == "9400ZZNONOT2"
