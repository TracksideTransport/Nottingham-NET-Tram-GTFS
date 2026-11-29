"""Build a GTFS timetable from the NET TransXChange file in the Traveline National Dataset.

Input is ``notts_NEXT_TRAM_NETTRAM.xml`` (East Midlands, operator ``NEXT``, service ``NETTRAM``, line
``TRAM``, TransXChange 2.1). Output is ``trips.txt``, ``stop_times.txt``, ``calendar.txt`` and
``calendar_dates.txt``. With ``--base`` the other feed files (agency, stops, routes, shapes and so on) are
copied from an existing build so the result can be validated as a whole feed.

Source data: Traveline National Dataset, Open Government Licence v3.0.
This module is the timetable stage of ``python -m net_gtfs build --tnds FILE``.

Usage::

    python -m net_gtfs.tnds_import FILE.xml --summary
    python -m net_gtfs.tnds_import FILE.xml --out OUT/build/gtfs --base build/gtfs --start 2026-11-28 --end 2027-08-18
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
import shutil
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

WEEKDAYS = {
    "Monday": [0], "Tuesday": [1], "Wednesday": [2], "Thursday": [3], "Friday": [4], "Saturday": [5], "Sunday": [6],
    "MondayToFriday": [0, 1, 2, 3, 4], "MondayToSaturday": [0, 1, 2, 3, 4, 5], "MondayToSunday": list(range(7)),
    "NotSaturday": [0, 1, 2, 3, 4, 6], "Weekend": [5, 6],
}
CAL_COLUMNS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
AFTER_MIDNIGHT_CUTOFF = 4 * 3600  # journeys filed as 00:xx-03:xx belong to the end of the service day


# --- England and Wales bank holidays, named as TransXChange names them --------------------------------

def easter(year: int) -> dt.date:
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return dt.date(year, month, day + 1)


def _nth_monday(year: int, month: int, n: int) -> dt.date:
    d = dt.date(year, month, 1)
    d += dt.timedelta(days=(0 - d.weekday()) % 7)
    return d + dt.timedelta(weeks=n - 1)


def _last_monday(year: int, month: int) -> dt.date:
    d = dt.date(year, month + 1, 1) - dt.timedelta(days=1) if month < 12 else dt.date(year, 12, 31)
    return d - dt.timedelta(days=d.weekday())


def bank_holidays(year: int) -> dict[str, list[dt.date]]:
    """Named England and Wales bank holidays, including substitute days, for one calendar year."""
    ny, xmas, boxing = dt.date(year, 1, 1), dt.date(year, 12, 25), dt.date(year, 12, 26)
    out = {
        "NewYearsDay": [ny], "GoodFriday": [easter(year) - dt.timedelta(days=2)],
        "EasterMonday": [easter(year) + dt.timedelta(days=1)], "MayDay": [_nth_monday(year, 5, 1)],
        "SpringBank": [_last_monday(year, 5)], "LateSummerBankHolidayNotScotland": [_last_monday(year, 8)],
        "ChristmasDay": [xmas], "BoxingDay": [boxing],
        "NewYearsDayHoliday": [], "ChristmasDayHoliday": [], "BoxingDayHoliday": [],
    }
    if ny.weekday() >= 5:
        out["NewYearsDayHoliday"].append(ny + dt.timedelta(days=(7 - ny.weekday())))
    if xmas.weekday() >= 5:
        out["ChristmasDayHoliday"].append(dt.date(year, 12, 27))
    if boxing.weekday() >= 5:
        out["BoxingDayHoliday"].append(dt.date(year, 12, 28))
    out["HolidayMondays"] = out["EasterMonday"] + out["MayDay"] + out["SpringBank"] + out["LateSummerBankHolidayNotScotland"]
    out["DisplacementHolidays"] = out["NewYearsDayHoliday"] + out["ChristmasDayHoliday"] + out["BoxingDayHoliday"]
    out["AllBankHolidays"] = sorted({d for k, v in out.items() if k not in ("HolidayMondays", "DisplacementHolidays") for d in v})
    return out


def holiday_dates(name: str, start: dt.date, end: dt.date) -> set[dt.date]:
    dates: set[dt.date] = set()
    for year in range(start.year, end.year + 1):
        dates.update(bank_holidays(year).get(name, []))
    return {d for d in dates if start <= d <= end}


# --- parsing -------------------------------------------------------------------------------------------

def _strip(root: ET.Element) -> ET.Element:
    for el in root.iter():
        el.tag = el.tag.split("}", 1)[-1]
    return root


def _text(el, path: str, default: str = "") -> str:
    found = el.find(path) if el is not None else None
    return (found.text or "").strip() if found is not None and found.text else default


def parse_duration(value: str) -> int:
    m = re.fullmatch(r"P(?:\d+D)?T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value or "PT0S")
    return sum(int(x or 0) * f for x, f in zip(m.groups(), (3600, 60, 1))) if m else 0


def fmt(seconds: int) -> str:
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def parse_time(value: str) -> int:
    h, m, *s = (int(x) for x in value.split(":"))
    return h * 3600 + m * 60 + (s[0] if s else 0)


def _dates(node) -> set[dt.date]:
    out: set[dt.date] = set()
    for rng in node.findall("DateRange") if node is not None else []:
        a = dt.date.fromisoformat(_text(rng, "StartDate"))
        b = dt.date.fromisoformat(_text(rng, "EndDate") or _text(rng, "StartDate"))
        while a <= b:
            out.add(a)
            a += dt.timedelta(days=1)
    return out


def parse_profile(vj: ET.Element) -> dict:
    prof = vj.find("OperatingProfile")
    out = {"days": set(), "holidays_only": False, "bh_on": set(), "bh_off": set(), "dates_on": set(), "dates_off": set()}
    if prof is None:
        return out
    rdt = prof.find("RegularDayType")
    if rdt is not None:
        out["holidays_only"] = rdt.find("HolidaysOnly") is not None
        for c in rdt.findall("DaysOfWeek/*"):
            out["days"].update(WEEKDAYS.get(c.tag, []))
    for kind, key in (("DaysOfOperation", "bh_on"), ("DaysOfNonOperation", "bh_off")):
        out[key].update(c.tag for c in prof.findall(f"BankHolidayOperation/{kind}/*"))
    out["dates_on"] = _dates(prof.find("SpecialDaysOperation/DaysOfOperation"))
    out["dates_off"] = _dates(prof.find("SpecialDaysOperation/DaysOfNonOperation"))
    return out


def parse_txc(path: Path) -> dict:
    root = _strip(ET.parse(path).getroot())
    service = root.find("Services/Service")
    sections = {}
    for sec in root.iter("JourneyPatternSection"):
        sections[sec.get("id")] = [{
            "from": _text(l, "From/StopPointRef"), "to": _text(l, "To/StopPointRef"), "run": parse_duration(_text(l, "RunTime")),
            "from_wait": parse_duration(_text(l, "From/WaitTime")), "to_wait": parse_duration(_text(l, "To/WaitTime")),
            "pick_up": _text(l, "From/Activity") in ("pickUp", "pickUpAndSetDown"),
            "set_down": _text(l, "To/Activity") in ("setDown", "pickUpAndSetDown") or _text(l, "To/Activity") == "",
        } for l in sec.findall("JourneyPatternTimingLink")]
    patterns = {jp.get("id"): {"sections": [e.text.strip() for e in jp.findall("JourneyPatternSectionRefs")],
                               "direction": _text(jp, "Direction"), "dest": _text(jp, "DestinationDisplay")}
                for jp in root.iter("JourneyPattern")}
    journeys = [{"code": _text(v, "VehicleJourneyCode"), "pattern": _text(v, "JourneyPatternRef"), "depart": _text(v, "DepartureTime"),
                 "profile": parse_profile(v)} for v in root.iter("VehicleJourney")]
    op = root.find("Operators/Operator")
    return {
        "source": root.get("FileName", path.name), "schema": root.get("SchemaVersion"), "created": root.get("CreationDateTime"),
        "modified": root.get("ModificationDateTime"), "revision": root.get("RevisionNumber"),
        "operator": {"noc": _text(op, "NationalOperatorCode"), "name": _text(op, "TradingName"), "licence": _text(op, "LicenceNumber")},
        "service_code": _text(service, "ServiceCode"), "mode": _text(service, "Mode"),
        "lines": [_text(l, "LineName") for l in service.findall("Lines/Line")],
        "start": _text(service, "OperatingPeriod/StartDate"), "end": _text(service, "OperatingPeriod/EndDate"),
        "stops": {r.findtext("StopPointRef"): (r.findtext("CommonName") or "").strip() for r in root.iter("AnnotatedStopPointRef")},
        "sections": sections, "patterns": patterns, "journeys": journeys,
    }


def expand(txc: dict) -> list[dict]:
    """One dict per vehicle journey with (atco, arrival, departure, pick_up, set_down) per stop."""
    trips = []
    for j in txc["journeys"]:
        pat = txc["patterns"][j["pattern"]]
        links = [l for ref in pat["sections"] for l in txc["sections"][ref]]
        t = parse_time(j["depart"])
        shifted = t < AFTER_MIDNIGHT_CUTOFF
        if shifted:
            t += 24 * 3600
        stops = [[links[0]["from"], t, t, links[0]["pick_up"], False]]
        for i, l in enumerate(links):
            arr = t + l["run"]
            wait = l["to_wait"] + (links[i + 1]["from_wait"] if i + 1 < len(links) else 0)
            stops.append([l["to"], arr, arr + wait, True, True])
            t = arr + wait
        trips.append({**j, "direction": pat["direction"], "dest": pat["dest"], "after_midnight": shifted, "stop_times": stops})
    return trips


# --- operating dates -----------------------------------------------------------------------------------

def operating_dates(profile: dict, start: dt.date, end: dt.date, displacement_replaces_weekday: bool = True) -> set[dt.date]:
    days = set()
    if not profile["holidays_only"]:
        d = start
        while d <= end:
            if d.weekday() in profile["days"]:
                days.add(d)
            d += dt.timedelta(days=1)
    off = set().union(*(holiday_dates(n, start, end) for n in profile["bh_off"])) if profile["bh_off"] else set()
    on = set().union(*(holiday_dates(n, start, end) for n in profile["bh_on"])) if profile["bh_on"] else set()
    if displacement_replaces_weekday:
        # The weekday file lists the named holidays it skips but not the substitute days, so a substitute
        # Monday would otherwise run the weekday and the Sunday timetables together.
        sub = holiday_dates("DisplacementHolidays", start, end)
        days -= {d for d in sub if d not in on}
    days -= off
    days |= on
    days |= {d for d in profile["dates_on"] if start <= d <= end}
    days -= profile["dates_off"]
    return days


def service_calendar(dates: set[dt.date], start: dt.date, end: dt.date) -> tuple[list[int], list[tuple[dt.date, int]]]:
    """Weekly pattern (majority weekday) plus calendar_dates exceptions that reproduce ``dates`` exactly."""
    pattern = []
    for wd in range(7):
        in_window = [start + dt.timedelta(days=i) for i in range((end - start).days + 1) if (start + dt.timedelta(days=i)).weekday() == wd]
        ran = sum(1 for d in in_window if d in dates)
        pattern.append(1 if in_window and ran * 2 > len(in_window) else 0)
    ex = []
    d = start
    while d <= end:
        want, have = d in dates, bool(pattern[d.weekday()])
        if want and not have:
            ex.append((d, 1))
        elif have and not want:
            ex.append((d, 2))
        d += dt.timedelta(days=1)
    return pattern, ex


def route_for(trip: dict, exclusive: dict[str, str]) -> str:
    hit = Counter(exclusive[a] for a, *_ in trip["stop_times"] if a in exclusive)
    return hit.most_common(1)[0][0] if hit else "1"


def exclusive_stops(route_stops_csv: Path, stop_atco_csv: Path) -> dict[str, str]:
    """Platform ATCO -> route id for stops used by only one of the repo's two routes (as 9400ZZNO codes)."""
    key_atco = {r["stop_key"]: r["atco"] for r in csv.DictReader(stop_atco_csv.open(encoding="utf-8"))}
    by_stop = defaultdict(set)
    for r in csv.DictReader(route_stops_csv.open(encoding="utf-8")):
        by_stop[r["stop_key"]].add(r["route_id"])
    out = {}
    for k, routes in by_stop.items():
        if len(routes) == 1 and k in key_atco:
            base = "9400" + key_atco[k][4:]
            for suffix in ("", "1", "2"):
                out[base + suffix] = next(iter(routes))
    return out


