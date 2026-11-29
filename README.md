# Nottingham Express Transit GTFS (unofficial)

A community-maintained GTFS Schedule and Fares v2 feed for Nottingham Express Transit (NET).
**This project is unofficial and is not endorsed by NET or Tramlink Nottingham.**

The timetable comes from the Traveline National Dataset (TNDS), the route geometry from a
Nottingham City Council open-data layer, and stop identifiers from NaPTAN. Fares are
community-maintained local knowledge. All three official sources are published under the
Open Government Licence v3.0. See `LICENSING.md` and `ATTRIBUTION.md` for the wording you
must keep.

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
- **Station entrances, levels and pathways are not included.** They previously came from
  OpenStreetMap (ODbL) and are not redistributed here.
- **Fares are community-maintained** and may lag official changes. See
  `data/community/CONTRIBUTING.md`.
- **Fare timeframes** describe weekday off-peak (from 09:30) and all-day weekends. They
  do not yet special-case bank holidays.

## Licence

- Code: MIT (see `LICENSE`).
- Data: Open Government Licence v3.0, with the attributions in `ATTRIBUTION.md`.
  Fares are community facts, not an official NET product.

## Tests

```bash
pip install -r requirements.txt
python -m pytest -q
```

Tests use a synthetic TransXChange fixture. They do not need a TNDS login.
