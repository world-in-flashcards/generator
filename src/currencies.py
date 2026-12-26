"""The Currency notes: one note per currency, written as the ``World in Flashcards::Currencies`` deck.

Ruled 2026-12-22 by Jens Nordmark (@nordmarj): a currency is an entity of its own, keyed ``C000001``... in
`assets/notes/entities.tsv` (`src.keys`), its media named after that key (`media.currency_audio_basename`), its deck a
subdeck of the world deck under a pinned id, and also an AnkiWeb part of its own (`src.deck.CURRENCY_PART`). The note
type is the deck writer's (`wif_deck.currency`); this module knows nothing of maps.

The tables, in the data repository (`assets/notes/`):

- ``currencies.tsv``: one row per currency, keyed on its entity key, every value typed and cited in ``#why``. ``code``
  is the ISO 4217 code, ``-`` where there is none, or an established unofficial code with ``codeStatus``
  ``unofficial`` (the Transnistrian ruble's PRB).
- ``currency_subunit_exclusions.tsv``: the subunit names that never ask for their currency, ``kind`` ``variant`` (a
  spelling of another currency's subunit) or ``other-currency`` (another currency's own name).
- ``currency_sign_exclusions.tsv``: the signs that never ask for their currency, because another currency's article
  lists the same sign beside its own first one (the Thai baht's ``฿``, also the Panamanian balboa's).
- ``audio_currency_subunit.tsv``: the chosen recording of each subunit slot's native name (``key``, ``code``,
  ``slot``, ``spelling``, ``language``, ``file``, ``#why``), ``file`` ``-`` where a person ruled none usable.

What the build generates:

- ``isoNumeric`` and ``minorUnits`` from ISO 4217 List One (the stored snapshot ``web:33139b438657d1ce``), and the check
  that every code the table writes is in it, except one marked ``unofficial``, which must not be;
- ``places``: the cards whose `currency` cell (`regions.tsv`) names the currency, by their English names;
- ``currencyOrigin`` from `currency_origin.tsv`, and ``currencyEngAudio`` from the Region note's choice,
  `audio_currency.tsv`, both keyed on the ISO code and used only while their row still names this currency;
- ``symbol``: the sign as the table writes it, or, where common fonts lack the character (the Saudi riyal's, the Omani
  rial's, the Maldivian rufiyaa's and the Kyrgyz som's), the drawing ``data/currency_signs/<key>.svg`` holds, written
  into the field as an inline SVG in the text's own colour and size (:func:`sign_html`), credited in ``source``; with no
  drawing at hand the character stands;
- ``symbolOwn`` and ``subunitNOwn``: the sign and each subunit's name, filled only where no other currency writes the
  same (case, dots and spaces aside for a sign, case and diacritics for a name) and the exclusions do not list it, so
  a shared one asks nothing;
- ``subunitNAudio``: the recording the subunit table chooses for the slot, only while it says the slot's native name;
- the tags: the places' UN M49 continent tags, as their Region cards carry them, and the currency's kind,
  ``WiF::currency-type::`` ``union``, ``unofficial-code``, ``no-code`` or ``national``;
- the study order: the currencies most places use first (their count of place cards), then by key;
- ``source``: the recordings' credits and the links the row's ``#why`` cites;
- ``wifKey``: the entity key; the GUID is the one `entities.tsv` froze when the key was minted.

The recordings are the chosen Commons files' MP3 transcodes, fetched into ``data/audio_currency/`` (beside the Region
note's ``<ISO>-cu1.mp3``) as ``C000123-cu1.mp3`` and ``C000123-su1.mp3`` with an attribution row each in its
``sources.tsv``: ``--fetch`` (a dry run unless ``--apply``) through `audio.fetch`, which copies a file already fetched
for another basename instead of asking Commons again.

    uv run python -m src.currencies --out out/currencies/currencies.apkg     # the deck alone, manifest.json beside it
    uv run python -m src.currencies --fetch [--apply]                       # the recordings
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, replace
from pathlib import Path

import genanki
import wif_deck
from wif_deck.currency import CURRENCY, FIELD_NAMES, SUBUNIT_SLOTS
from wif_deck.package import (CURRENCY_DECK_ID, CURRENCY_DECK_NAME, FIXED_TIMESTAMP, PARENT_DECK_NAME, Deck, Note,
                              deck_id_for)

from . import attribution, audio, audio_currency, citations, currency_origin, datasets, keys, media, notedata, unitcodes
from .notes import TAG_ROOT, continent_tag

TABLE = datasets.resolve("assets/notes/currencies.tsv")
EXCLUSIONS = datasets.resolve("assets/notes/currency_subunit_exclusions.tsv")
SIGN_EXCLUSIONS = datasets.resolve("assets/notes/currency_sign_exclusions.tsv")
SUBUNIT_AUDIO = datasets.resolve("assets/notes/audio_currency_subunit.tsv")
SIGNS_DIR = datasets.path("currency_signs")
REGIONS = datasets.resolve("assets/notes/regions.tsv")
AUDIO_DIR = audio_currency.AUDIO_DIR
LIST_ONE_CITE = "web:33139b438657d1ce"
LIST_ONE_RAW = datasets.path("web", "33139b438657d1ce.raw")
UNOFFICIAL = "unofficial"
NONE = "-"
WHY = "#why"
KEY_RE = media.CURRENCY_KEY_RE
CODE_RE = re.compile(r"[A-Z]{3}")
TABLE_FIELDS = ("currencyEng", "currencyOri", "currencyIPA", "language", "code", "codeStatus", "symbol",
                *[f"subunit{i}{p}" for i in range(1, SUBUNIT_SLOTS + 1) for p in ("", "Ratio", "Symbol")],
                *[f"subunit{i}{p}" for i in range(1, SUBUNIT_SLOTS + 1) for p in ("Ori", "IPA")],
                "issuer", "union", "adopted", "ended", "note")
TYPE_TAG = f"{TAG_ROOT}::currency-type::"
EXCLUSION_KINDS = ("variant", "other-currency")
SUBUNIT_AUDIO_COLUMNS = ("key", "code", "slot", "spelling", "language", "file", WHY)
# What `source` calls each field the `#why` cites for.
LABELS = {"currencyEng": "English name", "currencyOri": "Native name", "language": "Native name",
          "currencyIPA": "Pronunciation", "code": "Code", "codeStatus": "Code", "symbol": "Sign",
          **{f"subunit{i}{p}": "Subunits" for i in range(1, SUBUNIT_SLOTS + 1) for p in ("", "Ratio", "Symbol")},
          **{f"subunit{i}Ori": "Subunits' native names" for i in range(1, SUBUNIT_SLOTS + 1)},
          **{f"subunit{i}IPA": "Subunits' pronunciation" for i in range(1, SUBUNIT_SLOTS + 1)},
          "issuer": "Issuer", "union": "Union", "adopted": "Since", "ended": "Until", "note": "Note"}


class CurrencyTableError(ValueError):
    pass


@dataclass
class CurrencyNote:
    key: str
    guid: str
    fields: dict[str, str]
    tags: list[str]
    media: list[Path] = field(default_factory=list)
    audio: list[dict] = field(default_factory=list)
    place_codes: list[str] = field(default_factory=list)

    def ordered_fields(self) -> list[str]:
        return [self.fields.get(name, "") for name in FIELD_NAMES]


# ------------------------------------------------------------------------------------------------- reading


def read_tsv(path: Path) -> list[dict[str, str]]:
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return [{k: (v or "") for k, v in row.items()}
                for row in csv.DictReader(fh, delimiter="\t", quoting=csv.QUOTE_NONE)]


def load_table(path: Path = TABLE) -> list[dict[str, str]]:
    """The table's rows in key order; every problem reported at once, among them a subunit with no fraction."""
    rows, problems, seen = read_tsv(path), [], set()
    for n, row in enumerate(rows, start=2):
        key = row.get("key", "")
        if not KEY_RE.fullmatch(key):
            problems.append(f"line {n}: {key!r} is not a currency key (mint it: `python -m src.keys --mint --apply`)")
        if key in seen:
            problems.append(f"line {n}: {key} twice")
        seen.add(key)
        if not row.get("currencyEng"):
            problems.append(f"line {n}: no currencyEng")
        code, status = row.get("code", ""), row.get("codeStatus", "")
        if code not in ("", NONE) and not CODE_RE.fullmatch(code):
            problems.append(f"line {n}: code {code!r} is not three capitals")
        if status not in ("", UNOFFICIAL):
            problems.append(f"line {n}: codeStatus {status!r} is neither empty nor {UNOFFICIAL!r}")
        for i in range(1, SUBUNIT_SLOTS + 1):
            if (row.get(f"subunit{i}Ori") or row.get(f"subunit{i}IPA")) and row.get(f"subunit{i}") in ("", NONE):
                problems.append(f"line {n}: subunit{i} has a native name or IPA and no name")
            if row.get(f"subunit{i}IPA") and not row.get(f"subunit{i}Ori"):
                problems.append(f"line {n}: subunit{i}IPA with no native name it pronounces")
            ratio = row.get(f"subunit{i}Ratio", "")
            if ratio and not (ratio.isdigit() and int(ratio) > 1):
                problems.append(f"line {n}: subunit{i}Ratio {ratio!r} is not a denominator")
            if (sub := row.get(f"subunit{i}", "")) not in ("", NONE) and not ratio:
                problems.append(f"line {n}: subunit{i} {sub!r} has no subunit{i}Ratio")
            if (ratio or row.get(f"subunit{i}Symbol")) and row.get(f"subunit{i}") in ("", NONE):
                problems.append(f"line {n}: subunit{i} has a ratio or sign and no name")
        for name in TABLE_FIELDS:
            if row.get(name) and not attribution.parse(row.get(WHY, "")).get(name):
                problems.append(f"line {n}: {name} has a value and no `#why`")
    if problems:
        raise CurrencyTableError(f"{path}: " + "; ".join(problems))
    return sorted(rows, key=lambda r: r["key"])


