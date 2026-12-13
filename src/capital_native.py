"""`capitalOri` - the capital's name in the region's own language - where two sources agree.

Written 2026-09-14. `capitalEng` is filled for 2,921 of 4,084 regions and `capitalOri` for 1,299,
and two sources answer the question independently of each other:

- **Overture Maps**: the region's `capital_division_ids` (OpenStreetMap's `admin_centre`) name a
  division whose `names.primary` is the local name, as OpenStreetMap's `name` tag is;
- **Wikidata**: the region item's `P36` capital, and that item's label in the region's language, or
  its `P1705` native label where it has no such label.

Neither is trusted alone. The gates mirror :mod:`src.native`'s, and each was added for a case the
first dry run proposed:

- **The same place as `capitalEng`.** An Overture capital division counts only if its English name
  is our capital, and a Wikidata `P36` item only if its English label is - never a native name for
  another town.
- **One language, in the country's script.** The row's `language` where recorded, else the country
  item's own `P1705` tags (:func:`native.country_languages`) - which for Tunisia include `en` and
  `ms`, so only labels in the country's script count (its card's native name, as
  :func:`native.country_script` finds it), and a tag named exactly beats its variant (`be` over
  `be-tarask`). Several labels left after that - Ghana's
  Akan and Dagbani, Luxembourg's three, Nigeria's `Àbújá` against `Abuja` - are a naming decision.
- **Overture's name in that script.** OpenStreetMap often writes several scripts in one `name`
  (`Batna ⵜⴱⴰⵜⴻⵏⵜ باتنة`, `Ховд ᠬᠣᠪᠳᠤ`); the single run in the country's script is compared.
- **The same name from both** once a type word is set aside: `شهر تبریز` against `تبریز`,
  `Communauté urbaine de Yaoundé` against `Yaoundé`, `เทศบาลเมืองชลบุรี` against `ชลบุรี`. A type
  word is *learned*, never typed: words (or, in scripts written without spaces, characters) that one
  source puts before or after a name the other gives bare, on at least :data:`LEAST` capitals of the
  country. Names equal when folded but spelled differently (`Buéa`/`Buea`, `جلال اباد`/`جلال آباد`)
  are :data:`SPELLING` - which spelling is right is for a person.
- **No type word in both.** Where both sources carry the same suffix - every Chinese capital ends
  in `市` in both - nothing shows it to be a type word, and the file writes `北京` not `北京市`, so
  those are :data:`TYPE_WORD_BOTH` and left.

**The value written is the agreed name less its type word**, which is the short form the file uses.
Where it is shortened from Wikidata's own value, only in a language whose type words stand beside
the name without changing it (:data:`SHORTENABLE`).
"""

from __future__ import annotations

import collections
import json
import time
import unicodedata
from dataclasses import asdict, dataclass
from pathlib import Path

import requests

from . import native
from .capitals import comparable
from .text import fold_tight
from . import judgements as _judgements

REPORT_FILE = "capital_native.json"

# Rulings (2026-09-14), where evidence could not decide and a person did.
# `市`/`시` ending both sources' names in China and North Korea is the city type word and is dropped:
# the file writes `北京`, not `北京市`. Taiwan keeps its `市`, because its English capitals carry
# `City` too (`Changhua City` / `彰化市`).
# The rows: assets/notes/card_rulings.tsv, rows `capital-affix`.
RULED_AFFIXES = _judgements.loaded()['capital_native.RULED_AFFIXES']
# Montenegro's capitals are written in Latin, as both sources give them, though its region cards
# carry Cyrillic native names.
# The rows: assets/notes/card_rulings.tsv, rows `capital-script`.
RULED_SCRIPTS = _judgements.loaded()['capital_native.RULED_SCRIPTS']
BATCH = 150
LABEL_BATCH = 100   # pairs; the query goes in the URL, and 300 pairs was a 414
PAUSE_SECONDS = 1.0

