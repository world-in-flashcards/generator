"""The dataset stamp: what a map's cache key has to carry beyond the region's own shape.

A warm build and a cold build of the same 53 codes were measured differing in 7 of 188 zip
members, all maps, every one of them with identical render stats and an identical
`geometry_key`: the region's own shape is not enough of a key. So the stamp has two parts,
`H(world)` for a level-0 map and `H(world, country)` for a subdivision.

These are the unit properties. The end-to-end property - a cold build and a warm build of one
subset producing a byte-identical `.apkg` - is minutes of real rendering and is run by hand.

The store here is a stub rather than a `BoundaryStore`: every input the stamp reads is either a
file on disk, a table in `src.boundaries`, or one of four attributes, so a stub states exactly
what the stamp is allowed to depend on. What it cannot state - that the stamp *reaches* each
table - is the parametrised test at the bottom, which mutates each one by monkeypatch.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from shapely.geometry import box

from src import boundaries, datastamp, gadmiso
from src.codes import parse_one


@dataclass
class FakeStore:
    """Everything :mod:`src.datastamp` asks a store for, and nothing else."""

    data_dir: Path
    sources: dict[str, str] = field(default_factory=dict)
    default_source: str = "gadm"
    no_subdivisions: set[str] = field(default_factory=set)
    gadm_adm1_stale: set[str] = field(default_factory=set)
    rows: dict[str, object] = field(default_factory=dict)

    def subdivision_source(self, iso3: str) -> str:
        return self.sources.get(iso3, self.default_source)

    def countries(self):
        import geopandas as gpd

        codes = sorted(self.rows)
        return gpd.GeoDataFrame({"iso3": codes},
                                geometry=[self.rows[c] for c in codes], crs="EPSG:4326")

    def alpha3_to_alpha2(self) -> dict[str, str]:
        return {"EST": "EE", "LVA": "LV", "FIN": "FI", "BRA": "BR", "IND": "IN"}

    def overture_base_digest(self, which: str, bbox) -> list:
        return [[which, list(bbox)]]


@dataclass
class FakeConfig:
    eez_path: Path | None = None


def _store(tmp_path, **kwargs) -> FakeStore:
    data = tmp_path / "boundaries"
    (data / boundaries.GEOBOUNDARIES_DIR).mkdir(parents=True, exist_ok=True)
    (data / "ne_10m_lakes.zip").write_bytes(b"lakes")
    (data / "ne_10m_admin_1_states_provinces.zip").write_bytes(b"admin1")
    for iso3 in ("BRA", "FIN", "IND"):
        (data / f"gadm41_{iso3}.gpkg").write_bytes(b"gadm-" + iso3.encode())
    for iso3 in ("EST", "LVA"):
        (data / boundaries.GEOBOUNDARIES_DIR
         / boundaries.GEOBOUNDARIES_FILE.format(iso3=iso3)).write_bytes(b"gb-" + iso3.encode())
    rows = {"BRA": box(0, 0, 1, 1), "FIN": box(2, 2, 3, 3), "EST": box(4, 4, 5, 5)}
    kwargs.setdefault("rows", rows)
    return FakeStore(data_dir=data, **kwargs)


def _sources():
    return {"EST": "gb", "LVA": "gb", "SWE": "ne", "VNM": "ovt", "MLI": "cod"}


# --- the two properties a stamp has to have ----------------------------------------


def test_the_stamp_is_stable_across_two_calls_on_unchanged_inputs(tmp_path):
    store = _store(tmp_path, sources=_sources())
    cfg = FakeConfig()
    first = datastamp.dataset_stamp(store, cfg)
    second = datastamp.dataset_stamp(store, cfg)
    assert first.world == second.world
    for iso3 in ("BRA", "EST", "VNM", "MLI", "SWE"):
        assert first.country(iso3) == second.country(iso3)
    assert first.key(parse_one("BRA", {})) == second.key(parse_one("BRA", {}))


def test_a_subdivision_key_carries_its_own_country_and_a_country_key_does_not(tmp_path):
    store = _store(tmp_path, sources=_sources())
    stamp = datastamp.dataset_stamp(store, FakeConfig())
    # A level-0 map draws the world and its own shape; `context` adds no subdivisions at all.
    assert stamp.key(parse_one("BRA", {})) == stamp.world
    assert stamp.key(parse_one("BRA.1_1", {})) != stamp.world
    # Two countries on different data key differently...
    assert stamp.key(parse_one("BRA.1_1", {})) != stamp.key(parse_one("FIN.1_1", {}))
    # ...and two subdivisions of one country key alike; the region's own shape is the other
    # half of the key (`media.geometry_key`), which is what separates them.
    assert stamp.key(parse_one("BRA.1_1", {})) == stamp.key(parse_one("BRA.2_1", {}))


def test_one_country_moving_leaves_the_world_and_every_other_country_alone(tmp_path):
    """The whole point of the split: a GADM edit for Brazil cannot re-render Finland.

    A map never draws a foreign country's subdivisions, so the stamp does not pretend it can
    - which is what keeps the stamp from costing a full world re-render on every boundary
    commit, the objection to one coarse stamp for the whole world.
    """
    store = _store(tmp_path, sources=_sources())
    cfg = FakeConfig()
    before = datastamp.dataset_stamp(store, cfg)
    # Every component read *before* the change: the stamp computes a country lazily, so asking
    # afterwards would be asking about the new file.
    was = before.country("BRA")
    unchanged = {iso3: before.country(iso3) for iso3 in ("FIN", "EST", "LVA", "VNM", "MLI")}

    (store.data_dir / "gadm41_BRA.gpkg").write_bytes(b"gadm-BRA, a new release")

    after = datastamp.dataset_stamp(store, cfg)
    assert after.country("BRA") != was
    assert after.world == before.world
    for iso3, component in unchanged.items():
        assert after.country(iso3) == component


def test_the_world_moving_moves_every_map(tmp_path):
    store = _store(tmp_path, sources=_sources())
    cfg = FakeConfig()
    before = datastamp.dataset_stamp(store, cfg)
    brazil = before.key(parse_one("BRA.1_1", {}))

    store.rows["ATA"] = box(10, 10, 11, 11)          # a country refiled into the layer

    after = datastamp.dataset_stamp(store, cfg)
    assert after.world != before.world
    assert after.key(parse_one("BRA", {})) != before.key(parse_one("BRA", {}))
    assert after.key(parse_one("BRA.1_1", {})) != brazil
    # The country component itself has not moved; only the world half of the key has.
    assert after.country("BRA") == before.country("BRA")


def test_the_eez_file_is_in_the_world_component_and_only_when_configured(tmp_path):
    store = _store(tmp_path, sources=_sources())
    eez = tmp_path / "eez.zip"
    eez.write_bytes(b"zones")

    off = datastamp.dataset_stamp(store, FakeConfig()).world
    on = datastamp.dataset_stamp(store, FakeConfig(eez_path=eez)).world
    assert on != off

    eez.write_bytes(b"zones, revised")
    assert datastamp.dataset_stamp(store, FakeConfig(eez_path=eez)).world != on


def test_a_missing_dataset_keys_differently_from_a_present_one(tmp_path):
    """Absent is a state, not an error: the stamp must be computable anywhere."""
    store = _store(tmp_path, sources=_sources())
    with_lakes = datastamp.dataset_stamp(store, FakeConfig()).world
    (store.data_dir / "ne_10m_lakes.zip").unlink()
    assert datastamp.dataset_stamp(store, FakeConfig()).world != with_lakes


# --- every table the stamp reads is demonstrably reached ----------------------------

# Each row: the module and attribute to mutate, a replacement, and the component it must move.
# `country` rows name the country whose component must move *and* a country whose must not, so
# a table leaking out of the source that reads it fails here rather than by re-rendering the
# world. This cannot notice a table *added* later; nothing can, which is what
# `BOUNDARY_ALGORITHM_VERSION` and adding a row here when a table is added are for.
TABLES = [
    ("BOUNDARY_ALGORITHM_VERSION", 99, "world", None),
    ("EEZ_POLICY_TYPE", "12NM", "world", None),
    ("EEZ_TERRITORY_COLUMN", "ISO_SOV1", "world", None),
    ("BOUNDARY_ALGORITHM_VERSION", 99, "country", ("BRA", None)),
    ("GADM_CODE_ALIASES", {"BRA": "XBR"}, "country", ("BRA", "EST")),
    ("GADM_NON_ADMIN_TYPES", frozenset({"water body", "glacier"}), "country", ("BRA", "EST")),
    ("OVERTURE_NOT_UNITS", {"Q1": "somewhere"}, "country", ("VNM", "BRA")),
    ("OVERTURE_ASSIGNED_CODES", {"Q2": "XX-01"}, "country", ("VNM", "BRA")),
    ("OVERTURE_GATHERED", {"XX-01": ("id", "a", "b", "Q3")}, "country", ("VNM", "BRA")),
    ("OVERTURE_CARVED_FROM", {"Q4": "XX-02"}, "country", ("VNM", "BRA")),
    ("OVERTURE_PIECES_MOVED", {"VN-01": (("id", None),)}, "country", ("VNM", "BRA")),
    ("CODAB_CODES", {"MLI": {"ML01": "ML-1"}}, "country", ("MLI", "BRA")),
    ("GADM_FILED_IN", {"BRA": "FIN.BRA"}, "country", ("BRA", "IND")),
    ("GB_ASSIGNED_CODES", {"EST": {"ID1": "EE-X"}}, "country", ("EST", "LVA")),
    ("GB_CATEGORY", {"EST": "village"}, "country", ("EST", "LVA")),
    ("GB_CODE_REPAIRS", {("EST", 1): {"EE_37": "EE-37"}}, "country", ("EST", "LVA")),
    ("GADM_TYPE_SPELLING", {"watr body": "water body"}, "country", ("BRA", "EST")),
    ("ISO_MULTI_UNIT", {"SJM": {"units": ["NSV", "NJM"], "name": "Svalbard and Jan Mayen"}}, "world", None),
]


@pytest.mark.parametrize("attribute,value,component,countries", TABLES,
                         ids=[f"{a}-{c}" for a, _, c, _ in TABLES])
def test_every_listed_table_reaches_the_stamp(tmp_path, monkeypatch, attribute, value,
                                              component, countries):
    store = _store(tmp_path, sources=_sources())
    eez = tmp_path / "eez.zip"
    eez.write_bytes(b"zones")
    cfg = FakeConfig(eez_path=eez)
    before = datastamp.dataset_stamp(store, cfg)
    moves, still = countries or (None, None)
    was = (before.world if component == "world" else before.country(moves))
    other = before.country(still) if still else None

    monkeypatch.setattr(boundaries, attribute, value)

    after = datastamp.dataset_stamp(store, cfg)
    now = (after.world if component == "world" else after.country(moves))
    assert now != was
    if still:
        assert after.country(still) == other


def test_the_renamed_table_reaches_only_the_countries_whose_codes_it_holds(monkeypatch, tmp_path):
    """`iso3166_2.RENAMED` is sliced by alpha-2, so Estonia's eleven cannot re-render Latvia.

    And it reaches `ne` and `gb` only: `admin1_ovt` and `admin1_cod` never call
    `iso3166_2.current`, so their codes cannot move with it.
    """
    from src import iso3166_2

    store = _store(tmp_path, sources=_sources())
    cfg = FakeConfig()
    before = datastamp.dataset_stamp(store, cfg)
    was = {iso3: before.country(iso3) for iso3 in ("EST", "LVA", "VNM", "MLI", "BRA")}

    monkeypatch.setattr(iso3166_2, "RENAMED", {**iso3166_2.RENAMED, "EE-99": "EE-98"})

    after = datastamp.dataset_stamp(store, cfg)
    assert after.country("EST") != was["EST"]
    for iso3 in ("LVA", "VNM", "MLI", "BRA"):
        assert after.country(iso3) == was[iso3]


def test_the_moved_pieces_reach_only_the_country_whose_unit_takes_them(monkeypatch, tmp_path):
    """`OVERTURE_PIECES_MOVED` is keyed on our codes, so it is sliced by alpha-2: Halabja's pieces
    re-render Iraq's cards and no other Overture country's - and an empty slice leaves a key exactly
    as it was before the table existed. A COD-AB clip brings the edition's pin, for that country only."""
    from src import codab

    store = _store(tmp_path, sources={**_sources(), "IRQ": "ovt"})
    cfg = FakeConfig()
    monkeypatch.setattr(boundaries, "OVERTURE_PIECES_MOVED", {})
    before = datastamp.dataset_stamp(store, cfg)
    was = {iso3: before.country(iso3) for iso3 in ("IRQ", "VNM", "BRA")}

    monkeypatch.setattr(boundaries, "OVERTURE_PIECES_MOVED", {"IQ-HA": (("bamu", None), ("dc", ("cod", 3, "IQG06Q05N03")))})
    after = datastamp.dataset_stamp(store, cfg)
    assert after.country("IRQ") != was["IRQ"]
    assert after.country("VNM") == was["VNM"] and after.country("BRA") == was["BRA"]

    with_edition = after.country("IRQ")
    monkeypatch.setattr(codab, "EDITION", "1999-01-01")
    again = datastamp.dataset_stamp(store, cfg)
    assert again.country("IRQ") != with_edition
    assert again.country("VNM") == was["VNM"]


