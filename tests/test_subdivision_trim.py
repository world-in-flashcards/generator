"""A country's subdivisions drawn clipped to its own country card's outline (`subdivision_trim.tsv`).

Ruled 2026-10-03 by Jens Nordmark (@nordmarj) for South Sudan: its states and administrative areas
are drawn from Overture, which draws the country's claims - Kafia Kingi, which Sudan's Natural Earth
card holds - while South Sudan's own card stays Natural Earth. **A list, never a rule for
every country**: a world-wide clip would cut every finer dataset's coast back to Natural Earth's.
Only the drawing is clipped; the record, every report and the geometry key keep the dataset's polygon.
"""

from dataclasses import dataclass, field
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import Point, box

from src import boundaries, datastamp
from src.boundaries import BoundaryStore
from src.codes import Level, RegionCode
from src import datasets

TABLE = datasets.resolve("assets/notes/subdivision_trim.tsv")
HEADER = "country\treason\truled\n"
RULED = "ruled 2026-10-03 by Jens Nordmark (@nordmarj)"


def _write(tmp_path, text):
    path = tmp_path / "subdivision_trim.tsv"
    path.write_text(text, encoding="utf-8")
    return path


# --- the table -----------------------------------------------------------------------------------


def test_an_absent_table_clips_nothing(tmp_path):
    assert boundaries.load_subdivision_trim(tmp_path / "nope.tsv") == {}


def test_a_row_must_name_its_country_its_reason_and_the_ruling(tmp_path):
    path = _write(tmp_path, HEADER
                  + f"SSD\tclaims\t{RULED}\n"
                  + f"SSD\tclaims\t{RULED}\n"                 # twice
                  + f"SS\tclaims\t{RULED}\n"                  # not an alpha-3
                  + f"IRQ\t\t{RULED}\n"                       # no reason
                  + "SDN\tclaims\tthe agent thought so\n")    # no ruling
    with pytest.raises(ValueError) as exc:
        boundaries.load_subdivision_trim(path)
    text = str(exc.value)
    for expected in ("SSD is listed twice", "'SS' is not an alpha-3", "IRQ has no reason",
                     "SDN ruled 'the agent thought so' does not read"):
        assert expected in text


def test_a_piece_the_clip_cuts_off_is_dropped_and_an_island_stays():
    """Ruled 2026-10-03 by Jens Nordmark (@nordmarj), "drop the Ruweng fragment": of each part of the
    unit only the largest piece the clip leaves is drawn."""
    from shapely.geometry import MultiPolygon

    unit = MultiPolygon([box(0, 0, 10, 2), box(20, 0, 21, 1)])            # a mainland and an island
    outline = box(-1, -1, 30, 3).difference(box(1, -1, 1.5, 3))            # cuts a sliver off the mainland
    clipped = unit.intersection(outline)
    kept = boundaries._without_cut_off(unit, clipped)
    assert len(getattr(clipped, "geoms", [clipped])) == 3
    assert {round(p.area, 3) for p in kept.geoms} == {17.0, 1.0}          # the cut-off 0..1 strip is gone


def test_a_missing_column_is_refused(tmp_path):
    with pytest.raises(ValueError, match="missing column"):
        boundaries.load_subdivision_trim(_write(tmp_path, "country\treason\nSSD\tr\n"))


def test_the_committed_table_lists_south_sudan_on_the_owners_ruling():
    rows = boundaries.load_subdivision_trim(TABLE)
    assert "SSD" in rows
    assert "Jens Nordmark (@nordmarj)" in rows["SSD"]["ruled"]
    assert "Kafia Kingi" in rows["SSD"]["reason"]
    # A list, not a rule: a handful of countries at most, never the world.
    assert len(rows) < 20


# --- the clip, on synthetic data -------------------------------------------------------------------


def _store(tmp_path, listed=("AAA",)):
    """Country AAA's card is the unit square; its dataset draws AAA.1_1 reaching over the border to
    x = 1.5 (a claim), and AAA.2_1 inside it."""
    store = BoundaryStore(tmp_path, subdivision_trim={c: {"country": c, "reason": "r", "ruled": RULED}
                                                      for c in listed})
    outline = box(0.0, 0.0, 1.0, 1.0)
    store.country_geometry = lambda iso3: outline if iso3 == "AAA" else box(5, 5, 6, 6)
    frame = gpd.GeoDataFrame({"GID_1": ["AAA.1_1", "AAA.2_1"]},
                             geometry=[box(0.0, 0.0, 1.5, 0.5), box(0.0, 0.5, 1.0, 1.0)],
                             crs="EPSG:4326").set_index("GID_1", drop=False)
    return store, frame, outline


