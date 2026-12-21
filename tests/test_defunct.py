"""Defunct units: a table of their own, left out of the deck (ruled 2026-10-03, src/defunct.py)."""
from __future__ import annotations

import io
from pathlib import Path
from types import SimpleNamespace

import pytest

from src import defunct
from src import datasets

ROOT = Path(__file__).resolve().parents[1]


def _note(code):
    return SimpleNamespace(code=SimpleNamespace(value=code))


def test_a_defunct_unit_is_rendered_but_left_out_of_the_package():
    """Ruled 2026-10-03: keep their media and render their maps, but not in the Anki deck."""
    notes = [_note("LBY.1_1"), _note("LBY.2_1"), _note("LBY")]
    media = [Path(f"build/media/{n}") for n in
             ("LBY.1_1-m.png", "LBY.2_1-m.png", "LBY.2_1-f1.png", "LBY.2_1-f1u.png", "LBY-m.png", "LBY-f1.png")]
    kept, files, left = defunct.for_package(notes, media, {"LBY.2_1"})
    assert [n.code.value for n in kept] == ["LBY.1_1", "LBY"] and left == ["LBY.2_1"]
    assert [f.name for f in files] == ["LBY.1_1-m.png", "LBY-m.png", "LBY-f1.png"]
    assert defunct.for_package(notes, media, set()) == (notes, media, [])


def test_the_build_packages_through_the_defunct_filter():
    source = (ROOT / "src" / "cli.py").read_text(encoding="utf-8")
    package = source.index("write_package(notes, media_paths")
    assert "defunct.for_package(" in source[package - 1500:package]


def test_the_committed_table_reads_and_none_of_its_units_is_still_in_the_master_file():
    from src.notedata import read_table

    # Libya's shabiyat, its first rows, moved back the same day; North Korea's two came on
    # 2026-10-03 with the country's switch to Overture.
    notes = datasets.tables("regions.tsv")
    gone = defunct.codes(notes)
    assert {"PRK.14_1", "PRK.8_1"} <= gone
    _, rows = read_table(notes)
    assert not gone & {r[0] for r in rows}
    # Every row names the dataset that still draws it, and the header leads with the six columns.
    assert set(defunct.drawn_by(notes).values()) <= set(defunct.DATASETS)
    header = (datasets.tables() / defunct.FILE).read_text(encoding="utf-8-sig").splitlines()[0]
    assert tuple(header.split("\t")[:len(defunct.LEAD)]) == defunct.LEAD


def test_a_row_without_a_reason_is_refused(tmp_path):
    path = tmp_path / defunct.FILE
    path.write_text("\t".join(defunct.LEAD) + "\nLBY.1_1\t\t\t\t\tgadm\n", encoding="utf-8")
    with pytest.raises(ValueError):
        defunct.load(path)


@pytest.mark.parametrize("drawn_by", ["", "osm", "GADM"])
def test_a_row_without_a_known_drawing_dataset_is_refused(tmp_path, drawn_by):
    """`defunct_drawn_by` is required: without it a unit whose country moved to a dataset that no
    longer draws it would have no map at all."""
    path = tmp_path / defunct.FILE
    path.write_text("\t".join(defunct.LEAD) + f"\nPRK.14_1\tnever operated\t\t\t\t{drawn_by}\n",
                    encoding="utf-8")
    with pytest.raises(ValueError, match="defunct_drawn_by"):
        defunct.load(path)


def test_drawn_by_reads_the_dataset_beside_the_notes_file(tmp_path):
    (tmp_path / defunct.FILE).write_text(
        "\t".join(defunct.LEAD) + "\nPRK.14_1\tnever operated\tKP-03\t\truled\tgadm\n", encoding="utf-8")
    assert defunct.drawn_by(tmp_path / "regions.tsv") == {"PRK.14_1": "gadm"}
    assert defunct.drawn_by(tmp_path / "elsewhere" / "regions.tsv") == {}


def _store(tmp_path):
    from src.boundaries import BoundaryStore

    return BoundaryStore(tmp_path, allow_download=False, subdivision_sources={"PRK": "ovt", "XYZ": "ovt"},
                         defunct={"PRK.14_1": "gadm", "XY-OLD": "gb"})


def test_a_defunct_unit_is_drawn_by_its_own_dataset_whatever_its_country_uses(tmp_path):
    """Ruled 2026-10-03: North Korea is drawn from Overture, which does not draw the Sinuiju SAR;
    its map is still rendered, from GADM."""
    from src.codes import Level, RegionCode

    store = _store(tmp_path)
    old = RegionCode(value="PRK.14_1", level=Level.ADM1, country="PRK")
    new = RegionCode(value="KP-03", level=Level.ADM1, country="PRK")
    assert store.drawn_by(old) == "gadm" and store.drawn_by(new) == "ovt"
    assert [c.value for c in store.defunct_codes("PRK")] == ["PRK.14_1"]
    assert store.defunct_codes("FIN") == []


