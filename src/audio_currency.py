"""The currencies' English recordings: `currencyAudio`, appended after `emblemMeaning2`.

Ruled 2026-12-06 by Jens Nordmark (@nordmarj) (data RULES.md, "Currency recordings"): one English recording per
currency of the `currency` cell, by the English recordings rule (src/audio_eng.py): the whole English name where it
is recorded, else its unit word, the name less its country word (`krona`); English Wiktionary's accent label counts
as a variety; a recording of another word is not the currency's; one button per recording, so two currencies of a
cell sharing a file (Venezuela's two bolívars) play it once; each button sits beside its own currency (ruled the same
day). It plays on the back of `place -> currency` only, never in the fold.

**The field holds the answer line**, not only the buttons: the cell's currencies in its order, each followed by its
recording's `[sound:]` tag where it has one (`Indian rupee (INR) [sound:INR-cu1.mp3] / Bhutanese ngultrum (BTN)`).
The back shows it in place of `currency`, and `currency` itself where no currency of the cell has a recording; the
cell and the fold are unchanged. A button after the whole line would sit beside the wrong currency.

**`assets/notes/audio_currency.tsv`** is the committed choice, in the English table's columns (`audio_eng.COLUMNS`),
one row per ISO 4217 code: `code` the currency's code, `field` `currency`, `half` 1. A person's row (a `#why` naming
a person) with `file` = `-` says the currency has no usable recording.

**The files** are each chosen file's Commons MP3 transcode, fetched by the English machinery
(`audio_eng.fetch`, robots.txt obeyed) into `data/audio_currency/` as `<code>-cu1.mp3` (`SEK-cu1.mp3`), with one
attribution row per file in that folder's `sources.tsv`. A file with no attribution row stops the run, as a picture's
does.

**The build** (:func:`attach`) reads the note's `currency` cell as it now stands and plays a row only while its
spelling is still part of that currency's name (diacritics and case aside, as the English rules allow): a renamed
currency loses a stale recording rather than playing the old name.
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from . import audio, audio_eng, datasets, unitcodes

TABLE = datasets.resolve("assets/notes/audio_currency.tsv")
AUDIO_DIR = datasets.path("audio_currency")
FIELD = "currencyAudio"
TABLE_FIELD = "currency"
CODE_RE = re.compile(r"[A-Z]{3}")


def load(path: Path = TABLE) -> dict[str, dict[str, str]]:
    """``ISO 4217 code -> row`` of the committed choice; empty where the table does not exist."""
    if not Path(path).exists():
        return {}
    out, problems = {}, []
    for n, row in enumerate(audio._read_tsv(Path(path)), start=2):
        code = row.get("code", "").strip()
        if not CODE_RE.fullmatch(code):
            problems.append(f"line {n}: {code!r} is not an ISO 4217 code")
            continue
        if row.get("field", "").strip() != TABLE_FIELD or row.get("half", "").strip() != "1":
            problems.append(f"line {n}: field and half must be {TABLE_FIELD!r} and 1")
            continue
        if not row.get("file", "").strip():
            problems.append(f"line {n}: no file (write '{audio.NONE}' for a currency a person ruled has none)")
        if code in out:
            problems.append(f"line {n}: {code} twice")
        out[code] = {c: row.get(c, "") for c in audio_eng.COLUMNS}
    if problems:
        raise ValueError(f"{path}: " + "; ".join(problems))
    return out


def basename(code: str) -> str:
    """``SEK-cu1.mp3``: one recording per currency, shared by every note whose cell names it."""
    from . import media

    if not CODE_RE.fullmatch(code):
        raise ValueError(f"{code!r} is not an ISO 4217 code")
    return media.basename_for(code, FIELD, 1)


# Letters with a stroke, which Unicode does not decompose into a base letter and a mark: `złoty` is said `zloty`.
_STROKES = str.maketrans({"ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "ø": "o", "Ø": "O", "ħ": "h", "Ħ": "H"})


def _plain(text: str) -> str:
    """Case and diacritics aside, the ʻokina too: what a spelling is compared on."""
    text = unicodedata.normalize("NFKD", audio.nfc(text).translate(_STROKES)).replace("ʻ", "")
    return " ".join("".join(ch for ch in text if not unicodedata.combining(ch)).casefold().split())


def says(spelling: str, name: str) -> bool:
    """Does a row's spelling still say the currency's name, whole or as its unit word (whole words, at the end)?"""
    said, whole = _plain(spelling), _plain(name)
    return bool(said) and (whole == said or whole.endswith(" " + said))


def attach(note, table: dict, directory: Path, sources: dict[str, dict[str, str]]) -> audio.Attached:
    """Set a built note's `currencyAudio` from the table and the files in ``directory``; returns the files to package
    and what was left out. Derived on every build, like `map`."""
    directory = Path(directory)
    paths, problems, stale, missing, credits, tags, played = [], [], [], [], [], [], set()
    line = []                              # the answer line: each currency, then its button where it has one
    for part in note.fields.get(TABLE_FIELD, "").split(unitcodes.SEPARATOR):
        match = unitcodes.CURRENCY_RE.fullmatch(part.strip())
        if match is None:                  # a currency with no code (ruled 2026-12-17) keeps its place, unplayed
            line.append(part.strip())
            continue
        code, name = match["code"], match["name"].strip()
        line.append(f"{name} ({code})")
        row = table.get(code)
        if row is None or row.get("file", audio.NONE).strip() in ("", audio.NONE):
            continue
        if not says(row.get("spelling", ""), name):
            stale.append(f"{note.code.value} {code}: the table's {row.get('spelling')!r} does not say {name!r}")
            continue
        if row["file"] in played:          # one button per recording
            continue
        file = basename(code)
        path = directory / file
        if not path.exists():
            missing.append(file)
            continue
        src = sources.get(file)
        if src is None or src.get("commons_file") != row["file"]:
            problems.append(f"{file}: no attribution row naming {row['file']!r} in {directory / audio.SOURCES_FILE}")
            continue
        played.add(row["file"])
        tags.append(f"[sound:{file}]")
        line[-1] += f" [sound:{file}]"
        paths.append(path)
        note.media_basenames.append(file)
        note.audio.append({"field": FIELD, "half": len(tags), "basename": file, "commons_file": row["file"],
                           "spelling": audio.nfc(row.get("spelling", ""))})
        credits.append(audio.credit_line(src))
    note.fields[FIELD] = unitcodes.SEPARATOR.join(line) if tags else ""
    if credits:
        lines = [s for s in note.fields.get("source", "").split("<br>") if s]
        note.fields["source"] = "<br>".join(dict.fromkeys(lines + credits))
    return audio.Attached(paths, problems, stale, missing)
