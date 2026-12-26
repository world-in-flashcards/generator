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


class _Inline:
    """A process pool that runs its work here, so the fakes below reach it."""

    def __init__(self, max_workers=None):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def submit(self, fn, work):
        from concurrent.futures import Future

        future = Future()
        future.set_result(fn(work))
        return future


@pytest.fixture
def grenada(tmp_path, monkeypatch):
    """Three cards on Grenada's frame and an engine that decides them as the real one does: a card the growth table
    beside the notes file lists has its grown canvas from the start. GD-01's canvas is the only one the rule moves."""
    from types import SimpleNamespace as NS

    from src import engine
    from src.codes import Level, RegionCode

    cfg = NS(notes_file=tmp_path / "regions.tsv")
    widths = {"GD-01": (445_000.0, 68_000.0), "GD-02": (68_000.0, 68_000.0), "GD-03": (68_000.0, 68_000.0)}

    class Card:
        is_country = False

        def __init__(self, eng, rc):
            self.code = rc.value
            self.card = {"frame_growth": self.code in maprules.load(maprules.table_path(cfg, maprules.FRAME_GROWTH))}

        def decide(self):
            return {"on_frame": True, "main": NS(mpp=1.0, extent=(0.0, 0.0,
                                                                  widths[self.code][self.card["frame_growth"]], 1.0))}

    def measured(card, plan, day):
        # GD-02 has a ring to draw and GD-03 a lake the lake rule would open.
        rows = {"_canvas": plan["main"].extent[2] / 1000.0}
        if card.code == "GD-02":
            rows[maprules.PART_RINGS] = {"code": card.code, "rings": "1", "measured": day}
        if card.code == "GD-03":
            rows[maprules.LAKE_OPEN] = {"code": card.code, "lakes": "x", "removed_px2": "20.0", "measured": day}
        return rows

    monkeypatch.setattr(maprules, "ProcessPoolExecutor", _Inline)
    monkeypatch.setattr(engine, "engine_for", lambda cfg: None)
    monkeypatch.setattr(engine, "Card", Card)
    monkeypatch.setattr(maprules, "measure_card", measured)
    codes = [RegionCode(value=v, level=Level.ADM1, country="GRD") for v in sorted(widths)]
    return NS(cfg=cfg, codes=codes, dir=tmp_path)


def test_a_rerun_of_the_growth_measurement_finds_the_cards_its_own_table_lists(grenada):
    found, errors = maprules.measure(grenada.cfg, grenada.codes, 1)
    assert not errors and sorted(found[maprules.FRAME_GROWTH]) == ["GD-01"]
    maprules.write(grenada.dir / maprules.FRAME_GROWTH, found[maprules.FRAME_GROWTH])
    again, errors = maprules.measure(grenada.cfg, grenada.codes, 1)
    assert not errors and again == found
    assert (again[maprules.FRAME_GROWTH]["GD-01"]["canvas_km"], again[maprules.FRAME_GROWTH]["GD-01"]["grown_km"]) == (
        "445", "68")


def _run_main(grenada, monkeypatch, *argv):
    from src import overlaycards
    from src.config import RunConfig

    monkeypatch.setattr(RunConfig, "load", classmethod(lambda cls, path: grenada.cfg))
    monkeypatch.setattr("dataclasses.replace", lambda cfg, **changes: cfg)
    monkeypatch.setattr(overlaycards, "world_codes", lambda cfg: grenada.codes)
    code = maprules.main(["--cards", *argv])
    return code, sorted(p.name for p in grenada.dir.glob("*_cards.tsv"))


def test_an_apply_never_makes_a_table_that_is_not_there(grenada, monkeypatch, capsys):
    """A table's existence is what switches its rule on, so a routine re-measurement writes only the tables there."""
    for name in (maprules.PART_RINGS, maprules.FRAME_GROWTH):
        maprules.write(grenada.dir / name, {})
    there = sorted([maprules.PART_RINGS, maprules.FRAME_GROWTH])
    assert _run_main(grenada, monkeypatch, "--apply") == (0, there)
    assert sorted(maprules.load(grenada.dir / maprules.PART_RINGS)) == ["GD-02"]
    assert sorted(maprules.load(grenada.dir / maprules.FRAME_GROWTH)) == ["GD-01"]
    out = capsys.readouterr().out
    assert "lake_open_cards.tsv: 1 cards" in out and "not written: no such table" in out
    # A dry run writes nothing.
    maprules.write(grenada.dir / maprules.PART_RINGS, {})
    assert _run_main(grenada, monkeypatch) == (0, there)
    assert maprules.load(grenada.dir / maprules.PART_RINGS) == {}


def test_a_table_named_to_apply_is_written_alone(grenada, monkeypatch):
    maprules.write(grenada.dir / maprules.PART_RINGS, {})
    assert _run_main(grenada, monkeypatch, "--apply", maprules.LAKE_OPEN) == (
        0, sorted([maprules.LAKE_OPEN, maprules.PART_RINGS]))
    assert sorted(maprules.load(grenada.dir / maprules.LAKE_OPEN)) == ["GD-03"]
    assert maprules.load(grenada.dir / maprules.PART_RINGS) == {}
    # Once it is there its rule is on, and a routine run keeps it measured.
    maprules.write(grenada.dir / maprules.LAKE_OPEN, {})
    _run_main(grenada, monkeypatch, "--apply")
    assert sorted(maprules.load(grenada.dir / maprules.LAKE_OPEN)) == ["GD-03"]
    with pytest.raises(SystemExit):
        maprules.main(["--cards", "--apply", "another_cards.tsv"])
