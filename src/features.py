"""Feature tags: the unusual things a card's level, type, country and continent tags cannot select.

Ruled 2026-11-09 by Jens Nordmark (@nordmarj), the core of a proposed list: each tag is
`WiF::feature::<name>`, derived from codes and the committed tables, never typed per card. Two come
from the note's own fields (`notes.is_eponymous`, a split capital); the rest are here, by code.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

from . import disputed
from .boundaries import CLAIMANT_UNITS
from . import judgements as _judgements
from . import datasets, inputs

# The two Sovereign Base Areas of the United Kingdom on Cyprus, one card (ruled 2026-09-14).
# The rows: assets/notes/card_rulings.tsv, rows `sovereign-base-area`.
SOVEREIGN_BASE_AREAS = _judgements.loaded()['features.SOVEREIGN_BASE_AREAS']

# States recognised by few or no UN members: the six self-declared states, and the three whose
# category is `sovereign state` - Taiwan, Kosovo, Palestine. A list, as recognition is no field.
# The rows: assets/notes/card_rulings.tsv, rows `limited-recognition`.
LIMITED_RECOGNITION = _judgements.loaded()['features.LIMITED_RECOGNITION']

# A country wholly inside one other: the three country items Wikidata gives P31 enclave (Q171441),
# as `reports/wikidata.json` read them on 2026-11-09 (Lesotho Q1013, San Marino Q238, Vatican City
# Q237). Its subdivisions called enclaves - Vienna, Budapest, the ACT - are inside their own country,
# a different thing. `tests/test_features.py` holds the list to that report.
# The rows: assets/notes/card_rulings.tsv, rows `enclave`.
ENCLAVES = _judgements.loaded()['features.ENCLAVES']

# A card that is a joke, so one search suspends it (ruled 2026-11-19 by Jens Nordmark (@nordmarj), "Null
# Island is an easter-egg card"): Null Island, Natural Earth's 1 m2 square at 0 N 0 E.
# The rows: assets/notes/card_rulings.tsv, rows `easter-egg`.
EASTER_EGGS = _judgements.loaded()['features.EASTER_EGGS']


def claimed_whole(areas: dict[str, dict[str, str]]) -> set[str]:
    """The cards another state claims in their entirety: every holder of a `whole-card` row of
    `disputed_areas.tsv` (the Falklands, Gibraltar, Ceuta, Kosovo, Ukraine's four oblasts Russia claims)."""
    return {code for row in areas.values() if row["case"] == disputed.WHOLE_CARD
            for code in disputed.codes(row["held_by"])}


# Landlocked and doubly landlocked (ruled 2026-11-09 by Jens Nordmark (@nordmarj)): English Wikipedia's
# list, stored in the mirror and cited by revision, decides; Wikidata's P31 `landlocked country` (Q123480)
# confirms, a silent item being no evidence. Joined on page titles to the country cards' own English
# Wikipedia pages (`data/wikipedia/index.tsv`, found from their Wikidata items), redirects resolved by
# the API - never on a name. Written once into a committed table, which the build reads.
LANDLOCKED_FILE = "landlocked.tsv"
LANDLOCKED_COLUMNS = ("code", "feature", "title", "cite", "wikidata")
LANDLOCKED_PAGE = ("en", 297503)  # Landlocked country
_LIST_SECTION = "== List of landlocked countries"
_DOUBLY_SECTION = "=== Doubly landlocked"
_FLAG_ROW = re.compile(r"^\|\s*\{\{flag\|([^}|]+)", re.M)
_BULLET_LINK = re.compile(r"^\*\s*\[\[([^\]|#]+)", re.M)


def _section(wikitext: str, heading: str) -> str:
    """The text under ``heading`` up to the next heading of any level."""
    body = wikitext[wikitext.index(heading):].split("\n", 1)[1]
    following = re.search(r"^==", body, re.M)
    return body[:following.start()] if following else body


def landlocked_titles(wikitext: str) -> tuple[list[str], list[str]]:
    """``(landlocked, doubly)``: the titles the list table's rows flag, and the doubly landlocked
    section's bullets. The table ends at its first `|}`."""
    table = _section(wikitext, _LIST_SECTION).split("\n|}", 1)[0]
    rows = [m.strip() for m in _FLAG_ROW.findall(table)]
    doubly = [m.strip() for m in _BULLET_LINK.findall(_section(wikitext, _DOUBLY_SECTION))]
    return rows, doubly


def load_landlocked(path: Path) -> dict[str, str]:
    """`landlocked.tsv`: code -> `landlocked` or `doubly-landlocked`. An absent file is no rows."""
    if not Path(path).exists():
        return {}
    with open(path, encoding="utf-8-sig", newline="") as handle:
        return {row["code"]: row["feature"] for row in csv.DictReader(handle, delimiter="\t")}


def by_code(areas_path: Path) -> dict[str, list[str]]:
    """Code -> the feature names it carries, from the lists above, the disputed-areas table and
    `landlocked.tsv` beside it. A doubly landlocked country carries both of its tags."""
    found: dict[str, set[str]] = {}

    def add(codes, name: str) -> None:
        for code in codes:
            found.setdefault(code, set()).add(name)

    add(SOVEREIGN_BASE_AREAS, "sovereign-base-area")
    add(CLAIMANT_UNITS, "unrecognised-claim")
    add(LIMITED_RECOGNITION, "limited-recognition")
    add(claimed_whole(disputed.load_areas(areas_path)), "claimed-by-another-state")
    add(ENCLAVES, "enclave")
    add(EASTER_EGGS, "easter-egg")
    for code, feature in load_landlocked(Path(areas_path).parent / LANDLOCKED_FILE).items():
        add([code], "landlocked")
        if feature == "doubly-landlocked":
            add([code], feature)
    add(load_codes(Path(areas_path).parent / NSGT_FILE), "un-non-self-governing")
    return {code: sorted(names) for code, names in found.items()}


def stored_page(mirror_root: Path, page_key: tuple[str, int]) -> tuple[str, str]:
    """``(wikitext, cite)`` of a page stored in the mirror by `src.snapshot`."""
    from . import wikipedia

    wiki, pageid = page_key
    page = json.loads((Path(mirror_root) / wikipedia.page_file(wiki, pageid)).read_text(encoding="utf-8"))
    return page["wikitext"], f"wiki:{wiki}:{pageid}@{page['revid']}"


def country_codes(mirror_root: Path, titles: list[str], http=None) -> tuple[dict[str, str], list[str]]:
    """English Wikipedia titles -> country card codes, and a problem for each title none answers.

    Joined on the cards' own English pages (`data/wikipedia/index.tsv`, found from their Wikidata
    items); a title the index lacks - a redirect, or a card the mirror predates (the de facto states) -
    is asked of the API: its canonical title, else its Wikidata item against `wikidata.ITEMS_BY_CODE`.
    Never on a name."""
    from . import wikipedia
    from .wikidata import ITEMS_BY_CODE

    with open(Path(mirror_root) / wikipedia.INDEX_FILE, encoding="utf-8-sig", newline="") as handle:
        by_title = {r["title"]: r["code"] for r in csv.DictReader(handle, delimiter="\t")
                    if r["wiki"] == "en" and r["code"] == r["country"]}
    by_item = {item: code for code, item in ITEMS_BY_CODE.items() if len(code) == 3}
    unresolved = [title for title in titles if title not in by_title]
    facts = wikipedia.page_facts(http or wikipedia._session(), "en", unresolved) if unresolved else {}
    codes, problems = {}, []
    for title in dict.fromkeys(titles):
        fact = facts.get(title, {})
        code = by_title.get(title) or by_title.get(fact.get("title", ""), "") or by_item.get(fact.get("item", ""), "")
        if code:
            codes[title] = code
        else:
            problems.append(f"{title!r}: no country card's English Wikipedia page is this title")
    return codes, problems


# The UN's list of non-self-governing territories (ruled 2026-11-09 by Jens Nordmark (@nordmarj)), as
# English Wikipedia's article on it gives the current entries - the UN's own page
# (https://www.un.org/dppa/decolonization/en/nsgt) gave `src.snapshot` no text. Joined as the
# landlocked list is; written once into a committed table, which the build reads.
NSGT_FILE = "un_nsgt.tsv"
NSGT_COLUMNS = ("code", "title", "cite")
NSGT_PAGE = ("en", 1961203)  # United Nations list of non-self-governing territories
_NSGT_SECTION = "== Current entries"
# A row header - every `!` line but the column headers - names its territory by its first flag
# template or link: `{{Flag|Guam}}`, `{{nowrap|{{Flag|Montserrat}}}}`, `![[Western Sahara]]`.
_ROW_HEADER_FLAG = re.compile(r"^!(?!\s*scope=\"col)[^\n]*?(?:\{\{[Ff]lag\|([^}|\n]+)|\[\[([^\]|#\n]+))", re.M)


def nsgt_titles(wikitext: str) -> list[str]:
    """The titles the current-entries table's row headers flag; the table ends at its first `|}`."""
    table = _section(wikitext, _NSGT_SECTION).split("\n|}", 1)[0]
    return [(flag or link).strip() for flag, link in _ROW_HEADER_FLAG.findall(table)]


def nsgt_rows(mirror_root: Path, http=None) -> tuple[list[dict], list[str]]:
    wikitext, cite = stored_page(mirror_root, NSGT_PAGE)
    codes, problems = country_codes(mirror_root, nsgt_titles(wikitext), http)
    return sorted(({"code": code, "title": title, "cite": cite} for title, code in codes.items()),
                  key=lambda row: row["code"]), problems


def load_codes(path: Path) -> set[str]:
    """A committed table's `code` column. An absent file is no rows."""
    if not Path(path).exists():
        return set()
    with open(path, encoding="utf-8-sig", newline="") as handle:
        return {row["code"] for row in csv.DictReader(handle, delimiter="\t")}


def confirmed(path: Path) -> set[str]:
    """The codes of the landlocked table that Wikidata said the same of. An absent file is no rows."""
    if not Path(path).exists():
        return set()
    with open(path, encoding="utf-8-sig", newline="") as handle:
        return {row["code"] for row in csv.DictReader(handle, delimiter="\t") if row.get("wikidata") == "yes"}


def landlocked_rows(mirror_root: Path, wikidata_report: Path, http=None) -> tuple[list[dict], list[str]]:
    """The table's rows from the stored article, and every problem: a title no country card's page
    answers, or a country Wikidata calls landlocked that the list leaves out."""
    wikitext, cite = stored_page(mirror_root, LANDLOCKED_PAGE)
    rows, doubly = landlocked_titles(wikitext)
    codes, problems = country_codes(mirror_root, rows + doubly, http)
    records = json.loads(Path(wikidata_report).read_text(encoding="utf-8"))["records"]
    said = {r["code"] for r in records if len(r["code"]) == 3
            and {"landlocked country", "doubly landlocked country"} & set(r.get("status", []))}
    doubly_codes = {codes[title] for title in doubly if title in codes}
    out = []
    for title in rows:
        code = codes.get(title, "")
        if code:
            out.append({"code": code, "title": title, "cite": cite, "wikidata": "yes" if code in said else "silent",
                        "feature": "doubly-landlocked" if code in doubly_codes else "landlocked"})
    listed = {row["code"] for row in out}
    problems += [f"{code}: Wikidata calls it landlocked, the list leaves it out" for code in sorted(said - listed)]
    problems += [f"{code}: doubly landlocked but not in the list's table" for code in sorted(doubly_codes - listed - {""})]
    return sorted(out, key=lambda row: row["code"]), problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.features", description=__doc__.splitlines()[0])
    ap.add_argument("--landlocked", action="store_true", help="the landlocked table from the stored article")
    ap.add_argument("--nsgt", action="store_true", help="the UN non-self-governing table from the stored article")
    ap.add_argument("--apply", action="store_true", help="write the table into assets/notes/")
    args = ap.parse_args(argv)
    if args.landlocked == args.nsgt:
        ap.error("pass one of --landlocked, --nsgt")
    from .mirror import MIRROR

    if args.landlocked:
        from . import wikidata

        name, columns, report = LANDLOCKED_FILE, LANDLOCKED_COLUMNS, Path("reports") / wikidata.REPORT_FILE
        try:        # a country the table says Wikidata confirms must be in the report that is to confirm it
            wikidata.require_records(report, sorted(confirmed(datasets.resolve("assets/notes") / name)))
        except inputs.ReportMissing as exc:
            return inputs.refused(exc)
        rows, problems = landlocked_rows(MIRROR, report)
        for row in rows:
            print(f"{row['code']}\t{row['feature']}\twikidata {row['wikidata']}\t{row['title']}")
        print(f"{len(rows)} landlocked, {sum(r['feature'] == 'doubly-landlocked' for r in rows)} doubly; "
              f"Wikidata confirms {sum(r['wikidata'] == 'yes' for r in rows)}")
    else:
        rows, problems = nsgt_rows(MIRROR)
        name, columns = NSGT_FILE, NSGT_COLUMNS
        for row in rows:
            print(f"{row['code']}\t{row['title']}")
        print(f"{len(rows)} non-self-governing territories")
    for problem in problems:
        print("problem:", problem)
    if args.apply:
        if problems:
            print("not written: every problem is a question first", file=sys.stderr)
            return 1
        path = datasets.resolve("assets/notes") / name
        with open(path, "w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, columns, delimiter="\t", lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
