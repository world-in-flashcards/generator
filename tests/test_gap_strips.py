"""The strips no second-level unit holds in the sibling fill (`src/gapstrips.py`): the ground of its own stays grey, and no
unlisted card or canvas changes."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from shapely.geometry import box
from wif_map import render

from src import datasets, engine, gapground, gapstrips, maplist, prepared, secondlevel
from src.codes import Level, RegionCode

NOTES = datasets.resolve("assets/notes")
CARD = RegionCode(value="AA-1", level=Level.ADM1, country="AAA")
HEAD = "\t".join(gapstrips.COLUMNS) + "\n"
# The gap: 0 a listed first-level card's part, 1 its island, 2 a strip, 3 ground named by `gap_ground_cards.tsv`, 4 a strip.
PARTS = [box(0, 0, 2, 2), box(5, 5, 6, 6), box(3, 0, 3.1, 4), box(7, 7, 8, 8), box(3, 30, 3.1, 34)]
KEYS = [("gap", i) for i in range(5)]


def _view(kind: str = "main"):
    return SimpleNamespace(kind=kind, crs="EPSG:4326", extent=(0.0, 0.0, 10.0, 10.0), mpp=0.1)


@pytest.fixture
def card(monkeypatch):
    gap = SimpleNamespace(is_card=True, key="AA-X")
    monkeypatch.setattr(secondlevel, "is_unit", lambda code: True)
    monkeypatch.setattr(secondlevel, "gaps_of", lambda iso3: [gap])
    monkeypatch.setattr(gapstrips, "named_points", lambda cfg, iso3: ((7.5, 7.5),))
    polys, rows = np.asarray(PARTS, dtype=object), np.arange(5)
    monkeypatch.setattr(engine._engine.Card, "land_layers", lambda self, view, detached=False: [
        (render.WORLD, polys[:1], rows[:1], KEYS[:1]), (render.PARENT, polys, rows, KEYS),
        (render.SIBLINGS, polys[:1], rows[:1], KEYS[:1])])
    c = object.__new__(engine.Card)
    c.code, c.iso3, c.is_country, c.entry, c.card = "AA-1", "AAA", False, "AAA-2", {}
    c.sc = SimpleNamespace(gap_full=PARTS, gap_parts=SimpleNamespace(area_m2=np.full(5, 1e6)))
    c.eng = SimpleNamespace(cfg=None, gap_units=lambda iso3: {"AA-X": box(0, 0, 2, 2) | box(5, 5, 6, 6)})
    c.listed_gap_rows = lambda: frozenset({0})
    c.gap_polys = lambda view: (polys, rows)
    c.gap_keep = lambda view, asked: {int(r) for r in asked}
    c.wrap_panel = False
    return c


def _gap(card, kind: str) -> dict:
    layers = card.land_layers(_view(kind))
    assert [layer[0] for layer in (layers[0], layers[-1])] == [render.WORLD, render.SIBLINGS]
    for _role, polys, rows, keys in layers[1:-1]:
        assert [PARTS[r] for r in rows] == list(polys) and [KEYS[r] for r in rows] == keys
    return {role: rows.tolist() for role, _polys, rows, _keys in layers[1:-1]}


def test_a_listed_canvas_fills_the_strips_and_keeps_the_ground_grey(card):
    card.card = {"gap_strips": frozenset({"main"})}
    assert _gap(card, "main") == {render.PARENT: [2, 4], render.ANON_PARENT: [0, 1, 3]}
    assert _gap(card, "detail") == _gap(card, "locator") == {render.ANON_PARENT: [0, 1, 2, 3, 4]}
    card.card = {"gap_strips": frozenset({"panel"})}
    assert _gap(card, "detail") == {render.PARENT: [2, 4], render.ANON_PARENT: [0, 1, 3]}
    assert _gap(card, "main") == {render.ANON_PARENT: [0, 1, 2, 3, 4]}


def test_any_other_card_keeps_its_gap_grey(card):
    assert _gap(card, "main") == {render.ANON_PARENT: [0, 1, 2, 3, 4]}


def test_the_measurement_counts_the_strips_on_the_canvas_and_never_asks_the_list(card, monkeypatch):
    from src import maprules

    monkeypatch.setattr(maprules, "_views", lambda card, plan: [("main", _view()), ("panel", _view("detail"))])
    assert gapstrips.strips_on(card, _view()) == {2: pytest.approx(40.0)}
    row = gapstrips.measure_card(card, {"eez": False}, "d", {})
    assert row == {"code": "AA-1", "main": "40.0", "panel": "40.0", "largest_km2": "1.00", "measured": "d"}
    card.card = {"gap_strips": frozenset({"main", "panel"})}
    assert gapstrips.measure_card(card, {"eez": False}, "d", {}) == row
    card.wrap_panel = True
    assert gapstrips.measure_card(card, {"eez": False}, "d", {})["panel"] == "", "drawn from its own entry"
    card.gap_keep = lambda view, asked: {0, 1, 3}
    assert gapstrips.measure_card(card, {"eez": False}, "d", {}) is None


def test_the_named_points_are_the_countrys_own(tmp_path, monkeypatch):
    monkeypatch.setattr(secondlevel, "units", lambda: {"AA-1": SimpleNamespace(country="AAA"),
                                                       "BB-1": SimpleNamespace(country="BBB")})
    (tmp_path / gapground.CARDS_FILE).write_text(
        "\t".join(gapground.COLUMNS) + "\nAA-1\t2.5 2.5\t3 3\t4 4\t9\td\nBB-1\t8 8\t\t\t9\td\nZZ-1\t9 9\t\t\t9\td\n", encoding="utf-8")
    assert gapstrips.named_points(SimpleNamespace(notes_file=tmp_path / "regions.tsv"), "AAA") == ((2.5, 2.5), (3.0, 3.0))


def test_the_committed_table_reads_and_names_a_canvas_for_every_card():
    rows = maplist.load(NOTES / gapstrips.CARDS_FILE, gapstrips.COLUMNS)
    for code, row in rows.items():
        assert (row["main"] or row["panel"]) and secondlevel.is_unit(code), code


def test_the_main_maps_strips_move_the_frames_base_and_the_panels_only_the_card(tmp_path, monkeypatch):
    from src import workers

    monkeypatch.setattr(workers, "sea_test_turns_off", lambda *a: False)
    monkeypatch.setattr(workers, "archipelago_tint", lambda *a: False)
    (tmp_path / gapstrips.CARDS_FILE).write_text(HEAD + "AA-1\t3.0\t\t1.00\td\nAA-2\t\t3.0\t1.00\td\n", encoding="utf-8")
    cfg = SimpleNamespace(notes_file=tmp_path / "regions.tsv", spec=None)
    parts = {code: prepared.own_card_parts(None, cfg, RegionCode(value=code, level=Level.ADM1, country="AAA"))
             for code in ("AA-1", "AA-2", "AA-3")}
    assert {code: [n for n, _ in own] for code, own in parts.items()} == {
        "AA-1": ["gap_strips"], "AA-2": ["gap_strips_panel"], "AA-3": []}

    def key(own, **how):
        cp = prepared.CountryPlan("AAA", [CARD], {"digest": "c"}, {"digest": "u"}, None, [])
        plan = prepared.Plan(Path("."), {"digest": "w"}, {"digest": "s"}, False, False, {"AAA": cp},
                             {CARD.value: [("base", "b"), *own]})
        return prepared.map_key(plan, CARD, **how)

    assert key(parts["AA-1"]) != key([]) != key(parts["AA-2"])
    assert key(parts["AA-1"], base=True) != key([], base=True) == key(parts["AA-2"], base=True)
