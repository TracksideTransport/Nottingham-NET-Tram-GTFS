"""Build GTFS Fares v2 files from the community-maintained fare catalogue."""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

from net_gtfs.gtfs_io import read_community, read_config, read_gtfs, write_gtfs

MEDIA = {
    "contactless": ("Contactless card", 3),
    "machine": ("Ticket vending machine", 1),
    "app": ("NETGO! app", 4),
    "robin_hood": ("Robin Hood PAYG card", 2),
    "pass": ("Concessionary pass", 2),
}
RIDERS = {
    "adult": "Adult",
    "child": "Child (5-18)",
    "student": "Student",
    "under22": "Under 22 (Nottinghamshire resident)",
    "child_under5": "Child under 5 (free)",
    "family": "Family group",
    "concession_city": "Nottingham City or County concessionary pass",
    "concession_mobility": "Mobility pass",
    "concession_other": "Out-of-area concessionary pass",
}
CURRENCY = "GBP"
OFFPEAK = "offpeak"
FARE_SERVICES = {
    "community_weekdays": (1, 1, 1, 1, 1, 0, 0),
    "community_saturday": (0, 0, 0, 0, 0, 1, 0),
    "community_sunday": (0, 0, 0, 0, 0, 0, 1),
}


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _feed_window(root: Path) -> tuple[str, str]:
    feed = read_config(root, "feed")[0]
    return feed["feed_start_date"], feed["feed_end_date"]


def ensure_fare_calendar(root: Path) -> None:
    """Append the three community day-type services used by ``timeframes.txt``.

    These service ids are not used by trips; they only describe when a fare timeframe applies.
    They are written after the TNDS calendar so they are not overwritten.
    """
    start, end = _feed_window(root)
    existing = {row["service_id"] for row in read_gtfs(root, "calendar.txt")}
    rows = read_gtfs(root, "calendar.txt")
    fields = ["service_id", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
              "start_date", "end_date"]
    if not rows:
        # No TNDS calendar yet: still write the fare services so a partial build validates.
        rows = []
    for sid, days in FARE_SERVICES.items():
        if sid in existing:
            continue
        row = {"service_id": sid, "start_date": start, "end_date": end}
        for name, flag in zip(["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"], days):
            row[name] = flag
        rows.append(row)
    write_gtfs(root, "calendar.txt", fields, rows)


def build_fares(root: Path) -> None:
    """Write Fares v2 files from ``data/community/fares.csv`` and ``timeframes.csv``."""
    fares = read_community(root, "fares")
    timeframes = read_community(root, "timeframes")
    zones = sorted({row["zone_id"] for row in read_config(root, "stops") if row.get("zone_id")})

    media_rows = [{"fare_media_id": key, "fare_media_name": name, "fare_media_type": typ}
                  for key, (name, typ) in MEDIA.items()]
    write_gtfs(root, "fare_media.txt", ["fare_media_id", "fare_media_name", "fare_media_type"], media_rows)

    rider_rows = []
    for key, name in RIDERS.items():
        rider_rows.append({
            "rider_category_id": key, "rider_category_name": name,
            "is_default_fare_category": 1 if key == "adult" else 0,
        })
    write_gtfs(root, "rider_categories.txt",
               ["rider_category_id", "rider_category_name", "is_default_fare_category"], rider_rows)

    product_rows = []
    for row in fares:
        pid = f"{row['product']}_{row['rider_category']}_{row['media']}"
        product_rows.append({
            "fare_product_id": pid,
            "fare_product_name": f"{row['product'].replace('_', ' ').title()} — {RIDERS[row['rider_category']]}",
            "rider_category_id": row["rider_category"],
            "fare_media_id": row["media"],
            "amount": f"{float(row['amount_gbp']):.2f}",
            "currency": CURRENCY,
        })
    write_gtfs(root, "fare_products.txt",
               ["fare_product_id", "fare_product_name", "rider_category_id", "fare_media_id", "amount", "currency"],
               product_rows)

    write_gtfs(root, "areas.txt", ["area_id", "area_name"],
               [{"area_id": _slug(z), "area_name": z} for z in zones])

    write_gtfs(root, "timeframes.txt", ["timeframe_group_id", "start_time", "end_time", "service_id"],
               [{"timeframe_group_id": t["timeframe_group_id"], "start_time": t["start_time"],
                 "end_time": t["end_time"], "service_id": t["service_id"]} for t in timeframes])

    leg_rows: list[dict] = []
    for row in fares:
        pid = f"{row['product']}_{row['rider_category']}_{row['media']}"
        if row["product"] == "short_hop":
            for zone in zones:
                leg_rows.append({"leg_group_id": "shorthop", "from_area_id": _slug(zone), "to_area_id": _slug(zone),
                                 "from_timeframe_group_id": "", "fare_product_id": pid, "rule_priority": 1})
        elif row["product"] in ("single", "payg_single"):
            leg_rows.append({"leg_group_id": "single", "from_area_id": "", "to_area_id": "",
                             "from_timeframe_group_id": "", "fare_product_id": pid, "rule_priority": 0})
        elif row["product"] == "concession_free" and row["rider_category"] == "concession_city":
            leg_rows.append({"leg_group_id": "concession", "from_area_id": "", "to_area_id": "",
                             "from_timeframe_group_id": OFFPEAK, "fare_product_id": pid, "rule_priority": 0})
        elif row["product"] == "concession_free" and row["rider_category"] == "concession_mobility":
            leg_rows.append({"leg_group_id": "concession", "from_area_id": "", "to_area_id": "",
                             "from_timeframe_group_id": "", "fare_product_id": pid, "rule_priority": 0})
    write_gtfs(root, "fare_leg_rules.txt",
               ["leg_group_id", "from_area_id", "to_area_id", "from_timeframe_group_id", "fare_product_id", "rule_priority"],
               leg_rows)
    ensure_fare_calendar(root)
