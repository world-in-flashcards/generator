"""Second-level subdivisions: a fourth level of cards, declared per country by `second_level_units.tsv`
(`src/secondlevel.py`; ruled 2026-12-08 by Jens Nordmark (@nordmarj)), Belgium's ten provinces the pilot."""

from pathlib import Path

import pytest
from shapely.geometry import Point

from src import boundaries, datasets, keys, media, notes, prepared, secondlevel, sharedmaps
from src.boundaries import RegionRecord
from src.codes import Level, RegionCode, parse_one

DATA = datasets.path() / "boundaries"
GADM_BEL = DATA / "gadm41_BEL.gpkg"

# The ten provinces, their first-level card and GADM's unit (ruled 2026-12-08 by Jens Nordmark (@nordmarj)).
PROVINCES = {
    "BE-VAN": ("BE-VLG", "BEL.2.1_1"), "BE-VBR": ("BE-VLG", "BEL.2.4_1"), "BE-VLI": ("BE-VLG", "BEL.2.2_1"),
    "BE-VOV": ("BE-VLG", "BEL.2.3_1"), "BE-VWV": ("BE-VLG", "BEL.2.5_1"), "BE-WBR": ("BE-WAL", "BEL.3.1_1"),
    "BE-WHT": ("BE-WAL", "BEL.3.2_1"), "BE-WLG": ("BE-WAL", "BEL.3.3_1"), "BE-WLX": ("BE-WAL", "BEL.3.4_1"),
    "BE-WNA": ("BE-WAL", "BEL.3.5_1"),
}
# Minted 2026-12-08 by `python -m src.keys --mint`, frozen from then on.
GUIDS = {
    "BE-VAN": ("T004115", "dRHUtEcG<{"), "BE-VBR": ("T004116", "c/VzA^p{uh"), "BE-VLI": ("T004117", "Qaq}RSd4O/"),
    "BE-VOV": ("T004118", "l]Fix^O$}X"), "BE-VWV": ("T004119", "bq6U[GwxoG"), "BE-WBR": ("T004120", "m@(ltgCX=`"),
    "BE-WHT": ("T004121", "H&kwL!kQ|_"), "BE-WLG": ("T004122", ":ycriM7&x"), "BE-WLX": ("T004123", "glvzo8/O)F"),
    "BE-WNA": ("T004124", "q:<^66k.G&"),
}
HEADER = "code\tcountry\tdataset\tlevel\tunit\tparent\tcategory\tlon\tlat\t#why"
GOOD = "BE-VAN\tBEL\tgadm\t2\tBEL.2.1_1\tBE-VLG\tprovince\t4.7643\t51.2526\tjoined on geometry"


def _code(value):
    return RegionCode(value=value, level=Level.ADM1, country="BEL")


# --- the table, read strictly --------------------------------------------------------------------------------------

def test_a_well_formed_row_parses():
    (unit,) = secondlevel.parse(f"{HEADER}\n{GOOD}\n").values()
    assert unit == secondlevel.Unit("BE-VAN", "BEL", "gadm", 2, "BEL.2.1_1", "BE-VLG", "province", (4.7643, 51.2526))


@pytest.mark.parametrize("row, message", [
    ("BE_VAN\tBEL\tgadm\t2\tBEL.2.1_1\tBE-VLG\tprovince\t4.7\t51.2\tx", "not an ISO 3166-2 code"),
    ("BE-VAN\tBE\tgadm\t2\tBEL.2.1_1\tBE-VLG\tprovince\t4.7\t51.2\tx", "not an alpha-3 code"),
    ("BE-VAN\tBEL\tosm\t2\tBEL.2.1_1\tBE-VLG\tprovince\t4.7\t51.2\tx", "dataset 'osm'"),
    ("BE-VAN\tBEL\tgadm\t4\tBEL.2.1_1\tBE-VLG\tprovince\t4.7\t51.2\tx", "no level 4"),
    ("BE-VAN\tBEL\tgadm\t2\t\tBE-VLG\tprovince\t4.7\t51.2\tx", "no dataset unit"),
    ("BE-VAN\tBEL\tgadm\t2\tBEL.2.1_1\tNL-LI\tprovince\t4.7\t51.2\tx", "another country"),
    ("BE-VAN\tBEL\tgadm\t2\tBEL.2.1_1\tBE-VAN\tprovince\t4.7\t51.2\tx", "its own parent"),
    ("BE-VAN\tBEL\tgadm\t2\tBEL.2.1_1\tBE-VLG\tProvince\t4.7\t51.2\tx", "lower-case"),
    ("BE-VAN\tBEL\tgadm\t2\tBEL.2.1_1\tBE-VLG\tprovince\t4.7\t151.2\tx", "not a longitude and latitude"),
    ("BE-VAN\tBEL\tgadm\t2\tBEL.2.1_1\tBE-VLG\tprovince\t4.7\t51.2\t", "no #why"),
])
def test_a_malformed_row_is_refused(row, message):
    with pytest.raises(secondlevel.SecondLevelTableError, match=message):
        secondlevel.parse(f"{HEADER}\n{row}\n")


