"""Heraldry of the World's pages, stored as text a reading can cite.

No test reaches the network: the wiki's API and robots.txt are small fakes, the clock and the sleep
are counters. The index, the joins, the plan and the applier's page lookup are the real code over
files in a temporary directory.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from src import datasets, fotw, hotw, notedata, reading

CHALLENGE_PAGE = (b'<!doctype html><html><head><meta name="onehop-proof-of-work-id" content="x">'
                  b'<title>POW</title><script>/* work */</script></head><body></body></html>')


def api_page(title: str, pageid: int, revid: int, html: str, links=(), wikitext: str = "") -> bytes:
    return json.dumps({"parse": {"title": title, "pageid": pageid, "revid": revid, "displaytitle": title,
                                 "text": html, "wikitext": wikitext,
                                 "links": [{"ns": 0, "title": t, "exists": True} for t in links]}}).encode()


def api_list(category: str, pageid: int, members) -> bytes:
    return json.dumps({"batchcomplete": True, "query": {
        "pages": [{"pageid": pageid, "ns": 14, "title": category}],
        "categorymembers": [{"pageid": 900 + i, "ns": 0, "title": t} for i, t in enumerate(members)]}}).encode()


# A country page as the wiki writes one: its own text offers the lists; a template (`{{ke}}`) adds the site's
# navigation, which the API reports among the page's links and the wikitext does not hold.
KENYA_TEXT = """<center><b>KENYA</b></center>
{|
|The [[National Arms of Kenya]]
|}
==Administrative division==
Kenya is divided into 47 counties. I have seen arms of [[Mombasa]].
==Heraldry==
* [[:Category:Kenyan Regions|Historical provinces]]
* [[:Category:Kenyan Counties|Counties]]
* [[:Category:Kenyan Towns|Towns]]
* [[:Category:Kenyan_Municipalities_A|A]] | [[:Category:Kenyan_Municipalities_B|B]]
* [[Military heraldry of Kenya]]
==Heraldic collector's items==
* [[Kenya (stamps)|Heraldic stamps]]
{{ke}}
[[Category:Kenya]]
"""
KENYA = api_page("Kenya", 101, 5001, "<div><p>Heraldry of Kenya.</p><p>See the counties.</p></div>",
                 ["Contact", "Heraldry of the World", "Kenya (stamps)", "Military heraldry of Kenya", "Mombasa",
                  "National Arms of Kenya", "Uganda"], KENYA_TEXT)
COUNTIES = api_list("Category:Kenyan Counties", 102, ["Nairobi County", "Baringo County"])
KENYA_LIST = "Category:Kenyan Counties"
COUNTY = [(frozenset({"county"}), 2)]                  # the deck's one level in the test country: two counties
NAIROBI = api_page("Nairobi County", 103, 5003,
                   "<p>Arms of Nairobi County. Official blazon unknown. ISO 3166-2: KE-30.</p>"
                   '<img src="/heraldrywiki/images/n.jpg">')
BARINGO = api_page("Baringo County", 104, 5004, "<p>The arms were granted in 2014.</p>")
MISSING = json.dumps({"error": {"code": "missingtitle", "info": "The page you specified doesn't exist."}}).encode()
ROBOTS_OK = b"User-agent: *\nDisallow: /heraldrywiki/index.php?title=Special:\nAllow: /\n"


class Resp:
    def __init__(self, status: int, content: bytes = b"", kind: str = "application/json; charset=utf-8",
                 headers: dict | None = None):
        self.status_code, self.content = status, content
        self.headers = {"Content-Type": kind, **(headers or {})}

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")


class Http:
    """URL -> responses (the last repeated); every request recorded."""

    def __init__(self, routes: dict):
        self.routes, self.asked = routes, []

    def get(self, url, headers=None, timeout=None):
        self.asked.append(url)
        if url == hotw.ROBOTS:
            got = self.routes.get("robots", Resp(200, ROBOTS_OK, "text/plain"))
        elif not url.startswith(hotw.API + "?"):
            got = self.routes.get(url, Resp(404, b"<html>not found</html>", "text/html"))
        else:
            query = parse_qs(urlparse(url).query)
            title = hotw.norm_title((query.get("page") or query.get("cmtitle") or query.get("meta"))[0])
            got = self.routes.get(title, Resp(200, MISSING))
        if isinstance(got, list):
            return got.pop(0) if len(got) > 1 else got[0]
        return got


def net(routes: dict, delay: float = 5.0, cap: int | None = None, log=lambda m: None):
    http = Http(routes)
    clock = iter(range(0, 10_000_000, 1))
    slept = []
    n = hotw.Net(http=http, delay=delay, sleep=slept.append, clock=lambda: next(clock), log=log, cap=cap)
    return n, http, slept


def regions(*codes, **iso_to_code) -> fotw.Regions:
    r = fotw.Regions()
    for code in codes:
        r.by_country.setdefault(notedata.country_of(code), []).append(code)
    r.iso_to_code = {k.replace("_", "-"): v for k, v in iso_to_code.items()}
    return r


# ---------------------------------------------------------------------------- titles from URLs

@pytest.mark.parametrize("url, title", [
    ("https://www.heraldry-wiki.com/heraldrywiki/index.php?title=M%C3%B8re_og_Romsdal", "Møre og Romsdal"),
    ("heraldry-wiki.com/heraldrywiki/wiki/Ta%27_Xbiex", "Ta' Xbiex"),
    ("https://www.heraldry-wiki.com/wiki/Liep%C4%81ja", "Liepāja"),
    ("http://www.ngw.nl/heraldrywiki/index.php?title=Rogaland", "Rogaland"),
    ("https://www.heraldry-wiki.com/heraldrywiki/index.php/Archdiocese_of_Mechelen-Brussel",
     "Archdiocese of Mechelen-Brussel"),
    ("https://www.heraldry-wiki.com/heraldrywiki/index.php?title=Dagestan&amp;oldid=1", "Dagestan"),
    ("http://www.ngw.nl/int/nor/o/oslo.htm", None),                  # the pre-wiki site names no title
    ("https://www.heraldry-wiki.com/heraldrywiki/index.php?title=File:Kenya.jpg", None),
    ("https://www.crwflags.com/fotw/flags/ke.html", None),
])
def test_a_url_names_a_title_only_on_the_wiki_in_its_main_namespace(url, title):
    assert hotw.title_from_url(url) == title


def test_wikitext_citations_are_read_in_order_and_once():
    text = ("[https://www.heraldry-wiki.com/heraldrywiki/wiki/Steiermark Heraldry of the World] and "
            "[http://www.ngw.nl/heraldrywiki/index.php?title=Steiermark again] [http://www.ngw.nl/int/x.htm]"
            " {{cite web|url=https://www.heraldry-wiki.com/heraldrywiki/index.php?title=Tirol|title=T}}")
    assert hotw.titles_in_wikitext(text) == ["Steiermark", "Tirol"]
    # a template set straight after the URL is no part of the title
    assert hotw.titles_in_wikitext(
        "https://www.heraldry-wiki.com/heraldrywiki/index.php?title=Oost-Vlaanderen{{Dode link|datum=2020}}"
    ) == ["Oost-Vlaanderen"]


# ---------------------------------------------------------------------------- the Wikipedia join

def test_a_title_two_codes_cite_is_neither_and_a_tie_within_one_code_is_none():
    rows = [
        {"code": "NO-11", "wiki": "en", "pageid": "1", "hotw_title": "Rogaland"},
        {"code": "NO-15", "wiki": "en", "pageid": "2", "hotw_title": "Møre og Romsdal"},
        {"code": "NO-15", "wiki": "nn", "pageid": "3", "hotw_title": "Møre og Romsdal"},
        {"code": "NO-15", "wiki": "nn", "pageid": "3", "hotw_title": "Ålesund"},
        {"code": "GB-WLS", "wiki": "en", "pageid": "4", "hotw_title": "Cardiff"},
        {"code": "GB-SCT", "wiki": "en", "pageid": "5", "hotw_title": "Cardiff"},
        {"code": "AUT.6_1", "wiki": "en", "pageid": "6", "hotw_title": "Steiermark"},
        {"code": "AUT.6_1", "wiki": "de", "pageid": "7", "hotw_title": "Graz"},
    ]
    ok, ambiguous = hotw.wiki_titles(rows)
    assert ok == {"Rogaland": {"NO-11"}, "Møre og Romsdal": {"NO-15"}}
    assert ambiguous["Cardiff"] == {"GB-WLS", "GB-SCT"} and "Steiermark" in ambiguous and "Graz" in ambiguous


def test_only_a_codes_own_pages_are_read_from_the_mirror(tmp_path):
    mirror = tmp_path / "wiki"
    (mirror / "p").mkdir(parents=True)
    pages = {"a.json": "see [https://www.heraldry-wiki.com/heraldrywiki/wiki/Yemen HotW]",
             "b.json": "[http://www.ngw.nl/heraldrywiki/index.php?title=Rogaland HotW]",
             "c.json": "[https://www.heraldry-wiki.com/heraldrywiki/wiki/Norway HotW]"}
    for name, text in pages.items():
        (mirror / "p" / name).write_text(json.dumps({"wikitext": text}), encoding="utf-8")
    fotw.write_rows(mirror / "index.tsv", ("code", "wiki", "pageid", "revid", "title", "file"),
                    [{"code": "NO-11", "wiki": "en", "pageid": "2", "revid": "9", "title": "Rogaland", "file": "p/b.json"}])
    fotw.write_rows(mirror / "followup_index.tsv", ("scope", "kind", "wiki", "pageid", "revid", "title", "file"), [
        {"scope": "YEM", "kind": "coat-of-arms", "wiki": "en", "pageid": "1", "revid": "8", "title": "Emblem of Yemen",
         "file": "p/a.json"},
        {"scope": "NOR NO-11", "kind": "coat-of-arms", "wiki": "en", "pageid": "3", "revid": "7", "title": "x",
         "file": "p/c.json"},                                       # filed under two codes: nobody's own
    ])
    got = {(r["code"], r["hotw_title"], r["via"]) for r in hotw.pull_wikipedia_ids(mirror)}
    assert got == {("YEM", "Yemen", "coat-of-arms"), ("NO-11", "Rogaland", "article")}


# ---------------------------------------------------------------------------- robots and the bot check

def test_a_bot_check_stops_at_once_and_is_never_retried():
    n, http, slept = net({"robots": Resp(503, CHALLENGE_PAGE, "text/html; charset=utf-8")})
    with pytest.raises(hotw.BotCheck):
        n.check_robots()
    assert http.asked == [hotw.ROBOTS] and slept == []


def test_a_bot_check_on_a_page_stops_the_fetch_too(tmp_path):
    n, http, _ = net({"Kenya": Resp(200, CHALLENGE_PAGE, "text/html")})
    n.check_robots()
    with pytest.raises(hotw.BotCheck):
        hotw.fetch_title(n, hotw.Store.open(tmp_path), "Kenya", "KEN", hotw.COUNTRY)
    assert not (tmp_path / hotw.INDEX).exists()


def test_an_unreadable_robots_txt_is_never_taken_as_permission():
    n, http, slept = net({"robots": Resp(503, b"Service Unavailable", "text/plain")})
    with pytest.raises(PermissionError, match="not taken as permission"):
        n.check_robots()
    assert len(http.asked) == len(fotw.BACKOFF_SECONDS) + 1          # backed off politely first


def test_robots_txt_is_obeyed_and_its_crawl_delay_taken():
    n, _, _ = net({"robots": Resp(200, b"User-agent: *\nDisallow: /heraldrywiki/api.php\n", "text/plain")})
    with pytest.raises(PermissionError, match="disallows"):
        n.check_robots()
    n, _, _ = net({"robots": Resp(200, b"User-agent: *\nCrawl-delay: 12\nAllow: /\n", "text/plain")})
    n.check_robots()
    assert n.delay == 12
    n, _, _ = net({"robots": Resp(404, b"", "text/html")})
    n.check_robots()
    assert n.allowed(hotw.api_url("Kenya"))


def test_a_wildcard_rule_bars_a_page_and_the_api():
    n, _, _ = net({"robots": Resp(200, b"User-agent: *\nDisallow: /*page=Kenya\n", "text/plain")})
    n.check_robots()
    assert not n.allowed(hotw.api_url("Kenya")) and n.allowed(hotw.api_url("Uganda"))
    n, _, _ = net({"robots": Resp(200, b"User-agent: *\nDisallow: /*api.php\n", "text/plain")})
    with pytest.raises(PermissionError, match="disallows"):
        n.check_robots()


def test_no_image_or_page_url_is_ever_requested():
    n, http, _ = net({})
    for url in ("https://www.heraldry-wiki.com/heraldrywiki/images/n.jpg", hotw.page_url("Kenya")):
        with pytest.raises(ValueError, match="only"):
            n.get(url)
    assert http.asked == []


def test_requests_are_spaced_by_the_delay():
    n, _, slept = net({"Kenya": Resp(200, KENYA)}, delay=5.0)
    n.check_robots()
    n.get(hotw.api_url("Kenya"))
    assert slept and all(s > 0 for s in slept)


# ---------------------------------------------------------------------------- the store and the cite

def test_a_page_is_stored_as_served_with_its_revid_text_and_cite(tmp_path):
    n, http, _ = net({"Nairobi County": Resp(200, NAIROBI)})
    n.check_robots()
    store = hotw.Store.open(tmp_path)
    row = hotw.fetch_title(n, store, "Nairobi_County", "KEN", hotw.SUBDIVISION)
    assert row["revid"] == "5003" and row["pageid"] == "103" and row["sha16"] == fotw.sha16(NAIROBI)
    assert (tmp_path / "KEN" / "103.json").read_bytes() == NAIROBI
    text = store.text("Nairobi County")
    assert text.startswith("Nairobi County\n") and "ISO 3166-2: KE-30." in text and "img" not in text
    asked = len(http.asked)
    assert hotw.fetch_title(n, hotw.Store.open(tmp_path), "Nairobi County", "KEN", hotw.SUBDIVISION)["sha16"] == row["sha16"]
    assert len(http.asked) == asked                                  # held: never requested again
    rec = hotw.load_web(row["sha16"], tmp_path)
    assert rec["title"] == "Nairobi County" and rec["revid"] == "5003" and rec["source"] == "hotw"


def test_a_title_the_wiki_lacks_is_recorded_and_not_asked_again(tmp_path):
    n, http, _ = net({})
    n.check_robots()
    store = hotw.Store.open(tmp_path)
    assert hotw.fetch_title(n, store, "Nowhere", "KEN", hotw.SUBDIVISION) is None
    assert store.rows["Nowhere"]["http_status"] == hotw.MISSING and store.held("Nowhere")


def test_a_tampered_file_does_not_resolve_its_cite(tmp_path):
    n, _, _ = net({"Baringo County": Resp(200, BARINGO)})
    n.check_robots()
    row = hotw.fetch_title(n, hotw.Store.open(tmp_path), "Baringo County", "KEN", hotw.SUBDIVISION)
    (tmp_path / "KEN" / "104.json").write_bytes(BARINGO + b" ")
    assert hotw.load_web(row["sha16"], tmp_path) is None


def test_a_refreshed_page_keeps_its_old_cite(tmp_path):
    newer = api_page("Baringo County", 104, 5009, "<p>The arms were granted in 2015.</p>")
    n, _, _ = net({"Baringo County": [Resp(200, BARINGO), Resp(200, newer)]})
    n.check_robots()
    store = hotw.Store.open(tmp_path)
    old = hotw.fetch_title(n, store, "Baringo County", "KEN", hotw.SUBDIVISION)
    new = hotw.fetch_title(n, store, "Baringo County", "KEN", hotw.SUBDIVISION, refresh=True)
    assert new["revid"] == "5009" and new["sha16"] != old["sha16"]
    assert "2014" in hotw.load_web(old["sha16"], tmp_path)["text"]
    assert "2015" in hotw.load_web(new["sha16"], tmp_path)["text"]


def test_a_page_the_wiki_no_longer_has_keeps_the_bytes_a_cite_names(tmp_path):
    newer = api_page("Baringo County", 104, 5009, "<p>The arms were granted in 2015.</p>")
    n, _, _ = net({"Baringo County": [Resp(200, BARINGO), Resp(200, MISSING), Resp(200, newer), Resp(200, BARINGO)]})
    n.check_robots()
    store = hotw.Store.open(tmp_path)
    old = hotw.fetch_title(n, store, "Baringo County", "KEN", hotw.SUBDIVISION)
    text = hotw.load_web(old["sha16"], tmp_path)["text"]
    assert hotw.fetch_title(n, store, "Baringo County", "KEN", hotw.SUBDIVISION, refresh=True) is None   # gone
    assert store.rows["Baringo County"]["http_status"] == hotw.MISSING and not store.rows["Baringo County"]["sha16"]
    assert hotw.load_web(old["sha16"], tmp_path)["text"] == text           # the cite still resolves
    assert (tmp_path / hotw.SUPERSEDED_DIR / f"{old['sha16']}.json").read_bytes() == BARINGO
    new = hotw.fetch_title(n, store, "Baringo County", "KEN", hotw.SUBDIVISION, refresh=True)             # back, changed
    assert hotw.load_web(old["sha16"], tmp_path)["text"] == text and "2015" in hotw.load_web(new["sha16"], tmp_path)["text"]
    hotw.fetch_title(n, store, "Baringo County", "KEN", hotw.SUBDIVISION, refresh=True)                   # and back again
    assert hotw.load_web(old["sha16"], tmp_path)["text"] == text and "2015" in hotw.load_web(new["sha16"], tmp_path)["text"]


@pytest.fixture
def stored(tmp_path, monkeypatch):
    root = tmp_path / "hotw"
    monkeypatch.setattr(hotw, "ROOT", root)
    monkeypatch.setattr(fotw, "ROOT", tmp_path / "fotw")
    n, _, _ = net({"Nairobi County": Resp(200, NAIROBI)})
    n.check_robots()
    row = hotw.fetch_title(n, hotw.Store.open(root), "Nairobi County", "KEN", hotw.SUBDIVISION)
    (tmp_path / "wiki").mkdir()
    return {"cite": f"web:{row['sha16']}", "tmp": tmp_path}


def _rulings(tmp: Path, *rows):
    path = tmp / "rulings.tsv"
    with io.open(path, "w", encoding="utf-8", newline="") as h:
        w = csv.writer(h, delimiter="\t", lineterminator="\n")
        w.writerow(reading.COLUMNS + (reading.READER_COLUMN,))
        w.writerows(rows)
    return reading.load(path)[0]


def test_a_hotw_cite_resolves_in_the_applier_and_a_quote_on_the_page_passes(stored):
    tmp = stored["tmp"]
    got = _rulings(tmp, ["KE-30", "descFlag1", "value", "Arms", stored["cite"],
                         "Arms of Nairobi County. Official blazon unknown.", "", "test"])
    pages, missing = reading.pages_for(got, tmp / "wiki", tmp / "web")
    assert not missing
    assert pages[stored["cite"]].title == "Nairobi County"
    assert pages[stored["cite"]].url == hotw.page_url("Nairobi County")
    assert reading.verify(got, pages, {"KE-30"}) == []


def test_a_quote_not_on_the_hotw_page_fails(stored):
    tmp = stored["tmp"]
    got = _rulings(tmp, ["KE-30", "descFlag1", "value", "Arms", stored["cite"],
                         "The arms were granted in 1963.", "", "test"])
    pages, _ = reading.pages_for(got, tmp / "wiki", tmp / "web")
    assert "the quote is not in" in reading.verify(got, pages, {"KE-30"})[0]


# ---------------------------------------------------------------------------- the reading table

def _links(path: Path, *rows):
    with io.open(path, "w", encoding="utf-8-sig", newline="") as h:
        w = csv.writer(h, delimiter="\t", lineterminator="\n")
        w.writerow(hotw.LINK_COLUMNS)
        w.writerows(rows)


def test_the_committed_table_has_fotws_header_and_every_row_checks():
    with io.open(hotw.LINKS, encoding="utf-8-sig") as h:
        assert h.readline().rstrip("\r\n").split("\t") == list(fotw.LINK_COLUMNS)
    rows = fotw.read_links(hotw.LINKS)
    if rows:                                                     # a reader's row: a live code, a stored page
        from src import keys

        if not datasets.path("hotw/index.tsv").exists():
            pytest.skip("the Heraldry of the World mirror is not on this machine")
        live = {e.code for e in keys.load_entities() if e.status == "live"}
        assert hotw.check_links(rows, hotw.Store.open(), live) == []


def test_the_table_is_refused_whole_on_any_bad_row(tmp_path):
    n, _, _ = net({"Baringo County": Resp(200, BARINGO)})
    n.check_robots()
    store = hotw.Store.open(tmp_path / "hotw")
    row = hotw.fetch_title(n, store, "Baringo County", "KEN", hotw.SUBDIVISION)
    good = ["KE-01", "Baringo County", "high", "granted in 2014", f"web:{row['sha16']}", "r", "2026-10-06", ""]
    _links(tmp_path / "l.tsv", good)
    assert hotw.load_links(tmp_path / "l.tsv", store, {"KE-01", "KEN"})[0]["code"] == "KE-01"
    for bad, why in ((["KE-99"] + good[1:], "not a live code"),
                     (good[:3] + ["granted in 2015"] + good[4:], "not verbatim"),
                     (good[:4] + ["web:ffffffffffffffff"] + good[5:], "neither the page's bytes"),
                     (["KEN"] + good[1:], "not a country or unplaced page"),
                     (good[:1] + ["Nowhere"] + good[2:], "not a stored HotW page")):
        _links(tmp_path / "l.tsv", good, bad)
        with pytest.raises(ValueError, match=why):
            hotw.load_links(tmp_path / "l.tsv", store, {"KE-01", "KEN"})


# ---------------------------------------------------------------------------- the plan and the joins

def test_index_titles_are_told_by_type_words_never_by_a_units_name():
    assert hotw.is_index_title("Counties of Kenya")
    assert hotw.is_index_title("Provinces of Afghanistan")
    assert hotw.is_index_title("Civic heraldry of Tanzania")
    assert not hotw.is_index_title("Nairobi County")
    assert not hotw.is_index_title("Provinces of Kenya (1963-2013)")
    assert not hotw.is_index_title("Historical provinces of Sweden")


def test_a_pages_own_text_offers_its_lists_and_a_templates_links_are_never_read():
    lists = {(s.kind, s.target or s.label): s for s in hotw.page_lists(KENYA_TEXT)}
    assert set(lists) == {(hotw.CATEGORY_LIST, "Category:Kenyan Regions"), (hotw.CATEGORY_LIST, "Category:Kenyan Counties"),
                          (hotw.CATEGORY_LIST, "Category:Kenyan Towns"), (hotw.INLINE, "Heraldry"),
                          (hotw.INLINE, "Heraldic collector's items")}
    # one letter of an alphabetical list is no list; the heading every country page carries labels nothing
    assert not any("Municipalities" in key or "Mombasa" in s.titles for (_, key), s in lists.items())
    assert lists[(hotw.INLINE, "Heraldry")].titles == ["Military heraldry of Kenya"]
    assert "Contact" not in hotw.own_links(KENYA_TEXT) and "Mombasa" in hotw.own_links(KENYA_TEXT)
    belgium = ("==Heraldry of provinces and communities==\n*'''Arms of language communities''':\n"
               "** [[File:v.jpg|60 px]][[Vlaamse Gemeenschap]] - Dutch community\n*'''Arms of Provinces''':\n"
               "{|\n|[[File:Belgprov.jpg|450 px]]\n|\n* [[File:a.jpg|100 px]][[Antwerpen (provincie)|Antwerpen]]\n"
               "* [[Hainaut]]\n|}\n==Arms of municipalities==\n[[:Category:Belgian_Municipal Arms_A|A]]")
    assert [(s.label, s.titles) for s in hotw.page_lists(belgium)] == [
        ("Arms of language communities", ["Vlaamse Gemeenschap"]),
        ("Arms of Provinces", ["Antwerpen (provincie)", "Hainaut"])]


def test_a_list_is_one_of_the_decks_levels_only_by_the_noun_its_cards_are_categorised_by():
    assert hotw.category_noun("autonomous community") == "community"
    assert hotw.category_noun("city of republican significance") == "city"
    first, both = [(frozenset({"region"}), 3)], [(frozenset({"region"}), 3), (frozenset({"province"}), 10)]
    assert hotw.list_tier("Arms of Provinces", first) == []          # no second-level card: no second-level list
    assert hotw.list_tier("Arms of Provinces", both) == [10]
    assert hotw.list_tier("Kenyan Counties Counties", COUNTY) == [2]
    assert hotw.list_tier("Kenyan Regions Historical provinces", both) == []     # a historical list is no level
    assert hotw.list_tier("Kenyan Towns Towns", COUNTY) == [] and hotw.list_tier("Counties", []) == []
    assert hotw.list_tier("Arms of Districts and other councils", [(frozenset({"region"}), 17)]) == []
    assert hotw.list_allowance(10) == 15 and hotw.list_allowance(2) == 7 and hotw.list_allowance(96) == 144


def test_a_crowded_list_gives_only_the_pages_a_code_join_names():
    crowded = [f"Town {i}" for i in range(40)] + ["Nairobi County"]
    plan = hotw.plan_subdivisions("KEN", "Kenya", [("Category:Kenyan Counties", "Kenyan Counties Counties", crowded)],
                                  COUNTY, {"Nairobi County", "Kisumu County"}, set())
    decisions = {c.page: c.decision for c in plan}
    assert decisions["Nairobi County"] == fotw.FETCH and decisions["Town 0"] == fotw.OVER_CAP
    assert decisions["Kisumu County"] == fotw.FETCH                  # named, though no list holds it
    fits = hotw.plan_subdivisions("KEN", "Kenya", [("Kenya", "Arms of Counties", ["Thimphu", "National Arms of X", "India"])],
                                  COUNTY, set(), {"India"})
    assert [c.page for c in fits] == ["Thimphu"]                     # no national page, no other country's page
    assert hotw.plan_subdivisions("KEN", "Kenya", [("Kenya", "Arms of towns", ["Thika"])], COUNTY, set(), set()) == []


@pytest.mark.parametrize("wikitext", [
    "==Administrative division==\n* [[:Category:Kenyan Counties|Counties]]\n[[Category:National Arms]]",
    "[[File:kenya.jpg|center|Coat of arms (crest) of {{PAGENAME}}]]\n* [[:Category:Kenyan Counties|Counties]]"])
def test_nothing_is_read_from_a_national_arms_page(tmp_path, wikitext):
    arms = api_page("National Arms of Kenya", 109, 5010, "<p>The arms.</p>", ["Contact", "Kenya", "Kenya (stamps)"], wikitext)
    n, http, _ = net({"National Arms of Kenya": Resp(200, arms), "Kenya": Resp(200, KENYA)})
    n.check_robots()
    plan, _, _ = hotw.discover(n, hotw.Store.open(tmp_path), ["KEN"], regions("KE-30", "KE-01"),
                               {"National Arms of Kenya": {"KEN"}}, {}, tiers={"KEN": COUNTY})
    assert [(c.page, c.kind) for c in plan] == [("National Arms of Kenya", hotw.COUNTRY)]
    assert len(http.asked) == 2                                      # robots.txt and the page: no link of it followed
    assert hotw.is_country_page(KENYA_TEXT) and not hotw.is_country_page(wikitext)


def test_a_list_is_stored_as_served_and_not_asked_again(tmp_path):
    n, http, _ = net({KENYA_LIST: Resp(200, COUNTIES)})
    n.check_robots()
    store = hotw.Store.open(tmp_path)
    row = hotw.fetch_list(n, store, "Category:Kenyan_Counties", "KEN")
    assert row["title"] == KENYA_LIST and row["kind"] == hotw.SUBDIVISION_INDEX and row["sha16"] == fotw.sha16(COUNTIES)
    assert (tmp_path / "KEN" / "102.json").read_bytes() == COUNTIES
    assert store.links(KENYA_LIST) == ["Nairobi County", "Baringo County"]
    assert "cmnamespace=0" in http.asked[-1] and http.asked[-1].startswith(hotw.API + "?")
    asked = len(http.asked)
    assert hotw.fetch_list(n, hotw.Store.open(tmp_path), KENYA_LIST, "KEN")["sha16"] == row["sha16"]
    assert hotw.fetch_list(n, store, "Category:Nowhere", "KEN") is None and store.held("Category:Nowhere")
    assert len(http.asked) == asked + 1                              # the held list was not asked for again


def test_discover_and_remap_join_pages_by_code_never_by_title(tmp_path):
    n, http, _ = net({"Kenya": Resp(200, KENYA), KENYA_LIST: Resp(200, COUNTIES),
                      "Nairobi County": Resp(200, NAIROBI), "Baringo County": Resp(200, BARINGO)})
    n.check_robots()
    store = hotw.Store.open(tmp_path)
    regs = regions("KE-30", "KE-01", KE_30="KE-30", KE_01="KE-01")
    wiki = {"Kenya": {"KEN"}}                                        # Kenya's own Wikipedia page cites it
    plan, missing, capped = hotw.discover(n, store, ["KEN", "UGA"], regs, wiki, {}, tiers={"KEN": COUNTY})
    assert missing == ["UGA"] and not capped                         # no code join names Uganda's page
    assert {(c.page, c.kind) for c in plan} == {("Kenya", hotw.COUNTRY), (KENYA_LIST, hotw.SUBDIVISION_INDEX),
                                                ("Nairobi County", hotw.SUBDIVISION), ("Baringo County", hotw.SUBDIVISION)}
    # robots.txt, the country page and its one list of counties: no town list, no navigation, no stamps page
    assert len(http.asked) == 3 and not any(w in u for u in http.asked for w in ("Towns", "Regions", "Contact", "stamps"))
    fotw.write_plan(tmp_path, plan, replan=True)
    for c in plan:
        if c.kind == hotw.SUBDIVISION:
            hotw.fetch_title(n, store, c.page, c.iso3, hotw.SUBDIVISION)
    got = hotw.remap(store, regs, wiki, {}, ["KEN"])
    assert store.rows["Kenya"]["codes"] == "KEN" and store.rows["Kenya"]["mapped_by"] == hotw.BY_WIKIPEDIA
    assert store.rows["Nairobi County"]["codes"] == "KE-30" and store.rows["Nairobi County"]["mapped_by"] == hotw.BY_ISO
    assert store.rows["Baringo County"]["codes"] == ""              # its title is not a join
    assert store.rows[KENYA_LIST]["kind"] == hotw.SUBDIVISION_INDEX and store.rows[KENYA_LIST]["iso3"] == "KEN"
    assert got["mapped_regions"] == 1 and got["unmapped_regions"] == 1
    reading_row = {"Baringo County": {"KE-01"}}
    hotw.remap(store, regs, wiki, reading_row, ["KEN"])
    assert store.rows["Baringo County"]["codes"] == "KE-01" and store.rows["Baringo County"]["mapped_by"] == hotw.BY_READING
    hotw.remap(store, regs, wiki, {"Nairobi County": {"KE-01"}}, ["KEN"])
    assert store.rows["Nairobi County"]["mapped_by"] == hotw.CONFLICT  # a reading against a code join


def test_a_remap_for_some_countries_keeps_every_countrys_rows_and_unfiles_a_page_no_plan_names(tmp_path):
    n, _, _ = net({"Kenya": Resp(200, KENYA), "Baringo County": Resp(200, BARINGO), "Nairobi County": Resp(200, NAIROBI)})
    n.check_robots()
    store = hotw.Store.open(tmp_path)
    hotw.fetch_title(n, store, "Kenya", "KEN", hotw.COUNTRY)
    stray = hotw.fetch_title(n, store, "Baringo County", "KEN", hotw.SUBDIVISION)   # filed once, by a plan since changed
    hotw.fetch_title(n, store, "Nairobi County", "", hotw.UNPLACED)
    regs = regions("KE-30", "KE-01", "UG-C", KE_30="KE-30")
    hotw.remap(store, regs, {"Kenya": {"KEN"}, "Nairobi County": {"KE-30"}}, {}, ["KEN"])
    unmapped = {r["code"] for r in fotw.read_rows(tmp_path / hotw.UNMAPPED)}
    assert unmapped == {"KE-01", "UG-C"}                             # Uganda's row stands, though the run named Kenya
    assert (store.rows["Baringo County"]["kind"], store.rows["Baringo County"]["iso3"]) == (hotw.UNPLACED, "")
    assert hotw.load_web(stray["sha16"], tmp_path)["title"] == "Baringo County"     # moved, its cite unchanged
    assert (store.rows["Nairobi County"]["kind"], store.rows["Nairobi County"]["iso3"]) == (hotw.SUBDIVISION, "KEN")


def test_an_unplaced_page_is_placed_by_a_readers_country_row_with_its_cite_unchanged(tmp_path):
    n, _, _ = net({"Kenya": Resp(200, KENYA)})
    n.check_robots()
    store = hotw.Store.open(tmp_path)
    row = hotw.fetch_title(n, store, "Kenya", "", hotw.UNPLACED)
    assert (tmp_path / hotw.UNPLACED_DIR / "101.json").exists()
    hotw.remap(store, regions("KE-30"), {}, {"Kenya": {"KEN"}}, ["KEN"])
    assert store.rows["Kenya"]["iso3"] == "KEN" and store.rows["Kenya"]["kind"] == hotw.COUNTRY
    assert store.rows["Kenya"]["mapped_by"] == hotw.BY_READING
    assert hotw.load_web(row["sha16"], tmp_path)["title"] == "Kenya"
    hotw.remap(store, regions("KE-30"), {"Kenya": {"KEN"}}, {"Kenya": {"UGA"}}, ["KEN"])
    assert store.rows["Kenya"]["mapped_by"] == hotw.CONFLICT         # two countries' joins name it


# ---------------------------------------------------------------------------- pages a person saved

def saved_page(title: str, pageid: int, revid: int, body: str, server: str = "https://www.heraldry-wiki.com",
               ns: int = 0) -> bytes:
    conf = json.dumps({"wgPageName": title.replace(" ", "_"), "wgTitle": title, "wgArticleId": pageid,
                       "wgRevisionId": revid, "wgNamespaceNumber": ns, "wgServer": server})
    return (f'<!DOCTYPE html><html><head><title>{title} - Heraldry of the World</title>'
            f'<script>RLCONF={conf};</script></head><body><div id="mw-content-text">{body}</div>'
            f'</body></html>').encode("utf-8")


def test_saved_pages_are_stored_by_the_wikis_own_page_data_and_resolve_their_cite(tmp_path, monkeypatch):
    root, inbox = tmp_path / "hotw", tmp_path / "inbox"
    inbox.mkdir()
    monkeypatch.setattr(hotw, "ROOT", root)
    monkeypatch.setattr(fotw, "ROOT", tmp_path / "fotw")
    page = saved_page("Kiambu County", 77, 9001, '<p>Arms of Kiambu County. Granted 1964.</p>'
                      '<a href="/heraldrywiki/index.php?title=Kenya">Kenya</a>'
                      '<a href="/heraldrywiki/index.php?title=File:Kiambu.jpg">image</a>'
                      '<a href="/heraldrywiki/index.php?title=Thika&amp;action=edit&amp;redlink=1">Thika</a>')
    (inbox / "anything you like.html").write_bytes(page)            # the title comes from the page data
    (inbox / "challenge.html").write_bytes(CHALLENGE_PAGE)
    (inbox / "elsewhere.html").write_bytes(saved_page("Kiambu", 5, 6, "<p>x</p>", server="https://en.wikipedia.org"))
    (inbox / "file.htm").write_bytes(saved_page("File:Kiambu.jpg", 8, 9, "<p>x</p>", ns=6))
    (inbox / "notes.txt").write_text("ignored")
    store, said = hotw.Store.open(root), []
    got = hotw.import_saved(store, inbox, now=lambda: "2026-10-06T00:00:00Z", log=said.append)
    assert got == {"stored": 1, "unchanged": 0, "refused": 3}
    assert any("bot check" in s for s in said) and any("not a Heraldry" in s for s in said)
    row = hotw.Store.open(root).find("Kiambu County")
    assert row["pageid"] == "77" and row["revid"] == "9001" and row["http_status"] == "200"
    assert row["fetched"].startswith(hotw.DOWNLOADED_BY_HAND) and row["kind"] == hotw.UNPLACED
    assert hotw.Store.open(root).links("Kiambu County") == ["Kenya"]      # no file, no red link
    record = hotw.load_web(row["sha16"], root)
    assert record and "Granted 1964." in record["text"] and record["title"] == "Kiambu County"
    # Saved again unchanged, nothing moves; a changed save supersedes, its old cite still resolving.
    assert hotw.import_saved(hotw.Store.open(root), inbox, log=said.append)["unchanged"] == 1
    (inbox / "anything you like.html").write_bytes(page.replace(b"1964", b"1965"))
    assert hotw.import_saved(hotw.Store.open(root), inbox, log=said.append)["stored"] == 1
    assert hotw.load_web(row["sha16"], root)["text"].count("1964") == 1


def test_a_cited_title_the_wiki_serves_under_another_joins_the_stored_page(tmp_path):
    moved = api_page("ESwatini", 301, 7001, "<div><p>The arms of eSwatini.</p></div>")
    n, http, _ = net({"Swaziland": Resp(200, moved)})
    n.check_robots()
    store = hotw.Store.open(tmp_path)
    row = hotw.fetch_title(n, store, "Swaziland", "", hotw.UNPLACED)
    assert row["title"] == "ESwatini" and "Swaziland" in row["requested"]
    wiki = {"Swaziland": {"SWZ"}}                                     # the address Eswatini's own page cites
    assert hotw.under_stored_titles(store, wiki) == {"Swaziland": {"SWZ"}, "ESwatini": {"SWZ"}}
    hotw.remap(store, regions("SZ-HH"), wiki, {}, ["SWZ"])
    assert (store.rows["ESwatini"]["codes"], store.rows["ESwatini"]["mapped_by"]) == ("SWZ", hotw.BY_WIKIPEDIA)


# ---------------------------------------------------------------------------- the pace, the cap and the lock

def _args(root: Path, **over) -> argparse.Namespace:
    base = dict(root=root, links=None, countries=[], wikipedia_ids=False, remap=False, import_dir=None, store=None,
                titles=None, plan=False, fetch=False, refresh=False, offline=False, terms=None, look=None,
                pictures=False, look_root=root / "look", pause=5.0, max_requests=None)
    return argparse.Namespace(**{**base, **over})


@pytest.fixture
def kenya(tmp_path, monkeypatch):
    """A store's folder whose joins name Kenya's page, and the routes of its pages."""
    regs = regions("KE-30", "KE-01", "UG-C", KE_30="KE-30")
    monkeypatch.setattr(hotw, "joins", lambda args, store, log=None: (regs, {"Kenya": {"KEN"}}, {}))
    monkeypatch.setattr(hotw, "load_tiers", lambda regions, notes_path=None: {"KEN": COUNTY})
    fotw.write_rows(tmp_path / hotw.WIKI_IDS, hotw.WIKI_ID_COLUMNS, [])
    routes = {"Kenya": Resp(200, KENYA), KENYA_LIST: Resp(200, COUNTIES), "Nairobi County": Resp(200, NAIROBI),
              "Baringo County": Resp(200, BARINGO)}
    return tmp_path, routes


def test_a_capped_run_stops_cleanly_says_what_waits_and_the_same_command_resumes(kenya):
    root, routes = kenya
    said = []
    n, http, _ = net(routes, cap=4, log=said.append)
    assert hotw.run(_args(root, fetch=True, countries=["KEN"]), said.append, n) == 0
    assert len(http.asked) == 4                                      # robots.txt, the country, its list, one county
    assert any("the cap of 4 requests is spent: 1 planned pages wait beyond the cap" in m for m in said)
    assert {r["code"] for r in fotw.read_rows(root / hotw.UNMAPPED)} == {"KE-01", "UG-C"}   # whole, though capped
    n, http, _ = net(routes, cap=4)
    assert hotw.run(_args(root, fetch=True, countries=["KEN"]), said.append, n) == 0
    assert len(http.asked) == 2                                      # robots.txt and the one page that waited
    index = (root / hotw.INDEX).read_bytes()
    n, http, _ = net(routes, cap=4)
    assert hotw.run(_args(root, fetch=True, countries=["KEN"]), said.append, n) == 0
    assert http.asked == [hotw.ROBOTS] and (root / hotw.INDEX).read_bytes() == index      # a rerun stores nothing


def test_a_cap_spent_while_planning_leaves_the_plan_of_the_country_it_stopped_in(kenya):
    root, routes = kenya
    fotw.write_rows(root / hotw.PLAN, fotw.PLAN_COLUMNS, [{"iso3": "KEN", "page": "Old Row", "kind": hotw.SUBDIVISION,
                                                           "found_on": "Kenya", "decision": fotw.FETCH}])
    said = []
    n, http, _ = net(routes, cap=2, log=said.append)
    assert hotw.run(_args(root, plan=True), said.append, n) == 0
    assert len(http.asked) == 2 and [r["page"] for r in fotw.read_rows(root / hotw.PLAN)] == ["Old Row"]
    assert any("planned pages wait beyond the cap" in m for m in said)


def test_a_bot_check_or_a_robots_refusal_still_stops_a_capped_run_at_once(kenya):
    root, routes = kenya
    n, http, _ = net({**routes, KENYA_LIST: Resp(503, CHALLENGE_PAGE, "text/html")}, cap=100)
    assert hotw.run(_args(root, fetch=True), lambda m: None, n) == 5
    assert len(http.asked) == 3                                      # nothing asked after the challenge
    n, http, _ = net({"robots": Resp(200, b"User-agent: *\nDisallow: /heraldrywiki/\n", "text/plain")}, cap=100)
    with pytest.raises(PermissionError):
        hotw.run(_args(root, fetch=True), lambda m: None, n)
    assert http.asked == [hotw.ROBOTS]


def test_the_pause_and_the_cap_are_the_commands_own_settings(tmp_path, monkeypatch):
    made = []
    monkeypatch.setattr(hotw, "run", lambda args, log: made.append((args.pause, args.max_requests)) or 0)
    assert hotw.main(["--fetch", "--root", str(tmp_path)]) == 0
    assert hotw.main(["--fetch", "--pause", "15", "--max-requests", "150", "--root", str(tmp_path)]) == 0
    assert made == [(fotw.DELAY_SECONDS, None), (15.0, 150)]
    n, _, slept = net({"Nairobi County": Resp(200, NAIROBI)}, delay=15.0, cap=2)
    n.check_robots()
    hotw.fetch_title(n, hotw.Store.open(tmp_path), "Nairobi County", "KEN", hotw.SUBDIVISION)
    assert slept == [14.0]                                           # the pause, less the tick the fake clock took
    with pytest.raises(hotw.CapReached):
        hotw.fetch_title(n, hotw.Store.open(tmp_path), "Baringo County", "KEN", hotw.SUBDIVISION)


def test_two_runs_cannot_hold_the_store_at_once(tmp_path, monkeypatch, capsys):
    lock = hotw._lock(tmp_path)
    with pytest.raises(hotw.Locked):
        hotw._lock(tmp_path)
    monkeypatch.setattr(hotw, "run", lambda args, log: pytest.fail("a second run started"))
    for mode in ("--fetch", "--remap", "--wikipedia-ids"):
        assert hotw.main([mode, "--root", str(tmp_path)]) == 6
    assert "another run holds the store" in capsys.readouterr().err and lock.exists()
    old = time.time() - fotw.LOCK_STALE_SECONDS - 5
    os.utime(lock, (old, old))                                       # a dead run's lock is taken over
    assert hotw._lock(tmp_path).read_text() == str(os.getpid())
    lock.unlink()
    monkeypatch.setattr(hotw, "run", lambda args, log: 0)
    assert hotw.main(["--remap", "--root", str(tmp_path)]) == 0 and not lock.exists()


def test_status_says_how_many_planned_pages_wait(kenya, capsys):
    root, routes = kenya
    store = hotw.Store.open(root)
    assert hotw.waiting(store, {"KEN": "Kenya"}, []) == {"country": 1, "pages": 0}
    n, _, _ = net(routes)
    hotw.run(_args(root, plan=True, countries=["KEN"]), lambda m: None, n)
    store = hotw.Store.open(root)
    assert hotw.waiting(store, {"KEN": "Kenya"}, fotw.read_rows(root / hotw.PLAN)) == {"country": 0, "pages": 2}
    assert hotw.main(["--status", "--root", str(root)]) == 0
    assert "2 planned pages wait (0 country pages a join names, 2 list and unit pages of plan.tsv)" in capsys.readouterr().out


def test_titles_come_from_a_tables_page_column_in_its_order(tmp_path):
    fotw.write_rows(tmp_path / "p.tsv", ("code", "page"), [{"code": "UGA", "page": "Uganda"}, {"code": "KEN", "page": "Kenya"},
                                                           {"code": "X", "page": "Uganda"}, {"code": "Y", "page": ""}])
    assert hotw.titles_in_file(tmp_path / "p.tsv") == ["Uganda", "Kenya"]
    said = []
    n, http, _ = net({"Uganda": Resp(200, api_page("Uganda", 7, 1, "<p>Arms.</p>"))}, cap=2, log=said.append)
    n.check_robots()
    regs = regions("KE-30")
    args = _args(tmp_path, store=[], titles=tmp_path / "p.tsv")
    store = hotw.Store.open(tmp_path)
    for title in hotw.titles_in_file(args.titles)[:1]:
        assert hotw.fetch_title(n, store, title, "", hotw.UNPLACED)["title"] == "Uganda"
    with pytest.raises(hotw.CapReached):
        hotw.fetch_title(n, store, "Kenya", "", hotw.UNPLACED)
    assert regs.by_country and len(http.asked) == 2


# ---------------------------------------------------------------------------- pictures, to look at only

PICTURE = "https://www.heraldry-wiki.com/heraldrywiki/images/c/ca/Nairobi.jpg"
NAIROBI_SHOWN = api_page(
    "Nairobi County", 103, 5003,
    '<img alt="Arms (crest) of Nairobi County" src="/heraldrywiki/images/thumb/c/ca/Nairobi.jpg/350px-Nairobi.jpg">'
    '<img alt="old" src="/heraldrywiki/images/thumb/1/12/Nairobi_old.jpg/151px-Nairobi_old.jpg">'
    '<img src="/heraldrywiki/images/thumb/1/19/Logo-new.jpg/120px-Logo-new.jpg">',
    wikitext="[[File:nairobi.jpg|center|350 px|Arms (crest) of {{PAGENAME}}]]\n[[File:Nairobi old.jpg|thumb|An older drawing]]\n{{ke}}")
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64
TERMS_ROW = {"title": "Heraldry of the World:Copyrights", "url": "u", "cite": "web:0000000000000000",
             "permission": "the webmaster, by mail of 2026-12-10: pictures may be fetched to look at"}


def test_a_pages_arms_pictures_are_the_ones_its_own_text_captions_with_its_name():
    assert hotw.arms_files(json.loads(NAIROBI_SHOWN)["parse"]["wikitext"]) == ["Nairobi.jpg"]
    assert hotw.arms_files("[[File:a b.png|300 px]] [[File:c.png]]") == ["A_b.png"]      # none captioned: the first
    urls = hotw.image_urls(json.loads(NAIROBI_SHOWN)["parse"]["text"])
    assert urls["Nairobi.jpg"] == PICTURE and urls["Nairobi_old.jpg"].endswith("/images/1/12/Nairobi_old.jpg")


OLD = "https://www.heraldry-wiki.com/heraldrywiki/images/1/12/Nairobi_old.jpg"
KENYA_ARMS = "https://www.heraldry-wiki.com/heraldrywiki/images/4/4a/Kenya.jpg"
BARINGO_SHOWN = api_page(
    "Baringo County", 104, 5004,
    '<img src="/heraldrywiki/images/4/4a/Kenya.jpg" data-file-width="400" data-file-height="500">'
    '<img src="/heraldrywiki/images/thumb/1/12/Nairobi_old.jpg/151px-Nairobi_old.jpg">',
    wikitext="[[File:Kenya.jpg|center|Arms of {{PAGENAME}}]]\n<gallery>\nNairobi old.jpg|The capital's\n</gallery>")
PNG = b"\x89PNG\r\n\x1a\n" + b"1" * 32
WHEN = "2026-12-10T00:00:00+00:00"


def look_root(tmp_path: Path) -> Path:
    """A look-only folder whose terms record carries a person's word."""
    root = tmp_path / "look_only" / "hotw"
    fotw.write_rows(root / hotw.TERMS, hotw.TERMS_COLUMNS, [TERMS_ROW])
    return root


