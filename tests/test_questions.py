"""The queue of open questions, and the one property that makes it worth having.

Every report in this project regenerates from scratch, which is right for a measurement and
wrong for a question: a question somebody has already ruled on comes back looking exactly
like one nobody has touched. These tests are about not losing the ruling.
"""

from __future__ import annotations

import collections
from dataclasses import replace
from pathlib import Path

import pytest

from src import datasets, questions

TODAY = "2026-09-11"


def q(code, field, verdict=questions.OPEN, note="", candidates=("a", "b"), opened="",
      source="capitals", question="?"):
    return questions.Question(code=code, field=field, question=question, candidates=candidates,
                              source=source, opened=opened, verdict=verdict, note=note)


# --- merging, which is the whole point ---------------------------------------


def test_a_ruling_survives_the_report_still_disagreeing():
    # The report disagreeing with a person is not news, and rewriting the row would erase
    # the ruling. This is the reason the file exists rather than a report.
    existing = [q("A", "capitalEng", verdict=questions.NOT_A_PROBLEM, note="ours is right")]
    merged = questions.merge(existing, [q("A", "capitalEng")], TODAY)
    assert len(merged) == 1
    assert merged[0].verdict == questions.NOT_A_PROBLEM
    assert merged[0].note == "ours is right"


def test_an_open_question_takes_fresh_candidates_but_keeps_its_opened_date():
    # The sources move; a ruling should be made against what they say now. How long the
    # question has been open is the part worth keeping.
    existing = [q("A", "capitalEng", candidates=("old",), opened="2026-01-01")]
    fresh = [q("A", "capitalEng", candidates=("new1", "new2"))]
    merged = questions.merge(existing, fresh, TODAY)
    assert merged[0].candidates == ("new1", "new2")
    assert merged[0].opened == "2026-01-01"


def test_a_question_no_longer_raised_is_kept_and_marked_not_deleted():
    # It may have stopped being raised *because* somebody fixed it, and deleting the row
    # deletes the evidence of that.
    merged = questions.merge([q("A", "capitalEng")], [], TODAY)
    assert len(merged) == 1 and questions.GONE in merged[0].note


# --- a report speaks only for its own questions -------------------------------


def test_a_reading_question_keeps_its_text_when_capitals_raises_the_same_cell():
    # Keyed on (code, field) alone, `merge` would let the capitals report overwrite the
    # wording and the evidence of a question somebody had written from a Wikipedia page.
    existing = [q("A", "capitalEng", opened="2026-09-01", source="reading")]
    fresh = [q("A", "capitalEng", question="sources disagree", candidates=("X",),
               source="capitals", opened=TODAY)]
    merged = questions.merge(existing, fresh, TODAY, gathered={"capitals"})
    assert len(merged) == 1
    got = merged[0]
    assert got.question.startswith("?"), "the reading's own wording is the part a ruling needs"
    assert "sources disagree" in got.question
    assert got.source == "reading+capitals"
    assert got.candidates == ("a", "b", "X"), "candidates are unioned, the reading's first"
    assert got.opened == "2026-09-01"


def test_enriching_the_same_row_twice_does_not_repeat_the_question():
    # The reports run again next week. A source already named on the row has already had its
    # say there, so a rerun moves only the candidates.
    existing = [q("A", "capitalEng", source="reading")]
    fresh = [q("A", "capitalEng", question="sources disagree", candidates=("X",),
               source="capitals", opened=TODAY)]
    once = questions.merge(existing, fresh, TODAY, gathered={"capitals"})
    twice = questions.merge(once, fresh, TODAY, gathered={"capitals"})
    assert twice[0].question == once[0].question
    assert twice[0].source == once[0].source == "reading+capitals"
    assert twice[0].candidates == once[0].candidates


def test_a_language_question_is_not_marked_gone_by_a_run_that_did_not_gather_it():
    # `--questions` gathers `language` only when reports/wikidata.json is there. A run without
    # it that stamped "no longer raised" on 102 language questions would say the opposite of
    # the truth: no report ever raised them again because none was read.
    existing = [q("A", "language", source="language")]
    merged = questions.merge(existing, [], TODAY, gathered={"capitals", "crosscheck"})
    assert merged[0].note == "" and merged[0] == existing[0]


