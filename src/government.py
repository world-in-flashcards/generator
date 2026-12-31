"""Flags and emblems from the body that owns them, and flags this project composes.

Where Wikimedia Commons has nothing, the governing body's own publication is the authority for its
symbol: the governorship's, council's or municipality's website, its gazette. Two staging layers
hold what comes from there, after `data/commons` in ``[paths] assets_fallback`` and in this order
(ruled 2026-09-27 by Jens Nordmark (@nordmarj)):

========================  ====================================================  ==========================
folder                    holds                                                 provenance in `sources.tsv`
========================  ====================================================  ==========================
`data/government/`        a flag or emblem **exactly as a government site       the page URL and a stored
                          publishes it**                                        snapshot, ``web:<sha16>``
`data/reconstructed/`     **anything this project drew or assembled**: a flag   a *recipe* - every source,
                          composed from an official emblem on the field FOTW    the colours and proportions
                          describes, or drawn from a description                used - so it can be redone
========================  ====================================================  ==========================

A published file therefore always outranks a reconstruction of the same flag, a deck drops every
reconstruction by dropping one folder, and a file a person has checked is promoted to the
committed `assets/media/` with its row.

The rulings this module enforces, each on the attribution row, where the build reads them
(:func:`row_problems`, called by :func:`src.assets.attribution_for`):

- **No fair use.** A government image whose site states no licence is recorded as
  :data:`NO_LICENCE_STATED`, never ``Fair use`` - the fair-use precedent covers non-free uploads
  English Wikipedia holds itself and is not extended to government sites.
- **No Facebook**, and no other social media (:data:`SOCIAL_HOSTS`): neither as a source nor as a
  page to fetch. Only the government's own websites, gazettes and the like.
- **A government file names its page and the page's snapshot.** The page may change or vanish, and
  a government site cannot be re-fetched the way a Commons file can, so the snapshot is the
  citation.
- **A reconstruction carries its recipe** (:data:`RECIPE_REQUIRED`), in the row's `note` after
  :data:`RECIPE_MARK`.

The fetcher (:class:`Hosts`) is `src.fotw.Polite` generalised to many small sites: robots.txt read
per host and obeyed, Crawl-delay included; one request at a time, at least :data:`DELAY_SECONDS`
apart per host; the project's User-Agent; backoff on a 429 or a 5xx; redirects followed by hand so
every hop is checked against its own host's robots.txt. **No crawling**: a person or a reader finds
the page, and the tool fetches exactly that page and that file.
"""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import io
import re
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse
from . import pace, safewrite, snapshot
from . import datasets

GOVERNMENT_DIR = datasets.path("government")
RECONSTRUCTED_DIR = datasets.path("reconstructed")
# The layers are told apart by their folder's name, which is what `sources.tsv` sits in: the rules
# are the folder's, whatever path a config reaches it by.
GOVERNMENT_LAYER = GOVERNMENT_DIR.name
RECONSTRUCTED_LAYER = RECONSTRUCTED_DIR.name
# Every file fetched, chosen or not, under its hash; staging copies from here. No build reads it.
STORE_DIR = datasets.path("government_store")
STORE_INDEX = "index.tsv"
STORE_COLUMNS = ("url", "status", "sha", "file", "final_url", "fetched", "content_type", "bytes",
                 "code", "role", "page", "page_cite", "why")

# The licence of a government image whose site states none (no fair use, ruled 2026-09-27). Deliberately not
# `Fair use`: the two populations must stay apart the day the deck is shared.
NO_LICENCE_STATED = "No licence stated"
FAIR_USE = "Fair use"

SOCIAL_HOSTS = ("facebook.com", "fb.com", "fb.me", "fb.watch", "fbcdn.net", "fbsbx.com",
                "instagram.com", "cdninstagram.com", "twitter.com", "x.com", "t.co", "twimg.com",
                "tiktok.com", "youtube.com", "youtu.be", "ytimg.com", "linkedin.com", "t.me",
                "telegram.org", "telegram.me", "vk.com", "threads.net", "whatsapp.com", "wa.me",
                "pinterest.com", "snapchat.com")

DELAY_SECONDS = 5.0
BACKOFF_SECONDS = (10, 20, 40, 80)
TIMEOUT_SECONDS = 60
CONNECT_SECONDS = 15        # a small site that does not answer at all is told apart quickly
MAX_BYTES = 20_000_000
# Two bounds no per-read timeout gives (2026-10-18: a fetch from cotonou.mairie.bj sat 23 minutes): a
# `Retry-After` longer than this is a host to give up on, not one to sleep for; and a body still
# arriving after this many seconds, however steadily it trickles, is abandoned.
MAX_RETRY_AFTER_SECONDS = 120
BODY_DEADLINE_SECONDS = 600
MAX_REDIRECTS = 5
SHA_DIGITS = 16
CITE = re.compile(r"\bweb:[0-9a-f]{16}\b")

IMAGE_TYPES = {"image/svg+xml": "svg", "image/png": "png", "image/jpeg": "jpg", "image/jpg": "jpg",
               "image/gif": "gif", "image/webp": "webp"}


class GovernmentProblem(ValueError):
    pass


class RobotsRefused(GovernmentProblem):
    """robots.txt disallows the URL for this User-Agent: not fetched, and recorded as such."""


# ---------------------------------------------------------------------------- sources

def social_host(url: str) -> bool:
    host = (urlparse(str(url or "")).hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in SOCIAL_HOSTS)


def refuse_social(url: str) -> None:
    if social_host(url):
        raise GovernmentProblem(f"{url}: social media is not a source (no Facebook, no other "
                                "social media - only the government's own websites and gazettes)")


# ---------------------------------------------------------------------------- the recipe

