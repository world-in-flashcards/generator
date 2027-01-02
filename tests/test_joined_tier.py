"""Other-area cards that are a dataset's units taken as one (`boundaries.TIER_JOINED`; England's ceremonial counties, ruled
2026-12-29 by Jens Nordmark (@nordmarj), and Bavaria's districts, ruled 2026-12-31): the rows, the frame, the key, the shared
entry and the part they are framed on; and Bavaria's seven as the tables have them."""

import geopandas as gpd
import pytest
import shapely
from shapely.geometry import box
from shapely.ops import unary_union

from src import boundaries, datasets, datastamp, iso3166_2, judgements, keys, mapparts, notes, prepared, secondlevel, sharedmaps
from src.boundaries import Level, RegionCode
from src.judgements import JudgementTableError
from tests.test_units_no_dataset_level_holds import _drawn_store, _tables

ROW = "XX-A\ttier\tovt-union\t{ref}\tAb\t{lon}\t0.5\tshire\twhy"
UNITS = {"XX-A": "ovt-union", "XX-B": "ovt-union"}
JOINED = {"XX-A": ("Ab", "shire", ("a", "b"), 0.5, 0.5), "XX-B": ("Be", "shire", ("c",), 2.5, 0.5)}


def _code(value, country="XXX"):
    return RegionCode(value=value, level=Level.ADM1, country=country)


def test_a_row_names_its_counties_its_point_and_its_category(tmp_path):
    out = judgements.load(_tables(tmp_path, "level0_units.tsv", ROW.format(ref="a, b", lon="0.25")))
    assert out["TIER_UNITS"] == {"XX-A": "ovt-union"}
    assert out["TIER_JOINED"] == {"XX-A": ("Ab", "shire", ("a", "b"), 0.25, 0.5)}


def test_a_row_says_whose_units_it_joins(tmp_path):
    out = judgements.load(_tables(tmp_path, "level0_units.tsv", ROW.format(ref="a", lon="1").replace("ovt-", "gadm-")))
    assert out["TIER_UNITS"] == {"XX-A": "gadm-union"} and out["TIER_JOINED"]["XX-A"][2] == ("a",)
    # Every source's dataset has a reader, and any other word is no such source: its units are refused.
    assert set(judgements.JOINED_SOURCES.values()) <= {dataset for dataset, _level in secondlevel.READERS}
    with pytest.raises(JudgementTableError, match="ref names no member cards"):
        judgements.load(_tables(tmp_path, "level0_units.tsv", ROW.format(ref="a", lon="1").replace("ovt-", "gadm2-")))


@pytest.mark.parametrize("ref, lon", [("-", "1"), ("a,", "1"), ("a,-", "1"), ("a", "-"), ("a,a", "1")])
def test_a_row_that_lacks_a_cell_or_lists_a_county_twice_is_refused(tmp_path, ref, lon):
    with pytest.raises(JudgementTableError, match="XX-A"):
        judgements.load(_tables(tmp_path, "level0_units.tsv", ROW.format(ref=ref, lon=lon)))


def test_two_cards_never_share_a_county(tmp_path):
    rows = ROW.format(ref="a,b", lon="1") + "\n" + ROW.format(ref="c,b", lon="1").replace("XX-A", "XX-B", 1)
    with pytest.raises(JudgementTableError, match=r"b \(XX-A\)"):
        judgements.load(_tables(tmp_path, "level0_units.tsv", rows))


