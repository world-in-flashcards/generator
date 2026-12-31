"""The `#why` column: one explanation per field, retrievable.

The format exists to be read back years later, so the tests that matter are the ones about
what a cell may contain - prose with colons, semicolons and URLs in it - rather than the
happy path.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src import attribution, notedata
from src.config import DEFAULT_NOTES_FILE
from src import datasets


def test_one_entry_per_field():
    got = attribution.parse("placeEng: because ;; status: and also")
    assert got == {"placeEng": "because", "status": "and also"}


def test_several_fields_may_share_one_explanation():
    # Not a shorthand: one import wrote eight cells of a row for one reason, and repeating
    # the sentence eight times would treble the size of the file for no added fact.
    got = attribution.parse("placeEng, placeOri , capitalEng: one import")
    assert got == {f: "one import" for f in ("placeEng", "placeOri", "capitalEng")}


def test_prose_may_contain_a_colon_a_semicolon_and_a_url():
    # `;;` is the separator precisely because a single `;` is ordinary prose and already
    # appears in this file's own review notes - "typo; capitalOri already correct".
    text = "corrected 2026-09-08: typo; see https://en.wikipedia.org/wiki/Kingston, checked"
    got = attribution.parse(f"capitalEng: {text}")
    assert got["capitalEng"] == text
    assert attribution.sources(text) == ["https://en.wikipedia.org/wiki/Kingston"]


def test_a_url_is_pulled_back_out_without_its_trailing_punctuation():
    # A bracket pair is part of the URL (36 regions.tsv URLs end in one, `..._(Bahamas)`); a bracket
    # or full stop the prose put round it is not.
    assert attribution.sources("see https://example.org/a_(b) and https://example.org/c.") == [
        "https://example.org/a_(b)", "https://example.org/c"]
    assert attribution.sources("(https://en.wikipedia.org/wiki/Georgia_(country)), then") == [
        "https://en.wikipedia.org/wiki/Georgia_(country)"]
    assert attribution.sources("(see https://example.org/a); https://example.org/p?q=(2).") == [
        "https://example.org/a", "https://example.org/p?q=(2)"]
    # An opening bracket the URL never closes stays with it.
    assert attribution.sources("https://example.org/a_(b c") == ["https://example.org/a_(b"]
    assert attribution.sources("nothing here") == []


def test_a_url_is_read_whole_through_its_commas_semicolons_and_brackets():
    # A page title may hold a comma, `Aberdeen,_Hong_Kong`; cut at it, the link names another page.
    assert attribution.sources("(see https://en.wikipedia.org/wiki/Aberdeen,_Hong_Kong).") == [
        "https://en.wikipedia.org/wiki/Aberdeen,_Hong_Kong"]
    assert attribution.sources("https://en.wikipedia.org/wiki/Hamilton,_Bermuda: the capital") == [
        "https://en.wikipedia.org/wiki/Hamilton,_Bermuda"]
    assert attribution.sources("cited (https://en.wikipedia.org/wiki/Dog_Island,_Anguilla), then") == [
        "https://en.wikipedia.org/wiki/Dog_Island,_Anguilla"]
    assert attribution.sources("https://commons.wikimedia.org/wiki/File:Savoie_(73),_logo.svg;") == [
        "https://commons.wikimedia.org/wiki/File:Savoie_(73),_logo.svg"]
    assert attribution.sources("https://heraldry-wiki.com/wiki/Hamilton_(city,_Bermuda):") == [
        "https://heraldry-wiki.com/wiki/Hamilton_(city,_Bermuda)"]
    assert attribution.sources("https://x.example/uri?urn:decreto:2026-08-04;183, and") == [
        "https://x.example/uri?urn:decreto:2026-08-04;183"]
    assert attribution.sources("https://x.example/umwm,a,748469,uchwala.html,") == [
        "https://x.example/umwm,a,748469,uchwala.html"]
    # A closing bracket with no opening one is the URL's where the URL goes on after it.
    assert attribution.sources("https://www.fotw.info/flags/cr).html: the flag") == [
        "https://www.fotw.info/flags/cr).html"]
    # An apostrophe inside a title stays; a quote, backtick or colon after the URL does not.
    assert attribution.sources("(https://en.wikipedia.org/wiki/Talo'fo'fo,_Guam) `On") == [
        "https://en.wikipedia.org/wiki/Talo'fo'fo,_Guam"]
    assert attribution.sources("'From http://a.example/index.html:' and \"http://b.example/c.html\"") == [
        "http://a.example/index.html", "http://b.example/c.html"]
    assert attribution.sources("|url=https://www.logainm.ie/en/1165378/`; then") == [
        "https://www.logainm.ie/en/1165378/"]


def test_a_url_ends_at_the_bar_of_a_quoted_template():
    quoted = 'the article writes "{{cite web|url=https://dcvb.iec.cat/results.asp?word=Lleida|title=Lleida}}"'
    assert attribution.sources(quoted) == ["https://dcvb.iec.cat/results.asp?word=Lleida"]


def test_a_url_ends_at_the_entry_separator():
    assert attribution.sources("https://example.org/a;;b") == ["https://example.org/a"]
    assert attribution.sources("https://example.org/a.;;b") == ["https://example.org/a"]
    got = attribution.parse("placeEng: https://en.wikipedia.org/wiki/Sal,_Cape_Verde;; capitalEng: x")
    assert attribution.sources(got["placeEng"]) == ["https://en.wikipedia.org/wiki/Sal,_Cape_Verde"]


def test_a_long_run_of_punctuation_does_not_stall_the_pattern():
    import time

    start = time.perf_counter()
    assert attribution.sources("https://example.org/" + ",." * 20000 + " x") == ["https://example.org/"]
    assert attribution.sources("https://example.org/" + "(" * 2000 + " x") == ["https://example.org/"]
    assert time.perf_counter() - start < 2


def test_the_row_marker_attributes_everything_with_nothing_of_its_own():
    data = notedata.NoteData(
        rows={"XXX": {"placeEng": "A", "capitalEng": "B"}},
        reasons={"XXX": {"*": "the whole region is disputed", "placeEng": "specific"}},
    )
    assert data.why("XXX", "placeEng") == "specific"
    assert data.why("XXX", "capitalEng") == "the whole region is disputed"
    assert data.why("XXX", "note") == "the whole region is disputed"
    assert data.why("YYY", "placeEng") == ""


def test_an_unknown_field_name_is_refused_rather_than_attributing_nothing():
    with pytest.raises(attribution.AttributionError):
        attribution.parse("plaecEng: typo", notedata.ATTRIBUTABLE)
    # A generated field has no hand-entered value to explain.
    with pytest.raises(attribution.AttributionError):
        attribution.parse("admin: no", notedata.ATTRIBUTABLE)
    # `category` is an adjudicated field (ruled 2026-09-18 by Jens Nordmark (@nordmarj)): its value is
    # weighed and written down, so its reasons belong in `#why` like any other.
    assert attribution.parse("category: weighed", notedata.ATTRIBUTABLE) == {"category": "weighed"}


def test_two_reasons_for_one_field_is_a_problem_not_a_silent_overwrite():
    # One of them is stale and picking either is guessing.
    with pytest.raises(attribution.AttributionError):
        attribution.parse("placeEng: one ;; placeEng: two")


def test_an_entry_with_no_explanation_is_refused():
    assert attribution.check("placeEng:")
    assert attribution.check("just some prose with no field")
    assert attribution.check("") == []


def test_format_round_trips_and_groups():
    entries = {"placeEng": "same", "placeOri": "same", "status": "other"}
    text = attribution.format(entries)
    assert text.count(attribution.SEPARATOR) == 1      # grouped, not repeated
    assert attribution.parse(text) == entries


def test_format_of_nothing_is_an_empty_cell():
    assert attribution.format({}) == ""
    assert attribution.parse("") == {}


# --- against the committed file ----------------------------------------------


def test_every_filled_cell_in_the_master_file_has_a_reason():
    """The property the column is for, checked against the real file rather than a fixture.

    A value whose basis nobody wrote down cannot be checked later without redoing the
    research, and this is the assertion that keeps that from creeping back.
    """
    import pycountry

    alpha2 = {c.alpha_2: c.alpha_3 for c in pycountry.countries}
    data = notedata.load(datasets.resolve(DEFAULT_NOTES_FILE), alpha2)
    missing = sorted(
        (code, name) for code, values in data.rows.items()
        for name in values if not data.why(code, name)
    )
    assert not missing, f"{len(missing)} filled cells with no attribution, e.g. {missing[:5]}"


def test_an_import_adds_its_reason_without_erasing_one_already_there(tmp_path):
    """What every `--fill-*` does at its write site: merge, never replace. Run on a scratch master file
    through the `capitalCoord` fill, the one whose inputs are tables alone (its decided points).

    An import that clobbered the cell would erase a reason somebody typed for a different
    field, which is the one way this column could make the file worse than no column.
    """
    from src import capitalpick, cli
    from src.config import RunConfig

    typed = "placeEng: corrected by hand 2026-09-08; the dataset is stale"
    notes = tmp_path / "regions.tsv"
    notes.write_text(f"code\tplaceEng\tcapitalEng\tcapitalCoord\t#why\n"
                     f"FIN\tFinland\tHelsinki\t\t{typed}\n", encoding="utf-8-sig")
    capitalpick.table_path(notes).write_text(
        "\t".join(capitalpick.COLUMNS) + "\n"
        + "\t".join(["FIN", "Helsinki", "60.169520", "24.935450", "geonames", "geonames:658225", "point", ""])
        + "\n", encoding="utf-8")
    cfg = RunConfig(notes_file=notes, status_file=tmp_path / "status.toml")
    assert cli._fill_capital_coord(cfg, apply=True) == 0

    header, rows = notedata.read_table(notes)
    row = dict(zip(header, rows[0]))
    assert row["capitalCoord"] == "60.169520, 24.935450"
    merged = attribution.parse(row["#why"], notedata.ATTRIBUTABLE)
    assert merged["placeEng"] == "corrected by hand 2026-09-08; the dataset is stale"
    assert "geonames:658225" in merged["capitalCoord"]


def test_every_status_origin_has_a_sentence_to_record():
    """A branch added to the rule cannot ship without an explanation of itself."""
    from src import status

    assert sorted(status.WHY) == sorted(status.ORIGINS)
    assert all(status.WHY[o] for o in status.ORIGINS)
