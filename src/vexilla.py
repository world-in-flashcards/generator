"""Vexilla Mundi's country pages and first-level subdivision flag lists, stored as text a reading can cite.

Approved 2026-10-18 by Jens Nordmark (@nordmarj) as one of three bulk sources for flags and emblems:
**a flag compiler stored like Flags of the World, as text only (no images), one compiler's evidence
and never an authority, joined on codes, never on a page's name**::

    uv run python -m src.vexilla --fetch            # sitemap, country pages, their subnational lists; resumable
    uv run python -m src.vexilla --plan             # offline: what the stored pages name and the store lacks
    uv run python -m src.vexilla --fetch --adjacent # ... and the pages the stored list pages link
    uv run python -m src.vexilla --remap            # re-derive the joins offline: joins.tsv, unjoined.tsv
    uv run python -m src.vexilla --status
    uv run python -m src.vexilla --read CODE        # a code's stored pages, each with its cite

``--fetch`` takes ``--pause SECONDS`` (the least time between two requests) and ``--max-requests N`` (a
cap on the run: it stops cleanly once N requests are made, says how many planned pages wait beyond the
cap, and the same command resumes). Its last line is ``this run: N requests.``

What is fetched
---------------

Only the site's own links, from its sitemap (``sitemap.html``, the one entry point):

1. ``country`` - every ``<name>_flag.html`` the sitemap lists: the national flag's description,
   construction sheet and the links under *Subnational flags*.
2. ``subdivision-list`` - every page a country page links under *Subnational flags* (``belgium_divisions``,
   ``belgium_divisions_2``), the label beside the link kept (``10 Provinces``). A ``_cities`` page is
   a lower tier and is not fetched, nor a history, maritime or other page, unless named (below).

Nothing else is followed unless asked for, and **no image is fetched**: a list page's flag pictures are recorded as the
text of their URL beside the label above them (``sections.tsv``), for a later picture pass to weigh.

What a backfill adds
--------------------

:func:`plan` reads every stored page again and names, offline, each page the rules reach - held or
not - with the rule that reached it (its ``group``):

``fetch``
    The chain above: what ``--fetch`` has always asked for.
``adjacent`` (``--adjacent``)
    The pages a stored **list page** links: a list continued on a further page (``colombia_divisions02``,
    kind ``subdivision-list``) and a flag page the sitemap does not list (``china/hong_kong_flag``, kind
    ``country``), then that flag page's own lists. Followed as far as the links go: a page stored in a
    run is read in that run.
``cities``, ``history``, ``maritime``, ``other`` (``--also KIND ...``, each off unless named)
    The lower tier and the pages beside the flags, which the chain above leaves out: the ``_cities``,
    ``_history`` and ``_maritime`` pages a stored country page or the sitemap links, and ``other``, a page
    the sitemap links that no rule above takes. Stored under their own kinds, joined as a list is.

``--plan`` prints the counts by group and kind, what waits, and the requests and time the named
command would take; it writes nothing unless ``--write-plan`` is given (``plan.tsv``, :data:`PLAN_COLUMNS`).
A page the site answered 404 for is answered, not waiting.

A page's codes: never by name
-----------------------------

Wikidata has no Vexilla Mundi property (searched 2026-10-18), and the pages carry no ISO codes as a
rule, so a page is joined by:

``wikipedia-link``
    A region's **own** stored Wikipedia page - its article, or a flag or arms page the mirror files
    under that region alone, at either level - cites the page's URL. A level-1 region's page joins
    the page to that region's **country** (`notedata.country_of`), never to the region: a list page
    holds every unit of a tier.
``country-page``
    A subdivision list takes the country of the country page that links it, and a country page the
    country of a list it links that a ``wikipedia-link`` joined: the site's own links between pages
    joined on a code. A list continued on a further page is linked by the list before it, and takes the
    country of the country page the chain starts at; a flag page a list links starts a chain of its own.
``iso-text``
    The page's text labels ISO 3166-2 codes (:func:`src.fotw.iso_codes_in_text`) that reach regions
    of one country only.
``reading``
    A reader's committed row in ``assets/notes/vexilla_links.tsv`` (:data:`LINK_COLUMNS`), used only
    where no code join answers; its quote must be on the page.

Two joins naming different countries map the page to nothing (``conflict``). A page no join reaches
is listed in ``unjoined.tsv``, for a reader. **A unit inside a list page is never joined by its
label**: the reader of a code gets its country's list pages, cited, and reads the section.

Storage, citing and politeness
------------------------------

``data/vexilla/pages/<page>.html`` as served and ``.txt`` its visible text as :func:`src.fotw.page_text`
extracts it; ``index.tsv`` (:data:`COLUMNS`), ``sections.tsv``, ``joins.tsv``, ``unjoined.tsv``,
``fetch.log``. A page is cited ``web:<sha16>`` (the first 16 hex digits of the SHA-256 of the bytes
served), resolved by :func:`load_web`; a page fetched again whose bytes changed, or that the site no
longer serves, keeps its old bytes and text in ``superseded/``, so an old cite resolves. robots.txt is read first and obeyed (on 2026-10-18 it was
``User-agent: *`` and nothing else); one request at a time, :data:`DELAY_SECONDS` apart (or ``--pause``,
or robots.txt's Crawl-delay if longer), the project's User-Agent, `src.fotw`'s backoff on a 5xx or a
connection error and its pause rules. **A refusal stops the run at once**: a robots.txt that disallows
the site or cannot be read, an HTTP 403 or 429 (:class:`Refused`, exit 4), a bot check
(:class:`BotCheck`, exit 5) - never retried, never worked around. One run at a time holds the store
(``.lock``). A stored page is never requested again unless ``--refresh``. A rerun resumes.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

from . import fotw
from . import datasets

BASE = "https://www.vexilla-mundi.com/"
ROBOTS = BASE + "robots.txt"
HOSTS = ("www.vexilla-mundi.com", "vexilla-mundi.com")
SITEMAP = "sitemap"
ROOT = datasets.path("vexilla")
PAGES = "pages"
INDEX = "index.tsv"
SUPERSEDED, SUPERSEDED_DIR = "superseded.tsv", "superseded"    # rows of `COLUMNS`, and files named by their hash
COLUMNS = ("url", "page", "kind", "linked_from", "label", "iso3", "mapped_by", "title", "heading",
           "fetched", "http_status", "sha16", "bytes")
SECTIONS = "sections.tsv"
SECTION_COLUMNS = ("page", "n", "label", "image_url")
JOINS = "joins.tsv"
JOIN_COLUMNS = ("page", "iso3", "via", "evidence")
UNJOINED = "unjoined.tsv"
UNJOINED_COLUMNS = ("page", "kind", "heading", "url", "cite")
LINKS = datasets.resolve("assets/notes/vexilla_links.tsv")      # a reader's link: committed, like fotw_links.tsv
LINK_COLUMNS = ("code", "page", "confidence", "evidence", "cite", "reader", "date", "note")
USABLE = ("high", "medium")
LOG = "fetch.log"

KIND_SITEMAP = "sitemap"
KIND_COUNTRY = "country"
KIND_LIST = "subdivision-list"
KIND_CITIES, KIND_HISTORY, KIND_MARITIME, KIND_OTHER = "city-list", "history", "maritime", "other"
KINDS = (KIND_SITEMAP, KIND_COUNTRY, KIND_LIST, KIND_CITIES, KIND_HISTORY, KIND_MARITIME, KIND_OTHER)

# The rule that names a planned page (:func:`plan`): the chain `--fetch` follows, the pages a stored list
# page links (`--adjacent`), and the wider kinds, each asked for by name (`--also`).
GROUP_FETCH, GROUP_ADJACENT = "fetch", "adjacent"
ALSO = {"cities": KIND_CITIES, "history": KIND_HISTORY, "maritime": KIND_MARITIME, "other": KIND_OTHER}
GROUPS = (GROUP_FETCH, GROUP_ADJACENT, *ALSO)
PLAN = "plan.tsv"
PLAN_COLUMNS = ("page", "kind", "group", "linked_from", "label", "state")
HELD, WAITS = "held", "waits"
LOCK = fotw.LOCK

BY_WIKIPEDIA = "wikipedia-link"
BY_COUNTRY_PAGE = "country-page"
BY_ISO = "iso-text"
BY_READING = "reading"
BY_NONE = "none"
CONFLICT = "conflict"

DELAY_SECONDS = 3.0

PAGE_NAME = re.compile(r"^[a-z0-9][a-z0-9_\-]*(?:/[a-z0-9][a-z0-9_\-]*)?$")
COUNTRY_PAGE = re.compile(r"^[a-z0-9_\-/]+_flag$")
# Never a subdivision list, whatever section links it: a lower tier, history, the sea, the site's own.
NOT_A_LIST = re.compile(r"(?:_cities|_history|_maritime|_flag)(?:_[a-z0-9\-]+)?$|^[a-z]{3}$|"
                        r"^(?:index|new|sitemap|site_info|links\d*|man)$|\d{4}updates$")
# The wider kinds, by the site's own suffix for them: what a page is, never whose it is.
ALSO_PAGE = {"cities": re.compile(r"_cities(?:_[a-z0-9\-]+)?$"),
             "history": re.compile(r"_history(?:_[a-z0-9\-]+)?$"),
             "maritime": re.compile(r"_maritime(?:_[a-z0-9\-]+)?$")}
# The site's frame around every page: its letter indexes (`aaa` ... `zzz`) and its own pages.
NAVIGATION = re.compile(r"^([a-z])\1\1$|^(?:index|new|sitemap|site_info|links\d*|hoofdframe)$|\d{4}updates$")
SUBNATIONAL = re.compile(r"Subnational\s+flags?\s*:", re.I)
SECTION_END = re.compile(r"Historical\s+flags?\s*:|maritime\s+flags?\s*:|Interested in placing", re.I)
LAYOUT_IMAGE = re.compile(r"^(?:aaaa_|sponsors/)|tableflag", re.I)
VEXILLA_URL = re.compile(r"vexilla-mundi\.com/([A-Za-z0-9_\-/]+?)\.html?\b", re.I)


# ---------------------------------------------------------------------------- page names and URLs

def page_url(page: str) -> str:
    return BASE + page + ".html"


def page_of(href: str, base: str = BASE) -> str | None:
    """The site page an href names, lowercased without ``.html``; None off the site or not a page."""
    url = urljoin(base, href.strip())
    parts = urlparse(url)
    if (parts.hostname or "").lower() not in HOSTS:
        return None
    path = parts.path.lstrip("/")
    if not re.search(r"\.html?$", path, re.I):
        return None
    page = re.sub(r"\.html?$", "", path, flags=re.I).lower()
    return page if PAGE_NAME.match(page) else None


def file_stem(page: str) -> str:
    return page.replace("/", "__")


class _Parse(HTMLParser):
    """Links (href, the text inside), images (src) and text, in document order."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.events: list[tuple[str, str]] = []      # ("text", s) | ("a", href) | ("img", src)
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style"):
            self._skip += 1
        elif tag == "a" and a.get("href"):
            self.events.append(("a", a["href"]))
        elif tag == "img" and a.get("src"):
            self.events.append(("img", a["src"]))

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip and data.strip():
            self.events.append(("text", " ".join(data.split())))


