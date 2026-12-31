"""The judgement tables (`src/judgements.py`): read strictly, rebuilt in the shapes `boundaries` exported before."""
import csv
import importlib
import shutil

import pytest

from src import boundaries, judgements


def test_every_judgement_is_exported_by_its_module():
    for name in judgements.NAMES:
        module, _, attr = name.rpartition(".")
        owner = importlib.import_module(f"src.{module}") if module else boundaries
        assert hasattr(owner, attr), name


def test_the_rebuilt_constants_hold_the_rulings():
    # each expectation written from the ruling, never from the table
    assert boundaries.GB_SWAPPED_GEOMETRY["MLT"]["MT-61"][0] == "MT-63"       # Malta's two rows swapped in geoBoundaries
    assert boundaries.GB_SWAPPED_GEOMETRY["MLT"]["MT-63"][0] == "MT-61"
    assert boundaries.NE_SWAPPED_GEOMETRY == {"BJN": "SER", "SER": "BJN"}
    assert boundaries.NE_SOVEREIGNTY_REFUSED.keys() == {"PSE", "KAS"}          # Palestine and the Siachen Glacier
    # England's 48 ceremonial counties (2026-12-29) are the cards Overture's counties are joined into.
    # Bavaria's seven districts, Germany's three other regional bodies and Easter Island (2026-12-31) are GADM's units
    # taken as one; Spain's eleven islands with a council of their own (the same day) are Overture's.
    joined = {source: {c for c in boundaries.TIER_JOINED if boundaries.TIER_UNITS[c] == source}
              for source in boundaries.JOINED_SOURCES}
    assert len({c for c in joined["ovt-union"] if c.startswith("GB-")}) == 48
    assert {c for c in joined["ovt-union"] if not c.startswith("GB-")} == {
        "ES-TEN", "ES-GCN", "ES-LNZ", "ES-FUE", "ES-LPM", "ES-GOM", "ES-HIE", "ES-MAL", "ES-MEN", "ES-IBZ", "ES-FOR"}
    assert joined["gadm-union"] == {*(f"DE-09{n}" for n in range(1, 8)), "DE-PFA", "DE-WEL", "DE-RHE", "CL-PAS"}
    assert set.union(*joined.values()) == set(boundaries.TIER_JOINED)
    assert set(boundaries.TIER_UNITS) - set(boundaries.TIER_JOINED) == {
        "PSE.1_1", "PSE.2_1",                                                  # the West Bank and Gaza
        "IQ-KR", "TZ-ZN", "RS-VO",                                             # the areas of 2026-12-15
        "KN-N", "SD-ABY",                                                      # Nevis and Abyei, 2026-12-29
        "ES-ARA", "FR-6AE"}                                                    # the Val d'Aran and Alsace, 2026-12-31
    # Abyei takes the shape of the claim drawn round it ("Fill to the line", 2026-12-29).
    assert {code: entry[2] for code, entry in boundaries.TIER_CLAIMS.items()} == {"SD-ABY": "B13"}
    assert {k: v[0] for k, v in boundaries.CARD_DISPUTED_AREAS.items()} == {
        "K01": "UA-14", "K02": "UA-09", "K03": "UA-23", "K04": "UA-65"}       # the four 2022 oblasts
    assert "water body" in boundaries.GADM_NON_ADMIN_TYPES
    assert "national park" not in boundaries.GADM_NON_ADMIN_TYPES               # deliberately left out
    assert boundaries.SUBDIVISION_OWN_ZONES == {"TL-OE"}                        # Oecusse, the one exception
    from src import features
    assert features.ENCLAVES == {"LSO", "SMR", "VAT"}
    assert features.SOVEREIGN_BASE_AREAS == {"XAD"}


def test_a_value_that_was_its_evidence_reads_it_from_why():
    from src import crosswalk, iso3166_2, unitcodes
    key, evidence = crosswalk.CONFIRMED_KEYS["LBY.20_1"]
    assert key == "LY-TB" and len(evidence) > 40
    codes, why = crosswalk.SOURCE_REFUSALS[("gb", "IRN")]
    assert codes is None and why
    assert unitcodes.RULED_CODES["BQ-BO"][0] == "BQ-BO"
    assert "never replaced" in iso3166_2.PROVISIONAL["RU-DON"]
    assert crosswalk.NE_CODE_CORRECTIONS[("IR-01", "East Azerbaijan")] == "IR-03"


