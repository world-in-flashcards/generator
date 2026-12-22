"""The second level's codes: a unit takes its ISO 3166-2 code where two independent routes give it the same one
and the register holds it (`src/secondlevel.py`, "A unit's code is found by two routes that must agree")."""

from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import Point, box

from src import boundaries, datasets, iso3166_2, overture, secondlevel
from src.codes import Level, RegionCode

DATA = datasets.path() / "boundaries"
GADM_BEL = DATA / "gadm41_BEL.gpkg"
GADM_FRA = DATA / "gadm41_FRA.gpkg"
GADM_ESP = DATA / "gadm41_ESP.gpkg"
GB2_BEL = DATA / boundaries.GEOBOUNDARIES_DIR / "geoBoundaries-BEL-ADM2.geojson"
NE_ADMIN1 = DATA / "ne_10m_admin_1_states_provinces.zip"
COUNTIES = datasets.path("overture") / overture.prefix() / "type=division_area"
GEONAMES = datasets.path("geonames")

HEADER = "code\tcountry\tdataset\tlevel\tunit\tparent\tcategory\tlon\tlat\t#why"


# --- the table takes France's codes -------------------------------------------------------------------------------

@pytest.mark.parametrize("code", ["FR-01", "FR-95", "FR-2A", "FR-2B", "FR-75C"])
def test_a_departments_code_is_of_the_tables_shape(code):
    assert secondlevel._CODE_RE.match(code)
    parent = "FR-20R" if code in ("FR-2A", "FR-2B") else "FR-ARA"
    row = f"{code}\tFRA\tgadm\t2\tFRA.5.1_1\t{parent}\tdepartment\t9.009\t41.8725\tcoded by two routes that agree"
    (unit,) = secondlevel.parse(f"{HEADER}\n{row}\n").values()
    assert (unit.code, unit.parent, unit.category) == (code, parent, "department")


@pytest.mark.parametrize("code", ["FR-2a", "FR-2A1B5", "FRA.5.1_1", "FR.CS", "2A"])
def test_a_code_of_another_shape_is_refused(code):
    assert not secondlevel._CODE_RE.match(code)


# --- two routes, on a drawn country ---------------------------------------------------------------------------------

def _frame(boxes: dict, **columns) -> gpd.GeoDataFrame:
    """Unit squares of one degree, ``{index: (west, width)}``, on the 45th parallel."""
    return gpd.GeoDataFrame(columns, index=list(boxes), crs="EPSG:4326",
                            geometry=[box(west, 45, west + width, 46) for west, width in boxes.values()])


# The first level as the stub draws it: the first card twice its unit's width, so no unit is the whole of a card;
# and with the first card the first unit's own square, the unit its whole ground.
CARDS = {"FR-ARA": (-1, 2), "FR-20R": (1, 3)}
ONE_UNIT_CARD = {"FR-ARA": (0, 1), "FR-20R": (1, 3)}


class _Store:
    """What `secondlevel.measure` asks of a store: a country of four units in two first-level cards."""

    def __init__(self, cc2=("01", "2A", "75", "NA"), references=None, counties=None, first=("FR-ARA", "FR-20R"),
                 cards=None):
        self.cards = CARDS if cards is None else cards
        self.units = _frame({"FRA.1.1_1": (0, 1), "FRA.5.1_1": (1, 1), "FRA.8.3_1": (2, 1), "FRA.9.9_1": (3, 1)},
                            CC_2=list(cc2), NAME_2=["Ain", "Corse-du-Sud", "Paris", "Nowhere"])
        self.references = references or {}
        self.counties = counties
        self.first = first

    def adm2(self, iso3):
        return self.units

    def _iso_readers(self):
        return {name: (lambda iso3, frame=frame: frame) for name, frame in self.references.items()}

    def admin1_ne(self, iso3):
        return self.references["ne"]

    def admin2_ovt(self, iso3):
        return self.counties

    def alpha3_to_alpha2(self):
        return {"FRA": "FR"}

    def subdivision_source(self, iso3):
        return "gadm"

    def adm1_codes(self, iso3, source):
        return [RegionCode(value=value, level=Level.ADM1, country=iso3) for value in self.first]

    def subdivision_frame(self, iso3):
        return _frame(self.cards)


def _ne(boxes: dict, items: tuple = ()) -> gpd.GeoDataFrame:
    return _frame(boxes, wikidataid=list(items) or [""] * len(boxes))


# Natural Earth as it would draw the four units: the first two a little off, as another dataset's lines are.
NE = {"FR-01": (0.02, 1), "FR-2A": (1.02, 0.97), "FR-75": (2, 1), "FR-99": (3, 1)}


def _routes(*names):
    return [secondlevel.column_route(n) if n == "CC_2" else secondlevel.reference_route(n) for n in names]


def test_two_routes_that_agree_give_a_row_saying_how():
    store = _Store(references={"ne": _ne(NE)})
    rows, left_out = secondlevel.measure(store, "FRA", "department", _routes("CC_2", "ne"))
    assert [(r["code"], r["unit"], r["parent"]) for r in rows] == [("FR-01", "FRA.1.1_1", "FR-ARA"),
                                                                 ("FR-2A", "FRA.5.1_1", "FR-20R")]
    row = rows[0]
    assert [row[c] for c in secondlevel.COLUMNS[1:4]] + [row["category"]] == ["FRA", "gadm", "2", "department"]
    assert box(0, 45, 1, 46).covers(Point(float(row["lon"]), float(row["lat"])))
    why = row["#why"]
    assert "coded FR-01 by two routes that agree" in why
    assert "GADM's own `CC_2`, which holds 01, the part of the code after `FR-`" in why
    assert ("a join on geometry to FR-01 of Natural Earth's states and provinces (98.0% of the unit, 98.0% of FR-01, "
            "each the other's best match)") in why
    assert "The ISO 3166-2 register holds FR-01." in why and "100.0% in the first-level card FR-ARA" in why
    # The rows are of the table's own shape.
    assert set(secondlevel.parse(secondlevel.render_rows(rows))) == {"FR-01", "FR-2A"}
    assert len(rows) + len(left_out) == 4


def test_a_unit_the_routes_differ_on_is_left_out_with_both_values():
    reference = _ne({"FR-01": (0, 1), "FR-2B": (1, 1), "FR-75": (2, 1), "FR-99": (3, 1)})
    rows, left_out = secondlevel.measure(_Store(references={"ne": reference}), "FRA", "department",
                                         _routes("CC_2", "ne"))
    assert [r["code"] for r in rows] == ["FR-01"]
    assert "FRA.5.1_1: CC_2 gives FR-2A, ne gives FR-2B" in left_out


