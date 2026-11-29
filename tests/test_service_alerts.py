"""Service-alert collector: lifecycle, time zones, redaction, and the HTTP server."""

from __future__ import annotations

import io
import json
import logging
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from email.message import EmailMessage
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from net_gtfs.alert_matching import (
    CANCELLATION_MARGIN,
    DEFAULT_DISRUPTION_CAP_HOURS,
    DISRUPTION_CAP,
    LONDON,
    cause_for,
    clock_on_service_day,
    closure_stop_pairs,
    disruption_end,
    effect_for,
    informed_entities,
    load_network,
    parse_departures,
    posix_seconds,
    service_day_bounds,
    timetable_end,
    timetable_range,
)
from net_gtfs.service_alerts import (
    FIRESTORE_COLLECTION_URL,
    USER_AGENT,
    AlertCache,
    CollectionError,
    FirestoreAuthError,
    FirestoreSchemaError,
    StatusPost,
    build_service_feed,
    classify,
    collect_once,
    fetch_firestore_documents,
    health_payload,
    main,
    make_handler,
    parse_document,
    parse_documents,
    refresh_cache,
    select_active,
    validate_disruption_cap_hours,
    validate_interval,
)

ROOT = Path(__file__).resolve().parent.parent
NETWORK = load_network(ROOT / "data" / "config")
STAFF_EMAIL = "staff@example.test"


def test_informed_entities_use_naptan_parent_stations() -> None:
    assert NETWORK.stop_id("nottingham-station") == "9400ZZNONOT"
    assert NETWORK.stop_id("queen-s-medical-centre") == "9400ZZNOQMC"
    assert NETWORK.stop_id("toton-lane") == "9400ZZNOTOT"
    assert all(stop_id.startswith("9400ZZNO") and len(stop_id) == 11 for stop_id in NETWORK.atco.values())
    assert all(not stop_id.startswith(("3300", "3390")) for stop_id in NETWORK.atco.values())


def _post(
    when: datetime,
    *,
    priority: int,
    title: str = "Service Status",
    subtitle: str = "",
    message: str = "",
    doc_id: str = "post",
) -> StatusPost:
    return StatusPost(doc_id, when, title, subtitle, message, priority)


def _doc(
    doc_id: str,
    created: str,
    *,
    title: str = "Service Status",
    subtitle: str = "All Lines Running",
    message: str = "Trams are running to all stops.",
    priority: int = 3,
    created_by: str | None = None,
) -> dict:
    fields: dict = {
        "created": {"timestampValue": created},
        "title": {"stringValue": title},
        "subtitle": {"stringValue": subtitle},
        "message": {"stringValue": message},
        "priority": {"integerValue": str(priority)},
    }
    if created_by is not None:
        fields["createdBy"] = {"stringValue": created_by}
    return {
        "name": f"projects/net-go-live/databases/(default)/documents/service-status/{doc_id}",
        "fields": fields,
    }


class _Response:
    def __init__(self, payload: dict, content_type: str = "application/json") -> None:
        self._body = json.dumps(payload).encode()
        self.headers = EmailMessage()
        self.headers.set_type(content_type)

    def read(self, limit: int = -1) -> bytes:
        return self._body[:limit] if limit >= 0 else self._body

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False


class _Opener:
    def __init__(self, response=None, error: Exception | None = None) -> None:
        self.response = response
        self.error = error
        self.requests = []

    def open(self, request, timeout=None):  # type: ignore[no-untyped-def]
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        return self.response


def test_firestore_url_is_keyless_and_only_service_status() -> None:
    opener = _Opener(_Response({"documents": []}))
    assert fetch_firestore_documents(opener=opener, sleep=lambda _seconds: None) == []
    url = opener.requests[0].full_url
    assert url.startswith(FIRESTORE_COLLECTION_URL)
    assert "service-status" in url
    assert "orderBy=created+desc" in url or "orderBy=created%20desc" in url
    lowered = url.lower()
    assert "key=" not in lowered
    assert "aiza" not in lowered
    for forbidden in ("/users", "/sales", "/products-v2", "products-v2"):
        assert forbidden not in lowered
    agent = opener.requests[0].get_header("User-agent")
    assert "Nottingham-NET-Tram-GTFS/alerts" in agent
    assert "https://github.com/TracksideTransport/Nottingham-NET-Tram-GTFS" in agent
    assert USER_AGENT == agent or USER_AGENT in agent


