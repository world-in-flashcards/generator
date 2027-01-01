"""A country's subdivision maps drawn once and shared (`src/sharedmaps.py`, ruled 2026-11-11): the names, the grouping
into frames, which member draws the base, the check, and the stacked note field."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from src import media, notes, sharedmaps
from src.config import RunConfig
from src import datasets


def test_the_names_are_the_accepted_ones_and_parse_back():
    assert media.base_basename("NGA", 1) == "NGA-b1.svg"
    assert media.base_basename("MLT", 12) == "MLT-b12.svg"
    assert media.overlay_basename("NG-LA") == "NG-LA-o.svg"
    assert media.overlay_basename("DEU.2_1") == "DEU.2_1-o.svg"
    assert media.map_basename("FIN", "svg") == "FIN-m.svg"
    assert media.map_basename("FIN", "png") == "FIN-m.png"
    assert media.parse_basename("NGA-b1.svg") == ("NGA", media.MAP_BASE_ROLE, 1)
    assert media.parse_basename("NGA-b12.svg") == ("NGA", media.MAP_BASE_ROLE, 12)
    assert media.parse_basename("NG-LA-o.svg") == ("NG-LA", media.MAP_OVERLAY_ROLE, 1)
    assert media.parse_basename("TL-OE-m.svg") == ("TL-OE", "map", 1)
    for bad in ("NGA-b0.svg", "NGA-b1.png", "NG-LA-o.png", "NGA-b.svg"):
        with pytest.raises(ValueError):
            media.parse_basename(bad)
    with pytest.raises(ValueError):
        media.base_basename("NGA", 0)
    with pytest.raises(ValueError):
        media.map_basename("FIN", "jpg")
    # An asset is never named like a map's part.
    with pytest.raises(ValueError):
        media.parse_asset_basename("NG-LA-o.svg")


def _plan(crs="+proj=laea +lat_0=9 +lon_0=8", extent=(0, 0, 10, 10), width=1200, on_frame=True, centred=True,
          locator_crs="+proj=laea +lat_0=9 +lon_0=8", locator_extent=(-5, -5, 5, 5)):
    return {"main": SimpleNamespace(crs=crs, extent=extent), "layout": {"width": width, "main": [0, 0, 0.7, 1]},
            "height_px": 768, "on_frame": on_frame, "with_inset": True, "locator_centred": centred,
            "locator": (locator_crs, locator_extent, (0, 0), (8, 9, 1))}


def test_signatures_group_a_frame_and_leave_a_country_or_own_frame_alone():
    a, b = sharedmaps.signatures(_plan(), False), sharedmaps.signatures(_plan(), False)
    assert a == b and a["frame"] and a["locator"]
    assert sharedmaps.signatures(_plan(), True) == {"frame": None, "locator": None}
    assert sharedmaps.signatures(_plan(on_frame=False), False) == {"frame": None, "locator": None}
    assert sharedmaps.signatures(_plan(width=1300), False)["frame"] != a["frame"]
    # A locator not centred on the frame shares no locator, but the frame still groups.
    off = sharedmaps.signatures(_plan(centred=False), False)
    assert off["frame"] == a["frame"] and off["locator"] is None


def test_frames_are_numbered_per_country_and_the_base_never_an_own_layer_card():
    s = lambda f, loc="L": {"frame": f, "locator": loc}  # noqa: E731
    stats = {"A-1": s("x"), "A-2": s("x"), "A-3": s("x", None), "A-4": s("y"), "A-5": s("y"),
             "A-6": s("z"), "B-1": s("x"), "B-2": s("x"), "C-1": s("w"), "C-2": s("w"), "D-1": s(None, None)}
    countries = {c: c[0] for c in stats}
    frames = sharedmaps.frames(stats, countries, frozenset({"A-4", "C-1", "C-2"}))
    got = {(f.name, f.members, f.base_code, f.locator) for f in frames}
    assert got == {
        ("A-b1.svg", ("A-1", "A-2"), "A-1", "L"),
        ("A-b2.svg", ("A-4", "A-5"), "A-5", "L"),          # never the claiming unit
        ("B-b1.svg", ("B-1", "B-2"), "B-1", "L"),
    }   # A-3 alone with no centred locator, A-6 alone, C's every member an own-layer card, D-1 on no frame: no base


def test_the_base_is_drawn_from_a_member_with_the_shared_locator():
    s = lambda loc: {"frame": "x", "locator": loc}  # noqa: E731
    stats = {"A-1": s(None), "A-2": s("L"), "A-3": s("L")}
    (frame,) = sharedmaps.frames(stats, {c: "A" for c in stats}, frozenset())
    assert frame.base_code == "A-2" and frame.locator == "L"


def test_a_centred_locator_is_never_left_to_a_base_without_it():
    """Russia, 2026-11-11: 49 cards whose locator is not centred outnumbered the 40 whose is, a base drawn without a
    locator took it off the 40, and a base drawn with one showed through the 49's whole locators. Each locator its own
    base, the cards with none one with none."""
    s = lambda loc: {"frame": "x", "locator": loc}  # noqa: E731
    stats = {"A-1": s(None), "A-2": s(None), "A-3": s("L"), "A-4": s("L"), "A-5": s("M"), "A-6": s("M"),
             "A-7": s("M"), "A-8": s(None)}
    got = {(f.name, f.members, f.base_code, f.locator)
           for f in sharedmaps.frames(stats, {c: "A" for c in stats}, frozenset())}
    assert got == {("A-b1.svg", ("A-1", "A-2", "A-8"), "A-1", None),
                   ("A-b2.svg", ("A-3", "A-4"), "A-3", "L"),
                   ("A-b3.svg", ("A-5", "A-6", "A-7"), "A-5", "M")}


def test_a_card_shares_only_under_the_measured_floor():
    assert sharedmaps.shares({"diff64": 0.0, "lines_lost": 0})
    assert sharedmaps.shares({"diff64": sharedmaps.MAX_DIFF_SHARE, "lines_lost": 0})
    assert not sharedmaps.shares({"diff64": 0.00975, "lines_lost": 0})      # Oecusse's own zone tint, 2026-11-11
    # The line check (2026-11-20): a member losing a border line shares nothing, nor one checked before it.
    assert not sharedmaps.shares({"diff64": 0.0, "lines_lost": sharedmaps.LINE_LOSS_MAX_PX + 1})
    assert not sharedmaps.shares({"diff64": 0.0})
    assert not sharedmaps.shares(None) and not sharedmaps.shares({})


def test_the_check_composites_the_overlay_on_the_base():
    from PIL import Image

    whole = Image.new("RGBA", (20, 10), (200, 200, 200, 255))
    whole.paste((255, 0, 0, 255), (5, 2, 10, 6))
    base = Image.new("RGBA", (20, 10), (200, 200, 200, 255))
    overlay = Image.new("RGBA", (20, 10), (0, 0, 0, 0))
    overlay.paste((255, 0, 0, 255), (5, 2, 10, 6))
    assert sharedmaps.compare(whole, base, overlay)["diff64"] == 0.0
    assert sharedmaps.compare(whole, base, Image.new("RGBA", (20, 10), (0, 0, 0, 0)))["diff64"] == pytest.approx(0.1)
    assert sharedmaps.compare(whole, base, Image.new("RGBA", (21, 10)))["diff64"] == 1.0


def test_keys_move_with_the_card_and_the_base():
    (frame,) = sharedmaps.frames({"A-1": {"frame": "x", "locator": "L"}, "A-2": {"frame": "x", "locator": "L"}},
                                 {"A-1": "A", "A-2": "A"}, frozenset())
    k = sharedmaps.base_key(frame, "card-key")
    assert k == sharedmaps.base_key(frame, "card-key") != sharedmaps.base_key(frame, "other")
    assert sharedmaps.check_key("m", k) != sharedmaps.check_key("m", "other-base")


def test_own_layer_cards_are_the_claiming_units_and_oecusse():
    own = sharedmaps.own_layer_cards(datasets.resolve("assets/notes"))
    assert {"TL-OE", "SY-QU"} <= own      # Oecusse's own zone; Quneitra, the Golan's claiming unit
    # the claimant cards draw their own ground in its holder's style, so none draws a base
    assert {"RU-KRY", "RU-SVS", "RU-DON", "RU-LUG", "RU-ZAP", "RU-HRS", "CN-TW", "VE-GE"} <= own


def test_the_map_field_stacks_base_then_overlay():
    assert notes.map_field("NGA-b1.svg", "NG-LA-o.svg") == (
        '<span class="wifmap"><img src="NGA-b1.svg"><img src="NG-LA-o.svg"></span>')
    assert notes.map_field("TL-OE-m.svg") == '<span class="wifmap"><img src="TL-OE-m.svg"></span>'
    with pytest.raises(ValueError):
        notes.map_field()


def test_svg_is_the_default_map_format(tmp_path):
    assert RunConfig().map_format == "svg"
    cfg = tmp_path / "c.toml"
    cfg.write_text('[output]\nmap_format = "png"\n', encoding="utf-8")
    assert RunConfig.load(cfg).map_format == "png"
    cfg.write_text('[output]\nmap_format = "gif"\n', encoding="utf-8")
    with pytest.raises(ValueError):
        RunConfig.load(cfg)


def test_the_question_base_is_the_frame_most_cards_share():
    s = lambda f, loc="L": {"frame": f, "locator": loc}  # noqa: E731
    stats = {"A-1": s("x"), "A-2": s("x"), "A-3": s("y"), "A-4": s("y"), "A-5": s("y"), "B-1": s("x"), "B-2": s("x"),
             "B-3": s("y"), "B-4": s("y")}
    got = sharedmaps.question_frames(sharedmaps.frames(stats, {c: c[0] for c in stats}, frozenset()))
    assert {k: f.name for k, f in got.items()} == {("A", ""): "A-b2.svg", ("B", ""): "B-b1.svg"}   # B's tie to the first


def test_the_question_base_key_moves_with_the_cards_it_names():
    (frame,) = sharedmaps.frames({"A-1": {"frame": "x", "locator": "L"}, "A-2": {"frame": "x", "locator": "L"}},
                                 {"A-1": "A", "A-2": "A"}, frozenset())
    plain = sharedmaps.base_key(frame, "k")
    named = sharedmaps.base_key(frame, "k", {"A-1": "One", "A-2": "Two"})
    assert len({plain, named, sharedmaps.base_key(frame, "k", {"A-1": "One", "A-2": "Deux"})}) == 3


def test_the_question_layer_goes_last_and_marks_the_main_map():
    svg = '<svg xmlns="http://www.w3.org/2000/svg" width="1160" height="768" viewBox="0 0 1160 768">\n<g/>\n</svg>\n'
    out = sharedmaps.with_question_layer(svg, '<g class="wifq"/>', 768, 768.0)
    assert out.startswith('<svg data-wifq="0 0 768 768" xmlns=') and out.endswith('<g/>\n<g class="wifq"/></svg>')
    with pytest.raises(ValueError):
        sharedmaps.with_question_layer("<html></html>", "", 1, 1)


def test_the_question_layer_says_how_a_phone_shows_each_card():
    """One card per case, on a 2,000 km canvas: two halves of a country whole, a lone islet ringed, a sliver beside
    readable land waiting for a tile (a ring there would be ambiguous), and a card off the canvas."""
    from shapely.geometry import box

    shapes = {"A-1": box(-5, -5, 0, 5), "A-2": box(0, -5, 5, 5), "A-3": box(8, 8, 8.01, 8.01),
              "A-4": box(5, 0, 5.05, 0.05), "A-5": box(60, 0, 61, 1)}
    store = SimpleNamespace(record=lambda rc: SimpleNamespace(geometry=shapes[rc.value]),
                            drawn_geometry=lambda rc, g: g, countries=lambda: SimpleNamespace(geometry=[]))
    plan = {"main": SimpleNamespace(extent=(-1e6, -1e6, 1e6, 1e6), crs="+proj=laea +lat_0=0 +lon_0=0"),
            "width_px": 768, "height_px": 768}
    names = {c: f"Unit {c[-1]} & co" for c in shapes}
    fragment, how = sharedmaps.question_layer(store, plan, "A", names)
    assert how == {"A-1": "whole", "A-2": "whole", "A-3": "ringed", "A-4": "tile", "A-5": "off-map"}
    assert fragment.count('class="rg"') == 4 and 'data-code="A-5"' not in fragment
    assert fragment.count('class="rh"') == 1 and 'class="rh" vector-effect="non-scaling-stroke" data-code="A-3"' \
        in fragment
    assert 'data-name="Unit 1 &amp; co"' in fragment and '<g class="wifrings" display="none"' in fragment


def test_cards_whose_rings_overlap_wait_for_a_tile():
    """Ruled 2026-11-12 by Jens Nordmark (@nordmarj): Nauru's 14 districts shared one ring, so one tap answered all.
    Two islets a ring apart each keep theirs; two closer than that both go to a tile."""
    from shapely.geometry import box

    shapes = {"A-1": box(8, 8, 8.01, 8.01), "A-2": box(8.03, 8, 8.04, 8.01), "A-3": box(-8, -8, -7.99, -7.99)}
    store = SimpleNamespace(record=lambda rc: SimpleNamespace(geometry=shapes[rc.value]),
                            drawn_geometry=lambda rc, g: g, countries=lambda: SimpleNamespace(geometry=[]))
    plan = {"main": SimpleNamespace(extent=(-1e6, -1e6, 1e6, 1e6), crs="+proj=laea +lat_0=0 +lon_0=0"),
            "width_px": 768, "height_px": 768}
    fragment, how = sharedmaps.question_layer(store, plan, "A", {c: c for c in shapes})
    assert how == {"A-1": "tile", "A-2": "tile", "A-3": "ringed"}
    assert fragment.count('class="rh"') == 3          # the rings stay drawn: they still show where the islets are


def _fake_store(shapes, rows=(), copies=None):
    """A store for `question_layer`: ``shapes`` code -> lon/lat geometry, ``rows`` the codes that are Natural Earth
    rows (the countries layer's index), ``copies`` code -> Natural Earth's copy of a moved card."""
    import pandas as pd

    return SimpleNamespace(record=lambda rc: SimpleNamespace(geometry=shapes[rc.value]),
                           drawn_geometry=lambda rc, g: g,
                           natural_earth_geometry=lambda code: (copies or {})[code],
                           countries=lambda: SimpleNamespace(geometry=[], index=pd.Index(list(rows))))


_PLAN = {"main": SimpleNamespace(extent=(-1e6, -1e6, 1e6, 1e6), crs="+proj=laea +lat_0=0 +lon_0=0"),
         "width_px": 768, "height_px": 768}


def test_a_card_mostly_off_its_base_is_off_the_map_not_a_tile():
    """2026-11-18: Alaska's Panhandle was all USA-b1.svg showed of it, and its tile asked on that sliver. With
    ``min_on_map`` (a country's question base) a card with less of its land on the main map is off it, for an inset;
    one mostly on it, however small, still waits for a tile."""
    from shapely.geometry import box

    shapes = {"A-1": box(-5, -5, 5, 5), "A-2": box(5, 0, 30, 0.05), "A-3": box(5, -1, 5.05, -0.95)}
    store = _fake_store(shapes)
    _, plain = sharedmaps.question_layer(store, _PLAN, "A", {c: c for c in shapes})
    _, ruled = sharedmaps.question_layer(store, _PLAN, "A", {c: c for c in shapes},
                                         min_on_map=sharedmaps.OFF_MAP_MIN_SHARE)
    assert plain == {"A-1": "whole", "A-2": "tile", "A-3": "tile"}
    assert ruled == {"A-1": "whole", "A-2": "off-map", "A-3": "tile"}
    # As a build calls it, a card the rule moves must be listed, its base's key carrying the rule.
    _, listed = sharedmaps.question_layer(store, _PLAN, "A", {c: c for c in shapes},
                                          min_on_map=sharedmaps.OFF_MAP_MIN_SHARE, off_map_cards=frozenset({"A-2"}))
    assert listed == ruled
    with pytest.raises(ValueError, match="A-2 shows"):
        sharedmaps.question_layer(store, _PLAN, "A", {c: c for c in shapes},
                                  min_on_map=sharedmaps.OFF_MAP_MIN_SHARE, off_map_cards=frozenset())


def test_only_a_base_naming_a_card_the_off_map_rule_moves_takes_its_version(monkeypatch):
    (frame,) = sharedmaps.frames({"A-1": {"frame": "x", "locator": "L"}, "A-2": {"frame": "x", "locator": "L"}},
                                 {"A-1": "A", "A-2": "A"}, frozenset())
    monkeypatch.setattr(sharedmaps, "OFF_MAP_CARDS", frozenset({"A-2"}))
    plain, moved = {"A-1": "One"}, {"A-1": "One", "A-2": "Two"}
    keys = (sharedmaps.base_key(frame, "k", plain), sharedmaps.base_key(frame, "k", moved))
    assert keys == (sharedmaps.base_key(frame, "k", plain), sharedmaps.base_key(frame, "k", moved))   # stable
    monkeypatch.setattr(sharedmaps, "OFF_MAP_VERSION", sharedmaps.OFF_MAP_VERSION + 1)
    assert sharedmaps.base_key(frame, "k", plain) == keys[0]          # a base naming no moved card keeps its key
    assert sharedmaps.base_key(frame, "k", moved) != keys[1]          # the base naming A-2 is redrawn
    monkeypatch.setattr(sharedmaps, "OFF_MAP_MIN_SHARE", sharedmaps.OFF_MAP_MIN_SHARE / 2)
    assert sharedmaps.base_key(frame, "k", plain) == keys[0]


def _regions(store, names, tagged, host="X"):
    from src.codes import Level

    regions: dict = {}
    sharedmaps.question_layer(store, _PLAN, host, names, frozenset(tagged), Level.COUNTRY, regions)
    return regions


def test_on_a_region_map_only_a_row_loses_the_ground_drawn_over_it():
    """2026-11-18: Argentine Antarctica, the map's host drawn as its own card, lies wholly inside the British claim
    drawn over it; cut to slivers it was asked on a featureless 196x tile. A Natural Earth row (Australia) still loses
    the ground of a card drawn over it untagged (Cocos); a tagged card that is no row keeps its ground."""
    from shapely.geometry import box

    shapes = {"BIG": box(-5, -5, 5, 5), "IN": box(-2, -2, 2, 2), "ROW": box(-8, -8, -6, -6),
              "ON": box(-7.5, -7.5, -6.5, -6.5)}
    store = _fake_store(shapes, rows=["ROW"])
    names = {c: c for c in shapes}
    alone = _regions(store, names, names)                  # every card tagged: nothing drawn over another
    got = _regions(store, names, {"IN", "ROW"}, host="IN")  # BIG and ON drawn untagged over IN and ROW
    assert abs(got["IN"].area - alone["IN"].area) < 1e-9 * alone["IN"].area
    assert abs(got["ROW"].area - (alone["ROW"].area - alone["ON"].area)) < 1e-6 * alone["ROW"].area


def test_a_region_map_cuts_a_moved_cards_copy_from_every_other_card():
    """2026-11-18: Natural Earth's Australia holds a copy of Cocos offset from the card's own atoll; the drawing cuts it
    and the card's land (`moved_land`), and the planner's regions now do too, so no copy beside the card stands in as
    a wrong answer on Cocos' tile."""
    from shapely.geometry import box

    assert {"CCK", "CXR", "TKL", "BES", "GLP", "MTQ", "MYT", "REU"} <= sharedmaps.moved_land_codes()
    copy, own = box(2, 2, 2.2, 2.2), box(2.1, 2.1, 2.3, 2.3)
    shapes = {"AUS": box(-5, -5, 0, 0).union(copy), "CCK": own}
    store = _fake_store(shapes, rows=["AUS"], copies={"CCK": copy})
    names = {c: c for c in shapes}
    got = _regions(store, names, names, host="AUS")
    alone = _regions(_fake_store({"AUS": box(-5, -5, 0, 0), "CCK": own}, rows=["AUS"]), {"AUS": "AUS"}, {"AUS"})
    assert abs(got["AUS"].area - alone["AUS"].area) < 1e-6 * alone["AUS"].area     # the copy is gone
    assert got["CCK"].area > 0                                                     # the card keeps its own land


def test_a_card_drawn_over_a_moved_card_keeps_its_ground():
    """2026-11-19: the Sahrawi Republic's card (no row, drawn untagged) lies inside Western Sahara's, which
    `UNDER_OTHER_LEVEL0` moves; the cut of Western Sahara's land left it no ground, off every map and asked nowhere.
    Only a row loses the moved card's land."""
    from shapely.geometry import box

    assert {"ESH"} <= sharedmaps.moved_land_codes()
    esh, xsh = box(0, 0, 4, 4), box(2, 0, 4, 4)
    shapes = {"MAR": box(-5, -5, 4, 4), "ESH": esh, "XSH": xsh}
    store = _fake_store(shapes, rows=["MAR"], copies={"ESH": esh})
    names = {c: c for c in shapes}
    got = _regions(store, names, {"MAR", "ESH"}, host="MAR")
    assert abs(got["XSH"].area - got["ESH"].area / 2) < 1e-3 * got["ESH"].area     # its ground kept (canvas px)
    assert got["MAR"].intersection(got["ESH"]).area < 1e-3 * got["ESH"].area       # the row still loses it


def test_the_speck_floor_is_measured_on_the_shape_as_drawn():
    """Ruled 2026-11-19 by Jens Nordmark (@nordmarj): Benin's Littoral was 25.2 phone px2 as a region and 20.3 as drawn
    (lake-punched, simplified), and went unmarked; the floor is now taken on the drawing's own land (`drawn_land`)."""
    from shapely.geometry import box

    s = sharedmaps.PHONE_WIDTH_PX / sharedmaps.SPECK_PHONE_WIDTH_PX     # one phone px per canvas px on the 375 phone
    region = box(10, 10, 16, 15)                                          # 30 px2, 6 px across: visible as a region
    view = box(0, 0, 100, 100)
    assert sharedmaps.speck_markers({"A": region}, {"A"}, s, view) == {}
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100" viewBox="0 0 100 100">'
           '<path class="rg" data-code="A" d="M10 10H14V15H10Z"/></svg>')            # drawn: 20 px2
    shapes = sharedmaps.drawn_land(svg, {"A", "B"}, [("B", box(50, 50, 60, 60))])
    assert shapes["A"].area == pytest.approx(20.0) and shapes["B"].area == pytest.approx(100.0, rel=0.05)
    assert set(sharedmaps.speck_markers({"A": region}, {"A"}, s, view, shapes=shapes)) == {"A"}
    assert sharedmaps.speck_markers({"A": region}, {"A"}, s, view, shapes={}) != {}          # nothing drawn: marked


def _state_store(shapes, rows, states):
    """A store for the dash rule: ``rows`` code -> lon/lat geometry of Natural Earth's rows, ``states`` code -> its
    state (`store.state_of`; a code not given is its own state)."""
    import pandas as pd

    return SimpleNamespace(record=lambda rc: SimpleNamespace(geometry=shapes[rc.value]),
                           drawn_geometry=lambda rc, g: g, state_of=lambda c: states.get(c, c),
                           natural_earth_geometry=lambda c: shapes[c],
                           countries=lambda: SimpleNamespace(geometry=list(rows.values()),
                                                             index=pd.Index(list(rows))))


def test_only_a_card_over_another_states_land_is_dashed():
    """Ruled 2026-11-20 by Jens Nordmark (@nordmarj), "no dashing pointing at the answer": an untagged card is outlined
    dashed only where its land lies on another state's (a claim over Antarctica); one on its own state's row (an atoll
    the drawing has no fill for) is drawn with no outline, its hit path kept. Off, the rule only reports it."""
    from shapely.geometry import box

    from src.codes import Level

    rows = {"ICE": box(-6, -6, 0, 6), "OWN": box(1, -6, 6, 6)}
    shapes = {**rows, "CLM": box(-4, -2, -1, 2), "ATL": box(3, 0, 3.01, 0.01)}
    store = _state_store(shapes, rows, {"CLM": "XYZ", "ATL": "OWN"})
    names = {c: c for c in shapes}
    undashed: list = []
    plain, _ = sharedmaps.question_layer(store, _PLAN, "ICE", names, frozenset(rows), Level.COUNTRY,
                                         undashed=undashed)
    assert plain.count('class="ol"') == 2 and undashed == ["ATL"]
    ruled, _ = sharedmaps.question_layer(store, _PLAN, "ICE", names, frozenset(rows), Level.COUNTRY, dash_rule=True)
    assert ruled.count('class="ol"') == 1 and ruled.count('class="rg"') == 2       # both hit paths kept
    with pytest.raises(sharedmaps.DashRuleUnlisted):
        sharedmaps.check_listed_rules("X-q.svg", False, undashed)
    with pytest.raises(sharedmaps.DashRuleUnlisted):
        sharedmaps.check_listed_rules("X-q.svg", False, [], tagged=frozenset({"GUF"}))
    sharedmaps.check_listed_rules("X-q.svg", True, undashed, tagged=frozenset({"GUF"}))
    # A moved card the drawing cuts out of the row it lay in (Vatican City out of Italy's) overlaps no other card's
    # land: untagged only where too small to draw, it is never dashed.
    rows = {"ITA": box(-6, -6, 6, 6)}
    shapes = {**rows, "VAT": box(0, 0, 0.01, 0.01)}
    store = _state_store(shapes, rows, {})
    off: list = []
    vat, _ = sharedmaps.question_layer(store, _PLAN, "ITA", {c: c for c in shapes}, frozenset(rows), Level.COUNTRY,
                                       dash_rule=True, undashed=off)
    assert "VAT" in sharedmaps.UNDER_OTHER_LEVEL0 and off == ["VAT"] and 'class="ol"' not in vat


def test_a_card_inside_its_own_states_row_is_moved_as_its_own_region():
    """The same ruling: French Guiana, Svalbard, Bouvet Island and the Pratas Islands have no Natural Earth row of
    their own and lie wholly in their state's; they are cut out of it and drawn tagged (`moved_land`). A claim lying
    in another state's row is no such card."""
    from shapely.geometry import box

    assert sharedmaps.LUMPED_LEVEL0 == {"BVT", "GUF", "PFA", "SJM"}
    assert sharedmaps.LUMPED_LEVEL0 <= sharedmaps.moved_land_codes()
    rows = {"FRA": box(-6, -6, 6, 6), "ATA": box(10, 10, 20, 20)}
    shapes = {**rows, "GUF": box(-1, -1, 1, 1), "XQA": box(11, 11, 12, 12)}
    store = _state_store(shapes, rows, {"GUF": "FRA", "XQA": "ARG"})
    assert sharedmaps.lumped_rows(store, ["GUF", "XQA", "FRA"]) == {"GUF": 1.0}


def test_a_whole_map_drops_a_ring_mostly_off_its_edge_unless_asked_there(monkeypatch):
    """Ruled 2026-11-20 by Jens Nordmark (@nordmarj): a whole map keeps the rings of the cards asked elsewhere as wrong
    answers, but drops a ring part more than `EDGE_RING_MAX_OFF` outside it (Brazil's on Antarctica's map, 99% off);
    a card asked on the map keeps its own ring however it lies."""
    from shapely.geometry import box

    shapes = {"A": box(-5, -5, 0, 5), "E": box(8.99, 0, 9.05, 0.01)}      # E straddles the right edge
    store = _fake_store(shapes)
    names = {c: c for c in shapes}
    off: list = []
    kept, how = sharedmaps.question_layer(store, _PLAN, "A", names, whole_map=True, asked=frozenset({"A"}),
                                          edge_dropped=off)
    assert how["E"] == "ringed" and kept.count('class="rh"') == 1
    assert [c for c, _ in off] == ["E"] and off[0][1] > sharedmaps.EDGE_RING_MAX_OFF
    dropped, _ = sharedmaps.question_layer(store, _PLAN, "A", names, whole_map=True, asked=frozenset({"A"}),
                                           edge_rule=True)
    assert dropped.count('class="rh"') == 0
    # A card asked on the map keeps its own ring while at most half of it is off (F); one more than half off is
    # asked on a tile instead ("Zoomed tile", ruled 2026-11-22: the Chatham Islands), only where listed.
    shapes2 = {**shapes, "F": box(8.97, 2, 9.0, 2.01)}
    store2, names2 = _fake_store(shapes2), {c: c for c in shapes2}
    own: list = []
    asked, how2 = sharedmaps.question_layer(store2, _PLAN, "A", names2, whole_map=True, asked=frozenset({"A", "F"}),
                                            edge_rule=True, edge_dropped=own)
    assert how2["F"] == "ringed" and 'class="rh" vector-effect="non-scaling-stroke" data-code="F"' in asked
    assert [c for c, _ in own] == ["E"]                                  # E, asked elsewhere here, dropped
    with pytest.raises(sharedmaps.EdgeAskedUnlisted, match="E"):
        sharedmaps.question_layer(store, _PLAN, "A", names, whole_map=True, asked=frozenset({"A", "E"}),
                                  edge_rule=True)
    monkeypatch.setattr(sharedmaps, "EDGE_ASKED_CARDS", frozenset({"E"}))
    tiled, how3 = sharedmaps.question_layer(store, _PLAN, "A", names, whole_map=True, asked=frozenset({"A", "E"}),
                                            edge_rule=True)
    assert how3["E"] == "tile" and tiled.count('class="rh"') == 0
    with pytest.raises(sharedmaps.EdgeRingsUnlisted):
        sharedmaps.check_listed_rules("X-q.svg", True, [], False, off)


def test_a_bases_globe_locator_is_the_clip_box_right_of_its_main_map():
    """The click card borrows the base's globe locator (ruled 2026-11-21 by Jens Nordmark (@nordmarj)): the clip box
    right of the main map at the origin, the lowest where there are several; none where the base draws none."""
    from src.sharedmaps import base_locator
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="1492" height="768" viewBox="0 0 1492 768"><defs>'
           '<clipPath id="c0"><rect x="0" y="0" width="1100" height="768"/></clipPath>'
           '<clipPath id="c1"><rect x="1116.896" y="392.448" width="358.656" height="358.656"/></clipPath>'
           '</defs><g clip-path="url(#c1)"><g stroke="#7a2318"><path d="m0 0 9 0"/></g></g></svg>')
    assert base_locator(svg) == "1492 768 1116.896 392.448 358.656 358.656"
    assert base_locator(svg.replace('data-x', '')) == base_locator('<svg data-wifq="0 0 1100 768" ' + svg[5:])
    lone = svg.replace('<clipPath id="c1"><rect x="1116.896" y="392.448" width="358.656" height="358.656"/>'
                       '</clipPath>', '')
    assert base_locator(lone) is None


