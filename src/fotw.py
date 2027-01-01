"""Flags of the World's pages on each country's first-level subdivisions, stored as text a reading can cite.

Approved 2026-09-26 by Jens Nordmark (@nordmarj): **text only, no images, no bulk crawl** - and, the
same day, **every first-level subdivision's page**, because that is where the textual specifications
live (construction sheets, colours, adoption dates, "no official flag"), fetched slowly::

    uv run python -m src.fotw --pull-ids                 # Wikidata's FOTW ids for our regions' flags
    uv run python -m src.fotw --wikipedia-ids            # the FOTW pages our regions' stored Wikipedia pages cite
    uv run python -m src.fotw --plan [ISO3 ...]          # country + index pages; plan.tsv; an estimate
    uv run python -m src.fotw --plan --offline           # the same from stored pages only, merged; no lock
    uv run python -m src.fotw --fetch [ISO3 ...]         # ... then every planned page; resumable
    uv run python -m src.fotw --remap                    # re-derive codes offline; unmapped.tsv
    uv run python -m src.fotw --status
    uv run python -m src.fotw --import-readings DIR --reader "an agent" [--apply]
    uv run python -m src.fotw --stage-images PICKS.tsv --fetched DIR [--apply]   # pictures: see below
    uv run python -m src.fotw --fetch-more [ISO3 ...] [--every-country] [--estimate]   # pages the cap left
    uv run python -m src.fotw --owner-list PAGES.tsv --ruled DATE [--apply]   # plan named pages for --fetch-more
    uv run python -m src.fotw --site-indexes [--estimate]   # FOTW's keyword index pages, into data/fotw/site/
    uv run python -m src.fotw --mirror-images [ISO3 ...] [--joined-only] [--seed DIR] [--estimate]
    uv run python -m src.fotw --images-status
    uv run python -m src.fotw --image-share [--report TSV]   # FOTW's 5%, on what the deck ships; exits 1 above

**Its images became a source on 2026-10-19** (ruled by Jens Nordmark (@nordmarj) on FOTW's copyright
page): the text store stays as it is, and a picture a reader picked off a stored page is staged into the
last layer, `data/fotw_images/`, for a role no other layer fills - see "images (2026-10-19)" below.

**FOTW's terms are used as written, no longer narrowed** (ruled 2026-10-21 by Jens Nordmark
(@nordmarj), overturning "text only, no bulk crawl"): every stored page's pictures are mirrored into
`data/fotw/images/` (see "the image mirror"), the subdivision pages the plan's cap left are stored
(`--fetch-more`, only in a country with a region still lacking a page unless `--every-country`), page by
page with robots.txt obeyed and a polite delay; **the 5% counts what the deck ships, never the store**
(`--image-share`, and a build stops past it). Nothing is staged by the mirror: which picture a card takes
is still a pick, checked by `--stage-images`.

**FOTW is one compiler's evidence, not an authority.** It is a volunteer collection of reports and
carries proposals and inventions beside flags in use - the Oecusse flag the deck refused was drawn by
an FOTW contributor, sent to the government and never used. A page says what its
contributors reported and when; weigh it like any single source.

What is fetched
---------------

Only FOTW's own links, from its country index (`country.html`), plus the pages a code join names:

1. ``country`` - the country's page, ``<alpha-2>.html``, for every country-level card of the deck,
   where the country index links it (:data:`NON_ISO_COUNTRY_PAGES` for Kosovo); a country
   it does not link takes the one page its own Wikidata items name (Northern Cyprus, ``cy-trnc``).
   A country-level card with no first-level unit in the deck (Aruba, Hong Kong, Monaco) takes that
   page and nothing below it: no index of it is read and no page it links is planned.
2. ``subdivision-index`` - pages the country page links under FOTW's name for an index: ``xx-.html``
   (its subdivisions page), ``xx_index.html`` (the national index), ``xx-state.html``,
   ``xx-prov.html``, ``fr-reg.html`` and the like (:data:`INDEX_TOKEN`), or whose link text says it is
   one (:data:`INDEX_TEXT`: ``cn-l0001`` "Index of Pages", ``cz-re`` "Czech Regions"), and one step
   further.
3. ``subdivision`` - pages an index links in FOTW's first-level name shape, ``xx-<token>.html`` with a
   single hyphen (FOTW nests a lower tier as ``us-wa-ki.html``), less municipal indexes
   (``us-wamun``, ``sk-munab``), history and years (:func:`subdivision_token`); the country page's own
   such links where no index has any (Micronesia, Guam, Mayotte); the links of a stored **list page**
   (:func:`is_list_page`, ruled 2026-10-27: `mk-munic` "North Macedonia: Municipal flags"), judged as an
   index's, a crowded list's left ``list-over-cap``; **plus every page a code join names
   for one of our regions** - Wikidata's P3089 or a region's own Wikipedia page - linked or not. Where
   one index links more first-level-shaped pages than :func:`allowance` of the unit count - Estonia and
   France list a second tier in the same shape - only its pages a code join names, or the country's
   verified :data:`FIRST_LEVEL_PATTERNS` (Romania's two-letter counties), are fetched, and the rest
   wait in `plan.tsv` as ``over-cap``.
4. ``specification`` - a page a subdivision page links whose link text says construction or
   specification (:data:`SPEC_TEXT`), in the same country's pages. It takes its subdivision's codes.

Nothing further is followed: no municipality, no district, no history page, no image.

A page's codes: never by name
-----------------------------

``mapped_by`` says how, in this order (:func:`map_page`):

``wikidata-P3089``
    A region's Wikidata item (``reports/wikidata.json``, the join every pipeline uses) - or its flag
    item, ``P163`` - carries ``P3089`` naming the page. Verified 2026-09-26: P3089 is "Flags of the
    World ID", and it sits mostly on the *flag* item (``flag of Shimane Prefecture``: ``jp-32``).
``wikipedia-link``
    A region's **own** stored Wikipedia page - its article, or the flag or arms page the mirror files
    under that region alone - cites the page, by a ``{{FOTW}}`` template or a URL on FOTW or one of
    its mirrors (``wikipedia_ids.tsv``, :func:`pull_wikipedia_ids`). The mirror joins those pages to
    the region by Wikidata item, so this is a code join end to end; never a country page, a gallery
    or a list, and the uniqueness rules of :func:`wiki_ids_by_page` hold.
``iso-crosswalk``
    The page's **text** labels an ISO 3166-2 code (``ISO 3166-2: DE-BY``), which reaches our code as
    every other external join does: the code itself for an ISO-keyed region, else an **agreed**
    crosswalk key (``key_verdict`` = ``agreed``, or `crosswalk.CONFIRMED_KEYS`), through
    `iso3166_2.RENAMED`; a disagreed, refused or one-source key does not count.
``reading``
    A reader's link, committed in ``assets/notes/fotw_links.tsv`` (:data:`LINK_COLUMNS`) because it
    is a judgement rather than a fetch: a reader read the stored page and quoted, verbatim,
    what ties it to the region. **Used only where the three code joins give nothing** - for the page
    and for the region. A reading that disagrees with a code join maps the page to nothing
    (``conflict``, with the reading in ``conflicts.tsv``'s ``reading`` column); one that agrees
    changes nothing. Only ``high`` and ``medium`` rows count, never a row on a page its title marks
    obsolete, and a row naming a dead code or an unknown page refuses the whole table
    (:func:`load_links`). ``--import-readings`` fills it from readers' TSVs (:func:`import_readings`),
    appending, never re-sorting. **A row may name a ``section`` of a list page** (ruled 2026-10-27 by
    Jens Nordmark (@nordmarj)): an anchor on the page (``kz-oblys#abai``), one row for each region whose
    section the reader confirmed, so a list or index page maps to several regions; a region takes only
    its own section's pictures (:func:`check_pick`).
``none``
    None of them. Where any two answer and disagree the page maps to nothing, reads ``conflict`` and
    is listed in ``conflicts.tsv``.

**FOTW's page name is not used as an ISO code**, though it often looks like one (``jp-13``,
``us-wa``): measured 2026-09-26, ``de-st`` is Starnberg County while ``DE-ST`` is Saxony-Anhalt,
whose page is ``de-sy``. A code that fits by coincidence is the name join in another form.

A ``country`` page's code is the country card's own, by its ISO 3166-1 page name: ``iso3166-1``.

Storage, citing and politeness
------------------------------

``data/fotw/<ISO3>/<page>.html`` as served, ``<page>.txt`` its visible text as
:func:`src.snapshot.html_text` extracts it; ``index.tsv`` (:data:`COLUMNS`); ``plan.tsv``;
``validators.tsv``; ``wikidata_ids.tsv``; ``wikipedia_ids.tsv``; ``unmapped.tsv``; ``conflicts.tsv``; ``fetch.log``;
``README.md``. A page is cited ``web:<sha16>`` - the first 16 hex digits of the SHA-256 of the bytes
served, as :mod:`src.snapshot` cites - and `--apply-reading` finds it through :func:`load_web`. A
refreshed page whose bytes changed keeps its old text in ``superseded/``, so an old cite resolves.

robots.txt is read first and obeyed, its Crawl-delay too; one connection, one request at a time, at
least :data:`DELAY_SECONDS` apart, with the project's User-Agent; exponential backoff on a 429, a 5xx
or a connection error, a 10-minute pause after :data:`FAILURES_BEFORE_PAUSE` pages in a row fail, and
a clean stop after :data:`PAUSES_BEFORE_STOP` such pauses. A stored page is never requested again
unless ``--refresh``, and then conditionally. A rerun resumes where the last stopped.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse
from . import safewrite, snapshot
from . import judgements as _judgements
from . import datasets, inputs

BASE = "https://www.crwflags.com/fotw/flags/"
ROBOTS = "https://www.crwflags.com/robots.txt"
HOSTS = ("www.crwflags.com", "crwflags.com")
PATH_PREFIX = "/fotw/flags/"
COUNTRY_INDEX = "country"                 # FOTW's alphabetical country index, the one entry point

ROOT = datasets.path("fotw")
INDEX = "index.tsv"
COLUMNS = ("url", "page", "iso3", "codes", "kind", "title", "fetched", "http_status", "sha16", "bytes",
           "mapped_by")
PLAN = "plan.tsv"
PLAN_COLUMNS = ("iso3", "page", "kind", "found_on", "decision")
VALIDATORS = "validators.tsv"
VALIDATOR_COLUMNS = ("page", "etag", "last_modified")
IDS = "wikidata_ids.tsv"
ID_COLUMNS = ("code", "item", "via", "fotw_id")
UNMAPPED = "unmapped.tsv"
UNMAPPED_COLUMNS = ("iso3", "code", "name", "fotw_pages_for_country")
CONFLICTS = "conflicts.tsv"
CONFLICT_COLUMNS = ("page", "iso3", "wikidata_P3089", "wikipedia_link", "iso_crosswalk", "reading", "why")
LINKS = datasets.resolve("assets/notes/fotw_links.tsv")   # committed: a reader's link is a judgement, not a fetch
LINK_COLUMNS = ("code", "page", "confidence", "evidence", "cite", "reader", "date", "note")
# `section` (ruled 2026-10-27 by Jens Nordmark (@nordmarj)): a reader's link may name one section of a list
# page - the anchor FOTW gives it, `<a name="abai">` - one row for each region whose section it is. Appended
# after `note`, so a table without it (Heraldry of the World's, which reads these columns too) still reads.
SECTION = "section"
LINK_SECTION_COLUMNS = (*LINK_COLUMNS, SECTION)
CONFIDENCES = ("high", "medium", "low")
USABLE = ("high", "medium")                    # a `low` row is kept in the table and never used
READER_COLUMNS = ("code", "page", "confidence", "evidence", "note")
READER_SECTION_COLUMNS = (*READER_COLUMNS, SECTION)
SUPERSEDED = "superseded.tsv"             # rows of `COLUMNS` for a page whose bytes later changed
SUPERSEDED_DIR = "superseded"
README = "README.md"
LOG = "fetch.log"
LOCK = ".lock"

COUNTRY, SUBDIVISION_INDEX, SUBDIVISION, SPECIFICATION = ("country", "subdivision-index", "subdivision",
                                                          "specification")
KINDS = (COUNTRY, SUBDIVISION_INDEX, SUBDIVISION, SPECIFICATION)
# The kinds whose `codes` give a region a page: an index only through a reader's section links (2026-10-27).
MAPPED_KINDS = (SUBDIVISION_INDEX, SUBDIVISION, SPECIFICATION)
FETCH, OVER_CAP = "fetch", "over-cap"
# Plan decision of a page only a crowded *list* page links (:func:`plan_subdivisions`): the list names a
# second tier in the first level's shape (Slovenia's `si-munic`, 222 municipalities beside 12 regions), so
# - unlike an index's over-cap pages - `--fetch-more` leaves these where they are.
LIST_OVER_CAP = "list-over-cap"
MORE = "more"                # plan decision of a page `--fetch-more` stored (the 2026-10-21 ruling)
# Plan decision of a page a ruling named for fetching, as `owner-list:<ruling date>` (:func:`owner_list_plan`):
# the 97 pages of the list ruled 2026-10-27 by Jens Nordmark (@nordmarj) ("fetch all 259 class-2 pages") that
# no index or list links in the first level's shape. `--fetch-more` takes them in any country.
OWNER_LIST = "owner-list"
FOUND_BY_OWNER = "owner-list"            # `found_on` of a page on a ruled list that no stored page plans
MORE_REPORT = "more.tsv"      # every page `--fetch-more` stored, and what it joined
MORE_COLUMNS = ("iso3", "page", "title", "codes", "mapped_by")
BY_P3089, BY_WIKIPEDIA, BY_ISO, BY_COUNTRY, BY_NONE, CONFLICT = (
    "wikidata-P3089", "wikipedia-link", "iso-crosswalk", "iso3166-1", "none", "conflict")
BY_READING = "reading"        # `assets/notes/fotw_links.tsv`, a reader's committed link (:func:`load_links`)
CODE_JOINS = (BY_P3089, BY_WIKIPEDIA, BY_ISO)
NOT_CURRENT = "not-current"   # `mapped_by` of a page its own title marks obsolete or historical
# A region's own Wikipedia page citing a FOTW page that is not the region's, found by reading both:
# (our code, FOTW page) -> why. Keyed on the pair, so the page stays free for its own region and the
# region for its own page. Each entry is a pair on which the Wikipedia join and a reader disagree.
# The rows: assets/notes/card_rulings.tsv, rows `fotw-cite-refused`.
WIKI_CITES_REFUSED = _judgements.loaded()['fotw.WIKI_CITES_REFUSED']
FOUND_BY_WIKIDATA = "wikidata-P3089"      # `found_on` of a page only Wikidata names
FOUND_BY_WIKIPEDIA = "wikipedia-link"     # `found_on` of a page only a region's Wikipedia page cites

DELAY_SECONDS = 5.0
TIMEOUT_SECONDS = 60
BACKOFF_SECONDS = (10, 20, 40, 80, 160)   # exponential, after a 429, a 5xx or a connection error
FAILURES_BEFORE_PAUSE = 3                 # pages in a row that fail after every retry
PAUSE_SECONDS = 600
PAUSES_BEFORE_STOP = 3
LOCK_STALE_SECONDS = 1800
SHA_DIGITS = 16

# A page name this store keeps: FOTW's lowercase names without the punctuation it uses for
# organisations, military, maritime and the rest (`us^mil`, `ee~`, `ke}kanu`) - none is a subdivision.
PAGE_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
# The rows: assets/notes/dataset_codes.tsv, rows `fotw country-page`.
NON_ISO_COUNTRY_PAGES = _judgements.loaded()['fotw.NON_ISO_COUNTRY_PAGES']
# The token after ``xx-`` or ``xx_`` in FOTW's name for an index of subdivisions. Empty only after a
# hyphen: ``xx-.html`` is the subdivisions page, while ``xx_.html`` is an organisations index.
# `depts` stays out: France's départements are its second tier.
INDEX_TOKEN = re.compile(
    r"^(?:sub\w*|index|states?|provs?|provinces?|regs?|regions?|departments?|dpts?|counties|county|"
    r"cantons?|distr\w*|dist|divs?|divisions?|parish\w*|islands?|oblast\w*|emir\w*|atolls?|"
    r"terr\w*|pref\w*|voiv\w*|list|_list)$")
# `isl` names an islands index only after an underscore (`vn_isl`); after a hyphen it is a unit -
# `pk-isl` is Islamabad, which the hyphen rule alone would read as an index.
INDEX_TOKEN_UNDERSCORE = re.compile(r"^isl$")
# FOTW's link text for an index its page name does not announce, read off the stored country pages
# on 2026-09-26: `cn-l0001` and `no-l0001` "Index of Pages", `bd_` "Bangladesh: Index of Pages",
# `cz-re` "Czech Regions", `sk-mun` "Slovakian regions and districts", `sk-rf` "Slovakian regional
# flags", `il-` "Subnational Flags". A text rule never reaches a history page, a municipal index or a
# page of governors' or princely states' flags (:data:`NOT_INDEX_TEXT`). "Districts" and "counties"
# are left to the page-name rule: as link text they named second tiers - Germany's `de-3`
# "Counties", Sierra Leone's `sl-` "District flags" beside its five provinces.
INDEX_TEXT = re.compile(
    r"\bindex of (?:all )?(?:the )?(?:pages|flags)\b|\bsub-?divisions\b|\bsub-?national\b|"
    r"\b(?:regions|provinces|provincial flags|regional flags|states|"
    r"governorates|departments|prefectures|cantons|parishes|emirates|oblasts|voivodeships)\b", re.I)
NOT_INDEX_TEXT = re.compile(r"pre-|princely|histor|former|colonial|governor|government|self-proclaimed|"
                            r"municipal|\bcit(?:y|ies)\b|\btowns?\b|villages?|bibliograph", re.I)
# Single-hyphen tokens that are not a first-level unit on any index read: head of state, history,
# law, forces, a lower tier's own index.
NOT_A_UNIT = frozenset({
    "pres", "presi", "pres2", "hist", "histo", "hist2", "ehist", "law", "pol", "police", "mil", "army",
    "navy", "af", "gov", "govt", "royal", "unof", "unoff", "city", "cities", "mun", "muni", "sport",
    "foot", "col", "colon", "princ", "reint", "pm", "vp", "mod", "rank", "cinc", "depts", "ville",
    "monum", "minis", "fiftr", "overs", "imp", "ottom",
    # read off the country pages taken as an index where no index exists (2026-09-26)
    "polit", "post", "var", "round", "arms", "coa", "days", "rules", "early", "new", "king", "qe2",
    "govg", "govnr", "ww2",
})
LOWER_TIER = re.compile(r"(?:mun|mu\d|muni|cnty|cities|towns)$")
YEAR = re.compile(r"(?:1[5-9]|20)\d\d")
# A card's own code, ISO-shaped: its tail up to four characters (`secondlevel._CODE_RE`). The patterns below read
# ISO 3166-2 codes out of a page's text, whose tails are one to three characters.
ISO_KEY = re.compile(r"^[A-Z]{2}-[A-Z0-9]{1,4}$")
# Link text naming a separate construction or specification page.
SPEC_TEXT = re.compile(r"construct|specifica|spec\.? sheet|design sheet|colou?r spec", re.I)
# An ISO 3166-2 code the page's text labels as one: ``ISO 3166-2: DE-BY``, ``ISO code DE-BY``, and
# Canada's capitalised ``ISO 3166-2 Code: CA-AB``, which the lower-case `code` missed.
ISO_IN_TEXT = re.compile(r"\bISO(?:[ -]?3166(?:-2)?)?(?:\s+[Cc]ode)?\s*[:=]?\s*\(?([A-Z]{2}-[A-Z0-9]{1,3})\b")
# The subdivision part alone, where the label says 3166-2 outright: every Russian page prints
# ``ISO 3166-2 code: MOW`` (82 pages, 2026-09-27), which the prefixed pattern never read, so the ISO
# join found nothing there. The country's own alpha-2 is prefixed to it; `(?!-)` leaves a full code
# to the pattern above.
ISO_BARE_IN_TEXT = re.compile(r"\bISO[ -]?3166-2\s+[Cc]ode\s*[:=]\s*([A-Z0-9]{1,3})\b(?!-)")
# A page whose own title says it is not the unit as it is now: FOTW's ``@Obsolete page`` stub, a
# ``Historic Flags of ...`` page, a ``(Traditional province, France)`` page, and a closed year range -
# ``Western State, Nigeria (1967 - 1970)``, ``Republic of Hatay (1937-1939)``. Measured 2026-09-27:
# the six such pages that held a code all held it through a region's Wikipedia page citing them, and
# all six were wrong - for two of them the current page is another (`fr-r-if`, `mx-oa`). An open range,
# ``(1976-)``, or a bare year is a date the design took, not an end, and stays.
NOT_CURRENT_TITLE = re.compile(
    r"^\s*@?Obsolete page|\bHistoric(?:al)? [Ff]lags\b|\(Traditional province\b"
    r"|\((?:1[5-9]|20)\d\d\s*[-–]\s*(?:1[5-9]|20)\d\d\)")
# A *list page* (ruled 2026-10-27 by Jens Nordmark (@nordmarj)): a stored subdivision page whose own title
# says it lists one tier's flags - FOTW titles them "<Country>: <tier> flags" or "Flags of <tier>"
# (`mk-munic` "North Macedonia: Municipal flags", `eg-gover` "Egypt: Flags of governorates", `hr-ct`
# "Croatia: County flags", `ie-lein` "Ireland: county colours of Leinster"), where a unit's own page is
# "<Name> (<type>, <Country>)". Its links are planned as an index's are (:func:`plan_subdivisions`).
# Read off the stored titles on 2026-10-27: a picture word in the plural, a tier word, and none of the
# words of a history, rank, military or village page - "Kingdom of Romania - Naval Rank flags", "Daimyo
# flags, 15th - 17th century", "Mongol villages flags" are lists, but of no tier the deck has.
LIST_TITLE = re.compile(r"\b(?:flags|emblems|arms|seals|colou?rs|logos)\b", re.I)
LIST_TIER = re.compile(r"\b(?:municipal\w*|count(?:y|ies)|councils?|governorates?|provinc\w*|regions?|regional|"
                       r"districts?|states?|departments?|prefectures?|cantons?|parish\w*|oblasts?|emirates?|"
                       r"voivodeships?|local|atolls?)\b", re.I)
NOT_LIST_TITLE = re.compile(r"histor|centur|former|colonial|kingdom|princ|royal|\brank|militar|naval|police|"
                            r"obsolete|unidentified|propos|unofficial|politic|church|\b(?:1[5-9]|20)\d\d\b", re.I)


# ---------------------------------------------------------------------------- page names and links

def page_url(page: str) -> str:
    return f"{BASE}{page}.html"


def page_of(href: str, base: str) -> str | None:
    """FOTW's page name a link points at (``us-wa`` for ``us-wa.html#top``), or None if it leaves
    ``/fotw/flags/``, is not an ``.html`` page, or has a name this store does not keep."""
    parts = urlparse(urljoin(base, href.strip()))
    if parts.scheme not in ("http", "https") or (parts.hostname or "").lower() not in HOSTS:
        return None
    path = parts.path
    if not path.startswith(PATH_PREFIX) or not path.lower().endswith(".html"):
        return None
    name = path[len(PATH_PREFIX):-len(".html")].lower()
    return name if "/" not in name and PAGE_NAME.match(name) else None


class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.anchors: list[list[str]] = []      # [href, text]
        self._open: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href")
            self._open = [href, ""] if href else None
            if self._open:
                self.anchors.append(self._open)

    def handle_endtag(self, tag):
        if tag == "a":
            self._open = None

    def handle_data(self, data):
        if self._open is not None:
            self._open[1] += data


def anchors(raw: bytes, page: str) -> list[tuple[str, str]]:
    """``(page, link text)`` for every FOTW page a stored page links, in order, each page once."""
    parser = _Links()
    parser.feed(decode(raw))
    parser.close()
    out, seen = [], set()
    for href, text in parser.anchors:
        name = page_of(href, page_url(page))
        if name and name != page and name not in seen:
            seen.add(name)
            out.append((name, " ".join(text.split())))
    return out


def links(raw: bytes, page: str) -> list[str]:
    return [name for name, _ in anchors(raw, page)]


def is_list_page(row: dict) -> bool:
    """Is this stored page a list of one tier's flags whose links are planned as an index's are - a
    subdivision page whose own title says so (:data:`LIST_TITLE`)? An index page is planned as one already."""
    title = row.get("title", "")
    return (row.get("kind") == SUBDIVISION and row.get("http_status") == "200" and bool(LIST_TITLE.search(title))
            and bool(LIST_TIER.search(title)) and not NOT_LIST_TITLE.search(title))


# ---------------------------------------------------------------------------- a section of a list page

# A named anchor - `<a name="abai">`, or any tag's `id` - where FOTW starts a section of a list page.
_ANCHOR = re.compile(r"""<(?:a\b[^>]*?\sname|[a-z][a-z0-9]*\b[^>]*?\sid)\s*=\s*"""
                     r"""(?:"([^"]*)"|'([^']*)'|([^\s>"']+))[^>]*>""", re.I | re.S)


