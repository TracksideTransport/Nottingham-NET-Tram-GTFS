"""Community fares catalogue and Fares v2 builder."""

import csv
from pathlib import Path

from net_gtfs.fares import build_fares, ensure_fare_calendar
from net_gtfs.package import write_metadata

ROOT = Path(__file__).resolve().parent.parent


def _read(name):
    return list(csv.DictReader((ROOT / "build" / "gtfs" / name).open(encoding="utf-8")))


def test_catalogue_is_marked_community():
    rows = list(csv.DictReader((ROOT / "data" / "community" / "fares.csv").open(encoding="utf-8")))
    assert rows and all(r["source"] == "community" for r in rows)
    assert all(r["last_verified"] for r in rows)
    assert all(r["amount_gbp"] for r in rows)


def test_prices_match_community_catalogue():
    build_fares(ROOT)
    cfg = {(r["product"], r["rider_category"], r["media"]): f"{float(r['amount_gbp']):.2f}"
           for r in csv.DictReader((ROOT / "data" / "community" / "fares.csv").open(encoding="utf-8"))}
    prods = {p["fare_product_id"]: p["amount"] for p in _read("fare_products.txt")}
    for (product, rider, media), amount in cfg.items():
        assert prods[f"{product}_{rider}_{media}"] == amount


def test_short_hop_is_within_zone_and_higher_priority():
    build_fares(ROOT)
    legs = _read("fare_leg_rules.txt")
    short = [r for r in legs if r["leg_group_id"] == "shorthop"]
    singles = [r for r in legs if r["leg_group_id"] == "single"]
    assert short and all(r["from_area_id"] == r["to_area_id"] and r["from_area_id"] for r in short)
    assert all(int(r["rule_priority"]) == 1 for r in short)
    assert all(r["from_area_id"] == "" and r["to_area_id"] == "" for r in singles)


def test_concession_city_is_offpeak_and_mobility_is_anytime():
    build_fares(ROOT)
    products = {p["fare_product_id"]: p for p in _read("fare_products.txt")}
    assert products["concession_free_concession_city_pass"]["amount"] == "0.00"
    assert products["concession_free_concession_mobility_pass"]["amount"] == "0.00"
    concession = [r for r in _read("fare_leg_rules.txt") if r["leg_group_id"] == "concession"]
    by_product = {r["fare_product_id"]: r["from_timeframe_group_id"] for r in concession}
    assert by_product["concession_free_concession_city_pass"] == "offpeak"
    assert by_product["concession_free_concession_mobility_pass"] == ""


def test_timeframe_service_ids_exist_in_calendar():
    write_metadata(ROOT)
    build_fares(ROOT)
    ensure_fare_calendar(ROOT)
    services = {r["service_id"] for r in _read("calendar.txt")}
    frames = _read("timeframes.txt")
    assert frames
    for row in frames:
        assert row["service_id"] in services
    assert {"community_weekdays", "community_saturday", "community_sunday"} <= services


def test_no_copied_page_prose_in_catalogue():
    text = (ROOT / "data" / "community" / "fares.csv").read_text(encoding="utf-8").lower()
    for banned in ("click here", "<div", "buy online", "terms and conditions"):
        assert banned not in text
