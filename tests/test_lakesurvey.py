"""The world lake rule (`src/lakesurvey.py`), ruled 2026-09-27 by Jens Nordmark (@nordmarj).

A lake from the survey is added when it reaches 16 px on some card, is neither salt nor intermittent
nor named for a salt pan or seasonal water, is not a river channel, and is not mostly sea - unless
the named exclusion list says the rule gets it wrong. These tests hold the rule's parts, the table
writer's promise to leave hand rows alone, and the committed rule rows to the rule.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from shapely.geometry import Point, box

from src import boundaries, lakesurvey
from src.lakesurvey import (CHANNEL_MIN_ELONGATION, CHANNEL_MIN_UNIFORMITY, MIN_PX, RULE_MARK, channel,
                            salt_word, verdict)
from src import datasets

TABLE = datasets.tables() / boundaries.ADDED_LAKES_FILE


def _lake(**over):
    lake = {"key": "k", "label": "Lake", "names": ["Lake"], "max_px": 30.0, "salt": False,
            "intermittent": False, "elongation": 3.0, "uniformity": 0.4}
    lake.update(over)
    return lake


# --- (a) - (d) and the exclusions ---------------------------------------------------------------


def test_a_clean_lake_passes():
    assert verdict(_lake()) is None


def test_a_is_the_size_on_the_best_card():
    assert verdict(_lake(max_px=MIN_PX)) is None
    assert verdict(_lake(max_px=MIN_PX - 0.1)).startswith("(a)")


@pytest.mark.parametrize("flag", ["salt", "intermittent"])
def test_b_overtures_flags_refuse(flag):
    assert verdict(_lake(**{flag: True})).startswith("(b)")


@pytest.mark.parametrize("name", [
    "Chott el Djerid", "Sebkha El Kalbia", "Sabkhat al Jabbul", "Garaet et Tarf", "Sua Pan", "Salar de Uyuni",
    "Salinas Grandes", "Salt Lake Sidi El Hani", "Laguna Salada", "Namak Lake", "Tuz Gölü", "Sor Kaidak",
    "دریاچه نمک فصلی", "Seasonal lake", "Playa Lake", "Lac salée", "Dry Lake", "солончак Тузкыр",
])
def test_b_salt_pan_and_seasonal_words_refuse(name):
    assert salt_word([name]), name
    assert verdict(_lake(names=[name])).startswith("(b)")


@pytest.mark.parametrize("name", [
    "Pando", "Tuzla Lake", "Lake Panama", "Salto Grande Lake", "Sorø Sø", "Lake Iznik", "Pangong Tso",
    "Lake Sale", "Kaniv Reservoir", "Daecheongho Lake",
])
def test_b_does_not_catch_words_that_only_contain_one(name):
    assert salt_word([name]) is None, name


def test_c_a_long_channel_of_even_width_is_river_water():
    assert verdict(_lake(elongation=CHANNEL_MIN_ELONGATION, uniformity=CHANNEL_MIN_UNIFORMITY)).startswith("(c)")
    # Long but bulging, as a flooded valley is: a lake. Even but short, as a round lake is: a lake.
    assert verdict(_lake(elongation=70.0, uniformity=0.21)) is None
    assert verdict(_lake(elongation=3.0, uniformity=0.9)) is None
    assert verdict(_lake(elongation=None, uniformity=None)).startswith("(c)")


def _to_deg(shape, lat=0.0):
    """A shape drawn in metres about (0, lat), as lon/lat."""
    from shapely import affinity

    return affinity.scale(shape, 1 / 111_320, 1 / 110_574, origin=(0, 0))


def test_channel_measures_a_strip_and_a_disc():
    strip = _to_deg(box(0, 0, 40_000, 1_000))              # 40 km by 1 km
    elongation, uniformity, width = channel([strip])
    assert 35 <= elongation <= 45 and uniformity >= 0.9 and 900 <= width <= 1_100
    disc = _to_deg(Point(0, 0).buffer(5_000))
    elongation, uniformity, width = channel([disc])
    assert elongation < 1.2 and 0.45 <= uniformity <= 0.55
    # A lake with side arms: long, but its mean width far under its greatest.
    arms = _to_deg(box(0, 0, 40_000, 4_000).union(box(5_000, 0, 5_300, 20_000)).union(box(20_000, -15_000, 20_300, 4_000)))
    assert channel([arms])[1] < CHANNEL_MIN_UNIFORMITY


def test_d_a_polygon_under_half_on_land_is_sea_and_one_over_half_a_lake():
    # (d): each polygon kept lies at least half inside the land. Two polygons far apart, one
    # just under the line and one just over it; only the second becomes a lake.
    import geopandas as gpd

    def poly(oid, land_share, x):
        return {"id": oid, "kind": "lake", "name": oid, "name_en": oid, "wikidata": None, "is_salt": False,
                "is_intermittent": False, "km2": 10.0, "ne_share": 0.0, "land_share": land_share,
                "country": "AAA", "geometry": box(x, 0, x + 0.1, 0.1)}

    polys = gpd.GeoDataFrame([poly("sea", 0.49, 0.0), poly("lake", 0.51, 50.0)], crs="EPSG:4326")
    drawn = {"sea": [["AAA", "main", 30.0]], "lake": [["AAA", "main", 30.0]]}
    lakes, at_sea = lakesurvey.group(polys, drawn, set())
    assert at_sea == 1
    assert [lake["key"] for lake in lakes] == ["lake"]


# --- a lake Overture holds twice ------------------------------------------------------------------


def _polys(*rows):
    """The survey's polygons from ``(id, geometry, km2)`` or ``(id, geometry, km2, {column: value})``."""
    import geopandas as gpd

    plain = {"kind": "lake", "name": None, "name_en": None, "wikidata": None, "is_salt": False,
             "is_intermittent": False, "ne_share": 0.0, "land_share": 1.0, "country": "AAA"}
    return gpd.GeoDataFrame([{**plain, "id": r[0], "geometry": r[1], "km2": r[2], **(r[3] if len(r) > 3 else {})}
                             for r in rows], crs="EPSG:4326")


