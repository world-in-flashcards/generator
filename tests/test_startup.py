"""The start-up's processes (`src/startup.py`): what they send, what they never settle, and that a store they filled
answers as one that read the outlines itself."""

from __future__ import annotations

import inspect
import pickle
import re
from types import SimpleNamespace

import pytest
from shapely.geometry import box

from src import boundaries, datastamp, media, prepared, startup
from src.codes import Level, RegionCode


def _codes(*countries):
    return [RegionCode(value=c, level=Level.COUNTRY, country=c) for c in countries]


class Store:
    """A store that keeps one frame per country, and cannot read BAD."""

    def __init__(self):
        self._adm1 = {}
        self._trimmed = {}

    def record(self, code):
        if code.value == "BAD":
            raise LookupError("no such country")
        self._adm1.setdefault(code.value, box(0, 0, 1 / 3, len(code.value) / 7))
        self._trimmed[id(self._adm1[code.value])] = "kept under an id"


def test_only_the_new_frames_are_sent_and_a_bad_code_leaves_none():
    store = Store()
    store.record(_codes("AAA")[0])
    before = startup._held(store)
    assert startup.record_all(store, _codes("AAA", "BAD", "BBB")) == 1
    assert set(startup.new_frames(store, before)) == {"_adm1"}
    assert set(startup.new_frames(store, before)["_adm1"]) == {"BBB"}


def test_a_sent_frame_is_the_same_bit_for_bit_and_replaces_none():
    there, here = Store(), Store()
    startup.record_all(there, _codes("AAA", "BBB"))
    mine = here._adm1["AAA"] = box(9, 9, 10, 10)
    startup.take(here, pickle.loads(pickle.dumps(startup.new_frames(there, startup._held(here) | {"_adm1": set()}))))
    assert here._adm1["AAA"] is mine
    assert here._adm1["BBB"].wkb == there._adm1["BBB"].wkb


def test_every_name_is_a_cache_of_the_store_and_none_is_kept_under_an_id():
    """A renamed cache would silently be left out, and one keyed on ``id()`` would answer for another object."""
    source = inspect.getsource(boundaries.BoundaryStore)
    for name in startup.WORLD + startup.FRAMES:
        assert re.search(rf"\b{name}\b", source), name
    for name in startup.FRAMES:
        assert not re.search(rf"self\.{name}\[[^\]]*\bid\(", source), name


def test_the_longest_country_goes_first_and_one_never_timed_before_it():
    groups = {"AAA": [1], "BBB": [1, 2], "CCC": [1], "DDD": [1, 2, 3]}
    assert startup.in_order(groups, {"AAA": 5.0, "CCC": 50.0}) == ["DDD", "BBB", "CCC", "AAA"]


@pytest.mark.parametrize("text", ["", "{", "[1]", '{"AAA": "x"}', '{"AAA": null}'])
def test_an_unreadable_file_of_seconds_costs_only_the_order(tmp_path, text):
    path = tmp_path / startup.SECONDS_FILE
    path.write_text(text, encoding="utf-8")
    assert startup._seconds(path) == {}
    assert startup._seconds(tmp_path / "none.json") == {}


@pytest.mark.parametrize("countries, jobs", [(20, 1), (startup.MIN_COUNTRIES - 1, 8)])
def test_one_process_or_a_few_countries_start_no_pool(countries, jobs):
    made = startup.warm(object(), None, _codes(*(f"A{chr(65 + i)}A" for i in range(countries))), jobs)
    assert (made.plans, made.framing) == ({}, {})


def test_a_pool_that_breaks_leaves_everything_to_the_run(tmp_path):
    """The processes cannot make a store of this configuration: the run says so and goes on with an empty store."""
    store, said = Store(), []
    cfg = SimpleNamespace(build_dir=tmp_path / "build" / "media")
    made = startup.warm(store, cfg, _codes(*(f"A{chr(65 + i)}A" for i in range(9))), 2, planned=True, log=said.append)
    assert made.plans == {} and store._adm1 == {}
    assert "a process failed" in said[0] and "0 of 9" in said[1]
    assert not startup.seconds_path(cfg).exists()


def test_a_plan_that_fails_is_not_sent_and_a_framing_entry_under_an_id_neither(monkeypatch):
    def plan(store, cfg, iso3, stamp, root):
        if iso3 == "BAD":
            raise RuntimeError("no plan")
        stamp._framing.update({("zone", iso3): True, ("grounded", 12345): "frame", ("largest", 12345): "part"})
        return ({iso3: "entry"}, {}, {})

    monkeypatch.setattr(startup, "_worker", {})
    monkeypatch.setattr(datastamp, "dataset_stamp", lambda store, cfg: SimpleNamespace(_framing={}))
    monkeypatch.setattr(prepared, "store_dir", lambda cfg: None)
    monkeypatch.setattr(prepared, "plan_country", plan)
    assert startup._plan(None, None, "BAD") == (None, {})
    assert startup._plan(None, None, "AAA") == (({"AAA": "entry"}, {}, {}), {("zone", "AAA"): True})


