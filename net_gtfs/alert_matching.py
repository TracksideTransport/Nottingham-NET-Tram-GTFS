"""Match NET service-status prose to GTFS-RT alert fields.

The NETGO service-status posts are free text. This module is pure: it loads the
feed's stop and route config and turns a post's title, subtitle, and message
into an effect, a cause, a header, and informed entities. It does not fetch,
log, or store posts.

Stop ranges come from phrases such as "no tram service between X and Y".
Cancelled terminus departures ("07:48 from Phoenix Park") map to the route and
direction that starts at that terminus. Anything unresolved falls back to the
named route, or to the whole agency.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

LONDON = ZoneInfo("Europe/London")

# A London service day runs 04:00–04:00 local, so late-night posts stay with
# the previous calendar date and the October clock change is not a fixed offset.
SERVICE_DAY_START_HOUR = 4
# Disruption alerts stay up until a newer service-state post supersedes them.
# This safety cap, measured from creation, is the backstop if no later post arrives.
DEFAULT_DISRUPTION_CAP_HOURS = 48
DISRUPTION_CAP = timedelta(hours=DEFAULT_DISRUPTION_CAP_HOURS)
# Cover the "about 7 minutes either side" note NET appends to cancelled trips.
CANCELLATION_MARGIN = timedelta(minutes=30)

STATUS_URL = "https://www.thetram.net/service-status"
CANCELLATION_HEADER = "Some departures cancelled"
TIMETABLE_HEADER = "Amended timetable"

# Shorthand that does not appear as a stop_name. Official names are added from
# stops.csv as well; these win when they are the only form staff type.
_MANUAL_ALIASES: dict[str, str] = {
    "uni boulevard": "university-boulevard",
    "uni of nottingham": "university-of-nottingham",
    "university of nottm": "university-of-nottingham",
    "uni of nottm": "university-of-nottingham",
    "univeristy boulevard": "university-boulevard",
    "university boulivard": "university-boulevard",
    "uon": "university-of-nottingham",
    "qmc": "queen-s-medical-centre",
    "forest": "the-forest",
    "wilkinson st": "wilkinson-street",
    "wilkinson": "wilkinson-street",
    "wlikinson street": "wilkinson-street",
    "wlikinson": "wilkinson-street",
    "old market sq": "old-market-square",
    "old market": "old-market-square",
    "market square": "old-market-square",
    "station": "nottingham-station",
    "ng2": "ng2",
    "royal center": "royal-centre",
    "trent university": "nottingham-trent-university",
    "trent uni": "nottingham-trent-university",
    "ntu": "nottingham-trent-university",
    "central college": "high-road-central-college",
    "high road": "high-road-central-college",
    "beeston": "beeston-centre",
    "toton": "toton-lane",
    "phoenix": "phoenix-park",
    "clifton": "clifton-south",
    "southchurch drive": "southchurch-drive-north",
    "southchurch dr": "southchurch-drive-north",
    "southchurch": "southchurch-drive-north",
    "wilford ln": "wilford-lane",
    "shipstones": "shipstone-street",
    "shipstone": "shipstone-street",
    "butlers hill": "butler-s-hill",
    "butlers hil": "butler-s-hill",
    "butler hil": "butler-s-hill",
    "moore bridge": "moor-bridge",
    "moorebridge": "moor-bridge",
    "highbury": "highbury-vale",
    "university blvd": "university-boulevard",
    "meadows way": "meadows-way-west",
    "hyson green": "hyson-green-market",
    "cinder hill": "cinderhill",
    "river green": "rivergreen",
    "summerwood": "summerwood-lane",
    "inham": "inham-road",
    "bramcote": "bramcote-lane",
    "eskdale": "eskdale-drive",
    "gregory": "gregory-street",
    "chilwell": "chilwell-road",
    "compton": "compton-acres",
    "ruddington": "ruddington-lane",
    "radford": "radford-road",
    "cator": "cator-lane",
    "beaconsfield": "beaconsfield-street",
    "noel st": "noel-street",
    "middle st": "middle-street",
}

# Terminus a departure is *from* → (route_id, direction_id). Direction 0 leaves
# the northern terminus (Hucknall / Phoenix Park).
_FROM_TERMINUS: dict[str, tuple[str, int]] = {
    "hucknall": ("1", 0),
    "toton lane": ("1", 1),
    "toton": ("1", 1),
    "phoenix park": ("2", 0),
    "phoenix": ("2", 0),
    "clifton south": ("2", 1),
    "clifton centre": ("2", 1),
    "clifton": ("2", 1),
}
# "From Nottingham Station towards X" continues in that direction.
_TOWARDS: dict[str, tuple[str, int]] = {
    "toton lane": ("1", 0),
    "toton": ("1", 0),
    "hucknall": ("1", 1),
    "clifton south": ("2", 0),
    "clifton": ("2", 0),
    "phoenix park": ("2", 1),
    "phoenix": ("2", 1),
}

# "running" / "operating" sometimes sits between "service" and "between".
_BETWEEN_START = re.compile(
    r"no\s+(?:tram\s+)?services?(?:\s+[a-z']+){0,3}\s+between\b",
    re.IGNORECASE,
)
_WINDOW_CUT = re.compile(
    r"\b(?:due|affecting|please|sorry|http|shuttle|replacement|where|which|while|causing|caused)\b",
    re.IGNORECASE,
)
_LINE_NAME = re.compile(r"\bon the\b.{0,48}?\blines?\b", re.IGNORECASE)
_GENERIC_HEADER = re.compile(
    r"^(?:service(?:\s+(?:status|update))?|update)\.?$",
    re.IGNORECASE,
)
_RESUME = re.compile(
    r"all\s+lines\s+(?:are\s+)?(?:running|operating)|"
    r"running\s+to\s+all|"
    r"serving\s+all|"
    r"trams\s+(?:are|will\s+be|will\s+continue)\s+(?:running|operating)\s+to\s+all|"
    r"full\s+service|"
    r"regular\s+service|"
    r"frequent\s+\w*\s*service",
    re.IGNORECASE,
)
_NETWORK_OUT = re.compile(
    r"\bno\s+(?:tram\s+)?services?(?!\s+between)\b|"
    r"\bno\s+trams?(?:\s+will|\s+to)?\s+(?:run|operate)\b|"
    r"\bno\s+lines?\s+operating\b|"
    r"\ball\s+services?\s+(?:are\s+)?(?:cancelled|withdrawn|suspended)\b|"
    r"\bservices?\s+(?:are\s+)?suspended\b|"
    r"\bunable\s+to\s+operate\s+a\s+tram\s+service\b|"
    r"\bno\s+service\s+operating\b",
    re.IGNORECASE,
)
_REPLACEMENT_BUS = re.compile(
    r"replacement\s+bus(?:es)?|bus\s+replacement|shuttle\s+bus",
    re.IGNORECASE,
)
_DELAY = re.compile(
    r"extended\s+wait|longer\s+wait|waiting\s+times|"
    r"delays?\s+to\b|minor\s+delays|significant\s+delays|"
    r"experiencing\s+delays|with\s+delays",
    re.IGNORECASE,
)
_MONTHS = {name: i for i, name in enumerate(
    ("january", "february", "march", "april", "may", "june", "july",
     "august", "september", "october", "november", "december"), start=1)}
_DATE = r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+)\s+(\d{4})"
_DATE_RANGE = re.compile(rf"\bfrom\s+{_DATE}\s+(?:to|until|till)\s+{_DATE}", re.IGNORECASE)
_TIMETABLE_CUE = re.compile(
    r"\b(?:seasonal|amended|temporary|revised)\s+timetable\b|\btrams\s+will\s+run\s+every\s+\d+\s+minutes\b",
    re.IGNORECASE,
)
_CAUSES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bmedical\b", re.IGNORECASE), "MEDICAL_EMERGENCY"),
    (re.compile(r"\bpolice\b", re.IGNORECASE), "POLICE_ACTIVITY"),
    (re.compile(r"\b(?:collision|rtc|accident)\b", re.IGNORECASE), "ACCIDENT"),
    (re.compile(r"\b(?:broken[\s-]?down|fault|power)\b", re.IGNORECASE), "TECHNICAL_PROBLEM"),
    (re.compile(r"\b(?:strike|industrial\s+action)\b", re.IGNORECASE), "STRIKE"),
    (re.compile(r"\btrack\s*works?\b|\btrackworks\b", re.IGNORECASE), "MAINTENANCE"),
)
_CANCEL_CUE = re.compile(
    r"\b(?:cancellations?|cancelled|canceled|cancel|not\s+running|will\s+not\s+be\s+running|withdrawn)\b",
    re.IGNORECASE,
)
_CANCEL_END = re.compile(
    r"there\s+will\s+be\s+trams|trams\s+will\s+be\s+departing|"
    r"apologies\s+for|we(?:'|’)re\s+sorry|https?://|\btram\s+strike\b|"
    r"please\s+allow\s+extra|we\s+will\s+be\s+operating",
    re.IGNORECASE,
)
_TIME_TOKEN = r"(?:(?:[01]?\d|2[0-3])[:.][0-5]\d|0\d[0-5]\d)"
_TIME_LIST = rf"{_TIME_TOKEN}(?:[ \t]*(?:,|&|and)[ \t]*{_TIME_TOKEN})*"
_TERMINUS = r"hucknall|toton[ \t]+lane|toton|phoenix[ \t]+park|phoenix|clifton[ \t]+south|clifton[ \t]+centre|clifton"
_TIMES_FROM_STATION_TOWARDS = re.compile(
    rf"(?P<times>{_TIME_LIST})[ \t]+from[ \t]+(?:nottingham|nottm)[ \t]+station[ \t]+towards[ \t]+(?P<term>{_TERMINUS})\b",
    re.IGNORECASE,
)
_TOWARDS_THEN_TIMES = re.compile(
    rf"from[ \t]+(?:nottingham|nottm)[ \t]+station[ \t]+towards[ \t]+(?P<term>{_TERMINUS})[ \t]*[-:]?[ \t]*(?P<times>{_TIME_LIST})",
    re.IGNORECASE,
)
_FROM_THEN_TIMES = re.compile(
    rf"\bfrom[ \t]+(?P<term>{_TERMINUS})[ \t]*[-:]?[ \t]*(?P<times>{_TIME_LIST})",
    re.IGNORECASE,
)
_TERM_THEN_TIMES = re.compile(
    rf"\b(?P<term>{_TERMINUS})[ \t]*[-:]?[ \t]*(?P<times>{_TIME_LIST})",
    re.IGNORECASE,
)
_TIMES_THEN_FROM = re.compile(
    rf"(?P<times>{_TIME_LIST})[ \t]*,?[ \t]*(?:[A-Za-z]+[ \t]+){{0,3}}from[ \t]+(?P<term>{_TERMINUS})\b",
    re.IGNORECASE,
)
_LEAVE_AT = re.compile(
    rf"(?:leave|leaving)[ \t]+(?P<term>{_TERMINUS})[ \t]+at[ \t]+(?P<times>{_TIME_TOKEN})",
    re.IGNORECASE,
)
_TIMES_THEN_TERM = re.compile(
    rf"(?P<times>{_TIME_LIST})[ \t]*,?[ \t]+(?P<term>{_TERMINUS})\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class InformedEntity:
    """One GTFS-RT ``informed_entity`` selector."""

    agency_id: str | None = None
    route_id: str | None = None
    stop_id: str | None = None
    direction_id: int | None = None


@dataclass(frozen=True)
class Departure:
    """A cancelled clock time on a route direction."""

    hour: int
    minute: int
    route_id: str
    direction_id: int


@dataclass(frozen=True)
class Network:
    """Stop names, ATCO ids, and per-direction stop sequences."""

    agency_id: str
    atco: dict[str, str]
    aliases: tuple[tuple[str, str], ...]  # longest-first (normalized alias, stop_key)
    sequences: dict[str, tuple[tuple[str, ...], ...]]

    def stop_id(self, stop_key: str) -> str | None:
        return self.atco.get(stop_key)


def default_config_dir() -> Path:
    """``data/config`` next to the ``net_gtfs`` package (repo root or image root)."""
    return Path(__file__).resolve().parent.parent / "data" / "config"


@lru_cache(maxsize=4)
def load_network(config_dir: Path | None = None) -> Network:
    """Load stop aliases and route sequences from the versioned GTFS config."""
    config_dir = config_dir or default_config_dir()
    atco = {
        row["stop_key"]: row["atco"]
        for row in csv.DictReader((config_dir / "stop_atco.csv").open(encoding="utf-8"))
    }
    # stop_atco.csv still carries the old entrance stems used to join departure boards.
    # Published stop_ids are the NaPTAN parent stations.
    naptan = config_dir.parent / "sources" / "naptan-net-stops.csv"
    if naptan.exists():
        for row in csv.DictReader(naptan.open(encoding="utf-8")):
            if row["stop_type"] == "MET" and row["stop_key"] in atco:
                atco[row["stop_key"]] = row["atco"]
    alias_map: dict[str, str] = {}

    def add(alias: str, stop_key: str) -> None:
        if stop_key not in atco:
            return
        normalized = _normalize(alias)
        if len(normalized) < 3 or normalized in alias_map:
            return
        alias_map[normalized] = stop_key

    for alias, stop_key in _MANUAL_ALIASES.items():
        add(alias, stop_key)
    for row in csv.DictReader((config_dir / "stops.csv").open(encoding="utf-8")):
        add(row["stop_name"], row["stop_key"])
        stripped = re.sub(r"^the\s+", "", row["stop_name"], flags=re.IGNORECASE)
        if stripped != row["stop_name"]:
            add(stripped, row["stop_key"])

    sequences: dict[str, list[tuple[str, ...]]] = {}
    grouped: dict[tuple[str, str], list[tuple[int, str]]] = {}
    for row in csv.DictReader((config_dir / "route_stops.csv").open(encoding="utf-8")):
        grouped.setdefault((row["route_id"], row["direction_id"]), []).append(
            (int(row["seq"]), row["stop_key"])
        )
    for (route_id, _direction), stops in sorted(grouped.items()):
        ordered = tuple(stop_key for _seq, stop_key in sorted(stops))
        sequences.setdefault(route_id, []).append(ordered)

    agency_id = "NET"
    with (config_dir / "agency.csv").open(encoding="utf-8") as handle:
        agency_rows = list(csv.DictReader(handle))
    if agency_rows:
        agency_id = agency_rows[0]["agency_id"]

    aliases = tuple(sorted(alias_map.items(), key=lambda item: len(item[0]), reverse=True))
    return Network(
        agency_id=agency_id,
        atco=atco,
        aliases=aliases,
        sequences={route_id: tuple(dirs) for route_id, dirs in sequences.items()},
    )


def _parse_date(day: str, month: str, year: str) -> date | None:
    number = _MONTHS.get(month.lower())
    if number is None:
        return None
    try:
        return date(int(year), number, int(day))
    except ValueError:
        return None


def timetable_range(text: str) -> tuple[date, date] | None:
    """Dates of an announced timetable change, or ``None``.

    Needs both timetable wording ("seasonal timetable", "trams will run every 10 minutes") and an
    explicit "from 30 November 2026 to 31 January 2027" range.
    """
    if not _TIMETABLE_CUE.search(text):
        return None
    found = _DATE_RANGE.search(text)
    if not found:
        return None
    first = _parse_date(*found.group(1, 2, 3))
    last = _parse_date(*found.group(4, 5, 6))
    if first is None or last is None or last < first:
        return None
    return first, last


def timetable_end(text: str) -> datetime | None:
    """End of the London service day on the last date of the announced change."""
    span = timetable_range(text)
    if span is None:
        return None
    noon = datetime(span[1].year, span[1].month, span[1].day, 12, tzinfo=LONDON)
    return service_day_bounds(noon)[1]


def effect_for(text: str, *, kind: str, priority: int = 1) -> str:
    """GTFS-RT ``Alert.Effect`` name for a post.

    ``kind`` is ``\"cancellation\"``, ``\"disruption\"``, or ``\"clear\"``.
    Cancelled departures are decided before the apology line "delays to your
    journey", which is not itself a delay alert. Priority 2 with no more
    specific wording is an extended-wait alert. An announced timetable change
    is ``MODIFIED_SERVICE``.
    """
    if kind == "timetable":
        return "MODIFIED_SERVICE"
    if _BETWEEN_START.search(text):
        if _REPLACEMENT_BUS.search(text):
            return "DETOUR"
        return "REDUCED_SERVICE"
    if kind == "cancellation" or (kind != "clear" and parse_departures(text)):
        return "REDUCED_SERVICE"
    if _network_out(text):
        return "NO_SERVICE"
    if _DELAY.search(text) or priority == 2:
        return "SIGNIFICANT_DELAYS"
    if kind == "disruption":
        return "REDUCED_SERVICE"
    return "UNKNOWN_EFFECT"


def cause_for(text: str, *, kind: str) -> str:
    """GTFS-RT ``Alert.Cause`` name. First matching keyword wins."""
    if kind == "timetable":
        return "UNKNOWN_CAUSE"
    sample = text
    if kind == "cancellation":
        # Morning cancellation posts often paste a future strike notice underneath.
        sample = re.split(r"\btram\s+strike\b", text, maxsplit=1, flags=re.IGNORECASE)[0]
    for pattern, cause in _CAUSES:
        if pattern.search(sample):
            return cause
    return "UNKNOWN_CAUSE"


def header_for(title: str, subtitle: str, *, kind: str, effect: str) -> str:
    """Prefer the subtitle, unless it is the generic 'Service Status/Update' label."""
    if kind == "cancellation":
        return CANCELLATION_HEADER
    if kind == "timetable":
        return TIMETABLE_HEADER
    if subtitle and not _GENERIC_HEADER.match(subtitle.strip()):
        return subtitle.strip()
    if title and not _GENERIC_HEADER.match(title.strip()):
        return title.strip()
    return {
        "SIGNIFICANT_DELAYS": "Extended wait times",
        "NO_SERVICE": "No tram service",
        "DETOUR": "Replacement bus service",
        "REDUCED_SERVICE": "Reduced tram service",
    }.get(effect, "Service alert")


def resumes_service(text: str) -> bool:
    """True when the post says trams are running, even if some trips are cancelled."""
    return _RESUME.search(text) is not None


def has_section_closure(text: str) -> bool:
    return _BETWEEN_START.search(text) is not None


def network_outage(text: str) -> bool:
    return _network_out(text)


def parse_departures(text: str) -> list[Departure]:
    """Clock times of cancelled terminus or 'towards X' departures.

    Returns an empty list when the post uses 'cancelled' for something else
    (a called-off strike, a Park & Ride note) and lists no terminus times.
    """
    cleaned = _squash_space(text)
    departures: list[Departure] = []
    seen: set[tuple[int, int, str, int]] = set()
    for cue in _CANCEL_CUE.finditer(cleaned):
        # Times are often listed before the word "cancelled" or "withdrawn".
        before = cleaned[max(0, cue.start() - 400) : cue.start()]
        before = re.split(r"[.!?\n]", before)[-1]
        after = cleaned[cue.end() : cue.end() + 900]
        end = _CANCEL_END.search(after)
        if end:
            after = after[: end.start()]
        section = f"{before} {after}"
        # "towards X" is the opposite direction from a departure that leaves X.
        # Mask those spans before the from-terminus patterns run.
        for pattern, mapping in (
            (_TIMES_FROM_STATION_TOWARDS, _TOWARDS),
            (_TOWARDS_THEN_TIMES, _TOWARDS),
        ):
            section = _take_departures(section, pattern, mapping, departures, seen)
        section = _take_departures(
            section,
            _FROM_THEN_TIMES,
            _FROM_TERMINUS,
            departures,
            seen,
            reject_if_time_before_match=True,
        )
        section = _take_departures(section, _TIMES_THEN_FROM, _FROM_TERMINUS, departures, seen)
        section = _take_departures(section, _LEAVE_AT, _FROM_TERMINUS, departures, seen)
        section = _take_departures(
            section,
            _TERM_THEN_TIMES,
            _FROM_TERMINUS,
            departures,
            seen,
            reject_if_time_before_term=True,
        )
        section = _take_departures(
            section,
            _TIMES_THEN_TERM,
            _FROM_TERMINUS,
            departures,
            seen,
            reject_if_terminus_before_times=True,
        )
    return departures


def _take_departures(
    section: str,
    pattern: re.Pattern[str],
    mapping: dict[str, tuple[str, int]],
    departures: list[Departure],
    seen: set[tuple[int, int, str, int]],
    *,
    reject_if_time_before_term: bool = False,
    reject_if_terminus_before_times: bool = False,
    reject_if_time_before_match: bool = False,
) -> str:
    """Record departures for ``pattern`` and blank the matched spans.

    ``times then terminus`` and ``terminus then times`` both occur. A match is
    rejected when the preceding token shows it has grabbed the next pair.
    """
    chars = list(section)
    for match in pattern.finditer(section):
        if reject_if_time_before_match and _preceded_by_time(section, match.start()):
            continue
        if reject_if_time_before_term and _preceded_by_time(section, match.start("term")):
            continue
        if reject_if_terminus_before_times and _preceded_by_terminus(section, match.start("times")):
            continue
        term = re.sub(r"\s+", " ", match.group("term").lower()).strip()
        mapped = mapping.get(term)
        if mapped is None:
            continue
        route_id, direction_id = mapped
        for hour, minute in _split_times(match.group("times")):
            key = (hour, minute, route_id, direction_id)
            if key in seen:
                continue
            seen.add(key)
            departures.append(Departure(hour, minute, route_id, direction_id))
        for index in range(match.start(), match.end()):
            chars[index] = " "
    return "".join(chars)


def _preceded_by_time(section: str, start: int) -> bool:
    """True when a clock time sits on the same line immediately before ``start``."""
    prefix = section[:start]
    return re.search(rf"(?:{_TIME_TOKEN})[ \t]*\Z", prefix) is not None


def _preceded_by_terminus(section: str, start: int) -> bool:
    """True when a terminus name sits on the same line immediately before ``start``."""
    prefix = section[:start]
    return re.search(rf"(?:{_TERMINUS})[ \t]*\Z", prefix, flags=re.IGNORECASE) is not None


def informed_entities(network: Network, text: str, *, kind: str) -> list[InformedEntity]:
    """Route/stop selectors for a post. Never empty: the agency is the fallback."""
    if kind == "timetable":
        return [InformedEntity(agency_id=network.agency_id)]
    if kind != "cancellation":
        ranged = _closure_entities(network, text)
        if ranged:
            return ranged
    if kind == "cancellation" or parse_departures(text):
        by_direction: dict[tuple[str, int], None] = {}
        for departure in parse_departures(text):
            by_direction.setdefault((departure.route_id, departure.direction_id), None)
        if by_direction:
            return [
                InformedEntity(route_id=route_id, direction_id=direction_id)
                for route_id, direction_id in sorted(by_direction)
            ]
    routes = named_routes(text)
    if routes:
        return [InformedEntity(route_id=route_id) for route_id in routes]
    return [InformedEntity(agency_id=network.agency_id)]


def named_routes(text: str) -> list[str]:
    """Route ids explicitly cued by a line or terminus name. Empty if neither."""
    normalized = _normalize(text)
    route_1 = re.search(r"\b(hucknall|toton|green line|line 1)\b", normalized) is not None
    route_2 = re.search(r"\b(phoenix|clifton|purple line|line 2)\b", normalized) is not None
    if route_1 and route_2:
        return ["1", "2"]
    if route_1:
        return ["1"]
    if route_2:
        return ["2"]
    return []


def closure_stop_pairs(text: str, network: Network) -> list[tuple[str, str]]:
    """Resolved ``(stop_key, stop_key)`` pairs from 'no service between' clauses."""
    prepared = _prepare(text)
    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for match in _BETWEEN_START.finditer(prepared):
        window = prepared[match.end() : match.end() + 280]
        window = window.lstrip(" \t\r\n;:,.-")
        cut = _WINDOW_CUT.search(window)
        if cut:
            window = window[: cut.start()]
        clauses = re.split(
            r"\b(?:and also|and between|plus|as well as)\b|;",
            window,
            flags=re.IGNORECASE,
        )
        for clause in clauses:
            stops = _stops_in_order(clause, network)
            if len(stops) < 2:
                continue
            for other in stops[1:]:
                if other == stops[0]:
                    continue
                key = (stops[0], other)
                if key not in seen:
                    seen.add(key)
                    pairs.append(key)
    return pairs


def service_day_bounds(moment: datetime) -> tuple[datetime, datetime]:
    """``[start, end)`` of the Europe/London service day containing ``moment``.

    The start is 04:00 local. Arithmetic uses ``zoneinfo`` so the 25 October
    clock change is 25 real hours, not a hard-coded +01:00.
    """
    local = _as_london(moment)
    service_date = local.date()
    if local.hour < SERVICE_DAY_START_HOUR:
        service_date -= timedelta(days=1)
    start = datetime(
        service_date.year,
        service_date.month,
        service_date.day,
        SERVICE_DAY_START_HOUR,
        0,
        tzinfo=LONDON,
    )
    next_day = service_date + timedelta(days=1)
    end = datetime(
        next_day.year,
        next_day.month,
        next_day.day,
        SERVICE_DAY_START_HOUR,
        0,
        tzinfo=LONDON,
    )
    return start, end


def clock_on_service_day(created: datetime, hour: int, minute: int) -> datetime:
    """A wall-clock time on the same London service day as ``created``.

    Times before 04:00 belong to the next calendar morning (still that service
    day). The instant is built with ``zoneinfo`` so BST and GMT both resolve.
    """
    start, _end = service_day_bounds(created)
    service_date = start.date()
    day = service_date + timedelta(days=1) if hour < SERVICE_DAY_START_HOUR else service_date
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=LONDON)


def disruption_end(created: datetime, *, cap: timedelta | None = None) -> datetime:
    """``created`` plus the safety cap.

    A newer service-state post (another disruption, or a quiet
    "All Lines Running" update) may end the alert sooner. There is no
    same-day cutoff: this follows how thetram.net keeps the latest
    service-status post visible until it is replaced.
    """
    return created + (cap if cap is not None else DISRUPTION_CAP)


def cancellation_end(created: datetime, departures: list[Departure]) -> datetime:
    """Last listed departure on the post's service day, plus ``CANCELLATION_MARGIN``."""
    last = max(clock_on_service_day(created, item.hour, item.minute) for item in departures)
    return last + CANCELLATION_MARGIN


