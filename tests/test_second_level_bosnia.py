"""Bosnia and Herzegovina as the tables hold it: the two entities, the Brčko District and the ten cantons all drawn from
Overture (ruled 2026-12-28 by Jens Nordmark (@nordmarj))."""

from pathlib import Path

import pytest
import shapely
from shapely.geometry import Point

from src import boundaries, datasets, engine, gadmiso, judgements, keys, overture, secondlevel
from src.codes import Level, RegionCode

ROOT = Path(__file__).resolve().parent.parent
COUNTIES = datasets.path("overture") / overture.prefix() / "type=division_area"
CANTONS = [f"BA-{n:02d}" for n in range(1, 11)]
REGIONS = ["BA-BIH", "BA-BRC", "BA-SRP"]


def _units() -> dict:
    return {code: u for code, u in secondlevel.load().items() if u.country == "BIH"}


def test_the_ten_cantons_are_overtures_counties_under_their_own_codes():
    units = _units()
    assert sorted(units) == CANTONS
    assert {(u.dataset, u.level, u.parent, u.category) for u in units.values()} == {("ovt", 2, "BA-BIH", "canton")}
    named = {code: unit for (country, dataset, unit), code in judgements.provisional_units().items()
             if (country, dataset) == ("BIH", "ovt")}
    assert named == {code: u.unit for code, u in units.items()}
    assert keys.kind_and_dataset("BA-02", keys.LIVE, keys.Sources())[2] == "ovt"
    assert not any(gadmiso.is_rekeyed(code) for code in REGIONS)       # no GADM unit draws a card of the country


@pytest.fixture(scope="module")
def store():
    from src.config import RunConfig

    if not COUNTIES.exists():
        pytest.skip("Overture's division areas not downloaded")
    return boundaries.BoundaryStore.from_config(RunConfig.load(ROOT / "config.toml"), allow_download=False)


def test_the_cantons_fill_the_federation_and_posavina_is_two_pieces(store):
    assert store.subdivision_source("BIH") == "ovt"
    regions, cantons = store.admin1_ovt("BIH").geometry, store.second_level_frame("BIH").geometry
    assert sorted(regions.index) == REGIONS and list(cantons.index) == CANTONS
    # Every canton under the entity's own line: their union is the Federation, nothing over and nothing short.
    assert shapely.union_all(list(cantons)).symmetric_difference(regions["BA-BIH"]).area < 1e-9
    orasje, odzak = Point(18.69334, 45.03366), Point(18.3266, 45.0106)
    pieces = [p for p in shapely.get_parts(cantons["BA-02"]) if p.covers(orasje) or p.covers(odzak)]
    assert len(pieces) == 2                                            # Orašje and Odžak, Republika Srpska between
    assert regions["BA-SRP"].covers(Point(18.4700, 45.0500))           # Šamac


def test_the_record_and_the_gaps_are_overtures(store):
    def code(value):
        return RegionCode(value=value, level=Level.ADM1, country="BIH")

    for value in ("BA-SRP", "BA-02"):
        sources = store.record(code(value)).sources
        assert boundaries.OVERTURE_ATTRIBUTION in sources and not any("GADM" in s for s in sources)
    eng = engine.Engine.__new__(engine.Engine)
    eng.today = lambda: store
    ground = eng.gap_units("BIH")
    regions = store.admin1_ovt("BIH").geometry
    assert {card: g.equals(regions[card]) for card, g in ground.items()} == {"BA-BRC": True, "BA-SRP": True}
