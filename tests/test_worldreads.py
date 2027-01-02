"""What a map reads of the world layer, and what moving a country's outline does to it (`src/worldreads.py`).

A map must be drawn again when anything it read moved, and only then. So each test here draws from a small layer of four
countries through the renderer's own readers, moves one of them, and asks the record: first that a country on the canvas is
missed by no read, then that one off it moves nothing, and that whatever is no listed read is one of the whole layer."""

from __future__ import annotations

import copy

import numpy as np
import pytest
from shapely.geometry import box
from types import SimpleNamespace
from wif_map import store

from src import worldreads as W

LABELS = ["AAA", "BBB", "CCC", "DDD"]
LAEA = "+proj=laea +lat_0={} +lon_0={} +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"


def _shapes() -> dict:
    return {"AAA": box(0, 0, 2, 2), "BBB": box(2, 0, 4, 2), "CCC": box(9, 0, 11, 2), "DDD": box(60, 0, 62, 2)}


def _layer(shapes: dict) -> store.Layer:
    return store.build_layer("countries", list(shapes), list(shapes.values()), None, [0, 1])


def _write(root, shapes: dict, crossings: dict | None = None) -> None:
    layer = _layer(shapes)
    for kind, entry in (("world", store.World({}, layer, list(shapes), None, None, {})),
                        ("sea", store.Sea({}, None, [], store.Crossings(crossings or {}), {}))):
        path = store.entry_path(root, kind)
        path.parent.mkdir(parents=True, exist_ok=True)
        store.save(entry, path, {"key": {}, **{"content": W.entry_content(entry), "content_version": W.CONTENT_VERSION}})


def _view(half_km: float = 400.0, lon: float = 2.0, lat: float = 1.0) -> store.View:
    half = half_km * 1000.0
    return store.View("main", LAEA.format(lat, lon), (-half, -half, half, half), 2 * half / 768)


def _draw(layer, view, drop=()) -> tuple:
    """`wif_map.engine.Card._layer_polys` as the generator's card runs it."""
    drop = np.asarray(drop, dtype=np.int64)
    with W.dropping(layer, drop):
        parts = layer.levels[1]
        idx = store.cull(parts, *view.reach)
        if len(drop):
            idx = idx[~np.isin(parts.part_row[idx], drop)]
        polys, kept, _ = store.project_parts(parts, idx, view)
        return polys, parts.part_row[kept]


@pytest.fixture
def world(tmp_path, monkeypatch):
    """``(book, draw, move)``: a book over a store of the four countries, a map drawn into it and a country moved."""
    from src import prepared

    monkeypatch.setattr(prepared, "_CONTENTS", {})
    shapes, crossings, turn = _shapes(), {}, [0]

    def root():
        return tmp_path / str(turn[0])

    _write(root(), shapes, crossings)

    def book():
        return W.Book(tmp_path / "media", lambda: W.Now(root()))

    def draw(do, name="m.svg", narrow="n", inputs="day one"):
        layer = W.Guarded(_layer(shapes))
        with W.recording() as ledger:
            do(layer)
        b = book()
        b.put(name, inputs, narrow, ledger.as_stats())
        b.flush()
        return ledger.as_stats()["reads"]

    def move(**changed):
        shapes.update({k: v for k, v in changed.items() if k in shapes})
        crossings.update(changed.get("crossings", {}))
        turn[0] += 1
        _write(root(), shapes, crossings)
        return book()

    return SimpleNamespace(book=book, draw=draw, move=move, shapes=shapes)


def _fresh(book, name="m.svg", narrow="n") -> bool:
    return book.key(name, "day two", lambda: narrow) == "day one"


# --- a canvas's reads ------------------------------------------------------------------------------------------------

def test_a_country_on_the_canvas_that_moves_makes_the_map_stale_and_one_off_it_does_not(world):
    reads = world.draw(lambda layer: _draw(layer, _view()))
    assert [r[0] for r in reads] == ["view"]
    assert _fresh(world.move(DDD=box(60, 0, 62, 3)))                # far outside
    assert _fresh(world.move(CCC=box(9, 0, 11, 2.5)))               # 700 km off a canvas 400 km each way
    assert not _fresh(world.move(BBB=box(2, 0, 4, 2.1)))


