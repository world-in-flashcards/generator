"""What a deck build works out before its first map, worked out in several processes.

A build reads and repairs every country's outlines before it draws anything: the validation asks for each code's record,
the map keys hash each outline, and the notes measure each region's area at the end. `BoundaryStore` keeps every frame it
has built, so the work is done once, but country by country in one process; so is the plan of the prepared store
(`prepared.plan`), which every map's key is made of. :func:`warm` has a pool do both, a country at a time, puts the
frames in the run's own store and gives the plans back. **It decides nothing**: a store it has filled answers exactly as
one that built the frames itself, and the validation, the keys and the notes read it as they always do.

**A failure is never settled here.** A code that cannot be read leaves no frame, so the validation asks the store for it,
which reads it itself and reports the reason; a country whose plan fails has none, so the run plans it itself and stops
as it would have; a pool that breaks leaves the rest to the run as well.

What crosses between the processes is what the store holds under :data:`FRAMES`, pickled: the geometries bit for bit,
as WKB. A frame kept under an object's ``id`` (`BoundaryStore._trimmed` and the like) means nothing in another process
and is never sent.
"""

from __future__ import annotations

import json
import pickle
import time
from dataclasses import dataclass, field
from pathlib import Path

# The world layers a store reads to learn the countries' codes (`BoundaryStore.alpha2_to_alpha3`): sent to each process,
# which would otherwise assemble them again, with every frame the store holds by then - the outlines the world layer took
# its listed rows from. ``_alpha2_table`` holds the frame it was made from, so all go in one pickle.
WORLD = ("_natural_earth_rows", "_countries", "_countries_published", "_ice_shelves", "ice_shelf_join", "_map_units",
         "_map_units_raw", "_level0_for_alpha2", "_alpha2_table")

# What a store keeps per country or per card, each under its code or another key that means the same in every process.
FRAMES = ("_level0_geometry", "_level0_outlines", "_level0_fills", "_outlines_with_islands", "_disputed_outline",
          "_internal_water", "_tinted_water", "_own_waters", "_water_cut", "_land_near", "_added_lake_rows",
          "_claimant_geometry", "_claimant_ground", "_claimed_keys", "_claimed_ground",
          "_adm1", "_adm1_cards", "_adm1_excluded", "_adm2", "_adm3", "_second_level",
          "_admin1_gb", "_admin1_ovt", "_admin1_ovt2", "_admin2_ovt", "_admin2_ovt_moved_cache", "_county_ground_moved",
          "_ovt_division_land", "_admin2_cod", "_admin1_cod", "_admin1_wb",
          "_union_frames", "_division_frames", "_claim_frames", "_joined_frames")

# The entries of `datastamp.DatasetStamp._framing` that are keyed on codes; the others are keyed on an object's ``id``.
FRAMING = ("zone", "overseas", "frame", "outline")

# How long each country took last time, read and planned, beside the prepared store: read only to start the longest first.
SECONDS_FILE = "frame_seconds.json"

# Below this many countries the store reads them itself: a process costs more to start than they take.
MIN_COUNTRIES = 8

_worker: dict = {}


@dataclass
class Made:
    """What the processes made that is no frame of the store."""
    plans: dict = field(default_factory=dict)      # iso3 -> its `prepared.plan_country`
    framing: dict = field(default_factory=dict)    # what the plans' framing tests found, for `DatasetStamp._framing`


def _start(cfg, held: bytes) -> None:
    """A pool process's store, holding what the run's own store has read so far (:data:`WORLD`, :data:`FRAMES`)."""
    from .boundaries import BoundaryStore

    store = BoundaryStore.from_config(cfg, allow_download=False)
    vars(store).update(pickle.loads(held))
    _worker.update(store=store, cfg=cfg)


def _held(store) -> dict[str, set]:
    return {name: set(vars(store).get(name) or ()) for name in FRAMES}


def record_all(store, codes) -> int:
    """Have the store build every frame these codes' records need; how many of the codes it could not read."""
    failed = 0
    for code in codes:
        try:
            store.record(code)
        except Exception:  # noqa: BLE001 - the run's own store meets it again, and reports it
            failed += 1
    return failed


def new_frames(store, before: dict[str, set]) -> dict[str, dict]:
    """Every frame the store holds that it did not hold ``before`` (:func:`_held`), by :data:`FRAMES` name."""
    return {name: new for name in FRAMES
            if (new := {k: v for k, v in (vars(store).get(name) or {}).items() if k not in before[name]})}


def _plan(store, cfg, iso3: str) -> tuple[tuple | None, dict]:
    """One country's share of the plan with the framing entries it added; no plan where it fails, which the run meets
    again when it plans the country itself."""
    from . import datastamp, prepared

    try:
        if "stamp" not in _worker:
            _worker["stamp"] = datastamp.dataset_stamp(store, cfg)
        stamp = _worker["stamp"]
        before = set(stamp._framing)
        plan = prepared.plan_country(store, cfg, iso3, stamp, prepared.store_dir(cfg))
    except Exception:  # noqa: BLE001 - the run's own plan reports it
        return None, {}
    return plan, {k: v for k, v in stamp._framing.items() if k not in before and k[0] in FRAMING}


