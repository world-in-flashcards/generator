"""A dead or failing government site's page or file, as the Internet Archive's Wayback Machine archived it.

Approved 2026-10-18 by Jens Nordmark (@nordmarj) as one of three bulk sources for flags and emblems:
**a dead or failing government site's page or file as archived, cited by its snapshot URL and
timestamp; the no-social-media rule holds for archived copies too**::

    uv run python -m src.wayback --find      # the targets, the dead FOTW-cited sites, and each one's latest capture (CDX)
    uv run python -m src.wayback --fetch     # each capture, raw (`id_`); a page's emblem and flag pictures; resumable
    uv run python -m src.wayback --plan      # offline: what --find and --fetch would ask for now
    uv run python -m src.wayback --status

``--find`` and ``--fetch`` take ``--pause SECONDS`` (the least time between two requests to the archive)
and ``--max-requests N`` (a cap on the run, every request counted - the archive's, and the probes of live
sites: the run stops cleanly once N are made, and the same command resumes). The last line of a run is
``this run: N requests.`` ``--plan`` and ``--status`` open nothing for writing and ask nothing.

The targets
-----------

- ``gov-index``: every file in `data/government_store/index.tsv` whose last fetch failed - a timeout, a
  TLS failure, a 5xx, a dead host, a 404 - never one ``robots-disallowed``;
- ``retry``: the pages, files and dead hosts of a retry report (``--retry-report``, a
  ``retry_result.json``);
- ``fotw``: the government sites a region's own Flags of the World page links, where the site no longer
  answers (probed once: no connection, or a 5xx home page) - for the regions whose flag or emblem is
  undecided or only provisionally ruled, or, with ``--every-region`` (off unless given: it probes many
  more live sites), for every live card;
- ``host``: the home page of every target's host, and its ``identity`` pages - pages its archived home
  page links under a word for logo, emblem, symbols or identity, or whose archived URL says so (a CDX
  prefix query, :data:`IDENTITY_PATH`).

**Refused, archived or not** (``refused``): a social-media URL (`src.government.social_host`), a Turkish
governorship file under ``/kurumlar`` or any URL the live site's robots.txt disallowed when it was
asked (the index's ``robots-disallowed``), and anything after a bot check, which stops the run. **A
refusal is sticky** (:func:`standing_refusals`, :func:`hold_refused`): a target once ``refused`` for
robots stays refused and refuses its URLs on every later run, with or without the report that first
said so; a refused home page refuses its whole site (``www.`` folded); and the refusals are applied
before any archive request. A copy fetched before its refusal was known stays refused:
thiqar.gov.iq's page, fetched from the archive on 2026-10-18, has a refused row that is never reopened.

The method
----------

The CDX API gives each URL's latest captures with status 200 (``limit=-5``, the newest last); the
newest is fetched with ``id_`` - ``https://web.archive.org/web/<timestamp>id_/<url>`` (:func:`id_url`) -
so the original bytes come back without the Wayback banner. A page is stored through `src.snapshot`
(``web:<sha16>``, its URL the capture's), a picture through `src.government.fetch_file` into
`data/government_store/` with the capture URL as its source and the archived page as its page. **Which
unit and role a picture suggests comes from the page's own text** - the picture's ``alt`` and
``title``, the text just before it, or its being the site's header logo (inside a link to the home
page) - **never from its filename**; a picture with none of these is not fetched.

`data/wayback/`: ``targets.tsv`` (:data:`TARGET_COLUMNS`), ``images.tsv`` (:data:`IMAGE_COLUMNS`),
``cdx.jsonl`` (every CDX answer, so a rerun asks nothing twice), ``probe.jsonl``, ``fetch.log``. One
request at a time to web.archive.org, :data:`DELAY_SECONDS` apart or ``--pause`` (its robots.txt was a 404
on 2026-10-18: nothing disallowed), through `src.government.Hosts` (:class:`Paced`).

What ends a run, and what waits
-------------------------------

**The archive's refusal stops the run at once** (:class:`Stop`): its robots.txt disallowing the request or
not served, an HTTP 403 or 429 from it (exit 4, never retried), a bot check (exit 5), or three requests in
a row it would not answer (exit 3). A cap spent is a clean stop (exit 0). The target being handled goes
back to waiting and everything finished is saved, so the same command resumes - except after a **403 for
that target's own lookup or capture**, which the archive also answers for a URL it excludes: the target is
marked ``error`` with a note saying so, and the rerun goes on past it. A 429 marks nothing.

A target waits a lookup while its status is empty, and a capture waits a fetch while it is ``found``.
``no-capture``, ``refused``, ``archived`` and ``error`` are answers: none is asked again, except an
``error`` under ``--retry-errors`` (off unless given), where one with no capture is looked up again by
``--find`` and one with a capture is fetched again by ``--fetch``. ``--plan`` counts, offline, the lookups,
the captures and the sites not yet probed, the requests they take for certain, and the most they could
lead to (a dead site's home page, its identity pages, a page's pictures: :data:`IDENTITY_PAGES_PER_HOST`,
:data:`IMAGES_PER_PAGE`).
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, urljoin, urlparse

from . import fotw, government
from . import datasets

ROOT = datasets.path("wayback")
ARCHIVE = "https://web.archive.org"
CDX = ARCHIVE + "/cdx/search/cdx"
TARGETS = "targets.tsv"
TARGET_COLUMNS = ("target", "kind", "code", "role", "origin", "parent", "status", "timestamp",
                  "capture_url", "cite", "note")
IMAGES = "images.tsv"
IMAGE_COLUMNS = ("code", "role", "evidence", "original_url", "timestamp", "capture_url", "page_capture",
                 "page_cite", "store_status", "sha", "file")
CDX_CACHE = "cdx.jsonl"
PROBE_CACHE = "probe.jsonl"
LOG = "fetch.log"

DELAY_SECONDS = 3.0
CDX_LIMIT = 5
IDENTITY_PAGES_PER_HOST = 5
IMAGES_PER_PAGE = 8

KIND_PAGE, KIND_FILE, KIND_HOST, KIND_IDENTITY = "page", "file", "host", "identity"
FOUND, ARCHIVED, NO_CAPTURE, REFUSED, ERROR = "found", "archived", "no-capture", "refused", "error"
STATUSES = (FOUND, ARCHIVED, NO_CAPTURE, REFUSED, ERROR)
FAILED = re.compile(r"^(?:error|http-(?:404|410|5\d\d))$")

# Never fetched, archived or not: the Turkish governorships' `/kurumlar` file tree, which their robots.txt
# bars this tool from (a person downloads those files by hand).
KURUMLAR = re.compile(r"(?:^|\.)gov\.tr$")
IDENTITY_WORD = re.compile(
    r"logo|emblem|insignia|symbol|simbol|s[ií]mbolos?|identity|identit[eé]|kimlik|simge|amblem|arma|"
    r"armoiries|blason|drapeau|bandera|bandeira|escudo|bendera|lambang|coat of arms|flag|seal|crest|"
    r"герб|флаг|символ|شعار|علم|旗|徽", re.I)
IDENTITY_PATH = r".*(logo|emblem|symbol|simbol|identit|kimlik|simge|amblem|armoiries|blason|escudo|lambang|insignia).*"
LOGO_WORD = re.compile(r"\blogo(?:type|tipo|s)?\b|\bcrest\b|\bblason\b|\bsimge\b|\blambang\b|\bamblem\b|"
                       r"\bescudo\b|\barmoiries\b|شعار|\bгерб\b", re.I)
# Flag words `src.commons.FLAG_WORD` lacks, in languages government sites write in.
FLAG_EXTRA = re.compile(r"\b(?:bendera|bandila|watawat|flamur[i]?|drapo|bratach)\b", re.I)
BOT_CHECK = re.compile(rb"captcha|cf-chl|challenge-platform|proof[- ]of[- ]work", re.I)
# A host whose name says it is a government's (the FOTW link's own host; a heuristic for choosing
# what to probe, never a join): gov, gob, gouv, go, govt ... as a label, and the regional words.
GOV_HOST = re.compile(
    r"(?:^|\.)(?:gov|gob|gouv|govt|go|gv|gub|guv|gc|admin|gos|government)\.|\.gov$|\.gouv\.fr$|"
    r"(?:^|[.\-])(?:region|regione|regio|provincia|province|prefecture|pref|county|kommune|wilaya|"
    r"valilik|oblast|kraj|zupanija|state|canton|departamento|departement|governorate|muhafaza)[.\-]|"
    r"\.lg\.jp$|\.(?:gv|gob|gov|go)\.[a-z]{2}$", re.I)
NOT_A_GOVERNMENT_HOST = re.compile(r"wikipedia|wikimedia|wikidata|crwflags|fotw|flagspot|archive\.org|"
                                   r"google|yahoo|geocities|blogspot|wordpress\.com", re.I)
REFUSAL_STATUSES = (403, 429)
ARCHIVE_FAILURES = 3                    # requests in a row the archive would not answer: the run stops
EXCLUDED = "the archive answered 403"   # in a target's note: asked once, refused there, not asked again
IDENTITY_EXCLUDED = "the archive answered 403 for its identity query"
EXCLUDED_IMAGE = "excluded"             # a picture's `store_status` after the archive's 403 for it


# ---------------------------------------------------------------------------- what ends a run

class Stop(BaseException):
    """What ends a run at once. Not an `Exception`: a handler that records one target's failure and goes
    on (:func:`lookup`, :func:`probe`, `src.government.fetch_file`) never takes it for one."""
    code = 0


class CapReached(Stop):
    """The run's cap on requests is spent: a clean stop, and the same command resumes."""


