"""English pronunciation recordings of `placeEng` and `capitalEng`: the measurement, the choice and the two fields.

Ruled 2026-11-07 by Jens Nordmark (@nordmarj): English audio for every card's English place name and its
capital's English name, in fields 48 and 49 (`placeEngAudio`, `capitalEngAudio`), beside the English name
wherever a card prints it, fronts included since 2026-11-08; order ``uk-first``; a less-type-word match
leaving a bare common word refused; English type
words as prefixes too (`County Clare`); a tied recording matched ignoring case; same-spelling homographs counted, a
person's row overriding; an `accent` column; and **where the card's native half already says the English name in
English, the English field left empty** (:func:`native_plays`, decided in the selection). The measurement writes
``reports/audio_eng/`` and its API cache ``data/audio_eng/``; ``--select --apply`` writes ``assets/notes/audio_eng.tsv``.

    uv run python -m src.audio_eng --measure [--offline]        # sources -> reports/audio_eng/ (candidates, proposal)
    uv run python -m src.audio_eng --select [--apply]           # the chosen order's rows -> assets/notes/audio_eng.tsv
    uv run python -m src.audio_eng --fetch [--apply] [--table T] [--dir D] [--limit N]
                                                                # each chosen file's MP3 -> data/audio/<code>-pe<n>.mp3

It mirrors `src/audio.py`, the native names' recordings, with the English name in the place of the native one:

- **What a recording must say.** Each half of the English name as the card shows it, its trailing qualifier dropped
  (`La Rioja (Argentina)` says `La Rioja`), a split capital one half per city; for a place name also the name less an
  English type word the card keeps (`Kagoshima Prefecture` -> `Kagoshima`, :data:`TYPE_TERMS`), never for a capital.
  **Exact spelling, case and all** - the recording's key is its spelling, the accepted exception to keying on codes.
- **Sources** (every one joined on an id or on the exact spelling, every API answer cached):
  ``lingua-libre`` every `LL-Q1860 (eng)-<speaker>-<word>.wav` on Commons, listed whole (the listing of 2026-11-01 is
  reused from ``data/audio_search/``), the speaker checked against the file's author; ``commons-title`` every Commons
  file named `En-<word>.<ext>` or `En-<variety>-<word>.<ext>`, listed whole; ``wikidata-P443-item`` English P443
  statements on the card's region item or current capital item (``data/wikidata/pronunciation/items.jsonl``, joined
  on the code); ``wikidata-lexeme`` English lexeme forms whose sense names the item; ``enwiki-lead`` the audio the
  item's own English Wikipedia article plays in its lead (the mirror, joined through the item's sitelink);
  ``wiktionary-enwiktionary`` the files English Wiktionary's entry of the exact title uses (``prop=images``); and,
  ruled 2026-11-07 by Jens Nordmark (@nordmarj), Lingua Libre's US and British variety files
  (`LL-Q7976 ...`, `LL-Q7979 ...`), the `EN-AU ...` / `EN-US ...` titles, and ``voa-guide`` the VOA Pronunciation
  Guide's own MP3s (public domain, fetched directly, cited by the entry's detail page); and (2026-11-08)
  ``commons-title-category`` the files of :data:`NAMES_CATEGORIES` no other listing holds, titled `<word> English
  pronunciation` or, the category naming the language, `<word> pronunciation`. Wikidata, the lexeme and the
  article are ``tied`` to the card's item; a title and a listing are spelling-only.
- **Diacritics** (ruled 2026-11-07): a recording whose spelling differs from the half only by diacritics counts, matched
  ``diacritics-folded`` (``less-type-word-diacritics-folded``), ranked below both exact forms (:data:`MATCH_RANK`), and
  only where the card's spelling carries a diacritic; a typographic apostrophe is the straight one. A first letter in
  lower case is no match.
- **Refused**: a file missing on Commons, over :data:`audio.MAX_SECONDS`, without an MP3 transcode (an original that is
  itself an MP3 needs none), or a Lingua Libre file whose title's speaker is not its author. **The licence never
  decides.**
- **The order**: :data:`ORDERS` holds two. ``uk-first`` (ruled 2026-11-07 by Jens Nordmark (@nordmarj), after the
  English IPA ruling of 2026-10-20: the UK line, the US line only where no UK one exists) - exact before
  less-type-word, then UK, US, another national variety, unspecified (Lingua Libre and a bare `En-` title name
  none), then tied, then the
  source rank and the filename; and ``as-native`` - `src/audio.py`'s order unchanged, the variety only before the
  filename.

**The wiring**: fields 48 and 49, `placeEngAudio` and `capitalEngAudio`, appended after `capitalAudio`; basenames
`<code>-pe<n>.mp3` and `<code>-ce<n>.mp3` (:func:`basename`); beside `placeEng` / `capitalEng` wherever a card
prints the name, fronts included since 2026-11-08.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import re
import shutil
import sys
from dataclasses import dataclass, field as dc_field
from pathlib import Path

from . import audio, pace, safewrite
from . import datasets

NOTES = datasets.resolve("assets/notes/regions.tsv")
ENTITIES = datasets.resolve("assets/notes/entities.tsv")
NATIVE_TABLE = audio.TABLE
TYPES = datasets.resolve("assets/notes/types.tsv")
ITEMS = datasets.path("wikidata/pronunciation/items.jsonl")
WIKI_INDEX = datasets.path("wikipedia/index.tsv")
WIKI_FOLLOWUPS = datasets.path("wikipedia/followup_index.tsv")
WIKI_DIR = datasets.path("wikipedia")

REPORT_DIR = Path("reports/audio_eng")
CACHE_DIR = datasets.path("audio_eng")
CACHE_FILE = CACHE_DIR / "cache.jsonl"
OLD_CACHE = datasets.path("audio_search/cache.jsonl")          # the 2026-11-01 native measurement's answers, read-only
TABLE = datasets.resolve("assets/notes/audio_eng.tsv")                 # the choice; written by --select --apply
RULED = "2026-11-07"                                        # ruled by Jens Nordmark (@nordmarj); empty refuses --apply

FIELDS = {"placeEng": "placeEngAudio", "capitalEng": "capitalEngAudio"}
ROLES = {"placeEngAudio": "pe", "capitalEngAudio": "ce"}
BASENAME_RE = re.compile(r"^(?P<stem>.+)-(?P<role>pe|ce)(?P<ordinal>[1-9])\.mp3$")
COLUMNS = audio.COLUMNS[:-1] + ("accent", "#why")

COMMONS_API = audio.API
WIKTIONARY_API = "https://en.wiktionary.org/w/api.php"
APIS = (COMMONS_API, WIKTIONARY_API)
LL_PREFIX = "LL-Q1860 (eng)-"
EN_PREFIX = "En-"
# Lingua Libre's English recorded under a variety item (US English Q7976, British English Q7979) and the `EN-AU ...`
# series: titles `LL-Q1860 (eng)-` and `En-` do not reach (measured and ruled 2026-11-07 by Jens Nordmark (@nordmarj)).
LL_VARIETY_PREFIXES = ("LL-Q7976", "LL-Q7979")
EN_CAPS_PREFIX = "EN-"
# Commons categories that name their files' language and kind, listed whole (added 2026-11-08): a title there that
# says only `<word> pronunciation` is English because the category says so (`Crimea pronunciation.mp3`), and its
# variety is read off the file page's description where it states one (`... speaker of Canadian English`).
NAMES_CATEGORIES = ("English pronunciation of names of countries", "English pronunciation of names of subnational "
                    "entities", "English pronunciation of names of cities", "English pronunciation of names of islands")
CATEGORY_SOURCE = "commons-title-category"
AUDIO_EXT = ("ogg", "oga", "wav", "mp3", "flac", "opus", "webm", "m4a")
_EXT = "|".join(AUDIO_EXT)

# The VOA Pronunciation Guide (ruled 2026-11-07 by Jens Nordmark (@nordmarj)): US-government work in the public domain
# ("All text, audio and video material produced exclusively by the Voice of America is in the public domain",
# https://www.voanews.com/p/5338.html); robots.txt bars only /admin and /classes. Its entries are paged from
# browse-all.php and cached in VOA_DIR; a recording is the entry's own MP3, fetched directly, cited by its detail page.
VOA_BASE = "https://pronounce.voanews.com/"
VOA_DIR = CACHE_DIR / "voa"
VOA_SOURCE = "voa-guide"
VOA_LICENCE = "Public domain (VOA)"
VOA_AUTHOR = "Voice of America"
VOA_TABS = ("ad", "ej", "kn", "os", "tz")
VOA_SOUND = re.compile(r"^https://pronounce\.voanews\.com/sounds/(?P<id>\d+)\.mp3$")

# How a recording's spelling meets the card's half: exactly; less an English type word; or only by diacritics (ruled
# 2026-11-07 by Jens Nordmark (@nordmarj): `Bogota` for Bogotá counts, below the exact forms, and only where the card's
# spelling carries a diacritic). A first letter in lower case (`salt` for Salt) is no match: a person's row only.
MATCH_RANK = {"exact": 0, "less-type-word": 1, "diacritics-folded": 2, "less-type-word-diacritics-folded": 3}
FOLDED = {"exact": "diacritics-folded", "less-type-word": "less-type-word-diacritics-folded"}
APOSTROPHES = str.maketrans({"’": "'", "‘": "'"})        # `Xi’an` is `Xi'an`: typography, not spelling
_LETTERS = str.maketrans({"ı": "i", "İ": "I", "ł": "l", "Ł": "L", "ø": "o", "Ø": "O", "đ": "d", "Đ": "D", "ħ": "h",
                          "Ħ": "H"})


def same_spelling(text: str) -> str:
    """A spelling as compared: NFC, typographic apostrophes straightened."""
    return audio.nfc(text).translate(APOSTROPHES)


def fold_diacritics(text: str) -> str:
    """The spelling less its diacritics, case kept: `Diyarbakır` -> `Diyarbakir`, `Kōchi` -> `Kochi`."""
    import unicodedata

    decomposed = unicodedata.normalize("NFKD", same_spelling(text).translate(_LETTERS))
    return unicodedata.normalize("NFC", "".join(ch for ch in decomposed if not unicodedata.combining(ch)))

# A title's variety token, as Wiktionary-style names write it, to a label. Anything else after `En-` is part of the
# word, and the variety unspecified.
VARIETIES = {"uk": "UK", "gb": "UK", "us": "US", "au": "AU", "ca": "CA", "nz": "NZ", "ie": "IE", "in": "IN",
             "za": "ZA", "sg": "SG", "ph": "PH", "ng": "NG", "jm": "JM", "ke": "KE", "sc": "SCO", "scot": "SCO",
             "wls": "WLS", "nyc": "US"}
WD_VARIETIES = {"Q7976": "US", "Q7979": "UK", "Q44676": "AU", "Q44679": "CA", "Q44687": "NZ"}
LANG_VARIETIES = {"en-us": "US", "en-gb": "UK", "en-au": "AU", "en-ca": "CA", "en-nz": "NZ", "en-ie": "IE",
                  "en-in": "IN"}
UNSPECIFIED = "unspecified"
ACCENT_RANK = {"UK": 0, "US": 1, UNSPECIFIED: 3}           # any other national variety is 2

# English type words a place name may keep: `types.tsv`'s `english` terms, title-cased, less the words that are part
# of a name rather than its type (`Mexico City` is not `Mexico`, `Cook Islands` not `Cook`).
NOT_A_TYPE = {"city", "town", "village", "capital", "island", "islands", "atoll", "islet", "territory", "country",
              "state", "republic", "kingdom", "dependency", "area", "land", "zone", "claim", "antarctic claim",
              "sovereign state", "unclaimed territory", "special administrative region", "capital city",
              "capital territory", "administrative subdivision", "constituent country", "reef", "island group",
              "national park", "metropolis", "free state", "entity"}
EXTRA_TYPE_TERMS = ("State",)                               # `Kebbi State`: the word, where `state` is a status above

SOURCE_RANK = (("lingua-libre", 0), ("wikidata-", 1), ("enwiki-lead", 1), ("wiktionary-", 2), ("commons-title", 3),
               (VOA_SOURCE, 4))
ORDERS = {
    "uk-first": ("exact before less-type-word", "UK, then US, then another national variety, then unspecified",
                 "tied before spelling-only", "Lingua Libre, then Wikidata or the item's article, then a Wiktionary "
                 "entry, then a Commons title, then the VOA guide", "then the filename"),
    "as-native": audio.ORDER[:3] + ("then UK, US, another variety, unspecified", "then the filename"),
}
RECOMMENDED_ORDER = "uk-first"


# --- what a card says ----------------------------------------------------------------------------


QUALIFIER = re.compile(r"\s+\((?P<q>[^()]*)\)$")


def spoken_halves(value: str) -> list[str]:
    """Each half of an English cell as said: split on ` / `, a trailing qualifier dropped, `-` none."""
    out = []
    for part in re.split(r"\s+/\s+", value or ""):
        part = audio.nfc(part.strip())
        if not part or part == audio.NONE:
            continue
        out.append(QUALIFIER.sub("", part).strip())
    return [p for p in out if p]


def type_terms(path: Path = TYPES) -> tuple[str, ...]:
    """The English type words a place name may carry, longest first, title-cased."""
    terms = set(EXTRA_TYPE_TERMS)
    if Path(path).exists():
        for row in audio._read_tsv(Path(path)):
            word = row.get("english", "").strip()
            if word and word.lower() not in NOT_A_TYPE and not word.startswith("#"):
                terms.add(" ".join(w if w.isupper() else w[:1].upper() + w[1:] for w in word.split()))
    return tuple(sorted(terms, key=lambda t: (-len(t), t)))


def less_type_word(half: str, terms: tuple[str, ...]) -> str:
    """The half less a trailing type word (`X Prefecture`) or a leading `<Type> of ` (`Province of X`); empty
    where it carries none."""
    for term in terms:
        if half.endswith(" " + term) and len(half) > len(term) + 1:
            return half[: -len(term) - 1].strip()
        lead = term + " of "
        if half.startswith(lead) and len(half) > len(lead):
            rest = half[len(lead):].strip()
            return rest[4:] if rest.startswith("the ") else rest
        if half.startswith(term + " ") and len(half) > len(term) + 1 and half[len(term) + 1:][:1].isupper():
            return half[len(term) + 1:].strip()                    # `County Clare`
    return ""


@dataclass(frozen=True)
class Key:
    code: str
    field: str
    half: int
    spelling: str
    match: str


def card_keys(cards: dict[str, dict[str, str]], terms: tuple[str, ...]) -> dict[str, list[Key]]:
    """spelling -> every (code, field, half, match) it is a key for."""
    out: dict[str, list[Key]] = collections.defaultdict(list)
    for code, row in sorted(cards.items()):
        for fld in FIELDS:
            for n, half in enumerate(spoken_halves(row.get(fld, "")), start=1):
                out[half].append(Key(code, fld, n, half, "exact"))
                if fld == "placeEng":
                    short = less_type_word(half, terms)
                    if short and short != half:
                        out[short].append(Key(code, fld, n, short, "less-type-word"))
    return dict(out)


def folded_keys(keys: dict[str, list[Key]]) -> dict[str, list[Key]]:
    """The spelling less its diacritics -> the keys it stands for, matched `diacritics-folded` (or
    `less-type-word-diacritics-folded`); only spellings that carry a diacritic (ruled 2026-11-07)."""
    out: dict[str, list[Key]] = collections.defaultdict(list)
    for spelling, ks in keys.items():
        bare = fold_diacritics(spelling)
        if bare != same_spelling(spelling):
            out[bare].extend(Key(k.code, k.field, k.half, k.spelling, FOLDED[k.match]) for k in ks)
    return dict(out)


def lookup(word: str, exact: dict[str, list[Key]], folded: dict[str, list[Key]]) -> list[Key]:
    """The keys a recording's spelling meets: exactly (typographic apostrophes aside), else by diacritics alone."""
    hits = list(exact.get(same_spelling(word), ()))
    seen = {(k.code, k.field, k.half, k.match.removesuffix("-diacritics-folded")) for k in hits}
    for k in folded.get(fold_diacritics(word), ()):
        base = "exact" if k.match == "diacritics-folded" else "less-type-word"
        if (k.code, k.field, k.half, base) not in seen and same_spelling(word) != same_spelling(k.spelling):
            hits.append(k)
    return hits