def test_every_problem_is_reported_at_once_and_contradictions_are_refused():
    rows = [GOOD, GOOD.replace("BE-VAN", "BE-VBR"),                   # the same unit twice
            GOOD.replace("BE-VAN", "BE-VLI").replace("BEL.2.1_1", "BEL.2.2_1").replace("\t2\t", "\t3\t")]
    with pytest.raises(secondlevel.SecondLevelTableError) as caught:
        secondlevel.parse("\n".join([HEADER, *rows]) + "\n")
    text = str(caught.value)
    assert "BEL.2.1_1" in text and "level 3" in text


def test_wrong_columns_and_a_missing_table_are_refused(tmp_path):
    with pytest.raises(secondlevel.SecondLevelTableError, match="columns"):
        secondlevel.parse(HEADER.replace("\tlat", "") + "\n")
    with pytest.raises(secondlevel.SecondLevelTableError):
        secondlevel.load(tmp_path / secondlevel.TABLE)


# --- Belgium's provinces, pinned --------------------------------------------------------------------------------------

def test_the_table_holds_belgiums_ten_provinces():
    units = {code: u for code, u in secondlevel.load().items() if u.country == "BEL"}
    assert {code: (u.parent, u.unit) for code, u in units.items()} == PROVINCES
    assert {(u.country, u.dataset, u.level, u.category) for u in units.values()} == {("BEL", "gadm", 2, "province")}
    assert {parent: codes for parent, codes in secondlevel.parents().items() if parent.startswith("BE-")}         == {"BE-VLG": ["BE-VAN", "BE-VBR", "BE-VLI", "BE-VOV", "BE-VWV"],
            "BE-WAL": ["BE-WBR", "BE-WHT", "BE-WLG", "BE-WLX", "BE-WNA"]}
    # The Brussels-Capital Region belongs to no province, and is no second-level card.
    assert not secondlevel.is_unit("BE-BRU") and secondlevel.region_of("BE-BRU") is None
    assert secondlevel.region_of("BE-VAN") == "BE-VLG" and secondlevel.region_of("BE-VLG") == "BE-VLG"
    assert secondlevel.region_of("NL-LI") is None


def test_the_provinces_keys_and_guids_are_pinned():
    entities = {e.code: e for e in keys.load_entities(keys.ENTITIES_FILE)}
    for code, (key, guid) in GUIDS.items():
        assert (entities[code].key, entities[code].guid, entities[code].status) == (key, guid, "live")
        assert notes.guid_for(_code(code)) == guid
    # Minting reads the table, so a province is a live card before regions.tsv has a row for it.
    assert set(PROVINCES) <= {c for c, s in keys.card_tables().items() if s == keys.LIVE}
    assert keys.kind_and_dataset("BE-VAN", keys.LIVE, keys.Sources()) == ("2", "subdivision", "gadm")


# --- the level, its captions and its tags --------------------------------------------------------------------------

def test_a_province_takes_the_fourth_level_in_its_tag_and_captions():
    van = _code("BE-VAN")
    assert notes.card_level(van) == notes.SECOND_LEVEL == secondlevel.LEVEL_NAME == "second-level-subdivision"
    assert notes.card_level(_code("BE-VLG")) == "subdivision"
    assert notes.compose_caption("flag1", "", notes.card_level(van)) == \
        '<span class="lvl">Flag of a second-level subdivision</span>'
    assert notes.compose_caption("emblem1", "Coat of arms", "second-level-subdivision") == \
        '<span class="lvl">Emblem of a second-level subdivision; </span>coat of arms'
    assert notes.CAPITAL_LEVEL_LABELS[notes.SECOND_LEVEL] == "Capital of a second-level subdivision"


