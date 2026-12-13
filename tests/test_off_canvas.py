"""A subdivision card always shows its own region on the main map (2026-09-27).

Saba and Sint Eustatius (BES.2_1, BES.3_1) rendered framed on Bonaire and showed none of
themselves, and so did Rodrigues, Agaléga and Saint Brandon (Mauritius) and Crozet, the Scattered
Islands and Saint Paul and Amsterdam (the French Southern Lands). Each is a subdivision of a
country small enough that its waters frame the card, and `choose_frame` asks whether the country's
primary frame touches what is *drawn* - the country's whole zone, which every part of the country
touches - so it never detached them. `engine.Card.decide` now falls back to framing the card on its
own land where none of that land is on the canvas, on the cards `workers.frame_may_miss_region`
names (the store's ``may_detach``), and only those cards' cache keys move.

`decide_synthetic` below runs `engine.Card.decide` itself, unchanged, on synthetic lon/lat geometry:
the engine draws from the prepared store, but its decisions read the store only through a handful of
methods (the context land share, the card's own waters on a canvas, the locator's stored area), which
the harness answers from the geometry it is given. The other render-decision tests import it.
"""

import dataclasses
from types import SimpleNamespace

import numpy as np
import shapely
from shapely.geometry import MultiPolygon, box

from src import datastamp, engine, workers
from src import prepared as P
from src.codes import Level, RegionCode
from src.config import RunConfig
from wif_map.render import DEFAULT_SPEC, RenderSpec


def decide_synthetic(geometry, *, spec=DEFAULT_SPEC, frame_geometry=None, eez_geometry=None, frame_on_eez=False,
                     eez_owned=True, may_detach=False, min_canvas_km=None, world=None, outlying=False,
                     outlying_zones=None, reefs=None, held_elsewhere=None, overlays=None, panel_zoom=None,
                     today_inputs=None):
    """``(plan, FrameInfo)``: `engine.Card.decide` on ``geometry`` (lon/lat), and the `FrameInfo` `Card.draw`
    measures on its main canvas (no lake water: the harness has none).

    The keywords are the store's per-card fields (`prepared.build_supply`'s ``cards``).
    ``world`` is the context land in lon/lat: the land share the canvas grows on
    is its area on the canvas over the canvas's (`Card.land_share` on the store's levels); None is an empty
    ocean (share 0). ``panel_zoom`` is the card's `panel_zoom.tsv` row; ``today_inputs`` what
    `Engine.today_inputs` gives `render.PANEL_RING_OBSERVER`'s measurement."""
    card = object.__new__(engine.Card)
    card.spec = spec
    card.code = "XX"
    card.iso3 = None
    card.is_country = frame_geometry is None
    card.overlays = overlays
    card.border_lines = None
    card.wrap_panel = False
    card._target_full = {}
    card.eng = SimpleNamespace(shelves_geometry=lambda: None, today_inputs=lambda code: today_inputs,
                               frame_point=engine.Engine.frame_point, locator_floor_main_m=lambda code, extent: None)
    card.sc = SimpleNamespace(own_waters_raw=eez_geometry)
    card.card = {"geometry": geometry, "healed": P.heal(geometry)[0], "frame": frame_geometry,
                 "is_country": frame_geometry is None, "eez": eez_geometry is not None,
                 "frame_on_eez": frame_on_eez, "eez_owned": eez_owned, "min_canvas_km": min_canvas_km,
                 "may_detach": may_detach, "held_elsewhere": held_elsewhere, "outlying": outlying,
                 "outlying_zones": outlying_zones, "reefs": reefs, "panel_zoom": panel_zoom}
    area = P.geodesic_area(geometry)
    # The locator's width from the region's geodesic area, as the store keeps it (`Card.locator_canvas`).
    card._layer_of_target = lambda: (SimpleNamespace(area_m2=np.asarray([area])), 0, "own")

    def land_share(extent, crs, mpp):
        if world is None:
            return 0.0
        land = shapely.make_valid(P.project_geoms([world], crs)[0])
        return float(shapely.clip_by_rect(land, *extent).area) / ((extent[2] - extent[0]) * (extent[3] - extent[1]))

    def own_waters_polys(view):
        if eez_geometry is None:
            return None
        waters = shapely.make_valid(P.project_geoms([P.heal(eez_geometry)[0]], view.crs)[0])
        return np.asarray(shapely.get_parts(P.areal(waters)), dtype=object)

    card.land_share = land_share
    card.own_waters_polys = own_waters_polys
    plan = card.decide()
    main = plan["main"]
    info = engine.describe(card.target_full(main.crs), None, main.extent, plan["with_inset"],
                           plan["marker_radius"] is not None, plan["eez"], plan["with_detail"])
    return plan, info


