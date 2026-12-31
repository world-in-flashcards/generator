"""The fetcher: downloads what the data repository's lists name, each file checked against its listed hash.

Ruled 2026-12-11 to 2026-12-14 by Jens Nordmark (@nordmarj). Nothing a build reads is redistributed with the code: the
lists say where each file comes from, and this command gets it.

    ===============  ======================================  ==========================================================
    ``--pictures``   ``pictures.tsv``                        every flag and emblem the cards use, into the media folder
    ``--recordings`` ``mirrors/audio*/sources.tsv``          the pronunciations, into the datasets folder
    ``--maps``       ``fetch_list.tsv``                      the boundary datasets, into the datasets folder
    ``--cited``      the other ``mirrors/`` indexes, and     the pages the tables cite. No build reads them: they are
                     every ``wiki:`` cite in the tables      for checking a value against its source
    ===============  ======================================  ==========================================================

    uv run python -m src.fetch                            # what is missing, how much it is; downloads nothing
    uv run python -m src.fetch --pictures --recordings
    uv run python -m src.fetch --all                      # the three groups a build reads
    uv run python -m src.fetch --maps --from D:/inbox     # take the listed files found in a folder first

**A file is put in place only when its size and hash are the listed ones.** One that cannot be got so - a withdrawn
release, a changed page, a file only a person may download - does not stop the run: the rest is fetched, and the run
ends with the list of what is missing, in ``reports/fetch_missing.tsv``. A file already in place with another hash is
named there too, and replaced only with ``--replace``. Running the command again fetches what is still missing.

**It asks politely** (`src.government.Hosts`): robots.txt is read for every host and obeyed with no override, one request
at a time, spaced out per host. A host that says "not now" is asked once more, after the pause it asks for; one that
asks for more than two minutes, or refuses otherwise, is not asked again in the run. Flags of the World's pictures are
used under its terms (non-commercial, credited): see each row's ``licence`` and ``credit``.

``--from`` takes any listed file found in a folder by its size and hash, whatever its name: the files a person has to
download, or an older copy of the datasets.

A build refuses a picture or a recording without its attribution row, so a run also writes each folder's
``sources.tsv`` from the lists - never in a git checkout of the pictures, which carries its own.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import re
import shutil
import sys
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Iterator
from urllib.parse import urlsplit

from . import datasets, government, pace, picturelist, safewrite
from .fetchlist import BUILD, CITED, HAND, LIST, MEMBER, NEEDED, read_table, render

PICTURES, RECORDINGS, MAPS = "pictures", "recordings", "maps"
BUILD_GROUPS = (PICTURES, RECORDINGS, MAPS)
GROUPS = (*BUILD_GROUPS, CITED)
RECORDING_INDEXES = ("audio/sources.tsv", "audio_currency/sources.tsv")

#: The indexes of the cited pages, with the column that holds a page's hash.
PAGE_INDEXES = (("web/index.tsv", "sha"), ("fotw/index.tsv", "sha16"), ("fotw/superseded.tsv", "sha16"),
                ("hotw/index.tsv", "sha16"), ("hotw/superseded.tsv", "sha16"), ("vexilla/index.tsv", "sha16"),
                ("vexilla/superseded.tsv", "sha16"), ("pcgn/index.tsv", "sha256"),
                ("government_store/index.tsv", "sha"))
HOTW = "hotw/"
#: What the stores keep a page's own bytes as; the text read off it lies beside it as `.txt` or in a record.
PAGE_SUFFIXES = frozenset({".raw", ".html", ".json", ".pdf"})

#: Seconds between two picture or recording files from Wikimedia (ruled 2026-12-31 by Jens Nordmark (@nordmarj)).
WIKIMEDIA = "https://upload.wikimedia.org"
WIKIMEDIA_DELAY = 4.0
TRIES = 3                           # a body cut off on the way is asked for again
CHUNK = 1 << 20
#: For the cited pages, of some hundreds of small sites: how many are asked at once, and the waits before one that does
#: not answer is left.
HOSTS_AT_ONCE = 8
PAGE_BACKOFF = (10, 20)
#: Answers after which a host is left alone for the rest of the run.
REFUSALS = frozenset({401, 403, 429, 503})

MISSING = "fetch_missing.tsv"
MISSING_COLUMNS = ("group", "file", "reason", "how", "address", "bytes", "sha256", "dataset", "licence")
HAVE, ABSENT, DIFFERS = "have", "absent", "differs"


class NotFetched(Exception):
    """Why one file could not be got; the run goes on without it."""


class HostRefuses(NotFetched):
    """The host turned the tool away: nothing more is asked of it in this run."""


@dataclass(frozen=True)
class Item:
    """One listed file. ``row`` is its row in the list it is from."""
    group: str
    label: str                                  # as the tables write it: `data/boundaries/x.gpkg`
    how: str
    address: str
    bytes: int
    sha256: str
    row: dict = field(compare=False, hash=False, repr=False)

    @property
    def path(self) -> Path:
        return datasets.resolve(self.label, base=datasets.REPO)


# ---------------------------------------------------------------------------- what the lists name

def items(group: str) -> list[Item]:
    """Every file of one of :data:`BUILD_GROUPS`, as its list names it."""
    if group == PICTURES:
        rows = [(r, r["file"], r["how"], r["address"]) for r in _list(picturelist.LIST)]
    elif group == MAPS:
        rows = [(r, r["file"], r["how"], r["address"]) for r in _list(LIST)]
        # A file inside an archive comes after the archive.
        rows.sort(key=lambda found: found[2] == MEMBER)
    else:
        rows = [(r, f"data/{Path(index).parent.as_posix()}/{r['file']}", "url", r["mp3"])
                for index in RECORDING_INDEXES for r in _list(f"mirrors/{index}") if r[NEEDED] == BUILD]
    return [Item(group, label, how, address, int(row["bytes"]), row["sha256"], row)
            for row, label, how, address in rows]


def _list(name: str) -> list[dict]:
    path = datasets.tables(name)
    if not path.exists():
        raise SystemExit(f"{path} is missing: check out the data repository beside this one, at the commit data.lock pins")
    return read_table(path)[1]


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def is_file(path: Path, item: Item) -> bool:
    """Whether ``path`` holds the listed bytes."""
    return path.is_file() and path.stat().st_size == item.bytes and sha256_of(path) == item.sha256


def state(item: Item, verify: bool = False) -> str:
    """Whether the file is in place. A map file is taken by its size unless ``verify``: every file this command puts in
    place was hashed on the way, and hashing 69 GB takes minutes."""
    path = item.path
    if not path.is_file():
        return ABSENT
    if item.group == MAPS and not verify:
        return HAVE if path.stat().st_size == item.bytes else DIFFERS
    return HAVE if is_file(path, item) else DIFFERS


# ---------------------------------------------------------------------------- putting a file in place

def _part(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    return path.with_name(path.name + ".part")


def _place(part: Path, path: Path) -> None:
    """Moved in over whatever is there. A sync client or a virus scanner may hold a new file for a moment."""
    for wait in (1, 3, 10, None):
        try:
            part.replace(path)
            return
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


def _keep(data: bytes, item: Item) -> None:
    got = hashlib.sha256(data).hexdigest()
    if got != item.sha256:
        raise NotFetched(f"came out as {len(data):,} bytes with the hash {got[:16]}, not the listed ones")
    part = _part(item.path)
    part.write_bytes(data)
    _place(part, item.path)


def copied(source: Path, item: Item) -> bool:
    """Copy ``source`` into place where it holds the listed bytes."""
    if not is_file(source, item):
        return False
    part = _part(item.path)
    shutil.copyfile(source, part)
    _place(part, item.path)
    return True


class Folder:
    """The files of the folders a person named with ``--from``, found by size and then by hash."""

    def __init__(self, folders: Iterable[Path]) -> None:
        self.by_size: dict[int, list[Path]] = collections.defaultdict(list)
        for folder in folders:
            if not folder.is_dir():
                raise SystemExit(f"--from {folder}: no such folder")
            for path in folder.rglob("*"):
                if path.is_file():
                    self.by_size[path.stat().st_size].append(path)

    def take(self, item: Item) -> bool:
        # A file of its own name first: many small files share a size.
        found = sorted(self.by_size.get(item.bytes, ()), key=lambda path: path.name != item.path.name)
        return any(copied(path, item) for path in found)


# ---------------------------------------------------------------------------- the network

class Net:
    """Downloads by address, through the project's polite client, remembering the hosts that turned it away."""

    def __init__(self, hosts: government.Hosts | None = None, versions: Callable | None = None) -> None:
        self.hosts = hosts or government.Hosts(log=say)
        self.hosts.delays.setdefault(WIKIMEDIA, WIKIMEDIA_DELAY)
        self.hosts.max_refusals = pace.MAX_REFUSALS
        self.versions = versions or picturelist.wiki_versions
        self.no_versions = ""                          # why the files' histories are not asked for
        self.refused: dict[str, str] = {}

    def _open(self, url: str):
        origin = self.hosts.origin(url)
        if origin in self.refused:
            raise HostRefuses(self.refused[origin])
        try:
            response = self.hosts.get(url, headers={"Accept-Encoding": "identity"}, stream=True)
        except government.RobotsRefused as exc:
            rules = self.hosts.robots.get(origin)
            if rules and rules.unread in {f"HTTP {status}" for status in pace.REFUSALS}:
                self.refused[origin] = f"{origin}/robots.txt was not read ({rules.unread}): not asked again in this run"
                raise HostRefuses(self.refused[origin]) from exc
            raise NotFetched(str(exc)) from exc
        except government.GovernmentProblem as exc:
            if origin in self.hosts.unreachable:
                self.refused[origin] = str(exc)
                raise HostRefuses(str(exc)) from exc
            raise NotFetched(str(exc)) from exc
        except Exception as exc:                       # noqa: BLE001 - requests' own errors, already retried
            raise NotFetched(f"{type(exc).__name__}: {str(exc)[:160]}") from exc
        if response.status_code in REFUSALS:
            response.close()
            self.refused[origin] = f"{pace.answered(origin, response)}: not asked again in this run"
            raise HostRefuses(self.refused[origin])
        if response.status_code != 200:
            response.close()
            raise NotFetched(f"the address answers {response.status_code}")
        return response

    def to_file(self, url: str, part: Path, expected: int | None = None) -> str:
        """``url`` written to ``part``; its sha256. A body that says it has another size than ``expected`` is not
        downloaded."""
        for attempt in range(TRIES):
            response = self._open(url)
            try:
                length = response.headers.get("Content-Length", "")
                if expected is not None and length.isdigit() and int(length) != expected \
                        and not response.headers.get("Content-Encoding"):
                    raise NotFetched(f"the address serves another version: {int(length):,} bytes, "
                                     f"not the listed {expected:,}")
                digest = hashlib.sha256()
                with part.open("wb") as handle:
                    for chunk in response.iter_content(CHUNK):
                        handle.write(chunk)
                        digest.update(chunk)
                return digest.hexdigest()
            except NotFetched:
                raise
            except Exception as exc:                   # noqa: BLE001 - the body was cut off
                if attempt == TRIES - 1:
                    raise NotFetched(f"cut off {TRIES} times: {type(exc).__name__}") from exc
            finally:
                response.close()
        raise AssertionError("unreachable")

    def download(self, url: str, item: Item) -> None:
        part = _part(item.path)
        try:
            got = self.to_file(url, part, item.bytes)
            if got != item.sha256:
                raise NotFetched(f"the address serves another version: its hash is {got[:16]}")
            _place(part, item.path)
        finally:
            part.unlink(missing_ok=True)

    def earlier_version(self, item: Item) -> str | None:
        """The address of the listed ``version`` of a Wikimedia file, from the file's history."""
        page = picturelist.wiki_file(item.row.get("source", ""))
        if not page or not item.row.get("version"):
            return None
        if self.no_versions:
            raise HostRefuses(self.no_versions)
        try:
            # A hash no version has makes the lookup read the whole history.
            found = self.versions({page: {"-"}})
        except pace.ServerStop as stop:                # the wiki alone is left: other hosts are still asked
            self.no_versions = str(stop)
            raise HostRefuses(self.no_versions) from stop
        for info in found.get(page, {}).values():
            if info["version"] == item.row["version"] and info["address"] != item.address:
                return info["address"]
        return None


