"""Carrying out a `reject` ruling on a staged picture: the four tables, and every refusal.

Each case here is one of the states measured on the real staging folder - the seal no regex
could name, the cell no infobox report covers, the checked asset a ruling must never touch, the
`no_image.tsv` ruling that must not be written while a file still fills the role - so a test
failing here means one of those has come back.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

import pytest

from src import discard, infobox, noimage, safewrite
from src import questions as questions_mod
from src import datasets

SOURCES = ("file", "source", "licence", "credit", "note", "keyline")


def stage(directory: Path, files: dict[str, str], note="fetched from Wikidata's P41/P94"):
    """Write staged files and the `sources.tsv` rows a fetch would have written beside them."""
    directory.mkdir(parents=True, exist_ok=True)
    for name, commons in files.items():
        (directory / name).write_bytes(b"picture")
    with io.open(directory / "sources.tsv", "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(SOURCES)
        for name, commons in files.items():
            writer.writerow([name, f"https://commons.wikimedia.org/wiki/File:{commons}",
                             "Public domain", "", note, ""])


def rows(directory: Path) -> list[str]:
    with io.open(directory / "sources.tsv", encoding="utf-8-sig") as handle:
        return [line.split("\t")[0] for line in handle.read().splitlines()[1:] if line.strip()]


@pytest.fixture()
def world(tmp_path):
    """A checked layer, a staging folder and a notes directory - the three the command spans."""
    checked, staging, notes = tmp_path / "assets", tmp_path / "commons", tmp_path / "notes"
    checked.mkdir()
    notes.mkdir()
    (notes / "regions.tsv").write_text("code\n", encoding="utf-8")
    stage(staging, {"TLS.1_1-e1.png": "Aileu municipio.png",
                    "SOM.12_1-f1.svg": "Flag of Puntland.svg",
                    "US-OH-e2.svg": "Seal of Ohio.svg"})
    return checked, staging, notes


def decide(world, ruling, **kwargs):
    checked, staging, _ = world
    return discard.decide(ruling, layers=[checked, staging], staging=[staging], **kwargs)


# --- the seal, the `-e2` role ------------------------------------------------------


def test_a_seal_is_reachable_by_a_ruling_now(world):
    """A seal is the `-e2` role, and every regex here must name it: a regex that left it out
    would leave every staged seal (111 measured) to be discarded by hand."""
    decision = decide(world, discard.Ruling("US-OH", "emblem2", reason="a logo, not a seal"))
    assert decision.state == discard.STATE_REMOVE
    assert decision.role == "seal"
    assert [p.name for p in decision.files] == ["US-OH-e2.svg"]
    assert decision.filename == "Seal of Ohio.svg"


def test_every_role_suffix_parses_back_to_its_role():
    assert infobox.parse_staged_name("US-OH-e2.svg", None) == ("US-OH", "seal")
    assert infobox.parse_staged_name("MT-24-e1.jpg", None) == ("MT-24", "arms")
    assert infobox.parse_staged_name("TLS.1_1-f1.png", None) == ("TLS.1_1", "flag")
    # The comparison still reads only the two roles it can compare.
    assert infobox.parse_staged_name("US-OH-e2.svg", infobox.COMPARED_ROLES) is None
    assert infobox.parse_staged_name("index.json", None) is None


# --- what it refuses --------------------------------------------------------------


def test_a_checked_asset_is_never_this_commands_to_discard(world):
    checked, staging, _ = world
    (checked / "SOM.12_1-f1.png").write_bytes(b"sourced by a person")
    (staging / "SOM.12_1-f1.svg").unlink()
    decision = decide(world, discard.Ruling("SOM.12_1", "flag1", reason="x"))
    assert decision.state == discard.STATE_REFUSED
    assert "checked layer" in decision.refusal and "SOM.12_1-f1.png" in decision.refusal
    assert (checked / "SOM.12_1-f1.png").exists()


def test_a_config_naming_the_checked_layer_as_staging_is_refused(tmp_path):
    with pytest.raises(discard.DiscardProblem, match="never deletes from assets/media"):
        discard.staging_folders(tmp_path / "assets", [tmp_path / "commons", tmp_path / "assets"])


def test_a_code_with_nothing_staged_and_no_ruling_is_a_typo_not_a_ruling(world):
    decision = decide(world, discard.Ruling("TLS.99_1", "emblem1", reason="x"))
    assert decision.state == discard.STATE_REFUSED
    assert "no staged arms" in decision.refusal
    # And nothing is proposed for `no_image.tsv`, which is the damaging half of a typo.
    assert discard.no_image_rows([decision], "2026-09-17") == []


def test_a_verdict_that_is_not_reject_keeps_the_file(world):
    for verdict in ("not-a-problem", "resolved", "deferred", "both"):
        decision = decide(world, discard.Ruling("TLS.1_1", "emblem1", reason="x"),
                          verdicts={("TLS.1_1", "emblem1"): verdict})
        assert decision.state == discard.STATE_REFUSED, verdict
        assert verdict in decision.refusal


def test_a_field_that_is_not_a_picture_field_is_refused(world):
    decision = decide(world, discard.Ruling("TLS.1_1", "capitalEng", reason="x"))
    assert decision.state == discard.STATE_REFUSED
    assert "not a picture field" in decision.refusal


def test_a_staged_file_with_no_attribution_row_is_refused(world):
    _, staging, _ = world
    (staging / "AAA.1_1-f1.png").write_bytes(b"picture")
    decision = decide(world, discard.Ruling("AAA.1_1", "flag1", reason="x"))
    assert decision.state == discard.STATE_REFUSED
    assert "no attribution row" in decision.refusal


def test_no_image_without_a_source_url_is_refused_before_anything_is_written(world):
    # `noimage.load` refuses a row with no http in `source`, so writing one would make the next
    # read of the committed table fail - a worse failure than refusing here.
    decision = decide(world, discard.Ruling("TLS.1_1", "emblem1", reason="x", no_image=True))
    assert decision.state == discard.STATE_REFUSED
    assert "--source" in decision.refusal


# --- a file always outranks a ruling ----------------------------------------------


def test_a_no_image_ruling_is_withheld_while_any_layer_still_fills_the_role(world):
    checked, staging, _ = world
    (checked / "TLS.1_1-e1.png").write_bytes(b"sourced by a person")
    decision = decide(world, discard.Ruling("TLS.1_1", "emblem1", reason="a map poster",
                                            source="https://example.org/tls", no_image=True))
    assert decision.state == discard.STATE_REMOVE           # the removal still happens
    assert decision.rule_no_image is False
    assert decision.outranked_by is not None
    assert discard.no_image_rows([decision], "2026-09-17") == []


def test_a_no_image_ruling_is_written_where_the_role_is_then_empty(world):
    decision = decide(world, discard.Ruling("TLS.1_1", "emblem1", reason="a map poster",
                                            source="https://example.org/tls", no_image=True))
    assert decision.rule_no_image is True
    row = discard.no_image_rows([decision], "2026-09-17")[0]
    assert (row["code"], row["role"]) == ("TLS.1_1", "emblem")
    assert row["source"] == "https://example.org/tls"
    assert discard.NO_IMAGE_MARKER in row["#note"]
    assert safewrite.WORK_RX.search(row["#note"]) is None          # `no_image.tsv` is published


def test_a_role_already_ruled_is_not_ruled_twice(world):
    decision = decide(world, discard.Ruling("TLS.1_1", "emblem1", reason="x",
                                            source="https://example.org", no_image=True),
                      ruled_no_image={("TLS.1_1", "emblem")})
    assert decision.rule_no_image is False


# --- the ruling a removal in an earlier run never wrote ---------------------------


def test_an_already_rejected_role_can_still_be_ruled_to_have_none(world):
    # The ruling is a fact about the region, not about the file, so it does not depend on the
    # file still being there to delete. Eight flags discarded on 2026-09-17 without `--no-image`
    # left six regions counting as gaps rather than as decided.
    decision = decide(world, discard.Ruling("BVT", "flag1", reason="it flies Norway's",
                                            source="https://example.org/bvt", no_image=True),
                      rejected=[("BVT", "flag", "Flag of Norway.svg")])
    assert decision.state == discard.STATE_ALREADY
    assert decision.rule_no_image is True
    [row] = discard.no_image_rows([decision], "2026-09-18")
    assert (row["code"], row["role"], row["source"]) == ("BVT", "flag", "https://example.org/bvt")
    # The note tells the two cases apart: nothing was removed in *this* run.
    assert "had already been removed and is recorded in" in row["#note"]
    assert "Flag of Norway.svg" in row["#note"]


def test_an_already_rejected_role_a_layer_still_fills_is_not_ruled(world):
    # A file outranks a ruling, and that has to hold on this path too: GUF's staged national
    # flag went, but `assets/media` still has French Guiana's own.
    checked, _, _ = world
    (checked / "GUF-f1.png").write_bytes(b"sourced by a person")
    decision = decide(world, discard.Ruling("GUF", "flag1", reason="it flies France's",
                                            source="https://example.org/guf", no_image=True),
                      rejected=[("GUF", "flag", "Flag of France.svg")])
    assert decision.state == discard.STATE_ALREADY
    assert decision.rule_no_image is False
    assert decision.outranked_by is not None
    assert discard.no_image_rows([decision], "2026-09-18") == []


def test_an_already_rejected_role_already_ruled_is_not_ruled_twice(world):
    decision = decide(world, discard.Ruling("BVT", "flag1", reason="x",
                                            source="https://example.org", no_image=True),
                      rejected=[("BVT", "flag", "Flag of Norway.svg")],
                      ruled_no_image={("BVT", "flag")})
    assert decision.state == discard.STATE_ALREADY and decision.rule_no_image is False


def test_an_already_rejected_role_without_no_image_still_does_nothing(world):
    decision = decide(world, discard.Ruling("BVT", "flag1", reason="x"),
                      rejected=[("BVT", "flag", "Flag of Norway.svg")])
    assert decision.state == discard.STATE_ALREADY and decision.rule_no_image is False
    assert discard.no_image_rows([decision], "2026-09-18") == []


# --- carrying it out --------------------------------------------------------------


def carry_out(world, decisions, today="2026-09-17"):
    _, staging, notes = world
    table = infobox.table_path(notes / "regions.tsv")
    discard.remove_files(decisions)
    infobox.record_rejections(table, discard.rejected_rows(decisions, today), None)
    existing = questions_mod.load(notes / questions_mod.FILE)
    questions_mod.write(notes / questions_mod.FILE, discard.stamped(existing, decisions, today))
    return table


def test_the_file_its_attribution_row_the_table_and_the_question_all_move_together(world):
    _, staging, notes = world
    decision = decide(world, discard.Ruling("TLS.1_1", "emblem1",
                                            reason="a cartographic map poster, not an emblem"))
    table = carry_out(world, [decision])
    assert not (staging / "TLS.1_1-e1.png").exists()
    assert rows(staging) == ["SOM.12_1-f1.svg", "US-OH-e2.svg"]
    record = infobox.load_rejected(table, None)[0]
    assert record["reason"] == "a cartographic map poster, not an emblem"   # not a constant
    assert ("TLS.1_1", "arms", "Aileu municipio.png") in infobox.rejected_files(table, None)
    question = questions_mod.load(notes / questions_mod.FILE)[0]
    assert (question.code, question.field, question.verdict) == ("TLS.1_1", "emblem1", "reject")
    assert question.source == discard.SOURCE
    assert discard.CARRIED in question.note and "Aileu municipio.png" in question.note


def test_the_evidence_reaches_both_tables_that_outlive_the_file(world):
    decision = decide(world, discard.Ruling(
        "TLS.1_1", "emblem1", reason="a map poster",
        evidence="ruled `reject` by the user 2026-09-17 under the fair-use ruling"))
    table = carry_out(world, [decision])
    assert infobox.load_rejected(table, None)[0]["evidence"] == \
        "ruled `reject` by the user 2026-09-17 under the fair-use ruling"
    note = questions_mod.load(Path(table).with_name(questions_mod.FILE))[0].note
    assert note.startswith("ruled `reject` by the user 2026-09-17 under the fair-use ruling")
    assert discard.CARRIED in note


def test_the_reason_reaches_the_table_that_outlives_the_question(world):
    """The reason is the ruling's own: one boilerplate sentence (37 of 39 rows once read the same) says
    neither why Ireland's GAA colours went nor why a street-sign photograph did."""
    decision = decide(world, discard.Ruling("SOM.12_1", "flag1",
                                            reason="Puntland's flag, not Nugaal's"))
    table = carry_out(world, [decision])
    record = infobox.load_rejected(table, None)[0]
    assert record["reason"] == "Puntland's flag, not Nugaal's"
    assert record["reason"] != infobox.REASON_REJECTED
    assert "commons" in record["evidence"]          # where it was removed from
    assert "Wikidata" in record["evidence"]         # how it had been staged


