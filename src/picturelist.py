"""The picture list: where each flag and emblem the cards use is got, and the hash it must have.

Ruled 2026-11-24 and 2026-12-13 by Jens Nordmark (@nordmarj). No public repository holds a picture somebody else made.
``assets/notes/pictures.tsv`` lists every one the live cards use, and a fetch downloads each from its source and checks
it. The pictures this project drew or composed have no other source, so the data repo carries them, in ``redraws/``.

One row per picture, ``file`` being its name under ``assets/media/`` or one of the fallback layers:

    =========  ======================================================================================================
    ``url``    the file at ``address``, as it is. A Commons or Wikipedia file also has its ``version``, the upload's
               time: where the address serves a newer one, the version is in the file's history
    ``cut``    the rectangle ``box`` (left, top, right, bottom) of the picture at ``address``, saved as an RGBA PNG;
               ``cut-small`` the same, its PNG optimised; ``cut-plain`` in the original's own colours, not RGBA
    ``disc``   a ``cut`` with everything outside the circle in that rectangle made transparent
    ``cut-field``  a ``cut`` with the flag's field round the emblem made transparent: every pixel joined to a pixel on
               the piece's edge through pixels whose channels are all within 24 of that edge pixel's
    ``page-disc``  a ``disc`` cut from the one picture on a page of the PDF at ``address``, the page named by its
               ``#page=N``: the circle's edge smoothed (drawn at four times the size and scaled down with Lanczos),
               the PNG optimised
    ``page-cut``  a ``cut`` from the same picture, the paper round the piece made transparent: every pixel joined to
               the piece's edge through pixels whose channels are all 215 or more; the PNG optimised
    ``own``    the file ``address`` of the data repo
    =========  ======================================================================================================

A PDF page's picture is read the way up the page shows it, which a PDF may store turned over: ``box`` is measured on it so.

``source``, ``licence``, ``credit`` and ``keyline`` are the layer's own ``sources.tsv`` row, and ``note`` is the part of
its note a build asks for: the stored page a picture is cited to, or a composed picture's recipe. So a layer's
``sources.tsv`` can be written from the list (:func:`attribution_rows`), and no other copy of it is needed.

    uv run python -m src.picturelist --update            # compose the list; a dry run without --apply
    uv run python -m src.picturelist --check             # fail where the list, the tables and the pictures disagree

**The list is read off the tables, not off a build**: a live card's pictures are what `assets.find_layered` finds for
its code. An update asks Wikimedia only about a picture whose hash the list does not know yet.
"""

from __future__ import annotations

import argparse
import collections
import functools
import hashlib
import io
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path, PurePosixPath
from typing import Callable, Iterable
from urllib.parse import quote, unquote, urlsplit

from . import assets, datasets, fotw, government, keys, safewrite
from .config import DEFAULT_ASSETS_DIR
from .fetchlist import read_table, render

LIST = "pictures.tsv"
OWN = "redraws"
COLUMNS = ("file", "how", "address", "version", "box", "bytes", "sha256", "source", "licence", "credit", "keyline", "note")
URL, OURS = "url", "own"
CUT, CUT_SMALL, CUT_PLAIN, DISC, CUT_FIELD = IMAGE_CUTS = ("cut", "cut-small", "cut-plain", "disc", "cut-field")
#: How far a flag's field strays from the colour it has at a ``cut-field`` piece's edge.
FIELD_NEAR = 24
#: The cuts from a page of a PDF: the address names the page as ``#page=N`` (ruled 2026-12-17 by Jens Nordmark
#: (@nordmarj), for Jharkhand's emblem, cut from the scan of the notification that adopted it).
PAGE_DISC = "page-disc"
#: A seal of any outline, cut off the paper of its page (ruled 2026-12-19 by Jens Nordmark (@nordmarj), for the seals of
#: Cambodia's provinces, cut from the Ministry of Interior's scanned booklet of them).
PAGE_CUT = "page-cut"
PAGE_CUTS = (PAGE_DISC, PAGE_CUT)
#: The least a channel of scanned paper measures. On the booklet's 17 pages the paper's darkest pixel measured 238 and the
#: scan's light fringe round a seal reached down to about 215; no seal's own edge is as light.
PAPER_MIN = 215
CUTS = IMAGE_CUTS + PAGE_CUTS
_PAGE = re.compile(r"#page=(\d+)$")
CARRIED = ("source", "licence", "credit", "keyline")          # what the list repeats from `sources.tsv`

