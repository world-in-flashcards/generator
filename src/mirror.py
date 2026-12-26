"""The stored Wikipedia mirror as tools a reader can call: search, read, orient.

`data/wikipedia/` holds every region's English and native article and the followups (capitals,
flag and arms pages, subdivision lists), each pinned to a revision. A reader - a person, or a
model given these as function-calling tools - reaches it through three calls, and every read
returns a `cite` string, `wiki:<wiki>:<pageid>@<revid>`, which is what a `#why` records so a later
reader can fetch exactly what was read.

**Offline on purpose.** A live search would answer better today and be uncheckable tomorrow, and
it would break the one guard that makes a farmed-out reading safe: a quote must be text that was
actually supplied (:func:`src.categoryread.unsupplied`). Nothing here writes or reaches the network.

Two defects are easy to make here, and the tests guard both:

- **Columns come from each index's header row, never from positions.** Hardcoded, the `file`
  column was wrong for `index.tsv` alone, so every *unit* article was unreadable while every list
  article worked - which reads as a patchy mirror rather than a bug.
- **A code's country is not its prefix.** `GM-B` is The Gambia and `MLT.1_1` is Malta, so a
  followup's scope resolves through :func:`notedata.country_of` like everything else here.
"""

from __future__ import annotations

import functools
import json
import re
from pathlib import Path

from src import notedata
from . import datasets

MIRROR = datasets.path("wikipedia")
# `reader_index.tsv` holds the pages a reader stored with `src.snapshot`. It is a file of its own
# because `wikipedia.fetch_followups` rewrites `followup_index.tsv` per kind and drops any row it did
# not produce itself, which would take a reader's pages with it.
# `wiktionary_index.tsv` holds the Wiktionary entries `src.wiktionary` stored for the IPA reading
# (2026-10-18), under the wiki codes `<lang>wiktionary`; their cite is `wiki:enwiktionary:<pageid>@<revid>`.
INDEXES = ("index.tsv", "followup_index.tsv", "reader_index.tsv", "wiktionary_index.tsv")
NEEDED = ("wiki", "title", "pageid", "revid", "file")
# The country-level followup kinds of `src.wikipedia` (2026-09-26): filed under the country's
# alpha-3, or under `*` for a page about every country. `*` is its own catalogue key, so
# `notedata.country_of("*")` returning `*` unchanged is what files them.
COUNTRY_KINDS = ("iso3166-2", "languages", "flag-gallery", "reference")
GLOBAL_SCOPE = "*"


@functools.lru_cache(maxsize=None)
def _country_of(code: str) -> str:
    try:
        return notedata.country_of(code) or ""
    except Exception:          # noqa: BLE001 - an unresolvable scope is simply not filed
        return ""


@functools.lru_cache(maxsize=4)
def catalogue(root: Path = MIRROR) -> tuple[dict, dict]:
    """(pages keyed on (wiki, pageid), [(wiki, pageid)] keyed on alpha-3) over every index."""
    pages: dict[tuple[str, str], dict] = {}
    by_country: dict[str, list] = {}
    for name in INDEXES:
        path = Path(root) / name
        if not path.exists():
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        if not lines:
            continue
        at = {col: i for i, col in enumerate(lines[0].split("\t"))}
        if not all(c in at for c in NEEDED):
            continue
        scope_col = at.get("code", at.get("scope", 0))
        for line in lines[1:]:
            f = line.split("\t")
            if len(f) <= max(at[c] for c in NEEDED):
                continue
            wiki, pageid, file = f[at["wiki"]], f[at["pageid"]], f[at["file"]]
            if not pageid or not file:
                continue
            key = (wiki, pageid)
            # A redirect and its target are two rows with one pageid - `List of historic states
            # of Italy` and `List of historical states of Italy` - so a page is keyed once and
            # takes its title from the row that is not the redirect, whichever comes first.
            redirect = "redirects to" in (f[at["why"]] if "why" in at and len(f) > at["why"] else "")
            if key in pages:
                if not redirect and pages[key].get("redirect"):
                    pages[key].update(title=f[at["title"]], redirect=False)
            else:
                pages[key] = {
                    "wiki": wiki, "title": f[at["title"]], "pageid": pageid,
                    "revid": f[at["revid"]], "file": file, "scope": f[scope_col],
                    "kind": f[at["kind"]] if "kind" in at else "region", "redirect": redirect}
            for scope in f[scope_col].split():         # a followup's scope may name several
                iso3 = f[at["country"]] if "country" in at else _country_of(scope)
                if iso3 and key not in by_country.setdefault(iso3, []):
                    by_country[iso3].append(key)
    return pages, by_country


