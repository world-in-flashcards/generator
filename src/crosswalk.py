"""GADM's ``GID_1`` <-> ISO 3166-2, matched on geometry and never on a name.

Why this exists
---------------

Two jobs, and the second one is the reason it is worth the code.

**A join key.** Anything this project wants from outside the boundary datasets - a
political status, a population, a capital - lives in sources keyed on ISO 3166-2, and
2,915 of our level-1 units are keyed on GADM's ``GID_1``, which nothing else knows. Matching
those by *name* is the failure mode that has already cost this project twice: a name lookup
that silently resolves to the wrong place produces a confident wrong answer, which is worse
than no answer. A polygon cannot be ambiguous in that way.

**A disagreement detector.** Two datasets that name the same ground differently are telling
you one of them is wrong or stale, and that is worth knowing before either reaches a card.
This is how Natural Earth's Kenya was found to hold 8 provinces the country replaced with
47 counties in 2013, and how a handful of units turn out to name entirely different places.

Why the match is bidirectional
------------------------------

A one-way match is not evidence. Point a GADM unit's interior point at Natural Earth and
ask which polygon contains it, and you always get an answer - including when the two
datasets are describing *different administrative tiers*. Italy's Abruzzo lands inside
Pescara, which is a province inside Abruzzo; the pairing looks perfectly 1:1 and means
nothing.

So both directions are counted, and only a unit that is alone in both is trusted:

- *forward*   - how many GADM units land in this Natural Earth unit
- *reverse*   - how many Natural Earth units sit inside this GADM unit

Measured over the current coverage, the second test moves **185 units** out of the trusted
set that the first test alone accepts. Every one of them is a tier mismatch that would
otherwise have been handed the wrong ISO 3166-2 code.

An interior point rather than a centroid: a centroid can fall outside its own polygon
whenever the shape is concave or multipart, which describes most coastlines and every
island group.
"""

from __future__ import annotations

import collections
import json
from dataclasses import asdict, dataclass
from pathlib import Path

import geopandas as gpd

from .text import fold_tight
from .boundaries import (
    GADM_CODE_ALIASES,
    GADM_NON_ADMIN_TYPES,
    BoundaryStore,
    gadm_type,
    normalise_gid,
    repair_truncation,
    to_project_gid,
)
from . import judgements as _judgements
from . import datasets

REPORT_FILE = "crosswalk.json"

# Natural Earth writes a missing ISO 3166-2 code three ways, and one of them looks real.
# A trailing "~" marks a code Natural Earth invented for a unit that has none - the same
# placeholders `boundaries` drops, because an invented code is not identity.
NE_NULL_CODES = frozenset({"", "-99", "NA", "None", "nan", "<NA>"})
NE_INVENTED_MARKER = "~"

MATCHED = "matched"                    # trusted: alone in both directions
NE_COARSER = "ne-coarser"              # several GADM units share one NE unit
GADM_COARSER = "gadm-coarser"          # one GADM unit holds several NE units
NO_OVERLAP = "no-overlap"              # nothing of NE's sits inside it
UNCODED = "uncoded"                    # matched a unit that carries no usable code
VERDICTS = (MATCHED, NE_COARSER, GADM_COARSER, NO_OVERLAP, UNCODED)


# Natural Earth attaches a *valid* ISO 3166-2 code to the wrong polygon in three countries.
# Worse than the stale codes `iso3166_2.RENAMED` corrects, because the register holds
# these and nothing that checks against it notices: Iran's Kerman carried `IR-15`, which is
# Lorestān, so the Wikidata pull answered Kerman with Khorramabad.
#
# Keyed on **Natural Earth's code and the name it gives that polygon**, because the code alone
# is not a defect - `IR-15` is a correct code, on the wrong ground. If Natural Earth fixes
# either, the key stops matching and nothing is rewritten twice.
#
# Settled by position, never by name. The capitals report places Natural Earth's populated
# places inside our polygons, and each polygon holds the capital its GADM name implies -
# Kerman inside "Kerman", Keren inside GADM's "Anseba" - so the names are right and the codes
# are not. Every target is then the code the register gives that province.
# The rows: assets/notes/code_repairs.tsv, rows `ne wrong-code`.
NE_CODE_CORRECTIONS = _judgements.loaded()['crosswalk.NE_CODE_CORRECTIONS']


