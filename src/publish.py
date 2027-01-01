"""The website's data, written from a finished world deck: a release the site reads on demand.

    uv run python -m src.publish out/<deck folder>                     # into ../website/local-release
    uv run python -m src.publish out/<deck folder> --to <folder>

It writes a folder on this disk and uploads nothing. The layout:

    ==================================  ===============================================================================
    ``current.json``                    ``{"release": "<id>"}``, written last, so a reader never opens half a release
    ``releases/<id>/index.json``        one small row per region, currency and water: the side menu, search, lists
    ``releases/<id>/entities/<key>.json``  everything about one region, currency or water, its `#why` included
    ``releases/<id>/maps.json``         the maps to browse by: per country and level, per M49 region
    ``releases/<id>/entities/sources.json``  every site the pages link to, for the credits page: ``[site, uses, cites]``
    ``releases/<id>/thumbs/<key>.webp``  the first flag, else the first emblem, small, for lists
    ``releases/<id>/media.json``        a file's name in the deck -> ``media/<sha256>.<ext>``
    ``media/<sha256>.<ext>``            every file the deck ships, stored once under its hash
    ==================================  ===============================================================================

``<id>`` is the day the deck was built and a fingerprint of the release's contents, ``2026-12-28-3f9a1c2b`` (ruled
2026-12-29 by Jens Nordmark (@nordmarj)): two decks from one data commit are two releases, and equal contents have
equal fingerprints. The data commit stands in ``index.json``. **Everything is read from the deck's own ``manifest.json`` and
``.apkg`` and from the data repository at that commit**, never from ``build/`` or a working tree, so what changes
meanwhile cannot mix into a release. A deck built from anything but its pinned data commit is refused: its manifest
names no commit its values can be read at.

**A credit is never guessed or dropped.** A credit line this reader does not know, a picture or a recording without
one, a file the package does not hold: each stops the run before a page is written.

**The site draws a currency's sign and a map to browse by as part of its own page**, so a sign holds only the markup of a
drawing (`checked_sign`), no drawing holds anything that runs or is fetched (`checked_svg`), and a link leads to a web page
(`web_address`): anything else stops the run too.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterable
from urllib.parse import unquote, urlsplit

from PIL import Image

from . import attribution, citations, datasets, languagetags, notedata, physical, wikiquote

PACKAGE = "World_in_Flashcards.apkg"
LOCAL = datasets.REPO.parent / "website" / "local-release"

FLAGS = tuple(f"flag{n}" for n in range(1, 6))
EMBLEMS = ("emblem1", "emblem2")
LEVELS = {"country-or-territory": 0, "subdivision": 1, "second-level-subdivision": 2, "other-area": 3}
#: The groups a note's `source` may hold. One not named here would be a credit left out, so it stops the run.
GROUPS = {"Map", "Pictures", "Sign", "Audio", "Values"}

THUMB_BOX = (160, 64)
#: Which picture is made small, first to last. Kept with the last run's files: thumbnails of another rule are not reused.
THUMB_ORDER = (*FLAGS, *EMBLEMS)
#: Of the machine's threads, those that unpack the package: a deck build may be running beside this.
UNPACKERS = 3
#: 200 nautical miles, how far an exclusive economic zone reaches.
ZONE_KM = 370.4
#: The least a region may measure on a map, in the map's units squared, to tell the map's scale: the second is asked
#: only where no region reaches the first.
SCALE_AREAS = (20, 2)

REGION_COLUMNS = ("code", "key", "level", "name", "native", "capital", "capitalNative", "country", "parent", "continent",
                  "category", "flags", "emblems", "features", "formerCodes", "iso", "nativeLang", "capitalLang")
#: The fields of a region's ISO 3166 codes; its row's ``iso`` holds those that are not its own code, as text.
ISO_FIELDS = ("iso3166_1Alpha2", "iso3166_1Numeric", "iso3166_2")
CURRENCY_COLUMNS = ("key", "code", "name", "native", "symbol", "places", "subunits", "signs", "nativeLang")
#: The fields of a currency's signs; its row's ``signs`` holds them as text, a drawn one as the character its
#: title gives.
SIGN_FIELDS = ("symbol", *(f"subunit{n}Symbol" for n in range(1, 4)))

#: ``group`` is the heading a water is listed under, ``category`` the word of its own name: a sound is a bay.
WATER_COLUMNS = ("key", "name", "native", "group", "category", "countries", "partOf", "nativeLang")
#: What opens a credit line of the map a water's card is tapped on; the lines without it are its own map's.
TAP_CREDIT = "On the map to tap: "

#: The fields that hold a native name; a page's ``lang`` gives each one's language tags, one for each part between
#: " / ", empty where the language is not certain.
NATIVE_FIELDS = ("placeOri", "capitalOri", "currencyOri", *(f"subunit{n}Ori" for n in range(1, 4)))

_TAG = re.compile(r"<[^>]+>")
_GROUP = re.compile(r"<b>([^<]+)</b><br>")
_LINK = re.compile(rf'<a href="([^"]*)">(.*?)</a>|{attribution.URL.pattern}')
_IMG = re.compile(r'<img src="([^"]+)"')
_IMG_ANY = re.compile(r'<img [^>]*?src="([^"]+)"')
_LEVEL_WORDS = re.compile(r'<span class="lvl">.*?</span>')
_DATA_CODE = re.compile(r'data-code="([^"]+)"')
_OUTLINE = re.compile(r'<path class="rg" data-code="([^"]+)"[^>]*? d="([^"]*)"')
_STEP = re.compile(r"[a-zA-Z]|-?\d*\.?\d+")
#: The site's name may end with what part of the drawing the picture is, "(the emblem of the flag drawing)".
_FOTW_LINE = re.compile(r"^(\S+) \(image by (.*), (FOTW Flags Of The World website at \S+(?: \([^()]*\))?)\)"
                        r"(?: \[(.*)\])?$", re.S)
_FREE_LINE = re.compile(r"^(\S.*?)(?: \(credit: (.*)\))?(?: \[([^\[\]]*)\])?$", re.S)
_VOA_PAGE = re.compile(r"https://pronounce\.voanews\.com/modal\.phrasedetail\.php\?id=(\d+)$")
_SVG_SIZE = re.compile(r'<svg [^>]*?width="(\d+)" height="(\d+)"')
_ISO_4217 = re.compile(r"\(([A-Z]{3})\)$")
#: A feature's cite, with the source's name before it where the prose gives one: ``from Overture, overture:<id>``.
_OVERTURE_CITE = re.compile(rf"(?:([Oo]verture), )?{citations.OVERTURE.pattern}")
_DATA_CITE = re.compile(r"\bdata:[0-9a-f]{16}\b")
#: A Wikidata item's cite, and Natural Earth's, with the source's name before it where the prose gives one.
_WIKIDATA_CITE = re.compile(r"\bwikidata:(Q\d+)\b")
_NATURAL_EARTH_CITE = re.compile(r"(?:Natural Earth, )?\bnaturalearth:(?=\w)")
#: Another cell of `regions.tsv`, by the table's former name.
_TABLE_CITE = re.compile(r"\bnotes:(?=[A-Z0-9])")
#: What may follow a title said again in a bracket: a dictionary's name, then the bracket's end or more words.
_SAID = re.compile(r"(?: [-\u2014] (?:Wiktionary, the free dictionary|Wiktionnaire, le dictionnaire libre|WikiWoordenboek"
                   r"|Викисловарь|Βικιλεξικό|위키낱말사전))?(\)|, )")

_SIGN_TAG = re.compile(r'</?(?:svg|g|path|title)(?: (?:class|viewBox|fill|style|transform|d)="[^"<>&]*")*/?>')
# What a drawing on a web page could run or fetch: a script, a handler, a page within it, an address outside itself.
_ACTIVE = re.compile(rb"<(?:script|foreignobject|iframe|embed|object|handler)\b|<!entity|<\?xml-stylesheet|@import|javascript:"
                     rb"|[\s\"'/]on[a-z]+\s*=|[\s\"'/:]href\s*=\s*(?![\"'](?:#|data:image/(?:png|jpeg|webp);))"
                     rb"|[\s\"'/]src\s*=|url\(\s*(?![\"']?#|&quot;#)", re.I)


class PublishError(RuntimeError):
    """Something a release may not be written with."""


def web_address(url: str) -> str:
    """``url``, refused where it is not a web page's: the site makes a link of it."""
    if not re.match(r"https?://[^\s/]", url):
        raise PublishError(f"a link that is no web address: {url!r}")
    return url


