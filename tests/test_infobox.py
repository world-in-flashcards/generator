"""Wikipedia's infobox against the file Wikidata named - offline, from real cases.

Every case here is a real region's row, and each one is a different kind of
thing, which is why the module has more verdicts than agree and disagree.
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest

from src import commons, infobox, pace, questions

LEAD = """{{Infobox settlement
| name = Orkhon Province
| image_flag = Orkhon Province 2024 Flag.png
| flag_size = 120px
| image_shield = <!--Is this the COA of the capital city of Orkhon, rather than the province?-->
| image_seal = Seal of Orkhon.svg
}}"""


# --- reading an infobox -----------------------------------------------------------


def test_the_flag_is_read_from_the_infobox():
    assert infobox.infobox_files(LEAD)["flag"] == "Orkhon Province 2024 Flag.png"


def test_a_parameter_holding_only_a_comment_is_empty_not_a_filename():
    # Orkhon's image_shield is nothing but an editor's comment. Read naively, it is a file.
    assert infobox.infobox_files(LEAD)["arms"] == ""


def test_a_seal_is_never_read_as_a_coat_of_arms():
    # A seal against Wikidata's P94 coat of arms is two kinds of emblem, and their
    # "disagreement" would mean nothing.
    text = "{{Infobox settlement\n| image_seal = Seal of Ohio.svg\n}}"
    assert infobox.infobox_files(text)["arms"] == ""


def test_the_other_ways_an_infobox_writes_a_file_all_normalise_to_one_name():
    for written in ("File:Flag_of_Estonia.svg", "[[File:Flag of Estonia.svg|20px]]",
                    "Image:Flag of Estonia.svg", "flag_of_Estonia.svg",
                    "Flag%20of%20Estonia.svg", "  Flag of  Estonia.svg "):
        assert infobox.normalise(written) == "Flag of Estonia.svg", written


def test_a_value_that_is_not_an_image_file_is_ignored():
    text = "{{Infobox country\n| image_flag = {{flagicon|EST}}\n| flag = Flag of Estonia.svg\n}}"
    assert infobox.infobox_files(text)["flag"] == "Flag of Estonia.svg"


def test_the_first_matching_parameter_wins():
    text = "{{Infobox\n| image_flag = A.svg\n| flag = B.svg\n| image_coat = C.svg\n}}"
    assert infobox.infobox_files(text) == {"flag": "A.svg", "arms": "C.svg"}


# --- the comparison: four non-agreeing rows ----------------------------------------


def cmp(ours, infobox_file, set_aside=(), canonical=None, article="Some Article"):
    return infobox.compare("X", "flag", ours, set_aside, infobox_file, canonical or {},
                           article).verdict


def test_the_same_file_agrees():
    assert cmp("Flag of Estonia.svg", "Flag_of_Estonia.svg") == infobox.AGREE


def test_a_superseded_flag_every_other_signal_passed_is_a_disagreement():
    # Orkhon: a new flag in 2024, and Wikidata never dated the old one out.
    assert cmp("Orkhon Aimag Flag.svg", "Orkhon Province 2024 Flag.png") == infobox.DISAGREE


def test_a_commons_redirect_is_agreement_not_a_disagreement():
    # Klaipeda: the infobox's name without the diacritic redirects to ours.
    redirect = {"LTU Klaipedos apskritis flag.svg": "LTU Klaipėdos apskritis flag.svg"}
    got = cmp("LTU Klaipėdos apskritis flag.svg", "LTU Klaipedos apskritis flag.svg",
              canonical=redirect)
    assert got == infobox.AGREE


def test_a_gap_the_infobox_can_fill_with_a_file_we_never_had():
    # Bulgan: our only candidate was set aside as historical; the infobox shows the 2022 flag.
    got = cmp("", "Mn flag bulgan aimag 2022.svg", set_aside=["Mn flag bulgan aimag.svg"])
    assert got == infobox.OFFERS_NEW


def test_a_gap_where_the_infobox_shows_the_file_we_set_aside():
    # San Jose: Wikidata and Wikipedia agree on a file one Commons category rejected.
    name = "Bandera de la Provincia de San José.svg"
    assert cmp("", name, set_aside=[name]) == infobox.OFFERS_REJECTED


def test_no_article_and_no_infobox_file_are_not_evidence_either_way():
    assert cmp("Flag.svg", "Other.svg", article="") == infobox.NO_ARTICLE
    assert cmp("Flag.svg", "") == infobox.NO_INFOBOX_FILE
    assert cmp("", "") == infobox.NOTHING


# --- rejecting retroactively ------------------------------------------------------


def stage(directory: Path, files: dict[str, str]):
    """A staging folder: each file, and its sources.tsv row naming a Commons file page."""
    with io.open(directory / "sources.tsv", "w", encoding="utf-8-sig", newline="") as fh:
        fh.write("file\tsource\tlicence\tcredit\tnote\tkeyline\n")
        for target, commons_name in files.items():
            (directory / target).write_text("<svg/>", encoding="utf-8")
            page = "https://commons.wikimedia.org/wiki/File:" + commons_name.replace(" ", "_")
            fh.write(f"{target}\t{page}\tPD\t\t\t\n")


ORKHON = infobox.Comparison("MNG.16_1", "flag", "Orkhon Aimag Flag.svg",
                            "Orkhon Province 2024 Flag.png", infobox.DISAGREE, "Orkhon Province",
                            score=133.0)


def test_staged_reads_back_what_a_finished_download_left(tmp_path):
    # Retroactive means working from the folder as it stands, not from the run that filled it.
    stage(tmp_path, {"MNG.16_1-f1.svg": "Orkhon Aimag Flag.svg", "EE-37-e1.svg": "Harju coa.svg"})
    got = infobox.staged(tmp_path)
    assert got[("MNG.16_1", "flag")] == "Orkhon Aimag Flag.svg"
    assert got[("EE-37", "arms")] == "Harju coa.svg"


REJECT_ORKHON = {("MNG.16_1", "flag1"): infobox.RULING_REJECT}


def table(tmp_path: Path) -> Path:
    """The one ruling table, deliberately not inside the staging directory (see `reject`)."""
    return tmp_path / "notes" / "rejected.tsv"


def test_a_ruling_to_reject_removes_the_file_and_its_row_and_records_why(tmp_path):
    stage(tmp_path, {"MNG.16_1-f1.svg": "Orkhon Aimag Flag.svg",
                     "MNG.5_1-f1.svg": "Mn flag darkhan uul aymag.svg"})
    removed = infobox.reject(tmp_path, table(tmp_path), [ORKHON], REJECT_ORKHON, "2026-09-13")
    assert [c.code for c in removed] == ["MNG.16_1"]
    assert not (tmp_path / "MNG.16_1-f1.svg").exists()
    assert (tmp_path / "MNG.5_1-f1.svg").exists()                      # untouched
    assert set(infobox.staged(tmp_path)) == {("MNG.5_1", "flag")}      # its row is gone too
    record = infobox.load_rejected(table(tmp_path))[0]
    assert "Orkhon Province 2024 Flag.png" in record["evidence"]
    assert "133.0" in record["evidence"]                               # the score is evidence too
    assert ("MNG.16_1", "flag", "Orkhon Aimag Flag.svg") in infobox.rejected_files(table(tmp_path))


def test_a_high_score_with_no_ruling_removes_nothing(tmp_path):
    """A high score removes nothing.

    Removing anything scoring 100 or more would take 42 files over the whole download, and
    of twelve looked at, six were correct: Upper Austria's state flag against its
    civil flag, Vienna's lesser arms against its greater, New Caledonia's two official flags
    shown side by side, and one design drawn twice for Beni, Sligo and Ucayali. A high score
    means the pictures differ, not that ours is wrong.
    """
    stage(tmp_path, {"AUT.4_1-f1.svg": "Flag of Upper Austria (state).svg"})
    state_vs_civil = infobox.Comparison("AUT.4_1", "flag", "Flag of Upper Austria (state).svg",
                                        "Flag of Upper Austria.svg", infobox.DISAGREE, "x", 250.0)
    assert state_vs_civil.clearly_different
    assert infobox.reject(tmp_path, table(tmp_path), [state_vs_civil], {}, "2026-09-13") == []
    assert (tmp_path / "AUT.4_1-f1.svg").exists()


def test_a_ruling_about_one_file_does_not_remove_another_staged_since(tmp_path):
    # The report said Orkhon's flag was the 1990s design and somebody ruled `reject`; a fetch
    # has since staged a different file there. Nobody ruled on that one.
    stage(tmp_path, {"MNG.16_1-f1.png": "Orkhon Province 2024 Flag.png"})
    assert infobox.reject(tmp_path, table(tmp_path), [ORKHON], REJECT_ORKHON, "2026-09-13") == []
    assert (tmp_path / "MNG.16_1-f1.png").exists()
    assert infobox.load_rejected(table(tmp_path)) == []


def test_any_ruling_other_than_reject_keeps_the_file(tmp_path):
    stage(tmp_path, {"MNG.16_1-f1.svg": "Orkhon Aimag Flag.svg"})
    for verdict in ("not-a-problem", "resolved", "deferred", "no-answer"):
        settled = {("MNG.16_1", "flag1"): verdict}
        kept = infobox.reject(tmp_path, table(tmp_path), [ORKHON], settled, "2026-09-13")
        assert kept == [], verdict
    assert (tmp_path / "MNG.16_1-f1.svg").exists()


def test_the_reject_ruling_is_the_one_questions_accepts():
    # Two modules name the same word; if they drift, a person's ruling silently does nothing.
    assert infobox.RULING_REJECT == questions.REJECT
    assert questions.REJECT in questions.VERDICTS


def test_a_reject_ruling_on_a_gap_has_nothing_to_remove(tmp_path):
    stage(tmp_path, {"EE-37-f1.svg": "Flag of et-Harju maakond.svg"})
    gap = infobox.Comparison("MNG.4_1", "flag", "", "Mn flag bulgan aimag 2022.svg",
                             infobox.OFFERS_NEW, "Bulgan Province")
    settled = {("MNG.4_1", "flag1"): infobox.RULING_REJECT}
    assert infobox.reject(tmp_path, table(tmp_path), [gap], settled, "2026-09-13") == []
    assert (tmp_path / "EE-37-f1.svg").exists()


def test_rejecting_twice_records_once_but_still_clears_a_file_that_came_back(tmp_path):
    # A file rejected, then fetched again by a fetch that does not read rejected.tsv. It is
    # removed again, its row with it, and the rejection is not written a second time.
    stage(tmp_path, {"MNG.16_1-f1.svg": "Orkhon Aimag Flag.svg"})
    infobox.reject(tmp_path, table(tmp_path), [ORKHON], REJECT_ORKHON, "2026-09-13")
    stage(tmp_path, {"MNG.16_1-f1.svg": "Orkhon Aimag Flag.svg"})     # it came back
    assert infobox.reject(tmp_path, table(tmp_path), [ORKHON], REJECT_ORKHON, "2026-09-14") == []
    assert not (tmp_path / "MNG.16_1-f1.svg").exists()
    assert infobox.staged(tmp_path) == {}
    assert len(infobox.load_rejected(table(tmp_path))) == 1


def test_the_ruling_table_is_never_written_into_the_staging_directory(tmp_path):
    """The rejections live in one committed table, never in a staging folder.

    A table in `data/commons/`, which is gitignored, would sit on one disk where a `git clean`
    takes it. And keyed on the staging folder it would be wrong anyway: a rejection is a fact
    about a (code, role, filename), and `assets_fallback` is a list, so a second staging folder
    would have a second table and a rejected file could come back through it.
    """
    stage(tmp_path, {"MNG.16_1-f1.svg": "Orkhon Aimag Flag.svg"})
    infobox.reject(tmp_path, table(tmp_path), [ORKHON], REJECT_ORKHON, "2026-09-13")
    assert table(tmp_path).exists()
    assert not (tmp_path / infobox.REJECTED_FILE).exists()
    # And a second staging folder reads the same rulings, rather than a table of its own.
    other = tmp_path / "second-layer"
    other.mkdir()
    assert ("MNG.16_1", "flag", "Orkhon Aimag Flag.svg") in infobox.rejected_files(
        table(tmp_path), other / infobox.REJECTED_FILE)


def test_a_table_left_in_a_staging_directory_refuses_the_read(tmp_path):
    # Ignoring it would lose the rulings in it exactly the way one committed table prevents,
    # so it is named and the read stops until a person merges it.
    stale = tmp_path / infobox.REJECTED_FILE
    stale.write_text("code\trole\tfilename\treason\tevidence\tdate\n", encoding="utf-8-sig")
    with pytest.raises(infobox.RejectedTableProblem) as caught:
        infobox.load_rejected(table(tmp_path), stale)
    assert str(stale) in str(caught.value)
    with pytest.raises(infobox.RejectedTableProblem):
        infobox.reject(tmp_path, table(tmp_path), [ORKHON], REJECT_ORKHON, "2026-09-13")


def test_a_disagreement_the_images_cannot_settle_keeps_its_file(tmp_path):
    """Nor does a low or missing score remove anything.

    Scored over every pair, two different Estonian county flags came in at 10.2 - lower than
    one Lithuanian coat of arms in two files (up to 34.4). The score cannot separate them, so
    it decides nothing: the file stays and the question is what acts.
    """
    stage(tmp_path, {"LTU.6_1-e1.png": "Siauliai County COA.png",
                     "EE-45-f1.svg": "Ida-Virumaa lipp.svg"})
    unsure = [
        infobox.Comparison("LTU.6_1", "arms", "Siauliai County COA.png",
                           "LTU Šiaulių apskritis COA.svg", infobox.DISAGREE, "x", 31.9),
        infobox.Comparison("EE-45", "flag", "Ida-Virumaa lipp.svg", "Lääne-Virumaa lipp.svg",
                           infobox.DISAGREE, "x", 10.2),
        infobox.Comparison("EE-45", "arms", "a.svg", "b.svg", infobox.DISAGREE, "x", None),
    ]
    assert infobox.reject(tmp_path, table(tmp_path), unsure, {}, "2026-09-13") == []
    assert (tmp_path / "LTU.6_1-e1.png").exists() and (tmp_path / "EE-45-f1.svg").exists()


def test_only_the_top_of_the_scale_counts_as_clearly_different():
    # Evidence for ordering the review, not a trigger - see the high-score test above.
    base = dict(code="X", role="flag", ours="a.svg", infobox="b.svg", verdict=infobox.DISAGREE)
    line = infobox.CLEARLY_DIFFERENT_AT
    assert infobox.Comparison(**base, score=line).clearly_different
    assert not infobox.Comparison(**base, score=line - 0.1).clearly_different
    assert not infobox.Comparison(**base, score=None).clearly_different
    agreeing = dict(base, verdict=infobox.AGREE)
    assert not infobox.Comparison(**agreeing, score=250.0).clearly_different


def test_image_difference_is_near_zero_for_one_image_and_high_for_two(tmp_path):
    from PIL import Image

    Image.new("RGB", (200, 100), (0, 83, 165)).save(tmp_path / "blue.png")
    Image.new("RGB", (200, 100), (0, 83, 165)).save(tmp_path / "blue_copy.png")
    Image.new("RGB", (200, 100), (110, 220, 200)).save(tmp_path / "mint.png")
    assert infobox.image_difference(tmp_path / "blue.png", tmp_path / "blue_copy.png",
                                    tmp_path / "s") < 1
    assert infobox.image_difference(tmp_path / "blue.png", tmp_path / "mint.png",
                                    tmp_path / "s") >= infobox.CLEARLY_DIFFERENT_AT


def test_image_difference_sees_a_small_region_a_mean_would_average_away(tmp_path):
    # The Estonian case in miniature: identical flags but for one small shield. A mean over the
    # whole image barely moves; the worst block is where the whole difference is.
    from PIL import Image, ImageChops, ImageDraw

    for name, shield in (("a.png", (220, 30, 40)), ("b.png", (30, 60, 200))):
        img = Image.new("RGB", (256, 256), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.rectangle((0, 160, 256, 256), fill=(0, 150, 60))
        draw.rectangle((112, 40, 144, 80), fill=shield)
        img.save(tmp_path / name)
    worst = infobox.image_difference(tmp_path / "a.png", tmp_path / "b.png", tmp_path / "s")
    a = Image.open(tmp_path / "a.png").resize((128, 128))
    b = Image.open(tmp_path / "b.png").resize((128, 128))
    histogram = ImageChops.difference(a, b).convert("L").histogram()
    mean = sum(i * n for i, n in enumerate(histogram)) / sum(histogram)
    assert worst > 8 * mean


def test_scoring_downloads_nothing_when_nothing_disagrees(tmp_path):
    class NoNetwork:
        def get(self, *a, **k):
            raise AssertionError("no disagreement, so nothing should be fetched")

    rows = [infobox.Comparison("EE-37", "flag", "a.svg", "a.svg", infobox.AGREE, "x")]
    assert infobox.score(rows, tmp_path, tmp_path / "cache", NoNetwork()) == rows


def test_a_refusal_of_the_file_server_ends_the_scoring(tmp_path, monkeypatch):
    # Any other failure leaves one score empty and goes on to the next picture; this one must not.
    def refused(self, url):
        raise pace.ServerStop("refused")

    (tmp_path / "A-f1.svg").write_bytes(b"x")
    monkeypatch.setattr(commons, "addresses", lambda names, http: {n: "https://upload.wikimedia.org/" + n for n in names})
    monkeypatch.setattr(commons.FileServer, "read", refused)
    with pytest.raises(pace.ServerStop):
        infobox.score([infobox.Comparison("A", "flag", "a.svg", "b.svg", infobox.DISAGREE, "x")], tmp_path,
                      tmp_path / "cache", object())


def test_rulings_read_only_settled_questions():
    qs = [questions.Question("A", "flag1", "?", verdict="not-a-problem"),
          questions.Question("B", "flag1", "?")]
    assert infobox.rulings(qs) == {("A", "flag1"): "not-a-problem"}


def test_the_report_round_trips(tmp_path):
    infobox.write_report([ORKHON], tmp_path)
    assert infobox.load_report(tmp_path) == [ORKHON]


# --- comparing a few countries again ----------------------------------------------


def test_comparing_some_regions_again_replaces_theirs_and_keeps_the_rest():
    # A refetch of 21 countries must not leave the other 240 with no rows, nor these 21
    # still saying a file is set aside when it has since been fetched.
    stale = infobox.Comparison("DNK", "flag", "", "Flag of Denmark.svg", infobox.OFFERS_REJECTED, "x")
    gone = infobox.Comparison("DNK", "arms", "Old arms.svg", "", infobox.NO_INFOBOX_FILE, "x")
    other = infobox.Comparison("EE-37", "flag", "a.svg", "a.svg", infobox.AGREE, "x")
    fresh = infobox.Comparison("DNK", "flag", "Flag of Denmark.svg", "Flag of Denmark.svg",
                               infobox.AGREE, "x")
    got = infobox.merged([stale, gone, other], ["DNK"], [fresh])
    assert sorted((c.code, c.role, c.verdict) for c in got) == [
        ("DNK", "flag", infobox.AGREE), ("EE-37", "flag", infobox.AGREE)]


# --- the file only the infobox names ---------------------------------------------
#
# Bungoma is the case: the infobox shows a flag, Wikidata's item has no
# P41, and the card has none at all.

BUNGOMA = "{{Infobox settlement\n| image_flag = Flag of Bungoma County.gif\n}}"
NAIROBI = "{{Infobox settlement\n| image_flag = Flag of Kenya.svg\n| image_shield = Arms.svg\n}}"


class Page:
    """A row of the Wikipedia mirror's index, as `scan` reads one."""

    def __init__(self, code, title, pageid, revid, text, wiki="en"):
        self.code, self.title, self.pageid = code, title, pageid
        self.revid, self.wiki, self.text = revid, wiki, text


