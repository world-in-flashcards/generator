"""A second level's codes read from the country's ISO 3166-2 article (`src/isolinks.py`, `secondlevel.ARTICLE_LINKS`),
a tier of several kinds categorised by the register in one run, codes held for a person's ruling, and the parent of a
county Overture gives no region. All on small inputs: a mirror of three pages and a country of four counties."""

import json

import geopandas as gpd
import pytest
from shapely.geometry import box

from src import isolinks, judgements, secondlevel
from src.codes import Level, RegionCode

A, B, C, D = (f"{letter * 8}-0000-4000-8000-{letter * 12}" for letter in "abcd")

ARTICLE = """{{Short description|Entry for Morocco in ISO 3166-2}}
===Regions===
{| class="wikitable sortable"
|-
! Code
! Subdivision name
|-
| MA-09
| lang="ar-Latn" | [[Souss-Massa]]
| {{lang|ar|x}}
|}
===Provinces and prefectures===
{| class="wikitable sortable"
|-
! Code
! Subdivision name
! Subdivision category
|-
| {{mono|MA-TIZ}}
| lang="ar-Latn" | [[Tiznit Province|Tiznit]]
| province
|-
| {{mono|MA-BEM}}
| lang="ar-Latn" | {{sort|Beni Mellal|[[Béni-Mellal Province|Béni Mellal]]}}
| province
|-
| {{mono|MA-AGD}}
| lang="ar-Latn" | [[Agadir|Agadir-Ida-Ou-Tanane]]
| prefecture
|-
| {{mono|MA-XXX}}
| no link at all
| province
|}
"""

INDEX_HEAD = "code\tcountry\titem\twiki\ttitle\tpageid\trevid\tfile\twhy"
FOLLOWUP_HEAD = "scope\tkind\twiki\ttitle\tpageid\trevid\tfile\twhy\tstatus"


def _mirror(tmp_path, answers=True):
    """A mirror holding the article, the units' own articles under their items, and the API's answer on two links."""
    (tmp_path / "en").mkdir()
    (tmp_path / "en" / "1.json").write_text(json.dumps({
        "wiki": "en", "title": "ISO 3166-2:MA", "pageid": 1, "revid": 11, "wikitext": ARTICLE}), encoding="utf-8")
    (tmp_path / "followup_index.tsv").write_text(
        FOLLOWUP_HEAD + "\nMAR\tiso3166-2\ten\tISO 3166-2:MA\t1\t11\ten/1.json\tthe entry\tstored\n", encoding="utf-8")
    (tmp_path / "planned_index.tsv").write_text("\n".join([
        INDEX_HEAD,
        # The code column is Wikidata's P300 and never read: MA-WRONG would be refused if it were.
        "MA-WRONG\tMAR\tQ1\ten\tTiznit Province\t100\t1001\ten/100.json\tenglish",
        "MA-BEM\tMAR\tQ2\ten\tBeni Mellal Province\t200\t2001\ten/200.json\tenglish",
        "MA-AGD\tMAR\tQ3\ten\tAgadir-Ida Ou Tanane Prefecture\t300\t3001\ten/300.json\tenglish",
        "MA-BEM\tMAR\tQ2\tar\tx\t9\t9\tar/9.json\tnative"]) + "\n", encoding="utf-8")
    resolved = tmp_path / "iso_links"
    if answers:
        resolved.mkdir()
        (resolved / "MAR-2026-12-15.json").write_text(json.dumps({
            "asked": "2026-12-15", "wiki": "en", "titles": ["Béni-Mellal Province", "Agadir"],
            "answers": [{"query": {
                "redirects": [{"from": "Béni-Mellal Province", "to": "Beni Mellal Province"}],
                "pages": [{"title": "Beni Mellal Province", "pageid": 200}, {"title": "Agadir", "pageid": 400}]}}]}),
            encoding="utf-8")
    return tmp_path, resolved


class _Store:
    """Four Overture counties of Morocco, each naming an item; the fourth names none."""

    def __init__(self, items=("Q1", "Q2", "Q3", "")):
        self.counties = gpd.GeoDataFrame({"division": [A, B, C, D], "wikidata": list(items)}, index=[A, B, C, D],
                                         crs="EPSG:4326", geometry=[box(x, 30, x + 1, 31) for x in range(4)])

    def alpha3_to_alpha2(self):
        return {"MAR": "MA"}

    def admin2_ovt(self, iso3):
        return self.counties


# --- the article's rows ------------------------------------------------------------------------------------------------

