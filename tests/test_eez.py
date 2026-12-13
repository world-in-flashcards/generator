"""Exclusive economic zones: reading the dataset, and deciding when to draw waters."""

import geopandas as gpd
import pytest
from shapely.geometry import box

from src.boundaries import EEZ_TERRITORY_COLUMN, BoundaryStore, load_disputed_seas
from src.workers import eez_for as _eez_for
from src.codes import parse_one
from src.config import RunConfig
from src import datasets


def write_eez(tmp_path, rows):
    gdf = gpd.GeoDataFrame(rows, crs="EPSG:4326")
    path = tmp_path / "eez_v12_lowres.gpkg"
    gdf.to_file(path, driver="GPKG", engine="pyogrio")
    return path


def sample(tmp_path):
    return write_eez(
        tmp_path,
        {
            "ISO_TER1": ["KIR", "KIR", "KIR", "FIN"],
            "POL_TYPE": ["200NM", "200NM", "Overlapping claim", "200NM"],
            "AREA_KM2": [1000.0, 2000.0, 500.0, 80.0],
            "geometry": [
                box(0, 0, 1, 1),
                box(4, 0, 5, 1),
                box(9, 9, 10, 10),
                box(20, 60, 21, 61),
            ],
        },
    )


def test_a_territorys_zones_are_unioned(tmp_path):
    store = BoundaryStore(tmp_path, eez_path=sample(tmp_path))
    geometry = store.eez_geometry("KIR")
    # Two disjoint 200NM zones, so a multipart result...
    assert len(list(geometry.geoms)) == 2
    # ...and the overlapping claim is not among them.
    assert not geometry.intersects(box(9, 9, 10, 10))


def test_contested_water_is_never_attributed_to_one_country(tmp_path):
    store = BoundaryStore(tmp_path, eez_path=sample(tmp_path))
    assert store.eez_area_km2("KIR") == 3000.0  # 1000 + 2000, not the 500 claim


def test_unknown_territory_has_no_waters(tmp_path):
    store = BoundaryStore(tmp_path, eez_path=sample(tmp_path))
    assert store.eez_geometry("NOR") is None


def contested(tmp_path):
    return write_eez(
        tmp_path,
        {
            "MRGID": [1, 2, 3, 4],
            "ISO_TER1": ["KIR", "FIN", None, "FIN"],
            "POL_TYPE": ["200NM", "200NM", "Overlapping claim", "Joint regime"],
            "AREA_KM2": [1000.0, 80.0, 500.0, 40.0],
            "geometry": [box(0, 0, 1, 1), box(20, 60, 21, 61), box(9, 9, 10, 10), box(21, 60, 22, 61)],
        },
    )


def seas(path, rows):
    path.write_text("mrgid\tgeoname\tpol_type\theld_by\tcase\tland_key\tchecked\tsource\t#note\n"
                    + "".join("\t".join(r) + "\n" for r in rows), encoding="utf-8")
    return load_disputed_seas(path)


HELD = [("3", "an islet", "Overlapping claim", "KIR", "held", "-", "-", "-", ""),
        ("4", "a joint zone", "Joint regime", "FIN, SWE", "joint", "-", "-", "-", "")]


def test_a_contested_sea_joins_the_waters_of_the_card_that_holds_it(tmp_path):
    # Ruled 2026-11-12 by Jens Nordmark (@nordmarj): the holder's card, as on land; a joint regime on both parties'.
    store = BoundaryStore(tmp_path, eez_path=contested(tmp_path), disputed_seas=seas(tmp_path / "s.tsv", HELD))
    assert store.eez_geometry("KIR").intersects(box(9.5, 9.5, 9.6, 9.6))
    assert store.eez_geometry("FIN").intersects(box(21.5, 60.5, 21.6, 60.6))
    assert store.eez_geometry("SWE").equals(box(21, 60, 22, 61))
    assert not store.eez_geometry("FIN").intersects(box(9.5, 9.5, 9.6, 9.6))
    # The zone layer every card draws its maritime borders from stays the 200NM rows.
    assert sorted(store.eez()["MRGID"]) == [1, 2]


