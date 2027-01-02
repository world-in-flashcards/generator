"""The prepared-store engine's contract (`src/prepared.py`, `src/engine.py`; ruled 2026-11-02 by Jens Nordmark
(@nordmarj)).

What it must keep from the earlier renderer: each card's canvases and `FrameInfo` as `render_region` recorded them
(`tests/engine_today.json`, and for the 34 cards it drew until 2026-11-02, `tests/engine_port_today.json`). What its
key must do: each `DatasetStamp`
component in exactly one place - a store entry or the map's own key - and an entry rebuilt only when its own key
moves; a wrapped panel's components in its panel entry, a defunct card's entries its own. And no card builds a
`BoundaryStore` to be drawn.

The render tests read the real store (`build/store/`, `uv run python -m src.prepared --build`) and skip where it, or
the boundary data, is absent or stale for the card's country.
"""

from __future__ import annotations

import dis
import json
import os
import re
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from shapely.geometry import box

from src import datastamp, prepared
from src.codes import Level, RegionCode
from src import datasets

TODAY = json.loads((Path(__file__).parent / "engine_today.json").read_text(encoding="utf-8"))
EEZ = datasets.path("boundaries/World_EEZ_v12_20231025_LR.zip")


# --- the key ------------------------------------------------------------------------------------------------

def _appended_names(function) -> set[str]:
    """The names a function appends as ``out.append(("name", value))``, read from the code the run has loaded: the
    string constant loaded straight after ``.append``.

    Never from the source file. `inspect.getsource` reads the file from the disk again and cuts it at the line
    numbers of the code in memory, so a file edited while a run is under way gives another function's lines: the
    names then came back three short, in a run of a test that passes alone."""
    names, previous = set(), None
    for ins in dis.get_instructions(function):
        if (previous is not None and previous.opname == "LOAD_ATTR" and previous.argval == "append"
                and ins.opname == "LOAD_CONST"):
            # A pair whose two halves are both constants is folded into one constant tuple.
            head = ins.argval[0] if isinstance(ins.argval, tuple) and ins.argval else ins.argval
            if isinstance(head, str):
                names.add(head)
        previous = ins
    return names


def _stamp_part_names() -> set[str]:
    # The stamp's own parts, and the ones `prepared.plan` adds beside them (`own_card_parts`: the locator floor and
    # the sea-at-least-land guard, whose lists live in `prepared` and `workers`).
    return _appended_names(datastamp.DatasetStamp.parts) | _appended_names(prepared.own_card_parts)


STAMPED = '''def parts(flag):
    out = []
    out.append(("base", 1))
    if flag:
        out.append(("lakes", {"algorithm": 2}))
    out.append(("fixed", "both halves constant"))
    return out
'''


