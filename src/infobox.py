"""The flag and emblem English Wikipedia's infobox shows, against the file Wikidata named.

The three currentness signals in :mod:`src.commons` - Wikidata's statement, the filename, and
Commons' categories - all fail the same way: if Wikidata and Commons both hold a flag that is
current *there* but superseded in the world, every one of them passes it. A Wikipedia infobox
is maintained by different editors from a Wikidata statement, so it is the independent second
source the capitals report showed is worth having.

## Measured on four countries

Of 55 regions in Estonia, Lithuania, Costa Rica and Mongolia, **51 agree exactly**, and the
four that do not are four different things - which is why this has more verdicts than
"agree" and "disagree":

- **Orkhon** - ours `Orkhon Aimag Flag.svg`, the infobox `Orkhon Province 2024 Flag.png`.
  The province adopted a new flag in 2024 and Wikidata never dated the old one out, so all
  three signals passed a superseded flag. This is the case nothing else here catches.
- **Bulgan** - we had set its flag and emblem aside as historical, correctly, and the infobox
  shows `Mn flag bulgan aimag 2022.svg`. Not a rejection: the current flag we were missing.
- **San Jose** - we had set its flag aside on a Commons category, and the infobox shows that
  very file. Wikidata and Wikipedia agreeing against one category is evidence the category
  was wrong.
- **Klaipėda** - ours `LTU Klaipėdos apskritis flag.svg`, the infobox the same name without
  the diacritic. A Commons redirect: the plain name points at the other. Resolving redirects
  on both sides makes it agreement.

## A different filename is not a different flag

Emblems in the same 55 regions produce five more "disagreements", and **every one is the same
coat of arms in two files**: Lithuania's counties as an English-named PNG in Wikidata and a
Lithuanian-named SVG in the infobox. Rejecting them would remove five correct emblems.
So a disagreement's images are compared - but the metric has to be calibrated, and the
calibration is the most important thing in this module:

- **The obvious metrics are backwards.** A mean pixel difference scores the five identical
  Lithuanian pairs *higher* (13-19) than two different Estonian county flags (6-10), because
  the PNG and SVG differ faintly everywhere while the Estonian flags - white over green, a
  small shield - differ only in the shield. Used as a test, it would call two different
  counties the same.
- **The worst 16x16 block looks as if it separates them** - identical pairs at most 34, the
  first eighteen different pairs at least 61. **That gap comes from a sample.** Scored over
  every pair, two different Estonian county flags come in at **10.2** (Ida-Viru against
  Laane-Viru). No threshold passes the identical pairs without passing that mix-up too.

## And a clearly different image is not a wrong one

The 55 regions suggest the top of the scale could be trusted - identical designs never above 34,
Orkhon's new flag at 133 - but removing any file scoring 100 or more **would remove 42 files of
the whole download, and twelve of them looked at show it wrong about most:**

- **right to remove, 2** - Orkhon's superseded flag, and Hamburg, whose SVG *renders as a
  solid black shield*: a broken file, not a stale one, and a score cannot tell those apart;
- **wrong to remove, 6** - Upper Austria's state flag against its civil flag and Vienna's
  lesser arms against its greater, all current; New Caledonia, where the infobox image is both
  official flags side by side; and Beni, Sligo and Ucayali, one design drawn or cropped twice;
- **unclear, 4** - Elbasan's two genuinely different designs, two logos for Bahrain's Northern
  Governorate, two institutional seals for Antofagasta, and Tamaulipas's 1824-2024
  bicentennial arms.

A high score means the *pictures* differ, and pictures differ for reasons a six-pair
calibration does not contain: variants that are both current, framing, composite images,
broken renders. **So no file is removed on a score at all.** The score is evidence - it orders
the review queue and says which pairs plainly differ - and removal needs a person:

- **Every disagreement becomes a question**, with its score.
- **A file is removed only where that question's verdict is `reject`.** `geo-deck --infobox
  --apply` reads the rulings and acts on those alone.

It never fetches the infobox's file *into place*. That would be trusting Wikipedia alone over
Wikidata, and choosing a side is the ruling. The infobox file is downloaded only to compare,
into its own folder outside staging.

**It is retroactive by design.** It reads what is already staged and removes from there, so
it runs over a download that has already finished. A rejection is recorded in
`assets/notes/rejected.tsv`, and :func:`rejected_files` is what the fetch reads so a later run
does not bring the file back.

## Why the ruling table sits in `assets/`

A table under `data/`, which is gitignored, would keep its rulings on one disk, where one
`git clean` destroys them. A rejection is a human decision no script can rebuild - the same thing `no_image.tsv`,
`masks.tsv`, `choices.tsv` and `questions.tsv` hold - so it belongs with them, beside the
notes file (:func:`table_path`), committed.

Nor is it keyed on the staging directory, which would be wrong twice over: a rejection is a
fact about a *(code, role, Commons filename)*, not about the folder the file happens to sit
in, and `[paths] assets_fallback` is a *list* - a second staging folder would have a second
table, and a file rejected from one could return through the other. There is one table,
wherever the files are removed from. :func:`reject` still takes the staging directory,
because that is where files are unlinked and where `sources.tsv` lives.

**A `rejected.tsv` left in a staging directory refuses the read**, rather than being folded
in silently or ignored - :data:`OLD_REJECTED_PATH` is the default for a caller holding no
staging directory. Folding in would have to be explained every run and leaves two files that
both look live; ignoring it would lose its rulings. Refusing names the file and says to merge
it, once, and then there is one table again.

## What it deliberately does not compare

**Seals.** A US state or a Philippine province shows a seal where a coat of arms would go,
and a seal against Wikidata's `P94` coat of arms is two different kinds of emblem - a
disagreement that means nothing. Only shield, coat and arms parameters are read
(:data:`ROLE_PARAMS`).

**That holds for the comparison and not for the offers scan below**, which reads
:data:`EMBLEM_PARAMS`: a seal beside a coat of arms is a false disagreement, while a seal on a
region whose card has *no emblem at all* is the picture the list exists to find. The project
already stages Wikidata's `P158` seal as an emblem, so reading `image_seal` here is the same
ruling applied to the other source.

## The file only the infobox names, and how it is staged

The comparison above has the verdict for this - :data:`OFFERS_NEW`, "the infobox offers a
file Wikidata did not name" - and acting on it gives a flag to a region whose card has none
while English Wikipedia shows one: `KE-03` Bungoma's infobox has `Flag of Bungoma County.gif`,
`Q2928204` has no `P41`, and without this path the card is blank.

**The candidate list is built offline** (:func:`scan`), from the Wikipedia mirror rather than
the network: every live region's own English article as `data/wikipedia/index.tsv` names it,
read with :func:`infobox_files`, set beside what a build would actually use
(`assets.find_layered` over the configured layers). It is written as a TSV a person can read,
`reports/infobox_offers.tsv`, because it is the input to everything after it and a list that
only exists inside one run cannot be checked.

**Staging then runs the same gauntlet a Wikidata file runs**, in `commons.py` - the filename,
Commons' categories, the licence, the ruling table - and no second standard is invented here.
The scan says beforehand what the first two will do (:data:`STATE_NOT_CURRENT`, 2026-10-19), so a
`Hypothetical flag of X.svg` is listed as not current rather than as an offer.
Three things are this path's own:

- **A national flag is refused.** An infobox is exactly as likely as Wikidata to put the country's
  own flag on a territory that has none, and the refusal is decided on **evidence, never on the
  name**: the country's own file, as Wikidata's `P41`/`P94` for the *country code* names it, as
  the country's own infobox shows it, and as the country's staged or committed asset cites it. A
  subdivision candidate whose file is one of those is refused (:data:`SET_ASIDE_NATIONAL`), and
  after download the picture is compared too (:data:`SET_ASIDE_NATIONAL_PICTURE`), so the same
  design under another filename is caught as well. Every refusal is recorded in the report with
  the evidence that made it, never silently dropped.
- **The region's own capital's flag is refused too**, which is the same failure one tier down
  and the *dominant* one: English Wikipedia puts the namesake city's flag in
  the province's infobox systematically, and 25 of the 39 `no_image.tsv` contradictions are
  Bulgarian provinces doing exactly that. Three signals, none of them a name guess on its own -
  the capital's own stored article showing the very file (:data:`STATE_CAPITAL`), the file
  already being **another region's card** (:data:`STATE_DUPLICATE`; `BGR.21_1` Sofia Province's
  infobox names the deck's flag for `BGR.5_1` Sofia City Province, and the city is not even in
  the province), and a filename that names the capital or a settlement while not naming the
  region (:data:`STATE_LOOK`, which is a look rather than a verdict).

  **All three know that a filename can say whose it is** (:func:`names_the_region`), or they
  would take real flags away: the capital's-article rule alone refuses `Flag of Jalapa Department,
  Guatemala.svg` and four more like it, because a city's article ordinarily shows its
  department's flag as context. So a filename carrying the **unit type** overrides that
  evidence, and a filename carrying the region's **name in any language it goes by** overrides
  the weaker one - thirteen Latvian municipalities are named only in Latvian, `Bauskas novads
  COA.svg`. The type and the name are separate tests because a region named after its capital -
  Silistra, Sofia, Praia - puts its own name in the city's filename too, so only the type
  distinguishes them.
  **All three read the region's own Wikidata item first** (`own_files` in :func:`scan`). A file
  the region's *own* `P41`/`P94` names is the region's, whoever else shows it, and no evidence
  about a capital can outrank that - without it Guatemala's Sacatepéquez and Escuintla lose their
  own `P94` arms to a city article showing them, and five Latvian municipalities theirs to a
  genitive. Two more ways out of the capital's-article evidence, measured on 2026-09-17: a
  filename naming the region where no capital's name can be confused with it
  (:func:`names_the_region_not_the_capital`), and the type word in the country's own language
  (`type_words.tsv`, :func:`names_the_type`). Over the 44 capital refusals the three lift 15 and
  cost **no correct refusal**: every Bulgarian province flag, every Luxembourg canton and the
  Dominican `San Juan Old Shield.svg` stay refused.

- **An editor's comment beside the parameter is read as a refusal** (:data:`STATE_COMMENT`).
  :func:`infobox_files` strips comments, which is right for Orkhon's `image_shield` and wrong
  here: Navassa's wikitext says "Navassa does NOT have an official local flag, do NOT add one."
  immediately before the parameter. :func:`commented` reads that back - but only a comment that
  is *about the picture*, because reading any nearby comment as a refusal sets 20 flags aside,
  18 of them for a template's own section headers (`<!-- images and maps --------- -->`).
- **A region ruled to have no flag is left alone** (:data:`STATE_RULED`). `no_image.tsv` says a
  file always outranks a ruling, so staging one would be defensible - but it would also settle,
  by a script, the 39 contradictions reserved for a person. They are listed and skipped.
- **A filename that reads as branding withholds the file and settles nothing**
  (:data:`STATE_LOGO`, :data:`DETAIL_LOGO`). As a verdict it is wrong on 36 of its own 66 rows
  (read 2026-09-17). `Logo-conseil-rabat.jpg` and `Logo-conseil-laayoune.jpg`
  are the proof that no filename can do better: one series, one country, one naming template,
  and one of them is a crowned coat of arms. So the word only keeps the file out of an
  automatic fetch; what lifts it is a ruling in `assets/notes/choices.tsv`, per file, with the
  picture described. Being a look rather than a verdict is also why the regex could be widened
  to `Rakhinelogo.jpg` and `Slogan of Busan is good.svg` - a look that catches more costs
  attention, a verdict that catches more costs pictures.
- **The provenance is written down.** `sources.tsv` gets :data:`INFOBOX_NOTE`, naming the
  article and the revision the file was read from, so an infobox-sourced file and a
  Wikidata-sourced one stay tellable apart long after the run.

**One download per file.** Every candidate goes to the store under its own Commons name, chosen
or not, and a staged file is *copied* from the store rather than fetched again - which is what
makes the run resumable in the only way that matters, since the expensive half is the network.
"""

