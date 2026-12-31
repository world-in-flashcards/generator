"""A country's ISO 3166-2 article in English Wikipedia, read from the stored mirror: each code and the article it links.

The article `ISO 3166-2:XX` lists every code of the entry in a table, one row per code, the subdivision's name
linked to its own article (`| BD-05 || [[Bagerhat District|Bagerhat]]`). Read that way it is a source of codes
independent of Wikidata's `P300` and of every boundary dataset: **a code reaches a unit through the article it
links**, never through the name the row prints. The link is a page title, which identifies a page of the wiki the way
an id does; it is resolved to the stored page's id by the mirror's own index rows (a redirect included, where an
index row records it), and the page to its Wikidata item by the index rows that stored it as an item's sitelink.
No name is compared. A link the stored rows do not resolve is followed through **the action API's stored answer**
on its title, and where none is stored it is listed, not guessed.

What is read, all under `data/wikipedia/` (`src.wikipedia`):

- the article itself, the `iso3166-2` follow-up of the country in `followup_index.tsv`, cited by its revision;
- the pages' ids by title, from every index that names a stored page (`TITLE_INDEXES`): a row whose `why` says
  the title redirects, and a reader row's `redirected_from`, resolve a redirect's title to its target's id;
- the action API's answers on the titles no index resolves (`iso_links/<ISO3>-<day>.json`, the newest; `resolve`
  asks and stores them, kept as received): a title that redirects reaches its target's page id, one Wikipedia does
  not have reaches nothing;
- the pages' items, from the indexes that store an item's sitelink (`ITEM_INDEXES`: the cards' and the planned
  units').

`secondlevel` uses it as a route to a second-level unit's code (`secondlevel.ISO_ARTICLE`).

    uv run python -m src.isoarticle --resolve BGD            # the titles no stored row resolves (dry run)
    uv run python -m src.isoarticle --resolve BGD --apply    # ask the API (one request per 50 titles), store it
"""
from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass
from pathlib import Path

from . import datasets

MIRROR = datasets.path("wikipedia")
WIKI = "en"
# The follow-up kind under which the mirror stores a country's ISO 3166-2 article (`wikipedia.fetch_followups`).
ARTICLE_KIND = "iso3166-2"
ARTICLE_INDEX = "followup_index.tsv"
# Every index naming a stored page by title and id; a redirect's title is a row of its own with the target's id.
TITLE_INDEXES = ("index.tsv", "planned_index.tsv", "followup_index.tsv", "planned_followup_index.tsv",
                 "reader_index.tsv")
# The indexes whose rows are an item's own sitelink: the page is the item's article.
ITEM_INDEXES = ("index.tsv", "planned_index.tsv")
REDIRECT_WHY = "redirects to"
# Where the action API's answers on the article's link titles are kept, one file per country and day.
RESOLVED = datasets.path("wikipedia/iso_links")

_LINK_RE = re.compile(r"\[\[([^\[\]|]+)(?:\|[^\[\]]*)?\]\]")
# A code's cell, `{{mono|BD-A}}`; the first of a group of rows may open with the anchor the page's links lead to
# (`{{Anchor|N-Ire}}{{Mono|GB-ANN}}`).
_MONO_RE = re.compile(r"^(?:\{\{\s*anchor\s*\|[^{}]*\}\}\s*)?\{\{\s*mono\s*\|\s*([^{}|]+?)\s*\}\}$", re.IGNORECASE)


@dataclass(frozen=True)
class Link:
    """One code of the article and where its link leads: the title as linked, the stored page's id it resolves to
    (None where no stored row resolves it), whether through a redirect, the page's item (None where no index stores
    the page as an item's article), the day of the API's stored answer where that resolved it, and the stored
    page's revision (empty where no index row gives one, or two rows give different ones)."""

    code: str
    title: str
    pageid: str | None
    redirect: bool
    item: str | None
    answered: str = ""
    revid: str = ""

    @property
    def page(self) -> str:
        """The page's cite: ``wiki:<wiki>:<page id>@<revision>``, without the revision where none is stored."""
        return f"wiki:{WIKI}:{self.pageid}" + (f"@{self.revid}" if self.revid else "")


def normalise(title: str) -> str:
    """A link's target as the wiki reads it: the section dropped, underscores and runs of spaces as one space, a
    leading colon gone and the first letter capital (English Wikipedia's titles are case-sensitive after it)."""
    title = title.split("#", 1)[0].replace("_", " ").strip().lstrip(":").strip()
    title = re.sub(r"\s+", " ", title)
    return title[:1].upper() + title[1:]


