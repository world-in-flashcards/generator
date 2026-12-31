"""The click card's question maps (src/questionmaps.py; ruled 2026-11-11 by Jens Nordmark (@nordmarj)): the field,
the template, the media grammar of the tiles and region maps, and the tile rule."""
import pytest
from shapely.geometry import box

from src import media, questionmaps, sharedmaps
from wif_deck.region import build_model
from src.notes import FIELD_NAMES


def test_question_map_is_field_50_appended_last():
    assert FIELD_NAMES[47:49] == ["placeEngAudio", "capitalEngAudio"]
    assert FIELD_NAMES[49] == "questionMap"                              # field 50, counting from one
    assert FIELD_NAMES[50:51] == ["mapCredit"]                           # field 51, appended after it
    assert FIELD_NAMES[51:52] == ["descCapital"]                         # field 52 (ruled 2026-11-20)
    assert FIELD_NAMES[52:55] == ["wifKey", "regionCode", "area"]        # fields 53-55 (ruled 2026-11-22)
    assert FIELD_NAMES[55:] == ["flagMeaning1", "flagMeaning2", "flagMeaning3", "flagMeaning4", "flagMeaning5",
                                "emblemMeaning1", "emblemMeaning2",      # fields 56-62 (ruled 2026-12-01)
                                "currencyAudio",                         # field 63 (ruled 2026-12-06)
                                "callingCodeShared",                     # field 64 (ruled 2026-12-06)
                                "currencyOrigin"]                        # field 65 (ruled 2026-12-17)


def test_place_to_map_is_ord_9_and_never_repeats_its_front():
    templates = build_model().templates
    assert [t["name"] for t in templates][9:] == ["place -> map", "flag4 -> place", "flag5 -> place",  # 10-11: 2026-11-22
                                                 "domain -> place", "place -> domain",  # 12-13: 2026-12-05
                                                 "place -> currency",  # 14: 2026-12-06
                                                 "calling code -> place", "place -> calling code"]  # 15-16: 2026-12-06
    click = templates[9]
    assert click["qfmt"].startswith("{{#questionMap}}")
    # The front's script would run again on the back and clear the tap.
    assert "{{FrontSide}}" not in click["afmt"]
    assert "{{map}}" in click["afmt"] and "{{map}}" not in click["qfmt"]


def test_tile_and_region_names_parse_back_to_the_question_map_role():
    assert media.question_tile_basename("MLT", 3, 4, 3) == "MLT-q3-4-3.svg"
    assert media.region_question_basename("011") == "M49-011-q.svg"
    assert media.parse_basename("MLT-q3-4-3.svg")[1:] == (media.QUESTION_MAP_ROLE, 3)
    assert media.parse_basename("M49-011-q.svg")[:2] == ("M49-011", media.QUESTION_MAP_ROLE)
    assert media.parse_basename("M49-011-q2-2-3.svg")[:2] == ("M49-011", media.QUESTION_MAP_ROLE)


def test_a_small_region_gets_the_least_zoom_that_shows_it_and_a_large_one_none():
    w, h = 1000, 800
    s = questionmaps.phone_scale(w + 300, h)
    side = (sharedmaps.VISIBLE_AREA_PX ** 0.5) / s * 0.6     # too small on the whole map, visible at zoom 2
    regions = {"S": box(500, 400, 500 + side, 400 + side), "BIG": box(100, 100, 600, 500)}
    tiles = questionmaps.plan_tiles("T", regions, ["S", "BIG"], w, h, w + 300)
    assert set(tiles) == {"S"}
    assert tiles["S"][0] == 2


def test_cards_sharing_a_cell_share_one_tile_and_the_choice_is_stable():
    w, h = 1000, 800
    regions = {c: box(x, 400, x + 3, 403) for c, x in (("A", 500), ("B", 510), ("C", 520))}
    first = questionmaps.plan_tiles("T", regions, list(regions), w, h, w + 300)
    assert len(set(first.values())) == 1
    assert questionmaps.plan_tiles("T", regions, list(regions), w, h, w + 300) == first


def test_a_tile_is_a_crop_of_the_base_in_its_own_projection():
    class View:
        crs, extent = "EPSG:1", (0.0, 0.0, 1000.0, 800.0)

    crs, (x0, y0, x1, y1), w, h = questionmaps.tile_view(View, 1000, 800, 4, 1, 1)
    assert crs == "EPSG:1" and (w, h) == (1000, 800)
    assert (x1 - x0, y1 - y0) == (250.0, 200.0)
    assert (x0, y1) == (0.0, 800.0)     # column 1, row 1 is the first cell inside the map's corner


def test_a_region_spread_beyond_any_tile_is_framed_on_its_largest_part():
    from shapely.geometry import MultiPolygon

    w, h = 1000, 800
    side = (sharedmaps.VISIBLE_AREA_PX ** 0.5) / questionmaps.phone_scale(w + 300, h) * 0.6
    big, far = box(100, 100, 100 + side, 100 + side), box(900, 700, 900 + side / 2, 700 + side / 2)
    tiles = questionmaps.plan_tiles("T", {"S": MultiPolygon([big, far])}, ["S"], w, h, w + 300)
    k, i, j = tiles["S"]
    crs, (x0, y0, x1, y1), _, _ = questionmaps.tile_view(type("V", (), {"crs": "C", "extent": (0.0, 0.0, w, h)}),
                                                         w, h, k, i, j)
    # The tile holds the larger part (y up in the extent, down in the canvas), not the far one.
    assert x0 <= 100 and 100 + side <= x1 < 900
    assert y0 <= h - 100 - side and h - 100 <= y1


def test_a_tile_showing_only_the_answer_zooms_out_to_a_neighbour():
    """Ruled 2026-11-12 by Jens Nordmark (@nordmarj): Kinmen's tile showed nothing to tap but Kinmen."""
    w, h = 1000, 800
    s = questionmaps.phone_scale(w + 300, h)
    side = (sharedmaps.VISIBLE_AREA_PX ** 0.5) / s / 6        # visible from zoom 6 or 7
    regions = {"S": box(500, 400, 500 + side, 400 + side), "N": box(500 - 260, 400, 500 - 140, 520)}
    least = questionmaps.plan_tiles("T", {"S": regions["S"]}, ["S"], w, h, w + 300)["S"][0]   # alone: no neighbour
    out: set = set()
    k, i, j = questionmaps.plan_tiles("T", regions, ["S"], w, h, w + 300, out)["S"]
    assert least >= 6 and k < least and out == {"S"}
    tw, th = w / k, h / k
    cx, cy = tw / 2 + (i - 1) * tw / 4, th / 2 + (j - 1) * th / 4
    assert box(cx - tw / 2, cy - th / 2, cx + tw / 2, cy + th / 2).intersects(regions["N"])
    # With a neighbour in its own tile, a card keeps the least zoom that shows it, and is not ringed.
    near = {**regions, "N": box(500 + side * 2, 400, 500 + side * 4, 400 + side * 2)}
    out = set()
    assert questionmaps.plan_tiles("T", near, ["S"], w, h, w + 300, out)["S"][0] == least and not out


def test_a_tiny_region_gets_a_tile_past_the_old_limit_of_24():
    """Ruled 2026-11-12 by Jens Nordmark (@nordmarj): Vatican City and Nauru's districts had no tile."""
    w, h = 1000, 800
    side = (sharedmaps.VISIBLE_AREA_PX ** 0.5) / questionmaps.phone_scale(w + 300, h) / 100
    regions = {"S": box(500, 400, 500 + side, 400 + side), "N": box(500 + side, 400, 500 + 3 * side, 400 + side)}
    assert questionmaps.plan_tiles("T", regions, ["S"], w, h, w + 300)["S"][0] >= 100


def test_a_region_no_zoom_shows_takes_the_deepest_tile_with_a_neighbour_ringed():
    """Rockall: invisible at every zoom, its ring on the region map clashed with Britain's."""
    w, h = 1000, 800
    regions = {"S": box(500, 400, 500.0001, 400.0001), "N": box(560, 400, 600, 440)}
    out: set = set()
    k, i, j = questionmaps.plan_tiles("T", regions, ["S"], w, h, w + 300, out)["S"]
    assert out == {"S"} and k >= 2
    # Alone, with no neighbour any tile could show, it stays on the whole map.
    assert questionmaps.plan_tiles("T", {"S": regions["S"]}, ["S"], w, h, w + 300) == {}


def test_a_ringed_speck_clear_of_the_cards_ring_is_a_neighbour():
    """The Marshall Islands: every atoll a speck, so no neighbour is ever readable; a ring of its own still counts."""
    w, h = 1000, 800
    speck = lambda x: box(x, 400, x + 0.0001, 400.0001)       # noqa: E731
    out: set = set()
    k, i, j = questionmaps.plan_tiles("T", {"S": speck(500), "N": speck(530)}, ["S"], w, h, w + 300, out)["S"]
    assert out == {"S"}
    tw, th = w / k, h / k
    cx = tw / 2 + (i - 1) * tw / 4
    assert cx - tw / 2 <= 500 and 530 <= cx + tw / 2          # both specks on the tile
    # A speck whose ring overlaps the card's is no neighbour at any zoom: the tile is the one the far speck makes.
    out = set()
    k2 = questionmaps.plan_tiles("T", {"S": speck(500), "N": speck(500.00002), "F": speck(530)}, ["S"], w, h,
                                 w + 300, out)["S"][0]
    assert k2 == k


def test_land_no_card_holds_is_a_wrong_answer():
    """Ragged Island beside Cuba (2026-11-12): a neighbouring state's land a phone can read offers a wrong answer, so
    the card's tile needs no other card of its own country."""
    w, h = 1000, 800
    s = box(500, 400, 500.5, 400.5)
    lonely: set = set()
    questionmaps.plan_tiles("T", {"S": s}, ["S"], w, h, w + 300, lonely=lonely)
    assert lonely == {"S"}                          # its tile shows it, and nothing else
    lonely = set()
    out = questionmaps.plan_tiles("T", {"S": s}, ["S"], w, h, w + 300, context=[box(503, 395, 520, 420)],
                                  lonely=lonely)
    assert "S" in out and not lonely
    # Land a card holds is that card's, never free land as well.
    lonely = set()
    questionmaps.plan_tiles("T", {"S": s}, ["S"], w, h, w + 300, context=[s.buffer(0.01)], lonely=lonely)
    assert lonely == {"S"}