def test_a_country_in_the_reach_but_off_the_canvas_moves_nothing(world):
    """A canvas's reach is a circle round its corners; what lies in the circle and off the canvas is not on the map."""
    view = _view(half_km=650.0)
    parts = _layer(_shapes()).levels[1]
    assert 2 in parts.part_row[store.cull(parts, *view.reach)]      # CCC is in reach
    layer = _layer(_shapes())
    assert 2 not in _draw(W.Guarded(layer), view)[1]
    world.draw(lambda layer: _draw(layer, view))
    assert _fresh(world.move(CCC=box(9, 0, 11, 2.5)))
    assert not _fresh(world.move(CCC=box(7, 0, 11, 2.5)))           # and now it is on the canvas


def test_a_country_that_comes_onto_or_leaves_the_canvas_makes_it_stale(world):
    world.draw(lambda layer: _draw(layer, _view()))
    assert not _fresh(world.move(DDD=box(3, 3, 4, 4)))
    world.shapes.update(_shapes())
    world.move()
    world.draw(lambda layer: _draw(layer, _view()))
    assert not _fresh(world.move(BBB=box(30, 0, 32, 2)))


def test_a_row_the_entry_leaves_out_moves_nothing(world):
    """A card's own country is drawn from its entry, which the narrow key holds."""
    world.draw(lambda layer: _draw(layer, _view(), drop=[1]))
    assert _fresh(world.move(BBB=box(2, 0, 4, 1.5)))
    assert not _fresh(world.move(AAA=box(0, 0, 2, 1.5)))


def test_all_but_a_few_rows_left_out_names_the_few(world):
    reads = world.draw(lambda layer: _draw(layer, _view(), drop=[0, 2, 3]))
    assert reads[0][5:7] == [["BBB"], True]
    assert _fresh(world.move(AAA=box(0, 0, 2, 1.5)))
    assert not _fresh(world.move(BBB=box(2, 0, 4, 1.5)))


def test_a_cull_for_no_canvas_reads_its_whole_reach(world):
    def near(layer):
        parts = layer.levels[1]
        idx = store.cull(parts, 2.0, 1.0, 900.0)
        store.gather(parts, idx)
        assert set(parts.part_row[idx]) == {0, 1, 2}

    reads = world.draw(near)
    assert [r[0] for r in reads] == ["parts"]
    assert _fresh(world.move(DDD=box(60, 0, 62, 3)))
    assert not _fresh(world.move(CCC=box(9, 0, 11, 2.5)))


def test_what_is_drawn_is_what_it_is_without_the_record():
    plain, view = _layer(_shapes()), _view()
    with W.recording():
        polys, rows = _draw(W.Guarded(plain), view)
    want, want_rows = _draw(plain, view)
    assert list(rows) == list(want_rows) and all(a.equals_exact(b, 0) for a, b in zip(polys, want))


# --- a row's own values ----------------------------------------------------------------------------------------------

def test_a_rows_values_are_reads_of_that_row(world):
    reads = world.draw(lambda layer: (layer.healed[1], layer.area_m2[1]))
    assert reads == [["row", "area_m2", ["BBB"]], ["row", "healed", ["BBB"]]]
    assert _fresh(world.move(AAA=box(0, 0, 2, 1.5)))
    assert not _fresh(world.move(BBB=box(2, 0, 4, 1.5)))


def test_a_rows_lake_crossings_are_reads_of_that_row(world):
    def cross(_layer):
        sea = W.guard_sea(store.Sea({}, None, [], store.Crossings({}), {}), LABELS)
        assert sea.world_crossings.rows.get(1) is None

    world.draw(cross)
    assert _fresh(world.move(crossings={0: [(3, 1.0, None, None)]}))
    assert not _fresh(world.move(crossings={1: [(3, 1.0, None, None)]}))


# --- whatever is none of them ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("use", [
    lambda layer: layer.levels[1].coords,
    lambda layer: layer.levels[1].part_row == 1,
    lambda layer: layer.levels[1].part_row[np.array([0])],
    lambda layer: np.asarray(layer.levels[1].part_row),
    lambda layer: len(layer.levels[1].part_row),
    lambda layer: layer.levels[1].parts,
    lambda layer: store.gather(layer.levels[1], np.array([0])),
    lambda layer: store.project_parts(layer.levels[1], np.array([0]), _view()),
    lambda layer: store.polar(layer.levels[1])[np.array([0])],
    lambda layer: layer.vertices(1),
    lambda layer: layer.nbytes,
    lambda layer: list(layer.area_m2),
    lambda layer: layer.area_m2.sum(),
    lambda layer: layer.healed[np.array([0, 1])],
    lambda layer: layer.area_m2[-1],
    lambda layer: np.asarray(layer.area_m2),
    lambda layer: len(layer.healed),
])
def test_any_other_use_reads_the_whole_layer(world, use):
    assert [r[0] for r in world.draw(use)] == ["whole"]
    assert not _fresh(world.move(DDD=box(60, 0, 62, 3)))


