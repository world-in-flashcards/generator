"""Import hand-entered note text from the geosiwk deck into the master file.

That deck is name-keyed and this one is code-keyed, so the import is a crosswalk, and a
crosswalk from names is exactly what the project otherwise forbids. The exception is
narrow and deliberate: the source has no codes at all, so there is nothing else to match
on, and the *output* is code-keyed. Names are the bridge, never the key.

Matching is bidirectional on both sides - their ``placeEng`` or ``placeOri`` against our
``placeEng`` or ``placeOri``, within the same parent country. That is not thoroughness for
its own sake: our ``placeEng`` currently holds the *local* name for a large minority of
regions, so it matches their ``placeOri`` rather than their ``placeEng``, and matching one
way found 880 notes where matching both ways finds 974. Croatia went from 0 of 21 to 18.

Two rules keep a re-run safe:

* **A non-empty cell is never overwritten.** The import fills blanks. Anything typed by a
  person survives every later run.
* **Everything written is recorded** in ``imported.tsv``, so a value that arrived here
  unverified stays distinguishable from one somebody checked.

    uv run python -m src.geosiwk                  # report what would change
    uv run python -m src.geosiwk --apply          # write it
"""

from __future__ import annotations

import argparse
import collections
import csv
import io
import re
import sqlite3
import tempfile
import unicodedata
import zipfile
from dataclasses import dataclass
from pathlib import Path

from .notedata import (
    CODE_COLUMN,
    EDITABLE_FIELDS,
    FIELD_GROUPS,
    GROUP_OF,
    IGNORED_PREFIX,
    country_of,
    load_status,
    read_table,
)
from . import safewrite
from . import datasets

GEOSIWK_MODEL_ID = 1639606747574

# Their field order, with three mainCity fields our schema does not have (notes.FIELD_NAMES).
# Kept whole because it is how their notes are read; the importer writes only the fields that
# are ours (EDITABLE_FIELDS), so their main cities are never imported.
GEOSIWK_FIELDS = [
    "placeEng", "placeOri", "capitalEng", "capitalOri", "mainCityEng", "mainCityOri",
    "placeIPA", "capitalIPA", "mainCityIPA", "descFlag1", "descFlag2", "descFlag3",
    "descFlag4", "descFlag5", "flag1", "flag2", "flag3", "flag4", "flag5",
    "descEmblem1", "descEmblem2", "emblem1", "emblem2", "map", "note", "language",
    "category", "admin", "mem", "source",
]

# Their `admin` is a display name written by hand, so it does not always match the country
# name our datasets give: they write "USA" where Natural Earth says "United States of
# America", and "Eire" where GADM says "Ireland". Both keys and values are in folded form,
# because that is what the lookup compares.
#
# Only entries the evidence demands belong here. A dry run prints "unmatched by parent",
# which names the candidates - and which also shows that the remaining large groups are
# *structural*, not lexical: Algeria, Indonesia and Norway are in
# `no_subdivisions`, and England, Scotland and Wales are tiers the UK does not have here.
# No alias can fix those, and adding one would only hide them.
ADMIN_ALIASES = {
    "usa": "unitedstates",
    "uk": "unitedkingdom",
    "thenetherlands": "netherlands",
    "eire": "ireland",
    "czechrepublic": "czechia",
    # Also applied to a country card's own name: our card reads "Turkey", English Wikipedia's
    # title, where their name for it folds to `turkiye`.
    "turkiye": "turkey",
}

# Letters NFKD does not decompose, so the ASCII fold would drop rather than keep them:
# Croatia's "Međimurska" folded to "meimurska" and never met GADM's "Medimurska".
UNDECOMPOSED = str.maketrans({
    "đ": "d", "Đ": "D", "ð": "d", "Ð": "D", "ø": "o", "Ø": "O", "ł": "l", "Ł": "L",
    "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE", "ß": "ss", "ı": "i", "þ": "th", "Þ": "Th",
})


# Trailing qualifiers like "La Rioja (ar)" and "Georgia (country)" are KEPT, for this
# reason:
#
# Codes solve *file* identity. They do not solve *card* identity, because the learner
# never sees the code - only a map and an answer. Two La Riojas, Georgia the country
# against Georgia the state, and capitals that share a name across countries all produce
# cards that are genuinely ambiguous to the person answering them. The qualifier is a
# display concern, and stripping it as though it were a keying concern removes the only
# thing distinguishing two otherwise identical answers.
#
# Their vocabulary is inconsistent - (ar) and (ag) both mean Argentina, (us) beside (US).
# Rewriting it is a naming-policy decision, not a mechanical one: the naming policy (a
# qualifier names the parent in full) is applied per cell in regions.tsv, not by the import.

HTML_TAG_RE = re.compile(r"<[^>]+>")

# Space characters their editor inserted that are invisible in a spreadsheet and would
# make two otherwise identical values compare unequal. The Sinhala zero-width joiner is
# deliberately NOT here: it forms a ligature, and removing it corrupts the word.
ODD_SPACES = {" ": " ", " ": " ", " ": " ", " ": " "}


def normalise(field: str, value: str) -> str:
    """Clean an imported value without changing what it says.

    Everything here is mechanical. Judgements - a misspelt language, an IPA string that
    transcribes the capital rather than the region - are left for a person, and reported
    rather than guessed at.
    """
    value = HTML_TAG_RE.sub("", value)
    for bad, good in ODD_SPACES.items():
        value = value.replace(bad, good)
    return re.sub(r"[ \t]{2,}", " ", value).strip()


