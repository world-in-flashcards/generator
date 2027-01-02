"""GeoNames, joined to our Wikidata items on GeoNames' own ``wkdt`` rows: names per language, and points.

    uv run python -m src.geonames --build             # data/geonames/joined.jsonl and codes.tsv (~5 min)
    uv run python -m src.geonames --status            # how many cards and capitals join, and why the rest do not
    uv run python -m src.geonames --show CODE|QID     # one card's or one item's GeoNames record, cited
    uv run python -m src.geonames --compare           # names against regions.tsv, points against capitals.json

What it is for
--------------

Requested 2026-10-18 by Jens Nordmark (@nordmarj): GeoNames' alternate names as **one more opinion on
the native names**, and "the city coordinates so we may use it for enhancing capital questions with a
point on the map later". It is evidence and coordinates. Nothing here writes ``assets/``, and no value
read from it is a fill: a reader cites it in a ``#why`` beside what the other sources say.

The files
---------

The dump was downloaded by hand on 2026-10-18 from https://download.geonames.org/export/dump/
into ``data/geonames_inbox/`` - **the server's robots.txt disallows every tool, so nothing here ever
fetches** - and unzipped it into ``data/geonames/``, where ``inbox_index.tsv`` records each file's
bytes, sha256 and URL. GeoNames is **CC BY 4.0** (``readme.txt``): a value used on a card is attributed
as :data:`ATTRIBUTION`.

The join, on codes only
-----------------------

``alternateNamesV2.txt`` carries a row whose ``isolanguage`` is ``wkdt`` for each geonameid GeoNames
has tied to a Wikidata item. That row, and nothing else, joins a geonameid to an item: **no name is
ever matched**. Our items are the ones the rest of the project already uses, never a second mapping:

* a card's **region items** are ``reports/wikidata.json``'s ``records[].item`` for its code, as
  :mod:`src.pronunciation` and :mod:`src.wikipedia` take them; the cards are ``regions.tsv``'s codes;
* a card's **capital items** are the ``P36`` links :mod:`src.pronunciation` stored in
  ``data/wikidata/pronunciation/items.jsonl``, kept where the link runs through one of the card's
  current region items, each with its rank, dates and whether it is current.

Where one item has several geonameids, or one geonameid several items, all are kept and flagged
(:data:`SEVERAL_GEONAMEIDS`, :data:`SHARED_GEONAMEID`).

**The second join, through ``link`` rows** (ruled 2026-10-18 by Jens Nordmark (@nordmarj)): a ``link`` row
whose URL is exactly ``https://en.wikipedia.org/wiki/<title>`` for the item's English Wikipedia sitelink, as
:mod:`src.wikipedia` stored it (``sitelinks.tsv`` for a region item, ``followups.tsv`` for a capital item).
The sitelink is the identifier: the URL is decoded (``%xx``, ``_``) and compared whole, a section link never
counts, and no title is searched. Three limits (:func:`resolve`): for a capital item only a populated place
(class ``P``) is taken from it; where both joins answer on different geonameids **the wkdt row wins** and the
item is flagged :data:`LINK_DISAGREES` - except that a capital item whose wkdt rows give no populated place
also takes the link join's ``P`` feature for its city point (:data:`CITY_VIA_LINK`, ruled the same day); and
every value it reached is cited ``geonames:<id> via link (...)``.

What is kept
------------

``joined.jsonl`` has one line per item of ours, ordered by Q number: the codes it serves and in which
role, and per geonameid the feature row of ``allCountries.txt`` (or ``no-country.txt``) - feature class
and code, population, **latitude and longitude**, admin codes (``adminCode5.txt``'s too) - and every
alternate name with its language and the ``isPreferredName``, ``isShortName``, ``isColloquial`` and
``isHistoric`` flags and the ``from``/``to`` columns. ``codes.tsv`` is the same join per card code.
``joined_meta.json`` records the dump date, each file's sha256 from ``inbox_index.tsv``, the inputs'
hashes and the counts. The build streams the big files - three passes, no file held in memory - and
writes the same bytes from the same inputs.

Every value a reader returns carries :func:`cite`'s string, ``geonames:<geonameid> (GeoNames dump
<date>, <zip> sha256:<16 hex>)``, so a ``#why`` can say where it came from.
"""

from __future__ import annotations

import argparse
import csv
import functools
import hashlib
import json
import math
import re
import sys
import unicodedata
import zipfile
from pathlib import Path
from . import datasets, inputs

DEST = datasets.path("geonames")
INBOX = datasets.path("geonames_inbox")
INDEX_FILE = "inbox_index.tsv"
JOINED_FILE = "joined.jsonl"
CODES_FILE = "codes.tsv"
META_FILE = "joined_meta.json"
COMPARE_FILE = "compare.json"

NOTES_FILE = datasets.resolve("assets/notes/regions.tsv")
WIKIDATA_REPORT = Path("reports/wikidata.json")
PRONUNCIATION_ITEMS = datasets.path("wikidata/pronunciation/items.jsonl")
CAPITALS_REPORT = Path("reports/capitals.json")
SITELINKS = datasets.path("wikipedia/sitelinks.tsv")        # every sitelink of every region item
FOLLOWUPS = datasets.path("wikipedia/followups.tsv")        # a capital item's sitelinks, by its `why`

NAMES_FILE = "alternateNamesV2.txt"
FEATURE_FILES = ("allCountries.txt", "no-country.txt")
ADM5_FILE = "adminCode5.txt"
# the file each value is read from -> the file downloaded by hand, whose sha256 inbox_index.tsv records
DOWNLOADED_AS = {"allCountries.txt": "allCountries.zip", "no-country.txt": "no-country.zip",
                 "alternateNamesV2.txt": "alternateNamesV2.zip", "adminCode5.txt": "adminCode5.zip"}

LICENCE = "CC BY 4.0, https://creativecommons.org/licenses/by/4.0/"
ATTRIBUTION = "GeoNames (https://www.geonames.org/), CC BY 4.0"
SHA_PREFIX = 16

WIKIDATA_TAG = "wkdt"
# isolanguage values that tag a code or a link, not a name in a language (readme.txt; counted 2026-10-18)
CODE_TAGS = frozenset({WIKIDATA_TAG, "link", "post", "unlc", "lauc", "iata", "icao", "uicn", "faac",
                       "geoid", "nuts", "tcid"})

