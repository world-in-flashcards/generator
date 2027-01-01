"""The fetcher's lists: which files a build reads, where each comes from, and the hash it must have.

Ruled 2026-12-11 to 2026-12-13 by Jens Nordmark (@nordmarj). The lists live in the data repo, so ``data.lock`` pins them
with the tables, and nobody edits them by hand: this module writes them from a trace of what a build read
(`src.readtrace`) and from the mirrors' own indexes.

``assets/notes/mirrors/``
    A copy of each mirror's index (:data:`MIRRORS`), laid out as the mirrors are: ``mirrors/web/index.tsv`` is
    ``data/web/index.tsv``. It holds each page's address, hash, revision and title, never the page. One column is added,
    ``needed``: ``build`` where a build opens the file the row describes, ``cited`` where a published table cites it,
    empty otherwise. A fetch takes ``build`` by default, ``cited`` on request, and the whole mirror only when asked.
    The tools go on writing the index beside the mirror; a build reads the copy (`src.citations`).

``assets/notes/fetch_list.tsv``
    Every other fetched file a build reads: the boundary datasets. One row per file, with how it is got:

    ========  =======================================================================================================
    ``url``   a download from ``address``
    ``member``  the file ``member`` inside the listed file ``address``
    ``hand``  a person downloads it from the page ``address``: the site has a form, or its robots.txt lets no tool in
    ========  =======================================================================================================

**A cited page always has a row.** The Wikipedia and Wiktionary pulls rewrite their indexes to the pages they ask for
today, so a page a table still cites can lose its row while its file stays; its link would then read `page 10170720`.
An update gives each such page a row in the reader's index, which is only ever appended to (:func:`unindexed`).

The pictures have a list of their own, ``assets/notes/pictures.tsv`` (`src.picturelist`).

    uv run python -m src.fetchlist --update [--trace DIR] [--cold]   # write the lists; a dry run without --apply
    uv run python -m src.fetchlist --check [--trace DIR] [--hash-all]

**An update adds and never drops, except from a cold trace.** A warm build reads only what its cache lacks, so a listed
file it did not open may still be needed. ``--cold`` says the trace is of a build from an empty cache, and only then
are files no longer read taken out. A file whose bytes changed gets its new hash and is named in the output.

**The check fails where the lists and the disk disagree**: an index row or a cite newer than the copy, a file whose size
or hash moved, a file a traced build read that no list holds. ``datalock --bump`` runs it, and so does a release.
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import io
import json
import re
import sys
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Callable, Iterable

from . import datasets, safewrite

BUILD, CITED = "build", "cited"
NEEDED = "needed"
LIST = "fetch_list.tsv"
READER = "wikipedia/reader_index.tsv"
LIST_COLUMNS = ("file", "how", "address", "member", "bytes", "sha256", "dataset", "licence")
URL, MEMBER, HAND = "url", "member", "hand"

WEB_CITE = re.compile(r"\bweb:([0-9a-f]{16})")
WIKI_CITE = re.compile(r"\bwiki:([a-z][a-z_-]*):(\d+)@\d+")

csv.field_size_limit(10 ** 9)


# ---------------------------------------------------------------------------- the mirrors' indexes

@dataclass(frozen=True)
class Mirror:
    """One index a tool keeps beside its mirror. ``file`` names the mirrored file a row describes, as a label under the
    mirror's folder, where a build could open it; ``cite`` gives the cite a table would write for the row."""
    path: str                                                     # under the datasets root, and under mirrors/
    cite: Callable[[dict], object] = lambda row: None
    file: Callable[[dict], str] = lambda row: ""
    optional: bool = False


def _web(column: str) -> Callable[[dict], object]:
    return lambda row: ("web", (row.get(column) or "")[:16]) if row.get(column) else None


def _wiki(row: dict):
    """A row without a file records a lookup (a redirect, a failed fetch): it names no page a cite could be read from."""
    return ("wiki", row["wiki"], row["pageid"]) if row.get("pageid") and row.get("file") else None


def _named(row: dict) -> str:
    return row.get("file") or ""