def test_a_locator_with_no_outline_of_the_main_map_gets_a_dot_for_the_country():
    """A country whose main map is under `render.PANEL_FRAME_MIN_PX` on its locator (Barbados) has no outline there, and
    a card's own dot is in its overlay, so its question maps' locator would mark nothing: the dot's centre, the panel's,
    follows the box. An outline drawn anywhere else on the base (a ring on the main map, a question ring) is no mark."""
    from src.sharedmaps import base_locator
    head = ('<svg xmlns="http://www.w3.org/2000/svg" width="1160" height="768" viewBox="0 0 1160 768"><defs>'
            '<clipPath id="c0"><rect x="0" y="0" width="768" height="768"/></clipPath>'
            '<clipPath id="c1"><rect x="784.896" y="392.448" width="358.656" height="358.656"/></clipPath></defs>')
    line = '<g transform="scale(0.1)"><g fill="none" stroke="#7a2318"><path d="m0 0 9 0"/></g></g></g>'
    main, panel = '<g clip-path="url(#c0)">' + line, '<g clip-path="url(#c1)">'
    land = panel + '<g fill="#dcdcdc" stroke="#a8a8a8"><path d="m0 0 9 0 0 9z"/></g></g>'
    box = "1160 768 784.896 392.448 358.656 358.656"
    assert base_locator(head + main + land + "</svg>") == box + " 964.224 571.776"
    assert base_locator(head + main + land + '<g class="wifq"></g>' + panel + line + "</svg>") == box + " 964.224 571.776"
    assert base_locator(head + main + land + panel + line + "</svg>") == box


