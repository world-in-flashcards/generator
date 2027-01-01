"""Applying a reading's rulings: what is refused, what each ruling becomes, and what is written.

Each test builds a small mirror and master file in a temporary directory and goes through the
real readers - `mirror.catalogue`, `notedata.read_table`, `questions.load` - because the defects
this module exists to prevent are defects of reading the wrong row, the wrong revision or the
wrong column, which a mocked reader cannot have.
"""
from __future__ import annotations

import csv
import dataclasses
import io
import json
import os
import re
from pathlib import Path

import pytest

from src import attribution, notedata, questions, reading

TODAY = "2026-09-25"
HEADER = list(notedata.COLUMNS) + list(notedata.EXTRA_COLUMNS)
COLS = ("code", "field", "ruling", "value", "cite", "quote", "note", "reader")

# Two stored pages. The Finnish one carries a pronunciation template, so a render has a quote to
# point at; the English one has an infobox, which the cleaned prose loses and the raw text keeps.
PAGES = {
    ("en", "10", "500"): ("Uusimaa", "{{Infobox region|seat = [[Helsinki]]}}\n"
                                     "'''Uusimaa''' is a region of Finland. Its seat is [[Helsinki]]."),
    ("fi", "20", "600"): ("Uusimaa", "'''Uusimaa''' {{IPA|fi|ˈuːsimɑː}} on Suomen maakunta."),
}
EN, FI = "wiki:en:10@500", "wiki:fi:20@600"


def _tsv(path: Path, header, rows) -> Path:
    with io.open(path, "w", encoding="utf-8-sig", newline="") as handle:
        w = csv.writer(handle, delimiter="\t", lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)
    return path


@pytest.fixture
def world(tmp_path: Path):
    root = tmp_path / "wikipedia"
    index = []
    for (wiki, pageid, revid), (title, text) in PAGES.items():
        (root / wiki).mkdir(parents=True, exist_ok=True)
        (root / wiki / f"{pageid}.json").write_text(json.dumps(
            {"wiki": wiki, "title": title, "pageid": pageid, "revid": revid, "wikitext": text}),
            encoding="utf-8")
        index.append(["FI-18", wiki, title, pageid, revid, f"{wiki}/{pageid}.json", "region"])
    _tsv(root / "index.tsv", ["code", "wiki", "title", "pageid", "revid", "file", "kind"], index)

    def row(code, **values):
        out = [""] * len(HEADER)
        out[0] = code
        for name, value in values.items():
            out[HEADER.index("#why" if name == "why" else name)] = value
        return out

    notes = _tsv(tmp_path / "regions.tsv", HEADER, [
        row("FI-18", placeEng="Uusimaa", capitalEng="Espoo",
            why="placeEng: imported 2026-09-05 from geosiwk, unverified ;; "
                "capitalEng: imported 2026-09-05 from geosiwk, unverified"),
        row("FIN", placeEng="Finland", capitalEng="Helsinki",
            why="placeEng: the English Wikipedia title ;; "
                "capitalEng: ruled 2026-09-18 by Jens Nordmark (@nordmarj): the seat"),
    ])
    return {"root": root, "notes": notes, "tmp": tmp_path}


def _rulings(world, *rows) -> list[reading.Ruling]:
    path = _tsv(world["tmp"] / "rulings.tsv", COLS, [list(r) + [""] * (8 - len(r)) for r in rows])
    got, problems = reading.load(path)
    assert not problems, problems
    return got


def _plan(world, rulings, existing=(), **kw):
    header, rows = notedata.read_table(world["notes"])
    pages, missing = reading.pages_for(rulings, world["root"])
    assert not missing, missing
    return reading.plan(rulings, header, rows, list(existing), pages, TODAY, **kw), header, rows


# ---------------------------------------------------------------------------- refused

def test_every_problem_in_the_shape_of_a_file_is_reported_at_once(world):
    path = _tsv(world["tmp"] / "bad.tsv", COLS, [
        ["FI-18", "map", "value", "x", EN, "q"],             # a generated field
        ["FI-18", "placeEng", "guess", "x", EN, "q"],        # not a ruling
        ["FI-18", "placeOri", "value", "x", "en:10", "q"],   # not a cite
        ["FI-18", "capitalOri", "value", "x", EN, ""],       # a value with no quote
        ["FI-18", "status", "value", "x", EN, "q"],          # a level-1 status
        ["FI-18", "placeIPA", "render", "[x]", FI, "{{IPA|fi|ˈuːsimɑː}}"],  # render value with no {}
    ])
    got, problems = reading.load(path)
    assert not got
    text = " | ".join(problems)
    for expected in ("'map' is not a field", "ruling 'guess'", "is neither wiki:<wiki>",
                     "no quote", "level-1 status is composed", "render value must be empty"):
        assert expected in text, expected


def test_a_page_named_with_no_revision_in_a_note_or_a_value_is_refused(world):
    path = _tsv(world["tmp"] / "bad.tsv", COLS, [
        ["FI-18", "capitalEng", "value", "Helsinki", EN, "Its seat is [[Helsinki]]",
         "the town's own article (wiki:en:10) says the same, as does wiki:fi:20, and again wiki:en:10"],
        ["FI-18", "placeEng", "research", "see wiki:en:10", "", "", "why"],
    ])
    got, problems = reading.load(path)
    assert not got
    assert [p.split(": ", 1)[1].split(" - ")[0] for p in problems if "no revision" in p] == [
        "`note` names wiki:en:10 with no revision", "`note` names wiki:fi:20 with no revision",
        "`value` names wiki:en:10 with no revision"]
    # the same page named with the revision read is a cite like any other, wherever it stands
    ok = _rulings(world, ["FI-18", "capitalEng", "value", "Helsinki", EN, "Its seat is [[Helsinki]]",
                          f"the town's own article ({EN}) says the same; wiki:fi:20@7 too"])
    assert ok[0].note.startswith("the town's own article")


def test_a_cite_of_another_revision_is_refused(world):
    rulings = _rulings(world, ["FI-18", "capitalEng", "value", "Helsinki", "wiki:en:10@499",
                               "Its seat is [[Helsinki]]"])
    _, problems = reading.pages_for(rulings, world["root"])
    assert problems and "cites revision 499, the mirror holds 500" in problems[0]


def test_a_cite_of_a_revision_kept_for_a_page_no_index_names_is_read(world):
    (world["root"] / "en" / "77@5.json").write_text(json.dumps(
        {"wiki": "en", "title": "Turku", "pageid": 77, "revid": 5, "wikitext": "Turku is a city"}), encoding="utf-8")
    rulings = _rulings(world, ["FI-18", "capitalEng", "value", "Turku", "wiki:en:77@5", "Turku is a city"])
    pages, problems = reading.pages_for(rulings, world["root"])
    assert not problems and pages["wiki:en:77@5"].title == "Turku"
    rulings = _rulings(world, ["FI-18", "capitalEng", "value", "Turku", "wiki:en:77@6", "Turku is a city"])
    assert reading.pages_for(rulings, world["root"])[1] == [f"{rulings[0].where}: wiki:en:77@6 is not in the mirror"]


