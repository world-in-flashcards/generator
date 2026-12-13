"""Triangulating capitals: what counts as agreement, and what a verdict means.

The geometry join needs the real datasets, so what is tested here is the judgement - which
is the part that can be wrong without anyone noticing, because a wrong verdict looks
exactly like a right one.
"""

from __future__ import annotations

import json
from pathlib import Path

from src import capitals
from src.capitals import AGREED, DISPUTED, FILLABLE, ONLY_OURS, UNCOVERED, Row


def row(code="FIN.1_1", country="FIN", ours="Kuopio", ne=(), wd=()):
    return Row(code=code, country=country, ours=ours,
               natural_earth=tuple(ne), wikidata=tuple(wd))


# --- what a cell actually asserts --------------------------------------------


def test_a_trailing_qualifier_is_not_part_of_the_name():
    # `La Rioja (Argentina)` and `La Rioja` are the same place - the parenthetical
    # separates two *cards*. Comparing them raw put 28 false disputes in the first report.
    assert capitals.comparable("La Rioja (Argentina)") == capitals.comparable("La Rioja")
    assert row(ours="La Rioja (Argentina)", ne=("La Rioja",)).verdict == AGREED


def test_a_slash_means_the_region_has_two_capitals():
    # Bolivia's `Sucre / La Paz` against Natural Earth's two separate points is complete
    # agreement, and read as one string it is a disagreement with both.
    assert capitals.comparable("Sucre / La Paz") == {"sucre", "lapaz"}
    assert row(ours="Sucre / La Paz", ne=("Sucre", "La Paz")).verdict == AGREED
    # Agreeing on either half is enough; the sources need not list both.
    assert row(ours="Sucre / La Paz", ne=("La Paz",)).verdict == AGREED


def test_agreement_survives_transliteration_of_the_same_string():
    assert row(ours="Québec", ne=("Quebec",)).verdict == AGREED
    assert row(ours="Nord-Trøndelag", ne=("Nord Trondelag",)).verdict == AGREED


# --- the verdicts ------------------------------------------------------------


def test_every_verdict_says_what_to_do_about_the_row():
    assert row(ours="Kuopio", ne=("Kuopio",)).verdict == AGREED
    assert row(ours="Kuopio", ne=("Joensuu",)).verdict == DISPUTED
    assert row(ours="", ne=("Kuopio",)).verdict == FILLABLE
    assert row(ours="Kuopio", ne=()).verdict == ONLY_OURS
    assert row(ours="", ne=()).verdict == UNCOVERED


def test_a_region_with_several_candidates_agrees_with_any_of_them():
    # Rio de Janeiro state holds both Rio de Janeiro and Niterói, its capital until 1975,
    # and Natural Earth marks both. Taking one arbitrarily invented a disagreement - it is
    # what made a measured 13.3% rate turn out to be 7.7%.
    assert row(ours="Rio de Janeiro", ne=("Niterói", "Rio de Janeiro")).verdict == AGREED


def test_two_sources_backing_us_is_counted_apart_from_one():
    # Agreement between two *independent* sources is the thing worth acting on. One is not.
    assert row(ours="Kuopio", ne=("Kuopio",)).agreed_by == 1
    assert row(ours="Kuopio", ne=("Kuopio",), wd=("Kuopio",)).agreed_by == 2
    assert row(ours="Kuopio", ne=("Joensuu",), wd=("Kuopio",)).agreed_by == 1
    assert row(ours="", ne=("Kuopio",)).agreed_by == 0


def test_an_empty_wikidata_column_is_silence_not_disagreement():
    # A region Wikidata has no capital for must not read as a dispute; a value it does give counts like any source.
    assert row(ours="Kuopio", ne=("Kuopio",), wd=()).verdict == AGREED
    assert row(ours="Kuopio", ne=(), wd=()).verdict == ONLY_OURS
    assert row(ours="Kuopio", ne=(), wd=("Joensuu",)).verdict == DISPUTED
    assert row(ours="", ne=(), wd=("Kuopio",)).verdict == FILLABLE


# --- the report --------------------------------------------------------------


