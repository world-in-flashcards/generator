"""The map rules of the whole-deck inspection of 2026-11-29 (`src/maprules.py`): parts the main map's mark leaves out
ringed, growth counting the card's own region, dendritic added lakes drawn without their sub-pixel arms - each on the
cards its table lists, keyed on those cards alone."""

from __future__ import annotations

import pytest

from src import maprules, prepared
from wif_map import render


def test_the_map_rule_tables_round_trip(tmp_path):
    for name in maprules.TABLES:
        path = tmp_path / name
        row = {c: "x" for c in maprules.COLUMNS[name]}
        rows = {"AA-1": {**row, "code": "AA-1"}, "AA-2": {**row, "code": "AA-2"}}
        maprules.write(path, rows)
        assert sorted(maprules.load(path)) == ["AA-1", "AA-2"]


def test_a_table_with_the_wrong_columns_is_refused(tmp_path):
    path = tmp_path / maprules.PART_RINGS
    path.write_text("code\tcount\nAA-1\t1\n", encoding="utf-8")
    with pytest.raises(ValueError):
        maprules.load(path)
    assert maprules.load(tmp_path / maprules.LAKE_OPEN) == {}


def test_the_part_rings_reach_no_base_and_the_others_do():
    assert {"part_rings", "frame_growth", "lake_open"} <= prepared.MAP_PARTS
    assert "part_rings" in prepared.OVERLAY_ONLY_PARTS
    assert not {"frame_growth", "lake_open"} & prepared.OVERLAY_ONLY_PARTS


def test_the_rules_are_versioned():
    assert render.PART_RINGS_ALGORITHM_VERSION == 1
    assert render.FRAME_GROWTH_ALGORITHM_VERSION == 1
    assert render.LAKE_OPEN_ALGORITHM_VERSION == 1


def test_the_disagreeing_countries_are_those_with_two_canvases():
    from src.codes import Level, RegionCode

    codes = [RegionCode(value=v, level=Level.ADM1, country=c)
             for v, c in (("GD-01", "GRD"), ("GD-02", "GRD"), ("FR-A", "FRA"), ("FR-B", "FRA"))]
    canvases = {"GD-01": 445.0, "GD-02": 68.0, "FR-A": 1000.0, "FR-B": 1005.0}
    assert maprules.disagreeing(codes, canvases) == ["GRD"]