def corrected_code(code, ne_name) -> str | None:
    """Natural Earth's code for a polygon, with :data:`NE_CODE_CORRECTIONS` applied."""
    usable = usable_code(code)
    if usable is None:
        return None
    return NE_CODE_CORRECTIONS.get((usable, "" if _is_missing(ne_name) else str(ne_name)), usable)


@dataclass(frozen=True)
class Match:
    """One GADM level-1 unit and what Natural Earth says about the same ground."""

    code: str            # this project's code, e.g. "FIN.1_1"
    country: str         # parent ISO 3166-1 alpha-3
    name: str            # GADM's English name, truncation repaired
    category: str        # GADM's unit type, spelling repaired
    iso_3166_2: str | None
    ne_name: str | None          # Natural Earth's English name
    ne_local: str | None         # ...and its local one
    verdict: str
    forward: int = 0     # GADM units landing in the same NE unit
    reverse: int = 0     # NE units sitting inside this one
    ne_code: str | None = None   # the code Natural Earth wrote, before NE_CODE_CORRECTIONS
    # What every ISO-keyed dataset drawing this unit says its code is - see `combine`. All four
    # stay None in a report written before keys were combined, and `join_key` then falls back
    # to the Natural Earth match alone, exactly as it always read.
    key: str | None = None
    key_verdict: str | None = None
    key_from: list | None = None       # the datasets whose codes agreed on `key`
    candidates: dict | None = None     # dataset -> what it offered, and whether it counted

    @property
    def trusted(self) -> bool:
        """The Natural Earth point match alone is bidirectional - see :attr:`join_key` for the key."""
        return self.verdict == MATCHED

    @property
    def join_key(self) -> str | None:
        """The ISO 3166-2 code this unit may be joined on, or ``None``."""
        if self.key_verdict is None:
            return self.iso_3166_2 if self.trusted else None
        return self.key

    @property
    def names_agree(self) -> bool:
        """Against *either* of Natural Earth's names.

        It carries an English name and a local one, and GADM's `NAME_1` is sometimes one
        and sometimes the other. Comparing against only the English column reports every
        local-vs-English pair as a disagreement - 568 rows of noise that bury the ~130
        that are two datasets naming the same polygon as different places.
        """
        ours = _fold(self.name)
        return ours in {_fold(self.ne_name), _fold(self.ne_local)} - {""}


def _fold(text: str | None) -> str:
    """Compare names without diacritics, case or punctuation.

    Deliberately blunt. This decides whether a disagreement is *reported*, never what a
    place is called - `Bukhara` against `Buxoro` should surface for a person to look at,
    and nothing here picks the winner.
    """
    return fold_tight(text)


def usable_code(value) -> str | None:
    """A real ISO 3166-2 code, or ``None``.

    ``_is_missing`` first, and it is load-bearing: a left join leaves the code as ``NaN``
    for a unit that matched nothing, and ``str(float("nan"))`` is ``"nan"`` - a perfectly
    ordinary-looking string. Without this every unmatched unit shared one invented code,
    which made them all look like a many-to-one tier mismatch and reported *zero*
    uncoded units.
    """
    if _is_missing(value):
        return None
    text = str(value).strip()
    if text in NE_NULL_CODES or NE_INVENTED_MARKER in text:
        return None
    return text or None


def _interior_points(frame: gpd.GeoDataFrame, **columns) -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        columns, geometry=frame.geometry.representative_point().values, crs=frame.crs
    )