# A type word must be seen on at least this many capitals of a country before it is set aside.
LEAST = 3

FILL = "fill"
NO_REPORT = "no-capitals-report-row"
SEVERAL_CAPITALS = "several-capitals"
NO_OVERTURE = "overture-has-no-capital"
OVERTURE_OTHER = "overture-capital-is-another-place"
NO_WIKIDATA = "wikidata-has-no-capital"
WIKIDATA_OTHER = "wikidata-capital-is-another-place"
AMBIGUOUS_PLACE = "several-matching-capitals"
NO_LANGUAGE = "language-unknown"
NO_NATIVE = "wikidata-has-no-native-value"
SEVERAL = "several-values"
WRONG_SCRIPT = "script-differs-from-the-country"
MALFORMED = "malformed"
DISAGREE = "sources-disagree"
SPELLING = "spelling-differs"
TYPE_WORD_BOTH = "type-word-in-both-sources"
INFLECTED = "short-form-would-be-inflected"
VERDICTS = (FILL, SPELLING, DISAGREE, TYPE_WORD_BOTH, SEVERAL, WRONG_SCRIPT, INFLECTED, MALFORMED,
            NO_NATIVE, NO_LANGUAGE, AMBIGUOUS_PLACE, OVERTURE_OTHER, WIKIDATA_OTHER, NO_OVERTURE,
            NO_WIKIDATA, SEVERAL_CAPITALS, NO_REPORT)

# Scripts written without spaces between words, where a type word is a run of characters.
UNSPACED = {"CJK", "HANGUL", "THAI", "KHMER", "LAO", "MYANMAR", "TIBETAN", "HIRAGANA", "KATAKANA"}

# Languages where a type word stands beside a name without changing it: native.py's, plus the
# analytic languages of the unspaced scripts and Vietnamese (`Thành phố Lai Châu`).
SHORTENABLE = native.UNINFLECTED | {"th", "km", "lo", "my", "zh", "ko", "ja", "vi"}

WHY = ("the capital's native name, where Overture's capital division (its English name is our "
       "capitalEng) and Wikidata's P36 item (its English label is our capitalEng) give the same name, "
       "in the row's language and the country's script, spelled alike once a type word the country's "
       "capitals show is set aside")


# --- the gates ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class OvertureCapital:
    id: str
    english: str          # what `--capitals` read: names.common['en'], else primary
    primary: str = ""     # names.primary, the local name
    subtype: str = ""


@dataclass(frozen=True)
class WikidataCapital:
    qid: str
    english: str = ""
    # ``(value, lang)`` pairs: the item's labels and its P1705 values, in the languages pulled.
    labels: tuple[tuple[str, str], ...] = ()
    p1705: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Verdict:
    verdict: str
    value: str = ""
    overture: tuple[OvertureCapital, ...] = ()
    wikidata: WikidataCapital | None = None
    wikidata_value: str = ""
    wikidata_kind: str = ""       # "label" or "P1705"
    wikidata_lang: str = ""
    overture_value: str = ""      # the part of names.primary compared: its run in the country's script
    dropped: str = ""             # the type word set aside, and from which source
    detail: str = ""


def same_place(name: str, capital_eng: str) -> bool:
    return bool(comparable(name) & comparable(capital_eng))


def base(tag: str) -> str:
    return str(tag or "").split("-")[0].lower()


def in_languages(tag: str, languages) -> bool:
    return base(tag) in {base(t) for t in languages}


APOSTROPHES = str.maketrans({"’": "'", "ʻ": "'", "ʼ": "'", "‘": "'", "`": "'"})


def spelled(text: str) -> str:
    """A name as spelled: NFC, single-spaced, apostrophes alike. Case and marks still count."""
    return native.plain(text).translate(APOSTROPHES)