# --- a card the claimed-ground paint covers (ruled 2026-11-26 by Jens Nordmark (@nordmarj)) ---------------------

def _painted_map():
    """A subdivision map drawn as `wif_map.engine` draws a country with claimed ground (Ukraine's): the
    world first in the foreign land's fill, then the tagged sibling fills, then the claimed-ground paint in that fill
    over them, with no edge. ``S`` is Sevastopol (a speck at the tip of ``C``), ``C`` Crimea, both 99% under the paint;
    ``P`` partly under it (30%), ``F`` free of it; a hit path drawn after the paint (an untagged card) is no fill the
    paint covers. In lon/lat and as the canvas px `question_layer` projects ``_PLAN`` to."""
    from shapely.geometry import box

    fill = "#dcdcdc"
    shapes = {"C": box(0.0, 0.0, 3.0, 2.0), "S": box(-0.4, 0.0, 0.0, 0.4), "P": box(0.0, 2.0, 3.0, 5.0),
              "F": box(-5.0, 2.0, -1.0, 5.0)}
    to_px = sharedmaps.canvas_px(_PLAN)
    px = {c: to_px(g) for c, g in shapes.items()}
    claimed = to_px(box(-0.5, -0.1, 3.1, 2.9))         # covers C and S, and the lower 30% of P
    d = sharedmaps._path_d
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="768" height="768" viewBox="0 0 768 768">'
           f'<g fill="{fill}" stroke="#a8a8a8"><path d="{d(to_px(box(-8, -8, 8, 8)))}"/></g>'
           '<g fill="#eeeae4" stroke="#8c8c8c">'
           + "".join(f'<path class="rg" data-code="{c}" d="{d(g)}"/>' for c, g in px.items())
           + f'</g><g fill="{fill}"><path d="{d(claimed)}"/></g>'
           f'<g class="wifq" fill="#000" fill-opacity="0"><path class="rg" data-code="U" d="{d(px["C"])}"/></g></svg>')
    return shapes, px, svg