def checked_sign(sign: str) -> str:
    """A currency's sign, refused where it holds other markup than a small drawing's."""
    if "<" in _SIGN_TAG.sub("", sign) or _ACTIVE.search(sign.encode()):
        raise PublishError(f"a currency sign with markup that is no drawing: {sign[:80]!r}")
    return sign


def checked_svg(name: str, svg: bytes) -> bytes:
    """A drawing, refused where it could run or fetch something."""
    if found := _ACTIVE.search(svg):
        raise PublishError(f"{name} holds more than a drawing: {svg[found.start():found.end() + 40]!r}")
    return svg


# ---------------------------------------------------------------------------- the data repository at one commit

def _git(repo: Path, *args: str) -> bytes:
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True)
    if done.returncode:
        raise PublishError(f"git {' '.join(args)} in {repo}: {done.stderr.decode('utf-8', 'replace').strip()}")
    return done.stdout


@dataclass
class Tables:
    """The data repository's tables as they stood at one commit."""

    repo: Path
    commit: str

    def rows(self, name: str) -> list[dict[str, str]]:
        text = _git(self.repo, "show", f"{self.commit}:{name}").decode("utf-8-sig")
        return list(csv.DictReader(io.StringIO(text), delimiter="\t"))

    def resolver(self) -> citations.Resolver:
        """What turns a cite into a link, from the mirrors' indexes."""
        with tempfile.TemporaryDirectory() as tmp:
            with tarfile.open(fileobj=io.BytesIO(_git(self.repo, "archive", self.commit, "mirrors"))) as tar:
                tar.extractall(tmp, filter="data")
            mirrors = Path(tmp) / "mirrors"
            return citations.Resolver.load(mirrors / "wikipedia", mirrors / "web",
                                           tuple(mirrors / c for c in citations.COMPILERS))


# ---------------------------------------------------------------------------- text as the page shows it

def _unmarked(value: str) -> str:
    return html.unescape(_TAG.sub("", value))


def plain(value: str | None) -> str:
    """A field's text without markup."""
    return _unmarked(value or "").strip()


def linked(text: str) -> list:
    """Text as tokens: a string, or ``[text, url]`` for a link."""
    out: list = []
    pos = 0
    for match in _LINK.finditer(text):
        out.append(_unmarked(text[pos:match.start()]))
        if match.group(1) is not None:
            out.append([plain(match.group(2)), web_address(html.unescape(match.group(1)))])
        else:
            url = html.unescape(match.group(0))
            out.append([url, url])
        pos = match.end()
    out.append(_unmarked(text[pos:]))
    return [token for token in out if token]


