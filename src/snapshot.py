"""Store a page a reader found on the web, so a value read from it can be cited and checked.

A reading cites what it read, and `geo-deck --apply-reading` refuses a quote that is not on the
cited page - which only works for a page stored locally, at a pinned version. The Wikipedia mirror
is that store for the pages it was built with. This puts any other page into a store of the same
kind, so a reader may use the web (ruled 2026-09-25 by Jens Nordmark (@nordmarj)) without a
single quote becoming unverifiable::

    uv run python -m src.snapshot URL [--for CODE ...] [--why TEXT]

It prints the cite to use, and does one of three things:

- **A Wikipedia page the mirror already holds** is not fetched at all: the stored revision's cite is
  printed. A page asked for by a title that redirects to it gets an index row of its own, so a link to that title
  finds the stored page.
- **A Wikipedia page the mirror lacks** is fetched exactly as the mirror fetches its own pages and
  stored beside them, so its cite is the ordinary ``wiki:<wiki>:<pageid>@<revid>``. It is indexed
  in its own file, :data:`READER_INDEX`, and never in `followup_index.tsv`: `fetch_followups`
  rewrites that file per kind and drops any row it did not produce, which would take a reader's
  pages with it.
- **Any other page** is snapshotted into `data/web/` and cited ``web:<16 hex>`` - the first 16
  digits of the SHA-256 of the bytes served. **The hash pins the version** the way a revision id
  pins a wiki page: the same URL serving different content later is a different cite, and the old
  one still resolves to what was read.

Stored under `data/`, which is never committed, like the mirror itself: a page from a government
site is somebody else's text, and the repository is public.

**Only text is kept.** HTML is reduced to its visible text - scripts, styles and markup dropped - and
a PDF to its extracted text, which needs ``uv run --with pypdf``, and an XML document to one line per
record (:func:`xml_text`). A PDF with no text layer - a scan - is refused unless ``--ocr SCRIPT``
asks for its pages to be rendered and read (:func:`ocr_pages`), the text then marked as OCR's. Anything
else is refused, as is a
response over :data:`MAX_BYTES`: a quote has to be checkable against text, and a page nobody can
quote from is not evidence.
"""

from __future__ import annotations

import argparse
import codecs
import csv
import hashlib
import io
import json
import re
import sys
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, unquote, urljoin, urlparse, urlsplit

from . import mirror
from . import datasets

WEB = datasets.path("web")
WEB_INDEX = "index.tsv"
WEB_COLUMNS = ("sha", "url", "final_url", "fetched", "content_type", "title", "scope", "why")
READER_INDEX = "reader_index.tsv"
# `redirected_from` is the title the page was asked for by, where the wiki redirected it: a cite link to that title is
# named from the index alone (`src.citations`), so a build opens no stored page.
READER_COLUMNS = ("scope", "kind", "wiki", "title", "pageid", "revid", "file", "why", "status", "redirected_from")
READER_KIND = "reader"
# Large enough for the census reports a reading needs (Mali's RGPH5, Serbia's 2022 mother-tongue
# book are over 20 MB; set 2026-10-02 at Jens Nordmark (@nordmarj)'s request). Only their text is stored.
MAX_BYTES = 250_000_000
TIMEOUT_SECONDS = 60
# A body still arriving after this many seconds is abandoned: the read timeout bounds each read, not a
# page that trickles (as `government.BODY_DEADLINE_SECONDS` does for the government fetcher).
BODY_DEADLINE_SECONDS = 600
SHA_DIGITS = 16

WIKI_HOST = re.compile(r"^(?P<wiki>[a-z][a-z0-9-]*)(?:\.m)?\.wikipedia\.org$")


class SnapshotError(ValueError):
    pass


# ---------------------------------------------------------------------------- telling URLs apart

def wikipedia_page(url: str) -> tuple[str, str, int | None] | None:
    """``(wiki, title, curid)`` for a Wikipedia article URL, else None.

    Accepts the desktop and mobile hosts, ``/wiki/Title`` and ``?title=`` / ``?curid=`` forms; a
    title is percent-decoded with underscores read as spaces, as the wiki reads it.
    """
    parts = urlparse(url)
    host = WIKI_HOST.match((parts.hostname or "").lower())
    if not host:
        return None
    wiki = host.group("wiki")
    query = parse_qs(parts.query)
    if "curid" in query and query["curid"][0].isdigit():
        return wiki, "", int(query["curid"][0])
    if parts.path.startswith("/wiki/"):
        title = parts.path[len("/wiki/"):]
    elif "title" in query:
        title = query["title"][0]
    else:
        return None
    title = unquote(title).replace("_", " ").strip()
    return (wiki, title, None) if title else None


# ---------------------------------------------------------------------------- Wikipedia

def store_wikipedia(wiki: str, title: str, curid: int | None, scope: str, why: str,
                    root: Path = mirror.MIRROR, http=None, today: str | None = None) -> dict:
    """Store one Wikipedia page into the mirror unless it is there already. Returns its record."""
    from . import safewrite, wikipedia

    safewrite.refuse_reason(why)
    wiki = wikipedia.check_wiki(wiki)
    catalogue, _ = mirror.catalogue(Path(root))
    if curid is not None and (wiki, str(curid)) in catalogue:
        return _held(catalogue[(wiki, str(curid))], root)
    http = http or wikipedia._session()
    if curid is None:
        info = wikipedia.page_info(http, wiki, [title]).get(title, {})
        if info.get("missing"):
            raise SnapshotError(f"{wiki}.wikipedia.org has no page {title!r}")
        curid = int(info["pageid"])
        redirected_from = info.get("redirected_from", "")
        if (wiki, str(curid)) in catalogue:
            rec = catalogue[(wiki, str(curid))]
            held = _held(rec, root)
            _index_redirect(Path(root), rec, held["cite"].rsplit("@", 1)[1], redirected_from, scope, why)
            return held
    else:
        redirected_from = ""
    page = wikipedia.page_contents(http, wiki, [curid]).get(curid)
    if page is None:
        raise SnapshotError(f"{wiki}.wikipedia.org returned no revision for page {curid}")
    today = today or datetime.now(timezone.utc).date().isoformat()
    wikipedia._store_page(Path(root), wiki, curid, page, redirected_from, today)
    row = {"scope": scope, "kind": READER_KIND, "wiki": wiki, "title": page["title"],
           "pageid": str(curid), "revid": str(page["revid"]),
           "file": wikipedia.page_file(wiki, curid), "why": _one_line(why), "status": "stored",
           "redirected_from": redirected_from}
    _append(Path(root) / READER_INDEX, READER_COLUMNS, row)
    mirror.catalogue.cache_clear()
    return {"cite": f"wiki:{wiki}:{curid}@{page['revid']}", "title": page["title"],
            "stored": True, "file": str(Path(root) / row["file"])}


def _held(rec: dict, root: Path) -> dict:
    return {"cite": mirror.cite(rec, root), "title": rec["title"], "stored": False,
            "file": str(Path(root) / rec["file"])}


def _index_redirect(root: Path, rec: dict, revid: str, redirected_from: str, scope: str, why: str) -> None:
    """A row for the title a page already held was asked for by, once: the indexes then name the page under it. It
    names no file, as every row that records a redirect alone, so the page itself stays its own rows'."""
    from . import wikipedia

    if not redirected_from or any(
            r.get("wiki") == rec["wiki"] and r.get("pageid") == rec["pageid"]
            and redirected_from in (r.get("redirected_from"), r.get("title"))
            for name in mirror.INDEXES for r in wikipedia.read_tsv(root / name)):
        return
    _append(root / READER_INDEX, READER_COLUMNS, {
        "scope": scope, "kind": READER_KIND, "wiki": rec["wiki"], "title": redirected_from, "pageid": rec["pageid"],
        "revid": revid, "file": "", "why": _one_line(f"redirects to {rec['title']}" + (f"; {why}" if why else "")),
        "status": "stored", "redirected_from": ""})
    mirror.catalogue.cache_clear()


# ---------------------------------------------------------------------------- any other page

class _Text(HTMLParser):
    """The visible text of an HTML page, one block per line; the <title> kept apart."""

    SKIP = {"script", "style", "noscript", "template", "svg", "head"}
    BLOCK = {"p", "div", "br", "li", "tr", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6",
             "section", "article", "table", "dd", "dt", "caption", "blockquote", "pre"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title = ""
        self._skip = 0
        self._in_title = False
        self._titled = False     # the document's own <title> is the first; an SVG's are not

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            self._skip = 0        # a <head> never closed ends where the body opens, as a browser reads it
        if tag == "title":
            self._in_title = not self._titled
        elif tag in self.SKIP:
            self._skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self._titled = self._titled or self._in_title
            self._in_title = False
        elif tag in self.SKIP and self._skip:
            self._skip -= 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)


