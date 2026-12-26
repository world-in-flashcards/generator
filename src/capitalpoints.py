"""Capital points from English Wikipedia, for the capitals no other source we hold places.

    uv run python -m src.capitalpoints --fetch                  # the gap: every capital with no point (~1 min)
    uv run python -m src.capitalpoints --fetch --codes AIA.1_1 BHS.2_1
    uv run python -m src.capitalpoints --status                 # counts per status, and a sample of each
    uv run python -m src.capitalpoints --rebuild                # the table again from the cache, offline
    uv run python -m src.capitalpoints --check                  # each point against its card's own region (~30 s)

What it is for
--------------

Requested 2026-10-18 by Jens Nordmark (@nordmarj): "yes, fetch the capital coordinates", for a later
"point on the map" on capital cards. GeoNames' city point (:mod:`src.geonames`) and Natural Earth's and
Overture's capital points (``reports/capitals.json``) between them place most capitals; what they leave
- the district and parish seats of Anguilla, the Bahamas, Malta, the Seychelles and the like - is
:func:`gap_codes`, and this module asks English Wikipedia's own coordinates for those. Nothing here
writes ``assets/``: a point is evidence for a later step, cited, never a fill.

A join, not a name search
-------------------------

``capitalEng`` **is** the capital's English Wikipedia article title, a disambiguator dropped (ruled
2026-10-13 by Jens Nordmark (@nordmarj)). So the article is looked
up by exact title, in this order, and nothing is ever searched:

1. ``followup``: the code's stored capital followup page (``data/wikipedia/followup_index.tsv``, kind
   ``capital``, wiki ``en``) - the English sitelink of the region's ``P36`` item, the strongest evidence.
   It is asked for by page id. Where the title (below) resolves to a different real page, the two
   disagree and the card is :data:`AMBIGUOUS`.
2. ``title``: the exact title. Where the card's ``#why`` for ``capitalEng`` names an English Wikipedia
   article whose title is ``capitalEng`` itself or ``capitalEng`` with a disambiguator (``Hamilton,
   Bermuda``, ``The Valley, Anguilla``, ``Matara (Cook Islands)``) - as a bare URL, a ``[[wikilink]]``
   or a ``wiki:en:<pageid>@<revid> (Title)`` cite - that title is used instead
   (:func:`why_titles`). Two such titles naming different pages are :data:`AMBIGUOUS`. Where the ``#why``
   names the capital's article with a disambiguator, the bare title is another place's (``Aberdeen`` beside
   ``Aberdeen, Hong Kong``) and is never asked, nor read from the cache: if the named article gives no
   point, the card has none.
3. ``redirect``: the same, where the title asked for is a redirect; it is followed and the redirect
   written in ``note``.

A title that resolves to a **disambiguation page** (``pageprops.disambiguation``), to **no page**, or to
a page that is **not a settlement** (:func:`settlement`: its categories, else its infobox, else - under an
infobox that holds only the name, ``{{Infobox Chinese}}`` - its lead's first sentence) gets no point, with
the reason. A district, a region or an island is not a capital's point.

What is asked, and kept
-----------------------

Through the Wikimedia action API, with :mod:`src.wikipedia`'s session, User-Agent, ``maxlag`` and
pause: ``prop=coordinates`` with ``coprimary=primary`` (the article's own point), ``pageprops``,
non-hidden ``categories`` and ``info``, 50 titles a request, then the current wikitext by page id
(:func:`src.wikipedia.page_contents`). Where the API has no primary coordinates but the wikitext has a
``{{coord|...|display=...title...}}`` or an infobox ``coordinates =`` / ``latd =`` parameter, that is
parsed (:func:`wikitext_point`) and ``note`` says so.

``data/capital_points/`` (gitignored with the rest of ``data/``)::

    wikipedia_pages.jsonl   one line per page asked for (``title:<T>`` or ``pageid:<N>``), as answered:
                            redirect, page id, revid, coordinates, disambiguation flag, categories,
                            the wikitext's lead and every {{coord}} in it - the cache a rerun reads
    wikipedia_pages_replaced.jsonl
                            every answer ``--refresh`` replaced by a different one, appended, never rewritten
    wikipedia.tsv           code capitalEng title_used pageid revid lat lon how status note, one row
                            per card asked for, sorted by code; lat/lon only where status is `point`
    wikipedia_check.json    --check: each point's distance outside its card's own region, from
                            ``BoundaryStore.from_config``; over :data:`FAR_KM` is a likely wrong article
                            (or a seat outside its unit by ruling: VE-GE, XSH)

A point is cited ``wiki:en:<pageid>@<revid>``, as the mirror cites a stored page (:func:`cite`), and **the
revision cited is one the mirror holds**: the wikitext is read at the revision the answer names, and that
revision is kept in ``data/wikipedia/`` beside the page's own file (:func:`keep_revision`) unless the mirror
holds it already. A kept revision is never replaced, so a later fetch of the page, here or by the mirror,
leaves the cited text in place. A rerun reuses every cached answer (``--refresh`` asks again and keeps the
answer it replaces), and :func:`rebuild` derives the table from the cache and ``regions.tsv`` alone, so the
table is reproducible offline. ``--status`` counts the rows whose cited revision the mirror does not hold.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import math
import re
import sys
import time
from pathlib import Path
from urllib.parse import unquote
from . import datasets

DEST = datasets.path("capital_points")
TABLE_FILE = "wikipedia.tsv"
CACHE_FILE = "wikipedia_pages.jsonl"
REPLACED_FILE = "wikipedia_pages_replaced.jsonl"
CHECK_FILE = "wikipedia_check.json"

NOTES_FILE = datasets.resolve("assets/notes/regions.tsv")
CAPITALS_REPORT = Path("reports/capitals.json")
FOLLOWUP_INDEX = datasets.path("wikipedia/followup_index.tsv")
MIRROR = datasets.path("wikipedia")

WIKI = "en"
COLUMNS = ("code", "capitalEng", "title_used", "pageid", "revid", "lat", "lon", "how", "status", "note")

FOLLOWUP = "followup"
TITLE = "title"
REDIRECT = "redirect"
HOWS = (FOLLOWUP, TITLE, REDIRECT)

POINT = "point"
NO_COORDINATES = "no-coordinates"
DISAMBIGUATION = "disambiguation"
NOT_A_SETTLEMENT = "not-a-settlement"
MISSING = "missing"
AMBIGUOUS = "ambiguous"
STATUSES = (POINT, NO_COORDINATES, DISAMBIGUATION, NOT_A_SETTLEMENT, MISSING, AMBIGUOUS)

LEAD_CHARS = 30000            # the wikitext kept per page: its lead (infobox included), at most this long
FAR_KM = 25.0                 # a point farther than this from the card's own region is listed as suspect
SPLIT = " / "                 # a split capital (`Gwangju / Muan / Suncheon`) has no one article

# A card whose capital is the city itself, by its `category` (ruled 2026-12-24 by Jens Nordmark (@nordmarj), "the
# city itself is capital not some tiny subunits within the city"): a prefecture-level city's capital is the city,
# never a district within it, so its point is the city's own place. Wikidata's P36 for such a city names a seat
# district, so the P36 is not read for it: here, its sitelink is not asked and its GeoNames place does not close the
# gap; in src/capitalpick.py, GeoNames' place of the card's own item stands in for it.
CITY_ITSELF_CATEGORIES = frozenset({"prefecture-level city"})


def city_itself(cells: dict[str, str]) -> bool:
    """The card is a city whose capital is the city itself: its ``category`` is one of
    :data:`CITY_ITSELF_CATEGORIES`."""
    return (cells.get("category") or "").strip() in CITY_ITSELF_CATEGORIES

# --- the settlement test -----------------------------------------------------------------------------
#
# A page's non-hidden categories decide first; its infobox only where no category speaks. The words are
# English Wikipedia's category vocabulary, never a region's name.

SETTLEMENT_CATEGORY = re.compile(
    r"\b(?:populated places|populated coastal places|cities|towns|villages|hamlets|settlements|capitals|"
    r"communes|localities|suburbs|neighbourhoods|neighborhoods|census-designated places|county seats|"
    r"port cities|city-states|research stations|weather stations|outposts|military bases|cantonments|"
    r"former capitals)\b", re.IGNORECASE)
# A category whose subject is a set of areas - `Islands of the Maldives`, `Districts of Seychelles` - names
# what the page is about; a proper-noun category such as `Abaco Islands` does not, nor does a `Former
# districts of ...`, whose page is about what remains.
AREA_CATEGORY = re.compile(
    r"^(?:Islands|Island groups|Atolls|Archipelagos|Islets|Cays|Reefs|Districts|Regions|Provinces|"
    r"Parishes|Governorates|Counties|Departments|States|Prefectures|Subdivisions|Arrondissements|"
    r"Oblasts)\b.*\b(?:of|in)\b")
SETTLEMENT_TYPE = re.compile(
    r"\b(?:city|town|village|hamlet|settlement|capital|commune|locality|suburb|neighbou?rhood|"
    r"cantonment|station|base)\b", re.IGNORECASE)
AREA_TYPE = re.compile(
    r"\b(?:district|region|province|parish|governorate|county|department|state|prefecture|arrondissement|"
    r"oblast|island|atoll|archipelago)s?\b", re.IGNORECASE)
INFOBOX = re.compile(r"\{\{\s*(Infobox[^|}\n<]*)", re.IGNORECASE)
SETTLEMENT_INFOBOX = re.compile(
    r"^Infobox (?:settlement|city|town|village|UK place|French commune|Italian comune|German location|"
    r"Swiss town|Russian town|Russian inhabited locality|Ukrainian city|Belarusian city|Hamlet|"
    r"Australian place|New Zealand place|Indian city|Chinese city|Japanese city|Korean city|"
    r"Spanish city|Portuguese city|Greek Dimos|Hungarian settlement|Polish city|Czech city|"
    r"research station|military installation)\b", re.IGNORECASE)
TYPE_PARAMS = ("settlement_type", "type")
# An infobox that holds only a name's forms in other scripts - `{{Infobox Chinese}}` - says nothing of what the
# page is about. Where one is the page's infobox, the lead's first sentence decides: `'''Yuen Long''' is a town
# in ...`, `'''Tai Po''' is an area in ...`.
NAME_INFOBOX = re.compile(r"^Infobox (?:Chinese|Chinese name|Korean name)\s*$", re.IGNORECASE)
LEAD_IS = re.compile(
    r"\bis (?:an?|the) ([^,.;:()\n]*?)(?=\s+(?:in|on|of|near|at|along|within|located|situated|between|from|to|by|"
    r"with|that|which|whose|where)\b|\s*[,.;:()\n]|\s*$)", re.IGNORECASE)
# `an area in Kowloon` - Hong Kong's word for a locality - is a place where it stands alone; a qualified area
# (`a protected area`, `a local government area`) is not.
LEAD_PLACE = re.compile(r"^area$", re.IGNORECASE)

# --- the coordinates in the wikitext -----------------------------------------------------------------

COORD = re.compile(r"\{\{\s*coord\s*\|", re.IGNORECASE)
INFOBOX_COORDINATES = re.compile(r"\|\s*coordinates\s*=\s*(\{\{\s*coord\s*\|)", re.IGNORECASE)
SPLIT_PARAMS = ("latd", "latm", "lats", "latNS", "longd", "longm", "longs", "longEW")


# ------------------------------------------------------------------------------------------- titles

def normal_title(title: str) -> str:
    """A title as the API writes it: underscores as spaces, one space, the first letter upper case."""
    text = re.sub(r"[\s_]+", " ", str(title or "")).strip()
    return text[:1].upper() + text[1:]


def bare_titles(title: str) -> set[str]:
    """The title, and the title less a trailing ``(...)`` or ``, ...`` disambiguator."""
    title = normal_title(title)
    out = {title}
    paren = re.sub(r"\s*\([^()]*\)$", "", title).strip()
    if paren:
        out.add(paren)
    if ", " in title:
        out.add(title.rsplit(", ", 1)[0].strip())
    return out


def names_capital(title: str, capital: str) -> bool:
    """Whether ``title`` is the capital's exact title, or it with a disambiguator."""
    return normal_title(capital) in bare_titles(title)