SHORE, AGAIN, POOL = box(0, 0, 1, 1), box(0.01, 0, 1, 1), box(0.7, 0.7, 0.9, 0.9)


def _water(polys):
    from types import SimpleNamespace

    return SimpleNamespace(overture_water=lambda bbox: polys)


def test_a_lake_held_twice_is_measured_once_by_its_lower_id():
    """Ruled 2026-12-30 by Jens Nordmark (@nordmarj). The larger outline has the higher id here: size does not choose."""
    polys = _polys(("a", AGAIN, 9.9, {"name": "Rutland"}), ("b", SHORE, 10.0, {"name": "Reservoir"}))
    drawn = {"a": [["AAA", "main", 20.0]], "b": [["AAA", "main", 20.1], ["BBB", "main", 4.0]]}
    (lake,), _ = lakesurvey.group(polys, drawn, set())
    assert (lake["key"], lake["ids"], lake["twins"], lake["km2"], lake["cards"]) == ("a", ["a"], ["b"], 9.9, ["AAA"])
    assert (lake["label"], lake["names"]) == ("Rutland", ["Reservoir", "Rutland"])
    assert not lake["intermittent"]
    polys["name"] = [None, "Reservoir"]                    # the counted outline has no name: its second outline's
    assert lakesurvey.group(polys, drawn, set())[0][0]["label"] == "Reservoir"