class Originals:
    """The pictures the cut-outs are cut from, each downloaded once. They are kept nowhere."""

    def __init__(self, net: Net, folder: Path) -> None:
        self.net, self.folder, self.held = net, folder, {}

    def __call__(self, address: str) -> Path:
        if address not in self.held:
            path = self.folder / f"original-{len(self.held)}.part"
            path.parent.mkdir(parents=True, exist_ok=True)
            self.net.to_file(address, path)
            self.held[address] = path
        return self.held[address]

    def close(self) -> None:
        for path in self.held.values():
            path.unlink(missing_ok=True)


# ---------------------------------------------------------------------------- one file

def get(item: Item, net: Net, originals: Originals) -> None:
    """Put one listed file in place, or say why not (:class:`NotFetched`)."""
    if item.how == HAND:
        raise NotFetched(f"a person downloads it, from {item.address}: then run again with --from and the folder it "
                         "is in")
    if item.how == picturelist.OURS:
        if not copied(datasets.tables(item.address), item):
            raise NotFetched(f"the data checkout's {item.address} is not the listed file")
    elif item.how == MEMBER:
        _unpack(item)
    elif item.how in picturelist.CUTS:
        box = tuple(int(v) for v in item.row["box"].split(","))
        address, page = picturelist.split_page(item.address)
        try:
            data = picturelist.cut(originals(address), box, item.how, page)
        except OSError as exc:
            raise NotFetched(f"no picture at the address: {exc}") from exc
        _keep(data, item)
    else:
        try:
            net.download(item.address, item)
        except HostRefuses:
            raise
        except NotFetched as exc:
            if item.group == RECORDINGS:
                raise NotFetched(f"{exc}. Commons keeps no earlier transcode, so only a copy of the listed file will do: "
                                 "run again with --from and the folder it is in") from exc
            if _robots(exc):
                raise _by_hand(item, exc) from exc
            earlier = net.earlier_version(item)
            if not earlier:
                raise exc
            try:
                net.download(earlier, item)
            except HostRefuses:
                raise
            except NotFetched as refused:
                raise (_by_hand(item, refused) if _robots(refused) else refused) from refused