def test_a_part_off_the_canvas_used_after_its_projection_reads_the_whole_layer(world):
    def use(layer):
        _draw(layer, _view(half_km=650.0))
        store.gather(layer.levels[1], np.array([2]))

    assert ["view", "whole"] == [r[0] for r in world.draw(use)]


def test_a_cull_that_no_projection_follows_reads_the_whole_layer(world):
    def use(layer):
        with W.dropping(layer, np.array([0])):
            store.cull(layer.levels[1], *_view().reach)

    assert [r[0] for r in world.draw(use)] == ["whole"]


def test_a_part_the_renderer_keeps_and_the_record_would_leave_out_reads_the_whole_layer(world, monkeypatch):
    monkeypatch.setattr(W, "on_view", lambda parts, idx, *canvas: idx[:0])
    assert "whole" in [r[0] for r in world.draw(lambda layer: _draw(layer, _view()))]


def test_a_hook_reads_the_whole_layer_unless_what_it_reads_is_written_down():
    with W.recording() as ledger:
        with W.excused():
            W.whole("a hook")
        assert not ledger.reads
        W.whole("a hook")
    assert ledger.as_stats()["reads"] == [["whole", "a hook"]]
    W.whole("no map is drawn")


def test_two_maps_are_never_recorded_as_one():
    with W.recording():
        with pytest.raises(RuntimeError):
            with W.recording():
                pass


# --- the book --------------------------------------------------------------------------------------------------------

def test_a_dropped_read_is_what_the_check_would_miss(world):
    """The record proves something only if it can fail: without the read of the country that moved, the map is kept."""
    world.draw(lambda layer: (_draw(layer, _view()), layer.area_m2[0]))
    book = world.move(BBB=box(2, 0, 4, 2.1))
    whole = copy.deepcopy(book.maps["m.svg"])
    assert not _fresh(book)
    entry = book.maps["m.svg"]
    at = [i for i, r in enumerate(entry["reads"]) if r[0] == "view"]
    for i in reversed(at):
        del entry["reads"][i], entry["answers"][i]
    entry["near"] = {}
    assert _fresh(book)
    book.maps["m.svg"] = whole
    assert not _fresh(book)


def test_a_map_with_no_record_and_one_whose_narrow_key_moved_are_drawn(world):
    assert world.book().key("m.svg", "today", lambda: pytest.fail("no record: nothing to compare")) == "today"
    world.draw(lambda layer: _draw(layer, _view()))
    assert not _fresh(world.book(), narrow="other")


def test_an_unmoved_map_asks_for_no_narrow_key(world):
    world.draw(lambda layer: _draw(layer, _view()))
    book = world.book()
    assert not book.asks("m.svg", "day one") and book.asks("m.svg", "day two")
    assert book.key("m.svg", "day one", lambda: pytest.fail("nothing moved")) == "day one"


def test_a_kept_map_is_compared_with_the_latest_layer_and_keeps_its_key(world):
    """The key it was drawn under stays, whatever the day; its answers go on being what they were when it was drawn."""
    world.draw(lambda layer: _draw(layer, _view()))
    book = world.move(DDD=box(60, 0, 62, 3))
    assert book.key("m.svg", "day two", lambda: "n") == "day one"
    book.flush()
    later = world.move(DDD=box(60, 0, 62, 4))
    assert later.maps["m.svg"]["inputs"] == "day two"
    assert later.key("m.svg", "day three", lambda: "n") == "day one"
    later.flush()
    assert world.move(AAA=box(0, 0, 2, 1.9)).key("m.svg", "day four", lambda: "n") == "day four"


def test_a_record_of_another_form_is_no_record(world, monkeypatch):
    world.draw(lambda layer: _draw(layer, _view()))
    monkeypatch.setattr(W, "READS_VERSION", W.READS_VERSION + 1)
    assert not world.book().maps


