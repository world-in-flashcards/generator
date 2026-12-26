"""Claimed-but-not-held ground grey on a country's own subdivision maps, and a claiming unit acting for another
claimant (both ruled 2026-11-20 by Jens Nordmark (@nordmarj)): `src/claimedground.py`, `disputed_units.tsv`'s
`acts_for`, `datastamp.claimed_ground_component`, `engine.Card.paint_claimed_ground`.

- **Western Sahara's provinces act for Morocco**: ESH.2_1 and ESH.4_1 hatch the ground east of the Berm (B28) as
  claimed, which no unit of Western Sahara's own could reach (the card's country neither holds nor claims B28 under
  its own code); every other claiming unit draws as before.
- **the table** lists alpha-3s once each, each with a claiming unit, never a claimant card's country by that alone.
- **the component** holds what the ground is made of and never the hatch's style.
- **the paint** is drawn on the sibling layer's own rows, in `context_fill`, with no edge.
"""

from __future__ import annotations

import pickle
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from shapely.geometry import box

from src import claimedground, datastamp, disputed, engine
from wif_map import render
from src.boundaries import CLAIMANT_UNITS
from src import datasets

NOTES = datasets.resolve("assets/notes")
AREAS = NOTES / disputed.AREAS_FILE
UNITS = NOTES / disputed.UNITS_FILE
TABLE = NOTES / claimedground.FILE
DATA = datasets.path("boundaries")
needs_data = pytest.mark.skipif(not (DATA / "ne_10m_admin_0_countries").exists()
                                or not (DATA / "ne_10m_admin_0_disputed_areas").exists(),
                                reason="Natural Earth's countries or disputed-areas layer not downloaded")


# --- acts_for -----------------------------------------------------------------------------------------------------

def test_western_saharas_provinces_act_for_morocco_east_of_the_berm():
    rows = disputed.load_areas(AREAS)
    units = disputed.load_units(UNITS, rows)
    # ESH.1_1's 6% of B28 is under the claiming-unit thresholds, added by hand (ruled 2026-11-20 by Jens Nordmark
    # (@nordmarj)) so that every province holding the ground east of the Berm acts for Morocco.
    assert units.acting == {("ESH.1_1", "B28"): "MAR", ("ESH.2_1", "B28"): "MAR", ("ESH.4_1", "B28"): "MAR"}
    assert rows["B28"]["held_by"] == "XSH" and "MAR" in disputed.codes(rows["B28"]["claimed_by"])
    for card in ("ESH.1_1", "ESH.2_1", "ESH.4_1"):
        assert disputed.card_rows(rows, units, card, "ESH", False) == [("B28", "claimed")], card
    assert disputed.card_rows(rows, units, "ESH.3_1", "ESH", False) == []
    # Every other claiming unit acts in its own country's role, as before.
    assert ("B28", "claimed") in disputed.card_rows(rows, units, "MA-11", "MAR", False)
    assert disputed.card_rows(rows, units, "SY-QU", "SYR", False) == [("B16", "claimed"), ("B49", "claimed")]
    assert disputed.acting_for(units, "MA-11", "B28", "MAR") == "MAR"
    assert disputed.acting_for({}, "ESH.2_1", "B28", "ESH") == "ESH"      # a plain dict acts for its country


def test_acts_for_must_be_a_country_that_holds_or_claims_the_area(tmp_path):
    rows = disputed.load_areas(AREAS)
    head = "\t".join(("key", "card", disputed.UNITS_ACTS_FOR, "#note")) + "\n"
    path = tmp_path / disputed.UNITS_FILE
    path.write_text(head + "B28\tESH.2_1\tMA\ta note\n", encoding="utf-8")
    with pytest.raises(disputed.DisputedTableError, match="not a country card code"):
        disputed.load_units(path, rows)
    path.write_text(head + "B28\tESH.2_1\tDZA\ta note\n", encoding="utf-8")
    with pytest.raises(disputed.DisputedTableError, match="neither holds nor claims"):
        disputed.load_units(path, rows)
    path.write_text(head + "B28\tESH.2_1\tMAR\ta note\nB16\tSY-QU\t\ta note\n", encoding="utf-8")
    units = disputed.load_units(path, rows)
    assert units.acting == {("ESH.2_1", "B28"): "MAR"} and units["SY-QU"] == ("B16",)
    # The old three-column table still reads, every unit acting for its own country.
    path.write_text("key\tcard\t#note\nB16\tSY-QU\ta note\n", encoding="utf-8")
    assert disputed.load_units(path, rows).acting == {}


def test_the_unit_table_keeps_who_it_acts_for_through_a_pickle():
    units = disputed.UnitTable({"ESH.2_1": ("B28",)}, acting={("ESH.2_1", "B28"): "MAR"})
    back = pickle.loads(pickle.dumps(units))
    assert dict(back) == {"ESH.2_1": ("B28",)} and back.acting == {("ESH.2_1", "B28"): "MAR"}


# --- the table ----------------------------------------------------------------------------------------------------

def test_the_table_is_alpha3_once_each(tmp_path):
    path = tmp_path / claimedground.FILE
    assert claimedground.load(path) == {}
    head = "\t".join(claimedground.COLUMNS) + "\n"
    path.write_text(head + "IND\tIN-JK IN-LA\t1.0\t2.0\t3\t2026-11-20\n", encoding="utf-8")
    assert set(claimedground.load(path)) == {"IND"}
    path.write_text(head + "IN-JK\tIN-JK\t1.0\t2.0\t3\t2026-11-20\n", encoding="utf-8")
    with pytest.raises(ValueError, match="alpha-3"):
        claimedground.load(path)
    path.write_text(head + "IND\ta\t1\t2\t3\tx\nIND\ta\t1\t2\t3\tx\n", encoding="utf-8")
    with pytest.raises(ValueError, match="twice"):
        claimedground.load(path)
    path.write_text("country\tunits\n", encoding="utf-8")
    with pytest.raises(ValueError, match="columns"):
        claimedground.load(path)


