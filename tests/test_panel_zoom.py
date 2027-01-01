"""A deeper detail panel for the near-empty cards (ruled 2026-10-16 by Jens Nordmark (@nordmarj)).

Only a card `panel_zoom.tsv` lists: its panel is framed on the row's floor instead of `min_extent_m`, and
where the row's `context` is `overture` it is drawn from Overture's coast, water and reefs - the coast
divided among the units the datasets draw (`panel_partition`), the card's own reefs in `REEF_STYLE`, every
other in `NEUTRAL_REEF_STYLE`. A panel never mixes Overture's coast with a dataset's outline. Only a listed
card's key moves.
"""

from types import SimpleNamespace

import geopandas as gpd
import pytest
from shapely.geometry import box

from src import boundaries, datastamp
from wif_map import render
from src.codes import Level, RegionCode
from wif_map.render import (DEFAULT_SPEC, ContextLayer, PanelZoom, choose_detail_subject, detail_reach,
                        overture_panel, panel_partition)
from src import datasets

CAY = box(5.0, 5.0, 5.004, 5.004)                 # ~440 m: a speck in a 40 km panel


def _write(tmp_path, text):
    path = tmp_path / boundaries.PANEL_ZOOM_FILE
    path.write_text(text, encoding="utf-8")
    return path


# --- the table ------------------------------------------------------------------------------------

def test_the_table_reads_and_refuses_every_bad_row_at_once(tmp_path):
    header = "code\tfloor_km\tcontext\treason\tevidence\n"
    good = _write(tmp_path, header + "VAT\t5\toverture\ta speck\tmeasured\nNRU.6_1\t10\tdataset\tsmall\tmeasured\n")
    rows = boundaries.load_panel_zoom(good)
    assert set(rows) == {"VAT", "NRU.6_1"} and rows["VAT"]["context"] == "overture"
    bad = _write(tmp_path, header + "A\tfive\tdataset\tr\te\nB\t5\tosm\tr\te\nC\t5\tdataset\t\te\n"
                 "D\t-1\tdataset\tr\te\nA\t5\tdataset\tr\te\n")
    with pytest.raises(ValueError) as err:
        boundaries.load_panel_zoom(bad)
    for code in ("A", "B", "C", "D"):
        assert f"{code}" in str(err.value)
    # The second A is a good row: the first was refused, so it is not listed twice.
    assert str(err.value).count("line") == 4
    assert boundaries.load_panel_zoom(tmp_path / "absent.tsv") == {}


def test_the_optional_frame_point_column_reads_and_refuses_a_bad_point(tmp_path):
    header = "code\tfloor_km\tcontext\tframe_point\treason\tevidence\n"
    good = _write(tmp_path, header + "MH-KIL\t5\tdataset\t5.643323, 169.119562\tr\te\nVAT\t5\toverture\t\tr\te\n")
    rows = boundaries.load_panel_zoom(good)
    assert boundaries.parse_frame_point(rows["MH-KIL"]["frame_point"]) == (169.119562, 5.643323)
    assert boundaries.parse_frame_point(rows["VAT"]["frame_point"]) is None
    bad = _write(tmp_path, header + "A\t5\tdataset\t5.6\tr\te\nB\t5\tdataset\t95, 10\tr\te\nC\t5\tdataset\tx, y\tr\te\n")
    with pytest.raises(ValueError) as err:
        boundaries.load_panel_zoom(bad)
    assert str(err.value).count("line") == 3


# --- the floor ------------------------------------------------------------------------------------

def test_the_floor_replaces_min_extent_for_the_panel_only():
    plain = choose_detail_subject(CAY, 358.0, DEFAULT_SPEC)
    deep = choose_detail_subject(CAY, 358.0, DEFAULT_SPEC, floor_m=5000.0)
    width = lambda chosen: chosen[2][2] - chosen[2][0]  # noqa: E731
    pad = 1 + 2 * DEFAULT_SPEC.detail_pad_fraction
    assert width(plain) == pytest.approx(DEFAULT_SPEC.min_extent_m * pad)
    assert width(deep) == pytest.approx(5000.0 * pad)