#: The layers in the order `config.toml` reads them.
LAYERS = (DEFAULT_ASSETS_DIR, "data/commons", "data/government", "data/reconstructed", "data/fotw_images")

#: The deck five of our pictures were first taken from, and the commit they are read at: Commons shows another design
#: under the name each is cited to (ruled 2026-12-13 by Jens Nordmark (@nordmarj): "Keep today's pictures").
FIRST_DECK = "https://raw.githubusercontent.com/AlmePond/Geography_Stuff_I_Wanna_Know/{commit}/media/{name}"
FIRST_DECK_COMMIT = "523f905cb2bbc49bb65dbe7d20dd99a08992f19f"

#: The recipe keys that say what a composed picture is and how to make it again. The others say how the work was run.
RECIPE_KEYS = (*government.RECIPE_REQUIRED, *government.RECIPE_EMBLEM, *government.RECIPE_CROPPED,
               *government.RECIPE_REDRAWN, *government.RECIPE_BLAZON, *government.RECIPE_BASIS,
               "ratio_basis", "field_basis", "emblem_tint", "rotation", "steps", "corroboration", "description")
SUFFIXES = frozenset("." + e for e in assets.ASSET_EXTENSIONS)
_CITE = re.compile(r"\bweb:[0-9a-f]{16}\b")
#: The indexes that say which address a stored page is from, in the fetched stores and as the data repo publishes them.
PAGE_STORES = ("web", "fotw")
_CAPTURE = re.compile(r"^https?://web\.archive\.org/web/\d+[a-z_]*/")
_BOX = re.compile(r"\s*(\d+),(\d+),(\d+),(\d+)(?![\d.])")
_WIKI_FILE = re.compile(r"https://([a-z-]+\.wik[a-z]+\.org)/(?:wiki/|w/index\.php\?title=)[^/:]+:([^&]+)")
_SHORT_COLOUR = re.compile(r"#([0-9a-fA-F])([0-9a-fA-F])([0-9a-fA-F])\b")


class Unlisted(LookupError):
    """A picture nothing here can say how to get."""


# ---------------------------------------------------------------------------- what the cards use

def layers() -> list[Path]:
    return [datasets.resolve(name) for name in LAYERS]


def live_codes() -> list[str]:
    """Every live card's code (a currency's entity is no card: `keys.load_entities`)."""
    return [row["code"] for row in read_table(datasets.tables(keys.ENTITIES_FILE.name))[1]
            if row["status"] == keys.LIVE and not row["key"].startswith(keys.CURRENCY)]


def used() -> dict[str, Path]:
    """``label -> path`` of every picture a live card shows."""
    folders = layers()
    tables = {folder: assets.load_attribution(folder) for folder in folders}
    return {datasets.label(path): path for code in live_codes()
            for _role, _ordinal, path in assets.find_layered(folders, code, tables)}


def current() -> dict[str, dict]:
    path = datasets.tables(LIST)
    return {row["file"]: row for row in read_table(path)[1]} if path.exists() else {}


def own_path(label: str) -> str:
    """Where the data repo carries a picture of ours."""
    return f"{OWN}/{PurePosixPath(label).name}"


# ---------------------------------------------------------------------------- what a row says

def _site(address: str) -> str:
    """The host an address is on, a Wayback capture's being that of the page captured."""
    return (urlsplit(_CAPTURE.sub("", address)).hostname or "").removeprefix("www.")


