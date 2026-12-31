"""A country's row of the shared world layer drawn from its own card's outline (`src/neighbouroutlines.py`): which parts
are replaced, that no gap or overlap opens on a border, the list that decides, and the key every map carries."""
from __future__ import annotations

import geopandas as gpd
import pytest
import shapely
from shapely.geometry import MultiPolygon, Point, box

from src import boundaries, datasets, datastamp, neighbouroutlines as no

# Two countries sharing a border at x = 10, XXX with an island and an enclave on YYY's coast (5 to 6, 20 to 21).
MAINLAND, ISLAND, ENCLAVE = box(0, 0, 10, 10), box(-6, 0, -4, 2), box(4, 20, 6, 22)
BESIDE, ACROSS = box(10, 0, 20, 10), box(0, 20, 10, 30).difference(ENCLAVE)
NEW_MAINLAND, NEW_ISLAND, NEW_ENCLAVE, NEW_ISLET = box(0, 0, 11, 10), box(-6, 0, -5, 2), box(4.5, 19.5, 5.5, 21), box(-9, 0, -8, 1)
NEW = MultiPolygon([NEW_MAINLAND, NEW_ISLAND, NEW_ENCLAVE, NEW_ISLET])


def _world(**more):
    rows = {"XXX": MultiPolygon([MAINLAND, ISLAND, ENCLAVE]), "YYY": MultiPolygon([BESIDE, ACROSS]), **more}
    return gpd.GeoDataFrame({"iso3": list(rows)}, geometry=list(rows.values()), index=list(rows), crs="EPSG:4326")


def _reader(neighbour, stage):
    """The card's dataset draws YYY round the new enclave; the sea is south of y = 20."""
    return box(0, 20, 10, 30).difference(NEW_ENCLAVE) if (neighbour, stage) == ("YYY", 0) else None


def test_only_the_parts_that_touch_no_other_country_are_replaced():
    world = _world()
    after = no.replaced(world, "XXX", NEW, (), _reader)
    assert after.geometry["XXX"].equals(MultiPolygon([MAINLAND, ENCLAVE, NEW_ISLAND, NEW_ISLET]))
    assert after.geometry["YYY"].equals(world.geometry["YYY"]) and list(after.index) == ["XXX", "YYY"]


def test_a_named_border_part_is_replaced_with_no_gap_and_no_overlap():
    after = no.replaced(_world(), "XXX", NEW, [(5.0, 20.5)], _reader)
    assert after.geometry["XXX"].equals(MultiPolygon([MAINLAND, NEW_ENCLAVE, NEW_ISLAND, NEW_ISLET]))
    mine, theirs = after.geometry["XXX"], after.geometry["YYY"]
    assert mine.intersection(theirs).area < 1e-9
    assert mine.union(theirs).buffer(1e-9).covers(box(0, 20, 10, 30))        # the ground it leaves is YYY's
    assert not theirs.contains(Point(5, 19.7))


def test_a_crumb_of_the_gap_apart_from_the_neighbour_is_no_island_of_it():
    def reader(neighbour, stage):
        return MultiPolygon([box(4, 21.5, 6, 22), box(5.7, 20.1, 5.8, 20.2)]) if stage == 0 else None

    world = _world(YYY=MultiPolygon([BESIDE, box(0, 22, 10, 30)]))              # the enclave's sides are sea
    theirs = no.replaced(world, "XXX", NEW, [(5.0, 20.5)], reader).geometry["YYY"]
    assert theirs.covers(box(4, 21.5, 6, 22)) and len(shapely.get_parts(theirs)) == 2


def test_a_point_in_no_part_beside_another_country_is_refused():
    for lon, lat in ((50.0, 50.0), (-5.5, 1.0)):                  # the sea, and an island that needs no naming
        with pytest.raises(LookupError, match="touches another country's row"):
            no.replaced(_world(), "XXX", NEW, [(lon, lat)], _reader)
    with pytest.raises(LookupError, match="ZZZ has no row"):
        no.replaced(_world(), "ZZZ", NEW)