def test_a_unit_either_route_gives_nothing_is_left_out_with_the_reason():
    # Paris drawn half as wide by the reference: the unit lies whole in it, but it is half the unit's.
    reference = _ne({"FR-01": (0, 1), "FR-2A": (1, 1), "FR-75": (2, 2), "FR-99": (4, 1)})
    rows, left_out = secondlevel.measure(_Store(references={"ne": reference}), "FRA", "department",
                                         _routes("CC_2", "ne"))
    assert [r["code"] for r in rows] == ["FR-01", "FR-2A"]
    (paris,) = [line for line in left_out if line.startswith("FRA.8.3_1")]
    # The column's 75 is read as the code the register holds (`iso3166_2.RENAMED`); the stub reference's is not.
    assert paris == ("FRA.8.3_1: CC_2 gives FR-75C, ne gives nothing (no mutual match of 90%: the unit lies 100.0% in "
                     "FR-75, and FR-75 50.0% in the unit)")
    # GADM's `NA` is an empty cell, and so is no code.
    (nowhere,) = [line for line in left_out if line.startswith("FRA.9.9_1")]
    assert nowhere.startswith("FRA.9.9_1: CC_2 gives nothing (its `CC_2` is empty), ne gives nothing (no mutual match")


def test_a_code_both_routes_give_must_be_the_registers(monkeypatch):
    assert not iso3166_2.holds("FR-75") and iso3166_2.holds("FR-75C")
    # Without the register's rename of Paris's code, both routes give one the register does not hold.
    monkeypatch.delitem(iso3166_2.RENAMED, "FR-75", raising=False)
    store = _Store(references={"ne": _ne(NE)})
    rows, left_out = secondlevel.measure(store, "FRA", "department", _routes("CC_2", "ne"))
    assert "FR-75" not in {r["code"] for r in rows}
    assert "FRA.8.3_1: FR-75 by both routes, a code the ISO 3166-2 register does not hold" in left_out
    # A code the register has replaced is followed, whichever route read it: the column's here, the reference's
    # where its reader does (`BoundaryStore.admin1_ne`).
    monkeypatch.setitem(iso3166_2.RENAMED, "FR-75", "FR-75C")
    renamed = {iso3166_2.current(code): at for code, at in NE.items()}
    rows, left_out = secondlevel.measure(_Store(references={"ne": _ne(renamed)}), "FRA", "department",
                                         _routes("CC_2", "ne"))
    (paris,) = [r for r in rows if r["unit"] == "FRA.8.3_1"]
    assert paris["code"] == "FR-75C"
    assert "which holds 75, the part of the code after `FR-` (FR-75, which the register has replaced by FR-75C)" \
        in paris["#why"]


def test_a_first_level_cards_code_is_refused_and_a_tier_in_the_table_is_none(monkeypatch):
    reference = _ne({"FR-ARA": (0, 1), "FR-2A": (1, 1), "FR-75": (2, 1), "FR-99": (3, 1)})
    store = _Store(cc2=("ARA", "2A", "75", "NA"), references={"ne": reference})
    rows, left_out = secondlevel.measure(store, "FRA", "department", _routes("CC_2", "ne"))
    assert "FRA.1.1_1: FR-ARA, a first-level card, no unit of the tier" in left_out
    assert [r["code"] for r in rows] == ["FR-2A"]
    # The store lists the second-level cards the table holds after the first level's: measured again, a unit of
    # the tier is still a unit of the tier.
    held = secondlevel.Unit("FR-2A", "FRA", "gadm", 2, "FRA.5.1_1", "FR-20R", "department", (1.5, 45.5))
    monkeypatch.setattr(secondlevel, "units", lambda: {"FR-2A": held})
    store = _Store(references={"ne": _ne(NE)}, first=("FR-ARA", "FR-20R", "FR-2A"))
    rows, _ = secondlevel.measure(store, "FRA", "department", _routes("CC_2", "ne"))
    assert [r["code"] for r in rows] == ["FR-01", "FR-2A"]


# --- the gaps that are first-level cards ------------------------------------------------------------------------------

CARD_REFERENCE = {"FR-ARA": (0, 1), "FR-2A": (1, 1), "FR-75": (2, 1), "FR-99": (3, 1)}


def test_a_first_level_card_holding_no_unit_of_the_tier_is_a_gap_row(monkeypatch):
    # The first unit is the first-level card FR-ARA by both routes, and the tier has no unit in that card.
    monkeypatch.setattr(secondlevel, "units", lambda: {})
    store = _Store(cc2=("ARA", "2A", "75", "NA"), references={"ne": _ne(CARD_REFERENCE)}, cards=ONE_UNIT_CARD)
    rows, gaps, left_out = secondlevel.measure_tier(store, "FRA", "department", _routes("CC_2", "ne"))
    assert [(r["code"], r["parent"]) for r in rows] == [("FR-2A", "FR-20R")]
    (gap,) = gaps
    assert [gap[c] for c in secondlevel.GAP_COLUMNS] == ["FRA", "FR-ARA", "gadm", "2", "FRA.1.1_1", "0.5", "45.5"]
    assert gap["#why"].startswith("GADM 4.1 level 2 unit FRA.1.1_1 is the first-level card FR-ARA, by two routes "
                                  "that agree: GADM's own `CC_2`, which holds ARA,")
    assert "The unit lies 100.0% in the card and holds 100.0% of it, and no unit of FRA's second level lies in" \
        in gap["#why"]
    assert "(ruled 2026-12-09 by Jens Nordmark (@nordmarj))" in gap["#why"]
    # The unit is still left out of the tier, on the line it always had, and the two-value form is unchanged.
    assert "FRA.1.1_1: FR-ARA, a first-level card, no unit of the tier" in left_out
    assert secondlevel.measure(store, "FRA", "department", _routes("CC_2", "ne")) == (rows, left_out)
    # The row is of the gaps' table's own shape, and fits the units measured with it.
    tier = secondlevel.parse(secondlevel.render_rows(rows))
    assert set(secondlevel.parse_gaps(secondlevel.render_gap_rows(gaps), tier=tier)) == {"FR-ARA"}