def _named(text: str) -> str:
    """Prose with the cites no page answers to named in words, an Overture feature's, the stored datasets' and Natural
    Earth's, and a Wikidata item's written as its page's address, which a link is made of. ``notes:AFG language`` names
    another cell of `regions.tsv`, by the table's former name."""
    text = _TABLE_CITE.sub("regions.tsv ", text)
    text = _OVERTURE_CITE.sub(lambda match: match.group(1) or "Overture", text)
    text = _NATURAL_EARTH_CITE.sub("Natural Earth, ", text)
    text = _WIKIDATA_CITE.sub(r"https://www.wikidata.org/wiki/\1", text)
    return _DATA_CITE.sub("the stored datasets", text)


def _title(text: str) -> str:
    """The title in a wiki link's text: ``Aruba (en.wikipedia)`` -> ``Aruba``; empty for another link."""
    title, _, site = text.rpartition(" (")
    return title if site.endswith((".wikipedia)", ".wiktionary)")) else ""


def each_once(tokens: list) -> list:
    """Tokens without a link that repeats the one before it, nor a bracket that repeats its title. The tables write a
    cite and then its address or its title: ``web:<sha16> https://a.example/x``, ``wiki:en:3@9 (Belgium, stored ...)``."""
    out: list = []
    for token in tokens:
        between = out[-1] if len(out) > 1 and out[-1] in (" ", ", ", " (") else None
        if isinstance(token, list) and between and isinstance(out[-2], list) \
                and citations.address(token[1]) == citations.address(out[-2][1]):
            if between != " (":
                out.pop()
            continue
        if isinstance(token, str) and out:
            if isinstance(out[-1], str):    # a bracket whose first link repeated the one before it
                out.pop()
                token = token[1:] if token.startswith(")") else " (" + token.removeprefix(", ")
            if isinstance(out[-1], list):
                said = f" ({_title(out[-1][0])}"
                if token.startswith(said) and (end := _SAID.match(token, len(said))):
                    token = ("" if end.group(1) == ")" else " (") + token[end.end():]
        if token:
            out.append(token)
    return out


def why_tokens(text: str, resolver: citations.Resolver) -> list:
    """`#why` prose as tokens: a string, ``{"q": quotation}``, or ``[text, url]`` for a cite, each source named once. A
    cite of an unknown kind stays as it is written. The tables quote a page's exact words, markup and all; the site shows them
    as a reader of the page sees them (ruled 2027-01-01 by Jens Nordmark (@nordmarj))."""
    out: list = []
    for i, piece in enumerate(text.split("`")):
        if i % 2:
            out.append({"q": wikiquote.plain(piece)})
            continue
        piece = _named(piece)
        pos = 0
        for match in citations.CITE.finditer(piece):
            if match.group(0).startswith(citations.PRIVATE):
                raise PublishError(f"a private link in #why: {match.group(0)}")
            links = resolver.links(match.group(0))
            if not links:
                continue
            out += [piece[pos:match.start()], list(links[0])]
            pos = match.end()
        out.append(piece[pos:])
    out = each_once([token for token in out if token])
    # The tables open the reason for a value left blank with the blank's own sign, "`-`, it lies between ...".
    if len(out) > 1 and out[0] == {"q": "-"} and isinstance(out[1], str) and out[1].startswith(", "):
        out[:2] = [out[1][2:3].upper() + out[1][3:]]
    return out


def reasons(cell: str, resolver: citations.Resolver) -> dict[str, list]:
    return {field: why_tokens(text, resolver) for field, text in attribution.parse(cell).items()}


# ---------------------------------------------------------------------------- credits

def source_groups(source: str) -> dict[str, list[str]]:
    """``heading -> lines`` of a note's `source`."""
    parts = _GROUP.split(source)
    if new := set(parts[1::2]) - GROUPS:
        raise PublishError(f"source groups not known here: {sorted(new)}")
    return {head: [line for line in body.split("<br>") if line] for head, body in zip(parts[1::2], parts[2::2])}


def picture_credit(line: str) -> dict:
    """One `Pictures` line as its parts. The site shows the unmasked picture, so a mask is no change to name here."""
    text = html.unescape(line)
    if match := _FOTW_LINE.match(text):
        url, author, site, tail = match.groups()
        credit = {"url": url, "author": author, "site": site, "licence": "FOTW terms: non-commercial use, credited"}
    elif match := _FREE_LINE.match(text):
        url, author, tail = match.groups()
        credit = {"url": url, "author": author or "", "licence": (tail or "").split("; changes:")[0]}
    else:
        raise PublishError(f"a picture credit this reader does not know: {text!r}")
    credit["url"] = web_address(credit["url"].replace(" ", "%20"))
    changes = (tail or "").partition("changes:")[2]
    if kept := [c.strip() for c in changes.split(",") if c.strip() and "masked" not in c]:
        credit["changes"] = ", ".join(kept)
    return credit


_ARCHIVED = re.compile(r"/web/\d+[a-z_]*/(?=https?:/)")
# What stands between a country's own ending and a site's name (`gov.uk`, `co.za`), and the hosts whose subdomains are
# different people's sites.
_SHARED = re.compile(r"(?:ac|co|com|edu|go|gob|gok|gouv|gov|govmu|govt|gr|gub|gv|idv|info|jus|leg|lg|mil|ne|net|nic|nom|or|org|"
                     r"parliament|sch)\.[a-z]{2}|[a-z]{2}\.(?:ca|it|ua|us)")
_HOSTED = ("blogspot.com", "wordpress.com", "neocities.org", "github.io", "amazonaws.com", "tripod.com", "weebly.com", "wixsite.com")