def test_the_second_outline_still_lends_its_marks_and_its_exclusion(monkeypatch):
    polys = _polys(("a", AGAIN, 9.9), ("b", SHORE, 10.0, {"is_intermittent": True}))
    (lake,), _ = lakesurvey.group(polys, {"a": [["AAA", "main", 20.0]], "b": [["AAA", "main", 20.1]]}, set())
    assert lake["intermittent"] and verdict(lake).startswith("(b)")
    monkeypatch.setitem(lakesurvey.EXCLUDED, "b", ("Lake", "a river bed"))
    assert verdict(lake) == "excluded: a river bed"


def test_the_second_outline_of_a_hand_rows_lake_is_not_a_new_lake():
    polys = _polys(("a", AGAIN, 9.9), ("b", SHORE, 10.0), ("c", box(5, 5, 6, 6), 10.0))
    drawn = {i: [["AAA", "main", 20.0]] for i in "abc"}
    lakes, _ = lakesurvey.group(polys, drawn, {"b"})
    assert [lake["key"] for lake in lakes] == ["c"]


def test_a_point_is_found_in_a_lake_held_twice_and_none_in_a_pool_of_a_larger_lake():
    polys = _polys(("a", AGAIN, 9.9), ("b", SHORE, 10.0), ("c", POOL, 0.4))
    for oid, shore in (("a", AGAIN), ("b", SHORE)):
        point, drawn = lakesurvey._point_in_one(_water(polys), shore, oid)
        assert drawn == "a" and AGAIN.covers(point) and not POOL.covers(point)
    assert lakesurvey._point_in_one(_water(polys), POOL, "c") is None


def test_every_exclusion_names_its_lake_and_says_why():
    for key, (label, reason) in lakesurvey.EXCLUDED.items():
        assert re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", key), key
        assert label and len(reason) > 30, key
        assert verdict(_lake(key=key)).startswith("excluded")


# --- the table writer ---------------------------------------------------------------------------


def test_the_writer_keeps_hand_rows_and_replaces_rule_rows(tmp_path):
    path = tmp_path / boundaries.ADDED_LAKES_FILE
    header = "lake\tpoints\tcards\treason\tevidence\t#note"
    hand = "Lake Chilwa\t35.6721 -15.2713\tMWI\truled by hand\te\tn"
    old = f"Old rule lake\t1.0 2.0\tMWI\tr {RULE_MARK} r\te\tn"
    path.write_text("\n".join([header, hand, old]) + "\n", encoding="utf-8")
    kept, written = lakesurvey.write_table(path, [{"lake": "New", "points": "3.0 4.0", "cards": "ZMB",
                                                   "reason": f"x {RULE_MARK} (Jens Nordmark (@nordmarj))",
                                                   "evidence": "e", "#note": "n"}])
    assert (kept, written) == (1, 1)
    lines = path.read_bytes().decode("utf-8").split("\n")
    assert lines[:2] == [header, hand] and lines[2].startswith("New\t") and "Old rule lake" not in lines
    assert b"\r\n" not in path.read_bytes()
    assert set(boundaries.load_added_lakes(path)) == {"Lake Chilwa", "New"}
    with pytest.raises(ValueError, match="tab or a newline"):
        lakesurvey.write_table(path, [{"lake": "Bad", "points": "1 2", "cards": "A", "reason": "a\tb",
                                       "evidence": "e"}])


def test_a_table_saved_with_a_bom_keeps_it_and_its_rule_rows_their_names(tmp_path):
    # 2026-10-16: the committed table carries a BOM; read as part of the first column's name, it emptied
    # every rule row's `lake` cell.
    path = tmp_path / "added_lakes.tsv"
    header = "\t".join([*boundaries.ADDED_LAKES_COLUMNS, "#note"])
    hand = "Lake Chilwa\t35.6721 -15.2713\tMWI\truled by hand\te\tn"
    path.write_text("﻿" + "\n".join([header, hand]) + "\n", encoding="utf-8")
    lakesurvey.write_table(path, [{"lake": "New", "points": "3.0 4.0", "cards": "ZMB",
                                   "reason": f"x {RULE_MARK} y", "evidence": "e", "#note": "n"}])
    text = path.read_bytes().decode("utf-8")
    assert text.startswith("﻿" + header + "\n") and text.count("﻿") == 1
    assert set(boundaries.load_added_lakes(path)) == {"Lake Chilwa", "New"}


