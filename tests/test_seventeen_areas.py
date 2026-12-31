"""The areas added on 2026-12-31 (ruled that day by Jens Nordmark (@nordmarj)): Easter Island, the seven Canary Islands, the
four Balearic Islands, the Val d'Aran, Alsace, and Germany's Palatinate, Westphalia-Lippe and Rhineland."""

import csv

import pytest
import shapely

from src import boundaries, datasets, iso3166_2, keys, m49, mapparts, notes
from src.boundaries import Level, RegionCode

CANARIES = {"ES-TEN": 2034.38, "ES-GCN": 1560.10, "ES-LNZ": 845.94, "ES-FUE": 1659.74, "ES-LPM": 708.32, "ES-GOM": 369.76,
            "ES-HIE": 268.71}
BALEARICS = ("ES-MAL", "ES-MEN", "ES-IBZ", "ES-FOR")
GERMANY = {"DE-PFA": 16, "DE-WEL": 27, "DE-RHE": 26}
COUNTRY = {**dict.fromkeys([*CANARIES, *BALEARICS, "ES-ARA"], "ESP"), "CL-PAS": "CHL", "FR-6AE": "FRA",
           **dict.fromkeys(GERMANY, "DEU")}
DATA = datasets.path() / "boundaries"


@pytest.fixture(scope="module")
def rows():
    with open(datasets.tables("regions.tsv"), encoding="utf-8-sig", newline="") as f:
        return {r["code"]: r for r in csv.DictReader(f, delimiter="\t")}


def test_each_is_an_other_area_with_a_key_of_its_own():
    held = {e.code: e for e in keys.load_entities()}
    assert len(COUNTRY) == 17
    for code, country in COUNTRY.items():
        assert held[code].status == keys.LIVE
        assert notes.card_level(RegionCode(value=code, level=Level.ADM1, country=country)) == notes.OTHER_AREA
        # ISO 3166-2 codes Alsace alone.
        assert (code in iso3166_2.PROVISIONAL) == (code != "FR-6AE")


def test_the_status_is_the_laws_term(rows):
    assert {rows[c]["status"] for c in (*CANARIES, *BALEARICS)} == {"island of Spain"}
    assert rows["CL-PAS"]["status"] == "special territory of Chile"
    assert rows["ES-ARA"]["status"] == "singular territorial entity of Spain"
    assert rows["FR-6AE"]["status"] == "european collectivity of France"
    assert {rows[c]["status"] for c in GERMANY} == {"higher communal association of Germany"}


def test_the_notes_say_what_the_name_or_the_map_leaves_out(rows):
    assert rows["CL-PAS"]["note"] == "Includes the uninhabited Salas y Gómez, 400 km to the east."
    assert "Koblenz and Trier" in rows["DE-RHE"]["note"]


def test_alsatian_stands_on_alsace_and_on_its_two_departments(rows):
    assert {rows[c]["otherLanguages"] for c in ("FR-6AE", "FR-67", "FR-68")} == {"Alsatian"}


def test_the_islands_far_from_their_country_are_tagged_where_they_lie():
    assert {m49.placement("ESP", c) for c in CANARIES} == {m49.Placement("Africa", "Northern Africa")}
    assert m49.placement("CHL", "CL-PAS") == m49.Placement("Oceania", "Polynesia")
    assert {m49.placement("ESP", c) for c in BALEARICS} == {m49.placement("ESP")}


def test_the_archipelagos_have_a_part_each_and_easter_island_its_own():
    parts = mapparts.tier_rows()
    assert parts["ES-CN"] == ("ESP", "canary islands", "whole", "a")
    assert parts["ES-IB"] == ("ESP", "balearic islands", "whole", "a2")
    assert parts["CL-PAS"][2:] == ("main", "-")


@pytest.mark.skipif(not (DATA / "gadm41_DEU.gpkg").exists(), reason="GADM's Germany not downloaded")
def test_germanys_two_associations_make_up_their_state():
    store = boundaries.BoundaryStore(DATA, allow_download=False)
    assert {c: len(boundaries.TIER_JOINED[c][2]) for c in GERMANY} == GERMANY
    frame = store.joined_frame("DEU").to_crs(6933)
    units = store.adm2("DEU").to_crs(6933)
    state = shapely.union_all(units[units["NAME_1"] == "Nordrhein-Westfalen"].geometry)
    both = shapely.union_all(frame.geometry[["DE-WEL", "DE-RHE"]])
    assert both.symmetric_difference(state).area < 1e3                                                              # m2