def test_a_source_no_report_raises_is_never_marked_gone():
    # The ~350 questions written straight into the file by the readings and the hand fills.
    written_by_hand = [q(code, "capitalEng", source=source) for code, source in (
        ("A", "reading"), ("B", "capital-search"), ("C", "reading-pilot"),
        ("D", "english-reading"), ("E", "native-reading"), ("F", "images"))]
    merged = questions.merge(written_by_hand, [], TODAY,
                             gathered=set(questions.GATHERED_SOURCES))
    assert merged == sorted(written_by_hand, key=lambda x: (x.code, x.field))


def test_a_gathered_source_is_still_marked_gone():
    # The rule the file exists for has not changed for the rows the reports do own.
    merged = questions.merge([q("A", "capitalEng")], [], TODAY, gathered={"capitals"})
    assert questions.GONE in merged[0].note


def test_a_combined_row_is_owned_only_when_every_part_was_gathered():
    # Half a `commons+infobox` row's wording is the infobox report's. A run without that report
    # cannot tell whether that half still stands, so it neither rewrites nor retires the row.
    row = q("A", "flag1", source="commons+infobox")
    assert questions.owns(row.source, {"commons", "infobox"})
    assert not questions.owns(row.source, {"commons"})
    assert questions.merge([row], [], TODAY, gathered={"commons"}) == [row]
    assert questions.GONE in questions.merge(
        [row], [], TODAY, gathered={"commons", "infobox"})[0].note


def test_a_settled_question_is_untouched_whoever_raises_it():
    settled = q("A", "capitalEng", verdict=questions.RESOLVED, note="ruled", source="reading")
    fresh = [q("A", "capitalEng", question="new", source="capitals")]
    assert questions.merge([settled], fresh, TODAY, gathered={"capitals"}) == [settled]


def test_a_blank_source_is_owned_by_nobody():
    # Nothing says where the row came from, so no report may claim it.
    assert not questions.owns("", set(questions.GATHERED_SOURCES))
    row = q("A", "capitalEng", source="")
    assert questions.merge([row], [], TODAY, gathered=set(questions.GATHERED_SOURCES)) == [row]


def test_gathered_defaults_to_every_source_named():
    # The whole-file behaviour, for a caller that knows it gathered everything: every source either
    # list names counts as gathered - a reading's too, which no gather owns.
    assert "reading" not in questions.GATHERED_SOURCES
    row = q("A", "capitalEng", source="reading")
    assert questions.GONE in questions.merge([row], [], TODAY)[0].note
    assert questions.merge([row], [], TODAY, gathered=set(questions.GATHERED_SOURCES)) == [row]


def test_changes_lists_what_a_dry_run_would_write():
    existing = [q("A", "capitalEng", opened="2026-01-01"), q("B", "placeOri", opened="2026-01-01")]
    fresh = [q("A", "capitalEng", candidates=("new",)), q("C", "placeEng")]
    merged = questions.merge(existing, fresh, TODAY, gathered={"capitals"})
    moved = questions.changes(existing, merged)
    assert {(old.code if old else None, new.code) for old, new in moved} == {
        ("A", "A"),   # refreshed candidates
        ("B", "B"),   # marked no longer raised
        (None, "C"),  # new
    }


def test_marking_a_gone_question_twice_does_not_repeat_the_note():
    once = questions.merge([q("A", "capitalEng")], [], TODAY)
    twice = questions.merge(once, [], TODAY)
    assert twice[0].note.count(questions.GONE) == 1


def test_a_new_question_is_dated_today():
    merged = questions.merge([], [q("B", "placeOri")], TODAY)
    assert merged[0].opened == TODAY


def test_one_question_per_cell():
    # Two open questions about one value means one of them is stale.
    merged = questions.merge([q("A", "capitalEng")],
                             [q("A", "capitalEng"), q("A", "placeOri")], TODAY)
    assert sorted(m.field for m in merged) == ["capitalEng", "placeOri"]


# --- reading and writing ------------------------------------------------------


def test_a_round_trip_keeps_every_column(tmp_path):
    path = tmp_path / "questions.tsv"
    written = [questions.Question(
        code="FIN.1_1", field="capitalEng", question="sources differ",
        candidates=("Kouvola", "Kotka"), source="capitals", opened=TODAY,
        verdict=questions.RESOLVED, note="both; the file's convention is ' / '")]
    questions.write(path, written)
    assert questions.load(path) == written


# A row in a form the writer would not produce: a bare quote inside an unquoted cell, a padded
# cell, and a quoted cell spanning two lines.
UNCANONICAL = ("\ufeffcode\tfield\tquestion\tcandidates\tsource\topened\tverdict\tnote\n"
               "A\tcapitalEng\tq\ta|b\treading\t2026-12-17\tno-answer\tby quiz: \"No\": none\n"
               "B\tplaceOri\t q \t\treading\t2026-12-17\t\t\n"
               "C\tplaceEng\t\"two\nlines\"\t\treading\t2026-12-17\t\t\"said \"\"so\"\"\"\n")