def scan_one(pages, layers=(), **kwargs):
    index = {p.code: p for p in pages}
    return infobox.scan(sorted(index), index, lambda p: p.text,
                        lambda code: list(layers), **kwargs)


def test_a_region_with_no_file_in_any_layer_offers_the_infobox_file():
    page = Page("KE-03", "Bungoma County", 2928204, 1373000001, BUNGOMA)
    got = scan_one([page])
    assert [(o.code, o.role, o.file, o.state) for o in got] == [
        ("KE-03", "flag", "Flag of Bungoma County.gif", infobox.STATE_OFFER)]
    assert got[0].format == "gif"
    assert got[0].country == "KEN"
    assert got[0].name == "Bungoma County"


def test_a_role_some_layer_already_fills_is_not_an_offer(tmp_path):
    # The whole list is "the card has none". A flag in assets/media or data/commons is not a gap,
    # and the infobox disagreeing with it is the *other* report's business.
    page = Page("KE-03", "Bungoma County", 2928204, 1373000001, BUNGOMA)
    assert scan_one([page], layers=[("flag", 1, tmp_path / "KE-03-f1.svg")]) == []


def test_a_region_with_no_stored_article_contributes_nothing():
    # A gap in the mirror is not a finding about the region.
    assert infobox.scan(["KE-03"], {}, lambda p: "", lambda c: []) == []