def test_a_contested_sea_no_one_holds_is_on_no_card(tmp_path):
    rows = [HELD[0][:3] + ("-", "none") + HELD[0][5:], HELD[1]]
    store = BoundaryStore(tmp_path, eez_path=contested(tmp_path), disputed_seas=seas(tmp_path / "s.tsv", rows))
    assert not store.eez_geometry("KIR").intersects(box(9.5, 9.5, 9.6, 9.6))


def test_a_contested_sea_the_table_does_not_answer_stops_the_run(tmp_path):
    store = BoundaryStore(tmp_path, eez_path=contested(tmp_path), disputed_seas=seas(tmp_path / "s.tsv", HELD[:1]))
    with pytest.raises(LookupError, match="MRGID 4"):
        store.eez_geometry("KIR")
    retyped = [HELD[0][:2] + ("Joint regime",) + HELD[0][3:], HELD[1]]
    store = BoundaryStore(tmp_path, eez_path=contested(tmp_path), disputed_seas=seas(tmp_path / "t.tsv", retyped))
    with pytest.raises(LookupError, match="ruled it as 'Joint regime'"):
        store.eez_geometry("KIR")


@pytest.mark.parametrize("row", [
    ("x", "a", "Overlapping claim", "KIR", "held", "-", "-", "-", ""),
    ("3", "a", "Overlapping claim", "KIR", "owned", "-", "-", "-", ""),
    ("3", "a", "Overlapping claim", "Kiribati", "held", "-", "-", "-", ""),
    ("3", "a", "Overlapping claim", "KIR", "none", "-", "-", "-", ""),
    ("3", "a", "Overlapping claim", "-", "held", "-", "-", "-", ""),
    ("3", "a", "Joint regime", "FIN", "joint", "-", "-", "-", ""),
])
def test_a_disputed_seas_row_is_read_strictly(tmp_path, row):
    with pytest.raises(ValueError):
        seas(tmp_path / "s.tsv", [row])


def test_the_committed_table_answers_every_contested_sea():
    from pathlib import Path

    eez = datasets.path("boundaries/World_EEZ_v12_20231025_LR/eez_v12_lowres.gpkg")
    if not eez.exists():
        pytest.skip("the EEZ dataset is not on this machine")
    store = BoundaryStore(datasets.path("boundaries"), eez_path=eez,
                          disputed_seas=load_disputed_seas(datasets.resolve("assets/notes/disputed_seas.tsv")))
    # Without the rule Ukraine, Taiwan and the Falklands have no sea of their own.
    for card in ("UKR", "TWN", "FLK", "SGS", "GIB", "MYT"):
        assert store.held_seas(card) is not None, card


def test_a_dataset_without_the_expected_columns_is_rejected(tmp_path):
    path = write_eez(tmp_path, {"NAME": ["x"], "geometry": [box(0, 0, 1, 1)]})
    store = BoundaryStore(tmp_path, eez_path=path)
    with pytest.raises(LookupError):
        store.eez()


def test_missing_dataset_is_reported_not_silently_skipped(tmp_path):
    store = BoundaryStore(tmp_path, eez_path=tmp_path / "absent.gpkg")
    with pytest.raises(FileNotFoundError):
        store.eez()


class FakeStore:
    """Only what the policy asks of a store."""

    def __init__(self, land_km2, has_eez=True):
        self.land_km2 = land_km2
        self.has_eez = has_eez

    def eez_geometry(self, iso3):
        return box(0, 0, 1, 1) if self.has_eez else None

    def own_waters(self, iso3):
        # The policy asks for what a card tints; this store has no land to enclose water with.
        return self.eez_geometry(iso3)

    def land_area_km2(self, code):
        return self.land_km2