def test_painted_over_finds_the_claimed_ground_paint_drawn_over_a_tagged_fill():
    """Only an untagged path in the foreign land's fill drawn after a card's fill covers it: the world under every
    fill does not, nor does a fill drawn after the paint. A map with no such paint reads nothing."""
    _shapes, px, svg = _painted_map()
    got = sharedmaps.painted_over(svg)
    assert set(got) == {"C", "S", "P"}                                         # F free of it; U drawn after it
    for code, share in (("C", 1.0), ("S", 1.0), ("P", 0.3)):
        land, under = got[code]
        assert land.area == pytest.approx(px[code].area, rel=0.01)
        assert under.area / land.area == pytest.approx(share, abs=0.04), code
    assert set(sharedmaps.painted_over(svg, {"S"})) == {"S"}
    unpainted = svg.replace('<g fill="#dcdcdc"><path', '<g fill="#eeeae4"><path', 1)
    assert sharedmaps.painted_over(unpainted) == {}


def _layer(svg, shapes, **kw):
    store = _fake_store(shapes)
    painted: list = []
    fragment, how = sharedmaps.question_layer(store, _PLAN, "A", {c: c for c in shapes}, frozenset(shapes),
                                              no_ring=frozenset({"S"}), drawn_svg=svg, painted=painted, **kw)
    return fragment, painted