def test_a_listed_card_frames_its_panel_on_the_floor_and_leaves_the_map_alone():
    """`engine.Card.decide` on the cay, with and without its `panel_zoom.tsv` row."""
    from tests.test_off_canvas import decide_synthetic

    plain, _ = decide_synthetic(CAY, min_canvas_km=3000.0)
    deep, _ = decide_synthetic(CAY, min_canvas_km=3000.0, panel_zoom={"floor_km": "5", "context": "dataset"})
    assert plain["canvases"]["main"] == deep["canvases"]["main"]
    pad = 1 + 2 * DEFAULT_SPEC.detail_pad_fraction
    extent = deep["canvases"]["detail"]["extent"]
    assert extent[2] - extent[0] == pytest.approx(5000.0 * pad)


# --- the part a point names (ruled 2026-10-20 by Jens Nordmark (@nordmarj), Kili) ----------------------

ATOLL = box(5.0, 5.0, 5.2, 5.2)                   # ~22 km: the dominant landmass
SEAT = box(15.0, 5.0, 15.01, 5.01)                # ~1 km, ~1,100 km east: the seat


def test_part_at_takes_the_polygon_holding_the_point_else_the_nearest():
    from shapely.geometry import MultiPolygon

    both = MultiPolygon([ATOLL, SEAT])
    assert render.part_at(both, (15.005, 5.005)).equals(SEAT)
    assert render.part_at(both, (15.1, 5.0)).equals(SEAT)          # in the sea, nearest the seat
    assert render.part_at(both, (5.25, 5.1)).equals(ATOLL)
    assert render.part_at(SEAT, (0.0, 0.0)).equals(SEAT)         # one polygon is always its own part


def test_a_frame_point_frames_the_panel_on_its_part_and_none_frames_as_before():
    from shapely.geometry import MultiPolygon

    both = MultiPolygon([ATOLL, SEAT])
    plain = choose_detail_subject(both, 358.0, DEFAULT_SPEC, floor_m=5000.0)
    on_seat = choose_detail_subject(both, 358.0, DEFAULT_SPEC, floor_m=5000.0, frame_point=(15.005, 5.005))
    assert plain[0].equals(ATOLL)
    assert on_seat[0].equals(SEAT)
    pad = 1 + 2 * DEFAULT_SPEC.detail_pad_fraction
    assert on_seat[2][2] - on_seat[2][0] == pytest.approx(5000.0 * pad)
    assert choose_detail_subject(both, 358.0, DEFAULT_SPEC, floor_m=5000.0, frame_point=None)[0].equals(ATOLL)


# --- the partition --------------------------------------------------------------------------------

def test_ground_outside_every_polygon_goes_to_the_nearest_unit():
    west, east = box(0, 0, 40, 100), box(60, 0, 100, 100)
    zones = panel_partition([west, east], (0, 0, 100, 100), 1.0)
    # Each keeps its own polygon, and the gap between them is split down the middle.
    assert zones[0].contains(box(1, 1, 39, 99)) and zones[1].contains(box(61, 1, 99, 99))
    assert zones[0].contains(box(41, 10, 49, 90)) and zones[1].contains(box(51, 10, 59, 90))
    assert zones[0].intersection(zones[1]).area == pytest.approx(0.0, abs=1e-6)
    assert zones[0].union(zones[1]).area == pytest.approx(100 * 100)


def test_ground_two_polygons_cover_goes_to_the_earlier_unit():
    card, sibling = box(0, 0, 50, 50), box(25, 0, 100, 50)
    zones = panel_partition([card, sibling], (0, 0, 100, 50), 1.0)
    assert zones[0].area == pytest.approx(50 * 50)
    assert zones[1].area == pytest.approx(50 * 50)


# --- Overture's panel -----------------------------------------------------------------------------

def _chosen(floor_m=5000.0):
    return choose_detail_subject(CAY, 358.0, DEFAULT_SPEC, floor_m=floor_m)


def _panel(coast, reefs=(), layers=()):
    _subject, crs, extent = _chosen()
    zoom = PanelZoom(floor_m=5000.0, coast=lambda _bbox: list(coast), reefs=lambda _bbox: list(reefs))
    return overture_panel(CAY, list(layers), crs, extent, 358.0, detail_reach(_subject, extent), zoom,
                          DEFAULT_SPEC), crs


def test_the_cards_outline_is_its_share_of_overtures_coast():
    # Overture draws the cay larger and shifted; the panel's outline is Overture's, not the dataset's.
    island = box(5.0005, 5.0005, 5.006, 5.005)
    drawn, crs = _panel([island])
    expected = gpd.GeoSeries([island], crs="EPSG:4326").to_crs(crs).iloc[0]
    assert drawn.subject.symmetric_difference(expected).area < 1e-3 * expected.area