def build(txc: dict, trips: list[dict], start: dt.date, end: dt.date, out: Path, base: Path | None, repo: Path, displacement: bool = True) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    if base:
        for f in base.glob("*.txt"):
            dest = out / f.name
            if f.name in ("trips.txt", "stop_times.txt", "calendar.txt", "calendar_dates.txt", "frequencies.txt"):
                continue
            if f.resolve() == dest.resolve():
                continue
            shutil.copy(f, dest)
    excl = exclusive_stops(repo / "data/config/route_stops.csv", repo / "data/config/stop_atco.csv")
    shape = {}
    shapes_src = out / "shapes.txt"
    if not shapes_src.exists() and base:
        shapes_src = base / "shapes.txt"
    if shapes_src.exists():
        ids = {r["shape_id"] for r in csv.DictReader(shapes_src.open(encoding="utf-8"))}
        for sid in ids:
            if "_" in sid:
                rid, did = sid.split("_", 1)
                shape[(rid, did)] = sid
    if base and (base / "trips.txt").exists():
        c = Counter((r["route_id"], r["direction_id"], r["shape_id"]) for r in csv.DictReader((base / "trips.txt").open(encoding="utf-8")))
        for (rid, did, sid), _ in c.most_common():
            shape.setdefault((rid, did), sid)
    services, calendars = {}, {}
    kept = []
    for tr in trips:
        dates = operating_dates(tr["profile"], start, end, displacement)
        if not dates:
            continue
        key = tuple(sorted(dates))
        if key not in services:
            services[key] = f"TNDS{len(services) + 1}"
            calendars[services[key]] = service_calendar(dates, start, end)
        tr["service_id"], tr["route_id"] = services[key], route_for(tr, excl)
        kept.append(tr)
    with (out / "calendar.txt").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["service_id", *CAL_COLUMNS, "start_date", "end_date"])
        for sid, (pat, _) in calendars.items():
            w.writerow([sid, *pat, start.strftime("%Y%m%d"), end.strftime("%Y%m%d")])
    with (out / "calendar_dates.txt").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["service_id", "date", "exception_type"])
        for sid, (_, ex) in calendars.items():
            for d, e in ex:
                w.writerow([sid, d.strftime("%Y%m%d"), e])
    with (out / "trips.txt").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["route_id", "service_id", "trip_id", "trip_headsign", "direction_id", "shape_id"])
        for tr in kept:
            did = "1" if tr["direction"] == "outbound" else "0"  # TXC outbound = towards Hucknall / Phoenix Park = repo direction 1
            rid = tr["route_id"] if tr["route_id"] != "?" else "1"
            w.writerow([rid, tr["service_id"], f"tnds-{tr['code']}", tr["dest"], did, shape.get((rid, did), "")])
    with (out / "stop_times.txt").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence", "timepoint", "pickup_type", "drop_off_type"])
        for tr in kept:
            for seq, (atco, arr, dep, pu, sd) in enumerate(tr["stop_times"], 1):
                w.writerow([f"tnds-{tr['code']}", fmt(arr), fmt(dep), atco, seq, 1, 0 if pu else 1, 0 if sd else 1])
    return {"trips": len(kept), "service_ids": len(services), "route_unresolved": sum(1 for t in kept if t["route_id"] == "?")}


