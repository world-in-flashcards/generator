"""Derive `level0_sources.toml`, the dataset drawing each country card's outline, from `reports/outline_sources.json`.

    uv run python -m src.level0_derive            # dry run: what would change, per country
    uv run python -m src.level0_derive --write    # write the table

The report is written by `src/outlines.py` (`uv run python -m src.outlines --all`),
which measures every card's outline across the datasets. No re-measuring here: every figure is the
report's, and the choice is the rulings', by Jens Nordmark (@nordmarj):

- **2026-09-26**: only a card Natural Earth fails (extent, ground or position) moves; not the 11
  where no source passes, nor the 9 contested, where the sources split along a sovereignty line;
  among the passing candidates (gadm, gb, cod, ovt, wb), the one closest to the published area;
  a tie - two distances within half a unit of
  the published figure's last significant digit - is broken by detail: the coarsest within one
  pixel, else the finest.
- **2026-09-27, the vertex-spacing cap**: a passing source whose median vertex spacing is more
  than `MAX_SPACING_PX` card pixels cannot be picked. The cap limits which *replacement* can be
  chosen and never the fallback: Natural Earth is kept whatever its spacing, being coarser than
  4 px itself on 51 cards. A card whose every passing source is over the cap keeps Natural Earth.
- **2026-09-27, single cards** (`RULED`): Turkmenistan keeps Natural Earth, the Caribbean
  Netherlands takes GADM, which fails only the ground test and against a weak consensus, and Hong
  Kong, where no source passes, takes the World Bank, which draws its islands.
- **2026-10-27, a ruled card Natural Earth passes** (`RULED`): the Republic of the Congo takes the
  World Bank, whose line Overture's subdivisions follow; a ruling is applied before the pass test.
- **2026-09-27, a note on a row** (`NOTES`): a sentence appended to a derived row's reason, where
  a question about the pick is left to another ruling (Armenia's Artsvashen exclave, to the
  sovereignty questions).

The published figure is the report's `published` (Wikidata P2046 best rank) unless no passing
source is within the extent threshold of it, in which case it is the candidate figure the passers
passed the extent test against (Wallis and Futuna alone: 274 against 142.42).

`--write` reproduces the committed table byte for byte (line endings aside), and
`tests/test_level0.py` holds it to that.
"""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from decimal import Decimal
from pathlib import Path

from . import safewrite
from . import judgements as _judgements
from . import datasets

REPO = Path(__file__).resolve().parents[1]
REPORT = REPO / "reports" / "outline_sources.json"
TABLE = REPO / "level0_sources.toml"

# Ruled 2026-09-27 by Jens Nordmark (@nordmarj). Measured on the 65 picks before it was ruled: a cap
# of 3 px moves five cards (AIA, BES, CXR, FRO, WSM) and 4 px two (AIA, BES), with no visible
# difference on the three that 3 px adds; FRO's Overture at 3.97 px stays, the test being strict.
MAX_SPACING_PX = 4.0

# The rows: assets/notes/level0_rulings.tsv, rows `contested`.
CONTESTED = _judgements.loaded()['level0_derive.CONTESTED']
# The rows: assets/notes/level0_rulings.tsv, rows `no-pass`.
NO_PASS = _judgements.loaded()['level0_derive.NO_PASS']
CANDIDATES = ("gadm", "gb", "cod", "ovt", "wb")
NAMES = {"ne": "Natural Earth", "gadm": "GADM", "gb": "geoBoundaries", "cod": "COD-AB",
         "ovt": "Overture", "wb": "World Bank", "cgaz": "CGAZ"}

# A card Jens Nordmark (@nordmarj) ruled on alone. ``source`` None keeps Natural Earth; a source draws the card
# from it, whatever the rule would pick. The ruling's prose opens the row's reason.
# The rows: assets/notes/level0_rulings.tsv, rows `ruled`.
RULED: dict[str, dict] = _judgements.loaded()['level0_derive.RULED']

# A sentence appended to a [country] row's reason: a question about the pick left to another
# ruling. It changes the row's content, so the country's cards take a new cache key.
# The rows: assets/notes/level0_rulings.tsv, rows `note`.
NOTES: dict[str, str] = _judgements.loaded()['level0_derive.NOTES']

