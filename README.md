# Nottingham Express Transit GTFS (unofficial)

A community-maintained GTFS Schedule and Fares v2 feed for Nottingham Express Transit (NET).
**This project is unofficial and is not endorsed by NET or Tramlink Nottingham.**

The timetable comes from the Traveline National Dataset (TNDS), the route geometry from a
Nottingham City Council open-data layer, and stop identifiers from NaPTAN. Some entrance
coordinates at Nottingham Station come from the council's Public Rights of Way layer.
Fares, and the station-access facts at Queen's Medical Centre and Nottingham Station,
are community-maintained local knowledge. The official sources are published under the
Open Government Licence v3.0. See `LICENSING.md` and `ATTRIBUTION.md` for the wording you
must keep.


## The two lines

NET has **two tram lines**, which share the city-centre tracks and then split to
four termini. The colours below are the stroke values on NET’s official route
map SVG, published on [the Network Information page](https://www.thetram.net/network-information)
(`https://www.thetram.net/hubfs/net-route-map-v2.svg`). Hex codes are facts, not
a licence to use NET’s artwork. Wikipedia’s adjacent-stations module uses
different values (`#01796F` / `#543C93`); this feed follows the operator’s map.

| Line | Colour | `route_color` | `route_text_color` | Termini |
|---|---|---|---|---|
| Line 1 | Green | `52B158` | `000000` (black, for contrast) | Hucknall – Toton Lane |
| Line 2 | Purple | `604E9B` | `FFFFFF` (white) | Phoenix Park – Clifton South |

`route_short_name` is `1` or `2`. `route_long_name` is of the form
`Line 1 (Green): Toton Lane – Hucknall`. The published v1.0.0 zip still has
earlier approximate colours; a later release will pick up these values.

## Download the feed

The latest release is a GTFS Schedule and Fares v2 zip, valid from
18 August 2026 to 18 August 2027:

https://github.com/TracksideTransport/Nottingham-NET-Tram-GTFS/releases/latest/download/nottingham-net-tram-gtfs.zip

That link always points at the latest release asset. The project is unofficial and is
not endorsed by NET or Tramlink Nottingham. Please keep the attributions in
`ATTRIBUTION.md` if you redistribute the feed.

## Build the feed

You need Python 3.11 or later, and a copy of the NET TransXChange file from TNDS.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m net_gtfs build --tnds path/to/notts_NEXT_TRAM_NETTRAM.xml
```

The output is `build/gtfs/` and `build/net-gtfs.zip`.

### How to fetch the TNDS file

1. Register for Traveline National Dataset access and use the TNDS FTP service
   (`ftp.tnds.basemap.co.uk`; there is also a web login at
   `http://ftp.tnds.basemap.co.uk/Account/Login.aspx`).
2. Download the East Midlands regional zip, `EM.zip`.
3. Extract `notts_NEXT_TRAM_NETTRAM.xml` (operator code `NEXT`, service `NETTRAM`).
4. Do not commit that XML file to this repository. TNDS terms require you to fetch your
   own copy.

A GitHub Actions workflow at `.github/workflows/build-tnds.yml` can do this on a manual
run if you add `TNDS_FTP_USER` and `TNDS_FTP_PASSWORD` as repository secrets. It does not
run on push.

Without a TNDS file you can still build stops, shapes and fares:

```bash
python -m net_gtfs build --allow-partial
```

## Known limitations

- **Busy-hour times may be one minute off the published boards.** TNDS uses whole-minute
  run times; NET’s boards sometimes print the other side of a half-minute. The difference
  is almost entirely in the 7.5-minute headway bands.
- **No winter / seasonal weekday timetable.** NET’s 30 November to 31 January temporary
  weekday service (and Christmas Eve / New Year’s Eve) is not in the TNDS file used here.
- **Bank holidays follow TNDS, not always NET’s notice.** TNDS has no Boxing Day 2026
  service and treats Good Friday as a weekday. NET’s own notice has said Boxing Day,
  28 December and 1 January run a Sunday service. A later contribution could override
  this in `calendar_dates.txt`.
- **A few trips have zero-minute run times** between a pair of stops (equal consecutive
  times). That is valid GTFS and is accepted by the repo validator.
- **Two QMC exits are not yet in the feed.** The hospital end of the Sir Peter
  Mansfield Bridge, and the Treatment Centre walkway, are recorded as community
  facts in `data/config/entrances.csv` but have no licence-clean coordinate yet.
- **Entrance sign wording is not in the feed yet.** Names in `stops.txt` are
  neutral location labels until a local survey confirms the signs. See the
  station-access section below.
- **Fares are community-maintained** and may lag official changes. See
  `data/community/CONTRIBUTING.md`.
- **Fare timeframes** describe weekday off-peak (from 09:30) and all-day weekends. They
  do not yet special-case bank holidays.



## Station entrances, lifts and stairs

Queen's Medical Centre and Nottingham Station are the two elevated stops. The
feed gives each a parent station, platforms (NaPTAN `9400ZZNO…` identifiers,
unchanged), entrances (`location_type=2`), generic nodes for the customer lifts,
`levels.txt` and `pathways.txt`. Street-level stops have no pathways.

Entrance `stop_name` values are **neutral location labels** for now (for
example `Queen's Medical Centre entrance (Science Road)`). The rule that a
confirmed name must match the station sign exactly is recorded in `AGENTS.md`,
but unconfirmed sign wording is kept out of the feed (`sign_status=unconfirmed`,
blank `sign_text`). Lift node names follow NET's customer-lift labels.

| Station | In the feed | Held back |
|---|---|---|
| Queen's Medical Centre | Entrances on Science Road and South Road; lifts *QMC - Tram platform lift* and *QMC - A52/Science Road lift*; stairs beside both lifts | Hospital footbridge (Sir Peter Mansfield Bridge) and Treatment Centre walkway (no licence-clean coordinate) |
| Nottingham Station | Entrances on Station Street, Carrington Street, the car-park side of the footbridge, and Queen's Road; lift *Nottingham Station - Station Street lift*; stairs at Station Street and down to Queen's Road; lift and escalators through the railway station to Carrington Street | — |

Coordinates come from NaPTAN (OGL) or from Nottingham City Council definitive
footpath 28 (OGL). The Science Road entrance uses the nearest NaPTAN point on
that road (an inactive bus stop), not a surveyed lift-door position. Pathway
traversal times for lifts, stairs and escalators are allowances, not measured
times, and stair counts are not known from an OGL source. The config CSVs in
`data/config/` have `provenance` and `licence` columns. See
`data/sources/README.md` for how to regenerate the extracts, and
`data/community/CONTRIBUTING.md` for how to correct a sign or a coordinate.

Lift node identifiers (`qmc-lift-tram-platform`, `qmc-lift-science`,
`not-lift-station-street`) and the matching elevator `pathway_id` values are
stable, so a later elevator-alert feed can point at them.

## Live service alerts and the container image

A small HTTP server polls the NETGO Firestore `service-status` collection (a keyless
read of that collection only) and serves GTFS-Realtime Service Alerts together with
the published static GTFS zip:

| Path | Contents |
|---|---|
| `GET /gtfs.zip` | The static Schedule + Fares v2 zip baked into the image |
| `GET /alerts.pb` | GTFS-Realtime `FULL_DATASET` feed of active service alerts |
| `GET /alerts.json` | The same alerts as JSON, with no staff identity |
| `GET /health` | Status only (counts, freshness, whether the zip is present). No alert wording |

```bash
python -m net_gtfs.service_alerts --serve --bind 127.0.0.1:8080 --gtfs-zip path/to/nottingham-net-tram-gtfs.zip
```

Polling defaults to 90 seconds (the polite range is 60–120). The client sends a
descriptive User-Agent, times out, backs off on transient errors, and refuses
redirects. The last successful `alerts.pb` is kept and marked stale if a later
poll fails. There is no scrape of thetram.net and no lift-status collector.

Staff emails in the Firestore `createdBy` field are dropped at parse time and are
never stored, logged or published. Route and stop identifiers match this
repository’s public feed (`agency_id` `NET`, routes `1` and `2`, NaPTAN parent
stations `9400ZZNO…`). Direction 0 leaves Hucknall or Phoenix Park.

A disruption (service-state) alert stays active until a newer service-state post
supersedes it — for example a priority-3 “All Lines Running” update, or another
disruption — with a 48-hour safety cap measured from creation. That follows how
thetram.net keeps the latest service-status post visible until it is replaced,
rather than dropping it overnight. The cap is configurable with
`--disruption-cap-hours` (default 48). Timetable (`MODIFIED_SERVICE`) alerts
keep their announced date range. Cancelled-departure alerts end at the last
listed departure plus 30 minutes, or sooner if a later post supersedes them.

### Terms of use (please read)

The alert **text** (titles, subtitles and messages) is wording that NET staff
publish for passengers. It is © Tramlink Nottingham Ltd. The NET Website and
App Terms of Use (https://www.thetram.net/terms-conditions) allow personal,
non-commercial use of the website and app, forbid scraping or redistributing
their content, and require written permission for any other use of that
content. The Firestore collection is an unofficial app backend, not an
open-data feed. NET may change or lock it.

The maintainer has chosen to run a public feed that may include that verbatim
wording, and accepts that risk. This repository ships the **code** for that
publisher; it does not itself deploy a server. Using the publisher, or
redistributing `alerts.pb`, is your decision and is at your own risk. Attribute
alert text to NET. Permission requests go to Nottingham Trams Ltd
(info@thetram.net).

### Container image

The image is `ghcr.io/tracksidetransport/nottingham-net-tram-gtfs`. It is built
and pushed by `.github/workflows/publish-image.yml` when a GitHub release is
published, tagged with the release semver and `latest`. Pull requests build the
image but do not push it. Nothing in this repository deploys the image to a
host.

The static zip inside the image is the GitHub release asset
`nottingham-net-tram-gtfs.zip` (the same file as the
[latest release download](https://github.com/TracksideTransport/Nottingham-NET-Tram-GTFS/releases/latest/download/nottingham-net-tram-gtfs.zip)).
It is **not** rebuilt from TNDS in the image workflow, so a pull-request or
release image build does not need the Traveline FTP. On a release, the
workflow uses the zip attached to that tag; on a pull request it uses the
latest published release. Attach `nottingham-net-tram-gtfs.zip` to the GitHub
release before, or as part of, publishing the release.

To build the image locally, first fetch the published zip, then build:

```bash
mkdir -p docker
gh release download --repo TracksideTransport/Nottingham-NET-Tram-GTFS \
  --pattern nottingham-net-tram-gtfs.zip --output docker/gtfs.zip
docker compose build
docker compose up --no-build
```

`docker-compose.yml` publishes the server on `127.0.0.1:8080` only. Do not
commit `docker/gtfs.zip`.

One-shot file output, without the HTTP server:

```bash
python -m net_gtfs.service_alerts --interval-seconds 0
```

Pass `--disruption-cap-hours` to change the disruption safety cap (default 48).

That writes `build/status/alerts.pb` and `build/status/service-alerts.json`.

## Licence

- Code: MIT (see `LICENSE`).
- Data: Open Government Licence v3.0, with the attributions in `ATTRIBUTION.md`.
  Fares and station-access facts are community facts, not an official NET product.
- Alert text served by `/alerts.pb` is © Tramlink Nottingham Ltd. See
  `LICENSING.md`.

## Tests

```bash
pip install -r requirements.txt
python -m pytest -q
```

Tests use a synthetic TransXChange fixture. They do not need a TNDS login.

GitHub Actions also runs MobilityData `gtfs-validator` 8.0.1 (Java 17, pinned
CLI jar) on the published Schedule zip. There is no committed `build/` output, so
the Tests workflow uses the latest `nottingham-net-tram-gtfs.zip` release asset;
the container-image workflow uses that same latest asset on a pull request, and
the asset attached to a published release before the image is built or pushed.
Neither path needs the Traveline FTP. The job fails on any ERROR-severity
notice and allows warnings. The HTML and JSON reports are uploaded as
artifacts, and the job summary lists the error and warning counts.

The official GTFS-Realtime validator is not run in CI: MobilityData does not
publish a prebuilt CLI jar, and wiring a from-source Maven build is more than
this check needs.
