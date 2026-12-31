"""Disputed areas on the map cards (ruled 2026-10-08 by Jens Nordmark (@nordmarj)).

Fill follows the ground; border lines follow international recognition. Held here:

- **the table** `assets/notes/disputed_areas.tsv` - its shape, the rulings on single rows, and
  that every row joins to exactly one Natural Earth feature and every code to an existing card;
- **a card with no overlay draws byte-identically**, whether or not the machinery is asked;
- **the floor** leaves out an area under 150 px2 on the card or under 2.5 px wide (lowered from 500
  the same day, ruled 2026-10-08 by Jens Nordmark (@nordmarj));
- **held is clipped to the card, claimed draws no fill** of the card's own;
- **a whole-card claim is never hatched on its own card**, and is on every claimant's;
- **only the cards `disputed_cards.tsv` lists move their cache key**.

The data tests read the real layers and skip where they are not there.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image
from shapely.geometry import LineString, box

from src import datastamp, disputed, engine
from wif_map import engine as wif_engine
from wif_map import render
from src import prepared as P
from src.codes import Level, RegionCode
from src.config import RunConfig
from wif_map.render import DEFAULT_SPEC, RenderSpec
from src import datasets

NOTES = datasets.resolve("assets/notes")
AREAS = NOTES / disputed.AREAS_FILE
UNITS = NOTES / disputed.UNITS_FILE
CARDS = NOTES / disputed.CARDS_FILE
DATA = datasets.path("boundaries")
needs_data = pytest.mark.skipif(not (DATA / "ne_10m_admin_0_countries").exists()
                                or not (DATA / "ne_10m_admin_0_disputed_areas").exists(),
                                reason="Natural Earth's countries or disputed-areas layer not downloaded")


# ---------------------------------------------------------------- the table


def test_the_table_reads_strictly_and_holds_every_case():
    rows = disputed.load_areas(AREAS)
    assert rows, "the committed table is empty"
    assert {r["case"] for r in rows.values()} <= set(disputed.CASES)
    for key, row in rows.items():
        assert row["source"], key
        assert row.get("#note"), key


def test_the_owners_rulings_of_2026_10_08():
    rows = disputed.load_areas(AREAS)
    # Settled, not drawn: Swains, Artsakh, Tiran and Sanafir, Hans, Mbanie, Isla de Aves, the Korean DMZ
    # south and the NLL islands.
    for key in ("B71", "B38", "B68", "B21", "B52", "B48", "B10", "B84"):
        assert rows[key]["case"] == "settled", key
    # No stated claimant: Israel as a whole, the Latrun and Jerusalem no man's lands, Mount Scopus, Rockall.
    for key in ("B91", "B78", "B79", "B99", "B31"):
        assert rows[key]["case"] == "not-drawn", key
    assert rows["B11"]["case"] == "not-drawn"                       # South Korea's whole-peninsula claim
    assert (rows["B49"]["held_by"], rows["B49"]["claimed_by"], rows["B49"]["case"]) == ("ISR", "SYR", "held")
    assert rows["B89"]["held_by"] == "RUS" and rows["B16"]["held_by"] == "ISR"
    for key in ("C02", "C03"):           # NE's pre-2022 DPR and LPR lines, superseded by K01 and K02 (2026-10-22)
        assert rows[key]["case"] == "not-drawn" and "superseded" in rows[key]["#note"], key
    whole = {"B77": "TWN", "B57": "KOS", "B36": "XTR", "B35": "XAB", "B37": "XSO", "B28": "XSH",
             "B20": "CYN", "B30": "SOL", "B32": "SGS", "B33": "SGS", "B69": "IOT", "B44": "IOT",
             "B47": "PFA", "B50": "USG", "B59": "UM-79", "B34": "UM-76", "B60": "ES-CE", "B61": "ES-ML"}
    for key, card in whole.items():
        assert rows[key]["case"] == "whole-card" and disputed.codes(rows[key]["held_by"]) == (card,), key


def test_the_phase_2_rows():
    """Six whole-card rows researched case by case (2026-10-08); Gaza and the
    West Bank held by Palestine (ruled 2026-10-08 by Jens Nordmark (@nordmarj)), with no stated claimant."""
    rows = disputed.load_areas(AREAS)
    whole = {"B45": ("KAS", ("PAK",)), "B46": ("PGA", ("CHN", "TWN", "VNM", "PHL", "MYS")),
             "B41": ("BJN", ("USA",)), "B42": ("SER", ("USA",)), "B70": ("SCR", ("PHL", "TWN"))}
    for key, (card, claimants) in whole.items():
        row = rows[key]
        assert row["case"] == "whole-card" and disputed.codes(row["held_by"]) == (card,), key
        assert disputed.codes(row["claimed_by"]) == claimants and row["source"].startswith("wiki:"), key
    # Live, but not drawn: the World Bank's line through the undelimited section would misdraw it.
    assert rows["B97"]["case"] == "not-drawn" and rows["B97"]["checked"] == "2026-10-08"
    for key in ("B53", "B54"):
        assert (rows[key]["held_by"], rows[key]["claimed_by"], rows[key]["case"]) == ("PSE", "-", "none"), key


def test_the_table_refuses_what_it_cannot_read(tmp_path):
    bad = tmp_path / "t.tsv"
    bad.write_text("key\tname\theld_by\tclaimed_by\tcase\tchecked\tsource\t#note\n"
                   "B05\tx\tIND\tPAK\tdisputed\t2026-10-08\ts\tn\n"
                   "B07\tx\tCHN\t-\theld\tyesterday\ts\tn\n"
                   "B07\tx\tCHN\tIND\theld\t2026-10-08\ts\tn\n", encoding="utf-8")
    with pytest.raises(disputed.DisputedTableError) as err:
        disputed.load_areas(bad)
    text = str(err.value)
    assert "case 'disputed'" in text and "names no claimant" in text and "yesterday" in text
    assert "listed twice" in text


@needs_data
def test_every_row_joins_to_one_feature_and_every_code_to_a_card():
    from src.boundaries import BoundaryStore, NE_DISPUTED_AREAS
    from src.codes import parse_one

    rows = disputed.load_areas(AREAS)
    units = disputed.load_units(UNITS, rows)
    features = disputed.read_features(next((DATA / NE_DISPUTED_AREAS).rglob("*.shp")))
    ne_rows = {k for k in rows if disputed.is_ne_key(k)}
    assert ne_rows == set(features), "a row without a feature, or a feature without a row"
    # An `O`-row is an Overture part (accepted 2026-10-22 by Jens Nordmark (@nordmarj)): its entry, not Natural
    # Earth's layer, joins it.
    from src.boundaries import CARD_DISPUTED_AREAS, OVERTURE_DISPUTED_PARTS

    assert {k for k in rows if disputed.is_part_key(k)} == set(OVERTURE_DISPUTED_PARTS)
    # A `K`-row is a whole card's ground (ruled 2026-10-22 by Jens Nordmark (@nordmarj)): its entry joins it on the
    # card's code.
    assert {k for k in rows if disputed.is_card_key(k)} == set(CARD_DISPUTED_AREAS)
    assert set(rows) == ne_rows | set(OVERTURE_DISPUTED_PARTS) | set(CARD_DISPUTED_AREAS)
    cfg = RunConfig.load(Path("config.toml"))
    store = BoundaryStore.from_config(cfg, allow_download=False)
    level0 = set(store.level0_codes())
    alpha2 = store.alpha2_to_alpha3()
    wanted = {c for r in rows.values() for col in ("held_by", "claimed_by") for c in disputed.codes(r[col])}
    wanted |= set(units)
    missing = []
    for code in sorted(wanted):
        if code in level0:
            continue
        try:
            store.record(parse_one(code, alpha2))
        except Exception as exc:  # noqa: BLE001 - every missing card at once
            missing.append(f"{code}: {exc}")
    assert not missing, missing


# ---------------------------------------------------------------- which card draws what


def test_a_whole_card_claim_is_never_hatched_on_its_own_card():
    rows = disputed.load_areas(AREAS)
    for key, row in rows.items():
        if row["case"] != disputed.WHOLE_CARD:
            continue
        for holder in disputed.codes(row["held_by"]):
            own = disputed.card_rows(rows, {}, holder, holder.split(".")[0], "." not in holder and "-" not in holder)
            assert key not in {k for k, _ in own}, (key, holder)
        for claimant in disputed.codes(row["claimed_by"]):
            assert (key, "claimed") in disputed.card_rows(rows, {}, claimant, claimant, True), (key, claimant)


def test_a_subdivision_draws_only_what_the_units_table_gives_it():
    rows = disputed.load_areas(AREAS)
    units = disputed.load_units(UNITS, rows)
    assert disputed.card_rows(rows, units, "SY-QU", "SYR", False) == [("B16", "claimed"), ("B49", "claimed")]
    assert disputed.card_rows(rows, units, "SY-RD", "SYR", False) == []      # not Syria's other governorates
    assert ("B16", "claimed") in disputed.card_rows(rows, units, "SYR", "SYR", True)


def test_held_is_clipped_to_the_card_and_claimed_is_the_whole_area():
    area = box(0, 0, 2, 2)
    card = box(1, -1, 3, 3)
    held, = disputed.overlays_for({"B99": area}, [("B99", "held")], card)
    claimed, = disputed.overlays_for({"B99": area}, [("B99", "claimed")], card)
    assert held.geometry.equals(box(1, 0, 2, 2))
    assert claimed.geometry.equals(area)


# ---------------------------------------------------------------- drawing


SPEC = RenderSpec(context_target_land_share=0.0, detail_enabled=False, inset_enabled=False,
                  highlight_min_px=0)
REGION = box(10.0, 10.0, 14.0, 14.0)
NEIGHBOUR = box(14.0, 10.0, 18.0, 14.0)


def _draw(path, overlays=None, border_lines=None):
    """A card's main map drawn by `wif_map.engine.Card.draw` itself, on a stand-in card over synthetic land: the world layer
    (the neighbour) and the card's region, no sea, no lakes, no panels, and the card's disputed ``overlays`` and
    ``border_lines`` as the engine is handed them - both None for an unlisted card. Returns the canvas extent,
    its metres a pixel and the region as projected."""
    import shapely

    crs = render.projection_for(REGION)

    def project(g):
        return shapely.make_valid(P.project_geoms([g], crs)[0])

    region, neighbour = project(REGION), project(NEIGHBOUR)
    extent, width_px, height_px = render._canvas(region.bounds, SPEC)
    mpp = (extent[2] - extent[0]) / width_px
    nothing = np.zeros(0, dtype=object)
    card = SimpleNamespace(
        spec=SPEC, card={}, is_country=True, overlays=overlays, border_lines=border_lines,
        region_question=False, tag_regions=False, region_land=None,
        water=lambda view: {"band": None, "floor": 0.0, "added": None, "union": None},
        zone_polys=lambda view: (nothing, None), sea_border_lines=lambda view, polys, cover: [],
        land_layers=lambda view, detached: [(render.WORLD, np.asarray([neighbour], dtype=object),
                                             np.zeros(1, dtype=np.int64), ())],
        punch=lambda polys, rows, band: polys, layer_lines=lambda *args: [],
        target_drawn=lambda view, clip=True: np.asarray([region], dtype=object),
        target_keys=lambda: (), stored_lines=lambda *args, **kwargs: [], live_lines=lambda *args: [],
        draw_shelves=lambda *args: None, target_full=lambda crs: region)
    plan = {"main": P.View("main", crs, extent, mpp), "width_px": width_px, "height_px": height_px,
            "layout": {"width": width_px}, "detached": False, "eez": False, "tinted_zones": [],
            "marker_radius": None, "detail_subject": None, "with_detail": False, "with_inset": False,
            "canvases": {}}
    wif_engine.Card.draw(card, plan, Path(path))
    return extent, mpp, region


def _png(path):
    return Path(path).read_bytes()


def test_a_card_with_no_overlay_draws_byte_identically(tmp_path):
    # Listed, but nothing passes the floor and no line reaches the canvas: the chain hands the drawing nothing.
    speck = [("B99", "claimed", box(15.0, 11.0, 15.01, 11.01))]
    far = {"dashed": LineString([(-120.0, -40.0), (-119.0, -40.0)])}
    crs = render.projection_for(REGION)
    extent, mpp, _ = _draw(tmp_path / "plain.png")
    assert render.overlays_on_canvas(speck, crs, extent, mpp, SPEC) == []
    assert render.lines_on_canvas(far, crs, extent, mpp, SPEC) == []
    assert render._erase_strip([], mpp) is None
    # An unlisted card (`engine.Card`'s overlays and border_lines None) never asks; drawn, all three alike.
    _draw(tmp_path / "none.png", overlays=None, border_lines=None)
    _draw(tmp_path / "empty.png", overlays=speck, border_lines=far)
    assert _png(tmp_path / "plain.png") == _png(tmp_path / "none.png") == _png(tmp_path / "empty.png")


def test_the_floor_drops_an_area_too_small_or_too_thin():
    crs = render.laea(12.0, 12.0)
    extent = (-500_000.0, -500_000.0, 500_000.0, 500_000.0)
    mpp = 1000.0                                 # a kilometre a pixel
    big = ("A", "held", box(11.0, 11.0, 12.0, 12.0))           # ~12,000 px2
    small = ("B", "held", box(11.0, 11.0, 11.1, 11.1))         # ~120 px2: under 150
    thin = ("C", "held", box(10.0, 11.0, 14.0, 11.02))         # ~980 px2, but ~2.2 px wide
    kept = {key for key, _s, _g in render.overlays_on_canvas([big, small, thin], crs, extent, mpp, DEFAULT_SPEC)}
    assert kept == {"A"}


def test_claimed_ground_draws_no_fill_of_the_card_and_held_keeps_it(tmp_path):
    # The card claims its own eastern half and holds its western half under a hatch.
    claimed = [("B98", "claimed", box(12.0, 10.0, 14.0, 14.0))]
    held = [("B97", "held", box(10.0, 10.0, 12.0, 14.0))]
    extent, _, region = _draw(tmp_path / "c.png", overlays=claimed + held, border_lines=None)
    image = np.asarray(Image.open(tmp_path / "c.png").convert("RGBA"))
    h, w = image.shape[:2]
    fill = tuple(int(SPEC.highlight_fill[i:i + 2], 16) for i in (1, 3, 5))
    grey = tuple(int(SPEC.context_fill[i:i + 2], 16) for i in (1, 3, 5))
    rx0, ry0, rx1, ry1 = region.bounds

    def column(share_of_region):
        return int((rx0 + share_of_region * (rx1 - rx0) - extent[0]) / (extent[2] - extent[0]) * w)

    def row(share_of_region):
        return int((extent[3] - (ry0 + share_of_region * (ry1 - ry0))) / (extent[3] - extent[1]) * h)

    def share(colour, x0, x1):
        block = image[row(2 / 3): row(1 / 3), column(x0): column(x1), :3].reshape(-1, 3)
        return float(np.mean(np.all(np.abs(block.astype(int) - colour) <= 2, axis=1)))

    # Columns well inside each half of the region.
    west, east = (0.1, 0.4), (0.6, 0.9)
    # Painted out to grey under the claim's hatch, which is drawn in the highlight's own red.
    assert share(fill, *east) < 0.35 and share(grey, *east) > 0.5
    assert share(fill, *west) > 0.5                                    # the card's own fill stays


def test_a_restyled_border_has_its_solid_stroke_painted_out(tmp_path):
    # The border between the region and its neighbour, at 14 degrees east, is no recognised line: its stroke is
    # redrawn, and nothing else on the map changes.
    edge = {"restyle": LineString([(14.0, 10.2), (14.0, 13.8)])}
    extent, _, region = _draw(tmp_path / "plain.png")
    _draw(tmp_path / "dashed.png", overlays=[], border_lines=edge)
    plain = np.asarray(Image.open(tmp_path / "plain.png").convert("RGBA")).astype(int)
    dashed = np.asarray(Image.open(tmp_path / "dashed.png").convert("RGBA")).astype(int)
    changed = np.argwhere(np.any(np.abs(plain - dashed) > 8, axis=2))
    assert len(changed)
    border_x = (region.bounds[2] - extent[0]) / (extent[2] - extent[0]) * plain.shape[1]
    assert np.all(np.abs(changed[:, 1] - border_x) <= 6)          # only along the border


# ---------------------------------------------------------------- the lines


def test_a_fill_edge_no_one_recognises_is_restyled_and_a_recognised_one_is_not():
    a, b = box(0, 0, 1, 1), box(1, 0, 2, 1)
    area = box(0.5, 0.0, 1.0, 1.0)            # a's eastern half is the disputed area, b holds nothing of it
    areas = {"B99": {"key": "B99", "held_by": "AAA", "claimed_by": "BBB", "case": "held"}}
    # The World Bank draws the a|b border where Natural Earth does: nothing changes.
    same = disputed.compute_lines([("AAA", a), ("BBB", b)], [("A_01", "AAA", False, a), ("B_01", "BBB", False, b)],
                                  {"B99": area}, areas)
    assert same.is_empty
    # It draws it half a degree west, giving the area to b: the drawn edge is restyled, the recognised
    # line drawn solid across a's fill.
    moved = disputed.compute_lines([("AAA", a), ("BBB", b)],
                                   [("A_01", "AAA", False, box(0, 0, 0.5, 1)), ("B_01", "BBB", False, box(0.5, 0, 2, 1))],
                                   {"B99": area}, areas)
    assert not moved.restyle.is_empty and moved.restyle.distance(LineString([(1, 0), (1, 1)])) < 1e-9
    assert not moved.solid.is_empty and moved.solid.distance(LineString([(0.5, 0), (0.5, 1)])) < 1e-9


# ---------------------------------------------------------------- the cache key


class _Store:
    def __init__(self, cards=None):
        self.disputed_areas = {"B99": {"key": "B99", "held_by": "XX", "claimed_by": "YY", "case": "held"}}
        self.disputed_units = {}
        self.disputed_cards = cards or {}
        self.data_dir = DATA


def _code(value):
    return RegionCode(value=value, level=Level.COUNTRY, country=value)


def _config():
    return dataclasses.replace(RunConfig(), eez_path=None, spec=dataclasses.replace(RunConfig().spec,
                                                                                    frame_primary_cluster=False))


def test_only_the_listed_cards_keys_move():
    listed = {"XX": {"code": "XX", "overlays": "B99 held (main)", "lines": "", "measured": "2026-10-08"}}
    before = datastamp.DatasetStamp(world="w", _store=_Store(), _cfg=_config())
    after = datastamp.DatasetStamp(world="w", _store=_Store(listed), _cfg=_config())
    assert before.key(_code("XX")) == "w" == before.key(_code("YY"))
    assert after.key(_code("YY")) == "w"                     # unlisted: exactly the key it had
    assert after.key(_code("XX")) == datastamp._digest(["w", datastamp.disputed_component(_Store(listed), _code("XX"))])
    # Re-measuring on another day moves nothing; a changed row does.
    redated = {"XX": {**listed["XX"], "measured": "2026-10-09"}}
    assert datastamp.DatasetStamp(world="w", _store=_Store(redated), _cfg=_config()).key(_code("XX")) == after.key(_code("XX"))
    moved = _Store(listed)
    moved.disputed_areas = {"B99": {**moved.disputed_areas["B99"], "claimed_by": "ZZ"}}
    assert datastamp.DatasetStamp(world="w", _store=moved, _cfg=_config()).key(_code("XX")) != after.key(_code("XX"))


@needs_data
def test_the_committed_list_moves_only_its_own_cards():
    """Over every listed card and a sample of others: a key moves exactly where the card is listed."""
    from src.boundaries import BoundaryStore

    cfg = RunConfig.load(Path("config.toml"))
    store = BoundaryStore.from_config(cfg, allow_download=False)
    listed = dict(store.disputed_cards)
    if not listed:
        pytest.skip("no card listed")
    world = datastamp.world_component(store, cfg)
    with_list = datastamp.DatasetStamp(world=world, _store=store, _cfg=cfg)
    bare = BoundaryStore.from_config(cfg, allow_download=False)
    bare.disputed_cards = {}
    without = datastamp.DatasetStamp(world=world, _store=bare, _cfg=cfg)
    for value in sorted(store.level0_codes())[:60] + sorted(c for c in listed if len(c) == 3)[:20]:
        code = _code(value)
        assert (with_list.key(code) != without.key(code)) == (value in listed), value


# --- the claiming units and the hatch, approved 2026-10-08 by Jens Nordmark (@nordmarj) --------------


def test_a_claiming_unit_hatches_only_its_own_part_of_the_claim():
    """A subdivision card's claim is clipped to its own outline (Morocco's MA-11 its share east of
    the wall, not MA-12's); where its outline holds none of the area, the whole area is the claim (Tierra
    del Fuego and the Falklands). A country card's claim is never clipped."""
    area = box(10.0, 10.0, 14.0, 12.0)
    features = {"B": area}
    unit = box(9.0, 9.0, 11.0, 13.0)                         # a quarter of the area
    rows = [("B", disputed.STYLE_CLAIMED)]
    clipped = disputed.overlays_for(features, rows, unit, clip_claims=True)[0].geometry
    assert clipped.area == pytest.approx(area.intersection(unit).area)
    far = box(0.0, 0.0, 1.0, 1.0)                            # draws none of it
    assert disputed.overlays_for(features, rows, far, clip_claims=True)[0].geometry.equals(area)
    assert disputed.overlays_for(features, rows, unit)[0].geometry.equals(area)
    # A unit lying wholly in the area, though it holds under 5% of it, is clipped too (Sevastopol in Crimea).
    small = box(10.0, 10.0, 10.2, 10.2)
    assert disputed.overlays_for(features, rows, small, clip_claims=True)[0].geometry.area == pytest.approx(small.area)