def _record(code, name, category):
    return RegionRecord(code=_code(code), name_en=name, name_native="", category=category, admin="Belgium",
                        continent="Europe", geometry=Point(4.7, 51.2), sources=["GADM 4.1"])


def test_a_province_and_its_first_level_card_share_the_region_tag():
    province = notes.build_note(_record("BE-VAN", "Antwerp", "province"), admin="Belgium", region="Flemish Region")
    assert "WiF::level::second-level-subdivision" in province.tags
    assert "WiF::country::Belgium" in province.tags
    assert "WiF::country::Belgium::Flemish_Region" in province.tags
    assert not any(t == "WiF::level::subdivision" for t in province.tags)
    region = notes.build_note(_record("BE-VLG", "Flemish Region", "region"), admin="Belgium", region="Flemish Region")
    assert "WiF::country::Belgium::Flemish_Region" in region.tags and "WiF::level::subdivision" in region.tags
    # No region, no region tag: every other card's tags are as they were.
    other = notes.build_note(_record("BE-BRU", "Brussels-Capital Region", "region"), admin="Belgium")
    assert not any(t.startswith("WiF::country::Belgium::") for t in other.tags)
    assert notes.region_tag("Belgium", "Région wallonne") == "WiF::country::Belgium::Region_wallonne"


# --- maps: a tier of its own ---------------------------------------------------------------------------------------

def test_a_province_is_drawn_apart_from_its_countrys_first_level():
    store = boundaries.BoundaryStore.__new__(boundaries.BoundaryStore)
    store.defunct = {}
    assert store.apart_source(_code("BE-VAN")) == secondlevel.SOURCE == "level2"
    assert store.apart_source(_code("BE-VLG")) is None
    assert store.apart_source(parse_one("BEL")) is None


def _stats(frame, locator="L"):
    return {"frame": frame, "locator": locator}


def test_the_provinces_share_a_base_named_after_their_tiers_stem():
    # Ruled 2026-12-08 by Jens Nordmark (@nordmarj): a second level's bases are `BEL-l2-b<n>`, numbered within the
    # tier, as its tiles and question map are; the first level keeps `BEL-b1`.
    stats = {"BE-BRU": _stats("F"), "BE-VLG": _stats("F"), "BE-VAN": _stats("F"), "BE-WNA": _stats("F")}
    frames = sharedmaps.frames(stats, {c: "BEL" for c in stats}, frozenset())
    assert [(f.name, f.members, f.group) for f in frames] == [
        ("BEL-b1.svg", ("BE-BRU", "BE-VLG"), ""),
        ("BEL-l2-b1.svg", ("BE-VAN", "BE-WNA"), "second-level-subdivision")]
    asked = sharedmaps.question_frames(frames)
    assert {k: f.name for k, f in asked.items()} == {
        ("BEL", ""): "BEL-b1.svg", ("BEL", "second-level-subdivision"): "BEL-l2-b1.svg"}


def test_a_first_level_frame_added_before_the_tiers_renumbers_no_tier_base():
    stats = {"BE-VAN": _stats("P"), "BE-VBR": _stats("P"), "BE-WHT": _stats("Q"), "BE-WNA": _stats("Q")}
    before = [f.name for f in sharedmaps.frames(stats, {c: "BEL" for c in stats}, frozenset())]
    stats |= {"BE-BRU": _stats("F"), "BE-VLG": _stats("F"), "BE-WAL": _stats("G"), "BE-AAA": _stats("G")}
    after = [f.name for f in sharedmaps.frames(stats, {c: "BEL" for c in stats}, frozenset())]
    assert before == ["BEL-l2-b1.svg", "BEL-l2-b2.svg"]
    assert after == ["BEL-b1.svg", "BEL-b2.svg", "BEL-l2-b1.svg", "BEL-l2-b2.svg"]


def test_the_other_area_tiers_bases_keep_their_names_numbered_after_the_first_levels():
    stats = {"PS-BTH": _stats("F"), "PS-GZA": _stats("F"), "PSE.1_1": _stats("T"), "PSE.2_1": _stats("T")}
    frames = sharedmaps.frames(stats, {c: "PSE" for c in stats}, frozenset())
    assert [(f.name, f.group) for f in frames] == [("PSE-b1.svg", ""), ("PSE-b2.svg", "other-area")]


