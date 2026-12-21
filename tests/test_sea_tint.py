"""The main map without its sea tint, where the tint would be a background colour (`src/seatint.py`; ruled 2026-12-19
by Jens Nordmark (@nordmarj)): a card `sea_tint_cards.tsv` lists draws no tint on its main map, keeps its canvas, its
land and every maritime border, and alone carries the rule in its key.

Reads the committed table, as the build does. The measurement on real cards reads the prepared store and skips where
it, or the boundary data, is absent or stale.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from shapely.geometry import box

from src import datasets, engine, prepared, seatint
from src.codes import Level, RegionCode
from src.config import RunConfig

NOTES = datasets.resolve("assets/notes")
ROWS = seatint.load(NOTES / seatint.CARDS_FILE)
CARD = RegionCode(value="AA-1", level=Level.ADM1, country="AAA")


# --- the list ---------------------------------------------------------------------------------------------------

def test_every_listed_card_is_over_the_configured_share():
    limit = RunConfig.load(Path("config.toml")).eez_tint_max_frame_share
    assert limit == 0.70
    assert ROWS, "the table is measured: seatint --cards --apply"
    for code, row in ROWS.items():
        assert limit < float(row["frame_share"]) <= 1.0, code


def test_the_table_is_read_strictly(tmp_path):
    bad = tmp_path / seatint.CARDS_FILE
    bad.write_text("code\tshare\n", encoding="utf-8")
    with pytest.raises(ValueError):
        seatint.load(bad)
    bad.write_text("code\tframe_share\tmeasured\nMT-01\t1.000\td\nMT-01\t1.000\td\n", encoding="utf-8")
    with pytest.raises(ValueError):
        seatint.load(bad)
    assert seatint.load(tmp_path / "none.tsv") == {}


def test_only_a_share_over_the_line_is_listed():
    rows = seatint.rows_over({"A": 0.71, "B": 0.70, "C": None, "D": 0.0, "E": 1.0}, 0.70, "2026-12-19")
    assert set(rows) == {"A", "E"}
    assert rows["A"] == {"code": "A", "frame_share": "0.710", "measured": "2026-12-19"}


def test_the_share_must_be_a_share(tmp_path):
    text = Path("config.toml").read_text(encoding="utf-8")
    assert "tint_max_frame_share = 0.70" in text
    for name in ("subdivision_sources.toml", "level0_sources.toml"):
        (tmp_path / name).write_text(Path(name).read_text(encoding="utf-8"), encoding="utf-8")
    bad = tmp_path / "config.toml"
    bad.write_text(text.replace("tint_max_frame_share = 0.70", "tint_max_frame_share = 70"), encoding="utf-8")
    with pytest.raises(ValueError, match="tint_max_frame_share"):
        RunConfig.load(bad)


# --- the key ----------------------------------------------------------------------------------------------------

def _plan(parts: list) -> prepared.Plan:
    cp = prepared.CountryPlan("AAA", [CARD], {"digest": "c"}, {"digest": "u"}, None, [])
    return prepared.Plan(Path("."), {"digest": "w"}, {"digest": "s"}, False, False, {"AAA": cp}, {CARD.value: parts})


def test_the_rule_moves_a_listed_cards_map_and_its_frames_base_and_no_store_entry():
    plain = [("base", "b")]
    listed = [*plain, ("sea_tint", "t")]
    assert prepared.map_key(_plan(listed), CARD) != prepared.map_key(_plan(plain), CARD)
    # The tint is the base's, which every card of the frame stands on.
    assert prepared.map_key(_plan(listed), CARD, base=True) != prepared.map_key(_plan(plain), CARD, base=True)
    cfg = SimpleNamespace(fingerprint=lambda: "f")
    assert (prepared.supply_key(cfg, "c", "w", {CARD.value: listed})
            == prepared.supply_key(cfg, "c", "w", {CARD.value: plain}))


def test_only_a_listed_card_carries_the_rule(monkeypatch):
    from src import workers

    monkeypatch.setattr(workers, "sea_test_turns_off", lambda store, cfg, code: False)
    cfg = SimpleNamespace(notes_file=NOTES / "regions.tsv", eez_path=Path("x.zip"), eez_mode="always")
    listed = RegionCode(value=sorted(ROWS)[0], level=Level.ADM1, country="ZZZ")
    assert "sea_tint" in dict(prepared.own_card_parts(None, cfg, listed))
    assert "sea_tint" not in dict(prepared.own_card_parts(None, cfg, CARD))


def test_the_share_is_in_no_key():
    # The list decides, so the setting alone redraws nothing.
    cfg = RunConfig.load(Path("config.toml"))
    assert replace(cfg, eez_tint_max_frame_share=0.5).fingerprint() == cfg.fingerprint()


# --- the drawing ------------------------------------------------------------------------------------------------

def _card(listed: bool, region_question: bool = False):
    card = object.__new__(engine.Card)
    card.card = {"eez": True, "sea_untinted": listed}
    card.iso3 = "AAA"
    card.region_question = region_question
    card.eng = SimpleNamespace(entries=SimpleNamespace(sea=SimpleNamespace(zones="zones", zone_card=["BBB", "AAA"])))
    return card


def test_a_listed_card_draws_no_tint_and_an_unlisted_one_its_plan_unchanged(monkeypatch):
    drawn = []
    monkeypatch.setattr(engine._engine.Card, "draw", lambda self, plan, out, *args, **kw: drawn.append(plan))
    plan = {"eez": True, "tinted_zones": ["zone"], "main": "canvas"}
    _card(listed=False).draw(plan, Path("x.svg"))
    assert drawn[-1] is plan
    _card(listed=True).draw(plan, Path("x.svg"))
    assert drawn[-1] == {"eez": False, "tinted_zones": [], "main": "canvas"}
    assert plan == {"eez": True, "tinted_zones": ["zone"], "main": "canvas"}, "the decided plan is left as it was"


def test_a_listed_card_keeps_the_outline_of_its_countrys_waters_as_a_maritime_border(monkeypatch):
    # The country's zone (row 1) is left out of the border layer on both, as its waters' outline is the tint's: the
    # listed card draws that outline in the layer instead, the unlisted one in its tint.
    zones = {0: box(0, 0, 1, 1), 1: box(1, 0, 2, 1)}

    def layer(self, layer_, view, drop=None):
        rows = [r for r in zones if r not in (() if drop is None else drop)]
        return np.array([zones[r] for r in rows], dtype=object), np.array(rows, dtype=np.int64)

    waters = np.array([box(1, 0, 2, 1.5)], dtype=object)
    monkeypatch.setattr(engine._engine.Card, "_layer_polys", layer)
    monkeypatch.setattr(engine._engine.Card, "own_waters_polys", lambda self, view: waters)
    assert list(_card(listed=False).zone_polys("view")[0]) == [zones[0]]
    polys, rows = _card(listed=True).zone_polys("view")
    assert list(polys) == [zones[0], waters[0]] and len(rows) == 2


# --- the measurement --------------------------------------------------------------------------------------------

def test_the_share_is_the_edge_on_water_and_on_no_land():
    canvas = (0.0, 0.0, 100.0, 100.0)
    assert seatint.edge_share(canvas, 0.1, [box(-10, -10, 110, 110)], []) == pytest.approx(1.0)
    assert seatint.edge_share(canvas, 0.1, [box(-10, -10, 50, 110)], []) == pytest.approx(0.5, abs=0.01)
    # Land over the water's whole left side leaves a half of the top and of the bottom.
    assert seatint.edge_share(canvas, 0.1, [box(-10, -10, 50, 110)], [box(-5, -5, 5, 105)]) == pytest.approx(
        0.225, abs=0.01)
    # A zone whose outline is all inside the canvas takes none of its edge, and two over one another count once.
    assert seatint.edge_share(canvas, 0.1, [box(10, 10, 90, 90)], []) == 0.0
    assert seatint.edge_share(canvas, 0.1, [box(-10, -10, 50, 110)] * 2, []) == pytest.approx(0.5, abs=0.01)


@pytest.mark.parametrize("value, country", [("BB-01", "BRB"), ("CY-02", "CYP"), ("FJ-01", "FJI")])
def test_measuring_twice_gives_the_same_list(value, country):
    """A listed card is measured with its tint as it would be drawn: the same share with the list read and without it.
    Were the tint read as the list leaves it, the second measuring would drop every card."""
    cfg = RunConfig.load(Path("config.toml"))
    eez = datasets.path("boundaries/World_EEZ_v12_20231025_LR.zip")
    if not eez.exists() or not (prepared.store_dir(cfg) / "world.pkl").exists():
        pytest.skip("no boundary data or no prepared store (uv run python -m src.prepared --build)")
    cfg = replace(cfg, eez_path=eez, allow_download=False)
    rc = RegionCode(value=value, level=Level.ADM1, country=country)
    assert value in ROWS
    eng = engine.engine_for(cfg)
    shares = []
    for listed in (True, False):
        try:
            card = engine.Card(eng, rc)
        except (LookupError, FileNotFoundError):
            pytest.skip(f"the prepared store has no {country} entry")
        assert card.card["sea_untinted"]
        card.card["sea_untinted"] = listed
        shares.append(seatint.frame_share(card, card.decide()))
    assert shares[0] == shares[1]
    assert shares[0] == pytest.approx(float(ROWS[value]["frame_share"]), abs=0.002)
