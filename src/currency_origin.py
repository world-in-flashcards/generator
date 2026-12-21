"""The currencies' name origins: `currencyOrigin`, appended after `callingCodeShared`.

Ruled 2026-12-17 by Jens Nordmark (@nordmarj) (data RULES.md, "A currency's name origin"): where a currency's own
English Wikipedia article says what the currency is named after, one plain English sentence says so (`The quetzal is
named after the resplendent quetzal, Guatemala's national bird.`), written once per ISO 4217 code, so a shared
currency's origin is written once (the euro's on all its cards). **No source, no row.** It shows only beside the answer
of `place -> currency` and on the "More about" fold's Currency line, never in `mem` or `note`.

**`assets/notes/currency_origin.tsv`** is the committed table, one row per ISO 4217 code: ``code``, ``currency`` (the
currency's name as the deck's `currency` cell wrote it when its article was read), ``origin`` (the sentence) and
``#why``, which cites the stored revision read (``wiki:en:<pageid>@<revid>``) and quotes the article's words.

**The field holds the sentences**, one per currency of the `currency` cell that has a row, in the cell's order, joined
by ``<br>``: a cell naming several currencies (`Indian rupee (INR) / Bhutanese ngultrum (BTN)`) shows each origin in
its currency's place, each sentence naming its own currency. Two codes whose rows say the same sentence (Venezuela's
two bolívars, one article) show it once. The build (:func:`attach`) keeps a row only while the cell still names its
code by the name the row was read under, as the currency recordings do (`src/audio_currency.py`): a currency renamed
since loses a stale origin rather than showing it under another name.

The fill, from the generator::

    uv run python -m src.currency_origin --fetch --report DIR           # store each currency's article (api.php)
    uv run python -m src.currency_origin --passages --report DIR        # the stored articles' naming passages
    uv run python -m src.currency_origin --apply-readings FILE --report DIR [--apply]

``--fetch`` stores every currency's own English article into the Wikipedia mirror through `src.snapshot` (the
action API only, one request at a time, the mirror's User-Agent), a page already held cited as held. ``--passages``
writes what each stored article says about its name, for a reader. ``--apply-readings`` takes a reader's TSV (``code``,
``origin``, ``quote``; ``origin`` ``-`` where the article states no origin), checks every quote against the stored
article's text and every sentence's shape, and writes only a code with no row yet (a row is never overwritten); a dry
run unless ``--apply``.
"""
from __future__ import annotations

import argparse
import html
import re
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from . import audio, datasets, unitcodes

TABLE = datasets.resolve("assets/notes/currency_origin.tsv")
FIELD = "currencyOrigin"
COLUMNS = ("code", "currency", "origin", "#why")
WHY_COLUMN = "#why"
CODE_RE = re.compile(r"[A-Z]{3}")
WIKI = "en"
SEPARATOR = "<br>"
#: The card's name for the field, on `source`'s "Values" line (`src.citations.LABELS`' kind).
LABEL = "Currency's name origin"
RULE = "the rule of 2026-12-17 for a currency's name origin (RULES.md, currency-origin)"
#: What a stored page is kept for, in the mirror's reader index.
FETCH_WHY = "the currency's own article, read for what the currency is named after"
NONE = "-"
#: Between two quotes of one reading, each found on the page by itself.
QUOTE_SEPARATOR = "||"


# ---------------------------------------------------------------------------- the table


def load(path: Path = TABLE) -> dict[str, dict[str, str]]:
    """``ISO 4217 code -> row``; empty where the table does not exist. Every problem is reported at once."""
    if not Path(path).exists():
        return {}
    out, problems = {}, []
    for n, row in enumerate(audio._read_tsv(Path(path)), start=2):
        code = row.get("code", "").strip()
        if not CODE_RE.fullmatch(code):
            problems.append(f"line {n}: {code!r} is not an ISO 4217 code")
            continue
        if code in out:
            problems.append(f"line {n}: {code} twice")
        problems += [f"line {n}: {p}" for p in sentence_problems(row.get("origin", ""))]
        if not row.get("currency", "").strip():
            problems.append(f"line {n}: no currency name")
        if not citations_in(row.get(WHY_COLUMN, "")):
            problems.append(f"line {n}: #why cites no stored revision (wiki:en:<pageid>@<revid>)")
        out[code] = {c: row.get(c, "") for c in COLUMNS}
    if problems:
        raise ValueError(f"{path}: " + "; ".join(problems))
    return out


