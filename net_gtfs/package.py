"""Write agency, routes, feed_info and attributions, and zip the feed."""

from __future__ import annotations

import zipfile
from pathlib import Path

from net_gtfs.gtfs_io import BUILD, read_config, write_gtfs


def write_metadata(root: Path) -> None:
    agency = read_config(root, "agency")
    write_gtfs(root, "agency.txt",
               ["agency_id", "agency_name", "agency_url", "agency_timezone", "agency_lang",
                "agency_phone", "agency_email", "agency_fare_url"],
               agency)
    routes = read_config(root, "routes")
    write_gtfs(root, "routes.txt",
               ["route_id", "agency_id", "route_short_name", "route_long_name", "route_type",
                "route_color", "route_text_color", "route_url"],
               routes)
    feed = read_config(root, "feed")
    write_gtfs(root, "feed_info.txt",
               ["feed_publisher_name", "feed_publisher_url", "feed_lang", "feed_start_date",
                "feed_end_date", "feed_version", "feed_contact_url"],
               feed)
    rows = [
        {"attribution_id": "producer", "organization_name":
            "Soham Patwardhan and community contributors (unofficial feed). "
            "Not endorsed by NET or Tramlink Nottingham.",
         "is_producer": 1, "is_operator": 0, "is_authority": 0,
         "attribution_url": "https://github.com/TracksideTransport/Nottingham-NET-Tram-GTFS"},
        {"attribution_id": "operator", "organization_name": "Nottingham Express Transit (NET) / Tramlink Nottingham",
         "is_producer": 0, "is_operator": 1, "is_authority": 1,
         "attribution_url": "https://www.thetram.net"},
        {"attribution_id": "tnds", "organization_name":
            "Contains public sector information licensed under the Open Government Licence v3.0. "
            "Timetable: Traveline National Dataset (TNDS).",
         "is_producer": 1, "is_operator": 0, "is_authority": 0,
         "attribution_url": "https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/"},
        {"attribution_id": "ncc-shapes", "organization_name":
            "Route geometry: Nottingham City Council. Contains OS data © Crown copyright and database right 2026. "
            "Open Government Licence v3.0.",
         "is_producer": 1, "is_operator": 0, "is_authority": 0,
         "attribution_url": "https://geoportal-nottmcitycouncil.opendata.arcgis.com/datasets/4703bd617fc8497eb03e22067bd63aec_61"},
        {"attribution_id": "naptan", "organization_name":
            "NaPTAN / Department for Transport (stop identifiers and coordinates, including "
            "selected entrance and access-area points, OGL v3.0)",
         "is_producer": 1, "is_operator": 0, "is_authority": 0,
         "attribution_url": "https://www.gov.uk/government/publications/national-public-transport-access-node-schema"},
        {"attribution_id": "ncc-prow", "organization_name":
            "Some Nottingham Station entrance coordinates: Nottingham City Council Public Rights of Way "
            "(definitive footpath 28). Contains OS data © Crown copyright and database right 2026. "
            "Open Government Licence v3.0.",
         "is_producer": 1, "is_operator": 0, "is_authority": 0,
         "attribution_url": "https://www.data.gov.uk/dataset/b89a35e0-9c72-4db4-b9dc-2df12fed6687/public-rights-of-way"},
        {"attribution_id": "station-access", "organization_name":
            "Station entrances, lifts, stairs and pathway connections at Queen's Medical Centre and "
            "Nottingham Station are community-maintained facts (see data/config/entrances.csv). "
            "Not an official NET product.",
         "is_producer": 1, "is_operator": 0, "is_authority": 0,
         "attribution_url": ""},
        {"attribution_id": "fares", "organization_name":
            "Fares are community-maintained local knowledge (see data/community/fares.csv). Not an official NET product.",
         "is_producer": 1, "is_operator": 0, "is_authority": 0,
         "attribution_url": ""},
    ]
    write_gtfs(root, "attributions.txt",
               ["attribution_id", "organization_name", "is_producer", "is_operator",
                "is_authority", "attribution_url"], rows)


def package_zip(root: Path) -> Path:
    """Zip every ``build/gtfs/*.txt`` into ``build/net-gtfs.zip`` with a fixed timestamp."""
    gtfs_dir = root / BUILD
    out = root / "build" / "net-gtfs.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for txt in sorted(gtfs_dir.glob("*.txt")):
            info = zipfile.ZipInfo(txt.name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, txt.read_bytes())
    return out
