"""Flags of the World's pages, stored as text a reading can cite.

No test reaches the network: FOTW and robots.txt are small fakes, the clock and the sleep are
counters. Everything else - the index, the mapping, the applier's page lookup - is the real code over
files in a temporary directory.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
from pathlib import Path

import pytest

from src import fotw, notedata, reading

PAGE = (b'<html><head><title>Washington (U.S.)</title><script>var x = "hidden";</script></head>'
        b'<body><h1>Washington (U.S.)</h1><p>The flag was adopted in 1923. Ant\xf3nio reported it.</p>'
        b'<p><a href="us-wa-cs.html">Construction sheet</a> <a href="us-wa-ki.html">King County</a>'
        b' <a href="../images/u/us-wa.gif">image</a> <a href="https://example.org/x.html">elsewhere</a></p>'
        b'</body></html>')


def regions(**iso_to_code) -> fotw.Regions:
    codes = sorted(set(iso_to_code.values()) | set(iso_to_code.get("_extra", ())))
    r = fotw.Regions()
    for code in codes:
        r.by_country.setdefault(notedata.country_of(code), []).append(code)
    r.iso_to_code = {k.replace("_", "-"): v for k, v in iso_to_code.items() if k != "_extra"}
    return r


# ---------------------------------------------------------------------------- links and page shapes

def test_links_keep_only_fotw_html_pages_in_order_and_once():
    got = fotw.anchors(PAGE, "us-wa")
    assert got == [("us-wa-cs", "Construction sheet"), ("us-wa-ki", "King County")]
    assert fotw.page_of("us-wa.html#top", fotw.page_url("us")) == "us-wa"
    assert fotw.page_of("https://www.crwflags.com/fotw/flags/jp-13.html", fotw.page_url("jp")) == "jp-13"
    assert fotw.page_of("us^mil.html", fotw.page_url("us")) is None          # an organisation page
    assert fotw.page_of("../images/u/us-wa.gif", fotw.page_url("us")) is None


@pytest.mark.parametrize("name, index", [
    ("jp-", True), ("fr-reg", True), ("us-state", True), ("ke_index", True), ("tr-prov", True),
    ("jp_", False), ("us-wa", False), ("us_orgs", False), ("us-dept", False), ("fr-depts", False),
])
def test_index_pages_are_told_by_fotws_own_page_names(name, index):
    assert fotw.is_index_page(name, name[:2]) is index


@pytest.mark.parametrize("name, token", [
    ("us-wa", "wa"), ("jp-13", "13"), ("fr-r-br", "br"), ("ke-bar", "bar"),
    ("us-wa-ki", None), ("fr-34-mp", None), ("us-wamun", None), ("br-spmu1", None),
    ("ru-1917", None), ("in-hist", None), ("ng-pres", None), ("us_orgs", None),
])
def test_only_the_first_level_shape_is_a_subdivision(name, token):
    assert fotw.subdivision_token(name, name[:2]) == token


def test_a_latin1_page_is_decoded_as_latin1_and_extracted_as_snapshot_extracts():
    title, text = fotw.page_text(PAGE)
    assert title == "Washington (U.S.)"
    assert "António reported it." in text and "hidden" not in text


# ---------------------------------------------------------------------------- mapping: never by name

def test_a_page_wikidata_names_maps_to_that_region():
    by_id = fotw.ids_by_page([{"code": "JP-32", "item": "Q1", "via": "P163", "fotw_id": "jp-32"}])
    assert fotw.map_page("jp-32", fotw.SUBDIVISION, "JPN", "", by_id, regions(JP_32="JP-32"), "jp") == \
        ("JP-32", fotw.BY_P3089)


def test_an_iso_code_the_text_labels_maps_through_the_crosswalk():
    text = "Bavaria. ISO 3166-2: DE-BY. Adopted 1953."
    assert fotw.map_page("de-by", fotw.SUBDIVISION, "DEU", text, {}, regions(DE_BY="DEU.2_1"), "de") == \
        ("DEU.2_1", fotw.BY_ISO)


def test_the_page_name_and_title_are_never_read_as_a_code():
    # Measured on FOTW: `de-st` is Starnberg County, while DE-ST is Saxony-Anhalt.
    text = "Saxony-Anhalt (Germany)\nStarnberg County"
    assert fotw.map_page("de-st", fotw.SUBDIVISION, "DEU", text, {}, regions(DE_ST="DEU.13_1"), "de") == \
        ("", fotw.BY_NONE)


def test_an_index_listing_several_codes_maps_to_none():
    text = "ISO 3166-2: DE-BY ... ISO 3166-2: DE-BW"
    got = fotw.map_page("de-x", fotw.SUBDIVISION, "DEU", text, {}, regions(DE_BY="DEU.2_1", DE_BW="DEU.1_1"), "de")
    assert got == ("", fotw.BY_NONE)


def test_the_two_methods_disagreeing_map_to_neither():
    by_id = {"de-by": {"DEU.1_1"}}
    text = "ISO 3166-2: DE-BY"
    got = fotw.map_page("de-by", fotw.SUBDIVISION, "DEU", text, by_id, regions(DE_BY="DEU.2_1", DE_BW="DEU.1_1"), "de")
    assert got == ("", fotw.CONFLICT)


def test_a_capitalised_label_and_a_bare_russian_code_are_read():
    # Canada prints `Code`; every Russian page prints the subdivision part alone (measured 2026-09-27).
    assert fotw.iso_codes_in_text("ISO 3166-2 Code: CA-NL (formerly CA-NF)", "ca") == {"CA-NL"}
    text = "License plate code: 77 • Ham radio code: MA • ISO 3166-2 code: MOW"
    assert fotw.iso_codes_in_text(text, "ru") == {"RU-MOW"}
    assert fotw.map_page("ru-mow", fotw.SUBDIVISION, "RUS", text, {}, regions(RU_MOW="RUS.43_1"), "ru") ==         ("RUS.43_1", fotw.BY_ISO)
    # A bare code needs the explicit `3166-2` label; the licence plate and ham radio codes are not it.
    assert fotw.iso_codes_in_text("Ham radio code: MA", "ru") == set()


def test_a_page_its_title_marks_obsolete_or_historical_maps_to_nothing():
    by_wiki = {"fr-if": {"FRA.8_1"}}
    for title in ("@Obsolete page", "Île-de-France (Traditional province, France)",
                  "Historic Flags of Newfoundland (Canada)", "Western State, Nigeria (1967 - 1970)",
                  "Republic of Hatay (1937-1939)"):
        assert fotw.map_page("fr-if", fotw.SUBDIVISION, "FRA", "", {}, _regions("FRA.8_1"), "fr", by_wiki,
                             title) == ("", fotw.NOT_CURRENT), title
    # A date the design took, or an open range, is not an end.
    for title in ("Oaxaca, Mexico", "Kosovo (2008-)", "Aceh (1959)"):
        assert not fotw.not_current(title), title


def test_a_country_page_is_the_country_cards_code_and_an_index_maps_to_nothing():
    assert fotw.map_page("de", fotw.COUNTRY, "DEU", "", {}, fotw.Regions(), "de") == ("DEU", fotw.BY_COUNTRY)
    assert fotw.map_page("de-", fotw.SUBDIVISION_INDEX, "DEU", "ISO 3166-2: DE-BY", {}, regions(DE_BY="DEU.2_1"),
                         "de") == ("", fotw.BY_NONE)


def test_only_an_agreed_crosswalk_key_reaches_a_gid(tmp_path):
    header = list(notedata.COLUMNS) + list(notedata.EXTRA_COLUMNS)
    notes = tmp_path / "regions.tsv"
    with io.open(notes, "w", encoding="utf-8-sig", newline="") as h:
        w = csv.writer(h, delimiter="\t", lineterminator="\n")
        w.writerow(header)
        for code in ("DEU.2_1", "DEU.1_1", "DEU.3_1", "US-WA", "DEU"):
            w.writerow([code] + [""] * (len(header) - 1))
    crosswalk = tmp_path / "crosswalk.json"
    crosswalk.write_text(json.dumps({"matches": [
        {"code": "DEU.2_1", "key": "DE-BY", "key_verdict": "agreed"},
        {"code": "DEU.1_1", "key": "DE-BW", "key_verdict": "one-source"},
        {"code": "DEU.3_1", "key": None, "key_verdict": "disagreed"},
    ]}), encoding="utf-8")
    got = fotw.load_regions(notes, crosswalk)
    assert got.iso_to_code == {"DE-BY": "DEU.2_1", "US-WA": "US-WA"}
    assert sorted(got.by_country["DEU"]) == ["DEU.1_1", "DEU.2_1", "DEU.3_1"]


def test_wikidata_ids_are_keyed_on_the_page_for_level_one_codes_only():
    rows = [{"code": "JP-32", "item": "Q1", "via": "P163", "fotw_id": "jp-32"},
            {"code": "JPN", "item": "Q17", "via": "P163", "fotw_id": "jp"},
            {"code": "US-WA", "item": "Q2", "via": "item", "fotw_id": "us$odd"}]
    assert fotw.ids_by_page(rows) == {"jp-32": {"JP-32"}}


# ---------------------------------------------------------------------------- the plan

def _index(*names) -> bytes:
    return ("<html><body>" + "".join(f'<a href="{n}.html">{n}</a>' for n in names) + "</body></html>").encode()


def test_a_crowded_index_is_left_over_cap_and_a_page_wikidata_names_is_still_fetched():
    municipalities = [f"ee-m{n}" for n in range(60)]
    plan = fotw.plan_subdivisions("EST", "ee", {"ee-": _index("ee-harju", *municipalities)}, units=15,
                                  wikidata_pages={"ee-harju", "ee-saare"})
    decision = {c.page: c.decision for c in plan}
    assert decision["ee-harju"] == fotw.FETCH and decision["ee-m0"] == fotw.OVER_CAP
    saare = next(c for c in plan if c.page == "ee-saare")        # unlinked: discovered through Wikidata
    assert saare.found_on == fotw.FOUND_BY_WIKIDATA and saare.decision == fotw.FETCH


def test_a_page_a_sparse_index_also_links_is_fetched_despite_a_crowded_one():
    plan = fotw.plan_subdivisions("FRA", "fr", {"fr-prov": _index(*[f"fr-p{n}" for n in range(40)], "fr-r-br"),
                                                "fr-reg": _index("fr-r-br", "fr-r-co", "fr-34-mp")},
                                  units=13, wikidata_pages=set())
    decision = {c.page: c.decision for c in plan}
    assert decision["fr-r-br"] == decision["fr-r-co"] == fotw.FETCH
    assert decision["fr-p0"] == fotw.OVER_CAP and "fr-34-mp" not in decision


def test_a_specification_page_is_found_by_its_link_text():
    assert fotw.spec_pages(PAGE, "us-wa", "us") == ["us-wa-cs"]


# ---------------------------------------------------------------------------- the index writer

def test_a_page_is_stored_as_html_and_text_and_indexed_by_its_content(tmp_path):
    store = fotw.Store.open(tmp_path)
    _, text = fotw.page_text(PAGE)
    store.put(fotw.index_row(fotw.page_url("us-wa"), "us-wa", "USA", "US-WA", fotw.SUBDIVISION,
                             "Washington (U.S.)", "2026-09-26T00:00:00+00:00", 200, PAGE, fotw.BY_P3089), PAGE, text)
    sha = hashlib.sha256(PAGE).hexdigest()[:16]
    assert (tmp_path / "USA" / "us-wa.html").read_bytes() == PAGE
    assert "adopted in 1923" in (tmp_path / "USA" / "us-wa.txt").read_text(encoding="utf-8")
    with io.open(tmp_path / fotw.INDEX, encoding="utf-8", newline="") as h:
        lines = h.read().splitlines()
    assert lines[0].split("\t") == list(fotw.COLUMNS)
    assert lines[1].split("\t") == [fotw.page_url("us-wa"), "us-wa", "USA", "US-WA", "subdivision",
                                    "Washington (U.S.)", "2026-09-26T00:00:00+00:00", "200", sha,
                                    str(len(PAGE)), "wikidata-P3089"]
    assert fotw.load_web(sha, tmp_path)["text"] == text


def test_a_changed_page_keeps_its_old_cite_resolvable(tmp_path):
    store = fotw.Store.open(tmp_path)
    new = PAGE.replace(b"1923", b"1967")
    for body in (PAGE, new):
        store.put(fotw.index_row("u", "us-wa", "USA", "", fotw.SUBDIVISION, "", "t", 200, body), body,
                  fotw.page_text(body)[1])
    old_sha, new_sha = (hashlib.sha256(b).hexdigest()[:16] for b in (PAGE, new))
    assert "1923" in fotw.load_web(old_sha, tmp_path)["text"]
    assert "1967" in fotw.load_web(new_sha, tmp_path)["text"]


def test_a_file_that_no_longer_hashes_to_its_cite_is_not_returned(tmp_path):
    store = fotw.Store.open(tmp_path)
    store.put(fotw.index_row("u", "us-wa", "USA", "", fotw.SUBDIVISION, "", "t", 200, PAGE), PAGE, "text")
    (tmp_path / "USA" / "us-wa.html").write_bytes(b"edited")
    assert fotw.load_web(hashlib.sha256(PAGE).hexdigest()[:16], tmp_path) is None


# ---------------------------------------------------------------------------- politeness

class Resp:
    def __init__(self, status=200, body=PAGE, headers=None):
        self.status_code, self.content = status, body
        self.text = body.decode("latin-1")
        self.headers = {"Content-Type": "text/html", **(headers or {})}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class Http:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def get(self, url, headers=None, timeout=None):
        self.calls.append((url, dict(headers or {})))
        return self.responses.pop(0)


class Clock:
    def __init__(self):
        self.now, self.slept = 0.0, []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


def polite(*responses):
    clock = Clock()
    net = fotw.Polite(Http(*responses), sleep=clock.sleep, clock=clock, log=lambda m: None)
    return net, clock


def test_requests_are_spaced_and_carry_the_projects_agent():
    net, clock = polite(Resp(), Resp())
    net.get("a")
    net.get("b")
    assert clock.slept == [fotw.DELAY_SECONDS]
    from src.wikidata import USER_AGENT
    assert net.http.calls[0][1]["User-Agent"] == USER_AGENT


def test_the_site_indexes_follow_their_own_links_and_are_kept_once(tmp_path):
    a = b'<html><title>Keywords A</title><a href="keywordb.html">B</a> <a href="az-ab.html">absheron</a></html>'
    b = b'<html><title>Keywords B</title><a href="keyworda.html">A</a> <a href="by-br.html">brest</a></html>'
    net, clock = polite(Resp(body=a), Resp(body=b))
    got = fotw.fetch_site_indexes(net, tmp_path, ["keyworda"], log=lambda m: None)
    assert sorted(got) == ["keyworda", "keywordb"] and len(clock.slept) == 1
    rows = fotw.read_rows(tmp_path / fotw.SITE_DIR / fotw.SITE_INDEX)
    assert [(r["page"], r["found_on"], r["http_status"]) for r in rows] == [
        ("keyworda", "stored-pages", "200"), ("keywordb", "keyworda", "200")]
    assert ("az-ab", "absheron", "absheron") in fotw.site_index_entries(a, "keyworda")
    dl = (b'<DT><strong><a name="absheron">absheron</a></strong><DD><a href="az-ab.html">absheron rayon '
          b'(azerbaijan)</a> | <a href="az_uni.html#x">baku state university</a> |')
    assert fotw.site_index_entries(dl, "keyworda") == [("az-ab", "absheron", "absheron rayon (azerbaijan)"),
                                                       ("az_uni", "absheron", "baku state university")]
    again, _ = polite()                                   # held: nothing is requested again
    assert sorted(fotw.fetch_site_indexes(again, tmp_path, ["keyworda"], log=lambda m: None)) == ["keyworda", "keywordb"]
    assert again.requests == 0


def test_a_bot_check_stops_the_site_index_fetch(tmp_path):
    net, _ = polite(Resp(body=b"<html><title>Just a moment</title>Checking your browser before accessing</html>"))
    with pytest.raises(fotw.BotCheck):
        fotw.fetch_site_indexes(net, tmp_path, ["keyworda"], log=lambda m: None)
    assert not (tmp_path / fotw.SITE_DIR / "keyworda.html").exists()


def test_a_503_backs_off_exponentially_and_honours_retry_after():
    net, clock = polite(Resp(503), Resp(429, headers={"Retry-After": "99"}), Resp())
    assert net.get("a").status_code == 200
    assert clock.slept[0] == fotw.BACKOFF_SECONDS[0] and 99 in clock.slept


def test_robots_that_disallow_the_pages_stop_the_run():
    net, _ = polite(Resp(body=b"User-agent: *\nDisallow: /fotw/\n"))
    with pytest.raises(PermissionError):
        net.check_robots()


def test_a_robots_txt_that_is_not_read_stops_the_run_and_one_that_is_not_there_allows():
    for status in (403, 429, 503):
        net, _ = polite(*[Resp(status, b"")] * (len(fotw.BACKOFF_SECONDS) + 1))
        with pytest.raises(PermissionError, match="not read"):
            net.check_robots()
    net, _ = polite(Resp(404, b""))
    net.check_robots()
    assert net.allowed(fotw.page_url("us-wa"))


def test_a_wildcard_rule_bars_a_page():
    net, _ = polite(Resp(body=b"User-agent: *\nDisallow: /*us-wa.html$\n"))
    net.check_robots()
    assert not net.allowed(fotw.page_url("us-wa")) and net.allowed(fotw.page_url("us-or"))


def test_a_crawl_delay_longer_than_ours_is_obeyed():
    net, _ = polite(Resp(body=b"User-agent: *\nCrawl-delay: 12\nDisallow: /troop780/\n"))
    net.check_robots()
    assert net.delay == 12


def test_a_held_page_is_never_requested_and_a_refresh_is_conditional(tmp_path):
    store = fotw.Store.open(tmp_path)
    net, _ = polite(Resp(headers={"ETag": '"v1"'}), Resp(304))
    fotw.fetch_page(net, store, "us-wa", "USA", fotw.SUBDIVISION)
    assert fotw.fetch_page(net, store, "us-wa", "USA", fotw.SUBDIVISION) == PAGE
    assert len(net.http.calls) == 1
    assert fotw.fetch_page(net, store, "us-wa", "USA", fotw.SUBDIVISION, refresh=True) == PAGE
    assert net.http.calls[1][1]["If-None-Match"] == '"v1"'


def test_a_missing_page_is_recorded_and_not_asked_again(tmp_path):
    store = fotw.Store.open(tmp_path)
    net, _ = polite(Resp(404))
    assert fotw.fetch_page(net, store, "us-xx", "USA", fotw.SUBDIVISION) is None
    assert store.rows["us-xx"]["http_status"] == "404" and store.held("us-xx")


def test_repeated_failures_pause_then_stop_cleanly():
    slept = []
    health = fotw.Health(sleep=slept.append, log=lambda m: None)
    with pytest.raises(fotw.SiteStruggling):
        for _ in range(fotw.FAILURES_BEFORE_PAUSE * (fotw.PAUSES_BEFORE_STOP + 1)):
            health.failed("x")
    assert slept == [fotw.PAUSE_SECONDS] * fotw.PAUSES_BEFORE_STOP


# ---------------------------------------------------------------------------- through the applier

@pytest.fixture
def stored_fotw(tmp_path, monkeypatch):
    root = tmp_path / "fotw"
    monkeypatch.setattr(fotw, "ROOT", root)
    store = fotw.Store.open(root)
    _, text = fotw.page_text(PAGE)
    store.put(fotw.index_row(fotw.page_url("us-wa"), "us-wa", "USA", "US-WA", fotw.SUBDIVISION,
                             "Washington (U.S.)", "t", 200, PAGE), PAGE, text)
    (tmp_path / "wiki").mkdir()
    return {"cite": "web:" + hashlib.sha256(PAGE).hexdigest()[:16], "tmp": tmp_path}


def _rulings(tmp: Path, *rows):
    path = tmp / "rulings.tsv"
    with io.open(path, "w", encoding="utf-8", newline="") as h:
        w = csv.writer(h, delimiter="\t", lineterminator="\n")
        w.writerow(reading.COLUMNS + (reading.READER_COLUMN,))
        w.writerows(rows)
    return reading.load(path)[0]


def test_a_fotw_cite_resolves_and_a_quote_on_the_page_passes(stored_fotw):
    tmp = stored_fotw["tmp"]
    got = _rulings(tmp, ["US-WA", "descFlag1", "value", "Adopted 1923", stored_fotw["cite"],
                         "The flag was adopted in 1923.", "", "test"])
    pages, missing = reading.pages_for(got, tmp / "wiki", tmp / "web")
    assert not missing
    page = pages[stored_fotw["cite"]]
    assert page.title == "Washington (U.S.)" and page.url == fotw.page_url("us-wa")
    assert reading.verify(got, pages, {"US-WA"}) == []


def test_a_quote_not_on_the_fotw_page_fails(stored_fotw):
    tmp = stored_fotw["tmp"]
    got = _rulings(tmp, ["US-WA", "descFlag1", "value", "Adopted 1889", stored_fotw["cite"],
                         "The flag was adopted in 1889.", "", "test"])
    pages, _ = reading.pages_for(got, tmp / "wiki", tmp / "web")
    assert "the quote is not in" in reading.verify(got, pages, {"US-WA"})[0]


def test_an_unknown_sha_is_in_neither_store(stored_fotw):
    tmp = stored_fotw["tmp"]
    got = _rulings(tmp, ["US-WA", "descFlag1", "value", "x", "web:ffffffffffffffff", "x", "", "test"])
    _, missing = reading.pages_for(got, tmp / "wiki", tmp / "web")
    assert "is not in the web store" in missing[0]


# ---------------------------------------------------------------------------- a region's own Wikipedia pages

def test_fotw_ids_are_read_from_templates_and_mirror_urls():
    text = ("{{FOTW|id=au-ql|title=Queensland}} {{fotw | id = DE-HH) | title=x}} {{FOTW|nl-li|Limburg}} "
            "[https://www.crwflags.com/fotw/flags/us-wa.html#top Washington] "
            "[http://www.fotw.info/flags/es-m.html Madrid] [http://flagspot.net/flags/ru-21.html x] "
            "[http://fotw.fivestarflags.com/ca-qc.html y] [http://www.crwflags.com/fotw/Flags/br-pe.html z] "
            "[http://www.crwflags.com/fotw/images/u/us-wa.gif image]")
    assert fotw.fotw_ids_in_wikitext(text) == ["us-wa", "es-m", "ru-21", "ca-qc", "br-pe", "au-ql", "de-hh",
                                               "nl-li"]


def _tsv(path, header, rows):
    with io.open(path, "w", encoding="utf-8", newline="") as h:
        w = csv.writer(h, delimiter="\t", lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def test_only_a_page_filed_under_one_region_alone_is_its_own(tmp_path):
    _tsv(tmp_path / "index.tsv", ["code", "country", "item", "wiki", "title", "pageid", "revid", "file", "why"],
         [["AFG.25_1", "AFG", "Q1", "en", "Paktika Province", "1", "1", "en/1.json", "english"],
          ["AFG", "AFG", "Q889", "en", "Afghanistan", "2", "1", "en/2.json", "english"]])
    _tsv(tmp_path / "followup_index.tsv",
         ["scope", "kind", "wiki", "title", "pageid", "revid", "file", "why", "status"],
         [["AFG", "flag", "en", "Flag of Afghanistan", "3", "1", "en/3.json", "", "stored"],
          ["AFG.25_1", "flag-or-arms-page", "en", "Flag of Afghanistan", "3", "1", "en/3.json", "", "reused"],
          ["AFG.25_1", "coat-of-arms", "en", "Arms of Paktika", "4", "1", "en/4.json", "", "stored"],
          ["AFG.1_1 AFG.2_1", "flag", "en", "Shared flag", "5", "1", "en/5.json", "", "stored"],
          ["AFG.25_1", "flag-gallery", "en", "Flags of Afghanistan", "6", "1", "en/6.json", "", "stored"]])
    got = {(r["code"], r["file"]) for r in fotw.own_wikipedia_pages(tmp_path)}
    # Paktika's link to the national flag is also filed under AFG; a two-region scope and a gallery
    # are nobody's own.
    assert got == {("AFG.25_1", "en/1.json"), ("AFG.25_1", "en/4.json")}


def _cite(code, page, wiki="en", pageid="1"):
    return {"code": code, "wiki": wiki, "pageid": pageid, "revid": "1", "title": "t", "via": "flag",
            "fotw_id": page}


CC = {"USA": "us", "BRA": "br", "ITA": "it", "KAZ": "kz", "RUS": "ru"}


def test_a_wikipedia_cite_counts_only_in_the_regions_own_first_level_shape():
    rows = [_cite("US-WA", "us-wa"), _cite("US-OR", "us"), _cite("US-ID", "us-id-bo"), _cite("US-NV", "ca-qc"),
            _cite("KZ-71", "kz-reg")]
    ok, ambiguous = fotw.wiki_ids_by_page(rows, CC)
    assert ok == {"us-wa": {"US-WA"}} and not ambiguous


def test_a_page_two_regions_cite_goes_to_neither():
    rows = [_cite("US-CT", "us-neng"), _cite("US-MA", "us-neng"), _cite("US-MA", "us-ma", pageid="2"),
            _cite("US-MA", "us-ma", wiki="es")]
    ok, ambiguous = fotw.wiki_ids_by_page(rows, CC)
    assert ok == {"us-ma": {"US-MA"}} and ambiguous["us-neng"] == {"US-CT", "US-MA"}


def test_a_region_keeps_the_page_more_of_its_pages_cite_and_a_tie_keeps_none():
    rows = [_cite("BRA.17_1", "br-pe", "en", "1"), _cite("BRA.17_1", "br-pe", "pt", "2"),
            _cite("BRA.17_1", "br-perev", "pt", "2"),
            _cite("ITA.16_1", "it-tus", "en", "3"), _cite("ITA.16_1", "it-si", "it", "4")]
    ok, ambiguous = fotw.wiki_ids_by_page(rows, CC)
    assert ok == {"br-pe": {"BRA.17_1"}}
    assert ambiguous == {"it-tus": {"ITA.16_1"}, "it-si": {"ITA.16_1"}}


def test_a_page_extending_another_first_level_page_by_two_letters_is_a_variant():
    known = {"USA": {"us-al", "us-il"}, "ITA": {"it-lo", "it-lom"}}
    rows = [_cite("US-AL", "us-almob"), _cite("US-IL", "us-il100"), _cite("ITA.10_1", "it-lom")]
    ok, _ = fotw.wiki_ids_by_page(rows, CC, known)
    # Mobile's page is not Alabama's; Lombardy's `it-lom` beside the province `it-lo` stays.
    assert ok == {"it-lom": {"ITA.10_1"}}


def test_a_stale_page_is_set_aside_before_a_regions_pages_are_compared():
    # Newfoundland's articles cite the current page and the historic one alike: a tie, until the
    # historic one is set aside by its title.
    rows = [_cite("CAN.5_1", "ca-nl", "en", "1"), _cite("CAN.5_1", "ca-nf", "en", "2")]
    cc = {"CAN": "ca"}
    assert fotw.wiki_ids_by_page(rows, cc)[0] == {}
    ok, ambiguous = fotw.wiki_ids_by_page(rows, cc, stale={"ca-nf"})
    assert ok == {"ca-nl": {"CAN.5_1"}} and not ambiguous


def test_a_refused_wikipedia_cite_is_not_a_link():
    # The Central District's article cites Pardesiyya's local-council page; a reader found `il-c`.
    rows = [_cite("IL-M", "il-lcpds")]
    assert fotw.wiki_ids_by_page(rows, {"ISR": "il"})[0] == {}
    assert ("IL-M", "il-lcpds") in fotw.WIKI_CITES_REFUSED


def _regions(*codes):
    r = fotw.Regions()
    for code in codes:
        r.by_country.setdefault(notedata.country_of(code), []).append(code)
    return r


def test_a_page_a_regions_wikipedia_page_cites_maps_after_wikidata():
    got = fotw.map_page("nl-li", fotw.SUBDIVISION, "NLD", "", {}, _regions("NL-LI"), "nl", {"nl-li": {"NL-LI"}})
    assert got == ("NL-LI", fotw.BY_WIKIPEDIA)
    both = fotw.map_page("nl-li", fotw.SUBDIVISION, "NLD", "", {"nl-li": {"NL-LI"}}, _regions("NL-LI"), "nl",
                         {"nl-li": {"NL-LI"}})
    assert both == ("NL-LI", fotw.BY_P3089)


def test_wikipedia_disagreeing_with_either_other_method_is_a_conflict():
    regions = _regions("NL-LI", "NL-GE")
    regions.iso_to_code = {"NL-LI": "NL-LI", "NL-GE": "NL-GE"}
    by_wiki = {"nl-li": {"NL-GE"}}
    assert fotw.map_page("nl-li", fotw.SUBDIVISION, "NLD", "", {"nl-li": {"NL-LI"}}, regions, "nl",
                         by_wiki)[1] == fotw.CONFLICT
    assert fotw.map_page("nl-li", fotw.SUBDIVISION, "NLD", "ISO 3166-2: NL-LI", {}, regions, "nl",
                         by_wiki)[1] == fotw.CONFLICT


# ---------------------------------------------------------------------------- finding the first level

@pytest.mark.parametrize("name, text, index", [
    ("cn-l0001", "China: Index of Pages", True), ("bd_", "Bangladesh: Index of Pages", True),
    ("cz-re", "Czech Regions", True), ("sk-mun", "Slovakian regions and districts", True),
    ("il-", "Subnational Flags", True), ("sl-", "District flags", True), ("de-3", "Counties", False),
    ("ar-a-", "Departments of Salta", False),          # one province's own index: the second tier
    ("ae_post", "Emirates Post", False), ("us_cos", "Counties", False),
    ("sn-govnr", "Governors of provinces of Senegal", False), ("za-gd", "Government Departments", False), ("pk-princ", "Princely states", False),
    ("kh-l0002", "Bibliography on Cambodian Flags", False), ("ps_muni", "Municipalities", False),
    ("pk-isl", "Islamabad", False), ("vn_isl", "Islands", True),
])
def test_an_index_is_told_by_its_name_or_by_what_its_link_says(name, text, index):
    cc = name.split("-")[0].split("_")[0]
    assert fotw.is_index_link(name, text, cc) is index


def test_a_crowded_index_gives_up_the_verified_first_level_pattern_and_nothing_else():
    counties = [f"ro-{a}{b}" for a, b in zip("abcdefghij", "klmnopqrst")]
    cities = [f"ro-city{n}" for n in range(60)]
    plan = fotw.plan_subdivisions("ROU", "ro", {"ro-sub": _index(*counties, *cities)}, units=10,
                                  wikidata_pages=set())
    decision = {c.page: c.decision for c in plan}
    assert all(decision[p] == fotw.FETCH for p in counties)
    assert decision["ro-city0"] == fotw.OVER_CAP


def test_a_pattern_naming_more_pages_than_units_is_refused_whole():
    two_letter = [f"ro-{a}{b}" for a in "abcdef" for b in "abcdef"]          # 36 against 10 units
    plan = fotw.plan_subdivisions("ROU", "ro", {"ro-sub": _index(*two_letter)}, units=10, wikidata_pages=set())
    assert {c.decision for c in plan} == {fotw.OVER_CAP}


def test_a_page_a_regions_wikipedia_page_cites_is_lifted_or_discovered():
    plan = fotw.plan_subdivisions("ITA", "it", {"it-reg": _index("it-bas", *[f"it-p{n}" for n in range(60)])},
                                  units=20, wikidata_pages=set(), wikipedia_pages={"it-bas", "it-cal"})
    by_page = {c.page: c for c in plan}
    assert by_page["it-bas"].decision == fotw.FETCH and by_page["it-p0"].decision == fotw.OVER_CAP
    assert by_page["it-cal"].found_on == fotw.FOUND_BY_WIKIPEDIA and by_page["it-cal"].decision == fotw.FETCH


def test_named_pages_do_not_unlock_a_crowded_index():
    provinces = [f"nl-p{n}" for n in range(12)]
    other = [f"nl-x{n}" for n in range(28)]                          # 40 links against an allowance of 34
    plan = fotw.plan_subdivisions("NLD", "nl", {"nl-index": _index(*provinces, *other)}, units=12,
                                  wikidata_pages=set(), wikipedia_pages=set(provinces))
    decision = {c.page: c.decision for c in plan}
    assert decision["nl-p0"] == fotw.FETCH and decision["nl-x0"] == fotw.OVER_CAP


def test_the_country_page_is_an_index_only_where_no_index_links_a_unit():
    country = _index("fm-chk", "fm-kos", "fm-pon", "fm-yap", "fm_cmic")
    plan = fotw.plan_subdivisions("FSM", "fm", {}, units=4, wikidata_pages=set(), country_raw=country)
    assert sorted(c.page for c in plan) == ["fm-chk", "fm-kos", "fm-pon", "fm-yap"]
    us = fotw.plan_subdivisions("USA", "us", {"us-state": _index("us-wa")}, units=51, wikidata_pages=set(),
                                country_raw=_index("us-911", "us-wa"))
    assert [c.page for c in us] == ["us-wa"]


def test_a_country_the_index_does_not_link_takes_the_page_its_wikidata_names():
    rows = [{"code": "CYN", "item": "Q23681", "via": "P163", "fotw_id": "cy-trnc"},
            {"code": "CYP", "item": "Q229", "via": "P163", "fotw_id": "cy"},
            {"code": "XXX", "item": "Q1", "via": "P163", "fotw_id": "a"},
            {"code": "XXX", "item": "Q1", "via": "P163", "fotw_id": "b"}]
    ids = fotw.country_ids(rows)
    assert ids == {"CYN": "cy-trnc", "CYP": "cy"}
    found, missing = fotw.country_pages(_index("cy"), ["CYP", "CYN"], ids)
    assert found == {"CYP": "cy", "CYN": "cy-trnc"} and not missing


def test_an_offline_plan_requests_nothing(tmp_path):
    store = fotw.Store.open(tmp_path)
    assert fotw.fetch_page(fotw.Offline(log=lambda m: None), store, "us-wa", "USA", fotw.SUBDIVISION) is None
    assert "us-wa" not in store.rows


def test_remap_refiles_a_stored_page_the_plan_now_calls_a_subdivision(tmp_path):
    store = fotw.Store.open(tmp_path)
    body = b"<html><body>Islamabad Capital Territory. ISO 3166-2: PK-IS</body></html>"
    store.put(fotw.index_row("u", "pk-isl", "PAK", "", fotw.SUBDIVISION_INDEX, "", "t", 200, body), body,
              fotw.page_text(body)[1])
    fotw.write_plan(tmp_path, [fotw.Candidate("PAK", "pk-isl", fotw.SUBDIVISION, "pk_index", fotw.OVER_CAP)])
    regions = _regions("PK-IS")
    regions.iso_to_code = {"PK-IS": "PK-IS"}
    fotw.remap(store, regions, {})
    assert store.rows["pk-isl"]["kind"] == fotw.SUBDIVISION
    assert (store.rows["pk-isl"]["codes"], store.rows["pk-isl"]["mapped_by"]) == ("PK-IS", fotw.BY_ISO)


def test_a_page_the_plan_makes_a_countrys_own_is_moved_to_that_country(tmp_path):
    store = fotw.Store.open(tmp_path)
    body = b"<html><body>Turkish Republic of Northern Cyprus</body></html>"
    store.put(fotw.index_row("u", "cy-trnc", "CYP", "", fotw.SUBDIVISION, "", "t", 200, body), body, "text")
    fotw.write_plan(tmp_path, [fotw.Candidate("CYN", "cy-trnc", fotw.COUNTRY, fotw.FOUND_BY_WIKIDATA)])
    fotw.remap(store, _regions("CYN.1_1"), {})
    row = store.rows["cy-trnc"]
    assert (row["iso3"], row["kind"], row["codes"]) == ("CYN", fotw.COUNTRY, "CYN")
    assert (tmp_path / "CYN" / "cy-trnc.html").read_bytes() == body
    assert fotw.load_web(row["sha16"], tmp_path)["text"] == "text"


# ---------------------------------------------------------------------------- the reading join

def _reading_store(tmp_path):
    """A store with Dutch subdivision pages - one obsolete by its own title - and an index page."""
    store = fotw.Store.open(tmp_path / "fotw")
    pages = {"nl-li": ("Limburg (The Netherlands)", b"<html><body>Limburg. Capital: Maastricht.</body></html>"),
             "nl-ge": ("Gelderland (The Netherlands)", b"<html><body>Gelderland. Capital: Arnhem.</body></html>"),
             "nl-ut": ("@Obsolete page", b"<html><body>Utrecht. Capital: Utrecht.</body></html>"),
             "nl-": ("Provinces (The Netherlands)", b"<html><body>Provinces</body></html>")}
    for page, (title, body) in pages.items():
        kind = fotw.SUBDIVISION_INDEX if page == "nl-" else fotw.SUBDIVISION
        store.put(fotw.index_row("u", page, "NLD", "", kind, title, "t", 200, body), body, fotw.page_text(body)[1])
    return store


def _link(code, page, store, confidence="high", evidence="Capital", **kw):
    return {"code": code, "page": page, "confidence": confidence, "evidence": evidence,
            "cite": f"web:{store.rows[page]['sha16']}" if page in store.rows else "web:0000000000000000",
            "reader": "test-reading", "date": "2026-09-27", "note": "", **kw}


def _write_links(path, rows):
    with io.open(path, "w", encoding="utf-8-sig", newline="") as handle:
        w = csv.DictWriter(handle, fieldnames=fotw.LINK_COLUMNS, delimiter="\t", lineterminator="\n",
                           extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def test_a_reading_counts_only_where_no_code_join_answers():
    regions = _regions("NL-LI", "NL-GE")
    reading = {"nl-li": {"NL-LI"}}
    assert fotw.map_page("nl-li", fotw.SUBDIVISION, "NLD", "", {}, regions, "nl", {}, "", reading) == \
        ("NL-LI", fotw.BY_READING)
    # Agreeing with a code join changes nothing: the code join is named.
    assert fotw.map_page("nl-li", fotw.SUBDIVISION, "NLD", "", {"nl-li": {"NL-LI"}}, regions, "nl", {}, "",
                         reading) == ("NL-LI", fotw.BY_P3089)
    assert fotw.map_page("nl-li", fotw.SUBDIVISION, "NLD", "", {}, regions, "nl", {"nl-li": {"NL-LI"}}, "",
                         reading) == ("NL-LI", fotw.BY_WIKIPEDIA)


def test_a_reading_that_disagrees_with_a_code_join_maps_the_page_to_neither():
    regions = _regions("NL-LI", "NL-GE")
    # The page's own code join names another region.
    assert fotw.map_page("nl-li", fotw.SUBDIVISION, "NLD", "", {"nl-li": {"NL-GE"}}, regions, "nl", {}, "",
                         {"nl-li": {"NL-LI"}}) == ("", fotw.CONFLICT)
    # The region is a code join's on another page: the reading's page takes nothing.
    assert fotw.map_page("nl-ge", fotw.SUBDIVISION, "NLD", "", {}, regions, "nl", {}, "",
                         {"nl-ge": {"NL-LI"}}, joined={"NL-LI"}) == ("", fotw.CONFLICT)


def test_remap_weighs_the_reading_after_every_code_join_and_lists_its_conflicts(tmp_path):
    store = _reading_store(tmp_path)
    regions = _regions("NL-LI", "NL-GE")
    by_id = {"nl-li": {"NL-LI"}}
    # A reading of nl-ge as Limburg - the region Wikidata already gives nl-li - maps nl-ge to nothing.
    fotw.remap(store, regions, by_id, {}, {"nl-ge": {"NL-LI"}})
    assert (store.rows["nl-li"]["codes"], store.rows["nl-li"]["mapped_by"]) == ("NL-LI", fotw.BY_P3089)
    assert (store.rows["nl-ge"]["codes"], store.rows["nl-ge"]["mapped_by"]) == ("", fotw.CONFLICT)
    conflicts = fotw.read_rows(store.root / fotw.CONFLICTS)
    assert [(c["page"], c["reading"]) for c in conflicts] == [("nl-ge", "NL-LI")]
    assert "nl-li" in conflicts[0]["why"]
    # The right reading fills the page no code join answers.
    got = fotw.remap(store, regions, by_id, {}, {"nl-ge": {"NL-GE"}})
    assert (store.rows["nl-ge"]["codes"], store.rows["nl-ge"]["mapped_by"]) == ("NL-GE", fotw.BY_READING)
    assert got["regions_by"] == {fotw.BY_P3089: 1, fotw.BY_READING: 1} and got["conflicts"] == 0


def test_a_low_row_and_a_row_on_an_obsolete_page_are_kept_and_never_used(tmp_path):
    store = _reading_store(tmp_path)
    rows = [_link("NL-LI", "nl-li", store, "low"), _link("NL-GE", "nl-ge", store, "medium"),
            _link("NL-UT", "nl-ut", store, "high")]
    assert fotw.reading_by_page(rows, store) == {"nl-ge": {"NL-GE"}}
    path = tmp_path / "links.tsv"
    _write_links(path, rows)
    assert len(fotw.load_links(path, store, _regions("NL-LI", "NL-GE", "NL-UT"))) == 3   # kept, not refused


def test_a_dead_code_or_an_unknown_page_refuses_the_whole_table_listing_every_problem(tmp_path):
    store = _reading_store(tmp_path)
    path = tmp_path / "links.tsv"
    _write_links(path, [_link("NL-XX", "nl-li", store), _link("NL-GE", "nl-zz", store),
                        _link("NL-UT", "nl-", store), _link("NL-LI", "nl-ge", store, cite="web:0123456789abcdef")])
    with pytest.raises(ValueError) as caught:
        fotw.load_links(path, store, _regions("NL-LI", "NL-GE", "NL-UT"))
    message = str(caught.value)
    assert "4 problem(s)" in message
    assert "NL-XX nl-li: not a live level-1 region" in message
    assert "NL-GE nl-zz: not a stored FOTW page" in message
    assert "NL-UT nl-: a subdivision-index page" in message
    assert "neither the page's bytes" in message


@pytest.mark.skipif(not (fotw.ROOT / fotw.INDEX).exists(), reason="the FOTW store is not on this disk (data/ is not committed)")
def test_the_committed_reading_table_reads_clean_against_the_store():
    # A region retired from regions.tsv, or a page dropped from the store, must fail here, not in a remap.
    rows = fotw.load_links(fotw.LINKS, fotw.Store.open(), fotw.load_regions())
    assert all(r["confidence"] in fotw.CONFIDENCES and r["cite"].startswith("web:") for r in rows)


def _reader_file(path, *rows):
    path.write_text("code\tpage\tconfidence\tevidence\tnote\n" + "".join("\t".join(r) + "\n" for r in rows),
                    encoding="utf-8")
    return path


def test_the_importer_takes_only_evidence_verbatim_on_the_page_and_records_the_cite(tmp_path):
    store = _reading_store(tmp_path)
    regions = _regions("NL-LI", "NL-GE", "NL-UT")
    table = tmp_path / "links.tsv"
    out = _reader_file(tmp_path / "NLD.tsv",
                       ("NL-LI", "nl-li", "high", "capital:  MAASTRICHT", "whitespace and case do not matter"),
                       ("NL-GE", "nl-ge", "high", "Capital: Arnhem city", "not on the page"),
                       ("NL-UT", "nl-ut", "high", "Capital: Utrecht", "an obsolete page"))
    got = fotw.import_readings([out], store, regions, "test-reading", "2026-09-27", table, apply=True)
    assert [(r["code"], r["page"], r["cite"]) for r in got["added"]] == \
        [("NL-LI", "nl-li", f"web:{store.rows['nl-li']['sha16']}")]
    assert sorted(reason for _, reason in got["skipped"]) == [
        "evidence not verbatim on the page", "the page's title marks it obsolete or historical"]
    rows = fotw.load_links(table, store, regions)
    assert [(r["code"], r["reader"], r["date"], r["evidence"]) for r in rows] == \
        [("NL-LI", "an agent", "2026-09-27", "capital: MAASTRICHT")]      # as typed, on one line; an agent's name dropped
    other = fotw.import_readings([out], store, regions, "Jens Nordmark (@nordmarj)", "2026-09-27", tmp_path / "p.tsv",
                                 apply=True)
    assert {r["reader"] for r in other["added"]} == {"Jens Nordmark (@nordmarj)"}           # a person keeps their name


def test_the_importer_never_overwrites_and_notes_a_code_join_it_agrees_with(tmp_path):
    store = _reading_store(tmp_path)
    regions = _regions("NL-LI", "NL-GE")
    store.rows["nl-li"].update(codes="NL-LI", mapped_by=fotw.BY_P3089)
    table = tmp_path / "links.tsv"
    _write_links(table, [_link("NL-GE", "nl-ge", store, "medium", "Arnhem", note="first reading")])
    before = table.read_bytes()
    out = _reader_file(tmp_path / "NLD.tsv",
                       ("NL-GE", "nl-ge", "high", "Capital: Arnhem", "a second reading of the same region"),
                       ("NL-LI", "nl-li", "high", "Capital: Maastricht", ""))
    got = fotw.import_readings([out], store, regions, "test-reading", "2026-09-27", table)
    assert [reason for _, reason in got["skipped"]] == ["the table already holds nl-ge for this region"]
    assert [(r["code"], r["note"]) for r in got["added"]] == \
        [("NL-LI", "agrees with the wikidata-P3089 join at import")]
    assert table.read_bytes() == before                      # a dry run writes nothing
    fotw.import_readings([out], store, regions, "test-reading", "2026-09-27", table, apply=True)
    rows = {r["code"]: r for r in fotw.load_links(table, store, regions)}
    assert (rows["NL-GE"]["confidence"], rows["NL-GE"]["note"]) == ("medium", "first reading")   # untouched
    assert set(rows) == {"NL-GE", "NL-LI"}
    # A region answered twice in the input is taken from neither row.
    twice = _reader_file(tmp_path / "twice.tsv", ("NL-LI", "nl-li", "high", "Maastricht", ""),
                         ("NL-LI", "nl-ge", "high", "Arnhem", ""))
    got = fotw.import_readings([twice], store, regions, "r", "d", tmp_path / "other.tsv")
    assert not got["added"] and len(got["skipped"]) == 2


# ---------------------------------------------------------------------------- list pages (2026-10-27)

@pytest.mark.parametrize("title, listed", [
    ("North Macedonia: Municipal flags", True),
    ("Egypt: Flags of governorates", True),
    ("Croatia: County flags", True),
    ("Ireland: county colours of Leinster", True),
    ("Kazakhstan - Region flags", True),
    ("Skopje (City, North Macedonia)", False),                 # a unit's own page
    ("Kingdom of Romania - Naval Rank flags", False),          # a list, of no tier the deck has
    ("Daimyo flags, 15th - 17th century (Japan)", False),
    ("Mongol villages flags", False),
    ("Bulgarian Military Flags", False),
])
def test_a_list_page_is_told_by_its_own_title(title, listed):
    row = {"kind": fotw.SUBDIVISION, "http_status": "200", "title": title}
    assert fotw.is_list_page(row) is listed
    assert not fotw.is_list_page({**row, "kind": fotw.SUBDIVISION_INDEX})      # an index is planned as one already


def test_a_list_pages_links_are_planned_as_an_indexs_and_a_crowded_list_is_left():
    # MKD: no index links a municipality; the list page does, and is not crowded for 80 units.
    plan = fotw.plan_subdivisions("MKD", "mk", {"mk-": _index("mk-skop")}, units=80, wikidata_pages=set(),
                                  list_pages={"mk-munic": _index("mk-delc", "mk-debc", "mk-skop")})
    decision = {c.page: (c.decision, c.found_on) for c in plan}
    assert decision["mk-delc"] == (fotw.FETCH, "mk-munic")
    assert decision["mk-skop"] == (fotw.FETCH, "mk-")                  # the index's own decision stands
    assert "mk-munic" not in decision                                  # the list page is no candidate of itself
    # A crowded list - a second tier beside the first - leaves its pages list-over-cap, a named page fetched.
    municipalities = [f"si-m{n:03d}" for n in range(60)]
    plan = fotw.plan_subdivisions("XYZ", "si", {}, units=12, wikidata_pages={"si-m007"},
                                  list_pages={"si-munic": _index(*municipalities)})
    decision = {c.page: c.decision for c in plan}
    assert decision["si-m001"] == fotw.LIST_OVER_CAP and decision["si-m007"] == fotw.FETCH


def test_slovenias_regions_are_taken_from_its_crowded_municipal_list_by_the_verified_pattern():
    links = [f"si-{n:02d}" for n in range(1, 13)] + [f"si-{n:03d}" for n in range(1, 60)]
    plan = fotw.plan_subdivisions("SVN", "si", {}, units=12, wikidata_pages=set(),
                                  list_pages={"si-munic": _index(*links)})
    decision = {c.page: c.decision for c in plan}
    assert {decision[f"si-{n:02d}"] for n in range(1, 13)} == {fotw.FETCH}
    assert decision["si-001"] == fotw.LIST_OVER_CAP


def test_fetch_more_takes_an_index_over_cap_page_but_never_a_crowded_lists(tmp_path):
    store = fotw.Store.open(tmp_path)
    fotw.write_plan(tmp_path, [fotw.Candidate("MKD", "mk-delc", fotw.SUBDIVISION, "mk-munic", fotw.FETCH),
                               fotw.Candidate("MKD", "mk-x", fotw.SUBDIVISION, "mk-", fotw.OVER_CAP),
                               fotw.Candidate("MKD", "mk-y", fotw.SUBDIVISION, "mk-list", fotw.LIST_OVER_CAP)])
    got = [c.page for c in fotw.more_candidates(store, _regions("MK-101"))]
    assert got == ["mk-delc", "mk-x"]


def test_planning_again_never_rewrites_a_page_fetch_more_or_the_owners_list_took(tmp_path):
    # 2026-10-27: an offline `--plan` would have rewritten 1,166 `more` rows as `over-cap` (and 182 as `fetch`):
    # the plan derives its decisions from the stored pages and cannot know `--fetch-more` took a page.
    owner = f"{fotw.OWNER_LIST}:2026-10-27"
    fotw.write_plan(tmp_path, [fotw.Candidate("MKD", "mk-x", fotw.SUBDIVISION, "mk-", fotw.MORE),
                               fotw.Candidate("MKD", "mk-y", fotw.SUBDIVISION, "mk-", fotw.MORE),
                               fotw.Candidate("MKD", "mk-o", fotw.SUBDIVISION, fotw.FOUND_BY_OWNER, owner),
                               fotw.Candidate("MKD", "mk-z", fotw.SUBDIVISION, "mk-", fotw.OVER_CAP)])
    before = fotw.read_rows(tmp_path / fotw.PLAN)
    derived = [fotw.Candidate("MKD", "mk-x", fotw.SUBDIVISION, "mk-", fotw.OVER_CAP),
               fotw.Candidate("MKD", "mk-y", fotw.SUBDIVISION, "mk-", fotw.FETCH),
               fotw.Candidate("MKD", "mk-z", fotw.SUBDIVISION, "mk-", fotw.OVER_CAP)]
    for replan in (False, True, False):                 # merged, replanned (online), merged again: no change
        fotw.write_plan(tmp_path, derived, replan=replan)
        assert fotw.read_rows(tmp_path / fotw.PLAN) == before
    # A fetch's own record still lands: `--fetch-more` writes `more` over an `over-cap` row.
    fotw.write_plan(tmp_path, [fotw.Candidate("MKD", "mk-z", fotw.SUBDIVISION, "mk-", fotw.MORE)])
    assert {r["page"]: r["decision"] for r in fotw.read_rows(tmp_path / fotw.PLAN)}["mk-z"] == fotw.MORE


def test_an_owner_listed_page_is_taken_in_any_country_and_keeps_its_decision(tmp_path):
    store = fotw.Store.open(tmp_path)
    fotw.write_plan(tmp_path, [fotw.Candidate("CYP", "cy-fama", fotw.SUBDIVISION, "cy-munic", fotw.LIST_OVER_CAP)])
    plan, problems = fotw.owner_list_plan([{"page": "cy-fama", "code": "CY-04"}, {"page": "pt-01", "code": "PT-01"},
                                           {"page": "pt-01", "code": "PT-01"}, {"page": "Bad/Page", "code": "PT-02"}],
                                          fotw.read_rows(tmp_path / fotw.PLAN), "2026-10-27")
    assert problems == ["'Bad/Page': not a FOTW page name"]
    assert [(c.iso3, c.page, c.found_on, c.decision) for c in plan] == [
        ("CYP", "cy-fama", "cy-munic", "owner-list:2026-10-27"),        # an earlier row's country and found_on kept
        ("PRT", "pt-01", fotw.FOUND_BY_OWNER, "owner-list:2026-10-27")]
    assert fotw.owner_list_plan([], [], "27 Oct")[1]
    fotw.write_plan(tmp_path, plan)
    regions = fotw.Regions(by_country={"CYP": ["CY-04"], "PRT": ["PT-01"]})
    got = fotw.more_candidates(store, regions, countries=["PRT"])
    assert [(c.page, c.decision) for c in got] == [("pt-01", "owner-list:2026-10-27")]
    # Taken even where every region of the country already has a page (`wanting` does not apply).
    store.rows["pt-x"] = {"page": "pt-x", "iso3": "PRT", "kind": fotw.SUBDIVISION, "codes": "PT-01",
                          "http_status": "200"}
    assert [c.page for c in fotw.more_candidates(store, regions)] == ["cy-fama", "pt-01"]


LIST_HTML = b"""<html><head><title>Kazakhstan - Region flags</title></head><body>
<ul><li><a href="#abai">Abai Region</a><li><a href="#akmola">Akmola Region</a><li>Almaty Region</ul>
<h2><a name="abai">Abai Region</a></h2>
<p><a href="../images/k/kz-aba.gif"><img src="../images/k/kz-aba.gif"></a> by <em>Valentin Poposki</em></p>
<p>The Abai Region was created in 2022.</p>
<h2><a name="akmola">Akmola Region</a></h2>
<p><img src="../images/k/kz-akm.gif"> image by <em>Valentin Poposki</em></p>
<h3><a name="akmola">Akmola Region, Variant without inscription</a></h3>
<p><img src="../images/k/kz-akm1.gif"> image by <em>Victor Lomantsov</em></p>
<a name="aktobe"></a><h2>Aktobe Region</h2>
<p><img src="../images/k/kz-akt.gif"> image by <em>Valentin Poposki</em></p>
</body></html>"""


def test_a_section_runs_from_its_anchor_to_the_next_other_anchor():
    assert fotw.section_anchors(LIST_HTML) == ["abai", "akmola", "aktobe"]       # never an href="#..."
    assert [p["src"] for p in fotw.section_pictures(LIST_HTML, "abai")] == ["../images/k/kz-aba.gif"]
    # A section's anchor repeated on its variant keeps the variant in it; the next unit's ends it.
    assert [p["src"] for p in fotw.section_pictures(LIST_HTML, "akmola")] == \
        ["../images/k/kz-akm.gif", "../images/k/kz-akm1.gif"]
    assert [p["src"] for p in fotw.section_pictures(LIST_HTML, "aktobe")] == ["../images/k/kz-akt.gif"]
    assert "created in 2022" in fotw.section_text(LIST_HTML, "abai")
    assert "Akmola" not in fotw.section_text(LIST_HTML, "abai")
    assert fotw.section_pictures(LIST_HTML, "almaty") == [] and fotw.section_text(LIST_HTML, "almaty") is None


def _list_store(tmp_path):
    """A Kazakh list page (an index), a Kazakh unit page, and the country page."""
    store = fotw.Store.open(tmp_path / "fotw")
    pages = {"kz-oblys": (fotw.SUBDIVISION_INDEX, "Kazakhstan - Region flags", LIST_HTML),
             "kz-ast": (fotw.SUBDIVISION, "Astana (Kazakhstan)", b"<html><body>Astana city</body></html>"),
             "kz": (fotw.COUNTRY, "Kazakhstan", b"<html><body>Kazakhstan</body></html>")}
    for page, (kind, title, body) in pages.items():
        store.put(fotw.index_row("u", page, "KAZ", "", kind, title, "t", 200, body), body, fotw.page_text(body)[1])
    return store


def _write_section_links(path, rows):
    with io.open(path, "w", encoding="utf-8-sig", newline="") as handle:
        w = csv.DictWriter(handle, fieldnames=fotw.LINK_SECTION_COLUMNS, delimiter="\t", lineterminator="\n",
                           extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def test_a_list_page_is_linked_section_by_section_and_nothing_else_is_relaxed(tmp_path):
    store = _list_store(tmp_path)
    regions = _regions("KZ-10", "KZ-11", "KZ-15", "KZ-AST")
    path = tmp_path / "links.tsv"
    _write_section_links(path, [_link("KZ-10", "kz-oblys", store, evidence="Abai", section="abai"),
                                _link("KZ-11", "kz-oblys", store, evidence="Akmola", section="akmola")])
    assert len(fotw.load_links(path, store, regions)) == 2
    _write_section_links(path, [
        _link("KZ-10", "kz-oblys", store, evidence="Abai", section="abai"),
        _link("KZ-11", "kz-oblys", store, evidence="Akmola", section="abai"),       # one section, two regions
        _link("KZ-15", "kz-oblys", store, evidence="Aktobe"),                       # an index, no section
        _link("KZ-AST", "kz-oblys", store, evidence="Astana", section="astana"),    # no such anchor
        _link("KZ-10", "kz-ast", store, evidence="Astana"),                         # the region twice
        _link("KZ-15", "kz", store, evidence="Kazakhstan", section="x")])           # a country page
    with pytest.raises(ValueError) as caught:
        fotw.load_links(path, store, regions)
    message = str(caught.value)
    assert "KZ-11 kz-oblys: section 'abai' has a row already" in message
    assert "KZ-15 kz-oblys: a subdivision-index page, linked only by a section" in message
    assert "KZ-AST kz-oblys: section 'astana' is not an anchor" in message
    assert "KZ-10 kz-ast: the region has a row already" in message
    assert "KZ-15 kz: a country page" in message
    # A unit's page still carries one row: two regions on it, even with sections, only where all name one.
    _write_section_links(path, [_link("KZ-AST", "kz-ast", store, evidence="Astana"),
                                _link("KZ-10", "kz-ast", store, evidence="Astana", section="x")])
    with pytest.raises(ValueError, match="a page carries several rows only as a list page"):
        fotw.load_links(path, store, regions)


def test_a_table_without_the_section_column_still_reads(tmp_path):
    store = _reading_store(tmp_path)
    path = tmp_path / "links.tsv"
    _write_links(path, [_link("NL-GE", "nl-ge", store)])
    assert [r["section"] for r in fotw.read_links(path)] == [""]


def test_remap_maps_a_list_page_to_each_regions_section_and_drops_only_a_region_joined_elsewhere(tmp_path):
    store = _list_store(tmp_path)
    regions = _regions("KZ-10", "KZ-11", "KZ-AST")
    reading = {"kz-oblys": {"KZ-10", "KZ-11"}}
    fotw.remap(store, regions, {}, {}, reading)
    assert (store.rows["kz-oblys"]["codes"], store.rows["kz-oblys"]["mapped_by"]) == ("KZ-10 KZ-11", fotw.BY_READING)
    assert fotw.read_rows(store.root / fotw.UNMAPPED)[0]["code"] == "KZ-AST"
    # KZ-11 has a code join to another page: its section is set aside, KZ-10's stands.
    got = fotw.remap(store, regions, {"kz-ast": {"KZ-11"}}, {}, reading)
    assert (store.rows["kz-oblys"]["codes"], store.rows["kz-oblys"]["mapped_by"]) == ("KZ-10", fotw.BY_READING)
    conflicts = fotw.read_rows(store.root / fotw.CONFLICTS)
    assert [(c["page"], c["reading"]) for c in conflicts] == [("kz-oblys", "KZ-11")]
    assert "KZ-11 is kz-ast's" in conflicts[0]["why"] and got["conflicts"] == 1
    # An index no reader linked maps to nothing, as before.
    fotw.remap(store, regions, {}, {}, {})
    assert (store.rows["kz-oblys"]["codes"], store.rows["kz-oblys"]["mapped_by"]) == ("", fotw.BY_NONE)


def _section_reader_file(path, *rows):
    path.write_text("code\tpage\tconfidence\tevidence\tnote\tsection\n" + "".join("\t".join(r) + "\n" for r in rows),
                    encoding="utf-8")
    return path


def test_the_importer_appends_section_links_and_never_re_sorts_the_table(tmp_path):
    store = _list_store(tmp_path)
    regions = _regions("KZ-10", "KZ-11", "KZ-15", "KZ-AST")
    table = tmp_path / "links.tsv"
    _write_links(table, [_link("KZ-AST", "kz-ast", store, evidence="Astana city")])
    before = table.read_bytes()
    out = _section_reader_file(
        tmp_path / "KAZ.tsv",
        ("KZ-11", "kz-oblys", "high", "Akmola Region, Variant without inscription", "", "akmola"),
        ("KZ-10", "kz-oblys", "high", "created in 2022", "its section", "abai"),
        ("KZ-15", "kz-oblys", "high", "created in 2022", "Abai's words, not Aktobe's", "aktobe"),
        ("KZ-15", "kz-oblys", "high", "Aktobe Region", "", ""))
    got = fotw.import_readings([out], store, regions, "test-reading", "2026-10-27", table, apply=True)
    assert [(r["code"], r["section"]) for r in got["added"]] == [("KZ-11", "akmola"), ("KZ-10", "abai")]
    reasons = sorted(reason for _, reason in got["skipped"])
    assert reasons == ["an index page, linked only by a section of it", "evidence not verbatim in the section"]
    after = table.read_bytes()
    # The header gains `section`; every old line stays byte for byte; the rows are appended in input order.
    old_lines, new_lines = before.split(b"\n"), after.split(b"\n")
    assert new_lines[0] == "﻿".encode() + "\t".join(fotw.LINK_SECTION_COLUMNS).encode()
    assert new_lines[1:len(old_lines) - 1] == old_lines[1:-1]
    rows = fotw.load_links(table, store, regions)
    assert [(r["code"], r["section"]) for r in rows] == [("KZ-AST", ""), ("KZ-11", "akmola"), ("KZ-10", "abai")]
    # A second import may add another section of the same page, never one already held.
    again = _section_reader_file(tmp_path / "again.tsv",
                                 ("KZ-15", "kz-oblys", "high", "Aktobe Region", "", "aktobe"),
                                 ("KZ-AST", "kz-oblys", "high", "Abai Region", "", "abai"))
    got = fotw.import_readings([again], store, _regions("KZ-10", "KZ-11", "KZ-15", "KZ-AST", "KZ-19"),
                               "r", "2026-10-27", table)
    assert [r["code"] for r in got["added"]] == ["KZ-15"]
    assert [reason for _, reason in got["skipped"]] == ["the table already holds kz-ast for this region"]

def test_a_pull_limited_to_countries_leaves_every_other_countrys_rows_where_they_stood():
    previous = [{"code": "AU-TAS", "fotw_id": "au-tas"}, {"code": "BE-VLG", "fotw_id": "be-vlg"},
                {"code": "AT-6", "fotw_id": "at-st"}, {"code": "BE-BRU", "fotw_id": "be-old"}]
    derived = [{"code": "AT-6", "fotw_id": "at-new"}, {"code": "BE-BRU", "fotw_id": "be-bxl"},
               {"code": "BE-VAN", "fotw_id": "be-van"}, {"code": "BE-VLG", "fotw_id": "be-vlg"}]
    rows = fotw.rows_for_countries(previous, derived, ["BEL"])
    assert [(r["code"], r["fotw_id"]) for r in rows] == [
        ("AU-TAS", "au-tas"), ("BE-BRU", "be-bxl"), ("BE-VAN", "be-van"), ("BE-VLG", "be-vlg"), ("AT-6", "at-st")]
    # a second-level card's row is its country's like any other, and a country with no row yet is added last
    assert [r["code"] for r in fotw.rows_for_countries(previous[:1], derived, ["BEL"])] == [
        "AU-TAS", "BE-BRU", "BE-VAN", "BE-VLG"]
    assert fotw.rows_for_countries(previous, [], ["FRA"]) == previous


def test_a_country_card_with_no_unit_is_planned_for_its_own_page_and_nothing_below_it(tmp_path):
    (tmp_path / "country.html").write_bytes(_index("aw", "fm"))
    bodies = {fotw.page_url("aw"): _index("aw-", "aw-or"),          # an index and a unit-shaped page: no card's
              fotw.page_url("fm"): _index("fm-chk", "fm-kos")}

    class ByUrl:
        calls: list[str] = []

        def get(self, url, headers=None, timeout=None):
            self.calls.append(url)
            return Resp(body=bodies[url])

    clock = Clock()
    net = fotw.Polite(ByUrl(), sleep=clock.sleep, clock=clock, log=lambda m: None)
    regions = _regions("FM-TRK", "FM-KSA")
    regions.countries = ["ABW", "FSM", "XAB"]
    assert regions.planned_countries() == ["ABW", "FSM", "XAB"]
    plan, missing = fotw.discover(net, fotw.Store.open(tmp_path), regions.planned_countries(), regions, {})
    assert [(c.iso3, c.page, c.kind) for c in plan] == [
        ("ABW", "aw", fotw.COUNTRY), ("FSM", "fm", fotw.COUNTRY),
        ("FSM", "fm-chk", fotw.SUBDIVISION), ("FSM", "fm-kos", fotw.SUBDIVISION)]
    assert net.http.calls == [fotw.page_url("aw"), fotw.page_url("fm")]      # `aw-` was never asked for
    assert missing == ["XAB"]                                       # no alpha-2, and Wikidata names no page
    # a country that is neither a card nor has a unit is not planned at all
    assert fotw.discover(net, fotw.Store.open(tmp_path), ["ABW"], _regions("FM-TRK"), {}) == ([], [])


def test_a_second_tier_widens_no_allowance_and_a_crowded_index_gives_up_only_its_cards_pages():
    regions = _regions("FR-BRE", "FR-NOR", "FR-01", "FR-2A")
    regions.second = {"FR-01", "FR-2A"}
    assert regions.units("FRA") == 2 and regions.second_tokens("FRA") == {"01", "2a"}
    others = [f"fr-x{n}" for n in range(20)]                    # 22 links against an allowance of 14
    index = {"fr-depts": _index("fr-01", "fr-2a", *others)}
    plan = fotw.plan_subdivisions("FRA", "fr", index, regions.units("FRA"), set(),
                                  second_tokens=regions.second_tokens("FRA"))
    decision = {c.page: c.decision for c in plan}
    assert decision["fr-01"] == decision["fr-2a"] == fotw.FETCH
    assert {decision[p] for p in others} == {fotw.OVER_CAP}      # a historical set, a unit with no card
    # without a card of the tier the same index gives nothing up
    assert {c.decision for c in fotw.plan_subdivisions("FRA", "fr", index, 2, set())} == {fotw.OVER_CAP}


def test_a_page_the_web_store_holds_is_filed_from_there_and_not_requested(tmp_path):
    from src import snapshot

    web = tmp_path / "web"
    got = snapshot.store_raw(PAGE, fotw.page_url("us-wa"), fotw.page_url("us-wa"), "text/html", None, "USA", "a search",
                             root=web, now="2026-12-09T18:00:00+00:00")
    clock = Clock()
    net = fotw.Polite(Http(), sleep=clock.sleep, clock=clock, log=lambda m: None, web_root=web)
    store = fotw.Store.open(tmp_path / "fotw")
    assert fotw.fetch_page(net, store, "us-wa", "USA", fotw.SUBDIVISION) == PAGE
    row = store.rows["us-wa"]
    assert net.http.calls == [] and "web:" + row["sha16"] == got["cite"]      # one cite for the same bytes
    assert (row["fetched"], row["http_status"], row["title"]) == ("2026-12-09T18:00:00+00:00", "200", "Washington (U.S.)")
    # another address is asked of the site as before, and a network with no web store never looks
    net.http.responses.append(Resp())
    assert fotw.fetch_page(net, store, "us-or", "USA", fotw.SUBDIVISION) == PAGE and len(net.http.calls) == 1
    assert fotw.web_snapshot(fotw.page_url("us-wa"), None) is None


def test_a_table_whose_rename_is_refused_for_a_moment_is_put_in_place_on_a_later_try(tmp_path):
    class Busy:
        tries = 0

        def replace(self, path):
            self.tries += 1
            if self.tries < 3:
                raise PermissionError("in use")

    waits = []
    busy = Busy()
    fotw._replace(busy, tmp_path / "t.tsv", sleep=waits.append)
    assert busy.tries == 3 and waits == [fotw.REPLACE_WAIT_SECONDS] * 2
    busy.tries = -fotw.REPLACE_ATTEMPTS
    with pytest.raises(PermissionError):
        fotw._replace(busy, tmp_path / "t.tsv", sleep=waits.append)


def test_a_page_the_site_no_longer_serves_keeps_the_bytes_a_cite_names(tmp_path):
    store = fotw.Store.open(tmp_path)
    raw = b"<html><title>Antwerp</title><p>ANTWERP</p></html>"
    title, text = fotw.page_text(raw)
    url = fotw.page_url("be-van")
    store.put(fotw.index_row(url, "be-van", "BEL", "BE-VAN", "unit", title, "2026-10-01", 200, raw), raw, text)
    sha = fotw.sha16(raw)
    assert fotw.load_web(sha, tmp_path)["url"] == url
    store.put(fotw.index_row(url, "be-van", "BEL", "", "unit", "", "2026-12-09", 404, None))       # gone
    assert fotw.load_web(sha, tmp_path)["text"] == text                    # the cite still resolves
    assert (tmp_path / fotw.SUPERSEDED_DIR / f"{sha}.html").read_bytes() == raw
    newer = raw + b"<p>back</p>"
    store.put(fotw.index_row(url, "be-van", "BEL", "", "unit", title, "2026-12-10", 200, newer), newer, "t")
    assert fotw.load_web(sha, tmp_path)["text"] == text and fotw.load_web(fotw.sha16(newer), tmp_path)["text"] == "t"
    store.put(fotw.index_row(url, "be-van", "BEL", "", "unit", title, "2026-12-11", 200, raw), raw, text)   # and back
    assert fotw.load_web(sha, tmp_path)["text"] == text and fotw.load_web(fotw.sha16(newer), tmp_path)["text"] == "t"


# --- a second-level card's page, nested under its first-level unit's page ---------------------


def _spain():
    regions = _regions("ES-AN", "ES-CT", "ES-CN", "ES-AL", "ES-GI", "ES-OR")
    regions.second = {"ES-AL", "ES-GI", "ES-OR"}
    regions.second_parent = {"ES-AL": "ES-AN", "ES-GI": "ES-CT", "ES-OR": "ES-GA"}
    return regions


def test_a_nested_page_is_planned_only_under_the_page_joined_to_its_cards_parent():
    regions = _spain()
    nested = regions.nested_tokens("ESP", {"es-an": "ES-AN", "es-ct": "ES-CT", "es-ic": "ES-CN", "es-4": ""})
    assert nested == {"es-an": {"al"}, "es-ct": {"gi"}}
    index = {"es-": _index("es-an", "es-ct", "es-ic", "es-an-al", "es-ct-gi", "es-ic-gi", "es-ic-fv", "es-ct-",
                           "es-gi-aa")}
    plan = fotw.plan_subdivisions("ESP", "es", index, regions.units("ESP"), set(), nested=nested)
    pages = {c.page: (c.kind, c.found_on, c.decision) for c in plan}
    assert pages["es-an-al"] == pages["es-ct-gi"] == (fotw.SUBDIVISION, "es-", fotw.FETCH)
    # the same token under another unit's page is an island, a lower tier's page is no card's
    assert not {"es-ic-gi", "es-ic-fv", "es-ct-", "es-gi-aa"} & set(pages)
    # without the tier the plan is the first level's alone
    assert sorted(c.page for c in fotw.plan_subdivisions("ESP", "es", index, 3, set())) == ["es-an", "es-ct", "es-ic"]


def test_a_parent_page_with_no_join_or_two_codes_plans_nothing_nested():
    regions = _spain()
    assert regions.nested_tokens("ESP", {"es-an": "", "es-ct": "ES-CT ES-AN"}) == {}
    # a card whose parent's page is not stored waits for a join or a named list
    assert "es-ga" not in regions.nested_tokens("ESP", {"es-an": "ES-AN"})


def test_the_tier_table_gives_each_second_level_card_its_parent(tmp_path):
    notes = tmp_path / "regions.tsv"
    notes.write_text("code\t#name\nESP\tSpain\nES-AN\tAndalusia\nES-AL\tAlmería\n", encoding="utf-8")
    (tmp_path / "second_level_units.tsv").write_text(
        "code\tcountry\tdataset\tlevel\tunit\tparent\nES-AL\tESP\tgadm\t2\tESP.1.1_1\tES-AN\n", encoding="utf-8")
    regions = fotw.load_regions(notes, tmp_path / "no_crosswalk.json")
    assert regions.second == {"ES-AL"} and regions.second_parent == {"ES-AL": "ES-AN"}
    assert regions.nested_tokens("ESP", {"es-an": "ES-AN"}) == {"es-an": {"al"}}