def _read_tsv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return [{k: (v or "") for k, v in row.items()}
                for row in csv.DictReader(handle, delimiter="\t", quoting=csv.QUOTE_NONE)]


def stored_article(iso3: str, root: Path | None = None) -> dict:
    """The country's stored ISO 3166-2 article: its page record with a ``cite``. **Raises LookupError** where the
    mirror holds none (the follow-up was never fetched, or found no article) - never fetched here."""
    root = Path(MIRROR if root is None else root)
    rows = [r for r in _read_tsv(root / ARTICLE_INDEX)
            if r.get("kind") == ARTICLE_KIND and r.get("wiki") == WIKI and iso3 in r.get("scope", "").split()
            and r.get("file") and r.get("status", "stored") == "stored"]
    files = sorted({r["file"] for r in rows})
    if len(files) != 1:
        raise LookupError(f"{root / ARTICLE_INDEX}: {len(files)} stored ISO 3166-2 articles for {iso3} in {WIKI} "
                          f"Wikipedia ({', '.join(files) or 'none'}); the mirror's `{ARTICLE_KIND}` follow-up gives one")
    record = json.loads((root / files[0]).read_text(encoding="utf-8"))
    record["cite"] = f"wiki:{record['wiki']}:{record['pageid']}@{record['revid']}"
    return record


def _split_top(text: str) -> list[str]:
    """``text`` split at each ``|`` outside links and templates."""
    pieces, depth, start, i = [], 0, 0, 0
    while i < len(text):
        two = text[i:i + 2]
        if two in ("[[", "{{"):
            depth, i = depth + 1, i + 2
            continue
        if two in ("]]", "}}"):
            depth, i = max(depth - 1, 0), i + 2
            continue
        if text[i] == "|" and depth == 0:
            pieces.append(text[start:i])
            start = i + 1
        i += 1
    pieces.append(text[start:])
    return pieces


def _cells(row: list[str]) -> list[str]:
    """A table row's cells, each its content without the attributes (``lang="bn-Latn" | ...``)."""
    cells = []
    for line in row:
        if not line.startswith(("|", "!")) or line.startswith(("|-", "|}", "|+", "{|")):
            continue
        for cell in re.split(r"\|\||!!", line[1:]):
            cells.append(_split_top(cell)[-1].strip())
    return cells


def current_codes(wikitext: str) -> str:
    """The article's section `Current codes`, down to the next heading of its level: the codes in force, without the
    tables of deleted codes in `Changes`. The whole text where the article has no such section."""
    match = re.search(r"^(=+)\s*Current codes\s*\1\s*$", wikitext, re.MULTILINE | re.IGNORECASE)
    if match is None:
        return wikitext
    level = len(match.group(1))
    end = re.search(rf"^={{1,{level}}}[^=].*?={{1,{level}}}\s*$", wikitext[match.end():], re.MULTILINE)
    return wikitext[match.end():match.end() + end.start()] if end else wikitext[match.end():]


def code_links(wikitext: str, alpha2: str) -> dict[str, list[str]]:
    """``code -> [linked title, ...]`` from the tables of the article's current codes (`current_codes`): a row whose
    cell is a whole code of the country
    (``BD-05``, or ``{{mono|BD-A}}``) and the first article link of the cells after it. A link to another namespace
    (``File:``, ``Category:``) is no article's. A code no row links is left out; one two rows link differently lists
    both titles, and is the caller's to refuse."""
    code_re = re.compile(rf"^{re.escape(alpha2)}-[A-Z0-9]{{1,3}}$")
    out: dict[str, list[str]] = {}
    table_rows: list[list[str]] = []
    current: list[str] | None = None
    for raw in current_codes(wikitext).splitlines():
        line = raw.strip()
        if line.startswith("{|"):
            current = []
        elif line.startswith("|}"):
            if current:
                table_rows.append(current)
            current = None
        elif line.startswith("|-"):
            if current:
                table_rows.append(current)
            current = []
        elif current is not None:
            current.append(line)
    for row in table_rows:
        cells = _cells(row)
        for at, cell in enumerate(cells):
            mono = _MONO_RE.match(cell)
            code = (mono.group(1) if mono else cell).strip()
            if not code_re.match(code):
                continue
            title = next((normalise(m.group(1)) for later in cells[at + 1:] for m in _LINK_RE.finditer(later)
                          if ":" not in m.group(1).strip().lstrip(":")), None)
            if title is not None and title not in out.setdefault(code, []):
                out[code].append(title)
            break
    return out