def _store(monkeypatch, joined=JOINED, dataset="ovt", **shapes):
    """`XXX`, five units of a dataset's second level in a row, a to e; `XX-A` is a and b, `XX-B` is c, and `XX-E`, a
    second-level card, is e. GADM's ids say their level."""
    store = _drawn_store(monkeypatch)
    ground = {**{unit: box(i, 0, i + 1, 1) for i, unit in enumerate("abcde")}, **shapes}
    monkeypatch.setattr(boundaries, "gadm_level", lambda _unit: 2)
    ground = {unit: g for unit, g in ground.items() if g is not None}
    frame = gpd.GeoDataFrame({"wikidata": [""] * len(ground)}, geometry=list(ground.values()), index=list(ground),
                             crs="EPSG:4326")
    monkeypatch.setattr(boundaries, "TIER_UNITS", {code: f"{dataset}-union" for code in UNITS})
    monkeypatch.setattr(boundaries, "TIER_JOINED", joined)
    monkeypatch.setattr(store, secondlevel.READERS[(dataset, 2)], lambda _iso3: frame, raising=False)
    monkeypatch.setattr(store, "overture_dir", None, raising=False)
    monkeypatch.setattr(boundaries, "read_division_rows", lambda _ids, _dir: {})
    unit = secondlevel.Unit(code="XX-E", country="XXX", dataset=dataset, level=2, unit="e", parent="XX-Z", category="c",
                            point=(4.5, 0.5))
    monkeypatch.setattr(secondlevel, "of_country", lambda iso3: [unit] if iso3 == "XXX" else [])
    monkeypatch.setattr(store, "record", lambda code: type("R", (), {"geometry": ground["e"]})(), raising=False)
    monkeypatch.setattr(store, "drawn_geometry", lambda code, g: g.difference(box(4.4, 0, 4.6, 1)), raising=False)
    return store


@pytest.mark.parametrize("dataset, credit", [("ovt", boundaries.OVERTURE_ATTRIBUTION), ("gadm", boundaries.GADM_ATTRIBUTION)])
def test_the_units_of_a_card_are_one_ground_and_the_others_one_plain_row(monkeypatch, dataset, credit):
    store = _store(monkeypatch, dataset=dataset)
    frame = store._source_frame("XXX", f"{dataset}-union")
    assert list(frame.index) == list(frame["GID_1"]) == ["XX-A", "XX-B", "XXX-rest"]
    assert frame.geometry["XX-A"].equals(box(0, 0, 2, 1)) and frame.geometry["XX-A"].geom_type == "Polygon"
    # The rest is the dataset's own other units, one of them as its own card draws it, and never the outline.
    assert frame.geometry["XXX-rest"].equals(unary_union([box(3, 0, 4.4, 1), box(4.6, 0, 5, 1)]))
    record = store._adm1_record(_code("XX-A"))
    assert record.geometry.equals(box(0, 0, 2, 1)) and record.sources == [credit]
    assert (record.name_en, record.category, record.admin) == ("Ab", "shire", "Xland")


@pytest.mark.parametrize("shapes, match", [({"b": None}, "XX-A: ovt has no unit b"),
                                           ({"c": box(9, 0, 10, 1)}, "XX-B: its units no longer cover its point")])
def test_a_unit_renumbered_or_redrawn_is_refused(monkeypatch, shapes, match):
    with pytest.raises(LookupError, match=match):
        _store(monkeypatch, **shapes).joined_frame("XXX")


def test_a_countrys_cards_are_joined_from_one_dataset(monkeypatch):
    store = _store(monkeypatch)
    monkeypatch.setattr(boundaries, "TIER_UNITS", {"XX-A": "ovt-union", "XX-B": "gadm-union"})
    with pytest.raises(LookupError, match="from two datasets: gadm-union, ovt-union"):
        store.joined_frame("XXX")


def _by_id(monkeypatch, joined, first="ovt", **divisions):
    """`_store`'s country with Overture divisions of no one level beside its counties, its first level one unit wider."""
    store = _store(monkeypatch, joined=joined)
    monkeypatch.setattr(boundaries, "read_division_rows", lambda ids, _dir: {i: [divisions[i].wkb] for i in ids if i in divisions})
    monkeypatch.setattr(store, "subdivision_source", lambda _iso3: first, raising=False)
    regions = gpd.GeoDataFrame(geometry=[box(0, 0, 6, 1)], index=["XX-1"], crs="EPSG:4326")
    monkeypatch.setattr(store, "admin1_ovt", lambda _iso3: regions, raising=False)
    return store


