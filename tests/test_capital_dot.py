"""The capital's coordinate (`capitalCoord`, field 44) and its dot on the map (`capitalDot`, field 45).

Requested 2026-10-19 by Jens Nordmark (@nordmarj): the dot is drawn inside Anki over the map already
rendered, so the coordinate must be mapped to the map's pixels by the render's own framing - and the real
coordinate lives in regions.tsv, "since its unchanging".
"""

import csv
import io
import re
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from src import capitalcoord, capitaldot, capitalpick, notedata
from wif_map import render
from src.codes import parse_one
from src.deck import write_manifest
from wif_deck.package import DEFAULT_DECK_ID
from wif_deck.region import CAPITAL_MAP, FLAG_XLINK, MODEL_ID, SOURCES, _ANSWER_PLACE, _PLACE_ANSWER, build_model
from src.notes import FIELD_NAMES, build_note, guid_for
from wif_map.render import DEFAULT_SPEC, card_layout, image_fraction
from src import datasets

NOTES = datasets.resolve("assets/notes/regions.tsv")


# --- the schema ------------------------------------------------------------------------------------

def test_the_two_fields_are_appended_last_in_order():
    assert FIELD_NAMES[42] == "ccTld"
    assert FIELD_NAMES[43:45] == ["capitalCoord", "capitalDot"]    # fields 44 and 45, counting from one
    assert FIELD_NAMES[45:49] == ["placeAudio", "capitalAudio",      # appended after them (tests/test_audio.py)
                                "placeEngAudio", "capitalEngAudio"]  # then the English names' (tests/test_audio_eng.py)
    assert len(set(FIELD_NAMES)) == len(FIELD_NAMES)
    assert [f["name"] for f in build_model().fields] == FIELD_NAMES
    assert MODEL_ID == 1734829105 and DEFAULT_DECK_ID == 1734829106 and guid_for("FIN") == 'cJg|2KJC1!'


def test_the_coordinate_is_editable_and_the_dot_generated():
    assert "capitalCoord" in notedata.EDITABLE_FIELDS and "capitalCoord" in notedata.ATTRIBUTABLE
    assert notedata.GROUP_OF["capitalCoord"] == "coordinates"
    assert "capitalDot" in notedata.GENERATED_FIELDS and "capitalDot" not in notedata.EDITABLE_FIELDS


def test_a_typed_dot_is_refused_and_a_typed_coordinate_read(tmp_path):
    path = tmp_path / "regions.tsv"
    path.write_text("code\tcapitalDot\nSWE\tx\n", encoding="utf-8")
    with pytest.raises(notedata.NoteDataError) as refused:
        notedata.load(path)
    assert "computed by the tool" in refused.value.problems[0].reason
    path.write_text("code\tcapitalEng\tcapitalCoord\t#why\nSWE\tStockholm\t59.329300, 18.068600\t"
                    "capitalCoord: from the table\n", encoding="utf-8")
    data = notedata.load(path)
    assert data.for_code("SWE")["capitalCoord"] == "59.329300, 18.068600"


# --- the coordinate cell ----------------------------------------------------------------------------

def test_the_cell_round_trips_and_refuses_another_shape():
    cell = capitalcoord.format_cell([(35.1595, 126.8526), (34.8118, 126.3922)])
    assert cell == "35.159500, 126.852600 / 34.811800, 126.392200"
    assert capitalcoord.parse(cell) == [(35.1595, 126.8526), (34.8118, 126.3922)]
    assert capitalcoord.parse("-") == [] and capitalcoord.parse("") == []
    for bad in ("59.3293, 18.0686", "59.329300,18.068600", "91.000000, 0.000000", "1.000000, 181.000000",
                "59.329300, 18.068600 /"):
        with pytest.raises(ValueError):
            capitalcoord.parse(bad)


def _row(city, lat, lon, outcome="point", source="geonames", cite="geonames:1"):
    return {"code": "X", "city": city, "lat": lat, "lon": lon, "source": source, "cite": cite,
            "outcome": outcome, "#why": ""}


