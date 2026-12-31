"""The PCGN Toponymic Factfiles, mirrored as published: one PDF per country, from gov.uk.

The Permanent Committee on Geographical Names publishes a factfile per country - its first-level
units with their ISO 3166-2 codes, their centres and coordinates, the names in the local script
beside their BGN/PCGN romanisation, and language notes. A source since 2026-10-20 (ruled by Jens
Nordmark (@nordmarj)).

    uv run --with pypdf python -m src.pcgn --fetch      # resumable: a file already held is not fetched
    uv run python -m src.pcgn --status
    uv run --with pypdf python -m src.pcgn --extract    # first-level units -> data/pcgn/adm1.tsv, adm1_summary.tsv (3 min)
    uv run python -m src.pcgn --measure                 # joined to the cards on codes, compared: reports/pcgn_*

`--extract` reads the PDFs themselves (pypdf's layout-mode text state, the cells Word clips) and
writes one row per first-level unit; `--measure` joins each row to a card through its ISO 3166-2 code
only and compares the factfile with `regions.tsv` and `capital_points.tsv`, writing candidate questions
to `reports/pcgn_disagreements.tsv` - never to `assets/notes/`. Both read only; no note data is changed.

The list of files is read from gov.uk's own content API for the publication page (the same page,
as JSON), never guessed. Every request goes through :class:`src.government.Hosts`, so robots.txt is
read first and obeyed, with at least :data:`src.government.DELAY_SECONDS` between requests to one
host. The landing page is snapshotted through :mod:`src.snapshot`, and **each PDF is stored there
too from the bytes already fetched** (:func:`src.snapshot.store_raw`), so a reading cites a
factfile as ``web:<sha16>`` without a second request. A PDF with no text layer keeps its file and
gets no cite, the reason in the index.

Licence: Crown copyright, published on gov.uk under the Open Government Licence v3.0 unless a
document says otherwise. Stored under `data/`, which is never committed.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from . import judgements as _judgements
from . import datasets

PAGE = "https://www.gov.uk/government/publications/toponymic-factfiles"
API = "https://www.gov.uk/api/content/government/publications/toponymic-factfiles"
DEST = datasets.path("pcgn")
INDEX = "index.tsv"
COLUMNS = ("file", "url", "bytes", "sha256", "fetched", "title", "attachment_id", "cite", "note")
SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._()' -]*\.pdf")


class PcgnProblem(ValueError):
    pass


def attachments(content: dict) -> list[dict]:
    """The PDFs the publication lists, from its content-API JSON, in the page's order."""
    out = []
    for item in content.get("details", {}).get("attachments", []):
        if item.get("attachment_type") != "file" or item.get("content_type") != "application/pdf":
            continue
        out.append({"file": safe_name(item["filename"]), "url": item["url"],
                    "title": " ".join(str(item.get("title", "")).split()),
                    "attachment_id": str(item.get("id", "")), "size": int(item.get("file_size") or 0)})
    names = [a["file"] for a in out]
    if len(set(names)) != len(names):
        raise PcgnProblem("two attachments share a filename; refusing to let one overwrite the other")
    return out


def safe_name(filename: str) -> str:
    """The filename as published, refused rather than altered if it could leave the folder."""
    if not SAFE_NAME.fullmatch(filename) or ".." in filename:
        raise PcgnProblem(f"unexpected attachment filename {filename!r}")
    return filename


def load_index(dest: Path = DEST) -> dict[str, dict]:
    path = Path(dest) / INDEX
    if not path.exists():
        return {}
    return {row["url"]: row for row in csv.DictReader(io.open(path, encoding="utf-8"), delimiter="\t")}


def write_index(rows: dict[str, dict], dest: Path = DEST) -> None:
    path = Path(dest) / INDEX
    part = path.with_suffix(".tsv.part")
    with io.open(part, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(COLUMNS)
        for row in sorted(rows.values(), key=lambda r: r["file"]):
            writer.writerow([" ".join(str(row.get(c, "")).split()) for c in COLUMNS])
    part.replace(path)


def _held(row: dict | None, dest: Path) -> bool:
    if not row:
        return False
    path = Path(dest) / row["file"]
    return path.exists() and path.stat().st_size == int(row["bytes"] or -1)


def _cite(raw: bytes, url: str, final_url: str, web_root: Path | None, now: str) -> tuple[str, str]:
    from . import snapshot

    try:
        rec = snapshot.store_raw(raw, url, final_url, "application/pdf", None, "pcgn",
                                 "PCGN toponymic factfile", root=web_root or snapshot.WEB, now=now)
    except (snapshot.SnapshotError, RuntimeError, ImportError) as exc:
        return "", f"not citable: {exc}"
    return rec["cite"], ""


def fetch(hosts, dest: Path = DEST, web_root: Path | None = None, now=None, log=print) -> dict:
    """Mirror every factfile the publication lists. Returns counts by outcome."""
    from . import snapshot

    dest = Path(dest)
    (dest / "pdf").mkdir(parents=True, exist_ok=True)
    clock = now or (lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))
    response = hosts.get(API)
    if response.status_code != 200:
        raise PcgnProblem(f"{API} answered {response.status_code}")
    content = response.json()
    (dest / "content_api.json").write_text(json.dumps(content, ensure_ascii=False, indent=1), encoding="utf-8")
    page = snapshot.store_web(PAGE, scope="pcgn", why="PCGN toponymic factfiles: the landing page",
                              root=web_root or snapshot.WEB, http=hosts)
    (dest / "PAGE").write_text(f"{PAGE}\t{page['cite']}\t{content.get('public_updated_at', '')}\n",
                               encoding="utf-8")
    log(f"landing page {page['cite']}; updated {content.get('public_updated_at')}")
    rows, counts = load_index(dest), {"held": 0, "fetched": 0, "failed": 0}
    for item in attachments(content):
        rows_file = f"pdf/{item['file']}"
        held = rows.get(item["url"])
        if _held(held, dest):
            counts["held"] += 1
            if not held["cite"]:                    # fetched before pypdf was there: cite it offline
                raw = (dest / held["file"]).read_bytes()
                held["cite"], held["note"] = _cite(raw, item["url"], item["url"], web_root, held["fetched"])
                write_index(rows, dest)
            continue
        got = hosts.get(item["url"], stream=False)
        raw = got.content if got.status_code == 200 else b""
        if not raw.startswith(b"%PDF-") or (item["size"] and len(raw) != item["size"]):
            counts["failed"] += 1
            log(f"  FAILED {item['file']}: http {got.status_code}, {len(raw)} bytes (listed {item['size']})")
            continue
        for old in [r for r in rows.values() if r["file"] == rows_file and r["url"] != item["url"]]:
            # A new edition keeps the filename under a new URL: the old one moves aside, never overwritten.
            moved = f"superseded/{old['sha256'][:16]}_{item['file']}"
            (dest / "superseded").mkdir(exist_ok=True)
            if (dest / rows_file).exists():
                (dest / rows_file).replace(dest / moved)
            old["file"], old["note"] = moved, (old["note"] + " superseded").strip()
        (dest / rows_file).write_bytes(raw)
        when = clock()
        cite, note = _cite(raw, item["url"], getattr(got, "url", item["url"]) or item["url"], web_root, when)
        rows[item["url"]] = {"file": rows_file, "url": item["url"], "bytes": len(raw),
                             "sha256": hashlib.sha256(raw).hexdigest(), "fetched": when,
                             "title": item["title"], "attachment_id": item["attachment_id"],
                             "cite": cite, "note": note}
        write_index(rows, dest)
        counts["fetched"] += 1
        log(f"  {item['file']}  {len(raw):,} bytes  {cite or note}")
    return counts


# ================================================================================ the PDFs as table cells
#
# The factfiles are Word documents saved as PDF, and Word clips every table cell to its own rectangle
# (`x y w h re W* n` inside `q ... Q`). Following the clip while the content stream is walked gives each
# drawn string the cell it belongs to, which no reading of the page's text recovers: columns that run
# together in plain extraction, rows of uneven height, a code broken over two lines (`TD-` / `BG`).
# Each string is decoded glyph by glyph as pypdf's layout mode decodes it, with its start and end x, so
# a gap Word left without a space character becomes a space, and a line of Arabic - drawn left to
# right in visual order - is put back in reading order glyph by glyph: a lam-alef ligature is one glyph
# whose text is already the two letters in logical order, so it is never turned round.

ARABIC_CHARS = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]")
LATIN_LETTERS = re.compile(r"[A-Za-zÀ-ɏḀ-ỿ]")
PAGE_SHARE = 0.6           # a clip covering this share of the page is the page, not a cell
GAP_SHARE = 0.15           # a gap of this share of the font size between two strings is a space
LINE_SHARE = 0.55          # baselines this share of the font size apart are one line (a raised letter, a superscript)
LONE_SURROGATE = re.compile("[\ud800-\udfff]")
UNMAPPED = "\ufffd"        # stands for a drawn glyph the PDF's text layer has no letter for


@dataclass
class Frag:
    x: float
    y: float
    size: float
    text: str
    end: float = 0.0                 # x after the last glyph
    glyphs: tuple[str, ...] = ()     # the text glyph by glyph, in drawing (visual) order
    order: int = 0                   # its place in the content stream


@dataclass
class Cell:
    """One clipped table cell, or one line drawn outside any cell (``free``): its box in PDF points
    (origin bottom left) and its text lines, top to bottom."""
    page: int
    x0: float
    y0: float
    x1: float
    y1: float
    lines: list[str] = field(default_factory=list)
    markers: list[str] = field(default_factory=list)     # footnote markers dropped from the text
    free: bool = False

    @property
    def text(self) -> str:
        return join_lines(self.lines)


def _mult(m, n):
    return [m[0] * n[0] + m[1] * n[2], m[0] * n[1] + m[1] * n[3], m[2] * n[0] + m[3] * n[2],
            m[2] * n[1] + m[3] * n[3], m[4] * n[0] + m[5] * n[2] + n[4], m[4] * n[1] + m[5] * n[3] + n[5]]


def clean_text(text: str) -> str:
    """NFKC (Oman's and Kuwait's Arabic is drawn in presentation forms), a lone surrogate as U+FFFD."""
    return unicodedata.normalize("NFKC", LONE_SURROGATE.sub("�", text))


def _rtl(glyph: str) -> bool:
    return bool(ARABIC_CHARS.search(glyph))


MIRROR = str.maketrans("()[]{}<>«»", ")(][}{><»«")


def _direction(glyph: str) -> str:
    """`R` an Arabic glyph, `L` a Latin letter or a digit, `N` anything else (space, punctuation)."""
    if _rtl(glyph):
        return "R"
    if any(ch.isalnum() for ch in glyph):
        return "L"
    return "N"


def logical_order(glyphs: list[str], rtl: bool | None = None) -> str:
    """A line's glyphs, as drawn left to right, put in reading order: a small part of the Unicode
    bidirectional algorithm, enough for a factfile's cells.

    The line reads right to left where it has more Arabic letters than Latin ones. A run of neutral
    glyphs (spaces, brackets, a semicolon) between two glyphs of one direction takes it, any other the
    line's. A right-to-left run is reversed glyph by glyph and its brackets mirrored; a glyph's own text
    is already logical, so a lam-alef ligature's `لا` stays as it is. In a right-to-left line the runs are
    read from the right; a Latin run, or a number, keeps its own order.
    """
    if not glyphs:
        return ""
    kinds = [_direction(g) for g in glyphs]
    rtl_line = rtl if rtl is not None else (sum(len(ARABIC_CHARS.findall(g)) for g in glyphs)
                                            > sum(len(LATIN_LETTERS.findall(g)) for g in glyphs))
    base = "R" if rtl_line else "L"
    resolved = list(kinds)
    i = 0
    while i < len(kinds):
        if kinds[i] != "N":
            i += 1
            continue
        j = i
        while j < len(kinds) and kinds[j] == "N":
            j += 1
        left = kinds[i - 1] if i > 0 else base
        right = kinds[j] if j < len(kinds) else base
        for k in range(i, j):
            resolved[k] = left if left == right else base
        i = j
    runs: list[tuple[str, list[str]]] = []
    for g, d in zip(glyphs, resolved):
        if runs and runs[-1][0] == d:
            runs[-1][1].append(g)
        else:
            runs.append((d, [g]))
    pieces = ["".join(reversed(run)).translate(MIRROR) if d == "R" else "".join(run) for d, run in runs]
    if rtl_line:
        pieces.reverse()
    return "".join(pieces)


