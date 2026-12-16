"""One country, one entry in the completeness registry.

Reads the committed `assets/notes/status.toml` rather than a fixture. The defect this
guards against was a data defect - 28 countries with two entries each - and a fixture
cannot regress one.
"""

from __future__ import annotations

from pathlib import Path

from src.config import DEFAULT_NOTES_FILE, DEFAULT_STATUS_FILE
from src.notedata import CODE_COLUMN, IGNORED_PREFIX, country_of, load_status, read_table
from src import datasets

STATUS = load_status(datasets.resolve(DEFAULT_STATUS_FILE))


def test_a_subdivision_resolves_to_its_country_not_to_the_alpha_2():
    # `MT-01` is one of Malta's 67 local councils. Splitting on the separator gives `MT`,
    # which is not the key the country's own card carries.
    assert country_of("MT-01") == "MLT"
    assert country_of("MLT.1_1") == "MLT"
    assert country_of("MLT") == "MLT"
    # Every form of Ukraine's, which had entries under both `UA` and `UKR`.
    assert country_of("UA-05") == "UKR"


def test_a_prefix_the_register_does_not_know_is_returned_unchanged():
    # There is nothing better to return, and the registry test below turns a new one into
    # a failure rather than a second silent duplicate.
    assert country_of("ZZ-01") == "ZZ"


def test_every_registry_key_is_a_country_code():
    # The failing shape is `[MT]` sitting beside `[MLT]` (28 countries had two entries so), so this
    # assertion catches the first such pair the day it appears.
    bad = sorted(k for k in STATUS if len(k) != 3)
    assert not bad, f"not country codes: {bad}"


def test_no_country_in_the_master_file_resolves_to_a_two_letter_key():
    header, rows = read_table(datasets.resolve(DEFAULT_NOTES_FILE))
    at = header.index(CODE_COLUMN)
    bad = set()
    for cells in rows:
        if len(cells) <= at:
            continue
        code = cells[at].strip()
        if not code or code.startswith(IGNORED_PREFIX):
            continue
        country = country_of(code)
        if len(country) != 3:
            bad.add((code, country))
    assert not bad, f"unresolvable prefixes: {sorted(bad)}"


def test_the_registry_declares_only_countries_the_master_file_reaches():
    # A declaration about a country with no notes is not wrong, but a declaration under a
    # key nothing can ever produce is unreachable - which is what an alpha-2 key becomes once
    # `country_of` resolves every code to its alpha-3.
    header, rows = read_table(datasets.resolve(DEFAULT_NOTES_FILE))
    at = header.index(CODE_COLUMN)
    reachable = {country_of(c[at].strip()) for c in rows
                 if len(c) > at and c[at].strip()
                 and not c[at].strip().startswith(IGNORED_PREFIX)}
    unreachable = sorted(set(STATUS) - reachable)
    assert not unreachable, f"declared but unreachable: {unreachable}"


def test_every_iso_shaped_code_in_the_master_file_is_one_the_register_holds():
    """A code the register no longer holds is caught the day it reaches the master file.

    Reads the committed file rather than the datasets, so it is fast and still catches a
    stale code reaching the one tree that cannot be rebuilt. The datasets themselves are
    checked by `iso3166_2.RENAMED` being applied where they are read.
    """
    from src import iso3166_2

    header, rows = read_table(datasets.resolve(DEFAULT_NOTES_FILE))
    at = header.index(CODE_COLUMN)
    stale = sorted({c[at].strip() for c in rows
                    if len(c) > at and "-" in c[at].strip()
                    and not c[at].strip().startswith(IGNORED_PREFIX)
                    and not iso3166_2.holds(c[at].strip())
                    and c[at].strip() not in iso3166_2.PROVISIONAL})
    assert not stale, f"not ISO 3166-2 codes, and not named in iso3166_2.PROVISIONAL: {stale}"


def test_a_provisional_code_is_one_the_register_still_lacks():
    """When ISO publishes, the entry must go - kept as is, or moved to RENAMED if ISO chose another. **One code the
    register holds for another unit**: `IT-SU` is Sud Sardegna there, abolished in 2025, and provisional here for
    Sulcis Iglesiente (ruled 2026-12-14 by Jens Nordmark (@nordmarj)), the unit its row names."""
    from src import iso3166_2, judgements

    published = {c for c in iso3166_2.PROVISIONAL if iso3166_2.holds(c)}
    assert published <= {"IT-SU"}, f"now in the register, remove from PROVISIONAL: {sorted(published - {'IT-SU'})}"
    assert published <= set(judgements.provisional_units().values())


def test_every_code_assigned_to_an_overture_region_is_provisional():
    """An assigned code is the weakest identity here; each must say where its number comes from."""
    from src import iso3166_2
    from src.boundaries import OVERTURE_ASSIGNED_CODES

    assert {c for c in OVERTURE_ASSIGNED_CODES.values() if not iso3166_2.holds(c)} <= set(iso3166_2.PROVISIONAL)
