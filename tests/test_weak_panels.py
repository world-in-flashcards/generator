"""Two list-gated map rules of the map design sweep (ruled 2026-11-20 by Jens Nordmark (@nordmarj), carried out
2026-11-21):

- **weak detail panels** (`src/weakpanels.py`): a card `weak_panel_cards.tsv` lists draws no detail panel - its panel
  magnified its region under `render.PANEL_USEFUL_ZOOM` and ringed nothing;
- **the archipelagos' sea** (`src/archipelagosea.py`): a subdivision card of a country `archipelago_sea_countries.tsv`
  lists tints its country's waters, framed as before.

Both read the committed tables, as the build does, and key only the cards they name.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from src import archipelagosea, prepared, weakpanels, workers
from wif_map import render
from src.codes import Level, RegionCode
from src import datasets

NOTES = datasets.resolve("assets/notes")


# --- weak detail panels ----------------------------------------------------------------------------------------

def test_the_useful_zoom_is_the_ruled_one_and_a_half():
    assert render.PANEL_USEFUL_ZOOM == 1.5


def test_every_listed_weak_panel_magnifies_under_the_useful_zoom_and_rings_nothing():
    rows = weakpanels.load(NOTES / weakpanels.CARDS_FILE)
    assert rows, "the table is measured: weakpanels --cards --apply"
    for code, row in rows.items():
        assert float(row["zoom"]) < render.PANEL_USEFUL_ZOOM, code
        assert row["rings"] == "0", code


def test_the_weak_panel_table_is_read_strictly(tmp_path):
    bad = tmp_path / weakpanels.CARDS_FILE
    bad.write_text("code\tzoom\n", encoding="utf-8")
    with pytest.raises(ValueError):
        weakpanels.load(bad)
    twice = tmp_path / "x" / weakpanels.CARDS_FILE
    twice.parent.mkdir()
    twice.write_text("code\tzoom\trings\tmeasured\nFSM\t0.4\t0\td\nFSM\t0.4\t0\td\n", encoding="utf-8")
    with pytest.raises(ValueError):
        weakpanels.load(twice)


CARD = RegionCode(value="AA-1", level=Level.ADM1, country="AAA")


def _plan(parts: list, supply: str = "u") -> prepared.Plan:
    cp = prepared.CountryPlan("AAA", [CARD], {"digest": "c"}, {"digest": supply}, None, [])
    return prepared.Plan(Path("."), {"digest": "w"}, {"digest": "s"}, False, False, {"AAA": cp},
                         {CARD.value: parts})


def test_a_weak_panel_moves_its_cards_map_key_and_never_its_frames_base():
    # Declining a panel changes only the card's own drawing, so listing a frame's first card moves no shared base.
    plain = [("base", "b")]
    listed = [*plain, ("weak_panel", "w")]
    assert prepared.map_key(_plan(listed), CARD) != prepared.map_key(_plan(plain), CARD)
    assert prepared.map_key(_plan(listed), CARD, base=True) == prepared.map_key(_plan(plain), CARD, base=True)
    # a part the base draws too still moves the base's key
    zoomed = [*plain, ("panel_zoom", "z")]
    assert prepared.map_key(_plan(zoomed), CARD, base=True) != prepared.map_key(_plan(plain), CARD, base=True)


# --- the archipelagos' sea -------------------------------------------------------------------------------------

def test_the_listed_archipelagos_are_the_ruled_five_and_the_rules_other_two():
    rows = archipelagosea.load(NOTES / archipelagosea.FILE)
    assert {"BHS", "JAM", "SLB", "VUT", "FJI"} <= set(rows)
    assert set(rows) <= {"BHS", "JAM", "SLB", "VUT", "FJI", "NCL", "FLK"}
    for iso3, row in rows.items():
        assert float(row["ratio"]) >= archipelagosea.MIN_RATIO, iso3


class _Cfg:
    notes_file = NOTES / "regions.tsv"
    eez_path = Path("x.zip")
    eez_mode = "always"
    eez_max_land_km2 = 10_000.0


def test_an_archipelagos_subdivision_tints_its_sea_and_a_country_card_takes_no_second_rule():
    sub = RegionCode(value="FJ-C", level=Level.ADM1, country="FJI")
    assert workers.archipelago_tint(_Cfg(), sub)
    assert not workers.archipelago_tint(_Cfg(), RegionCode(value="FJI", level=Level.COUNTRY, country="FJI"))
    assert not workers.archipelago_tint(_Cfg(), RegionCode(value="JP-01", level=Level.ADM1, country="JPN"))


def test_an_archipelago_tint_keys_the_supply_entry_and_reaches_the_map_only_through_it():
    # The tint is a stored card's flag (the engine draws from the supply entry), so it moves that entry's key and
    # the map's only by the entry's digest.
    cfg = SimpleNamespace(fingerprint=lambda: "f")
    plain = [("base", "b")]
    tinted = [*plain, ("archipelago_sea", "a")]
    key = prepared.supply_key(cfg, "c", "w", {CARD.value: tinted})
    assert key != prepared.supply_key(cfg, "c", "w", {CARD.value: plain})
    assert key != prepared.supply_key(cfg, "c", "w", {CARD.value: [*plain, ("archipelago_sea", "A")]})
    assert key == prepared.supply_key(cfg, "c", "w", {CARD.value: tinted})
    assert prepared.map_key(_plan(tinted), CARD) == prepared.map_key(_plan(plain), CARD)
    assert prepared.map_key(_plan(tinted, supply="moved"), CARD) != prepared.map_key(_plan(tinted), CARD)


def test_the_ring_count_hooks_the_renderers_own_engine_module(monkeypatch):
    """The panel's rings are drawn by `wif_map.engine`, which calls `contour_shapes` by its own module's name: the
    count must wrap that name, not the generator's re-export of it, or every panel counts no ring."""
    from types import SimpleNamespace

    from wif_map import render

    from src import engine, weakpanels

    monkeypatch.setattr(engine._engine, "contour_shapes", lambda *a, **k: ["ring", "ring"])
    monkeypatch.setattr(render, "contour_shapes", lambda *a, **k: ["ring"])
    stub_engine, stub_render = engine._engine.contour_shapes, render.contour_shapes

    class Card:
        spec = SimpleNamespace(dpi=100)

        def draw_detail(self, fig, plan, slot):
            engine._engine.contour_shapes("parts", 1.0, self.spec)      # as the engine's panel calls it
            render.contour_shapes("parts", 1.0, self.spec)              # as the renderer's own panel does

    plan = {"layout": {"width": 400, "detail": (0, 0, 100, 100)}, "height_px": 300}
    assert weakpanels.panel_rings(Card(), plan) == 3
    # Both names are put back as they were.
    assert engine._engine.contour_shapes is stub_engine and render.contour_shapes is stub_render