def test_transient_firestore_errors_back_off_then_succeed() -> None:
    calls = {"n": 0}

    class Flaky:
        def open(self, request, timeout=None):  # type: ignore[no-untyped-def]
            calls["n"] += 1
            if calls["n"] < 3:
                raise urllib.error.URLError("timed out")
            return _Response({"documents": []})

    delays: list[float] = []
    assert fetch_firestore_documents(opener=Flaky(), sleep=delays.append, attempts=4) == []
    assert delays == [2.0, 4.0]
    assert calls["n"] == 3


def test_auth_failure_is_not_retried() -> None:
    def open(request, timeout=None):  # type: ignore[no-untyped-def]
        raise urllib.error.HTTPError(request.full_url, 403, "forbidden", EmailMessage(), io.BytesIO(b""))

    opener = type("O", (), {"open": staticmethod(open)})()
    with pytest.raises(FirestoreAuthError):
        fetch_firestore_documents(
            opener=opener,
            sleep=lambda _seconds: (_ for _ in ()).throw(AssertionError("slept")),
            attempts=3,
        )


def test_created_by_is_dropped_and_never_logged(caplog: pytest.LogCaptureFixture) -> None:
    document = _doc(
        "abc123",
        "2026-10-20T07:05:29Z",
        created_by=STAFF_EMAIL,
        message="No service between Old Market Square and Nottingham Station.",
    )
    with caplog.at_level(logging.DEBUG):
        post = parse_document(document)
        logging.getLogger("net_gtfs.service_alerts").info("kept %s", post.public_dict())
    assert not hasattr(post, "created_by")
    assert "createdBy" not in post.public_dict()
    blob = json.dumps(post.public_dict())
    assert STAFF_EMAIL not in blob
    assert STAFF_EMAIL not in caplog.text
    assert STAFF_EMAIL not in repr(post)

    broken = {
        "name": "projects/net-go-live/databases/(default)/documents/service-status/abc123",
        "fields": {"createdBy": {"stringValue": STAFF_EMAIL}},
    }
    with pytest.raises(FirestoreSchemaError) as caught:
        parse_document(broken)
    assert STAFF_EMAIL not in str(caught.value)


def test_synthetic_cancellation_maps_route_directions() -> None:
    message = (
        "Trams are running to all our stops.\n"
        "The following terminus departures are cancelled:\n"
        "07:48, 08:18, 09:33 from Phoenix Park\n"
        "08:00 from Hucknall.\n"
        "08:12 from Clifton South\n"
    )
    posts = parse_documents(
        [_doc("cancel1", "2026-10-20T07:05:29Z", message=message, created_by=STAFF_EMAIL)]
    )
    now = datetime(2026, 10, 20, 8, 0, tzinfo=timezone.utc)
    active = select_active(posts, now=now, network=NETWORK)
    feed = build_service_feed(active, generated_at=posix_seconds(now))
    serialized = feed.SerializeToString()
    public = json.dumps([post.public_dict() for post in posts])
    assert STAFF_EMAIL.encode() not in serialized
    assert STAFF_EMAIL not in public
    assert active
    assert active[0].header == "Some departures cancelled"
    assert active[0].effect == "REDUCED_SERVICE"
    assert {entity.route_id for entity in active[0].entities} == {"1", "2"}
    assert all(entity.stop_id is None for entity in active[0].entities)
    directions = {(entity.route_id, entity.direction_id) for entity in active[0].entities}
    assert ("1", 0) in directions  # from Hucknall
    assert ("2", 0) in directions  # from Phoenix Park
    assert ("2", 1) in directions  # from Clifton South
    london_end = active[0].active_end.astimezone(LONDON)
    assert london_end == datetime(2026, 10, 20, 10, 3, tzinfo=LONDON)
    assert london_end.utcoffset() == timedelta(hours=1)
    assert active[0].active_end - datetime(2026, 10, 20, 9, 33, tzinfo=LONDON) == CANCELLATION_MARGIN