def test_auto_draws_waters_only_where_the_land_is_too_small_for_a_card():
    cfg = RunConfig(eez_path="x", eez_mode="auto", eez_max_land_km2=10_000)
    assert _eez_for(FakeStore(811), cfg, parse_one("KIR")) is not None  # Kiribati
    assert _eez_for(FakeStore(331_677), cfg, parse_one("FIN")) is None  # Finland


def test_modes_override_the_measurement():
    always = RunConfig(eez_path="x", eez_mode="always")
    never = RunConfig(eez_path="x", eez_mode="never")
    assert _eez_for(FakeStore(331_677), always, parse_one("FIN")) is not None
    assert _eez_for(FakeStore(811), never, parse_one("KIR")) is None


def test_a_subdivision_gets_waters_only_where_its_nation_is_mostly_sea():
    """The parent's whole waters, so the card says "a part of this island nation"
    without claiming any particular water belongs to the part.

    Measured on the parent, not the region: Mombasa is small too, and tinting all of
    Kenya's waters on a county card would be both wrong and a giveaway.
    """
    cfg = RunConfig(eez_path="x", eez_mode="always", eez_max_land_km2=10_000)
    assert _eez_for(FakeStore(811), cfg, parse_one("KIR.1_1")) is not None  # Kiribati
    assert _eez_for(FakeStore(580_000), cfg, parse_one("KEN.1_1")) is None  # Kenya


def test_no_dataset_means_no_waters():
    cfg = RunConfig(eez_path=None, eez_mode="always")
    assert _eez_for(FakeStore(10), cfg, parse_one("KIR")) is None


def test_the_eez_policy_is_part_of_the_cache_key():
    # Switching waters on changes pixels without touching a render constant, so the
    # rendered cache has to notice.
    base = RunConfig()
    assert base.fingerprint() == RunConfig().fingerprint()
    assert base.fingerprint() != RunConfig(eez_path="x", eez_mode="always").fingerprint()
    assert (
        RunConfig(eez_path="x", eez_mode="auto").fingerprint()
        != RunConfig(eez_path="x", eez_mode="auto", eez_max_land_km2=500).fingerprint()
    )


def test_maritime_borders_are_offered_as_a_context_layer(tmp_path):
    store = BoundaryStore(tmp_path, eez_path=sample(tmp_path))
    store._countries = gpd.GeoDataFrame(
        {"iso3": ["FIN", "NOR"], "geometry": [box(20, 60, 21, 61), box(10, 60, 11, 61)]},
        crs="EPSG:4326",
    ).set_index("iso3", drop=False)

    roles = [role for _, role in store.context(parse_one("FIN"), eez_borders=True)]
    assert roles[0] == "eez"  # drawn first, so it sits under the land
    assert "world" in roles

    without = [role for _, role in store.context(parse_one("FIN"), eez_borders=False)]
    assert "eez" not in without


def test_our_own_maritime_border_is_kept_when_no_tint_will_draw_it(tmp_path):
    # The defect is visible on a card. A subdivision of a large maritime country gets no
    # tint - the waters belong to the nation, not the part - and with its own country's zone
    # excluded from the border layer nothing would draw it: Washington state would show
    # Canada's and Mexico's maritime boundaries and not the United States', which reads as
    # though there is no boundary there rather than as one left out.
    store = BoundaryStore(tmp_path, eez_path=sample(tmp_path))
    store._countries = gpd.GeoDataFrame(
        {"iso3": ["FIN", "NOR"], "geometry": [box(20, 60, 21, 61), box(10, 60, 11, 61)]},
        crs="EPSG:4326",
    ).set_index("iso3", drop=False)

    def zones(own_zone_tinted):
        layers = store.context(parse_one("FIN"), eez_borders=True,
                               own_zone_tinted=own_zone_tinted)
        frame = next(gdf for gdf, role in layers if role == "eez")
        return set(frame[EEZ_TERRITORY_COLUMN])

    # Tinted: our own edge is already drawn, and outlining it twice puts a context-coloured
    # line over the highlight's own border.
    assert "FIN" not in zones(own_zone_tinted=True)
    # Not tinted: nothing else will draw it, so the border layer must.
    assert "FIN" in zones(own_zone_tinted=False)
    # Either way another territory's zone is drawn - that asymmetry was the visible
    # symptom, one country's boundary missing while its neighbours' were there.
    assert "KIR" in zones(True) and "KIR" in zones(False)