RECIPE_MARK = "recipe:"
RECIPE_SEPARATOR = ";;"
# Every reconstruction, whatever it was made from.
RECIPE_REQUIRED = ("kind", "fotw", "fotw_cite", "fotw_quote", "field", "ratio")
EMBLEM_ON_FIELD = "emblem-on-field"
DRAWN = "drawn-from-description"
# **A clean emblem cut out of a lockup, an icon or a photograph** (ruled 2026-10-13 by Jens
# Nordmark (@nordmarj): "crop at >= 150 px" - a `data/reconstructed` file with its
# recipe where the clean emblem is at least ~150 px, empty below that). Nothing is drawn and no field
# is chosen, so FOTW, the field and the ratio do not apply: the recipe names the published original,
# where it is cited, and the box cut from it (:data:`RECIPE_CROPPED`).
CROPPED = "cropped-from-publication"
# **Our own redraws** (ruled 2026-10-23 by Jens Nordmark (@nordmarj)): a non-free picture with no free
# route is drawn again by hand as SVG, released CC0 - a flag or logo from its published design (`redrawn`),
# arms from their blazon (`redrawn-from-blazon`), an emblem built from photographs as flat shapes
# (`stylised-redraw-of-photo-collage`). **A simplification is fine, a changed shape is not.** Nothing is copied, so FOTW, the field and the
# ratio do not apply: the recipe names the picture looked at and where it is cited, the colours
# chosen, what was simplified and what lettering was left out or set as paths (:data:`RECIPE_REDRAWN`).
REDRAWN = "redrawn"
REDRAWN_FROM_BLAZON = "redrawn-from-blazon"
STYLISED_REDRAW = "stylised-redraw-of-photo-collage"
REDRAW_KINDS = (REDRAWN, REDRAWN_FROM_BLAZON, STYLISED_REDRAW)
RECIPE_KINDS = (EMBLEM_ON_FIELD, DRAWN, CROPPED, *REDRAW_KINDS)
# ... and a composed one also names the official artwork it placed, and how.
RECIPE_EMBLEM = ("emblem", "emblem_cite", "emblem_size", "placement")
# A crop's whole recipe, in place of RECIPE_REQUIRED.
RECIPE_CROPPED = ("kind", "original", "original_cite", "box", "size")
# Where a crop's original may be cited: a stored snapshot, or the Commons / Wikipedia file page.
ORIGINAL_CITE = re.compile(r"\bweb:[0-9a-f]{16}\b|^https://commons\.wikimedia\.org/wiki/File:"
                           r"|^https://en\.wikipedia\.org/wiki/File:"
                           # another wiki's local upload, under its own name for the file namespace
                           # (German Wikipedia's `Datei:` pages, the PD-Amtliches-Werk files)
                           r"|^https://[a-z-]{2,12}\.wikipedia\.org/wiki/(?:File|Datei|Fichier|Archivo|Ficheiro|Bestand|Plik|Файл):")
# A redraw's whole recipe, in place of RECIPE_REQUIRED; arms from a blazon also quote and cite it.
RECIPE_REDRAWN = ("kind", "design_from", "design_cite", "colours", "simplified", "lettering")
RECIPE_BLAZON = ("blazon", "blazon_cite")
# Where a blazon is cited: a stored snapshot (FOTW, a government page) or a stored Wikipedia revision.
BLAZON_CITE = re.compile(r"\bweb:[0-9a-f]{16}\b|\bwiki:[a-z-]+:\d+@\d+\b")
# A redraw is our own work, so its row says so (the same ruling).
REDRAW_LICENCE = "CC0"
# The renderer's own name (ruled 2026-11-09 by Jens Nordmark (@nordmarj)). A redraw
# of a design whose designer released it on condition of a caption credit carries that credit after `; ` ("Designed
# by Gerard V. Aflague"), only where a stored source names the designer for the picture redrawn (ruled 2026-11-22 by
# Jens Nordmark (@nordmarj), "Credit only where confirmed": none of Guam's redrawn village seals qualifies).
REDRAW_CREDIT = "drawn by World in Flashcards Map Renderer"
# A composition measured from the deck's current flag names that basis instead of FOTW's description.
RECIPE_FOTW = ("fotw", "fotw_cite", "fotw_quote")
RECIPE_BASIS = ("basis", "basis_cite")
BASIS_FILE = re.compile(r"^(?:assets/media|data/[a-z_]+)/[A-Za-z0-9._-]+$")
# A flag composed on our own redraw of its emblem cites that drawing by its staged path.
OWN_DRAWING = re.compile(r"^data/reconstructed/[A-Za-z0-9._-]+\.svg$")


def recipe_note(recipe: dict, prefix: str = "") -> str:
    """A recipe as a `note` cell: ``<prefix> recipe: key=value ;; key=value``, in a fixed order."""
    order = [*RECIPE_REQUIRED, *RECIPE_EMBLEM]
    keys = [k for k in order if k in recipe] + sorted(k for k in recipe if k not in order)
    parts = []
    for key in keys:
        value = " ".join(str(recipe[key]).split()).replace(RECIPE_SEPARATOR, ";")
        parts.append(f"{key}={value}")
    body = f"{RECIPE_MARK} " + f" {RECIPE_SEPARATOR} ".join(parts)
    return f"{prefix.strip()} {body}".strip()


def parse_recipe(note: str) -> dict[str, str]:
    """The recipe in a `note` cell, or ``{}`` where there is none."""
    note = str(note or "")
    at = note.find(RECIPE_MARK)
    if at < 0:
        return {}
    recipe = {}
    for part in note[at + len(RECIPE_MARK):].split(RECIPE_SEPARATOR):
        key, eq, value = part.strip().partition("=")
        if eq and key.strip():
            recipe[key.strip()] = value.strip()
    return recipe


def recipe_problems(recipe: dict) -> list[str]:
    kind = recipe.get("kind", "")
    if kind == CROPPED:
        problems = [f"recipe lacks `{k}`" for k in RECIPE_CROPPED if not recipe.get(k)]
        if recipe.get("original_cite") and not ORIGINAL_CITE.search(recipe["original_cite"]):
            problems.append("recipe `original_cite` is neither a stored snapshot cite (web:<16 hex>) "
                            "nor the original's file page")
        if recipe.get("original") and social_host(recipe["original"]):
            problems.append("recipe `original` is social media, which is not a source")
        return problems
    if kind in REDRAW_KINDS:
        needed = RECIPE_REDRAWN + (RECIPE_BLAZON if kind == REDRAWN_FROM_BLAZON else ())
        problems = [f"recipe lacks `{k}`" for k in needed if not recipe.get(k)]
        if recipe.get("design_cite") and not ORIGINAL_CITE.search(recipe["design_cite"]):
            problems.append("recipe `design_cite` is neither a stored snapshot cite (web:<16 hex>) "
                            "nor the design's file page")
        if recipe.get("blazon_cite") and not BLAZON_CITE.search(recipe["blazon_cite"]):
            problems.append("recipe `blazon_cite` is neither a stored snapshot cite (web:<16 hex>) "
                            "nor a stored Wikipedia revision (wiki:<wiki>:<pageid>@<revid>)")
        if recipe.get("design_from") and social_host(recipe["design_from"]):
            problems.append("recipe `design_from` is social media, which is not a source")
        return problems
    required = RECIPE_REQUIRED
    if kind == EMBLEM_ON_FIELD and recipe.get("basis"):
        # **A composition measured from the flag the deck already shows** (ruled 2026-10-23 by Jens Nordmark
        # (@nordmarj), EG-MT-f1): where FOTW describes no flag, the field, ratio and placement are measured off
        # that file, which `basis_cite` names, in place of FOTW's description.
        required = tuple(k for k in RECIPE_REQUIRED if k not in RECIPE_FOTW) + RECIPE_BASIS
        if recipe.get("basis_cite") and not (ORIGINAL_CITE.search(recipe["basis_cite"])
                                             or BASIS_FILE.match(recipe["basis_cite"])):
            problems = ["recipe `basis_cite` is neither a stored snapshot cite, a file page, nor a layer's file"]
        else:
            problems = []
        problems += [f"recipe lacks `{k}`" for k in required if not recipe.get(k)]
    else:
        problems = [f"recipe lacks `{k}`" for k in required if not recipe.get(k)]
    if kind and kind not in RECIPE_KINDS:
        problems.append(f"recipe kind {kind!r} is not one of {', '.join(RECIPE_KINDS)}")
    if kind == EMBLEM_ON_FIELD:
        problems += [f"recipe lacks `{k}`" for k in RECIPE_EMBLEM if not recipe.get(k)]
    if recipe.get("fotw_cite") and not CITE.search(recipe["fotw_cite"]):
        problems.append("recipe `fotw_cite` is not a stored snapshot cite (web:<16 hex>)")
    # The emblem placed may be a Commons file as well as a government site's (ruled 2026-10-13 by
    # Jens Nordmark (@nordmarj): Andorra's comús composed from the card's own emblem): cited, like a
    # crop's original, by a stored snapshot or by the file's own page.
    # ... or our own redraw of the emblem (2026-10-23), by its staged path.
    if recipe.get("emblem_cite") and not (ORIGINAL_CITE.search(recipe["emblem_cite"])
                                          or OWN_DRAWING.match(recipe["emblem_cite"])):
        problems.append("recipe `emblem_cite` is neither a stored snapshot cite (web:<16 hex>), "
                        "the emblem's file page, nor our own redraw in data/reconstructed/")
    for key in ("fotw", "emblem"):
        if recipe.get(key) and social_host(recipe[key]):
            problems.append(f"recipe `{key}` is social media, which is not a source")
    return problems


