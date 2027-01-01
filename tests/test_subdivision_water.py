"""A subdivision drawn less the internal water its dataset draws as land (`subdivision_water.tsv`).

Ruled 2026-09-27 by Jens Nordmark (@nordmarj): cut out of the subdivision exactly the water its
country's card tints as internal water, so both cards share one shoreline - Balkan's card
drew the Garabogazkol lagoon red where Turkmenistan's drew it as water. Only the listed cards, and
their siblings layer on the country's other cards; every other card, and every report, as before.
"""

import dataclasses
import re
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import geopandas as gpd
import pytest
from shapely import get_parts, make_valid
from shapely.geometry import Point, box

from src import boundaries, datastamp, secondlevel
from src.boundaries import BoundaryStore
from src.codes import Level, RegionCode
from src import datasets

TABLE = datasets.resolve("assets/notes/subdivision_water.tsv")
EEZ = datasets.path("boundaries/World_EEZ_v12_20231025_LR.zip")
HEADER = "code\tcountry\twater\tpoints\treason\tevidence\n"


def _write(tmp_path, text):
    path = tmp_path / "subdivision_water.tsv"
    path.write_text(text, encoding="utf-8")
    return path


# --- the table -----------------------------------------------------------------------------------


def test_an_absent_table_cuts_nothing(tmp_path):
    assert boundaries.load_subdivision_water(tmp_path / "nope.tsv") == {}


def test_a_row_must_name_its_country_its_water_and_its_evidence(tmp_path):
    path = _write(tmp_path, HEADER
                  + "TKM.3_1\tTKM\tGarabogazkol\t53.4 41.2\tr\te\n"
                  + "TKM.3_1\tTKM\tGarabogazkol\t53.4 41.2\tr\te\n"     # twice
                  + "EGY.20_1\t\tLake Manzala\t32.1 31.2\tr\te\n"        # no country
                  + "ROU.39_1\tROU\t\t29.0 44.8\tr\te\n"                 # no water body
                  + "TKM\tTKM\tGarabogazkol\t53.4 41.2\tr\te\n"          # a country card
                  + "IN-OD\tIND\tChilika\t85.3 19.7\tr\t\n"              # no evidence
                  + "NZ-CAN\tNZL\tTe Waihora\t172.5\tr\te\n"             # half a point
                  + "PK-BA\tPAK\tMiani Hor\t\tr\te\n")                   # no point
    with pytest.raises(ValueError) as exc:
        boundaries.load_subdivision_water(path)
    text = str(exc.value)
    for expected in ("TKM.3_1 is listed twice", "EGY.20_1 has no alpha-3 country",
                     "ROU.39_1 has no water", "TKM is a country card", "IN-OD has no evidence",
                     "NZ-CAN point '172.5' is not `lon lat`", "PK-BA has no points"):
        assert expected in text


def test_points_are_parsed(tmp_path):
    path = _write(tmp_path, HEADER + "EGY.20_1\tEGY\tLake Manzala\t32.1 31.2; 32.2 31.25\tr\te\n")
    assert boundaries.load_subdivision_water(path)["EGY.20_1"]["_points"] == ((32.1, 31.2), (32.2, 31.25))


RULED = "ruled 2026-09-27 by Jens Nordmark (@nordmarj): Grevelingen goes on the list"