def load_cards(notes: Path = NOTES, entities: Path = ENTITIES) -> dict[str, dict[str, str]]:
    """code -> its `placeEng` and `capitalEng`, for every live card in `regions.tsv`."""
    rows = audio._read_tsv(Path(notes))
    live = None
    if Path(entities).exists():
        live = {r["code"] for r in audio._read_tsv(Path(entities)) if r.get("status") == "live"}
    return {r["code"]: {f: r.get(f, "") for f in FIELDS} for r in rows
            if r.get("code") and (live is None or r["code"] in live)}


# --- what a title says ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Said:
    word: str
    accent: str
    speaker: str = ""


EN_TITLE = re.compile(rf"^En(?:-| - )(?P<rest>.+)\.(?:{_EXT})$", re.I)
# `Mexico en.ogg`, `Italy en gb.ogg`: an older naming, reached only through a tie (it is not under `En-`).
EN_SUFFIX_TITLE = re.compile(rf"^(?P<rest>.+) en(?: (?P<v>gb|us|au|ca|nz))?\.(?:{_EXT})$", re.I)
TAKE = re.compile(r"-?[1-9]$")                                # `En-us-Pakistan-2.ogg`: a second take
LL_TITLE = re.compile(rf"^LL-Q1860 \(eng\)-(?P<rest>.+)\.(?:{_EXT})$", re.I)
# `LL-Q7976 (mis)-GaoKyle-Rye Lake.wav`, `LL-Q7979-Soundguys-Sidcup.wav`: US and British English, the variety's item
# in the title.
LL_VARIETY_TITLE = re.compile(rf"^LL-Q(?P<q>7976|7979)(?: \([a-z]{{3}}\))?-(?P<rest>.+)\.(?:{_EXT})$", re.I)
LL_VARIETY = {"7976": "US", "7979": "UK"}
LL_TAKE = re.compile(r"[^\d\s][1-9]$")
# `EN-AU ck1 Bracken Ridge.ogg`, `EN-US-Boston.ogg`: the variety in capitals, a recordist's tag optional.
EN_CAPS_TITLE = re.compile(rf"^EN-(?P<v>AU|US|UK|GB|CA|NZ)(?: [a-z]+\d)?[- ](?P<word>.+)\.(?:{_EXT})$")
# `Ürümqi English pronunciation.mp3`: the word, then the language, in the title itself (added 2026-11-08).
ENGLISH_PRONUNCIATION_TITLE = re.compile(rf"^(?P<word>.+?) English pronunciation\.(?:{_EXT})$")
# `Crimea pronunciation.mp3`: no language in the title, so read only off a category that names it English
# (:data:`NAMES_CATEGORIES`, :func:`parse_category_title`), never off any other listing.
PRONUNCIATION_TITLE = re.compile(rf"^(?P<word>.+?) pronunciation\.(?:{_EXT})$")


def parse_title(title: str) -> list[Said]:
    """What an English pronunciation file's title says it says; empty for any other title. A Lingua Libre title
    gives every split of `<speaker>-<word>`, the speaker to be checked against the file's author."""
    title = audio.nfc(title.removeprefix("File:").replace("_", " "))
    m = LL_TITLE.match(title) or LL_VARIETY_TITLE.match(title)
    if m:
        rest = m["rest"]
        accent = LL_VARIETY.get(m.groupdict().get("q") or "", UNSPECIFIED)
        out = []
        for i, ch in enumerate(rest):
            if ch == "-" and 0 < i < len(rest) - 1:
                word, speaker = rest[i + 1:], rest[:i]
                out.append(Said(word, accent, speaker))
                if LL_TAKE.search(word):                     # `Acre1`: a second take of `Acre`
                    out.append(Said(word[:-1], accent, speaker))
        return out
    m = EN_CAPS_TITLE.match(title)
    if m:
        return [Said(m["word"], VARIETIES[m["v"].lower()])]
    m = EN_TITLE.match(title)
    if m:
        rest = m["rest"]
        token, _, word = rest.partition("-")
        accent = UNSPECIFIED
        if word and token.lower() in VARIETIES:
            rest, accent = word, VARIETIES[token.lower()]
        voa = VOA.match(rest)
        if voa:                              # the Voice of America series: US English, public domain
            return [Said(voa["word"], "US")]
        word = DESCRIBED.sub("", rest)
        out = [Said(word, accent)]
        if TAKE.search(word) and TAKE.sub("", word):
            out.append(Said(TAKE.sub("", word), accent))
        return out
    m = EN_SUFFIX_TITLE.match(title)
    if m:
        return [Said(m["rest"], VARIETIES.get((m["v"] or "").lower(), UNSPECIFIED))]
    m = ENGLISH_PRONUNCIATION_TITLE.match(title)
    if m:
        return [Said(m["word"], UNSPECIFIED)]
    return []