def test_land_a_fingertip_from_the_card_is_no_wrong_answer(monkeypatch):
    """The atolls of 2026-11-13: a rim of nobody's land along the card's own coast, which the back judges a hit, stood
    in for the sibling the card's tile had shown, and the tile zoomed past it."""
    monkeypatch.setattr(questionmaps, "CONTEXT_MIN_WIDTH_PX", 0.0)     # the fingertip alone, not the width rule
    w, h = 1000, 800
    speck = lambda x: box(x, 400, x + 0.0001, 400.0001)       # noqa: E731
    regions = {"S": speck(500), "N": speck(530)}
    alone = questionmaps.plan_tiles("T", regions, ["S"], w, h, w + 300)["S"]
    rim = regions["S"].buffer(0.05).difference(regions["S"])   # read at the deepest zoom, a fingertip from S
    lonely: set = set()
    assert questionmaps.plan_tiles("T", regions, ["S"], w, h, w + 300, context=[rim], lonely=lonely)["S"] == alone
    assert not lonely


def test_land_under_a_whole_map_pixel_wide_is_no_wrong_answer():
    """Prickly Pear Cays and Arno (2026-11-13): a sliver between a country's outline and its units', under a pixel of
    the whole map the planner reads, offered a wrong answer on a deep tile, which, drawn finer, showed no such land."""
    w, h = 1000, 800
    speck = lambda x: box(x, 400, x + 0.0001, 400.0001)       # noqa: E731
    regions = {"S": speck(500), "N": speck(530)}
    alone = questionmaps.plan_tiles("T", regions, ["S"], w, h, w + 300)["S"]
    sliver = box(500.2, 399.8, 500.5, 400.2)                  # 0.3 whole-map px wide, well beyond a fingertip
    lonely: set = set()
    assert questionmaps.plan_tiles("T", regions, ["S"], w, h, w + 300, context=[sliver], lonely=lonely)["S"] == alone
    assert not lonely
    # Land a whole-map pixel wide and more still counts.
    assert questionmaps.plan_tiles("T", regions, ["S"], w, h, w + 300, context=[box(500.2, 399, 502, 401)])["S"] != alone


def test_a_sliver_of_a_region_cut_by_the_tile_is_no_ringed_neighbour():
    """The atolls of 2026-11-12: a large region's corner reaching into a deep tile was counted as a ringed speck the
    layer never draws (it rings whole small parts only), and the tile offered no wrong answer."""
    w, h = 1000, 800
    s = box(500, 400, 500.0001, 400.0001)
    big = box(100, 100, 499.9, 700)                 # its corner reaches every tile round S
    lonely: set = set()
    out = questionmaps.plan_tiles("T", {"S": s, "B": big}, ["S"], w, h, w + 300, lonely=lonely)
    k, i, j = out["S"]
    tw, th = w / k, h / k
    cx = tw / 2 + (i - 1) * tw / 4
    cy = th / 2 + (j - 1) * th / 4
    shown = big.intersection(box(cx - tw / 2, cy - th / 2, cx + tw / 2, cy + th / 2))
    s_read = questionmaps.phone_scale(w + 300, h) * k
    assert questionmaps._visible(shown, s_read)     # the neighbour on S's tile is one a phone reads


def test_a_country_question_map_is_named_for_its_country():
    assert media.country_question_basename("USA") == "USA-q.svg"
    assert media.parse_basename("USA-q.svg")[:2] == ("USA", media.QUESTION_MAP_ROLE)


def test_an_inset_sits_toward_its_card_and_clear_of_the_countrys_own_regions():
    import math

    w, h = 600, 800
    own = box(200, 50, 450, 750)            # the country's regions, down the middle
    west, east = math.pi, 0.0
    (x, y, shrink), = questionmaps.place_insets([(150, 150)], [west], own, own, w, h)
    assert x + 150 * shrink <= 200 and shrink == 1.0
    (x, y, shrink), = questionmaps.place_insets([(150, 150)], [east], own, own, w, h)
    assert x >= 450
    # Two insets never overlap.
    (a, b) = questionmaps.place_insets([(150, 150), (150, 150)], [west, west], own, own, w, h)
    assert box(a[0], a[1], a[0] + 150 * a[2], a[1] + 150 * a[2]).disjoint(
        box(b[0], b[1], b[0] + 150 * b[2], b[1] + 150 * b[2]))


def test_an_embedded_drawing_keeps_no_id_of_its_own():
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="8" viewBox="0 0 10 8"><defs><clipPath id="c0">'
           '<rect/></clipPath></defs><g clip-path="url(#c0)" data-id="x"><use href="#c0"/></g></svg>')
    inner, w, h = questionmaps._embedded(svg, "i1")
    assert (w, h) == (10, 8)
    assert 'id="i1c0"' in inner and "url(#i1c0)" in inner and 'href="#i1c0"' in inner
    assert 'data-id="x"' in inner and 'id="c0"' not in inner


def _region_job(members, stem=None, draw_whole=True):
    """A country-level question job: an M49 region map of ``members``, hosted by the first."""
    from src.codes import Level

    return questionmaps.QuestionJob(stem or f"M49-{members[0]}", members[0], members[0], Level.COUNTRY.value,
                                    {c: c for c in members}, tuple(members), "out", None, members=tuple(members),
                                    draw_whole=draw_whole, level=Level.COUNTRY.value)


def _key_moves(monkeypatch, job, module, name, value) -> bool:
    """Whether ``job``'s key moves when ``module.name`` is ``value``: a rule's part is in the key exactly where
    changing it moves the key. The key is stable across calls first."""
    before = questionmaps.job_key(job, {})
    assert questionmaps.job_key(job, {}) == before
    with monkeypatch.context() as patch:
        patch.setattr(module, name, value)
        return questionmaps.job_key(job, {}) != before


def test_only_the_region_maps_the_2026_11_18_fixes_change_take_new_keys(monkeypatch):
    """The moved cards (`sharedmaps.moved_land_codes`, now with the copies Natural Earth folds into another row) key
    only the region maps they belong to; the host rule only a map whose host is no Natural Earth row (Antarctica's)."""
    plain, moved, polar = _region_job(["FRA", "DEU"]), _region_job(["AUS", "CCK", "NZL"]), _region_job(["XQA", "XQB"])
    for job in (plain, moved, polar):
        assert not _key_moves(monkeypatch, job, questionmaps, "INSET_VERSION", "x")     # a country map's part only
    assert _key_moves(monkeypatch, moved, questionmaps, "MOVED_LAND_VERSION", "x")
    assert not _key_moves(monkeypatch, plain, questionmaps, "MOVED_LAND_VERSION", "x")
    assert _key_moves(monkeypatch, polar, questionmaps, "HOST_GROUND_VERSION", "x")
    assert not _key_moves(monkeypatch, plain, questionmaps, "HOST_GROUND_VERSION", "x")
    assert not _key_moves(monkeypatch, moved, questionmaps, "HOST_GROUND_VERSION", "x")


def _odd_regions(dx=None):
    w, h = 1000, 800
    side = (sharedmaps.VISIBLE_AREA_PX ** 0.5) / questionmaps.phone_scale(w + 300, h) / 6
    regions = {"S": box(500, 400, 500 + side, 400 + side), "N": box(500 - 260, 400, 500 - 140, 520)}
    if dx is not None:
        regions["C"] = box(500 + dx, 400, 500 + dx + side, 400 + side)
    return w, h, regions


def test_an_odd_card_with_nothing_of_its_size_is_a_speck_on_the_whole_map():
    """Ruled 2026-11-18 by Jens Nordmark (@nordmarj), "Cluster tile + speck": a card whose tile shows nothing comparable
    (only a neighbour over `ODD_FACTOR` x its size) leaves the tiles and asks on the whole map, ringed by no tile."""
    w, h, regions = _odd_regions()
    classes: dict = {}
    assert set(questionmaps.plan_tiles("T", regions, ["S"], w, h, w + 300, set(), classes=classes)) == {"S"}
    assert classes["S"]["cls"] == "odd"                     # measured, rule off: the tile as before
    out, classes = set(), {}
    assert questionmaps.plan_tiles("T", regions, ["S"], w, h, w + 300, out, odd_rule=True, classes=classes) == {}
    assert classes["S"]["cls"] == "speck" and not out


def test_an_odd_card_with_a_card_of_its_size_nearby_shares_a_cluster_tile():
    w, h, regions = _odd_regions(120)
    before = questionmaps.plan_tiles("T", regions, ["S", "C"], w, h, w + 300, set())
    out, classes = set(), {}
    after = questionmaps.plan_tiles("T", regions, ["S", "C"], w, h, w + 300, out, odd_rule=True, classes=classes)
    assert classes["S"]["cls"] == "cluster" and classes["S"]["with"] == ["C"] and classes["S"]["comp"] >= 1
    assert after["S"][0] < before["S"][0] and after["C"] == before["C"]     # only the odd card moves
    k, i, j = after["S"]
    tw, th = w / k, h / k
    cx, cy = tw / 2 + (i - 1) * tw / 4, th / 2 + (j - 1) * th / 4
    assert box(cx - tw / 2, cy - th / 2, cx + tw / 2, cy + th / 2).contains(regions["C"])


def test_a_card_not_odd_is_left_as_it_was():
    w, h, regions = _odd_regions(20)
    before = questionmaps.plan_tiles("T", regions, ["S", "C"], w, h, w + 300, set())
    assert questionmaps.plan_tiles("T", regions, ["S", "C"], w, h, w + 300, set(), odd_rule=True) == before