def test_a_second_run_removes_nothing_records_nothing_and_stamps_nothing_twice(world):
    _, staging, notes = world
    first = decide(world, discard.Ruling("TLS.1_1", "emblem1", reason="a map poster"))
    table = carry_out(world, [first])
    before = (notes / questions_mod.FILE).read_text(encoding="utf-8-sig")
    rejected = infobox.rejected_files(table, None)
    again = decide(world, discard.Ruling("TLS.1_1", "emblem1", reason="a map poster"),
                   rejected=rejected)
    assert again.state == discard.STATE_ALREADY
    carry_out(world, [again])
    assert len(infobox.load_rejected(table, None)) == 1
    assert (notes / questions_mod.FILE).read_text(encoding="utf-8-sig") == before


def test_a_file_that_came_back_is_removed_again_and_stamped_once(world):
    # A fetch that had not yet read the ruling table stages it a second time.
    _, staging, notes = world
    table = carry_out(world, [decide(world, discard.Ruling("TLS.1_1", "emblem1", reason="poster"))])
    stage(staging, {"TLS.1_1-e1.png": "Aileu municipio.png"})
    again = decide(world, discard.Ruling("TLS.1_1", "emblem1", reason="poster"),
                   rejected=infobox.rejected_files(table, None))
    assert again.state == discard.STATE_REMOVE
    carry_out(world, [again])
    assert not (staging / "TLS.1_1-e1.png").exists()
    assert len(infobox.load_rejected(table, None)) == 1
    question = questions_mod.load(notes / questions_mod.FILE)[0]
    assert question.note.count(discard.CARRIED) == 1


