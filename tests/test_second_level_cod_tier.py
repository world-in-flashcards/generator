"""A second level drawn from OCHA COD-AB (`secondlevel.READERS`, `--dataset cod`), and the card code with a tail of four
characters: South Africa's 52 district and metropolitan municipalities, keyed on the Municipal Demarcation Board's codes
(`ZA-DC21`, `ZA-ETH`; ruled 2026-12-21 by Jens Nordmark (@nordmarj))."""
from __future__ import annotations

import re

import geopandas as gpd
import pytest
from shapely.geometry import box

from src import codab, datasets, disputed, fotw, iso3166_2, judgements, media, notes, planned, secondlevel
from src.codes import Level, RegionCode, parse_one
from tests.test_second_level_codes import HEADER, _frame

CODES = ("ZA-DC21", "ZA-DC1", "ZA-ETH")


# --- the code grammar ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("code", CODES)
def test_a_board_code_is_a_card_code_everywhere_one_is_checked(code):
    assert secondlevel._CODE_RE.match(code)
    assert planned._CODE_RE.match(code) and planned._PARENT_RE.match(code)
    assert disputed.CODE_RE.match(code)
    assert fotw.ISO_KEY.match(code)
    assert notes._REFERENCE_CODE_RE.match(code) and notes._REFERENCE_CODE_RE.match(f"{code}@flag1")
    parsed = parse_one(code.lower(), {"ZA": "ZAF"})
    assert parsed == RegionCode(value=code, level=Level.ADM1, country="ZAF")


@pytest.mark.parametrize("code", CODES)
def test_a_board_codes_basenames_parse_back_to_it(code):
    for role, ordinal in (("map", 1), ("flag", 2), ("emblem", 1)):
        assert media.parse_basename(media.basename_for(code, role=role, ordinal=ordinal)) == (code, role, ordinal)
    assert media.parse_basename(f"{code}-ca1.mp3") == (code, "capitalAudio", 1)


@pytest.mark.parametrize("code", ["ZA-DC211", "ZA-dc21", "ZA-", "ZAF-DC2", "Z-DC21"])
def test_a_tail_of_five_characters_or_another_shape_is_still_refused(code):
    for pattern in (secondlevel._CODE_RE, planned._CODE_RE, disputed.CODE_RE, fotw.ISO_KEY):
        assert not pattern.match(code)
    if code != "ZA-dc21":                      # a code typed in lower case is the card's, upper-cased (`parse_one`)
        with pytest.raises(ValueError):
            parse_one(code, {"ZA": "ZAF"})


def test_a_code_read_from_a_text_or_geonames_keeps_iso_3166_2s_shape():
    # The register's codes have tails of one to three characters; the readers of other sources' text stay at that.
    assert secondlevel._ISO_CODE_RE.match("ES-AL") and not secondlevel._ISO_CODE_RE.match("ZA-DC21")
    assert not fotw.ISO_IN_TEXT.search("ISO 3166-2: ZA-DC21")
    assert fotw.ISO_IN_TEXT.search("ISO 3166-2: ZA-KZN").group(1) == "ZA-KZN"


def test_the_table_takes_a_board_code_drawn_from_cod_ab():
    row = "ZA-DC21\tZAF\tcod\t2\tZA521\tZA-KZN\tdistrict municipality\t30.2\t-30.6\tcoded by two routes that agree"
    (unit,) = secondlevel.parse(f"{HEADER}\n{row}\n").values()
    assert (unit.code, unit.dataset, unit.level, unit.unit, unit.parent) == ("ZA-DC21", "cod", 2, "ZA521", "ZA-KZN")
    # COD-AB draws a second level from its `admin2` layer only.
    with pytest.raises(secondlevel.SecondLevelTableError, match="cod has no level 3"):
        secondlevel.parse(f"{HEADER}\n{row.replace(chr(9) + '2' + chr(9), chr(9) + '3' + chr(9), 1)}\n")


# --- the tier's names ------------------------------------------------------------------------------------------------

def test_a_column_tagged_as_a_code_is_never_a_name():
    row = {"adm2_name": "Ugu", "lang": "en", "adm2_name1": "DC21", "lang1": codab.CODE_TAG}
    assert codab.tier_names(row, 2) == ("Ugu", "Ugu")
    row = {"adm2_name": "Ugu", "lang": "en", "adm2_name1": "DC21", "lang1": codab.CODE_TAG,
           "adm2_name2": "uMasipala wesiFunda Ugu", "lang2": "zu"}
    assert codab.tier_names(row, 2) == ("Ugu", "uMasipala wesiFunda Ugu")


def test_a_tier_is_never_read_from_a_missing_or_half_pulled_edition(tmp_path):
    with pytest.raises(FileNotFoundError, match="no complete COD-AB edition"):
        codab.read_tier("ZAF", 2, tmp_path)
    codab.path(tmp_path).write_bytes(b"half")
    with pytest.raises(FileNotFoundError, match="no complete COD-AB edition"):
        codab.read_tier("ZAF", 2, tmp_path)


# --- two routes over COD-AB's own units ------------------------------------------------------------------------------

def _cod_units() -> gpd.GeoDataFrame:
    """COD-AB's units as `codab.read_tier` gives them: indexed by P-code, its name columns and their tags kept."""
    boxes = {"ZA521": (0, 1), "ZA522": (1, 1), "ZA595": (2, 1), "ZA526": (3, 1)}
    frame = _frame(boxes, pcode=list(boxes), adm2_name=["Ugu", "Umgungundlovu", "eThekwini", "Zululand"],
                   lang=["en"] * 4, adm2_name1=["DC21", "DC22", "ETH", ""], lang1=["id"] * 4,
                   version=["v01"] * 4, valid_on=["2020-11-09"] * 4)
    frame.index.name = "pcode"
    return frame


