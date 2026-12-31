"""A second level drawn from Overture's counties (`src/secondlevel.py`, dataset `ovt`), on a drawn country: its reader,
its routes to a code, several pairs of routes, a tier of several kinds, its key and its record. What GADM's tiers pin is
in `test_second_level.py`, `test_second_level_borders.py` and `test_second_level_codes.py`; Italy's rows are in
`test_second_level_italy.py`."""

import json
from types import SimpleNamespace

import geopandas as gpd
import pytest
from shapely.geometry import Polygon, box

from src import boundaries, datastamp, engine, iso3166_2, judgements, overture, secondlevel
from src.codes import Level, RegionCode

HEADER = "code\tcountry\tdataset\tlevel\tunit\tparent\tcategory\tlon\tlat\t#why"
A, B, C, D = (f"{letter * 8}-0000-4000-8000-{letter * 12}" for letter in "abcd")
GOOD = f"IT-RN\tITA\tovt\t2\t{A}\tIT-45\tprovince\t12.5\t43.9\tcoded by two routes that agree"


@pytest.fixture(autouse=True)
def _no_rows(monkeypatch):
    """No row of the tables: the country is drawn here."""
    monkeypatch.setattr(secondlevel, "units", lambda: {})
    monkeypatch.setattr(secondlevel, "gaps", lambda: {})
    monkeypatch.setattr(judgements, "provisional_units", lambda notes=None: {})
    monkeypatch.setattr(judgements, "ruled_units", lambda notes=None: {})


def _code(value, country="ITA"):
    return RegionCode(value=value, level=Level.ADM1, country=country)


def _frame(boxes: dict, **columns) -> gpd.GeoDataFrame:
    """Unit squares of one degree, ``{index: (west, width)}``, on the 45th parallel."""
    return gpd.GeoDataFrame(columns, index=list(boxes), crs="EPSG:4326",
                            geometry=[box(west, 45, west + width, 46) for west, width in boxes.values()])


# --- the table and the reader -----------------------------------------------------------------------------------------

def test_a_row_drawn_from_overture_parses_and_has_one_level():
    (unit,) = secondlevel.parse(f"{HEADER}\n{GOOD}\n").values()
    assert unit == secondlevel.Unit("IT-RN", "ITA", "ovt", 2, A, "IT-45", "province", (12.5, 43.9))
    with pytest.raises(secondlevel.SecondLevelTableError, match="no level 3"):
        secondlevel.parse(HEADER + "\n" + GOOD.replace("\t2\t", "\t3\t") + "\n")


def test_each_dataset_and_level_has_one_reader():
    store = SimpleNamespace(adm1=lambda c: ("adm1", c), adm2=lambda c: ("adm2", c), adm3=lambda c: ("adm3", c),
                            admin2_ovt=lambda c: ("ovt", c))
    assert secondlevel.dataset_frame(store, "LKA", "gadm", 1) == ("adm1", "LKA")
    assert secondlevel.dataset_frame(store, "BEL", "gadm", 2) == ("adm2", "BEL")
    assert secondlevel.dataset_frame(store, "BEL", "gadm", 3) == ("adm3", "BEL")
    assert secondlevel.dataset_frame(store, "ITA", "ovt", 2) == ("ovt", "ITA")
    with pytest.raises(LookupError, match="drawn from gb level 2, which has no reader"):
        secondlevel.dataset_frame(store, "ITA", "gb", 2)
    assert secondlevel.DATASETS == {"gadm": (1, 2, 3), "ovt": (2,), "cod": (2,)}
    assert all(hasattr(boundaries.BoundaryStore, reader) for reader in secondlevel.READERS.values())


def test_an_outline_that_crosses_itself_is_measured_whole():
    # A bow tie: two triangles, half the square together, though the ring's signed area is nothing.
    tie = Polygon([(0, 45), (1, 46), (1, 45), (0, 46)])
    assert not tie.is_valid
    left = gpd.GeoDataFrame(index=["tie"], geometry=[tie], crs="EPSG:4326")
    ((share, whole),) = secondlevel._shares(left, _frame({"square": (0, 1)})).values()
    assert share == pytest.approx(1.0, abs=1e-6) and whole == pytest.approx(0.5, abs=0.01)


# --- a tier of counties, measured -------------------------------------------------------------------------------------