def _robots(exc: NotFetched) -> bool:
    return isinstance(exc.__cause__, government.RobotsRefused)


def _by_hand(item: Item, refused: NotFetched) -> NotFetched:
    """A listed version that robots.txt keeps from tools: Commons keeps a replaced file's earlier versions in a folder
    closed to them. A person may still download it, from the file's page."""
    return NotFetched(f"a person downloads it: {refused}. The listed version, of {item.row.get('version') or '?'}, is in "
                      f"the history of {item.row.get('source') or item.address}; then run again with --from and the "
                      "folder it is in")


def _unpack(item: Item) -> None:
    archive = datasets.resolve(item.address, base=datasets.REPO)
    if not archive.is_file():
        raise NotFetched(f"it is inside {item.address}, which is missing")
    part = _part(item.path)
    try:
        with zipfile.ZipFile(archive) as held, held.open(item.row["member"]) as source, part.open("wb") as target:
            shutil.copyfileobj(source, target, CHUNK)
        if sha256_of(part) != item.sha256:
            raise NotFetched(f"{item.row['member']} in {item.address} is not the listed file")
        _place(part, item.path)
    except (KeyError, zipfile.BadZipFile) as exc:
        raise NotFetched(f"{item.address}: {exc}") from exc
    finally:
        part.unlink(missing_ok=True)