URL = re.compile(r"https?://en\.wikipedia\.org/wiki/([^\s|\[\]<>\"`]+)")
WIKILINK = re.compile(r"\[\[\s*([^\[\]|#]+?)\s*(?:#[^\[\]|]*)?(?:\||\]\])")
CITE = re.compile(r"wiki:en:\d+@\d+ \(((?:[^()]|\([^()]*\))+)\)")
CITE_ID = re.compile(r"wiki:en:(\d+)@\d+")


def _url_title(raw: str) -> str:
    raw = raw.split("#", 1)[0].rstrip(".,;:")
    while raw.endswith(")") and raw.count("(") < raw.count(")"):
        raw = raw[:-1]
    return normal_title(unquote(raw))


def why_titles(why: str, capital: str) -> list[str]:
    """The English Wikipedia titles a ``#why`` names that are the capital's own: its exact title or it with
    a disambiguator, in the order first named. A list page or the unit's own article is not one."""
    found: list[str] = []
    candidates = ([_url_title(m) for m in URL.findall(why or "")]
                  + [normal_title(m) for m in WIKILINK.findall(why or "")]
                  + [normal_title(m) for m in CITE.findall(why or "")])
    for title in candidates:
        if title and names_capital(title, capital) and title not in found:
            found.append(title)
    return found