def guids(rows: list[dict[str, str]], entities: list[keys.Entity]) -> dict[str, str]:
    """``key -> frozen GUID`` from the currencies' entities; a row whose key no entity holds, or whose code is not its
    entity's, is refused (every problem at once)."""
    by_key = {e.key: e for e in entities if keys.is_currency(e)}
    out, problems = {}, []
    for row in rows:
        entity = by_key.get(row["key"])
        expected = keys.currency_entity_code(row) or row["key"]
        if entity is None:
            problems.append(f"{row['key']} {row.get('currencyEng')}: no entities.tsv row (`python -m src.keys --mint`)")
        elif entity.code != expected:
            problems.append(f"{row['key']} {row.get('currencyEng')}: entities.tsv holds {entity.code}, the table "
                            f"{expected}")
        elif entity.status != keys.LIVE:
            problems.append(f"{row['key']} {row.get('currencyEng')}: its entity is {entity.status}")
        else:
            out[row["key"]] = entity.guid
    if problems:
        raise CurrencyTableError(f"{len(problems)} problem(s): " + "; ".join(problems))
    return out


def list_one(raw: Path = LIST_ONE_RAW) -> dict[str, dict[str, str]]:
    """ISO 4217 List One as stored: ``code -> {CcyNm, CcyNbr, CcyMnrUnts}``, fund codes left out."""
    import xml.etree.ElementTree as ET

    out: dict[str, dict[str, str]] = {}
    for entry in ET.fromstring(Path(raw).read_bytes()).iter("CcyNtry"):
        values = {child.tag: (child.text or "").strip() for child in entry}
        name = entry.find("CcyNm")
        if not values.get("Ccy") or (name is not None and name.get("IsFund")):
            continue
        out.setdefault(values["Ccy"], {k: values.get(k, "") for k in ("CcyNm", "CcyNbr", "CcyMnrUnts")})
    return out