def test_a_speck_under_the_paint_is_marked_and_a_painted_card_outlined_on_the_front_only():
    """Ruled 2026-11-26 by Jens Nordmark (@nordmarj), "Half, as shown": Sevastopol, 99% under Ukraine's claimed-ground
    paint, shows 0.4 px2 on a phone and would take no mark with its floor read on the tagged fill under the paint; and
    the paint draws Crimea's and Somaliland's edges away. With the rule, the speck's floor is taken on the land left
    visible (the 2026-11-19 ruling: "the shape as drawn"), so S is marked, and a card at least `DASH_OTHER_SHARE`
    under the paint (S, C) is outlined dashed; P (30%) and F stay as they are. Both go in the rings' group the front
    shows and an `<img>` never draws."""
    import re

    shapes, _px, svg = _painted_map()
    plain, seen = _layer(svg, shapes)
    assert 'class="mk"' not in plain and 'class="ol"' not in plain           # off: nothing drawn, both reported
    assert sorted(seen) == [("dash", "C"), ("dash", "S"), ("mark", "S")]
    ruled, seen_ruled = _layer(svg, shapes, painted_rule=True)
    assert sorted(seen_ruled) == sorted(seen)
    assert re.findall(r'class="mk"[^>]*data-code="([^"]+)"', ruled) == ["S"]
    assert ruled.count('class="ol"') == 2
    rings = ruled.index('<g class="wifrings" display="none"')
    assert ruled.index('class="mk"') > rings and ruled.index('class="ol"') > rings   # the front only
    # What else the layer draws is unchanged: the hit paths and the rings.
    strip = lambda t: re.sub(r'<path class="(mk|ol)"[^>]*/>', "", t)                 # noqa: E731
    assert strip(ruled) == strip(plain)
    # A build raises where the rule would change a map its list does not name.
    with pytest.raises(sharedmaps.PaintedOverUnlisted, match="outline C; outline S; mark S"):
        sharedmaps.check_listed_rules("A-b1.svg", False, [], painted=seen)
    sharedmaps.check_listed_rules("A-b1.svg", False, [], painted_rule=True, painted=seen)
    sharedmaps.check_listed_rules("A-b1.svg", False, [], painted=[])