def script_run(text: str, script: str) -> str:
    """The one run of words in ``script``, where a name mixes scripts; ``""`` if none or several."""
    words = spelled(text).split()
    scripts = {native.script_of(w) for w in words} - {""}
    if len(scripts) <= 1:
        return spelled(text) if scripts == {script} else ""
    runs, current = [], []
    for word in words:
        found = native.script_of(word)
        if found == script:
            current.append(word)
        elif current:
            runs.append(current)
            current = []
    if current:
        runs.append(current)
    return " ".join(runs[0]) if len(runs) == 1 else ""


def _grapheme_edge(text: str, at: int) -> bool:
    """True where position ``at`` does not split a letter from its combining mark."""
    return 0 < at < len(text) and unicodedata.category(text[at])[0] != "M"


def extra(long: str, short: str) -> tuple[int, str] | None:
    """``(position, affix)`` where ``long`` is ``short`` with an affix added at one end, else None.

    Whole words in a spaced script, stored folded; characters in an unspaced one, stored as written.
    Position 0 is before the name, -1 after it.
    """
    long, short = spelled(long), spelled(short)
    if not short or len(long) <= len(short):
        return None
    lw, sw = long.split(), short.split()
    if len(lw) > len(sw):
        n = len(lw) - len(sw)
        if fold_tight(" ".join(lw[n:])) == fold_tight(short):
            return (0, fold_tight(" ".join(lw[:n])))
        if fold_tight(" ".join(lw[:len(sw)])) == fold_tight(short):
            return (-1, fold_tight(" ".join(lw[len(sw):])))
    if native.script_of(long) in UNSPACED:
        at = len(long) - len(short)
        if long.endswith(short) and _grapheme_edge(long, at):
            return (0, long[:at].strip())
        if long.startswith(short) and _grapheme_edge(long, len(short)):
            return (-1, long[len(short):].strip())
    return None


def strip(value: str, affixes) -> tuple[str, str]:
    """``(core, affix removed)``: the longest learned affix at either end taken off, if any."""
    value = native.plain(value)
    for position, affix in sorted(affixes, key=lambda a: -len(a[1])):
        words = value.split()
        for n in range(1, len(words)):
            head, tail = (words[:n], words[n:]) if position == 0 else (words[-n:], words[:-n])
            if fold_tight(" ".join(head)) == affix:
                return " ".join(tail), " ".join(head)
        if native.script_of(value) not in UNSPACED:
            # `شهر` is a word to set aside in `شهر تبریز`, and the start of the name in `شهرکرد`.
            continue
        if position == 0 and value.startswith(affix) and _grapheme_edge(value, len(affix)):
            return value[len(affix):].strip(), affix
        if position == -1 and value.endswith(affix) and _grapheme_edge(value, len(value) - len(affix)):
            return value[:-len(affix)].strip(), affix
    return value, ""


def learn_affixes(pairs_by_country: dict[str, list[tuple[str, str]]], least: int = LEAST) -> dict[str, set]:
    """``country -> {(position, affix)}`` seen on at least ``least`` capitals: one source giving the
    name with it and the other without. Derived rather than typed, as :func:`native.affixes` is,
    and the count is what keeps a one-off (`Nueva San Salvador` against `San Salvador`) out."""
    out = {}
    for country, pairs in pairs_by_country.items():
        counts = collections.Counter()
        for a, b in pairs:
            found = extra(a, b) or extra(b, a)
            if found and found[1]:
                counts[found] += 1
        kept = {k for k, n in counts.items() if n >= least}
        if kept:
            out[country] = kept
    return out