#: An e-mail address: where a page names its author by one, the published credit says only that (ruled 2027-01-01 by Jens
#: Nordmark (@nordmarj)).
EMAIL = re.compile(r"[\w.%+-]+@[\w-]+(?:\.[\w-]+)+")


def _without_addresses(row: dict) -> dict:
    credit = row.get("credit") or ""
    return {**row, "credit": EMAIL.sub("an e-mail address", credit)} if EMAIL.search(credit) else row


# The picture mirror of Flags of the World (`fotw/images/index.tsv`) is left out (ruled 2026-12-13 by Jens Nordmark
# (@nordmarj)): no build reads it, and its captions are the site's text.
MIRRORS = (
    Mirror("audio/sources.tsv", file=_named),
    Mirror("audio_currency/sources.tsv", file=_named),
    Mirror("commons_store/index.tsv"),
    Mirror("fotw/index.tsv", cite=_web("sha16")),
    Mirror("fotw/superseded.tsv", cite=_web("sha16"), optional=True),
    Mirror("government_store/index.tsv", cite=_web("sha")),
    Mirror("hotw/index.tsv", cite=_web("sha16")),
    Mirror("hotw/superseded.tsv", cite=_web("sha16"), optional=True),
    Mirror("pcgn/index.tsv", cite=_web("sha256")),
    Mirror("vexilla/index.tsv", cite=_web("sha16")),
    Mirror("vexilla/superseded.tsv", cite=_web("sha16"), optional=True),
    Mirror("wayback/images.tsv"),
    Mirror("web/index.tsv", cite=_web("sha")),
    Mirror("wikipedia/followup_index.tsv", cite=_wiki, file=_named),
    Mirror("wikipedia/index.tsv", cite=_wiki, file=_named),
    Mirror("wikipedia/planned_followup_index.tsv", cite=_wiki, file=_named),
    Mirror("wikipedia/planned_index.tsv", cite=_wiki, file=_named),
    Mirror("wikipedia/reader_index.tsv", cite=_wiki, file=_named),
    Mirror("wikipedia/wiktionary_index.tsv", cite=_wiki, file=_named),
)