def test_rows_read_and_not_changed_are_written_back_byte_for_byte(tmp_path):
    path = tmp_path / "questions.tsv"
    path.write_bytes(UNCANONICAL.encode("utf-8"))
    loaded = questions.load(path)
    assert loaded[0].note == 'by quiz: "No": none' and loaded[1].question == "q"
    questions.write(path, loaded)
    assert path.read_bytes() == UNCANONICAL.encode("utf-8")


def test_a_changed_row_is_written_in_the_writers_form_and_the_others_keep_theirs(tmp_path):
    path = tmp_path / "questions.tsv"
    path.write_bytes(UNCANONICAL.encode("utf-8"))
    a, b, c = questions.load(path)
    questions.write(path, [replace(a, note=a.note + "; more"), b, c])
    lines = path.read_text(encoding="utf-8-sig").splitlines(keepends=True)
    assert lines[1] == "A\tcapitalEng\tq\ta|b\treading\t2026-12-17\tno-answer\t" \
                       "\"by quiz: \"\"No\"\": none; more\"\n"
    assert "".join(lines[2:]) == UNCANONICAL.split("\n", 2)[2]
    assert questions.load(path)[0].note == 'by quiz: "No": none; more'


def test_a_merge_that_refreshes_an_open_row_to_what_it_was_keeps_its_bytes(tmp_path):
    path = tmp_path / "questions.tsv"
    path.write_bytes(UNCANONICAL.encode("utf-8"))
    before = questions.load(path)
    again = [replace(x, line="") for x in before if not x.settled]   # raised again, as they were
    questions.write(path, questions.merge(before, again, TODAY, gathered={"reading"}))
    assert path.read_bytes() == UNCANONICAL.encode("utf-8")


def test_a_row_under_another_header_is_written_in_the_writers_form(tmp_path):
    # Its own text would put its cells under the wrong columns of the header `write` writes.
    path = tmp_path / "questions.tsv"
    path.write_text("field\tcode\tverdict\ncapitalEng\tA\t\n", encoding="utf-8")
    questions.write(path, questions.load(path))
    assert path.read_text(encoding="utf-8-sig").splitlines()[1] == "A\tcapitalEng\t\t\t\t\t\t"


def test_an_unknown_verdict_is_refused_rather_than_treated_as_open(tmp_path):
    # A typo in the one column a person writes must not silently reopen a settled question.
    path = tmp_path / "questions.tsv"
    path.write_text("code\tfield\tverdict\nA\tcapitalEng\tresloved\n", encoding="utf-8")
    with pytest.raises(questions.QuestionsError):
        questions.load(path)


def test_two_rows_for_one_cell_are_refused(tmp_path):
    # `verdict` is read as (code, field) -> verdict, so a second row would let a `reject` on
    # one question delete a file on the strength of a ruling made about the other.
    path = tmp_path / "questions.tsv"
    path.write_text("code\tfield\tsource\tverdict\n"
                    "A\tflag1\treading\t\n"
                    "A\tflag1\tinfobox\treject\n", encoding="utf-8")
    with pytest.raises(questions.QuestionsError) as caught:
        questions.load(path)
    assert "line 3" in caught.value.problems[0] and "line 2" in caught.value.problems[0]


def test_an_absent_file_is_not_an_error(tmp_path):
    assert questions.load(tmp_path / "nope.tsv") == []
    assert questions.load(None) == []


def test_the_summary_separates_open_from_settled():
    got = questions.summary([q("A", "capitalEng"),
                             q("B", "placeOri", verdict=questions.DEFERRED)])
    assert got["open"] == 1 and got["settled"] == 1
    assert got["by_field"] == {"capitalEng": 1, "placeOri": 1}


# --- against the committed file -----------------------------------------------


def test_every_source_the_gather_writes_is_declared_as_gathered():
    """The set a merge may rewrite is written down, so it has to match what `--questions` writes.

    Read off the gather's own text rather than by running it, which needs every report on disk.
    A new section with a source missing from :data:`questions.GATHERED_SOURCES` would raise
    questions the next merge could neither refresh nor retire, and nothing else would say so.
    """
    import inspect
    import re

    from src import cli

    text = inspect.getsource(cli._report_questions)
    written = set(re.findall(r'source=f?"([a-z-]+)"', text))          # source="capitals"
    written |= set(re.findall(r'\{old\.source\}\+([a-z-]+)"', text))  # source=f"{...}+infobox"
    written |= set(re.findall(r'gather\("([a-z-]+)"', text))          # registered by hand
    written |= set(re.findall(r'read\([^,\n]+, "([a-z-]+)"\)', text))
    assert written == set(questions.GATHERED_SOURCES)