def posix_seconds(moment: datetime) -> int:
    """UTC instant as POSIX seconds. ``created`` timestamps are already UTC."""
    aware = moment if moment.tzinfo is not None else moment.replace(tzinfo=ZoneInfo("UTC"))
    return int(aware.timestamp())


def _closure_entities(network: Network, text: str) -> list[InformedEntity]:
    entities: list[InformedEntity] = []
    seen: set[tuple[str, str]] = set()
    for left, right in closure_stop_pairs(text, network):
        for route_id, stop_keys in _ranges_for(network, left, right):
            for stop_key in stop_keys:
                stop_id = network.stop_id(stop_key)
                if not stop_id:
                    continue
                ident = (route_id, stop_id)
                if ident in seen:
                    continue
                seen.add(ident)
                entities.append(InformedEntity(route_id=route_id, stop_id=stop_id))
    return entities


def _ranges_for(network: Network, left: str, right: str) -> list[tuple[str, list[str]]]:
    """Inclusive stop keys between the two stops on each route that contains both.

    Both directions are unioned, so a closure across the Hyson Green loop covers
    the northbound and southbound stops that sit between the endpoints.
    """
    ranges: list[tuple[str, list[str]]] = []
    for route_id, directions in network.sequences.items():
        ordered: list[str] = []
        seen: set[str] = set()
        for sequence in directions:
            if left not in sequence or right not in sequence:
                continue
            start, end = sorted((sequence.index(left), sequence.index(right)))
            for stop_key in sequence[start : end + 1]:
                if stop_key not in seen:
                    seen.add(stop_key)
                    ordered.append(stop_key)
        if ordered:
            ranges.append((route_id, ordered))
    return ranges