def test_border_setting_is_part_of_the_cache_key():
    on = RunConfig(eez_path="x", eez_borders=True)
    off = RunConfig(eez_path="x", eez_borders=False)
    assert on.fingerprint() != off.fingerprint()


def test_waters_are_tinted_without_taking_over_the_framing():
    """Tinting everywhere must not reframe every coastal country on its waters.

    Decides the same region twice (`engine.Card.decide`, through `decide_synthetic`), differing only
    in `frame_on_eez`. Both draw the waters; only one is framed on them.
    """
    from wif_map.render import RenderSpec

    from tests.test_off_canvas import decide_synthetic

    # Growth off, so the comparison is about framing alone: with an empty ocean both
    # canvases would otherwise grow to the cap and look identical.
    spec = RenderSpec(context_target_land_share=0.0)

    land = box(0.0, 0.0, 1.0, 1.0)
    waters = box(-6.0, -6.0, 7.0, 7.0)  # far larger than the land

    _, framed_on_land = decide_synthetic(land, spec=spec, eez_geometry=waters, frame_on_eez=False)
    _, framed_on_waters = decide_synthetic(land, spec=spec, eez_geometry=waters, frame_on_eez=True)

    assert framed_on_land.uses_eez and framed_on_waters.uses_eez
    assert framed_on_waters.canvas_km > framed_on_land.canvas_km


def _decide(land, waters, spec, **kwargs):
    from tests.test_off_canvas import decide_synthetic

    return decide_synthetic(land, spec=spec, eez_geometry=waters, **kwargs)[1]


def test_tinted_waters_get_padding_of_their_own():
    """Padding computed from the land alone is then filled by the tint, so the card reads
    as cramped even though nothing is cut off - but only where the land leaves room.

    A region already spanning most of its canvas does not need it: Mexico would grow 25% to
    make space for generic 200 nm arcs, drawing its land a quarter smaller for them.
    """
    from wif_map.render import DEFAULT_SPEC, RenderSpec, wants_water_padding

    canvas = (0.0, 0.0, 1000.0, 1000.0)
    # a region leaving most of its canvas free: the tint would crowd it, so give it room
    assert wants_water_padding((400.0, 400.0, 600.0, 600.0), canvas, DEFAULT_SPEC)
    # a region already spanning its canvas: it keeps the room it has
    assert not wants_water_padding((50.0, 50.0, 950.0, 950.0), canvas, DEFAULT_SPEC)

    # and through the engine's decide: a region filling its canvas does not grow when waters are drawn
    spec = RenderSpec(context_target_land_share=0.0)
    land = box(0.0, 0.0, 4.0, 4.0)
    waters = box(-1.0, -1.0, 5.0, 5.0)
    dry = _decide(land, None, spec)
    wet = _decide(land, waters, spec, frame_on_eez=False)
    assert wet.canvas_km == dry.canvas_km
    assert wet.uses_eez and not dry.uses_eez


def test_room_made_for_waters_is_bounded():
    # Japan's zones reach 1700 km south of Honshu and would need twice the canvas.
    # Past the bound the waters are cropped rather than the country shrunk to a smear.
    from wif_map.render import RenderSpec

    spec = RenderSpec(context_target_land_share=0.0, eez_frame_slack=0.25)
    land = box(0.0, 0.0, 1.0, 1.0)
    remote_waters = box(-40.0, -40.0, 40.0, 40.0)

    without = _decide(land, None, spec)
    bounded = _decide(land, remote_waters, spec, frame_on_eez=False)
    assert bounded.canvas_km <= round(without.canvas_km * 1.25) + 1