def frag_lines(frags: list[Frag]) -> tuple[list[str], list[str]]:
    """Fragments grouped into lines, top to bottom; returns the lines and the footnote markers dropped.

    A fragment belongs to a line when its baseline is within :data:`LINE_SHARE` of the font size of a
    fragment already in it (a superscript, or a letter some fonts draw raised, is less). A fragment of digits set at most 80% of its line's largest size is a
    footnote marker and is dropped. A space drawn on top of a letter (Word's justification) is no word
    break; a gap of :data:`GAP_SHARE` of the font size is one, except between two Arabic glyphs, where
    Word draws its spaces and a gap is kerning.
    """
    lines: list[list[Frag]] = []
    for f in sorted(frags, key=lambda f: -f.y):
        if lines and min(abs(g.y - f.y) for g in lines[-1]) <= max(2.0, LINE_SHARE * max(g.size for g in lines[-1])):
            lines[-1].append(f)
        else:
            lines.append([f])
    out, markers = [], []
    for line in lines:
        big = max(f.size for f in line)
        kept = []
        for f in line:
            if f.size <= 0.8 * big and re.fullmatch(r"\s*\d{1,3}\s*", f.text):
                markers.append(f.text.strip())
            else:
                kept.append(f)
        inked = [f for f in kept if f.text.strip()]
        kept = [f for f in kept if f.text.strip() or not any(
            min(f.end, g.end) - max(f.x, g.x) > 0.5 * max(f.end - f.x, 0.1) for g in inked)]
        whole = "".join(f.text for f in kept)
        base = None
        if ARABIC_CHARS.search(whole) and LATIN_LETTERS.search(whole):
            tokens = _positional_tokens(kept)     # a mixed line: positions, in an English document's
            base = False                          # left-to-right paragraph (`أربيل [ara]; هەولێر [kur]`)
        elif ARABIC_CHARS.search(whole):
            tokens = _arabic_tokens(kept)
        else:
            tokens = _latin_tokens(kept)
        text = " ".join(logical_order(tokens, base).split())
        if text:
            out.append(text)
    return out, markers


ZERO_WIDTH = 0.3          # a glyph advancing less than this many points is drawn over its neighbour
CHUNK_BACK = 1.0          # the content stream jumping back this many em starts a new chunk


def _positional_tokens(frags: list[Frag]) -> list[str]:
    """A line's glyphs placed by position, left to right, with a space at a gap (Iraq's
    `Muḩāfaz̧at as Sulaymānīyah (محافظة السليمانية)`, where Latin and Arabic share a line)."""
    tokens: list[str] = []
    prev = None
    for f in sorted(frags, key=lambda f: f.x):
        if prev is not None and f.x - prev.end > GAP_SHARE * max(prev.size, f.size):
            tokens.append(" ")
        tokens.extend(f.glyphs or tuple(f.text))
        if f.end - f.x >= ZERO_WIDTH:
            prev = f
    return tokens


def _latin_tokens(frags: list[Frag]) -> list[str]:
    """A line of left-to-right text in the content stream's order, a jump back of more than
    :data:`CHUNK_BACK` em starting a chunk placed by position; a gap of :data:`GAP_SHARE` em is a space,
    never before a combining mark. Positions alone scramble a letter and its separately drawn
    diacritic (Mauritania's `Wilāyat Kīdī Māghah`)."""
    chunks: list[list[Frag]] = []
    reach = None
    for f in sorted(frags, key=lambda f: f.order):
        if not chunks or (reach is not None and f.x < reach - CHUNK_BACK * max(f.size, 1.0)):
            chunks.append([f])
        else:
            chunks[-1].append(f)
        reach = f.end if reach is None or len(chunks[-1]) == 1 else max(reach, f.end)
    chunks.sort(key=lambda c: min(g.x for g in c))
    tokens: list[str] = []
    reach = None
    for chunk in chunks:
        for f in chunk:
            mark = f.text[:1] and unicodedata.category(f.text[0]).startswith("M")
            if reach is not None and not mark and f.x - reach > GAP_SHARE * f.size:
                tokens.append(" ")
            tokens.extend(f.glyphs or tuple(f.text))
            if f.end - f.x >= ZERO_WIDTH:
                reach = f.end if reach is None else max(reach, f.end) if f.x >= reach - CHUNK_BACK * f.size else f.end
    return tokens


def _arabic_tokens(frags: list[Frag]) -> list[str]:
    """A line of Arabic as glyphs in visual order, left to right, ready for :func:`logical_order`.

    Within a line the content stream is followed, not the glyphs' positions: some factfile fonts draw a
    letter as a body and its dots with offsets of their own (Algeria's `أدرار`, Egypt's `الشرقية`),
    which positions would scramble and the stream keeps. Where the stream jumps back left by more than
    :data:`CHUNK_BACK` em it starts a new chunk, and chunks are placed by position (Egypt draws the `ال`
    of `السكندرية` first, at the right; Libya draws `الجبل الاخضر` word by word). A space is a drawn
    space, or a gap between chunks. Egypt's font maps a zero-width dot to `ز`: drawn beside a
    zero-width `ر` the pair is a `ز` and the `ر` goes (`الجيرزة` for `الجيزة`); beside any other
    letter the dot goes (`بنزي` for `بني`).
    """
    stream = sorted(frags, key=lambda f: f.order)
    drop = set()
    for i, f in enumerate(stream):
        if f.text == "ز" and f.end - f.x < ZERO_WIDTH:
            near = [g for g in stream[max(0, i - 1):i + 2] if g is not f]
            body = next((g for g in near if g.text == "ر" and g.end - g.x < ZERO_WIDTH), None)
            drop.add(id(body) if body is not None else (id(f) if near else None))
    stream = [f for f in stream if id(f) not in drop]
    inked = [f for f in stream if f.text.strip() and f.end - f.x >= ZERO_WIDTH]
    steps = [b.x >= a.x - 0.5 for a, b in zip(inked, inked[1:])]
    if steps and sum(steps) < 0.5 * len(steps):
        # the stream runs right to left (each string still drawn left to right): place by position
        tokens: list[str] = []
        prev = None
        for f in sorted(stream, key=lambda f: f.x):
            if (prev is not None and f.x - prev.end > GAP_SHARE * max(prev.size, f.size) and f.text.strip()
                    and not (_rtl(prev.text) and _rtl(f.text))):
                tokens.append(" ")
            tokens.extend(f.glyphs or tuple(f.text))
            prev = f if f.end - f.x >= ZERO_WIDTH else prev
        return tokens
    chunks: list[list[Frag]] = []
    reach = None
    for f in stream:
        if chunks and reach is not None and f.x < reach - CHUNK_BACK * max(f.size, 1.0):
            chunks.append([f])
            reach = f.end
            continue
        if not chunks:
            chunks.append([])
        chunks[-1].append(f)
        reach = f.end if reach is None else max(reach, f.end)
    # a space the stream draws after a chunk but outside its letters (Mauritania's `آدرار`) is no word break
    trimmed = []
    for chunk in chunks:
        ink = [g for g in chunk if g.text.strip()]
        if not ink:
            continue
        lo, hi = min(g.x for g in ink), max(g.end for g in ink)
        trimmed.append([g for g in chunk if g.text.strip() or lo + 0.5 < g.x < hi - 0.5])
    chunks = trimmed
    chunks.sort(key=lambda c: min(g.x for g in c))
    tokens: list[str] = []
    prev_end = None
    for chunk in chunks:
        start = min(g.x for g in chunk)
        size = max(g.size for g in chunk)
        arabic_both = tokens and _rtl(tokens[-1]) and _rtl(chunk[0].text)
        if prev_end is not None and start - prev_end > GAP_SHARE * size and not arabic_both:
            tokens.append(" ")              # between Arabic glyphs only a drawn space is a word break
        for g in chunk:
            tokens.extend(g.glyphs or tuple(g.text))
        prev_end = max(g.end for g in chunk) if prev_end is None else max(prev_end, max(g.end for g in chunk))
    return tokens


def join_lines(lines: list[str]) -> str:
    """A cell's lines as one string: a line ending in a hyphen runs on (`TD-` `BG`, `Mayo-` `Kébbi`)."""
    out = ""
    for line in lines:
        if not out:
            out = line
        elif out.endswith("-") and not out.endswith(" -"):
            out += line
        else:
            out += " " + line
    return out


def _glyphs(tj) -> list[str]:
    """The drawn string's text one glyph at a time, decoded as pypdf decodes it. Falls back to one glyph
    per character where the two decodings do not agree."""
    value, font = tj.value, tj.font
    if isinstance(value, bytes):
        if isinstance(font.encoding, str):
            try:
                raw = value.decode(font.encoding, "surrogatepass")
            except UnicodeDecodeError:
                raw = value.decode(font.encoding, "surrogateescape")
        else:
            raw = "".join(font.encoding.get(b, chr(b)) for b in value)
        glyphs = [font.character_map.get(c, c) for c in raw]
        if "".join(glyphs) == tj.text:
            return glyphs
    return list(tj.text)


def _ops_with_clip(ops, state):
    """Pass the content stream's operators through, keeping the clip and the CTM in ``state`` and
    noting, for every string a text-show operator draws, the clip it is drawn under."""
    for operands, op in ops:
        if op == b"q":
            state["stack"].append((state["clip"], state["cm"]))
        elif op == b"Q":
            state["clip"], state["cm"] = state["stack"].pop() if state["stack"] else (None, [1, 0, 0, 1, 0, 0])
        elif op == b"cm":
            state["cm"] = _mult([float(v) for v in operands], state["cm"])
        elif op == b"re":
            x, y, w, h = (float(v) for v in operands)
            m = state["cm"]
            xa, ya = m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]
            xb, yb = m[0] * (x + w) + m[2] * (y + h) + m[4], m[1] * (x + w) + m[3] * (y + h) + m[5]
            state["last"] = (round(min(xa, xb), 1), round(min(ya, yb), 1), round(max(xa, xb), 1), round(max(ya, yb), 1))
        elif op in (b"W", b"W*"):
            state["clip"] = state["last"]
        elif op == b"TJ" and operands:
            state["shown"].extend([state["clip"]] * sum(1 for item in operands[0] if isinstance(item, bytes)))
        elif op in (b"Tj", b"'", b'"') and operands:
            state["shown"].append(state["clip"])
        yield operands, op


def page_cells(page, number: int) -> tuple[list[Cell], list[Frag]]:
    """The page's clipped cells with their text, and the strings drawn outside any cell.

    Built on pypdf's layout-mode text state (``recurse_to_target_op``), which gives every drawn string
    its start and end x. That is pypdf's internal API: an incompatible version fails here, loudly.
    """
    from pypdf.generic import ContentStream
    from pypdf._text_extraction._layout_mode._fixed_width_page import recurse_to_target_op, resolve_font
    from pypdf._text_extraction._layout_mode._text_state_manager import TextStateManager

    width = float(page.mediabox.width) or 1.0
    height = float(page.mediabox.height) or 1.0
    contents = page.get("/Contents")
    if contents is None:
        return [], []
    fonts = page._layout_mode_fonts()
    state = {"last": None, "clip": None, "stack": [], "cm": [1, 0, 0, 1, 0, 0], "shown": []}
    ops = _ops_with_clip(iter(ContentStream(contents.get_object(), page.pdf, "bytes").operations), state)
    manager, shown = TextStateManager(), []
    for operands, op in ops:
        if op in (b"BT", b"q"):
            shown.extend(recurse_to_target_op(ops, manager, b"ET" if op == b"BT" else b"Q", fonts, False)[1])
        elif op == b"Tf":
            manager.set_font(resolve_font(fonts, operands[0]), operands[1])
        else:
            manager.set_state_param(op, operands)
    if len(shown) != len(state["shown"]):
        raise PcgnProblem(f"page {number + 1}: {len(shown)} strings drawn, {len(state['shown'])} clips noted")
    by_cell: dict[tuple, list[Frag]] = {}
    free: list[Frag] = []
    for tj, clip in zip(shown, state["shown"]):
        text = tj.text
        if not text:
            if tj.displaced_tx - tj.tx < ZERO_WIDTH or not tj.value:
                continue
            text = UNMAPPED                    # a glyph drawn that the text layer gives no letter for
        frag = Frag(tj.tx, tj.ty, float(tj.font_height or tj.font_size), clean_text(text), tj.displaced_tx,
                    tuple(clean_text(g) for g in _glyphs(tj)) if tj.text else (UNMAPPED,),
                    len(free) + sum(map(len, by_cell.values())))
        if clip and (clip[2] - clip[0]) * (clip[3] - clip[1]) < PAGE_SHARE * width * height:
            by_cell.setdefault(clip, []).append(frag)
        else:
            free.append(frag)
    cells = []
    for (x0, y0, x1, y1), frags in by_cell.items():
        lines, markers = frag_lines(frags)
        if lines:
            cells.append(Cell(number, x0, y0, x1, y1, lines, markers))
    return cells, free


def free_lines(frags: list[Frag], number: int) -> list[Cell]:
    """Text drawn outside any cell, one pseudo-cell per line: the headings above a record."""
    groups: list[list[Frag]] = []
    for f in sorted(frags, key=lambda f: -f.y):
        if groups and abs(groups[-1][0].y - f.y) <= max(2.0, 0.4 * max(g.size for g in groups[-1])):
            groups[-1].append(f)
        else:
            groups.append([f])
    out = []
    for group in groups:
        lines, markers = frag_lines(group)
        if lines:
            y = max(f.y for f in group)
            out.append(Cell(number, min(f.x for f in group), y, max(f.end for f in group), y, lines, markers, True))
    return out


def pdf_cells(path: Path) -> list[Cell]:
    """Every cell and every free line of every page, in reading order: page, top to bottom, left to right."""
    import pypdf

    reader = pypdf.PdfReader(str(path))
    cells: list[Cell] = []
    for number, page in enumerate(reader.pages):
        got, loose = page_cells(page, number)
        cells.extend(got)
        cells.extend(free_lines(loose, number))
    cells.sort(key=lambda c: (c.page, -round(c.y1), c.x0))
    return cells


