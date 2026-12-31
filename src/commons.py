"""Fetch the flags and emblems Wikidata names, into a staging folder, with their licences.

Wikidata's `P41` and `P94` name a Commons file for 1,418 of our codes' flags and 1,288 of
their emblems. This fetches them - but **into `data/commons/`, not `assets/media/`**, and
that boundary is the design.

`assets/media/` holds what a *person* sourced, and it is the one tree this project cannot
rebuild. A file a script downloaded because a knowledge base named it has not been looked at
by anyone, and which of them belong on a card is a judgement: Wikidata names
`Hypothetical flag of Ordino.svg` for a parish that has no flag. So fetching is mechanical
and lands in `data/`, which is exactly "anything fetched from elsewhere" and gitignored;
promoting a file into `assets/media/` stays a separate, deliberate act.

A staging folder is laid out like `assets/media/` on purpose - the same `<code>-f1.svg`
names and the same `sources.tsv` - so a build can be pointed at it with `[paths] assets`
and produce real cards to look at, without one unverified file entering the committed tree.

## Is it current? Three signals, and each catches what the others miss

Measured, and the measurement is why there are three:

- **What Wikidata's own statement says.** A statement carries a rank and can carry an end
  date. The "truthy" form, `wdt:P41`, returns only the best-ranked value and drops qualifiers,
  so reading it lets **34 flags and 9 emblems Wikidata itself dates as ended through as
  current**. The full statement is read instead. It catches 13 the
  filename cannot, several with no date in the name at all: Budapest's arms ended in 1930,
  Mosta's in 2007, Minya's flag in 2010, Astana's emblem superseded twice by its renames.
- **What the filename says.** `Hypothetical flag of Ordino.svg`, `(1952-1961)`, `(Old)`.
  The same two failures `status.usable` refuses for a political status, and two more shapes
  besides - a date connective in another language (`...Madrid hasta 1983`) and a year range
  with no brackets (`1975-1996`).
- **What Commons' own categories say.** Curated by different people again, and it catches
  three files that **pass both other signals and had reached cards**:
  Bulgan aimag's flag and emblem, filed as historical, and San Jose's flag, filed among
  special or fictional flags.

## Is it correct? Weaker, and one tempting signal is wrong

Nothing here checks that a current flag is the *right design* for the region, and nothing
mechanical can: if Wikidata and Commons both hold a wrong-but-current flag, every signal
passes it. The one tempting shape check - a flag should be an opaque rectangle - flags
three Mongolian aimag flags, and all three are correct; traditional Mongolian
flags have ribbon streamers and notched flies. So shape is not a filter here.

## Nothing is dropped silently

A region left with **no** trusted file for a role, but with candidates that were set aside,
is written to `reports/commons.json` and raised into `questions.tsv` by `--questions`. A
wrong exclusion is therefore a question somebody can overturn rather than a flag that simply
never appears. A candidate set aside *beside* a chosen one - the 1990 flag next to the
current one - raises nothing: that is history, not a gap.

## Seals, as the secondary emblem

**Ruled 2026-09-14: an official seal is included as a secondary emblem, even where a coat of arms
exists - its officialness is what counts.** Wikidata's `P158` names the seal; it is staged as
`-e2` (`emblem2`), beside whatever coat of arms stands as `-e1`, and `assets.find_layered` lets that
slot through beside a checked coat of arms in `assets/media/`. **A region whose only emblem is the
seal shows it as `emblem1`**, which `find_layered` decides after layering, since the arms it would
sit beside can be in any layer.

*Official* is judged by the signals that exist, and they are the same ones that judge a flag: a
statement that is not deprecated or ended, a filename and Commons categories that do not call the
file unofficial, proposed or historical, a licence - and, for a seal, **not a logo**
(:data:`SET_ASIDE_LOGO`): a logo is branding, not a seal. Nothing here reads a statute; a seal
Wikidata names and nothing contradicts is taken as official. Seals print the region's name more
often than arms do, which is what `src/textmask.py` is for.

**A seal that is the picture the region already shows is unstaged** (:func:`unstage_duplicate_seals`).
Of 143 seals fetched, a large share were not second emblems at all: Wikidata files
Japan's prefectural marks, Taiwan's county logos, India's state emblems and Catalonia's arms under
`P158` as well as `P94`, sometimes as another file of the same design. One picture on two cards
teaches nothing, so each staged seal is compared, as the same 24px thumbnail `reattribute` uses,
with every emblem any asset layer holds for the region, and one within `reattribute.MATCH_AT` is
removed from staging (it stays in the store).

## Licences, which the imported set never had

The 2,004 files imported from `geosiwk` carry a source URL and a blank licence and credit,
because that deck recorded the one and not the others. Commons publishes both per file, so
this fills the columns the import could not - `LicenseShortName` and `Artist` from the
`imageinfo` API, in batches. Where a page names its author some other way the credit is read
from `Attribution`, and then from the page's own template (:func:`template_credits`).
"""

from __future__ import annotations

import csv
import html
import io
import json
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

import requests

from .wikidata import ENDPOINT, USER_AGENT, current_code
from . import pace, safewrite, snapshot
from . import datasets

FILE_PAGE = "https://commons.wikimedia.org/wiki/File:"
API = "https://commons.wikimedia.org/w/api.php"
REPORT_FILE = "commons.json"
NO_SUCH_FILE = "neither Commons nor English Wikipedia holds a file of that name"

# English Wikipedia keeps its own File namespace, and the emblem parameters `infobox.py` reads
# name a file uploaded *there* often enough that it is the rule rather than the exception:
# measured 2026-09-17 over the 175 standing infobox offers, **137 have no Commons licence, and
# every one of them is an English Wikipedia local upload** - 133 non-free, 4 free. Asking
# Commons alone therefore answered "no licence" for a file that has one, and the fetch then
# 404'd on it as well, because the bytes are not on Commons either. Both facts have one cause
# and one fix: ask English Wikipedia for the file Commons does not have (:func:`local_metadata`).
EN_API = "https://en.wikipedia.org/w/api.php"
EN_FILE_PAGE = "https://en.wikipedia.org/wiki/File:"
LOCAL = "local"     # `imagerepository`: English Wikipedia's own file, not the Commons one

# A picture file's bytes come from Wikimedia's file server, at the address `api.php` gives for the file
# (ruled 2026-12-29 by Jens Nordmark (@nordmarj)), one at a time and at least
# :data:`FILE_PAUSE_SECONDS` apart (:class:`FileServer`). The wikis' pages under `/wiki/Special:` are never
# asked: robots.txt of both commons.wikimedia.org and en.wikipedia.org bars them (read 2026-12-29), and the
# file server's own bars `/wikipedia/commons/archive/`, the old versions of files. An old version is refused
# on every wiki's path.
FILE_SERVER = "upload.wikimedia.org"
BARRED_PAGE = re.compile(r"/wiki/Special(?::|%3A)", re.IGNORECASE)
OLD_VERSION = "/archive/"

# Polite rather than fast. At 0.5s Commons answered 22 of 110 files with HTTP 429. That is the service
# saying so, not a transient error, and the answer is to slow down and to honour `Retry-After` when it comes.
PAUSE_SECONDS = 1.5
TIMEOUT_SECONDS = 120
METADATA_BATCH = 50           # the API's own ceiling for titles per request
STATEMENT_BATCH = 150         # codes per SPARQL request
RETRIES = 5
BACKOFF_SECONDS = pace.BACKOFF_SECONDS        # when a 429 arrives without Retry-After
MAX_WAIT_SECONDS = pace.MAX_PAUSE_SECONDS
FILE_PAUSE_SECONDS = 4.0      # between two requests to the file server, whoever in the process asks

ROLE_SUFFIX = {"flag": "f1", "arms": "e1", "seal": "e2"}
ROLE_FIELD = {"flag": "flag1", "arms": "emblem1", "seal": "emblem2"}

PREFERRED, NORMAL, DEPRECATED = "preferred", "normal", "deprecated"

YEAR = r"(?:1[0-9]{3}|20[0-9]{2})"

# A filename that says the image is not the region's current flag or emblem.
NOT_CURRENT = re.compile(
    r"hypothetical|historic|former|proposed|unofficial|fictional|\bold\b|variant"
    # The noun as well as the participle: `Proposal for Flag of Western Sahara.svg` says `proposal`,
    # not `proposed`. Bounded by letters rather than `\b`, since a filename
    # may still carry Commons' underscores (`Proposal_for_Flag...`), where `\b` finds no edge; so
    # `Flag proposal 2.svg` and `(proposal)` match, and no longer word containing it can.
    r"|(?<![a-z])proposals?(?![a-z])"
    # A bracketed year says the picture is not current only when it *opens a range*:
    # `(1952-1961)`, `(2011-)`, `(1952-present)`. A bracketed year on its own is a
    # **version**, not a date range - the year the drawing was made or the design adopted -
    # and reading it as history sets aside 21 current pictures, among them `Flag of Cusco
    # (2021).svg`, Busan's 2023 flag,
    # Gyeonggi's 2021 emblem, three North Macedonian municipal arms and Trinidad and
    # Tobago's 2025 arms. Eleven are for a region with nothing in that role at all, and a
    # file set aside here never reaches the licence check or the offers list.
    # **A range still open to the present is current** (ruled 2026-10-19 by Jens Nordmark
    # (@nordmarj)): `(2025-)`, `(1971–present)` and Honduras' `(1949–2022, 2026–present)` pass,
    # as Laos' and Burkina Faso's current emblems do; only a range that closes on a year sets a
    # picture aside.
    rf"|\(\s*{YEAR}\s*[–-]\s*{YEAR}(?![^()]*[–-]\s*present)"   # (1952-1961)
    rf"|[–-]\s*{YEAR}\s*\)"                         # ...-2009)
    rf"|\b{YEAR}\s*[–-]\s*{YEAR}\b(?![^()]*[–-]\s*present)"   # 1975-1996, unless a later range runs to the present
    # A date connective in another language, followed by a year. Requiring the year is what
    # makes this safe: `bis` alone is ordinary German and `hasta` ordinary Spanish.
    rf"|\b(?:hasta|desde|até|jusqu'?\s*(?:en|à)?|bis|fino\s+al|tot|до)\s+{YEAR}"
    # **A file's French title counts as its English one does** (ruled 2026-12-09 by Jens Nordmark
    # (@nordmarj)): `Proposition de drapeau`, `Drapeau proposé` and `Drapeau non-officiel` say what
    # `proposed` and `unofficial` say. `proposé` is matched with its accent, which no English word
    # carries, and `proposition` only before `de` or `d'`, so a place's or a law's "Proposition 8"
    # passes; a filename may carry Commons' underscores for its spaces.
    r"|(?<![a-z])proposition[ _]+d(?:e[ _]|['’])"
    r"|(?<![a-z])proposée?s?(?![a-zà-ÿ])"
    r"|(?<![a-z])non[-_ ]officiel",
    re.IGNORECASE,
)

# A Commons category that files an image as not current. Matched on whole words: `special`
# would also match "special administrative region", so the fictional-flags category is
# caught by `fictional`.
#
# **The word has to describe the image, not a place.** Matched anywhere, the word gives 45
# set-asides over the whole download, and 15 of them are "flags of *former
# colonies* of the United Kingdom" - all six Australian states, New Zealand, Fiji, Tuvalu -
# or "coats of arms of *historical regions* of Finland". Those categories say the place was
# once a colony; they say nothing about the flag. So the word must come before the image noun,
# at most two words ahead of it ("historical provincial flags"), or be its bracketed
# qualifier ("Chatham Islands Flag (unofficial)").
#
# What this cannot catch is a category about *another* place: Denmark's flag sits in
# "historical flags of Iceland", the Netherlands' in "historical flags of Belgium". Telling
# those apart would mean matching country names in free text. Corroboration settles them
# instead - see :func:`apply_corroboration`.
#
# `proposal` is the noun beside `proposed`: in a word's own position, `Proposal flags
# of X` and `Proposals for municipality flags of East Timor 2014`, or the image noun's bracketed
# qualifier, `Flag (proposal)` - and, a noun's own order, straight after the image noun: `Flag
# proposals of X`. Still describing the image, never the place.
NOT_CURRENT_WORD = (r"(?:historical|historic|former|proposed|proposals?|fictional|defunct|obsolete|"
                    r"disused|unofficial|hypothetical)")
IMAGE_NOUN = r"(?:flags?|banners?|coats?\s+of\s+arms|emblems?|seals?|heraldry)"
NOT_CURRENT_CATEGORY = re.compile(
    rf"\b{NOT_CURRENT_WORD}\s+(?:[\w-]+\s+){{0,2}}?{IMAGE_NOUN}\b"
    rf"|\b{IMAGE_NOUN}\s*\(\s*{NOT_CURRENT_WORD}\s*\)"
    rf"|\b{IMAGE_NOUN}\s+proposals?\b",
    re.IGNORECASE,
)

SET_ASIDE_NOT_CURRENT = "the filename says it is not current"
SET_ASIDE_SEVERAL = "several candidates, none chosen by rule"
SET_ASIDE_DEPRECATED = "Wikidata ranks the statement deprecated"
SET_ASIDE_ENDED = "Wikidata gives the statement an end date"
SET_ASIDE_NOT_PREFERRED = "Wikidata marks another statement as preferred"
SET_ASIDE_CATEGORY = "Commons categorises the file as not current"
SET_ASIDE_REJECTED = "rejected after comparison with English Wikipedia's infobox"
SET_ASIDE_NO_LICENCE = "no licence on Commons and none on English Wikipedia either"
SET_ASIDE_CHOSEN_OTHER = "a person chose another file"
SET_ASIDE_LOGO = "a logo, not a seal"
SEAL_DETAIL = "seal (P158), the secondary emblem"
LOGO = re.compile(r"\blogo", re.IGNORECASE)

# **No unfree picture ships** (ruled 2026-10-20 by Jens Nordmark (@nordmarj), superseding the
# 2026-09-17 ruling that kept a non-free upload to English Wikipedia as fair use). Such a file has
# a licence and a rationale on its own file page, so it is told apart from a file no wiki licenses
# (:data:`SET_ASIDE_NO_LICENCE`), but it is set aside all the same: a free file elsewhere, a
# public-domain basis in the source country's law, or our own redraw replaces it.
FAIR_USE = "Fair use"
SET_ASIDE_NONFREE = ("a non-free upload to English Wikipedia; no unfree picture ships "
                     "(ruled 2026-10-20 by Jens Nordmark (@nordmarj))")

# **Public domain in the United States alone is not free enough**: every picture the deck ships
# is shareable (ruled 2026-10-20 by Jens Nordmark (@nordmarj)), and there is no "too simple to
# copyright" route (ruled 2026-10-21 by Jens Nordmark (@nordmarj)). English Wikipedia keeps files
# that are free only in the United States - a logo too simple to copyright there
# (`{{PD-ineligible-USonly}}`), a work published there long ago (`{{PD-US}}`) - and its licence
# record reads `PD` / `Public domain` for the first kind exactly as for a file free everywhere.
# The file page tells them apart: every tag of that kind files the page under
# :data:`US_ONLY_CATEGORY` (measured 2026-12-22 on Hong Kong's `Eastern D.svg`, `SaiKung D.svg`
# and `Yuen Long District Council logo.svg`), and `{{PD-US}}` states its terms as
# :data:`US_ONLY_TERMS`. A page that carries both a US-only tag and a free one is set aside too:
# the US-only tag is taken as stated.
US_ONLY_CATEGORY = "Category:All free in US media"
US_ONLY_TERMS = "public domain in the united states"
US_ONLY_SHORT = re.compile(r"^PD-US(?:-?only)?$", re.IGNORECASE)
SET_ASIDE_US_ONLY = ("public domain in the United States only; every picture shipped is shareable and "
                     "there is no \"too simple to copyright\" route (ruled 2026-10-20 and 2026-10-21 by "
                     "Jens Nordmark (@nordmarj))")