def html_text(raw: bytes, charset: str | None = None) -> tuple[str, str]:
    """``(title, text)`` of an HTML document: visible text, whitespace collapsed within lines."""
    markup = raw.decode(charset or _sniff_charset(raw) or "utf-8", errors="replace")
    parser = _Text()
    parser.feed(markup)
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.parts).split("\n"))
    return " ".join(parser.title.split()), "\n".join(line for line in lines if line)


def _sniff_charset(raw: bytes) -> str | None:
    found = re.search(rb"""<meta[^>]+charset=["']?([A-Za-z0-9_-]+)""", raw[:4096], re.I)
    return found.group(1).decode("ascii") if found else None


def pdf_text(raw: bytes, ocr: str | None = None, models_dir: Path | None = None) -> tuple[str, str]:
    """A PDF's title and text layer, one ``[page N]`` block a page. A PDF with no text layer - a
    scan - is refused unless ``ocr`` names the script to read its rendered pages in (:func:`ocr_pages`)."""
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise SnapshotError("a PDF needs `uv run --with pypdf python -m src.snapshot ...`") from exc
    reader = PdfReader(io.BytesIO(raw))
    title = str((reader.metadata or {}).get("/Title") or "").strip()
    texts = [(page.extract_text() or "").strip() for page in reader.pages]
    header = []
    if not any(texts):
        if not ocr:
            raise SnapshotError(
                f"a PDF with no text layer (a scan of {len(texts)} page(s)): read it with `--ocr SCRIPT`, "
                f"one of {', '.join(ocr_scripts())}, under `uv run --with pypdf --with pypdfium2` and "
                f"{OCR_INSTALL}")
        texts, reader_name = ocr_pages(raw, ocr, models_dir)
        header = [f"[OCR of the pages {reader_name}, not the publisher's text: "
                  f"check a quote against the PDF itself]"]
        if not any(texts):
            return title, ""
    return title, "\n".join(header + [f"[page {n}]\n{t}" for n, t in enumerate(texts, 1)])


# ---------------------------------------------------------------------------- OCR of a scanned PDF
#
# For a scanned law such as the Zaporozhye symbols law (web:c62496b0379e8d76), six pages with no
# text layer. RapidOCR finds the lines and the recogniser `src.textmask` pins for the script reads
# them - the same checked model files under data/ocr_models/ (Tesseract's scripts: below). Measured on that PDF: every line of
# the arms' and flag's descriptions read, with the slips OCR makes (`Ферба` for `Герба`, a Cyrillic
# `Х` in `XVIII`). Its angle classifier is left off: on with it, four of those lines came back as
# blanks, a printed page's lines being upright already.
#
# Each page is rendered whole (pypdfium2) and the render read, not the pictures embedded in it: NANPA's
# PL-236 (web:f59be361ee128bf7, macOS "print to PDF") paints its page as a tiling pattern, which pypdf's
# `page.images` never reaches, and a page whose type is drawn as outlines has no picture at all.
# A page set in two columns is read a column at a time (:func:`ocr_lines`): Niger's 2025 charter
# (web:f8d6d9a4035e6b8e) came back with its article 12 interleaved line by line with the column beside it.
OCR_LATIN = "latin"           # RapidOCR's own recogniser, which reads Latin (and Chinese)
OCR_DPI = 300                 # a page is rendered at a scan's usual resolution
OCR_MAX_PX = 6000             # ... and no larger on its long side, for a poster-sized page
OCR_GUTTER_BAND = (0.3, 0.7)  # a gutter between columns is looked for in this middle band of the text's width
OCR_GUTTER_CROSSING = 0.25    # ... crossed by at most this share of the lines
OCR_COLUMN_MIN_LINES = 3      # ... with at least this many lines on each side
# The scripts `src.textmask` reads with Tesseract are read here by Tesseract too, a whole page at a
# time (`PSM.AUTO`, its own layout analysis), with the same pinned wheel and `tessdata_best` models.
# Its being a finder only (ruled 2026-09-28 by Jens Nordmark (@nordmarj)) is about lettering on
# a flag or emblem, where it invented letters; a printed page is what it is built for, and the
# text is marked as OCR's anyway.
OCR_TESSERACT_PSM = "AUTO"
OCR_COMMAND = "python -m src.snapshot URL --ocr SCRIPT ..."
OCR_INSTALL = ("`--with rapidocr-onnxruntime`, or for a script Tesseract reads `--with "
               "data/ocr_models/tesserocr-2.10.0-cp313-cp313-win_amd64.whl` (`python -m src.textmask "
               "--fetch-tesserocr` fetches it)")


def ocr_scripts() -> list[str]:
    """The scripts ``--ocr`` takes: Latin and every script `src.textmask` has a recogniser for."""
    from .textmask import SCRIPT_MODELS

    return [OCR_LATIN] + sorted(SCRIPT_MODELS)


def _ocr_engine(script: str, models_dir: Path | None):
    """A reader of one page image into lines of text in ``script``, and the name the stored text
    credits it under: Tesseract for the scripts `src.textmask` reads with it, else RapidOCR."""
    from importlib.metadata import version

    from . import textmask

    if script not in ocr_scripts():
        raise SnapshotError(f"--ocr {script!r} is not one of {', '.join(ocr_scripts())}")
    models = Path(models_dir) if models_dir else datasets.path() / textmask.MODELS_DIR
    if script != OCR_LATIN and textmask.finder_only(script):
        lang = textmask.SCRIPT_MODELS[script].file.rsplit(".", 1)[0]
        try:
            textmask.ensure_model(script, models)
            api = textmask.tesserocr_api(models / textmask.TESSDATA_DIR, lang, OCR_TESSERACT_PSM,
                                         command=OCR_COMMAND)
        except textmask.MaskProblem as exc:
            raise SnapshotError(str(exc).replace("--with rapidocr-onnxruntime",
                                                 "--with pypdf --with pypdfium2")) from exc
        return _tesseract_reader(api), (f"Tesseract {textmask.TESSERACT_VERSION} with "
                                        f"{textmask.reader_name(script)}")
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError as exc:
        raise SnapshotError("OCR needs `uv run --with pypdf --with pypdfium2 --with rapidocr-onnxruntime ...`"
                            ) from exc
    name = f"RapidOCR {version('rapidocr-onnxruntime')}"
    if script == OCR_LATIN:
        return _rapidocr_reader(RapidOCR()), name
    path = textmask.ensure_model(script, models)
    return _rapidocr_reader(RapidOCR(rec_model_path=str(path))), f"{name} with {textmask.reader_name(script)}"


def _rapidocr_reader(engine):
    """RapidOCR's detector and recogniser on a page, its boxes joined into lines (:func:`ocr_lines`)."""
    import numpy as np

    def read(image) -> list[str]:
        found, _ = engine(np.array(image.convert("RGB")), use_cls=False)
        return ocr_lines(found or [])
    return read


def _tesseract_reader(api):
    """Tesseract on a page: its own layout analysis finds the lines, read top to bottom."""
    def read(image) -> list[str]:
        api.SetImage(image.convert("RGB"))
        return [" ".join(line.split()) for line in api.GetUTF8Text().splitlines() if line.strip()]
    return read


def ocr_pages(raw: bytes, script: str, models_dir: Path | None = None) -> tuple[list[str], str]:
    """Each page's text, read in ``script`` off the page rendered whole, and how it was read."""
    from importlib.metadata import version

    try:
        import pypdfium2
    except ImportError as exc:
        raise SnapshotError("OCR renders each page with pypdfium2: add `--with pypdfium2`") from exc
    read, name = _ocr_engine(script, models_dir)
    pages = []
    pdf = pypdfium2.PdfDocument(raw)
    try:
        for page in pdf:
            width, height = page.get_size()
            scale = min(OCR_DPI / 72, OCR_MAX_PX / max(width, height, 1))
            pages.append("\n".join(read(page.render(scale=scale).to_pil())))
    finally:
        pdf.close()
    return pages, f"rendered at {OCR_DPI} dpi by pypdfium2 {version('pypdfium2')}, read by {name}"


def ocr_lines(found) -> list[str]:
    """RapidOCR's ``(quad, text, score)`` boxes as lines of print, in reading order (:func:`_layout`)."""
    boxes = []
    for quad, text, *_ in found:
        xs, ys = [float(p[0]) for p in quad], [float(p[1]) for p in quad]
        if str(text).strip():
            boxes.append((min(ys), max(ys), min(xs), max(xs), " ".join(str(text).split())))
    return _layout(boxes)