def test_the_tiers_base_name_and_the_one_parser_of_base_names():
    assert media.base_basename("BEL", 1, "second-level-subdivision") == "BEL-l2-b1.svg"
    assert media.base_basename("BEL", 1) == "BEL-b1.svg"
    assert media.base_basename("PSE", 2, "other-area") == "PSE-b2.svg"     # the other-area tier's shipped names
    assert media.parse_base("NGA-b1.svg") == ("NGA", "NGA", 1)
    assert media.parse_base("PSE-b1.svg") == ("PSE", "PSE", 1)
    assert media.parse_base("BEL-l2-b1.svg") == ("BEL", "BEL-l2", 1)
    assert media.parse_base("MLT-b12.svg") == ("MLT", "MLT", 12)
    assert media.parse_basename("BEL-l2-b3.svg") == ("BEL-l2", media.MAP_BASE_ROLE, 3)
    for name in ("NG-LA-o.svg", "NGA-q.svg", "BEL-l2-q.svg", "M49-011-q.svg", "BEL-x9-b1.svg", "NG-LA-b1.svg"):
        with pytest.raises(ValueError):
            media.parse_base(name)


def test_the_second_levels_question_map_is_named_within_the_grammar():
    assert media.tier_question_basename("BEL", "second-level-subdivision") == "BEL-l2-q.svg"
    assert media.tier_question_basename("PSE") == "PSE-a-q.svg"
    assert media.parse_basename("BEL-l2-q.svg") == ("BEL-l2", media.QUESTION_MAP_ROLE, 1)
    assert media.parse_basename(media.question_tile_basename("BEL-l2", 3, 1, 2))[0] == "BEL-l2"
    with pytest.raises(ValueError):
        media.tier_question_basename("BEL", "subdivision")


def test_a_province_has_store_entries_of_its_own():
    class Store:
        defunct: dict = {}

        def _country_of(self, value):
            return str(value)[:3]

        def defunct_codes(self, iso3):
            return []

    entries = [(c.value, s, k) for c, s, k in prepared.apart_entries(Store(), "BEL")]
    assert entries == [(code, "level2", "second_level") for code in sorted(PROVINCES)]
    assert prepared.apart_entries(Store(), "NLD") == []
    # All ten share one entry, as a first level shares its country's: each is the others' tagged sibling.
    assert prepared.second_level_entry("BEL") == "BEL-l2"
    from src import engine

    host = engine.Engine.__new__(engine.Engine)
    host.lists = type("L", (), {"defunct": set()})()
    assert host.entry_of("BE-VAN", "BEL") == "BEL-l2" and host.entry_of("BE-VLG", "BEL") == "BEL"


@pytest.mark.skipif(not GADM_BEL.exists(), reason="GADM's Belgium not downloaded")
def test_belgiums_store_draws_the_provinces_with_brussels_as_a_gap():
    store = boundaries.BoundaryStore(DATA, allow_download=False)
    frame = store.second_level_frame("BEL")
    assert list(frame.index) == sorted(PROVINCES) and list(frame["GID_1"]) == sorted(PROVINCES)
    assert list(frame["GID_2"]) == [PROVINCES[c][1] for c in sorted(PROVINCES)]
    codes = [c.value for c in store.adm1_codes("BEL", "gadm")]
    assert codes[:3] == ["BE-BRU", "BE-VLG", "BE-WAL"] and codes[3:] == sorted(PROVINCES)
    record = store.record(_code("BE-WLX"))
    assert (record.category, record.admin) == ("province", "Belgium")
    # A province's siblings are the other nine, never the regions; Brussels is the gap, which no province holds.
    van = _code("BE-VAN")
    (siblings,) = [frame for frame, role in store.context(van) if role == "siblings"]
    assert sorted(siblings.index) == sorted(set(PROVINCES) - {"BE-VAN"})
    gap = store.subdivision_gap(van)
    assert gap.covers(Point(4.3517, 50.8503))       # the Grand-Place
    assert not store.subdivision_gap(_code("BE-VLG")).covers(Point(4.3517, 50.8503))