def shared_affixes(values_by_country: dict[str, list[str]], least: int = LEAST, share: float = 0.5,
                   longest: int = 6) -> dict[str, set]:
    """``country -> {(position, characters)}``: an ending most of a country's unspaced names share.

    Not evidence of a type word - nothing shows `市` is not part of the name when both sources carry
    it - so this only *withholds* (:data:`TYPE_WORD_BOTH`), and a wrong guess costs a fill, not a
    wrong cell."""
    out = {}
    for country, values in values_by_country.items():
        names = [spelled(v) for v in values if native.script_of(v) in UNSPACED]
        found = set()
        for position in (0, -1):
            for k in range(longest, 0, -1):
                cut = [(v[:k] if position == 0 else v[-k:]) for v in names if len(v) > k
                       and _grapheme_edge(v, k if position == 0 else len(v) - k)]
                if not cut:
                    continue
                text, count = collections.Counter(cut).most_common(1)[0]
                # Letters only: Dzongkha's names end in the tsheg `་`, which is punctuation.
                if count >= least and count >= share * len(names) and any(ch.isalpha() for ch in text):
                    found.add((position, text))
                    break
        if found:
            out[country] = found
    return out


def choose_labels(pairs, languages, want_script: str) -> dict[str, str]:
    """``value -> language tag``: the values in the region's languages and script, a tag named exactly
    preferred over its variants."""
    found = [(native.plain(v), l) for v, l in pairs
             if in_languages(l, languages) and spelled(v) and native.script_of(v) == want_script]
    exact = [(v, l) for v, l in found if l.lower() in {t.lower() for t in languages}]
    chosen: dict[str, tuple[str, str]] = {}   # one per spelling: `N’Gourma` and `N'Gourma` are one value
    for v, l in sorted(exact or found, key=lambda x: (len(x[1]), x[1], x[0])):
        chosen.setdefault(spelled(v), (v, l))
    return dict(chosen.values())


def decide(capital_eng: str, overture_caps, wikidata_caps, languages, want_script: str,
           affixes=frozenset(), shared=frozenset(), english_words=frozenset()) -> Verdict:
    """One region's verdict. ``overture_caps`` are :class:`OvertureCapital`, ``wikidata_caps``
    :class:`WikidataCapital`; ``languages`` the tags a native name may carry and ``want_script`` the
    script it must be in (:func:`native.script_of`); ``affixes`` the country's learned type words
    (:func:`learn_affixes`) and ``shared`` its suspected ones (:func:`shared_affixes`);
    ``english_words`` the English type words (`types.tsv`, plus `city` and `town`)."""
    if len(comparable(capital_eng)) != 1:
        return Verdict(SEVERAL_CAPITALS)
    if not overture_caps:
        return Verdict(NO_OVERTURE)
    ovt = tuple(c for c in overture_caps if same_place(c.english, capital_eng))
    if not ovt:
        return Verdict(OVERTURE_OTHER, detail=" | ".join(c.english for c in overture_caps))
    if not wikidata_caps:
        return Verdict(NO_WIKIDATA, overture=ovt)
    wds = tuple({c.qid: c for c in wikidata_caps if same_place(c.english, capital_eng)}.values())
    if not wds:
        return Verdict(WIKIDATA_OTHER, overture=ovt,
                       detail=" | ".join(c.english or c.qid for c in wikidata_caps))
    primaries = {spelled(c.primary) for c in ovt if spelled(c.primary)}
    if len(wds) > 1 or len(primaries) > 1:
        return Verdict(AMBIGUOUS_PLACE, overture=ovt,
                       detail=" | ".join(c.qid for c in wds) + " / " + " | ".join(sorted(primaries)))
    wd = wds[0]
    if not languages:
        return Verdict(NO_LANGUAGE, overture=ovt, wikidata=wd)
    if not want_script:
        return Verdict(WRONG_SCRIPT, overture=ovt, wikidata=wd, detail="the country's script is unknown")
    kind, labels = "label", choose_labels(wd.labels, languages, want_script)
    if not labels:
        kind, labels = "P1705", choose_labels(wd.p1705, languages, want_script)
    if not labels:
        any_value = [v for v, l in wd.labels + wd.p1705 if in_languages(l, languages)]
        if any_value:
            return Verdict(WRONG_SCRIPT, overture=ovt, wikidata=wd,
                           detail=f"want {want_script}: " + " | ".join(sorted(set(any_value))))
        return Verdict(NO_NATIVE, overture=ovt, wikidata=wd)
    if len(labels) > 1:
        return Verdict(SEVERAL, overture=ovt, wikidata=wd,
                       detail=" | ".join(f"{v} ({l})" for v, l in sorted(labels.items())))
    (value, lang), = labels.items()
    primary = next(iter(primaries), "")
    run = script_run(primary, want_script)
    common = dict(overture=ovt, wikidata=wd, wikidata_value=value, wikidata_kind=kind,
                  wikidata_lang=lang, overture_value=run)
    if not run:
        return Verdict(WRONG_SCRIPT, detail=f"Overture {primary!r} has no single run in {want_script}", **common)
    if native.malformed(value) or native.malformed(run):
        return Verdict(MALFORMED, **common)
    wd_core, wd_cut = strip(value, affixes)
    ovt_core, ovt_cut = strip(run, affixes)
    dropped = " and ".join(f"{who}'s `{cut}`" for who, cut in (("Wikidata", wd_cut), ("Overture", ovt_cut)) if cut)
    common["dropped"] = dropped
    if not fold_tight(wd_core) or fold_tight(wd_core) != fold_tight(ovt_core):
        return Verdict(DISAGREE, detail=f"Overture {run!r}", **common)
    if spelled(wd_core) != spelled(ovt_core):
        return Verdict(SPELLING, detail=f"Wikidata {wd_core!r} / Overture {ovt_core!r}", **common)
    if wd_cut and base(lang) not in SHORTENABLE:
        return Verdict(INFLECTED, **common)
    # Taiwan's `Changhua City` is `彰化市`: where our English name carries its type word, the native
    # one carrying it too is the same form, not a type word to withhold.
    english_last = fold_tight((capital_eng.split() or [""])[-1])
    if (native.script_of(wd_core) in UNSPACED and strip(wd_core, shared)[1]
            and english_last not in english_words):
        return Verdict(TYPE_WORD_BOTH, detail=f"{strip(wd_core, shared)[1]!r} shared by the country's names", **common)
    return Verdict(FILL, value=wd_core, **common)