def region_currencies(path: Path = REGIONS) -> tuple[dict[str, list[str]], dict[str, str]]:
    """``join key -> card codes`` from every `currency` cell (``CODE`` for a part written ``Name (CODE)``, ``name:Name``
    for a codeless one), and ``card code -> placeEng``."""
    data = notedata.load(path, notedata._alpha2_to_alpha3())
    users: dict[str, list[str]] = {}
    names: dict[str, str] = {}
    for code, row in data.rows.items():
        names[code] = row.get("placeEng", "")
        for part in row.get("currency", "").split(unitcodes.SEPARATOR):
            part = part.strip()
            if not part or part == NONE:
                continue
            match = unitcodes.CURRENCY_RE.fullmatch(part)
            users.setdefault(match["code"] if match else f"name:{part}", []).append(code)
    return users, names


def _folded(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).casefold().split())


def _folded_sign(sign: str) -> str:
    """A sign with case, dots and spaces aside: ``kr.`` and ``kr``, ``F.CFA`` and ``FCFA`` are one sign."""
    return "".join(c for c in unicodedata.normalize("NFC", sign) if c != "." and not c.isspace()).casefold()


def load_sign_exclusions(path: Path | None = SIGN_EXCLUSIONS) -> dict[str, dict[str, str]]:
    """The signs that never ask for their currency: ``folded sign -> row`` (`sign`, `currency`, `also`, `#why`).
    None or a missing file is no table; every problem reported at once."""
    if path is None or not Path(path).exists():
        return {}
    out, problems = {}, []
    for n, row in enumerate(read_tsv(path), start=2):
        sign = row.get("sign", "")
        if not sign or not row.get("currency") or not row.get("also"):
            problems.append(f"line {n}: a sign, its currency and the other currency are all needed")
        if not row.get(WHY):
            problems.append(f"line {n}: {sign!r} has no `#why`")
        if _folded_sign(sign) in out:
            problems.append(f"line {n}: {sign!r} twice")
        out[_folded_sign(sign)] = row
    if problems:
        raise CurrencyTableError(f"{path}: " + "; ".join(problems))
    return out


