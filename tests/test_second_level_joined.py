"""A second-level card the dataset draws as several units (`secondlevel.joined`), on a table written for the test, since no
tier has one; and two nations' tiers: Rwanda's 30 districts, Nepal's 77."""

from collections import Counter
from types import SimpleNamespace

import geopandas as gpd
import pytest
from shapely.geometry import box

from src import boundaries, datasets, datastamp, iso3166_2, judgements, secondlevel
from src.codes import Level, RegionCode

DATA = datasets.path() / "boundaries"
HEADER = "code\tcountry\tdataset\tlevel\tunit\tparent\tcategory\tlon\tlat\t#why"
BOTH = "DE-1\tDEU\tgadm\t2\tX.1 X.2\tDE-BY\tdistrict\t0.5\t0.5\tthe two units taken as one"
OTHER = "DE-2\tDEU\tgadm\t2\tX.3\tDE-BY\tdistrict\t2.5\t0.5\tone unit"


def _frame(**columns):
    data = {"CC_2": ["09111", "09112", "09211", "09999"], "NAME_2": ["One", "Two", "Three", "Four"],
            "COUNTRY": ["Germany"] * 4, **columns}
    return gpd.GeoDataFrame(data, index=["X.1", "X.2", "X.3", "X.4"],
                            geometry=[box(n, 0, n + 1, 1) for n in range(4)], crs="EPSG:4326")


def _tier(*rows):
    return secondlevel.parse("\n".join((HEADER, *rows)) + "\n")


# --- the table --------------------------------------------------------------------------------------------------------

def test_a_row_may_list_several_units_and_each_belongs_to_one_row_only():
    tier = _tier(BOTH, OTHER)
    assert (tier["DE-1"].unit, tier["DE-1"].units) == ("X.1 X.2", ("X.1", "X.2"))
    assert tier["DE-2"].units == ("X.3",)
    for units, message in (("X.3 X.2", "unit X.2 is listed twice"), ("X.3 X.3", "unit X.3 is listed twice"),
                           ("X.3  X.4", "not separated by single spaces")):
        with pytest.raises(secondlevel.SecondLevelTableError, match=message):
            _tier(BOTH, OTHER.replace("X.3", units))


def test_a_gap_may_hold_no_unit_a_joined_card_lists():
    gap = "country\tcard\tdataset\tlevel\tunit\tlon\tlat\t#why\nDEU\tDE-BE\tgadm\t2\tX.2\t1.5\t0.5\ta gap\n"
    with pytest.raises(secondlevel.SecondLevelTableError, match="X.2 is a unit of the second level"):
        secondlevel.parse_gaps(gap, tier=_tier(BOTH))


# --- the ground -------------------------------------------------------------------------------------------------------

def test_joined_units_are_one_ground_with_no_border_left_between_them():
    frame = _frame()
    out = secondlevel.joined(frame, ["X.1 X.2", "X.3"])
    assert sorted(out.index) == ["X.1 X.2", "X.3", "X.4"]
    one = out.geometry["X.1 X.2"]
    assert one.geom_type == "Polygon" and one.equals(box(0, 0, 2, 1)) and not one.interiors
    # A value the units share is the card's; one they do not is nobody's, never the first unit's.
    assert (out.COUNTRY["X.1 X.2"], out.NAME_2["X.1 X.2"]) == ("Germany", "")
    assert out.geometry["X.3"].wkb == frame.geometry["X.3"].wkb and out.crs == frame.crs


def test_a_tier_of_single_units_is_read_as_it_was():
    frame = _frame()
    assert secondlevel.joined(frame, ["X.1", "X.3"]) is frame


def test_a_lost_or_shared_unit_is_refused():
    with pytest.raises(LookupError, match="no unit X.9"):
        secondlevel.joined(_frame(), ["X.1 X.9"])
    with pytest.raises(LookupError, match="two take X.2"):
        secondlevel.joined(_frame(), ["X.1 X.2", "X.2 X.3"])