class _Store:
    """What `secondlevel.measure_tier` asks of a store: an Italy of four counties in two regions, and Natural Earth."""

    def __init__(self, ne=None, items=("Q1", "Q2", "Q3", "Q4"), ne_items=("", "", "", ""), cards=None):
        self.counties = _frame({A: (0, 1), B: (1, 1), C: (2, 1), D: (3, 1)}, division=[A, B, C, D],
                               wikidata=list(items))
        # Natural Earth draws the second and the third too wide or too far off for a mutual match.
        self.ne = _frame(ne or {"IT-RN": (0, 1), "IT-VE": (1, 1.4), "IT-GO": (2.4, 0.6), "IT-PU": (3, 1)},
                         wikidataid=list(ne_items))
        self.cards = cards or {"IT-45": (-1, 3), "IT-57": (2, 3)}

    def adm2(self, iso3):
        pytest.fail("a tier of Overture's counties reads no GADM unit")

    def admin2_ovt(self, iso3):
        return self.counties

    def admin1_ne(self, iso3):
        return self.ne

    def _iso_readers(self):
        return {"ne": lambda iso3: self.ne}

    def subdivision_source(self, iso3):
        return "ovt"

    def adm1_codes(self, iso3, source):
        return [_code(value) for value in self.cards]

    def subdivision_frame(self, iso3):
        return _frame(self.cards)


def _points(codes: dict) -> secondlevel.Route:
    """A route that gives each unit a code outright, as GeoNames' points do."""
    return secondlevel.Route("gn2", frozenset({"GeoNames"}), lambda store, iso3, units: {
        u: secondlevel.Answer(codes.get(u), f"an entry's point, {codes[u]}" if u in codes
                              else "no point lies in the unit") for u in units.index})


def _measure(store, routes, **kwargs):
    return secondlevel.measure_tier(store, "ITA", "province", routes, dataset="ovt", **kwargs)


def test_two_routes_that_agree_give_a_county_a_row_naming_its_division():
    ne = secondlevel.reference_route("ne", "ovt")
    rows, gaps, left_out = _measure(_Store(), [_points({A: "IT-RN", D: "IT-PU"}), ne])
    assert [[r[c] for c in secondlevel.COLUMNS[:7]] for r in rows] == [
        ["IT-PU", "ITA", "ovt", "2", D, "IT-57", "province"], ["IT-RN", "ITA", "ovt", "2", A, "IT-45", "province"]]
    why = rows[1]["#why"]
    assert why.startswith(f"Overture county {A} (release {overture.RELEASE}), coded IT-RN by two routes that agree: ")
    assert "GADM" not in why and "The ISO 3166-2 register holds IT-RN." in why
    assert set(secondlevel.parse(secondlevel.render_rows(rows))) == {"IT-PU", "IT-RN"} and gaps == []
    assert len(left_out) == 2
    assert left_out[0].startswith(f"{B}: gn2 gives nothing (no point lies in the unit), ne gives")


def test_a_county_takes_the_code_of_the_first_pair_that_agrees():
    ne = secondlevel.reference_route("ne", "ovt")
    item = secondlevel.Route("item", frozenset({"Wikidata"}), lambda store, iso3, units: {
        u: secondlevel.Answer({A: "IT-RN", B: "IT-VE", D: "IT-AN"}.get(u), "its item") for u in units.index})
    gn2, asked = _points({A: "IT-RN", B: "IT-VE", D: "IT-PU"}), []
    counted = secondlevel.Route(gn2.name, gn2.reads, lambda *args: asked.append(1) or gn2.find(*args))
    rows, _, left_out = _measure(_Store(), [[counted, ne], [counted, item]])
    assert [r["code"] for r in rows] == ["IT-PU", "IT-RN", "IT-VE"] and asked == [1]       # each route asked once
    why = {r["code"]: r["#why"] for r in rows}
    assert "a join on geometry to IT-RN" in why["IT-RN"]
    assert "coded IT-VE by two routes that agree: an entry's point, IT-VE; and its item." in why["IT-VE"]
    assert len(left_out) == 1 and left_out[0].startswith(C) and left_out[0].count("gives nothing") == 3
    # Every pair is held to what one pair is.
    with pytest.raises(ValueError, match="takes two routes"):
        _measure(_Store(), [[gn2, ne], [gn2]])


