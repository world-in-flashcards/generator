"""The Wikipedia mirror's pure parts: file names, the index format, which editions a row wants,
and what a page's wikitext is taken to link."""

from __future__ import annotations

import pytest

from src import wikipedia as wp


# --- names and paths ---------------------------------------------------------------------


def test_a_page_is_stored_under_its_wiki_and_page_id():
    assert wp.page_file("en", 12345) == "en/12345.json"
    assert wp.page_file("zh-min-nan", "7") == "zh-min-nan/7.json"


@pytest.mark.parametrize("wiki", ["../en", "en/..", "EN", "", "en wiki", "en\\x", ".", "-en"])
def test_a_wiki_code_that_is_not_a_plain_code_is_refused(wiki):
    with pytest.raises(ValueError):
        wp.page_file(wiki, 1)


@pytest.mark.parametrize("pageid", [0, -3, "12a", "1/2", "../1"])
def test_a_page_id_that_is_not_a_positive_integer_is_refused(pageid):
    with pytest.raises(ValueError):
        wp.page_file("en", pageid)


def test_sitelink_keys_map_to_editions_and_back():
    assert wp.site_to_wiki("frwiki") == "fr"
    assert wp.site_to_wiki("zh_min_nanwiki") == "zh-min-nan"
    assert wp.site_to_wiki("be_x_oldwiki") == "be-tarask"
    assert wp.wiki_to_site("be-tarask") == "be_x_oldwiki"
    assert wp.wiki_to_site("zh-yue") == "zh_yuewiki"


@pytest.mark.parametrize("site", ["commonswiki", "specieswiki", "enwikivoyage", "dewikiquote", "wikidatawiki"])
def test_sitelinks_to_other_projects_are_not_editions(site):
    assert wp.site_to_wiki(site) is None


def test_the_page_url_keeps_the_title_readable_and_safe():
    assert wp.page_url("en", "Georgia (country)") == "https://en.wikipedia.org/wiki/Georgia_(country)"
    assert wp.page_url("fr", "Île-de-France").startswith("https://fr.wikipedia.org/wiki/%C3%8Ele-de-France")


def test_title_batches_respect_count_and_url_length():
    titles = [f"T{n}" for n in range(120)]
    batches = list(wp.title_batches(titles))
    assert [len(b) for b in batches] == [50, 50, 20]
    long = ["თბილისი" * 8] * 60      # Georgian, percent-encoded 9 bytes a letter
    batches = list(wp.title_batches(long, max_chars=5000))
    assert sum(len(b) for b in batches) == 60
    assert all(sum(len(wp.quote(t)) + 3 for t in b) <= 5000 for b in batches)


# --- the index ---------------------------------------------------------------------------


def test_the_index_round_trips(tmp_path):
    rows = [
        wp.IndexRow(code="FRA", country="FRA", item="Q142", wiki="fr", title="France", pageid=3,
                    revid=99, file="fr/3.json", why="native:French=fr (row language)"),
        wp.IndexRow(code="AFG.10_1", country="AFG", item="Q170433", wiki="en", title="Ghor Province",
                    pageid=1234, revid=5678, file="en/1234.json", why="english"),
        wp.IndexRow(code="GEO", country="GEO", item="Q230", wiki="ka", title="საქართველო",
                    pageid=8, revid=9, file="ka/8.json", why="native:Georgian=ka (row language)"),
    ]
    path = wp.write_index(tmp_path / "index.tsv", rows)
    assert wp.read_index(path) == sorted(rows, key=lambda r: (r.code, r.wiki))


def test_a_cell_cannot_break_the_tsv(tmp_path):
    path = wp.write_tsv(tmp_path / "gaps.tsv", wp.GAP_COLUMNS,
                        [{"code": "X", "country": "X", "item": "", "wiki": "",
                          "reason": 'a\ttab, a\nnewline and "quotes"'}])
    rows = wp.read_tsv(path)
    assert len(rows) == 1 and rows[0]["reason"] == 'a tab, a newline and "quotes"'


# --- which editions a row wants ----------------------------------------------------------


def test_languages_split_on_slashes_and_lose_their_parentheticals():
    assert wp.split_languages("Romanian (written in cyrillic) / Russian / Ukrainian") == ["Romanian", "Russian", "Ukrainian"]
    assert wp.split_languages("English/ Scots / Scottish Gaelic") == ["English", "Scots", "Scottish Gaelic"]
    assert wp.split_languages("") == []


def test_the_rows_own_language_wins_and_every_language_of_it_is_wanted():
    wanted, unmapped = wp.native_plan("IRL", "Irish / English", "English", ["English", "Irish"])
    assert [w.wiki for w in wanted] == ["ga", "en"]
    assert wanted[0].why == "native:Irish=ga (row language)"
    assert unmapped == []


def test_a_subdivision_falls_back_to_its_country_card_and_then_to_p37():
    wanted, _ = wp.native_plan("AFG", "", "Dari", ["Pashto", "Dari"])
    assert [(w.wiki, w.why) for w in wanted] == [("fa", "native:Dari=fa (country row language)")]
    wanted, _ = wp.native_plan("AUT", "", "", ["German", "Austrian Sign Language"])
    assert [(w.wiki, w.why) for w in wanted] == [("de", "native:German=de (country P37)")]


def test_a_second_level_card_with_no_language_of_its_own_takes_its_first_level_cards():
    wanted, unmapped = wp.native_plan("ESP", "", "Spanish", ["Spanish"], parent_language="Catalan / Spanish")
    assert [(w.wiki, w.why) for w in wanted] == [("ca", "native:Catalan=ca (parent row language)"),
                                                 ("es", "native:Spanish=es (parent row language)")]
    assert unmapped == []


def test_the_rows_own_language_wins_over_its_first_level_cards():
    wanted, _ = wp.native_plan("BEL", "Dutch", "Dutch / French", ["Dutch", "French", "German"],
                               parent_language="French / German")
    assert [(w.wiki, w.why) for w in wanted] == [("nl", "native:Dutch=nl (row language)")]


def test_a_first_level_card_with_no_language_falls_through_to_the_country_card():
    wanted, _ = wp.native_plan("ESP", "", "Spanish", ["Spanish"], parent_language="")
    assert [(w.wiki, w.why) for w in wanted] == [("es", "native:Spanish=es (country row language)")]
    assert wp.native_plan("ESP", "", "Spanish", ["Spanish"]) == (wanted, [])        # no parent named is none


def test_a_first_level_language_with_no_mapping_is_reported_under_its_evidence():
    wanted, unmapped = wp.native_plan("ESP", "", "Spanish", (), parent_language="Silbo / Spanish")
    assert [w.wiki for w in wanted] == ["es"]
    assert unmapped == ["Silbo (parent row language)"]


def test_the_first_level_card_of_a_second_level_card_is_read_from_the_tier_table(monkeypatch):
    from types import SimpleNamespace

    from src import secondlevel

    monkeypatch.setattr(secondlevel, "units", lambda: {"ES-GI": SimpleNamespace(parent="ES-CT"),
                                                       "BE-VAN": SimpleNamespace(parent="BE-VLG")})
    assert wp.parent_cards() == {"ES-GI": "ES-CT", "BE-VAN": "BE-VLG"}


def test_the_country_decides_what_serbo_croatian_means():
    assert [w.wiki for w in wp.native_plan("HRV", "Serbo-Croatian", "", ())[0]] == ["hr"]
    assert [w.wiki for w in wp.native_plan("BIH", "Serbo-Croatian", "", ())[0]] == ["bs", "hr", "sr"]
    assert [w.wiki for w in wp.native_plan("XXX", "Serbo-Croatian", "", ())[0]] == ["sh"]


def test_a_language_with_no_mapping_is_reported_not_guessed():
    wanted, unmapped = wp.native_plan("GIN", "", "", ["French", "languages of Guinea"])
    assert [w.wiki for w in wanted] == ["fr"]
    assert unmapped == ["languages of Guinea (country P37)"]


def test_english_asked_for_twice_is_one_page_with_both_reasons():
    merged = wp.merge_wanted([wp.Wanted("en", "english"), wp.Wanted("ga", "native:Irish=ga (row language)"),
                              wp.Wanted("en", "native:English=en (row language)")])
    assert merged == [wp.Wanted("en", "english + native:English=en (row language)"),
                      wp.Wanted("ga", "native:Irish=ga (row language)")]