def test_a_row_crosses_the_floor_only_by_naming_the_ruling(tmp_path):
    header = "code\tcountry\twater\tpoints\tfloor\treason\tevidence\n"
    path = _write(tmp_path, header
                  + f"NL-ZE\tNLD\tGrevelingen\t4.01 51.72\t50: {RULED}\tr\te\n"
                  + "NL-ZH\tNLD\tGrevelingen\t4.03 51.75\t\tr\te\n")         # empty: the default
    rows = boundaries.load_subdivision_water(path)
    assert rows["NL-ZE"]["_floor"] == 50.0
    assert rows["NL-ZH"]["_floor"] == boundaries.SUBDIVISION_WATER_MIN_KM2
    path = _write(tmp_path, header
                  + "NL-ZE\tNLD\tGrevelingen\t4.01 51.72\t50\tr\te\n"             # no ruling
                  + "NL-ZH\tNLD\tGrevelingen\t4.03 51.75\t50: the agent thought so\tr\te\n"
                  + f"EGY.1_1\tEGY\tManzala\t31.9 31.3\t150: {RULED}\tr\te\n"     # not below the default
                  + f"PK-BA\tPAK\tMiani Hor\t66.2 25.6\t0: {RULED}\tr\te\n")
    with pytest.raises(ValueError) as exc:
        boundaries.load_subdivision_water(path)
    text = str(exc.value)
    for expected in ("NL-ZE floor '50' is not", "NL-ZH floor '50: the agent thought so' is not",
                     "EGY.1_1 floor 150 km2 is not between 0 and the default 100",
                     "PK-BA floor 0 km2 is not between"):
        assert expected in text


def test_within_names_the_zone_or_nothing(tmp_path):
    header = "code\tcountry\twater\tpoints\tfloor\twithin\treason\tevidence\n"
    path = _write(tmp_path, header + "IT-34\tITA\tVenetian Lagoon\t12.3 45.4\t\tzone\tr\te\n"
                  + "TM-B\tTKM\tGarabogazkol\t53.4 41.2\t\t\tr\te\n")
    rows = boundaries.load_subdivision_water(path)
    assert (rows["IT-34"]["within"], rows["TM-B"]["within"]) == ("zone", "")
    path = _write(tmp_path, header + "IT-34\tITA\tVenetian Lagoon\t12.3 45.4\t\tsea\tr\te\n")
    with pytest.raises(ValueError, match="IT-34 within 'sea' is not empty or `zone`"):
        boundaries.load_subdivision_water(path)


def test_a_row_takes_its_water_from_the_sea_only_by_saying_so(tmp_path):
    header = "code\tcountry\twater\tpoints\tfrom\treason\tevidence\n"
    path = _write(tmp_path, header + "GB-AND\tGBR\tStrangford Lough\t-5.6 54.5\tsea\tr\te\n"
                  + "TM-B\tTKM\tGarabogazkol\t53.4 41.2\t\tr\te\n")
    rows = boundaries.load_subdivision_water(path)
    assert rows["GB-AND"]["from"] == boundaries.SUBDIVISION_WATER_SEA and rows["TM-B"]["from"] == ""
    path = _write(tmp_path, header + "GB-AND\tGBR\tStrangford Lough\t-5.6 54.5\tocean\tr\te\n")
    with pytest.raises(ValueError, match="GB-AND from 'ocean' is neither empty nor `sea`"):
        boundaries.load_subdivision_water(path)


def test_a_missing_column_is_refused(tmp_path):
    path = _write(tmp_path, "code\treason\nTKM.3_1\tr\n")
    with pytest.raises(ValueError, match="missing column"):
        boundaries.load_subdivision_water(path)


def test_the_committed_table_parses_and_names_only_live_codes():
    rows = boundaries.load_subdivision_water(TABLE)
    assert "TM-B" in rows                       # the card the ruling was made on
    for code, row in rows.items():
        assert re.search(r"\brul(?:e|ed|ing)\b[^;:]{0,20}\d{4}-\d\d-\d\d", row["reason"]) or "confirmed 2026-" in row["reason"], code
        assert row["water"] and row["evidence"], code
    # Live: every code is a first-level unit its country's configured dataset draws today, or one of its
    # second-level cards.
    from src import secondlevel
    from src.config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    if not all(any(Path(cfg.data_dir).glob(name)) for name in ("ne_10m_admin_0_countries*", "gadm41_*")):
        pytest.skip("the boundary data is not on disk")
    store = BoundaryStore.from_config(cfg, allow_download=False)
    for code, row in rows.items():
        if secondlevel.is_unit(code):
            assert secondlevel.units()[code].country == row["country"], code
            continue
        frame = store.subdivision_frame(row["country"])
        assert code in frame.index, f"{code} is no live unit of {row['country']}"


# --- the cut, on synthetic data --------------------------------------------------------------------