def test_a_card_may_join_units_of_any_level(monkeypatch):
    # `m` and `n` are municipalities, `c` a county: the rest is the first level's ground, no unit of any one level.
    joined = {"XX-A": ("Ab", "island", ("m", "n"), 0.5, 0.5), "XX-B": ("Be", "island", ("c",), 2.5, 0.5)}
    store = _by_id(monkeypatch, joined, m=box(0, 0, 1, 1), n=box(1, 0, 1.5, 1))
    assert store.joined_level("XXX") == ("ovt", None)
    frame = store.joined_frame("XXX")
    assert list(frame.index) == ["XX-A", "XX-B", "XXX-rest"]
    assert frame.geometry["XX-A"].equals(box(0, 0, 1.5, 1)) and frame.geometry["XX-B"].equals(box(2, 0, 3, 1))
    assert frame.geometry["XXX-rest"].equals(unary_union([box(1.5, 0, 2, 1), box(3, 0, 6, 1)]))


def test_units_of_no_one_level_need_a_first_level_of_the_same_dataset(monkeypatch):
    joined = {"XX-A": ("Ab", "island", ("m",), 0.5, 0.5)}
    with pytest.raises(LookupError, match="its first level is drawn from gb"):
        _by_id(monkeypatch, joined, first="gb", m=box(0, 0, 1, 1)).joined_frame("XXX")
    with pytest.raises(LookupError, match="XX-A: ovt has no unit m"):
        _by_id(monkeypatch, joined).joined_frame("XXX")


def test_two_cards_may_not_hold_one_ground_under_two_ids(monkeypatch):
    # An island and the municipality that covers it are two divisions of one ground.
    joined = {"XX-A": ("Ab", "island", ("m",), 0.5, 0.5), "XX-B": ("Be", "island", ("n",), 0.5, 0.5)}
    with pytest.raises(LookupError, match="XX-B and XX-A hold the same ground"):
        _by_id(monkeypatch, joined, m=box(0, 0, 1, 1), n=box(0, 0, 1, 1)).joined_frame("XXX")


@pytest.mark.parametrize("gid, level", [("DEU.2_1", 1), ("DEU.2.1_1", 2), ("ESP.14.1.1_1", 3), ("GHA.1_2", 1)])
def test_a_gadm_id_says_its_level(gid, level):
    assert boundaries.gadm_level(gid) == level


def test_a_country_with_no_such_card_has_no_such_frame(monkeypatch):
    with pytest.raises(LookupError, match="TIER_JOINED"):
        _store(monkeypatch, joined={}).joined_frame("XXX")


@pytest.mark.parametrize("dataset", ["ovt", "gadm"])
def test_the_key_holds_every_ground_of_the_frame_and_no_release(monkeypatch, dataset):
    def key(**shapes):
        store = _store(monkeypatch, dataset=dataset, **shapes)
        for name, value in (("no_subdivisions", ()), ("gadm_adm1_stale", ()), ("data_dir", ".")):
            monkeypatch.setattr(store, name, value, raising=False)
        return datastamp.country_component(store, None, "XXX", f"{dataset}-union")

    monkeypatch.setattr(datastamp, "_alpha2", lambda *_a: "XX")
    before = key()
    assert key() == before
    assert key(a=box(0, 0, 1, 2)) != before and key(d=box(3, 0, 4, 2)) != before
    from src import overture

    monkeypatch.setattr(overture, "RELEASE", "2099-01-01.0")
    assert key() == before


def test_the_rest_of_the_country_is_drawn_grey_under_the_cards():
    from types import SimpleNamespace

    import numpy as np
    from wif_map import render

    from src import engine

    card = SimpleNamespace(iso3="XXX", pc=SimpleNamespace(siblings=SimpleNamespace(labels=["XX-A", "XX-B", "XXX-rest"])))
    polys, rows = np.array([box(i, 0, i + 1, 1) for i in range(4)], dtype=object), np.array([0, 2, 1, 2])
    grey, cards = engine.Card.rest_apart(card, (render.SIBLINGS, polys, rows, ["k0", "k1", "k2", "k3"]))
    assert grey[0] == render.ANON_PARENT and list(grey[2]) == [2, 2] and grey[3] == ["k1", "k3"]
    assert cards[0] == render.SIBLINGS and list(cards[2]) == [0, 1] and cards[3] == ["k0", "k2"]
    # No other layer is touched, nor a sibling layer with no such row.
    world = (render.WORLD, polys, rows, [])
    assert engine.Card.rest_apart(card, world) == (world,)
    card.pc.siblings.labels = ["XX-A", "XX-B", "XX-C"]
    assert len(engine.Card.rest_apart(card, (render.SIBLINGS, polys, rows, []))) == 1