# ================================================================ coordinates, names, codes: the helpers

COORD = re.compile(
    r"(?P<d>\d{1,3}(?:\.\d+)?)\s*[°˚º]\s*"
    r"(?:(?P<m>\d{1,2}(?:\.\d+)?)\s*(?:['’′‘´`]|(?=\s*\d)|(?=\s*,?\s*[NSEW]))\s*)?"
    r"(?:(?P<s>\d{1,2}(?:\.\d+)?)\s*(?:''|′′|’’|‘‘|'’|’'|[\"”″“])?\s*)?"
    r",?\s*(?P<h>[NSEW])(?![A-Za-z])")
COORD_COLON = re.compile(r"(?<![\d.])(?P<d>\d{1,3}):(?P<m>\d{1,2})(?::(?P<s>\d{1,2}(?:\.\d+)?))?\s*(?P<h>[NSEW])(?![A-Za-z])")
COORD_SPACED = re.compile(r"(?<![\d.°])(?P<d>\d{1,3}) (?P<m>\d{2})(?P<h>[NSEW])(?![A-Za-z])")


def _component(m: re.Match) -> tuple[float, str] | None:
    d, mins, secs, h = float(m["d"]), float(m["m"] or 0), float(m.groupdict().get("s") or 0), m["h"]
    if mins >= 60 or secs >= 60 or (h in "NS" and d > 90) or (h in "EW" and d > 180):
        return None
    value = d + mins / 60 + secs / 3600
    return (-value if h in "SW" else value), h


def parse_coords(text: str) -> list[tuple[float, float, int, int]]:
    """Every latitude-longitude pair in ``text``, in degrees-minutes-seconds of any of the factfiles'
    notations (`31° 06’ 00” N`, `13˚47′10′′N`, `30°14'N`, `14:43:25 N`, `38 35N`), as decimal degrees
    with the span of text the pair took. A latitude pairs with the next longitude only."""
    found = []
    # Russia's factfile prints `135° 05° 02"E` with a degree sign for the minutes' mark
    text = re.sub(r"(\d{1,3})\s*°\s*(\d{1,2})\s*°\s*(\d{1,2})", lambda m: f"{m.group(1)}°{m.group(2)}'{m.group(3)}",
                  text or "")
    for rx in (COORD, COORD_COLON, COORD_SPACED):
        for m in rx.finditer(text or ""):
            if any(a <= m.start() < b or a < m.end() <= b for _, _, a, b in found):
                continue
            got = _component(m)
            if got:
                found.append((got[0], got[1], m.start(), m.end()))
    found.sort(key=lambda f: f[2])
    pairs, i = [], 0
    while i < len(found) - 1:
        (v1, h1, a, _), (v2, h2, _, b) = found[i], found[i + 1]
        if h1 in "NS" and h2 in "EW":
            pairs.append((round(v1, 6), round(v2, 6), a, b))
            i += 2
        else:
            i += 1
    return pairs


def strip_coords(text: str) -> tuple[str, list[tuple[float, float]]]:
    """``text`` less its coordinate pairs (with their brackets or a leading dash), and the pairs."""
    pairs = parse_coords(text)
    out = text
    for lat, lon, a, b in reversed(pairs):
        before, after = out[:a], out[b:]
        m1, m2 = re.search(r"[(\[]\s*$", before), re.match(r"\s*[)\]]", after)
        if m1 and m2:
            before, after = before[:m1.start()], after[m2.end():]
        before = re.sub(r"(\s[-–—]|\s*Location:?)\s*$", "", before)
        out = before.rstrip() + (" " if before.strip() and after.strip() else "") + after.lstrip()
    return " ".join(out.split()), [(lat, lon) for lat, lon, _, _ in pairs]


FOOTNOTE_GLUED = re.compile(r"(?<=[^\W\d_])\d{1,2}(?=[\s,;:)\]*]|$)|(?<=[)\]])\s?\d{1,2}(?=\s|$|[,;])")
NUMBERING = re.compile(r"^\s*\d(?:\s?\d)?\s*[.)]\s*(?=\S)")


def strip_footnotes(text: str) -> tuple[str, list[str]]:
    """A footnote marker glued to a word or a bracket (`Dande/Caxito7`, `(Red Sea)19`) removed; the
    markers returned. Only for name cells: a code (`NL-BQ3`) is never passed through this."""
    markers = FOOTNOTE_GLUED.findall(text or "")
    return FOOTNOTE_GLUED.sub("", text or ""), markers


def clean_name(text: str) -> tuple[str, list[tuple[float, float]], list[str]]:
    """A heading or a name cell as a name: numbering, coordinates and footnote markers removed.
    Returns the name, the coordinate pairs it carried and notes on what was removed."""
    notes = []
    text, coords = strip_coords(text or "")
    text = NUMBERING.sub("", text)
    text, markers = strip_footnotes(text)
    lead = re.match(r"^(\d{1,2})\s+(?=[^\W\d])", text)
    if lead:                                    # a marker drawn ahead of its word (Angola's `7 Dande/Caxito`)
        markers.append(lead.group(1))
        text = text[lead.end():]
    if markers:
        notes.append("footnote marker " + ",".join(markers) + " stripped")
    if text.rstrip().endswith("*"):
        notes.append("printed with an asterisk")
    text = " ".join(text.split()).strip(" -–—,;:*")
    return text, coords, notes


def outside_brackets(text: str) -> tuple[str, list[str]]:
    """``text`` less its bracketed parts, and those parts (a conventional English name, a variant)."""
    parts = re.findall(r"[(\[]([^()\[\]]*)[)\]]", text or "")
    rest = re.sub(r"\s*[(\[][^()\[\]]*[)\]]", "", text or "")
    return " ".join(rest.split()), [p.strip() for p in parts if p.strip()]


def script_and_roman(text: str) -> tuple[str, str, str]:
    """A cell holding a name in a non-Latin script and, in brackets, its romanisation (Algeria's
    `أدرار (Adrār)`, Chad's `ولاية سيلا (Wilāyat Sīlā)`): the script part, the bracketed romanisation,
    and any other Latin text."""
    roman = ""
    m = re.search(r"\(([^()]*[A-Za-zÀ-ɏḀ-ỿ][^()]*)\)", text or "")
    if m:
        roman = " ".join(m.group(1).split())
        text = (text[:m.start()] + " " + text[m.end():])
    words = text.split()
    script = " ".join(w.strip("()[];,") for w in words if non_latin(w)).strip()
    latin = " ".join(w for w in words if not non_latin(w))
    latin = re.sub(r"\(\s*\)|\[\s*\]", "", latin)
    latin = " ".join(latin.replace("( ", "(").replace(" )", ")").split()).strip(" ;,")
    if latin.count("(") != latin.count(")"):
        latin = latin.replace("(", "").replace(")", "").strip()
    return script, roman, latin


def non_latin(text: str) -> bool:
    """The text has a letter of a script other than Latin."""
    return any(ch.isalpha() and not ("A" <= ch <= "z" or "À" <= ch <= "ɏ" or "Ḁ" <= ch <= "ỿ"
                                     or "ʰ" <= ch <= "˿") for ch in text or "")


def code_tokens(text: str, alpha2: set[str]) -> list[str]:
    """The ISO 3166-2-shaped codes in ``text`` - any two-letter prefix, so a misprinted one is seen."""
    flat = re.sub(r"(?<=[A-Z]-)\s+(?=[A-Z0-9])", "", text or "")
    return re.findall(r"(?<![A-Za-z0-9])[A-Z]{2}-[A-Z0-9]{1,3}(?![A-Za-z0-9])", flat)


# ===================================================================== first-level units: the two layouts

ADM1_FILE = "adm1.tsv"
SUMMARY_FILE = "adm1_summary.tsv"
ADM1_COLUMNS = ("factfile", "cite", "country_iso3", "layout", "iso3166_2", "iso_fixed", "name", "name_bgn",
                "name_script", "long_form", "long_form_script", "unit_lat", "unit_lon", "centre", "centre_bgn",
                "centre_script", "centre_lat", "centre_lon", "note", "long_form_bgn", "page")
SUMMARY_COLUMNS = ("factfile", "country_iso3", "layout", "units_found", "with_code", "with_script",
                   "with_centre_coords", "units_stated", "stated_where", "problems")

# Which countries a factfile covers, by its file stem: written by hand from each file's title page,
# never read off its codes, because one file misprints its own (the UAE's prints `AR/ARE`).
FACTFILE_COUNTRIES: dict[str, tuple[str, ...]] = {
    "Afghanistan": ("AFG",), "Albania": ("ALB",), "Algeria": ("DZA",), "Angola": ("AGO",), "Armenia": ("ARM",),
    "Azerbaijan": ("AZE",), "Bahrain": ("BHR",), "Bangladesh": ("BGD",), "Belarus": ("BLR",), "Belgium": ("BEL",),
    "Bhutan": ("BTN",), "Bosnia_and_Herzegovina": ("BIH",), "Botswana": ("BWA",), "Brazil": ("BRA",),
    "Brunei": ("BRN",), "Bulgaria": ("BGR",), "Burkina_Faso": ("BFA",), "Burundi": ("BDI",), "Cambodia": ("KHM",),
    "Cameroon": ("CMR",), "Canada": ("CAN",), "Cape_Verde": ("CPV",), "Central_African_Republic": ("CAF",),
    "Chad": ("TCD",), "Congo": ("COG",), "Croatia": ("HRV",), "Czechia": ("CZE",),
    "Democratic_Republic_of_Congo": ("COD",), "Djibouti": ("DJI",), "East_Timor": ("TLS",), "Egypt": ("EGY",),
    "Equatorial_Guinea": ("GNQ",), "Eritrea": ("ERI",), "Estonia": ("EST",), "Ethiopia": ("ETH",),
    "European_Microstates": ("AND", "LIE", "MCO", "SMR", "VAT"), "Finland": ("FIN",), "Gabon": ("GAB",),
    "Georgia": ("GEO",), "Greece": ("GRC",), "Guinea-Bissau": ("GNB",), "Guinea": ("GIN",), "Haiti": ("HTI",),
    "India": ("IND",), "Indonesia": ("IDN",), "Iran": ("IRN",), "Iraq": ("IRQ",), "Ireland": ("IRL",),
    "Italy": ("ITA",), "Ivory_Coast": ("CIV",), "Japan": ("JPN",), "Jordan": ("JOR",), "Kazakhstan": ("KAZ",),
    "Kenya": ("KEN",), "Kingdom_of_the_Netherlands": ("ABW", "CUW", "SXM", "NLD"), "Kosovo": ("XKX",),
    "Kuwait": ("KWT",), "Kyrgyzstan": ("KGZ",), "Laos": ("LAO",), "Latvia": ("LVA",), "Lebanon": ("LBN",),
    "Libya": ("LBY",), "Lithuania": ("LTU",), "Madagascar": ("MDG",), "Malawi": ("MWI",), "Malaysia": ("MYS",),
    "Maldives": ("MDV",), "Mali": ("MLI",), "Malta": ("MLT",), "Mauritania": ("MRT",), "Mauritius": ("MUS",),
    "Mexico": ("MEX",), "Moldova": ("MDA",), "Montenegro": ("MNE",), "Mozambique": ("MOZ",), "Myanmar": ("MMR",),
    "Netherlands": ("NLD",), "Niger": ("NER",), "Nigeria": ("NGA",), "North_Korea": ("PRK",),
    "North_Macedonia": ("MKD",), "Norway": ("NOR",), "Oman": ("OMN",), "PCGN_Toponymic_Factfile-UAE": ("ARE",),
    "Pacific_Islands": ("NCL", "GUM", "ASM", "PYF"), "Pakistan": ("PAK",), "Philippines": ("PHL",),
    "Poland": ("POL",), "Portugal": ("PRT",), "Qatar": ("QAT",), "Romania": ("ROU",), "Russia": ("RUS",),
    "Rwanda": ("RWA",), "Sao_Tome_and_Principe": ("STP",), "Saudi_Arabia": ("SAU",), "Senegal": ("SEN",),
    "Serbia": ("SRB",), "Slovakia": ("SVK",), "Slovenia": ("SVN",), "Somalia": ("SOM",), "South_Africa": ("ZAF",),
    "South_Korea": ("KOR",), "South_Sudan": ("SSD",), "Spain": ("ESP",), "Sri_Lanka": ("LKA",), "Sudan": ("SDN",),
    "Sweden": ("SWE",), "Switzerland": ("CHE",), "Syria": ("SYR",), "Tajikistan": ("TJK",), "Thailand": ("THA",),
    "Tunisia": ("TUN",), "Turkey": ("TUR",), "Turkmenistan": ("TKM",), "Ukraine": ("UKR",), "Uzbekistan": ("UZB",),
    "Vietnam": ("VNM",), "Yemen": ("YEM",), "Zambia": ("ZMB",), "Zimbabwe": ("ZWE",),
}
# Kosovo has no ISO 3166-1 code: `XK` is the code the factfile and the EU use, the deck's card is `KOS`.
# The rows: assets/notes/dataset_codes.tsv, rows `pcgn alpha2`.
EXTRA_ALPHA2 = _judgements.loaded()['pcgn.EXTRA_ALPHA2']


