"""The click cards' regression check (`src/clickcheck.py`): the SVG reading, a card's row and its hard failures, and
the diff's comparison and order."""
from src import clickcheck as cc

LAND = frozenset({"#dcdcdc"})


def _svg(body: str, w: int = 400, h: int = 300, extra: str = "") -> str:
    return (f'<svg data-wifq="0 0 {w} {h}" {extra}xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
            f'viewBox="0 0 {w} {h}">{body}</svg>')


def _sq(x, y, s):
    return f"M{x} {y} L{x + s} {y} L{x + s} {y + s} L{x} {y + s} Z"


def test_path_data_is_read_relative_and_absolute_with_a_dot_dropped():
    rings = cc.path_rings("m10 10 10 0 0 10-10 0zm20 0h5v5h-5zm1 1h0")
    assert rings[0] == [(10, 10), (20, 10), (20, 20), (10, 20)]
    assert rings[1] == [(30, 10), (35, 10), (35, 15), (30, 15)]
    assert len(rings) == 2


def test_a_nested_transform_and_the_drawing_scale_are_applied():
    q = cc.QuestionMap(_svg(f'<g transform="scale(0.1)"><path class="rg" data-code="A" d="{_sq(1000, 1000, 500)}"/></g>'
                            f'<svg x="300" y="0" width="100" height="100" viewBox="0 0 10 10">'
                            f'<path class="rg" data-code="B" d="{_sq(0, 0, 5)}"/></svg>'), LAND)
    got = {c: g.bounds for _, c, g, _ in q.rg}
    assert got["A"] == (100.0, 100.0, 150.0, 150.0)
    assert got["B"] == (300.0, 0.0, 350.0, 50.0)


def _rows(body, cards, file="X-b1.svg", extra=""):
    return cc.card_rows(cc.QuestionMap(_svg(body, extra=extra), LAND), file,
                        {c: (1, "XXX") for c in cards})


def test_a_row_reads_how_a_card_is_asked_and_its_hard_failures():
    body = (f'<path class="rg" data-code="A" d="{_sq(100, 100, 100)}"/>'      # whole
            f'<path class="rg" data-code="B" d="{_sq(300, 250, 1)}"/>'         # a speck, unmarked
            f'<path class="rg" data-code="C" d="{_sq(20, 250, 1)}"/>'          # ringed, its ring on D's
            f'<path class="rg" data-code="D" d="{_sq(30, 250, 1)}"/>'
            f'<path class="rg" data-code="E" d="{_sq(360, 20, 1)}"/>'          # a speck, marked
            f'<g class="wifrings"><path class="rh" data-code="C" d="{_sq(10, 240, 20)}"/>'
            f'<path class="rh" data-code="D" d="{_sq(20, 240, 20)}"/>'
            f'<path class="mk" data-code="E" d="{_sq(350, 10, 20)}"/></g>')
    rows = _rows(body, "ABCDE")
    assert rows["A"]["how"] == "whole" and rows["A"]["fail"] == "" and rows["A"]["wrong"] == "card"
    assert rows["B"]["how"] == "speck" and rows["B"]["fail"] == "invisible-unmarked"
    # A tap inside both rings is the asked card's (`resolveTap`, 2026-11-19): listed, no longer a failure.
    assert rows["C"]["how"] == "ringed" and rows["C"]["fail"] == "" and "overlap-lenient:D" in rows["C"]["info"]
    assert rows["E"]["how"] == "speck" and rows["E"]["mark"] == "own" and rows["E"]["fail"] == ""
    assert rows["A"]["rings_on_map"] == "3"


def test_a_card_alone_on_a_tile_offers_no_wrong_answer_unless_free_land_is_beyond_a_fingertip():
    lone = f'<path class="rg" data-code="A" d="{_sq(100, 100, 100)}"/>'
    assert _rows(lone, "A", "X-q4-1-1.svg")["A"]["fail"] == "no-wrong-answer"
    near = lone + f'<g fill="#dcdcdc"><path d="{_sq(201, 100, 4)}"/></g>'
    assert _rows(near, "A", "X-q4-1-1.svg")["A"]["wrong"] == "none"
    far = lone + f'<g fill="#dcdcdc"><path d="{_sq(300, 100, 50)}"/></g>'
    row = _rows(far, "A", "X-q4-1-1.svg")["A"]
    assert (row["how"], row["zoom"], row["wrong"], row["fail"]) == ("tile", "4", "land", "")


def test_a_card_drawn_under_another_cards_land_is_covered():
    body = (f'<path class="rg" data-code="A" d="{_sq(100, 100, 100)}"/>'
            f'<path class="rg" data-code="B" d="{_sq(90, 90, 120)}"/>')
    rows = _rows(body, "AB")
    assert "covered" in rows["A"]["fail"] and "covered" not in rows["B"]["fail"]


def test_the_tap_area_of_a_tile_leaves_out_its_gutter():
    body = (f'<path class="rg" data-code="A" d="{_sq(100, 100, 100)}"/>'
            f'<path class="rg" data-code="B" d="{_sq(320, 100, 60)}"/>')
    rows = _rows(body, "A", "X-q2-0-0.svg", extra='data-wifqtap="0 0 300 300" ')
    assert rows["A"]["fail"] == "no-wrong-answer"


def _row(code, **kw):
    base = {k: "" for k in cc.COLUMNS}
    base.update(code=code, level="1", iso3="XXX", file="X-b1.svg", map_kind="base", how="whole", zoom="1",
                vis_px2="100.0", vis_w_px="20.0", ring="no", mark="-", wrong="card", rings_on_map="0",
                comparables="3", spread="0.10")
    base.update(kw)
    return base