def test_a_standing_verdict_does_not_reach_a_different_file_staged_since(world):
    # MT-24 (2026-09-27): the ruling removed a road-sign photograph, and the fetch then staged the
    # infobox's own file - Lija's arms, the candidate the ruling preferred. A rerun of every
    # standing verdict must leave that file; the same file staged back is still removed.
    _, staging, _ = world
    table = carry_out(world, [decide(world, discard.Ruling("TLS.1_1", "emblem1", reason="poster"))])
    rejected = infobox.rejected_files(table, None)
    stage(staging, {"TLS.1_1-e1.png": "Coat of arms of Aileu.png"})
    standing = decide(world, discard.Ruling("TLS.1_1", "emblem1", reason="poster", standing=True),
                      rejected=rejected)
    assert standing.state == discard.STATE_ALREADY
    assert standing.other == infobox.normalise("Coat of arms of Aileu.png")
    assert (staging / "TLS.1_1-e1.png").exists()
    # Named on the command line, it is a new ruling about the file there now.
    named = decide(world, discard.Ruling("TLS.1_1", "emblem1", reason="also wrong"), rejected=rejected)
    assert named.state == discard.STATE_REMOVE
    stage(staging, {"TLS.1_1-e1.png": "Aileu municipio.png"})
    back = decide(world, discard.Ruling("TLS.1_1", "emblem1", reason="poster", standing=True),
                  rejected=rejected)
    assert back.state == discard.STATE_REMOVE


def test_an_existing_question_keeps_its_wording_its_date_and_its_note(world):
    _, _, notes = world
    questions_mod.write(notes / questions_mod.FILE, [questions_mod.Question(
        code="TLS.1_1", field="emblem1", question="the staged emblem is a map poster",
        candidates=("Aileu municipio.png",), source="images", opened="2026-09-16",
        verdict=questions_mod.REJECT, note="ruled `reject` by the user 2026-09-16 under the fair-use ruling")])
    decision = decide(world, discard.Ruling("TLS.1_1", "emblem1", reason="a map poster"))
    carry_out(world, [decision])
    question = questions_mod.load(notes / questions_mod.FILE)[0]
    assert question.opened == "2026-09-16"
    assert question.question == "the staged emblem is a map poster"
    assert question.note.startswith("ruled `reject` by the user 2026-09-16 under the fair-use ruling")
    assert question.verdict == questions_mod.REJECT      # still a standing instruction


# --- the render cache -------------------------------------------------------------


def test_the_render_of_a_removed_picture_is_named_for_pruning_masked_and_unmasked(world):
    decision = decide(world, discard.Ruling("TLS.1_1", "emblem1", reason="x"))
    # Every file a build may have drawn for the slot: the masked copy, its twin, its overlay, in either format.
    assert decision.renders == tuple(f"TLS.1_1-e1{v}.{ext}" for ext in ("png", "webp") for v in ("", "u", "o"))


def test_a_lone_seal_is_pruned_under_the_slot_the_card_actually_uses(world):
    # `find_layered` promotes a lone `-e2` to emblem1 ("if there's only a seal use it as
    # emblem1"), so asking for the `-e2` basename would leave the real render behind.
    decision = decide(world, discard.Ruling("US-OH", "emblem2", reason="x"))
    assert decision.renders == tuple(f"US-OH-e1{v}.{ext}" for ext in ("png", "webp") for v in ("", "u", "o"))


def test_forgetting_a_render_drops_the_file_and_its_index_entry(tmp_path):
    from src.codes import parse_one
    from src.media import MediaCache

    cache = MediaCache(tmp_path, "fingerprint")
    (tmp_path / "TLS.1_1-e1.png").write_bytes(b"render")
    cache.record("TLS.1_1-e1.png", parse_one("TLS.1_1"), {"width": 1})
    assert cache.forget(["TLS.1_1-e1.png", "TLS.1_1-e1u.png"]) == ["TLS.1_1-e1.png"]
    cache.flush()
    assert not (tmp_path / "TLS.1_1-e1.png").exists()
    assert "TLS.1_1-e1.png" not in (tmp_path / "index.json").read_text(encoding="utf-8")


# --- the inverse ------------------------------------------------------------------


def test_unrejecting_drops_the_row_and_reopens_the_question_but_fetches_nothing(world):
    _, staging, notes = world
    decision = decide(world, discard.Ruling("TLS.1_1", "emblem1", reason="a map poster"))
    table = carry_out(world, [decision])
    changed = discard.unreject(discard.Ruling("TLS.1_1", "emblem1", reason="it is the real arms"),
                               table=table, notes_file=notes / "regions.tsv", today="2026-09-18",
                               apply=True, old=None)
    assert [r["filename"] for r in changed["rejected"]] == ["Aileu municipio.png"]
    assert infobox.load_rejected(table, None) == []
    question = questions_mod.load(notes / questions_mod.FILE)[0]
    assert question.verdict == questions_mod.OPEN
    assert "unrejected 2026-09-18: it is the real arms" in question.note
    assert not (staging / "TLS.1_1-e1.png").exists()     # staging is the fetch's to fill


@pytest.mark.parametrize("words", [
    "the `reject` ruling carried out on 2026-09-17, on flag1: a.svg was removed and recorded in rejected.tsv",
    "written by `geo-deck --reject` on 2026-09-17, carrying out the `reject` ruling on flag1: a.svg was removed"])
def test_a_ruling_in_the_old_or_the_new_words_is_known_as_this_tools_own(world, words):
    _, _, notes = world
    path = noimage.table_path(notes / "regions.tsv")
    noimage.merge(path, [{"code": "SOM.12_1", "role": "flag", "reason": "no flag of its own",
                          "source": "https://example.org/b", "#note": words}])
    changed = discard.unreject(discard.Ruling("SOM.12_1", "flag1", reason="reversed"),
                               table=infobox.table_path(notes / "regions.tsv"), notes_file=notes / "regions.tsv",
                               today="2026-09-18", apply=True, old=None)
    assert len(changed["no_image"]) == 1 and noimage.load(path) == {}


def test_unrejecting_leaves_a_no_image_ruling_a_person_typed(world):
    _, _, notes = world
    table = infobox.table_path(notes / "regions.tsv")
    path = noimage.table_path(notes / "regions.tsv")
    noimage.merge(path, [
        {"code": "TLS.1_1", "role": "emblem", "reason": "no emblem of its own",
         "source": "https://example.org/a", "#note": "read by a person 2026-09-16"},
        {"code": "SOM.12_1", "role": "flag", "reason": "no flag of its own",
         "source": "https://example.org/b",
         "#note": f"{discard.NO_IMAGE_MARKER} on 2026-09-17, carrying out the ruling"}])
    for code, field in (("TLS.1_1", "emblem1"), ("SOM.12_1", "flag1")):
        discard.unreject(discard.Ruling(code, field, reason="reversed"), table=table,
                         notes_file=notes / "regions.tsv", today="2026-09-18", apply=True, old=None)
    assert set(noimage.load(path)) == {("TLS.1_1", "emblem")}