def _gadm_units(store: BoundaryStore, iso3: str) -> gpd.GeoDataFrame | None:
    """One country's level-1 polygons, filtered and coded exactly as a note would be."""
    path = store.data_dir / f"gadm41_{GADM_CODE_ALIASES.get(iso3, iso3)}.gpkg"
    if not path.exists():
        return None
    try:
        frame = gpd.read_file(
            path, layer="ADM_ADM_1",
            columns=["GID_1", "NAME_1", "VARNAME_1", "ENGTYPE_1"], engine="pyogrio",
        )
    except Exception:
        return None
    frame = frame[frame.geometry.notna()]
    if frame.empty:
        return None
    frame = frame.assign(
        code=[to_project_gid(normalise_gid(g), iso3) for g in frame["GID_1"]],
        category=[gadm_type(t) for t in frame["ENGTYPE_1"]],
        unit_name=[
            repair_truncation(n) or repair_truncation(v)
            for n, v in zip(frame["NAME_1"], frame["VARNAME_1"])
        ],
    )
    # A lake is not a first-level unit, and it has no ISO 3166-2 code to find.
    frame = frame[~frame["category"].isin(GADM_NON_ADMIN_TYPES)]
    return frame if not frame.empty else None


def build(store: BoundaryStore, countries: list[str]) -> list[Match]:
    """Cross-walk every GADM-sourced level-1 unit of ``countries``."""
    # Indexed *and* columned on the code, which `sjoin` cannot reset onto a frame that
    # already has that name. The column is the one we want, so the index goes.
    ne = store.admin1_ne_all().reset_index(drop=True)
    if ne.empty:
        raise FileNotFoundError(
            "Natural Earth admin-1 is missing; the crosswalk needs it for the ISO 3166-2 "
            "codes GADM does not carry"
        )
    # Before anything counts: a wrong code is also a wrong forward tally. The raw code is kept,
    # so a value fetched through a corrected key can say so.
    ne["ne_code"] = [usable_code(c) for c in ne["iso_3166_2"]]
    ne["iso_3166_2"] = [corrected_code(c, n) for c, n in zip(ne["iso_3166_2"], ne["name_en"])]
    ne_points = _interior_points(ne, iso_3166_2=ne["iso_3166_2"].values)

    staged: list[dict] = []
    reverse: collections.Counter = collections.Counter()
    for iso3 in countries:
        units = _gadm_units(store, iso3)
        if units is None:
            continue
        polygons = gpd.GeoDataFrame(
            {"our_code": units["code"].values}, geometry=units.geometry.values, crs=units.crs
        )

        # Forward: where does each of our units land in Natural Earth? Our columns are
        # prefixed because Natural Earth also has a `name`, and `sjoin` would suffix both
        # into `name_left` / `name_right` rather than failing.
        points = _interior_points(
            units, our_code=units["code"].values, our_name=units["unit_name"].values,
            our_category=units["category"].values,
        )
        hits = gpd.sjoin(points, ne, how="left", predicate="within")
        hits = hits[~hits.index.duplicated(keep="first")]
        for _, row in hits.iterrows():
            staged.append({
                "code": row["our_code"], "country": iso3, "name": str(row["our_name"]),
                "category": row["our_category"],
                "iso_3166_2": usable_code(row.get("iso_3166_2")),
                "ne_code": usable_code(row.get("ne_code")),
                "ne_name": None if _is_missing(row.get("name_en")) else str(row.get("name_en")),
                "ne_local": None if _is_missing(row.get("name")) else str(row.get("name")),
            })

        # Reverse: how much of Natural Earth sits inside each of our units?
        inside = gpd.sjoin(ne_points, polygons, how="inner", predicate="within")
        reverse.update(inside["our_code"].tolist())

    forward = collections.Counter(
        s["iso_3166_2"] for s in staged if s["iso_3166_2"] is not None
    )
    matches = []
    for s in staged:
        back = reverse.get(s["code"], 0)
        ahead = forward.get(s["iso_3166_2"], 0) if s["iso_3166_2"] else 0
        matches.append(Match(
            **s, forward=ahead, reverse=back,
            verdict=_verdict(s["iso_3166_2"], ahead, back),
        ))
    return matches


