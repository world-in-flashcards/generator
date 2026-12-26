"""WikiPron's scraped pronunciation lists, mirrored at one pinned commit.

WikiPron (CUNY-CL, https://github.com/CUNY-CL/wikipron) scrapes every English Wiktionary headword
that has an IPA transcription into one TSV per language, script and dialect (`word<TAB>ipa`, the
IPA segmented by spaces), broad `[/.../]` and narrow `[[...]]` apart. Used, as ruled 2026-10-20 by
Jens Nordmark (@nordmarj), as **an index for the word-by-word IPA join**: it
says which words English Wiktionary pronounces, and each word used on a card is then cited through
`src.wiktionary`'s own stored revision, never through this file.

    uv run python -m src.wikipron --fetch [--commit SHA]    # one archive of the commit; resumable
    uv run python -m src.wikipron --status
    uv run python -m src.wikipron --measure                 # what the join could fill, offline: reports/ipa_joined.json
    uv run python -m src.wikipron --store-words [--apply]   # the entries the join needs, through src.wiktionary
    uv run geo-deck --config config.toml --fill-ipa-joined [--apply]

**The join** (ruled 2026-10-18 and 2026-10-20 by Jens Nordmark (@nordmarj)): an empty `placeIPA` /
`capitalIPA`, or the missing labelled half of one, is joined word by word where **every** word it must
pronounce is a WikiPron headword *and* the stored English Wiktionary entry of that exact headword
gives, in the card's language's section and on a line for the card's variety, a first transcription
WikiPron's line confirms (:func:`confirm`). A word the entry does not confirm is not used, and its
cell is not written. The words are the half less a type word the card keeps (ruled 2026-09-15: it
need not be pronounced), except where the name without it is just an adjective (`Western Region`,
`Région du Sud`; ruled 2026-10-18), whose type word is pronounced. A name of one word is no join: an
entry for its spelling is a whole-name entry, the reading's to judge under the same-spelling rule.

**Which file** (:func:`sources_for`): the language's broad (phonemic, `/.../`) file, the unfiltered
one; a language WikiPron transcribes only narrowly takes its narrow file, the entry's `[...]` being
the only line it gives (phonemic over narrow, 2026-10-18, chooses only where both exist). **English
takes the UK file, the US only where no UK line exists** (ruled 2026-10-20); Portuguese the Brazil
file in Brazil and the Portugal file elsewhere (the reading's convention: Portuguese-speaking
Africa takes "(Portugal)"); Spanish Castilian in Spain and Equatorial Guinea, Latin America elsewhere. Another
language with several dialect files is refused until ruled.

**A spelling is not a word**, so the join refuses, never guesses (measured on every candidate, 2026-10-20):
a language written without its vowels (:data:`UNVOWELLED`: Arabic's `بني` is bunniyy in its entry,
Banī in Beni Abbes); an entry whose eligible lines disagree read loosely (a heteronym: `river`,
`crooked`, `lower`); a capitalised headword pronounced otherwise than the lower-case one (`Side` the
Turkish town, `Accra` the city beside `accra` the fritter); a word :data:`WORD_REFUSALS` names (the
ballet `pointe`, the article `The`); a letter or roman numeral; a French liaison. :data:`LINE_CHOICES`
takes the line the entry itself names for the use (`Saint`: "compound names in RP", /sənt/), and
:data:`CASE_CHOICES` the headword of a saint's name (`Joseph`).


One request: GitHub's archive of the pinned commit (:data:`COMMIT`), through
:class:`src.government.Hosts` (robots.txt read first). From it only ``data/scrape/tsv/*.tsv``,
``data/scrape/summary.tsv`` and the files :data:`KEEP` names are
extracted, each name checked so nothing can land outside the folder; WikiPron's own READMEs and
licence are kept under ``wikipron_*`` names beside our README.md. The archive is kept as served.

Licence: the code is Apache-2.0; the data is scraped from Wiktionary, CC BY-SA (the repository's
README says so). Stored under `data/`, never committed.
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import io
import re
import sys
import tarfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from . import datasets

REPO = "CUNY-CL/wikipron"
# WikiPron's master on 2026-10-20: "[ben, cym, eng, ...] Fix dialect XPath selectors", 2026-07-23, v2.2.0.
COMMIT = "d282e848a211ea31cfd730f0ced8bc8cdab9e83d"
DEST = datasets.path("wikipron")
INDEX = "index.tsv"
COLUMNS = ("file", "url", "bytes", "sha256", "fetched")
TSV = re.compile(r"data/scrape/tsv/([A-Za-z0-9_.-]+\.tsv)")
# The other files kept, renamed so none takes the folder's own README.md.
KEEP = {"data/scrape/summary.tsv": "summary.tsv", "data/scrape/README.md": "wikipron_scrape_README.md",
        "data/README.md": "wikipron_data_README.md", "README.md": "wikipron_README.md",
        "LICENSE.txt": "wikipron_LICENSE.txt"}


class WikipronProblem(ValueError):
    pass


def archive_url(commit: str = COMMIT) -> str:
    return f"https://codeload.github.com/{REPO}/tar.gz/{commit}"


def wanted(member_name: str) -> str | None:
    """The path to keep a member under, below the archive's one top folder, or None to skip it."""
    top, _, rest = member_name.partition("/")
    if not top or ".." in member_name.split("/"):
        return None
    tsv = TSV.fullmatch(rest)
    return f"tsv/{tsv.group(1)}" if tsv else KEEP.get(rest)