def _rows(boxes) -> list[list[tuple]]:
    """Boxes as lines, top to bottom: a box whose middle lies within a line's first box's height
    joins that line. Justified type is found a word or two at a time, and a line read in pieces is
    still one line to quote from."""
    rows: list[tuple[float, float, list]] = []
    for box in sorted(boxes):
        middle = (box[0] + box[1]) / 2
        if rows and rows[-1][0] <= middle <= rows[-1][1]:
            rows[-1][2].append(box)
        else:
            rows.append((box[0], box[1], [box]))
    return [sorted(row, key=lambda b: b[2]) for _, _, row in rows]


def _line(row) -> str:
    return " ".join(box[4] for box in sorted(row, key=lambda b: b[2]))


def _gutter(boxes) -> float | None:
    """The x of a gap between two columns of type, or None: the middle of the widest run, within
    :data:`OCR_GUTTER_BAND` of the text's width, that the fewest lines cross - a gutter only where
    at most :data:`OCR_GUTTER_CROSSING` of them do and each side holds :data:`OCR_COLUMN_MIN_LINES`.
    Counted in lines, not boxes: a gutter is crossed only by headings, while a chance gap between
    the words of justified type is crossed by most of the lines around it."""
    if len(boxes) < 2 * OCR_COLUMN_MIN_LINES:
        return None
    rows = _rows(boxes)
    lo, hi = min(b[2] for b in boxes), max(b[3] for b in boxes)
    steps = 200
    xs = [lo + (hi - lo) * (OCR_GUTTER_BAND[0] + (OCR_GUTTER_BAND[1] - OCR_GUTTER_BAND[0]) * i / steps)
          for i in range(steps + 1)]
    crossing = [sum(1 for row in rows if any(b[2] < x < b[3] for b in row)) for x in xs]
    fewest = min(crossing)
    if fewest > OCR_GUTTER_CROSSING * len(rows):
        return None
    runs, run = [], []
    for x, n in zip(xs, crossing):
        if n == fewest:
            run.append(x)
        elif run:
            runs.append(run)
            run = []
    runs.append(run)
    widest = max((r for r in runs if r), key=len)
    gutter = (widest[0] + widest[-1]) / 2
    left = [b for b in boxes if b[3] <= gutter]
    right = [b for b in boxes if b[2] >= gutter]
    if min(len(_rows(left)), len(_rows(right))) < OCR_COLUMN_MIN_LINES:
        return None
    return gutter


def _layout(boxes) -> list[str]:
    """Boxes in reading order. Where a gutter splits the page (:func:`_gutter`), a line crossing it
    - a heading, a running head - is read in its place, and between two such lines the left column
    is read to its foot before the right; each column is laid out the same way in turn."""
    gutter = _gutter(boxes)
    if gutter is None:
        return [_line(row) for row in _rows(boxes)]
    spanning = [b for b in boxes if b[2] < gutter < b[3]]
    pending = [b for b in boxes if not b[2] < gutter < b[3]]
    out: list[str] = []
    for band in _rows(spanning) + [None]:
        if band is None:
            before, beside = pending, []
        else:
            top, bottom = min(b[0] for b in band), max(b[1] for b in band)
            beside = [b for b in pending if top <= (b[0] + b[1]) / 2 <= bottom]
            before = [b for b in pending if (b[0] + b[1]) / 2 < top and b not in beside]
        out += _layout([b for b in before if b[3] <= gutter]) + _layout([b for b in before if b[2] >= gutter])
        if band is not None:
            out.append(_line(band + beside))
        pending = [b for b in pending if b not in before and b not in beside]
    return out


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def xml_text(raw: bytes) -> tuple[str, str]:
    """``(title, text)`` of an XML document, **one line per record** so a quote can hold a record whole.

    A record is an element whose children all carry no children of their own - ISO 4217 List One's
    ``<CcyNtry>`` - written ``CcyNtry: CtryNm=ARUBA; CcyNm=Aruban Florin; Ccy=AWG; ...``, which keeps
    a country and its code on one line, where visible text alone would run every entry together. Any
    other element carrying text or attributes gets a line of its own (``ISO_4217 Pblshd=2026-01-01``).
    Namespaces are dropped from the names; the title is the root's name."""
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise SnapshotError(f"not well-formed XML: {exc}") from exc

    def clean(v) -> str:
        return " ".join(str(v or "").split())

    def attrs(e) -> str:
        return " ".join(f"{_local(k)}={clean(v)}" for k, v in e.attrib.items())

    lines: list[str] = []

    def walk(e) -> None:
        kids = list(e)
        if kids and all(not list(c) for c in kids):
            head = " ".join(x for x in (_local(e.tag), attrs(e)) if x)
            fields = "; ".join(f"{_local(c.tag)}={clean(c.text)}" + (f" ({attrs(c)})" if c.attrib else "")
                               for c in kids)
            lines.append(f"{head}: {fields}")
            return
        own = " ".join(x for x in (attrs(e), clean(e.text)) if x)
        if own:
            lines.append(f"{_local(e.tag)} {own}" if e.attrib else f"{_local(e.tag)}: {own}")
        for c in kids:
            walk(c)

    walk(root)
    return _local(root.tag), "\n".join(lines)


def page_text(raw: bytes, kind: str, charset: str | None, where: str, ocr: str | None = None,
              models_dir: Path | None = None) -> tuple[str, str]:
    """A page's title and text, read by what its bytes are and else by ``kind``, its declared type."""
    # The bytes' own signature before the declared type: a server that labels a PDF text/html
    # would otherwise have its binary stored as "text" nobody can quote from (web:c62496b0379e8d76).
    if kind == "application/pdf" or raw[:5] == b"%PDF-":
        title, text = pdf_text(raw, ocr, models_dir)
    elif kind in ("text/html", "application/xhtml+xml") or (not kind and raw.lstrip()[:1] == b"<"):
        title, text = html_text(raw, charset)
    elif kind in ("text/xml", "application/xml") or kind.endswith("+xml") or raw.lstrip()[:5] == b"<?xml":
        title, text = xml_text(raw)
    elif kind == "text/plain":
        title, text = "", raw.decode(charset or "utf-8", errors="replace")
    else:
        raise SnapshotError(f"{where} is {kind or 'of no stated type'}; only HTML, PDF, XML and plain "
                            f"text can be quoted from")
    if not text.replace("\ufeff", "").strip():
        raise SnapshotError(f"{where} has no text to quote from")
    return _no_lone_surrogates(title), _no_lone_surrogates(text)


def _no_lone_surrogates(text: str) -> str:
    """A surrogate pair joined, a lone surrogate replaced by U+FFFD: pypdf hands back half a pair
    from some fonts, which UTF-8 cannot store (Guatemala's PCGN factfile, 2026-10-20)."""
    return text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def store_web(url: str, scope: str, why: str, root: Path = WEB, http=None,
              now: str | None = None, ocr: str | None = None, clock=None) -> dict:
    """Snapshot one non-Wikipedia page into `root`. Returns its record; idempotent on content.
    ``ocr`` names the script a scanned PDF's pages are read in (:func:`pdf_text`)."""
    import requests

    from . import safewrite
    from .wikidata import USER_AGENT

    safewrite.refuse_reason(why)
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise SnapshotError(f"not an http(s) URL: {url!r}")
    http = http or requests.Session()
    response = http.get(url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT_SECONDS, stream=True)
    response.raise_for_status()
    raw = b""
    import time

    clock = clock or time.monotonic
    started = clock()
    for chunk in response.iter_content(65536):
        raw += chunk
        if len(raw) > MAX_BYTES:
            raise SnapshotError(f"{url} is over {MAX_BYTES:,} bytes")
        if clock() - started > BODY_DEADLINE_SECONDS:
            raise SnapshotError(f"{url} still arriving after {BODY_DEADLINE_SECONDS}s")
    kind = str(response.headers.get("Content-Type", "")).split(";")[0].strip().lower()
    charset = response.encoding if "charset" in str(response.headers.get("Content-Type", "")).lower() else None
    return store_raw(raw, url, getattr(response, "url", url) or url, kind, charset, scope, why,
                     root=root, now=now, ocr=ocr)


