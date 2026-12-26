"""Everything Wikidata holds on how a region's name and its capital's name are said, stored for reading.

The note fields ``placeIPA`` and ``capitalIPA`` transcribe the card's **native** names. About a third
are filled, all imported from geosiwk with no source; the rest are to be filled - and the imported
ones checked - by a reading of every row that cites what it read. This module downloads the
evidence for that reading **once**, tidily, and writes nothing into ``assets/``: a value chosen from
it is written into ``regions.tsv`` by whoever reads it, with the statement it came from in ``#why``.

    uv run python -m src.pronunciation --pull      # mirror into data/wikidata/pronunciation/
    uv run python -m src.pronunciation --add CODE [CODE ...]   # pull only these codes, merged into the mirror
    uv run python -m src.pronunciation --status    # what the mirror holds, against regions.tsv
    uv run python -m src.pronunciation --pull --planned [TABLE] [--only ISO3 ...]   # planned units, a store apart
    uv run python -m src.pronunciation --adopt CODE [CODE ...]   # a new card takes its planned unit's records

Which items
-----------

The live regions are derived as the deck derives them: every level-0 code, and every level-1 code of
each country's configured subdivision source (``no_subdivisions`` skipped) - 4,040 on 2026-09-15.
Each region's item is the one ``reports/wikidata.json`` joined **on a code** (``records[].item``);
where that record holds several items the code is ambiguous, every item is kept, and the index says
so. A code with no record has no item and is listed with nothing - a gap, not a failure.

The **capital items** are every ``P36`` value of every region item, whatever its rank and dates,
because capitals move and the old one is still what a stale source calls the capital. Each link keeps
the statement's rank and its ``P580``/``P582`` qualifiers. A capital is **current** when it is not
deprecated and has no end date - and where one of those is ranked preferred, only the preferred ones
are. ``index.tsv`` counts the current capitals and lists the others marked.

What is collected, per item
---------------------------

========  ==============================================================================
P898      IPA transcription: every statement, rank, all its qualifiers - P407 language of the
          name (resolved to an ISO 639 code: P218, else P305, P220, P219, P424), P5237
          pronunciation variety, P1810/P1932 the name form transcribed - and its references
P443      pronunciation audio: the Commons filename, its P407 language and every qualifier
P1705     native label, with its language tag
P1448     official name, with its language tag
P37       official language(s), resolved like P407 - they decide which labels are kept
labels    English, ``mul``, and every label in one of the item's native languages: its P1705
          tags, its P37 languages, its IPA's languages, the languages the ``language`` column of
          ``regions.tsv`` names for its codes, and for a capital its regions' (not P1448's tags -
          France's official name is recorded in Swedish - nor the lexemes', which carry lemmas)
lexemes   every lexeme with a sense whose ``P5137`` (item for this sense) is the item, and every
          lexeme the item names in ``P6254`` (subject lexeme); each with its lemmas, language
          and **only the forms carrying P898 or P443**, those statements as above
========  ==============================================================================

``P5972`` (translation) links sense to sense, never to an item, so it reaches no place and is not
followed. Place names are thinly covered in lexemes; the counts are reported, not forced.

Storage
-------

Under ``data/wikidata/pronunciation/`` (gitignored with the rest of ``data/``):

``items.jsonl``
    One object per item, ordered by Q number: ``item``, ``role`` (a list: ``region``, ``capital`` or
    both), ``codes`` (each region code served, in which role, and for a capital through which region
    item, with rank, start, end, and whether the region's item is ambiguous), ``labels``,
    ``native_names``, ``official_languages``, ``ipa``, ``audio``, ``lexemes``, ``fetched``, and
    ``redirect`` / ``missing`` when Wikidata says so. Every statement carries its id
    (``Q90$...``-shaped, as the query service gives it), which is what a ``#why`` cites.
``items_replaced.jsonl``
    Every item record a later ``--pull`` or ``--add`` replaced by one saying something else, or dropped:
    appended as it stood, under its own ``fetched``, and never rewritten. A ``#why`` cites an item and a
    property as read on a day, so the record that was read stays on disk after the item is pulled again.
``index.tsv``
    One row per region code - the table a reader starts from. ``capital_items`` lists every
    P36 value, the non-current ones marked; the capital counts are over the current ones.
    ``*_lexeme_ipa_count`` counts IPA on lexeme forms; ``languages`` the IPA languages of the region
    and its current capitals (items and lexemes), most frequent first; ``flags`` names the gaps.
``queries/``
    The exact text of every request: ``<stage>-<nnn>.rq`` for SPARQL, ``labels-<nnn>.url`` for the
    ``wbgetentities`` calls.
``raw/``
    Every response, gzipped with its request text and fetch time. This is the resume: a rerun of
    ``--pull`` reuses a response whose request text is unchanged, so a pull that died on the query
    service's overload picks up at the batch that failed. ``--refresh`` ignores it. Files a pull no
    longer uses are removed at its end, from both folders.

Politeness: one request at a time, a pause between them, SPARQL in batches of 150 and
``wbgetentities`` in 50, backing off on 429/502/503/504 through :func:`src.commons._get`, with the
project's user-agent string and nothing about the person running it.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import re
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlencode
from . import datasets, inputs

DEST = datasets.path("wikidata/pronunciation")
ITEMS_FILE = "items.jsonl"
REPLACED_FILE = "items_replaced.jsonl"
JOIN_KEYS = ("fetched", "codes", "role")     # when it was fetched and which cards it serves: not what Wikidata says
INDEX_FILE = "index.tsv"
QUERIES_DIR = "queries"
RAW_DIR = "raw"
ADDED_DIR = "added"      # the requests and result of the last `--add`, beside the store it was merged into
# The planned second-level units' store (`src/planned.py`): the same files, keyed by each unit's key, apart from
# the cards' store so that nothing reading the cards' meets a unit that is no card.
PLANNED_DEST = datasets.path("wikidata/pronunciation_planned")
PULLS_DIR = "pulls"      # in the planned store: one nation's requests and result, by its ISO3
WIKIDATA_REPORT = Path("reports/wikidata.json")
NOTES_FILE = datasets.resolve("assets/notes/regions.tsv")
API = "https://www.wikidata.org/w/api.php"

BATCH = 150            # values per SPARQL query
LABEL_BATCH = 50       # the API's own ceiling for ids per wbgetentities request
PAUSE_SECONDS = 1.0

REGION, CAPITAL = "region", "capital"
PREFERRED, NORMAL, DEPRECATED = "preferred", "normal", "deprecated"

IPA, AUDIO, NATIVE_LABEL, OFFICIAL_NAME, OFFICIAL_LANGUAGE = "P898", "P443", "P1705", "P1448", "P37"
LANGUAGE_OF_NAME, VARIETY, SUBJECT_NAMED_AS, OBJECT_NAMED_AS = "P407", "P5237", "P1810", "P1932"
START, END = "P580", "P582"
# The order a language's code is taken in: ISO 639-1, the IETF tag, ISO 639-3, ISO 639-2, Wikimedia's.
LANGUAGE_CODE_PROPS = ("P218", "P305", "P220", "P219", "P424")

ENTITY = "http://www.wikidata.org/entity/"
STATEMENT = "http://www.wikidata.org/entity/statement/"
QUALIFIER = "http://www.wikidata.org/prop/qualifier/P"
REFERENCE = "http://www.wikidata.org/prop/reference/P"
FILE_PATH = "http://commons.wikimedia.org/wiki/Special:FilePath/"

INDEX_COLUMNS = ("code", "region_item", "capital_items", "region_ipa_count", "capital_ipa_count",
                 "region_audio_count", "capital_audio_count", "region_lexeme_ipa_count",
                 "capital_lexeme_ipa_count", "languages", "flags")

# Language names in regions.tsv's `language` column that name no single ISO 639 language, and the codes
# an IPA statement or label for that name may carry. Used to keep labels and for --status's measurement.
LANGUAGE_ALIASES = {
    "serbo-croatian": {"sh", "hbs", "sr", "srp", "hr", "hrv", "bs", "bos"},
    "chinese": {"zh", "zho", "cmn"},
    "putonghua": {"zh", "zho", "cmn"},
    "mandarin": {"zh", "zho", "cmn"},
    "north korean standard language": {"ko", "kor"},
    "norwegian": {"no", "nor", "nb", "nob", "nn", "nno"},
    "belarussian": {"be", "bel"},
    "malay": {"ms", "msa", "zsm"},
    "dari": {"prs", "fa", "fas"},
    "gheg": {"aln", "sq", "sqi"},
    "tosk": {"als", "sq", "sqi"},
    "tamazight": {"ber", "tzm", "zgh", "kab", "shi"},
    "valencian": {"ca", "cat"},
    "kirundi": {"rn", "run"},
    "greenlandic": {"kl", "kal"},
    "guernesiais": {"nrf"},
    # The English Wikipedia article titles that replaced a name in regions.tsv (ruled 2026-11-22 by Jens Nordmark
    # (@nordmarj)), given the codes pycountry gave the old name; folded, so `northern sami` is `Northern Sámi`.
    "northern sami": {"se", "sme"}, "lule sami": {"smj"}, "southern sami": {"sma"}, "chewa": {"ny", "nya"},
    "northern sotho": {"nso"}, "inupiaq": {"ik", "ipk"}, "kalmyk oirat": {"xal"}, "sikkimese bhutia": {"sip"},
    "brahvi": {"brh"}, "nishi": {"njz"}, "kiribati": {"gil"}, "tetun": {"tet"}, "lanna": {"nod"},
}


# --- the queries ------------------------------------------------------------------------------------

CAPITALS_QUERY = """SELECT ?item ?st ?cap ?rank ?start ?end WHERE {
  VALUES ?item { %(values)s }
  ?item p:P36 ?st .
  ?st ps:P36 ?cap ; wikibase:rank ?rank .
  OPTIONAL { ?st pq:P580 ?start }
  OPTIONAL { ?st pq:P582 ?end }
}
"""

# One query per property. Two shapes that asked for all five at once were measured and refused: a join
# on ``?prop wikibase:claim ?claim`` over a VALUES list of properties did not answer eight items in five
# minutes, and a UNION of the five branches timed out (504) on 29 - the planner does not carry the
# VALUES list into the branches. One property answers eight items in about two seconds.
STATEMENT_PROPS = (IPA, AUDIO, NATIVE_LABEL, OFFICIAL_NAME, OFFICIAL_LANGUAGE)
STATEMENTS_QUERY = """SELECT ?item ?st ?value ?rank ?pq ?qvalue WHERE {
  VALUES ?item { %%(values)s }
  ?item p:%(prop)s ?st .
  ?st ps:%(prop)s ?value ; wikibase:rank ?rank .
  OPTIONAL { ?st ?pq ?qvalue . FILTER(STRSTARTS(STR(?pq), "http://www.wikidata.org/prop/qualifier/P")) }
}
"""


def statements_query(prop: str) -> str:
    return STATEMENTS_QUERY % {"prop": prop}

REFERENCES_QUERY = """SELECT ?item ?st ?ref ?rp ?rvalue WHERE {
  VALUES ?item { %(values)s }
  ?item p:P898 ?st .
  ?st prov:wasDerivedFrom ?ref .
  ?ref ?rp ?rvalue .
  FILTER(STRSTARTS(STR(?rp), "http://www.wikidata.org/prop/reference/P"))
}
"""

SENSES_QUERY = """SELECT ?item ?sense ?lexeme ?lemma ?lang WHERE {
  VALUES ?item { %(values)s }
  ?sense wdt:P5137 ?item .
  ?lexeme ontolex:sense ?sense ; wikibase:lemma ?lemma ; dct:language ?lang .
}
"""

SUBJECT_LEXEMES_QUERY = """SELECT ?item ?lexeme ?lemma ?lang WHERE {
  VALUES ?item { %(values)s }
  ?item wdt:P6254 ?lexeme .
  ?lexeme wikibase:lemma ?lemma ; dct:language ?lang .
}
"""

# Per property for the same reason as the statements: a UNION of the two timed out on 150 lexemes.
FORMS_QUERY = """SELECT ?lexeme ?form ?rep ?st ?value ?rank ?pq ?qvalue WHERE {
  VALUES ?lexeme { %%(values)s }
  ?lexeme ontolex:lexicalForm ?form .
  ?form p:%(prop)s ?st .
  ?st ps:%(prop)s ?value ; wikibase:rank ?rank .
  ?form ontolex:representation ?rep .
  OPTIONAL { ?st ?pq ?qvalue . FILTER(STRSTARTS(STR(?pq), "http://www.wikidata.org/prop/qualifier/P")) }
}
"""


def forms_query(prop: str) -> str:
    return FORMS_QUERY % {"prop": prop}

TERMS_QUERY = """SELECT ?e ?label ?P218 ?P305 ?P220 ?P219 ?P424 WHERE {
  VALUES ?e { %(values)s }
  OPTIONAL { ?e rdfs:label ?label . FILTER(LANG(?label) = "en") }
  OPTIONAL { ?e wdt:P218 ?P218 }
  OPTIONAL { ?e wdt:P305 ?P305 }
  OPTIONAL { ?e wdt:P220 ?P220 }
  OPTIONAL { ?e wdt:P219 ?P219 }
  OPTIONAL { ?e wdt:P424 ?P424 }
}
"""


# --- pure helpers -----------------------------------------------------------------------------------

def entity_id(iri: str) -> str:
    """``http://www.wikidata.org/entity/Q90`` -> ``Q90``; a lexeme's form ``L7-F4`` likewise."""
    return iri[len(ENTITY):] if iri.startswith(ENTITY) else iri