def read_table(path: Path) -> tuple[list[str], list[dict]]:
    """A table's columns and rows, as text; a leading BOM dropped."""
    with io.open(path, encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t", restval="")
        rows = list(reader)
        return list(reader.fieldnames or ()), rows


def render(columns: Iterable[str], rows: Iterable[dict]) -> str:
    out = io.StringIO(newline="")
    writer = csv.writer(out, delimiter="\t", lineterminator="\n")
    columns = list(columns)
    writer.writerow(columns)
    writer.writerows([row.get(c) or "" for c in columns] for row in rows)
    return out.getvalue()


def cites(root: Path) -> set[tuple]:
    """Every ``web:`` and ``wiki:`` cite in the published tables, a Wikipedia page by its id whichever revision is cited.
    The lists themselves are not read: an index never cites for a table."""
    found: set[tuple] = set()
    for path in sorted(Path(root).glob("*.t*ml")) + sorted(Path(root).glob("*.tsv")):
        if path.name == LIST:
            continue
        text = path.read_text(encoding="utf-8")
        found.update(("web", sha) for sha in WEB_CITE.findall(text))
        found.update(("wiki", wiki, pageid) for wiki, pageid in WIKI_CITE.findall(text))
    return found


def citing(root: Path, wanted: set[tuple]) -> dict[tuple, list[str]]:
    """``cite -> the codes whose row of `regions.tsv` cites it``, for the cites ``wanted``."""
    out: dict[tuple, set[str]] = collections.defaultdict(set)
    path = Path(root) / "regions.tsv"
    for row in read_table(path)[1] if path.exists() else ():
        for wiki, pageid in WIKI_CITE.findall("\t".join(v for v in row.values() if isinstance(v, str))):
            if ("wiki", wiki, pageid) in wanted:
                out[("wiki", wiki, pageid)].add(row["code"])
    return {cite: sorted(codes) for cite, codes in out.items()}


def unindexed(cited: set[tuple], held: set[tuple]) -> list[dict]:
    """A reader's index row for every Wikipedia or Wiktionary page a table cites and the mirror stores, where no index
    names it: from the page's own file, else from its newest kept revision."""
    from . import snapshot

    missing = {c for c in cited - held if c[0] == "wiki"}
    codes = citing(datasets.tables(), missing)
    rows = []
    for cite in sorted(missing):
        _kind, wiki, pageid = cite
        home = datasets.path("wikipedia", wiki)
        files = [home / f"{pageid}.json"] if (home / f"{pageid}.json").exists() else \
            sorted(home.glob(f"{pageid}@*.json"), key=lambda p: int(p.stem.split("@")[1]))[-1:]
        if not files:
            continue
        page = json.loads(files[0].read_text(encoding="utf-8"))
        rows.append({"scope": " ".join(codes.get(cite, ())), "kind": snapshot.READER_KIND, "wiki": wiki,
                     "title": page["title"], "pageid": pageid, "revid": str(page["revid"]),
                     "file": f"{wiki}/{files[0].name}", "why": "cited in the tables", "status": "stored",
                     "redirected_from": page.get("redirected_from") or ""})
    return rows


def folder(mirror: Mirror) -> str:
    return PurePosixPath(mirror.path).parent.as_posix()


def flagged(columns: list[str], rows: list[dict], mirror: Mirror, cited: set[tuple], read: set[str],
            before: set[str]) -> tuple[list[str], list[dict]]:
    """An index with its ``needed`` column. ``read`` holds the labels a build opened; ``before`` the files flagged
    ``build`` until now, kept unless the caller dropped them."""
    out = []
    for row in rows:
        name = mirror.file(row)
        opened = bool(name) and (f"{datasets.PREFIX}/{folder(mirror)}/{name}".lower() in read or name in before)
        out.append({**_without_addresses(row), NEEDED: BUILD if opened else CITED if mirror.cite(row) in cited else ""})
    return [*columns, NEEDED], out


# ---------------------------------------------------------------------------- the boundary datasets

#: The release of Natural Earth our files are, at its repository: every data member equals the file at this tag by its
#: git hash (checked 2026-12-13). Its download server's robots.txt answers 403, which no tool of ours takes as leave.
NE_TAG = "v5.1.1"
NE_RAW = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/{tag}/{theme}/{name}"
NE_PHYSICAL = frozenset({"ne_10m_lakes", "ne_10m_antarctic_ice_shelves_polys", "ne_10m_geography_regions_polys",
                         "ne_10m_geography_marine_polys", "ne_10m_playas"})
#: The commit of geoBoundaries' repository whose files ours equal, by the hash each Git LFS pointer states (checked
#: 2026-12-13, 41 of 41).
GEOBOUNDARIES_COMMIT = "8ce2700661a28ee944350e2b329bbabb58d2ff83"
GEOBOUNDARIES_RAW = ("https://media.githubusercontent.com/media/wmgeolab/geoBoundaries/{commit}/releaseData/gbOpen/"
                     "{iso3}/{level}/{name}")
EEZ_PAGE = "https://www.marineregions.org/downloads.php"
#: The archives the waters' outlines are read from (`src.wateroutlines`), each a person's download: a form, or a closed host.
WATER_ARCHIVES = {
    "data/marine/iho_sea_areas/World_Seas_IHO_v3.zip": (EEZ_PAGE, "IHO Sea Areas, version 3", "CC BY-NC-SA 4.0"),
    "data/marine/seavox/SeaVoX_sea_areas_polygons_v19.zip":
        (EEZ_PAGE, "SeaVoX Salt and Fresh Water Body Gazetteer v19", "CC BY 4.0"),
    "data/marine/global_oceans_seas/GOaS_v1_20211214_gpkg.zip": (EEZ_PAGE, "Global Oceans and Seas, version 1", "CC BY 4.0"),
    "data/hydrolakes_inbox/HydroLAKES_polys_v10.gdb.zip":
        ("https://www.hydrosheds.org/products/hydrolakes", "HydroLAKES 1.0", "CC BY 4.0"),
}
GAZETTEER_GEOMETRY = "https://www.marineregions.org/rest/getGazetteerGeometries.jsonld/{mrgid}/"
#: The parts of a shapefile a reader opens beside the ``.shp`` the trace names.
SHAPEFILE = (".shp", ".shx", ".dbf", ".prj", ".cpg")


@dataclass(frozen=True)
class Source:
    how: str
    address: str
    dataset: str
    licence: str
    member: str = ""
    sha256: str = ""          # already stated by the source's own pins, and its size with it
    size: int = 0


def source_of(label: str, overture_rows: Callable[[str], dict] | None = None) -> Source | None:
    """Where one file under ``data/`` is got, or None where nothing here knows."""
    from . import boundaries, codab, overture, worldbank

    parts = PurePosixPath(label).parts
    name = parts[-1]
    if parts[:2] == ("data", "web") and len(parts) == 3 and (m := re.fullmatch(r"([0-9a-f]{16})\.raw", name)):
        # A stored page a build reads (ISO 4217 List One, for the currencies' numeric codes and decimals): got again
        # from its address, and put in place only while the page is still the stored one.
        row = web_index().get(m.group(1))
        return row and Source(URL, row.get("final_url") or row["url"], row.get("title") or row["url"],
                              "the publisher's terms")
    if label.startswith("data/overture/release/") and len(parts) > 4:
        row = (overture_rows or overture_index)(parts[3]).get("/".join(parts[4:]))
        return row and Source(URL, row["url"], f"Overture Maps {parts[3]}", "ODbL 1.0", sha256=row["sha256"],
                              size=int(row["bytes"]))
    if parts[:2] == ("data", "codab") and name == codab.FILE:
        # The site answers a tool with a bot check.
        return Source(HAND, "https://data.humdata.org/dataset/cod-ab-global", f"OCHA COD-AB {codab.EDITION}",
                      codab.LICENCE)
    if label in WATER_ARCHIVES:
        return Source(HAND, *WATER_ARCHIVES[label])
    if parts[1:4] == ("marine", "gazetteer", "geometries") and (m := re.fullmatch(r"(\d+)\.jsonld", name)):
        return Source(URL, GAZETTEER_GEOMETRY.format(mrgid=m.group(1)), "Marine Regions gazetteer", "CC BY 4.0")
    if parts[:2] != ("data", "boundaries"):
        return None
    if len(parts) == 3 and (m := re.fullmatch(r"gadm41_([A-Z]{3})\.gpkg", name)):
        return Source(URL, boundaries.GADM_URL_TEMPLATE.format(iso3=m.group(1)), "GADM 4.1",
                      "non-commercial use, no redistribution")
    if parts[2] == "worldbank" and name in worldbank.FILES:
        # The file server's robots.txt answers 401, which no tool of ours takes as leave.
        _url, size, sha = worldbank.FILES[name]
        return Source(HAND, worldbank.CATALOGUE, f"World Bank Official Boundaries version {worldbank.VERSION}",
                      worldbank.LICENCE, sha256=sha, size=size)
    if parts[2] == "geoboundaries" and len(parts) == 4 \
            and (m := re.fullmatch(r"geoBoundaries-([A-Z]{3})-(ADM\d)\.geojson", name)):
        return Source(URL, GEOBOUNDARIES_RAW.format(commit=GEOBOUNDARIES_COMMIT, iso3=m.group(1), level=m.group(2),
                                                    name=name), "geoBoundaries gbOpen", "each country's own, see its metadata")
    if parts[2].startswith("ne_10m_") and len(parts) == 4:
        theme = "10m_physical" if parts[2] in NE_PHYSICAL else "10m_cultural"
        return Source(URL, NE_RAW.format(tag=NE_TAG, theme=theme, name=name), f"Natural Earth {NE_TAG[1:]}",
                      "public domain")
    if parts[2].startswith("World_EEZ_v12"):
        credit = ("Marine Regions EEZ v12", "CC BY 4.0")
        if len(parts) == 3:
            return Source(HAND, EEZ_PAGE, *credit)
        return Source(MEMBER, f"data/boundaries/{parts[2]}.zip", *credit, member="/".join(parts[2:]))
    return None


def web_index() -> dict[str, dict]:
    """The web store's index (`src.snapshot`), by each page's hash."""
    path = datasets.path("web", "index.tsv")
    return {row["sha"][:16]: row for row in read_table(path)[1]} if path.exists() else {}


def overture_index(release: str) -> dict[str, dict]:
    path = datasets.path("overture/release", release, "index.tsv")
    return {row["file"]: row for row in read_table(path)[1]}


#: Natural Earth's zips are opened for their hash alone, which a map's key holds; the layers are read from the files.
HASHED_ONLY = re.compile(r"data/boundaries/ne_10m_\w+\.zip")
#: A folder of the media root, or a file of it: the picture list's.
PICTURES = tuple("/".join(name) + "/" for name in datasets.MEDIA_FOLDERS)


def with_parts(labels: Iterable[str]) -> list[str]:
    """``labels`` with the files a shapefile's reader opens beside it."""
    out = set()
    for label in labels:
        out.add(label)
        if label.endswith(".shp"):
            stem = label.removesuffix(".shp")
            out.update(stem + part for part in SHAPEFILE if datasets.resolve(stem + part).exists())
    return sorted(out)


# ---------------------------------------------------------------------------- the trace

def trace_reads(trace: Path) -> set[str]:
    """The labels of every fetched file a traced run read, spelled as they are on disk."""
    path = Path(trace) if Path(trace).suffix == ".tsv" else Path(trace) / "reads.tsv"
    with io.open(path, encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t", quoting=csv.QUOTE_NONE))
    labels = {r["label"] for r in rows if r["kind"] == "read" and r["is_file"] == "1"}
    return {true_case(label) for label in labels if label.startswith(datasets.PREFIX + "/")}


_LISTED: dict[Path, dict[str, str]] = {}


def true_case(label: str) -> str:
    """``label`` with each name as the disk spells it: the trace notes paths in lower case on Windows."""
    root = datasets.root()
    parts, here = [], root
    for part in PurePosixPath(label).parts[1:]:
        if here not in _LISTED:
            _LISTED[here] = {p.name.lower(): p.name for p in here.iterdir()} if here.is_dir() else {}
        part = _LISTED[here].get(part.lower(), part)
        parts.append(part)
        here = here / part
    return "/".join((datasets.PREFIX, *parts))


def is_mirrored(label: str) -> bool:
    """Whether an index copy covers the file: the index itself, or a file one of its rows may name."""
    tail = label.removeprefix(datasets.PREFIX + "/")
    return any(tail == m.path or (m.file({"file": "x"}) and tail.startswith(folder(m) + "/")) for m in MIRRORS)


def listable(label: str) -> bool:
    """Whether the file belongs in `fetch_list.tsv`: fetched, no picture, no mirrored page, read for more than a hash."""
    return not (label.startswith(PICTURES) or is_mirrored(label) or HASHED_ONLY.fullmatch(label))


# ---------------------------------------------------------------------------- writing

def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(1 << 22):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass
class Lists:
    """What the lists say now, or would say."""
    mirrors: dict[str, str] = field(default_factory=dict)         # path under mirrors/ -> text
    adopted: list[dict] = field(default_factory=list)             # rows the reader's index lacks (`unindexed`)
    files: list[dict] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def copy_path(mirror: Mirror) -> Path:
    return datasets.tables(safewrite.MIRRORS, mirror.path)


def build_files(mirror: Mirror) -> set[str]:
    """The files the published copy flags ``build``."""
    if not copy_path(mirror).exists():
        return set()
    return {mirror.file(r) for r in read_table(copy_path(mirror))[1] if r.get(NEEDED) == BUILD and mirror.file(r)}


def compose_mirrors(reads: set[str] = frozenset(), cold: bool = False) -> Lists:
    """Every index copy as the mirrors, the tables and a trace make it now."""
    out = Lists()
    cited = cites(datasets.tables())
    lowered = {label.lower() for label in reads}
    indexes: dict[str, tuple[list[str], list[dict]]] = {}
    for mirror in MIRRORS:
        master = datasets.path(mirror.path)
        if master.exists():
            indexes[mirror.path] = read_table(master)
        elif not mirror.optional:
            out.problems.append(f"no index at {datasets.label(master)}")
    # The planned units' indexes name no card's links (`mirror.INDEXES`), so a page only they hold still needs a row.
    held = {c for m in MIRRORS if m.path in indexes and "/planned_" not in m.path
            for c in map(m.cite, indexes[m.path][1]) if c}
    if READER in indexes:
        out.adopted = unindexed(cited, held)
        indexes[READER][1].extend(out.adopted)
        held.update(("wiki", r["wiki"], r["pageid"]) for r in out.adopted)
    for mirror in MIRRORS:
        if mirror.path not in indexes:
            continue
        columns, rows = indexes[mirror.path]
        columns, rows = flagged(columns, rows, mirror, cited, lowered, set() if cold else build_files(mirror))
        text = render(columns, rows)
        for number, span in safewrite.mirror_lines(text)[:safewrite.SHOWN]:
            out.problems.append(f"{mirror.path}, line {number}: {span!r} is no reason to publish")
        out.mirrors[mirror.path] = text
    if out.adopted:
        out.notes.append(f"{len(out.adopted)} cited page(s) had no index row: added to {READER}")
    for cite in sorted(cited - held) if indexes else ():
        out.problems.append(f"{':'.join(cite)}: cited in the tables, in no index")
    return out


def compose_files(current: list[dict], reads: set[str] = frozenset(), cold: bool = False,
                  hash_all: bool = False) -> Lists:
    """The file list: its rows now, the files a trace adds, each with its size and hash on disk. Overture's hashes are
    taken from the mirror's own index unless ``hash_all``: its files are 64 GB."""
    out = Lists()
    before = {row["file"]: row for row in current}
    wanted = set(with_parts(label for label in reads if listable(label)))
    if not cold:
        wanted |= set(before)
    for label in sorted(wanted):
        source, path = source_of(label), datasets.resolve(label)
        if source is None:
            out.problems.append(f"{label}: read by a build, and nothing says where it comes from")
            continue
        if not path.exists():
            out.problems.append(f"{label}: not on disk")
            if label in before:
                out.files.append(before[label])
            continue
        size = path.stat().st_size
        stated = source.sha256 if source.size == size and not hash_all else ""
        row = {"file": label, "how": source.how, "address": source.address, "member": source.member,
               "bytes": str(size), "sha256": stated or sha256(path), "dataset": source.dataset,
               "licence": source.licence}
        if source.sha256 and row["sha256"] != source.sha256:
            out.problems.append(f"{label}: not the file its source's pin names")
        if label not in before:
            out.notes.append(f"added   {label}")
        elif before[label]["sha256"] != row["sha256"]:
            out.notes.append(f"changed {label}")
        out.files.append(row)
    out.notes += [f"dropped {label}" for label in sorted(set(before) - wanted)]
    return out


def current_files() -> list[dict]:
    path = datasets.tables(LIST)
    return read_table(path)[1] if path.exists() else []


def update(trace: Path | None, cold: bool, apply: bool, hash_all: bool = False) -> int:
    if cold and trace is None:
        raise SystemExit("--cold describes a trace: give --trace")
    reads = trace_reads(trace) if trace else set()
    mirrors = compose_mirrors(reads, cold)
    files = compose_files(current_files(), reads, cold, hash_all)
    for path, text in mirrors.mirrors.items():
        _cols, rows = read_table_text(text)
        tally = collections.Counter(r[NEEDED] for r in rows)
        print(f"{path:<40} {len(rows):>6} rows  {tally[BUILD]:>5} build  {tally[CITED]:>5} cited  {len(text.encode()) / 1e6:6.2f} MB")
    total = sum(int(r["bytes"]) for r in files.files)
    print(f"{LIST:<40} {len(files.files):>6} rows  {total / 1e9:.1f} GB")
    for how, n in sorted(collections.Counter(r["how"] for r in files.files).items()):
        print(f"  {how:<8} {n}")
    for note in (*mirrors.notes, *files.notes):
        print(" ", note)
    problems = mirrors.problems + files.problems
    for problem in problems:
        print("PROBLEM", problem)
    if problems:
        print("nothing written")
        return 1
    if not apply:
        print("dry run; --apply writes")
        return 0
    if mirrors.adopted:
        from . import snapshot

        snapshot.append_rows(datasets.path(READER), snapshot.READER_COLUMNS, mirrors.adopted)
    for path, text in mirrors.mirrors.items():
        target = datasets.tables(safewrite.MIRRORS, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        safewrite.write_text(target, text)
    safewrite.write_text(datasets.tables(LIST), render(LIST_COLUMNS, files.files))
    print(f"written under {datasets.tables()}")
    return 0


def read_table_text(text: str) -> tuple[list[str], list[dict]]:
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter="\t", restval="")
    rows = list(reader)
    return list(reader.fieldnames or ()), rows


# ---------------------------------------------------------------------------- checking

def check(trace: Path | None = None, hash_files: bool = True, hash_all: bool = False) -> list[str]:
    """What the lists and the disk disagree on. ``hash_files`` false compares sizes only. A mirror or dataset this
    machine does not have is no disagreement: a checkout without the datasets can still be checked."""
    problems: list[str] = []
    composed = compose_mirrors()
    for path, text in composed.mirrors.items():
        target = datasets.tables(safewrite.MIRRORS, path)
        if not target.exists():
            problems.append(f"mirrors/{path}: not published yet")
        elif target.read_text(encoding="utf-8") != text:
            problems.append(f"mirrors/{path}: behind the mirror's index or the tables' cites")
    problems += [p for p in composed.problems if not p.startswith("no index at")]
    listed = current_files()
    for row in listed:
        path = datasets.resolve(row["file"])
        if not path.exists():
            continue
        if path.stat().st_size != int(row["bytes"]):
            problems.append(f"{row['file']}: its size moved")
        elif (hash_all or (hash_files and not row["file"].startswith("data/overture/"))) \
                and sha256(path) != row["sha256"]:
            problems.append(f"{row['file']}: its hash moved")
    for row in listed:
        archive = datasets.resolve(row["address"]) if row["how"] == MEMBER else None
        if archive is not None and archive.exists():
            with zipfile.ZipFile(archive) as held:
                sizes = {m.filename: m.file_size for m in held.infolist()}
            if sizes.get(row["member"]) != int(row["bytes"]):
                problems.append(f"{row['file']}: {row['address']} holds no such {row['member']}")
    if trace is not None:
        problems += [f"{label}: read by a build, on no list" for label in unlisted(trace)]
    return problems


def unlisted(trace: Path) -> list[str]:
    """The fetched files a traced run read that neither `fetch_list.tsv` nor an index's ``build`` flag names. The
    pictures are the picture list's, and not asked here."""
    known = {row["file"] for row in current_files()}
    known |= {f"{datasets.PREFIX}/{folder(m)}/{name}" for m in MIRRORS for name in build_files(m)}
    known |= {f"{datasets.PREFIX}/{m.path}" for m in MIRRORS}
    return sorted(label for label in trace_reads(trace)
                  if label not in known and (listable(label) or is_mirrored(label)))


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(prog="fetchlist", description=__doc__.split("\n\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--update", action="store_true", help="compose the lists; a dry run without --apply")
    mode.add_argument("--check", action="store_true", help="fail where the lists and the disk disagree")
    ap.add_argument("--trace", type=Path, help="a traced run's folder, or its reads.tsv")
    ap.add_argument("--cold", action="store_true", help="the trace is of a build from an empty cache: drop what it did not read")
    ap.add_argument("--hash-all", action="store_true", help="hash Overture's files too (64 GB)")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    if args.update:
        return update(args.trace, args.cold, args.apply, args.hash_all)
    problems = check(args.trace, hash_all=args.hash_all)
    for problem in problems:
        print(problem)
    print(f"{len(problems)} disagreement(s)" if problems else "the lists agree with the disk")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
