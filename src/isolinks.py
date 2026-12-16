"""The ISO 3166-2 article on English Wikipedia as a route to a second-level unit's code (`secondlevel`, `ovt2-iso`).

**What the route reads.** The mirror stores each country's ISO 3166-2 article (`ISO 3166-2:MA`, a follow-up of kind
`iso3166-2` in `followup_index.tsv`), Wikipedia's copy of the register: a table row per code, the code in its first
cell and the unit's name in the next, linked to an article. The route reads that link for each code, and the code is
the unit's where the link reaches **the unit's own English article**: the article the unit's Wikidata item names,
as the mirror stored it for the item (`index.tsv`, `planned_index.tsv`: the item's sitelink, its page id and
revision). The unit's item is its Overture county's (`secondlevel._county_items`): a tier Overture draws has its own
division's item, any other unit the item of the county it matches on geometry. The code is read from the article's
table, never from Wikidata's `P300` and never from the indexes' code column, so the route is independent of
`ovt2-wd`; where the tier is not Overture's, the county's geometry is read too (`route`).

**Joined on page ids, never on a name.** A link names an article by its title. Where the mirror stores a page under
exactly that title, the link reaches that page; else the link is followed through **the stored answer of the
action API** for it (`resolve`, kept as received under `wikipedia/iso_links/`): a title that redirects reaches the
page the redirect points to, by its page id, and a title Wikipedia does not have reaches nothing. A link that reaches
a city's article (`Agadir`, where the unit is the prefecture) reaches another page id than the unit's, and gives
nothing. Two codes whose links reach one page give neither.

    uv run python -m src.isolinks --links MAR             # each code's link, the page it reaches, and the units
    uv run python -m src.isolinks --resolve MAR [--apply]  # ask the API for the links the mirror holds no page of

`--resolve` asks one request per 50 titles, one at a time, with the project's User-Agent, and stores nothing without
`--apply`.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from . import datasets

NAME = "ovt2-iso"
WIKI = "en"
KIND = "iso3166-2"
# Where the action API's answers on the articles' link titles are kept, one file per country and day.
RESOLVED = datasets.path("wikipedia/iso_links")
# The mirror's indexes of the pages it stores for an item, cards' and planned units' alike.
ITEM_INDEXES = ("index.tsv", "planned_index.tsv")
FOLLOWUP_INDEXES = ("followup_index.tsv", "planned_followup_index.tsv")

_LINK_RE = re.compile(r"\[\[([^\[\]|]+)(?:\|[^\[\]]*)?\]\]")


@dataclass(frozen=True)
class Link:
    """One row of the article's tables: the code, and the title its name cell links (as Wikipedia normalises a link's
    target: the part before any `#`, underscores as spaces, the first letter upper case)."""

    code: str
    title: str


@dataclass(frozen=True)
class Page:
    """A page of the mirror: its title, page id and revision, and its cite."""

    title: str
    pageid: int
    revid: int

    @property
    def cite(self) -> str:
        return f"wiki:{WIKI}:{self.pageid}@{self.revid}"


def normalised(title: str) -> str:
    """A link target as the wiki names its page: no section, single spaces for underscores, the first letter upper."""
    title = re.sub(r"[\s_]+", " ", title.split("#", 1)[0]).strip()
    return title[:1].upper() + title[1:]


def table_links(wikitext: str, alpha2: str) -> list[Link]:
    """Every table row of an ISO 3166-2 article whose first cell holds a code of the country (`{{mono|MA-AGD}}` or a
    bare `MA-05`), with the first link of the cell after it; a row whose name cell links nothing is left out. In the
    article's order."""
    code_re = re.compile(rf"\b({re.escape(alpha2)}-[A-Z0-9]{{1,3}})\b")
    out: list[Link] = []
    for row in re.split(r"\n\|-[^\n]*", wikitext):
        cells = [line[1:] for line in row.split("\n") if line.startswith("|") and not line.startswith(("|}", "|-"))]
        if len(cells) < 2:
            continue
        code = code_re.search(cells[0])
        link = _LINK_RE.search(cells[1])
        if code and link and not link.group(1).startswith(":"):
            out.append(Link(code.group(1), normalised(link.group(1))))
    return out


def _read_tsv(path: Path) -> list[dict[str, str]]:
    from .wikipedia import read_tsv

    return read_tsv(path)


