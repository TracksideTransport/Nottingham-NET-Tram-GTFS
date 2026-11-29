"""Collect NETGO service-status posts and publish GTFS-Realtime alerts.

The only remote source is a keyless GET of the Firestore ``service-status``
collection in project ``net-go-live``. This module does not use the Firebase
API key embedded in the NETGO app, and it does not read ``users``, ``sales``,
or ``products-v2``. It does not scrape thetram.net.

``createdBy`` is a staff email. It is discarded while a document is parsed and
is never logged, stored, or copied into an alert.

Alert header and description text may include the wording that NET staff
publish for passengers. That wording is © Tramlink Nottingham Ltd. See
``LICENSING.md``.
"""

from __future__ import annotations

import argparse
import json
import re
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

from net_gtfs.alert_matching import (
    STATUS_URL,
    DEFAULT_DISRUPTION_CAP_HOURS,
    DISRUPTION_CAP,
    InformedEntity,
    Network,
    cancellation_end,
    cause_for,
    disruption_end,
    effect_for,
    has_section_closure,
    header_for,
    informed_entities,
    load_network,
    network_outage,
    parse_departures,
    posix_seconds,
    resumes_service,
    timetable_end,
    timetable_range,
)

logger = logging.getLogger("net_gtfs.service_alerts")

# Keyless read of one collection. Do not append an API key and do not point
# this URL at any other Firestore collection.
FIRESTORE_COLLECTION_URL = (
    "https://firestore.googleapis.com/v1/projects/net-go-live/"
    "databases/(default)/documents/service-status"
)
PUBLIC_REPO_URL = "https://github.com/TracksideTransport/Nottingham-NET-Tram-GTFS"
USER_AGENT = f"Nottingham-NET-Tram-GTFS/alerts (+{PUBLIC_REPO_URL})"
DEFAULT_INTERVAL_SECONDS = 90
MIN_INTERVAL_SECONDS = 60
DEFAULT_PAGE_SIZE = 50
DEFAULT_TIMEOUT = 20.0
DEFAULT_BIND = "127.0.0.1:8080"
_DELAY_TEXT = re.compile(
    r"extended\s+wait|longer\s+wait|delays?\s+to\b|with\s+delays",
    re.IGNORECASE,
)
_MAX_BODY = 2_000_000
_RETRY_DELAYS = (2.0, 4.0, 8.0)


class FirestoreAuthError(RuntimeError):
    """The collection refused an anonymous read (HTTP 401 or 403)."""


class FirestoreSchemaError(RuntimeError):
    """The payload is no longer the service-status documents we understand."""


class FirestoreTemporaryError(RuntimeError):
    """A timeout, HTTP 429, or HTTP 5xx. Retried with backoff before failure."""


class CollectionError(RuntimeError):
    """The service-status collection could not be read."""


@dataclass(frozen=True)
class StatusPost:
    """One service-status post, with staff identity already removed."""

    id: str
    created: datetime
    title: str
    subtitle: str
    message: str
    priority: int
    source: str = "firestore"

    @property
    def text(self) -> str:
        return "\n".join((self.title, self.subtitle, self.message))

    def public_dict(self) -> dict[str, object]:
        """Fields safe to write to disk. There is no staff-identity field."""
        return {
            "id": self.id,
            "created": _iso_z(self.created),
            "title": self.title,
            "subtitle": self.subtitle,
            "message": self.message,
            "priority": self.priority,
            "source": self.source,
        }


@dataclass(frozen=True)
class ActiveAlert:
    post: StatusPost
    kind: str
    effect: str
    cause: str
    header: str
    active_start: datetime
    active_end: datetime
    entities: tuple[InformedEntity, ...]


@dataclass(frozen=True)
class Collection:
    posts: tuple[StatusPost, ...]
    source: str
    active: tuple[ActiveAlert, ...]
    feed: object


