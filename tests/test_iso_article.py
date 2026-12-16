"""English Wikipedia's ISO 3166-2 article read from the stored mirror (`src/isoarticle.py`), and the second-level route
that reads a unit's code through it (`secondlevel.ISO_ARTICLE`): the article's link, the stored page's id, the page's
item and the unit's Overture county, never a name."""
from __future__ import annotations

import json

import geopandas as gpd
import pytest
from shapely.geometry import box

from src import isoarticle, secondlevel

ARTICLE = """'''ISO 3166-2:XX''' is the entry for [[Xland]].

==Current codes==
===Divisions===
{| class="wikitable sortable"
|-
! Code
! Subdivision name
|-
| {{mono|XX-A}}
| lang="xx-Latn" | [[North Division|North]]
|-
| id="x" | {{mono|XX-B}} || [[File:Flag.svg]] [[South_Division#History|South]]
|}

===Districts===
{| class="wikitable"
|-
| XX-01
| lang="xx-Latn" | [[Alpha District|Alpha]]
| [[North Division|{{mono|A}}]]
|-
| XX-02
| [[Beta District (Xland)|Beta]]
|-
| XX-03
| [[gamma District]]
|-
| XX-04
| [[Delta District]]
|}

==Changes==
{| class="wikitable"
|-
| {{mono|XX-9Z}}
| [[Old region]]
|}
"""


def test_the_current_codes_are_read_with_the_first_article_link_after_each():
    links = isoarticle.code_links(ARTICLE, "XX")
    assert links == {"XX-A": ["North Division"], "XX-B": ["South Division"], "XX-01": ["Alpha District"],
                     "XX-02": ["Beta District (Xland)"], "XX-03": ["Gamma District"], "XX-04": ["Delta District"]}
    assert "XX-9Z" not in links                              # a deleted code, under Changes
    assert isoarticle.code_links(ARTICLE.replace("==Current codes==", "==Codes=="), "XX")["XX-9Z"] == ["Old region"]
    assert isoarticle.code_links(ARTICLE, "YY") == {}


def _mirror(tmp_path, article=ARTICLE):
    (tmp_path / "en").mkdir()
    (tmp_path / "en" / "100.json").write_text(json.dumps(
        {"wiki": "en", "title": "ISO 3166-2:XX", "pageid": "100", "revid": "7", "wikitext": article}), encoding="utf-8")
    tsv = lambda name, rows: (tmp_path / name).write_text("\n".join("\t".join(r) for r in rows) + "\n", encoding="utf-8")
    tsv("followup_index.tsv", [("scope", "kind", "wiki", "title", "pageid", "revid", "file", "why", "status"),
                               ("XXX", "iso3166-2", "en", "ISO 3166-2:XX", "100", "7", "en/100.json", "entry", "stored")])
    head = ("code", "country", "item", "wiki", "title", "pageid", "revid", "file", "why")
    tsv("planned_index.tsv", [head,
                              ("XX-01", "XXX", "Q1", "en", "Alpha District", "1", "1", "en/1.json", "english"),
                              ("XX-02", "XXX", "Q2", "en", "Beta District", "2", "1", "en/2.json", "english"),
                              ("XX-03", "XXX", "Q3", "en", "Gamma District", "3", "1", "en/3.json", "english"),
                              ("XX-03", "XXX", "Q33", "en", "Gamma District", "3", "1", "en/3.json", "english"),
                              ("XX-01", "XXX", "Q1", "xx", "Beta District (Xland)", "9", "1", "xx/9.json", "native")])
    tsv("index.tsv", [head, ("XX-A", "XXX", "Q10", "en", "North Division", "10", "1", "en/10.json", "english")])
    tsv("reader_index.tsv", [("scope", "kind", "wiki", "title", "pageid", "revid", "file", "why", "status",
                              "redirected_from"),
                             ("XX-04", "reader", "en", "Delta District", "4", "1", "en/4.json", "a page", "stored",
                              "")])
    return tmp_path


def test_links_resolve_to_stored_pages_and_their_items_and_the_rest_are_listed(tmp_path):
    root = _mirror(tmp_path)
    links, refused, cite = isoarticle.links("XXX", "XX", root)
    by_code = {link.code: link for link in links}
    assert cite == "wiki:en:100@7"
    assert by_code["XX-01"] == isoarticle.Link("XX-01", "Alpha District", "1", False, "Q1", revid="1")
    assert by_code["XX-A"].item == "Q10"
    assert by_code["XX-02"].pageid is None              # a redirect no stored row records; another wiki's title is not it
    assert by_code["XX-04"].pageid == "4" and by_code["XX-04"].item is None     # a page stored for no item
    assert refused == ["XX-03: `Gamma District` is the article of 2 items (Q3, Q33)"]


