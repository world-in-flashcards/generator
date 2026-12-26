"""The packet a reader of the full reading is handed: one visit per row, everything on it.

The reading is a **whole-row visit** (ruled 2026-09-26 by Jens Nordmark (@nordmarj)): every
question about a row is posed on one visit, so a reader can overturn an error wherever it sits,
and anything hard goes to a later research pass (`research` / `stale`) rather than a re-read. So a
packet carries, for each row:

- **every editable field** - its value and its reason from `#why` - plus the picture slots
  (`flag1`, `emblem1`, `emblem2`) and the row itself (`*`, for a `research` or `stale` flag). The
  set is :class:`Spec`'s and configurable, but the whole row is the default. Two fields are
  shown and never offered for a ruling: `mem` (the learner's own) and a level-1 `status` (composed
  from `category`);
- **its open questions**, which are part of the visit (task 20);
- **its stored pages** - the region's own articles and its capital's, each with its cite - and the
  country's subdivision lists;
- **its dataset evidence** (:mod:`src.databundle`): what the boundary datasets, the ISO register,
  Wikidata and Overture say, joined by code or geometry, frozen into one bundle per packet and cited
  ``data:<16 hex>``;
- **its evidence signature** and the rows of its country that share it, with their current values:
  the register's category, the sorted `P31` labels and each dataset's type word. `category`,
  `language` and whether `placeEng` carries the type word are usually decided alike for rows alike,
  but **never assume one term per country or per dataset word** (ruled 2026-09-26 by Jens
  Nordmark (@nordmarj)): Russia's 84 are oblasts, krais, republics, federal cities, autonomous
  okrugs and an autonomous oblast, and GADM calls all 46 oblasts `region`. The signature is built
  from the evidence alone, never from the notes;
- **what was decided so far in its country**: a country too big for one packet is read over
  several, **in order**, each packet built after the previous one's rulings were applied. A later
  packet lists, per signature, the `category`, `placeEng` and `language` rulings a reading already
  applied to other rows of the country, with their reasons, so a reader follows them or overturns
  one with evidence - departing from a same-signature decision needs a reason in `note`.

A packet also carries the rulings file to fill: one line per (code, field) it offers, prefilled,
so a skipped field shows as a skipped line rather than as silence. :func:`finalise` drops the lines
left blank before the file goes to `--apply-reading` and reports them as unruled; a skipped field
is never read as approval.

    uv run python -m src.readingbatch --codes RUS.1_1 RUS.2_1 --out DIR [--packet-id ID] [--batch-size N]
    uv run python -m src.readingbatch --finalise DIR/rulings.tsv
    uv run python -m src.readingbatch --consistency RUS [--notes FILE]

**An IPA-only reading** (2026-10-18): ``--ipa`` narrows a packet to `placeIPA` and `capitalIPA`, the
`ipa` and `questions` tasks, no pictures, no `*` line and no dataset evidence, and offers only the
empty IPA cells (:data:`IPA_SPEC`); ``--countries`` takes every row of those countries with an
empty IPA cell. The row's stored pages include its Wiktionary entries (`src.wiktionary`).

    uv run python -m src.readingbatch --ipa --countries KEN MLT --out DIR --packet-id ipa --batch-size 80
"""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

from . import assets, attribution, databundle, mirror, notedata, questions, reading, unitcodes
from . import safewrite
from . import datasets

NOTES = datasets.resolve("assets/notes/regions.tsv")
DEFAULT_FIELDS = tuple(f for f in notedata.EDITABLE_FIELDS if f != "mem")
PICTURE_SLOTS = reading.PICTURE_FIELDS
ROW = reading.WHOLE_ROW
# The fields a country's rows are usually decided alike in - per signature, never per country.
GROUP_FIELDS = ("category", "placeEng", "language")
COLUMNS = reading.COLUMNS + (reading.READER_COLUMN,)

# What each task asks, in a line: the conventions themselves are the reader's brief, not restated
# here. Configurable, so a reading can pose another set of tasks.
TASKS = {
    "questions": "Rule on every open question listed on your rows: a value that settles it, a "
                 "`close` where the page shows the value or file already there stands, a "
                 "none-found, or a question that adds what you found (task 20).",
    "stale": "Ask of every region's article whether the unit is still the one the card draws; a "
             "`stale` flag on `*` where a page says it was abolished, merged, split or re-tiered (task 16).",
    "category": "`category`: what kind of unit this is, from the article's lead, the ISO register, "
                "Wikidata P31 and each dataset's type word in the evidence (task 1). Rows sharing a "
                "signature are ruled alike, or `note` says why not.",
    "placeEng": "`placeEng`: the English name, and whether English carries the unit type "
                "(task 2).",
    "placeOri": "`placeOri`: the native name, against the native-language article (task 3).",
    "capital": "`capitalEng`, `capitalOri`: the seat, filled or not - agreement is not currency "
               "(tasks 4, 5, 17).",
    "ipa": "`placeIPA`, `capitalIPA`: the pronunciation of the whole native name the card shows, "
           "only from a source (task 6). Wiktionary entries stored under the exact spelling the card "
           "shows (`wiki:<lang>wiktionary:...`, read as rendered) are among the row's pages: take an "
           "IPA only from the section of the card's language, or of another language of the place "
           "(labelled), and only where the entry is this place - a spelling is not an identity. Its "
           "IPA is already rendered: write it as a `value`, quoting the line, never a `render`.",
    "language": "`language` (the language of the native fields) and `otherLanguages` (task 7).",
    "captions": "`descFlag1..5`, `descEmblem1..2`: captions only where they tell the learner "
                "something (task 8).",
    "note": "`note`: short cited context only where the answer needs it (task 9).",
    "status": "`status` on a country card: the sovereignty the card is drawn under (task 18). "
              "Never a level-1 status.",
    "facts": "`currency`, `callingCode`, `ccTld`: what an international registry assigns to the unit "
             "itself, `-` where it has none of its own. "
             "The ISO codes beside them are generated from the code: context, never a ruling.",
    "pictures": "`flag1`, `emblem1`, `emblem2`: `choose`, `no-image` or `question` only (task 12).",
}


