"""A detached card's own country in the sibling fill (`src/ownregions.py`): on the listed cards' main map and panel, never on
the locator, and in no other card's key."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from shapely.geometry import box
from wif_map import render

from src import datasets, engine, maplist, ownregions, prepared, secondlevel
from src.codes import Level, RegionCode

NOTES = datasets.resolve("assets/notes")
CARD = RegionCode(value="AA-1", level=Level.ADM1, country="AAA")
HEAD = "\t".join(ownregions.COLUMNS) + "\n"


def _view(kind: str):
    return SimpleNamespace(kind=kind, crs="EPSG:4326", extent=(0.0, 0.0, 10.0, 10.0), mpp=0.1)


def _card(listed: bool):
    card = object.__new__(engine.Card)
    card.code, card.iso3, card.is_country = "AA-1", "AAA", False
    card.card = {"own_regions": listed}
    return card


def _roles(monkeypatch, card, kind: str, detached: bool = True) -> list:
    """The roles of the layers, over a renderer that dissolves a detached card's siblings as the real one does."""
    def layers(self, view, detached=False):
        some = np.array([box(0, 0, 1, 1)], dtype=object), np.array([0])
        return [(render.WORLD, *some, [("world", 0)]),
                (render.ANON_PARENT if detached else render.PARENT, *some, [("gap", 0)]),
                (render.WORLD if detached else render.SIBLINGS, *some, [("siblings", 0)])]

    monkeypatch.setattr(engine._engine.Card, "land_layers", layers)
    monkeypatch.setattr(secondlevel, "is_unit", lambda code: False)
    return [layer[0] for layer in card.land_layers(_view(kind), detached)]


@pytest.mark.parametrize("kind", ["main", "detail"])
def test_a_listed_card_draws_its_countrys_regions_as_any_other_card(monkeypatch, kind):
    assert _roles(monkeypatch, _card(True), kind) == [render.WORLD, render.PARENT, render.SIBLINGS]
    assert _roles(monkeypatch, _card(False), kind) == [render.WORLD, render.ANON_PARENT, render.WORLD]


def test_the_locator_stays_as_it_was(monkeypatch):
    assert _roles(monkeypatch, _card(True), "locator") == [render.WORLD, render.ANON_PARENT, render.WORLD]


def test_a_panel_drawn_from_its_own_entry_follows_the_list(monkeypatch):
    monkeypatch.setattr(engine._engine.Card, "panel_inputs", lambda self, detached: {"detached": detached})
    assert _card(True).panel_inputs(True) == {"detached": False} and _card(False).panel_inputs(True) == {"detached": True}


def test_the_measurement_counts_the_other_regions_of_a_detached_card_alone(monkeypatch):
    from src import maprules

    monkeypatch.setattr(maprules, "_views", lambda card, plan: [("main", _view("main"))])
    card = _card(True)
    card.sibling_polys = lambda view: (np.array([box(0, 0, 1, 1), box(9, 9, 12, 12), box(20, 20, 21, 21)], dtype=object),
                                       np.array([3, 5, 7]))
    assert ownregions.shown(card, {"detached": True}) == (2, pytest.approx(200.0))
    assert ownregions.shown(card, {"detached": False}) == (0, 0.0)
    card.sibling_polys = lambda view: (np.array([box(0, 0, 0.1, 0.3)], dtype=object), np.array([3]))
    assert ownregions.shown(card, {"detached": True}) == (0, 0.0), "three square pixels are not a region shown"


def test_the_table_is_read_strictly(tmp_path):
    path = tmp_path / ownregions.CARDS_FILE
    path.write_text(HEAD + "AA-1\t2\t200\t2026-12-28\n", encoding="utf-8")
    assert ownregions.cards(SimpleNamespace(notes_file=tmp_path / "regions.tsv")) == {"AA-1"}
    for bad in ("code\n", HEAD + "AA-1\t2\t200\td\n" * 2, HEAD + "\t2\t200\td\n"):
        path.write_text(bad, encoding="utf-8")
        with pytest.raises(ValueError):
            maplist.load(path, ownregions.COLUMNS)
    assert maplist.load(tmp_path / "none.tsv", ownregions.COLUMNS) == {}


def test_the_committed_table_reads():
    for code, row in maplist.load(NOTES / ownregions.CARDS_FILE, ownregions.COLUMNS).items():
        assert int(row["regions"]) >= 1 and float(row["px2"]) >= ownregions.MIN_PX2, code


def test_only_a_listed_card_carries_the_part_and_its_base_does_not_move(tmp_path, monkeypatch):
    from src import workers

    monkeypatch.setattr(workers, "sea_test_turns_off", lambda *a: False)
    monkeypatch.setattr(workers, "archipelago_tint", lambda *a: False)
    (tmp_path / ownregions.CARDS_FILE).write_text(HEAD + "AA-1\t2\t200\t2026-12-28\n", encoding="utf-8")
    cfg = SimpleNamespace(notes_file=tmp_path / "regions.tsv", spec=None)
    parts = {code: prepared.own_card_parts(None, cfg, RegionCode(value=code, level=Level.ADM1, country="AAA"))
             for code in ("AA-1", "AA-2")}
    assert parts == {"AA-1": [("own_regions", ownregions.component())], "AA-2": []}

    def key(own, **how):
        cp = prepared.CountryPlan("AAA", [CARD], {"digest": "c"}, {"digest": "u"}, None, [])
        plan = prepared.Plan(Path("."), {"digest": "w"}, {"digest": "s"}, False, False, {"AAA": cp},
                             {CARD.value: [("base", "b"), *own]})
        return prepared.map_key(plan, CARD, **how)

    assert key(parts["AA-1"]) != key([]) and key(parts["AA-1"], base=True) == key([], base=True)