def statement_id(iri: str) -> str:
    """The query service's statement node, as the id the API and a ``#why`` use: ``Q90$...``."""
    tail = iri[len(STATEMENT):] if iri.startswith(STATEMENT) else iri
    return re.sub(r"^(L\d+-[FS]\d+|[QLPM]\d+)-", r"\1$", tail, count=1)


def rank(iri: str) -> str:
    """``http://wikiba.se/ontology#PreferredRank`` -> ``preferred``."""
    name = iri.rsplit("#", 1)[-1].removesuffix("Rank").lower()
    return name if name in (PREFERRED, NORMAL, DEPRECATED) else NORMAL


def commons_file(iri: str) -> str:
    """A Commons media IRI -> the bare filename, spaces restored."""
    return unquote(iri.rsplit("/", 1)[-1]).replace("_", " ").strip()


def value_of(binding: dict | None) -> str:
    """One SPARQL binding as the plain string stored: an item id, a filename, or the literal."""
    if not binding:
        return ""
    value = binding.get("value", "")
    if binding.get("type") == "uri":
        if value.startswith(ENTITY):
            return entity_id(value)
        if value.startswith(FILE_PATH):
            return commons_file(value)
    return value


def lang_of(binding: dict | None) -> str:
    return (binding or {}).get("xml:lang", "")


def qid_number(item: str) -> int:
    digits = re.sub(r"\D", "", item.split("-")[0])
    return int(digits) if digits else 0


def by_number(ids) -> list[str]:
    return sorted(set(ids), key=lambda q: (q[:1], qid_number(q), q))


def batches(ids: list[str], size: int = BATCH) -> list[list[str]]:
    return [ids[start:start + size] for start in range(0, len(ids), size)]


def render(template: str, ids: list[str]) -> str:
    return template % {"values": " ".join(f"wd:{i}" for i in ids)}


