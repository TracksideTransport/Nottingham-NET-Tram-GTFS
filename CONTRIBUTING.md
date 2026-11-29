# Contributing

Thank you for helping with this unofficial, community-maintained NET GTFS feed. The
project is not endorsed by NET or Tramlink Nottingham.

## Ways to help

- **Fares and off-peak windows.** Update `data/community/fares.csv` and
  `data/community/timeframes.csv`. Please read `data/community/CONTRIBUTING.md` first.
- **Calendar overrides.** If you can confirm how NET will run Boxing Day, Good Friday or
  the winter weekday timetable, propose a `calendar_dates.txt` override and a short note
  in the README limitations list. Do not scrape thetram.net to do this.
- **Code and tests.** Open a pull request with tests. Run `python -m pytest -q` locally.
- **Service alerts.** Matcher and HTTP-server changes should come with synthetic
  fixtures only. Do not add captured NET post text or Firestore dumps.
- **Validation.** After a TNDS-backed build, a run of MobilityData `gtfs-validator` on
  `build/net-gtfs.zip` is welcome.

## What not to add

Please do not commit:

- the TNDS XML file, or any other Traveline extract
- NET departure-board images, OCR output, leaflet PDFs, KML or copied thetram.net HTML
- Firestore dumps, captured NETGO service-status posts, API keys, passwords, or personal email addresses
- OpenStreetMap extracts, if the aim is to keep this snapshot free of ODbL share-alike
  obligations on the geometry

## Code of conduct

Be precise, be kind, and attribute sources. Changes to fares should be facts (product
name and price) with `source=community`, a `last_verified` date and a short note.