def test_every_mapped_code_is_a_valid_directory_name():
    for wikis in list(wp.LANGUAGE_WIKIS.values()) + list(wp.COUNTRY_LANGUAGE_WIKIS.values()):
        for wiki in wikis:
            assert wp.check_wiki(wiki) == wiki


def test_the_language_table_is_keyed_lowercase():
    assert all(name == name.lower() for name in wp.LANGUAGE_WIKIS)
    assert all(name == name.lower() and len(country) == 3 for name, country in wp.COUNTRY_LANGUAGE_WIKIS)


# --- wikitext ----------------------------------------------------------------------------


def test_links_are_read_with_anchors_and_labels_dropped():
    text = "See [[Flag of Ontario|its flag]], [[Toronto#History]], [[toronto]] and [[:Category:Ontario]]."
    assert wp.links_in(text) == ["Flag of Ontario", "Toronto", "Category:Ontario"]


def test_pronunciation_help_comes_from_links_and_templates():
    text = ("'''Kagoshima''' ({{IPAc-en|k|ae|g}}; {{IPA|ja|kaɡoɕima|}}) or {{IPA-es|kaˈɣo}} "
            "see [[Help:IPA/Japanese|key]] {{IPA|xx|q}}")
    found = wp.ipa_help_pages(text, {"en": "English", "ja": "Japanese", "es": "Spanish"})
    assert found == {"Help:IPA/Japanese": "linked", "Help:IPA/English": "{{IPAc-en}}",
                     "Help:IPA/Spanish": "{{IPA-es}}", "Help:IPA": "{{IPA|xx}}"}


def test_linked_followups_keep_only_the_subjects_own_lists_and_flags():
    text = ("[[Provinces of Turkey]] [[List of provinces of Turkey by area]] [[Flag of Turkey]] "
            "[[Flag of Greece]] [[Coat of arms of Turkey|arms]] [[List of sovereign states]] "
            "[[Turkey national football team]] [[Category:Flags of Turkey]]")
    got = wp.linked_followups(text, {"Turkey"}, is_country=True)
    assert got == [("subdivision-list", "Provinces of Turkey"),
                   ("subdivision-list", "List of provinces of Turkey by area"),
                   ("flag-or-arms-page", "Flag of Turkey"),
                   ("flag-or-arms-page", "Coat of arms of Turkey")]
    assert wp.linked_followups(text, {"Turkey"}, is_country=False) == [
        ("flag-or-arms-page", "Flag of Turkey"), ("flag-or-arms-page", "Coat of arms of Turkey")]


def test_a_subdivision_type_is_a_countrys_tier_only_where_it_names_that_country():
    tiers = wp.own_tier({"IRL": {"Q179872", "Q10864048"}, "ISL": {"Q842100", "Q34763"}},
                        {"Q179872": {"Q27"}, "Q842100": {"Q189"}, "Q10864048": set()},
                        {"IRL": "Q27", "ISL": "Q189"})
    assert tiers == {"IRL": {"Q179872"}, "ISL": {"Q842100"}}


def test_help_page_names_keep_hyphenated_capitals():
    names = wp.ipa_language_names()
    assert names["sh"] == "Serbo-Croatian"
    assert names["en"] == "English" and names["es"] == "Spanish"


def test_a_title_loses_only_its_disambiguator():
    assert wp.bare_title("Georgia (country)") == "Georgia"
    assert wp.bare_title("Bosnia and Herzegovina") == "Bosnia and Herzegovina"


# --- fetching the followups --------------------------------------------------------------


def _followup(kind="capital", wiki="en", title="Oranjestad", exists="yes", scope="ABW", why="sitelink of Q1"):
    return {"scope": scope, "kind": kind, "wiki": wiki, "title": title, "exists": exists, "why": why}


def test_followup_targets_are_one_kind_that_exists_once_per_page():
    rows = [_followup(), _followup(wiki="nl", title="Oranjestad (Aruba)"), _followup(kind="flag", title="Flag of Aruba"),
            _followup(title="Nowhere", exists="no"), _followup(title="Unknown", exists="unknown"),
            _followup(scope="XXX"), _followup(wiki="../en", title="Escape")]
    got = wp.followup_targets(rows, "capital")
    assert [(r["wiki"], r["title"], r["scope"]) for r in got] == [("en", "Oranjestad", "ABW"),
                                                                 ("nl", "Oranjestad (Aruba)", "ABW")]
    assert set(got[0]) == set(wp.FOLLOWUP_COLUMNS)


def test_a_followup_is_downloaded_only_when_its_revision_is_not_stored():
    file = "en/7.json"
    assert wp.followup_action(None, file, None, 100, refresh=False) == (True, "stored")
    assert wp.followup_action(None, file, 99, 100, refresh=False) == (True, "stored")
    assert wp.followup_action(None, file, 100, 100, refresh=True) == (True, "stored")
    # Already on disk at this revision: a region page, or another followup's.
    assert wp.followup_action(None, file, 100, 100, refresh=False) == (False, "reused")
    # Written by an earlier followup fetch: still "stored" on a rerun.
    prev = {"status": "stored", "file": file, "revid": "100"}
    assert wp.followup_action(prev, file, 100, 100, refresh=False) == (False, "stored")
    assert wp.followup_action({**prev, "revid": "99"}, file, 100, 100, refresh=False) == (False, "reused")
    assert wp.followup_action({**prev, "status": "reused"}, file, 100, 100, refresh=False) == (False, "reused")


def test_a_followup_status_outside_the_vocabulary_is_refused():
    with pytest.raises(ValueError):
        wp.followup_index_row(_followup(), "fetched")


def test_merging_the_followup_index_keeps_other_kinds_and_pending_rows():
    def row(kind, title, status="stored"):
        return wp.followup_index_row(_followup(kind=kind, title=title), status, 1, 2, "en/1.json")

    previous = [row("flag", "Flag of Aruba"), row("capital", "A"), row("capital", "B"), row("capital", "Gone")]
    done = [row("capital", "A", "reused")]
    merged = wp.merge_followup_index(previous, "capital", done, pending={("en", "B")})
    assert [(r["kind"], r["title"], r["status"]) for r in merged] == [
        ("capital", "A", "reused"), ("capital", "B", "stored"), ("flag", "Flag of Aruba", "stored")]


def test_fetching_followups_stores_reuses_and_indexes(tmp_path, monkeypatch):
    dest = tmp_path
    wp.write_tsv(dest / wp.FOLLOWUPS_FILE, wp.FOLLOWUP_COLUMNS, [
        _followup(title="Oranjestad"), _followup(title="Oranjestad, Aruba", scope="ABW.1"),
        _followup(title="Vaduz", scope="LIE"), _followup(title="Atlantis", scope="ATL"),
        _followup(kind="flag", title="Flag of Aruba")])
    # Vaduz is already stored at its current revision, as a region page would be.
    (dest / "en").mkdir()
    (dest / "en" / "20.json").write_text('{"title": "Vaduz", "revid": 200, "wikitext": "x"}', encoding="utf-8")
    info = {"Oranjestad": {"title": "Oranjestad, Aruba", "pageid": 10, "lastrevid": 100,
                           "redirected_from": "Oranjestad"},
            "Oranjestad, Aruba": {"title": "Oranjestad, Aruba", "pageid": 10, "lastrevid": 100, "redirected_from": ""},
            "Vaduz": {"title": "Vaduz", "pageid": 20, "lastrevid": 200, "redirected_from": ""},
            "Atlantis": {"missing": True, "title": "Atlantis"}}
    fetched = []

    def fake_contents(http, wiki, pageids):
        fetched.append(sorted(pageids))
        return {10: {"title": "Oranjestad, Aruba", "revid": 100, "timestamp": "T", "wikitext": "city"}}

    monkeypatch.setattr(wp, "_session", lambda: None)
    monkeypatch.setattr(wp, "page_info", lambda http, wiki, titles: {t: info[t] for t in titles})
    monkeypatch.setattr(wp, "page_contents", fake_contents)
    monkeypatch.setattr(wp, "_say", lambda text: None)

    wp.fetch_followups("capital", dest)
    assert fetched == [[10]]
    record = wp._stored(dest / "en" / "10.json")
    assert record["redirected_from"] == "Oranjestad" and record["revid"] == 100
    rows = {r["title"]: r for r in wp.read_tsv(dest / wp.FOLLOWUP_INDEX_FILE)}
    assert set(rows) == {"Oranjestad", "Oranjestad, Aruba", "Vaduz", "Atlantis"}
    assert (rows["Oranjestad"]["status"], rows["Oranjestad"]["file"]) == ("stored", "en/10.json")
    assert rows["Oranjestad, Aruba"]["status"] == "stored"
    assert (rows["Vaduz"]["status"], rows["Vaduz"]["revid"]) == ("reused", "200")
    assert (rows["Atlantis"]["status"], rows["Atlantis"]["file"]) == ("missing", "")
    assert rows["Oranjestad, Aruba"]["scope"] == "ABW.1" and rows["Vaduz"]["why"] == "sitelink of Q1"

    # A rerun downloads nothing and keeps each status.
    fetched.clear()
    wp.fetch_followups("capital", dest)
    assert fetched == []
    again = {r["title"]: r["status"] for r in wp.read_tsv(dest / wp.FOLLOWUP_INDEX_FILE)}
    assert again == {t: r["status"] for t, r in rows.items()}