def store_raw(raw: bytes, url: str, final_url: str, kind: str, charset: str | None, scope: str,
              why: str, root: Path = WEB, now: str | None = None, ocr: str | None = None,
              read: tuple[str, str] | None = None) -> dict:
    """Store bytes already fetched from ``url`` as :func:`store_web` stores a page it fetched, and
    return the same record: for a bulk download (`src.pcgn`) that keeps the file itself and should
    not request it a second time to make it citable. Idempotent on content.
    ``read`` is the page's title and text where the caller has read them."""
    title, text = page_text(raw, kind, charset, url, ocr) if read is None else read

    sha = hashlib.sha256(raw).hexdigest()[:SHA_DIGITS]
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    record_path = root / f"{sha}.json"
    if record_path.exists():
        stored = json.loads(record_path.read_text(encoding="utf-8"))
        return {"cite": f"web:{sha}", "title": stored.get("title") or url, "stored": False,
                "file": str(record_path)}
    now = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    record = {"sha": sha, "sha256": hashlib.sha256(raw).hexdigest(), "url": url,
              "final_url": final_url or url, "fetched": now,
              "content_type": kind, "title": title, "text": text}
    (root / f"{sha}.raw").write_bytes(raw)
    partial = record_path.with_suffix(".json.part")
    partial.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    partial.replace(record_path)
    _append(root / WEB_INDEX, WEB_COLUMNS, {"sha": sha, "url": url, "final_url": record["final_url"],
                                            "fetched": now, "content_type": kind,
                                            "title": _one_line(title), "scope": scope,
                                            "why": _one_line(why)})
    return {"cite": f"web:{sha}", "title": title or url, "stored": True, "file": str(record_path)}


def reread_web(sha: str, root: Path = WEB, ocr: str | None = None, now: str | None = None,
               models_dir: Path | None = None) -> dict:
    """Read a stored snapshot's bytes again, offline, and rewrite its text: the bytes are what the
    cite pins, the text only what was read off them, so a better reading keeps the cite. For a page
    an earlier reader read wrongly - the PDF served as text/html, web:c62496b0379e8d76."""
    root = Path(root)
    record = load_web(sha, root)
    raw_path = root / f"{sha}.raw"
    if record is None or not raw_path.exists():
        raise SnapshotError(f"web:{sha} is not in {root.as_posix()} with its bytes")
    raw = raw_path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != record.get("sha256"):
        raise SnapshotError(f"{raw_path} is not the bytes web:{sha} was stored from")
    title, text = page_text(raw, record.get("content_type", ""), None, f"web:{sha}", ocr, models_dir)
    record.update(title=title, text=text,
                  reread=now or datetime.now(timezone.utc).isoformat(timespec="seconds"))
    record_path = root / f"{sha}.json"
    partial = record_path.with_suffix(".json.part")
    partial.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    partial.replace(record_path)
    return {"cite": f"web:{sha}", "title": title or record.get("url", ""), "stored": True,
            "file": str(record_path)}


def load_web(sha: str, root: Path = WEB) -> dict | None:
    """A stored snapshot's record - ``url``, ``title``, ``text`` and the rest - or None."""
    path = Path(root) / f"{sha}.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------------------- every cite against its store
#
# A cite is worth what the store still holds of it. `cite_check` reads every file of the tables, and for the wiki
# revisions the pictures' attribution tables too (`wikipedia.cite_files`), and looks each
# cite up where its kind is stored: a wiki revision in the mirror (the page's own file or a kept revision), a
# `web:<sha16>` in the snapshot store with bytes that still hash to it, else in a compiler's store, a
# `data:<sha16>` in the evidence store, a `geonames:<id>` in the dump, an `overture:<id>` in the mirrored
# release the cite names, a `naturalearth:<dataset> <version>` on disk at that version, a `wikidata:<item>`
# in the pronunciation store's records. It is offline and writes nothing.
#
# A `wikidata:` cite names an item and, in the words after it, a property or a label; it names no
# revision of the item, so `stored` says only that a pulled record of the item is on disk
# (`items.jsonl`, or a record a later pull replaced), not which statement the reader saw.

CITE_CHECK_REPORT = "cites_not_stored.tsv"
CITE_CHECK_COLUMNS = ("kind", "cite", "state", "cites", "tables")
CITE_STORED = ("stored", "kept")            # every other state is a cite whose content is not stored
WEB_CITED = re.compile(r"(?<![A-Za-z0-9])web:([0-9A-Za-z]+)")
DATA_CITED = re.compile(r"(?<![A-Za-z0-9])data:([0-9a-f]{16})(?![0-9a-f])")
GEONAMES_CITED = re.compile(r"(?<![A-Za-z0-9])geonames:(\d+)")
WIKI_PAGE_CITED = re.compile(r"(?<![A-Za-z0-9])wiki:([a-z][a-z0-9_-]*):(\d+)(?![@\d])")   # a page, no revision
GEONAMES_DUMP = "allCountries.txt"
OVERTURE_CITED = re.compile(r"(?<![A-Za-z0-9])overture:([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"
                            r"(?: \(release ([0-9][0-9.-]*)\))?")
NATURALEARTH_CITED = re.compile(r"(?<![A-Za-z0-9])naturalearth:(ne_[A-Za-z0-9_]+)(?: (\d+(?:\.\d+)+))?")
WIKIDATA_CITED = re.compile(r"(?<![A-Za-z0-9])wikidata:(Q\d+)")
WIKIDATA_ITEMS = ("items.jsonl", "items_replaced.jsonl")     # the pronunciation store's records, current and replaced


def cited(tables: Path, patterns: dict) -> dict:
    """``kind -> {key: {table: cites}}`` for each pattern, over every file of the tables."""
    out: dict = {kind: {} for kind in patterns}
    root = Path(tables)
    for path in sorted(root.rglob("*")):
        if not path.is_file() or ".git" in path.relative_to(root).parts:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        name = path.relative_to(root).as_posix()
        for kind, pattern in patterns.items():
            for match in pattern.finditer(text):
                where = out[kind].setdefault(match.groups(), {})
                where[name] = where.get(name, 0) + 1
    return out


def web_state(sha: str, web_root: Path, compilers) -> str:
    """``stored``, ``not a hash``, ``bytes differ`` (a snapshot's record without the bytes it was made from)
    or ``missing``, for one ``web:<sha>``."""
    if not re.fullmatch(rf"[0-9a-f]{{{SHA_DIGITS}}}", sha):
        return "not a hash"
    if load_web(sha, web_root) is not None:
        try:
            raw = (Path(web_root) / f"{sha}.raw").read_bytes()
        except OSError:
            return "bytes differ"
        return "stored" if hashlib.sha256(raw).hexdigest()[:SHA_DIGITS] == sha else "bytes differ"
    return "stored" if any(load(sha, root) is not None for load, root in compilers) else "missing"


def geonames_rows(dump: Path, wanted: set[str]) -> set[str] | None:
    """The ids of ``wanted`` that are rows of the GeoNames dump; ``None`` where there is no dump."""
    found: set[str] = set()
    try:
        with Path(dump).open("rb") as handle:
            for line in handle:
                gid = line[:line.find(b"\t")].decode("ascii", "replace")
                if gid in wanted:
                    found.add(gid)
    except OSError:
        return None
    return found


def overture_ids(root: Path, release: str, wanted: set[str]) -> set[str] | None:
    """The ids of ``wanted`` that are rows of one mirrored Overture release, of any type of its divisions
    theme; ``None`` where the release is not mirrored."""
    from . import overture

    folder = overture.local_dir(Path(root), release)
    if not any(folder.glob("type=*/*.parquet")):
        return None
    import duckdb

    con = duckdb.connect()
    con.execute("SET enable_geoparquet_conversion = false")
    con.execute("CREATE TABLE wanted (id VARCHAR)")
    con.executemany("INSERT INTO wanted VALUES (?)", [(i,) for i in sorted(wanted)])
    found = con.execute(f"SELECT DISTINCT id FROM read_parquet('{(folder / 'type=*' / '*.parquet').as_posix()}', "
                        f"union_by_name = true) JOIN wanted USING (id)").fetchall()
    return {row[0] for row in found}


def overture_states(root: Path, cited: dict) -> dict:
    """``(id, release) -> state``: ``stored`` where the release named holds the id (any mirrored release, where
    the cite names none), ``no mirror`` where the release named is not on disk, else ``missing``."""
    root = Path(root)
    mirrored = sorted(p.name for p in (root / "release").iterdir() if p.is_dir()) if (root / "release").is_dir() else []
    held = {release: overture_ids(root, release, {i for i, r in cited if r in ("", release)}) or set()
            for release in mirrored}
    states = {}
    for key in cited:
        uid, release = key
        if release and release not in held:
            states[key] = "no mirror"
        elif any(uid in held[r] for r in ([release] if release else mirrored)):
            states[key] = "stored"
        else:
            states[key] = "no mirror" if not mirrored else "missing"
    return states