def test_the_fill_writes_a_whole_capital_in_its_order_or_nothing():
    rows = {"Muan": _row("Muan", "34.990000", "126.480000"), "Gwangju": _row("Gwangju", "35.159500", "126.852600")}
    fill = capitalcoord.plan("KR-46", "Gwangju / Muan", rows, "2026-10-19")
    assert fill.verdict == capitalcoord.FILL
    assert fill.value == "35.159500, 126.852600 / 34.990000, 126.480000"
    assert "rule R1 of 2026-10-19" in fill.why and "geonames:1" in fill.why and ";;" not in fill.why
    # Impersonal: a `#why` naming a person is a person's ruling, which no reading may correct.
    assert not capitalpick.PERSON.search(fill.why)
    assert capitalcoord.plan("KR-46", "Gwangju / Muan / Suncheon", rows, "d").verdict == capitalcoord.PARTIAL
    rows["Muan"] = _row("Muan", "34.990000", "126.480000", outcome="question")
    assert capitalcoord.plan("KR-46", "Gwangju / Muan", rows, "d").verdict == capitalcoord.PARTIAL
    assert capitalcoord.plan("ATA", "-", {}, "d").value == "-"
    assert capitalcoord.plan("ATA", "", {}, "d").verdict == capitalcoord.NO_CAPITAL_ENG


# --- the dot's markup -------------------------------------------------------------------------------

def test_the_markup_carries_the_real_point_and_reads_back():
    dots = [capitaldot.Dot('Saint "A" & B', 59.3293, 18.0686, "geonames", "geonames:1", "main", 0.41274, 0.55019),
            capitaldot.Dot("Muan", -34.99, -126.48, "overture", "", "detail", 0.9, 0.1)]
    value = capitaldot.field_value(dots)
    assert value.startswith('<span class="capdot" data-lat="59.329300" data-lon="18.068600" '
                            'data-city="Saint &quot;A&quot; &amp; B" style="left:41.27%;top:55.02%"></span>')
    back = capitaldot.parse(value)
    assert [d["city"] for d in back] == ['Saint "A" & B', "Muan"]
    assert back[1] == {"city": "Muan", "lat": -34.99, "lon": -126.48, "x": 90.0, "y": 10.0}
    assert capitaldot.field_value([]) == "" and capitaldot.parse("") == []
    with pytest.raises(ValueError):
        capitaldot.parse(value + "<b>")


# --- the transform, on fixtures ---------------------------------------------------------------------

def _canvases(with_detail=True):
    layout = card_layout(1000, 768, with_detail, True, DEFAULT_SPEC)
    crs = render.laea(10.0, 50.0)
    out = {"main": {"crs": crs, "extent": [-500e3, -384e3, 500e3, 384e3], "mpp": 1000.0},
           "detail": None, "locator": {"crs": crs, "extent": [-6e6, -6e6, 6e6, 6e6], "reach": [10, 50, 1]},
           "layout": layout}
    if with_detail:
        out["detail"] = {"crs": crs, "extent": [-50e3, -50e3, 50e3, 50e3], "mpp": 100e3 / 350, "reach": [10, 50, 1]}
    return out


def test_a_point_goes_on_the_finest_panel_that_holds_it():
    canvases = _canvases()
    # The projection's origin: the middle of the detail panel, which is finer than the map.
    panel, x, y = capitaldot.place(10.0, 50.0, canvases)
    rect = canvases["layout"]["detail"]
    assert panel == "detail"
    assert x == pytest.approx(rect[0] + rect[2] / 2) and y == pytest.approx(1 - (rect[1] + rect[3] / 2))
    # 200 km east: off the detail panel, on the main map; never the locator.
    panel, x, y = capitaldot.place(12.8, 50.0, canvases)
    assert panel == "main" and 0.5 * canvases["layout"]["main"][2] < x < canvases["layout"]["main"][2]
    assert capitaldot.place(40.0, 50.0, canvases) is None
    assert capitaldot.place(-170.0, -50.0, canvases) is None         # the far side of the globe
    assert capitaldot.place(10.0, 50.0, _canvases(with_detail=False))[0] == "main"
    assert image_fraction(float("inf"), 0.0, [0, 0, 1, 1], [0, 0, 1, 1]) is None