def _verdict(code: str | None, forward: int, reverse: int) -> str:
    if code is None:
        return UNCODED
    if forward > 1:
        return NE_COARSER
    if reverse > 1:
        return GADM_COARSER
    if reverse == 0:
        return NO_OVERLAP
    return MATCHED


def _is_missing(value) -> bool:
    return value is None or (isinstance(value, float) and value != value)


def join_keys(matches: list[Match]) -> dict[str, str]:
    """``code -> ISO 3166-2``, for the units where that mapping is trustworthy.

    Only the bidirectional matches. A tier mismatch would map several of our units onto one
    external record, which is exactly how a wrong capital or a wrong status gets written
    into a card with no warning.
    """
    return {m.code: m.join_key for m in matches if m.join_key}


# Words a register name and a dataset name add around the same name: `Kordestān` against
# `Kurdistan`, `Al Karak` against `Karak`, `Tul'skaya oblast'` against `Tula`.
_ADMIN_WORDS = {"al", "an", "ar", "as", "ash", "at", "az", "ad", "el", "e", "va", "wa", "of",
                "the", "province", "provincia", "region", "oblast", "oblast'", "respublika",
                "voblasc", "voblast", "governorate", "district", "state", "county", "city"}


def _core(name: str) -> str:
    words = [w for w in str(name or "").replace("-", " ").split()
             if fold_tight(w) not in {fold_tight(a) for a in _ADMIN_WORDS}]
    return fold_tight(" ".join(words))


def register_suspects(matches: list[Match], register_name) -> list[tuple[Match, str]]:
    """Trusted keys whose code the register names as something like none of the unit's names.

    The guard against a valid code on the wrong ground. The bidirectional test proves two polygons
    are the same ground; it says nothing about whether the code on Natural Earth's polygon *belongs* to that ground,
    and Iran's 26 wrong codes all passed it. ``register_name`` maps a code to the register's
    name, or ``None``.

    A report for a person, not a filter: most of what it lists is transliteration the letters
    cannot bridge (`Gomel` / `Homieĺskaja voblasć`), and a similarity threshold that silently
    refused keys would drop correct ones. What it guarantees is that a whole country of wrong
    codes cannot pass unseen again.
    """
    import difflib

    out = []
    for m in matches:
        key = m.join_key
        if not key:
            continue
        held = register_name(key)
        if held is None:
            out.append((m, "(not in the register)"))
            continue
        theirs = _core(held)
        # A dataset's names count only where that dataset offered this key: Natural Earth's
        # name for a polygon whose code was refused would otherwise vouch for someone else's.
        if m.candidates is None:
            offered = [m.ne_name, m.ne_local]
        else:
            offered = [n for c in m.candidates.values() if c.get("code") == key
                       for n in (c.get("name"), c.get("local"))]
        ours = {_core(n) for n in (m.name, *offered) if n} - {""}
        if not theirs or any(
                a in theirs or theirs in a
                or difflib.SequenceMatcher(None, a, theirs).ratio() >= 0.6 for a in ours):
            continue
        out.append((m, held))
    return out


# --- A key from every ISO-keyed dataset that draws the unit ------------------------------------
#
# Natural Earth is one of three datasets that carry ISO 3166-2 codes, and where it holds a stale or
# different tier the unit had no key at all - Kenya's 47 counties against its 8 former provinces.
# geoBoundaries and Overture draw most of those units, so each of the three is asked, on geometry:
#
# - Natural Earth by the point test above (`ne-point`) and by agreement.py's area shares (`ne`),
# - geoBoundaries (`gb`) and Overture (`ovt`) by the area shares alone,
#
# and a dataset counts only where it draws the same unit: a bidirectional point match, or a
# `same` / `redrawn` verdict, both of which require each unit to be the other's best match.

