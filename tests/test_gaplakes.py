"""A parent-gap row the lakes cover whole is not drawn (ruled 2026-11-18 by Jens Nordmark (@nordmarj); src/gaplakes.py,
`engine.Card.gap_polys`): the table of the countries it applies to, and which rows it finds."""
from types import SimpleNamespace

import numpy as np
import pytest

from src import datastamp, engine, gaplakes


def test_a_row_the_lakes_cover_whole_is_found_and_a_row_with_land_is_not():
    layer = SimpleNamespace(area_m2=np.array([100.0, 100.0, 0.0, 100.0]),
                            lakes=[[(0, 500.0, 100.0)], [(0, 500.0, 60.0)], [], [(1, 5.0, 99.95)]])
    assert gaplakes.covered_rows(layer) == [0, 3]
    assert gaplakes.covered_rows(layer, floor=10.0) == [0]      # a lake under the floor is not drawn
    assert engine.GAP_LAKE_COVER == 0.999


def test_a_row_two_entries_share_is_counted_once():
    # ITA.pkl and ITA-l2.pkl hold the same Lake Maggiore row; PRK's level-2 entries share rows its own does not have
    shared = SimpleNamespace(area_m2=np.array([5.0e5, 3.0e5]),
                             lakes=[[(7, 9e7, 5.0e5)], [(7, 9e7, 3.0e5)]])
    other = SimpleNamespace(area_m2=np.array([2.0e5, 1.0e6]),
                            lakes=[[(7, 9e7, 2.0e5)], [(8, 4e8, 1.0e6)]])
    rows = gaplakes.tally([("ITA", shared), ("ITA", shared), ("PRK", other), ("PRK", shared), ("PRK", shared)],
                          "2026-12-24")
    assert rows["ITA"] == {"country": "ITA", "rows": "2", "max_km2": "0.500", "measured": "2026-12-24"}
    assert rows["PRK"]["rows"] == "4" and rows["PRK"]["max_km2"] == "1.000"
    assert gaplakes.tally([("MWI", SimpleNamespace(area_m2=np.array([1.0]), lakes=[[]]))], "x") == {}


def test_the_table_is_alpha3_once_each(tmp_path):
    path = tmp_path / gaplakes.FILE
    assert gaplakes.load(path) == {}
    path.write_text("\t".join(gaplakes.COLUMNS) + "\nMWI\t1\t3.2\t2026-11-18\n", encoding="utf-8")
    assert set(gaplakes.load(path)) == {"MWI"}
    path.write_text("\t".join(gaplakes.COLUMNS) + "\nMW-LK\t1\t3.2\t2026-11-18\n", encoding="utf-8")
    with pytest.raises(ValueError):
        gaplakes.load(path)


def test_the_component_moves_with_the_rule_and_only_with_it(monkeypatch):
    before = datastamp.gap_lakes_component()
    assert datastamp.gap_lakes_component() == before
    monkeypatch.setattr(engine, "GAP_LAKE_COVER", 0.99)
    cover_moved = datastamp.gap_lakes_component()
    assert cover_moved != before
    monkeypatch.setattr(engine, "GAP_LAKE_ALGORITHM_VERSION", engine.GAP_LAKE_ALGORITHM_VERSION + 1)
    assert datastamp.gap_lakes_component() not in (before, cover_moved)
