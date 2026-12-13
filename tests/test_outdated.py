"""An imported image is replaced only on evidence it is outdated, and only on a ruling."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image

from src import assets, infobox, outdated, questions, reattribute, wikidata

RED = reattribute.thumbnail(Image.new("RGB", (60, 40), (200, 16, 46)))
BLUE = reattribute.thumbnail(Image.new("RGB", (60, 40), (0, 56, 168)))


def box(code, role, file):
    return infobox.Comparison(code, role, "", file, infobox.AGREE, "x")


def run(table, records, rows, images, thumbs):
    return outdated.find(table, records, rows, {}, thumbs.get, images.get, reattribute.MATCH_AT)


TABLE = {"NRU-e1.png": {"source": "https://en.wikipedia.org/wiki/File:Coat_of_arms_of_Nauru.svg"}}


def test_an_image_differing_from_a_file_both_sources_agree_on_is_a_candidate():
    records = {"NRU": wikidata.Record("NRU", "NRU", arms=("Coat of arms of Nauru (2020).svg",))}
    got = run(TABLE, records, [box("NRU", "arms", "Coat of arms of Nauru (2020).svg")],
              {"NRU-e1.png": RED}, {"Coat of arms of Nauru (2020).svg": BLUE})
    assert [(c.file, c.field, c.current) for c in got] == [
        ("NRU-e1.png", "emblem1", "Coat of arms of Nauru (2020).svg")]


def test_one_source_alone_is_not_evidence():
    records = {"NRU": wikidata.Record("NRU", "NRU", arms=("Coat of arms of Nauru (2020).svg",))}
    got = run(TABLE, records, [box("NRU", "arms", "Some other file.svg")],
              {"NRU-e1.png": RED}, {"Coat of arms of Nauru (2020).svg": BLUE})
    assert got == []


def test_the_same_picture_under_another_filename_is_not_outdated():
    # The Swiss cantons' "matt" arms against the newer files: one design, differently drawn.
    records = {"NRU": wikidata.Record("NRU", "NRU", arms=("New.svg",))}
    got = run(TABLE, records, [box("NRU", "arms", "New.svg")], {"NRU-e1.png": RED}, {"New.svg": RED})
    assert got == []


def test_replace_is_a_verdict_a_person_can_write(tmp_path):
    # `replace` is read off questions.tsv by `--replace-outdated`; a misspelt verdict is
    # refused when the file is read, never taken for an open question.
    path = tmp_path / "questions.tsv"
    header = "\t".join(questions.COLUMNS) + "\n"
    path.write_text(header + "NRU\temblem1\tOutdated?\t\t\t2026-09-14\treplace\t\n", encoding="utf-8")
    assert [q.verdict for q in questions.load(path)] == [questions.REPLACE]
    path.write_text(header + "NRU\temblem1\tOutdated?\t\t\t2026-09-14\treplaced\t\n", encoding="utf-8")
    with pytest.raises(questions.QuestionsError) as refused:
        questions.load(path)
    assert ["'replaced'" in problem for problem in refused.value.problems] == [True]


def test_replacing_rewrites_the_row_and_says_what_it_replaced(tmp_path):
    (tmp_path / "NRU-e1.png").write_bytes(b"old")
    with io.open(tmp_path / assets.ATTRIBUTION_FILE, "w", encoding="utf-8-sig", newline="") as fh:
        fh.write("file\tsource\tlicence\tcredit\tnote\tkeyline\n"
                 "NRU-e1.png\thttps://commons.wikimedia.org/wiki/File:Coat_of_arms_of_Nauru.svg\tPD\tx\t\t\n")
    fetched = tmp_path / "download.svg"
    fetched.write_text("<svg/>", encoding="utf-8")
    c = outdated.Candidate("NRU-e1.png", "NRU", "arms", "Coat of arms of Nauru.svg",
                           "Coat of arms of Nauru (2020).svg", 50.4)
    page = {"page": "https://commons.wikimedia.org/wiki/File:Coat_of_arms_of_Nauru_(2020).svg",
            "licence": "Public domain", "credit": "Government of Nauru"}
    new = outdated.replace(tmp_path, c, fetched, page, "2026-09-14")
    assert new.name == "NRU-e1.svg" and new.exists() and not (tmp_path / "NRU-e1.png").exists()
    row = assets.load_attribution(tmp_path)["NRU-e1.svg"]
    assert row["source"] == page["page"] and row["credit"] == "Government of Nauru"
    assert "Coat_of_arms_of_Nauru.svg" in row["note"] and "questions.tsv" in row["note"]


def test_a_current_file_already_in_another_slot_is_not_outdated():
    # Delaware: the seal is emblem1 and the coat of arms emblem2; Wikidata's P94 is the arms.
    table = {"US-DE-e1.png": {"source": "https://en.wikipedia.org/wiki/File:Seal_of_Delaware.svg"},
             "US-DE-e2.png": {"source": "https://en.wikipedia.org/wiki/File:Coat_of_arms_of_Delaware.svg"}}
    records = {"US-DE": wikidata.Record("US-DE", "US-DE", arms=("Coat of arms of Delaware.svg",))}
    got = run(table, records, [box("US-DE", "arms", "Coat of arms of Delaware.svg")],
              {"US-DE-e1.png": RED, "US-DE-e2.png": BLUE}, {"Coat of arms of Delaware.svg": BLUE})
    assert got == []


def test_a_ruling_already_carried_out_is_not_carried_out_again():
    c = outdated.Candidate("IRL.23_1-e1.png", "IRL.23_1", "arms", "Waterford coa.png",
                           "County Waterford Coat of Arms.png", 52.2)
    done = {"IRL.23_1-e1.png": {"note": "replaced 2026-09-14 by `geo-deck --replace-outdated` on a ruling"}}
    fresh = {"IRL.23_1-e1.png": {"note": ""}}
    added = {"US-OH-e1.png": {"note": ""},
             "US-OH-e2.svg": {"note": "added 2026-09-14 by `geo-deck --replace-outdated` on a ruling of `both`"}}
    assert outdated.already_done(done, c)
    assert not outdated.already_done(fresh, c)
    assert outdated.already_done(added, outdated.Candidate("US-OH-e1.png", "US-OH", "arms", "Seal.svg",
                                                           "Coat of arms of Ohio.svg", 62.5))


def test_a_replace_no_outdated_candidate_covers_takes_the_persons_choice(tmp_path):
    # The checked copy arrived with its legend blanked, and its source is the very file
    # that replaces it, so no age difference raises it. Vermont's arms sit in emblem2.
    from src.commons import FIELD_ROLE
    table = {"US-CO-e1.png": {"source": "https://commons.wikimedia.org/wiki/File:Seal_of_Colorado.svg"},
             "US-VT-e2.png": {"source": "https://en.wikipedia.org/wiki/File:Coat_of_arms_of_Vermont.svg"},
             "US-KY-e1.png": {"source": "x"},
             "US-LA-e1.svg": {"note": "replaced 2026-10-07 by `geo-deck --replace-outdated` on a ruling"}}
    ruled = {("US-CO", "emblem1"): "replace", ("US-VT", "emblem2"): "replace",
             ("US-KY", "emblem1"): "replace", ("US-LA", "emblem1"): "replace",
             ("US-AK", "flag1"): "replace"}
    choices = {("US-CO", "arms"): ("Seal of Colorado.svg", ""),
               ("US-VT", "seal"): ("Coat of arms of Vermont.svg", ""),
               ("US-LA", "arms"): ("Seal of Louisiana.svg", ""),
               ("US-AK", "flag"): ("Flag of Alaska.svg", "")}
    todo, skipped = outdated.chosen_replacements(ruled, choices, table, FIELD_ROLE)
    assert [(f, c.file, c.current) for f, c in todo] == [
        ("emblem1", "US-CO-e1.png", "Seal of Colorado.svg"),
        ("emblem2", "US-VT-e2.png", "Coat of arms of Vermont.svg")]
    assert [line.split(":")[0] for line in skipped] == ["US-AK flag1", "US-KY emblem1", "US-LA emblem1"]
    assert "no checked file" in skipped[0] and "no person's" in skipped[1] and "done already" in skipped[2]


def test_a_chosen_replacement_says_why_and_keeps_the_done_mark(tmp_path):
    from src.assets import ATTRIBUTION_FILE
    (tmp_path / "US-OR-f1.png").write_bytes(b"old")
    (tmp_path / ATTRIBUTION_FILE).write_text(
        "file\tsource\tlicence\tcredit\tnote\tkeyline\nUS-OR-f1.png\thttps://x/Flag_of_Oregon.svg\t\t\t\tno\n",
        encoding="utf-8-sig")
    fetched = tmp_path / "fetched.svg"
    fetched.write_bytes(b"<svg/>")
    c = outdated.Candidate("US-OR-f1.png", "US-OR", "flag", "https://x/Flag_of_Oregon.svg", "Flag of Oregon.svg", None)
    reason = outdated.CHOSEN_REASON.format(current=c.current)
    new = outdated.replace(tmp_path, c, fetched, {"page": "https://commons/Flag_of_Oregon.svg", "licence": "PD"},
                           "2026-10-07", reason=reason)
    assert new.name == "US-OR-f1.svg" and not (tmp_path / "US-OR-f1.png").exists()
    row = assets.load_attribution(tmp_path)["US-OR-f1.svg"]
    assert outdated.DONE_MARK in row["note"] and "legend blanked" in row["note"]
    assert "outdated; Wikidata" not in row["note"] and row["keyline"] == ""