def load_exclusions(path: Path | None = EXCLUSIONS) -> dict[str, dict[str, str]]:
    """The subunit names that never ask for their currency: ``folded name -> row`` (`name`, `kind`, `group`, `#why`).
    None or a missing file is no table; every problem reported at once."""
    if path is None or not Path(path).exists():
        return {}
    out, problems = {}, []
    for n, row in enumerate(read_tsv(path), start=2):
        name = row.get("name", "")
        if not name:
            problems.append(f"line {n}: no name")
        if row.get("kind") not in EXCLUSION_KINDS:
            problems.append(f"line {n}: kind {row.get('kind')!r} is not one of {', '.join(EXCLUSION_KINDS)}")
        if not row.get(WHY):
            problems.append(f"line {n}: {name!r} has no `#why`")
        if _folded(name) in out:
            problems.append(f"line {n}: {name!r} twice")
        out[_folded(name)] = row
    if problems:
        raise CurrencyTableError(f"{path}: " + "; ".join(problems))
    return out


def load_subunit_audio(path: Path | None = SUBUNIT_AUDIO) -> dict[tuple[str, int], dict[str, str]]:
    """The chosen recording of each slot's native name: ``(key, slot) -> row``, ``file`` ``-`` where none is usable.
    None or a missing file is no table; every problem reported at once."""
    if path is None or not Path(path).exists():
        return {}
    out, problems = {}, []
    slots = {str(i) for i in range(1, SUBUNIT_SLOTS + 1)}
    for n, row in enumerate(read_tsv(path), start=2):
        if not KEY_RE.fullmatch(row.get("key", "")) or row.get("slot", "") not in slots:
            problems.append(f"line {n}: {row.get('key')!r} slot {row.get('slot')!r}")
            continue
        if not row.get("file") or not row.get(WHY):
            problems.append(f"line {n}: no file (write `{NONE}` for none) or no `#why`")
        if (row["key"], int(row["slot"])) in out:
            problems.append(f"line {n}: {row['key']} slot {row['slot']} twice")
        out[(row["key"], int(row["slot"]))] = row
    if problems:
        raise CurrencyTableError(f"{path}: " + "; ".join(problems))
    return out


# ------------------------------------------------------------------------------------------------- the build


def own_values(rows: list[dict[str, str]], excluded=frozenset(),
               shared_signs=frozenset()) -> tuple[set[str], set[str]]:
    """The signs written by one currency only (folded: case, dots and spaces aside) and not in ``shared_signs``, and the
    subunit names written by one currency only (case and diacritics aside, across every slot) and not ``excluded``
    (folded names): what may ask for its currency."""
    signs: dict[str, set[str]] = {}
    subunits: dict[str, set[str]] = {}
    for row in rows:
        if row.get("symbol"):
            signs.setdefault(_folded_sign(row["symbol"]), set()).add(row["key"])
        for i in range(1, SUBUNIT_SLOTS + 1):
            name = row.get(f"subunit{i}", "")
            if name and name != NONE:
                subunits.setdefault(_folded(name), set()).add(row["key"])
    return ({s for s, owners in signs.items() if len(owners) == 1 and s not in shared_signs},
            {s for s, owners in subunits.items() if len(owners) == 1 and s not in excluded})


def sign_html(path: Path, character: str) -> str:
    """A sign's drawing as an inline SVG: its paths and their transforms only, every colour of the source's replaced by
    the text's (so it reads in night mode too), a capital's height, sitting on the line; ``character`` as its title."""
    ns = "{http://www.w3.org/2000/svg}"
    root = ET.parse(path).getroot()
    size = [f"{float(root.get(side, '0').removesuffix('px')):g}" for side in ("width", "height")]
    box = root.get("viewBox") or " ".join(["0 0", *size])

    def walk(el) -> str:
        move = f' transform="{html.escape(el.get("transform"))}"' if el.get("transform") else ""
        if el.tag == ns + "path":
            return f'<path{move} d="{html.escape(" ".join(el.get("d").split()))}"/>'
        if el.tag in (ns + "g", ns + "svg"):
            inner = "".join(walk(child) for child in el)
            return f"<g{move}>{inner}</g>" if inner and move else inner
        return ""

    paths = walk(root)
    if not paths:
        raise CurrencyTableError(f"{path}: no path to draw")
    return (f'<svg class="csign" viewBox="{html.escape(box)}" fill="currentColor" '
            f'style="height:.72em;vertical-align:-.02em">'
            f"<title>{html.escape(character)}</title>{paths}</svg>")