# ---------------------------------------------------------------------------- the attribution tables

def write_attribution(items: Iterable[Item]) -> list[Path]:
    """Each folder's ``sources.tsv``, with the list's row for every file in place as listed. Rows of other files stay.
    A git checkout of the pictures is left alone: it carries its own."""
    rows: dict[Path, dict[str, dict]] = collections.defaultdict(dict)
    columns: dict[Path, list[str]] = {}
    for item in items:
        folder = item.path.parent
        if item.group == PICTURES:
            if (datasets.media_root() / ".git").exists():
                continue
            kept = ["file", "source", "licence", "credit", "note", "keyline"]
        else:
            kept = [c for c in item.row if c != NEEDED]
        rows[folder][item.path.name] = {**{c: item.row.get(c, "") for c in kept}, "file": item.path.name}
        columns[folder] = kept
    written = []
    for folder, new in rows.items():
        path = folder / "sources.tsv"
        header, old = read_table(path) if path.exists() else (columns[folder], [])
        merged = {row["file"]: row for row in old if row.get("file")}
        before = dict(merged)
        merged.update({name: {**merged.get(name, {}), **row} for name, row in new.items()})
        if merged != before:
            text = render(header, [merged[name] for name in sorted(merged)])
            safewrite.write_text(path, text, encoding="utf-8-sig", newline="\n")
            written.append(path)
    return written