def test_a_cite_of_a_kept_revision_reads_that_revisions_text(world):
    # The page was stored again after it was read; the revision the cite names is kept beside it.
    (world["root"] / "en" / "10@499.json").write_text(json.dumps(
        {"wiki": "en", "title": "Uusimaa", "pageid": 10, "revid": 499, "wikitext": "Its old seat is [[Turku]]"}),
        encoding="utf-8")
    cite = "wiki:en:10@499"
    rulings = _rulings(world, ["FI-18", "capitalEng", "value", "Turku", cite, "Its old seat is [[Turku]]"])
    pages, problems = reading.pages_for(rulings, world["root"])
    assert not problems
    assert (pages[cite].revid, pages[cite].wikitext) == ("499", "Its old seat is [[Turku]]")


def test_a_quote_that_is_not_on_the_cited_page_is_refused(world):
    rulings = _rulings(world, ["FI-18", "capitalEng", "value", "Helsinki", EN,
                               "The regional capital is Helsinki"])
    pages, _ = reading.pages_for(rulings, world["root"])
    problems = reading.verify(rulings, pages, {"FI-18"})
    assert problems and "the quote is not in" in problems[0]


def test_a_quote_may_be_raw_wikitext_or_the_cleaned_prose_a_reader_is_shown(world):
    rulings = _rulings(world,
                       ["FI-18", "capitalEng", "value", "Helsinki", EN, "Its seat is Helsinki."],
                       ["FI-18", "capitalOri", "value", "Helsinki", EN, "seat = [[Helsinki]]"])
    pages, _ = reading.pages_for(rulings, world["root"])
    assert reading.verify(rulings, pages, {"FI-18"}) == []


def test_a_quote_may_be_the_wiki_pages_own_title(world):
    # The title rule quotes the article's title, which the revision stores beside its text.
    import dataclasses
    rulings = _rulings(world, ["FI-18", "placeEng", "value", "Uusimaa Region", EN, "Uusimaa Region"])
    pages, _ = reading.pages_for(rulings, world["root"])
    assert reading.verify(rulings, pages, {"FI-18"}) and "the quote is not in" in reading.verify(
        rulings, pages, {"FI-18"})[0]
    pages = {c: dataclasses.replace(p, title="Uusimaa Region") for c, p in pages.items()}
    assert reading.verify(rulings, pages, {"FI-18"}) == []


def test_two_rulings_on_one_cell_and_an_unknown_code_are_refused(world):
    rulings = _rulings(world,
                       ["FI-18", "capitalEng", "value", "Helsinki", EN, "Its seat is Helsinki."],
                       ["FI-18", "capitalEng", "value", "Espoo", EN, "Its seat is Helsinki."],
                       ["FI-99", "capitalEng", "value", "Helsinki", EN, "Its seat is Helsinki."])
    pages, _ = reading.pages_for(rulings, world["root"])
    text = " | ".join(reading.verify(rulings, pages, {"FI-18", "FIN"}))
    assert "a second ruling on FI-18 capitalEng" in text
    assert "FI-99 has no row in the master file" in text


# ---------------------------------------------------------------------------- what each becomes

def test_what_a_ruling_is_decided_by_the_cell_never_by_the_reader(world):
    """A reader that says `fill` about a filled cell is working from stale data - it was shown the
    cell, and the cell has moved since - so the cell decides, and the disagreement is counted."""
    p, _, _ = _plan(world, _rulings(
        world,
        ["FI-18", "placeOri", "value", "Uusimaa", FI, "'''Uusimaa'''"],
        ["FI-18", "placeEng", "fill", "Uusimaa", EN, "'''Uusimaa''' is a region"],
        ["FI-18", "capitalEng", "fill", "Helsinki", EN, "Its seat is [[Helsinki]]"]))
    kinds = {c.field: (c.kind, c.claimed) for c in p.changes}
    assert kinds["placeOri"] == (reading.FILL, "")
    assert kinds["placeEng"] == (reading.AGREE, "fill")
    assert kinds["capitalEng"] == (reading.CORRECT, "fill")


def test_a_correction_keeps_the_value_it_replaced_and_the_earlier_reason(world):
    p, _, _ = _plan(world, _rulings(world, ["FI-18", "capitalEng", "value", "Helsinki", EN,
                                            "Its seat is [[Helsinki]]", "", "sonnet, batch 01"]))
    c = p.changes[0]
    assert (c.kind, c.old, c.new) == (reading.CORRECT, "Espoo", "Helsinki")
    assert "replaced `Espoo`" in c.why and EN in c.why and "read by hand, by an agent" in c.why
    assert "sonnet" not in c.why and "batch" not in c.why          # an agent's model and batch are dropped
    assert c.why.endswith("The earlier reason: imported 2026-09-05 from geosiwk, unverified")


def test_a_cell_a_person_ruled_on_is_never_overwritten_and_becomes_a_question(world):
    p, _, _ = _plan(world, _rulings(world, ["FIN", "capitalEng", "value", "Espoo", EN,
                                            "Its seat is [[Helsinki]]"]))
    assert [c.kind for c in p.changes] == [reading.REFUSED]
    q = next(q for q in p.questions if q.key == ("FIN", "capitalEng"))
    assert "records a person's ruling" in q.question and q.candidates == ("Espoo",)


def test_no_corrections_turns_every_contradiction_into_a_question(world):
    p, _, _ = _plan(world, _rulings(world, ["FI-18", "capitalEng", "value", "Helsinki", EN,
                                            "Its seat is [[Helsinki]]"]), corrections=False)
    assert [c.kind for c in p.changes] == [reading.REFUSED]
    assert any("corrections were not allowed" in q.question for q in p.questions)


def test_agreement_leaves_the_value_and_adds_the_citation_to_its_reason(world):
    p, _, _ = _plan(world, _rulings(world, ["FI-18", "placeEng", "value", "Uusimaa", EN,
                                            "'''Uusimaa''' is a region"]))
    c = p.changes[0]
    assert c.kind == reading.AGREE and c.new == c.old == "Uusimaa"
    assert c.why.startswith("imported 2026-09-05 from geosiwk, unverified; confirmed 2026-09-25")


def test_a_rendered_template_is_written_into_its_label(world):
    p, _, _ = _plan(world, _rulings(world, ["FI-18", "placeIPA", "render", "Finnish : {}", FI,
                                            "{{IPA|fi|ˈuːsimɑː}}"]),
                    render_with=lambda template, wiki: "[ˈuːsimɑː]")
    c = p.changes[0]
    assert (c.kind, c.new) == (reading.FILL, "Finnish : [ˈuːsimɑː]")
    assert "rendered 2026-09-25 through the fi.wikipedia.org parser as `[ˈuːsimɑː]`" in c.why


def test_a_template_that_will_not_render_becomes_a_question_not_a_value(world):
    def broken(template, wiki):
        raise reading.RenderError("no transcription")
    p, _, _ = _plan(world, _rulings(world, ["FI-18", "placeIPA", "render", "", FI,
                                            "{{IPA|fi|ˈuːsimɑː}}"]), render_with=broken)
    assert not p.changes
    assert any("could not be rendered" in q.question for q in p.questions)