def test_a_followup_fetch_limited_to_codes_asks_for_theirs_and_keeps_every_other_row(tmp_path, monkeypatch):
    # A new card's follow-up pages are stored without asking after any other card's: no other stored revision moves.
    dest = tmp_path
    wp.write_tsv(dest / wp.FOLLOWUPS_FILE, wp.FOLLOWUP_COLUMNS, [
        _followup(title="Oranjestad", scope="ABW"), _followup(title="Vaduz", scope="LIE"),
        _followup(title="Namur", scope="BE-WAL BE-WNA")])
    info = {"Oranjestad": {"title": "Oranjestad", "pageid": 10, "lastrevid": 100, "redirected_from": ""},
            "Vaduz": {"title": "Vaduz", "pageid": 20, "lastrevid": 200, "redirected_from": ""},
            "Namur": {"title": "Namur", "pageid": 30, "lastrevid": 300, "redirected_from": ""}}
    asked = []

    def fake_info(http, wiki, titles):
        asked.append(sorted(titles))
        return {t: info[t] for t in titles}

    monkeypatch.setattr(wp, "_session", lambda: None)
    monkeypatch.setattr(wp, "page_info", fake_info)
    monkeypatch.setattr(wp, "page_contents", lambda http, wiki, pageids: {
        p: {"title": {10: "Oranjestad", 20: "Vaduz", 30: "Namur"}[p], "revid": p * 10, "timestamp": "T",
            "wikitext": "x"} for p in pageids})
    monkeypatch.setattr(wp, "_say", lambda text: None)

    wp.fetch_followups("capital", dest, only={"LIE"})
    assert asked == [["Vaduz"]]
    assert [r["title"] for r in wp.read_tsv(dest / wp.FOLLOWUP_INDEX_FILE)] == ["Vaduz"]
    # a page shared with another card is the named card's too; a country's ISO3 names every card of it
    asked.clear()
    wp.fetch_followups("capital", dest, only={"BE-WNA"})
    assert asked == [["Namur"]]
    kept = {r["title"]: r["status"] for r in wp.read_tsv(dest / wp.FOLLOWUP_INDEX_FILE)}
    assert kept == {"Vaduz": "stored", "Namur": "stored"}       # Vaduz's row waits as it stood
    assert wp.in_scope("BE-WAL BE-WNA", {"BEL"}) and not wp.in_scope("ABW", {"BEL"}) and wp.in_scope("ABW", None)


def test_a_page_that_returns_no_content_is_an_error_not_a_stale_file(tmp_path, monkeypatch):
    wp.write_tsv(tmp_path / wp.FOLLOWUPS_FILE, wp.FOLLOWUP_COLUMNS, [_followup(title="Vaduz")])
    (tmp_path / "en").mkdir()
    (tmp_path / "en" / "20.json").write_text('{"title": "Vaduz", "revid": 150}', encoding="utf-8")
    monkeypatch.setattr(wp, "_session", lambda: None)
    monkeypatch.setattr(wp, "page_info", lambda http, wiki, titles: {
        "Vaduz": {"title": "Vaduz", "pageid": 20, "lastrevid": 200, "redirected_from": ""}})
    monkeypatch.setattr(wp, "page_contents", lambda http, wiki, pageids: {})
    monkeypatch.setattr(wp, "_say", lambda text: None)
    wp.fetch_followups("capital", tmp_path)
    [row] = wp.read_tsv(tmp_path / wp.FOLLOWUP_INDEX_FILE)
    assert (row["status"], row["file"], row["revid"]) == ("error", "", "200")


def test_the_mirror_sends_the_projects_descriptive_user_agent():
    # Wikimedia's API etiquette (ruled 2026-11-01): a descriptive User-Agent on every request. What it may
    # say is held in test_wikidata.py; here, that the mirror's session sends it.
    from src.wikidata import USER_AGENT

    assert wp._session().headers["User-Agent"] == USER_AGENT


# --- a stored revision is never lost -----------------------------------------------------


def test_a_kept_revision_is_named_beside_its_page():
    assert wp.revision_file("en", 20, 150) == "en/20@150.json"
    for revid in (0, -1, "15a", "../1"):
        with pytest.raises(ValueError):
            wp.revision_file("en", 20, revid)


def _vaduz_moves(tmp_path, monkeypatch, old: str):
    """Vaduz stored at revision 150 as ``old``; the wiki now has revision 200. Returns the download log."""
    wp.write_tsv(tmp_path / wp.FOLLOWUPS_FILE, wp.FOLLOWUP_COLUMNS, [_followup(title="Vaduz", scope="LIE")])
    (tmp_path / "en").mkdir()
    (tmp_path / "en" / "20.json").write_bytes(old.encode("utf-8"))
    fetched = []

    def fake_contents(http, wiki, pageids):
        fetched.append(sorted(pageids))
        return {20: {"title": "Vaduz", "revid": 200, "timestamp": "T", "wikitext": "the new text"}}

    monkeypatch.setattr(wp, "_session", lambda: None)
    monkeypatch.setattr(wp, "page_info", lambda http, wiki, titles: {
        "Vaduz": {"title": "Vaduz", "pageid": 20, "lastrevid": 200, "redirected_from": ""}})
    monkeypatch.setattr(wp, "page_contents", fake_contents)
    monkeypatch.setattr(wp, "_say", lambda text: None)
    return fetched


def test_a_fetch_that_replaces_a_stored_revision_keeps_it(tmp_path, monkeypatch):
    old = '{"title": "Vaduz",  "revid": 150,\n "wikitext": "the old text, capital of Liechtenstein"}'
    fetched = _vaduz_moves(tmp_path, monkeypatch, old)

    wp.fetch_followups("capital", tmp_path)
    assert fetched == [[20]]
    assert wp._stored(tmp_path / "en" / "20.json")["revid"] == 200            # the page's own file is the newest
    assert (tmp_path / "en" / "20@150.json").read_bytes() == old.encode("utf-8")     # the replaced one, byte for byte
    [row] = wp.read_tsv(tmp_path / wp.FOLLOWUP_INDEX_FILE)
    assert (row["file"], row["revid"]) == ("en/20.json", "200")               # no index names a kept file

    # A cite resolves to the revision it names, whichever file holds it.
    assert wp.stored_revision(tmp_path, "en", 20, 150)["wikitext"] == "the old text, capital of Liechtenstein"
    assert wp.stored_revision(tmp_path, "en", "20", "200")["wikitext"] == "the new text"
    assert wp.stored_revision(tmp_path, "en", 20, 175) is None and wp.stored_revision(tmp_path, "en", 21, 150) is None

    # A rerun downloads nothing and keeps nothing more.
    fetched.clear()
    before = {p.name: p.read_bytes() for p in (tmp_path / "en").iterdir()}
    wp.fetch_followups("capital", tmp_path)
    assert fetched == []
    assert {p.name: p.read_bytes() for p in (tmp_path / "en").iterdir()} == before
    assert sorted(before) == ["20.json", "20@150.json"]


