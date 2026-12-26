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


def test_a_self_closing_ref_is_not_read_as_an_open_one():
    # The defect: `<ref name="x" />` matched as an opening tag, so everything up to the next
    # `</ref>` went with it - in the stored currency articles, whole Etymology sections. The
    # shape here is theirs: a named ref reused in the lead, then a section, then a full ref.
    text = mirror.clean_wikitext(
        'The som is the currency of the country.<ref name="ISO61"/> It is divided into 100 tyiyn.\n\n'
        '==Etymology==\nThe word som means "pure" in several Turkic languages.<ref>{{cite web|x}}</ref>\n'
        'A later sentence.<ref name=short/> And one more.<ref name="b" >{{cite|y}}</ref> End.')
    assert "divided into 100 tyiyn" in text
    assert "==Etymology==" in text and 'means "pure"' in text
    assert "A later sentence." in text and "And one more." in text and "End." in text
    assert "ref" not in text and "cite" not in text


@pytest.mark.parametrize("wikitext, kept, gone", [
    # a slash inside an attribute does not make a tag self-closing
    ('a<ref name="x/y">{{cite|z}}</ref> b', ["a", "b"], ["cite", "x/y", "ref"]),
    # `<references/>` and a block of list-defined refs, the block taken whole
    ("prose\n==Notes==\n<references />\nafter", ["prose", "==Notes==", "after"], ["references"]),
    ('prose<ref name=a/>\n<references>\n<ref name="a">{{cite|n}}</ref>\n</references>\nafter',
     ["prose", "after"], ["references", "cite", "ref"]),
    # a ref inside a comment goes with the comment; a comment inside a ref with the ref
    ("a <!-- <ref>hidden</ref> --> b<ref>c <!-- note --></ref> d", ["a", "b", "d"], ["hidden", "note", "ref"]),
    # a comment holding a lone self-closing ref, then prose and a real ref
    ("a <!-- <ref name=q/> --> b <ref>{{cite}}</ref> c", ["a", "b", "c"], ["ref", "cite"]),
    # a tag name in another case is the same tag
    ("a<REF NAME=x/> b <Ref>{{cite}}</Ref> c", ["a", "b", "c"], ["REF", "Ref", "cite"]),
    # an opening ref never closed: the tag alone goes
    ('a<ref name="lost"> b c', ["a", "b c"], ["lost"]),
    # a nowiki span is literal: a ref written inside one is not a real ref
    ("write <nowiki><ref></nowiki> for a note; then prose<ref>{{cite}}</ref> ends",
     ["<nowiki><ref></nowiki> for a note; then prose", "ends"], ["cite"]),
])
def test_refs_comments_references_and_nowiki_are_each_taken_as_whole_tags(wikitext, kept, gone):
    text = mirror.clean_wikitext(wikitext)
    for piece in kept:
        assert piece in text, (piece, text)
    for piece in gone:
        assert piece not in text.replace("<nowiki><ref></nowiki>", ""), (piece, text)


def test_a_page_with_no_self_closing_ref_cleans_as_before():
    # The fix moves only what the old cleaner lost: plain refs, comments and templates as before.
    text = ("{{Infobox|a={{b}}}}\nThe '''X''' is a place.<ref>{{cite|1}}</ref> <!-- c -->It has "
            "[[Y|a river]].<ref name=n>z</ref>\n\n\n\n==History==\nText.")
    # the old cleaner's output for this text, byte for byte
    assert mirror.clean_wikitext(text) == " \nThe X is a place.   It has a river. \n\n==History==\nText."


# The three stored currency articles the defect was found in (2026-12-17): each lost its Etymology
# section, and with it the sentence its `currency_origin.tsv` row quotes.
CURRENCY_PAGES = [("1227470", "1382576354", "Kyrgyz som", 'means "pure"'),
                  ("636476", "1390972734", "Moldovan leu", 'means "lion"'),
                  ("57196", "1388962801", "Malawian kwacha", 'meaning "it has dawned"')]


def _stored(pageid, revid):
    from src import datasets
    base = datasets.path("wikipedia") / "en"
    for path in (base / f"{pageid}@{revid}.json", base / f"{pageid}.json"):
        if path.exists():
            stored = json.loads(path.read_text(encoding="utf-8"))
            if str(stored.get("revid")) == revid:
                return stored
    return None


@pytest.mark.parametrize("pageid, revid, title, phrase", CURRENCY_PAGES)
def test_the_stored_currency_articles_keep_their_etymology(pageid, revid, title, phrase):
    stored = _stored(pageid, revid)
    if stored is None:
        pytest.skip("the Wikipedia mirror is not on this disk (data/ is not committed)")
    assert stored["title"] == title
    text = mirror.clean_wikitext(stored["wikitext"])
    assert "Etymology" in text
    assert phrase in " ".join(text.split())
    assert "<ref" not in text.lower() and "</ref" not in text.lower()


def test_serve_passes_only_the_schemas_arguments(root, tmp_path_factory):
    # A model must not be able to point the reader at another directory.
    elsewhere = tmp_path_factory.mktemp("elsewhere")
    got = mirror.serve("read_article", {"pageid": "11", "root": str(elsewhere)}, root=root)
    assert got["cite"] == "wiki:en:11@111"
    assert "error" in mirror.serve("delete_everything", {}, root=root)


def test_the_tool_schema_names_exactly_the_tools_serve_runs():
    assert {t["function"]["name"] for t in mirror.TOOLS} == set(mirror._DISPATCH) == set(mirror._ALLOWED)


def test_a_read_cites_the_revision_it_read_where_a_later_fetch_moved_the_page(root):
    """An index row keeps the revision its own fetch stored; another fetch of the same page moves the file and not the
    row. The text read is the file's, so the cite is too."""
    stored = json.loads((root / "en" / "11.json").read_text(encoding="utf-8"))
    (root / "en" / "11.json").write_text(json.dumps({**stored, "revid": 150}), encoding="utf-8")
    assert mirror.catalogue(root)[0][("en", "11")]["revid"] == "111"
    assert mirror.read_article(pageid="11", root=root)["cite"] == "wiki:en:11@150"
    assert mirror.cite(mirror.catalogue(root)[0][("en", "33")], root) == "wiki:en:33@333"     # the file names none

    from src import readingbatch, snapshot

    [region] = [p for p in readingbatch._pages(mirror.catalogue(root), "GM-L", root) if p["kind"] == "region"]
    assert region["cite"] == "wiki:en:11@150"
    (root / "en" / "22.json").write_text(json.dumps({"revid": 250, "wikitext": "x"}), encoding="utf-8")
    [listed] = readingbatch._country_pages(mirror.catalogue(root), "GMB", root=root)
    assert listed["cite"] == "wiki:en:22@250"
    held = snapshot.store_wikipedia("en", "", 11, "", "", root=root, http=object())
    assert held["cite"] == "wiki:en:11@150" and not held["stored"]