# The island rule, ruled 2026-09-27 by Jens Nordmark (@nordmarj): a replacement must draw
# every island that at least two sources other than it draw as an island at ISLAND_PX or more on
# the card. A source *draws P as an island* when it has a part within ISLAND_MATCH_PX of P at most
# ISLAND_RATIO times P's size (sizes are a part's longest bounding-box side, in the card's finest
# pixel); a candidate *draws* the island when it has such a part, of any size, or its own ground
# covers it (overlaps it, or holds ISLAND_COVER of it within ISLAND_MATCH_PX). Natural Earth, the
# fallback, is exempt, as it is from the cap. Measured by `--islands` into ISLANDS, which the
# derivation reads; the geometry is never read here otherwise.
ISLAND_PX = 5.0
ISLAND_MATCH_PX = 2.0
ISLAND_RATIO = 3.0
ISLAND_COVER = 0.5
ISLANDS = REPO / "reports" / "outline_islands.json"

# A card the island rule is not applied to, by a ruling, with the reason appended to its row.
# The rows: assets/notes/level0_rulings.tsv, rows `island-hold`.
ISLAND_HOLDS: dict[str, str] = _judgements.loaded()['level0_derive.ISLAND_HOLDS']

# Why each [flagged] card has no passing source, read off the report on 2026-09-26.
# The rows: assets/notes/level0_rulings.tsv, rows `reading`.
READING = _judgements.loaded()['level0_derive.READING']

HEADER = '''# Which dataset draws a country card's own outline. Read by src/level0.py; written by
# src/level0_derive.py (`uv run python -m src.level0_derive --write`) - edit the rule there, not here.
#
# Natural Earth draws every country card that has no row here, and for the large countries it is
# the right choice: generalised for about 1:10,000,000, it is adequate at the scale their cards
# render at. A row names the dataset that draws the card instead, where Natural Earth fails.
#
# Every figure is from the outline report (`uv run python -m src.outlines --all`, measured 2026-10-18), and
# the choice follows the rulings of 2026-09-26 by Jens Nordmark (@nordmarj):
#
#   1. Only where Natural Earth fails a correctness test - extent (area more than 25% from the
#      published figure), ground (more than 1 px of mean edge displacement from the other sources'
#      consensus) or position (centroid more than 2 px off it, per landmass) - on the card's finest
#      view: the detail panel's pixel where the card has one.
#   2. Among the sources that pass all three, the one closest to the published area. Detail - the
#      median vertex spacing against the pixel - only breaks a remaining tie, taken as two
#      distances within half a unit of the published figure's last significant digit; then the
#      coarsest source within a pixel wins, else the finest.
#   3. The World Bank's admin 0 is a source like the others.
#   4. Where no source passes ([flagged]) and where the sources split along a sovereignty line
#      ([contested]), the card keeps Natural Earth and the section says why.
#
# And the cap, ruled 2026-09-27 by Jens Nordmark (@nordmarj): a passing source whose median vertex
# spacing is more than 4 card pixels cannot be picked. It limits the replacement, never the
# fallback - Natural Earth is kept whatever its spacing - and it moved Anguilla from Overture to GADM.
#
# A card Jens Nordmark (@nordmarj) has ruled on individually is under [ruled], with the ruling in its reason:
# Turkmenistan keeps Natural Earth, its published area counting a lagoon every passing source
# draws as land; the Caribbean Netherlands takes GADM, which the rule would not pick; Hong Kong,
# where no source passes, takes the World Bank, the one source drawing its islands on a plausible coast.
#
# The published figure is Wikidata's P2046 (best rank), or, where every passing source is more
# than 25% from it, the published figure they passed against (Wallis and Futuna only).
#
#   source         gadm | gb | cod | ovt | wb
#   key            the code the source is joined on: GADM's file code (gadm41_<key>.gpkg, layer
#                  ADM_ADM_0), geoBoundaries' and COD-AB's alpha-3, Overture's alpha-2 (country or
#                  dependency land areas, unioned), the World Bank's ISO_A3 (every row unioned)
#   area_km2       the chosen outline's geodesic area
#   published_km2  the figure it was chosen against, and published_from where that comes from
#   ground_px      mean edge displacement from the other sources' consensus, in pixels
#   position_px    centroid offset from that consensus, in pixels
#   spacing_m      median vertex spacing of the raw outline; pixel_m the card's finest pixel
#
# A named file that is not there is an error (config.py), never a silent all-Natural-Earth.

default = "ne"
'''

