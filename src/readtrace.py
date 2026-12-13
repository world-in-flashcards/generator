"""Which files a run reads: a trace of every file opened under the project's roots, by every process of the run.

The fetcher's lists are made from what a build actually reads (ruled 2026-12-11 by Jens Nordmark (@nordmarj)), and this
measures it::

    uv run python -m src.readtrace run --out DIR -- uv run geo-deck --config config.toml --eez data/boundaries/...
    uv run python -m src.readtrace summary --out DIR

**Every deck build traces itself** (ruled 2026-12-12 by Jens Nordmark (@nordmarj)): :func:`start` does in a running
process, and in the workers it starts, what ``run`` does for a command. The build's reads are in ``reports/reads/``.

``run`` starts the command with a ``sitecustomize`` on ``PYTHONPATH``, so every Python process of the run - the main
one and each worker - calls :func:`install` before anything else. That records, once per process and path:

- every ``open`` the interpreter audits (``open``, ``os.open``, ``io.open``): a read, or a write by its mode or flags;
- a directory listed (``os.listdir``, ``os.scandir``, ``glob.glob``), a SQLite file connected, a file copied, renamed or
  removed, and any argument of a started subprocess that names a file under a root;
- the reads made inside C libraries, which open their files below Python and are never audited: every
  ``geopandas.read_file``/``read_parquet``, the ``pyogrio`` read calls, and the paths and globs a DuckDB query names
  in quotes (a glob is expanded, so every file it could read is listed).

Only paths under the roots in ``WIF_READTRACE_ROOTS`` are kept, minus those under ``WIF_READTRACE_SKIP`` (the virtual
environment). Each process writes its own ``<pid>.tsv`` in ``WIF_READTRACE_DIR``, a line per new path as it is seen,
so a worker that is killed loses nothing it already wrote. ``summary`` merges them into ``reads.tsv``.

A library reading a file by a route none of these sees would be missed; the proof that the lists are complete is not
this trace but a build from the fetched files alone.
"""
from __future__ import annotations

import argparse
import functools
import glob as _glob
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

DIR_ENV = "WIF_READTRACE_DIR"
ROOTS_ENV = "WIF_READTRACE_ROOTS"
SKIP_ENV = "WIF_READTRACE_SKIP"
COLUMNS = ("kind", "path", "via")
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
_PREFIXES = ("zip://", "/vsizip/", "/vsigzip/", "/vsitar/")
_QUOTED = re.compile(r"'([^']+)'")
# This repository's own code and environment: read by every run, never data.
CODE_FOLDERS = (".venv", ".git", "src", "tests")

_state: dict = {}


def _norm(value) -> str | None:
    if isinstance(value, int) or value is None:
        return None
    try:
        text = os.fsdecode(os.fspath(value))
    except TypeError:
        return None
    for prefix in _PREFIXES:
        if text.startswith(prefix):
            text = text[len(prefix):]
    text = text.split("!", 1)[0]          # zip://archive.zip!member reads the archive
    if not text or "://" in text:
        return None
    return os.path.normcase(os.path.abspath(text))


def _inside(path: str) -> bool:
    if any(path == s or path.startswith(s + os.sep) for s in _state["skip"]):
        return False
    return any(path == r or path.startswith(r + os.sep) for r in _state["roots"])


def _note(kind: str, value, via: str) -> None:
    path = _norm(value)
    if path is None or not _inside(path):
        return
    key = (kind, path)
    with _state["lock"]:
        if key in _state["seen"]:
            return
        _state["seen"].add(key)
        _state["log"].write(f"{kind}\t{path}\t{via}\n")
        _state["log"].flush()


def _guarded(fn):
    """Run ``fn`` with the trace's own file work hidden from itself; a trace must never change the run it watches."""
    @functools.wraps(fn)
    def wrapper(*args):
        if not _state or getattr(_state["guard"], "on", False):
            return None
        _state["guard"].on = True
        try:
            return fn(*args)
        except Exception:          # noqa: BLE001
            return None
        finally:
            _state["guard"].on = False
    return wrapper


@_guarded
def record(kind: str, value, via: str) -> None:
    """Note one path, if it is under a root and new for this process."""
    _note(kind, value, via)


def _open_kind(mode, flags) -> str:
    if isinstance(mode, str):
        return "write" if any(c in mode for c in "wax+") else "read"
    if isinstance(flags, int) and flags & _WRITE_FLAGS:
        return "write"
    return "read"


