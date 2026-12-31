"""A big country's second-level maps in parts (`src/mapparts.py`; ruled 2026-12-26 by Jens Nordmark (@nordmarj))."""

from types import SimpleNamespace

import pytest
import shapely

from src import mapparts, prepared, secondlevel
from src.codes import Level, RegionCode
from src.sharedmaps import Frame

L2 = secondlevel.LEVEL_NAME
HEAD = "region\tcountry\tpart\tframe\n"


def unit(code, country, parent):
    return secondlevel.Unit(code, country, "ovt", 2, code, parent, "province", (0.0, 0.0))


UNITS = {u.code: u for u in (unit("AA-01", "AAA", "AA-N"), unit("AA-02", "AAA", "AA-N"), unit("AA-03", "AAA", "AA-S"),
                             unit("BB-01", "BBB", "BB-X"))}
ROWS = {"AA-N": ("AAA", "north", "main"), "AA-CAP": ("AAA", "north", "main"), "AA-S": ("AAA", "south", "main")}


@pytest.fixture
def listed(monkeypatch):
    monkeypatch.setattr(secondlevel, "units", lambda: UNITS)
    monkeypatch.setattr(mapparts, "rows", lambda: ROWS)
    monkeypatch.setattr(mapparts, "tier_rows", dict)


class Store:
    """Squares for first-level cards, as `BoundaryStore` gives them."""

    SQUARES = {"AA-N": shapely.box(0, 0, 10, 10), "AA-CAP": shapely.box(10, 0, 12, 10), "AA-S": shapely.box(0, -10, 10, 0)}

    def record(self, rc):
        return SimpleNamespace(geometry=self.SQUARES[rc.value])

    def drawn_geometry(self, rc, geometry):
        return geometry


def test_the_table_is_read_strictly():
    assert mapparts.parse(HEAD + "AA-N\tAAA\tfar north\twhole\n") == {"AA-N": ("AAA", "far north", "whole")}
    for bad in ("AA-N\tAAA\t\tmain\n", "AA-N\tAA\tnorth\tmain\n", "AA-N\tAAA\tNorth\tmain\n",
                "AA-N\tAAA\tnorth\tmain\nAA-N\tAAA\tsouth\tmain\n", "AA-N\tAAA\tnorth\tall\n",
                "AA-N\tAAA\tnorth\tmain\nAA-S\tAAA\tnorth\twhole\n"):
        with pytest.raises(mapparts.PartsTableError):
            mapparts.parse(HEAD + bad)
    with pytest.raises(mapparts.PartsTableError):
        mapparts.parse("region\tpart\nAA-N\tnorth\n")


def test_a_missing_table_leaves_every_card_on_its_country(tmp_path):
    assert mapparts.load(tmp_path / "second_level_parts.tsv") == {}


def test_a_listed_country_is_listed_whole():
    mapparts.check(ROWS, UNITS)
    with pytest.raises(mapparts.PartsTableError, match="no part for AA-S"):
        mapparts.check({"AA-N": ("AAA", "north", "main")}, UNITS)
    with pytest.raises(mapparts.PartsTableError, match="no second-level card lies in 'capital'"):
        mapparts.check({**ROWS, "AA-CAP": ("AAA", "capital", "main")}, UNITS)
    with pytest.raises(mapparts.PartsTableError, match="CCC has no second level"):
        mapparts.check({"CC-A": ("CCC", "north", "main")}, UNITS)


def test_a_part_holds_its_first_level_cards_with_no_unit_too(listed):
    store = Store()
    north = mapparts.ground(store, "AA-01")
    assert north.bounds == (0, 0, 12, 10)                       # the capital, which holds no unit, widens it
    assert mapparts.ground(store, "AA-02") is north             # one ground per part
    assert mapparts.ground(store, "AA-03").bounds == (0, -10, 10, 0)
    assert mapparts.ground(store, "BB-01") is None and mapparts.component(store, "BB-01") is None
    assert mapparts.ground(store, "AA-N") is None               # a first-level card is never in a part


def test_a_whole_part_is_one_piece_the_renderer_frames_entire(listed, monkeypatch):
    far = Store()
    far.SQUARES = {**Store.SQUARES, "AA-CAP": shapely.box(40, 0, 41, 1)}
    assert len(shapely.get_parts(mapparts.ground(far, "AA-01"))) == 2
    monkeypatch.setattr(mapparts, "rows", lambda: {r: (*v[:2], "whole") for r, v in ROWS.items()})
    whole = Store()
    whole.SQUARES = far.SQUARES
    hull = mapparts.ground(whole, "AA-01")
    assert hull.geom_type == "Polygon" and hull.bounds == (0, 0, 41, 10)


def test_the_key_moves_with_the_ground_and_never_a_base(listed):
    store, moved = Store(), Store()
    moved.SQUARES = {**Store.SQUARES, "AA-CAP": shapely.box(10, 0, 13, 10)}
    assert mapparts.component(store, "AA-01") == mapparts.component(store, "AA-02")
    assert mapparts.component(store, "AA-01") != mapparts.component(moved, "AA-01")
    assert mapparts.component(store, "AA-03") == mapparts.component(moved, "AA-03")
    assert "map_part" in prepared.MAP_PARTS and "map_part" in prepared.OVERLAY_ONLY_PARTS