def test_the_odd_tile_table_and_only_its_maps_keys(tmp_path):
    from src.codes import Level

    path = tmp_path / questionmaps.ODD_TILE_FILE
    assert questionmaps.load_odd_table(path) == {}
    path.write_text("\t".join(questionmaps.ODD_TILE_COLUMNS) + "\nCAN\tCA-PE\t\t2026-11-18\nM49-029\t\tABW\t2026-11-18\n",
                    encoding="utf-8")
    assert set(questionmaps.load_odd_table(path)) == {"CAN", "M49-029"}
    # A second level's map and an other-area map are stems of their own.
    path.write_text("\t".join(questionmaps.ODD_TILE_COLUMNS) + "\nFRA-l2\tFR-90\t\t2026-12-10\nPSE-a\t\tPS-GZA\t2026-12-10\n",
                    encoding="utf-8")
    assert set(questionmaps.load_odd_table(path)) == {"FRA-l2", "PSE-a"}
    path.write_text("\t".join(questionmaps.ODD_TILE_COLUMNS) + "\nCA-PE\t\t\t2026-11-18\n", encoding="utf-8")
    try:
        questionmaps.load_odd_table(path)
        raise AssertionError("a card code is no stem")
    except ValueError:
        pass
    job = questionmaps.QuestionJob("CAN", "CAN", "CAN", Level.ADM1.value, {"CA-PE": "PE"}, ("CA-PE",), "out", None)
    import dataclasses
    assert questionmaps.job_key(job, {}) != questionmaps.job_key(dataclasses.replace(job, odd_rule=True), {})


def test_the_odd_one_out_report_is_written_never_a_gate(tmp_path):
    from src.codes import Level

    job = questionmaps.QuestionJob("CAN", "CAN", "CAN", Level.ADM1.value, {"A": "A", "B": "B", "C": "C"},
                                   ("A", "B", "C"), "out", None)
    done = {"classes": {"A": {"cls": "speck", "zoom": 1, "comp": 0}, "B": {"cls": "weak", "zoom": 4, "comp": 1}}}
    line = questionmaps.write_odd_report(tmp_path / "r.tsv", [(job, done)], {"A": "CAN-b1.svg", "B": "CAN-q4-1-1.svg"})
    rows = (tmp_path / "r.tsv").read_text(encoding="utf-8").splitlines()
    assert rows[0].split("\t") == list(questionmaps.ODD_REPORT_COLUMNS) and len(rows) == 3
    assert "1 speck" in line and "1 weak" in line


def test_the_report_counts_a_sibling_cut_by_the_edge_and_the_rule_does_not():
    """Ruled 2026-11-28 by Jens Nordmark (@nordmarj), report only: a card among siblings of its size that the map's
    edge cuts is no weak card in the report (`in_view`), while the rule's own count (`comp`, which moves cluster tiles
    and specks) still takes only the whole ones."""
    w, h = 1000, 800
    sq = lambda x, y: box(x, y, x + 4, y + 4)                # noqa: E731 - 4 canvas px: asked on a x16 tile
    whole = {"S": sq(500, 400), "A": sq(520, 400)}          # the card, and a sibling whole on its tile
    cut = {"B": sq(529.5, 380), "C": sq(480, 410.5)}        # its size, across the tile's right and bottom edges
    classes: dict = {}
    tiles = questionmaps.plan_tiles("T", whole | cut, ["S"], w, h, w + 300, odd_rule=True, classes=classes)
    assert tiles["S"][0] == 16
    assert classes["S"]["cls"] == "weak" and classes["S"]["comp"] == 1
    assert classes["S"]["view"] == 3 and questionmaps.report_class(classes["S"]) == "blends"
    # Nothing cut: the two counts agree, the report keeps the rule's class, and the plan is the same tile.
    classes = {}
    assert questionmaps.plan_tiles("T", whole, ["S"], w, h, w + 300, odd_rule=True, classes=classes) == tiles
    assert classes["S"]["comp"] == classes["S"]["view"] == 1 and questionmaps.report_class(classes["S"]) == "weak"


def test_the_report_class_keeps_the_rules_where_in_view_is_not_recorded():
    """A map drawn before `in_view` was recorded keeps its class until it is drawn again; cluster and speck are the
    rule's whatever the count."""
    assert questionmaps.report_class({"cls": "weak", "comp": 1}) == "weak"
    assert questionmaps.report_class({"cls": "weak", "comp": 1, "view": 0}) == "odd"
    assert questionmaps.report_class({"cls": "odd", "comp": 0, "view": 1}) == "weak"
    assert questionmaps.report_class({"cls": "speck", "comp": 0, "view": 5}) == "speck"
    assert questionmaps.report_class({"cls": "cluster", "comp": 1, "view": 0}) == "cluster"


def test_antarctica_asks_on_its_own_polar_map():
    """Ruled 2026-11-18 by Jens Nordmark (@nordmarj), overturning 2026-11-10: Antarctica has a click card, asked on
    a south-polar map of its own, so no M49 region map takes it, and only that map's key carries the polar view."""
    assert questionmaps.POLAR_CARD == "ATA" and "ATA" not in questionmaps.NO_CLICK_CARD
    assert questionmaps.POLAR_VIEW_LAT == -28.0
    grouped = questionmaps.group_by_region(["ATA", "XQA", "ARG"])
    assert all("ATA" not in members for members in grouped.values())
    base = dict(stem="ATA", host="ATA", host_country="ATA", host_level=0, names={"ATA": "Antarctica"},
                cards=("ATA",), out_dir=".", config=None, members=("ATA",), draw_whole=True, level=0)
    plain = questionmaps.QuestionJob(**base)
    polar = questionmaps.QuestionJob(**base, polar_lat=questionmaps.POLAR_VIEW_LAT)
    assert questionmaps.job_key(plain, {}) != questionmaps.job_key(polar, {})


def _layer_store(shapes):
    from types import SimpleNamespace

    import pandas as pd

    return SimpleNamespace(record=lambda rc: SimpleNamespace(geometry=shapes[rc.value]), drawn_geometry=lambda rc, g: g,
                           countries=lambda: SimpleNamespace(geometry=[], index=pd.Index([])))


def test_a_card_whose_own_ring_lies_mostly_off_the_map_asks_on_a_tile(monkeypatch):
    """"Zoomed tile" (ruled 2026-11-22 by Jens Nordmark (@nordmarj)): the Chatham Islands sat on New Zealand's base's
    right edge, 32% of their ring on it; a card asked ringed on a whole map with more than `EDGE_RING_MAX_OFF` of its
    ring off is asked on a tile, only where listed (an unlisted one raises), and only a base naming one takes a new
    key. A tile, or a card whose ring is on the map, is as before."""
    from types import SimpleNamespace

    import pytest

    shapes = {"A-1": box(-5, -5, 0, 5), "A-9": box(8.975, 0, 9.03, 0.01), "A-3": box(4, 4, 4.01, 4.01)}
    plan = {"main": SimpleNamespace(extent=(-1e6, -1e6, 1e6, 1e6), crs="+proj=laea +lat_0=0 +lon_0=0"),
            "width_px": 768, "height_px": 768}
    names = {c: c for c in shapes}
    store = _layer_store(shapes)
    _, how = sharedmaps.question_layer(store, plan, "A", names)
    assert how["A-9"] == "ringed" and how["A-3"] == "ringed" and how["A-1"] == "whole"
    with pytest.raises(sharedmaps.EdgeAskedUnlisted, match="A-9"):
        sharedmaps.question_layer(store, plan, "A", names, whole_map=True)
    monkeypatch.setattr(sharedmaps, "EDGE_ASKED_CARDS", frozenset({"A-9"}))
    _, how = sharedmaps.question_layer(store, plan, "A", names, whole_map=True)
    assert how["A-9"] == "tile" and how["A-3"] == "ringed" and how["A-1"] == "whole"

    (frame,) = sharedmaps.frames({"A-1": {"frame": "x", "locator": "L"}, "A-2": {"frame": "x", "locator": "L"}},
                                 {"A-1": "A", "A-2": "A"}, frozenset())
    q = {"A-1": "One", "A-2": "Two"}
    unlisted = sharedmaps.base_key(frame, "k", q)
    listed = sharedmaps.base_key(frame, "k", {**q, "A-9": "Nine"})
    monkeypatch.setattr(sharedmaps, "EDGE_ASKED_CARDS", frozenset())
    assert sharedmaps.base_key(frame, "k", q) == unlisted                 # a base naming no listed card: as before
    assert sharedmaps.base_key(frame, "k", {**q, "A-9": "Nine"}) != listed
    monkeypatch.undo()
    # "One map for all" (ruled 2026-12-19 by Jens Nordmark (@nordmarj)): that tile held the Chatham Islands nearly
    # alone, so New Zealand's cards ask on one map framed on their own land, and no card is listed here.
    assert not sharedmaps.EDGE_ASKED_CARDS and "NZL" in sharedmaps.COUNTRY_MAP_COUNTRIES


def test_a_card_just_under_the_floor_stays_on_its_countrys_own_map(monkeypatch):
    """"The shared map" (ruled 2026-12-19 by Jens Nordmark (@nordmarj)): Auckland, 290 phone px2 on New Zealand's own
    map, would be alone on a tile that holds it in the middle. A listed card reads as whole from `NEAR_FLOOR_SHARE` of
    the floor, on a country's own map alone; below that share, or unlisted, a card is as before, and only a map asking
    a listed card takes a new key."""
    import dataclasses
    from types import SimpleNamespace

    from src.codes import Level

    plan = {"main": SimpleNamespace(extent=(-1e6, -1e6, 1e6, 1e6), crs="+proj=laea +lat_0=0 +lon_0=0"),
            "width_px": 768, "height_px": 768}
    s = sharedmaps.PHONE_WIDTH_PX / 768

    def side(px2):                                  # degrees at the map's centre for a square of px2 phone px
        return (px2 ** 0.5 / s) * (2e6 / 768) / 111_000

    for px2, unlisted, listed in ((330, "whole", "whole"), (285, "tile", "whole"), (240, "tile", "tile")):
        d = side(px2)
        shapes = {"A-1": box(-5, -5, 0, 5), "A-2": box(0, 0, d, d)}
        store, names = _layer_store(shapes), {c: c for c in shapes}
        _, how = sharedmaps.question_layer(store, plan, "A", names, whole_map=True)
        assert how["A-2"] == unlisted, px2
        _, how = sharedmaps.question_layer(store, plan, "A", names, whole_map=True, near_floor=frozenset({"A-2"}))
        assert how["A-2"] == listed and how["A-1"] == "whole", px2

    assert sharedmaps.NEAR_FLOOR_CARDS == {"NZ-AUK"}
    own = questionmaps.QuestionJob("NZL", "NZ-AUK", "NZL", Level.ADM1.value, {"NZ-AUK": "A"}, ("NZ-AUK",), "out", None,
                                   country_map=True)
    assert questionmaps.near_floor_cards(own) == {"NZ-AUK"}
    assert not questionmaps.near_floor_cards(dataclasses.replace(own, country_map=False))
    other = dataclasses.replace(own, names={"NZ-STL": "S"}, cards=("NZ-STL",))
    assert _key_moves(monkeypatch, own, sharedmaps, "NEAR_FLOOR_VERSION", -1)
    assert not _key_moves(monkeypatch, other, sharedmaps, "NEAR_FLOOR_VERSION", -1)


