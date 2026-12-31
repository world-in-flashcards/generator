"""Vexilla Mundi's store: the site's own links, the joins on codes (never a page's name), the cite."""

import pytest

from src import fotw, vexilla

COUNTRY = b"""<html><body><p>BELGIUM</p><p>Flag:</p><p>Description:</p><p>Three equal vertical bands.</p>
<table><tr><td><p>Subnational flags:</p></td><td><p>3 Regions</p><p>10 Provinces</p></td>
<td><p><a href="belgium_divisions_2.html"><img src="aaaa_layout/arrow_next01.png"></a></p>
<p><a href="belgium_divisions.html"><img src="aaaa_layout/arrow_next01.png"></a></p></td></tr>
<tr><td><p>Historical flags:</p></td><td><a href="belgium_history.html">1477</a></td></tr></table>
<a href="belgium_cities.html">x</a><a href="aaa.html">A</a></body></html>"""

LIST = b"""<html><body><p>BELGIUM</p><a href="belgium_flag.html"><img src="belgium/belgium_tableflag.png"></a>
<p>10 Provinces</p><p>Antwerp</p><p><img src="aaaa_layout/hoist_0.png"><img src="belgium/antwerp_flag.png"></p>
<p>Namur</p><p><img src="belgium/namur_flag.png"></p>
<p><img src="sponsors/promo.png"></p><p>Interested in placing an ad?</p><img src="belgium/after.png"></body></html>"""

SITEMAP = b"""<a href="aaa.html">A</a><a href="belgium_flag.html">Belgium</a><a href="belgium_history.html">h</a>
<a href="united_kingdom/wales_flag.html">Wales</a><a href="belgium_flag.html">again</a>
<a href="https://elsewhere.example/x_flag.html">off site</a>"""


def test_page_of_keeps_the_site_and_drops_html():
    assert vexilla.page_of("belgium_flag.html") == "belgium_flag"
    assert vexilla.page_of("wales_divisions.html", vexilla.page_url("united_kingdom/wales_flag")) == \
        "united_kingdom/wales_divisions"
    assert vexilla.page_of("https://elsewhere.example/a.html") is None
    assert vexilla.page_of("belgium/antwerp_flag.png") is None


def test_sitemap_lists_country_pages_once():
    assert vexilla.sitemap_countries(SITEMAP) == ["belgium_flag", "united_kingdom/wales_flag"]


def test_subnational_links_pair_labels_and_skip_other_sections():
    assert vexilla.subnational_links(COUNTRY, "belgium_flag") == [
        ("belgium_divisions_2", "3 Regions"), ("belgium_divisions", "10 Provinces")]


def test_sections_are_text_only_and_skip_layout_and_the_national_flag():
    rows = vexilla.sections(LIST, "belgium_divisions")
    assert [(r["label"], r["image_url"]) for r in rows] == [
        ("Antwerp", "https://www.vexilla-mundi.com/belgium/antwerp_flag.png"),
        ("Namur", "https://www.vexilla-mundi.com/belgium/namur_flag.png")]


def _store(tmp_path):
    store = vexilla.Store.open(tmp_path)
    for page, kind, parent, raw in (("belgium_flag", vexilla.KIND_COUNTRY, "sitemap", COUNTRY),
                                    ("belgium_divisions", vexilla.KIND_LIST, "belgium_flag", LIST),
                                    ("narnia_flag", vexilla.KIND_COUNTRY, "sitemap", b"<p>NARNIA</p>")):
        title, text = fotw.page_text(raw)
        store.put({"url": vexilla.page_url(page), "page": page, "kind": kind, "linked_from": parent,
                   "label": "", "iso3": "", "mapped_by": "", "title": title, "heading": vexilla.heading(text),
                   "fetched": "2026-10-18", "http_status": "200", "sha16": fotw.sha16(raw),
                   "bytes": str(len(raw))}, raw, text)
    return store


def test_a_level1_wikipedia_citation_joins_the_list_to_the_country_and_the_link_carries_it(tmp_path):
    store = _store(tmp_path)
    joins = vexilla.derive_joins(store, [{"code": "BE-VAN", "page": "belgium_divisions", "cite": "wiki:en:1@2"}])
    assert joins["belgium_divisions"][:2] == ("BEL", vexilla.BY_WIKIPEDIA)
    assert joins["belgium_flag"][:2] == ("BEL", vexilla.BY_COUNTRY_PAGE)
    assert joins["narnia_flag"][:2] == ("", vexilla.BY_NONE)     # its name is never read


