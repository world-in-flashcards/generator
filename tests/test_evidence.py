"""What a `#why` cites: the item, the join, the raw value - and nothing a cell may not hold."""

from __future__ import annotations

from src import attribution, crosswalk, evidence, native, wikidata


def rec(code, external, items=("Q165352",)):
    return wikidata.Record(code=code, external=external, item=tuple(items))


def test_a_citation_is_a_bare_url_the_attribution_parser_finds():
    text = evidence.wikidata(rec("TUR.1_1", "TR-01", ("Q83078",)))
    assert attribution.sources(text) == ["https://www.wikidata.org/wiki/Q83078"]
    assert "P300 `TR-01`" in text and "geometry crosswalk" in text


def test_a_country_is_joined_on_its_alpha_3_and_not_through_the_crosswalk():
    text = evidence.wikidata(rec("EST", "EST", ("Q191",)))
    assert "P298 `EST`" in text and "crosswalk" not in text


def test_a_corrected_join_key_says_what_it_was_and_links_nothing_private():
    # Kerman reached Q165352 through IR-08, which Natural Earth wrote as IR-15. `#why` states the
    # content and its justification (ruled 2026-11-17 by Jens Nordmark (@nordmarj)): the correction
    # is named by the table that holds it, never by a link into the private generator repo.
    text = evidence.wikidata(rec("IRN.13_1", "IR-08"), corrected_from="IR-15")
    assert "Natural Earth's `IR-15`" in text and evidence.CODE_REPAIRS in text
    assert not any("github.com" in url for url in attribution.sources(text))
    assert "#14" not in text and "nordmarj" not in text


def test_corrections_come_from_the_crosswalk_matches_that_changed():
    kept = crosswalk.Match("IRN.9_1", "IRN", "Golestan", "province", "IR-27", "Golestan",
                           "Golestan", crosswalk.MATCHED, 1, 1, "IR-27")
    moved = crosswalk.Match("IRN.13_1", "IRN", "Kerman", "province", "IR-08", "Kerman",
                            "Kerman", crosswalk.MATCHED, 1, 1, "IR-15")
    assert evidence.corrections([kept, moved]) == {"IRN.13_1": "IR-15"}


def test_a_value_cannot_break_the_cell_format():
    # A `;;` would start a new field entry; a backtick would close the quote early.
    quoted = evidence.quoted("a;;b\tc`d\ne")
    assert ";;" not in quoted and "\t" not in quoted and "\n" not in quoted
    assert quoted.count("`") == 2


def test_evidence_goes_before_the_filled_by_clause_and_says_it_was_added_later():
    entry = "from Wikidata P1705 ...; filled by `geo-deck --fill-native` 2026-09-13; nobody has checked it"
    got = evidence.add(entry, "P1705 `Adana ili` (tr)", "2026-09-14")
    assert got.index("Adana ili") < got.index("filled by")
    assert "source added 2026-09-14, the value re-derived from it" in got and "geo-deck" not in got.split("filled")[0]
    assert got.endswith("nobody has checked it")
    # today's fill sentence, "filled by rule <date>", is found the same way
    got = evidence.add("from Wikidata P1705 ...; filled by rule 2026-11-17; nobody has checked it",
                       "P1705 `Adana ili` (tr)", "2026-11-18")
    assert got == ("from Wikidata P1705 ...; P1705 `Adana ili` (tr); source added 2026-11-18, the value re-derived "
                   "from it; filled by rule 2026-11-17; nobody has checked it")


def test_the_whole_cell_still_parses_after_evidence_is_added():
    cell = "status: rule; filled by `geo-deck --fill-status` 2026-09-10; nobody has checked it"
    entries = attribution.parse(cell, {"status"})
    entries["status"] = evidence.add(entries["status"],
                                     evidence.wikidata(rec("IRN.13_1", "IR-08"), "IR-15"),
                                     "2026-09-14")
    again = attribution.parse(attribution.format(entries), {"status"})
    assert again == entries


def test_a_native_citation_records_the_raw_value_and_what_was_dropped():
    found = [{"value": "Adana ili", "lang": "tr", "label": "Adana ili", "item": "Q83078"}]
    text = native.cite(found, "Adana")
    assert "P1705 `Adana ili` (tr)" in text
    assert "type word dropped: `Adana ili` -> `Adana`" in text
    assert "dropped" not in native.cite(found, "Adana ili")