@functools.lru_cache(maxsize=4)
def _page_sites(indexes: tuple[tuple[Path, int], ...]) -> dict[str, str]:
    out: dict[str, str] = {}
    for path, _changed in indexes:
        for row in read_table(path)[1]:
            sha = row.get("sha") or row.get("sha16")
            if sha:
                out.setdefault(f"web:{sha}", _site(row["url"]))
    return out


def page_sites() -> dict[str, str]:
    """``cite -> the site its stored page is from``."""
    paths = [root / name / "index.tsv" for root in (datasets.path("."), datasets.tables("mirrors")) for name in PAGE_STORES]
    return _page_sites(tuple((path, path.stat().st_mtime_ns) for path in paths if path.exists()))


def page_cite(row: dict) -> str:
    """The cite of the page a picture was taken from. A credit may cite other pages too, a law or a council's own site: the
    page is the one on the picture's own site. Nothing where several are cited and none is known to be from there."""
    note = row.get("note", "")
    said = _CITE.search(government.parse_recipe(note).get("original_cite", ""))
    if said:
        return said.group()
    cites = [c for c in dict.fromkeys(_CITE.findall(note)) if c != fotw.TERMS_CITE]
    if len(cites) < 2:
        return "".join(cites)
    sites, own = page_sites(), _site(row.get("source", ""))
    return next((c for c in cites if own and sites.get(c) == own), "")


def public_note(layer: str, row: dict) -> str:
    """The part of an attribution row's note a build asks for (`government.row_problems`), and no more."""
    note = row.get("note", "")
    recipe = government.parse_recipe(note)
    if layer == government.RECONSTRUCTED_LAYER:
        kept = {k: v for k, v in recipe.items() if k in RECIPE_KEYS}
        # `#111` reads as an issue's number: a colour is written out in full.
        return government.recipe_note({k: _SHORT_COLOUR.sub(r"#\1\1\2\2\3\3", v) for k, v in kept.items()})
    if layer in (government.GOVERNMENT_LAYER, fotw.IMAGES_LAYER):
        cite = page_cite(row)
        return f"page {cite}" if cite else ""
    return ""


def box_of(recipe: dict) -> tuple[int, int, int, int] | None:
    found = _BOX.match(recipe.get("box", ""))
    return tuple(int(v) for v in found.groups()) if found else None


def split_page(address: str) -> tuple[str, int | None]:
    """``(the address without its fragment, the page its #page=N names)``; no page where there is none."""
    found = _PAGE.search(address)
    return (address[:found.start()], int(found.group(1))) if found else (address, None)


def page_picture(pdf: Path, page: int):
    """The one picture printed on ``page`` (counted from 1) of a PDF, the way up the page shows it. A stamp laid over the
    page in a form of its own, such as a PDF editor's watermark, is not counted."""
    from PIL import Image, ImageOps
    from pypdf import PdfReader

    pages = PdfReader(pdf).pages
    if not 1 <= page <= len(pages):
        raise OSError(f"the PDF has {len(pages)} page(s), not a page {page}")
    sheet = pages[page - 1]
    names = [key for key in sheet.images.keys() if isinstance(key, str)]
    if len(names) != 1:
        raise OSError(f"page {page} of the PDF holds {len(names)} pictures, not one")
    placed = []

    def see(operator, operands, matrix, _text_matrix):
        if operator == b"Do" and operands and operands[0] == names[0]:
            placed.append([float(v) for v in matrix])

    sheet.extract_text(visitor_operand_before=see)
    if len(placed) != 1 or placed[0][1] or placed[0][2] or sheet.rotation % 360:
        raise OSError(f"page {page} of the PDF shows its picture on its side, or not once")
    across, _, _, up, _, _ = placed[0]
    picture = Image.open(io.BytesIO(sheet.images[names[0]].data))
    if up < 0:
        picture = ImageOps.flip(picture)
    return ImageOps.mirror(picture) if across < 0 else picture