def test_a_speck_is_asked_with_no_ring():
    """Ruled 2026-11-18 by Jens Nordmark (@nordmarj), "a speck, no ring and no tile": the map a speck is asked on
    leaves its ring out (without the rule FLK, MYT, TCA, ASM and 14 base specks are ringed, measured 2026-11-19),
    every other card's ring and how each card shows unchanged; a speck so unringed must be listed, and only the maps
    naming one take a new key."""
    import dataclasses
    from types import SimpleNamespace

    import pytest

    from src.codes import Level

    shapes = {"A-1": box(-5, -5, 0, 5), "A-3": box(8, 8, 8.01, 8.01), "A-6": box(-8, -8, -7.99, -7.99)}
    plan = {"main": SimpleNamespace(extent=(-1e6, -1e6, 1e6, 1e6), crs="+proj=laea +lat_0=0 +lon_0=0"),
            "width_px": 768, "height_px": 768}
    names = {c: c for c in shapes}
    store = _layer_store(shapes)
    ringed, how = sharedmaps.question_layer(store, plan, "A", names)
    assert 'class="rh" vector-effect="non-scaling-stroke" data-code="A-3"' in ringed
    plain, how2 = sharedmaps.question_layer(store, plan, "A", names, no_ring=frozenset({"A-3"}),
                                            no_ring_cards=frozenset({"A-3"}))
    rh = 'class="rh" vector-effect="non-scaling-stroke" data-code='
    assert how2 == how and rh + '"A-3"' not in plain and rh + '"A-6"' in plain and 'class="rg" data-code="A-3"' in plain
    with pytest.raises(ValueError, match="A-3"):
        sharedmaps.question_layer(store, plan, "A", names, no_ring=frozenset({"A-3"}), no_ring_cards=frozenset())
    # A speck the map does not ring (beside readable land) needs no listing.
    sharedmaps.question_layer(store, plan, "A", names, no_ring=frozenset({"A-1"}), no_ring_cards=frozenset())

    (frame,) = sharedmaps.frames({"A-1": {"frame": "x", "locator": "L"}, "A-2": {"frame": "x", "locator": "L"}},
                                 {"A-1": "A", "A-2": "A"}, frozenset())
    q = {"A-1": "One", "ID-KR": "Riau"}
    assert sharedmaps.base_key(frame, "k", q) == sharedmaps.base_key(frame, "k", q, ("A-1",))  # not a ringed speck
    assert sharedmaps.base_key(frame, "k", q) != sharedmaps.base_key(frame, "k", q, ("ID-KR",))
    region = questionmaps.QuestionJob("M49-061", "ASM", "ASM", Level.COUNTRY.value, {"ASM": "A", "WSM": "W"},
                                      ("ASM", "WSM"), "out", None, members=("ASM", "WSM"), draw_whole=True,
                                      level=Level.COUNTRY.value, odd_rule=True)
    assert questionmaps.job_key(region, {}) == questionmaps.job_key(dataclasses.replace(region, specks=("WSM",)), {})
    assert questionmaps.job_key(region, {}) != questionmaps.job_key(dataclasses.replace(region, specks=("ASM",)), {})
    # A job on a base draws no whole map: its base's key moves instead.
    on_base = dataclasses.replace(region, draw_whole=False, members=None)
    assert questionmaps.job_key(on_base, {}) == questionmaps.job_key(dataclasses.replace(on_base, specks=("ASM",)), {})
    assert questionmaps.listed_specks({"M49-061": {"speck": "WSM ASM"}}, "M49-061") == ("ASM", "WSM")
    assert questionmaps.listed_specks({}, "M49-061") == ()


def test_a_speck_too_small_to_see_takes_a_ring_mark():
    """Ruled 2026-11-19 by Jens Nordmark (@nordmarj), "Fixed marker", then "I think we use cricles rather than the
    diamond": a speck under 25 px2 or 6 px across on a 375 px phone gets an ordinary ring in the ring group, its own
    tap area (`data-code`), no halo; a speck already visible gets none, nor does a card that is no speck; where another
    card's ring the map draws already holds the speck, the mark is drawn with no stroke; a marked speck must be
    listed, and only the maps marking one take a new key."""
    import dataclasses
    import re
    from types import SimpleNamespace

    import pytest

    from src.codes import Level

    shapes = {"A-1": box(-5, -5, 0, 5), "A-3": box(8, 8, 8.01, 8.01), "A-6": box(-8, -8, -7.99, -7.99),
              "A-7": box(3, 3, 3.4, 3.4)}
    plan = {"main": SimpleNamespace(extent=(-1e6, -1e6, 1e6, 1e6), crs="+proj=laea +lat_0=0 +lon_0=0"),
            "width_px": 768, "height_px": 768}
    names = {c: c for c in shapes}
    store = _layer_store(shapes)
    specks = frozenset({"A-3", "A-7"})
    layer, how = sharedmaps.question_layer(store, plan, "A", names, no_ring=specks, marker_cards=frozenset({"A-3"}))
    marks = re.findall(r'<path class="mk" vector-effect="non-scaling-stroke" data-code="([^"]+)"', layer)
    assert marks == ["A-3"]                        # A-7 (~9 phone px across) is visible: no marker; A-6 is no speck
    assert "mkh" not in layer and "#2b2b2b" not in layer       # no diamond, no halo: the group's grey ring
    assert layer.index('class="wifrings"') < layer.index('class="mk"')     # hidden from an <img>, shown on a front
    d = re.search(r'class="mk"[^>]*d="M([^"]+)Z"', layer).group(1).split()
    xs = [float(p.split(",")[0]) for p in d]
    s = min(sharedmaps.PHONE_WIDTH_PX / 768, sharedmaps.PHONE_HEIGHT_PX / 768)
    assert len(d) > 12 and (max(xs) - min(xs)) * s == pytest.approx(2 * sharedmaps.RING_MIN_PX, abs=0.3)
    # Another card's ring holding the speck: the mark is kept as a tap area, with no stroke of its own.
    held = dict(shapes, **{"A-11": box(8.02, 8.02, 8.03, 8.03)})
    layer2, _ = sharedmaps.question_layer(_layer_store(held), plan, "A", {c: c for c in held}, no_ring=specks)
    assert 'class="rh" vector-effect="non-scaling-stroke" data-code="A-11"' in layer2
    assert re.findall(r'<path class="mk"([^>]*)data-code="([^"]+)"', layer2) == [
        (' vector-effect="non-scaling-stroke" stroke="none" ', "A-3")]
    plain, how2 = sharedmaps.question_layer(store, plan, "A", names, no_ring=specks)
    assert how2 == how and plain == layer
    with pytest.raises(ValueError, match="A-3"):
        sharedmaps.question_layer(store, plan, "A", names, no_ring=specks, marker_cards=frozenset())

    (frame,) = sharedmaps.frames({"A-1": {"frame": "x", "locator": "L"}, "A-2": {"frame": "x", "locator": "L"}},
                                 {"A-1": "A", "A-2": "A"}, frozenset())
    q = {"A-1": "One", "KZ-71": "Almaty"}
    assert sharedmaps.base_key(frame, "k", q) == sharedmaps.base_key(frame, "k", q, ("A-1",))
    assert sharedmaps.base_key(frame, "k", q) != sharedmaps.base_key(frame, "k", q, ("KZ-71",))
    region = questionmaps.QuestionJob("M49-039", "ITA", "ITA", Level.COUNTRY.value, {"VAT": "V", "ITA": "I"},
                                      ("VAT", "ITA"), "out", None, members=("VAT", "ITA"), draw_whole=True,
                                      level=Level.COUNTRY.value, odd_rule=True)
    assert questionmaps.job_key(region, {}) == questionmaps.job_key(dataclasses.replace(region, specks=("ITA",)), {})
    assert questionmaps.job_key(region, {}) != questionmaps.job_key(dataclasses.replace(region, specks=("VAT",)), {})
    assert {"VAT", "SMR", "GIB", "AND", "MCO", "KAB"} <= sharedmaps.SPECK_MARKER_CARDS
    # Prickly Pear Cays and Redonda are no specks on the tiny countries' own maps (2026-11-19): no list names them.
    assert not {"AIA.16_1", "AG-11"} & (sharedmaps.SPECK_MARKER_CARDS | sharedmaps.SPECK_RING_CARDS)
    # Tongatapu stays a speck on Tonga's own map, but seen there (42 px2): no mark.
    assert "TO-01" in sharedmaps.SPECK_RING_CARDS and "TO-01" not in sharedmaps.SPECK_MARKER_CARDS
    assert {"BJ-LI", "FLK"} <= sharedmaps.SPECK_MARKER_CARDS        # marked on the shape as drawn (2026-11-19)
    # Sevastopol (UA-40), marked on the land the claimed-ground paint leaves visible (2026-11-26), and Tokelau, a speck
    # on Polynesia's map once the cut's remnants stopped standing in the zoom-out rule's way (2026-11-28).
    assert {"UA-40", "TKL"} <= sharedmaps.SPECK_MARKER_CARDS