def test_a_redirect_the_mirror_records_is_followed(tmp_path):
    root = _mirror(tmp_path)
    with (root / "reader_index.tsv").open("a", encoding="utf-8") as handle:
        handle.write("XX-02\treader\ten\tBeta District\t2\t1\ten/2.json\ta page\tstored\tBeta District (Xland)\n")
    by_code = {link.code: link for link in isoarticle.links("XXX", "XX", root)[0]}
    assert by_code["XX-02"] == isoarticle.Link("XX-02", "Beta District (Xland)", "2", True, "Q2", revid="1")


def test_a_country_with_no_stored_article_is_refused(tmp_path):
    root = _mirror(tmp_path)
    with pytest.raises(LookupError, match="0 stored ISO 3166-2 articles for YYY"):
        isoarticle.stored_article("YYY", root)


# --- the route --------------------------------------------------------------------------------------------------------

class _Store:
    def __init__(self, items):
        self.counties = gpd.GeoDataFrame({"division": list(items), "wikidata": list(items.values())},
                                         index=list(items), crs="EPSG:4326",
                                         geometry=[box(i, 0, i + 1, 1) for i in range(len(items))])

    def alpha3_to_alpha2(self):
        return {"XXX": "XX"}

    def admin2_ovt(self, iso3):
        return self.counties


def test_the_route_reads_the_code_whose_link_reaches_the_units_item(monkeypatch):
    monkeypatch.setattr(isoarticle, "links", lambda iso3, alpha2, root=None: ([
        isoarticle.Link("XX-01", "Alpha District", "1", False, "Q1"),
        isoarticle.Link("XX-02", "Beta District (Xland)", "2", True, "Q2"),
        isoarticle.Link("XX-05", "Epsilon District", None, False, None)], [], "wiki:en:100@7"))
    store = _Store({"a": "Q1", "b": "Q2", "c": "Q3"})
    route = secondlevel.reference_route(secondlevel.ISO_ARTICLE)
    assert route.reads == {"Wikipedia", "Overture"}
    answers = route.find(store, "XXX", store.counties)
    assert answers["a"].code == "XX-01" and "`Alpha District` (wiki:en:1)" in answers["a"].text
    assert "links from the code XX-01" in answers["a"].text and "redirect" not in answers["a"].text
    assert answers["b"].code == "XX-02" and answers["b"].text.endswith(
        "has the article wiki:en:2, which English Wikipedia's ISO 3166-2:XX article (wiki:en:100@7) links from the code "
        "XX-02 through the redirect `Beta District (Xland)` (as the mirror records)")
    assert answers["c"].code is None and "names Q3, whose article 0 rows" in answers["c"].text
    assert "links no stored page resolves: XX-05 `Epsilon District`" in answers["c"].text


def test_the_route_stands_beside_gn2_wd_and_never_beside_another_route_through_overture():
    route = secondlevel.reference_route(secondlevel.ISO_ARTICLE)
    secondlevel.check_routes([route, secondlevel.reference_route(secondlevel.POINT_ITEMS)])
    with pytest.raises(ValueError, match="both read their codes from Overture"):
        secondlevel.check_routes([route, secondlevel.reference_route(secondlevel.COUNTY_ITEM_CODES)])
    assert secondlevel.ISO_ARTICLE in secondlevel.OTHER_REFERENCES


# --- the action API's stored answers ------------------------------------------------------------------------------------

def _answer(tmp_path, day="2026-12-15"):
    """The shape `resolve` stores: the titles asked and the API's answers as received."""
    answers = tmp_path / "iso_links"
    answers.mkdir(exist_ok=True)
    (answers / f"XXX-{day}.json").write_text(json.dumps({"asked": day, "wiki": "en", "titles": [
        "Beta District (Xland)", "Lost District"], "answers": [{"batchcomplete": True, "query": {
            "redirects": [{"from": "Beta District (Xland)", "to": "Beta District"}],
            "pages": [{"pageid": 2, "ns": 0, "title": "Beta District"},
                      {"ns": 0, "title": "Lost District", "missing": True}]}}]}), encoding="utf-8")
    return answers