def site(url: str) -> str:
    """The site a link leads to, as the credits page names it: a DOI and a repository in full, an archived page by its own
    site, any other without its subdomain, so that every language of Wikipedia is one site."""
    if archived := _ARCHIVED.search(url):
        url = re.sub(r"^(https?):/+", r"\1://", url[archived.end():])
    parts = urlsplit(unquote(url))
    host = re.sub(r"^www\d?\.(?=.*\.)", "", (parts.hostname or "").lower())
    path = [part for part in parts.path.split("/") if part]
    if host == "doi.org":
        return "/".join([host, *path])
    if host in ("github.com", "raw.githubusercontent.com") and len(path) > 1:
        return "/".join(["github.com", *path[:2]])
    if host.endswith(_HOSTED) or host.replace(".", "").isdigit():
        return host
    if host.endswith(".service.gov.uk"):                # the British government's own site serves its files from there
        return "gov.uk"
    labels = host.split(".")
    return re.sub(r"^www\.(?=.*\.)", "", ".".join(labels[-3 if _SHARED.fullmatch(".".join(labels[-2:])) else -2:]))


def sources_of(pages: dict[str, dict]) -> list[list]:
    """``[site, uses, cites]`` of every site the pages link to, by name. ``uses`` counts the pages with a value, a map, a
    picture or a recording credited to it, ``cites`` those that name it in a reason only."""
    uses: dict[str, int] = {}
    cites: dict[str, int] = {}
    for page in pages.values():
        reasons_only = {key: page[key] for key in ("why", "noImage") if key in page}
        texts = ({key: value for key, value in page.items() if key not in reasons_only}, reasons_only)
        used, cited = ({site(url) for text in _strings(part) for url in attribution.sources(html.unescape(text))} for part in texts)
        for name in used:
            uses[name] = uses.get(name, 0) + 1
        for name in cited - used:
            cites[name] = cites.get(name, 0) + 1
    return [[name, uses.get(name, 0), cites.get(name, 0)] for name in sorted(uses.keys() | cites.keys()) if name]


def _strings(value) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, dict)):
        for part in value.values() if isinstance(value, dict) else value:
            yield from _strings(part)


def audio_of(note: dict, media: dict[str, str], lines: list[str]) -> dict[str, list]:
    """``field -> [{file, spelling, credit}]``, each recording found in the credits by its file name at the source."""
    by_file = {}
    for line in lines:
        url, _, rest = html.unescape(line).partition(" (audio: ")
        name = unquote(url).split("/File:")[-1].replace("_", " ")
        by_file[name] = {"url": web_address(url), "text": rest.removesuffix(")")}
        if voa := _VOA_PAGE.match(url):   # Voice of America: the credit names the page, the note the sound on it
            by_file[f"https://pronounce.voanews.com/sounds/{voa.group(1)}.mp3"] = by_file[name]
    out: dict[str, list] = {}
    for recording in note.get("audio", []):
        name = recording["commons_file"]
        credit = by_file.get(name) or by_file.get(name.replace("_", " "))
        if credit is None:
            raise PublishError(f"{note.get('code') or note['key']}: no credit for {name}")
        out.setdefault(recording["field"], []).append(
            {"file": media[recording["basename"]], "spelling": recording["spelling"], "credit": credit})
    return out


def _credit_line(slot: str, row: dict[str, str], lines: list[str]) -> str | None:
    """The `Pictures` line crediting the picture ``row`` of `pictures.tsv` puts in ``slot``, or None where the lines do
    not settle one author and licence. Two pictures may come from one file: they are told apart by the credit, then by
    the keyline, which only a flag gets."""
    def by_author(credit: dict) -> bool:
        return row["credit"] in (credit["author"], f"{credit['author']}, {credit.get('site')}")

    def by_keyline(credit: dict) -> bool:
        return ("keyline" in credit.get("changes", "")) == slot.startswith("flag")

    source = row["source"].split(" ")[0]
    hits = [line for line in lines if html.unescape(line).split(" ")[0] == source]
    for same in (by_author, by_keyline):
        if len(hits) > 1:
            hits = [line for line in hits if same(picture_credit(line))] or hits
    said = {(credit["author"], credit["licence"]) for credit in map(picture_credit, hits)}
    return hits[0] if len(said) == 1 else None


# ---------------------------------------------------------------------------- the package's files

def picture_file(fields: dict[str, str], slot: str) -> str:
    """The file of a flag or emblem as the site shows it: the unmasked twin where the picture is masked."""
    return _IMG.findall(fields.get(slot + "Full") or fields[slot])[0]


def thumb_files(notes: list[dict]) -> dict[str, str]:
    """``file -> key`` of the pictures made small: each place's first flag, or its first emblem where it has no flag."""
    out = {}
    for note in notes:
        slot = next((slot for slot in THUMB_ORDER if note["fields"].get(slot)), None)
        if slot:
            out[picture_file(note["fields"], slot)] = note["key"]
    return out


