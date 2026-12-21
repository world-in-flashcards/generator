"""Heraldry of the World's pages on the deck's countries and their units, at each level the deck has, stored as
text a reading can cite.

Approved 2026-10-06 by Jens Nordmark (@nordmarj): *"Use heraldry of the world. save relevant pages
similarly as flags of the world"* - so this is :mod:`src.fotw`'s design, and reuses its machinery
(the polite fetcher, the plan table, the join arbitration, the quote check)::

    uv run python -m src.hotw --wikipedia-ids            # the HotW pages our regions' stored Wikipedia pages cite
    uv run python -m src.hotw --store "TITLE" [...]      # one page a reader found; prints its cite
    uv run python -m src.hotw --store --titles FILE      # ... the titles of a table's `page` column, in its order
    uv run python -m src.hotw --plan [ISO3 ...]          # country pages and their lists; plan.tsv; the count
    uv run python -m src.hotw --fetch [ISO3 ...]         # ... then every planned page; resumable
    uv run python -m src.hotw --fetch --level 2 [ISO3 ...]          # ... only the second level's lists and pages
    uv run python -m src.hotw --plan --offline --level 2 [ISO3 ...] # the second level sized; asks and writes nothing
    uv run python -m src.hotw --remap                    # re-derive codes offline; unmapped.tsv
    uv run python -m src.hotw --status                   # what is stored, and how many planned pages wait
    uv run python -m src.hotw --terms                    # the wiki's stated rights and its copyright page, stored
    uv run python -m src.hotw --pictures [ISO3 ...]      # the pictures of pages already held; resumable
    uv run python -m src.hotw --look CARDS.tsv           # offline: where the named cards' arms pictures are kept

Every mode that asks the site takes ``--pause SECONDS`` (the least time between two requests) and
``--max-requests N`` (a cap on the run: it stops cleanly once N requests are made, says how many planned
pages wait beyond the cap, and the same command resumes).

**Heraldry of the World (HotW) is one compiler's evidence, not an authority**: a volunteer wiki of
civic and national arms, https://www.heraldry-wiki.com/heraldrywiki/. Weigh a page like any single
source. **The mirror is text**: every request it makes is ``robots.txt`` or ``api.php`` (:meth:`Net.get`
refuses any other URL), and the stored text is the page's rendered HTML reduced to its visible text. The one
pictures a page shows are fetched with it (below) and kept outside everything a build reads.

The site, as reached on 2026-10-06
----------------------------------

Every request the tool made that day - ``robots.txt`` and ``api.php`` alike - was answered ``503`` with
a JavaScript **proof-of-work challenge** (``<title>POW</title>``, ``onehop-proof-of-work-id``) from
behind Cloudflare. That is a bot check, and **this tool never works around one**: a challenge stops
the run at once, with no retry (:class:`BotCheck`, exit 5), as a robots refusal does. The same holds
for ``robots.txt`` itself: one that cannot be read is never taken as permission (a ``503`` served for it
is no allow-all, though it can look like one). A rerun
later resumes; nothing is stored until the site answers the tool.

So the site's own structure has not yet been read through the tool, and the discovery rules below
(:data:`INDEX_TITLE`, :data:`NOT_A_UNIT_TITLE`) are written from HotW's titles as other sources cite
them (``Yemen``, ``National Arms of Jordan``, ``Rogaland``). **Read them against the first stored
country pages before trusting a plan**, as FOTW's rules were read off its stored pages.

What is fetched
---------------

1. ``country`` - a country's page, **only where a code join names it**: the country's own stored
   Wikipedia pages cite it (``wikipedia_ids.tsv``), or a reader's row in ``hotw_links.tsv`` joins a
   stored page to the country's code. Never by the country's name: HotW titles are names
   (``Yemen``), so a title is never computed from ours. A page a reader finds is stored with
   ``--store``, which prints its ``web:<sha16>``; it waits as ``unplaced`` until a join places it.
2. ``subdivision-index`` - a **list of the country's units** that the country page's own text offers
   (:func:`page_lists`): a category it links by name (``[[:Category:Lithuanian Counties|Counties]]``, read
   through the API's ``categorymembers``) or a page whose title is an index by HotW's type words
   (:data:`INDEX_TITLE`). A list is read only where its label carries the noun the deck's own cards of that
   country are categorised by, at a level the deck has (:func:`load_tiers`): the first level for every
   country, the second only for a country with second-level cards. Lists are read only from a country's
   own page (:func:`is_country_page`), never from its national arms' page, whose links are the site's
   navigation.
3. ``subdivision`` - the pages such a list names, or that the country page itself sets out under a
   heading or label carrying that noun (``Arms of Provinces``), less index, national and history pages;
   **plus every page a code join names** for one of our regions. A list longer than
   :func:`list_allowance` of the level's cards gives only the pages a code join names, the rest left
   ``over-cap``.

4. **One level down**, for a country with second-level cards (``second_level_units.tsv``): the lists each
   first-level page the plan holds offers in its **own** text, under a label carrying the noun of the country's
   second-level cards, judged by the second-level cards that lie in that first-level card where a code join says
   which card the page is (:func:`_descend`). A first-level page not yet held is read once a fetch has stored it:
   ``--fetch`` plans again after storing one, in the same run. A second-level list the country page offers is
   read as any of its lists. ``--level N`` makes a run request only that level's lists and unit pages; the plan
   it writes still holds every level, so a run of one level never drops the other's rows.

Nothing further is followed: no link a template adds (the site's navigation, its stamps and postcards
pages), no membership category (``[[Category:Abruzzo]]``, every page filed under a unit), no town or
municipality list, no list below the levels the deck has. A planned second-level unit
(``second_level_planned.tsv``) is no card, so no plan row names it: its pages are the titles its own Wikipedia
pages cite (``--wikipedia-ids --planned``, then ``--store --titles``). ``--plan --offline --level 2`` sizes the
second level from the stored pages, cards and planned units both (:func:`size_second_level`): it asks nothing,
takes no lock and writes nothing.

A page's codes: never by name
-----------------------------

``mapped_by``, in FOTW's order (:func:`src.fotw._joined` arbitrates):

``wikidata``
    **None exists.** Checked 2026-10-06: Wikidata has no property for Heraldry of the World - no
    property label matches, and no external-id formatter URL names ``heraldry-wiki`` or ``ngw.nl``
    (the same queries find FOTW's P3089). :data:`WIKIDATA_PROPERTY` is ``None`` until one exists.
``wikipedia-link``
    A region's **own** stored Wikipedia page - its article, or a flag or arms page the mirror files
    under that region alone - cites the page by a URL on ``heraldry-wiki.com`` or the wiki's old host
    ``ngw.nl/heraldrywiki`` (``wikipedia_ids.tsv``). FOTW's two uniqueness rules hold: a title two
    regions' pages cite is neither's, and a region citing several keeps the one more of its pages
    cite, or none. ``ngw.nl/int/...`` is the pre-wiki site and names no title.
``iso-crosswalk``
    The page's text labels an ISO 3166-2 code, reached through an agreed crosswalk key.
``reading``
    A reader's committed link, ``assets/notes/hotw_links.tsv`` (FOTW's :data:`src.fotw.LINK_COLUMNS`),
    used only where no code join answers for the page or the region. A level-0 code joins a country
    page. Only ``high`` and ``medium`` rows count; the evidence must be verbatim on the stored page;
    a row naming a dead code or an unknown page refuses the whole table (:func:`load_links`).
``none`` / ``conflict``
    Nothing answers, or two joins disagree (``conflicts.tsv``).

Storage, citing and politeness
------------------------------

``data/hotw/<ISO3>/<pageid>.json`` is the ``action=parse`` response exactly as served - its
``revid``, wikitext, rendered HTML and links - and ``<pageid>.txt`` the page's title and visible text
as :func:`src.snapshot.html_text` extracts it; an unplaced page sits under ``_/``. ``index.tsv``
(:data:`COLUMNS`) records the title, ``pageid`` and ``revid``. **A page is cited ``web:<sha16>``**, the
first 16 hex digits of the SHA-256 of the response bytes, exactly as a FOTW page is: `--apply-reading`
finds it through :func:`load_web` after `src.snapshot` and `src.fotw`, and checks the quote against
the ``.txt``. One cite form for every stored web page keeps a reader's brief and the applier
unchanged; the ``revid`` stays in the record for a person to see. A refreshed page whose bytes
changed keeps its old copy in ``superseded/``, so an old cite resolves.

robots.txt is read first and obeyed with no override, its Crawl-delay too; the project's
User-Agent; one request at a time, at least ``--pause`` seconds apart (:data:`src.fotw.DELAY_SECONDS`
unless given); FOTW's backoff on a 429, a plain 5xx or a connection error; a stored page is never
requested again unless ``--refresh``. ``--max-requests`` caps a run (:class:`CapReached`: a clean stop,
exit 0). One run at a time writes the store (:func:`_lock`; exit 6 where another holds it). A run named
countries still remaps every country at its end, so ``unmapped.tsv`` is always whole.

Pictures, to look at only
-------------------------

**A fetch takes the whole page, its pictures included** (ruled 2026-12-10 by Jens Nordmark (@nordmarj): "just
fetch the entire page including the pictures whenever you fetch from hotw. And we should backfill that."). Every
mode that stores a page (``--store``, ``--plan``, ``--fetch``) then fetches the pictures that page shows, and
``--pictures`` does the same for pages already held: the arms picture of every page first, then the others, so
a capped night brings what is looked at first. ``--pictures --titles FILE`` takes the pages of a table's ``page``
column, in its order; ``--pictures ISO3 ...`` those filed under the named countries.

- **A page's pictures** are the rendered pictures whose file the page's own wikitext names
  (:func:`page_pictures`); the navigation, the logo and the sister-site buttons come from templates and are
  never taken. A file the wiki serves under another name than the page's link gives is told by its alt text,
  the link's own. Its **arms** are the files it captions with its own name (:func:`arms_files`).
- **The file itself, not the thumbnail**: a thumbnail's address names its original, so no request is spent
  finding it. Measured 2026-12-10 over 453 stored pages: 2,529 distinct files, the longest side 491 px at the
  median, 908 px at the 90th percentile, one file over 4,000 px.
- **Kept by file, once**, in ``data/look_only/hotw/files/<a>/<ab>/<name>`` (the wiki's own path), however many
  pages show it. ``files.tsv`` (:data:`PICTURE_COLUMNS`) has a row a file: its address, sha256, bytes, size
  and when it was fetched; ``shown.tsv`` (:data:`SHOWN_COLUMNS`) says which page shows which file. A file the
  wiki no longer has is recorded and not asked for again.
- **robots.txt is asked about each picture's own address** (:meth:`Net.get_image`); a refusal stops the run. The
  pause, the cap and the lock are the run's; a bot check stops it at once.
- **Nothing here ships.** The folder is no picture layer (:func:`outside_layers`, checked at each run against
  the configuration): nothing a build reads names it.

**The wiki's terms ask for permission.** Its ``rightsinfo`` names a copyright page it does not have
(``Copyright``, read 2026-12-10); its general disclaimer (``Heraldrywiki:General disclaimer``, stored that day)
says its texts and pictures may be used for private purposes only after the webmaster's permission, with credit
and a link. ``--terms [TITLE]`` stores those pages (``--offline`` from pages already held) and writes
``terms.tsv`` beside the pictures. **No picture is asked for until the ``permission`` cell of ``terms.tsv`` holds
a person's record: of the webmaster's permission, or of the owner's ruling to go on without it.** No run writes
that cell. A page fetch goes on without its pictures where the record is missing, and says so.

``--look CARDS.tsv`` (columns ``code``, ``page``) asks nothing: it writes ``cards.tsv``, the arms files of each
named card's page and where they are kept, for whoever looks at them.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import os
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from html import unescape
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlencode, urljoin, urlparse
from urllib.robotparser import RobotFileParser

from . import fotw
from . import datasets

SITE = "https://www.heraldry-wiki.com"
API = SITE + "/heraldrywiki/api.php"
ROBOTS = SITE + "/robots.txt"
# The wiki's hosts, current and former: `ngw.nl/heraldrywiki` served the same titles before the move.
WIKI_HOSTS = ("heraldry-wiki.com", "www.heraldry-wiki.com", "ngw.nl", "www.ngw.nl")
WIKIDATA_PROPERTY: str | None = None      # checked 2026-10-06: none exists (module docstring)

ROOT = datasets.path("hotw")
INDEX = "index.tsv"
COLUMNS = ("title", "requested", "url", "pageid", "revid", "iso3", "codes", "kind", "fetched",
           "http_status", "sha16", "bytes", "mapped_by")
PLAN = fotw.PLAN                          # `plan.tsv`, FOTW's columns: iso3, page, kind, found_on, decision
WIKI_IDS = "wikipedia_ids.tsv"
WIKI_ID_COLUMNS = ("code", "wiki", "pageid", "revid", "title", "via", "hotw_title")
UNMAPPED = "unmapped.tsv"
UNMAPPED_COLUMNS = ("iso3", "code", "name", "hotw_pages_for_country")
CONFLICTS = "conflicts.tsv"
CONFLICT_COLUMNS = ("page", "iso3", "wikipedia_link", "iso_crosswalk", "reading", "why")
SUPERSEDED, SUPERSEDED_DIR = "superseded.tsv", "superseded"
LINKS = datasets.resolve("assets/notes/hotw_links.tsv")   # committed: a reader's link is a judgement, not a fetch
LINK_COLUMNS = fotw.LINK_COLUMNS
README, LOG = "README.md", "fetch.log"
UNPLACED_DIR = "_"

LOOK_ROOT = datasets.path("look_only") / "hotw"   # pictures to look at: no layer, never shipped
PICTURES, SHOWN, CARDS, FILES_DIR = "files.tsv", "shown.tsv", "cards.tsv", "files"
PICTURE_COLUMNS = ("file", "url", "saved_as", "sha256", "bytes", "width", "height", "http_status", "fetched")
SHOWN_COLUMNS = ("page", "file", "arms")
CARD_COLUMNS = ("card", "page", "file", "saved_as", "sha256", "bytes", "fetched")
NOT_IMAGE = "not-image"                   # `http_status` of an address that answered 200 with something else
GONE = ("404", "410", NOT_IMAGE)          # recorded, and not asked for again
TERMS, SITEINFO = "terms.tsv", "siteinfo.json"
TERMS_COLUMNS = ("title", "url", "cite", "snapshot", "rights_text", "rights_url", "fetched", "permission")
TERMS_TITLE = "Project:Copyrights"        # MediaWiki's own name for a wiki's copyright page, where rightsinfo names none
PERMISSION = "permission"                 # the one cell of `terms.tsv` a person writes: who allowed what, when, how
CATEGORY = "Category:"

COUNTRY, SUBDIVISION_INDEX, SUBDIVISION, UNPLACED = "country", "subdivision-index", "subdivision", "unplaced"
KINDS = (COUNTRY, SUBDIVISION_INDEX, SUBDIVISION, UNPLACED)
MISSING = "missing"                       # `http_status` of a title the wiki has no page for
BY_WIKIPEDIA, BY_ISO, BY_READING = fotw.BY_WIKIPEDIA, fotw.BY_ISO, fotw.BY_READING
BY_NONE, CONFLICT = fotw.BY_NONE, fotw.CONFLICT
CODE_JOINS = (BY_WIKIPEDIA, BY_ISO)
FOUND_BY_WIKIPEDIA, FOUND_BY_READING = "wikipedia-link", "reading"

# A page title that is an index of a country's units, by HotW's type words - never by a unit's name.
# Written from titles other sources cite (2026-10-06, the site unreadable): check on stored pages.
INDEX_TITLE = re.compile(
    r"^(?:(?:the\s+)?(?:civic\s+heraldry|arms|coats?\s+of\s+arms|heraldry)\s+of\s+(?:the\s+)?)?"
    r"(?:counties|provinces|regions|states|districts|departments|governorates|prefectures|parishes|"
    r"oblasts|cantons|divisions|islands|atolls|wilaya[ts]?|emirates|voivodeships|territories|"
    r"dzongkhags|zones|republics|krais|subdivisions|administrative\s+divisions)\s+(?:and\s+\w+\s+)?of\b"
    r"|^civic\s+heraldry\s+of\b", re.I)
# Linked titles that are never a first-level unit's page: national arms, history, other indexes.
NOT_A_UNIT_TITLE = re.compile(r"^(?:the\s+)?national\s|^civic\s+heraldry\b|\bhistor|\bformer\b|\bcolonial\b|"
                              r"^list\s+of\b|^category:|^file:|^image:|^template:|^help:|^special:", re.I)
NOT_INDEX_TITLE = re.compile(r"\bhistor|\bformer\b|\bcolonial\b|\bpre-|\b(?:1[5-9]|20)\d\d\b", re.I)
NAMESPACES = ("file", "image", "category", "template", "help", "special", "user", "talk",
              "mediawiki", "module", "heraldry of the world")
# What a bot-check page carries, in a response that should have been robots.txt or JSON.
CHALLENGE = (b"proof-of-work", b"<title>pow</title>", b"challenge-platform", b"cf-chl",
             b"just a moment...", b"captcha")


# The wiki's own mark of a national-arms page, in the page's wikitext: its category.
NATIONAL_ARMS = re.compile(r"\[\[\s*Category\s*:\s*National[ _]+Arms\s*(?:\||\]\])", re.I)
# The heading the wiki's country pages carry, and no arms page: a country's own page is told by it.
COUNTRY_PAGE = re.compile(r"^==+\s*Administrative\s+divisions?\s*==+\s*$", re.I | re.M)
# A list label that is never a list of today's units, whatever noun it carries.
NOT_LIST = re.compile(r"histor|\bformer\b|obsolete|colonial|abolished|educational|corporate|institutional|"
                      r"military|ecclesiastical|stamps|postcards|literature", re.I)
# A picture file's own address on the wiki: the original, never a page.
IMAGE_PATH = re.compile(r"^/heraldrywiki/images/[0-9a-f]/[0-9a-f]{2}/[^/?#]+\.(?:jpe?g|png|gif|svg|webp)$", re.I)


def is_country_page(wikitext: str) -> bool:
    """Is this a country's own page - the one that sets out its division and offers its lists - and not its
    national arms' page? Told by the page's own text: the heading every country page carries, and the wiki's
    category for national arms (which not every arms page has, so the heading is asked for too)."""
    return bool(COUNTRY_PAGE.search(wikitext or "")) and not NATIONAL_ARMS.search(wikitext or "")


class BotCheck(RuntimeError):
    """The site answered with a bot check: stop at once, never retry past it."""


class CapReached(RuntimeError):
    """The run's cap on requests is spent: a clean stop, and the same command resumes."""