@dataclass
class AlertCache:
    """Last successful feed, kept when a later poll fails."""

    collection: Collection | None = None
    generated_at: datetime | None = None
    protobuf: bytes = b""
    snapshot: dict[str, object] = field(default_factory=dict)
    stale: bool = False
    last_error: str | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)

    def store(self, collection: Collection, generated_at: datetime) -> None:
        snapshot = snapshot_dict(collection, generated_at=generated_at, stale=False)
        payload = collection.feed.SerializeToString()
        with self.lock:
            self.collection = collection
            self.generated_at = generated_at
            self.protobuf = payload
            self.snapshot = snapshot
            self.stale = False
            self.last_error = None

    def mark_stale(self, error: str) -> None:
        with self.lock:
            self.last_error = error
            if self.collection is not None:
                self.stale = True
                if self.snapshot:
                    self.snapshot = dict(self.snapshot)
                    self.snapshot["stale"] = True

    def snapshot_copy(self) -> tuple[bytes, dict[str, object], bool, datetime | None]:
        with self.lock:
            return self.protobuf, dict(self.snapshot), self.stale, self.generated_at


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        raise urllib.error.HTTPError(req.full_url, code, "redirect blocked", headers, fp)


def validate_interval(seconds: int) -> int:
    """Allow a single run (0) or a polite poll of at least 60 seconds."""
    if seconds == 0 or seconds >= MIN_INTERVAL_SECONDS:
        return seconds
    raise ValueError(
        f"interval must be 0 (run once) or at least {MIN_INTERVAL_SECONDS} seconds; got {seconds}"
    )


def validate_disruption_cap_hours(hours: float) -> timedelta:
    """A positive duration used as the disruption safety cap."""
    if hours != hours or hours == float("inf") or hours == float("-inf") or hours <= 0:
        raise ValueError(f"disruption-cap-hours must be a positive number; got {hours}")
    return timedelta(hours=hours)


def parse_created(value: str) -> datetime:
    """Firestore ``created`` timestamps are UTC. Do not reinterpret them as London."""
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def parse_document(document: dict) -> StatusPost:
    """Parse one Firestore document.

    ``createdBy`` is removed before any other field is read so a later error
    cannot echo a staff email.
    """
    fields = dict(document.get("fields") or {})
    for key in list(fields):
        if key.lower().replace("_", "") == "createdby":
            del fields[key]
    created_raw = _string_field(fields, "created", "timestampValue")
    if not created_raw:
        raise FirestoreSchemaError("service-status document is missing created")
    if "message" not in fields:
        raise FirestoreSchemaError("service-status document is missing message")
    message = _string_field(fields, "message", "stringValue")
    if message is None:
        raise FirestoreSchemaError("service-status message is not a string")
    if "priority" not in fields:
        raise FirestoreSchemaError("service-status document is missing priority")
    priority = _priority(fields["priority"])
    name = str(document.get("name") or "")
    doc_id = name.rsplit("/", 1)[-1]
    if not doc_id or doc_id == "service-status":
        raise FirestoreSchemaError("service-status document is missing an id")
    return StatusPost(
        id=doc_id,
        created=parse_created(created_raw),
        title=(_string_field(fields, "title", "stringValue") or "").strip(),
        subtitle=(_string_field(fields, "subtitle", "stringValue") or "").strip(),
        message=message.strip(),
        priority=priority,
        source="firestore",
    )


def parse_documents(documents: list[dict]) -> list[StatusPost]:
    posts = [parse_document(document) for document in documents]
    posts.sort(key=lambda post: post.created, reverse=True)
    return posts


def classify(post: StatusPost) -> str:
    """``timetable``, ``cancellation``, ``disruption``, or ``clear``."""
    text = post.text
    if timetable_range(text) is not None:
        return "timetable"
    if has_section_closure(text) or network_outage(text):
        return "disruption"
    if parse_departures(text):
        return "cancellation"
    if post.priority in (1, 2):
        return "disruption"
    if post.priority == 0 and (_delay_text(text) or not resumes_service(text)):
        if _delay_text(text) or has_section_closure(text):
            return "disruption"
    return "clear"


def _delay_text(text: str) -> bool:
    return _DELAY_TEXT.search(text) is not None


