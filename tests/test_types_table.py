"""The entity-type table: shape, and that it still covers the data.

Reads the committed `assets/notes/types.tsv` rather than a fixture. The failure this guards
against is a *data* failure - a category appearing with no English term, or a term quietly
disagreeing with itself - and a fixture cannot regress.
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest

from src.config import DEFAULT_TYPES_FILE
from src import notedata
from src.notedata import NoteDataError, load_types
from src import datasets

TABLE = load_types(datasets.resolve(DEFAULT_TYPES_FILE))


def write(tmp_path, text):
    path = tmp_path / "types.tsv"
    with io.open(path, "w", encoding="utf-8-sig", newline="") as fh:
        fh.write(text)
    return path


def test_the_committed_table_loads_and_is_not_empty():
    assert len(TABLE) > 70


# The singular nouns ending in -s that a term may close on. A plural (`provinces`, `counties`) is
# refused; a genuine singular joins this list.
SINGULAR_IN_S = {"status", "metropolis"}


def _reads_plural(phrase: str) -> bool:
    last = phrase.split()[-1] if phrase.split() else ""
    return last.endswith("s") and last not in SINGULAR_IN_S


def test_every_term_is_a_singular_lowercase_noun_phrase():
    # These are read by a person mid-review, inside parentheses. A capitalised or plural
    # one reads as a different kind of thing - `Kagoshima (Prefectures)` is nonsense.
    for category, term in TABLE.items():
        assert category == category.lower(), category
        assert term.english == term.english.lower(), category
        assert term.qualifier == term.qualifier.lower(), category
        assert not _reads_plural(term.english), category
        assert not _reads_plural(term.qualifier), category
    # the check itself: both plural forms are caught, the listed singulars pass
    assert _reads_plural("provinces") and _reads_plural("autonomous counties")
    assert not _reads_plural("city with special status") and not _reads_plural("province")


def test_a_qualifier_is_short_enough_to_sit_in_brackets():
    # It goes on the end of a card answer. `Asgabat (capital city district)` is longer than
    # the answer it disambiguates, which is why qualifier and english are separate columns.
    for category, term in TABLE.items():
        assert len(term.qualifier.split()) <= 2, f"{category}: {term.qualifier!r}"


def test_the_plural_that_gadm_ships_is_singularised():
    # GADM's own value is plural for French Polynesia, and it reaches a card verbatim.
    assert TABLE["administrative subdivisions"].english == "administrative subdivision"


def test_the_researched_corrections_are_present():
    # Each of these is a claim that GADM's term is not the established English one, checked
    # against Wikipedia. Pinned so a later edit that reverts one has to do so deliberately.
    assert TABLE["voivodeship"].english == "province"
    assert TABLE["quarter"].english == "district"
    assert TABLE["independent town"].english == "region"
    assert TABLE["districts of republican subordination"].english == "region"
    # Japan's are already correct, and the qualifier is the familiar word rather than the
    # exact one - the collision a learner meets is with a prefecture.
    assert TABLE["metropolis"].english == "metropolis"
    assert TABLE["circuit"].qualifier == "prefecture"
    assert TABLE["urban prefecture"].qualifier == "prefecture"


def test_a_duplicate_category_is_refused(tmp_path):
    path = write(tmp_path, "category\tenglish\tqualifier\nregion\tregion\tregion\n"
                           "region\tprovince\tprovince\n")
    with pytest.raises(NoteDataError) as excinfo:
        load_types(path)
    assert "duplicate" in str(excinfo.value.problems[0].reason)


def test_a_row_missing_either_term_is_refused(tmp_path):
    path = write(tmp_path, "category\tenglish\tqualifier\nregion\tregion\t\n")
    with pytest.raises(NoteDataError):
        load_types(path)


def test_a_missing_column_is_refused_by_name(tmp_path):
    path = write(tmp_path, "category\tenglish\nregion\tregion\n")
    with pytest.raises(NoteDataError) as excinfo:
        load_types(path)
    assert "qualifier" in str(excinfo.value.problems[0].reason)


def test_an_absent_file_is_not_an_error(tmp_path):
    # Same contract as the master file: absent means nothing is overridden, not a failure.
    assert load_types(tmp_path / "nope.tsv") == {}
    assert load_types(None) == {}


# --- the same type word in the country's own language ------------------------------
#
# `types.tsv` holds English terms, and a Commons filename is written in the country's own
# language and often in a case English does not have (2026-09-17).


def write_type_words(tmp_path, text):
    path = tmp_path / notedata.TYPE_WORDS_FILE
    path.write_text(text, encoding="utf-8-sig")
    return path


def test_native_type_words_are_read_per_country(tmp_path):
    path = write_type_words(tmp_path, "country\tword\t#note\n"
                                      "LVA\tnovads\tthe register's form\n"
                                      "LVA\tnovada\tthe genitive Commons writes\n"
                                      "SLV\tdepartamento\tthe Spanish\n")
    table = notedata.load_type_words(path)
    assert table == {"LVA": ("novads", "novada"), "SLV": ("departamento",)}
    assert notedata.type_words_for(table, "LVA") == ("novads", "novada")
    assert notedata.type_words_for(table, "NZL") == ()


def test_a_word_for_every_country_is_added_to_each_ones_own(tmp_path):
    path = write_type_words(tmp_path, "country\tword\t#note\n"
                                      "LVA\tnovada\tthe genitive\n"
                                      "*\tregion\teverywhere\n")
    table = notedata.load_type_words(path)
    assert notedata.type_words_for(table, "LVA") == ("novada", "region")
    assert notedata.type_words_for(table, "PER") == ("region",)


def test_the_type_words_file_reports_every_problem_at_once(tmp_path):
    path = write_type_words(tmp_path, "country\tword\t#note\n"
                                      "LATVIA\tnovads\tnot an alpha-3\n"
                                      "SLV\t\tno word\n"
                                      "PRT\tdistrito\t\n"
                                      "MKD\topstina\tfine\n"
                                      "MKD\topstina\tlisted twice\n")
    with pytest.raises(notedata.NoteDataError) as raised:
        notedata.load_type_words(path)
    assert len(raised.value.problems) == 4


def test_an_absent_type_words_file_rules_nothing():
    assert notedata.load_type_words(None) == {}
    assert notedata.load_type_words(Path("nowhere") / "type_words.tsv") == {}


def test_the_type_words_file_sits_beside_the_types_file():
    assert notedata.type_words_path(datasets.resolve("assets/notes/types.tsv")) == \
        datasets.resolve("assets/notes/type_words.tsv")
    assert notedata.type_words_path(None) is None


def test_the_committed_type_words_file_reads():
    path = notedata.type_words_path(datasets.resolve("assets/notes/types.tsv"))
    if not path.exists():
        pytest.skip("no type words file yet")
    table = notedata.load_type_words(path)
    # Without the genitive, five Latvian municipalities would lose their own arms and flags.
    assert "novada" in notedata.type_words_for(table, "LVA")
