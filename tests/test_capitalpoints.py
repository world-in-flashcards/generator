"""Capital points from English Wikipedia: looked up by exact title (or the article a card's ``#why`` names, or its
P36 followup page), never searched; a disambiguation page, a missing page or an area's page gives no point; a
redirect is followed and written down; a ``{{coord}}`` in the wikitext stands in where the API has none; and every
point is cited ``wiki:en:<pageid>@<revid>``. All on fixtures: no network."""

from __future__ import annotations

from pathlib import Path

import pytest

from src import capitalpoints as cp
from src import wikipedia

SETTLEMENT_LEAD = "{{Infobox settlement\n| name = X\n| settlement_type = Town\n}}\n'''X''' is a town."


def _page(title, pageid, revid=100, lat=None, lon=None, categories=("Populated places in Anguilla",),
          disambiguation=False, redirected_from="", lead=SETTLEMENT_LEAD, coords=(), asked=None):
    return {"asked": asked or f"title:{title}", "missing": False, "title": title, "pageid": pageid, "revid": revid,
            "redirected_from": redirected_from, "disambiguation": disambiguation,
            "coordinates": [] if lat is None else [{"lat": lat, "lon": lon, "globe": "earth", "primary": True}],
            "categories": list(categories), "lead": lead, "coord_templates": list(coords), "content_revid": revid}


def _plan(capital, why="", followups=()):
    cells = {"capitalEng": capital, "#why": f"capitalEng: {why}" if why else ""}
    return cp.plan("AIA.13_1", cells, [{"pageid": str(p)} for p in followups])


# --- the exact-title rule ----------------------------------------------------------------------------

def test_a_why_title_counts_only_where_it_is_the_capitals_own():
    why = ("confirmed against wiki:en:67323@1360283098 (Geography of Anguilla) `[[The Valley, Anguilla|The Valley]]`; "
           "https://en.wikipedia.org/wiki/Districts_of_Anguilla https://en.wikipedia.org/wiki/The_Valley_(film)")
    assert cp.why_titles(why, "The Valley") == ["The Valley (film)", "The Valley, Anguilla"]
    assert cp.why_titles("https://en.wikipedia.org/wiki/St._George%27s,_Bermuda;", "St. George's") \
        == ["St. George's, Bermuda"]
    assert cp.why_titles("see [[Valley Road]] and https://en.wikipedia.org/wiki/Valley", "The Valley") == []


def test_names_capital_drops_one_disambiguator_and_nothing_else():
    assert cp.names_capital("Hamilton, Bermuda", "Hamilton")
    assert cp.names_capital("Matara (Cook Islands)", "Matara")
    assert cp.names_capital("hamilton", "Hamilton")              # the API's first-letter case
    assert not cp.names_capital("Hamilton Parish", "Hamilton")
    assert not cp.names_capital("New Hamilton", "Hamilton")


def test_the_exact_title_answers_where_the_why_names_no_article():
    p = _plan("Gamprin", why="named after its seat https://en.wikipedia.org/wiki/Municipalities_of_Liechtenstein")
    assert p["why"] == [] and p["title"] == "Gamprin"
    row = cp.decide(p, {"title:Gamprin": _page("Gamprin", 7, 11, 47.2, 9.5)})
    assert (row["status"], row["how"], row["title_used"], row["lat"], row["lon"]) == \
        (cp.POINT, cp.TITLE, "Gamprin", "47.200000", "9.500000")


def test_the_article_the_why_names_wins_over_the_bare_title():
    p = _plan("The Valley", why="`[[The Valley, Anguilla|The Valley]]`")
    cache = {"title:The Valley, Anguilla": _page("The Valley, Anguilla", 5, 9, 18.21, -63.05),
             "title:The Valley": _page("The Valley", 6, 9, 51.0, 0.0)}
    row = cp.decide(p, cache)
    assert (row["status"], row["title_used"], row["pageid"]) == (cp.POINT, "The Valley, Anguilla", 5)
    assert "title from #why" in row["note"]


def test_two_why_titles_naming_different_settlements_are_ambiguous():
    p = _plan("Hamilton", why="https://en.wikipedia.org/wiki/Hamilton,_Bermuda [[Hamilton, Ontario]]")
    cache = {"title:Hamilton, Bermuda": _page("Hamilton, Bermuda", 1, lat=32.3, lon=-64.8),
             "title:Hamilton, Ontario": _page("Hamilton, Ontario", 2, lat=43.3, lon=-79.9)}
    row = cp.decide(p, cache)
    assert row["status"] == cp.AMBIGUOUS and not row["lat"]