def _read(codes) -> tuple[bytes, int, float]:
    """The frames of one country's codes, how many codes could not be read, and the seconds it took."""
    started = time.perf_counter()
    store = _worker["store"]
    before = _held(store)
    failed = record_all(store, codes)
    # Pickled here in one piece, so a frame held under two names stays one object.
    return pickle.dumps(new_frames(store, before), pickle.HIGHEST_PROTOCOL), failed, time.perf_counter() - started


def _planned(iso3: str, frames: bytes) -> tuple[bytes, tuple | None, dict, float]:
    """One country's plan, from the ``frames`` :func:`_read` made of it in this process or another, the frames the plan
    added, and the seconds it took."""
    started = time.perf_counter()
    store = _worker["store"]
    take(store, pickle.loads(frames))
    before = _held(store)
    plan, framing = _plan(store, _worker["cfg"], iso3)
    return (pickle.dumps(new_frames(store, before), pickle.HIGHEST_PROTOCOL), plan, framing,
            time.perf_counter() - started)


def take(store, new: dict[str, dict]) -> None:
    """Put another process's frames into ``store``; one it already holds stays."""
    for name, frames in new.items():
        held = vars(store).setdefault(name, {})
        for key, frame in frames.items():
            held.setdefault(key, frame)


def seconds_path(cfg) -> Path:
    from . import prepared

    return prepared.store_dir(cfg) / SECONDS_FILE


def _seconds(path: Path) -> dict[str, float]:
    """The last run's seconds per country; empty where there is no readable file, which costs order and nothing else."""
    try:
        return {str(k): float(v) for k, v in json.loads(path.read_text(encoding="utf-8")).items()}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def in_order(groups: dict[str, list], seconds: dict[str, float]) -> list[str]:
    """The countries, the longest first by the last run's seconds, one not timed before all others and by its cards."""
    return sorted(groups, key=lambda iso3: (iso3 in seconds, -seconds.get(iso3, 0.0), -len(groups[iso3]), iso3))


def warm(store, cfg, codes, jobs: int, planned: bool = False, log=print) -> Made:
    """Fill ``store`` with every frame the records of ``codes`` need, built in at most ``jobs`` processes, and with
    ``planned`` make their countries' plans. A country is planned once it is read, after every country's reading has
    begun, and none is any more once a code could not be read: that list is refused. Nothing is done for one process or
    a few countries: the run then reads and plans them as it is asked."""
    from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait

    groups: dict[str, list] = {}
    for code in codes:
        groups.setdefault(code.country, []).append(code)
    made = Made()
    jobs = min(jobs, len(groups))
    if jobs < 2 or len(groups) < MIN_COUNTRIES:
        return made
    started = time.perf_counter()
    path = seconds_path(cfg)
    seconds = _seconds(path)
    held = pickle.dumps({name: vars(store)[name] for name in WORLD + FRAMES if vars(store).get(name) is not None},
                        pickle.HIGHEST_PROTOCOL)
    took: dict[str, float] = {}
    try:
        with ProcessPoolExecutor(max_workers=jobs, initializer=_start, initargs=(cfg, held)) as pool:
            reading = {pool.submit(_read, groups[iso3]): iso3 for iso3 in in_order(groups, seconds)}
            planning: dict = {}
            try:
                while reading or planning:
                    for future in wait([*reading, *planning], return_when=FIRST_COMPLETED).done:
                        if future in reading:
                            iso3 = reading.pop(future)
                            frames, failed, spent = future.result()
                            took[iso3] = spent
                            if failed:
                                planned = False
                                planning = {f: c for f, c in planning.items() if not f.cancel()}
                            elif planned:
                                planning[pool.submit(_planned, iso3, frames)] = iso3
                        else:
                            iso3 = planning.pop(future)
                            frames, plan, framing, spent = future.result()
                            took[iso3] += spent
                            made.framing.update(framing)
                            if plan is not None:
                                made.plans[iso3] = plan
                        take(store, pickle.loads(frames))
            except BaseException:
                for future in [*reading, *planning]:
                    future.cancel()
                raise
    except Exception as exc:  # noqa: BLE001 - the store reads what is missing itself
        log(f"start-up: a process failed ({type(exc).__name__}: {exc}); the rest is done in this one")
    if took:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            timed = {iso3: round(spent, 2) for iso3, spent in {**seconds, **took}.items()}
            path.write_text(json.dumps(timed, indent=0, sort_keys=True) + "\n", encoding="utf-8")
        except OSError:
            pass
    log(f"start-up: the outlines of {len(took)} of {len(groups)} countries read in {jobs} processes, "
        f"{len(made.plans)} planned, {time.perf_counter() - started:.0f} s")
    return made