def _named_anchors(markup: str) -> list[tuple[int, str]]:
    return [(m.start(), next(g for g in m.groups() if g is not None)) for m in _ANCHOR.finditer(markup)
            if any(g for g in m.groups())]


def section_anchors(raw: bytes) -> list[str]:
    """Every named anchor on a page, in order, each once: the sections a reader's link may name."""
    seen: list[str] = []
    for _, name in _named_anchors(decode(raw)):
        if name not in seen:
            seen.append(name)
    return seen


def section_markup(raw: bytes, anchor: str) -> str | None:
    """The HTML of one section of a page: from the first tag carrying the named `anchor` to the first
    later tag carrying a *different* one (FOTW repeats a section's anchor on its variants - `kz-oblys`
    names both Akmola headings `akmola`), else to the end of the page. None where the page has no such
    anchor. The cut errs short: a sub-anchor inside a unit's section ends it, so a section is never
    given another unit's pictures - the over-assignment the 2026-10-27 ruling forbids."""
    markup = decode(raw)
    marks = _named_anchors(markup)
    start = next((at for at, name in marks if name == anchor), None)
    if start is None:
        return None
    end = next((at for at, name in marks if at > start and name != anchor), len(markup))
    return markup[start:end]


def section_text(raw: bytes, anchor: str) -> str | None:
    """A section's visible text, extracted as :func:`page_text` extracts a page's; None without the anchor."""
    markup = section_markup(raw, anchor)
    if markup is None:
        return None
    return page_text(f"<html><body>{markup}</body></html>".encode("utf-8"), "utf-8")[1]


def section_pictures(raw: bytes, anchor: str) -> list[dict]:
    """The pictures in one section of a page (:func:`pictures`, cut by :func:`section_markup`); none
    where the page has no such anchor."""
    markup = section_markup(raw, anchor)
    if markup is None:
        return []
    return pictures(f"<html><body>{markup}</body></html>".encode("utf-8"))


def is_index_page(name: str, cc: str) -> bool:
    """Is `name` FOTW's name for an index of the country `cc`'s subdivisions (or its national index)?"""
    if name == f"{cc}-":
        return True
    for sep in ("-", "_"):
        if name.startswith(cc + sep):
            token = name[len(cc) + 1:]
            return bool(token) and bool(INDEX_TOKEN.match(token) or
                                        (sep == "_" and INDEX_TOKEN_UNDERSCORE.match(token)))
    return False


def is_index_link(name: str, text: str, cc: str) -> bool:
    """Is a link to `name` with link text `text` an index of the country `cc`'s subdivisions - by
    FOTW's page name (:func:`is_index_page`), or, for a page in the country's own namespace, by what
    the link says it is (:data:`INDEX_TEXT`)?"""
    if is_index_page(name, cc):
        return True
    token = name[len(cc) + 1:]
    # By text only `xx-<token>` with no second hyphen, or the bare `xx_`: `ar-a-` and `pl-ds-` are
    # indexes of one province's departments or counties - the second tier - and an underscore with a
    # token names an organisation (`ae_post` "Emirates Post", `us_cos`).
    if name.startswith(cc + "-"):
        if "-" in token:
            return False
    elif name != cc + "_":
        return False
    if "hist" in name or YEAR.search(token):
        return False
    return bool(INDEX_TEXT.search(text or "")) and not NOT_INDEX_TEXT.search(text or "")


def subdivision_token(name: str, cc: str) -> str | None:
    """The token of a page in FOTW's first-level name shape, else None: ``<cc>-<token>`` (``us-wa``),
    or ``<cc>-<letter>-<token>`` where one letter marks the tier (France's regions are ``fr-r-br``).
    FOTW nests a lower tier under its parent's token - ``us-wa-ki``, ``fr-34-mp`` - which neither
    shape admits."""
    if not name.startswith(cc + "-"):
        return None
    token = name[len(cc) + 1:]
    marked = re.fullmatch(r"[a-z]-([a-z0-9]+)", token)
    if marked:
        token = marked.group(1)
    if (not re.fullmatch(r"[a-z0-9]+", token) or token in NOT_A_UNIT or token.startswith("his")
            or re.fullmatch(r"l\d{4}", token)
            or YEAR.search(token) or LOWER_TIER.search(token) or token.startswith("mun")):
        return None
    return token


# ---------------------------------------------------------------------------- our regions

@dataclass
class Regions:
    """What the mapping needs to know about the deck, read once."""
    by_country: dict[str, list[str]] = field(default_factory=dict)   # ISO3 -> level-1 codes
    iso_to_code: dict[str, str] = field(default_factory=dict)        # an agreed ISO key -> our code
    names: dict[str, str] = field(default_factory=dict)              # code -> #name, for the report only
    countries: list[str] = field(default_factory=list)               # every country-level card's code
    second: set[str] = field(default_factory=set)                    # the second-level cards among `by_country`
    second_parent: dict[str, str] = field(default_factory=dict)      # a second-level card -> its first-level card

    def nested_tokens(self, iso3: str, page_codes: dict[str, str]) -> dict[str, set[str]]:
        """``a first-level unit's page -> the page tokens of the second-level cards under that unit``.

        FOTW nests a lower tier under its parent's page name (``es-an-al`` below ``es-an``). ``page_codes``
        is ``page -> codes`` as the store's joins left them, so the parent is a **joined** page - the one
        mapped to the first-level card that `second_level_units.tsv` gives as the card's parent - and the
        token is the card's ISO 3166-2 suffix, lower-cased (``ES-AL`` below ``ES-AN`` -> ``al``). It only
        plans a fetch (:func:`plan_subdivisions`); the page's codes still come from a join.
        """
        under: dict[str, set[str]] = {}
        for code in self.by_country.get(iso3, []):
            parent = self.second_parent.get(code)
            if code in self.second and parent and ISO_KEY.match(code):
                under.setdefault(parent, set()).add(code.split("-", 1)[1].lower())
        out: dict[str, set[str]] = {}
        for page, codes in page_codes.items():
            found = (codes or "").split()
            if len(found) == 1 and found[0] in under:
                out[page] = set(under[found[0]])
        return out

    def units(self, iso3: str) -> int:
        """The country's first-level units. A second-level card is not counted: the allowance an index is
        judged by is the first level's, so a country's second tier never widens it."""
        return sum(1 for code in self.by_country.get(iso3, []) if code not in self.second)

    def second_tokens(self, iso3: str) -> set[str]:
        """The ISO 3166-2 suffixes of the country's second-level cards, lower-cased (``FR-2A`` -> ``2a``):
        the page tokens a crowded index gives up for that tier (:func:`plan_subdivisions`)."""
        return {code.split("-", 1)[1].lower() for code in self.by_country.get(iso3, [])
                if code in self.second and ISO_KEY.match(code)}

    def planned_countries(self) -> list[str]:
        """Every country a plan covers: each with a first-level unit, and each country-level card."""
        return sorted(set(self.by_country) | set(self.countries))


def load_regions(notes_path: Path | None = None, crosswalk_path: Path | None = None,
                 second_path: Path | None = None) -> Regions:
    """Every level-1 region of the deck, and the ISO 3166-2 key that reaches each. The second-level cards
    (``second_level_units.tsv``, beside the notes) are regions of their country too, and marked as that tier.

    A region's key is its own code where that is ISO-shaped, else an **agreed** crosswalk key (a
    one-source key only where `crosswalk.CONFIRMED_KEYS` records a person's reading of it). A key two
    regions share names neither.
    """
    from . import notedata

    notes_path = notes_path or datasets.resolve("assets/notes/regions.tsv")
    crosswalk_path = crosswalk_path or Path("reports/crosswalk.json")
    try:
        with open(crosswalk_path, encoding="utf-8") as handle:
            matches = json.load(handle).get("matches", [])
    except OSError:
        matches = []
    try:
        from .crosswalk import CONFIRMED_KEYS
    except Exception:                                # noqa: BLE001 - the table, without its heavy imports
        CONFIRMED_KEYS = {}
    agreed = {m["code"]: m["key"] for m in matches
              if m.get("key") and (m.get("key_verdict") == "agreed"
                                   or CONFIRMED_KEYS.get(m["code"], ("",))[0] == m["key"])}
    header, rows = notedata.read_table(notes_path)
    name_col = header.index("#name") if "#name" in header else None
    regions = Regions()
    keys: dict[str, list[str]] = {}
    for row in rows:
        code = row[0].strip() if row else ""
        if not code:
            continue
        if not ("." in code or "-" in code):
            regions.countries.append(code)
            continue
        regions.by_country.setdefault(notedata.country_of(code), []).append(code)
        if name_col is not None and name_col < len(row):
            regions.names[code] = row[name_col]
        key = code if ISO_KEY.match(code) else agreed.get(code, "")
        if key:
            keys.setdefault(key, []).append(code)
    regions.iso_to_code = {k: v[0] for k, v in keys.items() if len(v) == 1}
    second_path = second_path or Path(notes_path).with_name("second_level_units.tsv")
    second_rows = read_rows(second_path) if Path(second_path).exists() else []
    regions.second = {r.get("code", "") for r in second_rows}
    regions.second_parent = {r["code"]: r["parent"] for r in second_rows if r.get("code") and r.get("parent")}
    return regions


def load_item_map(report: Path | None = None, codes=()) -> dict[str, list[str]]:
    """``code -> [Wikidata items]``, as ``reports/wikidata.json`` joined them (every item kept). A report without a
    record for one of ``codes`` is refused, as a missing one is (`wikidata.require_records`)."""
    from . import wikidata

    records = wikidata.require_records(report or Path("reports/wikidata.json"), codes)
    return {r["code"]: list(r.get("item") or []) for r in records if r.get("item")}


# ---------------------------------------------------------------------------- Wikidata's FOTW ids

# Verified 2026-09-26: P3089 is "Flags of the World ID", "identifier for a flag in the Flags of the
# World database". Measured the same day, it sits on 1,193 items, and on none of our regions' own
# items: it is on the flag's item (`flag of Shimane Prefecture`, `jp-32`), which the region names
# in P163. So both are asked.
P3089_QUERY = """SELECT ?item ?via ?id WHERE {
  VALUES ?item { %s }
  { ?item wdt:P3089 ?id . BIND("item" AS ?via) }
  UNION
  { ?item wdt:P163 ?flag . ?flag wdt:P3089 ?id . BIND("P163" AS ?via) }
}"""
ID_BATCH = 200


def pull_ids(items_by_code: dict[str, list[str]], http=None, sleep=time.sleep, log=print) -> list[dict]:
    """Every region's FOTW ids, asked in batches with the project's User-Agent."""
    from .wikidata import ENDPOINT, USER_AGENT

    if http is None:
        import requests

        http = requests.Session()
    codes_of: dict[str, list[str]] = {}
    for code, items in items_by_code.items():
        for item in items:
            codes_of.setdefault(item, []).append(code)
    items = sorted(codes_of)
    rows = []
    for start in range(0, len(items), ID_BATCH):
        batch = items[start:start + ID_BATCH]
        query = P3089_QUERY % " ".join(f"wd:{i}" for i in batch)
        for attempt in range(len(BACKOFF_SECONDS) + 1):
            response = http.post(ENDPOINT, data={"query": query, "format": "json"},
                                 headers={"User-Agent": USER_AGENT,
                                          "Accept": "application/sparql-results+json"},
                                 timeout=300)
            if response.status_code == 200:
                break
            if attempt == len(BACKOFF_SECONDS):
                response.raise_for_status()
            sleep(BACKOFF_SECONDS[attempt])
        for b in response.json()["results"]["bindings"]:
            item = b["item"]["value"].rsplit("/", 1)[1]
            for code in codes_of.get(item, []):
                rows.append({"code": code, "item": item, "via": b["via"]["value"],
                             "fotw_id": b["id"]["value"]})
        log(f"P3089: {min(start + ID_BATCH, len(items))}/{len(items)} items, {len(rows)} ids")
        sleep(2)
    return sorted(rows, key=lambda r: (r["code"], r["fotw_id"], r["item"]))


def ids_by_page(rows: list[dict]) -> dict[str, set[str]]:
    """``FOTW page -> {our codes}`` from `wikidata_ids.tsv`, level-1 codes only."""
    out: dict[str, set[str]] = {}
    for r in rows:
        page = r["fotw_id"].strip().lower()
        if ("." in r["code"] or "-" in r["code"]) and PAGE_NAME.match(page):
            out.setdefault(page, set()).add(r["code"])
    return out


def country_ids(rows: list[dict]) -> dict[str, str]:
    """``ISO3 -> FOTW page`` from `wikidata_ids.tsv`'s level-0 rows, where the country's items name
    exactly one page. The fallback for a country FOTW's country index does not link (Northern
    Cyprus, `cy-trnc`)."""
    pages: dict[str, set[str]] = {}
    for r in rows:
        page = r["fotw_id"].strip().lower()
        if not ("." in r["code"] or "-" in r["code"]) and PAGE_NAME.match(page):
            pages.setdefault(r["code"], set()).add(page)
    return {code: next(iter(p)) for code, p in pages.items() if len(p) == 1}


# ---------------------------------------------------------------------------- Wikipedia's FOTW links

# A region's stored Wikipedia pages often cite FOTW: `{{FOTW|id=au-ql|title=...}}`, or a bare URL
# on one of FOTW's mirrors. The mirror files each page under the region its Wikidata item joined,
# so region -> its own page -> the FOTW page it cites is a code join end to end (approved
# 2026-09-26 by Jens Nordmark (@nordmarj)). Measured the same day over the 10,886 stored articles
# and flag, arms and gallery pages: 1,548 FOTW URLs and 324 `{{FOTW}}` templates, no other template.
WIKI_IDS = "wikipedia_ids.tsv"
WIKI_ID_COLUMNS = ("code", "wiki", "pageid", "revid", "title", "via", "fotw_id")
# The followups that are a region's own page: its flag's and its arms' sitelinks, and a flag or
# arms page its own article links. Never a gallery or a subdivision list - those are about a
# country, and would map every region to one page.
OWN_FOLLOWUP_KINDS = ("flag", "coat-of-arms", "flag-or-arms-page")
# FOTW's own host and its mirrors, all serving the same page names.
FOTW_URL = re.compile(
    r"(?:crwflags\.com/fotw/flags|fotw\.info/flags|flagspot\.net/flags|fotw\.net(?::\d+)?/flags|"
    r"fotw\.us/flags|fotw\.fivestarflags\.com)/([^\s\]|}<>\"'#?/]+?)\.html?", re.I)
FOTW_TEMPLATE = re.compile(r"\{\{\s*fotw\s*\|([^{}]*)\}\}", re.I)


def fotw_ids_in_wikitext(text: str) -> list[str]:
    """Every FOTW page a page's wikitext cites, lowercased, in order, each once: a mirror URL's page
    name, or a `{{FOTW}}` template's ``id=`` (else its first positional argument)."""
    found = [m.group(1) for m in FOTW_URL.finditer(text or "")]
    for m in FOTW_TEMPLATE.finditer(text or ""):
        args = [a.strip() for a in m.group(1).split("|")]
        named = {k.strip().lower(): v.strip() for k, _, v in (a.partition("=") for a in args if "=" in a)}
        positional = [a for a in args if "=" not in a]
        found.append(named.get("id") or (positional[0] if positional else ""))
    out = []
    for raw in found:
        page = raw.strip().lower().rstrip(").,;")
        if page.endswith((".html", ".htm")):
            page = page.rsplit(".", 1)[0]
        if PAGE_NAME.match(page) and page not in out:
            out.append(page)
    return out


def own_wikipedia_pages(mirror: Path | None = None, planned: bool = False) -> list[dict]:
    """The stored pages that are one level-1 region's own: its articles (`index.tsv`) and its flag
    and arms pages (`followup_index.tsv`, :data:`OWN_FOLLOWUP_KINDS`). With ``planned``, the planned units'
    own pages instead, from the mirror's `planned_index.tsv` and `planned_followup_index.tsv`, under each
    unit's key.

    A page filed under **any** second scope - another region, a country card, a followup scoped to
    several codes - is nobody's own: Paktika's article links `Flag of Afghanistan`, which the mirror
    also files under AFG, and taking it would map a province to the national flag's page.
    """
    mirror = datasets.resolve(mirror or "data/wikipedia")
    scopes: dict[str, set[str]] = {}
    rows: list[dict] = []
    prefix = "planned_" if planned else ""
    for name, scope_col in (("index.tsv", "code"), ("followup_index.tsv", "scope")):
        for r in read_rows(mirror / (prefix + name)):
            file = r.get("file", "")
            if not file:
                continue
            codes = (r.get(scope_col) or "").split()
            scopes.setdefault(file, set()).update(codes)
            if name == "index.tsv":
                rows.append({**r, "via": "article", "code": r.get("code", "")})
            elif r.get("kind") in OWN_FOLLOWUP_KINDS and len(codes) == 1:
                rows.append({**r, "via": r["kind"], "code": codes[0]})
    out, seen = [], set()
    for r in rows:
        code = r["code"]
        # A planned unit's key is its code or its item; a country's alpha-3 is a country in either table.
        own = not re.fullmatch(r"[A-Z]{3}", code) if planned else ("." in code or "-" in code)
        if not own or scopes.get(r["file"]) != {code} or (code, r["file"]) in seen:
            continue
        seen.add((code, r["file"]))
        out.append(r)
    return out


def pull_wikipedia_ids(mirror: Path | None = None, log=print, planned: bool = False) -> list[dict]:
    """Every FOTW page a region's own stored Wikipedia pages cite - offline, from the mirror."""
    mirror = datasets.resolve(mirror or "data/wikipedia")
    out = []
    pages = own_wikipedia_pages(mirror, planned)
    for n, r in enumerate(pages, 1):
        try:
            text = json.loads((mirror / r["file"]).read_text(encoding="utf-8")).get("wikitext", "")
        except (OSError, ValueError):
            continue
        for page in fotw_ids_in_wikitext(text):
            out.append({"code": r["code"], "wiki": r.get("wiki", ""), "pageid": r.get("pageid", ""),
                        "revid": r.get("revid", ""), "title": r.get("title", ""), "via": r["via"],
                        "fotw_id": page})
        if n % 2000 == 0:
            log(f"wikipedia links: {n}/{len(pages)} pages read, {len(out)} FOTW ids")
    return sorted(out, key=lambda r: (r["code"], r["fotw_id"], r["wiki"], r["pageid"]))


# ---------------------------------------------------------------------------- planned units
#
# A planned second-level unit (`src/planned.py`) is no card, so none of the tables above lists it. Its ids are
# kept beside them under the unit's key (its code, else its item), and the pages they name are written as a
# page list in `--owner-list`'s shape, which is how a page outside the plan's rules is fetched. When the unit
# gets its card, `--pull-ids` asks for the card's ids as for any card and `--remap` joins the page already
# held; `planned.rekeyed` gives the same rows offline.
PLANNED_IDS = "planned_ids.tsv"                       # ID_COLUMNS, `code` holding the unit's key
PLANNED_WIKI_IDS = "planned_wikipedia_ids.tsv"        # WIKI_ID_COLUMNS, likewise
PLANNED_PAGES = "planned_pages.tsv"
PLANNED_PAGE_COLUMNS = ("page", "code", "found_on", "key", "item")


def _merge_planned(path: Path, columns, rows: list[dict], units) -> list[dict]:
    """Rewrite a planned table for ``units``: their rows as just derived, every other unit's as it stood. A
    unit filed under another key before (its item, until the table gave its code) leaves that key."""
    mine = {u.key for u in units} | {u.item for u in units}
    kept = [r for r in read_rows(path) if r["code"] not in mine and r.get("item", "") not in mine]
    out = sorted(kept + rows, key=lambda r: tuple(r.get(c, "") for c in columns))
    write_rows(path, columns, out)
    return out


def planned_pull_ids(units, root: Path = ROOT, http=None, sleep=time.sleep, log=print) -> list[dict]:
    """Ask Wikidata for the planned units' FOTW ids (:func:`pull_ids`, the unit's item and its flag's item)
    and write them to :data:`PLANNED_IDS` under each unit's key; then :data:`PLANNED_PAGES`."""
    rows = pull_ids({u.key: [u.item] for u in units}, http=http, sleep=sleep, log=log)
    _merge_planned(Path(root) / PLANNED_IDS, ID_COLUMNS, rows, units)
    return rows


def planned_wikipedia_ids(units, root: Path = ROOT, mirror: Path | None = None, log=print) -> list[dict]:
    """The FOTW pages the planned units' own stored Wikipedia pages cite, to :data:`PLANNED_WIKI_IDS`;
    offline. A unit is found in the mirror under the key the mirror filed it by, or under its item."""
    of = {u.key: u for u in units} | {u.item: u for u in units}
    rows = [{**r, "code": of[r["code"]].key} for r in pull_wikipedia_ids(mirror, log, planned=True) if r["code"] in of]
    _merge_planned(Path(root) / PLANNED_WIKI_IDS, WIKI_ID_COLUMNS, rows, units)
    return rows


def planned_pages(root: Path, units, cited: bool = False) -> list[dict]:
    """The page list of the planned units, in `--owner-list`'s shape (`page`, `code` - the unit's country,
    which places the page - and `found_on`), with the unit's key and item beside: every page a unit's item or
    its flag's item names in Wikidata (:data:`PLANNED_IDS`). With ``cited``, also the pages its own stored
    Wikipedia pages cite (:data:`PLANNED_WIKI_IDS`), which may be a variant's, a city's or the nation's.
    A page two units name is listed for neither."""
    of = {u.key: u for u in units} | {u.item: u for u in units}
    named: dict[str, list[tuple[str, str]]] = {}
    sources = [(PLANNED_IDS, FOUND_BY_WIKIDATA)] + ([(PLANNED_WIKI_IDS, FOUND_BY_WIKIPEDIA)] if cited else [])
    for name, found_on in sources:
        for r in read_rows(Path(root) / name):
            page = r["fotw_id"].strip().lower()
            if r["code"] in of and PAGE_NAME.match(page) and (of[r["code"]].key, found_on) not in named.get(page, []):
                named.setdefault(page, []).append((of[r["code"]].key, found_on))
    out = []
    for page, uses in sorted(named.items()):
        keys = {k for k, _ in uses}
        if len(keys) == 1:
            unit = of[next(iter(keys))]
            out.append({"page": page, "code": unit.country, "found_on": uses[0][1], "key": unit.key,
                        "item": unit.item})
    return out


