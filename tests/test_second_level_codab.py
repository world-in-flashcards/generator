"""The route reading a unit's P-code from OCHA COD-AB by geometry (`secondlevel.CODAB_TIER`): Côte d'Ivoire's
regions, keyed provisionally `CI-R` and COD-AB's two digits (ruled 2026-12-15 by Jens Nordmark (@nordmarj))."""
from __future__ import annotations

import geopandas as gpd
import pytest
from shapely.geometry import box

from src import codab, iso3166_2, judgements, secondlevel
from tests.test_second_level_codes import _Store


def _cod(boxes: dict) -> gpd.GeoDataFrame:
    """COD-AB's units as `codab.read_level` gives them: indexed by P-code, with their version and date."""
    frame = gpd.GeoDataFrame({"version": ["v01"] * len(boxes), "valid_on": ["2018-07-06"] * len(boxes)},
                             index=list(boxes), crs="EPSG:4326",
                             geometry=[box(west, 45, west + width, 46) for west, width in boxes.values()])
    frame.index.name = "pcode"
    return frame


# COD-AB as it would draw the store's four units: the first two a little off, the third a much larger unit, the fourth
# a unit with no row.
COD = {"FR01": (0.02, 1), "FR02": (1.02, 0.97), "FR03": (2, 1.15), "FR04": (3.02, 1)}
TABLE = {"FRA": {"FR01": "FR-R01", "FR02": "FR-R02", "FR03": "FR-R03"}}


@pytest.fixture
def cod(monkeypatch):
    monkeypatch.setattr(codab, "read_level", lambda iso3, level: _cod(COD))
    monkeypatch.setattr(secondlevel, "CODAB_TIER_CODES", TABLE)
    monkeypatch.setattr(iso3166_2, "PROVISIONAL", {**iso3166_2.PROVISIONAL,
                                                   **{c: "test" for c in TABLE["FRA"].values()}})


def test_a_units_p_code_by_geometry_gives_the_code_a_persons_row_gives_it(cod):
    answers = secondlevel.reference_route("cod1").find(_Store(), "FRA", _Store().units)
    assert answers["FRA.1.1_1"].code == "FR-R01"
    assert "COD-AB edition" in answers["FRA.1.1_1"].text and "admin1 unit FR01" in answers["FRA.1.1_1"].text
    assert "whose P-code dataset_codes.tsv gives the code FR-R01" in answers["FRA.1.1_1"].text
    assert answers["FRA.5.1_1"].code == "FR-R02"
    # A unit holding under 90% of COD-AB's unit gives nothing, whatever the row says (La Mé).
    assert answers["FRA.8.3_1"].code is None and "no mutual match of 90%" in answers["FRA.8.3_1"].text
    # A unit whose P-code no row codes gives nothing.
    assert answers["FRA.9.9_1"].code is None
    assert "whose P-code no row `cod tier-code`" in answers["FRA.9.9_1"].text


def test_the_route_stands_beside_a_persons_rows_and_both_must_agree(cod, monkeypatch):
    monkeypatch.setattr(judgements, "provisional_units",
                        lambda: {("FRA", "gadm", "FRA.1.1_1"): "FR-R01", ("FRA", "gadm", "FRA.5.1_1"): "FR-R09",
                                 ("FRA", "gadm", "FRA.8.3_1"): "FR-R03"})
    routes = [secondlevel.reference_route(n) for n in ("ruled", "cod1")]
    rows, left_out = secondlevel.measure(_Store(), "FRA", "region", routes)
    assert [r["code"] for r in rows] == ["FR-R01"]
    assert "FRA.5.1_1: ruled gives FR-R09, cod1 gives FR-R02" in left_out
    assert any(line.startswith("FRA.8.3_1: ruled gives FR-R03, cod1 gives nothing") for line in left_out)


def test_the_route_reads_cod_ab_and_never_pairs_with_itself():
    route = secondlevel.reference_route("cod2")
    assert route.reads == frozenset({"COD-AB"})
    secondlevel.check_routes([secondlevel.reference_route("ruled"), route])
    with pytest.raises(ValueError, match="independent"):
        secondlevel.check_routes([secondlevel.reference_route("cod1"), route])


def test_a_country_with_no_rows_or_a_row_cod_ab_lacks_is_refused(monkeypatch):
    monkeypatch.setattr(codab, "read_level", lambda iso3, level: _cod(COD))
    monkeypatch.setattr(secondlevel, "CODAB_TIER_CODES", {})
    with pytest.raises(LookupError, match="no rows `cod tier-code`"):
        secondlevel.reference_route("cod1").find(_Store(), "FRA", _Store().units)
    monkeypatch.setattr(secondlevel, "CODAB_TIER_CODES", {"FRA": {**TABLE["FRA"], "FR77": "FR-R77"}})
    with pytest.raises(LookupError, match="FR77"):
        secondlevel.reference_route("cod1").find(_Store(), "FRA", _Store().units)


def test_every_row_gives_one_p_code_a_provisional_code_of_its_own():
    table = secondlevel.CODAB_TIER_CODES
    assert all(isinstance(inner, dict) for inner in table.values())
    for country, inner in table.items():
        assert len(set(inner.values())) == len(inner), f"{country}: two P-codes give one code"
        assert all(iso3166_2.PROVISIONAL.get(code) or iso3166_2.holds(code) for code in inner.values()), country
