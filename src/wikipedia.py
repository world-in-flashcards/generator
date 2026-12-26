"""A local mirror of the Wikipedia pages each region's notes are read against.

The notes are read row by row against these pages - names, capitals, IPA, status - and every
value cites what it was read from. A web lookup one row at a time is slow and leaves no record of
what the page said on the day, so the pages are **downloaded once, stored as fetched, and read
locally**, the way :mod:`src.overture` and :mod:`src.codab` mirror their datasets.

**Reached through the item, never a name.** Each region's Wikidata item comes from
``reports/wikidata.json`` (the code join of :mod:`src.wikidata`), and a page is the item's own
sitelink. Nothing here searches a title or guesses one: a region with no item, several items
(an ambiguous join), or no sitelink in a wiki is written to ``gaps.tsv`` with the reason.

**Which editions.** English for every region that has a page, and the edition of the language
the row's native fields are written in. The evidence is taken in order, first that answers:

1. the row's own ``language`` cell in ``assets/notes/regions.tsv`` (``Irish / English``);
2. for a second-level card whose own is empty, the ``language`` cell of the first-level card it
   lies in (the ``parent`` of its row in ``second_level_units.tsv``): a language official across
   a region is official in each of its parts, so a province of Catalonia is read in Catalan and
   Spanish before its own row says so;
3. the country card's ``language`` cell, for a subdivision whose own is empty;
4. the country's official languages, Wikidata ``P37`` from the level-0 record.

Language names map to wiki codes through :data:`LANGUAGE_WIKIS` and the per-country
:data:`COUNTRY_LANGUAGE_WIKIS` (Serbo-Croatian is ``hr`` in Croatia and ``bs``/``hr``/``sr`` in
Bosnia). The code actually used is written into each index row's ``why``
(``native:Dari=fa (row language)``), and a code the sitematrix does not list as an open
Wikipedia is a gap, not an error.

**Storage** (``data/wikipedia/``, gitignored with the rest of ``data/``)::

    <wiki>/<pageid>.json   one page as fetched: wiki, title, pageid, revid, timestamp, fetched,
                           url, redirected_from, wikitext - nothing derived
    <wiki>/<pageid>@<revid>.json   an earlier revision of that page, in the same shape: kept when a
                           fetch replaced it, or fetched back by its revision id
    index.tsv              one row per (region code, wiki)
    sitelinks.tsv          every sitelink of every region item, so another edition needs no
                           second Wikidata request
    gaps.tsv               what could not be stored, and why
    followups.tsv          further pages worth fetching later - lists of subdivisions, flag and
                           arms articles, capitals, pronunciation help - not fetched by --pull
    followup_index.tsv     one row per followup page fetched by --fetch-followups: scope, kind,
                           wiki, title (as followups.tsv asked), pageid, revid, file, why, status
    followup_gaps.tsv      the country kinds' misses: scope, kind, wiki, title, reason - a refused
                           candidate has its title, a country with no page at all an empty one

A rerun asks each wiki for the pages' current revision ids first (cheap) and downloads only
what is missing or changed, so an interrupted pull resumes; ``--refresh`` re-downloads all.

**A stored revision is never lost.** A value read from a page cites it as
``wiki:<wiki>:<pageid>@<revid>``, and the cite is only worth its revision's text. So when any
fetch here stores a newer revision of a page, the file it replaces is first kept beside it, byte
for byte, as ``<wiki>/<pageid>@<revid>.json``; ``<wiki>/<pageid>.json`` is always the newest
revision stored and no index names a kept file. Every replaced revision is kept, cited or not:
a reading cites what it read before any table holds the cite, so the tables cannot say what is
safe to drop. :func:`stored_revision` reads the revision a cite names, from either file.
``--cited`` compares every cite in the tables, and in the attribution tables of the pictures
(:func:`cite_files`), with the store, offline, and ``--fetch-revisions`` fetches the cited revisions
the store lacks by their revision ids.

**A page a table names by its address alone** (``https://en.wikipedia.org/wiki/<title>`` in a
``#why``) has no revision for those two to look up. ``--linked`` lists the ones the store does not
hold under that title, and with ``--apply`` stores them as a reader's pages are stored
(:func:`src.snapshot.store_wikipedia`): at their current revision, not the one that was read.

**Followup pages** are fetched one kind at a time. ``--fetch-followups capital`` takes the
``followups.tsv`` rows of that kind whose ``exists`` is ``yes`` and stores each page exactly as a
region page is stored - ``<wiki>/<pageid>.json``, redirects resolved and the redirect followed
kept in ``redirected_from`` - so a capital that is also a region shares one file. The index's
``title`` is the followup's own, so it joins back to ``followups.tsv``; the stored file's title is
the page's. ``status`` is ``stored`` (downloaded by a followup fetch), ``reused`` (already stored
at the current revision, e.g. by ``--pull``), ``missing`` (the title is no page now) or ``error``
(nothing came back; a rerun retries it). Other kinds' rows are kept, and the index is
checkpointed every :data:`FOLLOWUP_CHUNK` titles, so an interrupted fetch resumes.

    uv run python -m src.wikipedia --pull      # the whole world (about half an hour)
    uv run python -m src.wikipedia --fetch-followups capital   # then flag, coat-of-arms, ...
    uv run python -m src.wikipedia --status    # counts and disk size of what is stored
    uv run python -m src.wikipedia --cited     # every cite in the tables against the store; offline
    uv run python -m src.wikipedia --fetch-revisions [CITE ...] [--limit N]   # the cited revisions not stored
    uv run python -m src.wikipedia --linked [URL ...] [--limit N] [--apply]   # pages linked by address, not stored

**Country-level pages**: ``--fetch-followups`` with one of
:data:`COUNTRY_KINDS` - ``iso3166-2``, ``languages``, ``flag-gallery``, ``reference`` - first
*discovers* that kind's English pages, each from its own evidence and never by accepting whatever a
guessed title answers (see :func:`iso_verdict`, :func:`languages_verdict`, :func:`gallery_verdict`),
writes them to ``followups.tsv`` and the misses to ``followup_gaps.tsv``, then stores them like any
followup. Their ``scope`` is the country's alpha-3, or ``*`` for a page about every country; a
``--pull`` or ``--followups`` rewrite of ``followups.tsv`` keeps their rows.
"""

from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import io
import json
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote
from . import datasets, inputs

DEST = datasets.path("wikipedia")
WIKIDATA_API = "https://www.wikidata.org/w/api.php"
META_API = "https://meta.wikimedia.org/w/api.php"
INDEX_FILE = "index.tsv"
SITELINKS_FILE = "sitelinks.tsv"
GAPS_FILE = "gaps.tsv"
FOLLOWUPS_FILE = "followups.tsv"
LANGUAGES_FILE = "languages.tsv"
# The gap of a region the Wikidata report holds no record for: a code the Wikidata pull could not answer.
NO_RECORD_REASON = "no item: reports/wikidata.json has no record for the code"

ENTITY_BATCH = 50          # wbgetentities' ceiling for ids per request
SITEFILTER_LIMIT = 50      # sites per wbgetentities request
TITLE_BATCH = 50           # the action API's ceiling for titles / pageids per request
SPARQL_BATCH = 200
MAX_TITLE_CHARS = 5000     # a batch of percent-encoded Georgian titles would otherwise pass 8 kB of URL
PAUSE_SECONDS = 1.0        # between requests; every request is serial
MAXLAG = 5
MAXLAG_RETRIES = 20       # Wikidata counts its query service's lag, which can sit near 5 s for a while
MAXLAG_WAIT_CAP = 60.0

WIKI_CODE = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")

# Sitelink keys ending in `wiki` that are not a language edition of Wikipedia.
NOT_WIKIPEDIA = frozenset({"commonswiki", "specieswiki", "metawiki", "mediawikiwiki", "wikidatawiki",
                           "sourceswiki", "wikimaniawiki", "outreachwiki", "foundationwiki",
                           "incubatorwiki", "wikifunctionswiki", "testwiki", "test2wiki",
                           "testwikidatawiki", "wikitechwiki", "nostalgiawiki", "tenwiki"})
# The few editions whose sitelink key does not spell the subdomain.
SITE_KEY_EXCEPTIONS = {"be_x_oldwiki": "be-tarask"}

INDEX_COLUMNS = ("code", "country", "item", "wiki", "title", "pageid", "revid", "file", "why")
SITELINK_COLUMNS = ("code", "item", "site", "wiki", "title")
GAP_COLUMNS = ("code", "country", "item", "wiki", "reason")
FOLLOWUP_COLUMNS = ("scope", "kind", "wiki", "title", "exists", "why")
FOLLOWUP_INDEX_FILE = "followup_index.tsv"
FOLLOWUP_INDEX_COLUMNS = ("scope", "kind", "wiki", "title", "pageid", "revid", "file", "why", "status")
FOLLOWUP_STATUSES = ("stored", "reused", "missing", "error")
FOLLOWUP_CHUNK = 500       # titles per checkpoint of followup_index.tsv
REVISION_BATCH = 20        # revisions per request when fetching by revision id: whole pages, so fewer than titles
REVISION_PAUSE = 5.0       # seconds between those requests
CITED_REPORT = "wikipedia_cited_revisions.tsv"
CITED_COLUMNS = ("wiki", "pageid", "revid", "stored_revid", "state", "cites", "tables")

# Language name, as the notes file or Wikidata's English P37 label writes it, lowercased ->
# Wikipedia codes. A code is a claim about the language, not about the wiki: whether that
# edition exists is the sitematrix's to say, so `kea` (Cape Verdean Creole) may sit here and
# surface as a gap. Decisions that are not a plain ISO 639-1 lookup are commented.
LANGUAGE_WIKIS: dict[str, tuple[str, ...]] = {
    "english": ("en",), "british english": ("en",), "american english": ("en",),
    "australian english": ("en",), "spanish": ("es",), "honduran spanish": ("es",),
    "french": ("fr",), "swiss french": ("fr",), "jersey legal french": ("fr",),
    "russian": ("ru",), "turkish": ("tr",), "romanian": ("ro",), "portuguese": ("pt",),
    "german": ("de",), "swiss standard german": ("de",), "standard high german": ("de",),
    "austrian german": ("de",), "arabic": ("ar",), "hassaniya arabic": ("ar",),
    "japanese": ("ja",), "indonesian": ("id",), "bulgarian": ("bg",), "ukrainian": ("uk",),
    # Serbo-Croatian has its own edition, `sh`, used only where the country does not say which
    # standard (COUNTRY_LANGUAGE_WIKIS); Montenegrin has no edition and `sh` is its Latin text.
    "serbo-croatian": ("sh",), "serbian": ("sr",), "croatian": ("hr",), "bosnian": ("bs",),
    "montenegrin": ("sh",),
    "italian": ("it",), "irish": ("ga",), "swedish": ("sv",), "malay": ("ms",),
    "standard malay": ("ms",), "hungarian": ("hu",), "albanian": ("sq",),
    "gheg": ("sq",), "tosk": ("sq",),                       # the two Albanian dialects; one edition
    "korean": ("ko",), "north korean standard language": ("ko",), "finnish": ("fi",),
    # Norwegian is two written standards with an edition each; place articles differ between them.
    "norwegian": ("no", "nn"), "bokmål": ("no",), "nynorsk": ("nn",),
    "polish": ("pl",), "greek": ("el",), "modern greek": ("el",), "estonian": ("et",),
    "māori": ("mi",), "maori": ("mi",), "dutch": ("nl",), "czech": ("cs",),
    "azerbaijani": ("az",), "hindi": ("hi",), "georgian": ("ka",), "lithuanian": ("lt",),
    "slovak": ("sk",), "catalan": ("ca",), "valencian": ("ca",), "danish": ("da",),
    "thai": ("th",), "amharic": ("am",), "greenlandic": ("kl",), "pashto": ("ps",),
    "persian": ("fa",), "dari": ("fa",),                    # Dari is written Persian; no edition of its own
    "latvian": ("lv",), "papiamento": ("pap",), "armenian": ("hy",), "bengali": ("bn",),
    "bangla": ("bn",), "swahili": ("sw",), "mongolian": ("mn",), "samoan": ("sm",),
    "tigrinya": ("ti",), "basque": ("eu",), "chamorro": ("ch",), "telugu": ("te",),
    "malayalam": ("ml",), "tamil": ("ta",), "nepali": ("ne",), "khmer": ("km",),
    "urdu": ("ur",), "tok pisin": ("tpi",), "turkmen": ("tk",), "uzbek": ("uz",),
    "vietnamese": ("vi",), "zulu": ("zu",), "afrikaans": ("af",), "kirundi": ("rn",),
    "mooré": ("mos",), "belarusian": ("be",), "belarussian": ("be",), "dzongkha": ("dz",),
    "setswana": ("tn",), "tswana": ("tn",), "sango": ("sg",), "inuktitut": ("iu",),
    "romansh": ("rm",),
    # Every Mandarin label is the `zh` edition, which serves both scripts; Cantonese is `zh-yue`.
    "putonghua": ("zh",), "chinese": ("zh",), "mandarin": ("zh",), "mandarin chinese": ("zh",),
    "standard chinese": ("zh",), "taiwanese mandarin": ("zh",),
    "standard taiwanese mandarin": ("zh",), "cantonese": ("zh-yue",),
    "taiwanese hokkien": ("zh-min-nan",), "hakka chinese": ("hak",), "matsu dialect": ("cdo",),
    "tibetan": ("bo",), "cook islands māori": ("rar",), "cook islands maori": ("rar",),
    "comorian": ("zdj",), "cape verdean creole": ("kea",), "boa vista creole": ("kea",),
    "santiago creole": ("kea",), "tamazight": ("zgh",), "standard moroccan tamazight": ("zgh",),
    "standard moroccan amazigh": ("zgh",),
    "standard algerian berber": ("kab",),                   # Kabyle, the Algerian Berber with an edition
    "asturian": ("ast",), "fijian": ("fj",), "fiji hindi": ("hif",), "occitan": ("oc",),
    "breton": ("br",), "corsican": ("co",), "faroese": ("fo",), "scots": ("sco",),
    "scottish gaelic": ("gd",), "welsh": ("cy",), "abkhaz": ("ab",),
    # Guernsey's and Jersey's languages are dialects of Norman, whose edition is `nrm`.
    "guernésiais": ("nrm",), "jèrriais": ("nrm",),
    "bube": ("bvb",), "guianese creole": ("gcr",), "guianan creole": ("gcr",),
    "antillean creole": ("gcf",), "haitian creole": ("ht",), "manx": ("gv",),
    "assamese": ("as",), "konkani": ("gom",), "kashmiri": ("ks",), "gujarati": ("gu",),
    "kannada": ("kn",), "marathi": ("mr",), "khasi": ("kha",), "meitei": ("mni",),
    "mizo": ("lus",), "odia": ("or",), "punjabi": ("pa",), "icelandic": ("is",),
    "hebrew": ("he",), "jamaican patois": ("jam",), "kazakh": ("kk",), "kyrgyz": ("ky",),
    "gilbertese": ("gil",), "lao": ("lo",), "sinhala": ("si",), "sinhalese": ("si",),
    "sesotho": ("st",), "sotho": ("st",), "luxembourgish": ("lb",),
    "monégasque": ("lij",),                                 # a Ligurian dialect; Ligurian's edition
    "malagasy": ("mg",), "dhivehi": ("dv",), "maldivian": ("dv",), "marshallese": ("mh",),
    "macedonian": ("mk",), "bambara": ("bm",), "maltese": ("mt",), "burmese": ("my",),
    "morisyen": ("mfe",), "chichewa": ("ny",), "chewa": ("ny",), "maore": ("swb",),
    "oshiwambo": ("ng", "kj"),                              # Ndonga and Kwanyama, both written Oshiwambo
    "hausa": ("ha",), "norfuk": ("pih",), "pitkern": ("pih",), "niuean": ("niu",),
    "nauruan": ("na",), "filipino": ("tl",), "palauan": ("pau",), "guarani": ("gn",),
    "tahitian": ("ty",), "kinyarwanda": ("rw",), "pijin": ("pis",), "krio": ("kri",),
    "somali": ("so",), "slovene": ("sl",), "swazi": ("ss",), "seychellois creole": ("crs",),
    "tajik": ("tg",), "tokelauan": ("tkl",), "tetum": ("tet",), "tongan": ("to",),
    "tuvaluan": ("tvl",), "bislama": ("bi",), "uvean": ("wls",), "wallisian": ("wls",),
    "futunan": ("fud",), "xhosa": ("xh",), "pedi": ("nso",), "northern sotho": ("nso",),
    "bemba": ("bem",), "shona": ("sn",), "afar": ("aa",), "tsonga": ("ts",), "venda": ("ve",),
    "southern ndebele": ("nr",), "northern ndebele": ("nd",), "hawaiian": ("haw",),
    "latin": ("la",), "yoruba": ("yo",), "igbo": ("ig",), "wolof": ("wo",), "fula": ("ff",),
    "oromo": ("om",), "aymara": ("ay",), "quechua": ("qu",), "northern quichua": ("qu",),
    "javanese": ("jv",), "sundanese": ("su",), "minangkabau": ("min",), "acehnese": ("ace",),
    "banjar": ("bjn",), "madurese": ("mad",), "cebuano": ("ceb",), "kurdish": ("ku",),
    "kurdish language": ("ku",), "sindhi": ("sd",), "uyghur": ("ug",), "tatar": ("tt",),
    "chechen": ("ce",), "sámi": ("se",), "west frisian": ("fy",), "friulian": ("fur",),
    "sardinian": ("sc",), "ladin": ("lld",), "galician": ("gl",), "aragonese": ("an",),
    "yiddish": ("yi",), "karakalpak": ("kaa",), "sanskrit": ("sa",), "maithili": ("mai",),
    "dioula": ("dyu",), "church slavonic": ("cu",), "kabardian": ("kbd",), "ossetian": ("os",),
    "bashkir": ("ba",), "chuvash": ("cv",), "yakut": ("sah",), "udmurt": ("udm",),
    "komi": ("kv",), "mari": ("mhr",), "hill mari": ("mrj",), "moksha": ("mdf",),
    "erzya": ("myv",), "avar": ("av",), "lezgian": ("lez",), "lak": ("lbe",), "kumyk": ("kum",),
    "ingush": ("inh",), "kalmyk": ("xal",), "buryat": ("bxr",), "tuvan": ("tyv",),
    "adyghe": ("ady",), "karachay-balkar": ("krc",), "nogai": ("nog",), "khakas": ("kjh",),
    "southern altai": ("alt",), "crimean tatar": ("crh",), "nahuatl": ("nah",),
    "yucatec maya": ("yua",), "mapudungun": ("arn",), "garifuna": ("cab",), "kaqchikel": ("cak",),
    "k’iche’": ("quc",), "cree": ("cr",), "inupiaq": ("ik",), "iñupiaq": ("ik",),
    "aleut": ("ale",), "tlingit": ("tli",), "haida": ("hai",), "yupik": ("esu",),
    "inuinnaqtun": ("ikt",), "hiri motu": ("ho",), "carolinian": ("cal",), "venezuelan": (),
    "senufo": (), "soninke": ("snk",), "songhay": ("ses",), "tamasheq": ("taq",),
    "bodo": ("bo-in",), "dogri": ("dgo",), "chhattisgarhi": ("cgg",), "santali": ("sat",),
    "meänkieli": ("fit",), "isan": ("tts",), "lanna": ("nod",), "southern thai": ("sou",),
    "northern khmer": ("kxm",), "kerinci": ("kvr",), "betawi": ("bew",), "bangka": ("mfb",),
    "lampung api": ("ljp",), "nupe": ("nup",), "kalanga": ("kck",), "tonga": ("toi",),
    "shuar": ("jiv",), "balochi": ("bal",), "pashayi": ("aee",), "harari": ("har",),
    "tumbuka": ("tum",), "kurukh": ("kru",), "haryanvi": ("bgc",), "bushi": ("buc",),
    "fiji": ("fj",), "abaza": ("abq",), "khanty": ("kca",), "mansi": ("mns",),
    "nenets": ("yrk",), "chukchi": ("ckt",), "dargwa": ("dar",), "tabasaran": ("tab",),
    # The English Wikipedia article titles that replaced a name in regions.tsv (ruled 2026-11-22 by Jens Nordmark
    # (@nordmarj)); the old names above stay, for tables written before.
    "kiribati": ("gil",), "tetun": ("tet",), "kalmyk oirat": ("xal",), "ovambo": ("ng", "kj"), "boro": ("bo-in",),
}
# Where the country decides which edition a language name means.
COUNTRY_LANGUAGE_WIKIS: dict[tuple[str, str], tuple[str, ...]] = {
    ("serbo-croatian", "HRV"): ("hr",),
    ("serbo-croatian", "SRB"): ("sr",),
    ("serbo-croatian", "BIH"): ("bs", "hr", "sr"),
    ("serbo-croatian", "MNE"): ("sr", "sh"),
    ("serbia", "KOS"): ("sr",),         # Kosovo's card reads `Albanian / Serbia`: Serbian, mistyped
    ("punjabi", "PAK"): ("pnb",),       # Pakistan writes Punjabi in Shahmukhi, the `pnb` edition
}