def test_a_page_whose_revision_has_not_moved_keeps_nothing(tmp_path, monkeypatch):
    fetched = _vaduz_moves(tmp_path, monkeypatch, '{"title": "Vaduz", "revid": 200, "wikitext": "x"}')
    wp.fetch_followups("capital", tmp_path)
    assert fetched == []
    wp.fetch_followups("capital", tmp_path, refresh=True)          # the same revision downloaded again
    assert fetched == [[20]]
    assert [p.name for p in (tmp_path / "en").iterdir()] == ["20.json"]
    # ... and a revision already kept is not written over
    (tmp_path / "en" / "20@200.json").write_text('{"revid": 200, "wikitext": "kept earlier"}', encoding="utf-8")
    wp._store_page(tmp_path, "en", 20, {"title": "Vaduz", "revid": 300, "timestamp": "T", "wikitext": "y"}, "", "D")
    assert wp._stored(tmp_path / "en" / "20@200.json")["wikitext"] == "kept earlier"


def _cited_world(tmp_path):
    dest, tables = tmp_path / "wikipedia", tmp_path / "tables"
    (dest / "en").mkdir(parents=True)
    tables.mkdir()
    (dest / "en" / "20.json").write_text('{"title": "Vaduz", "revid": 200, "wikitext": "new"}', encoding="utf-8")
    (dest / "en" / "30.json").write_text('{"title": "Namur", "revid": 300, "wikitext": "new"}', encoding="utf-8")
    (dest / "en" / "30@250.json").write_text('{"title": "Namur", "revid": 250, "wikitext": "old"}', encoding="utf-8")
    (tables / "regions.tsv").write_text(
        "code\t#why\n"
        "LIE\tcapitalEng: wiki:en:20@200 'Vaduz' ;; placeOri: wiki:en:20@150 'the capital'\n"
        "BE-WNA\tcapitalEng: wiki:en:30@250 'Namur' ;; note: wiki:en:20@150 again\n", encoding="utf-8")
    (tables / "questions.tsv").write_text("cite\nwiki:de:7@70\nwiki:enwiktionary:9@90\n", encoding="utf-8")
    return dest, tables


def test_the_report_lists_a_cited_revision_that_is_not_stored(tmp_path):
    dest, tables = _cited_world(tmp_path)
    rows = {(r["wiki"], r["pageid"], r["revid"]): r for r in wp.cite_report(dest, tables)}
    assert {k: r["state"] for k, r in rows.items()} == {
        ("en", "20", "200"): "stored", ("en", "20", "150"): "missing", ("en", "30", "250"): "kept",
        ("de", "7", "70"): "no page", ("enwiktionary", "9", "90"): "no page"}
    lost = rows[("en", "20", "150")]
    assert (lost["stored_revid"], lost["cites"], lost["tables"]) == (200, 2, "regions.tsv:2")
    summary = wp.cite_summary(list(rows.values()))
    assert (summary["cites"], summary["cited_revisions"]) == (6, 5)
    assert (summary["revisions_missing"], summary["cites_missing"]) == (1, 2)
    assert summary["missing_by_wiki"] == [("en", 1)] and summary["revisions_no_page"] == 2
    # Once the revision is stored the report has nothing missing.
    (dest / "en" / "20@150.json").write_text('{"revid": 150, "wikitext": "old"}', encoding="utf-8")
    assert wp.cite_summary(wp.cite_report(dest, tables))["revisions_missing"] == 0


def test_cited_revisions_are_fetched_back_by_revision_id(tmp_path, monkeypatch):
    dest, tables = _cited_world(tmp_path)
    current = (dest / "en" / "20.json").read_bytes()
    asked = []

    def fake_revisions(http, wiki, revids):
        asked.append((wiki, sorted(int(r) for r in revids)))
        have = {150: {"pageid": 20, "title": "Vaduz", "revid": 150, "timestamp": "2026-01-02T03:04:05Z",
                      "wikitext": "the capital of Liechtenstein"},
                260: {"pageid": 31, "title": "Namur Province", "revid": 260, "timestamp": "T", "wikitext": "z"}}
        return {int(r): have[int(r)] for r in revids if int(r) in have}

    from src import wiktionary

    entries = []
    monkeypatch.setattr(wp, "_session", lambda: None)
    monkeypatch.setattr(wp, "page_revisions", fake_revisions)
    monkeypatch.setattr(wp, "_say", lambda text: None)
    monkeypatch.setattr(wiktionary, "fetch_revisions", lambda dest, wanted, http=None, today=None: (
        entries.append(list(wanted)) or {"stored": [], "refused": [("wiki:enwiktionary:9@90", "not there")]}))

    # From the tables: every cited revision the store lacks, of a page stored at another revision or not at
    # all; a Wiktionary entry is handed to its own module.
    result = wp.fetch_revisions(dest, tables=tables, today="2026-12-09")
    assert asked == [("de", [70]), ("en", [150])] and entries == [[("enwiktionary", "9", "90")]]
    assert result["stored"] == ["wiki:en:20@150"] and result["waiting"] == 0
    assert [cite for cite, _ in result["refused"]] == ["wiki:de:7@70", "wiki:enwiktionary:9@90"]
    # The record says it was fetched by revision: its title is the page's on that day, nothing redirected to it.
    assert wp._stored(dest / "en" / "20@150.json") == {
        "wiki": "en", "title": "Vaduz", "pageid": 20, "revid": 150, "timestamp": "2026-01-02T03:04:05Z",
        "fetched": "2026-12-09", "url": "https://en.wikipedia.org/wiki/Vaduz", "redirected_from": "",
        "wikitext": "the capital of Liechtenstein", "fetched_by": "revision"}
    assert (dest / "en" / "20.json").read_bytes() == current           # the page's own file is not touched
    assert wp.stored_revision(dest, "en", 20, 150)["wikitext"] == "the capital of Liechtenstein"

    # A rerun asks only for what the wiki refused, and stores nothing.
    asked.clear()
    assert wp.fetch_revisions(dest, tables=tables)["stored"] == [] and asked == [("de", [70])]

    # Named cites: one already kept, one whose revision is another page's, one the wiki does not have.
    asked.clear()
    result = wp.fetch_revisions(dest, cites=["wiki:en:30@250", "wiki:en:30@260", "wiki:en:30@270"])
    assert asked == [("en", [260, 270])] and result["stored"] == []
    reasons = dict(result["refused"])
    assert "belongs to page 31" in reasons["wiki:en:30@260"] and "no text" in reasons["wiki:en:30@270"]
    assert not (dest / "en" / "30@260.json").exists()
    with pytest.raises(ValueError):
        wp.fetch_revisions(dest, cites=["en:30@260"])


def test_a_limited_fetch_takes_the_first_revisions_and_counts_the_rest(tmp_path, monkeypatch):
    dest, tables = _cited_world(tmp_path)
    (tables / "more.tsv").write_text("wiki:en:30@240 wiki:en:30@245\n", encoding="utf-8")
    monkeypatch.setattr(wp, "_session", lambda: None)
    monkeypatch.setattr(wp, "page_revisions", lambda http, wiki, revids: {
        int(r): {"pageid": 20 if int(r) == 150 else 30, "title": "T", "revid": int(r), "timestamp": "T",
                 "wikitext": "w"} for r in revids})
    monkeypatch.setattr(wp, "_say", lambda text: None)
    (tables / "questions.tsv").unlink()
    result = wp.fetch_revisions(dest, tables=tables, limit=2)
    assert result["stored"] == ["wiki:en:20@150", "wiki:en:30@240"] and result["waiting"] == 1


def test_revisions_are_asked_for_in_batches_one_request_at_a_time(monkeypatch):
    requests, slept = [], []

    def fake_api(http, url, params):
        requests.append((url, dict(params)))
        if "rvcontinue" in params:
            return {"query": {"pages": [{"pageid": 2, "title": "B", "revisions": [
                {"revid": 22, "timestamp": "T2", "slots": {"main": {"content": "b"}}}]}]}}
        return {"continue": {"rvcontinue": "22", "continue": "||"}, "query": {"pages": [
            {"pageid": 1, "title": "A", "revisions": [
                {"revid": 11, "timestamp": "T1", "slots": {"main": {"content": "a"}}},
                {"revid": 12, "timestamp": "T1", "slots": {"main": {"texthidden": True}}}]},
            {"pageid": 2, "title": "B", "revisions": [{"revid": 22, "slots": {"main": {}}}]}]}}

    monkeypatch.setattr(wp, "api", fake_api)
    found = wp.page_revisions(None, "en", [22, 11, 12, 11], sleep=slept.append)
    assert found == {11: {"pageid": 1, "title": "A", "revid": 11, "timestamp": "T1", "wikitext": "a"},
                     22: {"pageid": 2, "title": "B", "revid": 22, "timestamp": "T2", "wikitext": "b"}}
    assert [r[1]["revids"] for r in requests] == ["11|12|22", "11|12|22"]
    assert requests[0][0] == "https://en.wikipedia.org/w/api.php" and requests[0][1]["prop"] == "revisions"
    assert slept == [wp.REVISION_PAUSE, wp.REVISION_PAUSE]          # a pause after every request
    monkeypatch.setattr(wp, "REVISION_BATCH", 2)
    requests.clear()
    wp.page_revisions(None, "en", [1, 2, 3], sleep=slept.append)
    assert sorted({r[1]["revids"] for r in requests}) == ["1|2", "3"]


