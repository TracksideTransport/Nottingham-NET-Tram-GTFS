"""NCC shapes: both lines, Hucknall is reached, Line 2 length is in the expected band."""

from pathlib import Path

import pytest
from pyproj import Transformer
from shapely.geometry import LineString, Point

from net_gtfs.shapes import build_shapes

ROOT = Path(__file__).resolve().parent.parent
TO27700 = Transformer.from_crs(4326, 27700, always_xy=True)

# Typical published running lengths (km). Line 2 must stay within about 2% of 15.5–15.8 km.
LINE1_KM = (21.8, 23.0)
LINE2_KM = (15.20, 16.15)


@pytest.fixture(scope="module")
def built():
    return build_shapes(ROOT)


def test_four_directional_shapes_have_plausible_lengths(built):
    assert set(built) == {"1_0", "1_1", "2_0", "2_1"}
    for sid in ("1_0", "1_1"):
        km = LineString(built[sid]).length / 1000
        assert LINE1_KM[0] <= km <= LINE1_KM[1], sid
    for sid in ("2_0", "2_1"):
        km = LineString(built[sid]).length / 1000
        assert LINE2_KM[0] <= km <= LINE2_KM[1], f"{sid} is {km:.2f} km"


def test_hucknall_and_clifton_are_on_the_shapes(built):
    # The 4.8 m CAD gap north of Butler's Hill must be bridged so Hucknall is on Line 1.
    hucknall = TO27700.transform(-1.19580, 53.03828)
    clifton = TO27700.transform(-1.19270, 52.89665)
    assert LineString(built["1_1"]).distance(Point(hucknall)) < 30
    assert LineString(built["1_0"]).distance(Point(hucknall)) < 30
    assert LineString(built["2_0"]).distance(Point(clifton)) < 30
    assert LineString(built["2_1"]).distance(Point(clifton)) < 30