def _planned_command(args, log) -> int:
    """`--pull-ids --planned` and `--wikipedia-ids --planned`: the planned units' ids, then their page list."""
    from . import planned

    table = datasets.resolve(args.planned) if args.planned else None
    units = planned.units_for(table, [c.upper() for c in args.countries], log=log)
    root = Path(args.root)
    if args.pull_ids:
        rows = planned_pull_ids(units, root, log=log)
    else:
        rows = planned_wikipedia_ids(units, root, log=log)
    every = planned.fetchable(planned.waiting(planned.load(table)))[0]
    pages = planned_pages(root, every, cited=args.cited_pages)
    write_rows(root / PLANNED_PAGES, PLANNED_PAGE_COLUMNS, pages)
    held = Store.open(root).rows if (root / INDEX).exists() else {}
    log(f"planned: {len(rows)} ids for {len({r['code'] for r in rows})} of {len(units)} units; "
        f"{len(pages)} pages listed in {root / PLANNED_PAGES}, {sum(1 for r in pages if r['page'] in held)} stored")
    return 0


def wiki_ids_by_page(rows: list[dict], country_page: dict[str, str], known: dict[str, set[str]] | None = None,
                     stale: set[str] | frozenset = frozenset()
                     ) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """``(FOTW page -> {our code}, ambiguous page -> {codes})`` from `wikipedia_ids.tsv`.

    A cited page counts only in FOTW's first-level shape inside the region's own country's pages
    (:func:`subdivision_token`, `country_page` giving ISO3 -> FOTW's country page name): a region's
    article citing the national flag's page, a neighbour country's, or a municipality's nested
    ``xx-yy-zz`` page says nothing about which page is the region's.

    Nor does an index page (``kz-reg``, which `Flag of Astana` cites), or a page whose token extends
    another first-level page's of the country (:func:`_extends`; `known` is ISO3 -> the pages the plan
    and the other joins know), a variant or a city: Alabama's flag article cites only `us-almob`.

    Nor does a page in `stale`, those whose own title marks them obsolete or historical
    (:func:`not_current`), and it is set aside before a region's pages are compared: Newfoundland's
    articles cite `ca-nl` and `ca-nf` (*Historic Flags of Newfoundland*), Île-de-France's the
    traditional province's `fr-if`, so the current page must win or nothing does.

    Then two uniqueness rules, measured on the mirror on 2026-09-26:

    - **A page two regions' own pages cite is given to neither** - `us-neng` (New England), cited by
      four states' flag articles; `it-mar`, cited by Marche's and Umbria's.
    - **A region citing several pages keeps the one more of its own pages cite, or none.** Flag
      articles cite historical variants beside the current page - Pernambuco's English and Portuguese
      flag articles both cite `br-pe` and the Portuguese alone `br-perev`, Chuvashia's two flag
      articles `ru-21` and its article `ru-cu` - and a tie (Tuscany's `it-tus`, `it-si` and
      `it-arezz`; Marche's `it-mar` and `it-padan`, Padania) is not settled at all.
    """
    from . import notedata

    known = {p for pages in (known or {}).values() for p in pages}
    cited: dict[str, dict[str, set[tuple[str, str]]]] = {}
    for r in rows:
        code, page = r["code"], r["fotw_id"].strip().lower()
        cc = country_page.get(notedata.country_of(code), "")
        token = subdivision_token(page, cc) if cc else None
        if (token is None or page in stale or (code, page) in WIKI_CITES_REFUSED or is_index_page(page, cc)
                or _extends(page, cc, token, known)):
            continue
        cited.setdefault(code, {}).setdefault(page, set()).add((r.get("wiki", ""), r.get("pageid", "")))
    citers: dict[str, set[str]] = {}
    for code, pages in cited.items():
        for p in pages:
            citers.setdefault(p, set()).add(code)
    ambiguous = {p: c for p, c in citers.items() if len(c) > 1}
    ok: dict[str, set[str]] = {}
    for code, pages in cited.items():
        best = max(len(s) for s in pages.values())
        top = [p for p, s in pages.items() if len(s) == best]
        if len(top) > 1:
            for p in top:
                ambiguous.setdefault(p, set()).add(code)
        elif top[0] not in ambiguous:
            ok[top[0]] = {code}
    return ok, ambiguous


def _extends(page: str, cc: str, token: str, known: set[str]) -> bool:
    """Does `page`'s token extend another first-level page's token of the same country by two
    characters or more? Then it is a variant of that page or a place inside its unit: `us-almob`
    (Mobile, beside `us-al`), `ch-zhzh` (the city of Zürich, beside `ch-zh`), `us-il100`, `ru-10h3`.

    One character is not enough, measured 2026-09-26: Italy's regions are `it-bas`, `it-cal`,
    `it-lom` beside provinces `it-ba`, `it-ca`, `it-lo` - `it-lom` is the page P3089 names for
    Lombardy - and a one-character rule dropped eight Italian regions and two Thai provinces."""
    for other in known:
        if other == page:
            continue
        theirs = subdivision_token(other, cc)
        if theirs and len(theirs) >= 2 and len(token) >= len(theirs) + 2 and token.startswith(theirs):
            return True
    return False


def known_pages(plan_rows: list[dict], by_id: dict[str, set[str]], wiki_rows: list[dict]) -> dict[str, set[str]]:
    """``ISO3 -> {FOTW pages}`` any source knows as a subdivision page: the plan's, Wikidata's and
    every page a region's Wikipedia page cites - what :func:`_extends` compares a cited page with."""
    from . import notedata

    out: dict[str, set[str]] = {}
    for r in plan_rows:
        if r.get("kind") == SUBDIVISION:
            out.setdefault(r["iso3"], set()).add(r["page"])
    for page, codes in by_id.items():
        for code in codes:
            out.setdefault(notedata.country_of(code), set()).add(page)
    for r in wiki_rows:
        out.setdefault(notedata.country_of(r["code"]), set()).add(r["fotw_id"].strip().lower())
    return out


def country_page_names(store: "Store | None" = None) -> dict[str, str]:
    """``ISO3 -> FOTW's page for the country``: the stored country page where there is one, else the
    alpha-2 (:data:`NON_ISO_COUNTRY_PAGES` for Kosovo)."""
    import pycountry

    out = {c.alpha_3: c.alpha_2.lower() for c in pycountry.countries}
    out.update(NON_ISO_COUNTRY_PAGES)
    if store is not None:
        out.update({r["iso3"]: r["page"] for r in store.rows.values() if r.get("kind") == COUNTRY})
    return out


# ---------------------------------------------------------------------------- mapping

def iso_codes_in_text(text: str, cc: str) -> set[str]:
    """The ISO 3166-2 codes of the country `cc` that the text labels as ISO codes."""
    from . import iso3166_2

    prefix = cc.upper() + "-"
    found = set(ISO_IN_TEXT.findall(text))
    if cc:
        found |= {prefix + c for c in ISO_BARE_IN_TEXT.findall(text)}
    return {iso3166_2.current(c) for c in found if c.startswith(prefix)}


def not_current(title: str) -> bool:
    """Does the page's own title say it is not the unit as it is now? (:data:`NOT_CURRENT_TITLE`)"""
    return bool(NOT_CURRENT_TITLE.search(title or ""))


def map_page(page: str, kind: str, iso3: str, text: str, by_id: dict[str, set[str]], regions: Regions,
             cc: str, by_wiki: dict[str, set[str]] | None = None, title: str = "",
             by_reading: dict[str, set[str]] | None = None, joined: frozenset[str] | set[str] = frozenset()
             ) -> tuple[str, str]:
    """``(codes, mapped_by)`` for one page. Never by the page's title or name.

    Three code joins, in order - Wikidata's P3089, a region's own Wikipedia page citing it, the ISO
    code the page's text labels - and any two that both answer and disagree map it to nothing. A
    subdivision page whose title marks it obsolete or historical (:func:`not_current`) maps to
    nothing whatever the joins say: the title decides only that no code is given, never which.

    Then the fourth, a reader's committed link (`by_reading`, :func:`reading_by_page`), used only
    where no code join answers - for the page, or for the region: `joined` holds every region a code
    join links to some page, and a reading naming one of those maps the page to nothing
    (``conflict``), as does a reading that disagrees with this page's own code join. A reading that
    agrees with the code join changes nothing: the code join is named.
    """
    if kind == COUNTRY:
        return iso3, BY_COUNTRY
    if kind == SUBDIVISION_INDEX:
        # An index is no unit's page: only a reader's link to a section of it maps it (2026-10-27), and
        # no code join is read off it - its text labels every unit's code at once.
        if not (by_reading or {}).get(page):
            return "", BY_NONE
        if not_current(title):
            return "", NOT_CURRENT
        return _joined(page, iso3, "", {}, regions, cc, {}, by_reading, joined)[:2]
    if not_current(title):
        return "", NOT_CURRENT
    return _joined(page, iso3, text, by_id, regions, cc, by_wiki or {}, by_reading or {}, joined)[:2]


def _joined(page, iso3, text, by_id, regions, cc, by_wiki, by_reading=None,
            joined=frozenset()) -> tuple[str, str, dict[str, list[str]]]:
    ours = set(regions.by_country.get(iso3, []))
    isos = iso_codes_in_text(text, cc)
    answers = {
        BY_P3089: sorted(c for c in by_id.get(page, set()) if c in ours),
        BY_WIKIPEDIA: sorted(c for c in by_wiki.get(page, set()) if c in ours),
        BY_ISO: sorted({regions.iso_to_code[i] for i in isos if i in regions.iso_to_code}) if len(isos) == 1 else [],
    }
    reading = sorted(c for c in (by_reading or {}).get(page, set()) if c in ours)
    given = [(how, codes) for how, codes in answers.items() if codes]
    answers[BY_READING] = reading
    if len({tuple(codes) for _, codes in given}) > 1:
        return "", CONFLICT, answers
    if given:
        if reading and reading != given[0][1]:
            return "", CONFLICT, answers
        return " ".join(given[0][1]), given[0][0], answers
    if reading:
        # A region a code join links to some page takes nothing from a reading. On a list page read
        # section by section (2026-10-27) that drops the one region, not the page's other sections; a
        # page every reading of which is so dropped maps to nothing, as a single reading's always did.
        free = [c for c in reading if c not in set(joined)]
        if not free:
            return "", CONFLICT, answers
        return " ".join(free), BY_READING, answers
    return "", BY_NONE, answers


# ---------------------------------------------------------------------------- the reading join

def _norm_quote(s: str) -> str:
    """A quote or a page, normalised for comparison: whitespace collapsed, case folded, the ` | ` a
    quote joins the page's lines with and a cut's `...` taken off, outer punctuation stripped."""
    s = (s or "").replace(" ", " ").replace(" | ", " ")
    s = re.sub(r"\s+", " ", s).strip().casefold()
    return s.strip(" \"'.,;:…").removeprefix("... ").removesuffix(" ...")


def quote_on_page(evidence: str, text: str, title: str = "") -> bool:
    """Is `evidence` verbatim on the page - its stored text or its title - up to whitespace and case?"""
    q = _norm_quote(evidence)
    return bool(q) and (q in _norm_quote(text) or q in _norm_quote(title))


def read_links(path: Path | None = None) -> list[dict]:
    """The rows of `fotw_links.tsv` as written, each with its file `line` and a `section` (empty where the
    table has no such column, or the row names none); no checks."""
    path = Path(path or LINKS)
    if not path.exists():
        return []
    with io.open(path, encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle, delimiter="\t")
        header = [h.strip() for h in next(reader, [])]
        if header and tuple(header) not in (LINK_COLUMNS, LINK_SECTION_COLUMNS):
            raise ValueError(f"{path}: header is {header}, expected {list(LINK_SECTION_COLUMNS)} "
                             f"(or without `{SECTION}`)")
        return [{**{c: (row[i].strip() if i < len(row) else "") for i, c in enumerate(LINK_SECTION_COLUMNS)},
                 "line": n}
                for n, row in enumerate(reader, 2) if any(cell.strip() for cell in row)]


def append_links(path: Path, rows: list[dict]) -> None:
    """Append `rows` to the reading table, never re-sorting it: every line already there stays as it is.
    A table whose header lacks `section` gains it - only the header line changes, the old rows reading
    as rows with no section - where it is new or a row being appended names one."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    old = path.read_bytes().decode("utf-8-sig") if path.exists() else ""
    first, sep, rest = old.partition("\n")
    header = tuple(first.rstrip("\r").split("\t")) if first else ()
    columns = LINK_SECTION_COLUMNS if (not first or header == LINK_SECTION_COLUMNS
                                        or any(r.get(SECTION) for r in rows)) else LINK_COLUMNS
    if header != columns:                     # new, or gaining `section`: the header line alone changes
        first = "\t".join(columns) + ("\r" if first.endswith("\r") else "")
        sep = sep or "\n"
    text = first + sep + rest
    if not text.endswith("\n"):
        text += "\n"
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, delimiter="\t", lineterminator="\n")
    writer.writerows([_one_line(r.get(c, "")) for c in columns] for r in rows)
    with safewrite.text_file(path, encoding="utf-8-sig", newline="") as handle:
        handle.write(text + buffer.getvalue())


def _superseded(store: "Store") -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for row in read_rows(store.root / SUPERSEDED):
        out.setdefault(row.get("page", ""), set()).add(row.get("sha16", ""))
    return out


def cited_bytes(store: "Store", page: str, cite: str) -> bytes | None:
    """The bytes a ``web:<sha16>`` cite of `page` names: the stored page, or its superseded copy."""
    sha = cite.removeprefix("web:")
    row = store.rows.get(page) or {}
    if sha == row.get("sha16"):
        raw = store.raw(page)
        return raw if raw is not None and sha16(raw) == sha else None
    html = store.root / SUPERSEDED_DIR / f"{sha}.html"
    if html.exists():
        raw = html.read_bytes()
        return raw if sha16(raw) == sha else None
    return None


def check_links(rows: list[dict], store: "Store", regions: Regions) -> list[str]:
    """Every problem with the table, at once: a dead code, an unknown page, a page of another
    country, a bad confidence, a cite that is not the page's, no evidence, a region twice, a page twice
    outside a list page's sections, a section the cited page has no anchor for.

    **A list page may be linked, section by section** (ruled 2026-10-27 by Jens Nordmark (@nordmarj)): a
    row naming a `section` - an anchor on the page as cited (:func:`section_anchors`) - links one region to
    that section alone, and a page may carry one such row per region, each its own section. An index page
    is linked only so: it is never one unit's as a whole. A country or specification page is never linked,
    and a page carrying any row without a section carries no other row."""
    from . import notedata

    live = {c for codes in regions.by_country.values() for c in codes}
    old = _superseded(store)
    problems, seen_code = [], {}
    by_page: dict[str, list[dict]] = {}
    for r in rows:
        at = f"line {r.get('line', '?')} {r['code']} {r['page']}"
        page = store.rows.get(r["page"])
        section = r.get(SECTION, "")
        if r["code"] not in live:
            problems.append(f"{at}: not a live level-1 region of the deck (a dead or mistyped code)")
        if not page or page.get("http_status") != "200":
            problems.append(f"{at}: not a stored FOTW page (unknown, or the server answered 404)")
        elif page.get("kind") == SUBDIVISION_INDEX and not section:
            problems.append(f"{at}: a {SUBDIVISION_INDEX} page, linked only by a section of it (`{SECTION}`)")
        elif page.get("kind") not in (SUBDIVISION, SUBDIVISION_INDEX):
            problems.append(f"{at}: a {page.get('kind')} page, not a subdivision page")
        elif r["code"] in live and page["iso3"] != notedata.country_of(r["code"]):
            problems.append(f"{at}: the page is {page['iso3']}'s, the region {notedata.country_of(r['code'])}'s")
        if r["confidence"] not in CONFIDENCES:
            problems.append(f"{at}: confidence {r['confidence']!r} is not one of {', '.join(CONFIDENCES)}")
        if not r["evidence"]:
            problems.append(f"{at}: no evidence")
        sha = r["cite"].removeprefix("web:")
        if not r["cite"].startswith("web:") or not re.fullmatch(r"[0-9a-f]{16}", sha):
            problems.append(f"{at}: cite {r['cite']!r} is not web:<sha16>")
        elif page and sha != page.get("sha16") and sha not in old.get(r["page"], ()):
            problems.append(f"{at}: cite {r['cite']} is neither the page's bytes nor a superseded copy of them")
        elif page and section:
            raw = cited_bytes(store, r["page"], r["cite"])
            if raw is None or section not in section_anchors(raw):
                problems.append(f"{at}: section {section!r} is not an anchor on the page as cited")
        if r["code"] in seen_code:
            problems.append(f"{at}: the region has a row already (line {seen_code[r['code']]})")
        seen_code.setdefault(r["code"], r.get("line"))
        by_page.setdefault(r["page"], []).append(r)
    for page, held in by_page.items():
        if len(held) < 2:
            continue
        first = held[0]
        for r in held[1:]:
            at = f"line {r.get('line', '?')} {r['code']} {r['page']}"
            if not r.get(SECTION) or not first.get(SECTION):
                problems.append(f"{at}: the page has a row already (line {first.get('line')}); a page carries "
                                f"several rows only as a list page, each naming its own section")
            elif r[SECTION] in {x.get(SECTION) for x in held[:held.index(r)]}:
                problems.append(f"{at}: section {r[SECTION]!r} has a row already")
    return problems


def load_links(path: Path | None, store: "Store", regions: Regions) -> list[dict]:
    """`fotw_links.tsv`, refused loudly - every problem listed - if any row is wrong."""
    rows = read_links(path)
    problems = check_links(rows, store, regions)
    if problems:
        raise ValueError(f"{Path(path or LINKS)}: {len(problems)} problem(s):\n  " + "\n  ".join(problems))
    return rows


def reading_by_page(rows: list[dict], store: "Store") -> dict[str, set[str]]:
    """``page -> {code}`` from the table's usable rows: `high` or `medium`, on a page whose own title
    does not mark it obsolete or historical. A `low` row stays in the table and says nothing here."""
    out: dict[str, set[str]] = {}
    for r in rows:
        if r["confidence"] not in USABLE or not_current(store.rows.get(r["page"], {}).get("title", "")):
            continue
        out.setdefault(r["page"], set()).add(r["code"])
    return out


def link_sections(rows: list[dict]) -> dict[tuple[str, str], str]:
    """``(page, code) -> section`` for every row naming a section of a list page: the part of the page
    that is that region's, and the only part whose pictures it may take (:func:`check_pick`)."""
    return {(r["page"], r["code"]): r[SECTION] for r in rows if r.get(SECTION)}


def region_sections(root: Path = ROOT, links: Path | None = None) -> dict[tuple[str, str], str]:
    """``(page, code) -> section`` from the usable rows (:data:`USABLE`) of the reading table that goes with
    the store at `root`: `links` where given, else :data:`LINKS` for the project's own store and nothing for
    any other (a test's store is never read against the committed table). For a reader handed a region's page
    (`readingbatch`) or a tool reading its links (`wayback`): where the region's link names a section of a
    list page, only that section is the region's."""
    if links is None:
        if Path(root).resolve() != ROOT.resolve():
            return {}
        links = LINKS
    return link_sections([r for r in read_links(links) if r.get("confidence") in USABLE])


def region_markup(root: Path, iso3: str, page: str, section: str | None) -> bytes | None:
    """A stored page's bytes as served, or - with `section` - only that section's markup (:func:`section_markup`),
    looked for in the stored page and then in its superseded copies; None where the page or the anchor is
    missing, so a region is never handed the whole of a list page its link names one section of."""
    try:
        raw = (Path(root) / iso3 / f"{page}.html").read_bytes()
    except OSError:
        return None
    if not section:
        return raw
    candidates = [raw] + [(Path(root) / SUPERSEDED_DIR / f"{r['sha16']}.html").read_bytes()
                          for r in read_rows(Path(root) / SUPERSEDED)
                          if r.get("page") == page and (Path(root) / SUPERSEDED_DIR / f"{r.get('sha16')}.html").exists()]
    for body in candidates:
        markup = section_markup(body, section)
        if markup is not None:
            return f"<html><body>{markup}</body></html>".encode("utf-8")
    return None


def code_joined(store: "Store") -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """``page -> codes`` and ``code -> pages`` as the code joins left the index (never `reading`)."""
    page_codes: dict[str, set[str]] = {}
    code_pages: dict[str, set[str]] = {}
    for r in store.rows.values():
        if r.get("kind") == SUBDIVISION and r.get("mapped_by") in CODE_JOINS:
            for c in r["codes"].split():
                page_codes.setdefault(r["page"], set()).add(c)
                code_pages.setdefault(c, set()).add(r["page"])
    return page_codes, code_pages


def read_reader_output(path: Path) -> tuple[list[dict], list[str]]:
    """A reader's TSV (:data:`READER_COLUMNS`), each row with its `line`; problems with its shape."""
    lines = Path(path).read_text(encoding="utf-8-sig").splitlines()
    problems, rows = [], []
    header = [h.strip().lower() for h in lines[0].split("\t")] if lines else []
    if header not in (list(READER_COLUMNS), list(READER_SECTION_COLUMNS)):
        return [], [f"{path}: header is not {'/'.join(READER_COLUMNS)}[/{SECTION}]"]
    sectioned = len(header) == len(READER_SECTION_COLUMNS)
    for n, line in enumerate(lines[1:], 2):
        if not line.strip():
            continue
        cells = [c.strip() for c in line.split("\t")]
        section = ""
        if sectioned:
            section = cells.pop() if len(cells) >= len(READER_SECTION_COLUMNS) else ""
        if len(cells) > len(READER_COLUMNS):
            cells = cells[:4] + [" ".join(cells[4:])]
        cells += [""] * (len(READER_COLUMNS) - len(cells))
        rows.append({**dict(zip(READER_COLUMNS, cells)), SECTION: section, "line": n, "file": Path(path).name})
    return rows, problems