def region_items(records: list[dict], codes: list[str]) -> dict[str, tuple[str, ...]]:
    """``code -> the items reports/wikidata.json joined it to``; a code without a record is absent."""
    by_code = {r["code"]: tuple(r.get("item") or ()) for r in records}
    return {code: by_code[code] for code in codes if by_code.get(code)}


def recorded(codes: list[str], report: Path = WIKIDATA_REPORT, dest: Path | None = None, named: bool = False
             ) -> dict[str, tuple[str, ...]]:
    """:func:`region_items` for a run that writes the store from the report (`wikidata.require_records`): a missing
    report is refused, and one without a record for a code the run names (``named``), or, on a run over every card,
    for a code the store in ``dest`` holds an item for."""
    from . import wikidata

    if named:
        stored = set(codes)
    elif dest is not None and (Path(dest) / INDEX_FILE).exists():
        stored = {row["code"] for row in load_index(dest) if row.get("region_item")}
    else:
        stored = set()
    return region_items(wikidata.require_records(report, [c for c in codes if c in stored]), codes)


def group_capitals(rows: list[dict]) -> dict[str, list[dict]]:
    """``region item -> its P36 statements``. A ``somevalue`` capital (a blank node) is not an item and is dropped."""
    out: dict[str, list[dict]] = {}
    seen = set()
    for row in rows:
        cap = row.get("cap", {})
        if cap.get("type") != "uri" or not cap.get("value", "").startswith(ENTITY):
            continue
        key = (row["st"]["value"], row.get("start", {}).get("value"), row.get("end", {}).get("value"))
        if key in seen:
            continue
        seen.add(key)
        out.setdefault(entity_id(row["item"]["value"]), []).append({
            "capital": entity_id(cap["value"]),
            "rank": rank(row["rank"]["value"]),
            "start": value_of(row.get("start")),
            "end": value_of(row.get("end")),
            "statement": statement_id(row["st"]["value"]),
        })
    for links in out.values():
        links.sort(key=lambda link: (link["statement"], link["start"], link["end"]))
    return out


def current(links: list[dict]) -> list[dict]:
    """The capitals in force: not deprecated, no end date - and only the preferred ones where there are any."""
    live = [link for link in links if link["rank"] != DEPRECATED and not link["end"]]
    preferred = [link for link in live if link["rank"] == PREFERRED]
    return preferred or live


def group_statements(rows: list[dict], subject: str = "item") -> dict[str, dict[str, list[dict]]]:
    """``subject -> property -> statements``, each with its value, language tag, rank and qualifiers.

    The query returns one row per qualifier value, so a statement is assembled from all of its rows;
    qualifier values keep the order they first appear in and are never duplicated.
    """
    statements: dict[str, dict] = {}
    for row in rows:
        st = statement_id(row["st"]["value"])
        prop = row.get("prop", row.get("kind", {})).get("value", "")
        entry = statements.setdefault(st, {
            "subject": entity_id(row[subject]["value"]),
            "prop": prop,
            "statement": st,
            "value": value_of(row.get("value")),
            "value_lang": lang_of(row.get("value")),
            "rank": rank(row["rank"]["value"]),
            "qualifiers": {},
        })
        pq = row.get("pq", {}).get("value", "")
        if pq.startswith(QUALIFIER):
            values = entry["qualifiers"].setdefault("P" + pq[len(QUALIFIER):], [])
            qvalue = value_of(row.get("qvalue"))
            if lang_of(row.get("qvalue")):
                qvalue = f"{qvalue}@{lang_of(row.get('qvalue'))}"
            if qvalue not in values:
                values.append(qvalue)
    out: dict[str, dict[str, list[dict]]] = {}
    for entry in statements.values():
        out.setdefault(entry["subject"], {}).setdefault(entry["prop"], []).append(entry)
    for props in out.values():
        for entries in props.values():
            entries.sort(key=lambda e: e["statement"])
    return out


def group_references(rows: list[dict]) -> dict[str, list[dict[str, list[str]]]]:
    """``statement id -> its references``, each ``{property: [values]}``."""
    refs: dict[str, dict[str, dict[str, list[str]]]] = {}
    for row in rows:
        st = statement_id(row["st"]["value"])
        ref = refs.setdefault(st, {}).setdefault(row["ref"]["value"], {})
        prop = "P" + row["rp"]["value"][len(REFERENCE):]
        values = ref.setdefault(prop, [])
        value = value_of(row.get("rvalue"))
        if value not in values:
            values.append(value)
    return {st: [by_ref[key] for key in sorted(by_ref)] for st, by_ref in refs.items()}


def language_code(term: dict | None) -> str:
    """A language item's code: the first of :data:`LANGUAGE_CODE_PROPS` it has, the shortest of several."""
    for prop in LANGUAGE_CODE_PROPS:
        values = (term or {}).get(prop) or []
        if values:
            return sorted(values, key=lambda v: (len(v), v))[0]
    return ""


def group_terms(rows: list[dict]) -> dict[str, dict]:
    """``entity -> {label, P218: [...], ...}`` from the terms query."""
    out: dict[str, dict] = {}
    for row in rows:
        term = out.setdefault(entity_id(row["e"]["value"]), {"label": ""})
        if row.get("label"):
            term["label"] = row["label"]["value"]
        for prop in LANGUAGE_CODE_PROPS:
            if row.get(prop):
                values = term.setdefault(prop, [])
                if row[prop]["value"] not in values:
                    values.append(row[prop]["value"])
    for term in out.values():
        for prop in LANGUAGE_CODE_PROPS:
            if prop in term:
                term[prop].sort()
    return out


def _joined(values) -> str:
    return " | ".join(v for v in values if v)


def resolve_languages(items_: list[str], terms: dict[str, dict]) -> tuple[str, str, str]:
    """``(code, item, English label)`` for the language items of one qualifier, several joined by ``|``."""
    items_ = [i for i in items_ if re.fullmatch(r"Q\d+", i)]
    return (_joined(language_code(terms.get(i)) or "?" for i in items_),
            _joined(items_),
            _joined((terms.get(i) or {}).get("label", "") or i for i in items_))


def pronunciation_entry(statement: dict, terms: dict[str, dict], references=None) -> dict:
    """One P898 or P443 statement in the stored shape, its language and variety resolved."""
    quals = statement["qualifiers"]
    lang, lang_item, lang_label = resolve_languages(quals.get(LANGUAGE_OF_NAME, []), terms)
    entry = {"lang": lang, "lang_item": lang_item, "lang_label": lang_label}
    if statement["prop"] == IPA:
        entry = {"value": statement["value"], **entry,
                 "variety": _joined((terms.get(v) or {}).get("label", "") or v for v in quals.get(VARIETY, [])),
                 "name_form": _joined(quals.get(SUBJECT_NAMED_AS, []) + quals.get(OBJECT_NAMED_AS, []))}
    else:
        entry = {"file": statement["value"], **entry}
    entry.update(rank=statement["rank"], statement=statement["statement"], qualifiers=quals)
    if statement["prop"] == IPA:
        entry["references"] = (references or {}).get(statement["statement"], [])
    return entry


def native_name_entry(statement: dict) -> dict:
    return {"value": statement["value"], "lang": statement["value_lang"], "prop": statement["prop"],
            "rank": statement["rank"], "statement": statement["statement"], "qualifiers": statement["qualifiers"]}


def group_lexemes(sense_rows: list[dict], subject_rows: list[dict]) -> dict[str, dict[str, dict]]:
    """``item -> lexeme id -> {lexeme, via, senses, lemmas, language}`` from the two lexeme queries."""
    out: dict[str, dict[str, dict]] = {}
    for via, rows in (("P5137", sense_rows), ("P6254", subject_rows)):
        for row in rows:
            item, lexeme = entity_id(row["item"]["value"]), entity_id(row["lexeme"]["value"])
            entry = out.setdefault(item, {}).setdefault(lexeme, {
                "lexeme": lexeme, "via": [], "senses": [], "lemmas": {},
                "language_item": entity_id(row["lang"]["value"])})
            if via not in entry["via"]:
                entry["via"].append(via)
            if row.get("sense"):
                sense = entity_id(row["sense"]["value"])
                if sense not in entry["senses"]:
                    entry["senses"].append(sense)
            entry["lemmas"][lang_of(row.get("lemma")) or "?"] = row["lemma"]["value"]
    for lexemes in out.values():
        for entry in lexemes.values():
            entry["via"].sort()
            entry["senses"].sort(key=lambda s: (qid_number(s), s))
    return out