def test_every_kind_of_framing_entry_is_sent_or_is_kept_under_an_id():
    """A new kind of entry in `workers` must be placed: sent under its code, or left out for its ``id``."""
    from src import workers

    source = inspect.getsource(workers)
    kinds = {(name, "id(" in rest) for name, rest in re.findall(r'= \(?\("(\w+)", ([^\n]*)', source)}
    kinds |= {("frame", False)}
    assert {name for name, by_id in kinds if not by_id} == set(startup.FRAMING)
    assert {name for name, by_id in kinds if by_id} == {"grounded", "largest"}


def test_a_plan_takes_the_parts_it_is_given_and_makes_the_rest(monkeypatch, tmp_path):
    made = []
    monkeypatch.setattr(prepared, "world_key", lambda store, cfg: {"digest": "w"})
    monkeypatch.setattr(prepared, "sea_key", lambda store, cfg, w: {"digest": "s"})
    monkeypatch.setattr(datastamp, "world_component", lambda store, cfg, outlines: f"outlines {outlines}")
    monkeypatch.setattr(prepared, "plan_country",
                        lambda store, cfg, iso3, stamp, root: made.append(iso3) or ({iso3: "here"}, {iso3: []}, {}))
    plan = prepared.plan(None, None, ["CCC", "AAA", "BBB"], stamp=object(), root=tmp_path,
                         parts={"BBB": ({"BBB": "there"}, {"BBB": []}, {"B-1": "BBB"})})
    assert made == ["AAA", "CCC"]
    assert list(plan.countries.items()) == [("AAA", "here"), ("BBB", "there"), ("CCC", "here")]
    assert plan.defunct == {"B-1": "BBB"}
    assert plan.rest == "outlines False"


def test_a_key_takes_a_shape_or_what_it_hashes_of_it():
    own, country = box(0, 0, 1, 1), box(3, 0, 0, 3)
    assert media.geometry_key(own, media.geometry_bytes(country)) == media.geometry_key(own, country)
    assert media.geometry_key(own, media.geometry_bytes(None)) == media.geometry_key(own, None)


def test_the_world_layer_is_hashed_once_while_it_is_the_same_frame():
    import geopandas as gpd

    class Layer:
        def __init__(self):
            self.frame = gpd.GeoDataFrame({"iso3": ["AAA"]}, geometry=[box(0, 0, 1, 1)], crs="EPSG:4326")

        def countries(self):
            return self.frame

    store, other = Layer(), Layer()
    first = datastamp.countries_digest(store)
    assert datastamp.countries_digest(other) == first
    assert datastamp._COUNTRIES_DIGESTS[store][0] is store.frame
    store.frame = gpd.GeoDataFrame({"iso3": ["AAA"]}, geometry=[box(0, 0, 2, 1)], crs="EPSG:4326")
    assert datastamp.countries_digest(store) != first


class Pool:
    """A pool that runs a task when its result is asked for, in the order given; a queued one can be cancelled."""

    ran: list = []

    def __init__(self, max_workers, initializer, initargs):
        Pool.ran = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def submit(self, work, *args):
        from concurrent.futures import Future

        future = Future()
        future.task = (work, args)
        return future


def _first(futures, return_when):
    """The first task in the queue, run now."""
    future = futures[0]
    work, args = future.task
    Pool.ran.append((work.__name__, args[0] if work is startup._planned else args[0][0].country))
    future.set_result(work(*args))
    return SimpleNamespace(done={future})


@pytest.mark.parametrize("bad", [False, True])
def test_every_country_is_read_before_any_is_planned_and_a_bad_list_is_not_planned(monkeypatch, tmp_path, bad):
    import concurrent.futures

    monkeypatch.setattr(concurrent.futures, "ProcessPoolExecutor", Pool)
    monkeypatch.setattr(concurrent.futures, "wait", _first)
    monkeypatch.setattr(startup, "_worker", {"store": Store(), "cfg": None})
    monkeypatch.setattr(startup, "_plan", lambda store, cfg, iso3: (({iso3: "entry"}, {}, {}), {("zone", iso3): True}))
    countries = [f"A{chr(65 + i)}A" for i in range(9)] + (["BAD"] if bad else [])
    store, cfg = Store(), SimpleNamespace(build_dir=tmp_path / "build" / "media")
    made = startup.warm(store, cfg, _codes(*countries), 2, planned=True, log=lambda line: None)
    read = [c for what, c in Pool.ran if what == "_read"]
    assert sorted(read) == countries and [c for _, c in Pool.ran[:len(read)]] == read
    assert set(store._adm1) == set(countries) - {"BAD"}
    planned = set() if bad else set(countries)
    assert set(made.plans) == planned and set(made.framing) == {("zone", c) for c in planned}
    assert set(startup._seconds(startup.seconds_path(cfg))) == set(countries)
