"""Pronunciation recordings: `placeAudio` and `capitalAudio`, fields 46 and 47.

Ruled 2026-11-01 by Jens Nordmark (@nordmarj): each field holds `[sound:]` tags naming the source's own
MP3 transcode, shown beside the name wherever a card prints it (fronts included, ruled 2026-11-08) - never
where the name is the answer, since hearing it would give the answer away. **A recording counts by IPA's
rules**: it says the native name the card shows (`placeOri`, `capitalOri`), in the half's own language; a
type word the card keeps need not be spoken; each half of a bilingual name gets its own recording; a
shared spelling shares its recording. **A recording of the same spelling in the same language counts from
every source, whatever it was recorded for** - **except in a script written without its vowels**
(:data:`ABJAD_LANGUAGES`), where only a recording Wikidata ties to the card's own item counts (`tie` = `tied`).

Three steps, each its own command::

    uv run python -m src.audio --select [--apply] [--candidates DIR]   # the measurement -> assets/notes/audio.tsv
    uv run python -m src.audio --fetch [--apply]                      # each chosen file's MP3 -> data/audio/
    uv run python -m src.audio --status                               # what the table and data/audio/ hold
    uv run python -m src.audio --measure-more [--offline]             # the sources ruled 2026-11-08, before --select
    uv run python -m src.audio --measure-enwiktionary [--offline]     # English Wiktionary's entries, ruled 2026-11-19
    uv run python -m src.audio --measure-base CODE [CODE ...]         # the base sources, for the cards named

**Codes narrow a run to their cards** (`--select ES-A ES-B`, or `@codes.txt`, one a line): a measurement asks only
about those cards and leaves every other card's rows as they stand, a selection writes only their rows, a fetch
downloads only their files. With no code a run is the whole deck's. **A trial** - `--apply` with a `--table` that is
not the table the build reads - never writes the measurement on record, whatever `--candidates` names.

**The selection** (:func:`choose`) reads the 2026-11-01 measurement - `audio_candidates.tsv`, one row per
card, field, half and Commons file, and `wiktionary_unproven.tsv`, the Wiktionary-named files no item ties
to the card (counted by the ruling of 2026-11-01), `audio_candidates_more.tsv` (ruled 2026-11-08: Commons
series listed by prefix, and the half's own-language Wiktionary: :func:`measure_more`) and English
Wiktionary's entries (ruled 2026-11-19: :func:`measure_enwiktionary`) - and keeps at most one recording per
(code, field, half):

- refused: a file over :data:`MAX_SECONDS`, one without an MP3 transcode, and the language anomalies in
  :data:`REFUSED` (a Wikidata statement naming a language the recording is not in);
- an English recording of a half in a language besides English (:data:`NOT_ENGLISH_ALONE`, ruled 2026-11-22: one
  spelled like the English name plays in the English field instead);
- in an abjad, only a `tied` row;
- then, in :data:`ORDER`: `tied` before spelling-only; `exact` before `less-type-word`; Lingua Libre, then a
  file Wikidata names, then one a Wiktionary entry names, then a Commons title probe; then the filename. A French
  file whose title writes the name in another case (:data:`CASE_BLIND`) stands behind every file of the same tie and
  match that writes it as the card does.
  **The licence never decides** (licence terms never cost functionality); every candidate
  licence measured is free.

**`assets/notes/audio.tsv`** is the committed result, with a BOM like the other tables: `code field half
spelling language file source licence author tie match #why`. **A row whose `#why` names a person is
never overwritten** (as in `capital_points.tsv`): that is how a person overrides a choice, and a person's
row with `file` = `-` says the half has no usable recording. The build reads this table, never the
measurement.

**The files** (:func:`fetch`): each chosen file's Commons MP3 transcode, found through the API's
`videoinfo` derivatives (the published API, used under Wikimedia's etiquette by the ruling of 2026-11-01
by Jens Nordmark (@nordmarj)) and downloaded from `upload.wikimedia.org` after its robots.txt is read and
obeyed, into `data/audio/` under the project's basename (`<code>-pa<n>.mp3`, `<code>-ca<n>.mp3`; `src/media.py`), with
one attribution row per file in `data/audio/sources.tsv`. One request at a time, a pause between them,
resumable: a file already there whose row names the same Commons file is not fetched again.

**The build** (:func:`attach`): a card's halves are recomputed from its field as it now stands
(`wiktionary.halves`, the measurement's own split), and a table row is used only where its spelling is still
that half's, or the half less its type word - a renamed card loses a stale recording rather than playing the
old name. A file with no attribution row stops the run, as a picture's does.
"""
from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import io
import json
import re
import shutil
import sys
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, quote_plus, urlsplit

from . import media, pace, safewrite, snapshot
from . import judgements as _judgements
from . import datasets

TABLE = datasets.resolve("assets/notes/audio.tsv")
AUDIO_DIR = datasets.path("audio")
MEASUREMENT_DIR = AUDIO_DIR / "measurement"        # the measurement's tables, copied in for a rerun
SOURCES_FILE = "sources.tsv"
VIDEOINFO_FILE = "videoinfo.json"
CANDIDATES = "audio_candidates.tsv"
UNPROVEN = "wiktionary_unproven.tsv"
MORE_CANDIDATES = "audio_candidates_more.tsv"        # written by `--measure-more` (ruled 2026-11-08)

COLUMNS = ("code", "field", "half", "spelling", "language", "file", "source", "licence", "author", "tie",
           "match", "#why")
SOURCE_COLUMNS = ("file", "source", "licence", "author", "commons_file", "mp3", "bytes", "sha256")

# The native field a recording says, and the note field it goes in.
FIELDS = {"placeOri": "placeAudio", "capitalOri": "capitalAudio"}

# Over this a file is not a name said once: `En-Canada.ogg` claims 3,265 s, `En-us-South Dakota.ogg` 13.8 s.
MAX_SECONDS = 10.0

# Languages our `language` column writes in a script that leaves out its vowels, where a spelling does not
# fix the pronunciation, so only a recording Wikidata ties to the card's own item counts (ruled 2026-11-01).
# Sorani is written `Kurdish` in the column; Kashmiri is written in the Perso-Arabic script where our cells
# write it so. A half counts as an abjad only where its spelling is in one of :data:`ABJAD_SCRIPTS` too, so
# a Latin-script Kurdish name writes its vowels and is not refused. Uyghur's Arabic script writes its
# vowels and is not here; Thaana (Dhivehi) and N'Ko (Bambara) write theirs.
ABJAD_LANGUAGES = frozenset({
    "Arabic", "Persian", "Dari", "Urdu", "Pashto", "Hebrew", "Sindhi", "Kurdish", "Sorani Kurdish",
    "Central Kurdish", "Kashmiri",
})
ABJAD_SCRIPTS = ((0x0590, 0x05FF), (0x0600, 0x06FF), (0x0750, 0x077F), (0x08A0, 0x08FF), (0xFB1D, 0xFB4F),
                 (0xFB50, 0xFDFF), (0xFE70, 0xFEFF))

# The language anomalies the measurement found and a reading confirmed (2026-11-01): Wikidata ties these
# files to the card under a language the recording is not in. (code, field, file) -> why. CH-ZH's
# `De-Zürich.ogg` (Standard German, stated Swiss German) and CA-NB's `Qc-Nouveau-Brunswick.oga` (Quebec
# French, stated French) are the half's language and stay.
# A file refused on one card by a ruling is a row of the same kind: on Extremadura's capital, the recording of
# `Mérida` a Spanish Wiktionary entry names, whose speaker's other recordings in the deck are all of Latin American
# names (ruled 2026-12-11 by Jens Nordmark (@nordmarj)); the cards of Mexico's and Venezuela's Mérida keep it.
# A row's key is the field, or the field and one half of it (`placeOri 1`): Niger's Diffa writes its name in Hausa and
# in French, and a French recording of `Diffa` says the second half, not the first (ruled 2026-12-19 by Jens Nordmark
# (@nordmarj), "French half only").
# The rows: assets/notes/card_rulings.tsv, rows `refused-recording`.
REFUSED = _judgements.loaded()['audio.REFUSED']

# The order among recordings that all count, written down (ruled 2026-11-01). Lower ranks first.
TIE_RANK = {"tied": 0}                       # anything else - spelling-only, no-items, other-items - is 1
MATCH_RANK = {"exact": 0, "less-type-word": 1}
SOURCE_RANK = (("lingua-libre", 0), ("wikidata-", 1), ("wiktionary-", 2), ("commons-title", 3))
ORDER = ("tied before spelling-only", "exact before less-type-word",
         "Lingua Libre, then a file Wikidata names, then one a Wiktionary entry names, then a Commons title probe",
         "then the filename")

# The languages whose listed titles (Lingua Libre's, a Commons series') are joined to a half whatever their case
# (ruled 2026-12-19 by Jens Nordmark (@nordmarj), "Teach the tool case-blind French"): Lingua Libre's French speakers
# title many a place in lower case (`LL-Q150 (fra)-Oueta-toumodi.wav` for Toumodi). In every other language case is
# spelling. Such a file ranks behind every file of the same tie and match whose title writes the name as the card
# does (:func:`other_case`), so it fills a half that had none and displaces no such recording. The title probe and
# the Wiktionaries are asked for exact titles and are not touched.
CASE_BLIND = {"fr": "French"}                # the wiki code -> the name the `language` column gives the language

# The wording the table's `#why` cells carry; a `--select` that wrote other words would rewrite every row's
# `#why`, so these are those words exactly.
RULE = ("rule of 2026-11-01 on native recordings: same spelling, same "
        "language, every source; in an abjad only a recording tied to the card's item; at most "
        f"{MAX_SECONDS:g} s, an MP3 transcode; order: " + "; ".join(ORDER))
REDO = "redo: measure the recordings on Commons, Lingua Libre and Wiktionary again and choose by this rule"

# A cell names a person as `Jens Nordmark (@nordmarj)`; the same pattern as `reading.PERSON`.
PERSON = re.compile(r"\(@[A-Za-z0-9-]+\)")
NONE = "-"

FILE_PAGE = "https://commons.wikimedia.org/wiki/File:"
API = "https://commons.wikimedia.org/w/api.php"
PAUSE_SECONDS = 1.0
BATCH = 50
MAXLAG = "5"
# A request's titles go in its URL, and Commons refuses one too long (`414 URI Too Long`, measured 2026-12-15 on 50
# probe titles in Tifinagh, 7,684 bytes escaped, a letter nine bytes): a batch ends early where its `titles`, escaped,
# would pass this, below the longest batch answered before then (7,419 bytes) and no shorter than any batch the
# caches hold under its own key (7,000), so a rerun from the caches asks the same batches.
TITLES_BYTES = 7000
# Wikimedia's other published api.php endpoints (a Wiktionary's, Wikidata's), used under the same etiquette as
# Commons' by the ruling of 2026-11-01 by Jens Nordmark (@nordmarj): robots.txt's `Disallow: /w/` binds page
# fetches only.
WIKIMEDIA_API = re.compile(r"^https://[a-z][a-z0-9-]*\.(?:wiktionary|wikidata)\.org/w/api\.php$")
REQUEST_LIMIT = 5000                          # a run's ceiling of API requests: stop and report beyond it
CREDIT_FORMAT = "{page} (audio: {credit})"


# --- the candidates and the choice ---------------------------------------------------------------


@dataclass(frozen=True)
class Candidate:
    code: str
    field: str
    half: int
    spelling: str
    language: str
    file: str
    sources: tuple[str, ...]
    licence: str
    author: str
    duration: float | None
    mp3: bool
    match: str
    tie: str

    @property
    def tied(self) -> bool:
        return self.tie == "tied"

    def source_rank(self) -> int:
        return min((rank for s in self.sources for prefix, rank in SOURCE_RANK if s.startswith(prefix)),
                   default=len(SOURCE_RANK))

    def order(self) -> tuple:
        return (TIE_RANK.get(self.tie, 1), MATCH_RANK.get(self.match, len(MATCH_RANK)), self.other_case(),
                self.source_rank(), self.file)

    def other_case(self) -> bool:
        return self.language in CASE_BLIND.values() and other_case(self.file, self.spelling)


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text or "")


def folded(text: str) -> str:
    """A spelling with its case ignored; its diacritics stay (`Séguéla` is `séguéla`, never `Seguela`)."""
    return nfc(nfc(text).casefold())


def other_case(file: str, spelling: str) -> bool:
    """Does the file's title end in the spelling in another case only (`...-Oueta-toumodi.wav` for `Toumodi`)?"""
    stem, spelling = nfc(file).rsplit(".", 1)[0], nfc(spelling)
    return bool(spelling) and not stem.endswith(spelling) and folded(stem).endswith(folded(spelling))


def _read_tsv(path: Path) -> list[dict[str, str]]:
    """A tab-separated table as rows, no quoting (titles may hold a `"`); BOM or none."""
    text = Path(path).read_text(encoding="utf-8-sig")
    lines = [line for line in text.split("\n") if line.strip("\r")]
    if not lines:
        return []
    header = [h.strip() for h in lines[0].rstrip("\r").split("\t")]
    out = []
    for line in lines[1:]:
        cells = line.rstrip("\r").split("\t")
        out.append({h: (cells[i] if i < len(cells) else "") for i, h in enumerate(header)})
    return out


class Today:
    """Today's key for a measurement's row. A measurement is keyed as the cards stood on the day it was made: a card
    recoded since (`code_history.tsv`'s `recoded` rows: the same entity under another code) is still under its old
    code there, and a half that moved when its field was reordered (`Дебар` second since `Dibër / Дебар`) under its
    old number. A selection reading such rows as they stand writes a recording under a code no card has and drops
    the row the card plays. So each row is read **by what it says**: its code through the history to the code the
    entity carries now, and its half as the half of that card's field whose spelling - or the half less its type
    word, for a `less-type-word` row - is the row's spelling today. A row that is no half of a live card any more is
    left out (:data:`STALE`), as the build leaves out a recording whose spelling is no longer the half's."""

    def __init__(self, halves: list["Half"], recoded: dict[str, str] | None = None):
        self.forms: dict[tuple[str, str], list[tuple[int, str, str]]] = collections.defaultdict(list)
        for h in halves:
            self.forms[(h.code, h.field)].append((h.half, nfc(h.spelling), nfc(h.short)))
        self.codes = {h.code for h in halves}
        self.recoded = dict(recoded or {})
        self.tally: collections.Counter = collections.Counter()

    def key(self, code: str, field: str, half: int, spelling: str, match: str) -> tuple[str, int] | None:
        """``(code, half)`` as the cards stand today, or None where the row is no live card's half any more."""
        now = code if code in self.codes else self.recoded.get(code, code)
        spelling = nfc(spelling)
        fits = [n for n, whole, short in self.forms.get((now, field), ())
                if spelling and spelling == (short if match == "less-type-word" else whole)]
        if not fits:
            self.tally[STALE] += 1
            return None
        n = half if half in fits else fits[0]
        if now != code:
            self.tally["read under the card's code of today"] += 1
        if n != half:
            self.tally["read under the half's number of today"] += 1
        return now, n


STALE = "no longer a half of a live card"
HISTORY = datasets.resolve("assets/notes/code_history.tsv")


def recoded_codes(history: Path = HISTORY) -> dict[str, str]:
    """old code -> the code the same entity carries today, through every `recoded` row of `code_history.tsv` (a
    chain followed to its end). A split, a merger and a retirement are other units, and are not followed."""
    step = {r["old_code"]: r["new_code"] for r in _read_tsv(Path(history))
            if r.get("reason", "").split(":", 1)[0].strip() == "recoded" and r.get("new_code", NONE) != NONE}
    out = {}
    for old in step:
        new, seen = step[old], {old}
        while new in step and new not in seen:
            seen.add(new)
            new = step[new]
        out[old] = new
    return out