# -------------------------------------------------------------------------------------- the network

def _query_pages(http, params: dict) -> dict:
    """One ``action=query`` asked to its end, every ``continue`` followed and each page's lists merged:
    ``{"pages": {pageid (or ("title", title)): page}, "normalized": {from: to}, "redirects": {from: to}}``."""
    from . import wikipedia

    pages: dict = {}
    normalized: dict[str, str] = {}
    redirects: dict[str, str] = {}
    cont: dict = {}
    while True:
        payload = wikipedia.api(http, wikipedia.api_url(WIKI), {**params, **cont})
        query = payload.get("query", {})
        normalized.update({n["from"]: n["to"] for n in query.get("normalized", [])})
        redirects.update({r["from"]: r["to"] for r in query.get("redirects", [])})
        for page in query.get("pages", []):
            key = page.get("pageid") or ("title", page.get("title"))
            merged = pages.setdefault(key, {})
            for name, value in page.items():
                if isinstance(value, list):
                    merged.setdefault(name, []).extend(value)
                elif isinstance(value, dict):
                    merged.setdefault(name, {}).update(value)
                else:
                    merged[name] = value
        time.sleep(wikipedia.PAUSE_SECONDS)
        if "continue" not in payload:
            break
        cont = payload["continue"]
    return {"pages": pages, "normalized": normalized, "redirects": redirects}


QUERY = {"action": "query", "redirects": "1", "prop": "coordinates|pageprops|categories|info",
         "coprimary": "primary", "coprop": "globe|type|name", "colimit": "max",
         "ppprop": "disambiguation", "clshow": "!hidden", "cllimit": "max"}


def _page_record(page: dict) -> dict:
    coordinates = [{"lat": c.get("lat"), "lon": c.get("lon"), "globe": c.get("globe", "earth"),
                    "primary": bool(c.get("primary", True))} for c in page.get("coordinates", [])]
    return {"title": page.get("title", ""), "pageid": int(page["pageid"]),
            "revid": int(page.get("lastrevid", 0)),
            "disambiguation": "disambiguation" in (page.get("pageprops") or {}),
            "coordinates": coordinates,
            "categories": sorted({c["title"].split(":", 1)[-1] for c in page.get("categories", [])})}


def ask_titles(http, titles) -> dict[str, dict]:
    """``asked title -> answer``: the page each title resolves to (redirects followed), or ``missing``."""
    from . import wikipedia

    out: dict[str, dict] = {}
    for batch in wikipedia.title_batches(list(dict.fromkeys(titles))):
        answer = _query_pages(http, {**QUERY, "titles": "|".join(batch)})
        by_title = {p.get("title"): p for p in answer["pages"].values()}
        for title in batch:
            name = answer["normalized"].get(title, title)
            target = answer["redirects"].get(name, name)
            page = by_title.get(target) or {}
            if not page or page.get("missing") or page.get("invalid") or "pageid" not in page:
                out[title] = {"asked": f"title:{title}", "missing": True, "title": target,
                              "redirected_from": name if target != name else ""}
            else:
                out[title] = {"asked": f"title:{title}", "missing": False,
                              "redirected_from": name if target != name else "", **_page_record(page)}
    return out


def ask_pageids(http, pageids) -> dict[int, dict]:
    """``page id -> answer``, as :func:`ask_titles` but asked by id (a followup page)."""
    out: dict[int, dict] = {}
    ids = sorted({int(p) for p in pageids})
    for start in range(0, len(ids), 50):
        batch = ids[start:start + 50]
        answer = _query_pages(http, {**QUERY, "pageids": "|".join(map(str, batch))})
        for pid in batch:
            page = answer["pages"].get(pid) or {}
            if not page or page.get("missing") or "title" not in page:
                out[pid] = {"asked": f"pageid:{pid}", "missing": True, "title": "", "redirected_from": ""}
            else:
                out[pid] = {"asked": f"pageid:{pid}", "missing": False, "redirected_from": "",
                            **_page_record(page)}
    return out


def keep_revision(mirror: Path, pageid: int, page: dict, today: str, fetched_by: str = "") -> Path | None:
    """Keep one revision of an English Wikipedia page in the mirror, as a kept revision beside the page's own
    file (``en/<pageid>@<revid>.json``, in a stored page's shape), unless the mirror holds that revision
    already. Returns the file written.

    The page's own file and every index are left as they are: an index row names the revision its file
    holds, and a reader's cite is built from that row."""
    from . import wikipedia

    if wikipedia.stored_revision(Path(mirror), WIKI, pageid, page["revid"]) is not None:
        return None
    path = Path(mirror) / wikipedia.revision_file(WIKI, pageid, page["revid"])
    wikipedia._write_record(path, wikipedia._page_record(WIKI, int(pageid), page, "", today, fetched_by=fetched_by))
    return path


def with_wikitext(http, answers: list[dict], mirror: Path | None = None, today: str = "", sleep=time.sleep) -> None:
    """Add each found page's wikitext lead and its ``{{coord}}`` templates, read at the revision the answer
    names, and keep that revision in ``mirror`` (:func:`keep_revision`), so the cite resolves to stored text.

    The text is asked for by page id. Where a page was edited between the two requests, the revision the
    answer names is asked for by its id. Where the wiki does not serve that revision, the newer text stands
    in and the answer names the revision read: ``revid`` becomes the text's and ``lastrevid`` keeps the one
    the API answered at."""
    from . import wikipedia

    found = [a for a in answers if not a.get("missing")]
    ids = sorted({a["pageid"] for a in found})
    contents = wikipedia.page_contents(http, WIKI, ids) if ids else {}
    moved = sorted({a["revid"] for a in found
                    if a["revid"] and (contents.get(a["pageid"]) or {}).get("revid") != a["revid"]})
    exact = wikipedia.page_revisions(http, WIKI, moved, sleep=sleep) if moved else {}
    for answer in found:
        by_id = exact.get(answer["revid"])
        if by_id is not None and by_id["pageid"] == answer["pageid"]:
            content, fetched_by = by_id, wikipedia.BY_REVISION
        else:
            content, fetched_by = contents.get(answer["pageid"]) or {}, ""
        text = content.get("wikitext", "")
        answer["lead"] = lead_of(text)
        answer["coord_templates"] = coord_templates(text)
        answer["content_revid"] = int(content.get("revid", 0) or 0)
        if answer["content_revid"] and answer["content_revid"] != answer["revid"]:
            answer["lastrevid"], answer["revid"] = answer["revid"], answer["content_revid"]
        if mirror is not None and answer["content_revid"]:
            keep_revision(mirror, answer["pageid"], content, today, fetched_by)


# -------------------------------------------------------------------------------------- the wikitext