def events(raw: bytes) -> list[tuple[str, str]]:
    p = _Parse()
    p.feed(fotw.decode(raw))
    return p.events


def sitemap_countries(raw: bytes) -> list[str]:
    """Every country page the sitemap links, in order, each once."""
    out: list[str] = []
    for kind, value in events(raw):
        if kind == "a":
            page = page_of(value)
            if page and COUNTRY_PAGE.match(page) and page not in out:
                out.append(page)
    return out


def page_links(raw: bytes, page_name: str = "") -> list[str]:
    """Every page of the site a page links, in order, each once, itself left out."""
    out: list[str] = []
    for kind, value in events(raw):
        if kind == "a":
            page = page_of(value, page_url(page_name) if page_name else BASE)
            if page and page != page_name and page not in out:
                out.append(page)
    return out


def subnational_links(raw: bytes, page_name: str = "") -> list[tuple[str, str]]:
    """``[(page, label)]`` linked under a country page's *Subnational flags* heading.

    The labels (``3 Regions``, ``10 Provinces``) stand in one cell and the links in the next, in the
    same order, so they are paired by position; a label left over or missing is left empty.
    """
    labels: list[str] = []
    pages: list[str] = []
    inside = False
    for kind, value in events(raw):
        if kind == "text":
            if SUBNATIONAL.search(value):
                inside = True
                continue
            if inside and SECTION_END.search(value):
                break
            if inside:
                labels.append(value)
        elif kind == "a" and inside:
            page = page_of(value, page_url(page_name) if page_name else BASE)
            if page and not NOT_A_LIST.search(page) and page not in pages:
                pages.append(page)
    return [(p, labels[n] if n < len(labels) and len(labels) == len(pages) else "")
            for n, p in enumerate(pages)]