def stored_article(iso3: str, dest: Path | None = None) -> tuple[Page, str]:
    """``(the page, its wikitext)``: the country's ISO 3166-2 article as the mirror stores it. Raises LookupError where
    the follow-up index lists none stored for the country."""
    dest = Path(_mirror() if dest is None else dest)
    for name in FOLLOWUP_INDEXES:
        for row in _read_tsv(dest / name):
            if row.get("kind") == KIND and row.get("scope") == iso3 and row.get("wiki") == WIKI and row.get("file"):
                record = json.loads((dest / row["file"]).read_text(encoding="utf-8"))
                return Page(record["title"], int(record["pageid"]), int(record["revid"])), record["wikitext"]
    raise LookupError(f"the mirror stores no ISO 3166-2 article for {iso3} ({' or '.join(FOLLOWUP_INDEXES)}, kind "
                      f"{KIND})")


def item_pages(dest: Path | None = None) -> tuple[dict[str, Page], dict[str, Page]]:
    """``({item: its English article}, {title: the page stored under it})`` from the mirror's item indexes: the page
    each item names, by its page id, and every English title the indexes store a page under. An item whose rows name
    two pages names none."""
    dest = Path(_mirror() if dest is None else dest)
    by_item: dict[str, set[Page]] = {}
    by_title: dict[str, Page] = {}
    for name in ITEM_INDEXES:
        for row in _read_tsv(dest / name):
            if row.get("wiki") != WIKI or not row.get("pageid") or not row.get("item"):
                continue
            page = Page(row["title"], int(row["pageid"]), int(row.get("revid") or 0))
            by_item.setdefault(row["item"], set()).add(page)
            by_title[page.title] = page
    return {item: next(iter(pages)) for item, pages in by_item.items()
            if len({p.pageid for p in pages}) == 1}, by_title


def resolved(iso3: str, dest: Path | None = None) -> tuple[dict[str, dict], str]:
    """``({title asked: {title, pageid, redirected_from} or {missing}}, the day it was asked)`` from the country's
    newest stored answer (`resolve`); empty where none is stored."""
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
                out[title] = {"missing": True, "title": target}
            else:
                out[title] = {"title": page["title"], "pageid": int(page["pageid"]),
                              "redirected_from": name if target != name else ""}
    return out, answer["asked"]


@dataclass(frozen=True)
class Reach:
    """Where a link of the article leads: the page id (None where it reaches nothing) and how, a clause of the `#why`."""

    pageid: int | None
    how: str


def reaches(links: list[Link], by_title: dict[str, Page], answers: dict[str, dict], asked: str) -> dict[str, Reach]:
    """``code -> Reach``: the page each code's link reaches, the mirror's page stored under the link's exact title, else
    the stored answer's page (a redirect followed), else none."""
    out: dict[str, Reach] = {}
    for link in links:
        if link.title in by_title:
            out[link.code] = Reach(by_title[link.title].pageid, f"links `{link.title}` for {link.code}")
            continue
        found = answers.get(link.title)
        if found is None:
            out[link.code] = Reach(None, f"links `{link.title}` for {link.code}, which the mirror stores no page under and no stored "
                                         f"answer resolves")
        elif found.get("missing"):
            out[link.code] = Reach(None, f"links `{link.title}` for {link.code}, which Wikipedia does not have (asked {asked})")
        elif found["redirected_from"]:
            out[link.code] = Reach(found["pageid"], f"links `{link.title}` for {link.code}, a redirect to `{found['title']}` (page "
                                                    f"{found['pageid']}, resolved {asked})")
        else:
            out[link.code] = Reach(found["pageid"], f"links `{link.title}` for {link.code} (page {found['pageid']}, asked {asked})")
    return out


def _mirror() -> Path:
    from . import wikipedia

    return Path(wikipedia.DEST)