# `assets/notes/choices.tsv`: the file a person chose for a region's flag or emblem, over what
# Wikidata names - or one a reading put forward (`by` = `reading`), which only a person's
# choice outranks the looks with. In `assets/` because it is a ruling, and no script can rebuild one.
#
# **The two kinds are told apart by a column, never by a phrase** (ruled 2026-09-26 by Jens
# Nordmark (@nordmarj)). A phrase in `why` fails in the dangerous direction: edited out of
# a reading's row, it would silently give that row a person's standing. Nor can "the row names a
# person" be the test - seven of a person's choices predate the rule that a row names them. So `by` is
# `person` or `reading`, an empty cell or an absent column reads as `person`, and
# :func:`load_choices` returns **a person's rows only** unless asked: every path that treats a
# choice as a choice - the scan's lift, `--fetch-infobox`, `--fetch-commons`, the questions
# gather - reads a person's rows alone, and a reading's row cannot reach any of them by
# construction. A person promotes one by setting `by` to `person` and naming
# themselves in `why`, which is a visible edit git records.
CHOICES_FILE = "choices.tsv"
CHOICES_COLUMNS = ("code", "field", "file", "why", "by")
BY_PERSON, BY_READING = "person", "reading"
BY = (BY_PERSON, BY_READING)
FIELD_ROLE = {field: role for role, field in ROLE_FIELD.items()}
CHOSEN_NOTE = "chosen by a person over Wikidata's P41/P94 - see assets/notes/choices.tsv"

# `keyline` is left empty, which means a flag fetched from Commons gets one: nobody has
# looked at it on a white card, and without an edge Limon's flag reads as two stripes.
SOURCES_COLUMNS = ("file", "source", "licence", "credit", "note", "keyline")
SOURCES_NOTE = "fetched from Wikidata's P41/P94; not yet checked by a person"
SEAL_NOTE = "fetched from Wikidata's P158 (seal) as the secondary emblem; not yet checked by a person"


@dataclass(frozen=True)
class Statement:
    """One `P41` or `P94` statement, as Wikidata holds it - rank and dates included."""

    role: str                  # "flag", "arms" or "seal"
    filename: str              # the Commons filename, decoded
    rank: str = NORMAL
    start: str = ""            # ISO date, or empty
    end: str = ""


@dataclass(frozen=True)
class Candidate:
    code: str
    role: str                  # "flag" or "arms"
    filename: str              # the Commons filename, decoded
    set_aside: str = ""        # why it will not be fetched, or empty
    detail: str = ""           # the evidence: an end date, a category

    @property
    def target(self) -> str:
        """This project's name for the file: `<code>-f1.svg`, `<code>-e1.png`."""
        extension = self.filename.rsplit(".", 1)[-1].lower()
        return f"{self.code}-{ROLE_SUFFIX[self.role]}.{extension}"

    @property
    def page(self) -> str:
        return FILE_PAGE + quote(self.filename.replace(" ", "_"))


@dataclass
class Result:
    fetched: list[Candidate] = field(default_factory=list)
    set_aside: list[Candidate] = field(default_factory=list)
    failed: list[tuple[Candidate, str]] = field(default_factory=list)


def _ended(end: str, today: str) -> bool:
    """Has this end date passed? Only a well-formed `YYYY-MM-DD` is compared.

    Wikidata stores dates at varying precision and occasionally as negative years. A date
    that does not parse is treated as ended rather than ignored: the statement carries an end
    qualifier at all, and a flag somebody thought worth ending is not one to trust blind.
    """
    if not end:
        return False
    stamp = end[:10]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", stamp):
        return True
    return stamp <= today


def choose(code: str, found: list[Statement], today: str) -> list[Candidate]:
    """Every statement for one region, each either chosen or set aside with its reason.

    The order the checks run in is the order of how much each can be trusted: what Wikidata
    says about the *statement* first, then what the *filename* says, then whether anything is
    left to choose between. A preferred statement means Wikidata has already chosen, and only
    a surviving preferred one is kept.
    """
    out: list[Candidate] = []
    for role in ("flag", "arms", "seal"):
        pool = [s for s in found if s.role == role and s.filename]
        live: list[Statement] = []
        for s in pool:
            if s.rank == DEPRECATED:
                out.append(Candidate(code, role, s.filename, SET_ASIDE_DEPRECATED))
            elif _ended(s.end, today):
                out.append(Candidate(code, role, s.filename, SET_ASIDE_ENDED, s.end[:10]))
            elif NOT_CURRENT.search(s.filename):
                out.append(Candidate(code, role, s.filename, SET_ASIDE_NOT_CURRENT))
            elif role == "seal" and LOGO.search(s.filename):
                out.append(Candidate(code, role, s.filename, SET_ASIDE_LOGO))
            else:
                live.append(s)
        if any(s.rank == PREFERRED for s in live):
            for s in live:
                if s.rank != PREFERRED:
                    out.append(Candidate(code, role, s.filename, SET_ASIDE_NOT_PREFERRED))
            live = [s for s in live if s.rank == PREFERRED]
        # One image can be stated twice, with and without a qualifier.
        names = list(dict.fromkeys(s.filename for s in live))
        if len(names) == 1:
            out.append(Candidate(code, role, names[0]))
        elif len(names) > 1:
            out.extend(Candidate(code, role, n, SET_ASIDE_SEVERAL) for n in names)
    return out


def candidates(records, codes, statements=None, today: str = "9999-12-31") -> list[Candidate]:
    """Choose per region, from full statements where they were pulled.

    ``records`` maps our code to a Wikidata record carrying bare ``flag`` and ``arms``
    filenames; ``statements`` maps our code to full :class:`Statement` lists. A code with
    statements is judged on them. A code with only a record is judged on its filenames as
    undated, normal-rank statements - which is exactly what the truthy pull knows, so a
    missing statement pull degrades to a judgement on the filenames rather than to nothing.
    """
    out: list[Candidate] = []
    for code in codes:
        if statements is not None and code in statements:
            found = statements[code]
        else:
            record = records.get(code)
            if record is None:
                continue
            found = [Statement(role, unquote(str(n)).strip())
                     for role in ("flag", "arms")
                     for n in getattr(record, role, ()) if str(n).strip()]
        out.extend(choose(code, found, today))
    return out


# Each branch binds its own statement, rank and file, and all string handling happens in
# Python. Doing `REPLACE` on the rank and file inside SPARQL, after a UNION, makes the query
# service time out (504) on a batch of just four country codes - the shape, not the size,
# because the planner cannot bind the item before scanning statements.
STATEMENT_QUERY = """
SELECT ?code ?role ?f ?rank ?start ?end WHERE {{
  VALUES ?code {{ {values} }}
  ?item wdt:{idprop} ?code .
  {current}
  {{ ?item p:P41 ?st . ?st ps:P41 ?f ; wikibase:rank ?rank . BIND("flag" AS ?role) }}
  UNION
  {{ ?item p:P94 ?st . ?st ps:P94 ?f ; wikibase:rank ?rank . BIND("arms" AS ?role) }}
  UNION
  {{ ?item p:P158 ?st . ?st ps:P158 ?f ; wikibase:rank ?rank . BIND("seal" AS ?role) }}
  OPTIONAL {{ ?st pq:P580 ?start }}
  OPTIONAL {{ ?st pq:P582 ?end }}
}}
"""


def _rank(iri: str) -> str:
    """`http://wikiba.se/ontology#PreferredRank` -> `preferred`."""
    name = iri.rsplit("#", 1)[-1].removesuffix("Rank").lower()
    return name if name in (PREFERRED, NORMAL, DEPRECATED) else NORMAL


def statements(keys: dict[str, str], idprop: str,
               session: requests.Session | None = None) -> dict[str, list[Statement]]:
    """``our code -> every flag and emblem statement``, rank and dates included.

    ``keys`` maps our code to the code Wikidata knows it by, and ``idprop`` is the property
    that code lives in - `P298` for a country, `P300` for a subdivision.
    """
    http = session or requests.Session()
    back = {external: ours for ours, external in keys.items()}
    externals = sorted(back)
    out: dict[str, list[Statement]] = {}
    for start in range(0, len(externals), STATEMENT_BATCH):
        batch = externals[start:start + STATEMENT_BATCH]
        from .wikidata import ITEM, by_item

        values = " ".join(f"wd:{c}" if idprop == ITEM else f'"{c}"' for c in batch)
        body = by_item(STATEMENT_QUERY.replace("?item wdt:{idprop} ?code .", "?item wdt:{prop} ?code ."), idprop).format(
            values=values, prop=idprop, idprop=idprop, current=current_code(idprop))
        response = _get(http, ENDPOINT, params={"query": body, "format": "json"},
                        accept="application/sparql-results+json")
        for row in response.json()["results"]["bindings"]:
            ours = back.get(row["code"]["value"])
            if ours is None:
                continue
            out.setdefault(ours, []).append(Statement(
                role=row["role"]["value"],
                filename=unquote(row["f"]["value"].rsplit("/", 1)[-1]).strip(),
                rank=_rank(row["rank"]["value"]),
                start=row.get("start", {}).get("value", ""),
                end=row.get("end", {}).get("value", ""),
            ))
        time.sleep(PAUSE_SECONDS)
    return out


# The same statements read from each region's own item, through Wikidata's `api.php`
# (`wbgetentities`): the route for a run that may not ask the query service, and the one a card
# joined on its item rather than on a code needs anyway. The join is the item the Wikidata report
# already holds for the code, never a name.
WIKIDATA_API = "https://www.wikidata.org/w/api.php"
ENTITY_BATCH = 50             # wbgetentities' ceiling for ids per request
STATEMENT_ROLES = {"P41": "flag", "P94": "arms", "P158": "seal"}
START_QUALIFIER, END_QUALIFIER = "P580", "P582"


def _qualifier_time(claim: dict, prop: str) -> str:
    """One date qualifier of a claim as :func:`_ended` reads it: ``YYYY-MM-DD...``, or empty.

    `somevalue` (a date exists and is unknown) is returned as a word that is no date, which
    `_ended` takes as ended, exactly as it takes the blank node the query service answers with;
    `novalue` (there is no such date) is empty, as an unbound variable is there.
    """
    for snak in claim.get("qualifiers", {}).get(prop, []):
        if snak.get("snaktype") == "somevalue":
            return "unknown"
        value = (snak.get("datavalue") or {}).get("value")
        if isinstance(value, dict) and value.get("time"):
            return str(value["time"]).lstrip("+")
    return ""


def entity_statements(entity: dict) -> list[Statement]:
    """Every flag, arms and seal statement of one `wbgetentities` entity, rank and dates included."""
    out: list[Statement] = []
    for prop, role in STATEMENT_ROLES.items():
        for claim in (entity.get("claims") or {}).get(prop, []):
            name = ((claim.get("mainsnak") or {}).get("datavalue") or {}).get("value")
            if not isinstance(name, str) or not name.strip():
                continue          # `somevalue` or `novalue`: no file is named
            rank = claim.get("rank", NORMAL)
            # The API gives the filename itself, not a URL: nothing to decode.
            out.append(Statement(role=role, filename=name.strip(),
                                 rank=rank if rank in (PREFERRED, NORMAL, DEPRECATED) else NORMAL,
                                 start=_qualifier_time(claim, START_QUALIFIER),
                                 end=_qualifier_time(claim, END_QUALIFIER)))
    return out


def read_entities(items, props: str, session: requests.Session | None = None) -> dict[str, dict]:
    """``Q-id -> its entity`` through `api.php`'s `wbgetentities`, :data:`ENTITY_BATCH` items a request,
    one request at a time. A redirected item is read at its target; a missing one is left out."""
    http = session or requests.Session()
    wanted = sorted({str(q) for q in items if str(q).startswith("Q")})
    entities: dict[str, dict] = {}
    for start in range(0, len(wanted), ENTITY_BATCH):
        batch = wanted[start:start + ENTITY_BATCH]
        answer = _get(http, WIKIDATA_API, params={
            "action": "wbgetentities", "ids": "|".join(batch), "props": props,
            "format": "json", "maxlag": 5}).json()
        if "error" in answer:
            error = answer["error"]
            raise RuntimeError(f"wbgetentities: {error.get('code')}: {str(error.get('info', ''))[:200]}")
        found = answer.get("entities", {})
        redirects = {e["redirects"]["from"]: key for key, e in found.items() if "redirects" in e}
        for asked in batch:
            entity = found.get(redirects.get(asked, asked))
            if entity is not None and "missing" not in entity:
                entities[asked] = entity
        time.sleep(PAUSE_SECONDS)
    return entities


def item_statements(items: dict[str, tuple[str, ...]],
                    session: requests.Session | None = None) -> dict[str, list[Statement]]:
    """``our code -> every flag and emblem statement`` of the items joined to it, through `api.php`.

    ``items`` maps our code to its Wikidata item ids. One request per :data:`ENTITY_BATCH` items,
    one at a time; a redirected item is read at its target. A code none of whose items the API
    answers for is left out, so :func:`candidates` judges it on its record's filenames instead
    of on nothing.
    """
    entities = read_entities({q for found in items.values() for q in found}, "claims", session)
    out: dict[str, list[Statement]] = {}
    for code, found in items.items():
        read = [entities[q] for q in found if q in entities]
        if read:
            out[code] = [s for entity in read for s in entity_statements(entity)]
    return out


def categories(filenames, session: requests.Session | None = None) -> dict[str, list[str]]:
    """``filename -> its Commons categories``, in batches."""
    http = session or requests.Session()
    out: dict[str, list[str]] = {}
    names = list(dict.fromkeys(filenames))
    for start in range(0, len(names), METADATA_BATCH):
        batch = names[start:start + METADATA_BATCH]
        response = _get(http, API, params={
            "action": "query", "format": "json", "prop": "categories", "cllimit": "max",
            "clshow": "!hidden", "titles": "|".join("File:" + n for n in batch),
        })
        payload = response.json().get("query", {})
        normalised = {n["to"]: n["from"] for n in payload.get("normalized", [])}
        for page in payload.get("pages", {}).values():
            title = page.get("title", "")
            original = normalised.get(title, title).removeprefix("File:")
            out[original] = [c["title"].removeprefix("Category:")
                             for c in page.get("categories", [])]
        time.sleep(PAUSE_SECONDS)
    return out


def apply_categories(found: list[Candidate], cats: dict[str, list[str]]) -> list[Candidate]:
    """Set aside a chosen file its Commons categories file as not current."""
    out: list[Candidate] = []
    for c in found:
        if not c.set_aside:
            hits = [name for name in cats.get(c.filename, ())
                    if NOT_CURRENT_CATEGORY.search(name)]
            if hits:
                c = Candidate(c.code, c.role, c.filename, SET_ASIDE_CATEGORY, hits[0])
        out.append(c)
    return out