def _tier_card():
    """Two cards A and B side by side on a coast, the rest of the country east of B, another country west of A, and four
    parts of the gap: between A and the other country, between B and the rest, off A's coast, and between A and B."""
    from types import SimpleNamespace

    import numpy as np
    import shapely
    from wif_map import store

    def layer(labels, grounds):
        _kind, coords, (rings, parts) = shapely.to_ragged_array(np.array(grounds, dtype=object))
        held = store.Parts(coords, rings, parts, np.arange(len(grounds)), np.zeros((len(grounds), 4)))
        return SimpleNamespace(labels=labels, levels={0: held})

    siblings = layer(["XX-A", "XX-B", "XXX-rest"], [box(0, 0, 1, 1), box(1.1, 0, 2, 1), box(2.1, 0, 3, 1)])
    # The country's own row in the world layer covers everything and is dropped, so it counts as no other land.
    world = layer(["XXX", "YYY"], [box(-0.1, -0.1, 3, 1), box(-1, 0, -0.1, 1)])
    gap = [box(-0.1, 0, 0, 1), box(2, 0, 2.1, 1), box(0.2, -0.1, 0.8, 0), box(1, 0, 1.1, 1)]
    return SimpleNamespace(
        entry="XXX-a", iso3="XXX", sc=SimpleNamespace(gap_full=gap),
        pc=SimpleNamespace(siblings=siblings, world_cut=None, world_drop=["XXX"]),
        eng=SimpleNamespace(entries=SimpleNamespace(world=SimpleNamespace(countries=world))))


def test_the_gap_beside_grey_land_is_grey_and_a_coast_between_cards_is_not():
    import numpy as np
    from wif_map import render

    from src import engine, gapstrips

    card = _tier_card()
    assert gapstrips.beside_land(card, [0, 2]) == {0}
    assert gapstrips.beside_land(card, [0, 1, 2, 3]) == {0, 1}
    # Decided once: a part already asked for is not looked at again.
    card.sc.gap_full[0] = None
    assert gapstrips.beside_land(card, [0]) == {0}

    polys, rows = np.array([box(i, 0, i + 1, 1) for i in range(5)], dtype=object), np.array([3, 1, 0, 2, 1])
    cream, grey = engine.Card.gap_beside_land(card, (render.PARENT, polys, rows, ["k0", "k1", "k2", "k3", "k4"]))
    assert cream[0] == render.PARENT and list(cream[2]) == [3, 2] and cream[3] == ["k0", "k3"]
    assert grey[0] == render.ANON_PARENT and list(grey[2]) == [1, 0, 1] and grey[3] == ["k1", "k2", "k4"]


def test_another_countrys_cut_ground_is_other_land_and_its_uncut_row_is_not():
    from types import SimpleNamespace

    from src import gapstrips

    card = _tier_card()
    world = card.eng.entries.world.countries
    # YYY reaches the gap only by its uncut row; the row the entry cuts for this country lies away from it.
    far = _tier_card().eng.entries.world.countries.levels[0]
    far.coords = far.coords - [5.0, 0.0]
    far.part_row = far.part_row * 0
    card.pc.world_cut = SimpleNamespace(labels=["YYY"], levels={0: far})
    assert world.labels == ["XXX", "YYY"]
    assert gapstrips.beside_land(card, [0, 1, 2, 3]) == {1}


def test_they_share_an_entry_and_every_other_area_card_keeps_its_own(monkeypatch):
    monkeypatch.setattr(boundaries, "TIER_JOINED", JOINED)
    assert prepared.tier_entry("XX-A", "XXX") == prepared.tier_entry("XX-B", "XXX") == "XXX-a"
    for code, iso3 in (("PSE.1_1", "PSE"), ("IQ-KR", "IRQ"), ("TZ-ZN", "TZA"), ("RS-VO", "SRB"), ("KN-N", "KNA"),
                       ("SD-ABY", "SDN")):
        assert prepared.tier_entry(code, iso3) == code