def test_none_found_records_where_nobody_need_look_again(world):
    p, _, _ = _plan(world, _rulings(world, ["FI-18", "capitalIPA", "none-found", "", EN]))
    c = p.changes[0]
    assert c.kind == reading.NONE_FOUND and c.new == ""
    assert c.why.startswith(f"none-found 2026-09-25: {EN} (Uusimaa) holds nothing for it")
    assert re.search(r"holds nothing for it.*; recorded \d{4}-\d\d-\d\d, read by hand, by an agent$", c.why)


def test_the_render_transcription_is_what_a_reader_sees_less_the_audio_link(monkeypatch):
    class Response:
        def json(self):
            return {"parse": {"text": '<span class="IPA">Finnish: <a>[ˈuːsimɑː]</a></span> '
                                      '<span class="audio">ⓘ</span>'}}
    monkeypatch.setattr("src.commons._get", lambda *a, **k: Response())
    assert reading.render("{{IPA|fi|ˈuːsimɑː}}", "fi") == "[ˈuːsimɑː]"


def test_an_ipac_en_transcription_renders_whole_though_each_phoneme_has_its_own_span(monkeypatch):
    # Read tag by tag, every {{IPAc-en}} would be refused: a space per tag reads
    # `/ æ ŋ ˈ ɡ ... /`. The template's own word space must survive.
    markup = ('<span class="rt-commentedText nowrap"><span class="IPA"><a href="/wiki/H:IPA">/'
              '<span style="border-bottom:1px dotted"><span title="/æ/: \'a\' in \'bad\'">æ</span>'
              '<span title="/ŋ/">ŋ</span><span title="/ˈ/">ˈ</span><span title="/ɡ/">ɡ</span>'
              '<span title="/w/">w</span><span title="/ɪ/">ɪ</span><span title="/l/">l</span>'
              '<span title="/ə/">ə</span></span><span class="wrap"> </span>'
              '<span style="border-bottom:1px dotted"><span title="/ə/">ə</span></span>/</a></span></span>')

    class Response:
        def json(self):
            return {"parse": {"text": markup}}
    monkeypatch.setattr("src.commons._get", lambda *a, **k: Response())
    assert reading.render("{{IPAc-en|æ|ŋ|ˈ|ɡ|w|ɪ|l|ə|_|ə}}", "en") == "/æŋˈɡwɪlə ə/"


# ---------------------------------------------------------------------------- questions

def test_a_value_written_resolves_an_open_question_and_leaves_a_settled_one(world):
    existing = [
        questions.Question("FI-18", "capitalEng", "ours disagrees with every source",
                           source="capitals", opened="2026-09-14"),
        questions.Question("FI-18", "placeOri", "no native name", source="crosscheck",
                           opened="2026-09-14", verdict=questions.DEFERRED),
    ]
    p, _, _ = _plan(world, _rulings(
        world,
        ["FI-18", "capitalEng", "value", "Helsinki", EN, "Its seat is [[Helsinki]]"],
        ["FI-18", "placeOri", "value", "Uusimaa", FI, "'''Uusimaa'''"]), existing)
    by = {q.key: q for q in p.questions}
    assert by[("FI-18", "capitalEng")].verdict == questions.RESOLVED
    assert "resolved 2026-09-25" in by[("FI-18", "capitalEng")].note
    assert by[("FI-18", "placeOri")] == existing[1]


def _decided(note="ruled 2026-09-20 by Jens Nordmark (@nordmarj) on wiki:en:10@400"):
    return questions.Question("FI-18", "capitalEng", "which seat?", ("Helsinki",), source="capitals", opened="2026-09-14",
                              verdict=questions.NOT_A_PROBLEM, note=note)


def test_better_evidence_raises_a_settled_question_again_and_moves_nothing_else(world):
    """Ruled 2027-01-01 by Jens Nordmark (@nordmarj): his word is not final either."""
    p, _, _ = _plan(world, _rulings(world, ["FI-18", "capitalEng", "question", "Espoo", FI, "on Suomen maakunta",
                                            "better: the region's own page"]), [_decided()])
    q, = p.questions
    assert q.verdict == questions.OPEN and q.candidates == ("Helsinki", "Espoo") and q.opened == "2026-09-14"
    assert "ruled 2026-09-20" in q.note and "raised again 2026-09-25" in q.note and "after 'not-a-problem'" in q.note
    assert p.question_moves == [(reading.REOPENED, _decided(), q)]
    assert not [c for c in p.changes if c.kind in reading.WRITTEN]


@pytest.mark.parametrize("note, record", [
    ("the region's own page", ""),                                              # nobody says why it is better
    ("better:", ""),
    ("better: read again", " and wiki:fi:20@600 `on Suomen maakunta`"),          # what it was decided on
    ("better: a newer revision", " and wiki:fi:20@599 `on Suomen maakunta`"),    # the same words, a newer revision
])
def test_a_settled_question_stands_against_what_is_no_better_and_the_report_says_so(world, note, record):
    old = _decided("ruled 2026-09-20 on wiki:en:10@400" + record)
    p, _, _ = _plan(world, _rulings(world, ["FI-18", "capitalEng", "question", "Espoo", FI, "on Suomen maakunta", note]), [old])
    assert p.questions == [old] and not p.question_moves
    assert [n for n in p.notices if n.startswith("FI-18 capitalEng: settled as 'not-a-problem', and left so")]


def test_agreement_answers_an_open_question_as_not_a_problem(world):
    existing = [questions.Question("FI-18", "placeEng", "is the type word carried?",
                                   source="name-types", opened="2026-09-14")]
    p, _, _ = _plan(world, _rulings(world, ["FI-18", "placeEng", "value", "Uusimaa", EN,
                                            "'''Uusimaa''' is a region"]), existing)
    assert p.questions[0].verdict == questions.NOT_A_PROBLEM


def test_a_reading_question_joins_another_sources_row_instead_of_making_a_second(world):
    existing = [questions.Question("FI-18", "capitalIPA", "no IPA", ("[a]",),
                                   source="capitals", opened="2026-09-14")]
    p, _, _ = _plan(world, _rulings(world, ["FI-18", "capitalIPA", "question", "[b]", EN, "",
                                            "the lead gives two"]), existing)
    rows = [q for q in p.questions if q.key == ("FI-18", "capitalIPA")]
    assert len(rows) == 1
    assert rows[0].source == "capitals+reading" and rows[0].candidates == ("[a]", "[b]")
    assert rows[0].question.startswith("no IPA; reading 2026-09-25: the lead gives two")


# ---------------------------------------------------------------------------- writing

def test_apply_writes_values_reasons_the_import_record_and_questions(world):
    rulings = _rulings(world,
                       ["FI-18", "capitalEng", "value", "Helsinki", EN, "Its seat is [[Helsinki]]"],
                       ["FI-18", "placeOri", "value", "Uusimaa", FI, "'''Uusimaa'''"],
                       ["FI-18", "capitalIPA", "question", "", EN, "", "no transcription"])
    _tsv(world["tmp"] / "imported.tsv", ["code", "field"], [["AAA", "placeEng"]])
    p, header, rows = _plan(world, rulings)
    qpath = world["tmp"] / "questions.tsv"
    written = reading.apply(p, header, rows, world["notes"], qpath, None)

    assert sorted(written) == [("FI-18", "capitalEng"), ("FI-18", "placeOri")]
    data = notedata.load(world["notes"], {"FI": "FIN"})
    assert data.rows["FI-18"]["capitalEng"] == "Helsinki"
    assert data.rows["FI-18"]["placeOri"] == "Uusimaa"
    assert "replaced `Espoo`" in data.why("FI-18", "capitalEng")
    # an import record accumulates - the earlier run's row survives this one
    _, recorded = notedata.read_table(world["tmp"] / "imported.tsv")
    assert [r[:2] for r in recorded] == [["AAA", "placeEng"], ["FI-18", "capitalEng"],
                                         ["FI-18", "placeOri"]]
    assert [q.key for q in questions.load(qpath)] == [("FI-18", "capitalIPA")]


