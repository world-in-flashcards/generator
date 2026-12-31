"""How long a server asks to be left alone, and when a run stops asking it.

A 429 or a 503 may carry a `Retry-After`, in seconds or as an HTTP date. It is waited out in full and never cut
short: a pause longer than :data:`MAX_PAUSE_SECONDS`, or one that cannot be read, is not waited for at all, and the
run ends with a message instead (:class:`ServerStop`). :class:`Pace` keeps one pace for one server across a process.
"""

from __future__ import annotations

import math
import re
import threading
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

MAX_PAUSE_SECONDS = 120.0
BACKOFF_SECONDS = 10.0        # after a refusal that names no pause
REFUSALS = (429, 503)         # a server's "not now"
MAX_REFUSALS = 2              # so many in a row, and it is asked nothing more


class ServerStop(SystemExit):
    """A server refused: the run ends with this message. A `SystemExit`, so that no caller's `except Exception`
    takes it for one file's failure and asks for the next."""


def asked_pause(response) -> float | None:
    """The seconds a response's `Retry-After` asks for; None where it states none, and infinity where it cannot be
    read, since then nobody knows how long."""
    header = str((getattr(response, "headers", None) or {}).get("Retry-After", "")).strip()
    if not header:
        return None
    if re.fullmatch(r"[0-9]+", header):
        return float(header)
    try:
        when = parsedate_to_datetime(header)
    except ValueError:
        return math.inf
    if when.tzinfo is None:                           # `-0000`: the time is UTC, the zone unstated
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


def answered(server: str, response) -> str:
    """What the server said, for a message: its status, and its `Retry-After` where it gave one."""
    header = str((getattr(response, "headers", None) or {}).get("Retry-After", "")).strip()
    return f"{server} answered {response.status_code}" + (f" (Retry-After: {header})" if header else "")


def pause_or_stop(server: str, response) -> float | None:
    """:func:`asked_pause`, a pause too long to wait for raised as a :class:`ServerStop`."""
    asked = asked_pause(response)
    if asked is not None and asked > MAX_PAUSE_SECONDS:
        raise ServerStop(f"{answered(server, response)}, not a pause of at most {MAX_PAUSE_SECONDS:g} s: stopping. "
                         "What was fetched so far is kept; run the same command again after that time.")
    return asked


class Pace:
    """One server asked for one thing at a time, by whoever in the process asks.

    A 429 or 503 is asked again once, after the pause it asked for. A pause too long, or a second refusal in a row,
    ends the run, and nothing more is asked of the server in the process."""

    def __init__(self, server: str) -> None:
        self.server = server
        self.lock = threading.Lock()
        self.free_at = 0.0                            # `time.monotonic()` before which nothing is asked
        self.refused = 0                              # refusals since the last answer
        self.stopped = ""                             # why nothing more is asked

    def ask(self, send, seconds: float):
        """The response of ``send()``, called no sooner than ``seconds`` after the last request ended."""
        with self.lock:
            while True:
                if self.stopped:
                    raise ServerStop(self.stopped)
                wait = self.free_at - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                try:
                    response = send()
                finally:
                    self.free_at = time.monotonic() + seconds
                if response.status_code not in REFUSALS:
                    self.refused = 0
                    return response
                self.refused += 1
                try:
                    asked = pause_or_stop(self.server, response)
                    if self.refused >= MAX_REFUSALS:
                        raise ServerStop(f"{answered(self.server, response)}, refusal {self.refused} in a row: "
                                         "stopping. What was fetched so far is kept; run the same command again later.")
                except ServerStop as stop:
                    self.stopped = str(stop)
                    raise
                self.free_at = time.monotonic() + max(seconds, BACKOFF_SECONDS if asked is None else asked)
