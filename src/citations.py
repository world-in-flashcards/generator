"""The sources a card's `#why` cites, as plain links in its `source` field.

Ruled 2026-11-15 by Jens Nordmark (@nordmarj): `#why` stays off the card (its prose is for whoever maintains the
tables), but **the sources it cites are listed in `source`, under a heading of their own**, beside
the map, picture and audio credits `source` carries. A learner gets the links, never the reasoning; the
reasoning stays in `regions.tsv`.

Every cite `#why` writes is turned into a link, and nothing else is:

- ``wiki:<wiki>:<pageid>@<revid>`` -> the revision that was read (``index.php?oldid=``), titled from the mirror's
  indexes (:func:`src.mirror.catalogue`); a page the indexes do not hold is titled by its id;
- ``web:<sha16>`` -> the URL the stored snapshot was fetched from (the `web` index), else the page's URL in
  the Flags of the World, Heraldry of the World or Vexilla Mundi index that cites its pages alike
  (:data:`COMPILERS`); one no index holds is left out and counted;
- ``geonames:<id>`` -> its GeoNames page (a link only: nothing is fetched from GeoNames);
- a bare Wikipedia or Wiktionary page URL -> **the revision the mirror stores of that page** (``index.php?oldid=``),
  matched on its title or a redirect's (requested 2026-11-22 by Jens Nordmark (@nordmarj), "make the wikipedia links
  more specific": on 2026-11-22, 3,422 such links pointed at the live page); a page the mirror
  does not hold stays as written;
- **one link for one page**: of a wiki page's revisions the newest, of an address spelled in two ways the first. Two
  pages of one site read as their addresses, so that no two links of an explanation read the same (:func:`_each_once`);
- any other bare URL as written, **except a link into the project's private repositories** (:data:`PRIVATE`), which a
  learner could not open.

**The indexes read are the data repo's published copies** (`assets/notes/mirrors/`, ruled 2026-12-13 by Jens Nordmark
(@nordmarj)), pinned by ``data.lock`` as the tables are: the same commits always give the same links, and a build needs no
mirror. The tools write the working indexes beside the mirrors; `src.fetchlist` writes the copies.

``data:<sha16>`` cites an evidence bundle of this project's own, not a source a learner can open: left out. A link is
listed for a field only where that field has a value on the card, fields sharing the same links listed together.

**A licence that asks for credit is credited where a shown field cites it** (ruled 2026-11-15 by Jens Nordmark
(@nordmarj)): a ``geonames:<id>`` cite adds GeoNames' CC BY 4.0 line, an ``overture:<id>`` cite (a capital point
Overture placed, OpenStreetMap's data) Overture's ODbL line, each once, after the values' links. An ``overture:`` cite
has no page a learner can open, so it is credited and never linked.
"""

from __future__ import annotations

import csv
import html
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote, urlsplit

from . import attribution, boundaries, geonames
from . import datasets

