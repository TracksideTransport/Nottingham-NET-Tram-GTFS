"""TNDS TransXChange importer against the synthetic mini fixture (no live TNDS file)."""

import datetime as dt
from pathlib import Path

from net_gtfs.tnds_import import bank_holidays, expand, operating_dates, parse_txc, build, service_calendar

ROOT = Path(__file__).resolve().parent.parent
MINI = ROOT / "tests" / "fixtures" / "tnds" / "mini_net.xml"


def test_mini_fixture_parses_two_journeys():
    txc = parse_txc(MINI)
    trips = expand(txc)
    assert txc["operator"]["noc"] == "NEXT"
    assert txc["mode"] == "bus"  # as declared in the file; NET is a tram
    assert len(trips) == 2
    assert trips[0]["depart"] == "06:04:00"
    # 7 min 30 s run time, no wait
    assert trips[0]["stop_times"][1][1] - trips[0]["stop_times"][0][1] == 7 * 60 + 30


def test_weekday_journey_skips_christmas_and_boxing_day():
    txc = parse_txc(MINI)
    trips = expand(txc)
    weekday = next(t for t in trips if t["code"] == "VJ1")
    dates = operating_dates(weekday["profile"], dt.date(2026, 12, 24), dt.date(2026, 12, 28))
    assert dt.date(2026, 12, 24) in dates  # Thursday
    assert dt.date(2026, 12, 25) not in dates
    assert dt.date(2026, 12, 26) not in dates


def test_sunday_journey_is_added_on_christmas_day():
    txc = parse_txc(MINI)
    trips = expand(txc)
    sunday = next(t for t in trips if t["code"] == "VJ2")
    dates = operating_dates(sunday["profile"], dt.date(2026, 12, 20), dt.date(2026, 12, 28))
    assert dt.date(2026, 12, 20) in dates  # Sunday
    assert dt.date(2026, 12, 25) in dates  # Christmas Day (Friday) from DaysOfOperation


def test_england_bank_holiday_names():
    days = bank_holidays(2026)
    assert dt.date(2026, 12, 25) in days["ChristmasDay"]
    assert dt.date(2026, 12, 26) in days["BoxingDay"]
    assert dt.date(2026, 4, 3) in days["GoodFriday"]


def test_build_writes_trips_for_the_mini_fixture(tmp_path):
    txc = parse_txc(MINI)
    trips = expand(txc)
    out = tmp_path / "gtfs"
    stats = build(txc, trips, dt.date(2026, 8, 18), dt.date(2027, 8, 18), out, None, ROOT)
    assert stats["trips"] == 2
    assert (out / "trips.txt").exists()
    assert (out / "stop_times.txt").exists()
    assert (out / "calendar.txt").exists()


def test_service_calendar_majority_weekday_plus_exceptions():
    start, end = dt.date(2026, 8, 17), dt.date(2026, 9, 6)  # three of each weekday
    dates = {start + dt.timedelta(days=i) for i in range((end - start).days + 1)
             if (start + dt.timedelta(days=i)).weekday() < 5}
    pattern, ex = service_calendar(dates, start, end)
    assert pattern == [1, 1, 1, 1, 1, 0, 0]
    assert ex == []
    # Drop one Friday: the Friday bit stays on and that date is a removed exception.
    dates.remove(dt.date(2026, 8, 21))
    pattern, ex = service_calendar(dates, start, end)
    assert pattern == [1, 1, 1, 1, 1, 0, 0]
    assert (dt.date(2026, 8, 21), 2) in ex
