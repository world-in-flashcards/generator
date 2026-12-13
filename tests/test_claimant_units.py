"""The claimant-subdivision cards (`boundaries.CLAIMANT_UNITS`), Ukraine's land cut
(`subdivision_land.tsv`) and Western Sahara's whole outline (`boundaries.NE_DISPUTED_OUTLINES`).

Ruled 2026-10-08 by Jens Nordmark (@nordmarj), "all as recommended": a unit the claimant regards as its
own first-level subdivision gets a card under it - Russia's six under GOST 7.67-2024's codes, the PRC's
Taiwan Province under ISO's `CN-TW`, Venezuela's Guayana Esequiba under a minted `VE-GE` - drawn over
the recognised card's ground, which stays as it was.

Pinned here: **the codes and their GUIDs** (a note's GUID is derived from its code, so a code may never
change once a deck carries it), **their freedom from collision** with the register and with every code
their claimant's dataset holds, **the recipes** (each card's ground and its area), **the own ground's
style**, and **that no other card draws one**. The data tests read the real datasets and skip where they
are not there.
"""

from __future__ import annotations

import re
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import Point

from src import boundaries, datastamp, disputed
from wif_map import render
from src.boundaries import CLAIMANT_UNITS, NE_DISPUTED_OUTLINES, BoundaryStore
from src.codes import Level, RegionCode, parse_one
from src.notes import guid_for
from src import datasets

DATA = datasets.path("boundaries")
needs_data = pytest.mark.skipif(
    not ((DATA / "ne_10m_admin_0_countries").exists()
         and (DATA / boundaries.NE_DISPUTED_AREAS).exists()
         and (DATA / boundaries.GEOBOUNDARIES_DIR / "geoBoundaries-UKR-ADM1.geojson").exists()),
    reason="Natural Earth's layers or geoBoundaries' Ukraine not downloaded")

# code -> (claimant, recognised card, recipe, source, ground, GUID). Ruled 2026-10-08 by Jens Nordmark
# (@nordmarj); once a deck carries them, never edit a code or a GUID - a changed one orphans the note.
PINNED = {
    "RU-KRY": ("RUS", "UA-43", "subdivision", "UA-43", "held", "h3>B,:wTfr"),
    "RU-SVS": ("RUS", "UA-40", "subdivision", "UA-40", "held", "GCUlY1-fU{"),
    "RU-DON": ("RUS", "UA-14", "subdivision", "UA-14", "claimed", "mgd&-(@ae["),
    "RU-LUG": ("RUS", "UA-09", "subdivision", "UA-09", "claimed", "G#MlH/;zDg"),
    "RU-ZAP": ("RUS", "UA-23", "subdivision", "UA-23", "claimed", "tpM9bP0b0C"),
    "RU-HRS": ("RUS", "UA-65", "subdivision", "UA-65", "claimed", "bl~Q#4M<_G"),
    "CN-TW": ("CHN", "TWN", "country", "TWN", "claimed", "hB^X:/XPrd"),
    "VE-GE": ("VEN", "GUY", "disputed", "B56", "claimed", "z&r|jeJPo@"),
}


# ---------------------------------------------------------------- identity


def test_the_codes_their_recipes_and_their_guids_are_pinned():
    assert set(CLAIMANT_UNITS) == set(PINNED)
    for code, unit in CLAIMANT_UNITS.items():
        claimant, over, recipe, source, ground, guid = PINNED[code]
        assert (unit.claimant, unit.over, unit.recipe, unit.source, unit.ground) == (
            claimant, over, recipe, source, ground), code
        assert guid_for(code) == guid, code


def test_each_code_parses_as_a_first_level_code_of_its_claimant():
    alpha2 = {"RU": "RUS", "CN": "CHN", "VE": "VEN"}
    for code, unit in CLAIMANT_UNITS.items():
        parsed = parse_one(code, alpha2)
        assert parsed.level is Level.ADM1 and parsed.country == unit.claimant, code


def test_only_taiwan_province_is_the_registers_and_no_code_is_another_units():
    """`CN-TW` is ISO 3166-2:CN's own code; the GOST codes and `VE-GE` are absent from the register, and
    none is a code the project gives another unit (provisional, Overture-assigned or COD-AB's)."""
    import pycountry

    register = {s.code for s in pycountry.subdivisions}
    assert "CN-TW" in register
    for code in set(CLAIMANT_UNITS) - {"CN-TW"}:
        assert code not in register, code
    # Named in PROVISIONAL, as every code the register lacks must be, and never to be replaced there.
    for code in set(CLAIMANT_UNITS) - {"CN-TW"}:
        assert "never replaced" in boundaries.iso3166_2.PROVISIONAL[code], code
    assert "CN-TW" not in boundaries.iso3166_2.PROVISIONAL
    others = {c for c in boundaries.iso3166_2.PROVISIONAL if c not in CLAIMANT_UNITS}
    taken = (others | set(boundaries.iso3166_2.RENAMED)
             | set(boundaries.OVERTURE_ASSIGNED_CODES.values())
             | {v for table in boundaries.CODAB_CODES.values() for v in table.values()})
    assert not set(CLAIMANT_UNITS) & taken
    # GOST's two-letter `RU-KR` is ISO's Karelia: the three-letter forms keep clear of it.
    assert all(re.fullmatch(r"RU-[A-Z]{3}", c) for c in CLAIMANT_UNITS if c.startswith("RU-"))