def off_the_field(piece, near: int = FIELD_NEAR):
    """An alpha channel for a piece of a flag: nothing where the field round the emblem is. Each stripe the edge crosses
    is followed in its own colour, so a white ribbon on a brown stripe stays though another stripe is white."""
    from PIL import Image

    width, height = piece.size
    colour = piece.convert("RGB").load()
    edge = [(x, y) for x in range(width) for y in (0, height - 1)] + [(x, y) for y in range(height) for x in (0, width - 1)]
    field: set[tuple[int, int]] = set()
    for start in edge:
        if start in field:
            continue
        seed, seen, waiting = colour[start], {start}, [start]
        while waiting:
            x, y = waiting.pop()
            for at in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if (0 <= at[0] < width and 0 <= at[1] < height and at not in seen
                        and all(abs(a - b) <= near for a, b in zip(colour[at], seed))):
                    seen.add(at)
                    waiting.append(at)
        field |= seen
    alpha = Image.new("L", piece.size, 255)
    for at in field:
        alpha.putpixel(at, 0)
    return alpha


def off_the_paper(piece):
    """An alpha channel for a piece of a scanned page: nothing where the paper round it is (:data:`PAPER_MIN`)."""
    from PIL import Image, ImageChops, ImageDraw, ImageOps

    red, green, blue = piece.convert("RGB").split()
    darkest = ImageChops.darker(ImageChops.darker(red, green), blue)
    light = ImageOps.expand(darkest.point(lambda v: 255 if v >= PAPER_MIN else 0), 1, 255)
    ImageDraw.floodfill(light, (0, 0), 128)
    inside = light.crop((1, 1, light.width - 1, light.height - 1))
    return inside.point(lambda v: 0 if v == 128 else 255)


def cut(original: Path, box: tuple[int, int, int, int], how: str = CUT, page: int | None = None) -> bytes:
    """The PNG one of :data:`CUTS` describes, to the byte: `masks.tsv` is keyed on a file's hash. A
    :data:`PAGE_CUTS` cut reads ``page`` of the PDF ``original``."""
    from PIL import Image, ImageDraw

    if how in PAGE_CUTS:
        if page is None:
            raise OSError(f"a {how} cut names a page")
        opened = page_picture(original, page)
    else:
        opened = Image.open(original)
    with opened as image:
        piece = (image if how == CUT_PLAIN else image.convert("RGBA")).crop(box)
        if how == DISC:
            circle = Image.new("L", piece.size, 0)
            ImageDraw.Draw(circle).ellipse((0, 0, piece.width - 1, piece.height - 1), fill=255)
            piece.putalpha(circle)
        elif how == PAGE_DISC:
            big = Image.new("L", (piece.width * 4, piece.height * 4), 0)
            ImageDraw.Draw(big).ellipse((0, 0, big.width - 1, big.height - 1), fill=255)
            piece.putalpha(big.resize(piece.size, Image.LANCZOS))
        elif how == CUT_FIELD:
            piece.putalpha(off_the_field(piece))
        elif how == PAGE_CUT:
            piece.putalpha(off_the_paper(piece))
        out = io.BytesIO()
        piece.save(out, "PNG", optimize=how in (CUT_SMALL, *PAGE_CUTS))
        return out.getvalue()


def wiki_file(source: str) -> tuple[str, str] | None:
    """``(host, file name)`` of a Commons or Wikipedia file page."""
    found = _WIKI_FILE.fullmatch(source.split()[0]) if source else None
    return (found.group(1), unquote(found.group(2)).replace("_", " ")) if found else None