AGREED = "agreed"            # two or more datasets, one code
ONE_SOURCE = "one-source"    # one dataset's code, nobody contradicting it
DISAGREED = "disagreed"      # datasets drawing the same unit give it different codes: no key
COLLIDED = "collided"        # the one code would key two of our units: no key for either
NO_KEY = "no-key"            # no dataset draws this unit with a usable code
KEY_VERDICTS = (AGREED, ONE_SOURCE, DISAGREED, COLLIDED, NO_KEY)
REFUSED = "refused"

# A dataset's codes for a country that are known to sit on the wrong ground, so they do not
# count - keyed on (dataset, country), with the codes affected (None for all of them) and the
# evidence. A ruling rather than a vote: where the datasets drawing a unit disagree, the key is
# withheld unless a row here says which side is wrong and why. Codes are as the dataset offers
# them after cleaning (RENAMED and NE_CODE_CORRECTIONS applied).
#
# Settled 2026-09-14 from reports/connections.json, the register's names and, where Natural Earth
# has one inside the polygon, its populated places. In every row the other datasets drawing the
# unit agree with each other and with the register, and the refused one does not.
# The rows: assets/notes/code_keys.tsv, rows `refused`.
SOURCE_REFUSALS: dict[tuple[str, str], tuple[frozenset | None, str]] = _judgements.loaded()['crosswalk.SOURCE_REFUSALS']


# A key resting on **one** dataset that somebody has read and confirmed: our code -> (the key, the
# evidence). :func:`combine` never consults this - the key already comes out of the vote, because
# nothing that counts contradicts it. What the table adds is the fact that a person looked, and
# :func:`confirmations_broken`, which says when a later dataset change has moved a key away from the
# one that was checked. A reading that *refuses* a key belongs in `SOURCE_REFUSALS` instead, where
# it acts; this is for the other outcome, which otherwise leaves no trace at all.
#
# Read 2026-09-18 against the ISO 3166-2 register, `reports/wikidata.json` and the shares in
# `reports/crosswalk.json`.
# The rows: assets/notes/code_keys.tsv, rows `confirmed`.
CONFIRMED_KEYS: dict[str, tuple[str, str]] = _judgements.loaded()['crosswalk.CONFIRMED_KEYS']


def _register_status(code: str | None) -> str:
    from . import iso3166_2

    if code is None:
        return "uncoded"
    return "ok" if iso3166_2.holds(code) or code in iso3166_2.PROVISIONAL else "not-in-register"


def candidates_for(match: Match, connections: dict) -> dict[str, dict]:
    """What each ISO-keyed dataset that draws ``match``'s unit offers as its code."""
    from . import connections as connections_mod

    out: dict[str, dict] = {}
    if match.trusted and match.iso_3166_2:
        out["ne-point"] = {"unit": match.ne_code, "name": match.ne_name, "local": match.ne_local,
                           "code": match.iso_3166_2, "status": _register_status(match.iso_3166_2),
                           "verdict": MATCHED}
    for dataset in connections_mod.ISO_DATASETS:
        found = connections_mod.counterpart(connections, match.country, "gadm", match.code, dataset)
        if found is None:
            continue
        code, status = found["iso"], found["iso_status"]
        if code is None and status == connections_mod.NOT_IN_REGISTER:
            code = str(found["unit"]).strip().upper()
        out[dataset] = {"unit": found["unit"], "name": found["name"], "code": code, "status": status,
                        "verdict": found["verdict"], "share": found["share"], "mutual": found["mutual"]}
    for name, candidate in out.items():
        refusal = SOURCE_REFUSALS.get((name.split("-")[0], match.country))
        if refusal and candidate["status"] == "ok" and (refusal[0] is None or candidate["code"] in refusal[0]):
            candidate["status"], candidate["refused"] = REFUSED, refusal[1]
    return out