def test_two_countries_are_a_conflict(tmp_path):
    store = _store(tmp_path)
    joins = vexilla.derive_joins(store, [{"code": "BEL", "page": "belgium_flag", "cite": "a"},
                                         {"code": "NLD", "page": "belgium_flag", "cite": "b"}])
    assert joins["belgium_flag"][:2] == ("", vexilla.CONFLICT)


def test_citations_are_read_from_wikitext():
    text = "see [https://www.vexilla-mundi.com/belgium_divisions.html Vexilla] and vexilla-mundi.com/mexico.htm"
    assert vexilla.pages_in_wikitext(text) == ["belgium_divisions", "mexico"]


def test_cite_resolves_and_the_reader_gives_the_country_pages(tmp_path):
    store = _store(tmp_path)
    vexilla.remap(store, citations=[{"code": "BEL", "page": "belgium_flag", "cite": "x"}],
                  regions=fotw.Regions(), links_path=tmp_path / "none.tsv", log=lambda *_: None)
    sha = fotw.sha16(COUNTRY)
    record = vexilla.load_web(sha, tmp_path)
    assert record["url"].endswith("belgium_flag.html") and "BELGIUM" in record["text"]
    text = vexilla.read("BE-VAN", vexilla.Store.open(tmp_path))
    assert f"web:{sha}" in text and "belgium_divisions" in text
    unjoined = fotw.read_rows(tmp_path / vexilla.UNJOINED)
    assert [r["page"] for r in unjoined] == ["narnia_flag"]


def test_a_reading_citing_a_vexilla_page_resolves_and_its_quote_is_checked(tmp_path, monkeypatch):
    from src import hotw, reading

    store_root = tmp_path / "vexilla"
    _store(store_root)
    monkeypatch.setattr(vexilla, "ROOT", store_root)
    monkeypatch.setattr(fotw, "ROOT", tmp_path / "no-fotw")       # not found in the stores before it
    monkeypatch.setattr(hotw, "ROOT", tmp_path / "no-hotw")
    cite = f"web:{fotw.sha16(COUNTRY)}"
    ruling = reading.Ruling("BEL", "flag1", reading.QUESTION, "", (cite,), "Three equal vertical bands.",
                            "a test", where="t:1")
    pages, problems = reading.pages_for([ruling], tmp_path / "no-mirror", web_root=tmp_path / "no-web",
                                        data_root=tmp_path / "no-data")
    assert not problems and pages[cite].url.endswith("belgium_flag.html")
    assert "Three equal vertical bands." in pages[cite].wikitext
    assert not [p for p in reading.verify([ruling], pages, {"BEL"}) if "quote" in p]
    wrong = reading.Ruling("BEL", "flag1", reading.QUESTION, "", (cite,), "Four bands.", "a test", where="t:2")
    assert any("the quote is not in" in p for p in reading.verify([wrong], pages, {"BEL"}))
    # a page no store holds is still refused
    _, missing = reading.pages_for([reading.Ruling("BEL", "flag1", reading.QUESTION, "", ("web:0123456789abcdef",),
                                                   "x", "", where="t:3")],
                                   tmp_path / "no-mirror", web_root=tmp_path / "no-web",
                                   data_root=tmp_path / "no-data")
    assert missing and "is not in the web store" in missing[0]