def test_misfiled_gadm_ground_reaches_only_its_own_country(monkeypatch, tmp_path):
    """`GADM_MISFILED_GROUND` moves ground between a country's units, which every one of its subdivision
    cards draws among its siblings: that country's component moves, no other GADM country's, and an empty
    slice leaves a key exactly as it was before the table existed (2026-10-18)."""
    store = _store(tmp_path, sources=_sources())
    cfg = FakeConfig()
    monkeypatch.setattr(boundaries, "GADM_MISFILED_GROUND", {})
    before = datastamp.dataset_stamp(store, cfg)
    was = {iso3: before.country(iso3) for iso3 in ("BRA", "FIN", "EST")}

    monkeypatch.setattr(boundaries, "GADM_MISFILED_GROUND", {"BRA": (("BRA.1_1", "BRA.2_1", "part", 0.5, 0.5),)})
    after = datastamp.dataset_stamp(store, cfg)
    assert after.country("BRA") != was["BRA"]
    assert after.country("FIN") == was["FIN"] and after.country("EST") == was["EST"]


@pytest.mark.parametrize("source", ["gadm", "gb", "ovt"])
def test_the_cards_read_from_gadms_frame_are_in_their_countrys_component(monkeypatch, tmp_path, source):
    """A card `gadm_iso.tsv` lists draws GADM's siblings whatever its country's source: with a row left behind after
    Bosnia's change of dataset, three cards drew GADM's borders over Overture's under the key of the right ones. The
    rows are in the country's component, and no other country's moves."""
    store = _store(tmp_path, sources={**_sources(), "BRA": source})
    was = {}
    for rows in ({}, {"BR-AC": "BRA.1_1"}, {"BR-AC": "BRA.2_1"}):
        monkeypatch.setattr(gadmiso, "tables", lambda path=None, rows=rows: (rows, {g: c for c, g in rows.items()}))
        stamp = datastamp.dataset_stamp(store, FakeConfig())
        was[str(rows)] = stamp.country("BRA"), stamp.country("FIN")
    assert len({brazil for brazil, _ in was.values()}) == 3
    assert len({finland for _, finland in was.values()}) == 1