def test_the_articles_rows_give_each_code_its_name_cells_first_link():
    links = isolinks.table_links(ARTICLE, "MA")
    assert links == [isolinks.Link("MA-09", "Souss-Massa"), isolinks.Link("MA-TIZ", "Tiznit Province"),
                     isolinks.Link("MA-BEM", "Béni-Mellal Province"), isolinks.Link("MA-AGD", "Agadir")]
    assert isolinks.normalised("tiznit_Province#History") == "Tiznit Province"


def test_the_stored_article_is_found_through_the_followup_index(tmp_path):
    dest, _ = _mirror(tmp_path)
    page, text = isolinks.stored_article("MAR", dest)
    assert page == isolinks.Page("ISO 3166-2:MA", 1, 11) and page.cite == "wiki:en:1@11" and "MA-TIZ" in text
    with pytest.raises(LookupError, match="no ISO 3166-2 article for ESP"):
        isolinks.stored_article("ESP", dest)


# --- the route ---------------------------------------------------------------------------------------------------------

def test_a_unit_takes_the_code_whose_link_reaches_its_own_article(tmp_path):
    dest, resolved = _mirror(tmp_path)
    store = _Store()
    got = isolinks.find(store, "MAR", store.counties, dest, resolved)
    # A link to the article itself; a redirect followed through the stored answer, by its page id.
    assert got[A].code == "MA-TIZ" and "links `Tiznit Province` for MA-TIZ" in got[A].text
    assert "wiki:en:100@1001" in got[A].text and "ISO 3166-2:MA` (wiki:en:1@11)" in got[A].text
    assert got[B].code == "MA-BEM"
    assert ("links `Béni-Mellal Province` for MA-BEM, a redirect to `Beni Mellal Province` (page 200, resolved "
            "2026-12-15)") in got[B].text
    # A link to the city's article reaches another page than the prefecture's: nothing.
    assert got[C].code is None and "no link of the ISO 3166-2 article" in got[C].text
    assert got[D].code is None and "names no Wikidata item" in got[D].text


def test_a_redirect_with_no_stored_answer_gives_nothing(tmp_path):
    dest, resolved = _mirror(tmp_path, answers=False)
    store = _Store()
    got = isolinks.find(store, "MAR", store.counties, dest, resolved)
    assert got[A].code == "MA-TIZ" and got[B].code is None


def test_two_codes_reaching_one_page_give_neither(tmp_path):
    dest, resolved = _mirror(tmp_path)
    (dest / "en" / "1.json").write_text(json.dumps({
        "wiki": "en", "title": "ISO 3166-2:MA", "pageid": 1, "revid": 11,
        "wikitext": ARTICLE.replace("[[Agadir|", "[[Tiznit Province|")}), encoding="utf-8")
    store = _Store()
    got = isolinks.find(store, "MAR", store.counties, dest, resolved)
    assert got[A].code is None and "the links of MA-AGD, MA-TIZ all reach" in got[A].text


def test_the_route_reads_wikipedia_and_pairs_with_the_items_own_code():
    route = secondlevel.reference_route(secondlevel.ARTICLE_LINKS, "ovt")
    assert route.name == "ovt2-iso" and route.reads == frozenset({"Wikipedia"})
    secondlevel.check_routes([secondlevel.reference_route(secondlevel.COUNTY_ITEM_CODES, "ovt"), route])
    # On a tier another dataset draws, the county is joined on geometry: Overture is read too.
    assert secondlevel.reference_route(secondlevel.ARTICLE_LINKS, "gadm").reads == {"Wikipedia", "Overture"}
    assert "ovt2-iso" in secondlevel.OTHER_REFERENCES


def test_resolve_stores_the_answers_as_received(tmp_path):
    asked = []

    def ask(batch):
        asked.append(list(batch))
        return {"query": {"redirects": [{"from": "Béni-Mellal Province", "to": "Beni Mellal Province"}],
                          "pages": [{"title": "Beni Mellal Province", "pageid": 200},
                                    {"title": "Nowhere", "missing": True}]}}

    path = isolinks.resolve("MAR", ["Béni-Mellal Province", "Nowhere"], "2026-12-15", ask=ask, dest=tmp_path)
    assert path.name == "MAR-2026-12-15.json" and asked == [["Béni-Mellal Province", "Nowhere"]]
    got, day = isolinks.resolved("MAR", tmp_path)
    assert day == "2026-12-15"
    assert got == {"Béni-Mellal Province": {"title": "Beni Mellal Province", "pageid": 200,
                                            "redirected_from": "Béni-Mellal Province"},
                   "Nowhere": {"missing": True, "title": "Nowhere"}}
    with pytest.raises(ValueError, match="no title"):
        isolinks.resolve("MAR", [], "2026-12-15", ask=ask, dest=tmp_path)