def test_a_page_fetched_again_with_other_bytes_keeps_the_bytes_a_cite_names(tmp_path):
    store = _store(tmp_path)
    old = fotw.sha16(COUNTRY)
    row = dict(store.rows["belgium_flag"])
    new_raw = COUNTRY + b"<p>changed</p>"
    title, text = fotw.page_text(new_raw)
    store.put({**row, "fetched": "2026-12-09", "sha16": fotw.sha16(new_raw), "bytes": str(len(new_raw))}, new_raw, text)
    assert (tmp_path / vexilla.SUPERSEDED_DIR / f"{old}.html").read_bytes() == COUNTRY
    assert [r["sha16"] for r in fotw.read_rows(tmp_path / vexilla.SUPERSEDED)] == [old]
    assert "BELGIUM" in vexilla.load_web(old, tmp_path)["text"]                       # the old cite resolves
    assert "changed" in vexilla.load_web(fotw.sha16(new_raw), tmp_path)["text"]       # and the new one
    # The same bytes again supersede nothing.
    store.put({**store.rows["belgium_flag"], "fetched": "2026-12-10"}, new_raw, text)
    assert len(fotw.read_rows(tmp_path / vexilla.SUPERSEDED)) == 1
    # A page the site no longer serves keeps the bytes it was cited by.
    gone = fotw.sha16(new_raw)
    store.put({**row, "title": "", "heading": "", "http_status": "404", "sha16": "", "bytes": ""})
    assert vexilla.load_web(gone, tmp_path)["url"].endswith("belgium_flag.html")
    assert vexilla.load_web(old, tmp_path) is not None
    assert vexilla.Store.open(tmp_path).rows["belgium_flag"]["http_status"] == "404"


# --- what a backfill would fetch, and a capped, resumable fetch (fake HTTP, no network) -------------

SITE_MAP = b"""<a href="index.html">home</a><a href="aaa.html">A</a><a href="belgium_flag.html">Belgium</a>
<a href="belgium_divisions.html">subnational</a><a href="belgium_cities.html">cities</a>
<a href="narnia_flag.html">Narnia</a><a href="narnia_history.html">history</a><a href="man.html">Isle of Man</a>"""
LIST_ONE = b"""<html><body><p>BELGIUM</p><a href="belgium_flag.html">up</a><a href="man.html">m</a>
<p>10 Provinces</p><p>Antwerp</p><img src="belgium/antwerp_flag.png">
<a href="belgium_divisions02.html">next</a><a href="belgium/brussels_flag.html">Brussels</a><a href="aaa.html">A</a>
</body></html>"""
LIST_TWO = b"""<html><body><p>BELGIUM</p><p>Namur</p><img src="belgium/namur_flag.png">
<a href="belgium_divisions03.html">next</a></body></html>"""
LIST_THREE = b"<html><body><p>BELGIUM</p><p>Liege</p><img src='belgium/liege_flag.png'></body></html>"
BRUSSELS = b"""<html><body><p>BRUSSELS</p><table><tr><td><p>Subnational flags:</p></td><td><p>19 Communes</p></td>
<td><a href="brussels_divisions.html">x</a></td></tr></table></body></html>"""
PAGES = {"sitemap": SITE_MAP, "belgium_flag": COUNTRY, "belgium_divisions": LIST_ONE,
         "belgium_divisions_2": b"<p>BELGIUM</p><p>3 Regions</p>", "narnia_flag": b"<p>NARNIA</p>",
         "belgium_divisions02": LIST_TWO, "belgium_divisions03": LIST_THREE, "belgium/brussels_flag": BRUSSELS,
         "belgium/brussels_divisions": b"<p>BRUSSELS</p><p>19 Communes</p>",
         "belgium_cities": b"<p>cities</p>", "belgium_history": b"<p>history</p>",
         "narnia_history": b"<p>history</p>", "man": b"<p>ISLE OF MAN</p>"}
CHAIN = ("sitemap", "belgium_flag", "belgium_divisions", "belgium_divisions_2", "narnia_flag")


class _Answer:
    def __init__(self, body: bytes = b"", status: int = 200):
        self.content, self.status_code, self.headers = body, status, {}
        self.text = body.decode("utf-8", "replace")


class _Site:
    """The site, faked: robots.txt and its pages, every request recorded; a page it lacks is a 404."""

    def __init__(self, pages=None, robots: bytes = b"User-agent: *\n", answers=None):
        self.pages = dict(PAGES if pages is None else pages)
        self.robots, self.answers, self.asked, self.agents = robots, dict(answers or {}), [], set()

    def get(self, url, headers=None, timeout=None):
        self.asked.append(url)
        self.agents.add((headers or {}).get("User-Agent", ""))
        if url in self.answers:
            return self.answers[url]
        if url == vexilla.ROBOTS:
            return _Answer(self.robots)
        page = vexilla.page_of(url)
        return _Answer(self.pages[page]) if page in self.pages else _Answer(b"gone", 404)

    def pages_asked(self):
        return [vexilla.page_of(u) for u in self.asked if u != vexilla.ROBOTS]