def test_the_frame_and_the_record_of_a_joined_card(monkeypatch):
    tier = _tier(BOTH, OTHER)
    monkeypatch.setattr(secondlevel, "units", lambda: tier)
    monkeypatch.setattr(secondlevel, "gaps", lambda: {})
    monkeypatch.setattr(secondlevel, "JOINED_UNIT_NAMES", {"DE-1": "The Whole"})
    monkeypatch.setattr(secondlevel, "dataset_frame", lambda store, iso3, dataset, level: _frame())
    store = boundaries.BoundaryStore(DATA, allow_download=False)
    frame = store.second_level_frame("DEU")
    assert list(frame.index) == ["DE-1", "DE-2"] and frame.geometry["DE-1"].equals(box(0, 0, 2, 1))
    record = store._second_level_record(RegionCode(value="DE-1", level=Level.ADM1, country="DEU"))
    assert (record.name_en, record.name_native, record.category, record.admin) == ("The Whole", "", "district", "Germany")
    # With no name in the table the card is refused, not named after one of its units.
    monkeypatch.setattr(secondlevel, "JOINED_UNIT_NAMES", {})
    with pytest.raises(LookupError, match="DE-1"):
        store._second_level_record(RegionCode(value="DE-1", level=Level.ADM1, country="DEU"))


def test_every_unit_the_dataset_lost_is_named(monkeypatch):
    tier = _tier(BOTH.replace("X.1 X.2", "X.1 X.8 X.9"), OTHER)
    monkeypatch.setattr(secondlevel, "units", lambda: tier)
    monkeypatch.setattr(secondlevel, "dataset_frame", lambda store, iso3, dataset, level: _frame())
    with pytest.raises(LookupError, match="DE-1: gadm level 2 has no unit X.8, X.9"):
        boundaries.BoundaryStore(DATA, allow_download=False).second_level_frame("DEU")


# --- the key ----------------------------------------------------------------------------------------------------------

def test_only_a_country_with_a_joined_card_has_the_join_in_its_key(monkeypatch):
    monkeypatch.setattr(secondlevel, "units", lambda: _tier(BOTH, OTHER))
    assert secondlevel.stamp_joined("DEU") == {"joined": secondlevel.JOINED_VERSION}
    monkeypatch.setattr(secondlevel, "units", lambda: _tier(OTHER))
    assert secondlevel.stamp_joined("DEU") == {}


def test_no_nation_in_the_deck_has_a_join_in_its_key():
    held = {u.country for u in secondlevel.load().values()}
    assert not [iso3 for iso3 in held if secondlevel.stamp_joined(iso3)] and not secondlevel.JOINED_UNIT_NAMES


# --- the measurement --------------------------------------------------------------------------------------------------

def _column(spec, frame, monkeypatch, cells=()):
    monkeypatch.setattr(secondlevel, "dataset_frame", lambda store, iso3, dataset, level: frame)
    store = SimpleNamespace(alpha3_to_alpha2=lambda: {"DEU": "DE"})
    answers = secondlevel.column_route(spec).find(store, "DEU", secondlevel.joined(frame, list(cells)))
    return {unit: answer.code for unit, answer in answers.items()}, answers


def test_part_of_a_column_is_a_code_where_no_unit_outside_the_card_shares_it(monkeypatch):
    codes, _ = _column("CC_2:3", _frame(), monkeypatch, ["X.1 X.2"])
    assert codes == {"X.1 X.2": "DE-091", "X.3": "DE-092", "X.4": "DE-099"}
    # A unit left out of the card shares its number, so neither has it.
    codes, answers = _column("CC_2:3", _frame(CC_2=["09111", "09112", "09113", "09999"]), monkeypatch, ["X.1 X.2"])
    assert codes["X.1 X.2"] is None and codes["X.3"] is None
    assert "X.3" in answers["X.1 X.2"].text