def load_signs(directory: Path | None = SIGNS_DIR) -> dict[str, tuple[Path, dict[str, str]]]:
    """``key -> (drawing, its attribution row)`` for the signs common fonts lack; none without the folder. A drawing
    with no row in its ``sources.tsv``, or a row with no source or licence, is refused."""
    if directory is None or not Path(directory).is_dir():
        return {}
    table = Path(directory) / "sources.tsv"
    rows = {r["file"]: r for r in read_tsv(table)} if table.exists() else {}
    out, problems = {}, []
    for path in sorted(Path(directory).glob("*.svg")):
        row = rows.get(path.name, {})
        if not KEY_RE.fullmatch(path.stem):
            problems.append(f"{path.name} is not named after a currency key")
        elif not (row.get("source") and row.get("licence")):
            problems.append(f"{path.name} has no row with a source and a licence")
        else:
            out[path.stem] = (path, row)
    if problems:
        raise CurrencyTableError(f"{table}: " + "; ".join(problems))
    return out


def says_native(spelling: str, native: str) -> bool:
    """A recording's spelling says a native name where it is the name, or one of its halves (` / `), exactly (NFC)."""
    halves = [audio.nfc(h.strip()) for h in native.split(" / ")]
    return audio.nfc(spelling.strip()) in halves


def iso_code(row: dict[str, str]) -> str:
    """The row's ISO 4217 code, or empty: none, or an unofficial one."""
    code = row.get("code", "")
    return code if code not in ("", NONE) and row.get("codeStatus") != UNOFFICIAL else ""


def currency_type(row: dict[str, str]) -> str:
    """The currency-type facet: `union`, `unofficial-code`, `no-code` or `national`."""
    if row.get("union"):
        return "union"
    if row.get("codeStatus") == UNOFFICIAL:
        return "unofficial-code"
    if row.get("code") in ("", NONE):
        return "no-code"
    return "national"


def study_order(notes: list[CurrencyNote]) -> list[CurrencyNote]:
    """The currencies most places use first (their count of place cards), then by key."""
    return sorted(notes, key=lambda n: (-len(n.place_codes), n.key))


def recordings_wanted(rows: list[dict[str, str]], recordings: dict, subunit_audio: dict,
                      log=None) -> dict[tuple[str, str, int], dict[str, str]]:
    """``(key, role, slot) -> row with its Commons file``: the recordings the notes play, each only while it still says
    what its field shows - the English name's (`audio_currency.says`) or the slot's native name (:func:`says_native`).
    Its basename is ``media.currency_audio_basename(key, role, slot)``."""
    out: dict[tuple[str, str, int], dict[str, str]] = {}
    for row in rows:
        key, name, code = row["key"], row["currencyEng"], iso_code(row)
        rec = recordings.get(code) if code else None
        if rec and rec.get("file", NONE).strip() not in ("", NONE):
            if audio_currency.says(rec.get("spelling", ""), name):
                out[(key, "currencyAudio", 1)] = rec
            elif log:
                log(f"  audio: {key} {code}: the table's {rec.get('spelling')!r} does not say {name!r}")
        for i in range(1, SUBUNIT_SLOTS + 1):
            srec = subunit_audio.get((key, i))
            if not srec or srec.get("file", NONE).strip() in ("", NONE):
                continue
            if srec.get("code", code) not in (row.get("code", ""), ""):
                raise CurrencyTableError(f"{key} slot {i}: the recordings' table says {srec.get('code')!r}, the "
                                         f"currency table {row.get('code')!r}")
            native = row.get(f"subunit{i}Ori", "")
            if native and says_native(srec.get("spelling", ""), native):
                out[(key, "subunitAudio", i)] = srec
            elif log:
                log(f"  audio: {key} slot {i}: {srec.get('spelling')!r} does not say {native!r}")
    return out


def _place_list(codes: list[str], names: dict[str, str]) -> str:
    shown = sorted({names.get(c) or c for c in codes}, key=lambda s: (_folded(s), s))
    return ", ".join(html.escape(s, quote=False) for s in shown)