@dataclass(frozen=True)
class Spec:
    """What a packet presents. The whole row is the default."""

    fields: tuple[str, ...] = DEFAULT_FIELDS
    pictures: bool = True
    row_flags: bool = True
    tasks: tuple[str, ...] = tuple(TASKS)
    batch_size: int = 20
    evidence: bool = True        # the dataset evidence bundle (src.databundle)
    empty_only: bool = False     # offer only the cells that are empty
    context: tuple[str, ...] = ()   # fields shown beside the offered ones, never offered
    groups: bool = True          # signature groups, decided-so-far, the composed status, the ISO codes
    fotw: bool = True            # the row's Flags of the World pages and their text

    def __post_init__(self) -> None:
        bad = [f for f in self.fields + self.context if f not in notedata.EDITABLE_FIELDS]
        if bad:
            raise ValueError(f"not editable fields: {', '.join(bad)}")
        unknown = [t for t in self.tasks if t not in TASKS]
        if unknown:
            raise ValueError(f"unknown tasks: {', '.join(unknown)}; known: {', '.join(TASKS)}")
        if self.batch_size < 1:
            raise ValueError("batch_size must be at least 1")

    def to_json(self) -> dict:
        return {k: list(v) if isinstance(v, tuple) else v for k, v in asdict(self).items()}

    @classmethod
    def from_json(cls, data: dict) -> "Spec":
        data = dict(data or {})
        for key in ("fields", "tasks", "context"):
            if key in data:
                data[key] = tuple(data[key])
        return cls(**data)


IPA_FIELDS = ("placeIPA", "capitalIPA")
# The IPA-only reading of the cells the full reading left empty (2026-10-18).
IPA_SPEC = dict(fields=IPA_FIELDS, pictures=False, row_flags=False, tasks=("ipa", "questions"),
                evidence=False, empty_only=True, groups=False, fotw=False,
                context=("placeEng", "placeOri", "capitalEng", "capitalOri", "language"))
# The country pages an IPA-only packet lists: those that can hold a native name or its pronunciation.
IPA_COUNTRY_KINDS = ("subdivision-list", "languages")


def rulable(code: str, fld: str) -> bool:
    """May a reading rule on this cell at all? Not `mem`, never a level-1 `status`."""
    if fld == "mem":
        return False
    if fld == "status" and databundle.level(code) == 1:
        return False
    return True


def offered(code: str, spec: Spec) -> list[str]:
    """The (text) fields of one row a packet asks a ruling on."""
    return [f for f in spec.fields if rulable(code, f)]


# ---------------------------------------------------------------------------- batches