def test_a_pages_own_pictures_are_the_files_its_wikitext_names_arms_first_at_each_files_own_address():
    parse = json.loads(NAIROBI_SHOWN)["parse"]
    got = hotw.page_pictures(parse["wikitext"], parse["text"])       # never the logo a template adds
    assert [(p["file"], p["url"], p["arms"]) for p in got] == [("Nairobi.jpg", PICTURE, True), ("Nairobi_old.jpg", OLD, False)]
    parse = json.loads(BARINGO_SHOWN)["parse"]                       # a gallery's line names a file too
    got = hotw.page_pictures(parse["wikitext"], parse["text"])
    assert [(p["file"], p["width"], p["height"]) for p in got] == [("Kenya.jpg", "400", "500"), ("Nairobi_old.jpg", "", "")]
    assert hotw.page_pictures("[[File:Old Nairobi.jpg]]", '<img src="/heraldrywiki/images/c/ca/Nairobi.jpg">') == []
    # a file named by the page's own name, and one the wiki serves under another name: told by the link's alt text
    shown = ('<img alt="Arms of Tana River" src="/heraldrywiki/images/thumb/a/ab/Tana_River.jpg/300px-Tana_River.jpg">'
             '<img alt="Seal of Tana River &amp; Lamu" src="/heraldrywiki/images/b/bc/Tana-River-seal.png">'
             '<img alt="Kenya" src="/heraldrywiki/images/4/4a/Kenya.jpg">')
    text = "[[File:{{PAGENAME}}.jpg|center|300 px|Arms of {{PAGENAME}}]]\n[[File:tanaseal.png|200 px|alt=Seal of {{PAGENAME}} & Lamu]]"
    assert [(p["file"], p["arms"]) for p in hotw.page_pictures(text, shown, "Tana River")] == [
        ("Tana_River.jpg", True), ("Tana-River-seal.png", True)]
    assert hotw.page_pictures(text, shown) == []                    # not without the page's title
    assert hotw.file_links("[[File:a.png|thumb|300px]] [[Image:b.png|left|The old seal]]") == [
        ("A.png", "", False), ("B.png", "The old seal", False)]