def test_status_counts_kept_revisions_apart_from_pages(tmp_path):
    dest, _ = _cited_world(tmp_path)
    got = wp.status(dest)
    assert (got["page_files"], got["kept_revisions"]) == (2, 1)
    assert got["kept_revision_bytes"] == (dest / "en" / "30@250.json").stat().st_size < got["bytes"]


def test_a_pull_that_replaces_a_region_page_keeps_the_revision_it_held(tmp_path, monkeypatch):
    # Vaduz's region page is stored at revision 150 and cited; the wiki has moved to revision 200.
    from types import SimpleNamespace

    from src import wikidata

    old = '{"title": "Vaduz", "pageid": 20, "revid": 150,\n "wikitext": "the old text"}'
    (tmp_path / "en").mkdir()
    (tmp_path / "en" / "20.json").write_bytes(old.encode("utf-8"))
    wp.write_tsv(tmp_path / wp.SITELINKS_FILE, wp.SITELINK_COLUMNS, [
        {"code": "LIE", "item": "Q1", "site": "enwiki", "wiki": "en", "title": "Vaduz"}])
    fetched = []

    def fake_contents(http, wiki, pageids):
        fetched.append((wiki, sorted(pageids)))
        return {20: {"title": "Vaduz", "revid": 200, "timestamp": "T", "wikitext": "the new text"}}

    monkeypatch.setattr(wp, "_session", lambda: None)
    monkeypatch.setattr(wp, "_say", lambda text: None)
    monkeypatch.setattr(wp, "live_codes", lambda: ["LIE"])
    monkeypatch.setattr(wp, "row_languages", lambda notes: {})
    monkeypatch.setattr(wp, "parent_cards", lambda: {})
    monkeypatch.setattr(wp, "open_wikipedias", lambda http: {"en"})
    monkeypatch.setattr(wikidata, "load_report", lambda reports: [SimpleNamespace(code="LIE", item=("Q1",), language=())])
    monkeypatch.setattr(wp, "page_info", lambda http, wiki, titles: {
        "Vaduz": {"title": "Vaduz", "pageid": 20, "lastrevid": 200, "redirected_from": ""}})
    monkeypatch.setattr(wp, "page_contents", fake_contents)

    wp.pull(tmp_path, followups=False)
    assert fetched == [("en", [20])]
    assert wp._stored(tmp_path / "en" / "20.json")["wikitext"] == "the new text"
    assert (tmp_path / "en" / "20@150.json").read_bytes() == old.encode("utf-8")      # byte for byte
    [row] = wp.read_index(tmp_path / wp.INDEX_FILE)
    assert (row.code, row.file, int(row.revid)) == ("LIE", "en/20.json", 200)          # the index names the page file
    assert wp.stored_revision(tmp_path, "en", 20, 150)["wikitext"] == "the old text"

    # A second pull downloads nothing and writes no file.
    fetched.clear()
    before = {p.name: p.read_bytes() for p in (tmp_path / "en").iterdir()}
    wp.pull(tmp_path, followups=False)
    assert fetched == [] and {p.name: p.read_bytes() for p in (tmp_path / "en").iterdir()} == before


def _provinces_world(tmp_path, monkeypatch, languages):
    """Spain, Catalonia, Aragon and a province of each, every page stored but the provinces' Catalan one."""
    from types import SimpleNamespace

    from src import wikidata

    items = {"ESP": "Q29", "ES-CT": "Q5705", "ES-AR": "Q4040", "ES-GI": "Q7194", "ES-HU": "Q55182"}
    titles = {("ESP", "en"): "Spain", ("ESP", "es"): "España", ("ESP", "ca"): "Espanya",
              ("ES-CT", "en"): "Catalonia", ("ES-CT", "es"): "Cataluña", ("ES-CT", "ca"): "Catalunya",
              ("ES-AR", "en"): "Aragon", ("ES-AR", "es"): "Aragón", ("ES-AR", "ca"): "Aragó",
              ("ES-GI", "en"): "Province of Girona", ("ES-GI", "es"): "Provincia de Gerona",
              ("ES-GI", "ca"): "Província de Girona",
              ("ES-HU", "en"): "Province of Huesca", ("ES-HU", "es"): "Provincia de Huesca",
              ("ES-HU", "ca"): "Província d'Osca"}
    pageid = {key: number for number, key in enumerate(sorted(titles), start=10)}
    by_title = {(wiki, title): pageid[(code, wiki)] for (code, wiki), title in titles.items()}
    wp.write_tsv(tmp_path / wp.SITELINKS_FILE, wp.SITELINK_COLUMNS, [
        {"code": code, "item": items[code], "site": wiki + "wiki", "wiki": wiki, "title": title}
        for (code, wiki), title in sorted(titles.items())])
    asked, fetched = [], []

    def fake_info(http, wiki, wanted):
        asked.append((wiki, sorted(wanted)))
        return {t: {"title": t, "pageid": by_title[(wiki, t)], "lastrevid": 500, "redirected_from": ""} for t in wanted}

    def fake_contents(http, wiki, pageids):
        fetched.append((wiki, sorted(pageids)))
        name = {pid: title for (w, title), pid in by_title.items() if w == wiki}
        return {pid: {"title": name[pid], "revid": 500, "timestamp": "T", "wikitext": "text"} for pid in pageids}

    monkeypatch.setattr(wp, "_session", lambda: None)
    monkeypatch.setattr(wp, "_say", lambda text: None)
    monkeypatch.setattr(wp, "live_codes", lambda: list(items))
    monkeypatch.setattr(wp, "row_languages", lambda notes: dict(languages))
    monkeypatch.setattr(wp, "parent_cards", lambda: {"ES-GI": "ES-CT", "ES-HU": "ES-AR"})
    monkeypatch.setattr(wp, "open_wikipedias", lambda http: {"en", "es", "ca"})
    monkeypatch.setattr(wikidata, "load_report", lambda reports: [
        SimpleNamespace(code=code, item=(q,), language=("Spanish",)) for code, q in items.items()])
    monkeypatch.setattr(wp, "page_info", fake_info)
    monkeypatch.setattr(wp, "page_contents", fake_contents)
    return asked, fetched, pageid


def _index_lines(tmp_path):
    lines = (tmp_path / wp.INDEX_FILE).read_bytes().splitlines(keepends=True)
    return {tuple(line.split(b"\t")[i].decode("utf-8") for i in (0, 3)): line for line in lines[1:]}


def test_a_pull_reads_a_second_level_card_in_its_first_level_cards_languages(tmp_path, monkeypatch):
    # The provinces' own cells are empty; Catalonia's names two languages, Aragon's one, Spain's one.
    languages = {"ESP": "Spanish", "ES-CT": "Catalan / Spanish", "ES-AR": "Spanish"}
    _provinces_world(tmp_path, monkeypatch, languages)
    wp.pull(tmp_path, followups=False)
    why = {key: line.rstrip(b"\r\n").split(b"\t")[8].decode("utf-8") for key, line in _index_lines(tmp_path).items()}
    assert {wiki for code, wiki in why if code == "ES-GI"} == {"en", "es", "ca"}
    assert why[("ES-GI", "ca")] == "native:Catalan=ca (parent row language)"
    assert why[("ES-GI", "es")] == "native:Spanish=es (parent row language)"
    assert {wiki for code, wiki in why if code == "ES-HU"} == {"en", "es"}          # Aragon names no second language
    assert why[("ES-HU", "es")] == "native:Spanish=es (parent row language)"
    # A first-level card is no one's part: its own cell, and Spain's card its own.
    assert why[("ES-CT", "ca")] == "native:Catalan=ca (row language)"
    assert why[("ES-AR", "es")] == "native:Spanish=es (row language)"
    assert {wiki for code, wiki in why if code == "ESP"} == {"en", "es"}
    assert not wp.read_tsv(tmp_path / wp.GAPS_FILE)


