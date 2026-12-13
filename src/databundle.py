"""What every dataset says about a row, as lines a reader can quote and cite as ``data:<16 hex>``.

A reading of a row weighs **the totality of the evidence** (ruled 2026-09-26 by Jens Nordmark
(@nordmarj)): not only the stored Wikipedia pages but what the boundary datasets, the ISO register,
Wikidata and Overture say about the unit, all of which already sit in ``reports/`` and ``data/``.
This module puts it beside the row in two steps:

1. :func:`lines_for` assembles, for one code, one line per statement a source makes -
   ``CODE | SOURCE (edition) | statement``, values in backticks. **Joined by code or geometry,
   never by name** (a name join is how a wrong value gets written): a dataset's unit is
   the one ``reports/connections.json`` says draws the same ground (`same` / `redrawn`), the ISO
   register is asked for the codes those joins reach, Wikidata's record is the one joined on the
   code. Where a report is missing or a row has no join it says so in a line of its own - *"no
   Overture unit draws this ground"* - because silence reads as "nothing to see".
2. :func:`freeze` writes a batch's lines into ``data/evidence/<16 hex>.json``, named by the first
   16 hex digits of the SHA-256 of the text, exactly as :mod:`src.snapshot` names a web page. A
   reader cites ``data:<16 hex>`` and quotes a line; `--apply-reading` resolves the cite and checks
   the quote against the frozen text (:func:`src.reading.pages_for`). **The hash pins the version**,
   so a cite stays checkable after the reports are regenerated: the new bundle is a new file.

**Source values only, never what the notes said.** Several reports carry the notes' own value at the
time they ran - ``ours``, ``typed``, a verdict comparing a source with ours. Those are left out: in a
real pass they are stale echoes of the cell the reader is already shown, and in a calibration run
they would leak the answer key past the planted errors. What remains is what a source says.

**No source is the authority**, and each line is labelled with its source and edition so a reader
can weigh it: every one of them has a measured defect - GADM's 32-character
truncation and romanisations, Natural Earth's shuffled codes and stale tiers, geoBoundaries' stale
Estonian set, Overture's pre-merger capitals, Wikidata's `P31` answering another question.

Stored under ``data/``, never committed, like the mirror and the web store.
"""

from __future__ import annotations

import collections
import csv
import functools
import hashlib
import io
import json
import os
import re
from datetime import date, datetime, timezone
from pathlib import Path

from . import connections as connections_mod
from . import notedata
from . import datasets

DATA = datasets.path("evidence")
INDEX = "index.tsv"
INDEX_COLUMNS = ("sha", "created", "scope", "why", "lines")
SHA_DIGITS = 16
DATA_CITE = re.compile(r"^data:([0-9a-f]{16})$")

REPORTS = Path("reports")
PRONUNCIATION = datasets.path("wikidata/pronunciation")
COMMONS_STORE = datasets.path("commons_store")

DATASET_NAMES = {"gadm": "GADM", "ne": "Natural Earth", "gb": "geoBoundaries", "ovt": "Overture",
                 "cod": "COD-AB", "wb": "World Bank"}
# wikidata.json's keys, as the property a reader knows them by.
WIKIDATA_KEYS = {
    "item": "item", "external": "joined on", "status": "P31 instance of", "capital": "P36 capital",
    "parent": "P131 located in", "official": "P1448 official name", "native": "P1705 native label",
    "language": "P37 official language", "area": "P2046 area (amount, unit item, qualifiers)",
    "population": "P1082 population", "elevation": "P2044 elevation (amount unit)",
    "borders": "P47 shares border with", "highest": "P610 highest point", "waters": "P206 located next to water",
    "flag": "P41 flag image", "arms": "P94 coat of arms image",
}
SEP = " | "


# ---------------------------------------------------------------------------- the frozen store

def _one_line(text) -> str:
    return " ".join(str(text or "").split())


def text_of(lines: list[str]) -> str:
    return "\n".join(_one_line(l) for l in lines) + "\n"