def test_quiet_priority3_post_is_not_an_alert() -> None:
    quiet = _post(
        datetime(2026, 10, 20, 12, 0, tzinfo=timezone.utc),
        priority=3,
        subtitle="All Lines Running",
        message="Trams are running to all our stops.",
    )
    assert classify(quiet) == "clear"
    assert parse_departures(quiet.text) == []
    assert select_active([quiet], now=quiet.created + timedelta(minutes=5), network=NETWORK) == []


def test_created_timestamp_is_utc_posix_seconds() -> None:
    post = parse_document(_doc("t", "2026-10-20T07:05:29.277Z"))
    assert post.created.utcoffset() == timedelta(0)
    assert post.created.hour == 7
    assert posix_seconds(post.created) == int(
        datetime(2026, 10, 20, 7, 5, 29, tzinfo=timezone.utc).timestamp()
    )


def test_london_clock_times_follow_the_october_clock_change() -> None:
    before = datetime(2026, 10, 24, 6, 0, tzinfo=timezone.utc)  # 07:00 BST
    after = datetime(2026, 10, 25, 6, 0, tzinfo=timezone.utc)  # 06:00 GMT
    morning_before = clock_on_service_day(before, 8, 15)
    morning_after = clock_on_service_day(after, 8, 15)
    assert morning_before.utcoffset() == timedelta(hours=1)
    assert morning_after.utcoffset() == timedelta(0)
    assert posix_seconds(morning_after) - posix_seconds(morning_before) == 25 * 3600
    _start, end = service_day_bounds(datetime(2026, 10, 24, 22, 0, tzinfo=timezone.utc))
    assert end == datetime(2026, 10, 25, 4, 0, tzinfo=LONDON)
    assert end.utcoffset() == timedelta(0)


def test_disruption_closes_on_a_normal_post_or_at_the_cap() -> None:
    created = datetime(2026, 6, 15, 8, 0, tzinfo=timezone.utc)
    closure = _post(
        created,
        priority=1,
        doc_id="closure",
        subtitle="Disruption to service",
        message="Due to a collision we have no tram service between Old Market Square and Nottingham Station.",
    )
    resumed = _post(
        created + timedelta(hours=4),
        priority=3,
        doc_id="clear",
        subtitle="All Lines Running",
        message="Trams are running to all our stops.",
    )
    during = select_active([closure, resumed], now=created + timedelta(hours=2), network=NETWORK)
    assert [alert.post.id for alert in during] == ["closure"]
    assert during[0].effect == "REDUCED_SERVICE"
    assert during[0].cause == "ACCIDENT"
    assert {entity.route_id for entity in during[0].entities} == {"1", "2"}
    assert any(entity.stop_id for entity in during[0].entities)
    assert all(entity.stop_id is None or entity.stop_id.startswith("9400ZZNO") for entity in during[0].entities)
    assert select_active([closure, resumed], now=created + timedelta(hours=5), network=NETWORK) == []

    assert DEFAULT_DISRUPTION_CAP_HOURS == 48
    assert disruption_end(created) == created + DISRUPTION_CAP
    assert select_active([closure], now=created + timedelta(hours=47), network=NETWORK)
    assert select_active([closure], now=created + timedelta(hours=48), network=NETWORK) == []

    # A late-evening post is not cut off at the end of the London service day.
    late = datetime(2026, 6, 15, 20, 0, tzinfo=timezone.utc)
    late_closure = _post(late, priority=1, doc_id="late", message=closure.message, subtitle=closure.subtitle)
    service_end = datetime(2026, 6, 16, 4, 0, tzinfo=LONDON)
    assert disruption_end(late) == late + DISRUPTION_CAP
    assert select_active([late_closure], now=service_end, network=NETWORK)
    assert select_active([late_closure], now=late + timedelta(hours=48), network=NETWORK) == []

    short = timedelta(hours=2)
    assert disruption_end(created, cap=short) == created + short
    assert select_active(
        [closure], now=created + timedelta(hours=1), network=NETWORK, disruption_cap=short
    )
    assert (
        select_active(
            [closure], now=created + timedelta(hours=2), network=NETWORK, disruption_cap=short
        )
        == []
    )


