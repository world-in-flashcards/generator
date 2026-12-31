"""The parts of a country's gap that are ground (`src/gapground.py`): a listed first-level card's other parts and the
ground the country's units enclose are kept where the renderer takes them for water, on the listed cards' maps only."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from shapely.geometry import box

from src import datasets, engine, gapground, prepared, questionmaps
from src.codes import Level, RegionCode

NOTES = datasets.resolve("assets/notes")
CARD = RegionCode(value="AA-1", level=Level.ADM1, country="AAA")
HEAD = "\t".join(gapground.COLUMNS) + "\n"
# A gap of four parts: 0 and 1 inland, 2 on the outline's edge, 3 an island of its own.
PARTS = [box(2, 2, 3, 3), box(5, 5, 6, 6), box(9, 4, 10, 5), box(20, 0, 22, 2)]
OUTLINE = box(0, 0, 10, 10) | box(20, 0, 22, 2)


def _view(kind: str):
    return SimpleNamespace(kind=kind, crs="EPSG:4326", extent=(0.0, 0.0, 25.0, 10.0), mpp=0.1)


def _card(named=None):
    card = object.__new__(engine.Card)
    card.code, card.iso3, card.is_country = "AA-1", "AAA", False
    card.card = {"gap_ground": named}
    card.sc = SimpleNamespace(gap_full=PARTS, gap_parts=SimpleNamespace(area_m2=np.array([1e6, 1e6, 1e6, 4e6])))
    return card


@pytest.fixture
def renderer(monkeypatch):
    """The renderer keeps the part on the outline and takes the rest for water."""
    monkeypatch.setattr(engine._engine.Card, "gap_keep", lambda self, view, rows: {2})


ROWS = np.arange(4)


def test_the_enclosed_parts_are_those_with_next_to_no_edge_on_the_countrys_outline():
    assert gapground.enclosed(PARTS, OUTLINE) == {0, 1}
    assert gapground.enclosed([], OUTLINE) == set()
    # A creek opens an enclosed part on the sea: a small part of its edge is the outline's; a crescent's is half.
    assert gapground.enclosed([box(8, 4, 10, 9)], OUTLINE) == set()
    assert gapground.enclosed([box(2, 2, 9, 3) | box(9, 2.4, 10, 2.6)], OUTLINE) == {0}
    # An island whole in the gap, written a turn away from the outline: its edge is the outline's all the same.
    assert gapground.enclosed([box(180, 0, 182, 2)], box(-180, 0, -178, 2)) == set()


def test_an_enclosed_part_is_ground_only_where_a_finer_dataset_has_dry_land():
    asked = []

    def coast(at):
        asked.append(at)
        return [box(0, 0, 10, 4)]

    def dry(at):
        return []

    assert gapground.is_land(box(2, 2, 3, 3), coast, dry) and not gapground.is_land(box(2, 3.5, 3, 5), coast, dry)
    assert gapground.is_land(box(362, 2, 363, 3), coast, dry) and asked[-1] == (2.0, 2.0, 3.0, 3.0)
    assert not gapground.is_land(box(2, 2, 3, 3), dry, dry)
    # A reservoir lies inside the coastline and is no ground.
    assert not gapground.is_land(box(2, 2, 3, 3), coast, lambda at: [box(1, 1, 2.9, 4)])


def test_a_listed_card_keeps_the_parts_its_row_names_on_the_canvas_it_names_them_for(renderer):
    card = _card({"main": ((2.5, 2.5),), "panel": ((5.5, 5.5), (21.0, 1.0)), "rim": ()})
    assert card.gap_keep(_view("main"), ROWS) == {0, 2}
    assert card.gap_keep(_view("detail"), ROWS) == {1, 2, 3}
    assert card.gap_keep(_view("locator"), ROWS) == {2}
    assert card.gap_keep(_view("main"), np.asarray([1, 2])) == {2}, "never a part off the canvas"


def test_any_other_card_keeps_what_it_did(renderer):
    assert _card().gap_keep(_view("main"), ROWS) == _card().gap_keep(_view("detail"), ROWS) == {2}


def test_a_point_that_no_part_holds_is_refused(renderer):
    with pytest.raises(LookupError, match="gapground"):
        _card({"main": ((15.0, 5.0),), "panel": (), "rim": ()}).gap_keep(_view("main"), ROWS)


def test_the_measurement_never_reads_the_list(renderer):
    listed = _card({"main": ((2.5, 2.5),), "panel": (), "rim": ()})
    assert gapground.lost_on(listed, _view("main"), {0, 2}).keys() == gapground.lost_on(_card(), _view("main"),
                                                                                       {0, 2}).keys() == {0}


def test_a_part_ruled_to_be_land_is_listed_on_the_canvas_its_row_names(renderer, monkeypatch):
    """A strip on the outline, which neither rule finds: Greater Lomé's towards Ghana (`card_rulings.tsv`, gap-ground)."""
    from src import maprules

    monkeypatch.setattr(maprules, "_views", lambda card, plan: [("main", _view("main")), ("panel", _view("detail"))])
    monkeypatch.setattr(gapground, "RULED", {"AA-1": {"panel": ((21.0, 1.0),)}})
    row = gapground.measure_card(_card(), {"eez": False}, {}, "2026-12-29", {})
    assert row["main"] == "" and gapground.points(row["panel"])[0][0] > 20
    monkeypatch.setattr(gapground, "RULED", {"AA-2": {"panel": ((21.0, 1.0),)}})
    assert gapground.measure_card(_card(), {"eez": False}, {}, "2026-12-29", {}) is None
    # The renderer keeps the part on the outline by itself, so no row is needed for it.
    monkeypatch.setattr(gapground, "RULED", {"AA-1": {"panel": ((9.5, 4.5),)}})
    assert gapground.measure_card(_card(), {"eez": False}, {}, "2026-12-29", {}) is None
    monkeypatch.setattr(gapground, "RULED", {"AA-1": {"panel": ((15.0, 5.0),)}})
    with pytest.raises(LookupError, match="gap-ground"):
        gapground.measure_card(_card(), {"eez": False}, {}, "2026-12-29", {})