def citations_in(why: str) -> list[str]:
    from . import citations

    return [m.group(0) for m in citations.WIKI.finditer(why or "")]


def sentence_problems(origin: str) -> list[str]:
    """What is wrong with an origin's shape: one plain sentence, starting with a capital and ending with a full stop,
    no markup, no tab or line break."""
    text = origin or ""
    out = []
    if not text.strip():
        return ["no origin sentence (a currency with no stated origin has no row)"]
    if text != text.strip() or "  " in text or "\t" in text or "\n" in text:
        out.append(f"{text!r}: stray whitespace")
    if not text[:1].isupper():
        out.append(f"{text!r}: does not open with a capital")
    if not text.endswith("."):
        out.append(f"{text!r}: does not end with a full stop")
    if re.search(r"[<>\[\]{}`|]", text) or ";;" in text:
        out.append(f"{text!r}: holds markup")
    if re.search(r"\.\s+[A-Z]", text[:-1]):
        out.append(f"{text!r}: more than one sentence")
    return out


def render(rows: dict[str, dict[str, str]]) -> str:
    """The table's text, rows in code order, with a BOM as every table the owner opens in a spreadsheet."""
    lines = ["\t".join(COLUMNS)]
    for code in sorted(rows):
        lines.append("\t".join(" ".join(str(rows[code].get(c, "")).split()) for c in COLUMNS))
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------- the build


@dataclass
class Attached:
    shown: list[str] = field(default_factory=list)       # the codes whose origin the note shows
    stale: list[str] = field(default_factory=list)       # a row whose name the cell no longer gives
    cites: list[str] = field(default_factory=list)       # the #why of each shown row, for `source`


def attach(note, table: dict[str, dict[str, str]]) -> Attached:
    """Set a built note's `currencyOrigin` from the table: one sentence per currency of the `currency` cell that has a
    row, in the cell's order, each sentence once. Derived on every build, like `currencyAudio`."""
    got, sentences = Attached(), []
    for match in unitcodes.CURRENCY_RE.finditer(note.fields.get("currency", "")):
        code, name = match["code"], match["name"].strip()
        row = table.get(code)
        if row is None:
            continue
        if " ".join(row.get("currency", "").split()) != name:
            got.stale.append(f"{note.code.value} {code}: the table's origin was read for {row.get('currency')!r}, "
                             f"the cell names {name!r}")
            continue
        sentence = html.escape(row["origin"].strip(), quote=False)
        if sentence not in sentences:
            sentences.append(sentence)
            got.cites.append(row.get(WHY_COLUMN, ""))
        got.shown.append(code)
    note.fields[FIELD] = SEPARATOR.join(sentences)
    return got


def values_line(attached: Attached, resolver) -> str:
    """`source`'s line for the origins shown: ``<i>Currency's name origin</i>: <a ...>...</a>``, empty where none."""
    links: dict[str, str] = {}
    for why in attached.cites:
        for text, url in resolver.links(" ".join(citations_in(why))):
            links.setdefault(url, text)
    if not links:
        return ""
    return f"<i>{html.escape(LABEL, quote=False)}</i>: " + ", ".join(
        f'<a href="{html.escape(url)}">{html.escape(text, quote=False)}</a>' for url, text in links.items())


# ---------------------------------------------------------------------------- the fill


def deck_currencies(notes_path: Path | None = None) -> dict[str, dict]:
    """``code -> {name, cards}`` for every ISO 4217 code a `currency` cell of the notes table names, the name as the
    first cell (in code order) writes it, with every card naming the code."""
    cells = {row["code"].strip(): row.get("currency", "") for row in read_tsv(notes_path or datasets.tables("regions.tsv"))
             if row.get("code", "").strip()}
    out: dict[str, dict] = {}
    for card in sorted(cells):
        for match in unitcodes.CURRENCY_RE.finditer(cells[card]):
            entry = out.setdefault(match["code"], {"name": match["name"].strip(), "cards": [], "names": set()})
            entry["cards"].append(card)
            entry["names"].add(match["name"].strip())
    return dict(sorted(out.items()))


