"""R1 at 10 km (ruled 2026-10-19 by Jens Nordmark (@nordmarj)): only points naming the capital count, a
three-source outlier is dropped, GeoNames > Overture > Wikipedia > Natural Earth with a point inside the
region preferred, a question where the sources disagree or a lone point lies outside, a seat outside two
sources agree on stands, two sources agreeing on another place never make our capital, a split capital is
one row per city, and `-` has none. All on fixtures: no data read."""

from __future__ import annotations

import pytest

from src import capitalpick as cp
from src import questions as questions_mod

KM = 1 / 111.2      # degrees of latitude per km, near enough for a fixture


def gn(lat, lon, *names, out=0.0):
    return cp.Candidate(cp.GEONAMES, lat, lon, names or ("Town",), "geonames:1 (dump)", out)


def ov(lat, lon, *names, out=0.0):
    return cp.Candidate(cp.OVERTURE, lat, lon, names or ("Town",), "overture:x (release r)", out)


def ne(lat, lon, *names, out=0.0):
    return cp.Candidate(cp.NATURAL_EARTH, lat, lon, names or ("Town",), "naturalearth:v \"Town\"", out)


def wp(lat, lon, *names, out=0.0):
    return cp.Candidate(cp.WIKIPEDIA, lat, lon, names or ("Town",), "wiki:en:1@2 (Town)", out)


def chosen_source(p):
    return next(s for s, c in p.counting.items() if c is p.chosen)


def test_agreement_takes_geonames_first():
    p = cp.pick("X", "Town", [ne(0, 0), ov(1 * KM, 0), gn(2 * KM, 0)])
    assert (p.outcome, p.kind, chosen_source(p)) == (cp.POINT, cp.AGREED, cp.GEONAMES)
    assert set(p.counting) == {cp.GEONAMES, cp.OVERTURE, cp.NATURAL_EARTH}


def test_priority_order_without_geonames():
    p = cp.pick("X", "Town", [ne(0, 0), wp(1 * KM, 0), ov(2 * KM, 0)])
    assert chosen_source(p) == cp.OVERTURE
    p = cp.pick("X", "Town", [ne(0, 0), wp(1 * KM, 0)])
    assert chosen_source(p) == cp.WIKIPEDIA


def test_a_third_source_far_from_both_others_is_dropped():
    # Tainan: GeoNames' point 36 km off, Overture and Natural Earth together.
    p = cp.pick("X", "Town", [gn(36 * KM, 0), ov(0, 0), ne(1 * KM, 0)])
    assert (p.outcome, p.kind, chosen_source(p)) == (cp.POINT, cp.OUTVOTED, cp.OVERTURE)
    assert set(p.dropped) == {cp.GEONAMES}
    assert "dropped" in cp.why(p)


def test_no_outlier_dropped_from_two_sources_but_a_question():
    p = cp.pick("X", "Town", [ov(0, 0), ne(22 * KM, 0)])
    assert (p.outcome, p.kind, chosen_source(p)) == (cp.QUESTION, cp.DISAGREE, cp.OVERTURE)
    assert p.dropped == {}
    assert list(p.far) == [cp.NATURAL_EARTH]


def test_three_all_apart_is_a_question_nothing_dropped():
    p = cp.pick("X", "Town", [gn(0, 0), ov(20 * KM, 0), ne(40 * KM, 0)])
    assert (p.outcome, p.kind) == (cp.QUESTION, cp.DISAGREE)
    assert p.dropped == {}


def test_within_ten_km_is_agreement():
    p = cp.pick("X", "Town", [gn(0, 0), ov(9.5 * KM, 0)])
    assert (p.outcome, p.kind) == (cp.POINT, cp.AGREED)


def test_inside_preferred_over_priority():
    p = cp.pick("X", "Town", [gn(0, 0, out=3.0), ov(1 * KM, 0, out=0.0)])
    assert chosen_source(p) == cp.OVERTURE
    assert (p.outcome, p.kind) == (cp.POINT, cp.AGREED)


def test_a_point_within_two_km_of_the_edge_is_inside():
    p = cp.pick("X", "Town", [gn(0, 0, out=1.5), ov(1 * KM, 0, out=0.0)])
    assert chosen_source(p) == cp.GEONAMES