HIGHLIGHT = tuple(int(DEFAULT_SPEC.highlight_fill[i:i + 2], 16) for i in (1, 3, 5)) + (255,)
EEZ = datasets.path("boundaries/World_EEZ_v12_20231025_LR.zip")
# A real card the engine draws with a main map and a detail panel (one of `tests/engine_today.json`'s).
TRANSFORM_CARD = "KE-03"


def _pixel(image, x, y):
    return tuple(int(v) for v in image[int(y * image.shape[0]), int(x * image.shape[1])])


def test_the_transform_is_the_one_that_drew_the_png(tmp_path):
    """The canvases the engine reports place a point on the pixel it drew there, on the main map and on the
    detail panel: a point deep inside the region is highlighted, and no point clear of the region is.

    The engine draws only from the prepared store, so this renders a real card; it skips where the boundary
    data or a built store is missing, or the store is stale for the card's country."""
    if not (EEZ.exists() and datasets.path("boundaries").exists()):
        pytest.skip("no boundary data")
    import shapely
    from shapely.ops import polylabel

    from src import engine, lakesurvey, prepared, workers

    cfg = lakesurvey._config(EEZ)
    if not (prepared.store_dir(cfg) / "world.pkl").exists():
        pytest.skip("no prepared store (uv run python -m src.prepared --build)")
    store = workers.store_for(cfg)
    rc = parse_one(TRANSFORM_CARD, store.alpha2_to_alpha3())
    plan = prepared.plan(store, cfg, [rc.country])
    if plan.world_stale or plan.sea_stale or plan.countries[rc.country].stale:
        pytest.skip(f"the prepared store is stale for {rc.country}")
    eng = engine.Engine(cfg)
    png = tmp_path / "card.png"
    seen = {}
    render.CANVAS_OBSERVER = seen.update
    try:
        stats = eng.render(rc, png)
    finally:
        render.CANVAS_OBSERVER = None
    canvases = stats[workers.CANVASES_KEY]
    assert canvases == seen                                     # what the observer is told, returned
    assert Image.open(png).size == (canvases["layout"]["width"], canvases["layout"]["height"])
    assert canvases["detail"] is not None and stats["has_detail"]
    image = np.asarray(Image.open(png).convert("RGBA"))
    region = engine.Card(eng, rc).card["geometry"]
    # The point farthest from the largest part's edges: under no edge stroke, ring or panel frame.
    inner = polylabel(max(shapely.get_parts(region), key=lambda p: p.area), 1e-4)
    for panel in ("main", "detail"):
        canvas = canvases[panel]
        x, y = capitaldot.project(inner.x, inner.y, canvas["crs"])
        at = image_fraction(x, y, canvas["extent"], canvases["layout"][panel])
        assert at is not None and _pixel(image, *at) == HIGHLIGHT, panel
        # Clear of the region by four pixels or more: never the region's fill.
        mpp = (canvas["extent"][2] - canvas["extent"][0]) / (canvases["layout"][panel][2] * image.shape[1])
        drawn = shapely.make_valid(prepared.project_geoms([prepared.heal(region)[0]], canvas["crs"])[0])
        near = drawn.buffer(4 * mpp)
        x0, y0, x1, y1 = canvas["extent"]
        clear = [(px, py) for px in np.linspace(x0, x1, 25)[1:-1] for py in np.linspace(y0, y1, 25)[1:-1]
                 if not near.contains(shapely.Point(px, py))]
        assert len(clear) > 100, panel
        for px, py in clear:
            at = image_fraction(px, py, canvas["extent"], canvases["layout"][panel])
            assert _pixel(image, *at) != HIGHLIGHT, (panel, px, py)


# --- the canvases, kept under the map's key -----------------------------------------------------------

def test_a_changed_render_key_recomputes_rather_than_reuses(tmp_path):
    store = capitaldot.CanvasStore(tmp_path)
    old = capitaldot.render_key(DEFAULT_SPEC.fingerprint(), "geom", "data")
    store.put("SWE-m.png", old, _canvases())
    store.flush()
    store = capitaldot.CanvasStore(tmp_path)
    assert store.get("SWE-m.png", old) == _canvases()
    # A projection constant moves the render fingerprint, so the key, so the canvases are not reused.
    moved = replace(DEFAULT_SPEC, pad_fraction=DEFAULT_SPEC.pad_fraction + 0.01)
    new = capitaldot.render_key(moved.fingerprint(), "geom", "data")
    assert new != old and store.get("SWE-m.png", new) is None
    assert store.get("SWE-m.png", capitaldot.render_key(DEFAULT_SPEC.fingerprint(), "geom", "other")) is None