# --- a hand row's cards are measured, as a rule row's are -----------------------------------------


def _hand_table(tmp_path, evidence="Overture `lake/lake` `Como` (id-como); drawn by the lake rule on 1 cards: 1 main maps, "
                                   "0 detail panels"):
    path = tmp_path / boundaries.ADDED_LAKES_FILE
    path.write_text("lake\tpoints\tcards\treason\tevidence\t#note\n"
                    f"Lake Como\t9.2 46.0\tIT-25\truled by hand\t{evidence}\tn\n", encoding="utf-8", newline="\n")
    return path


def test_a_hand_rows_lake_reaches_every_card_the_rule_draws_it_on(tmp_path):
    """A tier added after the row was written: the survey draws the lake on its cards, so the row names them."""
    drawn = {"id-como": [["IT-25", "main", 20.0], ["IT-CO", "main", 60.0], ["IT-CO", "detail", 90.0], ["ITA-l2", "main", 9.0]],
             "id-other": [["FRA", "main", 5.0]]}
    hand, problems = lakesurvey.hand_cards({"Lake Como": ["id-como"]}, drawn)
    assert problems == [] and hand == {"Lake Como": {"cards": ["IT-25", "IT-CO", "ITA-l2"], "main": 3, "detail": 1}}
    path = _hand_table(tmp_path)
    assert lakesurvey.write_table(path, [], hand) == (1, 0)
    row = boundaries.load_added_lakes(path)["Lake Como"]
    assert set(row["_cards"]) == {"IT-25", "IT-CO", "ITA-l2"}
    assert (row["points"], row["reason"]) == ("9.2 46.0", "ruled by hand")        # what a person chose stands
    assert row["evidence"].endswith("drawn by the lake rule on 3 cards: 3 main maps, 1 detail panels")
    again = path.read_bytes()
    lakesurvey.write_table(path, [], hand)
    assert path.read_bytes() == again                                             # measured twice, written once


def test_a_hand_row_the_survey_does_not_record_keeps_its_cards(tmp_path):
    hand, problems = lakesurvey.hand_cards({"Lake Como": ["id-como"]}, {})
    assert hand == {} and len(problems) == 1 and "Lake Como" in problems[0]
    path = _hand_table(tmp_path)
    before = path.read_bytes()
    lakesurvey.write_table(path, [], hand)
    assert path.read_bytes() == before