@_guarded
def _hook(event: str, args: tuple) -> None:
    if event == "open":
        _note(_open_kind(args[1] if len(args) > 1 else None, args[2] if len(args) > 2 else None), args[0], "open")
    elif event in ("os.listdir", "os.scandir"):
        _note("list", args[0] if args and args[0] is not None else ".", event)
    elif event == "glob.glob":
        for hit in _expand(args[0]):
            _note("read", hit, "glob")
    elif event == "sqlite3.connect":
        _note("read", args[0], event)
    elif event in ("shutil.copyfile", "shutil.copytree"):
        _note("read", args[0], event)
        _note("write", args[1], event)
    elif event in ("os.rename", "os.replace"):
        _note("write", args[0], event)
        _note("write", args[1], event)
    elif event in ("os.remove", "os.rmdir", "os.mkdir"):
        _note("write", args[0], event)
    elif event == "subprocess.Popen":
        for arg in (args[1] or ()) if len(args) > 1 else ():
            _note("read", arg, "subprocess")


def _expand(pattern) -> list:
    try:
        text = os.fsdecode(os.fspath(pattern))
    except TypeError:
        return []
    if not any(c in text for c in "*?["):
        return [text]
    return _glob.glob(text, recursive=True)   # called under the guard: this listing is ours, not the run's


def _logged(fn, via: str):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        target = args[0] if args else kwargs.get("path_or_buffer", kwargs.get("filename", kwargs.get("path")))
        _note_all(target, via)
        return fn(*args, **kwargs)
    return wrapper


@_guarded
def _note_all(target, via: str) -> None:
    """Note every file a path or glob names."""
    if isinstance(target, (str, os.PathLike)):
        for hit in _expand(target):
            _note("read", hit, via)


def _sql_paths(sql) -> None:
    if not isinstance(sql, str):
        return
    for quoted in _QUOTED.findall(sql):
        if os.sep in quoted or "/" in quoted:
            _note_all(quoted, "duckdb")


class _Connection:
    """A DuckDB connection that notes the files each statement names, and is otherwise the connection itself."""

    def __init__(self, con):
        object.__setattr__(self, "_con", con)

    def execute(self, sql, *args, **kwargs):
        _sql_paths(sql)
        return self._con.execute(sql, *args, **kwargs)

    def sql(self, sql, *args, **kwargs):
        _sql_paths(sql)
        return self._con.sql(sql, *args, **kwargs)

    query = sql

    def __enter__(self):
        self._con.__enter__()
        return self

    def __exit__(self, *exc):
        return self._con.__exit__(*exc)

    def __getattr__(self, name):
        return getattr(self._con, name)


def _patch_libraries() -> None:
    try:
        import pyogrio
        for name in ("read_dataframe", "read_arrow", "open_arrow", "read_info", "list_layers", "read_bounds"):
            if hasattr(pyogrio, name):
                setattr(pyogrio, name, _logged(getattr(pyogrio, name), f"pyogrio.{name}"))
    except Exception:          # noqa: BLE001
        pass
    try:
        import geopandas
        for name in ("read_file", "read_parquet", "read_feather"):
            if hasattr(geopandas, name):
                setattr(geopandas, name, _logged(getattr(geopandas, name), f"geopandas.{name}"))
    except Exception:          # noqa: BLE001
        pass
    try:
        import duckdb
        connect = duckdb.connect

        @functools.wraps(connect)
        def traced_connect(*args, **kwargs):
            if args:
                record("read", args[0], "duckdb.connect")
            return _Connection(connect(*args, **kwargs))
        duckdb.connect = traced_connect
        for name in ("sql", "query", "execute"):
            fn = getattr(duckdb, name, None)
            if fn is not None:
                setattr(duckdb, name, (lambda f: functools.wraps(f)(lambda q, *a, **k: (_sql_paths(q), f(q, *a, **k))[1]))(fn))
    except Exception:          # noqa: BLE001
        pass


def install() -> None:
    """Start tracing this process, if ``WIF_READTRACE_DIR`` asks for it; a no-op otherwise."""
    out = os.environ.get(DIR_ENV)
    if not out or _state:
        return
    split = lambda v: [os.path.normcase(os.path.abspath(p)) for p in (v or "").split(os.pathsep) if p]
    Path(out).mkdir(parents=True, exist_ok=True)
    _state.update(roots=split(os.environ.get(ROOTS_ENV)), skip=split(os.environ.get(SKIP_ENV)),
                  seen=set(), lock=threading.Lock(), guard=threading.local(),
                  log=open(Path(out) / f"{os.getpid()}.tsv", "a", encoding="utf-8", newline="\n"))
    _patch_libraries()
    sys.addaudithook(_hook)