def test_the_build_records_canvases_only_where_the_key_moved(tmp_path, monkeypatch):
    from src import cli

    code = parse_one("SWE")
    store = capitaldot.CanvasStore(tmp_path)
    store.put("SWE-m.png", "old-key", {"stale": True})

    class Cache:
        dir = tmp_path
    cache = Cache()
    calls = []

    def fake_record(cfg, codes, jobs):
        calls.append([c.value for c in codes])
        return {c.value: {"fresh": True} for c in codes}, {}

    monkeypatch.setattr(capitaldot, "record", fake_record)
    stores = {id(cache): store}
    got = cli._canvases_of(None, [code], lambda c: cache, {"SWE": "SWE-m.png"}, lambda c: "old-key", stores, 1)
    assert got == {"SWE": {"stale": True}} and calls == []
    got = cli._canvases_of(None, [code], lambda c: cache, {"SWE": "SWE-m.png"}, lambda c: "new-key", stores, 1)
    assert got == {"SWE": {"fresh": True}} and calls == [["SWE"]]
    assert store.get("SWE-m.png", "new-key") == {"fresh": True} and store.get("SWE-m.png", "old-key") is None


# --- the dots of a note -----------------------------------------------------------------------------

def test_dots_pair_points_with_cities_and_say_why_one_has_none():
    canvases = _canvases()
    dots, misses = capitaldot.dots_for("Alpha / Beta", "50.000000, 10.000000 / 50.000000, 40.000000", canvases,
                                       {"Alpha": _row("Alpha", "50.000000", "10.000000", cite="gn:7")})
    assert [d.city for d in dots] == ["Alpha"] and dots[0].source == "geonames" and dots[0].cite == "gn:7"
    assert [(m.city, m.reason) for m in misses] == [("Beta", capitaldot.OUTSIDE)]
    # A person's point, not R1's: its source is the cell.
    dots, _ = capitaldot.dots_for("Alpha", "50.100000, 10.000000", canvases,
                                  {"Alpha": _row("Alpha", "50.000000", "10.000000")})
    assert dots[0].source == capitaldot.NOTES_SOURCE
    assert capitaldot.dots_for("Alpha / Beta", "50.000000, 10.000000", canvases)[1][0].reason == capitaldot.MISMATCH
    assert capitaldot.dots_for("Alpha", "50.000000, 10.000000", None)[1][0].reason == capitaldot.NO_CANVAS
    assert capitaldot.dots_for("-", "", canvases) == ([], [])


def _record(code="SWE"):
    from src.boundaries import RegionRecord
    from shapely.geometry import Point

    return RegionRecord(code=parse_one(code), name_en="Sweden", name_native="Sverige", category="country",
                        admin="", continent="Europe", geometry=Point(0, 0), sources=["Natural Earth"])


def test_attach_fills_the_field_and_the_manifest_only_where_there_is_a_dot(tmp_path):
    note = build_note(_record(), map_basename="SWE-m.png",
                      entered={"capitalEng": "Stockholm", "capitalCoord": "50.000000, 10.000000"})
    assert note.fields["capitalCoord"] == "50.000000, 10.000000" and note.fields["capitalDot"] == ""
    dots, _ = capitaldot.dots_for(note.fields["capitalEng"], note.fields["capitalCoord"], _canvases())
    capitaldot.attach(note, dots, "SWE-m.png", "k1")
    assert capitaldot.parse(note.fields["capitalDot"])[0]["city"] == "Stockholm"
    plain = build_note(_record("NOR"), map_basename="NOR-m.png")
    capitaldot.attach(plain, [], "NOR-m.png", "k2")
    path = write_manifest([note, plain], tmp_path / "manifest.json", "World in Flashcards::Regions", "fp")
    import json

    entries = {n["code"]: n for n in json.loads(path.read_text(encoding="utf-8"))["notes"]}
    dot = entries["SWE"]["capital_dots"][0]
    assert dot["lat"] == 50.0 and dot["lon"] == 10.0 and dot["panel"] == "detail"
    assert dot["map"] == "SWE-m.png" and dot["render_key"] == "k1" and set(dot) >= {"x", "y", "source", "cite"}
    assert "capital_dots" not in entries["NOR"] and "capitalDot" not in entries["NOR"]["fields"]