def split(codes: list[str], size: int) -> list[list[str]]:
    """Codes cut into packets of at most ``size``, a country's rows kept together and in order.

    A country bigger than a packet is cut into consecutive pieces of nearly equal size; those
    packets must then be read **in order**, each built after the previous one's rulings were
    applied, so the later one can carry what was decided (:func:`decided_so_far`).
    """
    groups: dict[str, list[str]] = {}
    for code in codes:
        groups.setdefault(notedata.country_of(code), []).append(code)
    pieces: list[list[str]] = []
    for members in groups.values():
        n = -(-len(members) // size)
        step = -(-len(members) // n)
        pieces += [members[i:i + step] for i in range(0, len(members), step)]
    out: list[list[str]] = []
    for piece in pieces:
        if out and len(out[-1]) + len(piece) <= size:
            out[-1] = out[-1] + piece
        else:
            out.append(list(piece))
    return out


# ---------------------------------------------------------------------------- reading the notes

def load_notes(path: Path) -> tuple[list[str], dict[str, dict[str, str]]]:
    """``(header, code -> {column: value})`` over the master file, blanks included."""
    header, rows = notedata.read_table(path)
    out: dict[str, dict[str, str]] = {}
    for row in rows:
        if row and row[0].strip():
            row = row + [""] * (len(header) - len(row))
            out[row[0].strip()] = dict(zip(header, row))
    return header, out


def reasons(row: dict[str, str]) -> dict[str, str]:
    cell = row.get(notedata.WHY_COLUMN, "")
    try:
        return attribution.parse(cell) if cell.strip() else {}
    except attribution.AttributionError:
        return {}


def reason_for(row: dict[str, str], fld: str) -> str:
    entries = reasons(row)
    return entries.get(fld) or entries.get(attribution.ROW, "")


def type_word_in(name: str, term: str) -> bool:
    """Does the English name carry the unit type? ``Moscow Oblast`` with `oblast` does,
    ``Mari El`` with `republic` does not."""
    words = (term or "").split()
    return bool(words) and bool(re.search(rf"\b{re.escape(words[-1])}\b", name or "", re.I))


# ---------------------------------------------------------------------------- signatures

def signatures(codes, reports: databundle.Reports) -> dict[str, tuple]:
    return {c: databundle.signature(c, reports) for c in codes if databundle.level(c) == 1}


def country_rows(notes: dict[str, dict[str, str]], iso3: str) -> list[str]:
    return [c for c in notes if notedata.country_of(c) == iso3]


def group_ids(iso3: str, sigs: dict[str, tuple]) -> dict[tuple, str]:
    """A short, stable id per distinct signature in a country: ``RUS-S1``, ``RUS-S2`` ..."""
    ordered = sorted(set(sigs.values()), key=lambda s: (-sum(1 for v in sigs.values() if v == s), s))
    return {s: f"{iso3}-S{n}" for n, s in enumerate(ordered, 1)}


def decided_so_far(notes, iso3: str, packet_codes, sigs: dict[str, tuple], ids: dict[tuple, str]) -> list[dict]:
    """The group-field rulings a reading already applied to other rows of the country - the rows
    outside this packet whose `category`, `placeEng` or `language` reason records a reading
    (`reading.applied`: "read by hand, by ...", or the older wording naming the applier)."""
    out = []
    for code in country_rows(notes, iso3):
        if code in packet_codes or code not in sigs:
            continue
        row = notes[code]
        decided = {f: {"value": row.get(f, ""), "why": reason_for(row, f)} for f in GROUP_FIELDS
                   if reading.applied(reason_for(row, f))}
        if decided:
            out.append({"group": ids[sigs[code]], "code": code, "fields": decided})
    return sorted(out, key=lambda d: (d["group"], d["code"]))


def consistency(notes: dict[str, dict[str, str]], countries, reports: databundle.Reports) -> list[dict]:
    """Rows of one country sharing a signature whose `category`, `language`, or whether `placeEng`
    carries the type word, ended differently - each row with its value and its reason.

    Runnable per country after its last packet. A difference is not necessarily wrong - Kinshasa is
    a city among provinces - but each one is a decision somebody should be able to explain.
    """
    out = []
    for iso3 in sorted(set(countries)):
        codes = [c for c in country_rows(notes, iso3) if databundle.level(c) == 1]
        sigs = signatures(codes, reports)
        ids = group_ids(iso3, sigs)
        by_sig: dict[tuple, list[str]] = {}
        for code, sig in sigs.items():
            by_sig.setdefault(sig, []).append(code)
        for sig, members in sorted(by_sig.items(), key=lambda kv: ids[kv[0]]):
            if len(members) < 2:
                continue
            for fld in ("category", "language", "type word"):
                if fld == "type word":
                    values = {c: ("carries" if type_word_in(notes[c].get("placeEng", ""),
                                                            notes[c].get("category", "")) else "does not carry")
                              for c in members}
                    why_field = "placeEng"
                else:
                    values = {c: notes[c].get(fld, "") for c in members}
                    why_field = fld
                if len(set(values.values())) > 1:
                    out.append({"country": iso3, "group": ids[sig], "signature": databundle.describe(sig),
                                "field": fld, "values": sorted(set(values.values())),
                                "rows": [{"code": c, "value": values[c],
                                          "placeEng": notes[c].get("placeEng", ""),
                                          "why": reason_for(notes[c], why_field)} for c in sorted(members)]})
    return out


# ---------------------------------------------------------------------------- the packet

def _pages(catalogue, code: str, root: Path = mirror.MIRROR) -> list[dict]:
    """A row's own stored pages. A Wiktionary entry (`src.wiktionary`) carries its pronunciation
    lines, each as its rendered revision shows it - quotable as they stand - under the language
    section it sits in, so a reader sees what the entry offers without opening it."""
    from . import wiktionary

    pages, _ = catalogue
    out = []
    for rec in pages.values():
        if code in rec["scope"].split():
            entry = {"cite": mirror.cite(rec, root), "wiki": rec["wiki"],
                     "title": rec["title"], "kind": rec["kind"], "file": datasets.path("wikipedia", rec["file"]).as_posix()}
            if rec["kind"] == wiktionary.KIND:
                try:
                    stored = json.loads((Path(root) / rec["file"]).read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    stored = {}
                entry["pronunciations"] = [{"section": h, "line": line} for h, line in
                                           wiktionary.pronunciation_lines(stored.get("rendered", ""))]
                entry["items"] = wiktionary.sense_items(stored.get("wikitext", ""))
            out.append(entry)
    return sorted(out, key=lambda p: (p["kind"] != "region", p["wiki"] != "en", p["kind"], p["wiki"], p["title"]))


# The country-level pages of the mirror (`ISO 3166-2:XX`, `Languages of X`, subdivision flag
# galleries) and the subdivision lists: listed with every row of the country.
COUNTRY_PAGE_KINDS = ("subdivision-list",) + tuple(getattr(mirror, "COUNTRY_KINDS", ()))
GLOBAL_SCOPE = getattr(mirror, "GLOBAL_SCOPE", "*")
FOTW = datasets.path("fotw")


def _whys(root: Path) -> dict[tuple[str, str], str]:
    """``(wiki, pageid) -> why`` from the followup index: why a page was taken for its country."""
    path = Path(root) / "followup_index.tsv"
    out: dict[tuple[str, str], str] = {}
    if not path.exists():
        return out
    lines = path.read_text(encoding="utf-8").splitlines()
    at = {c: i for i, c in enumerate(lines[0].split("\t"))} if lines else {}
    if not all(c in at for c in ("wiki", "pageid", "why")):
        return out
    for line in lines[1:]:
        f = line.split("\t")
        if len(f) > at["why"]:
            out.setdefault((f[at["wiki"]], f[at["pageid"]]), f[at["why"]])
    return out


def weak_match(why: str) -> bool:
    """A flag gallery taken only because a section heading names subdivisions - neither its title
    nor its lead does - is a weaker match for the country, and the packet says so."""
    return ("section heading names subdivisions" in why
            and "its title names" not in why and "its lead names" not in why)


def _page(rec: dict, whys: dict | None = None, root: Path = mirror.MIRROR) -> dict:
    entry = {"cite": mirror.cite(rec, root), "wiki": rec["wiki"],
             "title": rec["title"], "kind": rec["kind"], "file": datasets.path("wikipedia", rec["file"]).as_posix()}
    if whys is not None and rec["kind"] == "flag-gallery" and weak_match(whys.get((rec["wiki"], rec["pageid"]), "")):
        entry["weak_match"] = True
    return entry


def _country_pages(catalogue, iso3: str, whys: dict | None = None, root: Path = mirror.MIRROR) -> list[dict]:
    pages, by_country = catalogue
    recs = [pages[k] for k in by_country.get(iso3, []) if pages[k]["kind"] in COUNTRY_PAGE_KINDS]
    recs.sort(key=lambda r: (COUNTRY_PAGE_KINDS.index(r["kind"]), r["wiki"] != "en", r["title"]))
    return [_page(r, whys, root) for r in recs]


def _country_pages_for(catalogue, iso3: str, whys: dict | None, spec: "Spec",
                       root: Path = mirror.MIRROR) -> list[dict]:
    """The country pages a packet lists: all of them, or for a packet without the group fields
    (an IPA-only reading) only those that can hold a native name or its pronunciation."""
    pages = _country_pages(catalogue, iso3, whys, root)
    return pages if spec.groups else [pg for pg in pages if pg["kind"] in IPA_COUNTRY_KINDS]


def _global_pages(catalogue, root: Path = mirror.MIRROR) -> list[dict]:
    pages, by_country = catalogue
    return [_page(pages[k], root=root) for k in by_country.get(GLOBAL_SCOPE, [])]


FOTW_TEXT_CHARS = 4000       # the stored text of a row's own FOTW page, cut here in the packet


def _fotw(code: str, iso3: str, root: Path = FOTW, links: Path | None = None) -> list[dict]:
    """A row's Flags of the World pages, once the store exists: matched on the row's code in the
    index's `codes` column - a code join or a reader's link in `assets/notes/fotw_links.tsv`, which
    `src.fotw` writes there, saying which in `mapped_by` - else on its country; each cited
    ``web:<sha16>``.

    Each names its stored text, ``data/fotw/<ISO3>/<page>.txt``, which is what a quote is checked
    against; a page matched on the code also carries that text, cut at :data:`FOTW_TEXT_CHARS`.

    **Where the region's link names a section of a list page** (`section` in `fotw_links.tsv`, ruled
    2026-10-27), the text is that section's alone (`fotw.section_text`), and the entry names the
    `section`: the rest of the page is other regions'. A section no longer on the page gives no text.
    `links` is the reading table (`fotw.region_sections`: the committed one for the project's own store)."""
    import csv as _csv
    from . import fotw as _fotw_store

    path = Path(root) / "index.tsv"
    if not path.exists():
        return []
    with io.open(path, encoding="utf-8-sig", newline="") as handle:
        rows = list(_csv.DictReader(handle, delimiter="\t"))
    own = [r for r in rows if code in (r.get("codes") or "").split()]
    chosen = own or [r for r in rows if (r.get("iso3") or "").strip() == iso3 and not (r.get("codes") or "").strip()]
    sections = _fotw_store.region_sections(root, links) if own else {}
    out = []
    for r in chosen:
        if not r.get("sha16"):
            continue
        txt = Path(root) / (r.get("iso3") or "") / f"{r.get('page', '')}.txt"
        entry = {"cite": f"web:{r.get('sha16', '')}", "title": r.get("title", ""), "url": r.get("url", ""),
                 "kind": f"fotw {r.get('kind', '')}".strip(), "match": "code" if own else "country",
                 "mapped_by": r.get("mapped_by", ""), "http_status": r.get("http_status", ""),
                 "file": txt.as_posix()}
        section = sections.get((r.get("page", ""), code))
        if own and section:
            entry["section"] = section
            entry["url"] = f"{entry['url']}#{section}" if entry["url"] else ""
            markup = _fotw_store.region_markup(root, r.get("iso3") or "", r.get("page", ""), section)
            if markup is not None:
                text = _fotw_store.page_text(markup, "utf-8")[1]
                entry["chars"] = len(text)
                entry["text"] = text[:FOTW_TEXT_CHARS]
                entry["truncated"] = len(text) > FOTW_TEXT_CHARS
        elif own and txt.exists():
            text = txt.read_text(encoding="utf-8")
            entry["chars"] = len(text)
            entry["text"] = text[:FOTW_TEXT_CHARS]
            entry["truncated"] = len(text) > FOTW_TEXT_CHARS
        out.append(entry)
    return out


IMAGE_LONG_SIDE = 300        # px: what a reader needs to judge a picture, at a tenth of the tokens
TOKENS_PER_PIXELS = 750      # an image costs about (width x height) / 750 tokens to a Claude reader
BUILD_MEDIA = Path("build/media")


def image_tokens(size: tuple[int, int]) -> int:
    width, height = size
    return -(-width * height // TOKENS_PER_PIXELS)


def small_copy(source, target: Path) -> tuple[int, int]:
    """A copy of a rendered picture (a path, or an image already composed) at most :data:`IMAGE_LONG_SIDE` on its long side, in the packet
    folder - never in build/media, which is the render cache. Returns its size."""
    from PIL import Image

    target.parent.mkdir(parents=True, exist_ok=True)
    opened = Image.open(source) if isinstance(source, (str, Path)) else source
    with opened as image:
        image = image.convert("RGBA")
        image.thumbnail((IMAGE_LONG_SIDE, IMAGE_LONG_SIDE))
        image.save(target)
        return image.size


def _pictures(code: str, layers, no_image: dict, choices: dict, out_dir: Path | None = None,
              build_media: Path = BUILD_MEDIA, swap: dict | None = None,
              tables: dict | None = None, masks: dict | None = None) -> dict:
    """Each picture slot of a row: what it draws - the question-side render a card shows, its
    unmasked twin where masking or redaction changed it, the source file, the layer it comes from
    and its attribution row (a `data/reconstructed` row's `note` is its recipe) - and, on the three
    slots the fetch chooses for, any `no_image.tsv` ruling or choice.

    ``masks`` is `masks.tsv` by source sha; where it is given, ``kept_by_hand`` says whether a
    ruling by hand keeps the picture unmasked (:func:`src.maskreview.kept_by_hand`, a superseded
    keep not counted), with that row's note - the only case a `kept-unmasked` verdict confirms.

    ``swap`` maps a slot to a picture shown **in place of** its question-side render, with no twin
    beside it - a picture known to show its name legibly, to test a reader with."""
    from . import assets, maskreview, media

    swap = swap or {}
    found = {}
    if layers:
        tables = tables if tables is not None else {Path(d): assets.load_attribution(d) for d in layers}
        for role, ordinal, path in assets.find_layered(layers, code, tables):
            found[(role, ordinal)] = Path(path)
    out = {}
    for slot in reading.REVIEW_FIELDS:
        role, ordinal = maskreview.SLOTS[slot]
        source = found.get((role, ordinal))
        if source is None and slot not in PICTURE_SLOTS:
            continue
        entry: dict = {"drawn": source is not None}
        if not layers:
            entry["file"] = "(asset layers not read)"
        if source is not None:
            row = (tables or {}).get(source.parent, {}).get(source.name, {})
            entry.update({"file": source.name, "source_file": maskreview._shown(source),
                          "layer": maskreview._shown(source.parent),
                          "attribution": {k: row.get(k, "") for k in ("source", "licence", "credit", "note")}})
            if masks is not None:
                from . import textmask

                keeps = [m for m in masks.get(textmask.source_sha(source), []) if maskreview.kept_by_hand([m])]
                entry["kept_by_hand"] = bool(keeps)
                entry["keep_note"] = keeps[0].get("#note", "") if keeps else ""
            shown = media.basename_for(code, role, ordinal)
            twin = media.basename_for(code, role, ordinal, full=True)
            question_side = swap.get(slot)
            drawn = () if question_side else assets.question_files(Path(build_media), code, role, ordinal)
            tokens = 0
            if out_dir is not None and (drawn or (question_side and Path(question_side).exists())):
                # A masked picture is its twin with the overlay of its paint: composed, as the card draws it.
                picture = assets.question_image(drawn) if drawn else Path(question_side)
                size = small_copy(picture, Path(out_dir) / "pictures" / shown)
                entry["question_side"] = f"pictures/{shown}"
                tokens += image_tokens(size)
            else:
                entry["question_side"] = ""
            if slot not in swap and out_dir is not None and (Path(build_media) / twin).exists():
                size = small_copy(Path(build_media) / twin, Path(out_dir) / "pictures" / twin)
                entry["unmasked"] = f"pictures/{twin}"
                tokens += image_tokens(size)
            else:
                entry["unmasked"] = ""
            entry["image_tokens"] = tokens
        if slot in PICTURE_SLOTS:
            if (code, role) in no_image:
                entry["no_image"] = no_image[(code, role)]
            fetch = reading.commons_role(slot)
            if (code, fetch) in choices:
                entry["choice"] = {"file": choices[(code, fetch)][0], "by": choices[(code, fetch)][1] or "person"}
        out[slot] = entry
    return out


def build_packet(codes: list[str], notes_path: Path, out_dir: Path, packet_id: str,
                 spec: Spec = Spec(), reports: databundle.Reports | None = None,
                 root: Path = mirror.MIRROR, data_root: Path = databundle.DATA,
                 layers=None, today: str | None = None, build_media: Path = BUILD_MEDIA,
                 swap: dict | None = None, fotw_root: Path = FOTW) -> dict:
    """Write one packet into ``out_dir``: `packet.json`, `packet.md`, `rulings.tsv`, the evidence
    text and small copies of the pictures; freeze the evidence into the store. Returns the packet
    record. ``swap`` is ``(code, slot) -> picture`` shown in place of a question-side render."""
    from . import assets, commons, noimage, textmask

    today = today or date.today().isoformat()
    reports = reports or databundle.Reports()
    header, notes = load_notes(notes_path)
    missing = [c for c in codes if c not in notes]
    if missing:
        raise ValueError(f"no row in {notes_path} for {', '.join(missing)}")
    pending = questions.pending(questions.load(Path(notes_path).with_name(questions.FILE)))
    no_image = noimage.load(noimage.table_path(notes_path))
    choices = commons.choices_by(Path(notes_path).with_name(commons.CHOICES_FILE))
    catalogue = mirror.catalogue(Path(root))
    whys = _whys(Path(root))
    tables = {Path(d): assets.load_attribution(d) for d in layers} if layers else None
    masks_path = Path(notes_path).with_name(textmask.MASKS_FILE)
    masks: dict[str, list[dict]] | None = None
    if layers and masks_path.exists():
        masks = {}
        for m in textmask.read_rows(masks_path):
            masks.setdefault(m.get("sha", "").strip(), []).append(m)
    out_dir = Path(out_dir)
    swap = swap or {}

    if spec.evidence:
        evidence = {c: databundle.lines_for(c, reports) for c in codes}
        lines = [f"# evidence bundle for reading packet {packet_id}, assembled {today} from reports/ and "
                 f"data/ on disk; one statement per line: CODE | SOURCE (edition) | what it says. Sources "
                 f"to weigh, not answers."]
        for c in codes:
            lines += evidence[c]
        sha = databundle.freeze(lines, scope=f"{packet_id}: {' '.join(codes)}",
                                why=f"the dataset evidence of reading packet {packet_id}", root=data_root)
        cite = f"data:{sha}"
    else:
        evidence, lines, sha, cite = {c: [] for c in codes}, [], "", ""

    countries = []
    group_of: dict[str, str] = {}
    for iso3 in dict.fromkeys(notedata.country_of(c) for c in codes):
        members = [c for c in country_rows(notes, iso3) if databundle.level(c) == 1] if spec.groups else []
        sigs = signatures(members, reports)
        ids = group_ids(iso3, sigs)
        groups = []
        for sig, gid in sorted(ids.items(), key=lambda kv: kv[1]):
            rows_ = [{"code": c, "placeEng": notes[c].get("placeEng", ""), "category": notes[c].get("category", ""),
                      "language": notes[c].get("language", ""), "in_packet": c in codes}
                     for c in members if sigs[c] == sig]
            if any(r["in_packet"] for r in rows_):
                groups.append({"id": gid, "signature": databundle.describe(sig), "rows": rows_})
        for c in codes:
            if c in sigs:
                group_of[c] = ids[sigs[c]]
        countries.append({"iso3": iso3, "codes_in_packet": [c for c in codes if notedata.country_of(c) == iso3],
                          "signature_groups": groups,
                          "decided_so_far": decided_so_far(notes, iso3, set(codes), sigs, ids) if spec.groups else [],
                          "pages": _country_pages_for(catalogue, iso3, whys, spec)})

    # The ISO codes the build derives from each code: context for the three read fields, shown
    # beside them and never offered for a ruling - a wrong one is a `question`.
    iso_keys = unitcodes.load_keys(reports.reports) or {}
    regions = []
    for c in codes:
        row = notes[c]
        cells = {}
        for f in spec.context:
            if f not in spec.fields:
                cells[f] = {"value": row.get(f, ""), "why": "", "rulable": False, "context": True}
        for f in spec.fields:
            cells[f] = {"value": row.get(f, ""), "why": reason_for(row, f), "rulable": rulable(c, f)}
        if spec.groups and "status" not in cells and databundle.level(c) == 1:
            cells["status"] = {"value": row.get("status", ""), "why": reason_for(row, "status"), "rulable": False}
        regions.append({
            "code": c, "country": notedata.country_of(c), "level": databundle.level(c),
            "name": row.get("placeEng", "") or row.get("#name", ""),
            "signature_group": group_of.get(c, ""), "cells": cells,
            "iso_codes": {k: v for k, v in unitcodes.generated(c, iso_keys).items() if v} if spec.groups else None,
            "review": row.get(notedata.REVIEW_COLUMN, ""),
            "pictures": _pictures(c, layers, no_image, choices, out_dir, build_media,
                                  {s: p for (code, s), p in swap.items() if code == c}, tables, masks)
                        if spec.pictures else {},
            "questions": [{"field": q.field, "question": q.question, "candidates": list(q.candidates),
                           "source": q.source, "opened": q.opened, "verdict": q.verdict, "note": q.note}
                          for (code, _f), q in sorted(pending.items()) if code == c],
            "pages": _pages(catalogue, c, root) + [dict(pg, country_level=True) for pg in
                                            _country_pages_for(catalogue, notedata.country_of(c), whys, spec, root)],
            "fotw": _fotw(c, notedata.country_of(c), fotw_root) if spec.fotw else [],
            "evidence": evidence[c],
        })

    for r in regions:
        r["image_tokens"] = sum(v.get("image_tokens", 0) for v in r["pictures"].values())
    record = {"packet": packet_id, "built": today, "spec": spec.to_json(),
              "image_tokens": sum(r["image_tokens"] for r in regions),
              "tasks": {t: TASKS[t] for t in spec.tasks},
              "global_pages": _global_pages(catalogue, root),
              "evidence": ({"cite": cite, "file": f"{Path(data_root).as_posix()}/{sha}.json", "lines": len(lines)}
                           if spec.evidence else {"cite": "", "file": "", "lines": 0}),
              "countries": countries, "regions": regions}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "packet.json").write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "packet.md").write_text(render_markdown(record), encoding="utf-8")
    if spec.evidence:
        (out_dir / "evidence.txt").write_text(databundle.text_of(lines), encoding="utf-8")
    write_template(out_dir / "rulings.tsv", regions, spec)
    return record


def template_rows(regions: list[dict], spec: Spec) -> list[list[str]]:
    """One prefilled line per (code, field) the packet offers: text fields, picture slots, the row."""
    rows = []
    for r in regions:
        fields = [f for f in spec.fields if rulable(r["code"], f)]
        if spec.empty_only:
            fields = [f for f in fields if not (r.get("cells", {}).get(f, {}).get("value") or "").strip()]
        if spec.pictures:
            drawn = {s for s, v in (r.get("pictures") or {}).items() if v.get("drawn")}
            fields += [s for s in reading.REVIEW_FIELDS if s in PICTURE_SLOTS or s in drawn]
        if spec.row_flags:
            fields.append(ROW)
        rows += [[r["code"], f] + [""] * (len(COLUMNS) - 2) for f in fields]
    return rows


def write_template(path: Path, regions: list[dict], spec: Spec) -> None:
    with safewrite.text_file(path, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(COLUMNS)
        writer.writerows(template_rows(regions, spec))


def finalise(path: Path, out: Path | None = None) -> tuple[Path, list[tuple[str, str]]]:
    """The rulings file less the template lines left blank, and those lines as unruled cells.

    A line with a code and a field and nothing else is a cell the reader did not rule on. It is
    dropped - the applier would refuse it as a ruling with no kind - and reported, so a skipped
    field reads as skipped and never as approval. A line with anything else in it is kept, so a
    half-written ruling still reaches the applier and is refused there with its reason.
    """
    path = Path(path)
    with io.open(path, encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.reader(handle, delimiter="\t"))
    header = [h.strip() for h in rows[0]] if rows else list(COLUMNS)
    at = {h: i for i, h in enumerate(header)}
    kept, unruled = [], []
    for row in rows[1:]:
        cells = {h: (row[i].strip() if i < len(row) else "") for h, i in at.items()}
        if not any(cells.values()):
            continue
        rest = [v for h, v in cells.items() if h not in ("code", "field")]
        if cells.get("code") and cells.get("field") and not any(rest):
            unruled.append((cells["code"], cells["field"]))
            continue
        kept.append(row)
    out = Path(out) if out else path.with_name(path.stem + ".final.tsv")
    with safewrite.text_file(out, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(kept)
    return out, unruled


# ---------------------------------------------------------------------------- markdown

def _cell(text: str, limit: int | None = None) -> str:
    text = " ".join(str(text or "").split()).replace("|", "\\|")
    return text if limit is None or len(text) <= limit else text[:limit] + "..."


# The layers whose attribution note a reader needs beside the picture: a government file's page and
# snapshot, a reconstruction's recipe.
LAYERS_WITH_NOTES = ("government", "reconstructed")
NOTE_CHARS = 1500           # packet.json holds the note whole


def render_markdown(p: dict) -> str:
    out = [f"# Reading packet {p['packet']}", "",
           f"Built {p['built']}. Follow the reading brief. **Work only from this packet, the stored "
           f"mirror (`data/wikipedia/`, through `src/mirror.py`) and the stores it cites.** Write your "
           f"rulings into `rulings.tsv` beside this file: it has one prefilled line per cell you may "
           f"rule on - fill each line, add a line for a second ruling on a cell (a `research` flag "
           f"beside a value), and leave a line blank only where you have nothing to say; a blank line "
           f"is counted as a cell you did not rule on, never as approval.", "",
           "## Tasks", ""]
    out += [f"- **{k}**: {v}" for k, v in p["tasks"].items()]
    if p.get("global_pages"):
        out += ["", "## Pages about every country", ""]
        out += [f"- {pg['kind']} {pg['wiki']}: {pg['title']} `{pg['cite']}`" for pg in p["global_pages"]]
    if p["evidence"]["cite"]:
        out += ["", "## Evidence", "",
                f"Every row's dataset evidence is below it and frozen in **`{p['evidence']['cite']}`** "
                f"(`{p['evidence']['file']}`, {p['evidence']['lines']} lines; `evidence.txt` here is the same "
                f"text). Cite `{p['evidence']['cite']}` and quote a line, or part of one, verbatim. The "
                f"datasets are sources to weigh, not answers: each has measured defects.", ""]
    for c in p["countries"]:
        out += [f"## Country {c['iso3']}", ""]
        if c["pages"]:
            out += ["Country pages: " + "; ".join(f"{pg['kind']} {pg['title']} `{pg['cite']}`"
                                                  + (" (weak match)" if pg.get("weak_match") else "")
                                                  for pg in c["pages"]), ""]
        if c["signature_groups"]:
            out += ["### Rows alike by evidence (signature groups)", "",
                    "A signature is the register's category, the sorted Wikidata P31 labels and each "
                    "dataset's type word. Rows sharing one are like cases: rule them alike, or say in "
                    "`note` why not. Rows of other packets are listed with their current values.", ""]
            for g in c["signature_groups"]:
                out += [f"**{g['id']}** - {g['signature']}", "",
                        "| code | placeEng | category | language | in this packet |", "|---|---|---|---|---|"]
                out += [f"| {r['code']} | {_cell(r['placeEng'])} | {_cell(r['category'])} | "
                        f"{_cell(r['language'])} | {'yes' if r['in_packet'] else ''} |" for r in g["rows"]]
                out.append("")
        if c["decided_so_far"]:
            out += ["### Decided so far in this country", "",
                    "Rulings a reading already applied to rows of this country in earlier packets. "
                    "Follow them for rows of the same signature, or overturn one with evidence - "
                    "departing from a same-signature decision needs a reason in `note`.", ""]
            for d in c["decided_so_far"]:
                for f, v in d["fields"].items():
                    out.append(f"- {d['group']} {d['code']} `{f}` = `{_cell(v['value'])}` - {_cell(v['why'], 400)}")
            out.append("")
    for r in p["regions"]:
        out += [f"## {r['code']} - {r['name']}", "",
                f"Country {r['country']}, level {r['level']}"
                + (f", signature group **{r['signature_group']}**" if r["signature_group"] else ""), ""]
        iso = r.get("iso_codes")
        if iso is not None:
            out += ["ISO codes, generated from the code when the deck is built - context for `currency`, "
                    "`callingCode` and `ccTld`, not yours to rule (a `question` if one is wrong): "
                    + (", ".join(f"`{k}` {v}" for k, v in iso.items()) if iso else "none - no register code "
                       "and no agreed crosswalk key reaches this unit"), ""]
        out += ["| field | value | reason (#why) |", "|---|---|---|"]
        for f, cell in r["cells"].items():
            mark = (" (context)" if cell.get("context") else "") if cell["rulable"] or cell.get("context") \
                else " (not yours to rule)"
            out.append(f"| {f}{mark} | {_cell(cell['value'])} | {_cell(cell['why'])} |")
        if r["review"]:
            out += ["", f"#review: {_cell(r['review'])}"]
        if r["pictures"]:
            out += ["", "Pictures - open each image; the question side is what the card shows, the "
                    "unmasked twin (where there is one) the picture as published. `kept by hand` is "
                    "masks.tsv's ruling keeping the picture unmasked, the only case for `kept-unmasked`; "
                    "a `data/reconstructed` picture's attribution note is its recipe:", "",
                    "| slot | question side | unmasked | layer | source file | attribution | kept by hand |",
                    "|---|---|---|---|---|---|---|"]
            for slot, v in r["pictures"].items():
                if not v.get("drawn"):
                    extra = "; ".join(x for x in (
                        f"no_image.tsv: {_cell(v['no_image'], 120)}" if v.get("no_image") else "",
                        f"choice {v['choice']['file']} by {v['choice']['by']}" if v.get("choice") else "") if x)
                    out.append(f"| {slot} | (no picture drawn) | | | | {extra} | |")
                    continue
                att = v.get("attribution") or {}
                layer = v.get("layer", "")
                recipe = (f"; note: {_cell(att.get('note', ''), NOTE_CHARS)}"
                          if Path(layer).name in LAYERS_WITH_NOTES and att.get("note") else "")
                kept = ("" if "kept_by_hand" not in v else
                        f"yes: {_cell(v['keep_note'], 300)}" if v["kept_by_hand"] else "no")
                out.append(f"| {slot} | {v.get('question_side') or '(not rendered)'} | {v.get('unmasked') or '-'} "
                           f"| {layer} | {v.get('source_file', v.get('file', ''))} | {_cell(att.get('source', ''))} "
                           f"{_cell(att.get('licence', ''))}{recipe}"
                           + (f"; choice {v['choice']['file']} by {v['choice']['by']}" if v.get("choice") else "")
                           + f" | {kept} |")
        if r["questions"]:
            out += ["", "Open questions:"]
            out += [f"- `{q['field']}` ({q['source']}, opened {q['opened']}): {_cell(q['question'])}"
                    + (f" Candidates: {', '.join(q['candidates'])}." if q["candidates"] else "")
                    + (f" Note: {_cell(q['note'])}" if q["note"] else "") for q in r["questions"]]
        out += ["", "Stored pages:"]
        for pg in r["pages"]:
            out.append(f"- {'country ' if pg.get('country_level') else ''}{pg['kind']} {pg['wiki']}: {pg['title']} "
                       f"`{pg['cite']}`" + (" (weak match: only a section heading names the subdivisions)"
                                            if pg.get("weak_match") else "")
                       + (f" - its senses are tied to {', '.join(pg['items'][:8])}" if pg.get("items") else ""))
            for pr in pg.get("pronunciations") or []:
                out.append(f"  - [{_cell(pr['section'])}] {_cell(pr['line'])}")
        if not r["pages"]:
            out.append("- none")
        if r.get("fotw"):
            own = r["fotw"][0]["match"] == "code"
            out += ["", "Flags of the World - the region's own page (stored as text; cite as given, quote "
                    "from the file; one compiler's evidence, not an authority):" if own else
                    "Flags of the World - no page is linked to this region; the country's unlinked pages "
                    "(stored as text; cite as given, quote from the file):"]
            out += [f"- {f['kind']} {f['title']} `{f['cite']}` ({f['match']} match"
                    + (f", {f['mapped_by']}" if f.get("mapped_by") else "")
                    + (f"; only its section `#{f['section']}` is this region's - the rest of the page is other "
                       f"regions'" if f.get("section") else "") + f") `{f['file']}` {f['url']}"
                    for f in r["fotw"]]
            for f in r["fotw"]:
                if f.get("text"):
                    whole = "the section's " if f.get("section") else ""
                    cut = (f" - the first {FOTW_TEXT_CHARS} of {whole}{f['chars']} characters; the rest is in "
                           f"`{f['file']}`" if f.get("truncated") else "")
                    head = f" (section `#{f['section']}`)" if f.get("section") else ""
                    out += ["", f"`{f['cite']}` {f['title']}{head}{cut}:", "", "```text", f["text"].rstrip(), "```"]
        if p["evidence"]["cite"]:
            out += ["", f"Evidence (`{p['evidence']['cite']}`):", "", "```"] + r["evidence"] + ["```", ""]
        else:
            out.append("")
    return "\n".join(out) + "\n"


def rows_with_empty(notes: dict[str, dict[str, str]], countries, fields=()) -> list[str]:
    """Every row of ``countries``, in country order then file order; with ``fields``, only the rows
    where one of them is empty."""
    out = []
    for iso3 in (c.upper() for c in countries):
        for code in country_rows(notes, iso3):
            if not fields or any(not (notes[code].get(f) or "").strip() for f in fields):
                out.append(code)
    return out


def with_wiktionary_entry(catalogue) -> set[str]:
    """The codes a stored Wiktionary entry was found for - the rows a new IPA pass has something to read."""
    from . import wiktionary

    pages, _ = catalogue
    return {c for rec in pages.values() if rec["kind"] == wiktionary.KIND for c in rec["scope"].split()}


# ---------------------------------------------------------------------------- command line

def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="python -m src.readingbatch", description=__doc__.split("\n\n")[0])
    ap.add_argument("--codes", nargs="+", help="the rows of the packet(s)")
    ap.add_argument("--countries", nargs="+", metavar="ISO3",
                    help="every row of these countries (with --ipa, every row with an empty IPA cell)")
    ap.add_argument("--ipa", action="store_true",
                    help="an IPA-only packet: placeIPA and capitalIPA, empty cells only, no pictures, "
                         "no row flags, no dataset evidence")
    ap.add_argument("--no-row-flags", action="store_true", help="no `*` line per row")
    ap.add_argument("--with-wiktionary", action="store_true",
                    help="with --countries, only the rows a stored Wiktionary entry was found for (src.wiktionary)")
    ap.add_argument("--no-evidence", action="store_true", help="no dataset evidence bundle")
    ap.add_argument("--notes", default=str(NOTES))
    ap.add_argument("--out", help="the folder the packet(s) go into")
    ap.add_argument("--packet-id", default="p")
    ap.add_argument("--batch-size", type=int, default=Spec.batch_size,
                    help="regions per packet; several packets are written as ID-1, ID-2 ... and must be "
                         "read in order where a country spans them")
    ap.add_argument("--fields", help="comma-separated editable fields (default: every editable field but mem)")
    ap.add_argument("--tasks", help=f"comma-separated tasks (default: all of {', '.join(TASKS)})")
    ap.add_argument("--no-pictures", action="store_true")
    ap.add_argument("--finalise", help="drop the blank template lines of a rulings file and list them")
    ap.add_argument("--consistency", nargs="+", metavar="ISO3", help="signature consistency per country")
    args = ap.parse_args(argv)

    if args.finalise:
        out, unruled = finalise(Path(args.finalise))
        print(f"wrote {out}; {len(unruled)} cell(s) left unruled")
        for code, fld in unruled:
            print(f"  unruled  {code} {fld}")
        return 0
    if args.consistency:
        _, notes = load_notes(Path(args.notes))
        found = consistency(notes, args.consistency, databundle.Reports())
        print(f"{len(found)} signature group(s) ended differently")
        for g in found:
            print(f"  {g['group']} {g['field']}: {' / '.join(g['values'])}  ({g['signature']})")
            for r in g["rows"]:
                print(f"     {r['code']} {r['value']!r} - {r['why'][:160]}")
        return 0
    if not ((args.codes or args.countries) and args.out):
        ap.error("--codes or --countries, and --out, are needed to build a packet")
    if args.ipa:
        spec = Spec(**{**IPA_SPEC, "batch_size": args.batch_size})
    else:
        spec = Spec(fields=tuple(args.fields.split(",")) if args.fields else DEFAULT_FIELDS,
                    tasks=tuple(args.tasks.split(",")) if args.tasks else tuple(TASKS),
                    pictures=not args.no_pictures, batch_size=args.batch_size,
                    row_flags=not args.no_row_flags, evidence=not args.no_evidence)
    codes = list(args.codes or [])
    if args.countries:
        _, notes = load_notes(Path(args.notes))
        codes += [c for c in rows_with_empty(notes, args.countries, spec.fields if spec.empty_only else ())
                  if c not in codes]
        if args.with_wiktionary:
            codes = [c for c in codes if c in with_wiktionary_entry(mirror.catalogue(mirror.MIRROR))]
        if not codes:
            ap.error("no rows to read in those countries")
    from .config import RunConfig

    layers = RunConfig.load(Path("config.toml")).asset_layers if Path("config.toml").exists() else None
    chunks = split(codes, spec.batch_size)
    for n, chunk in enumerate(chunks, 1):
        pid = args.packet_id if len(chunks) == 1 else f"{args.packet_id}-{n}"
        rec = build_packet(chunk, Path(args.notes), Path(args.out) / pid, pid, spec, layers=layers)
        print(f"{pid}: {len(chunk)} regions, evidence {rec['evidence']['cite']}"
              + ("  (read in order: a later packet is built after this one is applied)"
                 if len(chunks) > 1 and spec.groups else ""))
        if len(chunks) > 1 and spec.groups:
            print("  only the first packet is final now: rebuild each later one after the previous "
                  "packet's rulings are applied, so it carries what was decided")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