def import_readings(paths: list[Path], store: "Store", regions: Regions, reader: str, date: str,
                    table: Path | None = None, apply: bool = False) -> dict:
    """Fill `fotw_links.tsv` from readers' TSVs; ``{"added": [...], "skipped": [(row, reason)]}``.

    A row goes in only where it is a match (not ``none``) on a live region and a stored subdivision
    page of the same country whose own title does not mark it obsolete, with a valid confidence and
    **evidence verbatim** on the page's stored text or title (:func:`quote_on_page`); its `cite` is
    the page's ``web:<sha16>`` at import. **It never overwrites**: a region or a page the table
    already holds is skipped, and so is every row of a region answered twice or a page given to two
    regions in the input - there is no telling which to keep.

    **A row that agrees with a code join goes in, its note saying so.** It changes no mapping while
    that join stands - :func:`map_page` names the code join - but it is a second, independent
    reading of the same link: if the code join later disappears (a Wikidata edit, a Wikipedia page
    rewritten, a page refused as `fr-if` was on 2026-09-27) the reading keeps the link, and if the
    code join later moves to another page the disagreement surfaces in ``conflicts.tsv`` instead of
    passing unseen. Skipping it would throw that confirmation away. A row that disagrees with a code
    join goes in too, noted: it is the reader's judgement, and the conflict it makes is for a person.

    **A row may name a `section` of the page** (2026-10-27): an anchor on the page as stored, its evidence
    then verbatim in that section (:func:`section_text`), and a page - an index page too - may then go to
    several regions, one section each. A page given to several regions without a section each, in the
    input or beside the table's rows, is still skipped.

    `code_joined` is read off the index as the last remap left it, so run a remap first. Writes
    only with `apply`, and only by appending (:func:`append_links`): the table is never re-sorted.

    The `reader` column names a person by name and handle; anyone else is written "an agent", its model, pass or
    batch dropped (ruled 2026-11-17 by Jens Nordmark (@nordmarj): the tables state the content, never the
    development process).
    """
    from . import notedata

    reader = reader if re.search(r"\(@[A-Za-z0-9-]+\)", reader or "") else "an agent"
    table = Path(table or LINKS)
    existing = load_links(table, store, regions)
    have_code = {r["code"]: r["page"] for r in existing}
    have_page: dict[str, list[dict]] = {}
    for r in existing:
        have_page.setdefault(r["page"], []).append(r)
    live = {c for codes in regions.by_country.values() for c in codes}
    page_codes, code_pages = code_joined(store)
    how = {p: store.rows[p]["mapped_by"] for p in page_codes}

    candidates, skipped = [], []
    for path in paths:
        rows, problems = read_reader_output(path)
        skipped += [({"file": Path(path).name}, p) for p in problems]
        for r in rows:
            page_row = store.rows.get(r["page"])
            section = r.get(SECTION, "")
            raw = store.raw(r["page"]) if section and page_row else None
            if r["page"].lower() in ("", "none"):
                skipped.append((r, "none: not a link"))
            elif r["code"] not in live:
                skipped.append((r, "not a live level-1 region"))
            elif not page_row or page_row.get("http_status") != "200" or page_row.get("kind") not in (
                    SUBDIVISION, SUBDIVISION_INDEX):
                skipped.append((r, "not a stored subdivision page"))
            elif page_row.get("kind") == SUBDIVISION_INDEX and not section:
                skipped.append((r, "an index page, linked only by a section of it"))
            elif page_row["iso3"] != notedata.country_of(r["code"]):
                skipped.append((r, f"the page is {page_row['iso3']}'s"))
            elif not_current(page_row.get("title", "")):
                skipped.append((r, "the page's title marks it obsolete or historical"))
            elif r["confidence"].lower() not in CONFIDENCES:
                skipped.append((r, f"confidence {r['confidence']!r}"))
            elif not r["evidence"]:
                skipped.append((r, "no evidence"))
            elif section and (raw is None or section not in section_anchors(raw)):
                skipped.append((r, f"section {section!r} is not an anchor on the page"))
            elif section and not quote_on_page(r["evidence"], section_text(raw, section) or ""):
                skipped.append((r, "evidence not verbatim in the section"))
            elif not section and not quote_on_page(r["evidence"], store.text(r["page"]), page_row.get("title", "")):
                skipped.append((r, "evidence not verbatim on the page"))
            else:
                candidates.append(r)
    codes = Counter(r["code"] for r in candidates)
    on_page: dict[str, list[dict]] = {}
    for r in candidates:
        on_page.setdefault(r["page"], []).append(r)

    def clashes(r: dict, others: list[dict]) -> bool:
        """May `r` not share its page with `others` - a row without a section on either side, or its section
        taken?"""
        return bool(others) and (not r.get(SECTION) or any(not x.get(SECTION) or x.get(SECTION) == r.get(SECTION)
                                                           for x in others))

    added = []
    for r in candidates:
        if codes[r["code"]] > 1:
            skipped.append((r, "the region is answered more than once in the input"))
        elif clashes(r, [x for x in on_page[r["page"]] if x is not r]):
            skipped.append((r, "the page is given to more than one region in the input"))
        elif r["code"] in have_code:
            skipped.append((r, f"the table already holds {have_code[r['code']]} for this region"))
        elif clashes(r, have_page.get(r["page"], [])):
            skipped.append((r, "the table already holds this page for "
                               + " ".join(x["code"] for x in have_page[r["page"]])))
        else:
            joined_to, joined_pages = page_codes.get(r["page"], set()), code_pages.get(r["code"], set())
            if r["code"] in joined_to:
                relation = f"agrees with the {how[r['page']]} join at import"
            elif joined_to or joined_pages:
                parts = [f"{how[r['page']]} links the page to {' '.join(sorted(joined_to))}"] if joined_to else []
                parts += [f"{how[p]} links the region to {p}" for p in sorted(joined_pages)]
                relation = "disagrees at import: " + ", ".join(parts)
            else:
                relation = ""
            note = "; ".join(x for x in (relation, r["note"]) if x)
            added.append({"code": r["code"], "page": r["page"], "confidence": r["confidence"].lower(),
                          "evidence": r["evidence"], "cite": f"web:{store.rows[r['page']]['sha16']}",
                          "reader": reader, "date": date, "note": note, SECTION: r.get(SECTION, "")})
    if apply and added:
        after = existing + [{**r, "line": f"new {n}"} for n, r in enumerate(added, 1)]
        problems = check_links(after, store, regions)
        if problems:                                 # never written: the table as it stands is kept
            raise ValueError(f"{table}: the rows to append would make {len(problems)} problem(s):\n  "
                             + "\n  ".join(problems))
        append_links(table, added)
        load_links(table, store, regions)            # what was written must read back clean
    return {"added": added, "skipped": skipped}


def allowance(units: int) -> int:
    """How many first-level-shaped pages one index may link before only the pages a code join names
    (or the country's verified :data:`FIRST_LEVEL_PATTERNS`) are taken from it: twice the country's
    first-level units plus ten - room for FOTW's proposed and alternative first-level pages, not for a
    second tier listed beside the first.

    Every link counts, mapped or not. Counting only the unmapped ones would let a better mapping
    unlock a crowded index: once a region's Wikipedia page named ten Dutch provinces, the 28 other
    pages `nl-index` lists - the Batavian Republic, the KNVB, flag days - would fall under the
    allowance and all be fetched (measured 2026-09-26)."""
    return 2 * units + 10


# ---------------------------------------------------------------------------- tables

def read_rows(path: Path) -> list[dict]:
    if not Path(path).exists():
        return []
    with io.open(path, encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle, delimiter="\t")
        header = next(reader, None)
        return [dict(zip(header, row)) for row in reader if row] if header else []


def rows_for_countries(previous: list[dict], derived: list[dict], countries) -> list[dict]:
    """The rows to write when a pull is limited to ``countries`` (ISO3): every other country's row as
    it stood and where it stood, and the named countries' rows as just derived - together, where the
    first of their old rows stood, else at the end. A row's country is its code's."""
    from . import notedata

    wanted = set(countries)
    fresh = [r for r in derived if notedata.country_of(r.get("code", "")) in wanted]
    out: list[dict] = []
    placed = False
    for row in previous:
        if notedata.country_of(row.get("code", "")) not in wanted:
            out.append(row)
        elif not placed:
            out.extend(fresh)
            placed = True
    return out if placed else out + fresh


def write_rows(path: Path, columns, rows: list[dict]) -> None:
    """Rewrite a table atomically, one line per row."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(path.suffix + ".part")
    with io.open(partial, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow([_one_line(row.get(c, "")) for c in columns])
    _replace(partial, path)


REPLACE_ATTEMPTS = 30
REPLACE_WAIT_SECONDS = 0.5


def _replace(partial: Path, path: Path, sleep=time.sleep) -> None:
    """Put the finished file in place. On Windows the rename is refused while another program has the
    old file open (a reader, a scanner, a sync client), which passes within seconds: it is tried again
    for :data:`REPLACE_ATTEMPTS` times :data:`REPLACE_WAIT_SECONDS` apart before the refusal is raised."""
    for attempt in range(REPLACE_ATTEMPTS):
        try:
            partial.replace(path)
            return
        except PermissionError:
            if attempt == REPLACE_ATTEMPTS - 1:
                raise
            sleep(REPLACE_WAIT_SECONDS)


def index_row(url: str, page: str, iso3: str, codes: str, kind: str, title: str, fetched: str,
              status: int, raw: bytes | None, mapped_by: str = BY_NONE) -> dict:
    """One row of `index.tsv`. `raw` is the body served, or None where nothing was stored."""
    return {"url": url, "page": page, "iso3": iso3, "codes": codes, "kind": kind, "title": title,
            "fetched": fetched, "http_status": str(status),
            "sha16": sha16(raw) if raw is not None else "",
            "bytes": str(len(raw)) if raw is not None else "", "mapped_by": mapped_by}


def sort_index(rows) -> list[dict]:
    order = {k: n for n, k in enumerate(KINDS)}
    return sorted(rows, key=lambda r: (r.get("iso3", ""), order.get(r.get("kind", ""), 9), r.get("page", "")))


def _one_line(text) -> str:
    return " ".join(str(text or "").split())


def sha16(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()[:SHA_DIGITS]


# ---------------------------------------------------------------------------- text

def decode(raw: bytes, charset: str | None = None) -> str:
    """FOTW's pages are old and mostly Latin-1 without a declaration: the header's charset, else
    the page's own ``<meta>``, else UTF-8 where it decodes cleanly, else Windows-1252."""
    from . import snapshot

    for name in (charset, snapshot._sniff_charset(raw)):
        if name:
            try:
                return raw.decode(name)
            except (LookupError, UnicodeDecodeError):
                pass
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def page_text(raw: bytes, charset: str | None = None) -> tuple[str, str]:
    """``(title, text)`` exactly as :func:`src.snapshot.html_text` extracts them, once decoded right."""
    from . import snapshot

    return snapshot.html_text(decode(raw, charset).encode("utf-8"), "utf-8")


# ---------------------------------------------------------------------------- the store

@dataclass
class Store:
    root: Path = ROOT
    rows: dict[str, dict] = field(default_factory=dict)          # page -> index row
    validators: dict[str, dict] = field(default_factory=dict)

    @classmethod
    def open(cls, root: Path = ROOT) -> "Store":
        root = Path(root)
        rows = {r["page"]: {c: r.get(c, "") for c in COLUMNS} for r in read_rows(root / INDEX)}
        validators = {r["page"]: r for r in read_rows(root / VALIDATORS)}
        return cls(root, rows, validators)

    def path(self, iso3: str, page: str, suffix: str) -> Path:
        return self.root / iso3 / f"{page}{suffix}"

    def held(self, page: str) -> bool:
        """Stored, or recorded as missing: either way, not requested again without ``--refresh``."""
        row = self.rows.get(page)
        return bool(row) and (row.get("http_status") in ("404", "410") or
                              (row.get("http_status") == "200" and self.path(row["iso3"], page, ".html").exists()))

    def raw(self, page: str) -> bytes | None:
        row = self.rows.get(page)
        if not row or row.get("http_status") != "200":
            return None
        try:
            return self.path(row["iso3"], page, ".html").read_bytes()
        except OSError:
            return None

    def text(self, page: str) -> str:
        row = self.rows.get(page)
        try:
            return self.path(row["iso3"], page, ".txt").read_text(encoding="utf-8") if row else ""
        except OSError:
            return ""

    def put(self, row: dict, raw: bytes | None = None, text: str = "", validators: dict | None = None,
            save: bool = True) -> None:
        """Store one page and its row. Where the page was stored with other bytes - it changed, or the site no
        longer serves it - the old bytes and text go to `superseded/` first, so an old cite resolves."""
        page, iso3 = row["page"], row["iso3"]
        old = self.rows.get(page)
        if old and old.get("sha16") and old["sha16"] != (row.get("sha16") or ""):
            self._supersede(old)
        if raw is not None:
            html = self.path(iso3, page, ".html")
            html.parent.mkdir(parents=True, exist_ok=True)
            html.write_bytes(raw)
            self.path(iso3, page, ".txt").write_text(text, encoding="utf-8", newline="\n")
        self.rows[page] = row
        if validators is not None:
            self.validators[page] = {"page": page, **validators}
        if save:
            self.save()

    def _supersede(self, old: dict) -> None:
        target = self.root / SUPERSEDED_DIR
        target.mkdir(parents=True, exist_ok=True)
        for suffix in (".html", ".txt"):
            src = self.path(old["iso3"], old["page"], suffix)
            if src.exists():
                src.replace(target / f"{old['sha16']}{suffix}")
        write_rows(self.root / SUPERSEDED, COLUMNS, read_rows(self.root / SUPERSEDED) + [old])

    def save(self) -> None:
        write_rows(self.root / INDEX, COLUMNS, sort_index(self.rows.values()))
        write_rows(self.root / VALIDATORS, VALIDATOR_COLUMNS,
                   sorted(self.validators.values(), key=lambda r: r["page"]))


def load_web(sha: str, root: Path | None = None) -> dict | None:
    """The stored FOTW page whose bytes hash to `sha` - ``url``, ``title``, ``text`` - or None.

    The record shape :func:`src.snapshot.load_web` returns, so a ``web:<sha16>`` cite resolves to
    either store. A page refreshed since keeps its old text under `superseded/`; a file on disk that no
    longer hashes to the cite is not returned, so a quote is never checked against other text.
    """
    root = ROOT if root is None else Path(root)
    for row in read_rows(root / INDEX):
        if row.get("sha16") == sha and row.get("http_status") == "200":
            return _record(row, root / row["iso3"] / f"{row['page']}.html",
                           root / row["iso3"] / f"{row['page']}.txt", sha)
    for row in read_rows(root / SUPERSEDED):
        if row.get("sha16") == sha:
            base = root / SUPERSEDED_DIR / sha
            return _record(row, base.with_suffix(".html"), base.with_suffix(".txt"), sha)
    return None


def _record(row: dict, html: Path, txt: Path, sha: str) -> dict | None:
    try:
        if sha16(html.read_bytes()) != sha:
            return None
        text = txt.read_text(encoding="utf-8")
    except OSError:
        return None
    return {"sha": sha, "url": row.get("url", ""), "title": row.get("title", ""), "text": text,
            "fetched": row.get("fetched", ""), "source": "fotw", "page": row.get("page", ""),
            "iso3": row.get("iso3", ""), "codes": row.get("codes", "")}


# ---------------------------------------------------------------------------- the network

class SiteStruggling(RuntimeError):
    """Pages kept failing through every backoff and pause: stop, and resume later."""


class Polite:
    """One connection, one request at a time, `delay` apart (or robots.txt's Crawl-delay if longer),
    with the project's User-Agent, obeying robots.txt."""

    def __init__(self, http=None, delay: float = DELAY_SECONDS, sleep=time.sleep, clock=time.monotonic,
                 backoff=BACKOFF_SECONDS, log=print, web_root: Path | None = None) -> None:
        if http is None:
            import requests

            http = requests.Session()
        from .wikidata import USER_AGENT

        self.http, self.delay, self.sleep, self.clock = http, delay, sleep, clock
        self.backoff, self.log, self.agent = backoff, log, USER_AGENT
        self.web_root = web_root                # the web store, whose snapshot of a page is filed, not asked again
        self.robots: snapshot.Robots | None = None
        self._last: float | None = None
        self.requests = 0

    def _wait(self) -> None:
        if self._last is not None:
            gap = self.delay - (self.clock() - self._last)
            if gap > 0:
                self.sleep(gap)

    def get(self, url: str, headers: dict | None = None):
        """A response, retried with exponential backoff on a 429, a 5xx or a connection error; the
        last failure is returned (or raised) once the backoff is spent."""
        headers = {"User-Agent": self.agent, **(headers or {})}
        error: Exception | None = None
        for attempt in range(len(self.backoff) + 1):
            self._wait()
            response = None
            try:
                response = self.http.get(url, headers=headers, timeout=TIMEOUT_SECONDS)
            except Exception as exc:                  # noqa: BLE001 - requests' own errors, retried
                error = exc
            finally:
                self._last = self.clock()
                self.requests += 1
            status = getattr(response, "status_code", None)
            if response is not None and status != 429 and not 500 <= status < 600:
                return response
            if attempt == len(self.backoff):
                if response is not None:
                    return response
                raise error
            wait = self.backoff[attempt]
            retry_after = str((getattr(response, "headers", None) or {}).get("Retry-After", ""))
            if retry_after.isdigit():
                wait = max(wait, int(retry_after))
            self.log(f"  backing off {wait}s after {status or type(error).__name__} on {url}")
            self.sleep(wait)
        raise RuntimeError("unreachable")

    def check_robots(self) -> None:
        response = self.get(ROBOTS)
        self.robots = snapshot.robots_rules(response.status_code, response.content, self.agent)
        if self.robots.unread:
            raise PermissionError(f"{ROBOTS} was not read ({self.robots.unread}), so not taken as permission - stopping")
        if not self.robots.allowed(page_url(COUNTRY_INDEX)):
            raise PermissionError(f"{ROBOTS} disallows {PATH_PREFIX} for this User-Agent - stopping")
        crawl_delay = self.robots.crawl_delay
        if crawl_delay and crawl_delay > self.delay:
            self.delay = crawl_delay
        self.log(f"robots.txt allows {PATH_PREFIX}; Crawl-delay {crawl_delay or 'none'}; "
                 f"requesting every {self.delay:g} s")

    def allowed(self, url: str) -> bool:
        return self.robots is None or self.robots.allowed(url)


class Offline:
    """A network that is never asked: `--plan --offline` plans from the pages already stored, and is
    what may run while a fetch holds the lock. Nothing is requested; a page not held is simply not
    read, so the plan it writes is merged into `plan.tsv`, never replaces it."""
    offline = True
    delay = DELAY_SECONDS
    requests = 0

    def __init__(self, log=print) -> None:
        self.log = log

    def get(self, url: str, headers: dict | None = None):
        raise RuntimeError(f"offline: {url} was not requested")

    def allowed(self, url: str) -> bool:
        return False


class Health:
    """Consecutive failures: a 10-minute pause after a run of them, a clean stop after repeated pauses."""

    def __init__(self, sleep=time.sleep, log=print) -> None:
        self.sleep, self.log = sleep, log
        self.failures = 0
        self.pauses = 0

    def ok(self) -> None:
        self.failures = 0
        self.pauses = 0

    def failed(self, what: str) -> None:
        self.failures += 1
        if self.failures < FAILURES_BEFORE_PAUSE:
            return
        self.pauses += 1
        if self.pauses > PAUSES_BEFORE_STOP:
            raise SiteStruggling(f"{self.failures} pages in a row failed after {PAUSES_BEFORE_STOP} pauses "
                                 f"(last: {what}) - stopping; rerun the same command to resume")
        self.log(f"  {self.failures} pages in a row failed; pausing {PAUSE_SECONDS // 60} min "
                 f"({self.pauses}/{PAUSES_BEFORE_STOP})")
        self.sleep(PAUSE_SECONDS)
        self.failures = 0


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def web_snapshot(url: str, web_root: Path | None) -> tuple[bytes, str] | None:
    """``(bytes, fetched)`` of the newest HTML snapshot the web store (`src.snapshot`) holds of exactly this
    address, or None. A page a search stored there was already asked of the site; its bytes hash to the same
    ``web:<sha16>`` a fetch here would give, so the mirror files it from there and asks nothing again."""
    from . import snapshot

    if web_root is None:
        return None
    root = Path(web_root)
    best = None
    for row in read_rows(root / snapshot.WEB_INDEX):
        if row.get("url") == url and row.get("final_url", url) == url and row.get("content_type") == "text/html":
            if best is None or row.get("fetched", "") > best.get("fetched", ""):
                best = row
    if best is None:
        return None
    try:
        raw = (root / f"{best['sha']}.raw").read_bytes()
    except OSError:
        return None
    return (raw, best.get("fetched", "")) if sha16(raw) == best["sha"] else None


def fetch_page(net: Polite, store: Store, page: str, iso3: str, kind: str, refresh: bool = False,
               health: Health | None = None, now=_now) -> bytes | None:
    """The page's bytes: from the store if held, else from the web store's snapshot of the same address
    where the network names that store (:func:`web_snapshot`, `Polite.web_root`), else fetched (with
    `refresh`, conditionally).

    A fetched row's codes are left for :func:`remap`; a page already held keeps its row.
    """
    if store.held(page) and not refresh:
        return store.raw(page)
    if getattr(net, "offline", False):
        return None
    url = page_url(page)
    if not net.allowed(url):
        net.log(f"  robots.txt disallows {url} - skipped")
        return None
    old = store.rows.get(page)
    snapshot = None if refresh else web_snapshot(url, getattr(net, "web_root", None))
    if snapshot:                                      # already fetched from this address: not asked for again
        raw, fetched = snapshot
        title, text = page_text(raw)
        net.log(f"  {page}.html filed from the web store's snapshot of {fetched}, not requested")
        keep = {"codes": old.get("codes", ""), "mapped_by": old.get("mapped_by", BY_NONE)} if old else {}
        store.put(index_row(url, page, iso3, keep.get("codes", ""), kind, title, fetched, 200, raw,
                            keep.get("mapped_by", BY_NONE)), raw, text, {"etag": "", "last_modified": ""})
        return raw
    headers = {}
    if refresh and old and old.get("http_status") == "200":
        v = store.validators.get(page, {})
        if v.get("etag"):
            headers["If-None-Match"] = v["etag"]
        if v.get("last_modified"):
            headers["If-Modified-Since"] = v["last_modified"]
    try:
        response = net.get(url, headers)
    except Exception as exc:                          # noqa: BLE001 - a connection that never came back
        net.log(f"  failed {url}: {type(exc).__name__}: {exc}")
        if health:
            health.failed(url)
        return None
    status = response.status_code
    if status == 304 and old:
        if health:
            health.ok()
        return store.raw(page)
    if status in (404, 410):
        net.log(f"  {status} {url}")
        store.put(index_row(url, page, iso3, "", kind, "", now(), status, None))
        if health:
            health.ok()
        return None
    if status != 200:
        net.log(f"  {status} {url}")
        if health:
            health.failed(url)
        return None
    content_type = str(response.headers.get("Content-Type", ""))
    if not content_type.lower().startswith(("text/html", "application/xhtml")):
        net.log(f"  {url} is {content_type or 'untyped'}, not a page - skipped")
        return None
    raw = response.content
    charset = content_type.split("charset=")[-1].strip() if "charset=" in content_type.lower() else None
    title, text = page_text(raw, charset)
    keep = {"codes": old.get("codes", ""), "mapped_by": old.get("mapped_by", BY_NONE)} if old else {}
    row = index_row(url, page, iso3, keep.get("codes", ""), kind, title, now(), status, raw,
                    keep.get("mapped_by", BY_NONE))
    store.put(row, raw, text, {"etag": response.headers.get("ETag", ""),
                               "last_modified": response.headers.get("Last-Modified", "")})
    if health:
        health.ok()
    return raw


# ---------------------------------------------------------------------------- images (2026-10-19)
#
# **FOTW's images became a source on 2026-10-19** (ruled by Jens Nordmark (@nordmarj) on FOTW's own
# copyright page, `TERMS_URL`, overturning "no images" for pictures): a last staging layer after
# `data/reconstructed`, used only for a role no other layer fills. Its terms license only what the
# *contributors* drew - "If the contributor states the source of the information, we report it,
# otherwise we assume it is new material and the copyright is owned by the contributor" - so a picture
# is taken only where the page's own caption names who drew it ("image by X"), never one "located",
# "sent" or "found" by somebody, and never one the caption says came from elsewhere. Which picture on a
# page is the unit's current flag or emblem is a reader's call from the page's text, written in a picks
# table (:data:`PICK_COLUMNS`) that :func:`stage_images` checks against the stored page before fetching.
#
#     uv run python -m src.fotw --stage-images PICKS.tsv --fetched DIR [--apply]
#
# The terms, quoted where the deck carries a FOTW picture (:data:`COPYRIGHT_TEXT`): at most 5% of the
# site's images (it states "more than 225,000 images" on its home page, 2026-10-19), the author and the
# site quoted, the pictures not altered (the keyline and the masks are presentation, ruled the same
# day), non-commercial and non-political use, a non-Internet copy carrying this text and never sold.