def _values_lines(why: dict[str, str], fields: dict[str, str], resolver) -> list[str]:
    grouped: dict[tuple, list[str]] = {}
    for name in FIELD_NAMES:
        if name not in LABELS or not fields.get(name) or not why.get(name):
            continue
        links = tuple(resolver.links(why[name]))
        if links:
            labels = grouped.setdefault(links, [])
            if LABELS[name] not in labels:
                labels.append(LABELS[name])
    return [f"<i>{html.escape(', '.join(labels), quote=False)}</i>: " + ", ".join(
        f'<a href="{html.escape(url)}">{html.escape(text, quote=False)}</a>' for text, url in links)
        for links, labels in grouped.items()]


def build_notes(rows: list[dict[str, str]], guid_of: dict[str, str], users: dict[str, list[str]],
                names: dict[str, str], listed: dict[str, dict[str, str]], origins: dict, recordings: dict,
                audio_dir: Path, audio_sources: dict, resolver=None, log=print, excluded=None,
                subunit_audio=None, shared_signs=None, sign_pictures=None) -> list[CurrencyNote]:
    """One note per table row, most-used first. Refused, every problem at once: a code List One does not list unless
    marked unofficial, a code marked unofficial that it does list, a currency no card names, a recording whose file or
    attribution row is missing."""
    signs, subunit_names = own_values(rows, frozenset(excluded or ()), frozenset(shared_signs or ()))
    wanted = recordings_wanted(rows, recordings, subunit_audio or {}, log=log)
    problems, notes = [], []
    for row in rows:
        key, code, status, name = row["key"], row.get("code", ""), row.get("codeStatus", ""), row["currencyEng"]
        iso = iso_code(row)
        if iso and iso not in listed:
            problems.append(f"{key} {name}: {code} is not in ISO 4217 List One and not marked {UNOFFICIAL}")
        if status == UNOFFICIAL and code in listed:
            problems.append(f"{key} {name}: {code} is in List One but marked {UNOFFICIAL}")
        join = iso or f"name:{name}"
        places = users.get(join, [])
        if not places:
            problems.append(f"{key} {name}: no card's `currency` cell names it ({join})")
        fields = {f: row.get(f, "") for f in TABLE_FIELDS}
        # `-` is deliberately blank: the note gets an empty field, never the dash itself
        for blank in ("code", *(f"subunit{i}" for i in range(1, SUBUNIT_SLOTS + 1))):
            if fields[blank] == NONE:
                fields[blank] = ""
        if iso in listed:
            fields["isoNumeric"], fields["minorUnits"] = listed[iso]["CcyNbr"], listed[iso]["CcyMnrUnts"]
        fields["places"] = _place_list(places, names)
        if row.get("symbol") and _folded_sign(row["symbol"]) in signs:
            fields["symbolOwn"] = row["symbol"]
        drawing = (sign_pictures or {}).get(key)
        if drawing and row.get("symbol"):
            fields["symbol"] = sign_html(drawing[0], row["symbol"])
            if fields.get("symbolOwn"):                       # the field the sign card's front prints
                fields["symbolOwn"] = fields["symbol"]
        for i in range(1, SUBUNIT_SLOTS + 1):
            sub = row.get(f"subunit{i}", "")
            if sub and sub != NONE and _folded(sub) in subunit_names:
                fields[f"subunit{i}Own"] = sub
        fields["wifKey"] = key
        note = CurrencyNote(key=key, guid=guid_of[key], fields=fields, tags=[], place_codes=sorted(places))
        # what it is named after: keyed on the ISO code, used only while the row names this currency
        origin_cites = []
        if iso and (o := origins.get(iso)) and " ".join(o.get("currency", "").split()) == name:
            note.fields["currencyOrigin"] = html.escape(o["origin"].strip(), quote=False)
            origin_cites.append(o.get("#why", ""))
        # the recordings: the English name's, then each subunit slot's native name's
        credits = []
        for (k, role, slot), rec in sorted(wanted.items()):
            if k != key:
                continue
            file = media.currency_audio_basename(key, role, slot)
            path = Path(audio_dir) / file
            src = audio_sources.get(file)
            target = "currencyEngAudio" if role == "currencyAudio" else f"subunit{slot}Audio"
            if not path.exists():
                problems.append(f"{key} {name}: recording {file} is not in {audio_dir} (`python -m src.currencies "
                                f"--fetch --apply`)")
            elif src is None or src.get("commons_file") != rec["file"]:
                problems.append(f"{key} {name}: no attribution row naming {rec['file']!r} for {file}")
            else:
                note.fields[target] = f"[sound:{file}]"
                note.media.append(path)
                note.audio.append({"field": target, "basename": file, "commons_file": rec["file"],
                                   "spelling": audio.nfc(rec.get("spelling", ""))})
                credits.append(audio.credit_line(src))
        # the places' continent tags, as their Region cards carry them, and the kind
        tags = {continent_tag(notedata.country_of(place), place) for place in places} - {""}
        tags.add(TYPE_TAG + currency_type(row))
        note.tags = sorted(tags)
        values = []
        if resolver is not None:
            values = _values_lines(attribution.parse(row.get(WHY, "")), note.fields, resolver)
            if note.fields.get("isoNumeric"):
                values.append("<i>Numeric code, decimals</i>: " + ", ".join(
                    f'<a href="{html.escape(url)}">{html.escape(text, quote=False)}</a>'
                    for text, url in resolver.links(LIST_ONE_CITE)))
            if origin_cites:
                values.append(currency_origin.values_line(currency_origin.Attached(cites=origin_cites), resolver))
        sign_credit = []
        if drawing and row.get("symbol"):
            by = html.escape(", ".join(v for v in (drawing[1]["credit"], drawing[1]["licence"]) if v), quote=False)
            sign_credit = [f'<a href="{html.escape(drawing[1]["source"])}">The sign\'s drawing</a>, {by}']
        note.fields["source"] = citations.headed([("Sign", sign_credit), ("Audio", list(dict.fromkeys(credits))),
                                                  (citations.HEADING, values)])
        notes.append(note)
    if problems:
        raise CurrencyTableError(f"{len(problems)} problem(s): " + "; ".join(problems))
    return study_order(notes)


