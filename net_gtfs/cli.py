"""Command-line entrypoint: build the unofficial NET GTFS feed from TNDS, NCC shapes and NaPTAN."""

from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path

from net_gtfs import __version__

REPO_ROOT = Path(__file__).resolve().parent.parent


def build(args: argparse.Namespace) -> int:
    """Run the pipeline: stops → shapes → fares → metadata → TNDS timetable → zip → validate."""
    root = Path(args.repo) if args.repo else REPO_ROOT
    print(f"NET GTFS build {__version__} — repo root {root}")

    import shutil
    gtfs_dir = root / "build" / "gtfs"
    if gtfs_dir.exists():
        shutil.rmtree(gtfs_dir)
    gtfs_dir.mkdir(parents=True, exist_ok=True)

    from net_gtfs.stops import build_stops
    from net_gtfs.shapes import build_shapes
    from net_gtfs.fares import build_fares, ensure_fare_calendar
    from net_gtfs.package import write_metadata, package_zip
    from net_gtfs.validate import validate_feed

    print("  [run ] stops")
    build_stops(root)
    print("  [run ] shapes")
    build_shapes(root)
    print("  [run ] fares")
    build_fares(root)
    print("  [run ] metadata")
    write_metadata(root)

    if args.tnds:
        from net_gtfs.tnds_import import parse_txc, expand, build as build_tnds, summary
        import json
        print("  [run ] tnds_import")
        txc = parse_txc(args.tnds)
        trips = expand(txc)
        print(json.dumps(summary(txc, trips), indent=2))
        out = root / "build" / "gtfs"
        stats = build_tnds(txc, trips, args.start, args.end, out, None, root)
        print(json.dumps(stats, indent=2))
    elif not args.allow_partial:
        print("error: pass --tnds path/to/notts_NEXT_TRAM_NETTRAM.xml (see README), or --allow-partial")
        return 2

    # Written after any TNDS calendar so community fare service_ids are not overwritten.
    print("  [run ] fare calendar")
    ensure_fare_calendar(root)

    print("  [run ] package")
    package_zip(root)
    print("  [run ] validate")
    errors = validate_feed(root, partial=bool(args.allow_partial) and not args.tnds)
    return 1 if errors else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="net_gtfs", description="Build the unofficial NET tram GTFS feed.")
    sub = parser.add_subparsers(dest="command", required=True)
    build_parser = sub.add_parser("build", help="Generate the GTFS Schedule + Fares v2 feed.")
    build_parser.add_argument("--tnds", type=Path, help="Path to notts_NEXT_TRAM_NETTRAM.xml from TNDS EM.zip")
    build_parser.add_argument("--repo", type=Path, default=REPO_ROOT)
    build_parser.add_argument("--start", type=dt.date.fromisoformat, default=dt.date(2026, 8, 18))
    build_parser.add_argument("--end", type=dt.date.fromisoformat, default=dt.date(2027, 8, 18))
    build_parser.add_argument("--allow-partial", action="store_true",
                              help="Build stops, shapes and fares without a TNDS timetable.")
    build_parser.set_defaults(func=build)
    args = parser.parse_args(argv)
    return args.func(args)