def test_a_run_that_writes_no_value_leaves_every_other_row_byte_for_byte(world):
    before = world["notes"].read_bytes()
    rulings = _rulings(world, ["FI-18", "capitalIPA", "question", "", EN, "", "none here"])
    p, header, rows = _plan(world, rulings)
    reading.apply(p, header, rows, world["notes"], world["tmp"] / "questions.tsv", None)
    assert world["notes"].read_bytes() == before


def test_an_apply_that_moves_no_question_leaves_the_question_file_alone(world):
    # One row in a form the writer would not produce: rewritten whole, it would be re-quoted.
    qpath = world["tmp"] / "questions.tsv"
    text = ("\ufeffcode\tfield\tquestion\tcandidates\tsource\topened\tverdict\tnote\n"
            "FIN\totherLanguages\tq\t\treading\t2026-09-01\tno-answer\tby quiz: \"No\": none\n")
    qpath.write_bytes(text.encode("utf-8"))
    stamp = 1_000_000_000
    os.utime(qpath, (stamp, stamp))
    rulings = _rulings(world, ["FI-18", "capitalEng", "value", "Helsinki", EN,
                               "Its seat is [[Helsinki]]"])
    p, header, rows = _plan(world, rulings, questions.load(qpath))
    assert not p.question_moves
    assert reading.apply(p, header, rows, world["notes"], qpath, None) == [("FI-18", "capitalEng")]
    assert qpath.read_bytes() == text.encode("utf-8")
    assert qpath.stat().st_mtime == stamp


def test_every_reason_the_applier_writes_parses_back(world):
    rulings = _rulings(world,
                       ["FI-18", "capitalEng", "value", "Helsinki", EN,
                        "Its seat is [[Helsinki]]", "a note; with ;; a separator"],
                       ["FI-18", "capitalIPA", "none-found", "", EN])
    p, header, rows = _plan(world, rulings)
    reading.apply(p, header, rows, world["notes"], world["tmp"] / "questions.tsv", None)
    _, after = notedata.read_table(world["notes"])
    cell = after[0][HEADER.index("#why")]
    parsed = attribution.parse(cell, notedata.ATTRIBUTABLE)
    assert set(parsed) >= {"capitalEng", "capitalIPA", "placeEng"}


# ---------------------------------------------------------------------------- clear

def test_clear_empties_a_cell_to_the_sentinel_and_keeps_what_it_replaced(world):
    p, header, rows = _plan(world, _rulings(world, ["FI-18", "capitalEng", "clear", "", "", "",
                                                    "caption ruling 2026-09-26: a convention"]))
    c = p.changes[0]
    assert (c.kind, c.old, c.new) == (reading.CLEARED, "Espoo", "-")
    assert c.why.startswith("cleared 2026-09-25: caption ruling 2026-09-26: a convention; "
                            "replaced `Espoo`")
    assert c.why.endswith("The earlier reason: imported 2026-09-05 from geosiwk, unverified")
    written = reading.apply(p, header, rows, world["notes"], world["tmp"] / "questions.tsv", None)
    assert written == [("FI-18", "capitalEng")]
    _, after = notedata.read_table(world["notes"])
    assert after[0][HEADER.index("capitalEng")] == "-"
    _, recorded = notedata.read_table(world["tmp"] / "imported.tsv")
    assert [r[:2] for r in recorded] == [["FI-18", "capitalEng"]]


def test_clear_never_empties_a_persons_cell_and_counts_an_empty_one(world):
    p, _, _ = _plan(world, _rulings(world,
                                    ["FIN", "capitalEng", "clear", "", "", "", "a convention"],
                                    ["FI-18", "placeOri", "clear", "", "", "", "a convention"]))
    kinds = {c.code: c.kind for c in p.changes}
    assert kinds == {"FIN": reading.REFUSED, "FI-18": reading.ALREADY_EMPTY}
    q = next(q for q in p.questions if q.key == ("FIN", "capitalEng"))
    assert "records a person's ruling" in q.question


def test_clear_needs_a_convention_takes_no_value_and_is_one_ruling_per_cell(world):
    path = _tsv(world["tmp"] / "bad.tsv", COLS, [
        ["FI-18", "capitalEng", "clear", "", "", ""],                 # no note
        ["FI-18", "placeEng", "clear", "Uusimaa", "", "", "rule"],    # a value
        ["FI-18", "placeOri", "clear", "", "", "a quote", "rule"],    # a quote with no cite
    ])
    _, problems = reading.load(path)
    text = " | ".join(problems)
    assert "names in `note` the convention" in text and "leave `value` empty" in text
    assert "a quote with no cite" in text
    rulings = _rulings(world, ["FI-18", "capitalEng", "clear", "", EN, "", "a convention"],
                       ["FI-18", "capitalEng", "value", "Helsinki", EN, "Its seat is Helsinki."])
    pages, _ = reading.pages_for(rulings, world["root"])
    assert any("a second ruling on FI-18 capitalEng" in p
               for p in reading.verify(rulings, pages, {"FI-18"}))


# ---------------------------------------------------------------------------- research and stale

def test_a_research_flag_needs_a_note_and_its_optional_cite_is_still_checked(world):
    path = _tsv(world["tmp"] / "bad.tsv", COLS, [
        ["FI-18", "capitalEng", "research", "", "", "", ""],            # no note
        ["FI-18", "placeEng", "research", "", "en:10", "", "why"],      # a malformed cite
        ["FI-18", "placeOri", "research", "", "", "a quote", "why"],    # a quote with no cite
        ["FI-18", "map", "research", "", "", "", "why"],                # not a field
    ])
    _, problems = reading.load(path)
    text = " | ".join(problems)
    for expected in ("says in `note` why", "is neither wiki:<wiki>", "a quote with no cite",
                     "'map' is not a field"):
        assert expected in text, expected
    got = _rulings(world, ["FI-18", "*", "research", "", "", "", "the mirror has no page"])
    assert got[0].field == "*"
    rulings = _rulings(world, ["FI-18", "capitalEng", "research", "", "wiki:en:10@499", "", "why"])
    _, missing = reading.pages_for(rulings, world["root"])
    assert missing and "cites revision 499" in missing[0]