def lead_of(wikitext: str) -> str:
    """The wikitext before its first section heading, at most :data:`LEAD_CHARS`."""
    match = re.search(r"\n==[^=]", wikitext or "")
    return (wikitext[:match.start()] if match else wikitext or "")[:LEAD_CHARS]


def _template_at(text: str, start: int) -> str:
    """The balanced ``{{...}}`` starting at ``start``."""
    depth, i = 0, start
    while i < len(text) - 1:
        pair = text[i:i + 2]
        if pair == "{{":
            depth += 1
            i += 2
            continue
        if pair == "}}":
            depth -= 1
            i += 2
            if depth == 0:
                return text[start:i]
            continue
        i += 1
    return text[start:]


def coord_templates(wikitext: str) -> list[str]:
    """Every ``{{coord|...}}`` in the wikitext, in order, with an infobox ``coordinates =`` one marked by a
    leading ``coordinates=``."""
    out = []
    infobox_at = {m.start(1) for m in INFOBOX_COORDINATES.finditer(wikitext or "")}
    for match in COORD.finditer(wikitext or ""):
        template = _template_at(wikitext, match.start())
        out.append(("coordinates=" if match.start() in infobox_at else "") + template)
    return out


def _number(text: str) -> float | None:
    try:
        return float(str(text).strip().replace("−", "-"))
    except ValueError:
        return None


def parse_coord(template: str) -> tuple[float, float] | None:
    """``(lat, lon)`` from a ``{{coord}}``: decimal, or degrees[/minutes[/seconds]] with N/S and E/W.

    Named parameters (``display=``, ``region:`` ...) are ignored; a ``globe:`` other than Earth is no
    point."""
    body = template.strip()
    body = re.sub(r"^\{\{\s*coord\s*\|", "", body, flags=re.IGNORECASE)
    body = re.sub(r"\}\}$", "", body)
    parts = [p.strip() for p in body.split("|")]
    positional = [p for p in parts if "=" not in p]
    if any(re.search(r"globe:(?!earth)", p, re.IGNORECASE) for p in parts):
        return None
    # The last positional of the form `key:value_key:value` is the coordinate parameters, not a number.
    numbers: list = []
    for p in positional:
        if p.upper() in ("N", "S", "E", "W"):
            numbers.append(p.upper())
        elif _number(p) is not None:
            numbers.append(_number(p))
        else:
            break
    if not numbers:
        return None
    hemis = [i for i, v in enumerate(numbers) if isinstance(v, str)]
    if not hemis:
        if len(numbers) >= 2 and all(isinstance(v, float) for v in numbers[:2]):
            lat, lon = numbers[0], numbers[1]
        else:
            return None
    else:
        if len(hemis) != 2 or numbers[hemis[0]] not in ("N", "S") or numbers[hemis[1]] not in ("E", "W"):
            return None
        lat_parts, lon_parts = numbers[:hemis[0]], numbers[hemis[0] + 1:hemis[1]]
        if not (1 <= len(lat_parts) <= 3 and 1 <= len(lon_parts) <= 3):
            return None
        sexagesimal = lambda ps: sum(v / 60 ** i for i, v in enumerate(ps))
        lat = sexagesimal(lat_parts) * (-1 if numbers[hemis[0]] == "S" else 1)
        lon = sexagesimal(lon_parts) * (-1 if numbers[hemis[1]] == "W" else 1)
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return lat, lon


def _split_params(lead: str) -> tuple[float, float] | None:
    """An infobox's ``latd``/``latm``/``latNS``/``longd``... parameters, where it has them."""
    values = {}
    for name in SPLIT_PARAMS:
        match = re.search(rf"\|\s*{name}\s*=\s*([^|\n}}]*)", lead or "")
        values[name] = match.group(1).strip() if match else ""
    if not values["latd"] or not values["longd"]:
        return None
    lat_ns = values["latNS"].upper() or "N"
    lon_ew = values["longEW"].upper() or "E"
    template = "{{coord|" + "|".join(
        [v for v in (values["latd"], values["latm"], values["lats"]) if v] + [lat_ns]
        + [v for v in (values["longd"], values["longm"], values["longs"]) if v] + [lon_ew]) + "}}"
    return parse_coord(template)


def wikitext_point(answer: dict) -> tuple[tuple[float, float] | None, str]:
    """The page's point as its wikitext writes it, where the API gave none, and how it was found.

    In order: an infobox ``coordinates = {{coord...}}``; a ``{{coord}}`` whose ``display`` includes
    ``title``; the infobox's ``latd``/``longd`` parameters."""
    templates = answer.get("coord_templates") or []
    for template in templates:
        if template.startswith("coordinates="):
            point = parse_coord(template[len("coordinates="):])
            if point:
                return point, "infobox coordinates parameter"
    for template in templates:
        if re.search(r"display\s*=\s*[^|}]*\btitle\b|display\s*=\s*[^|}]*\bt\b", template, re.IGNORECASE):
            point = parse_coord(template)
            if point:
                return point, "{{coord|...|display=title}}"
    point = _split_params(answer.get("lead", ""))
    if point:
        return point, "infobox latd/longd parameters"
    return None, ""


def api_point(answer: dict) -> tuple[float, float] | None:
    """The page's primary coordinates on Earth, as ``prop=coordinates`` gave them."""
    for c in answer.get("coordinates") or ():
        if c.get("primary", True) and str(c.get("globe", "earth")).lower() == "earth" \
                and c.get("lat") is not None and c.get("lon") is not None:
            return float(c["lat"]), float(c["lon"])
    return None


def template_params(template: str) -> dict[str, str]:
    """``name -> value`` of a template's named parameters, split at its own pipes only (a ``[[a|b]]`` or a
    nested ``{{...}}`` keeps its pipes)."""
    body = re.sub(r"^\{\{|\}\}$", "", template.strip())
    body = re.sub(r"<!--.*?-->", "", body, flags=re.DOTALL)
    parts, depth, current, i = [], 0, [], 0
    while i < len(body):
        pair = body[i:i + 2]
        if pair in ("{{", "[["):
            depth += 1
            current.append(pair)
            i += 2
        elif pair in ("}}", "]]"):
            depth -= 1
            current.append(pair)
            i += 2
        elif body[i] == "|" and depth == 0:
            parts.append("".join(current))
            current, i = [], i + 1
        else:
            current.append(body[i])
            i += 1
    parts.append("".join(current))
    out = {}
    for part in parts[1:]:
        if "=" in part:
            name, value = part.split("=", 1)
            out.setdefault(name.strip(), value.strip())
    return out


def plain(value: str) -> str:
    """A parameter value as read: links to their text, templates, tags and bold dropped."""
    value = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", value or "")
    value = re.sub(r"<[^>]*>|\{\{[^{}]*\}\}|'{2,3}", "", value)
    return re.sub(r"\s+", " ", value).strip()