def test_pairs_that_agree_on_different_codes_give_none():
    def fixed(name, code):
        return secondlevel.Route(name, frozenset({name}), lambda store, iso3, units: {
            u: secondlevel.Answer(code if u == A else None, name) for u in units.index})

    rows, _, left_out = _measure(_Store(), [[fixed("p", "IT-RN"), fixed("q", "IT-RN")],
                                            [fixed("r", "IT-VE"), fixed("s", "IT-VE")]])
    assert rows == [] and f"{A}: p gives IT-RN, q gives IT-RN, r gives IT-VE, s gives IT-VE" in left_out


def test_a_persons_code_for_a_county_is_a_route_and_is_never_outvoted(monkeypatch):
    monkeypatch.setattr(judgements, "ruled_units", lambda notes=None: {
        ("ITA", "ovt", C): "IT-GO", ("ITA", "ovt", A): "IT-VE", ("FRA", "gadm", "FRA.1.1_1"): "FR-01"})
    ne, ruled = secondlevel.reference_route("ne", "ovt"), secondlevel.reference_route("ruled", "ovt")
    gn2 = _points({A: "IT-RN", C: "IT-GO", D: "IT-PU"})
    rows, _, left_out = _measure(_Store(), [[gn2, ne], [ruled, gn2]])
    assert [r["code"] for r in rows] == ["IT-GO", "IT-PU"]
    assert "the register's code that a person's row of `code_keys.tsv` gives the unit, IT-GO" in rows[0]["#why"]
    # gn2 and ne agree on the first county, and the person's row says otherwise: no code.
    assert f"{A}: gn2 gives IT-RN, ne gives IT-RN, ruled gives IT-VE" in left_out
    # A row of another dataset's unit is none of a tier GADM draws.
    assert secondlevel.reference_route("ruled").find(None, "ITA", _Store().counties)[C].code is None
    monkeypatch.setattr(judgements, "ruled_units", lambda notes=None: {("ITA", "ovt", "gone"): "IT-GO"})
    with pytest.raises(LookupError, match="the dataset does not have: gone"):
        ruled.find(None, "ITA", _Store().counties)


def test_a_provisional_code_the_register_holds_for_another_unit_is_said_to_be_provisional(monkeypatch):
    monkeypatch.setattr(judgements, "provisional_units", lambda notes=None: {("ITA", "ovt", A): "IT-SU"})
    monkeypatch.setitem(iso3166_2.PROVISIONAL, "IT-SU", "by a ruling")
    assert iso3166_2.holds("IT-SU")
    (row,), _, _ = _measure(_Store(), [secondlevel.reference_route("ruled", "ovt"), _points({A: "IT-SU"})])
    assert "IT-SU is a provisional code for the unit: the ISO 3166-2 register holds it for another" in row["#why"]
    assert "register holds IT-SU." not in row["#why"]


def test_a_tier_of_several_kinds_takes_each_units_own_term():
    routes = [_points({A: "IT-RN", D: "IT-PU"}), secondlevel.reference_route("ne", "ovt")]
    rows, _, left_out = _measure(_Store(), routes,
                                 categories={"IT-RN": "metropolitan city", "IT-TN": "autonomous province"})
    assert {r["code"]: r["category"] for r in rows} == {"IT-PU": "province", "IT-RN": "metropolitan city"}
    why = {r["code"]: r["#why"] for r in rows}
    assert "Its category is province, the tier's term." in why["IT-PU"]
    assert ("Its category is metropolitan city, the term of the unit's own kind, not the tier's province."
            in why["IT-RN"])
    assert "IT-TN: a category of its own, and no unit of this measurement has the code" in left_out


def test_a_county_that_is_a_first_level_card_is_a_gap_of_the_countys_dataset():
    store = _Store(ne={"IT-23": (0, 1), "IT-VE": (1, 1), "IT-GO": (2, 1), "IT-PU": (3, 1)},
                   cards={"IT-23": (0, 1), "IT-57": (1, 4)})
    codes = _points({A: "IT-23", B: "IT-VE", C: "IT-GO", D: "IT-PU"})
    rows, (gap,), _ = _measure(store, [codes, secondlevel.reference_route("ne", "ovt")])
    assert [gap[c] for c in secondlevel.GAP_COLUMNS[:5]] == ["ITA", "IT-23", "ovt", "2", A] and len(rows) == 3
    assert gap["#why"].startswith(f"Overture county {A} (release {overture.RELEASE}) is the first-level card IT-23")


# --- a county's own item ----------------------------------------------------------------------------------------------