def wiki_versions(wanted: dict[tuple[str, str], set[str]], get: Callable | None = None,
                  pause: float = 6.0) -> dict[tuple[str, str], dict[str, dict]]:
    """``(host, name) -> sha1 -> {address, version}`` for the files ``wanted``, each with the hashes looked for: today's
    version of every file, fifty to a request, then the history of those whose hash it is not."""
    if get is None:
        import requests

        from .commons import _get

        session = requests.Session()

        def get(host, **params):
            answer = _get(session, f"https://{host}/w/api.php",
                          params={"action": "query", "format": "json", "formatversion": "2", "redirects": "1",
                                  "prop": "imageinfo", "iiprop": "url|sha1|timestamp", **params}).json()
            time.sleep(pause)
            return answer.get("query", {})

    out: dict[tuple[str, str], dict[str, dict]] = collections.defaultdict(dict)

    def take(host, names, **params):
        answer = get(host, titles="|".join(f"File:{n}" for n in names), **params)
        asked: dict[str, set[str]] = collections.defaultdict(set)
        for name in names:
            asked[f"File:{name}"].add(name)
        for hop in (*answer.get("normalized", ()), *answer.get("redirects", ())):
            asked[hop["to"]] |= asked.get(hop["from"], set())
        for page in answer.get("pages", ()):
            for info in page.get("imageinfo", ()):
                if info.get("sha1"):
                    for name in asked.get(page["title"], ()):
                        out[(host, name)].setdefault(info["sha1"], {"address": info["url"].split("?")[0],
                                                                    "version": info["timestamp"]})

    by_host = collections.defaultdict(list)
    for host, name in sorted(wanted):
        by_host[host].append(name)
    for host, names in by_host.items():
        for at in range(0, len(names), 50):
            take(host, names[at:at + 50], iilimit="1")
        for name in names:
            if not wanted[(host, name)] <= set(out[(host, name)]):
                take(host, [name], iilimit="max")
    return out


# ---------------------------------------------------------------------------- composing