from __future__ import annotations

import csv
import io
import json
import re
import time
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from urllib.parse import unquote

import requests

from .wikidata import ENDPOINT, USER_AGENT, current_code
from . import safewrite
from . import judgements as _judgements
from . import datasets

WIKIPEDIA_API = "https://en.wikipedia.org/w/api.php"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
REPORT_FILE = "infobox.json"
REJECTED_FILE = "rejected.tsv"
REJECTED_COLUMNS = ("code", "role", "filename", "reason", "evidence", "date")
# Where the table used to live, keyed on the staging directory. Relative to the working
# directory, which is the repository root for every entry point this project has.
OLD_REJECTED_PATH = datasets.path() / "commons" / REJECTED_FILE

PAUSE_SECONDS = 1.5
TIMEOUT_SECONDS = 180
TITLE_BATCH = 50              # the API's own ceiling for titles per request
ARTICLE_BATCH = 150           # codes per SPARQL request

# Parameter names, in the order they are tried. Measured on the 55 regions of the module
# docstring: `image_flag` on all 55 pages, `image_shield` on 44, `image_coat` on 4. The rest cover
# templates those pages do not use, such as the country and Russian federal subject infoboxes.
FLAG_PARAMS = ("image_flag", "flag", "flag_image", "image flag", "flagimage")
ARMS_PARAMS = ("image_shield", "image_coat", "image_coat_of_arms", "coat_of_arms",
               "coat of arms", "image_coa", "coa", "shield", "arms", "image_arms")
ROLE_PARAMS = {"flag": FLAG_PARAMS, "arms": ARMS_PARAMS}
ROLE_FIELD = {"flag": "flag1", "arms": "emblem1"}

AGREE = "agree"
DISAGREE = "disagree"                      # both have one, and they differ
OFFERS_REJECTED = "infobox-shows-a-file-we-set-aside"
OFFERS_NEW = "infobox-offers-a-file-we-lack"
NO_INFOBOX_FILE = "no-infobox-file"        # the article shows none for this role
NO_ARTICLE = "no-article"                  # no English Wikipedia article for the region
NOTHING = "nothing-to-compare"             # neither side has a file
VERDICTS = (AGREE, DISAGREE, OFFERS_REJECTED, OFFERS_NEW, NO_INFOBOX_FILE, NO_ARTICLE,
            NOTHING)

# The verdicts a person should see.
QUESTIONS = (DISAGREE, OFFERS_REJECTED, OFFERS_NEW)

REASON_REJECTED = "ruled `reject` after comparison with English Wikipedia's infobox"
RULING_REJECT = "reject"            # questions.REJECT, kept here to avoid an import cycle

# The image score at or above which two images *plainly differ*. Evidence, never a trigger:
# identical designs in two files scored at most 34.4 on the 55 regions, but over the whole download
# 6 of 12 pairs above this line were correct files - civil against state flags, lesser against
# greater arms, one design drawn twice - so it orders the review and decides nothing.
CLEARLY_DIFFERENT_AT = 100.0
COMPARE_SIZE = 128
BLOCK = 16


@dataclass(frozen=True)
class Comparison:
    code: str
    role: str                  # "flag" or "arms"
    ours: str                  # the staged Commons filename, or empty
    infobox: str               # the file the infobox shows, or empty
    verdict: str
    article: str = ""
    score: float | None = None  # worst-block image difference, where images were compared

    @property
    def clearly_different(self) -> bool:
        """The images plainly differ. Says nothing about which one is right."""
        return (self.verdict == DISAGREE and self.score is not None
                and self.score >= CLEARLY_DIFFERENT_AT)


# --- reading an infobox ---------------------------------------------------------

COMMENT = re.compile(r"<!--.*?-->", re.S)


# Every wiki names the File namespace in its own language, and a value pasted from one carries
# that name - `ファイル:`, `Archivo:`, `Fichier:`, `Bestand:`, `ملف:`. Measured 2026-09-16 over
# the stored pages: **585 of 15,990 infobox values** carry an alias, English pages included, and
# a surviving one silently defeats every filename comparison in this module - the
# already-another-region's-card check and the capital's-file check both compare names.
#
# **Named, not guessed.** Taking off any single-word prefix is wrong: one stored value begins
# `Quarterly:`, which is heraldic prose and not a namespace, and stripping it would invent a
# different filename. So a Latin-script
# prefix has to be one of these, and anything else is only stripped when it carries no ASCII
# letter at all - which is every non-Latin wiki's alias and nothing a Commons title starts with.
FILE_NAMESPACE_ALIASES = frozenset({
    "file", "image", "datei", "fichier", "archivo", "arquivo", "bestand", "afbeelding",
    "ficheiro", "fitxer", "fitxategi", "plik", "soubor", "súbor", "subor", "kép", "kep",
    "dosya", "berkas", "tập tin", "tap tin", "bild", "fil", "billede", "mynd", "skrá", "skra",
    "tiedosto", "kuva", "immagine", "slika", "datoteka", "attēls", "attels", "vaizdas",
    "dosiero", "fișier", "fisier", "media",
})
NON_LATIN_PREFIX = re.compile(r"^[^\sA-Za-z:/\\|\[\]{}]{1,32}$")


def _without_namespace(text: str) -> str:
    """`ファイル:Flag.svg` -> `Flag.svg`; `Bandera de Lima: Peru.svg` untouched."""
    head, separator, tail = text.partition(":")
    name = head.strip()
    if not separator or not name or "/" in name:
        return text
    if name.lower() in FILE_NAMESPACE_ALIASES or NON_LATIN_PREFIX.match(name):
        return tail.strip()
    return text


def normalise(name: str) -> str:
    """A filename as Commons would title it, from however an infobox happened to write it.

    Infoboxes write `File:Flag.svg`, `[[File:Flag.svg|20px]]`, `Flag_of_X.svg`, and
    percent-encodings; Commons treats underscores as spaces and the first letter as
    case-insensitive. Two spellings of one file must compare equal, or the comparison
    reports disagreements that are only typography - and that includes a value carrying
    another wiki's name for the File namespace (:data:`NAMESPACE_ALIAS`).
    """
    text = unquote(str(name or "")).strip()
    text = re.sub(r"^\[\[|\]\]$", "", text).strip()
    text = text.split("|", 1)[0]
    text = _without_namespace(text.strip())
    text = re.sub(r"[_\s]+", " ", text).strip()
    return text[:1].upper() + text[1:] if text else ""


def infobox_files(wikitext: str, params=None) -> dict[str, str]:
    """``{"flag": filename, "arms": filename}`` from a page's lead, empty where absent.

    Comments are stripped first. Orkhon's `image_shield` holds nothing but
    `<!--Is this the COA of the capital city...`, which a naive read takes for a filename.
    Only a value that looks like an image file counts: a parameter holding a template or
    prose is not a flag.

    ``params`` defaults to :data:`ROLE_PARAMS`, which is what the *comparison* reads - shield,
    coat and arms only, for the reason in the module docstring. The offers scan passes
    :data:`OFFER_PARAMS`, which is wider (:data:`EMBLEM_PARAMS`).
    """
    text = COMMENT.sub("", wikitext or "")
    out = {"flag": "", "arms": ""}
    for role, names in (params or ROLE_PARAMS).items():
        for name in names:
            pattern = r"\|\s*" + re.escape(name).replace(r"\ ", r"[ _]") + r"\s*=\s*([^\n|}]*)"
            match = re.search(pattern, text, re.IGNORECASE)
            if not match:
                continue
            value = normalise(match.group(1))
            if re.search(r"\.(svg|png|jpe?g|gif|tiff?|webp)$", value, re.IGNORECASE):
                out[role] = value
                break
    return out


# --- the comparison -------------------------------------------------------------


def compare(code: str, role: str, ours: str, set_aside, infobox: str, canonical,
            article: str = "") -> Comparison:
    """One region and role. ``canonical`` maps a filename to where Commons redirects it."""
    def canon(name):
        name = normalise(name)
        return canonical.get(name, name) if name else ""

    mine, theirs = canon(ours), canon(infobox)
    rejected = {canon(n) for n in set_aside if n}
    if not article:
        verdict = NO_ARTICLE
    elif not mine and not theirs:
        verdict = NOTHING
    elif not theirs:
        verdict = NO_INFOBOX_FILE
    elif not mine:
        verdict = OFFERS_REJECTED if theirs in rejected else OFFERS_NEW
    else:
        verdict = AGREE if mine == theirs else DISAGREE
    return Comparison(code, role, normalise(ours), normalise(infobox), verdict, article)