def test_a_county_is_coded_by_its_own_item_with_no_join():
    store = _Store(items=("Q1", "Q2", "", "Q4"), ne_items=("Q1", "Q9", "Q3", "Q8"))
    found = secondlevel.reference_route(secondlevel.COUNTY_ITEMS, "ovt").find(store, "ITA", store.counties)
    assert found[A] == secondlevel.Answer("IT-RN", "its own division's Wikidata item Q1, which is the item of IT-RN in "
                                                   "Natural Earth's states and provinces")
    assert found[B] == secondlevel.Answer(None, "its own division names Q2, to which Natural Earth gives no code")
    assert found[C] == secondlevel.Answer(None, "its division names no Wikidata item")


def _answer(path, asked, items, codes):
    """A stored answer of Wikidata to "which ISO 3166-2 codes have these items", as `planned --pull-codes` keeps it."""
    path.write_text(json.dumps({
        "asked": asked, "query": "VALUES ?item { " + " ".join(f"wd:{q}" for q in items) + " }",
        "bindings": [{"item": {"value": f"http://www.wikidata.org/entity/{q}"}, "code": {"value": code}}
                     for q, code in codes]}), encoding="utf-8")


def test_an_items_own_code_is_read_from_the_newest_answer_that_asked_it(monkeypatch, tmp_path):
    from src import planned

    _answer(tmp_path / "codes-2026-12-10-001.json", "2026-12-10", ["Q1", "Q2"], [("Q1", "IT-XX"), ("Q2", "IT-VE")])
    _answer(tmp_path / "codes-2026-12-11-001.json", "2026-12-11", ["Q1", "Q3"], [("Q1", "IT-RN")])
    assert secondlevel.stored_item_codes(tmp_path) == {
        "Q1": (("IT-RN",), "2026-12-11"), "Q2": (("IT-VE",), "2026-12-10"), "Q3": ((), "2026-12-11")}
    monkeypatch.setattr(planned, "PULLS", tmp_path)
    store = _Store()
    route = secondlevel.reference_route(secondlevel.COUNTY_ITEM_CODES, "ovt")
    found = route.find(store, "ITA", store.counties)
    assert [found[u].code for u in (A, B, C, D)] == ["IT-RN", "IT-VE", None, None]
    assert found[A].text == ("its own division's Wikidata item Q1, which has the ISO 3166-2 code IT-RN (P300), read "
                             "2026-12-11")
    # Asked and given none is one thing, never asked another.
    assert found[C].text == "its own division names Q3, which has 0 ISO 3166-2 codes (P300), read 2026-12-11"
    assert found[D].text == "its own division names Q4, whose code no stored answer of Wikidata asked for"
    # It reads neither Natural Earth nor GeoNames, and is no second opinion on Overture's own item.
    secondlevel.check_routes([route, secondlevel.reference_route("ne", "ovt")])
    with pytest.raises(ValueError, match="both read their codes from Overture"):
        secondlevel.check_routes([route, secondlevel.reference_route(secondlevel.COUNTY_ITEMS, "ovt")])


def test_a_gadm_unit_reaches_the_countys_item_by_its_ground(monkeypatch, tmp_path):
    from src import planned

    _answer(tmp_path / "codes-2026-12-11-001.json", "2026-12-11", ["Q1"], [("Q1", "IT-RN")])
    monkeypatch.setattr(planned, "PULLS", tmp_path)
    units = _frame({"ITA.1.1_1": (0, 1)})
    found = secondlevel.reference_route(secondlevel.COUNTY_ITEM_CODES).find(_Store(), "ITA", units)["ITA.1.1_1"]
    assert found.code == "IT-RN" and found.text == (
        f"a join on geometry to Overture {overture.RELEASE}'s county {A} (100.0% of the unit, 100.0% of the county, "
        f"each the other's best match), whose Wikidata item Q1 has the ISO 3166-2 code IT-RN (P300), read 2026-12-11")


def test_a_card_a_division_draws_has_that_divisions_item(monkeypatch):
    held = {"IT-SU": secondlevel.Unit("IT-SU", "ITA", "ovt", 2, A, "IT-45", "province", (0.5, 45.5)),
            "IT-VE": secondlevel.Unit("IT-VE", "ITA", "ovt", 2, C, "IT-57", "province", (2.5, 45.5)),
            "FR-01": secondlevel.Unit("FR-01", "FRA", "gadm", 2, "FRA.1.1_1", "FR-ARA", "department", (5.0, 46.0))}
    monkeypatch.setattr(secondlevel, "units", lambda: held)
    assert secondlevel.own_items(_Store(items=("Q106997093", "Q2", "", "Q4"))) == {"IT-SU": "Q106997093"}