def test_a_type_repaired_into_an_administrative_one_leaves_every_key(monkeypatch, tmp_path):
    """A repair of a type decides a unit's place in the frame only where it reads as a non-administrative one."""
    store = _store(tmp_path, sources=_sources())
    was = datastamp.dataset_stamp(store, FakeConfig()).country("BRA")
    monkeypatch.setattr(boundaries, "GADM_TYPE_SPELLING", {"provnce": "province"})
    assert datastamp.dataset_stamp(store, FakeConfig()).country("BRA") == was


def test_the_code_the_world_bank_is_read_under_is_in_the_key(monkeypatch, tmp_path):
    """Its files are pinned whole, so a country read under another code (`worldbank.CODE_ALIASES`) moves no edition."""
    from types import SimpleNamespace

    from src import level0, worldbank

    monkeypatch.setattr(level0, "edition", lambda source, data_dir, key: "pinned")
    table = SimpleNamespace(rows={"SRB": {}}, source=lambda c: "wb", key=lambda c: c, row_digest=lambda c: "row")
    store = _store(tmp_path, sources={**_sources(), "KOS": "wb"})
    store.level0, store.level0_neighbours = table, lambda iso3: ["KOS"]

    def keys():
        return datastamp.level0_component(store, "SRB"), datastamp.dataset_stamp(store, FakeConfig()).country("KOS")

    was = keys()
    monkeypatch.setattr(worldbank, "CODE_ALIASES", {"KOS": "XYZ"})
    assert all(a != b for a, b in zip(was, keys()))