FLAGGED_HEADER = '''# ---------------------------------------------------------------------------------------------
# Kept on Natural Earth because no source passes the three correctness tests. Each is also a
# `research` row in assets/notes/research.tsv, for a later reading.
'''

CAPPED_HEADER = '''# ---------------------------------------------------------------------------------------------
# Kept on Natural Earth because every source that passes is coarser than the 4 px cap.
'''

RULED_HEADER = '''# ---------------------------------------------------------------------------------------------
# Ruled one card at a time by Jens Nordmark (@nordmarj): kept on Natural Earth although sources pass, where the
# closest-area rule (2 above) chose a source that is wrong on the card for a reason the published
# figure cannot see - or drawn from a source the rule would not pick, with the measured figures.
'''

ISLANDED_HEADER = '''# ---------------------------------------------------------------------------------------------
# Kept on Natural Earth because every source that passes within the cap misses an island.
'''

CONTESTED_HEADER = '''# ---------------------------------------------------------------------------------------------
# Kept on Natural Earth: the sources split along the sovereignty line, not along accuracy,
# so an outline here asserts a sovereignty, and that is a ruling, not a geometry test.
'''


def precision(x: float) -> float:
    """Half a unit of the figure's last significant digit."""
    s = format(Decimal(repr(float(x))).normalize(), "f")
    if "." in s:
        return 0.5 * 10 ** -len(s.split(".")[1])
    return 0.5 * 10 ** (len(s) - len(s.rstrip("0")))


def spacing_px(card: dict, source: str) -> float:
    entry = card["sources"][source]
    return entry.get("spacing_px", entry["spacing_m"] / card["px_m"])


def within_cap(card: dict, names, cap: float = MAX_SPACING_PX) -> list[str]:
    """The passing sources a card may be drawn from: none coarser than ``cap`` pixels."""
    return [n for n in names if spacing_px(card, n) <= cap]


def economy(card: dict, names):
    px = card["px_m"]
    within = [n for n in names if card["sources"][n]["spacing_m"] <= px]
    if within:
        return max(within, key=lambda n: card["sources"][n]["spacing_m"]), "the coarser within a pixel"
    return min(names, key=lambda n: card["sources"][n]["spacing_m"]), "the finest, none resolving to a pixel"


def figure(card: dict, passers, extent_rel: float):
    pub = card["published"]
    src = card["sources"]
    if any(abs(src[n]["area_km2"] - pub["km2"]) / pub["km2"] <= extent_rel for n in passers):
        return pub["km2"], pub["from"], ""
    best = None
    for cand in card.get("published_candidates") or []:
        ok = sum(abs(src[n]["area_km2"] - cand["km2"]) / cand["km2"] <= extent_rel for n in passers)
        if ok and (best is None or ok > best[0]):
            best = (ok, cand)
    cand = best[1]
    return cand["km2"], cand["from"], (f"; the passers are all more than {extent_rel:.0%} from "
                                       f"{pub['from']}'s {pub['km2']:g} km2, so its other published "
                                       f"figure is used")


def key_for(code: str, source: str, join: dict) -> str:
    j = join.get(source, "")
    if source == "gadm":
        return j.split("gadm41_")[1].split(".gpkg")[0]
    if source == "ovt":
        return j.split("alpha-2 ")[1].split(" ")[0]
    return code  # gb, cod, wb: the alpha-3 itself (the World Bank reader applies its own CODE_ALIASES)


def fa(x: float) -> str:
    return f"{x:,.0f}" if x >= 1000 else (f"{x:.1f}" if x >= 100 else f"{x:.4g}")


def fnum(x: float, nd: int) -> float:
    return float(f"{x:.{nd}g}")


def s(x) -> str:
    return json.dumps(x, ensure_ascii=False)


def passing(card: dict) -> list[str]:
    return [n for n in CANDIDATES if n in card["sources"] and card["sources"][n].get("passes")]


def describe_islands(islands: list[dict]) -> str:
    """``1 island (0.25 km2, 5.7 px across, at -19.72, 63.30, drawn by GADM and Overture)``."""
    def one(i):
        by = [NAMES[n] for n in sorted(i["drawn_by"])]
        return (f"{i['km2']:.2g} km2, {i['across_px']:.1f} px across, at {i['lat']:.2f}, "
                f"{i['lon']:.2f}, drawn by {', '.join(by[:-1]) + ' and ' + by[-1] if len(by) > 1 else by[0]}")
    return (f"{len(islands)} island{'s' if len(islands) != 1 else ''} ("
            + "; ".join(one(i) for i in islands) + ")")