# --- the command ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("argv, said", [
    (["--pair", "gn2"], "takes two routes"),
    (["--pair", "ne,ovt2-ne"], "both read their codes from Natural Earth"),
    (["--pair", "gn2,ne", "--category-for", "IT-TN"], "is not CODE"),
    (["--column", "CC_2", "--reference", "ne"], "reads a code column of cod, gadm's own units"),
])
def test_the_command_refuses_a_bad_pair_or_category_before_a_dataset_is_read(capsys, argv, said):
    with pytest.raises(SystemExit):
        secondlevel.main(["--measure", "ITA", "--dataset", "ovt", "--category", "province", *argv])
    assert said in capsys.readouterr().err


# --- the rulings' rows ------------------------------------------------------------------------------------------------

def test_a_ruled_unit_row_names_its_unit_whole_and_shares_no_unit_with_a_provisional_one(tmp_path):
    head = "kind\tcode\tkey\tdataset\tcountry\tcodes\t#why\n"
    table = tmp_path / "code_keys.tsv"
    provisional = f"provisional\tIT-SU\t{A}\tovt\tITA\t-\tx\n"
    table.write_text(head + provisional + f"ruled-unit\tIT-GO\t{B}\tovt\tITA\t-\tx\n", encoding="utf-8")
    assert judgements._named_units(tmp_path) == {("ITA", "ovt", A): ("provisional", "IT-SU"),
                                                 ("ITA", "ovt", B): ("ruled-unit", "IT-GO")}
    table.write_text(head + provisional + f"ruled-unit\tIT-GO\t{A}\tovt\tITA\t-\tx\n"
                     "ruled-unit\tIT-TS\t-\t-\t-\t-\tx\n", encoding="utf-8")
    with pytest.raises(judgements.JudgementTableError) as caught:
        judgements._named_units(tmp_path)
    assert f"IT-GO or its unit {A} is named twice" in str(caught.value)
    assert "IT-TS names a unit by part" in str(caught.value)


# --- the key ----------------------------------------------------------------------------------------------------------

class _KeyStore:
    """What `datastamp.country_component` asks of a store for a country with no repairs."""

    no_subdivisions: set = set()
    gadm_adm1_stale: set = set()

    def __init__(self, data_dir, counties):
        self.data_dir, self.counties = data_dir, counties

    def alpha3_to_alpha2(self):
        return {"ITA": "IT", "BEL": "BE"}

    def subdivision_source(self, iso3):
        return "gadm"

    def admin2_ovt(self, iso3):
        if isinstance(self.counties, Exception):
            raise self.counties
        return self.counties


def _tier(dataset="ovt", unit=A, iso3="ITA", code="IT-RN"):
    return {code: secondlevel.Unit(code, iso3, dataset, 2, unit, "IT-45", "province", (0.5, 45.5))}


def test_the_key_of_a_tier_of_counties_holds_their_ground_and_no_release(monkeypatch, tmp_path):
    monkeypatch.setattr(secondlevel, "units", _tier)

    def part(counties, source="level2"):
        return datastamp.country_component(_KeyStore(tmp_path, counties), None, "ITA", source)

    counties = _Store().counties
    before = part(counties)
    assert before == part(counties.iloc[::-1])                                    # the mirror's row order is none
    with monkeypatch.context() as patch:
        patch.setattr(overture, "RELEASE", "2030-01-01.0")                        # nor the release's name
        assert part(counties) == before
    moved = counties.copy()
    moved.loc[D, "geometry"] = box(3, 45, 4, 46.5)
    assert part(moved) != before
    # The country's first level reads no county, and a mirror that cannot be read is held, not raised.
    assert part(moved, source="gadm") == part(counties, source="gadm")
    assert part(FileNotFoundError("no mirror")) not in (before, part(moved))
    monkeypatch.setattr(datastamp, "OVERTURE_CONTENT_VERSION", datastamp.OVERTURE_CONTENT_VERSION + 1)
    assert part(counties) != before