def test_land_in_no_polygon_is_nobodys_and_a_reef_touching_it_is_neutral():
    # Ruled 2026-10-17 by Jens Nordmark (@nordmarj): an islet 2 km off, in no unit's polygon, is plain country
    # land, not the nearest unit's; a reef band touching the cay and that islet touches land that is nobody's, so
    # it is neutral whole (the Prickly Pear Cays' long reef and Seal Island); a reef touching the cay alone is the
    # card's.
    islet = box(5.02, 5.0, 5.022, 5.002)
    band = box(4.999, 4.9995, 5.023, 5.0015)
    fringe = box(4.9995, 5.0035, 5.0045, 5.0045)
    drawn, _ = _panel([box(5.0, 5.0, 5.004, 5.004), islet], [band, fringe])
    assert drawn.subject.geom_type == "Polygon"                      # the cay alone
    assert drawn.own_reefs is not None and drawn.other_reefs is not None
    assert drawn.other_reefs.area > drawn.own_reefs.area             # the band neutral, the fringe the card's
    land = [layer for layer in drawn.layers if layer.role in render.LAND_ROLES]
    assert [layer.role for layer in land] == ["siblings"] and len(land[0].frame) == 1


def test_an_islet_on_the_cards_own_atoll_is_the_cards_and_so_is_the_atolls_reef():
    # The cay and the islet on the rim of one reef ring round a lagoon (Ujae's): the islet is the card's
    # land, and the ring, touching only the card's land, is the card's reef.
    islet = box(5.02, 5.0, 5.022, 5.002)
    ring = box(4.996, 4.996, 5.025, 5.008).difference(box(5.0, 5.0, 5.019, 5.006))
    drawn, _ = _panel([box(5.0, 5.0, 5.004, 5.004), islet], [ring])
    assert drawn.subject.geom_type == "MultiPolygon" and len(drawn.subject.geoms) == 2
    assert drawn.own_reefs is not None and drawn.other_reefs is None
    assert not any(layer.role in render.LAND_ROLES for layer in drawn.layers)


def test_an_atoll_is_found_by_geometry():
    from shapely.geometry import Point

    from wif_map.render import atolls

    closed = box(0, 0, 100, 100).difference(box(10, 10, 90, 90))              # a ring round its lagoon
    # The same ring open at a pass: no hole, but a thin ring round its hull's centre.
    passes = closed.difference(box(45, -1, 55, 11))
    band = box(0, 0, 100, 15)                                                  # a fringing band
    crescent = Point(50, 50).buffer(50).difference(Point(50, 50).buffer(40)).difference(box(0, 0, 100, 50))
    fringe = Point(50, 50).buffer(30).difference(Point(50, 50).buffer(20))    # round an island: a hole too
    assert [extent.area for _ring, extent in atolls([closed])] == [100 * 100]
    found = atolls([passes])
    assert len(found) == 1 and found[0][1].area == pytest.approx(100 * 100)
    assert atolls([band]) == [] and atolls([crescent]) == []
    assert len(atolls([fringe])) == 1                     # its "lagoon" is the island, the card's anyway
    assert atolls([]) == []


def test_a_reef_touching_the_card_and_another_units_land_is_neutral():
    # Ruled 2026-10-17 by Jens Nordmark (@nordmarj): the reef between the cay and a neighbour's island touches
    # both, so it is neutral whole; a reef touching the cay and land that is nobody's (the islet of the test
    # above) stays the card's.
    neighbour = box(5.010, 5.0, 5.014, 5.004)
    world = ContextLayer(frame=gpd.GeoDataFrame(geometry=[neighbour], crs="EPSG:4326"), role="world")
    shared = box(5.004, 5.001, 5.010, 5.003)
    drawn, _ = _panel([box(5.0, 5.0, 5.004, 5.004), neighbour], [shared], [world])
    assert drawn.own_reefs is None and drawn.other_reefs is not None


def test_land_within_reach_of_the_card_is_the_cards():
    # Overture's coast 200 m wider than the dataset's cay: the strip is the card's, as the coasts' mismatch.
    wider = box(4.998, 4.998, 5.006, 5.006)
    drawn, crs = _panel([wider])
    expected = gpd.GeoSeries([wider], crs="EPSG:4326").to_crs(crs).iloc[0]
    assert drawn.subject.symmetric_difference(expected).area < 1e-3 * expected.area