def parse_category_title(title: str) -> list[Said]:
    """What a title listed in one of :data:`NAMES_CATEGORIES` says: :func:`parse_title`'s reading, else
    `<word> pronunciation.<ext>` - the category, not the title, names the language."""
    said = parse_title(title)
    if said:
        return said
    m = PRONUNCIATION_TITLE.match(audio.nfc(title.removeprefix("File:").replace("_", " ")))
    return [Said(m["word"], UNSPECIFIED)] if m else []


# The variety a file page's description states: `... by a native male speaker of Canadian English`.
DESCRIBED_VARIETY = re.compile(r"\bspeaker of (?P<v>Canadian|American|U\.S\.|British|Australian|New Zealand|Irish|"
                               r"Indian|South African|Scottish) English\b")
DESCRIBED_VARIETIES = {"Canadian": "CA", "American": "US", "U.S.": "US", "British": "UK", "Australian": "AU",
                       "New Zealand": "NZ", "Irish": "IE", "Indian": "IN", "South African": "ZA", "Scottish": "SCO"}


def described_accent(description: str) -> str:
    m = DESCRIBED_VARIETY.search(description or "")
    return DESCRIBED_VARIETIES[m["v"]] if m else UNSPECIFIED


# Titles that say the word and then what they are: `En-Angola-pronunciation.ogg`, and the Voice of America's
# `En-us-Nagoya from Japan pronunciation (Voice of America).ogg`.
DESCRIBED = re.compile(r"[- ]pronunciation$", re.I)
VOA = re.compile(r"^(?P<word>.+?) from .+ pronunciation \(Voice of America\)$")


def speaker_ok(speaker: str, author: str) -> bool:
    """A Lingua Libre title's speaker part is the file's speaker: its Artist reads `Speaker: X Recorder: Y`, and the
    title names `X`, `Y` or `X (Y)`."""
    if not speaker:
        return True
    a = " ".join(author.split())
    s = " ".join(speaker.split()).casefold()
    m = re.match(r"^Speaker:\s*(?P<x>.*?)(?:\s+Recorder:\s*(?P<y>.*))?$", a)
    if not m:
        return s == a.casefold()
    x, y = (m["x"] or "").casefold(), (m["y"] or "").casefold()
    return s in {x, y, f"{x} ({y})"}


# --- the API, cached -----------------------------------------------------------------------------


def cache_key(api: str, params: dict) -> str:
    """The 2026-11-01 measurement's key, so its answers are read through unchanged."""
    return hashlib.sha1(json.dumps([api, params], sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


class EngHttp(audio.Http):
    """`audio.Http`, with English Wiktionary's api.php used under the same etiquette as Commons' (ruled
    2026-11-01): a descriptive User-Agent, one request at a time, `maxlag`, backing off when asked."""

    def allowed(self, url: str) -> bool:
        if url in APIS:
            return True
        return super().allowed(url)

    def get(self, url: str, params=None):
        if url not in APIS or url == COMMONS_API:
            return super().get(url, params)
        from . import commons

        for attempt in range(8):
            self._count()
            response = commons._get(self.http, url, params=params, sleep=self.sleep)
            self.sleep(audio.PAUSE_SECONDS)
            if (response.json().get("error") or {}).get("code") == "maxlag":
                self.sleep(self._lag(response, attempt, url))
                continue
            return response
        raise RuntimeError(f"{url}: still lagged after 8 tries")


class Cache:
    """Every API answer, appended to ``data/audio_eng/cache.jsonl``; the 2026-11-01 cache read through. Offline,
    a request not cached raises."""

    def __init__(self, path: Path = CACHE_FILE, old: Path | None = OLD_CACHE, offline: bool = False,
                 http=None, log=print):
        self.path, self.offline, self._http, self.log = Path(path), offline, http, log
        self.mine: dict[str, dict] = {}
        self.old_offsets: dict[str, int] = {}
        self.old = Path(old) if old else None
        self.hits = collections.Counter()
        if self.path.exists():
            with self.path.open(encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        d = json.loads(line)
                        self.mine[d["key"]] = d["response"]
        if self.old and self.old.exists():
            with self.old.open("rb") as f:
                offset = 0
                for line in f:
                    if line.startswith(b'{"key": "'):
                        self.old_offsets[line[9:49].decode()] = offset
                    offset += len(line)

    @property
    def http(self):
        if self._http is None:
            self._http = EngHttp()
        return self._http

    def old_response(self, key: str):
        with self.old.open("rb") as f:
            f.seek(self.old_offsets[key])
            return json.loads(f.readline())["response"]

    def get(self, api: str, params: dict) -> dict:
        """The answer to ``params``, keyed without `maxlag` (the 2026-11-01 keys have none) and always sent with it."""
        params = {k: v for k, v in params.items() if k != "maxlag"}
        key = cache_key(api, params)
        if key in self.mine:
            self.hits["cache"] += 1
            return self.mine[key]
        if key in self.old_offsets:
            self.hits["2026-11-01 cache"] += 1
            return self.old_response(key)
        if self.offline:
            raise LookupError(f"not cached, and offline: {api} {params}")
        response = self.http.get(api, params={**params, "maxlag": audio.MAXLAG}).json()
        self.hits["fetched"] += 1
        self.mine[key] = response
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"key": key, "api": api, "params": params, "response": response},
                               ensure_ascii=False) + "\n")
        return response

    def old_lines(self, needle: bytes):
        """The 2026-11-01 cache's lines whose first 600 bytes hold ``needle``, parsed."""
        if not (self.old and self.old.exists()):
            return
        with self.old.open("rb") as f:
            for line in f:
                if needle in line[:600]:
                    yield json.loads(line)


def list_prefix(cache: Cache, prefix: str, log=print) -> list[str]:
    """Every Commons file title starting with ``prefix`` (`list=allimages`), spaces for underscores. The params are
    the 2026-11-01 measurement's, so its listings are read back unchanged."""
    params = {"format": "json", "formatversion": "2", "action": "query", "list": "allimages", "aiprefix": prefix,
              "ailimit": "500", "aiprop": ""}
    titles, pages = [], 0
    while True:
        data = cache.get(COMMONS_API, params)
        pages += 1
        for img in (data.get("query") or {}).get("allimages", []):
            titles.append(img.get("title", "File:" + img.get("name", "")).removeprefix("File:").replace("_", " "))
        cont = data.get("continue")
        if not cont:
            break
        params = {**params, **{k: str(v) for k, v in cont.items()}}
        if pages % 50 == 0:
            log(f"  {prefix!r}: {pages} pages, {len(titles)} titles")
    return titles


def list_category(cache: Cache, category: str) -> list[str]:
    """Every file directly in a Commons category (`list=categorymembers`, no subcategory walked), spaces for
    underscores."""
    params = {"format": "json", "formatversion": "2", "action": "query", "list": "categorymembers",
              "cmtitle": "Category:" + category, "cmtype": "file", "cmlimit": "500", "cmprop": "title"}
    titles = []
    while True:
        data = cache.get(COMMONS_API, params)
        titles += [m["title"].removeprefix("File:").replace("_", " ")
                   for m in (data.get("query") or {}).get("categorymembers", [])]
        cont = data.get("continue")
        if not cont:
            return titles
        params = {**params, **{k: str(v) for k, v in cont.items()}}


# A listing grows: Lingua Libre's English series took 1,460 files between 2026-10-31 and 2026-12-11. So a listing is
# kept with the day it was made, as the native measurement keeps its own (`audio.listing`, in `audio.LISTINGS_DIR`,
# one store for both: `LL-Q1860 (eng)-` is listed once), and read again only while it is no older than ``max_age``
# days. The listings the caches hold count as of the day they were made: :data:`OWN_LISTED` for this module's, and
# `audio.OLD_LISTED` for the 2026-11-01 measurement's.
OWN_LISTED = "2026-11-07"                      # the day CACHE_FILE's listings were made (the name categories that night)
CATEGORY_LISTING = "Category "                 # a category's listing is kept under this before its name
# A file system that folds case would keep `EN-` under `En-`'s file name, so the capitalised series is kept under a
# name of its own; and a kept listing says which it is, so one read under another's name stops the run.
KEPT_AS = {EN_CAPS_PREFIX: "EN capitals "}


def _listing_path(name: str, category: bool, directory: Path) -> Path:
    return audio._listing_file(KEPT_AS.get(name, (CATEGORY_LISTING if category else "") + name), directory)


def _list(cache: Cache, name: str, category: bool, log=print) -> list[str]:
    return list_category(cache, name) if category else list_prefix(cache, name, log)


def _cached_listing(cache: Cache, name: str, category: bool = False) -> tuple[str, list[str]] | None:
    """``(day, titles)`` of the newest whole listing of ``name`` the caches hold, or None. A listing cut short is no
    listing."""
    best = None
    views = ((OWN_LISTED, cache.mine, None, {}), (audio.OLD_LISTED, {}, cache.old, cache.old_offsets))
    for day, mine, old, offsets in sorted(views, key=lambda v: v[0]):
        if not (mine or offsets):
            continue
        reader = Cache(path=Path(cache.path).with_name("no-such-cache.jsonl"), old=None, offline=True)
        reader.mine, reader.old, reader.old_offsets = mine, old, offsets
        try:
            best = (day, _list(reader, name, category, log=lambda *a: None))
        except LookupError:
            continue
    return best