def row_problems(layer: str, row: dict) -> list[str]:
    """What is wrong with an attribution row, by the rules of the layer it sits in.

    ``layer`` is the folder's name; a row in any other folder has no rules here. Called by the
    build for every asset it takes from these two layers, so a row that breaks one of these rulings stops
    the asset rather than reaching a card.

    The FOTW layer (`data/fotw_images`, ruled 2026-10-19 by Jens Nordmark (@nordmarj)) has rules of its own, which
    :func:`src.fotw.row_problems` owns: FOTW's terms as the licence, and a credit naming the
    contributor and the site - a row without one is refused.
    """
    from .fotw import IMAGES_LAYER, row_problems as fotw_row_problems

    if layer == IMAGES_LAYER:
        return fotw_row_problems(row)
    if layer not in (GOVERNMENT_LAYER, RECONSTRUCTED_LAYER):
        return []
    problems = []
    source = str(row.get("source", "")).strip()
    licence = str(row.get("licence", "")).strip()
    note = str(row.get("note", ""))
    if not source.lower().startswith(("http://", "https://")):
        problems.append("`source` is not a URL")
    if social_host(source):
        problems.append(f"`source` {source} is social media, which is not a source")
    if not licence:
        problems.append(f"no `licence`: write what the site states, else `{NO_LICENCE_STATED}`")
    if licence.lower() == FAIR_USE.lower():
        problems.append(f"`{FAIR_USE}` is not used for a government image (no fair use); "
                        f"write `{NO_LICENCE_STATED}`")
    if layer == GOVERNMENT_LAYER and not CITE.search(note):
        problems.append("`note` cites no stored snapshot of the page (web:<16 hex>)")
    if layer == RECONSTRUCTED_LAYER:
        recipe = parse_recipe(note)
        if not recipe:
            problems.append(f"`note` carries no recipe (`{RECIPE_MARK} key=value {RECIPE_SEPARATOR} ...`)")
        else:
            problems += recipe_problems(recipe)
            if recipe.get("kind") in REDRAW_KINDS:
                if licence != REDRAW_LICENCE:
                    problems.append(f"a redraw is our own work: `licence` is `{REDRAW_LICENCE}`, not {licence!r}")
                credit = str(row.get("credit", "")).strip()
                if credit != REDRAW_CREDIT and not credit.startswith(REDRAW_CREDIT + "; "):
                    problems.append(f"a redraw's `credit` is `{REDRAW_CREDIT}`, a designer's credit after `; ` "
                                    "where the design's release asks for one")
    return problems


# ---------------------------------------------------------------------------- the network