# the geoname table's columns (readme.txt); `alternatenames` is read past, the alternate-names file has it all
FEATURE_COLUMNS = ("geonameid", "name", "asciiname", "alternatenames", "latitude", "longitude",
                   "feature_class", "feature_code", "country_code", "cc2", "admin1", "admin2", "admin3",
                   "admin4", "population", "elevation", "dem", "timezone", "modified")
NAME_COLUMNS = ("id", "geonameid", "lang", "name", "preferred", "short", "colloquial", "historic", "from", "to")
NAME_FLAGS = ("preferred", "short", "colloquial", "historic")

REGION = "region"
CAPITAL = "capital"
SEVERAL_GEONAMEIDS = "several-geonameids"    # one item, more than one wkdt row naming it
SHARED_GEONAMEID = "shared-geonameid"        # one geonameid whose wkdt rows name more than one item
NO_WKDT = "no-wkdt"                          # no wkdt row names the item
NO_FEATURE = "no-feature"                    # a wkdt geonameid with no row in allCountries / no-country

# a card's reasons, for --status
NO_ITEM = "no-item"                          # reports/wikidata.json has no item for the code
DASH = "dash"                                # regions.tsv says the card has no capital (`-`)
NOT_IN_STORE = "not-in-pronunciation-store"  # the code postdates the pronunciation store's pull
NO_P36 = "no-current-p36"                    # the store has the code, but no current capital for its item
JOINED = "joined"                            # at least one geonameid through a wkdt row
JOINED_LINK = "joined-via-link"              # every geonameid through a link row (no wkdt row names the item)

# the second join (ruled 2026-10-18 by Jens Nordmark (@nordmarj)): a `link` row whose URL is exactly the
# item's English Wikipedia sitelink - the sitelink is the identifier, never a name search
LINK_TAG = "link"
VIA_WKDT = "wkdt"
VIA_LINK = "link"
LINK_DISAGREES = "link-disagrees"            # both joins answer, on different geonameids: the wkdt row wins
LINK_OTHER_ITEM = "link-other-item"          # a link-joined geonameid whose own wkdt row names another item
CITY_VIA_LINK = "city-via-link"              # a capital whose wkdt rows give no populated place takes the link's
ENWIKI_URL = re.compile(r"https?://en\.wikipedia\.org/wiki/([^#?]+)")
FOLLOWUP_CAPITAL = re.compile(r"sitelink of (Q\d+): capital \(P36\)")

PLACE_CLASS = "P"                            # GeoNames' populated places: city, town, village
LANGUAGE_FILE = "iso-languagecodes.txt"
# regions.tsv language names neither pycountry, src.pronunciation nor GeoNames' table resolves (folded)
LANGUAGE_ALIASES = {
    "greek": {"el"}, "pashto": {"ps"}, "sinhalese": {"si"}, "haitian creole": {"ht"}, "uyghur": {"ug"},
    "mandarin chinese": {"zh"}, "taiwanese mandarin": {"zh"}, "standard moroccan amazigh": {"zgh", "ber"},
    "altai": {"alt"}, "maori": {"mi"}, "comorian": {"zdj", "swb", "wni", "wlc"}, "sidama": {"sid"},
    "punjabi": {"pa", "pan"}, "kyrgyz": {"ky", "kir"}, "cantonese": {"yue", "zh"}, "avar": {"av", "ava"},
    "buryat": {"bua", "bxr"}, "slovene": {"sl", "slv"}, "seychellois creole": {"crs"}, "nauruan": {"na", "nau"},
    "sesotho": {"st", "sot"}, "sotho": {"st", "sot"}, "ndebele": {"nr", "nd", "nbl", "nde"},
    "northern ndebele": {"nd", "nde"}, "southern ndebele": {"nr", "nbl"}, "tuvaluan": {"tvl"}, "swazi": {"ss", "ssw"}, "cook islands maori": {"rar"},
    "acehnese": {"ace"}, "meitei": {"mni"}, "mizo": {"lus"}, "norfuk": {"pih"}, "fula": {"ff", "ful"},
    "west frisian": {"fy", "fry"}, "tongan": {"to", "ton"}, "karakalpak": {"kaa"}, "moore": {"mos"},
    "sercquiais": {"nrf"}, "auregnais": {"nrf"}, "pitkern": {"pih"}, "tokelauan": {"tkl"},
    "abkhaz": {"ab", "abk"}, "kokborok": {"trp"},
    # Dhivehi's English Wikipedia title (ruled 2026-11-22 by Jens Nordmark (@nordmarj)), as GeoNames' table gave Dhivehi.
    "maldivian": {"dv", "div"},
    "boro": {"brx"},  # Boro (India), as regions.tsv names Bodo since 2026-11-22
}

CODES_COLUMNS = ("code", "region_items", "region_geonameids", "region", "capital_items",
                 "capital_geonameids", "capital", "flags")
FAR_KM = 25.0


# --------------------------------------------------------------------------------- the dump's identity

def read_index(dest: Path = DEST) -> dict[str, dict[str, str]]:
    """``inbox_index.tsv``: file -> its row (bytes, sha256, url, downloaded)."""
    path = Path(dest) / INDEX_FILE
    if not path.exists():
        return {}
    with path.open(encoding="utf-8", newline="") as handle:
        return {row["file"]: row for row in csv.DictReader(handle, delimiter="\t")}


def dump_date(dest: Path = DEST, inbox: Path = INBOX) -> str:
    """The date GeoNames wrote the dump: the alternate names zip member's date, else the download date."""
    zipped = Path(inbox) / DOWNLOADED_AS[NAMES_FILE]
    if zipped.exists():
        with zipfile.ZipFile(zipped) as archive:
            for info in archive.infolist():
                if info.filename == NAMES_FILE:
                    y, m, d = info.date_time[:3]
                    return f"{y:04d}-{m:02d}-{d:02d}"
    row = read_index(dest).get(DOWNLOADED_AS[NAMES_FILE], {})
    found = re.search(r"\d{4}-\d{2}-\d{2}", row.get("downloaded", ""))
    return found.group(0) if found else ""


def sha_of(file: str, dest: Path = DEST) -> str:
    """The sha256 inbox_index.tsv records for the file a value was read from (its zip where it came zipped)."""
    return read_index(dest).get(DOWNLOADED_AS.get(file, file), {}).get("sha256", "")


