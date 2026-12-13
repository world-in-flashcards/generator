"""The stored Wikipedia mirror as reading tools: each guard here is a defect that cost a session."""

import json

import pytest

from src import mirror


@pytest.fixture
def root(tmp_path):
    """A mirror of four pages. `index.tsv`'s columns are deliberately NOT in the real file's
    order, so a reader that indexes by position rather than by header fails here."""
    (tmp_path / "en").mkdir()

    def page(pageid, title, wikitext):
        (tmp_path / "en" / f"{pageid}.json").write_text(
            json.dumps({"title": title, "pageid": int(pageid), "wikitext": wikitext}),
            encoding="utf-8")

    page("11", "Lower River Division",
         "{{Infobox settlement|name={{lang|en|Lower River}}|x={{nested|{{deep}}}}}}\n"
         "[[File:Map.png|thumb|left|a map caption that is not prose at all]]\n"
         "The '''Lower River Division''' is one of the [[Divisions of the Gambia|divisions]] of "
         "[[The Gambia]], and its capital is Mansa Konko.<ref>{{cite web|title=x}}</ref> It lies "
         "on the south bank of the river and is the smallest of the five.\n\nA second paragraph "
         "about the division, which mentions the word region once.")
    page("22", "Regions of the Gambia",
         "The '''regions of the Gambia''' are the first-level administrative divisions of the "
         "country, formerly called divisions until a reform renamed them, and there are five of "
         "them plus the capital city.")
    page("33", "Banjul", "Banjul is the capital city of The Gambia and a unit of its own here.")
    (tmp_path / "index.tsv").write_text(
        "file\ttitle\twiki\tcode\tpageid\tcountry\trevid\titem\twhy\n"
        "en/11.json\tLower River Division\ten\tGM-L\t11\tGMB\t111\tQ1\tenglish\n"
        "en/33.json\tBanjul\ten\tGM-B\t33\tGMB\t333\tQ2\tenglish\n", encoding="utf-8")
    (tmp_path / "followup_index.tsv").write_text(
        "scope\tkind\twiki\ttitle\tpageid\trevid\tfile\twhy\tstatus\n"
        # the redirect row comes FIRST, so a first-row-wins catalogue shows the wrong title
        "GM-L GM-B\tsubdivision-list\ten\tDivisions of the Gambia\t22\t222\ten/22.json\t"
        "linked from en:The Gambia; redirects to `Regions of the Gambia`\tstored\n"
        "GM-L\tsubdivision-list\ten\tRegions of the Gambia\t22\t222\ten/22.json\t"
        "linked from en:The Gambia\tstored\n", encoding="utf-8")
    mirror.catalogue.cache_clear()
    yield tmp_path
    mirror.catalogue.cache_clear()


def test_columns_are_read_from_the_header_so_every_unit_article_is_readable(root):
    # The defect: the `file` column hardcoded by position made every UNIT article unreadable
    # while every list article worked - which looked like a patchy mirror, not a bug.
    for title in ("Lower River Division", "Banjul", "Regions of the Gambia"):
        assert "error" not in mirror.read_article(title=title, root=root), title


def test_a_read_cites_the_exact_revision(root):
    got = mirror.read_article(pageid="11", root=root)
    assert got["cite"] == "wiki:en:11@111"
    assert got["title"] == "Lower River Division"


def test_a_followups_country_comes_from_the_register_not_the_codes_prefix(root):
    # `GM-L`'s prefix is `GM-`; the country is GMB. Slicing the scope put The Gambia's list
    # articles under a country that does not exist and hid them from the reader.
    titles = {p["title"] for p in mirror.list_country_pages("GMB", root=root)["pages"]}
    assert "Regions of the Gambia" in titles
    assert {"Lower River Division", "Banjul"} <= titles


def test_a_redirect_and_its_target_are_one_page_under_the_targets_title(root):
    pages, by_country = mirror.catalogue(root)
    assert pages[("en", "22")]["title"] == "Regions of the Gambia"
    assert by_country["GMB"].count(("en", "22")) == 1          # not listed twice
    assert mirror.search_mirror("Divisions of the Gambia", root=root)["found"] == 0


def test_find_returns_the_passage_around_a_word_and_says_when_it_is_absent(root):
    near = mirror.read_article(pageid="11", find="capital", root=root)["text"]
    assert "Mansa Konko" in near
    absent = mirror.read_article(pageid="11", find="oblast", root=root)["text"]
    assert "does not occur" in absent


def test_a_missing_page_is_an_error_that_says_what_to_do_next(root):
    got = mirror.read_article(title="Kerman Province", root=root)
    assert "error" in got and "search_mirror" in got["error"]


def test_the_lead_is_the_first_prose_paragraph_not_a_caption_or_an_infobox(root):
    lead = mirror.article_lead("11", root=root)
    assert lead.startswith("The Lower River Division is one of the divisions of The Gambia")
    assert "thumb" not in lead and "Infobox" not in lead and "cite web" not in lead
    assert "second paragraph" not in lead


def test_clean_wikitext_strips_nested_templates_refs_and_file_links():
    text = mirror.clean_wikitext(
        "a {{outer|{{middle|{{inner}}}}}} b<ref name=x>{{cite}}</ref> [[File:X.svg|thumb|cap]] "
        "[[Target|shown]] '''bold'''")
    assert "{{" not in text and "ref" not in text and "thumb" not in text
    assert "shown" in text and "Target" not in text and "bold" in text and "'''" not in text


def test_serve_passes_only_the_schemas_arguments(root, tmp_path_factory):
    # A model must not be able to point the reader at another directory.
    elsewhere = tmp_path_factory.mktemp("elsewhere")
    got = mirror.serve("read_article", {"pageid": "11", "root": str(elsewhere)}, root=root)
    assert got["cite"] == "wiki:en:11@111"
    assert "error" in mirror.serve("delete_everything", {}, root=root)


def test_the_tool_schema_names_exactly_the_tools_serve_runs():
    assert {t["function"]["name"] for t in mirror.TOOLS} == set(mirror._DISPATCH) == set(mirror._ALLOWED)