class Hosts:
    """`fotw.Polite` for many hosts: robots.txt per host, and the delay per host.

    Works as the ``http`` argument of :func:`src.snapshot.store_web`, so a page is snapshotted
    through exactly the same rules as a file is fetched.
    """

    def __init__(self, http=None, delay: float = DELAY_SECONDS, sleep=time.sleep,
                 clock=time.monotonic, backoff=BACKOFF_SECONDS, log=print) -> None:
        if http is None:
            import requests

            http = requests.Session()
        from .wikidata import USER_AGENT

        self.http, self.delay, self.sleep, self.clock = http, delay, sleep, clock
        self.backoff, self.log, self.agent = backoff, log, USER_AGENT
        self.robots: dict[str, snapshot.Robots] = {}
        self.unreachable: dict[str, str] = {}
        self.delays: dict[str, float] = {}
        self._last: dict[str, float] = {}
        self.max_refusals: int | None = None          # a host's 429s and 503s in a row before an address is given up
        self.refusals: dict[str, int] = {}            # origin -> those since its last answer
        self.requests = 0

    @staticmethod
    def origin(url: str) -> str:
        parts = urlparse(url)
        return f"{parts.scheme}://{parts.netloc}".lower()

    def _wait(self, origin: str) -> None:
        last = self._last.get(origin)
        if last is not None:
            gap = self.delays.get(origin, self.delay) - (self.clock() - last)
            if gap > 0:
                self.sleep(gap)

    def _raw(self, url: str, headers: dict, **kwargs):
        """One request, polite and retried; no robots check, no redirects followed."""
        origin = self.origin(url)
        error: Exception | None = None
        for attempt in range(len(self.backoff) + 1):
            self._wait(origin)
            response = None
            try:
                response = self.http.get(url, headers=headers, allow_redirects=False,
                                         timeout=kwargs.get("timeout") or (CONNECT_SECONDS, TIMEOUT_SECONDS),
                                         stream=kwargs.get("stream", False))
            except Exception as exc:                  # noqa: BLE001 - requests' own errors, retried
                error = exc
            finally:
                self._last[origin] = self.clock()
                self.requests += 1
            status = getattr(response, "status_code", None)
            if status in pace.REFUSALS:
                self.refusals[origin] = self.refusals.get(origin, 0) + 1
                if self.max_refusals and self.refusals[origin] >= self.max_refusals:
                    self.log(f"  giving up on {url}: {self.refusals[origin]} refusals in a row")
                    return response
            elif response is not None:
                self.refusals.pop(origin, None)
            if response is not None and status != 429 and not 500 <= status < 600:
                return response
            if attempt == len(self.backoff):
                if response is not None:
                    return response
                raise error
            wait = self.backoff[attempt]
            asked = pace.asked_pause(response)
            if asked is not None:
                if asked > MAX_RETRY_AFTER_SECONDS:
                    self.log(f"  giving up on {url}: Retry-After {response.headers['Retry-After']}")
                    return response
                wait = max(wait, asked)
            self.log(f"  backing off {wait}s after {status or type(error).__name__} on {url}")
            self.sleep(wait)
        raise RuntimeError("unreachable")

    def robots_for(self, url: str) -> snapshot.Robots:
        origin = self.origin(url)
        if origin not in self.robots:
            self.robots[origin] = self._read_robots(origin)
            crawl = self.robots[origin].crawl_delay
            if crawl and crawl > self.delay:
                self.delays[origin] = crawl
        return self.robots[origin]

    def _read_robots(self, origin: str) -> snapshot.Robots:
        """The host's rules, a redirect of its robots.txt followed hop by hop. A robots.txt the host will not
        serve is never permission (RFC 9309 §2.3.1.4: an unreachable file means complete disallow); a bot-check
        503 is this case, as heraldry-wiki.com's challenge is."""
        where = origin + "/robots.txt"
        for _hop in range(MAX_REDIRECTS + 1):
            if social_host(where):
                return snapshot.Robots("", self.agent, unread=f"it redirects to {where}, which is not asked")
            try:
                response = self._raw(where, {"User-Agent": self.agent})
            except Exception as exc:                   # noqa: BLE001 - the host does not answer
                # Recorded, so no later request to the host waits out the whole backoff again.
                self.unreachable[origin] = f"{type(exc).__name__}: {exc}"
                return snapshot.Robots("", self.agent, unread="no answer")
            if response.status_code in (301, 302, 303, 307, 308) and response.headers.get("Location"):
                where = urljoin(where, response.headers["Location"])
                continue
            return snapshot.robots_rules(response.status_code, response.content, self.agent)
        return snapshot.Robots("", self.agent, unread="too many redirects")

    def allowed(self, url: str) -> bool:
        return self.robots_for(url).allowed(url)

    def get(self, url: str, headers: dict | None = None, timeout=None, stream: bool = False, **_):
        """A response for ``url``, redirects followed hop by hop; each hop must be allowed."""
        headers = {"User-Agent": self.agent, **(headers or {})}
        for _hop in range(MAX_REDIRECTS + 1):
            parts = urlparse(url)
            if parts.scheme not in ("http", "https") or not parts.hostname:
                raise GovernmentProblem(f"not an http(s) URL: {url!r}")
            refuse_social(url)
            allowed = self.allowed(url)
            if self.origin(url) in self.unreachable:
                raise GovernmentProblem(f"{self.origin(url)} does not answer "
                                        f"({self.unreachable[self.origin(url)][:120]})")
            if not allowed:
                raise RobotsRefused(f"{self.origin(url)}/robots.txt disallows {url}")
            response = self._raw(url, headers, timeout=timeout, stream=stream)
            if response.status_code in (301, 302, 303, 307, 308) and response.headers.get("Location"):
                url = urljoin(url, response.headers["Location"])
                continue
            return response
        raise GovernmentProblem(f"more than {MAX_REDIRECTS} redirects from {url}")


# ---------------------------------------------------------------------------- pages and files

def snapshot_page(hosts: Hosts, url: str, scope: str = "", why: str = "") -> dict:
    """Store the page a picture is published on, as `src.snapshot` stores any page: ``web:<sha16>``."""
    from . import snapshot

    refuse_social(url)
    return snapshot.store_web(url, scope=scope, why=why, http=hosts)


def _sniff(raw: bytes) -> str:
    head = raw[:512].lstrip()
    if head.startswith(b"\x89PNG"):
        return "png"
    if head.startswith(b"\xff\xd8"):
        return "jpg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if head[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "webp"
    if b"<svg" in raw[:4096]:
        return "svg"
    return ""


def load_index(root: Path = STORE_DIR) -> dict[str, dict]:
    path = Path(root) / STORE_INDEX
    if not path.exists():
        return {}
    rows = list(csv.DictReader(io.open(path, encoding="utf-8"), delimiter="\t"))
    return {row["url"]: row for row in rows}           # the last row for a URL wins