def fold(text: str) -> str:
    text = re.sub(r"\s*\([^)]*\)\s*$", "", (text or "").strip()).translate(UNDECOMPOSED)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", text.lower())


def read_geosiwk(apkg: Path) -> list[dict[str, str]]:
    """Their notes, as field dicts. Needs `zstandard`; not a project dependency."""
    try:
        import zstandard
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise SystemExit(
            "reading the geosiwk .apkg needs zstandard (its collection is zstd-compressed "
            "SQLite). It is not a project dependency - run this with:\n"
            "    uv run --with zstandard python -m src.geosiwk"
        ) from exc

    blob = zstandard.ZstdDecompressor().decompress(
        zipfile.ZipFile(apkg).read("collection.anki21b"), max_output_size=1 << 30)
    tmp = Path(tempfile.gettempdir()) / "geosiwk_import.anki2"
    tmp.write_bytes(blob)
    con = sqlite3.connect(tmp)
    out = []
    for (flds,) in con.execute("select flds from notes where mid=?", (GEOSIWK_MODEL_ID,)):
        out.append(dict(zip(GEOSIWK_FIELDS, flds.split("\x1f"))))
    con.close()
    return out


@dataclass(frozen=True)
class Crosswalk:
    """Where every source note ended up. Four buckets, and they must sum to the input.

    The buckets exist as data rather than as counters so that no note can vanish unreported:
    a bare `setdefault` would drop a note whose code another note had already claimed, and
    the totals would come up short with nothing saying why.
    """

    matched: dict[str, dict[str, str]]
    ambiguous: list[dict[str, str]]
    duplicates: list[tuple[str, dict[str, str]]]
    unmatched_parent: collections.Counter

    @property
    def accounted(self) -> int:
        return (len(self.matched) + len(self.ambiguous) + len(self.duplicates)
                + sum(self.unmatched_parent.values()))


def crosswalk(theirs, by_l0, by_pair, by_name=None, parents_of=None) -> Crosswalk:
    """Assign each of their notes to one of our codes, or to a reason it could not be.

    Raises rather than returning a short count: every note lands in exactly one bucket,
    and that invariant is the only thing standing between a silent loss and a reported one.
    """
    matched: dict[str, dict[str, str]] = {}
    unmatched_parent: collections.Counter = collections.Counter()
    ambiguous: list[dict[str, str]] = []
    duplicates: list[tuple[str, dict[str, str]]] = []
    for note in theirs:
        admin = fold(note.get("admin", ""))
        admin = ADMIN_ALIASES.get(admin, admin)
        keys = {fold(note.get("placeEng", "")), fold(note.get("placeOri", ""))}
        keys.discard("")
        codes: set[str] = set()
        for key in keys:
            if not admin:
                if key in by_l0:
                    codes.add(by_l0[key])
            else:
                codes |= by_pair.get((admin, key), set())

        # Their `admin` and ours often name the parent differently - they file Bonaire
        # under "the Netherlands" where we file it under BES, and Tristan da Cunha under
        # "UK" where we file it under Saint Helena. So fall back to matching on the name
        # alone, but only where the parent is *compatible*: their stated parent has to
        # relate to our candidate's own parent or to its country's parent.
        #
        # The guard is the whole point. Ungated, this fallback matches 14 more notes and
        # two of them are wrong in the worst available way - Belgian Limburg onto Dutch
        # Limburg, and Egypt's Red Sea Governorate onto Sudan's Red Sea state. Those are
        # the "different place, same name" errors this project keeps finding in other
        # people's data; importing our own would be worse.
        if not codes and admin and by_name and parents_of:
            for key in keys:
                for candidate in by_name.get(key, set()):
                    if any(admin in parent or parent in admin
                           for parent in parents_of.get(candidate, ()) if parent):
                        codes.add(candidate)
        if len(codes) == 1:
            code = codes.pop()
            if code in matched:
                # Their deck holds five accidental duplicate notes, caused by trailing
                # whitespace in placeEng. The second to arrive finds its code taken.
                # Nothing is lost - the twin carries the same content - but it has to be
                # counted, or the totals stop adding up without saying why.
                duplicates.append((code, note))
            else:
                matched[code] = note
        elif len(codes) > 1:
            ambiguous.append(note)
        else:
            unmatched_parent[note.get("admin", "") or "(country level)"] += 1

    cross = Crosswalk(matched, ambiguous, duplicates, unmatched_parent)
    if cross.accounted != len(theirs):
        raise AssertionError(
            f"accounting error: {cross.accounted} notes bucketed but {len(theirs)} read. "
            "Every note must be matched, ambiguous, a duplicate, or unmatched."
        )
    return cross


def read_record(path: Path) -> set[tuple[str, str]]:
    """Every (code, field) a previous import wrote. Empty when there has been none."""
    if not Path(path).exists():
        return set()
    header, rows = read_table(Path(path))
    if not header:
        return set()
    return {(r[0].strip(), r[1].strip()) for r in rows if len(r) >= 2 and r[0].strip()}


# The image fields, in the order their `source` field lists the URLs. Maps are excluded
# on purpose: this tool renders its own, and theirs are a different projection at a
# different size.
IMAGE_SLOTS = (
    [("flag", i, f"flag{i}") for i in range(1, 6)]
    + [("emblem", i, f"emblem{i}") for i in range(1, 3)]
)

IMG_SRC_RE = re.compile(r'<img src="([^"]+)"')