def factfile_countries(stem: str) -> tuple[str, ...]:
    """The ISO3 codes of the countries a factfile covers; the longest stem prefix wins."""
    best = ""
    for prefix in FACTFILE_COUNTRIES:
        if (stem == prefix or stem.startswith(prefix + "_") or stem.startswith(prefix + "-")) and len(prefix) > len(best):
            best = prefix
    return FACTFILE_COUNTRIES.get(best, ())


def _alpha2(iso3s: tuple[str, ...]) -> dict[str, str]:
    """alpha-2 -> alpha-3 for the factfile's countries."""
    try:
        import pycountry
        table = {c.alpha_3: c.alpha_2 for c in pycountry.countries}
    except ImportError:                                       # pragma: no cover - pycountry is a dependency
        table = {}
    table.update(EXTRA_ALPHA2)
    return {table[c]: c for c in iso3s if c in table}


# Corrections of a printed code, each only where the country prefix is plainly a typo for the file's
# own country, written down here with the reason. Keyed (factfile country, code as printed).
# The rows: assets/notes/code_repairs.tsv, rows `pcgn printed-code`.
CODE_CORRECTIONS: dict[tuple[str, str], tuple[str, str]] = _judgements.loaded()['pcgn.CODE_CORRECTIONS']

PAGE_FURNITURE = re.compile(r"^(?:©\s*Crown Copyright.*|OFFICIAL(?:[- ]SENSITIVE)?|TOPONYMIC FACTFILE|\d{1,3}|Page \d+.*)$",
                            re.IGNORECASE)


@dataclass
class Unit:
    """One first-level unit as a factfile prints it, before it is written as a row."""
    layout: str
    page: int
    fields: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def _set(unit: Unit, key: str, value: str) -> None:
    if value and not unit.fields.get(key):
        unit.fields[key] = value


def _coords_into(unit: Unit, prefix: str, pairs: list[tuple[float, float]], what: str) -> None:
    if not pairs:
        return
    if not unit.fields.get(prefix + "_lat"):
        unit.fields[prefix + "_lat"], unit.fields[prefix + "_lon"] = f"{pairs[0][0]:.6f}", f"{pairs[0][1]:.6f}"
    if len(pairs) > 1:
        unit.notes.append(f"{what} printed with {len(pairs)} coordinate pairs, the first kept")


# ------------------------------------------------------------------------------------ the record layout

KEY_RULES: tuple[tuple[str, re.Pattern], ...] = tuple((role, re.compile(rx)) for role, rx in (
    # matched against the key with every space removed (`longformnameinarabicscript`)
    ("long_form_script", r"^long-?form(?:name)?in(?!romani[sz]ed)"),
    ("long_form", r"^long-?form(?:name)?(?:inromani[sz]ed\w+)?$"),
    ("centre_script", r"^(?:nameof)?(?:the)?(?:administrative|regional|provincial|governorate)?"
                      r"(?:centre|center|capital|seat)(?:name)?in(?!romani[sz]ed)"),
    ("centre", r"^(?:nameof)?(?:the)?(?:administrative|regional|provincial|governorate)?"
               r"(?:centre|center|capital|seat)(?:name)?(?:inromani[sz]ed\w+)?(?:\(ppla\))?$"),
    ("name_script", r"^names?in(?!romani[sz]ed)"),
    ("name_roman", r"^names?inromani[sz]ed"),
    ("iso", r"^iso-?3166"),
    ("location", r"^(?:location|centre-?point|center-?point|coordinates)"),
    ("english", r"^english(?:conventional)?name"),
    ("other", r"^(?:variant|other|alternative|former|web|governoratewebsite|provincialwebsite|"
              r"consists|adm2|subdivi|language|romani[sz]ed|population|area|note|conventional|status|"
              r"official|shortform|\w*website|includes|comprises|districts|divided)"),
))
START_KEYS = {"name_script", "name_roman", "long_form", "location", "english"}
# a key seen twice starts a new record only if it is one of these; a second `Long form name in Kurdish`
# after `Long form name in Arabic` is the same unit's (Iraq's Kurdistan governorates), and the first is kept
RESTART_KEYS = START_KEYS | {"iso"}


def key_role(text: str) -> str | None:
    """The role of a record's key cell, or None where the text is not a key. Matched with every space
    removed, because a key's letters are sometimes drawn apart (`Lon g form name`), and with a
    footnote marker before or after it dropped (Jordan's `14 ISO 3166-2 code`)."""
    key = re.sub(r"(?<=[a-z)])\d{1,2}\b|^\s*\d{1,2}\s+(?=[a-z])", "", (text or "").lower())
    key = re.sub(r"[\s:]+", "", key)
    for role, rx in KEY_RULES:
        if rx.search(key):
            return role
    return None


def _rows(cells: list[Cell]) -> list[list[Cell]]:
    """Cells grouped into rows: same page, tops within 2 points; free lines are rows of their own."""
    rows: list[list[Cell]] = []
    for c in cells:
        if (rows and not c.free and not rows[-1][0].free and rows[-1][0].page == c.page
                and abs(rows[-1][0].y1 - c.y1) < 2):
            rows[-1].append(c)
        else:
            rows.append([c])
    for row in rows:
        row.sort(key=lambda c: c.x0)
    return rows


def _heading_candidate(row: list[Cell]) -> str | None:
    """A free line or a cell spanning its row: a record's heading, unless it is page furniture or a
    footnote. A row of several cells none of which is a key is another table, never a heading."""
    if len(row) > 1:
        return None
    text = " ".join(c.text for c in row).strip()
    if not text or PAGE_FURNITURE.match(text) or re.match(r"^\d{1,3}\s+\S", text) and not re.match(r"^\d{1,3}\.", text):
        return None
    if row[0].free and row[0].y1 < 60:                     # the footer band
        return None
    return text


def parse_records(cells: list[Cell]) -> list[Unit]:
    """The record layout: a heading (`1. Ad Daqahlīyah (31° 06’ 00” N 031° 36’ 00” E)`, a free line or a
    merged cell) and a two-column table of keys and values beneath it. A record starts at a start key
    (`Name in ... script`, `Long form name`, `Location`) after a heading, or at a key the open record
    already holds."""
    units: list[Unit] = []
    current: Unit | None = None
    pending: tuple[str, int] | None = None
    for row in _rows(cells):
        role = key_role(row[0].text) if not row[0].free else None
        if role is None:
            heading = _heading_candidate(row)
            if heading:
                pending = (heading, row[0].page)
            elif len(row) > 1:
                pending = None
            continue
        value = " ".join(c.text for c in row[1:]).strip()
        if current is None or (pending and role in START_KEYS) or (role in RESTART_KEYS and role in current.fields):
            current = Unit("record", row[0].page)
            units.append(current)
            if pending:
                current.fields["heading"] = pending[0]
        pending = None
        if role == "other":
            continue
        current.fields.setdefault(role, value)
    kept = []
    for u in units:
        if not {"iso", "centre", "name_script", "centre_script"} & set(u.fields):
            continue
        if re.fullmatch(r"\s*[A-Z]{2}\s*/\s*[A-Z]{3}\s*", u.fields.get("iso", "")):
            continue                                  # the country's own table: `ISO-3166 code TD/TCD`
        if not code_tokens(u.fields.get("iso", ""), set()) and not (u.fields.get("heading") or u.fields.get("name_roman")):
            continue
        kept.append(u)
    return kept


def finish_record(unit: Unit) -> Unit:
    """A record's keys turned into the row's fields."""
    f, out = unit.fields, Unit(unit.layout, unit.page, {}, list(unit.notes))
    heading, hcoords, hnotes = clean_name(f.get("heading", ""))
    out.notes += [f"heading: {n}" for n in hnotes]
    name = heading
    if f.get("name_roman"):
        name = clean_name(f["name_roman"])[0]
    if f.get("english"):
        out.notes.append(f"English conventional name {clean_name(f['english'])[0]}")
    _set(out, "name", name)
    _coords_into(out, "unit", hcoords, "heading")
    if f.get("location"):
        _coords_into(out, "unit", strip_coords(f["location"])[1], "location")
    for key in ("name_script", "long_form_script", "centre_script"):
        value = f.get(key, "")
        tagged = re.findall(r"([^;\[\]]+?)\s*\[(\w{2,3})\]", value)
        if tagged:                             # `أربيل [ara]; هەولێر [kur]`: the Arabic one, the rest noted
            pick = next((v for v, lang in tagged if lang == "ara"), tagged[0][0])
            out.notes.append(f"{key} printed in several languages: {' '.join(value.split())}")
            f[key] = pick.strip()
        elif non_latin(value) and LATIN_LETTERS.search(value):   # `Muḩāfaz̧at Arbīl (محافظة أربيل)`
            script, roman, latin = script_and_roman(value)
            f[key] = script
            if key == "long_form_script" and not f.get("long_form"):
                f["long_form"] = latin or roman
    _set(out, "name_script", f.get("name_script", ""))
    long_form = clean_name(f.get("long_form", ""))[0]
    _set(out, "long_form", long_form)
    _set(out, "long_form_script", f.get("long_form_script", ""))
    centre_text = f.get("centre", "")
    centre, ccoords, cnotes = clean_name(centre_text)
    out.notes += [f"centre: {n}" for n in cnotes]
    if re.fullmatch(r"n/?a|none|-|–", centre, re.IGNORECASE):
        out.notes.append(f"centre printed as {centre!r}")
        centre = ""
    _set(out, "centre", centre)
    _coords_into(out, "centre", ccoords, "centre")
    _set(out, "centre_script", f.get("centre_script", ""))
    out.fields["iso_raw"] = f.get("iso", "")
    if out.fields.get("name_script") and non_latin(out.fields["name_script"]):
        bgn, conventional = outside_brackets(name)
        _set(out, "name_bgn", bgn)
        if conventional:
            out.notes.append("conventional name in brackets: " + "; ".join(conventional))
        if long_form and out.fields.get("long_form_script"):
            _set(out, "long_form_bgn", outside_brackets(long_form)[0])
    if out.fields.get("centre_script") and non_latin(out.fields["centre_script"]) and centre:
        bgn, conventional = outside_brackets(centre)
        _set(out, "centre_bgn", bgn)
        if conventional:
            out.notes.append("centre's conventional name in brackets: " + "; ".join(conventional))
    return out


# ------------------------------------------------------------------------------------- the table layout

SCRIPT_HEADER = re.compile(
    r"arabic|cyrillic|perso|pashto|pashtu|dari|urdu|amharic|ge.ez|tigrinya|georgian|armenian|greek|khmer|\blao\b|"
    r"thai|burmese|myanmar|korean|hangul|chosongul|chinese|japanese|kanji|kana\b|sinhala|tamil|devanagari|hindi|"
    r"bengali|bangla|nepali|dzongkha|tibetan|hebrew|thaana|dhivehi|maldivian|mongolian|(?:native|local|original|"
    r"non-roman|official) script|russian|macedonian|bulgarian|ukrainian|belarusian|kazakh|kyrgyz|tajik|serbian|(?<!roman )(?<!roman-)(?<!latin )\bscript\b")
CENTRE_HEADER = re.compile(r"centre|center|capital|ppla|\bseat\b|headquarter|chef[- ]lieu")
VARIANT_HEADER = re.compile(r"variant|alternative|other names?|former|also known|spellings|historic|previous")
LOCATION_HEADER = re.compile(r"location|coordinates|co-ordinates|latitude|longitude|\blat\b|position")
OTHER_SCRIPT_HEADER = re.compile(r"tamazight|tifinagh|amazigh|berber")
LONG_HEADER = re.compile(r"long[- ]form|\blong\b(?!itude)|full (?:form|name)|formal|official name")
ENGLISH_HEADER = re.compile(r"english|conventional")
NAME_HEADER = re.compile(r"name|\badm1?\b|province|region|governorate|state|county|district|wilaya|division|unit|"
                         r"prefecture|department|municipalit|oblast|territor|canton|parish|island|atoll|zone")