# Titles in a page's links that name a subdivision list, or a flag/arms article.
SUBDIVISION_WORDS = (r"(?:Administrative divisions|Subdivisions|Political divisions|Provinces|Regions|"
                     r"States|Counties|Districts|Departments|Governorates|Municipalities|Prefectures|"
                     r"Oblasts|Cantons|Parishes|Divisions|Territories|Emirates|Wilayas|Voivodeships|"
                     r"Communes|Atolls|Republics|Krais|Raions|Aimags|Dzongkhags|Zones|Regencies|"
                     r"Local councils|Islands councils|Island councils|Quarters|Circuits|Autonomous communities|"
                     r"Federal subjects|Federated states|Constituent countries|Boroughs|Rayons|Velayats|"
                     r"Mkoa|Mkhoa|Counties and municipalities)")
LIST_TITLE = re.compile(rf"^(?:List of )?(?:the )?{SUBDIVISION_WORDS} of \S|^List of .*\b{SUBDIVISION_WORDS}\b",
                        re.IGNORECASE)
FLAG_TITLE = re.compile(r"^(?:List of )?(?:Flags?|Coats? of arms|Armorials?|Emblems?|National emblem|"
                        r"Seals?|Great Seal|Heraldry)\b.*\b(?:of|in|used)\b", re.IGNORECASE)
HELP_IPA = re.compile(r"^Help:IPA(?:/.*)?$")

WHY_ENGLISH = "english"


# --- names and paths ---------------------------------------------------------------------


def site_to_wiki(site: str) -> str | None:
    """``frwiki`` -> ``fr``; ``zh_min_nanwiki`` -> ``zh-min-nan``; ``None`` for anything not a
    language edition of Wikipedia (``commonswiki``, ``enwikivoyage``)."""
    if not site.endswith("wiki") or site in NOT_WIKIPEDIA:
        return None
    if site in SITE_KEY_EXCEPTIONS:
        return SITE_KEY_EXCEPTIONS[site]
    code = site[: -len("wiki")].replace("_", "-")
    return code if WIKI_CODE.match(code) else None


def wiki_to_site(wiki: str) -> str:
    for site, code in SITE_KEY_EXCEPTIONS.items():
        if code == wiki:
            return site
    return wiki.replace("-", "_") + "wiki"


def check_wiki(wiki: str) -> str:
    """A wiki code is a directory name: letters, digits and inner hyphens only."""
    if not isinstance(wiki, str) or not WIKI_CODE.match(wiki):
        raise ValueError(f"not a Wikipedia code: {wiki!r}")
    return wiki


WIKTIONARY = "wiktionary"     # a wiki code `<lang>wiktionary` names that language's Wiktionary (src.wiktionary)


def host(wiki: str) -> str:
    """The server of a mirrored wiki: ``fr`` -> ``fr.wikipedia.org``; a Wiktionary, stored under
    ``<lang>wiktionary`` as Wikimedia's own database name spells it, -> ``<lang>.wiktionary.org``."""
    wiki = check_wiki(wiki)
    if wiki.endswith(WIKTIONARY) and len(wiki) > len(WIKTIONARY):
        return f"{wiki[: -len(WIKTIONARY)]}.wiktionary.org"
    return f"{wiki}.wikipedia.org"


def api_url(wiki: str) -> str:
    return f"https://{host(wiki)}/w/api.php"


def page_url(wiki: str, title: str) -> str:
    return f"https://{host(wiki)}/wiki/" + quote(title.replace(" ", "_"), safe="/:(),'!*")


def page_file(wiki: str, pageid) -> str:
    """The stored page's path relative to the mirror: ``<wiki>/<pageid>.json``.

    Page ids are positive integers, so the name is safe on every filesystem and survives the
    page being renamed; a title would be neither."""
    pid = int(pageid)
    if pid <= 0 or str(pid) != str(pageid).strip():
        raise ValueError(f"not a page id: {pageid!r}")
    return f"{check_wiki(wiki)}/{pid}.json"


def revision_file(wiki: str, pageid, revid) -> str:
    """Where a revision that is not the newest stored is kept: ``<wiki>/<pageid>@<revid>.json``, beside
    the page's own file."""
    rev = int(revid)
    if rev <= 0 or str(rev) != str(revid).strip():
        raise ValueError(f"not a revision id: {revid!r}")
    return page_file(wiki, pageid)[:-len(".json")] + f"@{rev}.json"


def split_languages(cell: str) -> list[str]:
    """``Romanian (written in cyrillic) / Russian`` -> ``["Romanian", "Russian"]``."""
    out = []
    for part in re.split(r"\s*[/,;]\s*", str(cell or "")):
        part = re.sub(r"\s*\([^)]*\)", "", part).strip()
        if part and part not in out:
            out.append(part)
    return out


def wikis_for_language(name: str, country: str) -> tuple[str, ...]:
    key = name.strip().lower()
    if (key, country) in COUNTRY_LANGUAGE_WIKIS:
        return COUNTRY_LANGUAGE_WIKIS[(key, country)]
    return LANGUAGE_WIKIS.get(key, ())


def is_sign_language(name: str) -> bool:
    return "sign language" in name.lower()


@dataclass(frozen=True)
class Wanted:
    wiki: str
    why: str


def native_plan(country: str, row_language: str, country_language: str, country_p37,
                parent_language: str = "") -> tuple[list[Wanted], list[str]]:
    """The native editions for one region, and the language names no edition is mapped for.

    The first evidence that names a language wins: the row's cell, the cell of the first-level
    card a second-level card lies in (``parent_language``), the country card's cell, the
    country's P37. Each wanted edition carries ``native:<language>=<wiki> (<evidence>)``.
    """
    for evidence, names in (("row language", split_languages(row_language)),
                            ("parent row language", split_languages(parent_language)),
                            ("country row language", split_languages(country_language)),
                            ("country P37", [n for n in country_p37 if n and not is_sign_language(n)])):
        if not names:
            continue
        wanted: dict[str, list[str]] = {}
        unmapped = []
        for name in names:
            wikis = wikis_for_language(name, country)
            if not wikis:
                unmapped.append(f"{name} ({evidence})")
            for wiki in wikis:
                wanted.setdefault(wiki, []).append(f"native:{name}={wiki} ({evidence})")
        return [Wanted(w, "; ".join(whys)) for w, whys in wanted.items()], unmapped
    return [], []


def merge_wanted(wanted: list[Wanted]) -> list[Wanted]:
    """One entry per edition, its reasons joined: English asked for twice is one page."""
    whys: dict[str, list[str]] = {}
    for want in wanted:
        bucket = whys.setdefault(want.wiki, [])
        for part in want.why.split("; "):
            if part not in bucket:
                bucket.append(part)
    return [Wanted(wiki, " + ".join(parts)) for wiki, parts in whys.items()]


def title_batches(titles, max_count: int = TITLE_BATCH, max_chars: int = MAX_TITLE_CHARS):
    """Titles in batches the API accepts: at most ``max_count``, and short enough as a URL."""
    batch, size = [], 0
    for title in titles:
        cost = len(quote(title)) + 3
        if batch and (len(batch) >= max_count or size + cost > max_chars):
            yield batch
            batch, size = [], 0
        batch.append(title)
        size += cost
    if batch:
        yield batch


# --- wikitext: links and pronunciation templates -----------------------------------------

LINK = re.compile(r"\[\[\s*([^\[\]|#]+?)\s*(?:#[^\[\]|]*)?(?:\|[^\[\]]*)?\]\]")
IPA_TEMPLATE = re.compile(r"\{\{\s*(IPAc-([a-z-]+)|IPA-([a-z-]+)|IPA\s*\|\s*([a-z-]+))\s*[|}]", re.IGNORECASE)


def links_in(wikitext: str) -> list[str]:
    """Every wikilink target, in order, first occurrence only; ``[[:Category:X]]`` keeps its namespace."""
    out, seen = [], set()
    for match in LINK.finditer(wikitext or ""):
        target = match.group(1).strip().lstrip(":").strip().replace("_", " ")
        target = re.sub(r"\s+", " ", target)
        if not target:
            continue
        target = target[0].upper() + target[1:]
        if target not in seen:
            seen.add(target)
            out.append(target)
    return out


def ipa_help_pages(wikitext: str, names: dict[str, str] | None = None) -> dict[str, str]:
    """``Help:IPA page -> what in the wikitext pointed to it``.

    Explicit ``[[Help:IPA/...]]`` links, and the pronunciation templates that render one:
    ``{{IPAc-en}}`` is Help:IPA/English, ``{{IPA|es|...}}`` / ``{{IPA-es|...}}`` Help:IPA/Spanish
    where ``names`` knows the code, else the bare Help:IPA. Which title the template really
    links is left to the existence check; this only says the page links one.
    """
    names = names if names is not None else ipa_language_names()
    found: dict[str, str] = {}
    for target in links_in(wikitext):
        if HELP_IPA.match(target):
            found.setdefault(target, "linked")
    for match in IPA_TEMPLATE.finditer(wikitext or ""):
        code = (match.group(2) or match.group(3) or match.group(4) or "").lower()
        language = names.get(code)
        title = f"Help:IPA/{language}" if language else "Help:IPA"
        found.setdefault(title, "{{" + match.group(1).strip() + "}}")
    return found


def bare_title(title: str) -> str:
    """``Georgia (country)`` -> ``Georgia``: a title less its disambiguator."""
    return re.sub(r"\s*\([^)]*\)$", "", str(title or "")).strip()


def linked_followups(wikitext: str, anchors, is_country: bool) -> list[tuple[str, str]]:
    """``(kind, title)`` for the links worth a later download: a flag, arms or seal article, and
    on a country page a list of its subdivisions - each only where the title names the page's own
    subject or its country (``anchors``), so a link to a neighbour's flag is not taken."""
    out = []
    for target in links_in(wikitext):
        if ":" in target or not any(a in target for a in anchors):
            continue
        if FLAG_TITLE.match(target):
            out.append(("flag-or-arms-page", target))
        elif is_country and LIST_TITLE.match(target):
            out.append(("subdivision-list", target))
    return out


def ipa_language_names() -> dict[str, str]:
    """``wiki code -> English language name`` for the IPA help titles: the first name in
    :data:`LANGUAGE_WIKIS` mapping to that single code."""
    out: dict[str, str] = {}
    for name, wikis in LANGUAGE_WIKIS.items():
        if len(wikis) == 1 and wikis[0] not in out and " " not in name:
            out[wikis[0]] = "-".join(part[:1].upper() + part[1:] for part in name.split("-"))
    out["en"] = "English"
    return out


# --- TSV files ---------------------------------------------------------------------------


@dataclass(frozen=True)
class IndexRow:
    code: str
    country: str
    item: str
    wiki: str
    title: str
    pageid: int
    revid: int
    file: str
    why: str


def _cell(value) -> str:
    return re.sub(r"[\t\r\n]+", " ", str(value if value is not None else ""))