# --- the digests -----------------------------------------------------------------------------------------------------

def test_an_entry_built_again_from_the_same_data_has_the_same_contents():
    a, b = _layer(_shapes()), _layer(_shapes())
    b.seconds = {"heal": 99.0}
    assert W.content(a) == W.content(b)
    assert W.content(a) != W.content(_layer({**_shapes(), "DDD": box(60, 0, 62, 2.0001)}))
    assert W.content(a) != W.content(_layer(dict(reversed(_shapes().items()))))


def test_a_value_of_an_unknown_kind_is_refused():
    with pytest.raises(TypeError):
        W.content({"a": object()})


@pytest.mark.parametrize("a, b", [(1, 1.0), (1, True), ("1", 1), ([1, 2], (1, 2)), (None, "None"), ([], {}),
                                  (np.array([1], dtype=np.int32), np.array([1], dtype=np.int64)),
                                  ([1, [2]], [[1], 2])])
def test_values_that_differ_have_different_contents(a, b):
    assert W.content(a) != W.content(b)


def test_a_cull_that_is_drawn_nowhere_is_a_read_of_the_parts_it_leaves(world):
    layer = W.Guarded(_layer(world.shapes))
    with W.recording() as ledger, W.dropping(layer, np.array([1]), canvas=False):
        idx = W.cull(layer.levels[0], 1.0, 1.0, 50.0)
    assert len(idx) and [r[0] for r in ledger.as_stats()["reads"]] == ["parts"]
    assert ledger.as_stats()["reads"][0][5] == [layer.labels[1]]
    with W.recording() as ledger, W.dropping(layer, np.array([1])):
        W.cull(layer.levels[0], 1.0, 1.0, 50.0)                     # a canvas's cull never projected is not understood
    assert [r[0] for r in ledger.as_stats()["reads"]] == ["whole"]


# --- one run's keys --------------------------------------------------------------------------------------------------

def _code(value: str):
    from src.codes import Level, RegionCode

    return RegionCode(value=value, level=Level.COUNTRY, country=value)


def test_a_run_builds_entries_only_for_what_moved_and_once(world):
    world.draw(lambda layer: _draw(layer, _view()))
    built = []
    keys = W.Keys(world.move(DDD=box(60, 0, 62, 3)), None, lambda code, base: f"n{'-base' if base else ''}",
                  lambda codes: built.append(sorted(c.value for c in codes)))
    a = _code("AAA")
    assert keys.key("m.svg", "day one", lambda: pytest.fail("nothing moved"), [a]) == "day one" and not built
    assert keys.key("new.svg", "day two", lambda: pytest.fail("no record"), [a]) == "day two" and not built
    assert keys.key("m.svg", "day two", lambda: keys.narrow(a), [a]) == "day one" and built == [["AAA"]]
    assert keys.narrow(a) == "n" and keys.narrow(a, base=True) == "n-base" and built == [["AAA"]]
    keys.ready([a, _code("BBB")])
    assert built == [["AAA"], ["BBB"]]


def test_the_reads_leave_a_maps_stats_for_the_book(world):
    with W.recording() as ledger:
        _draw(W.Guarded(_layer(world.shapes)), _view())
    keys = W.Keys(world.book(), None, None, None, recording=True)
    stats = {"width_px": 1, W.READS_KEY: ledger.as_stats()}
    assert keys.unrecorded("m.svg")
    keys.put("m.svg", "day one", "n", stats)
    assert stats == {"width_px": 1} and not keys.unrecorded("m.svg") and _fresh(keys.book)
    keys.put("other.svg", "k", "n", {"width_px": 1})                # a map whose render recorded nothing has no record
    keys.put("other.svg", "k", "n", None)
    assert "other.svg" not in keys.book.maps
    assert not W.Keys(keys.book, None, None, None).unrecorded("other.svg")


def test_a_tap_map_is_keyed_on_its_base_as_everything_stands():
    """A base may be kept under an earlier day's key; its tiles reach deeper than it, and must not be kept with it."""
    from src import cli

    keys = W.Keys(None, None, None, None)
    keys.bases["A-b1.svg"] = ("today", lambda: "narrow", [])
    state = {"bases": {"A-b1.svg": {"key": "day one", "base": "AA-1"}, "B-b1.svg": {"key": "b", "base": "BB-1"}}, "x": 1}
    for narrow, want in ((False, "today"), (True, "narrow")):
        got = cli._bases_keyed(state, keys, narrow)
        assert got["bases"] == {"A-b1.svg": {"key": want, "base": "AA-1"}, "B-b1.svg": {"key": "b", "base": "BB-1"}}
    assert state["bases"]["A-b1.svg"]["key"] == "day one"


