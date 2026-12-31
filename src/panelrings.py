"""The cards the panel-ring rules change, measured through the renderer: `panel_ring_cards.tsv`.

Ruled 2026-10-17 by Jens Nordmark (@nordmarj): the detail panel rings each part of the region too small to
read (`render.contour_shapes`), and three rules decide which rings it draws (`render.PANEL_RING_RULES`):

- ``lake`` ("fix the lake rings", refined the same day): **an island in the card's own lake is ringed only
  where its ring fits in the lake's open water** - its line, widened by its line width, within the panel's
  water, touching no shore. The panel punches its lakes out of the region first, so every island in one
  had become a part of its own: Finland's panel ringed the islands of Saimaa beside the ring on Aland.
- ``near``: **a small part is ringed only where it lies farther than one ring-width from a readable part
  of the region** - Sombrero's tip rocks, Monaco's Fontvieille breakwater.
- ``merge``: **rings whose lines would overlap are merged into one** - Ujae's islets.

A fourth, ``edge``, is applied only where a row names it: **a ring reaching past the panel is cut and closed at its
edge** (`render.rings_in_panel`), as a panel frame is, where a part lies nearer the edge than its ring's width.

**The list decides**: only a card `panel_ring_cards.tsv` lists applies the rules, and only its cache key
carries them (`datastamp.panel_ring_component`), so every other card is drawn, and keyed, exactly as
before. The list is every card on which the rules change the rings, measured by rendering each card of a
world run up to its canvases and asking the renderer, through `render.PANEL_RING_OBSERVER`, what they
would change in its detail panel (`render.panel_ring_change`: the panel's own water and region; a listed
`overture` panel's share of Overture's coast). Nothing is drawn. The `changes` column names each rule that
alone would change the card. **After changing a rule, or anything that moves a detail panel or its water,
rerun ``--cards --apply``.**

    uv run python -m src.panelrings --cards [--apply] [--jobs 8] [codes ...]
"""

from __future__ import annotations

import argparse
import csv
import json
import time
from pathlib import Path

from . import safewrite
from . import datasets

CARDS_FILE = "panel_ring_cards.tsv"
CARDS_COLUMNS = ("code", "changes", "rings_before", "rings_after", "measured")
REPORT = Path("reports/panel_ring_cards.json")
# The rules a row may name, as `render.PANEL_RING_RULES` names them (kept here so reading the table
# needs no renderer).
RULES = ("lake", "near", "merge", "edge")


class PanelRingTableError(ValueError):
    """`panel_ring_cards.tsv` is malformed: every problem, at once."""


def table_path(cfg) -> Path:
    """`panel_ring_cards.tsv`, beside the run's master file of note text (`assets/notes/`)."""
    notes = getattr(cfg, "notes_file", None)
    return (Path(notes).parent if notes else datasets.resolve("assets/notes")) / CARDS_FILE


def load_cards(path: Path) -> dict[str, dict[str, str]]:
    """`panel_ring_cards.tsv`: code -> row. An absent file is no rows - every card drawn and keyed as
    before the rule; a present one is read strictly, every problem at once."""
    path = Path(path)
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8-sig")
    reader = csv.DictReader(text.splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE)
    missing = [c for c in CARDS_COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise PanelRingTableError(f"{path}: missing column(s) {', '.join(missing)}")
    out: dict[str, dict[str, str]] = {}
    problems: list[str] = []
    for line, raw in enumerate(reader, start=2):
        row = {k: (v or "").strip() for k, v in raw.items() if k is not None}
        code = row["code"]
        if not code:
            problems.append(f"line {line}: no code")
        elif code in out:
            problems.append(f"line {line}: {code} is listed twice")
        elif not (row["rings_before"].isdigit() and row["rings_after"].isdigit()):
            problems.append(f"line {line}: {code}: rings_before and rings_after must be counts")
        elif any(c not in RULES for c in row["changes"].split(",")):
            problems.append(f"line {line}: {code}: changes {row['changes']!r} is not a list of "
                            f"{', '.join(RULES)}")
        else:
            out[code] = row
    if problems:
        raise PanelRingTableError(f"{path}: " + "; ".join(problems))
    return out


def write_cards(path: Path, rows: dict[str, dict[str, str]]) -> None:
    lines = ["\t".join(CARDS_COLUMNS)]
    for code in sorted(rows):
        lines.append("\t".join(str(rows[code][c]).replace("\t", " ") for c in CARDS_COLUMNS))
    safewrite.write_text(path, "\n".join(lines) + "\n", encoding="utf-8", newline="\n")


class _Stop(Exception):
    """Raised once a card's canvases are known: nothing is drawn."""


def _measure_batch(jobs) -> list[tuple[str, dict | None, str | None]]:
    """One process: each job rendered up to its canvases, what the rule would change recorded."""
    from . import workers
    from wif_map import render

    out = []
    got: dict = {}

    def observed(change):
        got.update(change)

    def stop(_canvases):
        raise _Stop()

    render.PANEL_RING_OBSERVER = observed
    render.CANVAS_OBSERVER = stop
    render.WEAK_PANELS_DECLINED = False       # a declined weak panel measured as drawn (`weak_panel_cards.tsv`)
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
        render.PANEL_RING_OBSERVER = None
        render.CANVAS_OBSERVER = None
        render.WEAK_PANELS_DECLINED = True
    return out


def measure_cards(cfg, codes, jobs: int, scratch: Path) -> tuple[dict[str, dict], dict[str, str]]:
    """``code -> change`` for every card measured (empty where it has no detail panel), and
    ``code -> problem``."""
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
            for code, change, problem in future.result():
                if problem:
                    problems[code] = problem
                else:
                    found[code] = change
            if done % 50 == 0 or done == len(batches):
                changed = sum(1 for d in found.values() if d.get("changed"))
                print(f"[{time.time() - t0:7.1f}s] batch {done}/{len(batches)}: {changed} cards change, "
                      f"{len(problems)} problems", flush=True)
    return dict(sorted(found.items())), problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="panelrings", description=__doc__.split("\n")[0])
    ap.add_argument("--cards", action="store_true", help="measure which cards the panel-ring rules change")
    ap.add_argument("--apply", action="store_true", help="write panel_ring_cards.tsv")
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
    changed = {code: d for code, d in found.items() if d.get("changed")}
    panels = sum(1 for d in found.values() if d)
    print(f"{len(changed)} of {len(codes)} cards change ({panels} with a detail panel)")
    for code, d in changed.items():
        print(f"  {code}: rings {d['rings_before']} -> {d['rings_after']} ({','.join(d['rules'])})")
    for rule in RULES:
        print(f"  {rule}: {sum(1 for d in changed.values() if rule in d['rules'])} cards")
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
        write_cards(table_path(cfg), {c: {"code": c, "changes": ",".join(d["rules"] or RULES[:3]),
                                          "rings_before": d["rings_before"],
                                          "rings_after": d["rings_after"], "measured": today}
                                      for c, d in changed.items()})
        print(f"wrote {table_path(cfg)}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
