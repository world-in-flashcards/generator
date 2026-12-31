"""`src/safewrite.py`: one retrying write for every committed table.

Google Drive briefly refuses a file it is uploading (EINVAL, 2026-10-03). The helper retries the
open, and every table writer goes through it with the bytes it wrote before.
"""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path

import pytest

from src import discard, questions, safewrite

SRC = Path(__file__).resolve().parents[1] / "src"


def _refusing(monkeypatch, times: int):
    """Make the first ``times`` write-opens raise EINVAL, as a locked file does."""
    real, calls = io.open, []

    def flaky(file, mode="r", *args, **kwargs):
        if ("w" in mode or "a" in mode) and len(calls) < times:
            calls.append(file)
            raise OSError(22, "Invalid argument")
        return real(file, mode, *args, **kwargs)

    monkeypatch.setattr(io, "open", flaky)
    return calls


def test_two_refused_opens_then_success_waits_in_order(tmp_path, monkeypatch):
    path, waits = tmp_path / "t.tsv", []
    calls = _refusing(monkeypatch, 2)
    safewrite.write_text(path, "a\nb\n", sleep=waits.append)
    assert len(calls) == 2
    assert waits == list(safewrite.WRITE_RETRIES[:2])
    assert path.read_bytes() == b"a\nb\n"


def test_the_last_retry_re_raises(tmp_path, monkeypatch):
    path, waits = tmp_path / "t.tsv", []
    calls = _refusing(monkeypatch, 99)
    with pytest.raises(OSError):
        safewrite.write_text(path, "x", sleep=waits.append)
    assert waits == list(safewrite.WRITE_RETRIES)
    assert len(calls) == len(safewrite.WRITE_RETRIES) + 1
    assert not path.exists()


def test_append_retries_too(tmp_path, monkeypatch):
    path, waits = tmp_path / "t.tsv", []
    path.write_bytes(b"a\n")
    _refusing(monkeypatch, 1)
    safewrite.append_text(path, "b\n", sleep=waits.append)
    assert path.read_bytes() == b"a\nb\n" and waits == [safewrite.WRITE_RETRIES[0]]


def test_a_discard_rewriting_sources_tsv_retries_a_refused_open(tmp_path, monkeypatch):
    path, waits = tmp_path / "sources.tsv", []
    path.write_bytes("﻿file\tsource\r\nA-f1.png\thttps://a\r\nB-f1.png\thttps://b\r\n".encode("utf-8"))
    monkeypatch.setattr(safewrite.time, "sleep", waits.append)
    calls = _refusing(monkeypatch, 1)
    assert discard.drop_attribution_lines(tmp_path, ["A-f1.png"]) == {"A-f1.png": "A-f1.png\thttps://a\r\n"}
    assert len(calls) == 1 and waits == [safewrite.WRITE_RETRIES[0]]
    assert path.read_bytes() == "﻿file\tsource\r\nB-f1.png\thttps://b\r\n".encode("utf-8")