SITECUSTOMIZE = """\
# Written by src.readtrace: trace this process's reads (WIF_READTRACE_DIR), then defer to nothing else.
import sys
sys.path.insert(0, {repo!r})
try:
    from src import readtrace
    readtrace.install()
finally:
    sys.path.remove({repo!r})
"""


def _environment(out: Path, roots: list[Path], skip: list[Path]) -> dict[str, str]:
    """The variables that make a Python process started with them trace itself into ``out/logs``."""
    from . import datasets
    site = out / "site"
    site.mkdir(parents=True, exist_ok=True)
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE.format(repo=str(datasets.REPO)), encoding="utf-8")
    return {"PYTHONPATH": os.pathsep.join(p for p in (str(site), os.environ.get("PYTHONPATH", "")) if p),
            DIR_ENV: str(out / "logs"),
            ROOTS_ENV: os.pathsep.join(str(Path(r).resolve()) for r in roots),
            SKIP_ENV: os.pathsep.join(str(Path(s).resolve()) for s in skip)}


def run(out: Path, command: list[str], roots: list[Path], skip: list[Path]) -> int:
    """Run ``command`` with every Python process in it traced into ``out/logs``."""
    return subprocess.call(command, env={**os.environ, **_environment(Path(out).resolve(), roots, skip)})


def start(out: Path) -> Path | None:
    """Trace this process from here on, and every Python process it starts, into ``out``, emptied first; None where a
    trace already runs (the process was started by ``run``). An audit hook cannot be taken away, so only a command's
    own process calls this, never a library or a test."""
    if os.environ.get(DIR_ENV) or _state:
        return None
    out = Path(out).resolve()
    shutil.rmtree(out, ignore_errors=True)
    os.environ.update(_environment(out, default_roots(), default_skip(out)))
    install()
    return out


def default_roots() -> list[Path]:
    from . import datasets
    return [datasets.root(), datasets.tables_root(), datasets.media_root(), datasets.REPO]


def default_skip(out: Path) -> list[Path]:
    from . import datasets
    return [*(datasets.REPO / name for name in CODE_FOLDERS), Path(out).resolve()]


def summary(out: Path) -> Path:
    """Merge every process's log into ``reads.tsv``: one row per path and kind, labelled as the tables label a path,
    with the number of processes that touched it and the routes it was seen by."""
    from . import datasets
    rows: dict[tuple[str, str], dict] = {}
    for log in sorted((Path(out) / "logs").glob("*.tsv")):
        for line in log.read_text(encoding="utf-8").splitlines():
            kind, path, via = (line.split("\t") + ["", ""])[:3]
            row = rows.setdefault((kind, path), {"procs": 0, "via": set()})
            row["procs"] += 1
            row["via"].add(via)
    target = Path(out) / "reads.tsv"
    lines = ["kind\tlabel\tpath\tis_file\tbytes\tprocesses\tvia"]
    for (kind, path), row in sorted(rows.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        p = Path(path)
        is_file = p.is_file()
        lines.append("\t".join([kind, datasets.label(p), path, "1" if is_file else "0",
                                str(p.stat().st_size) if is_file else "", str(row["procs"]),
                                ",".join(sorted(row["via"]))]))
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="readtrace", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="mode", required=True)
    r = sub.add_parser("run", help="run a command with every Python process in it traced")
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--root", type=Path, action="append",
                   help="a root to trace (default: the datasets, tables and media roots and this repository)")
    r.add_argument("--skip", type=Path, action="append",
                   help="a folder never recorded (default: this repository's code folders and the trace's own)")
    r.add_argument("command", nargs=argparse.REMAINDER)
    s = sub.add_parser("summary", help="merge a run's logs into reads.tsv")
    s.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    if args.mode == "run":
        command = args.command[1:] if args.command[:1] == ["--"] else args.command
        if not command:
            ap.error("no command given")
        code = run(args.out, command, args.root or default_roots(),
                   args.skip or default_skip(args.out))
        print(f"exit {code}; logs in {Path(args.out) / 'logs'}")
        return code
    print(summary(args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
