"""Commons files whose structured data says they depict a region's flag or coat of arms.

Approved 2026-10-18 by Jens Nordmark (@nordmarj) as one of three bulk sources for flags and emblems:
**files whose `depicts` (P180) names a region's flag or arms item (P163/P237), found by
`haswbstatement`, a join on ids**::

    uv run python -m src.commonsdepicts                 # every pair with no file on a layer; resumable
    uv run python -m src.commonsdepicts --offline       # the output again from the cache, nothing asked
    uv run python -m src.commonsdepicts --status
    uv run python -m src.commonsdepicts --item-statements    # the items read through api.php
    uv run python -m src.commonsdepicts --planned [TABLE] [--only ISO3 ...]   # a listing for planned units

For every card whose flag or emblem no asset layer fills (`--image-coverage`'s count: `assets.find_layered`
over ``[paths]``' layers) - undecided pairs first, then those only provisionally ruled, then the rest of
the ruled ones, since a file outranks a ruling:

1. the region's Wikidata item (``reports/wikidata.json``, one item joined, as the category walk joins
   it) and its ``P163`` (flag) and ``P237`` (coat of arms) items (`src.wikipedia.relations`);
2. Commons' search for ``haswbstatement:P180=<that item>`` in the File namespace, and for the region's
   own item with the generic flag (:data:`FLAG_ITEM`) or coat of arms (:data:`ARMS_ITEM`) item:
   ``haswbstatement:P180=<region> haswbstatement:P180=Q14660`` - a file depicting both;
3. each file's licence (``extmetadata``, as `src.commons.metadata` reads it), size and categories.

Every find then meets the category walk's refusals (`src.commons.judge_walk`: rejected files, the
capital's file, the country's own, another region's, files on a layer, looks, no licence, rulings,
open questions), and one more: a file already offered by the infobox scan or the category walk
(``already-offered``). **Nothing is staged and nothing downloaded.**

`data/commons_depicts/`: ``cache.jsonl`` (every answer, so a rerun asks nothing twice), ``finds.tsv``
(every find with its state), ``offers.tsv`` (:data:`OFFER_COLUMNS`: the finds still standing).

**Planned units** (`src/planned.py`) are no cards, so nothing is judged or offered for them. ``--planned``
reads each unit's item through `api.php` once - its flag and arms items and the files its own statements name
(``P41``, ``P94``, ``P158``) - runs the same searches and reads the same file listings into the same cache,
and writes ``planned_listing.tsv`` (:data:`LISTING_COLUMNS`), one row per unit, role and file, under the unit's
key. The cache is keyed by item, query and filename, never by a card's code, so the run for the card the unit
becomes finds every answer there and asks nothing twice.
"""

from __future__ import annotations

import argparse
import collections
import csv
import io
import sys
import time
from pathlib import Path

from . import commons, fotw
from . import datasets, inputs

ROOT = datasets.path("commons_depicts")
CACHE = "cache.jsonl"
FINDS = "finds.tsv"
OFFERS = "offers.tsv"
FIND_COLUMNS = ("code", "role", "file", "state", "detail", "licence", "credit", "via", "item", "query",
                "width", "height", "bytes", "mime", "categories", "pair", "layers")
OFFER_COLUMNS = ("code", "role", "file", "licence", "via", "item", "note")
FLAG_ITEM = "Q14660"           # flag
ARMS_ITEM = "Q14659"           # coat of arms
SEARCH_LIMIT = 50
PAUSE_SECONDS = 1.0
ALREADY_OFFERED = "already-offered"
PLANNED_LISTING = "planned_listing.tsv"
LISTING_COLUMNS = ("key", "country", "item", "role", "file", "via", "via_item", "query", "licence", "credit",
                   "width", "height", "bytes", "mime", "categories", "listed")
STATEMENTS = "statements"      # the cache kind of an item's own flag, arms and seal statements
UNDECIDED, PROVISIONAL, RULED = "undecided", "provisional", "ruled"
ROLE_OF = {"flag": "flag", "emblem": "arms"}           # the asset role -> the walk's role
VIA_ITEM = {"flag": "P163", "arms": "P237"}


def search_query(item: str, generic: str | None = None) -> str:
    """``haswbstatement:P180=<item>``, and the generic picture item beside it where given."""
    q = f"haswbstatement:P180={item}"
    return f"{q} haswbstatement:P180={generic}" if generic else q