def _stops_in_order(text: str, network: Network) -> list[str]:
    normalized = _normalize(_strip_line_names(text))
    found: list[str] = []
    index = 0
    while index < len(normalized):
        if normalized[index] == " ":
            index += 1
            continue
        matched: tuple[str, str, int] | None = None
        for alias, stop_key in network.aliases:
            end = index + len(alias)
            if not normalized.startswith(alias, index):
                continue
            if end != len(normalized) and normalized[end] not in " /":
                continue
            matched = (alias, stop_key, end)
            break
        if matched is None:
            if normalized[index] in "/":
                index += 1
                continue
            next_space = normalized.find(" ", index)
            index = len(normalized) if next_space < 0 else next_space
            continue
        alias, stop_key, end = matched
        if not found or found[-1] != stop_key:
            found.append(stop_key)
        index = end
        while True:
            rest = normalized[index:].lstrip(" /")
            if rest.startswith(alias) and (len(rest) == len(alias) or rest[len(alias)] in " /"):
                index += len(normalized[index:]) - len(rest) + len(alias)
                continue
            break
    return found


def _prepare(text: str) -> str:
    text = text.replace("\u00a0", " ").replace("\u200b", "").replace("\ufeff", "")
    text = re.sub(
        r"high\s+road\s*[-–—]\s*central\s+college",
        "High Road Central College",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\s+[-–—]\s+", " and ", text)
    text = text.replace("&", " and ")
    # Staff sometimes paste the same sentence twice. Collapse one immediate repeat.
    text = re.sub(r"(.{30,}?)\s+\1", r"\1", text, count=1)
    return text


def _strip_line_names(text: str) -> str:
    return _LINE_NAME.sub(" ", text)


def _normalize(text: str) -> str:
    text = text.replace("\u00a0", " ").replace("\u200b", "")
    text = text.replace("’", "'").replace("‘", "'").replace("'", "")
    text = text.replace("&", " and ")
    text = text.lower()
    text = re.sub(r"[^a-z0-9/\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _squash_space(text: str) -> str:
    text = text.replace("\u00a0", " ").replace("\u200b", " ")
    return re.sub(r"[ \t]+", " ", text)


def _split_times(raw: str) -> list[tuple[int, int]]:
    times: list[tuple[int, int]] = []
    for token in re.findall(_TIME_TOKEN, raw):
        if ":" in token or "." in token:
            hour_text, minute_text = re.split(r"[:.]", token)
        else:
            hour_text, minute_text = token[:2], token[2:]
        hour, minute = int(hour_text), int(minute_text)
        if hour > 23 or minute > 59:
            continue
        times.append((hour, minute))
    return times


def _network_out(text: str) -> bool:
    if _BETWEEN_START.search(text):
        return False
    if _NETWORK_OUT.search(text):
        return True
    return (
        re.search(r"\b(?:strike|industrial\s+action)\b", text, re.IGNORECASE) is not None
        and re.search(r"\bno\s+(?:tram\s+)?service\b|\bno\s+trams\b", text, re.IGNORECASE) is not None
    )


def _as_london(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=ZoneInfo("UTC"))
    return moment.astimezone(LONDON)
