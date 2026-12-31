"""The dataset evidence a reading packet carries, and the frozen store a `data:` cite resolves in.

A small reports folder is built in a temporary directory and read by the real loader, because the
defects this guards are of joining the wrong unit or printing a value the notes put there.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from src import databundle, safewrite


@pytest.fixture
def reports(tmp_path: Path) -> databundle.Reports:
    folder = tmp_path / "reports"
    folder.mkdir()
    connections = {"countries": {"FIN": {
        "deck_source": "gadm",
        "editions": {"gadm": {"version": "4.1"}, "ovt": {"release": "2026-08-19.0"}, "ne": {"file": "abc"}},
        "missing": {"cod": {"reason": "absent", "detail": "COD-AB holds no first-level units for FIN"}},
        "units": {
            "gadm": {"FIN.1_1": {"name": "Uusimaa", "type": "Region", "type_local": "Maakunta",
                                 "to": {"ovt": ["FI-18", 0.99, 0.98, "same"],
                                        "ne": ["FI-19", 0.31, 0.2, "split"]}}},
            "ovt": {"FI-18": {"iso": "FI-18", "iso_status": "ok", "name": "Uusimaa", "type": "region", "to": {}}},
            "ne": {"FI-19": {"iso": "FI-19", "iso_status": "ok", "name": "Varsinais-Suomi", "type": "Province",
                             "to": {}}},
        }}}}
    (folder / "connections.json").write_text(json.dumps(connections), encoding="utf-8")
    (folder / "wikidata.json").write_text(json.dumps({"records": [
        {"code": "FIN.1_1", "item": ["Q5711"], "status": ["region of Finland"], "capital": ["Helsinki"],
         "external": "FI-18"}]}), encoding="utf-8")
    # `ours` is what the notes said when the report ran: it must never reach a reader as evidence
    (folder / "capitals.json").write_text(json.dumps({"rows": [
        {"code": "FIN.1_1", "ours": "SECRET-OURS", "verdict": "agreed", "wikidata": ["Helsinki"],
         "natural_earth_points": [["Helsinki", 24.93, 60.17]], "overture_points": [], "overture_ids": [],
         "overture_join": "", "distances": [],
         "decision": {"agreeing": ["naturalearth", "wikidata"], "dissenting": [], "value": "Helsinki",
                      "outcome": "fill"}}]}), encoding="utf-8")
    (folder / "english.json").write_text(json.dumps({"release": "2026-08-19.0", "rows": [
        {"code": "FIN.1_1", "ours": "SECRET-ENGLISH", "typed": "SECRET-TYPED", "labels": ["Uusimaa"],
         "titles": ["Uusimaa"], "divisions": [], "overture_join": ""}]}), encoding="utf-8")
    return databundle.Reports(folder, tmp_path / "pronunciation", tmp_path / "commons_store")


def test_the_evidence_joins_on_geometry_and_says_where_nothing_joins(reports):
    lines = databundle.lines_for("FIN.1_1", reports)
    text = "\n".join(lines)
    assert "the dataset this card is drawn from | unit `FIN.1_1` named `Uusimaa`" in text
    assert "Overture (release 2026-08-19.0) | draws the same ground (same, shares 0.99 / 0.98)" in text
    assert "no Natural Earth unit draws this ground; its largest overlap is `FI-19`" in text
    assert "COD-AB (edition not recorded) | no unit to compare: absent" in text
    assert "geoBoundaries (edition not recorded) | not in the comparison for this country" in text
    assert "reports/crosscheck.json is not on disk" in text            # a missing report says so
    assert "`FI-18` category `region`" in text                        # the register, through the join
    assert all(line.startswith("FIN.1_1 | ") for line in lines)


def test_the_evidence_carries_source_values_never_what_the_notes_said(reports):
    text = "\n".join(databundle.lines_for("FIN.1_1", reports))
    assert "SECRET" not in text
    assert "Wikidata P36 capital" in text and "`Helsinki`" in text


def test_a_line_of_evidence_names_no_file_of_ours(reports):
    """A reading quotes these lines into a published reason, which `safewrite` would refuse with a path in it."""
    found = [l for l in databundle.lines_for("FIN.1_1", reports) if not l.endswith("is not on disk")]
    assert any(" (read 20" in l for l in found)
    assert [l for l in found if safewrite.WORK_RX.search(l)] == []


def test_a_country_card_is_told_the_geometry_comparison_does_not_apply(reports):
    lines = databundle.lines_for("FIN", reports)
    assert any("not applicable: a country card" in l for l in lines)


def test_the_signature_is_built_from_the_evidence(reports):
    sig = databundle.signature("FIN.1_1", reports)
    assert sig == (("region",), ("region of Finland",), ("gadm:region", "ovt:region"))
    assert "P31 region of Finland" in databundle.describe(sig)


def test_a_frozen_bundle_is_named_by_its_text_and_stored_once(tmp_path: Path):
    root = tmp_path / "evidence"
    sha = databundle.freeze(["A | src | one", "A | src | two"], scope="A", why="w", root=root)
    again = databundle.freeze(["A | src | one", "A | src | two"], scope="A", why="w", root=root)
    assert sha == again and len(sha) == databundle.SHA_DIGITS
    assert databundle.load(sha, root)["text"] == "A | src | one\nA | src | two\n"
    assert (root / databundle.INDEX).read_text(encoding="utf-8").count("\n") == 2   # header and one row
    other = databundle.freeze(["A | src | three"], scope="A", why="w", root=root)
    assert other != sha


def test_a_bundle_whose_text_no_longer_matches_its_name_does_not_load(tmp_path: Path):
    root = tmp_path / "evidence"
    sha = databundle.freeze(["A | src | one"], scope="A", why="w", root=root)
    path = root / f"{sha}.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    record["text"] = "A | src | edited\n"
    path.write_text(json.dumps(record), encoding="utf-8")
    assert databundle.load(sha, root) is None


def test_the_world_bank_and_codab_editions_are_named():
    # The World Bank, a sixth dataset, is stamped with its pinned version and date; COD-AB names its edition.
    from src import databundle

    country = {"editions": {"wb": {"version": 3, "edition": "2026-09-10", "sha256": "x"},
                            "cod": {"edition": "2026-06", "size": "1"}}}
    assert databundle._ds(country, "wb") == "World Bank (version 3, 2026-09-10)"
    assert databundle._edition(country, "cod") == "edition 2026-06"