IMAGES_DIR = datasets.path("fotw_images")
IMAGES_LAYER = IMAGES_DIR.name          # told apart by its folder's name, as the government layers are
IMAGE_HOSTS = ("www.crwflags.com", "crwflags.com", "www.fotw.info", "fotw.info")
IMAGE_PATH = re.compile(r"^/fotw/images/[a-z0-9]/[^/]+\.(?:gif|png|jpe?g|svg|webp)$", re.I)
IMAGE_LICENCE = "FOTW terms (non-commercial, credit author and site, unaltered)"
SITE_CREDIT = "FOTW Flags Of The World website at https://www.fotw.info/"
#: What an emblem cut out of a flag drawing says after the site (ruled 2027-01-01 by Jens Nordmark (@nordmarj)): the page its
#: credit leads to shows a flag.
CUT_CREDIT = " (the emblem of the flag drawing)"
TERMS_URL = "https://www.crwflags.com/fotw/flags/disclaim.html"
TERMS_CITE = "web:923ff2a3519f5350"     # the page as served on 2026-10-19 (`Last modified: 2023-11-18`)
SITE_IMAGE_COUNT = 225_000              # "view more than 225,000 images", FOTW's home page, 2026-10-19
SHARE_LIMIT = 0.05
IMAGE_DELAY_SECONDS = 3.0
COPYRIGHT_TEXT = (
    "Some flags and emblems in this deck are from the FOTW Flags Of The World website at "
    "https://www.fotw.info/ - each note's source field names the image and its author - and are used under "
    f"its copyright terms ({TERMS_URL}): \"You can freely use any material copyrighted by the contributors "
    "of the website, provided that: you limit your use to a maximum of 5% of the images or content of the "
    "website; you quote the author; you quote the website (as \"FOTW Flags Of The World website at "
    "https://www.fotw.info/\"); you do not alter in any way the images or the content of the text; you use "
    "the material for non-commercial and non-political purposes only; if you distribute our material by a "
    "non-Internet way (e.g., floppy disks or CD-ROM) you must add this copyright text on every copy of the "
    "medium; if you distribute our materials by a non-Internet way (e.g., floppy disks or CD-ROM) you cannot "
    "sell these media.\""
)
PICK_COLUMNS = ("code", "role", "ordinal", "page", "image", "contributor", "why")
# A caption that does not say a contributor drew the picture: it was found elsewhere.
NOT_DRAWN = re.compile(r"\b(?:located|sent|found|posted|taken|supplied|resized|modified)\s+(?:by|from)\b|"
                       r"\bimage\s+(?:from|courtesy|source)\b|\bwikimedia\b|\bcommons\b", re.I)
DRAWN_BY = re.compile(r"\b(?:images?|drawn|drawing|versions?)\s+(?:contributed\s+)?by\b", re.I)
# Any credit, drawn or not ("image located by X", "by X , 6 October 1999"): who the caption names.
CREDITED_BY = re.compile(r"\bby\b", re.I)
_MONTH = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?"
CAPTION_DATE = re.compile(
    rf"\b\d{{1,2}}\s+{_MONTH}\s+(?:1[89]|20)\d\d\b|\b{_MONTH}\s+\d{{1,2}},?\s+(?:1[89]|20)\d\d\b|"
    rf"\b(?:1[89]|20)\d\d-\d\d-\d\d\b|\b{_MONTH}\s+(?:1[89]|20)\d\d\b|\b(?:19[89]|20[0-3])\d\b")
# Where a name runs on into the caption's next words with no comma between ("image by Jaume Ollé
# Overview Coat of Arms ..."): the words FOTW's pages put there, at which the name stops.
_NOT_A_NAME = frozenset("""overview description presentation flag flags coat arms see background about image
    images variant variants former previous current source sources the this that a an in on i it from based
    proportions construction adopted official ceremonial seal emblem logo municipality historical history
    usage period also note notes reported previously after according left right top bottom both all
    there these here we my our its his her their when what which who if as at to for with""".split())
_NAME_PARTICLES = frozenset({"and", "&", "de", "da", "das", "do", "dos", "van", "von", "der", "den", "di", "del",
                             "la", "le", "du", "y", "e", "ter", "ten", "bin", "al", "el"})


def drawn_by_contributor(caption: str) -> bool:
    """Does the caption say a contributor drew the picture - "image by X", nothing before it saying
    it was located, sent or taken from elsewhere? The test :func:`check_pick` applies before staging,
    and the ``drawn`` column of the image mirror."""
    drawn = DRAWN_BY.search(caption or "")
    return bool(drawn) and not NOT_DRAWN.search(caption[: drawn.start()])


def caption_credit(caption: str) -> tuple[str, str, bool]:
    """``(contributor, date, drawn)`` as a picture's caption gives them: the name after "image by"
    (else after the first "by"), up to its comma; the first date after it as written; and
    :func:`drawn_by_contributor`. A best reading for an index, never a staging decision: a pick's
    contributor is checked against the caption itself (:func:`check_pick`)."""
    caption = _one_line(caption)
    drawn = drawn_by_contributor(caption)
    match = DRAWN_BY.search(caption) if drawn else CREDITED_BY.search(caption)
    if not match:
        return "", "", drawn
    rest = caption[match.end():]
    head = re.split(r"\s*[,;(\[]|\s+-\s+|\s+based\s+on\b", rest, maxsplit=1)[0]
    first_date = CAPTION_DATE.search(head)
    if first_date:
        head = head[: first_date.start()]
    words = []
    for word in head.split():
        bare = word.strip(".:'\"")
        if not bare or bare.lower() in _NOT_A_NAME or re.fullmatch(r"\d.*", bare):
            break
        if bare[0].islower() and bare.lower() not in _NAME_PARTICLES:
            break
        words.append(bare)
        if len(words) >= 6:
            break
    while words and words[-1].lower() in _NAME_PARTICLES:
        words.pop()
    if not words:
        return "", "", drawn
    # The date FOTW writes after the name (", 28 April 2025"), never one further on in the caption.
    after = rest.find(words[-1]) + len(words[-1])
    date_match = CAPTION_DATE.match(re.sub(r"^[\s,;:]{0,6}", "", rest[after:after + 40]))
    return " ".join(words), (date_match.group(0) if date_match else ""), drawn


class ImageProblem(ValueError):
    pass


def is_image_layer(folder) -> bool:
    return Path(folder).name == IMAGES_LAYER


def image_url_ok(url: str) -> bool:
    parsed = urlparse(str(url or ""))
    return parsed.scheme in ("http", "https") and (parsed.hostname or "").lower() in IMAGE_HOSTS \
        and bool(IMAGE_PATH.match(parsed.path))


def credit_line(contributor: str) -> str:
    return f"{_one_line(contributor)}, {SITE_CREDIT}"


def contributor_of(credit: str) -> str:
    """The author a `credit` names before the site, or '' where it names none."""
    credit = _one_line(credit)
    credit = credit.removesuffix(CUT_CREDIT)
    if not credit.endswith(SITE_CREDIT):
        return ""
    return credit[: -len(SITE_CREDIT)].rstrip(" ,;")


def row_problems(row: dict) -> list[str]:
    """The FOTW layer's rules on an attribution row: an image on FOTW's own host, FOTW's terms as the
    licence, a credit naming the contributor *and* the site, and the page's stored snapshot cited."""
    problems = []
    if not image_url_ok(row.get("source", "")):
        problems.append("`source` is not an image URL on FOTW's own site (crwflags.com/fotw/images/...)")
    if str(row.get("licence", "")).strip() != IMAGE_LICENCE:
        problems.append(f"`licence` is not `{IMAGE_LICENCE}`")
    if not contributor_of(row.get("credit", "")):
        problems.append(f"`credit` must name the contributor, then `{SITE_CREDIT}` (FOTW's terms: "
                        "quote the author, quote the website)")
    if "cut out" in str(row.get("note", "")) and not str(row.get("credit", "")).endswith(CUT_CREDIT):
        problems.append(f"`credit` of an emblem cut out of a flag drawing must end with `{CUT_CREDIT.strip()}`")
    if not re.search(r"\bweb:[0-9a-f]{16}\b", str(row.get("note", ""))):
        problems.append("`note` cites no stored snapshot of the FOTW page (web:<16 hex>)")
    return problems


def source_line(row: dict) -> str:
    """What a FOTW picture puts in a note's `source`: the image, its author and the site, and for an emblem cut out of a
    flag drawing that it is one (`CUT_CREDIT`).

    Every FOTW-layer picture a build ships passes through here (`assets.attribution_for`), so this is
    also where the build counts them against the 5% (:func:`note_shipped`)."""
    note_shipped(row.get("source", "") or row.get("file", ""))
    credit = _one_line(row.get("credit", ""))
    cut = CUT_CREDIT if credit.endswith(CUT_CREDIT) else ""
    return f"{row.get('source', '')} (image by {credit_line(contributor_of(credit))}{cut})"


# ---------------------------------------------------------------------------- the 5% (2026-10-21)
#
# FOTW's terms: "you limit your use to a maximum of 5% of the images or content of the website". **Only
# the images the deck ships count** (ruled 2026-10-21 by Jens Nordmark (@nordmarj)): the store is read,
# never redistributed. Counted twice, the same way: offline by `--image-share` (:func:`count_shipped`,
# every live card's layered files), and inside a build by :func:`note_shipped`, which every FOTW picture
# the build prepares passes through - so a build that would ship more than the limit stops with an
# asset problem naming the count, never a deck.

_SHIPPED: set[str] = set()            # the distinct FOTW images this process has prepared for a card


def share_limit() -> int:
    """The most distinct FOTW images a deck may ship: :data:`SHARE_LIMIT` of :data:`SITE_IMAGE_COUNT`."""
    return int(SHARE_LIMIT * SITE_IMAGE_COUNT)


def share_message(count: int) -> str:
    return (f"FOTW's 5% exceeded: {count:,} distinct FOTW images would ship, the limit is {share_limit():,} "
            f"({SHARE_LIMIT:.0%} of the site's {SITE_IMAGE_COUNT:,}; {TERMS_URL}); drop pictures from "
            f"{IMAGES_DIR} before building")


def note_shipped(image: str) -> int:
    """Count one FOTW image a build is preparing for a card; raise `assets.AssetProblem` once the
    distinct count passes :func:`share_limit`. Returns the count so far."""
    _SHIPPED.add(str(image))
    if len(_SHIPPED) > share_limit():
        from .assets import AssetProblem

        raise AssetProblem(share_message(len(_SHIPPED)))
    return len(_SHIPPED)


def reset_shipped() -> None:
    _SHIPPED.clear()


def count_shipped(layers, codes, tables: dict | None = None) -> dict[str, list[str]]:
    """``FOTW image -> ["<code> <role><ordinal>", ...]`` for every file a card in `codes` takes from
    `layers` (`assets.find_layered`, as the build does) that is a FOTW picture: any file of the FOTW layer,
    and a file in any other layer whose attribution names an image on FOTW's site (a FOTW picture promoted
    to a checked folder still counts). Keyed on the image URL, so one picture on several cards, or as its
    unmasked twin, counts once."""
    from . import assets as assets_mod

    from .media import parse_basename

    layers = [Path(l) for l in layers]
    tables = tables if tables is not None else {l: assets_mod.load_attribution(l) for l in layers}
    # Only a code with a FOTW file somewhere can ship one, so the layering (a few dozen `exists` per code,
    # slow over thousands of codes on a synced drive) is asked for those codes alone.
    holders = set()
    for layer in layers:
        names = [p.name for p in layer.iterdir()] if layer.is_dir() else []
        table = tables.get(layer) or {}
        for name in names:
            if is_image_layer(layer) or image_url_ok(table.get(name, {}).get("source", "")):
                try:
                    holders.add(parse_basename(Path(name).stem + ".png")[0])
                except Exception:                     # noqa: BLE001 - sources.tsv, a README: not a picture
                    continue
    out: dict[str, list[str]] = {}
    for code in (c for c in codes if c in holders):
        for role, ordinal, path in assets_mod.find_layered(layers, code, tables):
            folder = Path(path).parent
            source = (tables.get(folder) or {}).get(Path(path).name, {}).get("source", "")
            if is_image_layer(folder) or image_url_ok(source):
                out.setdefault(source or Path(path).as_posix(), []).append(f"{code} {role}{ordinal}")
    return out


def image_share(config: Path = Path("config.toml")) -> dict:
    """`--image-share`: the distinct FOTW images every live card of the deck would ship, against the limit."""
    from . import defunct, keys
    from .config import RunConfig

    cfg = RunConfig.load(config)
    gone = defunct.codes(cfg.notes_file)
    codes = sorted(e.code for e in keys.load_entities() if e.status == "live" and e.code not in gone)
    shipped = count_shipped(cfg.asset_layers, codes)
    with_fotw = {card.split()[0] for cards in shipped.values() for card in cards}
    return {"cards": len(codes), "images": len(shipped), "limit": share_limit(), "cards_with_fotw": len(with_fotw),
            "share": len(shipped) / SITE_IMAGE_COUNT, "by_image": shipped}


class _Pictures(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items: list = []
        self.href: str | None = None
        self.heading: str | None = None
        self.words: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a" and a.get("href"):
            self.href = a["href"]
        elif tag == "img" and a.get("src"):
            self.items.append(("img", {"src": a["src"], "href": self.href, "alt": a.get("alt") or ""}))
        elif tag in ("h1", "h2", "h3", "h4"):
            self.heading, self.words = tag, []

    def handle_endtag(self, tag):
        if tag == "a":
            self.href = None
        if tag == self.heading:
            self.items.append(("head", " ".join("".join(self.words).split())))
            self.heading = None

    def handle_data(self, data):
        if self.heading:
            self.words.append(data)
        else:
            self.items.append(("text", data))


def pictures(raw: bytes) -> list[dict]:
    """Each picture on a stored page under FOTW's own `images/` tree: its ``src``, the ``href`` wrapping
    it, its ``alt``, the last heading above it and its ``caption`` (the text up to the next picture or
    heading, where FOTW writes "image by X, date")."""
    walk = _Pictures()
    walk.feed(decode(raw))
    out, heading = [], ""
    items = walk.items
    for i, (kind, value) in enumerate(items):
        if kind == "head":
            heading = value
            continue
        if kind != "img" or "/images/" not in value["src"] or "/misc/" in value["src"]:
            continue
        caption = []
        for later_kind, later in items[i + 1:]:
            if later_kind in ("img", "head") and (later_kind == "head" or "/images/" in later["src"]):
                break
            if later_kind == "text":
                caption.append(later)
        out.append({**value, "heading": heading, "caption": " ".join(" ".join(caption).split())[:600]})
    # Two pictures side by side under one caption ("current and earlier versions; images by X"): the first
    # takes the caption of the next one under the same heading.
    for n in range(len(out) - 2, -1, -1):
        if not out[n]["caption"] and out[n + 1]["heading"] == out[n]["heading"]:
            out[n]["caption"] = out[n + 1]["caption"]
    return out


def _fold(text: str) -> str:
    from .text import fold_tight

    return fold_tight(text)


def check_pick(pick: dict, store: Store, sections: dict[tuple[str, str], str] | None = None) -> tuple[dict, dict]:
    """``(page row, picture)`` for one pick, or :class:`ImageProblem`: the page is stored and joined to
    the pick's code by a code join or a reader's link, the picture is on it, and its caption says the
    named contributor drew it.

    **Where the reader's link names a section of a list page** (`sections`, :func:`link_sections`; read
    off the committed table when not given), the picture must be in that section: a list page carries
    every unit's pictures, and a region takes only its own (ruled 2026-10-27)."""
    if sections is None:
        sections = link_sections(read_links(LINKS))
    page, code = pick["page"], pick["code"]
    row = store.rows.get(page)
    if not row or row.get("http_status") != "200":
        raise ImageProblem(f"{code}: page {page} is not stored")
    if code not in set(row.get("codes", "").replace(";", " ").split()) or \
            row.get("mapped_by") in ("", BY_NONE, NOT_CURRENT):
        raise ImageProblem(f"{code}: page {page} is not joined to it (codes {row.get('codes') or '-'}, "
                           f"mapped_by {row.get('mapped_by') or '-'}); a page's name is never a join")
    raw = store.raw(page)
    if raw is None or sha16(raw) != row.get("sha16"):
        raise ImageProblem(f"{code}: the stored {page}.html no longer hashes to its cite")
    section = sections.get((page, code), "")
    if section:
        found = [p for p in section_pictures(raw, section) if p["src"] == pick["image"]]
        if not found:
            raise ImageProblem(f"{code}: {pick['image']} is not a picture in section #{section} of {page}, "
                               f"the region's section of the list page")
    else:
        found = [p for p in pictures(raw) if p["src"] == pick["image"]]
    if not found:
        raise ImageProblem(f"{code}: {pick['image']} is not a picture on {page}")
    picture = found[0]
    caption = picture["caption"]
    if not drawn_by_contributor(caption):
        raise ImageProblem(f"{code}: the caption of {pick['image']} names nobody who drew it: {caption[:120]!r}")
    contributor = _one_line(pick.get("contributor", ""))
    if not contributor or any(_fold(name) not in _fold(caption)
                              for name in re.split(r"\s+and\s+|\s*,\s*", contributor) if name):
        raise ImageProblem(f"{code}: {contributor!r} is not who the caption names: {caption[:120]!r}")
    return row, picture


def _image_size(raw: bytes) -> tuple[int, int]:
    from PIL import Image

    with Image.open(io.BytesIO(raw)) as im:
        return im.size


def fetch_image(net: Polite, url: str) -> bytes:
    if not image_url_ok(url):
        raise ImageProblem(f"{url} is not an image on FOTW's site")
    if not net.allowed(url):
        raise ImageProblem(f"robots.txt disallows {url}")
    response = net.get(url)
    if response.status_code != 200:
        raise ImageProblem(f"{url}: HTTP {response.status_code}")
    kind = str(response.headers.get("Content-Type", "")).lower()
    if not kind.startswith("image/"):
        raise ImageProblem(f"{url} is {kind or 'untyped'}, not an image")
    return response.content


def image_choices(page: str, picture: dict) -> list[str]:
    """The picture's URL, and before it the larger one its link opens where FOTW offers one."""
    base = page_url(page)
    urls = [urljoin(base, picture["src"])]
    if picture.get("href"):
        wider = urljoin(base, picture["href"])
        if wider != urls[0] and image_url_ok(wider):
            urls.insert(0, wider)
    return urls


def stage_images(picks: list[dict], store: Store, net, layers, fetched: Path, apply: bool, today: str,
                 layer_dir: Path = IMAGES_DIR, log=print,
                 rejected_file: Path = datasets.resolve("assets/notes/rejected.tsv"),
                 sections: dict[tuple[str, str], str] | None = None) -> list[dict]:
    """Fetch each pick's picture (the largest FOTW offers, its bytes untouched) into ``fetched`` and, with
    ``apply``, stage it into ``layer_dir`` with its attribution row - only where no layer in ``layers``
    already fills the role, and only past the staging checks every government file goes through.
    Returns one result per pick: ``status`` ``staged`` | ``would-stage`` | ``fetched`` | ``refused``."""
    from . import assets as assets_mod
    from . import government
    from .media import asset_basename

    fetched = Path(fetched)
    fetched.mkdir(parents=True, exist_ok=True)
    if sections is None:                          # a list page's section limits a region's pictures
        sections = link_sections(read_links(LINKS))
    results = []
    for pick in picks:
        code, role, ordinal = pick["code"], pick["role"], int(pick.get("ordinal") or 1)
        result = {**pick, "status": "refused", "file": "", "url": "", "size": "", "problems": ""}
        results.append(result)
        try:
            row, picture = check_pick(pick, store, sections)
            best = None
            for url in image_choices(pick["page"], picture):
                # A picture fetched before (a dry run, then --apply) is read back, never requested twice.
                cached = fetched / "by_url" / (sha16(url.encode("utf-8")) + Path(urlparse(url).path).suffix.lower())
                try:
                    if cached.exists():
                        raw = cached.read_bytes()
                    else:
                        raw = fetch_image(net, url)
                        cached.parent.mkdir(parents=True, exist_ok=True)
                        cached.write_bytes(raw)
                    size = _image_size(raw)
                except Exception as exc:                  # noqa: BLE001 - a bad link falls back to the picture
                    log(f"  {code} {role}: {url}: {exc}")
                    continue
                if best is None or size[0] * size[1] > best[2][0] * best[2][1]:
                    best = (url, raw, size)
            if best is None:
                raise ImageProblem(f"{code}: no picture could be fetched for {pick['image']}")
            url, raw, size = best
            ext = Path(urlparse(url).path).suffix.lstrip(".").lower().replace("jpeg", "jpg")
            local = fetched / asset_basename(code, role, ordinal, ext)
            local.write_bytes(raw)
            result.update(file=local.as_posix(), url=url, size=f"{size[0]}x{size[1]}")
            filled = {r for r, _, _ in assets_mod.find_layered([l for l in layers if not is_image_layer(l)], code)}
            if role in filled:
                result["status"] = "fetched"
                result["problems"] = f"a layer already fills {role}: a candidate replacement, not staged"
                continue
            # `rejected.tsv` refuses a FOTW picture by its file name on FOTW's site (`gr-cr0.gif`), as
            # `geo-deck --reject` writes it: a dropped picture is never staged again.
            problems = government.staging_problems(local, code, role, layers, source=url,
                                                   rejected_file=rejected_file)
            if problems:
                raise ImageProblem("; ".join(problems))
            note = (f"staged {today} under the 2026-10-19 ruling that FOTW's images are a "
                    f"last layer for a role no other layer fills: {_one_line(pick.get('why', ''))}; page "
                    f"{row['url']} ({row.get('title', '')}; web:{row['sha16']}, stored {row.get('fetched', '')[:10]}, "
                    f"joined by {row.get('mapped_by')}); the picture as FOTW serves it, {size[0]}x{size[1]}, "
                    f"sha256 {hashlib.sha256(raw).hexdigest()[:16]}, bytes unaltered; terms {TERMS_URL} ({TERMS_CITE})")
            attribution = {"source": url, "licence": IMAGE_LICENCE, "credit": credit_line(pick["contributor"]),
                           "note": note, "keyline": ""}
            problems = row_problems(attribution)
            if problems:
                raise ImageProblem("; ".join(problems))
            if apply:
                government.stage(local, layer_dir, code, role, ordinal, attribution)
                result["status"] = "staged"
            else:
                result["status"] = "would-stage"
        except (ImageProblem, government.GovernmentProblem) as exc:
            result["problems"] = str(exc)
        log(f"  {code} {role}{ordinal}: {result['status']} {result['url'] or pick['image']} {result['problems']}")
    return results


def staged_count(layer_dir: Path = IMAGES_DIR) -> int:
    from .commons import load_attribution_rows

    return len(load_attribution_rows(Path(layer_dir))) if Path(layer_dir).is_dir() else 0


# ---------------------------------------------------------------------------- the image mirror (2026-10-21)
#
# **FOTW's terms are used as written, no longer narrowed** (ruled 2026-10-21 by Jens Nordmark (@nordmarj),
# overturning "text only, no bulk crawl" and "the last layer"): the images of every joined page are
# mirrored, page by page with robots.txt obeyed and a polite delay, and **the 5% counts what the deck
# ships, never the store** - the store is read, not redistributed (:func:`image_share`).
#
#     uv run python -m src.fotw --mirror-images [ISO3 ...] [--joined-only] [--seed DIR]
#     uv run python -m src.fotw --images-status
#
# ``data/fotw/images/<ISO3>/<file>`` holds each picture exactly as FOTW serves it, under its own name on
# FOTW's site; ``data/fotw/images/index.tsv`` (:data:`IMAGE_COLUMNS`) one row per picture per page: the
# page, the image URL, ``shown`` (``src``, the picture on the page, or ``link``, the larger image the
# picture links to), the file, its sha256, bytes and size in px, the caption's contributor and date, and
# ``drawn`` - :func:`drawn_by_contributor`, the test a pick must pass before it is staged. The pictures are
# read off the stored ``.html``, which keeps its ``<img>`` tags; no page is fetched again for them. One
# connection, :data:`IMAGE_DELAY_SECONDS` apart, under the store's own lock so a page fetch never runs
# beside it; a URL already held is never requested again, so a rerun resumes.

IMAGE_STORE = ROOT / "images"
IMAGE_INDEX = "index.tsv"
IMAGE_LOG = "mirror.log"
IMAGE_COLUMNS = ("page", "iso3", "url", "shown", "file", "sha256", "bytes", "width", "height",
                 "contributor", "date", "drawn", "caption", "http_status", "fetched", "via")
_FILE_COLUMNS = ("file", "sha256", "bytes", "width", "height", "http_status", "fetched", "via")
SHOWN, LINKED = "src", "link"
NOT_IMAGE = "not-image"                 # `http_status` of a URL that answered 200 with something else
ROBOTS_REFUSED = "robots"               # `http_status` of a URL robots.txt disallows
IMAGE_SAVE_EVERY = 25
_UNSAFE_FILE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def page_images(page: str, raw: bytes) -> list[dict]:
    """The FOTW pictures on one stored page, each once: ``url``, ``shown``, ``contributor``, ``date``,
    ``drawn`` (``yes``/``no``) and ``caption``. A picture that links a larger image on FOTW's own tree
    gives that image a row too, with the picture's caption (:func:`image_choices`)."""
    out: dict[str, dict] = {}
    base = page_url(page)
    for picture in pictures(raw):
        contributor, date, drawn = caption_credit(picture["caption"])
        credit = {"contributor": contributor, "date": date, "drawn": "yes" if drawn else "no",
                  "caption": picture["caption"][:300]}
        src = urljoin(base, picture["src"])
        if not image_url_ok(src):
            continue
        out.setdefault(src, {"url": src, "shown": SHOWN, **credit})
        if picture.get("href"):
            wider = urljoin(base, picture["href"])
            if wider != src and image_url_ok(wider):
                out.setdefault(wider, {"url": wider, "shown": LINKED, **credit})
    return list(out.values())


@dataclass
class ImageStore:
    root: Path = IMAGE_STORE
    rows: dict[tuple[str, str], dict] = field(default_factory=dict)      # (page, url) -> row

    @classmethod
    def open(cls, root: Path = IMAGE_STORE) -> "ImageStore":
        root = Path(root)
        rows = {(r["page"], r["url"]): {c: r.get(c, "") for c in IMAGE_COLUMNS} for r in read_rows(root / IMAGE_INDEX)}
        return cls(root, rows)

    def by_url(self) -> dict[str, dict]:
        """``url -> its file columns`` (:data:`_FILE_COLUMNS`), from whichever row holds them."""
        out: dict[str, dict] = {}
        for r in self.rows.values():
            if r.get("http_status") and (r["url"] not in out or r.get("file")):
                out[r["url"]] = {c: r.get(c, "") for c in _FILE_COLUMNS}
        return out

    def held(self, info: dict | None) -> bool:
        """A URL fetched (its file still on disk) or recorded as missing: never requested again."""
        if not info:
            return False
        if info.get("http_status") == "200":
            return bool(info.get("file")) and (self.root / info["file"]).exists()
        return info.get("http_status") in ("404", "410", NOT_IMAGE, ROBOTS_REFUSED)

    def file_for(self, iso3: str, url: str, taken: dict[str, str]) -> str:
        """``<ISO3>/<FOTW's file name>``, the URL's hash added only where another URL has the name."""
        from urllib.parse import unquote

        name = _UNSAFE_FILE.sub("_", unquote(Path(urlparse(url).path).name)) or "image"
        rel = f"{iso3}/{name}"
        if taken.get(rel.lower(), url) != url:
            stem, ext = os.path.splitext(name)
            rel = f"{iso3}/{stem}~{sha16(url.encode('utf-8'))[:8]}{ext}"
        return rel

    def save(self) -> None:
        write_rows(self.root / IMAGE_INDEX, IMAGE_COLUMNS,
                   sorted(self.rows.values(), key=lambda r: (r["iso3"], r["page"], r["url"])))


def load_seed(seed: Path | None) -> dict[str, Path]:
    """``url -> file`` from an earlier live fetch kept elsewhere: a folder with a `pics.tsv` naming each
    ``url`` and its ``local`` file under ``img/``."""
    if not seed:
        return {}
    seed = Path(seed)
    out = {}
    for r in read_rows(seed / "pics.tsv"):
        path = seed / "img" / r.get("local", "")
        if r.get("url") and r.get("local") and path.is_file():
            out[r["url"]] = path
    return out


def mirror_pages(store: Store, joined_only: bool = False, countries: list[str] | None = None) -> list[str]:
    """The stored pages whose pictures the mirror records: every page held (200), or with `joined_only`
    only those joined to a card (``codes`` not empty)."""
    wanted = {c.upper() for c in countries or []}
    out = []
    for page, row in store.rows.items():
        if row.get("http_status") != "200" or (wanted and row["iso3"] not in wanted):
            continue
        if joined_only and not row.get("codes", "").strip():
            continue
        out.append(page)
    return sorted(out, key=lambda p: (store.rows[p]["iso3"], p))


def mirror_estimate(store: Store, images: ImageStore, pages: list[str], seed: dict[str, Path],
                    delay: float = IMAGE_DELAY_SECONDS) -> dict:
    """How many requests the mirror would make over `pages`, and roughly how long they take."""
    held = images.by_url()
    urls = set()
    for page in pages:
        raw = store.raw(page)
        if raw is not None:
            urls.update(p["url"] for p in page_images(page, raw))
    have = {u for u in urls if images.held(held.get(u))}
    seeded = {u for u in urls - have if u in seed}
    new = urls - have - seeded
    return {"pages": len(pages), "urls": len(urls), "held": len(have), "seeded": len(seeded),
            "requests": len(new), "hours": round(len(new) * delay / 3600, 1)}


def _image_info(raw: bytes) -> tuple[str, str]:
    try:
        w, h = _image_size(raw)
        return str(w), str(h)
    except Exception:                                 # noqa: BLE001 - an SVG, or bytes PIL cannot read
        return "", ""


def mirror_images(store: Store, images: ImageStore, net, pages: list[str], seed: dict[str, Path] | None = None,
                  health: Health | None = None, log=print, now=_now, save_every: int = IMAGE_SAVE_EVERY) -> Counter:
    """Record and download the pictures on `pages`. A URL already held is reused; a URL in `seed` is
    copied from there; any other is fetched once. Saves the index every `save_every` fetches, so an
    interrupted run loses at most that many rows' bookkeeping (their files are found again by URL)."""
    seed = seed or {}
    held = images.by_url()
    taken = {info["file"].lower(): url for url, info in held.items() if info.get("file")}
    tally: Counter = Counter()
    since_save = 0
    keys_of: dict[str, set] = {}
    for key in images.rows:
        keys_of.setdefault(key[0], set()).add(key)
    try:
        for n, page in enumerate(pages, 1):
            row = store.rows[page]
            raw = store.raw(page)
            if raw is None or sha16(raw) != row.get("sha16"):
                log(f"  {page}: the stored page is missing or no longer hashes to its cite - skipped")
                tally["page-skipped"] += 1
                continue
            found = page_images(page, raw)
            shown = {f["url"] for f in found}
            for key in [k for k in keys_of.get(page, ()) if k[1] not in shown]:
                images.rows.pop(key, None)            # a picture the page no longer shows
            for picture in found:
                url = picture["url"]
                info = held.get(url)
                if not images.held(info):
                    info = _get_image(images, net, url, row["iso3"], taken, seed, health, log, now)
                    if info is None:
                        tally["failed"] += 1
                        continue
                    held[url] = info
                    tally["seeded" if info["via"].startswith("seed") else "fetched"] += 1
                    since_save += 1
                else:
                    tally["held"] += 1
                images.rows[(page, url)] = {"page": page, "iso3": row["iso3"], **picture, **info}
            if since_save >= save_every:
                images.save()
                since_save = 0
            if n % 100 == 0:
                log(f"[images {n}/{len(pages)} pages] {dict(tally)}; {getattr(net, 'requests', 0)} requests")
    finally:
        images.save()
    return tally


def _get_image(images: ImageStore, net, url: str, iso3: str, taken: dict[str, str], seed: dict[str, Path],
               health: Health | None, log, now) -> dict | None:
    """One URL's file columns, fetched or copied from `seed`; None where it failed and may be retried."""
    if url in seed:
        raw, via, fetched = seed[url].read_bytes(), f"seed: {seed[url].parent.parent.name}/img/{seed[url].name}", \
            datetime.fromtimestamp(seed[url].stat().st_mtime, timezone.utc).isoformat(timespec="seconds")
    else:
        if not net.allowed(url):
            return {**dict.fromkeys(_FILE_COLUMNS, ""), "http_status": ROBOTS_REFUSED, "fetched": now(), "via": "fetched"}
        try:
            response = net.get(url)
        except Exception as exc:                      # noqa: BLE001 - a connection that never came back
            log(f"  failed {url}: {type(exc).__name__}: {exc}")
            if health:
                health.failed(url)
            return None
        status = response.status_code
        if status != 200:
            log(f"  {status} {url}")
            if status in (404, 410):
                if health:
                    health.ok()
                return {**dict.fromkeys(_FILE_COLUMNS, ""), "http_status": str(status), "fetched": now(), "via": "fetched"}
            if health:
                health.failed(url)
            return None
        if health:
            health.ok()
        kind = str(response.headers.get("Content-Type", "")).lower()
        if not kind.startswith("image/"):
            log(f"  {url} is {kind or 'untyped'}, not an image")
            return {**dict.fromkeys(_FILE_COLUMNS, ""), "http_status": NOT_IMAGE, "fetched": now(), "via": "fetched"}
        raw, via, fetched = response.content, "fetched", now()
    rel = images.file_for(iso3, url, taken)
    target = images.root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)
    taken[rel.lower()] = url
    width, height = _image_info(raw)
    return {"file": rel, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": str(len(raw)), "width": width,
            "height": height, "http_status": "200", "fetched": fetched, "via": via}


