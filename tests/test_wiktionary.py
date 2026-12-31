"""Wiktionary entries for the IPA reading: the keys a row asks for, the rendered text a quote is
checked against, and the pull's index - read by the mirror and the reading's applier like any page."""

from __future__ import annotations

import json

import pytest

from src import mirror, reading, wikipedia, wiktionary as wk


# --- keys --------------------------------------------------------------------------------


def test_the_host_of_a_wiktionary_is_its_own_server():
    assert wikipedia.host("enwiktionary") == "en.wiktionary.org"
    assert wikipedia.api_url("frwiktionary") == "https://fr.wiktionary.org/w/api.php"
    assert wikipedia.page_url("enwiktionary", "Ağstafa") .startswith("https://en.wiktionary.org/wiki/A%C4%9F")
    assert wikipedia.host("en") == "en.wikipedia.org" and wikipedia.host("zh-min-nan") == "zh-min-nan.wikipedia.org"
    assert wk.wiki_code("en") == "enwiktionary"


def test_a_wiktionary_cite_is_a_wiki_cite():
    assert reading.CITE.match("wiki:enwiktionary:6287497@92559757")


def test_halves_pair_with_the_language_cell_in_order():
    assert wk.halves("Lac / البحيرة", "French / Arabic") == [("Lac", ("French",)), ("البحيرة", ("Arabic",))]
    # one half spelled alike in both languages takes both
    assert wk.halves("Attard", "Maltese / English") == [("Attard", ("Maltese", "English"))]
    assert wk.halves("-", "English") == []


@pytest.mark.parametrize("half, short, word", [
    ("Kaunti ya Kajiado", "Kajiado", "Kaunti ya "),
    ("Artvin ili", "Artvin", " ili"),
    ("Abşeron rayonu", "Abşeron", " rayonu"),
    ("ولاية أدرار", "أدرار", "ولاية "),
    ("ھەرێمی کوردستان", "کوردستان", "ھەرێمی "),   # Sorani `region of`, the Kurdistan Region's
    ("Likoma District", "Likoma", " District"),
    ("Attard", "", ""),
    ("ili", "", ""),                       # a half that is only the word keeps it
])
def test_a_type_word_the_card_keeps_gives_a_second_key(half, short, word):
    assert wk.less_type_word(half) == (short, word)


# --- type words scoped by country ("Scope by country", ruled 2026-12-24) ------------------------------------------------

def _type_words(tmp_path, rows):
    path = tmp_path / "type_words.tsv"
    path.write_text("country\tword\t#note\n" + "".join(f"{c}\t{w}\tseen in a test\n" for c, w in rows),
                    encoding="utf-8")
    return path


def test_a_type_word_of_type_words_tsv_is_stripped_only_from_its_own_countrys_cards(tmp_path, monkeypatch):
    path = _type_words(tmp_path, [("CHN", "市"), ("CHN", "自治州"), ("CHN", "地区"), ("CHN", "盟"),
                                  ("HKG", "區"), ("LVA", "novads")])
    monkeypatch.setattr(wk, "_COUNTRY_TYPE_WORDS", {})
    real = wk.country_type_words
    monkeypatch.setattr(wk, "country_type_words", lambda country, p=None: real(country, path))
    assert wk.less_type_word("泸州市", "CHN") == ("泸州", "市")
    assert wk.less_type_word("湘西土家族苗族自治州", "CHN") == ("湘西土家族苗族", "自治州")
    assert wk.less_type_word("阿里地区", "CHN") == ("阿里", "地区")
    assert wk.less_type_word("锡林郭勒盟", "CHN") == ("锡林郭勒", "盟")
    # Taiwan's own cards keep `X市` whole; so does a call that names no country, as before.
    assert wk.less_type_word("臺北市", "TWN") == ("", "")
    assert wk.less_type_word("泸州市") == ("", "")
    assert wk.less_type_word("市", "CHN") == ("", "")              # the word alone is the name
    # A country not yet ruled reads none of its rows, however they stand (Hong Kong's `區`).
    assert wk.less_type_word("灣仔區", "HKG") == ("", "")
    # A word `TYPE_WORDS` holds keeps its own form and order: no second form is added for it.
    assert wk.less_type_word("Aizkraukles novads", "LVA") == ("Aizkraukles", " novads")


def test_the_scoped_forms_and_the_card_country_reach_the_keys_recordings_and_ipa_joins(tmp_path, monkeypatch):
    from src import audio, wikipron

    path = _type_words(tmp_path, [("CHN", "市"), ("CHN", "自治州")])
    monkeypatch.setattr(wk, "_COUNTRY_TYPE_WORDS", {})
    real = wk.country_type_words
    monkeypatch.setattr(wk, "country_type_words", lambda country, p=None: real(country, path))
    assert wk.scoped_forms("市") == (("suffix", "市"),)
    assert wk.scoped_forms("kanton") == (("suffix", " kanton"), ("prefix", "kanton "))
    assert wk.country_type_words("CHN", path) == (("suffix", "自治州"), ("suffix", "市"))
    row = {"placeOri": "泸州市", "capitalOri": "台北市", "language": "Mandarin Chinese", "placeIPA": "",
           "capitalIPA": ""}
    assert [(k.title, k.less) for k in wk.keys_for("CN-5105", row)] == [
        ("泸州市", ""), ("泸州", "市"), ("台北市", ""), ("台北", "市")]
    assert [(k.title, k.less) for k in wk.keys_for("TW-TPE", {**row, "placeOri": "臺北市"})] == [
        ("臺北市", ""), ("台北市", "")]
    assert audio.spoken_forms("泸州市", "Mandarin Chinese", "CHN") == [("泸州市", "泸州")]
    assert audio.spoken_forms("臺北市", "Mandarin Chinese", "TWN") == [("臺北市", "")]
    assert wikipron.spoken("泸州市", "Mandarin Chinese", "CHN") == ("泸州", "市", False)
    assert wikipron.spoken("臺北市", "Mandarin Chinese", "TWN") == ("臺北市", "", False)