def test_the_comparison_counts_a_size_only_beyond_its_tolerance():
    assert cc.changed_fields(_row("A"), _row("A", vis_px2="105.0")) == []
    assert cc.changed_fields(_row("A"), _row("A", vis_px2="120.0")) == ["vis_px2"]
    assert cc.changed_fields(_row("A"), _row("A", how="speck", mark="own")) == ["how", "mark"]
    assert cc.changed_fields(None, _row("A")) == ["added"]
    assert cc.changed_fields(_row("A"), None) == ["removed"]


def test_the_diff_lists_the_high_risk_groups_first():
    old = {c: _row(c) for c in ("ZZ-1", "VAT", "AIA.1_1", "MV-01", "XAB", "NGA")}
    old["AIA.1_1"]["iso3"], old["MV-01"]["iso3"] = "AIA", "MDV"
    old["NGA"].update(level="0", iso3="NGA", map_kind="region", spread="0.30")
    new = {c: {**r, "how": "speck"} for c, r in old.items()}
    new["UNCHANGED"] = old["UNCHANGED"] = _row("UNCHANGED")
    diff = cc.diff_rows(old, new, tiny=frozenset({"AIA"}), claim_codes=frozenset({"XAB"}))
    assert [(g, c) for g, c, *_ in diff] == [("microstate-or-enclave", "VAT"), ("tiny-country-map", "AIA.1_1"),
                                             ("dense-archipelago", "MV-01"), ("region-map-overseas", "NGA"),
                                             ("disputed-or-claimant", "XAB"), ("other", "ZZ-1")]


def test_a_card_with_no_question_map_now_is_a_hard_failure():
    old = {c: _row(c) for c in ("A", "XSH")}
    new = {"A": _row("A"), "B": _row("B")}
    assert cc.lost_cards(old, new) == ["XSH"]
    text = cc.summary(old, new, cc.diff_rows(old, new))
    assert "lost (a click card before, no question map now): 1" in text
    assert any(line.strip().startswith("FAIL XSH: lost") for line in text.splitlines())


def test_a_stale_hand_list_is_named():
    rows = {"A": _row("A", how="speck", mark="own"), "B": _row("B", how="tile")}
    import src.sharedmaps as sm

    saved = sm.SPECK_RING_CARDS, sm.SPECK_MARKER_CARDS
    try:
        sm.SPECK_RING_CARDS, sm.SPECK_MARKER_CARDS = frozenset({"A", "B"}), frozenset({"A", "GONE"})
        got = cc.stale_hand_lists(rows, {"X"}, {"X": ("B",), "__table__": ("X", "OLD")})
    finally:
        sm.SPECK_RING_CARDS, sm.SPECK_MARKER_CARDS = saved
    assert "SPECK_RING_CARDS: no longer a speck: B" in got
    assert "SPECK_MARKER_CARDS: no click card: GONE" in got
    assert "odd_tile_maps.tsv: no such question map: OLD" in got
    assert "odd_tile_maps.tsv X: listed speck no longer a speck: B" in got


def test_a_listed_map_its_rule_no_longer_changes_is_a_stale_key(monkeypatch):
    import src.questionmaps as qm

    monkeypatch.setattr(qm, "ANSWERED_RING_MAPS", frozenset({"X", "Y", "Z"}))
    monkeypatch.setattr(qm, "CUT_REMNANT_MAPS", frozenset({"X", "Y"}))
    rules = {"X": {"left_off": [], "cut_remnants": 0}, "Y": {"left_off": ["A"], "cut_remnants": 3}}   # Z: not drawn
    got = cc.stale_hand_lists({}, {"X", "Y", "Z"}, {"__table__": (), "__rules__": rules})
    assert [line for line in got if line.startswith(("ANSWERED_RING_MAPS", "CUT_REMNANT_MAPS"))] == [
        "ANSWERED_RING_MAPS: listed, leaves no ring off: X", "CUT_REMNANT_MAPS: listed, its cut leaves no remnant: X"]


def test_an_odd_table_row_is_checked_against_the_classes_its_map_measured():
    """A listed map takes its specks from the table, so its rows say ``speck`` whatever the rule now measures."""
    rows = {"XSH": _row("XSH", how="speck"), "AK": _row("AK", how="inset"), "DC": _row("DC", how="speck")}
    rules = {}
    cc.add_measured_specks(rules, {"M": {"classes": {"XSH": {"cls": "blends"}, "DC": {"cls": "speck"},
                                                     "NEW": {"cls": "speck"}}}})
    got = cc.stale_hand_lists(rows, {"M"}, {"M": ("XSH", "AK", "DC"), "__table__": ("M",), "__rules__": rules})
    assert "odd_tile_maps.tsv M: listed speck the rule no longer measures one: XSH" in got
    assert "odd_tile_maps.tsv M: a speck the rule measures, not listed: NEW" in got
    assert not any("AK" in line for line in got)                       # an inset is shown after the classes


def test_a_guard_a_map_raised_fails_its_cards():
    rows = [_row("A"), _row("B", fail="covered"), _row("C")]
    cc.add_guard_failures(rows, {"M49-013-q.svg": {"error": "CutRemnantUnlisted: three remnants",
                                                    "cards": ["A", "B", "GONE"]}})
    assert [r["fail"] for r in rows] == ["guard:CutRemnantUnlisted", "covered;guard:CutRemnantUnlisted", ""]