def test_a_research_flag_sits_beside_a_value_ruling_but_not_beside_a_second_flag(world):
    rulings = _rulings(world,
                       ["FI-18", "capitalEng", "value", "Helsinki", EN, "Its seat is Helsinki."],
                       ["FI-18", "capitalEng", "research", "", "", "", "needs the regional council"],
                       ["FI-18", "*", "research", "", "", "", "whole row"],
                       ["FI-18", "*", "stale", "Itä-Uusimaa", EN, "is a region of Finland",
                        "merged 2011"])
    pages, _ = reading.pages_for(rulings, world["root"])
    assert reading.verify(rulings, pages, {"FI-18"}) == []
    twice = _rulings(world, ["FI-18", "capitalEng", "research", "", "", "", "one"],
                     ["FI-18", "capitalEng", "research", "", "", "", "two"])
    assert any("a second research flag on FI-18 capitalEng" in p
               for p in reading.verify(twice, {}, {"FI-18"}))


def test_a_stale_flag_is_about_the_unit_and_rests_on_a_quote(world):
    path = _tsv(world["tmp"] / "bad.tsv", COLS, [
        ["FI-18", "placeEng", "stale", "X", EN, "is a region", "merged"],   # not `*`
        ["FI-18", "*", "stale", "X", "", "", "merged"],                      # no cite, no quote
        ["FI-18", "*", "stale", "X", EN, "is a region", ""],                 # no note
    ])
    _, problems = reading.load(path)
    text = " | ".join(problems)
    assert "its field is *" in text and "no cite" in text and "no quote" in text
    assert "says in `note` what changed" in text


def test_flags_are_written_to_the_research_table_and_nowhere_else(world):
    from src import research

    qpath = world["tmp"] / "questions.tsv"
    questions.write(qpath, [questions.Question("FIN", "placeOri", "q", source="x", opened="1")])
    _tsv(world["tmp"] / "imported.tsv", ["code", "field"], [["AAA", "placeEng"]])
    before = {name: (world["tmp"] / name).read_bytes()
              for name in ("regions.tsv", "questions.tsv", "imported.tsv")}
    rulings = _rulings(world,
                       ["FI-18", "*", "stale", "Itä-Uusimaa; Uusimaa", EN, "is a region of Finland",
                        "merged with Itä-Uusimaa on 2011-01-01", "sonnet, batch 01"],
                       ["FI-18", "capitalIPA", "research", "", "", "", "needs a Finnish source"])
    p, header, rows = _plan(world, rulings, questions.load(qpath))
    rpath = world["tmp"] / research.FILE
    reading.apply(p, header, rows, world["notes"], qpath, None, research_path=rpath)
    for name, data in before.items():
        assert (world["tmp"] / name).read_bytes() == data, name
    assert not (world["tmp"] / "choices.tsv").exists()
    assert not (world["tmp"] / "no_image.tsv").exists()
    got = research.load(rpath)
    assert [(r["code"], r["field"], r["kind"]) for r in got] == [
        ("FI-18", "*", "stale"), ("FI-18", "capitalIPA", "research")]
    assert got[0]["successors"] == "Itä-Uusimaa; Uusimaa" and got[0]["cite"] == EN
    assert got[0]["reader"] == "an agent" and got[0]["status"] == research.OPEN       # the model and batch dropped


def test_a_second_flag_on_an_open_row_enriches_it_and_a_done_row_is_kept(world):
    from src import research

    rpath = world["tmp"] / research.FILE
    first = _rulings(world, ["FI-18", "*", "stale", "Itä-Uusimaa", EN, "is a region of Finland",
                             "merged 2011", "reader one"])
    p, header, rows = _plan(world, first)
    reading.apply(p, header, rows, world["notes"], world["tmp"] / "q.tsv", None, research_path=rpath)
    second = _rulings(world, ["FI-18", "*", "stale", "Uusimaa", FI, "Suomen maakunta",
                              "merged 2011", "Jens Nordmark (@nordmarj)"])
    p, header, rows = _plan(world, second)
    reading.apply(p, header, rows, world["notes"], world["tmp"] / "q.tsv", None, research_path=rpath)
    got = research.load(rpath)
    assert len(got) == 1
    assert got[0]["cite"] == f"{EN} {FI}" and got[0]["successors"] == "Itä-Uusimaa; Uusimaa"
    assert got[0]["reader"] == "an agent; Jens Nordmark (@nordmarj)"     # a person keeps their name
    # a row a later pass has handled is never reopened or deleted: a new flag opens a new row
    got[0]["status"] = research.DONE
    research.write(rpath, got)
    rows_after = research.merge(research.load(rpath), p.research)
    assert [r["status"] for r in rows_after] == [research.DONE, research.OPEN]


# ---------------------------------------------------------------------------------- pictures

FLAG_PAGE = ("en", "30", "700")
FLAGS = "wiki:en:30@700"
FLAG_TEXT = ("{{Infobox flag\n| image = Flag_of_Uusimaa.svg\n}}\n"
             "The '''flag of Uusimaa''' was adopted in 1996. The region has no official coat of arms.\n"
             "<gallery>\nFile:uusimaa%20banner.png|Banner\n</gallery>")


@pytest.fixture
def pic_world(world):
    root = world["root"]
    (root / "en" / "30.json").write_text(json.dumps(
        {"wiki": "en", "title": "Flag of Uusimaa", "pageid": "30", "revid": "700",
         "wikitext": FLAG_TEXT}), encoding="utf-8")
    with io.open(root / "index.tsv", "a", encoding="utf-8", newline="") as handle:
        handle.write("FI-18\ten\tFlag of Uusimaa\t30\t700\ten/30.json\tflag\n")
    return world


def _pictures(**kw):
    return reading.Pictures(**{k: (frozenset(v) if isinstance(v, set) else v) for k, v in kw.items()})


def _choose(file="Flag of Uusimaa.svg", field="flag1", code="FI-18"):
    return [code, field, "choose", file, FLAGS, "The '''flag of Uusimaa''' was adopted in 1996",
            "the flag article", "sonnet, batch 02"]


def test_picture_fields_take_their_own_rulings_and_emblem2_only_a_question(pic_world):
    path = _tsv(pic_world["tmp"] / "bad.tsv", COLS, [
        ["FI-18", "flag1", "value", "X.svg", FLAGS, "adopted in 1996"],
        ["FI-18", "emblem2", "choose", "Seal.svg", FLAGS, "adopted in 1996", "", "r"],
        ["FI-18", "emblem2", "no-image", "", FLAGS, "no official coat of arms", "", "r"],
        ["FI-18", "flag1", "choose", "X.svg", FLAGS, "adopted in 1996"],             # no reader
        ["FI-18", "emblem1", "no-image", "X.svg", FLAGS, "no official coat", "", "r"],  # a value
        ["FI-18", "flag2", "choose", "X.svg", FLAGS, "adopted in 1996", "", "r"],
        ["FI-18", "capitalEng", "no-image", "", FLAGS, "no official", "", "r"],
    ])
    got, problems = reading.load(path)
    assert not got
    text = " | ".join(problems)
    for expected in ("flag1 is a picture field", "rule on `emblem1`", "no reader",
                     "names no file", "'flag2' is not a field", "is on a picture field"):
        assert expected in text, expected
    assert text.count("rule on `emblem1`") == 2
    ok = _rulings(pic_world, ["FI-18", "emblem2", "question", "Seal.svg", FLAGS, "", "a seal?"])
    assert ok[0].ruling == "question"