def test_a_unit_drawn_twice_is_kept_out_of_every_cards_world_context(tmp_path):
    # Baikonur (2026-09-21): unioned into Kazakhstan AND emitted as its own card `KAB`. As world
    # context the copy would draw the lease's outline as a border inside Kazakhstan on every
    # nearby card, so no card's world layer may hold it - its own card highlights it instead.
    store = BoundaryStore(tmp_path)
    store._countries = gpd.GeoDataFrame(
        {"iso3": ["KAZ", "UZB", "KAB"], "also_own": [False, False, True],
         "geometry": [box(50, 40, 80, 55), box(56, 37, 73, 45), box(63, 45, 64, 46)]},
        crs="EPSG:4326",
    ).set_index("iso3", drop=False)
    for code in ("UZB", "KAZ", "KAB"):
        world = next(frame for frame, role in store.context(parse_one(code)) if role == "world")
        assert "KAB" not in set(world["iso3"]), code
    world = next(frame for frame, role in store.context(parse_one("KAB")) if role == "world")
    assert "KAZ" in set(world["iso3"])          # the lease's card still draws Kazakhstan round it


def test_every_unit_drawn_twice_names_its_own_code_and_a_real_sovereign():
    # Baikonur's row reached Kazakhstan through an ISO column by luck; Guantanamo's had none and
    # stayed a unit of its own. So each entry names its sovereign, and the name must be real.
    import pycountry
    from src.boundaries import NE_ALSO_OWN_UNITS, NON_ISO_LEVEL0
    for gu, (own, sovereign) in NE_ALSO_OWN_UNITS.items():
        assert own in NON_ISO_LEVEL0, own
        assert pycountry.countries.get(alpha_3=sovereign) is not None, sovereign
    assert NE_ALSO_OWN_UNITS["USG"][1] == "CUB" and NE_ALSO_OWN_UNITS["KAB"][1] == "KAZ"


# --- a zone the dataset leaves unkeyed finds its card on geometry ----------------------------

def _lands(**named):
    import geopandas as gpd

    return list(zip(named, gpd.GeoSeries(list(named.values()), crs="EPSG:4326").to_crs("ESRI:54009")))


def _zone(geom):
    import geopandas as gpd

    return gpd.GeoSeries([geom], crs="EPSG:4326").to_crs("ESRI:54009").iloc[0]


def test_an_unkeyed_zone_goes_to_the_island_card_it_surrounds():
    from shapely.geometry import box

    from src.boundaries import card_for_zone

    island = box(72.3, -7.4, 72.5, -7.2)                       # Chagos's Diego Garcia, roughly
    zone = box(69.0, -10.0, 75.0, -4.0).difference(island)     # land is a hole in its zone
    assert card_for_zone(_zone(zone), _lands(IOT=island, MUS=box(57.3, -20.5, 57.8, -19.9))) == "IOT"


def test_an_unkeyed_zone_is_not_handed_to_a_sovereign_whose_land_is_elsewhere():
    """Hawaii's zone is not the United States card's: its land lies elsewhere. The fallback
    to ISO_SOV1 would have done exactly that - and given Chagos to Mauritius."""
    from shapely.geometry import MultiPolygon, box

    from src.boundaries import card_for_zone

    mainland_and_islands = MultiPolygon([box(-120.0, 30.0, -80.0, 45.0), box(-156.0, 19.0, -155.0, 20.0)])
    zone = box(-162.0, 16.0, -152.0, 24.0)
    assert card_for_zone(_zone(zone), _lands(USA=mainland_and_islands)) is None