def naturalearth_state(root: Path, dataset: str, version: str) -> str:
    """``stored`` where the dataset is on disk at the version cited (its ``<dataset>.VERSION.txt``), ``another
    version`` where the file names another, ``missing`` where the dataset is not there. A dataset on disk
    with no version file is ``stored`` only for a cite that names no version."""
    folder = Path(root) / dataset
    if not folder.is_dir() or not any(folder.iterdir()):
        return "missing"
    try:
        have = (folder / f"{dataset}.VERSION.txt").read_text(encoding="utf-8").strip()
    except OSError:
        have = ""
    return "stored" if version in ("", have) else "another version" if have else "version unknown"


def wikidata_items(root: Path) -> set[str] | None:
    """The items the pronunciation store holds a pulled record of; ``None`` where there is no store."""
    held: set[str] = set()
    seen = False
    for name in WIKIDATA_ITEMS:
        try:
            with (Path(root) / name).open(encoding="utf-8") as handle:
                seen = True
                for line in handle:
                    found = re.match(r'\{"item": "(Q\d+)"', line)
                    if found:
                        held.add(found.group(1))
                    elif line.strip():
                        held.add(str(json.loads(line).get("item", "")))
        except OSError:
            continue
    return held if seen else None


def cite_check(tables: Path | None = None, wiki_rows: list[dict] | None = None, mirror_root: Path | None = None,
               web_root: Path | None = None, data_root: Path | None = None, compilers=None,
               geonames_dump: Path | None = None, overture_root: Path | None = None,
               naturalearth_root: Path | None = None, wikidata_root: Path | None = None) -> list[dict]:
    """One row per cited source of every kind checked, :data:`CITE_CHECK_COLUMNS`: its ``state`` is one of
    :data:`CITE_STORED` where the store holds what the cite names. ``wiki_rows`` are
    :func:`src.wikipedia.cite_report`'s, made here when not given; ``compilers`` are ``(load_web, root)``
    pairs, by default the three compilers' stores. An Overture cite is looked up in the mirrored release it
    names, a Natural Earth cite against the dataset's version on disk, a Wikidata cite among the items the
    pronunciation store holds a pulled record of."""
    from . import databundle, fotw, geonames, hotw, vexilla, wikipedia

    if wiki_rows is None:
        wiki_rows = wikipedia.cite_report(mirror.MIRROR if mirror_root is None else Path(mirror_root), tables)
    tables = datasets.tables() if tables is None else Path(tables)
    web_root = WEB if web_root is None else Path(web_root)
    data_root = databundle.DATA if data_root is None else Path(data_root)
    if compilers is None:
        compilers = [(fotw.load_web, None), (hotw.load_web, None), (vexilla.load_web, None)]
    geonames_dump = geonames.DEST / GEONAMES_DUMP if geonames_dump is None else Path(geonames_dump)

    def row(kind, cite, state, where):
        return {"kind": kind, "cite": cite, "state": state, "cites": sum(where.values()),
                "tables": " ".join(f"{t}:{n}" for t, n in sorted(where.items()))}

    rows = [{"kind": "wiki", "cite": f"wiki:{r['wiki']}:{r['pageid']}@{r['revid']}", "state": r["state"],
             "cites": r["cites"], "tables": r["tables"]} for r in wiki_rows]
    found = cited(tables, {"wiki": WIKI_PAGE_CITED, "web": WEB_CITED, "data": DATA_CITED,
                           "geonames": GEONAMES_CITED, "overture": OVERTURE_CITED,
                           "naturalearth": NATURALEARTH_CITED, "wikidata": WIKIDATA_CITED})
    rows += [row("wiki", f"wiki:{wiki}:{pageid}", "no revision", where)
             for (wiki, pageid), where in sorted(found["wiki"].items())]
    rows += [row("web", f"web:{sha}", web_state(sha, web_root, compilers), where)
             for (sha,), where in sorted(found["web"].items())]
    rows += [row("data", f"data:{sha}", "stored" if databundle.load(sha, data_root) is not None else "missing", where)
             for (sha,), where in sorted(found["data"].items())]
    in_dump = geonames_rows(geonames_dump, {gid for (gid,) in found["geonames"]}) if found["geonames"] else set()
    rows += [row("geonames", f"geonames:{gid}",
                 "no dump" if in_dump is None else "stored" if gid in in_dump else "missing", where)
             for (gid,), where in sorted(found["geonames"].items(), key=lambda kv: int(kv[0][0]))]
    if found["overture"]:
        from . import overture

        keys = {(uid, release or ""): where for (uid, release), where in found["overture"].items()}
        states = overture_states(overture.DEST if overture_root is None else Path(overture_root), keys)
        rows += [row("overture", f"overture:{uid}" + (f" (release {release})" if release else ""),
                     states[(uid, release)], where) for (uid, release), where in sorted(keys.items())]
    if found["naturalearth"]:
        root = datasets.path("boundaries") if naturalearth_root is None else Path(naturalearth_root)
        rows += [row("naturalearth", f"naturalearth:{name}" + (f" {version}" if version else ""),
                     naturalearth_state(root, name, version or ""), where)
                 for (name, version), where in sorted(found["naturalearth"].items(), key=lambda kv: (kv[0][0], kv[0][1] or ""))]
    if found["wikidata"]:
        held = wikidata_items(datasets.path("wikidata/pronunciation") if wikidata_root is None else Path(wikidata_root))
        rows += [row("wikidata", f"wikidata:{item}",
                     "no store" if held is None else "stored" if item in held else "missing", where)
                 for (item,), where in sorted(found["wikidata"].items(), key=lambda kv: int(kv[0][0][1:]))]
    return rows


def cite_check_lines(rows: list[dict]) -> list[str]:
    """A line per kind: its cites and sources, and those not stored by state."""
    lines = []
    for kind in dict.fromkeys(r["kind"] for r in rows):
        mine = [r for r in rows if r["kind"] == kind]
        lacking = [r for r in mine if r["state"] not in CITE_STORED]
        states: dict[str, int] = {}
        for r in lacking:
            states[r["state"]] = states.get(r["state"], 0) + 1
        lines.append(f"{kind}: {sum(r['cites'] for r in mine):,} cites of {len(mine):,} sources; not stored: "
                     f"{sum(r['cites'] for r in lacking):,} cites of {len(lacking):,} sources"
                     + (" (" + ", ".join(f"{s} {n}" for s, n in sorted(states.items())) + ")" if states else ""))
    return lines


# ---------------------------------------------------------------------------- a list of addresses
#
# `--batch LIST` snapshots every address of a list, politely, so that every page a table cites can be stored:
#
# - **robots.txt first, read once per host and obeyed, with no override** (:class:`Robots`, RFC 9309: the longest
#   matching rule wins, `*` and `$` understood). A host with no robots.txt (404, 410) states no rules. A robots.txt
#   that cannot be read - no answer, a 401, 403, 429 or 5xx, a bot check in its place - bars the host, which is
#   listed.
# - **One request at a time, and a pause between two requests to one host** (:data:`BATCH_PAUSE_SECONDS`, or the
#   host's `Crawl-delay` if longer). Hosts take turns, so the run does not wait out every pause in a row.
# - **A generic User-Agent** (:data:`BATCH_AGENT`) that says what the client does and names nobody.
# - **Redirects are followed hop by hop and recorded**; each hop is held to its own host's robots.txt and pause.
# - **A 401, 403, 429 or 5xx, a host that does not answer, a bot-check page, a login or consent wall stops that
#   host**: nothing more is asked of it in the run, nothing is stored from the wall, and the host is listed.
#   Nothing is retried, and nothing is worked around. A 404 or 410 is that address's alone, and so is a
#   redirect that ends on the site's front page: the page is gone, and the front page is not stored for it.
# - **Never**: a social-media address, a host named in `--skip-hosts`, or a Wikipedia article (the mirror's).
# - **An archive capture** (`web.archive.org/web/<time>/<address>`) is fetched only where the archived site's own
#   robots.txt allows the archived address today, and is paced as a request to the archive. Where the archived
#   site no longer answers at all, the capture waits for `--archive-dead-hosts`.
# - **Resumable**: an address the index already holds under that very URL is skipped; every outcome is appended
#   to the state file, and a later run with the same state file asks again only for what was left over.
#   `--retry-stopped` forgets the stopped hosts. `--cap N` ends a run cleanly after N addresses.
# - **A log line per address.**

