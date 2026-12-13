"""Checking `admin` and `placeOri` against Wikidata.

Every verdict here exists because a first, naive comparison produced it as a *disagreement*
and it was not one. Those cases are pinned, because the value of the report is entirely in
how short its actionable list is.
"""

from __future__ import annotations

from src import crosscheck
from src.text import fold_tight

COUNTRIES = {fold_tight(n) for n in
             ("Cape Verde", "Botswana", "Brazil", "Spain", "Morocco", "Western Sahara",
              "Norway", "Svalbard and Jan Mayen", "United Kingdom")}


def admin(ours, parents):
    return crosscheck.compare_admin(ours, parents, COUNTRIES)


# --- admin against P131 ------------------------------------------------------


def test_the_country_wikidata_names_confirms_ours():
    assert admin("Spain", ["Spain"]) == crosscheck.AGREED


def test_a_parent_below_the_country_is_not_a_disagreement():
    # P131 is the *immediate* parent; `admin` is the sovereign. Cape Verde's municipalities
    # come back as island groups, Botswana's cities as their districts, Brazil's Tocantins
    # as `North Region`. All true, none about this field - and treating them as errors gave
    # 271 disagreements where there are two.
    assert admin("Cape Verde", ["Sotavento Islands"]) == crosscheck.PARENT_BELOW_COUNTRY
    assert admin("Botswana", ["South-East District"]) == crosscheck.PARENT_BELOW_COUNTRY
    assert admin("Brazil", ["North Region"]) == crosscheck.PARENT_BELOW_COUNTRY


def test_a_parent_that_names_another_country_is_a_real_disagreement():
    # Both of the two that survive the filter are political rather than clerical, which is
    # why this reports and never corrects.
    assert admin("Western Sahara", ["Morocco"]) == crosscheck.DISPUTED
    assert admin("Svalbard and Jan Mayen", ["Norway"]) == crosscheck.DISPUTED


def test_a_class_rather_than_a_country_is_not_a_disagreement():
    # Wikidata answers the UK's territories with `British Overseas Territories`, a class.
    assert admin("United Kingdom", ["British Overseas Territories"]) == \
        crosscheck.PARENT_BELOW_COUNTRY


def test_the_empty_cases_are_separated_rather_than_lumped():
    assert admin("", ["Spain"]) == crosscheck.FILLABLE
    assert admin("Spain", []) == crosscheck.ONLY_OURS
    assert admin("", []) == crosscheck.UNCOVERED


# --- placeOri against P1705 --------------------------------------------------


def test_the_official_form_is_the_same_name_spelled_longer():
    # 315 rows are this shape. `Eesti` inside `Eesti Vabariik` is not two answers.
    assert crosscheck.compare_native("Eesti", ["Eesti Vabariik"]) == crosscheck.OFFICIAL_FORM
    assert crosscheck.compare_native("Espana", ["Reino de Espana"]) == crosscheck.OFFICIAL_FORM


def test_a_genuinely_different_name_is_disputed():
    # Korea's common and official names share no substring, so this survives the filter -
    # correctly, because deciding between them is a naming decision.
    assert crosscheck.compare_native("한국", ["대한민국"]) == \
        crosscheck.DISPUTED


def test_our_own_slash_convention_is_two_names_not_a_mismatch():
    # A `/` means the region genuinely has two names; the capitals report had to learn the
    # same thing.
    assert crosscheck.compare_native("Belgie / Belgique", ["Belgique"]) == crosscheck.AGREED


def test_a_trailing_qualifier_is_not_part_of_the_name():
    assert crosscheck.compare_native("Praha (kraj)", ["Praha"]) == crosscheck.AGREED


def test_a_pipe_in_our_own_cell_is_reported_before_anything_is_compared():
    # GADM's NL_NAME_1 and Natural Earth's name_local both separate alternatives with a
    # pipe, and `placeOri` passes the cell through to the card - so 37 cards read
    # `Vayots Dzor|Vayots Dzor in Russian`. It is a defect in our value whatever Wikidata
    # says, so the verdict does not depend on Wikidata having an answer.
    assert crosscheck.compare_native("A|B", ["A"]) == crosscheck.SEPARATOR_IN_OURS
    assert crosscheck.compare_native("A|B", []) == crosscheck.SEPARATOR_IN_OURS


def test_alternatives_splits_both_separators_and_drops_the_qualifier():
    assert crosscheck.alternatives("A / B") == ["A", "B"]
    assert crosscheck.alternatives("A|B") == ["A", "B"]
    assert crosscheck.alternatives("Brussels (region)") == ["Brussels"]
    assert crosscheck.alternatives("") == []


# --- the report ---------------------------------------------------------------


class FakeRecord:
    def __init__(self, parent=(), native=()):
        self.parent, self.native = list(parent), list(native)


def test_a_region_with_no_wikidata_record_is_said_so_rather_than_counted_as_agreeing():
    rows = crosscheck.build({"XXX": ("X", "Spain", "Espana")}, {}, COUNTRIES)
    assert {r.verdict for r in rows} == {crosscheck.NO_RECORD}
    assert len(rows) == len(crosscheck.FIELDS)


def test_the_summary_counts_each_field_separately():
    notes = {"A": ("a", "Spain", "Espana"), "B": ("b", "", "")}
    records = {"A": FakeRecord(["Spain"], ["Espana"]), "B": FakeRecord([], [])}
    report = crosscheck.summary(crosscheck.build(notes, records, COUNTRIES))
    assert report["regions"] == 2
    assert report["verdicts"][crosscheck.ADMIN][crosscheck.AGREED] == 1
    assert report["verdicts"][crosscheck.NATIVE][crosscheck.UNCOVERED] == 1


def test_only_the_three_verdicts_a_person_can_act_on_are_listed_and_counted():
    # `parent-below-country` and `official-form` are accounted for, not work.
    rows = [crosscheck.Row(f"X{i}", crosscheck.ADMIN, "x", (), v) for i, v in enumerate(crosscheck.VERDICTS)]
    rows.append(crosscheck.Row("N", crosscheck.NATIVE, "x", (), crosscheck.DISPUTED))
    assert {r.verdict for r in crosscheck.actionable(rows, crosscheck.ADMIN)} == {
        crosscheck.SEPARATOR_IN_OURS, crosscheck.DISPUTED, crosscheck.FILLABLE}
    assert crosscheck.summary(rows)["actionable"] == {crosscheck.ADMIN: 3, crosscheck.NATIVE: 1}