def _store(tmp_path, listed=("AAA.1_1",), points=((0.15, 0.5),)):
    """A store whose country AAA has a lagoon on its coast, drawn by its subdivision as land, and
    a stretch of coastline where the two datasets' shores differ."""
    store = BoundaryStore(tmp_path, subdivision_water={
        c: {"code": c, "country": "AAA", "water": "the lagoon", "points": "x", "_points": points,
            "reason": "r", "evidence": "e"}
        for c in listed})
    store.eez_path = tmp_path / "eez.gpkg"      # only its presence is read by the cut
    lagoon = box(0.0, 0.4, 0.3, 0.6)             # about 33 x 22 km at the equator: 740 km2
    coast = box(0.0, 0.8, 0.12, 0.9)             # about 150 km2 of coastline, not named by a point
    store._internal_water["AAA"] = lagoon.union(coast)
    frame = gpd.GeoDataFrame({"GID_1": ["AAA.1_1", "AAA.2_1"]},
                             geometry=[box(0.0, 0.0, 1.0, 1.0), box(1.0, 0.0, 2.0, 1.0)],
                             crs="EPSG:4326").set_index("GID_1", drop=False)
    return store, frame, lagoon


def test_a_listed_card_loses_exactly_the_water_its_country_tints(tmp_path):
    store, frame, lagoon = _store(tmp_path)
    before = frame.loc["AAA.1_1"].geometry
    after = store.drawn_geometry("AAA.1_1", before)
    assert not after.contains(lagoon.centroid)
    # Only the piece the row names: the coastline piece is left, however large.
    assert after.contains(Point(0.06, 0.85))
    assert after.area == pytest.approx(before.area - lagoon.area)


def test_a_lagoon_the_zone_covers_is_cut_from_a_row_that_says_so(tmp_path, monkeypatch):
    """Marine Regions' zone reaches the lagoon's inner shore, so the internal waters hold none of it. The country card
    tints it as its zone all the same, and draws its own land over the zone: a river the zone runs up stays land."""
    from types import SimpleNamespace

    store, frame, lagoon = _store(tmp_path)
    store._internal_water["AAA"] = None
    river = box(0.3, 0.48, 0.9, 0.52)                                  # the zone runs on up a river ...
    zone = box(-2.0, 0.0, 0.0, 1.0).union(lagoon).union(river)
    outline = box(0.0, 0.0, 2.0, 1.0).difference(lagoon)               # ... which the country card draws as land
    monkeypatch.setattr(store, "eez_geometry", lambda iso3: zone)
    monkeypatch.setattr(store, "record", lambda code: SimpleNamespace(geometry=outline))
    geometry = frame.loc["AAA.1_1"].geometry
    with pytest.raises(LookupError, match="no internal waters"):       # an empty `within`: the internal waters alone
        store.drawn_geometry("AAA.1_1", geometry)
    store.subdivision_water["AAA.1_1"]["within"] = "zone"
    after = store.drawn_geometry("AAA.1_1", geometry)
    assert not after.contains(lagoon.centroid) and after.contains(Point(0.6, 0.5))
    assert after.area == pytest.approx(geometry.area - lagoon.area)


def test_a_point_in_a_sliver_is_refused(tmp_path):
    store, frame, _ = _store(tmp_path, points=((0.005, 0.005),))
    store._internal_water["AAA"] = box(0.0, 0.0, 0.01, 0.01)     # about 1 km2 of coastline
    with pytest.raises(LookupError, match="under 100"):
        store.drawn_geometry("AAA.1_1", frame.loc["AAA.1_1"].geometry)


def test_a_ruled_floor_cuts_a_piece_the_default_refuses(tmp_path):
    store, frame, _ = _store(tmp_path, points=((0.05, 0.05),))
    store._internal_water["AAA"] = box(0.0, 0.0, 0.07, 0.07)     # about 61 km2 of lake
    geometry = frame.loc["AAA.1_1"].geometry
    with pytest.raises(LookupError, match="under 100"):          # unruled: refused as a sliver
        store.drawn_geometry("AAA.1_1", geometry)
    store._water_cut.clear()
    store.subdivision_water["AAA.1_1"]["_floor"] = 50.0          # ruled: the row names a person's ruling
    assert not store.drawn_geometry("AAA.1_1", geometry).contains(Point(0.05, 0.05))
    store._water_cut.clear()
    store.subdivision_water["AAA.1_1"]["_floor"] = 70.0          # a floor above the piece still refuses
    with pytest.raises(LookupError, match="under 70"):
        store.drawn_geometry("AAA.1_1", geometry)