def active_window(
    post: StatusPost,
    kind: str,
    *,
    disruption_cap: timedelta | None = None,
) -> tuple[datetime, datetime]:
    """Start at ``created``. End is the safety cap for disruptions, or last departure for cancellations.

    Timetable notices use their announced date range, falling back to the
    disruption cap only if no end date can be parsed.
    """
    if kind == "timetable":
        return post.created, timetable_end(post.text) or disruption_end(
            post.created, cap=disruption_cap
        )
    if kind == "cancellation":
        departures = parse_departures(post.text)
        if not departures:
            return post.created, post.created
        return post.created, cancellation_end(post.created, departures)
    return post.created, disruption_end(post.created, cap=disruption_cap)


def select_active(
    posts: list[StatusPost],
    *,
    now: datetime,
    network: Network | None = None,
    disruption_cap: timedelta | None = None,
) -> list[ActiveAlert]:
    """Alerts that are still the current state at ``now``.

    A disruption stays active until a newer service-state post supersedes it
    (another disruption, or a quiet "All Lines Running" update), or until the
    safety cap measured from ``created``. Timetable notices are selected
    separately and do not close a disruption. Cancellations end at the last
    listed departure plus the margin, or sooner if superseded.
    """
    now = _as_utc(now)
    cap = disruption_cap if disruption_cap is not None else DISRUPTION_CAP
    ordered = sorted(
        (post for post in posts if post.created <= now),
        key=lambda post: post.created,
        reverse=True,
    )
    notices = [post for post in ordered if classify(post) == "timetable"]
    ordered = [post for post in ordered if classify(post) != "timetable"]
    active: list[ActiveAlert] = []
    for post in notices[:1]:
        start, end = active_window(post, "timetable", disruption_cap=cap)
        if start <= now < end:
            active.append(_to_alert(post, "timetable", start, end, network))
    opened = False
    for post in ordered:
        kind = classify(post)
        if kind == "clear":
            break
        start, end = active_window(post, kind, disruption_cap=cap)
        is_open = start <= now < end
        if kind == "cancellation":
            if opened:
                break
            if is_open:
                active.append(_to_alert(post, kind, start, end, network))
            break
        if not is_open:
            if not opened:
                break
            continue
        active.append(_to_alert(post, kind, start, end, network))
        opened = True
        if resumes_service(post.text) and not has_section_closure(post.text):
            break
    return active


def build_service_feed(alerts: list[ActiveAlert], *, generated_at: int):
    """GTFS-Realtime ``FeedMessage`` for the active service alerts."""
    from google.transit import gtfs_realtime_pb2 as gtfs

    feed = gtfs.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    feed.header.incrementality = gtfs.FeedHeader.FULL_DATASET
    feed.header.timestamp = generated_at
    for alert in alerts:
        entity = feed.entity.add()
        entity.id = alert.post.id
        message = entity.alert
        message.effect = _enum(gtfs.Alert, alert.effect)
        message.cause = _enum(gtfs.Alert, alert.cause)
        message.header_text.translation.add(language="en", text=alert.header)
        message.description_text.translation.add(
            language="en", text=alert.post.message or alert.header
        )
        message.url.translation.add(language="en", text=STATUS_URL)
        period = message.active_period.add()
        period.start = posix_seconds(alert.active_start)
        period.end = posix_seconds(alert.active_end)
        for informed in alert.entities:
            selector = message.informed_entity.add()
            if informed.agency_id:
                selector.agency_id = informed.agency_id
            if informed.route_id:
                selector.route_id = informed.route_id
            if informed.stop_id:
                selector.stop_id = informed.stop_id
            if informed.direction_id is not None:
                selector.direction_id = informed.direction_id
    return feed


def fetch_firestore_documents(
    *,
    timeout: float = DEFAULT_TIMEOUT,
    page_size: int = DEFAULT_PAGE_SIZE,
    opener: urllib.request.OpenerDirector | None = None,
    sleep: Callable[[float], None] = time.sleep,
    attempts: int = 4,
) -> list[dict]:
    """GET the newest service-status documents. Retries transient failures only."""
    delay_index = 0
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            return _fetch_firestore_once(timeout=timeout, page_size=page_size, opener=opener)
        except (FirestoreAuthError, FirestoreSchemaError):
            raise
        except FirestoreTemporaryError as exc:
            last = exc
            if attempt == attempts - 1:
                break
            delay = _RETRY_DELAYS[min(delay_index, len(_RETRY_DELAYS) - 1)]
            delay_index += 1
            logger.warning("Firestore service-status request failed (%s); retrying in %.0fs", exc, delay)
            sleep(delay)
    raise FirestoreTemporaryError(str(last or "firestore request failed"))