def sections(raw: bytes, page: str) -> list[dict]:
    """A list page's pictures as text: each content image's URL under the last label above it."""
    out: list[dict] = []
    label = ""
    for kind, value in events(raw):
        if kind == "text":
            if SECTION_END.search(value):
                break
            label = value
        elif kind == "img" and not LAYOUT_IMAGE.search(value.strip()):
            out.append({"page": page, "n": str(len(out) + 1), "label": label,
                        "image_url": urljoin(page_url(page), value.strip())})
    return out


def heading(text: str) -> str:
    """The page's first line of text that is not the site's name: the country, as the page writes it."""
    for line in text.splitlines():
        line = line.strip()
        if line and line.lower() != "vexilla mundi":
            return line[:120]
    return ""


# ---------------------------------------------------------------------------- the store

@dataclass
class Store:
    root: Path = ROOT
    rows: dict[str, dict] = field(default_factory=dict)

    @classmethod
    def open(cls, root: Path = ROOT) -> "Store":
        root = Path(root)
        return cls(root, {r["page"]: {c: r.get(c, "") for c in COLUMNS} for r in fotw.read_rows(root / INDEX)})

    def path(self, page: str, suffix: str) -> Path:
        return self.root / PAGES / f"{file_stem(page)}{suffix}"

    def held(self, page: str) -> bool:
        row = self.rows.get(page)
        return bool(row) and (row.get("http_status") in ("404", "410") or
                              (row.get("http_status") == "200" and self.path(page, ".html").exists()))

    def raw(self, page: str) -> bytes | None:
        row = self.rows.get(page)
        if not row or row.get("http_status") != "200":
            return None
        try:
            return self.path(page, ".html").read_bytes()
        except OSError:
            return None

    def text(self, page: str) -> str:
        try:
            return self.path(page, ".txt").read_text(encoding="utf-8")
        except OSError:
            return ""

    def put(self, row: dict, raw: bytes | None = None, text: str = "") -> None:
        """Store one page and its row. Where the page was stored with other bytes - it changed, or the site
        no longer serves it - the old bytes and text go to `superseded/` first, under their hash."""
        old = self.rows.get(row["page"])
        if old and old.get("sha16") and old["sha16"] != row.get("sha16", ""):
            self._supersede(old)
        if raw is not None:
            html = self.path(row["page"], ".html")
            html.parent.mkdir(parents=True, exist_ok=True)
            html.write_bytes(raw)
            self.path(row["page"], ".txt").write_text(text, encoding="utf-8", newline="\n")
        self.rows[row["page"]] = row
        self.save()

    def _supersede(self, old: dict) -> None:
        target = self.root / SUPERSEDED_DIR
        target.mkdir(parents=True, exist_ok=True)
        for suffix in (".html", ".txt"):
            src = self.path(old["page"], suffix)
            if src.exists():
                src.replace(target / f"{old['sha16']}{suffix}")
        fotw.write_rows(self.root / SUPERSEDED, COLUMNS, fotw.read_rows(self.root / SUPERSEDED) + [old])

    def save(self) -> None:
        order = {k: n for n, k in enumerate(KINDS)}
        fotw.write_rows(self.root / INDEX, COLUMNS,
                        sorted(self.rows.values(), key=lambda r: (order.get(r["kind"], 9), r["page"])))


def cite(row: dict) -> str:
    return f"web:{row['sha16']}" if row.get("sha16") else ""