def test_the_claiming_units_found_by_geometry_are_listed():
    """A recognised state's own subdivision over ground its state claims and does not hold is a
    claiming unit (`python -m src.disputed --units`): Crimea and Sevastopol on Ukraine's, Abkhazia on
    Georgia's, Transnistria on Moldova's, Nicosia district on Cyprus's - joined on codes, never names."""
    units = disputed.load_units(UNITS, disputed.load_areas(AREAS))
    for card, key in (("UA-43", "B89"), ("UA-40", "B89"), ("GE-AB", "B35"), ("MD-SN", "B36"),
                      ("CY-01", "B20"), ("CY-01", "B43"), ("MA-11", "B28"), ("MA-12", "B28")):
        assert key in units.get(card, ()), (card, key)
    # The four 2022 oblasts are Russia's claim not yet under its control (ruled 2026-10-22 by Jens Nordmark
    # (@nordmarj)): Ukraine's ground, so no
    # Ukrainian oblast is a claiming unit of anything.
    for card in ("UA-14", "UA-09", "UA-23", "UA-65"):
        assert card not in units, card


def test_the_four_oblasts_are_russias_claim_not_under_its_control():
    """Ruled 2026-10-22 by Jens Nordmark (@nordmarj): Donetsk, Luhansk, Zaporizhzhia and Kherson oblasts are Ukraine's
    ground, claimed by Russia and its claimant units; drawn as claimed on Russia's card and hatched nowhere on
    Ukraine's - neither its country card nor the oblast cards nor the claimant cards draw a table row for them."""
    from src.boundaries import CARD_DISPUTED_AREAS, CLAIMANT_UNITS

    rows = disputed.load_areas(AREAS)
    units = disputed.load_units(UNITS, rows)
    expect = {"K01": ("UA-14", "RU-DON"), "K02": ("UA-09", "RU-LUG"), "K03": ("UA-23", "RU-ZAP"),
              "K04": ("UA-65", "RU-HRS")}
    for key, (card, unit) in expect.items():
        row = rows[key]
        assert (row["case"], disputed.codes(row["held_by"]), disputed.codes(row["claimed_by"])) ==             (disputed.WHOLE_CARD, (card,), ("RUS", unit)), key
        assert CARD_DISPUTED_AREAS[key][0] == card == CLAIMANT_UNITS[unit].over == CLAIMANT_UNITS[unit].source
        assert (CLAIMANT_UNITS[unit].lon, CLAIMANT_UNITS[unit].lat) == CARD_DISPUTED_AREAS[key][1]
    assert {(k, "claimed") for k in expect} <= set(disputed.card_rows(rows, units, "RUS", "RUS", True))
    assert not {k for k, _ in disputed.card_rows(rows, units, "UKR", "UKR", True)} & set(expect)
    for card in ("UA-14", "UA-09", "UA-23", "UA-65", "RU-DON", "RU-LUG", "RU-ZAP", "RU-HRS", "RU-ROS"):
        country = "UKR" if card.startswith("UA") else "RUS"
        assert not {k for k, _ in disputed.card_rows(rows, units, card, country, False)} & set(expect), card