def collect_once(
    *,
    now: datetime | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    page_size: int = DEFAULT_PAGE_SIZE,
    network: Network | None = None,
    opener: urllib.request.OpenerDirector | None = None,
    sleep: Callable[[float], None] = time.sleep,
    firestore_fetch: Callable[[], list[dict]] | None = None,
    disruption_cap: timedelta | None = None,
) -> Collection:
    """Read current posts and build the protobuf feed. There is no HTML fallback."""
    moment = _as_utc(now or datetime.now(timezone.utc))
    generated_at = posix_seconds(moment)
    network = network or load_network()
    try:
        if firestore_fetch is not None:
            documents = firestore_fetch()
        else:
            documents = fetch_firestore_documents(
                timeout=timeout, page_size=page_size, opener=opener, sleep=sleep
            )
        posts = parse_documents(documents)
    except (FirestoreAuthError, FirestoreSchemaError, FirestoreTemporaryError) as exc:
        raise CollectionError("Firestore service-status unavailable") from exc
    except Exception as exc:
        raise CollectionError("Firestore service-status unavailable") from exc
    active = select_active(posts, now=moment, network=network, disruption_cap=disruption_cap)
    feed = build_service_feed(active, generated_at=generated_at)
    logger.info("service-status source=firestore posts=%s active=%s", len(posts), len(active))
    return Collection(posts=tuple(posts), source="firestore", active=tuple(active), feed=feed)


def snapshot_dict(
    collection: Collection, *, generated_at: datetime, stale: bool = False
) -> dict[str, object]:
    """JSON snapshot of the active alerts. Staff identity is not a field."""
    alerts = []
    for alert in collection.active:
        alerts.append(
            {
                "id": alert.post.id,
                "created": _iso_z(alert.post.created),
                "priority": alert.post.priority,
                "title": alert.post.title,
                "subtitle": alert.post.subtitle,
                "header": alert.header,
                "description": alert.post.message,
                "effect": alert.effect,
                "cause": alert.cause,
                "active_start": posix_seconds(alert.active_start),
                "active_end": posix_seconds(alert.active_end),
                "informed_entity": [
                    {
                        key: value
                        for key, value in (
                            ("agency_id", entity.agency_id),
                            ("route_id", entity.route_id),
                            ("stop_id", entity.stop_id),
                            ("direction_id", entity.direction_id),
                        )
                        if value is not None
                    }
                    for entity in alert.entities
                ],
            }
        )
    return {
        "generated_at": _iso_z(generated_at),
        "source": collection.source,
        "stale": stale,
        "alert_count": len(alerts),
        "alerts": alerts,
    }


def write_outputs(
    collection: Collection,
    *,
    service_json: Path,
    alerts_pb: Path,
    generated_at: datetime,
) -> None:
    """Write the service snapshot and the protobuf feed."""
    service_json.parent.mkdir(parents=True, exist_ok=True)
    service_json.write_text(
        json.dumps(snapshot_dict(collection, generated_at=generated_at), indent=2) + "\n",
        encoding="utf-8",
    )
    alerts_pb.parent.mkdir(parents=True, exist_ok=True)
    alerts_pb.write_bytes(collection.feed.SerializeToString())


def parse_bind(value: str) -> tuple[str, int]:
    """Parse ``host:port``, defaulting the host to 127.0.0.1."""
    text = value.strip()
    if text.startswith("["):
        host, _, port_text = text[1:].partition("]:")
        return host, int(port_text)
    if ":" in text:
        host, _, port_text = text.rpartition(":")
        return host or "127.0.0.1", int(port_text)
    return "127.0.0.1", int(text)


