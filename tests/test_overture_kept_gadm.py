"""A first-level card of a country Overture draws that stays on GADM's unit (`boundaries.OVERTURE_KEPT_GADM`).

Ruled 2026-12-15 by Jens Nordmark (@nordmarj): Fiji's four division cards move to Overture's regions, which its 14
provinces fit exactly, and Rotuma (FJ-R) stays on GADM's unit FJI.4_1. `admin1_ovt` draws the card's row with the GADM
unit's geometry, so its siblings, shared bases and key are the country's, and every card of the country credits GADM.
"""

from pathlib import Path

import pytest

from src import boundaries, datasets, overture
from src.boundaries import BoundaryStore
from src.codes import Level, RegionCode
from src.config import RunConfig, load_subdivision_sources

AREAS = datasets.path("overture") / overture.prefix(overture.RELEASE, "divisions", "division_area")
GADM = datasets.path("boundaries") / "gadm41_FJI.gpkg"
needs_data = pytest.mark.skipif(not (any(AREAS.glob("*.parquet")) and GADM.exists()),
                                reason="Overture's divisions or GADM's Fiji not on disk")


def test_each_kept_card_is_of_a_country_overture_draws():
    _, sources = load_subdivision_sources(Path("subdivision_sources.toml"))
    import pycountry

    for gid, code in boundaries.OVERTURE_KEPT_GADM.items():
        iso3 = gid.split(".")[0]
        assert pycountry.countries.get(alpha_3=iso3).alpha_2 == code.split("-")[0]
        assert sources.get(iso3) == "ovt", f"{code} is kept on GADM in a country not drawn from Overture"


def test_rotuma_is_the_kept_card():
    assert boundaries.OVERTURE_KEPT_GADM == {"FJI.4_1": "FJ-R"}


@pytest.fixture(scope="module")
def store():
    return BoundaryStore.from_config(RunConfig.load(Path("config.toml")))


@needs_data
def test_the_kept_card_is_drawn_from_its_gadm_unit(store):
    frame = store.admin1_ovt("FJI")
    assert sorted(frame.index) == ["FJ-C", "FJ-E", "FJ-N", "FJ-R", "FJ-W"]
    assert frame.loc["FJ-R"].geometry.equals(store.adm1("FJI").loc["FJI.4_1"].geometry)


@needs_data
def test_every_card_of_the_country_credits_both_datasets(store):
    for value in ("FJ-C", "FJ-R"):
        record = store.record(RegionCode(value=value, level=Level.ADM1, country="FJI"))
        assert boundaries.OVERTURE_ATTRIBUTION in record.sources
        assert boundaries.GADM_ATTRIBUTION in record.sources