def test_a_dry_run_unreject_changes_nothing(world):
    _, _, notes = world
    table = carry_out(world, [decide(world, discard.Ruling("TLS.1_1", "emblem1", reason="poster"))])
    before = Path(table).read_text(encoding="utf-8-sig")
    changed = discard.unreject(discard.Ruling("TLS.1_1", "emblem1"), table=table,
                               notes_file=notes / "regions.tsv", today="2026-09-18",
                               apply=False, old=None)
    assert len(changed["rejected"]) == 1
    assert Path(table).read_text(encoding="utf-8-sig") == before


def two_rejections(notes: Path) -> Path:
    """NI-LE's state on 2026-10-19: the cell's Commons seal rejected 2026-09-16, and Flags of the
    World's drawing of the same arms rejected on 2026-10-19, the day Jens Nordmark (@nordmarj)
    overturned that rejection."""
    table = infobox.table_path(notes / "regions.tsv")
    with io.open(table, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=infobox.REJECTED_COLUMNS, delimiter="\t",
                                lineterminator="\n")
        writer.writeheader()
        for name, date in (("Seal of Leon, Nicaragua.svg", "2026-09-16"), ("ni)le.gif", "2026-10-19")):
            writer.writerow({"code": "NI-LE", "role": "arms", "filename": name,
                             "reason": "the capital city's", "evidence": "x", "date": date})
    return table


def test_unreject_lifts_only_the_named_files_rejection(world):
    """One ruling must not lift another file's: the 2026-09-16 seal stays rejected."""
    _, _, notes = world
    table = two_rejections(notes)
    changed = discard.unreject(discard.Ruling("NI-LE", "emblem1", reason="accepted as shared"),
                               table=table, notes_file=notes / "regions.tsv", today="2026-10-19",
                               apply=True, old=None, filename="ni)le.gif")
    assert [r["filename"] for r in changed["rejected"]] == ["ni)le.gif"]
    assert [r["filename"] for r in infobox.load_rejected(table, None)] == \
        ["Seal of Leon, Nicaragua.svg"]


def test_unreject_without_a_filename_refuses_a_cell_with_several_rejected_files(world):
    _, _, notes = world
    table = two_rejections(notes)
    before = Path(table).read_text(encoding="utf-8-sig")
    with pytest.raises(discard.DiscardProblem, match=r"2 files: Seal of Leon, Nicaragua\.svg, "
                                                     r"ni\)le\.gif"):
        discard.unreject(discard.Ruling("NI-LE", "emblem1"), table=table,
                         notes_file=notes / "regions.tsv", today="2026-10-19", apply=True, old=None)
    assert Path(table).read_text(encoding="utf-8-sig") == before


def test_unreject_refuses_a_filename_the_cell_never_rejected(world):
    _, _, notes = world
    table = two_rejections(notes)
    with pytest.raises(discard.DiscardProblem, match="no rejected.tsv row for 'ni\\)ri.gif'"):
        discard.unreject(discard.Ruling("NI-LE", "emblem1"), table=table,
                         notes_file=notes / "regions.tsv", today="2026-10-19", apply=False,
                         old=None, filename="ni)ri.gif")


# --- the batch mode ---------------------------------------------------------------


def test_every_reject_verdict_on_a_picture_field_becomes_a_ruling_with_its_own_reason():
    existing = [
        questions_mod.Question(code="IRL.1_1", field="flag1",
                               question="the staged flag is the county's GAA colours",
                               verdict=questions_mod.REJECT, note="ruled by the user under the insignia ruling"),
        questions_mod.Question(code="MT-24", field="emblem1", question="",
                               verdict=questions_mod.REJECT, note="a street sign, not arms"),
        questions_mod.Question(code="COD.1_1", field="capitalEng", question="which capital?",
                               verdict=questions_mod.REJECT),
        questions_mod.Question(code="BOL.2_1", field="flag1", question="a plain field",
                               verdict="not-a-problem"),
    ]
    got = discard.from_questions(existing)
    assert [(r.code, r.field) for r in got] == [("IRL.1_1", "flag1"), ("MT-24", "emblem1")]
    assert got[0].reason == "the staged flag is the county's GAA colours"
    assert got[1].reason == "a street sign, not arms"        # the note, where there is no question


# --- a checked file, under the 2026-09-26 script ruling only (`--checked`) ----------


CRLF_HEADER = "﻿file\tsource\tlicence\tcredit\tnote\tkeyline\r\n"


def git(repo: Path, *args: str) -> str:
    import subprocess

    out = subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.org",
                          *args], cwd=repo, capture_output=True, text=True, check=True)
    return out.stdout


def picture(path: Path, colour) -> None:
    from PIL import Image

    Image.new("RGBA", (60, 40), colour).save(path)