def combine(matches: list[Match], connections: dict) -> list[Match]:
    """Every match with the key the ISO-keyed datasets together give it.

    One code from every dataset that counts is the key; two codes is a disagreement and no key,
    because picking the majority is picking silently - the disagreement is in the report and a
    ruling belongs in :data:`SOURCE_REFUSALS`. A code that would key two of our units keys
    neither: that is a tier mismatch however each pair looked.
    """
    from dataclasses import replace

    staged = []
    for m in matches:
        offered = candidates_for(m, connections)
        counting = {n: c for n, c in offered.items() if c["status"] == "ok"}
        codes = {c["code"] for c in counting.values()}
        voters = sorted({n.split("-")[0] for n in counting})
        if len(codes) == 1:
            staged.append([m, next(iter(codes)), AGREED if len(voters) > 1 else ONE_SOURCE, voters, offered])
        else:
            staged.append([m, None, DISAGREED if codes else NO_KEY, voters if codes else [], offered])
    used = collections.Counter(s[1] for s in staged if s[1])
    out = []
    for m, key, verdict, voters, offered in staged:
        if key and used[key] > 1:
            key, verdict = None, COLLIDED
        out.append(replace(m, key=key, key_verdict=verdict, key_from=voters, candidates=offered))
    return out


def combine_from_reports(matches: list[Match], store: BoundaryStore, reports_dir: Path,
                         overture_release: str | None = None) -> list[Match]:
    """:func:`combine` over ``reports/agreement.json``, writing ``reports/connections.json`` on the way.

    Without an agreement report the matches come back unchanged, and keep Natural Earth's keys.
    ``overture_release`` other than the pinned one reads and writes the side reports
    (``agreement.report_name``) instead, leaving the pinned ones untouched.
    """
    from . import connections as connections_mod

    try:
        results = connections_mod.load_agreement(reports_dir, overture_release)
    except FileNotFoundError:
        print("no reports/agreement.json - keys come from Natural Earth alone; "
              "run `uv run python -m src.agreement --jobs 8` for the other datasets")
        return matches
    from .agreement import configured_sources

    # The deck source by the rule the geometry run itself writes - never a store's answer, which
    # depends on how that store was built (this one is built bare, for Natural Earth's names).
    report_stale(results, store.data_dir, configured_sources(), overture_release)
    table = connections_mod.build(results, connections_mod.ne_english_names(store))
    path = connections_mod.write(table, reports_dir, overture_release)
    print(f"wrote {path}")
    return combine(matches, table)


def report_stale(results: list[dict], data_dir: Path, source_of=None,
                 overture_release: str | None = None) -> list[dict]:
    """Say loudly which stored correspondences were computed on files that have since changed.

    In the idiom of :func:`confirmations_broken`: a report and not a refusal, since a stale row is
    still the best answer until its country is recomputed - but never silent, because every join
    built on `connections.json` would otherwise go on answering with it. With ``source_of`` it also
    names every country whose recorded `deck_source` is not the one the build uses now.
    """
    from .agreement import stale_deck_sources, stale_editions, unstamped

    if source_of is not None:
        moved = stale_deck_sources(results, source_of)
        if moved:
            print(f"\n{len(moved)} country(ies) whose stored deck_source is not the configured one - "
                  f"read the configured source, not the report's, until they are recompared:")
            for iso3, stored, configured in moved:
                print(f"  {iso3}: stored {stored}, configured {configured}")
    stale = stale_editions(results, data_dir, overture_release)
    never = unstamped(results)
    if never:
        print(f"{len(never)} countries' geometry was compared before editions were recorded; "
              f"rerun `uv run python -m src.agreement <ISO3...>` to stamp them")
    if stale:
        by_country = collections.defaultdict(list)
        for row in stale:
            by_country[row["iso3"]].append(f"{row['dataset']} ({row['meaning']})")
        print(f"\n{len(by_country)} country(ies) whose stored comparison was made on a DIFFERENT "
              f"edition from what is on disk now - rerun agreement for them:")
        for iso3, what in sorted(by_country.items()):
            print(f"  {iso3}: {', '.join(what)}")
    return stale