def queries(region_item: str, relations: dict, role: str) -> list[tuple[str, str, str]]:
    """``[(query, via, item)]`` for one region and walk role (``flag`` or ``arms``)."""
    prop = VIA_ITEM[role]
    out = [(search_query(q), prop, q) for q in relations.get(prop, [])]
    out.append((search_query(region_item, FLAG_ITEM if role == "flag" else ARMS_ITEM),
                f"region+{'flag' if role == 'flag' else 'arms'}", region_item))
    return out


def search(query: str, session) -> list[str]:
    """Every File-namespace title Commons' search returns for `query`, without ``File:``."""
    params = {"action": "query", "format": "json", "list": "search", "srnamespace": "6",
              "srsearch": query, "srlimit": str(SEARCH_LIMIT), "srprop": ""}
    out = []
    while True:
        payload = commons._get(session, commons.API, params=params).json()
        out += [h["title"].split(":", 1)[1] for h in payload.get("query", {}).get("search", []) if ":" in h["title"]]
        time.sleep(PAUSE_SECONDS)
        more = payload.get("continue", {}).get("sroffset")
        if not more or len(out) >= 500:
            return out
        params = dict(params, sroffset=more)


def sizes(filenames, session) -> dict[str, dict]:
    """``filename -> {width, height, bytes, mime}`` from ``imageinfo``."""
    out = {}
    names = list(dict.fromkeys(filenames))
    for start in range(0, len(names), commons.METADATA_BATCH):
        batch = names[start:start + commons.METADATA_BATCH]
        payload = commons._get(session, commons.API, params={
            "action": "query", "format": "json", "titles": "|".join("File:" + n for n in batch),
            "prop": "imageinfo", "iiprop": "size|mime"}).json()
        norm = {n["to"]: n["from"] for n in payload.get("query", {}).get("normalized", [])}
        for page in payload.get("query", {}).get("pages", {}).values():
            title = norm.get(page.get("title", ""), page.get("title", ""))
            info = (page.get("imageinfo") or [{}])[0]
            out[title.split(":", 1)[-1]] = {"width": info.get("width", ""), "height": info.get("height", ""),
                                            "bytes": info.get("size", ""), "mime": info.get("mime", "")}
        time.sleep(PAUSE_SECONDS)
    return out


def offered_files(reports: Path) -> dict[tuple[str, str, str], str]:
    """``(code, walk role, normalised file) -> where`` for every standing offer of the infobox scan and the walk."""
    from .infobox import normalise

    out = {}
    for name, how in (("infobox_offers.tsv", "the infobox scan"), (commons.CATEGORY_OFFERS_FILE, "the category walk")):
        path = Path(reports) / name
        if not path.exists():
            continue
        for r in csv.DictReader(io.open(path, encoding="utf-8-sig", newline=""), delimiter="\t"):
            if r.get("state") == "offer" and r.get("file"):
                role = "arms" if r.get("role") in ("arms", "emblem", "seal") else r.get("role", "")
                out[(r.get("code", ""), role, normalise(r["file"]))] = how
    return out


def mark_offered(rows: list[dict], offered: dict) -> list[dict]:
    from .infobox import normalise

    for row in rows:
        where = offered.get((row["code"], row["role"], normalise(row["file"])))
        if where and row["state"] == commons.WALK_OFFER:
            row["state"], row["detail"] = ALREADY_OFFERED, f"already offered by {where}"
    return rows


def pairs_to_ask(cfg) -> tuple[list[tuple[str, str, str]], dict, dict, list]:
    """``([(code, walk role, standing)], held, tables, layers)``: every pair no layer fills, undecided first."""
    from . import assets as assets_mod
    from . import cli, noimage

    layers = cfg.asset_layers
    tables = {Path(d): assets_mod.load_attribution(d) for d in layers}
    table = noimage.table_path(cfg.notes_file)
    ruled = noimage.load(table)
    provisional = {(r.get("code", r.get("\ufeffcode", "")), r.get("role", "")) for r in fotw.read_rows(table)
                   if (r.get("#note") or "").strip().lower().startswith("provisional")} if table else set()
    held, pairs = {}, []
    for code in cli._image_regions(cfg):
        held[code] = assets_mod.find_layered(layers, code, tables)
        have = {role for role, _, _ in held[code]}
        for asset_role, role in ROLE_OF.items():
            if asset_role in have:
                continue
            standing = (UNDECIDED if (code, asset_role) not in ruled else
                        PROVISIONAL if (code, asset_role) in provisional else RULED)
            pairs.append((code, role, standing))
    order = {UNDECIDED: 0, PROVISIONAL: 1, RULED: 2}
    return sorted(pairs, key=lambda p: (order[p[2]], p[0], p[1])), held, tables, layers