def test_a_map_with_no_claimed_ground_paint_is_left_as_it_was():
    """The rule changes nothing where nothing is painted over a card: no report, and the same fragment on or off."""
    shapes, _px, svg = _painted_map()
    unpainted = svg.replace('<g fill="#dcdcdc"><path', '<g fill="#eeeae4"><path', 1)
    plain, seen = _layer(unpainted, shapes)
    ruled, _ = _layer(unpainted, shapes, painted_rule=True)
    assert seen == [] and ruled == plain


def test_only_a_base_the_painted_over_rule_lists_takes_its_version(monkeypatch):
    (frame,) = sharedmaps.frames({"A-1": {"frame": "x", "locator": "L"}, "A-2": {"frame": "x", "locator": "L"}},
                                 {"A-1": "A", "A-2": "A"}, frozenset())
    q = {"A-1": "One", "A-2": "Two"}
    plain, listed = sharedmaps.base_key(frame, "k", q), sharedmaps.base_key(frame, "k", q, painted_rule=True)
    assert plain != listed and sharedmaps.base_key(frame, "k", q, painted_rule=True) == listed
    monkeypatch.setattr(sharedmaps, "PAINTED_OVER_VERSION", sharedmaps.PAINTED_OVER_VERSION + 1)
    assert sharedmaps.base_key(frame, "k", q) == plain                      # an unlisted base keeps its key
    assert sharedmaps.base_key(frame, "k", q, painted_rule=True) != listed   # a listed one is redrawn


