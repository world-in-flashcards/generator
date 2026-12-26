"""What a run that writes a shared store must have read first.

A tool that rewrites a store under `data/`, or a table, from a report another command made cannot tell a report that
is not there from one that knows nothing: read as empty, it takes out of the store every row it should have kept. The
same holds, card by card, for a report made before some cards were added. So such a run asks for its inputs here,
before it asks the network anything or opens a file to write, and is refused with :class:`ReportMissing`: the file, and
the command that makes it.

    path = inputs.require_file(path, "python -m src.pronunciation --pull")
    inputs.require_codes(path, held, codes, "geo-deck --config config.toml --wikidata")

An input that is there and deliberately empty is not refused by :func:`require_file`. The Wikidata report, which is
never empty, has its own readers over these (`wikidata.require_report`, `wikidata.require_records`).
"""

from __future__ import annotations

import sys
from collections.abc import Iterable
from pathlib import Path

#: How many codes a refusal names, and how many it repeats in the command that would fetch them.
SHOWN = 20


class ReportMissing(RuntimeError):
    """The report a run writes from is not there, or does not hold the regions the run asks for."""


def require_file(path: Path, command: str) -> Path:
    """``path``, or a refusal naming it and the ``command`` that makes it."""
    path = Path(path)
    if not path.is_file():
        raise ReportMissing(f"{path} is missing; write it with `{command}`")
    return path


def require_codes(path: Path, held: Iterable[str], codes: Iterable[str], command: str) -> None:
    """Refuse a run on ``codes`` some of which ``path`` does not hold, naming them and the ``command`` that, given
    codes, refreshes them. ``held`` is what the report answers for: its records, and the regions it was asked for and
    says have none."""
    held = set(held)
    missing = [code for code in dict.fromkeys(codes) if code not in held]
    if not missing:
        return
    from .notedata import country_of

    named = " ".join(missing[:SHOWN]) + (f" and {len(missing) - SHOWN} more" if len(missing) > SHOWN else "")
    # A country's code asks for every card under it.
    words = missing if len(missing) <= SHOWN else sorted({country_of(code) for code in missing})
    raise ReportMissing(f"{path} has no record for {len(missing)} of the regions asked for: {named}; refresh it with "
                        f"`{command} {' '.join(words)}`, or name the folder that holds a current one")


def refused(exc: ReportMissing) -> int:
    """Say why a command wrote nothing, and give its exit code."""
    print(f"refused, nothing written: {exc}", file=sys.stderr)
    return 2
