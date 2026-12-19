"""geoBoundaries' ADM2 as a country's first level (`gb2`), its code repairs, and the second tier on the level
(`boundaries.TIER_UNITS`) with its third level, `other-area` (all ruled 2026-11-16 by Jens Nordmark (@nordmarj)):
Palestine's 16 governorates drawn from geoBoundaries' ADM2, the West Bank and Gaza kept beside them."""

from pathlib import Path

import pytest
from shapely.geometry import Point

from src import boundaries, config, notes
from src.boundaries import RegionRecord
from src.codes import Level, RegionCode, parse_one
from src import datasets

REPO = Path(__file__).resolve().parent.parent
DATA = datasets.path() / "boundaries"
PSE_ADM2 = DATA / boundaries.GEOBOUNDARIES_DIR / "geoBoundaries-PSE-ADM2.geojson"
GOVERNORATES = {"PS-BTH", "PS-DEB", "PS-GZA", "PS-HBN", "PS-JEM", "PS-JEN", "PS-JRH", "PS-KYS",
                "PS-NBS", "PS-NGZ", "PS-QQA", "PS-RBH", "PS-RFH", "PS-SLT", "PS-TBS", "PS-TKM"}


def _gb_file(tmp_path, iso3, level, rows):
    import geopandas as gpd
    from shapely.geometry import box

    directory = tmp_path / boundaries.GEOBOUNDARIES_DIR
    directory.mkdir(parents=True, exist_ok=True)
    gpd.GeoDataFrame(
        {"shapeISO": [r[0] for r in rows], "shapeName": [r[1] for r in rows],
         "geometry": [box(i, i, i + 1, i + 1) for i in range(len(rows))]},
        crs="EPSG:4326",
    ).to_file(directory / boundaries.GEOBOUNDARIES_LEVEL_FILE.format(iso3=iso3, level=level), driver="GeoJSON")


def test_the_sources_file_accepts_gb2(tmp_path):
    path = tmp_path / "sources.toml"
    path.write_text('default = "gadm"\n[country]\nPSE = "gb2"\n', encoding="utf-8")
    assert config.load_subdivision_sources(path) == ("gadm", {"PSE": "gb2"})
    assert boundaries.GEOBOUNDARIES_SOURCES == {"gb": 1, "gb2": 2}


def test_a_defective_code_is_rewritten_from_the_value_the_file_writes():
    import pandas as pd

    raw = pd.Series(["PS-GZA*", "PS_JEN", "PS-RBH*", "PS-HBN"])
    assert boundaries.repair_gb_codes(raw, "PSE", 2).tolist() == ["PS-GZA", "PS-JEN", "PS-RBH", "PS-HBN"]
    # Keyed on the file's level: the ADM1 file is not touched.
    assert boundaries.repair_gb_codes(raw, "PSE", 1).tolist() == raw.tolist()


def test_a_repair_raises_once_the_dataset_is_fixed():
    import pandas as pd

    fixed = pd.Series(["PS-GZA", "PS-JEN", "PS-RBH*"])
    with pytest.raises(LookupError, match="GB_CODE_REPAIRS"):
        boundaries.repair_gb_codes(fixed, "PSE", 2)


def test_gb2_reads_the_adm2_file_as_the_first_level(tmp_path, monkeypatch):
    monkeypatch.setattr(boundaries, "GB_CODE_REPAIRS", {("PSE", 2): {"PS-GZA*": "PS-GZA"}})
    _gb_file(tmp_path, "PSE", 2, [("PS-GZA*", "Gaza"), ("PS-HBN", "Hebron")])
    store = boundaries.BoundaryStore(tmp_path, allow_download=False)
    frame = store.admin1_gb2("PSE")
    assert sorted(frame.index) == ["PS-GZA", "PS-HBN"]
    # The ADM2 frame is cached apart from an ADM1 one, which this fixture does not have.
    with pytest.raises(Exception):
        store.admin1_gb("PSE")


def test_the_tier_units_are_gadm_codes_of_their_country():
    # Palestine's two from GADM; the Kurdistan Region, Zanzibar and Vojvodina (ruled 2026-12-15) in test_union_tier.py.
    assert {c: s for c, s in boundaries.TIER_UNITS.items() if c.startswith("PSE")} == \
        {"PSE.1_1": "gadm", "PSE.2_1": "gadm"}
    for code in boundaries.TIER_UNITS:
        assert code not in boundaries.CLAIMANT_UNITS


def test_a_tier_unit_takes_the_third_level_in_its_tag_and_captions():
    gaza = parse_one("PSE.1_1")
    assert notes.card_level(gaza) == notes.OTHER_AREA == "other-area"
    assert notes.card_level(RegionCode(value="PS-GZA", level=Level.ADM1, country="PSE")) == "subdivision"
    assert notes.card_level(parse_one("PSE")) == "country-or-territory"
    assert notes.compose_caption("flag1", "", notes.card_level(gaza)) == \
        '<span class="lvl">Flag of an area within a country</span>'
    assert notes.compose_caption("emblem2", "Seal", "other-area") == \
        '<span class="lvl">Emblem of an area within a country; </span>seal'
    # The old boolean form still reads as before.
    assert notes.level_label("flag2", True) == "Flag of a country or territory"
    assert notes.level_label("emblem1", False) == "Emblem of a subdivision"