def test_a_point_in_no_piece_is_refused(tmp_path):
    store, frame, _ = _store(tmp_path, points=((0.5, 0.5),))     # inland, in no water
    with pytest.raises(LookupError, match="lies in none of its internal-water pieces"):
        store.drawn_geometry("AAA.1_1", frame.loc["AAA.1_1"].geometry)


def _sea_store(tmp_path, monkeypatch, points=((0.15, 0.5),), floor=100.0):
    """A second-level card AA-X of the first-level card AA-P, whose dataset draws a sea loch as land. The country's card
    has the loch, 740 km2, as sea and AA-P's card all but its innermost third; along the south the two cards differ."""
    store = BoundaryStore(tmp_path, subdivision_water={"AA-X": {
        "code": "AA-X", "country": "AAA", "water": "the loch", "points": "x", "_points": points, "_floor": floor,
        "from": boundaries.SUBDIVISION_WATER_SEA, "reason": "r", "evidence": "e"}})
    store.eez_path = tmp_path / "eez.gpkg"
    card = box(0.0, 0.0, 1.0, 1.0)
    country = card.difference(box(0.0, 0.4, 0.3, 0.6)).difference(box(0.0, 0.0, 1.0, 0.02))
    parent = card.difference(box(0.0, 0.4, 0.2, 0.6))
    shapes = {"AAA": country, "AA-P": parent}
    monkeypatch.setattr(store, "record", lambda code: SimpleNamespace(geometry=shapes[code.value]))
    monkeypatch.setattr(secondlevel, "region_of", lambda code: "AA-P")
    return store, card


def test_a_sea_loch_is_cut_where_both_released_cards_have_sea(tmp_path, monkeypatch):
    store, card = _sea_store(tmp_path, monkeypatch)
    after = store.drawn_geometry("AA-X", card)
    assert not after.contains(Point(0.15, 0.5))
    assert after.contains(Point(0.25, 0.5))                      # its first-level card draws land there
    assert after.contains(Point(0.5, 0.01))                      # sea on the country's card alone
    assert after.area == pytest.approx(card.area - 0.2 * 0.2, abs=1e-5)     # but for the metre of the join


def test_a_sea_row_keeps_the_floor_and_the_guard(tmp_path, monkeypatch):
    store, card = _sea_store(tmp_path, monkeypatch, floor=600.0)          # the piece is about 494 km2
    with pytest.raises(LookupError, match="under 600"):
        store.drawn_geometry("AA-X", card)
    store, card = _sea_store(tmp_path, monkeypatch, points=((0.5, 0.5),))
    with pytest.raises(LookupError, match="lies in none of its sea pieces"):
        store.drawn_geometry("AA-X", card)


def test_an_unlisted_card_is_untouched(tmp_path):
    store, frame, _ = _store(tmp_path)
    geometry = frame.loc["AAA.2_1"].geometry
    assert store.drawn_geometry("AAA.2_1", geometry) is geometry
    # A country with no listed card gets its frame back as the very same object.
    assert store._with_water_cut(frame, "BBB") is frame


def test_the_siblings_layer_carries_the_cut(tmp_path):
    store, frame, lagoon = _store(tmp_path)
    cut = store._with_water_cut(frame, "AAA")
    assert not cut.loc["AAA.1_1"].geometry.contains(lagoon.centroid)
    assert cut.loc["AAA.2_1"].geometry is frame.loc["AAA.2_1"].geometry
    assert store._with_water_cut(frame, "AAA") is cut           # one object, card after card
    assert frame.loc["AAA.1_1"].geometry.contains(lagoon.centroid)   # the dataset is not edited