def cite(notes: Path, code: str, field: str, *, verdict="reject",
         note=f"ruled 2026-09-26 by Jens Nordmark (@nordmarj) under the {discard.SCRIPT_RULING}"):
    questions_mod.write(notes / questions_mod.FILE, [questions_mod.Question(
        code=code, field=field, question="a logotype of the name in Hangul, nothing else",
        candidates=("Flag of Gyeonggi Province.svg",), source="images", opened="2026-09-26",
        verdict=verdict, note=note)])


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    """A committed checked layer (CRLF and a BOM, as `assets/media/sources.tsv` is on this
    disk), a staging folder holding the same logotype, and a notes directory - one git repo."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(datasets.ENV, str(tmp_path / "data"))   # the staging layer under this tree, not the real root
    monkeypatch.setenv(datasets.MEDIA_ENV, str(tmp_path / "media"))   # likewise the picture folders
    git(tmp_path, "init", "-q")
    checked, staging, notes = Path("assets/media"), datasets.path("commons"), datasets.resolve("assets/notes")
    for folder in (checked, staging, notes):
        folder.mkdir(parents=True)
    picture(checked / "KR-41-f1.png", (0, 90, 160, 255))
    picture(checked / "KR-99-f1.png", (0, 150, 60, 255))           # another region's row after
    rows = [CRLF_HEADER,
            "KR-41-f1.png\thttps://en.wikipedia.org/wiki/File:Flag_of_Gyeonggi_Province.svg"
            "\tPublic domain\t\tsource checked\tno\r\n",
            "KR-99-f1.png\thttps://en.wikipedia.org/wiki/File:Flag_of_Elsewhere.svg"
            "\tPublic domain\t\t\tno\r\n"]
    (checked / "sources.tsv").write_bytes("".join(rows).encode("utf-8"))
    (notes / "regions.tsv").write_text("code\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "checked layer")
    stage(staging, {"KR-41-f1.png": "Flag of Gyeonggi Province.svg"})
    picture(staging / "KR-41-f1.png", (0, 90, 160, 255))           # the same picture, staged
    return tmp_path, checked, staging, notes


def decide_checked(repo, ruling, **kwargs):
    _, checked, staging, notes = repo
    existing = questions_mod.load(notes / questions_mod.FILE)
    kwargs.setdefault("copies", discard.local_copies([staging]))
    return discard.decide(ruling, layers=[checked, staging], staging=[staging],
                          verdicts={q.key: q.verdict for q in existing if q.verdict},
                          cited=discard.cites_ruling(existing), **kwargs)


def test_checked_removes_nothing_without_the_ruling_cited(repo):
    _, checked, _, notes = repo
    cite(notes, "KR-41", "flag1", note="ruled `reject` by the user: an ugly flag")
    decision = decide_checked(repo, discard.Ruling("KR-41", "flag1", reason="x", checked=True))
    assert decision.state == discard.STATE_REFUSED
    assert discard.SCRIPT_RULING in decision.refusal and "stays" in decision.refusal
    assert (checked / "KR-41-f1.png").exists()


def test_checked_removes_nothing_where_the_verdict_is_not_reject(repo):
    _, _, _, notes = repo
    cite(notes, "KR-41", "flag1", verdict="")
    decision = decide_checked(repo, discard.Ruling("KR-41", "flag1", reason="x", checked=True))
    assert decision.state == discard.STATE_REFUSED
    cite(notes, "KR-41", "flag1", verdict="deferred")
    decision = decide_checked(repo, discard.Ruling("KR-41", "flag1", reason="x", checked=True))
    assert decision.state == discard.STATE_REFUSED and "deferred" in decision.refusal


def test_a_cited_ruling_without_checked_is_refused_rather_than_half_carried_out(repo):
    # Removing only the staged copy would stamp the question "carried out" while the checked
    # file still draws the very picture the ruling drops.
    _, _, _, notes = repo
    cite(notes, "KR-41", "flag1")
    decision = decide_checked(repo, discard.Ruling("KR-41", "flag1", reason="x"))
    assert decision.state == discard.STATE_REFUSED and "--checked" in decision.refusal


def test_without_the_ruling_the_checked_layer_is_still_refused_as_before(world):
    checked, staging, _ = world
    (checked / "SOM.12_1-f1.png").write_bytes(b"sourced by a person")
    (staging / "SOM.12_1-f1.svg").unlink()
    decision = decide(world, discard.Ruling("SOM.12_1", "flag1", reason="x", checked=True))
    assert decision.state == discard.STATE_REFUSED and "--checked" in decision.refusal
    assert (checked / "SOM.12_1-f1.png").exists()


def test_a_checked_file_git_would_not_keep_is_refused(repo):
    _, checked, _, notes = repo
    cite(notes, "KR-41", "flag1")
    picture(checked / "KR-41-f1.png", (0, 91, 160, 255))          # modified since HEAD
    decision = decide_checked(repo, discard.Ruling("KR-41", "flag1", reason="x", checked=True))
    assert decision.state == discard.STATE_REFUSED and "differs from HEAD" in decision.refusal
    picture(checked / "KR-42-f1.png", (0, 90, 160, 255))          # never committed
    cite(notes, "KR-42", "flag1")
    decision = decide_checked(repo, discard.Ruling("KR-42", "flag1", reason="x", checked=True))
    assert decision.state == discard.STATE_REFUSED and "does not track" in decision.refusal


def test_the_samoa_trap_a_row_naming_another_picture_is_refused(repo):
    # WSM-f1.png was once a locator map whose row cited Flag_of_Samoa.svg. A rejection keyed
    # on that name would have blocked the real flag, so the picture must be that file.
    _, checked, staging, notes = repo
    cite(notes, "KR-41", "flag1")
    picture(staging / "KR-41-f1.png", (220, 30, 30, 255))          # the named file is red
    decision = decide_checked(repo, discard.Ruling("KR-41", "flag1", reason="x", checked=True))
    assert decision.state == discard.STATE_REFUSED
    assert "SAMOA TRAP" in decision.refusal and "Flag of Gyeonggi Province.svg" in decision.refusal
    assert (checked / "KR-41-f1.png").exists()


def test_the_samoa_trap_is_refused_where_nothing_on_disk_can_check_the_row(repo):
    _, _, _, notes = repo
    cite(notes, "KR-41", "flag1")
    decision = decide_checked(repo, discard.Ruling("KR-41", "flag1", reason="x", checked=True),
                              copies=lambda filename: None)
    assert decision.state == discard.STATE_REFUSED and "no local copy" in decision.refusal


def test_the_store_and_the_thumbnail_cache_are_copies_too(tmp_path):
    store, thumbs = tmp_path / "store", tmp_path / "thumbs"
    store.mkdir()
    thumbs.mkdir()
    (store / "Flag_of_Jeonbuk_State,_South_Korea.svg").write_bytes(b"x")
    (thumbs / "Flag_of_Jeonbuk_State.svg.png").write_bytes(b"x")
    find = discard.local_copies([], store, thumbs)
    assert find("Flag of Jeonbuk State, South Korea.svg").parent == store
    assert find("Flag_of_Jeonbuk_State.svg").parent == thumbs
    assert find("Flag of Nowhere.svg") is None


def carry_out_checked(repo, decision, today="2026-09-27"):
    _, _, _, notes = repo
    table = infobox.table_path(notes / "regions.tsv")
    discard.remove_files([decision])
    infobox.record_rejections(table, discard.rejected_rows([decision], today), None)
    existing = questions_mod.load(notes / questions_mod.FILE)
    questions_mod.write(notes / questions_mod.FILE, discard.stamped(existing, [decision], today))
    return table


def test_checked_with_the_ruling_cited_git_rms_the_file_and_every_table_moves(repo):
    root, checked, staging, notes = repo
    cite(notes, "KR-41", "flag1")
    before = (checked / "sources.tsv").read_bytes()
    decision = decide_checked(repo, discard.Ruling("KR-41", "flag1", reason="Hangul logotype",
                                                   checked=True))
    assert decision.state == discard.STATE_REMOVE
    [item] = decision.checked
    assert item.filename == "Flag of Gyeonggi Province.svg" and item.distance < 1
    assert [p.name for p in decision.files] == ["KR-41-f1.png"]       # the staged copy too
    table = carry_out_checked(repo, decision)

    assert not (checked / "KR-41-f1.png").exists() and not (staging / "KR-41-f1.png").exists()
    assert "D  assets/media/KR-41-f1.png" in git(root, "status", "--short")    # a git rm
    after = (checked / "sources.tsv").read_bytes()
    lines = before.split(b"\r\n")
    assert after == b"\r\n".join([lines[0]] + lines[2:])          # one line gone, CRLF and BOM kept
    [row] = infobox.load_rejected(table, None)                     # one key, one row
    assert (row["code"], row["role"], row["filename"]) == \
        ("KR-41", "flag", "Flag of Gyeonggi Province.svg")
    assert f"removed assets/media/KR-41-f1.png {discard.GIT_RM}" in row["evidence"]
    assert "staged copy KR-41-f1.png" in row["evidence"]
    question = questions_mod.load(notes / questions_mod.FILE)[0]
    assert question.verdict == questions_mod.REJECT and discard.CARRIED in question.note
    assert discard.SCRIPT_RULING in question.note


def test_unreject_restores_the_checked_file_and_its_row_from_git(repo):
    root, checked, staging, notes = repo
    cite(notes, "KR-41", "flag1")
    before = (checked / "sources.tsv").read_bytes()
    picture_bytes = (checked / "KR-41-f1.png").read_bytes()
    table = carry_out_checked(repo, decide_checked(
        repo, discard.Ruling("KR-41", "flag1", reason="Hangul logotype", checked=True)))
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "drop the logotype")           # the removal is committed

    dry = discard.unreject(discard.Ruling("KR-41", "flag1", reason="reversed"), table=table,
                           notes_file=notes / "regions.tsv", today="2026-09-28", apply=False,
                           old=None)
    assert dry["restored"] == [checked / "KR-41-f1.png"]
    assert not (checked / "KR-41-f1.png").exists()

    changed = discard.unreject(discard.Ruling("KR-41", "flag1", reason="reversed"), table=table,
                               notes_file=notes / "regions.tsv", today="2026-09-28", apply=True,
                               old=None)
    assert changed["restored"] == [checked / "KR-41-f1.png"]
    assert (checked / "KR-41-f1.png").read_bytes() == picture_bytes
    assert (checked / "sources.tsv").read_bytes() == before       # back in its place, CRLF
    assert "assets/media/KR-41-f1.png" in git(root, "ls-files")    # in the index again
    assert infobox.load_rejected(table, None) == []
    assert questions_mod.load(notes / questions_mod.FILE)[0].verdict == questions_mod.OPEN
    assert not (staging / "KR-41-f1.png").exists()                 # staging is the fetch's


def test_a_write_a_synced_folder_refuses_for_a_moment_is_retried(tmp_path):
    # 2026-10-03: Google Drive refused a rewrite of sources.tsv with EINVAL half-way through a run.
    import builtins
    import io as _io

    path = tmp_path / "sources.tsv"
    real, calls, waits = _io.open, [], []

    def flaky(file, mode="r", *args, **kwargs):
        if "w" in mode and len(calls) < 2:
            calls.append(file)
            raise OSError(22, "Invalid argument")
        return real(file, mode, *args, **kwargs)

    _io.open, saved = flaky, builtins.open
    try:
        discard._write_lines(path, ["a\n", "b\n"], sleep=waits.append)
    finally:
        _io.open = real
    assert path.read_text() == "a\nb\n" and waits == list(discard.WRITE_RETRIES[:2])


def test_several_checked_rows_of_one_folder_go_in_one_write(tmp_path):
    (tmp_path / "sources.tsv").write_bytes(CRLF_HEADER.encode("utf-8") + b"A-f1.png\tx\r\nB-f1.png\ty\r\nC-f1.png\tz\r\n")
    gone = discard.drop_attribution_lines(tmp_path, ["A-f1.png", "C-f1.png"])
    assert sorted(gone) == ["A-f1.png", "C-f1.png"]
    assert (tmp_path / "sources.tsv").read_bytes() == CRLF_HEADER.encode("utf-8") + b"B-f1.png\ty\r\n"


# --- the second warrant: a person's verdict on the cell itself (ruled 2026-10-03) -----------

OWNER = f"{discard.CELL_RULING} Jens Nordmark (@nordmarj), 2026-10-03"


def test_a_cell_verdict_warrants_only_with_a_name_after_it():
    assert discard.warrant(f"reject: {OWNER}") == discard.CELL_RULING
    assert discard.warrant(f"under the {discard.SCRIPT_RULING}") == discard.SCRIPT_RULING
    assert discard.warrant(discard.CELL_RULING) == ""                  # no one named
    assert discard.warrant("the capital rule points to reject") == ""   # a policy, not a verdict


def test_checked_under_the_owners_cell_verdict_removes_the_file_and_says_which_warrant(repo):
    _, checked, _, notes = repo
    cite(notes, "KR-41", "flag1", note=OWNER)
    decision = decide_checked(repo, discard.Ruling("KR-41", "flag1", reason="x", checked=True))
    assert decision.state == discard.STATE_REMOVE and decision.under == discard.CELL_RULING
    table = carry_out_checked(repo, decision)
    assert not (checked / "KR-41-f1.png").exists()
    [row] = infobox.load_rejected(table, None)
    assert f"under the {discard.CELL_RULING}" in row["evidence"]


def test_the_staged_file_a_person_chose_for_the_slot_stays_and_is_not_rejected(repo):
    # 2026-10-04, Ucayali: a person's verdict replaced the checked flag by the staged file Wikidata
    # names, chosen in choices.tsv; carrying it out recorded the replacement as a reject too.
    _, checked, staging, notes = repo
    stage(staging, {"KR-41-f1.png": "Flag of Gyeonggi Province (2021).svg"})
    picture(staging / "KR-41-f1.png", (200, 30, 30, 255))          # the new flag, another picture
    cite(notes, "KR-41", "flag1", note=OWNER)
    chosen = {("KR-41", "flag"): ("Flag_of_Gyeonggi_Province_(2021).svg", "chosen 2026-10-04")}
    decision = decide_checked(repo, discard.Ruling("KR-41", "flag1", reason="x", checked=True),
                              copies=lambda name: checked / "KR-41-f1.png",   # the old file itself
                              chosen=chosen)
    assert decision.state == discard.STATE_REMOVE and decision.files == ()
    table = carry_out_checked(repo, decision)
    assert not (checked / "KR-41-f1.png").exists() and (staging / "KR-41-f1.png").exists()
    [row] = infobox.load_rejected(table, None)
    assert row["filename"] == "Flag of Gyeonggi Province.svg"


def stage_replacement(directory: Path, name: str, source: str) -> None:
    """A replacement staged in a later layer: its row names its own source, not the ruled file."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_bytes(b"replacement")
    with io.open(directory / "sources.tsv", "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(SOURCES)
        writer.writerow([name, source, "a licence", "a credit", "web:0123456789abcdef", ""])


def test_a_staged_replacement_in_another_layer_survives_a_checked_reject(repo):
    # 2026-12-17, Treinta y Tres: `--reject --checked` took FOTW's drawing waiting in fotw_images
    # along with the two copies of the rejected flag. A reject removes only the rejected files
    # (ruled 2026-12-17 by Jens Nordmark (@nordmarj)).
    _, checked, staging, notes = repo
    fotw, government = datasets.path("fotw_images"), datasets.path("government")
    stage_replacement(fotw, "KR-41-f1.gif", "https://www.crwflags.com/fotw/images/k/kr-41.gif")
    stage_replacement(government, "KR-41-f1.png", "https://www.gg.go.kr/flag.png")
    cite(notes, "KR-41", "flag1", note=OWNER)
    existing = questions_mod.load(notes / questions_mod.FILE)
    decision = discard.decide(
        discard.Ruling("KR-41", "flag1", reason="x", checked=True),
        layers=[checked, staging, government, fotw], staging=[staging, government, fotw],
        verdicts={q.key: q.verdict for q in existing if q.verdict},
        cited=discard.cites_ruling(existing), copies=discard.local_copies([staging]))
    assert decision.state == discard.STATE_REMOVE
    assert [p.parent.name for p in decision.files] == [staging.name]     # the staged copy only
    assert {p.parent.name for p in decision.kept} == {"fotw_images", "government"}
    table = carry_out_checked(repo, decision)
    assert not (checked / "KR-41-f1.png").exists() and not (staging / "KR-41-f1.png").exists()
    assert (fotw / "KR-41-f1.gif").exists() and rows(fotw) == ["KR-41-f1.gif"]
    assert (government / "KR-41-f1.png").exists() and rows(government) == ["KR-41-f1.png"]
    [row] = infobox.load_rejected(table, None)
    assert row["filename"] == "Flag of Gyeonggi Province.svg"


def test_a_staged_replacement_in_another_layer_survives_a_staged_reject(repo):
    # The same without --checked: the verdict reaches the file the card draws, the first staged,
    # and a later layer's file naming another file stays.
    _, checked, staging, notes = repo
    government = datasets.path("government")
    stage(staging, {"KR-50-f1.png": "Flag of Somewhere.svg"})
    stage_replacement(government, "KR-50-f1.png", "https://www.example.go.kr/flag.png")
    cite(notes, "KR-50", "flag1", note=OWNER)
    existing = questions_mod.load(notes / questions_mod.FILE)
    decision = discard.decide(
        discard.Ruling("KR-50", "flag1", reason="x"),
        layers=[checked, staging, government], staging=[staging, government],
        verdicts={q.key: q.verdict for q in existing if q.verdict},
        cited=discard.cites_ruling(existing))
    assert decision.state == discard.STATE_REMOVE and decision.filename == "Flag of Somewhere.svg"
    assert [p.parent.name for p in decision.files] == [staging.name]
    assert [p.parent.name for p in decision.kept] == ["government"]
    discard.remove_files([decision])
    assert not (staging / "KR-50-f1.png").exists()
    assert (government / "KR-50-f1.png").exists() and rows(government) == ["KR-50-f1.png"]


def test_a_checked_flag2_is_reachable_and_unreject_restores_only_that_slot(repo):
    root, checked, _, notes = repo
    picture(checked / "KR-41-f2.png", (200, 0, 0, 255))
    with (checked / "sources.tsv").open("ab") as fh:
        fh.write("KR-41-f2.png\thttps://en.wikipedia.org/wiki/File:Old_flag.svg\tPublic domain"
                 "\t\t\tno\r\n".encode("utf-8"))
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "a second flag")
    copy = root / "old.png"
    picture(copy, (200, 0, 0, 255))
    assert discard.suffix_for("flag2") == "-f2" and discard.role_of("flag2") == "flag"
    cite(notes, "KR-41", "flag2", note=OWNER)
    decision = decide_checked(repo, discard.Ruling("KR-41", "flag2", reason="historical",
                                                   checked=True),
                              copies=lambda name: copy if name == "Old flag.svg" else None)
    assert decision.state == discard.STATE_REMOVE
    assert [c.path.name for c in decision.checked] == ["KR-41-f2.png"] and not decision.files
    table = carry_out_checked(repo, decision)
    assert not (checked / "KR-41-f2.png").exists() and (checked / "KR-41-f1.png").exists()
    other = {"code": "KR-41", "role": "flag", "filename": "Flag of Gyeonggi Province.svg",
             "reason": "an earlier flag1 ruling", "evidence": "removed from data/commons",
             "date": "2026-09-01"}
    infobox.record_rejections(table, [other], None)
    discard.unreject(discard.Ruling("KR-41", "flag2"), table=table,
                     notes_file=notes / "regions.tsv", today="2026-10-04", apply=True, old=None)
    assert (checked / "KR-41-f2.png").exists()
    assert [r["filename"] for r in infobox.load_rejected(table, None)] == \
        ["Flag of Gyeonggi Province.svg"]                       # flag1's ruling untouched
    assert [r.field for r in discard.from_questions(
        [questions_mod.Question(code="KR-41", field="flag2", question="historical",
                                verdict="reject")])] == ["flag2"]