def test_a_neighbours_land_and_reef_are_drawn_as_the_neighbours():
    neighbour = box(5.015, 4.99, 5.03, 5.02)
    world = ContextLayer(frame=gpd.GeoDataFrame(geometry=[neighbour], crs="EPSG:4326"), role="world")
    their_reef = box(5.012, 4.99, 5.014, 5.02)            # nearer the neighbour's outline than the card's
    drawn, _ = _panel([box(5.0, 5.0, 5.004, 5.004), neighbour], [their_reef], [world])
    assert drawn.own_reefs is None and drawn.other_reefs is not None
    roles = [layer.role for layer in drawn.layers if layer.role in render.LAND_ROLES]
    assert roles == ["world"]


def test_no_overture_land_in_the_cards_share_is_refused():
    with pytest.raises(ValueError, match="would draw nothing of the card"):
        _panel([box(5.03, 5.03, 5.035, 5.035)], layers=[ContextLayer(
            frame=gpd.GeoDataFrame(geometry=[box(5.025, 5.025, 5.04, 5.04)], crs="EPSG:4326"), role="world")])


def test_an_overture_panel_renders():
    zoom = PanelZoom(floor_m=5000.0, coast=lambda _bbox: [box(5.0005, 5.0005, 5.006, 5.005)],
                     reefs=lambda _bbox: [box(4.998, 4.998, 5.008, 5.007)])
    subject = choose_detail_subject(CAY, 358.0, DEFAULT_SPEC, floor_m=5000.0)
    assert _draw_panel(CAY, subject, panel_zoom=zoom) != _draw_panel(CAY, subject)


def _draw_panel(geometry, subject, **kwargs):
    """The detail panel alone, as `engine.Card.draw_detail_stored` draws a wrapped card's: the PNG bytes of
    `render._draw_detail_panel` on ``subject``."""
    import io

    import matplotlib.pyplot as plt

    px = 358.0
    fig = plt.figure(figsize=(px / DEFAULT_SPEC.dpi, px / DEFAULT_SPEC.dpi), dpi=DEFAULT_SPEC.dpi)
    try:
        render._draw_detail_panel(fig, geometry, [], DEFAULT_SPEC, [0.0, 0.0, 1.0, 1.0], subject, **kwargs)
        out = io.BytesIO()
        fig.savefig(out, format="png", dpi=DEFAULT_SPEC.dpi, transparent=True)
        return out.getvalue()
    finally:
        plt.close(fig)


def test_only_a_listed_overture_panel_punches_a_rivers_polygon():
    # The Tiber beside the Vatican; `panel_water.tsv`'s panels and every other canvas keep no rivers.
    assert boundaries.PANEL_ZOOM_WATER_KINDS["river"] == ("river",)
    assert "river" not in boundaries.OVERTURE_WATER_KINDS
    assert "'river'" in boundaries._overture_water_wanted(boundaries.PANEL_ZOOM_WATER_KINDS)
    assert "'river'" not in boundaries._overture_water_wanted()


# --- the key --------------------------------------------------------------------------------------

def test_only_a_listed_card_carries_the_component_and_its_prose_moves_nothing():
    row = {"code": "VAT", "floor_km": "5", "context": "overture", "reason": "a speck", "evidence": "x"}
    stamp = datastamp.DatasetStamp(world="w", _store=SimpleNamespace(panel_zoom={"VAT": row}), _cfg=None)
    vat = RegionCode(value="VAT", level=Level.COUNTRY, country="VAT")
    smr = RegionCode(value="SMR", level=Level.COUNTRY, country="SMR")
    assert stamp.key(smr) == "w"
    assert stamp.key(vat) != "w"
    reworded = SimpleNamespace(panel_zoom={"VAT": {**row, "reason": "tiny", "evidence": "y"}})
    assert datastamp.DatasetStamp(world="w", _store=reworded, _cfg=None).key(vat) == stamp.key(vat)
    for change in ({"floor_km": "2"}, {"context": "dataset"}, {"frame_point": "43.9, 12.45"}):
        moved = SimpleNamespace(panel_zoom={"VAT": {**row, **change}})
        assert datastamp.DatasetStamp(world="w", _store=moved, _cfg=None).key(vat) != stamp.key(vat)
    # The frame_point column, empty, moves nothing: every row's key is the one it had before the column.
    empty = SimpleNamespace(panel_zoom={"VAT": {**row, "frame_point": ""}})
    assert datastamp.DatasetStamp(world="w", _store=empty, _cfg=None).key(vat) == stamp.key(vat)