def images_summary(images: ImageStore) -> str:
    rows = list(images.rows.values())
    files = images.by_url()
    ok = {u for u, i in files.items() if i.get("http_status") == "200"}
    drawn = {r["url"] for r in rows if r["url"] in ok and r.get("drawn") == "yes"}
    size = sum(int(files[u]["bytes"] or 0) for u in ok)
    status = Counter(i.get("http_status") for i in files.values())
    return (f"{len(rows)} pictures on {len({r['page'] for r in rows})} pages over {len({r['iso3'] for r in rows})} "
            f"countries; {len(files)} distinct URLs ({', '.join(f'{n} {k}' for k, n in sorted(status.items()))}); "
            f"{len(ok)} images held, {size:,} bytes; {len(drawn)} of them drawn by a contributor on at least one "
            f"page (the staging test).")


# ---------------------------------------------------------------------------- the plan

@dataclass
class Candidate:
    iso3: str
    page: str
    kind: str
    found_on: str
    decision: str = FETCH
    mapped: bool = False            # a code join names it: Wikidata's P3089, or a region's Wikipedia page


def country_pages(country_index: bytes, countries: list[str],
                  wikidata_country: dict[str, str] | None = None) -> tuple[dict[str, str], list[str]]:
    """``ISO3 -> FOTW page`` for each country the country index links, and those it does not.

    A country the index does not link takes the one page its own Wikidata items name (P3089, from
    :func:`country_ids`): Northern Cyprus is `cy-trnc`, which the index leaves out and which both
    Q23681's flag item and English Wikipedia's `Flag of Northern Cyprus` cite (2026-09-26).
    """
    import pycountry

    linked = set(links(country_index, COUNTRY_INDEX))
    alpha2 = {c.alpha_3: c.alpha_2.lower() for c in pycountry.countries}
    found, missing = {}, []
    for iso3 in countries:
        page = NON_ISO_COUNTRY_PAGES.get(iso3) or alpha2.get(iso3)
        if page and page in linked:
            found[iso3] = page
        elif (wikidata_country or {}).get(iso3):
            found[iso3] = wikidata_country[iso3]
        else:
            missing.append(iso3)
    return found, missing


# FOTW's page names for one country's first-level units, where they share a shape its other pages do
# not - the rule that lets a crowded index give up its first level and nothing else. Each was read
# off the index on 2026-09-26, and is checked again at every plan: a pattern matching more pages
# than the country has units plus :data:`PATTERN_SLACK` is refused whole (:func:`pattern_pages`).
FIRST_LEVEL_PATTERNS: dict[str, tuple[str, str]] = {
    "CRI": (r"cr-(?:[acghlp]|sj)",
            "`cr-` lists the seven provinces under one or two letters (`cr-a` Alajuela ... `cr-sj` San "
            "José) and each canton under its province's letters and a number (`cr-a-01`)"),
    "ISR": (r"il-[a-z]",
            "`il-` lists each district under one letter (`il-n` Northern District ... `il-s` Southern) "
            "and its subdistricts and towns under two or more; `il-w` Judea and Samaria is the seventh"),
    "LTU": (r"lt-[a-z]{2}",
            "`lt-sub` lists the ten counties under two letters (`lt-al` Alytus county) and every "
            "municipality and town under five, its county's two first (`lt-alalb`)"),
    "MAR": (r"ma-[a-z]{2}",
            "`ma-` lists the 2015 regions under two letters (`ma-bm` Béni Mellal-Khénifra, `ma-cs` "
            "Casablanca-Settat, `ma-dd` Dakhla-Oued Ed-Dahab - FOTW has pages for three of the twelve) "
            "and the provinces and prefectures under three (`ma-agd` Agadir)"),
    "ROU": (r"ro-[a-z]{2}",
            "`ro-sub` lists the 41 counties and Bucharest under their two-letter plate codes (`ro-ab` "
            "Alba, `ro-bu` Bucureşti) and cities under five letters (`ro-albai` Alba Iulia)"),
    "SVN": (r"si-\d\d",
            "`si-munic`, a list page (2026-10-27), links the 12 statistical regions under two digits (`si-01` "
            "Pomurska ... `si-12` \"Oblano-kraška\", the link texts as read 2026-10-27) and the municipalities under "
            "three (`si-070`) or a name"),
}
PATTERN_SLACK = 2


def pattern_pages(iso3: str, candidates, units: int) -> set[str]:
    """The candidates the country's :data:`FIRST_LEVEL_PATTERNS` entry names, or none at all where
    it names more than the country has units plus :data:`PATTERN_SLACK` - a pattern that has stopped
    describing the first level (FOTW renamed its pages, or the deck's units changed)."""
    pattern = FIRST_LEVEL_PATTERNS.get(iso3)
    if not pattern:
        return set()
    hits = {n for n in candidates if re.fullmatch(pattern[0], n)}
    return hits if len(hits) <= units + PATTERN_SLACK else set()


def plan_subdivisions(iso3: str, cc: str, index_pages: dict[str, bytes], units: int,
                      wikidata_pages: set[str], wikipedia_pages: set[str] = frozenset(),
                      country_raw: bytes | None = None, list_pages: dict[str, bytes] | None = None,
                      second_tokens: set[str] | frozenset[str] = frozenset(),
                      nested: dict[str, set[str]] | None = None) -> list[Candidate]:
    """The subdivision pages the index pages link, plus those Wikidata or a region's Wikipedia page
    names, each with a decision.

    Judged **per index page**: one that links more first-level-shaped pages than :func:`allowance`
    lists a second tier (Estonia's `ee-` has its municipalities beside its counties) or a historical
    set (France's `fr-prov`, the traditional provinces), and from it only the pages a code join
    already names (P3089, a region's Wikipedia page) or the country's verified
    :data:`FIRST_LEVEL_PATTERNS` are fetched; the rest is left ``over-cap``. A named page is always
    fetched. `country_raw`, the country's own page, is judged as one more index **where no index page
    links a first-level-shaped page at all**: many countries link their units from the country page
    and have no index (Micronesia's four states, Guam's villages, Mayotte's communes). Where an index
    exists, the country page's links are its forces, ministries and history (`us-911`, `pl-polic`):
    taken everywhere, on 2026-09-26, they added 364 pages to fetch.

    **`list_pages`, the country's stored list pages (:func:`is_list_page`), are judged as indexes too**
    (ruled 2026-10-27 by Jens Nordmark (@nordmarj)): `mk-munic` links the Macedonian municipalities' pages,
    `eg-gover` the Egyptian governorates', and no index did. They are read after the indexes and the
    country page, so an index's decision on a page stands; a crowded list leaves its pages
    ``list-over-cap`` rather than ``over-cap`` - Slovenia's `si-munic` lists 222 municipalities beside the
    12 regions, Serbia's `rs-munic` its municipalities beside the districts - which `--fetch-more` does not
    take (:func:`more_candidates`). Measured 2026-10-27: every subdivision page as an index would have
    added 3,585 pages, 1,259 of them in countries with a region still lacking a page; the list pages alone
    add the units their lists name.

    **A second tier's page is taken from a crowded source only for a card of that tier**: where a code join
    names it, as above, or where its token is the ISO 3166-2 suffix of one of the country's second-level
    cards (`second_tokens`, :meth:`Regions.second_tokens`: ``fr-2a`` for ``FR-2A``). The token only plans the
    fetch; the page's codes still come from a join, never from its name. Everything else such a source
    links - a historical set, a lower tier, a unit the deck has no card for - stays ``over-cap``.

    **A page nested under a first-level unit's own page is planned for a second-level card of that unit**
    (`nested`, :meth:`Regions.nested_tokens`): ``es-an-al``, linked by an index, where ``es-an`` is joined
    to the first-level card and ``al`` is the ISO 3166-2 suffix of a second-level card under it. The same
    token under another unit's page (``es-ic-gi``, an island, beside ``es-ct-gi``) is no card's and is not
    planned, nor is any other nested page: the lower tier stays out.
    """
    named = set(wikidata_pages) | set(wikipedia_pages)
    sources = dict(index_pages)
    if country_raw is not None and not any(_unit_links(raw, found_on, cc, sources)
                                           for found_on, raw in index_pages.items()):
        sources[cc] = country_raw
    lists = {p: raw for p, raw in (list_pages or {}).items() if p not in sources and p != cc}
    every = {n for found_on, raw in sources.items() for n in links(raw, found_on)}
    # The pattern is checked over the lists apart, so a list cannot unsettle an index's verified pattern.
    by_pattern = pattern_pages(iso3, every, units) | pattern_pages(
        iso3, {n for found_on, raw in lists.items() for n in links(raw, found_on)}, units)
    seen: dict[str, Candidate] = {}
    rank = {FETCH: 0, OVER_CAP: 1, LIST_OVER_CAP: 2}
    for found_on, raw in [*sources.items(), *lists.items()]:
        names = _unit_links(raw, found_on, cc, {**sources, **lists} if found_on in lists else sources)
        crowded = len(names) > allowance(units)
        left = LIST_OVER_CAP if found_on in lists else OVER_CAP
        for name in names:
            mapped = name in named
            for_card = mapped or name in by_pattern or subdivision_token(name, cc) in second_tokens
            decision = left if crowded and not for_card else FETCH
            if name not in seen or rank[decision] < rank[seen[name].decision]:
                seen[name] = Candidate(iso3, name, SUBDIVISION, found_on, decision, mapped)
    if nested:
        for found_on, raw in [*sources.items(), *lists.items()]:
            for name in links(raw, found_on):
                parent, _, token = name.rpartition("-")
                if token and token in nested.get(parent, ()) and name not in seen and name not in sources:
                    seen[name] = Candidate(iso3, name, SUBDIVISION, found_on, FETCH, name in named)
    for name in sorted(named):
        if name not in seen and name not in sources and name != cc:
            found_on = FOUND_BY_WIKIDATA if name in wikidata_pages else FOUND_BY_WIKIPEDIA
            seen[name] = Candidate(iso3, name, SUBDIVISION, found_on, FETCH, True)
    return list(seen.values())


def _unit_links(raw: bytes, found_on: str, cc: str, sources) -> list[str]:
    """The first-level-shaped pages a page links, less every index - by name or by its link text, so
    an index not yet fetched (`cz-re` "Czech Regions") is not planned as a unit as well."""
    return [n for n, text in anchors(raw, found_on)
            if n not in sources and not is_index_link(n, text, cc) and subdivision_token(n, cc) is not None]


def spec_pages(raw: bytes, page: str, cc: str) -> list[str]:
    """The construction or specification pages a subdivision page links, in the country's pages."""
    out = []
    for name, text in anchors(raw, page):
        if (name.startswith((cc + "-", cc + "_")) and SPEC_TEXT.search(text) and not is_index_page(name, cc)
                and "hist" not in name):
            out.append(name)
    return out


def _country_index(net: Polite, root: Path, refresh: bool) -> bytes:
    """FOTW's country index, kept beside the store as the discovery root (not a country's page)."""
    path = Path(root) / f"{COUNTRY_INDEX}.html"
    if path.exists() and not refresh:
        return path.read_bytes()
    response = net.get(page_url(COUNTRY_INDEX))
    response.raise_for_status()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(response.content)
    return response.content


def pages_by_country(by_page: dict[str, set[str]]) -> dict[str, set[str]]:
    """``ISO3 -> {FOTW pages}`` a code join names for that country's regions."""
    from . import notedata

    out: dict[str, set[str]] = {}
    for page, codes in by_page.items():
        for code in codes:
            out.setdefault(notedata.country_of(code), set()).add(page)
    return out


def index_links(raw: bytes, found_on: str, cc: str) -> list[str]:
    """The index pages a page links (:func:`is_index_link`)."""
    return [name for name, text in anchors(raw, found_on) if name != cc and is_index_link(name, text, cc)]


def discover(net: Polite, store: Store, countries: list[str], regions: Regions, by_id: dict[str, set[str]],
             refresh: bool = False, health: Health | None = None, by_wiki: dict[str, set[str]] | None = None,
             wikidata_country: dict[str, str] | None = None) -> tuple[list[Candidate], list[str]]:
    """Fetch country and index pages; return every planned page and the countries not linked.

    A country-level card with no first-level unit in the deck is planned for its own page alone: its
    indexes are not read and nothing it links is planned, since no card could take such a page."""
    index_raw = _country_index(net, store.root, refresh)
    cards = set(regions.countries)
    wanted = [c for c in countries if regions.units(c) or c in cards]
    pages, missing = country_pages(index_raw, wanted, wikidata_country)
    from_wikidata, from_wikipedia = pages_by_country(by_id), pages_by_country(by_wiki or {})
    linked = set(links(index_raw, COUNTRY_INDEX))
    plan: list[Candidate] = []
    for n, (iso3, cc) in enumerate(sorted(pages.items()), 1):
        net.log(f"[plan {n}/{len(pages)}] {iso3} {cc}.html")
        raw = fetch_page(net, store, cc, iso3, COUNTRY, refresh, health)
        plan.append(Candidate(iso3, cc, COUNTRY, COUNTRY_INDEX if cc in linked else FOUND_BY_WIKIDATA))
        if raw is None or not regions.units(iso3):
            continue
        indexes: dict[str, bytes] = {}
        frontier = [(cc, raw)]
        for _depth in range(2):
            nxt = []
            for found_on, body in frontier:
                for name in index_links(body, found_on, cc):
                    if name in indexes:
                        continue
                    got = fetch_page(net, store, name, iso3, SUBDIVISION_INDEX, refresh, health)
                    plan.append(Candidate(iso3, name, SUBDIVISION_INDEX, found_on))
                    if got is not None:
                        indexes[name] = got
                        nxt.append((name, got))
            frontier = nxt
        lists = {p: got for p, r in sorted(store.rows.items()) if r.get("iso3") == iso3 and is_list_page(r)
                 for got in [store.raw(p)] if got is not None}
        plan.extend(plan_subdivisions(iso3, cc, indexes, regions.units(iso3), from_wikidata.get(iso3, set()),
                                      from_wikipedia.get(iso3, set()), raw, lists, regions.second_tokens(iso3),
                                      regions.nested_tokens(iso3, {p: r.get("codes", "") for p, r in store.rows.items()
                                                                   if r.get("iso3") == iso3})))
    # Another country's own page is never a subdivision: `cy.html` links `cy-trnc`, Northern Cyprus.
    countries_pages = set(pages.values())
    return [c for c in plan if c.kind == COUNTRY or c.page not in countries_pages], missing