def draws_every_island(names, missed: dict[str, list] | None, code: str = "") -> list[str]:
    """The sources among ``names`` that miss no island; all of them where ``missed`` is None (the
    rule not applied). A source the measurement did not test is an error, never a pass."""
    if missed is None:
        return list(names)
    absent = [n for n in names if n not in missed]
    if absent:
        raise KeyError(f"{code}: {', '.join(absent)} not measured for islands in {ISLANDS.name}; "
                       f"run `python -m src.level0_derive --islands`")
    return [n for n in names if not missed[n]]


def choose(card: dict, extent_rel: float, cap: float = MAX_SPACING_PX,
           missed: dict[str, list] | None = None, code: str = ""):
    """``(pick, why, published, published_from, passers)``; ``pick`` is None where every passing
    source is over the cap, or misses an island (``missed``: source -> the islands it misses, as
    `--islands` measured them; None applies no island rule)."""
    src = card["sources"]
    passers = passing(card)
    pub, pub_from, note = figure(card, passers, extent_rel)
    within = within_cap(card, passers, cap)
    over = [n for n in passers if n not in within]
    eligible = draws_every_island(within, missed, code)
    if not eligible:
        return None, "", pub, pub_from, passers
    dist = {n: abs(src[n]["area_km2"] - pub) for n in eligible}
    best = min(dist.values())
    tol = precision(pub)
    tied = [n for n in eligible if dist[n] - best <= tol]
    capped = ""
    closer = [n for n in over if abs(src[n]["area_km2"] - pub) < best]
    if closer:
        # The cap changed the pick: the reason says so, and only then, so an unaffected row keeps
        # its content and its cards their cache key.
        capped = (f" of the sources within the {cap:g} px vertex-spacing cap ("
                  + ", ".join(f"{NAMES[n]} is closer at {fa(src[n]['area_km2'])} km2 but draws "
                              f"{spacing_px(card, n):.1f} px between vertices" for n in closer) + ")")
    refused = [n for n in within if n not in eligible and abs(src[n]["area_km2"] - pub) < best]
    if refused:
        # The island rule changed the pick: said, as the cap's change is, only where it did.
        capped += (f" of the sources that draw every island at least two others draw at "
                   f"{ISLAND_PX:g} px or more ("
                   + ", ".join(f"{NAMES[n]} is closer at {fa(src[n]['area_km2'])} km2 but misses "
                               f"{describe_islands(missed[n])}" for n in refused) + ")")
    if len(tied) == 1:
        pick = tied[0]
        why = f"{NAMES[pick]} is closest to the published {fa(pub)} km2{capped}"
    else:
        pick, how = economy(card, tied)
        why = (f"{' and '.join(NAMES[n] for n in tied)} tie on area (within {tol:g} km2, half a unit "
               f"of the published {pub:g}){capped}; detail breaks it: {NAMES[pick]}, {how}")
    return pick, why + note, pub, pub_from, passers


def ne_desc(card: dict) -> str:
    ne = card["sources"]["ne"]
    t = ne.get("test") or {}
    if ne.get("passes"):
        # A ruled card only (`RULED`): the rule never moves a card Natural Earth passes.
        return (f"Natural Earth passes ({fa(ne['area_km2'])} km2, {t.get('sd_px', 0):.1f} px of edge, "
                f"{ne.get('position_px', 0):.1f} px off)")
    if not t or not t.get("k_others"):
        return (f"Natural Earth fails {'+'.join(ne['fails'])} ({fa(ne['area_km2'])} km2; "
                f"no other dataset to measure its ground or position against)")
    return (f"Natural Earth fails {'+'.join(ne['fails'])} ({fa(ne['area_km2'])} km2, "
            f"{t.get('sd_px', 0):.1f} px of edge, {ne.get('position_px', 0):.1f} px off)")