def infobox_of(lead: str) -> tuple[str, str]:
    """``(infobox template name, its settlement_type or type value)``, both empty where it has none."""
    match = INFOBOX.search(lead or "")
    if not match:
        return "", ""
    name = re.sub(r"\s+", " ", match.group(1)).strip()
    params = template_params(_template_at(lead, match.start()))
    kind = next((plain(params[k]) for k in TYPE_PARAMS if plain(params.get(k, ""))), "")
    return name, kind


def _plain_prose(text: str) -> str:
    """Wikitext as prose: comments, references and templates dropped, files and images dropped, every other
    link to its text."""
    text = re.sub(r"<!--.*?-->", "", text or "", flags=re.DOTALL)
    text = re.sub(r"<ref[^>]*/>", "", text)
    text = re.sub(r"<ref[^>]*>.*?</ref>", "", text, flags=re.DOTALL)
    before = None
    while before != text:                       # innermost first, so nested templates and links unwind
        before = text
        text = re.sub(r"\{\{[^{}]*\}\}", "", text)
        text = re.sub(r"\[\[\s*(?:File|Image)\s*:[^\[\]]*\]\]", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\[\[(?:[^\[\]|]*\|)?([^\[\]|]*)\]\]", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def lead_kind(lead: str) -> str:
    """What the lead's first sentence says the page's subject is: ``'''Yuen Long''' is a town in ...`` ->
    ``town``; "" where it says no ``is a``/``is an``/``is the``."""
    prose = _plain_prose(lead)
    start = prose.find("'''")
    prose = prose[start:] if start >= 0 else prose
    end = re.search(r"\.\s", prose)
    sentence = (prose[:end.start()] if end else prose).replace("'''", "")
    match = LEAD_IS.search(sentence)
    return re.sub(r"\s+", " ", match.group(1)).strip() if match else ""


def settlement(answer: dict) -> tuple[bool, str]:
    """Whether the page is about a settlement (a city, town, village or station), and why.

    In order: a category naming a populated place (``Populated places in ...``, ``Villages in ...``)
    makes it one; a category whose subject is a set of areas (``Districts of ...``, ``Islands of ...``)
    refuses it; else its infobox decides - a settlement infobox is one unless its ``settlement_type``
    names an area and no populated place. Where the infobox is one that holds only the name's forms
    (:data:`NAME_INFOBOX`), the lead's first sentence decides as a type would (:func:`lead_kind`), an
    unqualified ``area`` counting as a place. A page with neither is refused."""
    categories = answer.get("categories") or []
    places = [c for c in categories if SETTLEMENT_CATEGORY.search(c)]
    if places:
        return True, f"category {places[0]!r}"
    areas = [c for c in categories if AREA_CATEGORY.search(c)]
    if areas:
        return False, f"category {areas[0]!r}, none naming a populated place"
    name, kind = infobox_of(answer.get("lead", ""))
    label = "{{" + name + "}}" + (f" type {kind!r}" if kind else "")
    if name and SETTLEMENT_INFOBOX.match(name):
        if kind and AREA_TYPE.search(kind) and not SETTLEMENT_TYPE.search(kind):
            return False, f"{label}, an area"
        return True, label
    if name and NAME_INFOBOX.match(name):
        said = lead_kind(answer.get("lead", ""))
        if said and (SETTLEMENT_TYPE.search(said) or LEAD_PLACE.match(said)) \
                and not (AREA_TYPE.search(said) and not SETTLEMENT_TYPE.search(said)):
            return True, f"{label}, its lead calls it {said!r}"
        return False, (f"{label}, no populated-place category, its lead calls it {said!r}" if said
                       else f"{label}, no populated-place category, its lead names no kind of place")
    return False, (f"{label}, no populated-place category" if name
                   else "no populated-place category and no settlement infobox")


# ---------------------------------------------------------------------------------------- the inputs

def note_rows(notes: Path = NOTES_FILE) -> dict[str, dict[str, str]]:
    from .geonames import note_cells

    return note_cells(notes)


def capital_why(cells: dict[str, str]) -> str:
    """The ``#why`` explanation of the card's ``capitalEng``, or of the whole row (``*``)."""
    from . import attribution

    try:
        why = attribution.parse(cells.get("#why", ""))
    except attribution.AttributionError:
        return ""
    return why.get("capitalEng") or why.get(attribution.ROW, "")


def followups_of(code: str, cells: dict[str, str], found: dict[str, list[dict]]) -> list[dict]:
    """The card's P36 followup pages, none for a card whose capital is the city itself (:func:`city_itself`):
    its P36 names a district within the city, never its capital."""
    return [] if city_itself(cells) else found.get(code, [])


def followups(index: Path = FOLLOWUP_INDEX) -> dict[str, list[dict]]:
    """``code -> [followup index row]``: the code's English capital pages stored, by ``P36``'s sitelink."""
    out: dict[str, list[dict]] = {}
    if not Path(index).exists():
        return out
    with Path(index).open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            if row.get("kind") == "capital" and row.get("wiki") == WIKI and row.get("pageid") \
                    and row.get("status") in ("stored", "reused"):
                out.setdefault(row["scope"], []).append(row)
    return out


def gap_codes(notes: Path = NOTES_FILE, capitals_report: Path = CAPITALS_REPORT,
              geonames_dest: Path | None = None) -> list[str]:
    """The cards with a capital and no point from any other source we hold: no GeoNames city point for
    any of the card's capital items (for a card whose capital is the city itself, :func:`city_itself`, of its own
    items instead), and no Natural Earth or Overture capital point in capitals.json."""
    from . import geonames

    dest = geonames.DEST if geonames_dest is None else geonames_dest
    rows = {r["code"]: r for r in json.loads(Path(capitals_report).read_text(encoding="utf-8"))["rows"]}
    out = []
    for code, cells in sorted(note_rows(notes).items()):
        capital = cells.get("capitalEng", "")
        if not capital or capital == "-":
            continue
        row = rows.get(code) or {}
        if row.get("natural_earth_points") or row.get("overture_points"):
            continue
        own, capitals = geonames.items_for(code, dest)
        items = own if city_itself(cells) else capitals
        if any(geonames.city_point(item, dest)[0] for item in items):
            continue
        out.append(code)
    return out


# ------------------------------------------------------------------------------------------ the cache

def read_cache(dest: Path = DEST) -> dict[str, dict]:
    path = Path(dest) / CACHE_FILE
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as handle:
        return {r["asked"]: r for r in map(json.loads, handle) if r}


def write_cache(cache: dict[str, dict], dest: Path = DEST) -> Path:
    from . import safewrite

    path = Path(dest) / CACHE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(cache[k], ensure_ascii=False, sort_keys=True) + "\n" for k in sorted(cache))
    safewrite.write_text(path, text, encoding="utf-8")
    return path


