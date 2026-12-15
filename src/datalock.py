"""The data and media commits a build uses: the sibling repositories pinned in ``data.lock`` and ``media.lock``.

The tables live in their own repository, checked out beside this one (`src/datasets.py`: ``assets/notes/`` is a
name for its root). Each generator commit names the data commit it builds from in ``data.lock``, one line, so a
deck records exactly which tables made it - the guarantee the submodule gave from 2026-11-17 until it was dropped
(ruled 2026-11-23 by Jens Nordmark (@nordmarj): a sibling checkout found through ``local.toml``, pinned in a lock line
every build checks and stamps into the manifest).

The pictures live in the private repository `world-in-flashcards/media`, found the same way (``assets/media/`` and
``data/commons/`` ... are names for its folders) and pinned the same way in ``media.lock`` (ruled 2026-11-24 by Jens
Nordmark (@nordmarj): the full picture set "a sibling checkout found through `local.toml` and pinned in the lock, as the
tables are").

    uv run python -m src.datalock --status   # each pin, its checkout's commit, and whether they agree
    uv run python -m src.datalock --bump     # pin each checkout's current commit (after committing in it)

A bump is refused while the data repo's fetch lists are behind the mirrors' indexes, the tables or the pictures
(`src/fetchlist.py`, `src/picturelist.py`).

A table or picture edit is still two commits: one in the data or media repo, then the generator's, which bumps the
lock.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import datasets

LOCK = datasets.REPO / "data.lock"
MEDIA_LOCK = datasets.REPO / "media.lock"
SHA = re.compile(r"^[0-9a-f]{40}$")
HEADER = "# The data repo's commit this generator commit builds from (src/datalock.py). One line; bump with --bump.\n"
MEDIA_HEADER = ("# The media repo's commit this generator commit builds from (src/datalock.py). One line; bump with "
                "--bump.\n")


@dataclass(frozen=True)
class Checkout:
    """A sibling repository a build reads, and the lock file pinning it."""
    name: str                          # "data", "media"
    lock: Path
    header: str
    root: Callable[[], Path]


DATA = Checkout("data", LOCK, HEADER, datasets.tables_root)
MEDIA = Checkout("media", MEDIA_LOCK, MEDIA_HEADER, datasets.media_root)
CHECKOUTS = (DATA, MEDIA)


def parse(text: str) -> str | None:
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            return line if SHA.match(line) else None
    return None


def pinned(lock: Path = LOCK) -> str | None:
    try:
        return parse(lock.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def at(root: Path, rev: str, lock: Path = LOCK) -> str | None:
    """The commit the generator's ``rev`` pins in its ``lock`` (``data.lock`` by default), or None where it has none."""
    out = subprocess.run(["git", "show", f"{rev}:{lock.name}"], cwd=root, capture_output=True)
    return parse(out.stdout.decode("utf-8")) if out.returncode == 0 else None


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                          check=True).stdout.strip()


@dataclass(frozen=True)
class State:
    pinned: str | None
    head: str | None
    dirty: bool
    checkout: Checkout = field(default=DATA, compare=False)
    unlisted: str | None = None        # what a fetched folder lacks, where it is no git checkout

    @property
    def problem(self) -> str | None:
        """Why a build from this checkout would not be the pinned commit, or None where it is."""
        name, lock = self.checkout.name, self.checkout.lock.name
        if not self.pinned:
            return f"no {name} commit pinned in {lock}"
        if self.unlisted:
            return self.unlisted
        if not self.head:
            return f"no {name} checkout readable at {self.checkout.root()}"
        if self.head != self.pinned:
            return f"the {name} checkout is at {self.head[:7]}, {lock} pins {self.pinned[:7]}"
        if self.dirty:
            return f"the {name} checkout has uncommitted changes"
        return None


def state(checkout: Checkout = DATA) -> State:
    root = checkout.root()
    if checkout.name == MEDIA.name and root.is_dir() and not (root / ".git").exists():
        return fetched(checkout)
    try:
        head = _git(root, "rev-parse", "HEAD")
        dirty = bool(_git(root, "status", "--porcelain", "--untracked-files=no"))
    except (OSError, subprocess.CalledProcessError):
        head, dirty = None, False
    return State(pinned(checkout.lock), head, dirty, checkout)


def fetched(checkout: Checkout = MEDIA) -> State:
    """A picture folder `src.fetch` filled, which is no git checkout. It counts as the pinned commit where it holds every
    picture of the list with the listed hash (ruled 2026-12-14 by Jens Nordmark (@nordmarj)): the data commit that holds
    the list is pinned itself, so the same commits give the same deck for everybody."""
    from . import fetch

    pin = pinned(checkout.lock)
    wrong = sum(fetch.state(item) != fetch.HAVE for item in fetch.items(fetch.PICTURES))
    if wrong:
        return State(pin, None, False, checkout, f"{wrong:,} pictures in {checkout.root()} are missing or not the listed "
                                                 "ones (`uv run python -m src.fetch --pictures`)")
    return State(pin, pin, False, checkout)


def states() -> list[State]:
    """Every checkout's state, data first."""
    return [state(c) for c in CHECKOUTS]


def bump(checkout: Checkout = DATA) -> str:
    s = state(checkout)
    if not s.head:
        raise SystemExit(f"no {checkout.name} checkout readable at {checkout.root()}")
    if s.dirty:
        raise SystemExit(f"the {checkout.name} checkout has uncommitted changes: commit them in the {checkout.name} "
                         "repo first")
    checkout.lock.write_text(checkout.header + s.head + "\n", encoding="utf-8", newline="\n")
    return s.head


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="datalock", description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--status", action="store_true")
    g.add_argument("--bump", action="store_true")
    args = ap.parse_args(argv)
    if args.bump:
        # The fetch lists are pinned with the tables, so a pin behind them would publish lists no build agrees with
        # (ruled 2026-12-12 by Jens Nordmark (@nordmarj)). Sizes only: `fetchlist --check` hashes, before a release.
        from . import fetchlist, picturelist

        for tool in (picturelist, fetchlist):                  # the picture list first: its cites are the other's
            behind = tool.check(hash_files=False)
            if behind:
                for line in behind[:10]:
                    print(line, file=sys.stderr)
                raise SystemExit(f"{len(behind)} disagreement(s) between the fetch lists and the disk: "
                                 f"`python -m {tool.__name__} --update --apply`, commit the data repo, then bump")
        for checkout in CHECKOUTS:
            print(f"{checkout.lock.name}: {bump(checkout)}")
        return 0
    problems = 0
    for s in states():
        print(f"{s.checkout.name:<8} {s.checkout.root()}")
        print(f"  pinned   {s.pinned or '-'}")
        print(f"  checkout {s.head or '-'}{' (uncommitted changes)' if s.dirty else ''}")
        print(f"  state    {s.problem or 'agrees'}")
        problems += bool(s.problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
