"""A region framed on itself frames every significant part within 2,000 km.

Approved 2026-10-06 by Jens Nordmark (@nordmarj).

`primary_frame` frames a multipart region on its largest 400 km cluster where that holds 70% of
the area. The Scattered Islands (ATF.2_1) are five islands 1,507 km across: on the cluster alone the
three in the Mozambique Channel are framed, and Glorioso and Tromelin fall off a 1,500 km canvas. Where
the significant parts span no more than `render.FRAME_WHOLE_SPAN_KM`, a card framed on its own region
frames all of them; a distant possession still falls off, a parent's frame (which every
sibling shares) is untouched, and only the cards the rule decides carry it in their cache key.
"""

import dataclasses

from shapely.affinity import translate
from shapely.geometry import MultiPolygon, box

from src import datastamp, workers
from wif_map import render
from src.codes import Level, RegionCode
from src.config import RunConfig
from wif_map.render import DEFAULT_SPEC, RenderSpec, choose_frame, frames_whole_within, primary_frame
from tests.test_off_canvas import decide_synthetic

# At the equator a degree is 111 km. A main island and a near one form the 400 km cluster (96% of
# the area); two islands 890-1,000 km off are significant (2% each) and the whole is 1,130 km
# across - inside the span.
MAIN = box(0.0, 0.0, 1.0, 1.0)
NEAR = box(2.0, 0.0, 2.3, 0.3)
FAR_A = box(8.0, 0.0, 8.15, 0.15)
FAR_B = box(10.0, 0.5, 10.15, 0.65)
GROUP = MultiPolygon([MAIN, NEAR, FAR_A, FAR_B])
# The same cluster with a possession 3,300 km off: France with Reunion, in miniature.
DISTANT = MultiPolygon([MAIN, NEAR, box(30.0, 0.0, 30.15, 0.15)])
# A speck under `frame_part_min_share` 1,100 km off never moves the frame.
SPECK = box(10.0, 0.0, 10.01, 0.01)


def test_the_cluster_rule_alone_drops_the_far_parts():
    # The defect, kept visible: without the span the frame is the cluster.
    assert primary_frame(GROUP, DEFAULT_SPEC).bounds[2] < 3.0


def test_parts_within_the_span_are_framed_together():
    framed = primary_frame(GROUP, DEFAULT_SPEC, render.FRAME_WHOLE_SPAN_KM)
    assert framed.bounds == GROUP.bounds
    assert frames_whole_within(GROUP, DEFAULT_SPEC)
    # A card framed on itself takes the rule.
    frame, detached = choose_frame(GROUP, None, DEFAULT_SPEC)
    assert frame.bounds == GROUP.bounds and not detached


def test_a_distant_possession_stays_off_the_cluster():
    frame, _ = choose_frame(DISTANT, None, DEFAULT_SPEC)
    assert frame.bounds[2] < 3.0
    assert not frames_whole_within(DISTANT, DEFAULT_SPEC)


def test_a_speck_does_not_move_the_frame():
    with_speck = MultiPolygon([MAIN, NEAR, FAR_A, FAR_B, SPECK])
    framed = primary_frame(with_speck, DEFAULT_SPEC, render.FRAME_WHOLE_SPAN_KM)
    # Every significant part, and not the speck (which here lies inside their box anyway).
    assert len(framed.geoms) == 4
    far_speck = MultiPolygon([MAIN, NEAR, box(20.0, 0.0, 20.01, 0.01)])
    assert not frames_whole_within(far_speck, DEFAULT_SPEC)
    assert primary_frame(far_speck, DEFAULT_SPEC, render.FRAME_WHOLE_SPAN_KM).bounds[2] < 3.0


def test_the_span_is_the_threshold():
    assert not frames_whole_within(GROUP, DEFAULT_SPEC, whole_within_km=1000.0)
    assert frames_whole_within(GROUP, DEFAULT_SPEC, whole_within_km=1200.0)


def test_a_parents_frame_is_not_widened_for_its_siblings():
    # A district on the main island is framed on the parent's cluster, as before: framing every
    # sibling on the whole group would shrink the main island's districts to specks.
    district = box(0.2, 0.2, 0.5, 0.5)
    frame, detached = choose_frame(district, GROUP, DEFAULT_SPEC)
    assert not detached
    assert frame.bounds[2] < 3.0


def test_a_detached_subdivision_frames_all_its_parts():
    # A subdivision outside its country's frame is framed on itself, and so takes the rule.
    country = MultiPolygon([box(-40.0, 0.0, -30.0, 10.0), *GROUP.geoms])
    frame, detached = choose_frame(GROUP, country, DEFAULT_SPEC)
    assert detached
    assert frame.bounds == GROUP.bounds