def test_the_second_batch_keeps_its_shapes():
    from src import capital_native, g2p, level0_derive, noimage, textmask
    assert level0_derive.CONTESTED[:3] == ("CYP", "ESH", "MAR") and isinstance(level0_derive.NO_PASS, tuple)
    assert level0_derive.RULED["TKM"]["source"] is None and level0_derive.RULED["BES"]["source"] == "gadm"
    assert all(r["ruling"].startswith("ruled ") for r in level0_derive.RULED.values())
    assert capital_native.RULED_AFFIXES == {"CHN": {(-1, "市")}, "PRK": {(-1, "시")}}
    assert type(g2p.DISTINCION) is set and g2p.DISTINCION == {"ESP", "GNQ"}
    assert textmask.COUNTRY_SCRIPTS["MYS"] == ("arabic",) and isinstance(textmask.CJK_COUNTRIES, frozenset)
    assert isinstance(noimage.OVERTURNED["GM-W"], noimage.Overturned) and noimage.OVERTURNED["GM-W"].date == "2026-10-20"


def test_the_question_map_lists_keep_their_shapes():
    from src import questionmaps, sharedmaps
    assert isinstance(sharedmaps.SPECK_MARKER_CARDS, frozenset) and {"SPM", "VAT"} <= sharedmaps.SPECK_MARKER_CARDS
    assert sharedmaps.OFF_MAP_CARDS == {"US-AK"} and "NZL" in questionmaps.ANSWERED_RING_MAPS


def test_a_strip_ruled_to_be_land_names_its_canvas_and_a_point(tmp_path):
    from src import gapground
    assert gapground.RULED == {"TG-L": {"panel": ((0.71508, 6.51972),)}}
    for table in judgements.COLUMNS:
        shutil.copy(judgements.NOTES / table, tmp_path / table)
    path = tmp_path / "card_rulings.tsv"
    text = path.read_text(encoding="utf-8-sig")
    for bad in ("locator\t0.7 6.5", "panel\t0.7", "panel\t6.5 196.0"):
        path.write_text(text + f"gap-ground\tTG-M\t{bad}\tA reason.\n", encoding="utf-8-sig")
        with pytest.raises(judgements.JudgementTableError, match="gapground.RULED TG-M"):
            judgements.load(tmp_path)


def test_every_row_says_why():
    for table in judgements.COLUMNS:
        text = (judgements.NOTES / table).read_text(encoding="utf-8-sig")
        for line, row in enumerate(csv.DictReader(text.splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE), 2):
            assert row["#why"].strip() not in ("", "-"), f"{table} line {line}"


def test_the_shapes_are_the_ones_the_readers_expect():
    assert boundaries.GADM_MISFILED_GROUND["BHS"][0] == ("BHS.14_1", "BHS.31_1", "row", -76.761111, 25.545833)
    assert boundaries.GB_CODE_REPAIRS[("PSE", 2)]["PS_JEN"] == "PS-JEN"
    assert boundaries.CLAIMANT_UNITS["CN-TW"].less == ((118.3171, 24.4329), (119.9447, 26.1597))
    assert boundaries.CLAIMANT_UNITS["RU-KRY"].less == ()
    assert boundaries.TERRITORIAL_SEA_NM["XRK"] == 12.0
    assert boundaries.NE_GEOGRAPHY_UNITS["XNI"][0] == 1159104605
    assert boundaries.OVERTURE_PIECES_MOVED["IQ-HA"][0][1] is None
    assert boundaries.OVERTURE_UNITS_CUT["CG-17"][4][:2] == ("cod", 2)
    assert boundaries.ISO_MULTI_UNIT["SJM"] == {"units": ["NJM"], "name": "Svalbard and Jan Mayen"}
    assert boundaries.GADM_GROUND_MOVED_GUARDS.keys() <= boundaries.GADM_GROUND_MOVED.keys()
    assert isinstance(boundaries.NON_ISO_LEVEL0, frozenset) and "XRK" in boundaries.NON_ISO_LEVEL0
    assert boundaries.NATIVE_ALTERNATIVE == {"CHN": 1}
    assert boundaries.GADM_LICENCE_EXCEPTIONS["AUT"] == "Government of Austria, CC BY-SA 2.0"


def test_a_broken_table_is_refused_with_every_problem(tmp_path):
    for table in judgements.COLUMNS:
        shutil.copy(judgements.NOTES / table, tmp_path / table)
    path = tmp_path / "text_repairs.tsv"
    lines = path.read_text(encoding="utf-8-sig").splitlines(keepends=True)
    first = lines[1]
    lines.append(first)                                        # listed twice
    lines.append(first.replace("\ttruncation\t", "\tno-such-kind\t", 1))   # an unknown kind
    path.write_text("".join(lines), encoding="utf-8-sig")
    with pytest.raises(judgements.JudgementTableError) as exc:
        judgements.load(tmp_path)
    assert "listed twice" in str(exc.value) and "no-such-kind" in str(exc.value)


def test_a_missing_table_is_an_error_never_an_empty_default(tmp_path):
    with pytest.raises(judgements.JudgementTableError, match="missing"):
        judgements.load(tmp_path)