def write_tsv(path: Path, columns, rows) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(path.suffix + ".part")
    with open(partial, "w", encoding="utf-8", newline="") as handle:
        handle.write("\t".join(columns) + "\n")
        for row in rows:
            values = [row.get(c, "") for c in columns] if isinstance(row, dict) else [getattr(row, c) for c in columns]
            handle.write("\t".join(_cell(v) for v in values) + "\n")
    partial.replace(path)
    return path


def read_tsv(path: Path) -> list[dict[str, str]]:
    path = Path(path)
    if not path.exists():
        return []
    with io.open(path, encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t", quoting=csv.QUOTE_NONE))


def write_index(path: Path, rows: list[IndexRow]) -> Path:
    return write_tsv(path, INDEX_COLUMNS, sorted(rows, key=lambda r: (r.code, r.wiki)))


def read_index(path: Path) -> list[IndexRow]:
    return [IndexRow(code=r["code"], country=r["country"], item=r["item"], wiki=r["wiki"], title=r["title"],
                     pageid=int(r["pageid"]), revid=int(r["revid"]), file=r["file"], why=r["why"])
            for r in read_tsv(path)]


# --- the network -------------------------------------------------------------------------


def _session():
    import requests

    from .wikidata import USER_AGENT

    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    return session


def api(http, url: str, params: dict, sleep=time.sleep, raise_errors: bool = True) -> dict:
    """One action-API request: ``maxlag`` set, retried when the servers say they are lagged,
    and through :func:`src.commons._get`, which backs off on 429 and 5xx."""
    from .commons import _get

    params = {**params, "format": "json", "formatversion": "2", "maxlag": str(MAXLAG)}
    for attempt in range(MAXLAG_RETRIES):
        response = _get(http, url, params=params)
        payload = response.json()
        error = payload.get("error") or {}
        if error.get("code") == "maxlag":
            header = str(response.headers.get("Retry-After", "")).strip()
            wait = min(max(float(header) if header.isdigit() else 5.0, 5.0 * (attempt + 1)), MAXLAG_WAIT_CAP)
            if attempt in (0, 5, 10, 15):
                _say(f"  lagged ({error.get('info', '')[:60]}); waiting {wait:.0f}s")
            sleep(wait)
            continue
        if error and raise_errors:
            raise RuntimeError(f"{url}: {error.get('code')}: {error.get('info', '')[:200]}")
        return payload
    raise RuntimeError(f"{url}: still lagged after {MAXLAG_RETRIES} attempts")


def open_wikipedias(http) -> set[str]:
    """Every open language edition of Wikipedia, from the sitematrix."""
    payload = api(http, META_API, {"action": "sitematrix", "smtype": "language", "smstate": "all",
                                   "smsiteprop": "url|dbname|code", "smlimit": "max"})
    out = set()
    for key, entry in payload.get("sitematrix", {}).items():
        if key == "count" or not isinstance(entry, dict):
            continue
        for site in entry.get("site", []):
            if site.get("code") == "wiki" and not site.get("closed") and not site.get("private"):
                wiki = site_to_wiki(site.get("dbname", ""))
                if wiki:
                    out.add(wiki)
    return out


def entity_sitelinks(http, items, sites=None, progress=None) -> dict[str, dict[str, str]]:
    """``item -> {site: title}`` from ``wbgetentities``, 50 ids a request."""
    items = sorted(set(items), key=lambda q: int(q[1:]))
    out: dict[str, dict[str, str]] = {}
    total = -(-len(items) // ENTITY_BATCH)
    for number, start in enumerate(range(0, len(items), ENTITY_BATCH), start=1):
        batch = items[start:start + ENTITY_BATCH]
        payload = {}
        while batch:
            params = {"action": "wbgetentities", "ids": "|".join(batch), "props": "sitelinks"}
            if sites and len(sites) <= SITEFILTER_LIMIT:     # more than the API takes: ask for all
                params["sitefilter"] = "|".join(sorted(sites))
            payload = api(http, WIKIDATA_API, params, raise_errors=False)
            error = payload.get("error") or {}
            if not error:
                break
            # One deleted id fails the whole batch; drop the id it names and ask again.
            bad = error.get("id") or next(iter(re.findall(r"Q\d+", error.get("info", ""))), None)
            if error.get("code") != "no-such-entity" or bad not in batch:
                raise RuntimeError(f"wbgetentities: {error.get('code')}: {error.get('info', '')[:200]}")
            batch = [q for q in batch if q != bad]
            time.sleep(PAUSE_SECONDS)
        for qid, entity in (payload.get("entities") or {}).items():
            if "missing" in entity:
                continue
            links = entity.get("sitelinks") or {}
            out[qid] = {site: link.get("title", "") for site, link in links.items()}
            # A redirected item answers under its target id; keep the id that was asked for.
            if entity.get("id") and entity["id"] != qid:
                out[entity["id"]] = out[qid]
        if progress:
            progress(number, total)
        time.sleep(PAUSE_SECONDS)
    return out


def page_info(http, wiki: str, titles) -> dict[str, dict]:
    """``requested title -> {title, pageid, lastrevid, redirected_from}``, or ``{missing: True}``."""
    out: dict[str, dict] = {}
    for batch in title_batches(list(dict.fromkeys(titles))):
        payload = api(http, api_url(wiki), {"action": "query", "prop": "info", "redirects": "1",
                                            "titles": "|".join(batch)})
        query = payload.get("query", {})
        normalized = {n["from"]: n["to"] for n in query.get("normalized", [])}
        redirects = {r["from"]: r["to"] for r in query.get("redirects", [])}
        pages = {p.get("title"): p for p in query.get("pages", [])}
        for title in batch:
            name = normalized.get(title, title)
            target = redirects.get(name, name)
            page = pages.get(target) or {}
            if not page or page.get("missing") or page.get("invalid") or "pageid" not in page:
                out[title] = {"missing": True, "title": target}
            else:
                out[title] = {"title": page["title"], "pageid": int(page["pageid"]),
                              "lastrevid": int(page.get("lastrevid", 0)),
                              "redirected_from": name if target != name else ""}
        time.sleep(PAUSE_SECONDS)
    return out


def page_contents(http, wiki: str, pageids) -> dict[int, dict]:
    """``pageid -> {title, revid, timestamp, wikitext}``: the current revision's wikitext. A page whose text the
    answer leaves out is absent, never an empty page: it could replace the text held of that very revision.

    Batched by 50 page ids; a batch too large for one response comes back in parts, joined by
    following ``continue``."""
    out: dict[int, dict] = {}
    ids = sorted(set(int(p) for p in pageids))
    for start in range(0, len(ids), TITLE_BATCH):
        batch = ids[start:start + TITLE_BATCH]
        params = {"action": "query", "prop": "revisions", "rvprop": "ids|timestamp|content",
                  "rvslots": "main", "pageids": "|".join(str(p) for p in batch)}
        cont: dict = {}
        while True:
            payload = api(http, api_url(wiki), {**params, **cont})
            for page in payload.get("query", {}).get("pages", []):
                revisions = page.get("revisions") or []
                if not revisions:
                    continue
                rev = revisions[0]
                slot = (rev.get("slots") or {}).get("main") or {}
                if "content" not in slot:
                    continue
                out[int(page["pageid"])] = {"title": page["title"], "revid": int(rev["revid"]),
                                            "timestamp": rev.get("timestamp", ""),
                                            "wikitext": slot["content"]}
            time.sleep(PAUSE_SECONDS)
            if "continue" not in payload:
                break
            cont = payload["continue"]
    return out


def sparql(http, query: str) -> list[dict]:
    from .commons import _get
    from .wikidata import ENDPOINT

    response = _get(http, ENDPOINT, params={"query": query, "format": "json"},
                    accept="application/sparql-results+json")
    return response.json()["results"]["bindings"]


RELATIONS_QUERY = """
SELECT ?item ?prop ?value WHERE {
  VALUES ?item { %s }
  {
    ?item p:P36 ?st . ?st ps:P36 ?value ; wikibase:rank ?rank .
    FILTER(?rank != wikibase:DeprecatedRank) FILTER NOT EXISTS { ?st pq:P582 ?end }
    BIND("P36" AS ?prop)
  } UNION { ?item wdt:P163 ?value . BIND("P163" AS ?prop) }
    UNION { ?item wdt:P237 ?value . BIND("P237" AS ?prop) }
    UNION { ?item wdt:P31 ?value . BIND("P31" AS ?prop) }
}
"""

TYPES_QUERY = """
SELECT ?type ?country WHERE {
  VALUES ?type { %s }
  ?type wdt:P17|wdt:P1001 ?country .
}
"""

LISTS_QUERY = """
SELECT ?type ?list ?country WHERE {
  VALUES ?type { %s }
  ?list wdt:P360 ?type .
  OPTIONAL { ?list wdt:P17|wdt:P1001 ?country }
}
"""


def relations(http, items) -> dict[str, dict[str, list[str]]]:
    """``item -> {P36: [capital items], P163: [flag items], P237: [arms items], P31: [types]}``."""
    out: dict[str, dict[str, list[str]]] = collections.defaultdict(lambda: collections.defaultdict(list))
    items = sorted(set(items))
    for start in range(0, len(items), SPARQL_BATCH):
        body = RELATIONS_QUERY % " ".join(f"wd:{q}" for q in items[start:start + SPARQL_BATCH])
        for row in sparql(http, body):
            value = row["value"]["value"].rsplit("/", 1)[-1]
            if not re.match(r"^Q\d+$", value):
                continue
            item = row["item"]["value"].rsplit("/", 1)[-1]
            bucket = out[item][row["prop"]["value"]]
            if value not in bucket:
                bucket.append(value)
        time.sleep(PAUSE_SECONDS)
    return out


def _qid(binding) -> str:
    return binding["value"].rsplit("/", 1)[-1]


def type_countries(http, types) -> dict[str, set[str]]:
    """``type item -> the country items it names (P17 country, P1001 applies to jurisdiction)``."""
    out: dict[str, set[str]] = collections.defaultdict(set)
    types = sorted(set(types))
    for start in range(0, len(types), SPARQL_BATCH):
        for row in sparql(http, TYPES_QUERY % " ".join(f"wd:{q}" for q in types[start:start + SPARQL_BATCH])):
            out[_qid(row["type"])].add(_qid(row["country"]))
        time.sleep(PAUSE_SECONDS)
    return out


def list_items(http, types) -> dict[str, dict[str, set[str]]]:
    """``type item -> {list item: the country items the list names}`` for lists of it (P360)."""
    out: dict[str, dict[str, set[str]]] = collections.defaultdict(lambda: collections.defaultdict(set))
    types = sorted(set(types))
    for start in range(0, len(types), SPARQL_BATCH):
        for row in sparql(http, LISTS_QUERY % " ".join(f"wd:{q}" for q in types[start:start + SPARQL_BATCH])):
            countries = out[_qid(row["type"])][_qid(row["list"])]
            if "country" in row:
                countries.add(_qid(row["country"]))
        time.sleep(PAUSE_SECONDS)
    return out


def own_tier(types_by_country: dict[str, set[str]], countries_of_type: dict[str, set[str]],
             country_items: dict[str, str]) -> dict[str, set[str]]:
    """``country -> the P31 types of its regions that name that country``.

    "county of Ireland" names Ireland (P17) and is Ireland's tier; "peninsula" or "first-level
    administrative division" names no country and is nobody's list, however many regions carry it."""
    out: dict[str, set[str]] = {}
    for country, types in types_by_country.items():
        item = country_items.get(country)
        own = {t for t in types if item and item in countries_of_type.get(t, set())}
        if own:
            out[country] = own
    return out


# --- which regions -----------------------------------------------------------------------


def live_codes(config_path: Path | None = Path("config.toml")) -> list[str]:
    """Every level-0 code, and every level-1 code of each country's configured source."""
    from .boundaries import BoundaryStore
    from .config import RunConfig

    cfg = RunConfig.load(config_path if config_path and Path(config_path).exists() else None)
    store = BoundaryStore.from_config(cfg, allow_download=False)
    codes: list[str] = []
    for iso3 in sorted(store.level0_codes()):
        codes.append(iso3)
        if iso3 in store.no_subdivisions:
            continue
        try:
            codes += [c.value for c in store.adm1_codes(iso3, store.subdivision_source(iso3))]
        except (LookupError, RuntimeError, FileNotFoundError):
            continue
    return codes


def row_languages(notes_file: Path) -> dict[str, str]:
    from . import notedata

    header, rows = notedata.read_table(notes_file)
    if "language" not in header:
        return {}
    column = header.index("language")
    return {row[0]: row[column].strip() for row in rows
            if row and len(row) > column and row[column].strip() and row[column].strip() != notedata.SENTINEL}


def parent_cards() -> dict[str, str]:
    """``second-level card -> the first-level card it lies in``, from ``second_level_units.tsv``."""
    from . import secondlevel

    return {code: unit.parent for code, unit in secondlevel.units().items()}


# --- the pull ----------------------------------------------------------------------------


def planned_file(name: str, planned) -> str:
    """A store file's name in a run for planned units (`src/planned.py`): ``planned_index.tsv`` beside
    ``index.tsv``, so that no reader of the cards' files meets a unit that is no card. The pages themselves are
    stored where a card's are, by wiki and page id, and are found there when the unit gets its card."""
    return name if planned is None else f"planned_{name}"


def _say(text: str) -> None:
    print(text.encode("ascii", "replace").decode("ascii"), flush=True)


def pull(dest: Path = DEST, refresh: bool = False, only: set[str] | None = None,
         reports_dir: Path = Path("reports"), notes_file: Path = datasets.resolve("assets/notes/regions.tsv"),
         followups: bool = True, planned=None, unanswered: set[str] = frozenset()) -> int:
    """Store the English and native pages of the live regions; with ``planned`` (units of
    `second_level_planned.tsv`, each with an item), of those units instead, indexed under each unit's key in the
    ``planned_*`` files and leaving the cards' files as they stand. A planned unit has no row of its own, so its
    native editions are those of the first-level card it lies in, else its country's.

    The run writes from the Wikidata report in ``reports_dir`` and refuses, writing nothing, when the report is
    missing or empty, or when ``only`` reaches a region the report holds no record for (one the report or the store's
    gaps already give as unanswered excepted): the rows of a region left out of the report would leave the store with
    it. A run on every region is refused for those the store holds pages of.

    ``unanswered`` names regions the report was just refreshed for and Wikidata did not answer (a new card whose unit
    has no item, as Niue's Alofi North and Alofi South): a narrowed pull cannot otherwise tell them from a stale
    report, and so could never store a new card that has no item. They are excepted as the store's no-record gaps are,
    and written as such gaps, as a full pull writes them; a region the report does hold a record for is refused."""
    from . import wikidata
    from .notedata import country_of

    index_file, sitelinks_file, gaps_file, followups_file = (
        planned_file(n, planned) for n in (INDEX_FILE, SITELINKS_FILE, GAPS_FILE, FOLLOWUPS_FILE))
    countries = None if planned is None else {u.key: u.country for u in planned}
    if countries is not None:
        country_of = lambda code: countries.get(code, code)     # noqa: E731 - a key names no country itself
    partial = bool(only) or planned is not None     # every row the run does not ask for is kept
    # ... but a planned unit's rows under another key (its item, until the table gave its code) leave with this run.
    rekeyed = set() if planned is None else {u.item for u in planned}

    started = time.time()
    dest = Path(dest)
    records = {r.code: r for r in wikidata.require_report(reports_dir)}

    _say("deriving the live regions...")
    codes = live_codes() if planned is None else [u.key for u in planned]
    if only and planned is None:
        codes = [c for c in codes if c in only or country_of(c) in only]
        answered = sorted(c for c in unanswered if c in records)
        if answered:
            raise ValueError(f"named as unanswered, but the report holds a record for: {' '.join(answered)}")
        unanswered = set(unanswered) | {g["code"] for g in read_tsv(dest / gaps_file)
                                        if g["reason"] == NO_RECORD_REASON}
        wikidata.require_codes(reports_dir, records, [c for c in codes if c not in unanswered])
    elif planned is None:
        stored = {row.code for row in read_index(dest / index_file)}
        wikidata.require_codes(reports_dir, records, [c for c in codes if c in stored and c not in unanswered])
    _say(f"  {len(codes)} regions")
    dest.mkdir(parents=True, exist_ok=True)
    today = dt.date.today().isoformat()
    http = _session()
    languages = row_languages(notes_file)
    parents = parent_cards() if planned is None else {u.key: u.parent for u in planned}

    gaps: list[dict] = []
    region_item: dict[str, str] = {}
    planned_items = {} if planned is None else {u.key: (u.item,) for u in planned}
    for code in codes:
        items = planned_items[code] if planned is not None else records[code].item if code in records else ()
        if not items:
            gaps.append({"code": code, "country": country_of(code), "item": "", "wiki": "",
                         "reason": NO_RECORD_REASON if code not in records
                         else "no item: the Wikidata record names none"})
        elif len(items) > 1:
            gaps.append({"code": code, "country": country_of(code), "item": " ".join(items), "wiki": "",
                         "reason": f"several items: the code join is ambiguous ({' '.join(items)}); not guessed"})
        else:
            region_item[code] = items[0]

    # Sitelinks, cached in sitelinks.tsv: a resumed pull does not ask Wikidata again.
    cached: dict[str, dict[str, str]] = collections.defaultdict(dict)
    if not refresh:
        for row in read_tsv(dest / sitelinks_file):
            cached[row["item"]][row["site"]] = row["title"]
    missing_items = sorted({q for q in region_item.values() if q not in cached})
    if missing_items:
        _say(f"sitelinks for {len(missing_items)} items from Wikidata...")
        fetched = entity_sitelinks(http, missing_items,
                                   progress=lambda n, t: _say(f"  wbgetentities {n}/{t}") if n % 10 == 0 or n == t else None)
        for q, links in fetched.items():
            cached[q] = links
    sitelink_rows = [{"code": code, "item": q, "site": site, "wiki": site_to_wiki(site) or "", "title": title}
                     for code, q in sorted(region_item.items()) for site, title in sorted(cached.get(q, {}).items())]
    old_sitelinks = [r for r in read_tsv(dest / sitelinks_file)
                     if r["code"] not in set(codes) and r["item"] not in rekeyed] if partial else []
    write_tsv(dest / sitelinks_file, SITELINK_COLUMNS, old_sitelinks + sitelink_rows)

    _say("reading the sitematrix...")
    editions = open_wikipedias(http)
    _say(f"  {len(editions)} open Wikipedias")

    # The plan: (code, wiki) -> title, why.
    plan: dict[tuple[str, str], dict] = {}
    for code, q in sorted(region_item.items()):
        country = country_of(code)
        links = {site_to_wiki(s): t for s, t in cached.get(q, {}).items() if site_to_wiki(s)}
        country_p37 = records[country].language if country in records else ()
        wanted, unmapped = native_plan(country, languages.get(code, ""),
                                       languages.get(country, "") if code != country else "", country_p37,
                                       parent_language=languages.get(parents.get(code, ""), ""))
        if unmapped:
            gaps.append({"code": code, "country": country, "item": q, "wiki": "",
                         "reason": "no Wikipedia edition mapped for language: " + ", ".join(unmapped)})
        for want in merge_wanted([Wanted("en", WHY_ENGLISH)] + wanted):
            if want.wiki not in editions:
                gaps.append({"code": code, "country": country, "item": q, "wiki": want.wiki,
                             "reason": f"no open Wikipedia edition `{want.wiki}` ({want.why})"})
            elif want.wiki not in links:
                gaps.append({"code": code, "country": country, "item": q, "wiki": want.wiki,
                             "reason": f"no sitelink in {wiki_to_site(want.wiki)} ({want.why})"})
            else:
                plan[(code, want.wiki)] = {"code": code, "country": country, "item": q, "wiki": want.wiki,
                                           "title": links[want.wiki], "why": want.why}

    by_wiki: dict[str, list[dict]] = collections.defaultdict(list)
    for entry in plan.values():
        by_wiki[entry["wiki"]].append(entry)
    _say(f"plan: {len(plan)} pages over {len(by_wiki)} wikis "
         f"({len(by_wiki.get('en', []))} English); {len(gaps)} gaps so far")

    previous = {} if refresh else {(r.code, r.wiki): r for r in read_index(dest / index_file)}
    kept_rows = [r for r in read_index(dest / index_file)
                 if r.code not in set(codes) and r.item not in rekeyed] if partial else []
    index_rows: list[IndexRow] = []
    order = sorted(by_wiki, key=lambda w: (w != "en", -len(by_wiki[w]), w))
    downloaded = skipped = 0
    for number, wiki in enumerate(order, start=1):
        entries = by_wiki[wiki]
        try:
            info = page_info(http, wiki, [e["title"] for e in entries])
        except Exception as exc:     # a whole wiki failing is a gap per page, not the end of the pull
            for e in entries:
                gaps.append({**{k: e[k] for k in ("code", "country", "item", "wiki")},
                             "reason": f"fetch error: page info: {str(exc)[:160]}"})
            continue
        need: set[int] = set()
        for e in entries:
            found = info.get(e["title"], {"missing": True})
            if found.get("missing"):
                gaps.append({**{k: e[k] for k in ("code", "country", "item", "wiki")},
                             "reason": f"fetch error: the sitelinked page `{e['title']}` does not exist"})
                continue
            e.update(pageid=found["pageid"], revid=found["lastrevid"], resolved=found["title"],
                     redirected_from=found["redirected_from"])
            path = dest / page_file(wiki, found["pageid"])
            stored = _stored_revid(path)
            if refresh or stored != found["lastrevid"]:
                need.add(found["pageid"])
        contents: dict[int, dict] = {}
        if need:
            try:
                contents = page_contents(http, wiki, need)
            except Exception as exc:
                _say(f"  {wiki}: content fetch failed: {str(exc)[:160]}")
        for pid, page in contents.items():
            redirected = next((e["redirected_from"] for e in entries if e.get("pageid") == pid and e["redirected_from"]), "")
            _store_page(dest, wiki, pid, page, redirected, today)
            downloaded += 1
        for e in entries:
            if "pageid" not in e:
                continue
            path = dest / page_file(wiki, e["pageid"])
            revid = _stored_revid(path)
            if revid is None:
                gaps.append({**{k: e[k] for k in ("code", "country", "item", "wiki")},
                             "reason": f"fetch error: no content returned for `{e['title']}`; rerun --pull to resume"})
                continue
            if e["pageid"] not in contents:
                skipped += 1
            index_rows.append(IndexRow(code=e["code"], country=e["country"], item=e["item"], wiki=wiki,
                                       title=_stored_title(path) or e["resolved"], pageid=e["pageid"], revid=revid,
                                       file=page_file(wiki, e["pageid"]), why=e["why"]))
        if number % 10 == 0 or wiki == "en" or number == len(order):
            # Checkpoint: rows for the editions not yet reached are carried from the last index,
            # so an interrupted pull leaves an index no emptier than it found.
            pending = set(order[number:])
            write_index(dest / index_file, kept_rows + index_rows
                        + [r for k, r in previous.items() if r.wiki in pending and k in plan])
            _say(f"  [{number}/{len(order)}] {wiki}: {len(entries)} pages, {len(need)} downloaded; "
                 f"{downloaded} downloaded, {skipped} unchanged so far ({time.time() - started:.0f}s)")

    write_index(dest / index_file, kept_rows + index_rows)
    old_gaps = [g for g in read_tsv(dest / gaps_file)
                if g["code"] not in set(codes) and g["item"] not in rekeyed] if partial else []
    write_tsv(dest / gaps_file, GAP_COLUMNS, old_gaps + sorted(gaps, key=lambda g: (g["code"], g["wiki"], g["reason"])))
    if planned is None:
        write_languages(dest / LANGUAGES_FILE, editions)
    _say(f"stored {len(index_rows)} index rows ({downloaded} downloaded, {skipped} unchanged); "
         f"{len(gaps)} gaps; {time.time() - started:.0f}s")

    if followups:
        if planned is not None:
            rows = planned_followups(http, dest, index_rows, records, countries)
        else:
            rows = build_followups(http, dest, kept_rows + index_rows, records, languages, editions)
            write_tsv(dest / followups_file, FOLLOWUP_COLUMNS, keep_country_rows(dest, rows))
        _say(f"followups: {len(rows)} rows ({time.time() - started:.0f}s)")
    return 0


def _stored(path: Path) -> dict | None:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _stored_revid(path: Path) -> int | None:
    record = _stored(path)
    return int(record["revid"]) if record and "revid" in record else None


def _stored_title(path: Path) -> str:
    record = _stored(path)
    return record.get("title", "") if record else ""


def write_languages(path: Path, editions: set[str]) -> Path:
    """The language-name -> edition table this pull used, with whether each edition is open."""
    rows = []
    for name, wikis in sorted(LANGUAGE_WIKIS.items()):
        rows.append({"language": name, "country": "", "wikis": " ".join(wikis),
                     "open": " ".join("yes" if w in editions else "no" for w in wikis)})
    for (name, country), wikis in sorted(COUNTRY_LANGUAGE_WIKIS.items()):
        rows.append({"language": name, "country": country, "wikis": " ".join(wikis),
                     "open": " ".join("yes" if w in editions else "no" for w in wikis)})
    return write_tsv(path, ("language", "country", "wikis", "open"), rows)


# --- followups ---------------------------------------------------------------------------


def build_followups(http, dest: Path, index_rows: list[IndexRow], records, languages, editions,
                    countries: dict[str, str] | None = None) -> list[dict]:
    """Further pages worth storing later, deduplicated on (kind, wiki, title).

    ``countries`` (``key -> ISO3``) is given for planned units, whose keys name no country themselves and whose
    index holds no country row: the country's item is then read from ``records``."""
    from .notedata import country_of

    if countries is not None:
        country_of = lambda code: countries.get(code, code)     # noqa: E731

    stored = {(r.wiki, r.title) for r in index_rows}
    wikis_of: dict[str, set[str]] = collections.defaultdict(set)     # code -> editions stored for it
    item_of: dict[str, str] = {}
    for r in index_rows:
        wikis_of[r.code].add(r.wiki)
        item_of[r.code] = r.item
    found: dict[tuple[str, str, str], dict] = {}

    def add(scope, kind, wiki, title, exists, why):
        if not title or (wiki, title) in stored:
            return
        key = (kind, wiki, title)
        entry = found.setdefault(key, {"scope": [], "kind": kind, "wiki": wiki, "title": title,
                                       "exists": exists, "why": []})
        if scope not in entry["scope"]:
            entry["scope"].append(scope)
        if why not in entry["why"]:
            entry["why"].append(why)
        if exists == "yes":
            entry["exists"] = "yes"

    # 1. From Wikidata: capitals (P36), flag (P163) and arms (P237) articles, and the lists of
    #    each country's subdivision type (P31 of its regions, P360 of a list item).
    _say("followups: relations from Wikidata...")
    rel = relations(http, set(item_of.values()))
    types_by_country: dict[str, set[str]] = collections.defaultdict(set)
    for code, q in item_of.items():
        if code != country_of(code):
            types_by_country[country_of(code)].update(rel.get(q, {}).get("P31", []))
    country_items = {c: q for c, q in item_of.items() if c == country_of(c)}
    for c in sorted(set((countries or {}).values())):
        if c in records and len(records[c].item) == 1:
            country_items.setdefault(c, records[c].item[0])
    all_types = {t for ts in types_by_country.values() for t in ts}
    tiers = own_tier(types_by_country, type_countries(http, all_types), country_items)
    lists = list_items(http, {t for ts in tiers.values() for t in ts})
    related: dict[str, list[tuple[str, str, str]]] = collections.defaultdict(list)   # item -> (scope, kind, why)
    for code, q in item_of.items():
        for prop, kind, what in (("P36", "capital", "capital (P36)"), ("P163", "flag", "flag (P163)"),
                                 ("P237", "coat-of-arms", "coat of arms (P237)")):
            for value in rel.get(q, {}).get(prop, []):
                related[value].append((code, kind, f"{what} of {q}"))
    for country, types in tiers.items():
        for t in sorted(types):
            related[t].append((country, "subdivision-list",
                               f"{t}, the P31 type of {country}'s regions, names {country_items[country]} (P17/P1001)"))
            for lst, named in sorted(lists.get(t, {}).items()):
                if not named or country_items[country] in named:
                    related[lst].append((country, "subdivision-list",
                                         f"list item {lst}, a list of {t} (P360)"
                                         + ("" if named else "; the list names no country")))
    sites = {wiki_to_site(w) for ws in wikis_of.values() for w in ws}
    _say(f"followups: sitelinks for {len(related)} related items...")
    links = entity_sitelinks(http, related, sites=sites,
                             progress=lambda n, t: _say(f"  wbgetentities {n}/{t}") if n % 20 == 0 or n == t else None)
    for q, uses in related.items():
        titles = {site_to_wiki(s): t for s, t in links.get(q, {}).items() if site_to_wiki(s)}
        for scope, kind, why in uses:
            for wiki in sorted(wikis_of.get(scope, set()) | {"en"}):
                if wiki in titles:
                    add(scope, kind, wiki, titles[wiki], "yes", f"sitelink of {q}: {why}")

    # 2. From the stored English pages: titles they link that name a subdivision list or a flag,
    #    arms or seal article, and the pronunciation help pages they link.
    _say("followups: links in the stored English pages...")
    check: dict[str, list[tuple[str, str, str]]] = collections.defaultdict(list)
    names = ipa_language_names()
    country_title = {r.code: r.title for r in index_rows if r.wiki == "en" and r.code == country_of(r.code)}
    for r in index_rows:
        if r.wiki != "en":
            continue
        record = _stored(dest / r.file) or {}
        text = record.get("wikitext", "")
        is_country = r.code == country_of(r.code)
        anchors = {a for a in (bare_title(r.title), bare_title(country_title.get(country_of(r.code), ""))) if a}
        for kind, target in linked_followups(text, anchors, is_country):
            check[target].append((r.code, kind, f"linked from en:{r.title}"))
        for title, via in ipa_help_pages(text, names).items():
            check[title].append((r.code, "pronunciation-help", f"{via} in en:{r.title}"))
    _say(f"followups: existence of {len(check)} linked English titles...")
    info = page_info(http, "en", sorted(check))
    for title, uses in check.items():
        got = info.get(title, {})
        exists = "unknown" if not got else ("no" if got.get("missing") else "yes")
        resolved = got.get("title", title)
        suffix = f"; redirects to `{resolved}`" if exists == "yes" and got.get("redirected_from") else ""
        for scope, kind, why in uses:
            add(scope, kind, "en", title, exists, why + suffix)

    rows = []
    for entry in found.values():
        rows.append({"scope": " ".join(sorted(entry["scope"])) if len(entry["scope"]) <= 20
                     else " ".join(sorted(entry["scope"])[:20]) + f" (+{len(entry['scope']) - 20} more)",
                     "kind": entry["kind"], "wiki": entry["wiki"], "title": entry["title"],
                     "exists": entry["exists"], "why": " | ".join(entry["why"][:5])
                     + (f" | (+{len(entry['why']) - 5} more)" if len(entry["why"]) > 5 else "")})
    return sorted(rows, key=lambda r: (r["kind"], r["scope"], r["wiki"], r["title"]))


def planned_followups(http, dest: Path, index_rows: list[IndexRow], records, countries: dict[str, str]) -> list[dict]:
    """``planned_followups.tsv`` rewritten for the planned units of ``countries`` (``key -> ISO3``), from their
    index rows: the rows of every other unit stay as they stood, so one nation's run moves no other's."""
    path = Path(dest) / planned_file(FOLLOWUPS_FILE, countries)
    mine = set(countries) | set(countries.values())
    kept = [r for r in read_tsv(path) if not mine & set(r["scope"].split())]
    rows = build_followups(http, dest, [r for r in index_rows if r.code in countries], records, None, None,
                           countries=countries)
    write_tsv(path, FOLLOWUP_COLUMNS,
              sorted(kept + rows, key=lambda r: (r["kind"], r["scope"], r["wiki"], r["title"])))
    return rows


# --- fetching the followups --------------------------------------------------------------


def followup_targets(rows, kind: str) -> list[dict]:
    """The ``followups.tsv`` rows of ``kind`` whose page exists, one per (wiki, title), in file order.

    A row whose wiki is not a plain edition code is left out rather than fetched: the code is
    a directory name."""
    out, seen = [], set()
    for row in rows:
        if row.get("kind") != kind or row.get("exists") != "yes" or not row.get("title"):
            continue
        if not WIKI_CODE.match(row.get("wiki", "")):
            continue
        key = (row["wiki"], row["title"])
        if key in seen:
            continue
        seen.add(key)
        out.append({c: row.get(c, "") for c in FOLLOWUP_COLUMNS})
    return out


def in_scope(scope: str, only) -> bool:
    """Does a followup row's scope name one of ``only`` - a card's code, or its country's ISO3? No ``only`` is all."""
    from .notedata import country_of

    return not only or any(code in only or country_of(code) in only for code in scope.split())


def followup_action(previous: dict | None, file: str, stored_revid: int | None, current_revid: int,
                    refresh: bool) -> tuple[bool, str]:
    """``(download, status)`` for one followup page whose current revision is ``current_revid``.

    Downloaded (``stored``) when refreshing or when nothing is stored at that revision. Otherwise
    the file is used as it is: ``stored`` if an earlier followup fetch wrote it at this revision,
    ``reused`` if it was already there - a capital that is also a region, or another followup."""
    if refresh or stored_revid != current_revid:
        return True, "stored"
    if (previous and previous.get("status") == "stored" and previous.get("file") == file
            and str(previous.get("revid")) == str(current_revid)):
        return False, "stored"
    return False, "reused"


def followup_index_row(target: dict, status: str, pageid="", revid="", file="") -> dict:
    if status not in FOLLOWUP_STATUSES:
        raise ValueError(f"not a followup status: {status!r}")
    return {"scope": target["scope"], "kind": target["kind"], "wiki": target["wiki"], "title": target["title"],
            "pageid": pageid, "revid": revid, "file": file, "why": target["why"], "status": status}


def merge_followup_index(previous: list[dict], kind: str, done: list[dict], pending: set[tuple[str, str]]) -> list[dict]:
    """The index to write: every other kind's rows as they were, this kind's rows fetched so far,
    and the previous rows of this kind still waiting their turn (``pending`` (wiki, title)), so an
    interrupted fetch leaves an index no emptier than it found. A row of this kind that is neither
    is dropped - its followup is gone."""
    fetched = {(r["wiki"], r["title"]) for r in done}
    rows = [r for r in previous if r.get("kind") != kind]
    rows += done
    rows += [r for r in previous if r.get("kind") == kind and (r["wiki"], r["title"]) in pending
             and (r["wiki"], r["title"]) not in fetched]
    return sorted(rows, key=lambda r: (r["kind"], r["scope"], r["wiki"], r["title"]))


#: ``fetched_by`` of a record that was asked for by its revision id, not pulled as a page's newest revision.
BY_REVISION = "revision"


def _page_record(wiki: str, pid: int, page: dict, redirected_from: str, today: str, fetched_by: str = "") -> dict:
    """A stored page's record. One fetched back by its revision id carries ``fetched_by: "revision"``: its
    ``title`` and ``url`` are the page's on the day it was fetched, since a revision does not record the title
    its page then had, and its ``redirected_from`` is empty because no title was asked for."""
    record = {"wiki": wiki, "title": page["title"], "pageid": pid, "revid": page["revid"],
              "timestamp": page["timestamp"], "fetched": today, "url": page_url(wiki, page["title"]),
              "redirected_from": redirected_from, "wikitext": page["wikitext"]}
    if fetched_by:
        record["fetched_by"] = fetched_by
    return record


def _write_record(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".json.part")
    partial.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    partial.replace(path)


def keep_replaced(dest: Path, wiki: str, pid: int, revid) -> Path | None:
    """Before a page's file is replaced by revision ``revid``: keep the stored revision, if it is another one,
    as ``<wiki>/<pageid>@<its revid>.json``, byte for byte. Returns the kept file, or ``None`` when nothing is
    stored, the stored revision is ``revid`` itself, or that revision is already kept; a kept file that cannot be
    read keeps nothing and is written again."""
    path = Path(dest) / page_file(wiki, pid)
    held = _stored_revid(path)
    if held is None or held == int(revid):
        return None
    kept = Path(dest) / revision_file(wiki, pid, held)
    if _stored_revid(kept) == held:
        return None
    partial = kept.with_suffix(".json.part")
    partial.write_bytes(path.read_bytes())
    partial.replace(kept)
    return kept


def _store_page(dest: Path, wiki: str, pid: int, page: dict, redirected_from: str, today: str) -> None:
    keep_replaced(dest, wiki, pid, page["revid"])
    _write_record(Path(dest) / page_file(wiki, pid), _page_record(wiki, pid, page, redirected_from, today))


def fetch_followups(kind: str, dest: Path = DEST, refresh: bool = False, chunk: int = FOLLOWUP_CHUNK,
                    only: set[str] | None = None, planned: set[str] | None = None) -> dict:
    """Store every existing followup page of ``kind`` as region pages are stored, and index it in
    ``followup_index.tsv``. ``followups.tsv`` and the region files beside it are only read.

    With ``only`` (codes or ISO3), just the pages whose scope names one of them are asked for; every other row
    of the index stays as it stood, so no other card's stored revision moves. A page one of them shares with
    another card (a capital of two units) is theirs too, and is downloaded again if its revision has moved.

    With ``planned`` (the keys of planned units and their countries' ISO3), the pages of
    ``planned_followups.tsv`` whose scope names one of them, indexed in ``planned_followup_index.tsv``; the
    cards' two files are not read. The pages are stored where a card's are."""
    started = time.time()
    dest = Path(dest)
    today = dt.date.today().isoformat()
    followups_file = planned_file(FOLLOWUPS_FILE, planned)
    followup_index_file = planned_file(FOLLOWUP_INDEX_FILE, planned)
    if planned is not None:
        only = set(planned)
        targets = [t for t in followup_targets(read_tsv(dest / followups_file), kind) if only & set(t["scope"].split())]
    else:
        targets = [t for t in followup_targets(read_tsv(dest / followups_file), kind) if in_scope(t["scope"], only)]
    if not targets:
        _say(f"no `{kind}` rows with exists=yes in {dest / followups_file}" + (" for the codes named" if only else ""))
        return {}
    previous_rows = read_tsv(dest / followup_index_file)
    previous = {(r["wiki"], r["title"]): r for r in previous_rows if r.get("kind") == kind}
    by_wiki: dict[str, list[dict]] = collections.defaultdict(list)
    for t in targets:
        by_wiki[t["wiki"]].append(t)
    order = sorted(by_wiki, key=lambda w: (w != "en", -len(by_wiki[w]), w))
    pending = {(t["wiki"], t["title"]) for t in targets}
    if only:                # a limited fetch drops nothing: the rows it does not ask for wait as they stood
        pending |= set(previous)
    _say(f"{kind}: {len(targets)} pages over {len(order)} wikis ({len(by_wiki.get('en', []))} English)")

    http = _session()
    done: list[dict] = []
    counts: collections.Counter = collections.Counter()
    for number, wiki in enumerate(order, start=1):
        entries = by_wiki[wiki]
        for start in range(0, len(entries), chunk):
            part = entries[start:start + chunk]
            try:
                info = page_info(http, wiki, [e["title"] for e in part])
            except Exception as exc:
                _say(f"  {wiki}: page info failed: {str(exc)[:160]}")
                info = None
            need: dict[int, str] = {}           # pageid -> the redirect a request followed to it
            plan: list[tuple[dict, dict | None, bool, str]] = []
            for e in part:
                found = None if info is None else info.get(e["title"], {"missing": True})
                if found is None or found.get("missing"):
                    plan.append((e, found, False, "error" if found is None else "missing"))
                    continue
                file = page_file(wiki, found["pageid"])
                download, status_ = followup_action(previous.get((wiki, e["title"])), file,
                                                    _stored_revid(dest / file), found["lastrevid"], refresh)
                if download and (found["pageid"] not in need or not need[found["pageid"]]):
                    need[found["pageid"]] = found["redirected_from"]
                plan.append((e, found, download, status_))
            contents: dict[int, dict] = {}
            if need:
                try:
                    contents = page_contents(http, wiki, need)
                except Exception as exc:
                    _say(f"  {wiki}: content fetch failed: {str(exc)[:160]}")
            for pid, page in contents.items():
                _store_page(dest, wiki, pid, page, need.get(pid, ""), today)
            for e, found, download, status_ in plan:
                pending.discard((wiki, e["title"]))
                if status_ in ("missing", "error"):
                    done.append(followup_index_row(e, status_))
                    counts[(wiki, status_)] += 1
                    continue
                file = page_file(wiki, found["pageid"])
                revid = _stored_revid(dest / file)
                if download and found["pageid"] not in contents:
                    # Nothing came back: an error, even if an older revision is still on disk.
                    done.append(followup_index_row(e, "error", found["pageid"], found["lastrevid"]))
                    counts[(wiki, "error")] += 1
                    continue
                done.append(followup_index_row(e, status_, found["pageid"], revid, file))
                counts[(wiki, status_)] += 1
            write_tsv(dest / followup_index_file, FOLLOWUP_INDEX_COLUMNS,
                      merge_followup_index(previous_rows, kind, done, pending))
            if wiki == "en" or number % 10 == 0 or number == len(order):
                totals = collections.Counter()
                for (_, s), n in counts.items():
                    totals[s] += n
                _say(f"  [{number}/{len(order)}] {wiki} {min(start + chunk, len(entries))}/{len(entries)}; "
                     + ", ".join(f"{s} {totals[s]}" for s in FOLLOWUP_STATUSES)
                     + f" ({time.time() - started:.0f}s)")
    totals = collections.Counter()
    for (_, s), n in counts.items():
        totals[s] += n
    _say(f"{kind}: " + ", ".join(f"{s} {totals[s]}" for s in FOLLOWUP_STATUSES) + f"; {time.time() - started:.0f}s")
    return {"counts": counts, "seconds": time.time() - started}


# --- country-level pages -----------------------------------------------------------------
#
# Four kinds of English page that are about a whole country rather than one region, read beside
# the region pages. They are discovered here rather than by --pull, because
# each has its own evidence for which title is the country's, and they are stored and indexed
# exactly as the other followups are. A page's `scope` is the country's alpha-3; a page about
# every country has the scope `*`.

COUNTRY_KINDS = ("iso3166-2", "languages", "flag-gallery", "reference")
GLOBAL_SCOPE = "*"
FOLLOWUP_GAPS_FILE = "followup_gaps.tsv"
FOLLOWUP_GAP_COLUMNS = ("scope", "kind", "wiki", "title", "reason")
# The global pages, named by Jens Nordmark (@nordmarj) (2026-09-26), not discovered.
GLOBAL_PAGES: dict[str, tuple[str, ...]] = {
    "languages": ("List of official languages by country and territory",),
    "reference": ("Table of administrative divisions by country",
                  "List of sovereign states and dependent territories"),
}
ISO_ENTRY_CLASS = "Q17305522"     # "data set of a specific country": P31 of an ISO 3166-2:XX article's item
ISO_3166_2 = "Q133153"            # ISO 3166-2 itself: what such an item is part of (P361), where P31 is off
LANGUAGES_CLASS = "Q55958305"     # "languages of a country"
GALLERY_ROOTS = ("Q14660", "Q14659", "Q162919")    # flag, coat of arms, seal: what a gallery's P360 is a kind of

LANGUAGES_TITLE = re.compile(r"^Languages of ")
# A gallery names its pictures in the plural; `Flag of Russia` is the national flag's article.
GALLERY_WORDS = r"(?:flags|coats of arms|armorials?|emblems|seals|insignia)"
GALLERY_TITLE = re.compile(rf"\b{GALLERY_WORDS}\b|^Armorial\b", re.IGNORECASE)
# What a flag or arms page can be about instead of a country's subdivisions. Tested on the title
# and on a qualifying heading: `Flags of the Egyptian Armed Forces`, `Armorial of Polish nobility`,
# `French colonial flags`, `Military district flags`, `Provinces of the Nguyen dynasty`.
NOT_SUBDIVISIONS = re.compile(
    r"\b(?:armed forces|army|navy|naval|air force|military|police|nobility|monarchs?|royal|colonial|"
    r"colonies|empire|dynasty|historical|history|former|proposed|floral|bird|governors?|ranks|"
    r"revolution|occupied|debate|maritime|executive|cultural|crusader|ancient|medieval|mandate|"
    r"mandatory)\b", re.IGNORECASE)
YEAR = re.compile(r"\b(?:1[0-9]{3}|20[0-9]{2})\b")
# A word naming a tier of subdivisions. `state` alone is left out: a `State flag` is the national
# government's flag, so only the plural reads as a tier.
SUBDIVISION_TIER = re.compile(
    r"\b(?:provinces|provincial|regions|regional|states|districts|district|counties|county|"
    r"municipalities|municipal|departments|departmental|oblasts|prefectures|prefectural|cantons|"
    r"cantonal|governorates|parishes|subdivisions|federal subjects|autonomous communities|"
    r"emirates|divisions|territories|communes|voivodeships|krais|dzongkhags|atolls|regencies|"
    r"wilayas|boroughs|raions|rayons|aimags|local councils|island councils|subnational)\b",
    re.IGNORECASE)
HEADING = re.compile(r"^(=={1,3})\s*(.+?)\s*\1\s*$", re.MULTILINE)
SEE_TEMPLATE = re.compile(r"\{\{\s*(?:main|main article|see also|further|further information|details)\s*\|([^{}]*)\}\}",
                          re.IGNORECASE)
# A country card's article title with the words that make it formal rather than a name.
FORMAL_PREFIX = re.compile(r"^(?:Kingdom|Republic|Bailiwick|Collectivity|Territory|Commonwealth|"
                           r"Federation|State|Union) of (?:the )?", re.IGNORECASE)

ISO_QUERY = """
SELECT DISTINCT ?x ?title WHERE {
  { ?x wdt:P31 wd:%s } UNION { ?x wdt:P361 wd:%s }
  ?sl schema:about ?x ; schema:isPartOf <https://en.wikipedia.org/> ; schema:name ?title .
}
""" % (ISO_ENTRY_CLASS, ISO_3166_2)

LANGUAGES_QUERY = """
SELECT ?x ?title WHERE {
  ?x wdt:P31 wd:%s .
  ?sl schema:about ?x ; schema:isPartOf <https://en.wikipedia.org/> ; schema:name ?title .
}
""" % LANGUAGES_CLASS

# Asked once for the world and joined to the countries here: with the countries in VALUES the
# query service plans the P279* path first and times out.
GALLERY_QUERY = """
SELECT ?x ?c ?what ?title WHERE {
  VALUES ?top { %s }
  ?x wdt:P360 ?what ; wdt:P17 ?c . ?what wdt:P279* ?top .
  ?sl schema:about ?x ; schema:isPartOf <https://en.wikipedia.org/> ; schema:name ?title .
}
""" % " ".join(f"wd:{q}" for q in GALLERY_ROOTS)

NAMES_QUERY = """
SELECT ?c ?name ?demonym WHERE {
  VALUES ?c { %s }
  { ?c rdfs:label ?name } UNION { ?c skos:altLabel ?name } UNION { ?c wdt:P1549 ?name . BIND(1 AS ?demonym) }
  FILTER(lang(?name) = "en")
}
"""


@dataclass
class Country:
    """A level-0 unit as the mirror knows it: its item, and its English article if stored."""
    iso3: str
    item: str = ""
    title: str = ""
    file: str = ""
    names: set = None           # every English name it goes by: its title, Wikidata's label and aliases
    demonyms: set = None        # Wikidata's English demonyms (P1549): `Philippine`, `Russian`

    def __post_init__(self):
        self.names = set(self.names or ())
        self.demonyms = set(self.demonyms or ())
        if self.title:
            self.names |= place_names(self.title)


def place_names(title: str) -> set[str]:
    """``Kingdom of the Netherlands`` -> {``Kingdom of the Netherlands``, ``Netherlands``};
    ``The Gambia`` -> {``The Gambia``, ``Gambia``}: a title less its disambiguator, its leading
    article and its formal prefix."""
    bare = bare_title(title)
    out = {bare} if bare else set()
    for form in list(out):
        out.add(re.sub(r"^The ", "", form))
        out.add(FORMAL_PREFIX.sub("", form))
    return {n for n in out if len(n) >= 2}


def names_place(text: str, names, followed_by: str = "") -> str:
    """The longest of ``names`` that ``text`` contains as whole words, else ``""``. A hyphen joins
    words: `Ile-de-France` does not name France, nor `Guinea-Bissau` Guinea. With ``followed_by``
    the name must be followed by text matching that pattern."""
    for name in sorted(names, key=len, reverse=True):
        if name and re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])" + followed_by, text or "",
                              re.IGNORECASE):
            return name
    return ""