def test_a_choose_names_a_file_the_cited_revision_names_however_it_is_written(pic_world):
    for spelled in ("Flag of Uusimaa.svg", "flag_of_Uusimaa.svg", "File:Flag%20of%20Uusimaa.svg",
                    "Uusimaa banner.png"):
        rulings = _rulings(pic_world, _choose(spelled))
        pages, _ = reading.pages_for(rulings, pic_world["root"])
        assert reading.verify(rulings, pages, {"FI-18"}) == [], spelled
    rulings = _rulings(pic_world, _choose("Flag of Nyland.svg"))
    pages, _ = reading.pages_for(rulings, pic_world["root"])
    problems = reading.verify(rulings, pages, {"FI-18"})
    assert problems and "is not named in the wikitext of wiki:en:30@700" in problems[0]


def test_a_choose_on_an_empty_role_writes_a_readings_row_and_stages_nothing(pic_world):
    from src import commons

    p, header, rows = _plan(pic_world, _rulings(pic_world, _choose("flag_of_Uusimaa.svg")),
                            pictures=_pictures())
    assert [c.kind for c in p.pictures] == [reading.CHOSEN]
    row = p.choices[0]
    assert (row["code"], row["field"], row["file"], row["by"]) == (
        "FI-18", "flag1", "Flag of Uusimaa.svg", commons.BY_READING)
    assert FLAGS in row["why"] and "read by hand, by an agent" in row["why"] and "(@" not in row["why"]
    assert "sonnet" not in row["why"] and "--infobox-offers" not in row["why"]
    cpath = pic_world["tmp"] / "choices.tsv"
    cpath.write_text("code\tfield\tfile\twhy\nCAN.11_1\temblem1\tQ.svg\ta person's\n",
                     encoding="utf-8")
    before = sorted(p_.name for p_ in pic_world["tmp"].iterdir())
    reading.apply(p, header, rows, pic_world["notes"], pic_world["tmp"] / "questions.tsv", None,
                  choices_path=cpath)
    assert commons.load_choices(cpath) == {("CAN.11_1", "arms"): ("Q.svg", "a person's")}
    assert set(commons.load_choices(cpath, by=commons.BY_READING)) == {("FI-18", "flag")}
    # nothing staged, nothing downloaded: only the tables named are touched
    after = sorted(p_.name for p_ in pic_world["tmp"].iterdir())
    assert set(after) - set(before) <= {"questions.tsv", "imported.tsv"}
    assert p.follow_up()[1].startswith("geo-deck --config config.toml --fetch-infobox FI-18")


@pytest.mark.parametrize("pictures, reason", [
    (dict(filled={("FI-18", "flag")}), "a layer already fills the flag role"),
    (dict(ruled={("FI-18", "flag")}), "no_image.tsv rules the region has none"),
    (dict(rejected={("FI-18", "flag", "Flag of Uusimaa.svg")}), "ruled 'reject'"),
    (dict(in_use={"Flag of Uusimaa.svg": "FI-19"}), "already the card for FI-19"),
    (dict(in_use={"Flag of Uusimaa.svg": "FI-18"}), "its-other-card"),
    (dict(choices={("FI-19", "flag"): ("Flag of Uusimaa.svg", "person")}),
     "choices.tsv already chooses the file for FI-19"),
    (dict(choices={("FI-18", "flag"): ("Other.svg", "person")}), "the cell already has a choice"),
    (dict(choices={("FI-18", "flag"): ("Other.svg", "reading")}), "reading: 'Other.svg'"),
])
def test_every_failed_check_turns_a_choose_into_a_question_with_the_file(pic_world, pictures,
                                                                        reason):
    p, _, _ = _plan(pic_world, _rulings(pic_world, _choose()), pictures=_pictures(**pictures))
    assert not p.choices and [c.kind for c in p.pictures] == [reading.ASKED]
    q = next(q for q in p.questions if q.key == ("FI-18", "flag1"))
    assert reason in q.question and q.candidates == ("Flag of Uusimaa.svg",)
    assert not q.verdict


def test_a_file_rejected_as_a_seal_is_refused_as_the_arms_too(pic_world):
    # PH-14's `ARMM seal.svg`: rejected as `seal`, it must not come back as an `arms` offer.
    p, _, _ = _plan(pic_world, _rulings(pic_world, _choose(field="emblem1")),
                    pictures=_pictures(rejected={("FI-18", "seal", "Flag of Uusimaa.svg")}))
    assert [c.kind for c in p.pictures] == [reading.ASKED]


def test_two_rulings_choosing_one_file_are_both_questions(pic_world):
    rulings = _rulings(pic_world, _choose(), _choose(field="emblem1"))
    p, _, _ = _plan(pic_world, rulings, pictures=_pictures())
    assert [c.kind for c in p.pictures] == [reading.ASKED, reading.ASKED]
    assert all("another ruling in this run" in c.reasons[-1] for c in p.pictures)


def test_a_choose_under_an_open_picture_question_is_appended_to_it(pic_world):
    open_q = questions.Question("FI-18", "flag2", "which flag?", ("Old.svg",),
                                source="images+reading", opened="2026-09-17")
    p, _, _ = _plan(pic_world, _rulings(pic_world, _choose()), [open_q], pictures=_pictures())
    assert not p.choices and [c.kind for c in p.pictures] == [reading.APPENDED]
    rows = [q for q in p.questions if q.code == "FI-18"]
    assert [q.key for q in rows] == [("FI-18", "flag2")]      # joined, not a second question
    q = rows[0]
    assert q.candidates == ("Old.svg", "Flag of Uusimaa.svg") and not q.verdict
    assert "this question on the role is still open" in q.note and FLAGS in q.note


def test_a_no_image_writes_the_ruling_with_the_revision_as_its_source(pic_world):
    from src import discard, noimage

    rulings = _rulings(pic_world, ["FI-18", "emblem1", "no-image", "", FLAGS,
                                   "The region has no official coat of arms.", "", "sonnet"])
    p, header, rows = _plan(pic_world, rulings, pictures=_pictures())
    assert [c.kind for c in p.pictures] == [reading.RULED]
    row = p.no_images[0]
    assert (row["code"], row["role"]) == ("FI-18", "emblem")
    assert row["source"] == "https://en.wikipedia.org/w/index.php?oldid=700"
    assert "no official coat of arms" in row["reason"]
    assert discard.NO_IMAGE_MARKER not in row["#note"] and "read by hand, by an agent" in row["#note"]
    assert "sonnet" not in row["#note"]
    npath = pic_world["tmp"] / "no_image.tsv"
    reading.apply(p, header, rows, pic_world["notes"], pic_world["tmp"] / "questions.tsv", None,
                  no_image_path=npath)
    assert set(noimage.load(npath)) == {("FI-18", "emblem")}
    # `--unreject` removes only its own rows, so it cannot remove a reading's
    assert noimage.drop(npath, [("FI-18", "emblem")], discard.NO_IMAGE_MARKER) == []