def items_for(cfg, codes, stored=()) -> dict[str, str]:
    """``code -> its one Wikidata item``, joined as the category walk joins it (the report's `external` alias).

    A missing report is refused, and one that has lost a region of ``stored``, those the tables hold finds for."""
    from . import wikidata

    records = {r.code: r for r in wikidata.require_report(cfg.reports_dir)}
    by_external = collections.defaultdict(list)
    for record in records.values():
        by_external[str(record.external)].append(record.code)
    out = {}
    for code in codes:
        key = code if code in records else (by_external[code][0] if len(by_external.get(code, ())) == 1 else code)
        items = tuple(getattr(records.get(key), "item", ()) or ())
        if len(items) == 1:
            out[code] = items[0]
    wikidata.require_codes(cfg.reports_dir, records, [c for c in codes if c in stored and c not in out])
    return out


def evidence_for(cfg, codes, held, tables, layers, names, cache):
    """The category walk's `WalkEvidence`, built exactly as `geo-deck --commons-categories` builds it."""
    from . import cli
    from . import english as en
    from . import infobox as infobox_mod
    from . import noimage, notedata
    from .boundaries import BoundaryStore
    from urllib.parse import unquote

    try:
        entered = notedata.load(cfg.notes_file, BoundaryStore.from_config(cfg).alpha2_to_alpha3())
    except notedata.NoteDataError:
        entered = notedata.EMPTY
    codes = sorted(codes)
    pages = cli._english_pages(set(codes))
    capital_pages = cli._capital_pages(set(codes))
    vocab = en.vocabulary(notedata.load_types(cfg.types_file))
    native = notedata.load_type_words(notedata.type_words_path(cfg.types_file))
    rejected = set()
    for code, role, name in infobox_mod.rejected_files(
            infobox_mod.table_path(cfg.notes_file), datasets.path("commons") / infobox_mod.REJECTED_FILE):
        rejected.add((code, "arms" if role == "seal" else role, name))
    choices_path = Path(cfg.notes_file).with_name(commons.CHOICES_FILE)
    on_card = {}
    for code in codes:
        for role, _, path in held.get(code, ()):
            url = tables.get(Path(path).parent, {}).get(Path(path).name, {}).get("source", "")
            if "File:" in url:
                on_card.setdefault((code, "flag" if role == "flag" else "arms"), infobox_mod.normalise(
                    unquote(url.rsplit("File:", 1)[-1]).replace("_", " ")))
    countries = {notedata.country_of(c) for c in codes}
    return commons.WalkEvidence(
        rejected=rejected,
        chosen={key: value[0] for key, value in commons.load_choices(choices_path).items()},
        file_categories={n: cache.get("categories", n, []) for n in names},
        licences={n: cache.get("meta", n, {}) for n in names},
        capital_files=cli._capital_files(capital_pages, pages),
        capitals={code: infobox_mod.capital_names((entered.for_code(code) or {}).get("capitalEng", ""))
                  for code in codes},
        regions=cli._region_names(cfg, codes, entered), is_type=vocab.is_type,
        native={code: tuple(notedata.type_words_for(native, notedata.country_of(code))) for code in codes},
        own=cli._own_files(cfg, set(codes)), coextensive=cli._coextensive(pages, capital_pages),
        used=cli._files_in_use(layers, tables), on_card=on_card,
        national=cli._national_evidence(cfg, countries, cli._english_pages(countries), layers, tables),
        filled={code: {role for role, _, _ in held.get(code, ())} for code in codes},
        ruled=set(noimage.load(noimage.table_path(cfg.notes_file))), asked=cli._asked_roles(cfg))


def item_relations(items, session=None) -> dict[str, dict[str, list[str]]]:
    """``item -> {P163: [flag items], P237: [arms items]}`` through Wikidata's `api.php`
    (`commons.read_entities`), the values of each property's best rank, as the query service's
    truthy statements give them."""
    return relations_in(commons.read_entities(items, "claims", session))