def apply_corroboration(found: list[Candidate], shown, canonical=None) -> list[Candidate]:
    """Take back a category set-aside where English Wikipedia's infobox shows the same file.

    ``shown`` is ``(code, role, filename)`` for every region whose infobox shows a file the
    fetch set aside - ``infobox.OFFERS_REJECTED`` in `reports/infobox.json`. ``canonical`` maps a
    filename to where Commons redirects it, applied to both sides: Mendoza's infobox names
    `Flag of Mendoza Province, Argentina.svg`, which redirects to the file Wikidata names.

    Then Wikidata names the file and Wikipedia shows it - two sources maintained by different
    editors - against one Commons category. That is the capitals rule, agreement of two
    independent sources, and it wins.

    Only a *category* set-aside is taken back. A deprecated rank, an end date or a dated
    filename is a statement about the file itself; a category is often a statement about
    something else - Denmark's flag in "historical flags of Iceland", the UK's in "historical
    national flags of Canada". Nor is a choice between several candidates, where the infobox
    agreeing with one of them is a reading a person should confirm.
    """
    from .infobox import normalise

    canonical = canonical or {}

    def canon(name):
        name = normalise(name)
        return canonical.get(name, name)

    shown = {(code, role, canon(name)) for code, role, name in shown}
    out: list[Candidate] = []
    for c in found:
        if (c.set_aside == SET_ASIDE_CATEGORY
                and (c.code, c.role, canon(c.filename)) in shown):
            c = Candidate(c.code, c.role, c.filename)
        out.append(c)
    return out


class ChoicesError(ValueError):
    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__(f"{len(problems)} problem(s) in {CHOICES_FILE}: " + "; ".join(problems))


def load_choices(path: Path | None, by: str | None = BY_PERSON
                 ) -> dict[tuple[str, str], tuple[str, str]]:
    """``(code, role) -> (filename, why)``, reporting every problem at once. No file is none.

    ``by`` picks whose rows: a person's by default (:data:`CHOICES_COLUMNS`), ``reading`` for a
    reading's, ``None`` for both. Every row is checked whichever is asked for, and **one row per
    cell holds across both kinds** - a reading's choice beside a person's would be two answers.
    """
    if path is None or not Path(path).exists():
        return {}
    out: dict[tuple[str, str], tuple[str, str]] = {}
    whose: dict[tuple[str, str], str] = {}
    problems: list[str] = []
    rows = csv.DictReader(io.open(path, encoding="utf-8-sig", newline=""), delimiter="\t")
    for number, row in enumerate(rows, start=2):
        code, field_name = (row.get("code") or "").strip(), (row.get("field") or "").strip()
        filename = unquote((row.get("file") or "").strip()).replace("_", " ")
        kind = (row.get("by") or "").strip() or BY_PERSON
        if not code and not filename:
            continue
        if kind not in BY:
            problems.append(f"line {number}: by {kind!r} is not one of {', '.join(BY)} "
                            f"(empty reads as {BY_PERSON})")
            continue
        if field_name not in FIELD_ROLE:
            problems.append(f"line {number}: field {field_name!r} is not one of "
                            f"{sorted(FIELD_ROLE)} - only the first flag, the arms and the seal are fetched")
            continue
        if kind == BY_READING and field_name == "emblem2":
            problems.append(f"line {number}: a reading's choice on emblem2 - a seal beside existing "
                            f"arms stays a person's choice; rule on `emblem1`")
            continue
        if not filename:
            problems.append(f"line {number}: no file")
            continue
        key = (code, FIELD_ROLE[field_name])
        if key in out:
            problems.append(f"line {number}: {code} {field_name} is chosen twice")
            continue
        out[key] = (filename, (row.get("why") or "").strip())
        whose[key] = kind
    if problems:
        raise ChoicesError(problems)
    return {key: value for key, value in out.items() if by is None or whose[key] == by}


def choices_by(path: Path | None) -> dict[tuple[str, str], tuple[str, str]]:
    """``(code, role) -> (filename, by)`` over both kinds - what the reading applier checks a
    new row against, since one row per cell holds across both."""
    person = load_choices(path)
    return {key: (value[0], BY_PERSON if key in person else BY_READING)
            for key, value in load_choices(path, by=None).items()}