def page_ids(wiki: str = WIKI, root: Path | None = None) -> dict[str, tuple[set[str], bool]]:
    """``title -> ({stored page id, ...}, whether a redirect's row gave it)`` over `TITLE_INDEXES`: a page's own
    title, a redirect's title the index records with the target's id, and a reader row's `redirected_from`."""
    root = Path(MIRROR if root is None else root)
    out: dict[str, tuple[set[str], bool]] = {}

    def add(title: str, pageid: str, redirect: bool) -> None:
        ids, was = out.get(normalise(title), (set(), False))
        ids.add(pageid)
        out[normalise(title)] = (ids, was or redirect)

    for name in TITLE_INDEXES:
        for r in _read_tsv(root / name):
            if r.get("wiki") != wiki or not r.get("pageid") or not r.get("file") or not r.get("title"):
                continue
            add(r["title"], r["pageid"], REDIRECT_WHY in r.get("why", ""))
            if r.get("redirected_from"):
                add(r["redirected_from"], r["pageid"], True)
    return out


def page_revisions(wiki: str = WIKI, root: Path | None = None) -> dict[str, str]:
    """``stored page id -> revision`` over `TITLE_INDEXES`. Where two rows give different revisions (a page fetched
    again under another index), the stored file's own decides, it being the one read; an id whose file names none of
    them is left out."""
    root = Path(MIRROR if root is None else root)
    seen: dict[str, set[str]] = {}
    files: dict[str, str] = {}
    for name in TITLE_INDEXES:
        for r in _read_tsv(root / name):
            if r.get("wiki") == wiki and r.get("pageid") and r.get("revid") and r.get("file"):
                seen.setdefault(r["pageid"], set()).add(r["revid"])
                files[r["pageid"]] = r["file"]
    out = {}
    for pageid, revs in seen.items():
        if len(revs) == 1:
            out[pageid] = next(iter(revs))
            continue
        stored = str(json.loads((root / files[pageid]).read_text(encoding="utf-8")).get("revid", ""))
        if stored in revs:
            out[pageid] = stored
    return out


def page_items(wiki: str = WIKI, root: Path | None = None) -> dict[str, set[str]]:
    """``stored page id -> {item, ...}`` over `ITEM_INDEXES`: the items whose article in ``wiki`` the page is."""
    root = Path(MIRROR if root is None else root)
    out: dict[str, set[str]] = {}
    for name in ITEM_INDEXES:
        for r in _read_tsv(root / name):
            if r.get("wiki") == wiki and r.get("pageid") and r.get("item") and REDIRECT_WHY not in r.get("why", ""):
                out.setdefault(r["pageid"], set()).add(r["item"])
    return out


def answered(iso3: str, dest: Path | None = None) -> tuple[dict[str, dict], str]:
    """``({title asked: {"title", "pageid", "redirected_from"} or {"missing": True, "title"}}, the day asked)`` from
    the country's newest stored answer of the action API (`resolve`); ``({}, "")`` where none is stored. A title the
    answer neither normalises, redirects nor lists is left out."""
    dest = Path(RESOLVED if dest is None else dest)
    stored = sorted(dest.glob(f"{iso3}-????-??-??.json"))
    if not stored:
        return {}, ""
    answer = json.loads(stored[-1].read_text(encoding="utf-8"))
    out: dict[str, dict] = {}
    for payload in answer["answers"]:
        query = payload.get("query", {})
        normal = {n["from"]: n["to"] for n in query.get("normalized", [])}
        redirects = {r["from"]: r["to"] for r in query.get("redirects", [])}
        pages = {p.get("title"): p for p in query.get("pages", [])}
        for title in answer["titles"]:
            name = normal.get(title, title)
            if name not in pages and name not in redirects:
                continue
            target = redirects.get(name, name)
            page = pages.get(target) or {}
            if not page or page.get("missing") or page.get("invalid") or "pageid" not in page:
                out[normalise(title)] = {"missing": True, "title": target}
            else:
                out[normalise(title)] = {"title": page["title"], "pageid": str(page["pageid"]),
                                         "redirected_from": name if target != name else ""}
    return out, answer["asked"]


