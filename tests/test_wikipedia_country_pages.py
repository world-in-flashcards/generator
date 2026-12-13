"""The country-level pages of the Wikipedia mirror (2026-09-26): which title is a country's
ISO 3166-2 entry, its languages article, its subdivision flag gallery. Offline: every verdict is a
pure function of the facts the API returned, and these are those facts as fixtures."""

from __future__ import annotations

import json

import pytest

from src import mirror
from src import wikipedia as wp


def facts(title, redirected_from="", disambiguation=False, item="Q1", pageid=1, revid=10):
    return {"title": title, "pageid": pageid, "lastrevid": revid, "redirected_from": redirected_from,
            "disambiguation": disambiguation, "item": item}


MISSING = {"missing": True, "title": "x"}


# --- names ---------------------------------------------------------------------------------


def test_a_country_goes_by_its_title_less_the_article_the_prefix_and_the_disambiguator():
    assert wp.place_names("The Gambia") == {"The Gambia", "Gambia"}
    assert "Netherlands" in wp.place_names("Kingdom of the Netherlands")
    assert wp.place_names("Georgia (country)") == {"Georgia"}


def test_a_hyphen_joins_words_so_a_region_named_for_its_country_is_not_the_country():
    assert wp.names_place("List of flags of Île-de-France", {"France"}) == ""
    assert wp.names_place("Languages of Guinea-Bissau", {"Guinea"}) == ""
    assert wp.names_place("Flags of the regions of France", {"France"}) == "France"


def test_an_alias_that_is_a_tier_word_or_too_short_is_not_searched_for():
    # Wikidata gives the United States the alias `the States`: searched for, it finds the
    # country in `Flags of German states`.
    usable = wp.usable_names({"the States", "the U.S.", "US", "United States"})
    assert "States" not in usable and "the States" not in usable and "US" not in usable
    assert {"U.S.", "United States"} <= usable


def test_the_countrys_own_name_is_not_read_as_a_tier():
    assert wp.SUBDIVISION_TIER.search(wp.without_names("Armorial of the United States", {"United States"})) is None


def test_a_see_template_is_a_link_too():
    text = "{{Main|Languages of India|Indian English}} and {{see also|Demographics of India}} {{Main|label=x}}"
    assert wp.see_links(text) == ["Languages of India", "Indian English", "Demographics of India"]


# --- ISO 3166-2 ----------------------------------------------------------------------------

ENTRIES = {"ISO 3166-2:RU", "ISO 3166-2:CI"}


def test_the_iso_entry_is_the_alpha2_title_where_wikidata_files_it_as_one():
    title, why = wp.iso_verdict("RUS", "RU", facts("ISO 3166-2:RU"), ENTRIES)
    assert title == "ISO 3166-2:RU" and "RU" in why


def test_a_unit_iso_does_not_code_has_no_entry_and_says_so():
    title, why = wp.iso_verdict("KOS", "", None, ENTRIES)
    assert title is None and "no ISO 3166-1 alpha-2" in why


@pytest.mark.parametrize("got,expect", [
    (MISSING, "is not a page"),
    (facts("ISO 3166-2", redirected_from="ISO 3166-2:XX"), "redirects to"),
    (facts("ISO 3166-2:XX", disambiguation=True), "disambiguation"),
    (facts("ISO 3166-2:XX"), "not an ISO 3166-2 entry"),        # an article Wikidata does not file as one
])
def test_an_iso_title_that_is_not_an_entry_is_a_gap(got, expect):
    title, why = wp.iso_verdict("XXX", "XX", got, ENTRIES)
    assert title is None and expect in why


# --- languages -----------------------------------------------------------------------------


def country(iso3, title, item="Q1", names=(), demonyms=()):
    return wp.Country(iso3, item, title, f"en/{iso3}.json", names=set(names), demonyms=set(demonyms))


@pytest.mark.parametrize("title,names,named", [
    ("Languages of the Gambia", {"The Gambia"}, True),
    ("Languages of South Sudan", {"Sudan"}, False),              # a substring is not the place
    ("Languages of Equatorial Guinea", {"Guinea"}, False),
    ("Languages of Ireland", {"Republic of Ireland", "Ireland"}, True),
    ("Languages of Asia", {"American Samoa"}, False),
])
def test_a_languages_title_is_a_countrys_only_where_its_place_is_exactly_a_name(title, names, named):
    assert wp.is_named(wp.languages_place(title), names) is named