def test_an_overture_rows_key_holds_the_rows_its_panel_can_read_never_the_release(monkeypatch):
    """Ruled 2026-10-22 by Jens Nordmark (@nordmarj): the coast, reef and water rows in the panel's read box."""
    from src import overture

    row = {"code": "VAT", "floor_km": "5", "context": "overture", "reason": "a speck", "evidence": "x"}
    vat = RegionCode(value="VAT", level=Level.COUNTRY, country="VAT")

    def store(rows):
        return SimpleNamespace(panel_zoom={"VAT": row}, detail_read_box=lambda code, spec: (12.4, 41.85, 12.5, 41.95),
                               overture_base_digest=lambda which, box: rows.get(which, []))

    rows = {"coast": [["c1", "11"]], "reefs": [], "zoom_water": [["w1", "22"], ["w2", "33"]]}
    first = datastamp.DatasetStamp(world="w", _store=store(rows), _cfg=None).key(vat)
    monkeypatch.setattr(overture, "RELEASE", "2099-01-01.0")
    assert datastamp.DatasetStamp(world="w", _store=store(rows), _cfg=None).key(vat) == first
    for which in ("coast", "reefs", "zoom_water"):
        changed = {**rows, which: [*rows[which], ["new", "44"]]}
        assert datastamp.DatasetStamp(world="w", _store=store(changed), _cfg=None).key(vat) != first


def test_the_read_box_holds_the_panels_own_extent():
    """`render.detail_read_box` frames as `choose_detail_subject` does, then pads: the panel's lon/lat box is inside."""
    island = box(12.44, 41.89, 12.46, 41.91)
    subject, crs, extent = render.choose_detail_subject(island, 300.0, render.DEFAULT_SPEC, floor_m=5000.0)
    inner = render._lonlat_bounds(extent, crs)
    outer = render.detail_read_box(island, render.DEFAULT_SPEC, floor_m=5000.0)
    assert outer[0] < inner[0] and outer[1] < inner[1] and outer[2] > inner[2] and outer[3] > inner[3]


SWEEP_ATOLLS = {"MV-00", "MV-03", "MV-04", "MV-08", "MV-12", "MV-13", "MV-14", "MV-17", "MV-20", "MV-23",
                "MV-24", "MV-25", "MV-26", "MV-27", "MH-AUR", "MH-KWA", "MH-LIK", "MH-MAL", "MH-NMU", "MH-WTJ"}

INSPECTION_FLOORS = {
    "GGY.1_1": ("20", "dataset"), "GQ-AN": ("20", "dataset"), "UM-71": ("10", "dataset"), "UM-95": ("20", "dataset"),
    "AG-11": ("5", "dataset"), "BMU.4_1": ("15", "overture"), "BMU.8_1": ("20", "overture"),
    "BMU.6_1": ("20", "overture"), "BMU.7_1": ("5", "overture"),
}


