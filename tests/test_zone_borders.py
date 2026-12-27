"""The maritime borders of the zones no card holds (`src/zoneborders.py`; ruled 2026-12-27 by Jens Nordmark (@nordmarj),
"Draw all 14"): only a map `zone_border_maps.tsv` lists draws them, less those its own tint outlines, and carries the
rule in its key; the sea that decides a country's gaps is read as before.

Reads the committed table, as the build does. The measurement on real cards reads the prepared store and skips where it,
or the boundary data, is absent or stale.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import shapely
from shapely.geometry import box

from src import datasets, engine, prepared, questionmaps, zoneborders
from src.codes import Level, RegionCode
from src.config import RunConfig

NOTES = datasets.resolve("assets/notes")
ROWS = zoneborders.load(NOTES / zoneborders.LIST_FILE)
CARD = RegionCode(value="AA-1", level=Level.ADM1, country="AAA")
CFG = SimpleNamespace(notes_file=NOTES / "regions.tsv", eez_path=Path("x.zip"), eez_mode="always")


# --- the list ---------------------------------------------------------------------------------------------------

def test_every_listed_map_gains_a_line_from_some_zone():
    assert ROWS, "the table is measured: zoneborders --cards --apply"
    for key, row in ROWS.items():
        assert float(row["new_px"]) >= zoneborders.MIN_NEW_PX, key
        assert row["zones"].split() and all(z.isdigit() for z in row["zones"].split()), key
    assert len({z for row in ROWS.values() for z in row["zones"].split()}) <= 14


def test_the_maps_the_ruling_was_made_on_are_listed():
    for card in ("US-HI", "MAR", "CRI", "MMR", "CA-BC"):
        assert ("card", card) in ROWS
    for stem in ("M49-057", "M49-018", "M49-053", "M49-013", "M49-015", "M49-021"):
        assert ("question", stem) in ROWS


def test_the_table_is_read_strictly(tmp_path):
    path = tmp_path / zoneborders.LIST_FILE
    head = "\t".join(zoneborders.COLUMNS) + "\n"
    for bad in ("kind\tmap\n", head + "tile\tUSA\t9\t8453\td\n", head + "card\t\t9\t8453\td\n",
                head + "card\tUSA\t9\t8453\td\n" * 2):
        path.write_text(bad, encoding="utf-8")
        with pytest.raises(ValueError):
            zoneborders.load(path)
    path.write_text(head + "card\tUSA\t9\t8453\td\nquestion\tUSA\t9\t8453\td\n", encoding="utf-8")
    assert set(zoneborders.load(path)) == {("card", "USA"), ("question", "USA")}
    assert zoneborders.load(tmp_path / "none.tsv") == {}


def test_a_map_is_listed_from_the_least_line_up_zone_by_zone():
    least = zoneborders.MIN_NEW_PX
    rows = zoneborders.rows_over({("card", "A"): {1: least}, ("card", "B"): {1: least - 0.1, 2: least - 0.1},
                                  ("question", "A"): {3: 40.0, 2: 1.0}, ("card", "C"): {}}, "2026-12-27")
    assert set(rows) == {("card", "A"), ("question", "A")}
    assert rows["question", "A"]["zones"] == "3" and rows["question", "A"]["new_px"] == "40"


# --- the key ----------------------------------------------------------------------------------------------------

def _plan(parts: list) -> prepared.Plan:
    cp = prepared.CountryPlan("AAA", [CARD], {"digest": "c"}, {"digest": "u"}, None, [])
    return prepared.Plan(Path("."), {"digest": "w"}, {"digest": "s"}, False, False, {"AAA": cp}, {CARD.value: parts})


def test_the_rule_moves_a_listed_cards_map_and_its_frames_base_and_no_store_entry():
    plain = [("base", "b")]
    listed = [*plain, ("zone_borders", zoneborders.component())]
    for base in (False, True):
        assert prepared.map_key(_plan(listed), CARD, base=base) != prepared.map_key(_plan(plain), CARD, base=base)
    cfg = SimpleNamespace(fingerprint=lambda: "f")
    assert (prepared.supply_key(cfg, "c", "w", {CARD.value: listed})
            == prepared.supply_key(cfg, "c", "w", {CARD.value: plain}))


def test_only_a_listed_card_carries_the_rule(monkeypatch):
    from src import workers

    monkeypatch.setattr(workers, "sea_test_turns_off", lambda store, cfg, code: False)
    listed = RegionCode(value="US-HI", level=Level.ADM1, country="ZZZ")
    assert "zone_borders" in dict(prepared.own_card_parts(None, CFG, listed))
    assert "zone_borders" not in dict(prepared.own_card_parts(None, CFG, CARD))


def _job(stem: str, members=None) -> questionmaps.QuestionJob:
    return questionmaps.QuestionJob(stem, "HOST", "HOST", Level.ADM1.value, {"A": "A"}, ("A",), "out", CFG,
                                    members=members)


def test_only_a_listed_question_maps_key_moves(monkeypatch):
    before = {s: questionmaps.job_key(_job(s), {}) for s in ("M49-057", "ZZZ")}
    monkeypatch.setattr(zoneborders, "questions", lambda cfg: frozenset())
    after = {s: questionmaps.job_key(_job(s), {}) for s in ("M49-057", "ZZZ")}
    assert before["M49-057"] != after["M49-057"] and before["ZZZ"] == after["ZZZ"]


@pytest.mark.parametrize("stem, members, host_listed, drawn", [
    ("M49-057", ("HOST",), False, True),     # listed itself
    ("ZZZ", ("HOST",), True, False),         # a map of its own frame never takes its host's row
    ("ZZZ", None, True, True),               # a country's tiles are crops of a base its listed host draws
    ("M49-057", None, False, True),
    ("ZZZ", None, False, False)])
def test_a_question_map_draws_them_by_its_own_row_or_its_bases(monkeypatch, stem, members, host_listed, drawn):
    monkeypatch.setattr(engine, "engine_for", lambda cfg: None)
    monkeypatch.setattr(engine, "Card", lambda eng, rc: SimpleNamespace(card={"unheld_borders": host_listed}))
    _, card = questionmaps._engine_card(_job(stem, members))
    assert card.card["unheld_borders"] is drawn


# --- the drawing ------------------------------------------------------------------------------------------------

UNHELD = {"layer": "unheld", "mrgid": [7, 8], "geoms": [box(5, 0, 6, 1), box(7, 0, 8, 1)]}
LAYERS = {"zones": {0: box(0, 0, 1, 1)}, "unheld": dict(enumerate(UNHELD["geoms"]))}


def _card(monkeypatch, listed: bool, **card_flags):
    def layer_polys(self, layer, view, drop=None):
        rows = [r for r in LAYERS[layer] if drop is None or r not in set(drop)]
        return np.asarray([LAYERS[layer][r] for r in rows] + [None], dtype=object)[:-1], np.asarray(rows, dtype=np.int64)

    monkeypatch.setattr(engine._engine.Card, "_layer_polys", layer_polys)
    card = object.__new__(engine.Card)
    card.card = {"eez": False, "unheld_borders": listed, **card_flags}
    card.iso3, card.region_question = "AAA", False
    card.eng = SimpleNamespace(entries=SimpleNamespace(sea=SimpleNamespace(zones="zones", zone_card=["BBB"])),
                               unheld_zones=lambda: UNHELD)
    return card


def test_a_listed_map_draws_them_and_an_unlisted_one_is_as_before(monkeypatch):
    held = [LAYERS["zones"][0]]
    assert list(_card(monkeypatch, False).zone_polys(None)[0]) == held
    polys, rows = _card(monkeypatch, True).zone_polys(None)
    assert list(polys) == held + UNHELD["geoms"] and len(rows) == 3


def test_the_sea_that_decides_the_gaps_never_reads_them(monkeypatch):
    card = _card(monkeypatch, True)
    monkeypatch.setattr(engine._engine.Card, "sea", lambda self, view: list(self.zone_polys(view)[0]))
    assert card.sea(None) == [LAYERS["zones"][0]]
    assert len(card.zone_polys(None)[0]) == 3, "only while the sea is read"


@pytest.mark.parametrize("flags, question, left_out", [({}, False, True), ({"sea_untinted": True}, False, False),
                                                       ({}, True, False)])
def test_a_zone_the_map_tints_has_its_outline_from_the_tint(monkeypatch, flags, question, left_out):
    # A map that draws no tint - a card the tint is left off, a region's question map - draws the border instead.
    card = _card(monkeypatch, True, **flags)
    card.region_question = question
    seen = []
    monkeypatch.setattr(engine._engine.Card, "draw", lambda self, plan, out: seen.append(self.zone_polys(None)[0]))
    monkeypatch.setattr(engine.Card, "own_waters_polys", lambda self, view: None)
    card.draw({"tinted_zones": [UNHELD["geoms"][1]], "eez": False}, Path("x.svg"))
    assert len(seen[0]) == (2 if left_out else 3)


# --- the measurement --------------------------------------------------------------------------------------------

def _measured(monkeypatch, land=(), beside=None, listed=False, tinted=()):
    card = _card(monkeypatch, listed)
    monkeypatch.setitem(LAYERS, "zones", {0: beside} if beside is not None else {})
    monkeypatch.setattr(engine.Card, "land_layers", lambda self, view, detached: [("world", list(land), [], [])])
    monkeypatch.setattr(engine.Card, "target_drawn", lambda self, view: [])
    view = SimpleNamespace(extent=(4.0, -1.0, 6.5, 2.0), mpp=0.01, padded=lambda: (3.0, -2.0, 7.5, 3.0))
    return zoneborders.new_lines(card, view, {"tinted_zones": list(tinted), "eez": False, "detached": False})


def test_the_measure_counts_a_line_on_the_canvas_under_no_land_and_beside_no_border(monkeypatch):
    # Zone 7's outline is 400 px long and zone 8 lies off the canvas.
    assert _measured(monkeypatch) == {7: pytest.approx(400, abs=1)}
    assert _measured(monkeypatch, land=[box(4.9, -0.1, 5.5, 1.1)]) == {7: pytest.approx(200, abs=3)}
    assert _measured(monkeypatch, beside=box(6, 0, 7, 1)) == {7: pytest.approx(300, abs=6)}
    assert _measured(monkeypatch, tinted=[UNHELD["geoms"][0]]) == {}


def test_a_listed_map_measures_as_it_did_unlisted(monkeypatch):
    assert _measured(monkeypatch, listed=True) == _measured(monkeypatch, listed=False)


EEZ = datasets.path("boundaries/World_EEZ_v12_20231025_LR.zip")


@pytest.mark.skipif(not EEZ.exists(), reason="the EEZ file is a hand download")
def test_the_unheld_zones_are_the_fourteen_no_card_holds():
    from src.boundaries import BoundaryStore

    store = BoundaryStore.from_config(replace(RunConfig.load(Path("config.toml")), eez_path=EEZ))
    zones = store.unheld_zones()
    assert len(zones) == 14 and len(store.eez()) == 215
    assert {8453, 8463, 8361, 8364, 8363, 8403, 62596, 62598} <= {int(m) for m in zones["MRGID"]}
    tinted = [zone for zone, _card, _islands in store.outlying_zone_join()]
    entry = {"geoms": list(shapely.make_valid(zones.geometry.values))}
    assert len(zoneborders.tinted_rows(entry, tinted)) == 12, "all but the two banks"