def column_role(header: str) -> str:
    """What a table column holds, read off its header (`ISO 3166-2 code`, `PPLA Arabic name`, ...)."""
    h = re.sub(r"(?<=[a-z)])\d{1,2}\b", "", (header or "").lower())
    h = " ".join(h.replace("–", "-").replace("—", "-").split())
    if not h:
        return "unknown"
    if re.search(r"\biso\b|3166", h):
        return "iso"
    h = re.sub(r"^\d{1,2}\s+", "", h)                       # a footnote marker before the header
    if re.search(r"\badm2|\badm3|second[- ]order|sub-?divisions|\bcommunes\b|\bno\.", h):
        return "adm2"                                     # Mauritania's `ADM2s PCGN recommended names`
    main = re.sub(r"[(\[][^()\[\]]*[)\]]", " ", h)          # `French name [variant names for reference]`
    centre, variant, loc = CENTRE_HEADER.search(h), VARIANT_HEADER.search(main), LOCATION_HEADER.search(h)
    script = SCRIPT_HEADER.search(h) if not re.search(r"\broman\b|\blatin\b", h) else None
    romanised = re.search(r"romani[sz]", h) and not re.search(r"script|cyrillic|\(romani[sz]ed\)", h)
    if variant and not (centre and loc):
        return "variant"
    if re.search(r"cent(?:re|er)[- ]?point|approximate cent", h):
        return "unit_coords"                              # Sudan's `Approximate centre point of state`
    if re.search(r"name in other languages|local (?:language )?names?|names? in (?:local|national) languages?", h):
        return "local_name"                               # Pakistan's `Urdu: Sindh سندھ`
    if re.search(r"recommended", h) and not script and not CENTRE_HEADER.search(h):
        return "long_form" if LONG_HEADER.search(h) else "name"
    if romanised:                                         # `ADM1 name (romanized Arabic)`, `centre (romanization)`
        return "centre_bgn" if centre else "name_bgn"
    if OTHER_SCRIPT_HEADER.search(h) and not centre:
        return "other_script"
    if centre:
        if script:
            return "centre_script"
        if loc and LOCATION_HEADER.search(main) and not re.search(r"name|roman", h):
            return "centre_coords"
        return "centre"
    if loc:
        return "unit_coords"
    if ENGLISH_HEADER.search(h) and not script:
        return "english"
    if script:
        return "long_form_script" if LONG_HEADER.search(h) else "name_script"
    if LONG_HEADER.search(h):
        return "long_form"
    if re.search(r"bgn", h) and not re.search(r"roman script|french|portuguese|spanish", h):
        return "name_bgn"
    if NAME_HEADER.search(h):
        return "name"
    return "unknown"


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def _is_code_cell(text: str, alpha2: set[str], prefixes: set[str]) -> str | None:
    flat = re.sub(r"\s+", "", text or "")
    m = re.fullmatch(r"([A-Z]{2})-([A-Z0-9]{1,3})\*?", flat)
    if m and (m.group(1) in alpha2 or m.group(1) in prefixes):
        return f"{m.group(1)}-{m.group(2)}"
    return None


NO_CODE = re.compile(r"^(?:n/?a|none|-|–|—|not assigned|no code)$", re.IGNORECASE)


def _row_cells(anchor: Cell, page_cells: list[Cell]) -> list[Cell]:
    """The cells of the anchor's row: on its page, overlapping its height by half the smaller of the two;
    of several in one column (sub-rows of a second-level list) the one overlapping most."""
    out = []
    for c in page_cells:
        if c.free:
            continue
        ov = _overlap(anchor.y0, anchor.y1, c.y0, c.y1)
        if ov >= 0.5 * max(0.1, min(anchor.y1 - anchor.y0, c.y1 - c.y0)):
            out.append(c)
    picked: list[Cell] = []
    for c in sorted(out, key=lambda c: -_overlap(anchor.y0, anchor.y1, c.y0, c.y1)):
        if not any(_overlap(c.x0, c.x1, p.x0, p.x1) > 0.5 * min(c.x1 - c.x0, p.x1 - p.x0) for p in picked):
            picked.append(c)
    return sorted(picked, key=lambda c: c.x0)


@dataclass
class Column:
    x0: float
    x1: float
    header: str = ""
    role: str = "unknown"


def _columns(rows: list[list[Cell]]) -> list[Column]:
    """The columns the rows' cells fall into, by their left edges (within 4 points)."""
    cols: list[Column] = []
    for row in rows:
        for c in row:
            for col in cols:
                if abs(col.x0 - c.x0) < 4 or _overlap(col.x0, col.x1, c.x0, c.x1) > 0.6 * min(col.x1 - col.x0, c.x1 - c.x0):
                    col.x0, col.x1 = min(col.x0, c.x0), max(col.x1, c.x1)
                    break
            else:
                cols.append(Column(c.x0, c.x1))
    return sorted(cols, key=lambda c: c.x0)


def _header_for(cols: list[Column], page_cells: list[Cell], top: float) -> bool:
    """Fill each column's header from the cells just above the table's first row on the page."""
    found = False
    above = [c for c in page_cells if not c.free and c.y0 >= top - 1.5 and c.y0 <= top + 130]
    for col in cols:
        parts = [c for c in above if _overlap(col.x0, col.x1, c.x0, c.x1) > 0.5 * min(col.x1 - col.x0, c.x1 - c.x0)]
        parts.sort(key=lambda c: -c.y1)
        # the header is the band of cells nearest the table: stop at a gap of more than one row
        band, bottom = [], top
        for c in sorted(parts, key=lambda c: c.y0):
            if c.y0 - bottom > 30:
                break
            band.append(c)
            bottom = c.y1
        if band:
            col.header = " ".join(c.text for c in sorted(band, key=lambda c: -c.y1))
            found = True
    return found


def parse_table(cells: list[Cell], alpha2: set[str]) -> tuple[list[Unit], list[str]]:
    """The table layout: one row per unit, the unit's code in a column headed `ISO 3166-2 code`. Rows
    are found from their code cells (and, in the code column, `N/A`); a page's columns from those rows,
    their roles from the header cells above them, carried to a following page that repeats none."""
    prefixes = {k[1][:2] for k in CODE_CORRECTIONS}
    problems: list[str] = []
    pages = sorted({c.page for c in cells})
    by_page = {p: [c for c in cells if c.page == p] for p in pages}
    units: list[Unit] = []
    last_cols: list[Column] = []
    for page in pages:
        pc = by_page[page]
        anchors = [c for c in pc if not c.free and _is_code_cell(c.text, alpha2, prefixes)]
        if not anchors:
            continue
        code_col = (min(a.x0 for a in anchors) - 3, max(a.x1 for a in anchors) + 3)
        anchors += [c for c in pc if not c.free and NO_CODE.match(c.text.strip())
                    and code_col[0] <= c.x0 and c.x1 <= code_col[1]]
        anchors.sort(key=lambda c: -c.y1)
        rows = [_row_cells(a, pc) for a in anchors]
        cols = _columns(rows)
        top = max(a.y1 for a in anchors)
        top = max([top] + [c.y1 for row in rows for c in row])
        if not _header_for(cols, pc, top):
            for col in cols:                                 # a continuation page: the last page's headers
                match = next((lc for lc in last_cols if abs(lc.x0 - col.x0) < 6 or
                              _overlap(lc.x0, lc.x1, col.x0, col.x1) > 0.6 * min(lc.x1 - lc.x0, col.x1 - col.x0)), None)
                if match:
                    col.header = match.header
        for col in cols:
            col.role = column_role(col.header)
        if not any(col.role == "iso" for col in cols):
            for col in cols:
                if col.x0 - 3 <= code_col[0] + 3 and col.x1 >= code_col[1] - 6:
                    col.role = "iso"
        last_cols = cols
        for anchor, row in zip(anchors, rows):
            unit = Unit("table", page)
            for c in row:
                col = next((col for col in cols if _overlap(col.x0, col.x1, c.x0, c.x1) > 0.5 * (c.x1 - c.x0)), None)
                role = col.role if col else "unknown"
                unit.fields.setdefault("cells", "")
                if c is anchor or role == "iso":
                    unit.fields.setdefault("iso_raw", c.text)
                    continue
                unit.fields.setdefault("raw_" + role, c.text)
                if c.markers:
                    unit.notes.append(f"footnote marker {','.join(c.markers)} in the {role} cell")
            unit.fields["headers"] = " | ".join(f"{col.role}={col.header}" for col in cols)
            units.append(unit)
    return units, problems


NAME_ROLES = {"name", "name_script", "name_bgn", "local_name"}
CENTRE_ROLES = {"centre", "centre_script", "centre_coords", "centre_bgn"}


def _aligned(cell: Cell, cols: list[Column]) -> Column | None:
    return next((col for col in cols if _overlap(col.x0, col.x1, cell.x0, cell.x1)
                 > 0.5 * min(cell.x1 - cell.x0, col.x1 - col.x0)), None)


def parse_headed_table(cells: list[Cell]) -> list[Unit]:
    """A first-level table that prints no codes (Mauritania's, Vietnam's, Serbia's, the Philippines'),
    found by its header: a row of at least three cells, the first naming the unit, another a centre or
    a location. Its data rows are the rows below - on later pages too - whose cells fall in its columns,
    until a row that does not."""
    units: list[Unit] = []
    rows = [r for r in _rows(cells) if not r[0].free]
    cols: list[Column] | None = None
    for row in rows:
        roles = [column_role(c.text) for c in row]
        if len(row) >= 3 and roles[0] in NAME_ROLES | {"long_form"} and set(roles) & CENTRE_ROLES:
            cols = [Column(c.x0, c.x1, c.text, r) for c, r in zip(row, roles)]
            continue
        if cols is None:
            continue
        if (len(row) >= 3 and sum(1 for r in roles if r != "unknown") >= 2
                and sum(1 for c in row if re.search(r"\bnames?\b|\bADM\d|\bform\b|script|location", c.text, re.I)) >= 2):
            cols = None                                    # the header of another table: this one has ended
            continue
        placed = [(c, _aligned(c, cols)) for c in row]
        if len(row) < 2 or sum(1 for _, col in placed if col) < max(2, 0.6 * len(row)) or abs(row[0].x0 - cols[0].x0) > 6:
            cols = None if len(row) >= 3 else cols         # another table begins; a stray line is skipped
            continue
        unit = Unit("table", row[0].page)
        for c, col in placed:
            if col is not None:
                unit.fields.setdefault("raw_" + col.role, c.text)
        unit.fields["iso_raw"] = ""
        unit.fields["headers"] = " | ".join(f"{col.role}={col.header}" for col in cols)
        if unit.fields.get("raw_name") or unit.fields.get("raw_name_script") or unit.fields.get("raw_long_form"):
            units.append(unit)
    return units