def load_web(sha: str, root: Path | None = None) -> dict | None:
    """The stored page whose bytes hash to `sha` - the record shape `src.snapshot.load_web` returns."""
    root = ROOT if root is None else Path(root)
    store = Store.open(root)
    for row in store.rows.values():
        if row.get("sha16") == sha and row.get("http_status") == "200":
            try:
                if fotw.sha16(store.path(row["page"], ".html").read_bytes()) != sha:
                    return None
            except OSError:
                return None
            return {"sha": sha, "url": row["url"], "title": row.get("title", ""), "text": store.text(row["page"]),
                    "fetched": row.get("fetched", ""), "source": "vexilla", "page": row["page"],
                    "iso3": row.get("iso3", "")}
    for row in fotw.read_rows(root / SUPERSEDED):
        if row.get("sha16") == sha:
            base = root / SUPERSEDED_DIR / sha
            try:
                if fotw.sha16(base.with_suffix(".html").read_bytes()) != sha:
                    return None
                text = base.with_suffix(".txt").read_text(encoding="utf-8")
            except OSError:
                return None
            return {"sha": sha, "url": row.get("url", ""), "title": row.get("title", ""), "text": text,
                    "fetched": row.get("fetched", ""), "source": "vexilla", "page": row.get("page", ""),
                    "iso3": row.get("iso3", "")}
    return None


# ---------------------------------------------------------------------------- the network

BOT_CHECK = re.compile(r"captcha|cf-chl|challenge-platform|proof[- ]of[- ]work|are you a robot", re.I)
REFUSAL_STATUSES = (403, 429)


class BotCheck(RuntimeError):
    """The site answered with a challenge: stop, never work around it."""


class Refused(RuntimeError):
    """The site refused the request (HTTP 403 or 429): stop at once, never retry past it."""


class CapReached(RuntimeError):
    """The run's cap on requests is spent: a clean stop, and the same command resumes."""