def test_storing_a_page_fetches_its_pictures_and_a_file_once_however_many_pages_show_it(tmp_path):
    n, http, _ = net({"Nairobi County": Resp(200, NAIROBI_SHOWN), "Baringo County": Resp(200, BARINGO_SHOWN),
                      PICTURE: Resp(200, JPEG, "image/jpeg"), OLD: Resp(200, PNG, "image/png"),
                      KENYA_ARMS: Resp(200, JPEG, "image/jpeg")})
    n.check_robots()
    store, root = hotw.Store.open(tmp_path / "hotw"), look_root(tmp_path)
    pictures = hotw.open_pictures(root)
    hotw.fetch_title(n, store, "Nairobi County", "", hotw.UNPLACED, now=lambda: WHEN, pictures=pictures)
    assert http.asked[-2:] == [PICTURE, OLD]                         # the file itself, not its thumbnail; the arms first
    assert (root / "files" / "c" / "ca" / "Nairobi.jpg").read_bytes() == JPEG
    hotw.fetch_title(n, store, "Baringo County", "", hotw.UNPLACED, now=lambda: WHEN, pictures=pictures)
    assert http.asked.count(OLD) == 1 and http.asked[-1] == KENYA_ARMS
    rows = {r["file"]: r for r in fotw.read_rows(root / hotw.PICTURES)}
    assert set(rows) == {"Nairobi.jpg", "Nairobi_old.jpg", "Kenya.jpg"}
    row = rows["Nairobi_old.jpg"]
    assert (row["url"], row["saved_as"], row["sha256"], row["bytes"], row["http_status"], row["fetched"]) == (
        OLD, "files/1/12/Nairobi_old.jpg", hashlib.sha256(PNG).hexdigest(), str(len(PNG)), "200", WHEN)
    assert (rows["Kenya.jpg"]["width"], rows["Kenya.jpg"]["height"]) == ("400", "500")
    assert [(r["page"], r["file"], r["arms"]) for r in fotw.read_rows(root / hotw.SHOWN)] == [
        ("Baringo County", "Kenya.jpg", "arms"), ("Baringo County", "Nairobi_old.jpg", ""),
        ("Nairobi County", "Nairobi.jpg", "arms"), ("Nairobi County", "Nairobi_old.jpg", "")]
    assert not [p for p in (tmp_path / "hotw").rglob("*") if p.suffix in (".jpg", ".png")]   # nothing into the page store
    asked = len(http.asked)
    hotw.fetch_title(n, store, "Nairobi County", "", hotw.UNPLACED, pictures=pictures)
    assert len(http.asked) == asked                                  # a page already held asks nothing