def gains(matches: list[Match]) -> dict[str, tuple[int, int]]:
    """``country -> (keys from the Natural Earth point match alone, keys now)``."""
    out: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0])
    for m in matches:
        out[m.country][0] += bool(m.trusted and m.iso_3166_2)
        out[m.country][1] += bool(m.join_key)
    return {c: (a, b) for c, (a, b) in sorted(out.items())}


def confirmations_broken(matches: list[Match]) -> list[tuple[str, str, str | None]]:
    """``(code, the key confirmed, the key now)`` for every :data:`CONFIRMED_KEYS` entry that moved.

    A confirmation is a person's reading of a key only one dataset offers, so the thing it has to
    survive is a *later* dataset saying something else. Silence would be the worst outcome: the key
    would change under a cell whose `#why` cites the old one, and nothing would say so.
    """
    by_code = {m.code: m for m in matches}
    out = []
    for code, (key, _) in sorted(CONFIRMED_KEYS.items()):
        match = by_code.get(code)
        if match is None or match.key_verdict is None:
            continue
        if match.join_key != key:
            out.append((code, key, match.join_key))
    return out


def describe_keys(matches: list[Match], limit: int = 25) -> None:
    """Print what combining the datasets changed: the counts, the biggest gains, every disagreement."""
    if not any(m.key_verdict for m in matches):
        return
    s = summary(matches)["keys"]
    print(f"\njoin keys: {s['natural_earth_only']} from Natural Earth alone, {s['combined']} combined")
    for verdict in KEY_VERDICTS:
        print(f"  {s['verdicts'].get(verdict, 0):5d}  {verdict}")
    print("  from: " + ", ".join(f"{k} {v}" for k, v in s["from"].items()))
    moved = sorted(((b - a, c, a, b) for c, (a, b) in gains(matches).items() if a != b), reverse=True)
    print(f"\n{len(moved)} countries changed, largest first (before -> after):")
    for delta, country, a, b in moved[:limit]:
        print(f"  {country}  {a:3d} -> {b:3d}  ({delta:+d})")
    lost = [m for m in matches if m.trusted and m.iso_3166_2 and m.join_key != m.iso_3166_2]
    print(f"\n{len(lost)} Natural Earth keys not kept as they were:")
    for m in lost:
        print(f"  {m.code:<12} {m.name:<30} {m.iso_3166_2} -> {m.join_key or '-'} ({m.key_verdict}) {_offered(m)}")
    split = [m for m in matches if m.key_verdict in (DISAGREED, COLLIDED)]
    print(f"\n{len(split)} units whose datasets disagree on the code, or share one with another unit - no key:")
    for m in split:
        print(f"  {m.code:<12} {m.name:<30} {m.key_verdict}: {_offered(m)}")
    moved_keys = confirmations_broken(matches)
    if moved_keys:
        print()
        print(f"{len(moved_keys)} key(s) a person confirmed have MOVED - read the ruling before "
              f"trusting anything written through them:")
        for code, was, now in moved_keys:
            print(f"  {code:<12} confirmed {was} -> {now or 'no key'}")


def _offered(m: Match) -> str:
    return " ".join(f"{n}={c['code']}" + ("" if c["status"] == "ok" else f"({c['status']})")
                    for n, c in (m.candidates or {}).items())