def cite(v: Verdict, release: str) -> str:
    """The evidence for one filled cell: both raw values, the Wikidata item and the Overture division."""
    from .evidence import ITEM_URL, quoted

    ovt = v.overture[0]
    parts = [f"Overture {release} capital division {ovt.id} ({ovt.subtype or 'division'}) "
             f"names.primary {quoted(ovt.primary)}, English {quoted(ovt.english)}"]
    if v.overture_value != spelled(ovt.primary):
        parts.append(f"its run in the country's script {quoted(v.overture_value)}")
    parts.append(f"Wikidata P36 {ITEM_URL}{v.wikidata.qid} {quoted(v.wikidata.english)}, "
                 f"{v.wikidata_kind} {quoted(v.wikidata_value)} ({v.wikidata_lang})")
    if v.dropped:
        parts.append(f"type word set aside: {v.dropped}")
    return "; ".join(parts)


# --- reading the sources -----------------------------------------------------------------------


def overture_capitals(entry: dict) -> tuple[OvertureCapital, ...]:
    """The capital divisions `reports/capitals.json` records for a region, with the English name it read."""
    points = entry.get("overture_points") or ()
    if points:
        return tuple(dict.fromkeys(OvertureCapital(str(p[0]), str(p[1])) for p in points))
    ids, names = entry.get("overture_capital_ids") or (), entry.get("overture") or ()
    if len(ids) == len(names):
        return tuple(OvertureCapital(i, n) for i, n in zip(ids, names))
    return ()