def test_a_card_that_holds_a_unit_of_the_tier_or_is_not_the_unit_is_no_gap(monkeypatch):
    # A unit of the tier already lies in the card: its ground is no gap.
    held = secondlevel.Unit("FR-01", "FRA", "gadm", 2, "FRA.1.9_1", "FR-ARA", "department", (0.5, 45.5))
    monkeypatch.setattr(secondlevel, "units", lambda: {"FR-01": held})
    store = _Store(cc2=("ARA", "2A", "75", "NA"), references={"ne": _ne(CARD_REFERENCE)}, cards=ONE_UNIT_CARD)
    _, gaps, left_out = secondlevel.measure_tier(store, "FRA", "department", _routes("CC_2", "ne"))
    assert gaps == [] and "FRA.1.1_1 (FR-ARA): no gap row: units of the tier lie in the card" in left_out

    # The card is twice the unit: the unit is a part of it, not the card.
    class Wide(_Store):
        def subdivision_frame(self, iso3):
            return _frame({"FR-ARA": (0, 2), "FR-20R": (2, 2)})

    monkeypatch.setattr(secondlevel, "units", lambda: {})
    store = Wide(cc2=("ARA", "NA", "75", "NA"), references={"ne": _ne(CARD_REFERENCE)})
    rows, gaps, left_out = secondlevel.measure_tier(store, "FRA", "department", _routes("CC_2", "ne"))
    assert rows == [] and gaps == []
    assert ("FRA.1.1_1 (FR-ARA): no gap row: the unit lies 100.0% in the card and holds 50.0% of it") in left_out


