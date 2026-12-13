"""The two things a run of the suite checks about itself (`tests/conftest.py`): that the project's source files were
left alone while it ran, and that the console it started in is still there.

Both were seen on 2026-12-08, in a run whose two failures were neither test's fault: a source file edited twelve
minutes in, and a run whose shell had been killed without it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace

import pytest

import conftest


def _module(path: Path, mtime: float | None = None) -> SimpleNamespace:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x = 1\n", encoding="utf-8")
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return SimpleNamespace(__file__=str(path))


def test_a_loaded_module_written_after_the_run_began_is_named(tmp_path):
    started = 1_800_000_000.0
    modules = {
        "src.before": _module(tmp_path / "src" / "before.py", started - 60),
        "src.after": _module(tmp_path / "src" / "after.py", started + 60),
        "test_after": _module(tmp_path / "tests" / "test_after.py", started + 1),
        "src.gone": SimpleNamespace(__file__=str(tmp_path / "src" / "gone.py")),
        # Not the project's own: an installed package under the root, a module elsewhere, a built-in.
        "installed": _module(tmp_path / ".venv" / "Lib" / "installed.py", started + 60),
        "elsewhere": _module(tmp_path.parent / f"{tmp_path.name}-elsewhere" / "src" / "x.py", started + 60),
        "builtin": SimpleNamespace(),
        "namespace": SimpleNamespace(__file__=None),
    }
    assert conftest.changed_sources(started, tmp_path, modules) == ["src/after.py", "src/gone.py",
                                                                    "tests/test_after.py"]
    assert conftest.changed_sources(started + 3600, tmp_path, modules) == ["src/gone.py"]


def test_this_runs_own_tree_is_checked():
    # The real call, on the real modules: whatever it answers, it reads every loaded project file without failing,
    # and this file is one of those it looks at.
    assert "tests/test_run_guards.py" in conftest.changed_sources(started=0.0)
    assert conftest.ROOT == Path(__file__).resolve().parent.parent


def test_only_a_run_that_had_a_console_can_lose_it(monkeypatch):
    assert conftest.console_lost(True, 0)
    assert not conftest.console_lost(True, 850)
    assert not conftest.console_lost(False, 0)          # started without one: nothing to lose

    monkeypatch.setattr(conftest, "HAD_CONSOLE", True)
    monkeypatch.setattr(conftest, "console_code_page", lambda: 850)
    conftest.pytest_runtest_setup(None)
    monkeypatch.setattr(conftest, "console_code_page", lambda: 0)
    with pytest.raises(pytest.exit.Exception, match="0xC0000142"):
        conftest.pytest_runtest_setup(None)


RUN = textwrap.dedent('''
    import os
    import time
    from pathlib import Path

    from src import thing


    def test_passes():
        assert thing.VALUE == 1
        if os.environ.get("TOUCH_DURING_THE_RUN"):
            later = time.time() + 5
            os.utime(Path(thing.__file__), (later, later))
''')


def _run_a_suite(tmp_path: Path, touch: bool) -> subprocess.CompletedProcess:
    tree = tmp_path / ("touched" if touch else "left-alone")
    (tree / "src").mkdir(parents=True)
    (tree / "tests").mkdir()
    (tree / "src" / "__init__.py").write_text("", encoding="utf-8")
    (tree / "src" / "thing.py").write_text("VALUE = 1\n", encoding="utf-8")
    (tree / "tests" / "test_it.py").write_text(RUN, encoding="utf-8")
    shutil.copy(conftest.__file__, tree / "tests" / "conftest.py")
    env = {k: v for k, v in os.environ.items() if k != "TOUCH_DURING_THE_RUN"}
    if touch:
        env["TOUCH_DURING_THE_RUN"] = "1"
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], cwd=tree, env=env,
                          capture_output=True, text=True, encoding="utf-8", errors="replace")


def test_a_run_whose_tree_changed_does_not_end_as_an_all_clear(tmp_path):
    clean = _run_a_suite(tmp_path, touch=False)
    assert clean.returncode == 0, clean.stdout + clean.stderr
    assert "1 passed" in clean.stdout and conftest.CHANGED_TITLE not in clean.stdout

    touched = _run_a_suite(tmp_path, touch=True)
    assert "1 passed" in touched.stdout, touched.stdout + touched.stderr
    assert touched.returncode == 1
    assert conftest.CHANGED_TITLE in touched.stdout and "src/thing.py" in touched.stdout