class Locked(RuntimeError):
    """Another run holds the store."""


# ---------------------------------------------------------------------------- titles and URLs

def norm_title(title: str) -> str:
    """A title as MediaWiki reads it: underscores as spaces, whitespace collapsed, first letter upper."""
    t = " ".join(str(title or "").replace("_", " ").split())
    return t[:1].upper() + t[1:]


def page_url(title: str) -> str:
    return f"{SITE}/heraldrywiki/index.php?title={quote(norm_title(title).replace(' ', '_'))}"


def api_url(title: str) -> str:
    return API + "?" + urlencode({"action": "parse", "page": norm_title(title),
                                  "prop": "text|wikitext|revid|links|displaytitle", "redirects": "1",
                                  "disableeditsection": "1", "disablelimitreport": "1",
                                  "format": "json", "formatversion": "2"})


def title_from_url(url: str) -> str | None:
    """The main-namespace title a HotW URL names - ``?title=X``, ``index.php/X``, ``/wiki/X`` on
    either host - or None (another site, the pre-wiki ``ngw.nl/int/`` pages, a file or category)."""
    url = url.strip().replace("&amp;", "&")
    if "//" not in url[:8]:
        url = "https://" + url.lstrip("/")
    parts = urlparse(url)
    if (parts.hostname or "").lower() not in WIKI_HOSTS:
        return None
    path = unquote(parts.path)
    title = None
    if re.search(r"/index\.php$", path):
        title = (parse_qs(parts.query).get("title") or [None])[0]
    else:
        m = re.search(r"/(?:index\.php|wiki)/(.+)$", path)
        title = m.group(1) if m else None
    if not title:
        return None
    title = norm_title(unquote(title))
    if ":" in title and title.split(":", 1)[0].strip().lower() in NAMESPACES:
        return None
    return title or None


# A URL ends at white space, a bracket, a pipe, a quote or a brace: a template may follow it with no space
# between (``...title=Oost-Vlaanderen{{Dode link}}``), and no HotW title holds a brace.
HOTW_URL = re.compile(r"(?:https?://)?(?:www\.)?(?:heraldry-wiki\.com|ngw\.nl)/[^\s\]|{}<>\"']+", re.I)


def titles_in_wikitext(text: str) -> list[str]:
    """Every HotW title a page's wikitext cites by URL, in order, each once."""
    out = []
    for m in HOTW_URL.finditer(text or ""):
        title = title_from_url(m.group(0))
        if title and title not in out:
            out.append(title)
    return out


# ---------------------------------------------------------------------------- the Wikipedia join

def own_wikipedia_pages(mirror: Path | None = None, planned: bool = False) -> list[dict]:
    """The stored pages that are one region's or one country's own: its articles, and the flag and
    arms pages the mirror files under that code alone (:data:`src.fotw.OWN_FOLLOWUP_KINDS`). A page
    filed under any second code is nobody's own - :func:`src.fotw.own_wikipedia_pages`, both levels.
    With ``planned``, the planned units' own pages, from the mirror's `planned_*` files, under each unit's key."""
    mirror = datasets.resolve(mirror or "data/wikipedia")
    scopes: dict[str, set[str]] = {}
    rows: list[dict] = []
    prefix = "planned_" if planned else ""
    for name, col in (("index.tsv", "code"), ("followup_index.tsv", "scope")):
        for r in fotw.read_rows(mirror / (prefix + name)):
            file = r.get("file", "")
            if not file:
                continue
            codes = (r.get(col) or "").split()
            scopes.setdefault(file, set()).update(codes)
            if name == "index.tsv":
                rows.append({**r, "via": "article", "code": r.get("code", "")})
            elif r.get("kind") in fotw.OWN_FOLLOWUP_KINDS and len(codes) == 1:
                rows.append({**r, "via": r["kind"], "code": codes[0]})
    out, seen = [], set()
    for r in rows:
        if r["code"] and scopes.get(r["file"]) == {r["code"]} and (r["code"], r["file"]) not in seen:
            seen.add((r["code"], r["file"]))
            out.append(r)
    return out


def pull_wikipedia_ids(mirror: Path | None = None, planned: bool = False) -> list[dict]:
    """Every HotW title a code's own stored Wikipedia pages cite - offline, from the mirror."""
    mirror = datasets.resolve(mirror or "data/wikipedia")
    out = []
    for r in own_wikipedia_pages(mirror, planned):
        try:
            text = json.loads((mirror / r["file"]).read_text(encoding="utf-8")).get("wikitext", "")
        except (OSError, ValueError):
            continue
        for title in titles_in_wikitext(text):
            out.append({"code": r["code"], "wiki": r.get("wiki", ""), "pageid": r.get("pageid", ""),
                        "revid": r.get("revid", ""), "title": r.get("title", ""), "via": r["via"],
                        "hotw_title": title})
    return sorted(out, key=lambda r: (r["code"], r["hotw_title"], r["wiki"], r["pageid"]))


def wiki_titles(rows: list[dict]) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """``(title -> {code}, ambiguous title -> {codes})``, FOTW's two uniqueness rules
    (:func:`src.fotw.wiki_ids_by_page`): a title two codes' own pages cite is neither's, and a code
    citing several titles keeps the one more of its pages cite, or none on a tie."""
    cited: dict[str, dict[str, set[tuple[str, str]]]] = {}
    for r in rows:
        title = norm_title(r["hotw_title"])
        cited.setdefault(r["code"], {}).setdefault(title, set()).add((r.get("wiki", ""), r.get("pageid", "")))
    citers: dict[str, set[str]] = {}
    for code, titles in cited.items():
        for t in titles:
            citers.setdefault(t, set()).add(code)
    ambiguous = {t: c for t, c in citers.items() if len(c) > 1}
    ok: dict[str, set[str]] = {}
    for code, titles in cited.items():
        best = max(len(s) for s in titles.values())
        top = [t for t, s in titles.items() if len(s) == best]
        if len(top) > 1:
            for t in top:
                ambiguous.setdefault(t, set()).add(code)
        elif top[0] not in ambiguous:
            ok[top[0]] = {code}
    return ok, ambiguous


def level0(codes) -> set[str]:
    return {c for c in codes if not ("." in c or "-" in c)}


def split_levels(by_title: dict[str, set[str]]) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """``(country titles, subdivision titles)``: a join's map split by the level of the code it names."""
    l0 = {t: level0(c) for t, c in by_title.items() if level0(c)}
    l1 = {t: c - level0(c) for t, c in by_title.items() if c - level0(c)}
    return l0, l1


# ---------------------------------------------------------------------------- the store

@dataclass
class Store:
    root: Path = ROOT
    rows: dict[str, dict] = field(default_factory=dict)          # title -> index row

    @classmethod
    def open(cls, root: Path = ROOT) -> "Store":
        root = Path(root)
        return cls(root, {r["title"]: {c: r.get(c, "") for c in COLUMNS} for r in fotw.read_rows(root / INDEX)})

    def find(self, title: str) -> dict | None:
        """The row for a title, or for a title that redirected to a stored page."""
        title = norm_title(title)
        if title in self.rows:
            return self.rows[title]
        return next((r for r in self.rows.values() if title in r.get("requested", "").split(" | ")), None)

    def path(self, row: dict, suffix: str) -> Path:
        return self.root / (row["iso3"] or UNPLACED_DIR) / f"{row['pageid']}{suffix}"

    def held(self, title: str) -> bool:
        row = self.find(title)
        return bool(row) and (row.get("http_status") == MISSING or
                              (row.get("http_status") == "200" and self.path(row, ".json").exists()))

    def raw(self, title: str) -> bytes | None:
        row = self.find(title)
        if not row or row.get("http_status") != "200":
            return None
        try:
            return self.path(row, ".json").read_bytes()
        except OSError:
            return None

    def text(self, title: str) -> str:
        row = self.find(title)
        try:
            return self.path(row, ".txt").read_text(encoding="utf-8") if row and row.get("pageid") else ""
        except OSError:
            return ""

    def links(self, title: str) -> list[str]:
        """The main-namespace pages a stored page links that exist, in order, each once. A page
        downloaded by hand is the wiki's HTML, not the API's JSON: its links are read off its anchors."""
        raw = self.raw(title)
        if raw is None:
            return []
        if not raw.lstrip()[:1] == b"{":
            return html_links(raw)
        out = []
        data = json.loads(raw)
        links = data["parse"].get("links", []) if "parse" in data else data.get("query", {}).get("categorymembers", [])
        for link in links:                                 # a page's links, or a category's members
            t = norm_title(link.get("title", ""))
            if link.get("ns") == 0 and link.get("exists", True) and t and t not in out:
                out.append(t)
        return out

    def wikitext(self, title: str) -> str:
        """A stored page's own wikitext, as the API served it ("" for a list, or a page saved by hand)."""
        raw = self.raw(title)
        if raw is None or raw.lstrip()[:1] != b"{":
            return ""
        return str(json.loads(raw).get("parse", {}).get("wikitext", ""))

    def html(self, title: str) -> str:
        raw = self.raw(title)
        if raw is None or raw.lstrip()[:1] != b"{":
            return (raw or b"").decode("utf-8", errors="replace")
        return str(json.loads(raw).get("parse", {}).get("text", ""))

    def put(self, row: dict, raw: bytes | None = None, text: str = "", save: bool = True) -> None:
        """Store one page and its row. Where the page was stored with other bytes - it changed, or the wiki no
        longer has it - the old bytes and text go to `superseded/` first, so an old cite resolves."""
        old = self.find(row["title"])
        if old and old.get("sha16") and old["sha16"] != (row.get("sha16") or ""):
            self._supersede(old)
        if raw is not None:
            path = self.path(row, ".json")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            self.path(row, ".txt").write_text(text, encoding="utf-8", newline="\n")
        if old and old["title"] != row["title"]:
            self.rows.pop(old["title"], None)
        self.rows[row["title"]] = row
        if save:
            self.save()

    def _supersede(self, old: dict) -> None:
        target = self.root / SUPERSEDED_DIR
        target.mkdir(parents=True, exist_ok=True)
        for suffix in (".json", ".txt"):
            src = self.path(old, suffix)
            if src.exists():
                src.replace(target / f"{old['sha16']}{suffix}")
        fotw.write_rows(self.root / SUPERSEDED, COLUMNS, fotw.read_rows(self.root / SUPERSEDED) + [old])

    def refile(self, row: dict, iso3: str, kind: str) -> None:
        """Move a stored page to a country's folder and kind - its bytes, and so its cite, unchanged."""
        if row["iso3"] != iso3 and row.get("pageid"):
            for suffix in (".json", ".txt"):
                src = self.path(row, suffix)
                if src.exists():
                    dst = self.root / (iso3 or UNPLACED_DIR) / src.name
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    src.replace(dst)
        row["iso3"], row["kind"] = iso3, kind

    def save(self) -> None:
        order = {k: n for n, k in enumerate(KINDS)}
        fotw.write_rows(self.root / INDEX, COLUMNS,
                        sorted(self.rows.values(), key=lambda r: (r["iso3"], order.get(r["kind"], 9), r["title"])))


