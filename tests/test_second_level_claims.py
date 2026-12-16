"""A second level's claiming units (`disputed.measure_units`, `claimedground`, `datastamp.claimed_ground_component`):
a second-level card whose ground holds ground its state claims and does not hold is a claiming unit by the same rule
as a first-level card, measured on the tier as its cards draw it; and a claiming unit of one tier moves no key of the
other. On small inputs: a country of two regions and three provinces, and one claimed area."""

from types import SimpleNamespace

import geopandas as gpd
from shapely.geometry import box

from src import claimedground, datastamp, disputed, secondlevel

AREA = box(2, 0, 4, 2)          # claimed by XXX, held by YYY


def _frame(boxes: dict) -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(index=list(boxes), crs="EPSG:4326", geometry=list(boxes.values()))


def _unit(code):
    return secondlevel.Unit(code, "XXX", "ovt", 2, f"u-{code}", "XX-01", "province", (0.5, 0.5))


class _Store:
    """XXX: two regions, the east one holding the area; three provinces, one wholly in the area, one a sliver."""

    no_subdivisions: set = set()
    disputed_areas = {"B99": {"case": "held", "held_by": "YYY", "claimed_by": "XXX", "name": "The Area"}}

    def disputed_features(self):
        return {"B99": AREA}

    def level0_codes(self):
        return ["XXX", "YYY"]

    def subdivision_frame(self, iso3):
        return _frame({"XX-01": box(0, 0, 2, 2), "XX-02": box(2, 0, 4, 2)})

    def second_level_frame(self, iso3):
        return _frame({"XX-AAA": box(0, 0, 2.01, 2), "XX-BBB": box(2.01, 0, 3, 2), "XX-CCC": box(3, 0, 4, 2)})

    def drawn_geometry(self, code, geometry):
        return geometry

    def drawn_by(self, code):
        return secondlevel.SOURCE if code.value in secondlevel.units() else "gb"


def test_a_second_level_card_is_a_claiming_unit_by_the_same_rule(monkeypatch):
    tier = {c: _unit(c) for c in ("XX-AAA", "XX-BBB", "XX-CCC")}
    monkeypatch.setattr(secondlevel, "units", lambda: tier)
    found = {(key, card): note for key, card, note in disputed.measure_units(_Store())}
    # The region holding the area, and the two provinces holding half of it each; the sliver of XX-AAA is no part.
    assert set(found) == {("B99", "XX-02"), ("B99", "XX-BBB"), ("B99", "XX-CCC")}
    assert found[("B99", "XX-CCC")].startswith("The Area: ovt (the second level) draws ")
    assert found[("B99", "XX-02")].startswith("The Area: gb draws ")


def test_a_country_with_no_second_level_is_measured_as_before(monkeypatch):
    monkeypatch.setattr(secondlevel, "units", lambda: {})
    store = _Store()
    store.second_level_frame = lambda iso3: (_ for _ in ()).throw(AssertionError("no tier to read"))
    assert [(k, c) for k, c, _n in disputed.measure_units(store)] == [("B99", "XX-02")]


def test_the_second_levels_cards_are_measured_for_the_claimed_ground_list(monkeypatch):
    monkeypatch.setattr(secondlevel, "units", lambda: {"XX-CCC": _unit("XX-CCC")})
    assert claimedground.tier_codes("XXX") == {"XX-CCC"} and claimedground.tier_codes("YYY") == set()


def test_a_claiming_unit_of_one_tier_moves_no_key_of_the_other(monkeypatch, tmp_path):
    tier = {"XX-CCC": _unit("XX-CCC")}
    monkeypatch.setattr(secondlevel, "units", lambda: tier)
    areas = {"B99": {"case": "held", "held_by": "YYY", "claimed_by": "XXX", "name": "The Area"}}
    (tmp_path / "ne_10m_admin_0_disputed_areas.zip").write_bytes(b"layer")

    def store(units):
        return SimpleNamespace(disputed_areas=areas, disputed_units=disputed.UnitTable(units), data_dir=str(tmp_path),
                               alpha2_to_alpha3=lambda: {"XX": "XXX"}, disputed_features=lambda: {})

    first = store({"XX-02": ("B99",)})
    both = store({"XX-02": ("B99",), "XX-CCC": ("B99",)})
    component = datastamp.claimed_ground_component
    # Adding the second level's claiming unit moves the second level's component, not the first level's.
    assert component(both, "XXX", second_level=False) == component(first, "XXX", second_level=False)
    assert component(both, "XXX", second_level=True) != component(first, "XXX", second_level=True)
    # Without a tier named, every claiming unit is held, as before.
    assert component(both, "XXX") != component(first, "XXX")
    assert component(first, "XXX") == component(first, "XXX", second_level=False)