def test_a_map_rings_only_the_cards_asked_on_it():
    """Ruled 2026-11-19 by Jens Nordmark (@nordmarj), "only cards asked there": Anguilla's base drew seventeen rings,
    every one a card asked on a tile. A whole map rings only the cards it shows ``whole`` or ``ringed``, a tile only
    the cards asked on it; the rings left off are still measured (``how`` unchanged) and reported (``dropped``), and
    only the maps listed take a new key."""
    import dataclasses
    import re
    from types import SimpleNamespace

    from src.codes import Level

    shapes = {"A-1": box(-5, -5, 0, 5), "A-6": box(-8, -8, -7.99, -7.99),
              "A-9": box(5, -6, 5.01, -5.99), "A-10": box(5.05, -6, 5.06, -5.99)}
    plan = {"main": SimpleNamespace(extent=(-1e6, -1e6, 1e6, 1e6), crs="+proj=laea +lat_0=0 +lon_0=0"),
            "width_px": 768, "height_px": 768}
    names = {c: c for c in shapes}
    store = _layer_store(shapes)
    rings = lambda layer: re.findall(r'class="rh"[^>]*data-code="([^"]+)"', layer)     # noqa: E731
    dropped: list = []
    old, how = sharedmaps.question_layer(store, plan, "A", names, dropped=dropped)
    assert how["A-6"] == "ringed" and how["A-9"] == how["A-10"] == "tile"      # A-9 and A-10's rings overlap
    assert rings(old) == ["A-10", "A-6", "A-9"] and dropped == ["A-10", "A-9"]  # unlisted: drawn, but reported
    dropped = []
    whole, how2 = sharedmaps.question_layer(store, plan, "A", names, answered_rings=True, dropped=dropped)
    assert how2 == how and rings(whole) == ["A-6"] and dropped == ["A-10", "A-9"]
    tile, _ = sharedmaps.question_layer(store, plan, "A", names, answered=frozenset({"A-9"}))
    assert rings(tile) == ["A-9"]

    (frame,) = sharedmaps.frames({"A-1": {"frame": "x", "locator": "L"}, "A-2": {"frame": "x", "locator": "L"}},
                                 {"A-1": "A", "A-2": "A"}, frozenset())
    q = {"A-1": "One"}
    assert sharedmaps.base_key(frame, "k", q) == sharedmaps.base_key(frame, "k", q, (), False)
    assert sharedmaps.base_key(frame, "k", q) != sharedmaps.base_key(frame, "k", q, (), True)
    job = questionmaps.QuestionJob("A", "A", "A-1", Level.ADM1.value, names, tuple(shapes), "out", None)
    assert questionmaps.job_key(job, {}) != questionmaps.job_key(dataclasses.replace(job, answered_rings=True), {})
    assert questionmaps.job_key(job, {}) != questionmaps.job_key(dataclasses.replace(job, country_map=True), {})


def test_a_speck_drawn_over_another_row_is_marked_whatever_its_size():
    """2026-11-19: Baikonur, 8 px across on Central Asia's map, was asked as a speck with no mark, its land drawn and
    tagged but showing no edge - the line between it and Kazakhstan is in no border layer. A speck drawn over another
    country's row (`UNDER_OTHER_LEVEL0`) is marked at any size; another speck that size is not."""
    big = box(100, 100, 140, 140)          # 40 canvas px: far past the floor at any phone scale used here
    view = box(0, 0, 768, 768)
    marks = sharedmaps.speck_markers({"KAB": big, "XYZ": big}, ["KAB", "XYZ"], 0.5, view)
    assert set(marks) == {"KAB"} and marks["KAB"][1]
    assert "KAB" in sharedmaps.SPECK_MARKER_CARDS


def test_a_tile_keeps_every_ring_and_only_the_whole_map_drops_them():
    """Ruled 2026-11-19 by Jens Nordmark (@nordmarj), "Whole maps only": the answered-rings rule drops a ring on a
    whole question map only, so a tile still offers another card's ring as a wrong answer and is planned as without
    the rule - no speck, cluster or lonely card moves; on the whole map, a ring counts as a comparable only for a card
    asked there."""
    w, h = 1000, 800
    speck = lambda x: box(x, 400, x + 0.0001, 400.0001)       # noqa: E731
    regions = {"S": speck(500), "N": speck(503)}
    for codes in (["S", "N"], ["S"]):
        lonely_old: set = set()
        lonely_new: set = set()
        old = questionmaps.plan_tiles("T", regions, codes, w, h, w + 300, lonely=lonely_old)
        new = questionmaps.plan_tiles("T", regions, codes, w, h, w + 300, lonely=lonely_new, answered_only=True)
        assert new == old and lonely_new == lonely_old
    assert set(questionmaps.plan_tiles("T", regions, ["S"], w, h, w + 300, answered_only=True)) == {"S"}   # N's ring
    # The whole map: two ringed specks asked there are each other's comparable; one asked on a tile is not.
    for whole, comp in ((["S", "N"], 1), (["S"], 0)):
        classes: dict = {}
        questionmaps.plan_tiles("T", regions, [], w, h, w + 300, odd_rule=True, classes=classes, whole_codes=whole,
                                answered_only=True)
        assert classes["S"]["comp"] == comp


def test_a_tiny_country_is_measured_by_its_cards_share_of_the_base():
    """Ruled 2026-11-19 by Jens Nordmark (@nordmarj): "somethig must be wrong about the zooming when it comes to
    anguilla, it could easily be one single map". A country whose cards span under `COUNTRY_MAP_SHARE` of their base's
    width asks on a map of its own; the listed countries are measured, and each one's base is in fact under it."""
    assert sharedmaps.country_share({"A": box(10, 0, 20, 5), "B": box(30, 0, 40, 5), "C": None}, 1000) == 0.03
    assert sharedmaps.country_share({}, 1000) == 1.0
    assert sharedmaps.COUNTRY_MAP_SHARE == 0.05
    assert {"AIA", "NRU", "BMU", "SYC"} <= sharedmaps.COUNTRY_MAP_COUNTRIES


def test_a_card_natural_earth_paints_as_another_country_is_drawn_from_its_own_land():
    """2026-11-19 (Jens Nordmark (@nordmarj): "generally, not per code"): Natural Earth's Vatican City is a 0.012 km2
    hole in Italy's row while the card's own land, 0.49 km2, lies 97.5% under Italy's, so Southern Europe's map drew the
    card's ground as Italy. A card whose own land the countries layer paints mostly as other rows takes the moved-land
    treatment; a card mostly its own row's (San Marino, 72%) does not; one so painted must be listed."""
    from types import SimpleNamespace

    import geopandas as gpd

    italy = box(0, 0, 10, 10).difference(box(5, 5, 5.01, 5.01)).difference(box(2, 2, 2.7, 3))
    ne = gpd.GeoDataFrame(geometry=[italy, box(5, 5, 5.01, 5.01), box(2, 2, 2.7, 3)], index=["ITA", "VAT", "SMR"])
    own = {"ITA": italy, "VAT": box(4.9, 4.9, 5.1, 5.1), "SMR": box(1.7, 2, 2.7, 3)}
    store = SimpleNamespace(countries=lambda: ne, record=lambda rc: SimpleNamespace(geometry=own[rc.value]),
                            drawn_geometry=lambda rc, g: g)
    under = sharedmaps.under_other_rows(store, ["ITA", "VAT", "SMR", "XQA"])
    assert list(under) == ["VAT"] and under["VAT"] > 0.99
    assert "VAT" in sharedmaps.UNDER_OTHER_LEVEL0 and "VAT" in sharedmaps.moved_land_codes()
    assert not {"SMR", "GIB", "SXM", "LIE"} & sharedmaps.UNDER_OTHER_LEVEL0
    # Measured over every region map's members (2026-11-19; ruled by Jens Nordmark (@nordmarj), "list all three"):
    # Baikonur, Guantanamo, Western Sahara.
    assert sharedmaps.UNDER_OTHER_LEVEL0 == {"ESH", "KAB", "USG", "VAT"}
    assert {"ESH", "KAB", "USG"} <= sharedmaps.moved_land_codes()
    assert issubclass(questionmaps.UnderOtherUnlisted, ValueError)


def test_the_moved_land_cut_leaves_no_remnant_of_the_row():
    """2026-11-19: Natural Earth's France row, simplified in the store, reached past the raw copy of Guadeloupe and
    Martinique the region map cuts, and 22 slivers of it stayed, tagged France. A part of a cut row wholly within
    `CUT_REMNANT_PX` of the cut is dropped on a listed map and counted on any; a real part of the row stays."""
    import numpy as np

    from src import engine
    from src import prepared as P

    card = engine.Card.__new__(engine.Card)
    copy = box(0, 0, 10, 10)
    card.region_land = {"GLP": (copy, box(1, 1, 9, 9))}
    card._region_land_polys = lambda view, g: (np.array([g], dtype=object), np.zeros(1, dtype=np.int64))
    view = P.View("main", "EPSG:3857", (-100, -100, 100, 100), 1.0)
    polys = np.array([box(0, 0, 10.6, 10),          # the copy as the store simplified it: a 0.6 px sliver past the cut
                      box(-50, 0, 0.3, 10),         # a row reaching into the cut: its real land stays
                      box(30, 0, 40, 10)], dtype=object)    # a row the cut misses
    rows = np.array([1, 2, 3], dtype=np.int64)

    def cut(drop):
        card.cut_remnant_px, card.drop_cut_remnants, card.cut_remnants = questionmaps.CUT_REMNANT_PX, drop, 0
        p, r = card.cut_region_land(view, polys, rows)
        return sorted((int(x), round(g.area, 3)) for g, x in zip(p, r)), card.cut_remnants

    kept, n = cut(False)
    assert n == 1 and kept == [(1, 6.0), (2, 500.0), (3, 100.0)]        # unlisted: the sliver counted, kept
    dropped, n = cut(True)
    assert n == 1 and dropped == [(2, 500.0), (3, 100.0)]
    card.cut_remnant_px = None                                          # an engine card no question map set up
    card.drop_cut_remnants, card.cut_remnants = False, 0
    assert len(card.cut_region_land(view, polys, rows)[0]) == 3 and card.cut_remnants == 0