def test_cancellation_alert_ends_at_the_last_departure_or_when_superseded() -> None:
    created = datetime(2026, 10, 20, 7, 5, tzinfo=timezone.utc)
    message = (
        "Trams are running to all our stops.\n"
        "The following terminus departures are cancelled:\n"
        "08:37, from Hucknall.\n"
        "09:33 from Phoenix Park\n"
    )
    cancellation = _post(created, priority=3, doc_id="cancel", subtitle="All Lines Running", message=message)
    assert classify(cancellation) == "cancellation"
    active = select_active([cancellation], now=datetime(2026, 10, 20, 8, 0, tzinfo=timezone.utc), network=NETWORK)
    assert active[0].header == "Some departures cancelled"
    assert active[0].effect == "REDUCED_SERVICE"
    assert active[0].cause == "UNKNOWN_CAUSE"
    assert active[0].active_end.astimezone(LONDON) == datetime(2026, 10, 20, 10, 3, tzinfo=LONDON)
    assert select_active([cancellation], now=datetime(2026, 10, 20, 9, 4, tzinfo=timezone.utc), network=NETWORK) == []

    newer = _post(
        created + timedelta(minutes=30),
        priority=3,
        doc_id="newer",
        subtitle="All Lines Running",
        message="Trams are running to all our stops.",
    )
    assert (
        select_active(
            [cancellation, newer], now=datetime(2026, 10, 20, 8, 0, tzinfo=timezone.utc), network=NETWORK
        )
        == []
    )


def test_resumed_service_with_delays_replaces_an_older_closure() -> None:
    start = datetime(2026, 6, 15, 9, 0, tzinfo=timezone.utc)
    closure = _post(
        start,
        priority=1,
        doc_id="closure",
        message="No service between Wilkinson Street and The Forest due to a tram fault.",
    )
    delays = _post(
        start + timedelta(hours=1),
        priority=2,
        doc_id="delays",
        subtitle="Extended Wait Times",
        message="We are now running to all destinations with extended wait times after a tram fault.",
    )
    active = select_active([closure, delays], now=start + timedelta(hours=2), network=NETWORK)
    assert [alert.post.id for alert in active] == ["delays"]
    assert active[0].effect == "SIGNIFICANT_DELAYS"
    assert active[0].cause == "TECHNICAL_PROBLEM"
    assert active[0].header == "Extended Wait Times"


def test_extended_wait_times_running_to_all_stops_is_agency_wide_delays() -> None:
    """Priority 2 'extended wait times' with trams still running to every stop."""
    created = datetime(2026, 11, 28, 8, 59, 41, tzinfo=timezone.utc)
    post = _post(
        created,
        priority=2,
        subtitle="Extended Wait Times",
        message=(
            "There are currently extended wait times affecting our services.\n\n"
            "Trams are running to all stops, and our team is working hard to get "
            "services back on schedule."
        ),
    )
    assert classify(post) == "disruption"
    active = select_active([post], now=created + timedelta(hours=1), network=NETWORK)
    assert len(active) == 1
    alert = active[0]
    assert alert.effect == "SIGNIFICANT_DELAYS"
    assert alert.cause == "UNKNOWN_CAUSE"
    assert alert.header == "Extended Wait Times"
    assert alert.post.message == post.message
    assert list(alert.entities) == informed_entities(NETWORK, post.text, kind="disruption")
    assert len(alert.entities) == 1
    assert alert.entities[0].agency_id == "NET"
    assert alert.entities[0].route_id is None
    assert alert.entities[0].stop_id is None
    assert alert.entities[0].direction_id is None
    # Still the current service-state the next morning (29 Nov 00:49 America/New_York).
    still_current = datetime(2026, 11, 29, 0, 49, tzinfo=ZoneInfo("America/New_York"))
    assert select_active([post], now=still_current, network=NETWORK)
    assert alert.active_end == created + DISRUPTION_CAP
    assert select_active(
        [post], now=created + DISRUPTION_CAP - timedelta(seconds=1), network=NETWORK
    )
    assert select_active([post], now=created + DISRUPTION_CAP, network=NETWORK) == []

    later_clear = _post(
        created + timedelta(hours=20),
        priority=3,
        doc_id="clear",
        subtitle="All Lines Running",
        message="Trams are running to all stops.",
    )
    assert (
        select_active([post, later_clear], now=still_current, network=NETWORK) == []
    )