# --- the part they are framed on --------------------------------------------------------------------------------------

@pytest.fixture
def parts(monkeypatch):
    units = {"XX-E": secondlevel.Unit(code="XX-E", country="XXX", dataset="ovt", level=2, unit="e", parent="XX-Z",
                                      category="c", point=(4.5, 0.5))}
    monkeypatch.setattr(boundaries, "TIER_JOINED", JOINED)
    monkeypatch.setattr(boundaries, "TIER_UNITS", {**{c: "ovt-union" for c in JOINED}, "XX-V": "ovt-division"})
    monkeypatch.setattr(boundaries, "TIER_DIVISIONS", {"XX-V": ("Vale", "valley", "v")})
    monkeypatch.setattr(secondlevel, "units", lambda: units)
    monkeypatch.setattr(mapparts, "rows", lambda: {"XX-Z": ("XXX", "zed", "main")})
    monkeypatch.setattr(mapparts, "tier_rows", lambda: {"XX-Y": ("XXX", "why", "main", "a")})
    return units


class Ground:
    """The land of the first-level cards Y and Z, of the joined cards A and B and of the lone division V."""

    def __init__(self, **shapes):
        self.shapes = {"XX-Y": box(0, 0, 4, 4), "XX-Z": box(4, 0, 8, 4), "XX-A": box(0, 0, 1, 1), "XX-B": box(2, 0, 3, 1),
                       "XX-V": box(5, 1, 6, 2), **{f"XX-{k}": v for k, v in shapes.items()}}

    def _country_of(self, code):
        return "XXX" if code.startswith("XX-") else None

    def record(self, rc):
        from types import SimpleNamespace

        return SimpleNamespace(geometry=self.shapes[rc.value])

    def drawn_geometry(self, rc, geometry):
        return geometry


def test_a_card_lies_in_the_part_that_holds_its_ground_and_asks_on_that_part(parts):
    store = Ground()
    assert mapparts.tier_homes(store, "XXX") == {"XX-A": ("XXX", "why"), "XX-B": ("XXX", "why")}
    assert mapparts.part_of("XX-A", store) == ("XXX", "why") and mapparts.part_of("XX-E") == ("XXX", "zed")
    assert mapparts.part_of("XX-V", store) is None and mapparts.ground(store, "XX-V") is None
    assert mapparts.tap_map_of("XX-A") is None and mapparts.country_base("XX-A") is None
    assert mapparts.tap_map_of("XX-E") == "XXX-l2" and mapparts.country_base("XX-E") == "XXX-l2-b1.svg"
    with pytest.raises(ValueError, match="needs the store"):
        mapparts.part_of("XX-A")


def test_two_datasets_coasts_keep_a_card_in_its_part_and_a_card_across_an_edge_is_refused(parts):
    assert mapparts.part_of("XX-A", Ground(A=box(-0.05, 0, 1, 1))) == ("XXX", "why")       # 95% of it in the part
    assert mapparts.part_of("XX-A", Ground(A=box(3.95, 0, 5, 1))) is None                    # 5% of it
    with pytest.raises(mapparts.PartsTableError, match="XX-A lies across the edge of XXX's part 'why', which holds 50%"):
        mapparts.tier_homes(Ground(A=box(3, 0, 5, 1)), "XXX")


def test_a_part_with_no_card_of_the_tier_is_refused(parts, monkeypatch):
    monkeypatch.setattr(mapparts, "tier_rows", lambda: {"XX-Y": ("XXX", "why", "main", "a"),
                                                        "XX-Z": ("XXX", "zed", "main", "a2")})
    with pytest.raises(mapparts.PartsTableError, match="no other-area card lies in 'zed'"):
        mapparts.tier_homes(Ground(V=box(10, 0, 11, 1)), "XXX")
    assert mapparts.tier_homes(Ground(), "XXX")["XX-V"] == ("XXX", "zed")