# The mainland of an island country and a small island of it 800 km away: beyond the 400 km
# cluster link, so the country's primary frame is the mainland alone.
MAINLAND = box(0.0, 0.0, 1.0, 1.0)
ISLAND = box(8.0, 0.0, 8.05, 0.05)
COUNTRY = MultiPolygon([MAINLAND, ISLAND])
ZONE = box(-3.0, -3.0, 11.0, 3.0).difference(COUNTRY)
# Growth off: an empty ocean would otherwise grow the canvas to the cap, which reaches the island
# and hides the defect.
SPEC = RenderSpec(context_target_land_share=0.0)
WORLD = box(20.0, 20.0, 30.0, 30.0)


def _decide(region, **kwargs):
    return decide_synthetic(region, spec=SPEC, frame_geometry=COUNTRY, eez_geometry=ZONE, frame_on_eez=True,
                            eez_owned=False, world=WORLD, **kwargs)


def test_a_card_framed_on_its_countrys_waters_was_left_off_its_own_canvas():
    # The defect, kept visible: the zone touches the mainland frame, so nothing detached it.
    plan, info = _decide(ISLAND)
    assert info.area_share == 0.0
    assert not plan["detached"]


def test_a_card_that_may_detach_is_framed_on_itself_when_off_the_canvas():
    plan, info = _decide(ISLAND, may_detach=True)
    assert info.area_share == 1.0
    # Detached: framed on its own land, its parent anonymised (`Card.land_layers`), with a canvas floor of its
    # own; the locator, drawn on every card, is what places it in its country.
    assert plan["detached"] and info.has_inset
    assert info.canvas_km >= SPEC.detached_min_canvas_km


def test_the_fallback_leaves_a_card_already_on_its_canvas_alone():
    # A region on the mainland is on the canvas the country's frame gives: may_detach changes
    # nothing - every canvas, panel and layout decided alike.
    province = box(0.2, 0.2, 0.5, 0.5)
    plain, plain_info = _decide(province)
    allowed, allowed_info = _decide(province, may_detach=True)
    assert not allowed["detached"]
    assert allowed["canvases"] == plain["canvases"]
    assert allowed_info == plain_info


class _Store:
    """What `frame_may_miss_region` asks of a store, for a country ``XX`` of two subdivisions."""

    def __init__(self, country_km2=5_000.0):
        self.country_km2 = country_km2
        self.geometry = {"XX.1_1": MAINLAND, "XX.2_1": ISLAND}

    def land_area_km2(self, code):
        return self.country_km2 if code.is_country else 10.0

    def parent_code(self, code):
        return RegionCode(value="XX", level=Level.COUNTRY, country="XX")

    def parent_geometry(self, code):
        return COUNTRY

    def own_waters(self, iso3):
        return ZONE

    def record(self, code):
        return type("Record", (), {"geometry": self.geometry[code.value]})()

    def drawn_geometry(self, code, geometry):
        return geometry


def _code(value):
    return RegionCode(value=value, level=Level.ADM1, country="XX")


def _config(eez=True):
    return dataclasses.replace(RunConfig(), eez_path="zone.zip" if eez else None)


def test_only_a_region_its_countrys_frame_misses_may_detach():
    store = _Store()
    assert workers.frame_may_miss_region(store, _config(), _code("XX.2_1"))
    assert not workers.frame_may_miss_region(store, _config(), _code("XX.1_1"))
    # Not drawn over waters: `choose_frame` already detaches it, on its land.
    assert not workers.frame_may_miss_region(store, _config(eez=False), _code("XX.2_1"))
    assert not workers.frame_may_miss_region(_Store(country_km2=50_000.0), _config(), _code("XX.2_1"))
    # A country card is never framed on anything but itself.
    assert not workers.frame_may_miss_region(
        store, _config(), RegionCode(value="XX", level=Level.COUNTRY, country="XX"))


def test_the_cache_key_moves_for_the_cards_that_may_detach_alone(monkeypatch):
    monkeypatch.setattr(datastamp, "country_component", lambda store, cfg, iso3: "c")
    stamp = datastamp.DatasetStamp(world="w", _store=_Store(), _cfg=_config())
    bare = datastamp.DatasetStamp(world="w", _store=_Store(), _cfg=_config(eez=False))
    assert stamp.key(_code("XX.2_1")) != bare.key(_code("XX.2_1"))
    assert stamp.key(_code("XX.1_1")) == bare.key(_code("XX.1_1"))
    assert stamp.key(_code("XX.2_1")) == datastamp._digest(
        [datastamp._digest(["w", "c"]), datastamp.off_canvas_component()])