def test_a_stored_part_that_moves_rebuilds_its_entry_and_moves_no_digest():
    cfg = SimpleNamespace(fingerprint=lambda: "f")
    plain = prepared.supply_key(cfg, "c", "w", {"AA-01": [("base", "b")]})
    one = prepared.supply_key(cfg, "c", "w", {"AA-01": [("base", "b"), ("map_part", {"ground": "1"})]})
    two = prepared.supply_key(cfg, "c", "w", {"AA-01": [("base", "b"), ("map_part", {"ground": "2"})]})
    assert plain["digest"] == one["digest"] == two["digest"]    # every other map of the country keeps its key
    assert "frames" not in plain and one["frames"] != two["frames"]


def test_the_tap_cards_base_is_the_whole_country_and_comes_first(listed):
    frames = [Frame("AAA", 1, "n", ("AA-01", "AA-02"), "AA-01", "ln", L2), Frame("AAA", 2, "s", ("AA-03", "AA-04"),
              "AA-03", "ls", L2), Frame("BBB", 1, "b", ("BB-01", "BB-02"), "BB-01", "lb", L2)]
    asked = []

    def signatures(host):
        asked.append(host)
        return {"frame": "whole", "locator": "lw"}

    out, whole = mapparts.with_country_bases(frames, frozenset({"AA-01"}), signatures)
    assert asked == ["AA-02"]                                   # never a card whose layer is its own
    assert whole == {("AAA", L2): Frame("AAA", 1, "whole", (), "AA-02", "lw", L2)}
    assert [(f.name, f.members) for f in out] == [
        ("AAA-l2-b1.svg", ()), ("AAA-l2-b2.svg", ("AA-01", "AA-02")), ("AAA-l2-b3.svg", ("AA-03", "AA-04")),
        ("BBB-l2-b1.svg", ("BB-01", "BB-02"))]
    assert mapparts.country_base("AA-03") == "AAA-l2-b1.svg" and mapparts.country_base("BB-01") is None


def test_no_country_in_parts_changes_nothing(monkeypatch):
    monkeypatch.setattr(secondlevel, "units", lambda: UNITS)
    monkeypatch.setattr(mapparts, "rows", dict)
    frames = [Frame("AAA", 1, "n", ("AA-01", "AA-02"), "AA-01", "ln", L2)]
    assert mapparts.with_country_bases(frames, frozenset(), None) == (frames, {})


def test_an_other_area_card_asks_on_its_part(monkeypatch, listed):
    """A card no second-level unit names keeps its part's frame, lakes and lines on its tap map."""
    from src import engine

    seen = []
    monkeypatch.setattr(engine._engine.Card, "decide", lambda self, *a, **k: seen.append(self.card["frame"]) or {})
    card = object.__new__(engine.Card)
    card.card = {"frame": "country", "part_frame": "part", "added_lakes": ["the part's"], "disputed": False}
    card.tag_regions, card.on_country, card.iso3 = True, False, "AAA"
    card.rc = RegionCode(value="AA-JOINED", level=Level.ADM1, country="AAA")
    card.overlays = card.border_lines = None
    card.decide()
    assert seen == ["part"] and card.card["added_lakes"] == ["the part's"] and card.card["disputed"] is False


@pytest.mark.parametrize("tagged, on_country, framed", [(False, False, "part"), (True, False, "country"),
                                                        (False, True, "country")])
def test_a_card_map_takes_the_part_and_a_question_map_the_country(monkeypatch, listed, tagged, on_country, framed):
    from src import engine

    seen = []
    monkeypatch.setattr(engine._engine.Card, "decide", lambda self, *a, **k: seen.append(self.card["frame"]) or {})
    card = object.__new__(engine.Card)
    card.card = {"frame": "country", "part_frame": "part"}
    card.tag_regions, card.on_country, card.iso3 = tagged, on_country, "AAA"
    card.rc = RegionCode(value="AA-01", level=Level.ADM1, country="AAA")
    card.card["added_lakes"] = ["the part's"]
    lists = object.__new__(engine.Lists)  # the engine's own list object, so a wrong name for it fails here
    lists.added_lakes = {"the country's": {"_cards": {"AAA-l2"}}, "the part's": {"_cards": {"AAA-01"}}}
    card.eng = object.__new__(engine.Engine)
    card.eng.lists = lists
    # The country's map draws the disputed lines though the card's own reaches none, and the other way about.
    lists.disputed_cards = {"AAA-l2": {}}
    card.card["disputed"], card.overlays, card.border_lines = False, None, None
    card.disputed_entry = {"lines": {"dashed": "line"}, "overlays": {}}
    card.decide()
    assert seen == [framed] and card.card["frame"] == "country"
    assert card.card["added_lakes"] == (["the country's"] if tagged else ["the part's"])
    assert (card.overlays, card.border_lines) == (([], {"dashed": "line"}) if tagged else (None, None))
    if tagged:
        lists.disputed_cards = {"AA-01": {}}
        card.decide()
        assert card.card["disputed"] is False and card.border_lines is None