def usable_names(names) -> set[str]:
    """The names a title may be searched for: `the U.S.` also as `U.S.`, and nothing shorter than
    three letters or that is itself a tier word - Wikidata gives the United States the alias
    `the States`, which would find the country in `Flags of German states`."""
    out = set()
    for name in names:
        bare = re.sub(r"^the ", "", name, flags=re.IGNORECASE)
        if len(bare) >= 3 and not SUBDIVISION_TIER.fullmatch(bare):
            out |= {name, bare}
    return out


def without_names(text: str, names) -> str:
    """``text`` with the country's names taken out, so that the `States` of `United States` is not
    read as a tier of subdivisions."""
    for name in sorted(names, key=len, reverse=True):
        text = re.sub(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", " ", text or "", flags=re.IGNORECASE)
    return text


def country_in_title(country: "Country", title: str) -> str:
    """How a gallery's title names the country: by a name, or by its demonym directly before what
    the page shows - `List of Philippine provincial flags`, `Flags of German states` - so that
    `Flags of British India` and `Armorial of Polish nobility` do not count."""
    shows = rf"\s+(?:[a-z]+\s+)?(?:{GALLERY_WORDS}|{SUBDIVISION_TIER.pattern})"
    return (names_place(title, usable_names(country.names))
            or names_place(title, usable_names(country.demonyms), shows))


def see_links(wikitext: str) -> list[str]:
    """The targets of ``{{Main|...}}``, ``{{See also|...}}``, ``{{Further|...}}`` - links a page
    makes through a template, which :func:`links_in` does not see."""
    out = []
    for match in SEE_TEMPLATE.finditer(wikitext or ""):
        for part in match.group(1).split("|"):
            part = re.sub(r"\s+", " ", part.replace("_", " ")).strip()
            if part and "=" not in part:
                target = part[0].upper() + part[1:]
                if target not in out:
                    out.append(target)
    return out


def article_links(wikitext: str) -> list[str]:
    return list(dict.fromkeys(links_in(wikitext) + see_links(wikitext)))


def opening(wikitext: str, limit: int = 1200) -> str:
    """The prose before a page's first heading, cleaned: what the page says it is about."""
    from .mirror import clean_wikitext

    head = re.split(r"^==", wikitext or "", maxsplit=1, flags=re.MULTILINE)[0]
    lines = [ln.strip() for ln in clean_wikitext(head).split("\n")]
    prose = " ".join(ln for ln in lines if ln and not ln.startswith(("|", "!", "{", "[", "*", ":", "#")))
    return " ".join(prose.split())[:limit]


def headings(wikitext: str) -> list[str]:
    return [m.group(2).strip() for m in HEADING.finditer(wikitext or "")]


def alpha2_of(iso3: str) -> str:
    """The register's alpha-2 for an alpha-3, or ``""`` for a unit ISO 3166-1 does not code."""
    import pycountry

    found = pycountry.countries.get(alpha_3=iso3)
    return found.alpha_2 if found else ""


def page_facts(http, wiki: str, titles) -> dict[str, dict]:
    """:func:`page_info` plus whether the page is a disambiguation page and its Wikidata item."""
    out: dict[str, dict] = {}
    for batch in title_batches(list(dict.fromkeys(titles))):
        payload = api(http, api_url(wiki), {"action": "query", "prop": "info|pageprops", "redirects": "1",
                                            "ppprop": "disambiguation|wikibase_item", "titles": "|".join(batch)})
        query = payload.get("query", {})
        normalized = {n["from"]: n["to"] for n in query.get("normalized", [])}
        redirects = {r["from"]: r["to"] for r in query.get("redirects", [])}
        pages = {p.get("title"): p for p in query.get("pages", [])}
        for title in batch:
            name = normalized.get(title, title)
            target = redirects.get(name, name)
            page = pages.get(target) or {}
            if not page or page.get("missing") or page.get("invalid") or "pageid" not in page:
                out[title] = {"missing": True, "title": target}
                continue
            props = page.get("pageprops") or {}
            out[title] = {"title": page["title"], "pageid": int(page["pageid"]),
                          "lastrevid": int(page.get("lastrevid", 0)),
                          "redirected_from": name if target != name else "",
                          "disambiguation": "disambiguation" in props, "item": props.get("wikibase_item", "")}
        time.sleep(PAUSE_SECONDS)
    return out


def resolve_problem(title: str, facts: dict | None) -> str:
    """Why a candidate title is not an article, or ``""`` when it is one (a redirect included)."""
    if not facts or facts.get("missing"):
        return f"`{title}` is not a page"
    if facts.get("disambiguation"):
        return f"`{facts['title']}` is a disambiguation page"
    return ""


# The three verdicts. Each returns (the title to store, or None; the reason, which is the index
# row's `why` when stored and the gap row's `reason` when not).

def iso_verdict(iso3: str, alpha2: str, facts: dict | None, entry_titles: set[str]) -> tuple[str | None, str]:
    """``ISO 3166-2:<alpha-2>`` - a title built from a code, not a name - accepted only where that
    exact title is an article (no redirect) whose item Wikidata files as an ISO 3166-2 entry:
    an instance of Q17305522, or part of ISO 3166-2 (`ISO 3166-2:CI`'s item is only the second)."""
    if not alpha2:
        return None, f"{iso3} has no ISO 3166-1 alpha-2 in the register, so no ISO 3166-2 entry"
    title = f"ISO 3166-2:{alpha2}"
    problem = resolve_problem(title, facts)
    if problem:
        return None, problem
    if facts.get("redirected_from"):
        return None, f"`{title}` redirects to `{facts['title']}`"
    if facts["title"] not in entry_titles:
        return None, (f"`{title}`'s item {facts.get('item') or '(none)'} is not an ISO 3166-2 entry on "
                      f"Wikidata (P31 {ISO_ENTRY_CLASS}, or P361 {ISO_3166_2})")
    return title, (f"ISO 3166-2 entry for {alpha2}, {iso3}'s alpha-2 in the register; Wikidata files "
                   f"its item {facts.get('item', '')} as one (P31 {ISO_ENTRY_CLASS} or P361 {ISO_3166_2})")


def languages_place(title: str) -> str:
    """``Languages of the Gambia`` -> ``Gambia``: the place a languages title is about."""
    if not LANGUAGES_TITLE.match(title or ""):
        return ""
    return re.sub(r"^the ", "", title[len("Languages of "):].strip(), flags=re.IGNORECASE)


def is_named(place: str, names) -> bool:
    """Whether ``place`` is exactly one of a country's names, a leading `The` aside. Exactly, not
    as a substring: `Languages of South Sudan` names `Sudan`, and `Languages of Equatorial Guinea`
    `Guinea`, as words."""
    forms = {re.sub(r"^the ", "", n, flags=re.IGNORECASE).casefold() for n in names}
    return bool(place) and place.casefold() in forms


def languages_pool(article_links_by_country: dict[str, tuple[str, list[str]]], wikidata_titles) -> dict[str, list[str]]:
    """``title -> how it was reached`` over the whole mirror: every ``Languages of`` link in a
    stored English country article (wikilinks and ``{{Main}}``-style templates), and the English
    article of every item Wikidata files as languages of a country (P31 Q55958305). Pooled,
    because a territory's languages article is often linked from its sovereign's (`Languages of
    Greenland` from Denmark) or tied to it on Wikidata, and never from its own."""
    out: dict[str, list[str]] = {}
    for iso3, (title, links) in sorted(article_links_by_country.items()):
        for target in links:
            if LANGUAGES_TITLE.match(target):
                out.setdefault(target, []).append(f"linked from en:{title}")
    for title, item in wikidata_titles:
        via = f"sitelink of {item} (P31 {LANGUAGES_CLASS})"
        if via not in out.setdefault(title, []):
            out[title].append(via)
    return out


def languages_candidates(country: Country, pool: dict[str, list[str]]) -> dict[str, list[str]]:
    """The pooled titles whose place is exactly one of the country's names."""
    return {t: v for t, v in pool.items() if is_named(languages_place(t), country.names)}


def languages_verdict(country: Country, title: str, facts: dict | None) -> tuple[str | None, str]:
    """A ``Languages of <the country>`` title is the country's where it is an article.

    A redirect is a gap - `Languages of Vietnam` is the country article, `Languages of the Czech
    Republic` its demographics - unless it lands on another ``Languages of`` article naming the
    same country, in which case that article is the one stored, under its own title."""
    if not is_named(languages_place(title), country.names):
        return None, f"`{title}` does not name {country.title or country.iso3}"
    problem = resolve_problem(title, facts)
    if problem:
        return None, problem
    if facts.get("redirected_from"):
        target = facts["title"]
        if is_named(languages_place(target), country.names):
            return target, f"`{title}` is a redirect to it"
        what = "a languages article about another place" if languages_place(target) else "not a languages article"
        return None, f"`{title}` redirects to `{target}`, {what}"
    return title, ""


def gallery_candidates(title_sources: dict[str, list[str]], wikidata_titles) -> dict[str, list[str]]:
    """``title -> how it was reached``: plural flag/arms titles linked from the country's pages,
    and the English articles of items Wikidata files as lists of flags, arms or seals (P360) of it."""
    out: dict[str, list[str]] = {}
    for target, vias in title_sources.items():
        if ":" in target or not GALLERY_TITLE.search(target):
            continue
        for via in vias:
            if via not in out.setdefault(target, []):
                out[target].append(via)
    for title, item, what in wikidata_titles:
        out.setdefault(title, []).append(f"sitelink of {item} (a list of {what}, P17 of the country)")
    return out


def gallery_verdict(country: Country, title: str, facts: dict | None, lead: str,
                    heads: list[str]) -> tuple[str | None, str]:
    """A plural flag/arms page is the country's subdivision gallery where:

    - it is an article (a redirect is followed, a disambiguation page is not);
    - it is **country-level**: its title names the country by any English name it goes by (the
      article title, Wikidata's label and aliases), or by its demonym directly before what it
      shows (:func:`country_in_title`). A commune armorial of one French department names the
      department instead, and is left;
    - it is **about subdivisions, not something else**: no year in the title (`Flags of the German
      Navy (1935-1945)`) and none of :data:`NOT_SUBDIVISIONS` (armed forces, nobility, colonies...);
    - its **title or lead names a tier of subdivisions** (`provinces`, `federal subjects`,
      `municipal`...), or, failing both, one of its section headings does - `List of Brazilian
      flags` is about Brazil's flags generally and carries the states' under a heading.
    """
    problem = resolve_problem(title, facts)
    if problem:
        return None, problem
    resolved = facts["title"]
    if not GALLERY_TITLE.search(resolved):
        return None, f"`{title}` redirects to `{resolved}`, one picture's article rather than a gallery"
    if YEAR.search(resolved):
        return None, f"`{resolved}` names a year: a historical list"
    off = NOT_SUBDIVISIONS.search(resolved)
    if off:
        return None, f"`{resolved}` is about {off.group(0).lower()}, not subdivisions"
    place = country_in_title(country, resolved)
    if not place:
        return None, f"`{resolved}`'s title does not name {country.title or country.iso3}"
    via = f"reached through `{title}`; " if facts.get("redirected_from") else ""
    names = usable_names(country.names)
    for where, text in (("title", resolved), ("lead", lead)):
        tier = SUBDIVISION_TIER.search(without_names(text or "", names))
        if tier:
            return resolved, f"{via}its {where} names subdivisions (`{tier.group(0)}`) and the title `{place}`"
    for head in heads:
        tier = SUBDIVISION_TIER.search(without_names(head, names))
        if tier and not NOT_SUBDIVISIONS.search(head):
            return resolved, (f"{via}a section heading names subdivisions (`{head}`) and the title `{place}`"
                              f"; neither title nor lead does")
    return None, f"`{resolved}`: neither its title, its lead nor a heading names a tier of subdivisions"


# --- discovery (network) ---

def countries_in_mirror(dest: Path) -> list[Country]:
    """Every level-0 unit the mirror knows: its English article where stored, else its item from
    the gaps. `ATA` is there with no item - its code join is ambiguous - and so no article."""
    index = read_index(dest / INDEX_FILE)
    out: dict[str, Country] = {}
    for r in index:
        if r.code == r.country and r.wiki == "en":
            out[r.code] = Country(r.code, r.item, r.title, r.file)
    for r in index:
        if r.code == r.country and r.code not in out:
            out[r.code] = Country(r.code, r.item)
    for g in read_tsv(dest / GAPS_FILE):
        if g["code"] == g["country"] and g["code"] not in out:
            items = g["item"].split()
            out[g["code"]] = Country(g["code"], items[0] if len(items) == 1 else "")
    return [out[c] for c in sorted(out)]


def _values(items) -> list[str]:
    items = sorted({q for q in items if re.match(r"^Q\d+$", q or "")}, key=lambda q: int(q[1:]))
    return [" ".join(f"wd:{q}" for q in items[i:i + SPARQL_BATCH]) for i in range(0, len(items), SPARQL_BATCH)]


def country_names(http, countries: list[Country]) -> None:
    """Add each country item's English label, aliases and demonyms (P1549) to its names."""
    by_item: dict[str, list[Country]] = collections.defaultdict(list)
    for c in countries:
        if c.item:
            by_item[c.item].append(c)
    for values in _values(by_item):
        for row in sparql(http, NAMES_QUERY % values):
            for c in by_item.get(_qid(row["c"]), []):
                name = row["name"]["value"].strip()
                if len(name) >= 2:
                    (c.demonyms if "demonym" in row else c.names).add(name)
        time.sleep(PAUSE_SECONDS)


def _country_pages_text(dest: Path, country: Country) -> str:
    return (_stored(dest / country.file) or {}).get("wikitext", "") if country.file else ""


def discover(kind: str, dest: Path, http) -> tuple[list[dict], list[dict]]:
    """``(targets, gaps)`` for one country kind. A target is a ``followups.tsv`` row with a
    ``facts`` key: what :func:`page_facts` said of it, plus the ``prefetched`` wikitext for a
    gallery, whose lead had to be read to judge it and is not downloaded twice."""
    countries = countries_in_mirror(dest)
    gaps: list[dict] = []
    accepted: dict[str, dict] = {}         # stored title -> target

    def gap(scope, title, reason):
        gaps.append({"scope": scope, "kind": kind, "wiki": "en", "title": title, "reason": reason})

    def accept(scope, title, facts, why):
        entry = accepted.setdefault(title, {"scope": [], "kind": kind, "wiki": "en", "title": title,
                                            "exists": "yes", "why": [], "facts": facts})
        if scope not in entry["scope"]:
            entry["scope"].append(scope)
        if why and why not in entry["why"]:
            entry["why"].append(why)

    # A named page is followed through a redirect: the title was named by a person rather than
    # guessed, and both reference titles had been renamed by 2026-09-26 (to `List of
    # administrative divisions by country` and `... dependent territories by continent`).
    for title in GLOBAL_PAGES.get(kind, ()):
        facts = page_facts(http, "en", [title]).get(title)
        problem = resolve_problem(title, facts)
        if problem:
            gap(GLOBAL_SCOPE, title, problem)
            continue
        why = "a global page named by Jens Nordmark (@nordmarj), 2026-09-26"
        if facts.get("redirected_from"):
            why += f", as `{title}`, which is now a redirect to it"
        accept(GLOBAL_SCOPE, facts["title"], facts, why)

    if kind == "iso3166-2":
        entry_titles = {row["title"]["value"] for row in sparql(http, ISO_QUERY)}
        _say(f"  Wikidata files {len(entry_titles)} English articles as ISO 3166-2 entries")
        wanted = {c.iso3: alpha2_of(c.iso3) for c in countries}
        facts = page_facts(http, "en", [f"ISO 3166-2:{a2}" for a2 in wanted.values() if a2])
        for c in countries:
            a2 = wanted[c.iso3]
            title, why = iso_verdict(c.iso3, a2, facts.get(f"ISO 3166-2:{a2}") if a2 else None, entry_titles)
            if title:
                accept(c.iso3, title, facts[title], why)
            else:
                gap(c.iso3, f"ISO 3166-2:{a2}" if a2 else "", why)

    elif kind in ("languages", "flag-gallery"):
        country_names(http, countries)
        by_item = {c.item: c for c in countries if c.item}
        wd: dict[str, list] = collections.defaultdict(list)
        if kind == "languages":
            pool = languages_pool({c.iso3: (c.title, article_links(_country_pages_text(dest, c)))
                                   for c in countries if c.title},
                                  [(row["title"]["value"], _qid(row["x"])) for row in sparql(http, LANGUAGES_QUERY)])
            candidates = {c.iso3: languages_candidates(c, pool) for c in countries}
        else:
            for row in sparql(http, GALLERY_QUERY):
                c = by_item.get(_qid(row["c"]))
                entry = (row["title"]["value"], _qid(row["x"]), _qid(row["what"]))
                if c is not None and entry not in wd[c.iso3]:
                    wd[c.iso3].append(entry)
            candidates = {c.iso3: gallery_candidates(gallery_link_sources(dest, c), wd.get(c.iso3, []))
                          for c in countries}
        titles = sorted({t for cands in candidates.values() for t in cands})
        _say(f"  {len(titles)} candidate titles over {sum(1 for v in candidates.values() if v)} countries")
        facts = page_facts(http, "en", titles)
        texts: dict[int, dict] = {}
        if kind == "flag-gallery":
            ids = {f["pageid"] for f in facts.values() if not f.get("missing") and not f.get("disambiguation")
                   and not YEAR.search(f["title"])}
            texts = page_contents(http, "en", ids)
        for c in countries:
            got = []
            for title, vias in sorted(candidates[c.iso3].items()):
                f = facts.get(title)
                if kind == "languages":
                    stored, reason = languages_verdict(c, title, f)
                else:
                    page = texts.get(f["pageid"]) if f and "pageid" in f else None
                    text = page["wikitext"] if page else ""
                    stored, reason = gallery_verdict(c, title, f, opening(text), headings(text))
                    if stored and f and f["pageid"] in texts:
                        f = {**f, "prefetched": texts[f["pageid"]]}
                if stored:
                    got.append(stored)
                    accept(c.iso3, stored, f, "; ".join(vias) + (f"; {reason}" if reason else ""))
                else:
                    gap(c.iso3, title, f"{reason} ({'; '.join(vias)})")
            if not got:
                if candidates[c.iso3]:
                    why = f"none of its {len(candidates[c.iso3])} candidates is an article of this kind"
                elif kind == "languages":
                    why = ("no `Languages of` title naming it is linked from any stored English country "
                           f"article or filed on Wikidata as languages of a country (P31 {LANGUAGES_CLASS})")
                else:
                    why = ("no plural flag or arms title is linked from its stored English pages or filed "
                           "on Wikidata as a list of its flags, arms or seals (P360, P17)")
                if not c.title and not candidates[c.iso3]:
                    why += "; no English article is stored for the country"
                gap(c.iso3, "", "no page: " + why)
    elif kind != "reference":
        raise ValueError(f"not a country kind: {kind!r}")

    targets = []
    for title, e in sorted(accepted.items()):
        targets.append({"scope": " ".join(sorted(e["scope"])), "kind": kind, "wiki": "en", "title": title,
                        "exists": "yes", "why": " | ".join(e["why"]), "facts": e["facts"]})
    return targets, gaps


def gallery_link_sources(dest: Path, country: Country) -> dict[str, list[str]]:
    """``linked title -> where`` over the stored English pages about a country: its own article, its
    subdivision lists and flag, arms and seal articles, and each of its regions' articles."""
    from .notedata import country_of

    pages: list[tuple[str, str]] = []          # (file, label)
    if country.file:
        pages.append((country.file, f"en:{country.title}"))
    for r in read_index(dest / INDEX_FILE):
        if r.wiki == "en" and r.country == country.iso3 and r.code != country.iso3:
            pages.append((r.file, f"en:{r.title}"))
    for r in read_tsv(dest / FOLLOWUP_INDEX_FILE):
        if (r.get("wiki") == "en" and r.get("file") and r.get("kind") in
                ("subdivision-list", "flag", "coat-of-arms", "flag-or-arms-page")
                and any(country_of(s) == country.iso3 for s in r.get("scope", "").split())):
            pages.append((r["file"], f"en:{r['title']}"))
    out: dict[str, list[str]] = {}
    for file, label in dict.fromkeys(pages):
        for target in article_links((_stored(dest / file) or {}).get("wikitext", "")):
            vias = out.setdefault(target, [])
            if len(vias) < 3 and f"linked from {label}" not in vias:
                vias.append(f"linked from {label}")
    return out


def replace_kind_rows(rows: list[dict], kind: str, new: list[dict]) -> list[dict]:
    return sorted([r for r in rows if r.get("kind") != kind] + new,
                  key=lambda r: (r.get("kind", ""), r.get("scope", ""), r.get("wiki", ""), r.get("title", "")))


def keep_country_rows(dest: Path, rows: list[dict]) -> list[dict]:
    """A rewritten ``followups.tsv`` keeps the country kinds' rows, which only
    :func:`fetch_country_pages` writes."""
    kept = [r for r in read_tsv(Path(dest) / FOLLOWUPS_FILE) if r.get("kind") in COUNTRY_KINDS]
    return [r for r in rows if r.get("kind") not in COUNTRY_KINDS] + kept


def fetch_country_pages(kind: str, dest: Path = DEST, refresh: bool = False, http=None) -> dict:
    """Discover one country kind's pages, record them in ``followups.tsv`` and the misses in
    ``followup_gaps.tsv``, and store each as :func:`fetch_followups` stores its pages."""
    if kind not in COUNTRY_KINDS:
        raise ValueError(f"not a country kind: {kind!r}")
    started = time.time()
    dest = Path(dest)
    today = dt.date.today().isoformat()
    http = http or _session()
    _say(f"{kind}: discovering...")
    targets, gaps = discover(kind, dest, http)
    write_tsv(dest / FOLLOWUPS_FILE, FOLLOWUP_COLUMNS,
              replace_kind_rows(read_tsv(dest / FOLLOWUPS_FILE), kind,
                                [{c: t[c] for c in FOLLOWUP_COLUMNS} for t in targets]))
    write_tsv(dest / FOLLOWUP_GAPS_FILE, FOLLOWUP_GAP_COLUMNS,
              replace_kind_rows(read_tsv(dest / FOLLOWUP_GAPS_FILE), kind, gaps))
    _say(f"{kind}: {len(targets)} pages to hold, {len(gaps)} gap rows")

    previous_rows = read_tsv(dest / FOLLOWUP_INDEX_FILE)
    previous = {(r["wiki"], r["title"]): r for r in previous_rows if r.get("kind") == kind}
    pending = {("en", t["title"]) for t in targets}
    done: list[dict] = []
    counts: collections.Counter = collections.Counter()
    for start in range(0, len(targets), FOLLOWUP_CHUNK):
        part = targets[start:start + FOLLOWUP_CHUNK]
        plan = []
        need: dict[int, str] = {}
        for t in part:
            f = t["facts"]
            file = page_file("en", f["pageid"])
            download, status_ = followup_action(previous.get(("en", t["title"])), file,
                                                _stored_revid(dest / file), f["lastrevid"], refresh)
            if download:
                need[f["pageid"]] = f.get("redirected_from", "")
            plan.append((t, f, download, status_))
        contents = {}
        for t, f, download, _ in plan:
            pre = f.get("prefetched")
            if download and pre and pre["revid"] == f["lastrevid"]:
                contents[f["pageid"]] = pre
        rest = set(need) - set(contents)
        if rest:
            try:
                contents.update(page_contents(http, "en", rest))
            except Exception as exc:
                _say(f"  content fetch failed: {str(exc)[:160]}")
        for pid in need:
            if pid in contents:
                _store_page(dest, "en", pid, contents[pid], need[pid], today)
        for t, f, download, status_ in plan:
            pending.discard(("en", t["title"]))
            target = {c: t[c] for c in FOLLOWUP_COLUMNS}
            file = page_file("en", f["pageid"])
            if download and f["pageid"] not in contents:
                done.append(followup_index_row(target, "error", f["pageid"], f["lastrevid"]))
                counts["error"] += 1
                continue
            done.append(followup_index_row(target, status_, f["pageid"], _stored_revid(dest / file), file))
            counts[status_] += 1
        write_tsv(dest / FOLLOWUP_INDEX_FILE, FOLLOWUP_INDEX_COLUMNS,
                  merge_followup_index(previous_rows, kind, done, pending))
    _say(f"{kind}: " + ", ".join(f"{s} {counts[s]}" for s in FOLLOWUP_STATUSES)
         + f"; {len(gaps)} gap rows; {time.time() - started:.0f}s")
    return {"counts": counts, "targets": len(targets), "gaps": len(gaps), "seconds": time.time() - started}


# --- cited revisions ---------------------------------------------------------------------
#
# A cite names one revision of one page. The store holds it either as the page's own file, when it
# is the newest revision stored, or as a kept revision beside it.

CITE = re.compile(r"wiki:([a-z][a-z0-9_-]*):(\d+)@(\d+)")
CITE_STATES = ("stored", "kept", "missing", "no page")


def stored_revision(dest: Path, wiki: str, pageid, revid) -> dict | None:
    """The stored record of one revision of a page - what ``wiki:<wiki>:<pageid>@<revid>`` cites - or
    ``None`` when the store does not hold that revision."""
    try:
        files = (page_file(wiki, pageid), revision_file(wiki, pageid, revid))
    except ValueError:
        return None
    for file in files:
        record = _stored(Path(dest) / file)
        if record and str(record.get("revid", "")) == str(int(revid)):
            return record
    return None


def cite_files(tables: Path | None = None) -> list[tuple[str, Path]]:
    """``(name, path)`` of every file whose cites the store must hold: every file of the tables and, unless a folder
    of tables is named, the attribution table of each picture folder (``sources.tsv``), whose rows cite the revision
    whose infobox named the file. A machine without the pictures has only the tables."""
    root = Path(tables) if tables is not None else datasets.tables()
    out = [(path.relative_to(root).as_posix(), path) for path in sorted(root.rglob("*"))
           if path.is_file() and ".git" not in path.relative_to(root).parts]
    if tables is None:
        out += [(datasets.label(path), path) for path in sorted(datasets.media_root().glob("*/sources.tsv"))]
    return out


def cited_revisions(tables: Path | None = None) -> dict[tuple[str, str, str], collections.Counter]:
    """``(wiki, pageid, revid) -> {table: cites}`` over :func:`cite_files`."""
    out: dict[tuple[str, str, str], collections.Counter] = collections.defaultdict(collections.Counter)
    for name, path in cite_files(tables):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for match in CITE.finditer(text):
            out[match.groups()][name] += 1
    return dict(out)


def cite_report(dest: Path = DEST, tables: Path | None = None) -> list[dict]:
    """One row per cited revision, read from the page files themselves and not from an index: ``stored`` (the
    page's own file holds it), ``kept`` (a kept revision does), ``missing`` (the page is stored, at
    ``stored_revid``, and this revision is not) or ``no page`` (nothing of the page is stored)."""
    dest = Path(dest)
    rows = []
    for (wiki, pageid, revid), where in sorted(cited_revisions(tables).items(),
                                               key=lambda kv: (kv[0][0], int(kv[0][1]), int(kv[0][2]))):
        try:
            held = _stored_revid(dest / page_file(wiki, pageid))
            kept = _stored_revid(dest / revision_file(wiki, pageid, revid))
        except ValueError:
            held = kept = None
        state = ("stored" if held == int(revid) else "kept" if kept == int(revid)
                 else "missing" if held is not None else "no page")
        rows.append({"wiki": wiki, "pageid": pageid, "revid": revid, "stored_revid": held or "", "state": state,
                     "cites": sum(where.values()), "tables": " ".join(f"{t}:{n}" for t, n in sorted(where.items()))})
    return rows


def cite_summary(rows: list[dict]) -> dict:
    """The counts ``--cited`` prints: cites and distinct revisions by state, and the revisions not stored by wiki."""
    out: dict = {"cites": sum(r["cites"] for r in rows), "cited_revisions": len(rows)}
    for state in CITE_STATES:
        mine = [r for r in rows if r["state"] == state]
        key = state.replace(" ", "_")
        out[f"revisions_{key}"] = len(mine)
        out[f"cites_{key}"] = sum(r["cites"] for r in mine)
    for state in ("missing", "no page"):
        out[f"{state.replace(' ', '_')}_by_wiki"] = collections.Counter(
            r["wiki"] for r in rows if r["state"] == state).most_common()
    return out


def page_revisions(http, wiki: str, revids, pause: float = REVISION_PAUSE, sleep=time.sleep) -> dict[int, dict]:
    """``revid -> {pageid, title, revid, timestamp, wikitext}`` for revisions asked for by id.

    :data:`REVISION_BATCH` ids a request, one request at a time, ``pause`` seconds after each; a batch too
    large for one response comes back in parts, joined by following ``continue``. A revision the wiki does
    not have, or whose text is hidden, is simply absent from the answer."""
    out: dict[int, dict] = {}
    ids = sorted(set(int(r) for r in revids))
    for start in range(0, len(ids), REVISION_BATCH):
        batch = ids[start:start + REVISION_BATCH]
        params = {"action": "query", "prop": "revisions", "rvprop": "ids|timestamp|content",
                  "rvslots": "main", "revids": "|".join(str(r) for r in batch)}
        cont: dict = {}
        while True:
            payload = api(http, api_url(wiki), {**params, **cont})
            for page in payload.get("query", {}).get("pages", []):
                for rev in page.get("revisions") or []:
                    slot = (rev.get("slots") or {}).get("main") or {}
                    if "content" not in slot or "pageid" not in page:
                        continue
                    out[int(rev["revid"])] = {"pageid": int(page["pageid"]), "title": page["title"],
                                              "revid": int(rev["revid"]), "timestamp": rev.get("timestamp", ""),
                                              "wikitext": slot["content"]}
            sleep(pause)
            if "continue" not in payload:
                break
            cont = payload["continue"]
    return out


def fetch_revisions(dest: Path = DEST, cites=None, tables: Path | None = None, limit: int | None = None,
                    http=None, today: str | None = None) -> dict:
    """Store the cited revisions the store lacks, each fetched by its revision id and written as a kept
    revision in a stored page's shape. No page's own file and no index is touched.

    With no ``cites``, every revision the tables cite that the store does not hold - of a page stored at
    another revision, or of a page it holds nothing of - in the order of :func:`cite_report`; ``limit`` takes
    the first so many. A cite named in ``cites`` is fetched whether a table holds it or not. A revision already
    stored is not asked for, so a rerun downloads nothing. A Wiktionary entry is stored with its rendered text,
    by :func:`src.wiktionary.fetch_revisions`. Every record written carries ``fetched_by: "revision"``.
    Returns ``{"stored": [...], "refused": [(cite, reason), ...], "waiting": n}``."""
    dest = Path(dest)
    if cites:
        wanted = []
        for cite in cites:
            match = CITE.fullmatch(cite.strip())
            if not match:
                raise ValueError(f"not a cite `wiki:<wiki>:<pageid>@<revid>`: {cite!r}")
            wanted.append(match.groups())
    else:
        wanted = [(r["wiki"], r["pageid"], r["revid"]) for r in cite_report(dest, tables)
                  if r["state"] in ("missing", "no page")]
    refused: list[tuple[str, str]] = []
    todo = [w for w in dict.fromkeys(wanted) if stored_revision(dest, *w) is None]
    waiting = max(len(todo) - limit, 0) if limit is not None else 0
    if limit is not None:
        todo = todo[:limit]
    entries = [w for w in todo if w[0].endswith(WIKTIONARY)]
    by_wiki: dict[str, list[tuple[str, str]]] = collections.defaultdict(list)
    for wiki, pageid, revid in todo:
        if not wiki.endswith(WIKTIONARY):
            by_wiki[wiki].append((pageid, revid))
    today = today or dt.date.today().isoformat()
    stored: list[str] = []
    if todo:
        http = http or _session()
        _say(f"{len(todo) - len(entries)} revisions over {len(by_wiki)} wikis, {REVISION_BATCH} a request"
             + (f"; {len(entries)} Wiktionary entries, one at a time" if entries else ""))
    for number, wiki in enumerate(sorted(by_wiki), start=1):
        try:
            found = page_revisions(http, wiki, [revid for _, revid in by_wiki[wiki]])
        except Exception as exc:        # one wiki failing leaves the others; a rerun asks again
            for pageid, revid in by_wiki[wiki]:
                refused.append((f"wiki:{wiki}:{pageid}@{revid}", f"fetch error: {str(exc)[:160]}"))
            continue
        for pageid, revid in by_wiki[wiki]:
            cite = f"wiki:{wiki}:{pageid}@{revid}"
            page = found.get(int(revid))
            if page is None:
                refused.append((cite, "the wiki returned no text for the revision (deleted, hidden or never there)"))
            elif page["pageid"] != int(pageid):
                refused.append((cite, f"the revision belongs to page {page['pageid']} ({page['title']}), "
                                      f"not page {pageid}"))
            else:
                _write_record(dest / revision_file(wiki, pageid, revid),
                              _page_record(wiki, int(pageid), page, "", today, fetched_by=BY_REVISION))
                stored.append(cite)
        _say(f"  [{number}/{len(by_wiki)}] {wiki}: {len(by_wiki[wiki])} asked; {len(stored)} stored, "
             f"{len(refused)} refused so far")
    if entries:
        from . import wiktionary

        got = wiktionary.fetch_revisions(dest, entries, http=http, today=today)
        stored += got["stored"]
        refused += got["refused"]
    return {"stored": stored, "refused": refused, "waiting": waiting}


# --- pages linked by address alone ---------------------------------------------------------


WHY_COLUMN = "#why"


def linked_pages(dest: Path = DEST, tables: Path | None = None) -> list[dict]:
    """The Wikipedia and Wiktionary pages a ``#why`` of the tables names by address, no revision given, that the
    store's indexes hold under neither that title nor a redirect of it: ``wiki, title, url`` (as first written),
    ``links`` (how many), ``scope`` (the codes of the rows, of a table that has them) and ``tables``. Read as a card's
    links are (`src.citations`), so what is listed is what a card would link at its live page."""
    from . import attribution, citations, mirror

    root = Path(tables) if tables is not None else datasets.tables()
    held = citations.stored_revisions(Path(dest), mirror.catalogue(Path(dest))[0])
    found: dict[tuple[str, str], dict] = {}
    for path in sorted(root.glob("*.tsv")):
        with io.open(path, encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle, delimiter="\t", quoting=csv.QUOTE_NONE):
                for url in attribution.URL.findall(row.get(WHY_COLUMN) or ""):
                    page = citations.wiki_page(url)
                    if page is None or page in held:
                        continue
                    entry = found.setdefault(page, {"url": url.split("#")[0], "links": 0, "scope": [], "tables": []})
                    entry["links"] += 1
                    for key, value in (("scope", row.get("code") or ""), ("tables", path.name)):
                        if value and value not in entry[key]:
                            entry[key].append(value)
    return [{"wiki": wiki, "title": title, "url": e["url"], "links": e["links"], "scope": " ".join(e["scope"]),
             "tables": " ".join(e["tables"])} for (wiki, title), e in sorted(found.items())]


def store_linked(rows: list[dict], dest: Path = DEST, http=None) -> dict:
    """Store the pages of :func:`linked_pages`, one at a time, each at its current revision, as a reader's page
    (:func:`src.snapshot.store_wikipedia`). A page the store holds under another title is not fetched: its index gains
    the title asked for. A Wiktionary entry is refused, since :mod:`src.wiktionary` stores one with its rendered text.
    Returns ``{"stored": [cite, ...], "held": [cite, ...], "refused": [(url, reason), ...]}``."""
    from . import snapshot

    out: dict = {"stored": [], "held": [], "refused": []}
    for number, row in enumerate(rows, start=1):
        if row["wiki"].endswith(WIKTIONARY):
            out["refused"].append((row["url"], "a Wiktionary entry: src.wiktionary stores those"))
            continue
        http = http or _session()
        try:
            got = snapshot.store_wikipedia(row["wiki"], row["title"], None, row["scope"],
                                           f"named by its address in {row['tables']}", root=Path(dest), http=http)
        except Exception as exc:        # one page failing leaves the others; a rerun asks again
            out["refused"].append((row["url"], str(exc)[:160]))
            continue
        out["stored" if got["stored"] else "held"].append(got["cite"])
        _say(f"  [{number}/{len(rows)}] {got['cite']}  {'stored' if got['stored'] else 'already held'}  {got['title']}")
    return out


# --- status ------------------------------------------------------------------------------


def planned_status(dest: Path = DEST) -> dict:
    """What the store holds for planned units (`planned_file`); empty where no planned pull has run."""
    dest = Path(dest)
    if not (dest / planned_file(INDEX_FILE, ())).exists():
        return {}
    index = read_index(dest / planned_file(INDEX_FILE, ()))
    fetched = read_tsv(dest / planned_file(FOLLOWUP_INDEX_FILE, ()))
    return {
        "planned_units_indexed": len({r.code for r in index}),
        "planned_rows_by_country": sorted(collections.Counter(r.country for r in index).items()),
        "planned_gaps_by_reason": collections.Counter(
            _gap_kind(g["reason"]) for g in read_tsv(dest / planned_file(GAPS_FILE, ()))).most_common(),
        "planned_followups_by_kind": collections.Counter(
            f["kind"] for f in read_tsv(dest / planned_file(FOLLOWUPS_FILE, ()))).most_common(),
        "planned_followups_fetched": collections.Counter(f"{r['kind']} {r['status']}" for r in fetched).most_common(),
    }


def status(dest: Path = DEST) -> dict:
    dest = Path(dest)
    index = read_index(dest / INDEX_FILE)
    gaps = read_tsv(dest / GAPS_FILE)
    followups = read_tsv(dest / FOLLOWUPS_FILE)
    every = [p for p in dest.rglob("*.json")]
    files = [p for p in every if "@" not in p.name]
    native = collections.Counter(r.wiki for r in index if r.wiki != "en" and "native:" in r.why)
    return {
        "regions_indexed": len({r.code for r in index}),
        "english_rows": sum(1 for r in index if r.wiki == "en"),
        "english_rows_also_native": sum(1 for r in index if r.wiki == "en" and "native:" in r.why),
        "native_rows": sum(1 for r in index if "native:" in r.why and r.wiki != "en"),
        "native_by_wiki": native.most_common(),
        "page_files": len(files),
        "bytes": sum(p.stat().st_size for p in every),
        "kept_revisions": len(every) - len(files),
        "kept_revision_bytes": sum(p.stat().st_size for p in every if "@" in p.name),
        "gaps_by_reason": collections.Counter(_gap_kind(g["reason"]) for g in gaps).most_common(),
        "followups_by_kind": collections.Counter(f["kind"] for f in followups).most_common(),
        "followups_existing": collections.Counter(f["exists"] for f in followups).most_common(),
        "followups_fetched": collections.Counter(f"{r['kind']} {r['status']}"
                                                 for r in read_tsv(dest / FOLLOWUP_INDEX_FILE)).most_common(),
        "country_page_gaps": collections.Counter(f"{g['kind']} {'no page' if not g['title'] else 'refused'}"
                                                 for g in read_tsv(dest / FOLLOWUP_GAPS_FILE)).most_common(),
        # Stored by src.wiktionary (2026-10-18); the json files above count them too.
        "wiktionary_entries": collections.Counter(f"{r['wiki']} {r['status']}"
                                                  for r in read_tsv(dest / "wiktionary_index.tsv")).most_common(),
        **planned_status(dest),
    }


def _gap_kind(reason: str) -> str:
    for prefix in ("no item", "several items", "no Wikipedia edition mapped", "no open Wikipedia edition",
                   "no sitelink", "fetch error"):
        if reason.startswith(prefix):
            return prefix
    return reason[:40]


def main(argv: list[str] | None = None) -> int:
    from . import wikidata

    ap = argparse.ArgumentParser(prog="wikipedia", description=__doc__.split("\n")[0])
    ap.add_argument("--dest", type=datasets.resolve, default=DEST)
    ap.add_argument("--pull", action="store_true", help="store the English and native pages of every live region")
    ap.add_argument("--refresh", action="store_true", help="ask Wikidata again and re-download every page")
    ap.add_argument("--only", nargs="*", help="limit to these codes or countries (ISO3); other rows are kept")
    ap.add_argument("--no-followups", action="store_true", help="skip writing followups.tsv")
    ap.add_argument("--unanswered", nargs="+", metavar="CODE",
                    help="with --pull --only: regions the Wikidata report was just refreshed for and Wikidata did not "
                         "answer (a new card whose unit has no item); written as no-record gaps, not refused. A code "
                         "the report does hold a record for is refused")
    ap.add_argument("--followups", action="store_true",
                    help="rewrite followups.tsv from the stored index and pages, without pulling pages")
    ap.add_argument("--fetch-followups", metavar="KIND",
                    help="store the existing followups.tsv pages of one kind (capital, flag, coat-of-arms, ...) "
                         "and index them in followup_index.tsv; --refresh re-downloads them. The country kinds "
                         "(" + ", ".join(COUNTRY_KINDS) + ") are discovered first, then stored")
    ap.add_argument("--status", action="store_true", help="counts and disk size of what is stored")
    ap.add_argument("--cited", action="store_true",
                    help="every cite in the tables against what is stored - wiki revisions (those of the pictures' "
                         "attribution tables too), web pages, evidence bundles, GeoNames rows; offline, fails nothing, and lists what is not stored in reports/"
                         + CITED_REPORT + " and reports/cites_not_stored.tsv")
    ap.add_argument("--fetch-revisions", nargs="*", metavar="CITE",
                    help="fetch cited revisions the store lacks by revision id and keep them beside their pages: "
                         "the cites named, else every one the tables cite that the store does not hold")
    ap.add_argument("--linked", nargs="*", metavar="URL",
                    help="the pages a #why names by address alone that the store does not hold: the addresses named, "
                         "else every one. A dry run, offline, unless --apply")
    ap.add_argument("--apply", action="store_true", help="with --linked: fetch and store them")
    ap.add_argument("--limit", type=int, help="with --fetch-revisions or --linked: the first so many")
    ap.add_argument("--planned", nargs="?", const="", metavar="TABLE",
                    help="with --pull, --followups or --fetch-followups: work on the planned second-level units "
                         "(second_level_planned.tsv, or TABLE) instead of the cards, in the planned_* files; "
                         "--only then names countries, codes or items of the table")
    wikidata.add_report_options(ap)
    args = ap.parse_args(argv)

    units = None
    if args.planned is not None:
        from . import planned

        units = planned.units_for(datasets.resolve(args.planned) if args.planned else None, args.only, log=_say)
        _say(f"planned: {len(units)} units")
        if args.fetch_followups in COUNTRY_KINDS:
            ap.error(f"--planned has no country pages: {args.fetch_followups} is a country kind")
    if args.apply and args.linked is None:
        ap.error("--apply goes with --linked")
    if args.linked is not None:
        from . import citations

        rows = linked_pages(args.dest)
        if args.linked:
            by_page = {(r["wiki"], r["title"]): r for r in rows}
            named = {url: by_page.get(citations.wiki_page(url)) for url in args.linked}
            unknown = [url for url, row in named.items() if row is None]
            if unknown:
                ap.error(f"no #why links it, or its page is stored: {' '.join(unknown)}")
            rows = [r for r in rows if r in named.values()]
        waiting = 0 if args.limit is None else max(len(rows) - args.limit, 0)
        rows = rows if args.limit is None else rows[:args.limit]
        if not args.apply:
            for r in rows:
                _say(f"  {r['url']}  ({r['links']} in {r['tables']}: {r['scope']})")
            _say(f"linked pages not stored: {len(rows)}, {waiting} waiting beyond --limit; nothing fetched (--apply)")
            return 0
        result = store_linked(rows, args.dest)
        for url, reason in result["refused"]:
            _say(f"  not stored: {url}: {reason}")
        _say(f"linked pages: {len(result['stored'])} stored, {len(result['held'])} already held under another title, "
             f"{len(result['refused'])} refused, {waiting} waiting beyond --limit")
        return 0
    if args.fetch_revisions is not None:
        result = fetch_revisions(args.dest, cites=args.fetch_revisions, limit=args.limit)
        for cite, reason in result["refused"]:
            _say(f"  not stored: {cite}: {reason}")
        _say(f"revisions: {len(result['stored'])} stored, {len(result['refused'])} refused, "
             f"{result['waiting']} waiting beyond --limit")
        return 0
    if args.cited:
        rows = cite_report(args.dest)
        for key, value in cite_summary(rows).items():
            if isinstance(value, list):
                _say(f"{key}:")
                for name, count in value:
                    _say(f"  {count:6}  {name}")
            else:
                _say(f"{key}: {value:,}")
        lacking = [r for r in rows if r["state"] in ("missing", "no page")]
        report = write_tsv(Path("reports") / CITED_REPORT, CITED_COLUMNS, lacking)
        _say(f"{len(lacking)} cited revisions are not stored: {report}")
        from . import snapshot

        every = snapshot.cite_check(wiki_rows=rows)
        for line in snapshot.cite_check_lines(every):
            _say(line)
        open_rows = [r for r in every if r["state"] not in snapshot.CITE_STORED]
        report = write_tsv(Path("reports") / snapshot.CITE_CHECK_REPORT, snapshot.CITE_CHECK_COLUMNS, open_rows)
        _say(f"cites not stored: {sum(r['cites'] for r in open_rows)} of {len(open_rows)} sources ({report})")
        return 0
    if args.fetch_followups:
        if args.fetch_followups in COUNTRY_KINDS:
            fetch_country_pages(args.fetch_followups, args.dest, refresh=args.refresh)
        elif units is not None:
            fetch_followups(args.fetch_followups, args.dest, refresh=args.refresh,
                            planned={u.key for u in units} | {u.country for u in units})
        else:
            fetch_followups(args.fetch_followups, args.dest, refresh=args.refresh,
                            only=set(args.only) if args.only else None)
        if not (args.status or args.pull or args.followups):
            return 0
    if args.pull:
        try:
            pull(args.dest, refresh=args.refresh, only=set(args.only) if args.only else None,
                 reports_dir=wikidata.report_dir(ap, args), followups=not args.no_followups, planned=units,
                 unanswered=set(args.unanswered or ()))
        except inputs.ReportMissing as exc:
            return inputs.refused(exc)
    if args.followups and not args.pull:
        dest = args.dest
        try:
            records = {r.code: r for r in wikidata.require_report(wikidata.report_dir(ap, args))}
        except inputs.ReportMissing as exc:
            return inputs.refused(exc)
        if units is not None:
            rows = planned_followups(_session(), dest, read_index(dest / planned_file(INDEX_FILE, units)), records,
                                     {u.key: u.country for u in units})
            _say(f"planned followups: {len(rows)} rows")
            return 0
        rows = build_followups(_session(), dest, read_index(dest / INDEX_FILE), records, None, None)
        write_tsv(dest / FOLLOWUPS_FILE, FOLLOWUP_COLUMNS, keep_country_rows(dest, rows))
        _say(f"followups: {len(rows)} rows")
    if args.status or not (args.pull or args.followups):
        s = status(args.dest)
        for key, value in s.items():
            if isinstance(value, list):
                _say(f"{key}:")
                for name, count in value[:40]:
                    _say(f"  {count:6}  {name}")
            else:
                _say(f"{key}: {value:,}" if isinstance(value, int) else f"{key}: {value}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
