"""The data commit a build uses (`src/datalock.py`; ruled 2026-11-23 by Jens Nordmark (@nordmarj): the data repo a
sibling checkout, pinned in `data.lock`)."""
import subprocess
import time

import pytest

from src import datalock, datasets
from src.deck import build_stamp


def test_the_lock_names_one_commit():
    assert datalock.parse("# a comment\n" + "a" * 40 + "\n") == "a" * 40
    assert datalock.parse("# only a comment\n") is None
    assert datalock.parse("not-a-sha\n") is None
    assert datalock.pinned() is not None, "data.lock pins no commit"


def test_a_state_names_its_problem():
    sha, other = "a" * 40, "b" * 40
    assert datalock.State(sha, sha, False).problem is None
    assert "pins" in datalock.State(sha, other, False).problem
    assert "uncommitted" in datalock.State(sha, sha, True).problem
    assert "no data commit" in datalock.State(None, sha, False).problem
    assert "no data checkout" in datalock.State(sha, None, False).problem


def test_a_build_off_the_pin_takes_the_build_time(tmp_path):
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True,
                       env={**__import__("os").environ, "GIT_COMMITTER_DATE": "2026-01-02T03:04:05Z",
                            "GIT_AUTHOR_DATE": "2026-01-02T03:04:05Z"})

    git("init", "-q")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    (tmp_path / "f.txt").write_text("a")
    git("add", "f.txt")
    git("commit", "-q", "-m", "one")
    sha = "a" * 40
    assert build_stamp(tmp_path, datalock.State(sha, sha, False)) == (1767323045, "the last commit's time")
    stamp, how = build_stamp(tmp_path, datalock.State(sha, "b" * 40, False))
    assert stamp >= int(time.time()) - 5 and "pins" in how


def _has_commit(rev: str) -> bool:
    return subprocess.run(["git", "cat-file", "-e", f"{rev}^{{commit}}"], cwd=datasets.REPO,
                          capture_output=True).returncode == 0


@pytest.mark.skipif(not _has_commit("eaf5854"), reason="the generator's history is not in this clone")
def test_a_past_revision_reads_its_own_lock():
    """`keys` reads a past table through the data commit a generator commit pins: each commit's own
    lock, and None for a commit from before the lock existed."""
    assert datalock.at(datasets.REPO, "eaf5854") == "bdacb6885b33b9d1f247a6f2682abdfd63a59328"
    assert datalock.at(datasets.REPO, "eaf5854", datalock.MEDIA_LOCK).startswith("cd19cfc")
    assert datalock.at(datasets.REPO, "3a70a07", datalock.MEDIA_LOCK) is None   # media.lock came later
    assert datalock.at(datasets.REPO, "5e24cb3") is None                        # the submodule's era
    assert datalock.SHA.match(datalock.at(datasets.REPO, "HEAD"))
