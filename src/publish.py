"""The website's data, written from a finished world deck: a release the site reads on demand.

    uv run python -m src.publish out/<deck folder>                     # into ../website/local-release
    uv run python -m src.publish out/<deck folder> --to <folder>

It writes a folder on this disk and uploads nothing. The layout:

    ==================================  ===============================================================================
    ``current.json``                    ``{"release": "<id>"}``, written last, so a reader never opens half a release
    ``releases/<id>/index.json``        one small row per region and currency: the side menu, the search, the lists
    ``releases/<id>/entities/<key>.json``  everything about one region or currency, its `#why` included
    ``releases/<id>/maps.json``         the maps to browse by: per country and level, per M49 region
    ``releases/<id>/thumbs/<key>.webp``  the first flag, small, for lists
    ``releases/<id>/media.json``        a file's name in the deck -> ``media/<sha256>.<ext>``
    ``media/<sha256>.<ext>``            every file the deck ships, stored once under its hash
    ==================================  ===============================================================================

``<id>`` is the data commit the deck was built from. **Everything is read from the deck's own ``manifest.json`` and
``.apkg`` and from the data repository at that commit**, never from ``build/`` or a working tree, so what changes
meanwhile cannot mix into a release. A deck built from anything but its pinned data commit is refused: its manifest
names no commit its values can be read at.

**A credit is never guessed or dropped.** A credit line this reader does not know, a picture or a recording without
one, a file the package does not hold: each stops the run before a page is written.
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
from pathlib import Path
from typing import Iterable
from urllib.parse import unquote

from PIL import Image

from . import attribution, citations, datasets, notedata

PACKAGE = "World_in_Flashcards.apkg"
LOCAL = datasets.REPO.parent / "website" / "local-release"

FLAGS = tuple(f"flag{n}" for n in range(1, 6))
EMBLEMS = ("emblem1", "emblem2")
LEVELS = {"country-or-territory": 0, "subdivision": 1, "second-level-subdivision": 2, "other-area": 3}
#: The groups a note's `source` may hold. One not named here would be a credit left out, so it stops the run.
GROUPS = {"Map", "Pictures", "Sign", "Audio", "Values"}

THUMB_BOX = (160, 64)
#: Of the machine's threads, those that unpack the package: a deck build may be running beside this.
UNPACKERS = 3
#: 200 nautical miles, how far an exclusive economic zone reaches.
ZONE_KM = 370.4
#: The least a region may measure on a map, in the map's units squared, to tell the map's scale: the second is asked
#: only where no region reaches the first.
SCALE_AREAS = (20, 2)

REGION_COLUMNS = ("code", "key", "level", "name", "native", "capital", "capitalNative", "country", "parent", "continent",
                  "category", "flags", "emblems", "features", "formerCodes")
CURRENCY_COLUMNS = ("key", "code", "name", "native", "symbol", "places", "subunits")

_TAG = re.compile(r"<[^>]+>")
_GROUP = re.compile(r"<b>([^<]+)</b><br>")
_LINK = re.compile(rf'<a href="([^"]*)">(.*?)</a>|{attribution.URL.pattern}')
_IMG = re.compile(r'<img src="([^"]+)"')
_IMG_ANY = re.compile(r'<img [^>]*?src="([^"]+)"')
_LEVEL_WORDS = re.compile(r'<span class="lvl">.*?</span>')
_DATA_CODE = re.compile(r'data-code="([^"]+)"')
_OUTLINE = re.compile(r'<path class="rg" data-code="([^"]+)"[^>]*? d="([^"]*)"')
_STEP = re.compile(r"[a-zA-Z]|-?\d*\.?\d+")
_FOTW_LINE = re.compile(r"^(\S+) \(image by (.*), (FOTW Flags Of The World website at \S+)\)(?: \[(.*)\])?$", re.S)
_FREE_LINE = re.compile(r"^(\S.*?)(?: \(credit: (.*)\))?(?: \[([^\[\]]*)\])?$", re.S)
_VOA_PAGE = re.compile(r"https://pronounce\.voanews\.com/modal\.phrasedetail\.php\?id=(\d+)$")
_ISO_4217 = re.compile(r"\(([A-Z]{3})\)$")


class PublishError(RuntimeError):
    """Something a release may not be written with."""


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
            out.append([plain(match.group(2)), html.unescape(match.group(1))])
        else:
            url = html.unescape(match.group(0))
            out.append([url, url])
        pos = match.end()
    out.append(_unmarked(text[pos:]))
    return [token for token in out if token]


def why_tokens(text: str, resolver: citations.Resolver) -> list:
    """`#why` prose as tokens: a string, ``{"q": quotation}``, or ``[text, url]`` for a cite. A cite with no public
    address stays as it is written."""
    out: list = []
    for i, piece in enumerate(text.split("`")):
        if i % 2:
            out.append({"q": piece})
            continue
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
    return [token for token in out if token]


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
    credit["url"] = credit["url"].replace(" ", "%20")
    changes = (tail or "").partition("changes:")[2]
    if kept := [c.strip() for c in changes.split(",") if c.strip() and "masked" not in c]:
        credit["changes"] = ", ".join(kept)
    return credit


def audio_of(note: dict, media: dict[str, str], lines: list[str]) -> dict[str, list]:
    """``field -> [{file, spelling, credit}]``, each recording found in the credits by its file name at the source."""
    by_file = {}
    for line in lines:
        url, _, rest = html.unescape(line).partition(" (audio: ")
        name = unquote(url).split("/File:")[-1].replace("_", " ")
        by_file[name] = {"url": url, "text": rest.removesuffix(")")}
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

def unpack(apkg: Path, notes: list[dict], out: Path, release: Path) -> tuple[dict[str, str], dict[str, list[int]]]:
    """The package's files, each stored once under its hash, and small copies of the first flags:
    ``(name -> path, name -> [width, height])``.

    What the last run made of the same package is kept in ``unpacked.json``, since this is the slow part."""
    stamp = {"size": apkg.stat().st_size, "mtime": apkg.stat().st_mtime_ns, "thumb": THUMB_BOX[1]}
    cache = out / "unpacked.json"
    if cache.exists():
        kept = json.loads(cache.read_text(encoding="utf-8"))
        if kept["stamp"] == stamp and any((release / "thumbs").iterdir()):
            return kept["media"], kept["sizes"]
    first_flag = {_IMG.findall(note["fields"].get("flag1Full") or note["fields"]["flag1"])[0]: note["key"]
                  for note in notes if note["fields"].get("flag1")}
    with zipfile.ZipFile(apkg) as pack:
        members = list(json.loads(pack.read("media")).items())

    def store(part: list[tuple[str, str]]) -> list[tuple[str, str, list[int] | None]]:
        done = []
        with zipfile.ZipFile(apkg) as pack:
            for member, name in part:
                blob = pack.read(member)
                path = f"media/{hashlib.sha256(blob).hexdigest()}{Path(name).suffix}"
                if not (out / path).exists():
                    (out / path).write_bytes(blob)
                size = None
                if name.endswith(".png"):
                    with Image.open(io.BytesIO(blob)) as picture:
                        size = list(picture.size)
                        if name in first_flag:
                            small = picture.convert("RGBA")
                            small.thumbnail(THUMB_BOX, Image.LANCZOS)
                            small.save(release / "thumbs" / f"{first_flag[name]}.webp", quality=82)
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
                             "reach": [zone_reach(svgs[name], km2) for name in chosen],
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

    def __init__(self, manifest: dict, tables: Tables, media: dict[str, str], sizes: dict[str, list[int]]):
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
        self.problems: list[str] = []

    def _note(self, note: dict) -> dict:
        return {name: note[name] for name in ("guid", "tags", "media", "fields")}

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
                name = _IMG.findall(fields.get(slot + "Full") or fields[slot])[0]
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
            "note": self._note(note),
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
        ]

    def currency(self, note: dict) -> dict:
        """A currency's page."""
        fields = note["fields"]
        groups = source_groups(fields["source"])
        if "<svg" in fields.get("symbol", "") and not groups.get("Sign"):
            raise PublishError(f"{note['key']}: a drawn sign without a credit")
        if unknown := [place for place in note["places"] if place not in self.codes]:
            raise PublishError(f"{note['key']}: unknown places {unknown}")
        return {
            "key": note["key"], "type": "currency", "code": fields.get("code", ""), "places": note["places"],
            "note": self._note(note),
            "audio": audio_of(note, self.media, groups.get("Audio", [])),
            "signCredit": [linked(line) for line in groups.get("Sign", [])],
            "sources": [linked(line) for head in ("Pictures", "Values") for line in groups.get(head, [])],
            "why": reasons(self.currency_why[note["key"]], self.resolver),
        }

    def currency_row(self, note: dict) -> list:
        """A currency's row of the index (:data:`CURRENCY_COLUMNS`)."""
        fields = note["fields"]
        return [note["key"], fields.get("code", ""), fields["currencyEng"], plain(fields.get("currencyOri")),
                fields.get("symbol", ""), note["places"],
                [plain(fields[f"subunit{n}"]) for n in (1, 2, 3) if fields.get(f"subunit{n}")]]

    def index(self, regions: list[list], currencies: list[list]) -> dict:
        slugs = sorted({part for row in regions for part in row[REGION_COLUMNS.index("continent")].split("::") if part})
        return {
            "release": self.commit,
            "labels": {slug: self.areas.get(slug) or slug.replace("-", " ").title() for slug in slugs},
            "regionColumns": REGION_COLUMNS, "regions": regions,
            "currencyColumns": CURRENCY_COLUMNS, "currencies": currencies,
            "terms": {"fotw": self.fotw_terms},
        }