def test_the_tap_regions_drop_the_remnants_the_drawing_drops():
    """2026-11-28: the drawing dropped Antarctica's slivers beside Peter I's cut, but the tap regions kept them, so they
    were ringed as Antarctica - the island card's only wrong answer. On a listed map the question layer drops a part of
    a cut row (or of the land no card holds) lying wholly within `CUT_REMNANT_PX` of the cut; a real part stays."""
    cut = box(0, 0, 10, 10)
    near = cut.buffer(questionmaps.CUT_REMNANT_PX)
    sliver, land = box(10, 0, 10.6, 10), box(-50, 0, 0, 10)
    kept = sharedmaps._less_remnants(sliver.union(land), near)
    assert round(kept.area, 3) == land.area
    assert sharedmaps._less_remnants(sliver, near).is_empty
    assert sharedmaps._less_remnants(sliver.union(land), None).area == sliver.union(land).area   # an unlisted map
    listed, unlisted = _region_job(["ATA"], "M49-010"), _region_job(["FRA"], "M49-202")
    assert questionmaps.remnant_px(listed) == questionmaps.CUT_REMNANT_PX and questionmaps.remnant_px(unlisted) is None


def test_only_the_maps_with_cut_remnants_take_the_remnant_rule(monkeypatch):
    # M49-202 is the unlisted control (M49-143 carries the host-ground rule since 2026-11-20).
    assert "M49-029" in questionmaps.CUT_REMNANT_MAPS and "M49-202" not in questionmaps.CUT_REMNANT_MAPS
    listed, unlisted = _region_job(["FRA"], "M49-029"), _region_job(["FRA"], "M49-202")
    for name in ("CUT_REMNANT_VERSION", "CUT_REMNANT_PX"):
        assert _key_moves(monkeypatch, listed, questionmaps, name, -1)
        assert not _key_moves(monkeypatch, unlisted, questionmaps, name, -1)
    # Listing a map is what moves its key.
    assert _key_moves(monkeypatch, unlisted, questionmaps, "CUT_REMNANT_MAPS",
                      questionmaps.CUT_REMNANT_MAPS | {"M49-202"})


def test_only_the_listed_maps_take_the_2026_11_20_rules(monkeypatch):
    """The dash, edge-ring and preview-frame rules (ruled 2026-11-20 by Jens Nordmark (@nordmarj)) key only the maps
    their lists name."""
    from wif_map import render

    assert {"ATA", "M49-010", "PSE-a"} <= questionmaps.DASH_RULE_MAPS
    assert {"ATA", "M49-021", "M49-154"} <= questionmaps.EDGE_RING_MAPS
    assert questionmaps.PREVIEW_FRAME_MAPS == {"COK", "MDV", "MHL", "TUV", "UMI"}
    assert "M49-154" in questionmaps.HOST_GROUND_MAPS
    # Each rule's parts move the key of a map its list names, and of no other.
    rules = [("M49-154", sharedmaps, "DASH_RULE_VERSION"), ("M49-154", sharedmaps, "DASH_OTHER_SHARE"),
             ("M49-154", sharedmaps, "EDGE_RINGS_VERSION"), ("M49-154", sharedmaps, "HOST_UNDER_VERSION"),
             ("M49-154", sharedmaps, "HOST_UNDER_STYLE"), ("MDV", render, "OVERVIEW_FRAME_MIN_PX")]
    for listed, module, name in rules:
        assert _key_moves(monkeypatch, _region_job(["FRA"], listed), module, name, -1), name
        for stem in ("M49-018", "M49-202"):
            assert stem not in (questionmaps.DASH_RULE_MAPS | questionmaps.EDGE_RING_MAPS
                                | questionmaps.CUT_REMNANT_MAPS | questionmaps.HOST_GROUND_MAPS
                                | questionmaps.PREVIEW_FRAME_MAPS)
            assert not _key_moves(monkeypatch, _region_job(["FRA"], stem), module, name, -1), (stem, name)
    # The edge-ring rule keys only a map the job draws whole; a base's moves the base's key.
    assert not _key_moves(monkeypatch, _region_job(["FRA"], "M49-154", draw_whole=False), sharedmaps,
                          "EDGE_RINGS_VERSION", -1)
    assert render.OVERVIEW_FRAME_MIN_PX >= render.PANEL_FRAME_MIN_PX


def test_a_tiles_preview_box_is_measured_at_the_panels_drawn_scale():
    """2026-11-22: the gutter's equal-aspect axes shrink to the whole map's shape, so a 512x768
    map in a square gutter is drawn at the height's scale; measured at the width's, 22 tiles' boxes drew at 5-7 px."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from wif_map import render

    extent = (0.0, 0.0, 512.0, 768.0)
    rect = (0.5, 0.5, 0.25, 0.25)                                         # 300 x 300 px on a 1200 px square figure
    mpp = render.panel_drawn_mpp(extent, rect, (1200.0, 1200.0))
    assert mpp == __import__("pytest").approx(768.0 / 300.0)              # the height decides, not 512 / 300
    fig = plt.figure(figsize=(12, 12), dpi=100)
    ax = render._panel_axes(fig, rect, extent, render.RenderSpec())
    fig.canvas.draw()
    drawn = ax.get_window_extent()
    assert drawn.width == __import__("pytest").approx(512.0 / mpp, abs=0.5)
    assert drawn.height == __import__("pytest").approx(300.0, abs=0.5)
    plt.close(fig)


def test_a_tiles_preview_box_is_drawn_at_its_floor_however_small():
    """Ruled 2026-11-20 by Jens Nordmark (@nordmarj): the gutter preview always shows the tile's box, at least
    `render.OVERVIEW_FRAME_MIN_PX`, centred on the tile's true box; a panel frame keeps its old floor."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from wif_map import render

    spec = render.RenderSpec()
    fig, ax = plt.subplots()
    tiny = box(100, 100, 102, 101)                                        # 2 px at 1 m per px
    assert not render._draw_panel_frame(ax, tiny, 1.0, spec, 7)
    assert render._draw_panel_frame(ax, tiny, 1.0, spec, 7, min_px=render.OVERVIEW_FRAME_MIN_PX)
    xs, ys = ax.lines[-1].get_data()
    assert max(xs) - min(xs) == __import__("pytest").approx(render.OVERVIEW_FRAME_MIN_PX)
    assert (max(xs) + min(xs)) / 2 == __import__("pytest").approx(101) and (max(ys) + min(ys)) / 2 == \
        __import__("pytest").approx(100.5)
    plt.close(fig)


def test_a_country_card_zooms_out_to_the_whole_map_where_its_ring_is_clear():
    """Ruled 2026-11-20 by Jens Nordmark (@nordmarj), "A country card zooms out": a card whose ring on the whole map
    overlaps no other ring asks there as a speck (the Maldives on Southern Asia's map), never on a deep tile."""
    w, h = 1000, 800
    regions = {"S": box(500, 400, 500.5, 400.5), "N": box(502, 380, 600, 450)}      # beside a readable neighbour
    before = questionmaps.plan_tiles("T", regions, ["S"], w, h, w + 300, set(), classes={})
    assert before["S"][0] > 50                                  # a deep tile, as without the rule
    out, classes = set(), {}
    assert questionmaps.plan_tiles("T", regions, ["S"], w, h, w + 300, out, classes=classes, zoom_out=True) == {}
    assert classes["S"]["cls"] == "speck" and classes["S"]["rule"] == "zoom-out" and not out
    assert classes["S"]["comp"] >= 0                            # measured on the whole map like any speck


def test_cards_whose_rings_meet_take_the_shallowest_tile_that_parts_them():
    """Sint Maarten and Saint-Martin share an island: their rings overlap on the whole map, so both ask on the
    shallowest tile on which their rings are parted (sharing at most `ZOOM_OUT_RING_SHARE` of either), each ringed
    there - shallower than the tile that shows them."""
    import math

    from shapely.geometry import Point

    w, h = 1000, 800
    regions = {"S": box(500, 400, 500.5, 400.5), "T": box(501, 400, 501.5, 400.5), "N": box(100, 100, 300, 300)}
    before = questionmaps.plan_tiles("T", regions, ["S", "T"], w, h, w + 300, set())
    out, classes = set(), {}
    after = questionmaps.plan_tiles("T", regions, ["S", "T"], w, h, w + 300, out, classes=classes, zoom_out=True)
    assert set(after) == {"S", "T"} and out == {"S", "T"}
    assert not any(e["cls"] == "speck" for e in classes.values())
    for c in "ST":
        k = after[c][0]
        assert k < before[c][0]
        # The two rings (as the layer draws them, centres 1 px apart) parted on the tile.
        sk = questionmaps.phone_scale(w, h) * k
        r = max(math.hypot(0.5, 0.5) / 2 + sharedmaps.RING_GAP_PX / sk, sharedmaps.RING_MIN_PX / sk)
        a, b = Point(500.25, 400.25).buffer(r, 12), Point(501.25, 400.25).buffer(r, 12)
        assert a.intersection(b).area <= questionmaps.ZOOM_OUT_RING_SHARE * a.area * 1.05
    # The rule moves a card off the whole map only for a ring: alone in the sea it asks there.
    out, classes = set(), {}
    assert questionmaps.plan_tiles("T", {"S": regions["S"], "N": regions["N"]}, ["S"], w, h, w + 300, out,
                                   classes=classes, zoom_out=True) == {}