def more_candidates(store: Store, regions: Regions, every_country: bool = False,
                    countries: list[str] | None = None) -> list[Candidate]:
    """`--fetch-more`: the subdivision pages a joined country's indexes link that the store lacks - the
    plan's ``over-cap`` pages (an index listing a second tier in the same shape) and any ``fetch`` page
    never held - under the 2026-10-21 ruling that pages beyond the joined ones may be stored.

    **Only in a country where a region still has no page**, unless `every_country`: a new page can give a
    card a page only there (a country whose every region is joined gains nothing by it), and the ruling
    allows no bulk crawl beyond what the task needs. Each page once, in plan order.

    The pages a stored list page links are planned as an index's are (2026-10-27, :func:`plan_subdivisions`)
    and taken here alike - except those only a *crowded* list links (``list-over-cap``), a second tier."""
    wanted = {c.upper() for c in countries or []}
    mapped = {c for r in store.rows.values() if r.get("kind") in MAPPED_KINDS for c in r.get("codes", "").split()}
    wanting = {iso3 for iso3, codes in regions.by_country.items() if any(c not in mapped for c in codes)}
    out, seen = [], set()
    for r in read_rows(store.root / PLAN):
        owner = is_owner_list(r.get("decision", ""))
        if r.get("kind") != SUBDIVISION or not (owner or r.get("decision") in (OVER_CAP, FETCH)):
            continue
        if r["page"] in seen or store.held(r["page"]) or (wanted and r["iso3"] not in wanted):
            continue
        if not every_country and not owner and r["iso3"] not in wanting:
            continue
        seen.add(r["page"])
        out.append(Candidate(r["iso3"], r["page"], SUBDIVISION, r["found_on"], r["decision"] if owner else MORE))
    return out


def is_owner_list(decision: str) -> bool:
    return decision == OWNER_LIST or decision.startswith(OWNER_LIST + ":")


def kept_decision(decision: str) -> bool:
    """A plan decision that records how a page was (or is to be) fetched outside the plan's own rules - `more`
    (`--fetch-more`) or `owner-list:<date>` - and that no plan derives from the stored pages: a plan never
    rewrites it (:func:`write_plan`), so planning again offline is idempotent. Without it an offline `--plan`
    rewrote 1,166 `more` rows as `over-cap` and 182 as `fetch` (measured 2026-10-27)."""
    return decision == MORE or is_owner_list(decision)


def owner_list_plan(rows: list[dict], plan_rows: list[dict], ruled: str) -> tuple[list[Candidate], list[str]]:
    """The plan rows for a list of pages a ruling named (`page`, `code`, optionally `found_on`), decision
    `owner-list:<ruled>`: a page already planned keeps its country and `found_on`, any other takes its region's
    country and the row's `found_on` (the site index page that names it, say), else :data:`FOUND_BY_OWNER`. Returns the candidates and every problem (a malformed page, a page given two
    countries)."""
    from . import notedata

    if not re.fullmatch(r"\d{4}-\d\d-\d\d", ruled or ""):
        return [], [f"the ruling date {ruled!r} is not YYYY-MM-DD"]
    planned: dict[str, list[dict]] = {}
    for r in plan_rows:
        planned.setdefault(r["page"], []).append(r)
    out, problems, seen = [], [], {}
    for r in rows:
        page, code = r.get("page", "").strip(), r.get("code", "").strip()
        if not PAGE_NAME.match(page):
            problems.append(f"{page!r}: not a FOTW page name")
            continue
        iso3 = notedata.country_of(code) if code else ""
        if page in seen:
            if iso3 and iso3 != seen[page]:
                problems.append(f"{page}: listed for {seen[page]} and {iso3}")
            continue
        earlier = [p for p in planned.get(page, []) if p["kind"] == SUBDIVISION]
        if earlier:
            iso3, found_on = earlier[0]["iso3"], earlier[0]["found_on"]
        elif not iso3:
            problems.append(f"{page}: no code to place it in a country")
            continue
        else:
            found_on = r.get("found_on", "").strip() or FOUND_BY_OWNER
        seen[page] = iso3
        out.append(Candidate(iso3, page, SUBDIVISION, found_on, f"{OWNER_LIST}:{ruled}"))
    return out, problems


def write_plan(root: Path, plan: list[Candidate], replan: bool = False) -> None:
    """Merge candidates into `plan.tsv`. With `replan`, a planned country's earlier rows are replaced
    (its specification rows, found while fetching, are kept).

    **A row whose decision records a fetch outside the plan's rules (:func:`kept_decision`) is never
    rewritten by a candidate whose decision does not**, nor dropped by `replan`: the plan derives `fetch`,
    `over-cap` and `list-over-cap` from the stored pages, and cannot know that `--fetch-more` or a ruled
    list took a page. So planning again changes no row it did not derive."""
    countries = {c.iso3 for c in plan} if replan else set()
    table = {(r["iso3"], r["page"]): r for r in read_rows(Path(root) / PLAN)
             if r["iso3"] not in countries or r["kind"] == SPECIFICATION or kept_decision(r["decision"])}
    for c in plan:
        was = table.get((c.iso3, c.page))
        if was and kept_decision(was["decision"]) and not kept_decision(c.decision):
            continue
        table[(c.iso3, c.page)] = {"iso3": c.iso3, "page": c.page, "kind": c.kind, "found_on": c.found_on,
                                   "decision": c.decision}
    write_rows(Path(root) / PLAN, PLAN_COLUMNS, sorted(table.values(), key=lambda r: (r["iso3"], r["page"])))


# ---------------------------------------------------------------------------- remapping and reports

def remap(store: Store, regions: Regions, by_id: dict[str, set[str]],
          by_wiki: dict[str, set[str]] | None = None, by_reading: dict[str, set[str]] | None = None) -> dict:
    """Re-derive every row's codes offline; write `unmapped.tsv` and `conflicts.tsv`.

    A stored page's `kind` follows `plan.tsv` where the plan now files it differently - `pk-isl` was
    fetched as an index and is Islamabad's page - so the rules can be corrected without a refetch.
    A page the plan makes a country's own is moved to that country (`cy-trnc`, fetched first as a
    candidate subdivision of Cyprus, is Northern Cyprus's page); its bytes and so its cite are unchanged.

    Two passes: the three code joins first, over every page, so that the regions they link are known
    before any reading is weighed; then `by_reading` (:func:`reading_by_page`), which a page takes
    only where neither it nor the region has a code join (:func:`map_page`).
    """
    by_wiki = by_wiki or {}
    by_reading = by_reading or {}
    plan_rows = read_rows(store.root / PLAN)
    parent = {r["page"]: r["found_on"] for r in plan_rows if r["kind"] == SPECIFICATION}
    planned_kind = {(r["iso3"], r["page"]): r["kind"] for r in plan_rows}
    country_of_page = {r["page"]: r["iso3"] for r in plan_rows if r["kind"] == COUNTRY}
    for row in list(store.rows.values()):          # a country's page first stored as another's subdivision
        owner = country_of_page.get(row["page"])
        if owner and (row["iso3"] != owner or row["kind"] != COUNTRY):
            _refile(store, row, owner, COUNTRY)
    cc_of = country_page_names(store)
    conflicts = []
    mappable = []
    for row in store.rows.values():
        kind = planned_kind.get((row["iso3"], row["page"]))
        if kind in (SUBDIVISION_INDEX, SUBDIVISION) and row["kind"] in (SUBDIVISION_INDEX, SUBDIVISION):
            row["kind"] = kind
        if row.get("http_status") != "200" or row["kind"] == SPECIFICATION:
            continue
        mappable.append((row, store.text(row["page"])))
    joined_to: dict[str, set[str]] = {}                 # region -> the pages a code join links it to
    first: dict[str, str] = {}                          # page -> `mapped_by` from the code joins alone
    for row, text in mappable:                          # pass 1: the code joins alone
        codes, how = map_page(row["page"], row["kind"], row["iso3"], text, by_id, regions,
                              cc_of.get(row["iso3"], ""), by_wiki, row.get("title", ""))
        first[row["page"]] = how
        if row["kind"] == SUBDIVISION and how in CODE_JOINS:
            for c in codes.split():
                joined_to.setdefault(c, set()).add(row["page"])
    for row, text in mappable:                          # pass 2: the reading, where no code join answers
        cc = cc_of.get(row["iso3"], "")
        codes, how = map_page(row["page"], row["kind"], row["iso3"], text, by_id, regions, cc,
                              by_wiki, row.get("title", ""), by_reading, set(joined_to))
        row["codes"], row["mapped_by"] = codes, how
        dropped = sorted(c for c in set(by_reading.get(row["page"], ())) - set(codes.split())
                         if c in joined_to) if how == BY_READING else []
        if dropped:                                     # a list page's sections: one region's reading set aside
            conflicts.append({"page": row["page"], "iso3": row["iso3"], "wikidata_P3089": "", "wikipedia_link": "",
                              "iso_crosswalk": "", "reading": " ".join(dropped),
                              "why": "the reading's region has a code join to another page: " + ", ".join(
                                  f"{c} is {p}'s" for c in dropped for p in sorted(joined_to.get(c, ())))
                              + " (the page's other sections stand)"})
        if how == CONFLICT:
            isos = iso_codes_in_text(text, cc)
            read = sorted(by_reading.get(row["page"], ()))
            elsewhere = sorted(f"{c} is {p}'s" for c in read for p in joined_to.get(c, ()) if p != row["page"])
            conflicts.append({"page": row["page"], "iso3": row["iso3"],
                              "wikidata_P3089": " ".join(sorted(by_id.get(row["page"], ()))),
                              "wikipedia_link": " ".join(sorted(by_wiki.get(row["page"], ()))),
                              "iso_crosswalk": " ".join(sorted(isos)),
                              "reading": " ".join(read),
                              "why": "the code joins disagree" if first[row["page"]] == CONFLICT else
                              "the reading disagrees with the page's code join" if not elsewhere else
                              "the reading's region has a code join to another page: " + ", ".join(elsewhere)})
    for row in store.rows.values():                   # a specification page takes its subdivision's codes
        if row["kind"] == SPECIFICATION:
            up = store.rows.get(parent.get(row["page"], ""), {})
            row["codes"], row["mapped_by"] = up.get("codes", ""), up.get("mapped_by", BY_NONE)
    store.save()
    mapped = {c for r in store.rows.values() if r["kind"] in MAPPED_KINDS for c in r["codes"].split()}
    pages_by_country = Counter(r["iso3"] for r in store.rows.values()
                               if r["kind"] == SUBDIVISION and r.get("http_status") == "200")
    unmapped = [{"iso3": iso3, "code": code, "name": regions.names.get(code, ""),
                 "fotw_pages_for_country": str(pages_by_country.get(iso3, 0))}
                for iso3, codes in sorted(regions.by_country.items()) for code in sorted(codes)
                if code not in mapped]
    write_rows(store.root / UNMAPPED, UNMAPPED_COLUMNS, unmapped)
    write_rows(store.root / CONFLICTS, CONFLICT_COLUMNS, conflicts)
    return {"mapped_regions": len(mapped), "unmapped_regions": len(unmapped), "conflicts": len(conflicts),
            "by": Counter(r["mapped_by"] for r in store.rows.values() if r.get("http_status") == "200"),
            "regions_by": regions_by_method(store)}


def _refile(store: Store, row: dict, iso3: str, kind: str) -> None:
    """Move a stored page to another country's folder and kind - its bytes, and so its cite, unchanged."""
    if row["iso3"] != iso3:
        for suffix in (".html", ".txt"):
            src = store.path(row["iso3"], row["page"], suffix)
            if src.exists():
                dst = store.path(iso3, row["page"], suffix)
                dst.parent.mkdir(parents=True, exist_ok=True)
                src.replace(dst)
    row["iso3"], row["kind"] = iso3, kind


def regions_by_method(store: Store) -> dict[str, int]:
    """How many regions at least one stored subdivision page maps to, per `mapped_by`."""
    out: dict[str, set[str]] = {}
    for r in store.rows.values():
        if r["kind"] in MAPPED_KINDS and r.get("codes"):
            out.setdefault(r["mapped_by"], set()).update(r["codes"].split())
    return {k: len(v) for k, v in sorted(out.items())}


README_TEXT = """# data/fotw - Flags of the World's subdivision pages, as text

What: the pages Flags of the World (FOTW, https://www.crwflags.com/fotw/flags/) publishes on each
country-level card of the deck and, for a country with a first-level unit in the deck, its
subdivision index pages, each first-level
subdivision's page, and any construction or specification page a subdivision page links. Written by
`python -m src.fotw`; approved 2026-09-26 by Jens Nordmark (@nordmarj): text only, no images, no bulk
crawl, every first-level subdivision's page, slowly. Not committed (`data/` is gitignored): the text
is FOTW's contributors', under FOTW's own copyright rules.

**FOTW is one compiler's evidence, not an authority.** It is a volunteer collection of reports and
carries proposals, unofficial and fictional flags beside flags in use - the Oecusse flag the deck
refused was drawn by an FOTW contributor and never used. Cite it as what its
contributors reported, and weigh it like any single source.

Layout:

- `<ISO3>/<page>.html` - the page exactly as served; `<ISO3>/<page>.txt` - its visible text, extracted
  as `src/snapshot.py` extracts text (after decoding FOTW's Latin-1 pages correctly).
- `index.tsv` - one row per page: `url, page, iso3, codes, kind, title, fetched, http_status, sha16,
  bytes, mapped_by`. `kind`: `country`, `subdivision-index`, `subdivision`, `specification`.
  `codes` (space-separated) and `mapped_by`, tried in this order: `wikidata-P3089` (a region's item,
  or its flag item via P163, carries Wikidata's Flags of the World ID naming the page),
  `wikipedia-link` (the region's own stored Wikipedia article, or the flag or arms page the mirror
  files under that region alone, cites the page - a `{{{{FOTW}}}}` template or a URL on FOTW or a
  mirror; `wikipedia_ids.tsv`), `iso-crosswalk` (the page's text labels an ISO 3166-2 code, reached
  through an agreed crosswalk key), `reading` (a reader's link committed in
  `assets/notes/fotw_links.tsv`, used only where no code join answers for the page or the region; a
  row naming a `section` links one region to that anchor's part of a list or index page, so such a page
  may carry several codes), `iso3166-1` (a country page, the country card's code),
  `conflict` (two of them disagree: no codes; see `conflicts.tsv`) or `none`.
  Never by name, and never by FOTW's page name read as an ISO code (`de-st` is Starnberg County,
  `DE-ST` Saxony-Anhalt). `sha16` is the first 16 hex digits of the SHA-256 of the bytes served: cite
  a page as `web:<sha16>` and `--apply-reading` checks the quote against the `.txt`. A 404 is recorded
  with an empty `sha16`.
- `plan.tsv` - every candidate page: `iso3, page, kind, found_on, decision` (`fetch`, or `over-cap`
  where one index links more first-level-shaped pages than twice the country's units plus ten - a
  second tier in the same shape - so only the pages a code join names, or the country's verified
  first-level page-name pattern, were fetched from it; `list-over-cap` where only a crowded list page -
  "Slovenia: Municipal flags" - links it, which `--fetch-more` leaves; `more` where `--fetch-more` stored it;
  `owner-list:<date>` where Jens Nordmark (@nordmarj) named it, `--owner-list`). `found_on` is the page that links it, or
  `wikidata-P3089` / `wikipedia-link` for a page only a code join names, `owner-list` for a named page no
  stored page plans. `--plan --offline` merges a plan made from stored pages alone, and may run while a
  fetch holds the lock; no plan rewrites a `more` or `owner-list` row.
- `wikidata_ids.tsv` - `code, item, via, fotw_id`: the Wikidata pull the mapping reads.
- `wikipedia_ids.tsv` - `code, wiki, pageid, revid, title, via, fotw_id`: every FOTW page a region's
  own stored Wikipedia page cites (`via`: `article`, `flag`, `coat-of-arms`, `flag-or-arms-page`),
  read offline from `data/wikipedia/` by `--wikipedia-ids`.
- `unmapped.tsv` - every deck region no stored page maps to, per country; `conflicts.tsv`.
- `validators.tsv` - ETag and Last-Modified per page, for conditional requests on `--refresh`.
- `superseded/`, `superseded.tsv` - a refreshed page's earlier bytes and text, so old cites resolve.
- `country.html` - FOTW's country index, the discovery root; not a country's page.
- `site/` - FOTW's site-wide keyword index (`keyworda` ... `keywordz`, as the stored pages' navigation links
  them; `--site-indexes`), with `site/index.tsv`: where a first-level page no country page links may be named.
- `fetch.log` - every run's progress.

Images (2026-10-21, FOTW's terms used as written): `images/` mirrors every stored page's pictures as
FOTW serves them, `images/index.tsv` one row per picture per page (page, url, file, sha256, bytes, px,
the caption's contributor and date, `drawn` - the staging test); `--mirror-images` fills it, one request
every {image_delay} s. The store is read, never shipped: FOTW's 5% counts only the images on cards
(`--image-share`). `more.tsv` lists the pages `--fetch-more` stored beyond the plan's cap.

Politeness: robots.txt (https://www.crwflags.com/robots.txt) read first and obeyed - it disallows only
`/troop780/` and gives no Crawl-delay; the project's User-Agent; one connection, one request at a
time, at least {delay} s apart; exponential backoff of {backoff} s on a 429, a 5xx or a connection
error; a {pause}-minute pause after {failures} pages in a row fail, and a clean stop after {pauses}
pauses; a stored page is never requested again unless `--refresh`, and then with If-None-Match /
If-Modified-Since. Resume: rerun `uv run python -m src.fotw --fetch`.

Last run: {when}. {summary}
"""


def write_readme(root: Path, when: str, summary: str) -> None:
    text = README_TEXT.format(delay=f"{DELAY_SECONDS:g}", image_delay=f"{IMAGE_DELAY_SECONDS:g}", backoff=", ".join(str(s) for s in BACKOFF_SECONDS),
                              pause=PAUSE_SECONDS // 60, failures=FAILURES_BEFORE_PAUSE,
                              pauses=PAUSES_BEFORE_STOP, when=when, summary=summary)
    (Path(root) / README).write_text(text, encoding="utf-8", newline="\n")


def summarise(store: Store) -> str:
    rows = [r for r in store.rows.values() if r.get("http_status") == "200"]
    kinds = Counter(r["kind"] for r in rows)
    by = Counter(r["mapped_by"] for r in rows if r["kind"] in MAPPED_KINDS)
    size = sum(int(r["bytes"] or 0) for r in rows)
    return (f"{len(rows)} pages stored over {len({r['iso3'] for r in rows})} countries "
            f"({', '.join(f'{kinds[k]} {k}' for k in KINDS)}); subdivision and specification pages mapped "
            f"{by[BY_P3089]} by wikidata-P3089, {by[BY_WIKIPEDIA]} by wikipedia-link, {by[BY_ISO]} by "
            f"iso-crosswalk, {by[BY_READING]} by reading, {by[CONFLICT]} in conflict; "
            f"{size:,} bytes.")


# ---------------------------------------------------------------------------- the command