def test_a_listed_countrys_subdivision_is_clipped_to_the_country_card():
    store, frame, outline = _store(Path("."))
    before = frame.loc["AAA.1_1"].geometry
    code = RegionCode("AAA.1_1", Level.ADM1, "AAA")
    after = store.drawn_geometry(code, before)
    assert not after.contains(Point(1.25, 0.25))             # the claim beyond the card's outline
    assert after.contains(Point(0.5, 0.25))
    assert after.area == pytest.approx(0.5)
    assert before.contains(Point(1.25, 0.25))                # the dataset's polygon is not edited
    # A unit wholly inside the outline keeps its ground.
    inside = frame.loc["AAA.2_1"].geometry
    assert store.drawn_geometry(RegionCode("AAA.2_1", Level.ADM1, "AAA"), inside).area == pytest.approx(inside.area)


def test_an_unlisted_country_is_untouched(tmp_path):
    store, frame, _ = _store(tmp_path, listed=("BBB",))
    geometry = frame.loc["AAA.1_1"].geometry
    assert store.drawn_geometry(RegionCode("AAA.1_1", Level.ADM1, "AAA"), geometry) is geometry
    assert store._drawn_frame(frame, "AAA") is frame
    # A bare store - every report's - clips nothing.
    bare = BoundaryStore(tmp_path)
    assert bare.trimmed_geometry(RegionCode("AAA.1_1", Level.ADM1, "AAA"), geometry) is geometry


def test_a_country_card_is_never_clipped(tmp_path):
    store, frame, _ = _store(tmp_path)
    geometry = box(0.0, 0.0, 2.0, 2.0)
    assert store.trimmed_geometry(RegionCode("AAA", Level.COUNTRY, "AAA"), geometry) is geometry


def test_the_siblings_layer_carries_the_clip(tmp_path):
    store, frame, _ = _store(tmp_path)
    drawn = store._drawn_frame(frame, "AAA")
    assert not drawn.loc["AAA.1_1"].geometry.contains(Point(1.25, 0.25))
    assert store._drawn_frame(frame, "AAA") is drawn         # one object, card after card
    assert frame.loc["AAA.1_1"].geometry.contains(Point(1.25, 0.25))


def test_a_unit_wholly_outside_the_outline_is_refused(tmp_path):
    store, _, _ = _store(tmp_path)
    with pytest.raises(LookupError, match="wholly outside"):
        store.trimmed_geometry(RegionCode("AAA.3_1", Level.ADM1, "AAA"), box(3.0, 3.0, 4.0, 4.0))


# --- the cache key: the listed country's subdivision cards move, nothing else -----------------------


@dataclass
class StampStore:
    data_dir: Path
    subdivision_trim: dict = field(default_factory=dict)
    eez_path: Path | None = None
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
    store = StampStore(tmp_path, subdivision_trim=rows)
    stamp = datastamp.DatasetStamp(world="w", _store=store, _cfg=None)
    codes = [RegionCode("AAA", Level.COUNTRY, "AAA"), RegionCode("AAA.1_1", Level.ADM1, "AAA"),
             RegionCode("AAA.2_1", Level.ADM1, "AAA"), RegionCode("BBB.1_1", Level.ADM1, "BBB")]
    return {c.value: stamp.key(c) for c in codes}


def test_only_the_listed_countrys_subdivision_cards_change_key(tmp_path):
    row = {"country": "AAA", "reason": "claims", "ruled": RULED}
    before = _keys(tmp_path, {})
    after = _keys(tmp_path, {"AAA": row})
    assert after["AAA.1_1"] != before["AAA.1_1"]
    assert after["AAA.2_1"] != before["AAA.2_1"]
    assert after["AAA"] == before["AAA"]                 # the country card is the outline, not clipped
    assert after["BBB.1_1"] == before["BBB.1_1"]
    edited = _keys(tmp_path, {"AAA": dict(row, reason="another reason")})
    assert edited["AAA.1_1"] != after["AAA.1_1"] and edited["BBB.1_1"] == before["BBB.1_1"]


# --- the country the ruling was made on ------------------------------------------------------------


def test_south_sudan_is_drawn_without_kafia_kingi():
    from src.config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    if cfg.subdivision_sources.get("SSD") != "ovt":
        pytest.skip("South Sudan is not drawn from Overture in this configuration")
    store = BoundaryStore.from_config(cfg, allow_download=False)
    try:
        frame = store.subdivision_frame("SSD")
    except (FileNotFoundError, LookupError):
        pytest.skip("the Overture mirror is not on disk")
    western = RegionCode("SS-BW", Level.ADM1, "SSD")
    kafia_kingi = Point(24.148, 9.26)
    record = store.record(western)
    assert record.geometry.contains(kafia_kingi)         # Overture draws the claim, every report keeps it
    assert not store.drawn_geometry(western, record.geometry).contains(kafia_kingi)
    siblings = next(f for f, role in store.context(RegionCode("SS-WR", Level.ADM1, "SSD")) if role == "siblings")
    assert not siblings.loc["SS-BW"].geometry.contains(kafia_kingi)
    # Sudan's card, drawn by Natural Earth, holds it; South Sudan's does not.
    assert store.record(RegionCode("SDN", Level.COUNTRY, "SDN")).geometry.contains(kafia_kingi)
    assert not store.record(RegionCode("SSD", Level.COUNTRY, "SSD")).geometry.contains(kafia_kingi)
    assert {"SS-GP", "SS-RW"} <= set(frame.index)