def _segments(line: str) -> list[tuple[int, int, str]]:
    """A layout-mode line's runs of text separated by two spaces or more, with their columns."""
    return [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+(?: \S+)*", line)]


def parse_text_table(path: Path, alpha2: set[str]) -> list[Unit]:
    """A factfile whose tables Word did not clip (the UAE's, the Central African Republic's): the
    table read off pypdf's layout-mode text, where columns keep their place. Rows are found from their
    code lines; every line between the header and the first blank line after the last code goes to
    the nearest code line (the earlier on a tie: rows are top-aligned); a line's runs go to the header
    column they overlap. Arabic in layout mode is in visual order, so a row's Arabic is taken from the
    plain extraction instead, in the order it prints between the row's code and the one before."""
    import pypdf

    reader = pypdf.PdfReader(str(path))
    prefixes = {k[1][:2] for k in CODE_CORRECTIONS}
    units: list[Unit] = []
    for number, page in enumerate(reader.pages):
        layout = (page.extract_text(extraction_mode="layout") or "").split("\n")
        anchors = [i for i, line in enumerate(layout)
                   if any(_is_code_cell(tok, alpha2, prefixes) for tok in re.findall(r"\b[A-Z]{2}-[A-Z0-9]{1,3}\b", line))]
        if len(anchors) < 2:
            continue
        code_at = {i: next(tok for tok in re.findall(r"\b[A-Z]{2}-[A-Z0-9]{1,3}\b", layout[i])
                           if _is_code_cell(tok, alpha2, prefixes)) for i in anchors}
        code_col = layout[anchors[0]].find(code_at[anchors[0]])
        for i, line in enumerate(layout):                  # `N/A` in the code column is a row too
            if i not in code_at and anchors[0] < i < anchors[-1] + 4:
                m = re.search(r"\bN/A\b", line)
                if m and abs(m.start() - code_col) < 6:
                    anchors.append(i)
                    code_at[i] = "N/A"
        anchors.sort()
        top = anchors[0]
        while top > 0 and layout[top - 1].strip():
            top -= 1
        header = layout[max(0, top - 6):top] if top == anchors[0] else layout[top:anchors[0]]
        if top == anchors[0]:                               # the header sits above a blank line
            h_end = top - 1
            while h_end > 0 and not layout[h_end].strip():
                h_end -= 1
            h_start = h_end
            while h_start > 0 and layout[h_start - 1].strip():
                h_start -= 1
            header = layout[h_start:h_end + 1]
        cols: list[list] = []                               # [start, end, text]
        for line in header:
            for a, b, text in _segments(line):
                for col in cols:
                    if min(b, col[1]) - max(a, col[0]) > 0:
                        col[0], col[1], col[2] = min(a, col[0]), max(b, col[1]), col[2] + " " + text
                        break
                else:
                    cols.append([a, b, text])
        cols.sort()
        roles = [column_role(c[2]) for c in cols]
        bottom = anchors[-1]
        while bottom + 1 < len(layout) and layout[bottom + 1].strip():
            bottom += 1
        rows: dict[int, list[tuple[int, int, int, str]]] = {a: [] for a in anchors}
        for i in range(anchors[0], bottom + 1):            # the header is never a row's
            if not layout[i].strip():
                continue
            nearest = min(anchors, key=lambda a: (abs(a - i), a))
            for a, b, text in _segments(layout[i]):
                rows[nearest].append((i, a, b, text))
        plain = page.extract_text() or ""
        plain_codes = [m for m in re.finditer(r"\b[A-Z]{2}-[A-Z0-9]{1,3}\b|\bN/A\b", plain)]
        prev_end = 0
        arabic_by_code: dict[str, str] = {}
        for m in plain_codes:
            chunk = " ".join(plain[prev_end:m.start()].splitlines()[-6:])     # the row's own lines
            words = [clean_text(w) for w in chunk.split() if ARABIC_CHARS.search(w)]
            arabic_by_code.setdefault(m.group(0), " ".join(words))
            prev_end = m.end()
        for a in anchors:
            unit = Unit("table", number)
            unit.fields["iso_raw"] = code_at[a]
            for col, role in zip(cols, roles):
                parts = [" ".join(ARABIC_CHARS.sub(" ", t).split()) for i, s, e, t in sorted(rows[a])
                         if min(e, col[1]) - max(s, col[0]) > 0 and t != code_at[a]]
                parts = [t for t in parts if t]
                if parts and role not in ("iso", "unknown", "adm2", "variant"):
                    unit.fields.setdefault("raw_" + role, " ".join(parts))
            script = arabic_by_code.get(code_at[a], "")
            if script:
                key = "raw_name_script" if "raw_name_script" not in unit.fields else "raw_long_form_script"
                unit.fields[key] = script
                unit.notes.append("Arabic taken from the plain extraction (no table cells in this PDF)")
            unit.fields["headers"] = " | ".join(f"{r}={c[2]}" for c, r in zip(cols, roles))
            units.append(unit)
    return units


BLOCK_HEAD = re.compile(r"^(?P<name>[^()]+?)\s*(?P<coords>\([^()]*\d\s*[°˚º][^()]*\))\s*(?P<script>.*)$")


def parse_blocks(cells: list[Cell]) -> list[Unit]:
    """Units printed as blocks of single cells (Bahrain's): `Al ‘Āşimah (26°13'N 50°35'E) العاصمة`,
    then `Full form: Muḩāfaz̧at al ‘Āşimah; محافظة العاصمة`."""
    units: list[Unit] = []
    seq = [c for c in cells if not c.free]
    for i, c in enumerate(seq[:-1]):
        m = BLOCK_HEAD.match(c.text)
        nxt = seq[i + 1].text
        if not m or not re.match(r"^\s*Full form\s*:", nxt):
            continue
        unit = Unit("table", c.page)
        unit.fields["raw_name"] = m.group("name") + " " + m.group("coords")
        if m.group("script"):
            unit.fields["raw_name_script"] = m.group("script")
        full = re.sub(r"^\s*Full form\s*:\s*", "", nxt)
        roman, _, script = full.partition(";")
        unit.fields["raw_long_form"] = roman.strip()
        if script.strip():
            unit.fields["raw_long_form_script"] = script.strip()
        unit.fields["iso_raw"] = ""
        unit.fields["headers"] = "blocks"
        units.append(unit)
    return units


TAIL_NOTES = re.compile(r"\s*\b(?:Alternative (?:name|spellings?)|Variant (?:name|spellings?)|English translation|"
                        r"Also known as|Formerly|Previously)\b.*$", re.IGNORECASE)
LONG_FORM_ROMAN = re.compile(r"\s+((?:Gouvernorat|Province|Région|Region|Wilaya|Préfecture|Département|Governorate|"
                             r"District|Municipalité|Municipality)\s+(?:de|du|des|d[’']|of)(?:\b|(?=\w)).*)$")
ARABIC_GENERIC = re.compile(r"^(?:ولاية|ولايت|محافظة|منطقة|إقليم|اقليم|بلدية|مدينة|شعبية|استان|مقاطعة|لواء|ولسوالی)\s")
LANGUAGE_LABEL = re.compile(r"^\s*:?\s*(?:(?:Urdu|Pashto|Pashtu|Baluchi|Balochi|Sindhi|Punjabi|Shina|Balti|Kashmiri|Arabic|"
                            r"Dari|Persian|Kurdish|Saraiki|Brahui)(?:\s*(?:and|,|/)\s*)?)+\s*:?\s*")


def _tail_notes(text: str) -> tuple[str, str]:
    """A name cell's own name, less the `Alternative name: Green Mountain` lines printed beneath it."""
    m = TAIL_NOTES.search(text or "")
    if not m:
        return text or "", ""
    return text[:m.start()].strip(), " ".join(m.group(0).split())


def finish_table(unit: Unit) -> Unit:
    """A table row's cells turned into the row's fields."""
    f, out = unit.fields, Unit(unit.layout, unit.page, {}, list(unit.notes))
    out.fields["iso_raw"] = f.get("iso_raw", "")
    raw_name, tail = _tail_notes(f.get("raw_name", ""))
    if tail:
        out.notes.append(f"name cell also prints: {tail[:120]}")
    if f.get("raw_local_name"):                          # `Baluchi and Urdu: Balochistān بلوچستان`
        script, roman, latin = script_and_roman(f["raw_local_name"])
        f.setdefault("raw_name_script", script)
        roman_local = LANGUAGE_LABEL.sub("", latin).strip(" :")
        if roman_local:
            f.setdefault("raw_name_bgn", roman_local)
            out.notes.append(f"local name printed as {' '.join(f['raw_local_name'].split())[:80]!r}")
    name, ncoords, nnotes = clean_name(raw_name)
    out.notes += [f"name: {n}" for n in nnotes]
    m = LONG_FORM_ROMAN.search(name)
    if m and not f.get("raw_long_form"):                 # Tunisia's `Ariana Gouvernorat de l’Ariana`
        f["raw_long_form"] = m.group(1)
        name = name[:m.start()].strip()
    # a name cell may hold the script name beneath the Roman one (Libya's `Al Buţnān ... البطنان`)
    if non_latin(name):
        script, roman, latin = script_and_roman(name)
        name = latin
        f.setdefault("raw_name_script", script)
    name_head, name_extra = outside_brackets(name)
    _set(out, "name", name)
    _coords_into(out, "unit", ncoords, "name")
    if f.get("raw_unit_coords"):
        _coords_into(out, "unit", strip_coords(f["raw_unit_coords"])[1], "unit location")
    for role, script_key, bgn_key in (("name_script", "name_script", "name_bgn"),
                                      ("long_form_script", "long_form_script", "long_form_bgn"),
                                      ("centre_script", "centre_script", "centre_bgn")):
        raw = f.get("raw_" + role, "")
        if not raw:
            continue
        text, coords, _ = clean_name(raw)
        if role == "centre_script":
            _coords_into(out, "centre", coords, "centre script cell")
        script, roman, latin = script_and_roman(text)
        _set(out, script_key, script)
        if roman:
            _set(out, bgn_key, clean_name(roman)[0])
    if f.get("raw_name_bgn"):
        _set(out, "name_bgn", outside_brackets(_tail_notes(clean_name(f["raw_name_bgn"])[0])[0])[0])
        _set(out, "name", out.fields.get("name_bgn", ""))   # Russia's table: a romanization, no other Roman name
    if f.get("raw_long_form"):
        _set(out, "long_form", clean_name(f["raw_long_form"])[0])
    if f.get("raw_english"):
        out.notes.append("English name " + clean_name(f["raw_english"])[0])
    centre_raw, ctail = _tail_notes(f.get("raw_centre", "") or f.get("raw_centre_bgn", ""))
    if ctail:
        out.notes.append(f"centre cell also prints: {ctail[:120]}")
    if f.get("raw_centre_bgn"):
        _set(out, "centre_bgn", outside_brackets(clean_name(f["raw_centre_bgn"])[0])[0])
    centre, ccoords, cnotes = clean_name(centre_raw)
    out.notes += [f"centre: {n}" for n in cnotes]
    if non_latin(centre):
        script, roman, latin = script_and_roman(centre)
        centre = latin
        _set(out, "centre_script", script)
    if re.fullmatch(r"n/?a|none|-|–", centre, re.IGNORECASE):
        out.notes.append(f"centre printed as {centre!r}")
        centre = ""
    _set(out, "centre", centre)
    _coords_into(out, "centre", ccoords, "centre")
    if f.get("raw_centre_coords"):
        _coords_into(out, "centre", strip_coords(f["raw_centre_coords"])[1], "centre location")
    # a script name that opens with the unit's generic (`ولاية أريانة`) is the long form
    if (ARABIC_GENERIC.match(out.fields.get("name_script", "")) and not out.fields.get("long_form_script")):
        out.fields["long_form_script"] = out.fields.pop("name_script")
        if out.fields.get("name_bgn"):
            out.fields["long_form_bgn"] = out.fields.pop("name_bgn")
        out.notes.append("the script name printed is the long form (it opens with the generic)")
    # the BGN/PCGN form of a Roman-script cell, where the row has the script form and nothing else gives it
    if out.fields.get("name_script") and not out.fields.get("name_bgn"):
        out.fields["name_bgn_from_heading"] = name_head
    if out.fields.get("centre_script") and not out.fields.get("centre_bgn") and centre:
        out.fields["centre_bgn_from_heading"] = outside_brackets(centre)[0]
    out.fields["headers"] = f.get("headers", "")
    return out


# ------------------------------------------------------------------------------------------ the driver

# A table's Roman-script name column that is itself the BGN/PCGN romanisation of the script column
# beside it, read off the factfile's own romanization note: never assumed for a factfile not listed.
# The rows: assets/notes/card_rulings.tsv, rows `pcgn-name-is-bgn`.
NAME_IS_BGN: dict[str, str] = _judgements.loaded()['pcgn.NAME_IS_BGN']
# A record layout whose heading is not the BGN/PCGN form of the script name.
# The rows: assets/notes/card_rulings.tsv, rows `pcgn-heading-not-bgn`.
HEADING_NOT_BGN: dict[str, str] = _judgements.loaded()['pcgn.HEADING_NOT_BGN']

NUMBER_WORDS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen twenty".split())}
NUMBER_WORDS.update({"thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80})
STATED = re.compile(
    r"\b(\d{1,3}|(?:twenty|thirty|forty|fifty|sixty|seventy|eighty)(?:[- ](?:one|two|three|four|five|six|seven|"
    r"eight|nine))?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|"
    r"sixteen|seventeen|eighteen|nineteen)\s+(?:\w+\s+){0,3}?"
    r"(first[- ]order|first[- ]level|ADM1s?|provinces|regions|governorates|states|counties|districts|wilayas?|"
    r"wilayat|prefectures|departments|départements|municipalities|oblasts|voivodeships|cantons|parishes|"
    r"atolls|divisions|mohafazats|muhafazat|emirates|territories|marzer|velayats|regions|krajs?|okrugs|"
    r"dzongkhags|aimags|islands|zones)\b", re.IGNORECASE)


def _number(word: str) -> int | None:
    word = word.lower()
    if word.isdigit():
        return int(word)
    parts = re.split(r"[- ]", word)
    try:
        return sum(NUMBER_WORDS[p] for p in parts)
    except KeyError:
        return None


def units_stated(cells: list[Cell]) -> tuple[str, str]:
    """How many first-level units the factfile's prose says there are, and the sentence it says it in
    (`... is divided into 27 governorates ...`): the first statement on the first pages that names one."""
    for c in cells:
        if not c.free and len(c.text) < 40:
            continue
        for m in STATED.finditer(c.text):
            n = _number(m.group(1))
            if n and 2 <= n <= 200 and re.search(r"divided|consists|comprises|there are|first[- ]order|ADM1|"
                                                 r"administrative", c.text, re.IGNORECASE):
                return str(n), f"p{c.page + 1}: {m.group(0)}"
    return "", ""


def layout_of(cells: list[Cell]) -> str:
    """`record` where key cells (`ISO 3166-2 code` beside a code) repeat, else `table`."""
    keys = 0
    for row in _rows(cells):
        if not row[0].free and key_role(row[0].text) == "iso" and len(row) > 1 and code_tokens(row[1].text, set()):
            keys += 1
    return "record" if keys >= 2 else "table"


def _fix_code(country: str, printed: str, alpha2_to3: dict[str, str]) -> tuple[str, str, str]:
    """(code as printed, corrected code or '', note) for one printed code cell."""
    codes = code_tokens(printed, set())
    if not codes:
        flat = " ".join(printed.split())
        return "", "", (f"no code printed ({flat!r})" if flat else "no code printed")
    code = codes[0]
    note = "" if len(codes) == 1 else f"several codes printed: {' '.join(codes)}"
    for c3 in [country] + list(alpha2_to3.values()):
        fix = CODE_CORRECTIONS.get((c3, code))
        if fix:
            return code, fix[0], f"code corrected to {fix[0]}: {fix[1]}"
    if code[:2] not in alpha2_to3:
        note = (note + "; " if note else "") + f"prefix {code[:2]} is not the factfile's country"
    return code, "", note


def extract_factfile(path: Path, cite: str = "", cells: list[Cell] | None = None) -> tuple[list[dict], dict]:
    """Every first-level unit one factfile lists, as rows, and the factfile's summary row."""
    stem = Path(path).stem
    countries = factfile_countries(stem)
    alpha2_to3 = _alpha2(countries)
    cells = pdf_cells(path) if cells is None else cells
    layout = layout_of(cells)
    problems: list[str] = []
    if not countries:
        problems.append("no country known for this file stem")
    if layout == "record":
        units = [finish_record(u) for u in parse_records(cells)]
    else:
        raw, problems_t = parse_table(cells, set(alpha2_to3))
        problems += problems_t
        if not raw and not any(not c.free for c in cells):   # Word clipped no cell: the layout text
            raw = parse_text_table(path, set(alpha2_to3))
            layout = "text-table" if raw else layout
        if not raw:                         # no code column: heading blocks, or a table found by its header
            raw = parse_blocks(cells)
            layout = "blocks" if raw else layout
        if not raw:
            raw = parse_headed_table(cells)
            layout = "table-no-codes" if raw else layout
        units = [finish_table(u) for u in raw]
    rows, seen = [], set()
    for u in units:
        f = u.fields
        printed, fixed, code_note = _fix_code(countries[0] if countries else "", f.get("iso_raw", ""), alpha2_to3)
        code = fixed or printed
        country = alpha2_to3.get(code[:2], countries[0] if len(countries) == 1 else "") if code else (
            countries[0] if len(countries) == 1 else "")
        if code and code in seen:
            problems.append(f"{code} listed twice; the second kept with a note")
            u.notes.append("listed twice in the factfile")
        seen.add(code)
        notes = ([code_note] if code_note else []) + u.notes
        name_bgn, centre_bgn = f.get("name_bgn", ""), f.get("centre_bgn", "")
        if layout == "record" and country in HEADING_NOT_BGN:
            name_bgn = centre_bgn = ""
            notes.append(HEADING_NOT_BGN[country])
        if layout in ("table", "blocks", "table-no-codes") and country in NAME_IS_BGN:
            if not name_bgn and f.get("name_bgn_from_heading"):
                name_bgn = f["name_bgn_from_heading"]
            if not centre_bgn and f.get("centre_bgn_from_heading"):
                centre_bgn = f["centre_bgn_from_heading"]
            if f.get("long_form") and f.get("long_form_script") and not f.get("long_form_bgn"):
                f["long_form_bgn"] = f["long_form"]
        if not f.get("name") and not code:
            continue
        rows.append({
            "factfile": Path(path).name, "cite": cite, "country_iso3": country, "layout": layout,
            "iso3166_2": printed, "iso_fixed": fixed if fixed != printed else "",
            "name": f.get("name", ""), "name_bgn": name_bgn, "name_script": f.get("name_script", ""),
            "long_form": f.get("long_form", ""), "long_form_script": f.get("long_form_script", ""),
            "unit_lat": f.get("unit_lat", ""), "unit_lon": f.get("unit_lon", ""),
            "centre": f.get("centre", ""), "centre_bgn": centre_bgn, "centre_script": f.get("centre_script", ""),
            "centre_lat": f.get("centre_lat", ""), "centre_lon": f.get("centre_lon", ""),
            "note": "; ".join(dict.fromkeys(n for n in notes if n)),
            "long_form_bgn": f.get("long_form_bgn", ""), "page": str(u.page + 1),
        })
    stated, where = units_stated(cells)
    if stated and int(stated) != len(rows):
        problems.append(f"the factfile states {stated}, {len(rows)} rows extracted")
    if not rows:
        problems.append("no first-level table or record found")
    summary = {
        "factfile": Path(path).name, "country_iso3": " ".join(countries), "layout": layout if rows else "",
        "units_found": str(len(rows)), "with_code": str(sum(1 for r in rows if r["iso3166_2"])),
        "with_script": str(sum(1 for r in rows if r["name_script"] and r["name_bgn"])),
        "with_centre_coords": str(sum(1 for r in rows if r["centre_lat"])),
        "units_stated": stated, "stated_where": where, "problems": "; ".join(problems),
    }
    return rows, summary


def _write_tsv(path: Path, columns: tuple[str, ...], rows: list[dict]) -> None:
    part = Path(str(path) + ".part")
    with io.open(part, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_NONE, escapechar="\\")
        writer.writerow(columns)
        for row in rows:
            writer.writerow([" ".join(str(row.get(c, "")).replace("\t", " ").split()) for c in columns])
    part.replace(path)


def extract(dest: Path = DEST, only: list[str] | None = None, log=print) -> tuple[list[dict], list[dict]]:
    """Every factfile's first-level units into ``adm1.tsv``, and one summary row per factfile."""
    dest = Path(dest)
    index = load_index(dest)
    rows, summaries = [], []
    for entry in sorted(index.values(), key=lambda r: r["file"]):
        if "superseded" in entry.get("note", ""):
            continue
        path = dest / entry["file"]
        if only and not any(o.lower() in path.stem.lower() for o in only):
            continue
        try:
            got, summary = extract_factfile(path, entry.get("cite", ""))
        except Exception as exc:                       # one unreadable file is reported, not fatal
            got, summary = [], {"factfile": path.name, "country_iso3": " ".join(factfile_countries(path.stem)),
                                "units_found": "0", "problems": f"extraction failed: {type(exc).__name__}: {exc}"}
        rows.extend(got)
        summaries.append(summary)
        log(f"  {path.name}: {summary['units_found']} units ({summary.get('layout', '')})"
            + (f"  [{summary['problems']}]" if summary.get("problems") else ""))
    if not only:
        _write_tsv(dest / ADM1_FILE, ADM1_COLUMNS, rows)
        _write_tsv(dest / SUMMARY_FILE, SUMMARY_COLUMNS, summaries)
    return rows, summaries


# ============================================================================ the join and the measurement
#
# A factfile row reaches a card through its ISO 3166-2 code only, never through a name: the card whose
# `iso3166_2` is the code, else whose crosswalk key is, else whose ISO candidate is; a code the register
# has since replaced (`iso3166_2.RENAMED`) is followed to its successor first, and a card's own
# `former_codes` are honoured; a card whose own code is the ISO code is the last resort. A row with no
# code is listed for a person with the card its name would point at - a pointer, never a join.

KEYS = Path("reports/keys.tsv")
NOTES = datasets.resolve("assets/notes/regions.tsv")
MEASURE_REPORT = Path("reports/pcgn_measure.json")
DISAGREEMENTS = Path("reports/pcgn_disagreements.tsv")
DISAGREEMENT_COLUMNS = ("code", "field", "kind", "pcgn", "ours", "distance_km", "cite", "factfile", "page",
                        "iso3166_2", "note")
JOIN_ORDER = ("iso3166_2", "crosswalk_key", "iso_candidate", "renamed", "former_codes", "card_code")
# The rows: assets/notes/dataset_codes.tsv, rows `pcgn card-country`.
CARD_COUNTRY = _judgements.loaded()['pcgn.CARD_COUNTRY']
NEAR_KM, FAR_KM = 2.0, 10.0

ARABIC_MARKS = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭـ‌‍‎‏]")
ARABIC_FOLD = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ی": "ي", "ک": "ك", "ۀ": "ه",
                             "ة": "ه", "ؤ": "و", "ئ": "ي"})