def keep_replaced(answers: list[dict], dest: Path = DEST) -> Path | None:
    """Append the cached answers a refresh is about to replace to :data:`REPLACED_FILE`, one line each."""
    from . import safewrite

    if not answers:
        return None
    path = Path(dest) / REPLACED_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    safewrite.append_text(path, "".join(json.dumps(a, ensure_ascii=False, sort_keys=True) + "\n" for a in answers),
                          encoding="utf-8")
    return path


def _same_answer(old: dict, new: dict) -> bool:
    return {k: v for k, v in old.items() if k != "fetched"} == {k: v for k, v in new.items() if k != "fetched"}


# --------------------------------------------------------------------------------------- the decision

def plan(code: str, cells: dict[str, str], followup_rows: list[dict]) -> dict:
    """What to ask for one card: its followup page ids, the titles and page ids its ``#why`` names, and its
    exact title.

    ``title`` is the capital's exact title; ``exact`` is the same where it may be asked, and "" where the
    ``#why`` names the capital's article with a disambiguator (``Aberdeen, Hong Kong``): the bare title
    (``Aberdeen``) is then another place's, and is never asked."""
    capital = cells.get("capitalEng", "")
    why = capital_why(cells)
    usable = bool(capital) and capital != "-" and SPLIT not in capital
    title = normal_title(capital) if usable else ""
    titles = why_titles(why, capital) if usable else []
    return {"code": code, "capital": capital,
            "followups": sorted({int(r["pageid"]) for r in followup_rows}),
            "why": titles,
            "why_ids": sorted({int(m) for m in CITE_ID.findall(why)}) if usable else [],
            "title": title,
            "exact": "" if any(t != title for t in titles) else title}


def asked_titles(p: dict) -> list[str]:
    """The titles a card's plan asks for: the ``#why``'s, then the exact title where it may be asked."""
    return p["why"] + ([p["exact"]] if p["exact"] and p["exact"] not in p["why"] else [])


def _real(answer: dict | None) -> bool:
    return bool(answer) and not answer.get("missing") and not answer.get("disambiguation")


def _place(answer: dict | None) -> bool:
    return _real(answer) and settlement(answer)[0]


def _fmt(value: float) -> str:
    return f"{value:.6f}"


def cite(pageid, revid) -> str:
    """``wiki:en:<pageid>@<revid>``, as the mirror cites a stored page."""
    return f"wiki:{WIKI}:{int(pageid)}@{int(revid)}"


def candidates(p: dict, cache: dict[str, dict]) -> list[tuple[str, dict | None, str]]:
    """``(label, answer, source)`` for every page the card may name, in order of evidence: the ``#why``'s
    titles, the pages its cites name whose title is the capital's, then the exact title - never where a
    ``#why`` title or cite names the capital's article with a disambiguator."""
    out: list[tuple[str, dict | None, str]] = [(t, cache.get(f"title:{t}"), "#why") for t in p["why"]]
    exact = p["exact"]
    for pid in p.get("why_ids", ()):
        answer = cache.get(f"pageid:{pid}")
        if _real(answer) and names_capital(answer["title"], p["capital"]):
            out.append((f"{answer['title']} (wiki:{WIKI}:{pid})", answer, "#why cite"))
            if normal_title(answer["title"]) != p["title"]:
                exact = ""
    if exact and exact not in p["why"]:
        out.append((exact, cache.get(f"title:{exact}"), "title"))
    seen: set[int] = set()
    kept = []
    for label, answer, source in out:      # one page named twice is one candidate, at its first naming
        if answer and not answer.get("missing"):
            if answer["pageid"] in seen:
                continue
            seen.add(answer["pageid"])
        kept.append((label, answer, source))
    return kept


def _outcome(label: str, answer: dict | None) -> str:
    if answer is None:
        return f"{label!r} not fetched yet"
    if answer.get("missing"):
        return f"{label!r} is no page"
    via = f" (redirect {answer['redirected_from']!r} -> {answer['title']!r})" if answer.get("redirected_from") else ""
    if answer.get("disambiguation"):
        return f"{label!r} is a disambiguation page{via}"
    return f"{label!r} is not a settlement{via}: {settlement(answer)[1]}"