def test_a_territorys_languages_article_is_found_through_its_sovereigns_article():
    pool = wp.languages_pool({"DNK": ("Denmark", ["Languages of Denmark", "Languages of Greenland", "Danish"])},
                             [("Languages of India", "Q135595")])
    grl = country("GRL", "Greenland")
    assert wp.languages_candidates(grl, pool) == {"Languages of Greenland": ["linked from en:Denmark"]}
    ind = country("IND", "India")
    assert wp.languages_candidates(ind, pool) == {"Languages of India": ["sitelink of Q135595 (P31 Q55958305)"]}


def test_a_languages_redirect_to_the_country_or_its_demographics_is_a_gap():
    vnm = country("VNM", "Vietnam")
    title, why = wp.languages_verdict(vnm, "Languages of Vietnam", facts("Vietnam", "Languages of Vietnam"))
    assert title is None and "redirects to `Vietnam`" in why
    cze = country("CZE", "Czech Republic")
    title, why = wp.languages_verdict(cze, "Languages of the Czech Republic",
                                      facts("Demographics of the Czech Republic", "Languages of the Czech Republic"))
    assert title is None and "not a languages article" in why


def test_a_languages_redirect_to_another_place_is_a_gap_and_to_the_same_place_is_followed():
    slb = country("SLB", "Solomon Islands")
    title, why = wp.languages_verdict(slb, "Languages of Solomon Islands",
                                      facts("Languages of the Solomon Islands archipelago", "Languages of Solomon Islands"))
    assert title is None and "another place" in why
    irl = country("IRL", "Republic of Ireland")
    title, _ = wp.languages_verdict(irl, "Languages of the Republic of Ireland",
                                    facts("Languages of Ireland", "Languages of the Republic of Ireland"))
    assert title == "Languages of Ireland"


def test_a_languages_disambiguation_page_is_a_gap():
    geo = country("GEO", "Georgia (country)")
    title, why = wp.languages_verdict(geo, "Languages of Georgia", facts("Languages of Georgia", disambiguation=True))
    assert title is None and "disambiguation" in why


# --- flag galleries ------------------------------------------------------------------------

PHL = dict(iso3="PHL", title="Philippines", names={"Republic of the Philippines"}, demonyms={"Philippine", "Filipino"})


def verdict(title, lead="", heads=(), got=None, c=None):
    c = c or country(**PHL)
    return wp.gallery_verdict(c, title, got or facts(title), lead, list(heads))


@pytest.mark.parametrize("title,names", [
    ("List of Philippine provincial flags", "Philippine"),       # the demonym before what it shows
    ("Flags of the provinces of the Philippines", "Philippines"),
])
def test_a_gallery_title_naming_the_country_and_a_tier_is_accepted(title, names):
    got, why = verdict(title)
    assert got == title and "title names subdivisions" in why and names in why


def test_a_demonym_not_before_what_the_page_shows_does_not_name_the_country():
    c = country("GBR", "United Kingdom", demonyms={"British"})
    assert wp.country_in_title(c, "Flags of British India") == ""
    assert wp.country_in_title(c, "List of British flags") == "British"


def test_a_gallery_is_accepted_on_its_lead_or_failing_that_a_heading_and_says_which():
    got, why = verdict("List of Philippine flags", lead="This is a list of flags of the provinces.")
    assert got and "its lead names subdivisions (`provinces`)" in why
    got, why = verdict("List of Philippine flags", lead="A list of flags.", heads=["National", "Provincial flags"])
    assert got and "section heading" in why and "neither title nor lead" in why


def test_a_heading_about_something_else_does_not_qualify_a_gallery():
    got, why = verdict("List of Philippine flags", lead="A list of flags.",
                       heads=["Military district flags", "Provinces of the old dynasty"])
    assert got is None and "neither its title, its lead nor a heading" in why


@pytest.mark.parametrize("title,expect", [
    ("Flags of the Philippine Armed Forces", "armed forces"),
    ("Armorial of Philippine nobility", "nobility"),
    ("Flags of the Philippines (1898-1946)", "names a year"),
    ("Flags of Asia", "does not name"),
])
def test_a_flag_page_about_something_else_is_a_gap(title, expect):
    got, why = verdict(title, lead="The provinces.")
    assert got is None and expect in why