def test_the_part_names_are_the_loaded_codes_whatever_happens_to_its_file(tmp_path):
    # A module is imported, then its file gains lines above the function, as an edit during a run does.
    import importlib.util
    import inspect

    path = tmp_path / "stamped.py"
    path.write_text("def other():\n    return 0\n\n\n" + STAMPED, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("stamped_for_this_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert _appended_names(module.parts) == {"base", "lakes", "fixed"}
    assert '("lakes"' in inspect.getsource(module.parts)

    path.write_text("# one more line\n" * 6 + "def other():\n    return 0\n\n\n" + STAMPED, encoding="utf-8")
    assert '("lakes"' not in inspect.getsource(module.parts)      # the file's lines are no longer this function's
    assert _appended_names(module.parts) == {"base", "lakes", "fixed"}


def test_every_stamp_component_has_one_place():
    names = _stamp_part_names()
    assert "base" in names and "panel_water" in names
    places = [prepared.STAGE1_PARTS, prepared.SUPPLY_PARTS, prepared.MAP_PARTS]
    for name in names:
        assert sum(name in p for p in places) == 1, name
    assert set().union(*places) == names


def test_the_stamps_key_moves_with_each_of_its_parts_and_their_order():
    def key(parts):
        return datastamp.DatasetStamp.key(SimpleNamespace(parts=lambda code: parts), None)

    parts = [("base", "b"), ("level0", "l"), ("panel_water", "p")]
    assert key(parts) == key(list(parts))
    for i in range(len(parts)):
        moved = [*parts[:i], (parts[i][0], parts[i][1] + "!"), *parts[i + 1:]]
        assert key(moved) != key(parts), parts[i][0]
    assert key([parts[0], parts[2], parts[1]]) != key(parts)
    # A component only a listed card carries moves that card's key and leaves an unlisted one's as it was.
    assert key(parts[:2]) != key(parts)
    assert key([("base", "b")]) == "b"


def _plan(card_parts: dict, digests: dict | None = None) -> prepared.Plan:
    d = {"world": "w", "sea": "s", "country": "c", "supply": "u", "disputed": "x", **(digests or {})}
    disputed = {"digest": d["disputed"]} if any("disputed" in dict(v) for v in card_parts.values()) else None
    cp = prepared.CountryPlan("AAA", [], {"digest": d["country"]}, {"digest": d["supply"]}, disputed, [])
    return prepared.Plan(Path("."), {"digest": d["world"]}, {"digest": d["sea"]}, False, False, {"AAA": cp},
                         card_parts)


CODE = RegionCode(value="AA-1", level=Level.ADM1, country="AAA")


def test_a_maps_key_moves_with_its_store_and_its_own_parts_only():
    from src import engine

    parts = [("base", "b"), ("held_ground", "h"), ("panel_zoom", "z")]
    key = prepared.map_key(_plan({CODE.value: parts}), CODE)
    # The components a store entry holds reach the map through the entry's digest, never directly.
    assert prepared.map_key(_plan({CODE.value: [("base", "B"), ("held_ground", "H"), ("panel_zoom", "z")]}),
                            CODE) == key
    for digest in ("world", "sea", "country", "supply"):
        assert prepared.map_key(_plan({CODE.value: parts}, {digest: "moved"}), CODE) != key
    # What the engine reads outside the store keys the map itself.
    assert prepared.map_key(_plan({CODE.value: [*parts[:2], ("panel_zoom", "Z")]}), CODE) != key
    assert prepared.map_key(_plan({CODE.value: [*parts, ("frame_span", "f")]}), CODE) != key
    # A listed disputed card carries its country's disputed entry; no other card does.
    listed = [*parts, ("disputed", "d")]
    assert prepared.map_key(_plan({CODE.value: listed}), CODE) != key
    assert prepared.map_key(_plan({CODE.value: listed}, {"disputed": "y"}), CODE) != \
        prepared.map_key(_plan({CODE.value: listed}), CODE)
    assert prepared.map_key(_plan({CODE.value: parts}, {"disputed": "y"}), CODE) == key
    assert engine.ENGINE_ALGORITHM_VERSION >= 1


def _narrow_plan(tmp_path, monkeypatch, outlines="o", rest="r", contents=None, **parts) -> prepared.Plan:
    """A plan whose entries' keys hold the world component ``outlines``, and the contents its entries were built with."""
    def keyed(**values):
        return {"parts": values, "digest": prepared._digest(values)}

    world = keyed(world=outlines, spec=parts.get("spec", "s"))
    country = keyed(world=outlines, geometry=parts.get("geometry", "g"))
    supply = keyed(world=outlines, country_entry=country["digest"], cards=parts.get("supply", "u"))
    disputed = keyed(country_entry=country["digest"])
    panel = keyed(entries={"country": country["digest"], "supply": supply["digest"]}, card=parts.get("panel", "p"))
    held = {"world": {"countries": outlines, "lakes": "l"}, "sea": {"zones": "z", "world_crossings": outlines},
            "country": {"own": "a"}, "supply": {"cards": {"AA-1": "mine", "AA-2": "its"}}, "disputed": {"lines": "d"},
            "panel": {"rows": "q"}}
    for (kind, name), value in (contents or {}).items():
        held[kind] = {**held[kind], name: value}
    monkeypatch.setattr(prepared, "contents", lambda root, kind, name=None: held[kind])
    cp = prepared.CountryPlan("AAA", [], country, supply, disputed, [], panels={"AA-1": panel})
    return prepared.Plan(tmp_path, world, keyed(world_entry=world["digest"], world=outlines), False, False, {"AAA": cp},
                         {"AA-1": [("disputed", "d"), ("frame_span", parts.get("span", "f"))]}, rest=rest)


def test_a_narrow_key_moves_with_everything_but_the_countries_outlines(tmp_path, monkeypatch):
    def key(**changed):
        return prepared.narrow_key(_narrow_plan(tmp_path, monkeypatch, **changed), CODE)

    def full(**changed):
        return prepared.map_key(_narrow_plan(tmp_path, monkeypatch, **changed), CODE)

    plain = key()
    assert full(outlines="moved") != full() and key(outlines="moved") == plain
    for changed in ({"rest": "moved"}, {"spec": "moved"}, {"geometry": "moved"}, {"supply": "moved"}, {"panel": "moved"},
                    {"span": "moved"}):
        assert key(**changed) != plain, changed
    # An outline that moved what one of the card's entries holds: the entry's own contents say so.
    for where in (("world", "lakes"), ("sea", "zones"), ("country", "own"), ("disputed", "lines"), ("panel", "rows")):
        assert key(contents={where: "moved"}) != plain, where
    # Of the supply entry, the card's own share.
    assert key(contents={("supply", "cards"): {"AA-1": "mine", "AA-2": "moved"}}) == plain
    assert key(contents={("supply", "cards"): {"AA-1": "moved", "AA-2": "its"}}) != plain
    with pytest.raises(ValueError):
        key(rest="")


def test_an_entrys_contents_are_read_once_and_written_beside_it(tmp_path):
    from src import worldreads

    path = prepared.entry_path(tmp_path, "country", "AAA")
    prepared.save({"own": [1, 2], "key": {"k": 1}, "seconds": 9.0}, path, {"key": "k"})
    found = prepared.contents(tmp_path, "country", "AAA")
    assert set(found) == {"own"}
    meta = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    assert meta["content"] == found and meta["key"] == "k" and meta["content_version"] == worldreads.CONTENT_VERSION
    # Saved anew within the same tick of the clock: the file's time is the one already read, its contents are not.
    beside = path.with_suffix(".json")
    time = beside.stat().st_mtime_ns
    prepared.save({"own": [1, 3]}, path, {"key": "k2"})
    os.utime(beside, ns=(time, time))
    assert prepared.contents(tmp_path, "country", "AAA") != found


def test_a_supply_entry_holds_its_cards_supply_parts_only():
    cfg = SimpleNamespace(fingerprint=lambda: "f")
    base = {"AA-1": [("base", "b"), ("added_lakes", "a"), ("frame_span", "s")]}
    key = prepared.supply_key(cfg, "c", "w", base)
    assert prepared.supply_key(cfg, "c", "w", {"AA-1": [("base", "B"), ("added_lakes", "a")]}) == key
    assert prepared.supply_key(cfg, "c", "w", {"AA-1": [("base", "b"), ("added_lakes", "A")]}) != key
    assert prepared.supply_key(cfg, "C", "w", base) != key                       # the country entry moved
    assert prepared.supply_key(SimpleNamespace(fingerprint=lambda: "g"), "c", "w", base) != key
    assert prepared.disputed_key(base, "c") is None
    listed = {"AA-1": [("disputed", "d")]}
    assert prepared.disputed_key(listed, "c") == prepared.disputed_key(listed, "c") is not None
    # The world layer or the card's own outline moved: the lines are computed on one, the areas clipped to the other.
    assert prepared.disputed_key(listed, "C") != prepared.disputed_key(listed, "c")


def test_a_claim_that_moves_a_frame_rebuilds_the_supply_entry_and_moves_that_cards_map_alone(tmp_path):
    cfg = SimpleNamespace(fingerprint=lambda: "f")
    old = {"AA-1": [("base", "b"), ("framing", "old")], "AA-2": [("base", "b")]}
    new = {"AA-1": [("base", "b"), ("framing", "new")], "AA-2": [("base", "b")]}
    path = tmp_path / "AAA.pkl"
    before, after = (prepared.supply_key(cfg, "c", "w", parts) for parts in (old, new))
    prepared.save({}, path, {"key": before})
    assert prepared.supply_is_current(path, before)
    assert not prepared.supply_is_current(path, after)            # the stored frame is the old claim's
    assert before["digest"] == after["digest"]                    # so the country's other maps stay as they are
    assert prepared.map_key(_plan(old), CODE) != prepared.map_key(_plan(new), CODE)
    # An entry from before the frames were recorded is built again; one that stores no such frame never is.
    prepared.save({}, path, {"key": {k: v for k, v in before.items() if k != "frames"}})
    assert not prepared.supply_is_current(path, before)
    plain = prepared.supply_key(cfg, "c", "w", {"AA-2": [("base", "b")]})
    prepared.save({}, path, {"key": plain})
    assert "frames" not in plain and prepared.supply_is_current(path, plain)


# --- an entry rebuilt only when its key moves -----------------------------------------------------------------

class _FakeStore:
    defunct: dict = {}

    def record(self, code):
        return SimpleNamespace(geometry=box(0, 0, 1, 1))

    def drawn_geometry(self, code, geometry):
        return geometry


def test_an_entry_is_rebuilt_only_when_its_key_moves(tmp_path, monkeypatch):
    state = {"world": "w1", "AAA": "a1", "BBB": "b1"}
    codes = {iso3: [RegionCode(value=iso3, level=Level.COUNTRY, country=iso3)] for iso3 in ("AAA", "BBB")}
    monkeypatch.setattr(prepared, "world_key", lambda store, cfg: prepared._keyed({"w": state["world"]}))
    monkeypatch.setattr(prepared, "sea_key", lambda store, cfg, w: prepared._keyed({"s": w}))
    monkeypatch.setattr(prepared, "card_codes", lambda store, iso3: codes[iso3])
    monkeypatch.setattr(prepared, "country_key",
                        lambda store, cfg, iso3, cs, g, source=None, kind="defunct": prepared._keyed({"c": state[iso3]}))
    monkeypatch.setattr(datastamp, "world_component", lambda store, cfg, outlines=True: "wc")
    stamp = SimpleNamespace(parts=lambda code: [("base", "b")])
    cfg = SimpleNamespace(fingerprint=lambda: "f")
    built = []

    def world_entries(cfg_, root, world, sea):
        for kind, key in (("world", world), ("sea", sea)):
            if key is not None:
                built.append(kind)
                prepared.save({}, prepared.entry_path(root, kind), {"key": key})

    def country_entries(cfg_, root, iso3, codes_, keys, stale, entry=None):
        for kind in stale:
            built.append(f"{kind} {iso3}")
            prepared.save({}, prepared.entry_path(Path(root), kind, iso3), {"key": keys[kind]})
        return {}

    monkeypatch.setattr(prepared, "_build_world_entries", world_entries)
    monkeypatch.setattr(prepared, "build_country_entries", country_entries)

    def run():
        built.clear()
        prepared.ensure(_FakeStore(), cfg, ["AAA", "BBB"], stamp=stamp, jobs=1, log=lambda *a: None, root=tmp_path)
        return sorted(built)

    assert run() == ["country AAA", "country BBB", "sea", "supply AAA", "supply BBB", "world"]
    assert run() == []                                              # nothing moved, nothing built
    state["AAA"] = "a2"
    assert run() == ["country AAA", "supply AAA"]                   # the supply is keyed on its country entry
    state["world"] = "w2"
    assert run() == ["sea", "world"]                                # the countries' keys did not move


# --- the cards against today's -----------------------------------------------------------------------------

@pytest.fixture(scope="module")
def run():
    """The real config, store and plan, where the data and a built store are there."""
    if not (EEZ.exists() and datasets.path("boundaries").exists()):
        pytest.skip("no boundary data")
    from src import lakesurvey, workers

    cfg = lakesurvey._config(EEZ)
    if not (prepared.store_dir(cfg) / "world.pkl").exists():
        pytest.skip("no prepared store (uv run python -m src.prepared --build)")
    store = workers.store_for(cfg)
    alpha2 = store.alpha2_to_alpha3()
    from src.codes import parse_one

    codes = {c: parse_one(c, alpha2) for c in TODAY}
    plan = prepared.plan(store, cfg, sorted({c.country for c in codes.values()}))
    from src import engine

    return SimpleNamespace(cfg=cfg, codes=codes, plan=plan, eng=engine.Engine(cfg), store=store)


def _close(a, b):
    if isinstance(a, dict):
        assert set(a) == set(b)
        for k in a:
            _close(a[k], b[k])
    elif isinstance(a, (list, tuple)):
        assert len(a) == len(b)
        for x, y in zip(a, b):
            _close(x, y)
    elif isinstance(a, float) or isinstance(b, float):
        assert a == pytest.approx(b, rel=1e-9, abs=1e-6)
    else:
        assert a == b


@pytest.mark.parametrize("code", sorted(TODAY))
def test_a_cards_canvases_and_frame_are_todays(code, run, tmp_path, monkeypatch):
    from src import workers

    rc = run.codes[code]
    if run.plan.world_stale or run.plan.sea_stale or run.plan.countries[rc.country].stale:
        pytest.skip(f"the prepared store is stale for {rc.country}")
    # A card the engine does not wrap never builds a BoundaryStore.
    monkeypatch.setattr(workers, "store_for", lambda cfg: (_ for _ in ()).throw(AssertionError("store built")))
    stats = run.eng.render(rc, tmp_path / f"{code}-m.png")
    assert (tmp_path / f"{code}-m.png").exists()
    want = _with_frame_ring(run, code, dict(TODAY[code]))
    _close(*_as_recorded(json.loads(json.dumps(stats)), want))


def _with_frame_ring(run, code: str, want: dict) -> dict:
    """The recording of a card `frame_ring_cards.tsv` lists: it draws its ring in place of a detail frame smaller than
    the ring (ruled 2026-11-20 by Jens Nordmark (@nordmarj)), so it has the marker the recording did not."""
    from src import overlaycards

    ring_row = overlaycards.load(overlaycards.table_path(run.eng.cfg, overlaycards.FRAME_RING)).get(code)
    if ring_row is not None and ring_row["why"] == "small":
        assert want["has_marker"] is False
        want["has_marker"] = True
    return want


def _as_recorded(stats: dict, want: dict) -> tuple[dict, dict]:
    """The stats less what came after the recording: `sharedmaps.signatures`' keys, and the locator of a card framed on
    its country, centred on that frame since 2026-11-11 (`engine.Card.frame_locator`, ENGINE_ALGORITHM_VERSION 5) -
    checked here to be centred on the main map's own centre instead."""
    import re

    stats, want = dict(stats), json.loads(json.dumps(want))
    stats.pop("frame", None)
    if stats.pop("locator", None) is not None:
        def centre(crs):
            return [float(re.search(rf"\+{k}=(\S+)", crs).group(1)) for k in ("lat_0", "lon_0")]

        main, loc = stats["canvases"]["main"]["crs"], stats["canvases"]["locator"]["crs"]
        assert centre(loc) == pytest.approx(centre(main), abs=1e-6)
        stats["canvases"] = {k: v for k, v in stats["canvases"].items() if k != "locator"}
        want["canvases"] = {k: v for k, v in want["canvases"].items() if k != "locator"}
    return stats, want


PORT_TODAY = json.loads((Path(__file__).parent / "engine_port_today.json").read_text(encoding="utf-8"))
# A few of the 34, each kind: a panel_water.tsv card, Overture panel_zoom.tsv cards (an atoll, a frame point, a
# city-state), and the one defunct card whose canvases were recorded.
PORTED = ["MW-LK", "MH-UJA", "MH-KIL", "VAT", "AGO.5_1"]
FRAME_FIELDS = ("width", "height", "area_share", "parts_total", "parts_framed", "canvas_km", "has_inset",
                "has_detail", "has_marker", "uses_eez")


def _ported(run, code):
    from src.codes import parse_one

    store = run.store
    rc = parse_one(code, store.alpha2_to_alpha3())
    plan = prepared.plan(store, run.cfg, [rc.country])
    if plan.world_stale or plan.sea_stale or plan.countries[plan.entry_of(rc)].stale \
            or plan.countries[rc.country].stale:
        pytest.skip(f"the prepared store is stale for {code}")
    return rc


@pytest.mark.parametrize("code", PORTED)
def test_a_ported_cards_canvases_and_frame_are_todays(code, run, tmp_path, monkeypatch):
    """The 34 cards `render_region` drew until 2026-11-02 (31 detail panels and the 3 defunct cards) are the engine's,
    drawn from their panel or defunct entries without a `BoundaryStore`, on the canvases they had."""
    from src import engine

    rc = _ported(run, code)
    want = PORT_TODAY[code]
    if want.get("canvases") is None:
        pytest.skip(f"no canvases recorded for {code}")

    def today(self):
        raise AssertionError("a BoundaryStore built for a render")

    monkeypatch.setattr(engine.Engine, "today", today)
    from wif_map import render

    drawn, part_rings = [], render.part_rings
    monkeypatch.setattr(render, "part_rings", lambda *a, **k: drawn.append(part_rings(*a, **k)) or drawn[-1])
    eng = engine.Engine(run.cfg)
    assert eng.wrapped(code) is (code not in eng.lists.defunct)
    stats, want = _as_recorded(json.loads(json.dumps(eng.render(rc, tmp_path / f"{code}-m.png"))), want)
    _close(stats["canvases"], want["canvases"])
    if not want["has_marker"]:                # some were recorded with their ring
        want = _with_frame_ring(run, code, want)
    # A card `part_ring_cards.tsv` lists draws its parts' rings in place of a ring of its own over
    # `render.PART_RING_MAX_PX`, so it has not the marker the recording did, and is ringed all the same.
    if code in eng.lists.part_ring_cards and want["has_marker"] and not stats["has_marker"]:
        rings = drawn[-1]
        assert len(rings) > 1 and all(radius <= render.PART_RING_MAX_PX for _, radius in rings)
        want["has_marker"] = False
    for k in FRAME_FIELDS:
        assert stats[k] == pytest.approx(want[k]), k


def test_the_wrapped_cards_are_the_listed_panels_only(run):
    eng = run.eng
    water = sorted(eng.lists.panel_water)
    overture = sorted(c for c, row in eng.lists.panel_zoom.items() if row.get("context") == "overture")
    assert water and overture and eng.lists.defunct
    assert all(eng.wrapped(c) for c in water + overture)
    assert not any(eng.wrapped(c) for c in [*TODAY, *eng.lists.defunct])


def test_a_render_without_the_zones_is_refused(tmp_path):
    from src import workers

    config = SimpleNamespace(eez_path=None, eez_borders=False)
    job = workers.RenderJob(code="MWI.10_1", level=1, country="MWI", out_path=str(tmp_path / "x.png"), config=config)
    with pytest.raises(RuntimeError, match="--eez"):
        workers.render_one(job)
    assert not (tmp_path / "x.png").exists()


# --- the panel and defunct entries in the key ------------------------------------------------------------

def _panel_plan(panels: dict, card_parts: dict, defunct: dict | None = None, extra: dict | None = None):
    cp = prepared.CountryPlan("AAA", [], {"digest": "c"}, {"digest": "u"}, None, [], panels=panels)
    countries = {"AAA": cp, **(extra or {})}
    return prepared.Plan(Path("."), {"digest": "w"}, {"digest": "s"}, False, False, countries, card_parts,
                         defunct or {})


def test_a_wrapped_cards_panel_parts_reach_its_map_through_its_panel_entry():
    parts = [("base", "b"), ("panel_zoom", "z"), ("panel_water", "p"), ("frame_span", "f")]
    unwrapped = prepared.map_key(_panel_plan({}, {CODE.value: parts}), CODE)
    wrapped = prepared.map_key(_panel_plan({CODE.value: {"digest": "P"}}, {CODE.value: parts}), CODE)
    assert wrapped != unwrapped
    # Wrapped: the panel rows move the map only through the panel entry's digest.
    moved = [("base", "b"), ("panel_zoom", "Z"), ("panel_water", "P2"), ("frame_span", "f")]
    assert prepared.map_key(_panel_plan({CODE.value: {"digest": "P"}}, {CODE.value: moved}), CODE) == wrapped
    assert prepared.map_key(_panel_plan({CODE.value: {"digest": "P2"}}, {CODE.value: parts}), CODE) != wrapped
    # ... and the components no entry holds still key the map directly.
    other = [*parts[:3], ("frame_span", "F")]
    assert prepared.map_key(_panel_plan({CODE.value: {"digest": "P"}}, {CODE.value: other}), CODE) != wrapped
    # Unwrapped: the rows key the map directly.
    assert prepared.map_key(_panel_plan({}, {CODE.value: moved}), CODE) != unwrapped
    # A sibling's key is not moved by a wrapped card's panel entry.
    sib = RegionCode(value="AA-2", level=Level.ADM1, country="AAA")
    both = {CODE.value: parts, sib.value: [("base", "b")]}
    assert prepared.map_key(_panel_plan({CODE.value: {"digest": "P"}}, both), sib) == \
        prepared.map_key(_panel_plan({CODE.value: {"digest": "Q"}}, both), sib)


def test_a_panel_entry_is_keyed_on_its_entries_its_rows_and_the_fingerprint():
    cfg = SimpleNamespace(fingerprint=lambda: "f")
    entries = {"country": "c", "supply": "u"}
    parts = [("base", "b"), ("panel_zoom", "z"), ("frame_span", "s")]
    key = prepared.panel_key(cfg, entries, parts)
    assert prepared.panel_key(cfg, entries, [("base", "B"), ("panel_zoom", "z")]) == key
    assert prepared.panel_key(cfg, entries, [("panel_zoom", "Z")]) != key
    assert prepared.panel_key(cfg, {**entries, "country": "C"}, parts) != key
    assert prepared.panel_key(SimpleNamespace(fingerprint=lambda: "g"), entries, parts) != key
    assert prepared.PANEL_PARTS <= prepared.MAP_PARTS


def test_a_defunct_card_is_drawn_from_entries_of_its_own():
    dead = RegionCode(value="AAA.9_1", level=Level.ADM1, country="AAA")

    def own(digest):
        return prepared.CountryPlan("AAA", [dead], {"digest": digest}, {"digest": "du"}, None, [], entry="AAA.9_1",
                                    source="gadm")

    parts = {CODE.value: [("base", "b")], dead.value: [("base", "b")]}
    plan = _panel_plan({}, parts, {dead.value: "AAA.9_1"}, {"AAA.9_1": own("dc")})
    assert plan.entry_of(dead) == "AAA.9_1" and plan.entry_of(CODE) == "AAA"
    assert plan.digests(dead)["country"] == "dc" and plan.digests(CODE)["country"] == "c"
    moved = _panel_plan({}, parts, {dead.value: "AAA.9_1"}, {"AAA.9_1": own("DC")})
    assert prepared.map_key(moved, dead) != prepared.map_key(plan, dead)
    assert prepared.map_key(moved, CODE) == prepared.map_key(plan, CODE)


def test_stored_rows_answer_a_box_as_the_reader_does_and_refuse_one_outside():
    rows = [("a", (0.0, 1.0, 0.0, 1.0), "lake/lake", box(0, 0, 1, 1)),
            ("b", (2.0, 3.0, 2.0, 3.0), "lake/lake", box(2, 2, 3, 3))]
    water = prepared.StoredBase("water", (0.0, 0.0, 4.0, 4.0), rows)
    got = water((0.5, 0.5, 1.5, 1.5))
    assert list(got["id"]) == ["a"] and list(got["kind"]) == ["lake/lake"]
    assert list(water((0.0, 0.0, 4.0, 4.0))["id"]) == ["a", "b"]
    coast = prepared.StoredBase("coast", (0.0, 0.0, 4.0, 4.0), rows)
    assert coast((2.5, 2.5, 2.6, 2.6)) == [rows[1][3]]
    with pytest.raises(LookupError, match="prepared store"):
        water((3.0, 3.0, 5.0, 5.0))


def test_a_panel_entry_covers_a_reach_inside_its_own_only():
    entry = {"reach": (10.0, 0.0, 1000.0)}
    assert prepared.panel_covers(entry, (10.0, 0.0, 100.0))
    assert not prepared.panel_covers(entry, (10.0, 0.0, 2000.0))
    assert not prepared.panel_covers(entry, (40.0, 0.0, 100.0))           # 3,300 km away


def test_a_healed_row_is_unhealed_back_within_180():
    """`prepared.unheal` undoes `heal`'s +360 on the western parts, so a lon/lat difference with an unhealed outline
    removes them (Peter I Island's overseas distance, 2026-11-02)."""
    west, east = box(-170.0, -80.0, -160.0, -70.0), box(160.0, -80.0, 170.0, -70.0)
    across = box(175.0, -85.0, 185.0, -80.0)                   # a healed row reaching past 180
    healed = prepared.shapely.MultiPolygon([box(190.0, -80.0, 200.0, -70.0), east, across])
    back = prepared.unheal(healed)
    want = prepared.shapely.union_all([west, east, box(175.0, -85.0, 180.0, -80.0), box(-180.0, -85.0, -175.0, -80.0)])
    assert back.bounds[2] <= 180.0 and back.symmetric_difference(want).area < 1e-9
    assert prepared.unheal(east) is east


def test_the_engines_shelves_are_todays(run):
    """What `choose_frame` subtracts from Antarctica's outline is today's shelf geometry exactly."""
    from src import workers

    today = workers.store_for(run.cfg).ice_shelves()
    assert run.eng.shelves_geometry().symmetric_difference(today).area < 1e-9


# --- make_valid on many holes (2026-11-03) ------------------------------------------------------------------

def _holed(n: int, extra=()):
    """A 100 x 100 square with ``n`` small square holes on a grid, and the rings in ``extra`` as more holes."""
    from shapely.geometry import Polygon

    holes = [box(2 + 6 * (i % 15), 2 + 6 * (i // 15), 4 + 6 * (i % 15), 4 + 6 * (i // 15)).exterior for i in range(n)]
    return Polygon(box(0, 0, 100, 100).exterior, holes + [r.exterior if hasattr(r, "exterior") else r for r in extra])


@pytest.mark.parametrize("extra", [
    [box(95, 40, 105, 45)],                                        # a lake crossing the coast, as a projection leaves one
    [prepared.shapely.Polygon([(50, 92), (55, 97), (55, 92), (50, 97)]),   # a bow-tie hole
     box(60, 92, 66, 97), box(63, 93, 69, 98)],                     # two holes overlapping each other
])
def test_many_holes_are_made_valid_as_make_valid_does(extra):
    """`prepared.make_valid_within`'s targeted repair keeps make_valid's faces: Eurasia's 2,722-hole mainland, left a
    hairline self-intersection by a card's projection, took 3.5-4 s a canvas whole (measured 2026-11-03)."""
    s = prepared.shapely
    g = _holed(200, extra)
    assert not g.is_valid and len(g.interiors) >= prepared.MANY_HOLES
    got = prepared.make_valid_within([g])[0]
    want = s.make_valid(g)
    assert got.is_valid
    assert s.symmetric_difference(got, want).area < 1e-9
    # every hole drawn under matplotlib's nonzero rule: each polygon's holes turn against its shell
    for p in s.get_parts(got):
        if p.geom_type == "Polygon":
            assert all(s.is_ccw(r) != s.is_ccw(p.exterior) for r in p.interiors)


def test_holes_outside_the_clip_are_dropped_and_the_clip_unchanged():
    """With a rectangle, the holes wholly outside it are dropped before make_valid; clipped to it, the result is the
    whole's. A polygon with few holes is make_valid's own."""
    s = prepared.shapely
    g = _holed(200, [box(95, 40, 105, 45)])
    rect = (0.0, 0.0, 50.0, 50.0)
    got = prepared.make_valid_within([g], rect)[0]
    assert len(s.get_parts(got)[0].interiors) < len(g.interiors)
    want = s.clip_by_rect(s.make_valid(g), *rect)
    assert s.symmetric_difference(s.clip_by_rect(got, *rect), want).area < 1e-9
    few = _holed(3, [box(95, 40, 105, 45)])
    assert s.equals_exact(prepared.make_valid_within([few], rect)[0], s.make_valid(few))


# --- shared borders and the sea layers' coast (2026-11-05) -----------------------------------------------

def test_a_coverage_with_unmatched_edges_is_repaired_before_it_is_simplified():
    """`prepared._coverage_repaired`: rows whose shared edge is not noded alike (a vertex on one side only, and a
    sliver of overlap) become a valid coverage with their areas kept; `_coverage_simplified` then leaves no gap."""
    from shapely.geometry import Polygon

    s = prepared.shapely
    a = Polygon([(0, 0), (1, 0), (1, 0.5), (1, 1), (0, 1)])                     # a vertex on the shared edge
    b = Polygon([(1 - 1e-5, 0), (2, 0), (2, 1), (1 - 1e-5, 1)])                # overlapping a by a hairline
    assert not s.coverage_is_valid(s.GeometryCollection([a, b]).geoms)
    fixed = prepared._coverage_repaired([a, b])
    assert s.coverage_is_valid(prepared.np.asarray(fixed, dtype=object))
    assert abs(s.union_all(fixed).area - s.union(a, b).area) < 1e-9
    assert all(abs(f.area - g.area) < 1e-4 for f, g in zip(fixed, (a, b)))   # the overlap goes to one row
    level = next(i for i in prepared.ALL_LEVELS if prepared.tolerance_deg(i) > 0)
    out = prepared._coverage_simplified({level: [a, b]}, [level])[level]
    assert s.coverage_is_valid(prepared.np.asarray(out, dtype=object))
    assert abs(s.union_all(out).area - sum(g.area for g in out)) < 1e-9          # no overlap
    assert s.difference(s.union(a, b), s.union_all(out)).area < 1e-6             # no gap


def test_an_enclave_stays_a_hole_when_drawn_after_coverage_simplification():
    """`coverage_simplify` can wind a hole as its shell, and the engine's paths fill by the nonzero rule, so the
    enclosing row painted over its enclave (Selenge over Darkhan-Uul, 2026-11-05): every level winds holes against
    their shell, and the drawn path leaves the enclave unfilled."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from shapely.geometry import Polygon

    from src import engine

    s = prepared.shapely
    # wound as the dataset winds them (shells clockwise, the hole counter-clockwise), the enclave's row first: the
    # order in which shapely 2.1.2 / GEOS 3.13.1 hand back the enclosing row's hole wound clockwise
    shell = [(0, 0), (-0.1, 4), (0, 8), (4, 7.9), (8, 8), (8.1, 4), (8, 0), (4, 0.1)]
    hole = [(4, 2.8), (5, 3), (5, 5), (4, 5.2), (3, 5), (3, 3)]
    outer, inner = Polygon(shell, [hole]), Polygon(hole[::-1])
    assert s.coverage_simplify([inner, outer], 0.01)[1].interiors[0].is_ccw is False     # the defect, still there
    level = next(i for i in prepared.ALL_LEVELS if prepared.tolerance_deg(i) > 0)
    g = prepared._coverage_simplified({level: [inner, outer]}, [level])[level][1]
    assert len(g.interiors) == 1 and g.interiors[0].is_ccw != g.exterior.is_ccw
    fig = plt.figure(figsize=(1, 1), dpi=100)
    try:
        ax = fig.add_axes([0, 0, 1, 1])
        ax.set_xlim(-1, 9)
        ax.set_ylim(-1, 9)
        ax.axis("off")
        engine.draw_polygons(ax, [g], "#ff0000", "none", 0, None, 1)
        fig.canvas.draw()
        px = prepared.np.asarray(fig.canvas.buffer_rgba())
    finally:
        plt.close(fig)
    assert tuple(px[80, 20, :3]) == (255, 0, 0)          # (1, 1), inside the shell: filled
    assert tuple(px[50, 50, :3]) == (255, 255, 255)      # (4, 4), the enclave: left as a hole


def test_a_hole_stays_a_hole_whatever_winding_reaches_the_draw():
    """`clip_by_rect` rebuilds a cut shell clockwise and copies its holes as they come, so a counter-clockwise shell
    cut by the canvas came out wound as its lake (Lake Malombe filled on Machinga's panel, 2026-11-05):
    `polygon_paths` orients every fill's rings, so a hole is left unfilled whichever way it reaches the draw."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from shapely.geometry import Polygon
    from shapely.geometry.polygon import orient

    from src import engine

    s = prepared.shapely
    ccw = orient(Polygon([(0, 0), (10, 0), (10, 10), (0, 10)], [[(4, 4), (6, 4), (6, 6), (4, 6)]]), 1.0)
    cut = s.clip_by_rect(ccw, -1, -1, 8, 8)
    assert cut.exterior.is_ccw == cut.interiors[0].is_ccw                     # the defect, still there
    same = Polygon(ccw.exterior.coords, [ccw.interiors[0].coords[::-1]])      # as `coverage_simplify` may wind one
    for g in (cut, same):
        fig = plt.figure(figsize=(1, 1), dpi=100)
        try:
            ax = fig.add_axes([0, 0, 1, 1])
            ax.set_xlim(-1, 9)
            ax.set_ylim(-1, 9)
            ax.axis("off")
            engine.draw_polygons(ax, [g], "#ff0000", "none", 0, None, 1)
            fig.canvas.draw()
            px = prepared.np.asarray(fig.canvas.buffer_rgba())
        finally:
            plt.close(fig)
        assert tuple(px[80, 20, :3]) == (255, 0, 0)      # (1, 1), inside the shell: filled
        assert tuple(px[40, 50, :3]) == (255, 255, 255)  # (5, 5), the hole: left unfilled


def test_the_sea_layers_lose_only_the_coast_the_land_covers():
    """`engine.seaside_*`: a zone's border is drawn less the land grown by
    `SEASIDE_COAST_PX`; a tinted water grows under that land, its island holes gone, and is unchanged off it."""
    from shapely.geometry import Polygon

    from src import engine
    from wif_map import render

    s = prepared.shapely
    mpp = 1.0
    # a coast at x = 50, an islet under 2 * SEASIDE_INLAND_PX across (a larger island keeps a coarse hole inside it)
    land = [box(0, 0, 50, 100), box(70, 40, 74, 44)]
    zone = Polygon(box(50, 0, 150, 100).exterior, [box(70, 40, 74, 44).exterior])
    cover = engine.seaside_cover(land, mpp)
    lines = s.union_all(engine.seaside_lines([zone], cover))
    assert s.distance(lines, box(0, 0, 50, 100)) >= render.SEASIDE_COAST_PX * mpp - 1e-9
    assert s.covers(lines, s.LineString([(150, 10), (150, 90)]))               # the seaward border kept
    tint = s.union_all(engine.seaside_fill([zone], cover, mpp))
    assert len(s.get_parts(tint)) == 1 and len(s.get_parts(tint)[0].interiors) == 0   # the island hole gone
    assert s.symmetric_difference(s.difference(tint, cover), s.difference(zone, cover)).area < 1e-6
    assert s.difference(tint, s.union(zone, cover)).area < 1e-9                 # grown under the land only


def test_a_one_shape_layer_lands_where_its_geometry_is():
    """matplotlib draws a collection of one path, one face and one edge colour that fits the figure as a marker, and
    Agg puts a marker on a pixel centre - rounding where the data's origin falls - so a one-polygon region landed half
    a pixel right and down of the rest of the map (Mongolia's PNG against its SVG, 2026-11-06). `render.add_collection`
    keeps every layer off that shortcut: a diamond centred on (20.25, 20.25) px is inked there, one shape or two (a
    diamond, as Agg snaps a rectilinear path on purpose)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from shapely.geometry import Polygon

    from src import engine

    def diamond(cx, cy):                                # in data units, y up; a pixel is one unit
        return Polygon([(cx - 10, cy), (cx, cy - 10), (cx + 10, cy), (cx, cy + 10)])

    def ink(shapes):
        fig = plt.figure(figsize=(1, 1), dpi=100)
        try:
            ax = fig.add_axes([0, 0, 1, 1])
            ax.set_xlim(-0.4, 99.6)                     # the origin 0.4 px into a pixel
            ax.set_ylim(-0.4, 99.6)
            ax.axis("off")
            engine.draw_polygons(ax, shapes, "#000000", "#000000", 0, None, 1)    # an edge colour, as the region's
            fig.canvas.draw()
            a = 1.0 - prepared.np.asarray(fig.canvas.buffer_rgba())[:, :, 0] / 255.0
        finally:
            plt.close(fig)
        ys, xs = prepared.np.mgrid[0:100, 0:100]
        return a, (a * xs).sum() / a.sum() + 0.5, (a * ys).sum() / a.sum() + 0.5    # pixel centres at + 0.5

    shape = diamond(19.85, 79.35)                       # at column 20.25, row 20.25 from the top
    one, x, y = ink([shape])
    assert abs(x - 20.25) < 0.02 and abs(y - 20.25) < 0.02
    two, _, _ = ink([shape, diamond(69.85, 19.85)])
    assert abs(one[:50, :50] - two[:50, :50]).max() < 0.01


def test_a_replaced_lake_two_world_rows_share_is_split_by_their_outlines():
    """Ruled 2026-12-24 ("Split it, in the generator"): where the renderer refuses a world row holding a replaced lake
    only in part, the row takes the lake within its own outline; a row holding a lake whole takes it whole."""
    from types import SimpleNamespace

    import numpy as np
    from shapely.geometry import box

    from src import engine

    lake = box(0, 0, 2, 1)                       # half in A (x < 1), half in B
    countries = SimpleNamespace(labels=["A", "B", "C"], healed=np.array([False, False, False]),
                                lakes=[[(7, 2.0, 1.0)], [(7, 2.0, 1.0)], [(8, 1.0, 1.0)]])
    world = SimpleNamespace(countries=countries, lakes=SimpleNamespace(full={7: lake, 8: box(5, 5, 6, 6)}))
    outlines = SimpleNamespace(geometry={"A": box(-5, -5, 1, 5), "B": box(1, -5, 5, 5), "C": box(4, 4, 7, 7)})
    card = engine.Card.__new__(engine.Card)
    card.code = "X"
    card._pieces = {}
    card._replaced = frozenset({7, 8})
    card.pc, card.sc = SimpleNamespace(world_cut=None), SimpleNamespace(gap_parts=None)
    card.eng = SimpleNamespace(entries=SimpleNamespace(world=world), today=lambda: SimpleNamespace(
        countries=lambda: outlines))
    (a,), (b,), (c,) = (card._pieces_of("world", r) for r in range(3))
    assert a.equals(box(0, 0, 1, 1)) and b.equals(box(1, 0, 2, 1))
    assert c.equals(box(5, 5, 6, 6))             # held whole: the renderer's own answer