def test_a_carried_out_verdict_does_not_reach_the_checked_file_in_its_slot(repo):
    """2026-10-03: French Guiana's own flag sat under a verdict on a staged French flag removed on
    2026-09-17 - done, not refused, and never removable by that verdict."""
    _, checked, staging, notes = repo
    (staging / "KR-41-f1.png").unlink()                                 # the staged file, removed
    table = infobox.table_path(notes / "regions.tsv")
    infobox.record_rejections(table, [{"code": "KR-41", "role": "flag", "filename": "Flag of France.svg",
                                       "reason": "the sovereign's flag", "evidence": "removed", "date": "2026-09-17"}], None)
    cite(notes, "KR-41", "flag1", note="ruled 2026-09-17 under the national-flag ruling; carried out 2026-09-17")
    existing = questions_mod.load(notes / questions_mod.FILE)
    [ruling] = discard.from_questions(existing, checked=True)
    decision = discard.decide(ruling, layers=[checked, staging], staging=[staging],
                              rejected=infobox.rejected_files(table),
                              verdicts={q.key: q.verdict for q in existing if q.verdict},
                              cited=discard.cites_ruling(existing), copies=discard.local_copies([staging]))
    assert decision.state == discard.STATE_ALREADY and "KR-41-f1.png" in decision.other
    assert (checked / "KR-41-f1.png").exists()
    # Nor when the verdict cites a warrant: Guadeloupe's, on the UPLG flag, cited a person's name,
    # and the council's flag was promoted into the same slot after it was carried out.
    cite(notes, "KR-41", "flag1", note=f"{discard.CELL_RULING} Jens Nordmark (@nordmarj), 2026-10-03")
    existing = questions_mod.load(notes / questions_mod.FILE)
    [ruling] = discard.from_questions(existing, checked=True)
    decision = discard.decide(ruling, layers=[checked, staging], staging=[staging],
                              rejected=infobox.rejected_files(table),
                              verdicts={q.key: q.verdict for q in existing if q.verdict},
                              cited=discard.cites_ruling(existing), copies=discard.local_copies([staging]))
    assert decision.state == discard.STATE_ALREADY