def test_effect_and_cause_keywords() -> None:
    assert effect_for("No tram service today due to strike action.", kind="disruption") == "NO_SERVICE"
    assert cause_for("No tram service today due to strike action.", kind="disruption") == "STRIKE"
    assert (
        effect_for(
            "No service between Beeston Centre and Cator Lane. A replacement bus is operating.",
            kind="disruption",
        )
        == "DETOUR"
    )
    assert cause_for("A passenger has been taken ill. Medical assistance is on scene.", kind="disruption") == "MEDICAL_EMERGENCY"
    assert cause_for("Police are on scene after a collision.", kind="disruption") == "POLICE_ACTIVITY"
    assert cause_for("A 2 car collision is blocking the tracks.", kind="disruption") == "ACCIDENT"
    assert cause_for("The tram has broken down.", kind="disruption") == "TECHNICAL_PROBLEM"
    assert cause_for("Services are delayed by a power failure.", kind="disruption") == "TECHNICAL_PROBLEM"
    assert cause_for("Essential track works are taking place.", kind="disruption") == "MAINTENANCE"
    assert cause_for("Trams are running to all stops.", kind="clear") == "UNKNOWN_CAUSE"
    pasted = "07:48 from Phoenix Park is cancelled.\n\nTram Strike next month. There will be no tram service."
    assert cause_for(pasted, kind="cancellation") == "UNKNOWN_CAUSE"
    assert effect_for(pasted, kind="cancellation") == "REDUCED_SERVICE"


def test_stop_ranges_aliases_and_duplicated_text() -> None:
    boulevard = informed_entities(
        NETWORK,
        "We currently have no tram service between Uni Boulevard & NG2 due to a Police incident.",
        kind="disruption",
    )
    assert {entity.route_id for entity in boulevard} == {"1"}
    stop_ids = {entity.stop_id for entity in boulevard}
    assert NETWORK.stop_id("university-boulevard") in stop_ids
    assert NETWORK.stop_id("ng2") in stop_ids
    assert NETWORK.stop_id("queen-s-medical-centre") in stop_ids

    city = informed_entities(
        NETWORK,
        "No service between Old Market Square - Nottingham Station in either direction.",
        kind="disruption",
    )
    assert {entity.route_id for entity in city} == {"1", "2"}

    clifton = informed_entities(
        NETWORK,
        "No tram service between Ruddington Lane & Clifton South due to a power outage.",
        kind="disruption",
    )
    assert {entity.route_id for entity in clifton} == {"2"}

    split = informed_entities(
        NETWORK,
        "No tram service between Nottingham Station & NG2 / Queens Walk in either direction.",
        kind="disruption",
    )
    assert {entity.route_id for entity in split} == {"1", "2"}

    typo = closure_stop_pairs(
        "No service between Cator Lane & University of Nott'm",
        NETWORK,
    )
    assert typo == [("cator-lane", "university-of-nottingham")]

    duplicated = closure_stop_pairs(
        "No service between Wilkinson Street and The Forest. "
        "No service between Wilkinson Street and The Forest.",
        NETWORK,
    )
    assert duplicated == [("wilkinson-street", "the-forest")]
    loop = informed_entities(
        NETWORK,
        "No service between Wilkinson Street and The Forest.",
        kind="disruption",
    )
    loop_ids = {entity.stop_id for entity in loop}
    assert NETWORK.stop_id("noel-street") in loop_ids
    assert NETWORK.stop_id("radford-road") in loop_ids

    unresolved = informed_entities(NETWORK, "Extended waits on every tram.", kind="disruption")
    assert unresolved == [unresolved[0]]
    assert unresolved[0].agency_id == "NET"
    named = informed_entities(NETWORK, "Delays on the Hucknall and Toton line.", kind="disruption")
    assert [entity.route_id for entity in named] == ["1"]


def test_firestore_failure_does_not_scrape_the_website() -> None:
    def fail_firestore() -> list[dict]:
        raise FirestoreAuthError("http_403")

    with pytest.raises(CollectionError, match="Firestore service-status unavailable"):
        collect_once(
            now=datetime(2026, 6, 15, 10, 0, tzinfo=timezone.utc),
            network=NETWORK,
            firestore_fetch=fail_firestore,
        )