def test_a_region_ruled_to_have_no_flag_is_listed_but_not_offered():
    # The 39 contradictions of the iso3166-flags seed are a person's to settle,
    # one at a time, and a script that staged them would settle all 39 by itself.
    page = Page("KE-03", "Bungoma County", 2928204, 1373000001, BUNGOMA)
    got = scan_one([page], ruled={("KE-03", "flag")})
    assert [(o.state, o.role) for o in got] == [(infobox.STATE_RULED, "flag")]


def test_a_file_already_ruled_reject_is_listed_as_rejected_not_offered():
    page = Page("KE-03", "Bungoma County", 2928204, 1373000001, BUNGOMA)
    got = scan_one([page], rejected={("KE-03", "flag", "Flag of Bungoma County.gif")})
    assert [o.state for o in got] == [infobox.STATE_REJECTED]


def test_the_offers_list_round_trips_through_its_tsv(tmp_path):
    page = Page("KE-03", "Bungoma County", 2928204, 1373000001, BUNGOMA)
    offers = scan_one([page])
    path = infobox.write_offers(offers, tmp_path)
    assert infobox.read_offers(path) == offers


def test_the_attribution_note_names_the_article_and_revision_and_not_wikidata():
    # A reader must be able to tell the two provenances apart later.
    page = Page("KE-03", "Bungoma County", 2928204, 1373000001, BUNGOMA)
    note = scan_one([page])[0].note
    assert "wiki:en:2928204@1373000001" in note
    assert "Bungoma County" in note
    assert "Wikidata" in note and "infobox" in note
    assert infobox.INFOBOX_MARKER in note


# --- refusing the country's own flag ----------------------------------------------


class Record:
    def __init__(self, flag=(), arms=()):
        self.flag, self.arms = list(flag), list(arms)


def candidates(*rows):
    from src.commons import Candidate

    return [Candidate(code, role, filename) for code, role, filename in rows]


def test_the_national_file_set_comes_from_three_code_joined_sources():
    got = infobox.national_files(
        records={"KEN": Record(flag=["Flag%20of%20Kenya.svg"], arms=["Coat of arms of Kenya.svg"])},
        infoboxes={"KEN": {"flag": "File:Flag of Kenya.svg", "arms": ""}},
        attributions={"KEN": ["Flag of Kenya (alternate).png"]})
    assert got["KEN"] == {"Flag of Kenya.svg", "Coat of arms of Kenya.svg",
                          "Flag of Kenya (alternate).png"}


def test_a_subdivision_showing_its_countrys_own_flag_is_refused():
    national = {"KEN": {"Flag of Kenya.svg"}}
    got = infobox.refuse_national(candidates(("KE-30", "flag", "Flag of Kenya.svg")), national)
    assert got[0].set_aside == infobox.SET_ASIDE_NATIONAL
    assert "KEN" in got[0].detail


def test_the_countrys_own_card_keeps_its_own_flag():
    # The refusal is about a *subdivision* showing the national flag. A country's is its own.
    national = {"KEN": {"Flag of Kenya.svg"}}
    got = infobox.refuse_national(candidates(("KEN", "flag", "Flag of Kenya.svg")), national)
    assert got[0].set_aside == ""


def test_a_regional_flag_named_after_its_country_is_not_refused():
    # Decided on evidence, never on the name: "Flag of Kenya's Nairobi County" is not the
    # national flag, and a name rule would throw it away.
    national = {"KEN": {"Flag of Kenya.svg"}}
    got = infobox.refuse_national(
        candidates(("KE-30", "flag", "Flag of Kenya, Nairobi County.svg")), national)
    assert got[0].set_aside == ""


def test_a_redirect_to_the_national_file_is_refused_too():
    national = {"KEN": {"Flag of Kenya.svg"}}
    got = infobox.refuse_national(candidates(("KE-30", "flag", "Kenyan flag.svg")), national,
                                  {"Kenyan flag.svg": "Flag of Kenya.svg"})
    assert got[0].set_aside == infobox.SET_ASIDE_NATIONAL