def with_lexeme_language(entry: dict, code: str, item: str, label: str) -> dict:
    """A form's statement with no P407 is in its lexeme's language; say so rather than leave it blank."""
    if entry["lang"] or not item:
        return entry
    return {**entry, "lang": code or "?", "lang_item": item, "lang_label": label, "lang_from": "lexeme"}


def group_forms(rows: list[dict], terms: dict[str, dict]) -> dict[str, list[dict]]:
    """``lexeme -> its forms carrying P898 or P443``: representations, then those statements resolved."""
    reps: dict[str, dict[str, str]] = {}
    for row in rows:
        reps.setdefault(entity_id(row["form"]["value"]), {})[lang_of(row.get("rep")) or "?"] = row["rep"]["value"]
    renamed = [{**row, "prop": {"value": row["kind"]["value"]}, "subject": row["form"]} for row in rows]
    statements = group_statements(renamed, subject="subject")
    out: dict[str, list[dict]] = {}
    for form in sorted(statements, key=lambda f: (qid_number(f), f)):
        lexeme = form.split("-")[0]
        props = statements[form]
        out.setdefault(lexeme, []).append({
            "form": form,
            "representations": dict(sorted(reps.get(form, {}).items())),
            "ipa": [pronunciation_entry(s, terms) for s in props.get(IPA, [])],
            "audio": [pronunciation_entry(s, terms) for s in props.get(AUDIO, [])],
        })
    return out


def lexeme_record(entry: dict, forms: list[dict], terms: dict[str, dict]) -> dict:
    """One lexeme as stored: its language resolved, and its forms' statements defaulted to that language."""
    item = entry["language_item"]
    code, label = language_code(terms.get(item)), (terms.get(item) or {}).get("label", "")
    return {
        "lexeme": entry["lexeme"], "via": entry["via"], "senses": entry["senses"], "lemmas": entry["lemmas"],
        "language": code, "language_item": item, "language_label": label,
        "forms": [{**form,
                   "ipa": [with_lexeme_language(e, code, item, label) for e in form["ipa"]],
                   "audio": [with_lexeme_language(e, code, item, label) for e in form["audio"]]}
                  for form in forms],
    }


def base_language(tag: str) -> str:
    return tag.split("-")[0].lower()


def keep_labels(labels: dict[str, str], languages: set[str]) -> dict[str, str]:
    """English, ``mul`` and the labels in one of ``languages`` - compared on the tag's base, so ``sr-el`` counts for ``sr``."""
    wanted = {base_language(lang) for lang in languages if lang} | {"en", "mul"}
    return {lang: labels[lang] for lang in sorted(labels) if base_language(lang) in wanted}


def item_languages(record: dict) -> set[str]:
    """The languages an item's labels are kept in: its P1705 tags, its P37 languages, and its IPA's languages.

    Not P1448's tags - France's official name is given in Swedish and Serbian - and not the lexemes'
    languages, which bring every language a word for France exists in and carry their own lemmas.
    """
    langs = {n["lang"] for n in record.get("native_names", []) if n["prop"] == NATIVE_LABEL}
    langs.update(entry["code"] for entry in record.get("official_languages", []))
    for entry in record.get("ipa", []):
        langs.update(entry["lang"].split(" | "))
    return {base_language(lang) for lang in langs if lang and lang != "?"}


def lexeme_ipa(record: dict) -> list[dict]:
    return [entry for lexeme in record.get("lexemes", []) for form in lexeme.get("forms", []) for entry in form["ipa"]]


def index_row(code: str, items_: tuple[str, ...], capitals: dict[str, list[dict]], records: dict[str, dict]) -> dict:
    """One ``index.tsv`` row: counts over the region's items and their current capitals."""
    links = [link for item in items_ for link in capitals.get(item, [])]
    live = {link["capital"] for item in items_ for link in current(capitals.get(item, []))}
    live_links = [link for item in items_ for link in current(capitals.get(item, []))]
    listed: list[str] = []
    for link in links:
        marks = []
        if link["rank"] == DEPRECATED:
            marks.append(DEPRECATED)
        if link["end"]:
            marks.append(f"ended {link['end'][:10]}")
        if not marks and link not in live_links:
            marks.append("not preferred")
        text = link["capital"] + (f" ({', '.join(marks)})" if marks else "")
        if text not in listed:
            listed.append(text)
    listed.sort(key=lambda t: ("(" in t, qid_number(t.split()[0]), t))
    region = [records[i] for i in items_ if i in records]
    capital = [records[i] for i in by_number(live) if i in records]
    languages = Counter()
    for record in region + capital:
        for entry in record.get("ipa", []) + lexeme_ipa(record):
            languages.update(entry["lang"].split(" | ") if entry["lang"] else ["(none)"])
    flags = []
    if not items_:
        flags.append("no-region-item")
    if len(items_) > 1:
        flags.append("ambiguous-region-item")
    if items_ and not links:
        flags.append("no-capital")
    if len(live) > 1:
        flags.append("several-current-capitals")
    if links and not live:
        flags.append("no-current-capital")
    return {
        "code": code,
        "region_item": " | ".join(items_),
        "capital_items": " | ".join(listed),
        "region_ipa_count": sum(len(r.get("ipa", [])) for r in region),
        "capital_ipa_count": sum(len(r.get("ipa", [])) for r in capital),
        "region_audio_count": sum(len(r.get("audio", [])) for r in region),
        "capital_audio_count": sum(len(r.get("audio", [])) for r in capital),
        "region_lexeme_ipa_count": sum(len(lexeme_ipa(r)) for r in region),
        "capital_lexeme_ipa_count": sum(len(lexeme_ipa(r)) for r in capital),
        "languages": ", ".join(lang for lang, _ in sorted(languages.items(), key=lambda kv: (-kv[1], kv[0]))),
        "flags": ", ".join(flags),
    }


def language_names(cell: str) -> list[str]:
    """``Irish / English`` -> ``["Irish", "English"]``; ``English/ Scots`` splits too."""
    return [name.strip() for name in str(cell or "").split("/") if name.strip()]


def _fold(text: str) -> str:
    from .text import fold_letters

    return fold_letters(text).strip()


def codes_for_language_name(name: str) -> set[str]:
    """The ISO 639 codes a language name in regions.tsv may be tagged with in Wikidata."""
    folded = _fold(name)
    codes = set(LANGUAGE_ALIASES.get(folded, ()))
    try:
        import pycountry

        found = pycountry.languages.lookup(name)
        codes.update(c for c in (getattr(found, "alpha_2", ""), getattr(found, "alpha_3", "")) if c)
    except (LookupError, ImportError):
        pass
    return codes


def entry_matches_language(entry: dict, names: list[str]) -> bool:
    """Whether an IPA entry's P407 language is one of the row's native languages - by code or by English label."""
    codes = {base_language(c) for c in entry.get("lang", "").split(" | ") if c and c != "?"}
    labels = {_fold(l) for l in entry.get("lang_label", "").split(" | ") if l}
    for name in names:
        if _fold(name) in labels or codes & codes_for_language_name(name):
            return True
    return False


# --- fetching ---------------------------------------------------------------------------------------