def test_a_link_no_stored_row_resolves_is_followed_through_the_apis_stored_answer(tmp_path):
    root = _mirror(tmp_path)
    assert isoarticle.to_resolve("XXX", "XX", root) == ["Beta District (Xland)", "South Division"]
    answers = _answer(tmp_path)
    api, asked = isoarticle.answered("XXX", answers)
    assert asked == "2026-12-15" and api["Lost District"] == {"missing": True, "title": "Lost District"}
    by_code = {link.code: link for link in isoarticle.links("XXX", "XX", root, answers)[0]}
    assert by_code["XX-02"] == isoarticle.Link("XX-02", "Beta District (Xland)", "2", True, "Q2", "2026-12-15", "1")
    assert by_code["XX-01"].answered == ""                       # resolved by the mirror's own rows
    assert isoarticle.answered("YYY", answers) == ({}, "")


def test_resolve_stores_the_answer_as_received_and_never_overwrites_one(tmp_path):
    asked = []
    path = isoarticle.resolve("XXX", ["Beta District (Xland)"], "2026-12-15",
                              ask=lambda batch: asked.append(batch) or {"query": {"pages": []}}, dest=tmp_path)
    assert path == tmp_path / "XXX-2026-12-15.json" and asked == [["Beta District (Xland)"]]
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "asked": "2026-12-15", "wiki": "en", "titles": ["Beta District (Xland)"], "answers": [{"query": {"pages": []}}]}
    with pytest.raises(FileExistsError):
        isoarticle.resolve("XXX", ["Beta District (Xland)"], "2026-12-15", ask=lambda batch: {}, dest=tmp_path)
    with pytest.raises(ValueError, match="no title"):
        isoarticle.resolve("XXX", [], "2026-12-15", ask=lambda batch: {}, dest=tmp_path)


# --- a unit lying in its county -----------------------------------------------------------------------------------------

def _frame(boxes: dict) -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(index=list(boxes), geometry=list(boxes.values()), crs="EPSG:4326")


def test_a_contained_match_asks_only_the_units_share_and_each_the_others_best():
    # The unit lies wholly in a county half again its size (river channels and sea the unit leaves out); a second
    # unit lies 80% in a county; a third shares its county with a larger unit, the county's best match.
    units = _frame({"in": box(0, 0, 1, 1), "part": box(10, 0, 11, 1), "small": box(20, 0, 20.4, 1),
                    "large": box(20.4, 0, 21, 1)})
    counties = _frame({"wide": box(-0.2, 0, 1.3, 1), "off": box(10.2, 0, 11.2, 1), "shared": box(20, 0, 21, 1)})
    strict, why = secondlevel._mutual(units, counties)
    assert "in" not in strict and "and wide 66.7% in the unit" in why["in"]
    contained, why = secondlevel._mutual(units, counties, contained=True)
    assert contained["in"][0] == "wide" and contained["in"][1] == pytest.approx(1.0)
    assert contained["large"][0] == "shared"                     # wholly in, and the county's best match
    assert "part" not in contained and "small" not in contained and "whose own best match is large" in why["small"]


def test_only_the_iso_article_route_joins_a_unit_lying_in_its_county(monkeypatch):
    units = _frame({"in": box(0, 0, 1, 1)})

    class Store:
        def alpha3_to_alpha2(self):
            return {"XXX": "XX"}

        def admin2_ovt(self, iso3):
            frame = _frame({"wide": box(-0.2, 0, 1.3, 1)})
            frame["wikidata"] = ["Q1"]
            return frame

    monkeypatch.setattr(isoarticle, "links", lambda iso3, alpha2, root=None: (
        [isoarticle.Link("XX-01", "Alpha District", "1", False, "Q1")], [], "wiki:en:100@7"))
    (answer,) = secondlevel.reference_route(secondlevel.ISO_ARTICLE).find(Store(), "XXX", units).values()
    assert answer.code == "XX-01"
    assert "the unit lying 100.0% in the county, the county 66.7% in the unit, each the other's best match" in answer.text
    found, missing = secondlevel._county_items(Store(), "XXX", units)
    assert found == {} and "no mutual match of 90%" in missing["in"]


def test_a_link_cites_its_pages_revision_and_the_stored_file_decides_between_two(tmp_path):
    root = _mirror(tmp_path)
    (root / "en" / "1.json").write_text(json.dumps({"wiki": "en", "pageid": "1", "revid": "5"}), encoding="utf-8")
    with open(root / "index.tsv", "a", encoding="utf-8") as fh:            # fetched again under the main index
        fh.write("XX-01\tXXX\tQ1\ten\tAlpha District\t1\t5\ten/1.json\tenglish\n")
    revs = isoarticle.page_revisions("en", root)
    assert revs["1"] == "5" and revs["10"] == "1"
    by_code = {link.code: link for link in isoarticle.links("XXX", "XX", root)[0]}
    assert by_code["XX-01"].page == "wiki:en:1@5"
    assert isoarticle.Link("XX-09", "Lost", "9", False, None).page == "wiki:en:9"