def test_every_listed_country_has_a_claiming_unit_and_no_claimant_card_lists_one():
    listed = claimedground.load(TABLE)
    assert len(listed) == 20
    units = disputed.load_units(UNITS, disputed.load_areas(AREAS))
    for iso3, row in listed.items():
        cards = row["units"].split()
        assert cards and all(c in units and c not in CLAIMANT_UNITS for c in cards), iso3
        assert float(row["max_px2"]) >= claimedground.MIN_PX2, iso3
    # Taiwan Province is a claimant card, drawn in no sibling layer: China is listed for Tibet and three of its
    # prefecture-level units, never for it. Argentina is not listed: its claim lies outside the unit (AR-V).
    assert listed["CHN"]["units"].split() == ["CN-5402", "CN-5405", "CN-5425", "CN-XZ"]
    assert "ARG" not in listed
    assert {"IND", "MDA", "GEO", "SOM", "UKR", "ESH", "MAR", "PAK", "CYP"} <= set(listed)


def test_claiming_units_by_country_leave_out_the_claimant_cards():
    units = {"IN-LA": ("B1",), "CN-TW": ("B2",), "ESH.2_1": ("B28",)}
    got = claimedground.claiming_units(units, lambda c: c.split("-")[0].split(".")[0].replace("IN", "IND"))
    assert got == {"IND": ["IN-LA"], "ESH": ["ESH.2_1"]}


def test_only_claimed_and_neutral_overlays_are_painted():
    g = box(0, 0, 1, 1)
    overlays = [("B1", disputed.STYLE_CLAIMED, g), ("B2", disputed.STYLE_NEUTRAL, g), ("B3", disputed.STYLE_HELD, g),
                ("B4", disputed.STYLE_CLAIMED, None)]
    assert len(claimedground.painted(overlays)) == 2


# --- the component -------------------------------------------------------------------------------------------------

@needs_data
def test_the_component_holds_the_ground_and_not_the_hatch(monkeypatch):
    from src import workers
    from src.config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    store = workers.store_for(cfg)
    before = datastamp.claimed_ground_component(store, "IND")
    monkeypatch.setattr(render, "CLAIMED_HATCH", ("x", 1.0, "#000000"))
    monkeypatch.setattr(render, "CLAIMED_OUTLINE", ("#000000", 1.0, 1.0))
    assert datastamp.claimed_ground_component(store, "IND") == before
    monkeypatch.setattr(claimedground, "CLAIMED_GROUND_VERSION", claimedground.CLAIMED_GROUND_VERSION + 1)
    assert datastamp.claimed_ground_component(store, "IND") != before
    assert datastamp.claimed_ground_component(store, "ESH") != datastamp.claimed_ground_component(store, "MAR")


@needs_data
def test_only_a_listed_countrys_subdivision_cards_carry_it():
    from src import workers
    from src.codes import Level, RegionCode
    from src.config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    store = workers.store_for(cfg)
    stamp = datastamp.DatasetStamp(world="w", _store=store, _cfg=cfg)
    names = lambda rc: {n for n, _ in stamp.parts(rc)}      # noqa: E731
    assert "claimed_ground" in names(RegionCode(value="IN-HP", level=Level.ADM1, country="IND"))
    assert "claimed_ground" in names(RegionCode(value="ESH.1_1", level=Level.ADM1, country="ESH"))
    assert "claimed_ground" not in names(RegionCode(value="IND", level=Level.COUNTRY, country="IND"))
    assert "claimed_ground" in names(RegionCode(value="CN-BJ", level=Level.ADM1, country="CHN"))
    assert "claimed_ground" not in names(RegionCode(value="FR-BRE", level=Level.ADM1, country="FRA"))


# --- the paint -----------------------------------------------------------------------------------------------------

def test_the_paint_lies_on_the_rows_own_drawn_land_in_the_foreign_fill(monkeypatch):
    drawn = []
    from wif_map import engine as wif_engine

    monkeypatch.setattr(wif_engine, "draw_polygons", lambda ax, polys, fill, edge, lw, alpha, z: drawn.append(
        (list(polys), fill, edge, lw, alpha, z)))
    spec = render.DEFAULT_SPEC
    card = SimpleNamespace(spec=spec, claimed_ground=lambda: {3: [box(0, 0, 10, 10)]},
                           _region_land_polys=lambda view, g: (np.asarray([g], dtype=object), None))
    punched = np.asarray([box(5, 5, 20, 20), box(0, 0, 4, 4)], dtype=object)
    rows = np.asarray([3, 4])
    wif_engine.Card.paint_claimed_ground(card, None, None, punched, rows, 1.6)
    (polys, fill, edge, lw, _alpha, z), = drawn
    assert fill == spec.context_fill and edge == "none" and lw == 0.0 and z == 1.6
    assert len(polys) == 1 and polys[0].equals(box(5, 5, 10, 10))      # row 4's land is not painted
    drawn.clear()
    card.claimed_ground = lambda: {}
    wif_engine.Card.paint_claimed_ground(card, None, None, punched, rows, 1.6)
    assert drawn == []