def relations_in(entities: dict[str, dict]) -> dict[str, dict[str, list[str]]]:
    """`item_relations` of entities already read."""
    out: dict[str, dict[str, list[str]]] = {}
    for q, entity in entities.items():
        out[q] = {}
        for prop in VIA_ITEM.values():
            claims = [c for c in entity.get("claims", {}).get(prop, ())
                      if c.get("rank") != "deprecated" and c.get("mainsnak", {}).get("snaktype") == "value"]
            if any(c.get("rank") == "preferred" for c in claims):
                claims = [c for c in claims if c.get("rank") == "preferred"]
            values = [str(c["mainsnak"].get("datavalue", {}).get("value", {}).get("id", "")) for c in claims]
            out[q][prop] = list(dict.fromkeys(v for v in values if v.startswith("Q")))
    return out


def run(cfg, root: Path = ROOT, offline: bool = False, log=print,
        item_statements: bool = False) -> collections.Counter:
    from . import wikipedia

    root = Path(root)
    pairs, held, tables, layers = pairs_to_ask(cfg)
    codes = sorted({c for c, _, _ in pairs})
    item_of = items_for(cfg, codes, {r["code"] for r in fotw.read_rows(root / FINDS)})
    cache = commons.WalkCache(root / CACHE)
    log(f"{len(pairs)} pairs over {len(codes)} regions; {len(item_of)} with one Wikidata item")
    session = None if offline else commons.requests.Session()
    wanted = sorted({q for q in item_of.values() if not cache.has("rel", q)})
    if wanted and not offline:
        log(f"reading P163 and P237 of {len(wanted)} items...")
        found = item_relations(wanted, session) if item_statements else wikipedia.relations(session, wanted)
        for q in wanted:
            rel = found.get(q, {})
            cache.put("rel", q, {"P163": list(rel.get("P163", [])), "P237": list(rel.get("P237", []))})
    finds, standing = [], {}
    for n, (code, role, how) in enumerate(pairs, 1):
        standing[(code, role)] = how
        item = item_of.get(code)
        if not item:
            continue
        for query, via, q in queries(item, cache.get("rel", item, {}) or {}, role):
            if not cache.has("search", query):
                if offline:
                    continue
                cache.put("search", query, search(query, session))
            for name in cache.get("search", query, []):
                finds.append((commons.CategoryFind(code, role, name, query, q, via, 0), q, query))
        if n % 200 == 0:
            log(f"  {n}/{len(pairs)} pairs searched; {len(finds)} finds")
    names = sorted({f.filename for f, _, _ in finds})
    if not offline:
        for kind, ask in (("categories", lambda b: commons.categories(b, session)),
                          ("meta", lambda b: commons.metadata(b, session, fallback=False)),
                          ("size", lambda b: sizes(b, session))):
            missing = [x for x in names if not cache.has(kind, x)]
            if missing:
                log(f"reading {kind} for {len(missing)} files...")
            for start in range(0, len(missing), commons.METADATA_BATCH):
                batch = missing[start:start + commons.METADATA_BATCH]
                answer = ask(batch)
                for x in batch:
                    cache.put(kind, x, answer.get(x, [] if kind == "categories" else {}))
    evidence = evidence_for(cfg, {f.code for f, _, _ in finds}, held, tables, layers, names, cache)
    judged = commons.judge_walk([f for f, _, _ in finds], evidence)
    rows = mark_offered(judged, offered_files(Path(cfg.reports_dir)))
    query_of = {(f.code, f.role, f.filename): (q, query) for f, q, query in finds}
    from .infobox import normalise

    by_norm = {(c, r, normalise(fn)): v for (c, r, fn), v in query_of.items()}
    out = []
    for r in rows:
        q, query = by_norm.get((r["code"], r["role"], r["file"]), ("", ""))
        size = cache.get("size", r["file"], {}) or {}
        out.append({**r, "item": q, "query": query, "width": size.get("width", ""), "height": size.get("height", ""),
                    "bytes": size.get("bytes", ""), "mime": size.get("mime", ""),
                    "categories": "; ".join(c.removeprefix("Category:") for c in
                                            (cache.get("categories", r["file"], []) or [])[:8]),
                    "pair": standing.get((r["code"], r["role"]), ""),
                    "layers": ";".join(f"{a}{o}" for a, o, _ in held.get(r["code"], ()))})
    for r in out:     # a provisional ruling is outranked by any file found later (ruled 2026-10-06)
        if r["pair"] == PROVISIONAL and r["state"] == commons.WALK_RULED:
            r["state"], r["detail"] = commons.WALK_OFFER, "ruled provisionally empty; a file outranks it"
    write(root, out)
    return collections.Counter((r["pair"], r["state"]) for r in out)