def test_the_record_of_a_defunct_unit_comes_from_its_own_dataset(tmp_path, monkeypatch):
    from src.codes import Level, RegionCode

    store = _store(tmp_path)
    for name in ("_admin1_gb_record", "_admin1_ovt_record", "_admin1_ne_record", "_admin1_cod_record"):
        monkeypatch.setattr(store, name, lambda code, name=name: name)
    # An ISO-shaped defunct code drawn by geoBoundaries, in a country now on Overture...
    assert store._adm1_record(RegionCode(value="XY-OLD", level=Level.ADM1, country="XYZ")) == "_admin1_gb_record"
    # ...while its current siblings are still read from Overture.
    assert store._adm1_record(RegionCode(value="XY-01", level=Level.ADM1, country="XYZ")) == "_admin1_ovt_record"

    # A GADM-drawn defunct code reads GADM's frame.
    def gadm(iso3):
        raise LookupError("gadm asked")
    monkeypatch.setattr(store, "adm1", gadm)
    with pytest.raises(LookupError, match="gadm asked"):
        store._adm1_record(RegionCode(value="PRK.14_1", level=Level.ADM1, country="PRK"))


def test_a_defunct_units_siblings_are_its_own_datasets(tmp_path, monkeypatch):
    """Drawn among GADM's units, never among Overture's, which already cover its ground."""
    import geopandas as gpd
    from shapely.geometry import box

    from src.codes import Level, RegionCode

    store = _store(tmp_path)
    gadm = gpd.GeoDataFrame({"GID_1": ["PRK.14_1", "PRK.9_1"]}, geometry=[box(0, 0, 1, 1), box(1, 0, 2, 1)],
                            crs="EPSG:4326").set_index("GID_1", drop=False)
    ovt = gpd.GeoDataFrame(geometry=[box(0, 0, 2, 1)], index=["KP-03"], crs="EPSG:4326")
    world = gpd.GeoDataFrame({"iso3": ["PRK"]}, geometry=[box(0, 0, 2, 1)], crs="EPSG:4326")
    monkeypatch.setattr(store, "adm1", lambda iso3: gadm)
    monkeypatch.setattr(store, "admin1_ovt", lambda iso3: ovt)
    monkeypatch.setattr(store, "countries", lambda: world)
    monkeypatch.setattr(store, "country_geometry", lambda iso3: box(0, 0, 2, 1))
    layers = dict((role, frame) for frame, role in
                  store.context(RegionCode(value="PRK.14_1", level=Level.ADM1, country="PRK")))
    assert list(layers["siblings"]["GID_1"]) == ["PRK.9_1"]
    layers = dict((role, frame) for frame, role in
                  store.context(RegionCode(value="KP-03", level=Level.ADM1, country="PRK")))
    assert list(layers["siblings"].index) == []


def test_a_defunct_units_map_keys_on_the_dataset_that_draws_it(tmp_path, monkeypatch):
    """Its siblings and gap are that dataset's, so its cache key is too; its country's current
    cards keep exactly the key they had."""
    from src import datastamp
    from src.codes import Level, RegionCode

    class Store:
        data_dir = tmp_path
        no_subdivisions: set = set()
        gadm_adm1_stale = {"PRK"}
        defunct = {"PRK.14_1": "gadm"}

        def subdivision_source(self, iso3):
            return "ovt"

        def alpha3_to_alpha2(self):
            return {"PRK": "KP"}

    # Each dataset's country component stands for what that dataset draws today.
    drawn = {"gadm": "gadm today", "ovt": "ovt today"}
    monkeypatch.setattr(datastamp, "country_component",
                        lambda store, cfg, iso3, source=None: f"{iso3} {drawn[source or store.subdivision_source(iso3)]}")
    store = Store()
    old = RegionCode(value="PRK.14_1", level=Level.ADM1, country="PRK")
    new = RegionCode(value="KP-03", level=Level.ADM1, country="PRK")

    def keys():
        stamp = datastamp.DatasetStamp(world="w", _store=store)
        return stamp.key(old), stamp.key(new)

    before = keys()
    assert before == keys() and before[0] != before[1]
    drawn["gadm"] = "gadm redrawn"
    moved = keys()
    assert moved[0] != before[0] and moved[1] == before[1]       # only the defunct card moves with GADM
    drawn["ovt"] = "ovt redrawn"
    redrawn = keys()
    assert redrawn[0] == moved[0] and redrawn[1] != moved[1]    # and only the current ones with Overture


def test_level_one_expands_a_country_with_its_defunct_units(tmp_path):
    """The build renders them (into build/defunct/) with their country; the package leaves them out."""
    from types import SimpleNamespace

    from src import cli
    from src.codes import Level, RegionCode

    store = _store(tmp_path)
    current = [RegionCode(value=f"KP-0{n}", level=Level.ADM1, country="PRK") for n in (1, 2)]
    store.adm1_codes = lambda iso3, source="gadm": list(current)
    cfg = SimpleNamespace(subdivision_source=lambda iso3: "ovt")
    expanded, problems = cli._expand_to_adm1(
        store, [RegionCode(value="PRK", level=Level.COUNTRY, country="PRK")], cfg)
    assert not problems
    assert [c.value for c in expanded] == ["KP-01", "KP-02", "PRK.14_1"]


def test_a_defunct_units_media_has_folders_of_its_own():
    """Ruled 2026-10-03: stored apart, so a later unit given the same code cannot collide with it."""
    assert defunct.build_dir(Path("build/media")) == Path("build/defunct")
    assert defunct.media_dir(datasets.resolve("assets/notes/regions.tsv")) == datasets.REPO / "assets/defunct/media"
    source = (ROOT / "src" / "cli.py").read_text(encoding="utf-8")
    assert "defunct_cache if code.value in gone else cache" in source