def test_a_tier_units_note_is_tagged_other_area():
    record = RegionRecord(code=parse_one("PSE.1_1"), name_en="Gaza", name_native="", category="territory",
                          admin="Palestine", continent="Asia", geometry=Point(34.4, 31.4), sources=["GADM 4.1"])
    note = notes.build_note(record)
    assert "WiF::level::other-area" in note.tags
    assert not any(t.endswith("::level::subdivision") for t in note.tags)


@pytest.mark.skipif(not PSE_ADM2.exists(), reason="geoBoundaries' PSE ADM2 file not downloaded")
def test_palestine_reads_its_16_governorates_and_keeps_its_two_territories():
    store = boundaries.BoundaryStore(DATA, allow_download=False)
    store.subdivision_sources = {"PSE": "gb2"}
    frame = store.admin1_gb2("PSE")
    assert set(frame.index) == GOVERNORATES
    codes = [c.value for c in store.adm1_codes("PSE", "gb2")]
    assert set(codes[:16]) == GOVERNORATES
    assert codes[16:] == ["PSE.1_1", "PSE.2_1"]
    # Neither territory is in the frame the governorates draw as siblings.
    assert not set(boundaries.TIER_UNITS) & set(store.subdivision_frame("PSE").index)


# --- an other-area card is drawn without the subdivisions inside it (ruled 2026-11-16 by Jens Nordmark (@nordmarj)) --

def test_a_tier_unit_is_drawn_apart_from_its_countrys_first_level():
    store = boundaries.BoundaryStore.__new__(boundaries.BoundaryStore)
    store.defunct = {"PRK.14_1": "gadm"}
    gaza = RegionCode(value="PSE.1_1", level=Level.ADM1, country="PSE")
    governorate = RegionCode(value="PS-GZA", level=Level.ADM1, country="PSE")
    assert store.apart_source(gaza) == "gadm"
    assert store.apart_source(RegionCode(value="PRK.14_1", level=Level.ADM1, country="PRK")) == "gadm"
    assert store.apart_source(governorate) is None
    assert store.apart_source(parse_one("PSE")) is None


def _stats(frame, locator="L"):
    return {"frame": frame, "locator": locator}


def test_a_tier_shares_a_base_only_with_its_own_tier_numbered_after_the_first_level():
    from src import sharedmaps

    stats = {"PS-BTH": _stats("F"), "PS-JEM": _stats("F"), "PSE.1_1": _stats("F"), "PSE.2_1": _stats("F")}
    frames = sharedmaps.frames(stats, {c: "PSE" for c in stats}, frozenset())
    assert [(f.name, f.members, f.group) for f in frames] == [
        ("PSE-b1.svg", ("PS-BTH", "PS-JEM"), ""), ("PSE-b2.svg", ("PSE.1_1", "PSE.2_1"), "other-area")]
    asked = sharedmaps.question_frames(frames)
    assert {k: f.name for k, f in asked.items()} == {("PSE", ""): "PSE-b1.svg", ("PSE", "other-area"): "PSE-b2.svg"}
    # A lone tier card forms no base, and the first level's base keeps its number.
    stats["PSE.2_1"] = _stats("G")
    frames = sharedmaps.frames(stats, {c: "PSE" for c in stats}, frozenset())
    assert [(f.name, f.members) for f in frames] == [("PSE-b1.svg", ("PS-BTH", "PS-JEM"))]


def test_a_tiers_question_map_is_named_within_the_grammar():
    from src import media

    assert media.tier_question_basename("PSE") == "PSE-a-q.svg"
    assert media.parse_basename("PSE-a-q.svg") is not None
    assert media.parse_basename(media.question_tile_basename("PSE-a", 3, 1, 2)) is not None
    with pytest.raises(ValueError):
        media.tier_question_basename("PS")


def test_a_tier_unit_has_store_entries_of_its_own():
    from src import prepared

    class Store:
        defunct: dict = {}

        def _country_of(self, value):
            return str(value)[:3]

        def subdivision_source(self, iso3):
            return "gb2"

        def adm1_codes(self, iso3):
            return [RegionCode(value=v, level=Level.ADM1, country=iso3)
                    for v in ("PS-BTH", "PS-GZA", "PSE.1_1", "PSE.2_1")]

        def defunct_codes(self, iso3):
            return []

    store = Store()
    assert [(c.value, s, k) for c, s, k in prepared.apart_entries(store, "PSE")] == [
        ("PSE.1_1", "gadm", "tier"), ("PSE.2_1", "gadm", "tier")]
    assert prepared.apart_entries(store, "MLT") == []


@pytest.mark.skipif(not (DATA / "gadm41_PSE.gpkg").exists() or not PSE_ADM2.exists(),
                    reason="GADM's or geoBoundaries' Palestine not downloaded")
def test_gaza_and_the_west_bank_are_each_others_only_sibling():
    store = boundaries.BoundaryStore(DATA, allow_download=False)
    store.subdivision_sources = {"PSE": "gb2"}
    gaza = RegionCode(value="PSE.1_1", level=Level.ADM1, country="PSE")
    siblings = [frame for frame, role in store.context(gaza) if role == "siblings"]
    assert len(siblings) == 1 and siblings[0]["GID_1"].tolist() == ["PSE.2_1"]
    # A governorate keeps the governorates, and neither territory.
    jem = RegionCode(value="PS-JEM", level=Level.ADM1, country="PSE")
    (governorates,) = [frame for frame, role in store.context(jem) if role == "siblings"]
    assert set(governorates.index) == GOVERNORATES - {"PS-JEM"}