# --- the templates ----------------------------------------------------------------------------------

def _anki(template: str, fields: dict) -> str:
    """Anki's substitution, as far as these templates use it: sections, inverted sections, fields."""
    def section(match):
        name, body, inverted = match["name"], match["body"], match["kind"] == "^"
        return body if bool(fields.get(name)) != inverted else ""
    pattern = re.compile(r"\{\{(?P<kind>[#^])(?P<name>\w+)\}\}(?P<body>.*?)\{\{/(?P=name)\}\}", re.S)
    while pattern.search(template):
        template = pattern.sub(section, template)
    return re.sub(r"\{\{(\w+)\}\}", lambda m: fields.get(m[1], ""), template)


def _no_fold(afmt: str) -> str:
    """A back less its "More" fold (2026-11-15), which shows the map where no dot is drawn, and the native-line
    script that follows every back (2026-11-20)."""
    from wif_deck.region import NATIVE_SAME_SCRIPT

    afmt = afmt.removesuffix(NATIVE_SAME_SCRIPT)
    return re.sub(r'\n<details class="more">.*?</details>', "", afmt, flags=re.S)


def test_only_the_two_capital_backs_show_the_dot_and_no_question_changes():
    templates = build_model().templates
    names = [t["name"] for t in templates]
    assert names[5:] == ["map -> place", "capital -> place", "place -> capital", "place -> flag",
                         "place -> map", "flag4 -> place", "flag5 -> place", "domain -> place", "place -> domain",
                         "place -> currency", "calling code -> place", "place -> calling code"]
    for ord_, template in enumerate(templates):
        assert "capitalDot" not in template["qfmt"]            # no card fires on it: the count is unchanged
        assert ("capitalDot" in template["afmt"]) is (ord_ in (6, 7)), template["name"]
    assert _no_fold(templates[5]["afmt"]) == _ANSWER_PLACE + "\n" + FLAG_XLINK + SOURCES
    # The capital's recording comes with the front on this back (tests/test_audio.py).
    assert _no_fold(templates[6]["afmt"]) == _ANSWER_PLACE + CAPITAL_MAP + SOURCES
    assert _no_fold(templates[7]["afmt"]).endswith(CAPITAL_MAP + SOURCES)


def test_an_empty_dot_field_renders_the_back_exactly_as_before():
    templates = build_model().templates
    fields = {"capitalEng": "Stockholm", "placeEng": "Sweden", "map": '<img src="SWE-m.png">', "FrontSide": "Q"}
    for ord_ in (6, 7):
        back = _no_fold(templates[ord_]["afmt"])
        before = back.replace(CAPITAL_MAP, "")
        assert _anki(back, fields) == _anki(before, fields)
        dotted = _anki(back, {**fields, "capitalDot": '<span class="capdot"></span>'})
        assert dotted.rstrip().endswith('<div class="capmap"><img src="SWE-m.png"><span class="capdot"></span></div>')


# --- the committed file -----------------------------------------------------------------------------

def _committed():
    with io.open(NOTES, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        return list(reader)


def test_every_committed_coordinate_has_the_shape_and_pairs_with_its_capital():
    problems = []
    for row in _committed():
        cell = (row.get("capitalCoord") or "").strip()
        if not cell:
            continue
        capital = (row.get("capitalEng") or "").strip()
        try:
            points = capitalcoord.parse(cell)
        except ValueError as exc:
            problems.append(f"{row['code']}: {exc}")
            continue
        if (cell == "-") != (capital == "-"):
            problems.append(f"{row['code']}: capitalCoord {cell!r} against capitalEng {capital!r}")
        elif points and len(points) != len(capitalpick.cities_of(capital)):
            problems.append(f"{row['code']}: {len(points)} point(s) for {capital!r}")
    assert not problems, problems[:20]