def _write_tsv(path: Path, columns, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["\t".join(columns)] + ["\t".join(" ".join(str(r.get(c, "")).split()) for c in columns) for r in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")


def fetch(report: Path, notes_path: Path | None = None, http=None) -> list[dict]:
    """Store each currency's own English article in the mirror (`src.snapshot.store_wikipedia`: the action API, one
    request at a time), a page already held taken as held. Writes ``fetch.tsv`` to ``report``."""
    from . import snapshot

    rows = []
    for code, entry in deck_currencies(notes_path).items():
        title = entry["name"]
        try:
            got = snapshot.store_wikipedia(WIKI, title, None, " ".join(entry["cards"]), FETCH_WHY, http=http)
            rows.append({"code": code, "asked": title, "title": got["title"], "cite": got["cite"],
                         "state": "stored" if got["stored"] else "held", "cards": len(entry["cards"])})
        except Exception as exc:  # noqa: BLE001 - one page's failure is logged, the others go on
            rows.append({"code": code, "asked": title, "title": "", "cite": "", "state": f"error: {exc}",
                         "cards": len(entry["cards"])})
        print(f"{code} {rows[-1]['state']} {rows[-1]['cite']}", flush=True)
    _write_tsv(Path(report) / "fetch.tsv", ("code", "asked", "title", "cite", "state", "cards"), rows)
    return rows


#: The words around a statement of what a name comes from.
NAMING = re.compile(
    r"named (?:after|for|in hono(?:u)?r)|name[sd]? (?:is |was )?(?:derive[sd]?|come[sd]?|originate[sd]?)"
    r"|(?:is |was )?derived from|derives from|derive from|etymolog|takes its name|took its name|origin of the name"
    r"|its name|the name|the word|meaning |means |honou?rs?\b|commemorat",
    re.IGNORECASE)
HEADING = re.compile(r"^(={2,4})\s*(.+?)\s*\1\s*$", re.MULTILINE)


def stored_text(cite: str, root: Path | None = None) -> tuple[str, str]:
    """``(title, cleaned text)`` of the stored revision a ``wiki:`` cite names."""
    import json

    from . import citations, mirror, wikipedia

    m = citations.WIKI.fullmatch(cite)
    if not m:
        raise ValueError(f"{cite!r} is not a wiki cite")
    wiki, pageid, revid = m.groups()
    root = Path(root or mirror.MIRROR)
    for name in (wikipedia.page_file(wiki, pageid), wikipedia.revision_file(wiki, pageid, revid)):
        path = root / name
        if path.exists():
            stored = json.loads(path.read_text(encoding="utf-8"))
            if str(stored.get("revid")) == str(revid):
                return stored["title"], plain_text(stored["wikitext"])
    raise FileNotFoundError(f"{cite}: the revision is not stored")


def _strip_nested(text: str, opener: str, closer: str, line_start: bool = False) -> str:
    """``text`` without every ``opener ... closer`` span, nesting counted, so that an infobox holding a
    template, or a table left open, takes out only itself. An opener never closed takes out nothing."""
    out, depth, i, start = [], 0, 0, 0
    while i < len(text):
        at_line = not line_start or i == 0 or text[i - 1] == "\n"
        if text.startswith(opener, i) and at_line:
            if depth == 0:
                out.append(text[start:i])
                start = i
            depth += 1
            i += len(opener)
        elif depth and text.startswith(closer, i) and at_line:
            depth -= 1
            i += len(closer)
            if depth == 0:
                out.append(" ")
                start = i
        else:
            i += 1
    out.append(text[start:])
    return "".join(out)


def plain_text(wikitext: str) -> str:
    """A stored article's prose, for finding a quote in it: refs, comments, templates and tables taken out
    with their nesting counted, links reduced to their text. ``mirror.clean_wikitext`` loses whole sections
    of some articles (a self-closing ref read as an open one; a deep infobox left standing), so the quotes
    are checked against this text instead."""
    # A self-closing ref first: read as an opening tag, it would take out the prose up to the next ref's end.
    text = re.sub(r"<ref[^>]*/\s*>|<ref[^>]*>.*?</ref>|<!--.*?-->", " ", wikitext, flags=re.S)
    text = re.sub(r"\[\[(?:File|Image):[^\[\]]*(?:\[\[[^\]]*\]\][^\[\]]*)*\]\]", " ", text)
    text = re.sub(r"\[\[(?:[^|\[\]]*\|)?([^\[\]]*)\]\]", r"\1", text)
    text = re.sub(r"\[https?://\S+ ([^\]]*)\]", r"\1", text)
    # A word in another language is written in a template ({{lang|fr|Colonies françaises d'Afrique}},
    # {{Transliteration|ko|rr|won}}, {{gloss|round}}), and it is often the very word a name comes from: keep
    # its last argument.
    text = re.sub(r"\{\{(?:lang|langx|transliteration|transl|gloss|nowrap)\|(?:[^|{}]*\|)*?([^|{}=]+)\}\}",
                  r"\1", text, flags=re.I)
    text = _strip_nested(text, "{{", "}}")
    text = _strip_nested(text, "{|", "|}", line_start=True)
    text = re.sub(r"'''?", "", text)
    return re.sub(r"\n{3,}", "\n\n", text)


def _sentences(text: str) -> list[str]:
    flat = " ".join(text.split())
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z\"'(])", flat) if s.strip()]