def test_lone_point_outside_is_a_question():
    p = cp.pick("X", "Town", [ov(0, 0, out=7.0)])
    assert (p.outcome, p.kind, chosen_source(p)) == (cp.QUESTION, cp.OUTSIDE, cp.OVERTURE)
    # the question row keeps the point the rule would choose
    assert cp.row_of(p)["lat"] == "0.000000"


def test_lone_point_at_the_edge_stands():
    p = cp.pick("X", "Town", [wp(0, 0, out=1.9)])
    assert (p.outcome, p.kind) == (cp.POINT, cp.AGREED)


def test_two_sources_agreeing_outside_stand_as_the_seat():
    p = cp.pick("X", "Town", [gn(0, 0, out=8.0), ov(1 * KM, 0, out=8.5)])
    assert (p.outcome, p.kind, chosen_source(p)) == (cp.POINT, cp.SEAT_OUTSIDE, cp.GEONAMES)


def test_an_unmeasured_point_raises_no_outside_question():
    p = cp.pick("X", "Town", [ov(0, 0, out=None)])
    assert (p.outcome, p.kind) == (cp.POINT, cp.AGREED)
    assert "region not measured" in cp.why(p)


def test_two_sources_agreeing_on_another_place_are_never_our_capital():
    # Allada: GeoNames and Overture both give Ouidah, 1 km apart.
    p = cp.pick("BEN.3_1", "Allada", [gn(0, 0, "Ouidah"), ov(1 * KM, 0, "Ouidah")])
    assert (p.outcome, p.kind) == (cp.QUESTION, cp.ANOTHER_PLACE)
    assert p.chosen is None and len(p.another_place) == 2
    assert cp.row_of(p)["lat"] == "" and cp.row_of(p)["source"] == ""


def test_another_place_beside_our_capital_is_reported_not_counted():
    p = cp.pick("X", "Town", [gn(0, 0, "Town"), ov(30 * KM, 0, "Elsewhere")])
    assert (p.outcome, p.kind) == (cp.POINT, cp.AGREED)
    assert set(p.counting) == {cp.GEONAMES}
    assert [c.source for c in p.another_place] == [cp.OVERTURE]
    assert "names another place" in cp.why(p)


def test_an_unnamed_point_within_five_km_of_a_named_one_counts():
    p = cp.pick("X", "Kunduz", [ov(0, 0, "Kunduz"), ne(4 * KM, 0, "Kondoz-Old")])
    assert p.how[cp.NATURAL_EARTH] == "same-place"
    p = cp.pick("X", "Kunduz", [ov(0, 0, "Kunduz"), ne(6 * KM, 0, "Kondoz-Old")])
    assert cp.NATURAL_EARTH not in p.counting


def test_near_spelling_counts():
    p = cp.pick("X", "Kočani", [ne(0, 0, "Kochani")])
    assert p.how[cp.NATURAL_EARTH] == "near-spelling"
    assert cp.near_spelling(["St Peter"], "Saint Peter")
    assert not cp.near_spelling(["Ouidah"], "Allada")


def test_split_capital_is_one_pick_per_city():
    cands = [ov(0, 0, "Muan"), ov(50 * KM, 0, "Gwangju"), gn(0.5 * KM, 0, "Muan")]
    cities = cp.cities_of("Gwangju / Muan / Suncheon")
    assert cities == ["Gwangju", "Muan", "Suncheon"]
    picks = {c: cp.pick("KR-46", c, cands, cities) for c in cities}
    assert chosen_source(picks["Muan"]) == cp.GEONAMES
    assert picks["Gwangju"].chosen.lat == pytest.approx(50 * KM)
    # a city no source places is no row, not "another place": the others' points are theirs
    assert (picks["Suncheon"].outcome, picks["Suncheon"].kind) == (cp.NONE, cp.NO_POINT)


def test_a_split_capitals_other_city_is_never_same_place():
    # Muan's point 3 km from Gwangju's must not count for Gwangju.
    cands = [ov(0, 0, "Gwangju"), gn(3 * KM, 0, "Muan")]
    p = cp.pick("X", "Gwangju", cands, ["Gwangju", "Muan"])
    assert set(p.counting) == {cp.OVERTURE}