WIKI = re.compile(r"wiki:([a-z][a-z_-]*):(\d+)@(\d+)")
WEB = re.compile(r"web:([0-9a-f]{16})")
GEONAMES = re.compile(r"geonames:(\d+)")
OVERTURE = re.compile(r"overture:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
CITE = re.compile(rf"{WIKI.pattern}|{WEB.pattern}|{GEONAMES.pattern}|{attribution.URL.pattern}")

#: The credit each cited licence asks for, in the order written, keyed on the cite that brings it in.
CREDITS = ((GEONAMES, geonames.ATTRIBUTION), (OVERTURE, boundaries.OVERTURE_ATTRIBUTION))

#: The credit under the map, `mapCredit` (field 51; ruled 2026-11-15 by Jens Nordmark (@nordmarj)): the OSM
#: Foundation's attribution guideline asks for "OpenStreetMap" beside the work, the ODbL made clear - here by the
#: link its guideline names - and never behind a click, which the folded `source` is. Given to a card whose
#: `source` carries an Overture line (`OSM_MARK`): its map drew Overture's data, or a shown value cites it.
OSM_MARK = "© OpenStreetMap contributors"
MAP_CREDIT = 'Contains data from <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> (ODbL)'


def map_credit(source: str) -> str:
    """`mapCredit` for a card's finished `source`: the credit, or empty."""
    return MAP_CREDIT if OSM_MARK in (source or "") else ""


#: Links a learner could not open: the project's private repositories.
PRIVATE = ("https://github.com/nordmarj/geo-deck-generator", "https://github.com/world-in-flashcards/generator",
           "https://github.com/world-in-flashcards/workshop")

#: The heading `source`'s new group carries, and the card's name for each field it lists.
HEADING = "Values"
LABELS = {
    "placeEng": "English name", "placeOri": "Native name", "placeIPA": "Pronunciation",
    "capitalEng": "Capital", "capitalOri": "Capital's native name", "capitalIPA": "Capital's pronunciation",
    "capitalCoord": "Capital's location", "category": "Type", "status": "Status", "language": "Language",
    "otherLanguages": "Other languages", "currency": "Currency", "callingCode": "Calling code",
    "ccTld": "Internet domain", "note": "Note", "mem": "Mnemonic",
    **{f"descFlag{n}": f"Flag {n} caption" for n in range(1, 6)},
    **{f"descEmblem{n}": f"Emblem {n} caption" for n in range(1, 3)},
}


#: The flag and heraldry compilers' stores, whose pages are cited ``web:<sha16>`` like a snapshot's (`src.fotw`,
#: `src.hotw`, `src.vexilla`), in the order `src.reading` resolves such a cite: a cite the web index does not hold is
#: looked up in each store's `index.tsv` (a page served 200), then its `superseded.tsv` (a page read before it changed).
COMPILERS = ("fotw", "hotw", "vexilla")


def published(name: str) -> Path:
    """A mirror's folder of published indexes, laid out as the mirror's own folder is."""
    return datasets.tables("mirrors", name)


def compiler_urls(roots) -> dict[str, str]:
    """``sha16 -> url`` of every page the compilers' stores index, the first store naming a hash winning."""
    out: dict[str, str] = {}
    for root in roots:
        for name, need_ok in (("index.tsv", True), ("superseded.tsv", False)):
            path = Path(root) / name
            if not path.exists():
                continue
            with path.open(encoding="utf-8", newline="") as fh:
                for row in csv.DictReader(fh, delimiter="\t"):
                    sha, url = row.get("sha16") or "", row.get("url") or ""
                    if sha and url and (not need_ok or row.get("http_status") == "200"):
                        out.setdefault(sha, url)
    return out


def _host(wiki: str) -> str:
    if wiki.endswith("wiktionary"):
        return f"{wiki[:-len('wiktionary')]}.wiktionary.org"
    return f"{wiki}.wikipedia.org"


@dataclass
class Resolver:
    """Turns cites into ``(text, url)`` links; ``unresolved`` counts the cites it could not turn."""

    titles: dict[tuple[str, str], str] = field(default_factory=dict)
    web: dict[str, str] = field(default_factory=dict)
    unresolved: dict[str, int] = field(default_factory=dict)
    #: ``(wiki, title)`` -> the stored revision's ``(title, revid)``, a redirect's title included (:func:`_title_key`).
    revisions: dict[tuple[str, str], tuple[str, str]] = field(default_factory=dict)

    @classmethod
    def load(cls, mirror: Path | None = None, web: Path | None = None,
             compilers: tuple[Path, ...] | None = None) -> "Resolver":
        """The published indexes, or the folders given. A data checkout without them stops the run: every link would
        lose its title or be left out, and the deck would say nothing of it."""
        from . import mirror as mirror_mod
        from . import snapshot

        if mirror is None and not (published("wikipedia") / "index.tsv").exists():
            raise FileNotFoundError(f"no published mirror indexes at {datasets.tables('mirrors')}: "
                                    "update the data checkout to the commit data.lock pins")
        mirror, web = Path(mirror or published("wikipedia")), Path(web or published("web"))
        pages, _ = mirror_mod.catalogue(mirror)
        titles = {key: rec["title"] for key, rec in pages.items()}
        revisions = stored_revisions(mirror, pages)
        urls = {}
        index = web / snapshot.WEB_INDEX
        if index.exists():
            with index.open(encoding="utf-8", newline="") as fh:
                for row in csv.DictReader(fh, delimiter="\t"):
                    urls[row["sha"]] = row.get("final_url") or row.get("url") or ""
        for sha, url in compiler_urls(map(published, COMPILERS) if compilers is None else compilers).items():
            if not urls.get(sha):
                urls[sha] = url
        return cls(titles, urls, revisions=revisions)

    def _miss(self, kind: str) -> None:
        self.unresolved[kind] = self.unresolved.get(kind, 0) + 1

    def links(self, text: str) -> list[tuple[str, str]]:
        """Every page one explanation cites as ``(text, url)``, in the order written, each once."""
        out: dict[str, str] = {}
        for match in CITE.finditer(str(text or "")):
            cite = match.group(0)
            if wiki := WIKI.fullmatch(cite):
                name, pageid, revid = wiki.groups()
                host = _host(name)
                title = self.titles.get((name, pageid)) or f"page {pageid}"
                out.setdefault(f"https://{host}/w/index.php?oldid={revid}", f"{title} ({host.removesuffix('.org')})")
            elif web := WEB.fullmatch(cite):
                url = self.web.get(web.group(1))
                if url:
                    out.setdefault(url, _url_text(url))
                else:
                    self._miss("web")
            elif gn := GEONAMES.fullmatch(cite):
                out.setdefault(f"https://www.geonames.org/{gn.group(1)}", f"GeoNames {gn.group(1)}")
            elif cite.startswith(PRIVATE):
                self._miss("private")
            elif (page := wiki_page(cite)) and page in self.revisions:
                title, revid = self.revisions[page]
                host = _host(page[0])
                out.setdefault(f"https://{host}/w/index.php?oldid={revid}", f"{title} ({host.removesuffix('.org')})")
            else:
                out.setdefault(cite, _url_text(cite))
        return _each_once([(text, url) for url, text in out.items()])


def address(url: str) -> str:
    """A URL as a reader knows it: no ``https://www.``, no closing slash, its letters unescaped. Equal for two spellings
    of one address."""
    return unquote(re.sub(r"^https?://(?:www\.)?", "", url)).rstrip("/")


def _each_once(links: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """``links`` with one link for each page, the newest revision of a wiki's, and no two that read the same."""
    def revision(url: str) -> int:
        return int(url.partition("?oldid=")[2] or 0)

    pages: dict[tuple[str, str], str] = {}
    for text, url in links:
        page = text, text if text.endswith((".wikipedia)", ".wiktionary)")) else address(url)
        pages[page] = max(pages.get(page, url), url, key=revision)
    times = Counter(text for text, _page in pages)
    return [(text if times[text] == 1 else page, url) for (text, page), url in pages.items()]


def _title_key(title: str) -> str:
    """A page title as MediaWiki compares it: underscores as spaces, the first letter upper case."""
    title = " ".join(unquote(title).replace("_", " ").split())
    return title[:1].upper() + title[1:]


def wiki_page(url: str) -> tuple[str, str] | None:
    """``https://en.wikipedia.org/wiki/Kyiv#History`` -> ``("en", "Kyiv")``; a Wiktionary page's wiki is
    ``enwiktionary``; anything else, or a URL naming a revision already, -> None."""
    parts = urlsplit(url)
    host = parts.netloc.lower().removeprefix("www.")
    match = re.fullmatch(r"([a-z][a-z-]*)(?:\.m)?\.(wikipedia|wiktionary)\.org", host)
    if not match or not parts.path.startswith("/wiki/") or parts.query:
        return None
    wiki = match.group(1) + ("wiktionary" if match.group(2) == "wiktionary" else "")
    title = unquote(parts.path[len("/wiki/"):]).rstrip(":;,.")   # prose punctuation the URL pattern took along
    if title.count("(") > title.count(")"):                      # `..._(country` cut at its closing bracket
        title += ")"
    return wiki, _title_key(title)


def stored_revisions(root: Path, pages: dict) -> dict[tuple[str, str], tuple[str, str]]:
    """Every stored page's revision under its title, under each title its index rows redirect from, and under the title
    a reader's page was asked for by (`redirected_from`), read last: `Administrative divisions of Jordan` -> `Subdivisions
    of Jordan`."""
    from . import mirror as mirror_mod

    out: dict[tuple[str, str], tuple[str, str]] = {}
    for (wiki, _pageid), rec in pages.items():
        if not rec.get("revid"):
            continue
        # Two pages under one key: the one spelled as the key (Wiktionary's `Sal` before its `sal`), then the one an
        # earlier index names, so a card's own article before a page kept for a cite.
        key = (wiki, _title_key(rec["title"]))
        if key not in out or (out[key][0] != key[1] and rec["title"] == key[1]):
            out[key] = (rec["title"], rec["revid"])
    asked: list[tuple[str, dict]] = []
    for name in mirror_mod.INDEXES:
        path = Path(root) / name
        if not path.exists():
            continue
        with path.open(encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                rec = pages.get((row.get("wiki", ""), row.get("pageid", "")))
                if rec and row.get("redirected_from"):
                    asked.append((row["redirected_from"], rec))
                if rec and rec.get("revid") and row.get("title"):
                    out.setdefault((rec["wiki"], _title_key(row["title"])), (rec["title"], rec["revid"]))
    for title, rec in asked:
        if rec.get("revid"):
            out.setdefault((rec["wiki"], _title_key(title)), (rec["title"], rec["revid"]))
    return out


def _url_text(url: str) -> str:
    """What a link reads: a Wikipedia or Wiktionary page's title, a Wikidata item's id, else the site's host."""
    parts = urlsplit(url)
    host = parts.netloc.removeprefix("www.")
    if host.endswith((".wikipedia.org", ".wiktionary.org")) and parts.path.startswith("/wiki/"):
        return f"{unquote(parts.path[6:]).replace('_', ' ')} ({host.removesuffix('.org')})"
    if host == "wikidata.org" and parts.path.startswith("/wiki/"):
        return f"Wikidata {parts.path[6:]}"
    return host


def values_lines(reasons: dict[str, str], fields: dict[str, str], resolver: Resolver) -> list[str]:
    """One HTML line per group of fields sharing the same links: ``<i>Capital, Type</i>: <a ...>...</a>, ...``.

    ``reasons`` is a row's parsed `#why` (``field -> text``, :func:`src.attribution.parse`). Only a field with a value
    on the card is listed, in the card's field order (``fields``'s), and a field whose explanation cites nothing a
    learner can open is left out. The whole row's entry (``*``) stands in for no field here, unlike
    :meth:`src.notedata.NoteData.why`: on 2026-11-15 its 104 entries were all bookkeeping (a card re-keyed, a row
    moved), never a value's source.
    """
    grouped: dict[tuple, list[str]] = {}
    credits: list[str] = []
    for name in fields:
        if name not in LABELS or not str(fields[name]).strip() or not reasons.get(name):
            continue
        links = tuple(resolver.links(reasons[name]))
        if links:
            grouped.setdefault(links, []).append(LABELS[name])
        credits += [credit for cite, credit in CREDITS if cite.search(reasons[name]) and credit not in credits]
    lines = [f"<i>{html.escape(', '.join(labels), quote=False)}</i>: " + ", ".join(
        f'<a href="{html.escape(url)}">{html.escape(text, quote=False)}</a>' for text, url in links)
        for links, labels in grouped.items()]
    return lines + [html.escape(credit, quote=False) for credit in credits]


def headed(groups: list[tuple[str, list[str]]]) -> str:
    """`source`'s HTML: each non-empty group under its heading, its lines joined with ``<br>``, each line once."""
    out = []
    for heading, lines in groups:
        lines = list(dict.fromkeys(line for line in lines if line))
        if lines:
            out.append(f"<b>{html.escape(heading)}</b><br>" + "<br>".join(lines))
    return "<br>".join(out)