def test_only_the_m49_maps_take_the_zoom_out_rule():
    from src.codes import Level

    m49 = questionmaps.QuestionJob("M49-061", "WSM", "WSM", Level.COUNTRY.value, {"WSM": "W"}, ("WSM",), "out", None,
                                   members=("WSM",), draw_whole=True, level=Level.COUNTRY.value)
    base = questionmaps.QuestionJob("NGA", "NG-LA", "NGA", Level.ADM1.value, {"NG-LA": "L"}, ("NG-LA",), "out", None)
    own = questionmaps.QuestionJob("TON", "TO-01", "TON", Level.ADM1.value, {"TO-01": "T"}, ("TO-01",), "out", None,
                                   members=("TO-01",), draw_whole=True, level=Level.ADM1.value, whole_name="TON-q.svg")
    polar = questionmaps.QuestionJob("ATA", "ATA", "ATA", Level.COUNTRY.value, {"ATA": "A"}, ("ATA",), "out", None,
                                     members=("ATA",), draw_whole=True, level=Level.COUNTRY.value)
    assert questionmaps.zoom_out_applies(m49)
    assert not any(questionmaps.zoom_out_applies(j) for j in (base, own, polar))


def test_a_listed_island_countrys_subdivisions_zoom_out_and_only_its_key_moves(monkeypatch):
    """Ruled 2026-11-28 by Jens Nordmark (@nordmarj), "All cards, 15 maps": the subdivision cards of an island country
    `ISLAND_ZOOM_OUT_MAPS` lists zoom out as country cards do; another country's subdivision map keeps its plan and
    its key."""
    from src.codes import Level

    assert {"MHL", "MDV", "TUV"} <= questionmaps.ISLAND_ZOOM_OUT_MAPS and "NGA" not in questionmaps.ISLAND_ZOOM_OUT_MAPS
    # The Philippine provinces, by their map's stem (ruled 2026-12-19 by Jens Nordmark (@nordmarj), "The island rule").
    assert "PHL-l2" in questionmaps.ISLAND_ZOOM_OUT_MAPS and "PHL" not in questionmaps.ISLAND_ZOOM_OUT_MAPS
    island = questionmaps.QuestionJob("MHL", "MH-ENI", "MHL", Level.ADM1.value, {"MH-ENI": "E"}, ("MH-ENI",), "out", None)
    other = questionmaps.QuestionJob("NGA", "NG-LA", "NGA", Level.ADM1.value, {"NG-LA": "L"}, ("NG-LA",), "out", None)
    assert questionmaps.zoom_out_applies(island) and not questionmaps.zoom_out_applies(other)
    assert _key_moves(monkeypatch, island, questionmaps, "ZOOM_OUT_VERSION", -1)
    assert not _key_moves(monkeypatch, other, questionmaps, "ZOOM_OUT_VERSION", -1)
    assert _key_moves(monkeypatch, other, questionmaps, "ISLAND_ZOOM_OUT_MAPS",
                      questionmaps.ISLAND_ZOOM_OUT_MAPS | {"NGA"})



def test_rings_sharing_little_are_parted_on_the_whole_map():
    """The Maldives' ring meets India's Lakshadweep ring, Nauru's Kiribati's Banaba ring: rings sharing at most
    `ZOOM_OUT_RING_SHARE` of the smaller are parted, so both cards still ask on the whole map."""
    import math

    w, h = 1000, 800
    s = questionmaps.phone_scale(w, h)
    r = max(math.hypot(0.5, 0.5) / 2 + sharedmaps.RING_GAP_PX / s, sharedmaps.RING_MIN_PX / s)
    d = 1.5 * r                                    # two equal rings sharing about a sixth of each
    regions = {"S": box(500, 400, 500.5, 400.5), "T": box(500 + d, 400, 500.5 + d, 400.5),
               "N": box(100, 100, 300, 300)}
    out, classes = set(), {}
    assert questionmaps.plan_tiles("T", regions, ["S", "T"], w, h, w + 300, out, classes=classes,
                                   zoom_out=True) == {}
    assert {c: classes[c]["rule"] for c in "ST"} == {"S": "zoom-out", "T": "zoom-out"}


def _two_plans(monkeypatch, without: dict, with_rule: dict, listed: set):
    """`_zoom_out_floored` over two given plans, ``code -> tile``, the cards of the second ringed."""
    def fake(stem, regions, codes, w, h, ww, zoomed_out, context, lonely, *, classes, zoom_out, _floored, **kw):
        tiles = with_rule if zoom_out else without
        classes.update({c: {"cls": "weak", "zoom": t[0]} for c, t in tiles.items()})
        zoomed_out.update(tiles if zoom_out else ())
        return dict(tiles)

    monkeypatch.setattr(questionmaps, "plan_tiles", fake)
    monkeypatch.setattr(questionmaps, "CLOSER_TILE_CARDS", frozenset(listed))
    ringed, classes = set(), {}
    codes = sorted({*without, *with_rule})
    return (questionmaps._zoom_out_floored("M", {}, codes, 1, 1, 1, ringed, None, set(), True, classes, (), False),
            ringed, classes)


def test_a_card_listed_for_a_closer_tile_is_asked_where_the_plan_without_the_rule_asks_it(monkeypatch):
    """Ruled 2026-12-29 by Jens Nordmark (@nordmarj), "Closer map for both": American Samoa's two districts on Tutuila.
    Only the listed card moves, and it is not ringed there."""
    without, with_rule = {"S": (4, 1, 12), "T": (4, 1, 12)}, {"S": (2, 1, 6), "T": (2, 1, 6)}
    got, ringed, classes = _two_plans(monkeypatch, without, with_rule, {"S"})
    assert got == {"S": (4, 1, 12), "T": (2, 1, 6)} and ringed == {"T"}
    assert classes == {"S": {"cls": "weak", "zoom": 4, "rule": "closer"}, "T": {"cls": "weak", "zoom": 2}}


def test_a_closer_tile_that_is_no_closer_is_refused(monkeypatch):
    import pytest

    for without in ({"S": (2, 0, 0)}, {"T": (4, 0, 0)}):
        with monkeypatch.context() as patch, pytest.raises(questionmaps.CloserTileIdle, match="closer-tile"):
            _two_plans(patch, without, {"S": (2, 1, 6)}, {"S"})


def test_only_a_map_asking_a_card_listed_for_a_closer_tile_carries_the_rule_in_its_key(monkeypatch):
    from src.codes import Level

    assert questionmaps.CLOSER_TILE_CARDS == {"ASM.1_1", "ASM.4_1"} and "ASM" in questionmaps.ISLAND_ZOOM_OUT_MAPS
    asks, not_asked = (questionmaps.QuestionJob("ASM", "ASM.1_1", "ASM", Level.ADM1.value, {"ASM.1_1": "E", "ASM.2_1": "M"},
                                                cards, "out", None) for cards in (("ASM.1_1",), ("ASM.2_1",)))
    assert _key_moves(monkeypatch, asks, questionmaps, "CLOSER_TILE_VERSION", -1)
    assert not _key_moves(monkeypatch, not_asked, questionmaps, "CLOSER_TILE_VERSION", -1)


def test_the_zoom_out_rule_never_asks_a_card_deeper_than_without_it(monkeypatch):
    """A card the plan without the rule asks on a shallower view keeps it: a speck on the whole map (San Marino,
    Macao), or a tile of less zoom (Timor-Leste's cluster tile at x2, kept 2026-11-19); otherwise the rule's view."""
    plans = {
        False: ({"T": (2, 1, 1), "U": (9, 3, 3), "V": (4, 0, 0)},
                {"T": {"cls": "cluster", "zoom": 2}, "S": {"cls": "speck", "zoom": 1},
                 "U": {"cls": "weak", "zoom": 9}, "V": {"cls": "blends", "zoom": 4}}, {"U"}),
        True: ({"S": (2, 0, 0), "T": (3, 1, 1), "V": (4, 2, 2)},
               {"S": {"cls": "blends", "zoom": 2}, "T": {"cls": "weak", "zoom": 3},
                "U": {"cls": "speck", "zoom": 1, "rule": "zoom-out"}, "V": {"cls": "blends", "zoom": 4}}, {"S", "T"}),
    }

    def fake(stem, regions, codes, w, h, ww, zoomed_out, context, lonely, *, classes, zoom_out, _floored, **kw):
        assert not _floored
        tiles, cl, zo = plans[zoom_out]
        classes.update(cl)
        zoomed_out.update(zo)
        return dict(tiles)

    real = questionmaps.plan_tiles
    monkeypatch.setattr(questionmaps, "plan_tiles", fake)
    zo, classes = set(), {}
    got = questionmaps._zoom_out_floored("M", {}, ["S", "T", "U", "V"], 1, 1, 1, zo, None, set(), True, classes,
                                         (), False)
    monkeypatch.setattr(questionmaps, "plan_tiles", real)
    assert got == {"T": (2, 1, 1), "V": (4, 2, 2)}
    assert classes["S"] == {"cls": "speck", "zoom": 1, "rule": "as-before"}
    assert classes["T"]["rule"] == "as-before" and classes["U"]["rule"] == "zoom-out" and "rule" not in classes["V"]
    assert zo == set()



def test_only_the_maps_the_painted_over_rule_changes_take_its_key(monkeypatch):
    """Ruled 2026-11-26 by Jens Nordmark (@nordmarj), "Half, as shown": the claimed-ground paint rule keys only the
    stems `PAINTED_OVER_MAPS` lists - measured on every built map of the countries `claimed_ground_countries.tsv`
    lists: Ukraine, Somalia, Georgia, Cyprus, India and Moldova; the other countries with painted ground (Armenia,
    Azerbaijan, Morocco, Pakistan ...), whose paint covers no card enough, are left alone, as is every other map."""
    assert questionmaps.PAINTED_OVER_MAPS == {"CYP", "GEO", "IND", "MDA", "SOM", "UKR"}
    assert "UA-40" in sharedmaps.SPECK_MARKER_CARDS
    for name in ("PAINTED_OVER_VERSION", "DASH_OTHER_SHARE"):
        assert _key_moves(monkeypatch, _region_job(["UKR"], "UKR", draw_whole=False), sharedmaps, name, -1), name
        for stem in ("ARM", "AZE", "MAR", "PAK", "NGA", "M49-018"):
            assert stem not in questionmaps.PAINTED_OVER_MAPS | questionmaps.DASH_RULE_MAPS
            assert not _key_moves(monkeypatch, _region_job(["X"], stem, draw_whole=False), sharedmaps, name, -1), \
                (stem, name)