def test_without_an_eez_dataset_nothing_is_cut(tmp_path):
    store, frame, _ = _store(tmp_path)
    store.eez_path = None
    geometry = frame.loc["AAA.1_1"].geometry
    assert store.drawn_geometry("AAA.1_1", geometry) is geometry
    assert store._with_water_cut(frame, "AAA") is frame


# --- the cache key: the listed countries' subdivision cards move, nothing else --------------------


@dataclass
class StampStore:
    data_dir: Path
    subdivision_water: dict = field(default_factory=dict)
    eez_path: Path | None = Path("eez.zip")
    no_subdivisions: set = field(default_factory=set)
    gadm_adm1_stale: set = field(default_factory=set)

    def subdivision_source(self, iso3):
        return "gadm"

    def countries(self):
        return gpd.GeoDataFrame({"iso3": ["AAA", "BBB"]}, geometry=[box(0, 0, 1, 1), box(2, 0, 3, 1)],
                                crs="EPSG:4326")

    def alpha3_to_alpha2(self):
        return {"AAA": "AA", "BBB": "BB"}


def _keys(tmp_path, rows):
    store = StampStore(tmp_path, subdivision_water=rows)
    stamp = datastamp.DatasetStamp(world="w", _store=store, _cfg=None)
    codes = [RegionCode("AAA", Level.COUNTRY, "AAA"), RegionCode("AAA.1_1", Level.ADM1, "AAA"),
             RegionCode("AAA.2_1", Level.ADM1, "AAA"), RegionCode("BBB.1_1", Level.ADM1, "BBB")]
    return {c.value: stamp.key(c) for c in codes}


def test_only_the_listed_countrys_subdivision_cards_change_key(tmp_path):
    row = {"code": "AAA.1_1", "country": "AAA", "water": "w", "reason": "r", "evidence": "e"}
    before = _keys(tmp_path, {})
    after = _keys(tmp_path, {"AAA.1_1": row})
    assert after["AAA.1_1"] != before["AAA.1_1"]
    assert after["AAA.2_1"] != before["AAA.2_1"]         # it draws AAA.1_1 as a sibling
    assert after["AAA"] == before["AAA"]                 # the country card draws Natural Earth
    assert after["BBB.1_1"] == before["BBB.1_1"]
    edited = _keys(tmp_path, {"AAA.1_1": dict(row, reason="another reason")})
    assert edited["AAA.1_1"] != after["AAA.1_1"] and edited["BBB.1_1"] == before["BBB.1_1"]


def test_an_empty_floor_column_moves_no_key(tmp_path):
    """The `floor` column arrived after the table was keyed: an empty cell is the default and keys
    exactly as a row without the column did; a ruled floor moves its country's keys."""
    row = {"code": "AAA.1_1", "country": "AAA", "water": "w", "reason": "r", "evidence": "e"}
    without = _keys(tmp_path, {"AAA.1_1": row})
    assert _keys(tmp_path, {"AAA.1_1": dict(row, floor="")}) == without
    ruled = _keys(tmp_path, {"AAA.1_1": dict(row, floor=f"50: {RULED}")})
    assert ruled["AAA.1_1"] != without["AAA.1_1"] and ruled["BBB.1_1"] == without["BBB.1_1"]
    # The `within` column likewise.
    assert _keys(tmp_path, {"AAA.1_1": dict(row, floor="", within="")}) == without
    zone = _keys(tmp_path, {"AAA.1_1": dict(row, within="zone")})
    assert zone["AAA.1_1"] != without["AAA.1_1"] and zone["BBB.1_1"] == without["BBB.1_1"]


def test_an_empty_from_column_moves_no_key(tmp_path):
    row = {"code": "AAA.1_1", "country": "AAA", "water": "w", "reason": "r", "evidence": "e"}
    without = _keys(tmp_path, {"AAA.1_1": row})
    assert _keys(tmp_path, {"AAA.1_1": {**row, "from": ""}}) == without
    assert _keys(tmp_path, {"AAA.1_1": {**row, "from": "sea"}})["AAA.1_1"] != without["AAA.1_1"]