def _row(code, pick, card, pub, pub_from, reason) -> str:
    e = card["sources"][pick]
    t = e.get("test") or {}
    return f'''source = {s(pick)}
key = {s(key_for(code, pick, card['join']))}
area_km2 = {fnum(e['area_km2'], 6)}
published_km2 = {fnum(pub, 8)}
published_from = {s(pub_from)}
ground_px = {round(t.get('sd_px', 0.0), 2)}
position_px = {round(e.get('position_px', 0.0), 2)}
spacing_m = {round(e['spacing_m'], 1)}
pixel_m = {round(card['px_m'], 1)}
reason = {s(reason)}
'''


def _drawn_also(card: dict) -> str:
    others = sorted(n for n in card["sources"] if n != "ne")
    return ", ".join(NAMES[n] + (" (a vote only)" if n == "cgaz" else "") for n in others)


def _held(code: str, card: dict, reason: str, digits: int) -> str:
    fails = {n: e["fails"] for n, e in card["sources"].items() if n != "cgaz" and e.get("fails")}
    areas = {n: fnum(e["area_km2"], digits) for n, e in card["sources"].items()}
    pub = card.get("published") or {}
    pub_lines = (f"published_km2 = {fnum(pub['km2'], 8)}\npublished_from = {s(pub['from'])}\n" if pub
                 else 'published_from = "no published area in Wikidata or the stored infobox"\n')
    return f'''reason = {s(reason)}
{pub_lines}areas_km2 = {{ {', '.join(f'{n} = {v}' for n, v in areas.items())} }}
fails = {{ {', '.join(f'{n} = {s(v)}' for n, v in fails.items())} }}
'''