# --- what is staged, read back ----------------------------------------------------


COMPARED_ROLES = ("flag", "arms")     # what this module compares; a seal has no `P94` to differ from


def parse_staged_name(basename: str, roles=None) -> tuple[str, str] | None:
    """``(code, role)`` for a staged file's name, or ``None`` - for **every** role suffix.

    The suffixes come from :data:`commons.ROLE_SUFFIX`, so `-e2` parses as a seal here rather
    than being invisible: hardcoding `-(f|e)1` would make all 111 staged seals unreachable by a
    ruling. ``roles`` narrows it back
    where a caller really does mean only some - the comparison does, :data:`COMPARED_ROLES`.
    """
    from .commons import ROLE_SUFFIX

    match = re.match(r"^(.+)-([A-Za-z]\d)\.[A-Za-z0-9]+$", basename)
    if not match:
        return None
    role = {suffix: name for name, suffix in ROLE_SUFFIX.items()}.get(match.group(2))
    if role is None or (roles is not None and role not in roles):
        return None
    return match.group(1), role


def staged(directory: Path, roles=COMPARED_ROLES) -> dict[tuple[str, str], str]:
    """``(code, role) -> the Commons filename`` for every file in a staging folder.

    Read from `sources.tsv`, whose `source` column is the Commons file page - so this works on
    any download already finished, which is the point of running it retroactively.

    ``roles`` defaults to the two this module compares; ``None`` reads every role, which is
    what a ruling carried out by `--reject` needs (:mod:`src.discard`).
    """
    path = Path(directory) / "sources.tsv"
    if not path.exists():
        return {}
    out = {}
    for row in csv.DictReader(io.open(path, encoding="utf-8-sig"), delimiter="\t"):
        parsed = parse_staged_name(row.get("file", ""), roles)
        if parsed is None:
            continue
        out[parsed] = normalise(row.get("source", "").rsplit("File:", 1)[-1])
    return out


def set_aside(report_rows) -> dict[tuple[str, str], list[str]]:
    """``(code, role) -> filenames the fetch set aside``, from `reports/commons.json`."""
    out: dict[tuple[str, str], list[str]] = {}
    for row in report_rows:
        if row.get("set_aside"):
            out.setdefault((row["code"], row["role"]), []).append(row["filename"])
    return out


# --- rejecting retroactively ------------------------------------------------------


def rulings(questions) -> dict[tuple[str, str], str]:
    """``(code, field) -> verdict`` for the questions a person has settled."""
    return {(q.code, q.field): q.verdict for q in questions if q.verdict}


class RejectedTableProblem(ValueError):
    pass


def table_path(notes_file: Path | None) -> Path | None:
    """The one ruling table, beside the notes file - never inside a staging directory."""
    return Path(notes_file).parent / REJECTED_FILE if notes_file else None


def load_rejected(path: Path | None, old: Path | None = OLD_REJECTED_PATH
                  ) -> list[dict[str, str]]:
    """The rulings, from the one table. A table left at the old path refuses the read.

    `old` is where the table used to live, *inside* a staging directory: a caller holding one
    passes that folder's own `rejected.tsv`, so a second fallback folder is covered as well as
    the historical `data/commons`. Refusing rather than folding it in is the choice made in the
    module docstring: it names the file and stops, so the rulings in it are merged by a person
    once instead of living on in a second file nobody reads.
    """
    old = Path(old) if old else None
    if old is not None and old.exists():
        raise RejectedTableProblem(
            f"{old} is the old per-staging-directory ruling table; the rulings now live in "
            f"{path}. Merge its rows into that file and delete it.")
    if path is None or not Path(path).exists():
        return []
    return list(csv.DictReader(io.open(path, encoding="utf-8-sig"), delimiter="\t"))


def rejected_files(path: Path | None, old: Path | None = OLD_REJECTED_PATH
                   ) -> set[tuple[str, str, str]]:
    """``(code, role, filename)`` that must not be staged again. For the fetch to honour."""
    return {(r["code"], r["role"], normalise(r["filename"])) for r in load_rejected(path, old)}


def image_difference(path_a: Path, path_b: Path, scratch: Path) -> float:
    """The worst 16x16 block of difference between two images, 0 (same) to 255.

    Composited on white, squared to 128px and softened, so antialiasing and a PNG-versus-SVG
    render do not count. A *local* worst rather than a mean, because a mean ranks two
    different Estonian county flags - identical but for a small shield - as closer than one
    coat of arms in two files. Even so it measures how much two pictures differ, not which is
    right: see :data:`CLEARLY_DIFFERENT_AT`, and why nothing is ever removed on it.
    """
    from PIL import Image, ImageChops, ImageFilter

    from .assets import AssetSpec, prepare

    def load(path: Path):
        out = Path(scratch) / (path.stem + "-compare.png")
        prepare(path, out, AssetSpec(height_px=COMPARE_SIZE * 2), keyline=False)
        image = Image.open(out).convert("RGBA")
        white = Image.new("RGBA", image.size, (255, 255, 255, 255))
        image = Image.alpha_composite(white, image).convert("RGB")
        return image.resize((COMPARE_SIZE, COMPARE_SIZE), Image.LANCZOS).filter(
            ImageFilter.GaussianBlur(1.5))

    Path(scratch).mkdir(parents=True, exist_ok=True)
    diff = ImageChops.difference(load(Path(path_a)), load(Path(path_b))).convert("L")
    worst = 0.0
    for x in range(0, COMPARE_SIZE, BLOCK):
        for y in range(0, COMPARE_SIZE, BLOCK):
            histogram = diff.crop((x, y, x + BLOCK, y + BLOCK)).histogram()
            worst = max(worst, sum(i * n for i, n in enumerate(histogram)) / (BLOCK * BLOCK))
    return round(worst, 1)


def score(comparisons, staging: Path, cache: Path, session=None) -> list[Comparison]:
    """Compare the images behind every disagreement. Nothing else is downloaded.

    The infobox's file goes into ``cache``, never into ``staging`` - it is fetched to be looked
    at, not to be used. A download or render that fails leaves the score empty.
    """
    from .commons import FileServer, addresses

    http = session or requests.Session()
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)

    def cached(name: str) -> Path:
        return cache / re.sub(r"[^\w.\-]", "_", name)

    def staged_file(c: Comparison) -> Path | None:
        return next((p for p in Path(staging).glob(f"{c.code}-{'f1' if c.role == 'flag' else 'e1'}.*")), None)

    wanted = [c.infobox for c in comparisons
              if c.verdict == DISAGREE and not cached(c.infobox).exists() and staged_file(c) is not None]
    try:
        where = addresses(wanted, http)
    except Exception:                            # noqa: BLE001 - as a failed download: every score stays empty
        where = {}
    server = FileServer(http)
    out: list[Comparison] = []
    for c in comparisons:
        if c.verdict != DISAGREE:
            out.append(c)
            continue
        ours = staged_file(c)
        theirs = cached(c.infobox)
        value = None
        try:
            if ours is not None:
                if not theirs.exists():
                    theirs.write_bytes(server.read(where[c.infobox]))
                value = image_difference(ours, theirs, cache / "compare")
        except Exception:                        # noqa: BLE001 - any failure means "unsure"
            value = None
        out.append(Comparison(c.code, c.role, c.ours, c.infobox, c.verdict, c.article, value))
    return out


def reject(directory: Path, table: Path, comparisons, settled, today: str) -> list[Comparison]:
    """Remove every staged file a person has ruled `reject`, record why, and return them.

    **Only a ruling removes a file** - never the image score. Over the whole download half the
    pairs scoring above :data:`CLEARLY_DIFFERENT_AT` were correct files, so a score that
    removed them would have been a confident way to damage the deck.

    ``settled`` is :func:`rulings` over `questions.tsv`. Any other verdict, and no verdict,
    keeps the file. A file already recorded as rejected is not recorded twice, so running this
    again after another fetch is safe.

    ``directory`` is the staging folder files are unlinked from and whose `sources.tsv` rows go
    with them; ``table`` is the one ruling table, which is not in it (:func:`table_path`).
    """
    directory = Path(directory)
    table = Path(table)
    old = directory / REJECTED_FILE
    already = rejected_files(table, old)
    now = staged(directory)
    removed: list[Comparison] = []
    cleared: set[tuple[str, str]] = set()
    for c in comparisons:
        if not c.ours:
            continue
        if settled.get((c.code, ROLE_FIELD[c.role])) != RULING_REJECT:
            continue
        # The ruling was made about one file. If a fetch has since staged another in that slot,
        # it is not the file anybody looked at, and it stays.
        if normalise(now.get((c.code, c.role), "")) != normalise(c.ours):
            continue
        suffix = "f1" if c.role == "flag" else "e1"
        for path in directory.glob(f"{c.code}-{suffix}.*"):
            if path.name != "sources.tsv":
                path.unlink()
        cleared.add((c.code, c.role))
        if (c.code, c.role, normalise(c.ours)) not in already:
            removed.append(c)

    # Rows are dropped for every cell cleared, not only newly recorded ones. A file rejected
    # before and fetched again - by a fetch that did not yet read `rejected.tsv` - is unlinked
    # here a second time, and leaving its attribution row behind would orphan it.
    if cleared:
        _drop_source_rows(directory, cleared)
    if not removed:
        return []

    record_rejections(table, [
        {"code": c.code, "role": c.role, "filename": c.ours, "reason": REASON_REJECTED,
         "evidence": (f"infobox {c.infobox or '(none)'}; "
                      f"image difference {c.score if c.score is not None else 'not compared'}"),
         "date": today}
        for c in removed], old)
    return removed


