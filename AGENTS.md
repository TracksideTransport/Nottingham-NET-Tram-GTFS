# Agent notes

This repository builds an unofficial, community-maintained GTFS Schedule + Fares v2 feed
for Nottingham Express Transit. It is not endorsed by NET or Tramlink Nottingham.

## Commands

```bash
python -m pip install -r requirements.txt
python -m pytest -q
python -m net_gtfs build --tnds path/to/notts_NEXT_TRAM_NETTRAM.xml
python -m net_gtfs build --allow-partial
python -m net_gtfs.service_alerts --interval-seconds 0
python -m net_gtfs.service_alerts --serve --bind 127.0.0.1:8080 --gtfs-zip path/to/nottingham-net-tram-gtfs.zip
```

The static build writes `build/net-gtfs.zip`. Do not commit `build/` or the TNDS XML.

## Sources and constraints

- Timetable: Traveline National Dataset, operator `NEXT`, file
  `notts_NEXT_TRAM_NETTRAM.xml` from `EM.zip`. Fetch it; do not commit it.
- Geometry: `data/sources/ncc-tram-route.geojson` (Nottingham City Council, OGL v3.0,
  contains OS data). `net_gtfs/shapes.py` nodes the per-rail CAD, bridges a 4.8 m gap
  north of Butler's Hill, and routes by stop order. Do not add OpenStreetMap geometry.
- Stops: `data/sources/naptan-net-stops.csv` (NaPTAN, OGL v3.0). Platform
  `stop_id` values (`9400ZZNO…`) must not be changed.
- Station access: `data/config/entrances.csv`, `nodes.csv`, `pathways.csv` and
  `levels.txt` describe entrances, lifts and stairs at Queen's Medical Centre
  and Nottingham Station only. Coordinates must come from an OGL source
  (NaPTAN, NCC Public Rights of Way) or a documented community survey. Never
  trace or copy OpenStreetMap geometry or NET copyrighted maps. Rows without a
  licence-clean coordinate stay in the CSV and are omitted from the feed.
- **Naming rule for entrances:** once the wording on a station sign is
  confirmed, `location_type=2` `stop_name` (and `signposted_as`, if used)
  must match that wording exactly. Until then, use a neutral descriptive
  name in the feed (for example `Queen's Medical Centre entrance (Science
  Road)`), leave `sign_text` blank in `data/config/entrances.csv`, and keep
  `sign_status=unconfirmed`. Do not put unconfirmed sign wording in the
  feed. Lift node names keep the community-maintained NET customer-lift
  labels (they must match the live lift-status names). Do not scrape
  thetram.net for sign text.
- Fares: `data/community/fares.csv`. Facts only. Do not scrape thetram.net for fares,
  and do not store staff emails.
- Service alerts: a keyless GET of Firestore project `net-go-live`, collection
  `service-status` only, is an explicit exception (the maintainer accepts the NET
  Terms of Use risk of republishing verbatim alert text). Do not add an API key.
  Do not read `users`, `sales`, `products` or `products-v2`. Do not scrape
  thetram.net for a fallback or for lift status. Drop `createdBy` while parsing;
  never store, log or publish it. Poll at 60–120 seconds (default 90). Serve
  `/alerts.pb`, `/alerts.json`, `/health` and `/gtfs.zip`. Bind to loopback unless
  the operator has chosen to publish the server. Do not deploy from this checkout.
  Disruption alerts stay active until a later service-state post supersedes them,
  with a 48-hour safety cap from creation (`--disruption-cap-hours`). Timetable
  alerts use their announced date range. Cancellation alerts end at the last
  departure plus 30 minutes unless superseded sooner.
- Do not commit Firestore dumps, captured NET post text, or thetram.net HTML.
  Tests use synthetic fixtures only.
- The container image is `ghcr.io/tracksidetransport/nottingham-net-tram-gtfs`.
  `.github/workflows/publish-image.yml` builds it on pull requests (no push) and
  pushes semver plus `latest` tags when a GitHub release is published. The zip
  baked into the image is the release asset `nottingham-net-tram-gtfs.zip`, not a
  TNDS rebuild. Do not cut a release or push the image unless asked.
- There are two lines. Route 1 is the Green line, Hucknall–Toton Lane, `route_color` `52B158` with black text. Route 2 is the Purple line, Phoenix Park–Clifton South, `route_color` `604E9B` with white text. Those hex values come from NET’s official route-map SVG on thetram.net. Direction 0 leaves the northern terminus (Hucknall or Phoenix Park). TXC “outbound” is direction 1.

## Validation

`net_gtfs.validate` allows equal consecutive stop times (zero-minute TNDS run times) and
fails on decreasing times. Timeframe `service_id` values must exist in `calendar.txt`
(the community day-type services are added after the TNDS calendar is written).

CI runs MobilityData `gtfs-validator` 8.0.1 (pinned jar, SHA-256 in
`tools/gtfs-validator-8.0.1-cli.jar.sha256`, Java 17) on the published
`nottingham-net-tram-gtfs.zip` release asset, not a TNDS rebuild. Fail the job
on any ERROR-severity notice; warnings are allowed. Do not add a GTFS-Realtime
validator unless a simple pinned CLI exists.
