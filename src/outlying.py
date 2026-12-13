"""The cards the outlying-part rules change, measured through the renderer: `outlying_cards.tsv`.

Ruled 2026-10-13 by Jens Nordmark (@nordmarj), on outlying parts, empty cards and the outlying sea
zones: four rules, drawn in `wif_map.render` (`engine.Card.decide`'s ``outlying``):

1. **A part the frame would cut is brought in where the whole set stays within
   `render.FRAME_WHOLE_SPAN_KM`, otherwise left out entirely, never cut** - on a card framed on its own
   region alone, a country card or a detached subdivision (2026-10-16). The locator is drawn on every
   card (ruled 2026-10-16 by Jens Nordmark (@nordmarj)), so the rule adds none where a part is left out.
2. **A zone no card holds is tinted on its sovereign's card only where its island is on the main map or
   in the detail panel** (`boundaries.zone_islands`) - never for the locator alone (2026-10-16), never by
   `ISO_SOV1`; **Oecusse's zone is tinted on Oecusse's own card** (`boundaries.SUBDIVISION_OWN_ZONES`).
3. **The locator's dot marks the region's largest landmass, or each where they are few, wherever the
   region's centroid falls outside the region** (`render.locator_dots`, 2026-10-16).
4. **A bank's reef is drawn in its detail panel** (`BoundaryStore.reefs_for`, 2026-10-16).

**The list decides**: only a card `outlying_cards.tsv` lists applies the rules, and only its cache key
carries them (`datastamp.outlying_component`), so every other card is drawn, and keyed, exactly as
before. The list is every card on which the rules change something, measured by rendering each card of
a world run up to its canvases with the rules on everywhere (`render.OUTLYING_EVERYWHERE`) and asking the
renderer what they did (`render.OUTLYING_OBSERVER`): the frame grown, the canvas moved, a zone tinted,
the locator's dot moved, a reef drawn. Nothing is drawn. **After changing a rule, or anything that
moves a canvas of a listed card or of a card that could be listed, rerun ``--cards --apply``.**

    uv run python -m src.outlying --cards [--apply] [--jobs 8] [codes ...]
"""

from __future__ import annotations

import argparse
import csv
import json
import time
from pathlib import Path

from . import safewrite
from . import datasets

CARDS_FILE = "outlying_cards.tsv"
CARDS_COLUMNS = ("code", "changes", "measured")
# What a rule did on a card, in the order the column lists them.
# (No "inset", a locator added: every card has a locator.)
CHANGES = ("grown", "moved", "zones", "dot", "reefs")
REPORT = Path("reports/outlying_cards.json")


class OutlyingTableError(ValueError):
    """`outlying_cards.tsv` is malformed: every problem, at once."""


def table_path(cfg) -> Path:
    """`outlying_cards.tsv`, beside the run's master file of note text (`assets/notes/`)."""
    notes = getattr(cfg, "notes_file", None)
    return (Path(notes).parent if notes else datasets.resolve("assets/notes")) / CARDS_FILE