def test_a_split_capital_has_no_one_article():
    row = cp.decide(_plan("Gwangju / Muan / Suncheon"), {})
    assert row["status"] == cp.AMBIGUOUS and "split" in row["note"]


# --- what gives no point -----------------------------------------------------------------------------

def test_a_disambiguation_page_is_refused():
    p = _plan("Tripoli")
    row = cp.decide(p, {"title:Tripoli": _page("Tripoli", 3, lat=32.9, lon=13.2, disambiguation=True)})
    assert (row["status"], row["lat"], row["lon"]) == (cp.DISAMBIGUATION, "", "")
    assert "disambiguation" in row["note"]


def test_no_page_is_missing():
    row = cp.decide(_plan("Stake Bay"), {"title:Stake Bay": {"asked": "title:Stake Bay", "missing": True,
                                                             "title": "Stake Bay", "redirected_from": ""}})
    assert row["status"] == cp.MISSING and not row["lat"]


def test_a_districts_page_is_not_the_capitals_point():
    district = _page("Anse aux Pins", 4, lat=-4.68, lon=55.52, categories=("Districts of Seychelles",))
    row = cp.decide(_plan("Anse aux Pins"), {"title:Anse aux Pins": district})
    assert row["status"] == cp.NOT_A_SETTLEMENT and not row["lat"]
    assert "Districts of Seychelles" in row["note"] and "not taken" in row["note"]


def test_a_proper_noun_category_does_not_make_an_island_of_a_town():
    town = _page("Hope Town", 8, lat=26.5, lon=-77.0, categories=("Abaco Islands",))
    assert cp.settlement(town)[0]            # its settlement infobox decides
    assert not cp.settlement(_page("Willis Island", 9, categories=("Islands of the Coral Sea Islands Territory",)))[0]


def test_a_settlement_infobox_whose_type_is_an_area_is_refused():
    lead = "{{Infobox settlement | name = Grand Cay | settlement_type = [[Districts of the Bahamas|District]] }}"
    assert not cp.settlement(_page("Grand Cay", 1, categories=(), lead=lead))[0]
    lead = "{{Infobox settlement | name = P | type = [[List of towns in Cyprus|Town and Municipal District]] }}"
    assert cp.settlement(_page("Paralimni", 2, categories=(), lead=lead))[0]
    assert not cp.settlement(_page("Rock Sound", 3, categories=(), lead="{{Infobox magazine | name = R }}"))[0]


# --- a disambiguated #why title: the bare title is another place -------------------------------------

ABERDEEN_WHY = "the District Office's locality https://en.wikipedia.org/wiki/Aberdeen,_Hong_Kong"


def _aberdeen_cache(hong_kong_is_a_place: bool) -> dict:
    lead = ("{{Infobox Chinese | t = 香港仔 }}\n'''Aberdeen''' is an area on southwest [[Hong Kong Island]]."
            if hong_kong_is_a_place else "{{Infobox Chinese | t = 香港仔 }}\n'''Aberdeen''' is a harbour.")
    return {"title:Aberdeen, Hong Kong": _page("Aberdeen, Hong Kong", 23910387, 5, 22.2478, 114.1517,
                                               categories=("Urban areas of Hong Kong",), lead=lead),
            "pageid:23910387": _page("Aberdeen, Hong Kong", 23910387, 5, 22.2478, 114.1517, asked="pageid:23910387",
                                     categories=("Urban areas of Hong Kong",), lead=lead),
            "title:Aberdeen": _page("Aberdeen", 1, 7, 57.15, -2.11, categories=("Cities in Scotland",))}


def test_where_the_why_names_a_disambiguated_title_the_bare_title_is_never_asked():
    p = _plan("Aberdeen", why=ABERDEEN_WHY)
    assert (p["why"], p["exact"], cp.asked_titles(p)) == (["Aberdeen, Hong Kong"], "", ["Aberdeen, Hong Kong"])
    row = cp.decide(p, _aberdeen_cache(hong_kong_is_a_place=False))
    assert (row["status"], row["title_used"], row["lat"]) == (cp.NOT_A_SETTLEMENT, "Aberdeen, Hong Kong", "")
    assert "'Aberdeen' " not in row["note"] and "57.15" not in row["note"]
    # no #why title: the exact title is asked, as before
    assert cp.asked_titles(_plan("Aberdeen")) == ["Aberdeen"] and _plan("Aberdeen")["exact"] == "Aberdeen"
    # a #why naming the bare title itself keeps it
    assert cp.asked_titles(_plan("Aberdeen", why="[[Aberdeen]]")) == ["Aberdeen"]