def test_a_no_image_where_a_file_exists_is_a_question_and_a_ruled_role_is_left(pic_world):
    rulings = _rulings(pic_world, ["FI-18", "emblem1", "no-image", "", FLAGS,
                                   "no official coat of arms", "", "r"])
    p, _, _ = _plan(pic_world, rulings, pictures=_pictures(filled={("FI-18", "emblem")}))
    assert not p.no_images and [c.kind for c in p.pictures] == [reading.ASKED]
    assert "a file always outranks a ruling" in p.questions[0].question
    p, _, _ = _plan(pic_world, rulings, pictures=_pictures(ruled={("FI-18", "emblem")}))
    assert not p.no_images and [c.kind for c in p.pictures] == [reading.ALREADY]
    open_q = questions.Question("FI-18", "emblem1", "is it arms?", source="images", opened="x")
    p, _, _ = _plan(pic_world, rulings, [open_q], pictures=_pictures())
    assert not p.no_images and [c.kind for c in p.pictures] == [reading.APPENDED]


def test_a_picture_question_carries_the_file_as_its_candidate(pic_world):
    rulings = _rulings(pic_world, ["FI-18", "flag1", "question", "Flag_of_Uusimaa.svg", FLAGS,
                                   "adopted in 1996", "the staged flag predates this one"])
    p, _, _ = _plan(pic_world, rulings)
    q = p.questions[0]
    assert q.key == ("FI-18", "flag1") and q.candidates == ("Flag of Uusimaa.svg",)
    assert "the staged flag predates this one" in q.question and not q.verdict


def test_a_picture_ruling_with_no_tables_to_check_against_is_an_error(pic_world):
    with pytest.raises(ValueError, match="picture tables"):
        _plan(pic_world, _rulings(pic_world, _choose()))


def test_one_bad_picture_row_refuses_the_whole_file(pic_world):
    path = _tsv(pic_world["tmp"] / "mixed.tsv", COLS, [
        ["FI-18", "placeOri", "value", "Uusimaa", FI, "'''Uusimaa'''"],
        ["FI-18", "emblem2", "choose", "Seal.svg", FLAGS, "adopted in 1996", "", "r"],
    ])
    got, problems = reading.load(path)
    assert len(got) == 1 and len(problems) == 1   # the applier refuses a run with any problem


# ---------------------------------------------------------------------------- data: cites (2026-09-26)

def _bundle(world, lines):
    from src import databundle

    root = world["tmp"] / "evidence"
    sha = databundle.freeze(lines, scope="FI-18", why="a test bundle", root=root)
    return f"data:{sha}", root


def test_a_data_cite_resolves_to_the_frozen_bundle_and_its_quote_is_checked(world):
    cite, root = _bundle(world, ["FI-18 | Overture (release 2026-08-19.0) | draws the same ground: "
                                 "unit `FI-18` named `Uusimaa`, type `region`"])
    rulings = _rulings(world, ["FI-18", "placeEng", "value", "Uusimaa", cite, "named `Uusimaa`, type `region`"])
    pages, missing = reading.pages_for(rulings, world["root"], data_root=root)
    assert not missing and pages[cite].cite == cite
    assert not reading.verify(rulings, pages, {"FI-18"})
    header, rows = notedata.read_table(world["notes"])
    plan = reading.plan(rulings, header, rows, [], pages, TODAY)
    assert plan.changes[0].kind == reading.AGREE
    why = plan.changes[0].why
    assert cite in why and "named 'Uusimaa'" in why
    assert "the source: Overture (release 2026-08-19.0)" in why     # whose word it was, not only where


def test_a_quote_that_is_not_in_the_bundle_is_refused(world):
    cite, root = _bundle(world, ["FI-18 | Wikidata Q5711 | P36 capital: `Helsinki`"])
    rulings = _rulings(world, ["FI-18", "capitalEng", "value", "Espoo", cite, "P36 capital: `Espoo`"])
    pages, missing = reading.pages_for(rulings, world["root"], data_root=root)
    assert not missing
    problems = reading.verify(rulings, pages, {"FI-18"})
    assert problems and "the quote is not in data:" in problems[0]


def test_a_bundle_not_in_the_store_is_refused(world):
    rulings = _rulings(world, ["FI-18", "capitalEng", "value", "Helsinki", "data:0123456789abcdef", "x"])
    _, missing = reading.pages_for(rulings, world["root"], data_root=world["tmp"] / "evidence")
    assert missing and "is not in the evidence store" in missing[0]


def test_a_bundle_edited_after_it_was_frozen_does_not_resolve(world):
    import json as _json

    cite, root = _bundle(world, ["FI-18 | Wikidata Q5711 | P36 capital: `Helsinki`"])
    path = root / f"{cite.split(':', 1)[1]}.json"
    record = _json.loads(path.read_text(encoding="utf-8"))
    record["text"] = record["text"].replace("Helsinki", "Espoo")
    path.write_text(_json.dumps(record), encoding="utf-8")
    rulings = _rulings(world, ["FI-18", "capitalEng", "value", "Espoo", cite, "`Espoo`"])
    _, missing = reading.pages_for(rulings, world["root"], data_root=root)
    assert missing and "is not in the evidence store" in missing[0]


def test_a_choose_cannot_rest_on_a_data_bundle_alone(world):
    cite, root = _bundle(world, ["FI-18 | infobox | flag `Flag of Uusimaa.svg`"])
    path = _tsv(world["tmp"] / "choose.tsv", COLS, [
        ["FI-18", "flag1", "choose", "Flag of Uusimaa.svg", cite, "flag `Flag of Uusimaa.svg`", "", "r"]])
    _, problems = reading.load(path)
    assert problems and "a choose cites a wiki revision" in problems[0]


# ---------------------------------------------------------------------------------- none-found as `-`

def test_none_found_on_a_registry_field_writes_the_sentinel_without_a_quote(world):
    """Ruled 2026-09-30 by Jens Nordmark (@nordmarj): no registry says a unit has no currency,
    calling code or ccTLD of its own, so a none-found on one is the deliberate blank."""
    rulings = _rulings(world, ["FI-18", "currency", "none-found", "", EN, "", "", "opus, batch 01"],
                       ["FI-18", "ccTld", "none-found", "", EN],
                       ["FI-18", "capitalIPA", "none-found", "", EN])
    existing = [questions.Question("FI-18", "ccTld", "which domain?", source="reading", opened="1")]
    p, header, rows = _plan(world, rulings, existing)
    kinds = {c.field: (c.kind, c.new) for c in p.changes}
    assert kinds["currency"] == (reading.BLANKED, "-") and kinds["ccTld"] == (reading.BLANKED, "-")
    assert kinds["capitalIPA"] == (reading.NONE_FOUND, "")      # any other field is unchanged
    why = next(c.why for c in p.changes if c.field == "currency")
    assert why.startswith(f"none-found {TODAY}: {EN} (Uusimaa) holds nothing for this unit")
    assert "none-found convention of 2026-09-30" in why and "read by hand, by an agent" in why and "opus" not in why
    assert not reading.PERSON.search(why)     # a convention followed: a later reading may correct it
    assert {q.key: q.verdict for q in p.questions}[("FI-18", "ccTld")] == questions.RESOLVED
    written = reading.apply(p, header, rows, world["notes"], world["tmp"] / "questions.tsv", None)
    assert sorted(written) == [("FI-18", "ccTld"), ("FI-18", "currency")]
    _, after = notedata.read_table(world["notes"])
    assert after[0][HEADER.index("currency")] == "-" and after[0][HEADER.index("ccTld")] == "-"
    _, recorded = notedata.read_table(world["tmp"] / "imported.tsv")
    assert [r[:2] for r in recorded] == [["FI-18", "ccTld"], ["FI-18", "currency"]]