def _net(site, cap=None, log=None):
    slept = []
    net = vexilla.Polite(http=site, delay=15, sleep=slept.append, clock=iter(range(0, 10**6)).__next__,
                         log=log or (lambda *_: None), cap=cap, backoff=(1, 2))
    net.slept = slept
    return net


def _stored(tmp_path):
    """A store holding the chain `--fetch` follows, as an uncapped fetch leaves it."""
    store = vexilla.Store.open(tmp_path)
    vexilla.fetch(store, _net(_Site({n: PAGES[n] for n in CHAIN})))
    return store


def test_the_plan_names_what_the_stored_pages_link_and_the_store_lacks(tmp_path):
    store = _stored(tmp_path)
    before = sorted(p.name for p in tmp_path.rglob("*"))
    planned = vexilla.plan(store)
    by_group = {g: [(p.page, p.kind, p.linked_from) for p in planned if p.group == g] for g in vexilla.GROUPS}
    # the chain is exactly what the fetch stored, under the kinds and links it stored them with
    assert {p for p, _, _ in by_group["fetch"]} == set(store.rows)
    assert all(store.rows[p]["kind"] == kind and store.rows[p]["linked_from"] == parent
               for p, kind, parent in by_group["fetch"])
    assert not vexilla.waiting(store, planned, ("fetch",))
    # a list page's links: the list continued and a flag page the sitemap lacks - never the frame, nor `man`
    assert by_group["adjacent"] == [("belgium_divisions02", vexilla.KIND_LIST, "belgium_divisions"),
                                    ("belgium/brussels_flag", vexilla.KIND_COUNTRY, "belgium_divisions")]
    # the wider kinds are named, each under its own group, from the country page first, else the sitemap
    assert by_group["cities"] == [("belgium_cities", vexilla.KIND_CITIES, "belgium_flag")]
    assert by_group["history"] == [("belgium_history", vexilla.KIND_HISTORY, "belgium_flag"),
                                   ("narnia_history", vexilla.KIND_HISTORY, "sitemap")]
    assert by_group["other"] == [("man", vexilla.KIND_OTHER, "sitemap")]
    assert [p.page for p in vexilla.waiting(store, planned, vexilla.chosen(adjacent=True))] == \
        ["belgium_divisions02", "belgium/brussels_flag"]
    report = vexilla.plan_report(store, planned, vexilla.chosen(adjacent=True), pause=15, cap=2)
    assert "2 wait of 2: 1 country (1 wait), 1 subdivision-list (1 wait)" in report
    assert "would request 2 pages and robots.txt: 3 requests, about 45 s at 15 s a request" in report
    assert "at --max-requests 2: 2 runs" in report
    assert "would request nothing" in vexilla.plan_report(store, planned)
    assert sorted(p.name for p in tmp_path.rglob("*")) == before            # measuring writes nothing
    assert "0 planned pages wait; 2 more that the stored list pages link" in vexilla.waiting_line(store)


def test_a_wildcard_rule_bars_a_page_and_an_unread_robots_txt_every_page():
    net = _net(_Site(robots=b"User-agent: *\nDisallow: /*_history\n"))
    net.check_robots()
    assert net.allowed(vexilla.page_url("belgium_flag")) and not net.allowed(vexilla.page_url("belgium_history"))
    for status in (400, 500):
        net = _net(_Site(answers={vexilla.ROBOTS: _Answer(b"", status)}))
        with pytest.raises(PermissionError, match="not read"):
            net.check_robots()


def test_a_page_the_site_answered_404_for_is_answered_not_waiting(tmp_path):
    store = _stored(tmp_path)
    site = _Site({n: PAGES[n] for n in ("sitemap", "belgium/brussels_flag")})         # no second list page
    vexilla.fetch(store, _net(site), adjacent=True)
    assert store.rows["belgium_divisions02"]["http_status"] == "404"
    held = vexilla.Store.open(tmp_path)
    assert not vexilla.waiting(held, vexilla.plan(held), vexilla.chosen(adjacent=True))
    again = _Site()
    vexilla.fetch(held, _net(again), adjacent=True)
    assert again.asked == []                                                # nor asked a second time


