# Licensing and attribution

This is an unofficial, community-maintained project. It is **not endorsed by NET or
Tramlink Nottingham**.

The generator **code** is MIT-licensed (see `LICENSE`). The **data** in a built feed
comes from several openly licensed sources and from community-maintained fare facts.
Please keep the attributions below in any redistribution of the feed or of the
geometry and stop files.

## Sources

| Layer | Files | Source | Licence | Required attribution |
|---|---|---|---|---|
| Timetable | `trips.txt`, `stop_times.txt`, `calendar.txt`, `calendar_dates.txt` | Traveline National Dataset (TNDS), file `notts_NEXT_TRAM_NETTRAM.xml` from East Midlands `EM.zip` | Open Government Licence v3.0 | Contains public sector information licensed under the Open Government Licence v3.0 |
| Route geometry | `shapes.txt`, `data/sources/ncc-tram-route.geojson` | Nottingham City Council “Tram Route” open-data layer | Open Government Licence v3.0 | Nottingham City Council. Contains OS data © Crown copyright and database right 2026 |
| Stop identifiers and coordinates | `stops.txt`, `data/sources/naptan-net-stops.csv` | NaPTAN, Department for Transport | Open Government Licence v3.0 | © Department for Transport / NaPTAN, OGL v3.0 |
| Fares | Fares v2 files, `data/community/fares.csv` | Community-maintained local knowledge | Facts contributed by the community; no official NET licence | Credit as community-maintained; not an official NET product |
| Off-peak windows | `timeframes.txt`, `data/community/timeframes.csv` | Community-maintained | Same as fares | Same as fares |
| Service-alert text | `alerts.pb`, `service-alerts.json`, `/alerts.pb` | NETGO Firestore `service-status` posts | © Tramlink Nottingham Ltd | Unofficial app backend, not an open-data feed. The maintainer accepts the risk of redistributing verbatim alert wording in a public feed. Attribute the text to NET. Do not store or publish staff emails. Poll politely. Other NETGO / Firestore collections remain out of bounds. |

The built feed’s `attributions.txt` repeats these credits.

Open Government Licence v3.0: https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/

## What this snapshot does not include

- No OpenStreetMap geometry. The previous private feed used OSM ways for `shapes.txt` and
  for station entrances and pathways (ODbL 1.0). Those files are not in this repository.
  Station entrances, levels and pathways are therefore a **known gap**.
- No NET departure-board images, OCR output, leaflet PDFs, KML, thetram.net page captures
  or Firestore dumps. Tests use synthetic service-status fixtures only.
- The Traveline TransXChange file itself is **not** committed. Users fetch it under the
  TNDS terms (see the README).

## Endorsement

Use of OGL data and of community fare facts does not imply endorsement by the Department
for Transport, Traveline, Nottingham City Council, Ordnance Survey, NET or Tramlink
Nottingham.

## Service alerts

The generator may publish GTFS-Realtime Service Alerts whose header and
description copy wording that NET staff write for passengers. That wording is
© Tramlink Nottingham Ltd. The Firestore `service-status` collection in project
`net-go-live` is the backend of the NETGO app. It is publicly readable today
without a key, but it is **not** an open-data feed and NET can change or
withdraw it.

The [NET Website and App Terms of Use](https://www.thetram.net/hubfs/Tramlink%20-%20Website%20%26%20App%20Terms%20of%20Use-1.pdf?hsLang=en)
(also linked from https://www.thetram.net/terms-conditions) grant personal,
non-commercial use of the website and app, forbid scraping or redistributing
their content, and require prior written permission for any other use of that
content. The maintainer of this project has chosen to run a public alerts feed
that may include verbatim NET wording, and **accepts that risk**. Redistributing
`alerts.pb` is not an open-data licence from NET. Attribute alert text to NET.
Drop `createdBy` (a staff email) before anything is stored or published. Poll at
60–120 seconds with a descriptive User-Agent.

Reading the `service-status` collection is an **explicit, documented exception**
to the general rule that this repository does not use NETGO or Firestore
backends. The `users`, `sales`, `products`, `products-v2` and any other
collection must not be read. The Firebase API key embedded in the NETGO app
must not be used. Thetram.net must not be scraped for alerts or fares.

## Generator code

The `net_gtfs` generator and publisher code in this repository is MIT-licensed
(see `LICENSE`). Only the *derived transit data* and the *alert wording*
carry the third-party obligations above.