def test_a_plan_is_kept_in_the_build_and_read_back_only_for_the_very_same_inputs(monkeypatch, tmp_path):
    # A plan of a few hundred cards takes hours: a refusal, the measurement and the rerun must plan it once.
    import dataclasses
    from types import SimpleNamespace

    from src.codes import Level

    calls = []

    def fake(stem, regions, codes, width, height, whole_width, zoomed_out, context, lonely, **kw):
        calls.append(stem)
        zoomed_out.add("B")
        lonely.add("C")
        kw["classes"]["A"] = {"cls": "odd", "zoom": 2}
        return {"A": (2, 1, 1)}

    monkeypatch.setattr(questionmaps, "plan_tiles", fake)
    job = questionmaps.QuestionJob("CHN-l2", "X", "CHN", Level.ADM1.value, {"A": "A"}, ("A",), "out",
                                   SimpleNamespace(build_dir=str(tmp_path)))
    regions = {"A": box(0, 0, 10, 10), "B": box(20, 0, 30, 10), "C": None}
    args = (["A"], 800.0, 600.0, 900.0, [box(40, 0, 50, 10)], [])
    first = questionmaps.planned_tiles(job, regions, *args)
    assert first == ({"A": (2, 1, 1)}, {"B"}, {"C"}, {"A": {"cls": "odd", "zoom": 2}}, set())
    assert questionmaps.planned_tiles(job, dict(regions), *args) == first
    assert calls == ["CHN-l2"]
    assert len(list((tmp_path / questionmaps.PLAN_CACHE_DIR).glob("CHN-l2-*.pkl"))) == 1
    # Any input moved plans afresh: a region, the context, the rule, the cards.
    questionmaps.planned_tiles(job, {**regions, "A": box(0, 0, 10, 11)}, *args)
    questionmaps.planned_tiles(job, regions, ["A"], 800.0, 600.0, 900.0, [], [])
    questionmaps.planned_tiles(dataclasses.replace(job, odd_rule=True), regions, *args)
    questionmaps.planned_tiles(job, regions, ["A", "B"], *args[1:])
    assert len(calls) == 5
    # No build directory (a test's job): planned every time, nothing kept.
    bare = dataclasses.replace(job, config=None)
    questionmaps.planned_tiles(bare, regions, *args)
    questionmaps.planned_tiles(bare, regions, *args)
    assert len(calls) == 7


def _split_card(w: int, h: int) -> tuple[dict, object]:
    """``(regions, share)``: a card of three parts, the third too far off for any tile to hold them all, asked beside
    five others beyond its largest part, so that the tile most cards share leaves the second part off; ``share`` reads
    the card's land on a tile."""
    from shapely.geometry import MultiPolygon

    side = (sharedmaps.VISIBLE_AREA_PX ** 0.5) / questionmaps.phone_scale(w + 300, h) * 0.6    # visible at zoom 2
    regions = {"S": MultiPolygon([box(300, 400, 300 + side, 400 + side), box(300, 600, 300 + side / 2, 600 + side / 2),
                                  box(950, 400, 952, 402)])}
    for n in range(5):
        regions[f"N{n}"] = box(150 + 2 * side * n, 150, 150 + 2 * side * n + side, 150 + side)
    regions["B"] = box(420, 580, 420 + side, 580 + side)       # a wrong answer beside the second part too

    def share(tile) -> float:
        g = regions["S"]
        return g.intersection(box(*questionmaps.tile_box(w, h, *tile))).area / g.area

    return regions, share


def test_a_card_framed_on_its_largest_part_takes_the_tile_showing_the_most_of_its_land():
    """A tile holding the largest part was as good as any other that did, however much of the rest it left off."""
    w, h = 1000, 800
    regions, share = _split_card(w, h)
    short: set = set()
    before = questionmaps.plan_tiles("T", regions, list(regions), w, h, w + 300, short=short)
    assert short == {"S"} and share(before["S"]) < questionmaps.LAND_SHOWN_SHARE
    after = questionmaps.plan_tiles("T", regions, list(regions), w, h, w + 300, land_rule=True)
    assert share(before["S"]) < 0.85 and share(after["S"]) > 0.99 and after["S"][0] == before["S"][0]
    assert {c: t for c, t in after.items() if c != "S"} == {c: t for c, t in before.items() if c != "S"}


def test_the_land_comes_before_parted_rings():
    """A tile parts the card's ring from a neighbour's by leaving off the land the two meet at (Kili off the Marshall
    Islands' tile). Ruled 2026-12-28 by Jens Nordmark (@nordmarj), "Show the land": the tile with that land is taken."""
    w, h = 1000, 800
    regions, share = _split_card(w, h)
    x0, y0, x1, y1 = regions["S"].geoms[1].bounds
    regions["R"] = box(x0 - 8, y0, x0 - 6, y0 + 2)              # a speck whose ring meets the second part's
    short: set = set()
    before = questionmaps.plan_tiles("T", regions, ["S"], w, h, w + 300, short=short)
    assert share(before["S"]) < 0.85 and short == {"S"}
    after = questionmaps.plan_tiles("T", regions, ["S"], w, h, w + 300, land_rule=True)
    assert share(after["S"]) > 0.99 and after["S"][0] == before["S"][0]


def test_a_map_the_land_shown_rule_would_change_stops_the_plan_unless_listed(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from src.codes import Level

    job = questionmaps.QuestionJob("NGA", "NG-LA", "NGA", Level.ADM1.value, {"NG-LA": "L"}, ("NG-LA",), str(tmp_path),
                                   None, draw_whole=False, how={"NG-LA": "tile"})
    eng = SimpleNamespace(today=lambda: None)
    card = SimpleNamespace(decide=lambda main_view=None: {"width_px": 1000, "height_px": 800, "layout": {"width": 1300}})
    monkeypatch.setattr(sharedmaps, "question_layer", lambda *a, **kw: ("", {}))
    short = {"NG-LA"}
    monkeypatch.setattr(questionmaps, "planned_tiles", lambda *a: (
        {"NG-LA": (2, 1, 1)}, set(), set(), {"NG-LA": {"cls": "blends", "zoom": 2}}, set(short)))
    assert "NGA" not in questionmaps.LAND_SHOWN_MAPS
    with pytest.raises(questionmaps.LandShownUnlisted, match=r"NGA asks NG-LA .*land-shown"):
        questionmaps.plan_question(job, eng, card)
    monkeypatch.setattr(questionmaps, "LAND_SHOWN_MAPS", questionmaps.LAND_SHOWN_MAPS | {"NGA"})
    assert questionmaps.plan_question(job, eng, card)["tiles"] == {"NG-LA": (2, 1, 1)}
    monkeypatch.setattr(questionmaps, "LAND_SHOWN_MAPS", frozenset())
    short.clear()                                                # a map it changes nothing on needs no row
    assert questionmaps.plan_question(job, eng, card)["tiles"] == {"NG-LA": (2, 1, 1)}


def test_the_zoom_out_rule_names_a_short_card_only_where_it_keeps_the_plan_that_leaves_it_short(monkeypatch):
    """Each card takes one of two plans, so one short in the plan it does not take is on no short tile."""
    plans = {False: ({"T": (2, 1, 1), "U": (9, 3, 3)}, {"T", "U"}), True: ({"T": (3, 1, 1), "U": (4, 2, 2)}, set())}
    asked = []

    def fake(*args, zoom_out, land_rule, short, **kw):
        asked.append(land_rule)
        tiles, left = plans[zoom_out]
        short.update(left)
        return dict(tiles)

    monkeypatch.setattr(questionmaps, "plan_tiles", fake)
    short: set = set()
    got = questionmaps._zoom_out_floored("M", {}, ["T", "U"], 1, 1, 1, set(), None, set(), True, {}, (), False,
                                         land_rule=True, short=short)
    assert got == {"T": (2, 1, 1), "U": (4, 2, 2)} and short == {"T"} and asked == [True, True]


def test_only_a_listed_maps_key_holds_the_land_shown_rule(monkeypatch):
    from src.codes import Level

    listed = questionmaps.QuestionJob("M49-057", "GUM", None, Level.COUNTRY.value, {"MNP": "N"}, ("MNP",), "out", None,
                                      members=("GUM", "MNP"))
    other = questionmaps.QuestionJob("NGA", "NG-LA", "NGA", Level.ADM1.value, {"NG-LA": "L"}, ("NG-LA",), "out", None)
    assert "M49-057" in questionmaps.LAND_SHOWN_MAPS and "NGA" not in questionmaps.LAND_SHOWN_MAPS
    for name in ("LAND_SHOWN_VERSION", "LAND_SHOWN_SHARE"):
        assert _key_moves(monkeypatch, listed, questionmaps, name, -1)
        assert not _key_moves(monkeypatch, other, questionmaps, name, -1)


def test_a_regions_map_is_keyed_on_the_outline_of_every_country_card_in_view(tmp_path):
    """A region's map is judged on the own land of its neighbours' cards too: Spain's outline taken from another
    dataset moves Northern Africa's map, though no member's key moves. A country's own map holds none of them."""
    from types import SimpleNamespace

    from src import cli
    from src.codes import parse_one

    codes = [parse_one(c, {"MA": "MAR"}) for c in ("MAR", "TUN", "ESP", "ITA", "ATA", "MA-01", "MA-02")]
    state = {"bases": {"MAR-b1.svg": {"base": "MA-01", "key": "k"}},
             "questions": {c: {"base": "MAR-b1.svg", "how": "whole"} for c in ("MA-01", "MA-02")}}

    def keys(outlines=None):
        _, out = cli._question_jobs(SimpleNamespace(notes_file=tmp_path / "regions.tsv"), codes,
                                    SimpleNamespace(dir=tmp_path), lambda c: c.value, {}, state, outlines)
        return out

    before, after = keys({"ESP": "a", "MAR": "b"}), keys({"ESP": "c", "MAR": "b"})
    assert {"M49-015", "M49-039", "ATA", "MAR"} == set(before)
    assert {stem for stem in before if before[stem] != after[stem]} == {"M49-015", "M49-039", "ATA"}
    assert keys() == keys(None) and keys()["MAR"] == before["MAR"]