def test_a_bom_and_crlf_survive_text_file(tmp_path):
    path = tmp_path / "t.tsv"
    with safewrite.text_file(path, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")                 # csv's own CRLF
        writer.writerow(["code", "name"])
        writer.writerow(["SE", "Sverige å"])
    assert path.read_bytes() == "﻿code\tname\r\nSE\tSverige å\r\n".encode("utf-8")


def test_an_exception_inside_text_file_writes_nothing(tmp_path):
    path = tmp_path / "t.tsv"
    path.write_bytes(b"keep\n")
    with pytest.raises(RuntimeError):
        with safewrite.text_file(path, encoding="utf-8-sig") as handle:
            handle.write("half")
            raise RuntimeError("boom")
    assert path.read_bytes() == b"keep\n"


def test_questions_write_is_byte_identical_to_the_direct_write(tmp_path):
    rows = [questions.Question(code="US-WA", field="flag1", question="Which flag?", candidates=("a", "b"),
                               source="reading", opened="2026-10-03", verdict="", note="å note")]
    path = tmp_path / "questions.tsv"
    questions.write(path, rows)
    direct = tmp_path / "direct.tsv"
    with io.open(direct, "w", encoding="utf-8-sig", newline="") as handle:       # how it was written
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(questions.COLUMNS)
        writer.writerow(["US-WA", "flag1", "Which flag?", questions.SEPARATOR.join(["a", "b"]), "reading",
                         "2026-10-03", "", "å note"])
    assert path.read_bytes() == direct.read_bytes()
    assert path.read_bytes().startswith(b"\xef\xbb\xbf") and b"\r" not in path.read_bytes()
    assert questions.load(path) == rows


def test_questions_write_survives_a_locked_file(tmp_path, monkeypatch):
    path = tmp_path / "questions.tsv"
    _refusing(monkeypatch, 1)
    monkeypatch.setattr(safewrite.time, "sleep", lambda s: None)
    questions.write(path, [])
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")


# Writers of the committed tables (`assets/`, `level0_sources.toml`): none opens its file itself.
TABLE_WRITERS = ["cli", "commons", "discard", "government", "infobox", "lakesurvey", "level0_derive",
                 "maskpropose", "maskreview", "noimage", "notedata", "outdated", "questions", "reading",
                 "reattribute", "research", "statusfile", "textmask"]


@pytest.mark.parametrize("module", TABLE_WRITERS)
def test_a_table_writer_does_not_open_its_own_file_for_writing(module):
    direct = re.compile(r"""\bopen\([^)\n]*["'](?:w|wt)["']""")
    lines = (SRC / f"{module}.py").read_text(encoding="utf-8").splitlines()
    hits = [i for i, line in enumerate(lines, 1) if direct.search(line) and "Image.open" not in line]
    assert not hits, f"{module}.py opens a file for writing itself at line(s) {hits}: use src/safewrite.py"


def test_a_published_table_refuses_process_text_and_nothing_is_written(monkeypatch):
    """A write to `assets/notes/` (not `held/`) holding an issue reference or a private pointer raises, naming the
    line, before the file is opened (ruled 2026-11-17 by Jens Nordmark (@nordmarj): `#why` states the content, never
    the development process)."""
    opened, real = [], io.open

    def guarded(file, mode="r", *args, **kwargs):
        if "w" in mode or "a" in mode:
            opened.append(file)
            pytest.fail(f"opened {file} for writing")
        return real(file, mode, *args, **kwargs)

    monkeypatch.setattr(io, "open", guarded)
    notes = safewrite.NOTES_ROOT
    for text in ("code\t#why\nAB-C\truled under #33\n", "code\t#why\nAB-C\tsee [i62]\n",
                 "code\t#why\nAB-C\thttps://github.com/nordmarj/geo-deck-generator/issues/15#x\n",
                 "code\t#why\nAB-C\thttps://github.com/nordmarj/geo-deck-generator/blob/main/README.md\n",
                 "code\t#why\nAB-C\thttps://github.com/world-in-flashcards/generator/issues/2\n",
                 "code\t#why\nAB-C\thttps://github.com/world-in-flashcards/generator/blob/master/src/cli.py\n",
                 "code\t#why\nAB-C\thttps://github.com/world-in-flashcards/workshop/blob/master/PLAN.md\n",
                 "code\t#why\nAB-C\thttps://claude.ai/code/artifact/1234\n"):
        with pytest.raises(safewrite.ProcessText, match="line 2"):
            safewrite.write_text(notes / "x.tsv", text)
        with pytest.raises(safewrite.ProcessText):
            safewrite.append_text(notes / "x.tsv", text)
    assert opened == []


def test_no_reference_and_unpublished_paths_write_as_before(tmp_path):
    text = "code\t#why\nAB-C\tcolour #7a7a7a; a&#39;s; page.html#12; #1018x; #why and #note; https://example.org/issues/4\n"
    assert safewrite.process_lines(text) == []
    notes = safewrite.NOTES_ROOT
    bad = "code\t#why\nAB-C\truled under #33\n"
    for path in (notes / "held" / "x.tsv", notes / "x.json", tmp_path / "x.tsv"):
        assert not safewrite.published(path)
    assert safewrite.published(notes / "x.tsv") and safewrite.published(notes / "status.toml")
    safewrite.write_text(tmp_path / "x.tsv", bad)
    assert (tmp_path / "x.tsv").read_text(encoding="utf-8") == bad


def test_a_column_that_is_no_prose_is_not_read():
    """An entity's GUID may hold `#4` (`H-922(Q+#4`): no reference, so `keys --mint` can still write entities.tsv."""
    text = "key\tcode\tguid\tstatus\t#note\nT000590\tCHN\tH-922(Q+#4\tlive\tminted 2026-10-20\n"
    assert safewrite.process_lines(text) == []
    assert safewrite.process_lines(text.replace("minted", "minted (#4)")) == [(2, "#4")]


def test_an_append_reads_the_existing_header(monkeypatch, tmp_path):
    """An appended entities row carries its GUID: the file's own header says which column to leave unread."""
    table = tmp_path / "entities.tsv"
    table.write_text("key\tcode\tguid\tstatus\t#note\n", encoding="utf-8")
    monkeypatch.setattr(safewrite, "published", lambda path: True)
    safewrite.append_text(table, "T000590\tCHN\tH-922(Q+#4\tlive\tminted 2026-10-20\n")
    with pytest.raises(safewrite.ProcessText, match="line 1"):
        safewrite.append_text(table, "T000591\tCHN\tabc\tlive\tminted (#4)\n")
    assert table.read_text(encoding="utf-8").count("\n") == 2


@pytest.mark.parametrize("reason", ["#12 pilot: the governorship's page about its logo", "looked at (wave 4)",
                                    "batch-1 phase B (§5a) candidate", "run C: ruled", "noflag_africa: any flag?",
                                    "ibx_research: what this file is", "a candidate for the owner's look"])
def test_a_mirror_indexs_reason_may_not_name_the_work_it_was_read_in(reason):
    with pytest.raises(safewrite.ProcessText):
        safewrite.refuse_reason(reason)


@pytest.mark.parametrize("reason", ["", "the governorship's page about its logo", "cited in a #why entry of 2026-11-29",
                                    "census 2011, table B-16", "ruled 2026-10-20 by Jens Nordmark (@nordmarj)",
                                    "the flag act, § 4"])
def test_a_reason_that_says_what_the_page_is_for_passes(reason):
    safewrite.refuse_reason(reason)


@pytest.mark.parametrize("words", [
    "`P31 instance of` (reports/wikidata.json, written 2026-09-26)", "as stored in data/wikidata/second_level/FRA/raw",
    "src/qualify.py derives none", "from (file://D:\\site\\ustav.htm)", "as '--fill-capital-native' writes it",
    "written by `geo-deck --reject` on 2026-09-27", "robots.txt bars ClaudeBot", "robots.txt allows Claude-User",
    "the packet PNG", "ruled on the contact sheets", "written by the run-C applier", "the staged flag is blue"])
@pytest.mark.parametrize("name, column", [(name, c) for name, cols in safewrite.REASONS.items() for c in sorted(cols)])
def test_a_cards_reason_names_no_file_of_ours_and_no_step_of_the_work(name, column, words):
    path = safewrite.NOTES_ROOT / name
    with io.open(path, encoding="utf-8-sig", newline="") as handle:
        header = handle.readline().rstrip("\r\n")
    row = "\t".join(words if c == column else "" for c in header.split("\t"))
    for text, whole in ((f"{header}\n{row}\n", True), (f"{row}\n", False)):      # a whole table, and an appended row
        with pytest.raises(safewrite.ProcessText):
            safewrite.refuse_process_text(path, text, whole=whole)


@pytest.mark.parametrize("words", [
    "historians led by Jean-Claude Duverget", "Grand Master Claude de la Sengle", "a coup was staged in 1969",
    "https://example.org/assets/data/flag.svg and https://example.org/?p=src/a", "recorded in rejected.tsv",
    "By hand, by an agent; nobody has checked it", "/ʁe.py.blik sɑ̃.tʁa.fʁi.kɛn/", "read from data:ede83834e27b4681"])
def test_a_reason_that_states_its_source_passes(words):
    safewrite.refuse_process_text(safewrite.NOTES_ROOT / "regions.tsv", f"code\t#why\nFI-18\tnote: {words}\n")


def test_the_published_reasons_hold_no_such_words():
    for name in safewrite.REASONS:
        path = safewrite.NOTES_ROOT / name
        assert safewrite.published_lines(path, path.read_text(encoding="utf-8-sig")) == []