def listing(cache: Cache, name: str, category: bool = False, directory: Path | None = None,
            max_age: int | None = None, today=None, log=print) -> tuple[list[str], str]:
    """``(titles, the day they were listed)`` for a prefix (:func:`list_prefix`) or, with ``category``, a category
    (:func:`list_category`): the newest listing on disk - one kept in ``directory``, or one the caches hold - while
    it is no older than ``max_age`` days, else a new one, asked page by page and kept under today's date. Offline
    the newest on disk is taken whatever its age; where there is none, the run stops as on any uncached request."""
    import datetime

    directory = audio.LISTINGS_DIR if directory is None else Path(directory)
    max_age = audio.LISTING_MAX_AGE_DAYS if max_age is None else max_age
    today = today or datetime.date.today()
    have: list[tuple[str, list[str]]] = []
    path, label = _listing_path(name, category, directory), (CATEGORY_LISTING if category else "") + name
    if path.exists():
        stored = json.loads(path.read_text(encoding="utf-8"))
        if stored.get("prefix") != label:
            raise ValueError(f"{path} holds the listing of {stored.get('prefix')!r}, not of {label!r}")
        have.append((stored["listed"], stored["titles"]))
    cached = _cached_listing(cache, name, category)
    if cached is not None:
        have.append(cached)
    best = max(have, key=lambda pair: pair[0], default=None)
    if best is not None and (cache.offline or (today - datetime.date.fromisoformat(best[0])).days <= max_age):
        return best[1], best[0]
    if cache.offline:
        raise LookupError(f"no listing on disk, and offline: {name!r}")
    part = path.with_suffix(".part.jsonl")        # the pages so far: a listing that died is taken up where it stopped
    pages = Cache(path=part, old=None, http=cache.http, log=log)
    titles = _list(pages, name, category, log)
    cache.hits["fetched"] += pages.hits["fetched"]
    path.parent.mkdir(parents=True, exist_ok=True)
    safewrite.write_text(path, json.dumps({"prefix": label, "listed": today.isoformat(), "titles": titles},
                                          ensure_ascii=False) + "\n")
    part.unlink(missing_ok=True)
    log(f"  listed anew: {name!r}, {len(titles)} titles (the one on disk was of {best[0] if best else 'no day'})")
    return titles, today.isoformat()


def videoinfo(cache: Cache, files: list[str], log=print) -> dict[str, dict]:
    """file -> ``{missing, duration, mp3, licence, author, description}``, the 2026-11-01 answers reused per file."""
    from . import commons

    out: dict[str, dict] = {}

    def take(data: dict, asked: list[str]) -> None:
        q = data.get("query") or {}
        norm = {n["from"]: n["to"] for n in q.get("normalized", [])}
        redir = {r["from"]: r["to"] for r in q.get("redirects", [])}
        pages = {p["title"]: p for p in q.get("pages", [])}
        for f in asked:
            t = norm.get("File:" + f, "File:" + f)
            t = redir.get(t, t)
            page = pages.get(t)
            if page is None:
                continue
            info = (page.get("videoinfo") or [{}])[0]
            meta = info.get("extmetadata") or {}

            def clean(k):
                return " ".join(re.sub(r"<[^>]+>", " ", str((meta.get(k) or {}).get("value", ""))).split())
            out[f] = {"missing": bool(page.get("missing")), "duration": info.get("duration"),
                      "mp3": any(d.get("transcodekey") == "mp3" for d in info.get("derivatives") or []),
                      "licence": clean("LicenseShortName"),
                      "author": commons.credit_of({"Artist": meta.get("Artist") or {}}),
                      "description": clean("ImageDescription")[:300]}

    want = set(files)
    # Answers are reused per file, from both caches, whatever batch they came in: a changed candidate list
    # reshuffles the batches, and a batch key alone would ask again for every file.
    answered = [(d["params"], d["response"]) for d in cache.old_lines(b'"prop": "videoinfo"')]
    if cache.path.exists():
        with cache.path.open(encoding="utf-8") as f:
            for line in f:
                if '"prop": "videoinfo"' in line[:600]:
                    d = json.loads(line)
                    answered.append((d["params"], d["response"]))
    for params, response in answered:
        asked = [t.removeprefix("File:") for t in params.get("titles", "").split("|")]
        if want & set(asked):
            take(response, [a for a in asked if a in want])
    todo = sorted(f for f in want if f not in out)
    done = 0
    for n, batch in enumerate(audio.batches(todo, "File:")):
        params = {"format": "json", "formatversion": "2", "action": "query", "prop": "videoinfo",
                  "viprop": "size|mime|extmetadata|derivatives",
                  "viextmetadatafilter": "LicenseShortName|Artist|UsageTerms|ImageDescription",
                  "titles": "|".join("File:" + f for f in batch), "redirects": "1", "maxlag": audio.MAXLAG}
        take(cache.get(COMMONS_API, params), batch)
        done += len(batch)
        if n % 20 == 19:
            log(f"  videoinfo: {done} of {len(todo)}")
    return out


def wiktionary_images(cache: Cache, titles: list[str], log=print, unanswered: list[str] | None = None
                      ) -> dict[str, list[str]]:
    """English Wiktionary entry (exact title) -> the audio files it uses (`prop=images`). Answers are reused per
    title, whatever batch they came in (as :func:`videoinfo`'s are): a renamed card reshuffles the batches, and a
    batch key alone would ask again for every title after it. Offline, a title no cached answer
    holds is appended to ``unanswered``, where one is given, instead of stopping the run."""
    out: dict[str, list[str]] = collections.defaultdict(list)
    want = set(titles)

    def take(data: dict, asked: set[str]) -> None:
        q = data.get("query") or {}
        norm = {n["to"]: n["from"] for n in q.get("normalized", [])}
        for page in q.get("pages", []):
            if page.get("missing"):
                continue
            entry = norm.get(page["title"], page["title"])
            if entry not in asked:
                continue
            for img in page.get("images", []):
                name = img["title"].removeprefix("File:")
                if name.rsplit(".", 1)[-1].lower() in AUDIO_EXT and name not in out[entry]:
                    out[entry].append(name)

    def take_latest(data: dict, asked: set[str]) -> None:
        """A title answered again later takes its latest answer alone (the cache is appended to in order)."""
        for title in asked:
            out.pop(title, None)
        take(data, asked)

    answered: set[str] = set()
    if cache.path.exists():
        with cache.path.open(encoding="utf-8") as f:
            for line in f:
                head = line[:600]
                if '"prop": "images"' in head and WIKTIONARY_API in head:
                    d = json.loads(line)
                    if d["params"].get("continue") or not d["params"].get("titles"):
                        continue                    # a continuation; every cached answer so far is whole
                    if (d["response"] or {}).get("continue"):
                        continue                    # an answer cut short is no answer for its titles
                    asked = set(d["params"]["titles"].split("|")) & want
                    if asked:
                        take_latest(d["response"], asked)
                        answered |= asked
    todo = sorted(want - answered)
    for i in range(0, len(todo), audio.BATCH):
        batch = todo[i:i + audio.BATCH]
        params = {"format": "json", "formatversion": "2", "action": "query", "prop": "images",
                  "titles": "|".join(batch), "imlimit": "max", "maxlag": audio.MAXLAG}
        while True:
            try:
                data = cache.get(WIKTIONARY_API, params)
            except LookupError:
                if not cache.offline or unanswered is None:
                    raise
                unanswered.extend(batch)
                break
            take(data, set(batch))
            cont = data.get("continue")
            if not cont:
                break
            params = {**params, **{k: str(v) for k, v in cont.items()}}
        if (i // audio.BATCH) % 40 == 39:
            log(f"  wiktionary: {i + len(batch)} of {len(todo)} titles")
    return {k: v for k, v in out.items() if v}


# --- the tied sources, offline --------------------------------------------------------------------


def english_variety(lang: str, qualifiers: dict) -> str:
    for q in (qualifiers or {}).get("P5237", []):
        if q in WD_VARIETIES:
            return WD_VARIETIES[q]
    return LANG_VARIETIES.get((lang or "").lower(), "")


def is_english(lang: str, lang_item: str) -> bool:
    return (lang or "").lower().split("-")[0] == "en" or lang_item in ("Q1860", "Q7976", "Q7979")


def wikidata_files(items: Path = ITEMS) -> list[dict]:
    """Every English recording Wikidata ties to a card: ``{code, role, file, source, variety, spelling}``; the
    spelling is a lexeme form's, else empty (read off the title)."""
    out = []
    if not Path(items).exists():
        return out
    with Path(items).open(encoding="utf-8") as f:
        for line in f:
            d = json.loads(line)
            roles = []
            for c in d.get("codes", []):
                if c.get("role") == "region":
                    roles.append((c["code"], "placeEng"))
                elif c.get("role") == "capital" and not c.get("end") and c.get("rank") != "deprecated":
                    roles.append((c["code"], "capitalEng"))
            if not roles:
                continue
            for a in d.get("audio", []):
                if is_english(a.get("lang"), a.get("lang_item")):
                    for code, fld in roles:
                        out.append({"code": code, "field": fld, "file": a["file"], "source": "wikidata-P443-item",
                                    "variety": english_variety(a.get("lang"), a.get("qualifiers")), "spelling": "",
                                    "item": d["item"]})
            for lex in d.get("lexemes", []):
                if lex.get("language") not in ("en", "eng") and lex.get("language_item") != "Q1860":
                    continue
                for form in lex.get("forms", []):
                    spelling = (form.get("representations") or {}).get("en", "")
                    for a in form.get("audio", []):
                        for code, fld in roles:
                            out.append({"code": code, "field": fld, "file": a["file"], "source": "wikidata-lexeme",
                                        "variety": english_variety(a.get("lang"), a.get("qualifiers")),
                                        "spelling": spelling, "item": d["item"]})
    return out


LEAD_AUDIO = re.compile(r"\baudio\s*=\s*([^|}\n]+)|\{\{\s*[Aa]udio\s*\|\s*([^|}\n]+)", re.I)


def lead_files(wikitext: str) -> list[str]:
    """The audio files an article's lead plays as a pronunciation: `audio=` parameters (`{{IPAc-en|audio=...}}`) and
    `{{audio|...}}`; never an infobox's `[[File:...ogg]]`, which is an anthem."""
    lead = re.split(r"\n==[^=]", wikitext or "", maxsplit=1)[0]
    out = []
    for m in LEAD_AUDIO.finditer(lead):
        name = next(g for g in m.groups() if g).strip().removeprefix("File:").removeprefix("Media:")
        if name.rsplit(".", 1)[-1].lower() in AUDIO_EXT:
            out.append(name.replace("_", " "))
    return list(dict.fromkeys(out))


def article_files(index: Path = WIKI_INDEX, followups: Path = WIKI_FOLLOWUPS, root: Path = WIKI_DIR) -> list[dict]:
    """The audio each card's own English Wikipedia article (the region item's sitelink) and each current capital's
    (the P36 followup) plays in its lead."""
    out = []
    pages = []
    if Path(index).exists():
        pages += [(r["code"], "placeEng", r["file"]) for r in audio._read_tsv(Path(index)) if r.get("wiki") == "en"]
    if Path(followups).exists():
        pages += [(code, "capitalEng", r["file"]) for r in audio._read_tsv(Path(followups))
                  if r.get("wiki") == "en" and r.get("kind") == "capital" and r.get("file")
                  for code in r["scope"].split()]           # a capital page shared by several cards lists each
    for code, fld, rel in pages:
        path = Path(root) / rel
        if not path.exists():
            continue
        page = json.loads(path.read_text(encoding="utf-8"))
        for name in lead_files(page.get("wikitext", "")):
            out.append({"code": code, "field": fld, "file": name, "source": "enwiki-lead", "variety": "",
                        "spelling": "", "item": f"wiki:en:{page.get('pageid')}@{page.get('revid')}"})
    return out


# --- the VOA Pronunciation Guide ------------------------------------------------------------------


VOA_ROW = re.compile(r'href="/sounds/(?P<id>\d+)\.mp3" title="(?P<t>[^"]*)"')


def _voa_page(path: str, offline: bool, http=None) -> str:
    """A guide page, cached in VOA_DIR under its path; offline, an uncached page raises."""
    f = VOA_DIR / (re.sub(r"[^A-Za-z0-9._=-]", "_", path) + ".html")
    if f.exists():
        return f.read_text(encoding="utf-8")
    if offline:
        raise LookupError(f"not cached, and offline: {VOA_BASE}{path}")
    text = (http or EngHttp()).get(VOA_BASE + path).text
    VOA_DIR.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")
    return text


def voa_entries(offline: bool = False, http=None, log=print) -> dict[str, str]:
    """Every guide entry, id -> its name as listed (`browse-all.php`, five tabs of 100 a page). The older entries are
    listed in capitals and so meet no card's spelling; Commons holds most of them as `En-us-... (Voice of America)`."""
    import html as html_mod

    http = http or (None if offline else EngHttp())
    out: dict[str, str] = {}
    for tab in VOA_TABS:
        start = 0
        while True:
            page = _voa_page(f"browse-all.php?tab={tab}&start={start}", offline, http)
            found = {m["id"]: html_mod.unescape(m["t"]) for m in VOA_ROW.finditer(page)}
            new = set(found) - set(out)
            out.update(found)
            if not found or not new:
                break
            start += 100
    return out


# MPEG audio Layer III: bitrates (kbit/s) by version, and sample rates, for reading a duration off the frames.
_MP3_BITRATES = {1: (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320),
                 2: (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160)}
_MP3_RATES = {3: (44100, 48000, 32000), 2: (22050, 24000, 16000), 0: (11025, 12000, 8000)}


def mp3_seconds(data: bytes) -> float | None:
    """An MP3's duration, summed over its Layer III frames (an ID3v2 tag skipped); None where it is no such MP3."""
    i = 0
    if data[:3] == b"ID3" and len(data) >= 10:
        i = 10 + ((data[6] & 0x7F) << 21 | (data[7] & 0x7F) << 14 | (data[8] & 0x7F) << 7 | (data[9] & 0x7F))
    seconds, frames = 0.0, 0
    while i + 4 <= len(data):
        b1, b2, b3 = data[i + 1], data[i + 2], data[i + 3]
        if data[i] != 0xFF or (b1 & 0xE0) != 0xE0 or ((b1 >> 1) & 3) != 1:
            if frames:
                break                                   # a trailing tag
            i += 1
            continue
        version = (b1 >> 3) & 3                          # 3 MPEG-1, 2 MPEG-2, 0 MPEG-2.5
        br_index, sr_index, pad = b2 >> 4, (b2 >> 2) & 3, (b2 >> 1) & 1
        if version == 1 or br_index in (0, 15) or sr_index == 3:
            if frames:
                break
            i += 1
            continue
        rate = _MP3_RATES[version][sr_index]
        bitrate = _MP3_BITRATES[1 if version == 3 else 2][br_index] * 1000
        size = (144 if version == 3 else 72) * bitrate // rate + pad
        seconds += (1152 if version == 3 else 576) / rate
        frames += 1
        i += size
    return round(seconds, 3) if frames else None


def voa_sounds(files: list[str], offline: bool = False, http=None, log=print) -> dict[str, dict]:
    """VOA sound URL -> ``{missing, duration}``, each MP3 kept in VOA_DIR/sounds/ (read again by `--fetch`)."""
    out: dict[str, dict] = {}
    sounds = VOA_DIR / "sounds"
    for url in files:
        f = sounds / Path(url).name
        if not f.exists():
            if offline:
                raise LookupError(f"not cached, and offline: {url}")
            http = http or EngHttp()
            try:
                data = http.get(url).content
            except PermissionError:
                raise
            except Exception as exc:                     # noqa: BLE001 - one entry's failure is a missing sound
                log(f"  {url}: {type(exc).__name__}: {exc}")
                out[url] = {"missing": True, "duration": None}
                continue
            sounds.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data)
        out[url] = {"missing": False, "duration": mp3_seconds(f.read_bytes())}
    return out