def cite(geonameid: int | str, file: str, date: str, sha256: str, via: str = VIA_WKDT) -> str:
    """``geonames:3038816 (GeoNames dump 2026-10-18, alternateNamesV2.zip sha256:355e714ec01f472d)``; a value
    the link join reached says so, ``geonames:2661552 via link (...)``."""
    downloaded = DOWNLOADED_AS.get(file, file)
    join = " via link" if via == VIA_LINK else ""
    return f"geonames:{geonameid}{join} (GeoNames dump {date}, {downloaded} sha256:{sha256[:SHA_PREFIX]})"


# -------------------------------------------------------------------------------------------- our items

def qid_number(item: str) -> int:
    return int(item[1:]) if re.fullmatch(r"Q\d+", item or "") else 1 << 62


def card_codes(notes: Path = NOTES_FILE) -> list[str]:
    """Every code of the deck, both levels: regions.tsv's code column (defunct units have left it)."""
    from . import notedata

    _, rows = notedata.read_table(Path(notes))
    return sorted({r[0].strip() for r in rows if r and r[0].strip()})


def region_items(records: list[dict], cards: list[str]) -> dict[str, tuple[str, ...]]:
    """``code -> its items in reports/wikidata.json``; a card with none is absent."""
    by_code = {r["code"]: tuple(sorted(set(r.get("item") or ()), key=qid_number)) for r in records}
    return {code: by_code[code] for code in cards if by_code.get(code)}


def capital_links(store_items, regions: dict[str, tuple[str, ...]]) -> dict[str, list[dict]]:
    """``code -> its P36 links`` from the pronunciation store, kept where the link runs through one of the
    card's current region items (an item the store had before reports/wikidata.json moved is dropped)."""
    out: dict[str, list[dict]] = {}
    for record in store_items:
        for link in record.get("codes", ()):
            if link.get("role") != CAPITAL or link.get("via") not in regions.get(link.get("code"), ()):
                continue
            out.setdefault(link["code"], []).append({
                "item": record["item"], "via": link["via"], "current": bool(link.get("current")),
                "rank": link.get("rank", ""), "start": link.get("start", ""), "end": link.get("end", ""),
                "statement": link.get("statement", "")})
    for links in out.values():
        links.sort(key=lambda l: (qid_number(l["item"]), l["statement"], l["start"]))
    return out


def store_codes(store_items) -> set[str]:
    """The codes the pronunciation store was pulled for (any role)."""
    return {link["code"] for record in store_items for link in record.get("codes", ()) if link.get("code")}


def region_codes(store_items) -> set[str]:
    """The codes the pronunciation store holds a region item for."""
    return {link["code"] for record in store_items for link in record.get("codes", ())
            if link.get("role") == REGION and link.get("code")}


def extract_codes(dest: Path = DEST) -> set[str]:
    """The codes the extract on disk gives a region item; none where it was never built."""
    path = Path(dest) / CODES_FILE
    if not path.exists():
        return set()
    with path.open(encoding="utf-8", newline="") as handle:
        return {row["code"] for row in csv.DictReader(handle, delimiter="\t") if row.get("region_items")}


def our_items(regions: dict[str, tuple[str, ...]], capitals: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """``item -> the codes it serves``: ``{"code", "role", ...}``, regions first, sorted."""
    out: dict[str, list[dict]] = {}
    for code, items in regions.items():
        for item in items:
            out.setdefault(item, []).append({"code": code, "role": REGION, "ambiguous": len(items) > 1})
    for code, links in capitals.items():
        for link in links:
            out.setdefault(link["item"], []).append({"code": code, "role": CAPITAL, "via": link["via"],
                                                     "current": link["current"], "rank": link["rank"],
                                                     "start": link["start"], "end": link["end"]})
    for links in out.values():
        links.sort(key=lambda l: (l["role"] != REGION, l["code"], l.get("via", ""), l.get("start", "")))
    return out


def read_store(path: Path = PRONUNCIATION_ITEMS) -> list[dict]:
    if not Path(path).exists():
        return []
    with Path(path).open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


# ------------------------------------------------------------------------------------------- streaming

def _lines(path: Path):
    """The file's lines without their line ending, streamed."""
    with Path(path).open(encoding="utf-8", newline="") as handle:
        for line in handle:
            yield line.rstrip("\r\n")


def enwiki_titles(items, sitelinks: Path = SITELINKS, followups: Path = FOLLOWUPS) -> dict[str, set[str]]:
    """``item -> its English Wikipedia sitelink title(s)``, as :mod:`src.wikipedia` stored them: a region item's
    from ``sitelinks.tsv``, a capital item's from ``followups.tsv`` (``sitelink of Q70: capital (P36) of Q39``).
    An item stored with two titles (a page renamed between pulls) keeps both."""
    wanted = set(items)
    out: dict[str, set[str]] = {}
    if Path(sitelinks).exists():
        with Path(sitelinks).open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle, delimiter="\t"):
                if row.get("wiki") == "en" and row.get("item") in wanted and row.get("title"):
                    out.setdefault(row["item"], set()).add(row["title"])
    if Path(followups).exists():
        with Path(followups).open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle, delimiter="\t"):
                if row.get("kind") != CAPITAL or row.get("wiki") != "en" or not row.get("title"):
                    continue
                for item in FOLLOWUP_CAPITAL.findall(row.get("why", "")):
                    if item in wanted:
                        out.setdefault(item, set()).add(row["title"])
    return out


def link_title(url: str) -> str | None:
    """The English Wikipedia page a GeoNames ``link`` row names, as a sitelink is written; ``None`` for any
    other site, and for a section (``#``) or a query, which is not the page's identifier."""
    from urllib.parse import unquote

    found = ENWIKI_URL.fullmatch(url.strip())
    return unquote(found.group(1)).replace("_", " ") if found else None


def join_rows(path: Path, items: set[str], titles: dict[str, set[str]] | None = None
              ) -> tuple[dict[str, list[int]], dict[str, dict[int, int]]]:
    """Pass 1: ``(item -> geonameids of the wkdt rows naming it, item -> {geonameid: link row id}`` of the
    link rows whose URL is exactly one of the item's enwiki sitelinks``)``."""
    by_title: dict[str, set[str]] = {}
    for item, names_ in (titles or {}).items():
        if item in items:
            for title in names_:
                by_title.setdefault(title, set()).add(item)
    wkdt: dict[str, set[int]] = {}
    link: dict[str, dict[int, int]] = {}
    for line in _lines(path):
        if "\twkdt\t" in line:
            parts = line.split("\t")
            if len(parts) > 3 and parts[2] == WIKIDATA_TAG and parts[3] in items:
                wkdt.setdefault(parts[3], set()).add(int(parts[1]))
        elif by_title and "\tlink\t" in line:
            parts = line.split("\t")
            if len(parts) > 3 and parts[2] == LINK_TAG:
                title = link_title(parts[3])
                for item in by_title.get(title, ()) if title else ():
                    gid, row_id = int(parts[1]), int(parts[0])
                    link.setdefault(item, {})
                    link[item][gid] = min(row_id, link[item].get(gid, row_id))
    return {i: sorted(g) for i, g in wkdt.items()}, link