def test_a_why_cite_by_page_id_to_a_disambiguated_title_drops_the_bare_title_too():
    p = _plan("Aberdeen", why="wiki:en:23910387@5")
    assert p["why"] == [] and p["why_ids"] == [23910387]
    row = cp.decide(p, _aberdeen_cache(hong_kong_is_a_place=False))
    assert (row["status"], row["title_used"], row["lat"]) == (cp.NOT_A_SETTLEMENT, "Aberdeen, Hong Kong", "")


def test_the_disambiguated_article_gives_its_own_point():
    row = cp.decide(_plan("Aberdeen", why=ABERDEEN_WHY), _aberdeen_cache(hong_kong_is_a_place=True))
    assert (row["status"], row["title_used"], row["pageid"], row["lat"], row["lon"]) == \
        (cp.POINT, "Aberdeen, Hong Kong", 23910387, "22.247800", "114.151700")


def test_fetch_never_asks_the_bare_title_where_the_why_names_a_disambiguated_one(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(wikipedia, "PAUSE_SECONDS", 0)
    notes = tmp_path / "regions.tsv"
    notes.write_text(f"\ufeffcode\tcapitalEng\t#why\nHKG.11_1\tAberdeen\tcapitalEng: {ABERDEEN_WHY}\n",
                     encoding="utf-8")
    asked: list[str] = []

    class Http:
        def get(self, url, params=None, headers=None, timeout=None):
            asked.extend((params.get("titles") or "").split("|"))
            return _Response({"query": {"pages": []}})

    cp.fetch(["HKG.11_1"], tmp_path, notes=notes, index=tmp_path / "none.tsv", http=Http(),
             mirror=tmp_path / "wikipedia", sleep=lambda seconds: None)
    assert [t for t in asked if t] == ["Aberdeen, Hong Kong"]


# --- an infobox that holds only the name: the lead decides -------------------------------------------

CHINESE = "{{Infobox Chinese\n| t = 元朗\n| j = jyun4 long5\n}}\n"


@pytest.mark.parametrize("lead, place", [
    (CHINESE + "'''Yuen Long''' is a town in the western north [[New Territories]], Hong Kong.", True),
    (CHINESE + "'''Tai Po''' is an [[List of areas of Hong Kong|area]] in the [[New Territories]] of Hong Kong.",
     True),
    (CHINESE + "[[File:MK.jpg|thumb|Night in [[Mong Kok]]]]\n'''Mong Kok''' (), also spelled '''Mongkok''', "
               "is an area in [[Kowloon]], [[Hong Kong]].", True),
    (CHINESE + "'''Wong Tai Sin''' or '''Huang Daxian''' () is a Chinese Taoist deity popular in [[Jinhua]].", False),
    (CHINESE + "'''Sha Tin District''' is one of the 18 [[districts of Hong Kong]].", False),
    (CHINESE + "'''Southern District''' is a district of Hong Kong.", False),
    (CHINESE + "'''Mai Po''' is a protected area in the New Territories.", False),
    (CHINESE + "'''Kowloon''' (九龍) lies north of the harbour.", False),
    ("{{Infobox saint | name = Wong Tai Sin }}\n" + CHINESE + "'''Wong Tai Sin''' is an area in Hong Kong.", False),
])
def test_under_infobox_chinese_the_leads_first_sentence_decides(lead, place):
    assert cp.settlement(_page("X", 1, categories=("Urban areas of Hong Kong",), lead=lead))[0] is place


def test_a_category_still_decides_before_the_lead():
    lead = CHINESE + "'''Islands''' is an area of Hong Kong."
    assert not cp.settlement(_page("Islands District", 1, categories=("Districts of Hong Kong",), lead=lead))[0]
    assert cp.settlement(_page("Tuen Mun", 2, categories=("Populated coastal places in Hong Kong",),
                               lead=CHINESE + "'''Tuen Mun''' or '''Castle Peak'''."))[0]


_CACHE = cp.DEST / cp.CACHE_FILE


@pytest.mark.skipif(not _CACHE.exists(), reason="the stored capital pages are not on this machine")
def test_the_stored_hong_kong_pages():
    cache = cp.read_cache()
    titles = ("Aberdeen, Hong Kong", "Wan Chai", "Mong Kok", "Sham Shui Po", "Tai Po", "Yuen Long")
    stored = {t: cache.get(f"title:{t}") for t in titles + ("Wong Tai Sin",)}
    if any(a is None for a in stored.values()):
        pytest.skip("a Hong Kong page is not in this cache")
    assert [t for t in titles if not cp.settlement(stored[t])[0]] == []
    assert not cp.settlement(stored["Wong Tai Sin"])[0]           # the deity's article
    row = cp.decide(_plan("Aberdeen", why=ABERDEEN_WHY), cache)
    assert (row["status"], row["title_used"]) == (cp.POINT, "Aberdeen, Hong Kong")
    assert abs(float(row["lat"]) - 22.25) < 0.05 and abs(float(row["lon"]) - 114.15) < 0.05


# --- redirects and followups -------------------------------------------------------------------------

def test_a_redirect_is_followed_and_written_down():
    page = _page("Kemps Bay", 12, 34, 24.1, -77.5, redirected_from="Kemp's Bay")
    row = cp.decide(_plan("Kemp's Bay"), {"title:Kemp's Bay": page})
    assert (row["status"], row["how"], row["title_used"]) == (cp.POINT, cp.REDIRECT, "Kemps Bay")
    assert "redirect \"Kemp's Bay\" -> 'Kemps Bay'" in row["note"]


def test_the_followup_page_answers_where_the_title_is_a_disambiguation_page():
    p = _plan("Trinity", followups=(77,))
    cache = {"title:Trinity": _page("Trinity", 1, disambiguation=True),
             "pageid:77": _page("Trinity, Saint Kitts and Nevis", 77, 5, 17.3, -62.8, asked="pageid:77")}
    row = cp.decide(p, cache)
    assert (row["status"], row["how"], row["pageid"]) == (cp.POINT, cp.FOLLOWUP, 77)


def test_a_followup_and_a_title_naming_different_settlements_are_ambiguous():
    p = _plan("Nicosia", followups=(2,))
    cache = {"title:Nicosia": _page("Nicosia", 1, lat=35.17, lon=33.36),
             "pageid:2": _page("Nicosia Municipality", 2, lat=35.18, lon=33.38, asked="pageid:2")}
    assert cp.decide(p, cache)["status"] == cp.AMBIGUOUS


def test_ask_titles_reads_the_apis_redirects(monkeypatch):
    monkeypatch.setattr(wikipedia, "PAUSE_SECONDS", 0)

    class Response:
        status_code = 200
        headers: dict = {}

        def __init__(self, payload):
            self.payload = payload

        def json(self):
            return self.payload

        def raise_for_status(self):
            pass

    class Http:
        def get(self, url, params=None, headers=None, timeout=None):
            assert url == "https://en.wikipedia.org/w/api.php" and params["coprimary"] == "primary"
            return Response({"query": {
                "normalized": [{"from": "kemp's_Bay", "to": "Kemp's Bay"}],
                "redirects": [{"from": "Kemp's Bay", "to": "Kemps Bay"}],
                "pages": [{"pageid": 12, "title": "Kemps Bay", "lastrevid": 34,
                           "coordinates": [{"lat": 24.1, "lon": -77.5, "primary": True, "globe": "earth"}],
                           "categories": [{"ns": 14, "title": "Category:Populated places in the Bahamas"}]},
                          {"title": "Nowhere Cay", "missing": True}]}})

    answers = cp.ask_titles(Http(), ["kemp's_Bay", "Nowhere Cay"])
    assert answers["kemp's_Bay"]["redirected_from"] == "Kemp's Bay"
    assert answers["kemp's_Bay"]["pageid"] == 12 and answers["kemp's_Bay"]["revid"] == 34
    assert answers["kemp's_Bay"]["categories"] == ["Populated places in the Bahamas"]
    assert answers["Nowhere Cay"]["missing"]


# --- {{coord}} in the wikitext -----------------------------------------------------------------------

@pytest.mark.parametrize("template, expected", [
    ("{{coord|18.2167|-63.05|display=inline,title}}", (18.2167, -63.05)),
    ("{{Coord|32|17|39|N|64|46|58|W|region:BM|display=inline,title}}", (32.294167, -64.782778)),
    ("{{coord|47|13|N|9|30|E|region:LI-03}}", (47.216667, 9.5)),
    ("{{coord|4.5|S|55.5|E}}", (-4.5, 55.5)),
    ("{{coord|10|20|N|200|0|E}}", None),                  # no longitude past 180
    ("{{coord|1|2|globe:moon}}", None),
])
def test_parse_coord(template, expected):
    got = cp.parse_coord(template)
    assert (got is None) == (expected is None)
    if expected:
        assert got == pytest.approx(expected, abs=1e-5)


def test_the_wikitext_stands_in_where_the_api_has_no_coordinates():
    templates = cp.coord_templates("{{Infobox settlement\n| coordinates = {{coord|32|17|N|64|47|W|display=inline}}\n}}"
                                   "\n==History==\n{{coord|1|2|display=inline}}")
    assert templates[0].startswith("coordinates=") and not templates[1].startswith("coordinates=")
    page = _page("Hamilton, Bermuda", 21, 99, coords=templates)
    row = cp.decide(_plan("Hamilton", why="https://en.wikipedia.org/wiki/Hamilton,_Bermuda"),
                    {"title:Hamilton, Bermuda": page})
    assert row["status"] == cp.POINT and (row["lat"], row["lon"]) == ("32.283333", "-64.783333")
    assert "infobox coordinates parameter" in row["note"]
    title_only = _page("Atai", 22, coords=["{{coord|-19.86|-157.71|display=title}}"])
    assert cp.wikitext_point(title_only) == ((-19.86, -157.71), "{{coord|...|display=title}}")
    assert cp.wikitext_point(_page("Atai", 22, coords=["{{coord|-19.86|-157.71|display=inline}}"]))[0] is None


def test_no_coordinates_anywhere_is_said():
    row = cp.decide(_plan("Ramallah"), {"title:Ramallah": _page("Ramallah", 44132)})
    assert row["status"] == cp.NO_COORDINATES and not row["lat"]


# --- the table, the reader and the cite --------------------------------------------------------------

def test_the_cite_and_the_reader(tmp_path: Path):
    rows = [cp.decide(_plan("Gamprin"), {"title:Gamprin": _page("Gamprin", 7, 1234, 47.2, 9.5)}),
            cp.decide(_plan("Tripoli"), {"title:Tripoli": _page("Tripoli", 3, disambiguation=True)})]
    rows[0]["code"], rows[1]["code"] = "LIE.3_1", "LBY.20_1"
    cp.write_table(rows, tmp_path)
    assert cp.cite(7, 1234) == "wiki:en:7@1234"
    point = cp.wikipedia_point("LIE.3_1", tmp_path)
    assert point["cite"] == "wiki:en:7@1234" and (point["lat"], point["lon"]) == (47.2, 9.5)
    assert "outside_km" not in point
    assert cp.wikipedia_point("LBY.20_1", tmp_path) is None
    assert cp.wikipedia_point("XXX", tmp_path) is None
    lines = (tmp_path / cp.TABLE_FILE).read_text(encoding="utf-8").splitlines()
    assert lines[0].split("\t") == list(cp.COLUMNS)
    assert [line.split("\t")[0] for line in lines[1:]] == ["LBY.20_1", "LIE.3_1"]    # sorted by code


def test_fetch_caches_and_a_rerun_asks_nothing(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(wikipedia, "PAUSE_SECONDS", 0)
    notes = tmp_path / "regions.tsv"
    notes.write_text("﻿code\tcapitalEng\t#why\nLIE.3_1\tGamprin\t\n", encoding="utf-8")
    calls = []

    class Response:
        status_code = 200
        headers: dict = {}

        def __init__(self, payload):
            self.payload = payload

        def json(self):
            return self.payload

        def raise_for_status(self):
            pass

    class Http:
        def get(self, url, params=None, headers=None, timeout=None):
            calls.append(params)
            if params.get("prop") == "revisions":
                return Response({"query": {"pages": [{"pageid": 7, "title": "Gamprin", "revisions": [
                    {"revid": 1234, "timestamp": "", "slots": {"main": {"content": SETTLEMENT_LEAD}}}]}]}})
            return Response({"query": {"pages": [{"pageid": 7, "title": "Gamprin", "lastrevid": 1234,
                                                  "coordinates": [{"lat": 47.2, "lon": 9.5, "primary": True}],
                                                  "categories": []}]}})

    mirror = tmp_path / "wikipedia"
    rows = cp.fetch(["LIE.3_1"], tmp_path, notes=notes, index=tmp_path / "none.tsv", http=Http(), mirror=mirror)
    assert rows[0]["status"] == cp.POINT and rows[0]["revid"] == 1234
    asked = len(calls)
    again = cp.fetch(["LIE.3_1"], tmp_path, notes=notes, index=tmp_path / "none.tsv", http=Http(), mirror=mirror)
    assert len(calls) == asked and again == rows
    assert cp.rebuild(tmp_path, notes=notes, index=tmp_path / "none.tsv") == rows
    # the revision the point cites is in the mirror, as a kept revision; no page file, no index
    held = wikipedia.stored_revision(mirror, "en", 7, 1234)
    assert held["wikitext"] == SETTLEMENT_LEAD and held["title"] == "Gamprin"
    assert sorted(p.relative_to(mirror).as_posix() for p in mirror.rglob("*")) == ["en", "en/7@1234.json"]
    assert cp.not_stored(tmp_path, mirror) == [] and cp.status(tmp_path, mirror)["cited_revisions_not_in_the_mirror"] == 0
    assert cp.not_stored(tmp_path, tmp_path / "empty") == ["LIE.3_1 wiki:en:7@1234"]


# --- the revision read is the revision cited, and it is stored ---------------------------------------

class _Response:
    status_code = 200
    headers: dict = {}

    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload

    def raise_for_status(self):
        pass


class _Wiki:
    """English Wikipedia with one page, 7 `Gamprin`: ``info`` is the revision the info query answers at,
    ``current`` the one its text is served at, ``served`` the revisions it serves by id."""

    def __init__(self, info, current, served=(), lat=47.2):
        self.info, self.current, self.served, self.lat, self.calls = info, current, set(served), lat, []

    def _text(self, revid):
        return SETTLEMENT_LEAD + f"\nrevision {revid}"

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append(params)
        if params.get("prop") == "revisions" and "revids" in params:
            revs = [{"revid": int(r), "timestamp": "", "slots": {"main": {"content": self._text(int(r))}}}
                    for r in params["revids"].split("|") if int(r) in self.served]
            return _Response({"query": {"pages": [{"pageid": 7, "title": "Gamprin", "revisions": revs}] if revs else []}})
        if params.get("prop") == "revisions":
            return _Response({"query": {"pages": [{"pageid": 7, "title": "Gamprin", "revisions": [
                {"revid": self.current, "timestamp": "", "slots": {"main": {"content": self._text(self.current)}}}]}]}})
        return _Response({"query": {"pages": [{"pageid": 7, "title": "Gamprin", "lastrevid": self.info,
                                              "coordinates": [{"lat": self.lat, "lon": 9.5, "primary": True}],
                                              "categories": []}]}})


def _fetch(tmp_path, http, **kwargs):
    notes = tmp_path / "regions.tsv"
    notes.write_text("\ufeffcode\tcapitalEng\t#why\nLIE.3_1\tGamprin\t\n", encoding="utf-8")
    return cp.fetch(["LIE.3_1"], tmp_path, notes=notes, index=tmp_path / "none.tsv", http=http,
                    mirror=tmp_path / "wikipedia", sleep=lambda seconds: None, **kwargs)


def test_a_page_edited_between_the_two_requests_is_read_at_the_revision_cited(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(wikipedia, "PAUSE_SECONDS", 0)
    http = _Wiki(info=1234, current=1300, served={1234})
    row = _fetch(tmp_path, http)[0]
    assert (row["status"], row["revid"], row["note"]) == (cp.POINT, 1234, "")
    held = wikipedia.stored_revision(tmp_path / "wikipedia", "en", 7, 1234)
    assert held["wikitext"].endswith("revision 1234") and held["fetched_by"] == wikipedia.BY_REVISION
    assert wikipedia.stored_revision(tmp_path / "wikipedia", "en", 7, 1300) is None
    assert cp.read_cache(tmp_path)["title:Gamprin"]["lead"].endswith("revision 1234")


def test_where_the_wiki_no_longer_serves_the_revision_the_one_read_is_cited(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(wikipedia, "PAUSE_SECONDS", 0)
    row = _fetch(tmp_path, _Wiki(info=1234, current=1300, served=()))[0]
    assert (row["status"], row["revid"]) == (cp.POINT, 1300) and "the API answered at revid 1234" in row["note"]
    assert wikipedia.stored_revision(tmp_path / "wikipedia", "en", 7, 1300)["wikitext"].endswith("revision 1300")
    answer = cp.read_cache(tmp_path)["title:Gamprin"]
    assert (answer["revid"], answer["content_revid"], answer["lastrevid"]) == (1300, 1300, 1234)
    assert cp.not_stored(tmp_path, tmp_path / "wikipedia") == []


def test_a_revision_the_mirror_holds_is_not_written_again_and_no_page_file_or_index_is_touched(tmp_path: Path):
    mirror = tmp_path / "wikipedia"
    page = {"title": "Gamprin", "revid": 1234, "timestamp": "t", "wikitext": "the mirror's own copy"}
    wikipedia._store_page(mirror, "en", 7, page, "", "2026-01-01")
    (mirror / "index.tsv").write_text("an index\n", encoding="utf-8")
    before = {p.name: p.read_bytes() for p in mirror.rglob("*") if p.is_file()}
    assert cp.keep_revision(mirror, 7, {**page, "wikitext": "fetched again"}, "2026-02-02") is None
    kept = cp.keep_revision(mirror, 7, {**page, "revid": 1300, "wikitext": "a later revision"}, "2026-02-02")
    assert kept == mirror / "en" / "7@1300.json"
    assert {p.name: p.read_bytes() for p in mirror.rglob("*") if p.is_file() and p != kept} == before
    assert wikipedia.stored_revision(mirror, "en", 7, 1234)["wikitext"] == "the mirror's own copy"
    assert wikipedia.stored_revision(mirror, "en", 7, 1300)["wikitext"] == "a later revision"


def test_a_refresh_keeps_the_cited_revision_and_the_answer_it_replaces(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(wikipedia, "PAUSE_SECONDS", 0)
    first = _fetch(tmp_path, _Wiki(info=1234, current=1234))[0]
    assert first["revid"] == 1234 and not (tmp_path / cp.REPLACED_FILE).exists()
    same = _fetch(tmp_path, _Wiki(info=1234, current=1234), refresh=True)[0]
    assert same == first and not (tmp_path / cp.REPLACED_FILE).exists()       # an identical answer replaces nothing
    second = _fetch(tmp_path, _Wiki(info=1300, current=1300, lat=47.3), refresh=True)[0]
    assert (second["revid"], second["lat"]) == (1300, "47.300000")
    mirror = tmp_path / "wikipedia"
    assert wikipedia.stored_revision(mirror, "en", 7, 1234)["wikitext"].endswith("revision 1234")   # the old cite resolves
    assert wikipedia.stored_revision(mirror, "en", 7, 1300)["wikitext"].endswith("revision 1300")
    import json
    replaced = [json.loads(line) for line in (tmp_path / cp.REPLACED_FILE).read_text(encoding="utf-8").splitlines()]
    assert [(a["asked"], a["revid"], a["coordinates"][0]["lat"]) for a in replaced] == [("title:Gamprin", 1234, 47.2)]
    assert cp.read_cache(tmp_path)["title:Gamprin"]["revid"] == 1300


def test_an_answer_cached_before_revisions_were_kept_is_decided_as_it_was():
    old = _page("Gamprin", 7, 1234, 47.2, 9.5)
    old["content_revid"] = 1250          # the wikitext was read a revision later, and the cite names lastrevid
    row = cp.decide(_plan("Gamprin"), {"title:Gamprin": old})
    assert (row["revid"], row["note"]) == (1234, "wikitext read at revid 1250")


# ------------------------------------------------------------- a city whose capital is the city itself

def test_a_city_whose_capital_is_itself_asks_no_p36_page():
    # Ruled 2026-12-24 by Jens Nordmark (@nordmarj): a prefecture-level city's P36 names a district within it,
    # never its capital.
    found = {"X": [{"scope": "X", "pageid": "7"}]}
    assert cp.city_itself({"category": "prefecture-level city"})
    assert not cp.city_itself({"category": "prefecture"}) and not cp.city_itself({})
    assert cp.followups_of("X", {"category": "prefecture-level city"}, found) == []
    assert cp.followups_of("X", {"category": "prefecture"}, found) == found["X"]