def test_the_live_table_gives_chinas_four_words_and_no_other_countrys_until_ruled():
    assert set(wk.country_type_words("CHN")) == {("suffix", "市"), ("suffix", "自治州"), ("suffix", "地区"),
                                                 ("suffix", "盟")}
    # Measured 2026-12-24: these countries' rows would reach names they do not reach today; they wait for a ruling.
    assert all(wk.country_type_words(c) == () for c in ("TWN", "HKG", "BIH", "ZAF", "LVA", "BGD", ""))
    assert wk.less_type_word("台北市", "CHN") == ("台北", "市")         # CN-TW's capital, a card of CHN


def test_a_second_level_countrys_type_words_are_read_for_its_own_cards(monkeypatch, tmp_path):
    path = tmp_path / "type_words.tsv"
    path.write_text("country\tword\t#note\nLKA\tපළාත\tseen\nRWA\tAkarere ka\tseen\nNPL\tजिल्ला\tseen\nGBR\tBwrdeistref Sirol\tseen\n",
                    encoding="utf-8")
    real = wk.country_type_words
    monkeypatch.setattr(wk, "country_type_words", lambda country, p=None: real(country, path))
    assert wk.less_type_word("ඌව පළාත", "LKA") == ("ඌව", " පළාත")
    assert wk.less_type_word("Akarere ka Gasabo", "RWA") == ("Gasabo", "Akarere ka ")
    assert wk.less_type_word("ताप्लेजुङ जिल्ला", "NPL")[0] == "ताप्लेजुङ"
    assert wk.less_type_word("Bwrdeistref Sirol Conwy", "GBR") == ("Conwy", "Bwrdeistref Sirol ")
    assert wk.less_type_word("Akarere ka Gasabo", "BDI") == ("", "")


def test_a_type_word_is_never_inflected_away():
    # Latvian `Aizkraukles novads` less `novads` is the genitive, not the town's nominative.
    assert wk.less_type_word("Aizkraukles novads") == ("Aizkraukles", " novads")


def test_a_row_asks_only_for_its_empty_ipa_cells_by_default():
    row = {"placeOri": "Kaunti ya Kajiado", "capitalOri": "Kajiado", "language": "Swahili / English",
           "placeIPA": "", "capitalIPA": "[ka.dʒi.ˈa.do]"}
    keys = wk.keys_for("KE-10", row)
    assert [(k.title, k.field, k.less) for k in keys] == [("Kaunti ya Kajiado", "placeIPA", ""),
                                                          ("Kajiado", "placeIPA", "Kaunti ya ")]
    both = wk.keys_for("KE-10", row, only_empty=False)
    assert ("Kajiado", "capitalIPA") in {(k.title, k.field) for k in both}
    assert "less the type word `Kaunti ya`" in keys[1].why()


def test_a_title_asked_by_several_rows_is_one_lookup_naming_them_all():
    rows = {"MT-01": {"placeOri": "Attard", "capitalOri": "Attard", "language": "Maltese / English"},
            "MT-02": {"placeOri": "Balzan", "capitalOri": "Balzan", "language": "Maltese / English"}}
    titles = wk.plan(rows)
    assert set(titles) == {"Attard", "Balzan"}
    row = wk.index_row("enwiktionary", "Attard", titles["Attard"], "stored", 1, 2, "enwiktionary/1.json")
    assert row["scope"] == "MT-01" and row["kind"] == "wiktionary"
    assert "MT-01 placeOri half 1 `Attard`" in row["why"] and "capitalOri" in row["why"]


def test_the_native_edition_comes_from_the_halfs_language():
    keys = wk.keys_for("MT-01", {"placeOri": "Attard", "language": "Maltese / English"})
    assert wk.language_editions(keys, {"en", "mt", "fr"}) == {"mt", "en"}
    assert wk.language_editions(keys, {"fr"}) == set()


# --- rendering ---------------------------------------------------------------------------

HTML = ('<div class="mw-heading mw-heading2"><h2 id="English">English</h2></div><p>A town.</p>'
        '<div class="mw-heading mw-heading2"><h2 id="Maltese">Maltese</h2></div>'
        '<div class="mw-heading mw-heading3"><h3 id="Pronunciation">Pronunciation</h3></div>'
        '<ul><li><a href="/wiki/Wiktionary:IPA">IPA</a><sup>(key)</sup>: <span class="IPA">/atˈtart/</span></li>'
        '<li>Rhymes: <span class="IPA">-art</span></li></ul><style>.x{}</style>')


def test_the_rendered_text_keeps_language_headings_and_the_transcription():
    text = wk.rendered_text(HTML)
    assert "== Maltese ==" in text and "=== Pronunciation ===" in text
    assert "* IPA(key): /atˈtart/" in text
    assert ".x{}" not in text


def test_only_a_bracketed_or_slashed_ipa_span_counts_as_a_transcription():
    assert wk.transcriptions(HTML) == ["/atˈtart/"]
    assert wk.transcriptions('<span class="IPA">-art</span>') == []


# --- the pull ----------------------------------------------------------------------------