def test_collect_once_builds_a_feed_from_synthetic_documents() -> None:
    document = _doc(
        "closure1",
        "2026-06-15T09:00:00Z",
        priority=1,
        subtitle="Disruption to service",
        message="No service between Old Market Square and Nottingham Station due to a collision.",
    )
    collection = collect_once(
        now=datetime(2026, 6, 15, 10, 0, tzinfo=timezone.utc),
        network=NETWORK,
        firestore_fetch=lambda: [document],
    )
    assert collection.source == "firestore"
    assert {entity.id for entity in collection.feed.entity} == {"closure1"}
    assert collection.feed.header.incrementality == collection.feed.header.FULL_DATASET
    assert validate_interval(0) == 0
    assert validate_interval(90) == 90
    with pytest.raises(ValueError):
        validate_interval(30)
    with pytest.raises(SystemExit):
        main(["--interval-seconds", "15"])
    assert validate_disruption_cap_hours(48) == DISRUPTION_CAP
    assert validate_disruption_cap_hours(2) == timedelta(hours=2)
    with pytest.raises(ValueError):
        validate_disruption_cap_hours(0)
    with pytest.raises(SystemExit):
        main(["--disruption-cap-hours", "0"])


def test_feed_entity_id_header_and_url_come_from_the_post() -> None:
    created = datetime(2026, 6, 15, 11, 0, tzinfo=timezone.utc)
    post = StatusPost(
        "sample-entity-1",
        created,
        "Track works at The Forest",
        "Service Update",
        "No tram service between The Forest and Old Market Square due to track works.",
        1,
    )
    active = select_active([post], now=created + timedelta(minutes=5), network=NETWORK)
    feed = build_service_feed(active, generated_at=posix_seconds(created))
    entity = feed.entity[0]
    assert entity.id == "sample-entity-1"
    assert entity.alert.header_text.translation[0].text == "Track works at The Forest"
    assert entity.alert.description_text.translation[0].text == post.message
    assert entity.alert.url.translation[0].text == "https://www.thetram.net/service-status"
    from google.transit import gtfs_realtime_pb2 as gtfs

    assert entity.alert.cause == gtfs.Alert.MAINTENANCE
    assert entity.alert.effect == gtfs.Alert.REDUCED_SERVICE
    assert feed.header.gtfs_realtime_version == "2.0"
    assert entity.alert.active_period[0].start == posix_seconds(created)


SEASONAL_TEXT = (
    "From 30 November 2026 to 31 January 2027, trams will run every 10 minutes between "
    "07:00 and 21:00 under a seasonal timetable."
)


def _notice_post(post_id: str, created: datetime, text: str, priority: int = 2, subtitle: str = "") -> StatusPost:
    return StatusPost(
        id=post_id,
        created=created,
        title="Service Update",
        subtitle=subtitle,
        message=text,
        priority=priority,
    )


def test_timetable_change_is_modified_service_until_the_last_date() -> None:
    created = datetime(2026, 11, 27, 15, 11, tzinfo=timezone.utc)
    post = _notice_post("seasonal", created, SEASONAL_TEXT, subtitle="30th November - 31st January")
    assert classify(post) == "timetable"
    assert effect_for(post.text, kind="timetable", priority=2) == "MODIFIED_SERVICE"
    [alert] = select_active([post], now=created + timedelta(hours=1), network=NETWORK)
    assert (alert.effect, alert.cause, alert.header) == ("MODIFIED_SERVICE", "UNKNOWN_CAUSE", "Amended timetable")
    assert [entity.agency_id for entity in alert.entities] == ["NET"]
    assert select_active([post], now=datetime(2027, 1, 31, 23, 0, tzinfo=timezone.utc), network=NETWORK)
    assert not select_active([post], now=datetime(2027, 2, 1, 4, 30, tzinfo=timezone.utc), network=NETWORK)
    assert timetable_range(post.text) is not None and timetable_end(post.text) is not None


def test_normal_post_does_not_close_a_timetable_notice() -> None:
    created = datetime(2026, 11, 27, 15, 11, tzinfo=timezone.utc)
    notice = _notice_post("seasonal", created, SEASONAL_TEXT)
    normal = _notice_post("normal", created + timedelta(days=1), "Trams are running normally.", priority=3)
    alerts = select_active([notice, normal], now=created + timedelta(days=2), network=NETWORK)
    assert [alert.post.id for alert in alerts] == ["seasonal"]