def test_no_picture_is_asked_for_until_a_person_has_recorded_the_permission_or_the_owners_ruling(kenya):
    root, routes = kenya
    routes.update({"Nairobi County": Resp(200, NAIROBI_SHOWN), PICTURE: Resp(200, JPEG, "image/jpeg")})
    said = []
    assert hotw.open_pictures(root / "look", said.append) is None and "stored first (--terms)" in said[-1]
    fotw.write_rows(root / "look" / hotw.TERMS, hotw.TERMS_COLUMNS, [{**TERMS_ROW, "permission": ""}])
    assert hotw.open_pictures(root / "look", said.append) is None
    assert "a person's record of that permission or of the owner's ruling" in said[-1]
    n, http, _ = net(routes)
    assert hotw.run(_args(root, store=["Nairobi County"]), said.append, n) == 0
    assert hotw.Store.open(root).held("Nairobi County") and PICTURE not in http.asked    # the page, without its pictures
    with pytest.raises(PermissionError, match="records no permission"):
        hotw.run(_args(root, pictures=True), said.append, n)
    assert PICTURE not in http.asked and not (root / "look" / hotw.PICTURES).exists()


def test_the_backfill_takes_every_pages_arms_first_resumes_after_a_cap_and_asks_once_for_a_file_the_wiki_lacks(kenya, capsys):
    root, routes = kenya
    routes.update({"Nairobi County": Resp(200, NAIROBI_SHOWN), "Baringo County": Resp(200, BARINGO_SHOWN),
                   PICTURE: Resp(200, JPEG, "image/jpeg"), KENYA_ARMS: Resp(200, JPEG, "image/jpeg")})   # OLD: a 404
    n, http, _ = net(routes)
    hotw.run(_args(root, store=["Nairobi County", "Baringo County"]), lambda m: None, n)   # no terms yet: the pages only
    assert not [u for u in http.asked if "/images/" in u]
    fotw.write_rows(root / "look" / hotw.TERMS, hotw.TERMS_COLUMNS, [TERMS_ROW])
    said = []
    n, http, _ = net(routes, cap=3, log=said.append)
    assert hotw.run(_args(root, pictures=True), said.append, n) == 0
    assert http.asked == [hotw.ROBOTS, KENYA_ARMS, PICTURE]          # both pages' arms before any other picture
    assert any("1 picture files of the 2 pages wait beyond the cap" in m for m in said)
    n, http, _ = net(routes, cap=3, log=said.append)
    assert hotw.run(_args(root, pictures=True), said.append, n) == 0
    assert http.asked == [hotw.ROBOTS, OLD]                          # resumed: what waited, once for the two pages
    row = {r["file"]: r for r in fotw.read_rows(root / "look" / hotw.PICTURES)}["Nairobi_old.jpg"]
    assert (row["http_status"], row["saved_as"], row["sha256"]) == ("404", "", "")
    n, http, _ = net(routes)
    assert hotw.run(_args(root, pictures=True), said.append, n) == 0
    assert http.asked == [hotw.ROBOTS]                               # nor is a file the wiki lacks asked for again
    assert hotw.main(["--status", "--root", str(root), "--look-root", str(root / "look")]) == 0
    assert "pictures: 2 files held (136 bytes), 1 recorded as not served; 0 files" in capsys.readouterr().out