def record_rejections(table: Path, rows, old: Path | None = OLD_REJECTED_PATH) -> Path:
    """Add rows to the one ruling table, keeping every row already in it exactly as it is.

    A rejection already recorded is not recorded twice (:func:`rejected_files` keys on
    *(code, role, filename)*), and a reason somebody wrote is never overwritten by a later
    run's - the same never-rewrite rule the other hand-made tables keep.
    """
    table = Path(table)
    existing = load_rejected(table, old)
    already = {(r["code"], r["role"], normalise(r["filename"])) for r in existing}
    fresh = [dict(r) for r in rows
             if (r["code"], r["role"], normalise(r["filename"])) not in already]
    if not fresh:
        return table
    table.parent.mkdir(parents=True, exist_ok=True)
    with safewrite.text_file(table, encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=REJECTED_COLUMNS, delimiter="\t",
                                lineterminator="\n")
        writer.writeheader()
        writer.writerows(sorted(existing + fresh, key=lambda r: (r["code"], r["role"])))
    return table


def _drop_source_rows(directory: Path, cells) -> None:
    """Remove the attribution rows of rejected files, keeping every other row as it was."""
    path = Path(directory) / "sources.tsv"
    if not path.exists():
        return
    rows = list(csv.reader(io.open(path, encoding="utf-8-sig"), delimiter="\t"))
    kept = [rows[0]]
    for row in rows[1:]:
        parsed = parse_staged_name(row[0], None) if row else None
        if parsed is not None and parsed in cells:
            continue
        kept.append(row)
    with safewrite.text_file(path, encoding="utf-8-sig", newline="") as handle:
        csv.writer(handle, delimiter="\t", lineterminator="\n").writerows(kept)


# --- the network ----------------------------------------------------------------


def _get(http, url, params=None, accept=None):
    """GET with backoff on the codes Wikimedia uses for overload, and no retry otherwise."""
    from .commons import wait_for

    headers = {"User-Agent": USER_AGENT}
    if accept:
        headers["Accept"] = accept
    for attempt in range(5):
        response = http.get(url, params=params, headers=headers, timeout=TIMEOUT_SECONDS)
        if response.status_code not in (429, 502, 503, 504):
            response.raise_for_status()
            return response
        time.sleep(wait_for(response, attempt, url))
    response.raise_for_status()
    return response


ARTICLE_QUERY = """
SELECT ?code ?article WHERE {{
  VALUES ?code {{ {values} }}
  ?item wdt:{idprop} ?code .
  {current}
  ?article schema:about ?item ; schema:isPartOf <https://en.wikipedia.org/> .
}}
"""


def articles(keys: dict[str, str], idprop: str, session=None) -> dict[str, str]:
    """``our code -> English Wikipedia title``, through Wikidata's sitelinks - never a name."""
    http = session or requests.Session()
    back = {external: ours for ours, external in keys.items()}
    externals = sorted(back)
    out: dict[str, str] = {}
    for start in range(0, len(externals), ARTICLE_BATCH):
        batch = externals[start:start + ARTICLE_BATCH]
        body = ARTICLE_QUERY.format(values=" ".join(f'"{c}"' for c in batch), idprop=idprop,
                                    current=current_code(idprop))
        response = _get(http, ENDPOINT, {"query": body, "format": "json"},
                        "application/sparql-results+json")
        for row in response.json()["results"]["bindings"]:
            ours = back.get(row["code"]["value"])
            if ours:
                title = row["article"]["value"].rsplit("/wiki/", 1)[-1]
                out[ours] = unquote(title).replace("_", " ")
        time.sleep(PAUSE_SECONDS)
    return out


def leads(titles, session=None) -> dict[str, str]:
    """``title -> the wikitext of its lead section``, where the infobox lives.

    `rvsection=0` works with many titles at once - checked, since it is not obvious it would -
    and returns roughly a third of the full wikitext.
    """
    http = session or requests.Session()
    names = list(dict.fromkeys(titles))
    out: dict[str, str] = {}
    for start in range(0, len(names), TITLE_BATCH):
        batch = names[start:start + TITLE_BATCH]
        response = _get(http, WIKIPEDIA_API, {
            "action": "query", "format": "json", "formatversion": "2", "prop": "revisions",
            "rvprop": "content", "rvslots": "main", "rvsection": "0", "redirects": "1",
            "titles": "|".join(batch)})
        query = response.json().get("query", {})
        # A title can arrive normalised and then redirected; walk both back to what we asked.
        back = {x["to"]: x["from"] for x in query.get("redirects", [])}
        normal = {x["to"]: x["from"] for x in query.get("normalized", [])}
        for page in query.get("pages", []):
            revisions = page.get("revisions") or []
            if not revisions:
                continue
            title = page["title"]
            title = back.get(title, title)
            title = normal.get(title, title)
            out[title] = revisions[0].get("slots", {}).get("main", {}).get("content", "")
        time.sleep(PAUSE_SECONDS)
    return out


def canonical(filenames, session=None) -> dict[str, str]:
    """``filename -> the file Commons redirects it to``, for names that redirect."""
    http = session or requests.Session()
    names = [n for n in dict.fromkeys(normalise(f) for f in filenames) if n]
    out: dict[str, str] = {}
    for start in range(0, len(names), TITLE_BATCH):
        batch = names[start:start + TITLE_BATCH]
        response = _get(http, COMMONS_API, {
            "action": "query", "format": "json", "formatversion": "2", "redirects": "1",
            "titles": "|".join("File:" + n for n in batch)})
        query = response.json().get("query", {})
        normal = {normalise(x["to"]): normalise(x["from"]) for x in query.get("normalized", [])}
        for hop in query.get("redirects", []):
            source = normalise(hop["from"])
            out[normal.get(source, source)] = normalise(hop["to"])
        time.sleep(PAUSE_SECONDS)
    return out


def merged(saved, codes, comparisons) -> list[Comparison]:
    """The saved report with every row for ``codes`` replaced by ``comparisons``.

    Replaced per *region*, not per row: a region compared again may have lost a role - its
    file rejected, its emblem gone - and a row kept from the old report would describe a file
    that is no longer staged.
    """
    fresh = set(codes)
    return [c for c in saved if c.code not in fresh] + list(comparisons)