def write(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")), encoding="utf-8", newline="\n")


def pinned_commit(manifest: dict) -> str:
    """The data commit a deck was built from, refused where the build says it was not that commit it read."""
    data = manifest["data"]
    if problem := data.get("state"):
        raise PublishError(f"the deck was not built from its pinned data commit: {problem}")
    return data["commit"]


def publish(deck: Path, out: Path, repo: Path) -> str:
    """Write ``deck``'s release into ``out``; returns what it wrote, in a line."""
    manifest = json.loads((deck / "manifest.json").read_text(encoding="utf-8"))
    if not manifest.get("currencies"):
        raise PublishError(f"{deck} holds no currencies: a release is made from a world deck")
    tables = Tables(repo, pinned_commit(manifest))
    folder = out / "releases" / tables.commit
    for needed in (folder / "thumbs", out / "media"):
        needed.mkdir(parents=True, exist_ok=True)

    media, sizes = unpack(deck / PACKAGE, manifest["notes"], out, folder)
    release = Release(manifest, tables, media, sizes)
    absent = [name for note in release.notes + release.currencies for name in note["media"] if name not in media]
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
    maps = live_maps(release.notes, groups, media, out)
    index = release.index(regions, [release.currency_row(note) for note in release.currencies])

    shutil.rmtree(folder / "entities", ignore_errors=True)
    (folder / "entities").mkdir()
    for key, page in pages.items():
        write(folder / "entities" / f"{key}.json", page)
    write(folder / "maps.json", maps)
    write(folder / "index.json", index)
    write(folder / "media.json", media)
    write(out / "current.json", {"release": tables.commit})
    unlinked = f"; cites without a link: {release.resolver.unresolved}" if release.resolver.unresolved else ""
    return (f"release {tables.commit[:12]} in {out}: {len(regions)} regions, {len(release.currencies)} currencies, "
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
