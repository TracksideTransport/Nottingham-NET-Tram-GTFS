# Agent notes

This repository builds an unofficial, community-maintained GTFS Schedule + Fares v2 feed
for Nottingham Express Transit. It is not endorsed by NET or Tramlink Nottingham.

## Commands

```bash
python -m pip install -r requirements.txt
python -m pytest -q
python -m net_gtfs build --tnds path/to/notts_NEXT_TRAM_NETTRAM.xml
python -m net_gtfs build --allow-partial
```

The static build writes `build/net-gtfs.zip`. Do not commit `build/` or the TNDS XML.

## Sources and constraints

- Timetable: Traveline National Dataset, operator `NEXT`, file
  `notts_NEXT_TRAM_NETTRAM.xml` from `EM.zip`. Fetch it; do not commit it.
- Geometry: `data/sources/ncc-tram-route.geojson` (Nottingham City Council, OGL v3.0,
  contains OS data). `net_gtfs/shapes.py` nodes the per-rail CAD, bridges a 4.8 m gap
  north of Butler's Hill, and routes by stop order. Do not add OpenStreetMap geometry.
- Stops: `data/sources/naptan-net-stops.csv` (NaPTAN, OGL v3.0). There are no station
  entrances or pathways in this snapshot.
- Fares: `data/community/fares.csv`. Facts only. Do not scrape thetram.net, do not add
  Firestore or NETGO backends, and do not store staff emails.
- Route 1 is Toton Lane–Hucknall. Route 2 is Phoenix Park–Clifton South. Direction 0
  leaves the northern terminus (Hucknall or Phoenix Park). TXC “outbound” is direction 1.

## Validation

`net_gtfs.validate` allows equal consecutive stop times (zero-minute TNDS run times) and
fails on decreasing times. Timeframe `service_id` values must exist in `calendar.txt`
(the community day-type services are added after the TNDS calendar is written).