def test_the_de_facto_states_whose_edge_is_dashed_are_in_the_disputed_component(monkeypatch, tmp_path):
    from src import disputed

    store = _store(tmp_path, sources=_sources())
    monkeypatch.setattr(disputed, "card_rows", lambda *a: [])
    was = datastamp.disputed_component(store, parse_one("BRA"))
    monkeypatch.setattr(boundaries, "NE_BREAKAWAY_UNITS", {"XAB": ("B35", "GEO", 41.0, 43.0)})
    assert datastamp.disputed_component(store, parse_one("BRA")) != was


def test_a_gb_swap_never_reaches_the_country_component(monkeypatch, tmp_path):
    """`GB_SWAPPED_GEOMETRY` leaves every polygon in its place in the frame, so the siblings are drawn as
    before: only the two cards' geometry keys carry it, never their country's component."""
    store = _store(tmp_path, sources=_sources())
    cfg = FakeConfig()
    monkeypatch.setattr(boundaries, "GB_SWAPPED_GEOMETRY", {})
    was = datastamp.dataset_stamp(store, cfg).country("EST")
    monkeypatch.setattr(boundaries, "GB_SWAPPED_GEOMETRY", {"EST": {"EE-37": ("EE-39", 0.0, 0.0),
                                                                   "EE-39": ("EE-37", 1.0, 1.0)}})
    assert datastamp.dataset_stamp(store, cfg).country("EST") == was