# --- the table and the key ----------------------------------------------------------------------------------------

def test_the_table_is_read_strictly(tmp_path):
    path = tmp_path / gapground.CARDS_FILE
    row = "AA-1\t2.5 2.5; 5.5 5.5\t\t\t9\t2026-12-28\n"
    path.write_text(HEAD + row, encoding="utf-8")
    assert gapground.cards(SimpleNamespace(notes_file=tmp_path / "regions.tsv")) == {
        "AA-1": {"main": ((2.5, 2.5), (5.5, 5.5)), "panel": (), "rim": ()}}
    for bad in ("code\n", HEAD + row * 2, HEAD + "AA-1\t\t\t\t9\td\n", HEAD + "AA-1\t2.5 95\t\t\t9\td\n"):
        path.write_text(bad, encoding="utf-8")
        with pytest.raises(ValueError):
            gapground.load(path)
    assert gapground.load(tmp_path / "none.tsv") == {}


def test_the_committed_table_reads_and_names_a_part_for_every_card():
    for code, row in gapground.load(NOTES / gapground.CARDS_FILE).items():
        assert float(row["px2"]) >= gapground.MIN_PX2, code


def _plan(parts: list) -> prepared.Plan:
    cp = prepared.CountryPlan("AAA", [CARD], {"digest": "c"}, {"digest": "u"}, None, [])
    return prepared.Plan(Path("."), {"digest": "w"}, {"digest": "s"}, False, False, {"AAA": cp}, {CARD.value: parts})