def test_unreject_restores_an_uncommitted_removal_too(repo):
    root, checked, _, notes = repo
    cite(notes, "KR-41", "flag1")
    before = (checked / "sources.tsv").read_bytes()
    table = carry_out_checked(repo, decide_checked(
        repo, discard.Ruling("KR-41", "flag1", reason="x", checked=True)))
    discard.unreject(discard.Ruling("KR-41", "flag1"), table=table, notes_file=notes / "regions.tsv",
                     today="2026-09-28", apply=True, old=None)
    assert (checked / "KR-41-f1.png").exists()
    assert (checked / "sources.tsv").read_bytes() == before
    assert git(root, "status", "--short", "--", "assets/media") == ""


# --- four cases of 2026-10-19: a reconstruction, a seal row, a removal by hand, the name --------

LIMON = "Bandera de la Provincia de Limón.svg"
RECIPE = ("reconstructed by this project 2026-10-13: the tricolour turned; recipe: "
          "kind=drawn-from-description ;; field=white, blue, green ;; ratio=3:2")


def test_a_reconstruction_drawn_from_the_rejected_file_is_not_the_rejected_picture(tmp_path):
    """CRI.5_1: the verdict was on the upside-down Commons drawing, already in rejected.tsv; the
    turned copy in data/reconstructed/ cites that file as what it was drawn from, and must stay."""
    checked, commons, rebuilt = tmp_path / "assets", tmp_path / "commons", tmp_path / "reconstructed"
    checked.mkdir()
    stage(rebuilt, {"CRI.5_1-f1.svg": LIMON}, note=RECIPE)
    rejected = {("CRI.5_1", "flag", LIMON)}
    standing = discard.Ruling("CRI.5_1", "flag1", reason="upside down", standing=True)
    decision = discard.decide(standing, layers=[checked, commons, rebuilt],
                              staging=[commons, rebuilt], rejected=rejected)
    assert decision.state == discard.STATE_ALREADY and decision.files == ()
    assert decision.filename == LIMON and "CRI.5_1-f1.svg" in decision.other
    assert "reconstruction" in decision.other
    # A staged copy of the rejected drawing itself, fetched back since, still goes; the
    # reconstruction beside it does not.
    stage(commons, {"CRI.5_1-f1.svg": LIMON})
    decision = discard.decide(standing, layers=[checked, commons, rebuilt],
                              staging=[commons, rebuilt], rejected=rejected)
    assert decision.state == discard.STATE_REMOVE
    assert [p.parent.name for p in decision.files] == ["commons"]
    # Naming the cell is a new ruling, and reaches the reconstruction too.
    named = discard.Ruling("CRI.5_1", "flag1", reason="the reconstruction is wrong")
    (commons / "CRI.5_1-f1.svg").unlink()
    decision = discard.decide(named, layers=[checked, commons, rebuilt],
                              staging=[commons, rebuilt], rejected=rejected)
    assert decision.state == discard.STATE_REMOVE
    assert [p.parent.name for p in decision.files] == ["reconstructed"]


