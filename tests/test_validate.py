"""Internal validator: equal consecutive times are valid; decreasing times are not."""

from pathlib import Path

from net_gtfs.validate import validate_feed
from net_gtfs.gtfs_io import write_gtfs


def _minimal_feed(root: Path, departures: list[str]) -> None:
    write_gtfs(root, "agency.txt", ["agency_id", "agency_name", "agency_timezone"],
               [{"agency_id": "NET", "agency_name": "NET", "agency_timezone": "Europe/London"}])
    write_gtfs(root, "routes.txt", ["route_id", "agency_id", "route_type"],
               [{"route_id": "1", "agency_id": "NET", "route_type": "0"}])
    write_gtfs(root, "calendar.txt", ["service_id", "monday", "start_date", "end_date"],
               [{"service_id": "S", "monday": 1, "start_date": "20260818", "end_date": "20270818"}])
    write_gtfs(root, "stops.txt", ["stop_id", "stop_lat", "stop_lon"],
               [{"stop_id": "A", "stop_lat": "52.95", "stop_lon": "-1.15"},
                {"stop_id": "B", "stop_lat": "52.96", "stop_lon": "-1.16"}])
    write_gtfs(root, "shapes.txt", ["shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence"],
               [{"shape_id": "1_0", "shape_pt_lat": "52.95", "shape_pt_lon": "-1.15", "shape_pt_sequence": 1},
                {"shape_id": "1_0", "shape_pt_lat": "52.96", "shape_pt_lon": "-1.16", "shape_pt_sequence": 2}])
    write_gtfs(root, "feed_info.txt", ["feed_publisher_name", "feed_lang"],
               [{"feed_publisher_name": "test", "feed_lang": "en"}])
    write_gtfs(root, "trips.txt", ["route_id", "service_id", "trip_id", "shape_id"],
               [{"route_id": "1", "service_id": "S", "trip_id": "t1", "shape_id": "1_0"}])
    write_gtfs(root, "stop_times.txt",
               ["trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence"],
               [{"trip_id": "t1", "arrival_time": departures[0], "departure_time": departures[0],
                 "stop_id": "A", "stop_sequence": 1},
                {"trip_id": "t1", "arrival_time": departures[1], "departure_time": departures[1],
                 "stop_id": "B", "stop_sequence": 2}])


def test_equal_consecutive_times_are_allowed(tmp_path):
    _minimal_feed(tmp_path, ["07:00:00", "07:00:00"])
    assert validate_feed(tmp_path) == []


def test_decreasing_times_are_an_error(tmp_path):
    _minimal_feed(tmp_path, ["07:10:00", "07:00:00"])
    errors = validate_feed(tmp_path)
    assert any("decrease" in e for e in errors)