def health_payload(
    cache: AlertCache,
    *,
    gtfs_zip: Path | None,
) -> tuple[int, dict[str, object]]:
    """Build the ``/health`` body. Never includes alert wording."""
    protobuf, snapshot, stale, generated_at = cache.snapshot_copy()
    zip_ok = bool(gtfs_zip and gtfs_zip.is_file())
    if protobuf:
        alerts_state = "stale" if stale else "ok"
    else:
        alerts_state = "unavailable"
    status = "ok"
    if not zip_ok and gtfs_zip is not None:
        status = "degraded" if protobuf else "unavailable"
    elif not protobuf:
        status = "degraded" if zip_ok else "unavailable"
    elif stale:
        status = "degraded"
    body: dict[str, object] = {
        "status": status,
        "gtfs": zip_ok,
        "alerts": alerts_state,
        "alert_count": int(snapshot.get("alert_count") or 0) if snapshot else 0,
        "generated_at": snapshot.get("generated_at") if snapshot else None,
        "stale": stale,
        "source": snapshot.get("source") if snapshot else None,
    }
    if generated_at is None:
        body["generated_at"] = None
    code = 200 if status in {"ok", "degraded"} else 503
    # A zip-only image with no alerts yet is still useful, but callers should
    # see 503 until the first successful poll if there is also no zip.
    if zip_ok and not protobuf:
        code = 200
        body["status"] = "degraded"
    return code, body


def refresh_cache(
    cache: AlertCache,
    *,
    now: datetime | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    page_size: int = DEFAULT_PAGE_SIZE,
    network: Network | None = None,
    opener: urllib.request.OpenerDirector | None = None,
    sleep: Callable[[float], None] = time.sleep,
    firestore_fetch: Callable[[], list[dict]] | None = None,
    disruption_cap: timedelta | None = None,
) -> bool:
    """Poll Firestore and update the cache. Keep the last good feed on failure."""
    moment = _as_utc(now or datetime.now(timezone.utc))
    try:
        collection = collect_once(
            now=moment,
            timeout=timeout,
            page_size=page_size,
            network=network,
            opener=opener,
            sleep=sleep,
            firestore_fetch=firestore_fetch,
            disruption_cap=disruption_cap,
        )
        cache.store(collection, moment)
        logger.info("wrote %s service alerts (firestore)", len(collection.active))
        return True
    except (CollectionError, OSError) as exc:
        detail = str(exc) or type(exc).__name__
        logger.error("alert collection failed: %s", detail)
        cache.mark_stale(detail)
        return False