def test_a_second_copy_of_a_sovereigns_ground_is_no_neighbour():
    world = _world(XXI=box(-6, 0, -4, 1))
    world["also_own"] = [False, False, True]
    assert no.replaced(world, "XXX", NEW).geometry["XXX"].contains(Point(-8.5, 0.5))
    assert not no.replaced(world, "XXX", NEW).geometry["XXX"].contains(Point(-4.5, 1.5))


def _table(tmp_path, *rows):
    path = tmp_path / no.FILE
    path.write_text("\n".join(["\t".join(no.COLUMNS), *("\t".join(r) for r in rows)]) + "\n", encoding="utf-8")
    return path


def test_the_table_is_read_strictly_and_absent_lists_nothing(tmp_path):
    assert no.load(tmp_path / no.FILE) == {}
    row = ("XXX", "5 20.5; -1 2", "1.0", "2.0", "0.0", "2026-12-28", "why it is listed")
    assert no.points(no.load(_table(tmp_path, row))["XXX"]["border_parts"]) == ((5.0, 20.5), (-1.0, 2.0))
    for bad, said in (((row, row), "listed twice"), ((("XX", *row[1:]),), "not an alpha-3"),
                      ((("XXX", "5", *row[2:]),), "not a `lon lat` point"), (((*row[:-1], " "),), "XXX has no #why")):
        with pytest.raises(ValueError, match=said):
            no.load(_table(tmp_path, *bad))


def _store(monkeypatch, listed):
    store = boundaries.BoundaryStore("nowhere", allow_download=False, neighbour_outlines=listed)
    monkeypatch.setattr(store, "natural_earth_rows", _world, raising=False)
    monkeypatch.setattr(store, "country_geometry", lambda iso3: NEW, raising=False)
    monkeypatch.setattr(store, "neighbour_reader", lambda iso3: _reader, raising=False)
    return store


def test_only_a_listed_row_is_drawn_from_its_card_and_every_maps_key_holds_it(monkeypatch):
    """The world component hashes the rows as drawn, so the list, and an outline that moves, reach every map."""
    plain = _store(monkeypatch, {})
    listed = _store(monkeypatch, {"XXX": {"border_parts": ""}})
    named = _store(monkeypatch, {"XXX": {"border_parts": "5 20.5"}})
    assert plain.countries().geometry["XXX"].equals(_world().geometry["XXX"])
    assert listed.countries().geometry["XXX"].contains(Point(-8.5, 0.5))
    assert listed.natural_earth_geometry("XXX").equals(listed.countries().geometry["XXX"])
    assert len({datastamp.countries_digest(s) for s in (plain, listed, named)}) == 3


@pytest.mark.skipif(not datasets.path("boundaries/ne_10m_admin_0_countries.zip").exists(), reason="no Natural Earth on disk")
def test_ceuta_is_drawn_at_its_own_cards_size_on_moroccos_maps():
    """Natural Earth draws Ceuta at 42.7 km2 against the published 18.5."""
    from pathlib import Path

    from src.config import RunConfig
    from wif_map import render

    store = boundaries.BoundaryStore.from_config(RunConfig.load(Path("config.toml")), allow_download=False)
    if "ESP" not in store.neighbour_outlines:
        pytest.skip("the tables beside this checkout do not list Spain")
    rows, raw, near = store.countries(), store.natural_earth_rows(), box(-5.45, 35.8, -5.2, 36.0)
    assert no.km2(shapely.intersection(raw.geometry["ESP"], near)) > 40
    ceuta, morocco = (shapely.intersection(shapely.make_valid(rows.geometry[c]), near) for c in ("ESP", "MAR"))
    assert 18 < no.km2(ceuta) < 21 and ceuta.intersection(morocco).area < 1e-9
    # A map is centred on the mean of its country's vertices, so the finer borders must not turn Morocco's.
    (was_lon, was_lat), (lon, lat) = (render.spherical_centroid(f.geometry["MAR"]) for f in (raw, rows))
    assert abs(lon - was_lon) < 0.5 and abs(lat - was_lat) < 0.5
    moved = [c for c in rows.index if not rows.geometry[c].equals(raw.geometry[c])]
    assert moved == sorted({"ATA", "MAR", *store.neighbour_outlines}, key=list(rows.index).index)
