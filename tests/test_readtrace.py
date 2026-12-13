"""The read trace: every Python process of a run records the files it opens under the roots, and nothing else."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from src import readtrace

CHILD = """\
import os, sys, multiprocessing
from pathlib import Path

def work(path):
    Path(path).read_text()

if __name__ == "__main__":
    root, outside = Path(sys.argv[1]), Path(sys.argv[2])
    (root / "read.txt").read_text()
    (root / "made.txt").write_text("x")
    outside.read_text()
    os.listdir(root / "sub")
    import duckdb
    con = duckdb.connect()
    con.execute(f"SELECT * FROM read_csv('{(root / 'sub').as_posix()}/*.csv')").fetchall()
    with multiprocessing.get_context("spawn").Pool(1) as pool:
        pool.map(work, [str(root / "by_worker.txt")])
"""


def _rows(out: Path) -> set[tuple[str, str]]:
    rows = set()
    for log in (out / "logs").glob("*.tsv"):
        for line in log.read_text(encoding="utf-8").splitlines():
            kind, path, _via = line.split("\t")
            rows.add((kind, Path(path).name))
    return rows


def test_run_traces_every_process_under_the_roots_only(tmp_path):
    root = tmp_path / "root"
    (root / "sub").mkdir(parents=True)
    for name in ("read.txt", "by_worker.txt"):
        (root / name).write_text("x")
    (root / "sub" / "a.csv").write_text("n\n1\n")
    outside = tmp_path / "outside.txt"
    outside.write_text("x")
    script = tmp_path / "child.py"
    script.write_text(CHILD)
    out = tmp_path / "trace"

    code = readtrace.run(out, [sys.executable, str(script), str(root), str(outside)], [root], [])

    assert code == 0
    rows = _rows(out)
    assert ("read", "read.txt") in rows
    assert ("write", "made.txt") in rows
    assert ("list", "sub") in rows
    assert ("read", "a.csv") in rows                     # named by a DuckDB glob, read below Python
    assert ("read", "by_worker.txt") in rows             # a spawned worker is traced too
    assert not any(name == "outside.txt" for _kind, name in rows)
    assert len(list((out / "logs").glob("*.tsv"))) >= 2


def test_summary_merges_processes(tmp_path):
    out = tmp_path / "trace"
    (out / "logs").mkdir(parents=True)
    target = tmp_path / "f.txt"
    target.write_text("abc")
    for pid in (1, 2):
        (out / "logs" / f"{pid}.tsv").write_text(f"read\t{target}\topen\n", encoding="utf-8")

    lines = readtrace.summary(out).read_text(encoding="utf-8").splitlines()

    assert len(lines) == 2
    kind, _label, path, is_file, size, procs, via = lines[1].split("\t")
    assert (kind, path, is_file, size, procs, via) == ("read", str(target), "1", "3", "2", "open")


def test_no_trace_without_the_environment(monkeypatch):
    monkeypatch.delenv(readtrace.DIR_ENV, raising=False)
    readtrace.install()
    assert readtrace._state == {}


def test_a_running_process_traces_itself_and_its_workers(tmp_path):
    """What a deck build does: ``start`` in the process, and the workers it spawns after that follow."""
    script = tmp_path / "child.py"
    script.write_text("""\
import multiprocessing, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])

def work(path):
    Path(path).read_text()

if __name__ == "__main__":
    from src import datasets, readtrace
    out = readtrace.start(Path(sys.argv[2]))
    assert readtrace.start(Path(sys.argv[2])) is None          # one trace a process
    datasets.path("seen.txt").read_text()
    with multiprocessing.get_context("spawn").Pool(1) as pool:
        pool.map(work, [str(datasets.path("by_worker.txt"))])
    print(readtrace.summary(out))
""")
    data = tmp_path / "datasets"
    data.mkdir()
    for name in ("seen.txt", "by_worker.txt"):
        (data / name).write_text("x")
    env = {k: v for k, v in os.environ.items() if k not in (readtrace.DIR_ENV, "PYTHONPATH")}
    subprocess.run([sys.executable, str(script), str(Path(__file__).resolve().parent.parent),
                    str(tmp_path / "reads")], check=True, env={**env, "WIF_DATASETS": str(data)})
    labels = (tmp_path / "reads" / "reads.tsv").read_text(encoding="utf-8")
    assert "data/seen.txt" in labels and "data/by_worker.txt" in labels
