"""What a run of the suite must not lose while it runs: the tree it imported, and the console it started in.

A full run takes about half an hour, and its all-clear is only worth something if the code it tested is the code on
the disk and its child processes could start. Both failed in one run on 2026-12-08, and the two failures read as an
order dependence and a resource leak, which they were not:

- **The tree changed under the run.** A source file was edited twelve minutes in. The run kept testing the modules it
  had imported, while everything that reads a source file again read the new one: `inspect.getsource` cuts the file on
  the disk at the line numbers of the code in memory, so a test reading a function's source got another function's
  lines. `changed_sources` names the project's loaded modules whose file was written after the run began; a failing
  test's report lists them, and a run that ends with any is said to be untrustworthy and exits non-zero, a pass
  included.
- **The console went away.** The shell that started the run was killed, the test process lived on, and from then on no
  child process could start: Windows fails every console program started from a process whose console is gone with
  exit status 0xC0000142 (STATUS_DLL_INIT_FAILED), `git` and `python` alike. A run that had a console and has lost it
  is stopped before its next test, since nothing it reports after that is about the code.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
# The folders whose modules are the project's own: a module from anywhere else is not this tree's to change.
OWN = ("src", "tests")
# Taken when pytest loads this file, before it imports a test module or, through one, `src`.
STARTED = time.time()

CHANGED_TITLE = "the tree changed during the run"
CONSOLE_GONE = ("the console this run started in is gone, so no child process can start (Windows exit status "
                "0xC0000142): the shell that started the run was killed without it. Stopping; run the suite again.")


def changed_sources(started: float = STARTED, root: Path = ROOT, modules=None) -> list[str]:
    """The loaded modules of the project (`OWN`) whose file was written after ``started``, or is gone, as sorted
    paths under ``root``. Empty for a run whose code is still the tree's."""
    prefix = os.path.normcase(str(root)) + os.sep
    out = set()
    for module in list((sys.modules if modules is None else modules).values()):
        file = getattr(module, "__file__", None)
        if not file or not os.path.normcase(file).startswith(prefix):
            continue
        rel = Path(file[len(prefix):])
        if rel.parts[0] not in OWN or rel.suffix != ".py":
            continue
        try:
            changed = os.stat(file).st_mtime > started
        except OSError:
            changed = True
        if changed:
            out.add(rel.as_posix())
    return sorted(out)


def console_code_page() -> int:
    """The console's input code page, 0 where the process has no console (or is not on Windows)."""
    if sys.platform != "win32":
        return 0
    import ctypes

    return int(ctypes.windll.kernel32.GetConsoleCP())


def console_lost(had: bool, now: int) -> bool:
    """A run that started without a console never had one to lose."""
    return had and now == 0


HAD_CONSOLE = console_code_page() != 0


def pytest_runtest_setup(item):
    if console_lost(HAD_CONSOLE, console_code_page()):
        pytest.exit(CONSOLE_GONE)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if report.failed:
        changed = changed_sources()
        if changed:
            report.sections.append((CHANGED_TITLE, _changed_text(changed)))


def _changed_text(changed: list[str]) -> str:
    return ("Written after the run began, so the run tested the code it had imported and not the code on the disk:\n"
            + "\n".join(f"  {name}" for name in changed)
            + "\nNo result of this run can be trusted, a pass included. Run the suite again on a tree left alone.")


def pytest_sessionfinish(session, exitstatus):
    if changed_sources() and session.exitstatus == pytest.ExitCode.OK:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    changed = changed_sources()
    if changed:
        terminalreporter.section(CHANGED_TITLE, sep="=", red=True, bold=True)
        terminalreporter.line(_changed_text(changed), red=True)