def test_the_committed_file_reads_cleanly():
    from src.config import DEFAULT_NOTES_FILE

    path = datasets.resolve(DEFAULT_NOTES_FILE).with_name(questions.FILE)
    if not path.exists():
        pytest.skip("no questions file yet")
    loaded = questions.load(path)
    assert loaded, "the file exists but holds no questions"
    assert all(x.code and x.field for x in loaded)
    cells = collections.Counter(x.key for x in loaded)
    assert not [c for c, n in cells.items() if n > 1], \
        "one row per cell: `verdict` is read as (code, field) -> verdict"


def test_the_committed_file_is_written_back_byte_for_byte(tmp_path):
    # Read and written again with nothing changed, the file keeps every byte: a rewrite after
    # an edit elsewhere in the file never moves a row nobody touched.
    from src.config import DEFAULT_NOTES_FILE

    path = datasets.resolve(DEFAULT_NOTES_FILE).with_name(questions.FILE)
    if not path.exists():
        pytest.skip("no questions file yet")
    copy = questions.write(tmp_path / questions.FILE, questions.load(path))
    assert copy.read_bytes() == path.read_bytes()


def test_the_committed_file_only_joins_sources_the_gather_owns():
    # A `+` in a source cell is written by the gather (or by an enrichment onto a row it does
    # not own, whose first part is the row's own source). Every part after the first must be a
    # gathered source; a stray `+` would make `owns` refuse a row nothing else can refresh.
    # The one other joiner is a reading (`geo-deck --apply-reading`), which appends its evidence
    # to the row a gather opened rather than raising a second question on the cell
    # (`test_reading.py`, *a reading question joins another source's row*); the gather may then
    # enrich that row but not rewrite it, so the reader's evidence is never dropped.
    from src import reading
    from src.config import DEFAULT_NOTES_FILE

    path = datasets.resolve(DEFAULT_NOTES_FILE).with_name(questions.FILE)
    if not path.exists():
        pytest.skip("no questions file yet")
    for x in questions.load(path):
        for part in questions.parts(x.source)[1:]:
            assert part in questions.GATHERED_SOURCES + (reading.SOURCE,), f"{x.code} {x.field}: {x.source}"


# --- what an open question holds back ---------------------------------------


def test_an_undecided_cell_is_open_or_deferred_and_nothing_else():
    # `deferred` is "a real question, not now": settled as far as `merge` is concerned, but
    # nobody has answered it, so it holds back exactly as an open question does.
    rows = [q("A", "capitalEng"), q("B", "capitalEng", verdict=questions.DEFERRED)]
    rows += [q(code, "capitalEng", verdict=v) for code, v in (
        ("C", questions.RESOLVED), ("D", questions.NOT_A_PROBLEM), ("E", questions.NO_ANSWER),
        ("F", questions.REJECT), ("G", questions.REPLACE), ("H", questions.BOTH))]
    assert sorted(questions.pending(rows)) == [("A", "capitalEng"), ("B", "capitalEng")]


def test_the_hold_back_is_per_cell_and_remembers_what_it_held():
    hold = questions.HoldBack([q("A", "capitalEng", source="reading", opened="2026-09-15")])
    assert hold("A", "capitalEng")
    assert not hold("A", "capitalOri"), "a question on one field says nothing about another"
    assert not hold("B", "capitalEng")
    assert [x.key for x in hold.held] == [("A", "capitalEng")]
    assert "A capitalEng" in hold.lines()[0] and "reading" in hold.lines()[0]


def test_every_fill_passes_its_writes_through_the_hold_back():
    # One gate, in one place: a fill that writes a cell somebody has asked about settles
    # the question by itself. A new `_fill_*` command has to take the gate too, or say why not.
    import inspect
    import re

    from src import cli

    fills = [name for name, _ in inspect.getmembers(cli, inspect.isfunction)
             if re.fullmatch(r"_fill_[a-z_]+", name)]
    assert len(fills) >= 6
    for name in fills:
        source = inspect.getsource(getattr(cli, name))
        assert "_hold_back(cfg)" in source and "_print_held(" in source, name