def test_the_committed_table_lists_the_rulings_cards():
    rows = boundaries.load_panel_zoom(boundaries.panel_zoom_path(SimpleNamespace(notes_file=None)))
    ruled_75 = {
        "AIA.18_1": ("5", "overture"), "AIA.16_1": ("5", "overture"), "MH-LIB": ("5", "overture"),
        "VAT": ("5", "overture"), "SC-26": ("5", "dataset"), "SC-27": ("5", "dataset"),
        "SC-17": ("5", "dataset"), "TUV.4_1": ("5", "dataset"), "NR-06": ("10", "overture"),
        "NR-01": ("10", "overture"), "AIA.7_1": ("10", "overture"), "MH-UJA": ("40", "overture"),
        "MCO": ("5", "overture"),
    }   # Nauru's two on Overture's coast, as every island panel ruled 2026-11-07
    assert {code: (rows[code]["floor_km"], rows[code]["context"]) for code in ruled_75 if code in rows} == ruled_75
    # The island panels ruled 2026-11-07 by Jens Nordmark (@nordmarj): Overture's coast, five kept on their dataset
    assert {c: rows[c]["context"] for c in ("SGP", "MAC", "GR-69", "BVT", "MT-21", "BMU.9_1", "NR-07")} == \
        dict.fromkeys(("SGP", "MAC", "GR-69", "BVT", "MT-21", "BMU.9_1", "NR-07"), "overture")
    assert {c: rows[c]["context"] for c in ("MT-20", "MT-58", "MT-60", "BMU.2_1")} == \
        dict.fromkeys(("MT-20", "MT-58", "MT-60", "BMU.2_1"), "dataset") and "ES-CE" not in rows
    # Left as they are: nothing near Rockall, Scarborough's reef already reads ...
    assert not {"XRK", "SER", "SCR", "BJN"} & set(rows)
    # Ruled 2026-11-29 by Jens Nordmark (@nordmarj), on the whole-deck inspection: the floors of the 45 px procedure
    # measured on the largest part, Redonda (AG-11) among them; BMU.7_1 re-measured after its geometry repair.
    assert {c: (rows[c]["floor_km"], rows[c]["context"]) for c in INSPECTION_FLOORS} == INSPECTION_FLOORS
    # Every later row names its ruling: the request of 2026-10-19 by Jens Nordmark (@nordmarj), or a ruling below.
    # Measured on the Marshall Islands' and the Maldives' cards as drawn from Overture's land: only Jabat and
    # Mejit, single islands, fall below the cut; every atoll's ring reads in its panel.
    # Ruled 2026-10-20 by Jens Nordmark (@nordmarj): every card between 22 and 45 px by the same rule, the three
    # atolls below 45 px on Overture's land included, and Kili framed on its seat.
    later = {code: row for code, row in rows.items() if code not in ruled_75}
    assert {"NR-14", "TV-VAI", "TKL.1_1", "MH-JAB", "MH-MEJ", "MT-11", "GIB", "NRU", "PW-222"} <= set(later)
    for code, row in later.items():
        assert ("equested 2026-10-19 (panel zoom investigation)" in row["reason"]
                or "uled 2026-10-20 (panel zoom, 22-45 px)" in row["reason"]
                or "uled 2026-10-20 by Jens Nordmark (@nordmarj) (Kili" in row["reason"]
                or "uled on the island-panel prototypes" in row["reason"]
                or "uled 2026-11-20 (the map design sweep's rulings, 2026-11-20)"
                in row["reason"]
                or "uled 2026-11-29, on the whole-deck inspection" in row["reason"]
                or "uled 2027-01-01 by Jens Nordmark (@nordmarj) (the Swan Islands" in row["reason"]), code
    # Ruled 2026-11-20 by Jens Nordmark (@nordmarj): the atolls whose panel the ring covers take Overture's reefs at the
    # default 40 km floor, so their panels keep their extent; every other new row is an unreadable card's floor.
    assert {c for c in later if c.startswith(("MH-", "MV-", "MHL", "MDV"))} == {
        "MH-JAB", "MH-MEJ", "MV-29", "MH-NMK", "MH-LAE", "MH-KIL"} | SWEEP_ATOLLS
    for code in SWEEP_ATOLLS | {"PW-050", "PW-370"}:
        assert (rows[code]["floor_km"], rows[code]["context"]) == ("40", "overture"), code
    assert {"MT-50", "JEY.3_1", "SM-07", "LI-04", "MYT.15_1", "GUM.7_1", "JM-01", "MSR.1_1"} <= set(later)
    assert not {"IN-AN", "KIR", "SHN", "UMI"} & set(rows)      # no floor keeps the whole region in a panel
    assert not {"MV-02", "MU-CC"} & set(rows)   # no reef row: North Ari's cut across the atoll, St Brandon's neutral
    assert rows["UM-76"]["context"] == "overture"


def test_kilis_panel_frames_on_its_seat_and_only_one_more_row_names_a_point():
    """MH-KIL's frame_point is its capital's coordinate, as regions.tsv's `capitalCoord` gives it; HN-IB's keeps its panel
    on Roatán, the Swan Islands far out at sea (ruled 2027-01-01 by Jens Nordmark (@nordmarj))."""
    import csv

    rows = boundaries.load_panel_zoom(boundaries.panel_zoom_path(SimpleNamespace(notes_file=None)))
    pointed = {code for code, row in rows.items() if row.get("frame_point")}
    assert pointed == {"MH-KIL", "HN-IB"}
    with open(datasets.tables("regions.tsv"), encoding="utf-8-sig", newline="") as f:
        coord = next(r["capitalCoord"] for r in csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
                     if r["code"] == "MH-KIL")
    assert boundaries.parse_frame_point(rows["MH-KIL"]["frame_point"]) == boundaries.parse_frame_point(coord)