def test_the_hand_rows_name_the_cards_the_survey_gives():
    """Where the survey's record is on disk, every hand row's cards are exactly the ones it draws the lake on."""
    path = lakesurvey.REPORTS / lakesurvey.DRAWN_FILE
    if not path.exists():
        pytest.skip("reports/lake_survey_drawn.json is not on disk; run `python -m src.lakesurvey --survey`")
    drawn = json.loads(path.read_text(encoding="utf-8"))
    rows = {lake: row for lake, row in boundaries.load_added_lakes(TABLE).items() if RULE_MARK not in row["reason"]}
    ids = {lake: re.findall(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", row["evidence"])[:1]
           for lake, row in rows.items()}
    hand, problems = lakesurvey.hand_cards(ids, drawn)
    assert problems == []
    assert {lake: set(got["cards"]) for lake, got in hand.items()} == {lake: set(row["_cards"]) for lake, row in rows.items()}


def test_the_whole_countrys_tap_map_draws_the_lakes_its_second_level_cards_do():
    """Lake Como on Como's card and on the map its tap card asks on (`ITA-l2`)."""
    rows = boundaries.load_added_lakes(TABLE)
    assert {"IT-CO", "ITA-l2"} <= set(rows["Lake Como"]["_cards"])
    assert "CI-R15" in rows["Ébrié Lagoon"]["_cards"]


# --- the committed rule rows --------------------------------------------------------------------


def _rule_rows():
    return {lake: row for lake, row in boundaries.load_added_lakes(TABLE).items() if RULE_MARK in row["reason"]}


def test_the_rule_rows_exist_and_the_hand_rows_stand():
    rows = boundaries.load_added_lakes(TABLE)
    rule = _rule_rows()
    assert len(rule) >= 250
    # The hand rows of the two earlier rulings are untouched and never carry the mark.
    for lake in ("Lake Chilwa", "Lake Lucerne", "Lake Dojran", "Ébrié Lagoon", "Lake Como", "Walensee"):
        assert lake in rows and RULE_MARK not in rows[lake]["reason"]


_FIGURES = re.compile(
    r"(?P<ne>\d+)% under Natural Earth's lakes, (?P<land>\d+)% inside its countries; widest on a card "
    r"(?P<px>[\d.]+) px \((?P<best>[^)]+)\); river test: (?P<el>[\d.]+) widths long, mean width "
    r"(?P<un>[\d.]+) of its greatest")


def test_every_rule_row_says_it_passes_the_rule():
    """Each row's evidence carries the figures the rule read, and they pass it: a row that could not
    have been derived is a hand edit wearing the rule's mark."""
    excluded_ids = set(lakesurvey.EXCLUDED)
    for lake, row in _rule_rows().items():
        assert f"{RULE_MARK} of {lakesurvey.RULE_DATE}" in row["reason"], lake
        got = _FIGURES.search(row["evidence"])
        assert got, (lake, row["evidence"][:200])
        assert int(got["ne"]) < 50 and int(got["land"]) >= 50, lake
        assert float(got["px"]) >= MIN_PX, lake
        assert got["best"] in row["_cards"], lake
        assert not (float(got["el"]) >= CHANNEL_MIN_ELONGATION and float(got["un"]) >= CHANNEL_MIN_UNIFORMITY), lake
        assert not salt_word([lake]), lake
        ids = set(re.findall(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", row["evidence"]))
        assert ids and not ids & excluded_ids, lake


def test_the_rule_rows_are_what_the_survey_gives():
    """Where the survey report is on disk, the rule over it chooses exactly the committed rule rows."""
    path = lakesurvey.REPORTS / lakesurvey.SURVEY_FILE
    if not path.exists():
        pytest.skip("reports/lake_survey.tsv is not on disk; run `python -m src.lakesurvey --survey`")
    lakes = lakesurvey.read_survey()
    chosen = {lake["key"] for lake in lakes if verdict(lake) is None}
    key_of = {oid: lake["key"] for lake in lakes for oid in lake["ids"]}
    committed = set()
    for row in _rule_rows().values():
        ids = re.findall(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", row["evidence"])
        committed.add(key_of.get(ids[0], ids[0]))
    assert committed <= chosen
    # A lake the rule chooses may be missing only where no point lies in its polygons alone: three pools and bays inside
    # a larger lake (Obersee, Seno Moyano, the Golfe de Coudrée). None of them is a lake held twice.
    missing = chosen - committed
    assert len(missing) <= 3
    assert not [lake["label"] for lake in lakes if lake["key"] in missing and lake["twins"]]


def test_the_lakes_overture_holds_twice_have_their_rows():
    """Ruled 2026-12-30 by Jens Nordmark (@nordmarj): each was drawn as land, as its two outlines ruled each other out."""
    rows = _rule_rows()
    for lake, card in (("Lake Cohoha", "RW-24"), ("Barrage de Ziga", "BF-03"), ("Rutland Water", "GB-RUT"),
                       ("Nanak sagar", "NP-772"), ("Mohamed V Dam", "MA-BER")):
        assert card in rows[lake]["_cards"], lake
        assert "second outline" in rows[lake]["evidence"], lake