def test_the_rule_reads_geometry_not_names():
    # The decision is a function of the shape alone: moved anywhere on the equator, the same
    # group is framed whole, and the same group under two codes is decided alike.
    for dx in (-120.0, 45.0, 150.0):
        assert frames_whole_within(translate(GROUP, xoff=dx), DEFAULT_SPEC)
    store = _Store(GROUP)
    assert workers.frame_span_moves(store, _config(), _code("XX.2_1", "XX"))
    assert workers.frame_span_moves(_Store(GROUP, country="YY"), _config(), _code("YY.2_1", "YY"))


def test_a_country_card_shows_every_part_within_the_span():
    # `engine.Card.decide` on a country card (no parent frame), growth off: the canvas holds all four.
    spec = RenderSpec(context_target_land_share=0.0)
    plan, info = decide_synthetic(GROUP, spec=spec, world=box(60.0, 40.0, 70.0, 50.0))
    assert info.parts_framed == info.parts_total == 4
    assert not plan["detached"]


# --- the cache key moves for the cards the rule decides, and no other -----------------------------


class _Store:
    """What `frame_span_moves` asks of a store: a country ``country`` whose land is ``country_geom``,
    with a mainland subdivision ``.1_1`` and the group as ``.2_1``."""

    def __init__(self, country_geom, country="XX"):
        self.country = country
        self.geometry = {country: country_geom, f"{country}.1_1": box(-40.0, 0.0, -30.0, 10.0),
                         f"{country}.2_1": GROUP}

    def land_area_km2(self, code):
        return 1e6

    def parent_code(self, code):
        return RegionCode(value=self.country, level=Level.COUNTRY, country=self.country)

    def parent_geometry(self, code):
        return MultiPolygon([self.geometry[f"{self.country}.1_1"], *GROUP.geoms])

    def record(self, code):
        return type("Record", (), {"geometry": self.geometry[code.value]})()

    def drawn_geometry(self, code, geometry):
        return geometry


def _code(value, country="XX"):
    level = Level.COUNTRY if value == country else Level.ADM1
    return RegionCode(value=value, level=level, country=country)


def _config():
    return dataclasses.replace(RunConfig(), eez_path=None)


def test_only_the_cards_the_rule_decides_are_named():
    store = _Store(GROUP)
    assert workers.frame_span_moves(store, _config(), _code("XX"))       # framed on itself
    assert workers.frame_span_moves(store, _config(), _code("XX.2_1"))   # detached from its parent
    assert not workers.frame_span_moves(store, _config(), _code("XX.1_1"))  # one part
    assert not workers.frame_span_moves(_Store(DISTANT), _config(), _code("XX"))
    # A subdivision framed on its parent is not named, though its own parts would take the rule.
    on_parent = _Store(GROUP)
    on_parent.parent_geometry = lambda code: MultiPolygon([box(-1.0, -1.0, 1.0, 1.0), NEAR])
    assert not workers.frame_span_moves(on_parent, _config(), _code("XX.2_1"))


def test_the_cache_key_moves_for_those_cards_alone(monkeypatch):
    monkeypatch.setattr(datastamp, "country_component", lambda store, cfg, iso3: "c")

    def keys(store, codes, rule):
        monkeypatch.setattr(datastamp, "frame_span_component", lambda: rule)
        stamp = datastamp.DatasetStamp(world="w", _store=store, _cfg=_config())
        return [stamp.key(_code(c)) for c in codes]

    named = ["XX", "XX.2_1"]
    assert keys(_Store(GROUP), named, "a") == keys(_Store(GROUP), named, "a")          # stable
    a, b = keys(_Store(GROUP), named, "a"), keys(_Store(GROUP), named, "b")
    assert a[0] != b[0] and a[1] != b[1]                     # the cards the rule decides move with it
    assert len(set(a)) == 2                                  # and stay apart from each other
    # An unaffected card keeps exactly its key whatever the rule says: one part, or a distant possession.
    one_part = keys(_Store(GROUP), ["XX.1_1"], "a")
    assert one_part == keys(_Store(GROUP), ["XX.1_1"], "b")
    assert keys(_Store(DISTANT), ["XX"], "a") == keys(_Store(DISTANT), ["XX"], "b")
    # Its key still moves with its country's data.
    monkeypatch.setattr(datastamp, "country_component", lambda store, cfg, iso3: "c2")
    assert keys(_Store(GROUP), ["XX.1_1"], "a") != one_part


def test_the_component_moves_with_the_rule(monkeypatch):
    before = datastamp.frame_span_component()
    monkeypatch.setattr(render, "FRAME_SPAN_ALGORITHM_VERSION", render.FRAME_SPAN_ALGORITHM_VERSION + 1)
    assert datastamp.frame_span_component() != before