def test_the_backfill_of_named_pages_follows_the_tables_order(kenya):
    root, routes = kenya
    routes.update({"Nairobi County": Resp(200, NAIROBI_SHOWN), "Baringo County": Resp(200, BARINGO_SHOWN),
                   PICTURE: Resp(200, JPEG, "image/jpeg"), KENYA_ARMS: Resp(200, JPEG, "image/jpeg")})
    fotw.write_rows(root / "look" / hotw.TERMS, hotw.TERMS_COLUMNS, [{**TERMS_ROW, "permission": ""}])
    n, _, _ = net(routes)
    hotw.run(_args(root, store=["Nairobi County", "Baringo County"]), lambda m: None, n)
    fotw.write_rows(root / "look" / hotw.TERMS, hotw.TERMS_COLUMNS, [TERMS_ROW])
    fotw.write_rows(root / "p.tsv", ("code", "page"), [{"code": "KE-30", "page": "Nairobi County"},
                                                      {"code": "KE-01", "page": "Baringo County"},
                                                      {"code": "KE-99", "page": "Not Stored"}])
    n, http, _ = net(routes, cap=3)
    assert hotw.run(_args(root, pictures=True, titles=root / "p.tsv"), lambda m: None, n) == 0
    assert http.asked == [hotw.ROBOTS, PICTURE, KENYA_ARMS]          # the table's order, and no request for a page not held