ATTRIBUTION_COLUMNS = ("file", "source", "licence", "credit", "note")


@dataclass(frozen=True)
class MediaItem:
    source_path: Path
    basename: str
    url: str
    code: str
    role: str
    ordinal: int


def media_plan(matched: dict, media_dir: Path) -> tuple[list[MediaItem], list[str]]:
    """One entry per flag and emblem on a matched note, renamed to our scheme.

    Attribution comes from their `source` field, whose URLs sit in the same order as the
    filled image fields - measured, not assumed: 1,063 of the 1,094 matched notes carry
    exactly one URL per image. Where the counts disagree the URL is left blank rather than
    guessed, because a wrong attribution is worse than a missing one and the whole point
    of the field is that it is the licence trail.
    """
    from .media import asset_basename

    items: list[MediaItem] = []
    problems: list[str] = []
    for code, note in sorted(matched.items()):
        present = []
        for role, ordinal, field in IMAGE_SLOTS:
            found = IMG_SRC_RE.findall(note.get(field, "") or "")
            if found:
                present.append((role, ordinal, found[0]))
        if not present:
            continue
        urls = [u for u in re.split(r"\s+-\s+|\s*\n\s*", (note.get("source") or "").strip())
                if u.startswith("http")]
        aligned = len(urls) == len(present)
        if not aligned and urls:
            problems.append(f"{code}: {len(present)} image(s) but {len(urls)} source URL(s)")
        for index, (role, ordinal, filename) in enumerate(present):
            path = media_dir / filename
            if not path.exists():
                problems.append(f"{code}: {filename!r} is referenced but not in the media folder")
                continue
            items.append(MediaItem(
                source_path=path,
                basename=asset_basename(code, role, ordinal, Path(filename).suffix),
                url=urls[index] if aligned else "",
                code=code,
                role=role,
                ordinal=ordinal,
            ))
    return items, problems


def read_attribution(path: Path) -> dict[str, dict[str, str]]:
    """Existing rows, by filename. Empty when the file has not been written yet."""
    if not Path(path).exists():
        return {}
    header, rows = read_table(Path(path))
    if not header or "file" not in header:
        return {}
    at = header.index("file")
    out = {}
    for cells in rows:
        if len(cells) > at and cells[at].strip():
            out[cells[at].strip()] = {
                h: (cells[i].strip() if i < len(cells) else "")
                for i, h in enumerate(header)
            }
    return out