def wkdt_links(path: Path, items: set[str]) -> dict[str, list[int]]:
    """``item -> its geonameids``, from the wkdt rows naming one of ``items`` (the first join alone)."""
    return join_rows(path, items)[0]


def resolve(items: dict[str, list[dict]], wkdt: dict[str, list[int]], link: dict[str, dict[int, int]],
            features: dict[int, dict]
            ) -> tuple[dict[str, list[tuple[int, str, int | None]]], dict[str, list[int]], set[str]]:
    """Which geonameids each item takes, and by which join: ``(item -> [(geonameid, via, link row)],
    item -> the link join's geonameids where they disagree with the wkdt row's, the items given a city by
    the link join)``.

    The three limits ruled 2026-10-18 by Jens Nordmark (@nordmarj): a link-joined geonameid needs a feature row,
    and **for a capital item only a populated place** (class ``P``; an item that is a region too keeps its area,
    the card's own feature); **where both joins answer and share no geonameid, the wkdt row wins** and the item
    is flagged :data:`LINK_DISAGREES`; and every link-joined value says so in its cite (:func:`cite`).

    **One exception to the wkdt row winning** (ruled the same day by Jens Nordmark (@nordmarj)): a capital item
    whose wkdt rows give **no populated place** (they name its municipality, an ``A.ADM2``) also takes the link
    join's ``P`` features, for its city point only, flagged :data:`CITY_VIA_LINK`; wherever a wkdt row gives a
    ``P`` feature it still wins."""
    chosen: dict[str, list[tuple[int, str, int | None]]] = {}
    disagree: dict[str, list[int]] = {}
    city: set[str] = set()
    for item, codes in items.items():
        roles = {c["role"] for c in codes}
        by_link = {g: r for g, r in link.get(item, {}).items() if g in features
                   and (REGION in roles or features[g]["feature_class"] == PLACE_CLASS)}
        if wkdt.get(item):
            chosen[item] = [(g, VIA_WKDT, None) for g in wkdt[item]]
            if by_link and not set(by_link) & set(wkdt[item]):
                disagree[item] = sorted(by_link)
            places = {g: r for g, r in link.get(item, {}).items()
                      if features.get(g, {}).get("feature_class") == PLACE_CLASS and g not in wkdt[item]}
            if CAPITAL in roles and places and not any(
                    features.get(g, {}).get("feature_class") == PLACE_CLASS for g in wkdt[item]):
                chosen[item] += [(g, VIA_LINK, places[g]) for g in sorted(places)]
                city.add(item)
        elif by_link:
            chosen[item] = [(g, VIA_LINK, by_link[g]) for g in sorted(by_link)]
    return chosen, disagree, city


def name_rows(path: Path, geonameids: set[int]) -> dict[int, list[dict]]:
    """Pass 2: ``geonameid -> every alternate-name row of it``, flags as booleans, ordered by row id."""
    wanted = {str(g) for g in geonameids}
    out: dict[int, list[dict]] = {}
    for line in _lines(path):
        head = line.split("\t", 2)
        if len(head) < 3 or head[1] not in wanted:
            continue
        parts = (line.split("\t") + [""] * len(NAME_COLUMNS))[:len(NAME_COLUMNS)]
        row = dict(zip(NAME_COLUMNS, parts))
        entry = {"id": int(row["id"]), "lang": row["lang"], "name": row["name"],
                 "from": row["from"], "to": row["to"]}
        entry.update({flag: row[flag] == "1" for flag in NAME_FLAGS})
        out.setdefault(int(row["geonameid"]), []).append(entry)
    for rows in out.values():
        rows.sort(key=lambda r: r["id"])
    return out


def _number(text: str) -> int | None:
    try:
        return int(text)
    except ValueError:
        return None


def feature_rows(paths, geonameids: set[int]) -> dict[int, dict]:
    """Pass 3: ``geonameid -> its feature row``, from each file that exists, the first file winning."""
    wanted = {str(g) for g in geonameids}
    out: dict[int, dict] = {}
    for path in paths:
        if not Path(path).exists():
            continue
        for line in _lines(path):
            gid = line[:line.find("\t")]
            if gid not in wanted or int(gid) in out:
                continue
            row = dict(zip(FEATURE_COLUMNS, line.split("\t")))
            out[int(gid)] = {
                "geonameid": int(gid), "name": row.get("name", ""), "asciiname": row.get("asciiname", ""),
                "latitude": float(row["latitude"]), "longitude": float(row["longitude"]),
                "feature_class": row.get("feature_class", ""), "feature_code": row.get("feature_code", ""),
                "country_code": row.get("country_code", ""), "cc2": row.get("cc2", ""),
                "admin1": row.get("admin1", ""), "admin2": row.get("admin2", ""),
                "admin3": row.get("admin3", ""), "admin4": row.get("admin4", ""),
                "population": _number(row.get("population", "")), "elevation": _number(row.get("elevation", "")),
                "dem": _number(row.get("dem", "")), "timezone": row.get("timezone", ""),
                "modified": row.get("modified", ""), "file": Path(path).name}
    return out


def adm5_codes(path: Path, geonameids: set[int]) -> dict[int, str]:
    if not Path(path).exists():
        return {}
    wanted = {str(g) for g in geonameids}
    out = {}
    for line in _lines(path):
        parts = line.split("\t")
        if len(parts) > 1 and parts[0] in wanted:
            out[int(parts[0])] = parts[1]
    return out


# ------------------------------------------------------------------------------------------------ build