def test_robots_txt_is_asked_about_each_pictures_address_and_a_refusal_stops_the_run(tmp_path):
    n, http, _ = net({"robots": Resp(200, b"User-agent: *\nDisallow: /heraldrywiki/images/\n", "text/plain"),
                      "Nairobi County": Resp(200, NAIROBI_SHOWN)})
    with pytest.raises(PermissionError):                             # robots.txt not yet read in this run
        n.get_image(PICTURE)
    n.check_robots()
    store, root = hotw.Store.open(tmp_path / "hotw"), look_root(tmp_path)
    hotw.fetch_title(n, store, "Nairobi County", "", hotw.UNPLACED)
    with pytest.raises(PermissionError, match="does not allow"):
        hotw.backfill(n, store, hotw.open_pictures(root), ["Nairobi County"])
    assert PICTURE not in http.asked and not (root / "files").exists()
    n, http, _ = net({PICTURE: Resp(403, b"no", "text/plain")})
    n.check_robots()
    with pytest.raises(PermissionError, match="refuses the picture"):    # a refused picture stops the run too
        hotw.backfill(n, store, hotw.open_pictures(root), ["Nairobi County"])
    assert http.asked == [hotw.ROBOTS, PICTURE] and fotw.read_rows(root / hotw.PICTURES) == []
    n, http, _ = net({})
    n.check_robots()
    for url in (hotw.page_url("Nairobi County"), PICTURE + "?x=1", "https://example.org/heraldrywiki/images/c/ca/N.jpg",
                "https://www.heraldry-wiki.com/heraldrywiki/images/thumb/c/ca/N.jpg/3px-N.jpg"):
        with pytest.raises(ValueError):
            n.get_image(url)
    assert http.asked == [hotw.ROBOTS]