# ---------------------------------------------------------------------------- the cited pages

@dataclass(frozen=True)
class Page:
    sha: str                                    # the first sixteen digits: what a `web:` cite names
    url: str
    ask: str                                    # the address asked, where it is another one
    index: str
    row: dict = field(compare=False, hash=False, repr=False)


def cited_pages() -> list[Page]:
    """Every page a table cites by its hash, once each."""
    from . import hotw

    out: dict[str, Page] = {}
    for index, column in PAGE_INDEXES:
        if not datasets.tables("mirrors", index).exists():
            continue
        for row in _list(f"mirrors/{index}"):
            sha = (row.get(column) or "")[:government.SHA_DIGITS]
            if row[NEEDED] == CITED and sha and sha not in out:
                ask = hotw.api_url(row.get("requested") or row["title"]) if index.startswith(HOTW) else row["url"]
                out[sha] = Page(sha, row["url"], ask, index, row)
    return list(out.values())


def held_pages() -> set[str]:
    """The hash of every page stored on this disk, whichever store it is in."""
    out = set()
    for store in {Path(index).parts[0] for index, _column in PAGE_INDEXES}:
        for path in datasets.path(store).rglob("*"):
            if path.suffix in PAGE_SUFFIXES and path.is_file():
                out.add(sha256_of(path)[:government.SHA_DIGITS])
    return out


def host_of(page: Page) -> str:
    return urlsplit(page.ask).netloc


def spread(pages: Iterable[Page]) -> Iterator[Page]:
    """The pages of the hosts in turn: the first so many are a sample of them all."""
    by_host: dict[str, collections.deque] = collections.defaultdict(collections.deque)
    for page in pages:
        by_host[host_of(page)].append(page)
    while by_host:
        for host in list(by_host):
            yield by_host[host].popleft()
            if not by_host[host]:
                del by_host[host]


def get_page(page: Page, net: Net, lock: threading.Lock) -> None:
    """Store a cited page in ``data/web/`` as `src.snapshot` does, if the address still serves the cited bytes."""
    from . import snapshot

    response = net._open(page.ask)
    try:
        raw = response.content
    except Exception as exc:                           # noqa: BLE001 - the body was cut off
        raise NotFetched(f"cut off: {type(exc).__name__}") from exc
    finally:
        response.close()
    got = hashlib.sha256(raw).hexdigest()[:government.SHA_DIGITS]
    if got != page.sha:
        raise NotFetched("the address does not give the bytes that were read: the page has changed, or is made anew for each visit")
    kind = str(response.headers.get("Content-Type", "")).split(";")[0].strip().lower()
    charset = response.encoding if "charset" in str(response.headers.get("Content-Type", "")).lower() else None
    try:
        if page.index.startswith(HOTW):
            text = snapshot.html_text(json.loads(raw)["parse"]["text"].encode("utf-8"), "utf-8")
        else:
            text = snapshot.page_text(raw, kind, charset, page.url)
    except (snapshot.SnapshotError, KeyError, ValueError):
        text = ("", "")                                # a scan: the bytes are what the cite names
    with lock:                                         # the store's index is one file
        snapshot.store_raw(raw, page.url, getattr(response, "url", page.ask), kind, charset,
                           page.row.get("scope", ""), page.row.get("why", ""), root=datasets.path("web"), read=text)