def write_report(comparisons, reports_dir: Path) -> Path:
    path = Path(reports_dir) / REPORT_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = sorted((asdict(c) for c in comparisons), key=lambda r: (r["code"], r["role"]))
    path.write_text(json.dumps({"rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def load_report(reports_dir: Path) -> list[Comparison]:
    path = Path(reports_dir) / REPORT_FILE
    if not path.exists():
        return []
    return [Comparison(**row) for row in json.loads(path.read_text(encoding="utf-8"))["rows"]]


# --- the file only the infobox names ----------------------------------------------
#
# The list is built from the Wikipedia mirror, never from the network, so it can be rebuilt and
# argued with offline. What acts on it is `cli._fetch_infobox`.

OFFERS_FILE = "infobox_offers.tsv"
OFFERS_COLUMNS = ("code", "role", "name", "country", "file", "format", "state", "detail",
                  "article", "wiki", "pageid", "revid", "layers")

STATE_OFFER = "offer"                 # nothing in any layer, nothing rules it out
STATE_RULED = "ruled-no-image"        # `no_image.tsv` says the region has none: a person's call
STATE_REJECTED = "rejected"           # already ruled `reject`; it must not come back
STATE_COMMENT = "editors-comment"     # the wikitext says, beside the parameter, not to add one
STATE_CAPITAL = "the-capitals-file"   # the region's capital's own article shows this very file
STATE_DUPLICATE = "another-regions"   # the file is already some other region's card
STATE_OWN_CARD = "its-other-card"     # the file is already this region's card in the other role
STATE_LOOK = "names-the-capital"      # the filename reads as a town's, not the region's
STATE_LOGO = "logo-or-wordmark"       # the filename reads as branding: a look, never a verdict
STATE_ASKED = "open-question"         # nothing refuses it, but a question on the cell is unanswered
STATE_PLACEHOLDER = "placeholder"     # a stand-in image an infobox shows where it has no picture
STATE_NOT_CURRENT = "not-current"     # the filename (or a Commons category) says it is not current
STATES = (STATE_OFFER, STATE_RULED, STATE_REJECTED, STATE_PLACEHOLDER, STATE_NOT_CURRENT,
          STATE_COMMENT, STATE_CAPITAL, STATE_DUPLICATE, STATE_OWN_CARD, STATE_LOOK, STATE_LOGO,
          STATE_ASKED)

# **A placeholder is no region's picture** (2026-10-19): an infobox template may show a stand-in
# where an article has no flag or arms - `Flag of None.svg`, `No flag.svg`, `Blank.png`, `Coat of
# arms placeholder.svg`. A verdict, not a look: it says the file is not a flag or emblem at all.
# **Named, never guessed**: the files by exact title (:func:`normalise`d, so case and underscores do
# not matter), and the one self-describing word, `placeholder`, bounded by letters. Measured
# 2026-10-19 over every stored English lead infobox (3,912 pages), the Commons store, the category
# walk's cache and both offers lists (9,814 names): **none occurs yet**, so the list is the forms
# English Wikipedia's templates are known to use, kept short; a broader word (`blank`, `none`,
# `unknown`, `no flag`) was measured and refused - `Unknown Flag of the Popular Mobilization
# Forces.png` is a real flag, and `no[ _]flag` matches `Ticino_Flag`.
PLACEHOLDER_FILES = frozenset({
    "Flag of None.svg", "No flag.svg", "Blank.png", "Blank.svg",
})
PLACEHOLDER_WORD = re.compile(r"(?<![a-z])placeholders?(?![a-z])", re.IGNORECASE)
DETAIL_PLACEHOLDER = "a placeholder image, not the region's flag or emblem"


def is_placeholder(filename: str) -> bool:
    """Is this file a stand-in image rather than a picture of anything (:data:`PLACEHOLDER_FILES`)?"""
    name = normalise(filename)
    return (name.casefold() in {n.casefold() for n in PLACEHOLDER_FILES}
            or bool(PLACEHOLDER_WORD.search(name)))


# **The scan says what `--fetch-infobox` will do about a file that is not current** (2026-10-19).
# The fetch runs every offer through `commons.choose`, whose filename rule (:data:`commons.NOT_CURRENT`:
# hypothetical, proposed, historic, former, old, variant, a bracketed year opening a range...) sets
# it aside, and through `commons.apply_categories` (:data:`commons.NOT_CURRENT_CATEGORY`); the scan
# read neither, so Andorra's six `Hypothetical flag of X.svg` stood as `open-question` offers that
# the fetch would only have refused. **The same two regexes, never a second standard**, and the
# fetch's own treatment of them: evidence about the file, which a person's `choices.tsv` row for
# this very file outranks (`commons.apply_choices`, `commons.choose_offered`) and a `reject` does
# not - so the state sits after `rejected`, `placeholder` and the choice, and first among the
# rest, as the category walk orders its `not-current` (`commons.judge_walk`): what the file itself
# says before whose it is. `PROPOSAL_CATEGORY` and `PAST_POLITY_CATEGORY` are left out, as the
# Wikidata fetch leaves them out: they are the walk's, whose candidates nothing vouches for.
def not_current(filename: str, categories=()) -> str:
    """Why the fetch would set this file aside as not current, or empty (:data:`STATE_NOT_CURRENT`).

    ``categories`` are the file's Commons categories where the caller has them offline (the
    category walk's cache); the scan never asks the network.
    """
    from .commons import (NOT_CURRENT, NOT_CURRENT_CATEGORY, SET_ASIDE_CATEGORY,
                          SET_ASIDE_NOT_CURRENT)

    if NOT_CURRENT.search(normalise(filename)):
        return SET_ASIDE_NOT_CURRENT
    hits = [c for c in categories or () if NOT_CURRENT_CATEGORY.search(str(c))]
    return f"{SET_ASIDE_CATEGORY}: {hits[0]}" if hits else ""

# Why `--fetch-infobox` did not stage a file although the offers list offered it: a question was
# opened on the cell after the scan - usually by somebody reading that very list.
SET_ASIDE_ASKED = "an open question in questions.tsv; rule on it first"

# The picture fields of `questions.tsv`, and the role each one names.
_PICTURE_FIELD = re.compile(r"(flag|emblem)[1-5]")


def asked(questions) -> dict[tuple[str, str], str]:
    """``(code, asset role) -> the pending question, described`` for every picture field nobody has
    decided yet - the input :func:`scan` and :func:`hold_asked` hold a file back on.

    Per **role**, not per slot: a file offered here fills a role that is empty, so a question on
    any of that role's fields is a question about what goes there. The `...Full` twins are
    generated and never asked about; they do not match.
    """
    from . import questions as questions_mod

    out: dict[tuple[str, str], str] = {}
    for (code, field), question in sorted(questions_mod.pending(questions).items()):
        match = _PICTURE_FIELD.fullmatch(field)
        if match:
            out.setdefault((code, match.group(1)), questions_mod.describe(question))
    return out


def hold_asked(found, asked_roles, choices=None) -> list:
    """Set aside every standing candidate on a role with a pending question, as :func:`scan` does.

    `--fetch-infobox` acts on the offers list, which may be older than the question; this says it
    again against `questions.tsv` as it stands, in the idiom it already uses for `rejected.tsv`. A
    person's choice of this very file is the answer the question was waiting for and releases it
    (``choices`` is `commons.load_choices`). Only an **empty role** is ever gated - every offer is
    one - which is the hold-back's measured boundary: applied to `--fetch-commons`, where the picture
    asked about is usually already on the card, the same gate would have `commons.prune` delete it.
    """
    choices = dict(choices or {})
    out = []
    for candidate in found:
        question = asked_roles.get((candidate.code, ASSET_ROLE.get(candidate.role, "")))
        choice = choices.get((candidate.code, candidate.role))
        if (question and not candidate.set_aside
                and not (choice and normalise(choice[0]) == normalise(candidate.filename))):
            candidate = replace(candidate, set_aside=SET_ASIDE_ASKED, detail=question)
        out.append(candidate)
    return out

# Why an offer stands although a look was against it: the one thing that lifts a look.
STATE_CHOSEN_DETAIL = "chosen by a person in assets/notes/choices.tsv"

# **A reading's choice ranks below a person's** (ruled 2026-09-26 by Jens Nordmark (@nordmarj)).
# A `choices.tsv` row with `by` = `reading` only puts a file forward, as though the page
# were the region's own statement, and every refusal then runs on it; it lifts no look, no
# `no_image.tsv` ruling and no open question, and it never joins ``own_files`` - which would
# switch both capital rules off and let a reading lift `the-capitals-file` and
# `names-the-capital` after all. Every row it produces says where the file came from, whatever
# its state, and a staged one's attribution row says so too (:attr:`Offer.note`).
READING_ORIGIN = "put forward by a reading in assets/notes/choices.tsv"

# **A region coextensive with its capital takes the capital's insignia** (ruled 2026-09-17 by
# Jens Nordmark (@nordmarj)). Every capital rule here assumes the region and its capital
# are two places, and where they are one there is no borrowing to detect: Banaadir *is*
# Mogadishu, the Federal Capital Territory *is* Abuja. Commons calls `Flag of Mogadishu,
# Somalia.svg` the city's flag and is right - and it is also the only flag the region has.
#
# **No file evidence can settle it**, which is why it is a ruling and not a rule: the file, its
# categories and the articles all say "the city's", truthfully, in exactly the words they would
# use if the region were somewhere else. The fact needed is about the *ground*, so it comes from
# somewhere that knows the ground - the region's own stored article **being** the capital's
# article (:data:`SAME_ARTICLE`; Nelson, a unitary authority, has one page for both), or an entry
# here where that does not hold.
#
# **A region's own insignia outranks it**, always: where the region's own `P41`/`P94` names a
# file for the role, the region is not simply the city for the purpose of that picture, and the
# capital's file is not taken (`own_files` in :func:`scan`).
# The rows: assets/notes/card_rulings.tsv, rows `coextensive-capital`.
COEXTENSIVE_WITH_CAPITAL: dict[str, str] = _judgements.loaded()['infobox.COEXTENSIVE_WITH_CAPITAL']

# The evidence a region and its capital are one place, where the mirror can show it.
SAME_ARTICLE = "the region's own article is its capital's article"


def same_article_as_its_capital(title: str, capitals=()) -> bool:
    """Is this region's **own** English article the article about its capital?

    The article is reached by code - the sitelink of the Wikidata item the crosswalk joined -
    so what is compared here is one page against the same row's own `capitalEng` cell, and not a
    name looked up in a dataset. English Wikipedia writes one article about a unitary authority
    and titles it after the town: `NZ-NSN`'s page is `Nelson, New Zealand`, and the encyclopedia
    treating region and city as one subject is exactly the fact the ruling needs.

    A trailing disambiguator is not part of the title - `Nelson, New Zealand`, `Paola, Malta`,
    `Princes Town (region)` - the same rule :func:`capital_names` applies to the cell.

    **Titled after, not merely naming.** `Canton of Grevenmacher` and `Port Louis District` name
    their capitals and are separate articles about separate things, so they are not this.
    """
    from .text import fold_tight

    text = re.sub(r"\s*\([^)]*\)\s*$", "", str(title or "")).strip()
    text = re.sub(r",\s*[^,]+$", "", text).strip()
    folded = fold_tight(text)
    return bool(folded) and any(folded == fold_tight(name) for name in capitals if name)

# The role words this module uses (`flag`, `arms`) against the ones the asset layers and the
# no-image table use (`flag`, `emblem`). Two vocabularies the project already has; mapping them
# in one place beats teaching either one the other's word.
ASSET_ROLE = {"flag": "flag", "arms": "emblem"}

# The parameters the *offers* scan reads for an emblem, against the narrower :data:`ARMS_PARAMS`
# the comparison reads. The two differ for the reason the module docstring gives about seals: a
# seal *against Wikidata's P94 coat of arms* is two kinds of emblem and their disagreement means
# nothing, but a seal on a region whose card has **no emblem at all** is exactly the picture this
# list is for - and the project already stages Wikidata's `P158` seal as an emblem (ruled
# 2026-09-14).
#
# Measured 2026-09-16 over the stored English pages: `image_seal`, `image_blank_emblem` and the
# spaced `image coat of arms` name an emblem for **280 regions that have none and that the
# narrow reader finds nothing for** - four times what every native-language page would add.
# `image coat of arms` alone is 9 Mayotte and Saint-Pierre communes' blasons: the spaced-name
# machinery was already right, the name was simply missing from the list.
#
# The order is the order they are tried, so a coat of arms still beats a seal where both exist.
EMBLEM_PARAMS = ARMS_PARAMS + (
    "image coat of arms", "image_blank_emblem", "blank_emblem", "image blank emblem",
    "image_emblem", "emblem", "image emblem", "image_seal", "seal", "image seal",
)
OFFER_PARAMS = {"flag": FLAG_PARAMS, "arms": EMBLEM_PARAMS}

# How close a picture has to be to the country's own to *be* it. **Not
# `reattribute.MATCH_AT`**, which is 30 and was calibrated for candidates competing for one
# slot; used here it condemned ten real regional flags, and measuring is what showed it:
#
#   the same picture, PNG against SVG   1.7  (Algeria), 2.6  (Antigua's arms)
#   the ten it refused                 19.2 - 28.9  Jersey's parish flags carry the island's
#                                                   saltire, North Macedonia's municipal flags
#                                                   its red and yellow, Delta State's Nigeria's
#   ordinary unrelated region flags    36.5 - 183.4
#
# A flag derived from the national one is ordinary vexillology, the same argument as the ruling
# that a region drawn on its own flag is not the card giving away its answer. 8 sits in the
# empty band between "saved twice" and "resembles", with three times the margin either way.
SAME_PICTURE_AT = 8.0

# A filename that reads as branding rather than a picture. **Ruled 2026-09-16 by Jens Nordmark
# (@nordmarj): a wordmark with no picture under the lettering is not a card**, because masking its lettering leaves
# nothing to teach - the different case from a real emblem whose name cannot be masked cleanly,
# which is kept. They are set aside as their own group rather than mixed into the batch a
# reviewer looks at.
#
# **Wide, because it is a look and not a verdict** (:data:`DETAIL_LOGO`): a look that catches
# more costs a reviewer's attention, where a verdict that catches more costs pictures.
# `\blogos?\b` would miss `Rakhinelogo.jpg`, which has no boundary before the word, and
# `Slogan of Busan is good.svg`, which is a wordmark by another name. Only the
# *leading* boundary is dropped, not the trailing one, so `logotype` and `Rakhinelogo` match
# while `logout`-shaped words do not.
LOGO_OR_WORDMARK = re.compile(r"logos?\b|\blogotype|wordmarks?\b|\bslogans?\b", re.IGNORECASE)

# What the filename look claims, and what it does not. **It is a look, never a verdict**
# (ruled 2026-09-17 by Jens Nordmark (@nordmarj)): read over its own 66 rows it was wrong
# 36 times, and two files of one Moroccan series settle that no filename rule can do better -
# `Logo-conseil-rabat.jpg` is branding and `Logo-conseil-laayoune.jpg` a crowned coat of arms
# with a bird, waves and a camel, named by the same template in the same country on the same
# day. What separates the two sets is whether a coloured device survives when the lettering is
# removed, which a filename cannot carry. So the word withholds the file from an automatic
# fetch and puts it in front of a person; what lifts it is that person's ruling, written into
# `assets/notes/choices.tsv` per file (:data:`STATE_CHOSEN_DETAIL`), never a second regex.
DETAIL_LOGO = ("the filename says logo or wordmark: a look, not a verdict - whether a picture "
               "survives the lettering is a person's call, recorded in choices.tsv")

SET_ASIDE_DUPLICATE = "the file is already another region's card"
SET_ASIDE_OWN_CARD = "the file is already this region's card in the other role"
SET_ASIDE_NATIONAL = "the infobox shows the country's own flag or emblem, not the region's"
SET_ASIDE_NATIONAL_PICTURE = "the same picture as the country's own flag or emblem"
SET_ASIDE_RULED = "ruled to have none in no_image.tsv; the contradiction is a person's to settle"

# The phrase that marks an attribution row as this path's rather than the Wikidata fetch's.
# `commons.prune` and `commons.write_sources` both read it: a fetch that knows nothing about a
# file must leave it, and its row, exactly where they are.
INFOBOX_MARKER = "English Wikipedia's infobox"
INFOBOX_NOTE = ("fetched from " + INFOBOX_MARKER + ", which names a file Wikidata does not "
                "({citation}, {article}); not yet checked by a person")
# A reading's choice staged through this path. It keeps the marker: `commons.prune` and
# `commons.write_sources` must leave the file alone exactly as they leave an infobox file.
READING_NOTE = ("put forward by a reading ({citation}) - see assets/notes/choices.tsv - and "
                "staged through the " + INFOBOX_MARKER + " path, which names a file Wikidata "
                "does not; not yet checked by a person")

# How the offline readings cite a stored page, reused so one form means one thing.
CITATION = "wiki:{wiki}:{pageid}@{revid}"


@dataclass(frozen=True)
class Offer:
    """One region and role whose only flag or emblem is the one an infobox names."""

    code: str
    role: str                  # "flag" or "arms"
    name: str                  # the region as a person would recognise it
    country: str               # its alpha-3
    file: str                  # the Commons filename, normalised
    format: str                # its extension, lowercased
    state: str
    detail: str = ""
    article: str = ""
    wiki: str = "en"
    pageid: str = ""
    revid: str = ""
    layers: str = ""           # what the asset layers hold for this region today

    @property
    def citation(self) -> str:
        return CITATION.format(wiki=self.wiki, pageid=self.pageid, revid=self.revid)

    @property
    def note(self) -> str:
        if READING_ORIGIN in self.detail:
            return READING_NOTE.format(citation=self.citation)
        return INFOBOX_NOTE.format(citation=self.citation, article=self.article)


def offer_extension(filename: str) -> str:
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


# --- which infobox, and what the editors wrote beside it ---------------------------

INFOBOX_START = re.compile(r"\{\{\s*Infobox[ _]", re.IGNORECASE)
SECTION = re.compile(r"^==", re.M)

# How close an editor's comment has to sit to a flag parameter to be about it. Measured over
# the 39 no_image contradictions: the two rows carrying one are Navassa's "Navassa does NOT
# have an official local flag, do NOT add one." and Wake Island's "not official flag?", both
# immediately beside the parameter, and both saying the ruling was right.
COMMENT_WINDOW = 160

# A filename word that describes a settlement rather than a region.
SETTLEMENT_WORD = re.compile(r"\b(?:municipality|municipal|obshtina|city|ciudad|town)\b", re.IGNORECASE)

# A comment that is *about the picture* rather than template boilerplate. Measured over the
# whole list: reading any nearby comment as a refusal sets aside 20 flags, and 18 of them are a
# template's own section headers - `<!-- images and maps --------- -->`, `<!-- ISO 639-2 code
# e.g. "fr" for French. -->`, `<!-- location -->`. So a refusal has to say so: a negation *and*
# a word about the image or its officialness, which is exactly how the two real ones read -
# Navassa's "does NOT have an official local flag, do NOT add one" and Wake's "not official flag?".
REFUSAL_WORD = re.compile(r"\b(?:no|not|none|never|don'?t|doesn'?t|isn'?t|without)\b", re.IGNORECASE)
IMAGE_WORD = re.compile(r"\b(?:flags?|coats?|arms|emblems?|seals?|official)\b", re.IGNORECASE)


def lead(wikitext: str) -> str:
    """Everything before the first section heading - what the network path fetches as well."""
    text = str(wikitext or "")
    match = SECTION.search(text)
    return text[:match.start()] if match else text


def lead_infobox(wikitext: str) -> str:
    """The **first** `{{Infobox ...}}` of a page's lead, braces matched; else the lead itself.

    Reading the whole page is a defect: `KI-G`'s "flag" would come from a *second*
    `{{Infobox country}}` for the Gilbert Islands Colony, `year_end = 1979`, further down the
    article, while its own `{{Infobox islands}}` names no flag at all. A predecessor
    polity's infobox is not the region's, and reading past the first one is how one gets taken
    for the other. Bounded by the lead as well as by the first template, so this agrees with
    :func:`leads`, which asks the API for section 0 and never sees the rest.
    """
    text = lead(wikitext)
    match = INFOBOX_START.search(text)
    if not match:
        return text
    start, depth, i = match.start(), 0, match.start()
    while i < len(text) - 1:
        if text[i:i + 2] == "{{":
            depth, i = depth + 1, i + 2
        elif text[i:i + 2] == "}}":
            depth, i = depth - 1, i + 2
            if depth == 0:
                return text[start:i]
        else:
            i += 1
    return text[start:]


def commented(wikitext: str, role: str, params=None) -> str:
    """An editor's comment sitting within :data:`COMMENT_WINDOW` characters of the parameter.

    **The strongest refusal signal in the wikitext, and the reader throws it away**: comments
    are stripped before an infobox is parsed, which is right for Orkhon - whose `image_shield`
    is nothing but a comment - and wrong here, because an editor writing "do NOT add one" beside
    the flag parameter is answering exactly the question this list asks. Returned as text so the
    report can quote it; empty when there is none - and empty for a comment that is only a
    template's own section header, which most of them are (:data:`REFUSAL_WORD`).
    """
    text = str(wikitext or "")
    for name in (params or ROLE_PARAMS)[role]:
        pattern = r"\|\s*" + re.escape(name).replace(r"\ ", r"[ _]") + r"\s*="
        match = re.search(pattern, text, re.IGNORECASE)
        if not match:
            continue
        window = text[max(0, match.start() - COMMENT_WINDOW):match.end() + COMMENT_WINDOW]
        for found in COMMENT.finditer(window):
            said = re.sub(r"\s+", " ", found.group(0)[4:-3]).strip()[:200]
            if REFUSAL_WORD.search(said) and IMAGE_WORD.search(said):
                return said
    return ""


def capital_names(cell: str) -> list[str]:
    """The capitals a `capitalEng` cell names: `Sucre / La Paz` is two, `-` is none.

    A trailing qualifier is not part of the name - `Artashat (Armenia)` - which is the same rule
    the capitals report applies.
    """
    out = []
    for part in str(cell or "").split("/"):
        name = re.sub(r"\s*\([^)]*\)\s*$", "", part).strip()
        if name and name != "-":
            out.append(name)
    return out


def _as_names(value) -> list[str]:
    return [value] if isinstance(value, str) else [str(v) for v in (value or ())]


def _stem(filename: str) -> str:
    return filename.rsplit(".", 1)[0] if "." in filename else filename


def _short(path) -> str:
    """A path as the reports write one: relative to the working directory where it can be."""
    return datasets.label(path)


def names_the_type(filename: str, is_type=None, native=()) -> bool:
    """Does the filename carry the **unit type** - department, province, canton, novads?

    This is the half that overrides the capital's-article evidence, and it has to be that half
    alone. A region named after its capital - Silistra, Sofia, Praia - puts its own name in the
    city's filename too, so "the filename names the region" proves nothing there; naming the
    *type* does. `Flag of Jalapa Department, Guatemala.svg` is the department's whoever shows
    it, while `Silistra-coat-of-arms.svg` names only a word the province and its capital share.
    ``is_type`` is `english.Vocabulary.is_type` over `types.tsv`, so the vocabulary stays in the
    data file that owns it.

    ``native`` is the same question in the country's **own language, in the forms it inflects
    into** - `assets/notes/type_words.tsv`, read by :func:`src.notedata.load_type_words`.
    `types.tsv` holds English terms, so `Jēkabpils novada ģerbonis.svg` named a type in no
    vocabulary of English terms, and five Latvian municipalities would lose their own arms and
    flags to the capital rule over one genitive: the register writes `novads`, Commons writes
    `novada`. The wording lives in data for the same reason `types.tsv` does - which word a
    country calls its units by is not something to derive.
    """
    from .text import fold_tight, fold_words

    words = [fold_tight(word) for word in fold_words(_stem(filename))]
    folded_native = {fold_tight(word) for word in _as_names(native) if word}
    return any((is_type and is_type(word)) or word in folded_native
               for word in words if word)


def names_the_region(filename: str, regions=(), is_type=None, native=()) -> bool:
    """Does the filename say which region it belongs to - by its name, or by its type?

    The name is matched in **every** form the region goes by, English and native, which is what
    keeps thirteen Latvian municipalities: `Bauskas novads COA.svg` names Bauska Municipality in
    Latvian and nothing in English.
    """
    from .text import fold_tight

    name = fold_tight(_stem(filename))
    for region in _as_names(regions):
        folded = fold_tight(region)
        if folded and folded in name:
            return True
    return names_the_type(filename, is_type, native)


def names_the_region_not_the_capital(filename: str, regions=(), capitals=()) -> bool:
    """Does the filename name the **region** where naming the capital would explain it away?

    The capital's-article evidence is strong and blunt: a city's article showing a file says
    nothing about whose the file is, because a city's article ordinarily shows its region's
    insignia as context. :func:`names_the_type` is one way out of that, and this is the other -
    the filename carries the region's own name and not its capital's.

    **The guard is the whole rule.** Ungated it says `San Juan Old Shield.svg` is the province
    of San Juan's, when the capital is San Juan de la Maguana and the shield is the city's: one
    name inside the other makes the test meaningless in both directions. So it answers only
    where the filename carries no capital's name **and** no capital's name contains the region's
    or is contained by it. A region whose capital nobody has written down (an empty
    `capitalEng`) has nothing to be confused with, so the name stands on its own.
    """
    from .text import fold_tight

    name = fold_tight(_stem(filename))
    for region in _as_names(regions):
        folded = fold_tight(region)
        if not folded or folded not in name:
            continue
        for capital in _as_names(capitals):
            town = fold_tight(capital)
            if not town:
                continue
            if town in name or town in folded or folded in town:
                return False
        return True
    return False


def looks_like_the_capitals(filename: str, regions=(), capitals=(), is_type=None,
                            native=()) -> str:
    """Why this filename reads as a town's rather than the region's, or empty.

    English Wikipedia puts the namesake **city's** flag in the **province's** infobox
    systematically - 25 of the 39 `no_image.tsv` contradictions are Bulgarian provinces doing
    exactly that. A region named after its capital makes the test delicate, so the rule is
    two-sided: the filename must carry the capital's name *or* a settlement word, **and** not
    say which region it belongs to (:func:`names_the_region`). `Flag of Bungoma County.gif` on
    Bungoma County passes; `BG Sofia flag.svg` on Sofia Province does not.
    """
    from .text import fold_tight

    if names_the_region(filename, regions, is_type, native):
        return ""
    label = next((r for r in _as_names(regions) if r), "the region")
    name = fold_tight(filename)
    for capital in capitals:
        folded = fold_tight(capital)
        if folded and folded in name:
            return f"names {capital}, the capital, and not {label}"
    if SETTLEMENT_WORD.search(filename):
        return f"names a settlement, and not {label}"
    return ""


def scan(codes, pages, wikitext_of, layer_files, names=None, ruled=(), rejected=(),
         capital_files=None, capitals=None, used=None, is_type=None,
         own_files=None, native_types=None, chosen=None, coextensive=None,
         asked=None, put_forward=None, file_categories=None) -> list[Offer]:
    """Every ``(code, role)`` whose layers hold nothing and whose article names a file.

    ``pages`` maps a code to its stored English page (anything carrying `title`, `pageid` and
    `revid`); ``wikitext_of(page)`` returns its wikitext; ``layer_files(code)`` is
    :func:`src.assets.find_layered` over the build's layers. ``ruled`` is ``(code, asset role)``
    from `no_image.tsv`, ``rejected`` is :func:`rejected_files`.

    A region with no stored article contributes nothing - that is a gap in the mirror, not a
    finding about the region - and neither does a role some layer already fills.

    The remaining arguments are the refusals that keep a *town's* picture off a region's card,
    each measured on the contradictions before it was written: ``capital_files(code)`` is what
    the region's capital's own article shows, ``capitals`` maps a code to its capital names,
    ``used`` maps a Commons filename to the region already carrying it, and ``is_type`` says
    whether a word of a filename is a unit type (:func:`names_the_type`). A file that is
    another region's is refused whether it is already on disk or merely wanted twice in this
    same list - `BGR.21_1` Sofia Province's infobox names the deck's flag for `BGR.5_1` Sofia
    City Province, and one picture on two cards teaches nothing. That holds for two cards of one
    region too (:data:`STATE_OWN_CARD`): a file the region already carries as its emblem is not
    also its flag.

    Three more arguments say when a refusal must not fire, each measured over the 44 capital
    refusals on 2026-09-17 with **no correct refusal lost**:

    - ``own_files(code)`` is what the region's **own** Wikidata item names, as ``{role:
      filenames}`` (`P41`/`P94`). A file the region's own item names is the region's, whoever
      else shows it, so it is a precondition of both capital rules rather than another signal
      beside them. It lifted 8, among them two Guatemalan departments whose `P94` is the very
      file and five Latvian municipalities. It is deliberately not consulted for the filename
      look (:data:`DETAIL_LOGO`): over the 66 rows there it would have flipped one correct
      refusal and none of the 36 wrong ones, so it says nothing about branding. It is also what
      keeps :data:`COEXTENSIVE_WITH_CAPITAL` from ever putting a city's picture over a region's
      own, and *that* test is per role - a region whose `P94` names its arms may still have no
      flag but its city's.
    - ``coextensive(code)`` is why the region and its capital are one place, or empty
      (:data:`COEXTENSIVE_WITH_CAPITAL`). Both capital rules are then off: there is no borrowing
      to detect between a place and itself.
    - ``native_types(code)`` is the country's own type words (:func:`names_the_type`).
    - ``chosen`` is `choices.tsv` as ``(code, role) -> filename``. **A person's ruling outranks
      every look here**, which is what makes the filename look tolerable: the rule withholds,
      the ruling releases, and the ruling is written down per file with its reason. The one
      thing it does not outrank is a `reject`, which is the same person saying never again.
    - ``asked`` is :func:`asked` over `questions.tsv`: a role somebody has asked about and nobody
      has answered. **It is the last refusal, after `ruled-no-image`**, for the reason that
      one is after the looks: a state names the most informative thing standing between a file
      and a card, and an open question says nothing about the file - only that a person has not
      answered yet. So a candidate that is also a logo, the capital's file, another region's
      card or ruled to have none keeps saying so, which is what the person answering reads; and
      `open-question` means exactly *the only thing holding this back is an answer*, so the rows
      in that state are the list to rule on. A choice of this very file is that answer, and
      releases it.
    - ``put_forward`` is `choices.tsv`'s **reading** rows (``commons.load_choices(path,
      by="reading")``), ``(code, role) -> (filename, why)``. The file stands **in place of the
      infobox's** for that role, and every refusal above runs on it unchanged: it is never
      ``chosen`` and never joins ``own_files`` (:data:`READING_ORIGIN`). A region with no
      stored English article is scanned for it too, since the reading may cite another page;
      the row then carries the reading's own citation.
    - ``file_categories(filename)`` is the file's Commons categories where they are known offline,
      or nothing. With the filename it decides :data:`STATE_NOT_CURRENT` (:func:`not_current`),
      which a choice of this very file lifts and nothing else does.
    """
    from .notedata import country_of

    ruled, rejected, names = set(ruled), set(rejected), dict(names or {})
    asked = dict(asked or {})
    capitals, used = dict(capitals or {}), dict(used or {})
    chosen = {key: normalise(value) for key, value in dict(chosen or {}).items()}
    forward = {key: (normalise(value[0]), _cited(value[1]))
               for key, value in dict(put_forward or {}).items()}
    out: list[Offer] = []
    for code in codes:
        page = pages.get(code)
        if page is None and not any((code, role) in forward for role in ("flag", "arms")):
            continue
        found = list(layer_files(code))
        have = {role for role, _, _ in found}
        template = lead_infobox(wikitext_of(page)) if page is not None else ""
        boxes = infobox_files(template, OFFER_PARAMS)
        title = str(getattr(page, "title", "") or "")
        written = _as_names(names.get(code, ""))
        region = next((n for n in written if n), "") or title
        layers = ";".join(f"{role}{ordinal}={_short(path)}" for role, ordinal, path in found)
        capital_shows = {normalise(n) for n in (capital_files(code) if capital_files else ())}
        own = {role: {normalise(n) for n in files}
               for role, files in dict(own_files(code) if own_files else {}).items()}
        own_any = {name for files in own.values() for name in files}
        native = tuple(native_types(code) if native_types else ())
        one_place = ((coextensive(code) if coextensive else "")
                     or COEXTENSIVE_WITH_CAPITAL.get(code, "")
                     or (SAME_ARTICLE
                         if same_article_as_its_capital(title, capitals.get(code, ())) else ""))
        for role in ("flag", "arms"):
            reading, cite = forward.get((code, role), ("", ("", "", "")))
            filename = reading or normalise(boxes.get(role, ""))
            if not filename or ASSET_ROLE[role] in have:
                continue
            note = commented(template, role, OFFER_PARAMS)
            elsewhere = used.get(filename, "")
            regions = [n for n in (written or [region]) if n] or [title]
            towns = capitals.get(code, ())
            its_own = filename in own_any
            # The city's picture never displaces the region's own, so the ruling is off for a
            # role the region's own item already answers with another file.
            same_place = one_place if (its_own or not own.get(role)) else ""
            exempt = its_own or bool(same_place)
            reads_as_the_towns = looks_like_the_capitals(
                filename, regions, towns, is_type, native)
            town = "" if exempt else reads_as_the_towns
            if (code, role, filename) in rejected:
                state, detail = STATE_REJECTED, "already ruled `reject`"
            # A verdict on the file, so before a person's choice and every look (:func:`is_placeholder`).
            elif is_placeholder(filename):
                state, detail = STATE_PLACEHOLDER, DETAIL_PLACEHOLDER
            elif chosen.get((code, role)) == filename:
                state, detail = STATE_OFFER, STATE_CHOSEN_DETAIL
            # What the fetch's own currency rules say about the file (:func:`not_current`).
            elif stale := not_current(
                    filename, file_categories(filename) if file_categories else ()):
                state, detail = STATE_NOT_CURRENT, stale
            elif LOGO_OR_WORDMARK.search(filename):
                state, detail = STATE_LOGO, DETAIL_LOGO
            elif note:
                state, detail = STATE_COMMENT, f"the wikitext says: {note}"
            elif (filename in capital_shows and not exempt
                  and not names_the_type(filename, is_type, native)
                  and not names_the_region_not_the_capital(filename, regions, towns)):
                state, detail = STATE_CAPITAL, "the same file the capital's own article shows"
            elif elsewhere and elsewhere != code:
                state, detail = STATE_DUPLICATE, f"already the card for {elsewhere}"
            # The same picture on two of one region's cards is as unanswerable a pair as on two
            # regions' - and it is how a role move gets undone: Bahrain's governorate emblems,
            # moved out of the flag slot on 2026-09-17, would come back as the infobox's "flags".
            elif elsewhere == code:
                state, detail = STATE_OWN_CARD, (
                    f"already this region's {'emblem' if role == 'flag' else 'flag'} card")
            elif town:
                state, detail = STATE_LOOK, town
            # Last of the refusals, and deliberately so. `no_image.tsv`'s seed turned a
            # country-level note - "no region has an official flag" - into a row per unit,
            # and standing earlier this branch would hide the evidence against itself: a
            # candidate a ruling blocked would never be examined, so the ruling could never be
            # contradicted. Measured 2026-09-17 over the 38 set aside here, 23 survive every
            # other check, and eight countries' notes are disproved by their own regions
            # (Tunisia's four `Flag of X Governorate.svg`, Bahrain's inverted note). Ordered
            # last, a ruled candidate that is *also* a logo or the capital's file says so,
            # and `ruled-no-image` means what it claims: nothing else is wrong with it.
            elif (code, ASSET_ROLE[role]) in ruled:
                state, detail = STATE_RULED, SET_ASIDE_RULED
            # After everything that speaks about the file: see ``asked`` above.
            elif (code, ASSET_ROLE[role]) in asked:
                state, detail = STATE_ASKED, (
                    f"an open question in questions.tsv on {asked[(code, ASSET_ROLE[role])]}")
            else:
                state, detail = STATE_OFFER, (
                    f"coextensive with its capital: {same_place}"
                    if same_place and (reads_as_the_towns or filename in capital_shows) else "")
            wiki = str(getattr(page, "wiki", "en") or "en")
            pageid, revid = str(getattr(page, "pageid", "")), str(getattr(page, "revid", ""))
            article = title
            if reading:
                origin = f"{READING_ORIGIN} ({CITATION.format(wiki=cite[0], pageid=cite[1], revid=cite[2])})"
                detail = f"{detail}; {origin}" if detail else origin
                if cite[0] and (cite[0], cite[1]) != (wiki, pageid):
                    wiki, pageid, revid, article = cite[0], cite[1], cite[2], ""
            out.append(Offer(
                code=code, role=role, name=region,
                country=country_of(code), file=filename, format=offer_extension(filename),
                state=state, detail=detail, article=article,
                wiki=wiki, pageid=pageid, revid=revid, layers=layers))
    return sorted(mark_shared(out), key=lambda o: (o.code, o.role))


_CITE = re.compile(r"wiki:([a-z][a-z0-9-]*):(\d+)@(\d+)")


def _cited(why: str) -> tuple[str, str, str]:
    """``(wiki, pageid, revid)`` of the first wiki revision a reading's `why` cites, or blanks."""
    match = _CITE.search(str(why or ""))
    return match.groups() if match else ("", "", "")


def mark_shared(offers) -> list[Offer]:
    """A file two regions of this list both want is nobody's, until a person says whose.

    The disk check in :func:`scan` catches a file some region already carries; this catches the
    pair that would be staged together in one run, which the flat media directory would then
    hold as one picture on two cards.
    """
    offers = list(offers)
    counts: dict[str, int] = {}
    for offer in offers:
        if offer.state == STATE_OFFER:
            counts[offer.file] = counts.get(offer.file, 0) + 1
    return [replace(o, state=STATE_DUPLICATE,
                    detail=f"{counts[o.file]} regions in this list show the same file")
            if o.state == STATE_OFFER and counts.get(o.file, 0) > 1 else o
            for o in offers]


def write_offers(offers, reports_dir: Path) -> Path:
    path = Path(reports_dir) / OFFERS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    with safewrite.text_file(path, encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=OFFERS_COLUMNS, delimiter="\t",
                                lineterminator="\n")
        writer.writeheader()
        for offer in offers:
            writer.writerow({name: getattr(offer, name) for name in OFFERS_COLUMNS})
    return path


def read_offers(path: Path) -> list[Offer]:
    path = Path(path)
    if not path.exists():
        return []
    rows = csv.DictReader(io.open(path, encoding="utf-8-sig", newline=""), delimiter="\t")
    return [Offer(**{name: (row.get(name) or "") for name in OFFERS_COLUMNS}) for row in rows]


# --- refusing the country's own flag ----------------------------------------------


def national_files(records=None, infoboxes=None, attributions=None) -> dict[str, set[str]]:
    """``alpha-3 -> every file that is that country's own flag or emblem``, from the evidence.

    Three independent sources, each joined on the **country code** and never on a name:
    ``records`` is `reports/wikidata.json` (`P41`/`P94` on the country's own item),
    ``infoboxes`` is what each country's *own* article shows, and ``attributions`` is the
    Commons file the country's staged or committed asset already cites. A name guess - "the
    file is called Flag of Kenya" - would refuse a legitimately named regional flag and miss
    every differently-named copy, so none is made.
    """
    from urllib.parse import unquote

    out: dict[str, set[str]] = {}

    def add(code, name):
        filename = normalise(unquote(str(name or "")))
        if code and filename:
            out.setdefault(code, set()).add(filename)

    for code, record in (records or {}).items():
        for role in ("flag", "arms"):
            for name in getattr(record, role, ()) or ():
                add(code, name)
    for code, boxes in (infoboxes or {}).items():
        for name in (boxes or {}).values():
            add(code, name)
    for code, filenames in (attributions or {}).items():
        for name in filenames:
            add(code, name)
    return out


def refuse_duplicates(found, used, canonical=None):
    """Set aside a candidate whose file is already a card - another region's, or this region's
    in the other role - or is wanted twice here.

    The scan says the same thing about the list it writes; this says it about the folder as it
    stands when the fetch runs, which is what makes a second run - or a run after another
    country was staged - safe. One picture on two cards teaches nothing, and the flat media
    directory exists so that it cannot happen silently.
    """
    from .commons import Candidate

    canonical = canonical or {}

    def canon(name):
        name = normalise(name)
        return canonical.get(name, name)

    used = {canon(name): code for name, code in (used or {}).items()}
    wanted: dict[str, int] = {}
    for c in found:
        if not c.set_aside:
            wanted[canon(c.filename)] = wanted.get(canon(c.filename), 0) + 1
    out = []
    for c in found:
        name = canon(c.filename)
        holder = used.get(name, "")
        if c.set_aside:
            pass
        elif holder and holder != c.code:
            c = Candidate(c.code, c.role, c.filename, SET_ASIDE_DUPLICATE,
                          f"already the card for {holder}")
        elif holder:
            # Only an empty role reaches the fetch, so the region carries it in the other one
            # (:data:`STATE_OWN_CARD`).
            c = Candidate(c.code, c.role, c.filename, SET_ASIDE_OWN_CARD,
                          f"already {holder}'s card in the other role")
        elif wanted.get(name, 0) > 1:
            c = Candidate(c.code, c.role, c.filename, SET_ASIDE_DUPLICATE,
                          f"{wanted[name]} regions in this run show the same file")
        out.append(c)
    return out


def refuse_national(found, national, canonical=None):
    """Set aside every subdivision candidate that is its own country's flag or emblem.

    ``found`` are :class:`src.commons.Candidate`; ``national`` is :func:`national_files`. A
    country's own card keeps its own flag, which is why the country code itself is exempt.
    """
    from .commons import Candidate
    from .notedata import country_of

    canonical = canonical or {}

    def canon(name):
        name = normalise(name)
        return canonical.get(name, name)

    out = []
    for c in found:
        country = country_of(c.code)
        theirs = {canon(n) for n in national.get(country, ())}
        if not c.set_aside and c.code != country and canon(c.filename) in theirs:
            c = Candidate(c.code, c.role, c.filename, SET_ASIDE_NATIONAL,
                          f"the file {country}'s own card carries")
        out.append(c)
    return out


def refuse_national_pictures(found, file_of, national_file_of):
    """Set aside a candidate whose *picture* is the country's own flag or emblem.

    ``file_of(candidate)`` is the downloaded candidate on disk; ``national_file_of(country,
    role)`` is the country's own file for that role, or ``None``. The filename check catches
    the same file under the same name, this catches the same design saved or drawn twice -
    which is how a territory's article ordinarily reuses the national
    flag from another upload. The threshold is :data:`SAME_PICTURE_AT`, not `reattribute`'s,
    for the reason measured there.
    """
    from .commons import Candidate
    from .notedata import country_of
    from .reattribute import distance, open_any, thumbnail

    out = []
    for c in found:
        country = country_of(c.code)
        if c.set_aside or c.code == country:
            out.append(c)
            continue
        mine, theirs = file_of(c), national_file_of(country, c.role)
        gap = None
        if mine is not None and theirs is not None:
            one, two = open_any(Path(mine)), open_any(Path(theirs))
            if one is not None and two is not None:
                gap = distance(thumbnail(one), thumbnail(two))
        if gap is not None and gap <= SAME_PICTURE_AT:
            c = Candidate(c.code, c.role, c.filename, SET_ASIDE_NATIONAL_PICTURE,
                          f"{Path(theirs).name}, distance {round(gap, 1)}")
        out.append(c)
    return out