def unpack(apkg: Path, notes: list[dict], out: Path) -> tuple[dict[str, str], dict[str, list[int]]]:
    """The package's files, each stored once under its hash, and a small copy of each place's first picture:
    ``(name -> path, name -> [width, height])``. The small copies are in ``thumbs/``, for the release to take.

    What the last run made of the same package is kept in ``unpacked.json``, since this is the slow part."""
    stamp = {"size": apkg.stat().st_size, "mtime": apkg.stat().st_mtime_ns, "thumb": [THUMB_BOX[1], *THUMB_ORDER],
             "drawings": _ACTIVE.pattern.decode()}
    cache = out / "unpacked.json"
    if cache.exists():
        kept = json.loads(cache.read_text(encoding="utf-8"))
        if kept["stamp"] == stamp and set(thumb_files(notes).values()) <= {p.stem for p in (out / "thumbs").iterdir()}:
            return kept["media"], kept["sizes"]
    small_of = thumb_files(notes)
    shutil.rmtree(out / "thumbs")
    (out / "thumbs").mkdir()
    with zipfile.ZipFile(apkg) as pack:
        members = list(json.loads(pack.read("media")).items())

    def store(part: list[tuple[str, str]]) -> list[tuple[str, str, list[int] | None]]:
        done = []
        with zipfile.ZipFile(apkg) as pack:
            for member, name in part:
                blob = pack.read(member)
                if name.endswith(".svg"):
                    checked_svg(name, blob)
                path = f"media/{hashlib.sha256(blob).hexdigest()}{Path(name).suffix}"
                if not (out / path).exists():
                    (out / path).write_bytes(blob)
                size = None
                if name.endswith(".png"):
                    with Image.open(io.BytesIO(blob)) as picture:
                        size = list(picture.size)
                        if name in small_of:
                            small = picture.convert("RGBA")
                            small.thumbnail(THUMB_BOX, Image.LANCZOS)
                            small.save(out / "thumbs" / f"{small_of[name]}.webp", quality=82)
                done.append((name, path, size))
        return done

    with ThreadPoolExecutor(UNPACKERS) as pool:
        stored = [row for part in pool.map(store, (members[i::12] for i in range(12))) for row in part]
    media = {name: path for name, path, _size in sorted(stored)}
    sizes = {name: size for name, _path, size in stored if size}
    write(cache, {"stamp": stamp, "media": media, "sizes": sizes})
    return media, sizes


# ---------------------------------------------------------------------------- the maps to browse by

def drawn_area(path: str) -> float:
    """The area an SVG path of straight lines encloses, in its own units."""
    steps, i, command, total = _STEP.findall(path), 0, "", 0.0
    x = y = start_x = start_y = 0.0
    while i < len(steps):
        if steps[i].isalpha():
            command, i = steps[i], i + 1
        if command in "zZ":
            total += x * start_y - start_x * y
            x, y = start_x, start_y
            continue
        if command not in "mlhvMLHV":
            raise PublishError(f"a map outline holds the path command {command}")
        was_x, was_y = x, y
        for axis in ("x" if command in "hH" else "y" if command in "vV" else "xy"):
            value, i = float(steps[i]), i + 1
            if axis == "x":
                x = value + (x if command.islower() else 0)
            else:
                y = value + (y if command.islower() else 0)
        if command in "mM":
            start_x, start_y, command = x, y, "l" if command == "m" else "L"
        else:
            total += was_x * y - x * was_y
    return abs(total) / 2