def test_a_provinces_gap_is_drawn_grey_and_every_other_cards_as_before(monkeypatch):
    # Ground no second-level unit holds is a grey gap on their maps (ruled 2026-12-08 by Jens Nordmark (@nordmarj)):
    # the parent gap of a second-level card is drawn as the detached card's gap, in the foreign land's style, its
    # rows and keys unchanged; a first-level card keeps the renderer's layers exactly.
    from src import engine
    from wif_map import render

    layers = [(render.WORLD, "w", 1, 2), (render.PARENT, "g", 3, 4), (render.SIBLINGS, "s", 5, 6)]
    monkeypatch.setattr(engine._engine.Card, "land_layers", lambda self, view, detached=False: list(layers))
    card = engine.Card.__new__(engine.Card)
    card.code, card.card = "BE-VAN", {}
    assert card.land_layers(None) == [(render.WORLD, "w", 1, 2), (render.ANON_PARENT, "g", 3, 4),
                                      (render.SIBLINGS, "s", 5, 6)]
    assert render._context_style(render.ANON_PARENT, render.DEFAULT_SPEC)["facecolor"] == \
        render.DEFAULT_SPEC.context_fill
    for code in ("BE-VLG", "BE-BRU", "BEL", "NL-LI"):
        card.code = code
        assert card.land_layers(None) == layers


@pytest.mark.skipif(not GADM_BEL.exists(), reason="GADM's Belgium not downloaded")
def test_a_unit_no_longer_covering_its_point_stops_the_frame(monkeypatch):
    units = dict(secondlevel.units())
    moved = units["BE-VAN"]
    units["BE-VAN"] = secondlevel.Unit(moved.code, moved.country, moved.dataset, moved.level, moved.unit,
                                       moved.parent, moved.category, (5.9, 49.9))
    monkeypatch.setattr(secondlevel, "units", lambda: units)
    store = boundaries.BoundaryStore(DATA, allow_download=False)
    with pytest.raises(LookupError, match="no longer covers its point"):
        store.second_level_frame("BEL")


# --- the measuring tools' world run ----------------------------------------------------------------------------------

class _WorldStore:
    """The few things `lakesurvey.world_codes` asks of a store: two countries, one with a first level."""

    no_subdivisions = {"LUX"}
    defunct = {}

    def alpha2_to_alpha3(self):
        return {"BE": "BEL", "LU": "LUX"}

    def level0_codes(self):
        return ["BEL", "LUX"]

    def adm1_codes(self, iso3, source):
        return [_code("BE-BRU"), _code("BE-VLG"), _code("BE-WAL")]


class _WorldConfig:
    def subdivision_source(self, iso3):
        return "gadm"


def test_a_world_run_measures_the_second_level_after_the_first():
    """Every list a map rule reads is measured over `lakesurvey.world_codes`: a tier left out of it is a tier no
    list reaches, and its cards then draw as land a lake the same view's first-level cards draw as water."""
    from src import lakesurvey

    codes = [c.value for c in lakesurvey.world_codes(_WorldStore(), _WorldConfig())]
    assert codes == ["BEL", "BE-BRU", "BE-VLG", "BE-WAL", *sorted(PROVINCES), "LUX"]


def test_a_cached_world_list_written_before_a_tier_is_rebuilt(tmp_path, monkeypatch):
    import json

    from src import lakesurvey, overlaycards

    whole = [_code("BE-VLG"), *(_code(code) for code in sorted(PROVINCES))]
    # The table as it stood with Belgium's tier alone: the cards this world list declares.
    monkeypatch.setattr(secondlevel, "units", lambda: dict.fromkeys(PROVINCES))
    monkeypatch.setattr(boundaries, "TIER_UNITS", {})
    monkeypatch.setattr(boundaries.BoundaryStore, "from_config", classmethod(lambda cls, cfg: object()))
    monkeypatch.setattr(lakesurvey, "world_codes", lambda store, cfg: whole)
    cache = tmp_path / "world_codes.json"
    cache.write_text(json.dumps([["BE-VLG", Level.ADM1.value, "BEL"]]), encoding="utf-8")
    assert [c.value for c in overlaycards.world_codes(None, cache)] == [c.value for c in whole]
    # ... and a cache that holds every declared card is read as it is, the store never built.
    monkeypatch.setattr(lakesurvey, "world_codes", lambda store, cfg: pytest.fail("the cache was rebuilt"))
    assert [c.value for c in overlaycards.world_codes(None, cache)] == [c.value for c in whole]