def decide(p: dict, cache: dict[str, dict]) -> dict:
    """The card's row: which page answers, and what it says - from the plan and the cached answers.

    The followup page wins where it is the page a candidate names, or where no candidate names a
    settlement; a candidate settlement that is another page than a followup settlement is
    :data:`AMBIGUOUS`, as are two ``#why`` titles naming different settlements. Otherwise the first
    candidate that is a settlement answers; where none is, the best failure is the status."""
    row = {c: "" for c in COLUMNS}
    row.update(code=p["code"], capitalEng=p["capital"])
    if SPLIT in p["capital"]:
        row.update(status=AMBIGUOUS, note=f"a split capital ({p['capital']}) has no one article")
        return row
    if not p["title"]:
        row.update(status=MISSING, note="no capitalEng to look up")
        return row

    cands = candidates(p, cache)
    places = [(label, a, source) for label, a, source in cands if _place(a)]
    from_why = {a["pageid"]: label for label, a, source in places if source != "title"}
    if len(from_why) > 1:
        row.update(status=AMBIGUOUS, note="the #why names different settlements: " + ", ".join(
            repr(label) for label in from_why.values()))
        return row
    notes: list[str] = []
    fups = [cache.get(f"pageid:{pid}") for pid in p["followups"]]
    fups = [a for a in fups if _real(a)]
    chosen, how = None, ""
    if fups:
        place_ids = {a["pageid"] for _, a, _ in places}
        same = [a for a in fups if a["pageid"] in place_ids]
        fup_places = [a for a in fups if _place(a)]
        if same:
            chosen, how = same[0], FOLLOWUP
            notes.append("the title asked resolves to the same page")
        elif places and fup_places:
            label, a, _ = places[0]
            row.update(status=AMBIGUOUS, note=f"P36's sitelink {fup_places[0]['title']!r} and {label!r} -> "
                                              f"{a['title']!r} are different settlements")
            return row
        elif places:
            notes.append("P36's sitelink " + ", ".join(repr(a["title"]) for a in fups) + " is not a settlement")
        elif len({a["pageid"] for a in fups}) > 1:
            row.update(status=AMBIGUOUS, note="several P36 sitelinks: " + ", ".join(repr(a["title"]) for a in fups))
            return row
        else:
            chosen, how = fups[0], FOLLOWUP
            if not names_capital(chosen["title"], p["capital"]):
                notes.append(f"P36's sitelink {chosen['title']!r} is not titled {p['capital']!r}")
            notes.extend(_outcome(label, a) for label, a, _ in cands)
    if chosen is None and places:
        first = next(i for i, c in enumerate(cands) if c[1] is places[0][1])
        notes.extend(_outcome(label, a) for label, a, _ in cands[:first])
        label, chosen, source = places[0]
        how = REDIRECT if chosen.get("redirected_from") else TITLE
        if source == "#why cite":
            notes.append("page from the #why's cite")
        elif source == "#why" and label != p["title"]:
            notes.append("title from #why")
        if chosen.get("redirected_from"):
            notes.append(f"redirect {chosen['redirected_from']!r} -> {chosen['title']!r}")
    if chosen is None:
        # No candidate is a settlement: the status is the best answer any of them gave.
        notes.extend(_outcome(label, a) for label, a, _ in cands)
        real = [a for _, a, _ in cands if _real(a)]
        disamb = [a for _, a, _ in cands if a and a.get("disambiguation")]
        if real:
            a = real[0]
            own = api_point(a) or wikitext_point(a)[0]
            if own:
                notes.append(f"the page's own point {_fmt(own[0])},{_fmt(own[1])} not taken")
            row.update(status=NOT_A_SETTLEMENT, title_used=a["title"], pageid=a["pageid"], revid=a["revid"],
                       how=REDIRECT if a.get("redirected_from") else TITLE)
        elif disamb:
            a = disamb[0]
            row.update(status=DISAMBIGUATION, title_used=a["title"], pageid=a["pageid"], revid=a["revid"],
                       how=REDIRECT if a.get("redirected_from") else TITLE)
        else:
            row.update(status=MISSING, title_used=cands[0][0] if cands else p["title"], how=TITLE)
        row["note"] = "; ".join(notes)
        return row

    row.update(title_used=chosen["title"], pageid=chosen["pageid"], revid=chosen["revid"], how=how)
    if not _place(chosen):
        own = api_point(chosen) or wikitext_point(chosen)[0]
        notes.append(settlement(chosen)[1] + (f"; the page's own point {_fmt(own[0])},{_fmt(own[1])} not taken"
                                               if own else ""))
        row.update(status=NOT_A_SETTLEMENT, note="; ".join(notes))
        return row
    point = api_point(chosen)
    if point is None:
        point, found = wikitext_point(chosen)
        if point is None:
            row.update(status=NO_COORDINATES,
                       note="; ".join(notes + ["no primary coordinates, none in the wikitext"]))
            return row
        notes.append(f"the API gives none; parsed from the wikitext's {found}")
    if chosen.get("content_revid") and chosen["content_revid"] != chosen["revid"]:
        notes.append(f"wikitext read at revid {chosen['content_revid']}")
    elif chosen.get("lastrevid") and chosen["lastrevid"] != chosen["revid"]:
        notes.append(f"the API answered at revid {chosen['lastrevid']}; the text read is the cited revision's")
    row.update(lat=_fmt(point[0]), lon=_fmt(point[1]), status=POINT, note="; ".join(notes))
    return row


# -------------------------------------------------------------------------------------------- the run

def write_table(rows: list[dict], dest: Path = DEST) -> Path:
    from . import safewrite

    path = Path(dest) / TABLE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["\t".join(COLUMNS)] + ["\t".join(str(r.get(c, "")).replace("\t", " ") for c in COLUMNS)
                                    for r in sorted(rows, key=lambda r: r["code"])]
    safewrite.write_text(path, "\n".join(lines) + "\n", encoding="utf-8", newline="")
    return path


def read_table(dest: Path = DEST) -> dict[str, dict[str, str]]:
    path = Path(dest) / TABLE_FILE
    if not path.exists():
        return {}
    with path.open(encoding="utf-8", newline="") as handle:
        return {r["code"]: r for r in csv.DictReader(handle, delimiter="\t")}


def fetch(codes: list[str] | None = None, dest: Path = DEST, notes: Path = NOTES_FILE,
          index: Path = FOLLOWUP_INDEX, refresh: bool = False, http=None, mirror: Path | None = None,
          sleep=time.sleep) -> list[dict]:
    """Ask English Wikipedia for each card's capital page, cache every answer, keep the revision read in
    ``mirror`` (by default the Wikipedia mirror), and write the table.

    ``codes`` defaults to :func:`gap_codes`. Rows of codes not asked for this time are kept, so the table
    accumulates; only titles and page ids not in the cache (or every one, with ``refresh``) are asked. An
    answer a refresh replaces by a different one is appended to :data:`REPLACED_FILE` first."""
    from . import wikipedia

    cells = note_rows(notes)
    codes = gap_codes(notes) if codes is None else codes
    unknown = [c for c in codes if c not in cells]
    if unknown:
        raise SystemExit(f"not in {notes}: {' '.join(unknown)}")
    fu = followups(index)
    plans = [plan(c, cells[c], followups_of(c, cells[c], fu)) for c in codes]
    cache = read_cache(dest)
    titles = sorted({t for p in plans for t in asked_titles(p)})
    pageids = sorted({pid for p in plans for pid in p["followups"] + p["why_ids"]})
    if not refresh:
        titles = [t for t in titles if f"title:{t}" not in cache]
        pageids = [pid for pid in pageids if f"pageid:{pid}" not in cache]
    if titles or pageids:
        http = http or wikipedia._session()
        today = dt.date.today().isoformat()
        answers = list(ask_titles(http, titles).values()) + list(ask_pageids(http, pageids).values())
        with_wikitext(http, answers, MIRROR if mirror is None else Path(mirror), today, sleep=sleep)
        replaced = []
        for answer in answers:
            answer["fetched"] = today
            old = cache.get(answer["asked"])
            if old is not None and not _same_answer(old, answer):
                replaced.append(old)
            cache[answer["asked"]] = answer
        keep_replaced(replaced, dest)
        write_cache(cache, dest)
    rows = {**read_table(dest), **{p["code"]: decide(p, cache) for p in plans}}
    write_table(list(rows.values()), dest)
    return [rows[c] for c in codes]


def rebuild(dest: Path = DEST, notes: Path = NOTES_FILE, index: Path = FOLLOWUP_INDEX) -> list[dict]:
    """The table again from the cache and ``regions.tsv``, for the codes it already holds: no network."""
    cells, fu, cache = note_rows(notes), followups(index), read_cache(dest)
    rows = [decide(plan(c, cells[c], followups_of(c, cells[c], fu)), cache)
            for c in sorted(read_table(dest)) if c in cells]
    write_table(rows, dest)
    return rows


def wikipedia_point(code: str, dest: Path = DEST) -> dict | None:
    """The card's capital point from English Wikipedia, cited, or ``None`` where the table has none.

    ``{"lat", "lon", "title", "pageid", "revid", "how", "cite", "note"}``, plus ``outside_km`` - the
    distance to the card's own region - where :func:`check` measured it (0.0 inside, more than
    :data:`FAR_KM` a likely wrong article)."""
    row = _table(str(dest)).get(code)
    if not row or row["status"] != POINT:
        return None
    out = {"lat": float(row["lat"]), "lon": float(row["lon"]), "title": row["title_used"],
           "pageid": int(row["pageid"]), "revid": int(row["revid"]), "how": row["how"],
           "cite": cite(row["pageid"], row["revid"]), "note": row["note"]}
    measured = _checks(str(dest)).get(code)
    if measured is not None:
        out["outside_km"] = measured
    return out