# The tags taken out before anything else, in one left-to-right pass, as MediaWiki's preprocessor
# reads them: whichever opens first is taken whole, so a ref inside a comment goes with the comment
# and a comment inside a ref with the ref. A self-closing tag is tried before the open form at the
# same place: `<ref name="x" />` read as an opening tag would take everything up to the next
# `</ref>` with it, often whole sections. `\b` keeps `<ref` from matching `<references`, which has
# alternatives of its own. A nowiki span is literal text, kept as it stands, so that a ref or a
# comment written inside one is not taken for a real one. Tag names are case-insensitive, as in
# MediaWiki.
_TAGS = re.compile(
    r"(?P<keep><nowiki\b[^>]*?/\s*>|<nowiki\b[^>]*>.*?</nowiki\s*>)"
    r"|<!--.*?-->"
    r"|<ref\b[^>]*?/\s*>"
    r"|<ref\b[^>]*>.*?</ref\s*>"
    r"|<references\b[^>]*?/\s*>"
    r"|<references\b[^>]*>.*?</references\s*>"
    r"|<ref\b[^>]*>",                  # an opening ref never closed: the tag alone
    re.S | re.I)


def _drop_tag(m: re.Match) -> str:
    return m.group("keep") or " "


def clean_wikitext(text: str) -> str:
    """Wikitext knocked back to readable prose. Refs and comments go before templates, because a
    ref is full of them; templates take five passes, because an infobox nests and one pass strips
    only the innermost."""
    text = _TAGS.sub(_drop_tag, text)
    for _ in range(5):
        text = re.sub(r"\{\{[^{}]*\}\}", " ", text)
    text = re.sub(r"\{\|.*?\|\}", " ", text, flags=re.S)
    text = re.sub(r"\[\[(?:File|Image|Archivo|Fichier|Datei|ملف)[^\]]*\]\]", " ", text)
    text = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"'''?", "", text)
    return re.sub(r"\n{3,}", "\n\n", text)


def lead(text: str, limit: int = 900) -> str:
    """The first paragraph of prose in cleaned wikitext."""
    for para in (p.strip() for p in text.split("\n")):
        if len(para) > 120 and not para.startswith(("|", "!", "{", "[", "*", ":", "=")):
            return " ".join(para.split())[:limit]
    return ""


def cite(rec: dict, root: Path = MIRROR) -> str:
    """The cite of the revision a catalogue row's ``file`` holds. The row's own ``revid`` is the one its index's fetch
    stored: a later fetch of the page under another index moves the file and not this row, and a reader is given the
    file's text. The row's is taken where the file cannot be read or names none."""
    try:
        revid = json.loads((Path(root) / rec["file"]).read_text(encoding="utf-8")).get("revid")
    except (OSError, ValueError):
        revid = None
    return f"wiki:{rec['wiki']}:{rec['pageid']}@{revid or rec['revid']}"


def _cleaned(rec: dict, root: Path) -> str | None:
    """A stored page's text, cleaned but with its paragraphs intact; None if unreadable.

    A Wiktionary entry is read as its revision renders (its `rendered` text): its pronunciations
    come from templates such as `{{mk-IPA}}`, which leave no transcription in the wikitext."""
    try:
        stored = json.loads((Path(root) / rec["file"]).read_text(encoding="utf-8"))
        raw = stored["wikitext"]
    except (OSError, ValueError, KeyError):
        return None
    if stored.get("rendered"):
        return stored["rendered"]
    return clean_wikitext(raw)


def article_lead(pageid: str, wiki: str = "en", limit: int = 900, root: Path = MIRROR) -> str:
    """A stored article's opening paragraph - taken before the text is flattened, since
    flattening is what removes the paragraph breaks `lead` looks for."""
    rec = catalogue(Path(root))[0].get((wiki, str(pageid)))
    text = _cleaned(rec, root) if rec else None
    return lead(text, limit) if text else ""


def search_mirror(query: str, wiki: str = "en", limit: int = 15, root: Path = MIRROR) -> dict:
    """Stored article titles containing `query`, case-insensitively, shortest first."""
    pages, _ = catalogue(Path(root))
    q = (query or "").lower().strip()
    hits = sorted((r for (w, _p), r in pages.items() if w == wiki and q in r["title"].lower()),
                  key=lambda r: (len(r["title"]), r["title"]))
    return {"query": query, "wiki": wiki, "found": len(hits),
            "titles": [{"title": r["title"], "pageid": r["pageid"], "kind": r["kind"],
                        "for": r["scope"]} for r in hits[:limit]]}