def _index(root: Path, row: dict) -> None:
    path = Path(root) / STORE_INDEX
    new = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    with io.open(path, "a", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        if new:
            writer.writerow(STORE_COLUMNS)
        writer.writerow([" ".join(str(row.get(c, "")).split()) for c in STORE_COLUMNS])


def fetch_file(hosts: Hosts, url: str, *, code: str = "", role: str = "", page: str = "",
               page_cite: str = "", why: str = "", root: Path = STORE_DIR, retry: bool = False,
               now: str | None = None) -> dict:
    """Fetch one image into the store, as served. Resumable: a URL already stored is not fetched.

    Every outcome is indexed - ``stored``, ``robots-disallowed``, ``social``, ``http-<status>``,
    ``not-an-image``, ``error`` - so a refusal is a recorded fact rather than a silence, and a rerun
    skips it unless ``retry``.
    """
    safewrite.refuse_reason(why)
    root = Path(root)
    held = load_index(root).get(url)
    if held and (held["status"] == "stored" or not retry):
        return held
    now = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    base = {"url": url, "fetched": now, "code": code, "role": role, "page": page,
            "page_cite": page_cite, "why": why}
    try:
        if social_host(url) or social_host(page):
            raise GovernmentProblem("social media")
        response = hosts.get(url, stream=True)
    except RobotsRefused as exc:
        row = {**base, "status": "robots-disallowed", "why": f"{why} | {exc}".strip(" |")}
        _index(root, row)
        return row
    except GovernmentProblem as exc:
        row = {**base, "status": "social" if "social" in str(exc) else "error",
               "why": f"{why} | {exc}".strip(" |")}
        _index(root, row)
        return row
    except Exception as exc:                           # noqa: BLE001 - a network failure, recorded
        row = {**base, "status": "error", "why": f"{why} | {type(exc).__name__}: {exc}".strip(" |")}
        _index(root, row)
        return row
    if response.status_code != 200:
        row = {**base, "status": f"http-{response.status_code}"}
        _index(root, row)
        return row
    raw = b""
    started = hosts.clock()
    for chunk in response.iter_content(65536):
        raw += chunk
        if len(raw) > MAX_BYTES:
            row = {**base, "status": "error", "why": f"{why} | over {MAX_BYTES:,} bytes".strip(" |")}
            _index(root, row)
            return row
        if hosts.clock() - started > BODY_DEADLINE_SECONDS:
            row = {**base, "status": "error",
                   "why": f"{why} | still arriving after {BODY_DEADLINE_SECONDS}s".strip(" |")}
            _index(root, row)
            return row
    kind = str(response.headers.get("Content-Type", "")).split(";")[0].strip().lower()
    ext = IMAGE_TYPES.get(kind) or ("" if kind.startswith("text/") else _sniff(raw))
    if not ext:
        row = {**base, "status": "not-an-image", "content_type": kind}
        _index(root, row)
        return row
    sha = hashlib.sha256(raw).hexdigest()[:SHA_DIGITS]
    root.mkdir(parents=True, exist_ok=True)
    name = f"{sha}.{ext}"
    (root / name).write_bytes(raw)
    row = {**base, "status": "stored", "sha": sha, "file": name,
           "final_url": getattr(response, "url", url) or url, "content_type": kind,
           "bytes": str(len(raw))}
    _index(root, row)
    return row


# A file a person downloaded in their own browser, where the site's robots.txt forbids this tool
# (every Turkish governorship keeps its files under a Disallowed `/kurumlar`). The
# fetcher never touches it; the file is indexed beside what the fetcher fetched, so the store holds
# one record of every file's provenance, and the status says who fetched it.
BY_HAND = "downloaded-by-hand"


def record_by_hand(path: Path, url: str, *, code: str, role: str, page: str, page_cite: str,
                   who: str, why: str = "", root: Path = STORE_DIR, now: str | None = None) -> dict:
    """Put a hand-downloaded file into the store under its hash and index it as :data:`BY_HAND`.

    No request is made. ``who`` names the person who downloaded it; ``page_cite`` is the stored
    snapshot of the page it was chosen from. Idempotent: the same URL and bytes are indexed once.
    """
    path, root = Path(path), Path(root)
    safewrite.refuse_reason(why)
    refuse_social(url)
    refuse_social(page)
    if not CITE.fullmatch(str(page_cite).strip()):
        raise GovernmentProblem(f"{page_cite!r} is not a stored snapshot cite (web:<16 hex>)")
    if not who.strip():
        raise GovernmentProblem("a hand download names the person who made it")
    raw = path.read_bytes()
    ext = _sniff(raw) or path.suffix.lower().lstrip(".")
    sha = hashlib.sha256(raw).hexdigest()
    held = load_index(root).get(url)
    if held and held.get("status") == BY_HAND and held.get("sha") == sha[:SHA_DIGITS]:
        return held
    root.mkdir(parents=True, exist_ok=True)
    name = f"{sha[:SHA_DIGITS]}.{ext}"
    if not (root / name).exists():
        shutil.copyfile(path, root / name)
    row = {"url": url, "status": BY_HAND, "sha": sha[:SHA_DIGITS], "file": name, "final_url": url,
           "fetched": now or datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "content_type": "", "bytes": str(len(raw)), "code": code, "role": role, "page": page,
           "page_cite": page_cite, "why": f"downloaded by hand by {who}; sha256 {sha}; {why}".strip("; ")}
    _index(root, row)
    return row


REJECTED_ROLES = {"flag": ("flag",), "emblem": ("arms", "seal", "emblem")}


def _stat_key(path: Path) -> tuple:
    st = Path(path).stat()
    return str(Path(path).resolve()), st.st_size, st.st_mtime_ns


_DIGESTS: dict[tuple, str] = {}
_THUMBS: dict[tuple, object] = {}


def _digest(path: Path) -> str:
    """A file's SHA-256, remembered for as long as its size and mtime stand: a staging run asks it
    of every file in every layer once per candidate."""
    key = _stat_key(path)
    if key not in _DIGESTS:
        _DIGESTS[key] = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    return _DIGESTS[key]


def _ink(picture):
    """The picture cropped to its ink: what is neither transparent nor near-white.

    `reattribute.thumbnail` fits a whole picture on white at 24 px, so two pictures that are mostly
    white field - a composed flag with a small emblem, a header lockup - came out within
    `infobox.SAME_PICTURE_AT` of each other whatever their emblems (measured on Turkey's composed
    flags: 3.7 to 5.1 between different provinces'). Cropped to the ink, the comparison is
    of the designs, and a flag with a full field of colour is unchanged by it.
    """
    from PIL import Image

    rgba = picture.convert("RGBA")
    flat = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    flat.alpha_composite(rgba)
    ink = flat.convert("L").point(lambda v: 255 if v < 235 else 0).getbbox()
    return rgba.crop(ink) if ink else rgba


def _open(path: Path):
    """`reattribute.open_any`, but an SVG drawn at 400 px: at its 96 px an emblem a fifth of a flag's
    height is some 20 px, and anti-aliasing alone moved one picture 9 from itself."""
    from .reattribute import open_any

    if Path(path).suffix.lower() == ".svg":
        from PIL import Image

        from .assets import AssetProblem, rasterise
        try:
            return Image.open(io.BytesIO(rasterise(Path(path), 400)))
        except AssetProblem:
            return None
    return open_any(path)


def _thumb(path: Path):
    from .reattribute import thumbnail

    key = _stat_key(path)
    if key not in _THUMBS:
        picture = _open(path)
        _THUMBS[key] = thumbnail(_ink(picture)) if picture is not None else None
    return _THUMBS[key]


def staging_problems(stored: Path, code: str, role: str, layers, source: str = "",
                     rejected_file: Path = datasets.resolve("assets/notes/rejected.tsv"),
                     legible: frozenset = frozenset()) -> list[str]:
    """The checks every file goes through before it is staged; a government site is not trusted
    more than Commons. Empty means none failed.

    - **`rejected.tsv`**: a row for this code, in a role filling this asset role, naming the file
      the source URL names - the fetches' own rule, by the file's name.
    - **Another region's file**: the same bytes anywhere in ``layers`` under another code, or the
      same picture (:data:`src.infobox.SAME_PICTURE_AT`) as another region of the same country.
    - **The national-flag refusal**: the same picture as the country's own flag or emblem -
      a governorship page shows the national arms and the crescent-and-star as readily as its own.

    ``legible`` names regions whose picture a person ruled kept unmasked because a Latin name is
    all that tells it from its siblings' (the 2026-09-26 Latin-legibility ruling; Turkey's 13 header
    lockups, ruled 2026-09-27 by Jens Nordmark (@nordmarj)). The picture comparison is at 24 px,
    where that name is a grey smear, so it is skipped **between two such regions only**: their
    difference is the lettering the ruling keeps. Everything else still applies to them - the same
    bytes, `rejected.tsv`, the national picture, and any region not ruled so.

    Currency is not decidable from the file: the page's date and the FOTW description it matches
    are recorded in the row, for the person who looks.
    """
    from .infobox import SAME_PICTURE_AT
    from .media import parse_asset_basename
    from .notedata import country_of, read_table
    from .reattribute import distance, thumbnail

    problems: list[str] = []
    stored = Path(stored)
    name = str(source or "").rsplit("/", 1)[-1].replace("_", " ").strip().lower()
    if name and Path(rejected_file).exists():
        header, rows = read_table(Path(rejected_file))
        for cells in rows:
            row = dict(zip(header, cells))
            if (row.get("code") == code and row.get("role") in REJECTED_ROLES.get(role, ())
                    and row.get("filename", "").replace("_", " ").strip().lower() == name):
                problems.append(f"rejected.tsv refuses {row['filename']} for {code} {row['role']}")
    digest = hashlib.sha256(stored.read_bytes()).hexdigest()
    country = country_of(code)
    mine = _open(stored)
    mine = thumbnail(_ink(mine)) if mine is not None else None
    for folder in layers:
        folder = Path(folder)
        if not folder.is_dir():
            continue
        for path in folder.iterdir():
            try:
                other, _, _, _ = parse_asset_basename(path.name)
            except Exception:                           # noqa: BLE001 - sources.tsv and the like
                continue
            if other == code or path.resolve() == stored.resolve():
                continue
            what = "the country's own" if other == country else "another region's"
            if _digest(path) == digest:
                problems.append(f"the same file as {path.as_posix()} ({what})")
                continue
            if mine is None or country_of(other) != country:
                continue
            if code in legible and other in legible:
                continue                          # told apart by the name the ruling keeps legible
            theirs = _thumb(path)
            if theirs is None:
                continue
            gap = distance(mine, theirs)
            if gap <= SAME_PICTURE_AT:
                problems.append(f"the same picture as {path.as_posix()} ({what}; distance {gap:.1f})")
    return problems


def stage(stored: Path, layer_dir: Path, code: str, role: str, ordinal: int, row: dict) -> Path:
    """Copy a stored or composed file into a staging layer under the naming grammar, with its row.

    ``row`` is checked by :func:`row_problems` for the layer first, so a row the build would refuse
    is never written. Another format of the same slot is removed, since the build takes the first
    extension it finds and two would leave which one a card shows to the order of a tuple.
    """
    from .commons import SOURCES_COLUMNS, add_sources, load_attribution_rows
    from .media import ASSET_EXTENSIONS, asset_basename

    layer_dir = Path(layer_dir)
    ext = Path(stored).suffix.lstrip(".").lower().replace("jpeg", "jpg")
    target = layer_dir / asset_basename(code, role, ordinal, ext)
    full = {c: str(row.get(c, "")) for c in SOURCES_COLUMNS}
    full["file"] = target.name
    problems = row_problems(layer_dir.name, full)
    if problems:
        raise GovernmentProblem(f"{target.name}: " + "; ".join(problems))
    layer_dir.mkdir(parents=True, exist_ok=True)
    for other in ASSET_EXTENSIONS:
        stale = layer_dir / asset_basename(code, role, ordinal, other)
        if stale != target and stale.exists():
            stale.unlink()
    if Path(stored).resolve() != target.resolve():
        shutil.copyfile(stored, target)
    rows = load_attribution_rows(layer_dir)
    for name in list(rows):
        if name != target.name and Path(name).stem == target.stem:
            rows.pop(name)
    _rewrite_sources(layer_dir, [*rows.values(), full])
    return target


def _rewrite_sources(layer_dir: Path, rows) -> None:
    from .commons import SOURCES_COLUMNS

    path = Path(layer_dir) / "sources.tsv"
    table = {r["file"]: [r.get(c, "") for c in SOURCES_COLUMNS] for r in rows if r.get("file")}
    with safewrite.text_file(path, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(SOURCES_COLUMNS)
        writer.writerows(sorted(table.values(), key=lambda r: r[0]))


def init_layer(layer_dir: Path) -> Path:
    """An empty staging layer: the folder and a `sources.tsv` with the checked layer's header."""
    from .commons import SOURCES_COLUMNS

    path = Path(layer_dir) / "sources.tsv"
    Path(layer_dir).mkdir(parents=True, exist_ok=True)
    if not path.exists():
        with safewrite.text_file(path, encoding="utf-8-sig", newline="") as handle:
            csv.writer(handle, delimiter="\t", lineterminator="\n").writerow(SOURCES_COLUMNS)
    return path


# ---------------------------------------------------------------------------- composing

COMPOSE_VERSION = 2
# 2: the emblem is clipped to its own box. Bartın's SVG is cropped by its viewBox to the logo above a
#    colour key, and resvg drew what lay outside the viewBox onto the field.


def _image_size(path: Path) -> tuple[float, float]:
    """The emblem's own width and height, in its own units: an SVG's viewBox, a raster's pixels."""
    if path.suffix.lower() == ".svg":
        from .assets import svg_text

        text = svg_text(path.read_bytes())
        box = re.search(r"""viewBox\s*=\s*["']\s*([-\d.eE+]+)[\s,]+([-\d.eE+]+)[\s,]+([\d.eE+]+)[\s,]+([\d.eE+]+)""", text)
        if box:
            return float(box.group(3)), float(box.group(4))
        w = re.search(r"""<svg\b[^>]*\bwidth\s*=\s*["']([\d.]+)""", text)
        h = re.search(r"""<svg\b[^>]*\bheight\s*=\s*["']([\d.]+)""", text)
        if w and h:
            return float(w.group(1)), float(h.group(1))
        raise GovernmentProblem(f"{path.name}: no viewBox or size to scale the emblem by")
    from PIL import Image

    with Image.open(path) as image:
        return float(image.width), float(image.height)


def _embedded(emblem: Path) -> tuple[str, str, str]:
    """The emblem as a data URI's media type and base64 body, and what was converted (else "")."""
    mime = {"svg": "image/svg+xml", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
            "gif": "image/gif", "webp": "image/webp"}[emblem.suffix.lower().lstrip(".")]
    raw, converted = emblem.read_bytes(), ""
    if mime == "image/jpeg":
        from PIL import Image

        with Image.open(emblem) as picture:
            if picture.mode == "CMYK":
                # resvg decodes a CMYK JPEG wrongly (Erzurum's logo comes out with a black band);
                # Pillow converts it as the asset pipeline does, and PNG keeps that exact.
                buffer = io.BytesIO()
                picture.convert("RGB").save(buffer, "PNG")
                raw, mime, converted = buffer.getvalue(), "image/png", "a CMYK JPEG, embedded as its RGB conversion in PNG"
    return mime, base64.b64encode(raw).decode("ascii"), converted


def compose_emblem_flag(emblem: Path, out: Path, ratio: tuple[int, int] = (2, 3),
                        field: str = "#FFFFFF", emblem_height: float = 0.5,
                        emblem_max_width: float = 0.8, height: float = 600.0) -> dict:
    """A flag: the official emblem, unchanged, centred on a plain field. Returns the geometry used.

    The emblem is embedded as it was published (a data URI), never redrawn, so the only things this
    project decides are the field and the emblem's size and position - which is what the recipe
    records. ``ratio`` is height : width. ``emblem_height`` is the emblem's height as a share of the
    field's, reduced where the emblem is so wide it would pass ``emblem_max_width`` of the width.
    """
    emblem, out = Path(emblem), Path(out)
    h_units, w_units = ratio
    width = height * w_units / h_units
    ew, eh = _image_size(emblem)
    box_h = height * emblem_height
    scale = min(box_h / eh, width * emblem_max_width / ew)
    draw_w, draw_h = ew * scale, eh * scale
    x, y = (width - draw_w) / 2, (height - draw_h) / 2
    mime, data, converted = _embedded(emblem)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
           f'width="{width:g}" height="{height:g}" viewBox="0 0 {width:g} {height:g}">\n'
           f'<!-- composed by World in Flashcards Map Renderer (compose v{COMPOSE_VERSION}): the emblem as '
           f'published, on a plain field -->\n'
           f'<clipPath id="emblem-box"><rect x="{x:.3f}" y="{y:.3f}" width="{draw_w:.3f}" '
           f'height="{draw_h:.3f}"/></clipPath>\n'
           f'<rect width="{width:g}" height="{height:g}" fill="{field}"/>\n'
           f'<image x="{x:.3f}" y="{y:.3f}" width="{draw_w:.3f}" height="{draw_h:.3f}" '
           f'clip-path="url(#emblem-box)" preserveAspectRatio="xMidYMid meet" xlink:href="data:{mime};base64,{data}"/>\n'
           f'</svg>\n')
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(svg, encoding="utf-8")
    return {"ratio": f"{h_units}:{w_units}", "field": field,
            "emblem_size": f"{draw_h / height:.3f} of the field's height, {draw_w / width:.3f} of its width",
            "placement": "centred", **({"emblem_converted": converted} if converted else {})}


# **Divided fields** (ruled 2026-10-13 by Jens Nordmark (@nordmarj): "extend the composer
# to draw tribands and diagonal fields, colours from each region's FOTW description"). Only the field
# is drawn, from plain geometry; the emblem is still embedded as published. Each kind and what its
# ``colours`` name, in order:
#
#   plain                one colour
#   triband-vertical     hoist, centre, fly            ``bands`` the widths, e.g. (2, 3, 2)
#   triband-horizontal   top, centre, bottom           ``bands`` the heights
#   per-bend             upper fly, lower hoist        divided by the line upper hoist -> lower fly
#   per-bend-sinister    upper hoist, lower fly        divided by the line lower hoist -> upper fly
#   bend                 upper fly, band, lower hoist  a band on the line upper hoist -> lower fly
#   bend-sinister        upper hoist, band, lower fly  a band on the line lower hoist -> upper fly
#
# A band's ``band_width`` is its width across the diagonal, as a share of the field's height.
DIVIDED_VERSION = 1
FIELD_KINDS = {"plain": 1, "triband-vertical": 3, "triband-horizontal": 3, "per-bend": 2,
               "per-bend-sinister": 2, "bend": 3, "bend-sinister": 3}
# How far an emblem in the centre band of a vertical triband may reach across it: never onto the
# outer bands, which FOTW's "in the centre of the yellow field" rules out.
CENTRE_BAND_FILL = 0.9
# An emblem drawn in one colour (FOTW's "the white logo" where only a coloured one is published):
# its ink is every pixel darker than white, opaque from a quarter darker on - so a logo published
# on a white ground loses the ground and keeps every mark. ``ink = clamp(TINT_GAIN * (1 - luma -
# TINT_FLOOR))``: the floor keeps a JPEG's near-white ground noise from showing as a faint box (seen
# on Faafu's logo, 2026-10-13).
TINT_GAIN = 4.0
TINT_FLOOR = 0.03
_HEX = re.compile(r"#[0-9A-Fa-f]{6}")


def _field_svg(kind: str, colours: list[str], width: float, height: float,
               bands=None, band_width: float = 0.0) -> tuple[str, str]:
    """The field's SVG shapes, and its description for the recipe's ``field``."""
    w, h = width, height
    if kind not in FIELD_KINDS:
        raise GovernmentProblem(f"field kind {kind!r} is not one of {', '.join(FIELD_KINDS)}")
    if len(colours) != FIELD_KINDS[kind]:
        raise GovernmentProblem(f"a {kind} field takes {FIELD_KINDS[kind]} colours, not {len(colours)}")
    bad = [c for c in colours if not _HEX.fullmatch(c)]
    if bad:
        raise GovernmentProblem(f"colours are written #RRGGBB: {bad}")
    named = " | ".join(c.upper() for c in colours)
    if kind == "plain":
        return f'<rect width="{w:g}" height="{h:g}" fill="{colours[0]}"/>\n', colours[0]
    if kind.startswith("triband"):
        bands = tuple(bands or (1, 1, 1))
        if len(bands) != 3 or min(bands) <= 0:
            raise GovernmentProblem(f"a triband takes three positive band widths, not {bands!r}")
        total, at, parts = float(sum(bands)), 0.0, []
        along = w if kind == "triband-vertical" else h
        for colour, share in zip(colours, bands):
            size = along * share / total
            if kind == "triband-vertical":
                parts.append(f'<rect x="{at:.3f}" y="0" width="{size:.3f}" height="{h:g}" fill="{colour}"/>\n')
            else:
                parts.append(f'<rect x="0" y="{at:.3f}" width="{w:g}" height="{size:.3f}" fill="{colour}"/>\n')
            at += size
        ratio = ":".join(f"{b:g}" for b in bands)
        return "".join(parts), f"{kind.split('-')[1]} triband {named}, bands {ratio}"
    sinister = kind.endswith("sinister")
    # The two triangles: the upper one first, as `colours` names them.
    if sinister:
        upper, lower = f"0,0 {w:g},0 0,{h:g}", f"{w:g},0 {w:g},{h:g} 0,{h:g}"
        line = (0.0, h, w, 0.0)
    else:
        upper, lower = f"0,0 {w:g},0 {w:g},{h:g}", f"0,0 {w:g},{h:g} 0,{h:g}"
        line = (0.0, 0.0, w, h)
    shapes = (f'<polygon points="{upper}" fill="{colours[0]}"/>\n'
              f'<polygon points="{lower}" fill="{colours[-1]}"/>\n')
    words = "lower hoist to upper fly" if sinister else "upper hoist to lower fly"
    if kind in ("per-bend", "per-bend-sinister"):
        return shapes, f"{kind}, divided {words}: {named}"
    if not 0 < band_width < 1:
        raise GovernmentProblem(f"a {kind} needs a band_width between 0 and 1 of the height")
    # The band is the diagonal stroked, carried past both corners and cut to the field.
    x1, y1, x2, y2 = line
    dx, dy = x2 - x1, y2 - y1
    run = (dx * dx + dy * dy) ** 0.5
    ex, ey = dx / run * h, dy / run * h
    shapes += (f'<clipPath id="field-box"><rect width="{w:g}" height="{h:g}"/></clipPath>\n'
               f'<line x1="{x1 - ex:.3f}" y1="{y1 - ey:.3f}" x2="{x2 + ex:.3f}" y2="{y2 + ey:.3f}" '
               f'stroke="{colours[1]}" stroke-width="{band_width * h:.3f}" clip-path="url(#field-box)"/>\n')
    return shapes, f"{kind}, a band {band_width:g} of the height wide, {words}: {named}"


def compose_flag(emblem: Path, out: Path, kind: str, colours, ratio: tuple[int, int] = (2, 3),
                 bands=None, band_width: float = 0.0, emblem_height: float = 0.5,
                 emblem_max_width: float = 0.8, rotation: float = 0.0, tint: str = "",
                 height: float = 600.0) -> dict:
    """A flag: the official emblem, unchanged, on a drawn field - plain, a triband or a diagonal.

    The emblem is centred on the flag (which is the centre band of a triband) and embedded as
    published, as :func:`compose_emblem_flag` does. ``rotation`` turns it about its centre, in
    degrees, clockwise as SVG counts (FOTW's Iraqi "logo placed diagonally"); the emblem is then
    sized so its **turned** box is at most ``emblem_height`` of the field's height and
    ``emblem_max_width`` of its width, and in a vertical triband at most :data:`CENTRE_BAND_FILL` of
    the centre band. ``tint`` draws the emblem's ink in that one colour (FOTW's "the white logo"):
    the artwork's bytes stay as published and the colour is an SVG filter, so the recipe can say
    exactly what was done. Deterministic: the same arguments write the same bytes.
    """
    import math

    emblem, out = Path(emblem), Path(out)
    h_units, w_units = ratio
    width = height * w_units / h_units
    shapes, field = _field_svg(kind, list(colours), width, height, bands, band_width)
    ew, eh = _image_size(emblem)
    turn = math.radians(rotation)
    cos, sin = abs(math.cos(turn)), abs(math.sin(turn))
    box_w, box_h = ew * cos + eh * sin, ew * sin + eh * cos
    max_w = width * emblem_max_width
    if kind == "triband-vertical":
        b = tuple(bands or (1, 1, 1))
        max_w = min(max_w, width * b[1] / sum(b) * CENTRE_BAND_FILL)
    scale = min(height * emblem_height / box_h, max_w / box_w)
    draw_w, draw_h = ew * scale, eh * scale
    cx, cy = width / 2, height / 2
    x, y = cx - draw_w / 2, cy - draw_h / 2
    mime, data, converted = _embedded(emblem)
    defs, use_filter = "", ""
    if tint:
        if not _HEX.fullmatch(tint):
            raise GovernmentProblem(f"the tint is written #RRGGBB, not {tint!r}")
        g = TINT_GAIN
        defs = (f'<filter id="tint" x="0" y="0" width="1" height="1" color-interpolation-filters="sRGB">\n'
                f'<feColorMatrix in="SourceGraphic" type="matrix" values="0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  '
                f'{-g * 0.2126:g} {-g * 0.7152:g} {-g * 0.0722:g} 0 {g * (1 - TINT_FLOOR):g}" result="ink"/>\n'
                f'<feComposite in="ink" in2="SourceAlpha" operator="in" result="mask"/>\n'
                f'<feFlood flood-color="{tint}"/>\n'
                f'<feComposite in2="mask" operator="in"/>\n'
                f'</filter>\n')
        use_filter = ' filter="url(#tint)"'
    turned = f' transform="rotate({rotation:g} {cx:.3f} {cy:.3f})"' if rotation else ""
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
           f'width="{width:g}" height="{height:g}" viewBox="0 0 {width:g} {height:g}">\n'
           f'<!-- composed by World in Flashcards Map Renderer (compose_flag v{DIVIDED_VERSION}): the emblem as '
           f'published, on a drawn field -->\n'
           f'{defs}{shapes}'
           f'<g{turned}>\n'
           f'<clipPath id="emblem-box"><rect x="{x:.3f}" y="{y:.3f}" width="{draw_w:.3f}" '
           f'height="{draw_h:.3f}"/></clipPath>\n'
           f'<image x="{x:.3f}" y="{y:.3f}" width="{draw_w:.3f}" height="{draw_h:.3f}" '
           f'clip-path="url(#emblem-box)"{use_filter} preserveAspectRatio="xMidYMid meet" '
           f'xlink:href="data:{mime};base64,{data}"/>\n'
           f'</g>\n'
           f'</svg>\n')
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(svg, encoding="utf-8")
    placement = "centred"
    if rotation:
        placement += f", turned {abs(rotation):g} degrees {'anticlockwise' if rotation < 0 else 'clockwise'}"
    geometry = {"ratio": f"{h_units}:{w_units}", "field": field,
                "emblem_size": (f"{draw_h / height:.3f} of the field's height, {draw_w / width:.3f} of its "
                                f"width" + (f" before turning; its turned box {box_h * scale / height:.3f} "
                                            f"of the height" if rotation else "")),
                "placement": placement}
    if tint:
        geometry["emblem_tint"] = (f"the emblem's ink drawn in {tint.upper()} (an SVG filter: clear up to "
                                   f"{TINT_FLOOR:.0%} darker than white, opaque from "
                                   f"{TINT_FLOOR + 1 / TINT_GAIN:.0%}; the published ground dropped)")
    if converted:
        geometry["emblem_converted"] = converted
    return geometry