@dataclass
class CurrencySet:
    """The built currency notes and the tables they came from, ready to package."""

    notes: list[CurrencyNote]
    table: Path

    @property
    def media(self) -> list[Path]:
        return sorted({p for n in self.notes for p in n.media})

    @staticmethod
    def own_deck() -> Deck:
        return own_deck()

    def package_notes(self, deck: Deck | None = None, start: int = 1) -> list[Note]:
        """The notes as the deck writer takes them, in study order from new position ``start``, in ``deck`` (the
        currencies' subdeck, or their AnkiWeb part)."""
        deck = deck or own_deck()
        return [Note(guid=n.guid, fields=n.ordered_fields(), tags=n.tags, note_type=CURRENCY, deck=deck, due=i)
                for i, n in enumerate(self.notes, start=start)]


def build(tables: Path | None = None, audio_dir: Path = AUDIO_DIR, resolver=None, log=print,
          entities: Path | None = None) -> CurrencySet:
    """Every currency of ``tables`` (default the data repo's `assets/notes/`): the currency table, its exclusions and
    subunit recordings, the regions' `currency` cells, the origins and the Region note's recording choice."""
    tables = Path(tables) if tables else TABLE.parent
    table = tables / TABLE.name
    rows = load_table(table)
    guid_of = guids(rows, keys.load_entities(entities or tables / keys.ENTITIES_FILE.name, every=True))
    users, names = region_currencies(tables / REGIONS.name)
    notes = build_notes(
        rows, guid_of, users, names, list_one(),
        currency_origin.load(tables / currency_origin.TABLE.name), audio_currency.load(tables / audio_currency.TABLE.name),
        audio_dir, audio.load_sources(audio_dir), resolver, log=log,
        excluded=load_exclusions(tables / EXCLUSIONS.name), subunit_audio=load_subunit_audio(tables / SUBUNIT_AUDIO.name),
        shared_signs=load_sign_exclusions(tables / SIGN_EXCLUSIONS.name), sign_pictures=load_signs())
    return CurrencySet(notes, table)


# ------------------------------------------------------------------------------------------------- writing


def own_deck() -> Deck:
    """The currencies' subdeck under its pinned id, its description a pointer to the top-level deck's (Anki keeps an
    existing description an empty one would replace)."""
    return Deck(CURRENCY_DECK_ID, CURRENCY_DECK_NAME, f"<p>Data sources and licences: see the {PARENT_DECK_NAME} deck.</p>")


def write_deck(currencies: CurrencySet, out_path: Path, timestamp: int = FIXED_TIMESTAMP) -> Path:
    """The currencies alone: the top-level deck, as the world build packages it, and the currencies' subdeck."""
    from .deck import top_description

    top = Deck(deck_id_for(PARENT_DECK_NAME), PARENT_DECK_NAME, top_description())
    own = own_deck()
    return wif_deck.write_package(currencies.package_notes(own), out_path, decks=[top, own],
                                  media_paths=currencies.media, timestamp=timestamp)