# --- the candidates -------------------------------------------------------------------------------


@dataclass
class Cand:
    code: str
    field: str
    half: int
    spelling: str
    match: str
    file: str
    sources: set = dc_field(default_factory=set)
    tie: str = "spelling-only"
    accent: str = UNSPECIFIED
    speaker: str = ""
    licence: str = ""
    author: str = ""
    duration: float | None = None
    mp3: bool = False
    missing: bool = False
    refusal: str = ""
    said: str = ""                                    # the recording's own spelling, where it differs

    def source_rank(self) -> int:
        return min((r for s in self.sources for p, r in SOURCE_RANK if s.startswith(p)), default=len(SOURCE_RANK))

    def accent_rank(self) -> int:
        return ACCENT_RANK.get(self.accent, 2)

    def order(self, scheme: str = RECOMMENDED_ORDER) -> tuple:
        tie = 0 if self.tie == "tied" else 1
        match = MATCH_RANK.get(self.match, len(MATCH_RANK))
        if scheme == "uk-first":
            return (match, self.accent_rank(), tie, self.source_rank(), self.file)
        return (tie, match, self.source_rank(), self.accent_rank(), self.file)


def gather(keys: dict[str, list[Key]], listed: dict[str, list[str]], tied: list[dict],
           wiktionary: dict[str, list[str]], voa: dict[str, str] | None = None) -> tuple[dict[tuple, Cand], list[dict]]:
    """Every (key, file) a source offers, merged; and the tied files whose title says no spelling of the card.
    ``voa`` is the VOA guide's entries, id -> the name as listed; its file is the entry's MP3 URL."""
    cands: dict[tuple, Cand] = {}
    exact: dict[str, list[Key]] = collections.defaultdict(list)
    for spelling, ks in keys.items():
        exact[same_spelling(spelling)].extend(ks)
    folded_index = folded_keys(keys)

    def add(k: Key, file: str, source: str, said: Said | None, tie: bool = False, variety: str = ""):
        file = file[:1].upper() + file[1:]            # Commons capitalises a title's first letter: one file
        ck = (k.code, k.field, k.half, k.match, file)
        c = cands.get(ck)
        if c is None:
            c = cands[ck] = Cand(k.code, k.field, k.half, k.spelling, k.match, file)
        c.sources.add(source)
        if tie:
            c.tie = "tied"
        accent = variety or (said.accent if said else UNSPECIFIED)
        if c.accent == UNSPECIFIED and accent != UNSPECIFIED:
            c.accent = accent
        if said and said.speaker:
            c.speaker = said.speaker
        if said and same_spelling(said.word) != same_spelling(k.spelling):
            c.said = said.word

    for source, titles in listed.items():
        parse = parse_category_title if source == CATEGORY_SOURCE else parse_title
        for title in titles:
            for said in parse(title):
                for k in lookup(said.word, exact, folded_index):
                    add(k, title, source, said)
    for entry_id, name in sorted((voa or {}).items()):
        for k in lookup(name, exact, folded_index):
            cands_key = (k.code, k.field, k.half, k.match, voa_sound(entry_id))
            if cands_key not in cands:
                cands[cands_key] = Cand(k.code, k.field, k.half, k.spelling, k.match, voa_sound(entry_id))
            c = cands[cands_key]
            c.sources.add(VOA_SOURCE)
            c.accent = "US"
            if same_spelling(name) != same_spelling(k.spelling):
                c.said = name
    unverified = []
    # A file Wikidata or the item's article ties to the card is matched ignoring case (`En-us-nevada.ogg` on
    # Nevada's item): the tie names the place, the title only its spelling. An untied title must match exactly.
    folded: dict[str, list[Key]] = collections.defaultdict(list)
    for spelling, ks in keys.items():
        folded[same_spelling(spelling).casefold()].extend(ks)
    for bare, ks in folded_index.items():
        folded[bare.casefold()].extend(ks)
    for t in tied:
        saids = parse_title(t["file"])
        hit = False
        for said in saids or [None]:
            word = t["spelling"] or (said.word if said else "")
            ks = folded.get(same_spelling(word).casefold(), ())
            if not any(k.match in ("exact", "less-type-word") for k in ks):
                ks = folded.get(fold_diacritics(word).casefold(), ())
            for k in ks:
                if k.code == t["code"] and k.field == t["field"]:
                    add(k, audio.nfc(t["file"]), t["source"], said, tie=True, variety=t["variety"])
                    hit = True
        if not hit:
            unverified.append({**t, "said": "; ".join(s.word for s in saids) or "(title names no English word)"})
    for entry, files in wiktionary.items():
        for file in files:
            saids = parse_title(file)
            if not saids:
                continue                       # another language's file, or a title that names no English word
            for k in keys.get(entry, ()):
                for said in saids:
                    if said.word == entry:
                        add(k, audio.nfc(file), "wiktionary-enwiktionary", said)
    return cands, unverified