def extract(archive: Path, dest: Path, url: str, fetched: str) -> list[dict]:
    """Every kept member written under ``dest``, and its index row."""
    rows = []
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            target = wanted(member.name)
            if target is None or not member.isfile():
                continue
            raw = tar.extractfile(member).read()
            path = Path(dest) / target
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            rows.append({"file": target, "url": f"{url}#{member.name}", "bytes": len(raw),
                         "sha256": hashlib.sha256(raw).hexdigest(), "fetched": fetched})
    if not any(r["file"].startswith("tsv/") for r in rows):
        raise WikipronProblem(f"{archive} holds no data/scrape/tsv/*.tsv")
    return sorted(rows, key=lambda r: r["file"])


def write_index(rows: list[dict], dest: Path) -> None:
    path = Path(dest) / INDEX
    with io.open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(COLUMNS)
        for row in rows:
            writer.writerow([row[c] for c in COLUMNS])


def fetch(hosts, commit: str = COMMIT, dest: Path = DEST, now=None, log=print) -> int:
    """Download the commit's archive unless held, then extract and index it. Returns files kept."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    url = archive_url(commit)
    archive = dest / f"wikipron-{commit}.tar.gz"
    fetched = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    if not archive.exists():
        response = hosts.get(url, stream=True)
        if response.status_code != 200:
            raise WikipronProblem(f"{url} answered {response.status_code}")
        part = archive.with_suffix(".gz.part")
        with open(part, "wb") as handle:
            for chunk in response.iter_content(1 << 20):
                handle.write(chunk)
        part.replace(archive)
        log(f"archive {archive} {archive.stat().st_size:,} bytes")
    else:
        stamp = dest / "COMMIT"
        if stamp.exists():
            fetched = stamp.read_text(encoding="utf-8").split("\t")[2].strip() or fetched
    rows = extract(archive, dest, url, fetched)
    raw = archive.read_bytes()
    rows.insert(0, {"file": archive.name, "url": url, "bytes": len(raw),
                    "sha256": hashlib.sha256(raw).hexdigest(), "fetched": fetched})
    write_index(rows, dest)
    (dest / "COMMIT").write_text(f"{REPO}\t{commit}\t{fetched}\n", encoding="utf-8")
    return len(rows) - 1


# --- the index: a word in a language (and variety) -> WikiPron's transcriptions --------------------

SUMMARY = "summary.tsv"
VERSION = "WikiPron v2.2.0 (d282e848)"       # what a `#why` names as the index
WIKI = "enwiktionary"                        # WikiPron scrapes English Wiktionary only

# Line labels naming a variety, compared whole after a label is split at `,`, ` or `, ` and `.
VARIETY_MARKERS = {
    "UK, Received Pronunciation": ("Received Pronunciation", "RP", "UK", "British", "Standard Southern British",
                                   "SSB", "British English", "England"),
    "US, General American": ("General American", "GA", "GenAm", "US", "American"),
    "Portugal": ("Portugal", "European Portuguese"),
    "Brazil": ("Brazil", "Brazilian Portuguese"),
    "Castilian, Spain": ("Spain", "Castilian", "Spain, Equatorial Guinea"),
    "Latin America": ("Latin America", "Latin America, Philippines"),
}
# Our `language` cell's name -> WikiPron's (ISO or Wiktionary) language name, where they differ.
LANGUAGE_ALIASES = {"Mandarin Chinese": "Mandarin", "Standard Chinese": "Mandarin", "Filipino": "Tagalog",
                    "Guarani": "Paraguayan Guarani", "Guaraní": "Paraguayan Guarani", "Serbian": "Serbo-Croatian",
                    "Croatian": "Serbo-Croatian", "Bosnian": "Serbo-Croatian", "Montenegrin": "Serbo-Croatian",
                    "Sidama": "Sidamo", "Komi": "Komi-Zyrian",
                    # English Wikipedia's titles (ruled 2026-11-22 by Jens Nordmark (@nordmarj)) -> Wiktionary's headings
                    "Northern Sámi": "Northern Sami", "Chewa": "Chichewa", "Maldivian": "Dhivehi",
                    "Kalmyk Oirat": "Kalmyk", "Lule Sámi": "Lule Sami", "Southern Sámi": "Southern Sami",
                    "Sinhala": "Sinhalese", "Tetun": "Tetum", "Kiribati": "Gilbertese", "Iñupiaq": "Inupiaq",
                    "Gwichʼin": "Gwich'in"}
# A usage label that keeps a line out whatever its variety.
USAGE = re.compile(r"\b(obsolete|nonstandard|non-standard|dated|archaic|rare|proscribed|uncommon|"
                   r"colloquial|dialectal|regional|informal|careful|casual|rapid|historical|poetic)\b", re.I)


@dataclass(frozen=True)
class Source:
    """One WikiPron file: ``summary.tsv``'s row."""
    file: str
    iso: str
    name: str            # ISO 639 name
    section: str         # English Wiktionary's language heading
    script: str
    dialect: str
    broad: bool

    @property
    def markers(self) -> tuple[str, ...]:
        return VARIETY_MARKERS.get(self.dialect, ())

    @property
    def variety(self) -> str:
        return {"UK, Received Pronunciation": "UK", "US, General American": "US"}.get(self.dialect, self.dialect)


def sources(dest: Path = DEST) -> list[Source]:
    """Every unfiltered file ``summary.tsv`` lists."""
    out = []
    with io.open(Path(dest) / SUMMARY, encoding="utf-8") as handle:
        for row in csv.reader(handle, delimiter="\t"):
            if len(row) < 8 or row[6] != "False":
                continue
            out.append(Source(row[0], row[1], row[2], row[3], row[4], row[5], row[7] == "Broad"))
    return out


def script_of(text: str) -> str:
    """The Unicode script of the first letter (``LATIN``, ``CYRILLIC`` ...), or ``""``."""
    import unicodedata

    for ch in text:
        if ch.isalpha():
            try:
                return unicodedata.name(ch).split()[0]
            except ValueError:
                return ""
    return ""