def passages(text: str, limit: int = 10) -> list[str]:
    """The sentences of an article that may say what its name comes from: every sentence of a section headed
    Etymology, Name or Naming, then any other sentence with a naming word, ``limit`` in all."""
    out: list[str] = []
    parts = HEADING.split(text)
    # [lead, marks, heading, body, marks, heading, body, ...]
    sections = [("", parts[0])] + [(parts[i + 1], parts[i + 2]) for i in range(1, len(parts) - 2, 3)]
    for heading, body in sections:
        if re.search(r"etymolog|\bname|naming", heading, re.IGNORECASE):
            out += [f"[{heading}] {s}" for s in _sentences(body)][:6]
    for heading, body in sections:
        if re.search(r"etymolog|\bname|naming", heading, re.IGNORECASE):
            continue
        out += [s for s in _sentences(body) if NAMING.search(s) and len(s) < 700]
    return list(dict.fromkeys(out))[:limit]


def write_passages(report: Path, fetched: list[dict] | None = None) -> Path:
    """``passages.md``: each currency's stored article and its naming passages, for a reader."""
    fetched = fetched if fetched is not None else read_tsv(Path(report) / "fetch.tsv")
    lines = ["# What each currency's own English article says about its name", ""]
    for row in fetched:
        lines.append(f"## {row['code']}: {row.get('title') or row.get('asked')} ({row.get('cite') or row['state']})")
        if row.get("cite"):
            _title, text = stored_text(row["cite"])
            found = passages(text)
            lines += [f"- {p}" for p in found] or ["- (no passage with a naming word)"]
        lines.append("")
    out = Path(report) / "passages.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def read_tsv(path: Path) -> list[dict[str, str]]:
    return audio._read_tsv(Path(path))


def _norm(text: str) -> str:
    return " ".join((text or "").replace("’", "'").split())


@dataclass
class Plan:
    rows: dict[str, dict[str, str]] = field(default_factory=dict)      # the new rows
    none: list[dict[str, str]] = field(default_factory=list)          # read, no stated origin
    kept: list[str] = field(default_factory=list)                     # a row there already
    problems: list[str] = field(default_factory=list)