def read_candidates(directory: Path, today: Today | None = None) -> list[Candidate]:
    """The measurement's rows with a file, `wiktionary_unproven.tsv`'s included; the same file for one
    half from several sources merged into one candidate, `tied` where any of them is. With ``today``, each row is
    read under today's code and half (:class:`Today`) before the merge, and a row that is no live card's half is
    left out; without it the rows are read as the measurement keyed them."""
    rows = _read_tsv(Path(directory) / CANDIDATES)
    for extra in (UNPROVEN, MORE_CANDIDATES, ENWIKT_CANDIDATES):  # `--measure-more` (2026-11-08), `--measure-enwiktionary` (2026-11-19)
        if (Path(directory) / extra).exists():
            rows += _read_tsv(Path(directory) / extra)
    merged: dict[tuple, dict] = {}
    for r in rows:
        if not r.get("file", "").strip():
            continue
        code, half = r["code"], int(r["half"])
        if today is not None:
            now = today.key(code, r["field"], half, r["spelling"], r["match"])
            if now is None:
                continue
            code, half = now
        key = (code, r["field"], half, r["match"], nfc(r["file"]))
        sources = set(filter(None, r["source"].split("+")))
        if key in merged:
            m = merged[key]
            m["sources"] |= sources
            if r["tie"] == "tied":
                m["tie"] = "tied"
            continue
        merged[key] = {**r, "sources": sources}
    out = []
    for (code, field, half, match, file), r in sorted(merged.items()):
        duration = r.get("duration", "").strip()
        out.append(Candidate(code=code, field=field, half=half, spelling=nfc(r["spelling"]),
                             language=r["language"], file=file, sources=tuple(sorted(r["sources"])),
                             licence=r.get("licence", ""), author=" ".join(r.get("author", "").split()),
                             duration=float(duration) if duration else None,
                             mp3=r.get("mp3_transcode", "") == "yes", match=match, tie=r["tie"]))
    return out


def in_abjad(language: str, spelling: str) -> bool:
    """Is this half written in a script without its vowels? Its language is one of
    :data:`ABJAD_LANGUAGES` and its spelling has a letter of :data:`ABJAD_SCRIPTS`."""
    langs = {p.strip() for p in re.split(r"\s*/\s*", language or "") if p.strip()}
    if not langs & ABJAD_LANGUAGES:
        return False
    return any(lo <= ord(ch) <= hi for ch in spelling for lo, hi in ABJAD_SCRIPTS)


# The type words of `wiktionary.TYPE_WORDS`, and of `type_words.tsv` (`County ` in front), that are English. A half said less its type word is in the type word's
# language: a single half takes every language of its card's `language` cell (`wiktionary.halves`: a name spelled
# alike in them), and that cell names English after the native name's languages (`Swahili / English`; ruled
# 2026-10-01), so `Mkoa wa Dar es Salaam` would take English too, though no English speaker says `Mkoa wa`. An English
# recording of the bare name is no recording of that half in its own language (ruled 2026-11-22 by Jens Nordmark
# (@nordmarj): BI-BJ, KE-30, TZ-02, PH-01, PH-05, PH-11 would otherwise play one), so it counts less a type word only
# where the type word is English (`Ashanti Region`).
ENGLISH_TYPE_WORDS = frozenset({" District", " State", " Region", " Province", " County", " Parish", " Municipality",
                                "County ", " Island Council"})


# Ruled 2026-11-22 by Jens Nordmark (@nordmarj), "Move to the English field": a native half in a language besides
# English - `Kenya` and `Nairobi` on a `Swahili / English` card, `Malta` on a `Maltese / English` one, a name spelled
# alike in its languages taking them all (`wiktionary.halves`) - plays no English recording. One spelled like the
# English name belongs in `placeEngAudio` / `capitalEngAudio`, which `audio_eng.native_plays` leaves free once the
# native half no longer plays it; any other (`Alba`, `پاکستان`) is no recording of the half in its own language. A half
# in English alone - a card whose `language` is English (the Ghana convention), or a half paired with English - keeps
# its English recording, a bare common word included (ruled the same day).
NOT_ENGLISH_ALONE = "English, the half is in another language too"


def refusal(c: Candidate, half: str = "", languages: tuple[str, ...] = ()) -> str:
    """Why a candidate cannot count, or empty where it can. ``half`` is the half as the card writes it, type word
    and all, which decides an English recording said less its type word; ``languages`` the half's languages
    (:func:`native_halves`), which decide an English recording at all (:data:`NOT_ENGLISH_ALONE`)."""
    if (c.code, c.field, c.file) in REFUSED or (c.code, f"{c.field} {c.half}", c.file) in REFUSED:
        return "language anomaly"
    if c.language == "English" and any(lang != "English" for lang in languages):
        return NOT_ENGLISH_ALONE
    if c.match == "less-type-word" and c.language == "English" and half:
        from . import wiktionary
        from .notedata import country_of
        if wiktionary.less_type_word(nfc(half), country_of(c.code))[1] not in ENGLISH_TYPE_WORDS:
            return "English, type word not English"
    if c.duration is None:
        return "no duration"
    if c.duration > MAX_SECONDS:
        return f"over {MAX_SECONDS:g} s"
    if not c.mp3:
        return "no MP3 transcode"
    if in_abjad(c.language, c.spelling) and not c.tied:
        return "abjad, not tied"
    return ""


def choose(candidates: list[Candidate], halves: dict[tuple[str, str, int], str] | None = None,
           languages: dict[tuple[str, str, int], tuple[str, ...]] | None = None
           ) -> tuple[dict[tuple[str, str, int], Candidate], collections.Counter,
                      dict[tuple[str, str, int], list[Candidate]]]:
    """``(chosen, refused, counted)``: the one recording per (code, field, half) by :data:`ORDER`, a tally of
    the refusals, and every candidate that counted per half. ``halves`` is (code, field, half) -> the half as the
    card writes it, ``languages`` -> the half's languages (both :func:`native_halves`), for :func:`refusal`."""
    refused: collections.Counter = collections.Counter()
    counted: dict[tuple[str, str, int], list[Candidate]] = collections.defaultdict(list)
    halves, languages = halves or {}, languages or {}
    for c in candidates:
        key = (c.code, c.field, c.half)
        why = refusal(c, halves.get(key, ""), languages.get(key, ()))
        if why:
            refused[why] += 1
            continue
        counted[(c.code, c.field, c.half)].append(c)
    chosen = {k: min(v, key=Candidate.order) for k, v in counted.items()}
    return chosen, refused, dict(counted)


def why_for(c: Candidate, rivals: int) -> str:
    sources = "+".join(c.sources)
    spoken = "the half less its type word" if c.match == "less-type-word" else "the half as written"
    if c.other_case():
        spoken += ", its title in another case (the rule of 2026-12-19: a French title's case is ignored)"
    zgh = zgh_series(c.file)
    if zgh is not None:
        spoken += (", the Tifinagh its title writes (the rule of 2026-12-21: the `Zgh` series counts"
                   + ("; a file tagged Tachelhit as well counts for a Standard Moroccan Amazigh half"
                      if "shi" in zgh[0] else "")
                   + ("; a file tagged `tmz` (Tamazight) besides counts too" if "tmz" in zgh[0] else "")
                   + ")")
    if c.sources == (JYUTPING_SOURCE,):
        spoken += (", its title the romanised name (the rule of 2026-12-25: a `Yue-` title is joined to a Cantonese "
                   "capital by the Jyutping its Wikipedia article gives, in Jyutping or in the Yale spelling the series "
                   "writes)")
    elif YUE_TAG.match(commons_title(c.file)):
        spoken += ", its title tagged `Yue-` (the rule of 2026-12-22: a `Yue-` title is Cantonese)"
    tie = "tied by Wikidata to the card's item" if c.tied else "same spelling and language, not tied to the item"
    return (f"{FIELDS[c.field]}: {file_page(c.file)} ({sources}); says {spoken}, {c.spelling} in {c.language}; "
            f"{tie}; {c.duration:.2f} s; chosen of {rivals} counting; {RULE}; {REDO}")


def row_for(c: Candidate, rivals: int) -> dict[str, str]:
    return {"code": c.code, "field": c.field, "half": str(c.half), "spelling": c.spelling, "language": c.language,
            "file": c.file, "source": "+".join(c.sources), "licence": c.licence, "author": c.author,
            "tie": "tied" if c.tied else "spelling-only", "match": c.match, "#why": why_for(c, rivals)}


# --- the table --------------------------------------------------------------------------------


def by_person(row: dict[str, str]) -> bool:
    return bool(PERSON.search(row.get("#why", "")))


def load(path: Path = TABLE) -> dict[tuple[str, str, int], dict[str, str]]:
    """``(code, field, half) -> row``; empty where there is no table. Refuses a malformed row."""
    path = Path(path)
    if not path.exists():
        return {}
    out, problems = {}, []
    for n, row in enumerate(_read_tsv(path), start=2):
        code, field, half = row.get("code", "").strip(), row.get("field", "").strip(), row.get("half", "").strip()
        if field not in FIELDS:
            problems.append(f"line {n}: field {field!r} is not one of {', '.join(FIELDS)}")
            continue
        if not code or not half.isdigit():
            problems.append(f"line {n}: no code or half")
            continue
        file = row.get("file", "").strip()
        if not file:
            problems.append(f"line {n}: no file (write '{NONE}' for a half a person ruled has none)")
        key = (code, field, int(half))
        if key in out:
            problems.append(f"line {n}: {code} {field} half {half} twice")
        out[key] = {c: row.get(c, "") for c in COLUMNS}
    if problems:
        raise ValueError(f"{path}: " + "; ".join(problems))
    return out


def write(path: Path, rows: dict[tuple[str, str, int], dict[str, str]]) -> None:
    lines = ["\t".join(COLUMNS)]
    for key in sorted(rows):
        lines.append("\t".join(str(rows[key].get(c, "")).replace("\t", " ").replace("\n", " ") for c in COLUMNS))
    safewrite.write_text(path, "\n".join(lines) + "\n", encoding="utf-8-sig", newline="\n")


def merge(existing: dict, chosen: dict, counted: dict, codes: frozenset[str] | None = None
          ) -> tuple[dict, collections.Counter]:
    """The new table: every person's row kept as written, every other row the choice's. Narrowed to ``codes``
    (:func:`narrowed`), every row of another card stays as it stands and no choice for another card is written."""
    out, tally = {}, collections.Counter()
    for key, row in existing.items():
        if codes is not None and key[0] not in codes:
            out[key] = row
            tally[OTHER_CARD] += 1
        elif by_person(row):
            out[key] = row
            tally["kept: a person's row"] += 1
    for key, c in chosen.items():
        if key in out or (codes is not None and key[0] not in codes):
            continue
        row = row_for(c, len(counted[key]))
        old = existing.get(key)
        tally["unchanged" if old == row else ("changed" if old else "added")] += 1
        out[key] = row
    tally["dropped"] = sum(1 for k in existing if k not in out)
    return out, tally


OTHER_CARD = "left as it stands: another card's row"
ENTITIES = datasets.resolve("assets/notes/entities.tsv")


def narrowed(words: list[str] | None, entities: Path = ENTITIES) -> frozenset[str] | None:
    """The cards a run is narrowed to: None where no code is given (the whole deck), else the codes given, each a
    live card's own code and standing for that card alone. Every word that is no live card's code is refused at
    once, before anything is read or asked."""
    if not words:
        return None
    live = {r["code"] for r in _read_tsv(Path(entities)) if r.get("status") == "live"
            and not r.get("key", "").startswith("C")}             # a currency is no card
    unknown = [w for w in dict.fromkeys(words) if w not in live]
    if unknown:
        raise SystemExit(f"no live card has the code: {', '.join(unknown)} ({Path(entities).name})")
    return frozenset(words)


def of_cards(rows: dict, codes: frozenset[str] | None) -> dict:
    """The table's rows of the cards a run is narrowed to; every row where it is not narrowed."""
    return rows if codes is None else {k: r for k, r in rows.items() if k[0] in codes}


def basename(code: str, field: str, half: int) -> str:
    """The project's name for a half's recording: `media.basename_for` with the audio role."""
    return media.basename_for(code, FIELDS[field], half)


def summary(rows: dict) -> list[str]:
    """Counts a person reads: cards with any place or capital audio, per match and source rank."""
    lines = []
    for field, target in FIELDS.items():
        mine = {k: r for k, r in rows.items() if k[1] == field and r.get("file", NONE) != NONE}
        cards = {k[0] for k in mine}
        lines.append(f"{target}: {len(cards)} cards, {len(mine)} halves")
        lines.append("  by match: " + ", ".join(f"{k} {v}" for k, v in sorted(
            collections.Counter(r["match"] for r in mine.values()).items())))
        lines.append("  by tie: " + ", ".join(f"{k} {v}" for k, v in sorted(
            collections.Counter(r["tie"] for r in mine.values()).items())))
        lines.append("  by chosen source: " + ", ".join(f"{k} {v}" for k, v in sorted(
            collections.Counter(_first_source(r["source"]) for r in mine.values()).items())))
    return lines


def _first_source(sources: str) -> str:
    parts = [s for s in sources.split("+") if s]
    for prefix, _ in SOURCE_RANK:
        for s in parts:
            if s.startswith(prefix):
                return prefix.rstrip("-")
    return parts[0] if parts else "?"


# --- the files --------------------------------------------------------------------------------


def file_page(file: str) -> str:
    return FILE_PAGE + quote(file.replace(" ", "_"))


def load_sources(directory: Path = AUDIO_DIR) -> dict[str, dict[str, str]]:
    """`data/audio/sources.tsv`: basename -> its attribution row; empty where there is none."""
    path = Path(directory) / SOURCES_FILE
    if not path.exists():
        return {}
    return {r["file"]: r for r in _read_tsv(path) if r.get("file")}


def write_sources(directory: Path, rows: dict[str, dict[str, str]]) -> None:
    lines = ["\t".join(SOURCE_COLUMNS)]
    for name in sorted(rows):
        lines.append("\t".join(str(rows[name].get(c, "")).replace("\t", " ") for c in SOURCE_COLUMNS))
    safewrite.write_text(Path(directory) / SOURCES_FILE, "\n".join(lines) + "\n", encoding="utf-8-sig",
                         newline="\n")


class Http:
    """One request at a time with a pause, the project's User-Agent, robots.txt read and obeyed for every
    host but the Commons API, which is used under Wikimedia's API etiquette (ruled 2026-11-01): `maxlag`,
    and backing off when told to (`commons._get`)."""

    def __init__(self, session=None, sleep=time.sleep, limit: int = REQUEST_LIMIT):
        import requests

        from .commons import FileServer
        from .wikidata import USER_AGENT

        self.http = session or requests.Session()
        self.files = FileServer(self.http)
        self.agent = USER_AGENT
        self.sleep = sleep
        self.robots: dict[str, snapshot.Robots] = {}
        self.requests = 0
        self.limit = limit

    def _count(self) -> None:
        if self.requests >= self.limit:
            raise RuntimeError(f"{self.requests} requests made: the limit of {self.limit} reached, stopping")
        self.requests += 1

    def _session(self, url: str):
        """Who asks for ``url``: Wikimedia's file server keeps one pace for the whole process
        (:class:`src.commons.FileServer`)."""
        from .commons import FILE_SERVER

        return self.files if urlsplit(url).netloc == FILE_SERVER else self.http

    def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        if f"{parts.scheme}://{parts.netloc}{parts.path}" == API or WIKIMEDIA_API.match(url):
            return True
        if parts.netloc not in self.robots:
            from . import commons

            self._count()
            try:
                response = commons._get(self._session(url), f"{parts.scheme}://{parts.netloc}/robots.txt")
            except Exception as exc:                   # noqa: BLE001
                response = getattr(exc, "response", None)
            # RFC 9309 §2.3.1: a robots.txt that is not there allows all; one the host will not serve or
            # cannot be reached is complete disallow - never permission.
            rules = (snapshot.Robots("", self.agent, unread="no answer") if response is None else
                     snapshot.robots_rules(response.status_code, response.content, self.agent))
            self.robots[parts.netloc] = rules
            if self._session(url) is self.files:
                self.files.robots = rules
            if rules.crawl_delay:
                self._pause(url)
        return self.robots[parts.netloc].allowed(url)

    def _pause(self, url: str) -> None:
        """Wait out the pause after a request, the host's `Crawl-delay` where that is longer. The file server
        waits before a request instead."""
        if self._session(url) is self.files:
            return
        rules = self.robots.get(urlsplit(url).netloc)
        self.sleep(max(PAUSE_SECONDS, rules and rules.crawl_delay or 0))

    def get(self, url: str, params=None):
        from . import commons

        if not self.allowed(url):
            raise PermissionError(f"robots.txt disallows {url}")
        for attempt in range(8):
            self._count()
            response = commons._get(self._session(url), url, params=params, sleep=self.sleep)
            self._pause(url)
            if url == API or WIKIMEDIA_API.match(url):
                data = response.json()
                if (data.get("error") or {}).get("code") == "maxlag":
                    self.sleep(self._lag(response, attempt, url))
                    continue
            return response
        raise RuntimeError(f"{url}: still lagged after 8 tries")

    @staticmethod
    def _lag(response, attempt: int, url: str) -> float:
        """How long to wait for a lagged API: as long as it asks, else a little longer each time."""
        asked = pace.pause_or_stop(urlsplit(url).netloc, response)
        return 5.0 * (attempt + 1) if asked is None else asked