def test_the_main_maps_parts_move_the_frames_base_and_the_panels_only_the_card():
    plain = [("base", "b")]
    main = [*plain, ("gap_ground", gapground.component(((2.5, 2.5),)))]
    panel = [*plain, ("gap_ground_panel", gapground.component(((2.5, 2.5),)))]
    rim = [*plain, ("gap_rim", gapground.component(((2.5, 2.5),)))]
    assert prepared.map_key(_plan(rim), CARD, base=True) != prepared.map_key(_plan(plain), CARD, base=True)
    for listed in (main, panel, rim):
        assert prepared.map_key(_plan(listed), CARD) != prepared.map_key(_plan(plain), CARD)
    assert prepared.map_key(_plan(main), CARD, base=True) != prepared.map_key(_plan(plain), CARD, base=True)
    assert prepared.map_key(_plan(panel), CARD, base=True) == prepared.map_key(_plan(plain), CARD, base=True)


def test_only_a_listed_card_carries_the_part(tmp_path, monkeypatch):
    from src import workers

    monkeypatch.setattr(workers, "sea_test_turns_off", lambda *a: False)
    monkeypatch.setattr(workers, "archipelago_tint", lambda *a: False)
    (tmp_path / gapground.CARDS_FILE).write_text(
        HEAD + "AA-1\t\t2.5 2.5\t\t9\t2026-12-28\nAA-3\t\t\t2.5 2.5\t9\t2026-12-28\n", encoding="utf-8")
    cfg = SimpleNamespace(notes_file=tmp_path / "regions.tsv", spec=None)
    names = {code: [n for n, _ in prepared.own_card_parts(None, cfg, RegionCode(value=code, level=Level.ADM1,
                                                                              country="AAA"))] for code in ("AA-1", "AA-2", "AA-3")}
    assert names == {"AA-1": ["gap_ground_panel"], "AA-2": [], "AA-3": ["gap_rim"]}


# --- a card's own rim ---------------------------------------------------------------------------------------------

KM = 1 / 111.32                     # at the equator
ISLAND, NEXT_ISLAND = box(0, 0, 20 * KM, 20 * KM), box(100 * KM, 0, 120 * KM, 20 * KM)


def _ring(km: float, island=ISLAND):
    """The strip between an island and an outline that lies ``km`` outside it."""
    x0, y0, x1, y1 = island.bounds
    return box(x0 - km * KM, y0 - km * KM, x1 + km * KM, y1 + km * KM).difference(island)


def _rims(part, units, outline=None, foreign=()):
    outline = part.union(ISLAND) if outline is None else outline
    return gapground.rims([part], units, outline, foreign)


def test_the_strip_round_a_cards_own_island_is_its_rim():
    found = _rims(_ring(1.0), {"AA-1": ISLAND, "AA-2": NEXT_ISLAND})
    assert found.keys() == {0} and found[0][0] == "AA-1"
    assert found[0][1] == pytest.approx(1000 * 2 ** 0.5, rel=0.02), "how far its farthest corner is from the coast"
    turned = gapground.rims([box(180 - KM, 0, 180, KM)], {"AA-1": box(-180, 0, -179, KM)}, box(180 - KM, 0, 181, KM))
    assert turned[0][0] == "AA-1", "a coast written a turn away"


def test_ground_that_is_not_a_copy_of_the_coast_stays():
    units = {"AA-1": ISLAND}
    assert _rims(_ring(5.0), units) == {}, "wider than a coast is off"
    assert _rims(box(21 * KM, 0, 21.5 * KM, KM), units) == {}, "an islet beside it"
    # Another unit on the same island, whether it is a card or the rest of the country.
    half = box(20 * KM, 0, 40 * KM, 20 * KM)
    for other in ("AA-2", "AAA-rest"):
        assert _rims(_ring(1.0), {**units, other: half}) == {}
    assert _rims(_ring(1.0), {"AAA-rest": ISLAND}) == {}, "the rest of the country is no card"
    assert _rims(_ring(1.0), units, foreign=[box(22 * KM, 0, 40 * KM, 20 * KM)]) == {}, "a strip towards another country"
    # A field its own units enclose: the outline runs nowhere along it.
    field = box(5 * KM, 5 * KM, 6 * KM, 6 * KM)
    assert _rims(field, {"AA-1": ISLAND.difference(field)}, outline=ISLAND) == {}