def read_primaries(ids, dest=None, release=None) -> dict[str, tuple[str, str]]:
    """``division id -> (names.primary, subtype)`` from the local mirror."""
    import duckdb

    from . import overture

    ids = sorted(set(ids))
    if not ids:
        return {}
    glob = overture.parquet_glob("division", dest or overture.DEST, release or overture.RELEASE)
    con = duckdb.connect()
    con.execute("SET enable_geoparquet_conversion = false")
    con.execute("CREATE TEMP TABLE wanted (id VARCHAR)")
    con.executemany("INSERT INTO wanted VALUES (?)", [(i,) for i in ids])
    rows = con.execute(f"""SELECT d.id, d.names."primary", d.subtype FROM read_parquet('{glob}') d
                           JOIN wanted USING (id)""").fetchall()
    con.close()
    return {i: (p or "", s or "") for i, p, s in rows}


CAPITALS_QUERY = """
SELECT ?region (STRAFTER(STR(?cap), "entity/") AS ?qid) ?english ?value (LANG(?value) AS ?lang)
WHERE {
  VALUES ?region { %s }
  ?region wdt:P36 ?cap .
  OPTIONAL { ?cap rdfs:label ?english . FILTER(LANG(?english) = "en") }
  OPTIONAL { ?cap wdt:P1705 ?value }
}
"""

LABELS_QUERY = """
SELECT (STRAFTER(STR(?cap), "entity/") AS ?qid) ?value (LANG(?value) AS ?lang)
WHERE {
  VALUES (?cap ?want) { %s }
  ?cap rdfs:label ?value . FILTER(LANG(?value) = ?want || STRSTARTS(LANG(?value), CONCAT(?want, "-")))
}
"""

COUNTRY_QUERY = """
SELECT (STRAFTER(STR(?item), "entity/") AS ?qid) ?value (LANG(?value) AS ?lang)
WHERE { VALUES ?item { %s } ?item wdt:P1705 ?value . }
"""


def _rows(http, body):
    from .commons import _get
    from .wikidata import ENDPOINT

    response = _get(http, ENDPOINT, params={"query": body, "format": "json"},
                    accept="application/sparql-results+json")
    return [{k: v["value"] for k, v in row.items()} for row in response.json()["results"]["bindings"]]


def pull_capitals(region_items, session=None) -> dict[str, list[dict]]:
    """``region qid -> [{qid, english, p1705: [(value, lang)]}]`` for each P36 capital."""
    http = session or requests.Session()
    found: dict[str, dict[str, dict]] = collections.defaultdict(dict)
    items = sorted(set(region_items))
    for start in range(0, len(items), BATCH):
        body = CAPITALS_QUERY % " ".join(f"wd:{q}" for q in items[start:start + BATCH])
        for row in _rows(http, body):
            region = row["region"].rsplit("/", 1)[-1]
            cap = found[region].setdefault(row["qid"], {"qid": row["qid"], "english": "", "p1705": []})
            cap["english"] = cap["english"] or row.get("english", "")
            if row.get("value") and (row["value"], row.get("lang", "")) not in cap["p1705"]:
                cap["p1705"].append((row["value"], row.get("lang", "")))
        time.sleep(PAUSE_SECONDS)
    return {r: sorted(caps.values(), key=lambda c: c["qid"]) for r, caps in found.items()}


def pull_labels(wanted: set[tuple[str, str]], session=None) -> dict[str, list[tuple[str, str]]]:
    """``capital qid -> [(label, lang)]`` for each ``(qid, language tag)`` asked for."""
    http = session or requests.Session()
    out: dict[str, list] = collections.defaultdict(list)
    pairs = sorted(wanted)
    for start in range(0, len(pairs), LABEL_BATCH):
        body = LABELS_QUERY % " ".join(f'(wd:{q} "{l}")' for q, l in pairs[start:start + LABEL_BATCH])
        for row in _rows(http, body):
            if (row["value"], row["lang"]) not in out[row["qid"]]:
                out[row["qid"]].append((row["value"], row["lang"]))
        time.sleep(PAUSE_SECONDS)
    return dict(out)