def _sha256(path: Path) -> str:
    if not Path(path).exists():
        return ""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def assemble(items: dict[str, list[dict]], chosen: dict[str, list[tuple[int, str, int | None]]],
             disagree: dict[str, list[int]], names: dict[int, list[dict]], features: dict[int, dict],
             adm5: dict[int, str], city: set[str] = frozenset()) -> list[dict]:
    """One record per item of ours, ordered by Q number; geonameids ascending inside it, each with its join."""
    records = []
    for item in sorted(items, key=qid_number):
        flags: list[str] = []
        entries = []
        picks = chosen.get(item, [])
        if not any(via == VIA_WKDT for _, via, _ in picks):
            flags.append(NO_WKDT)
        if len(picks) > 1:
            flags.append(SEVERAL_GEONAMEIDS)
        for gid, via, link_row in picks:
            rows = names.get(gid, [])
            others = sorted({r["name"] for r in rows if r["lang"] == WIKIDATA_TAG} - {item}, key=qid_number)
            entry = dict(features.get(gid) or {"geonameid": gid, "missing": True})
            if gid in adm5:
                entry["admin5"] = adm5[gid]
            entry["join"] = via
            if link_row is not None:
                entry["link_row"] = link_row
            entry["other_items"] = others
            entry["names"] = [r for r in rows if r["lang"] != WIKIDATA_TAG]
            if others and SHARED_GEONAMEID not in flags:
                flags.append(SHARED_GEONAMEID)
            if others and via == VIA_LINK and LINK_OTHER_ITEM not in flags:
                flags.append(LINK_OTHER_ITEM)
            if gid not in features and NO_FEATURE not in flags:
                flags.append(NO_FEATURE)
            entries.append(entry)
        record = {"item": item, "codes": items[item], "geonames": entries, "flags": flags}
        if item in city:
            flags.append(CITY_VIA_LINK)
        if item in disagree:
            flags.append(LINK_DISAGREES)
            record["link_geonameids"] = disagree[item]
        records.append(record)
    return records


def code_rows(cards: list[str], regions: dict[str, tuple[str, ...]], capitals: dict[str, list[dict]],
              stored: set[str], by_item: dict[str, dict], dashes: set[str]) -> list[dict]:
    """One row per card: its region and current capital items, their geonameids, and why a side has none."""
    def side(items) -> tuple[list[int], str, list[str]]:
        gids, flags, joins = [], [], set()
        for item in items:
            record = by_item.get(item, {})
            flags += record.get("flags", [])
            found = [g for g in record.get("geonames", ()) if not g.get("missing")]
            gids += [g["geonameid"] for g in found]
            joins |= {g.get("join", VIA_WKDT) for g in found}
        if gids:
            return sorted(set(gids)), (JOINED if VIA_WKDT in joins else JOINED_LINK), flags
        if any(g for item in items for g in by_item.get(item, {}).get("geonames", ())):
            return [], NO_FEATURE, flags
        return [], NO_WKDT, flags

    rows = []
    for code in cards:
        items = regions.get(code, ())
        r_gids, r_state, r_flags = side(items) if items else ([], NO_ITEM, [])
        current = [l["item"] for l in capitals.get(code, ()) if l["current"]]
        current = sorted(set(current), key=qid_number)
        if code in dashes:
            c_gids, c_state, c_flags = [], DASH, []
        elif not items:
            c_gids, c_state, c_flags = [], NO_ITEM, []
        elif current:
            c_gids, c_state, c_flags = side(current)
        elif code not in stored:
            c_gids, c_state, c_flags = [], NOT_IN_STORE, []
        else:
            c_gids, c_state, c_flags = [], NO_P36, []
        kept = (SEVERAL_GEONAMEIDS, SHARED_GEONAMEID, LINK_DISAGREES, LINK_OTHER_ITEM, CITY_VIA_LINK)
        flags = sorted(set([f"region:{f}" for f in r_flags if f in kept]
                           + [f"capital:{f}" for f in c_flags if f in kept]
                           + (["region:several-items"] if len(items) > 1 else [])
                           + (["capital:several-items"] if len(current) > 1 else [])))
        rows.append({"code": code, "region_items": " | ".join(items),
                     "region_geonameids": " | ".join(map(str, r_gids)), "region": r_state,
                     "capital_items": " | ".join(current), "capital_geonameids": " | ".join(map(str, c_gids)),
                     "capital": c_state, "flags": ", ".join(flags)})
    return rows


def capital_dashes(notes: Path = NOTES_FILE) -> set[str]:
    """The cards whose capitalEng is `-` in regions.tsv: no capital, by ruling."""
    return {code for code, cells in note_cells(notes).items() if cells.get("capitalEng") == "-"}


def note_cells(notes: Path = NOTES_FILE) -> dict[str, dict[str, str]]:
    from . import notedata

    header, rows = notedata.read_table(Path(notes))
    return {r[0].strip(): {h: (r[i].strip() if i < len(r) else "") for i, h in enumerate(header)}
            for r in rows if r and r[0].strip()}