def find(store, iso3: str, units, dest: Path | None = None, resolved_dest: Path | None = None) -> dict:
    """The route's search: each unit's Overture item (`secondlevel._county_items`), the item's English article, and
    the one code whose link in the article's tables reaches that article's page id."""
    from . import iso3166_2
    from .secondlevel import Answer, _county_items

    alpha2 = store.alpha3_to_alpha2().get(iso3, "")
    if not alpha2:
        raise LookupError(f"no ISO 3166-1 alpha-2 code for {iso3}, which its ISO 3166-2 codes open with")
    article, wikitext = stored_article(iso3, dest)
    links = table_links(wikitext, alpha2)
    by_item, by_title = item_pages(dest)
    answers, asked = resolved(iso3, resolved_dest)
    reach = reaches(links, by_title, answers, asked)
    codes_of: dict[int, list[str]] = {}
    for code, r in reach.items():
        if r.pageid is not None:
            codes_of.setdefault(r.pageid, []).append(code)
    where = f"the ISO 3166-2 article `{article.title}` ({article.cite})"
    found, missing = _county_items(store, iso3, units)
    out = {unit: Answer(None, why) for unit, why in missing.items()}
    for unit, (item, how, county) in found.items():
        page = by_item.get(item)
        if page is None:
            out[unit] = Answer(None, f"{county} names {item}, for which the mirror's indexes hold no English article")
            continue
        codes = sorted(codes_of.get(page.pageid, []))
        if len(codes) != 1:
            out[unit] = Answer(None, f"{county} names {item}, whose English article `{page.title}` ({page.cite}) "
                                     + (f"the links of {', '.join(codes)} all reach in {where}" if codes else
                                        f"no link of {where} reaches"))
            continue
        code = iso3166_2.current(codes[0])
        out[unit] = Answer(code, f"{how} has the English article `{page.title}` ({page.cite}), which {where} "
                                 f"{reach[codes[0]].how}"
                                 + ("" if code == codes[0] else f", which the register has replaced by {code}"))
    return out


def route(dataset: str = "ovt"):
    """The route as `secondlevel.Route`: it reads its codes from Wikipedia; a tier Overture does not draw reads
    Overture's counties too, to find a unit's item."""
    from .secondlevel import Route

    reads = frozenset({"Wikipedia"} | ({"Overture"} if dataset != "ovt" else set()))
    return Route(NAME, reads, lambda store, iso3, units: find(store, iso3, units))


def to_resolve(iso3: str, alpha2: str, dest: Path | None = None) -> list[str]:
    """The link titles of the country's article the mirror stores no page under, in the article's order."""
    _article, wikitext = stored_article(iso3, dest)
    _by_item, by_title = item_pages(dest)
    return list(dict.fromkeys(link.title for link in table_links(wikitext, alpha2) if link.title not in by_title))


def resolve(iso3: str, titles: list[str], today: str, http=None, ask=None, dest: Path | None = None) -> Path:
    """Asks the action API where each title leads (`prop=info`, redirects followed), 50 titles a request, and stores
    the answers as received with the titles and the day; `resolved` reads the newest. ``ask(titles) -> payload``
    stands in for the API."""
    from . import wikipedia

    if not titles:
        raise ValueError(f"no title of {iso3}'s article to resolve")
    if ask is None:
        session = http if http is not None else wikipedia._session()

        def ask(batch):
            return wikipedia.api(session, wikipedia.api_url(WIKI), {"action": "query", "prop": "info",
                                                                    "redirects": "1", "titles": "|".join(batch)})
    answers = [ask(batch) for batch in wikipedia.title_batches(titles)]
    path = Path(RESOLVED if dest is None else dest) / f"{iso3}-{today}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"asked": today, "wiki": WIKI, "titles": titles, "answers": answers},
                               ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    return path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.isolinks", description=__doc__.split("\n\n")[0])
    ap.add_argument("--links", metavar="ISO3", help="each code's link in the article and the page it reaches")
    ap.add_argument("--resolve", metavar="ISO3", help="ask the API for the link titles the mirror holds no page of")
    ap.add_argument("--apply", action="store_true", help="with --resolve: ask, and store the answer")
    args = ap.parse_args(argv)
    import pycountry

    iso3 = (args.links or args.resolve or "").upper()
    if not iso3:
        ap.error("--links or --resolve")
    country = pycountry.countries.get(alpha_3=iso3)
    if country is None:
        ap.error(f"{iso3} is no ISO 3166-1 alpha-3 code")
    if args.resolve:
        import datetime

        titles = to_resolve(iso3, country.alpha_2)
        print("\n".join(titles))
        if not args.apply:
            print(f"{len(titles)} title(s) to ask (dry run; --apply to ask and store)")
            return 0
        print(f"stored {resolve(iso3, titles, datetime.date.today().isoformat())}")
        return 0
    article, wikitext = stored_article(iso3)
    by_item, by_title = item_pages()
    answers, asked = resolved(iso3)
    titles = {p.pageid: (item, p.title) for item, p in by_item.items()}
    for code, r in reaches(table_links(wikitext, country.alpha_2), by_title, answers, asked).items():
        item, title = titles.get(r.pageid, ("", ""))
        print("\t".join([code, r.how, str(r.pageid or ""), item, title]))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