def sha1(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()


def _first_deck(path: Path) -> str | None:
    """The address of the same bytes in the deck's checkout, where this machine has one."""
    home = datasets.path("geosiwk")
    data = path.read_bytes()
    blob = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
    listed = subprocess.run(["git", "-C", str(home), "ls-tree", "-r", "-z", FIRST_DECK_COMMIT, "media/"],
                            capture_output=True).stdout.decode("utf-8") if home.exists() else ""
    for entry in listed.split("\0"):
        head, _tab, name = entry.partition("\t")
        if head.endswith(blob):
            return FIRST_DECK.format(commit=FIRST_DECK_COMMIT, name=quote(name.removeprefix("media/")))
    return None


def origin(label: str, path: Path, row: dict, versions: dict, stored: dict[str, Path]) -> dict:
    """How one picture is got: ``how``, ``address`` and what they need. Every answer is proved against the file's bytes.

    ``versions`` is :func:`wiki_versions`' answer; ``stored`` the fetched originals on this disk, by address."""
    layer = path.parent.name
    recipe = government.parse_recipe(row.get("note", ""))
    if layer == government.RECONSTRUCTED_LAYER or is_changed_copy(row):
        return {"how": OURS, "address": own_path(label)}
    page = wiki_file(row["source"])
    if page:
        found = versions.get(page, {}).get(sha1(path))
        if found:
            return {"how": URL, **found}
        address = _first_deck(path)
        if address:
            return {"how": URL, "address": address}
        raise Unlisted(f"{label}: no version of {page[1]} at {page[0]} has its bytes")
    address = recipe.get("original") or row["source"].split()[0]
    original, box = stored.get(address), box_of(recipe)
    page = int(recipe["page"]) if recipe.get("page", "").isdigit() else None
    if original is not None:
        data = path.read_bytes()
        if box is None and page is None and original.read_bytes() == data:
            return {"how": URL, "address": address}
        for how in (PAGE_CUTS if page else IMAGE_CUTS) if box else ():
            try:
                if cut(original, box, how, page) == data:
                    return {"how": how, "address": f"{address}#page={page}" if page else address,
                            "box": ",".join(map(str, box))}
            except OSError:
                break
    raise Unlisted(f"{label}: no stored copy of {address} gives its bytes")


def is_changed_copy(row: dict) -> bool:
    """Whether a checked or Commons picture is a copy we changed: its credit says by whom, as its licence asks."""
    return "by World in Flashcards" in row.get("credit", "")


#: The fetched stores of pictures: each index names an address and the file it was stored as, under the index's folder.
STORES = ("fotw/images/index.tsv", "government_store/index.tsv")


#: The stored pages (`src.snapshot`), each kept as `<sha>.raw`: a picture cut from a stored document is found here.
WEB_STORE = "web/index.tsv"


def stored_originals() -> dict[str, Path]:
    """``address -> the fetched file``, from the stores' own indexes."""
    out = {}
    for index in STORES:
        path = datasets.path(index)
        for row in read_table(path)[1] if path.exists() else ():
            if row.get("file") and row["url"] not in out and (path.parent / row["file"]).exists():
                out[row["url"]] = path.parent / row["file"]
    path = datasets.path(WEB_STORE)
    for row in read_table(path)[1] if path.exists() else ():
        if row.get("sha") and row["url"] not in out and (path.parent / f"{row['sha']}.raw").exists():
            out[row["url"]] = path.parent / f"{row['sha']}.raw"
    return out


# ---------------------------------------------------------------------------- the list

def row_of(label: str, path: Path, row: dict, how: dict) -> dict:
    data = path.read_bytes()
    return {**{c: "" for c in COLUMNS}, "file": label, "bytes": str(len(data)),
            "sha256": hashlib.sha256(data).hexdigest(), **{c: row.get(c, "") for c in CARRIED},
            "note": public_note(path.parent.name, row), **how}


def compose(before: dict[str, dict], versions: Callable | None = None) -> tuple[list[dict], list[str]]:
    """The list as the tables make it now, and what is wrong with it. A picture whose bytes and source the list already
    has keeps its address; the others are looked up."""
    pictures = used()
    attribution = {folder: assets.load_attribution(folder) for folder in {p.parent for p in pictures.values()}}
    known, new = {}, []
    for label, path in pictures.items():
        row, old = attribution[path.parent].get(path.name, {}), before.get(label)
        if old and old["source"] == row.get("source") and old["bytes"] == str(path.stat().st_size) \
                and old["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest():
            known[label] = {c: old[c] for c in ("how", "address", "version", "box")}
        elif row:
            new.append(label)
    wanted: dict[tuple[str, str], set[str]] = collections.defaultdict(set)
    for label in new:
        row = attribution[pictures[label].parent][pictures[label].name]
        page = wiki_file(row["source"])
        if page and pictures[label].parent.name != government.RECONSTRUCTED_LAYER and not is_changed_copy(row):
            wanted[page].add(sha1(pictures[label]))
    found = (versions or wiki_versions)(wanted) if wanted else {}
    stored = stored_originals() if new else {}
    rows, problems = [], []
    for label, path in sorted(pictures.items()):
        row = attribution[path.parent].get(path.name)
        if row is None:
            problems.append(f"{label}: no row in {assets.ATTRIBUTION_FILE}")
            continue
        try:
            rows.append(row_of(label, path, row, known.get(label) or origin(label, path, row, found, stored)))
        except Unlisted as exc:
            problems.append(str(exc))
    return rows, problems + row_problems(rows)


def row_problems(rows: list[dict]) -> list[str]:
    """What a build would refuse in the rows as listed, and process text a public table may not hold."""
    out = []
    for row in rows:
        layer = datasets.resolve(row["file"]).parent.name
        out += [f"{row['file']}: {p}" for p in government.row_problems(layer, row)]
        if not row["licence"] or row["licence"].lower() in assets.UNFREE_LICENCES:
            out.append(f"{row['file']}: its licence is `{row['licence']}`")
    out += [f"{LIST}, line {n}: {span!r} is no reason to publish"
            for n, span in safewrite.process_lines(render(COLUMNS, rows))]
    return out


def attribution_rows(rows: Iterable[dict]) -> dict[str, list[dict]]:
    """``layer folder -> its sources.tsv rows``, as the list gives them."""
    out: dict[str, list[dict]] = collections.defaultdict(list)
    for row in rows:
        folder, _slash, name = row["file"].rpartition("/")
        out[folder].append({**{c: row[c] for c in (*CARRIED, "note")}, "file": name})
    return out


def own_files(rows: Iterable[dict]) -> dict[Path, Path]:
    """``the copy in the data repo -> our picture`` for every ``own`` row."""
    return {datasets.tables(row["address"]): datasets.resolve(row["file"]) for row in rows if row["how"] == OURS}


def update(apply: bool) -> int:
    before = current()
    rows, problems = compose(before)
    for how, n in sorted(collections.Counter(r["how"] for r in rows).items()):
        print(f"  {how:<9} {n:>5}")
    labels = {r["file"] for r in rows}
    changed = [r["file"] for r in rows if r["file"] in before and r["sha256"] != before[r["file"]]["sha256"]]
    for word, names in (("added", sorted(labels - set(before))), ("changed", changed),
                        ("dropped", sorted(set(before) - labels))):
        if names:
            print(f"  {word} {len(names)}: {', '.join(names[:8])}{' ...' if len(names) > 8 else ''}")
    for problem in problems:
        print("PROBLEM", problem)
    if problems:
        print("nothing written")
        return 1
    if not apply:
        print("dry run; --apply writes")
        return 0
    copies = own_files(rows)
    home = datasets.tables(OWN)
    home.mkdir(parents=True, exist_ok=True)
    for path in home.iterdir():
        if path.suffix.lower() in SUFFIXES and path not in copies:
            path.unlink()
    for target, source in copies.items():
        if not target.exists() or target.read_bytes() != source.read_bytes():
            shutil.copyfile(source, target)
    safewrite.write_text(datasets.tables(LIST), render(COLUMNS, rows))
    print(f"written: {LIST}, {len(rows)} pictures; {OWN}/, {len(copies)} of ours")
    return 0


# ---------------------------------------------------------------------------- checking

def check(hash_files: bool = True) -> list[str]:
    """What the list, the tables and the pictures disagree on. Without the pictures only the list itself is checked:
    a checkout of the public repositories has no more."""
    listed = current()
    problems = row_problems(list(listed.values()))
    for row in listed.values():
        if row["how"] == OURS:
            path = datasets.tables(row["address"])
            if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
                problems.append(f"{row['address']}: not the file the list names")
    if not all((folder / assets.ATTRIBUTION_FILE).exists() for folder in layers()):
        return problems
    pictures = used()
    problems += [f"{label}: used by a card, not on the list" for label in sorted(set(pictures) - set(listed))]
    problems += [f"{label}: on the list, used by no card" for label in sorted(set(listed) - set(pictures))]
    tables = {folder: assets.load_attribution(folder) for folder in layers()}
    for label in sorted(set(listed) & set(pictures)):
        row, path = listed[label], pictures[label]
        theirs = tables[path.parent].get(path.name, {})
        if any(row[c] != theirs.get(c, "") for c in CARRIED) or row["note"] != public_note(path.parent.name, theirs):
            problems.append(f"{label}: its attribution moved")
        if str(path.stat().st_size) != row["bytes"] \
                or (hash_files and hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]):
            problems.append(f"{label}: its bytes moved")
    return problems


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(prog="picturelist", description=__doc__.split("\n\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--update", action="store_true", help="compose the list; a dry run without --apply")
    mode.add_argument("--check", action="store_true", help="fail where the list, the tables and the pictures disagree")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    if args.update:
        return update(args.apply)
    problems = check()
    for problem in problems:
        print(problem)
    print(f"{len(problems)} disagreement(s)" if problems else "the picture list agrees with the pictures")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