def test_of_two_cards_in_one_zone_the_smaller_is_the_zones():
    from shapely.geometry import box

    from src.boundaries import card_for_zone

    bank = box(-78.7, 15.8, -78.6, 15.9)
    reef_group = box(-79.0, 15.5, -78.3, 16.2)
    zone = box(-79.5, 15.0, -77.8, 16.7)
    assert card_for_zone(_zone(zone), _lands(BIG=reef_group, BJN=bank)) == "BJN"


def test_the_unkeyed_zone_rule_is_part_of_the_cache_key(tmp_path, monkeypatch):
    # Which card an unkeyed zone goes to moves Chagos's or Clipperton's water, so the rule's
    # constants key every map (the world component), and only where the zones are drawn.
    from types import SimpleNamespace

    from src import boundaries, datastamp

    monkeypatch.setattr(datastamp, "countries_digest", lambda store: "countries")
    zones = tmp_path / "zones.gpkg"
    zones.write_bytes(b"zones")
    store = SimpleNamespace(data_dir=tmp_path)
    with_zones, without = SimpleNamespace(eez_path=zones), SimpleNamespace(eez_path=None)
    key, plain = datastamp.world_component(store, with_zones), datastamp.world_component(store, without)
    assert datastamp.world_component(store, with_zones) == key
    for name in ("EEZ_UNKEYED_REACH_KM", "EEZ_UNKEYED_MIN_SHARE"):
        with monkeypatch.context() as moved:
            moved.setattr(boundaries, name, getattr(boundaries, name) * 2)
            assert datastamp.world_component(store, with_zones) != key, name
            assert datastamp.world_component(store, without) == plain, name


def test_natural_earths_two_banks_are_drawn_where_they_are():
    """Its Bajo Nuevo and Serranilla polygons sit on each other's rows. Checked by position
    against English Wikipedia's coordinates, so an edition that fixes the swap fails here
    instead of being swapped back unnoticed."""
    from pathlib import Path

    from src.codes import parse_one
    from src.config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    if not any(Path(cfg.data_dir).glob("ne_10m_admin_0_countries*")) or not datasets.path("overture/release").exists():
        pytest.skip("Natural Earth or Overture's land is not on disk")
    store = BoundaryStore.from_config(cfg, allow_download=False)
    a2 = store.alpha2_to_alpha3()
    bajo_nuevo = store.record(parse_one("BJN", a2)).geometry.centroid
    serranilla = store.record(parse_one("SER", a2)).geometry.centroid
    assert abs(bajo_nuevo.x - (-78.63)) < 0.2 and abs(serranilla.x - (-79.83)) < 0.2


# --- internal waters are tinted with the zone (ruled 2026-09-25 by Jens Nordmark (@nordmarj)) ---

def _lagoon_country():
    """A square country with a lagoon on its west coast, sealed from the sea by the zone - which
    starts at the baseline across the lagoon's mouth, as Garabogazkol's does."""
    from shapely.geometry import box

    land = box(0.0, 0.0, 10.0, 10.0).difference(box(0.0, 4.0, 3.0, 6.0))    # lagoon cut from land
    zone = box(-5.0, -5.0, 0.0, 15.0)                                         # the sea to the west
    return land, zone


def test_water_the_land_and_zone_enclose_is_the_countrys():
    from src.boundaries import internal_waters

    land, zone = _lagoon_country()
    # The lagoon touches the zone along x=0, so on its own the union has no hole there; seal it
    # with a sliver of land across the mouth, as a baseline does.
    from shapely.geometry import box

    land = land.union(box(0.0, 4.0, 0.2, 6.0))
    water = internal_waters(land, zone, [])
    assert water is not None
    assert water.area == pytest.approx(box(0.2, 4.0, 3.0, 6.0).area)


def test_an_enclaved_state_is_never_the_surrounding_countrys_water():
    """Lesotho is a hole in South Africa's land; it is a country, not a lake."""
    from shapely.geometry import box

    from src.boundaries import internal_waters

    enclave = box(4.0, 4.0, 6.0, 6.0)
    land = box(0.0, 0.0, 10.0, 10.0).difference(enclave)
    assert internal_waters(land, box(-5.0, -5.0, 0.0, 15.0), [enclave]) is None