def fold_script(text: str) -> str:
    """A native-script name folded for comparison: NFKC, Arabic vowel marks and tatweel removed, the
    alef-hamza forms as bare alef, Persian and Arabic yeh and kaf as one, spaces collapsed."""
    text = unicodedata.normalize("NFKC", text or "")
    text = ARABIC_MARKS.sub("", text).translate(ARABIC_FOLD)
    return " ".join(text.split()).casefold()


def _read_tsv(path: Path) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    with io.open(path, encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t", quoting=csv.QUOTE_NONE))


class CardIndex:
    """`reports/keys.tsv` indexed by every code a card is known by."""

    def __init__(self, rows: list[dict], renamed: dict[str, str] | None = None):
        self.rows = {r["code"]: r for r in rows}
        self.by: dict[str, dict[str, list[str]]] = {k: {} for k in JOIN_ORDER}
        for r in rows:
            for key in ("iso3166_2", "crosswalk_key", "iso_candidate"):
                if r.get(key):
                    self.by[key].setdefault(r[key], []).append(r["code"])
            for old in (r.get("former_codes") or "").replace(",", " ").split():
                self.by["former_codes"].setdefault(old, []).append(r["code"])
            self.by["card_code"].setdefault(r["code"], []).append(r["code"])
        self.renamed = dict(renamed or {})

    def join(self, code: str) -> tuple[str, str]:
        """(card code, the key it joined on) or ('', why not)."""
        if not code:
            return "", "no code"
        tried = [code]
        if code in self.renamed:
            tried.append(self.renamed[code])
        for key in ("iso3166_2", "crosswalk_key", "iso_candidate"):
            for i, c in enumerate(tried):
                cards = self.by[key].get(c, [])
                if len(cards) == 1:
                    return cards[0], key if i == 0 else f"renamed->{key}"
                if len(cards) > 1:
                    return "", f"{key} {c} names {len(cards)} cards"
        for key in ("former_codes", "card_code"):
            cards = self.by[key].get(code, [])
            if len(cards) == 1:
                return cards[0], key
        return "", "no card carries the code"

    def level1(self, country: str) -> list[str]:
        return sorted(c for c, r in self.rows.items() if r.get("level") == "1" and r.get("parent") == country)


class KeysMissing(FileNotFoundError):
    """The report that joins a PCGN row to its card (`KEYS`) is not there: without it every row would be left out."""


def load_cards(keys: Path = KEYS) -> CardIndex:
    from . import iso3166_2

    renamed = {old: new for old, new in getattr(iso3166_2, "RENAMED", {}).items() if isinstance(new, str)}
    return CardIndex(_read_tsv(keys), renamed)


def name_pointer(row: dict, cards: CardIndex, notes) -> str:
    """For a row with no code: the card of the factfile's country whose `placeEng` folds to the row's name.
    A pointer for a person to check, never a join."""
    from .text import fold_tight

    want = fold_tight(row.get("name", ""))
    country = CARD_COUNTRY.get(row.get("country_iso3", ""), row.get("country_iso3", ""))
    hits = [c for c in cards.level1(country) if want and (fold_tight(notes.for_code(c).get("placeEng", "")) == want
                                                          or fold_tight(notes.for_code(c).get("placeEng", "")).startswith(want))]
    return " ".join(hits)


def parse_capital_coord(cell: str) -> list[tuple[float, float]]:
    out = []
    for part in (cell or "").split(" / "):
        m = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*", part)
        if m:
            out.append((float(m.group(1)), float(m.group(2))))
    return out


def _names_city(pcgn_names: list[str], city: str) -> str:
    """`same` where a PCGN form folds to the city's name, `near` where it is a near-spelling, else ''."""
    from .capitalpick import names_exactly, near_spelling

    names = [n for n in pcgn_names if n]
    if names_exactly(names, city):
        return "same"
    if near_spelling(names, city):
        return "near"
    return ""


def _centre_names(row: dict) -> list[str]:
    centre = row.get("centre", "")
    head, brackets = outside_brackets(centre)
    names = [centre, head, row.get("centre_bgn", "")] + brackets
    for part in re.split(r"\s*/\s*|\s*;\s*", head):
        names.append(part)
    return [n for n in dict.fromkeys(n.strip() for n in names) if n]


class _Notes:
    """The master file through :func:`src.notedata.read_table`, as written: a `-` cell is a decided blank,
    not a value; read only."""

    def __init__(self, path: Path):
        from . import notedata

        header, raw = notedata.read_table(Path(path))
        self.rows: dict[str, dict[str, str]] = {}
        self.blanks: dict[str, set[str]] = {}
        for line in raw:
            row = {h: (line[i].strip() if i < len(line) else "") for i, h in enumerate(header)}
            code = row.get(notedata.CODE_COLUMN, "")
            if not code:
                continue
            self.rows[code] = {k: v for k, v in row.items() if v and v != notedata.SENTINEL}
            self.blanks[code] = {k for k, v in row.items() if v == notedata.SENTINEL}

    def for_code(self, code: str) -> dict[str, str]:
        return self.rows.get(code, {})

    def decided(self, code: str, field_name: str) -> bool:
        return bool(self.rows.get(code, {}).get(field_name)) or field_name in self.blanks.get(code, set())


def measure(adm1: Path = DEST / ADM1_FILE, keys: Path = KEYS, notes_path: Path = NOTES,
            report: Path = MEASURE_REPORT, disagreements: Path = DISAGREEMENTS) -> dict:
    """Join ``adm1.tsv`` to the cards on codes and compare what both say. Reads the notes, the capital
    points and the keys; writes only the two reports."""
    from . import capitalpick

    rows = _read_tsv(adm1)
    if not rows:
        raise PcgnProblem(f"{adm1} is empty or missing: run --extract first")
    cards = load_cards(keys)
    notes = _Notes(notes_path)
    points_path = capitalpick.table_path(notes_path)
    points = capitalpick.load(points_path)
    points_by_code: dict[str, list[dict]] = {}
    for (code, _city), prow in points.items():
        points_by_code.setdefault(code, []).append(prow)

    out: dict = {"inputs": {
        "adm1": str(adm1), "adm1_rows": len(rows), "keys": str(keys), "notes": str(notes_path),
        "capital_points": str(points_path),
        "capital_points_mtime": (datetime.fromtimestamp(points_path.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")
                                 if points_path.exists() else ""),
        "capital_points_rows": len(points)}}
    join = {"rows": len(rows), "joined": 0, "by_key": {}, "unjoined": [], "name_only": [], "factfiles": {}}
    dis: list[dict] = []
    counts = {k: {} for k in ("placeOri", "capitalEng", "capitalOri", "capitalCoord", "r1")}

    def bump(group: str, key: str, n: int = 1):
        counts[group][key] = counts[group].get(key, 0) + n

    joined: dict[str, list[dict]] = {}
    for r in rows:
        ff = join["factfiles"].setdefault(r["factfile"], {"country": r["country_iso3"], "rows": 0, "joined": 0,
                                                          "by_key": {}, "unjoined": 0, "name_only": 0})
        ff["rows"] += 1
        code = r.get("iso_fixed") or r.get("iso3166_2")
        card, how = cards.join(code)
        if card:
            join["joined"] += 1
            ff["joined"] += 1
            join["by_key"][how] = join["by_key"].get(how, 0) + 1
            ff["by_key"][how] = ff["by_key"].get(how, 0) + 1
            joined.setdefault(card, []).append(r)
            r["_card"] = card
        elif not code:
            ff["name_only"] += 1
            join["name_only"].append({"factfile": r["factfile"], "name": r["name"], "country": r["country_iso3"],
                                      "printed": r.get("note", ""), "card_a_name_would_point_at": name_pointer(r, cards, notes)})
        else:
            ff["unjoined"] += 1
            join["unjoined"].append({"factfile": r["factfile"], "code": code, "name": r["name"], "why": how})
    for ff_name, ff in join["factfiles"].items():
        country = CARD_COUNTRY.get(ff["country"], ff["country"])
        reached = {r["_card"] for r in rows if r["factfile"] == ff_name and r.get("_card")}
        ff["cards_not_reached"] = [c for c in cards.level1(country) if c not in reached] if country else []
    multi = {c: len(v) for c, v in joined.items() if len(v) > 1}
    join["cards_with_several_rows"] = multi

    def add(code, field_name, kind, pcgn_value, ours, r, km=None, note=""):
        dis.append({"code": code, "field": field_name, "kind": kind, "pcgn": pcgn_value, "ours": ours,
                    "distance_km": "" if km is None else f"{km:.1f}", "cite": r.get("cite", ""),
                    "factfile": r.get("factfile", ""), "page": r.get("page", ""),
                    "iso3166_2": r.get("iso_fixed") or r.get("iso3166_2", ""), "note": note})

    for card, rs in sorted(joined.items()):
        r = rs[0]
        mine = notes.for_code(card)
        # placeOri, script countries only
        script_forms = [r.get("name_script", ""), r.get("long_form_script", "")]
        if any(non_latin(s) for s in script_forms):
            ours = mine.get("placeOri", "")
            if not ours:
                bump("placeOri", "ours empty")
            else:
                halves = [fold_script(h) for h in ours.split(" / ")]
                theirs = {fold_script(s) for s in script_forms if s}
                tight = {t.replace(" ", "") for t in theirs}
                if any(h in theirs for h in halves):
                    bump("placeOri", "agree")
                elif any(h.replace(" ", "") in tight for h in halves):
                    bump("placeOri", "agree-but-spacing")
                elif any(t and (h.endswith(" " + t) or h.startswith(t + " ")) for h in halves for t in theirs):
                    bump("placeOri", "agree-with-type-word")      # ours `ولاية أدرار`, the factfile's `أدرار`
                else:
                    bump("placeOri", "differ")
                    add(card, "placeOri", "placeOri-differs", " | ".join(s for s in script_forms if s), ours, r)
        # capitalEng against the centre
        capital = mine.get("capitalEng", "")
        cities = capitalpick.cities_of(capital)
        centre_names = _centre_names(r)
        verdict = ""
        if not r.get("centre"):
            bump("capitalEng", "pcgn gives no centre")
        elif not cities:
            bump("capitalEng", "ours empty or '-'")
            if capital == "" and not notes.decided(card, "capitalEng"):
                add(card, "capitalEng", "we-have-none", r["centre"], capital, r)
        else:
            verdicts = [_names_city(centre_names, c) for c in cities]
            verdict = "same" if "same" in verdicts else ("near" if "near" in verdicts else "")
            bump("capitalEng", verdict or "differ")
            if not verdict:
                add(card, "capitalEng", "capital-differs", r["centre"], capital, r)
        # capitalOri against the centre in script
        if non_latin(r.get("centre_script", "")):
            ours = mine.get("capitalOri", "")
            if not ours:
                bump("capitalOri", "ours empty")
            elif fold_script(r["centre_script"]) in {fold_script(h) for h in ours.split(" / ")}:
                bump("capitalOri", "agree")
            elif fold_script(r["centre_script"]).replace(" ", "") in {fold_script(h).replace(" ", "") for h in ours.split(" / ")}:
                bump("capitalOri", "agree-but-spacing")
            else:
                bump("capitalOri", "differ")
                if verdict:
                    add(card, "capitalOri", "capitalOri-differs", r["centre_script"], ours, r)
        # capitalCoord against the centre's point
        if r.get("centre_lat"):
            lat, lon = float(r["centre_lat"]), float(r["centre_lon"])
            ours_pts = parse_capital_coord(mine.get("capitalCoord", ""))
            if not ours_pts:
                bump("capitalCoord", "ours empty")
            else:
                km = min(capitalpick.haversine_km(lat, lon, a, b) for a, b in ours_pts)
                band = "within 2 km" if km <= NEAR_KM else ("within 10 km" if km <= FAR_KM else "beyond 10 km")
                bump("capitalCoord", band)
                if km > FAR_KM and verdict:
                    add(card, "capitalCoord", "coord-far", f"{lat:.6f}, {lon:.6f}", mine.get("capitalCoord", ""), r, km)
            # R1: the decided point, or the lack of one
            prow = points_by_code.get(card, [])
            for city in cities:
                if _names_city(centre_names, city) == "":
                    continue
                prs = [p for p in prow if capitalpick.base_name(p["city"]) == city or p["city"] == city]
                pr = prs[0] if prs else None
                if pr and pr["outcome"] == capitalpick.POINT:
                    km = capitalpick.haversine_km(lat, lon, float(pr["lat"]), float(pr["lon"]))
                    bump("r1", "decided point within 10 km" if km <= FAR_KM else "decided point beyond 10 km")
                    if km > FAR_KM:
                        add(card, "capitalPoint", "r1-point-far", f"{lat:.6f}, {lon:.6f} ({r['centre']})",
                            f"{pr['lat']}, {pr['lon']} ({pr['source']})", r, km)
                else:
                    state = "question" if pr else "no row"
                    bump("r1", f"no decided point ({state}): PCGN places it")
                    km = None
                    if pr and pr.get("lat"):
                        km = capitalpick.haversine_km(lat, lon, float(pr["lat"]), float(pr["lon"]))
                    add(card, "capitalPoint", f"r1-no-point-{state.replace(' ', '-')}",
                        f"{lat:.6f}, {lon:.6f} ({r['centre']})", f"{pr['lat']}, {pr['lon']}" if pr and pr.get("lat") else "",
                        r, km, note=(pr or {}).get("#why", "")[:200])
    # capitals with no decided point at all, and how many PCGN reaches
    no_point = []
    for code, mine in notes.rows.items():
        for city in capitalpick.cities_of(mine.get("capitalEng", "")):
            prs = [p for p in points_by_code.get(code, []) if capitalpick.base_name(p["city"]) == city or p["city"] == city]
            if not prs or prs[0]["outcome"] != capitalpick.POINT:
                no_point.append((code, city, "question" if prs else "no row"))
    reached = {(d["code"]) for d in dis if d["kind"].startswith("r1-no-point")}
    counts["r1"]["capitals without a decided point"] = len(no_point)
    counts["r1"]["of which question rows"] = sum(1 for n in no_point if n[2] == "question")
    counts["r1"]["of which no row"] = sum(1 for n in no_point if n[2] == "no row")
    counts["r1"]["of those PCGN places"] = sum(1 for n in no_point if n[0] in reached)
    out["join"] = join
    out["counts"] = counts
    out["disagreements"] = {k: sum(1 for d in dis if d["kind"] == k) for k in sorted({d["kind"] for d in dis})}
    Path(report).parent.mkdir(parents=True, exist_ok=True)
    Path(report).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    _write_tsv(Path(disagreements), DISAGREEMENT_COLUMNS, sorted(dis, key=lambda d: (d["kind"], d["code"])))
    return out


# --- the factfile's centres as one of R1's opinions (ruled 2026-10-21 by Jens Nordmark (@nordmarj)) -----

BAD_ROWS = datasets.resolve("assets/notes/pcgn_bad_rows.tsv")
BAD_ROW_COLUMNS = ("factfile", "iso3166_2", "kind", "printed", "reason", "evidence", "#note")
BAD_ROW_KINDS = ("factfile-error", "extraction-error")


def load_bad_rows(path: Path = BAD_ROWS) -> dict[tuple[str, str], dict]:
    """``(factfile, printed code or "*") -> row`` of `assets/notes/pcgn_bad_rows.tsv`: factfile rows whose
    centre point R1 must not read - a point the factfile prints wrongly (`factfile-error`), or one our
    extraction reads wrongly. Every problem is reported at once."""
    path = Path(path)
    if not path.exists():
        return {}
    rows = _read_tsv(path)
    problems, out = [], {}
    for n, r in enumerate(rows, start=2):
        missing = [c for c in BAD_ROW_COLUMNS if c not in r]
        if missing:
            raise PcgnProblem(f"{path}: missing column(s) {', '.join(missing)}")
        if r["kind"] not in BAD_ROW_KINDS:
            problems.append(f"line {n}: kind {r['kind']!r} is not one of {BAD_ROW_KINDS}")
        if not r["factfile"] or not r["iso3166_2"] or not r["reason"] or not r["evidence"]:
            problems.append(f"line {n}: factfile, iso3166_2, reason and evidence are all needed")
        key = (r["factfile"], r["iso3166_2"])
        if key in out:
            problems.append(f"line {n}: {key} is listed twice")
        out[key] = r
    if problems:
        raise PcgnProblem(f"{path}: " + "; ".join(problems))
    return out


def centre_points(adm1: Path = DEST / ADM1_FILE, keys: Path = KEYS, bad: Path = BAD_ROWS) -> dict[str, list[dict]]:
    """``card code -> [{lat, lon, names, cite}]``: each factfile row with a centre point, joined to its card
    on codes (:meth:`CardIndex.join`, never a name), less the rows `pcgn_bad_rows.tsv` names. The cite is
    the factfile's ``web:<sha16>`` and the row: ``web:<sha16> (<factfile> p.<page>, <code> centre <name>)``.
    Raises :class:`KeysMissing` where there are rows and no ``keys`` to join them by."""
    bad_rows = load_bad_rows(bad)
    rows = _read_tsv(Path(adm1))
    if rows and not Path(keys).exists():
        raise KeysMissing(f"{keys} is missing, so no PCGN centre point can be joined to its card; write it first "
                          "(python -m src.keys --write)")
    cards = load_cards(keys)
    out: dict[str, list[dict]] = {}
    for r in rows:
        code = r.get("iso_fixed") or r.get("iso3166_2", "")
        if not r.get("centre_lat") or not r.get("centre_lon"):
            continue
        if (r["factfile"], r.get("iso3166_2", "")) in bad_rows or (r["factfile"], "*") in bad_rows:
            continue
        card, _ = cards.join(code)
        if not card:
            continue
        names = _centre_names(r) + ([r["centre_script"]] if r.get("centre_script") else [])
        out.setdefault(card, []).append({
            "lat": float(r["centre_lat"]), "lon": float(r["centre_lon"]), "names": tuple(names),
            "cite": f"{r.get('cite', '')} ({r['factfile']} p.{r.get('page', '?')}, {code} centre "
                    f"{r.get('centre', '')!r})"})
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.pcgn", description=__doc__.split("\n\n")[0])
    ap.add_argument("--fetch", action="store_true", help="download what is missing (needs --with pypdf to cite)")
    ap.add_argument("--status", action="store_true", help="what is held")
    ap.add_argument("--extract", action="store_true",
                    help="first-level units from every factfile into data/pcgn/adm1.tsv (needs --with pypdf)")
    ap.add_argument("--only", nargs="*", help="with --extract: these factfiles only, printed, nothing written")
    ap.add_argument("--measure", action="store_true",
                    help="join adm1.tsv to the cards on codes and compare: reports/pcgn_measure.json, pcgn_disagreements.tsv")
    args = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    if args.extract:
        rows, summaries = extract(only=args.only or None)
        print(f"{len(rows)} units from {sum(1 for s in summaries if int(s.get('units_found') or 0))} of "
              f"{len(summaries)} factfiles" + ("" if args.only else f" -> {DEST / ADM1_FILE}, {DEST / SUMMARY_FILE}"))
        return 0
    if args.measure:
        out = measure()
        print(json.dumps({"join": {k: v for k, v in out["join"].items() if k in ("rows", "joined", "by_key")},
                          "counts": out["counts"], "disagreements": out["disagreements"]}, ensure_ascii=False, indent=1))
        print(f"-> {MEASURE_REPORT}, {DISAGREEMENTS}")
        return 0
    if args.fetch:
        from .government import Hosts

        counts = fetch(Hosts())
        print(counts)
        return 1 if counts["failed"] else 0
    rows = load_index()
    print(f"{len(rows)} factfiles in {DEST / INDEX}, {sum(int(r['bytes']) for r in rows.values()):,} bytes, "
          f"{sum(1 for r in rows.values() if r['cite'])} citable")
    return 0


if __name__ == "__main__":
    sys.exit(main())
