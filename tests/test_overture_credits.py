"""A map drawn from an Overture division credits the geoBoundaries file the division was taken from, where it was."""

import tomllib
from pathlib import Path

import pycountry
import pytest
from shapely.geometry import box

from src import boundaries, citations, datasets, overture, secondlevel
from src.codes import Level, RegionCode

AREAS = datasets.path("overture") / overture.prefix(overture.RELEASE, "divisions", "division_area")
ONS = ("Source: Office for National Statistics licensed under the Open Government Licence v.3.0. "
       "Contains OS data © Crown copyright and database right 2019")


def test_the_counties_of_a_listed_country_credit_their_file_beside_overture():
    credits = boundaries.overture_credits("GBR", 2)
    assert credits[0] == boundaries.OVERTURE_ATTRIBUTION and len(credits) == 2
    assert credits[1] == f"{boundaries.GEOBOUNDARIES_ATTRIBUTION}; GBR ADM2 from Open Geography Portal ({ONS})"
    assert boundaries.overture_credits("GBR", 1) == boundaries.overture_credits("CHN", 2) == [boundaries.OVERTURE_ATTRIBUTION]
    assert citations.map_credit("<br>".join(credits)) == citations.MAP_CREDIT


def test_an_island_from_a_listed_countrys_county_credits_its_file():
    credits = boundaries.gadm_overture_credits("PNG")
    assert credits == boundaries.overture_credits("PNG", 2) and "PNG ADM2 from OCHA ROAP" in credits[1]
    assert boundaries.gadm_overture_credits("BGD") == [boundaries.OVERTURE_ATTRIBUTION]


@pytest.mark.parametrize("country, extra", [("GBR", 1), ("CHN", 0)])
def test_every_way_a_card_reads_counties_carries_the_credit(monkeypatch, country, extra):
    store = boundaries.BoundaryStore.__new__(boundaries.BoundaryStore)
    credits = boundaries.overture_credits(country, 2)
    assert len(credits) == 1 + extra
    assert store._gap_credits(country, "ovt") == credits
    code = RegionCode(value="XX-A", level=Level.ADM1, country=country)
    frame = type("F", (), {"loc": {"XX-A": type("R", (), {"geometry": box(0, 0, 1, 1)})()}})()
    monkeypatch.setattr(boundaries, "TIER_JOINED", {"XX-A": ("A", "county", ("a",), 0.5, 0.5)})
    monkeypatch.setattr(boundaries, "TIER_UNITS", {"XX-A": "ovt-union"})
    monkeypatch.setattr(store, "joined_frame", lambda _iso3: frame, raising=False)
    monkeypatch.setattr(store, "_country_row", lambda _iso3: {}, raising=False)
    assert store._joined_record(code).sources == credits


def _alpha3(alpha2: str) -> str:
    found = pycountry.countries.get(alpha_2=alpha2)
    return found.alpha_3 if found else alpha2


def _read_from_overture() -> set[tuple[str, int]]:
    """Every (country, level) of Overture's divisions a card reads by its tables: its units, gaps, islands, border
    ground and lines moved, joined units, and first levels."""
    out = {(u.country, u.level) for u in secondlevel.units().values() if u.dataset == "ovt"}
    out |= {(iso3, 2) for iso3 in {u.country for u in secondlevel.units().values()}
            for gap in secondlevel.gaps_of(iso3) if gap.dataset == "ovt"}
    out |= {(gid.split(".")[0], 2) for table in (boundaries.GADM_ISLANDS_FROM_OVERTURE, boundaries.GADM_BORDER_FROM_OVERTURE)
            for gid, entry in table.items() if entry[0] == "ovt county"}
    out |= {(gid.split(".")[0], 1) for gid, (_other, clip) in boundaries.GADM_GROUND_MOVED.items() if clip[0] == "ovt"}
    out |= {(_alpha3(code[:2]), 2) for code, dataset in boundaries.TIER_UNITS.items()
            if dataset == "ovt-union"}
    first = tomllib.loads(Path("subdivision_sources.toml").read_text(encoding="utf-8"))["country"]
    return out | {(iso3, {"ovt": 1, "ovt2": 2}[source]) for iso3, source in first.items() if source in ("ovt", "ovt2")}


@pytest.mark.skipif(not list(AREAS.glob("*.parquet")), reason="needs the local Overture mirror")
def test_the_listed_countries_are_the_ones_the_release_took_from_geoboundaries():
    import duckdb

    rows = duckdb.connect().execute(f"""
        SELECT DISTINCT country, subtype FROM read_parquet('{(AREAS / '*.parquet').as_posix()}')
        WHERE subtype IN ('region', 'county') AND is_land
          AND len(list_filter(sources, s -> s.dataset = 'geoBoundaries')) > 0""").fetchall()
    taken = {(_alpha3(country), 1 if subtype == "region" else 2) for country, subtype in rows}
    listed = set(boundaries.OVERTURE_GEOBOUNDARIES_TERMS)
    assert listed <= taken, "listed, and no longer taken from geoBoundaries"
    assert _read_from_overture() & taken <= listed, "taken from geoBoundaries, and not credited"