# A place name less its type word that leaves only a common word says the word, not the place: `Eastern Province`
# heard as "Eastern". Refused (ruled 2026-11-07 by Jens Nordmark (@nordmarj)); the native rule keeps such a
# recording (ruled 2026-11-22 by Jens Nordmark (@nordmarj): "Native pronounciation seems more meaningful").
BARE_WORDS = frozenset({
    "North", "South", "East", "West", "Northern", "Southern", "Eastern", "Western", "Central", "Upper", "Lower",
    "Middle", "Northeast", "Northwest", "Southeast", "Southwest", "North East", "North West", "South East",
    "South West", "North Eastern", "North Western", "South Eastern", "South Western", "Capital", "Coast",
    "Coastal", "Lakes", "Islands", "Island", "Mountain", "Highlands", "Lowlands", "Inner", "Outer", "Far North",
    "Littoral", "Plateau", "Plateaux", "Centre", "Center", "Interior", "Federal", "National", "Greater", "Metropolitan",
})


def is_mp3(file: str) -> bool:
    """An original that is itself an MP3 needs no transcode (ruled 2026-11-07): `Crimea pronunciation.mp3`, a VOA
    sound."""
    return file.lower().endswith(".mp3")


def is_voa(file: str) -> bool:
    return bool(VOA_SOUND.match(file))


def voa_sound(entry_id: str) -> str:
    return f"{VOA_BASE}sounds/{entry_id}.mp3"


def voa_page(file: str) -> str:
    """A VOA sound's detail page, which the attribution cites."""
    return f"{VOA_BASE}modal.phrasedetail.php?id={VOA_SOUND.match(file)['id']}"


def page_of(file: str) -> str:
    """The page a recording is cited by: its Commons file page, or a VOA entry's detail page."""
    return voa_page(file) if is_voa(file) else audio.file_page(file)


# A recording refused on one card by a ruling is a `refused-recording` row of the data repo's `card_rulings.tsv`, as
# on the native side (`audio.REFUSED`: (code, field, file) -> why), keyed on the English field's name: a recording
# of a namesake is refused on the card it does not name (ruled 2026-12-11 by Jens Nordmark (@nordmarj):
# `En-us-Merida from Venezuela pronunciation (Voice of America).ogg` on Extremadura's capital). A row keyed on a
# native field refuses nothing here, and one keyed on an English field nothing there.
RULED_OUT = "refused on this card by a ruling"


def refuse(c: Cand) -> str:
    if (c.code, c.field, c.file) in audio.REFUSED:
        return RULED_OUT
    if c.match.startswith("less-type-word") and c.spelling in BARE_WORDS:
        return "a bare common word"
    if c.missing:
        return "missing on Commons"
    if c.speaker and not speaker_ok(c.speaker, c.author):
        return "speaker is not the author"
    if c.duration is None:
        return "no duration"
    if c.duration > audio.MAX_SECONDS:
        return f"over {audio.MAX_SECONDS:g} s"
    if not c.mp3 and not is_mp3(c.file):
        return "no MP3 transcode"
    return ""


def choose(cands: dict[tuple, Cand], scheme: str = RECOMMENDED_ORDER) -> tuple[dict, dict]:
    """``(chosen, counted)``: one recording per (code, field, half) by the scheme, and every counting one."""
    counted: dict[tuple, list[Cand]] = collections.defaultdict(list)
    for c in cands.values():
        if not c.refusal:
            counted[(c.code, c.field, c.half)].append(c)
    return {k: min(v, key=lambda c: c.order(scheme)) for k, v in counted.items()}, dict(counted)


NATIVE_FIELD = {"placeEng": "placeOri", "capitalEng": "capitalOri"}


def native_plays(cards: dict[str, dict[str, str]], terms: tuple[str, ...], native: dict | None = None) -> dict:
    """``(code, field, half) -> the native row`` for every English half the card's native field already says in
    English: a native half in English (`audio.tsv`'s `language`) whose spelling is the English half, or the half
    less its type word. Ruled 2026-11-07 by Jens Nordmark (@nordmarj): one button, not two - the English field is
    left empty there. Decided in the selection, so the table says exactly what plays."""
    if native is None:
        try:
            native = audio.load(NATIVE_TABLE)
        except (OSError, ValueError):
            native = {}
    said: dict[tuple[str, str], dict] = {}
    for (code, field, _n), row in native.items():
        langs = {x.strip() for x in re.split(r"\s*/\s*", row.get("language", ""))}
        if "English" in langs and row.get("file", audio.NONE).strip() not in ("", audio.NONE):
            said[(code, field, audio.nfc(row.get("spelling", "")))] = row
    out = {}
    for code, row in cards.items():
        for fld, nat in NATIVE_FIELD.items():
            for n, half in enumerate(spoken_halves(row.get(fld, "")), start=1):
                for form in (half, less_type_word(half, terms) if fld == "placeEng" else ""):
                    hit = form and said.get((code, nat, form))
                    if hit:
                        out[(code, fld, n)] = hit
                        break
    return out


def why_for(c: Cand, rivals: int, scheme: str) -> str:
    spoken = "the half less its type word" if c.match.startswith("less-type-word") else "the half as written"
    if c.match in FOLDED.values():
        spoken += f", its diacritics aside (the recording spells it {c.said})"
    tie = "tied to the card's item" if c.tie == "tied" else "same spelling, not tied to the item"
    return (f"{FIELDS[c.field]}: {page_of(c.file)} ({'+'.join(sorted(c.sources))}); says {spoken}, "
            f"{c.spelling} in English ({c.accent}); {tie}; {c.duration:.2f} s; chosen of {rivals} counting; "
            f"{RULE_CITE}, order {scheme}: " + "; ".join(ORDERS[scheme])
            + "; " + REDO)


# A generated row cites the convention impersonally (following a policy is not a ruling on a case, ruled 2026-09-17
# by Jens Nordmark (@nordmarj)), so that `by_person` finds a person's name only where somebody chose. Older rows cite
# the rule with Jens Nordmark's handle (`_OLD_RULE_CITE`); that phrase is not a person's choice either.
RULE_CITE = "rule of 2026-11-07 for English audio"
# The table's `#why` wording, exactly: a `--select` writing other words would rewrite every row's `#why`.
REDO = "redo: measure the recordings on every source again and choose by the English recordings rule of 2026-11-07"
_OLD_RULE_CITE = "rule of 2026-11-07 (Jens Nordmark (@nordmarj))"


def by_person(row: dict[str, str]) -> bool:
    """A row a person wrote or ruled: its `#why` names someone beyond the generated rule citation."""
    return audio.by_person({"#why": row.get("#why", "").replace(_OLD_RULE_CITE, RULE_CITE)})


def row_for(c: Cand, rivals: int, scheme: str) -> dict[str, str]:
    return {"code": c.code, "field": c.field, "half": str(c.half), "spelling": c.spelling, "language": "English",
            "file": c.file, "source": "+".join(sorted(c.sources)), "licence": c.licence, "author": c.author,
            "tie": c.tie, "match": c.match, "accent": c.accent, "#why": why_for(c, rivals, scheme)}


def write_table(path: Path, rows: dict) -> None:
    lines = ["\t".join(COLUMNS)]
    for key in sorted(rows):
        lines.append("\t".join(str(rows[key].get(c, "")).replace("\t", " ").replace("\n", " ") for c in COLUMNS))
    safewrite.write_text(path, "\n".join(lines) + "\n", encoding="utf-8-sig", newline="\n")


def load(path: Path = TABLE) -> dict[tuple[str, str, int], dict[str, str]]:
    """``(code, field, half) -> row`` of an English table (a proposal in ``reports/audio_eng/``, or the committed
    one)."""
    if not Path(path).exists():
        return {}
    out, problems = {}, []
    for n, row in enumerate(audio._read_tsv(Path(path)), start=2):
        code, fld, half = row.get("code", "").strip(), row.get("field", "").strip(), row.get("half", "").strip()
        if fld not in FIELDS:
            problems.append(f"line {n}: field {fld!r} is not one of {', '.join(FIELDS)}")
            continue
        if not code or not half.isdigit():
            problems.append(f"line {n}: no code or half")
            continue
        if not row.get("file", "").strip():
            problems.append(f"line {n}: no file (write '{audio.NONE}' for a half a person ruled has none)")
        key = (code, fld, int(half))
        if key in out:
            problems.append(f"line {n}: {code} {fld} half {half} twice")
        out[key] = {c: row.get(c, "") for c in COLUMNS}
    if problems:
        raise ValueError(f"{path}: " + "; ".join(problems))
    return out


def out_of_date(rows: dict, cards: dict[str, dict[str, str]], terms: tuple[str, ...]) -> list[str]:
    """The rows of a proposal that are no live card's half any more, each as a line a person reads. `--measure` keys
    its proposal on the cards as they stood when it ran: a card recoded or renamed since is still under its old code
    or spelling there, and a selection written from it would put a recording under a code no card has and drop the
    row the card plays. A row is current where its code is a live card's and its spelling is still that half's (the
    half less its type word, for a `less-type-word` row) - the test the build applies (:func:`attach`)."""
    out = []
    for (code, fld, n), row in sorted(rows.items()):
        if code not in cards:
            out.append(f"{code} {fld} half {n}: no live card has this code")
            continue
        halves = spoken_halves(cards[code].get(fld, ""))
        half = halves[n - 1] if 0 < n <= len(halves) else ""
        said = audio.nfc(row.get("spelling", ""))
        if not half or said != (less_type_word(half, terms) if row.get("match", "").startswith("less-type-word")
                                else half):
            out.append(f"{code} {fld} half {n}: the proposal's {said!r} is no longer {half!r}")
    return out


def basename(code: str, field: str, half: int) -> str:
    """`<code>-pe<n>.mp3` for `placeEng`'s half n, `<code>-ce<n>.mp3` for `capitalEng`'s; the code checked as
    every media basename's is."""
    from . import media

    if not 1 <= half <= media.AUDIO_SLOTS:
        raise ValueError(f"{field} half {half} out of range")
    stem = media.basename_for(code, "map")[: -len("-m.png")]
    return f"{stem}-{ROLES[FIELDS[field]]}{half}.mp3"


def parse_basename(name: str) -> tuple[str, str, int]:
    m = BASENAME_RE.match(name)
    if not m:
        raise ValueError(f"{name!r} is not an English recording's basename")
    target = {v: k for k, v in ROLES.items()}[m["role"]]
    return m["stem"], target, int(m["ordinal"])