def test_a_row_for_a_second_level_card_moves_no_first_level_key(tmp_path, monkeypatch):
    monkeypatch.setattr(secondlevel, "is_unit", lambda code: str(getattr(code, "value", code)) == "AA-X")
    first = {"code": "AAA.1_1", "country": "AAA", "water": "w", "reason": "r", "evidence": "e"}
    second = {"code": "AA-X", "country": "AAA", "water": "w", "from": "sea", "reason": "r", "evidence": "e"}
    assert _keys(tmp_path, {"AA-X": second}) == _keys(tmp_path, {})
    assert _keys(tmp_path, {"AAA.1_1": first, "AA-X": second}) == _keys(tmp_path, {"AAA.1_1": first})
    store = StampStore(tmp_path, subdivision_water={"AAA.1_1": first, "AA-X": second})
    assert set(datastamp.subdivision_water_rows(store, "AAA", True)) == {"AAA.1_1", "AA-X"}


# --- the card the ruling was made on ---------------------------------------------------------------


def test_balkan_is_drawn_without_the_garabogazkol_lagoon():
    from src.config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    if not EEZ.exists() or not (Path(cfg.data_dir) / "gadm41_TKM.gpkg").exists():
        pytest.skip("GADM's Turkmenistan or the EEZ dataset is not on disk")
    cfg = dataclasses.replace(cfg, eez_path=EEZ)
    store = BoundaryStore.from_config(cfg, allow_download=False)
    balkan = RegionCode("TM-B", Level.ADM1, "TKM")
    lagoon = Point(53.4, 41.2)
    record = store.record(balkan)
    assert record.geometry.contains(lagoon)              # the dataset, and every report, keep it
    assert not store.drawn_geometry(balkan, record.geometry).contains(lagoon)
    siblings = next(frame for frame, role in store.context(RegionCode("TM-A", Level.ADM1, "TKM"))
                    if role == "siblings")
    assert not siblings.loc["TM-B"].geometry.contains(lagoon)
    # The country card is drawn by Natural Earth, which leaves the lagoon out as water.
    assert not store.record(RegionCode("TKM", Level.COUNTRY, "TKM")).geometry.contains(lagoon)


@pytest.mark.parametrize("country, codes, water, land", [
    ("ITA", ("IT-34", "IT-VE"), (12.33, 45.40), (12.335, 45.437)),       # the Venetian Lagoon; Venice, on its island
    ("ITA", ("IT-36", "IT-UD"), (13.1157, 45.7092), (13.23, 46.06)),     # Marano; Udine
    ("ITA", ("IT-36", "IT-GO"), (13.3749, 45.7151), (13.62, 45.94)),     # Grado; Gorizia
    ("ITA", ("IT-34", "IT-RO"), (12.4112, 44.8573), (11.79, 45.07)),     # the Sacca degli Scardovari; Rovigo
    ("CHN", ("CN-JS", "CN-3206", "CN-3205"), (120.8692, 31.9218), None),            # the Yangtze off Nantong
    ("CHN", ("CN-JS", "CN-3212", "CN-3202"), (120.3627, 32.0087), None),            # and off Taizhou
    ("CHN", ("CN-JS", "CN-3210", "CN-3211", "CN-3212"), (119.8207, 32.3104), None),  # its small piece at Yangzhou
    ("THA", ("TH-93", "TH-90"), (100.25, 7.45), None),                   # Thale Luang
    ("FRA", ("FR-PAC", "FR-13"), (5.10, 43.46), (5.37, 43.30)),          # the Etang de Berre; Marseille
    ("CIV", ("CI-CM", "CI-R30"), (-3.2, 5.3), None),                     # Aby Lagoon
])
def test_a_lagoon_is_water_on_every_tier_as_on_its_countrys_card(country, codes, water, land):
    from src.codes import parse_one
    from src.config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    if not EEZ.exists():
        pytest.skip("the EEZ dataset is not on disk")
    try:
        store = BoundaryStore.from_config(dataclasses.replace(cfg, eez_path=EEZ), allow_download=False)
        records = {code: store.record(parse_one(code, store.alpha2_to_alpha3())) for code in codes}
    except (FileNotFoundError, RuntimeError) as exc:
        pytest.skip(f"the boundary data is not on disk: {exc}")
    assert not store.record(RegionCode(country, Level.COUNTRY, country)).geometry.contains(Point(water))
    drawn = {code: store.drawn_geometry(code, record.geometry) for code, record in records.items()}
    assert any(record.geometry.contains(Point(water)) for record in records.values())    # the dataset's land
    assert not any(geometry.contains(Point(water)) for geometry in drawn.values())
    if land is not None:
        assert all(geometry.contains(Point(land)) for geometry in drawn.values())