def test_a_redirect_to_one_flags_article_is_not_a_gallery_but_to_a_gallery_is_followed():
    got, why = verdict("Flags of the Philippines", got=facts("Flag of the Philippines", "Flags of the Philippines"))
    assert got is None and "one picture's article" in why
    got, why = verdict("Philippine provincial flags",
                       got=facts("List of Philippine provincial flags", "Philippine provincial flags"))
    assert got == "List of Philippine provincial flags" and "reached through" in why


def test_a_gallery_candidate_that_is_no_article_is_a_gap():
    assert verdict("Flags of the Philippine provinces", got=MISSING)[0] is None
    got, why = verdict("Philippine flags", got=facts("Philippine flags", disambiguation=True))
    assert got is None and "disambiguation" in why


def test_only_plural_flag_and_arms_titles_are_gallery_candidates():
    got = wp.gallery_candidates({"Flag of Russia": ["linked from en:Russia"],
                                 "Flags of the federal subjects of Russia": ["linked from en:Russia"],
                                 "Category:Flags of Russia": ["linked from en:Russia"]},
                                [("Armorial of Russia", "Q9", "Q14659")])
    assert set(got) == {"Flags of the federal subjects of Russia", "Armorial of Russia"}


# --- the files -----------------------------------------------------------------------------


def test_a_rewritten_followups_file_keeps_the_country_kinds(tmp_path):
    wp.write_tsv(tmp_path / wp.FOLLOWUPS_FILE, wp.FOLLOWUP_COLUMNS, [
        {"scope": "RUS", "kind": "iso3166-2", "wiki": "en", "title": "ISO 3166-2:RU", "exists": "yes", "why": "w"},
        {"scope": "RUS", "kind": "capital", "wiki": "en", "title": "Moscow", "exists": "yes", "why": "old"}])
    rows = wp.keep_country_rows(tmp_path, [{"scope": "FRA", "kind": "capital", "wiki": "en", "title": "Paris",
                                            "exists": "yes", "why": "new"}])
    assert {r["title"] for r in rows} == {"Paris", "ISO 3166-2:RU"}


def test_replacing_one_kinds_rows_leaves_the_others():
    rows = [{"kind": "languages", "scope": "A", "wiki": "en", "title": "x"},
            {"kind": "iso3166-2", "scope": "A", "wiki": "en", "title": "old"}]
    out = wp.replace_kind_rows(rows, "iso3166-2", [{"kind": "iso3166-2", "scope": "B", "wiki": "en", "title": "new"}])
    assert [r["title"] for r in out] == ["new", "x"]


@pytest.fixture
def root(tmp_path):
    (tmp_path / "en").mkdir()
    for pid, title in ((5, "ISO 3166-2:GM"), (6, "Table of administrative divisions by country")):
        (tmp_path / "en" / f"{pid}.json").write_text(json.dumps(
            {"title": title, "pageid": pid, "revid": pid * 10, "wikitext": f"'''{title}''' is a page " * 20}),
            encoding="utf-8")
    wp.write_tsv(tmp_path / wp.FOLLOWUP_INDEX_FILE, wp.FOLLOWUP_INDEX_COLUMNS, [
        {"scope": "GMB", "kind": "iso3166-2", "wiki": "en", "title": "ISO 3166-2:GM", "pageid": "5",
         "revid": "50", "file": "en/5.json", "why": "entry", "status": "stored"},
        {"scope": "*", "kind": "reference", "wiki": "en", "title": "Table of administrative divisions by country",
         "pageid": "6", "revid": "60", "file": "en/6.json", "why": "global", "status": "stored"}])
    mirror.catalogue.cache_clear()
    yield tmp_path
    mirror.catalogue.cache_clear()


def test_the_reading_tools_find_a_country_page_under_its_country_and_a_global_page_under_star(root):
    got = mirror.list_country_pages("GMB", root=root)
    assert [p["title"] for p in got["pages"]] == ["ISO 3166-2:GM"]
    assert [p["title"] for p in got["global"]] == ["Table of administrative divisions by country"]
    star = mirror.list_country_pages("*", root=root)
    assert [p["kind"] for p in star["pages"]] == ["reference"] and "global" not in star
    assert mirror.read_article(title="ISO 3166-2:GM", root=root)["cite"] == "wiki:en:5@50"
    assert mirror.search_mirror("administrative divisions", root=root)["found"] == 1