def load_web(sha: str, root: Path | None = None) -> dict | None:
    """The stored HotW page whose response bytes hash to `sha` - ``url``, ``title``, ``text`` - or
    None: :func:`src.snapshot.load_web`'s record shape, so a ``web:<sha16>`` cite resolves here too.
    A file on disk that no longer hashes to the cite is not returned."""
    root = ROOT if root is None else Path(root)
    for row in fotw.read_rows(root / INDEX):
        if row.get("sha16") == sha and row.get("http_status") == "200":
            base = root / (row["iso3"] or UNPLACED_DIR) / row["pageid"]
            return _record(row, base.with_suffix(".json"), base.with_suffix(".txt"), sha)
    for row in fotw.read_rows(root / SUPERSEDED):
        if row.get("sha16") == sha:
            base = root / SUPERSEDED_DIR / sha
            return _record(row, base.with_suffix(".json"), base.with_suffix(".txt"), sha)
    return None


def _record(row: dict, raw: Path, txt: Path, sha: str) -> dict | None:
    try:
        if fotw.sha16(raw.read_bytes()) != sha:
            return None
        text = txt.read_text(encoding="utf-8")
    except OSError:
        return None
    return {"sha": sha, "url": row.get("url", ""), "title": row.get("title", ""), "text": text,
            "fetched": row.get("fetched", ""), "source": "hotw", "page": row.get("title", ""),
            "revid": row.get("revid", ""), "iso3": row.get("iso3", ""), "codes": row.get("codes", "")}


# ---------------------------------------------------------------------------- the network

def is_challenge(response) -> bool:
    """Is this a bot check rather than the robots.txt or JSON asked for?"""
    kind = str((getattr(response, "headers", None) or {}).get("Content-Type", "")).lower()
    if "json" in kind or kind.startswith(("text/plain", "image/")):
        return False
    body = (getattr(response, "content", b"") or b"")[:20000].lower()
    return any(marker in body for marker in CHALLENGE)