# Ruled 2026-12-29 by Jens Nordmark (@nordmarj): the sea lochs cut from the councils' outlines, and the km2 each loses.
LOCHS = {"GB-AND": 84.7, "GB-NMD": 38.7, "GB-AGB": 64.5, "GB-HLD": 12.3}


@pytest.mark.parametrize("code", sorted(LOCHS))
def test_a_council_is_drawn_without_its_sea_loch(code):
    """The council loses the loch, and no ground that the United Kingdom's card or its first-level card draws."""
    from src.config import RunConfig

    row = boundaries.load_subdivision_water(TABLE).get(code)
    if row is None or not secondlevel.is_unit(code):
        pytest.skip("the councils are not in the tables")
    cfg = RunConfig.load(Path("config.toml"))
    if not EEZ.exists():
        pytest.skip("the EEZ dataset is not on disk")
    store = BoundaryStore.from_config(dataclasses.replace(cfg, eez_path=EEZ), allow_download=False)
    region = RegionCode(code, Level.ADM1, "GBR")
    whole = make_valid(store.record(region).geometry)
    lost = whole.difference(store.drawn_geometry(region, store.record(region).geometry))
    assert float(gpd.GeoSeries([lost], crs="EPSG:4326").to_crs(boundaries.EQUAL_AREA).area.iloc[0]) / 1e6 == \
        pytest.approx(LOCHS[code], rel=0.01)
    assert all(lost.contains(Point(*point)) for point in row["_points"])
    for land in store._land_above(code, "GBR"):             # but for the metre the pieces are widened by
        assert lost.buffer(-2 * boundaries.SUBDIVISION_WATER_SEA_JOIN).intersection(land).area == pytest.approx(0.0, abs=1e-9)
    # No hair of land is left across the water where the piece meets the council's own coast.
    near = store.drawn_geometry(region, store.record(region).geometry).intersection(lost.buffer(0.003))
    hair = near.difference(near.buffer(-2e-6).buffer(3e-6))
    assert max((p.length for p in get_parts(hair)), default=0.0) < 0.005


def test_grevelingen_goes_with_the_netherlands_land_cut():
    """Ruled 2026-09-27 by Jens Nordmark (@nordmarj): Zeeland's and South Holland's halves of the Grevelingen were cut
    below the 100 km2 floor. Superseded 2026-11-18 by Jens Nordmark (@nordmarj): the Netherlands' subdivisions are cut
    to Natural Earth's land (`subdivision_land.tsv`), which takes the Grevelingen with the rest of the open water, so
    its rows leave this table."""
    from src.config import RunConfig

    rows = boundaries.load_subdivision_water(TABLE)
    assert "NL-ZE" not in rows and "NL-ZH" not in rows
    assert "NLD" in boundaries.load_subdivision_land(TABLE.with_name("subdivision_land.tsv"))
    cfg = RunConfig.load(Path("config.toml"))
    if not EEZ.exists() or not (Path(cfg.data_dir) / "geoboundaries" / "geoBoundaries-NLD-ADM1.geojson").exists():
        pytest.skip("geoBoundaries' Netherlands or the EEZ dataset is not on disk")
    store = BoundaryStore.from_config(dataclasses.replace(cfg, eez_path=EEZ), allow_download=False)
    for code, (lon, lat) in (("NL-ZE", (4.012, 51.723)), ("NL-ZH", (4.035, 51.749))):
        region = RegionCode(code, Level.ADM1, "NLD")
        record = store.record(region)
        assert not store.drawn_geometry(region, record.geometry).contains(Point(lon, lat))