def test_contested_water_in_a_hole_is_not_attributed_through_the_back_door():
    """The loader drops overlapping claims so no card attributes them; a hole in one country's
    zone must not bring one back as its internal water."""
    from shapely.geometry import box

    from src.boundaries import internal_waters

    claim = box(4.0, 4.0, 6.0, 6.0)                       # an overlapping-claim area
    land = box(0.0, 0.0, 10.0, 10.0).difference(box(3.0, 3.0, 7.0, 7.0))
    water = internal_waters(land, box(-5.0, -5.0, 0.0, 15.0), [claim])
    assert water is not None and not water.intersects(claim.buffer(-1e-9))
    assert water.area == pytest.approx(16.0 - 4.0)


def test_a_country_with_nothing_enclosed_gains_nothing():
    from shapely.geometry import box

    from src.boundaries import internal_waters

    assert internal_waters(box(0.0, 0.0, 10.0, 10.0), box(-5.0, -5.0, 0.0, 15.0), []) is None


def test_the_card_tints_own_waters_not_only_the_zone():
    # The zone and the internal waters it encloses are tinted as one (ruled 2026-09-25 by
    # Jens Nordmark (@nordmarj)): the policy hands the card `own_waters`, never the bare zone.
    zone, waters = box(0, 0, 1, 1), box(0, 0, 2, 2)

    class Enclosing(FakeStore):
        def eez_geometry(self, iso3):
            return zone

        def own_waters(self, iso3):
            return waters

    cfg = RunConfig(eez_path="x", eez_mode="always", eez_max_land_km2=10_000)
    assert _eez_for(Enclosing(811), cfg, parse_one("KIR")) is waters
    assert _eez_for(Enclosing(811), cfg, parse_one("KIR.1_1")) is waters     # a subdivision: its nation's waters


def test_a_high_seas_pocket_inside_a_zone_is_nobodys_water():
    """Water a zone surrounds without touching the land is high seas - Japan's zone encloses a
    pocket south of Honshu, Russia's the Sea of Okhotsk's. Filling every hole would tint both as the
    country's own; only a hole that meets the coast is internal water."""
    from shapely.geometry import box

    from src.boundaries import internal_waters

    island = box(0.0, 0.0, 2.0, 2.0)
    zone = box(-10.0, -10.0, 12.0, 12.0).difference(island).difference(box(6.0, 6.0, 9.0, 9.0))
    assert internal_waters(island, zone, []) is None


def test_a_reef_hole_near_the_land_is_water_on_a_listed_country_and_a_high_seas_pocket_never():
    """Ruled 2026-11-12 by Jens Nordmark (@nordmarj): a hole of the zone within a territorial sea of the land
    (`ZONE_HOLE_REACH_NM`) is the country's internal water - Mayotte's barrier reef - where the country is listed;
    a pocket farther out stays white, and a country not listed keeps the rule that only a hole meeting the coast is."""
    from shapely.geometry import box

    from src.boundaries import NAUTICAL_MILE_M, ZONE_HOLE_REACH_NM, internal_waters

    land = box(0.0, 0.0, 0.1, 0.1)                               # an island at the equator, about 11 km across
    reef = box(0.15, 0.0, 0.17, 0.02)                             # 5.5 km off its coast
    pocket = box(3.0, 0.0, 3.2, 0.2)                              # about 320 km out
    zone = box(-5.0, -5.0, 5.0, 5.0).difference(land).difference(reef).difference(pocket)
    reach = ZONE_HOLE_REACH_NM * NAUTICAL_MILE_M
    water = internal_waters(land, zone, [], reach)
    assert water is not None and water.area == pytest.approx(reef.area)
    assert internal_waters(land, zone, []) is None
    assert internal_waters(land, zone, [reef], reach) is None    # an islet another state's land holds is not
