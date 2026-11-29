"""Generator for an unofficial, community-maintained GTFS feed for Nottingham Express Transit.

The feed is built from openly licensed timetable and geometry sources (Traveline National
Dataset and a Nottingham City Council route layer, both OGL v3.0; NaPTAN stops, OGL v3.0)
plus a community-maintained fare catalogue. It is not endorsed by NET or Tramlink Nottingham.

Rebuild with ``python -m net_gtfs build --tnds path/to/notts_NEXT_TRAM_NETTRAM.xml``.
"""

__all__ = ["__version__"]

__version__ = "0.2.0"