def summary(matches: list[Match]) -> dict:
    counts = collections.Counter(m.verdict for m in matches)
    trusted = [m for m in matches if m.trusted]
    out = {
        "units": len(matches),
        "verdicts": {v: counts.get(v, 0) for v in VERDICTS},
        "trusted": len(trusted),
        "trusted_names_agree": sum(1 for m in trusted if m.names_agree),
        "trusted_names_differ": sum(1 for m in trusted if not m.names_agree),
    }
    if any(m.key_verdict for m in matches):
        keyed = collections.Counter(m.key_verdict for m in matches)
        out["keys"] = {
            "natural_earth_only": sum(1 for m in trusted if m.iso_3166_2),
            "combined": sum(1 for m in matches if m.join_key),
            "verdicts": {v: keyed.get(v, 0) for v in KEY_VERDICTS},
            "from": dict(collections.Counter("+".join(m.key_from) for m in matches if m.join_key).most_common()),
            "by_country": {c: list(v) for c, v in gains(matches).items()},
        }
    return out


def disagreements(matches: list[Match]) -> list[Match]:
    """Trusted matches whose two names differ - the bucket worth a person's attention.

    Most are translation or transliteration (`Buxoro` / `Bukhara`). A few are two datasets
    naming the *same polygon* as two different units, which is a real error in one of them.
    """
    return sorted(
        (m for m in matches if m.trusted and not m.names_agree),
        key=lambda m: (m.country, m.code),
    )


def write_report(matches: list[Match], directory: Path, overture_release: str | None = None) -> Path:
    """``crosswalk.json``; for an Overture release other than the pinned one, a side report beside it."""
    from .agreement import report_name

    directory.mkdir(parents=True, exist_ok=True)
    path = directory / report_name(REPORT_FILE, overture_release)
    payload = {
        "summary": summary(matches),
        "join_keys": join_keys(matches),
        "matches": [asdict(m) for m in matches],
    }
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=1, sort_keys=True)
    return path


def load_report(directory: Path) -> list[Match]:
    with open(Path(directory) / REPORT_FILE, encoding="utf-8") as handle:
        payload = json.load(handle)
    return [Match(**row) for row in payload["matches"]]


def main(argv: list[str] | None = None) -> int:
    """Re-derive the join keys from the stored crosswalk and agreement reports, reading no GADM file.

    ``geo-deck --crosswalk`` does the same after its own point match; this is for when only the
    agreement report, or the rules here, changed.
    """
    import argparse
    import sys
    from dataclasses import replace

    # A unit's name is printed as it is spelled; the Windows console's code page would otherwise stop the run
    # between writing connections.json and crosswalk.json.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    import pycountry

    ap = argparse.ArgumentParser(prog="crosswalk", description=main.__doc__.split("\n")[0])
    ap.add_argument("--combine", action="store_true", required=True)
    ap.add_argument("--data", type=datasets.resolve, default=datasets.path("boundaries"))
    ap.add_argument("--reports", type=datasets.resolve, default=Path("reports"))
    ap.add_argument("--overture-release", metavar="RELEASE", default=None,
                    help="combine over agreement_ovt<RELEASE>.json, a side-by-side measurement of another "
                         "mirrored Overture release, and write connections_ovt<RELEASE>.json and "
                         "crosswalk_ovt<RELEASE>.json; the pinned reports are read, never written "
                         "(default: the pinned release, overture.RELEASE)")
    args = ap.parse_args(argv)

    # The point match is read from the pinned report either way: it is GADM against Natural Earth,
    # and no Overture release enters it.
    stored = [replace(m, key=None, key_verdict=None, key_from=None, candidates=None)
              for m in load_report(args.reports)]
    store = BoundaryStore(args.data, allow_download=False)
    matches = combine_from_reports(stored, store, args.reports, args.overture_release)
    describe_keys(matches)

    def register_name(code):
        held = pycountry.subdivisions.get(code=code)
        return held.name if held else None

    suspects = register_suspects(matches, register_name)
    print(f"\n{len(suspects)} key(s) whose code the ISO register names as something unlike the unit:")
    for m, held in suspects:
        print(f"  {m.code:<12} {m.name:<28} [{m.join_key}] register: {held}  ({'+'.join(m.key_from or [])})")
    print(f"\nwrote {write_report(matches, args.reports, args.overture_release)}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