def wiki_missing() -> list[dict]:
    from . import wikipedia

    return [r for r in wikipedia.cite_report(datasets.path("wikipedia")) if r["state"] in ("missing", "no page")]


def get_wiki(limit: int | None) -> list[dict]:
    """Every cited revision not stored, by its id; the missing rows of those the wiki would not give."""
    from . import wikipedia

    try:
        got = wikipedia.fetch_revisions(datasets.path("wikipedia"), limit=limit)
    except pace.ServerStop as stop:                    # what is missing is still listed
        return [_missing_row(CITED, "wiki:", str(stop), "wiki")]
    say(f"cited revisions: {len(got['stored']):,} stored, {len(got['refused']):,} refused, {got['waiting']:,} waiting")
    return [_missing_row(CITED, cite, reason, "wiki") for cite, reason in got["refused"]]


# ---------------------------------------------------------------------------- the run

def say(text: str) -> None:
    print(text, flush=True)


def _missing_row(group: str, file: str, reason: str, how: str, **more) -> dict:
    return {**{c: "" for c in MISSING_COLUMNS}, "group": group, "file": file, "reason": " ".join(reason.split()),
            "how": how, **more}


def missing_row(item: Item, reason: str) -> dict:
    return _missing_row(item.group, item.label, reason, item.how, address=item.address, bytes=str(item.bytes),
                        sha256=item.sha256, licence=item.row.get("licence", ""), dataset=item.row.get("dataset", ""))


def size(count: int) -> str:
    return f"{count / 1e9:,.1f} GB" if count >= 1e9 else f"{count / 1e6:,.1f} MB"


def plan(verify: bool = False) -> int:
    """What is missing of each group, and how it is got. Asks nothing of any host."""
    absent = 0
    for group in BUILD_GROUPS:
        listed = items(group)
        states = {item: state(item, verify) for item in listed}
        want = [i for i in listed if states[i] == ABSENT]
        differs = [i for i in listed if states[i] == DIFFERS]
        absent += len(want) + len(differs)
        say(f"{group:11} {len(listed):6,} files, {size(sum(i.bytes for i in listed)):>9}: "
            f"{len(want):,} missing ({size(sum(i.bytes for i in want))})"
            + (f", {len(differs):,} with another hash than the list's" if differs else ""))
        for item in want:
            if item.how == HAND:
                say(f"            by hand: {item.path.name} ({size(item.bytes)}, {item.row['licence']}) from {item.address}")
    pages, wiki, held = cited_pages(), wiki_missing(), held_pages()
    say(f"{CITED:11} {len(pages):6,} pages: {sum(p.sha not in held for p in pages):,} missing; "
        f"{len(wiki):,} cited wiki revisions missing. No build reads them")
    say("\nName the groups to fetch: " + " ".join(f"--{g}" for g in GROUPS) + ", or --all for what a build reads.")
    return 1 if absent else 0


def warn_maps() -> int:
    """Said before a build: how many of the listed map files are not there. Some cards need none of them, so the build
    goes on, and a card that needs one is reported with the file it misses."""
    listed = items(MAPS)
    lacking = [item for item in listed if state(item) != HAVE]
    if lacking:
        print(f"{len(lacking):,} of the {len(listed):,} listed map files are missing or another version, as {lacking[0].label}: "
              "`uv run python -m src.fetch` says how to get them", file=sys.stderr)
    return len(lacking)


