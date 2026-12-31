"""Codes reached by a point inside the unit (`src/pointroutes.py`): the English article's own, with the code the country's
ISO 3166-2 article links to it or its item's in a stored answer of Wikidata; and Natural Earth's polygon by both inner
points. All on small inputs: a country of four square units and a mirror of a few pages."""

import json

import geopandas as gpd
import pytest
from shapely.geometry import box
from shapely.ops import unary_union

from src import isoarticle, pointroutes, secondlevel

UNITS = gpd.GeoDataFrame({"name_en": list("ABCD")}, geometry=[box(i, 0, i + 1, 1) for i in range(4)], index=list("abcd"),
                         crs="EPSG:4326")
ISO = """==Current codes==
{| class="wikitable"
|-
| {{mono|XX-UP}} || [[Upper]]
|-
| {{Anchor|North}}{{mono|XX-AAA}} || [[Aland]]
|-
| {{mono|XX-BBB}} || [[Bland|B-land]]
|-
| {{mono|XX-CCC}} || [[Unstored]]
|-
| {{mono|XX-DDD}} || [[Dland]]
|}
"""
PAGES = {"10": ("Upper", "Q10", "0.2", "0.2"), "11": ("Aland", "Q11", "0.5", "0.5"), "12": ("Bland", "Q12", "0.5", "1.5"),
         "14": ("Dland", "Q14", "0.5", "9.5")}
INDEX_HEAD = "code\tcountry\titem\twiki\ttitle\tpageid\trevid\tfile\twhy"
FOLLOWUP_HEAD = "scope\tkind\twiki\ttitle\tpageid\trevid\tfile\twhy\tstatus"


class _Store:
    def alpha3_to_alpha2(self):
        return {"XXX": "XX"}

    def subdivision_source(self, _iso3):
        return "ovt"

    def _source_frame(self, _iso3, _source):
        return gpd.GeoDataFrame(geometry=[box(0, 0, 4, 1)], index=["XX-UP"], crs="EPSG:4326")


@pytest.fixture
def mirror(tmp_path, monkeypatch):
    (tmp_path / "en").mkdir()
    pages = {pid: f"{{{{Infobox settlement\n| coordinates = {{{{coord|{lat}|{lon}|display=title}}}}\n}}}}\nText.\n== H ==\n"
             for pid, (_t, _q, lat, lon) in PAGES.items()}
    for pid, text in {**pages, "1": ISO}.items():
        (tmp_path / "en" / f"{pid}.json").write_text(json.dumps({"wiki": "en", "title": "t", "pageid": int(pid), "revid": 7,
                                                                 "wikitext": text}), encoding="utf-8")
    (tmp_path / "planned_index.tsv").write_text("\n".join([INDEX_HEAD] + [
        f"-\tXXX\t{q}\ten\t{title}\t{pid}\t7\ten/{pid}.json\tenglish" for pid, (title, q, _a, _o) in PAGES.items()])
        + "\n", encoding="utf-8")
    (tmp_path / "followup_index.tsv").write_text(
        FOLLOWUP_HEAD + "\nXXX\tiso3166-2\ten\tISO 3166-2:XX\t1\t7\ten/1.json\te\tstored\n", encoding="utf-8")
    monkeypatch.setattr(isoarticle, "MIRROR", tmp_path)
    monkeypatch.setattr(isoarticle, "RESOLVED", tmp_path / "none")
    pointroutes._files.cache_clear()
    yield tmp_path
    pointroutes._files.cache_clear()


def test_the_article_whose_point_lies_in_the_unit_gives_the_iso_articles_code(mirror):
    found = pointroutes.by_article(_Store(), "XXX", UNITS)
    # The first row of a group opens with an anchor; the first-level card's own point lies in A and counts for nothing.
    assert {unit: a.code for unit, a in found.items()} == {"a": "XX-AAA", "b": "XX-BBB", "c": None, "d": None}
    assert "wiki:en:11@7" in found["a"].text and "0 articles" in found["c"].text


def test_two_articles_in_one_unit_give_it_no_code(mirror):
    units = gpd.GeoDataFrame(geometry=[box(0, 0, 2, 1)], index=["ab"], crs="EPSG:4326")
    found = pointroutes.by_article(_Store(), "XXX", units)
    assert found["ab"].code is None and "XX-AAA, XX-BBB" in found["ab"].text


def _answer(folder, name, asked, codes):
    folder.mkdir(exist_ok=True)
    rows = [{"item": {"value": f"http://www.wikidata.org/entity/{q}"}, **({"code": {"value": c}} if c else {})}
            for q, c in codes]
    (folder / name).write_text(json.dumps({"asked": asked, "bindings": rows}), encoding="utf-8")


def test_the_items_code_comes_from_the_newest_stored_answer(mirror, monkeypatch):
    planned, items = mirror / "planned", mirror / "items"
    _answer(planned, "units-XXX-Q9-2026-12-11.json", "2026-12-11", [("Q11", "XX-OLD"), ("Q12", "XX-BBB"), ("Q14", None)])
    _answer(planned, "units-YYY-Q9-2026-12-11.json", "2026-12-11", [("Q11", "YY-AAA")])
    _answer(items, "XXX-2026-12-12.json", "2026-12-12", [("Q11", "xx-aaa"), ("Q12", "XX-BBB"), ("Q12", "XX-TWO")])
    monkeypatch.setattr(pointroutes, "PLANNED_PULLS", planned)
    monkeypatch.setattr(pointroutes, "ITEM_PULLS", items)
    assert pointroutes.stored_codes("XXX")["Q11"] == ({"XX-AAA"}, "2026-12-12")
    found = pointroutes.by_item(_Store(), "XXX", UNITS)
    assert {unit: a.code for unit, a in found.items()} == {"a": "XX-AAA", "b": None, "c": None, "d": None}
    with pytest.raises(FileNotFoundError):
        pointroutes.stored_codes("ZZZ")


def test_natural_earths_polygon_is_the_units_where_each_holds_the_others_inner_point():
    archipelago = unary_union([box(0, 0, 1, 1), box(0, 2, 0.3, 2.9)])     # an isle the coarse map leaves out
    units = gpd.GeoDataFrame(geometry=[archipelago, box(4, 0, 6, 1), box(8, 0, 9, 1)], index=list("xyz"), crs="EPSG:4326")
    coarse = gpd.GeoDataFrame(geometry=[box(0, 0, 1, 0.98), box(4, 0, 4.9, 1)], index=["XX-X", "XX-Y"], crs="EPSG:4326")
    store = type("S", (), {"_iso_readers": lambda self: {"ne": lambda _iso3: coarse}})()
    found = pointroutes.by_natural_earth(store, "XXX", units)
    assert {unit: a.code for unit, a in found.items()} == {"x": "XX-X", "y": None, "z": None}


def test_the_three_are_routes_and_only_independent_ones_pair():
    routes = {name: secondlevel.reference_route(name, "ovt") for name in secondlevel.UNIT_POINTS}
    assert {name: set(r.reads) for name, r in routes.items()} == {
        "wp-point": {"Wikipedia"}, "wd-point": {"Wikidata", "Wikipedia"}, "ne-point": {"Natural Earth"}}
    secondlevel.check_routes((routes["wp-point"], routes["ne-point"]))
    with pytest.raises(ValueError, match="Wikipedia"):
        secondlevel.check_routes((routes["wp-point"], routes["wd-point"]))
    with pytest.raises(ValueError, match="Natural Earth"):
        secondlevel.check_routes((secondlevel.reference_route("ne", "ovt"), routes["ne-point"]))