def test_a_reconstruction_with_no_ruled_file_is_still_what_a_standing_verdict_removes(tmp_path):
    # Only a file already in rejected.tsv makes the reconstruction "staged since": a verdict on the
    # reconstruction itself, never carried out, still reaches it.
    checked, rebuilt = tmp_path / "assets", tmp_path / "reconstructed"
    checked.mkdir()
    stage(rebuilt, {"CRI.5_1-f1.svg": LIMON}, note=RECIPE)
    decision = discard.decide(discard.Ruling("CRI.5_1", "flag1", reason="x", standing=True),
                              layers=[checked, rebuilt], staging=[rebuilt])
    assert decision.state == discard.STATE_REMOVE


def test_a_seal_row_is_the_ruling_for_emblem1_where_nothing_is_staged(world):
    """AGO.4_1: the infobox offered Cabinda's logo as `image_seal`, so rejected.tsv records it as
    `seal`; the emblem1 verdict it carried out read as a typo ("no ruling in rejected.tsv")."""
    rejected = {("AGO.4_1", "seal", "Cabinda logo.gif")}
    ruling = discard.Ruling("AGO.4_1", "emblem1", reason="the 2009 logo", standing=True)
    decision = decide(world, ruling, rejected=rejected)
    assert decision.state == discard.STATE_ALREADY and decision.filename == "Cabinda logo.gif"
    # ... unless emblem2 has a `reject` verdict of its own, which the seal row may be.
    decision = decide(world, ruling, rejected=rejected,
                      verdicts={("AGO.4_1", "emblem1"): "reject", ("AGO.4_1", "emblem2"): "reject"})
    assert decision.state == discard.STATE_REFUSED
    # And the flag never borrows an emblem's row.
    decision = decide(world, discard.Ruling("AGO.4_1", "flag1", reason="x", standing=True),
                      rejected=rejected)
    assert decision.state == discard.STATE_REFUSED


def test_a_removal_by_hand_stamped_in_the_note_is_already_carried_out(world):
    """MEX.7_1: removed by hand with git rm on 2026-10-03, its attribution row naming no Commons
    file, so no rejected.tsv row could be keyed; the note's stamp is the record."""
    note = ("reject: the arms on white - verdict given on this cell by Jens Nordmark (@nordmarj); "
            "carried out 2026-10-03 by hand: removed assets/media/MEX.7_1-f1.png by `git rm` (...)")
    [ruling] = discard.from_questions([questions_mod.Question(
        code="MEX.7_1", field="flag1", question="arms on white", verdict="reject", note=note)])
    assert ruling.carried.startswith("carried out 2026-10-03 by hand: removed")
    decision = decide(world, ruling)
    assert decision.state == discard.STATE_ALREADY and decision.carried == ruling.carried
    # A stamp for another slot is not this cell's.
    assert discard.carried_out(note, "MEX.7_1", "emblem1") == ""
    assert discard.carried_out(note, "MEX.7_10", "flag1") == ""
    # The tool's own stamp, which names the basename, is read the same way.
    assert discard.carried_out("carried out 2026-10-13: removed CRI.5_1-f1.svg (x.svg); "
                               "rejected.tsv row written", "CRI.5_1", "flag1")


def test_the_cited_warrant_names_the_person_in_the_refusal_and_the_row(repo):
    """GLP and US-MN read "the question cites the verdict given on this cell by and ..."."""
    root, checked, staging, notes = repo
    cite(notes, "KR-41", "flag1", note=f"reject: historical - {OWNER} ('yes'); later text")
    assert discard.cited_phrase(questions_mod.load(notes / questions_mod.FILE)[0].note) == \
        f"{OWNER} ('yes')"
    # The reason a note gives after `): ` is the ruling's, not part of the warrant (CN-XZ).
    assert discard.cited_phrase(f"{OWNER} ('Tibet'): the snow lion flag is ...; x") == \
        f"{OWNER} ('Tibet')"
    assert discard.cited_phrase(discard.CELL_RULING) == ""
    decision = decide_checked(repo, discard.Ruling("KR-41", "flag1", reason="x"))
    assert decision.state == discard.STATE_REFUSED
    assert f"cites the {OWNER} ('yes') and" in decision.refusal
    decision = decide_checked(repo, discard.Ruling("KR-41", "flag1", reason="x", checked=True))
    assert decision.under == discard.CELL_RULING and decision.cited == f"{OWNER} ('yes')"
    table = carry_out_checked(repo, decision)
    [row] = infobox.load_rejected(table, None)
    assert f"under the {OWNER} ('yes')" in row["evidence"]


def test_a_carried_out_verdict_is_done_without_checked_too(repo):
    """GLP flag1: the UPLG flag was git rm'd on 2026-10-03 and the council's flag promoted into the
    slot; without --checked the standing verdict was refused as though it still had a file to go."""
    _, checked, staging, notes = repo
    (staging / "KR-41-f1.png").unlink()
    cite(notes, "KR-41", "flag1", note=OWNER)
    existing = questions_mod.load(notes / questions_mod.FILE)
    [ruling] = discard.from_questions(existing)
    decision = discard.decide(ruling, layers=[checked, staging], staging=[staging],
                              rejected={("KR-41", "flag", "Flag of the UPLG.svg")},
                              verdicts={q.key: q.verdict for q in existing if q.verdict},
                              cited=discard.cites_ruling(existing))
    assert decision.state == discard.STATE_ALREADY and "KR-41-f1.png" in decision.other