def derive(report: dict, ruled: dict | None = None, cap: float = MAX_SPACING_PX,
           islands: dict | None = None) -> tuple[str, dict]:
    """The table's text, and a summary: ``{"rows": {code: source}, "changed": [...], ...}``.

    ``islands`` is the `--islands` report; None applies no island rule (the unit tests of the other
    rules). Given, every card that reaches the choice must be in it."""
    ruled = RULED if ruled is None else ruled
    cards = report["countries"]
    extent_rel = report["thresholds"]["extent_rel"]
    rows, flagged, capped, islanded, ruled_out, contested, changed = [], [], [], [], [], [], []
    picks: dict[str, str] = {}
    for code in sorted(cards):
        card = cards[code]
        # A ruling outranks the rule, whether Natural Earth passes or not: the Congo's card passes and
        # was ruled onto the World Bank (2026-10-27). Every other ruled card fails, so the order of
        # these two tests moves no other row.
        if code in ruled and code not in CONTESTED:
            ruled_out.append(code)
            continue
        if card["sources"]["ne"].get("passes"):
            continue
        if code in CONTESTED:
            contested.append(code)
            continue
        if code in NO_PASS:
            flagged.append(code)
            continue
        measured = None
        if islands is not None:
            if code not in islands["cards"]:
                raise KeyError(f"{code} is not in {ISLANDS.name}; run `python -m src.level0_derive --islands`")
            measured = islands["cards"][code]["missed"]
        missed = None if code in ISLAND_HOLDS else measured
        pick, why, pub, pub_from, passers = choose(card, extent_rel, cap, missed, code)
        if pick is None:
            (capped if choose(card, extent_rel, cap)[0] is None else islanded).append(code)
            continue
        # A rule that did not move this card leaves the reason the rule before it wrote: a row whose
        # content changes re-renders the country's cards (the row is in their cache key). So the
        # cap's wording appears only where the cap moved the pick - five rows would otherwise change
        # for a tie with an over-cap Overture the finer source won anyway - and the island rule's
        # only where it did.
        uncapped = choose(card, extent_rel, float("inf"))
        before_islands = choose(card, extent_rel, cap)
        if uncapped[0] == pick:
            why = uncapped[1]
        elif before_islands[0] == pick:
            why = before_islands[1]
        picks[code] = pick
        old = card.get("recommended")
        reason = (f"{ne_desc(card)}; passing (km2): "
                  + ", ".join(f"{n} {fa(card['sources'][n]['area_km2'])}" for n in passers) + f"; {why}")
        if old != pick:
            changed.append((code, old, pick))
            reason += f"; the least-detailed rule had taken {NAMES[old]}"
        if code in NOTES:
            reason += f"; {NOTES[code]}"
        if code in ISLAND_HOLDS:
            reason += f"; {ISLAND_HOLDS[code]}"
            if measured is not None and measured.get(pick):
                would = choose(card, extent_rel, cap, measured, code)[0]
                reason += (f" - it would refuse {NAMES[pick]}, which misses "
                           f"{describe_islands(measured[pick])}, and take "
                           f"{NAMES[would] if would else 'Natural Earth'}")
        rows.append(f"[country.{code}]\n" + _row(code, pick, card, pub, pub_from, reason))

    out = [HEADER] + rows
    out.append(FLAGGED_HEADER)
    for code in flagged:
        card = cards[code]
        also = _drawn_also(card)
        reason = f"no source passes: {READING[code]}; {ne_desc(card)}" + (f"; drawn also by {also}" if also else "")
        out.append(f"[flagged.{code}]\n" + _held(code, card, reason, 5))
    if capped:
        out.append(CAPPED_HEADER)
        for code in capped:
            card = cards[code]
            over = ", ".join(f"{NAMES[n]} {spacing_px(card, n):.1f} px" for n in passing(card))
            reason = (f"every passing source is over the {cap:g} px cap ({over}); {ne_desc(card)}; "
                      f"drawn also by {_drawn_also(card)}")
            out.append(f"[flagged.{code}]\n" + _held(code, card, reason, 5))
    if islanded:
        out.append(ISLANDED_HEADER)
        for code in islanded:
            card = cards[code]
            missed = islands["cards"][code]["missed"]
            each = "; ".join(f"{NAMES[n]} misses {describe_islands(missed[n])}"
                             for n in within_cap(card, passing(card), cap))
            reason = (f"every passing source within the cap misses an island: {each}; {ne_desc(card)}; "
                      f"drawn also by {_drawn_also(card)}")
            out.append(f"[flagged.{code}]\n" + _held(code, card, reason, 5))
    out.append(RULED_HEADER)
    for code in ruled_out:
        card, rule = cards[code], ruled[code]
        also = _drawn_also(card)
        if rule["source"] is None:
            out.append(f"[ruled.{code}]\n" + _held(code, card, f"{rule['ruling']} Drawn also by {also}", 5))
            continue
        picks[code] = rule["source"]
        passers = passing(card)
        pub = card["published"]
        reason = (f"{rule['ruling']}; {ne_desc(card)}; passing (km2): "
                  + (", ".join(f"{n} {fa(card['sources'][n]['area_km2'])}" for n in passers) or "none")
                  + f"; drawn also by {also}")
        out.append(f"[ruled.{code}]\n" + _row(code, rule["source"], card, pub["km2"], pub["from"], reason))
    out.append(CONTESTED_HEADER)
    for code in contested:
        card = cards[code]
        areas = {n: fnum(e["area_km2"], 6) for n, e in card["sources"].items()}
        pub = card.get("published") or {}
        reason = f"contested: {ne_desc(card)}; the measured pick, {card.get('recommended')}, is not a recommendation"
        out.append(f'''[contested.{code}]
reason = {s(reason)}
published_km2 = {fnum(pub['km2'], 8)}
published_from = {s(pub['from'])}
areas_km2 = {{ {', '.join(f'{n} = {v}' for n, v in areas.items())} }}
''')
    summary = {"rows": picks, "changed": changed, "flagged": flagged, "capped": capped, "islanded": islanded,
               "ruled": ruled_out, "contested": contested}
    return "\n".join(out), summary


# --------------------------------------------------------------------------- the island measurement

def _across(part) -> float:
    x0, y0, x1, y1 = part.bounds
    return max(x1 - x0, y1 - y0)