class _CodStore:
    """What `secondlevel.measure` asks of a store, for a tier COD-AB draws: four units in two first-level cards."""

    units = _cod_units()

    def admin2_cod(self, iso3):
        return self.units

    def alpha3_to_alpha2(self):
        return {"ZAF": "ZA"}

    def subdivision_source(self, iso3):
        return "gadm"

    def adm1_codes(self, iso3, source):
        return [RegionCode(value=v, level=Level.ADM1, country=iso3) for v in ("ZA-KZN", "ZA-MP")]

    def subdivision_frame(self, iso3):
        return _frame({"ZA-KZN": (0, 3.5), "ZA-MP": (3.5, 2)})


def test_the_tiers_frame_is_cod_abs_units_by_p_code():
    assert secondlevel.READERS[("cod", 2)] == "admin2_cod"
    assert secondlevel.dataset_frame(_CodStore(), "ZAF", "cod", 2) is _CodStore.units
    with pytest.raises(LookupError, match="has no reader"):
        secondlevel.dataset_frame(_CodStore(), "ZAF", "cod", 3)


def test_cod_abs_own_column_gives_the_board_code_and_reads_cod_ab():
    route = secondlevel.column_route("adm2_name1", "cod")
    assert route.reads == frozenset({"COD-AB"})
    found = route.find(_CodStore(), "ZAF", _CodStore.units)
    assert [found[u].code for u in _CodStore.units.index] == ["ZA-DC21", "ZA-DC22", "ZA-ETH", None]
    assert found["ZA521"].text == "COD-AB's own `adm2_name1`, which holds DC21, the part of the code after `ZA-`"
    assert found["ZA526"].text == "its `adm2_name1` is empty"
    # GADM's column route reads as it did.
    assert secondlevel.column_route("CC_2").reads == frozenset({"GADM"})
    with pytest.raises(ValueError, match="not ovt's"):
        secondlevel.column_route("CC_2", "ovt")


@pytest.fixture
def ruled(monkeypatch):
    rows = {("ZAF", "cod", "ZA521"): "ZA-DC21", ("ZAF", "cod", "ZA522"): "ZA-DC22", ("ZAF", "cod", "ZA595"): "ZA-ETH",
            ("ZAF", "cod", "ZA526"): "ZA-DC26"}
    monkeypatch.setattr(judgements, "provisional_units", lambda: rows)
    monkeypatch.setattr(iso3166_2, "PROVISIONAL", {**iso3166_2.PROVISIONAL, **{c: "test" for c in rows.values()}})
    monkeypatch.setattr(secondlevel, "units", lambda: {})


def test_a_tier_cod_ab_draws_is_coded_by_its_column_and_a_persons_rows(ruled):
    routes = [secondlevel.column_route("adm2_name1", "cod"), secondlevel.reference_route("ruled", "cod")]
    rows, gaps, left_out = secondlevel.measure_tier(_CodStore(), "ZAF", "district municipality", routes,
                                                    dataset="cod",
                                                    categories={"ZA-ETH": "metropolitan municipality"})
    assert [(r["code"], r["dataset"], r["unit"], r["parent"], r["category"]) for r in rows] == [
        ("ZA-DC21", "cod", "ZA521", "ZA-KZN", "district municipality"),
        ("ZA-DC22", "cod", "ZA522", "ZA-KZN", "district municipality"),
        ("ZA-ETH", "cod", "ZA595", "ZA-KZN", "metropolitan municipality")]
    why = rows[0]["#why"]
    assert why.startswith(f"COD-AB edition {codab.EDITION}'s admin2 unit ZA521 (v01, valid 2020-11-09), coded "
                          f"ZA-DC21 by two routes that agree: COD-AB's own `adm2_name1`, which holds DC21")
    assert "the provisional code `code_keys.tsv` gives the unit, ZA-DC21" in why
    assert "ZA-DC21 is a provisional code, which the ISO 3166-2 register does not hold." in why
    # The unit COD-AB's column leaves empty is left out, whatever the person's row says.
    assert any(line.startswith("ZA526: adm2_name1 gives nothing") for line in left_out)
    assert gaps == []
    secondlevel.parse(secondlevel.render_rows(rows))


def test_a_measurement_reads_cod_ab_only_when_the_tier_is_drawn_from_it(capsys):
    with pytest.raises(SystemExit):
        secondlevel.main(["--measure", "ZAF", "--dataset", "ovt", "--category", "x", "--column", "adm2_name1",
                          "--reference", "ruled"])
    assert "reads a code column of cod, gadm's own units" in capsys.readouterr().err


# --- the pinned edition, where it is on disk --------------------------------------------------------------------------

EDITION = datasets.path("codab")


@pytest.mark.skipif(not codab.is_present(EDITION), reason="the COD-AB edition is not mirrored here")
def test_south_africas_52_units_carry_the_boards_codes_in_cod_ab():
    frame = codab.read_tier("ZAF", 2, EDITION)
    assert len(frame) == 52 and set(frame["version"]) == {"v01"} and set(frame["lang1"]) == {codab.CODE_TAG}
    board = set(frame["adm2_name1"])
    metros = {"CPT", "BUF", "NMA", "MAN", "ETH", "EKU", "JHB", "TSH"}
    districts = {f"DC{n}" for n in [*range(1, 11), *range(12, 17), *range(18, 41), *range(42, 46), 47, 48]}
    assert board == metros | districts
    assert all(re.fullmatch(secondlevel._CODE_RE, f"ZA-{code}") for code in board)
    # No name the tier reads is a code.
    assert not set(frame["name_en"]) & board and not set(frame["name_local"]) & board
