"""Every cache key that reads Overture holds what it reads, never the release (ruled 2026-10-22 by Jens Nordmark
(@nordmarj)): a release that leaves a card's data alone leaves its key alone, and one that moves it moves the key.

The panel water and the `overture` panels are held in `test_panel_water.py` and `test_panel_zoom.py`, the agreement's
`ovt` edition in `test_overture_release.py`; these hold the rest: a country drawn from Overture, a level-0 outline,
the Luxor clip and a bank's reef.
"""

from __future__ import annotations

from types import SimpleNamespace

import geopandas as gpd
import pytest
from shapely.geometry import box

from src import boundaries, datastamp, level0, overture
from src.codes import Level, RegionCode

OTHER = "2099-01-01.0"


def _ovt_store(tmp_path, frame):
    return SimpleNamespace(
        data_dir=tmp_path, no_subdivisions=set(), gadm_adm1_stale=set(),
        subdivision_source=lambda iso3: "ovt", alpha3_to_alpha2=lambda: {"FIN": "FI"},
        admin1_ovt=lambda iso3: frame)


def _frame(*shapes):
    return gpd.GeoDataFrame({"code": [f"FI-{i:02d}" for i in range(1, len(shapes) + 1)]}, geometry=list(shapes),
                            crs="EPSG:4326")


def test_an_ovt_country_is_keyed_on_its_regions_and_one_region_moves_every_sibling(tmp_path, monkeypatch):
    regions = _frame(box(20, 60, 21, 61), box(21, 60, 22, 61), box(22, 60, 23, 61))
    first = datastamp.country_component(_ovt_store(tmp_path, regions), None, "FIN")
    monkeypatch.setattr(overture, "RELEASE", OTHER)
    assert datastamp.country_component(_ovt_store(tmp_path, regions), None, "FIN") == first
    # One region redrawn: the component every subdivision card of the country carries moves.
    redrawn = _frame(box(20, 60, 21, 61), box(21, 60, 22.1, 61), box(22.1, 60, 23, 61))
    assert datastamp.country_component(_ovt_store(tmp_path, redrawn), None, "FIN") != first
    # The same polygons read in another order key the same.
    reordered = gpd.GeoDataFrame({"code": ["FI-03", "FI-01", "FI-02"]},
                                 geometry=[box(22, 60, 23, 61), box(20, 60, 21, 61), box(21, 60, 22, 61)],
                                 crs="EPSG:4326")
    assert datastamp.country_component(_ovt_store(tmp_path, reordered), None, "FIN") == first


def test_an_unreadable_ovt_country_still_keys(tmp_path):
    def refuse(iso3):
        raise FileNotFoundError("no Overture mirror")

    store = _ovt_store(tmp_path, None)
    store.admin1_ovt = refuse
    assert datastamp.country_component(store, None, "FIN")


def test_a_level0_outline_from_overture_is_keyed_on_its_rows(tmp_path, monkeypatch):
    rows = {"FI": [b"one", b"two"]}
    monkeypatch.setattr(level0, "_OVT_EDITIONS", {})
    monkeypatch.setattr(level0, "_ovt_rows", lambda data_dir, key: rows[key])
    first = level0.edition("ovt", tmp_path, "FI")
    assert "release" not in first and len(first["rows"]) == 2
    monkeypatch.setattr(overture, "RELEASE", OTHER)
    monkeypatch.setattr(level0, "_OVT_EDITIONS", {})
    assert level0.edition("ovt", tmp_path, "FI") == first
    rows["FI"] = [b"one", b"three"]
    monkeypatch.setattr(level0, "_OVT_EDITIONS", {})
    assert level0.edition("ovt", tmp_path, "FI") != first


def test_the_ground_moved_clip_is_keyed_on_its_polygons(tmp_path, monkeypatch):
    blobs = [b"luxor"]
    monkeypatch.setattr(boundaries, "_GROUND_CLIP_DIGESTS", {})
    monkeypatch.setattr(boundaries, "read_ground_clip_rows", lambda region, overture_dir: list(blobs))
    first = datastamp.gadm_repairs("EGY", tmp_path)
    assert "release" not in first["ground_moved"] and first["ground_moved"]["clips"]
    monkeypatch.setattr(overture, "RELEASE", OTHER)
    monkeypatch.setattr(boundaries, "_GROUND_CLIP_DIGESTS", {})
    assert datastamp.gadm_repairs("EGY", tmp_path) == first
    blobs[:] = [b"luxor, redrawn"]
    monkeypatch.setattr(boundaries, "_GROUND_CLIP_DIGESTS", {})
    assert datastamp.gadm_repairs("EGY", tmp_path) != first
    assert datastamp.gadm_repairs("SWE", tmp_path) == {}


@pytest.mark.parametrize("changes, carries", [("reefs", True), ("dot", False)])
def test_a_banks_reef_is_keyed_on_the_reef_drawn(monkeypatch, changes, carries):
    code = RegionCode(value="BJN", level=Level.COUNTRY, country="BJN")
    reef = [box(-80, 15.8, -79.9, 15.9)]
    store = SimpleNamespace(outlying_cards={"BJN": {"code": "BJN", "changes": changes}},
                            reefs_for=lambda c: reef[0])
    first = datastamp.outlying_component(store, code)
    monkeypatch.setattr(overture, "RELEASE", OTHER)
    assert datastamp.outlying_component(store, code) == first
    reef[0] = box(-80, 15.8, -79.8, 15.9)
    assert (datastamp.outlying_component(store, code) != first) is carries