def zone_reach(svg: str, km2: dict[str, float]) -> float | None:
    """200 nautical miles in a map's units, so that a page can tell how far a coast's sea may reach.

    The maps are equal-area, so a region's true area over its drawn one gives the scale. A region the frame cuts looks
    too small, so the lower quarter of the scales is the map's. None where no region is large enough to measure."""
    drawn: dict[str, float] = {}
    for code, path in _OUTLINE.findall(svg):
        drawn[code] = drawn.get(code, 0) + drawn_area(path) / 100  # an outline is drawn in tenths of a unit
    for least in SCALE_AREAS:
        scales = sorted((km2[code] / area) ** 0.5 for code, area in drawn.items() if area > least and km2.get(code))
        if scales:
            return round(ZONE_KM / scales[(len(scales) - 1) // 4], 1)
    return None


def zone_reaches(svg: str, km2: dict[str, float]) -> list[float | None]:
    """:func:`zone_reach` of a map file's map, then of each of its insets, which are drawn at scales of their own.

    The outlines that only take a click (``wifq``) come last in the file and in whole units, so they are left out."""
    drawn = svg.partition('<g class="wifq"')[0]
    return [zone_reach(sheet, km2) for sheet in drawn.split('<g class="wifinset"')]


def live_maps(notes: list[dict], groups: dict[str, str], media: dict[str, str], out: Path) -> dict[str, dict]:
    """``group -> maps`` on which every member can be pointed at; ``groups`` gives each code its ``<place>:<level>``.

    A question map draws each region as an outline tagged with its code. A country's subdivisions share one map per
    level; where that map carries no tags (the smallest island states) the zoomed tiles do. The map tagging the most
    members comes first, then any other that adds one; ``missing`` is what none of them tags."""
    members: dict[str, set[str]] = {}
    for code, group in groups.items():
        members.setdefault(group, set()).add(code)
    asked: dict[str, dict[str, int]] = {}
    lines: dict[str, list[str]] = {}
    for note in notes:
        group = groups[note["code"]]
        files, credits = asked.setdefault(group, {}), lines.setdefault(group, [])
        for name in _IMG_ANY.findall(note["fields"].get("questionMap", "")):
            files[name] = files.get(name, 0) + 1
        credits += [line for line in source_groups(note["fields"]["source"]).get("Map", []) if line not in credits]
    svgs = {name: (out / media[name]).read_text(encoding="utf-8") for name in sorted({n for f in asked.values() for n in f})}
    tagged = {name: set(_DATA_CODE.findall(svg)) for name, svg in svgs.items()}
    km2 = {note["code"]: float(note["fields"]["area"]) for note in notes if note["fields"].get("area")}
    result = {}
    for group, files in sorted(asked.items()):
        left, chosen = set(members[group]), []
        while left:
            best = max(sorted(files), key=lambda n: (len(tagged[n] & left), files[n], -len(n)), default=None)
            if best is None or not tagged[best] & left:
                break
            chosen.append(best)
            left -= tagged[best]
        if chosen:
            result[group] = {"files": [media[name] for name in chosen],
                             "reach": [zone_reaches(svgs[name], km2) for name in chosen],
                             "sources": [linked(line) for line in lines[group]],
                             "missing": sorted(left)}
    return result


# ---------------------------------------------------------------------------- one release

def tag_values(tags: Iterable[str], facet: str) -> list[str]:
    head = f"WiF::{facet}::"
    return [tag[len(head):] for tag in tags if tag.startswith(head)]


def area_names(m49: list[dict[str, str]]) -> dict[str, str]:
    """``slug -> name`` of the M49 regions, the slug as the deck's tags write it."""
    names = {value for row in m49 for column, value in row.items() if value and "Name" in column}
    return {re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"): name for name in names}


class Release:
    """One deck's release: the tables at the deck's data commit, the deck's notes, and its files by hash."""

    def __init__(self, manifest: dict, tables: Tables, media: dict[str, str], sizes: dict[str, list[int]], out: Path):
        self.out = out
        self.notes, self.currencies = manifest["notes"], manifest["currencies"]["notes"]
        self.fotw_terms = manifest["copyright"]["fotw"]
        self.commit, self.media, self.sizes = tables.commit, media, sizes
        self.codes = {note["code"] for note in self.notes}
        self.resolver = tables.resolver()
        self.why = {row["code"]: row["#why"] for row in tables.rows("regions.tsv")}
        self.currency_why = {row["key"]: row["#why"] for row in tables.rows("currencies.tsv")}
        self.parents = {row["code"]: row["parent"] for row in tables.rows("second_level_units.tsv")}
        self.areas = area_names(tables.rows("m49.tsv"))
        self.no_image: dict[str, dict[str, list]] = {}
        for row in tables.rows("no_image.tsv"):
            self.no_image.setdefault(row["code"], {})[row["role"]] = why_tokens(f"{row['reason']}. {row['source']}",
                                                                                self.resolver)
        self.pictures: dict[tuple[str, str], list[dict]] = {}     # (code, "f" or "e") -> its rows, in slot order
        for row in sorted(tables.rows("pictures.tsv"), key=lambda r: int(Path(r["file"]).stem.rpartition("-")[2][1:])):
            code, _, slot = Path(row["file"]).stem.rpartition("-")
            self.pictures.setdefault((code, slot[0]), []).append(row)
        self.currency_by_code = {n["fields"].get("code"): n["key"] for n in self.currencies}
        self.currency_by_name = {n["fields"]["currencyEng"]: n["key"] for n in self.currencies}
        self.waters = manifest.get("features", {}).get("notes", [])
        if self.waters:      # largest first, as the deck asks for them
            rows = physical.study_order(tables.rows("physical_features.tsv"))
            self.water_rows = {row["key"]: row for row in rows}
            self.water_by_code = {physical.code_of(row): row for row in rows}
            if unknown := {note["key"] for note in self.waters} ^ set(self.water_rows):
                raise PublishError(f"waters in the deck or in physical_features.tsv alone: {sorted(unknown)}")
            by_key = {note["key"]: note for note in self.waters}
            self.waters = [by_key[key] for key in self.water_rows]
        self.problems: list[str] = []

    def _note(self, note: dict) -> dict:
        return {name: note[name] for name in ("guid", "tags", "media", "fields")}

    @staticmethod
    def _lang(note: dict, territory: str) -> dict[str, list[str]]:
        """The language tags of a note's native names (:data:`NATIVE_FIELDS`)."""
        fields = note["fields"]
        cities = len(fields.get("capitalEng", "").split(languagetags.SEPARATOR))
        try:
            return {name: languagetags.tags(plain(fields[name]), fields.get("language", ""), territory,
                                            cities if name == "capitalOri" else 1)
                    for name in NATIVE_FIELDS if fields.get(name)}
        except KeyError as error:
            raise PublishError(f"{note['key']}: {error.args[0]}") from None

    def _pictures(self, note: dict, lines: list[str]) -> list[dict]:
        fields, code, out = note["fields"], note["code"], []
        for kind, slots in (("f", FLAGS), ("e", EMBLEMS)):
            shown, rows = [slot for slot in slots if fields.get(slot)], self.pictures.get((code, kind), [])
            if len(shown) != len(rows):
                self.problems.append(f"{code}: {len(shown)} {kind} pictures, {len(rows)} rows in pictures.tsv")
            for slot, row in zip(shown, rows):
                line = _credit_line(slot, row, lines)
                if line is None:
                    self.problems.append(f"{code} {slot}: no one credit for {row['source']} ({row['credit']}) in {lines}")
                    continue
                name = picture_file(fields, slot)
                width, height = self.sizes[name]
                caption = _LEVEL_WORDS.sub("", fields.get(f"desc{slot[0].upper()}{slot[1:]}", ""))
                out.append({"slot": slot, "file": self.media[name], "width": width, "height": height,
                            "caption": plain(caption), "meaning": plain(fields.get(f"{slot[:-1]}Meaning{slot[-1]}")),
                            "credit": picture_credit(line)})
        return out

    def _currencies(self, note: dict) -> list[dict]:
        out = []
        for text in filter(None, note["fields"].get("currency", "").split(" / ")):
            iso = _ISO_4217.search(text)
            key = self.currency_by_code.get(iso.group(1)) if iso else self.currency_by_name.get(text)
            if key is None:
                raise PublishError(f"{note['code']}: no currency note for {text!r}")
            out.append({"text": text, "key": key})
        return out

    def region(self, note: dict) -> dict:
        """A region's page."""
        fields, code = note["fields"], note["code"]
        level = LEVELS[tag_values(note["tags"], "level")[0]]
        country = code if note["level"] == 0 else notedata.country_of(code)
        if country not in self.codes:
            raise PublishError(f"{code}: no country card {country}")
        parent = self.parents.get(code)
        if (level == 2) != bool(parent) or (parent and parent not in self.codes):
            raise PublishError(f"{code}: level {level} with parent {parent}")
        groups = source_groups(fields["source"])
        return {
            "key": note["key"], "type": "region", "code": code, "level": level,
            "formerCodes": note.get("former_codes", []), "country": country, "parent": parent,
            "note": self._note(note), "lang": self._lang(note, country),
            "map": {
                "layers": [self.media[name] for name in _IMG.findall(fields["map"])],
                "width": note["frame"]["width"], "height": note["frame"]["height"],
                "dots": [{name: dot[name] for name in ("city", "x", "y")}
                         for dot in note.get("capital_dots", []) if dot.get("x") is not None],
                "credit": linked(fields.get("mapCredit", "")),
                "sources": [linked(line) for line in groups.get("Map", [])],
            },
            "pictures": self._pictures(note, groups.get("Pictures", [])),
            "noImage": {role: text for role, text in self.no_image.get(code, {}).items() if not fields.get(role + "1")},
            "audio": audio_of(note, self.media, groups.get("Audio", [])),
            "currencies": self._currencies(note),
            "sources": [linked(line) for line in groups.get("Values", [])],
            "why": reasons(self.why[code], self.resolver) if code in self.why else {},
        }

    def region_row(self, note: dict, page: dict) -> list:
        """A region's row of the index (:data:`REGION_COLUMNS`)."""
        fields, tags = note["fields"], note["tags"]
        return [
            page["code"], page["key"], page["level"], plain(fields["placeEng"]), plain(fields.get("placeOri")),
            plain(fields.get("capitalEng")), plain(fields.get("capitalOri")), page["country"], page["parent"] or "",
            (tag_values(tags, "continent") or [""])[0], fields["category"],
            sum(1 for slot in FLAGS if fields.get(slot)), sum(1 for slot in EMBLEMS if fields.get(slot)),
            [feature for feature in tag_values(tags, "feature") if feature != "eponymous"], page["formerCodes"],
            [iso for name in ISO_FIELDS if (iso := fields.get(name)) and iso != page["code"]],
            page["lang"].get("placeOri", []), page["lang"].get("capitalOri", []),
        ]

    def currency(self, note: dict) -> dict:
        """A currency's page."""
        fields = note["fields"]
        groups = source_groups(fields["source"])
        checked_sign(fields.get("symbol", ""))
        if "<svg" in fields.get("symbol", "") and not groups.get("Sign"):
            raise PublishError(f"{note['key']}: a drawn sign without a credit")
        if unknown := [place for place in note["places"] if place not in self.codes]:
            raise PublishError(f"{note['key']}: unknown places {unknown}")
        return {
            "key": note["key"], "type": "currency", "code": fields.get("code", ""), "places": note["places"],
            "note": self._note(note), "lang": self._lang(note, note["places"][0] if note["places"] else ""),
            "audio": audio_of(note, self.media, groups.get("Audio", [])),
            "signCredit": [linked(line) for line in groups.get("Sign", [])],
            "sources": [linked(line) for head in ("Pictures", "Values") for line in groups.get(head, [])],
            "why": reasons(self.currency_why[note["key"]], self.resolver),
        }

    def currency_row(self, note: dict, page: dict) -> list:
        """A currency's row of the index (:data:`CURRENCY_COLUMNS`)."""
        fields = note["fields"]
        return [note["key"], fields.get("code", ""), fields["currencyEng"], plain(fields.get("currencyOri")),
                fields.get("symbol", ""), note["places"],
                [plain(fields[f"subunit{n}"]) for n in (1, 2, 3) if fields.get(f"subunit{n}")],
                list(dict.fromkeys(sign for name in SIGN_FIELDS if (sign := plain(fields.get(name))))),
                page["lang"].get("currencyOri", [])]

    def water(self, note: dict) -> dict:
        """A water's page."""
        fields, key = note["fields"], note["key"]
        row = self.water_rows[key]
        groups = source_groups(fields["source"])
        if unshown := set(groups) - {"Map", "Values"}:
            raise PublishError(f"{key}: a water's page has no place for the credits of {sorted(unshown)}")
        countries = physical.split(row["countries"])
        if unknown := [code for code in countries if code not in self.codes]:
            raise PublishError(f"{key}: unknown places {unknown}")
        own, tapped = (self.media[_IMG.findall(fields[name])[0]] for name in ("map", "questionMap"))
        width, height = map(int, _SVG_SIZE.match((self.out / own).read_text(encoding="utf-8")).groups())
        mine = [line for line in groups["Map"] if not line.startswith(TAP_CREDIT)]
        drains = self.water_by_code.get(row["flowsIntoCode"])
        return {
            "key": key, "type": "water", "code": fields["featureCode"], "countries": countries,
            "partOf": [self.water_by_code[code]["key"] for code in physical.chain(row, self.water_by_code)],
            "flowsInto": drains and drains["key"],
            "note": self._note(note), "lang": self._lang(note, countries[0] if countries else ""),
            "map": {
                "layers": [own], "width": width, "height": height, "dots": [],
                # The card prints one credit under both of its maps; here the own map stands alone.
                "credit": linked(fields.get("mapCredit", "")) if any("OpenStreetMap" in line for line in mine) else [],
                "sources": [linked(line) for line in mine],
            },
            "tapMap": {"file": tapped, "sources": [linked(line.removeprefix(TAP_CREDIT)) for line in groups["Map"]]},
            "sources": [linked(line) for line in groups.get("Values", [])],
            "why": reasons(row["#why"], self.resolver),
        }

    def water_row(self, note: dict, page: dict) -> list:
        """A water's row of the index (:data:`WATER_COLUMNS`)."""
        fields = note["fields"]
        kind, _, group = tag_values(note["tags"], "physical-type")[0].partition("::")
        if kind != "water":
            raise PublishError(f"{note['key']}: a physical feature that is no water: {kind}")
        qualifier = f" ({plain(fields['qualifier'])})" if fields.get("qualifier") else ""
        return [note["key"], plain(fields["placeEng"]) + qualifier, plain(fields.get("placeOri")), group,
                fields["category"], page["countries"], page["partOf"], page["lang"].get("placeOri", [])]

    def index(self, regions: list[list], currencies: list[list], waters: list[list]) -> dict:
        slugs = sorted({part for row in regions for part in row[REGION_COLUMNS.index("continent")].split("::") if part})
        return {
            "data": self.commit,
            "labels": {slug: self.areas.get(slug) or slug.replace("-", " ").title() for slug in slugs},
            "regionColumns": REGION_COLUMNS, "regions": regions,
            "currencyColumns": CURRENCY_COLUMNS, "currencies": currencies,
            **({"waterColumns": WATER_COLUMNS, "waters": waters} if waters else {}),
            "terms": {"fotw": self.fotw_terms},
        }


def packed(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


def write(path: Path, value) -> None:
    path.write_bytes(packed(value))


def pinned_commit(manifest: dict) -> str:
    """The data commit a deck was built from, refused where the build says it was not that commit it read."""
    data = manifest["data"]
    if problem := data.get("state"):
        raise PublishError(f"the deck was not built from its pinned data commit: {problem}")
    return data["commit"]


def fingerprint(files: dict[str, bytes]) -> str:
    """Eight digits for a release's files, by name and content. `media.json` names every other file by its hash."""
    lines = (f"{hashlib.sha256(blob).hexdigest()} {name}\n" for name, blob in sorted(files.items()))
    return hashlib.sha256("".join(lines).encode()).hexdigest()[:8]


def publish(deck: Path, out: Path, repo: Path) -> str:
    """Write ``deck``'s release into ``out``; returns what it wrote, in a line."""
    manifest = json.loads((deck / "manifest.json").read_text(encoding="utf-8"))
    if not manifest.get("currencies"):
        raise PublishError(f"{deck} holds no currencies: a release is made from a world deck")
    tables = Tables(repo, pinned_commit(manifest))
    for needed in (out / "thumbs", out / "media", out / "releases"):
        needed.mkdir(parents=True, exist_ok=True)

    media, sizes = unpack(deck / PACKAGE, manifest["notes"], out)
    release = Release(manifest, tables, media, sizes, out)
    absent = [name for note in release.notes + release.currencies + release.waters for name in note["media"] if name not in media]
    if absent:
        raise PublishError(f"{len(absent)} files a note names are not in the package: {absent[:5]}")

    # Every page is worked out before one is written: what stops the run leaves the release it would replace whole.
    pages, regions, groups = {}, [], {}
    for note in release.notes:
        page = pages[note["key"]] = release.region(note)
        row = release.region_row(note, page)
        regions.append(row)
        place = page["country"] if page["level"] else row[REGION_COLUMNS.index("continent")]
        groups[page["code"]] = f"{place}:{page['level']}"
    if release.problems:
        raise PublishError(f"{len(release.problems)} problems:\n" + "\n".join(release.problems[:40]))
    for note in release.currencies:
        pages[note["key"]] = release.currency(note)
    for note in release.waters:
        pages[note["key"]] = release.water(note)
    maps = live_maps(release.notes, groups, media, out)
    index = release.index(regions, [release.currency_row(note, pages[note["key"]]) for note in release.currencies],
                          [release.water_row(note, pages[note["key"]]) for note in release.waters])

    files = {f"entities/{key}.json": packed(page) for key, page in pages.items()}
    files |= {"maps.json": packed(maps), "index.json": packed(index), "media.json": packed(media),
              "entities/sources.json": packed(sources_of(pages))}
    files |= {f"thumbs/{key}.webp": (out / "thumbs" / f"{key}.webp").read_bytes() for key in thumb_files(release.notes).values()}
    name = f"{date.fromtimestamp((deck / PACKAGE).stat().st_mtime).isoformat()}-{fingerprint(files)}"
    folder = out / "releases" / name
    if not folder.exists():                             # written aside and renamed, so a folder there is a whole one
        aside = out / "releases" / f".{name}"
        shutil.rmtree(aside, ignore_errors=True)
        for part in ("entities", "thumbs"):
            (aside / part).mkdir(parents=True)
        for path, blob in files.items():
            (aside / path).write_bytes(blob)
        aside.rename(folder)
    write(out / "current.json", {"release": name})
    unlinked = f"; cites without a link: {release.resolver.unresolved}" if release.resolver.unresolved else ""
    waters = f"{len(release.waters)} waters, " if release.waters else ""
    return (f"release {name} in {out}: {len(regions)} regions, {len(release.currencies)} currencies, {waters}"
            f"{len(media)} files{unlinked}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="publish", description=__doc__.split("\n\n")[0])
    ap.add_argument("deck", type=Path, help="the folder of a finished world deck: its manifest.json and .apkg")
    ap.add_argument("--to", type=Path, default=LOCAL, help="the release folder (default: ../website/local-release)")
    args = ap.parse_args(argv)
    try:
        print(publish(args.deck, args.to, datasets.tables_root()))
    except PublishError as error:
        print(f"publish: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