def test_dash_and_empty_have_no_city():
    assert cp.cities_of("-") == [] and cp.cities_of("") == []
    assert cp.cities_of("Georgetown (Guyana)") == ["Georgetown"]


def test_no_candidate_is_no_point():
    p = cp.pick("X", "Town", [])
    assert (p.outcome, p.kind) == (cp.NONE, cp.NO_POINT)


def test_why_is_impersonal_and_names_the_rule():
    p = cp.pick("X", "Town", [gn(0, 0), ov(1 * KM, 0)])
    text = cp.why(p)
    assert not cp.PERSON.search(text)
    assert "rule R1" in text and "redo: apply rule R1" in text and "overture:x" in text
    assert "src.capitalpick" not in text and "CLAUDE.md" not in text      # content-only (ruled 2026-11-17)


def test_person_pattern_is_readings():
    from src import reading

    assert cp.PERSON.pattern == reading.PERSON.pattern


# ------------------------------------------------------------------------------------------ the table

def _row(code, city, lat="1.000000", outcome=cp.POINT, why="point (agreed)", source=cp.GEONAMES):
    return {"code": code, "city": city, "lat": lat, "lon": "2.000000", "source": source, "cite": "c",
            "outcome": outcome, "#why": why}


def test_table_round_trip_with_bom(tmp_path):
    path = tmp_path / cp.TABLE_FILE
    rows = {("B", "Two"): _row("B", "Two"), ("A", "Muan"): _row("A", "Muan"), ("A", "Gwangju"): _row("A", "Gwangju")}
    cp.write(path, rows, {"A": ["Gwangju", "Muan"]})
    raw = path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    lines = raw.decode("utf-8-sig").splitlines()
    assert lines[0] == "\t".join(cp.COLUMNS)
    assert [line.split("\t")[1] for line in lines[1:]] == ["Gwangju", "Muan", "Two"]
    assert cp.load(path) == rows


def test_table_refuses_bad_rows_all_at_once(tmp_path):
    path = tmp_path / cp.TABLE_FILE
    path.write_text("\t".join(cp.COLUMNS) + "\n"
                    + "\t".join(_row("A", "X", outcome="maybe").values()) + "\n"
                    + "\t".join(_row("A", "Y", lat="north").values()) + "\n"
                    + "\t".join(_row("A", "Y").values()) + "\n", encoding="utf-8")
    with pytest.raises(cp.CapitalPointsError) as error:
        cp.load(path)
    text = str(error.value)
    assert "maybe" in text and "not a point" in text and "listed twice" in text


def test_merge_never_overwrites_a_persons_row():
    person = _row("A", "X", lat="5.000000", why="point; moved to the city hall by Jens Nordmark (@nordmarj)")
    existing = {("A", "X"): person, ("A", "Gone"): _row("A", "Gone"), ("B", "Old"): _row("B", "Old", why="x (@someone)")}
    fresh = {("A", "X"): _row("A", "X"), ("C", "New"): _row("C", "New")}
    rows, report = cp.merge(existing, fresh)
    assert rows[("A", "X")] is person
    assert ("A", "Gone") not in rows and ("A", "Gone") in report["dropped"]
    assert ("B", "Old") in rows and ("B", "Old") in report["person_stale"]
    assert ("A", "X") in report["person_differs"]
    assert ("C", "New") in report["added"]


def test_merge_keeps_a_machine_row_no_input_placed():
    # A pick with no point is left out of `fresh`; its row stays while the card still has that city.
    existing = {("X-1", "A"): _row("X-1", "A")}
    rows, report = cp.merge(existing, {}, {"X-1": ["A"]})
    assert ("X-1", "A") in rows and ("X-1", "A") in report["kept_no_point"]
    rows, report = cp.merge(existing, {}, {"X-1": ["B"]})
    assert ("X-1", "A") not in rows and ("X-1", "A") in report["dropped"]


