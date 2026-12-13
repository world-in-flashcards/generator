"""Ground nobody holds, cut out of the Overture region that draws it (`boundaries.OVERTURE_UNHELD_GROUND`; ruled
2026-11-12 by Jens Nordmark (@nordmarj): Isla de Perejil out of ES-CE)."""
import pytest
from shapely.geometry import MultiPolygon, box

from src import boundaries


def _square(lon: float, lat: float, side_deg: float):
    return box(lon - side_deg / 2, lat - side_deg / 2, lon + side_deg / 2, lat + side_deg / 2)


def test_the_small_parts_near_the_point_are_cut_and_the_rest_kept():
    point = (-5.41903, 35.91318)
    island = _square(*point, 0.003)                       # about 0.1 km2, covering the point
    rock = _square(point[0] - 0.0045, point[1], 0.0002)   # about 400 m west
    city = _square(-5.33, 35.89, 0.04)                    # Ceuta itself, kilometres away
    far_rock = _square(-5.288, 35.907, 0.0002)
    kept = boundaries.cut_unheld(MultiPolygon([city, island, rock, far_rock]), point, 1000.0, 1.0, "ES-CE")
    assert kept.covers(city) and kept.covers(far_rock)
    assert not kept.intersects(island) and not kept.intersects(rock)


def test_a_large_part_at_the_point_is_never_cut():
    point = (-5.41903, 35.91318)
    with pytest.raises(LookupError):
        boundaries.cut_unheld(_square(*point, 0.2), point, 1000.0, 1.0, "ES-CE")   # about 400 km2


def test_no_part_at_the_point_raises():
    with pytest.raises(LookupError):
        boundaries.cut_unheld(_square(-5.33, 35.89, 0.04), (-5.41903, 35.91318), 1000.0, 1.0, "ES-CE")


def test_perejil_is_the_one_entry():
    assert boundaries.OVERTURE_UNHELD_GROUND == {"ES-CE": ((-5.41903, 35.91318), 1000.0, 1.0)}