def missed_islands(geo: dict, px: float, candidates, to_lonlat=None) -> dict[str, list[dict]]:
    """For each candidate, the islands it misses. ``geo`` is every source's outline (``"ne"`` among
    them) in a metric projection; ``px`` the card's finest pixel in metres; ``to_lonlat`` maps a
    projected point to (lon, lat) for the report, identity where None.

    An *island* for candidate X is a part P of a source other than X, at least ISLAND_PX across,
    that at least two sources other than X - P's own among them - draw as an island at ISLAND_PX or
    more: a part within ISLAND_MATCH_PX of P, at most ISLAND_RATIO times its size. Two, so that one
    source's misplacement is no island (Natural Earth's Agaléga, 18 px from where the four others
    put it); the ratio, so that a piece one source draws apart and the others join to a coast is
    none either. X draws it with any part within ISLAND_MATCH_PX at most ISLAND_RATIO times P's
    size, or its own ground over it - overlapping P, or holding ISLAND_COVER of it within
    ISLAND_MATCH_PX. Distance to X's nearest part is not the test: Artsvashen lies 2.3 px from
    COD-AB's Armenian mainland, and "a part within 3 px" read COD-AB as drawing the exclave it
    omits. One island several sources draw is one entry, clustered by reach."""
    import shapely

    match = ISLAND_MATCH_PX * px
    parts = {s: [p for p in shapely.get_parts(g) if p.area > 0] for s, g in geo.items()}
    grown = {s: g.buffer(match) for s, g in geo.items()}
    for g in list(geo.values()) + list(grown.values()):
        shapely.prepare(g)

    def drawers(P):
        """{source: (the largest island-sized part within reach of P in px, or None; covers P)}."""
        out = {}
        a = _across(P)
        for s in geo:
            near = [q for q in parts[s] if q.distance(P) <= match]
            if not near:
                continue
            isl = [_across(q) for q in near if _across(q) <= ISLAND_RATIO * a]
            piece = shapely.clip_by_rect(grown[s], *P.bounds)
            covers = geo[s].intersects(P) or (not piece.is_empty
                                             and P.intersection(piece).area >= ISLAND_COVER * P.area)
            out[s] = (max(isl) / px if isl else None, bool(covers))
        return out

    big = [(s, p, drawers(p)) for s, ps in sorted(parts.items()) for p in ps if _across(p) >= ISLAND_PX * px]
    result: dict[str, list[dict]] = {}
    for x in candidates:
        missed = []
        for s, p, d in big:
            if s == x:
                continue
            support = {k: v[0] for k, v in d.items() if k != x and v[0] is not None}
            if sum(v >= ISLAND_PX for v in support.values()) < 2:
                continue  # not an island two sources other than X draw at ISLAND_PX or more
            mine = d.get(x)
            if mine is not None and (mine[0] is not None or mine[1]):
                continue  # X draws it
            pt = p.representative_point()
            lon, lat = to_lonlat(pt.x, pt.y) if to_lonlat else (pt.x, pt.y)
            missed.append(dict(source=s, lat=round(lat, 4), lon=round(lon, 4),
                               km2=round(p.area / 1e6, 4), across_px=round(_across(p) / px, 1),
                               drawn_by={k: round(v, 1) for k, v in sorted(support.items())},
                               nearest_px=round(geo[x].distance(p) / px, 1), poly=p))
        groups: list[list[dict]] = []
        for m in sorted(missed, key=lambda m: (-m["poly"].area, m["source"])):
            for g in groups:
                if g[0]["poly"].distance(m["poly"]) <= match:
                    g.append(m)
                    break
            else:
                groups.append([m])
        islands = []
        for g in groups:
            head = {k: v for k, v in g[0].items() if k != "poly"}
            head["drawn_by"] = {k: max(m["drawn_by"].get(k, 0) for m in g)
                                for k in sorted({k for m in g for k in m["drawn_by"]})}
            head["nearest_px"] = min(m["nearest_px"] for m in g)
            islands.append(head)
        result[x] = islands
    return result


def measured_cards(report: dict, ruled: dict | None = None) -> list[str]:
    """The cards the derivation chooses for, and so the island rule measures."""
    ruled = RULED if ruled is None else ruled
    return [c for c, card in sorted(report["countries"].items())
            if not card["sources"]["ne"].get("passes")
            and c not in CONTESTED and c not in ruled and c not in NO_PASS]