def test_a_second_level_card_whose_first_level_card_names_no_language_follows_the_country_card(tmp_path, monkeypatch):
    _provinces_world(tmp_path, monkeypatch, {"ESP": "Spanish"})
    wp.pull(tmp_path, followups=False)
    lines = _index_lines(tmp_path)
    assert {wiki for code, wiki in lines if code == "ES-GI"} == {"en", "es"}
    assert lines[("ES-GI", "es")].rstrip(b"\r\n").endswith(b"native:Spanish=es (country row language)")


def test_a_second_level_cards_own_language_decides_once_it_is_written(tmp_path, monkeypatch):
    languages = {"ESP": "Spanish", "ES-CT": "Catalan / Spanish", "ES-AR": "Spanish", "ES-GI": "Catalan"}
    _provinces_world(tmp_path, monkeypatch, languages)
    wp.pull(tmp_path, followups=False)
    lines = _index_lines(tmp_path)
    assert {wiki for code, wiki in lines if code == "ES-GI"} == {"en", "ca"}
    assert lines[("ES-GI", "ca")].rstrip(b"\r\n").endswith(b"native:Catalan=ca (row language)")


def test_a_pull_limited_to_second_level_cards_adds_their_pages_and_moves_no_other_row(tmp_path, monkeypatch):
    # First the mirror as it stood while the provinces followed Spain's card alone: no parent is known.
    languages = {"ESP": "Spanish", "ES-CT": "Catalan / Spanish", "ES-AR": "Spanish"}
    asked, fetched, pageid = _provinces_world(tmp_path, monkeypatch, languages)
    monkeypatch.setattr(wp, "parent_cards", lambda: {})
    wp.pull(tmp_path, followups=False)
    before = _index_lines(tmp_path)
    assert ("ES-GI", "ca") not in before and ("ES-CT", "ca") in before
    files = {p.relative_to(tmp_path).as_posix(): p.read_bytes() for p in tmp_path.rglob("*.json")}

    monkeypatch.setattr(wp, "parent_cards", lambda: {"ES-GI": "ES-CT", "ES-HU": "ES-AR"})
    asked.clear(), fetched.clear()
    wp.pull(tmp_path, only={"ES-GI", "ES-HU"}, followups=False)
    after = _index_lines(tmp_path)
    assert set(after) - set(before) == {("ES-GI", "ca")}
    assert fetched == [("ca", [pageid[("ES-GI", "ca")]])]                 # one page downloaded, the new one
    assert sorted(asked) == [("ca", ["Província de Girona"]),             # only the two cards are asked about
                             ("en", ["Province of Girona", "Province of Huesca"]),
                             ("es", ["Provincia de Gerona", "Provincia de Huesca"])]
    others = [key for key in before if key[0] not in ("ES-GI", "ES-HU")]
    assert others and all(after[key] == before[key] for key in others)    # byte for byte
    assert all((tmp_path / name).read_bytes() == data for name, data in files.items())


# --- the report a pull writes from -------------------------------------------------------------------------------------

# Liechtenstein and Fiji are in the store; `FJI.9_1` is a region the Wikidata pull could not answer, given as such.
_ITEMS = {"LIE": "Q347", "FJI": "Q712", "FJ-C": "Q1102"}
_UNANSWERED = "FJI.9_1"


def _stored_world(tmp_path, monkeypatch):
    """A store holding pages of three regions, a report folder beside it, and a network that answers from them."""
    from src import wikidata

    dest, reports = tmp_path / "wikipedia", tmp_path / "reports"
    (dest / "en").mkdir(parents=True)
    rows = []
    for number, (code, item) in enumerate(_ITEMS.items(), start=1):
        title = f"Page of {code}"
        (dest / "en" / f"{number}.json").write_text(
            f'{{"title": "{title}", "pageid": {number}, "revid": 100, "wikitext": "text"}}', encoding="utf-8")
        rows.append(wp.IndexRow(code=code, country=code[:3] if code == "LIE" else "FJI", item=item, wiki="en",
                                title=title, pageid=number, revid=100, file=f"en/{number}.json", why=wp.WHY_ENGLISH))
    wp.write_index(dest / wp.INDEX_FILE, rows)
    wp.write_tsv(dest / wp.SITELINKS_FILE, wp.SITELINK_COLUMNS, [
        {"code": r.code, "item": r.item, "site": "enwiki", "wiki": "en", "title": r.title} for r in rows])
    wp.write_tsv(dest / wp.GAPS_FILE, wp.GAP_COLUMNS, [
        {"code": _UNANSWERED, "country": "FJI", "item": "", "wiki": "", "reason": wp.NO_RECORD_REASON}])
    by_title = {r.title: r.pageid for r in rows}

    monkeypatch.setattr(wp, "_session", lambda: None)
    monkeypatch.setattr(wp, "_say", lambda text: None)
    monkeypatch.setattr(wp, "live_codes", lambda: [*_ITEMS, _UNANSWERED])
    monkeypatch.setattr(wp, "row_languages", lambda notes: {})
    monkeypatch.setattr(wp, "parent_cards", lambda: {})
    monkeypatch.setattr(wp, "open_wikipedias", lambda http: {"en"})
    monkeypatch.setattr(wp, "page_info", lambda http, wiki, titles: {
        t: {"title": t, "pageid": by_title[t], "lastrevid": 100, "redirected_from": ""} for t in titles})
    monkeypatch.setattr(wp, "page_contents", lambda http, wiki, pageids: pytest.fail("nothing is downloaded"))
    monkeypatch.setattr(wp, "entity_sitelinks", lambda *a, **k: pytest.fail("the sitelinks are cached"))
    return dest, reports, wikidata


def _write_report(wikidata, reports, codes):
    wikidata.write_report([wikidata.Record(code=c, external=c, item=(_ITEMS[c],)) for c in codes], reports)


def _store_bytes(dest):
    return {p.relative_to(dest).as_posix(): p.read_bytes() for p in sorted(dest.rglob("*")) if p.is_file()}


def _refuses(monkeypatch, *args):
    """Run the command with every network call failing the test; ``(exit code, what it said)``."""
    import io
    import sys

    for name in ("_session", "open_wikipedias", "page_info", "page_contents", "entity_sitelinks"):
        monkeypatch.setattr(wp, name, lambda *a, **k: pytest.fail("a refused run asks the network nothing"))
    err = io.StringIO()
    monkeypatch.setattr(sys, "stderr", err)
    return wp.main(list(args)), err.getvalue()


def test_a_pull_with_no_report_refuses_and_leaves_the_store_as_it_was(tmp_path, monkeypatch):
    dest, reports, _ = _stored_world(tmp_path, monkeypatch)
    before = _store_bytes(dest)
    for only in (["--only", "FJI"], []):
        code, said = _refuses(monkeypatch, "--dest", str(dest), "--reports", str(reports), "--pull", *only)
        assert code != 0 and "wikidata.json is missing or holds no record" in said
        assert _store_bytes(dest) == before                                   # index, sitelinks, gaps: byte for byte
    assert not (dest / wp.LANGUAGES_FILE).exists()


def test_a_report_that_holds_no_record_is_refused_like_a_missing_one(tmp_path, monkeypatch):
    dest, reports, wikidata = _stored_world(tmp_path, monkeypatch)
    _write_report(wikidata, reports, [])
    before = _store_bytes(dest)
    code, said = _refuses(monkeypatch, "--dest", str(dest), "--reports", str(reports), "--pull", "--only", "FJI")
    assert code != 0 and "holds no record" in said and _store_bytes(dest) == before