def test_ordinary_posts_are_not_timetable_notices() -> None:
    assert timetable_range("Trams will run every 10 minutes") is None
    assert timetable_range("From 1 May 2026 to 3 May 2026 expect delays") is None


def test_stale_cache_is_kept_when_a_later_poll_fails() -> None:
    document = _doc(
        "closure1",
        "2026-06-15T09:00:00Z",
        priority=1,
        subtitle="Disruption to service",
        message="No service between Old Market Square and Nottingham Station due to a collision.",
    )
    cache = AlertCache()
    assert refresh_cache(
        cache,
        now=datetime(2026, 6, 15, 10, 0, tzinfo=timezone.utc),
        network=NETWORK,
        firestore_fetch=lambda: [document],
    )
    assert cache.stale is False
    assert cache.collection is not None
    assert len(cache.collection.active) == 1

    def fail() -> list[dict]:
        raise FirestoreAuthError("http_403")

    assert refresh_cache(cache, now=datetime(2026, 6, 15, 10, 2, tzinfo=timezone.utc), network=NETWORK, firestore_fetch=fail) is False
    assert cache.stale is True
    protobuf, snapshot, stale, _generated = cache.snapshot_copy()
    assert stale is True
    assert protobuf
    assert snapshot["alert_count"] == 1
    assert snapshot["stale"] is True
    assert "createdBy" not in json.dumps(snapshot)


def test_http_server_serves_zip_alerts_and_health(tmp_path: Path) -> None:
    from google.transit import gtfs_realtime_pb2 as gtfs

    document = _doc(
        "closure1",
        "2026-06-15T09:00:00Z",
        priority=1,
        subtitle="Disruption to service",
        message="No service between Old Market Square and Nottingham Station due to a collision.",
        created_by=STAFF_EMAIL,
    )
    cache = AlertCache()
    refresh_cache(
        cache,
        now=datetime(2026, 6, 15, 10, 0, tzinfo=timezone.utc),
        network=NETWORK,
        firestore_fetch=lambda: [document],
    )
    zip_path = tmp_path / "gtfs.zip"
    zip_path.write_bytes(b"PK\x03\x04synthetic-gtfs-zip")
    handler = make_handler(cache, zip_path)
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        health = json.loads(urllib.request.urlopen(f"{base}/health", timeout=5).read())
        assert health["status"] in {"ok", "degraded"}
        assert health["gtfs"] is True
        assert health["alerts"] == "ok"
        assert health["alert_count"] == 1
        assert STAFF_EMAIL not in json.dumps(health)

        raw = urllib.request.urlopen(f"{base}/alerts.pb", timeout=5).read()
        feed = gtfs.FeedMessage()
        feed.ParseFromString(raw)
        assert len(feed.entity) == 1
        assert feed.entity[0].id == "closure1"
        assert STAFF_EMAIL.encode() not in raw

        snapshot = json.loads(urllib.request.urlopen(f"{base}/alerts.json", timeout=5).read())
        assert snapshot["alert_count"] == 1
        assert snapshot["alerts"][0]["id"] == "closure1"
        assert STAFF_EMAIL not in json.dumps(snapshot)
        assert "createdBy" not in json.dumps(snapshot)

        zip_body = urllib.request.urlopen(f"{base}/gtfs.zip", timeout=5).read()
        assert zip_body.startswith(b"PK")
        assert zip_body == zip_path.read_bytes()

        with pytest.raises(urllib.error.HTTPError) as missing:
            urllib.request.urlopen(f"{base}/nope", timeout=5)
        assert missing.value.code == 404
    finally:
        server.shutdown()
        server.server_close()


def test_health_without_cache_or_zip_is_unavailable() -> None:
    code, body = health_payload(AlertCache(), gtfs_zip=None)
    assert code == 503
    assert body["status"] == "unavailable"
    assert body["alerts"] == "unavailable"
    assert "alerts" in body and "description" not in body


def test_health_is_ok_enough_when_only_the_zip_is_present(tmp_path: Path) -> None:
    zip_path = tmp_path / "gtfs.zip"
    zip_path.write_bytes(b"PK\x03\x04")
    code, body = health_payload(AlertCache(), gtfs_zip=zip_path)
    assert code == 200
    assert body["gtfs"] is True
    assert body["alerts"] == "unavailable"
    assert body["status"] == "degraded"