def test_the_own_ground_styles_agree_between_the_data_and_the_renderer():
    assert {disputed.own_style(g): g for g in ("held", "claimed")} == render.OWN_STYLES
    # Never floored: an own-ground overlay of one square pixel is still drawn.
    from shapely.geometry import box

    tiny = [("RU-SVS", "own-held", box(33.6, 44.6, 33.6001, 44.6001))]
    assert render.overlays_on_canvas(tiny, "EPSG:3857", (3.7e6, 5.55e6, 3.8e6, 5.65e6), 5000.0)
    assert not render.panel_claims(tiny)


def test_the_land_cut_table_reads_like_the_trim_and_needs_its_ruling(tmp_path):
    good = tmp_path / "subdivision_land.tsv"
    good.write_text("country\treason\truled\nUKR\tterritorial sea\truled 2026-10-08 by A Person (@ap)\n",
                    encoding="utf-8")
    assert set(boundaries.load_subdivision_land(good)) == {"UKR"}
    bad = tmp_path / "bad.tsv"
    bad.write_text("country\treason\truled\nUKR\tterritorial sea\tthe agent\n", encoding="utf-8")
    with pytest.raises(ValueError, match="a land cut needs the ruling"):
        boundaries.load_subdivision_land(bad)


# ---------------------------------------------------------------- the data


@pytest.fixture(scope="module")
def store():
    from src.config import RunConfig

    return BoundaryStore.from_config(RunConfig.load(Path("config.toml")), allow_download=False)


def _km2(geometry) -> float:
    return float(gpd.GeoSeries([geometry], crs="EPSG:4326").to_crs("ESRI:54009").area.iloc[0]) / 1e6


@needs_data
def test_each_card_is_its_recipes_ground(store):
    # Mollweide, measured 2026-10-08: the six oblasts cut to land, Taiwan less Kinmen, B56.
    sizes = {"RU-KRY": (25_500, 27_000), "RU-SVS": (850, 1_000), "RU-DON": (26_000, 27_000),
             "RU-LUG": (26_000, 27_200), "RU-ZAP": (26_500, 27_500), "RU-HRS": (25_800, 26_800),
             "CN-TW": (35_800, 36_400), "VE-GE": (140_000, 146_000)}
    for code, unit in CLAIMANT_UNITS.items():
        record = store.record(RegionCode(value=code, level=Level.ADM1, country=unit.claimant))
        assert sizes[code][0] < _km2(record.geometry) < sizes[code][1], code
        assert record.sovereign_code == unit.claimant and record.admin, code
        assert record.geometry.covers(Point(unit.lon, unit.lat)), code
    taiwan = store.record(RegionCode(value="CN-TW", level=Level.ADM1, country="CHN")).geometry
    assert not taiwan.intersects(Point(118.3171, 24.4329).buffer(0.1))          # no Kinmen


@needs_data
def test_the_four_oblasts_disputed_areas_are_the_claimant_cards_own_ground(store):
    """Ruled 2026-10-22 by Jens Nordmark (@nordmarj): each `K`-area of `disputed_areas.tsv` is the oblast card's ground,
    the same polygon the claimant card's recipe draws, so Russia's card hatches exactly what RU-DON shows."""
    from src.boundaries import CARD_DISPUTED_AREAS

    features = store.disputed_features()
    for key, (card, _point) in CARD_DISPUTED_AREAS.items():
        unit = next(v for v, u in CLAIMANT_UNITS.items() if u.over == card)
        assert features[key].symmetric_difference(store.claimant_geometry(unit)).area < 1e-9, key


@needs_data
def test_they_are_their_claimants_first_level_and_in_no_other_cards_world(store):
    for claimant in ("RUS", "CHN", "VEN"):
        codes = [c.value for c in store.adm1_codes(claimant, store.subdivision_source(claimant))]
        mine = sorted(c for c, u in CLAIMANT_UNITS.items() if u.claimant == claimant)
        assert codes[-len(mine):] == mine
        frame = store.subdivision_frame(claimant)
        assert not set(mine) & set(frame.index), claimant
    # A Russian sibling's card draws Russia's own first level and the units Russia holds (2026-10-09), never
    # one it only claims.
    layers = {role: frame for frame, role in store.context(RegionCode(value="RU-MOW", level=Level.ADM1, country="RUS"))}
    assert set(CLAIMANT_UNITS) & set(layers["siblings"].index) == {"RU-KRY", "RU-SVS"}