def sources_for(language: str, country: str, dest: Path = DEST, all_sources=None, text: str = "") -> tuple[list[Source], str]:
    """``(files in the order asked, "")`` for a card's language and country (alpha-3), or ``([], why not)``.
    Where the language has files in several scripts, ``text`` picks the one it is written in."""
    name = LANGUAGE_ALIASES.get(language, language)
    pool = [s for s in (all_sources if all_sources is not None else sources(dest))
            if name in (s.name, s.section)]
    if not pool:
        return [], f"WikiPron has no file for {language}"
    if len({s.script for s in pool}) > 1:
        script = script_of(text)
        pool = [s for s in pool if s.script.upper() == script]
        if not pool:
            return [], f"WikiPron has no {language} file in the name's script"
    broad = [s for s in pool if s.broad]
    pool = broad or pool
    dialects = {s.dialect for s in pool}
    if dialects == {""}:
        return pool[:1], ""
    by = {s.dialect: s for s in pool}
    if pool[0].iso == "eng":
        order = ["UK, Received Pronunciation", "US, General American"]
    elif pool[0].iso == "por":
        order = ["Brazil"] if country == "BRA" else ["Portugal"]
    elif pool[0].iso == "spa":
        order = ["Castilian, Spain"] if country in ("ESP", "GNQ") else ["Latin America"]
    elif len(dialects) == 1:
        order = list(dialects)
    else:
        return [], f"{language}: several dialect files ({', '.join(sorted(dialects))}), none ruled"
    chosen = [by[d] for d in order if d in by]
    return (chosen, "") if chosen else ([], f"{language}: no file for the ruled variety")


_TABLES: dict[str, dict[str, list[str]]] = {}


def table(source: Source, dest: Path = DEST) -> dict[str, list[str]]:
    """``word -> [transcription, ...]`` of one file, in its order (read once per process)."""
    key = str(Path(dest) / "tsv" / source.file)
    if key not in _TABLES:
        out: dict[str, list[str]] = {}
        with io.open(key, encoding="utf-8") as handle:
            for line in handle:
                word, _, ipa = line.rstrip("\n").partition("\t")
                if word and ipa:
                    out.setdefault(word, []).append(ipa)
        _TABLES[key] = out
    return _TABLES[key]


@dataclass(frozen=True)
class Hit:
    """A word found in the index: the exact headword (the card's spelling, or its first letter
    lowered), the file it is in, and WikiPron's transcriptions of it."""
    word: str
    headword: str
    source: Source
    transcriptions: tuple[str, ...]


def lookup(word: str, srcs: list[Source], dest: Path = DEST) -> Hit | None:
    """The first file in ``srcs`` that lists the word - its exact spelling first, then with its
    first letter lowered (`District` -> `district`) - so a UK line always beats a US one."""
    forms = [word] + ([word[0].lower() + word[1:]] if word[:1].isupper() else [])
    for source in srcs:
        entries = table(source, dest)
        for form in forms:
            if form in entries:
                return Hit(word, form, source, tuple(entries[form]))
    return None


_LOOSE = str.maketrans({"ɪ": "i", "ʊ": "u", "ɛ": "e", "ɔ": "o", "æ": "a", "ɑ": "a", "ɒ": "o", "ə": "e", "ɜ": "e",
                        "ʌ": "a", "ɐ": "a", "ɹ": "r", "ɾ": "r", "ʁ": "r", "ː": None, "ɚ": "er", "ɝ": "er",
                        "ʉ": "u", "ɵ": "o", "ɘ": "e"})


def readings(transcriptions) -> set[str]:
    """The readings of several transcriptions, folded loosely (vowel quality and length, the r's):
    for telling two headwords apart, where two entries' notations differ (`/kæt/`, `/kat/`)."""
    out = set()
    for t in transcriptions or ():
        out |= {re.sub(r"(.)\1+", r"\1", r.translate(_LOOSE)) for r in comparable(t)}
    return out


# Where the capitalised and the lower-case headword are different words, the one the name is made of.
# (section, word) -> (headword, why). Read by :func:`case_conflict`.
CASE_CHOICES: dict[tuple[str, str], tuple[str, str]] = {
    ("English", "Joseph"): ("Joseph", "a saint's name (Saint Joseph): the given name's entry, not joseph the cloak"),
}


def case_conflict(hit: Hit, srcs: list[Source], dest: Path = DEST) -> str:
    """Why the capitalised and the lower-case headword cannot be told apart, or ``""``. A spelling
    capitalised in the name may be a proper noun of its own (`Side` the Turkish town, `Accra` the
    city) where the lower-case headword is a common word (`side`, `accra` the fritter): where one file
    pronounces the two with nothing in common, or the lower-case form was taken while the capitalised
    one is pronounced in a way the lower-case is not, the word is a homograph and is not joined."""
    word = hit.word
    if not word[:1].isupper():
        return ""
    chosen = CASE_CHOICES.get((hit.source.section, word))
    if chosen:
        return "" if hit.headword == chosen[0] else f"{word}: the name's word is the headword {chosen[0]}"
    low = word[0].lower() + word[1:]
    pairs = [(table(s, dest).get(word), table(s, dest).get(low)) for s in srcs]
    for exact, lower in pairs:
        if exact and lower and not readings(exact) & readings(lower):
            return f"{word} and {low} are pronounced differently: a homograph"
    if hit.headword == low:
        lower_all = readings([t for _, lower in pairs if lower for t in lower])
        exact_all = readings([t for exact, _ in pairs if exact for t in exact])
        if exact_all - lower_all:
            return f"{word}, a headword of its own, is pronounced otherwise than {low}: a homograph"
    return ""