def build(dest: Path = DEST, notes: Path = NOTES_FILE, wikidata_report: Path = WIKIDATA_REPORT,
          store: Path = PRONUNCIATION_ITEMS, inbox: Path = INBOX, sitelinks: Path = SITELINKS,
          followups: Path = FOLLOWUPS, log=print) -> dict:
    """Join, stream the three passes, and write joined.jsonl, codes.tsv and joined_meta.json.

    The extract is rewritten whole, so a missing input is refused (`inputs.ReportMissing`), and a report without a
    card that the extract or the pronunciation store has a region item for."""
    from . import safewrite, wikidata

    dest = Path(dest)
    names_path = dest / NAMES_FILE
    if not names_path.exists():
        raise SystemExit(f"{names_path} is missing: unzip the hand download from {inbox} first")
    cards = card_codes(notes)
    for path, command in ((store, "python -m src.pronunciation --pull"), (sitelinks, "python -m src.wikipedia --pull"),
                          (followups, "python -m src.wikipedia --followups")):
        inputs.require_file(path, command)
    store_items = read_store(store)
    stored = region_codes(store_items) | extract_codes(dest)
    records = wikidata.require_records(wikidata_report, [code for code in cards if code in stored])
    regions = region_items(records, cards)
    capitals = capital_links(store_items, regions)
    items = our_items(regions, capitals)
    log(f"{len(cards)} cards, {len(regions)} with a region item; {len(items)} items to join")

    titles = enwiki_titles(items, sitelinks, followups)
    log(f"{len(titles)} items have an enwiki sitelink")
    log(f"pass 1: wkdt rows, and link rows naming one of those sitelinks, in {NAMES_FILE}")
    wkdt, link = join_rows(names_path, set(items), titles)
    candidates = {g for ids in wkdt.values() for g in ids} | {g for found in link.values() for g in found}
    log(f"  wkdt rows for {len(wkdt)} items, link rows for {len(link)}; {len(candidates)} geonameids")
    log(f"pass 2: feature rows in {', '.join(FEATURE_FILES)}")
    features = feature_rows([dest / f for f in FEATURE_FILES], candidates)
    chosen, disagree, city = resolve(items, wkdt, link, features)
    gids = {g for picks in chosen.values() for g, _, _ in picks}
    features = {g: f for g, f in features.items() if g in gids}
    log(f"pass 3: every alternate name of the {len(gids)} geonameids kept")
    names = name_rows(names_path, gids)
    adm5 = adm5_codes(dest / ADM5_FILE, gids)
    joined = assemble(items, chosen, disagree, names, features, adm5, city)

    by_item = {r["item"]: r for r in joined}
    rows = code_rows(cards, regions, capitals, store_codes(store_items), by_item, capital_dashes(notes))
    text = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in joined)
    safewrite.write_text(dest / JOINED_FILE, text)
    table = "\t".join(CODES_COLUMNS) + "\n" + "".join(
        "\t".join(str(row[c]) for c in CODES_COLUMNS) + "\n" for row in rows)
    safewrite.write_text(dest / CODES_FILE, table)
    index = read_index(dest)
    meta = {
        "dump_date": dump_date(dest, inbox), "licence": LICENCE, "attribution": ATTRIBUTION,
        "files": {f: {"downloaded_as": DOWNLOADED_AS[f], "sha256": index.get(DOWNLOADED_AS[f], {}).get("sha256", ""),
                      "url": index.get(DOWNLOADED_AS[f], {}).get("url", "")}
                  for f in (NAMES_FILE, *FEATURE_FILES, ADM5_FILE)},
        "inputs": {str(p).replace("\\", "/"): _sha256(p)
                   for p in (notes, wikidata_report, store, sitelinks, followups)},
        "counts": {"cards": len(cards), "items": len(joined),
                   "items_joined": sum(1 for r in joined if r["geonames"]),
                   "items_joined_via_link": sum(1 for r in joined if r["geonames"] and NO_WKDT in r["flags"]),
                   "items_link_disagrees": len(disagree), "items_city_via_link": len(city),
                   "geonameids": len(gids),
                   "geonameids_with_feature": len(features), "names": sum(len(v) for v in names.values())},
    }
    safewrite.write_text(dest / META_FILE, json.dumps(meta, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    load.cache_clear()
    log(f"wrote {dest / JOINED_FILE}, {dest / CODES_FILE}, {dest / META_FILE}")
    return meta


# ---------------------------------------------------------------------------------------------- readers

@functools.lru_cache(maxsize=4)
def load(dest: str = str(DEST)) -> tuple[dict[str, dict], dict[str, dict], dict]:
    """``(item -> record, code -> codes.tsv row, meta)``, read once per folder."""
    root = Path(dest)
    path = root / JOINED_FILE
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing: run `uv run python -m src.geonames --build`")
    with path.open(encoding="utf-8") as handle:
        items = {r["item"]: r for r in map(json.loads, handle) if r}
    with (root / CODES_FILE).open(encoding="utf-8", newline="") as handle:
        codes = {r["code"]: r for r in csv.DictReader(handle, delimiter="\t")}
    meta = json.loads((root / META_FILE).read_text(encoding="utf-8"))
    return items, codes, meta


def _cite_for(meta: dict, gid: int, file: str, via: str = VIA_WKDT) -> str:
    return cite(gid, file, meta.get("dump_date", ""), meta.get("files", {}).get(file, {}).get("sha256", ""), via)


def names(qid: str, dest: Path = DEST, codes: bool = False) -> list[dict]:
    """Every alternate name GeoNames holds for the item, each with its geonameid, flags and cite.

    Rows tagged as a code or link (:data:`CODE_TAGS`) are left out unless ``codes``; a row with an empty
    language tag is a name in no stated language and is kept."""
    items, _, meta = load(str(dest))
    out = []
    for entry in items.get(qid, {}).get("geonames", ()):
        gid = entry["geonameid"]
        for row in entry.get("names", ()):
            if not codes and row["lang"] in CODE_TAGS:
                continue
            via = entry.get("join", VIA_WKDT)
            out.append({**row, "geonameid": gid, "join": via, "cite": _cite_for(meta, gid, NAMES_FILE, via)})
    return out


def record_of(qid: str, dest: Path = DEST) -> dict:
    """The item's joined.jsonl record, or ``{}`` where it is not one of our items."""
    return load(str(dest))[0].get(qid, {})


def point(qid: str, dest: Path = DEST) -> list[dict]:
    """The item's point per geonameid - several where several geonameids name it (flagged), none where none."""
    items, _, meta = load(str(dest))
    out = []
    for entry in items.get(qid, {}).get("geonames", ()):
        if entry.get("missing"):
            continue
        out.append({"geonameid": entry["geonameid"], "latitude": entry["latitude"], "longitude": entry["longitude"],
                    "feature_code": f"{entry['feature_class']}.{entry['feature_code']}",
                    "place": entry["feature_class"] == PLACE_CLASS,
                    "population": entry.get("population"), "name": entry.get("name", ""),
                    "join": entry.get("join", VIA_WKDT),
                    "cite": _cite_for(meta, entry["geonameid"], entry.get("file", FEATURE_FILES[0]),
                                      entry.get("join", VIA_WKDT))})
    return out


def city_point(qid: str, dest: Path = DEST) -> tuple[dict | None, str]:
    """The one populated-place point (feature class ``P``) of a capital item, and why there is none.

    A wkdt row sometimes ties a city's item to its municipality (``A.ADM2``: Porto Velho, Leticia, Halifax
    Regional Municipality), whose point is an area's, tens of km from the city; such a point is not a city's.
    Returns ``(point, "")``, or ``(None, reason)``: ``not-joined``, ``no-place-feature`` or ``several-places``."""
    points = point(qid, dest)
    if not points:
        return None, "not-joined"
    places = [p for p in points if p["place"]]
    if not places:
        return None, "no-place-feature"
    if len(places) > 1:
        return None, "several-places"
    return places[0], ""


def items_for(code: str, dest: Path = DEST) -> tuple[list[str], list[str]]:
    """``(region items, current capital items)`` of a card, as the build joined them."""
    _, codes, _ = load(str(dest))
    row = codes.get(code)
    if row is None:
        return [], []
    split = lambda cell: [v for v in cell.split(" | ") if v]
    return split(row["region_items"]), split(row["capital_items"])


def preferred(qid: str, languages: set[str], dest: Path = DEST) -> list[dict]:
    """The item's names in one of ``languages`` (ISO 639 codes) flagged isPreferredName, not historic."""
    return [n for n in names(qid, dest) if base_language(n["lang"]) in languages
            and n["preferred"] and not n["historic"]]


def base_language(tag: str) -> str:
    """``zh-Hant`` -> ``zh``; ``fr_1793`` stays itself (a historic usage, not French)."""
    return (tag or "").split("-")[0].lower()


# ------------------------------------------------------------------------------------------------ status

def status(dest: Path = DEST) -> dict:
    """The coverage counts, read off codes.tsv and joined.jsonl."""
    items, codes, meta = load(str(dest))
    region = {}
    capital = {}
    for row in codes.values():
        region[row["region"]] = region.get(row["region"], 0) + 1
        capital[row["capital"]] = capital.get(row["capital"], 0) + 1
    flagged = {}
    for row in codes.values():
        for flag in filter(None, (f.strip() for f in row["flags"].split(","))):
            flagged[flag] = flagged.get(flag, 0) + 1
    capital_items = {i for row in codes.values() for i in row["capital_items"].split(" | ") if i}
    with_point = {i for i in capital_items if point(i, dest)}
    city = {}
    for item in capital_items:
        found, why = city_point(item, dest)
        city[why or "one-place-point"] = city.get(why or "one-place-point", 0) + 1
    cards_with_city = sum(1 for row in codes.values() if row["capital"] in (JOINED, JOINED_LINK) and any(
        city_point(i, dest)[0] for i in row["capital_items"].split(" | ") if i))
    return {"dump_date": meta.get("dump_date"), "cards": len(codes), "region": dict(sorted(region.items())),
            "capital": dict(sorted(capital.items())), "flags": dict(sorted(flagged.items())),
            "capital_items": len(capital_items), "capital_items_with_point": len(with_point),
            "capital_items_city_point": dict(sorted(city.items())), "cards_with_a_city_point": cards_with_city,
            "items": len(items), "items_joined": sum(1 for r in items.values() if r["geonames"])}


def examples(dest: Path = DEST, side: str = "region", state: str = NO_WKDT, n: int = 10) -> list[str]:
    _, codes, _ = load(str(dest))
    return [row["code"] + (f" {row[side + '_items']}" if row[side + "_items"] else "")
            for row in codes.values() if row[side] == state][:n]


# ------------------------------------------------------------------------------------------------ compare

def halves(value: str, language: str) -> list[tuple[str, tuple[str, ...]]]:
    """A native field paired with the `language` cell in order; one half spelled alike takes every language.

    A trailing qualifier in brackets is the card's, not the name's, and is dropped."""
    value = (value or "").strip()
    if not value or value == "-":
        return []
    parts = [re.sub(r"\s*\([^()]*\)$", "", p).strip() for p in value.split(" / ")]
    langs = [l.strip() for l in (language or "").split("/") if l.strip()]
    if not langs:
        return [(p, ()) for p in parts]
    if len(parts) == len(langs):
        return [(p, (l,)) for p, l in zip(parts, langs)]
    # `language` names English where it is official, though the native name stays non-English (2026-10-01)
    native = [l for l in langs if l.casefold() != "english"]
    if native and len(parts) == len(native):
        return [(p, (l,)) for p, l in zip(parts, native)]
    if len(parts) == 1:
        return [(parts[0], tuple(native or langs))]
    return [(p, ()) for p in parts]


def _same(a: str, b: str) -> str:
    if a == b:
        return "same"
    na, nb = unicodedata.normalize("NFC", a), unicodedata.normalize("NFC", b)
    if na.casefold() == nb.casefold():
        return "same-case-or-normalisation"
    from .text import fold_tight

    if fold_tight(a) and fold_tight(a) == fold_tight(b):
        return "same-folded"
    return ""


def compare_name(value: str, candidates: list[dict]) -> tuple[str, list[str]]:
    """The verdict of one half against an item's names in the half's languages, and the preferred ones."""
    if not candidates:
        return "no-name-in-language", []
    pref = [c["name"] for c in candidates if c["preferred"] and not c["historic"]]
    for name in pref:
        verdict = _same(value, name)
        if verdict:
            return verdict, pref
    if pref:
        return "differs", pref
    for c in candidates:
        if not c["historic"] and _same(value, c["name"]):
            return "no-preferred-one-listed-equal", [c["name"]]
    return "no-preferred-none-equal", sorted({c["name"] for c in candidates})[:6]


@functools.lru_cache(maxsize=4)
def _language_table(dest: str) -> dict[str, frozenset[str]]:
    """GeoNames' own ``iso-languagecodes.txt``: folded language name -> its ISO 639 codes. A name with a
    bracketed qualifier (``Nepali (macrolanguage)``) is also filed under the name before the bracket."""
    from .text import fold_letters

    path = Path(dest) / LANGUAGE_FILE
    out: dict[str, set[str]] = {}
    if not path.exists():
        return {}
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle, delimiter="\t"))
    for row in rows[1:]:
        if len(row) < 4:
            continue
        codes = {c.strip().rstrip("*").strip() for cell in row[:3] for c in cell.split("/") if c.strip()}
        for name in {row[3], re.sub(r"\s*\(.*\)$", "", row[3])}:
            out.setdefault(fold_letters(name).strip(), set()).update(codes)
    return {k: frozenset(v) for k, v in out.items()}