def add_choices(path: Path, rows: list[dict]) -> int:
    """Append rows to `choices.tsv`; never rewrite one. Returns rows added.

    A file written before the `by` column existed gains it, empty on every earlier row - which
    reads as `person`, so no existing row changes its standing. A row for a cell the file
    already holds is refused with every other problem, as :func:`load_choices` would refuse it.
    """
    path = Path(path)
    header: list[str] = list(CHOICES_COLUMNS)
    existing: list[list[str]] = []
    if path.exists():
        with io.open(path, encoding="utf-8-sig", newline="") as handle:
            table = list(csv.reader(handle, delimiter="\t"))
        if table:
            header, existing = [h.strip() for h in table[0]], table[1:]
    held = set(load_choices(path, by=None))
    clash = [f"{r['code']} {r['field']}" for r in rows
             if (r["code"], FIELD_ROLE[r["field"]]) in held]
    if clash:
        raise ChoicesError([f"{c} already has a row" for c in clash])
    if "by" not in header:
        header = header + ["by"]
        existing = [row + [""] * (len(header) - len(row)) for row in existing]
    with safewrite.text_file(path, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(existing)
        writer.writerows([[str(r.get(name, "")) for name in header] for r in rows])
    return len(rows)


def apply_choices(found: list[Candidate], choices, codes, rejected=()) -> list[Candidate]:
    """Put the file a person chose in place of whatever Wikidata named for that cell.

    A person's choice outranks every mechanical signal - that is what makes it a choice - so
    the chosen file is staged even where a category or an end date would have set it aside,
    and every other candidate for the cell is set aside as not chosen. It still passes the
    licence check afterwards: choosing a file does not give it a licence.

    **The one thing it does not outrank is a `reject`**, which is the same person saying never
    again. ``rejected`` is :func:`src.infobox.rejected_files`: a chosen file already set
    aside by :func:`apply_rejections` stays set aside, and a chosen file Wikidata does not name -
    which no check has seen - is held to the same table. Otherwise a rejection recorded after
    the choice would be erased by it, and the next fetch would download the file back.

    Quebec is a case: Wikidata and Wikipedia both name an unlicensed file with an open
    deletion request, and a public-domain file of the same drawing exists.
    """
    from .infobox import normalise

    scope = set(codes)
    rejected = set(rejected)
    out: list[Candidate] = []
    placed: set[tuple[str, str]] = set()
    for c in found:
        choice = choices.get((c.code, c.role))
        if choice is None:
            out.append(c)
        elif normalise(c.filename) == normalise(choice[0]):
            out.append(c if c.set_aside == SET_ASIDE_REJECTED
                       else Candidate(c.code, c.role, c.filename))
            placed.add((c.code, c.role))
        else:
            out.append(Candidate(c.code, c.role, c.filename, SET_ASIDE_CHOSEN_OTHER, choice[0]))
    for (code, role), (filename, _) in sorted(choices.items()):
        if code in scope and (code, role) not in placed:
            out.append(Candidate(code, role, filename))
    return apply_rejections(out, rejected)


def choose_offered(found: list[Candidate], choices) -> list[Candidate]:
    """`--fetch-infobox`'s form of :func:`apply_choices`: a person's choice for a cell outranks
    the filename checks :func:`choose` has just run on an offered file, and sets aside any other
    file offered for that cell - **but never re-admits a file ruled `reject`**. The offers
    list may be older than the rejection, and the choice may be older still."""
    from .infobox import normalise

    out: list[Candidate] = []
    for c in found:
        choice = choices.get((c.code, c.role))
        if not choice or c.set_aside == SET_ASIDE_REJECTED:
            out.append(c)
        elif normalise(choice[0]) == normalise(c.filename):
            out.append(Candidate(c.code, c.role, c.filename))
        else:
            out.append(Candidate(c.code, c.role, c.filename, SET_ASIDE_CHOSEN_OTHER, choice[0]))
    return out


def apply_licences(found: list[Candidate], licences) -> list[Candidate]:
    """Set aside a chosen file no wiki publishes a licence for, and a non-free one.

    ``licences`` is :func:`metadata` over the chosen files. Read only *after* downloading, as a
    column to fill, licences would let an unlicensed file through - Quebec's `Coat of arms of
    Quebec (without crown).svg`. Its page carries no licence
    template at all and has an open deletion request, while Wikidata and Wikipedia both name it,
    so every other signal passed it. An image with no licence cannot ship, so it is not
    staged; the region becomes a gap question, and choosing a licensed version is a ruling.

    **A non-free upload to English Wikipedia** has a licence (:data:`FAIR_USE`) and a rationale on
    its own file page, which :func:`metadata` reads, so it is set aside with its own reason
    (:data:`SET_ASIDE_NONFREE`): no unfree picture ships (ruled 2026-10-20 by Jens Nordmark (@nordmarj)).
    **A file free in the United States alone** (:func:`is_us_only`) is set aside likewise
    (:data:`SET_ASIDE_US_ONLY`), with the evidence as its detail.
    """
    out: list[Candidate] = []
    for c in found:
        meta = licences.get(c.filename, {})
        if not c.set_aside and not meta.get("licence"):
            credit = meta.get("credit", "")
            c = Candidate(c.code, c.role, c.filename, SET_ASIDE_NO_LICENCE,
                          f"credited to {credit}" if credit else "")
        elif not c.set_aside and is_unfree(meta):
            c = Candidate(c.code, c.role, c.filename, SET_ASIDE_NONFREE, meta.get("licence", ""))
        elif not c.set_aside and is_us_only(meta):
            c = Candidate(c.code, c.role, c.filename, SET_ASIDE_US_ONLY, is_us_only(meta))
        out.append(c)
    return out


def is_unfree(meta) -> bool:
    """Whether a file's licence record says it is not free: English Wikipedia's ``NonFree`` flag,
    or a licence written `Fair use`."""
    meta = meta or {}
    return bool(meta.get("nonfree")) or meta.get("licence", "").strip().lower() == FAIR_USE.lower()


def is_us_only(meta) -> str:
    """Why a file's licence record says it is free in the United States alone, or ``""``.

    Three signs, any one enough: the file page is filed under :data:`US_ONLY_CATEGORY`
    (``us_only``, which :func:`local_metadata` reads for English Wikipedia's own uploads), the licence's short
    name is `PD-US` or `PD-USonly`, or its terms read `Public domain in the United States`.
    """
    meta = meta or {}
    licence = str(meta.get("licence", "")).strip()
    terms = _clean(str(meta.get("terms", ""))).strip().lower()
    if meta.get("us_only"):
        return f"the file page is in {US_ONLY_CATEGORY}"
    if US_ONLY_SHORT.match(licence):
        return f"licence {licence}"
    if terms == US_ONLY_TERMS:
        return "licence terms: Public domain in the United States"
    return ""


def apply_rejections(found: list[Candidate], rejected) -> list[Candidate]:
    """Set aside a chosen file the infobox comparison already rejected.

    ``rejected`` is ``infobox.rejected_files(staging)`` - ``(code, role, filename)``. Without
    this a rerun of the fetch would choose the rejected file again and download it back, and
    rejecting retroactively would last only until the next fetch.
    """
    from .infobox import normalise

    out: list[Candidate] = []
    for c in found:
        if not c.set_aside and (c.code, c.role, normalise(c.filename)) in rejected:
            c = Candidate(c.code, c.role, c.filename, SET_ASIDE_REJECTED)
        out.append(c)
    return out


def apply_seals(found: list[Candidate]) -> list[Candidate]:
    """Mark every seal still standing as the secondary emblem - beside a coat of arms or not.

    Run last, after every check, so the note on its attribution row can say what it is.
    """
    return [Candidate(c.code, c.role, c.filename, "", SEAL_DETAIL) if c.role == "seal" and not c.set_aside else c
            for c in found]


def unstage_duplicate_seals(directory: Path, layers, dry_run: bool = False) -> list[tuple[str, str, float]]:
    """Remove every staged `-e2` seal whose picture matches an emblem the region already has.

    ``layers`` are the asset folders a build reads, in order. Returns ``(staged file, the emblem
    it matched, distance)`` for each removal; its attribution row goes too, and the store keeps it.
    A second emblem a person staged or chose (:func:`staged_by_hand`, :data:`CHOSEN_NOTE`) is theirs
    and stays. With ``dry_run`` the matches are returned and nothing is removed.
    """
    from .assets import find, load_attribution
    from .reattribute import MATCH_AT, distance, open_any, thumbnail

    directory = Path(directory)
    spared = staged_by_hand(directory) | {
        name for name, row in load_attribution_rows(directory).items()
        if (row.get("note") or "").startswith(CHOSEN_NOTE)}
    removed = []
    for seal in sorted(directory.glob("*-e2.*")):
        code = code_of(seal.name)
        if not code or seal.suffix.lower() == ".tsv" or seal.name in spared:
            continue
        image = open_any(seal)
        if image is None:
            continue
        mine = thumbnail(image)
        best = None
        for folder in layers:
            for role, ordinal, other in find(folder, code):
                if role != "emblem" or Path(other).resolve() == seal.resolve():
                    continue
                picture = open_any(other)
                if picture is None:
                    continue
                d = distance(mine, thumbnail(picture))
                if best is None or d < best[1]:
                    best = (other, d)
        if best is not None and best[1] <= MATCH_AT:
            if not dry_run:
                seal.unlink()
            removed.append((seal.name, str(best[0]), round(best[1], 1)))
    if removed and not dry_run:
        path = directory / "sources.tsv"
        gone = {name for name, _, _ in removed}
        rows = list(csv.reader(io.open(path, encoding="utf-8-sig"), delimiter="\t"))
        with safewrite.text_file(path, encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
            writer.writerows([rows[0]] + [r for r in rows[1:] if r and r[0] not in gone])
    return removed


def gaps(found: list[Candidate]) -> list[tuple[str, str, list[Candidate]]]:
    """``(code, role, set-aside candidates)`` wherever nothing was chosen for that role.

    The queue for a person. A candidate set aside beside a chosen one is history, not a gap, and
    neither is a region without a seal: most regions have none, and nobody need ask.
    """
    chosen = {(c.code, c.role) for c in found if not c.set_aside}
    grouped: dict[tuple[str, str], list[Candidate]] = {}
    for c in found:
        if c.role == "seal":
            continue
        if c.set_aside and (c.code, c.role) not in chosen:
            grouped.setdefault((c.code, c.role), []).append(c)
    return [(code, role, items) for (code, role), items in sorted(grouped.items())]


def _clean(text: str) -> str:
    """Commons returns credit as HTML. A TSV cell wants one line of plain text.

    Text the page hides is not part of it: `{{Unknown|author}}` answers
    ``Unknown author<span style="display: none;">Unknown author</span>``, which read
    "Unknown author Unknown author" on 261 rows (measured 2026-12-17).

    A talk-page signature pasted as the author (``~~~~``) is the user, not the signature: Croatian
    recordings by User:Aradic-es answered ``Añtó| Àntó ( talk ) 10:10, 2 March 2010 (UTC)``.
    The user link's label is kept, after its last ``|`` (a label with a pipe in it is the
    signature's own markup slip), with the account where the two differ: ``Àntó (User:Aradic-es)``.
    Text already cleaned keeps the label alone, since the account went with the markup.
    """
    text = _SIGNATURE_HTML.sub(_signed, str(text or ""))
    text = re.sub(r"<(\w+)\b[^>]*\bstyle\s*=\s*\"[^\"]*display\s*:\s*none[^\"]*\"[^>]*>.*?</\1\s*>", " ",
                  text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", html.unescape(text)).strip()
    return _SIGNATURE_TEXT.sub(lambda m: m.group(1), text).strip()


_TIMESTAMP = r"\d{1,2}:\d{2},\s*\d{1,2}\s+[A-Za-z]+\s+\d{4}\s*\(UTC\)"
_SIGNATURE_HTML = re.compile(
    r'<a\b[^>]*?\btitle="User:([^"]+)"[^>]*>((?:(?!</a>).)*)</a>\s*\(\s*<a\b[^>]*?\btitle="User talk:[^"]*"[^>]*>(?:(?!</a>).)*</a>'
    r'(?:\s*(?:·|&#183;|&middot;)\s*<a\b[^>]*>(?:(?!</a>).)*</a>)*\s*\)\s*(?:' + _TIMESTAMP + ")?",
    re.DOTALL | re.IGNORECASE)
_SIGNATURE_TEXT = re.compile(
    r"(?:[^|;,()]*\|\s*)?([^|;,()]*?)\s*\(\s*talk(?:\s*·\s*contribs)?\s*\)\s*(?:" + _TIMESTAMP + ")?",
    re.IGNORECASE)


def _signed(found) -> str:
    account = re.sub(r"\s*\(page does not exist\)$", "", html.unescape(found.group(1)).strip())   # a red link
    label = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", found.group(2)))).split("|")[-1].strip()
    if not label or label.replace("_", " ") == account.replace("_", " "):
        return f" {account} "
    return f" {label} (User:{account}) "


def signature_text(text: str) -> bool:
    """Whether cleaned text still holds a talk-page signature (its user link lost with the markup)."""
    return bool(_SIGNATURE_TEXT.search(str(text or "")))


# --- the author, where the API's `Artist` is silent --------------------------------------------
#
# `extmetadata.Artist` is the author cell of `{{Information}}` and nothing else. A page that
# states its author another way answers no `Artist` at all, and the credit cell stayed empty for
# a file whose page names its author in plain sight - measured 2026-12-11 on 26 staged files:
# a coat of arms described with `{{COAInformation |artist=}}` (Corrèze's `{{U|Spedona}}`), and a
# page with no information template whose licence template names the author, which the API
# reports as `Attribution` (`{{Willtroncreated}}`: `Willtron`). So the credit is read in that
# order - `Artist`, `Attribution`, the template's own cell - and the page's wikitext is asked for
# only for the files the first two were silent on.

CREDIT_KEYS = ("Artist", "Attribution")
CREDIT_FILTER = "|".join(CREDIT_KEYS)
# template (lower case) -> the cell naming the author. `{{Information}}`'s is the one `Artist`
# reads; it is read here only for a page whose `Artist` was silent or template text (below).
# `{{COAInformation}}` is also met with `|author=` (Bergamo's and Lecco's arms).
AUTHOR_CELLS = {"coainformation": ("artist", "author"), "information": ("author",)}
USER_TEMPLATES = ("u", "uwt")                   # `{{U|name}}`, `{{U|name|label}}`: a link to a user
_USER_PREFIX = re.compile(r"^:?(?:[a-z-]+:)*user:", re.IGNORECASE)

# --- template text is not an author --------------------------------------------------------------
#
# `Artist` is the author cell as the page renders it, and an author cell often holds more than
# the author: a derived-from notice (`{{Attrib}}`, `{{attribSVG}}`), a tool badge (`{{Created with
# Inkscape}}`, `{{Valid SVG}}`), even a licence or `{{Insignia}}` tag. Their text then came back as
# the credit - measured 2026-12-17 over the 5,055 files the checked and Commons layers cite: 43
# rows credited "This vector image includes elements that have been taken or adapted from this
# file:", the derived-from notice alone, with the author the same cell names lost (Hamburg's flag:
# `{{U|MaxxL}}; reworking {{U|Perhelion}} {{attribSVG|...}}` answers only the notice). So a credit
# carrying such text is read again from the page's own author cell, those templates dropped; where
# the cell gives nothing, what is left of `Artist` once the text is cut out stands.

TEMPLATE_TEXT = re.compile("|".join([
    # the derived-from notices, `part=` naming what was taken in place of "elements"
    r"This (?:[\w-]+ ){0,4}includes .{0,300}? that have been taken or adapted from (?:this|these) [\w ]{1,40}?\s*:",
    r"This (?:[\w-]+ ){0,4}includes elements from (?:this|these) [\w ]{1,40}?\s*:",
    # the tool and validity badges
    r"(?:\bi\s+)?The source code of (?:this|the previous) SVG (?:is|was) (?:valid|invalid)[^.]*\.",
    r"The SVG code is valid\s*\.",
    r"This (?:W3C-\w+ )?(?:vector|raster) image was created with [^.]*?\.(?=\s|$)",
    r"This flag was created with [^.]*?\.(?=\s|$)",
    # a licence or insignia tag inside the author cell: its text runs to the end
    r"(?:Public domain Public domain false false )?This work has been released into the public domain .*",
    r"Insignia This image shows a flag .*",
    r"I, the copyright holder of this work, hereby publish it .*",
    r"This work (?:is in the public domain in|created by the) .*",
    r"This logo image consists only of simple geometric shapes .*",
    r"Comment – This license tag .*",
]), re.DOTALL)

# Templates that stand in an author cell and name no author (lower case; a name ending in a
# space or "-" is a prefix): derived-from notices, tool badges, licence and insignia tags.
NOT_AUTHOR_TEMPLATES = (
    "attrib", "attribsvg", "derived from", "extracted from", "image extracted",
    "created with ", "inkscape", "inkscape-hand", "adobe illustrator", "illustrator",
    "validsvg", "valid svg", "invalidsvg", "invalid svg", "handsvg", "simplsvg",
    "attribs", "igen", "image generation", "insignia", "coa blazon", "self",
    "pd-", "cc-", "gfdl", "clear",
)
# A host is not an author: `{{self|...|attribution=Wikimedia Commons}}` answers it as `Attribution`.
HOSTS = {"wikimedia commons", "commons", "wikipedia", "wikimedia"}


def template_text(value: str) -> bool:
    """Whether a credit carries text a template printed rather than an author's name."""
    return bool(TEMPLATE_TEXT.search(_clean(value)))


def _without_template_text(value: str) -> str:
    return re.sub(r"\s+", " ", TEMPLATE_TEXT.sub(" ", _clean(value))).strip(" ;,")


def credit_of(meta: dict) -> str:
    """The author an `extmetadata` answer names: its `Artist`, else its `Attribution`.

    Template text is cut out (:data:`TEMPLATE_TEXT`), and a host's name is no author; whether the
    page must be read for the author instead is :func:`needs_page`.
    """
    for key in CREDIT_KEYS:
        raw = (meta.get(key) or {}).get("value", "")
        value = _without_template_text(raw)
        if not value:
            # `{{PD-self}}` standing in the author cell still names the author in its text.
            released = _RELEASED_BY.search(_clean(raw))
            value = released.group(1).strip() if released else ""
        if value and value.lower() not in HOSTS:
            return value
    return ""


_RELEASED_BY = re.compile(r"released into the public domain by its author, (.+?)\s*\.(?:\s|$)")


def needs_page(meta: dict) -> bool:
    """Whether the author must be read from the file page: no credit, or one with template text in it."""
    for key in CREDIT_KEYS:
        raw = (meta.get(key) or {}).get("value", "")
        if template_text(raw):
            return True
        value = _clean(raw)
        if value and value.lower() not in HOSTS:
            return False
    return True


def _split_top(text: str) -> list[str]:
    """``text`` cut at every ``|`` that is not inside a nested template or link."""
    parts, depth, start, i = [], 0, 0, 0
    while i < len(text):
        pair = text[i:i + 2]
        if pair in ("{{", "[["):
            depth, i = depth + 1, i + 2
            continue
        if pair in ("}}", "]]"):
            depth, i = max(depth - 1, 0), i + 2
            continue
        if text[i] == "|" and depth == 0:
            parts.append(text[start:i])
            start = i + 1
        i += 1
    parts.append(text[start:])
    return parts


def _template_body(wikitext: str, start: int) -> str:
    """What stands between the ``{{`` at ``start`` and the ``}}`` that closes it."""
    depth, i = 0, start
    while i < len(wikitext):
        pair = wikitext[i:i + 2]
        if pair == "{{":
            depth, i = depth + 1, i + 2
        elif pair == "}}":
            depth, i = depth - 1, i + 2
            if depth == 0:
                return wikitext[start + 2:i - 2]
        else:
            i += 1
    return wikitext[start + 2:]            # never closed: read what there is


def author_cell(wikitext: str) -> str:
    """The author cell of a file page's own template (:data:`AUTHOR_CELLS`), as wikitext, or ``""``."""
    text = re.sub(r"<!--.*?-->", "", str(wikitext or ""), flags=re.DOTALL)
    for found in re.finditer(r"\{\{\s*([^|{}\n]+?)\s*(?=\||\}\})", text):
        cells = AUTHOR_CELLS.get(found.group(1).replace("_", " ").lower())
        if cells is None:
            continue
        values = {}
        for part in _split_top(_template_body(text, found.start()))[1:]:
            name, equals, value = part.partition("=")
            if equals and value.strip():
                values.setdefault(name.strip().lower(), value.strip())
        for cell in cells:
            if cell in values:
                return values[cell]
    return ""


def _not_author(name: str) -> bool:
    name = name.replace("_", " ").strip().lower()
    return any(name.startswith(t) if t.endswith((" ", "-")) else name == t for t in NOT_AUTHOR_TEMPLATES)


def author_text(cell: str) -> str:
    """An author cell without the templates that name no author (:data:`NOT_AUTHOR_TEMPLATES`).

    What the cell lists on separate lines or behind ``<br>`` is joined with "; ", so two names do
    not run into one: ``{{U|A}}<br />{{Attrib|x.svg|by=B}}`` is ``{{U|A}}``.
    """
    text = re.sub(r"<ref\b[^>]*/>|<ref\b.*?</ref\s*>", " ", str(cell or ""), flags=re.DOTALL | re.IGNORECASE)
    # `{{Creator:X}}`, at any depth, is X: the box it renders is not a credit.
    text = re.sub(r"\{\{\s*(?:Creator|Institution)\s*:\s*([^|{}]+?)\s*(?:\|[^{}]*)?\}\}", r"\1", text, flags=re.IGNORECASE)
    # A line that opens a parameter is the next cell, its `|` lost: `...\npermission={{insignia}}`.
    text = re.sub(r"\n\s*\|?\s*[A-Za-z_][\w ]*=.*", "", text, flags=re.DOTALL)
    text += "}}" * max(text.count("{{") - text.count("}}"), 0)      # and the template it was in closes
    out, i = [], 0
    while i < len(text):
        if text.startswith("{{", i):
            found = re.match(r"\{\{\s*([^|{}\n]+?)\s*(?=\||\}\})", text[i:])
            body = _template_body(text, i)
            end = i + len(body) + 4
            name = found.group(1).replace("_", " ").strip().lower() if found else ""
            if _not_author(name):
                out.append(" ")
            elif name == "unknown" and _split_top(body)[1:2] in ([], ["author"]):
                out.append("Unknown author")       # what `{{Unknown|author}}` shows
            elif name.startswith("creator:"):
                out.append(found.group(1).split(":", 1)[1].strip())    # a creator box: its name, not the box
            else:
                out.append(text[i:end])
            i = end
            continue
        out.append(text[i])
        i += 1
    text = re.sub(r"<br\s*/?>|\n\s*[*#:]*", "; ", "".join(out), flags=re.IGNORECASE)
    text = re.sub(r"^\s*[*#:]+", "", text)
    text = re.sub(r"\s*;(?:\s*;)+", ";", re.sub(r"[ \t]+", " ", text))
    text = re.sub(r";\s*\(", " (", text)          # a bracket goes with what it follows
    text = re.sub(r"\s*,\s*;", ";", text)           # a list's comma before a line break
    return text.strip(" ;,")


def credit_from_cell(cell: str, render) -> str:
    """The credit an author cell gives: links read here, anything else by ``render(cell)``, the wiki's own rendering."""
    cell = author_text(cell)
    if not cell:
        return ""
    credit = plain_credit(cell)
    if credit is None:
        credit = render(cell)
    credit = _CREATOR_BOX.sub("", _without_template_text(credit))
    return re.sub(r"\(\s+", "(", re.sub(r"\s+([;,.)])", r"\1", credit)).strip()


# What a `{{Creator}}` or `{{Institution}}` box adds to the name it shows, as the wiki renders it nested in
# another template: "Yevgeny Ukhnalyov (1931-2015) Alternative names ... Authority file : Q4479179 VIAF : ...
# creator QS:P170,Q4479179". The name stays; the box goes.
_CREATOR_BOX = re.compile(r"\s*(?:\(\d{3,4}[–-]\d{3,4}\)\s*)?(?:Alternative names|Description|Date of birth/death|"
                          r"Authority file)\b.*?(?:creator QS:P170,Q\d+|WorldCat|(?=Vector:)|$)", re.DOTALL)


def plain_credit(cell: str) -> str | None:
    """An author cell as plain text, or ``None`` where only the wiki itself can render it.

    Links and the user-link templates are read here: ``[[User:X|Y]]`` is `Y`, ``[[User:X]]`` and
    ``{{U|X}}`` are `X`. Any other template (`{{Author|vectorization|...}}`, a user's own
    attribution template) says something only its wiki knows, so it is not guessed at.
    """
    def link(found):
        target, bar, label = found.group(1).partition("|")
        return label.strip() if bar and label.strip() else _USER_PREFIX.sub("", target.strip())

    def template(found):
        parts = [p.strip() for p in _split_top(found.group(1))]
        if parts[0].lower() not in USER_TEMPLATES or len(parts) < 2 or "=" in parts[1]:
            return found.group(0)
        return parts[2] if len(parts) > 2 and parts[2] else parts[1]

    text = re.sub(r"\[\[([^\[\]]+)\]\]", link, str(cell or ""))
    text = re.sub(r"\[(?:https?:)?//[^\s\]]+\s+([^\]]+)\]", r"\1", text)       # `[url label]` is its label
    text = re.sub(r"\{\{([^{}]+)\}\}", template, text)
    if "{{" in text or "}}" in text:
        return None
    return _clean(text.replace("'''", "").replace("''", ""))


def _rendered(http, api: str, title: str, cell: str) -> str:
    """An author cell as its own wiki renders it - one request, for a cell :func:`plain_credit` cannot read."""
    response = _get(http, api, params={
        "action": "parse", "format": "json", "formatversion": "2", "prop": "text",
        "contentmodel": "wikitext", "disablelimitreport": "1", "title": title, "text": cell,
    })
    text = (response.json().get("parse") or {}).get("text", "")
    if isinstance(text, dict):
        text = text.get("*", "")
    return _clean(re.sub(r"<(style|script)\b.*?</\1>", " ", str(text), flags=re.DOTALL | re.IGNORECASE))


def template_credits(filenames, session: requests.Session | None = None, api: str = API) -> dict[str, str]:
    """``filename -> credit`` read from the file page's own template, for files the API names no author for.

    The wikitext is asked for in batches; a cell that is more than links is rendered by the wiki,
    one request each. A page with no such template, or an empty cell, is left out: an empty credit
    stays empty rather than take a name the page does not give.
    """
    http = session or requests.Session()
    out: dict[str, str] = {}
    names = list(dict.fromkeys(filenames))
    for start in range(0, len(names), METADATA_BATCH):
        batch = names[start:start + METADATA_BATCH]
        response = _get(http, api, params={
            "action": "query", "format": "json", "redirects": "1", "prop": "revisions",
            "rvprop": "content", "rvslots": "main",
            "titles": "|".join("File:" + n for n in batch),
        })
        payload = response.json().get("query", {})
        back: dict[str, str] = {}
        for hop in payload.get("normalized", []) + payload.get("redirects", []):
            back[hop["to"]] = back.get(hop["from"], hop["from"])
        pages = payload.get("pages", {})
        for page in (pages.values() if isinstance(pages, dict) else pages):
            title = page.get("title", "")
            slot = (((page.get("revisions") or [{}])[0]).get("slots") or {}).get("main") or {}
            cell = author_cell(slot.get("content", slot.get("*", "")))
            if not cell:
                continue

            def render(text, title=title):
                time.sleep(PAUSE_SECONDS)
                return _rendered(http, api, title, text)

            credit = credit_from_cell(cell, render)
            if credit:
                out[back.get(title, title).removeprefix("File:")] = credit
        time.sleep(PAUSE_SECONDS)
    return out


def metadata(filenames, session: requests.Session | None = None,
             fallback: bool = True) -> dict[str, dict]:
    """``filename -> {licence, credit, ...}``, from Commons and then English Wikipedia.

    Commons is asked first and for everything. Whatever it answers **no licence** for is asked
    of English Wikipedia (:func:`local_metadata`), because that is where the file turns out to
    be: an emblem parameter names a non-free local upload far more often than not, and a file
    that is not on Commons has no Commons licence for the same reason it has no Commons bytes.

    A record that came from English Wikipedia carries ``repository`` = :data:`LOCAL`, its own
    file page as ``source`` and ``nonfree``; :func:`addresses`, :func:`page_for` and
    :func:`apply_licences` are the places that then behave differently. ``fallback=False``
    asks Commons alone, which is what a test wants when it is measuring the refusal.
    """
    http = session or requests.Session()
    out: dict[str, dict] = {}
    reread: set[str] = set()
    names = list(dict.fromkeys(filenames))
    for start in range(0, len(names), METADATA_BATCH):
        batch = names[start:start + METADATA_BATCH]
        response = _get(http, API, params={
            "action": "query", "format": "json", "prop": "imageinfo",
            "iiprop": "extmetadata",
            "iiextmetadatafilter": "LicenseShortName|UsageTerms|" + CREDIT_FILTER,
            "titles": "|".join("File:" + n for n in batch),
        })
        # The API normalises titles (underscores, first-letter case), so map them back.
        normalised = {n["to"]: n["from"] for n in
                      response.json().get("query", {}).get("normalized", [])}
        for page in response.json().get("query", {}).get("pages", {}).values():
            title = page.get("title", "")
            original = normalised.get(title, title).removeprefix("File:")
            meta = ((page.get("imageinfo") or [{}])[0]).get("extmetadata", {})
            out[original] = {
                "licence": _clean(meta.get("LicenseShortName", {}).get("value", "")),
                "credit": credit_of(meta),
                "terms": _clean(meta.get("UsageTerms", {}).get("value", "")),
            }
            if needs_page(meta):
                reread.add(original)
        time.sleep(PAUSE_SECONDS)
    # A licensed file the API names no author for, or names in template text: its page may
    # still state one in a template's author cell.
    uncredited = [n for n in names if out.get(n, {}).get("licence") and n in reread]
    if uncredited:
        for name, credit in template_credits(uncredited, http).items():
            if name in out:
                out[name]["credit"] = credit
    if fallback:
        unlicensed = [n for n in names if not out.get(n, {}).get("licence")]
        for name, record in local_metadata(unlicensed, http).items():
            out[name] = record
    return out


def local_metadata(filenames, session: requests.Session | None = None) -> dict[str, dict]:
    """``filename -> {licence, credit, source, repository, nonfree}`` from English Wikipedia.

    **Only a file uploaded there is reported.** Where the API answers ``imagerepository`` =
    ``shared`` it is describing the Commons file the caller has already asked about, and
    repeating that answer here would dress a Commons file up as a Wikipedia one - which is the
    difference the `source` cell has to record, since only one of the two URLs resolves. A file
    with no licence *there* either is left out, so the caller still sees nothing and refuses it.
    """
    http = session or requests.Session()
    out: dict[str, dict] = {}
    reread: set[str] = set()
    names = list(dict.fromkeys(filenames))
    for start in range(0, len(names), METADATA_BATCH):
        batch = names[start:start + METADATA_BATCH]
        # The page's categories, filtered to the one that marks a file free in the United States
        # alone (:func:`is_us_only`): at most one per page, so a batch never continues.
        response = _get(http, EN_API, params={
            "action": "query", "format": "json", "prop": "imageinfo|categories",
            "iiprop": "extmetadata",
            "iiextmetadatafilter": "LicenseShortName|UsageTerms|" + CREDIT_FILTER + "|NonFree",
            "clcategories": US_ONLY_CATEGORY, "cllimit": "max",
            "titles": "|".join("File:" + n for n in batch),
        })
        payload = response.json().get("query", {})
        normalised = {n["to"]: n["from"] for n in payload.get("normalized", [])}
        for page in payload.get("pages", {}).values():
            title = page.get("title", "")
            original = normalised.get(title, title).removeprefix("File:")
            if page.get("imagerepository") != LOCAL:
                continue
            meta = ((page.get("imageinfo") or [{}])[0]).get("extmetadata", {})
            licence = _clean(meta.get("LicenseShortName", {}).get("value", ""))
            if not licence:
                continue
            out[original] = {
                "licence": licence,
                "credit": credit_of(meta),
                "source": EN_FILE_PAGE + quote(original.replace(" ", "_")),
                "repository": LOCAL,
                "nonfree": _clean(meta.get("NonFree", {}).get("value", "")).lower() == "true",
                "terms": _clean(meta.get("UsageTerms", {}).get("value", "")),
                "us_only": any(c.get("title") == US_ONLY_CATEGORY for c in page.get("categories", ())),
            }
            if needs_page(meta):
                reread.add(original)
        time.sleep(PAUSE_SECONDS)
    uncredited = [n for n in names if n in out and n in reread]
    if uncredited:
        for name, credit in template_credits(uncredited, http, EN_API).items():
            if name in out:
                out[name]["credit"] = credit
    return out


def file_address(url: str) -> str:
    """The address of a file's bytes as the file server is asked for it: `api.php`'s, less its query string.

    Raises :class:`PermissionError` for anything else: another host, or an old version of a file."""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc != FILE_SERVER:
        raise PermissionError(f"not an address on {FILE_SERVER}: {url}")
    if OLD_VERSION in parts.path:
        raise PermissionError(f"an old version of a file, never fetched: {url}")
    return f"https://{FILE_SERVER}{parts.path}"


def addresses(filenames, session: requests.Session | None = None, licences=None) -> dict[str, str]:
    """``filename -> address of its bytes``, asked of `api.php`, a renamed file followed to its new name.

    Commons is asked for every file, but one ``licences`` (:func:`metadata`) says is uploaded to English
    Wikipedia only; English Wikipedia is asked for those, and for what Commons does not hold. A file neither
    wiki holds is left out.
    """
    http = session or requests.Session()
    names = list(dict.fromkeys(filenames))
    local = [n for n in names if (licences or {}).get(n, {}).get("repository") == LOCAL]
    out: dict[str, str] = {}
    for api in (API, EN_API):
        asked = [n for n in names if n not in out and (api == EN_API or n not in local)]
        for start in range(0, len(asked), METADATA_BATCH):
            batch = asked[start:start + METADATA_BATCH]
            query = _get(http, api, params={
                "action": "query", "format": "json", "prop": "imageinfo", "iiprop": "url", "redirects": "1",
                "titles": "|".join("File:" + n for n in batch),
            }).json().get("query", {})
            urls = {}
            for page in query.get("pages", {}).values():
                url = ((page.get("imageinfo") or [{}])[0]).get("url", "")
                if url:
                    urls[page.get("title", "")] = url
            hops = {h["from"]: h["to"] for step in ("normalized", "redirects") for h in query.get(step, [])}
            for name in batch:
                title = "File:" + name
                for _ in range(3):                    # normalised, then renamed, then renamed again
                    title = hops.get(title, title)
                if title in urls:
                    out[name] = file_address(urls[title])
            time.sleep(PAUSE_SECONDS)
    return out


FILE_PACE = pace.Pace(FILE_SERVER)


class FileServer:
    """Wikimedia's file server, asked for one file at a time, its robots.txt read before the first and obeyed.

    Every instance in the process keeps the one pace (:data:`FILE_PACE`): :data:`FILE_PAUSE_SECONDS` between two
    requests, or the pause a refusal asked for."""

    def __init__(self, session: requests.Session | None = None):
        self.http = session or requests.Session()
        self.robots: snapshot.Robots | None = None

    def get(self, url: str, **kwargs):
        """One answer, in a session's place for :func:`_get`."""
        return FILE_PACE.ask(lambda: self.http.get(url, **kwargs),
                             max(FILE_PAUSE_SECONDS, self.robots and self.robots.crawl_delay or 0))

    def allowed(self, url: str) -> bool:
        if self.robots is None:
            answer = _get(self, f"https://{FILE_SERVER}/robots.txt")
            self.robots = snapshot.robots_rules(answer.status_code, answer.content, USER_AGENT)
        return self.robots.allowed(url)

    def read(self, url: str) -> bytes:
        """The bytes at ``url``, one of :func:`addresses`."""
        url = file_address(url)
        if not self.allowed(url):
            raise PermissionError(f"robots.txt disallows {url}")
        return _get(self, url).content


def page_for(candidate: Candidate, licences=None) -> str:
    """The file page to record as an asset's `source`. **Never blank**, and never the wrong wiki.

    An English Wikipedia upload's Commons URL is a 404, so recording it would be a licence
    trail leading nowhere - worse than a blank cell, because it looks filled.
    """
    return (licences or {}).get(candidate.filename, {}).get("source") or candidate.page


def wait_for(response, attempt: int, url: str = "") -> float:
    """How long to wait after a 429: the server's `Retry-After` if it gave one, in seconds or as a date, and no
    less than the usual pause; else backoff, capped. A pause over :data:`MAX_WAIT_SECONDS` ends the run
    (:class:`src.pace.ServerStop`): asking again sooner would be asking too early.
    """
    asked = pace.pause_or_stop(urlsplit(url).netloc or "the server", response)
    if asked is not None:
        return max(asked, PAUSE_SECONDS)
    return min(BACKOFF_SECONDS * (2 ** attempt), MAX_WAIT_SECONDS)


def _get(http, url: str, params=None, sleep=time.sleep, accept: str | None = None):
    """GET with the one retry that is not a hammer: back off when told to, and only then.

    The Wikidata query service answers overload with 502 and 503 as well as 429 - measured,
    while probing this - so those are retried too. Anything else is not: a 404 will be a 404
    again. A wiki's page under `/wiki/Special:` is refused before it is asked: robots.txt bars it.
    """
    if BARRED_PAGE.search(url):
        raise PermissionError(f"robots.txt disallows {url}")
    headers = {"User-Agent": USER_AGENT}
    if accept:
        headers["Accept"] = accept
    for attempt in range(RETRIES):
        try:
            response = http.get(url, params=params, headers=headers, timeout=TIMEOUT_SECONDS)
        except (requests.exceptions.ChunkedEncodingError, requests.exceptions.ConnectionError):
            # A response cut off mid-stream - seen from the query service on a 584-code pull.
            # The request was fine; the connection was not.
            if attempt == RETRIES - 1:
                raise
            sleep(min(BACKOFF_SECONDS * (2 ** attempt), MAX_WAIT_SECONDS))
            continue
        if response.status_code not in (429, 502, 503, 504):
            response.raise_for_status()
            return response
        sleep(wait_for(response, attempt, url))
    response.raise_for_status()
    return response


def fetch(chosen, directory: Path, session: requests.Session | None = None,
          progress=None, licences=None) -> Result:
    """Download each chosen file into ``directory`` under this project's name for it.

    A file already present is not fetched again, so a rerun after an interruption resumes
    rather than starting over - **unless its attribution row names another Commons file.** A
    staged name says which region and slot, not which picture: when the crosswalk stopped trusting
    Natural Earth's swapped Napo/Tungurahua codes, the right file for `ECU.16_1-e1.svg` changed and
    the wrong one would otherwise have stayed forever under the right name.
    """
    from .assets import load_attribution, source_name

    http = session or requests.Session()
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    recorded = load_attribution(directory)
    result = Result()

    def present(candidate: Candidate) -> bool:
        target = directory / candidate.target
        was = source_name(recorded.get(target.name, {}).get("source", ""))
        same_file = not was or was == candidate.filename.replace("_", " ").lower()
        return target.exists() and bool(target.stat().st_size) and same_file

    where = addresses([c.filename for c in chosen if not present(c)], http, licences)
    server = FileServer(http)
    for number, candidate in enumerate(chosen, start=1):
        if present(candidate):
            result.fetched.append(candidate)
            continue
        if candidate.filename not in where:
            result.failed.append((candidate, NO_SUCH_FILE))
        else:
            try:
                (directory / candidate.target).write_bytes(server.read(where[candidate.filename]))
                result.fetched.append(candidate)
            except (requests.RequestException, PermissionError) as exc:
                result.failed.append((candidate, str(exc)[:120]))
        if progress:
            progress(number, len(chosen))
    return result


def code_of(filename: str) -> str:
    """The code a staged file belongs to: everything before its `-f1`/`-e1` suffix."""
    match = re.match(r"^(.+)-(?:f|e)\d\.[A-Za-z0-9]+$", filename)
    return match.group(1) if match else ""


def slot_of(filename: str) -> str:
    """The slot a staged file fills: `f1` for `XX-1-f1.svg`, `e2` for a seal; empty for any other name."""
    match = re.match(r"^.+-((?:f|e)\d)\.[A-Za-z0-9]+$", filename)
    return match.group(1) if match else ""


# The slots this fetch fills: the first flag, the arms and the seal. A second flag (`-f2` .. `-f5`)
# is never one of them, so whatever fills it was put there by a person or another path.
FETCH_SLOTS = frozenset(ROLE_SUFFIX.values())
# The notes this fetch writes (:func:`write_sources`). A row whose note begins with one of them is
# the fetch's own, words appended later included - unless those words name a person.
FETCH_NOTES = (SOURCES_NOTE, SEAL_NOTE, CHOSEN_NOTE)
# A note names a person as `Jens Nordmark (@nordmarj)`; the same pattern as `reading.PERSON`.
PERSON = re.compile(r"\(@[A-Za-z0-9-]+\)")


def staged_by_hand(directory: Path) -> set[str]:
    """Staged files a person put there, known by what their attribution row is, not by a marker.

    A row is this fetch's own only where its file sits in a slot the fetch fills
    (:data:`FETCH_SLOTS`) and its note is one the fetch writes (:data:`FETCH_NOTES`) naming no
    person. Every other row is a person's: a second flag, a row in any other wording, and a fetched
    row a person has since moved or ruled on, which names them as every hand row names the person
    whose ruling it follows. Such a file is never the fetch's to remove (:func:`prune`), to
    overwrite (:func:`hold_hand_slots`) or to drop the row of (:func:`write_sources`). A row carrying
    another path's marker is :func:`staged_elsewhere`'s and is counted here only where it names a
    person too (ruled 2026-12-19 by Jens Nordmark (@nordmarj)): the picture a person ruled on stays,
    and the run says that Wikidata names another.
    """
    from .infobox import INFOBOX_MARKER

    markers = (INFOBOX_MARKER, CATEGORY_SEARCH_MARKER, OTHER_WIKI_MARKER)
    hand = set()
    for name, row in load_attribution_rows(directory).items():
        note = row.get("note") or ""
        if any(marker in note for marker in markers):
            if PERSON.search(note):
                hand.add(name)
            continue
        if slot_of(name) not in FETCH_SLOTS or not note.startswith(FETCH_NOTES) or PERSON.search(note):
            hand.add(name)
    return hand


def hold_hand_slots(chosen, directory: Path) -> tuple[list[Candidate], list[tuple[Candidate, str]]]:
    """Split this run's choices into those to stage and those whose slot a person already filled.

    A file a person staged is neither overwritten by the fetch nor joined by a second file of
    another extension in the same slot, which the build would take in its place by extension
    order. Returns ``(to stage, [(candidate, the staged file it leaves alone)])``.
    """
    taken = {(code_of(name), slot_of(name)): name for name in staged_by_hand(directory)}
    stage, held = [], []
    for candidate in chosen:
        name = taken.get((candidate.code, ROLE_SUFFIX[candidate.role]))
        if name is None:
            stage.append(candidate)
        else:
            held.append((candidate, name))
    return stage, held


def unread(codes, records, statements) -> list[str]:
    """The codes this run knows nothing about: no statement read, and no record naming a file.

    :func:`candidates` judges a code with no statements on its record's filenames; with neither,
    nothing is chosen because nothing was read, not because Wikidata names nothing current - so
    nothing staged for the code may be taken as no longer chosen.
    """
    def names_a_file(record) -> bool:
        return record is not None and any(str(n).strip() for role in ("flag", "arms")
                                          for n in getattr(record, role, ()) or ())

    return [code for code in codes
            if code not in (statements or {}) and not names_a_file(records.get(code))]


def staged_elsewhere(directory: Path) -> set[str]:
    """Staged files another path put there, by what their attribution row's note says.

    `data/commons/` holds files from more than one provenance: what Wikidata named, and what
    only English Wikipedia's infobox named. This fetch decides nothing about
    the second kind, so it must neither delete those files (:func:`prune`) nor drop their
    attribution rows (:func:`write_sources`) when it rewrites a country - which it would
    otherwise do, because both work per *code* and a region can have a Wikidata emblem beside
    an infobox flag. The note is the marker because it travels in the row, with the file. A
    category search's find (:data:`CATEGORY_SEARCH_MARKER`) and a file from another wiki's
    infobox (:data:`OTHER_WIKI_MARKER`) are kept the same way.
    """
    from .infobox import INFOBOX_MARKER

    markers = (INFOBOX_MARKER, CATEGORY_SEARCH_MARKER, OTHER_WIKI_MARKER)
    return {name for name, row in load_attribution_rows(directory).items()
            if any(marker in (row.get("note") or "") for marker in markers)}


# The third provenance (2026-09-27): a flag found by searching the region's own Commons category,
# for a region whose Flags of the World page reads its flag as official and in use - where
# neither Wikidata nor the infobox names one. Like an infobox file, it is not this fetch's to
# prune: Wikidata will never choose it, so without the marker the next `--fetch-commons` of the
# country would delete it.
CATEGORY_SEARCH_MARKER = "found by a Commons category search after the FOTW flag-status reading"

# The fourth provenance (2026-10-19): a file another language's Wikipedia infobox names - a local
# upload on that wiki, not on Commons - staged by a person or on a person's ruling (German
# Wikipedia's `PD-Amtliches Werk` files, ruled 2026-10-19 by Jens Nordmark (@nordmarj)). No fetch
# here reads that infobox, so neither `prune` nor `write_sources` may take the file or its row.
OTHER_WIKI_MARKER = "staged from another wiki's infobox on a person's ruling"


def load_attribution_rows(directory: Path) -> dict[str, dict[str, str]]:
    """`sources.tsv` by filename. Local to avoid importing `assets` for one read."""
    path = Path(directory) / "sources.tsv"
    if not path.exists():
        return {}
    rows = list(csv.reader(io.open(path, encoding="utf-8-sig"), delimiter="\t"))
    if not rows:
        return {}
    header = rows[0]
    return {row[0]: dict(zip(header, row)) for row in rows[1:] if row and row[0].strip()}


def prune(directory: Path, codes, chosen, dry_run: bool = False) -> list[Path]:
    """Remove staged files for these codes that are no longer chosen.

    Necessary rather than tidy. The build finds assets by filename alone, so a file set aside
    today but fetched on an earlier run would still reach a card, as Bulgan aimag's historical
    flag would. Only the codes being processed are touched, so fetching one country never
    removes another's files - and only the files this path staged: one another provenance put
    there (:func:`staged_elsewhere`), one a person put there (:func:`staged_by_hand`) and any file
    in a slot the fetch never fills (:data:`FETCH_SLOTS`) are not this fetch's to remove. Pass
    only the codes whose statements were read (:func:`unread`): for any other, nothing was chosen
    because nothing was known. With ``dry_run`` the files are named and left where they are.
    """
    directory = Path(directory)
    if not directory.exists():
        return []
    keep = {c.target for c in chosen} | staged_elsewhere(directory) | staged_by_hand(directory)
    scope = set(codes)
    removed: list[Path] = []
    for path in sorted(directory.iterdir()):
        if path.name == "sources.tsv" or path.name in keep or slot_of(path.name) not in FETCH_SLOTS:
            continue
        if code_of(path.name) in scope:
            if not dry_run:
                path.unlink()
            removed.append(path)
    return removed


def write_sources(directory: Path, fetched, licences, codes=None, chosen=()) -> Path:
    """An attribution table in exactly the shape `assets/media/sources.tsv` has.

    **Merged, not overwritten.** Rewriting the table from one run's files would delete Estonia's
    rows when Lithuania is fetched after it - and the build refuses an asset with no
    attribution row, so Estonia's flags would then stop building. Rows for
    ``codes`` are replaced by this run's; every other row is kept exactly as it was, and so is a
    row another path or a person wrote (:func:`staged_elsewhere`, :func:`staged_by_hand`).
    """
    path = Path(directory) / "sources.tsv"
    scope = set(codes) if codes is not None else {c.code for c in fetched}
    foreign = staged_elsewhere(directory) | staged_by_hand(directory)
    kept: list[list[str]] = []
    if path.exists():
        rows = list(csv.reader(io.open(path, encoding="utf-8-sig"), delimiter="\t"))
        header = rows[0] if rows else []
        for row in rows[1:]:
            if not row or not row[0].strip():
                continue
            if code_of(row[0]) in scope and row[0] not in foreign:
                continue
            record = dict(zip(header, row))
            kept.append([record.get(name, "") for name in SOURCES_COLUMNS])
    fresh = []
    for candidate in fetched:
        meta = licences.get(candidate.filename, {})
        note = (CHOSEN_NOTE if (candidate.code, candidate.role) in chosen
                else SEAL_NOTE if candidate.detail == SEAL_DETAIL else SOURCES_NOTE)
        fresh.append([candidate.target, page_for(candidate, licences), meta.get("licence", ""),
                      meta.get("credit", ""), note, ""])
    # A file another path staged and this run chose too - a person's choice of a file a category
    # search found (2026-09-28, Bermuda's towns) - would otherwise get two rows: the kept one with
    # its marker and a fresh one. The same file keeps the marked row, whose note says more; a
    # different file under the same name is this run's, and its row replaces the old one.
    fresh_by_name = {row[0]: row for row in fresh}
    same = {row[0] for row in kept
            if row[0] in fresh_by_name and row[1] == fresh_by_name[row[0]][1]}
    kept = [row for row in kept if row[0] not in fresh_by_name or row[0] in same]
    fresh = [row for row in fresh if row[0] not in same]
    with safewrite.text_file(path, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(SOURCES_COLUMNS)
        writer.writerows(sorted(kept + fresh, key=lambda r: r[0]))
    return path


def add_sources(directory: Path, rows) -> Path:
    """Merge attribution rows in, keyed on the **file**; every other row stays as it was.

    :func:`write_sources` replaces rows per *code*, which is right for a fetch that decides
    every role of a region at once and wrong for one that fills a single empty slot: a region
    with a Wikidata emblem and an infobox flag would lose the emblem's row, and the build
    refuses an asset with no attribution row. ``rows`` are dicts over :data:`SOURCES_COLUMNS`.
    """
    path = Path(directory) / "sources.tsv"
    path.parent.mkdir(parents=True, exist_ok=True)
    kept = {name: [record.get(column, "") for column in SOURCES_COLUMNS]
            for name, record in load_attribution_rows(directory).items()}
    for row in rows:
        kept[row["file"]] = [row.get(column, "") for column in SOURCES_COLUMNS]
    with safewrite.text_file(path, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(SOURCES_COLUMNS)
        writer.writerows(sorted(kept.values(), key=lambda r: r[0]))
    return path


# --- the store: every candidate, not only the chosen one -------------------------------------
#
# Staging holds one file per region and role, the one a card would use, and `prune` removes the
# rest - right for a build, which finds assets by name. But what was set aside is still source
# material: the civil flag beside the state flag, the lesser arms beside the greater, the design
# before a 2020 redesign a person may rule current after all. So they are kept too, in their own
# folder under their own Commons filenames - where no build looks.

STORE_DIR = datasets.path("commons_store")
STORE_INDEX = "index.tsv"
STORE_COLUMNS = ("filename", "code", "role", "set_aside", "detail", "page", "licence", "credit", "stored")


def store_name(filename: str) -> str:
    """A filesystem-safe, collision-free name for a Commons file: its name, with unsafe characters replaced."""
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", filename.replace(" ", "_"))


def store(found: list[Candidate], directory: Path = STORE_DIR, session: requests.Session | None = None,
          licences: dict | None = None, today: str = "", progress=None) -> tuple[int, int, list]:
    """Download every candidate file - chosen or set aside - into the store, and index it.

    Returns ``(downloaded, already_present, failed)``. The index is merged by filename and code,
    so storing one country never forgets another's rows, and a file shared by several regions
    (Guernsey's arms on its parishes) is stored once and indexed per region.
    """
    http = session or requests.Session()
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    names = list(dict.fromkeys(c.filename for c in found))
    meta = dict(licences or {})
    missing_meta = [n for n in names if n not in meta]
    if missing_meta:
        meta.update(metadata(missing_meta, http))
    downloaded, present, failed = 0, 0, []

    def stored(name: str) -> bool:
        target = directory / store_name(name)
        return target.exists() and bool(target.stat().st_size)

    where = addresses([n for n in names if not stored(n)], http, meta)
    server = FileServer(http)
    for number, name in enumerate(names, start=1):
        if stored(name):
            present += 1
        elif name not in where:
            failed.append((name, NO_SUCH_FILE))
        else:
            try:
                (directory / store_name(name)).write_bytes(server.read(where[name]))
                downloaded += 1
            except (requests.RequestException, PermissionError) as exc:
                failed.append((name, str(exc)[:120]))
        if progress:
            progress(number, len(names))
    index = directory / STORE_INDEX
    rows: dict[tuple[str, str, str], list[str]] = {}
    if index.exists():
        for row in list(csv.reader(io.open(index, encoding="utf-8-sig"), delimiter="\t"))[1:]:
            if len(row) >= 3:
                rows[(row[0], row[1], row[2])] = row
    for c in found:
        if not (directory / store_name(c.filename)).exists():
            continue
        m = meta.get(c.filename, {})
        rows[(c.filename, c.code, c.role)] = [c.filename, c.code, c.role, c.set_aside, c.detail,
                                              page_for(c, meta),
                                              m.get("licence", ""), m.get("credit", ""), today]
    with safewrite.text_file(index, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(STORE_COLUMNS)
        writer.writerows(sorted(rows.values()))
    return downloaded, present, failed


def stage_from_store(chosen, directory: Path, store_dir: Path = STORE_DIR):
    """Copy each chosen candidate out of the store into staging, under this project's name.

    The store already holds every candidate under its own Commons filename, so staging is a
    local copy rather than a second download of the same bytes - which is also what makes a
    run resumable: the expensive half is the network, and it has already happened.

    Returns ``(staged, missing)``: the candidates now in ``directory``, and those whose store
    copy is absent or empty, which is a failed download rather than a decision.
    """
    directory, store_dir = Path(directory), Path(store_dir)
    directory.mkdir(parents=True, exist_ok=True)
    staged, missing = [], []
    for candidate in chosen:
        source = store_dir / store_name(candidate.filename)
        if not source.exists() or not source.stat().st_size:
            missing.append(candidate)
            continue
        (directory / candidate.target).write_bytes(source.read_bytes())
        staged.append(candidate)
    return staged, missing


def write_report(found: list[Candidate], reports_dir: Path, codes) -> Path:
    """`reports/commons.json`: every decision, merged by code the same way sources are."""
    path = Path(reports_dir) / REPORT_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    scope = set(codes)
    rows = []
    if path.exists():
        rows = [r for r in json.loads(path.read_text(encoding="utf-8")).get("rows", [])
                if r.get("code") not in scope]
    rows += [asdict(c) for c in found]
    rows.sort(key=lambda r: (r["code"], r["role"], r["filename"]))
    path.write_text(json.dumps({"rows": rows}, ensure_ascii=False, indent=1),
                    encoding="utf-8")
    return path


# --- the category walk ----------------------------------------------------------------------
#
# Wikidata's `P41`/`P94`/`P158` and the infobox find only a file something *links to*. A file
# that sits in a region's own Commons category, with no statement and no infobox naming it, is
# never offered by them - and a search of the categories on 2026-09-27 found 16 flags exactly there. This makes
# that search a command, `geo-deck --commons-categories`, under one matching rule:
#
# **A file belongs to region R only by category membership, never by its name.** R's own category
# is the one its Wikidata item names (`P373`, else its Commons sitelink), reached by the item the
# crosswalk joined - a code join. A file is R's when it is in that category or in a subcategory
# followed **downward** from it (:func:`follow`); a category title built from R's display name is
# never asked for, and no file is matched by what its name says about a place.
#
# **The filename and the category title say only what kind of picture it is** - a flag, or an
# emblem (:func:`picture_role`) - which is a different question from whose it is. `Flag of the
# campaign for the Federal Region of Basra.svg` in Basra Governorate's category is a flag found in
# the right place and is still not the governorate's flag: telling those apart is a reading, which
# is why the output is an offers list and nothing is staged.
#
# Every candidate then meets the refusals the other two paths use, in the order the infobox scan
# uses them (:func:`judge_walk`), and a candidate a refusal does not explain away is an `offer`.

CATEGORY_OFFERS_FILE = "commons_category_offers.tsv"
CATEGORY_CACHE_FILE = "category_walk.jsonl"     # in the store: every API answer, for resuming
CATEGORY_DEPTH = 3                              # levels below the region's own category

# The picture formats a card can use. Anything else in a category (audio, PDF, video) is no
# candidate at all.
PICTURE_FORMATS = ("svg", "png", "gif", "jpg", "jpeg", "tif", "tiff", "webp")
PHOTO_FORMATS = ("jpg", "jpeg", "tif", "tiff")

# A word that makes a filename or a category title about a **flag** - in the languages Commons
# files regional insignia under. Whole words only (an underscore counts as a separator), so
# `Flagstaff` is not a flag; the CJK and Thai words stand alone since those scripts have no spaces.
_EDGE_L, _EDGE_R = r"(?<![^\W_])", r"(?![^\W_])"
FLAG_WORD = re.compile(
    _EDGE_L + r"(?:flags?|flagge|fahne|drapeau|drapeaux|banderas?|bandeiras?|bandiera|vlag|"
    r"vlajka|flaga|zastava|zastave|lippu|flagg|flagga|z[aá]szl[oó]|steag|v[eė]liava|karogs|"
    r"bayra[gğ][iı]?|bayrak|banners?|флаг|флаги|прапор|знаме|застава|сцяг|дроша|დროშა|դրոշ|"
    r"דגל|علم|پرچم|ธง|cờ)" + _EDGE_R + r"|旗|깃발",
    re.IGNORECASE)
# The same for a coat of arms, an emblem or a seal - every kind of picture that fills `emblem1`.
# Portuguese `selo` is left out on purpose: it is also Slavic for "village", and with it the walk
# takes Vidin Province into `Category:Novo selo Municipality, Bulgaria`.
ARMS_WORD = re.compile(
    _EDGE_L + r"(?:coats?[\s-]+of[\s-]+arms|coatofarms|arms|coa|emblems?|seals?|insignia|heraldry|"
    r"wappen|escudos?|blas[oó]n|blasons?|armoiries|armas|stemma|stemmi|bras[aã]o|herb|herbas|"
    r"[gģ]erbonis|grb|c[ií]mer|vaakuna|v[aå]pen|v[aå]ben|wapen|stema|embleem|emblema|embl[eè]me|"
    r"sello|sceau|m[uü]h[uü]r|armas[iı]|герб|грб|емблема|эмблема|печать|გერბი|զինանշան|"
    r"סמל|شعار|نشان|ختم|ตรา|huy\s+hi[eệ]u|logos?|logotype)" + _EDGE_R
    + r"|徽|紋章|휘장|문장",
    re.IGNORECASE)

# A picture with a flag or emblem word in its name that is not a flag or emblem: a flag-map, a
# location map, a construction sheet, a stamp. Refused by name as `not-the-picture`, where a
# person reading the list can see it.
NOT_THE_PICTURE = re.compile(
    _EDGE_L + r"(?:maps?|flag[\s-]?maps?|flagmap|locator|location|karte|mapa|carte|карта|"
    r"construction|stamps?|coins?|banknotes?|postcards?|sticker|pins?|badge|patch|"
    r"diagram|photographs?|photos?)" + _EDGE_R,
    re.IGNORECASE)

# A category about a **past polity's** pictures - `Flags of Nguyen dynasty`, reached from Hue's
# `Symbols of` category, with twenty imperial pennons and standards
# in it. Not followed: whatever it holds is not a current unit's flag.
PAST_POLITY_CATEGORY = re.compile(r"\b(?:dynasty|dynasties|empire|colonial|colony|protectorate)\b",
                                  re.IGNORECASE)

# A category title that collects the symbols of a place without naming one kind: `Symbols of X`.
SYMBOL_GROUP = re.compile(_EDGE_L + r"(?:symbols?|heraldry|insignia|vexillology|emblems\s+and\s+"
                          r"flags|flags\s+and\s+coats\s+of\s+arms)" + _EDGE_R, re.IGNORECASE)

# A category about **one** picture, `Flag of X` or `Coat of arms of X`, against one that collects
# several (`Flags of X`). A one-picture category holds that design and its variants, so it is
# followed at any depth the walk allows; a collecting one only from the region's own category or a
# `Symbols of` category, because below a `Flags of X` the next `Flags of Y` is usually a place
# inside X - its villages', its towns' - and no longer X's.
ONE_PICTURE = re.compile(
    r"^(?:the\s+)?(?:flag|coat\s+of\s+arms|arms|seal|emblem|logo|banner)\s+of\b", re.IGNORECASE)

# A category title about the region's **lower units**: `Flags of municipalities of X`, `Coats of
# arms of districts in X`. Never followed: those are other places' pictures.
SUBUNIT_CATEGORY = re.compile(
    r"\b(?:of|in)\s+(?:the\s+)?(?:[\w-]+\s+)?(?:municipalities|cities|towns|villages|communes|"
    r"districts|counties|parishes|settlements|localities|subdivisions|wards|neighbou?rhoods|"
    r"boroughs|provinces|regions|departments|cantons|prefectures|governorates|oblasts|"
    r"raions|rayons|hamlets|barangays|units|places|organizations|organisations|companies|"
    r"schools|universities|clubs|churches|families|people|persons|ships|military|police)\b",
    re.IGNORECASE)

# Why a subcategory was not followed - recorded so a person can see where the walk stopped.
NOT_CURRENT_TITLE = re.compile(r"\b" + NOT_CURRENT_WORD + r"\b", re.IGNORECASE)

# A category filing the picture as a **proposal** - `Proposals for municipality flags of East Timor
# 2014` - which :data:`NOT_CURRENT_CATEGORY` misses because its word is `proposed`, not the noun.
# Read only by the walk, whose candidates no statement or infobox vouches for; the Wikidata fetch's
# rule does not read it. The flag staged for `TL-ER` by the 2026-09-27 search sits in two such
# categories.
PROPOSAL_CATEGORY = re.compile(r"\bproposals?\b", re.IGNORECASE)

NOT_FOLLOWED_NOT_SYMBOL = "not a flag, arms or symbols category"
NOT_FOLLOWED_NOT_CURRENT = "names its pictures as not current"
NOT_FOLLOWED_SUBUNIT = "about the region's lower units, not the region"
NOT_FOLLOWED_NOT_PICTURE = "about maps, stamps or other uses of the picture"
NOT_FOLLOWED_DEPTH = "below the walk's depth"
NOT_FOLLOWED_LOGOS = "collects logos: organisations' marks, not the region's"

# `Logos of Annaba Province` holds the hotels' and the airport's:
# a collecting category of logos is about the organisations in a place. One region's own logo is
# filed singly, `Logo of X`, which :data:`ONE_PICTURE` still lets through.
LOGOS_CATEGORY = re.compile(r"^(?:\w+\s+){0,2}?logos\b", re.IGNORECASE)
NOT_FOLLOWED_COLLECTION = "a collecting category below another collecting one"

# How a file was matched, which the offers list carries per row.
HOW_OWN = "in the region's own category"
HOW_SUB = "in a symbol subcategory of the region's own category"

# The states of an offers row. The infobox scan's states are reused where the check is the same
# check, so one word means one thing across the two lists.
WALK_OFFER = "offer"
WALK_REJECTED = "rejected"
WALK_ON_ITS_CARD = "on-its-card"              # already this region's card in this role
WALK_NOT_PICTURE = "not-the-picture"          # a map, a stamp, a construction sheet
WALK_NOT_CURRENT = "not-current"              # the filename or a category says so
WALK_LOGO = "logo-or-wordmark"                # a look, never a verdict (infobox.DETAIL_LOGO)
WALK_PHOTO = "photograph"                     # a look: a camera format, usually the flag flying
WALK_CAPITAL = "the-capitals-file"
WALK_NATIONAL = "the-countrys-own"            # the country's own picture, by filename or by picture
WALK_DUPLICATE = "another-regions"
WALK_OWN_CARD = "its-other-card"
WALK_LOOK = "names-the-capital"
WALK_NO_LICENCE = "no-licence"
WALK_FILLED = "role-filled"                   # a layer already fills the role (a named region)
WALK_RULED = "ruled-no-image"
WALK_ASKED = "open-question"
WALK_PLACEHOLDER = "placeholder"              # a stand-in image (infobox.is_placeholder)

DETAIL_PHOTO = ("a camera format: usually a photograph of the flag or arms in use, not a drawing "
                "of it - a look, which a person's choices.tsv row lifts")

CATEGORY_OFFER_COLUMNS = ("code", "role", "name", "country", "file", "format", "state", "detail",
                          "category", "how", "root", "via", "depth", "rivals", "licence", "credit",
                          "page", "layers")


def picture_role(name: str) -> str:
    """``flag``, ``arms`` (any emblem: arms, seal, logo) or empty, from one filename or title.

    Empty where it names neither kind - or both, `Flag and coat of arms of X`, which is two
    pictures in one file and neither card's.
    """
    text = re.sub(r"\.[A-Za-z0-9]{2,5}$", "", str(name or "")).replace("_", " ")
    text = re.sub(r"^(?:File|Category):", "", text)
    flag, arms = bool(FLAG_WORD.search(text)), bool(ARMS_WORD.search(text))
    if flag and not arms:
        return "flag"
    if arms and not flag:
        return "arms"
    return ""


def follow(title: str, depth: int, parent_collects: bool, max_depth: int = CATEGORY_DEPTH) -> str:
    """Why the walk will not enter this subcategory, or empty where it will.

    ``depth`` is the subcategory's own, the region's category being 0; ``parent_collects`` says
    the category it was listed in is the region's own or a `Symbols of` one (:data:`ONE_PICTURE`).
    """
    name = str(title or "").removeprefix("Category:")
    if depth > max_depth:
        return NOT_FOLLOWED_DEPTH
    if (NOT_CURRENT_CATEGORY.search(name) or NOT_CURRENT_TITLE.search(name)
            or PROPOSAL_CATEGORY.search(name)):
        return NOT_FOLLOWED_NOT_CURRENT
    if not (picture_role(name) or SYMBOL_GROUP.search(name)):
        return NOT_FOLLOWED_NOT_SYMBOL
    if NOT_THE_PICTURE.search(name):
        return NOT_FOLLOWED_NOT_PICTURE
    if PAST_POLITY_CATEGORY.search(name):
        return NOT_FOLLOWED_NOT_CURRENT
    if LOGOS_CATEGORY.search(name):
        return NOT_FOLLOWED_LOGOS
    if SUBUNIT_CATEGORY.search(name):
        return NOT_FOLLOWED_SUBUNIT
    if not ONE_PICTURE.search(name) and not parent_collects:
        return NOT_FOLLOWED_COLLECTION
    return ""


@dataclass(frozen=True)
class CategoryFind:
    """One file found in a region's category tree, before any check has run on it."""

    code: str
    role: str                  # "flag" or "arms"
    filename: str              # the Commons filename, without `File:`
    category: str              # the category it was listed in
    root: str                  # the region's own category the walk started from
    via: str                   # how the root was reached: `P373` or `sitelink`
    depth: int                 # 0 = in the root itself

    @property
    def how(self) -> str:
        return HOW_OWN if self.depth == 0 else HOW_SUB


def walk(root: str, members_of, max_depth: int = CATEGORY_DEPTH):
    """Every file under ``root``, as ``(filename, category, depth)``, and every subcategory not
    entered, as ``(title, why)``.

    ``members_of(title)`` returns the category's members as ``{"type": "file"|"subcat",
    "title": ...}`` - :func:`category_members`, or a fixture. Only downward: a parent or a sibling
    is never listed by the API in the first place, and a category seen once is not entered twice.
    """
    root = root if root.startswith("Category:") else "Category:" + root
    files: list[tuple[str, str, int]] = []
    skipped: list[tuple[str, str]] = []
    seen = {root}
    queue = [(root, 0, True)]
    while queue:
        title, depth, collects = queue.pop(0)
        for member in members_of(title) or ():
            kind, name = member.get("type"), str(member.get("title", ""))
            if kind == "file":
                files.append((name.removeprefix("File:"), title, depth))
            elif kind == "subcat" and name not in seen:
                seen.add(name)
                why = follow(name, depth + 1, collects, max_depth)
                if why:
                    skipped.append((name, why))
                    continue
                short = name.removeprefix("Category:")
                group = bool(SYMBOL_GROUP.search(short)) and not picture_role(short)
                queue.append((name, depth + 1, group))
    return files, skipped


def finds_for(code: str, roots, members_of, roles=("flag", "arms"),
              max_depth: int = CATEGORY_DEPTH) -> tuple[list[CategoryFind], list[tuple[str, str]]]:
    """Every picture of a wanted role in one region's category trees, once per file and role.

    ``roots`` is ``[(category, via)]``. **The role comes from the filename where it names one**,
    else from the category the file was listed in where that names one (`Flags of X`); a file
    in the region's own category, or a `Symbols of` one, whose name says neither is no candidate.
    A file seen at two depths is kept at the shallower one.
    """
    out: dict[tuple[str, str], CategoryFind] = {}
    skipped: list[tuple[str, str]] = []
    for root, via in roots:
        files, passed = walk(root, members_of, max_depth)
        skipped += passed
        root_title = root if root.startswith("Category:") else "Category:" + root
        for filename, category, depth in files:
            extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
            if extension not in PICTURE_FORMATS:
                continue
            role = picture_role(filename)
            if not role and depth > 0:
                listed = category.removeprefix("Category:")
                role = picture_role(listed) if not SYMBOL_GROUP.search(listed) else ""
            if role not in roles:
                continue
            find = CategoryFind(code, role, filename, category, root_title, via, depth)
            key = (role, filename)
            if key not in out or depth < out[key].depth:
                out[key] = find
    return sorted(out.values(), key=lambda f: (f.role, f.depth, f.filename)), skipped


class WalkCache:
    """Every API answer the walk has had, one JSON line each, so a rerun asks nothing twice.

    Kept in the store (`data/commons_store/`), which no build reads. A line is appended as soon as
    its answer arrives, so an interrupted walk loses at most the request in flight.
    """

    def __init__(self, path: Path | None):
        self.path = Path(path) if path else None
        self.data: dict[tuple[str, str], object] = {}
        if self.path and self.path.exists():
            for line in io.open(self.path, encoding="utf-8"):
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue                      # a line cut off by an interruption
                self.data[(row["kind"], row["key"])] = row["value"]

    def get(self, kind: str, key: str, default=None):
        return self.data.get((kind, key), default)

    def has(self, kind: str, key: str) -> bool:
        return (kind, key) in self.data

    def put(self, kind: str, key: str, value) -> None:
        self.data[(kind, key)] = value
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with io.open(self.path, "a", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps({"kind": kind, "key": key, "value": value},
                                        ensure_ascii=False) + "\n")


def category_members(title: str, session: requests.Session | None = None) -> list[dict]:
    """A category's files and subcategories, every page of them."""
    http = session or requests.Session()
    out: list[dict] = []
    params = {"action": "query", "format": "json", "list": "categorymembers", "cmtitle": title,
              "cmtype": "file|subcat", "cmlimit": "max", "cmprop": "title|type"}
    while True:
        payload = _get(http, API, params=params).json()
        out += [{"type": m.get("type", ""), "title": m.get("title", "")}
                for m in payload.get("query", {}).get("categorymembers", [])]
        time.sleep(PAUSE_SECONDS)
        more = payload.get("continue", {}).get("cmcontinue")
        if not more:
            return out
        params = dict(params, cmcontinue=more)


ITEM_CATEGORY_QUERY = """
SELECT ?item ?cat ?link WHERE {{
  VALUES ?item {{ {values} }}
  OPTIONAL {{ ?item wdt:P373 ?cat }}
  OPTIONAL {{ ?sl schema:about ?item ; schema:isPartOf <https://commons.wikimedia.org/> ;
              schema:name ?link }}
}}
"""


def item_categories(items, session: requests.Session | None = None) -> dict[str, list[list[str]]]:
    """``Q-id -> [[category, via], ...]``: its `P373` first, then its Commons sitelink where that is
    a category. A gallery sitelink is not a category and is not used. Every item asked for gets an
    entry, empty where it has neither, so the cache can record the absence too."""
    http = session or requests.Session()
    out: dict[str, list[list[str]]] = {}
    items = sorted({str(q) for q in items if str(q).startswith("Q")})
    for start in range(0, len(items), STATEMENT_BATCH):
        batch = items[start:start + STATEMENT_BATCH]
        body = ITEM_CATEGORY_QUERY.format(values=" ".join(f"wd:{q}" for q in batch))
        response = _get(http, ENDPOINT, params={"query": body, "format": "json"},
                        accept="application/sparql-results+json")
        found: dict[str, list[list[str]]] = {q: [] for q in batch}
        for row in response.json()["results"]["bindings"]:
            q = row["item"]["value"].rsplit("/", 1)[-1]
            pairs = found.setdefault(q, [])
            cat = row.get("cat", {}).get("value", "").strip()
            if cat:
                title = "Category:" + cat.removeprefix("Category:")
                if [title, "P373"] not in pairs:
                    pairs.append([title, "P373"])
            link = row.get("link", {}).get("value", "").strip()
            if link.startswith("Category:") and all(link != p[0] for p in pairs):
                pairs.append([link, "sitelink"])
        for q, pairs in found.items():
            pairs.sort(key=lambda p: p[1] != "P373")
            out[q] = pairs
        time.sleep(PAUSE_SECONDS)
    return out


def entity_categories(entity: dict) -> list[list[str]]:
    """``[[category, via], ...]`` of one `wbgetentities` entity, as :func:`item_categories` gives them:
    its `P373` values of the best rank first, then its Commons sitelink where that is a category."""
    claims = [c for c in entity.get("claims", {}).get("P373", ())
              if c.get("rank") != "deprecated" and c.get("mainsnak", {}).get("snaktype") == "value"]
    if any(c.get("rank") == "preferred" for c in claims):
        claims = [c for c in claims if c.get("rank") == "preferred"]
    pairs: list[list[str]] = []
    for claim in claims:
        name = str(claim["mainsnak"].get("datavalue", {}).get("value", "")).strip()
        title = "Category:" + name.removeprefix("Category:")
        if name and [title, "P373"] not in pairs:
            pairs.append([title, "P373"])
    link = str(entity.get("sitelinks", {}).get("commonswiki", {}).get("title", "")).strip()
    if link.startswith("Category:") and all(link != p[0] for p in pairs):
        pairs.append([link, "sitelink"])
    return pairs


def item_categories_api(items, session: requests.Session | None = None) -> dict[str, list[list[str]]]:
    """:func:`item_categories` through `api.php` (`wbgetentities`), not the query service: every
    item asked for gets an entry, empty where it has neither a `P373` nor a category sitelink or
    the API answers nothing for it."""
    wanted = sorted({str(q) for q in items if str(q).startswith("Q")})
    entities = read_entities(wanted, "claims|sitelinks", session)
    return {q: entity_categories(entities[q]) if q in entities else [] for q in wanted}


@dataclass
class WalkEvidence:
    """What the checks need to know about the world, gathered by the caller (`cli`).

    Every filename is :func:`src.infobox.normalise`'d by the caller's helpers; this module only
    compares. ``filled`` is the roles some asset layer already fills, per code - empty for the
    undecided pairs the walk is for, filled where a region was named to be walked anyway.
    """

    rejected: set = field(default_factory=set)            # (code, role, filename)
    chosen: dict = field(default_factory=dict)            # (code, role) -> filename, a person's
    file_categories: dict = field(default_factory=dict)   # filename -> [category]
    licences: dict = field(default_factory=dict)          # filename -> {licence, credit, ...}
    capital_files: dict = field(default_factory=dict)     # code -> {filename}
    capitals: dict = field(default_factory=dict)          # code -> [capital names]
    regions: dict = field(default_factory=dict)           # code -> [names it goes by]
    is_type: object = None                                # english.Vocabulary.is_type
    native: dict = field(default_factory=dict)            # code -> the country's type words
    own: dict = field(default_factory=dict)               # code -> {role: {filename}}
    coextensive: dict = field(default_factory=dict)       # code -> why it is its capital
    used: dict = field(default_factory=dict)              # filename -> code carrying it
    on_card: dict = field(default_factory=dict)           # (code, role) -> filename on the card
    national: dict = field(default_factory=dict)          # alpha-3 -> {filename}
    filled: dict = field(default_factory=dict)            # code -> {"flag", "emblem"}
    ruled: set = field(default_factory=set)               # (code, "flag"|"emblem")
    asked: dict = field(default_factory=dict)             # (code, "flag"|"emblem") -> question


WALK_ASSET_ROLE = {"flag": "flag", "arms": "emblem"}


def judge_walk(finds, evidence: WalkEvidence) -> list[dict]:
    """One offers row per find, its state the first refusal that explains it, else `offer`.

    The order is the infobox scan's (:func:`src.infobox.scan`): what a person already ruled, then
    what the file itself says (a map, not current, a logo, a photograph), then whose it is (the
    capital's, the country's, another region's), then the looks, the licence, and last the
    rulings and questions that say nothing about the file. A file the walk found twice for one
    region is one row. Then a file offered to two regions is nobody's (`another-regions`), and
    ``rivals`` counts the offers standing for the same region and role - more than one is a
    choice for a reading.
    """
    from .infobox import (DETAIL_LOGO, DETAIL_PLACEHOLDER, LOGO_OR_WORDMARK, STATE_CHOSEN_DETAIL,
                          COEXTENSIVE_WITH_CAPITAL, is_placeholder, looks_like_the_capitals,
                          names_the_type, names_the_region_not_the_capital, normalise)
    from .notedata import country_of

    ev = evidence
    rows: list[dict] = []
    for f in finds:
        name = normalise(f.filename)
        role, asset_role, code = f.role, WALK_ASSET_ROLE[f.role], f.code
        country = country_of(code)
        extension = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        cats = ev.file_categories.get(f.filename, ev.file_categories.get(name, []))
        lic = ev.licences.get(f.filename, ev.licences.get(name, {})) or {}
        regions = [n for n in ev.regions.get(code, ()) if n]
        towns = list(ev.capitals.get(code, ()))
        native = tuple(ev.native.get(code, ()))
        own = {r: {normalise(n) for n in names} for r, names in ev.own.get(code, {}).items()}
        its_own = any(name in names for names in own.values())
        one_place = ev.coextensive.get(code, "") or COEXTENSIVE_WITH_CAPITAL.get(code, "")
        same_place = one_place if (its_own or not own.get(role)) else ""
        exempt = its_own or bool(same_place)
        capital_shows = {normalise(n) for n in ev.capital_files.get(code, ())}
        holder = ev.used.get(name, "")
        hits = [c for c in cats if NOT_CURRENT_CATEGORY.search(c) or PROPOSAL_CATEGORY.search(c)]
        town = "" if exempt else looks_like_the_capitals(name, regions, towns, ev.is_type, native)
        theirs = {normalise(n) for n in ev.national.get(country, ())}

        if (code, role, name) in ev.rejected:
            state, detail = WALK_REJECTED, "already ruled `reject`"
        elif is_placeholder(name):
            state, detail = WALK_PLACEHOLDER, DETAIL_PLACEHOLDER
        elif normalise(ev.chosen.get((code, role), "")) == name:
            state, detail = WALK_OFFER, STATE_CHOSEN_DETAIL
        elif normalise(ev.on_card.get((code, role), "")) == name:
            state, detail = WALK_ON_ITS_CARD, "already this region's card in this role"
        elif NOT_THE_PICTURE.search(re.sub(r"\.[A-Za-z0-9]+$", "", name)):
            state, detail = WALK_NOT_PICTURE, "the filename says it is a map, a stamp or a sheet"
        elif NOT_CURRENT.search(name):
            state, detail = WALK_NOT_CURRENT, SET_ASIDE_NOT_CURRENT
        elif PAST_POLITY_CATEGORY.search(name):
            state, detail = WALK_NOT_CURRENT, "the filename names a past polity (a dynasty, an empire)"
        elif hits:
            state, detail = WALK_NOT_CURRENT, f"{SET_ASIDE_CATEGORY}: {hits[0]}"
        elif LOGO_OR_WORDMARK.search(name):
            state, detail = WALK_LOGO, DETAIL_LOGO
        elif extension in PHOTO_FORMATS:
            state, detail = WALK_PHOTO, DETAIL_PHOTO
        elif (name in capital_shows and not exempt
              and not names_the_type(name, ev.is_type, native)
              and not names_the_region_not_the_capital(name, regions, towns)):
            state, detail = WALK_CAPITAL, "the same file the capital's own article shows"
        elif code != country and name in theirs:
            state, detail = WALK_NATIONAL, f"the file {country}'s own card carries"
        elif holder and holder != code:
            state, detail = WALK_DUPLICATE, f"already the card for {holder}"
        elif holder == code:
            state, detail = WALK_OWN_CARD, "already this region's card in the other role"
        elif town:
            state, detail = WALK_LOOK, town
        elif not lic.get("licence"):
            state, detail = WALK_NO_LICENCE, SET_ASIDE_NO_LICENCE
        elif is_unfree(lic):
            state, detail = WALK_NO_LICENCE, SET_ASIDE_NONFREE
        elif is_us_only(lic):
            state, detail = WALK_NO_LICENCE, SET_ASIDE_US_ONLY
        elif asset_role in ev.filled.get(code, ()):
            state, detail = WALK_FILLED, "an asset layer already fills this role"
        elif (code, asset_role) in ev.ruled:
            state, detail = WALK_RULED, "ruled to have none in no_image.tsv"
        elif (code, asset_role) in ev.asked:
            state, detail = WALK_ASKED, f"an open question in questions.tsv on {ev.asked[(code, asset_role)]}"
        else:
            state, detail = WALK_OFFER, (f"coextensive with its capital: {same_place}"
                                         if same_place and (town or name in capital_shows) else "")
        rows.append({
            "code": code, "role": role, "name": regions[0] if regions else "",
            "country": country, "file": name, "format": extension, "state": state,
            "detail": detail, "category": f.category.removeprefix("Category:"), "how": f.how,
            "root": f.root.removeprefix("Category:"), "via": f.via, "depth": f.depth,
            "rivals": 0, "licence": lic.get("licence", ""), "credit": lic.get("credit", ""),
            "page": lic.get("source") or FILE_PAGE + quote(name.replace(" ", "_")), "layers": "",
        })
    return settle_walk(rows)


def settle_walk(rows: list[dict]) -> list[dict]:
    """A file offered to two regions is nobody's; then count each pair's standing offers."""
    takers: dict[str, set[str]] = {}
    for row in rows:
        if row["state"] == WALK_OFFER:
            takers.setdefault(row["file"], set()).add(row["code"])
    for row in rows:
        others = takers.get(row["file"], set()) - {row["code"]}
        if row["state"] == WALK_OFFER and others and row["detail"] != _chosen_detail():
            row["state"] = WALK_DUPLICATE
            row["detail"] = f"also found for {', '.join(sorted(others))}; whose it is is a person's call"
    standing: dict[tuple[str, str], int] = {}
    for row in rows:
        if row["state"] == WALK_OFFER:
            standing[(row["code"], row["role"])] = standing.get((row["code"], row["role"]), 0) + 1
    for row in rows:
        row["rivals"] = standing.get((row["code"], row["role"]), 0)
    return sorted(rows, key=lambda r: (r["code"], r["role"], r["state"] != WALK_OFFER, r["file"]))


def _chosen_detail() -> str:
    from .infobox import STATE_CHOSEN_DETAIL

    return STATE_CHOSEN_DETAIL


def refuse_walk_pictures(rows: list[dict], file_of, national_file_of, other_role_files) -> list[dict]:
    """The two checks that need the bytes, on the offers still standing.

    ``file_of(row)`` is the stored candidate; ``national_file_of(country, role)`` the country's own
    picture for the role; ``other_role_files(code, role)`` the region's pictures in the
    *other* role - one picture on a flag card and an emblem card of one region teaches nothing.
    Both at :data:`src.infobox.SAME_PICTURE_AT`, measured for exactly this question.
    """
    from .infobox import SAME_PICTURE_AT
    from .notedata import country_of
    from .reattribute import distance, open_any, thumbnail

    cache: dict[str, object] = {}

    def thumb(path):
        key = str(path)
        if key not in cache:
            image = open_any(Path(path))
            cache[key] = thumbnail(image) if image is not None else None
        return cache[key]

    for row in rows:
        if row["state"] != WALK_OFFER:
            continue
        mine = file_of(row)
        if mine is None:
            continue
        own = thumb(mine)
        if own is None:
            continue
        country = country_of(row["code"])
        theirs = national_file_of(country, row["role"]) if row["code"] != country else None
        if theirs is not None and thumb(theirs) is not None:
            gap = distance(own, thumb(theirs))
            if gap <= SAME_PICTURE_AT:
                row["state"] = WALK_NATIONAL
                row["detail"] = f"the same picture as {Path(theirs).name}, distance {round(gap, 1)}"
                continue
        for other in other_role_files(row["code"], row["role"]):
            if thumb(other) is None:
                continue
            gap = distance(own, thumb(other))
            if gap <= SAME_PICTURE_AT:
                row["state"] = WALK_OWN_CARD
                row["detail"] = f"the same picture as its card {Path(other).name}, distance {round(gap, 1)}"
                break
    return settle_walk(rows)


def write_category_offers(rows, reports_dir: Path, codes=None) -> Path:
    """`reports/commons_category_offers.tsv`, merged by region: a walk of one country keeps the
    rest of the list as it was."""
    path = Path(reports_dir) / CATEGORY_OFFERS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    kept: list[dict] = []
    if codes is not None and path.exists():
        scope = set(codes)
        kept = [r for r in csv.DictReader(io.open(path, encoding="utf-8-sig", newline=""),
                                          delimiter="\t") if r.get("code") not in scope]
    rows = sorted(kept + [dict(r) for r in rows],
                  key=lambda r: (r["code"], r["role"], r["state"] != WALK_OFFER, r["file"]))
    with safewrite.text_file(path, encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CATEGORY_OFFER_COLUMNS, delimiter="\t",
                                lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path


def read_category_offers(path: Path) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    return list(csv.DictReader(io.open(path, encoding="utf-8-sig", newline=""), delimiter="\t"))