class Net(fotw.Polite):
    """FOTW's polite fetcher for the wiki's API: one request at a time, the project's User-Agent,
    robots.txt obeyed with no override, and a bot check a hard stop, never retried."""

    def __init__(self, *args, cap: int | None = None, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.cap = cap                                # the most requests this run may make, or None

    def get(self, url: str, headers: dict | None = None):
        if url != ROBOTS and not url.startswith(API + "?"):
            raise ValueError(f"{url}: only {ROBOTS} and {API} are ever requested - no page, no image")
        return self._request(url, headers)

    def get_image(self, url: str):
        """One picture file, for the look-only route: only a file's own address on the wiki, and only
        where robots.txt, read in this run, allows that address."""
        parts = urlparse(url)
        if f"{parts.scheme}://{parts.netloc}" != SITE or parts.query or not IMAGE_PATH.match(unquote(parts.path)):
            raise ValueError(f"{url}: not a picture file of the wiki")
        if self.robots is None or not self.robots.can_fetch(self.agent, url):
            raise PermissionError(f"{ROBOTS} does not allow {url} for this User-Agent - stopping")
        return self._request(url, None)

    def _request(self, url: str, headers: dict | None = None):
        headers = {"User-Agent": self.agent, **(headers or {})}
        error: Exception | None = None
        for attempt in range(len(self.backoff) + 1):
            if self.cap is not None and self.requests >= self.cap:
                raise CapReached(f"the cap of {self.cap} requests is spent")
            self._wait()
            response = None
            try:
                response = self.http.get(url, headers=headers, timeout=fotw.TIMEOUT_SECONDS)
            except Exception as exc:                  # noqa: BLE001 - requests' own errors, retried
                error = exc
            finally:
                self._last = self.clock()
                self.requests += 1
            if response is not None and is_challenge(response):
                raise BotCheck(f"{url} answered {response.status_code} with a bot check (a proof-of-work "
                               f"or challenge page) - stopping; never worked around, rerun later")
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
        """Read robots.txt; one that cannot be read is never taken as permission."""
        response = self.get(ROBOTS)
        parser = RobotFileParser()
        if response.status_code == 200:
            parser.parse(response.text.splitlines())
        elif response.status_code in (404, 410):
            parser.allow_all = True
        else:
            raise PermissionError(f"{ROBOTS} answered {response.status_code}: not read, so not taken as "
                                  f"permission - stopping")
        self.robots = parser
        if not parser.can_fetch(self.agent, api_url("Main Page")):
            raise PermissionError(f"{ROBOTS} disallows {API} for this User-Agent - stopping")
        crawl_delay = parser.crawl_delay(self.agent)
        if crawl_delay and float(crawl_delay) > self.delay:
            self.delay = float(crawl_delay)
        self.log(f"robots.txt allows {API}; Crawl-delay {crawl_delay or 'none'}; requesting every {self.delay:g} s")


def fetch_title(net, store: Store, title: str, iso3: str, kind: str, refresh: bool = False,
                health: fotw.Health | None = None, now=fotw._now, pictures: "PictureStore | None" = None
                ) -> dict | None:
    """The page's row: from the store if held, else fetched through the API. None where nothing is
    stored. A page already held keeps its row; a title the wiki lacks is recorded ``missing``. With a
    picture store, a page stored by this call has its pictures fetched after it (a held page's are the
    backfill's, `--pictures`)."""
    held = store.find(title)
    if store.held(title) and not refresh:
        return held if held.get("http_status") == "200" else None
    if getattr(net, "offline", False):
        return None
    url = api_url(title)
    if not net.allowed(url):
        net.log(f"  robots.txt disallows {url} - skipped")
        return None
    got = _ask(net, url, title, health)
    if got is None:
        return None
    response, data = got
    if data.get("error", {}).get("code") == "missingtitle":
        net.log(f"  missing: {title}")
        store.put({**dict.fromkeys(COLUMNS, ""), "title": norm_title(title), "url": page_url(title),
                   "iso3": iso3, "kind": kind, "fetched": now(), "http_status": MISSING, "mapped_by": BY_NONE})
        if health:
            health.ok()
        return None
    parse = data.get("parse")
    if not parse or not parse.get("pageid"):
        net.log(f"  {title}: {data.get('error', {}).get('code', 'no parse')}")
        if health:
            health.failed(title)
        return None
    raw = response.content
    resolved = norm_title(parse["title"])
    _, body = _html_text(str(parse.get("text", "")))
    keep = held or {}
    requested = {norm_title(title)} | set(filter(None, keep.get("requested", "").split(" | ")))
    requested.discard(resolved)
    row = {"title": resolved, "requested": " | ".join(sorted(requested)), "url": page_url(resolved),
           "pageid": str(parse["pageid"]), "revid": str(parse.get("revid", "")),
           "iso3": keep.get("iso3", iso3) or iso3, "codes": keep.get("codes", ""),
           "kind": keep.get("kind", kind) or kind, "fetched": now(), "http_status": "200",
           "sha16": fotw.sha16(raw), "bytes": str(len(raw)), "mapped_by": keep.get("mapped_by", BY_NONE) or BY_NONE}
    store.put(row, raw, f"{resolved}\n{body}")
    if health:
        health.ok()
    if pictures is not None:
        fetch_pictures(net, store, pictures, resolved, health, now=now)
    return row


def _ask(net, url: str, what: str, health: fotw.Health | None):
    """One answer of the API as ``(response, parsed JSON)``, or None where the request failed or was not
    JSON. A bot check and a spent cap are never swallowed."""
    try:
        response = net.get(url)
    except (BotCheck, CapReached):
        raise
    except Exception as exc:                          # noqa: BLE001 - a connection that never came back
        net.log(f"  failed {what}: {type(exc).__name__}: {exc}")
        if health:
            health.failed(what)
        return None
    try:
        data = json.loads(response.content) if response.status_code == 200 else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        net.log(f"  {response.status_code} {what}: no JSON")
        if health:
            health.failed(what)
        return None
    return response, data


def list_url(category: str) -> str:
    title = norm_title(category)
    return API + "?" + urlencode({"action": "query", "titles": title, "list": "categorymembers", "cmtitle": title,
                                  "cmnamespace": "0", "cmlimit": "500", "format": "json", "formatversion": "2"})


def fetch_list(net, store: Store, category: str, iso3: str, refresh: bool = False,
               health: fotw.Health | None = None, now=fotw._now) -> dict | None:
    """A category's row: from the store if held, else its main-namespace members asked of the API in one
    request and stored as served, the member titles as its text. A category with no page and no member is
    recorded ``missing``. Only the first 500 members are asked for: a longer list is over every allowance."""
    held = store.find(category)
    if store.held(category) and not refresh:
        return held if held.get("http_status") == "200" else None
    if getattr(net, "offline", False):
        return None
    url = list_url(category)
    if not net.allowed(url):
        net.log(f"  robots.txt disallows {url} - skipped")
        return None
    got = _ask(net, url, category, health)
    if got is None:
        return None
    response, data = got
    query = data.get("query") or {}
    page = (query.get("pages") or [{}])[0]
    members = [m for m in query.get("categorymembers", []) if m.get("ns") == 0]
    resolved = norm_title(page.get("title") or category)
    asked = norm_title(category)
    if not page.get("pageid") and not members:
        net.log(f"  missing: {category}")
        store.put({**dict.fromkeys(COLUMNS, ""), "title": asked, "url": page_url(asked), "iso3": iso3,
                   "kind": SUBDIVISION_INDEX, "fetched": now(), "http_status": MISSING, "mapped_by": BY_NONE})
        if health:
            health.ok()
        return None
    raw = response.content
    row = {"title": resolved, "requested": asked if asked != resolved else "", "url": page_url(resolved),
           "pageid": str(page.get("pageid") or f"list-{fotw.sha16(resolved.encode('utf-8'))}"), "revid": "",
           "iso3": iso3, "codes": "", "kind": SUBDIVISION_INDEX, "fetched": now(), "http_status": "200",
           "sha16": fotw.sha16(raw), "bytes": str(len(raw)), "mapped_by": BY_NONE}
    store.put(row, raw, "\n".join([resolved, *(norm_title(m.get("title", "")) for m in members)]))
    if health:
        health.ok()
    return row


def _html_text(html: str) -> tuple[str, str]:
    from . import snapshot

    return snapshot.html_text(html.encode("utf-8"), "utf-8")


# ---------------------------------------------------------------------------- pages a person saved

# A page a person opened in their own browser and saved ("Webpage, HTML only"), where the site's bot
# check stops this tool (2026-10-06): the same idea as a government file `downloaded-by-hand`. The
# tool never fetches it; it reads the wiki's own page data out of the saved HTML, so the title, page
# id and revision are the wiki's, never a filename's.
DOWNLOADED_BY_HAND = "downloaded-by-hand"
SAVED_SUFFIXES = (".html", ".htm")
_CONFIG = {key: re.compile(rf'"{key}"\s*:\s*("(?:[^"\\]|\\.)*"|\d+)') for key in
           ("wgPageName", "wgArticleId", "wgRevisionId", "wgNamespaceNumber", "wgServer")}
_HREF = re.compile(rb"""<a\s[^>]*?href\s*=\s*["']([^"']+)["']""", re.I)


class NotAHotwPage(ValueError):
    """A saved file that is not a Heraldry of the World article page: refused, never stored."""


def page_config(raw: bytes) -> dict[str, str]:
    """The MediaWiki page data a saved HTML page carries (`RLCONF`): page name, id, revision."""
    text = raw[:400000].decode("utf-8", errors="replace")
    out = {}
    for key, pattern in _CONFIG.items():
        found = pattern.search(text)
        if found:
            value = found.group(1)
            out[key] = json.loads(value) if value.startswith('"') else value
    return out


def html_links(raw: bytes) -> list[str]:
    """The main-namespace wiki pages a saved page's anchors link, in order, each once."""
    out = []
    for href in _HREF.findall(raw):
        title = title_from_url(urljoin(SITE + "/heraldrywiki/", href.decode("utf-8", errors="replace")))
        if title and title not in out and "redlink=1" not in href.decode("latin-1"):
            out.append(title)
    return out


def import_saved(store: Store, folder: Path, now=fotw._now, log=print) -> dict[str, int]:
    """Store every saved HotW page in ``folder``; refuse anything else, and say why.

    The saved bytes are stored unchanged (their hash is the ``web:<sha16>`` cite) beside the page's
    visible text, the row marked :data:`DOWNLOADED_BY_HAND`. A page already held with the same
    bytes is left; a changed one supersedes the old copy, as a refetch would. Placed nowhere until a
    code join or a reader's link places it (`--remap`)."""
    got = {"stored": 0, "unchanged": 0, "refused": 0}
    for path in sorted(p for p in Path(folder).iterdir() if p.suffix.lower() in SAVED_SUFFIXES):
        raw = path.read_bytes()
        try:
            if any(marker in raw[:20000].lower() for marker in CHALLENGE):
                raise NotAHotwPage("the bot check's page, not the article - open it again and save once it shows")
            conf = page_config(raw)
            server = str(conf.get("wgServer", ""))
            if not any(host in server for host in WIKI_HOSTS):
                raise NotAHotwPage(f"not a Heraldry of the World page (wgServer {server or 'missing'})")
            if str(conf.get("wgNamespaceNumber", "")) != "0":
                raise NotAHotwPage("not an article (a file, category or special page)")
            if not conf.get("wgArticleId") or str(conf["wgArticleId"]) == "0" or not conf.get("wgPageName"):
                raise NotAHotwPage("the page data names no article (a missing page?)")
        except NotAHotwPage as exc:
            log(f"  refused {path.name}: {exc}")
            got["refused"] += 1
            continue
        title = norm_title(str(conf["wgPageName"]).replace("_", " "))
        sha = fotw.sha16(raw)
        held = store.find(title)
        if held and held.get("sha16") == sha:
            got["unchanged"] += 1
            continue
        keep = held or {}
        _, body = snapshot_text(raw)
        row = {"title": title, "requested": keep.get("requested", ""), "url": page_url(title),
               "pageid": str(conf["wgArticleId"]), "revid": str(conf.get("wgRevisionId", "")),
               "iso3": keep.get("iso3", ""), "codes": keep.get("codes", ""), "kind": keep.get("kind", UNPLACED) or UNPLACED,
               "fetched": f"{DOWNLOADED_BY_HAND} {now()}", "http_status": "200", "sha16": sha,
               "bytes": str(len(raw)), "mapped_by": keep.get("mapped_by", BY_NONE) or BY_NONE}
        store.put(row, raw, f"{title}\n{body}", save=False)
        log(f"  stored {path.name}: web:{sha}  {title} (page {row['pageid']}, revid {row['revid']})")
        got["stored"] += 1
    store.save()
    return got


def snapshot_text(raw: bytes) -> tuple[str, str]:
    from . import snapshot

    return snapshot.html_text(raw)


# ---------------------------------------------------------------------------- the reading join

def live_codes(notes_path: Path | None = None) -> set[str]:
    """Every code of the deck, both levels."""
    from . import notedata

    _, rows = notedata.read_table(datasets.resolve(notes_path or "assets/notes/regions.tsv"))
    return {r[0].strip() for r in rows if r and r[0].strip()}


def check_links(rows: list[dict], store: Store, live: set[str]) -> list[str]:
    """FOTW's checks (:func:`src.fotw.check_links`), at both levels, and the evidence verbatim on the
    stored page: a level-1 code joins a subdivision or unplaced page of its own country, a level-0
    code a country or unplaced page."""
    from . import notedata

    old: dict[str, set[str]] = {}
    for r in fotw.read_rows(store.root / SUPERSEDED):
        old.setdefault(r.get("title", ""), set()).add(r.get("sha16", ""))
    problems, seen_code, seen_page = [], {}, {}
    for r in rows:
        at = f"line {r.get('line', '?')} {r['code']} {r['page']}"
        page = store.find(r["page"])
        country = r["code"] in live and not ("." in r["code"] or "-" in r["code"])
        if r["code"] not in live:
            problems.append(f"{at}: not a live code of the deck (a dead or mistyped code)")
        if not page or page.get("http_status") != "200":
            problems.append(f"{at}: not a stored HotW page (unknown, or the wiki has none)")
        else:
            wanted = (COUNTRY, UNPLACED) if country else (SUBDIVISION, UNPLACED)
            if page.get("kind") not in wanted:
                problems.append(f"{at}: a {page.get('kind')} page, not a {' or '.join(wanted)} page")
            elif r["code"] in live and page["iso3"] and page["iso3"] != notedata.country_of(r["code"]):
                problems.append(f"{at}: the page is {page['iso3']}'s, the code {notedata.country_of(r['code'])}'s")
            elif r["evidence"] and not fotw.quote_on_page(r["evidence"], store.text(r["page"]), page["title"]):
                problems.append(f"{at}: the evidence is not verbatim on the stored page")
        if r["confidence"] not in fotw.CONFIDENCES:
            problems.append(f"{at}: confidence {r['confidence']!r} is not one of {', '.join(fotw.CONFIDENCES)}")
        if not r["evidence"]:
            problems.append(f"{at}: no evidence")
        sha = r["cite"].removeprefix("web:")
        if not r["cite"].startswith("web:") or not re.fullmatch(r"[0-9a-f]{16}", sha):
            problems.append(f"{at}: cite {r['cite']!r} is not web:<sha16>")
        elif page and sha != page.get("sha16") and sha not in old.get(page["title"], ()):
            problems.append(f"{at}: cite {r['cite']} is neither the page's bytes nor a superseded copy of them")
        title = page["title"] if page else norm_title(r["page"])
        if r["code"] in seen_code:
            problems.append(f"{at}: the code has a row already (line {seen_code[r['code']]})")
        if title in seen_page:
            problems.append(f"{at}: the page has a row already (line {seen_page[title]})")
        seen_code.setdefault(r["code"], r.get("line"))
        seen_page.setdefault(title, r.get("line"))
    return problems


def load_links(path: Path | None, store: Store, live: set[str]) -> list[dict]:
    """`hotw_links.tsv`, refused loudly - every problem listed - if any row is wrong."""
    rows = fotw.read_links(Path(path or LINKS))
    problems = check_links(rows, store, live)
    if problems:
        raise ValueError(f"{Path(path or LINKS)}: {len(problems)} problem(s):\n  " + "\n  ".join(problems))
    return rows


def reading_by_title(rows: list[dict], store: Store) -> dict[str, set[str]]:
    """``title -> {code}`` from the usable rows (``high``, ``medium``), on the stored page's title."""
    out: dict[str, set[str]] = {}
    for r in rows:
        page = store.find(r["page"])
        if r["confidence"] in fotw.USABLE and page and not fotw.not_current(page["title"]):
            out.setdefault(page["title"], set()).add(r["code"])
    return out


# ---------------------------------------------------------------------------- the plan

def is_index_title(title: str) -> bool:
    return bool(INDEX_TITLE.search(title)) and not NOT_INDEX_TITLE.search(title)


def unit_links(links: list[str], skip: set[str]) -> list[str]:
    """The linked titles that may be a first-level unit's page: no index, national or history page,
    no country page, nothing in `skip`."""
    return [t for t in links if t not in skip and not is_index_title(t) and not NOT_A_UNIT_TITLE.search(t)]


# The lists a page's own wikitext offers ---------------------------------------------------------

INLINE, CATEGORY_LIST, PAGE_LIST = "inline", "category", "page"
_HEADING = re.compile(r"^(={2,})\s*(.*?)\s*\1\s*$")
_BOLD_LABEL = re.compile(r"^[\s*#:;|!]*'''([^'\[\]]+?)'''\s*:?\s*$")
_WIKILINK = re.compile(r"\[\[([^\[\]|]+)(?:\|([^\[\]]*))?\]\]")
_SLICE = re.compile(r"[ _][A-Za-z]$")           # `..._Municipalities_A`: one letter of an alphabetical list
_DIVISION_HEADING = re.compile(r"^administrative\s+divisions?$", re.I)


@dataclass
class ListSource:
    """One list a page's own text offers: ``label`` the words it is offered under, ``target`` the category
    or page that holds it ("" where the page sets the links out itself), ``titles`` those links."""
    label: str
    kind: str
    target: str = ""
    titles: list[str] = field(default_factory=list)


def page_lists(wikitext: str) -> list[ListSource]:
    """Every list a page's **own** wikitext offers, in order. A link a template adds is not in the
    wikitext, so the site's navigation is never read.

    - a category linked by name, ``[[:Category:X|label]]`` (not a membership, ``[[Category:X]]``), unless
      it is one letter of an alphabetical list;
    - a linked page whose title is an index (:func:`is_index_title`);
    - the plain page links set out under one heading or one bold label line, as one list labelled by it.
      The heading ``Administrative division`` every country page carries labels nothing: what stands
      under it is prose.

    Whether a list is one of the deck's levels is not decided here (:func:`list_tier`)."""
    out: list[ListSource] = []
    groups: dict[tuple[str, str], ListSource] = {}
    heading = label = ""
    for line in (wikitext or "").splitlines():
        found = _HEADING.match(line.strip())
        if found:
            heading, label = re.sub(r"'{2,}|[\[\]]", "", found.group(2)).strip(), ""
            continue
        found = _BOLD_LABEL.match(line)
        if found:
            label = found.group(1).strip()
            continue
        for link in _WIKILINK.finditer(line):
            target, shown = link.group(1).strip(), (link.group(2) or "").strip()
            explicit = target.startswith(":")
            space, _, name = target.lstrip(":").partition(":")
            if name and space.strip().lower() in NAMESPACES:
                if explicit and space.strip().lower() == "category":
                    name = " ".join(name.replace("_", " ").split())
                    if not _SLICE.search(name) and len(shown) != 1:
                        out.append(ListSource(f"{name} {shown}".strip(), CATEGORY_LIST, CATEGORY + name))
                continue
            title = norm_title(target.lstrip(":").split("#")[0])
            if not title:
                continue
            if is_index_title(title):
                out.append(ListSource(f"{title} {shown}".strip(), PAGE_LIST, title))
                continue
            under = label or ("" if _DIVISION_HEADING.match(heading) else heading)
            if under:
                group = groups.get((heading, label))
                if group is None:
                    group = groups[(heading, label)] = ListSource(under, INLINE)
                    out.append(group)
                if title not in group.titles:
                    group.titles.append(title)
    return out


def own_links(wikitext: str) -> list[str]:
    """The main-namespace pages a page's own wikitext links, in order, each once."""
    out = []
    for link in _WIKILINK.finditer(wikitext or ""):
        target = link.group(1).strip()
        space, _, name = target.lstrip(":").partition(":")
        title = norm_title(target.split("#")[0])
        if not (name and space.strip().lower() in NAMESPACES) and not target.startswith(":") and title not in out:
            out.append(title)
    return out


# The levels the deck has -------------------------------------------------------------------------

def category_noun(category: str) -> str:
    """The noun of a card's category: ``autonomous community`` -> ``community``, ``city of republican
    significance`` -> ``city``."""
    head = re.split(r"\s+of\s+", " ".join(str(category or "").lower().split()))[0].split()
    return head[-1] if head else ""


def noun_pattern(nouns) -> re.Pattern | None:
    """The nouns, singular or plural, as whole words."""
    forms = [re.escape(n[:-1]) + "(?:y|ies)" if n.endswith("y") else re.escape(n) + "(?:e?s)?"
             for n in sorted(filter(None, nouns))]
    return re.compile(r"\b(?:" + "|".join(forms) + r")\b", re.I) if forms else None


def load_tiers(regions: fotw.Regions, notes_path: Path | None = None) -> dict[str, list[tuple[frozenset, int]]]:
    """``ISO3 -> [(nouns, cards)]`` for each level the deck has in that country, the first level first: the
    nouns of its cards' categories (``county``, ``department``) and how many cards the level has. A country
    with no second-level card has one entry, a country with no unit none."""
    from . import notedata

    header, rows = notedata.read_table(datasets.resolve(notes_path or "assets/notes/regions.tsv"))
    col = header.index("category") if "category" in header else None
    category = {r[0].strip(): (r[col] if col is not None and col < len(r) else "") for r in rows if r and r[0].strip()}
    out: dict[str, list[tuple[frozenset, int]]] = {}
    for iso3, codes in regions.by_country.items():
        for level in ([c for c in codes if c not in regions.second], [c for c in codes if c in regions.second]):
            if level:
                nouns = frozenset(filter(None, (category_noun(category.get(c, "")) for c in level)))
                out.setdefault(iso3, []).append((nouns, len(level)))
    return out


def list_allowance(cards: int) -> int:
    """How many pages a list may name and still be taken whole as one level's list: the level's cards and
    half as many again, five at least - room for a unit the wiki splits or keeps after a reform, none for
    a lower tier listed under the same word."""
    return cards + max(5, cards // 2)


def fold(text: str) -> str:
    """The text without its diacritics (``Préfectures`` -> ``Prefectures``), for matching a label's words."""
    return "".join(ch for ch in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(ch))


def list_levels(label: str, tiers: list[tuple[frozenset, int]]) -> list[int]:
    """The deck's levels (1 the first) whose noun the label carries, its diacritics aside; none for a label that
    marks a historical or thematic list (:data:`NOT_LIST`)."""
    label = fold(label)
    if NOT_LIST.search(label):
        return []
    return [n for n, (nouns, cards) in enumerate(tiers, 1)
            if cards and (pattern := noun_pattern(nouns)) and pattern.search(label)]


def list_tier(label: str, tiers: list[tuple[frozenset, int]]) -> list[int]:
    """The card counts of the deck's levels whose noun the label carries (:func:`list_levels`)."""
    return [tiers[n - 1][1] for n in list_levels(label, tiers)]


def plan_subdivisions(iso3: str, country: str, lists: list[tuple[str, str, list[str]]],
                      tiers: list[tuple[frozenset, int]], named: set[str], skip: set[str]) -> list[fotw.Candidate]:
    """The unit pages of a country's lists - ``(found on, label, titles)`` each - plus every title a code
    join names. A list is taken whole where it is no longer than :func:`list_allowance` of a level whose
    noun its label carries; a longer one gives only the pages a code join names, the rest ``over-cap``; a
    list whose label carries no level's noun gives nothing."""
    seen: dict[str, fotw.Candidate] = {}
    for found_on, label, titles in lists:
        levels = list_tier(label, tiers)
        if not levels:
            continue
        titles = unit_links(titles, skip | {country} | {source for source, _, _ in lists})
        fits = any(len(titles) <= list_allowance(cards) for cards in levels)
        for t in titles:
            decision = fotw.FETCH if fits or t in named else fotw.OVER_CAP
            if t not in seen or (decision == fotw.FETCH and seen[t].decision == fotw.OVER_CAP):
                seen[t] = fotw.Candidate(iso3, t, SUBDIVISION, found_on, decision, t in named)
    for t in sorted(named):
        if t not in seen and t != country:
            seen[t] = fotw.Candidate(iso3, t, SUBDIVISION, FOUND_BY_WIKIPEDIA, fotw.FETCH, True)
    return list(seen.values())


def country_titles(countries: list[str], wiki0: dict[str, set[str]], read0: dict[str, set[str]]
                   ) -> tuple[dict[str, str], dict[str, str], list[str]]:
    """``(ISO3 -> title, ISO3 -> how, ISO3 with none)``: a country's page only where a code join names
    exactly one title for it - its own Wikipedia pages', or a reader's level-0 row (read first)."""
    titles, how, missing = {}, {}, []
    for iso3 in countries:
        for by, joined in ((FOUND_BY_READING, read0), (FOUND_BY_WIKIPEDIA, wiki0)):
            got = sorted(t for t, codes in joined.items() if iso3 in codes)
            if len(got) == 1:
                titles[iso3], how[iso3] = got[0], by
                break
        else:
            missing.append(iso3)
    return titles, how, missing


LEVELS = frozenset({1, 2})                # the levels of units a plan reaches below the country


class _HeldOnly:
    """A network that is never asked, for a list a run reads only where it is already held: one at a level
    the run does not fetch (``--level``)."""
    offline = True
    requests = 0

    def __init__(self, log) -> None:
        self.log = log


@dataclass
class Below:
    """What a plan reaches of one country's second level: the nouns and number of its second-level cards, the
    first-level pages read for lists of them (``parents``) and those not yet held (``unread``: their lists are
    known once they are fetched), the second-level lists planned, and the unit pages they give."""
    iso3: str
    country: str
    nouns: frozenset
    cards: int
    parents: list[str] = field(default_factory=list)
    unread: list[str] = field(default_factory=list)
    lists: list[str] = field(default_factory=list)
    pages: list[str] = field(default_factory=list)
    over: list[str] = field(default_factory=list)


def second_level(regions: fotw.Regions, iso3: str) -> tuple[set[str], Counter]:
    """``(the country's second-level cards, how many lie in each first-level card)``, from
    `second_level_units.tsv` as :func:`src.fotw.load_regions` read it."""
    codes = {c for c in regions.by_country.get(iso3, []) if c in regions.second}
    return codes, Counter(regions.second_parent.get(c, "") for c in codes)


def discover(net, store: Store, countries: list[str], regions: fotw.Regions, wiki: dict[str, set[str]],
             reading: dict[str, set[str]], refresh: bool = False, health: fotw.Health | None = None,
             tiers: dict[str, list[tuple[frozenset, int]]] | None = None, pictures: "PictureStore | None" = None,
             levels: frozenset = LEVELS, below: dict[str, Below] | None = None
             ) -> tuple[list[fotw.Candidate], list[str], bool]:
    """Fetch each country's page and the lists of its units; return every planned page, the countries no
    code join gives a page, and whether the run's cap on requests stopped it (the country it stopped in is
    left out of the plan whole, so its earlier rows stand).

    A country with second-level cards is planned one level down as well (:func:`_descend`), and what that
    reaches is recorded in ``below``. A list at a level ``levels`` leaves out is read only where it is held."""
    from . import notedata

    tiers = load_tiers(regions) if tiers is None else tiers
    wiki0, wiki1 = split_levels(wiki)
    read0, read1 = split_levels(reading)
    titles, how, missing = country_titles(countries, wiki0, read0)
    named: dict[str, set[str]] = {}
    named_codes: dict[str, dict[str, set[str]]] = {}
    for joined in (wiki1, read1):
        for t, codes in joined.items():
            for c in codes:
                named.setdefault(notedata.country_of(c), set()).add(t)
                named_codes.setdefault(notedata.country_of(c), {}).setdefault(t, set()).add(c)
    all_country_titles = set(titles.values()) | set(wiki0) | set(read0)
    plan: list[fotw.Candidate] = []
    for n, (iso3, title) in enumerate(sorted(titles.items()), 1):
        net.log(f"[plan {n}/{len(titles)}] {iso3} {title}")
        try:
            plan.extend(_discover_country(net, store, iso3, title, how[iso3], tiers.get(iso3, []),
                                          named.get(iso3, set()), all_country_titles, refresh, health, pictures,
                                          levels, named_codes.get(iso3, {}), second_level(regions, iso3), below))
        except CapReached:
            return plan, missing, True
    return plan, missing, False


def _discover_country(net, store: Store, iso3: str, title: str, how: str, tiers, named: set[str],
                      skip: set[str], refresh: bool, health, pictures=None, levels: frozenset = LEVELS,
                      named_codes: dict[str, set[str]] | None = None, second=None,
                      below: dict[str, Below] | None = None) -> list[fotw.Candidate]:
    plan = [fotw.Candidate(iso3, title, COUNTRY, how)]
    row = fetch_title(net, store, title, iso3, COUNTRY, refresh, health, pictures=pictures)
    if row is None:
        return plan
    country = row["title"]
    text = store.wikitext(country)
    lists: list[tuple[str, str, list[str]]] = []
    targets: list[tuple[str, list[int]]] = []                  # each list asked for, and its levels
    if not is_country_page(text):
        net.log(f"  {country} is not a country's own page (a national-arms page, or one with no division "
                f"heading): no list is read from it; the country's own page needs a join of its own")
        text = ""
    for source in page_lists(text):
        found = list_levels(source.label, tiers)
        if not found:
            continue
        if source.kind == INLINE:
            lists.append((country, source.label, source.titles))
            continue
        plan.append(fotw.Candidate(iso3, source.target, SUBDIVISION_INDEX, country))
        targets.append((source.target, found))
        got, members = _read_list(net if levels & set(found) else _HeldOnly(net.log), store, source, iso3,
                                  refresh, health, pictures)
        if got is not None:
            lists.append((got["title"], source.label, members))
    plan += plan_subdivisions(iso3, country, lists, tiers, named, skip)
    if len(tiers) > 1 and second is not None:
        info = Below(iso3, country, *tiers[1])
        info.lists = [t for t, found in targets if 2 in found and 1 not in found]
        plan = _descend(net, store, iso3, country, plan, lists, tiers, skip, refresh, health, pictures, levels,
                        named_codes or {}, second, info)
        if below is not None:
            below[iso3] = info
    return plan


def _read_list(net, store: Store, source: ListSource, iso3: str, refresh: bool, health, pictures):
    """``(the list's row, its member titles)``: a category's members, or the pages a list page's own text links.
    A network that is never asked reads a held list as it is, whatever ``refresh`` says."""
    refresh = refresh and not getattr(net, "offline", False)
    if source.kind == CATEGORY_LIST:
        got = fetch_list(net, store, source.target, iso3, refresh, health)
        return got, (store.links(got["title"]) if got else [])
    got = fetch_title(net, store, source.target, iso3, SUBDIVISION_INDEX, refresh, health, pictures=pictures)
    return got, (own_links(store.wikitext(got["title"])) if got else [])


def _descend(net, store: Store, iso3: str, country: str, plan: list[fotw.Candidate], lists, tiers, skip: set[str],
             refresh: bool, health, pictures, levels: frozenset, named_codes: dict[str, set[str]], second,
             info: Below) -> list[fotw.Candidate]:
    """The plan one level down: the second-level lists each first-level page's **own** text offers, read as a
    country page's are, and the unit pages they give.

    The first-level pages are the plan's own: the pages it fetches from a list whose label carries the first
    level's noun, and the pages a code join names for a first-level card. Only a held page is read (one not
    yet held is ``unread``: its lists are known once it is fetched). A list counts only where its label carries
    the noun of the country's second-level cards, and is judged by the cards that lie in that first-level card
    where a code join says which card the page is, by all the country's second-level cards where none does; a
    page of a first-level card that holds no second-level card is not read. A membership category
    (``[[Category:Abruzzo]]``), a template's links and anything else the page's own text does not offer as a
    list are never read, so no page is found by its name and none by the site's navigation."""
    codes2, per_parent = second
    nouns2, cards2 = tiers[1]
    by_level: dict[int, set[str]] = {1: set(), 2: set()}
    for _, label, titles in lists:
        found = list_levels(label, tiers)
        for t in titles:
            if 1 in found:
                by_level[1].add(t)
            elif 2 in found:
                by_level[2].add(t)
    subdivisions = [c for c in plan if c.kind == SUBDIVISION]
    parents = [c.page for c in subdivisions if c.decision == fotw.FETCH and
               (c.page in by_level[1] or named_codes.get(c.page, set()) - codes2)]
    level2 = {c.page for c in subdivisions if c.page not in parents and
              (c.page in by_level[2] or named_codes.get(c.page, set()) & codes2)}
    at = {c.page: n for n, c in enumerate(plan)}
    first = set(parents)
    for parent in parents:
        row = store.find(parent)
        joined = (named_codes.get(parent, set()) | set((row or {}).get("codes", "").split())) - codes2
        joined = {c for c in joined if "-" in c or "." in c}
        cards = sum(per_parent.get(c, 0) for c in joined) if joined else cards2
        if not cards:
            continue                                   # a first-level card with no second-level card in it
        if not store.held(parent) or not row or row.get("http_status") != "200":
            info.unread.append(parent)
            continue
        page = row["title"]
        tier = [(nouns2, cards)]
        found_lists: list[tuple[str, str, list[str]]] = []
        for source in page_lists(store.wikitext(page)):
            if not list_tier(source.label, tier):
                continue
            if source.kind == INLINE:
                found_lists.append((page, source.label, source.titles))
                continue
            if source.target not in at:
                at[source.target] = len(plan)
                plan.append(fotw.Candidate(iso3, source.target, SUBDIVISION_INDEX, page))
            if source.target not in info.lists:
                info.lists.append(source.target)
            got, members = _read_list(net if 2 in levels else _HeldOnly(net.log), store, source, iso3,
                                      refresh, health, pictures)
            if got is not None:
                found_lists.append((got["title"], source.label, members))
        info.parents.append(page)
        for c in plan_subdivisions(iso3, page, found_lists, tier, set(), skip | first | {country}):
            level2.add(c.page)
            if c.page not in at:
                at[c.page] = len(plan)
                plan.append(c)
            elif plan[at[c.page]].decision == fotw.OVER_CAP and c.decision == fotw.FETCH:
                plan[at[c.page]] = c
    for c in plan:
        if c.kind == SUBDIVISION and c.page in level2:
            (info.pages if c.decision == fotw.FETCH else info.over).append(c.page)
    return plan


def waiting(store: Store, titles: dict[str, str], plan_rows: list[dict]) -> dict[str, int]:
    """How many planned pages are not yet held: the country pages a join names, and the list and unit
    pages `plan.tsv` holds to fetch."""
    country = {norm_title(t) for t in titles.values() if not store.held(t)}
    pages = {norm_title(r["page"]) for r in plan_rows
             if r.get("decision") == fotw.FETCH and r.get("kind") != COUNTRY and not store.held(r["page"])}
    return {"country": len(country), "pages": len(pages - country)}


# ---------------------------------------------------------------------------- remapping

def alpha2(iso3: str) -> str:
    import pycountry

    c = pycountry.countries.get(alpha_3=iso3)
    return c.alpha_2.lower() if c else fotw.NON_ISO_COUNTRY_PAGES.get(iso3, "")


def under_stored_titles(store: Store, wiki: dict[str, set[str]]) -> dict[str, set[str]]:
    """`wiki` with each cited title the wiki served under another one keyed by the stored title too.

    A Wikipedia page cites the address it was given (``Swaziland``, ``Noord Holland``); the wiki answers
    with the page it redirects or normalises that to (``ESwatini``, ``Noord-Holland``), and the store keeps
    both, the asked title in `requested`. The join runs code -> its own Wikipedia page -> the cited address
    -> the page served for it, so it holds for the stored title; no title is compared with a name of ours."""
    out = {t: set(codes) for t, codes in wiki.items()}
    for row in store.rows.values():
        for asked in filter(None, (norm_title(t) for t in row.get("requested", "").split(" | "))):
            if asked != row["title"] and asked in wiki:
                out.setdefault(row["title"], set()).update(wiki[asked])
    return out


def remap(store: Store, regions: fotw.Regions, wiki: dict[str, set[str]], reading: dict[str, set[str]],
          countries: list[str] | None = None) -> dict:
    """Re-derive every row's codes offline; write `unmapped.tsv` and `conflicts.tsv`, **each for every
    country of the deck whatever countries the run named** (`countries` is taken and not used: a table
    written for some countries only would lose the others' rows).

    A page a level-0 join names is that country's page (moved to its folder; its cite unchanged), and
    a page two level-0 joins give to two countries is a conflict. Every other page takes the kind and
    country the plan files it under - an unplaced page a level-1 join names goes to that code's
    country - and its codes come from :func:`src.fotw._joined`, never from its title. **A page filed as a
    country's list or unit that neither the plan nor a code join names any longer is unplaced again**: a
    plan that no longer reaches a page does not leave it filed as a unit. Its bytes and cite are unchanged.
    """
    from . import notedata

    wiki = under_stored_titles(store, wiki)
    wiki0, wiki1 = split_levels(wiki)
    read0, read1 = split_levels(reading)
    plan_rows = fotw.read_rows(store.root / PLAN)
    planned = {norm_title(r["page"]): r for r in plan_rows}
    conflicts = []
    rows = [r for r in store.rows.values() if r.get("http_status") == "200"]
    for row in rows:
        named0 = set(wiki0.get(row["title"], set())) | set(read0.get(row["title"], set()))
        if len(named0) > 1:
            conflicts.append({"page": row["title"], "iso3": row["iso3"], "wikipedia_link": " ".join(sorted(wiki0.get(row["title"], ()))),
                              "iso_crosswalk": "", "reading": " ".join(sorted(read0.get(row["title"], ()))),
                              "why": "two countries' joins name the page"})
            row["codes"], row["mapped_by"] = "", CONFLICT
            continue
        if named0:
            iso3 = next(iter(named0))
            store.refile(row, iso3, COUNTRY)
            row["codes"] = iso3
            row["mapped_by"] = BY_READING if iso3 in read0.get(row["title"], ()) and iso3 not in wiki0.get(row["title"], ()) \
                else BY_WIKIPEDIA
            continue
        plan = planned.get(row["title"]) or next((planned[t] for t in row.get("requested", "").split(" | ") if t in planned), None)
        if plan and plan["kind"] in (SUBDIVISION_INDEX, SUBDIVISION):
            store.refile(row, plan["iso3"], plan["kind"])
        elif row["kind"] in KINDS:
            named1 = set(wiki1.get(row["title"], set())) | set(read1.get(row["title"], set()))
            owners = {notedata.country_of(c) for c in named1}
            if len(owners) == 1:
                store.refile(row, owners.pop(), SUBDIVISION)
            else:
                store.refile(row, "", UNPLACED)
    joined_to: dict[str, set[str]] = {}
    mappable = [r for r in rows if r["kind"] == SUBDIVISION]
    for row in mappable:                               # pass 1: the code joins alone
        codes, how, _ = fotw._joined(row["title"], row["iso3"], store.text(row["title"]), {}, regions,
                                     alpha2(row["iso3"]), wiki1)
        if how in CODE_JOINS:
            for c in codes.split():
                joined_to.setdefault(c, set()).add(row["title"])
    for row in mappable:                               # pass 2: the reading, where no code join answers
        text = store.text(row["title"])
        if fotw.not_current(row["title"]):
            row["codes"], row["mapped_by"] = "", fotw.NOT_CURRENT
            continue
        codes, how, answers = fotw._joined(row["title"], row["iso3"], text, {}, regions, alpha2(row["iso3"]),
                                           wiki1, read1, set(joined_to))
        row["codes"], row["mapped_by"] = codes, how
        if how == CONFLICT:
            conflicts.append({"page": row["title"], "iso3": row["iso3"],
                              "wikipedia_link": " ".join(answers.get(BY_WIKIPEDIA, [])),
                              "iso_crosswalk": " ".join(sorted(fotw.iso_codes_in_text(text, alpha2(row["iso3"])))),
                              "reading": " ".join(answers.get(BY_READING, [])),
                              "why": "the joins disagree, or the reading's region has a code join elsewhere"})
    for row in rows:
        if row["kind"] in (SUBDIVISION_INDEX, UNPLACED):
            row["codes"], row["mapped_by"] = "", BY_NONE
    store.save()
    mapped = {c for r in rows if r["kind"] == SUBDIVISION for c in r["codes"].split()}
    pages = Counter(r["iso3"] for r in rows if r["kind"] == SUBDIVISION)
    wanted = sorted(regions.by_country)
    unmapped = [{"iso3": iso3, "code": code, "name": regions.names.get(code, ""),
                 "hotw_pages_for_country": str(pages.get(iso3, 0))}
                for iso3 in wanted for code in sorted(regions.by_country.get(iso3, [])) if code not in mapped]
    fotw.write_rows(store.root / UNMAPPED, UNMAPPED_COLUMNS, unmapped)
    fotw.write_rows(store.root / CONFLICTS, CONFLICT_COLUMNS, conflicts)
    by: dict[str, set[str]] = {}
    for r in rows:
        if r["kind"] == SUBDIVISION and r["codes"]:
            by.setdefault(r["mapped_by"], set()).update(r["codes"].split())
    return {"mapped_regions": len(mapped), "unmapped_regions": len(unmapped), "conflicts": len(conflicts),
            "countries_with_a_page": len({r["iso3"] for r in rows if r["kind"] == COUNTRY}),
            "regions_by": {k: len(v) for k, v in sorted(by.items())}}


def summarise(store: Store) -> str:
    rows = [r for r in store.rows.values() if r.get("http_status") == "200"]
    kinds = Counter(r["kind"] for r in rows)
    size = sum(int(r["bytes"] or 0) for r in rows)
    mapped = {c for r in rows if r["kind"] == SUBDIVISION for c in r["codes"].split()}
    return (f"{len(rows)} pages stored over {len({r['iso3'] for r in rows if r['iso3']})} countries "
            f"({', '.join(f'{kinds[k]} {k}' for k in KINDS)}); "
            f"{sum(1 for r in store.rows.values() if r.get('http_status') == MISSING)} titles missing; "
            f"{len(mapped)} regions joined; {size:,} bytes.")


README_TEXT = """# data/hotw - Heraldry of the World's pages, as text

What: the pages Heraldry of the World (HotW, https://www.heraldry-wiki.com/heraldrywiki/) publishes on
the deck's countries and their units at the levels the deck has, written by `python -m src.hotw` (approved
2026-10-06 by Jens Nordmark (@nordmarj), stored like Flags of the World). Not committed: the text is
HotW's contributors'. **One compiler's evidence, not an authority.**

- `<ISO3>/<pageid>.json` - the `action=parse` API response exactly as served (revid, wikitext,
  rendered HTML, links); `<pageid>.txt` - the title and visible text. `_/` holds unplaced pages.
- `index.tsv` - one row per page: `{columns}`. Cite a page as `web:<sha16>` (the SHA-256 of the
  `.json` bytes); `--apply-reading` checks the quote against the `.txt`.
- `plan.tsv`, `wikipedia_ids.tsv`, `unmapped.tsv`, `conflicts.tsv`, `superseded/`, `fetch.log`.
- A list of a country's units is a category's members as the API served them, filed like a page.

Here is the text: robots.txt and api.php (the pictures a page shows are fetched with it into
`data/look_only/hotw/`, which no build reads, a file once, to look at only). robots.txt obeyed with no override; a bot
check stops the run, never worked around; the project's User-Agent; at least {delay} s between
requests, or the run's `--pause`; `--max-requests` caps a run. Resume: rerun the same command.

Last run: {when}. {summary}
"""


def write_readme(root: Path, when: str, summary: str) -> None:
    (Path(root) / README).write_text(README_TEXT.format(columns=", ".join(COLUMNS), delay=f"{fotw.DELAY_SECONDS:g}",
                                                        when=when, summary=summary), encoding="utf-8", newline="\n")


# ---------------------------------------------------------------------------- the command

# ---------------------------------------------------------------------------- pictures, to look at only

_FILE_LINK = re.compile(r"\[\[\s*(?:File|Image)\s*:\s*([^\]|]+?)\s*(\|[^\]]*)?\]\]", re.I)
_IMG_SRC = re.compile(r'<img\b[^>]*?\ssrc="([^"]+)"', re.I)
_IMAGE_SRC_PATH = re.compile(r"^(/heraldrywiki/images/)(?:thumb/)?([0-9a-f]/[0-9a-f]{2}/[^/]+)", re.I)
_UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def file_key(name: str) -> str:
    """A file's name as the wiki stores it: underscores for spaces, the first letter upper."""
    name = "_".join(str(name or "").replace("_", " ").split())
    return name[:1].upper() + name[1:]


_PAGENAME = "{{PAGENAME}}"
_OPTION = re.compile(r"(?:x?\d+(?:x\d+)? ?px|center|centre|left|right|none|thumb|thumbnail|frame|framed|frameless|"
                     r"border|baseline|sub|super|top|text-top|middle|bottom|text-bottom|upright(?:=.*)?|"
                     r"(?:link|class|lang|page)=.*)", re.I | re.S)


def file_links(wikitext: str, title: str = "") -> list[tuple[str, str, bool]]:
    """The file links of a page's own text, in order: the file, the alt text the link gives its picture
    (its ``alt=``, else its caption) and whether the link captions it with the page's own name. With the
    page's title, ``{{PAGENAME}}`` reads as that title, in a file's name too."""
    out = []
    for m in _FILE_LINK.finditer(wikitext or ""):
        name, options = m.group(1), m.group(2) or ""
        own = _PAGENAME.lower() in options.lower()
        if title:
            name, options = name.replace(_PAGENAME, title), options.replace(_PAGENAME, title)
        parts = [p.strip() for p in options.split("|")[1:]]
        alt = next((p[4:].strip() for p in parts if p.lower().startswith("alt=")), "")
        if not alt and parts and not _OPTION.fullmatch(parts[-1]):
            alt = parts[-1]
        out.append((file_key(name), alt, own))
    return out


def arms_files(wikitext: str, title: str = "") -> list[str]:
    """The picture files a page's own text shows as its arms: those it captions with its own name
    (``{{PAGENAME}}``, the wiki's habit for a page's arms), else the first picture of its text. A picture a
    template adds - the navigation, the site's logo - is not in the text and never taken."""
    links = file_links(wikitext, title)
    own = [name for name, _, captioned in links if captioned] or [name for name, _, _ in links[:1]]
    return list(dict.fromkeys(own))


def image_urls(html: str) -> dict[str, str]:
    """``file -> the file's own address``, read off a rendered page's pictures: a thumbnail's address
    names its original, so no further request is needed to find it."""
    out: dict[str, str] = {}
    for src in _IMG_SRC.findall(html or ""):
        found = _IMAGE_SRC_PATH.match(src.replace("&amp;", "&").split("?")[0])
        if found:
            out.setdefault(file_key(unquote(found.group(2).rsplit("/", 1)[1])), SITE + found.group(1) + found.group(2))
    return out


def picture_layers(config: Path = Path("config.toml")) -> list[Path]:
    """Every folder a build reads pictures from: the checked assets and each fallback layer."""
    import tomllib

    with open(config, "rb") as handle:
        cfg = tomllib.load(handle)
    found: list[str] = []

    def walk(node) -> None:
        for key, value in node.items() if isinstance(node, dict) else ():
            if key in ("assets", "assets_fallback"):
                found.extend([value] if isinstance(value, str) else list(value))
            else:
                walk(value)

    walk(cfg)
    return [Path(datasets.resolve(p)).resolve() for p in found]


def outside_layers(root: Path, layers: list[Path]) -> bool:
    root = Path(root).resolve()
    return not any(root == layer or layer in root.parents or root in layer.parents for layer in layers)


def read_cards(path: Path) -> list[dict]:
    """The cards to look at: a table with ``code`` and ``page`` (the stored page that is the card's unit's)."""
    rows = fotw.read_rows(path)
    if rows and not {"code", "page"} <= {k.lstrip("﻿") for k in rows[0]}:
        raise ValueError(f"{path}: needs the columns code and page")
    rows = [{k.lstrip("﻿"): v for k, v in r.items()} for r in rows]
    return [r for r in rows if r.get("code") and r.get("page")]


def read_terms(root: Path) -> list[dict]:
    """`terms.tsv`'s rows; a table a person saved with a byte-order mark reads the same."""
    return [{k.lstrip("﻿"): v for k, v in r.items()} for r in fotw.read_rows(Path(root) / TERMS)]


def terms_problem(root: Path) -> str:
    """Why no picture may be asked for yet, or "": the terms must be on record, and a person's word with them."""
    terms = read_terms(root)
    if not terms:
        return f"{Path(root) / TERMS} is missing: the wiki's terms are stored first (--terms)"
    if not any(r.get(PERMISSION, "").strip() for r in terms):
        return (f"{Path(root) / TERMS} records no permission: the wiki's terms ({terms[0].get('title')}) ask for the "
                f"webmaster's, and its `{PERMISSION}` cell holds a person's record of that permission or of the "
                f"owner's ruling to go on without it - no run writes it")
    return ""


_IMG = re.compile(r"<img\b[^>]*>", re.I)
_ATTR = re.compile(r'([a-zA-Z-]+)="([^"]*)"')
_AROUND = re.compile(r"[ \t]*([:|=\n])[ \t]*")           # the blanks wikitext allows round a file's name
_SPACES = re.compile(r"[ \t_]+")


def page_pictures(wikitext: str, html: str, title: str = "") -> list[dict]:
    """The pictures a page shows that are its own: each rendered picture whose file the page's own wikitext
    names, once, the arms first (:func:`arms_files`). The wiki serves some files under another name than the
    link's (a file redirect): such a picture is told by its alt text, which is the text the page's own link
    gives it (:func:`file_links`). A picture a template adds - the navigation, the logo, a country's arms
    and flag, the sister-site buttons - is neither named nor captioned in the wikitext and never taken.
    ``url`` is the file's own address, read off the picture's (a thumbnail's names its original); ``width``
    and ``height`` are the file's, as the page states them."""
    links = file_links(wikitext, title)
    arms = set(arms_files(wikitext, title))
    arms_alts = {alt for name, alt, _ in links if alt and name in arms}
    captioned = {alt for _, alt, _ in links if alt}
    wikitext = (wikitext or "").replace(_PAGENAME, title) if title else (wikitext or "")
    named = _SPACES.sub("_", _AROUND.sub(lambda m: m.group(1), wikitext)).lower()
    out: dict[str, dict] = {}
    for tag in _IMG.findall(html or ""):
        attrs = dict(_ATTR.findall(tag))
        found = _IMAGE_SRC_PATH.match(attrs.get("src", "").replace("&amp;", "&").split("?")[0])
        if not found:
            continue
        name = file_key(unquote(found.group(2).rsplit("/", 1)[1]))
        alt = unescape(attrs.get("alt", ""))
        by_name = bool(re.search(r"(?<!\w)" + re.escape(name.lower()), named))
        if name not in out and (by_name or alt in captioned):
            out[name] = {"file": name, "url": SITE + found.group(1) + found.group(2),
                         "arms": name in arms if by_name else alt in arms_alts,
                         "width": attrs.get("data-file-width", ""), "height": attrs.get("data-file-height", "")}
    return sorted(out.values(), key=lambda p: not p["arms"])


@dataclass
class PictureStore:
    """The pictures kept to look at: a file once, by its name, and which pages show it."""
    root: Path = LOOK_ROOT
    rows: dict[str, dict] = field(default_factory=dict)            # file -> its row of `files.tsv`
    shown: dict[str, list[dict]] = field(default_factory=dict)     # page -> its rows of `shown.tsv`

    @classmethod
    def open(cls, root: Path = LOOK_ROOT) -> "PictureStore":
        root = Path(root)
        shown: dict[str, list[dict]] = {}
        for r in fotw.read_rows(root / SHOWN):
            shown.setdefault(r["page"], []).append({c: r.get(c, "") for c in SHOWN_COLUMNS})
        return cls(root, {r["file"]: {c: r.get(c, "") for c in PICTURE_COLUMNS} for r in fotw.read_rows(root / PICTURES)},
                   shown)

    def held(self, name: str) -> bool:
        row = self.rows.get(name)
        return bool(row) and row.get("http_status") == "200" and (self.root / row["saved_as"]).exists()

    def settled(self, name: str) -> bool:
        """Held, or recorded as a file the wiki does not serve: either way not asked for again."""
        return self.held(name) or self.rows.get(name, {}).get("http_status") in GONE

    def show(self, page: str, pictures: list[dict]) -> None:
        self.shown[page] = [{"page": page, "file": p["file"], "arms": "arms" if p["arms"] else ""} for p in pictures]

    def save(self) -> None:
        fotw.write_rows(self.root / PICTURES, PICTURE_COLUMNS, [self.rows[k] for k in sorted(self.rows)])
        fotw.write_rows(self.root / SHOWN, SHOWN_COLUMNS, [r for page in sorted(self.shown) for r in self.shown[page]])


def open_pictures(root: Path, log=print) -> PictureStore | None:
    """The picture store a run may fill, or None (said once) where the terms record does not allow a picture
    yet. A root inside a folder a build reads pictures from is refused outright."""
    if not outside_layers(root, picture_layers()):
        raise PermissionError(f"{root} lies in a folder a build reads pictures from - refused")
    problem = terms_problem(root)
    if problem:
        log(f"no picture is fetched: {problem}")
        return None
    return PictureStore.open(root)


def picture_pages(store: Store, countries: list[str] | None = None) -> list[str]:
    """The stored pages whose pictures a backfill takes, in the index's order: every page held as the API
    served it, or those filed under the named countries."""
    order = {k: n for n, k in enumerate(KINDS)}
    rows = sorted(store.rows.values(), key=lambda r: (r["iso3"], order.get(r["kind"], 9), r["title"]))
    return [r["title"] for r in rows if r.get("http_status") == "200" and not r["title"].startswith(CATEGORY)
            and (not countries or r["iso3"] in countries)]


def fetch_picture(net, pictures: PictureStore, picture: dict, health: fotw.Health | None = None,
                  refresh: bool = False, now=fotw._now) -> str:
    """Fetch one picture file unless it is settled; say what came of it: ``held``, ``gone``, ``stored``,
    ``refused-address`` (not a picture file's address: never asked) or ``failed`` (left for a later run).
    A robots refusal, a bot check and a spent cap are never swallowed."""
    import hashlib

    name, url = picture["file"], picture["url"]
    if not refresh and pictures.settled(name):
        return "held" if pictures.held(name) else "gone"
    try:
        response = net.get_image(url)
    except ValueError as exc:
        net.log(f"  {exc}")
        return "refused-address"
    except (BotCheck, CapReached, PermissionError):
        raise
    except Exception as exc:                          # noqa: BLE001 - a connection that never came back
        net.log(f"  failed {name}: {type(exc).__name__}: {exc}")
        if health:
            health.failed(name)
        return "failed"
    kind = str((getattr(response, "headers", None) or {}).get("Content-Type", "")).lower()
    status = str(response.status_code)
    row = {**dict.fromkeys(PICTURE_COLUMNS, ""), "file": name, "url": url, "width": str(picture.get("width", "")),
           "height": str(picture.get("height", "")), "fetched": now()}
    if status == "200" and kind.startswith("image/"):
        saved = "/".join([FILES_DIR, *(_UNSAFE.sub("_", part) for part in unquote(urlparse(url).path).split("/")[-3:])])
        (pictures.root / saved).parent.mkdir(parents=True, exist_ok=True)
        (pictures.root / saved).write_bytes(response.content)
        row.update(saved_as=saved, sha256=hashlib.sha256(response.content).hexdigest(),
                   bytes=str(len(response.content)), http_status="200")
        outcome = "stored"
    elif status in ("404", "410") or status == "200":
        row["http_status"] = status if status != "200" else NOT_IMAGE
        net.log(f"  {name}: {url} answered {row['http_status']} ({kind or 'no type'}) - recorded, not asked again")
        outcome = "gone"
    elif status in ("401", "403"):
        raise PermissionError(f"{url} answered {status}: the wiki refuses the picture - stopping")
    else:
        net.log(f"  {name}: {url} answered {status} - left for a later run")
        if health:
            health.failed(name)
        return "failed"
    pictures.rows[name] = row
    pictures.save()
    if health:
        health.ok()
    return outcome


def fetch_pictures(net, store: Store, pictures: PictureStore, title: str, health: fotw.Health | None = None,
                   refresh: bool = False, arms: bool | None = None, now=fotw._now) -> Counter:
    """Fetch the pictures a stored page shows (only its arms, or only the others, where `arms` says so),
    and record which files the page shows."""
    row = store.find(title)
    got: Counter = Counter()
    if not row or row.get("http_status") != "200":
        return got
    own = page_pictures(store.wikitext(row["title"]), store.html(row["title"]), row["title"])
    if [(r["file"], r["arms"]) for r in pictures.shown.get(row["title"], [])] != \
            [(p["file"], "arms" if p["arms"] else "") for p in own]:
        pictures.show(row["title"], own)
        pictures.save()
    for picture in own:
        if arms is None or picture["arms"] == arms:
            got[fetch_picture(net, pictures, picture, health, refresh, now)] += 1
    return got


def pictures_waiting(store: Store, pictures: PictureStore, titles: list[str]) -> int:
    """How many distinct picture files the named pages show that are neither held nor recorded as gone."""
    return len({p["file"] for t in titles for p in page_pictures(store.wikitext(t), store.html(t), t)
                if not pictures.settled(p["file"])})


def backfill(net, store: Store, pictures: PictureStore, titles: list[str], health: fotw.Health | None = None,
             refresh: bool = False, now=fotw._now) -> dict:
    """The pictures of pages already held: **the arms of every page first, then the other pictures**, each
    in the pages' order. A spent cap stops it cleanly and says how many files wait; the same command resumes."""
    got: Counter = Counter()
    try:
        for arms in (True, False):
            for n, title in enumerate(titles, 1):
                one = fetch_pictures(net, store, pictures, title, health, refresh, arms, now)
                if one["stored"] or one["gone"] or one["failed"]:
                    net.log(f"[{'arms' if arms else 'other pictures'} {n}/{len(titles)}] {title}: {dict(one)}")
                got.update(one)
    except CapReached as stop:
        wait = pictures_waiting(store, pictures, titles)
        net.log(f"{stop}: {wait} picture files of the {len(titles)} pages wait beyond the cap - the same command resumes")
        return {**got, "waiting": wait}
    return {**got, "waiting": pictures_waiting(store, pictures, titles)}


def look(store: Store, pictures: PictureStore, cards: list[dict], log=print) -> list[dict]:
    """Where the named cards' arms pictures are kept: `cards.tsv`, a row for each arms file of each card's
    page, empty where the file is not yet fetched. Asks nothing."""
    out = []
    for card in cards:
        code, page = card["code"].strip(), card["page"].strip()
        row = store.find(page)
        if not row or row.get("http_status") != "200":
            log(f"  {code}: {page} is not a stored page - skipped")
            continue
        for picture in page_pictures(store.wikitext(row["title"]), store.html(row["title"]), row["title"]):
            if picture["arms"]:
                kept = pictures.rows.get(picture["file"], {}) if pictures.held(picture["file"]) else {}
                out.append({"card": code, "page": row["title"], "file": picture["file"],
                            **{c: kept.get(c, "") for c in ("saved_as", "sha256", "bytes", "fetched")}})
    fotw.write_rows(pictures.root / CARDS, CARD_COLUMNS, out)
    return out


def pictures_summary(store: Store, pictures: PictureStore) -> str:
    held = [r for name, r in pictures.rows.items() if pictures.held(name)]
    return (f"pictures: {len(held)} files held ({sum(int(r['bytes'] or 0) for r in held):,} bytes), "
            f"{sum(1 for r in pictures.rows.values() if r.get('http_status') in GONE)} recorded as not served; "
            f"{pictures_waiting(store, pictures, picture_pages(store))} files the stored pages show wait.")


def fetch_terms(net, store: Store, title: str = "", root: Path = LOOK_ROOT, web_root: Path | None = None,
                health: fotw.Health | None = None, now=fotw._now) -> dict | None:
    """Store what the wiki says of its content's rights: the API's ``rightsinfo`` (kept as served, beside
    the index) and its copyright page - `title`, else the page ``rightsinfo`` names, else MediaWiki's own
    name for it - in this store, cited like any page, and its rendered text in the web store too. The
    record is written beside the look-only index; None where the wiki has no such page."""
    from . import snapshot

    url = API + "?" + urlencode({"action": "query", "meta": "siteinfo", "siprop": "general|rightsinfo",
                                 "format": "json", "formatversion": "2"})
    got = _ask(net, url, "siteinfo", health)
    if got is None:
        return None
    response, data = got
    Path(store.root).mkdir(parents=True, exist_ok=True)
    (Path(store.root) / SITEINFO).write_bytes(response.content)
    rights = (data.get("query") or {}).get("rightsinfo") or {}
    named = title_from_url(str(rights.get("url") or "")) if "//" in str(rights.get("url") or "") else str(rights.get("url") or "")
    row = None
    for candidate in filter(None, (title, named, TERMS_TITLE)):
        row = fetch_title(net, store, candidate, "", UNPLACED, False, health, now)
        if row is not None or title:
            break
    if row is None:
        net.log(f"  no copyright page found (rightsinfo: {rights})")
        return None
    return record_terms(store, row, rights, root, web_root, now)


def record_terms(store: Store, row: dict, rights: dict, root: Path = LOOK_ROOT, web_root: Path | None = None,
                 now=fotw._now) -> dict:
    """Write the terms record for a stored page: its cite here, its rendered text in the web store, and the
    wiki's ``rightsinfo``. A permission a person recorded for the same page is kept."""
    from . import snapshot

    kwargs = {} if web_root is None else {"root": web_root}
    record = snapshot.store_raw(store.html(row["title"]).encode("utf-8"), row["url"], row["url"], "text/html", "utf-8",
                                "hotw", "Heraldry of the World's copyright page, as its API rendered it", **kwargs)
    entry = {"title": row["title"], "url": row["url"], "cite": f"web:{row['sha16']}", "snapshot": record["cite"],
             "rights_text": str(rights.get("text") or ""), "rights_url": str(rights.get("url") or ""), "fetched": now(),
             PERMISSION: next((r.get(PERMISSION, "") for r in read_terms(root) if r.get("title") == row["title"]), "")}
    fotw.write_rows(Path(root) / TERMS, TERMS_COLUMNS, [entry])
    return entry


# ---------------------------------------------------------------------------- planned units
#
# A planned second-level unit (`src/planned.py`) is no card: the plan lists no tier for it and no table above
# names it. The titles its own stored Wikipedia pages cite are written as a title list `--store --titles`
# takes, under the unit's key. When the unit gets its card, `--wikipedia-ids` reads the same citation from the
# card's own pages and `--remap` joins the page already held.
PLANNED_TITLES = "planned_titles.tsv"
PLANNED_TITLE_COLUMNS = ("page", "key", "country", "item", "wiki", "pageid", "revid", "title", "via")


def planned_titles(units, mirror: Path | None = None) -> list[dict]:
    """The HotW titles the planned units' own stored Wikipedia pages cite, one row a title: a title two
    units' pages cite is nobody's and is left out. Offline."""
    of = {u.key: u for u in units} | {u.item: u for u in units}
    cited: dict[str, list[dict]] = {}
    for r in pull_wikipedia_ids(mirror, planned=True):
        if r["code"] in of:
            cited.setdefault(r["hotw_title"], []).append(r)
    out = []
    for title, rows in sorted(cited.items()):
        if len({of[r["code"]].key for r in rows}) != 1:
            continue
        r, unit = rows[0], of[rows[0]["code"]]
        out.append({"page": title, "key": unit.key, "country": unit.country, "item": unit.item, "wiki": r["wiki"],
                    "pageid": r["pageid"], "revid": r["revid"], "title": r["title"], "via": r["via"]})
    return sorted(out, key=lambda r: (r["country"], r["key"], r["page"]))


def _planned_command(args) -> int:
    """`--wikipedia-ids --planned`: write :data:`PLANNED_TITLES` for the units named, every other unit's rows
    as they stood. Asks nothing and writes no table a card reads."""
    from . import planned

    units = planned.units_for(datasets.resolve(args.planned) if args.planned else None,
                              [c.upper() for c in args.countries])
    path = Path(args.root) / PLANNED_TITLES
    mine = {u.key for u in units} | {u.item for u in units}
    kept = [r for r in fotw.read_rows(path) if r["key"] not in mine and r["item"] not in mine]
    rows = planned_titles(units)
    fotw.write_rows(path, PLANNED_TITLE_COLUMNS, sorted(kept + rows, key=lambda r: (r["country"], r["key"], r["page"])))
    held = Store.open(args.root)
    print(f"planned: {len(rows)} titles cited by the pages of {len({r['key'] for r in rows})} of {len(units)} units; "
          f"{sum(1 for r in rows if held.held(r['page']))} stored - {path}")
    return 0


# ---------------------------------------------------------------------------- the command

def titles_in_file(path: Path) -> list[str]:
    """The titles of a table's ``page`` column, in its order, each once (a file with no such column: one
    title a line)."""
    rows = fotw.read_rows(path)
    if rows and "page" in rows[0]:
        titles = [r.get("page", "") for r in rows]
    else:
        titles = Path(path).read_text(encoding="utf-8-sig").splitlines()
    return list(dict.fromkeys(norm_title(t) for t in titles if t.strip() and not t.startswith("#")))


def joins(args, store: Store, log=lambda m: None):
    """``(regions, the Wikipedia join, the reading join)`` as the stored tables give them."""
    regions = fotw.load_regions()
    wiki, ambiguous = wiki_titles(fotw.read_rows(Path(args.root) / WIKI_IDS))
    if ambiguous:
        log(f"wikipedia-link: {len(ambiguous)} titles set aside - cited by two codes' own pages, or tied "
            f"within one code's: " + "; ".join(f"{t} ({' '.join(sorted(c))})" for t, c in sorted(ambiguous.items())))
    reading = reading_by_title(load_links(args.links, store, live_codes()), store)
    return regions, wiki, reading


def status(args) -> str:
    """The store in a line, and how many planned pages wait."""
    store = Store.open(args.root)
    regions, wiki, reading = joins(args, store)
    titles, _, missing = country_titles(regions.planned_countries(), split_levels(wiki)[0], split_levels(reading)[0])
    wait = waiting(store, titles, fotw.read_rows(Path(args.root) / PLAN))
    return (f"{summarise(store)}\n{wait['country'] + wait['pages']} planned pages wait ({wait['country']} country "
            f"pages a join names, {wait['pages']} list and unit pages of plan.tsv); {len(missing)} of "
            f"{len(regions.planned_countries())} countries have no country page joined.\n"
            f"{pictures_summary(store, PictureStore.open(args.look_root))}")


# ---------------------------------------------------------------------------- the second level, sized offline

def planned_units(countries: list[str] | None = None) -> list:
    """The planned second-level units (`second_level_planned.tsv`) that are not yet cards, of the named
    countries or of every country."""
    from . import planned

    return planned.select(planned.waiting(planned.load()), countries or None)


def pictures_per_page(store: Store) -> float:
    """How many pictures of its own a stored unit page shows, on average: measured over the store's
    ``subdivision`` pages the API served (:func:`page_pictures`)."""
    counts = [len(page_pictures(store.wikitext(r["title"]), store.html(r["title"]), r["title"]))
              for r in store.rows.values()
              if r.get("http_status") == "200" and r["kind"] == SUBDIVISION and store.wikitext(r["title"])]
    return sum(counts) / len(counts) if counts else 0.0


def size_second_level(store: Store, regions: fotw.Regions, wiki: dict[str, set[str]], reading: dict[str, set[str]],
                      countries: list[str], units: list, pause: float, tiers=None, log=lambda m: None) -> dict:
    """What the second level needs, from the stored pages alone: **asks nothing and writes nothing**.

    For each country with second-level cards or planned units: its units; how many have a stored page (a
    card's by a code join, a planned unit's by the title its own Wikipedia page cites); the plan one level down
    (:func:`discover` over an offline network); the lists still to request; the first-level pages not yet held,
    each a request and then perhaps a list; the unit pages known to wait, and at most a level's
    :func:`list_allowance` more from each country's lists not yet read; the pictures those pages would bring
    at :func:`pictures_per_page`; and the time at ``pause`` seconds a request. The bounds are the planner's own
    rules, not a forecast of the wiki."""
    tiers = load_tiers(regions) if tiers is None else tiers
    by_country: dict[str, list] = {}
    for u in units:
        by_country.setdefault(u.country, []).append(u)
    wanted = countries or sorted({c for c, t in tiers.items() if len(t) > 1} | set(by_country))
    below: dict[str, Below] = {}
    discover(fotw.Offline(log), store, wanted, regions, wiki, reading, tiers=tiers, below=below)
    titles, _, _ = country_titles(wanted, split_levels(wiki)[0], split_levels(reading)[0])
    cited = fotw.read_rows(Path(store.root) / PLANNED_TITLES)
    joined = {c for r in store.rows.values() if r.get("http_status") == "200" and r["kind"] == SUBDIVISION
              for c in r.get("codes", "").split()}
    per_page = pictures_per_page(store)
    out: dict[str, dict] = {}
    for iso3 in wanted:
        codes2, _ = second_level(regions, iso3)
        mine = by_country.get(iso3, [])
        keys = {u.key for u in mine} | {u.item for u in mine if u.item}
        cites = [r for r in cited if r.get("key") in keys or r.get("item") in keys]
        b = below.get(iso3)
        country = store.find(titles[iso3]) if iso3 in titles else None
        text = store.wikitext(country["title"]) if country and country.get("http_status") == "200" else ""
        row = {"iso3": iso3, "country_page": titles.get(iso3, ""),
               "country_page_held": bool(country and country.get("http_status") == "200"),
               "is_country_page": is_country_page(text), "cards": len(codes2), "planned": len(mine),
               "cards_with_a_page": len(codes2 & joined),
               "planned_cited": len({r["page"] for r in cites}),
               "planned_cited_held": len({r["page"] for r in cites if store.held(r["page"])}),
               "planned_with_a_page": len({r["key"] for r in cites if store.held(r["page"])}),
               "lists": list(b.lists) if b else [],
               "lists_to_request": [t for t in (b.lists if b else []) if not store.held(t)],
               "parents_read": len(b.parents) if b else 0, "parents_unread": list(b.unread) if b else [],
               "pages": list(b.pages) if b else [], "over": len(b.over) if b else 0,
               "pages_held": sum(1 for t in (b.pages if b else []) if store.held(t)),
               "other_lists": [] if b and (b.lists or b.pages) else
               [s.label for s in page_lists(text)
                if not list_levels(s.label, tiers.get(iso3, [])) and not NOT_LIST.search(fold(s.label))]}
        row["pages_to_fetch"] = len(row["pages"]) - row["pages_held"] + row["planned_cited"] - row["planned_cited_held"]
        unknown = bool(row["lists_to_request"] or row["parents_unread"])
        row["pages_bound"] = row["pages_to_fetch"] + (list_allowance(b.cards) if b and unknown else 0)
        row["pictures"] = round(row["pages_bound"] * per_page)
        row["requests"] = (len(row["lists_to_request"]) + 2 * len(row["parents_unread"]) + row["pages_bound"]
                           + row["pictures"])
        out[iso3] = row
    total = sum(r["requests"] for r in out.values())
    return {"countries": out, "pictures_per_page": per_page, "requests": total + (1 if total else 0),
            "hours": (total + (1 if total else 0)) * pause / 3600, "pause": pause}


def sizing_text(got: dict) -> str:
    """The sizing as lines a person reads: a line a country, then the lists, then the total."""
    lines = [f"Second level, from the stored pages only (nothing asked, nothing written); "
             f"{got['pictures_per_page']:.1f} pictures a unit page, measured on the stored unit pages."]
    for iso3, r in got["countries"].items():
        page = (f"{r['country_page']}" + ("" if r["country_page_held"] else " (not held)")
                + ("" if r["is_country_page"] or not r["country_page_held"] else " (no division heading: no list read)")
                if r["country_page"] else "no country page joined")
        lines.append(
            f"{iso3}: {r['cards']} second-level cards ({r['cards_with_a_page']} with a joined page), {r['planned']} "
            f"planned units ({r['planned_with_a_page']} with a page held of the {r['planned_cited']} titles their "
            f"Wikipedia pages cite); country page {page}; {len(r['lists'])} second-level lists "
            f"({len(r['lists_to_request'])} to request), {r['parents_read']} first-level pages read, "
            f"{len(r['parents_unread'])} not yet held; {len(r['pages'])} unit pages planned ({r['pages_held']} held), "
            f"{r['over']} over-cap; at most {r['pages_bound']} pages and about {r['pictures']} pictures to fetch: "
            f"{r['requests']} requests")
        for t in r["lists_to_request"]:
            lines.append(f"    list to request: {t}")
        for t in r["parents_unread"]:
            lines.append(f"    first-level page not yet held: {t}")
        for label in r["other_lists"]:
            lines.append(f"    a list whose label carries no noun of the deck's levels: {label}")
    lines.append(f"In all at most {got['requests']} requests (robots.txt included), "
                 f"{got['hours']:.1f} h at {got['pause']:g} s a request.")
    return "\n".join(lines)


def run(args, log, net=None) -> int:
    store = Store.open(args.root)
    wiki_path = Path(args.root) / WIKI_IDS
    if args.wikipedia_ids or not wiki_path.exists():
        fotw.write_rows(wiki_path, WIKI_ID_COLUMNS, pull_wikipedia_ids())
        log(f"wrote {wiki_path}")
        if args.wikipedia_ids:
            return 0
    regions, wiki, reading = joins(args, store, log)
    countries = [c.upper() for c in args.countries] or regions.planned_countries()
    if args.remap:
        log(f"remap: {remap(store, regions, wiki, reading)}")
        return 0
    if args.import_dir:                      # offline: pages a person saved in their own browser
        got = import_saved(store, args.import_dir, log=log)
        log(f"import {args.import_dir}: {got}; remap: {remap(store, regions, wiki, reading)}")
        write_readme(args.root, fotw._now(), summarise(store))
        return 0
    if args.look:                            # offline: where the named cards' arms pictures are kept
        rows = look(store, PictureStore.open(args.look_root), read_cards(args.look), log)
        log(f"look: {len(rows)} arms files of {len({r['card'] for r in rows})} cards, "
            f"{sum(1 for r in rows if r['saved_as'])} held - {Path(args.look_root) / CARDS}")
        return 0
    offline = bool(getattr(args, "offline", False))
    if net is None:
        net = fotw.Offline(log) if offline else Net(log=log, delay=args.pause, cap=args.max_requests)
    health = fotw.Health(log=log)
    try:
        if not offline:
            net.check_robots()
        if args.terms is not None and offline:           # from the pages and the siteinfo already stored
            held = store.find(args.terms) if args.terms else None
            rights = {}
            if (Path(args.root) / SITEINFO).exists():
                rights = (json.loads((Path(args.root) / SITEINFO).read_bytes()).get("query") or {}).get("rightsinfo") or {}
            got = record_terms(store, held, rights, args.look_root) if held and held.get("http_status") == "200" else None
            print(f"{got['cite']}  {got['title']}  {got['url']}" if got else "NOT A STORED PAGE: --terms TITLE --offline")
            return 0
        if args.terms is not None:
            got = fetch_terms(net, store, args.terms, args.look_root, health=health)
            print(f"{got['cite']}  {got['title']}  {got['url']}  (rights: {got['rights_text'] or 'none stated'})"
                  if got else "NO COPYRIGHT PAGE STORED")
            return 0
        pictures = None if offline else open_pictures(args.look_root, log)
        if args.pictures:
            if pictures is None:
                raise PermissionError(terms_problem(args.look_root))
            titles = titles_in_file(args.titles) if args.titles else picture_pages(store, args.countries and countries)
            titles = [store.find(t)["title"] for t in titles if store.find(t) and store.find(t).get("http_status") == "200"]
            log(f"pictures: {len(titles)} pages; {pictures_waiting(store, pictures, titles)} files not yet held")
            log(f"pictures: {backfill(net, store, pictures, titles, health, args.refresh)}")
            return 0
        if args.store is not None:
            titles = [norm_title(t) for t in args.store] + (titles_in_file(args.titles) if args.titles else [])
            titles = list(dict.fromkeys(titles))
            for n, title in enumerate(titles):
                try:
                    row = fetch_title(net, store, title, "", UNPLACED, args.refresh, health, pictures=pictures)
                except CapReached as stop:
                    left = sum(1 for t in titles[n:] if not store.held(t))
                    log(f"{stop}: {left} of the {len(titles)} named titles wait beyond the cap - the same "
                        f"command resumes")
                    break
                print(f"web:{row['sha16']}  {row['title']} (revid {row['revid']})  {row['url']}" if row
                      else f"NOT STORED  {title}")
            return 0
        levels = frozenset({args.level}) if getattr(args, "level", None) else LEVELS
        for _ in range(len(LEVELS)):                    # a first-level page fetched in a round is read in the next
            below: dict[str, Below] = {}
            plan, missing, capped = discover(net, store, countries, regions, wiki, reading, args.refresh, health,
                                             pictures=pictures, levels=levels, below=below)
            fotw.write_plan(args.root, plan, replan=True)
            second = {(b.iso3, p) for b in below.values() for p in b.pages + b.over}
            to_fetch = [c for c in plan if c.kind == SUBDIVISION and c.decision == fotw.FETCH
                        and (1 if (c.iso3, c.page) not in second else 2) in levels]
            new = [c for c in to_fetch if not store.held(c.page) or args.refresh]
            over = [c for c in plan if c.decision == fotw.OVER_CAP]
            log(f"plan: {sum(1 for c in plan if c.kind == COUNTRY)} country pages, "
                f"{sum(1 for c in plan if c.kind == SUBDIVISION_INDEX)} lists; {len(to_fetch)} subdivision "
                f"pages{' of level ' + str(args.level) if getattr(args, 'level', None) else ''} "
                f"({sum(1 for c in to_fetch if c.mapped)} named by a code join), {len(new)} not yet held - "
                f"about {len(new) * net.delay / 3600:.1f} h; {len(over)} over-cap")
            for b in below.values():
                log(f"  second level {b.iso3}: {len(b.lists)} lists ({sum(1 for t in b.lists if not store.held(t))} "
                    f"not held), {len(b.pages)} unit pages ({sum(1 for t in b.pages if not store.held(t))} not held), "
                    f"{len(b.over)} over-cap; {len(b.parents)} first-level pages read, {len(b.unread)} not yet held")
            if missing:
                log(f"no code join gives a country page for {len(missing)}: {' '.join(missing)}")
            if not args.fetch or capped or offline:
                break
            unread = {(b.iso3, p) for b in below.values() for p in b.unread}
            read_again = False
            try:
                for n, c in enumerate(to_fetch, 1):
                    if not store.held(c.page) or args.refresh:
                        log(f"[{n}/{len(to_fetch)}] {c.iso3} {c.page}")
                    fetch_title(net, store, c.page, c.iso3, SUBDIVISION, args.refresh, health, pictures=pictures)
                    read_again |= (c.iso3, c.page) in unread and store.held(c.page)
            except CapReached:
                capped = True
            if capped or not read_again or args.refresh:
                break
        if capped:
            titles, _, _ = country_titles(countries, split_levels(wiki)[0], split_levels(reading)[0])
            wait = waiting(store, titles, fotw.read_rows(Path(args.root) / PLAN))
            log(f"the cap of {net.cap} requests is spent: {wait['country'] + wait['pages']} planned pages wait "
                f"beyond the cap ({wait['country']} country pages, {wait['pages']} list and unit pages) - the "
                f"same command resumes")
    except CapReached as exc:
        log(f"{exc} - the same command resumes")
        return 0
    except BotCheck as exc:
        log(str(exc))
        return 5
    except fotw.SiteStruggling as exc:
        log(str(exc))
        return 3
    finally:
        got = remap(store, regions, wiki, reading)             # once, at the end, for every country
        summary = summarise(store) + f" Regions joined: {got['regions_by']}; this run: {net.requests} requests."
        write_readme(args.root, fotw._now(), summary)
        log(summary)
    return 0


def _lock(root: Path) -> Path:
    """Take the store's lock, or raise :class:`Locked`: the file is made only if it does not exist, so of
    two runs starting together one is refused. A lock no run has touched for
    :data:`src.fotw.LOCK_STALE_SECONDS` is a dead run's and is taken over (a live run's log keeps its lock
    fresh)."""
    path = Path(root) / fotw.LOCK
    path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                age = time.time() - path.stat().st_mtime
                holder = path.read_text().strip()
            except OSError:
                continue                              # it went away between the two looks: try once more
            if age < fotw.LOCK_STALE_SECONDS:
                raise Locked(f"{path} says another run holds the store (pid {holder}, last seen "
                             f"{age:.0f} s ago) - nothing was requested or written") from None
            path.unlink(missing_ok=True)
            continue
        with os.fdopen(handle, "w") as out:
            out.write(str(os.getpid()))
        return path
    raise Locked(f"{path}: another run took the store's lock first")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.hotw", description=__doc__.split("\n\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--wikipedia-ids", action="store_true",
                      help="read the HotW titles our codes' own stored Wikipedia pages cite (offline)")
    mode.add_argument("--plan", action="store_true", help="fetch country pages and their lists, write plan.tsv")
    mode.add_argument("--fetch", action="store_true", help="as --plan, then every planned page; resumable")
    mode.add_argument("--store", nargs="*", metavar="TITLE", help="store pages a reader found; print their cites")
    mode.add_argument("--remap", action="store_true", help="re-derive codes offline; unmapped.tsv, conflicts.tsv")
    mode.add_argument("--status", action="store_true", help="summarise the store; how many planned pages wait")
    mode.add_argument("--import", dest="import_dir", type=datasets.resolve, metavar="FOLDER",
                      help="store the pages saved by hand in FOLDER (Webpage, HTML only), offline; then remap")
    mode.add_argument("--terms", nargs="?", const="", metavar="TITLE",
                      help="store the wiki's stated rights and its copyright page (TITLE where it is known)")
    mode.add_argument("--pictures", action="store_true",
                      help="fetch the pictures of pages already held (every page, the named countries', or --titles FILE's)")
    mode.add_argument("--look", type=datasets.resolve, metavar="CARDS.tsv",
                      help="offline: write where the named cards' arms pictures are kept (cards.tsv)")
    ap.add_argument("countries", nargs="*", metavar="ISO3", help="countries (default: every deck country)")
    ap.add_argument("--refresh", action="store_true", help="re-request stored pages")
    ap.add_argument("--offline", action="store_true",
                    help="with --plan or --terms TITLE: work from the stored pages, ask nothing")
    ap.add_argument("--level", type=int, choices=sorted(LEVELS), default=None,
                    help="with --plan or --fetch: request the lists and unit pages of this level only (the plan "
                         "still holds every level); with --plan --offline --level 2: size the second level from "
                         "the stored pages, asking nothing and writing nothing")
    ap.add_argument("--pause", type=float, default=fotw.DELAY_SECONDS, metavar="SECONDS",
                    help="the least time between two requests (default: %(default)g; robots.txt's Crawl-delay if longer)")
    ap.add_argument("--max-requests", type=int, default=None, metavar="N",
                    help="stop cleanly once N requests are made; the same command resumes")
    ap.add_argument("--titles", type=datasets.resolve, metavar="FILE",
                    help="with --store or --pictures: the titles of FILE's `page` column, in its order")
    ap.add_argument("--links", type=datasets.resolve, default=LINKS, help="the reading table (default: %(default)s)")
    ap.add_argument("--planned", nargs="?", const="", metavar="TABLE",
                    help="with --wikipedia-ids: the titles the planned second-level units' stored Wikipedia pages "
                         f"cite (second_level_planned.tsv, or TABLE), into {PLANNED_TITLES} for --store --titles")
    ap.add_argument("--root", type=datasets.resolve, default=ROOT)
    ap.add_argument("--look-root", type=datasets.resolve, default=LOOK_ROOT,
                    help="where the pictures are kept, to look at only (default: %(default)s)")
    args = ap.parse_args(argv)
    # A page title in another script would crash the print on the Windows console (cp1252) after the
    # page was stored, and every later title of the call would be skipped.
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    if args.offline and not (args.plan or args.terms):
        ap.error("--offline goes with --plan or --terms TITLE")
    if args.store is not None and not args.store and not args.titles:
        ap.error("--store needs a TITLE or --titles FILE")
    if args.planned is not None and not args.wikipedia_ids:
        ap.error("--planned goes with --wikipedia-ids")
    if args.level is not None and not (args.plan or args.fetch):
        ap.error("--level goes with --plan or --fetch")
    if args.level == 1 and args.offline:
        ap.error("--plan --offline sizes the second level only: --level 2")
    if args.status:
        print(status(args))
        return 0
    if args.plan and args.offline and args.level == 2:  # asks nothing and writes nothing: no lock
        store = Store.open(args.root)
        regions, wiki, reading = joins(args, store)
        countries = [c.upper() for c in args.countries]
        print(sizing_text(size_second_level(store, regions, wiki, reading, countries, planned_units(countries),
                                            args.pause)))
        return 0
    if args.planned is not None:                      # offline, and no table of the cards' is written: no lock
        return _planned_command(args)
    try:
        lock = _lock(args.root)
    except Locked as exc:                             # said, not logged: a log line would freshen the other run's lock
        print(str(exc), file=sys.stderr)
        return 6
    log = fotw._Log(Path(args.root) / LOG)
    try:
        return run(args, log)
    except PermissionError as exc:
        log(str(exc))
        return 4
    finally:
        lock.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