def test_an_address_that_answers_with_something_other_than_a_picture_is_recorded_and_never_saved(tmp_path):
    n, http, _ = net({"Nairobi County": Resp(200, NAIROBI_SHOWN), PICTURE: Resp(200, b"<html>moved</html>", "text/html"),
                      OLD: Resp(200, PNG, "image/png")})
    n.check_robots()
    store, root = hotw.Store.open(tmp_path / "hotw"), look_root(tmp_path)
    pictures = hotw.open_pictures(root)
    hotw.fetch_title(n, store, "Nairobi County", "", hotw.UNPLACED, pictures=pictures)
    rows = {r["file"]: r for r in fotw.read_rows(root / hotw.PICTURES)}
    assert (rows["Nairobi.jpg"]["http_status"], rows["Nairobi.jpg"]["saved_as"]) == (hotw.NOT_IMAGE, "")
    assert [p.name for p in (root / "files").rglob("*") if p.is_file()] == ["Nairobi_old.jpg"]
    assert hotw.backfill(n, store, pictures, ["Nairobi County"])["waiting"] == 0 and http.asked.count(PICTURE) == 1


def test_the_look_view_says_where_a_cards_arms_are_kept_and_asks_nothing(kenya):
    root, routes = kenya
    routes.update({"Nairobi County": Resp(200, NAIROBI_SHOWN), PICTURE: Resp(200, JPEG, "image/jpeg"),
                   OLD: Resp(200, PNG, "image/png")})
    fotw.write_rows(root / "look" / hotw.TERMS, hotw.TERMS_COLUMNS, [TERMS_ROW])
    n, http, _ = net(routes)
    hotw.run(_args(root, store=["Nairobi County"]), lambda m: None, n)       # the whole page: its pictures with it
    assert http.asked[-2:] == [PICTURE, OLD]
    fotw.write_rows(root / "c.tsv", ("code", "page"), [{"code": "KE-30", "page": "Nairobi County"},
                                                      {"code": "KE-01", "page": "Baringo County"}])
    n, http, _ = net(routes)
    assert hotw.run(_args(root, look=root / "c.tsv"), lambda m: None, n) == 0 and http.asked == []
    row, = fotw.read_rows(root / "look" / hotw.CARDS)                # the arms only; a page not held gives no row
    assert (row["card"], row["page"], row["file"], row["saved_as"], row["bytes"]) == (
        "KE-30", "Nairobi County", "Nairobi.jpg", "files/c/ca/Nairobi.jpg", str(len(JPEG)))