def test_the_key_of_a_tier_gadm_draws_holds_gadms_file_and_reads_no_county(monkeypatch, tmp_path):
    monkeypatch.setattr(secondlevel, "units", lambda: _tier("gadm", "BEL.2.1_1", "BEL", "BE-VAN"))
    monkeypatch.setattr(datastamp, "ovt_counties_digest", lambda store, iso3: pytest.fail("read the counties"))
    (tmp_path / "gadm41_BEL.gpkg").write_bytes(b"one")
    store = _KeyStore(tmp_path, RuntimeError("never read"))
    before = datastamp.country_component(store, None, "BEL", "level2")
    (tmp_path / "gadm41_BEL.gpkg").write_bytes(b"another")
    assert datastamp.country_component(store, None, "BEL", "level2") != before


# --- the border between two gaps --------------------------------------------------------------------------------------

def test_two_gaps_are_read_from_the_dataset_of_their_tier(monkeypatch):
    listed = {"IT-23": secondlevel.Gap("ITA", "IT-23", "ovt", 2, A, (0.5, 45.5)),
              "IT-32": secondlevel.Gap("ITA", "IT-32", "ovt", 2, f"{C} {D}", (2.5, 45.5))}
    monkeypatch.setattr(secondlevel, "gaps", lambda: listed)

    regions = {"a-region": box(5, 45, 6, 46)}

    def division_land(ids):
        lost = [i for i in ids if i not in regions]
        if lost:
            raise LookupError(f"Overture has no land area for division(s) {', '.join(lost)}")
        return {i: regions[i] for i in ids}

    def units():
        made = engine.Engine.__new__(engine.Engine)
        store = _Store()
        store.ovt_division_land = division_land
        made.today = lambda: store
        return made.gap_units("ITA")

    ground = units()
    assert ground["IT-23"].equals(box(0, 45, 1, 46)) and ground["IT-32"].equals(box(2, 45, 4, 46))
    # A region that is a gap (the Aosta Valley, the Philippines' Metro Manila), which no county draws: read by its id.
    listed["IT-23"] = secondlevel.Gap("ITA", "IT-23", "ovt", 2, "a-region", (5.5, 45.5))
    assert units()["IT-23"].equals(box(5, 45, 6, 46))
    listed["IT-23"] = secondlevel.Gap("ITA", "IT-23", "ovt", 2, "no-region", (5.5, 45.5))
    with pytest.raises(LookupError, match="no land area for division.*no-region"):
        units()


# --- the record -------------------------------------------------------------------------------------------------------

def test_a_countys_record_is_overtures_under_its_tiers_category(monkeypatch):
    monkeypatch.setattr(secondlevel, "units", _tier)
    store = boundaries.BoundaryStore.__new__(boundaries.BoundaryStore)
    store.second_level_frame = lambda iso3: _frame({"IT-RN": (0, 1)}, name_en=["Rimini"], name_local=["Rimini"])
    store._country_row = lambda iso3: {"NAME_EN": "Italy"}
    store._continent_of = lambda iso3: "Europe"
    record = store._second_level_record(_code("IT-RN"))
    assert (record.category, record.admin, record.continent, record.name_native) == (
        "province", "Italy", "Europe", "Rimini")
    assert record.sources == [boundaries.OVERTURE_ATTRIBUTION] and record.geometry.equals(box(0, 45, 1, 46))


def test_a_gap_read_from_another_dataset_puts_that_dataset_in_every_tier_cards_credit(monkeypatch):
    from src import codab

    monkeypatch.setattr(secondlevel, "units", _tier)
    listed = [secondlevel.Gap("ITA", "-", "cod", 2, "IT0001", (0.5, 45.5)),
              secondlevel.Gap("ITA", "-", "cod", 3, "IT0002", (0.6, 45.6)),
              secondlevel.Gap("ITA", "-", "ovt", "locality", "a-city", (0.7, 45.7))]
    monkeypatch.setattr(secondlevel, "gaps_of", lambda iso3: listed if iso3 == "ITA" else [])
    store = boundaries.BoundaryStore.__new__(boundaries.BoundaryStore)
    store.second_level_frame = lambda iso3: _frame({"IT-RN": (0, 1)}, name_en=["Rimini"], name_local=["Rimini"])
    store._country_row = lambda iso3: {"NAME_EN": "Italy"}
    store._continent_of = lambda iso3: "Europe"
    record = store._second_level_record(_code("IT-RN"))
    assert record.sources == [boundaries.OVERTURE_ATTRIBUTION, codab.ATTRIBUTION]
    listed.append(secondlevel.Gap("ITA", "-", "wb", 2, "x", (0.8, 45.8)))
    with pytest.raises(LookupError, match="no credit"):
        store._second_level_record(_code("IT-RN"))