def make_handler(cache: AlertCache, gtfs_zip: Path | None) -> type[BaseHTTPRequestHandler]:
    """HTTP handler for the static zip and the live alert feed."""

    class Handler(BaseHTTPRequestHandler):
        server_version = "Nottingham-NET-Tram-GTFS-alerts"

        def log_message(self, format: str, *args: object) -> None:  # noqa: A003
            logger.info("%s - " + format, self.address_string(), *args)

        def do_GET(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            if path == "/health":
                code, body = health_payload(cache, gtfs_zip=gtfs_zip)
                self._json(code, body)
                return
            if path == "/alerts.json":
                protobuf, snapshot, _stale, _generated = cache.snapshot_copy()
                if not protobuf:
                    self._json(503, {"error": "alerts unavailable", "alert_count": 0})
                    return
                self._json(200, snapshot)
                return
            if path == "/alerts.pb":
                protobuf, _snapshot, _stale, _generated = cache.snapshot_copy()
                if not protobuf:
                    self.send_error(503, "alerts unavailable")
                    return
                self._bytes(200, protobuf, "application/x-protobuf")
                return
            if path == "/gtfs.zip":
                if gtfs_zip is None:
                    self.send_error(404, "gtfs zip not configured")
                    return
                if not gtfs_zip.is_file():
                    self.send_error(503, "gtfs zip missing")
                    return
                self._bytes(200, gtfs_zip.read_bytes(), "application/zip")
                return
            self.send_error(404, "not found")

        def _json(self, code: int, body: dict[str, object]) -> None:
            payload = json.dumps(body, indent=2).encode("utf-8") + b"\n"
            self._bytes(code, payload, "application/json; charset=utf-8")

        def _bytes(self, code: int, payload: bytes, content_type: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

    return Handler


def serve(
    *,
    bind: str = DEFAULT_BIND,
    interval_seconds: int = DEFAULT_INTERVAL_SECONDS,
    gtfs_zip: Path | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    page_size: int = DEFAULT_PAGE_SIZE,
    cache: AlertCache | None = None,
    network: Network | None = None,
    opener: urllib.request.OpenerDirector | None = None,
    firestore_fetch: Callable[[], list[dict]] | None = None,
    stop_event: threading.Event | None = None,
    ready: threading.Event | None = None,
    disruption_cap: timedelta | None = None,
) -> None:
    """Poll Firestore and serve ``/alerts.pb``, ``/alerts.json``, ``/health`` and ``/gtfs.zip``."""
    interval = validate_interval(interval_seconds)
    cache = cache or AlertCache()
    refresh_cache(
        cache,
        timeout=timeout,
        page_size=page_size,
        network=network,
        opener=opener,
        firestore_fetch=firestore_fetch,
        disruption_cap=disruption_cap,
    )
    host, port = parse_bind(bind)
    handler = make_handler(cache, gtfs_zip)
    server = ThreadingHTTPServer((host, port), handler)
    stopper = stop_event or threading.Event()

    def poll() -> None:
        if interval == 0:
            return
        while not stopper.wait(interval):
            refresh_cache(
                cache,
                timeout=timeout,
                page_size=page_size,
                network=network,
                opener=opener,
                firestore_fetch=firestore_fetch,
                disruption_cap=disruption_cap,
            )

    poller = threading.Thread(target=poll, name="alert-poll", daemon=True)
    poller.start()
    logger.info("serving on http://%s:%s", host, server.server_address[1])
    if ready is not None:
        ready.set()
    try:
        while not stopper.is_set():
            server.timeout = 0.5
            server.handle_request()
    finally:
        stopper.set()
        server.server_close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Publish NET GTFS-Realtime service alerts, and optionally serve the static GTFS zip"
    )
    parser.add_argument("--service-json", type=Path, default=Path("build/status/service-alerts.json"))
    parser.add_argument("--protobuf-output", type=Path, default=Path("build/status/alerts.pb"))
    parser.add_argument(
        "--interval-seconds",
        type=int,
        default=DEFAULT_INTERVAL_SECONDS,
        help=f"repeat every N seconds (minimum {MIN_INTERVAL_SECONDS}); 0 runs once (or serves without refreshing)",
    )
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--page-size", type=int, default=DEFAULT_PAGE_SIZE)
    parser.add_argument(
        "--serve",
        action="store_true",
        help="run the HTTP server (default bind 127.0.0.1:8080)",
    )
    parser.add_argument("--bind", default=DEFAULT_BIND, help="address for --serve, host:port")
    parser.add_argument(
        "--gtfs-zip",
        type=Path,
        default=None,
        help="static GTFS zip to serve at GET /gtfs.zip",
    )
    parser.add_argument(
        "--disruption-cap-hours",
        type=float,
        default=DEFAULT_DISRUPTION_CAP_HOURS,
        help=(
            "safety cap for disruption alerts, measured from creation "
            f"(default {DEFAULT_DISRUPTION_CAP_HOURS}). A newer service-state "
            "post ends the alert sooner."
        ),
    )
    args = parser.parse_args(argv)
    try:
        interval = validate_interval(args.interval_seconds)
        disruption_cap = validate_disruption_cap_hours(args.disruption_cap_hours)
    except ValueError as exc:
        parser.error(str(exc))
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    if args.serve:
        serve(
            bind=args.bind,
            interval_seconds=interval,
            gtfs_zip=args.gtfs_zip,
            timeout=args.timeout,
            page_size=args.page_size,
            disruption_cap=disruption_cap,
        )
        return 0
    while True:
        try:
            moment = datetime.now(timezone.utc)
            collection = collect_once(
                now=moment,
                timeout=args.timeout,
                page_size=args.page_size,
                disruption_cap=disruption_cap,
            )
            write_outputs(
                collection,
                service_json=args.service_json,
                alerts_pb=args.protobuf_output,
                generated_at=moment,
            )
            print(f"wrote {len(collection.active)} service alerts ({collection.source})", flush=True)
        except (CollectionError, OSError) as exc:
            logger.error("alert collection failed: %s", exc)
            if interval == 0:
                return 1
            time.sleep(MIN_INTERVAL_SECONDS)
            continue
        if interval == 0:
            return 0
        time.sleep(interval)


def _to_alert(
    post: StatusPost,
    kind: str,
    start: datetime,
    end: datetime,
    network: Network | None,
) -> ActiveAlert:
    effect = effect_for(post.text, kind=kind, priority=post.priority)
    cause = cause_for(post.text, kind=kind)
    resolved = network or load_network()
    return ActiveAlert(
        post=post,
        kind=kind,
        effect=effect,
        cause=cause,
        header=header_for(post.title, post.subtitle, kind=kind, effect=effect),
        active_start=start,
        active_end=end,
        entities=tuple(informed_entities(resolved, post.text, kind=kind)),
    )


def _fetch_firestore_once(
    *,
    timeout: float,
    page_size: int,
    opener: urllib.request.OpenerDirector | None,
) -> list[dict]:
    query = urllib.parse.urlencode({"pageSize": page_size, "orderBy": "created desc"})
    url = f"{FIRESTORE_COLLECTION_URL}?{query}"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    http = opener or urllib.request.build_opener(_NoRedirect())
    try:
        with http.open(request, timeout=timeout) as response:
            content_type = response.headers.get_content_type()
            raw = response.read(_MAX_BODY + 1)
    except urllib.error.HTTPError as exc:
        code = exc.code
        exc.close()
        if code in (401, 403):
            raise FirestoreAuthError(f"http_{code}") from None
        if code in (400, 404):
            raise FirestoreSchemaError(f"http_{code}") from None
        raise FirestoreTemporaryError(f"http_{code}") from None
    except urllib.error.URLError as exc:
        raise FirestoreTemporaryError("firestore unreachable") from None
    if len(raw) > _MAX_BODY:
        raise FirestoreSchemaError("firestore response is too large")
    if content_type != "application/json":
        raise FirestoreSchemaError("firestore response is not JSON")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise FirestoreSchemaError("firestore response is not JSON") from None
    if not isinstance(payload, dict) or "error" in payload:
        raise FirestoreSchemaError("firestore response has no documents object")
    documents = payload.get("documents", [])
    if documents is None:
        documents = []
    if not isinstance(documents, list):
        raise FirestoreSchemaError("firestore documents field is not a list")
    return documents


def _string_field(fields: dict, name: str, kind: str) -> str | None:
    raw = fields.get(name)
    if not isinstance(raw, dict) or kind not in raw:
        return None
    value = raw[kind]
    if not isinstance(value, str):
        raise FirestoreSchemaError(f"service-status {name} has an unexpected type")
    return value


def _priority(raw: object) -> int:
    if not isinstance(raw, dict):
        raise FirestoreSchemaError("service-status priority has an unexpected type")
    if "integerValue" in raw:
        return int(raw["integerValue"])
    if "doubleValue" in raw:
        return int(raw["doubleValue"])
    if "stringValue" in raw and str(raw["stringValue"]).strip().lstrip("-").isdigit():
        return int(str(raw["stringValue"]).strip())
    raise FirestoreSchemaError("service-status priority has an unexpected type")


def _enum(alert_cls, name: str) -> int:
    value = getattr(alert_cls, name, None)
    if value is None:
        value = getattr(
            alert_cls,
            "UNKNOWN_EFFECT" if "EFFECT" in name or name.endswith("SERVICE") else "UNKNOWN_CAUSE",
        )
    return value


def _as_utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _iso_z(moment: datetime) -> str:
    return _as_utc(moment).replace(microsecond=0).isoformat().replace("+00:00", "Z")


__all__ = [
    "FIRESTORE_COLLECTION_URL",
    "USER_AGENT",
    "AlertCache",
    "CollectionError",
    "StatusPost",
    "collect_once",
    "health_payload",
    "make_handler",
    "parse_document",
    "refresh_cache",
    "select_active",
    "serve",
    "validate_interval",
    "validate_disruption_cap_hours",
]


if __name__ == "__main__":
    raise SystemExit(main())