def test_a_file_already_set_aside_is_not_re_reasoned():
    from src.commons import Candidate, SET_ASIDE_NOT_CURRENT

    got = infobox.refuse_national(
        [Candidate("KE-30", "flag", "Flag of Kenya.svg", SET_ASIDE_NOT_CURRENT)],
        {"KEN": {"Flag of Kenya.svg"}})
    assert got[0].set_aside == SET_ASIDE_NOT_CURRENT


def image(path: Path, colour):
    from PIL import Image

    Image.new("RGB", (60, 40), colour).save(path)
    return path


def test_the_same_design_under_another_filename_is_refused_on_the_picture(tmp_path):
    # The filename check catches one upload; this catches the national flag saved again under a
    # regional name, which no name rule can see.
    mine, theirs = image(tmp_path / "a.png", (1, 2, 3)), image(tmp_path / "b.png", (1, 2, 3))
    got = infobox.refuse_national_pictures(candidates(("KE-30", "flag", "Some flag.png")),
                                           lambda c: mine, lambda country, role: theirs)
    assert got[0].set_aside == infobox.SET_ASIDE_NATIONAL_PICTURE
    assert "b.png" in got[0].detail


def test_a_genuinely_different_picture_is_kept(tmp_path):
    mine = image(tmp_path / "a.png", (255, 0, 0))
    theirs = image(tmp_path / "b.png", (0, 0, 255))
    got = infobox.refuse_national_pictures(candidates(("KE-30", "flag", "Some flag.png")),
                                           lambda c: mine, lambda country, role: theirs)
    assert got[0].set_aside == ""


def test_a_flag_that_merely_resembles_its_countrys_is_kept(tmp_path):
    """The threshold `reattribute` uses would throw ten real regional flags away.

    Measured over the whole run: the same picture saved twice scores 1.7-2.6, Jersey's parish
    flags and North Macedonia's municipal flags score 19-29 against their national flags, and
    unrelated flags 36 and up. A flag derived from the national one is ordinary vexillology.
    """
    from src.reattribute import MATCH_AT

    assert infobox.SAME_PICTURE_AT < MATCH_AT
    mine = image(tmp_path / "a.png", (200, 0, 0))
    theirs = image(tmp_path / "b.png", (160, 0, 0))     # the same family, not the same picture
    got = infobox.refuse_national_pictures(candidates(("KE-30", "flag", "Some flag.png")),
                                           lambda c: mine, lambda country, role: theirs)
    assert got[0].set_aside == ""


def test_no_national_file_to_compare_refuses_nothing(tmp_path):
    mine = image(tmp_path / "a.png", (1, 2, 3))
    got = infobox.refuse_national_pictures(candidates(("KE-30", "flag", "Some flag.png")),
                                           lambda c: mine, lambda country, role: None)
    assert got[0].set_aside == ""


# --- which infobox, and what the editors wrote beside it --------------------------

GILBERT = """{{Infobox islands
| name = Gilbert Islands
| image_name = Gilberts.png
}}
Some prose.
== History ==
{{Infobox country
| conventional_long_name = Gilbert Islands Colony
| image_flag = Flag of the Gilbert Islands.svg
| year_end = 1979
}}"""

NAVASSA = """{{Infobox islands
| name = Navassa Island
<!-- Navassa does NOT have an official local flag, do NOT add one. -->
| image_flag = Flag of the United States.svg
}}"""


def test_only_the_first_infobox_is_read():
    # KI-G: the article's own {{Infobox islands}} names no flag, and a *predecessor polity's*
    # infobox further down does. Reading past the first one takes one for the other.
    assert infobox.infobox_files(infobox.lead_infobox(GILBERT))["flag"] == ""
    assert infobox.infobox_files(GILBERT)["flag"] == "Flag of the Gilbert Islands.svg"


def test_a_page_with_no_infobox_template_falls_back_to_its_lead():
    text = "Some prose.\n== History ==\n{{Infobox country\n| image_flag = A.svg\n}}"
    assert "image_flag" not in infobox.lead_infobox(text)


def test_an_editors_comment_beside_the_flag_parameter_is_read_back():
    # The strongest refusal signal there is, and `infobox_files` strips it.
    assert "do NOT add one" in infobox.commented(NAVASSA, "flag")
    assert infobox.commented(GILBERT, "flag") == ""


def test_a_commented_flag_is_listed_as_refused_not_offered():
    page = Page("UMI.4_1", "Navassa Island", 1, 2, NAVASSA)
    got = scan_one([page])
    assert got[0].state == infobox.STATE_COMMENT
    assert "do NOT add one" in got[0].detail


# --- the capital's flag, which is the dominant failure ----------------------------


SOFIA_PROVINCE = "{{Infobox settlement\n| image_flag = BG Sofia flag.svg\n}}"


def test_the_file_the_capitals_own_article_shows_is_refused():
    # 13 of the 25 Bulgarian contradictions are byte-identical to the city's own file.
    page = Page("BGR.21_1", "Sofia Province", 1, 2, SOFIA_PROVINCE)
    got = scan_one([page], capitals={"BGR.21_1": ["Sofia"]},
                   capital_files=lambda code: {"BG Sofia flag.svg"})
    assert got[0].state == infobox.STATE_CAPITAL


def test_a_file_that_is_already_another_regions_card_is_refused():
    # Sofia Province's infobox names the deck's flag for Sofia City Province, and the city is
    # not even inside the province. Staging it puts one picture on two cards.
    page = Page("BGR.21_1", "Sofia Province", 1, 2, SOFIA_PROVINCE)
    got = scan_one([page], capitals={"BGR.21_1": ["Sofia"]},
                   used={"BG Sofia flag.svg": "BGR.5_1"})
    assert got[0].state == infobox.STATE_DUPLICATE
    assert "BGR.5_1" in got[0].detail


def test_a_file_the_region_already_carries_as_its_emblem_is_not_offered_as_its_flag():
    # Bahrain's governorate emblems were moved out of the flag slot on 2026-09-17; the infobox
    # still calls them flags, and offering them back would undo the move.
    page = Page("BGR.21_1", "Sofia Province", 1, 2, SOFIA_PROVINCE)
    got = scan_one([page], used={"BG Sofia flag.svg": "BGR.21_1"})
    assert got[0].state == infobox.STATE_OWN_CARD
    assert "emblem" in got[0].detail


def test_two_regions_of_one_list_wanting_the_same_file_stage_neither():
    pages = [Page("BGR.21_1", "Sofia Province", 1, 2, SOFIA_PROVINCE),
             Page("BGR.9_1", "Another Province", 3, 4, SOFIA_PROVINCE)]
    got = scan_one(pages)
    assert {o.state for o in got} == {infobox.STATE_DUPLICATE}


def test_a_filename_naming_the_capital_and_not_the_region_is_for_a_person():
    page = Page("BGR.21_1", "Sofia Province", 1, 2, SOFIA_PROVINCE)
    got = scan_one([page], capitals={"BGR.21_1": ["Sofia"]})
    assert got[0].state == infobox.STATE_LOOK
    assert "Sofia" in got[0].detail


def test_a_region_named_after_its_capital_keeps_its_own_flag():
    # The test has to be two-sided, or every region named after its capital loses its flag.
    assert infobox.looks_like_the_capitals("Flag of Bungoma County.gif", "Bungoma County",
                                           ["Bungoma"]) == ""
    assert infobox.looks_like_the_capitals("Flag of Sofia Municipality.svg", "Sofia Province",
                                           ["Sofia"]) != ""


def test_a_capital_cell_with_two_capitals_or_a_qualifier_reads_as_names():
    assert infobox.capital_names("Sucre / La Paz") == ["Sucre", "La Paz"]
    assert infobox.capital_names("Artashat (Armenia)") == ["Artashat"]
    assert infobox.capital_names("-") == []


# --- the same refusals at fetch time ----------------------------------------------


def test_the_fetch_refuses_a_file_another_region_already_carries():
    got = infobox.refuse_duplicates(candidates(("BGR.21_1", "flag", "BG Sofia flag.svg")),
                                    {"BG Sofia flag.svg": "BGR.5_1"})
    assert got[0].set_aside == infobox.SET_ASIDE_DUPLICATE


def test_the_fetch_refuses_a_file_the_region_already_carries_in_the_other_role():
    # Only an empty role reaches the fetch (a filled one is skipped before), so a region holding
    # the file holds it in the other role: Bahrain's Capital Governorate, whose emblem the
    # infobox offers as its flag. One picture on the region's two cards is refused, not staged.
    got = infobox.refuse_duplicates(
        candidates(("BHR.1_1", "flag", "Bahrain Capital Governorate Flag.svg")),
        {"Bahrain Capital Governorate Flag.svg": "BHR.1_1"})
    assert got[0].set_aside == infobox.SET_ASIDE_OWN_CARD