def test_the_look_only_folder_is_outside_every_folder_a_build_reads_pictures_from():
    layers = hotw.picture_layers()
    assert len(layers) >= 2 and hotw.outside_layers(hotw.LOOK_ROOT, layers)
    assert not hotw.outside_layers(layers[0] / "hotw", layers) and not hotw.outside_layers(layers[-1], layers)
    assert not hotw.outside_layers(layers[0].parent, layers)         # nor a folder that holds a layer
    with pytest.raises(PermissionError, match="reads pictures from"):
        hotw.open_pictures(layers[0] / "hotw")


def test_the_wikis_rights_and_copyright_page_are_stored_before_any_picture(tmp_path):
    siteinfo = json.dumps({"query": {"general": {"sitename": "Heraldry of the World"},
                                     "rightsinfo": {"url": "", "text": ""}}}).encode()
    page = api_page("Heraldry of the World:Copyrights", 55, 77, "<p>All images are free to use with credit.</p>")
    n, http, _ = net({"Siteinfo": Resp(200, siteinfo), "Project:Copyrights": Resp(200, page)})
    n.check_robots()
    store = hotw.Store.open(tmp_path / "hotw")
    got = hotw.fetch_terms(n, store, "", tmp_path / "look", web_root=tmp_path / "web", now=lambda: "2026-12-10T00:00:00+00:00")
    assert got["title"] == "Heraldry of the World:Copyrights" and got["cite"] == f"web:{fotw.sha16(page)}"
    assert (tmp_path / "hotw" / hotw.SITEINFO).read_bytes() == siteinfo
    assert "free to use with credit" in hotw.load_web(fotw.sha16(page), tmp_path / "hotw")["text"]
    row, = fotw.read_rows(tmp_path / "look" / hotw.TERMS)
    assert row["cite"] == got["cite"] and row["snapshot"].startswith("web:") and row["permission"] == ""
    fotw.write_rows(tmp_path / "look" / hotw.TERMS, hotw.TERMS_COLUMNS, [{**row, "permission": "granted, by mail"}])
    again = hotw.record_terms(store, store.find(got["title"]), {}, tmp_path / "look", web_root=tmp_path / "web")
    assert again["permission"] == "granted, by mail"                 # a person's cell survives a new record
    assert (tmp_path / "web" / f"{row['snapshot'].removeprefix('web:')}.json").exists()
    n, _, _ = net({"Siteinfo": Resp(200, siteinfo)})
    n.check_robots()
    assert hotw.fetch_terms(n, hotw.Store.open(tmp_path / "h2"), "", tmp_path / "look2", web_root=tmp_path / "web") is None
    assert not (tmp_path / "look2" / hotw.TERMS).exists()