def test_summary_counts_every_verdict_and_the_two_source_agreements():
    rows = [row(code="A", ne=("Kuopio",)),
            row(code="B", ours="", ne=("Oulu",)),
            row(code="C", ours="", ne=())]
    s = capitals.summary(rows)
    assert s["regions"] == 3
    assert set(s["verdicts"]) == set(capitals.VERDICTS)
    assert s["verdicts"][AGREED] == 1 and s["verdicts"][FILLABLE] == 1
    assert s["verdicts"][UNCOVERED] == 1
    assert s["backed_by_two_sources"] == 0


def test_disputes_and_fillable_are_separate_lists():
    rows = [row(code="A", ours="Kuopio", ne=("Joensuu",)),
            row(code="B", ours="", ne=("Oulu",)),
            row(code="C", ours="Turku", ne=("Turku",))]
    assert [r.code for r in capitals.disputes(rows)] == ["A"]
    assert [r.code for r in capitals.fillable(rows)] == ["B"]


def test_the_report_round_trips(tmp_path: Path):
    original = [row(code="A", ne=("Kuopio",)), row(code="B", ours="", ne=("Oulu", "Vaasa"))]
    capitals.write_report(original, tmp_path)
    assert capitals.load_report(tmp_path) == original


def test_the_report_records_the_verdict_so_it_can_be_read_without_the_code(tmp_path: Path):
    capitals.write_report([row(code="A", ours="Kuopio", ne=("Joensuu",))], tmp_path)
    payload = json.loads((tmp_path / capitals.REPORT_FILE).read_text(encoding="utf-8"))
    assert payload["rows"][0]["verdict"] == DISPUTED


# --- filling from agreement --------------------------------------------------


def test_two_sources_agreeing_gives_a_value_and_one_source_does_not():
    # The whole basis of the fill: Natural Earth is matched positionally and Wikidata by
    # code, so agreement between them is not one source reading off the other.
    assert capitals.agreement(["Herat"], ["Herat"]) == "Herat"
    assert capitals.agreement(["Charikar"], []) == ""
    assert capitals.agreement([], ["Kabul"]) == ""


def test_a_disagreement_writes_nothing_rather_than_picking_a_side():
    # Transliteration or error - and which it is cannot be decided mechanically.
    assert capitals.agreement(["Kondoz"], ["Kunduz"]) == ""
    assert capitals.agreement(["Zareh Sharan"], ["Gardez"]) == ""


def test_the_spelling_comes_from_wikidata_because_natural_earth_is_the_unreliable_half():
    # Natural Earth ships `Miercurea Cuic` and `St.  Paul` with two spaces; its *position*
    # is what it is good for.
    assert capitals.agreement(["Miercurea Ciuc"], ["Miercurea-Ciuc"]) == "Miercurea-Ciuc"


def test_wikidatas_own_disambiguator_is_not_part_of_the_name():
    # `Artashat (Armenia)` disambiguates a Wikidata article title. This project's own
    # trailing qualifiers look identical and mean something else - they separate two cards
    # and are derived at build time, never imported.
    assert capitals.agreement(["Artashat"], ["Artashat (Armenia)"]) == "Artashat"
    assert capitals.agreement(["Chipata"], ["Chipata (Fort Jameson)"]) == "Chipata"


def test_the_slash_and_qualifier_conventions_still_apply():
    assert capitals.agreement(["Sucre"], ["Sucre / La Paz"]) == "Sucre / La Paz"


# --- the sentinel ------------------------------------------------------------


def test_the_sentinel_table_is_hand_made_and_says_why():
    # "No source has one, so write `-`" was measured and refused: 872 regions are uncovered
    # and the concentrations are North Macedonia's municipalities, Puerto Rico's municipios
    # and Malta's local councils, every one of which has a seat nobody has catalogued.
    assert len(capitals.NO_CAPITAL) < 20, "this is a hand-checked list, not a rule"
    for code, reason in capitals.NO_CAPITAL.items():
        assert code.isupper() and len(code) == 3, code
        assert len(reason) > 20, f"{code}: a sentinel needs a reason, not a label"


def test_the_regions_that_do_have_a_capital_are_not_in_it():
    # Both were uncovered by all three sources and both are data gaps, which is why the
    # level-0 shortcut was refused too.
    assert "BES" not in capitals.NO_CAPITAL   # administered from Kralendijk
    assert "CYN" not in capitals.NO_CAPITAL   # North Nicosia