def enough_room(items: Iterable[Item]) -> None:
    need: dict[Path, int] = collections.defaultdict(int)
    for item in items:
        home = next(p for p in item.path.parents if p.exists())
        need[Path(home.anchor)] += item.bytes
    for drive, count in need.items():
        free = shutil.disk_usage(drive).free
        if count > free:
            raise SystemExit(f"{size(count)} to fetch and {size(free)} free on {drive}: nothing was fetched")


def fetch_group(group: str, net: Net, folder: Folder, replace: bool = False, verify: bool = False,
                limit: int | None = None) -> list[dict]:
    """Fetch what is missing of one group; the rows of what still is."""
    listed = items(group)
    missing, todo, have = [], [], []
    for item in listed:
        found = state(item, verify)
        if found == HAVE:
            have.append(item)
        elif found == ABSENT or replace:
            todo.append(item)
        else:
            missing.append(missing_row(item, "the file in place has another hash; --replace fetches the listed one"))
    enough_room(i for i in todo if i.how not in (HAND, MEMBER))
    say(f"{group}: {len(have):,} in place, {len(todo):,} to get ({size(sum(i.bytes for i in todo))})")
    originals = Originals(net, datasets.media_root())
    done = asked = 0
    try:
        for item in todo:
            try:
                if not folder.take(item):
                    if limit is not None and asked >= limit:
                        raise NotFetched(f"not asked for: --limit {limit}")
                    asked += 1
                    get(item, net, originals)
                have.append(item)
                done += 1
                if done % 100 == 0 or item.bytes > 100e6:
                    say(f"  {done:,} of {len(todo):,}: {item.label}")
            except NotFetched as exc:
                missing.append(missing_row(item, str(exc)))
    finally:
        originals.close()
        # A stopped run's files get their rows too.
        written = write_attribution(have) if group != MAPS else stamp_overture(have, listed)
        for path in written:
            say(f"  wrote {path}")
    say(f"{group}: {done:,} put in place, {len(missing):,} missing")
    return missing


#: An Overture type's folder, in the datasets: its release and type.
OVERTURE_TYPE = re.compile(r"data/overture/release/([^/]+)/theme=base/type=([a-z_]+)/[^/]+$")


def stamp_overture(have: Iterable[Item], listed: Iterable[Item]) -> list[Path]:
    """The stamp a build asks of an Overture `base` type (`wif_map.readers.check_overture_base`), once every listed file
    of it is in place at its listed hash. A pull writes it after a whole type is mirrored; here the list stands for
    the type, so the stamp says it was checked against the list. A stamp already there is left as it is."""
    from wif_map.readers import OVERTURE_STAMP

    def by_type(of: Iterable[Item]) -> dict[tuple[str, str], set[str]]:
        out: dict[tuple[str, str], set[str]] = collections.defaultdict(set)
        for item in of:
            if found := OVERTURE_TYPE.match(item.label):
                out[found.groups()].add(item.label)
        return out

    wanted, held, written = by_type(listed), by_type(have), []
    for (release, kind), labels in sorted(wanted.items()):
        if held.get((release, kind)) != labels:
            continue
        folder = datasets.path("overture", "release", release)
        if any(kind in p.name.split("-") for p in folder.glob(f"{OVERTURE_STAMP}-base-*")):
            continue
        stamp = folder / f"{OVERTURE_STAMP}-base-{kind}"
        stamp.write_text(f"{len(labels)} files of release {release}'s base theme, type {kind}, each at the size and "
                         f"SHA-256 assets/notes/{LIST} lists (src/fetch.py)\n", encoding="utf-8")
        written.append(stamp)
    return written