# --- a tap card without a locator borrows its country's (ruled 2027-01-01 by Jens Nordmark (@nordmarj)) ------------


def test_a_tap_card_borrows_the_base_most_of_its_country_takes_the_locator_from(monkeypatch):
    from src import cli

    monkeypatch.setattr(sharedmaps, "base_locator", lambda text: text or None)
    questions = {"RU-A": "RUS-q.svg", "RU-B": "RUS-q3-1-2.svg", "RU-C": "RUS-q.svg", "RU-KDA": "RUS-q4-5-8.svg",
                 "CN-11": "CHN-q.svg", "CN-3209": "CHN-l2-q.svg", "FRA": "M49-155-q.svg", "AQ-1": "ATF-q.svg"}
    shared = {"RU-A": "RUS-b1.svg", "RU-B": "RUS-b2.svg", "RU-C": "RUS-b2.svg", "CN-11": "CHN-b1.svg",
              "FRA": "FRA-b1.svg", "AQ-1": "ATF-b1.svg"}
    lent = cli._lent_bases(questions, shared, {"RUS-b1.svg": "one", "RUS-b2.svg": "two", "CHN-b1.svg": "china",
                                               "ATF-b1.svg": ""}.__getitem__)
    assert lent == {"RUS": ("RUS-b2.svg", "two"), "CHN": ("CHN-b1.svg", "china")}   # a base with no locator lends none
    assert [cli._question_stem(q) for q in ("NPL-q.svg", "ESP-l2-q3-1-2.svg", "PSE-a-q.svg", "M49-155-q.svg")] == [
        "NPL", "ESP-l2", "PSE", None]                       # the second level asks on a map of its own


def test_the_borrowed_base_is_the_one_with_a_locator(monkeypatch):
    from src import cli

    monkeypatch.setattr(sharedmaps, "base_locator", lambda text: text or None)
    lent = cli._lent_bases({"A": "XXX-q.svg", "B": "XXX-q.svg", "C": "XXX-q.svg"},
                           {"A": "XXX-b1.svg", "B": "XXX-b1.svg", "C": "XXX-b2.svg"},
                           {"XXX-b1.svg": "", "XXX-b2.svg": "box"}.__getitem__)
    assert lent == {"XXX": ("XXX-b2.svg", "box")}