def language_codes(name: str, dest: Path = DEST) -> set[str]:
    """The ISO 639 codes GeoNames may tag a name in the language ``regions.tsv`` calls ``name`` with:
    :func:`src.pronunciation.codes_for_language_name`, GeoNames' own table, and :data:`LANGUAGE_ALIASES`."""
    from .pronunciation import codes_for_language_name
    from .text import fold_letters

    folded = fold_letters(name).strip()
    codes = set(codes_for_language_name(name)) | set(_language_table(str(dest)).get(folded, ()))
    return codes | set(LANGUAGE_ALIASES.get(folded, ()))


def compare_names(dest: Path = DEST, notes: Path = NOTES_FILE) -> dict:
    """placeOri and capitalOri against GeoNames' names of the card's region and current capital items."""
    cells = note_cells(notes)
    out = {"placeOri": {}, "capitalOri": {}}
    for code in sorted(cells):
        region, capital = items_for(code, dest)
        for field, items in (("placeOri", region), ("capitalOri", capital)):
            joined = [item for item in items if record_of(item, dest).get("geonames")]
            if not joined:
                continue        # no geonameid: counted by --status, not a name verdict
            pool = [n for item in joined for n in names(item, dest)]
            for half, langs in halves(cells[code].get(field, ""), cells[code].get("language", "")):
                if not langs:
                    verdict = "no-language-cell" if not cells[code].get("language") else "unpaired"
                    found = []
                else:
                    tags = set().union(*(language_codes(l, dest) for l in langs))
                    if not tags:
                        verdict, found = "unknown-language", []
                    else:
                        verdict, found = compare_name(half, [n for n in pool if base_language(n["lang"]) in tags])
                out[field].setdefault(verdict, []).append(
                    {"code": code, "ours": half, "language": " / ".join(langs), "geonames": found,
                     "items": items})
    return out


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(min(1.0, a)))