class _Log:
    def __init__(self, path: Path, lock: Path | None = None) -> None:
        self.path = path
        self.lock = lock or path.parent / LOCK
        path.parent.mkdir(parents=True, exist_ok=True)

    def __call__(self, message: str) -> None:
        line = f"{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')}  {message}"
        with io.open(self.path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(line + "\n")
        if self.lock.exists():
            os.utime(self.lock)                       # a live run keeps its lock fresh
        try:
            print(line, flush=True)
        except (UnicodeEncodeError, OSError):
            pass


def _lock(root: Path) -> Path:
    path = Path(root) / LOCK
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and time.time() - path.stat().st_mtime < LOCK_STALE_SECONDS:
        raise RuntimeError(f"{path} says another run is active (pid {path.read_text().strip()}); "
                           f"delete it if that run is dead")
    path.write_text(str(os.getpid()))
    return path


def run(args, log) -> int:
    store = Store.open(args.root)
    started = time.monotonic()
    regions = load_regions()
    ids_path = Path(args.root) / IDS
    # A pull named countries is limited to them: no other country's row is asked for again or rewritten.
    only = sorted({c.upper() for c in args.countries})
    if args.pull_ids or not ids_path.exists():
        from . import notedata

        # A card whose ids the store holds must be in the report, or the pull would take them out.
        stored = {r["code"] for r in read_rows(ids_path)}
        cards = set(regions.countries).union(*regions.by_country.values())
        try:
            items = load_item_map(codes=sorted(c for c in stored & cards
                                               if not only or notedata.country_of(c) in only))
        except inputs.ReportMissing as exc:
            return inputs.refused(exc)
        if args.pull_ids and only and ids_path.exists():
            items = {code: got for code, got in items.items() if notedata.country_of(code) in only}
            write_rows(ids_path, ID_COLUMNS, rows_for_countries(read_rows(ids_path), pull_ids(items, log=log), only))
        else:
            write_rows(ids_path, ID_COLUMNS, pull_ids(items, log=log))
        log(f"wrote {ids_path}")
        if args.pull_ids:
            return 0
    id_rows = read_rows(ids_path)
    by_id = ids_by_page(id_rows)
    wiki_path = Path(args.root) / WIKI_IDS
    if args.wikipedia_ids or not wiki_path.exists():
        cited = pull_wikipedia_ids(log=log)
        if args.wikipedia_ids and only and wiki_path.exists():
            cited = rows_for_countries(read_rows(wiki_path), cited, only)
        write_rows(wiki_path, WIKI_ID_COLUMNS, cited)
        log(f"wrote {wiki_path}")
        if args.wikipedia_ids:
            return 0
    wiki_rows = read_rows(wiki_path)
    stale = {r["page"] for r in store.rows.values() if not_current(r.get("title", ""))}
    by_wiki, ambiguous = wiki_ids_by_page(wiki_rows, country_page_names(store),
                                          known_pages(read_rows(Path(args.root) / PLAN), by_id, wiki_rows), stale)
    if ambiguous:
        log(f"wikipedia-link: {len(ambiguous)} pages set aside - cited by two regions' own pages, or tied "
            f"within one region's: " + "; ".join(f"{p} ({' '.join(sorted(c))})" for p, c in sorted(ambiguous.items())))
    links = load_links(args.links, store, regions)          # refused loudly, before anything is rewritten
    by_reading = reading_by_page(links, store)
    if args.import_readings:
        paths = [p for arg in args.import_readings
                 for p in (sorted(Path(arg).glob("*.tsv")) if Path(arg).is_dir() else [Path(arg)])]
        got = import_readings(paths, store, regions, args.reader, args.date or _now()[:10], args.links, args.apply)
        why = Counter(reason if not reason.startswith("the table already holds") else "the table already holds it"
                      for _, reason in got["skipped"])
        relation = Counter(("agrees" if r["note"].startswith("agrees") else
                            "disagrees" if r["note"].startswith("disagrees") else "new") for r in got["added"])
        log(f"import-readings{'' if args.apply else ' (dry run; --apply to write)'}: {len(paths)} files; "
            f"{len(got['added'])} rows {'added' if args.apply else 'to add'} "
            f"({', '.join(f'{n} {k}' for k, n in sorted(relation.items()))}; "
            f"{', '.join(f'{n} {k}' for k, n in sorted(Counter(r['confidence'] for r in got['added']).items()))}); "
            f"{len(got['skipped'])} skipped: " + "; ".join(f"{n} {k}" for k, n in why.most_common()))
        for r, reason in got["skipped"]:
            if not reason.startswith("none"):
                log(f"  skipped {r.get('file', '')}:{r.get('line', '')} {r.get('code', '')} {r.get('page', '')}: {reason}")
        for r in got["added"]:
            if r["note"].startswith("disagrees"):
                log(f"  disagrees: {r['code']} {r['page']}: {r['note']}")
        return 0
    if args.remap:
        got = remap(store, regions, by_id, by_wiki, by_reading)
        log(f"remap: {got}")
        return 0
    if args.fetch_more:
        return _fetch_more(args, store, regions, by_id, by_wiki, by_reading, log, started)
    net = Offline(log=log) if args.offline else Polite(log=log, web_root=datasets.path("web"))
    health = Health(log=log)
    if not args.offline:
        net.check_robots()
    countries = [c.upper() for c in args.countries] or regions.planned_countries()
    try:
        plan, missing = discover(net, store, countries, regions, by_id, args.refresh, health, by_wiki,
                                 country_ids(id_rows))
        write_plan(args.root, plan, replan=not args.offline)
        to_fetch = [c for c in plan if c.kind == SUBDIVISION and c.decision == FETCH]
        new = [c for c in to_fetch if not store.held(c.page) or args.refresh]
        over = [c for c in plan if c.decision == OVER_CAP]
        log(f"plan{' (offline, merged)' if args.offline else ''}: "
            f"{sum(1 for c in plan if c.kind != SUBDIVISION)} country/index pages; "
            f"{len(to_fetch)} subdivision pages ({sum(1 for c in to_fetch if c.page in by_id)} named by Wikidata, "
            f"{sum(1 for c in to_fetch if c.page in by_wiki)} by a region's Wikipedia page), "
            f"{len(new)} not yet held - about {len(new) * net.delay / 3600:.1f} h plus specification pages; "
            f"{len(over)} over-cap left in {len({c.iso3 for c in over})} countries: "
            f"{' '.join(sorted({c.iso3 for c in over}))}")
        if missing:
            log(f"not linked from FOTW's country index: {' '.join(missing)}")
        if args.offline:
            return 0
        if args.fetch:
            for n, c in enumerate(to_fetch, 1):
                cc = c.page.split("-")[0]
                if not store.held(c.page) or args.refresh:
                    log(f"[{n}/{len(to_fetch)}] {c.iso3} {c.page}.html")
                raw = fetch_page(net, store, c.page, c.iso3, SUBDIVISION, args.refresh, health)
                for spec in spec_pages(raw or b"", c.page, cc):
                    if spec in store.rows and store.rows[spec]["kind"] != SPECIFICATION:
                        continue
                    write_plan(args.root, [Candidate(c.iso3, spec, SPECIFICATION, c.page)])
                    if not store.held(spec) or args.refresh:
                        log(f"    specification {spec}.html (from {c.page})")
                    fetch_page(net, store, spec, c.iso3, SPECIFICATION, args.refresh, health)
    except SiteStruggling as exc:
        log(str(exc))
        return 3
    finally:
        if not args.offline:            # an offline plan runs beside a fetch: the store is not its to rewrite
            _finish(args, store, regions, by_id, by_wiki, by_reading, net, started, log)
    return 0


def _finish(args, store: Store, regions: Regions, by_id, by_wiki, by_reading, net, started: float, log) -> dict:
    """Remap the store, write its README and log the summary - the end of every run that fetched pages."""
    got = remap(store, regions, by_id, by_wiki, by_reading)
    elapsed = time.monotonic() - started
    summary = (summarise(store) + f" Regions mapped: {got['mapped_regions']} "
               f"({', '.join(f'{n} by {k}' for k, n in got['regions_by'].items())}); unmapped "
               f"{got['unmapped_regions']}; conflicts {got['conflicts']}. This run: {net.requests} "
               f"requests, {elapsed / 60:.1f} min.")
    write_readme(args.root, _now(), summary)
    log(summary)
    return got


def _fetch_more(args, store: Store, regions: Regions, by_id, by_wiki, by_reading, log, started: float) -> int:
    """`--fetch-more`: store the pages :func:`more_candidates` names, as text the same way as `--fetch`,
    then remap; ``more.tsv`` lists every page it stored and what joined it."""
    countries = [c.upper() for c in args.countries]
    candidates = more_candidates(store, regions, args.every_country, countries)
    log(f"fetch-more: {len(candidates)} pages in {len({c.iso3 for c in candidates})} countries "
        f"({'every country' if args.every_country else 'countries with a region still lacking a page'}) - "
        f"about {len(candidates) * DELAY_SECONDS / 3600:.1f} h at {DELAY_SECONDS:g} s plus specification pages")
    if args.estimate:
        return 0
    before = {p: (r.get("codes", ""), r.get("mapped_by", "")) for p, r in store.rows.items()}
    net = Polite(log=log, web_root=datasets.path("web"))
    net.check_robots()
    health = Health(log=log)
    code = 0
    try:
        for n, c in enumerate(candidates, 1):
            log(f"[more {n}/{len(candidates)}] {c.iso3} {c.page}.html")
            raw = fetch_page(net, store, c.page, c.iso3, SUBDIVISION, False, health)
            if store.held(c.page):
                write_plan(args.root, [c])
            for spec in spec_pages(raw or b"", c.page, c.page.split("-")[0]):
                if spec in store.rows:
                    continue
                write_plan(args.root, [Candidate(c.iso3, spec, SPECIFICATION, c.page)])
                log(f"    specification {spec}.html (from {c.page})")
                fetch_page(net, store, spec, c.iso3, SPECIFICATION, False, health)
    except SiteStruggling as exc:
        log(str(exc))
        code = 3
    finally:
        _finish(args, store, regions, by_id, by_wiki, by_reading, net, started, log)
        new = [r for p, r in store.rows.items() if p not in before and r.get("http_status") == "200"]
        report = read_rows(Path(args.root) / MORE_REPORT)
        reported = {r["page"] for r in report}
        report += [{c: r.get(c, "") for c in MORE_COLUMNS} for r in new if r["page"] not in reported]
        for r in report:                              # the codes as this remap left them
            row = store.rows.get(r["page"], {})
            r["codes"], r["mapped_by"] = row.get("codes", ""), row.get("mapped_by", "")
        write_rows(Path(args.root) / MORE_REPORT, MORE_COLUMNS, sorted(report, key=lambda r: (r["iso3"], r["page"])))
        joined = [r for r in new if r.get("codes")]
        changed = [p for p, was in before.items() if p in store.rows
                   and (store.rows[p].get("codes", ""), store.rows[p].get("mapped_by", "")) != was]
        log(f"fetch-more: {len(new)} new pages stored, {len(joined)} joined to a card ("
            + (", ".join(f"{n} by {k}" for k, n in Counter(r["mapped_by"] for r in joined).items()) or "none")
            + f"); {len(changed)} earlier pages changed their join: {' '.join(sorted(changed)[:40])}")
    return code


# ---------------------------------------------------------------------------- the site-wide indexes

# FOTW's own site-wide index: its keyword index, one page per initial (`keyworda` ... `keywordz`), which every
# stored page's navigation and the country index link (2026-10-27: 1,470 stored pages link `keywords`, the
# country index `keywordi` "index" and `keywordc` "country code"). Each entry is a keyword - a place name, a
# charge, a colour - and the pages it occurs on, so a first-level page no country page links can still be
# named there. Kept beside the store like the country index, never as a country's page.
SITE_DIR = "site"
SITE_INDEX = "index.tsv"
SITE_COLUMNS = ("page", "url", "found_on", "fetched", "http_status", "sha16", "bytes", "title")
SITE_PAGE = re.compile(r"^keyword[a-z0-9_-]*$")
SITE_MAX_PAGES = 60                     # "at most a few dozen" (2026-10-27): a site index beyond it is refused
BOT_CHECK = re.compile(r"captcha|proof[- ]of[- ]work|verify (?:that )?you are (?:a )?human|are you a robot|"
                       r"checking your browser|challenge-platform|cf-chl", re.I)


class BotCheck(RuntimeError):
    """A page answered with a bot check: stop, never work around it."""


def site_index_names(store: Store) -> list[str]:
    """The site-wide index pages the stored pages (and the country index) link: :data:`SITE_PAGE`."""
    names = set()
    country_index = Path(store.root) / f"{COUNTRY_INDEX}.html"
    sources = [store.raw(p) for p in store.rows] + [country_index.read_bytes() if country_index.exists() else None]
    for raw in sources:
        if raw:
            names.update(n for n in links(raw, "x") if SITE_PAGE.match(n))
    return sorted(names)


def fetch_site_indexes(net, root: Path, names: list[str], log=print, now=_now) -> dict[str, bytes]:
    """Fetch FOTW's site-wide index pages `names`, and any further one they link in the same shape, into
    `<root>/site/` (kept once: a held page is not requested again); `site/index.tsv` records each. Stops on a
    bot check (:class:`BotCheck`) and refuses to go past :data:`SITE_MAX_PAGES`."""
    folder = Path(root) / SITE_DIR
    folder.mkdir(parents=True, exist_ok=True)
    table = {r["page"]: r for r in read_rows(folder / SITE_INDEX)}
    got: dict[str, bytes] = {}
    queue = [(n, "stored-pages") for n in names]
    seen = set()
    while queue:
        name, found_on = queue.pop(0)
        if name in seen:
            continue
        seen.add(name)
        if len(seen) > SITE_MAX_PAGES:
            raise RuntimeError(f"more than {SITE_MAX_PAGES} site index pages - stopping to ask")
        path = folder / f"{name}.html"
        if path.exists() and table.get(name, {}).get("http_status") == "200":
            raw = path.read_bytes()
        else:
            url = page_url(name)
            if not net.allowed(url):
                log(f"  robots.txt disallows {url} - skipped")
                continue
            log(f"[site {len(seen)}] {name}.html (from {found_on})")
            response = net.get(url)
            status = response.status_code
            raw = response.content if status == 200 else b""
            if raw and BOT_CHECK.search(decode(raw)[:20000]) and len(raw) < 20000:
                raise BotCheck(f"{url} answered with what looks like a bot check - stopping")
            row = {"page": name, "url": url, "found_on": found_on, "fetched": now(), "http_status": str(status),
                   "sha16": sha16(raw) if raw else "", "bytes": str(len(raw)) if raw else "",
                   "title": page_text(raw)[0] if raw else ""}
            table[name] = row
            if raw:
                path.write_bytes(raw)
            write_rows(folder / SITE_INDEX, SITE_COLUMNS, sorted(table.values(), key=lambda r: r["page"]))
            if status != 200:
                log(f"  {status} {url}")
                continue
        got[name] = raw
        for n in links(raw, name):
            if SITE_PAGE.match(n) and n not in seen:
                queue.append((n, name))
    return got


_SITE_ENTRY = re.compile(r"""<a\s+name\s*=\s*"([^"]*)"|<a\s+href\s*=\s*"([^"#]+?)\.html?(?:#[^"]*)?"\s*>(.*?)</a>""",
                         re.I | re.S)


def site_index_entries(raw: bytes, page: str) -> list[tuple[str, str, str]]:
    """``[(page, keyword, title)]``: each page a keyword index page links, under the keyword its ``<DT>``
    names (``<a name="absheron">``) and with the link text FOTW gives it (the page's title, lower-cased);
    a link before any keyword takes its own text as the keyword."""
    out, keyword = [], ""
    for name, href, text in _SITE_ENTRY.findall(decode(raw)):
        if name:
            keyword = " ".join(name.split())
            continue
        target = page_of(href + ".html", page_url(page))
        if not target or SITE_PAGE.match(target):
            continue
        title = " ".join(re.sub(r"<[^>]+>", "", text).split())
        out.append((target, keyword or title, title))
    return out


def _site_indexes_command(args, log) -> int:
    store = Store.open(args.root)
    names = site_index_names(store)
    log(f"site-indexes: {len(names)} index pages linked from stored pages: {' '.join(names)}")
    if args.estimate:
        return 0
    net = Polite(log=log)
    net.check_robots()
    try:
        got = fetch_site_indexes(net, Path(args.root), names, log)
    except BotCheck as exc:
        log(str(exc))
        return 5
    log(f"site-indexes: {len(got)} pages held in {Path(args.root) / SITE_DIR}; {net.requests} requests")
    return 0


def _owner_list_command(args, log) -> int:
    """`--owner-list TSV --ruled DATE`: plan the named pages as `owner-list:<DATE>` (:func:`owner_list_plan`);
    no other row changes. Refused whole on any problem."""
    plan_rows = read_rows(Path(args.root) / PLAN)
    plan, problems = owner_list_plan(read_rows(args.owner_list), plan_rows, args.ruled)
    if problems:
        for p in problems:
            log(f"owner-list: {p}")
        return 2
    old = {(r["iso3"], r["page"]): r["decision"] for r in plan_rows}
    store = Store.open(args.root)
    held = [c.page for c in plan if store.held(c.page)]
    log(f"owner-list{'' if args.apply else ' (dry run; --apply to write)'}: {len(plan)} pages in "
        f"{len({c.iso3 for c in plan})} countries, decision {plan[0].decision if plan else '-'}; "
        f"{sum(1 for c in plan if (c.iso3, c.page) not in old)} new plan rows, "
        f"{sum(1 for c in plan if (c.iso3, c.page) in old)} planned before ("
        + ", ".join(f"{n} {k}" for k, n in Counter(old[(c.iso3, c.page)] for c in plan
                                                   if (c.iso3, c.page) in old).items())
        + f"); {len(held)} already held: {' '.join(held)}")
    if args.apply:
        write_plan(args.root, plan)
    return 0


def _mirror_images_command(args) -> int:
    """`--mirror-images`: robots.txt first, then each picture once, `IMAGE_DELAY_SECONDS` apart."""
    store = Store.open(args.root)
    images = ImageStore.open(Path(args.root) / IMAGE_STORE.name)
    log = _Log(images.root / IMAGE_LOG, lock=Path(args.root) / LOCK)
    seed = load_seed(args.seed)
    pages = mirror_pages(store, args.joined_only, args.countries)
    estimate = mirror_estimate(store, images, pages, seed)
    log(f"mirror-images{' (joined pages only)' if args.joined_only else ''}: {estimate['pages']} pages, "
        f"{estimate['urls']} image URLs; {estimate['held']} held, {estimate['seeded']} copied from the seed, "
        f"{estimate['requests']} to request - about {estimate['hours']} h at {IMAGE_DELAY_SECONDS:g} s")
    if args.estimate:
        return 0
    net = Polite(delay=IMAGE_DELAY_SECONDS, log=log)
    net.check_robots()
    started = time.monotonic()
    code = 0
    try:
        tally = mirror_images(store, images, net, pages, seed, Health(log=log), log)
    except SiteStruggling as exc:
        log(str(exc))
        tally, code = Counter(), 3
    log(f"mirror-images: {dict(tally)}; {net.requests} requests, {(time.monotonic() - started) / 3600:.2f} h. "
        + images_summary(ImageStore.open(images.root)))
    return code


def _image_share_command(args) -> int:
    got = image_share(args.config)
    over = got["images"] > got["limit"]
    print(f"image-share: {got['images']:,} distinct FOTW images on {got['cards_with_fotw']:,} of {got['cards']:,} "
          f"live cards; {100 * got['share']:.3f}% of FOTW's {SITE_IMAGE_COUNT:,} images, limit {got['limit']:,} "
          f"({SHARE_LIMIT:.0%}) - {'OVER THE LIMIT' if over else 'within it'}")
    if args.report:
        write_rows(args.report, ("image", "cards"),
                   [{"image": k, "cards": " ".join(v)} for k, v in sorted(got["by_image"].items())])
    if over:
        print(share_message(got["images"]), file=sys.stderr)
        return 1
    return 0


def _stage_images_command(args) -> int:
    """`--stage-images`: robots.txt first, then one picture at a time, `IMAGE_DELAY_SECONDS` apart."""
    from .config import RunConfig

    cfg = RunConfig.load(args.config)
    layers = list(cfg.asset_layers)
    if not any(is_image_layer(l) for l in layers):
        raise SystemExit(f"{args.config}: [paths] assets_fallback does not name {IMAGES_DIR}")
    layer_dir = next(Path(l) for l in layers if is_image_layer(l))
    picks = [r for r in read_rows(args.stage_images) if r.get("code")]
    missing = [c for c in PICK_COLUMNS if picks and c not in picks[0]]
    if missing:
        raise SystemExit(f"{args.stage_images}: no column {', '.join(missing)}")
    log = _Log(Path(args.root) / LOG)
    net = Polite(delay=IMAGE_DELAY_SECONDS, log=log)
    net.check_robots()
    results = stage_images(picks, Store.open(args.root), net, layers, args.fetched, args.apply, _now()[:10],
                           layer_dir=layer_dir, log=log, sections=link_sections(read_links(args.links)))
    if args.report:
        write_rows(args.report, (*PICK_COLUMNS, "status", "file", "url", "size", "problems"), results)
    counts = Counter(r["status"] for r in results)
    total = staged_count(layer_dir)
    log(f"stage-images{'' if args.apply else ' (dry run; --apply to stage)'}: "
        + ", ".join(f"{n} {k}" for k, n in sorted(counts.items()))
        + f"; {net.requests} requests; {total} pictures in {layer_dir}, "
          f"{100 * total / SITE_IMAGE_COUNT:.3f}% of FOTW's {SITE_IMAGE_COUNT:,} images (limit {SHARE_LIMIT:.0%})")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.fotw", description=__doc__.split("\n\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--pull-ids", action="store_true", help="ask Wikidata for our regions' FOTW ids (P3089)")
    mode.add_argument("--plan", action="store_true", help="fetch country and index pages, write plan.tsv")
    mode.add_argument("--fetch", action="store_true", help="as --plan, then every planned page; resumable")
    mode.add_argument("--wikipedia-ids", action="store_true",
                      help="read the FOTW pages our regions' own stored Wikipedia pages cite (offline)")
    mode.add_argument("--remap", action="store_true", help="re-derive codes offline; unmapped.tsv, conflicts.tsv")
    mode.add_argument("--status", action="store_true", help="summarise the store")
    mode.add_argument("--import-readings", nargs="+", metavar="TSV_OR_DIR",
                      help="fill assets/notes/fotw_links.tsv from readers' TSVs (dry run without --apply)")
    mode.add_argument("--stage-images", type=datasets.resolve, metavar="PICKS_TSV",
                      help="fetch each pick's picture (PICK_COLUMNS) into --fetched and, with --apply, stage it "
                           f"into {IMAGES_DIR} where no other layer fills the role")
    mode.add_argument("--fetch-more", action="store_true",
                      help="store the subdivision pages a joined country's indexes link that the store lacks "
                           "(the plan's over-cap pages), in countries with a region still lacking a page; remap")
    mode.add_argument("--owner-list", type=datasets.resolve, metavar="TSV",
                      help="plan the pages a TSV (page, code) names as `owner-list:<--ruled>`, for --fetch-more to "
                           "take in any country (dry run without --apply)")
    mode.add_argument("--site-indexes", action="store_true",
                      help=f"fetch FOTW's site-wide keyword index pages the stored pages link into "
                           f"{ROOT / SITE_DIR} (at most {SITE_MAX_PAGES}); stops on a bot check")
    mode.add_argument("--mirror-images", action="store_true",
                      help=f"record and download the pictures on stored pages into {IMAGE_STORE}; resumable")
    mode.add_argument("--images-status", action="store_true", help="summarise the image mirror")
    mode.add_argument("--image-share", action="store_true",
                      help="count the distinct FOTW images the deck's live cards would ship against FOTW's 5%%; "
                           "exits 1 above it")
    ap.add_argument("--every-country", action="store_true", help="with --fetch-more: every country, not only "
                    "those with a region still lacking a page")
    ap.add_argument("--joined-only", action="store_true", help="with --mirror-images: only pages joined to a card")
    ap.add_argument("--seed", type=datasets.resolve, help="with --mirror-images: a folder of pictures fetched live earlier "
                    "(pics.tsv: url, local; img/), copied instead of requested")
    ap.add_argument("--estimate", action="store_true",
                    help="with --mirror-images or --fetch-more: print the request count and duration, fetch nothing")
    ap.add_argument("--fetched", type=datasets.resolve, help="with --stage-images: where the fetched pictures are kept")
    ap.add_argument("--config", type=datasets.resolve, default=Path("config.toml"),
                    help="with --stage-images: the run config whose layers are checked (default: %(default)s)")
    ap.add_argument("--report", type=datasets.resolve, help="with --stage-images or --image-share: write one row per pick, "
                    "or per FOTW image and the cards that ship it, to this TSV")
    ap.add_argument("--reader", help="with --import-readings: who read, e.g. 'reading 2026-09-27'")
    ap.add_argument("--date", help="with --import-readings: the date written (default: today, UTC)")
    ap.add_argument("--ruled", help="with --owner-list: the date of the ruling, YYYY-MM-DD")
    ap.add_argument("--apply", action="store_true",
                    help="with --import-readings, --stage-images or --owner-list: write")
    ap.add_argument("--links", type=datasets.resolve, default=LINKS, help="the reading table (default: %(default)s)")
    ap.add_argument("countries", nargs="*", metavar="ISO3", help="countries (default: every deck country)")
    ap.add_argument("--refresh", action="store_true", help="re-request stored pages, conditionally")
    ap.add_argument("--offline", action="store_true",
                    help="with --plan: plan from stored pages only, merge into plan.tsv; needs no lock")
    ap.add_argument("--root", type=datasets.resolve, default=ROOT)
    ap.add_argument("--planned", nargs="?", const="", metavar="TABLE",
                    help="with --pull-ids or --wikipedia-ids: the planned second-level units "
                         f"(second_level_planned.tsv, or TABLE), into {PLANNED_IDS} or {PLANNED_WIKI_IDS} and the "
                         f"page list {PLANNED_PAGES}, which --owner-list takes; no card table is written")
    ap.add_argument("--cited-pages", action="store_true",
                    help=f"with --planned: list in {PLANNED_PAGES} the pages the units' Wikipedia pages cite too")
    args = ap.parse_args(argv)
    if args.offline and not args.plan:
        ap.error("--offline goes with --plan")
    if args.planned is not None and not (args.pull_ids or args.wikipedia_ids):
        ap.error("--planned goes with --pull-ids or --wikipedia-ids")
    if args.cited_pages and args.planned is None:
        ap.error("--cited-pages goes with --planned")
    if args.import_readings and not args.reader:
        ap.error("--import-readings needs --reader")
    if (args.reader or args.date) and not args.import_readings:
        ap.error("--reader and --date go with --import-readings")
    if args.apply and not (args.import_readings or args.stage_images or args.owner_list):
        ap.error("--apply goes with --import-readings, --stage-images or --owner-list")
    if bool(args.ruled) != bool(args.owner_list):
        ap.error("--owner-list needs --ruled, and --ruled goes with --owner-list")
    if args.status:
        print(summarise(Store.open(args.root)))
        return 0
    if args.images_status:
        print(images_summary(ImageStore.open(Path(args.root) / IMAGE_STORE.name)))
        return 0
    if args.image_share:
        return _image_share_command(args)
    if args.stage_images:
        if not args.fetched:
            ap.error("--stage-images needs --fetched DIR")
        return _stage_images_command(args)
    if (args.joined_only or args.seed) and not args.mirror_images:
        ap.error("--joined-only and --seed go with --mirror-images")
    if args.every_country and not args.fetch_more:
        ap.error("--every-country goes with --fetch-more")
    if args.estimate and not (args.mirror_images or args.fetch_more or args.site_indexes):
        ap.error("--estimate goes with --mirror-images, --fetch-more or --site-indexes")
    log = _Log(Path(args.root) / LOG)
    if args.planned is not None:               # requests no page of the site and rewrites no card table
        return _planned_command(args, log)
    if args.offline or args.wikipedia_ids:     # neither requests a page or rewrites the index
        return run(args, log)
    if args.mirror_images:
        if args.estimate:
            return _mirror_images_command(args)
        lock = _lock(args.root)                # the store's lock: never a page fetch beside it
        try:
            return _mirror_images_command(args)
        except PermissionError as exc:
            log(str(exc))
            return 4
        finally:
            lock.unlink(missing_ok=True)
    if args.fetch_more and args.estimate:
        return run(args, log)
    if args.owner_list and not args.apply:
        return _owner_list_command(args, log)
    if args.site_indexes and args.estimate:
        return _site_indexes_command(args, log)
    lock = _lock(args.root)
    if args.owner_list or args.site_indexes:
        try:
            return _owner_list_command(args, log) if args.owner_list else _site_indexes_command(args, log)
        except PermissionError as exc:
            log(str(exc))
            return 4
        finally:
            lock.unlink(missing_ok=True)
    try:
        return run(args, log)
    except PermissionError as exc:
        log(str(exc))
        return 4
    finally:
        lock.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
