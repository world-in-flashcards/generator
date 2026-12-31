"""The sea zones' copy of the coast (`src/zonecoast.py`): the parts the zones leave out are told apart - high seas, a
crack, a reef, land - and only a listed map leaves out the borders that run along land's outline. No list, no change."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import shapely
from shapely.geometry import LineString, MultiPolygon, Point, box

from src import datasets, engine, prepared, zonecoast
from src.codes import Level, RegionCode

NOTES = datasets.resolve("assets/notes")
CARD = RegionCode(value="AA-1", level=Level.ADM1, country="AAA")
HEAD = "\t".join(zonecoast.COLUMNS) + "\n"
REEF_HEAD = "\t".join(zonecoast.REEF_COLUMNS) + "\n"

# Two zones side by side in a world of sea, a crack between them; in the west one an island and a reef.
ISLAND, REEF = box(1, 1, 1.5, 1.5), box(3, 1, 3.2, 1.2)
ZONES = [box(0, 0, 5, 5) - ISLAND - REEF, box(5.0001, 0, 10, 5)]
LAND = [ISLAND.buffer(-0.01, join_style="mitre")]


def _parts():
    return zonecoast.left_out(ZONES, LAND)


def test_the_high_seas_and_the_cracks_are_no_coast():
    # The crack opens on the high seas here, so it is one part with them; a closed one is told by its shape.
    assert len(_parts()) == 2 and shapely.union_all([p for p, *_ in _parts()]).equals(ISLAND | REEF)
    assert zonecoast.is_crack(0.5, 40.0) and not zonecoast.is_crack(0.5, 3.0) and not zonecoast.is_crack(300.0, 100.0)


def test_a_reef_is_a_part_with_no_land_near_most_of_its_edge():
    far = zonecoast.reef_rows(_parts(), LAND, lambda boxes: [], "2026-12-28")
    assert [(round(float(r["lon"])), r["near_land"]) for r in far] == [(3, "0.00")]
    # A finer dataset has an islet that fills it: a copied coast after all.
    assert zonecoast.reef_rows(_parts(), LAND, lambda boxes: [REEF.buffer(-0.005)], "2026-12-28") == []
    # One small cay inside does not make a wide reef a coast.
    assert len(zonecoast.reef_rows(_parts(), LAND, lambda boxes: [Point(3.1, 1.1).buffer(0.002)], "x")) == 1


def test_a_reefs_point_takes_its_part_out_of_the_coasts():
    parts = [p for p, *_ in _parts()]
    assert zonecoast.coasts(parts, [(3.1, 1.1)])[0].equals(ISLAND)
    with pytest.raises(LookupError, match="--reefs"):
        zonecoast.coasts(parts, [(4.0, 4.0)])


def test_the_borders_along_a_copied_coast_go_and_the_others_stay():
    lines = [shapely.boundary(z) for z in ZONES]
    kept = shapely.union_all(zonecoast.off_coast(lines, [ISLAND], 0.01, ZONES))
    assert not kept.intersects(ISLAND)
    assert kept.intersection(REEF.buffer(0.01)).length == pytest.approx(REEF.length)
    assert kept.intersects(LineString([(4.9, 2), (5.2, 2)])), "the border between the zones"
    assert zonecoast.off_coast(lines, [], 0.01, ZONES) is lines


# Two zones whose shared border is drawn twice, 0.0005 degrees apart, down to a shore at y = 0: the crack between them
# opens on the land and on the high seas' side is closed by a third zone. The west one is in two parts, as the zone file's are.
WEST, EAST = MultiPolygon([box(0, 0, 5, 3), box(20, 20, 21, 21)]), box(5.0005, 0, 10, 3)
NORTH = box(0, 3, 10, 6)
SHORE = [box(-1, -4, 11, -0.01)]


def _shore_parts():
    ring = box(-60, -60, 60, 60) - box(-1, -4, 11, 6)       # the sea round about, another zone's
    side = [box(-1, 0, 0, 6), box(10, 0, 11, 6)]
    return [p for p, *_ in zonecoast.left_out([WEST, EAST, NORTH, ring, *side], SHORE) if p.intersects(SHORE[0])]


def test_a_crack_that_opens_on_the_land_is_no_part_of_it():
    (land,) = _shore_parts()
    assert land.bounds[3] < 0.01, "the crack, 3 degrees long, is cut off at the shore"
    assert land.area == pytest.approx(48.0, rel=1e-4)


def test_a_border_between_two_zones_is_kept_down_to_the_shore():
    mpp, waters = 0.01, [WEST, EAST, NORTH]
    kept = shapely.union_all(zonecoast.off_coast([shapely.boundary(z) for z in waters], _shore_parts(), mpp, waters))
    for x in (5.0, 5.0005):
        border = LineString([(x, 0.021), (x, 3)])                # all of it farther than 2 px from the shore
        assert border.difference(kept.buffer(1e-6)).length == pytest.approx(0, abs=1e-6)
    assert not kept.intersects(LineString([(1, -0.001), (4, 0.001)])), "the shore's copy goes"


def test_a_short_border_is_no_crumb_and_a_piece_of_coast_is():
    # Eight pixels between the shore and the zone to the north, less than CRUMB_PX, with water of both zones beside it.
    west, east, north = box(0, 0, 5, 0.08), box(5, 0, 10, 0.08), box(0, 0.08, 10, 3)
    land, waters = [box(0, -4, 10, 0)], [west, east, north]
    border = LineString([(5, 0.021), (5, 0.079)])
    lines = [LineString([(4, 0), (5, 0), (5, 0.08)])]
    assert border.difference(shapely.union_all(zonecoast.off_coast(lines, land, 0.01, waters)).buffer(1e-6)).is_empty
    # The same piece with one zone beside it is what the two coastlines' difference leaves of a coast.
    assert zonecoast.off_coast(lines, land, 0.01, [west]) == []


def test_the_border_of_a_strip_two_countries_claim_is_kept_though_no_wider_than_a_pixel():
    sea, strip = box(0, 0.007, 10, 3), box(0, 0, 10, 0.007)               # 0.7 px of claimed water off the coast
    line = LineString([(0, 0.007), (0.05, 0.007)])
    waters = np.asarray([sea, strip], dtype=object)
    assert zonecoast.between_zones(line, waters, shapely.STRtree(waters), 0.01)
    assert not zonecoast.between_zones(line, waters[:1], shapely.STRtree(waters[:1]), 0.01)


def test_the_waters_beside_a_border_are_the_whole_zone_files():
    asked = []
    card = object.__new__(engine.Card)
    card.eng = SimpleNamespace(zone_coast=lambda: {"layer": "coasts", "waters": "every zone"})
    card._layer_polys = lambda layer, view: (asked.append(layer), None)
    card.all_waters(None)
    assert asked == ["every zone"]


def test_a_short_line_that_was_not_cut_stays_though_its_zones_coast_goes():
    islet = Point(8, 2).buffer(0.01)                          # a loop of 6 px, far from the coast that is left out
    lines = [shapely.boundary(box(0, 0, 10, 5) - islet)]
    kept = shapely.union_all(zonecoast.off_coast(lines, [box(0, -4, 10, 0)], 0.01, []))
    assert kept.intersection(islet.buffer(0.001)).length == pytest.approx(islet.length)


def _card(listed: bool):
    card = object.__new__(engine.Card)
    card.card = {"zone_coast": listed}
    card.copied_coasts = lambda view: np.asarray([ISLAND], dtype=object)
    card._layer_polys = lambda layer, view: (np.asarray(ZONES, dtype=object), None)
    card.eng = SimpleNamespace(zone_coast=lambda: {"layer": None, "waters": None})
    return card


def test_only_a_listed_card_leaves_them_out():
    view = SimpleNamespace(mpp=0.01)
    zones, cover = np.asarray(ZONES, dtype=object), box(20, 20, 21, 21)
    plain = _card(False).sea_border_lines(view, zones, cover)
    assert shapely.equals_exact(plain, engine.seaside_lines(zones, cover)).all()
    assert (shapely.union_all(_card(True).sea_border_lines(view, zones, cover)).length
            < shapely.union_all(plain).length - 1.9)


def test_a_card_with_no_tint_leaves_out_its_countrys_own_outline_too():
    card = object.__new__(engine.Card)
    layers = {"zones": [ISLAND], "world": [box(0, 0, 1, 1), REEF]}
    card.iso3, card.card = "AAA", {"sea_untinted": False}
    card.eng = SimpleNamespace(zone_coast=lambda: {"layer": SimpleNamespace(name="zones")}, entries=SimpleNamespace(
        world=SimpleNamespace(countries=SimpleNamespace(name="world", labels=["BBB", "AAA"]))))
    card._layer_polys = lambda layer, view, drop=(): (np.asarray(
        [g for i, g in enumerate(layers[layer.name]) if i not in set(drop)], dtype=object), None)
    assert list(card.copied_coasts(None)) == [ISLAND]
    card.card["sea_untinted"] = True
    assert list(card.copied_coasts(None)) == [ISLAND, REEF]


# --- the tables and the key ---------------------------------------------------------------------------------------

def _cfg(folder: Path):
    return SimpleNamespace(notes_file=folder / "regions.tsv", spec=None)


def test_no_list_is_the_rule_switched_off(tmp_path, monkeypatch):
    from src import workers

    monkeypatch.setattr(workers, "sea_test_turns_off", lambda *a: False)
    monkeypatch.setattr(workers, "archipelago_tint", lambda *a: False)
    assert zonecoast.cards(_cfg(tmp_path)) == zonecoast.questions(_cfg(tmp_path)) == frozenset()
    assert prepared.own_card_parts(None, _cfg(tmp_path), CARD) == []
    on = tmp_path / "on"
    on.mkdir()
    (on / zonecoast.LIST_FILE).write_text(HEAD + "card\tAA-1\t99\td\nquestion\tAAA\t99\td\n", encoding="utf-8")
    assert zonecoast.cards(_cfg(on)) == {"AA-1"} and zonecoast.questions(_cfg(on)) == {"AAA"}
    assert [n for n, _ in prepared.own_card_parts(None, _cfg(on), CARD)] == ["zone_coast"]


def test_the_tables_are_read_strictly(tmp_path):
    path = tmp_path / zonecoast.LIST_FILE
    for bad in ("kind\tmap\n", HEAD + "tile\tAAA\t9\td\n", HEAD + "card\tAAA\t9\td\n" * 2):
        path.write_text(bad, encoding="utf-8")
        with pytest.raises(ValueError):
            zonecoast.load(path)
    reefs = tmp_path / zonecoast.REEFS_FILE
    reefs.write_text(REEF_HEAD + "181\t2\t1\t9\t0\td\n", encoding="utf-8")
    with pytest.raises(ValueError):
        zonecoast.load_reefs(reefs)


def test_the_rule_moves_a_listed_cards_map_and_its_frames_base(tmp_path):
    def key(parts, base):
        cp = prepared.CountryPlan("AAA", [CARD], {"digest": "c"}, {"digest": "u"}, None, [])
        plan = prepared.Plan(Path("."), {"digest": "w"}, {"digest": "s"}, False, False, {"AAA": cp}, {CARD.value: parts})
        return prepared.map_key(plan, CARD, base=base)

    plain = [("base", "b")]
    listed = [*plain, ("zone_coast", zonecoast.component(_cfg(tmp_path)))]
    for base in (False, True):
        assert key(listed, base) != key(plain, base)


def test_the_committed_reefs_name_the_banks_and_the_reefs_that_stay():
    reefs = shapely.points(np.asarray(zonecoast.load_reefs(NOTES / zonecoast.REEFS_FILE)))
    # Quitasueno, and two of New Caledonia's.
    for lon, lat in ((-81.19, 14.30), (164.24, -19.94), (158.27, -19.46)):
        assert (shapely.distance(reefs, Point(lon, lat)) < 0.5).any(), (lon, lat)


def test_the_borders_of_one_canvas_are_worked_out_once(monkeypatch):
    made = []

    def worked_out(lines, copies, mpp, waters):
        made.append(mpp)
        return [shapely.LineString([(0, 0), (mpp, 0)])]

    monkeypatch.setattr(zonecoast, "_DRAWN", {})
    monkeypatch.setattr(zonecoast, "_off_coast", worked_out)
    lines = [shapely.boundary(z) for z in ZONES]
    first = zonecoast.off_coast(lines, [ISLAND], 0.01, ZONES)
    first.append(None)      # what one card does to its list never reaches the next
    assert len(zonecoast.off_coast(lines, [ISLAND], 0.01, ZONES)) == 1 and made == [0.01]
    for other in ((lines[:1], [ISLAND], 0.01, ZONES), (lines, [ISLAND.buffer(0.1)], 0.01, ZONES),
                  (lines, [ISLAND], 0.02, ZONES), (lines, [ISLAND], 0.01, ZONES[:1])):
        zonecoast.off_coast(*other)
    assert len(made) == 5