def test_the_fetch_refuses_two_candidates_wanting_one_file():
    got = infobox.refuse_duplicates(candidates(("A", "flag", "One.svg"), ("B", "flag", "One.svg")),
                                    {})
    assert [c.set_aside for c in got] == [infobox.SET_ASIDE_DUPLICATE] * 2


# --- a filename that says which region it belongs to ------------------------------
#
# Both capital rules need this or they take real flags away: without it, over the whole list the
# capital's-article rule refuses `Flag of Jalapa Department, Guatemala.svg` and four more like
# it, and the filename rule refuses thirteen Latvian municipalities named in Latvian.


def is_type(word: str) -> bool:
    return word in {"department", "province", "canton", "region", "county", "municipality"}


def test_a_filename_naming_the_regions_type_is_the_regions():
    # Whoever else's article shows it, a file naming a department is the department's - and
    # `Silistra-coat-of-arms.svg` names only a word the province and its capital share, which
    # is why the capital rule reads the *type* and not the name.
    assert infobox.names_the_type("Flag of Jalapa Department, Guatemala.svg", is_type)
    assert infobox.names_the_type("Bandera de la Region de Kostanay.png", is_type)
    assert not infobox.names_the_type("Silistra-coat-of-arms.svg", is_type)


def test_a_filename_naming_the_region_in_its_own_language_is_the_regions():
    # `novads` is Latvian for municipality, so only the native name recognises it.
    assert infobox.names_the_region("Bauskas novads COA.svg",
                                    ["Bauska Municipality", "Bauskas novads"], is_type)
    assert not infobox.names_the_region("Bauskas novads COA.svg", ["Bauska Municipality"], is_type)


def test_the_capitals_article_does_not_refuse_a_file_that_names_the_region():
    # A capital's own article commonly shows its province's flag as context, which is not the
    # same claim as the province's infobox showing the *city's*.
    page = Page("GTM.10_1", "Jalapa Department", 1, 2,
                "{{Infobox settlement\n| image_flag = Flag of Jalapa Department.svg\n}}")
    got = infobox.scan(["GTM.10_1"], {"GTM.10_1": page}, lambda p: p.text, lambda c: [],
                       names={"GTM.10_1": ["Jalapa Department"]},
                       capital_files=lambda c: {"Flag of Jalapa Department.svg"},
                       capitals={"GTM.10_1": ["Jalapa"]}, is_type=is_type)
    assert got[0].state == infobox.STATE_OFFER


def test_a_templates_own_section_header_is_not_a_refusal():
    # 18 of the 20 comments a plain read takes as refusals are these.
    for boilerplate in ("<!-- images and maps --------- -->", "<!-- location -->",
                        "<!-- ISO 639-2 code e.g. \"fr\" for French. -->"):
        text = "{{Infobox\n" + boilerplate + "\n| image_flag = A.svg\n}}"
        assert infobox.commented(text, "flag") == "", boilerplate


def test_a_comment_that_says_there_is_no_flag_is_a_refusal():
    for said in ("<!-- Navassa does NOT have an official local flag, do NOT add one. -->",
                 "<!-- not official flag? -->"):
        text = "{{Infobox\n" + said + "\n| image_flag = A.svg\n}}"
        assert infobox.commented(text, "flag") != "", said


# --- the parameters the offers scan reads, and the namespace aliases --------------
#
# Measured 2026-09-16 over the stored English pages: each of these, unread, costs real pictures.


def test_the_offers_scan_reads_a_seal_as_an_emblem():
    # A seal on a region whose card has no emblem at all is exactly the picture the scan is for,
    # and Wikidata's own P158 seal is already staged as one.
    text = "{{Infobox\n| image_seal = Seal of Ohio.svg\n}}"
    assert infobox.infobox_files(text, infobox.OFFER_PARAMS)["arms"] == "Seal of Ohio.svg"


def test_a_coat_of_arms_still_beats_a_seal_where_both_are_given():
    text = "{{Infobox\n| image_seal = Seal.svg\n| image_shield = Arms.svg\n}}"
    assert infobox.infobox_files(text, infobox.OFFER_PARAMS)["arms"] == "Arms.svg"


def test_a_parameter_name_written_with_spaces_is_read():
    # Unlisted, `image coat of arms` costs 9 Mayotte and Saint-Pierre communes their blasons; a
    # spaced name is read like any other, so the name need only be in the list.
    text = "{{Infobox\n| image coat of arms = Blason.svg\n}}"
    assert infobox.infobox_files(text, infobox.OFFER_PARAMS)["arms"] == "Blason.svg"


def test_a_blank_emblem_parameter_is_read():
    text = "{{Infobox\n| image_blank_emblem = Emblem.png\n}}"
    assert infobox.infobox_files(text, infobox.OFFER_PARAMS)["arms"] == "Emblem.png"


def test_another_wikis_name_for_the_file_namespace_is_stripped():
    # 585 of 15,990 stored values carry one, and a surviving alias silently defeats every
    # filename comparison in this module.
    for written in ("ファイル:Flag of Estonia.svg", "Archivo:Flag of Estonia.svg",
                    "Fichier:Flag_of_Estonia.svg", "Bestand:Flag of Estonia.svg",
                    "Datei:Flag of Estonia.svg", "Tập tin:Flag of Estonia.svg"):
        assert infobox.normalise(written) == "Flag of Estonia.svg", written


def test_a_colon_inside_a_real_title_is_not_a_namespace():
    # A Latin prefix must be a named alias: one stored value begins `Quarterly:`, which is
    # heraldic prose, and stripping it would invent a different filename.
    assert infobox.normalise("Bandera de Lima: Peru.svg") == "Bandera de Lima: Peru.svg"
    assert infobox.normalise("Quarterly: arms of Someone.svg") == "Quarterly: arms of Someone.svg"


def test_a_logo_or_wordmark_is_refused_rather_than_staged():
    # A wordmark with no picture under the lettering is not a card, because masking its
    # lettering leaves nothing to teach.
    page = Page("XX.1_1", "Somewhere", 1, 2,
                "{{Infobox settlement\n| image_seal = Logo of Somewhere.svg\n}}")
    got = infobox.scan(["XX.1_1"], {"XX.1_1": page}, lambda p: p.text, lambda c: [])
    assert [(o.role, o.state) for o in got] == [("arms", infobox.STATE_LOGO)]
    # the look says it is a look, and leaves the call to a person
    assert "a person's call" in got[0].detail


def test_a_placeholder_image_is_refused_by_state_even_where_a_person_chose_it():
    # A stand-in an infobox shows for a missing picture is no region's flag (2026-10-19).
    page = Page("XX.1_1", "Somewhere", 1, 2,
                "{{Infobox settlement\n| image_flag = Flag_of_None.svg\n"
                "| image_shield = Coat of arms placeholder.svg\n}}")
    got = scan_one([page], chosen={("XX.1_1", "flag"): "Flag of None.svg"})
    assert [(o.role, o.state, o.detail) for o in got] == [
        ("arms", infobox.STATE_PLACEHOLDER, infobox.DETAIL_PLACEHOLDER),
        ("flag", infobox.STATE_PLACEHOLDER, infobox.DETAIL_PLACEHOLDER)]
    # a rejected file stays `rejected`: the stronger, a person's, statement
    rejected = scan_one([page], rejected={("XX.1_1", "flag", "Flag of None.svg")})
    assert {o.role: o.state for o in rejected}["flag"] == infobox.STATE_REJECTED


def test_the_placeholder_list_is_names_not_a_pattern():
    for name in ("No flag.svg", "no_flag.svg", "Flag of None.svg", "Blank.png", "Blank.svg",
                 "Placeholder.svg", "Flag placeholder.png", "Coat of arms placeholder.svg"):
        assert infobox.is_placeholder(name), name
    # real files that the broader words would have caught
    for name in ("Unknown Flag of the Popular Mobilization Forces.png", "CHE Ticino Flag.svg",
                 "Flag of Blankenberge.svg", "Flag of Nonea.svg", "Seal of White Nile State.png",
                 "Flag white green 5x3.svg", "Coat of arms of Quebec (without crown).svg"):
        assert not infobox.is_placeholder(name), name