def to_resolve(iso3: str, alpha2: str, root: Path | None = None) -> list[str]:
    """The titles the article's current codes link that no stored row resolves, in code order: what `resolve` asks."""
    record = stored_article(iso3, root)
    ids = page_ids(WIKI, root)
    return list(dict.fromkeys(title for _code, titles in sorted(code_links(record["wikitext"], alpha2).items())
                              for title in titles if title not in ids))


def resolve(iso3: str, titles: list[str], today: str, ask=None, dest: Path | None = None) -> Path:
    """Asks English Wikipedia's action API where each title leads (`prop=info`, redirects followed), 50 titles a
    request, and stores the answers as received with the titles and the day, beside the other countries' (the same
    shape, so either reader reads it). ``ask(titles) -> payload`` stands in for the API. Never overwrites a stored
    answer."""
    from . import wikipedia

    if not titles:
        raise ValueError(f"no title of {iso3}'s article to resolve")
    if ask is None:
        session = wikipedia._session()

        def ask(batch):
            return wikipedia.api(session, wikipedia.api_url(WIKI), {"action": "query", "prop": "info",
                                                                    "redirects": "1", "titles": "|".join(batch)})
    answers = [ask(batch) for batch in wikipedia.title_batches(titles)]
    path = Path(RESOLVED if dest is None else dest) / f"{iso3}-{today}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps({"asked": today, "wiki": WIKI, "titles": titles, "answers": answers},
                                ensure_ascii=False, indent=1))
    return path


def links(iso3: str, alpha2: str, root: Path | None = None,
          resolved: Path | None = None) -> tuple[list[Link], list[str], str]:
    """``(the article's codes with where their links lead, the codes refused and why, the article's cite)``. A code
    is refused where two rows link it differently, its link resolves to two pages, or its page is two items'. A link
    no stored row resolves is followed through the API's stored answer (`answered`)."""
    record = stored_article(iso3, root)
    ids, items, revs = page_ids(WIKI, root), page_items(WIKI, root), page_revisions(WIKI, root)
    api, asked = answered(iso3, resolved)
    out, refused = [], []
    for code, titles in sorted(code_links(record["wikitext"], alpha2).items()):
        if len(titles) != 1:
            refused.append(f"{code}: the article links it to {len(titles)} pages ({'; '.join(titles)})")
            continue
        (title,) = titles
        found, redirect = ids.get(title, (set(), False))
        if not found and "pageid" in api.get(title, {}):
            named = sorted(items.get(api[title]["pageid"], ()))
            if len(named) > 1:
                refused.append(f"{code}: `{title}` is the article of {len(named)} items ({', '.join(named)})")
            else:
                out.append(Link(code, title, api[title]["pageid"], bool(api[title]["redirected_from"]),
                                named[0] if named else None, asked, revs.get(api[title]["pageid"], "")))
            continue
        if len(found) > 1:
            refused.append(f"{code}: `{title}` resolves to {len(found)} stored pages ({', '.join(sorted(found))})")
            continue
        pageid = next(iter(found), None)
        named = sorted(items.get(pageid, ())) if pageid else []
        if len(named) > 1:
            refused.append(f"{code}: `{title}` is the article of {len(named)} items ({', '.join(named)})")
            continue
        out.append(Link(code, title, pageid, redirect, named[0] if named else None,
                        revid=revs.get(pageid, "") if pageid else ""))
    return out, refused, record["cite"]


def main(argv: list[str] | None = None) -> int:
    import argparse
    import datetime

    import pycountry

    ap = argparse.ArgumentParser(prog="python -m src.isoarticle", description=__doc__.split("\n\n")[0])
    ap.add_argument("--resolve", metavar="ISO3", required=True,
                    help="the link titles of the country's article no stored row resolves")
    ap.add_argument("--apply", action="store_true", help="ask the action API for them, and store its answer")
    args = ap.parse_args(argv)
    iso3 = args.resolve.upper()
    country = pycountry.countries.get(alpha_3=iso3)
    if country is None:
        ap.error(f"{iso3} is no ISO 3166-1 alpha-3 code")
    titles = to_resolve(iso3, country.alpha_2)
    print("\n".join(titles))
    if not args.apply:
        print(f"{len(titles)} title(s) to ask (dry run; --apply to ask and store)")
        return 0
    print(f"stored {resolve(iso3, titles, datetime.date.today().isoformat())}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    import sys

    sys.exit(main())