def test_a_card_shows_what_its_own_map_or_its_country_s_tap_map_draws():
    card = lambda value, country: RegionCode(value=value, level=Level.ADM1, country=country)
    nanchang = card("CN-3601", "CHN")
    assert not mapparts.shows(nanchang, {})
    assert mapparts.shows(nanchang, {"CN-3601": {}}) and mapparts.shows(nanchang, {"CHN-l2": {}})
    # Neither a first-level card of the country nor another country's card asks on that map.
    assert not mapparts.shows(card("CN-JX", "CHN"), {"CHN-l2": {}})
    assert not mapparts.shows(card("IT-AG", "ITA"), {"CHN-l2": {}})


def test_the_country_map_s_key_holds_its_border_lines_only_where_it_draws_them(monkeypatch):
    from src import boundaries, datastamp

    tables = {"disputed_areas": {}, "disputed_units": {},
              "disputed_cards": {"AAA-l2": {"code": "AAA-l2", "overlays": "", "lines": "dashed 9 px (main)"}}}
    monkeypatch.setattr(boundaries, "_disputed_tables", lambda cfg: tables)
    monkeypatch.setattr(datastamp, "layer_digest", lambda data_dir, name: "layer")
    cfg = SimpleNamespace(data_dir=".")
    before = mapparts.country_lines(cfg, "AAA")
    assert before and mapparts.country_lines(cfg, "BBB") is None
    tables["disputed_cards"]["AAA-l2"]["lines"] = "dashed 11 px (main)"
    assert mapparts.country_lines(cfg, "AAA") != before


def test_the_listed_countries():
    parts = {}
    for country, part, frame in mapparts.rows().values():
        parts.setdefault(country, {})[part] = frame
    assert {c: sorted(p) for c, p in parts.items()} == {
        "CHN": ["central", "east", "north", "northeast", "south", "southwest", "west"],
        "ITA": ["centre", "islands", "northeast", "northwest", "south"],
        "GBR": ["northern ireland", "scotland", "wales"],       # 2026-12-29; England has no second-level unit
        "MAR": ["centre", "far south", "north", "south"],
        "PER": ["centre", "east", "north", "south"],
        "PHL": ["mindanao", "northern luzon", "southern luzon", "visayas"]}
    assert [(c, p) for c, ps in sorted(parts.items()) for p, frame in sorted(ps.items()) if frame == "whole"] == [
        ("ITA", "islands"), ("PHL", "mindanao")]
    assert mapparts.part_of(RegionCode(value="CN-4403", level=Level.ADM1, country="CHN")) == ("CHN", "south")


def test_the_tap_map_has_a_lake_listing_of_its_own(monkeypatch, tmp_path):
    """A part's map is closer than its country's and draws more lakes; the tap card's map keeps the country's."""
    from src import boundaries

    assert mapparts.country_stem("CHN") == "CHN-l2"
    assert mapparts.country_stems() == {"CHN-l2": "CHN", "GBR-l2": "GBR", "ITA-l2": "ITA", "MAR-l2": "MAR",
                                        "PER-l2": "PER", "PHL-l2": "PHL"}
    (tmp_path / boundaries.ADDED_LAKES_FILE).write_text(
        "lake\tpoints\tcards\treason\tevidence\n" "Big\t1 2\tCHN-l2 CN-1301\tr\te\n" "Small\t3 4\tCN-1301\tr\te\n",
        encoding="utf-8")
    cfg = SimpleNamespace(notes_file=str(tmp_path / "regions.tsv"))
    assert mapparts.country_lakes(cfg, "CHN") == {"Big": "1 2"}
    assert mapparts.country_lakes(cfg, "ITA") == {}


def test_the_lakes_only_the_tap_map_draws_are_in_the_supply_key(listed, monkeypatch):
    """The supply entry stores the lakes listed for the whole country's tap map beside its cards' own, so its key holds
    their polygons: a lake listed for the tap map alone would else stay as it was when the dataset moves it."""
    from src import datastamp

    drawn = {"AAA-l2": "one"}
    monkeypatch.setattr(datastamp, "added_lakes_component", lambda store, stem: drawn[stem])

    def key(stems):
        store = SimpleNamespace(added_lakes_for=lambda stem: tuple(s for s in stems if s == stem))
        part = prepared._tap_lakes_component(store, mapparts.country_stem("AAA"))
        parts = {"AA-01": [("base", "b"), *([("tap_lakes", part)] if part else [])]}
        return part, prepared.supply_key(SimpleNamespace(fingerprint=lambda: "f"), "c", "w", parts)["digest"]

    assert key([])[0] is None
    was = key(["AAA-l2"])
    drawn["AAA-l2"] = "two"
    assert "one" == was[0] and key(["AAA-l2"])[1] != was[1]