def test_the_plan_file_is_written_only_when_asked_for(tmp_path, capsys):
    _stored(tmp_path)
    before = sorted(p.name for p in tmp_path.rglob("*"))
    assert vexilla.main(["--plan", "--adjacent", "--root", str(tmp_path)]) == 0
    assert sorted(p.name for p in tmp_path.rglob("*")) == before
    assert "2 wait of 2" in capsys.readouterr().out
    assert vexilla.main(["--plan", "--write-plan", "--root", str(tmp_path)]) == 0
    rows = {r["page"]: r for r in fotw.read_rows(tmp_path / vexilla.PLAN)}
    assert rows["belgium_flag"]["state"] == vexilla.HELD and rows["belgium_divisions02"]["state"] == vexilla.WAITS
    assert rows["belgium_divisions02"]["group"] == "adjacent" and rows["man"]["group"] == "other"


def test_an_adjacent_fetch_follows_the_links_as_far_as_they_go_and_asks_no_page_twice(tmp_path):
    store = _stored(tmp_path)
    site = _Site()
    net = _net(site)
    net.check_robots()
    counts = vexilla.fetch(store, net, adjacent=True)
    # the continued list, the page it is continued on in turn, the flag page and that page's own list
    assert site.pages_asked() == ["belgium_divisions02", "belgium/brussels_flag", "belgium_divisions03",
                                  "belgium/brussels_divisions"]
    assert site.asked[0] == vexilla.ROBOTS and len(site.agents) == 1 and "@" not in next(iter(site.agents))
    assert counts["list-fetched"] == 3 and counts["country-fetched"] == 1
    assert net.slept and all(gap == 14 for gap in net.slept)                # one request at a time, the pause between
    assert store.rows["belgium_divisions03"]["linked_from"] == "belgium_divisions02"
    # nothing of a wider kind was asked for: each is off unless named
    assert not {"belgium_cities", "belgium_history", "man"} & set(store.rows)
    wide = _Site()
    vexilla.fetch(store, _net(wide), adjacent=True, also=("cities", "other"))
    assert wide.pages_asked() == ["belgium_cities", "man"]
    assert store.rows["belgium_cities"]["kind"] == vexilla.KIND_CITIES
    labels = {r["label"] for r in fotw.read_rows(tmp_path / vexilla.SECTIONS)}
    assert {"Antwerp", "Namur", "Liege"} <= labels                           # a continued list's sections are kept


def test_a_capped_fetch_stops_cleanly_and_the_same_command_resumes(tmp_path):
    store = vexilla.Store.open(tmp_path)
    first = _Site()
    net = _net(first, cap=3)
    net.check_robots()
    with pytest.raises(vexilla.CapReached):
        vexilla.fetch(store, net, adjacent=True)
    assert net.requests == 3 and first.pages_asked() == ["sitemap", "belgium_flag"]
    assert set(vexilla.Store.open(tmp_path).rows) == {"sitemap", "belgium_flag"}      # each page saved as it came
    second = _Site()
    net = _net(second, cap=100)
    net.check_robots()
    vexilla.fetch(vexilla.Store.open(tmp_path), net, adjacent=True)
    assert not set(first.pages_asked()) & set(second.pages_asked())         # a rerun goes on where the last stopped
    held = vexilla.Store.open(tmp_path)
    assert not vexilla.waiting(held, vexilla.plan(held), vexilla.chosen(adjacent=True))
    assert len(second.pages_asked()) == 7 and net.requests == 8


def _args(tmp_path, **over):
    import argparse

    base = {"adjacent": True, "also": [], "pause": 15, "max_requests": None, "refresh": False, "root": tmp_path}
    return argparse.Namespace(**{**base, **over})


@pytest.fixture
def offline_joins(tmp_path, monkeypatch):
    """The joins a fetch ends with, kept off the real mirror and tables."""
    monkeypatch.setattr(vexilla, "wikipedia_citations", lambda mirror=None: [])
    monkeypatch.setattr(fotw, "load_regions", lambda *a, **k: fotw.Regions())
    monkeypatch.setattr(vexilla, "LINKS", tmp_path / "no_links.tsv")