def list_country_pages(iso3: str, limit: int = 60, root: Path = MIRROR) -> dict:
    """Every stored page filed under a country: its units, their capitals, its lists, and the
    country-level pages (`iso3166-2`, `languages`, `flag-gallery`). Those come first, since a
    country's own units can run past `limit`. The pages about every country - scope `*`, kinds
    `reference` and `languages` - are listed apart under `global`; `iso3="*"` lists only them."""
    pages, by_country = catalogue(Path(root))
    key = (iso3 or "").upper()
    recs = [pages[k] for k in by_country.get(key, [])]
    recs.sort(key=lambda r: (r["kind"] not in COUNTRY_KINDS, r["wiki"] != "en", r["kind"], r["title"]))
    out = {"iso3": iso3, "found": len(recs),
           "pages": [{"title": r["title"], "pageid": r["pageid"], "wiki": r["wiki"],
                      "kind": r["kind"], "for": r["scope"]} for r in recs[:limit]]}
    if key != GLOBAL_SCOPE:
        out["global"] = [{"title": r["title"], "pageid": r["pageid"], "wiki": r["wiki"], "kind": r["kind"]}
                         for r in sorted((pages[k] for k in by_country.get(GLOBAL_SCOPE, [])),
                                         key=lambda r: (r["kind"], r["title"]))]
    return out


def read_article(pageid: str = "", title: str = "", wiki: str = "en", find: str = "",
                 chars: int = 3500, root: Path = MIRROR) -> dict:
    """An article's text and the `cite` naming its revision. With `find`, the passages around a
    keyword instead of the opening, which is what makes a long list article usable."""
    pages, _ = catalogue(Path(root))
    rec = pages.get((wiki, str(pageid))) if pageid else None
    if rec is None and title:
        want = title.lower().strip()
        rec = next((r for (w, _p), r in pages.items()
                    if w == wiki and r["title"].lower() == want), None)
    if rec is None:
        return {"error": f"no stored page for pageid={pageid!r} title={title!r} wiki={wiki!r}; "
                         f"use search_mirror to find one"}
    text = _cleaned(rec, root)
    if text is None:
        return {"error": f"{rec['title']}: stored page unreadable"}
    if find:
        windows: list[tuple[int, int]] = []
        for m in re.finditer(re.escape(find.lower()), text.lower()):
            a, b = max(0, m.start() - 350), min(len(text), m.end() + 350)
            if windows and a <= windows[-1][1]:
                windows[-1] = (windows[-1][0], b)
            else:
                windows.append((a, b))
            if sum(y - x for x, y in windows) > chars:
                break
        body = ("\n...\n".join(text[a:b] for a, b in windows) if windows
                else f"(the word {find!r} does not occur; the opening follows)\n" + text[:chars])
    else:
        body = text[:chars]
    return {"title": rec["title"], "wiki": rec["wiki"], "pageid": rec["pageid"],
            "cite": cite(rec, root),
            "chars_total": len(text), "text": " ".join(body.split())}


# The same three calls as a function-calling schema, for a model that reads through them.
TOOLS = [
    {"type": "function", "function": {
        "name": "search_mirror",
        "description": "Search the titles of the locally stored Wikipedia articles, e.g. for a "
                       "list article such as 'Provinces of X' or one unit's own article.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "substring to match in the title"},
            "wiki": {"type": "string", "description": "wiki code, default 'en'"}},
            "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "list_country_pages",
        "description": "List every stored article filed under a country's ISO3 code - its "
                       "units, their capitals, its subdivision-list articles, and the country-level "
                       "pages: kind 'iso3166-2' (the ISO 3166-2:XX entry: codes, types, change "
                       "history), 'languages' (Languages of X) and 'flag-gallery' (galleries of "
                       "subdivision flags and arms). Pages about every country are under 'global'; "
                       "iso3='*' lists only those.",
        "parameters": {"type": "object", "properties": {"iso3": {"type": "string"}},
                       "required": ["iso3"]}}},
    {"type": "function", "function": {
        "name": "read_article",
        "description": "Read a stored article. Pass `find` with a keyword to get the passages "
                       "around it rather than the opening. Returns a `cite` naming the revision.",
        "parameters": {"type": "object", "properties": {
            "pageid": {"type": "string"}, "title": {"type": "string"},
            "wiki": {"type": "string", "description": "default 'en'"},
            "find": {"type": "string", "description": "keyword to locate in the article"}},
            "required": []}}},
]

_DISPATCH = {"search_mirror": search_mirror, "list_country_pages": list_country_pages,
             "read_article": read_article}
_ALLOWED = {"search_mirror": {"query", "wiki"}, "list_country_pages": {"iso3"},
            "read_article": {"pageid", "title", "wiki", "find"}}


def serve(name: str, args: dict | None, root: Path = MIRROR) -> dict:
    """Run one tool call. Only the arguments the schema offers get through - a model cannot
    point `root` somewhere else, or pass anything that is not a string."""
    fn = _DISPATCH.get(name)
    if fn is None:
        return {"error": f"no such tool {name!r}"}
    kwargs = {k: str(v) for k, v in (args or {}).items()
              if k in _ALLOWED[name] and isinstance(v, (str, int))}
    return fn(**kwargs, root=root)