def test_the_tiers_parts_and_the_second_levels_never_meet(parts, monkeypatch):
    """One first-level card in a part of either tier, under one name: each tier's cards keep their own frame."""
    monkeypatch.setattr(mapparts, "rows", lambda: {"XX-Z": ("XXX", "one", "main")})
    store = Ground(V=box(20, 0, 21, 1))
    alone = mapparts.component(store, "XX-E")
    monkeypatch.setattr(mapparts, "tier_rows", lambda: {"XX-Y": ("XXX", "one", "whole", "a"), "XX-Z": ("XXX", "one", "whole", "a")})
    both = Ground(V=box(20, 0, 21, 1))
    assert mapparts.component(both, "XX-A") != mapparts.component(both, "XX-E") == alone
    assert mapparts.ground(both, "XX-A").bounds == (0, 0, 8, 4) and mapparts.ground(both, "XX-E").bounds == (4, 0, 8, 4)
    assert mapparts.ground(both, "XX-Z") is None                                     # nor does the first level


def test_a_row_may_name_the_card_itself(parts, monkeypatch):
    import shapely

    monkeypatch.setattr(mapparts, "tier_rows", lambda: {"XX-V": ("XXX", "vale", "main", "-")})
    store = Ground(V=shapely.union_all([box(5, 1, 6, 2), box(7.9, 1, 8, 1.1)]))
    assert mapparts.tier_homes(store, "XXX") == {"XX-V": ("XXX", "vale")}
    assert mapparts.ground(store, "XX-V").bounds == (5, 1, 8, 2)                      # the renderer frames its largest land


def test_each_part_asks_on_a_map_of_its_own(parts, monkeypatch):
    codes = [_code(c, "XXX") for c in ("XX-A", "XX-B", "XX-V", "XX-Y")]
    assert mapparts.tier_stems(Ground(), codes) == {}                                  # one part, named as the tier is
    split = {"XX-Y": ("XXX", "why", "main", "a"), "XX-Z": ("XXX", "zed", "main", "a2")}
    monkeypatch.setattr(mapparts, "tier_rows", lambda: split)
    stems = mapparts.tier_stems(Ground(B=box(6, 0, 7, 1)), codes)
    assert stems == {"XX-B": "XXX-a2", "XX-V": "XXX-a2"}
    assert sharedmaps.question_stem("XX-A", "XXX", stems) == "XXX-a"
    assert sharedmaps.question_stem("XX-B", "XXX", stems) == "XXX-a2"
    # B and the division V are drawn from frames that do not hold each other, so neither is asked on the other's map.
    assert len({sharedmaps.set_of(c.value, "XXX", stems) for c in codes}) == 4
    monkeypatch.setattr(mapparts, "tier_rows", lambda: {"XX-Y": ("XXX", "why", "main", "-")})
    with pytest.raises(mapparts.PartsTableError, match="'why' holds several cards, so it needs a map"):
        mapparts.tier_stems(Ground(), codes)


def test_a_lone_division_beside_joined_cards_shares_no_base_and_no_question(parts):
    stats = {c: {"frame": "F", "locator": "L"} for c in ("XX-A", "XX-B", "XX-V")}
    frames = sharedmaps.frames(stats, {c: "XXX" for c in stats}, frozenset())
    assert [(f.name, f.members) for f in frames] == [("XXX-b1.svg", ("XX-A", "XX-B"))]
    assert [f.members for f in sharedmaps.question_frames(frames).values()] == [("XX-A", "XX-B")]


def test_two_parts_frames_are_both_asked(parts):
    stats = {"XX-A": "F", "XX-B": "F", "XX-C": "G", "XX-D": "G"}
    stats = {c: {"frame": f, "locator": "L"} for c, f in stats.items()}
    stems = {"XX-C": "XXX-a2", "XX-D": "XXX-a2"}
    import unittest.mock as mock

    with mock.patch.object(boundaries, "TIER_UNITS", {c: "ovt-union" for c in stats}), \
            mock.patch.object(boundaries, "TIER_JOINED", {c: None for c in stats}):
        frames = sharedmaps.frames(stats, {c: "XXX" for c in stats}, frozenset(), stems)
        assert len(sharedmaps.question_frames(frames, stems)) == 2 and len(sharedmaps.question_frames(frames)) == 1