class Fetcher:
    """Requests through the shared retrying client, each written to ``queries/`` and cached in ``raw/``."""

    def __init__(self, dest: Path = DEST, refresh: bool = False, session=None, log=print):
        import requests

        self.dest = Path(dest)
        self.refresh = refresh
        self.http = session or requests.Session()
        self.log = log
        self.used: set[str] = set()
        self.requests = 0
        (self.dest / QUERIES_DIR).mkdir(parents=True, exist_ok=True)
        (self.dest / RAW_DIR).mkdir(parents=True, exist_ok=True)

    def _cached(self, name: str, request: str):
        path = self.dest / RAW_DIR / f"{name}.json.gz"
        self.used.add(path.name)
        if self.refresh or not path.exists():
            return None, path
        try:
            with gzip.open(path, "rt", encoding="utf-8") as handle:
                stored = json.load(handle)
        except (OSError, ValueError):
            return None, path
        return (stored if stored.get("request") == request else None), path

    def _rows(self, name: str, template: str, chunk: list[str], parts: list[str], attempts: int = 2) -> list[dict]:
        """One batch's rows. A batch the service cannot answer in time is asked again, then in halves.

        The retrying client already waits out 429/502/503/504, but not a read that never ends: on the
        world pull of 2026-09-15 one batch of 150 items' P443 held the connection past 120 seconds. The
        halves' texts are written as ``<name>a.rq``, ``<name>b.rq`` (and so on down), and the batch's
        stored response lists them, so the record of what was asked stays exact.
        """
        import requests
        from .commons import _get
        from .wikidata import ENDPOINT

        request = render(template, chunk)
        for attempt in range(attempts):
            try:
                response = _get(self.http, ENDPOINT, params={"query": request, "format": "json"},
                                accept="application/sparql-results+json")
                self.requests += 1
                time.sleep(PAUSE_SECONDS)
                return response.json()["results"]["bindings"]
            except (requests.exceptions.Timeout, requests.exceptions.HTTPError) as exc:
                status = getattr(getattr(exc, "response", None), "status_code", None)
                if status is not None and status < 500:
                    raise
                self.log(f"  {name}: {type(exc).__name__}, attempt {attempt + 1} of {attempts}")
                time.sleep(PAUSE_SECONDS * 30)
        if len(chunk) == 1:
            raise RuntimeError(f"{name}: the query service did not answer for {chunk[0]}")
        half = len(chunk) // 2
        rows: list[dict] = []
        for suffix, piece in (("a", chunk[:half]), ("b", chunk[half:])):
            part = f"{name}{suffix}"
            (self.dest / QUERIES_DIR / f"{part}.rq").write_text(render(template, piece), encoding="utf-8", newline="\n")
            parts.append(part)
            rows += self._rows(part, template, piece, parts, attempts=1)
        return rows

    def _store(self, path: Path, request: str, response, parts=()) -> dict:
        stored = {"request": request, "fetched": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "response": response}
        if parts:
            stored["parts"] = list(parts)
        partial = path.with_suffix(".part")
        with gzip.open(partial, "wt", encoding="utf-8") as handle:
            json.dump(stored, handle, ensure_ascii=False, separators=(",", ":"))
        partial.replace(path)
        return stored

    def sparql(self, stage: str, template: str, ids: list[str]) -> tuple[list[dict], dict[str, str]]:
        """Every row for ``ids`` in batches, and ``id -> fetch time`` of the batch that asked for it."""
        from .commons import _get
        from .wikidata import ENDPOINT

        rows: list[dict] = []
        fetched: dict[str, str] = {}
        chunks = batches(ids)
        for number, chunk in enumerate(chunks, start=1):
            name = f"{stage}-{number:03d}"
            request = render(template, chunk)
            query_path = self.dest / QUERIES_DIR / f"{name}.rq"
            self.used.add(query_path.name)
            if not query_path.exists() or query_path.read_text(encoding="utf-8") != request:
                query_path.write_text(request, encoding="utf-8", newline="\n")
            stored, path = self._cached(name, request)
            if stored is None:
                parts: list[str] = []
                bindings = self._rows(name, template, chunk, parts)
                stored = self._store(path, request, {"results": {"bindings": bindings}}, parts)
            self.used.update(f"{part}.rq" for part in stored.get("parts", []))
            batch_rows = stored["response"]["results"]["bindings"]
            rows += batch_rows
            fetched.update({i: stored["fetched"] for i in chunk})
            self.log(f"  {name}: {len(chunk)} ids, {len(batch_rows)} rows ({number}/{len(chunks)})")
        return rows, fetched

    def labels(self, ids: list[str]) -> dict[str, dict]:
        """``id -> wbgetentities entity`` (labels only), keyed by the id asked for, redirects followed."""
        from .commons import _get

        out: dict[str, dict] = {}
        chunks = batches(ids, LABEL_BATCH)
        for number, chunk in enumerate(chunks, start=1):
            name = f"labels-{number:03d}"
            params = {"action": "wbgetentities", "ids": "|".join(chunk), "props": "labels", "format": "json"}
            request = f"{API}?{urlencode(params)}"
            url_path = self.dest / QUERIES_DIR / f"{name}.url"
            self.used.add(url_path.name)
            if not url_path.exists() or url_path.read_text(encoding="utf-8") != request + "\n":
                url_path.write_text(request + "\n", encoding="utf-8", newline="\n")
            stored, path = self._cached(name, request)
            if stored is None:
                response = _get(self.http, API, params=params)
                stored = self._store(path, request, response.json())
                self.requests += 1
                time.sleep(PAUSE_SECONDS)
            entities = stored["response"].get("entities", {})
            redirects = {e["redirects"]["from"]: key for key, e in entities.items() if "redirects" in e}
            for asked in chunk:
                key = redirects.get(asked, asked)
                entity = dict(entities.get(key, {"missing": ""}))
                if key != asked:
                    entity["redirect"] = key
                out[asked] = entity
            if number % 20 == 0 or number == len(chunks):
                self.log(f"  {name}: ({number}/{len(chunks)})")
        return out

    def prune(self) -> int:
        removed = 0
        for folder in (QUERIES_DIR, RAW_DIR):
            for path in (self.dest / folder).iterdir():
                if path.name not in self.used:
                    path.unlink()
                    removed += 1
        return removed


def live_codes(config: Path = Path("config.toml")) -> list[str]:
    """Every level-0 code, and every level-1 code of each country's configured source - as the deck derives them."""
    from .boundaries import BoundaryStore
    from .config import RunConfig

    cfg = RunConfig.load(config if Path(config).exists() else None)
    store = BoundaryStore.from_config(cfg, allow_download=False)
    codes: list[str] = []
    for iso3 in sorted(store.level0_codes()):
        codes.append(iso3)
        if iso3 in store.no_subdivisions:
            continue
        try:
            codes += [c.value for c in store.adm1_codes(iso3, store.subdivision_source(iso3))]
        except (LookupError, RuntimeError, FileNotFoundError):
            continue    # a territory with no first level in its source
    return codes


def note_languages(notes: Path = NOTES_FILE) -> dict[str, set[str]]:
    """``code -> the ISO 639 codes of the languages its regions.tsv row names`` - read, never written."""
    from . import notedata

    if not Path(notes).exists():
        return {}
    header, rows = notedata.read_table(notes)
    if "language" not in header:
        return {}
    column = header.index("language")
    return {row[0]: {c for name in language_names(row[column]) for c in codes_for_language_name(name)}
            for row in rows if row and row[0] and len(row) > column and row[column].strip()}