def pull_country_tags(country_items, session=None) -> dict[str, list[dict]]:
    """``country qid -> [{value, lang}]``, the country item's own P1705 - :func:`native.country_languages`."""
    http = session or requests.Session()
    out: dict[str, list] = collections.defaultdict(list)
    items = sorted(set(country_items))
    for start in range(0, len(items), BATCH):
        for row in _rows(http, COUNTRY_QUERY % " ".join(f"wd:{q}" for q in items[start:start + BATCH])):
            out[row["qid"]].append({"value": row["value"], "lang": row.get("lang", "")})
        time.sleep(PAUSE_SECONDS)
    return dict(out)


def language_tags(language: str) -> set[str] | None:
    """The tags of a `language` cell (`Irish / English` -> {ga, en}); None where a part is unknown."""
    import pycountry

    tags = set()
    for part in str(language or "").split("/"):
        name = part.strip()
        if not name:
            continue
        try:
            found = pycountry.languages.lookup(name)
        except LookupError:
            return None
        tags.add(getattr(found, "alpha_2", None) or found.alpha_3)
    return tags


def write_report(decided: list[dict], directory: Path, extra_payload: dict | None = None) -> Path:
    path = Path(directory) / REPORT_FILE
    counts = collections.Counter(d["verdict"] for d in decided)
    payload = {"summary": {v: counts.get(v, 0) for v in VERDICTS}, **(extra_payload or {}),
               "rows": decided}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def as_row(code: str, capital_eng: str, v: Verdict) -> dict:
    return {"code": code, "capitalEng": capital_eng, "verdict": v.verdict, "value": v.value,
            "wikidata_value": v.wikidata_value, "wikidata_kind": v.wikidata_kind,
            "wikidata_lang": v.wikidata_lang, "wikidata_item": v.wikidata.qid if v.wikidata else "",
            "overture": [asdict(c) for c in v.overture], "overture_value": v.overture_value,
            "dropped": v.dropped, "detail": v.detail}


# --- the whole run -----------------------------------------------------------------------------