# --- the comparison: a Wiktionary line against WikiPron's ----------------------------------------


def comparable(transcription: str) -> set[str]:
    """Every reading of a transcription, normalised as :func:`src.g2p.matches` compares (brackets,
    ties, syllable dots, spaces, stress and the shared folds dropped), optional parts expanded."""
    from . import g2p

    out = set()
    for variant in g2p._variants(transcription):
        segments, *_ = g2p._split(g2p._norm(variant, ""))
        if segments:
            out.add(segments)
    return out


def labels(line: str) -> list[str]:
    """The parenthesised labels of a pronunciation line, transcriptions and footnotes taken out."""
    from .wiktionary import TRANSCRIPTION

    bare = TRANSCRIPTION.sub(" ", re.sub(r"\[\d+\]|\b(?:IPA|API)\s*\(key\)", " ", line))
    return [m.strip() for m in re.findall(r"\(([^()]*)\)", bare) if m.strip()]


def line_transcriptions(line: str, broad: bool) -> list[str]:
    """The line's transcriptions of the wanted kind, in order: ``/.../`` for a broad file, ``[...]``
    for a narrow one (a French ``\\...\\`` counts as broad)."""
    from .wiktionary import TRANSCRIPTION

    out = []
    for m in TRANSCRIPTION.finditer(re.sub(r"\[\d+\]", " ", line)):
        t = m.group(0)
        if not re.search(r"[^\d\s]", t[1:-1]):
            continue
        if broad == (t[0] in "/\\"):
            out.append(t)
    return out


def eligible(line_labels: list[str], source: Source) -> bool:
    """A line speaks for the file's variety: no label at all, or a label naming the variety (and no
    usage label such as `obsolete`). A language without varieties takes unlabelled lines only - a
    labelled one is a dialect's, taken only by a reader who knows the dialect is spoken there."""
    if any(USAGE.search(lab) for lab in line_labels):
        return False
    if not line_labels:
        return True
    if not source.markers:
        return False
    pieces = {p.strip() for lab in line_labels for p in re.split(r",|\bor\b|\band\b|;", lab)}
    return bool(pieces & set(source.markers)) or any(lab in source.markers for lab in line_labels)


@dataclass(frozen=True)
class Confirmed:
    word: str
    headword: str
    ipa: str             # the entry's own transcription, as it writes it
    cite: str            # wiki:enwiktionary:<pageid>@<revid>
    section: str
    variety: str
    line: str = ""       # why a line other than the first was taken (LINE_CHOICES)


def confirm(record: dict, hit: Hit) -> tuple[Confirmed | None, str]:
    """``(the word's IPA, "")`` where the stored entry of ``hit.headword`` gives, in the section of
    the file's language on a line for its variety, a first transcription WikiPron lists; else
    ``(None, why not)``. Several lines disagreeing (a heteronym such as `crooked`) is refused, never
    guessed between."""
    from .wiktionary import pronunciation_lines

    if not record:
        return None, "no stored entry"
    if record.get("title") != hit.headword:
        return None, f"the stored entry is titled {record.get('title')!r}, not the exact headword"
    source = hit.source
    lines = [line for head, line in pronunciation_lines(record.get("rendered", "")) if head == source.section]
    if not lines:
        return None, f"the entry has no pronunciation line in its {source.section} section"
    choice = LINE_CHOICES.get((source.section, hit.headword))
    usable = [(line, line_transcriptions(line, source.broad)) for line in lines
              if (choice[0] in line if choice else eligible(labels(line), source))]
    usable = [(line, ts) for line, ts in usable if ts][:1 if choice else None]
    if not usable:
        return None, f"no {source.section} line for {source.variety or 'the language'} " \
                     f"gives a {'/phonemic/' if source.broad else '[narrow]'} transcription"
    # Two lines are one pronunciation where they agree read loosely (`/blæk/` and the newer RP `/blak/`);
    # where they do not (`/ˈɹɪvə/`, `/ˈɹaɪvə/`) the spelling is two words and neither is taken.
    loose = [readings(ts) for _, ts in usable]
    for a in range(len(loose)):
        for b in range(a + 1, len(loose)):
            if not loose[a] & loose[b]:
                return None, "several lines give different pronunciations: " + \
                    " | ".join(ts[0] for _, ts in usable)
    first = usable[0][1][0]
    wikipron = set().union(*(comparable(t) for t in hit.transcriptions))
    if not comparable(first) & wikipron:
        return None, f"the entry's {first} is not WikiPron's {' | '.join(hit.transcriptions)}"
    return Confirmed(hit.word, hit.headword, first, f"wiki:{record['wiki']}:{record['pageid']}@{record['revid']}",
                     source.section, source.variety, choice[1] if choice else ""), ""


# --- the words' entries, stored through src.wiktionary ---------------------------------------------

ENTRIES = "entries.tsv"
ENTRY_COLUMNS = ("headword", "wiki", "pageid", "revid", "file", "status", "checked")


def read_entries(dest: Path = DEST) -> dict[str, dict]:
    from . import wikipedia

    return {r["headword"]: r for r in wikipedia.read_tsv(Path(dest) / ENTRIES)}


def stored_by_title(store: Path | None = None) -> dict[str, str]:
    """``title -> file`` of every English Wiktionary entry already stored (the wiktionary pull's
    index and this module's own), so a word stored once is never asked for again."""
    from . import wikipedia, wiktionary

    store = Path(store or wikipedia.DEST)
    out = {}
    for row in wikipedia.read_tsv(store / wiktionary.INDEX_FILE):
        if row.get("wiki") == WIKI and row.get("file") and (store / row["file"]).exists():
            out.setdefault(row["title"], row["file"])
    return out