# --- a tap map's ground ----------------------------------------------------------------------------------------------

def test_a_tap_maps_ground_is_asked_again_of_the_countries_that_moved_alone(tmp_path, monkeypatch):
    from src import prepared, sharedmaps

    monkeypatch.setattr(prepared, "_CONTENTS", {})
    shapes = _shapes()
    _write(tmp_path, shapes)
    asked = []

    class Today(W.Now):
        def outline(self, source, code):
            asked.append(code)
            return shapes[code]

    def now():
        made = Today(tmp_path)
        made._tables = {"rows": {k: W.outline_digest(g) for k, g in shapes.items()}, "cards": {}}
        made.at = {"world": made.world, **{s: W.digest(t) for s, t in made._tables.items()}}
        return made

    half = 400_000.0
    canvas = [LAEA.format(1.0, 2.0), [-half, -half, half, half], 768.0, 768.0]
    with W.recording() as ledger:
        W.note_ground("rows", canvas, {k: sharedmaps.on_canvas(canvas, g, "rows") for k, g in shapes.items()})
    assert set(next(iter(ledger.ground.values()))) == {"AAA", "BBB"}            # the two on the canvas
    book = W.Book(tmp_path / "media", now)
    book.put("q", "day one", "n", ledger.as_stats())
    book.flush()

    def key_after(**moved):
        shapes.update(moved)
        asked.clear()
        book = W.Book(tmp_path / "media", now)
        return book.key("q", "day two", lambda: "n")

    assert key_after(DDD=box(60, 0, 62, 3)) == "day one" and asked == ["DDD"]
    assert key_after(AAA=box(0, 0, 2, 1.9)) == "day two" and set(asked) == {"AAA", "DDD"}
    assert key_after(AAA=_shapes()["AAA"]) == "day one"
    assert key_after(CCC=box(3, 0, 11, 2)) == "day two"                          # it came onto the canvas


# --- the reads of maps drawn before any were kept ---------------------------------------------------------------------

def test_an_unrecorded_maps_reads_are_kept_only_where_it_is_drawn_as_it_is_cached(world, tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace

    from src import cli

    cached = tmp_path / "build" / "media"
    cached.mkdir(parents=True)
    a, b, old = _code("AAA"), _code("BBB"), _code("CCC")
    for name in ("AAA-m.svg", "BBB-m.svg", "CCC-m.svg"):
        (cached / name).write_text(f"{name} as cached", encoding="utf-8")

    def render(jobs, workers):
        stats = {}
        for job in jobs:
            out = W.Path(job.out_path)
            assert out.parent != cached                               # the cache is never drawn into
            out.write_text(f"{out.name} as cached" if job.code == "AAA" else "another picture", encoding="utf-8")
            with W.recording() as ledger:
                _draw(W.Guarded(_layer(world.shapes)), _view())
            stats[job.code] = {W.READS_KEY: ledger.as_stats()}
        return stats

    monkeypatch.setattr(cli, "_render_all", render)
    monkeypatch.setattr(cli, "RECORD_AT_ONCE", 1)
    keys = W.Keys(world.book(), None, lambda code, base: "n", lambda codes: None, recording=True)
    names = {c.value: f"{c.value}-m.svg" for c in (a, b, old)}
    cache = SimpleNamespace(path=lambda name: cached / name)
    # CCC was kept under an earlier day's key: it is not what today's inputs draw, and is left without a record.
    cli._record_map_reads(SimpleNamespace(build_dir=cached), SimpleNamespace(jobs=1), [a, b, old], keys, lambda c: cache,
                          names, {c: "today" for c in names}, {"AAA": "today", "BBB": "today", "CCC": "day one"})
    assert set(keys.book.maps) == {"AAA-m.svg"} and "BBB" in capsys.readouterr().out
    assert sorted(p.name for p in cached.iterdir() if p.suffix == ".svg") == sorted(names.values())
    assert (cached / "BBB-m.svg").read_text(encoding="utf-8") == "BBB-m.svg as cached"