def fetch_cited(net: Callable[[], Net], limit: int | None = None) -> list[dict]:
    """Ask for every cited page not held. Each host has a worker of its own, so it still gets one request at a time, and
    one that does not answer holds up nobody else."""
    held = held_pages()
    pages = [page for page in cited_pages() if page.sha not in held]
    asked = list(spread(pages))[:limit]
    missing = [_page_missing(page, f"not asked for: --limit {limit}") for page in pages if page not in set(asked)]
    by_host: dict[str, list[Page]] = collections.defaultdict(list)
    for page in asked:
        by_host[host_of(page)].append(page)
    say(f"{CITED}: {len(asked):,} pages to ask for, of {len(by_host):,} hosts")
    lock, stop, done = threading.Lock(), threading.Event(), collections.Counter()

    def work(mine: list[Page]) -> None:
        client = net()
        for page in mine:
            if stop.is_set():
                return
            reason = ""
            try:
                get_page(page, client, lock)
            except NotFetched as exc:
                reason = str(exc)
            with lock:
                done["stored" if not reason else "missing"] += 1
                if reason:
                    missing.append(_page_missing(page, reason))
                if done.total() % 100 == 0:
                    say(f"  {done.total():,} of {len(asked):,}: {done['stored']:,} stored")

    with ThreadPoolExecutor(HOSTS_AT_ONCE) as pool:
        # The host with the most pages first: it takes the longest.
        running = [pool.submit(work, mine) for mine in sorted(by_host.values(), key=len, reverse=True)]
        try:
            for job in running:
                job.result()
        except BaseException:
            stop.set()
            pool.shutdown(cancel_futures=True)
            raise
    say(f"{CITED}: {done['stored']:,} pages stored, {len(missing):,} missing")
    return missing + get_wiki(limit)


def _page_missing(page: Page, reason: str) -> dict:
    return _missing_row(CITED, f"web:{page.sha}", reason, "url", address=page.url, sha256=page.sha)


def report(missing: list[dict], path: Path) -> None:
    """The list of what is missing, written whole and summed up by reason."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(MISSING_COLUMNS, missing), encoding="utf-8", newline="\n")
    if not missing:
        say("Nothing is missing of what was asked for.")
        return
    say(f"\nMissing: {len(missing):,} files, listed in {path}")
    by = collections.Counter((row["group"], row["dataset"], row["reason"]) for row in missing)
    for (group, dataset, reason), count in by.most_common(20):
        say(f"  {count:6,}  {group}{f', {dataset}' if dataset else ''}: {reason}")
    if len(by) > 20:
        say(f"  ... and {len(by) - 20} more reasons in the list")


def main(argv: list[str] | None = None, net: Net | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.fetch", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pictures", action="store_true", help="every flag and emblem the cards use")
    ap.add_argument("--recordings", action="store_true", help="the pronunciations")
    ap.add_argument("--maps", action="store_true", help="the boundary datasets")
    ap.add_argument("--cited", action="store_true", help="the pages the tables cite; no build reads them")
    ap.add_argument("--all", action="store_true", help="the three groups a build reads")
    ap.add_argument("--from", dest="folders", type=Path, action="append", default=[], metavar="FOLDER",
                    help="take a listed file found here, by its size and hash, before asking its source")
    ap.add_argument("--replace", action="store_true", help="fetch a file again where the one in place is not the listed one")
    ap.add_argument("--verify", action="store_true", help="hash the map files in place too, not only compare their sizes")
    ap.add_argument("--limit", type=int, metavar="N", help="ask for at most N files of each group")
    ap.add_argument("--report", type=Path, default=Path("reports") / MISSING, help="where the list of missing files goes")
    args = ap.parse_args(argv)
    groups = [g for g in GROUPS if getattr(args, g) or (args.all and g in BUILD_GROUPS)]
    if not groups:
        return plan(args.verify)
    folder, missing = Folder(args.folders), []
    client = net or Net()
    try:
        for group in groups:
            if group == CITED:
                missing += fetch_cited(lambda: net or Net(government.Hosts(backoff=PAGE_BACKOFF, log=lambda _text: None)),
                                       args.limit)
            else:
                missing += fetch_group(group, client, folder, args.replace, args.verify, args.limit)
    except KeyboardInterrupt:
        say("\nStopped. What was fetched is in place; run the command again for the rest.")
        return 130
    report(missing, args.report)
    return 1 if missing else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