def test_a_listed_rim_is_left_out_of_the_map_and_the_panel_and_not_of_the_locator(renderer):
    card = _card({"main": (), "panel": (), "rim": ((9.5, 4.5),)})
    assert card.gap_keep(_view("main"), ROWS) == card.gap_keep(_view("detail"), ROWS) == set()
    assert card.gap_keep(_view("locator"), ROWS) == {2}


def test_the_rims_measurement_reads_what_the_renderer_keeps_and_never_the_list(renderer, monkeypatch):
    from src import maprules

    monkeypatch.setattr(maprules, "_views", lambda card, plan: [("main", _view("main"))])
    found = {2: ("AA-1", 1500.0), 3: ("AA-2", 10.0)}
    for named in (None, {"main": (), "panel": (), "rim": ((9.5, 4.5),)}):
        card = _card(named)
        card.wrap_panel = False
        card.gap_polys = lambda view: (np.asarray(PARTS, dtype=object), ROWS)
        row, own = gapground.measure_rims(card, {}, found, "d")
        assert gapground.points(row["rim"]) == ((9.5, 4.5),) and (row["main"], row["panel"], row["px2"]) == ("", "", "100")
        assert own == {"code": "AA-1", "canvas": "main", "px": "15000.0", "px2": "100", "metres": "1500"}


def test_each_measurement_keeps_the_others_points():
    def row(code, **cells):
        return {**dict.fromkeys(gapground.COLUMNS, ""), "code": code, "px2": "9", "measured": "old", **cells}

    old = {"A": row("A", main="1 1", rim="2 2"), "B": row("B", main="3 3"), "C": row("C", rim="4 4")}
    kept = gapground.joined(old, {"B": row("B", panel="5 5", px2="4", measured="new")}, set(old), ("main", "panel"))
    assert {c: (r["main"], r["panel"], r["rim"], r["px2"]) for c, r in kept.items()} == {
        "A": ("", "", "2 2", "9"), "B": ("", "5 5", "", "4"), "C": ("", "", "4 4", "9")}
    rims = gapground.joined(old, {"A": row("A", rim="6 6", px2="20")}, {"A", "C"}, ("rim",))
    assert {c: (r["main"], r["rim"], r["px2"]) for c, r in rims.items()} == {"A": ("1 1", "6 6", "20"), "B": ("3 3", "", "9")}


def test_a_rims_row_is_written_for_every_card_of_its_maps_or_for_none(tmp_path, monkeypatch, capsys):
    from src import boundaries, overlaycards

    codes = [RegionCode(value=c, level=Level.ADM1, country="AAA") for c in ("AA-1", "AA-2", "AA-X", "AA-Y", "AA-Z")]
    monkeypatch.setattr(overlaycards, "world_codes", lambda cfg: codes)
    monkeypatch.setattr(boundaries, "TIER_UNITS", {"AA-X": (), "AA-Y": (), "AA-Z": ()})
    monkeypatch.setattr(boundaries, "TIER_JOINED", {"AA-X": (), "AA-Y": ()})
    cfg = SimpleNamespace(notes_file=tmp_path / "regions.tsv")
    assert [[c.value for c in batch] for batch in gapground._batches(cfg, codes)] == [
        ["AA-1", "AA-2"], ["AA-X", "AA-Y"], ["AA-Z"]]
    args = SimpleNamespace(only=["AA-X"], apply=True, jobs=1, report=None)
    assert gapground._rims_main(args, cfg, tmp_path / gapground.CARDS_FILE) == 1
    assert "AA-Y" in capsys.readouterr().out and not (tmp_path / gapground.CARDS_FILE).exists()