def test_a_pull_of_regions_the_report_lacks_refuses_and_names_them(tmp_path, monkeypatch):
    dest, reports, wikidata = _stored_world(tmp_path, monkeypatch)
    _write_report(wikidata, reports, ["LIE"])                    # a report from before Fiji's cards
    before = _store_bytes(dest)
    code, said = _refuses(monkeypatch, "--dest", str(dest), "--reports", str(reports), "--pull", "--only", "FJI")
    assert code != 0 and "has no record for 2 of the regions asked for: FJI FJ-C;" in said
    assert _UNANSWERED not in said                               # the store already gives it as unanswered
    assert _store_bytes(dest) == before
    with pytest.raises(wikidata.ReportMissing):                  # and the function itself, for any other caller
        wp.pull(dest, only={"FJ-C"}, reports_dir=reports, followups=False)
    assert _store_bytes(dest) == before


def test_a_pull_whose_report_holds_the_regions_rewrites_only_theirs(tmp_path, monkeypatch):
    dest, reports, wikidata = _stored_world(tmp_path, monkeypatch)
    _write_report(wikidata, reports, list(_ITEMS))
    before = _store_bytes(dest)
    assert wp.main(["--dest", str(dest), "--reports", str(reports), "--pull", "--only", "FJI", "--no-followups"]) == 0
    assert {(r.code, r.revid) for r in wp.read_index(dest / wp.INDEX_FILE)} == {(c, 100) for c in _ITEMS}
    assert {r["code"] for r in wp.read_tsv(dest / wp.SITELINKS_FILE)} == set(_ITEMS)
    assert [(g["code"], g["reason"]) for g in wp.read_tsv(dest / wp.GAPS_FILE)] == [(_UNANSWERED, wp.NO_RECORD_REASON)]
    assert all(_store_bytes(dest)[name] == data for name, data in before.items() if name.endswith(".json"))


def test_a_region_named_unanswered_is_stored_as_a_no_record_gap(tmp_path, monkeypatch):
    # A new card whose unit has no item: the refreshed report holds no record for it, which a narrowed pull cannot
    # tell from a stale report unless the caller names it.
    dest, reports, wikidata = _stored_world(tmp_path, monkeypatch)
    _write_report(wikidata, reports, ["LIE", "FJI"])
    before = _store_bytes(dest)
    with pytest.raises(wikidata.ReportMissing):
        wp.pull(dest, only={"FJI"}, reports_dir=reports, followups=False)
    assert _store_bytes(dest) == before
    with pytest.raises(ValueError, match="holds a record for: FJI"):     # never a region the report answers
        wp.pull(dest, only={"FJI"}, reports_dir=reports, followups=False, unanswered={"FJI", "FJ-C"})
    assert _store_bytes(dest) == before
    assert wp.pull(dest, only={"FJI"}, reports_dir=reports, followups=False, unanswered={"FJ-C"}) == 0
    assert sorted((g["code"], g["reason"]) for g in wp.read_tsv(dest / wp.GAPS_FILE)) == [
        ("FJ-C", wp.NO_RECORD_REASON), (_UNANSWERED, wp.NO_RECORD_REASON)]
    assert {r.code for r in wp.read_index(dest / wp.INDEX_FILE)} == {"LIE", "FJI"}


def test_a_whole_pull_from_a_report_that_lost_stored_regions_refuses_and_names_them(tmp_path, monkeypatch):
    dest, reports, wikidata = _stored_world(tmp_path, monkeypatch)
    _write_report(wikidata, reports, ["LIE"])
    before = _store_bytes(dest)
    code, said = _refuses(monkeypatch, "--dest", str(dest), "--reports", str(reports), "--pull")
    assert code != 0 and "no record for 2 of the regions asked for: FJI FJ-C;" in said
    assert _store_bytes(dest) == before


def test_regions_the_report_gives_as_unanswered_need_not_be_named(tmp_path, monkeypatch):
    dest, reports, wikidata = _stored_world(tmp_path, monkeypatch)
    wikidata.write_report([wikidata.Record(code=c, external=c, item=(_ITEMS[c],)) for c in ("LIE", "FJI")], reports,
                          unanswered={"FJ-C"})
    assert wp.pull(dest, only={"FJI"}, reports_dir=reports, followups=False) == 0
    assert {r.code for r in wp.read_index(dest / wp.INDEX_FILE)} == {"LIE", "FJI"}