def run_planned(units, root: Path = ROOT, offline: bool = False, log=print, session=None,
                today: str | None = None) -> collections.Counter:
    """List what Commons holds for planned units (`src/planned.py`), into the cache and
    ``planned_listing.tsv``; nothing is judged, offered, staged or downloaded.

    One `wbgetentities` request per :data:`commons.ENTITY_BATCH` items gives each item's flag and arms items
    (cached as ``rel``, as `run` caches them) and its own picture statements (cached as :data:`STATEMENTS`);
    then `run`'s searches and file listings, each cached under the key `run` reads. The listing's rows of units
    outside ``units`` stay as they stood."""
    import datetime as dt

    root = Path(root)
    today = today or dt.date.today().isoformat()
    cache = commons.WalkCache(root / CACHE)
    if not offline:
        session = session or commons.requests.Session()
    wanted = sorted({u.item for u in units if not (cache.has("rel", u.item) and cache.has(STATEMENTS, u.item))})
    if wanted and not offline:
        log(f"reading the statements of {len(wanted)} items...")
        entities = commons.read_entities(wanted, "claims", session)
        found = relations_in(entities)
        prop_of = {role: prop for prop, role in commons.STATEMENT_ROLES.items()}
        for q in wanted:
            rel = found.get(q, {})
            cache.put("rel", q, {"P163": list(rel.get("P163", [])), "P237": list(rel.get("P237", []))})
            cache.put(STATEMENTS, q, [[prop_of[s.role], s.role, s.filename, s.rank, s.start, s.end]
                                      for s in commons.entity_statements(entities.get(q, {}))])
    listed: list[dict] = []
    for n, u in enumerate(units, 1):
        base = {"key": u.key, "country": u.country, "item": u.item}
        for prop, role, filename, *_ in cache.get(STATEMENTS, u.item, []) or []:
            listed.append({**base, "role": role, "file": filename.replace("_", " "), "via": prop, "via_item": u.item,
                           "query": ""})
        for role in ("flag", "arms"):
            for query, via, q in queries(u.item, cache.get("rel", u.item, {}) or {}, role):
                if not cache.has("search", query):
                    if offline:
                        continue
                    cache.put("search", query, search(query, session))
                for name in cache.get("search", query, []):
                    listed.append({**base, "role": role, "file": name, "via": via, "via_item": q, "query": query})
        if n % 100 == 0:
            log(f"  {n}/{len(units)} units searched; {len(listed)} files listed")
    names = sorted({r["file"] for r in listed})
    if not offline:
        for kind, ask in (("categories", lambda b: commons.categories(b, session)),
                          ("meta", lambda b: commons.metadata(b, session, fallback=False)),
                          ("size", lambda b: sizes(b, session))):
            missing = [x for x in names if not cache.has(kind, x)]
            if missing:
                log(f"reading {kind} for {len(missing)} files...")
            for start in range(0, len(missing), commons.METADATA_BATCH):
                batch = missing[start:start + commons.METADATA_BATCH]
                answer = ask(batch)
                for x in batch:
                    cache.put(kind, x, answer.get(x, [] if kind == "categories" else {}))
    path = root / PLANNED_LISTING
    previous = fotw.read_rows(path) if path.exists() else []
    first = {(r["item"], r["role"], r["file"], r["via"], r["via_item"]): r["listed"] for r in previous}
    mine = {u.key for u in units} | {u.item for u in units}
    rows, seen = [r for r in previous if r["key"] not in mine and r["item"] not in mine], set()
    for r in listed:
        ident = (r["item"], r["role"], r["file"], r["via"], r["via_item"])
        if ident in seen:
            continue
        seen.add(ident)
        meta, size = cache.get("meta", r["file"], {}) or {}, cache.get("size", r["file"], {}) or {}
        rows.append({**r, "licence": meta.get("licence", ""), "credit": meta.get("credit", ""),
                     "width": size.get("width", ""), "height": size.get("height", ""), "bytes": size.get("bytes", ""),
                     "mime": size.get("mime", ""),
                     "categories": "; ".join(c.removeprefix("Category:") for c in
                                             (cache.get("categories", r["file"], []) or [])[:8]),
                     "listed": first.get(ident, today)})
    rows.sort(key=lambda r: (r["country"], r["key"], r["role"], r["via"], r["file"]))
    fotw.write_rows(path, LISTING_COLUMNS, rows)
    return collections.Counter((r["country"], r["role"]) for r in rows if r["key"] in mine)