def summary(txc: dict, trips: list[dict]) -> dict:
    profiles = Counter(json.dumps({k: sorted(map(str, v)) if isinstance(v, set) else v for k, v in t["profile"].items()}, sort_keys=True)[:400] for t in trips)
    return {
        "file": txc["source"], "schema": txc["schema"], "created": txc["created"], "revision": txc["revision"],
        "operator": txc["operator"], "service": txc["service_code"], "mode": txc["mode"], "lines": txc["lines"],
        "valid": [txc["start"], txc["end"]], "journeys": len(trips), "patterns_used": len({t["pattern"] for t in trips}),
        "stop_points": len(txc["stops"]), "stops_used": len({a for t in trips for a, *_ in t["stop_times"]}),
        "after_midnight_journeys": sum(t["after_midnight"] for t in trips), "distinct_operating_profiles": len(profiles),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("xml", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--base", type=Path, help="existing build/gtfs to copy agency, stops, routes and shapes from")
    ap.add_argument("--repo", type=Path, default=Path("."))
    ap.add_argument("--start", type=dt.date.fromisoformat, default=dt.date(2026, 8, 18))
    ap.add_argument("--end", type=dt.date.fromisoformat, default=dt.date(2027, 8, 18))
    ap.add_argument("--no-displacement-fix", action="store_true")
    ap.add_argument("--summary", action="store_true")
    a = ap.parse_args(argv)
    txc = parse_txc(a.xml)
    trips = expand(txc)
    print(json.dumps(summary(txc, trips), indent=2))
    if a.out and not a.summary:
        print(json.dumps(build(txc, trips, a.start, a.end, a.out, a.base, a.repo, not a.no_displacement_fix), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
