"""A subdivision drawn less the internal water its dataset draws as land (`subdivision_water.tsv`).

Ruled 2026-09-27 by Jens Nordmark (@nordmarj): cut out of the subdivision exactly the water its
country's card tints as internal water, so both cards share one shoreline - Balkan's card
drew the Garabogazkol lagoon red where Turkmenistan's drew it as water. Only the listed cards, and
their siblings layer on the country's other cards; every other card, and every report, as before.
"""

import dataclasses
from dataclasses import dataclass, field
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import Point, box

from src import boundaries, datastamp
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


def test_a_missing_column_is_refused(tmp_path):
    path = _write(tmp_path, "code\treason\nTKM.3_1\tr\n")
    with pytest.raises(ValueError, match="missing column"):
        boundaries.load_subdivision_water(path)


def test_the_committed_table_parses_and_names_only_live_codes():
    rows = boundaries.load_subdivision_water(TABLE)
    assert "TM-B" in rows                       # the card the ruling was made on
    for code, row in rows.items():
        assert "Jens Nordmark (@nordmarj)" in row["reason"], code
        assert row["water"] and row["evidence"], code
    # Live: every code is a first-level unit its country's configured dataset draws today.
    from src.config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    if not all(any(Path(cfg.data_dir).glob(name)) for name in ("ne_10m_admin_0_countries*", "gadm41_*")):
        pytest.skip("the boundary data is not on disk")
    store = BoundaryStore.from_config(cfg, allow_download=False)
    for code, row in rows.items():
        frame = store.subdivision_frame(row["country"])
        assert code in frame.index, f"{code} is not a live first-level unit of {row['country']}"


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


def test_grevelingen_goes_with_the_netherlands_land_cut():
    """Ruled 2026-09-27 by Jens Nordmark (@nordmarj): Zeeland's and South Holland's halves of the Grevelingen were cut
    below the 100 km2 floor. Superseded 2026-11-18 by Jens Nordmark (@nordmarj): the Netherlands' subdivisions are cut
    to Natural Earth's land (`subdivision_land.tsv`), which takes the Grevelingen with the rest of the open water, so
    its rows leave this table and every row keeps the default floor."""
    from src.config import RunConfig

    rows = boundaries.load_subdivision_water(TABLE)
    assert "NL-ZE" not in rows and "NL-ZH" not in rows
    assert all(r["_floor"] == boundaries.SUBDIVISION_WATER_MIN_KM2 for r in rows.values())
    assert "NLD" in boundaries.load_subdivision_land(TABLE.with_name("subdivision_land.tsv"))
    cfg = RunConfig.load(Path("config.toml"))
    if not EEZ.exists() or not (Path(cfg.data_dir) / "geoboundaries" / "geoBoundaries-NLD-ADM1.geojson").exists():
        pytest.skip("geoBoundaries' Netherlands or the EEZ dataset is not on disk")
    store = BoundaryStore.from_config(dataclasses.replace(cfg, eez_path=EEZ), allow_download=False)
    for code, (lon, lat) in (("NL-ZE", (4.012, 51.723)), ("NL-ZH", (4.035, 51.749))):
        region = RegionCode(code, Level.ADM1, "NLD")
        record = store.record(region)
        assert not store.drawn_geometry(region, record.geometry).contains(Point(lon, lat))
