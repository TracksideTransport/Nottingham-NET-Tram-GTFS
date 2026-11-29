"""Module entrypoint so the feed builds with ``python -m net_gtfs``."""

from net_gtfs.cli import main

if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