def write_attribution(path: Path, items: list[MediaItem]) -> int:
    """Merge new rows into the attribution file, never overwriting an existing one.

    A row somebody has corrected - a licence looked up, a credit added - must survive a
    re-import, for the same reason the note data must: it is hand work with no other
    source. Only the licence and credit columns are ever blank on arrival; geosiwk records
    a URL per image but not the terms behind it.
    """
    existing = read_attribution(path)
    # Every column the file already has is kept, so a column added after the first five -
    # `keyline`, which exempts the imported flags from the keyline - survives a re-run.
    columns = list(ATTRIBUTION_COLUMNS)
    if Path(path).exists():
        header, _ = read_table(Path(path))
        columns += [h for h in header if h not in columns]
    if "keyline" not in columns:
        columns.append("keyline")
    added = 0
    for item in items:
        if item.basename in existing:
            continue
        existing[item.basename] = {
            "file": item.basename,
            "source": item.url,
            "licence": "",
            "credit": "",
            "note": "" if item.url else "no source URL: the note's URL count did not match its images",
            # geosiwk prepared its flags for a card already, so they take no keyline (the 2 px
            # grey edge a newly sourced flag gets so a white field shows on a white card).
            "keyline": "no" if item.role == "flag" else "",
        }
        added += 1
    path.parent.mkdir(parents=True, exist_ok=True)
    with safewrite.text_file(path, encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh, delimiter="\t", lineterminator="\n")
        writer.writerow(columns)
        for name in sorted(existing):
            row = existing[name]
            writer.writerow([row.get(c, "") for c in columns])
    return added


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="geosiwk-import", description=__doc__.split("\n")[0])
    ap.add_argument("--apkg", type=datasets.resolve,
                    default=datasets.path("geosiwk", "Geography stuff i wanna know.apkg"),
                    help="the reference deck: a clone of https://github.com/AlmePond/Geography_Stuff_I_Wanna_Know "
                         "in the datasets folder, data/geosiwk/")
    ap.add_argument("--notes", type=datasets.resolve, default=datasets.resolve("assets/notes/regions.tsv"))
    ap.add_argument("--record", type=datasets.resolve, default=datasets.resolve("assets/notes/imported.tsv"))
    ap.add_argument("--reports", type=datasets.resolve, default=Path("reports"),
                    help="directory holding crosscheck.json (today's regions) and the Wikidata pull")
    ap.add_argument("--refresh-names", action="store_true",
                    help="pull Wikidata's labels and aliases again rather than reading the cache")
    ap.add_argument("--status", type=datasets.resolve, default=datasets.resolve("assets/notes/status.toml"))
    ap.add_argument("--assets", type=datasets.resolve, default="assets/media",
                    help="where flag and emblem originals are copied to")
    ap.add_argument("--attribution", type=datasets.resolve, default="assets/media/sources.tsv")
    ap.add_argument("--no-media", action="store_true",
                    help="import note text only, leaving flags and emblems alone")
    ap.add_argument("--apply", action="store_true", help="write; otherwise only report")
    args = ap.parse_args(argv)

    import datetime

    from . import attribution
    from .notedata import ATTRIBUTABLE, WHY_COLUMN

    ours = regions_from_reports(args.reports)

    by_l0: dict[str, str] = {}
    by_pair: dict[tuple[str, str], set[str]] = collections.defaultdict(set)
    by_name: dict[str, set[str]] = collections.defaultdict(set)
    admin_of: dict[str, str] = {}
    for n in ours:
        admin = fold(n["fields"].get("admin", ""))
        admin_of[n["code"]] = admin
        keys = {fold(n["fields"].get("placeEng", "")), fold(n["fields"].get("placeOri", ""))}
        keys.discard("")
        for key in keys:
            if not admin:
                by_l0.setdefault(key, n["code"])
            by_pair[(admin, key)].add(n["code"])
            by_name[key].add(n["code"])

    # A region's acceptable parents: its own, and its country's. Bonaire's own parent is
    # "Bonaire, Sint Eustatius and Saba" and BES's parent is "Netherlands", so their
    # filing of it under "the Netherlands" is reachable through the second.
    parents_of: dict[str, set[str]] = {}
    for n in ours:
        code = n["code"]
        country = country_of(code)
        parents_of[code] = {p for p in (admin_of.get(code, ""), admin_of.get(country, "")) if p}

    theirs = read_geosiwk(args.apkg)
    cross = crosswalk(theirs, by_l0, by_pair, by_name, parents_of)
    matched, ambiguous = dict(cross.matched), cross.ambiguous
    duplicates, unmatched_parent = cross.duplicates, cross.unmatched_parent
    accounted = cross.accounted

    placed = ({id(n) for n in cross.matched.values()} | {id(n) for n in ambiguous}
              | {id(n) for _, n in duplicates})
    second = match_by_names([n for n in theirs if id(n) not in placed], ours,
                            wikidata_names(args.reports, args.refresh_names), set(matched))
    matched.update(second.matched)

    hand = load_hand(args.notes.parent / HAND_FILE)
    notes_by_key: dict[tuple[str, str], list[dict[str, str]]] = collections.defaultdict(list)
    for note in theirs:
        notes_by_key[note_key(note)].append(note)
    by_hand: dict[str, HandRuling] = {}
    stale_hand: list[HandRuling] = []
    for ruling in hand:
        if ruling.ruling not in (HAND_USE, HAND_REPLACES):
            continue
        if not notes_by_key.get(ruling.key):
            stale_hand.append(ruling)
            continue
        # Once a hand match has been imported, the names it wrote let the automatic passes find
        # the same note next time - that is agreement, not a conflict. Only a different note is.
        already = matched.get(ruling.code)
        if already is not None and note_key(already) != ruling.key and ruling.ruling != HAND_REPLACES:
            raise SystemExit(f"{HAND_FILE}: {ruling.key} is ruled onto {ruling.code}, which the automatic "
                             f"passes already gave a note; rule `{HAND_REPLACES}` if this one should win")
        # Twins - their deck's accidental duplicates - carry the same content; the first stands.
        matched[ruling.code] = notes_by_key[ruling.key][0]
        by_hand[ruling.code] = ruling
    predating = sorted(c for c in matched if c != country_of(c) and country_of(c) in PREDATES_GEOSIWK)
    set_aside = {id(matched[c]) for c in predating}
    for code in predating:
        del matched[code]
    read_by_hand = {r.key for r in hand}
    # A note counts as placed if a pass gave it a code or the first pass set it aside as a twin.
    placed_now = {id(n) for n in matched.values()} | {id(n) for _, n in duplicates} | set_aside
    unread = [n for n in theirs if id(n) not in placed_now and note_key(n) not in read_by_hand]

    today = datetime.date.today().isoformat()

    def why_for(code: str) -> str:
        if code in by_hand:
            r = by_hand[code]
            return (f"imported {today} from the geosiwk Anki deck (the deck this note type comes from), "
                    f"matched by hand: their note {r.placeEng!r}"
                    + (f" under {r.admin!r}" if r.admin else " with no parent")
                    + f", ruled `{r.ruling}` in {HAND_FILE}, whose reason column gives the "
                    f"evidence and how to check it; nobody has checked the value itself")
        if code not in second.matched:
            return (f"imported {today} from the geosiwk Anki deck (the deck this note type comes "
                    f"from), matched on place name in both directions; nobody has checked it")
        how = ("without its type word" if code in second.loose else "whole")
        return (f"imported {today} from the geosiwk Anki deck (the deck this note type comes "
                f"from), matched {how} on one of the region's names or the English label or "
                f"aliases of its Wikidata item, the only such region in the note's country; "
                f"nobody has checked it")

    header, rows = read_table(args.notes)
    code_at = header.index(CODE_COLUMN)
    index_of = {f: i for i, f in enumerate(header) if f in EDITABLE_FIELDS}
    why_at = header.index(WHY_COLUMN) if WHY_COLUMN in header else None
    # The codes an earlier import from this deck wrote to - `imported.tsv` also records the
    # other importers, so the `#why` naming this deck is what tells them apart.
    previously = {c[code_at].strip() for c in rows
                  if why_at is not None and len(c) > why_at and "geosiwk" in c[why_at]}

    written: list[tuple[str, str]] = []
    current_name = {r["code"]: r["fields"].get("placeEng", "") for r in ours}
    kept_type_word: list[tuple[str, str, str]] = []
    kept_country_name: list[tuple[str, str, str]] = []
    skipped_by_hand: list[tuple[str, str]] = []
    skipped_occupied = 0
    for cells in rows:
        if len(cells) <= code_at:
            continue
        code = cells[code_at].strip()
        note = matched.get(code)
        if not note:
            continue
        while len(cells) < len(header):
            cells.append("")
        wrote_here = []
        for fname, i in index_of.items():
            value = str(note.get(fname, "") or "").replace("\t", " ")
            value = re.sub(r"\s*\n\s*", " ", value)
            value = normalise(fname, value)
            if not value:
                continue
            if code in by_hand and fname in by_hand[code].skip:
                skipped_by_hand.append((code, fname))
                continue
            if cells[i].strip():
                skipped_occupied += 1
                continue
            if fname == "placeEng" and "." not in code and "-" not in code:
                # A country's card name is also every subdivision's `admin`, and "Ivory Coast"
                # against "Côte d'Ivoire" is a naming decision (a country card takes its English
                # Wikipedia article title), not an import.
                kept_country_name.append((code, current_name.get(code, ""), value))
                continue
            if fname == "placeEng" and only_type_words_differ(current_name.get(code, ""), value):
                kept_type_word.append((code, current_name[code], value))
                continue
            cells[i] = value
            written.append((code, fname))
            wrote_here.append(fname)
        if wrote_here and why_at is not None:
            entries = attribution.parse(cells[why_at], ATTRIBUTABLE)
            for fname in wrote_here:
                entries.setdefault(fname, why_for(code))
            cells[why_at] = attribution.format(entries)
    unrowed = sorted(set(matched) - {c[code_at].strip() for c in rows if len(c) > code_at})

    print(f"their notes: {len(theirs)}   our rows: {len(rows)}")
    print(f"matched: {len(matched)}   ambiguous: {len(ambiguous)}   "
          f"duplicate: {len(duplicates)}   unmatched: {sum(unmatched_parent.values())}"
          f"   (accounted: {accounted}/{len(theirs)})")
    for note in ambiguous:
        print(f"   ambiguous, left alone: {note.get('placeEng', '')!r} "
              f"in {note.get('admin', '') or 'no parent'}")
    for code, note in duplicates:
        print(f"   duplicate note: {note.get('placeEng', '')!r} - {code} was already claimed")
    print(f"cells to write: {len(written)}   left alone because already filled: {skipped_occupied}")
    per_field = collections.Counter(f for _, f in written)
    for f in EDITABLE_FIELDS:
        if per_field[f]:
            print(f"   {f:<14} {per_field[f]:5d}")
    for code, ours_name, theirs in kept_country_name:
        print(f"country name left for a person: {code} is {ours_name!r}, geosiwk says {theirs!r}")
    if kept_type_word:
        print(f"placeEng kept where theirs differs only by a type word (the naming policy): "
              f"{len(kept_type_word)}, e.g. "
              + "; ".join(f"{c} {o!r} not {t!r}" for c, o, t in kept_type_word[:4]))
    print(f"second pass: {len(second.matched)} more matched "
          f"({len(second.loose)} only without a type word), {len(second.left)} still unmatched")
    print(f"by hand ({HAND_FILE}): {len(hand)} notes read, {len(by_hand)} used, "
          f"{len(skipped_by_hand)} of their text cells skipped by ruling, "
          f"{len(unread)} unplaced notes nobody has read")
    for ruling in stale_hand:
        print(f"   stale ruling, no such note in the deck: {ruling.key}")
    if predating:
        print(f"   {len(predating)} match(es) dropped because the country's subdivisions are newer than "
              f"geosiwk: {'; '.join(sorted({PREDATES_GEOSIWK[country_of(c)] for c in predating}))}")
    if unrowed:
        print(f"   {len(unrowed)} matched code(s) have no row in {args.notes}, text not written: "
              f"{', '.join(unrowed[:10])}")
    gone = sorted(previously - set(matched))
    if gone:
        print(f"   {len(gone)} code(s) the earlier import wrote to match no note now: "
              f"{', '.join(gone[:12])}")
    review = args.reports / "geosiwk-matches.tsv"
    with io.open(review, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, delimiter="\t", lineterminator="\n")
        writer.writerow(["pass", "code", "ours", "their admin", "their placeEng", "their placeOri"])
        names = {r["code"]: r["fields"].get("placeEng", "") for r in ours}
        for code, note in sorted(matched.items()):
            if code in previously:
                continue
            kind = ("hand" if code in by_hand else
                    ("loose" if code in second.loose else "second") if code in second.matched else "first")
            writer.writerow([kind, code, names.get(code, ""), note.get("admin", ""),
                             note.get("placeEng", ""), note.get("placeOri", "")])
        for note, why in second.left:
            writer.writerow(["left", "", why, note.get("admin", ""),
                             note.get("placeEng", ""), note.get("placeOri", "")])
    print(f"   every match to a code the earlier import did not write, and every note left: {review}")

    # --- flags and emblems ------------------------------------------------
    items: list[MediaItem] = []
    if not args.no_media:
        media_dir = args.apkg.parent / "media"
        media_problems: list[str] = []
        if not media_dir.is_dir():
            media_problems.append(f"no media folder beside the .apkg at {media_dir}")
        else:
            items, media_problems = media_plan(matched, media_dir)
            items = [i for i in items if not (i.code in by_hand and f"{i.role}{i.ordinal}" in by_hand[i.code].skip)]
        taken = taken_stems(args.assets)
        items = [i for i in items if Path(i.basename).stem not in taken or
                 (args.assets / i.basename).exists()]
        fresh = [i for i in items if not (args.assets / i.basename).exists()]
        megabytes = sum(i.source_path.stat().st_size for i in fresh) / 1e6
        by_role = collections.Counter(i.role for i in items)
        print(f"\nmedia: {len(items)} file(s) on matched notes "
              f"({by_role.get('flag', 0)} flag, {by_role.get('emblem', 0)} emblem); "
              f"{len(fresh)} to copy, {len(items) - len(fresh)} already present "
              f"({megabytes:.1f} MB)")
        without_url = sum(1 for i in fresh if not i.url)
        if without_url:
            print(f"   {without_url} arrive with no source URL")
        for problem in media_problems[:8]:
            print("   " + problem)
        if len(media_problems) > 8:
            print(f"   ... and {len(media_problems) - 8} more")

    if not args.apply:
        print("\ndry run; nothing written. Pass --apply to write.")
        return 0

    with safewrite.text_file(args.notes, encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    # The record accumulates. A second run fills nothing - every cell is already
    # occupied - so replacing the file with this run's writes would erase the provenance
    # of the first, and every imported value would start looking hand-checked.
    record = read_record(args.record) | set(written)
    args.record.parent.mkdir(parents=True, exist_ok=True)
    with safewrite.text_file(args.record, encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh, delimiter="\t", lineterminator="\n")
        writer.writerow(["code", "field"])
        writer.writerows(sorted(record))
    if items:
        import shutil

        args.assets.mkdir(parents=True, exist_ok=True)
        copied = []
        for item in items:
            target = args.assets / item.basename
            # Never overwrite. Somebody may have replaced an imported PNG with a better
            # SVG, and assets/ is the one tree that cannot be rebuilt from anything.
            if target.exists():
                continue
            shutil.copy2(item.source_path, target)
            copied.append(item)
        rows_added = write_attribution(args.attribution, copied)
        print(f"copied {len(copied)} media file(s) into {args.assets}, "
              f"{rows_added} new attribution row(s) in {args.attribution}")

    touched = update_status(args.status, sorted(record))
    print(f"\nwrote {args.notes}, {args.record} and {args.status} "
          f"({touched} group(s) marked 'imported')")
    return 0


def update_status(path: Path, written: list[tuple[str, str]]) -> int:
    """Mark every country x group this import touched as ``imported``.

    Factual rather than a judgement: those cells exist but nobody has checked them. An
    existing declaration is never downgraded - a group already marked ``checked`` stays
    checked, because a re-run filling one more blank does not un-review the rest.
    """
    from .statusfile import update

    existing = load_status(path)
    changes: dict[str, dict[str, str]] = {}
    for code, fname in written:
        group = GROUP_OF.get(fname)
        if group is None:
            continue
        country = country_of(code)
        current = existing.get(country, {}).get(group)
        if current in (None, "todo") and group not in changes.get(country, {}):
            changes.setdefault(country, {})[group] = "imported"

    # Written surgically (`src.statusfile`): a whole-file rewrite would drop every comment a
    # person had left in the file, and move hand-placed tables.
    update(path, changes, FIELD_GROUPS)
    return sum(len(groups) for groups in changes.values())


# --- the second pass: today's regions, bridged through Wikidata's names ----------------
#
# The first pass matches on exact folded names: on 2026-09-05 it placed 1,082 of their 1,555
# notes. The 470 it left (counted 2026-09-14) carried 632 flags and emblems, and about 212 of
# those notes are units this project has under another form of the name:
# "Harju" against "Harju maakond", "Alytus" against "Alytaus", Ukraine's oblasts, Russia's
# regions, whose native names fold to nothing in ASCII. Nine country cards - the Netherlands,
# the United States, Turkey and China among them - had no imported image at all.
#
# So the second pass matches on more names, never on looser rules: each region's own names
# plus the English label and aliases of the Wikidata item it is joined to by code. A name
# without its type word is tried only when no whole name matched, and a match must be the
# only candidate within the note's own country - counting regions already taken, so a note
# whose one match belongs to another note is refused rather than handed the runner-up.

TYPE_WORDS = frozenset((
    "autonomous", "county", "department", "district", "governorate", "krai", "kraj",
    "maakond", "municipality", "oblast", "of", "prefecture", "province", "region",
    "republic", "state", "the", "voivodeship",
))

NAMES_REPORT = "wikidata-names.json"

ALIAS_QUERY = """
SELECT ?item ?name WHERE {
  VALUES ?item { %s }
  { ?item rdfs:label ?name } UNION { ?item skos:altLabel ?name }
  FILTER(LANG(?name) = "en")
}
"""


ALTERNATIVES = re.compile(r"\s+/\s+|\s+-\s+|\s*\|\s*")


def name_keys(*names) -> tuple[set[str], set[str]]:
    """``(whole, loose)``: the folded names, and those plus each without its type words.

    A cell holding alternatives - their "Corse / Corsica", "Bender - Tighina", a dataset's
    pipe - counts as each alternative too. Only a *spaced* hyphen separates: "Ida-Viru" is one name.
    """
    whole, loose = set(), set()
    for name in [p for n in names if n for p in [n, *ALTERNATIVES.split(n)]]:
        if not name:
            continue
        whole.add(fold(name))
        bare = re.sub(r"\s*\([^)]*\)\s*$", "", name)
        words = [w for w in re.split(r"[\s\-]+", bare) if w.lower().strip(",.'") not in TYPE_WORDS]
        loose.add(fold(" ".join(words)))
    whole.discard("")
    loose.discard("")
    return whole, whole | loose


def regions_from_reports(reports_dir: Path) -> list[dict]:
    """Today's regions, in the manifest's shape, from ``reports/crosscheck.json``.

    That report carries every region's ``placeEng``, ``placeOri`` and ``admin`` exactly as
    the build resolves them, and is rewritten whenever a code is corrected - where the world
    manifests are only as fresh as the last full render, and an older manifest still holds
    codes since corrected (`EE-44` and `IN-CT`, which this project no longer has).
    """
    import json

    path = Path(reports_dir) / "crosscheck.json"
    if not path.exists():
        raise SystemExit(f"no {path}; run `geo-deck --crosscheck` first")
    by_code: dict[str, dict] = {}
    for row in json.loads(path.read_text(encoding="utf-8"))["rows"]:
        entry = by_code.setdefault(row["code"], {"code": row["code"], "fields": {}})
        entry["fields"]["placeEng"] = row["name"]
        if row["field"] in ("admin", "placeOri"):
            entry["fields"][row["field"]] = row["ours"] or ""
    return [by_code[c] for c in sorted(by_code)]


def pull_wikidata_names(records, session) -> dict[str, list[str]]:
    """``our code -> English label and aliases`` of each Wikidata item joined to it."""
    import time

    from .commons import _get
    from .wikidata import ENDPOINT

    codes_of: dict[str, list[str]] = collections.defaultdict(list)
    for record in records:
        for qid in record.item:
            codes_of[qid].append(record.code)
    out: dict[str, set[str]] = collections.defaultdict(set)
    qids = sorted(codes_of)
    for start in range(0, len(qids), 150):
        batch = qids[start:start + 150]
        response = _get(session, ENDPOINT,
                        params={"query": ALIAS_QUERY % " ".join("wd:" + q for q in batch),
                                "format": "json"},
                        accept="application/sparql-results+json")
        for b in response.json()["results"]["bindings"]:
            qid = b["item"]["value"].rsplit("/", 1)[-1]
            for code in codes_of.get(qid, ()):
                out[code].add(b["name"]["value"])
        time.sleep(1.0)
    return {code: sorted(names) for code, names in sorted(out.items())}


def wikidata_names(reports_dir: Path, refresh: bool = False) -> dict[str, list[str]]:
    """The label-and-alias pull, cached in ``reports/`` like every other pull."""
    import json

    from .wikidata import require_report

    path = Path(reports_dir) / NAMES_REPORT
    if path.exists() and not refresh:
        return json.loads(path.read_text(encoding="utf-8"))
    import requests

    names = pull_wikidata_names(require_report(reports_dir), requests.Session())
    path.write_text(json.dumps(names, ensure_ascii=False, indent=1), encoding="utf-8")
    return names


def only_type_words_differ(ours: str, theirs: str) -> bool:
    """True for ours "Vinnytsia Oblast" against their "Vinnytsia": theirs only drops a type word.

    The naming policy keeps a type word where English convention carries it, so a name is not
    replaced by one that merely drops it. The other direction is allowed, because there theirs
    is usually the conventional form: "Sofia Province" beside the city's "Sofia", "State of
    Mexico" for GADM's "México". Estonia's "maakond" is the local word rather than the English
    one, so it does not count.
    """
    english = TYPE_WORDS - {"maakond", "kraj"}

    def bare(name: str) -> str:
        name = re.sub(r"\s*\([^)]*\)\s*$", "", name or "")
        return fold(" ".join(w for w in re.split(r"[\s\-]+", name)
                             if w.lower().strip(",.'") not in english))

    return (bool(ours and theirs) and bare(ours) == bare(theirs)
            and len(fold(theirs)) < len(fold(ours)))


@dataclass(frozen=True)
class SecondPass:
    matched: dict[str, dict[str, str]]
    loose: frozenset[str]              # codes matched only once type words were dropped
    left: list[tuple[dict[str, str], str]]


def match_by_names(notes, regions, extra_names, claimed) -> SecondPass:
    """Match the notes the first pass left, on every name a region is known by.

    ``claimed`` is the codes the first pass already gave a note. They stay candidates - a
    note whose only match is claimed is refused, never moved on to a weaker match.
    """
    whole: dict[str, set[str]] = {}
    loose: dict[str, set[str]] = {}
    admin_of: dict[str, str] = {}
    for r in regions:
        f = r["fields"]
        whole[r["code"]], loose[r["code"]] = name_keys(
            f.get("placeEng", ""), f.get("placeOri", ""), *extra_names.get(r["code"], ()))
        admin_of[r["code"]] = f.get("admin", "")
    level0 = [c for c in whole if "." not in c and "-" not in c]

    def countries_named(admin: str) -> set[str]:
        w, l = name_keys(admin)
        w = w | {ADMIN_ALIASES.get(k, k) for k in w}
        return ({c for c in level0 if whole[c] & w}
                or {c for c in level0 if loose[c] & l})

    matched: dict[str, dict[str, str]] = {}
    by_loose: set[str] = set()
    left: list[tuple[dict[str, str], str]] = []
    for note in notes:
        w, l = name_keys(note.get("placeEng", ""), note.get("placeOri", ""))
        admin = (note.get("admin") or "").strip()
        if not admin:
            pool = level0
            w = w | {ADMIN_ALIASES.get(k, k) for k in w}
            # Never loosely at country level: "Republic of China" less its type words is
            # "China", which would hand their China note to Taiwan - measured, 2026-09-14.
            l = set()
        else:
            parents = countries_named(admin)
            if not parents:
                left.append((note, f"no country of ours is named {admin!r}"))
                continue
            names = set().union(*(whole[p] for p in parents))
            pool = [c for c in whole if c not in parents and (
                country_of(c) in parents
                or (c in level0 and name_keys(admin_of.get(c, ""))[0] & names))]
        hits = {c for c in pool if whole[c] & w}
        was_loose = not hits
        if was_loose:
            hits = {c for c in pool if loose[c] & l}
        if len(hits) > 1:
            left.append((note, f"ambiguous: {', '.join(sorted(hits))}"))
        elif not hits:
            left.append((note, "no region of ours in that country carries any of its names"))
        else:
            code = hits.pop()
            if code in claimed or code in matched:
                left.append((note, f"its one match, {code}, already has a note"))
            else:
                matched[code] = note
                if was_loose:
                    by_loose.add(code)
    return SecondPass(matched, frozenset(by_loose), left)


# --- the third pass: a person's reading of what no name could match ---------------------
#
# After the second pass 292 notes are unplaced, and 27 of them, read one by one on 2026-09-14,
# are units of ours: Egypt's eight governorates GADM romanises (`Ad Daqahliyah` for Dakahlia)
# and Wikidata has no item joined for, Moscow and Moscow Oblast (GADM's English for the oblast
# is `Moskva`), Guernsey spelled `Guernesey`, Ascension filed under "UK" where it belongs to
# Saint Helena, Republika Srpska under a misspelled parent. One automatic match is wrong too:
# County Cork carried Cork City's note.
#
# No rule reaches these without also reaching wrong places, so the reading is written down as
# data - one row per note, keyed on their `admin` and `placeEng` because the deck has nothing
# else - with the ruling and the evidence for it. Only `use` and `replaces` rows act.

# Countries whose current subdivisions are newer than the deck. A note for one of them describes
# a unit that has since changed territory, so its capital and flags can be wrong for the region a
# name still matches: Vietnam's 63 provinces became 34 in July 2025, and a merged province often
# took one partner's name and the other's capital. No pass imports onto these countries.
PREDATES_GEOSIWK = {
    "VNM": "geosiwk's 63 provinces predate the July 2025 merger into 34",
}

HAND_FILE = "geosiwk_hand.tsv"
HAND_COLUMNS = ("their_admin", "their_placeEng", "their_placeOri", "ruling", "code", "skip", "reason")
HAND_USE = "use"            # import this note onto `code`, less the fields in `skip`
HAND_REPLACES = "replaces"  # as `use`, and it takes `code` from the note the automatic passes gave it
HAND_QUESTION = "question"  # plausibly ours, but whether to use it is a decision for a person
HAND_NOT_USED = "not-used"  # not a unit this project has; `reason` says why
HAND_RULINGS = (HAND_USE, HAND_REPLACES, HAND_QUESTION, HAND_NOT_USED)


@dataclass(frozen=True)
class HandRuling:
    admin: str
    placeEng: str
    ruling: str
    code: str
    skip: frozenset[str]
    reason: str

    @property
    def key(self) -> tuple[str, str]:
        return (self.admin, self.placeEng)


def note_key(note: dict[str, str]) -> tuple[str, str]:
    """How a hand ruling names a note: their `admin` and `placeEng`, stripped of whitespace."""
    return ((note.get("admin") or "").strip(), (note.get("placeEng") or "").strip())


def load_hand(path: Path) -> list[HandRuling]:
    """The rulings, validated: a known ruling, a code where one acts, known field names to skip."""
    if not Path(path).exists():
        return []
    header, rows = read_table(Path(path))
    at = {name: header.index(name) for name in HAND_COLUMNS}
    slots = {field for _, _, field in IMAGE_SLOTS}
    out, problems = [], []
    for lineno, cells in enumerate(rows, start=2):
        cell = lambda name: cells[at[name]].strip() if at[name] < len(cells) else ""
        ruling = HandRuling(cell("their_admin"), cell("their_placeEng"), cell("ruling"), cell("code"),
                            frozenset(s.strip() for s in cell("skip").split(",") if s.strip()), cell("reason"))
        if ruling.ruling not in HAND_RULINGS:
            problems.append(f"line {lineno}: ruling {ruling.ruling!r} is not one of {HAND_RULINGS}")
        if ruling.ruling in (HAND_USE, HAND_REPLACES) and not ruling.code:
            problems.append(f"line {lineno}: a {ruling.ruling!r} ruling needs a code")
        unknown = ruling.skip - set(EDITABLE_FIELDS) - slots
        if unknown:
            problems.append(f"line {lineno}: cannot skip {sorted(unknown)}")
        if not ruling.reason:
            problems.append(f"line {lineno}: every ruling says why")
        out.append(ruling)
    if problems:
        raise SystemExit(f"{path}:\n  " + "\n  ".join(problems))
    return out


def taken_stems(assets_dir: Path) -> set[str]:
    """Every ``<code><role suffix>`` with a file, whatever its extension.

    An imported PNG later replaced by an SVG must not come back beside it: two files for one
    slot, and the build would have to guess.
    """
    if not Path(assets_dir).is_dir():
        return set()
    return {p.stem for p in Path(assets_dir).iterdir() if p.is_file()}


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