@needs_data
def test_a_claimant_card_draws_its_own_ground_in_its_style(store):
    for code, unit in CLAIMANT_UNITS.items():
        overlays = store.disputed_overlays(RegionCode(value=code, level=Level.ADM1, country=unit.claimant))
        assert overlays[0].key == code and overlays[0].style == disputed.own_style(unit.ground), code


@needs_data
def test_ukraines_coastal_units_are_cut_to_land_and_the_rest_left_as_they_were(store):
    frame = store.subdivision_frame("UKR")
    cut = {}
    for code in frame.index:
        geometry = frame.loc[code].geometry
        drawn = store.drawn_geometry(RegionCode(value=code, level=Level.ADM1, country="UKR"), geometry)
        if drawn is not geometry:
            cut[code] = (_km2(geometry), _km2(drawn))
    assert set(cut) == {"UA-14", "UA-23", "UA-40", "UA-43", "UA-48", "UA-51", "UA-65"}
    assert 25_500 < cut["UA-43"][1] < 27_000 and cut["UA-43"][0] > 40_000      # Crimea: 26,081 published
    assert 850 < cut["UA-40"][1] < 1_000 and cut["UA-40"][0] > 3_000           # Sevastopol: 864


@needs_data
def test_western_saharas_card_is_the_whole_territory(store):
    record = store.record(parse_one("ESH"))
    assert 265_000 < _km2(record.geometry) < 273_000                          # 266,000 published
    features = store.disputed_features()
    for brk_a3, _lon, _lat in NE_DISPUTED_OUTLINES["ESH"]:
        assert record.geometry.buffer(1e-6).covers(features[brk_a3])
    assert store.country_geometry("ESH").equals(record.geometry)
    # Every other card keeps the countries layer: Morocco with the ground west of the wall, ESH's row
    # the ground east of it, XSH's card that same ground.
    world = store.countries()
    assert world.loc["ESH"].geometry.equals(features["B28"])
    assert world.loc["MAR"].geometry.buffer(1e-6).covers(features["B19"])


@needs_data
def test_a_claimant_cards_key_carries_its_recipe_and_no_other_card_moves(store):
    key = datastamp.claimant_component(store, "RU-KRY")
    assert key and key != datastamp.claimant_component(store, "RU-SVS")
    stamp = datastamp.dataset_stamp(store, None)
    ordinary = RegionCode(value="RU-MOW", level=Level.ADM1, country="RUS")
    before = stamp.key(ordinary)
    assert stamp.key(RegionCode(value="RU-KRY", level=Level.ADM1, country="RUS")) != before
    assert stamp.key(ordinary) == before


@needs_data
def test_a_claimant_card_is_framed_on_its_claimants_ground_and_held_units_are_siblings(store):
    """A claimant card's parent is its claimant's ground with its claimant units (Zaporozhye touches
    neither Russia's outline nor Crimea, so it would otherwise be framed as detached); and the
    units its claimant holds (Crimea, Sevastopol) are siblings on every one of its subdivision cards, the
    claimed ones never. No other country's cards change: Ukraine's keep their own frame."""
    from wif_map import render
    from src.config import RunConfig

    spec = RunConfig.load(Path("config.toml")).spec
    zap = RegionCode(value="RU-ZAP", level=Level.ADM1, country="RUS")
    ground = store.record(zap).geometry
    assert not store.country_geometry("RUS").intersects(ground)
    frame, detached = render.choose_frame(ground, store.parent_geometry(zap), spec)
    assert not detached
    assert store.held_claimant_codes("RUS") == ["RU-KRY", "RU-SVS"]
    assert store.held_claimant_codes("CHN") == [] and store.held_claimant_codes("UKR") == []
    for code in (parse_one("RUS.6_1"), zap):
        layers = {role: frame for frame, role in store.context(code)}
        siblings = set(layers["siblings"].index)
        assert {"RU-KRY", "RU-SVS"} <= siblings, code.value
        assert not {"RU-DON", "RU-LUG", "RU-ZAP", "RU-HRS"} & siblings, code.value
    kry = {role: frame for frame, role in store.context(RegionCode(value="RU-KRY", level=Level.ADM1, country="RUS"))}
    assert "RU-KRY" not in kry["siblings"].index and "RU-SVS" in kry["siblings"].index
    crimea = RegionCode(value="UA-43", level=Level.ADM1, country="UKR")
    ukr = {role: frame for frame, role in store.context(crimea)}
    assert not set(CLAIMANT_UNITS) & set(ukr["siblings"].index)
    # Ukraine's ordinary cards keep their own frame; its claiming units (`disputed_units.tsv`) are framed
    # on its outline with the ground they claim, never on a claimant's ground.
    lviv = RegionCode(value="UA-46", level=Level.ADM1, country="UKR")
    assert store.parent_geometry(lviv).equals(store.country_geometry("UKR"))
    assert store.parent_geometry(crimea).equals(store.claimed_ground("UKR"))
    assert store.claimed_ground("UKR").covers(store.country_geometry("UKR"))