def measure_islands(report: dict, codes=None) -> dict:
    """Read every source's outline for the cards the derivation chooses for, and measure the islands
    each source within the cap misses. Slow: it reads the geometry the report measured."""
    import hashlib

    import shapely
    from pyproj import CRS, Transformer
    from shapely.ops import transform

    from . import level0
    from .boundaries import BoundaryStore
    from .config import RunConfig

    cfg = RunConfig.load(REPO / "config.toml")
    store = BoundaryStore.from_config(cfg)
    store.neighbour_outlines = {}                          # Natural Earth's rows as published, a candidate like the others
    data = Path(cfg.data_dir)
    extent_rel = report["thresholds"]["extent_rel"]
    out = {"outline_report_sha256": hashlib.sha256(REPORT.read_bytes()).hexdigest(),
           "thresholds": {"island_px": ISLAND_PX, "match_px": ISLAND_MATCH_PX, "ratio": ISLAND_RATIO,
                          "cover": ISLAND_COVER, "cap_px": MAX_SPACING_PX},
           "cards": {}}
    for code in codes or measured_cards(report):
        card = report["countries"][code]
        raw = {"ne": store.natural_earth_geometry(code)}
        for s in CANDIDATES:
            if s in card["sources"]:
                raw[s] = level0.read(s, data, key_for(code, s, card["join"]))
        centre = shapely.union_all(list(raw.values())).centroid
        crs = CRS.from_proj4(f"+proj=laea +lat_0={centre.y} +lon_0={centre.x} +datum=WGS84 +units=m")
        fwd = Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform
        back = Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform
        geo = {s: shapely.make_valid(transform(fwd, g)) for s, g in raw.items()}
        tested = within_cap(card, passing(card))
        missed = missed_islands(geo, card["px_m"], tested, to_lonlat=back)
        out["cards"][code] = {"px_m": round(card["px_m"], 1), "tested": tested, "missed": missed}
        pick = choose(card, extent_rel, missed=missed, code=code)[0]
        print(f"{code}: " + ", ".join(f"{n} {len(missed[n])}" for n in tested)
              + f" missed; the rule takes {pick or 'ne'}", flush=True)
    return out


def load_islands(path: Path = ISLANDS, report_path: Path = REPORT) -> dict:
    """The `--islands` report. Refused when absent, or measured on another outline report."""
    if not path.exists():
        raise FileNotFoundError(f"{path} is not on disk; run `python -m src.level0_derive --islands`")
    islands = json.loads(path.read_text(encoding="utf-8"))
    import hashlib

    if islands.get("outline_report_sha256") != hashlib.sha256(report_path.read_bytes()).hexdigest():
        raise ValueError(f"{path.name} was measured on another {report_path.name}; rerun --islands")
    return islands


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="level0_derive", description=__doc__.split("\n")[0])
    ap.add_argument("--report", type=datasets.resolve, default=REPORT)
    ap.add_argument("--out", type=datasets.resolve, default=TABLE)
    ap.add_argument("--islands-report", type=datasets.resolve, default=ISLANDS)
    ap.add_argument("--islands", action="store_true",
                    help="measure the islands each candidate misses, reading the geometry, into the "
                         "islands report (slow); then derive as usual")
    ap.add_argument("--write", action="store_true", help="write the table (default: a dry run)")
    args = ap.parse_args(argv)
    report = json.loads(args.report.read_text(encoding="utf-8"))
    if args.islands:
        measured = measure_islands(report)
        args.islands_report.write_text(json.dumps(measured, indent=1, ensure_ascii=False),
                                       encoding="utf-8", newline="\n")
        print(f"wrote {args.islands_report}")
    text, summary = derive(report, islands=load_islands(args.islands_report, args.report))
    now = {}
    if args.out.exists():
        table = tomllib.loads(args.out.read_text(encoding="utf-8"))
        now = {c: r["source"] for c, r in table.get("country", {}).items()}
        now.update({c: r["source"] for c, r in table.get("ruled", {}).items() if "source" in r})
    for code in sorted(set(now) | set(summary["rows"])):
        if now.get(code) != summary["rows"].get(code):
            print(f"{code}: {now.get(code, 'ne')} -> {summary['rows'].get(code, 'ne')}")
    counts: dict[str, int] = {}
    for source in summary["rows"].values():
        counts[source] = counts.get(source, 0) + 1
    print(f"{len(summary['rows'])} cards leave Natural Earth: "
          + ", ".join(f"{n} {k}" for k, n in sorted(counts.items(), key=lambda kv: -kv[1])))
    print(f"held: {len(summary['flagged'])} flagged, {len(summary['capped'])} over the cap, "
          f"{len(summary['islanded'])} missing an island, "
          f"{len(summary['ruled'])} ruled, {len(summary['contested'])} contested")
    if args.write:
        safewrite.write_text(args.out, text, encoding="utf-8", newline="\n")
        print(f"wrote {args.out}")
    else:
        print("dry run; --write to write")
    return 0


if __name__ == "__main__":
    sys.exit(main())