def load_cards(path: Path) -> dict[str, dict[str, str]]:
    """`outlying_cards.tsv`: code -> row. An absent file is no rows - every card drawn and keyed as
    without the outlying-part rules; a present one is read strictly, every problem at once."""
    path = Path(path)
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8-sig")
    reader = csv.DictReader(text.splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE)
    missing = [c for c in CARDS_COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise OutlyingTableError(f"{path}: missing column(s) {', '.join(missing)}")
    out: dict[str, dict[str, str]] = {}
    problems: list[str] = []
    for line, raw in enumerate(reader, start=2):
        row = {k: (v or "").strip() for k, v in raw.items() if k is not None}
        code = row["code"]
        changes = [c.strip() for c in row["changes"].split(",") if c.strip()]
        if not code:
            problems.append(f"line {line}: no code")
        elif code in out:
            problems.append(f"line {line}: {code} is listed twice")
        elif not changes or any(c not in CHANGES for c in changes):
            problems.append(f"line {line}: {code}: changes {row['changes']!r} is not a list of "
                            f"{', '.join(CHANGES)}")
        else:
            out[code] = row
    if problems:
        raise OutlyingTableError(f"{path}: " + "; ".join(problems))
    return out


def write_cards(path: Path, rows: dict[str, dict[str, str]]) -> None:
    lines = ["\t".join(CARDS_COLUMNS)]
    for code in sorted(rows):
        lines.append("\t".join(rows[code][c].replace("\t", " ") for c in CARDS_COLUMNS))
    safewrite.write_text(path, "\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def changes_of(decisions: dict) -> list[str]:
    """What the rules changed on one card, from what the renderer reported (`render.OUTLYING_OBSERVER`)."""
    done = {
        "grown": bool(decisions.get("grown")),
        "moved": bool(decisions.get("shifted")),
        "zones": bool(decisions.get("zones")),
        "dot": decisions.get("dots") is not None,
        "reefs": bool(decisions.get("reefs")),
    }
    return [c for c in CHANGES if done[c]]


class _Stop(Exception):
    """Raised once a card's canvases are known: nothing is drawn."""


def _measure_batch(jobs) -> list[tuple[str, dict | None, str | None]]:
    """One process: each job rendered up to its canvases with the rules on, the decisions recorded."""
    from . import workers
    from wif_map import render

    out = []
    got: dict = {}

    def decided(decisions):
        got.update(decisions)

    def observe(_canvases):
        raise _Stop()

    render.OUTLYING_EVERYWHERE = True
    render.OUTLYING_OBSERVER = decided
    render.CANVAS_OBSERVER = observe
    try:
        for job in jobs:
            got.clear()
            try:
                workers.render_one(job)
                out.append((job.code, None, "the card drew without reaching the observer"))
            except _Stop:
                out.append((job.code, dict(got), None))
            except Exception as exc:  # noqa: BLE001 - reported per card, the run goes on
                out.append((job.code, None, f"{type(exc).__name__}: {exc}"[:300]))
    finally:
        render.OUTLYING_EVERYWHERE = False
        render.OUTLYING_OBSERVER = None
        render.CANVAS_OBSERVER = None
    return out


def measure_cards(cfg, codes, jobs: int, scratch: Path) -> tuple[dict[str, dict], dict[str, str]]:
    """``code -> decisions`` for every card measured, and ``code -> problem``."""
    from concurrent.futures import ProcessPoolExecutor, as_completed

    from . import workers

    render_jobs = [workers.RenderJob(code=c.value, level=c.level.value, country=c.country,
                                     out_path=str(scratch / f"{c.value}-m.png"), config=cfg) for c in codes]
    batches = workers.plan_batches(render_jobs, jobs)
    found, problems = {}, {}
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=max(1, jobs)) as pool:
        futures = [pool.submit(_measure_batch, [render_jobs[i] for i in b]) for b in batches]
        for done, future in enumerate(as_completed(futures), start=1):
            for code, decisions, problem in future.result():
                if problem:
                    problems[code] = problem
                else:
                    found[code] = decisions
            if done % 50 == 0 or done == len(batches):
                changed = sum(1 for d in found.values() if changes_of(d))
                print(f"[{time.time() - t0:7.1f}s] batch {done}/{len(batches)}: {changed} cards change, "
                      f"{len(problems)} problems", flush=True)
    return dict(sorted(found.items())), problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="outlying", description=__doc__.split("\n")[0])
    ap.add_argument("--cards", action="store_true", help="measure which cards the outlying-part rules change")
    ap.add_argument("--apply", action="store_true", help="write outlying_cards.tsv")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--eez", type=datasets.resolve, default=datasets.path("boundaries/World_EEZ_v12_20231025_LR.zip"))
    ap.add_argument("codes", nargs="*", help="only these cards (default: every card of a world run)")
    args = ap.parse_args(argv)
    if not args.cards:
        ap.error("nothing to do: pass --cards")
    import tempfile

    from . import lakesurvey, prepared, workers
    from .codes import parse_one

    cfg = lakesurvey._config(args.eez)
    store = workers.store_for(cfg)
    alpha2 = store.alpha2_to_alpha3()
    codes = [parse_one(c, alpha2) for c in args.codes] if args.codes else lakesurvey.world_codes(store, cfg)
    prepared.ensure_for(store, cfg, codes, jobs=args.jobs)    # the engine's store, where it draws the maps
    with tempfile.TemporaryDirectory() as scratch:
        found, problems = measure_cards(cfg, codes, args.jobs, Path(scratch))
    for code, problem in sorted(problems.items()):
        print(f"PROBLEM {code}: {problem}")
    changed = {code: changes_of(d) for code, d in found.items() if changes_of(d)}
    print(f"{len(changed)} of {len(codes)} cards change")
    for kind in CHANGES:
        print(f"  {kind}: {sorted(c for c, k in changed.items() if kind in k)}")
    uncleared = {c: d["uncleared"] for c, d in found.items() if d.get("uncleared")}
    print(f"  a cut part no move clears: {uncleared}")
    if not args.codes:
        REPORT.parent.mkdir(exist_ok=True)
        safewrite.write_text(REPORT, json.dumps({"cards": found, "problems": problems}, indent=1,
                                                sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        print(f"wrote {REPORT}")
    if problems:
        print("not written: a card could not be measured")
        return 1
    if args.apply:
        if args.codes:
            print("not written: --apply measures every card, never a subset")
            return 1
        today = time.strftime("%Y-%m-%d")
        write_cards(table_path(cfg), {c: {"code": c, "changes": ",".join(k), "measured": today}
                                      for c, k in changed.items()})
        print(f"wrote {table_path(cfg)}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
