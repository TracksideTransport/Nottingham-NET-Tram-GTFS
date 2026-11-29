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

The built feed’s `attributions.txt` repeats these credits.

Open Government Licence v3.0: https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/

## What this snapshot does not include

- No OpenStreetMap geometry. The previous private feed used OSM ways for `shapes.txt` and
  for station entrances and pathways (ODbL 1.0). Those files are not in this repository.
  Station entrances, levels and pathways are therefore a **known gap**.
- No NET departure-board images, OCR output, leaflet PDFs, KML, thetram.net page captures
  or Firestore dumps.
- The Traveline TransXChange file itself is **not** committed. Users fetch it under the
  TNDS terms (see the README).

## Endorsement

Use of OGL data and of community fare facts does not imply endorsement by the Department
for Transport, Traveline, Nottingham City Council, Ordnance Survey, NET or Tramlink
Nottingham.