# --- a file the fetch's currency rules refuse (2026-10-19) --------------------------------
#
# Without this, Andorra's parishes would stand as `open-question` offers with `Hypothetical flag
# of Canillo.svg`: the scan applies `commons.NOT_CURRENT`, as `--fetch-infobox` does.

CANILLO = "{{Infobox settlement\n| image_flag = Hypothetical flag of Canillo.svg\n}}"


def test_a_filename_that_says_it_is_not_current_is_refused_by_state():
    page = Page("AND.2_1", "Canillo", 1, 2, CANILLO)
    got = scan_one([page], asked={("AND.2_1", "flag"): "AND.2_1 flag1"})
    assert [(o.role, o.state, o.detail) for o in got] == [
        ("flag", infobox.STATE_NOT_CURRENT, commons.SET_ASIDE_NOT_CURRENT)]
    # a closed range in brackets is history too: ET-SO's infobox shows the 1994-2008 flag
    page = Page("ET-SO", "Somali Region", 1, 2,
                "{{Infobox settlement\n| image_flag = Flag of the Somali Region (1994-2008).svg\n}}")
    assert scan_one([page])[0].state == infobox.STATE_NOT_CURRENT


def test_not_current_speaks_before_the_capital_rules_and_the_looks():
    # What the file says of itself comes first, as in the category walk: `San Juan Old
    # Shield.svg` is both the capital's file and an old shield, and says the latter.
    page = Page("DOM.26_1", "San Juan Province", 1, 2,
                "{{Infobox settlement\n| image_shield = San Juan Old Shield.svg\n}}")
    got = scan_one([page], capitals={"DOM.26_1": ["San Juan de la Maguana"]},
                   capital_files=lambda code: {"San Juan Old Shield.svg"}, is_type=is_type)
    assert got[0].state == infobox.STATE_NOT_CURRENT
    page = Page("XX.1_1", "Somewhere", 1, 2,
                "{{Infobox settlement\n| image_seal = Former logo of Somewhere.svg\n}}")
    assert scan_one([page])[0].state == infobox.STATE_NOT_CURRENT


def test_a_persons_choice_lifts_not_current_and_a_reject_does_not():
    # The fetch's own treatment (`commons.choose_offered`): evidence about the file, which a
    # person's row for this very file outranks; a `reject` is the one thing a choice does not.
    page = Page("AND.2_1", "Canillo", 1, 2, CANILLO)
    chosen = scan_one([page], chosen={("AND.2_1", "flag"): "Hypothetical_flag_of_Canillo.svg"})
    assert [(o.state, o.detail) for o in chosen] == [
        (infobox.STATE_OFFER, infobox.STATE_CHOSEN_DETAIL)]
    other = scan_one([page], chosen={("AND.2_1", "flag"): "Flag of Canillo.svg"})
    assert other[0].state == infobox.STATE_NOT_CURRENT
    rejected = scan_one([page], rejected={("AND.2_1", "flag", "Hypothetical flag of Canillo.svg")},
                        chosen={("AND.2_1", "flag"): "Hypothetical flag of Canillo.svg"})
    assert rejected[0].state == infobox.STATE_REJECTED


def test_a_readings_choice_meets_the_not_current_refusal():
    page = Page("AND.2_1", "Canillo", 1, 2, "{{Infobox settlement\n}}")
    got = scan_one([page], put_forward=forward("AND.2_1", "flag", "Hypothetical flag of Canillo.svg"))
    assert got[0].state == infobox.STATE_NOT_CURRENT
    assert infobox.READING_ORIGIN in got[0].detail


def test_a_commons_category_filing_the_file_as_not_current_refuses_it_where_known_offline():
    page = Page("PA-7", "Los Santos Province", 1, 2,
                "{{Infobox settlement\n| image_flag = Bandera de la Provincia de Los Santos.svg\n}}")
    cats = {"Bandera de la Provincia de Los Santos.svg": ["SVG historical flags of Panama"]}
    got = scan_one([page], file_categories=lambda name: cats.get(name, []))
    assert [(o.state, o.detail) for o in got] == [
        (infobox.STATE_NOT_CURRENT, f"{commons.SET_ASIDE_CATEGORY}: SVG historical flags of Panama")]
    # without the categories the scan is unchanged
    assert scan_one([page])[0].state == infobox.STATE_OFFER


def test_near_misses_of_the_not_current_rules_stay_offers():
    # A bracketed year alone is a version, not a range (2026-09-17); `old` and `former` only as
    # words; a category whose word describes a place, not the picture.
    for name in ("Flag of Cusco (2021).svg", "Flag of Oldham.svg", "Flag of Gold Coast.svg",
                 "Coat of arms of Boldesti-Scaeni.svg", "Flag of Bolderaja 2014.svg"):
        page = Page("XX.1_1", "Somewhere", 1, 2, f"{{{{Infobox settlement\n| image_flag = {name}\n}}}}")
        got = scan_one([page])
        assert [(o.file, o.state) for o in got] == [(name, infobox.STATE_OFFER)], name
    assert infobox.not_current("Flag of Victoria (Australia).svg",
                               ["Flags of former colonies of the United Kingdom",
                                "Coats of arms of historical regions of Finland"]) == ""


# --- the four ways out of the capital rules, measured 2026-09-17 over their own 44 rows ------
#
# Each lifts rows a review ruled wrongly refused, and costs no correct refusal. The Bulgarian
# province-versus-city case is what these rules exist to catch, and it must still be caught.


GTM_SACATEPEQUEZ = ("{{Infobox settlement\n"
                    "| image_shield = Escudo de armas de Sacatepéquez.svg\n}}")


def test_a_file_the_regions_own_wikidata_item_names_is_the_regions():
    # R1. Guatemala's Sacatepéquez has this very file as its `P94`, and lost it to the capital's
    # article showing it - the city borrowing the department's arms, read backwards.
    page = Page("GTM.16_1", "Sacatepéquez Department", 1, 2, GTM_SACATEPEQUEZ)
    refused = scan_one([page], capitals={"GTM.16_1": ["Antigua Guatemala"]},
                       capital_files=lambda code: {"Escudo de armas de Sacatepéquez.svg"})
    assert refused[0].state == infobox.STATE_CAPITAL
    lifted = scan_one([page], capitals={"GTM.16_1": ["Antigua Guatemala"]},
                      capital_files=lambda code: {"Escudo de armas de Sacatepéquez.svg"},
                      own_files=lambda code: {"arms": {"Escudo de armas de Sacatepéquez.svg"}})
    assert lifted[0].state == infobox.STATE_OFFER


def test_the_regions_own_item_says_nothing_about_a_filename_that_reads_as_branding():
    # Measured over the 66 filename-`logo` rows: consulting the item there would have flipped
    # one correct refusal and none of the 36 wrong ones. The look is about the picture.
    page = Page("XX.1_1", "Somewhere", 1, 2,
                "{{Infobox settlement\n| image_seal = Logo of Somewhere.svg\n}}")
    got = scan_one([page], own_files=lambda code: {"arms": {"Logo of Somewhere.svg"}})
    assert got[0].state == infobox.STATE_LOGO


def test_a_type_word_in_the_countrys_own_language_names_the_region():
    # R2. `novads` is what the register writes and `novada` what a Commons title writes, and
    # that one genitive cost five Latvian municipalities their own arms and flags.
    assert not infobox.names_the_type("Jēkabpils novada ģerbonis.svg", is_type)
    assert infobox.names_the_type("Jēkabpils novada ģerbonis.svg", is_type,
                                  native=("novads", "novada"))
    assert infobox.looks_like_the_capitals("Jēkabpils novada ģerbonis.svg",
                                           ["Jēkabpils Municipality"], ["Jēkabpils"], is_type,
                                           native=("novada",)) == ""


def test_a_native_type_word_does_not_have_to_be_spelled_with_its_diacritics():
    assert infobox.names_the_type("Bandera del Departamento de Ahuachapán.PNG", is_type,
                                  native=("departamento",))


def test_a_filename_naming_the_region_and_not_the_capital_is_the_regions():
    # R3, and the guard is the whole rule: the Dominican Republic's San Juan province has San
    # Juan de la Maguana for a capital, and `San Juan Old Shield.svg` is the city's.
    assert infobox.names_the_region_not_the_capital(
        "Escudo de armas de Sacatepéquez.svg", ["Sacatepéquez"], ["Antigua Guatemala"])
    assert not infobox.names_the_region_not_the_capital(
        "San Juan Old Shield.svg", ["San Juan"], ["San Juan de la Maguana"])
    assert not infobox.names_the_region_not_the_capital(
        "Flag of Sofia.svg", ["Sofia Province"], ["Sofia"])