def compare_points(dest: Path = DEST, capitals_report: Path = CAPITALS_REPORT) -> dict:
    """Per card, the nearest GeoNames capital point to Natural Earth's and to Overture's capital points."""
    rows = {r["code"]: r for r in json.loads(Path(capitals_report).read_text(encoding="utf-8"))["rows"]}
    out = {"naturalearth": [], "overture": []}
    for code in sorted(rows):
        _, capital = items_for(code, dest)
        ours = [(item, p) for item in capital for p in point(item, dest)]
        if not ours:
            continue
        for source, key, pick in (("naturalearth", "natural_earth_points", lambda e: (e[0], e[1], e[2])),
                                  ("overture", "overture_points", lambda e: (e[1], e[2], e[3]))):
            theirs = [pick(e) for e in rows[code].get(key) or ()]
            if not theirs:
                continue
            best = min(((haversine_km(p["latitude"], p["longitude"], lat, lon), item, p, name)
                        for item, p in ours for name, lon, lat in theirs), key=lambda t: t[0])
            km, item, p, name = best
            out[source].append({"code": code, "km": round(km, 2), "item": item, "geonameid": p["geonameid"],
                                "geonames_name": p["name"], "feature_code": p["feature_code"], "join": p["join"],
                                "their_name": name,
                                "decision": (rows[code].get("decision") or {}).get("value", ""),
                                "ours": rows[code].get("ours", "")})
    return out


def compare(dest: Path = DEST, notes: Path = NOTES_FILE, capitals_report: Path = CAPITALS_REPORT) -> dict:
    from . import safewrite

    result = {"names": compare_names(dest, notes), "points": compare_points(dest, capitals_report)}
    safewrite.write_text(Path(dest) / COMPARE_FILE,
                         json.dumps(result, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    return result


# ------------------------------------------------------------------------------------------------- CLI

def show(key: str, dest: Path = DEST) -> str:
    items, codes, meta = load(str(dest))
    lines = []
    if re.fullmatch(r"Q\d+", key):
        targets = [("item", key)]
    elif key in codes:
        row = codes[key]
        lines.append(f"{key}: region {row['region']}, capital {row['capital']}" + (f"; {row['flags']}" if row["flags"] else ""))
        region, capital = items_for(key, dest)
        targets = [("region", i) for i in region] + [("capital", i) for i in capital]
    else:
        return f"{key}: not a card code of regions.tsv nor a Q id"
    for role, item in targets:
        record = items.get(item)
        if record is None:
            lines.append(f"  {role} {item}: not one of our items")
            continue
        lines.append(f"  {role} {item}" + (f" [{', '.join(record['flags'])}]" if record["flags"] else ""))
        for p in point(item, dest):
            lines.append(f"    point {p['latitude']:.5f}, {p['longitude']:.5f}  {p['feature_code']}  "
                         f"pop {p['population']}  {p['name']}  {p['cite']}")
        for entry in record["geonames"]:
            lines.append(f"    geonames:{entry['geonameid']} joined via {entry.get('join', VIA_WKDT)}"
                         + (f" (link row {entry['link_row']})" if entry.get("link_row") else ""))
            if entry.get("other_items"):
                lines.append(f"    geonames:{entry['geonameid']} also names {', '.join(entry['other_items'])}")
        if record.get("link_geonameids"):
            lines.append(f"    the link join named {', '.join(map(str, record['link_geonameids']))}: the wkdt row wins")
        for n in names(item, dest):
            marks = "".join(m for m, f in (("P", "preferred"), ("S", "short"), ("C", "colloquial"), ("H", "historic"))
                            if n[f])
            span = f" {n['from']}-{n['to']}" if n["from"] or n["to"] else ""
            lines.append(f"    {n['lang'] or '?':8} {marks:4} {n['name']}{span}  geonames:{n['geonameid']}")
    if targets:
        lines.append(f"  names cited as {_cite_for(meta, 0, NAMES_FILE).replace('geonames:0', 'geonames:<id>')}")
    return "\n".join(lines)


def _print(text: str) -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    print(text)


def main(argv: list[str] | None = None) -> int:
    from . import wikidata

    ap = argparse.ArgumentParser(prog="python -m src.geonames", description=__doc__.split("\n\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--build", action="store_true", help="join our items and write the extract (offline)")
    mode.add_argument("--status", action="store_true", help="coverage counts of the extract")
    mode.add_argument("--show", metavar="CODE|QID", help="one card's or item's GeoNames record, cited")
    mode.add_argument("--compare", action="store_true",
                      help="names against regions.tsv, points against capitals.json; writes data/geonames/compare.json")
    ap.add_argument("--dest", type=datasets.resolve, default=DEST)
    wikidata.add_report_options(ap)
    args = ap.parse_args(argv)
    if args.build:
        try:
            meta = build(args.dest, wikidata_report=wikidata.report_dir(ap, args) / wikidata.REPORT_FILE)
        except inputs.ReportMissing as exc:
            return inputs.refused(exc)
        _print(json.dumps(meta["counts"], indent=1))
        return 0
    if args.show:
        _print(show(args.show, args.dest))
        return 0
    if args.status:
        _print(json.dumps(status(args.dest), ensure_ascii=False, indent=1))
        return 0
    result = compare(args.dest)
    summary = {field: {k: len(v) for k, v in sorted(by.items())} for field, by in result["names"].items()}
    for source, rows in result["points"].items():
        far = [r for r in rows if r["km"] > FAR_KM]
        summary[source] = {"compared": len(rows), f"over_{int(FAR_KM)}_km": len(far)}
    _print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