def planned_status(root: Path = ROOT) -> str:
    path = Path(root) / PLANNED_LISTING
    rows = fotw.read_rows(path) if path.exists() else []
    lines = [f"{len(rows)} files listed for {len({r['key'] for r in rows})} planned units in {Path(root).as_posix()}"]
    lines += [f"  {n:5d} {c} {role}" for (c, role), n in sorted(collections.Counter(
        (r["country"], r["role"]) for r in rows).items())]
    return "\n".join(lines)


def write(root: Path, rows: list[dict]) -> None:
    rows = sorted(rows, key=lambda r: (r["code"], r["role"], r["state"] != commons.WALK_OFFER, r["file"]))
    fotw.write_rows(Path(root) / FINDS, FIND_COLUMNS, rows)
    offers = []
    for r in rows:
        if r["state"] != commons.WALK_OFFER:
            continue
        note = "; ".join(x for x in (
            f"pair {r['pair']}", f"{r['width']}x{r['height']} {r['mime']} {r['bytes']} bytes" if r["width"] else "",
            r["detail"], f"rivals {r['rivals']}" if r.get("rivals", 0) > 1 else "",
            f"categories: {r['categories']}" if r["categories"] else "") if x)
        offers.append({"code": r["code"], "role": r["role"], "file": r["file"], "licence": r["licence"],
                       "via": r["via"], "item": r["item"], "note": note})
    fotw.write_rows(Path(root) / OFFERS, OFFER_COLUMNS, offers)


def status(root: Path = ROOT) -> str:
    rows = fotw.read_rows(Path(root) / FINDS)
    lines = [f"{len(rows)} finds in {Path(root).as_posix()}"]
    lines += [f"  {n:5d} {p:<11} {s}" for (p, s), n in sorted(collections.Counter(
        (r["pair"], r["state"]) for r in rows).items())]
    offers = fotw.read_rows(Path(root) / OFFERS)
    lines.append(f"  {len(offers)} offers over {len({(r['code'], r['role']) for r in offers})} pairs")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.commonsdepicts", description=__doc__.split("\n\n")[0])
    ap.add_argument("--config", type=datasets.resolve, default=Path("config.toml"))
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--item-statements", action="store_true",
                    help="read each item's P163 and P237 through api.php, not the query service")
    ap.add_argument("--root", type=datasets.resolve, default=ROOT)
    ap.add_argument("--planned", nargs="?", const="", metavar="TABLE",
                    help="list what Commons holds for the planned second-level units (second_level_planned.tsv, or "
                         "TABLE) into the cache and planned_listing.tsv; nothing is judged or offered")
    ap.add_argument("--only", nargs="*", help="with --planned: these countries, codes or items of the table")
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    if args.planned is not None:
        from . import planned

        if not args.status:
            units = planned.units_for(datasets.resolve(args.planned) if args.planned else None, args.only)
            counts = run_planned(units, args.root, args.offline, log=lambda m: print(f"{fotw._now()} {m}", flush=True))
            for (country, role), n in sorted(counts.items()):
                print(f"  {n:5d} {country} {role}")
        print(planned_status(args.root))
        return 0
    if args.status:
        print(status(args.root))
        return 0
    from .config import RunConfig

    try:
        counts = run(RunConfig.load(args.config), args.root, args.offline,
                     log=lambda m: print(f"{fotw._now()} {m}", flush=True), item_statements=args.item_statements)
    except inputs.ReportMissing as exc:
        return inputs.refused(exc)
    for (pair, state), n in sorted(counts.items()):
        print(f"  {n:5d} {pair:<11} {state}")
    print(status(args.root))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