def test_units_whose_numbers_differ_give_a_joined_card_no_code(monkeypatch):
    codes, answers = _column("CC_2:3", _frame(), monkeypatch, ["X.1 X.3"])
    assert codes["X.1 X.3"] is None and "091, 092" in answers["X.1 X.3"].text


def test_the_last_characters_of_a_column(monkeypatch):
    codes, _ = _column("CC_2:-3", _frame(CC_2=["NP0101", "NP0102", "NP0203", "NP0775"]), monkeypatch)
    assert codes == {"X.1": "DE-101", "X.2": "DE-102", "X.3": "DE-203", "X.4": "DE-775"}


@pytest.mark.parametrize("spec", ("CC_2:0", "CC_2:x", "CC_2:-"))
def test_a_part_that_is_no_number_of_characters_is_refused(spec):
    with pytest.raises(ValueError, match="number of characters"):
        secondlevel.column_route(spec)


def test_a_joined_cards_key_names_each_of_its_units_once(tmp_path):
    def named(*rows):
        (tmp_path / "code_keys.tsv").write_text("\n".join(("kind\tcode\tkey\tdataset\tcountry\tcodes\t#why", *rows)) + "\n",
                                                encoding="utf-8")
        judgements._named_units.cache_clear() if hasattr(judgements._named_units, "cache_clear") else None
        return judgements._named_units(tmp_path)

    first = "provisional\tDE-1\tX.1 X.2\tgadm\tDEU\t-\twhy"
    assert named(first)[("DEU", "gadm", "X.1 X.2")] == ("provisional", "DE-1")
    for other in ("provisional\tDE-2\tX.2 X.3\tgadm\tDEU\t-\twhy", "provisional\tDE-2\tX.3 X.3\tgadm\tDEU\t-\twhy"):
        with pytest.raises(ValueError, match="named twice"):
            named(first, other)
    with pytest.raises(ValueError, match="single spaces"):
        named(first.replace("X.1 X.2", "X.1  X.2"))


# --- the two nations -------------------------------------------------------------------------------------------------

COUNTS = {"RWA": (30, {"RW-01": 3, "RW-02": 7, "RW-03": 5, "RW-04": 7, "RW-05": 8}),
          "NPL": (77, {"NP-P1": 14, "NP-P2": 8, "NP-P3": 13, "NP-P4": 11, "NP-P5": 12, "NP-P6": 10, "NP-P7": 9})}


@pytest.mark.parametrize("iso3", sorted(COUNTS))
def test_the_units_of_each_nation(iso3):
    count, parents = COUNTS[iso3]
    units = secondlevel.of_country(iso3)
    assert len(units) == count and Counter(u.parent for u in units) == parents
    assert {u.category for u in units} == {"district"}
    # Each code is a person's row of `code_keys.tsv`, naming the same units.
    named = judgements.provisional_units()
    assert all(named[(iso3, u.dataset, u.unit)] == u.code and u.code in iso3166_2.PROVISIONAL for u in units)


def test_the_stamp_of_a_joined_tier_holds_the_join(monkeypatch, tmp_path):
    monkeypatch.setattr(secondlevel, "units", lambda: _tier(BOTH, OTHER))
    monkeypatch.setattr(secondlevel, "gaps", lambda: {})
    (tmp_path / "gadm41_DEU.gpkg").write_bytes(b"one")
    store = SimpleNamespace(data_dir=tmp_path, no_subdivisions=set(), gadm_adm1_stale=set(),
                            alpha3_to_alpha2=lambda: {"DEU": "DE"}, subdivision_source=lambda iso3: "gadm")
    before = datastamp.country_component(store, None, "DEU", "level2")
    monkeypatch.setattr(secondlevel, "JOINED_VERSION", secondlevel.JOINED_VERSION + 1)
    assert datastamp.country_component(store, None, "DEU", "level2") != before