BATCH_AGENT = "page-snapshot/1.0 (stores pages cited as sources, as text; one request at a time; obeys robots.txt)"
BATCH_PAUSE_SECONDS = 10.0
BATCH_CONNECT_SECONDS = 15
BATCH_BODY_SECONDS = 180          # a page still arriving after this is abandoned, and its host stopped
BATCH_REDIRECTS = 5
ROBOTS_MAX_BYTES = 500 * 1024     # RFC 9309 asks a crawler to read at least 500 KiB (512,000 bytes) of a robots.txt
ARCHIVE_CAPTURE = re.compile(r"^https?://web\.archive\.org/web/\d+[a-z_]*/(?P<original>.+)$", re.I)
STOP_STATUS = (401, 403, 407, 429, 451)
SHORT_PAGE = 2500                 # characters of text under which a page may be nothing but a wall
WALL_TITLE = re.compile(
    r"just a moment|attention required|access denied|are you a (human|robot)|robot check|security check|"
    r"verif(y|ying) (that )?you are (a )?human|pardon our interruption|captcha|bot verification|"
    r"ddos protection|403 forbidden|request (blocked|rejected)|one more step|checking your browser|"
    r"human verification|verification required|client challenge|making sure you'?re not a bot|access to this page has been denied", re.I)
WALL_TEXT = re.compile(
    WALL_TITLE.pattern + r"|enable javascript and cookies to continue|unusual traffic|incapsula incident|"
    r"sucuri website firewall|this website is using a security service|complete the security check|"
    r"complete this challenge", re.I)
LOGIN_PATH = re.compile(r"/(log-?in|sign-?in|sso|oauth2?|wp-login\.php|users/sign_in)(/|\?|\.|$)", re.I)
PASSWORD_FIELD = re.compile(rb"""<input[^>]+type=["']?password""", re.I)
CONSENT_HOST = re.compile(r"^(consent|cmp|gdpr|privacy-?gate)\.", re.I)
CONSENT_TEXT = re.compile(r"cookie.*\b(accept|agree|consent)|\b(accept|agree|consent).*cookie", re.I | re.S)
# What a later run does not ask for again. `stopped`, `archive-original-dead` and `left` are asked again.
BATCH_SETTLED = ("stored", "held", "already", "robots", "social", "skipped-host", "wikipedia", "gone",
                 "http-error", "unreadable")


class Robots:
    """One robots.txt as RFC 9309 reads it, for one product token: the groups naming the token, else the `*`
    groups; of the rules that match a path the longest decides, `Allow` winning a tie; `*` matches any run of
    characters and a closing `$` the end. No rule, no robots.txt: allowed. ``unread`` says why a robots.txt that is
    there could not be read: then nothing is allowed."""

    def __init__(self, text: str, agent: str, unread: str = "") -> None:
        self.unread = unread
        token = agent.split("/")[0].strip().lower()
        groups: list[tuple[list[str], list[tuple[str, str]], list[float]]] = []
        naming = False
        for line in text.splitlines():
            key, colon, value = line.split("#")[0].partition(":")
            key, value = key.strip().lower(), value.strip()
            if not colon:
                continue
            if key == "user-agent":
                if not naming:
                    groups.append(([], [], []))
                groups[-1][0].append(value.lower())
                naming = True
                continue
            naming = False
            if not groups:
                continue
            if key in ("allow", "disallow") and value:
                groups[-1][1].append((key, value))
            elif key == "crawl-delay":
                try:
                    groups[-1][2].append(float(value))
                except ValueError:
                    pass
        mine = [g for g in groups if any(name != "*" and name and name in token for name in g[0])]
        mine = mine or [g for g in groups if "*" in g[0]]
        self.rules = [rule for g in mine for rule in g[1]]
        delays = [d for g in mine for d in g[2]]
        self.crawl_delay = max(delays) if delays else None

    @staticmethod
    def _matches(pattern: str, target: str) -> bool:
        anchored = pattern.endswith("$")
        body = ".*".join(re.escape(unquote(piece)) for piece in pattern.rstrip("$").split("*"))
        return re.match(body + ("$" if anchored else ""), unquote(target), re.S) is not None

    def allowed(self, url: str) -> bool:
        if self.unread:
            return False
        parts = urlsplit(url)                          # `;parameters` stay in the path, where a rule may name them
        target = (parts.path or "/") + ("?" + parts.query if parts.query else "")
        if target == "/robots.txt":
            return True
        best, verdict = -1, True
        for kind, pattern in self.rules:
            if self._matches(pattern, target) and (len(pattern) > best or (len(pattern) == best and kind == "allow")):
                best, verdict = len(pattern), kind == "allow"
        return verdict


def robots_rules(status: int, raw: bytes, agent: str) -> Robots:
    """The rules a host's answer for its robots.txt states. One that is not there (404, 410) states none; any other
    answer but a 200, and a bot check in the file's place, is never permission. A longer file is read as far as
    :data:`ROBOTS_MAX_BYTES`."""
    if status in (404, 410):
        return Robots("", agent)
    if status != 200:
        return Robots("", agent, unread=f"HTTP {status}")
    raw = raw[:ROBOTS_MAX_BYTES]
    if raw.lstrip()[:1] == b"<":
        title, words = html_text(raw)
        if wall(title, words, raw, "", ""):
            return Robots("", agent, unread="a bot check in its place")
    return Robots(raw.decode("utf-8-sig", errors="replace"), agent)


def wall(title: str, text: str, raw: bytes, asked: str, final: str) -> str:
    """Why a page that answered 200 is a bot check, a login wall or a consent wall and not the page, or ''."""
    short = len(text) < SHORT_PAGE
    if WALL_TITLE.search(title) or (short and WALL_TEXT.search(text)):
        return "a bot check or a refusal in the page's place"
    asked_parts, final_parts = urlparse(asked), urlparse(final)
    if (LOGIN_PATH.search(final_parts.path) and not LOGIN_PATH.search(asked_parts.path)) or \
            (short and PASSWORD_FIELD.search(raw)):
        return "a login wall"
    if CONSENT_HOST.match(final_parts.hostname or "") and not CONSENT_HOST.match(asked_parts.hostname or ""):
        return "a consent wall"
    if len(text) < SHORT_PAGE // 4 and CONSENT_TEXT.search(text):
        return "a consent wall"
    return ""


class _Refused(Exception):
    """An address not asked for: ``outcome`` says which rule, ``reason`` the words for the log."""

    def __init__(self, outcome: str, reason: str) -> None:
        super().__init__(reason)
        self.outcome, self.reason = outcome, reason


class _Stop(Exception):
    """A host that is asked nothing more in this run."""

    def __init__(self, host: str, reason: str) -> None:
        super().__init__(reason)
        self.host, self.reason = host, reason


def _front_page(url: str) -> bool:
    parts = urlparse(url)
    return parts.path in ("", "/") and not parts.query


def batch_site(url: str) -> str:
    """The host a pause and a stop belong to: the address's host name, `www.` set aside."""
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def read_batch_list(path: Path) -> list[dict]:
    """The addresses of a list: a table with a `url` column (`scope` and `why` kept for the index), else one
    address a line. Each address once, in the list's order. **Refused whole** where a reason holds process text
    (`safewrite.refuse_reason`), before anything is fetched."""
    from . import safewrite

    text = Path(path).read_text(encoding="utf-8-sig")
    lines = [line for line in text.splitlines() if line.strip() and not line.startswith("#")]
    if lines and "url" in lines[0].split("\t"):
        header = lines[0].split("\t")
        rows = [dict(zip(header, line.split("\t"))) for line in lines[1:]]
    else:
        rows = [{"url": line.strip()} for line in lines]
    seen: dict[str, dict] = {}
    for row in rows:
        if row.get("url"):
            safewrite.refuse_reason(row.get("why", ""))
            seen.setdefault(row["url"], {"url": row["url"], "scope": row.get("scope", ""), "why": row.get("why", "")})
    return list(seen.values())


def read_batch_state(path: Path) -> tuple[dict, dict]:
    """``(the last record of every address, every stopped host and why)`` from a state file."""
    done, stopped = {}, {}
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return done, stopped
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue                        # a line cut off by a stop is that address not done
        if "url" in record:
            done[record["url"]] = record
        elif "host" in record:
            if record.get("stopped"):
                stopped[record["host"]] = record["stopped"]
            else:
                stopped.pop(record["host"], None)
    return done, stopped