def record_for(headword: str, entries: dict[str, dict], titled: dict[str, str], store: Path | None = None) -> dict:
    from . import wikipedia

    store = Path(store or wikipedia.DEST)
    row = entries.get(headword)
    file = (row or {}).get("file") or titled.get(headword)
    if not file or not (store / file).exists():
        return {}
    return wikipedia._stored(store / file) or {}


def store_words(headwords, dest: Path = DEST, store: Path | None = None, http=None, today: str | None = None,
                say=print) -> collections.Counter:
    """Look each headword up by its exact title in English Wiktionary and store the entry through
    :mod:`src.wiktionary` (one revision each, the wiki's own pause between requests). An entry
    already stored is reused; a redirect is no entry for that spelling."""
    import datetime as dt

    from . import wikipedia, wiktionary

    store = Path(store or wikipedia.DEST)
    today = today or dt.date.today().isoformat()
    entries = read_entries(dest)
    titled = stored_by_title(store)
    counts: collections.Counter = collections.Counter()
    wanted = []
    for word in dict.fromkeys(headwords):
        if word in entries and entries[word]["status"] in ("stored", "reused", "missing", "redirect",
                                                           "no-transcription"):
            counts["known"] += 1
        elif word in titled:
            pageid = Path(titled[word]).stem
            rec = wikipedia._stored(store / titled[word]) or {}
            entries[word] = {"headword": word, "wiki": WIKI, "pageid": pageid, "revid": rec.get("revid", ""),
                             "file": titled[word], "status": "reused", "checked": today}
            counts["reused"] += 1
        else:
            wanted.append(word)
    say(f"wikipron: {len(wanted)} headwords to look up in {WIKI}; {counts['known'] + counts['reused']} already known")

    def checkpoint():
        rows = sorted(entries.values(), key=lambda r: r["headword"])
        wikipedia.write_tsv(Path(dest) / ENTRIES, ENTRY_COLUMNS, rows)

    if wanted:
        http = http or wikipedia._session()
        for start in range(0, len(wanted), 50):
            batch = wanted[start:start + 50]
            info = wiktionary.entry_info(http, WIKI, batch)
            for word in batch:
                found = info.get(word, {"missing": True})
                row = {"headword": word, "wiki": WIKI, "pageid": "", "revid": "", "file": "", "checked": today}
                if found.get("missing"):
                    entries[word] = {**row, "status": "missing"}
                    counts["missing"] += 1
                    continue
                if found.get("redirected_from") or found["title"] != word:
                    entries[word] = {**row, "status": "redirect", "pageid": found["pageid"]}
                    counts["redirect"] += 1
                    continue
                file = wikipedia.page_file(WIKI, found["pageid"])
                held = wikipedia._stored(store / file)
                if held and int(held.get("revid", 0)) == found["revid"]:
                    entries[word] = {**row, "status": "reused", "pageid": found["pageid"],
                                     "revid": found["revid"], "file": file}
                    counts["reused"] += 1
                    continue
                try:
                    parsed = wiktionary.parse_revision(http, WIKI, found["revid"])
                except Exception as exc:      # noqa: BLE001 - one word failing is not the end of the run
                    say(f"  {word!r}: parse failed: {str(exc)[:120]}")
                    entries[word] = {**row, "status": "error", "pageid": found["pageid"], "revid": found["revid"]}
                    counts["error"] += 1
                    continue
                if not wiktionary.transcriptions(parsed["html"]):
                    entries[word] = {**row, "status": "no-transcription", "pageid": found["pageid"],
                                     "revid": found["revid"]}
                    counts["no-transcription"] += 1
                    continue
                file = wiktionary.store(store, wiktionary.entry_record(WIKI, found, parsed, today))
                entries[word] = {**row, "status": "stored", "pageid": found["pageid"], "revid": parsed["revid"],
                                 "file": file}
                counts["stored"] += 1
            checkpoint()
            say(f"  {min(start + 50, len(wanted))}/{len(wanted)}: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    checkpoint()
    return counts


# --- the join: which cells, which words ---------------------------------------------------------

# A name that, less its type word, is just an adjective keeps the type word in its IPA (ruled
# 2026-10-18: `Western Province`, Cameroon's `Région du Sud`). Compared lower-cased.
ADJECTIVES = {
    "English": {"central", "northern", "southern", "eastern", "western", "north", "south", "east", "west",
                "north east", "north west", "south east", "south west", "northeast", "northwest", "southeast",
                "southwest", "north-east", "north-west", "south-east", "south-west", "north eastern",
                "north western", "south eastern", "south western", "north-eastern", "north-western",
                "south-eastern", "south-western", "upper", "lower", "middle", "inner", "outer", "far north",
                "far west", "far western", "mid-western", "midwestern", "far-western"},
    "French": {"nord", "sud", "est", "ouest", "centre", "nord-ouest", "nord-est", "sud-ouest", "sud-est",
               "extrême-nord", "central", "centrale"},
    "Portuguese": {"norte", "sul", "leste", "oeste", "centro", "central", "nordeste", "noroeste", "sudeste",
                   "sudoeste"},
    "Spanish": {"norte", "sur", "este", "oeste", "centro", "central", "noreste", "noroeste", "sureste", "suroeste"},
}
# French joins across a written final consonant before a vowel may hide a liaison: refused.
LIAISON = re.compile(r"[sxztdnp]$", re.I)
VOWEL_START = re.compile(r"^[aeiouyhàâäéèêëîïôöûüœæ]", re.I)


def spoken(half: str, language: str, country: str = "") -> tuple[str, str, bool]:
    """``(the words the IPA pronounces, the type word left out or "", pronounced_type_word)``; ``country``, the card's
    alpha-3, adds its words of `type_words.tsv` (`wiktionary.country_type_words`)."""
    from . import wiktionary

    name = re.sub(r"\s*\([^)]*\)\s*$", "", half.strip())
    short, word = wiktionary.less_type_word(name, country)
    if not short:
        return name, "", False
    if short.lower() in ADJECTIVES.get(language, set()):
        return name, "", True
    return short, word.strip(), False


def tokens(text: str) -> list[str]:
    return [t.strip(",") for t in text.split() if t.strip(",")]


@dataclass
class Word:
    word: str
    hit: Hit | None = None
    confirmed: Confirmed | None = None
    why_not: str = ""
    hyphened: bool = False     # joined to the word before it by a hyphen

    def headword_is_word(self) -> bool:
        return self.confirmed is None or self.confirmed.headword == self.word


def words_for(text: str, srcs: list[Source], dest: Path = DEST) -> list[Word]:
    """The words of ``text``: each token found whole, else - a hyphenated one - part by part."""
    out = []
    for token in tokens(text):
        hit = lookup(token, srcs, dest)
        if hit or "-" not in token.strip("-"):
            out.append(Word(token, hit, why_not="" if hit else "not in WikiPron"))
            continue
        for k, part in enumerate(p for p in token.split("-") if p):
            h = lookup(part, srcs, dest)
            out.append(Word(part, h, why_not="" if h else "not in WikiPron", hyphened=k > 0))
    for w in out:
        why = word_refusal(w) or (case_conflict(w.hit, srcs, dest) if w.hit else "")
        if why:
            w.hit, w.why_not = None, why
    return out


# Words measured on 2026-10-20 to be the wrong word under the right spelling - a homograph
# in the card's language's section, never the word the name is made of - or a word whose pronunciation
# changes in the name. (language, headword as the card spells it) -> why. Read by :func:`word_refusal`.
WORD_REFUSALS: dict[tuple[str, str], str] = {
    ("English", "Pointe"): "English pointe is the ballet term (/pwæ̃t/), not the French word of Dominica's Pointe Michel",
    ("English", "la"): "English la is the musical note, not the French article of Savanna-la-Mar",
    ("English", "Mar"): "English mar is the verb, not the Spanish word of Savanna-la-Mar",
    ("English", "San"): "English san is the clipping of sanatorium, not the Spanish San of San Fernando",
    ("English", "The"): "the article's form depends on the word after it; its entry's first line is not the name's",
    ("English", "and"): "a function word: the entry's first line is its stressed form, not the one in running speech",
}
# Where the entry itself names the line for the use a name makes of the word, that line is taken
# instead of the first. (section, headword) -> (text the line carries, why).
LINE_CHOICES: dict[tuple[str, str], tuple[str, str]] = {
    ("English", "Saint"): ("compound names in RP", "the entry's own line for compound names in RP"),
}
# Scripts written without their vowels: a spelling names several words (بني is bunniyy, brown, in
# its entry, where Beni Abbes says Banī), so no headword is the name's word. Arabic's route is a
# sourced vowelled form (ruled 2026-10-20 by Jens Nordmark (@nordmarj)), not this join.
UNVOWELLED = {"Arabic", "Persian", "Dari", "Urdu", "Pashto", "Sindhi", "Hebrew", "Yiddish", "Balochi"}
LETTER_OR_NUMERAL = re.compile(r"[A-Za-z]|[IVXLCDM]+")


def word_refusal(word: Word) -> str:
    if LETTER_OR_NUMERAL.fullmatch(word.word):
        return "a letter or a roman numeral, not a word"
    if word.hit:
        why = WORD_REFUSALS.get((word.hit.source.section, word.word))
        if why:
            return why
    return ""


def liaison(words: list[Word], language: str) -> str:
    if language != "French":
        return ""
    for a, b in zip(words, words[1:]):
        if LIAISON.search(a.word) and VOWEL_START.match(b.word):
            return f"a possible liaison between {a.word} and {b.word}"
    return ""


def construct_state(words: list[Word], language: str) -> str:
    """An Arabic word ending in tāʾ marbūṭa before another (`مدينة الكويت`) is read in the construct
    state, its ة a /t/ the stand-alone entry does not pronounce: no word-by-word join."""
    if language != "Arabic":
        return ""
    for a, b in zip(words, words[1:]):
        if a.word.endswith("ة") and not b.hyphened:
            return f"the construct state: {a.word} before {b.word}"
    return ""


@dataclass
class Half:
    """One half of one cell the join may fill."""
    code: str
    field: str
    native_field: str
    half: str
    language: str
    country: str
    label: str            # "" where the cell is written unlabelled
    text: str = ""        # what the IPA pronounces
    left_out: str = ""    # the type word the card keeps and the IPA leaves out
    type_pronounced: bool = False
    sources: list[Source] = field(default_factory=list)
    words: list[Word] = field(default_factory=list)
    refused: str = ""     # why the half cannot be joined, before any entry is read

    def missing(self) -> list[Word]:
        return [w for w in self.words if not w.hit]

    def ipa(self) -> str:
        """The join, in the notation the files give: ``/a b/`` or ``[a b]``."""
        inner = " ".join(w.confirmed.ipa[1:-1] for w in self.words)
        return f"/{inner}/" if self.sources[0].broad else f"[{inner}]"


def halves_to_join(rows: list[dict[str, str]], dest: Path = DEST, stored_whole=None) -> tuple[list[Half], collections.Counter]:
    """Every empty IPA cell (or empty labelled half) whose native field is filled, as halves to join,
    and a tally of the halves left alone and why. ``stored_whole``: ``title -> {sections}`` of the
    stored Wiktionary entries that pronounce a whole name (the reading's to use, never a join's)."""
    from . import notedata, wikipedia, wiktionary

    all_sources = sources(dest)
    stored_whole = stored_whole or {}
    other = {"placeIPA": "capitalIPA", "capitalIPA": "placeIPA"}
    out: list[Half] = []
    tally: collections.Counter = collections.Counter()
    for row in rows:
        code = row["code"]
        country = notedata.country_of(code)
        languages = wikipedia.split_languages(row.get("language", ""))
        non_english = [l for l in languages if l != "English"]
        for fld, native_field in wiktionary.SOURCE_OF.items():
            native = (row.get(native_field) or "").strip()
            cell = (row.get(fld) or "").strip()
            if not native or native == notedata.SENTINEL or cell == notedata.SENTINEL:
                continue
            parts = ipa_parts(cell) if cell else []
            if cell and parts[0][0] == "":
                continue
            have = {label for label, _ in parts}
            halves = wiktionary.halves(native, row.get("language", ""))
            for half, langs in halves:
                ours = [l for l in langs if l != "English"] or list(langs)
                if not ours:
                    continue
                lang = ours[0]
                if lang in have:
                    continue
                label = "" if (len(halves) == 1 and not cell and
                               (non_english == [lang] or (lang == "English" and not non_english))) else lang
                h = Half(code, fld, native_field, half, lang, country, label)
                h.text, h.left_out, h.type_pronounced = spoken(half, lang, country)
                tally["halves"] += 1
                srcs, why_not = sources_for(lang, country, dest, all_sources, text=h.text)
                h.sources = srcs
                if why_not:
                    h.refused = why_not
                elif lang in UNVOWELLED:
                    h.refused = f"{lang} is written without its vowels: a spelling is no word"
                elif {wiktionary_section(lang)} & (stored_whole.get(half, set()) | stored_whole.get(h.text, set())):
                    h.refused = "a stored Wiktionary entry pronounces the whole name: the reading's"
                else:
                    twin = (row.get(wiktionary.SOURCE_OF[other[fld]]) or "").strip()
                    if twin and (row.get(other[fld]) or "").strip() and \
                            any(h.text == spoken(t, lang, country)[0] for t, _ in wiktionary.halves(twin, row.get("language", ""))):
                        h.refused = "the row's other field shares the name and has an IPA (the shared-name rule)"
                    else:
                        h.words = words_for(h.text, srcs, dest)
                        if len(h.words) < 2:
                            h.refused = "one word: an entry for it is a whole-name entry, the reading's"
                        else:
                            h.refused = liaison(h.words, lang) or construct_state(h.words, lang)
                out.append(h)
    return out, tally


def wiktionary_section(language: str) -> str:
    return LANGUAGE_ALIASES.get(language, language)


IPA_LABEL = re.compile(r"(?:^|\s+-\s+)([^\[\]/:]+?)\s+:\s+")


def ipa_parts(cell: str) -> list[tuple[str, str]]:
    """``[(label, transcription)]`` of an IPA cell (``Russian : [...] - Tatar : [...]``); one
    ``("", cell)`` where it carries no label. As the derived fill reads a cell."""
    found = list(IPA_LABEL.finditer(cell))
    if not found or found[0].start() != 0:
        return [("", cell.strip())]
    return [(m.group(1).strip(), cell[m.end():(found[k + 1].start() if k + 1 < len(found) else len(cell))].strip())
            for k, m in enumerate(found)]


def stored_whole_names(store: Path | None = None) -> dict[str, set[str]]:
    """``title -> {language sections}`` of the entries the Wiktionary pull stored for whole names."""
    from . import wikipedia, wiktionary

    store = Path(store or wikipedia.DEST)
    out: dict[str, set[str]] = collections.defaultdict(set)
    for row in wikipedia.read_tsv(store / wiktionary.INDEX_FILE):
        path = store / (row.get("file") or "")
        if row.get("status") not in ("stored", "reused") or not row.get("file") or not path.exists():
            continue
        record = wikipedia._stored(path) or {}
        for head, _ in wiktionary.pronunciation_lines(record.get("rendered", "")):
            out[row["title"]].add(head)
    return out


def measure(notes: Path, store: bool = False, apply: bool = False, out: Path = Path("reports/ipa_joined.json"),
            say=print) -> int:
    """The coverage of the join, offline: halves, halves fully indexed, by language; the most-missed
    words; then - where the entries are stored - the halves every word of which is confirmed.
    ``store`` looks up the entries the fully indexed halves need (``apply`` to fetch them)."""
    import json

    rows = rows_of(notes)
    halves, tally = halves_to_join(rows, stored_whole=stored_whole_names())
    by_lang: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    missed: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    refused: collections.Counter = collections.Counter()
    for h in halves:
        c = by_lang[h.language]
        c["halves"] += 1
        if h.refused:
            refused[f"{h.language}: {re.sub(r'between .*', 'between two words', h.refused)}"] += 1
            if not h.words:
                continue
        c["two words or more"] += len(h.words) >= 2
        if h.refused:
            continue
        miss = h.missing()
        if not miss:
            c["every word indexed"] += 1
        elif len(miss) == 1:
            c["one word missing"] += 1
        for w in miss:
            missed[h.language][w.word + (f" [type word kept]" if h.type_pronounced else "")] += 1
    if store:
        heads = sorted({w.hit.headword for h in halves if not h.refused and not h.missing() for w in h.words})
        say(f"{len(heads)} headwords needed by the fully indexed halves")
        if apply:
            store_words(heads, say=say)
        else:
            known = read_entries()
            titled = stored_by_title()
            say(f"  {sum(1 for w in heads if w in known or w in titled)} already stored or known; "
                f"{sum(1 for w in heads if w not in known and w not in titled)} to fetch (pass --apply)")
    confirm_halves(halves)
    why_not: collections.Counter = collections.Counter()
    for h in halves:
        if h.refused or h.missing():
            continue
        bad = [w for w in h.words if not w.confirmed]
        if bad:
            for w in bad:
                why_not[f"{h.language}: {w.why_not.split(':')[0][:90]}"] += 1
        else:
            by_lang[h.language]["every word confirmed"] += 1
    report = {"by_language": {k: dict(v) for k, v in sorted(by_lang.items(), key=lambda kv: -kv[1]["halves"])},
              "refused_before_lookup": dict(refused.most_common()),
              "most_missed": {k: v.most_common(40) for k, v in sorted(missed.items(), key=lambda kv: -sum(kv[1].values()))},
              "unconfirmed_words": dict(why_not.most_common())}
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    for lang, c in list(report["by_language"].items())[:30]:
        say(f"  {lang:28} " + ", ".join(f"{k} {v}" for k, v in c.items()))
    say(f"wrote {out}")
    return 0


def rows_of(path: Path) -> list[dict[str, str]]:
    from . import notedata

    header, rows = notedata.read_table(Path(path))
    return [dict(zip(header, r + [""] * (len(header) - len(r)))) | {"code": r[0].strip()}
            for r in rows if r and r[0].strip()]


def confirm_halves(halves: list[Half], dest: Path = DEST, store: Path | None = None) -> None:
    """Read each word's stored entry and confirm WikiPron's line against it (in place)."""
    entries = read_entries(dest)
    titled = stored_by_title(store)
    for h in halves:
        if h.refused or h.missing():
            continue
        for w in h.words:
            w.confirmed, w.why_not = confirm(record_for(w.hit.headword, entries, titled, store), w.hit)


def why_text(h: Half, today: str) -> str:
    """The `#why` entry of a joined half."""
    words = " ; ".join(
        f"{w.word}{'' if w.headword_is_word() else f' (as {w.confirmed.headword})'} {w.confirmed.cite} "
        f"({w.confirmed.section}{', ' + w.confirmed.variety + ' line' if w.confirmed.variety else ''}"
        f"{', ' + w.confirmed.line if w.confirmed.line else ''}) {w.confirmed.ipa}"
        for w in h.words)
    lead = f"the {h.language} half " if h.label else ""
    text = (f"{lead}joined word by word {today} from {h.native_field}: {words}; {VERSION} as the index "
            f"(ruled 2026-10-18 and 2026-10-20 by Jens Nordmark (@nordmarj))")
    if h.left_out:
        text += f"; the type word the card keeps ({h.left_out}) is not pronounced (ruled 2026-09-15)"
    if h.type_pronounced:
        text += "; the type word pronounced, the name without it being just an adjective (ruled 2026-10-18)"
    return text


@dataclass
class Write:
    """One cell the join writes: its new value and the `#why` text of each half joined."""
    code: str
    field: str
    value: str
    whys: list[str]
    halves: list[Half]


def plan_fill(rows: list[dict[str, str]], halves: list[Half], today: str) -> list[Write]:
    """The cells to write: a cell is written where at least one of its halves has every word
    confirmed - all of that half's words or nothing - unlabelled where it is the cell's only half
    and the cell is empty, else labelled and merged with the halves already there, in the order of
    the row's `language`."""
    from . import wikipedia

    by_code = {r["code"]: r for r in rows}
    cells: dict[tuple[str, str], list[Half]] = collections.defaultdict(list)
    for h in halves:
        if not h.refused and h.words and all(w.confirmed for w in h.words):
            cells[(h.code, h.field)].append(h)
    out = []
    for (code, fld), joined in cells.items():
        row = by_code[code]
        cell = (row.get(fld) or "").strip()
        if not cell and len(joined) == 1 and joined[0].label == "":
            value = joined[0].ipa()
        else:
            parts = (ipa_parts(cell) if cell else []) + [(h.label or h.language, h.ipa()) for h in joined]
            order = {l: k for k, l in enumerate(wikipedia.split_languages(row.get("language", "")))}
            parts.sort(key=lambda p: order.get(p[0].split(" / ")[0], len(order)))
            value = " - ".join(f"{label} : {ipa}" for label, ipa in parts)
        out.append(Write(code, fld, value, [why_text(h, today) for h in joined], joined))
    return sorted(out, key=lambda w: (w.code, w.field))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.wikipron", description=__doc__.split("\n\n")[0])
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--commit", default=COMMIT)
    ap.add_argument("--measure", action="store_true", help="what the join could fill, offline")
    ap.add_argument("--store-words", action="store_true",
                    help="store the entries of every word a fully indexed cell needs (dry run unless --apply)")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--notes", type=datasets.resolve, default=datasets.resolve("assets/notes/regions.tsv"))
    args = ap.parse_args(argv)
    if args.fetch:
        from .government import Hosts

        print(f"{fetch(Hosts(), args.commit)} files kept in {DEST}")
        return 0
    if args.measure or args.store_words:
        return measure(args.notes, store=args.store_words, apply=args.apply)
    path = DEST / INDEX
    if not path.exists():
        print(f"nothing in {DEST}; run --fetch")
        return 0
    rows = list(csv.DictReader(io.open(path, encoding="utf-8"), delimiter="\t"))
    tsv = [r for r in rows if r["file"].startswith("tsv/")]
    print(f"{len(tsv)} TSVs, {sum(int(r['bytes']) for r in tsv):,} bytes, at "
          f"{(DEST / 'COMMIT').read_text(encoding='utf-8').strip()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