def test_a_run_ends_with_its_request_count_whatever_stopped_it(tmp_path, offline_joins, capsys):
    lines = []
    site = _Site()
    code = vexilla.run_fetch(_args(tmp_path, max_requests=4), vexilla.Store.open(tmp_path), lines.append,
                             _net(site, cap=4, log=lines.append))
    assert code == 0 and len(site.asked) == 4                                # robots.txt, the sitemap, two countries
    # the two lists the stored country page names wait; what they link is planned once they are stored
    assert "the cap of 4 requests is spent: 2 planned pages wait beyond the cap - the same command resumes" in lines[-2]
    assert lines[-1].endswith("this run: 4 requests.")
    assert fotw.read_rows(tmp_path / vexilla.JOINS)                          # the joins are derived all the same


@pytest.mark.parametrize("status", [403, 429])
def test_a_refusal_stops_the_run_at_once_with_no_retry(tmp_path, offline_joins, capsys, status):
    lines = []
    refused = vexilla.page_url("belgium_flag")
    site = _Site(answers={refused: _Answer(b"no", status)})
    net = _net(site, log=lines.append)
    code = vexilla.run_fetch(_args(tmp_path), vexilla.Store.open(tmp_path), lines.append, net)
    assert code == 4
    assert site.asked == [vexilla.ROBOTS, vexilla.page_url("sitemap"), refused]      # asked once, nothing after it
    assert f"answered {status} - stopping" in lines[-2] and lines[-1].endswith("this run: 3 requests.")
    assert "belgium_flag" not in vexilla.Store.open(tmp_path).rows           # a refusal is no answer about the page
    assert all(gap == 14 for gap in net.slept)                               # and never a backoff


def test_a_bot_check_stops_the_run_and_stores_nothing_of_it(tmp_path, offline_joins, capsys):
    lines = []
    site = _Site(answers={vexilla.page_url("belgium_flag"): _Answer(b"<html>Please solve this CAPTCHA</html>", 503)})
    code = vexilla.run_fetch(_args(tmp_path), vexilla.Store.open(tmp_path), lines.append, _net(site, log=lines.append))
    assert code == 5 and len(site.asked) == 3 and "bot check" in lines[-2]
    assert "belgium_flag" not in vexilla.Store.open(tmp_path).rows


@pytest.mark.parametrize("robots, status", [(b"User-agent: *\nDisallow: /\n", 200), (b"", 503), (b"", 403)])
def test_robots_txt_is_read_first_and_a_refusal_there_asks_for_no_page(tmp_path, offline_joins, capsys, robots, status):
    lines = []
    site = _Site(answers={vexilla.ROBOTS: _Answer(robots, status)})
    code = vexilla.run_fetch(_args(tmp_path), vexilla.Store.open(tmp_path), lines.append, _net(site, log=lines.append))
    assert code == 4 and set(site.asked) == {vexilla.ROBOTS} and not vexilla.Store.open(tmp_path).rows
    assert lines[-1].endswith(f"this run: {len(site.asked)} requests.")


def test_robots_txts_crawl_delay_outranks_a_shorter_pause(tmp_path):
    net = _net(_Site(robots=b"User-agent: *\nCrawl-delay: 40\n"))
    net.check_robots()
    assert net.delay == 40


def test_a_continued_list_takes_the_country_its_chain_starts_at_and_a_linked_flag_page_does_not(tmp_path):
    store = _stored(tmp_path)
    vexilla.fetch(store, _net(_Site()), adjacent=True)
    joins = vexilla.derive_joins(store, [{"code": "BEL", "page": "belgium_flag", "cite": "wiki:en:1@2"}])
    assert joins["belgium_divisions"] == ("BEL", vexilla.BY_COUNTRY_PAGE, "linked from belgium_flag")
    assert joins["belgium_divisions03"] == ("BEL", vexilla.BY_COUNTRY_PAGE,
                                            "linked from belgium_flag through belgium_divisions02")
    # a flag page a list links starts a chain of its own: its name and the list that links it join nothing
    assert joins["belgium/brussels_flag"][:2] == ("", vexilla.BY_NONE)
    assert joins["belgium/brussels_divisions"][:2] == ("", vexilla.BY_NONE)