def plan(readings: list[dict[str, str]], fetched: dict[str, dict[str, str]], currencies: dict[str, dict],
         existing: dict[str, dict[str, str]], today: str, text_of=stored_text) -> Plan:
    """What applying a reader's rows would write. A quote must be in the stored article's text, word for word
    (whitespace aside); a sentence must have the shape :func:`sentence_problems` asks for."""
    from . import evidence, wikipedia

    out = Plan()
    seen = set()
    for n, r in enumerate(readings, start=2):
        code, origin, quote = r.get("code", "").strip(), r.get("origin", "").strip(), r.get("quote", "").strip()
        if code in seen:
            out.problems.append(f"line {n}: {code} twice")
            continue
        seen.add(code)
        if code not in currencies:
            out.problems.append(f"line {n}: {code!r} is named by no currency cell")
            continue
        got = fetched.get(code, {})
        if not got.get("cite"):
            out.problems.append(f"line {n}: {code}: no stored article")
            continue
        if origin in ("", NONE):
            out.none.append({"code": code, "title": got.get("title", ""), "cite": got["cite"],
                             "note": r.get("note", "")})
            continue
        if code in existing:
            out.kept.append(code)
            continue
        bad = sentence_problems(origin)
        if bad:
            out.problems += [f"line {n}: {code}: {b}" for b in bad]
            continue
        title, text = text_of(got["cite"])
        quotes = [q.strip() for q in quote.split(QUOTE_SEPARATOR) if q.strip()]
        missing = [q for q in quotes if _norm(q) not in _norm(text)]
        if not quotes or missing:
            out.problems.append(f"line {n}: {code}: a quote is not in {got['cite']} ({title}): "
                                f"{(missing or [quote])[0][:80]!r}")
            continue
        names = currencies[code]["names"]
        if len(names) != 1:
            out.problems.append(f"line {n}: {code}: the cells name it {sorted(names)}")
            continue
        why = (f"origin: read {today} from {got['cite']} ({title}, {wikipedia.page_url(WIKI, title)}) "
               + " ... ".join(evidence.quoted(q) for q in quotes) + f"; {RULE}")
        out.rows[code] = {"code": code, "currency": next(iter(names)), "origin": origin, WHY_COLUMN: why}
    return out


def apply_readings(readings_path: Path, report: Path, apply: bool = False, table: Path | None = None,
                   notes_path: Path | None = None, today: str | None = None) -> Plan:
    from . import safewrite

    table = Path(table or TABLE)
    fetched = {r["code"]: r for r in read_tsv(Path(report) / "fetch.tsv")}
    existing = load(table)
    p = plan(read_tsv(readings_path), fetched, deck_currencies(notes_path), existing,
             today or date.today().isoformat())
    if p.problems:
        return p
    if apply and p.rows:
        safewrite.write_text(table, render({**existing, **p.rows}), encoding="utf-8-sig")
    return p


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--fetch", action="store_true", help="store each currency's own English article")
    mode.add_argument("--passages", action="store_true", help="write the stored articles' naming passages")
    mode.add_argument("--apply-readings", type=Path, metavar="FILE", help="a reader's TSV: code, origin, quote")
    ap.add_argument("--report", type=Path, required=True, help="the folder for fetch.tsv, passages.md and the logs")
    ap.add_argument("--apply", action="store_true", help="with --apply-readings: write the table")
    args = ap.parse_args(argv)
    args.report.mkdir(parents=True, exist_ok=True)
    if args.fetch:
        rows = fetch(args.report)
        bad = [r for r in rows if not r["cite"]]
        print(f"{len(rows)} currencies, {len(rows) - len(bad)} articles stored or held, {len(bad)} failed")
        return 1 if bad else 0
    if args.passages:
        print(write_passages(args.report))
        return 0
    p = apply_readings(args.apply_readings, args.report, apply=args.apply)
    for line in p.problems:
        print(f"problem: {line}", file=sys.stderr)
    _write_tsv(args.report / "no_stated_origin.tsv", ("code", "title", "cite", "note"), p.none)
    print(f"{len(p.rows)} rows {'written' if args.apply and not p.problems else 'to write'}, {len(p.kept)} kept, "
          f"{len(p.none)} with no stated origin, {len(p.problems)} problems")
    return 1 if p.problems else 0


if __name__ == "__main__":
    sys.exit(main())