def test_the_tiers_table_is_read_strictly():
    head = "region\tcountry\tpart\tframe\tmap\n"
    read = lambda rows: mapparts.parse(head + rows, "t", mapparts.TIER_COLUMNS)  # noqa: E731
    assert read("XX-Y\tXXX\twhy\twhole\ta\nXX-Z\tXXX\tzed\tmain\ta2\n") == {
        "XX-Y": ("XXX", "why", "whole", "a"), "XX-Z": ("XXX", "zed", "main", "a2")}
    for bad in ("XX-Y\tXXX\twhy\twhole\tb\n", "XX-Y\tXXX\twhy\twhole\ta1\n", "XX-Y\tXXX\twhy\twhole\t\n",
                "XX-Y\tXXX\twhy\tmain\ta\nXX-Z\tXXX\twhy\tmain\ta2\n",
                "XX-Y\tXXX\twhy\tmain\ta\nXX-Z\tXXX\tzed\tmain\ta\n"):
        with pytest.raises(mapparts.PartsTableError):
            read(bad)
    with pytest.raises(mapparts.PartsTableError):
        mapparts.parse("region\tcountry\tpart\tframe\nXX-Y\tXXX\twhy\tmain\n", "t", mapparts.TIER_COLUMNS)


# --- Bavaria's seven districts ----------------------------------------------------------------------------------------

BAVARIA = {"DE-091": 23, "DE-092": 12, "DE-093": 10, "DE-094": 13, "DE-095": 12, "DE-096": 12, "DE-097": 14}
DATA = datasets.path() / "boundaries"


def test_bavarias_districts_are_other_areas_and_germany_has_no_second_level():
    cards = {code: entry for code, entry in boundaries.TIER_JOINED.items() if code.startswith("DE-09")}
    assert {code: len(entry[2]) for code, entry in cards.items()} == BAVARIA
    assert {entry[1] for entry in cards.values()} == {"district"} and all(c in iso3166_2.PROVISIONAL for c in cards)
    assert {boundaries.TIER_UNITS[code] for code in cards} == {"gadm-union"}
    # Germany's districts are free to be a second level: no row of theirs, nor a code that would join them.
    assert not secondlevel.of_country("DEU") and not secondlevel.gaps_of("DEU")
    assert not [unit for country, _dataset, unit in judgements._named_units(None) if country == "DEU"]
    held = {e.code: e for e in keys.load_entities()}
    for code in cards:
        assert held[code].status == keys.LIVE and notes.card_level(_code(code, "DEU")) == notes.OTHER_AREA
        assert sharedmaps.group_of(code) == "other-area" and prepared.tier_entry(code, "DEU") == "DEU-a"
        assert not [row for row in mapparts.tier_rows().values() if row[0] == "DEU"] and mapparts.tap_map_of(code) is None


@pytest.mark.skipif(not (DATA / "gadm41_DEU.gpkg").exists(), reason="GADM's Germany not downloaded")
def test_bavarias_districts_have_their_published_areas_and_make_up_the_state():
    # km2, 1 January 2019 (wiki:de:475@272809145).
    published = {"DE-091": 17529.10, "DE-092": 10325.93, "DE-093": 9690.12, "DE-094": 7231.12, "DE-095": 7243.69,
                 "DE-096": 8530.08, "DE-097": 9991.54}
    store = boundaries.BoundaryStore(DATA, allow_download=False)
    frame = store.joined_frame("DEU").to_crs(6933)
    assert sorted(frame.index) == sorted([*published, "DE-PFA", "DE-WEL", "DE-RHE", "DEU-rest"])
    areas = frame.area / 1e6
    assert all(abs(areas[code] / km2 - 1) < 0.001 for code, km2 in published.items())
    units = store.adm2("DEU").to_crs(6933)
    state = shapely.union_all(units.query("GID_1 == 'DEU.2_1'").geometry)
    assert shapely.union_all(frame.geometry[list(published)]).symmetric_difference(state).area < 1e3      # m2
    assert abs(frame.area.sum() - units.area.sum()) < 1e3                       # no overlap, and no gap but the outline's
    # One main part each: an inner border left standing would show as many parts or many holes.
    assert all(len(g.interiors) <= 1 for code in published for g in shapely.get_parts(frame.geometry[code]))