def test_a_part_too_small_for_its_hatch_is_drawn_as_its_outline():
    """With fewer than about three hatch lines across it, or narrower on average than one spacing, and a
    part is outline only (Junagadh on Pakistan's card); a long strip a few lines wide keeps its hatch."""
    spacing = 8.0
    scrap = box(0.0, 0.0, 12.0, 12.0)                        # one or two lines
    strip = box(100.0, 0.0, 400.0, 20.0)                     # 20 px wide, 300 long
    thin = box(500.0, 0.0, 900.0, 6.0)                       # many lines, but 6 px wide on average
    hatched, bare = render._hatchable_parts(scrap.union(strip).union(thin), spacing)
    assert hatched.equals(strip)
    assert bare.equals(scrap.union(thin))


def test_cards_refuse_a_render_file_record(tmp_path, monkeypatch):
    """`--cards --canvases` reads a code -> main/detail record (`lakesurvey --canvases`). Given a render's file record
    (`build/media/canvases.json`, keyed `<code>-m.svg`), no card would match and `--apply` would empty the table: the
    run stops instead."""
    import json

    from src import workers

    record = tmp_path / "canvases.json"
    record.write_text(json.dumps({"FIN-m.svg": {"key": "0", "canvases": {"main": {}}}}), encoding="utf-8")
    monkeypatch.setattr(disputed, "_config", lambda: SimpleNamespace())
    monkeypatch.setattr(workers, "store_for", lambda cfg: SimpleNamespace())
    monkeypatch.setattr(disputed, "measure_cards", lambda *a, **k: pytest.fail("measured a file record"))
    with pytest.raises(SystemExit, match="not a code -> main/detail record"):
        disputed.main(["--cards", "--canvases", str(record), "--apply"])