def test_none_found_on_other_languages_writes_the_sentinel_under_its_own_convention(world):
    """Ruled 2026-10-01 by Jens Nordmark (@nordmarj): too few languages is better than too many."""
    p, _, _ = _plan(world, _rulings(world, ["FI-18", "otherLanguages", "none-found", "", EN]))
    change = next(c for c in p.changes if c.field == "otherLanguages")
    assert (change.kind, change.new) == (reading.BLANKED, "-")
    assert "none-found convention of 2026-10-01" in change.why and "2026-09-30" not in change.why


def test_none_found_never_overwrites_a_registry_value_and_a_sentinel_stays(world):
    header, rows = notedata.read_table(world["notes"])
    rows[0][header.index("callingCode")] = "+358"
    rows[0][header.index("ccTld")] = "-"
    _tsv(world["notes"], header, rows)
    p, _, _ = _plan(world, _rulings(world, ["FI-18", "callingCode", "none-found", "", EN],
                                    ["FI-18", "ccTld", "none-found", "", EN]))
    kinds = {c.field: (c.kind, c.old) for c in p.changes}
    assert kinds == {"callingCode": (reading.REFUSED, "+358"), "ccTld": (reading.NONE_FOUND, "-")}
    q = next(q for q in p.questions if q.key == ("FI-18", "callingCode"))
    assert "holds '+358'" in q.question and q.candidates == ("-",)


def test_a_sentinel_value_with_a_quote_still_works(world):
    p, _, _ = _plan(world, _rulings(world, ["FI-18", "ccTld", "value", "-", EN, "is a region of Finland"]))
    assert [(c.kind, c.new) for c in p.changes] == [(reading.FILL, "-")]


# ---------------------------------------------------------------------------- close

def _close(verdict="not-a-problem", field="capitalEng", reader="opus, batch 04"):
    return ["FI-18", field, "close", verdict, EN, "Its seat is [[Helsinki]]", "the seat stands", reader]


OPEN_QUESTION = questions.Question("FI-18", "capitalEng", "ours disagrees with Wikidata",
                                   ("Espoo", "Helsinki"), source="capitals", opened="2026-09-14")


def test_a_close_sets_the_verdict_and_writes_no_cell(world):
    """Ruled 2026-09-30 by Jens Nordmark (@nordmarj): a reader may close an open question the
    page answers, where the answer is that what is there stands."""
    rulings = _rulings(world, _close())
    pages, _ = reading.pages_for(rulings, world["root"])
    assert reading.verify(rulings, pages, {"FI-18"}, [OPEN_QUESTION]) == []
    p, header, rows = _plan(world, rulings, [OPEN_QUESTION])
    assert not p.changes
    q = p.questions[0]
    assert q.verdict == questions.NOT_A_PROBLEM
    assert q.note.startswith(f"closed {TODAY} as not-a-problem, read by hand, by an agent: "
                             f"{EN} (Uusimaa) 'Its seat is [[Helsinki]]'; the seat stands")
    assert [what for what, _, _ in p.question_moves] == [reading.CLOSED]
    before = world["notes"].read_bytes()
    qpath = world["tmp"] / "questions.tsv"
    assert reading.apply(p, header, rows, world["notes"], qpath, None) == []
    assert world["notes"].read_bytes() == before
    assert [q.verdict for q in questions.load(qpath)] == [questions.NOT_A_PROBLEM]


def test_a_close_answers_a_deferred_question_and_a_picture_question(world):
    deferred = dataclasses.replace(OPEN_QUESTION, verdict=questions.DEFERRED)
    picture = questions.Question("FI-18", "flag1", "is the infobox's file the one we draw?",
                                 ("Flag of Uusimaa.svg",), source="infobox", opened="2026-09-17")
    rulings = _rulings(world, _close("resolved"), _close(field="flag1"))
    pages, _ = reading.pages_for(rulings, world["root"])
    assert reading.verify(rulings, pages, {"FI-18"}, [deferred, picture]) == []
    p, _, _ = _plan(world, rulings, [deferred, picture])
    assert {q.key: q.verdict for q in p.questions} == {("FI-18", "capitalEng"): questions.RESOLVED,
                                                      ("FI-18", "flag1"): questions.NOT_A_PROBLEM}
    # closing the picture question releases the role the open question held back
    assert not questions.pending(p.questions)


def test_a_close_is_refused_on_a_settled_question_or_where_there_is_none(world):
    settled = dataclasses.replace(OPEN_QUESTION, verdict=questions.REJECT)
    rulings = _rulings(world, _close())
    pages, _ = reading.pages_for(rulings, world["root"])
    problems = reading.verify(rulings, pages, {"FI-18"}, [settled])
    assert problems and "already settled as 'reject'" in problems[0]
    problems = reading.verify(rulings, pages, {"FI-18"}, [])
    assert problems and "holds no question" in problems[0]
    with pytest.raises(ValueError, match="pass `existing`"):
        reading.verify(rulings, pages, {"FI-18"})


def test_a_close_takes_only_two_verdicts_and_needs_a_cite_a_quote_and_a_reader(world):
    rows = [_close(v) for v in ("reject", "replace", "both", "deferred", "no-answer", "")]
    rows += [["FI-18", "placeEng", "close", "resolved", "", "x", "", "r"],        # no cite
             ["FI-18", "placeOri", "close", "resolved", EN, "", "", "r"],         # no quote
             ["FI-18", "language", "close", "resolved", EN, "a region", "", ""],  # no reader
             ["FI-18", "*", "close", "resolved", EN, "a region", "", "r"]]        # the whole row
    _, problems = reading.load(_tsv(world["tmp"] / "bad.tsv", COLS, rows))
    text = " | ".join(problems)
    assert text.count("a close's `value` is its verdict") == 6
    for expected in ("no cite", "a close shows with a quote", "no reader - a close", "never the whole row"):
        assert expected in text, expected
    # a level-1 status question may be closed: a close writes no cell
    got = _rulings(world, ["FI-18", "status", "close", "not-a-problem", EN, "a region", "", "r"])
    assert got[0].ruling == reading.CLOSE


def test_a_close_is_one_ruling_on_its_cell_and_its_quote_is_checked(world):
    rulings = _rulings(world, _close(),
                       ["FI-18", "capitalEng", "value", "Helsinki", EN, "Its seat is Helsinki."])
    pages, _ = reading.pages_for(rulings, world["root"])
    problems = reading.verify(rulings, pages, {"FI-18"}, [OPEN_QUESTION])
    assert any("a second ruling on FI-18 capitalEng" in p for p in problems)
    rulings = _rulings(world, ["FI-18", "capitalEng", "close", "resolved", EN, "not on the page", "", "r"])
    pages, _ = reading.pages_for(rulings, world["root"])
    assert any("the quote is not in" in p for p in reading.verify(rulings, pages, {"FI-18"}, [OPEN_QUESTION]))