def test_applying_a_measurement_adds_gap_rows_and_touches_no_row_there(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(secondlevel, "units", lambda: {})
    store = _Store(cc2=("ARA", "2A", "75", "NA"), references={"ne": _ne(CARD_REFERENCE)}, cards=ONE_UNIT_CARD)
    monkeypatch.setattr(boundaries.BoundaryStore, "from_config", classmethod(lambda cls, cfg: store))
    units_path, gaps_path = tmp_path / secondlevel.TABLE, tmp_path / secondlevel.GAPS_TABLE
    monkeypatch.setattr(secondlevel, "table_path", lambda notes_dir=None: units_path)
    monkeypatch.setattr(secondlevel, "gaps_table_path", lambda notes_dir=None: gaps_path)
    argv = ["--measure", "FRA", "--category", "department", "--column", "CC_2", "--reference", "ne"]
    # A dry run says what it would add and writes neither table.
    assert secondlevel.main(argv) == 0
    out = capsys.readouterr().out
    assert "1 new row(s), 0 already in second_level_units.tsv (dry run" in out
    assert "1 new gap row(s), 0 already in second_level_gaps.tsv (dry run" in out
    assert not units_path.exists() and not gaps_path.exists()
    # Applied: each table gains its row under its header.
    assert secondlevel.main([*argv, "--apply"]) == 0
    capsys.readouterr()
    tier = secondlevel.load(units_path)
    assert set(tier) == {"FR-2A"} and set(secondlevel.load_gaps(gaps_path, tier)) == {"FR-ARA"}
    first = (units_path.read_bytes(), gaps_path.read_bytes())
    assert b"\r" not in first[1] and first[1].startswith("\t".join([*secondlevel.GAP_COLUMNS, "#why"]).encode())
    # Applied again: nothing new, and neither file is written.
    stamps = (units_path.stat().st_mtime_ns, gaps_path.stat().st_mtime_ns)
    assert secondlevel.main([*argv, "--apply"]) == 0
    out = capsys.readouterr().out
    assert "0 new row(s), 1 already" in out and "0 new gap row(s), 1 already" in out
    assert (units_path.read_bytes(), gaps_path.read_bytes()) == first
    assert (units_path.stat().st_mtime_ns, gaps_path.stat().st_mtime_ns) == stamps
    # A row a person has edited is never touched: only a card the table lacks is added, below it.
    edited = first[1].replace(b"0.5\t45.5", b"0.6\t45.6")
    gaps_path.write_bytes(edited.replace(b"FR-ARA", b"FR-XXX").replace(b"FRA.1.1_1", b"FRA.7.7_1"))
    assert secondlevel.main([*argv, "--apply"]) == 0
    lines = gaps_path.read_bytes().split(b"\n")
    assert lines[1].startswith(b"FRA\tFR-XXX\tgadm\t2\tFRA.7.7_1\t0.6\t45.6\t")
    assert lines[2].startswith(b"FRA\tFR-ARA\tgadm\t2\tFRA.1.1_1\t0.5\t45.5\t") and lines[3:] == [b""]


def test_the_column_may_hold_the_whole_code_and_a_value_of_no_code_gives_nothing():
    store = _Store(cc2=("FR-01", "fr-2a", "FR.VP", "75 bis"), references={"ne": _ne(NE)})
    found = secondlevel.column_route("CC_2").find(store, "FRA", store.units)
    assert [found[u].code for u in store.units.index] == ["FR-01", "FR-2A", None, None]
    assert "which holds FR-01, the code" in found["FRA.1.1_1"].text
    assert found["FRA.8.3_1"].text == "its `CC_2` holds 'FR.VP', which makes no code of ISO 3166-2's shape"
    with pytest.raises(LookupError, match="no column 'CC_9'; they have CC_2, NAME_2"):
        secondlevel.column_route("CC_9").find(store, "FRA", store.units)


def test_a_county_leads_to_a_code_through_its_item():
    counties = _frame({"county-a": (0, 1), "county-b": (1, 1), "county-c": (2, 1), "county-d": (3.2, 1)},
                      wikidata=["Q3083", "Q3336", "", "Q1"])
    reference = _ne(NE, items=("Q3083", "Q3336", "Q90", "Q2"))
    store = _Store(references={"ne": reference}, counties=counties)
    found = secondlevel.reference_route(secondlevel.COUNTY_ITEMS).find(store, "FRA", store.units)
    assert [found[u].code for u in store.units.index] == ["FR-01", "FR-2A", None, None]
    assert found["FRA.1.1_1"].text == (
        f"a join on geometry to Overture {overture.RELEASE}'s county county-a (100.0% of the unit, 100.0% of the "
        f"county, each the other's best match), whose Wikidata item Q3083 is the item of FR-01 in Natural Earth's "
        f"states and provinces")
    assert found["FRA.8.3_1"].text.endswith("county county-c, its match, names no Wikidata item")
    assert found["FRA.9.9_1"].text.startswith("no mutual match of 90%: the unit lies 80.0% in county-d")
    # An item Natural Earth gives no code, or two, leads nowhere.
    store = _Store(references={"ne": _ne(NE, items=("Q3083", "Q3083", "Q90", "Q2"))}, counties=counties)
    found = secondlevel.reference_route(secondlevel.COUNTY_ITEMS).find(store, "FRA", store.units)
    assert found["FRA.1.1_1"].code is None and found["FRA.1.1_1"].text.endswith(
        "names Q3083, to which Natural Earth gives the codes FR-01, FR-2A")
    assert found["FRA.5.1_1"].text.endswith("names Q3336, to which Natural Earth gives no code")


def test_a_code_two_units_take_keys_neither():
    counties = _frame({"county-a": (0, 1), "county-b": (1, 1)}, wikidata=["Q3083", "Q3083"])
    reference = _ne({"FR-01": (0, 1)}, items=("Q3083",))
    store = _Store(cc2=("01", "01", "NA", "NA"), references={"ne": reference}, counties=counties)
    rows, left_out = secondlevel.measure(store, "FRA", "department", _routes("CC_2", secondlevel.COUNTY_ITEMS))
    assert rows == []
    assert "FRA.1.1_1: FR-01 by both routes, as FRA.5.1_1: a code two units take keys neither" in left_out
    assert "FRA.5.1_1: FR-01 by both routes, as FRA.1.1_1: a code two units take keys neither" in left_out


def test_a_measurement_takes_two_independent_routes(capsys):
    secondlevel.check_routes(_routes("CC_2", "ne"))
    secondlevel.check_routes(_routes("gb2", "ne"))
    secondlevel.check_routes(_routes("CC_2", secondlevel.COUNTY_ITEMS))
    for names in (["ne"], ["CC_2"], [], ["CC_2", "ne", "gb2"]):
        with pytest.raises(ValueError, match="takes two routes"):
            secondlevel.check_routes(_routes(*names))
    # Two routes that read their codes from one dataset are one opinion.
    for names, shared in ((["gb", "gb2"], "geoBoundaries"), (["ne", secondlevel.COUNTY_ITEMS], "Natural Earth"),
                          (["ovt", secondlevel.COUNTY_ITEMS], "Overture")):
        with pytest.raises(ValueError, match=f"both read their codes from {shared}"):
            secondlevel.check_routes(_routes(*names))
    with pytest.raises(ValueError, match="'CC_2' is no reference"):
        secondlevel.reference_route("CC_2")
    with pytest.raises(ValueError, match="takes two routes"):
        secondlevel.measure(_Store(references={"ne": _ne(NE)}), "FRA", "department", _routes("ne"))
    # The command line refuses before any dataset is read.
    for argv in (["--column", "CC_2"], ["--reference", "gb2"], ["--reference", "ne", "--reference", "ovt2-ne"],
                 ["--column", "CC_2", "--reference", "nowhere"]):
        with pytest.raises(SystemExit):
            secondlevel.main(["--measure", "FRA", "--category", "department", *argv])
    assert "takes two routes" in capsys.readouterr().err


# --- GeoNames' admin-2 codes, joined by their points ----------------------------------------------------------------

def _entries(*found):
    """GeoNames' admin-2 entries as the reader gives them, from ``(code, geonameid, longitude)``: each point on the
    units' parallel, or none where the dump holds no feature of that id."""
    return [secondlevel.Admin2Entry(code, gid, None if lon is None else (lon, 45.5), f"geonames:{gid} (the dump)")
            for code, gid, lon in found]


def test_an_admin2_entry_codes_the_unit_its_point_lies_in(monkeypatch):
    asked = []
    entries = _entries(("FR.84.01", 11, 0.5), ("FR.94.2A", 12, 1.5), ("FR.11.75", 13, 2.5),
                       ("FR.11.7500000", 14, 3.5), ("FR.99.XX", 15, None), ("FR.99.YY", 16, 9.0))
    monkeypatch.setattr(secondlevel, "geonames_admin2", lambda alpha2: asked.append(alpha2) or entries)
    store = _Store()
    route = secondlevel.reference_route(secondlevel.ADMIN2_POINTS)
    assert (route.name, route.reads) == ("gn2", {"GeoNames"})
    found = route.find(store, "FRA", store.units)
    assert asked == ["FR"]
    # The part of the entry's code after its second dot is the part of the unit's after `FR-`; a code the register
    # has replaced is followed, and a part of no code's shape gives nothing.
    assert [found[u].code for u in store.units.index] == ["FR-01", "FR-2A", "FR-75C", None]
    assert found["FRA.1.1_1"].text == (
        "GeoNames' admin-2 code FR.84.01, whose feature geonames:11 (the dump) has its point (longitude 0.5, "
        "latitude 45.5) inside the unit: 01, the part of the code after `FR-`")
    assert found["FRA.8.3_1"].text.endswith(
        "inside the unit: 75, the part of the code after `FR-` (FR-75, which the register has replaced by FR-75C)")
    assert found["FRA.9.9_1"].text == (
        "GeoNames' admin-2 code FR.11.7500000, whose feature geonames:14 (the dump) has its point (longitude 3.5, "
        "latitude 45.5) inside the unit, makes no code of ISO 3166-2's shape")


def test_a_unit_holding_no_entrys_point_or_two_takes_no_code_from_geonames(monkeypatch):
    entries = _entries(("FR.84.01", 11, 0.25), ("FR.84.38", 12, 0.75), ("FR.11.75", 13, 2.5), ("FR.99.XX", 15, None))
    monkeypatch.setattr(secondlevel, "geonames_admin2", lambda alpha2: entries)
    store = _Store()
    found = secondlevel.reference_route("gn2").find(store, "FRA", store.units)
    assert [found[u].code for u in store.units.index] == [None, None, "FR-75C", None]
    assert found["FRA.1.1_1"].text == "the points of 2 GeoNames admin-2 entries lie in the unit: FR.84.01, FR.84.38"
    assert found["FRA.5.1_1"].text == ("no GeoNames admin-2 entry of FR has its point in the unit (4 entries, 3 with "
                                       "a point in the dump)")


def test_geonames_is_a_route_beside_any_other_dataset_and_never_beside_itself(monkeypatch):
    monkeypatch.setattr(secondlevel, "units", lambda: {})
    monkeypatch.setattr(secondlevel, "geonames_admin2",
                        lambda alpha2: _entries(("FR.84.01", 11, 0.5), ("FR.94.2B", 12, 1.5)))
    store = _Store(references={"ne": _ne(NE)})
    rows, left_out = secondlevel.measure(store, "FRA", "department", _routes("ne", "gn2"))
    assert [(r["code"], r["parent"]) for r in rows] == [("FR-01", "FR-ARA")]
    assert ("each the other's best match); and GeoNames' admin-2 code FR.84.01, whose feature geonames:11 (the dump) "
            "has its point (longitude 0.5, latitude 45.5) inside the unit: 01, the part of the code after `FR-`. The "
            "ISO 3166-2 register holds FR-01.") in rows[0]["#why"]
    assert "FRA.5.1_1: ne gives FR-2A, gn2 gives FR-2B" in left_out
    for other in ("CC_2", "ne", "gb", "gb2", "ovt", secondlevel.COUNTY_ITEMS):
        secondlevel.check_routes(_routes(other, "gn2"))
    with pytest.raises(ValueError, match="gn2 and gn2 both read their codes from GeoNames"):
        secondlevel.check_routes(_routes("gn2", "gn2"))
    with pytest.raises(SystemExit):
        secondlevel.main(["--measure", "FRA", "--category", "department", "--reference", "gn2", "--reference", "gn2"])


def _stored(tmp_path, *bindings):
    """A stored Wikidata answer for France: ``(item, code, geonameid)`` per row, None where the item has none."""
    def asked(http, query):
        assert "wd:Q1 wdt:P31 ?cls" in query and "wd:Q142" in query
        return [{"item": {"value": f"http://www.wikidata.org/entity/{item}"},
                 **({"code": {"value": code}} if code else {}), **({"geonames": {"value": gid}} if gid else {})}
                for item, code, gid in bindings]
    return secondlevel.pull_items("FRA", "Q1", "Q142", "2026-01-02", sparql=asked, dest=tmp_path)


def test_an_item_naming_the_entrys_geonameid_codes_the_unit(monkeypatch, tmp_path):
    entries = _entries(("FR.84.1111", 1111, 0.5), ("FR.94.2222", 2222, 1.5), ("FR.11.3333", 3333, 2.5))
    ids = [str(e.geonameid) for e in entries]
    _stored(tmp_path, ("Q11", "FR-01", ids[0]), ("Q12", None, ids[1]), ("Q13", "FR-75", ids[2]),
            ("Q14", "FR-76", ids[2]), ("Q15", "FR-77", None))
    monkeypatch.setattr(secondlevel, "ITEM_PULLS", tmp_path)
    monkeypatch.setattr(secondlevel, "geonames_admin2", lambda alpha2: entries)
    route = secondlevel.reference_route("gn2-wd")
    assert (route.name, route.reads) == ("gn2-wd", {"GeoNames", "Wikidata"})
    store = _Store()
    found = route.find(store, "FRA", store.units)
    assert {unit: a.code for unit, a in found.items()} == {"FRA.1.1_1": "FR-01", "FRA.5.1_1": None, "FRA.8.3_1": None,
                                                           "FRA.9.9_1": None}
    assert "Wikidata's Q11 names (P1566), the item with the ISO 3166-2 code FR-01 (P300), read 2026-01-02" \
        in found["FRA.1.1_1"].text
    assert "Q12, which has 0 ISO 3166-2 codes" in found["FRA.5.1_1"].text
    assert "named by 2 Wikidata items" in found["FRA.8.3_1"].text
    assert "points of 0 GeoNames admin-2 entries" in found["FRA.9.9_1"].text


def test_an_empty_answer_is_not_stored_and_a_missing_one_is_an_error(tmp_path):
    with pytest.raises(LookupError):
        secondlevel.pull_items("FRA", "Q1", "Q142", "2026-01-02", sparql=lambda http, query: [], dest=tmp_path)
    assert not list(tmp_path.iterdir())
    with pytest.raises(FileNotFoundError, match="--pull-items FRA"):
        secondlevel.item_codes("FRA", tmp_path)


def test_a_provisional_code_that_names_its_unit_is_a_route_the_other_must_agree_with(monkeypatch):
    from src import judgements

    monkeypatch.setattr(judgements, "provisional_units",
                        lambda: {("FRA", "gadm", "FRA.1.1_1"): "FR-01", ("FRA", "gadm", "FRA.5.1_1"): "FR-2B"})
    store = _Store(references={"ne": _ne(NE)})
    rows, left_out = secondlevel.measure(store, "FRA", "department", _routes("ruled", "ne"))
    assert [r["code"] for r in rows] == ["FR-01"]
    assert "the provisional code `code_keys.tsv` gives the unit, FR-01" in rows[0]["#why"]
    assert "FRA.5.1_1: ruled gives FR-2B, ne gives FR-2A" in left_out
    monkeypatch.setattr(judgements, "provisional_units", lambda: {("FRA", "gadm", "FRA.0.0_1"): "FR-01"})
    with pytest.raises(LookupError, match="FRA.0.0_1"):
        secondlevel.measure(store, "FRA", "department", _routes("ruled", "ne"))


def test_a_provisional_row_names_its_unit_whole_or_not_at_all(tmp_path):
    from src import judgements

    head = "kind\tcode\tkey\tdataset\tcountry\tcodes\t#why\n"
    table = tmp_path / "code_keys.tsv"
    table.write_text(head + "provisional\tNO-31\t-\t-\t-\t-\tx\nprovisional\tBA-01\tBIH.2.8_1\tgadm\tBIH\t-\tx\n",
                     encoding="utf-8")
    assert judgements.provisional_units(tmp_path) == {("BIH", "gadm", "BIH.2.8_1"): "BA-01"}
    table.write_text(head + "provisional\tBA-01\tBIH.2.8_1\t-\tBIH\t-\tx\nprovisional\tBA-02\tU\tgadm\tBIH\t-\tx\n"
                     "provisional\tBA-03\tU\tgadm\tBIH\t-\tx\n", encoding="utf-8")
    with pytest.raises(judgements.JudgementTableError) as caught:
        judgements.provisional_units(tmp_path)
    assert "BA-01 names a unit by part" in str(caught.value) and "BA-03 or its unit U is named twice" in str(caught.value)


def test_the_admin2_entries_are_read_from_the_dump_on_disk_and_a_missing_file_is_an_error(tmp_path):
    def feature(gid, lat, lon):
        return "\t".join([str(gid), "name", "name", "", str(lat), str(lon), "A", "ADM2", "ES", "", "51", "AL", "", "",
                          "0", "", "1", "Europe/Madrid", "2020-01-01"])

    (tmp_path / secondlevel.GEONAMES_ADMIN2_FILE).write_text(
        "ES.51.AL\tAlmeria\tAlmeria\t2521883\nES.29.M\tMadrid\tMadrid\t6355233\nES.99.ZZ\tNowhere\tNowhere\t999\n"
        "ES.51\tAndalusia\tAndalusia\t2593109\nFR.11.75\tParis\tParis\t2968815\n", encoding="utf-8")
    (tmp_path / secondlevel.GEONAMES_FEATURE_FILE).write_text(
        "\n".join([feature(2521883, 37.16667, -2.33333), feature(2968815, 48.8534, 2.3486),
                   feature(6355233, 40.42526, -3.69063)]) + "\n", encoding="utf-8")
    (tmp_path / "inbox_index.tsv").write_text(
        "file\tbytes\tsha256\turl\tdownloaded\n"
        f"allCountries.zip\t1\t{'ab' * 32}\t-\tdownloaded by hand 2026-10-18\n"
        f"alternateNamesV2.zip\t1\t{'cd' * 32}\t-\tdownloaded by hand 2026-10-18\n", encoding="utf-8")
    entries = secondlevel.geonames_admin2("ES", tmp_path, tmp_path / "inbox")
    # The country's entries of three parts only, sorted by code; an entry with no feature in the dump has no point.
    assert [(e.code, e.geonameid, e.point) for e in entries] == [
        ("ES.29.M", 6355233, (-3.69063, 40.42526)), ("ES.51.AL", 2521883, (-2.33333, 37.16667)),
        ("ES.99.ZZ", 999, None)]
    assert entries[1].cite == "geonames:2521883 (GeoNames dump 2026-10-18, allCountries.zip sha256:abababababababab)"
    with pytest.raises(LookupError, match="lists no admin-2 code for XX"):
        secondlevel.geonames_admin2("XX", tmp_path, tmp_path / "inbox")
    # The dump is never fetched and never defaulted: a file not on disk stops the measurement.
    (tmp_path / secondlevel.GEONAMES_FEATURE_FILE).unlink()
    with pytest.raises(FileNotFoundError, match="allCountries.txt"):
        secondlevel.geonames_admin2("ES", tmp_path, tmp_path / "inbox")
    with pytest.raises(FileNotFoundError, match="admin2Codes.txt"):
        secondlevel.geonames_admin2("ES", tmp_path / "nowhere", tmp_path / "inbox")


# --- a unit that is its first-level card under another code -----------------------------------------------------------

def test_a_unit_that_is_a_first_level_card_under_another_code_is_a_gap_and_no_unit(monkeypatch):
    # The first unit is the whole ground of the card FR-ARA and its only unit; both routes code it FR-01.
    monkeypatch.setattr(secondlevel, "units", lambda: {})
    store = _Store(references={"ne": _ne(NE)}, cards=ONE_UNIT_CARD)
    rows, gaps, left_out = secondlevel.measure_tier(store, "FRA", "department", _routes("CC_2", "ne"))
    assert [r["code"] for r in rows] == ["FR-2A"]
    assert ("FRA.1.1_1: the first-level card FR-ARA under another code, no unit of the tier: the unit lies 100.0% in "
            "the card and holds 100.0% of it, the only unit lying in it; FR-01 by both routes") in left_out
    (gap,) = gaps
    assert [gap[c] for c in secondlevel.GAP_COLUMNS] == ["FRA", "FR-ARA", "gadm", "2", "FRA.1.1_1", "0.5", "45.5"]
    assert gap["#why"].startswith(
        "GADM 4.1 level 2 unit FRA.1.1_1 is the first-level card FR-ARA under another code, by its ground: the unit "
        "lies 100.0% in the card and holds 100.0% of it, and no other unit of the dataset lies 90% in the card. The "
        "two routes that agree give the unit the code FR-01, not the card's: GADM's own `CC_2`, which holds 01,")
    assert "(ruled 2026-12-08 by Jens Nordmark (@nordmarj): ground no second-level unit holds is a grey gap)" \
        in gap["#why"]
    assert gap["#why"].endswith("gets no line (ruled 2026-12-09 by Jens Nordmark (@nordmarj)).")
    # The two tables as measured fit each other: the card is no unit's parent, its unit no unit of the tier.
    tier = secondlevel.parse(secondlevel.render_rows(rows))
    assert set(secondlevel.parse_gaps(secondlevel.render_gap_rows(gaps), tier=tier)) == {"FR-ARA"}
    # Its ground decides, whatever the routes say of the unit's own code.
    store = _Store(cc2=("NA", "2A", "75", "NA"), references={"ne": _ne(NE)}, cards=ONE_UNIT_CARD)
    rows, gaps, left_out = secondlevel.measure_tier(store, "FRA", "department", _routes("CC_2", "ne"))
    assert [r["code"] for r in rows] == ["FR-2A"] and [g["card"] for g in gaps] == ["FR-ARA"]
    assert ("The two routes give the unit no one code: CC_2 gives nothing (its `CC_2` is empty), ne gives FR-01. "
            "A unit that is a first-level card is no unit of the second level") in gaps[0]["#why"]
    assert any(line.startswith("FRA.1.1_1: the first-level card FR-ARA under another code") and
               line.endswith("the only unit lying in it; CC_2 gives nothing (its `CC_2` is empty), ne gives FR-01")
               for line in left_out)


def test_a_unit_holding_less_of_its_card_or_sharing_it_or_held_by_the_table_stays_a_unit(monkeypatch):
    monkeypatch.setattr(secondlevel, "units", lambda: {})
    # The card is a fifth wider than the unit: the unit holds 83.3% of it, under the share.
    store = _Store(references={"ne": _ne(NE)}, cards={"FR-ARA": (0, 1.2), "FR-20R": (1.2, 2.8)})
    rows, gaps, _ = secondlevel.measure_tier(store, "FRA", "department", _routes("CC_2", "ne"))
    assert [(r["code"], r["parent"]) for r in rows] == [("FR-01", "FR-ARA")] and gaps == []

    # The unit holds 95.2% of the card, and a second unit lies in the card's last strip: the card has two units.
    class Strip(_Store):
        def __init__(self, **given):
            super().__init__(**given)
            self.units = _frame({"FRA.1.1_1": (0, 1), "FRA.1.2_1": (1, 0.05), "FRA.5.1_1": (1.05, 1),
                                 "FRA.8.3_1": (2.05, 1)},
                                CC_2=["01", "NA", "NA", "NA"], NAME_2=["Ain", "Strip", "Corse-du-Sud", "Paris"])

    store = Strip(references={"ne": _ne({"FR-01": (0, 1)})}, cards={"FR-ARA": (0, 1.05), "FR-20R": (1.05, 3)})
    rows, gaps, left_out = secondlevel.measure_tier(store, "FRA", "department", _routes("CC_2", "ne"))
    assert [(r["code"], r["unit"], r["parent"]) for r in rows] == [("FR-01", "FRA.1.1_1", "FR-ARA")] and gaps == []
    assert not any("under another code" in line for line in left_out)
    # The units' table is a record too: a unit it holds as a unit of the tier stays one, though it is a card's whole
    # ground.
    held = secondlevel.Unit("FR-01", "FRA", "gadm", 2, "FRA.1.1_1", "FR-ARA", "department", (0.5, 45.5))
    monkeypatch.setattr(secondlevel, "units", lambda: {"FR-01": held})
    store = _Store(references={"ne": _ne(NE)}, cards=ONE_UNIT_CARD, first=("FR-ARA", "FR-20R", "FR-01"))
    rows, gaps, _ = secondlevel.measure_tier(store, "FRA", "department", _routes("CC_2", "ne"))
    assert [r["code"] for r in rows] == ["FR-01", "FR-2A"] and gaps == []


# --- the gaps' table as the record ------------------------------------------------------------------------------------

def _listed(card="FR-ARA", unit="FRA.1.1_1"):
    return {card: secondlevel.Gap("FRA", card, "gadm", 2, unit, (0.5, 45.5))}


def test_a_listed_gap_the_measurement_does_not_give_stands_and_its_unit_is_no_unit(monkeypatch):
    monkeypatch.setattr(secondlevel, "units", lambda: {})
    # The card is drawn half again as wide as the unit, which holds two thirds of it: under the measurement's share.
    cards = {"FR-ARA": (-0.5, 1.5), "FR-20R": (1, 3)}
    store = _Store(references={"ne": _ne(NE)}, cards=cards)
    routes = _routes("CC_2", "ne")
    # Unlisted, the unit is a unit of the tier in that card.
    rows, gaps, _ = secondlevel.measure_tier(store, "FRA", "department", routes)
    assert [r["code"] for r in rows] == ["FR-01", "FR-2A"] and gaps == []
    # Listed, it is the card on the table's word: no row of the tier, and no gap row measured over the listed one.
    rows, gaps, left_out = secondlevel.measure_tier(store, "FRA", "department", routes, _listed())
    assert [r["code"] for r in rows] == ["FR-2A"] and gaps == []
    assert ("FRA.1.1_1: the first-level card FR-ARA by its row in second_level_gaps.tsv, no unit of the tier; this "
            "measurement does not give the row (the unit lies 100.0% in the card and holds 66.7% of it; CC_2 gives "
            "FR-01, ne gives FR-01)") in left_out
    # A row of another country, dataset or unit decides nothing here.
    other = {"BE-BRU": secondlevel.Gap("BEL", "BE-BRU", "gadm", 2, "FRA.1.1_1", (0.5, 45.5))}
    assert [r["code"] for r in secondlevel.measure_tier(store, "FRA", "department", routes, other)[0]] == \
        ["FR-01", "FR-2A"]


def test_a_listed_gap_the_measurement_gives_is_measured_as_before(monkeypatch):
    monkeypatch.setattr(secondlevel, "units", lambda: {})
    store = _Store(cc2=("ARA", "2A", "75", "NA"), references={"ne": _ne(CARD_REFERENCE)}, cards=ONE_UNIT_CARD)
    routes = _routes("CC_2", "ne")
    assert secondlevel.measure_tier(store, "FRA", "department", routes, _listed()) == \
        secondlevel.measure_tier(store, "FRA", "department", routes)
    store = _Store(references={"ne": _ne(NE)}, cards=ONE_UNIT_CARD)
    assert secondlevel.measure_tier(store, "FRA", "department", routes, _listed()) == \
        secondlevel.measure_tier(store, "FRA", "department", routes)


def test_a_measurement_reads_the_gaps_table_and_leaves_a_persons_row_as_it_is(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(secondlevel, "units", lambda: {})
    store = _Store(references={"ne": _ne(NE)}, cards={"FR-ARA": (-0.5, 1.5), "FR-20R": (1, 3)})
    monkeypatch.setattr(boundaries.BoundaryStore, "from_config", classmethod(lambda cls, cfg: store))
    units_path, gaps_path = tmp_path / secondlevel.TABLE, tmp_path / secondlevel.GAPS_TABLE
    monkeypatch.setattr(secondlevel, "table_path", lambda notes_dir=None: units_path)
    monkeypatch.setattr(secondlevel, "gaps_table_path", lambda notes_dir=None: gaps_path)
    person = ("country\tcard\tdataset\tlevel\tunit\tlon\tlat\t#why\n"
              "FRA\tFR-ARA\tgadm\t2\tFRA.1.1_1\t0.5\t45.5\tthe unit is the card, by hand\n").encode()
    gaps_path.write_bytes(person)
    argv = ["--measure", "FRA", "--category", "department", "--column", "CC_2", "--reference", "ne"]
    assert secondlevel.main(argv) == 0
    out = capsys.readouterr().out
    assert "left out: FRA.1.1_1: the first-level card FR-ARA by its row in second_level_gaps.tsv" in out
    assert "1 new row(s), 0 already in second_level_units.tsv (dry run" in out
    assert "0 new gap row(s), 0 already in second_level_gaps.tsv (dry run" in out
    assert "1 gap row(s) of second_level_gaps.tsv the measurement does not give, left as they are: FR-ARA" in out
    assert not units_path.exists()
    # Applied: the tier takes the other unit, checked against the person's row, which is not written again.
    assert secondlevel.main([*argv, "--apply"]) == 0
    assert set(secondlevel.load(units_path)) == {"FR-2A"} and gaps_path.read_bytes() == person
    assert set(secondlevel.load_gaps(gaps_path, secondlevel.load(units_path))) == {"FR-ARA"}


# --- the datasets themselves ------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def store():
    from src.config import RunConfig

    config = Path(__file__).resolve().parent.parent / "config.toml"
    return boundaries.BoundaryStore.from_config(RunConfig.load(config), allow_download=False)


@pytest.mark.skipif(not (GADM_BEL.exists() and GB2_BEL.exists() and NE_ADMIN1.exists()),
                    reason="GADM's Belgium, geoBoundaries' BEL ADM2 or Natural Earth's admin-1 not downloaded")
def test_belgium_measured_by_two_routes_is_the_ten_rows_the_table_holds(store):
    held = sorted((u for u in secondlevel.load().values() if u.country == "BEL"), key=lambda u: u.code)
    rows, gaps, left_out = secondlevel.measure_tier(store, "BEL", "province", _routes("gb2", "ne"))
    assert left_out == ["BEL.1.1_1: BE-BRU, a first-level card, no unit of the tier"]
    # The Brussels-Capital Region, which GADM holds as a unit of its own and no province lies in, is the tier's one
    # gap that is a first-level card: the row `second_level_gaps.tsv` holds, its point deep inside the unit.
    (gap,) = gaps
    listed = secondlevel.load_gaps()["BE-BRU"]
    assert secondlevel.Gap(gap["country"], gap["card"], gap["dataset"], int(gap["level"]), gap["unit"],
                           (float(gap["lon"]), float(gap["lat"]))) == listed
    assert listed.unit == "BEL.1.1_1" and store.adm2("BEL").loc[listed.unit].geometry.covers(Point(*listed.point))
    measured = [secondlevel.Unit(r["code"], r["country"], r["dataset"], int(r["level"]), r["unit"], r["parent"],
                                 r["category"], (float(r["lon"]), float(r["lat"]))) for r in rows]
    assert measured == held and len(held) == 10
    for row in rows:
        assert f"a join on geometry to {row['code']} of geoBoundaries' ADM2 (" in row["#why"]
        assert f"a join on geometry to {row['code']} of Natural Earth's states and provinces (" in row["#why"]


@pytest.mark.skipif(not (GADM_FRA.exists() and NE_ADMIN1.exists()),
                    reason="GADM's France or Natural Earth's admin-1 not downloaded")
def test_frances_departments_are_coded_by_gadms_column_and_natural_earth(store):
    units = store.adm2("FRA")
    assert len(units) == 96
    by_column = secondlevel.column_route("CC_2").find(store, "FRA", units)
    # Every department has its number, Corsica's two with their letters; the code is the number after `FR-`.
    assert {u: a.code for u, a in by_column.items()} == \
        {u: iso3166_2.current(f"FR-{cc}") for u, cc in zip(units.index, units["CC_2"])}
    assert len({a.code for a in by_column.values()}) == 96
    assert (by_column["FRA.5.1_1"].code, by_column["FRA.5.2_1"].code) == ("FR-2A", "FR-2B")
    rows, left_out = secondlevel.measure(store, "FRA", "department", _routes("CC_2", "ne"))
    assert len(rows) + len(left_out) == 96 and len(rows) >= 90
    first = {"FR-20R", "FR-ARA", "FR-BFC", "FR-BRE", "FR-CVL", "FR-GES", "FR-HDF", "FR-IDF", "FR-NAQ", "FR-NOR",
             "FR-OCC", "FR-PAC", "FR-PDL"}
    assert {r["parent"] for r in rows} == first
    for row in rows:
        assert row["code"] == by_column[row["unit"]].code and iso3166_2.holds(row["code"])
        assert units.loc[row["unit"]].geometry.covers(Point(float(row["lon"]), float(row["lat"])))
    corsica = {r["code"]: (r["unit"], r["parent"]) for r in rows if r["parent"] == "FR-20R"}
    assert corsica == {"FR-2A": ("FRA.5.1_1", "FR-20R"), "FR-2B": ("FRA.5.2_1", "FR-20R")}
    assert set(secondlevel.parse(secondlevel.render_rows(rows))) == {r["code"] for r in rows}
    # No unit is left out because the two routes name different codes: each line says a route gave nothing.
    assert all("gives nothing" in line or "register does not hold" in line for line in left_out)


@pytest.mark.skipif(not (GADM_FRA.exists() and NE_ADMIN1.exists() and COUNTIES.exists()
                         and any(COUNTIES.glob("*.parquet"))),
                    reason="GADM's France, Natural Earth's admin-1 or Overture's divisions not on disk")
def test_frances_counties_lead_to_the_codes_gadms_column_holds(store):
    counties = store.admin2_ovt("FRA")
    assert counties.index.is_unique and (counties["wikidata"] != "").all()
    units = store.adm2("FRA")
    by_column = secondlevel.column_route("CC_2").find(store, "FRA", units)
    by_item = secondlevel.reference_route(secondlevel.COUNTY_ITEMS).find(store, "FRA", units)
    coded = {u: a.code for u, a in by_item.items() if a.code}
    assert len(coded) >= 90
    assert all(by_column[u].code == code for u, code in coded.items())
    # The departments of the Paris suburbs are too small for Natural Earth's lines and not for Overture's.
    assert coded["FRA.8.2_1"] == "FR-92"


@pytest.mark.skipif(not (GADM_ESP.exists() and NE_ADMIN1.exists() and COUNTIES.exists()
                         and any(COUNTIES.glob("*.parquet"))
                         and all((GEONAMES / name).exists() for name in (secondlevel.GEONAMES_ADMIN2_FILE,
                                                                         secondlevel.GEONAMES_FEATURE_FILE))),
                    reason="GADM's Spain, Natural Earth's admin-1, Overture's divisions or GeoNames' dump not on disk")
def test_spains_provinces_are_coded_by_natural_earth_and_geonames_and_seven_are_their_communities(store):
    rows, gaps, left_out = secondlevel.measure_tier(store, "ESP", "province", _routes("ne", "gn2"))
    # GADM's column holds the provinces' numbers, not their codes: the two routes that agree are the two references.
    by_number = secondlevel.column_route("CC_2").find(store, "ESP", store.adm2("ESP"))
    assert not {a.code for a in by_number.values()} & {r["code"] for r in rows}
    assert len(rows) == 43 and len({r["unit"] for r in rows}) == 43
    held: dict = {}
    for row in rows:
        held[row["parent"]] = held.get(row["parent"], 0) + 1
        assert iso3166_2.holds(row["code"])
        assert f"a join on geometry to {row['code']} of Natural Earth's states and provinces (" in row["#why"]
        assert f": {row['code'][3:]}, the part of the code after `ES-`. The ISO 3166-2 register" in row["#why"]
    assert held == {"ES-AN": 8, "ES-AR": 3, "ES-CL": 9, "ES-CM": 5, "ES-CN": 2, "ES-CT": 4, "ES-EX": 2, "ES-GA": 4,
                    "ES-PV": 3, "ES-VC": 3}
    # The seven communities of one province: GADM's unit is the community's card under the province's code.
    assert {g["card"]: g["unit"] for g in gaps} == {
        "ES-AS": "ESP.17.1_1", "ES-CB": "ESP.3.1_1", "ES-IB": "ESP.13.1_1", "ES-MC": "ESP.18.1_1",
        "ES-MD": "ESP.8.1_1", "ES-NC": "ESP.9.1_1", "ES-RI": "ESP.15.1_1"}
    units, cards = store.adm2("ESP"), store.subdivision_frame("ESP")
    for gap in gaps:
        point = Point(float(gap["lon"]), float(gap["lat"]))
        assert units.loc[gap["unit"]].geometry.covers(point) and cards.loc[gap["card"]].geometry.covers(point)
        assert "under another code, by its ground" in gap["#why"]
    # The measured tables fit each other, and every unit is a row, a gap or one of the two it could not place:
    # Ceuta and Melilla, which Natural Earth's outline is too coarse to code.
    tier = secondlevel.parse(secondlevel.render_rows(rows))
    assert len(secondlevel.parse_gaps(secondlevel.render_gap_rows(gaps), tier=tier)) == 7
    assert len(left_out) == 9
    assert sorted(line.split(":")[0] for line in left_out if "ne gives nothing" in line) == ["ESP.7.1_1", "ESP.7.2_1"]