def test_the_pull_reads_the_report_from_the_configured_reports_folder(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from src import config

    seen = []
    monkeypatch.setattr(wp, "pull", lambda dest, **kw: seen.append(kw["reports_dir"]))
    monkeypatch.setattr(wp, "status", lambda dest: {})
    run_config = tmp_path / "run.toml"
    run_config.write_text("", encoding="utf-8")
    monkeypatch.setattr(config.RunConfig, "load", classmethod(
        lambda cls, path: SimpleNamespace(reports_dir=tmp_path / "configured") if path == run_config else None))
    assert wp.main(["--dest", str(tmp_path / "w"), "--pull", "--config", str(run_config)]) == 0
    assert wp.main(["--dest", str(tmp_path / "w"), "--pull", "--reports", str(tmp_path / "named")]) == 0
    assert seen == [tmp_path / "configured", tmp_path / "named"]
    with pytest.raises(SystemExit):                              # a named config that is not there is an error
        wp.main(["--dest", str(tmp_path / "w"), "--pull", "--config", str(tmp_path / "absent.toml")])


def test_a_kept_copy_that_cannot_be_read_is_made_again(tmp_path):
    (tmp_path / "en").mkdir()
    (tmp_path / "en" / "20.json").write_text('{"revid": 150, "wikitext": "the old text"}', encoding="utf-8")
    (tmp_path / "en" / "20@150.json").write_text('{"revid": 150, "wiki', encoding="utf-8")        # cut short
    wp._store_page(tmp_path, "en", 20, {"title": "Vaduz", "revid": 200, "timestamp": "T", "wikitext": "new"}, "", "D")
    assert wp.stored_revision(tmp_path, "en", 20, 150)["wikitext"] == "the old text"


def test_an_answer_without_the_text_is_no_page(monkeypatch):
    """A revision whose text is hidden or was left out comes back with no content: stored as an empty page it would
    replace the text held for the very revision a cite names. An empty page has content, the empty string."""
    monkeypatch.setattr(wp.time, "sleep", lambda s: None)
    monkeypatch.setattr(wp, "api", lambda http, url, params: {"query": {"pages": [
        {"pageid": 1, "title": "A", "revisions": [{"revid": 11, "slots": {"main": {"texthidden": True}}}]},
        {"pageid": 2, "title": "B", "revisions": [{"revid": 22, "slots": {"main": {"content": ""}}}]}]}})
    assert wp.page_contents(None, "en", [1, 2]) == {2: {"title": "B", "revid": 22, "timestamp": "", "wikitext": ""}}


# --- the cites of the pictures' tables ----------------------------------------------------


def test_the_cites_of_the_pictures_tables_are_checked_and_fetched_with_the_tables(tmp_path, monkeypatch):
    """A picture's attribution row cites the revision whose infobox named the file."""
    from src import datasets, snapshot

    dest, tables = _cited_world(tmp_path)
    (tables / "questions.tsv").unlink()
    media = tmp_path / "media"
    (media / "commons").mkdir(parents=True)
    (media / "commons" / "sources.tsv").write_text(
        "file\tnote\nLI-01-e1.png\tan infobox names it (wiki:en:30@260, Namur)\n"
        "LI-02-e1.png\tanother (wiki:en:20@150, Vaduz)\n", encoding="utf-8")
    (media / "commons" / "notes.txt").write_text("wiki:en:99@99", encoding="utf-8")       # no attribution table
    monkeypatch.setenv(datasets.TABLES_ENV, str(tables))
    monkeypatch.setenv(datasets.MEDIA_ENV, str(media))

    rows = {(r["pageid"], r["revid"]): r for r in wp.cite_report(dest)}
    assert {k: r["state"] for k, r in rows.items()} == {
        ("20", "150"): "missing", ("20", "200"): "stored", ("30", "250"): "kept", ("30", "260"): "missing"}
    assert rows[("20", "150")]["tables"] == "data/commons/sources.tsv:1 regions.tsv:2"
    assert rows[("30", "260")]["tables"] == "data/commons/sources.tsv:1"
    checked = snapshot.cite_check(mirror_root=dest, web_root=tmp_path, data_root=tmp_path, compilers=[],
                                  geonames_dump=tmp_path / "none.txt")
    assert {r["cite"]: r["state"] for r in checked if r["kind"] == "wiki"}["wiki:en:30@260"] == "missing"
    # Tables named are read alone, and a machine with no pictures has only the tables.
    assert ("30", "260") not in {(r["pageid"], r["revid"]) for r in wp.cite_report(dest, tables)}
    monkeypatch.setenv(datasets.MEDIA_ENV, str(tmp_path / "none"))
    assert ("30", "260") not in {(r["pageid"], r["revid"]) for r in wp.cite_report(dest)}

    monkeypatch.setenv(datasets.MEDIA_ENV, str(media))
    monkeypatch.setattr(wp, "_say", lambda text: None)
    monkeypatch.setattr(wp, "page_revisions", lambda http, wiki, revids: {int(r): {
        "pageid": 20 if int(r) == 150 else 30, "title": "T", "revid": int(r), "timestamp": "T", "wikitext": "w"}
        for r in revids})
    assert wp.fetch_revisions(dest, http=object())["stored"] == ["wiki:en:20@150", "wiki:en:30@260"]


# --- pages a `#why` names by address alone --------------------------------------------------


def _linked_world(tmp_path):
    dest, tables = tmp_path / "wikipedia", tmp_path / "tables"
    (dest / "en").mkdir(parents=True)
    (tables / "mirrors").mkdir(parents=True)
    (dest / "en" / "20.json").write_text('{"title": "Vaduz", "pageid": 20, "revid": 200, "wikitext": "x"}',
                                         encoding="utf-8")
    wp.write_index(dest / wp.INDEX_FILE, [wp.IndexRow(
        code="LIE", country="LIE", item="Q1", wiki="en", title="Vaduz", pageid=20, revid=200, file="en/20.json",
        why="english")])
    w = "https://en.wikipedia.org/wiki"
    (tables / "regions.tsv").write_text(
        "code\tnote\t#why\n"
        f"LI-01\t{w}/Not_a_reason\tcapitalEng: {w}/Vaduz ;; category: {w}/Triesen_(town)#History, {w}/Old_Vaduz\n"
        f"LI-02\t\tcapitalEng: ({w}/Triesen_(town)) and https://de.wikipedia.org/wiki/Gonzen.\n"
        f"LI-03\t\tplaceIPA: https://en.wiktionary.org/wiki/Triesen, {w[:-4]}w/index.php?oldid=7 "
        "https://example.org/wiki/Elsewhere wiki:en:77@770\n", encoding="utf-8")
    (tables / "mirrors" / "index.tsv").write_text(f"code\t#why\nX\ta: {w}/A_mirrors_row\n", encoding="utf-8")
    return dest, tables


def test_the_linked_pages_not_stored_are_listed(tmp_path):
    dest, tables = _linked_world(tmp_path)
    rows = wp.linked_pages(dest, tables)
    assert [(r["wiki"], r["title"], r["links"], r["scope"], r["tables"]) for r in rows] == [
        ("de", "Gonzen", 1, "LI-02", "regions.tsv"),
        ("en", "Old Vaduz", 1, "LI-01", "regions.tsv"),
        ("en", "Triesen (town)", 2, "LI-01 LI-02", "regions.tsv"),
        ("enwiktionary", "Triesen", 1, "LI-03", "regions.tsv")]
    assert rows[2]["url"] == "https://en.wikipedia.org/wiki/Triesen_(town)"


def _wiki_answers(monkeypatch):
    """Old Vaduz redirects to the page stored; Triesen (town) is a page of its own; Gonzen is none."""
    from src import snapshot

    asked = []

    def info(http, wiki, titles):
        asked.extend((wiki, t) for t in titles)
        known = {"Old Vaduz": {"title": "Vaduz", "pageid": 20, "lastrevid": 210, "redirected_from": "Old Vaduz"},
                 "Triesen (town)": {"title": "Triesen", "pageid": 40, "lastrevid": 400,
                                    "redirected_from": "Triesen (town)"}}
        return {t: known.get(t, {"missing": True, "title": t}) for t in titles}

    monkeypatch.setattr(wp, "_session", lambda: object())
    monkeypatch.setattr(wp, "page_info", info)
    monkeypatch.setattr(wp, "page_contents", lambda http, wiki, ids: {40: {
        "title": "Triesen", "revid": 400, "timestamp": "T", "wikitext": "a town"}} if list(ids) == [40] else {})
    monkeypatch.setattr(wp, "_say", lambda text: None)
    snapshot.mirror.catalogue.cache_clear()
    return asked


def test_the_linked_pages_are_stored_and_then_no_longer_listed(tmp_path, monkeypatch):
    dest, tables = _linked_world(tmp_path)
    asked = _wiki_answers(monkeypatch)
    before = (dest / "en" / "20.json").read_bytes()
    got = wp.store_linked(wp.linked_pages(dest, tables), dest)
    assert asked == [("de", "Gonzen"), ("en", "Old Vaduz"), ("en", "Triesen (town)")]     # no Wiktionary entry
    assert got["stored"] == ["wiki:en:40@400"] and got["held"] == ["wiki:en:20@200"]
    assert [url for url, _ in got["refused"]] == ["https://de.wikipedia.org/wiki/Gonzen",
                                                  "https://en.wiktionary.org/wiki/Triesen"]
    assert (dest / "en" / "20.json").read_bytes() == before          # a page held is not fetched again
    assert wp._stored(dest / "en" / "40.json")["wikitext"] == "a town"
    # Both are found by the title the link gives: the redirect to a page already held has a row of its own.
    from src.snapshot import READER_INDEX
    rows = wp.read_tsv(dest / READER_INDEX)
    assert [(r["title"], r["pageid"], r["revid"], r["redirected_from"], r["scope"], r["file"]) for r in rows] == [
        ("Old Vaduz", "20", "200", "", "LI-01", ""),
        ("Triesen", "40", "400", "Triesen (town)", "LI-01 LI-02", "en/40.json")]
    assert rows[0]["why"] == "redirects to Vaduz; named by its address in regions.tsv"
    assert [r["title"] for r in wp.linked_pages(dest, tables)] == ["Gonzen", "Triesen"]
    # Asked again, the redirect gets no second row.
    from src import snapshot
    snapshot.store_wikipedia("en", "Old Vaduz", None, "LI-01", "", root=dest, http=object())
    assert len(wp.read_tsv(dest / READER_INDEX)) == 2


def test_the_linked_command_is_a_dry_run_unless_applied(tmp_path, monkeypatch, capsys):
    from src import datasets

    dest, tables = _linked_world(tmp_path)
    monkeypatch.setenv(datasets.TABLES_ENV, str(tables))
    asked = _wiki_answers(monkeypatch)
    said = []
    monkeypatch.setattr(wp, "_say", said.append)
    before = sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*"))
    assert wp.main(["--dest", str(dest), "--linked"]) == 0
    assert asked == [] and sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*")) == before
    assert any("https://en.wikipedia.org/wiki/Triesen_(town)" in line for line in said)
    # Only the pages named, and only so many.
    assert wp.main(["--dest", str(dest), "--linked", "https://en.wikipedia.org/wiki/Triesen_(town)", "--apply"]) == 0
    assert asked == [("en", "Triesen (town)")]
    asked.clear()
    assert wp.main(["--dest", str(dest), "--linked", "--limit", "1", "--apply"]) == 0
    assert asked == [("de", "Gonzen")]
    # An address no reason names, or whose page is held, is refused before anything is asked for.
    asked.clear()
    with pytest.raises(SystemExit):
        wp.main(["--dest", str(dest), "--linked", "https://en.wikipedia.org/wiki/Vaduz", "--apply"])
    with pytest.raises(SystemExit):
        wp.main(["--dest", str(dest), "--apply"])
    assert asked == []


def test_the_command_line_names_a_new_card_wikidata_did_not_answer(tmp_path, monkeypatch):
    got = {}
    monkeypatch.setattr(wp, "pull", lambda dest, **kw: got.update(kw) or 0)
    args = ["--pull", "--no-followups", "--only", "CN-4331", "CN-4404", "--dest", str(tmp_path), "--reports", str(tmp_path)]
    assert wp.main(args + ["--unanswered", "CN-4331"]) == 0
    assert got["only"] == {"CN-4331", "CN-4404"} and got["unanswered"] == {"CN-4331"} and got["followups"] is False
    assert wp.main(args) == 0 and got["unanswered"] == set()