def sha_of(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:SHA_DIGITS]


def freeze(lines: list[str], scope: str, why: str, root: Path = DATA,
           now: str | None = None) -> str:
    """Write the lines into the store if they are not there yet, and return the bundle's hash.

    Idempotent on content: the same lines are the same file, and a bundle already stored is never
    rewritten, so its ``created`` stays the day it was first read.
    """
    text = text_of(lines)
    sha = sha_of(text)
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{sha}.json"
    if path.exists():
        return sha
    now = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    record = {"sha": sha, "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
              "created": now, "scope": scope, "why": why, "text": text}
    partial = path.with_suffix(".json.part")
    partial.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    partial.replace(path)
    new = not (root / INDEX).exists()
    with io.open(root / INDEX, "a", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        if new:
            writer.writerow(INDEX_COLUMNS)
        writer.writerow([sha, now, _one_line(scope), _one_line(why), str(text.count("\n"))])
    return sha


def load(sha: str, root: Path = DATA) -> dict | None:
    """A frozen bundle's record - ``text``, ``scope``, ``created`` - or None. The text is checked
    against its name, so a bundle edited after it was frozen does not resolve."""
    path = Path(root) / f"{sha}.json"
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if sha_of(record.get("text", "")) != sha:
        return None
    return record


# ---------------------------------------------------------------------------- the reports

def _written(path: Path) -> str:
    try:
        return date.fromtimestamp(os.stat(path).st_mtime).isoformat()
    except OSError:
        return "?"


class Reports:
    """The reports a row's evidence is read from, each loaded once and indexed by code.

    Every path is an argument so a test can build a small world; a report that is not on disk is
    ``None`` and its lines say so.
    """

    def __init__(self, reports: Path = REPORTS, pronunciation: Path = PRONUNCIATION,
                 commons_store: Path = COMMONS_STORE) -> None:
        self.reports = Path(reports)
        self.pronunciation_dir = Path(pronunciation)
        self.commons_store_dir = Path(commons_store)

    def _json(self, name: str):
        path = self.reports / name
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def label(self, name: str) -> str:
        return f"reports/{name}, written {_written(self.reports / name)}"

    @functools.cached_property
    def connections(self):
        return self._json(connections_mod.REPORT)

    @functools.cached_property
    def wikidata(self) -> dict[str, list[dict]] | None:
        data = self._json("wikidata.json")
        if data is None:
            return None
        out: dict[str, list[dict]] = collections.defaultdict(list)
        for rec in data.get("records", []):
            out[rec.get("code", "")].append(rec)
        return out

    def _rows(self, name: str, key: str = "rows") -> dict[str, list[dict]] | None:
        data = self._json(name)
        if data is None:
            return None
        out: dict[str, list[dict]] = collections.defaultdict(list)
        for row in data.get(key, []):
            out[row.get("code", "")].append(row)
        return out

    @functools.cached_property
    def capitals(self):
        return self._rows("capitals.json")

    @functools.cached_property
    def crosscheck(self):
        return self._rows("crosscheck.json")

    @functools.cached_property
    def english(self):
        return self._rows("english.json")

    @functools.cached_property
    def english_release(self) -> str:
        data = self._json("english.json") or {}
        return str(data.get("release", ""))

    @functools.cached_property
    def native(self):
        return self._rows("native.json")

    @functools.cached_property
    def capital_native(self):
        return self._rows("capital_native.json")

    def _tsv(self, path: Path, code_column: str = "code") -> dict[str, list[dict]] | None:
        if not path.exists():
            return None
        with io.open(path, encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle, delimiter="\t"))
        out: dict[str, list[dict]] = collections.defaultdict(list)
        for row in rows:
            out[(row.get(code_column) or "").strip()].append(row)
        return out

    @functools.cached_property
    def infobox_offers(self):
        return self._tsv(self.reports / "infobox_offers.tsv")

    @functools.cached_property
    def commons_store(self):
        return self._tsv(self.commons_store_dir / "index.tsv")

    @functools.cached_property
    def pronunciation(self) -> dict[str, list[tuple[str, dict]]] | None:
        path = self.pronunciation_dir / "items.jsonl"
        if not path.exists():
            return None
        out: dict[str, list[tuple[str, dict]]] = collections.defaultdict(list)
        with io.open(path, encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                item = json.loads(line)
                for link in item.get("codes", []):
                    out[link.get("code", "")].append((link.get("role", ""), item))
        return out


# ---------------------------------------------------------------------------- one row

def _q(value) -> str:
    """A value in backticks, one line, with no backtick inside to break the quoting."""
    return "`" + _one_line(value).replace("`", "'") + "`"


def _qs(values) -> str:
    return "; ".join(_q(v) for v in values if str(v).strip()) or "none"


def level(code: str) -> int:
    return 0 if ("." not in code and "-" not in code) else 1


def _edition(country: dict, dataset: str) -> str:
    ed = (country.get("editions") or {}).get(dataset) or {}
    if "release" in ed:
        return f"release {ed['release']}"
    if "version" in ed:
        return f"version {ed['version']}" + (f", {ed['edition']}" if ed.get("edition") else "")
    if "edition" in ed:
        return f"edition {ed['edition']}"
    if "file" in ed:
        return f"file {ed['file']}"
    return "edition not recorded"


def _ds(country: dict, dataset: str) -> str:
    return f"{DATASET_NAMES.get(dataset, dataset)} ({_edition(country, dataset)})"


def _unit_words(entry: dict) -> str:
    parts = []
    if entry.get("name"):
        parts.append(f"named {_q(entry['name'])}")
    if entry.get("iso"):
        parts.append(f"ISO {_q(entry['iso'])} ({entry.get('iso_status', '')})")
    if entry.get("type"):
        parts.append(f"type {_q(entry['type'])}")
    if entry.get("type_local"):
        parts.append(f"local type {_q(entry['type_local'])}")
    if entry.get("type_repaired"):
        parts.append(f"type as repaired {_q(entry['type_repaired'])}")
    if entry.get("type_variants"):
        parts.append(f"type variants {_qs(entry['type_variants'])}")
    return ", ".join(parts) or "no attributes recorded"


def joined_units(code: str, reports: Reports) -> tuple[str, list[tuple[str, str, dict, str]], list[str]]:
    """``(deck dataset, [(dataset, unit, entry, how)], lines)`` - every dataset's unit that draws the
    ground of our code, by code (the deck's own unit) or by geometry (``same`` / ``redrawn``)."""
    conn = reports.connections
    label = reports.label(connections_mod.REPORT)
    if level(code) == 0:
        return "", [], [f"{code}{SEP}connections ({label}){SEP}not applicable: a country card; the "
                        f"geometry comparison is between first-level units"]
    if conn is None:
        return "", [], [f"{code}{SEP}connections{SEP}reports/connections.json is not on disk"]
    iso3 = notedata.country_of(code)
    country = conn.get("countries", {}).get(iso3)
    if country is None:
        return "", [], [f"{code}{SEP}connections ({label}){SEP}no entry for {iso3}"]
    deck = country.get("deck_source", "")
    units = country.get("units", {})
    unit, status = connections_mod.unit_status(conn, iso3, deck, code)
    lines, joined = [], []
    if unit is None:
        lines.append(f"{code}{SEP}{_ds(country, deck)}, the dataset this card is drawn from{SEP}"
                     f"no unit of the comparison is keyed on this code ({status})")
        return deck, joined, lines
    entry = units.get(deck, {}).get(unit, {})
    joined.append((deck, unit, entry, "the dataset this card is drawn from"))
    lines.append(f"{code}{SEP}{_ds(country, deck)}, the dataset this card is drawn from{SEP}unit "
                 f"{_q(unit)} {_unit_words(entry)}")
    missing = country.get("missing", {})
    for other in connections_mod.DATASETS:
        if other == deck:
            continue
        where = f"{code}{SEP}{_ds(country, other)}{SEP}"
        if other in missing:
            m = missing[other]
            lines.append(where + f"no unit to compare: {m.get('reason', '')}: {_one_line(m.get('detail', ''))}")
            continue
        if other not in units:
            lines.append(where + "not in the comparison for this country")
            continue
        to = entry.get("to", {}).get(other)
        if not to:
            lines.append(where + "not compared with the deck's unit")
            continue
        best, share, back, verdict = to
        if verdict in connections_mod.DRAWS_THE_SAME and best:
            theirs = units[other].get(best, {})
            joined.append((other, best, theirs, verdict))
            lines.append(where + f"draws the same ground ({verdict}, shares {share} / {back}): unit "
                         f"{_q(best)} {_unit_words(theirs)}")
        else:
            theirs = units[other].get(best, {}) if best else {}
            overlap = (f"; its largest overlap is {_q(best)} {_q(theirs.get('name', ''))} at "
                       f"{share} / {back}, verdict {verdict}") if best else ""
            lines.append(where + f"no {DATASET_NAMES.get(other, other)} unit draws this ground{overlap}")
    return deck, joined, lines


def register_lines(code: str, joined, reports: Reports) -> tuple[list[str], list[str]]:
    """The ISO 3166-2 register's category for every code that reaches this unit by code or by a
    geometry join, and the categories themselves (for the signature)."""
    import pycountry

    from . import iso3166_2

    iso3 = notedata.country_of(code)
    reach: dict[str, str] = {}
    if re.match(r"^[A-Z]{2}-", code):
        reach[code] = "the card's own code"
    for dataset, unit, entry, how in joined:
        iso = entry.get("iso") or ""
        if iso and iso not in reach:
            reach[iso] = f"{DATASET_NAMES.get(dataset, dataset)}'s unit {unit} ({how})"
    edition = f"pycountry {getattr(pycountry, '__version__', '?')}"
    if level(code) == 0:
        return [], []
    if not reach:
        return [f"{code}{SEP}ISO 3166-2 register ({edition}){SEP}no ISO 3166-2 code reaches this unit "
                f"by code or geometry"], []
    lines, cats = [], []
    for iso, how in reach.items():
        cat = iso3166_2.category(iso, iso3)
        sub = pycountry.subdivisions.get(code=iso)
        name = f", name {_q(sub.name)}" if sub is not None else ""
        if cat:
            cats.append(cat)
            lines.append(f"{code}{SEP}ISO 3166-2 register ({edition}){SEP}{_q(iso)} category {_q(cat)}"
                         f"{name}, reached through {how}")
        else:
            lines.append(f"{code}{SEP}ISO 3166-2 register ({edition}){SEP}holds no category for "
                         f"{_q(iso)}, reached through {how}")
    return lines, sorted(set(cats))


def wikidata_lines(code: str, reports: Reports) -> list[str]:
    if reports.wikidata is None:
        return [f"{code}{SEP}Wikidata{SEP}reports/wikidata.json is not on disk"]
    label = reports.label("wikidata.json")
    recs = reports.wikidata.get(code, [])
    if not recs:
        return [f"{code}{SEP}Wikidata ({label}){SEP}no item joined to this code"]
    out = []
    for rec in recs:
        item = " ".join(rec.get("item") or []) or "?"
        for key, what in WIKIDATA_KEYS.items():
            if key == "item":
                continue
            values = rec.get(key)
            if isinstance(values, str):
                values = [values]
            if values:
                out.append(f"{code}{SEP}Wikidata {item} ({label}){SEP}{what}: {_qs(values)}")
        for key in sorted(set(rec) - set(WIKIDATA_KEYS) - {"code"}):
            values = rec.get(key)
            if values:
                values = values if isinstance(values, list) else [values]
                out.append(f"{code}{SEP}Wikidata {item} ({label}){SEP}{key}: {_qs(values)}")
    return out


def _lonlat(point) -> str:
    try:
        return f"({float(point[0]):.4f}, {float(point[1]):.4f})"
    except (TypeError, ValueError, IndexError):
        return "(no position)"


def capital_lines(code: str, reports: Reports) -> list[str]:
    if reports.capitals is None:
        return [f"{code}{SEP}capitals{SEP}reports/capitals.json is not on disk"]
    label = reports.label("capitals.json")
    rows = reports.capitals.get(code, [])
    if not rows:
        return [f"{code}{SEP}capitals ({label}){SEP}no row for this code"]
    out = []
    for row in rows:
        ne = row.get("natural_earth_points") or []
        if ne:
            for name, lon, lat in ne:
                out.append(f"{code}{SEP}Natural Earth populated place inside the polygon ({label}){SEP}"
                           f"{_q(name)} at {_lonlat((lon, lat))}")
        else:
            out.append(f"{code}{SEP}Natural Earth populated places ({label}){SEP}none inside the polygon")
        wd = row.get("wikidata") or []
        out.append(f"{code}{SEP}Wikidata P36 capital ({label}){SEP}{_qs(wd)}")
        ovt = row.get("overture_points") or []
        join = row.get("overture_join", "")
        regions = " ".join(row.get("overture_ids") or []) or "none"
        if ovt:
            for division, name, lon, lat in ovt:
                out.append(f"{code}{SEP}Overture capital division {division} (region {regions}, joined "
                           f"{join}; {label}){SEP}{_q(name)} at {_lonlat((lon, lat))}")
        else:
            out.append(f"{code}{SEP}Overture ({label}){SEP}no capital division "
                       f"(region {regions}, joined {join or 'not at all'})")
        for d in row.get("distances") or []:
            out.append(f"{code}{SEP}capital positions ({label}){SEP}Natural Earth {_q(d.get('natural_earth'))} "
                       f"is {d.get('metres')} m from Overture {_q(d.get('overture'))} ({d.get('overture_id', '')})")
        decision = row.get("decision") or {}
        if decision.get("agreeing") or decision.get("dissenting"):
            out.append(f"{code}{SEP}capital sources compared ({label}){SEP}agreeing: "
                       f"{', '.join(decision.get('agreeing') or []) or 'none'}; dissenting: "
                       f"{', '.join(decision.get('dissenting') or []) or 'none'}; the agreed name "
                       f"{_q(decision.get('value', ''))}")
    return out


def crosscheck_lines(code: str, reports: Reports) -> list[str]:
    if reports.crosscheck is None:
        return [f"{code}{SEP}crosscheck{SEP}reports/crosscheck.json is not on disk"]
    label = reports.label("crosscheck.json")
    rows = reports.crosscheck.get(code, [])
    what = {"admin": "Wikidata P131 parent", "placeOri": "Wikidata P1705 native label"}
    out = [f"{code}{SEP}{what.get(r.get('field'), r.get('field'))} ({label}){SEP}{_qs(r.get('wikidata') or [])}"
           for r in rows]
    return out or [f"{code}{SEP}crosscheck ({label}){SEP}no row for this code"]


def english_lines(code: str, reports: Reports) -> list[str]:
    if reports.english is None:
        return [f"{code}{SEP}English names{SEP}reports/english.json is not on disk"]
    label = reports.label("english.json")
    rows = reports.english.get(code, [])
    if not rows:
        return [f"{code}{SEP}English names ({label}){SEP}no row for this code"]
    out = []
    for row in rows:
        items = " ".join(row.get("items") or [])
        out.append(f"{code}{SEP}Wikidata English label {items} ({label}){SEP}{_qs(row.get('labels') or [])}")
        out.append(f"{code}{SEP}English Wikipedia title ({label}){SEP}{_qs(row.get('titles') or [])}")
        for d in row.get("divisions") or []:
            out.append(f"{code}{SEP}Overture division {d.get('id', '')} (release "
                       f"{reports.english_release or '?'}, joined {row.get('overture_join', '')}; {label}){SEP}"
                       f"English {_q(d.get('english', ''))}, primary {_q(d.get('primary', ''))}, item "
                       f"{d.get('wikidata', '') or 'none'}")
        if not row.get("divisions"):
            out.append(f"{code}{SEP}Overture ({label}){SEP}no division joined "
                       f"({row.get('overture_join', '') or 'no join'})")
    return out


def native_lines(code: str, reports: Reports) -> list[str]:
    out = []
    if reports.native is None:
        out.append(f"{code}{SEP}native name fill{SEP}reports/native.json is not on disk")
    else:
        for row in reports.native.get(code, []):
            out.append(f"{code}{SEP}Wikidata P1705, through the native-name gates "
                       f"({reports.label('native.json')}){SEP}{_q(row.get('value', ''))}")
    if reports.capital_native is None:
        out.append(f"{code}{SEP}capital native name fill{SEP}reports/capital_native.json is not on disk")
    else:
        label = reports.label("capital_native.json")
        for row in reports.capital_native.get(code, []):
            out.append(f"{code}{SEP}Wikidata P36 item {row.get('wikidata_item', '')} native name ({label}){SEP}"
                       f"{_q(row.get('wikidata_value', ''))} ({row.get('wikidata_kind', '')}, "
                       f"{row.get('wikidata_lang', '')})")
            for o in row.get("overture") or []:
                out.append(f"{code}{SEP}Overture capital division {o.get('id', '')} ({label}){SEP}English "
                           f"{_q(o.get('english', ''))}, primary {_q(o.get('primary', ''))}, "
                           f"{o.get('subtype', '')}")
    return out


def pronunciation_lines(code: str, reports: Reports) -> list[str]:
    store = reports.pronunciation
    where = "data/wikidata/pronunciation"
    if store is None:
        return [f"{code}{SEP}Wikidata pronunciation{SEP}{where}/items.jsonl is not on disk"]
    found = store.get(code, [])
    if not found:
        return [f"{code}{SEP}Wikidata pronunciation ({where}){SEP}no item stored for this code"]
    out = []
    for role, item in found:
        head = f"{code}{SEP}Wikidata {item.get('item', '')}, the {role} (fetched {item.get('fetched', '?')[:10]}; {where}){SEP}"
        labels = item.get("labels") or {}
        if labels:
            out.append(head + "labels " + "; ".join(f"{lang} {_q(v)}" for lang, v in sorted(labels.items())))
        for n in item.get("native_names") or []:
            quals = n.get("qualifiers") or {}
            dated = "".join(f" {k} {'/'.join(v)}" for k, v in sorted(quals.items()) if k in ("P580", "P582", "P898"))
            out.append(head + f"{n.get('prop', '')} {_q(n.get('value', ''))} ({n.get('lang', '')}, "
                       f"{n.get('rank', '')}{dated})")
        langs = item.get("official_languages") or []
        if langs:
            out.append(head + "P37 official languages " + "; ".join(_q(l.get("label", "")) for l in langs))
        for ipa in item.get("ipa") or []:
            out.append(head + f"P898 IPA {_q(ipa.get('value', ''))} ({ipa.get('lang_label', '') or ipa.get('lang', '')}"
                       f"{', name form ' + ipa['name_form'] if ipa.get('name_form') else ''})")
        for audio in item.get("audio") or []:
            out.append(head + f"P443 audio {_q(audio.get('file', ''))} ({audio.get('lang_label', '')})")
        for lex in item.get("lexemes") or []:
            lemmas = "; ".join(f"{k} {_q(v)}" for k, v in sorted((lex.get("lemmas") or {}).items()))
            forms = []
            for form in lex.get("forms") or []:
                spelled = "/".join(sorted((form.get("representations") or {}).values()))
                ipa = ", ".join(_q(i.get("value", "")) + (f" ({i['variety']})" if i.get("variety") else "")
                                for i in form.get("ipa") or [])
                audio = ", ".join(_q(a.get("file", "")) for a in form.get("audio") or [])
                if ipa or audio:
                    forms.append(f"form {_q(spelled)}" + (f" IPA {ipa}" if ipa else "")
                                 + (f" audio {audio}" if audio else ""))
            out.append(head + f"lexeme {lex.get('lexeme', '')} ({lex.get('language_label', '')}) {lemmas}"
                       + (f"; {'; '.join(forms)}" if forms else ""))
    return out


def picture_lines(code: str, reports: Reports) -> list[str]:
    out = []
    if reports.infobox_offers is None:
        out.append(f"{code}{SEP}infobox offers{SEP}reports/infobox_offers.tsv is not on disk")
    else:
        label = f"reports/infobox_offers.tsv, written {_written(reports.reports / 'infobox_offers.tsv')}"
        rows = reports.infobox_offers.get(code, [])
        for r in rows:
            out.append(f"{code}{SEP}English Wikipedia infobox ({label}){SEP}{r.get('role', '')} "
                       f"{_q(r.get('file', ''))} on {r.get('wiki', '')}:{r.get('article', '')} "
                       f"@{r.get('revid', '')}: {r.get('state', '')}")
        if not rows:
            out.append(f"{code}{SEP}English Wikipedia infobox ({label}){SEP}no offer for this code")
    if reports.commons_store is None:
        out.append(f"{code}{SEP}Commons store{SEP}data/commons_store/index.tsv is not on disk")
    else:
        rows = reports.commons_store.get(code, [])
        for r in rows:
            aside = f"set aside: {r.get('set_aside')}" if r.get("set_aside") else "not set aside"
            out.append(f"{code}{SEP}Commons store (data/commons_store/index.tsv){SEP}{r.get('role', '')} "
                       f"{_q(r.get('filename', ''))}, {aside}; licence {_q(r.get('licence', ''))}; stored "
                       f"{r.get('stored', '')}")
        if not rows:
            out.append(f"{code}{SEP}Commons store (data/commons_store/index.tsv){SEP}no file stored for this code")
    return out


def lines_for(code: str, reports: Reports) -> list[str]:
    """Every statement every source makes about this row, one per line."""
    _deck, joined, conn_lines = joined_units(code, reports)
    reg_lines, _ = register_lines(code, joined, reports)
    return (conn_lines + reg_lines + wikidata_lines(code, reports) + crosscheck_lines(code, reports)
            + english_lines(code, reports) + native_lines(code, reports) + capital_lines(code, reports)
            + pronunciation_lines(code, reports) + picture_lines(code, reports))


# ---------------------------------------------------------------------------- the signature

def signature(code: str, reports: Reports) -> tuple:
    """What the evidence says a unit is, as a comparable tuple: the register's categories, the
    sorted Wikidata `P31` labels, and each dataset's type word - never the notes' own term.

    Rows of one country sharing a signature are like cases, and a reading rules them alike or
    says why not (ruled 2026-09-26 by Jens Nordmark (@nordmarj)): Russia's 46 oblasts share one
    and its republics another, where GADM's word `region` alone would lump them.
    """
    _deck, joined, _ = joined_units(code, reports)
    _, cats = register_lines(code, joined, reports)
    p31 = sorted({v for rec in (reports.wikidata or {}).get(code, []) for v in rec.get("status") or []})
    words = sorted({f"{d}:{_one_line(e.get('type', '')).lower()}" for d, _u, e, _h in joined if e.get("type")})
    return (tuple(cats), tuple(p31), tuple(words))


def describe(sig: tuple) -> str:
    cats, p31, words = sig
    return (f"register {', '.join(cats) or '-'}; P31 {', '.join(p31) or '-'}; "
            f"datasets {', '.join(words) or '-'}")