def test_questions_one_per_card_and_merged_by_source(tmp_path):
    cands = [ov(0, 0, "Muan", out=9.0), ov(50 * KM, 0, "Gwangju", out=4.0)]
    cities = ["Gwangju", "Muan"]
    picks = [cp.pick("KR-46", c, cands, cities) for c in cities]
    assert [p.kind for p in picks] == [cp.OUTSIDE, cp.OUTSIDE]
    raised = cp.questions_of(picks, {}, "2026-10-19")
    assert len(raised) == 1
    q = raised[0]
    assert (q.code, q.field, q.source, q.opened, q.verdict) == ("KR-46", "capitalPoint", "capital-points",
                                                               "2026-10-19", "")
    assert "Gwangju" in q.question and "Muan" in q.question and len(q.candidates) == 2
    # a person's table row answers its city: no question for it
    answered = {("KR-46", "Muan"): _row("KR-46", "Muan", why="by Jens Nordmark (@nordmarj)")}
    assert "Muan" not in cp.questions_of(picks, answered, "2026-10-19")[0].question
    # merged through questions.merge: another source's open question on the cell is enriched, not replaced
    other = questions_mod.Question("KR-46", "capitalPoint", "Which city?", ("Muan",), "reading", "2026-10-01")
    merged = questions_mod.merge([other], raised, "2026-10-19", gathered={cp.SOURCE_NAME})
    assert merged[0].source == "reading+capital-points" and merged[0].opened == "2026-10-01"
    path = tmp_path / "questions.tsv"
    questions_mod.write(path, raised)
    assert questions_mod.load(path) == raised


def test_why_lists_only_the_nearest_other_places():
    cands = [gn(0, 0)] + [ne(k * KM, 0, f"Other{k}") for k in range(20, 26)]
    p = cp.pick("X", "Town", cands)
    text = cp.why(p)
    assert "'Other20'" in text and "'Other22'" in text and "'Other23'" not in text
    assert "and 3 more points naming other places" in text


# --- the committed table against the cards of today -----------------------------------------------------------------


def test_a_renamed_capital_leaves_a_stale_row_and_a_city_without_one():
    table = {("JEY.8_1", "Saint Mary"): _row("JEY.8_1", "Saint Mary"),
             ("A", "Kept"): _row("A", "Kept", why="point accepted by Jens Nordmark (@nordmarj)"),
             ("B", "Town"): _row("B", "Town")}
    cities = {"JEY.8_1": ["St Mary"], "A": ["Renamed"], "B": ["Town", "Unplaced"]}
    stale, missing = cp.out_of_date(table, cities)
    assert stale == [("JEY.8_1", "Saint Mary")]          # a person's row is never stale; B's is current
    assert missing == [("JEY.8_1", "St Mary")]           # B's unplaced city is no evidence of a rename


def test_the_committed_table_names_only_cities_the_cards_have():
    """`capital_points.tsv` is keyed on the card's code and the city as `capitalEng` writes it, so a corrected
    spelling (`Saint Mary` -> `St Mary`) orphans its row until `capitalpick --pick --apply` is run again: 12 rows
    stood so from 2026-11-29 to 2026-12-08."""
    from src import geonames

    path = cp.table_path()
    if not path.exists():
        pytest.skip("no capital_points.tsv in this checkout")
    cities = {code: cp.cities_of(cell.get("capitalEng", "")) for code, cell in geonames.note_cells(cp.NOTES_FILE).items()}
    stale, missing = cp.out_of_date(cp.load(path), cities)
    assert stale == [], f"rows for a city the card no longer names (rerun capitalpick --pick): {stale[:12]}"


def test_a_pick_is_not_written_while_a_capital_card_is_missing_from_the_capitals_report():
    # Belgium's provinces, 2026-12-08: added after the report was made, their rows rested on one source of five.
    assert cp.unready({"not_in_capitals_report": [], "capitals_report_stale": ["A: report 'x', notes 'y'"]}) == ""
    text = cp.unready({"not_in_capitals_report": ["BE-VAN", "BE-VBR"]})
    assert "2 capital card(s)" in text and "BE-VAN, BE-VBR" in text and "geo-deck --capitals" in text


# ------------------------------------------------------------------------------- a pick of a few codes