_TABLES: dict[str, dict] = {}


def _table(dest: str) -> dict[str, dict[str, str]]:
    path = Path(dest) / TABLE_FILE
    key = (dest, path.stat().st_mtime_ns if path.exists() else 0)
    if key not in _TABLES:
        _TABLES.clear()
        _TABLES[key] = read_table(Path(dest))
    return _TABLES[key]


def _checks(dest: str) -> dict[str, float]:
    path = Path(dest) / CHECK_FILE
    if not path.exists():
        return {}
    return {r["code"]: r["outside_km"] for r in json.loads(path.read_text(encoding="utf-8"))["rows"]}


# ------------------------------------------------------------------------------------------ the check

def haversine_km(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(min(1.0, a)))


def outside_km(geometry, lat: float, lon: float) -> float:
    """How far the point lies outside ``geometry`` (lon/lat degrees), in km; 0.0 inside.

    Measured in an azimuthal equidistant projection centred on the point, so the distance is true."""
    from pyproj import Transformer
    from shapely.geometry import Point
    from shapely.ops import transform

    if geometry.contains(Point(lon, lat)):
        return 0.0
    project = Transformer.from_crs("EPSG:4326", f"+proj=aeqd +lat_0={lat} +lon_0={lon} +units=m",
                                   always_xy=True).transform
    return round(transform(project, geometry).distance(Point(0, 0)) / 1000.0, 2)


def check(dest: Path = DEST, config: Path = Path("config.toml"), codes: list[str] | None = None) -> dict:
    """Every point's distance outside its card's own region, from ``BoundaryStore.from_config``.

    Written to ``wikipedia_check.json``; a point more than :data:`FAR_KM` outside is a likely wrong
    article, read by :func:`wikipedia_point` as ``outside_km``."""
    from . import codes as codes_mod
    from . import safewrite
    from .boundaries import BoundaryStore
    from .config import RunConfig

    store = BoundaryStore.from_config(RunConfig.load(config), allow_download=False)
    alpha2 = store.alpha2_to_alpha3()
    rows, failed = [], []
    for code, row in sorted(read_table(dest).items()):
        if row["status"] != POINT or (codes and code not in codes):
            continue
        try:
            geometry = store.record(codes_mod.parse_one(code, alpha2)).geometry
        except Exception as error:      # a card the store cannot draw is reported, not guessed
            failed.append({"code": code, "error": f"{type(error).__name__}: {error}"[:200]})
            continue
        km = outside_km(geometry, float(row["lat"]), float(row["lon"]))
        rows.append({"code": code, "title": row["title_used"], "outside_km": km, "far": km > FAR_KM})
    result = {"far_km": FAR_KM, "rows": rows, "failed": failed}
    safewrite.write_text(Path(dest) / CHECK_FILE, json.dumps(result, ensure_ascii=False, indent=1) + "\n",
                         encoding="utf-8")
    return result


# -------------------------------------------------------------------------------------------- the CLI

def not_stored(dest: Path = DEST, mirror: Path = MIRROR, points: bool = True) -> list[str]:
    """``<code> <cite>`` for the table's rows whose revision the mirror does not hold: of the rows with a
    point, which are the ones cited, or with ``points`` false of the rows whose page was refused."""
    from . import wikipedia

    return [f"{code} {cite(row['pageid'], row['revid'])}" for code, row in sorted(read_table(dest).items())
            if (row["status"] == POINT) == points and row.get("pageid") and row.get("revid") not in ("", "0")
            and wikipedia.stored_revision(Path(mirror), WIKI, row["pageid"], row["revid"]) is None]


def status(dest: Path = DEST, mirror: Path = MIRROR) -> dict:
    rows = read_table(dest)
    counts = {s: 0 for s in STATUSES}
    examples: dict[str, list[str]] = {s: [] for s in STATUSES}
    hows = {h: 0 for h in HOWS}
    for code, row in sorted(rows.items()):
        counts[row["status"]] = counts.get(row["status"], 0) + 1
        if len(examples.setdefault(row["status"], [])) < 8:
            examples[row["status"]].append(f"{code} {row['capitalEng']}")
        if row["status"] == POINT:
            hows[row["how"]] = hows.get(row["how"], 0) + 1
    lacking = not_stored(dest, mirror)
    return {"rows": len(rows), "statuses": counts, "point_by_how": hows, "examples": examples,
            "cited_revisions_not_in_the_mirror": len(lacking), "not_in_the_mirror": lacking[:20],
            "refused_pages_not_in_the_mirror": len(not_stored(dest, mirror, points=False))}


def _print(text: str) -> None:
    sys.stdout.buffer.write((text + "\n").encode("utf-8"))
    sys.stdout.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.capitalpoints", description=__doc__.split("\n\n")[0])
    parser.add_argument("--fetch", action="store_true", help="ask English Wikipedia for each card's capital")
    parser.add_argument("--codes", nargs="+", help="these cards, instead of the gap")
    parser.add_argument("--refresh", action="store_true", help="ask again for pages already cached")
    parser.add_argument("--rebuild", action="store_true", help="the table again from the cache, offline")
    parser.add_argument("--check", action="store_true", help="each point against its card's own region")
    parser.add_argument("--status", action="store_true", help="counts per status")
    parser.add_argument("--dest", type=datasets.resolve, default=DEST)
    parser.add_argument("--mirror", type=datasets.resolve, default=MIRROR,
                        help="the Wikipedia mirror the revisions read are kept in")
    parser.add_argument("--config", type=datasets.resolve, default=Path("config.toml"))
    args = parser.parse_args(argv)
    if args.fetch:
        rows = fetch(args.codes, args.dest, refresh=args.refresh, mirror=args.mirror)
        _print(f"{len(rows)} cards asked; " + ", ".join(
            f"{s} {sum(r['status'] == s for r in rows)}" for s in STATUSES))
    if args.rebuild:
        _print(f"{len(rebuild(args.dest))} rows rebuilt from the cache")
    if args.check:
        result = check(args.dest, args.config, args.codes)
        far = [r for r in result["rows"] if r["far"]]
        _print(f"{len(result['rows'])} points measured, {len(far)} more than {FAR_KM:g} km outside, "
               f"{len(result['failed'])} not drawable")
        for r in far:
            _print(f"  {r['code']:<10} {r['outside_km']:>8.1f} km  {r['title']}")
    if args.status or not (args.fetch or args.rebuild or args.check):
        _print(json.dumps(status(args.dest, args.mirror), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