def test_a_region_whose_capital_nobody_has_written_down_is_named_by_its_own_filename():
    assert infobox.names_the_region_not_the_capital(
        "Coat of arms of Staro Nagoričane.svg", ["Staro Nagoričane"], [])


def test_the_regions_own_article_being_its_capitals_is_read_as_one_place():
    # R4. Nelson Region is a unitary authority: English Wikipedia writes one article and titles
    # it after the town, and the city council is the regional council.
    assert infobox.same_article_as_its_capital("Nelson, New Zealand", ["Nelson"])
    assert infobox.same_article_as_its_capital("Princes Town (region)", ["Princes Town"])
    # Naming the capital is not being about it - these are separate articles about two things.
    assert not infobox.same_article_as_its_capital("Canton of Grevenmacher", ["Grevenmacher"])
    assert not infobox.same_article_as_its_capital("Port Louis District", ["Port Louis"])
    assert not infobox.same_article_as_its_capital("Sofia Province", ["Sofia"])


def test_a_coextensive_region_keeps_the_file_its_capitals_name_carries():
    page = Page("NZ-NSN", "Nelson, New Zealand", 1, 2,
                "{{Infobox settlement\n| image_flag = Flag of Nelson.svg\n}}")
    got = scan_one([page], names={"NZ-NSN": ["Nelson Region"]},
                   capitals={"NZ-NSN": ["Nelson"]}, is_type=is_type)
    assert got[0].state == infobox.STATE_OFFER
    assert infobox.SAME_ARTICLE in got[0].detail


def test_a_region_that_is_its_capital_is_named_in_a_table_where_no_article_says_so():
    # Banaadir *is* Mogadishu; no file evidence can say so, so it is a ruling.
    page = Page("SO-BN", "Banaadir", 1, 2,
                "{{Infobox settlement\n| image_flag = Flag of Mogadishu, Somalia.svg\n}}")
    got = scan_one([page], capitals={"SO-BN": ["Mogadishu"]},
                   capital_files=lambda code: {"Flag of Mogadishu, Somalia.svg"})
    assert got[0].state == infobox.STATE_OFFER
    assert "SO-BN" in infobox.COEXTENSIVE_WITH_CAPITAL


def test_the_citys_picture_never_displaces_the_regions_own():
    # The precondition on the ruling: a region whose own item answers this role is not simply
    # the city for the purpose of this picture.
    page = Page("SOM.3_1", "Banaadir", 1, 2,
                "{{Infobox settlement\n| image_flag = Flag of Mogadishu, Somalia.svg\n}}")
    got = scan_one([page], capitals={"SOM.3_1": ["Mogadishu"]},
                   capital_files=lambda code: {"Flag of Mogadishu, Somalia.svg"},
                   own_files=lambda code: {"flag": {"Flag of Banaadir.svg"}})
    assert got[0].state == infobox.STATE_CAPITAL


def test_the_bulgarian_province_against_its_city_is_still_refused():
    # The case all of this exists to catch: 25 provinces show their namesake city's flag.
    page = Page("BGR.21_1", "Sofia Province", 1, 2, SOFIA_PROVINCE)
    for extra in ({}, {"own_files": lambda code: {"arms": {"Something else.svg"}}},
                  {"native_types": lambda code: ("oblast",)}):
        got = scan_one([page], capitals={"BGR.21_1": ["Sofia"]},
                       capital_files=lambda code: {"BG Sofia flag.svg"}, is_type=is_type, **extra)
        assert got[0].state == infobox.STATE_CAPITAL, extra


# --- the filename look, and the ruling that lifts it -------------------------------


def test_the_widened_look_catches_the_two_word_boundaries_it_missed():
    # A look that catches more costs a reviewer's attention; a verdict that catches more costs
    # pictures. That is why this could be widened and the refusal could not.
    for name in ("Rakhinelogo.jpg", "Slogan of Busan is good.svg", "Logo of Bengo Province.svg",
                 "Kunsill Lokali San Gwann - Logo.png", "TaranakiRegionalCouncil-logo.svg"):
        assert infobox.LOGO_OR_WORDMARK.search(name), name
    for name in ("Coat of arms of Escuintla.svg", "Flag of Nelson.svg"):
        assert not infobox.LOGO_OR_WORDMARK.search(name), name


def test_a_file_a_person_chose_is_offered_whatever_a_look_says():
    # The 32 Vietnamese, Cambodian, Burmese and Nigerian emblems the 2026-09-17 review kept:
    # the rule withholds, the ruling releases, and the ruling is written down per file.
    page = Page("VN-02", "Lào Cai Province", 1, 2,
                "{{Infobox settlement\n| image_seal = Logo tỉnh Lào Cai.svg\n}}")
    got = scan_one([page], chosen={("VN-02", "arms"): "Logo tỉnh Lào Cai.svg"})
    assert got[0].state == infobox.STATE_OFFER
    assert got[0].detail == infobox.STATE_CHOSEN_DETAIL


def test_a_choice_does_not_bring_back_a_file_ruled_reject():
    # A rejection is the same person saying never again, and it is the one thing a choice on the
    # same cell does not outrank.
    page = Page("VN-02", "Lào Cai Province", 1, 2,
                "{{Infobox settlement\n| image_seal = Logo tỉnh Lào Cai.svg\n}}")
    got = scan_one([page], chosen={("VN-02", "arms"): "Logo tỉnh Lào Cai.svg"},
                   rejected={("VN-02", "arms", "Logo tỉnh Lào Cai.svg")})
    assert got[0].state == infobox.STATE_REJECTED


# --- the capital's article, where it is the region's own ---------------------------
#
# Nelson Region is a unitary authority whose region and city share one article, so "the
# capital's article shows this file" is true of the region's own article (2026-09-17).


class MirrorPage:
    """A row of the Wikipedia mirror's index, as the cli helpers read one."""

    def __init__(self, file):
        self.file = file


def test_a_capital_page_that_is_the_regions_own_page_is_not_the_capitals_evidence(tmp_path):
    from src import cli

    pages = {"NZ-NSN": MirrorPage("en/61978.json"), "BGR.21_1": MirrorPage("en/1.json")}
    capital_pages = {"NZ-NSN": [{"file": "en/61978.json"}], "BGR.21_1": [{"file": "en/2.json"}]}
    assert cli._coextensive(pages, capital_pages) == {"NZ-NSN": infobox.SAME_ARTICLE}


def test_no_capital_article_at_all_is_a_gap_in_the_mirror_and_not_coextensivity():
    # The loose form - "no capital page stored, so assume one place" - flips `LU-GR` and
    # `LU-RD`, whose capitals have only a Luxembourgish article.
    from src import cli

    pages = {"LU-GR": MirrorPage("en/3.json"), "LU-RD": MirrorPage("en/4.json")}
    assert cli._coextensive(pages, {}) == {}
    assert cli._coextensive(pages, {"LU-GR": []}) == {}


# --- an open question holds the file back until somebody answers it ----------------
#
# `CPV.7_1` Praia: a reading raised a question on its flag - the refusal was wrong, but the file
# is under a Commons mass deletion request - and a rule fix turns the refusal into a live `offer`.
# Unless the fetch reads the question, `--fetch-infobox CPV --apply` would stage the file before
# anybody rules on it.

PRAIA = "{{Infobox settlement\n| image_flag = Flag of Praia.svg\n}}"
PRAIA_ASKED = {("CPV.7_1", "flag"): "CPV.7_1 flag1, opened 2026-09-17 by images+infobox"}


def praia(**kwargs):
    page = Page("CPV.7_1", "Praia", 14985556, 1355736759, PRAIA)
    return scan_one([page], names={"CPV.7_1": ["Praia"]}, capitals={"CPV.7_1": ["Praia"]},
                    capital_files=lambda code: {"Flag of Praia.svg"}, is_type=is_type, **kwargs)


def test_praia_was_a_live_offer_with_nothing_holding_it_back():
    got = praia()
    assert got[0].state == infobox.STATE_OFFER
    assert "coextensive with its capital" in got[0].detail


def test_an_open_question_on_the_cell_holds_the_offer_back():
    got = praia(asked=PRAIA_ASKED)
    assert got[0].state == infobox.STATE_ASKED
    assert "CPV.7_1 flag1" in got[0].detail


def test_the_question_is_per_role():
    got = praia(asked={("CPV.7_1", "emblem"): "CPV.7_1 emblem1"})
    assert got[0].state == infobox.STATE_OFFER