def _narrow_fixture(tmp_path, monkeypatch):
    """A table of three cards (A's two cities in its capital's order, not the alphabet's) and a gather in which
    every card's sources moved: a narrowed pick must move only the cards it names."""
    notes = tmp_path / "regions.tsv"
    path = cp.table_path(notes)
    before = {("A", "Muan"): _row("A", "Muan"), ("A", "Gwangju"): _row("A", "Gwangju"),
              ("B", "Two"): _row("B", "Two"), ("C", "Three"): _row("C", "Three")}
    cp.write(path, before, {"A": ["Muan", "Gwangju"]})
    cities = {"A": ["Muan", "Gwangju"], "B": ["Two"], "C": ["Three"]}
    found = {code: [gn(5.0, 6.0, *parts)] for code, parts in cities.items()}
    notes_out = {"geonames_no_point": ["A Q1: not-joined", "B Q2: not-joined"], "not_in_capitals_report": ["C"],
                 "wikipedia_stale": ["B: fetched for 'x', now 'y'"]}
    monkeypatch.setattr(cp, "gather", lambda *a, **k: (cities, found, notes_out))
    monkeypatch.setattr(cp, "measure_inside", lambda found, *a, **k: (found, {}))
    return notes, path


def test_a_pick_narrowed_to_codes_picks_and_reports_only_those(tmp_path, monkeypatch):
    notes, _ = _narrow_fixture(tmp_path, monkeypatch)
    picks, cities, notes_out = cp.run(tmp_path / "config.toml", notes, tmp_path / "capitals.json",
                                      log=lambda _: None, codes=["B"])
    assert [(p.code, p.city) for p in picks] == [("B", "Two")] and list(cities) == ["B"]
    assert notes_out == {"geonames_no_point": ["B Q2: not-joined"], "not_in_capitals_report": [],
                         "wikipedia_stale": ["B: fetched for 'x', now 'y'"], "not_drawable": []}
    assert cp.unready(notes_out) == ""      # C's absence from the report does not hold back B's pick
    with pytest.raises(SystemExit, match="Z"):
        cp.run(tmp_path / "config.toml", notes, tmp_path / "capitals.json", log=lambda _: None, codes=["B", "Z"])


def test_a_pick_narrowed_to_codes_leaves_every_other_row_as_it_stands(tmp_path, monkeypatch):
    notes, path = _narrow_fixture(tmp_path, monkeypatch)
    lines_before = path.read_text(encoding="utf-8-sig").splitlines()
    assert cp.main(["--pick", "--codes", "B", "--apply", "--notes", str(notes),
                    "--config", str(tmp_path / "config.toml")]) == 0
    lines_after = path.read_text(encoding="utf-8-sig").splitlines()
    assert [line.split("\t")[:2] for line in lines_after[1:]] == [["A", "Muan"], ["A", "Gwangju"], ["B", "Two"],
                                                                 ["C", "Three"]]
    changed = [a.split("\t")[0] for a, b in zip(lines_before, lines_after) if a != b]
    assert changed == ["B"]                 # A and C kept byte for byte, though their sources moved too
    assert cp.load(path)[("B", "Two")]["lat"] == "5.000000"


def test_codes_narrow_the_pick_alone(tmp_path):
    with pytest.raises(SystemExit) as error:
        cp.main(["--questions", "--codes", "B"])
    assert error.value.code == 2


def test_a_card_the_geonames_extract_lost_holds_the_table_back(monkeypatch, tmp_path):
    from src import geonames

    items = {"FJI": (["Q712"], ["Q38807"]), "IT-MI": ([], []), "LIE": ([], []), "NU-AN": ([], [])}
    monkeypatch.setattr(geonames, "items_for", lambda code, dest: items[code])
    existing = {("FJI", "Suva"): {"source": cp.GEONAMES}, ("IT-MI", "Milan"): {"source": cp.GEONAMES},
                ("LIE", "Vaduz"): {"source": cp.OVERTURE},
                ("NU-AN", "Alofi North"): {"source": cp.GEONAMES, "#why": "point (written by hand); ruled by Jens "
                                           "Nordmark (@nordmarj)"}}
    lost = cp.lost_by_geonames(existing, {"FJI", "IT-MI", "LIE", "NU-AN"}, tmp_path)
    assert lost == ["IT-MI"] and cp.lost_by_geonames(existing, {"FJI", "LIE"}, tmp_path) == []
    text = cp.unready({"lost_by_geonames": lost})
    assert "IT-MI" in text and "--wikidata" in text and "src.geonames --build" in text