class Batch:
    """The rules above over one HTTP session. ``http.get(url, headers=, timeout=, stream=, allow_redirects=)``
    is all it asks of the session, so a test passes a fake."""

    def __init__(self, root: Path = WEB, http=None, pause: float = BATCH_PAUSE_SECONDS, sleep=None, clock=None,
                 log=print, skip_hosts=(), archive_dead_hosts: bool = False, agent: str = BATCH_AGENT) -> None:
        import time

        if http is None:
            import requests

            http = requests.Session()
        self.root, self.http, self.pause, self.log, self.agent = Path(root), http, pause, log, agent
        self.sleep, self.clock = sleep or time.sleep, clock or time.monotonic
        self.skip_hosts = tuple(h.lower() for h in skip_hosts)
        self.archive_dead_hosts = archive_dead_hosts
        self.rules: dict[str, Robots | str] = {}      # origin -> its rules, or why it is barred
        self.dead: set[str] = set()                   # origins that did not answer at all
        self.pauses: dict[str, float] = {}
        self.last: dict[str, float] = {}
        self.stopped: dict[str, str] = {}
        self.requests = 0

    # ---- one request

    def _get(self, url: str):
        site = batch_site(url)
        if site in self.last:
            gap = self.pauses.get(site, self.pause) - (self.clock() - self.last[site])
            if gap > 0:
                self.sleep(gap)
        try:
            return self.http.get(url, headers={"User-Agent": self.agent}, allow_redirects=False, stream=True,
                                 timeout=(BATCH_CONNECT_SECONDS, TIMEOUT_SECONDS))
        finally:
            self.last[site] = self.clock()
            self.requests += 1

    def _body(self, response, limit: int, url: str, cut: bool = False) -> bytes:
        raw, started = b"", self.clock()
        try:
            for chunk in response.iter_content(65536):
                raw += chunk
                if len(raw) > limit:
                    if cut:
                        return raw[:limit]
                    raise SnapshotError(f"{url} is over {limit:,} bytes")
                if self.clock() - started > BATCH_BODY_SECONDS:
                    raise _Stop(batch_site(url), f"a body still arriving after {BATCH_BODY_SECONDS}s")
        finally:
            close = getattr(response, "close", None)
            if close:
                close()
        return raw

    # ---- robots.txt

    def robots(self, url: str) -> Robots | str:
        """The rules of the address's host, read once: a :class:`Robots`, or the words for why it is barred."""
        parts = urlparse(url)
        origin = f"{parts.scheme}://{parts.netloc}".lower()
        if origin not in self.rules:
            self.rules[origin] = self._read_robots(origin)
            got = self.rules[origin]
            if isinstance(got, Robots) and got.crawl_delay and got.crawl_delay > self.pause:
                self.pauses[batch_site(url)] = got.crawl_delay
        return self.rules[origin]

    def _read_robots(self, origin: str) -> Robots | str:
        where = origin + "/robots.txt"
        for _hop in range(BATCH_REDIRECTS + 1):
            if self._never(where):
                return f"its robots.txt redirects to {where}, which is not asked"
            try:
                response = self._get(where)
            except Exception as exc:                   # noqa: BLE001 - the session's own errors: no answer
                self.dead.add(origin)
                return f"robots.txt unreadable: no answer ({type(exc).__name__})"
            status = response.status_code
            if status in (301, 302, 303, 307, 308) and response.headers.get("Location"):
                where = urljoin(where, response.headers["Location"])
                continue
            raw = b""
            if status == 200:
                try:
                    raw = self._body(response, ROBOTS_MAX_BYTES, where, cut=True)   # a longer file is read so far
                except Exception as exc:               # noqa: BLE001
                    return f"robots.txt unreadable: {type(exc).__name__}"
            rules = robots_rules(status, raw, self.agent)
            return f"robots.txt unreadable: {rules.unread}" if rules.unread else rules
        return "robots.txt unreadable: too many redirects"

    # ---- what is never asked, and what may be

    def _never(self, url: str) -> str:
        from .government import social_host

        host = (urlparse(url).hostname or "").lower()
        if social_host(url):
            return "social"
        if any(host == h or host.endswith("." + h) for h in self.skip_hosts):
            return "skipped-host"
        if wikipedia_page(url) is not None:
            return "wikipedia"
        return ""

    def check(self, url: str) -> None:
        """Raise unless ``url`` may be asked for now."""
        parts = urlparse(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise _Refused("unreadable", "not an http(s) address")
        never = self._never(url)
        if never:
            raise _Refused(never, {"social": "social media is never fetched", "skipped-host": "a host this run "
                                   "asks nothing of", "wikipedia": "a Wikipedia article: the mirror stores it"}[never])
        self._check_capture(url)
        site = batch_site(url)
        if site in self.stopped:
            raise _Stop(site, self.stopped[site])
        rules = self.robots(url)
        if isinstance(rules, str):
            raise _Stop(site, rules)
        if not rules.allowed(url):
            raise _Refused("robots", f"robots.txt disallows {url}")

    def _check_capture(self, url: str) -> None:
        """Raise where ``url`` is an archive capture of an address its own site would not let us fetch."""
        capture = ARCHIVE_CAPTURE.match(url)
        if capture:
            original = capture.group("original")
            original = original if "://" in original else "http://" + original
            never = self._never(original)
            if never:
                raise _Refused(never, f"the archived address is never fetched ({never})")
            rules = self.robots(original)
            origin = "{0.scheme}://{0.netloc}".format(urlparse(original)).lower()
            if origin in self.dead:
                if not self.archive_dead_hosts:
                    raise _Refused("archive-original-dead", f"{origin} does not answer, so its robots.txt cannot "
                                                            f"be asked; waits for --archive-dead-hosts")
            elif isinstance(rules, str):
                raise _Refused("robots", f"the archived site's {rules}")
            elif not rules.allowed(original):
                raise _Refused("robots", f"the archived site's robots.txt disallows {original}")

    def _robots_wanted(self, url: str) -> str:
        """The address whose host's robots.txt must be read before ``url`` can be judged and is not yet, or ''."""
        wanted = []
        capture = ARCHIVE_CAPTURE.match(url)
        if capture:
            original = capture.group("original")
            wanted.append(original if "://" in original else "http://" + original)
        wanted.append(url)
        for address in wanted:
            parts = urlparse(address)
            if parts.scheme in ("http", "https") and parts.hostname and not self._never(address) \
                    and batch_site(address) not in self.stopped \
                    and f"{parts.scheme}://{parts.netloc}".lower() not in self.rules:
                return address
            if address != url:
                try:
                    self._check_capture(url)
                except _Refused:
                    return ""                      # refused already: the archive's own rules are not needed
        return ""

    def step(self, job: dict) -> dict | None:
        """One request towards snapshotting ``job``: a robots.txt, a hop of a redirect, or the page itself.
        Returns the address's state record once it is settled, else None with ``job['at']`` saying where it
        stands - so that the run can turn to another host while this one's pause passes."""
        url = job["url"]
        at = job.setdefault("at", url)
        hops = job.setdefault("hops", [])
        record = {"url": url}
        try:
            wanted = self._robots_wanted(at)
            if wanted:
                self.robots(wanted)
                return None
            self.check(at)
            site = batch_site(at)
            try:
                response = self._get(at)
            except Exception as exc:                   # noqa: BLE001 - the session's own errors: no answer
                raise _Stop(site, f"no answer ({type(exc).__name__})") from None
            status = response.status_code
            if status in (301, 302, 303, 307, 308) and response.headers.get("Location"):
                if len(hops) >= BATCH_REDIRECTS:
                    raise _Refused("http-error", f"more than {BATCH_REDIRECTS} redirects")
                job["at"] = urljoin(at, response.headers["Location"])
                hops.append(job["at"])
                return None
            if status in STOP_STATUS or 500 <= status < 600:
                raise _Stop(site, f"HTTP {status}")
            if status in (404, 410):
                raise _Refused("gone", f"HTTP {status}")
            if status != 200:
                raise _Refused("http-error", f"HTTP {status}")
            header = str(response.headers.get("Content-Type", ""))
            kind = header.split(";")[0].strip().lower()
            charset = response.encoding if "charset" in header.lower() else None
            try:
                codecs.lookup(charset or "utf-8")
            except LookupError:
                charset = None                         # a charset no codec knows: the page's own markup decides
            try:
                raw = self._body(response, MAX_BYTES, at)
            except (_Stop, SnapshotError):
                raise
            except Exception as exc:                   # noqa: BLE001 - the connection dropped mid-body
                raise _Stop(site, f"no answer ({type(exc).__name__})") from None
            record.update(final_url=at, hops=hops)
            if hops and _front_page(at) and not _front_page(url):
                raise _Refused("gone", "redirects to the site's front page")
            if raw[:5] != b"%PDF-" and (kind in ("text/html", "application/xhtml+xml") or raw.lstrip()[:1] == b"<"):
                title, text = html_text(raw, charset)
                why = wall(title, text, raw, url, at)
                if why:
                    self.stopped.setdefault(site, why)       # the host that served the wall ...
                    raise _Stop(batch_site(url), why)        # ... and the host that led to it
            got = store_raw(raw, url, at, kind, charset, job.get("scope", ""), job.get("why", ""), root=self.root)
            record.update(outcome="stored" if got["stored"] else "held", cite=got["cite"], content_type=kind,
                          bytes=len(raw))
        except _Stop as stop:
            self.stopped.setdefault(stop.host, stop.reason)
            record.update(outcome="stopped", reason=f"{stop.host}: {self.stopped[stop.host]}")
        except _Refused as refused:
            record.update(outcome=refused.outcome, reason=refused.reason)
        except SnapshotError as exc:
            record.update(outcome="unreadable", reason=str(exc))
        except Exception as exc:                       # noqa: BLE001 - a page no reader could take apart
            record.update(outcome="unreadable", reason=f"{type(exc).__name__}: {exc}"[:300])
        if hops:
            record.setdefault("hops", hops)
        return record

    # ---- the run

    def run(self, jobs: list[dict], state: Path, cap: int | None = None, retry_stopped: bool = False) -> dict:
        """Every job once, hosts taking turns. Returns the count of each outcome in this run."""
        from collections import Counter, deque

        state = Path(state)
        done, stopped = read_batch_state(state)
        if retry_stopped:
            for host in stopped:
                self._note(state, {"host": host, "stopped": ""})
        else:
            self.stopped.update(stopped)
        held = {}
        index = self.root / WEB_INDEX
        if index.exists():
            with io.open(index, encoding="utf-8", newline="") as handle:
                for row in csv.DictReader(handle, delimiter="\t", quoting=csv.QUOTE_NONE):
                    held.setdefault(row["url"], row["sha"])
        counts: Counter = Counter()
        queues: dict[str, deque] = {}
        total = 0
        for job in jobs:
            if done.get(job["url"], {}).get("outcome") in BATCH_SETTLED:
                counts["settled before"] += 1
                continue
            queues.setdefault(batch_site(job["url"]), deque()).append(dict(job))
            total += 1
        started = finished = 0
        busy: set[str] = set()         # hosts with an address under way at another host: one address at a time
        while queues:
            capped = cap is not None and started >= cap
            turn = [s for s, q in queues.items() if "at" in q[0] or (s not in busy and not capped)]
            if not turn:
                counts["left"] = sum(len(q) for q in queues.values())
                self.log(f"cap of {cap} reached: {counts['left']} addresses left for the next run")
                break
            site = min(turn, key=lambda s: self.last.get(s, float("-inf")) + self.pauses.get(s, self.pause))
            job = queues[site].popleft()
            if not queues[site]:
                del queues[site]
            if "at" not in job:
                started += 1
            if job["url"] in held:
                record = {"url": job["url"], "outcome": "already", "cite": f"web:{held[job['url']]}"}
            else:
                known = set(self.stopped)
                record = self.step(job)
                for host in sorted(set(self.stopped) - known):
                    self._note(state, {"host": host, "stopped": self.stopped[host]})
                    self.log(f"      STOPPED {host}: {self.stopped[host]}")
                if record is None:                    # not settled yet: it waits its turn at the host it stands at
                    queues.setdefault(batch_site(job["at"]), deque()).appendleft(job)
                    busy.add(batch_site(job["url"]))
                    continue
            busy.discard(batch_site(job["url"]))
            finished += 1
            self._note(state, record)
            counts[record["outcome"]] += 1
            self.log(f"{finished:>5}/{total} {record['outcome']:<10} {job['url']}  "
                     f"{record.get('cite') or record.get('reason', '')}"
                     + (f"  -> {record['final_url']}" if record.get("hops") and record.get("final_url") else ""))
        return dict(counts)

    @staticmethod
    def _note(state: Path, record: dict) -> None:
        state.parent.mkdir(parents=True, exist_ok=True)
        record = {**record, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        with io.open(state, "a", encoding="utf-8", newline="") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------------------- shared

def _one_line(text: str) -> str:
    return " ".join(str(text or "").split())


def append_rows(path: Path, columns, rows) -> None:
    for row in rows:
        _append(path, columns, row)


def _append(path: Path, columns, row: dict) -> None:
    new = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    with io.open(path, "a", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        if new:
            writer.writerow(columns)
        writer.writerow([_one_line(row.get(c, "")) for c in columns])


def snapshot(url: str, scope: str = "", why: str = "", ocr: str | None = None) -> dict:
    """Store `url` wherever it belongs, and return ``{cite, title, stored, file}``."""
    wiki = wikipedia_page(url)
    if wiki is not None:
        return store_wikipedia(*wiki, scope=scope, why=why)
    # Through the government fetcher's host table, so robots.txt and the social-media refusal hold
    # here too, hop by hop: a robots check made apart from the fetch cannot be relied on to stop
    # it, so the fetch itself refuses a disallowed site.
    from .government import Hosts

    return store_web(url, scope=scope, why=why, http=Hosts(), ocr=ocr)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.snapshot", description=__doc__.split("\n\n")[0])
    ap.add_argument("url", nargs="*", help="one or more page URLs")
    ap.add_argument("--for", dest="scope", nargs="*", default=[], metavar="CODE",
                    help="the region codes the page is read for, recorded in the index")
    ap.add_argument("--why", default="", help="one line: what the page is being read for")
    ap.add_argument("--ocr", metavar="SCRIPT",
                    help="read a scanned PDF's pages by OCR in this script (latin, cyrillic, armenian, ...); "
                         f"needs `--with pypdf --with pypdfium2` and {OCR_INSTALL}")
    ap.add_argument("--reread", nargs="+", default=[], metavar="SHA",
                    help="read stored snapshots' bytes again, offline, and rewrite their text; no fetch")
    ap.add_argument("--batch", type=datasets.resolve, metavar="LIST",
                    help="snapshot every address of LIST (a table with a `url` column, or one address a line): "
                         "robots.txt obeyed, a pause per host, a stopped host listed; needs --state")
    ap.add_argument("--state", type=datasets.resolve, metavar="FILE",
                    help="with --batch: where every outcome is appended, and what a later run resumes from")
    ap.add_argument("--cap", type=int, default=None, metavar="N", help="with --batch: end the run after N addresses")
    ap.add_argument("--pause", type=float, default=BATCH_PAUSE_SECONDS, metavar="SECONDS",
                    help="with --batch: the least time between two requests to one host (default: %(default)g; "
                         "a longer Crawl-delay is kept)")
    ap.add_argument("--skip-hosts", type=datasets.resolve, metavar="FILE",
                    help="with --batch: hosts, one a line, that this run asks nothing of (their subdomains too)")
    ap.add_argument("--retry-stopped", action="store_true",
                    help="with --batch: ask again the hosts an earlier run with this state file stopped at")
    ap.add_argument("--archive-dead-hosts", action="store_true",
                    help="with --batch: fetch an archive capture of a site that no longer answers at all")
    args = ap.parse_args(argv)
    if not args.url and not args.reread and not args.batch:
        ap.error("give a URL, --reread SHA, or --batch LIST")
    if args.batch and not args.state:
        ap.error("--batch needs --state FILE")
    # A page title in another script would crash the print on the Windows console (cp1252) after the
    # page was stored, and every later URL of the call would be skipped.
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    if args.batch:
        skip = [line.strip() for line in Path(args.skip_hosts).read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.startswith("#")] if args.skip_hosts else []
        batch = Batch(pause=args.pause, skip_hosts=skip, archive_dead_hosts=args.archive_dead_hosts,
                      log=lambda line: print(line, flush=True))
        counts = batch.run(read_batch_list(args.batch), args.state, cap=args.cap, retry_stopped=args.retry_stopped)
        print("; ".join(f"{name} {n}" for name, n in sorted(counts.items())) + f"; {batch.requests} requests; "
              f"{len(batch.stopped)} hosts stopped", flush=True)
        return 0
    jobs = [(url, lambda u=url: snapshot(u, scope=" ".join(args.scope), why=args.why, ocr=args.ocr))
            for url in args.url]
    jobs += [(f"web:{sha.removeprefix('web:')}", lambda s=sha: reread_web(s.removeprefix("web:"), ocr=args.ocr))
             for sha in args.reread]
    failed = 0
    for what, job in jobs:
        try:
            got = job()
        except (SnapshotError, OSError, RuntimeError) as exc:
            failed += 1
            print(f"FAILED  {what}\n        {exc}")
            continue
        except Exception as exc:                   # noqa: BLE001 - an HTTP error, say, reported plainly
            failed += 1
            print(f"FAILED  {what}\n        {type(exc).__name__}: {exc}")
            continue
        how = "stored" if got["stored"] else "already held (`--reread` reads its bytes again)"
        print(f"{got['cite']}  {how}  {got['title']}\n        {what}\n        {got['file']}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
