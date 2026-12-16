"""Italy's second level as the tables hold it: 109 units drawn from Overture's counties, the Aosta Valley a gap, and the
regions Overture's too (ruled 2026-12-14 by Jens Nordmark (@nordmarj))."""

import tomllib
from collections import Counter
from pathlib import Path

import pytest
from shapely.geometry import Point

from src import boundaries, datasets, gadmiso, iso3166_2, judgements, keys, overture, secondlevel, unitcodes
from src.codes import Level, RegionCode

ROOT = Path(__file__).resolve().parent.parent
COUNTIES = datasets.path("overture") / overture.prefix() / "type=division_area"
GEONAMES = datasets.path("geonames")
NE_ADMIN1 = datasets.path() / "boundaries" / "ne_10m_admin_1_states_provinces.zip"

METROPOLITAN = set("BA BO CA CT FI GE ME MI NA PA RC RM SS TO VE".split())
CONSORTIA = set("AG CL EN RG SR TP".split())


def _code(value):
    return RegionCode(value=value, level=Level.ADM1, country="ITA")


def _units() -> dict:
    return {code: u for code, u in secondlevel.load().items() if u.country == "ITA"}


def test_the_table_holds_italys_109_units_of_four_kinds():
    units = _units()
    assert len(units) == 109 and {(u.dataset, u.level) for u in units.values()} == {("ovt", 2)}
    kinds = {code[3:]: u.category for code, u in units.items()}
    assert {c for c, kind in kinds.items() if kind == "metropolitan city"} == METROPOLITAN
    assert {c for c, kind in kinds.items() if kind == "free municipal consortium"} == CONSORTIA
    assert {c for c, kind in kinds.items() if kind == "autonomous province"} == {"BZ", "TN"}
    assert Counter(kinds.values())["province"] == 86
    # Friuli-Venezia Giulia's four are provinces (ruled 2026-12-14 by Jens Nordmark (@nordmarj): "Province now").
    assert {kinds[c] for c in ("GO", "PN", "TS", "UD")} == {"province"}
    assert {code for code, u in units.items() if u.parent == "IT-36"} == {"IT-GO", "IT-PN", "IT-TS", "IT-UD"}
    assert {code for code, u in units.items() if u.parent == "IT-88"} == {
        "IT-CA", "IT-NU", "IT-OG", "IT-OR", "IT-OT", "IT-SS", "IT-SU", "IT-VS"}


def test_the_aosta_valley_is_italys_one_gap():
    (gap,) = [g for g in secondlevel.load_gaps().values() if g.country == "ITA"]
    assert (gap.card, gap.dataset, gap.level) == ("IT-23", "ovt", 2) and "between" not in secondlevel.gap_stamp("ITA")
    parents = {u.parent for u in _units().values()}
    assert len(parents) == 19 and "IT-23" not in parents                        # every region but the Aosta Valley


def test_sardinias_new_provinces_are_provisional_and_two_codes_are_a_persons():
    named = {code: unit for (country, _, unit), code in judgements.provisional_units().items() if country == "ITA"}
    ruled = {code: unit for (country, _, unit), code in judgements.ruled_units().items() if country == "ITA"}
    assert set(named) == {"IT-OG", "IT-OT", "IT-SU", "IT-VS"} and set(ruled) == {"IT-GO", "IT-TS"}
    units = _units()
    assert {code: units[code].unit for code in {**named, **ruled}} == {**named, **ruled}
    # The register's IT-SU is the province abolished in 2025: the card keeps its code and shows no ISO code.
    assert iso3166_2.holds("IT-SU") and not unitcodes.registered("IT-SU")
    assert all(iso3166_2.holds(code) for code in ruled)


def test_a_card_on_its_iso_code_by_a_gadm_row_is_of_a_country_gadm_draws():
    """`BoundaryStore.context` draws GADM's units round a card that `gadm_iso.tsv` lists, whatever draws its country."""
    with open(ROOT / "subdivision_sources.toml", "rb") as handle:
        sources = tomllib.load(handle)["country"]
    lines = gadmiso.FILE.read_text(encoding="utf-8-sig").splitlines()[1:]
    listed = {line.split("\t")[1].split(".")[0] for line in lines if line}
    assert len(listed) > 50 and {iso3: sources[iso3] for iso3 in listed if sources.get(iso3, "gadm") != "gadm"} == {}


def test_a_county_card_is_minted_on_its_dataset():
    assert keys.kind_and_dataset("IT-RN", keys.LIVE, keys.Sources()) == ("2", "subdivision", "ovt")


@pytest.fixture(scope="module")
def store():
    from src.config import RunConfig

    return boundaries.BoundaryStore.from_config(RunConfig.load(ROOT / "config.toml"), allow_download=False)


@pytest.mark.skipif(not COUNTIES.exists(), reason="Overture's division areas not downloaded")
def test_italys_store_draws_the_counties_with_the_aosta_valley_as_a_gap(store):
    units = _units()
    frame = store.second_level_frame("ITA")
    assert list(frame.index) == sorted(units) and list(frame["division"]) == [units[c].unit for c in sorted(units)]
    record = store.record(_code("IT-BZ"))
    # Overture's base water is credited as well: the lakes `added_lakes.tsv` adds from it (Lake Iseo among them) are
    # drawn on the province's map.
    assert (record.category, record.admin, record.sources) == (
        "autonomous province", "Italy", [boundaries.OVERTURE_ATTRIBUTION, boundaries.OVERTURE_WATER_ATTRIBUTION])
    rimini = _code("IT-RN")
    (siblings,) = [frame for frame, role in store.context(rimini) if role == "siblings"]
    assert sorted(siblings.index) == sorted(set(units) - {"IT-RN"})
    assert store.subdivision_gap(rimini).covers(Point(7.3201, 45.7370))          # the town of Aosta
    # A region's record and the regions round it are Overture's alike.
    region = store.record(_code("IT-45"))
    (regions,) = [frame for frame, role in store.context(_code("IT-45")) if role == "siblings"]
    assert len(regions) == 19 and boundaries.OVERTURE_ATTRIBUTION in region.sources
    assert store.record(_code("IT-23")).geometry.covers(Point(*secondlevel.gaps()["IT-23"].point))


@pytest.mark.skipif(not (COUNTIES.exists() and GEONAMES.exists() and NE_ADMIN1.exists()),
                    reason="Overture's division areas, the GeoNames dump or Natural Earth's admin-1 not downloaded")
def test_italys_units_are_coded_by_five_pairs_of_routes(store):
    held = _units()
    pairs = [[secondlevel.reference_route(name, "ovt") for name in pair] for pair in (
        ("gn2", "ne"), ("gn2", "ovt2-ne"), ("gn2", "ovt2-wd"), ("ruled", "ne"), ("ruled", "gn2"))]
    others = {code: u.category for code, u in held.items() if u.category != "province"}
    rows, gaps, left_out = secondlevel.measure_tier(store, "ITA", "province", pairs, secondlevel.load_gaps(),
                                                    dataset="ovt", categories=others)
    assert gaps == [] and left_out == []
    assert {r["code"]: secondlevel.Unit(r["code"], "ITA", r["dataset"], int(r["level"]), r["unit"], r["parent"],
                                        r["category"], (float(r["lon"]), float(r["lat"]))) for r in rows} == held
    why = {r["code"]: r["#why"] for r in rows}
    assert "has the ISO 3166-2 code IT-VE (P300)" in why["IT-VE"] and "is the item of IT-RN" in why["IT-RN"]