# ------------------------------------------------------------- a city whose capital is the city itself

# Ruled 2026-12-24 by Jens Nordmark (@nordmarj): a prefecture-level city's capital is the city itself, never a
# district within it; its point is the city's own place.

def _own(cand, item):
    from dataclasses import replace
    return replace(cand, item=item)


def test_a_point_tied_to_the_cards_own_item_counts_whatever_its_name():
    p = cp.pick("X", "City", [_own(gn(0, 0, "City Proper"), "Q1"), _own(ov(1 * KM, 0, "Chengguan"), "Q1")],
                own_items=("Q1",))
    assert p.outcome == cp.POINT and chosen_source(p) == cp.GEONAMES
    assert p.how == {cp.GEONAMES: "own item", cp.OVERTURE: "own item"} and p.city_itself


def test_a_point_tied_to_a_district_never_counts_even_where_it_names_the_city():
    district = _own(ov(1 * KM, 0, "City"), "Q2")
    p = cp.pick("X", "City", [_own(gn(0, 0), "Q1"), district], own_items=("Q1",))
    assert set(p.counting) == {cp.GEONAMES} and district in p.another_place
    assert "not the card's own item" in cp.why(p)


def test_near_a_named_point_is_not_enough_for_a_city_itself():
    # Without the rule, Overture's unnamed point 2 km away counts as the same place; under it, it does not.
    cands = [gn(0, 0, "City"), ov(2 * KM, 0, "Gucheng")]
    assert set(cp.pick("X", "City", cands).counting) == {cp.GEONAMES, cp.OVERTURE}
    assert set(cp.pick("X", "City", cands, own_items=("Q1",)).counting) == {cp.GEONAMES}


def test_a_point_tied_to_no_item_counts_where_it_names_the_city():
    p = cp.pick("X", "City", [ne(0, 0, "City"), wp(1 * KM, 0, "City")], own_items=("Q1",))
    assert set(p.counting) == {cp.NATURAL_EARTH, cp.WIKIPEDIA}


def test_the_citys_own_place_and_a_point_far_from_it_make_a_question():
    p = cp.pick("X", "City", [_own(gn(0, 0), "Q1"), _own(ov(80 * KM, 0, "City"), "Q1")], own_items=("Q1",))
    assert p.outcome == cp.QUESTION and p.kind == cp.DISAGREE


def test_the_rule_is_named_in_the_row_and_a_row_without_it_is_unchanged():
    city = cp.pick("X", "City", [_own(gn(0, 0), "Q1")], own_items=("Q1",))
    plain = cp.pick("X", "City", [gn(0, 0, "City")])
    assert cp.CITY_ITSELF_RULE in cp.why(city) and cp.CITY_ITSELF_RULE not in cp.why(plain)
    assert not cp.PERSON.search(cp.CITY_ITSELF_RULE)      # the row stays the tool's, never a person's


def test_pick_all_hands_each_card_its_own_items():
    cities = {"A": ["City"], "B": ["Town"]}
    found = {"A": [_own(gn(0, 0, "City"), "Q1"), _own(ov(1 * KM, 0, "City"), "Q9")],
             "B": [gn(0, 0, "Town"), ov(1 * KM, 0, "Elsewhere")]}
    a, b = cp.pick_all(cities, found, cp.own_items_of({cp.CITY_ITSELF_NOTE: ["A: Q1"]}))
    assert set(a.counting) == {cp.GEONAMES} and a.city_itself
    assert set(b.counting) == {cp.GEONAMES, cp.OVERTURE} and not b.city_itself


def test_own_items_of_reads_the_gather_note():
    assert cp.own_items_of({cp.CITY_ITSELF_NOTE: ["CN-3501: Q1 Q2", "CN-3502:"]}) == {
        "CN-3501": ("Q1", "Q2"), "CN-3502": ()}
    assert cp.own_items_of({}) == {}