class ArchiveRefused(Stop):
    """The archive refused: its robots.txt, or an HTTP 403 or 429. Never retried."""
    code = 4

    def __init__(self, message: str, url: str = "", status: int | None = None) -> None:
        super().__init__(message)
        self.url, self.status = url, status
        self.marked = False                           # has what it was asked for been marked as answered?

    @property
    def excluded(self) -> bool:
        """A 403 for one URL, which the archive also answers for a URL it excludes: that target's answer."""
        return self.status == 403 and not self.url.endswith("/robots.txt")


class ArchiveDown(Stop):
    """The archive does not answer: stop, and rerun later."""
    code = 3


class BotCheckStop(Stop):
    """The archive answered with a challenge: stop, never work around it."""
    code = 5


class Budget:
    """The requests a run may make, counted across everything it asks through."""

    def __init__(self, cap: int | None = None) -> None:
        self.cap, self.spent = cap, 0

    def check(self) -> None:
        if self.cap is not None and self.spent >= self.cap:
            raise CapReached(f"the cap of {self.cap} requests is spent")


class Paced(government.Hosts):
    """`src.government.Hosts` under a run's :class:`Budget`, with the archive's refusals as stops.

    The budget is looked at before every request, a retry and a robots.txt included. From web.archive.org
    a 403 or a 429 ends the run with no retry, a challenge page ends it, and so does the third request in
    a row it would not answer; its robots.txt disallowing a request (or not served: never permission) ends
    it too. Any other host is asked exactly as `Hosts` asks it: a live site's failure is a finding.
    """

    def __init__(self, *args, budget: Budget | None = None, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.budget = budget or Budget()
        self.failures = 0

    def _raw(self, url: str, headers: dict, **kwargs):
        origin = self.origin(url)
        archive = origin == ARCHIVE
        error: Exception | None = None
        for attempt in range(len(self.backoff) + 1):
            self.budget.check()
            self._wait(origin)
            response = None
            try:
                response = self.http.get(url, headers=headers, allow_redirects=False,
                                         timeout=kwargs.get("timeout") or (government.CONNECT_SECONDS,
                                                                           government.TIMEOUT_SECONDS),
                                         stream=kwargs.get("stream", False))
            except Exception as exc:                  # noqa: BLE001 - requests' own errors, retried
                error = exc
            finally:
                self._last[origin] = self.clock()
                self.requests += 1
                self.budget.spent += 1
            status = getattr(response, "status_code", None)
            if archive and status in REFUSAL_STATUSES:
                raise ArchiveRefused(f"{url} answered {status} - stopping; never retried, rerun later", url, status)
            if archive and status is not None and status >= 400 and \
                    BOT_CHECK.search((getattr(response, "content", b"") or b"")[:20000]):
                raise BotCheckStop(f"{url} answered {status} with a bot check - stopping; never worked around")
            if response is not None and status != 429 and not 500 <= status < 600:
                if archive:
                    self.failures = 0
                return response
            if attempt == len(self.backoff):
                if archive:
                    self.failures += 1
                    if self.failures >= ARCHIVE_FAILURES:
                        raise ArchiveDown(f"the archive did not answer {self.failures} requests in a row (the last: "
                                          f"{status or type(error).__name__} on {url}) - stopping; rerun later")
                if response is not None:
                    return response
                raise error
            wait = self.backoff[attempt]
            retry_after = str((getattr(response, "headers", None) or {}).get("Retry-After", ""))
            if retry_after.isdigit():
                if int(retry_after) > government.MAX_RETRY_AFTER_SECONDS:
                    self.log(f"  giving up on {url}: Retry-After {retry_after}s")
                    return response
                wait = max(wait, int(retry_after))
            self.log(f"  backing off {wait}s after {status or type(error).__name__} on {url}")
            self.sleep(wait)
        raise RuntimeError("unreachable")

    def get(self, url: str, headers: dict | None = None, timeout=None, stream: bool = False, **_):
        if self.origin(url) == ARCHIVE:
            allowed = self.allowed(url)
            if ARCHIVE in self.unreachable:
                raise ArchiveDown(f"{ARCHIVE} does not answer ({self.unreachable[ARCHIVE][:120]}) - stopping; "
                                  "rerun later")
            if not allowed:
                raise ArchiveRefused(f"{ARCHIVE}/robots.txt disallows {url}, or was not served - stopping",
                                     ARCHIVE + "/robots.txt")
        return super().get(url, headers, timeout=timeout, stream=stream)


# ---------------------------------------------------------------------------- URLs

def id_url(timestamp: str, url: str) -> str:
    """The raw capture: ``/web/<timestamp>id_/<url>``, the original bytes with no Wayback banner."""
    return f"{ARCHIVE}/web/{timestamp}id_/{url}"


def capture_page_url(timestamp: str, url: str) -> str:
    """The capture as a person opens it (with the banner): what a citation names."""
    return f"{ARCHIVE}/web/{timestamp}/{url}"


def cdx_url(url: str, extra: dict | None = None) -> str:
    params = {"url": url, "output": "json", "fl": "timestamp,original,statuscode,mimetype,digest",
              "filter": ["statuscode:200"], "limit": f"-{CDX_LIMIT}"}
    for k, v in (extra or {}).items():
        params[k] = params[k] + [v] if k == "filter" else v
    return CDX + "?" + "&".join(f"{k}={quote(str(x), safe=':/*.-_~')}" for k, v in params.items()
                                for x in (v if isinstance(v, list) else [v]))


def site(url: str) -> str:
    """The host a refusal covers: lower case, a leading ``www.`` folded - `www.thiqar.gov.iq` is
    `thiqar.gov.iq`, the same site under the name its capture redirected to."""
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def is_root(url: str) -> bool:
    return urlparse(url).path in ("", "/")


ROBOTS_URL = "the live site's robots.txt disallowed it (government_store index)"
ROBOTS_SITE = ("the live site's robots.txt disallowed its home page, so the whole site is refused, "
               "archived or not")


def refusal(url: str, disallowed: set[str] = frozenset()) -> str:
    """Why `url` may not be fetched even as archived, else ''.

    A robots refusal covers the URL refused - and, where the URL refused was a site's **home page**,
    every URL on that site (:func:`site`): a robots.txt that disallows `/` disallows every path under
    it (thiqar.gov.iq, 2026-10-18). A refused deeper path covers only itself, since the rule that
    refused it is not on record and the same host may allow the rest (gob.pe has one of each).
    """
    parts = urlparse(url)
    host = (parts.hostname or "").lower()
    if government.social_host(url):
        return "social media, archived or not"
    if KURUMLAR.search(host) and "/kurumlar" in parts.path.lower():
        return "a Turkish governorship file under /kurumlar, archived or not"
    if url in disallowed:
        return ROBOTS_URL
    here = site(url)
    if here and any(is_root(u) and site(u) == here for u in disallowed):
        return ROBOTS_SITE
    return ""


def original_of(capture_url: str) -> str:
    """The archived URL inside an `id_` capture URL, or '' for none."""
    return capture_url.split("id_/", 1)[1] if "id_/" in (capture_url or "") else ""


def standing_refusals(rows: dict[str, dict], root: Path = ROOT) -> set[str]:
    """Every URL a robots.txt has refused, from every record kept - so a refusal is **sticky**,
    whatever a later run is given.

    The government store's ``robots-disallowed`` rows; every target already ``refused`` for robots,
    by its own URL and by the URL its capture names (the record that made thiqar.gov.iq's row
    refused was a retry report, which a later run need not be passed); and every home page the
    probe found refused (:data:`PROBE_CACHE`).
    """
    _, disallowed = government_failures(government.STORE_DIR / government.STORE_INDEX)
    for row in rows.values():
        if row["status"] == REFUSED and "robots" in row["note"]:
            disallowed.add(row["target"])
            if original_of(row["capture_url"]):
                disallowed.add(original_of(row["capture_url"]))
    probe_path = Path(root) / PROBE_CACHE
    if probe_path.exists():
        disallowed |= {home for home, result in Cache(probe_path).data.items()
                       if str(result).startswith("refused")}
    return disallowed


def hold_refused(rows: dict[str, dict], disallowed: set[str]) -> int:
    """Mark ``refused`` every target a refusal now covers, **before any archive request**.

    A row already ``refused`` is never touched - its note may be a person's (thiqar.gov.iq's records
    Jens Nordmark (@nordmarj)'s choice of 2026-10-19) - and no run ever reopens one. A row refused here keeps its
    cite and says what it was, since an archived copy fetched before the refusal was known is a
    person's to decide on, as thiqar's was. Returns how many rows changed.
    """
    changed = 0
    for row in rows.values():
        if row["status"] == REFUSED:
            continue
        why = refusal(row["target"], disallowed) or (
            refusal(original_of(row["capture_url"]), disallowed) if original_of(row["capture_url"]) else "")
        if why:
            was = f"was {row['status']} before the refusal was known" if row["status"] else ""
            row.update(status=REFUSED, note=" | ".join(x for x in (why, was, row["note"]) if x))
            changed += 1
    return changed


def origin(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme or 'http'}://{p.netloc}".lower()


def is_home(row: dict) -> bool:
    """A host target, or a page target that is a site's home page: its links lead to identity pages."""
    return row["kind"] == KIND_HOST or (row["kind"] == KIND_PAGE and urlparse(row["target"]).path in ("", "/"))


def single(codes: str) -> str:
    """The one code a target serves, or '' where it serves several (a portal shared by many units)."""
    parts = codes.split()
    return parts[0] if len(parts) == 1 else ""


def latest(rows: list[list[str]]) -> dict | None:
    """The newest capture in a CDX JSON answer (header row first), or None."""
    if not rows or len(rows) < 2:
        return None
    head = rows[0]
    captures = [dict(zip(head, r)) for r in rows[1:]]
    captures = [c for c in captures if c.get("statuscode") == "200"]
    return max(captures, key=lambda c: c.get("timestamp", "")) if captures else None


# ---------------------------------------------------------------------------- caches and tables

class Cache:
    """One JSON line per answer, appended as it arrives: an interrupted run asks nothing twice."""

    def __init__(self, path: Path):
        self.path, self.data = Path(path), {}
        if self.path.exists():
            for line in io.open(self.path, encoding="utf-8"):
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                self.data[row["key"]] = row["value"]

    def get(self, key, default=None):
        return self.data.get(key, default)

    def __contains__(self, key):
        return key in self.data

    def put(self, key, value):
        self.data[key] = value
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with io.open(self.path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps({"key": key, "value": value}, ensure_ascii=False) + "\n")


def load_targets(root: Path = ROOT) -> dict[str, dict]:
    return {r["target"]: {c: r.get(c, "") for c in TARGET_COLUMNS} for r in fotw.read_rows(Path(root) / TARGETS)}


def save_targets(rows: dict[str, dict], root: Path = ROOT) -> None:
    order = {k: n for n, k in enumerate((KIND_FILE, KIND_PAGE, KIND_HOST, KIND_IDENTITY))}
    fotw.write_rows(Path(root) / TARGETS, TARGET_COLUMNS,
                    sorted(rows.values(), key=lambda r: (r["code"], order.get(r["kind"], 9), r["target"])))


def add(rows: dict, target: str, kind: str, code: str = "", role: str = "", origin_: str = "",
        parent: str = "", note: str = "", disallowed: set[str] = frozenset()) -> dict:
    """A target, once: a rerun keeps what the last run found, and a new reason is only appended."""
    row = rows.get(target)
    if row is None:
        why = refusal(target, disallowed)
        row = {c: "" for c in TARGET_COLUMNS}
        row.update(target=target, kind=kind, code=code, role=role, origin=origin_, parent=parent,
                   status=REFUSED if why else "", note=why or note)
        rows[target] = row
    else:
        for col, value in (("code", code), ("role", role)):
            if value and value not in row[col].split():
                row[col] = (row[col] + " " + value).strip()
    return row


# ---------------------------------------------------------------------------- choosing the targets

def government_failures(index_path: Path) -> tuple[list[dict], set[str]]:
    """``(failed rows, robots-disallowed URLs)`` from the government store's index: the last row per URL
    decides, and a URL that was ever stored is no target."""
    last: dict[str, dict] = {}
    stored, disallowed = set(), set()
    for r in fotw.read_rows(index_path):
        url = r.get("url", "")
        last[url] = r
        if r.get("status") in ("stored", government.BY_HAND):
            stored.add(url)
        if r.get("status") == "robots-disallowed":
            disallowed.add(url)
    return [r for u, r in last.items() if u not in stored and FAILED.match(r.get("status", ""))], disallowed


def retry_targets(path: Path | None) -> tuple[list[dict], list[str]]:
    if not path or not Path(path).exists():
        return [], []
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return ([r for r in data.get("results", []) if r.get("status") != "stored"],
            sorted(data.get("unreachable", {})))


class _Anchors(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[list[str]] = []
        self._open = None

    def handle_starttag(self, tag, attrs):
        if tag == "a" and dict(attrs).get("href"):
            self._open = [dict(attrs)["href"], ""]
            self.out.append(self._open)

    def handle_endtag(self, tag):
        if tag == "a":
            self._open = None

    def handle_data(self, data):
        if self._open is not None:
            self._open[1] += data


def external_links(raw: bytes, base: str) -> list[tuple[str, str]]:
    p = _Anchors()
    p.feed(fotw.decode(raw))
    out = []
    for href, text in p.out:
        url = urljoin(base, href.strip())
        if urlparse(url).scheme in ("http", "https"):
            out.append((url, " ".join(text.split())))
    return out


def government_host(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return bool(host) and not NOT_A_GOVERNMENT_HOST.search(host) and bool(GOV_HOST.search(host + "."))


def fotw_government_links(codes: set[str], root: Path = fotw.ROOT,
                          links: Path | None = None) -> list[tuple[str, str, str]]:
    """``[(code, url, fotw page)]``: government-looking sites a region's own FOTW page links (codes joined).

    **Where the region's link names a section of a list page** (`fotw_links.tsv`'s `section`, ruled
    2026-10-27), only that section's links are the region's - a list page's other sites are other regions'.
    So an index page, joined to a region only through a section, is read too, and a section no longer on the
    page gives nothing. `links`: the reading table (`fotw.region_sections`)."""
    sections = fotw.region_sections(root, links)
    out = []
    for r in fotw.read_rows(Path(root) / fotw.INDEX):
        mine = set((r.get("codes") or "").split()) & codes
        if not mine or r.get("http_status") != "200" or r.get("kind") not in (fotw.SUBDIVISION,
                                                                              fotw.SUBDIVISION_INDEX):
            continue
        by_section: dict[str | None, list[str]] = {}
        for code in sorted(mine):
            section = sections.get((r["page"], code))
            if r.get("kind") == fotw.SUBDIVISION_INDEX and not section:
                continue                                  # an index is never one region's as a whole
            by_section.setdefault(section, []).append(code)
        for section, held in by_section.items():
            raw = fotw.region_markup(Path(root), r["iso3"], r["page"], section)
            if raw is None:
                continue
            for url, _text in external_links(raw, r["url"]):
                if government_host(url) and not government.social_host(url):
                    for code in held:
                        out.append((code, url, r["page"]))
    return out


def undecided(cfg_path: Path = Path("config.toml")) -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
    """``(undecided pairs, provisional pairs)`` of ``(code, flag|emblem)``, as `--image-coverage` counts them:
    no file on any layer and no `no_image.tsv` ruling - or a ruling whose `#note` starts `provisional`."""
    from . import cli, noimage
    from .config import RunConfig

    cfg = RunConfig.load(cfg_path)
    table = noimage.table_path(cfg.notes_file)
    ruled = noimage.load(table)
    provisional_rows = {(r.get("code", r.get("\ufeffcode", "")), r.get("role", "")) for r in fotw.read_rows(table)
                        if (r.get("#note") or "").strip().lower().startswith("provisional")} if table else set()
    und, prov = set(), set()
    for code in cli._image_regions(cfg):
        disk = cli._roles_on_disk(cfg, code)
        for role in ("flag", "emblem"):
            if role in disk:
                continue
            if (code, role) not in ruled:
                und.add((code, role))
            elif (code, role) in provisional_rows:
                prov.add((code, role))
    return und, prov


def probe(hosts: government.Hosts, url: str, cache: Cache) -> str:
    """``answers``, ``dead: <why>`` or ``refused: <why>`` for a site's home page, asked once ever."""
    home = origin(url) + "/"
    if home in cache:
        return cache.get(home)
    try:
        response = hosts.get(home)
        result = f"dead: http {response.status_code}" if response.status_code >= 500 else "answers"
    except government.RobotsRefused as exc:
        result = f"refused: {exc}"
    except Exception as exc:                              # noqa: BLE001 - the site's failure is the finding
        result = f"dead: {type(exc).__name__}: {str(exc)[:160]}"
    cache.put(home, result)
    return result


def live_sites(log, budget: Budget | None) -> Paced:
    """What the live sites are probed through: one short backoff, and the run's own budget."""
    return Paced(backoff=(10,), log=log, budget=budget)


def every_region() -> set[str]:
    """Every live card's code: what ``--every-region`` reads the Flags of the World links of."""
    from . import keys

    return {e.code for e in keys.load_entities() if e.status == keys.LIVE}


def reopen(rows: dict[str, dict], lookups: bool = False, captures: bool = False) -> Counter:
    """``--retry-errors``: an ``error`` waits again. One with no capture goes back to a lookup, its CDX
    failure dropped from its note; one with a capture goes back to ``found``, to be fetched again."""
    counts: Counter = Counter()
    for row in rows.values():
        if row["status"] != ERROR:
            continue
        if not row["capture_url"] and lookups:
            row.update(status="", note=" | ".join(part for part in row["note"].split(" | ")
                                                  if not part.startswith("CDX: ")))
            counts["lookups"] += 1
        elif row["capture_url"] and captures:
            row.update(status=FOUND)
            counts["captures"] += 1
    return counts


def choose(rows: dict[str, dict], root: Path, retry_report: Path | None, cfg_path: Path, ask,
           every: bool = False, log=print) -> tuple[set[str], list[tuple[str, str]]]:
    """Add a run's targets to `rows` and hold every refusal on record, asking the archive nothing.

    `ask(url)` gives the probe's answer for the site of a Flags of the World link - ``answers``, ``dead:
    ...``, ``refused: ...`` - or None where the site has not been probed and is not to be now (a plan).
    Returns ``(the URLs robots.txt refused, the (home page, link) pairs left unprobed)``. One function
    for a run and for its plan, so what a plan counts is what a run adds.
    """
    failures, _ = government_failures(government.STORE_DIR / government.STORE_INDEX)
    results, dead_hosts = retry_targets(retry_report)
    # Every refusal on record, before anything is added or asked: the government index, the targets
    # already refused (sticky - a retry report need not be passed again) and the probe's answers.
    # A page or file the live site's robots.txt refused in the retry is refused archived too.
    disallowed = standing_refusals(rows, root)
    disallowed |= {r["url"] for r in results if r.get("status") == "robots-disallowed"}
    hold_refused(rows, disallowed)
    for r in failures:
        add(rows, r["url"], KIND_FILE, r.get("code", ""), r.get("role", ""), "gov-index", r.get("page", ""),
            f"last fetch {r.get('status')}", disallowed)
    for r in results:
        add(rows, r["url"], KIND_FILE if r.get("kind") == "file" else KIND_PAGE, r.get("code", ""), "",
            "retry", "", f"retry {r.get('status')}", disallowed)
    if every:
        codes = every_region()
    else:
        und, prov = undecided(cfg_path)
        codes = {c for c, _ in und | prov}
    links = fotw_government_links(codes)
    log(f"{len(failures)} failed government files, {len(results)} retry targets, {len(dead_hosts)} dead hosts; "
        f"{len(links)} government links on {len({c for c, _, _ in links})} "
        f"{'live' if every else 'undecided'} regions' FOTW pages")
    unprobed: list[tuple[str, str]] = []
    for n, (code, url, page) in enumerate(links, 1):
        if refusal(url, disallowed):
            continue
        result = ask(url)
        if result is None:
            unprobed.append((origin(url) + "/", url))
            continue
        if result.startswith("refused"):
            disallowed.add(origin(url) + "/")          # its home page: the whole site (:func:`refusal`)
        if result.startswith("dead"):
            add(rows, url, KIND_PAGE, code, "", "fotw", f"fotw:{page}", f"FOTW {page} links it; site {result}",
                disallowed)
        if n % 25 == 0:
            log(f"  {n}/{len(links)} FOTW links probed")
    for host in dead_hosts:
        add(rows, host.rstrip("/") + "/", KIND_HOST, "", "", "retry", "", "unreachable in the retry",
            disallowed)
    for row in list(rows.values()):
        if row["kind"] != KIND_HOST and row["status"] != REFUSED:
            add(rows, origin(row["target"]) + "/", KIND_HOST, row["code"], "", "host", row["target"],
                disallowed=disallowed)
    # Once more, with what the probe refused this run: the guard runs before the first CDX request.
    hold_refused(rows, disallowed)
    return disallowed, unprobed


def find(root: Path, wayback: government.Hosts, retry_report: Path | None, cfg_path: Path,
         probe_hosts: government.Hosts | None = None, log=print, every: bool = False,
         retry_errors: bool = False) -> Counter:
    rows = load_targets(root)
    if retry_errors:
        log(f"asking again: {reopen(rows, lookups=True)['lookups']} errors with no capture")
    cache = Cache(root / PROBE_CACHE)

    def ask(url: str) -> str:
        nonlocal probe_hosts
        if probe_hosts is None:                       # live sites, under the run's one budget
            probe_hosts = live_sites(log, getattr(wayback, "budget", None))
        return probe(probe_hosts, url, cache)

    # A stop while the sites are probed saves no target: every probe answered is in its cache, and the
    # rerun adds the same targets from it.
    disallowed, _ = choose(rows, root, retry_report, cfg_path, ask, every, log)
    try:
        cdx = Cache(root / CDX_CACHE)
        pending = [r for r in rows.values() if not r["status"]]
        log(f"{len(rows)} targets; {len(pending)} to look up in the CDX")
        for n, row in enumerate(pending, 1):
            lookup(wayback, cdx, row)
            if n % 25 == 0:
                save_targets(rows, root)
                log(f"  {n}/{len(pending)} looked up")
        for row in [r for r in rows.values() if is_home(r) and r["status"] == FOUND
                    and IDENTITY_EXCLUDED not in r["note"]]:
            try:
                found = identity_from_cdx(wayback, cdx, row["target"])
            except ArchiveRefused as stop:
                if stop.excluded:                     # this site's answer: noted, and not asked again
                    row.update(note=" | ".join(x for x in (row["note"], IDENTITY_EXCLUDED) if x))
                raise
            for url in found:
                add(rows, url, KIND_IDENTITY, row["code"], "", "cdx-identity", row["target"], "", disallowed)
        for row in [r for r in rows.values() if not r["status"]]:
            lookup(wayback, cdx, row)
    finally:                                          # whatever ended it: what was found is kept
        save_targets(rows, root)
    return Counter(r["status"] for r in rows.values())


def cdx_rows(wayback: government.Hosts, cdx: Cache, url: str, extra: dict | None = None) -> list:
    key = cdx_url(url, extra)
    if key not in cdx:
        response = wayback.get(key)
        if response.status_code != 200:
            raise government.GovernmentProblem(f"CDX answered {response.status_code} for {url}")
        body = response.content.lstrip()[:20000]
        # The CDX answers JSON (a list) or nothing; anything else that reads as a challenge is one.
        if body and not body.startswith(b"[") and BOT_CHECK.search(body):
            raise BotCheckStop(f"the CDX answered a bot check for {url} - stopping; never worked around")
        text = response.text.strip()
        cdx.put(key, json.loads(text) if text else [])
    return cdx.get(key) or []


def lookup(wayback, cdx: Cache, row: dict) -> None:
    try:
        best = latest(cdx_rows(wayback, cdx, row["target"]))
    except ArchiveRefused as stop:
        if stop.excluded:                                 # this target's answer: marked, then the run stops
            row.update(status=ERROR, note=f"{row['note']} | CDX: {EXCLUDED}".strip(" |"))
            stop.marked = True
        raise
    except BotCheckStop:
        raise
    except Exception as exc:                              # noqa: BLE001 - recorded, the run goes on
        row.update(status=ERROR, note=f"{row['note']} | CDX: {type(exc).__name__}: {str(exc)[:120]}".strip(" |"))
        return
    if best is None:
        row.update(status=NO_CAPTURE)
        return
    row.update(status=FOUND, timestamp=best["timestamp"], capture_url=id_url(best["timestamp"], best["original"]))


IDENTITY_QUERY = {"filter": "mimetype:text/html", "collapse": "urlkey", "limit": "500",
                  "fl": "original,timestamp,statuscode"}


def identity_key(home: str) -> str:
    """The CDX query :func:`identity_from_cdx` asks for a home page, as the cache keys its answer."""
    return cdx_url(urlparse(home).netloc + "/*", IDENTITY_QUERY)


def identity_from_cdx(wayback, cdx: Cache, home: str) -> list[str]:
    """Archived HTML pages under the host whose URL says logo, emblem, symbols or identity."""
    host = urlparse(home).netloc
    try:
        rows = cdx_rows(wayback, cdx, host + "/*", IDENTITY_QUERY)
    except BotCheckStop:
        raise
    except Exception:                                     # noqa: BLE001
        return []
    if len(rows) < 2:
        return []
    head = rows[0]
    out = []
    for r in rows[1:]:
        original = dict(zip(head, r)).get("original", "")
        if re.match(IDENTITY_PATH, urlparse(original).path, re.I) and original not in out:
            out.append(original)
    return out[:IDENTITY_PAGES_PER_HOST]


# ---------------------------------------------------------------------------- reading an archived page

class _Pictures(HTMLParser):
    """Every image with its alt and title, the text just before it, and whether a home link wraps it."""

    def __init__(self, base: str):
        super().__init__(convert_charrefs=True)
        self.base, self.images, self.links = base, [], []
        self._text = ""
        self._href: str | None = None
        self._link_text = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a":
            self._href = a.get("href")
            if self._href:
                self._link_text = [self._href, ""]
                self.links.append(self._link_text)
        elif tag == "img" and a.get("src"):
            home = False
            if self._href is not None:
                target = urlparse(urljoin(self.base, self._href))
                home = target.netloc.lower() == urlparse(self.base).netloc.lower() and target.path in ("", "/",
                                                                                                        "/index.html", "/index.php")
            self.images.append({"src": urljoin(self.base, a["src"].strip()), "alt": " ".join((a.get("alt") or "").split()),
                                "title": " ".join((a.get("title") or "").split()), "before": self._text[-80:],
                                "home_link": home})

    def handle_endtag(self, tag):
        if tag == "a":
            self._href, self._link_text = None, None

    def handle_data(self, data):
        if data.strip():
            self._text = " ".join(data.split())
            if self._link_text is not None:
                self._link_text[1] += " " + self._text


def suggest(image: dict) -> tuple[str, str]:
    """``(role, evidence)`` the page's own text gives a picture, or ``("", "")``: never its filename."""
    from .commons import ARMS_WORD, FLAG_WORD

    for label, text in (("alt", image["alt"]), ("title", image["title"]), ("text before", image["before"])):
        if not text:
            continue
        # `banner` is a flag word on Commons, and a web-page layout word everywhere else.
        bare = re.sub(r"\bbanners?\b", " ", text, flags=re.I)
        if FLAG_WORD.search(bare) or FLAG_EXTRA.search(bare):
            return "flag", f"{label}: {text[:100]}"
        if ARMS_WORD.search(text) or LOGO_WORD.search(text):
            return "emblem", f"{label}: {text[:100]}"
    if image["home_link"]:
        return "emblem", "the site's header logo (an image inside a link to the home page)"
    return "", ""


def pictures(raw: bytes, base: str) -> tuple[list[dict], list[tuple[str, str]]]:
    p = _Pictures(base)
    p.feed(fotw.decode(raw))
    return p.images, [(urljoin(base, h.strip()), " ".join(t.split())) for h, t in p.links]


# ---------------------------------------------------------------------------- fetching

def fetch(root: Path, wayback: government.Hosts, log=print, retry_errors: bool = False) -> Counter:
    """Every ``found`` capture, and a page's pictures. A :class:`Stop` puts the target being handled back
    to waiting (or, after the archive's 403 for it, marks it answered), saves, and ends the run."""
    rows = load_targets(root)
    cdx = Cache(root / CDX_CACHE)
    images = {(r["capture_url"] or r["original_url"], r["code"]): r for r in fotw.read_rows(root / IMAGES)}
    if retry_errors:
        log(f"asking again: {reopen(rows, captures=True)['captures']} errors with a capture")
    # Every refusal on record, applied before the first capture is asked for (:func:`find`'s rule).
    disallowed = standing_refusals(rows, root)
    if hold_refused(rows, disallowed):
        save_targets(rows, root)
    counts: Counter = Counter()
    queue = [r for r in rows.values() if r["status"] == FOUND]
    n = 0
    while queue:
        row = queue.pop(0)
        n += 1
        before = dict(row)
        try:
            _capture(root, wayback, cdx, rows, images, disallowed, queue, counts, row)
        except Stop as stop:
            row.update(before)                            # back to waiting: the rerun handles it whole
            if isinstance(stop, ArchiveRefused) and stop.excluded and not stop.marked:
                row.update(status=ERROR, note=f"{row['note']} | {EXCLUDED} for its capture".strip(" |"))
            save_targets(rows, root)
            raise
        save_targets(rows, root)
        if n % 10 == 0:
            log(f"  {n} captures handled; {dict(counts)}")
    return counts


def _write_images(root: Path, images: dict) -> None:
    fotw.write_rows(root / IMAGES, IMAGE_COLUMNS, sorted(images.values(), key=lambda r: (r["code"], r["original_url"])))


def _capture(root: Path, wayback, cdx: Cache, rows: dict, images: dict, disallowed: set[str], queue: list,
             counts: Counter, row: dict) -> None:
    """One ``found`` target: its capture stored, and for a page its identity links and its pictures."""
    from . import snapshot

    original = original_of(row["capture_url"]) or row["target"]
    if refusal(original, disallowed):
        row.update(status=REFUSED, note=refusal(original, disallowed))
        return
    if row["kind"] == KIND_FILE:
        stored = government.fetch_file(wayback, row["capture_url"], code=single(row["code"]),
                                       role=row["role"], page=row["parent"],
                                       why=f"Wayback capture {row['timestamp']} of {row['target']}")
        if stored.get("status") == "stored":
            row.update(status=ARCHIVED, cite=f"sha:{stored['sha']}")
        else:
            row.update(status=ERROR, note=f"{row['note']} | {stored.get('status')}: {stored.get('why', '')[-120:]}".strip(" |"))
    else:
        try:
            record = snapshot.store_web(row["capture_url"], scope=row["code"],
                                        why=f"Wayback capture {row['timestamp']} of {row['target']} "
                                            f"({row['origin']})", http=wayback)
        except Exception as exc:                          # noqa: BLE001 - recorded
            row.update(status=ERROR, note=f"{row['note']} | {type(exc).__name__}: {str(exc)[:120]}".strip(" |"))
            return
        row.update(status=ARCHIVED, cite=record["cite"])
        sha = record["cite"].split(":", 1)[1]
        try:
            raw = (snapshot.WEB / f"{sha}.raw").read_bytes()
        except OSError:
            raw = b""
        found, links = pictures(raw, original)
        if is_home(row):
            for url, text in links:
                if (IDENTITY_WORD.search(text) and urlparse(url).netloc.lower() == urlparse(original).netloc.lower()
                        and url not in rows and len([r for r in rows.values() if r["parent"] == row["target"]
                                                     and r["kind"] == KIND_IDENTITY]) < IDENTITY_PAGES_PER_HOST):
                    new = add(rows, url, KIND_IDENTITY, row["code"], "", "home-link", row["target"],
                              f"home page link text: {text[:80]}", disallowed)
                    if not new["status"]:
                        lookup(wayback, cdx, new)
                        if new["status"] == FOUND:
                            queue.append(new)
        taken = 0
        code = row["code"]
        try:
            for image in found:
                role, evidence = suggest(image)
                if not role or taken >= IMAGES_PER_PAGE or refusal(image["src"], disallowed):
                    continue
                taken += 1
                if images.get((image["src"], code), {}).get("store_status") == EXCLUDED_IMAGE:
                    continue                              # the archive's 403 for its lookup: answered
                rec = {"code": code, "role": role, "evidence": evidence, "original_url": image["src"],
                       "page_capture": capture_page_url(row["timestamp"], original), "page_cite": record["cite"]}
                try:
                    best = latest(cdx_safe(wayback, cdx, image["src"]))
                    if best is None:
                        rec.update(store_status=NO_CAPTURE)
                    else:
                        cap = id_url(best["timestamp"], best["original"])
                        rec.update(timestamp=best["timestamp"], capture_url=cap)
                        if images.get((cap, code), {}).get("store_status") in ("stored", EXCLUDED_IMAGE):
                            continue
                        stored = government.fetch_file(wayback, cap, code=single(code), role=role,
                                                       page=capture_page_url(row["timestamp"], original),
                                                       page_cite=record["cite"],
                                                       why=f"Wayback capture {best['timestamp']}; the page suggests "
                                                           f"{role}: {evidence}")
                        rec.update(store_status=stored.get("status", ""), sha=stored.get("sha", ""),
                                   file=stored.get("file", ""))
                except ArchiveRefused as stop:
                    if stop.excluded:                     # this picture's answer: kept, so the rerun passes it
                        rec.update(store_status=EXCLUDED_IMAGE)
                        images[(rec.get("capture_url", "") or rec["original_url"], code)] = rec
                        stop.marked = True
                    raise
                images[(rec.get("capture_url", "") or rec["original_url"], code)] = rec
                counts[f"image-{rec['store_status']}"] += 1
        finally:
            _write_images(root, images)
    counts[row["status"]] += 1


def cdx_safe(wayback, cdx, url):
    try:
        return cdx_rows(wayback, cdx, url)
    except BotCheckStop:
        raise
    except Exception:                                     # noqa: BLE001
        return []


def status(root: Path = ROOT) -> str:
    rows = load_targets(root)
    by = Counter((r["kind"], r["status"] or "-") for r in rows.values())
    imgs = fotw.read_rows(Path(root) / IMAGES)
    lines = [f"{len(rows)} targets in {Path(root).as_posix()}"]
    lines += [f"  {n:5d} {k} {s}" for (k, s), n in sorted(by.items())]
    lines.append(f"  {len(imgs)} pictures: " + ", ".join(f"{n} {s}" for s, n in
                                                        Counter(r["store_status"] for r in imgs).most_common()))
    return "\n".join(lines)


def waiting_line(root: Path = ROOT) -> str:
    """What the stored targets wait for, in a line: read from ``targets.tsv`` alone."""
    by = Counter(r["status"] for r in load_targets(root).values())
    return (f"  {by['']} targets wait a lookup (--find), {by[FOUND]} captures wait a fetch (--fetch); "
            f"{by[ERROR]} errors are answered (--retry-errors asks again); --plan sizes a run")


def duration(seconds: float) -> str:
    return f"{seconds / 3600:.1f} h" if seconds >= 5400 else f"{seconds / 60:.1f} min" if seconds >= 90 \
        else f"{seconds:.0f} s"


def plan(root: Path, retry_report: Path | None, cfg_path: Path, every: bool = False,
         retry_errors: bool = False) -> dict:
    """What ``--find`` and ``--fetch`` would ask for now, measured offline: the targets a run would add
    (:func:`choose`, with the probe's stored answers only), less everything answered. Writes nothing."""
    rows = load_targets(root)
    held = set(rows)
    reopened = reopen(rows, lookups=True, captures=True) if retry_errors else Counter()
    probes, cdx = Cache(Path(root) / PROBE_CACHE), Cache(Path(root) / CDX_CACHE)
    _, unprobed = choose(rows, root, retry_report, cfg_path, lambda url: probes.get(origin(url) + "/"), every,
                         log=lambda *_: None)
    lookups = [r for r in rows.values() if not r["status"]]
    captures = [r for r in rows.values() if r["status"] == FOUND]
    homes = sorted({home for home, _ in unprobed})
    page = 1 + 2 * IMAGES_PER_PAGE                        # a page's capture, and a lookup and a capture a picture
    site_pages = IDENTITY_PAGES_PER_HOST * (1 + page)     # a home page's identity pages: a lookup, then a page
    most = 0
    for r in lookups:
        most += 2 if r["kind"] == KIND_FILE else 1 + page + (1 + site_pages if is_home(r) else 0)
    for r in captures:
        most += 1 if r["kind"] == KIND_FILE else page + (site_pages if is_home(r) else 0)
    most += len(homes) * (2 + 2 + page + site_pages) + len(unprobed) * (1 + page)
    out = {
        "targets": len(rows), "new": len(set(rows) - held), "reopened": dict(reopened),
        "answered": dict(Counter(r["status"] for r in rows.values() if r["status"] not in ("", FOUND))),
        "lookups": len(lookups),
        "lookups_to_ask": sum(1 for r in lookups if cdx_url(r["target"]) not in cdx),
        "captures": dict(Counter("home page" if is_home(r) else r["kind"] for r in captures)),
        "identity_queries": sum(1 for r in captures if is_home(r) and IDENTITY_EXCLUDED not in r["note"]
                                and identity_key(r["target"]) not in cdx),
        "sites_to_probe": len(homes), "links_to_probe": len(unprobed),
        "probed": dict(Counter(str(v).split(":")[0] for v in probes.data.values())),
    }
    find_archive = out["lookups_to_ask"] + out["identity_queries"]
    out["find_requests"] = find_archive + (1 if find_archive else 0) + 2 * len(homes)
    out["fetch_requests"] = len(captures) + (1 if captures else 0)
    out["archive_requests"] = find_archive + len(captures) + (1 if find_archive or captures else 0)
    out["at_most"] = most + (1 if most else 0)
    return out


def plan_report(p: dict, root: Path, pause: float = DELAY_SECONDS, cap: int | None = None) -> str:
    captures = sum(p["captures"].values())
    lines = [
        f"{p['targets']} targets in {Path(root).as_posix()}, {p['new']} of them new to this run's choosing",
        "  answered, not asked again: " + (", ".join(f"{n} {s}" for s, n in sorted(p["answered"].items())) or "none")
        + (f"; asked again: {p['reopened']}" if p["reopened"] else "; --retry-errors asks the errors again"),
        f"  {p['lookups']:5d} targets wait a lookup ({p['lookups'] - p['lookups_to_ask']} of them answered in the "
        f"CDX cache already)",
        f"  {captures:5d} captures wait a fetch" + (": " + ", ".join(f"{n} {k}" for k, n in sorted(p["captures"].items()))
                                                    if captures else ""),
        f"  {p['identity_queries']:5d} home pages wait their identity query",
        f"  {p['sites_to_probe']:5d} sites not yet probed, behind {p['links_to_probe']} Flags of the World links "
        f"(of the sites probed so far: " + (", ".join(f"{n} {s}" for s, n in sorted(p["probed"].items())) or "none") + ")",
    ]
    firm = p["find_requests"] + p["fetch_requests"]
    if not firm:
        lines.append("--find and --fetch would request nothing: nothing waits.")
        return "\n".join(lines)
    lines += [
        f"for certain: --find {p['find_requests']} requests (a lookup each, the archive's robots.txt once, robots.txt "
        f"and the home page of each site probed), --fetch {p['fetch_requests']} (a capture each, robots.txt once); "
        f"{p['archive_requests']} of them to the archive, about {duration(p['archive_requests'] * pause)} at "
        f"{pause:g} s a request. A dead site also costs its timeouts.",
        f"at most: {p['at_most']} requests over both, were every site probed dead, every lookup a capture and "
        f"every page to give all the rules take ({IDENTITY_PAGES_PER_HOST} identity pages a site, {IMAGES_PER_PAGE} "
        f"pictures a page, a lookup and a capture each): about {duration(p['at_most'] * pause)}. What a run finds "
        f"waits for the next: --plan again after each.",
    ]
    if cap:
        lines.append(f"at --max-requests {cap}: {-(-firm // cap)} run{'s' if firm > cap else ''} for what is certain, "
                     f"at most {-(-p['at_most'] // cap)}.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.wayback", description=__doc__.split("\n\n")[0])
    ap.add_argument("--find", action="store_true")
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--plan", action="store_true",
                    help="offline: what --find and --fetch would ask for now; writes nothing")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--every-region", action="store_true",
                    help="with --find or --plan: the Flags of the World government links of every live card, not "
                         "only of the regions whose flag or emblem is undecided or provisional")
    ap.add_argument("--retry-errors", action="store_true",
                    help="an `error` waits again: looked up again by --find, fetched again by --fetch")
    ap.add_argument("--pause", type=float, default=DELAY_SECONDS, metavar="SECONDS",
                    help="the least time between two requests to the archive (default: %(default)g; its "
                         "robots.txt's Crawl-delay if longer)")
    ap.add_argument("--max-requests", type=int, default=None, metavar="N",
                    help="stop cleanly once N requests are made, probes included; the same command resumes")
    ap.add_argument("--retry-report", type=datasets.resolve)
    ap.add_argument("--config", type=datasets.resolve, default=Path("config.toml"))
    ap.add_argument("--root", type=datasets.resolve, default=ROOT)
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    if args.plan:
        print(plan_report(plan(args.root, args.retry_report, args.config, args.every_region, args.retry_errors),
                          args.root, args.pause, args.max_requests))
    if not (args.find or args.fetch):
        if args.status or not args.plan:
            print(status(args.root))
            print(waiting_line(args.root))
        return 0
    from . import hotw

    try:
        lock = hotw._lock(args.root)
    except hotw.Locked as exc:                            # said, not logged: nothing was requested or written
        print(str(exc), file=sys.stderr)
        return 6
    logfile = open(args.root / LOG, "a", encoding="utf-8")

    def log(msg):
        line = f"{fotw._now()} {msg}"
        print(line, flush=True)
        logfile.write(line + "\n")
        logfile.flush()
        if lock.exists():
            os.utime(lock)                                # a live run keeps its lock fresh

    try:
        code = run(args, Paced(delay=args.pause, log=log, budget=Budget(args.max_requests)), log)
    finally:
        lock.unlink(missing_ok=True)
        logfile.close()
    return code


def run(args, wayback, log) -> int:
    """``--find`` and ``--fetch``, ended as the archive or the cap ends them: 0 done or the cap spent, 3 the
    archive not answering, 4 its refusal (robots.txt, 403, 429), 5 a bot check."""
    code = 0
    try:
        if args.find:
            log(f"find: {dict(find(args.root, wayback, args.retry_report, args.config, log=log, every=args.every_region, retry_errors=args.retry_errors))}")
        if args.fetch:
            log(f"fetch: {dict(fetch(args.root, wayback, log=log, retry_errors=args.retry_errors))}")
    except CapReached as stop:
        log(f"{stop} - the same command resumes; --plan counts what waits (a target chosen while the sites "
            f"were probed is listed once the probing is done)")
    except Stop as stop:
        log(str(stop))
        code = stop.code
    print(status(args.root))
    print(waiting_line(args.root))
    budget = getattr(wayback, "budget", None)
    log(f"this run: {budget.spent if budget else wayback.requests} requests.")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