def plan(candidates: dict[str, tuple[str, str]], entries: dict[str, dict], records: dict,
         native_names: dict[str, str], languages_cells: dict[str, str], country_of,
         session=None, english_words=frozenset()) -> tuple[list[dict], dict[str, Verdict], dict]:
    """Every candidate's verdict.

    ``candidates`` is ``code -> (capitalEng, language cell)`` for rows with a capital and no
    `capitalOri`; ``entries`` the rows of `reports/capitals.json`; ``records`` the Wikidata
    records by code; ``native_names`` each code's emitted `placeOri` (`reports/crosscheck.json`);
    ``languages_cells`` every row's `language`, for a country card's.

    **The script is the country's** - its own card's native name, else most of its regions' - and
    the region's own only where the country's is unknown. Per region was tried first and wrote
    Mauritania's capitals half in Latin and half in Arabic, because its regions' native names are.
    """
    session = session or requests.Session()
    overture_by_code = {c: overture_capitals(entries[c]) for c in candidates if c in entries}
    primaries = read_primaries({o.id for caps in overture_by_code.values() for o in caps})
    overture_by_code = {c: tuple(OvertureCapital(o.id, o.english, *primaries.get(o.id, ("", "")))
                                 for o in caps) for c, caps in overture_by_code.items()}

    region_items = {c: records[c].item for c in candidates if c in records and records[c].item}
    capitals_by_item = pull_capitals({q for qs in region_items.values() for q in qs}, session)
    countries = sorted({country_of(c) for c in candidates})
    country_items = {c: records[c].item[0] for c in countries if c in records and records[c].item}
    country_tags = pull_country_tags(country_items.values(), session)

    languages: dict[str, set[str]] = {}
    language_source: dict[str, str] = {}
    for code, (_, cell) in candidates.items():
        country = country_of(code)
        if cell.strip():
            tags = language_tags(cell)
            languages[code], language_source[code] = (tags or set()), f"row language {cell!r}"
            continue
        own = native.country_languages(country_tags.get(country_items.get(country, ""), []), [])
        if own:
            languages[code], language_source[code] = own, "the country item's P1705 language"
            continue
        tags = language_tags(languages_cells.get(country, ""))
        languages[code] = tags or set()
        language_source[code] = f"the country card's language {languages_cells.get(country, '')!r}" if tags else ""

    wanted = set()
    wikidata_by_code: dict[str, list[dict]] = {}
    for code, items in region_items.items():
        caps = [cap for q in items for cap in capitals_by_item.get(q, [])]
        wikidata_by_code[code] = caps
        for cap in caps:
            if same_place(cap["english"], candidates[code][0]):
                wanted |= {(cap["qid"], t) for t in languages.get(code, ())}
    labels = pull_labels(wanted, session)

    by_country_values: dict[str, list[str]] = collections.defaultdict(list)
    for code, value in native_names.items():
        if value.strip():
            by_country_values[country_of(code)].append(value)

    def script(code):
        country = country_of(code)
        if country in RULED_SCRIPTS:
            return RULED_SCRIPTS[country], "a ruling (capital_native.RULED_SCRIPTS)"
        found = native.country_script(native_names.get(country, ""), by_country_values[country])
        if found:
            return found, "the country's"
        return native.script_of(native_names.get(code, "")), "the region's placeOri"

    def wikidata_caps(code):
        return tuple(WikidataCapital(c["qid"], c["english"],
                                     tuple(tuple(x) for x in labels.get(c["qid"], [])),
                                     tuple(tuple(x) for x in c["p1705"]))
                     for c in wikidata_by_code.get(code, []))

    # A first pass without type words: the pairs that differ teach each country's (learn_affixes),
    # and the names that agree show what most of them share (shared_affixes).
    first = {}
    for code, (eng, _) in sorted(candidates.items()):
        if code in entries:
            first[code] = decide(eng, overture_by_code.get(code, ()), wikidata_caps(code),
                                 languages.get(code, set()), script(code)[0])
    pairs: dict[str, list[tuple[str, str]]] = collections.defaultdict(list)
    for code, v in first.items():
        if v.verdict == DISAGREE:
            pairs[country_of(code)].append((v.overture_value, v.wikidata_value))
    affixes = learn_affixes(pairs)
    for country, ruled in RULED_AFFIXES.items():
        affixes[country] = affixes.get(country, set()) | ruled
    agreed: dict[str, list[str]] = collections.defaultdict(list)
    for code, v in first.items():
        if v.verdict in (FILL, SPELLING, INFLECTED, DISAGREE) and v.wikidata_value:
            core, _ = strip(v.wikidata_value, affixes.get(country_of(code), ()))
            agreed[country_of(code)].append(core)
    shared = shared_affixes(agreed)

    decided, verdicts = [], {}
    for code, (eng, _) in sorted(candidates.items()):
        row_extra = {}
        if code not in entries:
            v = Verdict(NO_REPORT)
        else:
            want, want_from = script(code)
            country = country_of(code)
            v = decide(eng, overture_by_code.get(code, ()), wikidata_caps(code), languages.get(code, set()),
                       want, affixes.get(country, set()), shared.get(country, set()), english_words)
            row_extra = dict(script=want, script_from=want_from, languages=sorted(languages.get(code, ())),
                             language_from=language_source.get(code, ""))
        verdicts[code] = v
        decided.append({**as_row(code, eng, v), **row_extra})
    describe = lambda found: {c: sorted(f"{'before' if p == 0 else 'after'}: {w}" for p, w in ws)  # noqa: E731
                              for c, ws in sorted(found.items())}
    return decided, verdicts, {"type_words_learned": describe(affixes), "endings_shared": describe(shared)}