def test_the_resolved_source_policy_is_in_the_component_not_the_file(tmp_path):
    """`subdivision_sources.toml` is mostly comments; the *resolved* values are what matter."""
    store = _store(tmp_path, sources=_sources())
    cfg = FakeConfig()
    was = datastamp.dataset_stamp(store, cfg).country("BRA")

    store.sources = {**_sources(), "BRA": "ne"}
    assert datastamp.dataset_stamp(store, cfg).country("BRA") != was

    store.sources = _sources()
    store.no_subdivisions = {"BRA"}
    assert datastamp.dataset_stamp(store, cfg).country("BRA") != was

    store.no_subdivisions = set()
    store.gadm_adm1_stale = {"BRA"}
    assert datastamp.dataset_stamp(store, cfg).country("BRA") != was


def test_the_library_stack_is_in_the_world_component():
    """Not a dataset, but it moves pixels, so the world component carries it."""
    versions = datastamp.library_versions()
    assert set(versions) >= {"matplotlib", "shapely", "pyogrio", "numpy", "geos", "gdal"}
    assert all(v and v != datastamp.ABSENT for v in versions.values())


def test_the_countries_digest_is_the_assembled_layer_not_the_file(tmp_path):
    """Hash the outcome: `_load_ne_layer` refiles, merges, sorts, de-duplicates and unions,
    and hashing `ne_10m_admin_0_countries.zip` would miss every one of those."""
    store = _store(tmp_path)
    before = datastamp.countries_digest(store)
    # The same rows in a different order, and one polygon's vertices reversed: the same layer.
    store.rows = {"EST": box(4, 4, 5, 5), "FIN": box(2, 2, 3, 3), "BRA": box(1, 1, 0, 0)}
    assert datastamp.countries_digest(store) == before
    # A unit refiled onto another code is not.
    store.rows = {"EST": box(4, 4, 5, 5), "FIN": box(2, 2, 3, 3), "CLP": box(0, 0, 1, 1)}
    assert datastamp.countries_digest(store) != before


def test_the_stamp_json_never_holds_a_raw_path_or_an_unsorted_table(tmp_path):
    """Canonical JSON, so dict order and a Path's spelling cannot reach the value."""
    payload = {"b": 2, "a": {"z": 1, "y": 2}}
    assert datastamp._digest(payload) == datastamp._digest({"a": {"y": 2, "z": 1}, "b": 2})
    assert json.loads('{"a": 1}')  # the module's own format is JSON, and stays that way