def test_only_the_links_the_mirror_holds_no_page_of_are_asked(tmp_path):
    dest, _ = _mirror(tmp_path)
    assert isolinks.to_resolve("MAR", "MA", dest) == ["Souss-Massa", "Béni-Mellal Province", "Agadir"]


# --- the tier measured: categories by the register, held codes, parents by geometry ------------------------------------

@pytest.fixture
def _no_rows(monkeypatch):
    monkeypatch.setattr(secondlevel, "units", lambda: {})
    monkeypatch.setattr(secondlevel, "gaps", lambda: {})
    monkeypatch.setattr(judgements, "provisional_units", lambda notes=None: {})
    monkeypatch.setattr(judgements, "ruled_units", lambda notes=None: {})


class _Tier(_Store):
    """The four counties under two region cards; Overture's region of a county is never asked."""

    def __init__(self):
        super().__init__()
        self.counties["region"] = ["MA-09", "MA-09", "", "MA-11"]       # the third has none, as MA-ESM

    def subdivision_source(self, iso3):
        return "gb"

    def adm1_codes(self, iso3, source):
        return [RegionCode(value=v, level=Level.ADM1, country="MAR") for v in ("MA-09", "MA-11")]

    def subdivision_frame(self, iso3):
        return gpd.GeoDataFrame(index=["MA-09", "MA-11"], crs="EPSG:4326",
                                geometry=[box(-0.5, 29, 2, 32), box(2, 29, 5, 32)])


def _routes(codes):
    def route(name, reads):
        return secondlevel.Route(name, frozenset({reads}), lambda store, iso3, units: {
            u: secondlevel.Answer(codes.get(u), f"{name} reads {codes.get(u)}") for u in units.index})
    return [route("one", "Wikidata"), route("two", "Wikipedia")]


def test_each_unit_takes_the_registers_category_in_one_run(_no_rows):
    codes = {A: "MA-TIZ", B: "MA-BEM", C: "MA-AGD", D: "MA-ESM"}
    rows, _gaps, left_out = secondlevel.measure_tier(_Tier(), "MAR", "", _routes(codes), dataset="ovt",
                                                     register_categories=True)
    assert {r["code"]: r["category"] for r in rows} == {"MA-TIZ": "province", "MA-BEM": "province",
                                                       "MA-AGD": "prefecture", "MA-ESM": "province"}
    why = {r["code"]: r["#why"] for r in rows}
    assert "Its category is prefecture, the ISO 3166-2 register's category of MA-AGD." in why["MA-AGD"]
    # --category-for still wins over the register.
    rows, _, _ = secondlevel.measure_tier(_Tier(), "MAR", "", _routes(codes), dataset="ovt",
                                          categories={"MA-AGD": "city"}, register_categories=True)
    assert {r["code"]: r["category"] for r in rows}["MA-AGD"] == "city"
    assert left_out == []


def test_a_county_with_no_region_takes_its_parent_by_geometry(_no_rows):
    rows, _, _ = secondlevel.measure_tier(_Tier(), "MAR", "province", _routes({C: "MA-AGD", D: "MA-ESM"}),
                                          dataset="ovt")
    assert {r["code"]: r["parent"] for r in rows} == {"MA-AGD": "MA-11", "MA-ESM": "MA-11"}


def test_a_held_code_is_left_out_with_what_the_routes_gave():
    rows = [{"code": "MA-INE", "unit": A, "#why": "Overture county a, coded MA-INE by two routes that agree: one; and "
                                                  "two. The ISO 3166-2 register holds MA-INE. The unit lies"},
            {"code": "MA-TIZ", "unit": B, "#why": "x"}]
    kept, out = secondlevel.held_back(rows, ["earlier"], {"MA-INE", "MA-TNG"})
    assert [r["code"] for r in kept] == ["MA-TIZ"]
    assert out == ["earlier",
                   f"{A}: MA-INE is held for a person's ruling (--hold); the two routes agree: one; and two",
                   "MA-TNG: held for a person's ruling (--hold), and no unit of this measurement has the code"]
    assert secondlevel.held_back(rows, [], set()) == (rows, [])