def batches(titles: list[str], prefix: str = "") -> list[list[str]]:
    """``titles`` in order, in lists of at most :data:`BATCH` whose `titles=` parameter, each title after
    ``prefix`` and escaped as the URL carries it, is no longer than :data:`TITLES_BYTES`."""
    out: list[list[str]] = []
    size = 0
    for title in titles:
        n = len(quote_plus(prefix + title))
        if out and len(out[-1]) < BATCH and size + 3 + n <= TITLES_BYTES:      # `|` escaped is three bytes
            out[-1].append(title)
            size += 3 + n
        else:
            out.append([title])
            size = len("titles=") + n
    return out


def videoinfo(files: list[str], http: Http, cache_path: Path) -> dict[str, dict]:
    """file -> ``{"mp3": url, "licence", "author", "title"}`` from the API's `videoinfo` derivatives, cached in
    ``cache_path`` so a rerun asks only for files it has not seen."""
    from . import commons

    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
    # An answer stored before the author was read through `commons.credit_of` may hold a pasted talk-page
    # signature whose user link is gone with the markup: it is asked again, not trusted.
    todo = sorted(f for f in set(files) if f not in cache or commons.signature_text(cache[f].get("author", "")))
    for batch in batches(todo, "File:"):
        data = http.get(API, params={
            "action": "query", "format": "json", "formatversion": "2", "redirects": "1", "maxlag": MAXLAG,
            "prop": "videoinfo", "viprop": "url|derivatives|extmetadata",
            "viextmetadatafilter": "LicenseShortName|Artist", "titles": "|".join("File:" + f for f in batch)}).json()
        q = data.get("query", {})
        norm = {n["from"]: n["to"] for n in q.get("normalized", [])}
        redir = {r["from"]: r["to"] for r in q.get("redirects", [])}
        pages = {p["title"]: p for p in q.get("pages", [])}
        for f in batch:
            title = norm.get("File:" + f, "File:" + f)
            title = redir.get(title, title)
            page = pages.get(title) or {}
            info = (page.get("videoinfo") or [{}])[0]
            meta = info.get("extmetadata") or {}

            def clean(k):
                return " ".join(re.sub(r"<[^>]+>", " ", str((meta.get(k) or {}).get("value", ""))).split())
            mp3 = next((d.get("src", "") for d in info.get("derivatives") or [] if d.get("transcodekey") == "mp3"), "")
            cache[f] = {"title": title, "missing": bool(page.get("missing")) or not page, "mp3": mp3,
                        "licence": clean("LicenseShortName"),
                        "author": commons.credit_of({"Artist": meta.get("Artist") or {}})}
        safewrite.write_text(cache_path, json.dumps(cache, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    return {f: cache[f] for f in files if f in cache}


def wanted(rows: dict, name_of=None) -> dict[str, dict[str, str]]:
    """basename -> its table row, for every half with a file. ``name_of(code, field, half)`` names a file
    for another field set (`src/audio_eng.py`); by default :func:`basename`."""
    name_of = name_of or basename
    return {name_of(code, field, half): row for (code, field, half), row in rows.items()
            if row.get("file", NONE).strip() not in ("", NONE)}


def local_copy(sources: dict[str, dict[str, str]], directory: Path, file: str) -> Path | None:
    """A file already in ``directory`` that is ``file``'s download, by its attribution row and its bytes' sha256, or
    None: a recording moved between fields (the ruling of 2026-11-22) is copied, not asked of Commons again."""
    for name, row in sorted(sources.items()):
        path = Path(directory) / name
        if (row.get("commons_file") == file and row.get("sha256") and path.exists()
                and hashlib.sha256(path.read_bytes()).hexdigest() == row["sha256"]):
            return path
    return None


def fetch(rows: dict, directory: Path = AUDIO_DIR, apply: bool = False, http: Http | None = None,
          progress=print, name_of=None, limit: int | None = None) -> collections.Counter:
    """Download each chosen recording's MP3 transcode under its basename; resumable. ``name_of`` as in
    :func:`wanted`; ``limit`` fetches only the first that many still to fetch (a sample)."""
    directory = Path(directory)
    want = wanted(rows, name_of)
    if limit is not None:
        want = dict(sorted(want.items())[:limit])
    sources = load_sources(directory)
    todo = {name: row for name, row in want.items()
            if not (directory / name).exists() or sources.get(name, {}).get("commons_file") != row["file"]}
    tally = collections.Counter(wanted=len(want), present=len(want) - len(todo), to_fetch=len(todo),
                                distinct_files=len({r["file"] for r in todo.values()}))
    if not apply or not todo:
        return tally
    directory.mkdir(parents=True, exist_ok=True)
    http = http or Http()
    infos = videoinfo(sorted({r["file"] for r in todo.values()}), http, directory / VIDEOINFO_FILE)
    got: dict[str, Path] = {}                  # Commons file -> the first basename it was saved under
    since_write = 0
    for n, (name, row) in enumerate(sorted(todo.items()), start=1):
        info = infos.get(row["file"]) or {}
        if info.get("missing") or not info.get("mp3"):
            tally["failed: " + ("missing on Commons" if info.get("missing") else "no MP3 transcode")] += 1
            continue
        target = directory / name
        local = None if row["file"] in got else local_copy(sources, directory, row["file"])
        if row["file"] in got:
            shutil.copyfile(got[row["file"]], target)
            tally["copied"] += 1
        elif local is not None:
            shutil.copyfile(local, target)
            got[row["file"]] = target
            tally["copied from a local file"] += 1
        else:
            try:
                response = http.get(info["mp3"])
            except (PermissionError, pace.ServerStop):
                write_sources(directory, sources)     # the files fetched so far keep their rows
                raise
            except Exception as exc:              # noqa: BLE001 - one file's failure is reported, not fatal
                tally[f"failed: {type(exc).__name__}"] += 1
                progress(f"  {name}: {type(exc).__name__}: {exc}")
                continue
            tmp = target.with_suffix(".part")
            tmp.write_bytes(response.content)
            tmp.replace(target)
            got[row["file"]] = target
            tally["downloaded"] += 1
        data = target.read_bytes()
        sources[name] = {"file": name, "source": file_page(row["file"]),
                         "licence": info.get("licence") or row.get("licence", ""),
                         "author": info.get("author") or row.get("author", ""), "commons_file": row["file"],
                         "mp3": info["mp3"], "bytes": str(len(data)), "sha256": hashlib.sha256(data).hexdigest()}
        since_write += 1
        if since_write >= 25:
            write_sources(directory, sources)
            since_write = 0
        if n % 100 == 0:
            progress(f"  {n} of {len(todo)}; {http.requests} requests")
    write_sources(directory, sources)
    tally["requests"] = http.requests
    return tally


# --- the build --------------------------------------------------------------------------------


def credit_line(source_row: dict[str, str]) -> str:
    """What a recording puts in its note's `source`: its file page, author and licence."""
    import html

    credit = ", ".join(x for x in (" ".join(source_row.get("author", "").split()),
                                   source_row.get("licence", "").strip()) if x)
    page = source_row.get("source", "")
    return CREDIT_FORMAT.format(page=page, credit=html.escape(credit, quote=False)) if credit else page


def spoken_forms(native: str, language: str, country: str = "") -> list[tuple[str, str]]:
    """Per half of a native cell as it now stands, ``(the half, the half less its type word)``; ``country``, the
    card's alpha-3, adds its words of `type_words.tsv` (`wiktionary.country_type_words`)."""
    from . import wiktionary

    out = []
    for half, _langs in wiktionary.halves(native, language):
        half = nfc(half)
        out.append((half, nfc(wiktionary.less_type_word(half, country)[0])))
    return out


@dataclass
class Attached:
    paths: list[Path]
    problems: list[str]
    stale: list[str]
    missing: list[str]


def attach(note, table: dict, directory: Path, sources: dict[str, dict[str, str]]) -> Attached:
    """Set a built note's `placeAudio` and `capitalAudio` from the table and the files in ``directory``;
    returns the files to package and what was left out. Derived on every build, like `map`."""
    directory = Path(directory)
    paths, problems, stale, missing = [], [], [], []
    from .notedata import country_of

    code = note.code.value
    credits = []
    for field, target in FIELDS.items():
        tags = []
        forms = spoken_forms(note.fields.get(field, ""), note.fields.get("language", ""), country_of(code))
        for n, (half, short) in enumerate(forms, start=1):
            row = table.get((code, field, n))
            if row is None or row.get("file", NONE).strip() in ("", NONE):
                continue
            said = nfc(row.get("spelling", ""))
            if said != (short if row.get("match") == "less-type-word" else half) or not said:
                stale.append(f"{code} {field} half {n}: the table's {said!r} is no longer {half!r}")
                continue
            name = basename(code, field, n)
            path = directory / name
            if not path.exists():
                missing.append(name)
                continue
            src = sources.get(name)
            if src is None:
                problems.append(f"{name}: no row in {directory / SOURCES_FILE}. Every recording needs one - "
                                "it is the licence trail, and a file without it cannot be shipped.")
                continue
            if src.get("commons_file") != row["file"]:
                problems.append(f"{name}: its attribution row names {src.get('commons_file')!r}, the table "
                                f"{row['file']!r}; rerun `uv run python -m src.audio --fetch --apply`")
                continue
            tags.append(f"[sound:{name}]")
            paths.append(path)
            note.media_basenames.append(name)
            note.audio.append({"field": target, "half": n, "basename": name, "commons_file": row["file"],
                               "spelling": said})
            credits.append(credit_line(src))
        note.fields[target] = " ".join(tags)
    if credits:
        lines = [s for s in note.fields.get("source", "").split("<br>") if s]
        note.fields["source"] = "<br>".join(dict.fromkeys(lines + credits))
    return Attached(paths, problems, stale, missing)


# --- two further sources (ruled 2026-11-08) ------------------------------------------------------
#
# Ruled 2026-11-08 by Jens Nordmark (@nordmarj), on a measurement (121 of the 6,763 native halves had no
# recording):
#
# - **Commons series** (``commons-title-series``): Commons pronunciation series whose titles carry a variety or
#   recordist tag the 2026-11-01 title probe (`<Xx>-<spelling>.<ext>`) never asked for - `Pt-pt Leiria FF.ogg`,
#   `FR-BE-BW--Kisangani.ogg` - listed whole by prefix (:data:`SERIES`), the word cut out by the series' own
#   pattern, joined on the exact spelling (or the half less its type word) and the series' language. It ranks
#   with the Commons title probe (its source name starts `commons-title`), so the order and :data:`RULE` stand.
# - **The half's own-language Wiktionary** (``wiktionary-<lang>wiktionary``): the entry of the exact title (the
#   half, or the half less its type word) in each Wiktionary of the half's languages (English Wiktionary was the
#   2026-11-01 source and is not asked again), and the audio files it uses (`prop=images`), a redirect followed
#   as the wiki gives it. **A file counts only where its title's language tag - Lingua
#   Libre's ISO 639-3 or a `Xx-` prefix (:func:`title_language`) - is the half's language**; a file missing on
#   Commons is dropped; **a file whose title names no language is not counted by rule** but written to
#   :data:`UNTAGGED` for a person to rule on, by a row in `audio.tsv` whose `#why` names them. It ranks with the
#   other Wiktionary entries. No abjad half is asked (a Wiktionary entry is no Wikidata tie).
#
# Both write :data:`MORE_CANDIDATES` beside the 2026-11-01 measurement, which :func:`read_candidates` reads too;
# every refusal and the order apply unchanged. `uv run python -m src.audio --measure-more [--offline]`.

SERIES_SOURCE = "commons-title-series"
# A title that names its language in words tags it (ruled 2026-12-11 by Jens Nordmark (@nordmarj)): the series
# `Pronunciation of <name> in <Language>.<ext>` (413 titles on Commons on 2026-12-11) is read as tagged with the
# language it names - the language's English name, as the `language` column writes it (:func:`named_language`) -
# and joined on the exact spelling as every series is, so a title whose spelling is another form than the card's
# (`... A Coruña in Spanish` for `La Coruña`) joins nothing. A title naming something that is no language of the
# cards (`... in Brussels French`, `... in European languages`) names none.
NAMED_PREFIX = "Pronunciation of "
NAMED_TITLE = re.compile(r"^Pronunciation of (?P<w>.+) in (?P<lang>[^.]+)\.\w+$")
# prefix -> (the Wikipedia/Wiktionary code of its language, the word's pattern); a series with no code is in the
# language each title names (:func:`title_language`). The first five joined on 2026-11-08; the rest were listed and
# joined nothing, and are kept so a new card is still found.
SERIES: dict[str, tuple[str, str]] = {
    "Pt-pt ": ("pt", r"^Pt-pt (?P<w>.+?)(?: FF)?\.\w+$"),
    "FR-BE-BW--": ("fr", r"^FR-BE-BW--(?P<w>.+?)\.\w+$"),
    "Cs ": ("cs", r"^Cs (?P<w>.+?)\.\w+$"),
    "Es-mx-": ("es", r"^Es-mx-(?P<w>.+?)\.\w+$"),
    "Fr-Paris--": ("fr", r"^Fr-Paris--(?P<w>.+?)\.\w+$"),
    "Pt-br-": ("pt", r"^Pt-br-(?P<w>.+?)\.\w+$"),
    "Pt-br ": ("pt", r"^Pt-br (?P<w>.+?)\.\w+$"),
    "Es-am-lat-": ("es", r"^Es-am-lat-(?P<w>.+?)\.\w+$"),
    "De-at ": ("de", r"^De-at (?P<w>.+?)\.\w+$"),
    "De-at-": ("de", r"^De-at-(?P<w>.+?)\.\w+$"),
    "Ca-": ("ca", r"^Ca-(?P<w>.+?)\.\w+$"),
    "Eu-": ("eu", r"^Eu-(?P<w>.+?)\.\w+$"),
    "ES-pe - ": ("es", r"^ES-pe - (?P<w>.+?)\.\w+$"),
    NAMED_PREFIX: ("", NAMED_TITLE.pattern),
}
# The `Zgh` series (ruled 2026-12-21 by Jens Nordmark (@nordmarj): "All four, tool learns it"): one recordist's
# Standard Moroccan Amazigh recordings, titled `Zgh <latin> <tifinagh>.<ext>` (`Zgh midelt ⵎⵉⴷⵍⵜ.ogg`), with more
# language tags after `Zgh` where the word is said alike in them (`Zgh shi ifran ⵉⴼⵔⴰⵏ.ogg`, `Zgh-shi TaTa ⵟⴰⵟⴰ.ogg`,
# `shi` being Tachelhit), and the Latin and the Tifinagh in either order (`Zgh-shi ⴰⴷⵔⴰⵔ adrar.ogg`). A title says
# the Tifinagh it writes, joined on the exact spelling as every series is; one that writes two Tifinagh words or
# none (`Zgh ideqqi ⵉⴷⵇⵇⵉ tzm idqi ⵉⴷⵇⵉ.oga`, `Zgh demnat2.ogg`) says none the tool reads. A file tagged Tachelhit
# as well counts for a Standard Moroccan Amazigh half (the same ruling), and so does one tagged `tmz` (Tamazight)
# besides (ruled the same day by Jens Nordmark (@nordmarj): "Count it", on `Zgh-shi-tmz tawrirt ⵜⴰⵡⵔⵉⵔⵜ.ogg`); one
# with any other tag beside `Zgh` (:data:`ZGH_TAGS`: Central Atlas Tamazight, Moroccan Arabic and the like) is not
# read as Standard Moroccan Amazigh.
ZGH_PREFIXES = ("Zgh ", "Zgh-")
# The words the series writes after `Zgh` as language tags, read off its listing of 2026-12-21; `alt` marks an
# alternative form. Of them, only :data:`ZGH_WITH` leaves a title Standard Moroccan Amazigh.
ZGH_TAGS = frozenset({"shi", "tzm", "tmz", "ary", "rif", "kab", "fr", "alt"})
ZGH_WITH = frozenset({"shi", "tmz"})
ZGH_TITLE = re.compile(r"^Zgh(?P<tags>(?:[- ](?:" + "|".join(sorted(ZGH_TAGS)) + r")(?=[- ]))*)[- ](?P<body>.+)\.\w+$")
TIFINAGH_RUN = re.compile(r"[\u2D30-\u2D7F]+(?: [\u2D30-\u2D7F]+)*")
SERIES.update({prefix: ("zgh", ZGH_TITLE.pattern) for prefix in ZGH_PREFIXES})   # the word: :func:`series_word`
# The countries a series may join, where its speaker records one country's names: (prefix, the wiki code of the
# files' language) -> the ISO 3166-1 alpha-3 codes of those countries; a series not listed joins any card. The
# Spanish files of the named-language series join Spain's cards only (ruled 2026-12-11 by Jens Nordmark
# (@nordmarj)): its Spanish speaker records Spain's names, and a place elsewhere that shares a spelling (Córdoba in
# Argentina and Colombia, Mérida in Venezuela and Mexico, Trujillo, León in Nicaragua) is said there otherwise.
# The series `ES-pe - <name>` joins Peru's cards only (ruled 2026-12-29 by Jens Nordmark (@nordmarj)): its speaker
# records Peru's names in Peru's Spanish.
SERIES_COUNTRIES: dict[tuple[str, str], frozenset[str]] = {(NAMED_PREFIX, "es"): frozenset({"ESP"}),
                                                           ("ES-pe - ", "es"): frozenset({"PER"})}
MORE_CACHE = datasets.path("audio_search/native_more_cache.jsonl")
UNTAGGED = Path("reports/audio/untagged_for_reader.tsv")
UNTAGGED_COLUMNS = ("code", "field", "half", "spelling", "language", "file", "file_page", "description", "wiki",
                    "entry", "duration", "mp3_transcode", "licence", "author")
SITEMATRIX_API = "https://www.wikidata.org/w/api.php"
AUDIO_EXTENSIONS = ("ogg", "oga", "wav", "mp3", "flac", "opus", "webm", "m4a")

# A title's language tag -> the Wikipedia/Wiktionary code `wikipedia.wikis_for_language` gives the language:
# Lingua Libre's ISO 639-3 (`LL-Q150 (fra)-...`), and the ISO 639-1 codes a `Xx-` prefix writes.
ISO3_TAGS = {
    "eng": "en", "fra": "fr", "spa": "es", "por": "pt", "rus": "ru", "mkd": "mk", "tha": "th", "zgh": "zgh",
    "tzm": "zgh", "aze": "az", "azj": "az", "mlt": "mt", "fas": "fa", "pes": "fa", "swa": "sw", "swh": "sw",
    "cmn": "zh", "zho": "zh", "ron": "ro", "jpn": "ja", "sqi": "sq", "als": "sq", "ind": "id", "vie": "vi",
    "srp": "sr", "khm": "km", "kor": "ko", "sin": "si", "hbs": "sh", "bul": "bg", "mon": "mn", "khk": "mn",
    "gle": "ga", "kaz": "kk", "div": "dv", "msa": "ms", "zsm": "ms", "som": "so", "mlg": "mg", "plt": "mg",
    "ita": "it", "glv": "gv", "deu": "de", "nld": "nl", "pol": "pl", "ukr": "uk", "ell": "el", "tur": "tr",
    "ces": "cs", "slk": "sk", "hun": "hu", "fin": "fi", "swe": "sv", "nor": "no", "nob": "no", "nno": "nn",
    "dan": "da", "est": "et", "ekk": "et", "lav": "lv", "lvs": "lv", "lit": "lt", "slv": "sl", "hrv": "hr",
    "bos": "bs", "cat": "ca", "eus": "eu", "glg": "gl", "hye": "hy", "kat": "ka", "uzb": "uz", "uzn": "uz",
    "tgk": "tg", "kir": "ky", "tuk": "tk", "ben": "bn", "hin": "hi", "nep": "ne", "npi": "ne", "tam": "ta",
    "tel": "te", "urd": "ur", "amh": "am", "tir": "ti", "hau": "ha", "yor": "yo", "ibo": "ig", "zul": "zu",
    "xho": "xh", "afr": "af", "isl": "is", "fao": "fo", "cym": "cy", "gla": "gd", "bre": "br", "ltz": "lb",
    "mya": "my", "lao": "lo", "tgl": "tl", "fil": "tl", "bel": "be", "kin": "rw", "run": "rn", "sot": "st",
    "tsn": "tn", "ssw": "ss", "nya": "ny", "sna": "sn", "lin": "ln", "wol": "wo", "bam": "bm", "orm": "om",
    "gaz": "om", "sme": "se", "grn": "gn", "que": "qu", "quz": "qu", "ayr": "ay", "aym": "ay", "hat": "ht",
    "fij": "fj", "smo": "sm", "ton": "to", "mri": "mi", "haw": "haw", "oci": "oc", "cos": "co", "srd": "sc",
    "fry": "fy", "roh": "rm", "kmr": "ku", "ckb": "ckb", "pus": "ps", "ara": "ar", "heb": "he", "uig": "ug",
    "bod": "bo", "tet": "tet", "kal": "kl", "pap": "pap",
}
ISO1_TAGS = frozenset(v for v in ISO3_TAGS.values() if len(v) == 2)
# A Chinese variety written as the second part of a `Zh-` tag (`Zh-nan-...`, Min Nan) is its own language.
VARIETY_SUBTAGS = frozenset({"nan", "yue", "cdo", "hak", "wuu", "gan", "hsn", "cjy", "cpx"})
# A Chinese variety whose edition is coded otherwise than its tag (ruled 2026-12-22 by Jens Nordmark (@nordmarj),
# "Fix, measure, then apply"): Lingua Libre's `LL-Q9186 (yue)-` and a `Zh-yue-` title are Cantonese, whose edition
# is `zh-yue`; `(nan)` and `Zh-nan-` are Min Nan, whose edition, Taiwanese Hokkien's, is `zh-min-nan`
# (`wikipedia.LANGUAGE_WIKIS`). Read as their bare tags they never met a half's edition, so no Cantonese or Hokkien
# recording was joined to its half and Lingua Libre's Cantonese series served no edition.
TAG_EDITIONS = {"yue": "zh-yue", "nan": "zh-min-nan"}
ISO3_TAGS.update(TAG_EDITIONS)
# A `Yue-` title is Cantonese (ruled 2026-12-22 by Jens Nordmark (@nordmarj), "Teach the tool, take it"): English
# Wiktionary's Cantonese recordings are titled `Yue-<jyutping>.<ext>` (`Yue-jung1waan4.ogg` on the entry 中環), a
# three-letter tag :data:`PREFIX_TAG` does not read. Most such titles write the name romanised, so they join a half
# through an entry that uses them; one that writes the name as the card does (`Yue-香港.oga`) is asked by the title
# probe too (:data:`PROBE_TAGS`).
YUE_TAG = re.compile(r"^[Yy]ue(?:-| - )")
LL_TAG = re.compile(r"^LL-Q\d+ \((?P<iso3>[a-z]{3})\)-")
PREFIX_TAG = re.compile(r"^(?P<tag>[A-Za-z]{2})(?:-(?P<sub>[A-Za-z]{2,4}))*(?:-| - )")


def named_language(words: str) -> str:
    """The wiki code of a language named in words (`Spanish` -> `es`, `Catalan` -> `ca`), read off the names the
    `language` column uses (`wikipedia.LANGUAGE_WIKIS`); empty where the words name no such language, or one with
    more than one edition."""
    from . import wikipedia

    wikis = wikipedia.LANGUAGE_WIKIS.get(" ".join(words.split()).lower(), ())
    return wikis[0] if len(wikis) == 1 else ""


def zgh_series(file: str) -> tuple[frozenset[str], str] | None:
    """``(the tags after `Zgh`, the Tifinagh the title writes)`` for a recording of the `Zgh` series
    (:data:`ZGH_TITLE`); the Tifinagh is empty where the title writes none or more than one run of it. None for any
    other title, a picture of the same uploader's (`Zgh plake ... ⵛⴼⵛⴰⵡⵏ.jpg`, a road sign) among them."""
    file = nfc(file.removeprefix("File:").replace("_", " "))
    m = ZGH_TITLE.match(file)
    if not m or file.rsplit(".", 1)[-1].lower() not in AUDIO_EXTENSIONS:
        return None
    runs = TIFINAGH_RUN.findall(m["body"])
    return frozenset(t for t in re.split(r"[- ]", m["tags"]) if t), runs[0] if len(runs) == 1 else ""


def zgh_word(file: str) -> str:
    """The Tifinagh a title of the `Zgh` series says in Standard Moroccan Amazigh: the one run it writes, where
    its tags beside `Zgh` are no more than :data:`ZGH_WITH`; empty otherwise."""
    parsed = zgh_series(file)
    return parsed[1] if parsed and parsed[0] <= ZGH_WITH else ""


def title_language(file: str) -> str:
    """The language a pronunciation file's title names, as a wiki code (`LL-Q150 (fra)-...` and `Fr-Paris.ogg`
    -> `fr`, `Zh-hak-...` -> `hak`, `Pronunciation of Burgos in Spanish.ogg` -> `es`, `Zgh-shi TaTa ⵟⴰⵟⴰ.ogg` ->
    `zgh`); empty where the title names none (`Hanoi.ogg`), or more than :data:`ZGH_WITH` beside `Zgh`. A two-letter
    prefix counts only when a hyphen (or ` - `) follows it, so `La Paz.ogg` names no language. Cantonese and Min Nan
    are read as their editions (:data:`TAG_EDITIONS`): `LL-Q9186 (yue)-...`, `Zh-yue-...` and `Yue-jung1waan4.ogg`
    -> `zh-yue`, `Zh-nan-...` -> `zh-min-nan`."""
    file = nfc(file.removeprefix("File:").replace("_", " "))
    m = LL_TAG.match(file)
    if m:
        return ISO3_TAGS.get(m["iso3"], m["iso3"])
    m = NAMED_TITLE.match(file)
    if m:
        return named_language(m["lang"])
    zgh = zgh_series(file)
    if zgh is not None:
        return "zgh" if zgh[0] <= ZGH_WITH else ""
    if YUE_TAG.match(file):
        return TAG_EDITIONS["yue"]
    m = PREFIX_TAG.match(file)
    if not m:
        return ""
    parts = re.split(r"-", file[:m.end()].rstrip("- ").replace(" ", ""))
    for sub in parts[1:]:
        if sub.lower() in VARIETY_SUBTAGS:
            return TAG_EDITIONS.get(sub.lower(), sub.lower())
    tag = m["tag"].lower()
    return tag if tag in ISO1_TAGS else ""


@dataclass(frozen=True)
class Half:
    code: str
    field: str
    half: int
    spelling: str
    short: str                                  # the half less its type word, or empty
    languages: tuple[str, ...]
    wikis: tuple[tuple[str, str], ...]          # (wiki code, the language it is the wiki of)


def native_halves(notes: Path = datasets.resolve("assets/notes/regions.tsv"),
                  entities: Path = datasets.resolve("assets/notes/entities.tsv")) -> list[Half]:
    """Every live card's native halves, split as the build splits them, with their languages' wikis."""
    from . import wikipedia, wiktionary
    from .notedata import country_of

    live = {r["code"] for r in _read_tsv(Path(entities)) if r.get("status") == "live"}
    out = []
    for row in _read_tsv(Path(notes)):
        code = row.get("code", "")
        if code not in live:
            continue
        for fld in FIELDS:
            for n, (half, langs) in enumerate(wiktionary.halves(row.get(fld, ""), row.get("language", "")), start=1):
                half = nfc(half)
                wikis = tuple(dict.fromkeys((w, lang) for lang in langs
                                            for w in wikipedia.wikis_for_language(lang, country_of(code))))
                out.append(Half(code, fld, n, half, nfc(wiktionary.less_type_word(half, country_of(code))[0]),
                                tuple(langs), wikis))
    return out


def half_languages(halves: list[Half], notes: Path = datasets.resolve("assets/notes/regions.tsv")
                   ) -> dict[tuple[str, str, int], tuple[str, ...]]:
    """(code, field, half) -> the half's languages, for :func:`refusal`. As :func:`native_halves` gives them, except
    that the cities of a split capital each take every language of the card: `wiktionary.halves` pairs halves with
    languages wherever the counts match, which reads `Bacolod / Dumaguete` on a `Filipino / English` card as a
    Filipino and an English name (PH-18; ZAF's three capitals, IE-TA's two likewise). A split capital is a
    `capitalOri` with as many halves as its `capitalEng`, more than one (a bilingual name of one city has one
    English half)."""
    from . import audio_eng, wikipedia

    rows = {r.get("code", ""): r for r in _read_tsv(Path(notes))}
    out = {}
    for h in halves:
        langs = h.languages
        row = rows.get(h.code, {})
        if h.field == "capitalOri":
            native = [p for p in re.split(r"\s+/\s+", row.get("capitalOri", "")) if p.strip() and p.strip() != NONE]
            if len(native) > 1 and len(native) == len(audio_eng.spoken_halves(row.get("capitalEng", ""))):
                langs = tuple(wikipedia.split_languages(row.get("language", "")))
        out[(h.code, h.field, h.half)] = langs
    return out


def commons_title(file: str) -> str:
    """A file as Commons names it: first letter capitalised (a Wiktionary may write `it-Lombardia.ogg` for
    Commons' `It-Lombardia.ogg`), NFC."""
    file = nfc(file.removeprefix("File:").replace("_", " "))
    return file[:1].upper() + file[1:]


def _forms(h: Half) -> list[tuple[str, str]]:
    return [(h.spelling, "exact")] + ([(h.short, "less-type-word")] if h.short else [])


class Forms:
    """The halves by the spellings they are said under, to join a listed title's word to: by its exact spelling, or,
    in a language of :data:`CASE_BLIND`, whatever its case."""

    def __init__(self, halves: list[Half]):
        self.exact: dict[str, list[tuple[Half, str, str]]] = collections.defaultdict(list)
        self.blind: dict[str, list[tuple[Half, str, str]]] = collections.defaultdict(list)
        for h in halves:
            for spelling, match in _forms(h):
                self.exact[spelling].append((h, match, spelling))
                if any(w in CASE_BLIND for w, _name in h.wikis):
                    self.blind[folded(spelling)].append((h, match, spelling))

    def said(self, word: str, wiki: str) -> list[tuple[Half, str, str]]:
        """``(half, match, the card's spelling)`` for every half ``word`` says in the language of ``wiki``."""
        return self.blind.get(folded(word), []) if wiki in CASE_BLIND else self.exact.get(word, [])


def series_may_join(file: str, code: str) -> bool:
    """May this file join a card of ``code``'s country? False only for a file of a series bound to other countries
    (:data:`SERIES_COUNTRIES`), by whatever source the file was found: a Wiktionary entry that uses it binds it no
    less than the series' own listing."""
    from .notedata import country_of

    file = commons_title(file)
    for (prefix, wiki), countries in SERIES_COUNTRIES.items():
        if file.startswith(prefix) and title_language(file) == wiki:
            return country_of(code) in countries
    return True


def series_word(prefix: str, title: str) -> str:
    """The word a title of the series ``prefix`` says, NFC: what the series' pattern cuts out, or, in the `Zgh`
    series, the Tifinagh it says (:func:`zgh_word`); empty where it says none the tool reads."""
    if prefix in ZGH_PREFIXES:
        return zgh_word(title)
    m = re.match(SERIES[prefix][1], nfc(title))
    return nfc(m["w"]) if m else ""


def series_candidates(halves: list[Half], listed: dict[str, list[str]]) -> list[dict[str, str]]:
    """Candidate rows (no file facts yet) for every series title whose word is a half's spelling, or the half
    less its type word, in the series' language (a French title in any case, :data:`CASE_BLIND`), on a card of a
    country the series may join (:func:`series_may_join`). ``listed`` is prefix -> titles."""
    index = Forms(halves)
    out = []
    for prefix, titles in listed.items():
        wiki = SERIES[prefix][0]
        for title in titles:
            word = series_word(prefix, title)
            if not word:
                continue
            said = wiki or title_language(title)     # a series with no code: the language its title names
            if not said:
                continue
            for h, match, spelling in index.said(word, said):
                lang = next((name for w, name in h.wikis if w == said), None)
                if lang is not None and series_may_join(title, h.code):
                    out.append({"code": h.code, "field": h.field, "half": str(h.half), "spelling": spelling,
                                "language": lang, "source": SERIES_SOURCE, "file": nfc(title), "match": match,
                                "tie": "spelling-only"})
    return out


def wiktionary_candidates(halves: list[Half], entries: dict[tuple[str, str], list[str]]
                          ) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """``(counting, untagged)`` candidate rows from the own-language Wiktionaries. ``entries`` is
    (wiki, exact title) -> the audio files the entry uses. A file whose title names the half's language counts;
    one naming another language is nothing; one naming none goes to the reader's list."""
    counting, untagged = [], []
    for h in halves:
        if in_abjad(" / ".join(h.languages), h.spelling):
            continue
        for wiki, lang in h.wikis:
            for spelling, match in _forms(h):
                for file in entries.get((wiki, spelling), ()):
                    file = commons_title(file)
                    row = {"code": h.code, "field": h.field, "half": str(h.half), "spelling": spelling,
                           "language": lang, "source": f"wiktionary-{wiki}wiktionary", "file": file, "match": match,
                           "tie": "spelling-only", "wiki": wiki, "entry": spelling}
                    tag = title_language(file)
                    if tag == wiki:
                        if series_may_join(file, h.code):
                            counting.append(row)
                    elif not tag:
                        untagged.append(row)
    return counting, untagged


def _open_wiktionaries(cache) -> set[str]:
    data = cache.get(SITEMATRIX_API, {"format": "json", "action": "sitematrix", "smtype": "language", "smstate": "all",
                                      "smsiteprop": "dbname|code", "smlimit": "max"})
    out = set()
    for key, entry in data.get("sitematrix", {}).items():
        if key == "count" or not isinstance(entry, dict):
            continue
        for site in entry.get("site", []):
            if site.get("code") == "wiktionary" and "closed" not in site and "private" not in site:
                out.add(site["dbname"][: -len("wiktionary")].replace("_", "-"))
    return out


def _cached_batches(cache, api: str, prop: str, first, titles: list[str]) -> dict[str, tuple[str, ...]]:
    """title -> the latest cached batch of ``prop`` asked of ``api`` that holds it. An answer is reused per title,
    whatever batch it came in: a narrowed run, or a card added or renamed, batches the titles anew, and a batch key
    alone would ask every one of them again. ``first(batch)`` is a batch's first request; a cached request that is
    not one (a continuation) is not a batch."""
    latest: dict[str, tuple[str, ...]] = {}
    path = getattr(cache, "path", None)
    if path is None or not Path(path).exists():
        return latest
    want, marker = set(titles), f'"prop": "{prop}"'
    with Path(path).open(encoding="utf-8") as f:
        for line in f:
            head = line[:600]
            if marker not in head or api not in head:
                continue
            params = json.loads(line)["params"]
            batch = tuple(params.get("titles", "").split("|"))
            if params == first(list(batch)):          # a batch's first page; its later pages follow from it
                latest.update({t: batch for t in batch if t in want})
    return latest


def entry_files(cache, wiki: str, titles: list[str]) -> dict[tuple[str, str], list[str]]:
    """(wiki, exact title) -> the audio files its entry uses, by `prop=images`; a title the wiki redirects is
    answered by the page it redirects to (`广东` -> `廣東`, `จังหวัดเชียงใหม่` -> `เชียงใหม่`), as measured and ruled on
    2026-11-08; a missing title has none."""
    api = f"https://{wiki}.wiktionary.org/w/api.php"
    out: dict[tuple[str, str], list[str]] = {}

    def first(batch: list[str]) -> dict:
        return {"format": "json", "formatversion": "2", "action": "query", "prop": "images",
                "titles": "|".join(batch), "imlimit": "max", "redirects": "1"}

    def ask(batch: list[str], keep: set[str] | None = None) -> None:
        """One batch's answer, every page of it, into ``out``: of the titles in ``keep`` alone, where given."""
        params, found = first(batch), {}
        while True:
            data = cache.get(api, params)
            q = data.get("query") or {}
            back: dict[str, list[str]] = collections.defaultdict(list)
            for step in q.get("normalized", []) + q.get("redirects", []):
                back[step["to"]] += back.get(step["from"], []) or [step["from"]]
            for page in q.get("pages", []):
                if page.get("missing") or page.get("invalid"):
                    continue
                files = [im["title"].split(":", 1)[1] for im in page.get("images", [])
                         if im["title"].rsplit(".", 1)[-1].lower() in AUDIO_EXTENSIONS]
                for asked in {page["title"], *back.get(page["title"], [])}:
                    key = (wiki, nfc(asked))
                    found[key] = sorted(set(found.get(key, [])) | set(files))
            cont = data.get("continue")
            if not cont:
                break
            params = {**params, **{k: str(v) for k, v in cont.items()}}
        out.update({key: files for key, files in found.items() if keep is None or key[1] in keep})

    latest = _cached_batches(cache, api, "images", first, titles)
    for batch in dict.fromkeys(latest.values()):
        ask(list(batch), keep={nfc(t) for t in batch if latest.get(t) == batch})
    todo = [t for t in titles if t not in latest]
    for batch in batches(todo):
        ask(batch)
    return {k: v for k, v in out.items() if v}


def _others(path: Path, codes: frozenset[str] | None) -> list[dict[str, str]]:
    """The rows of a measurement's table a narrowed run leaves as they stand: every row of another card. None
    where the run is not narrowed, which writes the table whole."""
    if codes is None or not Path(path).exists():
        return []
    return [r for r in _read_tsv(Path(path)) if r.get("code") not in codes]


def measure_more(offline: bool = False, out_dir: Path = MEASUREMENT_DIR, untagged_path: Path = UNTAGGED,
                 log=print, codes: frozenset[str] | None = None, cache=None) -> collections.Counter:
    """The two sources of 2026-11-08 -> ``out_dir/`` :data:`MORE_CANDIDATES`, and the untagged files ->
    ``untagged_path``. Every API answer is cached in :data:`MORE_CACHE`; offline, an uncached request raises.
    Narrowed to ``codes``, only those cards' halves are asked about, and both tables keep every other card's rows."""
    from . import audio_eng

    cache = cache or audio_eng.Cache(path=MORE_CACHE, offline=offline, http=Http(), log=log)
    halves = [h for h in native_halves() if codes is None or h.code in codes]
    listed = {prefix: audio_eng.list_prefix(cache, prefix, log=lambda *a: None) for prefix in SERIES}
    rows = series_candidates(halves, listed)
    open_wikis = _open_wiktionaries(cache)
    titles: dict[str, set[str]] = collections.defaultdict(set)
    for h in halves:
        if in_abjad(" / ".join(h.languages), h.spelling):
            continue
        for wiki, _lang in h.wikis:
            if wiki != "en" and wiki in open_wikis:
                titles[wiki].update(s for s, _m in _forms(h))
    entries: dict[tuple[str, str], list[str]] = {}
    for wiki in sorted(titles):
        entries.update(entry_files(cache, wiki, sorted(titles[wiki])))
    counting, untagged = wiktionary_candidates(halves, entries)
    rows += counting
    for r in rows:
        r["_counts"] = True
    infos = audio_eng.videoinfo(cache, sorted({r["file"] for r in rows + untagged}), log=lambda *a: None)
    tally = collections.Counter()
    kept = []
    for r in rows + untagged:
        info = infos.get(r["file"]) or {"missing": True}
        r.update(licence=info.get("licence", ""), author=" ".join(info.get("author", "").split()),
                 duration="" if info.get("duration") is None else str(info["duration"]),
                 mp3_transcode="yes" if info.get("mp3") else "no", description=info.get("description", ""),
                 file_page=file_page(r["file"]))
        if info.get("missing", True):
            tally[f"{r['source'].split('-')[0]}: missing on Commons, dropped"] += 1
            continue
        kept.append(r)
    good = [r for r in kept if r.get("_counts")]
    cols = ("code", "field", "half", "spelling", "language", "source", "file", "licence", "author", "duration",
            "mp3_transcode", "match", "tie")
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    written = _others(Path(out_dir) / MORE_CANDIDATES, codes) + good
    safewrite.write_text(Path(out_dir) / MORE_CANDIDATES, "\n".join(
        ["\t".join(cols)] + ["\t".join(" ".join(str(r.get(c, "")).split()) for c in cols)
                             for r in sorted(written, key=lambda r: tuple(r[c] for c in cols))]) + "\n",
        encoding="utf-8-sig", newline="\n")
    left = list({(r["code"], r["field"], r["half"], r["file"]): r for r in sorted(
        (r for r in kept if not r.get("_counts")),
        key=lambda r: (r["code"], r["field"], int(r["half"]), r["file"], r["match"]), reverse=True)}.values())[::-1]
    if codes is not None:
        left = sorted(_others(Path(untagged_path), codes) + left,
                      key=lambda r: (r["code"], r["field"], int(r["half"]), r["file"]))
    Path(untagged_path).parent.mkdir(parents=True, exist_ok=True)
    safewrite.write_text(Path(untagged_path), "\n".join(
        ["\t".join(UNTAGGED_COLUMNS)] + ["\t".join(" ".join(str(r.get(c, "")).split()) for c in UNTAGGED_COLUMNS)
                                         for r in left]) + "\n", encoding="utf-8-sig", newline="\n")
    tally.update({"series titles listed": sum(map(len, listed.values())), "wiktionaries asked": len(titles),
                  "entries with audio": len(entries), "candidate rows": len(good),
                  "untagged rows for a reader": len(left), **{f"requests: {k}": v for k, v in cache.hits.items()}})
    for r in good:
        tally[f"rows from {r['source'] if r['source'] == SERIES_SOURCE else 'wiktionary-<lang>'}"] += 1
    return tally


# --- English Wiktionary's entries for the native spellings (ruled 2026-11-19) ----------------------------
#
# Ruled 2026-11-19 by Jens Nordmark (@nordmarj): the 2026-11-01 measurement reads English Wiktionary's entries only
# where the IPA mirror stored them (cells whose IPA was empty), and `--measure-more` asks only the half's
# own-language Wiktionary, so neither asks English Wiktionary's entry for a native spelling - `Берово`, `Bərdə` - for
# its audio, which is mostly a language-tagged file whose title is romanised (`Mk-Berovo.ogg`, `Az-Barda.ogg`) and
# so beyond the Commons title probe. :func:`measure_enwiktionary` asks English Wiktionary, by exact title through
# its API, for the audio files on the entry of every native half with no row in the table - the spelling and the
# half less its type word - and joins them under the rules above: a file counts where its title tags the half's
# language, or, untagged, where the entry sets it in the half's language section (its `==Language==` heading or
# the language code of its `{{audio}}` template); no abjad half is asked (an entry is no Wikidata tie); every
# refusal and the order apply unchanged. Only the halves with no row are asked, so a choice already in the table
# cannot move. `uv run python -m src.audio --measure-enwiktionary [--offline]`.

ENWIKT_CANDIDATES = "audio_candidates_enwiktionary.tsv"
ENWIKT_CACHE = datasets.path("audio_search/native_enwiktionary_cache.jsonl")
ENWIKT_UNTAGGED = Path("reports/audio/untagged_enwiktionary_for_reader.tsv")
ENWIKT_SOURCE = "wiktionary-enwiktionary"
_L2 = re.compile(r"^==\s*([^=].*?)\s*==\s*$", re.M)
_AUDIO_TEMPLATE = re.compile(r"\{\{\s*audio[\w-]*\s*\|\s*([^|}]+?)\s*\|\s*([^|}]+?)\s*[|}]", re.I)
_FILE_LINK = re.compile(r"\[\[\s*(?:File|Image)\s*:\s*([^|\]]+?)\s*[|\]]", re.I)


def wikitext_sections(text: str) -> dict[str, set[str]]:
    """Commons file -> where an entry's wikitext sets it: its `==Language==` heading, lower-cased, and
    `code:<xx>` for the language code of the `{{audio}}` template naming it."""
    out: dict[str, set[str]] = collections.defaultdict(set)
    heads = [(m.start(), m.group(1).strip().lower()) for m in _L2.finditer(text or "")]
    for n, (pos, head) in enumerate(heads):
        end = heads[n + 1][0] if n + 1 < len(heads) else len(text)
        part = text[pos:end]
        for m in _AUDIO_TEMPLATE.finditer(part):
            file = m.group(2)
            if file.rsplit(".", 1)[-1].lower() in AUDIO_EXTENSIONS:
                out[commons_title(file)] |= {head, f"code:{m.group(1).strip().lower()}"}
        for m in _FILE_LINK.finditer(part):
            if m.group(1).rsplit(".", 1)[-1].lower() in AUDIO_EXTENSIONS:
                out[commons_title(m.group(1))].add(head)
    return dict(out)


def entry_wikitext(cache, titles: list[str], wiki: str = "en") -> dict[str, str]:
    """exact title -> its entry's wikitext, redirects followed as :func:`entry_files` follows them, and answers
    reused per title as it reuses them."""
    api = f"https://{wiki}.wiktionary.org/w/api.php"
    out: dict[str, str] = {}

    def first(batch: list[str]) -> dict:
        return {"format": "json", "formatversion": "2", "action": "query", "prop": "revisions",
                "rvprop": "content", "rvslots": "main", "titles": "|".join(batch), "redirects": "1"}

    def ask(batch: list[str], keep: set[str] | None = None) -> None:
        data = cache.get(api, first(batch))
        q = data.get("query") or {}
        back: dict[str, list[str]] = collections.defaultdict(list)
        for step in q.get("normalized", []) + q.get("redirects", []):
            back[step["to"]] += back.get(step["from"], []) or [step["from"]]
        for page in q.get("pages", []):
            revs = page.get("revisions") or []
            if not revs:
                continue
            text = ((revs[0].get("slots") or {}).get("main") or {}).get("content", "")
            for asked in {page["title"], *back.get(page["title"], [])}:
                if keep is None or nfc(asked) in keep:
                    out[nfc(asked)] = text

    latest = _cached_batches(cache, api, "revisions", first, titles)
    for batch in dict.fromkeys(latest.values()):
        ask(list(batch), keep={nfc(t) for t in batch if latest.get(t) == batch})
    for batch in batches([t for t in titles if t not in latest]):
        ask(batch)
    return out


def enwiktionary_candidates(halves: list[Half], entries: dict[tuple[str, str], list[str]],
                            sections: dict[str, dict[str, set[str]]] | None = None
                            ) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """``(counting, untagged)`` candidate rows from English Wiktionary's entries. ``entries`` is ("en", exact
    title) -> the audio files the entry uses; ``sections`` is exact title -> :func:`wikitext_sections`. A file counts
    for a half where its title tags one of the half's languages, or, with no tag, where the entry sets it in one of
    their sections; a file tagged with another language is nothing; an untagged one no section places goes to the
    reader's list. No abjad half is asked."""
    sections = sections or {}
    counting, untagged = [], []
    for h in halves:
        if in_abjad(" / ".join(h.languages), h.spelling) or not h.wikis:
            continue
        for spelling, match in _forms(h):
            for file in entries.get(("en", spelling), ()):
                file = commons_title(file)
                tag = title_language(file)
                where = sections.get(spelling, {}).get(file, set())
                base = {"code": h.code, "field": h.field, "half": str(h.half), "spelling": spelling,
                        "source": ENWIKT_SOURCE, "file": file, "match": match, "tie": "spelling-only",
                        "wiki": "en", "entry": spelling}
                for wiki, lang in h.wikis:
                    if tag == wiki or (not tag and (lang.lower() in where or f"code:{wiki}" in where)):
                        if series_may_join(file, h.code):
                            counting.append({**base, "language": lang})
                        break
                else:
                    if not tag:
                        untagged.append({**base, "language": " / ".join(h.languages)})
    return counting, untagged


def enwiktionary_halves(halves: list[Half], have: set[tuple], measured: set[tuple],
                        codes: frozenset[str] | None = None) -> tuple[list[Half], collections.Counter]:
    """The native halves English Wiktionary is asked about, and a tally of why. Narrowed to ``codes``, every half of
    those cards: the measurement is read as on a table with no row of theirs, whatever the selection has written
    since, so a rerun keeps and refreshes their rows. Over the whole deck, every half ``have`` (the table's keys)
    has no row for, and every half ``measured`` already holds (the keys of the measurement's two files, each row read
    under today's code and half as :class:`Today` reads it), so a rerun refreshes the rows on record and drops none
    for a row the selection took from them."""
    out, why = [], collections.Counter()
    for h in halves:
        key = (h.code, h.field, h.half)
        if codes is not None:
            if h.code in codes:
                out.append(h)
                why["halves of the cards named"] += 1
        elif key not in have:
            out.append(h)
            why["halves with no row"] += 1
        elif key in measured:
            out.append(h)
            why["halves with a row, measured before"] += 1
    return out, why


def measure_enwiktionary(offline: bool = False, out_dir: Path = MEASUREMENT_DIR, table: Path = TABLE,
                         untagged_path: Path = ENWIKT_UNTAGGED, log=print, codes: frozenset[str] | None = None,
                         cache=None) -> collections.Counter:
    """English Wiktionary's audio -> ``out_dir/`` :data:`ENWIKT_CANDIDATES`, and the untagged files no section
    places -> ``untagged_path``. Every API answer is cached in :data:`ENWIKT_CACHE`; offline, an uncached request
    raises. The halves asked about are :func:`enwiktionary_halves`'. Narrowed to ``codes``, both files keep every
    other card's rows as they stand."""
    from . import audio_eng

    cache = cache or audio_eng.Cache(path=ENWIKT_CACHE, offline=offline, http=Http(), log=log)
    every = native_halves()
    today, measured = Today(every, recoded_codes()), set()
    for path in (Path(out_dir) / ENWIKT_CANDIDATES, Path(untagged_path)):
        for r in (_read_tsv(path) if path.exists() else ()):
            # read as the selection reads it, under today's code and half; the untagged list has no `match`
            now = next((k for m in ((r["match"],) if r.get("match") else ("exact", "less-type-word"))
                        if (k := today.key(r["code"], r["field"], int(r["half"]), r["spelling"], m))), None)
            if now is not None:
                measured.add((now[0], r["field"], now[1]))
    halves, why = enwiktionary_halves(every, set(load(table)), measured, codes)
    asked = [h for h in halves if not in_abjad(" / ".join(h.languages), h.spelling) and h.wikis]
    titles = sorted({s for h in asked for s, _m in _forms(h)})
    entries = entry_files(cache, "en", titles)
    untagged_pages = sorted({t for (_w, t), files in entries.items() if any(not title_language(f) for f in files)})
    sections = {t: wikitext_sections(text) for t, text in entry_wikitext(cache, untagged_pages).items()}
    counting, untagged = enwiktionary_candidates(asked, entries, sections)
    for r in counting:
        r["_counts"] = True
    infos = audio_eng.videoinfo(cache, sorted({r["file"] for r in counting + untagged}), log=lambda *a: None)
    tally = collections.Counter()
    kept = []
    for r in counting + untagged:
        info = infos.get(r["file"]) or {"missing": True}
        r.update(licence=info.get("licence", ""), author=" ".join(info.get("author", "").split()),
                 duration="" if info.get("duration") is None else str(info["duration"]),
                 mp3_transcode="yes" if info.get("mp3") else "no", description=info.get("description", ""),
                 file_page=file_page(r["file"]))
        if info.get("missing", True):
            tally["missing on Commons, dropped"] += 1
            continue
        kept.append(r)
    good = [r for r in kept if r.get("_counts")]
    cols = ("code", "field", "half", "spelling", "language", "source", "file", "licence", "author", "duration",
            "mp3_transcode", "match", "tie")
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    written = _others(Path(out_dir) / ENWIKT_CANDIDATES, codes) + good
    safewrite.write_text(Path(out_dir) / ENWIKT_CANDIDATES, "\n".join(
        ["\t".join(cols)] + ["\t".join(" ".join(str(r.get(c, "")).split()) for c in cols)
                             for r in sorted(written, key=lambda r: tuple(r[c] for c in cols))]) + "\n",
        encoding="utf-8-sig", newline="\n")
    left = sorted({(r["code"], r["field"], r["half"], r["file"]): r for r in kept if not r.get("_counts")}.values(),
                  key=lambda r: (r["code"], r["field"], int(r["half"]), r["file"]))
    if codes is not None:
        left = sorted(_others(Path(untagged_path), codes) + left,
                      key=lambda r: (r["code"], r["field"], int(r["half"]), r["file"]))
    Path(untagged_path).parent.mkdir(parents=True, exist_ok=True)
    safewrite.write_text(Path(untagged_path), "\n".join(
        ["\t".join(UNTAGGED_COLUMNS)] + ["\t".join(" ".join(str(r.get(c, "")).split()) for c in UNTAGGED_COLUMNS)
                                         for r in left]) + "\n", encoding="utf-8-sig", newline="\n")
    tally.update({**why, "halves asked": len(asked), "titles asked": len(titles),
                  "entries with audio": len(entries), "entries read for their sections": len(untagged_pages),
                  "candidate rows": len(good), "untagged rows for a reader": len(left),
                  "halves with a candidate": len({(r["code"], r["field"], r["half"]) for r in good}),
                  **{f"requests: {k}": v for k, v in cache.hits.items()}})
    return tally


# --- the base measurement, for given cards ---------------------------------------------------------------
#
# The three sources the measurement of 2026-11-01 began with, for the cards named (a new card goes through every
# source its kin went through, ruled 2026-12-09 by Jens Nordmark (@nordmarj)):
#
# - **Lingua Libre** (``lingua-libre``): each language's files listed whole by prefix (`LL-Q1321 (spa)-`,
#   :data:`LINGUA_LIBRE_PREFIXES`) and joined on the exact spelling - the title ends in `-<spelling>.<ext>`, the half
#   or the half less its type word - in a language of the half; a French title joins whatever its case
#   (:data:`CASE_BLIND`). **The speaker check**: what stands between the prefix
#   and the spelling must be the file's own speaker (`audio_eng.speaker_ok`), so `...-Jean-Saint-Denis.wav` is no
#   recording of `Denis`. A listing is kept with the day it was made (:data:`LISTINGS_DIR`) and read again while
#   it is no older than ``max_age`` days; the listings the measurement of 2026-11-01 cached count as of that day.
# - **The Commons title probe** (``commons-title``): `<Xx>-<spelling>.<ext>` for the tag of each of the half's
#   languages and each of :data:`PROBE_EXTENSIONS`, asked by exact title.
# - **The recordings Wikidata ties to the card's own item** (``wikidata-...``, `tie` = `tied`): a P443 statement on
#   the region's or the current capital's item, in the half's language by its P407 (``wikidata-P443-item``; one
#   with no language is no tie, and is listed); the P443 qualifier of a native or official name
#   (``wikidata-P443-P1705``, ``-P1448``) and a lexeme form's P443 (``wikidata-lexeme``), each only where the name
#   or the form is the half's spelling. Read from the pronunciation mirror (`src/pronunciation.py`) for a card it
#   holds; for one it does not, the items' own statements are asked of Wikidata's API (`wbgetentities`, the item from
#   the Wikidata report, :func:`wikidata_records`), and its lexemes, which only the mirror finds, are read only
#   where the mirror holds the same item for another card (a capital two cards share).
#
# - **A Cantonese capital by its Jyutping** (``commons-title-jyutping``, ruled 2026-12-25): the `Yue-` titles listed
#   by prefix and joined on the romanised name (:func:`jyutping_candidates`).
#
# The rows go into :data:`CANDIDATES` in its own shape, in place of the cards' earlier rows from these sources; every
# other line of the table stays as it stands. A half with no candidate gets a row with no file, as the measurement
# wrote them. `uv run python -m src.audio --measure-base CODE [CODE ...] [--offline] [--max-age DAYS]`.

BASE_CACHE = datasets.path("audio_search/native_base_cache.jsonl")
LISTINGS_DIR = datasets.path("audio_search/listings")
OLD_LISTED = "2026-11-01"                     # the day the listings in `audio_eng.OLD_CACHE` were made
LISTING_MAX_AGE_DAYS = 60
LINGUA_LIBRE_SOURCE = "lingua-libre"
TITLE_SOURCE = "commons-title"
JYUTPING_SOURCE = "commons-title-jyutping"
BASE_SOURCES = frozenset({LINGUA_LIBRE_SOURCE, TITLE_SOURCE, JYUTPING_SOURCE, "wikidata-P443-item", "wikidata-P443-P1705",
                          "wikidata-P443-P1448", "wikidata-lexeme"})
PROBE_EXTENSIONS = ("ogg", "oga", "wav", "mp3", "flac")
TITLE_FORBIDDEN = frozenset("#<>[]|{}")
MEASURE_COLUMNS = ("code", "field", "half", "spelling", "language", "source", "file", "licence", "author", "duration",
                   "mp3_transcode", "match", "tie")
LL_BODY = re.compile(r"^LL-Q\d+(?: \([a-z]{3}\))?-(?P<body>.+)\.\w+$")
# Lingua Libre's file prefixes, `LL-Q<the language's Wikidata item> (<its ISO 639-3 code>)-`: those the measurement
# of 2026-11-01 listed, Catalan's and Basque's, and Bengali's (ruled 2026-12-15). A prefix serves the language its
# tag names (:func:`title_language`).
LINGUA_LIBRE_PREFIXES = (
    "LL-Q11059 (san)-", "LL-Q1321 (spa)-", "LL-Q13216 (zha)-", "LL-Q13263 (uig)-", "LL-Q13275 (som)-",
    "LL-Q13343 (mdf)-", "LL-Q13389 (bak)-", "LL-Q13955 (ara)-", "LL-Q1412 (fin)-", "LL-Q14196 (afr)-",
    "LL-Q14549 (sco)-", "LL-Q150 (fra)-", "LL-Q1568 (hin)-", "LL-Q1617 (urd)-", "LL-Q1860 (eng)-", "LL-Q188 (deu)-",
    "LL-Q25167 (nob)-", "LL-Q25258 (fao)-", "LL-Q25285 (tat)-", "LL-Q256 (tur)-", "LL-Q2585922 (oss)-",
    "LL-Q27175 (fry)-", "LL-Q27683 (ace)-", "LL-Q27776 (ady)-", "LL-Q28244 (amh)-", "LL-Q294 (isl)-",
    "LL-Q29952 (myv)-", "LL-Q33081 (dzo)-", "LL-Q33243 (bam)-", "LL-Q33262 (cha)-", "LL-Q33295 (fij)-",
    "LL-Q33298 (fil)-", "LL-Q33348 (chv)-", "LL-Q33357 (crh)-", "LL-Q33454 (ful)-", "LL-Q33491 (hat)-",
    "LL-Q33522 (kbd)-", "LL-Q33552 (kas)-", "LL-Q33569 (haw)-", "LL-Q33573 (kin)-", "LL-Q33583 (run)-",
    "LL-Q33634 (xal)-", "LL-Q33714 (krc)-", "LL-Q33823 (nep)-", "LL-Q33864 (orm)-", "LL-Q33868 (mni)-",
    "LL-Q33890 (nso)-", "LL-Q34011 (smo)-", "LL-Q34057 (tgl)-", "LL-Q34097 (tkl)-", "LL-Q34119 (tyv)-",
    "LL-Q34125 (tet)-", "LL-Q34271 (bod)-", "LL-Q34299 (sah)-", "LL-Q34311 (yor)-", "LL-Q35147 (quz)-",
    "LL-Q36096 (mos)-", "LL-Q36126 (kom)-", "LL-Q36163 (kmr)-", "LL-Q36368 (kur)-", "LL-Q36451 (mri)-",
    "LL-Q36811 (ckb)-", "LL-Q4439353 (zha)-", "LL-Q5111 (abk)-", "LL-Q5137 (guj)-", "LL-Q5146 (por)-",
    "LL-Q5287 (jpn)-", "LL-Q56299631 (xal)-", "LL-Q56475 (hau)-", "LL-Q56959 (xal)-", "LL-Q58680 (pus)-",
    "LL-Q5885 (tam)-", "LL-Q652 (ita)-", "LL-Q6654 (hrv)-", "LL-Q7026 (cat)-", "LL-Q7411 (nld)-",
    "LL-Q7598268 (zgh)-", "LL-Q7737 (rus)-", "LL-Q7838 (swa)-", "LL-Q7850 (zho)-", "LL-Q7913 (ron)-",
    "LL-Q7918 (bul)-", "LL-Q7930 (mlg)-", "LL-Q8108 (kat)-", "LL-Q8748 (sqi)-", "LL-Q8752 (eus)-", "LL-Q8785 (hye)-",
    "LL-Q891085 (guc)-", "LL-Q9027 (swe)-", "LL-Q9035 (dan)-", "LL-Q9043 (nor)-", "LL-Q9051 (ltz)-",
    "LL-Q9056 (ces)-", "LL-Q9058 (slk)-", "LL-Q9063 (slv)-", "LL-Q9067 (hun)-", "LL-Q9072 (est)-", "LL-Q9078 (lav)-",
    "LL-Q9078 (lvs)-", "LL-Q9083 (lit)-", "LL-Q9091 (bel)-", "LL-Q9129 (ell)-", "LL-Q9142 (gle)-", "LL-Q9166 (mlt)-",
    "LL-Q9168 (fas)-", "LL-Q9176 (kor)-", "LL-Q9186 (yue)-", "LL-Q9192 (cmn)-", "LL-Q9199 (vie)-", "LL-Q9205 (khm)-",
    "LL-Q9211 (lao)-", "LL-Q9217 (tha)-", "LL-Q9228 (mya)-", "LL-Q9237 (msa)-", "LL-Q9240 (ind)-", "LL-Q9246 (mon)-",
    "LL-Q9252 (kaz)-", "LL-Q9255 (kir)-", "LL-Q9260 (tgk)-", "LL-Q9264 (uzb)-", "LL-Q9267 (tuk)-", "LL-Q9288 (heb)-",
    "LL-Q9292 (aze)-", "LL-Q9296 (mkd)-", "LL-Q9299 (srp)-", "LL-Q9301 (hbs)-", "LL-Q9307 (glg)-", "LL-Q9314 (gla)-",
    "LL-Q9610 (ben)-",
)
# A variety with no ISO 639-3 code has a series whose prefix carries none (`LL-Q32641-Josep25535-València.wav`):
# prefix -> (the edition of its language, the one language name of the `language` column it is in). Such a series is
# joined to a half in that variety only - Valencian's to a Valencian half, never to a Catalan one - while the
# language's own series (`LL-Q7026 (cat)-`) serves every half of the edition, as it did on 2026-11-01.
LINGUA_LIBRE_VARIETIES = {"LL-Q32641-": ("ca", "Valencian")}


def prefixes_for(wiki: str) -> list[str]:
    """The Lingua Libre prefixes whose tag names the language of the ``wiki`` edition, and its varieties' own."""
    return ([p for p in LINGUA_LIBRE_PREFIXES if title_language(p + "x.wav") == wiki]
            + [p for p, (edition, _name) in LINGUA_LIBRE_VARIETIES.items() if edition == wiki])


def _listing_file(prefix: str, directory: Path) -> Path:
    return Path(directory) / (re.sub(r"[^A-Za-z0-9]+", "_", prefix).strip("_") + ".json")


def _old_listing(cache, prefix: str) -> list[str] | None:
    """The listing of ``prefix`` the measurement of 2026-11-01 cached, whole, or None."""
    from . import audio_eng

    first = {"format": "json", "formatversion": "2", "action": "query", "list": "allimages", "aiprefix": prefix,
             "ailimit": "500", "aiprop": ""}
    if audio_eng.cache_key(API, first) not in getattr(cache, "old_offsets", {}):
        return None
    reader = audio_eng.Cache(path=Path(cache.path).with_name("no-such-cache.jsonl"), old=None, offline=True)
    reader.old, reader.old_offsets = cache.old, cache.old_offsets
    try:
        return audio_eng.list_prefix(reader, prefix, log=lambda *a: None)
    except LookupError:                           # a listing cut short is no listing
        return None


def listing(prefix: str, cache, directory: Path = LISTINGS_DIR, max_age: int = LISTING_MAX_AGE_DAYS,
            offline: bool = False, today=None, log=print) -> tuple[list[str] | None, str]:
    """``(titles, the day they were listed)`` for a prefix: the newest listing on disk - this tool's own in
    ``directory``, or the one of 2026-11-01 - while it is no older than ``max_age`` days, else a new one, asked page
    by page and kept under today's date. Offline the newest on disk is taken whatever its age, and ``(None, "")``
    where there is none."""
    import datetime

    from . import audio_eng

    today = today or datetime.date.today()
    have: list[tuple[str, list[str]]] = []
    path = _listing_file(prefix, directory)
    if path.exists():
        stored = json.loads(path.read_text(encoding="utf-8"))
        have.append((stored["listed"], stored["titles"]))
    old = _old_listing(cache, prefix)
    if old is not None:
        have.append((OLD_LISTED, old))
    best = max(have, key=lambda pair: pair[0], default=None)
    if best is not None and (offline or (today - datetime.date.fromisoformat(best[0])).days <= max_age):
        return best[1], best[0]
    if offline:
        return None, ""
    part = path.with_suffix(".part.jsonl")        # the pages so far: a listing that died is taken up where it stopped
    pages = audio_eng.Cache(path=part, old=None, http=cache.http, log=log)
    titles = audio_eng.list_prefix(pages, prefix, log)
    cache.hits["fetched"] += pages.hits["fetched"]
    path.parent.mkdir(parents=True, exist_ok=True)
    safewrite.write_text(path, json.dumps({"prefix": prefix, "listed": today.isoformat(), "titles": titles},
                                          ensure_ascii=False) + "\n")
    part.unlink(missing_ok=True)
    return titles, today.isoformat()


def lingua_libre_candidates(halves: list[Half], listed: dict[str, list[str]]) -> list[dict[str, str]]:
    """Candidate rows (no file facts yet) for every listed Lingua Libre title that ends in a half's spelling, or
    the half less its type word, in a language of the half (a French title in any case, :data:`CASE_BLIND`). Each
    row's ``spelling`` is the card's, and it carries ``_speaker``, what its title puts between the prefix and the
    spelling, for the speaker check. ``listed`` is prefix -> titles."""
    index = Forms(halves)
    out = []
    for prefix, titles in listed.items():
        variety = LINGUA_LIBRE_VARIETIES.get(prefix)
        for title in titles:
            title = nfc(title)
            m = LL_BODY.match(title)
            if not m:
                continue
            wiki, body = variety[0] if variety else title_language(title), m["body"]
            for i, ch in enumerate(body):
                if ch != "-":
                    continue
                for h, match, spelling in index.said(body[i + 1:], wiki):
                    lang = next((name for w, name in h.wikis
                                 if w == wiki and (variety is None or name == variety[1])), None)
                    if lang is not None:
                        out.append({"code": h.code, "field": h.field, "half": str(h.half), "spelling": spelling,
                                    "language": lang, "source": LINGUA_LIBRE_SOURCE, "file": title, "match": match,
                                    "tie": "spelling-only", "_speaker": body[:i]})
    return out


# The tags the title probe asks under besides an edition's own code (`Zh-yue-`): Cantonese's `Yue-` (ruled
# 2026-12-22, :data:`YUE_TAG`), under which the measurement of 2026-11-01 found `Yue-香港.oga`.
PROBE_TAGS = {"zh-yue": ("Yue",)}


def probe_tags(wiki: str) -> tuple[str, ...]:
    """The tags the title probe writes for a half in the language of the ``wiki`` edition: the code, its first
    letter capitalised (`Gl`, `Zh-yue`), then any of :data:`PROBE_TAGS`."""
    return (f"{wiki[:1].upper()}{wiki[1:]}",) + PROBE_TAGS.get(wiki, ())


def title_candidates(halves: list[Half]) -> list[dict[str, str]]:
    """Candidate rows for the title probe: `<Xx>-<spelling>.<ext>` per language of the half (per tag of it,
    :func:`probe_tags`), per form, per extension. Whether a title exists is the file facts' to say."""
    out = []
    for h in halves:
        for spelling, match in _forms(h):
            if TITLE_FORBIDDEN & set(spelling):
                continue
            for wiki, lang in h.wikis:
                for tag in probe_tags(wiki):
                    for ext in PROBE_EXTENSIONS:
                        out.append({"code": h.code, "field": h.field, "half": str(h.half), "spelling": spelling,
                                    "language": lang, "source": TITLE_SOURCE,
                                    "file": f"{tag}-{spelling}.{ext}", "match": match, "tie": "spelling-only"})
    return out


# A Cantonese capital's recording found by its romanised title (ruled 2026-12-25 by Jens Nordmark (@nordmarj), "Match on
# Jyutping"): Commons titles its Cantonese series `Yue-<syllables and tone digits>.<ext>` (671 of its 690 `Yue-` sound
# files on 2026-12-25), and one no wiki uses is reached by no spelling. The Jyutping is read, never guessed, off the
# stored English Wikipedia articles the card's `#why` cites: the `j` of a template whose Chinese characters are the
# half's. **The series writes Yale's letters, not Jyutping's** (`Yue-waan1jai2.ogg` for 灣仔, Jyutping waan1 zai2;
# `Yue-jung1waan4.ogg` for 中環, zung1 waan4), a few titles Jyutping's (`Yue-gwong2zau1.opus`), so a title joins in
# either. Where the two differ the letters alone do not say which is meant (`j` is Yale's z and Jyutping's y): the
# file's own description must then give the name in Yale's accents too (`Pronunciation of waan1jai2 (wāanjái)`).
YUE_PREFIX = "Yue-"
YUE_ROMANISED = re.compile(r"^Yue-(?P<w>(?:[a-z]+[1-6])+)\.(?:" + "|".join(AUDIO_EXTENSIONS) + ")$")
HAN = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003ffff]")
JYUTPING_SYLLABLE = re.compile(r"([a-z]+)([1-6])(?:[*-]([1-6]))?[\s'-]*")      # `ho4*2`: a changed tone, said as the last
YALE_INITIALS = (("z", "j"), ("c", "ch"), ("j", "y"))
YALE_FINALS = (("oeng", "eung"), ("oek", "euk"), ("oe", "eu"), ("eoi", "eui"), ("eon", "eun"), ("eot", "eut"),
               ("eu", "ew"))
ENWIKI_CITE = re.compile(r"\bwiki:en:(\d+)@(\d+)")


def jyutping_syllables(text: str) -> tuple[str, ...]:
    """A template's `j` value as syllables with the tone said (`Sai<sup>1</sup> Waan<sup>1</sup> Ho<sup>4*2</sup>` ->
    `sai1 waan1 ho2`); empty where it holds anything else, two readings among them."""
    text = re.sub(r"<[^>]+>|\{\{[^|{}]*\||\}\}", "", text).strip().lower()
    if not re.fullmatch(f"(?:{JYUTPING_SYLLABLE.pattern})+", text):
        return ()
    return tuple(m[1] + (m[3] or m[2]) for m in JYUTPING_SYLLABLE.finditer(text))


def yale(syllable: str) -> str:
    """A Jyutping syllable in Yale's letters, its tone a digit: `zai2` -> `jai2`, `hoeng1` -> `heung1`, `jyun4` ->
    `yun4`, `saa1` -> `sa1`."""
    body, tone = syllable[:-1], syllable[-1]
    initial = next((i for i, _y in YALE_INITIALS if body.startswith(i)), "")
    final = body[len(initial):]
    for jyut, written in YALE_FINALS:
        if final.endswith(jyut):
            final = final[:-len(jyut)] + written
            break
    if final.endswith("aa"):
        final = final[:-1]
    if initial == "j" and final.startswith("yu"):
        initial = ""
    return dict(YALE_INITIALS).get(initial, initial) + final + tone


def yale_accented(syllable: str) -> str:
    """A Yale syllable with its tone in accents and `h`, as a description writes it: `jai2` -> `jái`, `waan4` ->
    `wàahn`."""
    body, tone = syllable[:-1], syllable[-1]
    m = re.match(r"([^aeiou]*?)([aeiou]+|(?:m|ng)$)(.*)$", body)
    if not m:
        return body
    initial, vowels, coda = m.groups()
    mark = {"1": "\u0304", "2": "\u0301", "4": "\u0300", "5": "\u0301"}.get(tone, "")
    return nfc(initial + vowels[0] + mark + vowels[1:] + ("h" if tone in "456" else "") + coda)


def stored_jyutping(halves: list[Half], notes: Path = datasets.resolve("assets/notes/regions.tsv"),
                    mirror: Path | None = None, log=print) -> dict[tuple[str, str, int], tuple[str, ...]]:
    """(code, field, half) -> the half's Jyutping, for each Cantonese capital one of the card's cited English articles
    gives it for: `j` where `t`, `c` or `l` writes the half's own characters, `j2` where `t2` and the like do. Articles
    that disagree give none."""
    from . import wikipedia
    from .capitalpoints import _template_at, template_params

    mirror = wikipedia.DEST if mirror is None else Path(mirror)
    wanted = [h for h in halves if h.field == "capitalOri" and any(w == "zh-yue" for w, _l in h.wikis)
              and HAN.search(h.spelling)]
    codes = {h.code for h in wanted}
    whys = {r["code"]: r.get("#why", "") for r in (_read_tsv(Path(notes)) if wanted else ()) if r.get("code") in codes}
    pages: dict[tuple[str, str], list[dict[str, str]]] = {}
    out = {}
    for h in wanted:
        said: dict[tuple[str, ...], str] = {}
        for cite in dict.fromkeys(ENWIKI_CITE.findall(whys.get(h.code, ""))):
            if cite not in pages:
                text = (wikipedia.stored_revision(mirror, "en", *cite) or {}).get("wikitext", "")
                pages[cite] = [params for m in re.finditer(r"\{\{\s*(?:infobox chinese|chinese|zhi?|lang-zh)\s*\|", text, re.I)
                               if (params := template_params(_template_at(text, m.start())))]
            for params in pages[cite]:
                for name, value in params.items():
                    n = re.fullmatch(r"[tcl](\d*)", name)
                    if n and "".join(HAN.findall(re.split(r"<br|\(", value)[0])) == h.spelling:
                        syllables = jyutping_syllables(params.get("j" + n[1], ""))
                        if len(syllables) == len(h.spelling):
                            said.setdefault(syllables, "wiki:en:%s@%s" % cite)
        if len(said) == 1:
            out[(h.code, h.field, h.half)] = next(iter(said))
        elif said:
            log(f"{h.code} {h.field} half {h.half}: {h.spelling} has more than one Jyutping, not joined: "
                + ", ".join(f"{' '.join(s)} ({cite})" for s, cite in said.items()))
    return out


def jyutping_candidates(halves: list[Half], titles: list[str], said: dict[tuple[str, str, int], tuple[str, ...]]
                        ) -> list[dict[str, str]]:
    """Candidate rows (no file facts yet) for every `Yue-` title that writes the Jyutping of a half in ``said``
    (:func:`stored_jyutping`), in Jyutping's letters or in Yale's. A row whose two spellings differ carries ``_yale``,
    the accented name the file's description must give (:func:`yale_accented`)."""
    listed: dict[str, list[str]] = collections.defaultdict(list)
    for title in titles:
        m = YUE_ROMANISED.match(nfc(title))
        if m:
            listed[m["w"]].append(nfc(title))
    out = []
    for h in halves:
        syllables = said.get((h.code, h.field, h.half))
        if not syllables:
            continue
        jyut, in_yale = "".join(syllables), [yale(s) for s in syllables]
        lang = next(name for w, name in h.wikis if w == "zh-yue")
        for word in dict.fromkeys((jyut, "".join(in_yale))):
            for title in listed.get(word, ()):
                row = {"code": h.code, "field": h.field, "half": str(h.half), "spelling": h.spelling, "language": lang,
                       "source": JYUTPING_SOURCE, "file": title, "match": "exact", "tie": "spelling-only"}
                if jyut != "".join(in_yale):
                    row["_yale"] = "".join(map(yale_accented, in_yale))
                out.append(row)
    return out


def described_as_said(row: dict[str, str], description: str) -> bool:
    """Does the file's description give the accented name a :func:`jyutping_candidates` row needs? True for a row that
    needs none. The `h` of a low tone is not asked for after a grave accent, which says the tone alone: the series
    describes 中環 as `jūngwàan`, Yale's `jūngwàahn`."""
    def plain(text: str) -> str:
        return re.sub("(\u0300[aeiou]*)h", r"\1", unicodedata.normalize("NFD", folded(text)).replace(" ", ""))
    return plain(row.get("_yale", "")) in plain(description)


def wikidata_candidates(halves: list[Half], records) -> tuple[list[dict[str, str]], list[str]]:
    """``(rows, notes)``: the recordings the pronunciation mirror's item ``records`` tie to the cards of
    ``halves``, as `tied` candidate rows, and a line for each recording left out or stated oddly - a statement
    with no language, a name or a form that is not the half's spelling, a title naming another language than
    its statement."""
    from . import pronunciation

    by_card: dict[tuple[str, str], list[Half]] = collections.defaultdict(list)
    for h in halves:
        by_card[(h.code, h.field)].append(h)
    rows, notes = [], []

    def language(h: Half, entry: dict) -> str | None:
        return next((name for name in h.languages if pronunciation.entry_matches_language(entry, [name])), None)

    def said_by(record: dict, a: dict, mine: list[Half], field: str) -> list[tuple[Half, str]]:
        """``(half, language)`` for each half an item's own recording ``a`` may say: those in its language. A
        capital of several halves in one language is two cities (`Forlì / Cesena`), each with its own item, and the
        recording joins only the half the item names, by a label or a native name spelled as the half (ruled
        2026-12-15); every one of them where it names none."""
        said = [(h, lang) for h in mine if (lang := language(h, a))]
        if field != "capitalOri" or len(said) < 2:
            return said
        names = ({nfc(v) for v in (record.get("labels") or {}).values()}
                 | {nfc(n.get("value", "")) for n in record.get("native_names", [])})
        return [(h, lang) for h, lang in said if h.spelling in names] or said

    def add(h: Half, lang: str, spelling: str, match: str, source: str, file: str) -> None:
        file = commons_title(file)
        tag = title_language(file)
        if tag and tag not in {w for w, name in h.wikis if name == lang}:
            notes.append(f"{h.code} {h.field} half {h.half}: {file} is stated as {lang}, its title names "
                         f"{tag!r} ({source})")
        rows.append({"code": h.code, "field": h.field, "half": str(h.half), "spelling": spelling, "language": lang,
                     "source": source, "file": file, "match": match, "tie": "tied"})

    for record in records:
        fields = []
        for c in record.get("codes", []):
            if c.get("role") == "region":
                fields.append((c["code"], "placeOri"))
            elif c.get("role") == "capital" and not c.get("end") and c.get("rank") != "deprecated":
                fields.append((c["code"], "capitalOri"))
        for key in dict.fromkeys(fields):
            mine = by_card.get(key)
            if not mine:
                continue
            where = f"{key[0]} {key[1]} ({record.get('item', '?')})"
            for a in record.get("audio", []):
                if not ((a.get("lang") or "").strip("?| ") or (a.get("lang_label") or "").strip("?| ")):
                    notes.append(f"{where}: {a['file']} has no language on its statement, not counted as a tie")
                    continue
                for h, lang in said_by(record, a, mine, key[1]):
                    add(h, lang, h.spelling, "exact", "wikidata-P443-item", a["file"])
            for name in record.get("native_names", []):
                for file in (name.get("qualifiers") or {}).get("P443") or []:
                    for h in mine:
                        lang = language(h, {"lang": name.get("lang", "")})
                        if not lang:
                            continue
                        form = next(((s, m) for s, m in _forms(h) if s == nfc(name.get("value", ""))), None)
                        if form is None:
                            notes.append(f"{where}: {file} says {name.get('value', '')!r}, the half is "
                                         f"{h.spelling!r} (wikidata-P443-{name.get('prop', '')})")
                            continue
                        add(h, lang, form[0], form[1], f"wikidata-P443-{name.get('prop', '')}", file)
            for lexeme in record.get("lexemes", []):
                for said in lexeme.get("forms", []):
                    written = {nfc(v) for v in (said.get("representations") or {}).values()}
                    for a in said.get("audio", []):
                        entry = {"lang": a.get("lang") or lexeme.get("language", ""),
                                 "lang_label": a.get("lang_label") or lexeme.get("language_label", "")}
                        for h in mine:
                            lang = language(h, entry)
                            if not lang:
                                continue
                            form = next(((s, m) for s, m in _forms(h) if s in written), None)
                            if form is None:
                                notes.append(f"{where}: {a['file']} says {sorted(written)}, the half is "
                                             f"{h.spelling!r} (wikidata-lexeme)")
                                continue
                            add(h, lang, form[0], form[1], "wikidata-lexeme", a["file"])
    return rows, notes


def _snak_value(snak: dict):
    return ((snak or {}).get("datavalue") or {}).get("value") if (snak or {}).get("snaktype") == "value" else None


def _entities(cache, ids: list[str], props: str) -> dict[str, dict]:
    """Wikidata's own record of each item, by `wbgetentities` in batches."""
    out: dict[str, dict] = {}
    for i in range(0, len(ids), BATCH):
        params = {"format": "json", "action": "wbgetentities", "ids": "|".join(ids[i:i + BATCH]), "props": props}
        if "labels" in props:
            params["languages"] = "en"
        out.update((cache.get(SITEMATRIX_API, params).get("entities") or {}))
    return out


def wikidata_records(codes: list[str], cache, report: Path | None = None) -> tuple[list[dict], list[str]]:
    """``(records, notes)``: records in the pronunciation mirror's shape for the cards ``codes``, read through
    Wikidata's API. A card's region item is the one the Wikidata report joined it to; its capitals are that item's
    P36 values that are not deprecated and carry no end time. Each record holds the item's P443 statements with the
    language their P407 names, and its P1705 and P1448 names with their P443 qualifiers; no lexeme."""
    from . import pronunciation

    report = Path(pronunciation.WIKIDATA_REPORT if report is None else report)
    joined = json.loads(report.read_text(encoding="utf-8")).get("records", []) if report.exists() else []
    regions = pronunciation.region_items(joined, codes)
    notes = [f"{code}: no item in {report.name}, so no tied recording is read" for code in codes if code not in regions]
    served: dict[str, list[dict]] = collections.defaultdict(list)       # item -> the codes it serves, and how
    for code, items in regions.items():
        for item in items:
            served[item].append({"code": code, "role": "region"})
    entities = _entities(cache, sorted(served), "claims")
    for code, items in regions.items():
        for item in items:
            for claim in ((entities.get(item) or {}).get("claims") or {}).get("P36", []):
                capital = (_snak_value(claim.get("mainsnak")) or {}).get("id")
                if capital and claim.get("rank") != "deprecated" and not (claim.get("qualifiers") or {}).get("P582"):
                    served[capital].append({"code": code, "role": "capital", "via": item})
    entities.update(_entities(cache, sorted(i for i in served if i not in entities), "claims"))
    stated = sorted({(_snak_value(q) or {}).get("id", "") for item in served
                     for claim in ((entities.get(item) or {}).get("claims") or {}).get("P443", [])
                     for q in (claim.get("qualifiers") or {}).get("P407", [])} - {""})
    languages = _entities(cache, stated, "labels|claims") if stated else {}

    def language(item: str) -> tuple[str, str]:
        entity = languages.get(item) or {}
        codes_ = [_snak_value(c.get("mainsnak")) for prop in ("P218", "P220")
                  for c in (entity.get("claims") or {}).get(prop, [])]
        return next((c for c in codes_ if c), ""), ((entity.get("labels") or {}).get("en") or {}).get("value", "")

    records = []
    for item in sorted(served):
        claims = (entities.get(item) or {}).get("claims") or {}
        audio_, names = [], []
        for claim in claims.get("P443", []):
            file = _snak_value(claim.get("mainsnak"))
            if not file or claim.get("rank") == "deprecated":
                continue
            said = [language((_snak_value(q) or {}).get("id", "")) for q in (claim.get("qualifiers") or {}).get("P407", [])]
            audio_.append({"file": file, "lang": " | ".join(c for c, _l in said if c),
                           "lang_label": " | ".join(l for _c, l in said if l), "statement": claim.get("id", "")})
        for prop in ("P1705", "P1448"):
            for claim in claims.get(prop, []):
                value = _snak_value(claim.get("mainsnak")) or {}
                files = [f for f in map(_snak_value, (claim.get("qualifiers") or {}).get("P443", [])) if f]
                if files and claim.get("rank") != "deprecated":
                    names.append({"value": value.get("text", ""), "lang": value.get("language", ""), "prop": prop,
                                  "qualifiers": {"P443": files}, "statement": claim.get("id", "")})
        records.append({"item": item, "codes": served[item], "audio": audio_, "native_names": names, "lexemes": []})
    return records, notes


def _mirror_records(items: Path) -> list[dict]:
    if not Path(items).exists():
        return []
    with Path(items).open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def write_base(path: Path, codes: frozenset[str], rows: list[dict[str, str]]) -> None:
    """``rows`` into the measurement's table, in place of the earlier rows of ``codes`` that came from the base
    sources alone or name no file; every other line stays byte for byte as it stands."""
    path = Path(path)
    head, kept, bom = "\t".join(MEASURE_COLUMNS), [], True
    if path.exists():
        data = path.read_bytes()
        bom = data.startswith(b"\xef\xbb\xbf")
        lines = data.decode("utf-8-sig").split("\n")
        head = lines[0]
        columns = tuple(h.strip() for h in head.rstrip("\r").split("\t"))
        if columns != MEASURE_COLUMNS:
            raise ValueError(f"{path}: its columns are {columns}, not {MEASURE_COLUMNS}")
        at = MEASURE_COLUMNS.index("source")
        for line in lines[1:]:
            if not line.strip("\r"):
                continue
            cells = line.rstrip("\r").split("\t")
            sources = set(filter(None, cells[at].split("+"))) if len(cells) > at else set()
            if cells[0] in codes and sources <= BASE_SOURCES:
                continue
            kept.append(line)
    new = ["\t".join(" ".join(str(r.get(c, "")).split()) for c in MEASURE_COLUMNS) for r in rows]
    path.parent.mkdir(parents=True, exist_ok=True)
    safewrite.write_text(path, "\n".join([head] + kept + new) + "\n", encoding="utf-8-sig" if bom else "utf-8",
                         newline="")


def measure_base(codes: frozenset[str], offline: bool = False, out_dir: Path = MEASUREMENT_DIR,
                 max_age: int = LISTING_MAX_AGE_DAYS, log=print, cache=None, items: Path | None = None,
                 listings: Path = LISTINGS_DIR, today=None, halves: list[Half] | None = None,
                 report: Path | None = None) -> collections.Counter:
    """The base sources for the cards ``codes`` -> ``out_dir/`` :data:`CANDIDATES`, every other card's rows left
    as they stand. Every file-facts answer is cached in :data:`BASE_CACHE`, every listing kept in ``listings`` with
    its day; offline, an uncached request raises and a listing is read at whatever age it has."""
    import datetime

    from . import audio_eng

    today = today or datetime.date.today()
    cache = cache or audio_eng.Cache(path=BASE_CACHE, offline=offline, http=Http(), log=log)
    halves = [h for h in (native_halves() if halves is None else halves) if h.code in codes]
    tally: collections.Counter = collections.Counter()
    listed: dict[str, list[str]] = {}
    for wiki in sorted({w for h in halves for w, _lang in h.wikis}):
        prefixes = prefixes_for(wiki)
        if not prefixes:
            log(f"Lingua Libre: no prefix known for the language of the {wiki} edition; none listed")
            tally["languages with no Lingua Libre prefix known"] += 1
        for prefix in prefixes:
            titles, day = listing(prefix, cache, listings, max_age, offline, today, log)
            if titles is None:
                log(f"Lingua Libre {prefix!r}: no listing on disk, and offline; not joined")
                tally["Lingua Libre listings missing, offline"] += 1
                continue
            age = (today - datetime.date.fromisoformat(day)).days
            log(f"Lingua Libre {prefix!r}: {len(titles)} titles, listed {day}, {age} days old")
            listed[prefix] = titles
    records = _mirror_records(audio_eng.ITEMS if items is None else items)
    held = {c["code"] for r in records for c in r.get("codes", []) if c.get("role") == "region"}
    missing = sorted(codes - held)
    unread: list[str] = []
    if missing:
        log(f"not in the Wikidata pronunciation mirror: {' '.join(missing)}; their items' own statements are asked "
            "of Wikidata's API, and their lexemes are read only where the mirror holds the item for another card")
        tally["cards not in the Wikidata pronunciation mirror, asked of Wikidata's API"] = len(missing)
        asked, unread = wikidata_records(missing, cache, report)
        lexemes = {r["item"]: r.get("lexemes") or [] for r in records}
        for record in asked:
            record["lexemes"] = lexemes.get(record["item"], [])
        tally["items whose lexemes the mirror lent"] = sum(1 for record in asked if record["lexemes"])
        records = records + asked
    tied, notes = wikidata_candidates(halves, records)
    notes = unread + notes
    for note in notes:
        log("Wikidata: " + note)
    tally["Wikidata statements listed for a reader"] = len(notes)
    probes = title_candidates(halves)
    tally["probe titles asked"] = len({r["file"] for r in probes})
    romanised = stored_jyutping(halves, log=log)
    yue, day = listing(YUE_PREFIX, cache, listings, max_age, offline, today, log) if romanised else ([], "")
    if yue is None:
        log(f"Commons {YUE_PREFIX!r}: no listing on disk, and offline; not joined")
        tally["`Yue-` listings missing, offline"] += 1
    elif romanised:
        log(f"Commons {YUE_PREFIX!r}: {len(yue)} titles, listed {day}; {len(romanised)} capitals with a stored Jyutping")
    rows = lingua_libre_candidates(halves, listed) + probes + tied + jyutping_candidates(halves, yue or [], romanised)
    infos = audio_eng.videoinfo(cache, sorted({r["file"] for r in rows}), log=lambda *a: None)
    merged: dict[tuple, dict] = {}
    for r in rows:
        info = infos.get(r["file"]) or {"missing": True}
        kind = r["source"].split("-")[0]
        if info.get("missing", True):
            if r["source"] != TITLE_SOURCE:
                tally[f"{kind}: missing on Commons, dropped"] += 1
                log(f"{r['code']} {r['field']} half {r['half']}: {r['file']} is missing on Commons ({r['source']})")
            continue
        author = " ".join(info.get("author", "").split())
        if "_speaker" in r and not audio_eng.speaker_ok(r["_speaker"], author):
            tally["lingua-libre: the title's speaker is not the file's, dropped"] += 1
            continue
        if not described_as_said(r, info.get("description", "")):
            log(f"{r['code']} {r['field']} half {r['half']}: {r['file']} is not described as {r['_yale']}; dropped")
            tally["commons-title-jyutping: not described as the name, dropped"] += 1
            continue
        key = (r["code"], r["field"], int(r["half"]), r["match"], r["file"])
        if key in merged:
            merged[key]["_sources"].add(r["source"])
            if r["tie"] == "tied":
                merged[key]["tie"] = "tied"
            continue
        merged[key] = {**r, "_sources": {r["source"]}, "licence": info.get("licence", ""), "author": author,
                       "duration": "" if info.get("duration") is None else str(info["duration"]),
                       "mp3_transcode": "yes" if info.get("mp3") else "no"}
    out = []
    for key in sorted(merged):
        r = merged[key]
        r["source"] = "+".join(sorted(r["_sources"]))
        out.append(r)
        for source in r["_sources"]:
            tally[f"rows from {source}"] += 1
    found = {(r["code"], r["field"], int(r["half"])) for r in out}
    for h in halves:
        if (h.code, h.field, h.half) not in found:
            out.append({"code": h.code, "field": h.field, "half": str(h.half), "spelling": h.spelling,
                        "language": " / ".join(h.languages)})
    out.sort(key=lambda r: (r["code"], r["field"], int(r["half"]), r.get("match", ""), r.get("file", "")))
    write_base(Path(out_dir) / CANDIDATES, codes, out)
    tally.update({"cards": len({h.code for h in halves}), "halves": len(halves), "halves with a candidate": len(found),
                  "candidate rows": len(merged), **{f"requests: {k}": v for k, v in cache.hits.items()}})
    return tally


# --- the command ------------------------------------------------------------------------------


def _copy_measurement(source: Path) -> None:
    """The measurement's tables into data/audio/measurement/, so a later --select needs no scratch folder."""
    MEASUREMENT_DIR.mkdir(parents=True, exist_ok=True)
    for name in (CANDIDATES, UNPROVEN, "anomalies.tsv", "summary.json"):
        if (source / name).exists() and source.resolve() != MEASUREMENT_DIR.resolve():
            shutil.copyfile(source / name, MEASUREMENT_DIR / name)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.audio", description=__doc__.split("\n\n")[0],
                                     fromfile_prefix_chars="@")
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--select", action="store_true", help="the measurement -> assets/notes/audio.tsv")
    what.add_argument("--fetch", action="store_true", help="each chosen file's MP3 transcode -> data/audio/")
    what.add_argument("--status", action="store_true")
    what.add_argument("--measure-more", action="store_true",
                      help=f"the sources ruled 2026-11-08 -> {MEASUREMENT_DIR / MORE_CANDIDATES} and {UNTAGGED}")
    what.add_argument("--measure-enwiktionary", action="store_true",
                      help=f"English Wiktionary's audio -> {ENWIKT_CANDIDATES} in the --candidates folder: for the "
                           "cards named, every half; for the whole deck, the halves --table has no row for and "
                           "those the measurement already holds")
    what.add_argument("--measure-base", action="store_true",
                      help="for the cards named: Lingua Libre by listing, the Commons title probe and the recordings "
                           f"Wikidata ties to the card's item -> {CANDIDATES} in the --candidates folder")
    parser.add_argument("codes", nargs="*", metavar="CODE",
                        help="narrow the run to these cards, each a live card's own code; `@FILE` reads them from a "
                             "file, one a line. With none the run is the whole deck's (--measure-base needs them)")
    parser.add_argument("--max-age", type=int, default=LISTING_MAX_AGE_DAYS, metavar="DAYS",
                        help="--measure-base: list a Lingua Libre prefix again where the listing on disk is older "
                             f"(default {LISTING_MAX_AGE_DAYS})")
    parser.add_argument("--offline", action="store_true",
                        help="the measurements: answer only from the cache")
    parser.add_argument("--apply", action="store_true", help="write; without it a dry run prints counts")
    parser.add_argument("--candidates", type=datasets.resolve, default=MEASUREMENT_DIR,
                        help=f"the folder holding {CANDIDATES} and {UNPROVEN} (default {MEASUREMENT_DIR})")
    parser.add_argument("--table", type=datasets.resolve, default=TABLE)
    parser.add_argument("--dir", type=datasets.resolve, default=AUDIO_DIR)
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")

    codes = narrowed(args.codes)
    if args.measure_base:
        if codes is None:
            parser.error("--measure-base needs the codes of the cards to measure")
        tally = measure_base(codes, offline=args.offline, out_dir=args.candidates, max_age=args.max_age)
        print("measure-base: " + ", ".join(f"{v} {k}" for k, v in sorted(tally.items())))
        return 0
    if args.measure_more:
        tally = measure_more(offline=args.offline, codes=codes)
        print("measure-more: " + ", ".join(f"{v} {k}" for k, v in sorted(tally.items())))
        return 0
    if args.measure_enwiktionary:
        tally = measure_enwiktionary(offline=args.offline, out_dir=args.candidates, table=args.table, codes=codes)
        print("measure-enwiktionary: " + ", ".join(f"{v} {k}" for k, v in sorted(tally.items())))
        return 0
    if args.select:
        halves = native_halves()
        today = Today(halves, recoded_codes())
        found = read_candidates(args.candidates, today)
        chosen, refused, counted = choose(found, {(h.code, h.field, h.half): h.spelling for h in halves},
                                          half_languages(halves))
        existing = load(args.table)
        rows, tally = merge(existing, chosen, counted, codes)
        print(f"{len(found)} candidate recordings; refused: "
              + (", ".join(f"{v} {k}" for k, v in sorted(refused.items())) or "none"))
        print("measurement rows: " + (", ".join(f"{v} {k}" for k, v in sorted(today.tally.items())) or "all as keyed"))
        print("table: " + ", ".join(f"{v} {k}" for k, v in sorted(tally.items())))
        for line in summary(rows):
            print(line)
        if codes is not None:
            print(f"narrowed to {len(codes)} cards; their rows that would change:")
            for key in sorted(set(existing) | set(rows)):
                if key[0] in codes and existing.get(key) != rows.get(key):
                    print(f"  {key[0]} {key[1]} half {key[2]}: {(existing.get(key) or {}).get('file', 'no row')} -> "
                          f"{(rows.get(key) or {}).get('file', 'no row')}")
        if args.apply:
            write(args.table, rows)
            if args.candidates.resolve() != MEASUREMENT_DIR.resolve():
                # Only a whole-deck selection into the table the build reads makes its measurement the one on
                # record; a trial table or a narrowed run leaves the measurement on record alone.
                if args.table.resolve() == TABLE.resolve() and codes is None:
                    _copy_measurement(args.candidates)
                else:
                    print(f"{args.candidates} is not copied into {MEASUREMENT_DIR}: "
                          + ("a narrowed run" if codes is not None else f"the table written is not {TABLE}"))
            print(f"wrote {args.table}")
        return 0

    rows = of_cards(load(args.table), codes)
    if args.fetch:
        tally = fetch(rows, args.dir, apply=args.apply)
        print("fetch: " + ", ".join(f"{v} {k}" for k, v in sorted(tally.items())))
        return 1 if any(k.startswith("failed") for k in tally) else 0

    want = wanted(rows)
    sources = load_sources(args.dir)
    present = [n for n in want if (args.dir / n).exists() and sources.get(n, {}).get("commons_file") == want[n]["file"]]
    size = sum((args.dir / n).stat().st_size for n in present)
    print(f"{len(want)} recordings chosen, {len(present)} fetched ({size / 1e6:.1f} MB)")
    for line in summary(rows):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