def _notes(path, rows):
    header = ["code", "#name", "placeOri", "capitalOri", "placeIPA", "capitalIPA", "language"]
    lines = ["\t".join(header)] + ["\t".join([code] + [r.get(h, "") for h in header[1:]]) for code, r in rows.items()]
    path.write_text("﻿" + "\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture
def world(tmp_path, monkeypatch):
    notes = tmp_path / "regions.tsv"
    _notes(notes, {"MT-01": {"placeOri": "Attard", "capitalOri": "Attard", "language": "Maltese / English"},
                   "MT-02": {"placeOri": "Balzan", "capitalOri": "Balzan", "language": "Maltese / English"},
                   "MT-03": {"placeOri": "Birgu", "capitalOri": "Birgu", "language": "Maltese / English"}})
    entries = {("enwiktionary", "Attard"): {"title": "Attard", "pageid": 6287497, "revid": 92559757, "timestamp": "T",
                                            "redirected_from": ""},
               ("enwiktionary", "Balzan"): {"title": "Balzan", "pageid": 77, "revid": 78, "timestamp": "T",
                                            "redirected_from": ""}}
    parses = []
    monkeypatch.setattr(wk, "open_wiktionaries", lambda http: {"en", "fr"})
    monkeypatch.setattr(wk, "entry_info", lambda http, wiki, titles: {
        t: entries.get((wiki, t), {"missing": True}) for t in titles})

    def fake_parse(http, wiki, revid):
        parses.append((wiki, revid))
        if revid == 78:          # Balzan's entry has no pronunciation
            return {"title": "Balzan", "revid": 78, "wikitext": "==Maltese==", "html": "<h2>Maltese</h2><p>x</p>"}
        return {"title": "Attard", "revid": revid, "wikitext": "{{IPA|mt|/atˈtart/}} {{sid|en|Q123}}", "html": HTML}

    monkeypatch.setattr(wk, "parse_revision", fake_parse)
    mirror.catalogue.cache_clear()
    yield {"dest": tmp_path / "mirror", "notes": notes, "parses": parses}
    mirror.catalogue.cache_clear()


def test_a_pull_stores_entries_with_a_transcription_and_indexes_the_rest(world):
    got = wk.pull(world["dest"], world["notes"], http=object(), today="2026-10-18", say=lambda s: None)
    assert got["counts"]["stored"] == 1 and got["counts"]["no-transcription"] == 1
    rows = {r["title"]: r for r in wikipedia.read_tsv(world["dest"] / wk.INDEX_FILE)}
    assert set(rows) == {"Attard", "Balzan"}
    assert (rows["Attard"]["status"], rows["Attard"]["file"]) == ("stored", "enwiktionary/6287497.json")
    assert (rows["Balzan"]["status"], rows["Balzan"]["file"]) == ("no-transcription", "")
    record = json.loads((world["dest"] / "enwiktionary" / "6287497.json").read_text(encoding="utf-8"))
    assert record["revid"] == 92559757 and record["items"] == ["Q123"]
    assert record["url"] == "https://en.wiktionary.org/wiki/Attard"
    misses = {(m["wiki"], m["title"]) for m in wikipedia.read_tsv(world["dest"] / wk.MISSES_FILE)}
    assert ("enwiktionary", "Birgu") in misses


def test_a_rerun_parses_nothing_unchanged(world):
    wk.pull(world["dest"], world["notes"], http=object(), today="2026-10-18", say=lambda s: None)
    world["parses"].clear()
    wk.pull(world["dest"], world["notes"], http=object(), today="2026-10-19", say=lambda s: None)
    assert world["parses"] == []
    rows = {r["title"]: r["status"] for r in wikipedia.read_tsv(world["dest"] / wk.INDEX_FILE)}
    assert rows == {"Attard": "stored", "Balzan": "no-transcription"}


def test_an_only_run_keeps_the_other_rows(world):
    wk.pull(world["dest"], world["notes"], http=object(), today="2026-10-18", say=lambda s: None)
    wk.pull(world["dest"], world["notes"], only={"MT-02"}, http=object(), today="2026-10-18", say=lambda s: None)
    rows = {r["title"] for r in wikipedia.read_tsv(world["dest"] / wk.INDEX_FILE)}
    assert rows == {"Attard", "Balzan"}


def test_the_mirror_and_the_applier_read_an_entry_by_its_rendered_text(world):
    wk.pull(world["dest"], world["notes"], http=object(), today="2026-10-18", say=lambda s: None)
    got = mirror.read_article(pageid="6287497", wiki="enwiktionary", root=world["dest"])
    assert got["cite"] == "wiki:enwiktionary:6287497@92559757"
    assert "/atˈtart/" in got["text"] and "Maltese" in got["text"]
    assert mirror.list_country_pages("MLT", root=world["dest"])["found"] == 1

    ruling = reading.Ruling(code="MT-01", field="placeIPA", ruling="value", value="/atˈtart/",
                            cites=("wiki:enwiktionary:6287497@92559757",), quote="IPA(key): /atˈtart/",
                            note="the Maltese section", where="t:1")
    pages, problems = reading.pages_for([ruling], root=world["dest"])
    assert problems == []
    assert reading.verify([ruling], pages, {"MT-01"}) == []
    bad = reading.Ruling(**{**ruling.__dict__, "quote": "IPA: /balˈtsan/"})
    assert reading.verify([bad], pages, {"MT-01"})
    assert reading.revision_url(pages[ruling.cites[0]]) == "https://en.wiktionary.org/w/index.php?oldid=92559757"


def test_a_recheck_parses_the_entries_that_rendered_no_transcription_again(world):
    wk.pull(world["dest"], world["notes"], http=object(), today="2026-10-18", say=lambda s: None)
    world["parses"].clear()
    wk.pull(world["dest"], world["notes"], recheck=True, http=object(), today="2026-10-19", say=lambda s: None)
    assert world["parses"] == [("enwiktionary", 78)]


def test_french_wiktionary_writes_a_headword_pronunciation_between_backslashes():
    head = "\\mun.du\\"
    assert wk.transcriptions(f'<span class="API" title="Prononciation API">{head}</span>') == [head]
    lines = wk.pronunciation_lines(f"== Français ==\nMoundou {head} masculin\n* IPA(key): /x/\nplain prose")
    assert lines == [("Français", f"Moundou {head} masculin"), ("Français", "* IPA(key): /x/")]


def test_a_packet_shows_an_entrys_pronunciation_lines_under_it(world):
    from src import readingbatch

    wk.pull(world["dest"], world["notes"], http=object(), today="2026-10-18", say=lambda s: None)
    pages = readingbatch._pages(mirror.catalogue(world["dest"]), "MT-01", world["dest"])
    [entry] = [p for p in pages if p["kind"] == "wiktionary"]
    assert entry["pronunciations"] == [{"section": "Maltese", "line": "* IPA(key): /atˈtart/"}]
    assert entry["items"] == ["Q123"]


def test_only_items_a_sense_is_tied_to_are_taken():
    text = ("# {{sid|en|Q43745}}{{place|en|province|c/Turkey}}\n# {{tcl|tr|Artvin|id=Q43745,Q13430625}}\n"
            "* {{audio|en|LL-Q1860 (eng)-x.wav}}")
    assert wk.sense_items(text) == ["Q43745", "Q13430625"]


# --- an entry a reading refused for a cell (ruled 2026-11-17 by Jens Nordmark (@nordmarj), PROPOSALS P20) --


TITLES = {("enwiktionary", "8454257"): "Илинден", ("enwiktionary", "4853318"): "حولي",
          ("frwiktionary", "130472"): "Vingt-Cinq"}


def test_a_none_found_citing_an_entry_refuses_it_for_that_field_only():
    why = ("capitalIPA, placeIPA: none-found 2026-11-17: wiki:enwiktionary:8454257@87782421 (Илинден) holds "
           "nothing for it; re-read at the same revision: St. Elijah's Day, not a place ;; "
           "placeOri: read 2026-10-01 from wiki:mk:1@2 `Општина Илинден`")
    assert wk.refused_titles(why, "placeIPA", TITLES) == {"Илинден"}
    assert wk.refused_titles(why, "capitalIPA", TITLES) == {"Илинден"}
    assert wk.refused_titles(why, "placeOri", TITLES) == set()
    assert wk.refused_titles("", "placeIPA", TITLES) == set()


def test_an_entry_a_reading_read_from_is_not_refused():
    # a fill or a correction cites the entry it read from: that is a source, not a refusal
    why = ("capitalIPA: read 2026-11-17 from wiki:frwiktionary:130472@38453914 (Vingt-Cinq) `{{pron|vɛ̃t.sɛ̃k|fr}}`; "
           "filled by `geo-deck --apply-reading` 2026-11-17")
    assert wk.refused_titles(why, "capitalIPA", TITLES) == set()


def test_only_the_cites_of_the_none_found_itself_count():
    # an older none-found and a later note naming another entry: only the cites before "holds nothing" refuse
    why = ("placeIPA: none-found 2026-11-17: wiki:enwiktionary:4853318@93229225 (حولي) | wiki:en:5@6 (Hawalli) holds "
           "nothing for it; compare wiki:enwiktionary:8454257@87782421, an unrelated entry")
    assert wk.refused_titles(why, "placeIPA", TITLES) == {"حولي"}


def test_an_entry_not_in_the_index_is_nobodys_title():
    why = "placeIPA: none-found 2026-11-17: wiki:enwiktionary:999@1 (x) holds nothing for it"
    assert wk.refused_titles(why, "placeIPA", TITLES) == set()


def test_the_vocalised_fill_does_not_wait_on_an_entry_the_cell_refused(tmp_path):
    # LY-JU's capital هون: the stored English Wiktionary entry pronounces the word, and the cell's none-found
    # refused it as no place, so the fill reaches the cell; without that none-found the entry holds it back.
    import os

    from src import notedata, reading, vocalised

    if not (wikipedia.DEST / "enwiktionary" / "5873722.json").exists():
        pytest.skip("the stored Wiktionary entry is not here")
    if not os.path.isfile("reports/keys.tsv"):
        pytest.skip("reports/keys.tsv is not on disk (reports/ is not committed): the factfile joins through it")
    header, rows = notedata.read_table(wk.NOTES)
    row = next(r for r in rows if r and r[0] == "LY-JU")
    row += [""] * (len(header) - len(row))
    row[header.index("capitalIPA")] = ""
    why = header.index(notedata.WHY_COLUMN)
    assert "wiki:enwiktionary:5873722@" in row[why]
    path = tmp_path / "regions.tsv"
    reading._write_tsv(path, header, [row])
    assert ("LY-JU", "capitalIPA") in {(w["code"], w["field"]) for w in vocalised.plan_fill(path)[0]}
    row[why] = ""
    reading._write_tsv(path, header, [row])
    writes, tally = vocalised.plan_fill(path)
    assert ("LY-JU", "capitalIPA") not in {(w["code"], w["field"]) for w in writes}
    assert tally["left for the reading: a stored Wiktionary entry pronounces it in Arabic"] == 1


# --- a stored revision is never lost -----------------------------------------------------


def test_an_entry_stored_again_at_a_new_revision_keeps_the_one_it_held(tmp_path):
    first = {"wiki": "enwiktionary", "title": "Mao", "pageid": 9, "revid": 90, "rendered": "IPA: /mao/"}
    assert wk.store(tmp_path, first) == "enwiktionary/9.json"
    held = (tmp_path / "enwiktionary" / "9.json").read_bytes()
    wk.store(tmp_path, first)                                       # the same revision again keeps nothing
    assert [p.name for p in (tmp_path / "enwiktionary").iterdir()] == ["9.json"]
    wk.store(tmp_path, {**first, "revid": 95, "rendered": "IPA: /maʊ/"})
    assert (tmp_path / "enwiktionary" / "9@90.json").read_bytes() == held
    assert wikipedia.stored_revision(tmp_path, "enwiktionary", 9, 90)["rendered"] == "IPA: /mao/"
    assert wikipedia.stored_revision(tmp_path, "enwiktionary", 9, 95)["rendered"] == "IPA: /maʊ/"


def test_a_pull_that_finds_a_new_revision_keeps_the_cited_one(world, monkeypatch):
    wk.pull(world["dest"], world["notes"], http=object(), today="2026-10-18", say=lambda s: None)
    wk.pull(world["dest"], world["notes"], http=object(), today="2026-10-19", say=lambda s: None, refresh=True)
    assert not (world["dest"] / "enwiktionary" / "6287497@92559757.json").exists()    # the same revision again
    held = (world["dest"] / "enwiktionary" / "6287497.json").read_bytes()
    info = wk.entry_info
    monkeypatch.setattr(wk, "entry_info", lambda http, wiki, titles: {
        t: ({**v, "revid": 93000000} if v.get("revid") == 92559757 else v) for t, v in info(http, wiki, titles).items()})
    wk.pull(world["dest"], world["notes"], http=object(), today="2026-10-20", say=lambda s: None)
    assert json.loads((world["dest"] / "enwiktionary" / "6287497.json").read_text(encoding="utf-8"))["revid"] == 93000000
    assert (world["dest"] / "enwiktionary" / "6287497@92559757.json").read_bytes() == held


def test_a_cited_entry_is_fetched_back_by_revision_with_its_rendered_text(tmp_path, monkeypatch):
    (tmp_path / "enwiktionary").mkdir()
    (tmp_path / "enwiktionary" / "9.json").write_text('{"pageid": 9, "revid": 95, "rendered": "new"}', encoding="utf-8")
    current = (tmp_path / "enwiktionary" / "9.json").read_bytes()
    asked, parsed = [], []

    def fake_revisions(http, wiki, revids, pause=None):
        asked.append((wiki, sorted(int(r) for r in revids), pause))
        have = {90: {"pageid": 9, "title": "Mao", "revid": 90, "timestamp": "2026-10-01T00:00:00Z",
                     "wikitext": "{{IPA|es|/mao/}}"},
                91: {"pageid": 8, "title": "Other", "revid": 91, "timestamp": "T", "wikitext": "x"}}
        return {int(r): have[int(r)] for r in revids if int(r) in have}

    def fake_parse(http, wiki, revid, pause=None):
        parsed.append((wiki, revid, pause))
        return {"title": "Mao", "revid": revid, "wikitext": "{{IPA|es|/mao/}}", "html": HTML}

    monkeypatch.setattr(wikipedia, "page_revisions", fake_revisions)
    monkeypatch.setattr(wk, "parse_revision", fake_parse)
    got = wk.fetch_revisions(tmp_path, [("enwiktionary", "9", "90"), ("enwiktionary", "9", "91"),
                                        ("enwiktionary", "9", "92"), ("enwiktionary", "9", "95")],
                             http=object(), today="2026-12-09")
    assert got["stored"] == ["wiki:enwiktionary:9@90"]
    reasons = dict(got["refused"])
    assert "belongs to page 8" in reasons["wiki:enwiktionary:9@91"] and "no text" in reasons["wiki:enwiktionary:9@92"]
    # one request for the revisions' own text, one rendering for the one that is the page's; none for the one held
    assert asked == [("enwiktionary", [90, 91, 92], wikipedia.REVISION_PAUSE)]
    assert parsed == [("enwiktionary", 90, wikipedia.REVISION_PAUSE)]
    record = wikipedia.stored_revision(tmp_path, "enwiktionary", 9, 90)
    assert (record["title"], record["timestamp"], record["fetched_by"]) == ("Mao", "2026-10-01T00:00:00Z", "revision")
    assert record["wikitext"] == "{{IPA|es|/mao/}}" and wk.transcriptions(HTML)[0] in record["rendered"]
    assert record["redirected_from"] == "" and record["url"] == "https://en.wiktionary.org/wiki/Mao"
    assert (tmp_path / "enwiktionary" / "9.json").read_bytes() == current      # the page's own file is not touched
    # A rerun asks only for what was refused, and stores nothing.
    asked.clear(), parsed.clear()
    assert wk.fetch_revisions(tmp_path, [("enwiktionary", "9", "90")], http=object())["stored"] == [] and asked == []


# --- a backfill: what waits, measured offline, and a capped, paced, resumable run (fake HTTP, no network) ---

MALTA = {"MT-01": {"placeOri": "Attard", "capitalOri": "Attard", "language": "Maltese / English"},
         "MT-02": {"placeOri": "Balzan", "capitalOri": "Balzan", "language": "Maltese / English"},
         "MT-03": {"placeOri": "Birgu", "capitalOri": "Birgu", "language": "Maltese / English"}}
ENTRIES = {("en", "Attard"): (6287497, 92559757, HTML), ("en", "Balzan"): (77, 78, "<h2>Maltese</h2><p>x</p>")}


class _Json:
    headers: dict = {}

    def __init__(self, payload=None, status: int = 200, body: bytes | None = None):
        self.status_code = status
        self.content = json.dumps(payload).encode() if body is None else body

    def json(self):
        return json.loads(self.content)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class _Api:
    """The wikis' API, faked: the sitematrix, title lookups and parses; every request recorded with its
    User-Agent. `answers` maps ``(edition or "meta", action)`` to the responses to give first, in turn."""

    def __init__(self, open_editions=("en", "mt"), answers=None):
        self.open, self.asked, self.agents = open_editions, [], set()
        self.answers = {key: list(value) for key, value in (answers or {}).items()}

    def get(self, url, params=None, headers=None, timeout=None):
        edition = url.split("//", 1)[1].split(".", 1)[0]
        action = (params or {}).get("action", "")
        self.asked.append((edition, action, (params or {}).get("titles") or (params or {}).get("oldid") or ""))
        self.agents.add((headers or {}).get("User-Agent", ""))
        if self.answers.get((edition, action)):
            return self.answers[(edition, action)].pop(0)
        if action == "sitematrix":
            sites = {str(n): {"code": e, "site": [{"dbname": f"{e}wiktionary", "code": "wiktionary"}]}
                     for n, e in enumerate(self.open)}
            return _Json({"sitematrix": {"count": len(sites), **sites}})
        if action == "query":
            pages = []
            for title in params["titles"].split("|"):
                entry = ENTRIES.get((edition, title))
                pages.append({"title": title, "ns": 0, "pageid": entry[0], "revisions": [{"revid": entry[1], "timestamp": "T"}]}
                             if entry else {"title": title, "ns": 0, "missing": True})
            return _Json({"query": {"pages": pages}})
        title, (_, revid, markup) = next((t, e) for (ed, t), e in ENTRIES.items() if str(e[1]) == params["oldid"])
        return _Json({"parse": {"title": title, "revid": revid, "wikitext": "{{IPA|mt|/x/}}", "text": markup}})

    def lookups(self, edition=None):
        return [what for ed, action, what in self.asked if action == "query" and edition in (None, ed)]


@pytest.fixture
def malta(tmp_path, monkeypatch):
    """Three Maltese towns asking English and Maltese Wiktionary, an empty store, and no real pause."""
    import requests

    def refuse(*_args, **_kwargs):
        raise AssertionError("a test reached for the network: pass a fake session")

    monkeypatch.setattr(requests, "Session", refuse)
    monkeypatch.setattr(wikipedia, "PAUSE_SECONDS", 0)
    notes = tmp_path / "regions.tsv"
    _notes(notes, MALTA)
    return {"dest": tmp_path / "mirror", "notes": notes}


def _paced(api, cap=None):
    slept = []
    net = wk.Paced(api, pause=15, cap=cap, sleep=slept.append, clock=iter(range(10**6)).__next__)
    net.slept = slept
    return net


def _args(world, **over):
    import argparse

    base = {"dest": world["dest"], "notes": world["notes"], "only": None, "editions": None, "no_native": False,
            "all_cells": False, "pause": 15, "max_requests": None}
    return argparse.Namespace(**{**base, **over})


def _index(world):
    return {(r["wiki"], r["title"]): r for r in wikipedia.read_tsv(world["dest"] / wk.INDEX_FILE)}


def _misses(world):
    return {(r["wiki"], r["title"]) for r in wikipedia.read_tsv(world["dest"] / wk.MISSES_FILE)}


def test_what_waits_is_the_pulls_plan_less_what_the_store_answers_measured_offline(malta):
    first = wk.waiting(malta["dest"], malta["notes"])
    assert not malta["dest"].exists()                                         # measuring writes nothing
    # before the sitematrix was ever read no edition is known open: everything is "at most"
    assert first["lookups"] == 6 and not first["exact"] and first["waiting"] == {}
    assert first["unknown"] == {"en": ["Attard", "Balzan", "Birgu"], "mt": ["Attard", "Balzan", "Birgu"]}
    report = wk.plan_report(first, pause=15, cap=4)
    assert "3 titles ask 6 lookups over 2 editions" in report and "     6 more at most, in 2 editions" in report
    assert "1 requests for certain" in report and "9 at most" in report and "at --max-requests 4: 1 to 3 runs" in report
    api = _Api()
    net = _paced(api)
    got = wk.backfill(malta["dest"], malta["notes"], http=net, today="2026-12-10", say=lambda s: None)
    # the sitematrix first, then one lookup an edition and one parse an entry found - and nothing else
    assert api.asked == [("meta", "sitematrix", ""), ("en", "query", "Attard|Balzan|Birgu"), ("en", "parse", "92559757"),
                         ("en", "parse", "78"), ("mt", "query", "Attard|Balzan|Birgu")]
    assert net.requests == 5 and net.slept == [14] * 4                        # one at a time, the pause between
    assert len(api.agents) == 1 and "@" not in next(iter(api.agents))         # the project's User-Agent, no address
    assert got["counts"] == {"stored": 1, "no-transcription": 1, "missing": 4}
    assert {k: r["status"] for k, r in _index(malta).items()} == {("enwiktionary", "Attard"): "stored",
                                                                  ("enwiktionary", "Balzan"): "no-transcription"}
    assert len(_misses(malta)) == 4
    # a miss, an entry without a transcription and a stored entry are all answers: nothing waits, exactly
    after = wk.waiting(malta["dest"], malta["notes"])
    assert after["exact"] and after["waiting"] == {} and after["unknown"] == {}
    assert "no lookup waits" in wk.plan_report(after)
    again = _Api()
    wk.backfill(malta["dest"], malta["notes"], http=_paced(again), today="2026-12-11", say=lambda s: None)
    assert again.asked == [("meta", "sitematrix", "")]                        # a rerun asks for nothing answered


def test_a_capped_backfill_stops_cleanly_and_the_same_command_resumes(malta):
    said = []
    first = _Api()
    net = _paced(first, cap=3)
    assert wk.run_backfill(_args(malta, max_requests=3), net, said.append) == 0
    assert first.asked == [("meta", "sitematrix", ""), ("en", "query", "Attard|Balzan|Birgu"), ("en", "parse", "92559757")]
    assert "the cap of 3 requests is spent: 5 lookups wait beyond the cap - the same command resumes" in said[-2]
    assert said[-1] == "this run: 3 requests."
    assert set(_index(malta)) == {("enwiktionary", "Attard")} and not _misses(malta)   # what was answered is kept
    assert not (malta["dest"] / wk.LOCK_FILE).exists()
    second = _Api()
    assert wk.run_backfill(_args(malta), _paced(second), said.append) == 0
    assert second.lookups() == ["Balzan|Birgu", "Attard|Balzan|Birgu"]        # Attard is not asked of English again
    assert ("en", "parse", "92559757") not in second.asked and said[-1] == "this run: 4 requests."
    assert len(_index(malta)) == 2 and len(_misses(malta)) == 4


@pytest.mark.parametrize("answer, code", [(_Json({}, 403), 4), (_Json({}, 429), 4),
                                          (_Json(body=b"<html>Please solve this CAPTCHA</html>"), 5)])
def test_a_refusal_or_a_bot_check_stops_the_backfill_at_once_with_no_retry(malta, answer, code):
    said = []
    api = _Api(answers={("en", "query"): [answer]})
    net = _paced(api)
    assert wk.run_backfill(_args(malta), net, said.append) == code
    assert api.asked == [("meta", "sitematrix", ""), ("en", "query", "Attard|Balzan|Birgu")]   # once, nothing after
    assert net.slept == [14] and said[-1] == "this run: 2 requests."          # the pause, never a backoff
    assert not _index(malta) and not _misses(malta)                           # a refusal answers no lookup
    assert wk.waiting(malta["dest"], malta["notes"])["waiting"] == {"en": ["Attard", "Balzan", "Birgu"],
                                                                    "mt": ["Attard", "Balzan", "Birgu"]}


def test_a_refused_sitematrix_asks_for_nothing_else_and_writes_nothing(malta):
    said = []
    api = _Api(answers={("meta", "sitematrix"): [_Json({}, 403)]})
    assert wk.run_backfill(_args(malta), _paced(api), said.append) == 4
    assert len(api.asked) == 1 and said[-1] == "this run: 1 requests."
    assert not [p for p in malta["dest"].rglob("*") if p.is_file()]


def test_an_error_is_no_answer_and_an_api_that_fails_twice_running_stops_the_run(malta, monkeypatch):
    said = []
    api = _Api(answers={("en", "parse"): [_Json({}, 500)]})
    assert wk.run_backfill(_args(malta), _paced(api), said.append) == 0
    assert _index(malta)[("enwiktionary", "Attard")]["status"] == "error"
    assert wk.waiting(malta["dest"], malta["notes"])["waiting"] == {"en": ["Attard"]}   # asked again by the next run
    again = _Api()
    assert wk.run_backfill(_args(malta), _paced(again), said.append) == 0
    assert again.lookups() == ["Attard"] and _index(malta)[("enwiktionary", "Attard")]["status"] == "stored"
    # lookups the API will not answer: the edition waits, and after LOOKUP_FAILURES in a row the run stops
    monkeypatch.setattr(wk, "LOOKUP_FAILURES", 2)
    for name in (wk.INDEX_FILE, wk.MISSES_FILE):
        (malta["dest"] / name).unlink()
    down = _Api(answers={("en", "query"): [_Json({}, 500)], ("mt", "query"): [_Json({}, 500)]})
    assert wk.run_backfill(_args(malta), _paced(down), said.append) == 3
    assert "2 lookups in a row failed" in said[-2] and not _index(malta) and not _misses(malta)


def test_a_backfill_drops_no_row_asks_no_recorded_miss_and_widens_an_answered_entrys_scope(malta):
    malta["dest"].mkdir()
    keep = {"scope": "MT-60", "kind": wk.KIND, "wiki": "enwiktionary", "title": "Valletta", "pageid": "5", "revid": "6",
            "file": "enwiktionary/5.json", "why": "exact title: MT-60 placeOri half 1 `Valletta`", "status": "stored"}
    held = {**keep, "scope": "MT-99", "title": "Attard", "pageid": "6287497", "revid": "1", "file": "enwiktionary/6287497.json",
            "why": "exact title: MT-99 placeOri half 1 `Attard`"}
    wikipedia.write_tsv(malta["dest"] / wk.INDEX_FILE, wk.INDEX_COLUMNS, [held, keep])
    wikipedia.write_tsv(malta["dest"] / wk.MISSES_FILE, wk.MISS_COLUMNS,
                        [{"wiki": "enwiktionary", "title": "Birgu", "checked": "2026-10-18"}])
    api = _Api()
    wk.backfill(malta["dest"], malta["notes"], http=_paced(api), today="2026-12-10", say=lambda s: None)
    assert api.lookups("en") == ["Balzan"]                                    # not the entry held, nor the miss
    index = _index(malta)
    assert index[("enwiktionary", "Valletta")] == keep                        # nobody asks for it now: kept as it was
    attard = index[("enwiktionary", "Attard")]
    assert attard["scope"] == "MT-01 MT-99" and attard["revid"] == "1" and attard["status"] == "stored"
    assert attard["why"].startswith(held["why"] + "; MT-01 placeOri half 1 `Attard`")
    assert ("enwiktionary", "Birgu") in _misses(malta)


def test_the_wider_readings_are_flags_and_off_unless_given(malta):
    rows = dict(MALTA, **{"MT-04": {"placeOri": "Gudja", "capitalOri": "Gudja", "language": "Maltese",
                                    "placeIPA": "[ˈɡud.ja]", "capitalIPA": "[ˈɡud.ja]"}})
    _notes(malta["notes"], rows)
    assert "Gudja" not in wk.waiting(malta["dest"], malta["notes"])["titles"]             # a filled cell asks nothing
    wide = wk.waiting(malta["dest"], malta["notes"], only_empty=False)
    assert "Gudja" in wide["titles"] and "Gudja" in wide["unknown"]["en"]                 # --all-cells
    assert wk.waiting(malta["dest"], malta["notes"], editions=("en", "fr"))["unknown"].keys() == {"en", "fr", "mt"}
    assert wk.waiting(malta["dest"], malta["notes"], native=False)["unknown"].keys() == {"en"}
    api = _Api(open_editions=("en", "mt", "fr"))
    wk.backfill(malta["dest"], malta["notes"], http=_paced(api), today="2026-12-10", say=lambda s: None)
    assert not api.lookups("fr") and not [t for t in api.lookups() if "Gudja" in t]       # the default asks neither


def test_a_second_backfill_is_refused_while_one_holds_the_store(malta, capsys):
    malta["dest"].mkdir()
    (malta["dest"] / wk.LOCK_FILE).write_text("1")
    api = _Api()
    assert wk.run_backfill(_args(malta), _paced(api), lambda s: None) == 6
    assert api.asked == [] and "another backfill holds the store" in capsys.readouterr().err


def test_status_and_plan_write_nothing(malta, capsys):
    assert wk.main(["--plan", "--dest", str(malta["dest"]), "--notes", str(malta["notes"])]) == 0
    assert wk.main(["--status", "--dest", str(malta["dest"]), "--notes", str(malta["notes"])]) == 0
    out = capsys.readouterr().out
    assert "3 titles ask 6 lookups" in out and "lookups_waiting: 0 for the empty IPA cells, and at most 6" in out
    assert not malta["dest"].exists()


# --- English Wiktionary's soft redirect -----------------------------------------------------

ZH_IPA = ('<h2 id="Chinese">Chinese</h2><h3>Pronunciation</h3><ul><li>Sinological IPA: '
          '<span class="IPA">/lu³⁵ ʈ͡ʂoʊ̯⁵⁵/</span></li></ul>')
LUZHOU = {"泸州": (1, 2, "<h2>Chinese</h2><p>For pronunciation and definitions of 泸州, see 瀘州.</p>",
                  "==Chinese==\n{{zh-see|瀘州}}"),
          "瀘州": (3, 4, ZH_IPA, "==Chinese==\n{{zh-pron|m=Lúzhōu}}")}


class _Luzhou(_Api):
    """English Wiktionary with Luzhou's two entries: the simplified one a soft redirect, the traditional one
    with the pronunciation."""

    def get(self, url, params=None, headers=None, timeout=None):
        edition = url.split("//", 1)[1].split(".", 1)[0]
        action = (params or {}).get("action", "")
        if action == "query":
            self.asked.append((edition, action, params["titles"]))
            pages = [{"title": t, "ns": 0, "pageid": LUZHOU[t][0], "revisions": [{"revid": LUZHOU[t][1], "timestamp": "T"}]}
                     if t in LUZHOU else {"title": t, "ns": 0, "missing": True} for t in params["titles"].split("|")]
            return _Json({"query": {"pages": pages}})
        if action == "parse":
            self.asked.append((edition, action, params["oldid"]))
            title, (_, revid, markup, wikitext) = next((t, e) for t, e in LUZHOU.items() if str(e[1]) == params["oldid"])
            return _Json({"parse": {"title": title, "revid": revid, "wikitext": wikitext, "text": markup}})
        return super().get(url, params, headers, timeout)


@pytest.fixture
def luzhou(malta):
    _notes(malta["notes"], {"CN-5105": {"placeOri": "泸州", "capitalOri": "-", "language": "Chinese"}})
    return malta


def test_a_soft_redirect_names_the_entry_it_sends_to_and_its_keys_say_so():
    assert wk.soft_redirects("==Chinese==\n{{zh-see|瀘州}}") == ["瀘州"]
    assert wk.soft_redirects("{{zh-see| 瀘州 |s}}\n{{zh-see|瀘州}}") == ["瀘州"]           # a kind, a repeat
    assert wk.soft_redirects("{{zh-see|泸州}}", title="泸州") == []                       # never itself
    assert wk.soft_redirects("{{zh-pron|m=Lúzhōu}} {{zh-l|瀘州}}") == []
    key = wk.Key("泸州", "CN-5105", "placeIPA", "placeOri", 1, ("Chinese",))
    sent = wk.redirect_keys([key], "泸州", "瀘州")
    assert [k.title for k in sent] == ["瀘州"]
    assert sent[0].why() == "CN-5105 placeOri half 1 `泸州`, whose entry sends its Chinese to `瀘州` ({{zh-see}}) (Chinese)"
    assert wk.redirect_keys(sent, "瀘州", "泸州") == []                                     # one hop
    assert wk.index_row("enwiktionary", "瀘州", sent, "stored")["why"].startswith("soft redirect: CN-5105 placeOri")


def test_a_recheck_finds_a_soft_redirect_and_stores_the_entry_it_names(luzhou):
    luzhou["dest"].mkdir()
    wikipedia.write_tsv(luzhou["dest"] / wk.INDEX_FILE, wk.INDEX_COLUMNS, [wk.index_row(
        "enwiktionary", "泸州", [wk.Key("泸州", "CN-5105", "placeIPA", "placeOri", 1, ("Chinese",))],
        "no-transcription", 1, 2)])
    plain = _Luzhou(open_editions=("en",))
    wk.backfill(luzhou["dest"], luzhou["notes"], http=_paced(plain), today="2026-12-23", say=lambda s: None)
    assert plain.asked == [("meta", "sitematrix", "")]          # answered, and not stored: nothing to follow
    api = _Luzhou(open_editions=("en",))
    got = wk.backfill(luzhou["dest"], luzhou["notes"], http=_paced(api), today="2026-12-23", say=lambda s: None,
                      recheck=True)
    assert api.asked == [("meta", "sitematrix", ""), ("en", "query", "泸州"), ("en", "parse", "2"),
                         ("en", "query", "瀘州"), ("en", "parse", "4")]
    assert got["counts"]["stored"] == 1 and got["counts"]["soft redirects followed"] == 1
    index = _index(luzhou)
    assert index[("enwiktionary", "泸州")]["status"] == "no-transcription"
    row = index[("enwiktionary", "瀘州")]
    assert (row["status"], row["file"], row["scope"]) == ("stored", "enwiktionary/3.json", "CN-5105")
    assert row["why"] == ("soft redirect: CN-5105 placeOri half 1 `泸州`, whose entry sends its Chinese to `瀘州` "
                          "({{zh-see}}) (Chinese)")
    record = json.loads((luzhou["dest"] / "enwiktionary" / "3.json").read_text(encoding="utf-8"))
    assert record["title"] == "瀘州" and "/lu³⁵ ʈ͡ʂoʊ̯⁵⁵/" in record["rendered"]
    again = _Luzhou(open_editions=("en",))                      # both answered: a rerun asks nothing
    wk.backfill(luzhou["dest"], luzhou["notes"], http=_paced(again), today="2026-12-24", say=lambda s: None)
    assert again.asked == [("meta", "sitematrix", "")]


def test_a_stored_entrys_soft_redirect_is_read_offline_and_a_pull_follows_one_too(luzhou, monkeypatch):
    dest = luzhou["dest"]
    key = wk.Key("泸州", "CN-5105", "placeIPA", "placeOri", 1, ("Chinese",))
    wk.store(dest, {"wiki": "enwiktionary", "title": "泸州", "pageid": 1, "revid": 2, "wikitext": "{{zh-see|瀘州}}",
                    "rendered": "x"})
    wikipedia.write_tsv(dest / wk.INDEX_FILE, wk.INDEX_COLUMNS,
                        [wk.index_row("enwiktionary", "泸州", [key], "stored", 1, 2, "enwiktionary/1.json")])
    api = _Luzhou(open_editions=("en",))
    wk.backfill(dest, luzhou["notes"], http=_paced(api), today="2026-12-23", say=lambda s: None)
    assert api.asked == [("meta", "sitematrix", ""), ("en", "query", "瀘州"), ("en", "parse", "4")]
    assert _index(luzhou)[("enwiktionary", "瀘州")]["status"] == "stored"
    # a pull: the simplified entry parsed, the traditional one it names looked up and stored in the same run
    for name in (wk.INDEX_FILE, wk.MISSES_FILE):
        (dest / name).unlink(missing_ok=True)
    pulled = _Luzhou(open_editions=("en",))
    monkeypatch.setattr(wk, "open_wiktionaries", lambda http: {"en"})
    got = wk.pull(dest, luzhou["notes"], refresh=True, http=pulled, today="2026-12-23", say=lambda s: None)
    assert got["counts"]["soft redirects followed"] == 1
    assert {k[1]: r["status"] for k, r in _index(luzhou).items()} == {"泸州": "no-transcription", "瀘州": "stored"}