def pull(codes: list[str], dest: Path = DEST, report: Path = WIKIDATA_REPORT, refresh: bool = False, log=print,
         notes: Path = NOTES_FILE, regions: dict[str, tuple[str, ...]] | None = None,
         languages: dict[str, set[str]] | None = None, named: bool = False) -> dict:
    """Fetch, assemble and write ``items.jsonl`` and ``index.tsv``; returns counts for the summary.

    ``regions`` gives each code's items where the report has no record of it (a planned unit's key and its
    item), and ``languages`` the languages its labels are kept in, as a notes row's would. ``named`` says the
    codes were named one by one, so that each must have its record (:func:`recorded`)."""
    started = time.time()
    if regions is None:
        regions = recorded(codes, report, dest, named)
    fetcher = Fetcher(dest, refresh=refresh, log=log)
    region_ids = by_number(i for items_ in regions.values() for i in items_)

    log(f"capitals of {len(region_ids)} region items")
    rows, _ = fetcher.sparql("capitals", CAPITALS_QUERY, region_ids)
    capitals = group_capitals(rows)
    capital_ids = by_number(link["capital"] for links in capitals.values() for link in links)
    all_ids = by_number(region_ids + capital_ids)

    log(f"statements of {len(all_ids)} items")
    rows, fetched = [], {}
    for prop in STATEMENT_PROPS:
        prop_rows, prop_fetched = fetcher.sparql(f"statements-{prop}", statements_query(prop), all_ids)
        rows += [{**row, "prop": {"value": prop}} for row in prop_rows]
        if prop == IPA:
            fetched = prop_fetched
    statements = group_statements(rows)
    with_ipa = by_number(i for i, props in statements.items() if props.get(IPA))
    log(f"references of the {len(with_ipa)} items with P898")
    rows, _ = fetcher.sparql("references", REFERENCES_QUERY, with_ipa)
    references = group_references(rows)

    log("lexemes")
    sense_rows, _ = fetcher.sparql("senses", SENSES_QUERY, all_ids)
    subject_rows, _ = fetcher.sparql("subject-lexemes", SUBJECT_LEXEMES_QUERY, all_ids)
    lexemes = group_lexemes(sense_rows, subject_rows)
    lexeme_ids = by_number(l for by_item in lexemes.values() for l in by_item)
    log(f"forms of {len(lexeme_ids)} lexemes")
    form_rows = []
    for prop in (IPA, AUDIO):
        prop_rows, _ = fetcher.sparql(f"forms-{prop}", forms_query(prop), lexeme_ids)
        form_rows += [{**row, "kind": {"value": prop}} for row in prop_rows]

    term_ids = set()
    for props in statements.values():
        for entries in props.values():
            for entry in entries:
                term_ids.update(v for vals in entry["qualifiers"].values() for v in vals if re.fullmatch(r"Q\d+", v))
        term_ids.update(e["value"] for e in props.get(OFFICIAL_LANGUAGE, []) if re.fullmatch(r"Q\d+", e["value"]))
    term_ids.update(entry["language_item"] for by_item in lexemes.values() for entry in by_item.values())
    for row in form_rows:
        if row.get("qvalue", {}).get("value", "").startswith(ENTITY):
            term_ids.add(entity_id(row["qvalue"]["value"]))
    log(f"terms for {len(term_ids)} qualifier and language items")
    rows, _ = fetcher.sparql("terms", TERMS_QUERY, by_number(term_ids))
    terms = group_terms(rows)
    forms = group_forms(form_rows, terms)

    # Assemble everything but labels, which need each item's languages - a capital's include its regions'.
    roles: dict[str, list[dict]] = {}
    for code, items_ in sorted(regions.items()):
        for item in items_:
            roles.setdefault(item, []).append({"code": code, "role": REGION, "ambiguous": len(items_) > 1})
            for link in capitals.get(item, []):
                roles.setdefault(link["capital"], []).append({
                    "code": code, "role": CAPITAL, "via": item, "rank": link["rank"], "start": link["start"],
                    "end": link["end"], "current": link in current(capitals[item]), "statement": link["statement"],
                    "ambiguous": len(items_) > 1})
    built: dict[str, dict] = {}
    for item in all_ids:
        props = statements.get(item, {})
        built[item] = {
            "item": item,
            "role": sorted({r["role"] for r in roles.get(item, [])}, key=[REGION, CAPITAL].index),
            "codes": roles.get(item, []),
            "labels": {},
            "native_names": [native_name_entry(s) for s in props.get(NATIVE_LABEL, []) + props.get(OFFICIAL_NAME, [])],
            "official_languages": [
                {"item": s["value"], "code": language_code(terms.get(s["value"])),
                 "label": (terms.get(s["value"]) or {}).get("label", ""), "rank": s["rank"],
                 "statement": s["statement"]}
                for s in props.get(OFFICIAL_LANGUAGE, [])],
            "ipa": [pronunciation_entry(s, terms, references) for s in props.get(IPA, [])],
            "audio": [pronunciation_entry(s, terms) for s in props.get(AUDIO, [])],
            "lexemes": [lexeme_record(entry, forms.get(lexeme, []), terms)
                        for lexeme, entry in sorted(lexemes.get(item, {}).items(), key=lambda kv: qid_number(kv[0]))],
            "fetched": fetched.get(item, ""),
        }

    log(f"labels of {len(all_ids)} items")
    entities = fetcher.labels(all_ids)
    region_langs = {item: item_languages(built[item]) for item in region_ids}
    row_langs = {**note_languages(notes), **(languages or {})}
    for item, record in built.items():
        langs = item_languages(record)
        for link in record["codes"]:
            langs |= row_langs.get(link["code"], set())
            if link["role"] == CAPITAL:
                langs |= region_langs.get(link["via"], set())
        entity = entities.get(item, {})
        record["labels"] = keep_labels({lang: v["value"] for lang, v in entity.get("labels", {}).items()}, langs)
        if "redirect" in entity:
            record["redirect"] = entity["redirect"]
        if "missing" in entity:
            record["missing"] = True

    dest = Path(dest)
    keep_replaced(dest, load_items(dest) if (dest / ITEMS_FILE).exists() else {}, built)
    with open(dest / ITEMS_FILE, "w", encoding="utf-8", newline="\n") as handle:
        for item in all_ids:
            handle.write(json.dumps(built[item], ensure_ascii=False) + "\n")
    index = [index_row(code, regions.get(code, ()), capitals, built) for code in codes]
    with open(dest / INDEX_FILE, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=INDEX_COLUMNS, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(index)
    removed = fetcher.prune()
    return {"codes": len(codes), "region_items": len(region_ids), "capital_items": len(capital_ids),
            "items": len(all_ids), "lexemes": len(lexeme_ids), "requests": fetcher.requests,
            "pruned": removed, "seconds": round(time.time() - started)}


# --- what a later pull replaces is kept ---------------------------------------------------------------

def _said(record: dict) -> dict:
    return {k: v for k, v in record.items() if k not in JOIN_KEYS}


def keep_replaced(dest: Path, old: dict[str, dict], new: dict[str, dict]) -> int:
    """Append to :data:`REPLACED_FILE` each stored item record that ``new`` replaces by one saying something
    else, or no longer holds, as it stood; returns how many. A record that differs only in its fetch time or
    in the cards it serves says the same and is not kept."""
    gone = [record for item, record in old.items() if item not in new or _said(new[item]) != _said(record)]
    if gone:
        with open(Path(dest) / REPLACED_FILE, "a", encoding="utf-8", newline="\n") as handle:
            for record in sorted(gone, key=lambda r: qid_number(r["item"])):
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return len(gone)


def load_replaced(dest: Path = DEST) -> list[dict]:
    """Every replaced item record, oldest first; an item pulled several times has several."""
    path = Path(dest) / REPLACED_FILE
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


# --- adding some codes to the store ------------------------------------------------------------------

def merged(items: dict[str, dict], index: list[dict], new_items: dict[str, dict], new_index: list[dict],
           codes: list[str]) -> tuple[list[dict], list[dict]]:
    """The store with ``codes`` pulled again: ``(items by Q number, index rows)``.

    A card added after the last full pull - a new tier's, a recoded unit's - is in no item's ``codes``, so
    everything joined through the store (GeoNames' capital points) is silent on it until the whole world is
    pulled again. This merges a pull of those codes alone into the store:

    - an item only the new pull holds is added; one both hold is the new pull's record, with the links the
      store holds for **other** codes kept and its labels the union (an item's kept labels depend on the
      languages of every code it serves, and the new pull saw only its own);
    - a link the store holds for one of ``codes`` that the new pull no longer gives is dropped, and an item
      left serving no code goes with it;
    - an index row is replaced for each of ``codes`` and kept for every other, new codes after the old.

    No record of a code outside ``codes`` changes otherwise."""
    wanted = set(codes)
    out: dict[str, dict] = {}
    for item, record in items.items():
        if item in new_items:
            continue
        kept = [link for link in record.get("codes", []) if link["code"] not in wanted]
        if len(kept) == len(record.get("codes", [])):
            out[item] = record
        elif kept:
            out[item] = {**record, "codes": kept,
                         "role": sorted({l["role"] for l in kept}, key=[REGION, CAPITAL].index)}
    for item, record in new_items.items():
        old = items.get(item, {})
        links = [l for l in old.get("codes", []) if l["code"] not in wanted] + list(record.get("codes", []))
        out[item] = {**record, "codes": links,
                     "role": sorted({l["role"] for l in links}, key=[REGION, CAPITAL].index),
                     "labels": {**old.get("labels", {}), **record.get("labels", {})}}
    fresh = {row["code"]: row for row in new_index}
    rows = [fresh.pop(row["code"], row) if row["code"] in wanted else row for row in index]
    rows += [fresh[code] for code in codes if code in fresh]
    return [out[item] for item in by_number(out)], rows


def _write_store(dest: Path, items: list[dict], index: list[dict]) -> None:
    with open(Path(dest) / ITEMS_FILE, "w", encoding="utf-8", newline="\n") as handle:
        for record in items:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    with open(Path(dest) / INDEX_FILE, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=INDEX_COLUMNS, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(index)


def _held(dest: Path) -> tuple[dict[str, dict], list[dict]]:
    """A store's items and index; both empty where it does not exist yet."""
    dest = Path(dest)
    if not (dest / ITEMS_FILE).exists() or not (dest / INDEX_FILE).exists():
        return {}, []
    return load_items(dest), load_index(dest)


def pull_planned(units, dest: Path = PLANNED_DEST, refresh: bool = False, log=print, notes: Path = NOTES_FILE) -> dict:
    """Pull the planned units' items (`src/planned.py`) into the planned store, a nation at a time, each merged
    in as `add` merges codes (:func:`merged`): another nation's records stay as they stood.

    A unit is filed under its key (its code, else its item). Its labels are kept in the languages of the
    first-level card it lies in and of its country's card, a planned unit having no row of its own. Each
    nation's requests and answers stay under ``pulls/<ISO3>/``, so a rerun asks only what it lacks."""
    dest = Path(dest)
    row_langs = note_languages(notes)
    total: Counter = Counter()
    for country in sorted({u.country for u in units}):
        mine = [u for u in units if u.country == country]
        keys = [u.key for u in mine]
        scratch = dest / PULLS_DIR / country
        scratch.mkdir(parents=True, exist_ok=True)
        log(f"planned: {country}, {len(mine)} units")
        counts = pull(keys, scratch, refresh=refresh, log=log, notes=notes,
                      regions={u.key: (u.item,) for u in mine},
                      languages={u.key: row_langs.get(u.parent, set()) | row_langs.get(u.country, set()) for u in mine})
        stored, index = _held(dest)
        # A unit filed under another key before (its item, until the table gave its code) leaves that key.
        now = {u.item for u in mine}
        old = [row["code"] for row in index if row["code"] not in keys and now & set(row["region_item"].split(" | "))]
        index = [row for row in index if row["code"] not in old]
        items, rows = merged(stored, index, load_items(scratch), load_index(scratch), keys + old)
        keep_replaced(dest, stored, {record["item"]: record for record in items})
        _write_store(dest, items, rows)
        total.update({k: v for k, v in counts.items() if isinstance(v, int)})
    stored, index = _held(dest)
    return {**total, "store_items": len(stored), "store_keys": len(index)}


def planned_keys(codes: list[str], planned_dest: Path = PLANNED_DEST, report: Path = WIKIDATA_REPORT) -> dict[str, str]:
    """``planned key -> card code`` for the cards among ``codes`` whose unit the planned store holds: the row
    filed under the card's own code, else the one row filed under the item the report joins the card to. A
    card whose item two planned rows name, or whose record names several items, is left out. The report is
    needed, and refused where missing, only for a card not filed under its own code."""
    _, index = _held(planned_dest)
    by_key = {row["code"] for row in index}
    items = {} if by_key.issuperset(codes) else recorded(codes, report)
    out: dict[str, str] = {}
    for code in codes:
        if code in by_key:
            out[code] = code
            continue
        if len(items.get(code, ())) != 1:
            continue
        rows = [row["code"] for row in index if items[code][0] in row["region_item"].split(" | ")]
        if len(rows) == 1:
            out[rows[0]] = code
    return out


def adopt(codes: list[str], dest: Path = DEST, planned_dest: Path = PLANNED_DEST, report: Path = WIKIDATA_REPORT,
          log=print) -> dict:
    """Give new cards the records pulled for them while they were planned units: each card's planned records
    are merged into the store under the card's code (:func:`merged`), asking Wikidata nothing. Joined on the
    code, else on the item (:func:`planned_keys`); the planned store is only read.

    What is adopted is as old as the planned pull, and its labels are those kept for the parent's and the
    country's languages; ``--add CODE`` pulls the card afresh instead."""
    keys = planned_keys(codes, planned_dest, report)
    planned_items, planned_index = _held(planned_dest)
    new_items: dict[str, dict] = {}
    for item, record in planned_items.items():
        links = [{**link, "code": keys[link["code"]]} for link in record.get("codes", []) if link["code"] in keys]
        if links:
            new_items[item] = {**record, "codes": links,
                               "role": sorted({l["role"] for l in links}, key=[REGION, CAPITAL].index)}
    new_index = [{**row, "code": keys[row["code"]]} for row in planned_index if row["code"] in keys]
    adopted = [code for code in codes if code in keys.values()]
    for code in codes:
        if code not in adopted:
            log(f"  {code}: the planned store holds no unit of this code or of its item")
    if not adopted:
        return {"adopted": 0}
    stored, index = _held(dest)
    items, rows = merged(stored, index, new_items, new_index, adopted)
    keep_replaced(dest, stored, {record["item"]: record for record in items})
    _write_store(dest, items, rows)
    return {"adopted": len(adopted), "items": len(new_items), "store_items": len(items), "store_codes": len(rows)}


def planned_status(dest: Path = PLANNED_DEST) -> dict:
    """What the planned store holds, by the kind of key."""
    items, index = _held(dest)
    return {
        "planned_keys": len(index),
        "planned_keys_by_code": sum(1 for row in index if not re.fullmatch(r"Q\d+", row["code"])),
        "planned_keys_by_item": sum(1 for row in index if re.fullmatch(r"Q\d+", row["code"])),
        "planned_items": len(items),
        "planned_region_items_with_ipa": sum(1 for r in items.values() if REGION in r["role"] and r["ipa"]),
        "planned_region_items_with_audio": sum(1 for r in items.values() if REGION in r["role"] and r["audio"]),
        "planned_capital_items": sum(1 for r in items.values() if CAPITAL in r["role"]),
    }


def add(codes: list[str], dest: Path = DEST, report: Path = WIKIDATA_REPORT, refresh: bool = False, log=print,
        notes: Path = NOTES_FILE) -> dict:
    """Pull ``codes`` alone and merge them into the store (:func:`merged`); every other code's data stays as
    the last full pull left it. The requests are those of a pull of these codes, kept under ``added/``."""
    dest = Path(dest)
    scratch = dest / ADDED_DIR
    scratch.mkdir(parents=True, exist_ok=True)
    counts = pull(codes, scratch, report, refresh, log, notes, named=True)
    stored = load_items(dest)
    items, index = merged(stored, load_index(dest), load_items(scratch), load_index(scratch), codes)
    keep_replaced(dest, stored, {record["item"]: record for record in items})
    with open(dest / ITEMS_FILE, "w", encoding="utf-8", newline="\n") as handle:
        for record in items:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    with open(dest / INDEX_FILE, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=INDEX_COLUMNS, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(index)
    return {**counts, "store_items": len(items), "store_codes": len(index)}


# --- status -----------------------------------------------------------------------------------------

def load_items(dest: Path = DEST) -> dict[str, dict]:
    with open(Path(dest) / ITEMS_FILE, encoding="utf-8") as handle:
        return {record["item"]: record for record in map(json.loads, handle)}


def load_index(dest: Path = DEST) -> list[dict]:
    with open(Path(dest) / INDEX_FILE, encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def status(dest: Path = DEST, notes: Path = NOTES_FILE) -> dict:
    """What the mirror holds, and how many empty IPA cells it has an answer for in the row's own language."""
    from . import notedata

    items = load_items(dest)
    index = load_index(dest)
    region_ids = {i for i, r in items.items() if REGION in r["role"]}
    capital_ids = {i for i, r in items.items() if CAPITAL in r["role"]}
    out: dict = {
        "regions": len(index),
        "regions_with_item": sum(1 for row in index if row["region_item"]),
        "regions_ambiguous": sum(1 for row in index if "ambiguous" in row["flags"]),
        "region_items": len(region_ids),
        "capital_items": len(capital_ids),
        "items": len(items),
    }
    for role, ids in ((REGION, region_ids), (CAPITAL, capital_ids)):
        out[f"{role}_items_with_ipa"] = sum(1 for i in ids if items[i]["ipa"])
        out[f"{role}_items_with_audio"] = sum(1 for i in ids if items[i]["audio"])
        out[f"{role}_items_with_lexeme"] = sum(1 for i in ids if items[i]["lexemes"])
        out[f"{role}_items_with_lexeme_ipa"] = sum(1 for i in ids if lexeme_ipa(items[i]))
    out["regions_with_ipa"] = sum(1 for row in index if int(row["region_ipa_count"]))
    out["regions_whose_capital_has_ipa"] = sum(1 for row in index if int(row["capital_ipa_count"]))
    ipa_langs, audio_langs = Counter(), Counter()
    for record in items.values():
        ipa_langs.update(e["lang"] or "(none)" for e in record["ipa"])
        audio_langs.update(e["lang"] or "(none)" for e in record["audio"])
    out["ipa_statements"] = sum(ipa_langs.values())
    out["ipa_by_language"] = dict(ipa_langs.most_common(15))
    out["audio_statements"] = sum(audio_langs.values())
    out["audio_by_language"] = dict(audio_langs.most_common(10))
    lexemes = {l["lexeme"]: l for r in items.values() for l in r["lexemes"]}
    out["lexemes"] = len(lexemes)
    out["lexemes_with_ipa"] = sum(1 for l in lexemes.values() if any(f["ipa"] for f in l["forms"]))
    out["lexemes_with_audio"] = sum(1 for l in lexemes.values() if any(f["audio"] for f in l["forms"]))

    header, rows = notedata.read_table(notes)
    col = {name: header.index(name) for name in ("code", "placeIPA", "capitalIPA", "language")}
    notes_by_code = {row[0]: row + [""] * (len(header) - len(row)) for row in rows if row and row[0]}
    counts = Counter()
    for row in index:
        note = notes_by_code.get(row["code"])
        if note is None:
            continue
        names = language_names(note[col["language"]])
        region = [items[i] for i in row["region_item"].split(" | ") if i in items]
        capital = [items[i] for i in (c.split()[0] for c in row["capital_items"].split(" | ") if c and "(" not in c)
                   if i in items]
        for field, records in (("placeIPA", region), ("capitalIPA", capital)):
            if note[col[field]].strip():
                continue
            counts[f"{field}_empty"] += 1
            if not names:
                continue
            counts[f"{field}_empty_with_language"] += 1
            on_items = [e for r in records for e in r["ipa"]]
            on_lexemes = [e for r in records for e in lexeme_ipa(r)]
            if on_items or on_lexemes:
                counts[f"{field}_empty_with_any_ipa"] += 1
            if any(entry_matches_language(e, names) for e in on_items):
                counts[f"{field}_empty_with_native_item_ipa"] += 1
            if any(entry_matches_language(e, names) for e in on_items + on_lexemes):
                counts[f"{field}_empty_with_native_ipa"] += 1
    out.update(sorted(counts.items()))
    size = sum(p.stat().st_size for p in Path(dest).rglob("*") if p.is_file())
    out["disk_bytes"] = size
    return out


def main(argv: list[str] | None = None) -> int:
    from . import wikidata

    ap = argparse.ArgumentParser(prog="pronunciation", description=__doc__.split("\n")[0])
    ap.add_argument("--pull", action="store_true", help=f"fetch every live region's items into {DEST}")
    ap.add_argument("--status", action="store_true", help="count what the mirror holds, against regions.tsv")
    ap.add_argument("--codes", type=datasets.resolve, help="a file of region codes, one per line, instead of deriving them")
    ap.add_argument("--only", nargs="*", default=None, help="pull just these codes (a trial); --dest advised")
    ap.add_argument("--add", nargs="+", metavar="CODE", help="pull just these codes and merge them into the store")
    ap.add_argument("--dest", type=datasets.resolve, default=None,
                    help=f"the store (default: {DEST}; with --planned, the planned units' store {PLANNED_DEST})")
    ap.add_argument("--refresh", action="store_true", help="ignore the raw/ cache and fetch every request again")
    ap.add_argument("--planned", nargs="?", const="", metavar="TABLE",
                    help="with --pull or --status: the planned second-level units (second_level_planned.tsv, or "
                         "TABLE) in a store of their own; --only then names countries, codes or items of the table")
    ap.add_argument("--adopt", nargs="+", metavar="CODE",
                    help="merge the planned units' records of these new cards into the store under their codes; "
                         "asks nothing")
    ap.add_argument("--planned-dest", type=datasets.resolve, default=PLANNED_DEST,
                    help="with --adopt: the planned units' store (default: %(default)s)")
    wikidata.add_report_options(ap)
    args = ap.parse_args(argv)
    try:
        return _run(ap, args)
    except inputs.ReportMissing as exc:
        return inputs.refused(exc)


def _run(ap: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    from . import wikidata

    if args.planned is not None:
        from . import planned

        dest = args.dest or PLANNED_DEST
        if args.pull:
            units = planned.units_for(datasets.resolve(args.planned) if args.planned else None, args.only)
            print(json.dumps(pull_planned(units, dest, refresh=args.refresh), ensure_ascii=True))
        if args.status:
            print(json.dumps(planned_status(dest), ensure_ascii=True, indent=1))
        return 0
    args.dest = args.dest or DEST
    if args.adopt or args.add or args.pull:
        report = wikidata.report_dir(ap, args) / wikidata.REPORT_FILE
    if args.adopt:
        print(json.dumps(adopt(list(args.adopt), args.dest, args.planned_dest, report), ensure_ascii=True))
    if args.add:
        print(json.dumps(add(list(args.add), args.dest, report, refresh=args.refresh), ensure_ascii=True))
    if args.pull:
        if args.only:
            codes = list(args.only)
        elif args.codes:
            codes = [c.strip() for c in args.codes.read_text(encoding="utf-8").split() if c.strip()]
        else:
            print("deriving the live region codes...")
            codes = live_codes()
        counts = pull(codes, args.dest, report, refresh=args.refresh, named=bool(args.only))
        print(json.dumps(counts, ensure_ascii=True))
    if args.status:
        print(json.dumps(status(args.dest), ensure_ascii=True, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