def test_a_choice_for_this_very_file_is_the_answer_and_releases_it():
    # choices.tsv is where the answer to a picture question is written, file by file; a row for
    # exactly this file is the ruling the question was waiting for.
    got = praia(asked=PRAIA_ASKED, chosen={("CPV.7_1", "flag"): "Flag of Praia.svg"})
    assert (got[0].state, got[0].detail) == (infobox.STATE_OFFER, infobox.STATE_CHOSEN_DETAIL)


def test_evidence_about_the_file_is_shown_before_the_open_question():
    # The question is what a person answers next, and a refusal that says something about the
    # file is what they answer it from - so a logo, a capital's file or a ruling keeps its state.
    page = Page("XX.1_1", "Somewhere", 1, 2,
                "{{Infobox settlement\n| image_seal = Logo of Somewhere.svg\n}}")
    got = scan_one([page], asked={("XX.1_1", "emblem"): "XX.1_1 emblem1"})
    assert got[0].state == infobox.STATE_LOGO
    page = Page("KE-03", "Bungoma County", 2928204, 1373000001, BUNGOMA)
    got = scan_one([page], ruled={("KE-03", "flag")}, asked={("KE-03", "flag"): "KE-03 flag1"})
    assert got[0].state == infobox.STATE_RULED
    got = scan_one([page], rejected={("KE-03", "flag", "Flag of Bungoma County.gif")},
                   asked={("KE-03", "flag"): "KE-03 flag1"})
    assert got[0].state == infobox.STATE_REJECTED


def test_an_open_question_is_not_counted_as_a_second_region_wanting_the_file():
    one = Page("KE-03", "Bungoma County", 1, 2, BUNGOMA)
    two = Page("KE-04", "Elsewhere", 3, 4, BUNGOMA)
    got = scan_one([one, two], asked={("KE-04", "flag"): "KE-04 flag1"})
    assert [(o.code, o.state) for o in got] == [("KE-03", infobox.STATE_OFFER),
                                                ("KE-04", infobox.STATE_ASKED)]


def test_asked_reads_the_picture_fields_of_undecided_rows_only():
    from src import questions

    def row(code, field, verdict=""):
        return questions.Question(code=code, field=field, question="?", source="images",
                                  opened="2026-09-17", verdict=verdict)

    got = infobox.asked([row("A", "flag1"), row("B", "emblem2"), row("C", "emblem1", "resolved"),
                         row("D", "capitalEng"), row("E", "flag1Full"),
                         row("F", "flag1", "deferred")])
    assert sorted(got) == [("A", "flag"), ("B", "emblem"), ("F", "flag")]
    assert "A flag1" in got[("A", "flag")]


def test_the_fetch_holds_back_a_question_opened_after_the_scan():
    # The fetch reads the offers list, which may be older than the question - and a question is
    # usually written by somebody reading that very list.
    from src import commons

    found = [commons.Candidate("CPV.7_1", "flag", "Flag of Praia.svg"),
             commons.Candidate("CPV.4_1", "flag", "Flag of Mosteiros, Cabo Verde.svg"),
             commons.Candidate("KE-03", "flag", "x.svg", "already set aside")]
    got = infobox.hold_asked(found, {**PRAIA_ASKED, ("KE-03", "flag"): "KE-03 flag1"})
    assert [(c.code, c.set_aside) for c in got] == [
        ("CPV.7_1", infobox.SET_ASIDE_ASKED), ("CPV.4_1", ""), ("KE-03", "already set aside")]
    assert "CPV.7_1 flag1" in got[0].detail
    chosen = {("CPV.7_1", "flag"): ("Flag of Praia.svg", "why")}
    assert infobox.hold_asked(found, PRAIA_ASKED, chosen)[0].set_aside == ""


# --- a reading's choice: a candidate, never a choice ------------------------------------
#
# Ruled 2026-09-26 by Jens Nordmark (@nordmarj): a reading's choice ranks below a person's. It puts
# the file forward in place of the infobox's, and every refusal then runs on it unchanged.

READ_WHY = ("put forward 2026-09-26 by a reading, not yet checked by a person: "
            "wiki:en:77@88 (Somewhere) `the flag`; read by a test reader")


def forward(code, role, filename, why=READ_WHY):
    return {(code, role): (filename, why)}


def test_a_readings_choice_does_not_lift_the_look_a_persons_choice_lifts():
    # The replay: the Lao Cai emblem a person's row lifts past the filename
    # look stays behind it when a reading puts the very same file forward.
    page = Page("VN-02", "Lao Cai Province", 1, 2,
                "{{Infobox settlement\n| image_seal = Logo tinh Lao Cai.svg\n}}")
    person = scan_one([page], chosen={("VN-02", "arms"): "Logo tinh Lao Cai.svg"})
    assert person[0].state == infobox.STATE_OFFER
    read = scan_one([page], put_forward=forward("VN-02", "arms", "Logo tinh Lao Cai.svg"))
    assert read[0].state == infobox.STATE_LOGO
    assert infobox.READING_ORIGIN in read[0].detail


def test_a_readings_choice_takes_the_infobox_files_place_and_still_meets_every_refusal():
    page = Page("KE-03", "Bungoma County", 2928204, 1373000001, BUNGOMA)
    got = scan_one([page], put_forward=forward("KE-03", "flag", "Bungoma_county_flag.svg"))
    assert [(o.file, o.state) for o in got] == [("Bungoma county flag.svg", infobox.STATE_OFFER)]
    assert got[0].detail == f"{infobox.READING_ORIGIN} (wiki:en:77@88)"
    assert infobox.INFOBOX_MARKER in got[0].note and "reading" in got[0].note
    # ruled-no-image and open-question are not lifted either
    ruled = scan_one([page], ruled={("KE-03", "flag")},
                     put_forward=forward("KE-03", "flag", "Bungoma county flag.svg"))
    assert ruled[0].state == infobox.STATE_RULED
    asked = scan_one([page], asked={("KE-03", "flag"): "KE-03 flag1"},
                     put_forward=forward("KE-03", "flag", "Bungoma county flag.svg"))
    assert asked[0].state == infobox.STATE_ASKED


def test_a_readings_choice_of_the_capitals_file_is_still_the_capitals():
    got = praia(put_forward=forward("CPV.7_1", "flag", "Flag of Praia.svg"))
    assert got[0].state == infobox.STATE_OFFER   # Praia is coextensive; nothing to refuse
    page = Page("BGR.21_1", "Sofia Province", 1, 2, "{{Infobox settlement\n}}")
    got = scan_one([page], capitals={"BGR.21_1": ["Sofia"]},
                   capital_files=lambda code: {"BG Sofia flag.svg"}, is_type=is_type,
                   put_forward=forward("BGR.21_1", "flag", "BG Sofia flag.svg"))
    assert got[0].state == infobox.STATE_CAPITAL


def test_the_bulgarian_province_stays_refused_when_a_reading_puts_its_citys_flag_forward():
    # The trap: a reading's file must not join `own_files`, which would switch both
    # capital rules off. Replayed under every variant the original test runs.
    page = Page("BGR.21_1", "Sofia Province", 1, 2, SOFIA_PROVINCE)
    for extra in ({}, {"own_files": lambda code: {"arms": {"Something else.svg"}}},
                  {"native_types": lambda code: ("oblast",)}):
        got = scan_one([page], capitals={"BGR.21_1": ["Sofia"]},
                       capital_files=lambda code: {"BG Sofia flag.svg"}, is_type=is_type,
                       put_forward=forward("BGR.21_1", "flag", "BG Sofia flag.svg"), **extra)
        assert got[0].state == infobox.STATE_CAPITAL, extra
    # and the names-the-capital look, with no capital's article to go on
    got = scan_one([page], capitals={"BGR.21_1": ["Sofia"]},
                   put_forward=forward("BGR.21_1", "flag", "BG Sofia flag.svg"))
    assert got[0].state == infobox.STATE_LOOK


def test_a_readings_choice_for_a_region_with_no_stored_article_carries_its_own_citation():
    got = infobox.scan(["KE-03"], {}, lambda p: "", lambda code: [],
                       put_forward=forward("KE-03", "flag", "Bungoma county flag.svg",
                                           "read from wiki:sw:5@6 (Kaunti ya Bungoma)"))
    assert [(o.state, o.wiki, o.pageid, o.revid) for o in got] == [
        (infobox.STATE_OFFER, "sw", "5", "6")]
    assert got[0].citation == "wiki:sw:5@6"