class Polite(fotw.Polite):
    """`src.fotw.Polite`, reading Vexilla Mundi's robots.txt: one request at a time, the project's
    User-Agent, at most `cap` requests in the run, and a refusal or a bot check a hard stop."""

    def __init__(self, *args, cap: int | None = None, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.cap = cap                                # the most requests this run may make, or None

    def get(self, url: str, headers: dict | None = None):
        """A response, retried with `src.fotw`'s backoff on a 5xx or a connection error only. The cap is
        looked at before every request, a retry included; a 403, a 429 or a bot check ends the run."""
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
            status = getattr(response, "status_code", None)
            if status in REFUSAL_STATUSES:
                raise Refused(f"{url} answered {status} - stopping; never retried, rerun later")
            if response is not None and is_challenge(response):
                raise BotCheck(f"{url} answered {status} with a bot check - stopping; never worked around")
            if response is not None and not 500 <= status < 600:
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
        parser = RobotFileParser()
        if response.status_code == 200:
            parser.parse(response.text.splitlines())
        elif response.status_code in (401, 403) or response.status_code >= 500:
            parser.disallow_all = True
        else:
            parser.allow_all = True
        self.robots = parser
        if not parser.can_fetch(self.agent, page_url(SITEMAP)):
            raise PermissionError(f"{ROBOTS} disallows the sitemap for this User-Agent - stopping")
        crawl = parser.crawl_delay(self.agent)
        if crawl and float(crawl) > self.delay:
            self.delay = float(crawl)
        self.log(f"robots.txt allows the site; Crawl-delay {crawl or 'none'}; requesting every {self.delay:g} s")


def is_challenge(response) -> bool:
    """Is this answer a bot check's page rather than what was asked for?"""
    body = (getattr(response, "content", b"") or b"")[:20000]
    return bool(BOT_CHECK.search(body.decode("latin-1")))


def fetch_page(net, store: Store, page: str, kind: str, linked_from: str = "", label: str = "",
               refresh: bool = False, health=None, now=fotw._now) -> bytes | None:
    if store.held(page) and not refresh:
        return store.raw(page)
    url = page_url(page)
    if not net.allowed(url):
        net.log(f"  robots.txt disallows {url} - skipped")
        return None
    try:
        response = net.get(url)
    except (BotCheck, Refused, CapReached):               # the run's stops: never a page's failure
        raise
    except Exception as exc:                              # noqa: BLE001 - recorded, and the run goes on
        net.log(f"  failed {url}: {type(exc).__name__}: {exc}")
        if health:
            health.failed(url)
        return None
    base = {"url": url, "page": page, "kind": kind, "linked_from": linked_from, "label": label,
            "iso3": "", "mapped_by": BY_NONE, "fetched": now(), "http_status": str(response.status_code)}
    if response.status_code in (404, 410):
        net.log(f"  {response.status_code} {url}")
        store.put({**base, "title": "", "heading": "", "sha16": "", "bytes": ""})
        return None
    if response.status_code != 200:
        net.log(f"  {response.status_code} {url}")
        if health:
            health.failed(url)
        return None
    raw = response.content
    if BOT_CHECK.search(raw[:20000].decode("latin-1")):
        raise BotCheck(f"{url} answered with a bot check - stopping; never worked around")
    title, text = fotw.page_text(raw)
    store.put({**base, "title": title, "heading": heading(text), "sha16": fotw.sha16(raw),
               "bytes": str(len(raw))}, raw, text)
    if health:
        health.ok()
    return raw


@dataclass(frozen=True)
class Planned:
    """One page the planning names, held or not: the kind its row takes, the rule that named it
    (:data:`GROUPS`), the stored page that links it and the label beside the link."""
    page: str
    kind: str
    group: str
    linked_from: str = ""
    label: str = ""


def plan(store: Store) -> list[Planned]:
    """Every page the rules reach from the pages already stored, in the order a fetch asks for them, each
    once under the first rule that names it. Offline: a page the store lacks is named, never read, so what
    it links in turn is planned only once it is stored.

    The sitemap names the country pages; a country page its lists (*Subnational flags*) and its
    ``_cities``, ``_history`` and ``_maritime`` pages; a list page the pages it is continued on and the flag
    pages the sitemap does not list (``adjacent``), whose own lists follow; a page of a wider kind the pages
    of its kind it is continued on. Last, what the sitemap links that nothing above named: a page of a wider
    kind by its suffix, else ``other``. The site's frame (:data:`NAVIGATION`) is never a page to fetch.
    """
    out: dict[str, Planned] = {}
    order: list[str] = []

    def name(page: str, kind: str, group: str, linked_from: str = "", label: str = "") -> None:
        if page not in out:
            out[page] = Planned(page, kind, group, linked_from, label)
            order.append(page)

    def wider(links: list[str], linked_from: str, only: str = "") -> None:
        for page in links:
            for key, shape in ALSO_PAGE.items():
                if shape.search(page) and only in ("", key):
                    name(page, ALSO[key], key, linked_from)

    name(SITEMAP, KIND_SITEMAP, GROUP_FETCH)
    done, leftovers = 0, False
    while done < len(order) or not leftovers:
        if done == len(order):                            # what the sitemap links that no rule above named
            leftovers = True
            links = page_links(store.raw(SITEMAP) or b"", SITEMAP)
            wider(links, SITEMAP)
            for page in links:
                if not NAVIGATION.search(page) and not COUNTRY_PAGE.match(page):
                    name(page, KIND_OTHER, "other", SITEMAP)
            continue
        here = out[order[done]]
        done += 1
        raw = store.raw(here.page)
        if raw is None:
            continue
        if here.kind == KIND_SITEMAP:
            for page in sitemap_countries(raw):
                name(page, KIND_COUNTRY, GROUP_FETCH, SITEMAP)
        elif here.kind == KIND_COUNTRY:
            for page, label in subnational_links(raw, here.page):
                name(page, KIND_LIST, here.group, here.page, label)
            wider(page_links(raw, here.page), here.page)
        elif here.kind == KIND_LIST:
            for page in page_links(raw, here.page):
                if COUNTRY_PAGE.match(page):
                    name(page, KIND_COUNTRY, GROUP_ADJACENT, here.page)
                elif not NAVIGATION.search(page) and not NOT_A_LIST.search(page):
                    name(page, KIND_LIST, GROUP_ADJACENT, here.page)
        elif here.group in ALSO_PAGE:
            wider(page_links(raw, here.page), here.page, only=here.group)
    return [out[page] for page in order]


def chosen(adjacent: bool = False, also=()) -> tuple[str, ...]:
    """The groups a command asks for: the chain always, the rest by name."""
    unknown = sorted(set(also) - set(ALSO))
    if unknown:
        raise ValueError(f"not a kind --also knows: {', '.join(unknown)} (one of {', '.join(ALSO)})")
    return (GROUP_FETCH,) + ((GROUP_ADJACENT,) if adjacent else ()) + tuple(k for k in ALSO if k in also)


def waiting(store: Store, planned: list[Planned], groups=GROUPS) -> list[Planned]:
    """The planned pages of `groups` the store lacks. A page the site answered 404 for is answered."""
    return [p for p in planned if p.group in groups and not store.held(p.page)]


def duration(seconds: float) -> str:
    return f"{seconds / 3600:.1f} h" if seconds >= 5400 else f"{seconds / 60:.1f} min" if seconds >= 90 \
        else f"{seconds:.0f} s"


def plan_report(store: Store, planned: list[Planned], groups=(GROUP_FETCH,), pause: float = DELAY_SECONDS,
                cap: int | None = None) -> str:
    """What the planning names and what of it waits, by group and kind, and what the command naming
    `groups` would ask for: one request a waiting page, and robots.txt once a run."""
    lines = [f"{len(planned)} pages planned from the {sum(1 for r in store.rows.values() if r.get('http_status') == '200')} "
             f"pages stored in {store.root.as_posix()}"]
    flags = {GROUP_FETCH: "--fetch", GROUP_ADJACENT: "--adjacent", **{k: f"--also {k}" for k in ALSO}}
    for group in GROUPS:
        rows = [p for p in planned if p.group == group]
        wait = waiting(store, rows, (group,))
        kinds = Counter(p.kind for p in rows)
        wait_kinds = Counter(p.kind for p in wait)
        detail = ", ".join(f"{kinds[k]} {k} ({wait_kinds[k]} wait)" for k in KINDS if kinds[k]) or "none"
        lines.append(f"  {'x' if group in groups else '-'} {group:9} {flags[group]:16} {len(wait):5d} wait of "
                     f"{len(rows)}: {detail}")
    wait = waiting(store, planned, groups)
    lines.append(f"  x asked for by this command; - left out. A page a waiting page links is planned once it is stored.")
    if not wait:
        lines.append("this command would request nothing: no planned page of its groups waits.")
        return "\n".join(lines)
    requests = len(wait) + 1
    lines.append(f"this command would request {len(wait)} pages and robots.txt: {requests} requests, about "
                 f"{duration(requests * pause)} at {pause:g} s a request.")
    if cap:
        runs = -(-len(wait) // max(cap - 1, 1))
        lines.append(f"at --max-requests {cap}: {runs} run{'s' if runs != 1 else ''} (robots.txt is asked first "
                     f"in each).")
    return "\n".join(lines)


def write_plan(store: Store, planned: list[Planned]) -> Path:
    """`plan.tsv`: every planned page with its rule and whether the store holds it."""
    rows = [{"page": p.page, "kind": p.kind, "group": p.group, "linked_from": p.linked_from, "label": p.label,
             "state": HELD if store.held(p.page) else WAITS} for p in planned]
    fotw.write_rows(store.root / PLAN, PLAN_COLUMNS, rows)
    return store.root / PLAN


def fetch(store: Store, net, refresh: bool = False, log=print, adjacent: bool = False, also=()) -> Counter:
    """Sitemap, then every country page, then each one's subnational lists - and, where asked for, the
    pages the stored list pages link and the wider kinds (:func:`plan`). A page stored in the run is read
    in the run: the plan is drawn again until it names nothing the run has not asked for. Resumable."""
    groups = chosen(adjacent, also)
    health = fotw.Health(log=log)
    asked: dict[str, bool] = {}                           # page -> was it held before this run asked
    try:
        while True:
            todo = [p for p in plan(store) if p.group in groups and p.page not in asked
                    and (refresh or not store.held(p.page))]
            if not todo:
                break
            kinds = Counter(p.kind for p in todo)
            log(f"{len(todo)} planned pages to request: " + ", ".join(f"{kinds[k]} {k}" for k in KINDS if kinds[k]))
            for n, p in enumerate(todo, 1):
                asked[p.page] = store.held(p.page)
                fetch_page(net, store, p.page, p.kind, p.linked_from, p.label, refresh=refresh, health=health)
                if n % 25 == 0:
                    log(f"  {n}/{len(todo)} pages; {net.requests} requests")
            if store.raw(SITEMAP) is None:
                raise RuntimeError("no sitemap - nothing to plan from")
    finally:
        write_sections(store)
    counts: Counter = Counter()
    for p in plan(store):
        if p.group in groups and p.kind != KIND_SITEMAP:
            what = {KIND_COUNTRY: "country", KIND_LIST: "list"}.get(p.kind, p.kind)
            got = store.raw(p.page) is not None
            counts[f"{what}-fetched" if got and asked.get(p.page) is False else f"{what}-held" if got
                   else f"{what}-missing"] += 1
    return counts


def write_sections(store: Store) -> int:
    rows: list[dict] = []
    for page, row in sorted(store.rows.items()):
        if row["kind"] == KIND_LIST:
            raw = store.raw(page)
            if raw:
                rows += sections(raw, page)
    fotw.write_rows(store.root / SECTIONS, SECTION_COLUMNS, rows)
    return len(rows)


# ---------------------------------------------------------------------------- the joins

def pages_in_wikitext(text: str) -> list[str]:
    out: list[str] = []
    for m in VEXILLA_URL.finditer(text or ""):
        page = m.group(1).lower()
        if PAGE_NAME.match(page) and page not in out:
            out.append(page)
    return out


def own_wikipedia_pages(mirror: Path) -> list[dict]:
    """The stored pages that are one region's own, at either level: its articles and the flag or arms
    pages filed under it alone (`src.fotw.OWN_FOLLOWUP_KINDS`); a page filed under two scopes is nobody's."""
    scopes: dict[str, set[str]] = defaultdict(set)
    rows: list[dict] = []
    for name, col in (("index.tsv", "code"), ("followup_index.tsv", "scope")):
        for r in fotw.read_rows(mirror / name):
            f = r.get("file", "")
            if not f:
                continue
            codes = (r.get(col) or "").split()
            scopes[f].update(codes)
            if name == "index.tsv" or (r.get("kind") in fotw.OWN_FOLLOWUP_KINDS and len(codes) == 1):
                rows.append({**r, "code": codes[0] if codes else ""})
    seen, out = set(), []
    for r in rows:
        if r["code"] and scopes[r["file"]] == {r["code"]} and (r["code"], r["file"]) not in seen:
            seen.add((r["code"], r["file"]))
            out.append(r)
    return out


def wikipedia_citations(mirror: Path | None = None) -> list[dict]:
    """``[{code, page, cite}]``: every Vexilla Mundi page a region's own stored Wikipedia page cites."""
    import json

    mirror = datasets.resolve(mirror or "data/wikipedia")
    out = []
    for r in own_wikipedia_pages(mirror):
        try:
            text = json.loads((mirror / r["file"]).read_text(encoding="utf-8")).get("wikitext", "")
        except (OSError, ValueError):
            continue
        if "vexilla-mundi" not in text.lower():
            continue
        for page in pages_in_wikitext(text):
            out.append({"code": r["code"], "page": page,
                        "cite": f"wiki:{r.get('wiki', '')}:{r.get('pageid', '')}@{r.get('revid', '')}"})
    return out


def read_links(path: Path | None, store: Store) -> tuple[list[dict], list[str]]:
    """A reader's rows, usable ones only; a row whose page is unknown or whose quote is not on it is a problem."""
    path = LINKS if path is None else Path(path)
    rows, problems = [], []
    for n, r in enumerate(fotw.read_rows(path), 2):
        if r.get("confidence") not in USABLE:
            continue
        page = (r.get("page") or "").strip().lower()
        if page not in store.rows:
            problems.append(f"{path}:{n}: {page!r} is not a stored page")
        elif not fotw.quote_on_page(r.get("evidence", ""), store.text(page), store.rows[page].get("title", "")):
            problems.append(f"{path}:{n}: the evidence is not on {page}")
        else:
            rows.append({**r, "page": page})
    return rows, problems


def derive_joins(store: Store, citations: list[dict], regions=None, links: list[dict] | None = None
                 ) -> dict[str, tuple[str, str, str]]:
    """``page -> (iso3, via, evidence)`` for every stored page; iso3 empty where nothing or a conflict answers."""
    from .notedata import country_of

    regions = regions or fotw.Regions()
    answers: dict[str, dict[str, set[tuple[str, str]]]] = defaultdict(lambda: defaultdict(set))
    for c in citations:
        if c["page"] in store.rows:
            answers[c["page"]][BY_WIKIPEDIA].add((country_of(c["code"]), f"{c['code']} {c['cite']}"))
    for page, row in store.rows.items():
        if row["kind"] == KIND_SITEMAP:
            continue
        isos = _iso_in(store.text(page))
        reached = {country_of(regions.iso_to_code[i]) for i in isos if i in regions.iso_to_code}
        if len(reached) == 1:
            answers[page][BY_ISO].add((reached.pop(), " ".join(sorted(isos))))
    # The site's own links: a country page and the lists it links share a country. A list continued on
    # a further page is linked by the list before it: the chain is followed up to the page it starts at.
    def chain_start(page: str) -> str:
        seen = {page}
        parent = store.rows[page].get("linked_from", "")
        while parent in store.rows and parent not in seen and \
                store.rows[parent]["kind"] not in (KIND_SITEMAP, KIND_COUNTRY):
            seen.add(parent)
            parent = store.rows[parent].get("linked_from", "")
        return parent

    children = defaultdict(list)
    for page, row in store.rows.items():
        if row["kind"] not in (KIND_SITEMAP, KIND_COUNTRY) and row.get("linked_from"):
            children[chain_start(page)].append(page)

    def direct(page):
        found = set()
        for how in (BY_WIKIPEDIA, BY_ISO):
            found |= {iso for iso, _ in answers[page].get(how, ())}
        return found

    for parent, kids in children.items():
        for kid in kids:
            through = store.rows[kid]["linked_from"]
            for iso in direct(parent):
                answers[kid][BY_COUNTRY_PAGE].add((iso, f"linked from {parent}" if through == parent
                                                   else f"linked from {parent} through {through}"))
            for iso in direct(kid):
                answers[parent][BY_COUNTRY_PAGE].add((iso, f"links {kid}"))
    out: dict[str, tuple[str, str, str]] = {}
    for page, row in store.rows.items():
        if row["kind"] == KIND_SITEMAP:
            continue
        given = {how: vals for how, vals in answers[page].items() if vals}
        isos = {iso for vals in given.values() for iso, _ in vals}
        if len(isos) > 1:
            out[page] = ("", CONFLICT, "; ".join(f"{how}: {iso} ({ev})" for how, vals in sorted(given.items())
                                                 for iso, ev in sorted(vals)))
        elif isos:
            how = next(h for h in (BY_WIKIPEDIA, BY_ISO, BY_COUNTRY_PAGE) if h in given)
            out[page] = (isos.pop(), how, "; ".join(ev for _, ev in sorted(given[how])))
        else:
            out[page] = ("", BY_NONE, "")
    for link in links or ():
        page = link["page"]
        if out.get(page, ("", BY_NONE, ""))[1] == BY_NONE:
            out[page] = (country_of(link["code"]), BY_READING, f"{link.get('reader', '')}: {link.get('evidence', '')}")
    return out


ISO_TEXT = re.compile(r"\bISO[ -]?3166(?:-2)?\s*(?:[Cc]ode)?\s*[:=]?\s*\(?([A-Z]{2}-[A-Z0-9]{1,3})\b")


def _iso_in(text: str) -> set[str]:
    from . import iso3166_2

    return {iso3166_2.current(c) for c in ISO_TEXT.findall(text or "")}


def remap(store: Store, citations=None, regions=None, links_path: Path | None = None, log=print) -> Counter:
    if citations is None:
        citations = wikipedia_citations()
    if regions is None:
        regions = fotw.load_regions()
    links, problems = read_links(links_path, store)
    if problems:
        raise SystemExit("vexilla_links.tsv refused:\n  " + "\n  ".join(problems))
    joins = derive_joins(store, citations, regions, links)
    rows = []
    for page, (iso3, via, evidence) in sorted(joins.items()):
        store.rows[page]["iso3"], store.rows[page]["mapped_by"] = iso3, via
        rows.append({"page": page, "iso3": iso3, "via": via, "evidence": evidence})
    store.save()
    fotw.write_rows(store.root / JOINS, JOIN_COLUMNS, rows)
    unjoined = [{"page": p, "kind": r["kind"], "heading": r.get("heading", ""), "url": r["url"], "cite": cite(r)}
                for p, r in sorted(store.rows.items())
                if r["kind"] != KIND_SITEMAP and r.get("http_status") == "200" and not r.get("iso3")]
    fotw.write_rows(store.root / UNJOINED, UNJOINED_COLUMNS, unjoined)
    return Counter(r["via"] for r in rows)


# ---------------------------------------------------------------------------- reading

def pages_for(code: str, store: Store) -> list[dict]:
    """A code's stored pages: its country's country page and lists, joined on codes. A level-1 code gets
    its country's lists, never a section picked by its label - that is the reader's job."""
    from .notedata import country_of

    country = country_of(code)
    rows = [r for r in store.rows.values() if r.get("iso3") == country and r.get("http_status") == "200"]
    return sorted(rows, key=lambda r: (r["kind"] != KIND_COUNTRY, r["page"]))


def read(code: str, store: Store) -> str:
    out = []
    for r in pages_for(code, store):
        out.append(f"== {r['page']} ({r['kind']}{', ' + r['label'] if r.get('label') else ''}) "
                   f"{cite(r)} {r['url']} joined {r['mapped_by']}\n{store.text(r['page']).strip()}")
    return "\n\n".join(out) or f"{code}: no stored Vexilla Mundi page joined to its country"


def status(store: Store) -> str:
    rows = list(store.rows.values())
    by = Counter((r["kind"], r.get("http_status", "")) for r in rows)
    mapped = Counter((r["kind"], r.get("mapped_by", "")) for r in rows if r["kind"] != KIND_SITEMAP)
    lines = [f"{len(rows)} pages in {store.root.as_posix()}"]
    lines += [f"  {n:5d} {k} http {s}" for (k, s), n in sorted(by.items())]
    lines += [f"  {n:5d} {k} joined by {m}" for (k, m), n in sorted(mapped.items())]
    countries = {r["iso3"] for r in rows if r.get("iso3")}
    lines.append(f"  {len(countries)} countries reached by a join")
    return "\n".join(lines)


def waiting_line(store: Store) -> str:
    """What the planning names and the store lacks, in a line, by the rule that names it."""
    planned = plan(store)
    counts = {group: len(waiting(store, planned, (group,))) for group in GROUPS}
    return (f"  {counts[GROUP_FETCH]} planned pages wait; {counts[GROUP_ADJACENT]} more that the stored list pages "
            f"link (--adjacent); off unless named (--also): "
            + ", ".join(f"{counts[k]} {k}" for k in ALSO) + "; --plan sizes a run")


def run_fetch(args, store: Store, log, net=None) -> int:
    """The fetch, ended as the site or the cap ends it: 0 done or the cap spent, 3 the site struggling,
    4 a refusal (robots.txt, 403, 429), 5 a bot check. The joins are derived again whatever ended it."""
    groups = chosen(args.adjacent, args.also)
    net = net or Polite(delay=args.pause, log=log, cap=args.max_requests)
    code = 0
    try:
        net.check_robots()
        counts = fetch(store, net, args.refresh, log, args.adjacent, args.also)
        log(f"fetch done: {dict(counts)}; {net.requests} requests")
    except CapReached as stop:
        log(f"{stop}: {len(waiting(store, plan(store), groups))} planned pages wait beyond the cap - the same "
            f"command resumes")
    except (Refused, PermissionError) as exc:
        log(str(exc))
        code = 4
    except BotCheck as exc:
        log(str(exc))
        code = 5
    except fotw.SiteStruggling as exc:
        log(str(exc))
        code = 3
    finally:
        print(f"joins: {dict(remap(store))}")
        log(f"{sum(1 for r in store.rows.values() if r.get('http_status') == '200')} pages stored; "
            f"this run: {net.requests} requests.")
    return code


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.vexilla", description=__doc__.split("\n\n")[0])
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--plan", action="store_true",
                    help="offline: what the stored pages name and the store lacks, and what a fetch would ask for")
    ap.add_argument("--write-plan", action="store_true", help=f"with --plan: write {PLAN} into the store")
    ap.add_argument("--adjacent", action="store_true",
                    help="with --fetch or --plan: also the pages the stored list pages link")
    ap.add_argument("--also", nargs="+", default=[], choices=tuple(ALSO), metavar="KIND",
                    help=f"with --fetch or --plan: also these wider kinds ({', '.join(ALSO)})")
    ap.add_argument("--pause", type=float, default=DELAY_SECONDS, metavar="SECONDS",
                    help="the least time between two requests (default: %(default)g; robots.txt's Crawl-delay if longer)")
    ap.add_argument("--max-requests", type=int, default=None, metavar="N",
                    help="stop cleanly once N requests are made; the same command resumes")
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--remap", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--read", metavar="CODE")
    ap.add_argument("--root", type=datasets.resolve, default=ROOT)
    args = ap.parse_args(argv)
    if args.write_plan and not args.plan:
        ap.error("--write-plan goes with --plan")
    if (args.adjacent or args.also) and not (args.fetch or args.plan):
        ap.error("--adjacent and --also go with --fetch or --plan")
    sys.stdout.reconfigure(encoding="utf-8")
    store = Store.open(args.root)
    code = 0
    if args.plan:
        planned = plan(store)
        print(plan_report(store, planned, chosen(args.adjacent, args.also), args.pause, args.max_requests))
        if args.write_plan:
            print(f"wrote {write_plan(store, planned)}")
    if args.fetch:
        from . import hotw

        try:
            lock = hotw._lock(args.root)
        except hotw.Locked as exc:                        # said, not logged: nothing was requested or written
            print(str(exc), file=sys.stderr)
            return 6
        logfile = open(args.root / LOG, "a", encoding="utf-8")

        def log(msg):
            line = f"{fotw._now()} {msg}"
            print(line, flush=True)
            logfile.write(line + "\n")
            logfile.flush()
            if lock.exists():
                os.utime(lock)                            # a live run keeps its lock fresh

        try:
            code = run_fetch(args, store, log)
        finally:
            lock.unlink(missing_ok=True)
            logfile.close()
    elif args.remap:
        counts = remap(store)
        print(f"joins: {dict(counts)}")
    if args.read:
        print(read(args.read.strip(), store))
    if args.status or not (args.fetch or args.remap or args.read or args.plan):
        print(status(store))
        print(waiting_line(store))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