def attach(note, table: dict, directory: Path, sources: dict[str, dict[str, str]],
           terms: tuple[str, ...] | None = None) -> audio.Attached:
    """Set a built note's `placeEngAudio` and `capitalEngAudio` from an English table and the files in
    ``directory``, as `audio.attach` does the native ones: a row is used only where its spelling is still that
    half's (or the half less its type word), and a file with no attribution row is a problem that stops the run.
    The build calls it beside `audio.attach` (`cli.py`)."""
    terms = type_terms() if terms is None else terms
    directory = Path(directory)
    paths, problems, stale, missing, credits = [], [], [], [], []
    code = note.code.value
    for fld, target in FIELDS.items():
        tags = []
        for n, half in enumerate(spoken_halves(note.fields.get(fld, "")), start=1):
            row = table.get((code, fld, n))
            if row is None or row.get("file", audio.NONE).strip() in ("", audio.NONE):
                continue
            said = audio.nfc(row.get("spelling", ""))
            if not said or said != (less_type_word(half, terms) if row.get("match", "").startswith("less-type-word")
                                    else half):
                stale.append(f"{code} {fld} half {n}: the table's {said!r} is no longer {half!r}")
                continue
            name = basename(code, fld, n)
            path = directory / name
            if not path.exists():
                missing.append(name)
                continue
            src = sources.get(name)
            if src is None or src.get("commons_file") != row["file"]:
                problems.append(f"{name}: no attribution row naming {row['file']!r} in {directory / audio.SOURCES_FILE}")
                continue
            tags.append(f"[sound:{name}]")
            paths.append(path)
            note.media_basenames.append(name)
            note.audio.append({"field": target, "half": n, "basename": name, "commons_file": row["file"],
                               "spelling": said})
            credits.append(audio.credit_line(src))
        note.fields[target] = " ".join(tags)
    if credits:
        lines = [s for s in note.fields.get("source", "").split("<br>") if s]
        note.fields["source"] = "<br>".join(dict.fromkeys(lines + credits))
    return audio.Attached(paths, problems, stale, missing)


# --- the fetch ------------------------------------------------------------------------------------


def original_url(title: str) -> str:
    """A Commons file's original on upload.wikimedia.org (the MediaWiki hashed path), for an MP3 needing no
    transcode."""
    from urllib.parse import quote

    name = title.removeprefix("File:").replace(" ", "_")
    h = hashlib.md5(name.encode("utf-8")).hexdigest()
    return f"https://upload.wikimedia.org/wikipedia/commons/{h[0]}/{h[:2]}/{quote(name)}"


def fetch(rows: dict, directory: Path = audio.AUDIO_DIR, apply: bool = False, http=None, progress=print,
          limit: int | None = None) -> collections.Counter:
    """`audio.fetch` for the English table: a Commons file's MP3 transcode, or the original where it is itself an
    MP3, and a VOA entry's own MP3 (the copy the measurement kept, else fetched, robots.txt obeyed), each saved
    under its basename with an attribution row in ``sources.tsv``; resumable."""
    directory = Path(directory)
    want = audio.wanted(rows, basename)
    if limit is not None:
        want = dict(sorted(want.items())[:limit])
    sources = audio.load_sources(directory)
    todo = {name: row for name, row in want.items()
            if not (directory / name).exists() or sources.get(name, {}).get("commons_file") != row["file"]}
    tally = collections.Counter(wanted=len(want), present=len(want) - len(todo), to_fetch=len(todo),
                                distinct_files=len({r["file"] for r in todo.values()}))
    if not apply or not todo:
        return tally
    directory.mkdir(parents=True, exist_ok=True)
    http = http or EngHttp()
    infos = audio.videoinfo(sorted({r["file"] for r in todo.values() if not is_voa(r["file"])}), http,
                            directory / audio.VIDEOINFO_FILE)
    got: dict[str, Path] = {}
    for n, (name, row) in enumerate(sorted(todo.items()), start=1):
        file, target = row["file"], directory / name
        if is_voa(file):
            url, page, licence, author = file, voa_page(file), VOA_LICENCE, VOA_AUTHOR
            cached = VOA_DIR / "sounds" / Path(file).name
        else:
            info = infos.get(file) or {}
            url = info.get("mp3") or (original_url(info.get("title", file)) if is_mp3(file) and not info.get("missing")
                                      and info else "")
            if info.get("missing") or not url:
                tally["failed: " + ("missing on Commons" if info.get("missing") else "no MP3 transcode")] += 1
                continue
            page, licence, author = audio.file_page(file), info.get("licence") or row.get("licence", ""),                 info.get("author") or row.get("author", "")
            cached = None
        local = None if file in got else audio.local_copy(sources, directory, file)
        if file in got:
            shutil.copyfile(got[file], target)
            tally["copied"] += 1
        elif local is not None:
            shutil.copyfile(local, target)
            got[file] = target
            tally["copied from a local file"] += 1
        elif cached is not None and cached.exists():
            shutil.copyfile(cached, target)
            got[file] = target
            tally["copied from the measurement"] += 1
        else:
            try:
                response = http.get(url)
            except (PermissionError, pace.ServerStop):
                audio.write_sources(directory, sources)   # the files fetched so far keep their rows
                raise
            except Exception as exc:                  # noqa: BLE001 - one file's failure is reported, not fatal
                tally[f"failed: {type(exc).__name__}"] += 1
                progress(f"  {name}: {type(exc).__name__}: {exc}")
                continue
            tmp = target.with_suffix(".part")
            tmp.write_bytes(response.content)
            tmp.replace(target)
            got[file] = target
            tally["downloaded"] += 1
        data = target.read_bytes()
        sources[name] = {"file": name, "source": page, "licence": licence, "author": author, "commons_file": file,
                         "mp3": url, "bytes": str(len(data)), "sha256": hashlib.sha256(data).hexdigest()}
        if n % 25 == 0:
            audio.write_sources(directory, sources)
        if n % 100 == 0:
            progress(f"  {n} of {len(todo)}; {http.requests} requests")
    audio.write_sources(directory, sources)
    tally["requests"] = http.requests
    return tally


# --- the measurement ------------------------------------------------------------------------------


def measure(offline: bool = False, out_dir: Path = REPORT_DIR, cache: Cache | None = None,
            with_wiktionary: bool = True, log=print, max_age: int | None = None, listings: Path | None = None,
            today=None) -> dict:
    out_dir = Path(out_dir)
    cards = load_cards()
    terms = type_terms()
    keys = card_keys(cards, terms)
    log(f"{len(cards)} live cards; {len(keys)} distinct spellings to look for")
    cache = cache or Cache(offline=offline, log=log)
    days: dict[str, str] = {}

    def titles_of(name: str, category: bool = False) -> list[str]:
        titles, days[name] = listing(cache, name, category, listings, max_age, today, log)
        return titles

    listed = {"lingua-libre": titles_of(LL_PREFIX) + [t for p in LL_VARIETY_PREFIXES for t in titles_of(p)],
              "commons-title": titles_of(EN_PREFIX) + titles_of(EN_CAPS_PREFIX)}
    # A category's file another listing already holds stays that listing's, so no existing row's sources move.
    other = {t for v in listed.values() for t in v}
    listed[CATEGORY_SOURCE] = sorted({t for cat in NAMES_CATEGORIES for t in titles_of(cat, category=True)} - other)
    log("listed: " + ", ".join(f"{k} {len(v)}" for k, v in listed.items()))
    log("listings of: " + ", ".join(f"{name!r} {day}" for name, day in days.items()))
    tied = wikidata_files() + article_files()
    unanswered: list[str] = []
    wikt = wiktionary_images(cache, sorted(keys), log, unanswered=unanswered) if with_wiktionary else {}
    if unanswered:
        log(f"offline: {len(unanswered)} spellings no cached English Wiktionary answer holds, asked of no entry: "
            + " | ".join(unanswered))
    voa = voa_entries(offline=offline, log=log)
    log(f"VOA guide: {len(voa)} entries")
    cands, unverified = gather(keys, listed, tied, wikt, voa)
    infos = videoinfo(cache, sorted({c.file for c in cands.values() if not is_voa(c.file)}), log)
    voa_infos = voa_sounds(sorted({c.file for c in cands.values() if is_voa(c.file)}), offline=offline, log=log)
    for c in cands.values():
        if is_voa(c.file):
            info = voa_infos.get(c.file) or {"missing": True}
            c.missing, c.duration, c.mp3 = info.get("missing", True), info.get("duration"), True
            c.licence, c.author = VOA_LICENCE, VOA_AUTHOR
        else:
            info = infos.get(c.file) or {"missing": True}
            c.missing, c.duration, c.mp3 = info.get("missing", True), info.get("duration"), info.get("mp3", False)
            c.licence, c.author = info.get("licence", ""), info.get("author", "")
            if CATEGORY_SOURCE in c.sources and c.accent == UNSPECIFIED:
                c.accent = described_accent(info.get("description", ""))
        c.refusal = refuse(c)
    schemes = {s: choose(cands, s) for s in ORDERS}
    plays = native_plays(cards, terms)
    left = []
    for scheme, (ch, _co) in schemes.items():
        for k in sorted(set(ch) & set(plays)):
            if scheme == RECOMMENDED_ORDER:
                left.append({"code": k[0], "field": k[1], "half": str(k[2]), "spelling": ch[k].spelling,
                             "english_file": ch[k].file, "native_file": plays[k]["file"],
                             "same_file": "yes" if audio.nfc(plays[k]["file"]) == ch[k].file else "no"})
            del ch[k]
    chosen, counted = schemes[RECOMMENDED_ORDER]
    summary = summarise(cards, keys, cands, chosen, counted, schemes, unverified, infos, listed, terms)
    summary["requests"] = dict(cache.hits)
    summary["listings_made"] = days
    summary["wiktionary_unanswered_offline"] = unanswered
    summary["left_empty_native_plays"] = dict(collections.Counter(f"{r['field']} same_file={r['same_file']}" for r in left))
    lcols = ("code", "field", "half", "spelling", "english_file", "native_file", "same_file")
    out_dir.mkdir(parents=True, exist_ok=True)
    safewrite.write_text(out_dir / "native_plays.tsv", "\n".join(
        ["\t".join(lcols)] + ["\t".join(r[x] for x in lcols) for r in left]) + "\n", encoding="utf-8-sig",
        newline="\n")
    cols = ("code", "field", "half", "spelling", "match", "said", "file", "source", "tie", "accent", "speaker", "licence",
            "author", "duration", "mp3", "refusal", "description")
    lines = ["\t".join(cols)]
    for k in sorted(cands):
        c = cands[k]
        vals = {**c.__dict__, "source": "+".join(sorted(c.sources)), "mp3": "yes" if c.mp3 else "no",
                "duration": "" if c.duration is None else f"{c.duration:g}",
                "description": (infos.get(c.file) or {}).get("description", "")}
        lines.append("\t".join(" ".join(str(vals.get(x, "")).split()) for x in cols))
    safewrite.write_text(out_dir / "candidates.tsv", "\n".join(lines) + "\n", encoding="utf-8-sig", newline="\n")
    for scheme, (ch, co) in schemes.items():
        write_table(out_dir / f"proposed_{scheme}.tsv", {k: row_for(c, len(co[k]), scheme) for k, c in ch.items()})
    ucols = ("code", "field", "source", "item", "file", "variety", "said")
    safewrite.write_text(out_dir / "tied_unverified.tsv", "\n".join(
        ["\t".join(ucols)] + ["\t".join(str(u.get(x, "")) for x in ucols) for u in unverified]) + "\n",
        encoding="utf-8-sig", newline="\n")
    safewrite.write_text(out_dir / "summary.json", json.dumps(summary, ensure_ascii=False, indent=1) + "\n")
    return summary