# ---------------------------------------------------------------------------- command line

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.government", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    page = sub.add_parser("page", help="snapshot the page a picture is published on")
    page.add_argument("url")
    page.add_argument("--for", dest="scope", default="")
    page.add_argument("--why", default="")
    got = sub.add_parser("file", help="fetch one image into data/government_store/")
    got.add_argument("url")
    got.add_argument("--for", dest="code", default="")
    got.add_argument("--role", default="")
    got.add_argument("--page", default="")
    got.add_argument("--page-cite", default="")
    got.add_argument("--why", default="")
    got.add_argument("--retry", action="store_true")
    robots = sub.add_parser("robots", help="would robots.txt let this User-Agent fetch these URLs?")
    robots.add_argument("url", nargs="+")
    args = ap.parse_args(argv)
    hosts = Hosts()
    if args.command == "page":
        record = snapshot_page(hosts, args.url, args.scope, args.why)
        print(f"{record['cite']}  {record['title']}\n        {record['file']}")
    elif args.command == "file":
        row = fetch_file(hosts, args.url, code=args.code, role=args.role, page=args.page,
                         page_cite=args.page_cite, why=args.why, retry=args.retry)
        print(f"{row['status']}  {row.get('file', '')}  {args.url}")
        return 0 if row["status"] == "stored" else 1
    else:
        for url in args.url:
            print(f"{'allowed   ' if hosts.allowed(url) else 'DISALLOWED'}  {url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