def card_counts(notes: list[CurrencyNote]) -> dict[str, int]:
    """How many cards each template makes, as genanki decides them for the package."""
    model = CURRENCY.model()
    counts = {t["name"]: 0 for t in CURRENCY.templates}
    for n in notes:
        for card in genanki.Note(model=model, fields=n.ordered_fields(), guid=n.guid).cards:
            counts[CURRENCY.templates[card.ord]["name"]] += 1
    return counts


def manifest_section(currencies: CurrencySet) -> dict:
    """The currencies' part of a manifest: the deck, the note type, the counts and every note."""
    notes = currencies.notes
    return {
        "deck": {"name": CURRENCY_DECK_NAME, "deck_id": CURRENCY_DECK_ID, "model_id": CURRENCY.model_id,
                 "model_name": CURRENCY.name},
        "table": datasets.label(currencies.table),
        "note_count": len(notes),
        "card_counts": card_counts(notes),
        "notes": [{"key": n.key, "guid": n.guid, "places": n.place_codes, "tags": n.tags,
                   "media": [p.name for p in n.media], "fields": {k: v for k, v in n.fields.items() if v},
                   **({"audio": n.audio} if n.audio else {})} for n in sorted(notes, key=lambda n: n.key)],
    }


def write_manifest(currencies: CurrencySet, out_path: Path, data: dict[str, str] | None = None) -> Path:
    payload = {**({"data": dict(sorted(data.items()))} if data else {}), **manifest_section(currencies)}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return out_path


# ------------------------------------------------------------------------------------------------- the recordings


def fetch(tables: Path | None = None, directory: Path = AUDIO_DIR, apply: bool = False, http=None, progress=print):
    """Each recording the notes play, as ``C000123-cu1.mp3`` / ``-suN.mp3`` in ``directory`` with its attribution row
    (`audio.fetch`: Commons' API one request at a time under the project's User-Agent, robots.txt obeyed for every
    other host; a file fetched already under another basename is copied, not asked for again)."""
    tables = Path(tables) if tables else TABLE.parent
    rows = load_table(tables / TABLE.name)
    wanted = recordings_wanted(rows, audio_currency.load(tables / audio_currency.TABLE.name),
                               load_subunit_audio(tables / SUBUNIT_AUDIO.name), log=progress)
    return audio.fetch(wanted, directory, apply=apply, http=http or (audio.Http() if apply else None),
                       progress=progress, name_of=media.currency_audio_basename)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.currencies",
                                 description="The Currency notes: the currencies' deck alone, or their recordings.")
    ap.add_argument("--out", type=Path, help="the .apkg to write; manifest.json is written beside it")
    ap.add_argument("--tables", type=datasets.resolve, default=TABLE.parent,
                    help="the folder of the tables (default the data repo's assets/notes/)")
    ap.add_argument("--audio-dir", type=datasets.resolve, default=AUDIO_DIR)
    ap.add_argument("--fetch", action="store_true", help="the recordings the notes play -> --audio-dir")
    ap.add_argument("--apply", action="store_true", help="with --fetch: download (else a dry run)")
    args = ap.parse_args(argv)
    if args.fetch:
        tally = fetch(args.tables, args.audio_dir, apply=args.apply)
        print("fetch: " + ", ".join(f"{v} {k}" for k, v in sorted(tally.items()))
              + ("" if args.apply else " (dry run; --apply to fetch)"))
        return 0
    if args.out is None:
        ap.error("--out or --fetch")
    from . import datalock
    from .deck import build_stamp

    try:
        currencies = build(args.tables, args.audio_dir, citations.Resolver.load())
    except (CurrencyTableError, notedata.NoteDataError, keys.KeysError) as exc:
        print(exc, file=sys.stderr)
        return 2
    data_state, media_state = datalock.state(datalock.DATA), datalock.state(datalock.MEDIA)
    stamp, stamped = build_stamp(Path(__file__).resolve().parent.parent, data_state, media_state)
    write_deck(currencies, args.out, timestamp=stamp)
    manifest = write_manifest(currencies, args.out.with_name("manifest.json"),
                              data={"commit": data_state.pinned or "-",
                                    **({"state": data_state.problem} if data_state.problem else {})})
    counts = card_counts(currencies.notes)
    print(f"stamped {stamp} ({stamped})")
    print(f"{len(currencies.notes)} notes, {sum(counts.values())} cards -> {args.out}; {manifest}")
    for name, n in counts.items():
        print(f"  {name}: {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