def summarise(cards, keys, cands, chosen, counted, schemes, unverified, infos, listed, terms) -> dict:
    halves = {f: sum(len(spoken_halves(r.get(f, ""))) for r in cards.values()) for f in FIELDS}
    with_field = {f: sum(1 for r in cards.values() if spoken_halves(r.get(f, ""))) for f in FIELDS}
    out: dict = {"date": "2026-11-07", "cards": len(cards), "cards_with_field": with_field, "halves": halves,
                 "type_terms": list(terms), "listed": {k: len(v) for k, v in listed.items()},
                 "candidate_rows": len(cands), "distinct_files": len({c.file for c in cands.values()}),
                 "refused": dict(collections.Counter(c.refusal for c in cands.values() if c.refusal)),
                 "tied_unverified": len(unverified)}
    per = {}
    for f in FIELDS:
        mine = [c for c in cands.values() if c.field == f and not c.refusal]
        by_card = collections.defaultdict(set)
        for c in mine:
            by_card[c.code] |= c.sources
        src = {s: {"cards": sum(1 for v in by_card.values() if s in v),
                   "only_this_source": sum(1 for v in by_card.values() if v == {s})}
               for s in sorted({s for v in by_card.values() for s in v})}
        ch = {k: c for k, c in chosen.items() if k[1] == f}
        cards_any = {k[0] for k in ch}
        every = sum(1 for code in cards_any
                    if all((code, f, n) in ch for n in range(1, len(spoken_halves(cards[code][f])) + 1)))
        accents_any = collections.defaultdict(set)
        for c in mine:
            accents_any[c.accent].add(c.code)
        per[f] = {
            "cards_with_a_recording": len(cards_any), "every_half": every, "halves_chosen": len(ch),
            "by_source_counting": src,
            "cards_with_accent_available": {a: len(v) for a, v in sorted(accents_any.items())},
            "uk_or_us_available": len({c.code for c in mine if c.accent in ("UK", "US")}),
            "chosen_accent": dict(collections.Counter(c.accent for c in ch.values())),
            "chosen_match": dict(collections.Counter(c.match for c in ch.values())),
            "chosen_tie": dict(collections.Counter(c.tie for c in ch.values())),
            "chosen_first_source": dict(collections.Counter(audio._first_source("+".join(sorted(c.sources)))
                                                            for c in ch.values())),
            "chosen_licence": dict(collections.Counter(c.licence for c in ch.values()).most_common()),
            "chosen_seconds": _quantiles([c.duration for c in ch.values() if c.duration is not None]),
        }
    out["per_field"] = per
    a, b = schemes["uk-first"][0], schemes["as-native"][0]
    out["orders_differ_on_halves"] = sum(1 for k in a if b.get(k) and a[k].file != b[k].file)
    out["already_in_audio_tsv"] = already_native(cards)
    return out


def _quantiles(xs: list[float]) -> dict:
    xs = sorted(xs)
    if not xs:
        return {}
    pick = lambda q: round(xs[min(len(xs) - 1, int(q * len(xs)))], 2)  # noqa: E731
    return {"n": len(xs), "min": xs[0], "median": pick(0.5), "p90": pick(0.9), "max": xs[-1]}


def already_native(cards) -> dict:
    """Halves whose English spelling is a recording `audio.tsv` already chose for an English native half."""
    try:
        native = audio.load(NATIVE_TABLE)
    except (OSError, ValueError):
        return {}
    english = {(k[0], {"placeOri": "placeEng", "capitalOri": "capitalEng"}[k[1]], audio.nfc(r["spelling"])): r["file"]
               for k, r in native.items() if r.get("language", "").strip() == "English" and r.get("file", "-") != "-"}
    out = collections.Counter()
    for code, row in cards.items():
        for f in FIELDS:
            for half in spoken_halves(row[f]):
                if (code, f, half) in english:
                    out[f] += 1
    out["english_rows_in_audio_tsv"] = len(english)
    return dict(out)


# --- the command ----------------------------------------------------------------------------------


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.audio_eng", description=__doc__.split("\n\n")[0],
                                     fromfile_prefix_chars="@")
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--measure", action="store_true", help="the sources -> reports/audio_eng/")
    what.add_argument("--select", action="store_true", help="the proposal -> assets/notes/audio_eng.tsv (after the ruling)")
    what.add_argument("--fetch", action="store_true", help="each chosen file's MP3 transcode -> --dir")
    parser.add_argument("codes", nargs="*", metavar="CODE",
                        help="--select, --fetch: narrow the run to these cards, each a live card's own code; `@FILE` "
                             "reads them from a file, one a line. Every other card's rows and files stay as they "
                             "stand. With none the run is the whole deck's")
    parser.add_argument("--offline", action="store_true", help="answer only from the caches")
    parser.add_argument("--no-wiktionary", action="store_true")
    parser.add_argument("--max-age", type=int, default=audio.LISTING_MAX_AGE_DAYS, metavar="DAYS",
                        help="--measure: list a Commons prefix or category anew where its listing on disk is older "
                             f"(default {audio.LISTING_MAX_AGE_DAYS})")
    parser.add_argument("--order", choices=sorted(ORDERS), default=RECOMMENDED_ORDER)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--table", type=datasets.resolve, default=TABLE)
    parser.add_argument("--dir", type=datasets.resolve, default=audio.AUDIO_DIR)
    parser.add_argument("--limit", type=int, default=None, help="--fetch: only the first N files (a sample)")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")

    codes = audio.narrowed(args.codes)
    if args.measure:
        if codes is not None:
            parser.error("--measure reads every card, from its caches; codes narrow --select and --fetch")
        s = measure(offline=args.offline, with_wiktionary=not args.no_wiktionary, max_age=args.max_age)
        print(json.dumps({k: s[k] for k in ("cards", "listed", "listings_made", "candidate_rows", "refused", "per_field",
                                            "orders_differ_on_halves", "already_in_audio_tsv", "requests")},
                         ensure_ascii=False, indent=1))
        return 0
    if args.select:
        proposal = REPORT_DIR / f"proposed_{args.order}.tsv"
        proposed = load(proposal)
        rows = audio.of_cards(proposed, codes)
        print(f"{len(rows)} halves in {proposal}")
        old = out_of_date(rows, load_cards(), type_terms())
        for line in old[:20]:
            print(f"  out of date: {line}", file=sys.stderr)
        existing = load(args.table)
        kept = {k: r for k, r in existing.items() if by_person(r) or (codes is not None and k[0] not in codes)}
        table = {**rows, **kept}
        tally = collections.Counter("unchanged" if existing.get(k) == r else ("changed" if k in existing else "added")
                                    for k, r in table.items())
        tally["dropped"] = sum(1 for k in existing if k not in table)
        print("table: " + ", ".join(f"{v} {k}" for k, v in sorted(tally.items())))
        if codes is not None:
            print(f"narrowed to {len(codes)} cards; their rows that would change:")
            for key in sorted(set(existing) | set(table)):
                if key[0] in codes and existing.get(key) != table.get(key):
                    print(f"  {key[0]} {key[1]} half {key[2]}: {(existing.get(key) or {}).get('file', 'no row')} -> "
                          f"{(table.get(key) or {}).get('file', 'no row')}")
            # The proposal is the whole deck's, so a narrowed run can leave it and the table apart on another card
            # (a capital two cards share, one of them outside the run): say so, every time.
            apart = sorted(k for k in set(existing) | set(proposed)
                           if k[0] not in codes and existing.get(k) != proposed.get(k)
                           and not (k in existing and by_person(existing[k])))
            if apart:
                print(f"left as they stand: {len(apart)} halves of other cards, where the proposal and the table "
                      "differ: " + ", ".join(f"{k[0]} {k[1]} {k[2]}" for k in apart[:40])
                      + (f" (+{len(apart) - 40} more)" if len(apart) > 40 else ""))
        if args.apply:
            if not RULED:
                print("refused: no ruling on English audio yet (audio_eng.RULED is empty)", file=sys.stderr)
                return 2
            if old:
                print(f"refused: {len(old)} rows of {proposal} are no live card's half any more - the cards changed "
                      "since it was measured; rerun `uv run python -m src.audio_eng --measure --offline` first",
                      file=sys.stderr)
                return 2
            write_table(args.table, table)
            print(f"wrote {args.table}")
        return 0
    rows = load(args.table)
    if not rows:
        print(f"{args.table}: no table (no ruling yet); pass --table {REPORT_DIR}/proposed_{RECOMMENDED_ORDER}.tsv "
              "and a scratch --dir for a sample")
        return 1
    if args.apply and Path(args.dir).resolve() == audio.AUDIO_DIR.resolve() and not RULED:
        print("refused: no English recording goes into data/audio/ before the ruling", file=sys.stderr)
        return 2
    rows = audio.of_cards(rows, codes)
    tally = fetch(rows, args.dir, apply=args.apply, limit=args.limit, http=EngHttp() if args.apply else None)
    print("fetch: " + ", ".join(f"{v} {k}" for k, v in sorted(tally.items())))
    return 1 if any(k.startswith("failed") for k in tally) else 0


if __name__ == "__main__":
    raise SystemExit(main())
