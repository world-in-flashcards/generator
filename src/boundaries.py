"""Region code -> geometry and attributes.

Three datasets. Two are fetched on first use into ``data/boundaries/`` and cached there:

* **Natural Earth** 10m admin-0 (public domain) - country outlines, the world context
  layer, and the alpha-2 -> alpha-3 table.
* **GADM 4.1**, one GeoPackage per country (free for non-commercial use,
  *redistribution not permitted*) - first-level subdivisions and the GID_1 scheme.

The third is **never** fetched: Marine Regions' EEZ dataset (CC-BY 4.0) sits behind a
form asking for name, organisation and purpose, so the user downloads it once and points
the config at the file. It supplies the waters that make an atoll nation drawable.

Nothing here knows about Anki, PNGs or matplotlib. It answers two questions: what is
the geometry of this code, and what should be drawn around it for context.
"""

from __future__ import annotations

import collections
import hashlib
import re
import shutil
import sys
import threading
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

import geopandas as gpd
import pandas as pd
import pyogrio
import requests
import shapely
from shapely import make_valid, union_all
from shapely.geometry.base import BaseGeometry

from . import iso3166_2
from .codes import CodeProblem, Level, RegionCode
from .judgements import JOINED_SOURCES as _JOINED_SOURCES, loaded as _loaded_judgements
from wif_map import readers as _readers
# The dataset readers and repairs live in the map renderer (`wif_map.readers`); they are re-exported,
# so every caller and test still names them here; those that take a table are wrapped below with this
# project's tables.
from wif_map.readers import (  # noqa: F401
    _text, _category, _first_valid, normalise_gid, normalise_iso3166_2, is_placeholder_code, drop_unidentified,
    _polygonal, _parts_of, gadm_gid_level, _without_cut_off, cut_own_ground, internal_waters, geodesic_gap_m,
    card_for_zone, zone_islands, territorial_sea, _unclaimed_land, boxes_and_shapes_meet_lonlat, _metres_to,
    _part_at, _refile_ground, _refile_parts, _drop_ground, _overture_water_wanted, _base_selection)
from . import datasets

# The project's judgements on the datasets, read from the data repo's tables (`src/judgements.py`).
_JUDGEMENTS = _loaded_judgements()

# Bumped by hand when the way this module *selects and assembles* units changes, exactly as
# `render.RENDER_ALGORITHM_VERSION` is bumped for the way a map is drawn. It is one half of a
# map's data key (:mod:`src.datastamp`): the stamp covers the data files and the tables, and
# this covers the code that reads them - `_load_ne_layer`, `context`, `subdivision_gap`,
# `admin1_ne`, `admin1_gb`, `admin1_ovt`, `admin1_cod`, `adm1`, `adm2`, `normalise_iso3166_2`,
# `is_placeholder_code` and `drop_unidentified`. Change any of those in a way that can move a
# polygon or a membership, and bump this.
#
# **Hashing this module's source was considered and rejected**: the prose here is rewritten
# constantly, so a prose-triggered full re-render would fire weekly, and a check people learn
# to silence is worse than no check.
BOUNDARY_ALGORITHM_VERSION = 1

# --- sources -------------------------------------------------------------------

NE_COUNTRIES_URL = "https://naciscdn.org/naturalearth/10m/cultural/ne_10m_admin_0_countries.zip"
NE_COUNTRIES_MIRROR = "https://naturalearth.s3.amazonaws.com/10m_cultural/ne_10m_admin_0_countries.zip"
NE_ATTRIBUTION = "Natural Earth (public domain), https://www.naturalearthdata.com/"

# The countries layer folds several dependencies into their sovereign: French Guiana and
# Reunion sit inside France, Svalbard inside Norway. The map-units layer splits exactly
# those, so it is the fallback for any code the countries layer does not carry.
NE_MAP_UNITS_URL = "https://naciscdn.org/naturalearth/10m/cultural/ne_10m_admin_0_map_units.zip"
NE_MAP_UNITS_MIRROR = "https://naturalearth.s3.amazonaws.com/10m_cultural/ne_10m_admin_0_map_units.zip"

# Natural Earth's Antarctic claims: ten sector polygons from 60 S to the pole, keyed on Natural
# Earth's sovereignty code (`sov_a3`: `AU1`, `GB1`, ...) and carrying no code of their own
# (`data/boundaries/NE_EXTRA_LAYERS.md`). The eight official ones are level-0 cards since
# 2026-10-03 - `ANTARCTIC_CLAIMS`, beside `NON_ISO_LEVEL0`.
NE_ANTARCTIC_CLAIMS = "ne_10m_admin_0_antarctic_claims"
NE_ANTARCTIC_CLAIMS_URL = f"https://naciscdn.org/naturalearth/10m/cultural/{NE_ANTARCTIC_CLAIMS}.zip"
NE_ANTARCTIC_CLAIMS_MIRROR = f"https://naturalearth.s3.amazonaws.com/10m_cultural/{NE_ANTARCTIC_CLAIMS}.zip"

# Natural Earth's breakaway and disputed areas (5.1.1, on disk since before 2026-09-26): 99 polygons
# keyed on Natural Earth's own `BRK_A3` (`B28`, `B35` ...), which no other dataset uses. Four are
# level-0 cards since 2026-10-07 - `NE_BREAKAWAY_UNITS`, beside `NON_ISO_LEVEL0`.
NE_DISPUTED_AREAS = "ne_10m_admin_0_disputed_areas"
NE_DISPUTED_AREAS_URL = f"https://naciscdn.org/naturalearth/10m/cultural/{NE_DISPUTED_AREAS}.zip"
NE_DISPUTED_AREAS_MIRROR = f"https://naturalearth.s3.amazonaws.com/10m_cultural/{NE_DISPUTED_AREAS}.zip"

# ISO 3166-1 codes that cover more than one Natural Earth map unit.
#
# Not a cosmetic fix for one region: it reconciles a disagreement between two datasets.
# ISO 3166-1 defines SJM as "Svalbard and Jan Mayen", and Marine Regions agrees - both
# maritime zones carry ISO_TER1 = SJM. Natural Earth does not: it gives Svalbard the SJM
# code and files Jan Mayen under Norway. Taking land from one and waters from the other
# produced a card with a detached tinted zone 950 km away containing an island drawn as
# foreign. Values are Natural Earth unit codes (SU_A3), so this stays keyed on codes.
# The rows: assets/notes/level0_units.tsv, rows `iso-multi-unit`.
ISO_MULTI_UNIT = _JUDGEMENTS['ISO_MULTI_UNIT']

# Natural Earth's TYPE as a lowercase noun for the note's `category`. A dependency is not
# a country, and a card that calls it one is teaching something false.
# The rows: assets/notes/dataset_types.tsv, rows `ne`.
NE_TYPE_CATEGORY = _JUDGEMENTS['NE_TYPE_CATEGORY']

# First-level subdivisions, the public-domain alternative to GADM: one 15 MB file for the
# whole world, every row carrying an ISO 3166-2 code. Neither source is uniformly "the
# first level" - Natural Earth gives Finland its 19 modern regions where GADM still ships
# the laanit abolished in 2010, but gives France its 101 departements where GADM has the
# 13 regions - so the choice is per country and lives in a file, not in code.
NE_ADMIN1_URL = "https://naciscdn.org/naturalearth/10m/cultural/ne_10m_admin_1_states_provinces.zip"
NE_ADMIN1_MIRROR = (
    "https://naturalearth.s3.amazonaws.com/10m_cultural/ne_10m_admin_1_states_provinces.zip"
)

# geoBoundaries, the third subdivision source: open data (per-country licences, all
# redistributable), keyed on ISO 3166-2 like Natural Earth, and current where the other
# two are not - Kenya's 47 counties against Natural Earth's 8 pre-2010 provinces.
# Fetched through the catalogue API because the file URLs carry a release hash.
GEOBOUNDARIES_API = "https://www.geoboundaries.org/api/current/gbOpen/{iso3}/ADM1/"
GEOBOUNDARIES_DIR = "geoboundaries"
GEOBOUNDARIES_FILE = "geoBoundaries-{iso3}-ADM1.geojson"
GEOBOUNDARIES_LEVEL_FILE = "geoBoundaries-{iso3}-ADM{level}.geojson"
# The subdivision sources read from geoBoundaries, and which of its files each takes as a country's first level:
# `gb` its ADM1, `gb2` its ADM2 - where ISO 3166-2's only tier is geoBoundaries' second (Palestine's 16
# governorates under its West Bank and Gaza, ruled 2026-11-16 by Jens Nordmark (@nordmarj)). Both keyed on
# `shapeISO`, so a `gb2` card is an ISO-keyed first-level card like any `gb` one.
GEOBOUNDARIES_SOURCES: dict[str, int] = {"gb": 1, "gb2": 2}
GEOBOUNDARIES_ATTRIBUTION = (
    "geoBoundaries (gbOpen), https://www.geoboundaries.org/ - Runfola et al. (2020), "
    "PLoS ONE 15(4): e0231866"
)
GEOBOUNDARIES_ISO_COLUMN = "shapeISO"

# geoBoundaries licenses each country's file on its own terms, so the one credit line above names no
# licence. Its catalogue API publishes each file's source and licence (`boundarySource`,
# `boundaryLicense`): read 2026-11-15 for every country and level a card is drawn from, each the build of
# 12 December 2023 that the files in `data/boundaries/geoboundaries/` were fetched from on 2026-08-31.
# An OpenStreetMap-derived file carries the ODbL mark, so its maps show the OpenStreetMap credit
# (`citations.map_credit`). A file whose terms nobody read has no credit, and is refused (`geoboundaries_attribution`).
_GB_OSM = ("OpenStreetMap, Wambacher", "© OpenStreetMap contributors, ODbL-1.0")
_GB_SENTINEL = ("Sentinel-2 10 m land cover, 2021", "CC BY 4.0")
# The rows: assets/notes/source_terms.tsv, rows `gb`.
GEOBOUNDARIES_TERMS: dict[tuple[str, int], tuple[str, str]] = _JUDGEMENTS['GEOBOUNDARIES_TERMS']
# A country whose geoBoundaries ADM1 file writes no `shapeISO` at all, its units given their card codes here by their
# `shapeID`, per country, never derived at run time (Niue's 14 villages, ruled 2026-12-21 by Jens Nordmark
# (@nordmarj)). The file is then read on these rows alone: a unit with no row, a row naming no unit of the file, a code
# given twice, or any `shapeISO` written in the file refuses the country. A `shapeID` names a unit of one build of the
# file, so a new build refuses until the rows are read again. Every code is provisional (`iso3166_2.PROVISIONAL`).
#   ISO3: {shapeID: card code}
# The rows: assets/notes/dataset_codes.tsv, rows `gb assigned`.
GB_ASSIGNED_CODES: dict[str, dict[str, str]] = _JUDGEMENTS['GB_ASSIGNED_CODES']
# The unit type of a card geoBoundaries draws whose code the register gives no category for (the assigned ones):
# geoBoundaries writes no type per unit, as COD-AB's provisional codes take theirs from `CODAB_CATEGORY`.
# The rows: assets/notes/dataset_types.tsv, rows `gb`.
GB_CATEGORY: dict[str, str] = _JUDGEMENTS['GB_CATEGORY']


def _unique(items: list[str]) -> list[str]:
    """``items`` in order, each once."""
    return list(dict.fromkeys(items))


def geoboundaries_attribution(iso3: str, level: int) -> str:
    """The credit of one geoBoundaries file: the project, then that file's own source and licence."""
    terms = GEOBOUNDARIES_TERMS.get((iso3, level))
    if terms is None:
        raise LookupError(
            f"geoBoundaries' ADM{level} file of {iso3} has no terms in GEOBOUNDARIES_TERMS: read its "
            f"`boundarySource` and `boundaryLicense` from {GEOBOUNDARIES_API.replace('ADM1', f'ADM{level}').format(iso3=iso3)}"
        )
    return _geoboundaries_credit(iso3, level, terms)


def _geoboundaries_credit(iso3: str, level: int, terms: tuple[str, str]) -> str:
    source, licence = terms
    return f"{GEOBOUNDARIES_ATTRIBUTION}; {iso3} ADM{level} from {source} ({licence})"


# Overture Maps' divisions, read from the local mirror `src.overture` pulls (never fetched
# here): regions carry ISO 3166-2 codes, and the set is current where every other dataset is
# stale - Indonesia's 38 provinces, Norway's 2024 counties, Vietnam's 34 after the 2025 merger.
OVERTURE_ATTRIBUTION = (
    "Overture Maps Foundation, divisions theme (© OpenStreetMap contributors, ODbL-1.0; "
    "Esri Community Maps, CC0-1.0), https://overturemaps.org/"
)
# Overture takes some countries' divisions whole from a geoBoundaries file, each row's `sources` naming it, and a card
# that draws one credits that file too, with its source and licence as geoBoundaries' own catalogue gives them (the
# United Kingdom's counties, Papua New Guinea's districts). (ISO3, level) -> (source, licence), the level Overture's:
# 1 its regions, 2 its counties. A country and level a card reads is listed exactly where the release's rows name
# geoBoundaries, so a new release is measured again (`tests/test_overture_credits.py`).
# The rows: assets/notes/source_terms.tsv, rows `ovt`.
OVERTURE_GEOBOUNDARIES_TERMS: dict[tuple[str, int], tuple[str, str]] = _JUDGEMENTS['OVERTURE_GEOBOUNDARIES_TERMS']


def overture_credits(iso3: str, level: int) -> list[str]:
    """The credits of Overture's divisions of ``iso3`` at ``level`` (1 its regions, 2 its counties): Overture's own, and
    the geoBoundaries file's they were taken from where they were (`OVERTURE_GEOBOUNDARIES_TERMS`)."""
    terms = OVERTURE_GEOBOUNDARIES_TERMS.get((iso3, level))
    return [OVERTURE_ATTRIBUTION] + ([_geoboundaries_credit(iso3, level, terms)] if terms else [])


# A region Overture carries without an ISO 3166-2 code has no identity here, and a set missing
# one would be silently incomplete - so it is refused, unless it is named in this table as not
# a first-level unit at all. Keyed on the Wikidata item, a fact about the thing itself.
# The rows: assets/notes/unit_items.tsv, rows `ovt not-a-unit`.
OVERTURE_NOT_UNITS = _JUDGEMENTS['OVERTURE_NOT_UNITS']
# A first-level unit Overture carries with no code, keyed provisionally on a code
# the register does not hold yet. Every value is named in `iso3166_2.PROVISIONAL` with its sources.
# The rows: assets/notes/dataset_codes.tsv, rows `ovt assigned`.
OVERTURE_ASSIGNED_CODES = _JUDGEMENTS['OVERTURE_ASSIGNED_CODES']
# A first-level card of a country Overture draws that stays on GADM's unit (Rotuma, FJ-R, when Fiji's four division
# cards moved to Overture's regions; ruled 2026-12-15 by Jens Nordmark (@nordmarj)): `admin1_ovt` draws the card's
# row with the GADM unit's geometry, so its siblings, bases and key are the country's as for every other card.
#   GADM GID_1: the card code
# The rows: assets/notes/dataset_codes.tsv, rows `gadm kept`.
OVERTURE_KEPT_GADM: dict[str, str] = _JUDGEMENTS['OVERTURE_KEPT_GADM']
# Overture's counties drawn as a country's first level (`ovt2`, as `gb2` draws geoBoundaries' ADM2): Serbia's
# administrative districts and the City of Belgrade (ruled 2026-12-15 by Jens Nordmark (@nordmarj)). Overture writes a
# county's *region* code and none of its own, so each county is given its code here by the Wikidata item it names, per
# country, never derived at run time; a county with no row, or a row whose item no county names, refuses the country.
#   ISO3: {Wikidata item: card code}
# The rows: assets/notes/dataset_codes.tsv, rows `ovt2 assigned`.
OVERTURE_COUNTY_CODES: dict[str, dict[str, str]] = _JUDGEMENTS['OVERTURE_COUNTY_CODES']
# A region Overture carries with no code that is no unit of the card's country, named with the country (Central
# Serbia, beside Vojvodina, whose region row draws the Vojvodina card): as `OVERTURE_NOT_UNITS`, but keyed on the
# country too, so that a row moves that country's maps alone (`datastamp.country_component` slices it).
#   ISO3: (Wikidata item, ...)
# The rows: assets/notes/dataset_codes.tsv, rows `ovt not-a-unit`.
OVERTURE_COUNTRY_NOT_UNITS: dict[str, tuple[str, ...]] = _JUDGEMENTS['OVERTURE_COUNTRY_NOT_UNITS']

# OCHA COD-AB (`src/codab.py`) keys its units on P-codes, which nothing else knows, so every unit of
# a country read from it is given its code here - explicitly, per P-code, never derived at run time.
# A code the register holds is used where COD's unit is that unit (the same ground in the ISO-keyed
# datasets, reports/connections.json, 2026-09-15) or its successor (the part of a split unit that keeps
# its name and seat); every other code is provisional (`iso3166_2.PROVISIONAL`). A P-code missing from
# its country's table refuses the country, as an uncoded Overture region does.
# The rows: assets/notes/dataset_codes.tsv, rows `cod assigned`.
CODAB_CODES: dict[str, dict[str, str]] = _JUDGEMENTS['CODAB_CODES']
# The unit type where the register has none for the code (the provisional ones).
# The rows: assets/notes/dataset_types.tsv, rows `cod`.
CODAB_CATEGORY = _JUDGEMENTS['CODAB_CATEGORY']
# Wikidata items for provisional COD codes, which no P300 join can reach - each checked by its label on
# 2026-09-15. Mali's nine carry their ML-11..ML-19 codes on Wikidata too; Nara has a duplicate item
# (Q139966928, linked from English Wikipedia) and the one holding P300 is used. Tapoa's is the former
# province's item, the region being that province alone. The 2025 Gitega province has no item of its
# own - Q720843 is the smaller province before it - so it has none here.
# The rows: assets/notes/unit_items.tsv, rows `cod yes`.
CODAB_ITEMS: dict[str, str] = _JUDGEMENTS['CODAB_ITEMS']
# Regions no code join reaches take the Wikidata item of the Overture region the connections report
# draws the same (`connections.overture_items`, added 2026-09-15). Every item it proposed was looked
# up - English label or P1705 against placeEng/placeOri, P17, P131, P31 - and these are the ones that
# failed, each refused rather than accepted. (Overture's Cayman districts all carry Q5589389, the
# territory's government, and West Grand Bahama's carries Freeport's, BHS.9_1's own record - both
# already refused by the join's rule that one item never keys two regions.)
# The rows: assets/notes/unit_items.tsv, rows `ovt refused`.
OVERTURE_ITEM_REFUSED: dict[str, str] = _JUDGEMENTS['OVERTURE_ITEM_REFUSED']
# Wikidata items for regions no code and no Overture counterpart reaches, each found through geometry
# or through an item geometry had found - never through a name - then checked by label, P17 and P31
# on 2026-09-15. Shares are (ours inside theirs, theirs inside ours), measured by overlaying the
# region's polygon on every Overture division area with land (any subtype below the country) in its
# country and keeping the best; entries need both at least 0.75, agreement.REDRAWN_AT. To redo one:
# the same overlay, then the item's label.
# The rows: assets/notes/unit_items.tsv, rows `wikidata yes`.
WIKIDATA_ITEMS: dict[str, str] = _JUDGEMENTS['WIKIDATA_ITEMS']
# A unit Overture draws only in part at the first level, gathered from the lower-level areas it files
# under the unit: Baku's region is a 165 km2 core plus Karadag, and its other districts (Khazar,
# Sabunchu, Surakhani, Binagadi, Pirallahi) are `locality` areas under the city's division - 807 km2
# of Azerbaijan that no first-level unit covered (measured against GADM's outline, 2026-09-14). Each
# gathered part is clipped to land no other unit already holds. code -> (division id, English name,
# native name, Wikidata item).
# The rows: assets/notes/reorganised_units.tsv, rows `overture-gathered`.
OVERTURE_GATHERED = _JUDGEMENTS['OVERTURE_GATHERED']
# A new unit Overture draws while leaving its parent's old polygon unchanged: Algeria's El Aricha
# (2025) lies wholly inside Tlemcen's (3,012 of 3,012 km2), so the parent is drawn less the child.
# The rows: assets/notes/reorganised_units.tsv, rows `overture-carved-from`.
OVERTURE_CARVED_FROM = _JUDGEMENTS['OVERTURE_CARVED_FROM']
# A unit whose law gives it ground Overture files under a neighbour: lower-level Overture divisions
# moved into it, each removed from every unit that held it. `OVERTURE_GATHERED` cannot do this (it
# clips away land another unit already holds) and `OVERTURE_CARVED_FROM` only carves a whole region
# out of another. A piece is ``(Overture division id, clip)``: the division's land area, or - where
# the law's line runs through a division - only the part inside ``clip``, another dataset's polygon
# named by its own key (``("cod", level, P-code)``, COD-AB's `admin<level>` layer of `codab.EDITION`).
# **Ids and keys only, never names**; a piece id the release does not hold, a clip the edition does
# not hold, a piece that adds no ground and a target the release does not draw each refuse the
# country. code -> pieces.
# The rows: assets/notes/reorganised_units.tsv, rows `overture-piece`.
OVERTURE_PIECES_MOVED: dict[str, tuple[tuple[str, tuple[str, int, str] | None], ...]] = _JUDGEMENTS['OVERTURE_PIECES_MOVED']
# How close, in degrees (about a centimetre), a fragment cut off a giving unit must lie to a unit to
# count as touching it (`move_pieces`): the fragment and the receiver share an edge computed from the
# same geometry, so anything above floating-point noise means they do not touch.
from wif_map.readers import PIECE_TOUCH_DEG  # noqa: E402


def move_pieces(frame: gpd.GeoDataFrame, code: str, pieces: list[BaseGeometry]) -> gpd.GeoDataFrame:
    """``frame`` with ``pieces`` added to the unit ``code`` and removed from every other unit, a fragment the move
    cuts off a giver going with them (`wif_map.readers.move_pieces`): the geometry half of
    :data:`OVERTURE_PIECES_MOVED`, apart from reading the mirror. Halabja's strip, clipped by COD-AB's subdistrict,
    had left 0.08 km2 of Darbandikhan Central between it and the Iranian border."""
    return _readers.move_pieces(frame, code, pieces, label="boundaries.OVERTURE_PIECES_MOVED")


# A unit a law created that Overture does not draw at all, cut out of the Overture regions that held it
# by another dataset's polygons: the Republic of the Congo's three departments of the laws of 8 October
# 2024 (Journal officiel n° 42-2024, web:44e306df8c64cffa), drawn from Overture since 2026-10-20, ruled
# by Jens Nordmark (@nordmarj). Overture 2026-08-19.0 draws the twelve departments before them, each on
# the register's code; COD-AB's 2017 districts (`admin2` of `codab.EDITION`) hold every district the
# laws give the new departments. ``OVERTURE_PIECES_MOVED`` moves Overture's own divisions into a unit
# Overture draws; this table makes a unit it does not. code -> (English name, local name, Wikidata item,
# the givers (Overture region codes), the clip (``("cod", level, (P-code, ...))``)). The unit is the
# givers' ground inside the clip; a giver's thin strip left between the clip's line and Overture's
# (`OVERTURE_UNIT_STRIP_DEG`) goes with the unit. **Codes and P-codes only, never names**; a giver the
# release does not draw, a P-code the edition does not hold, or a unit that adds no ground each refuse
# the country. Every code is provisional (`iso3166_2.PROVISIONAL`).
# The rows: assets/notes/reorganised_units.tsv, rows `overture-cut`.
OVERTURE_UNITS_CUT: dict[str, tuple[str, str, str, tuple[str, ...], tuple[str, int, tuple[str, ...]]]] = _JUDGEMENTS['OVERTURE_UNITS_CUT']
# The opening, in degrees (about 2 km), that finds the strips a cut leaves a giver where the clip's line
# runs just inside Overture's: what the opening removes from the giver, and lies within
# `OVERTURE_UNIT_STRIP_REACH_DEG` of the unit, goes to the unit. Measured on Congo's three cuts on
# 2026-10-20: without it Pool, Plateaux and Cuvette kept ringed slivers along the new lines.
from wif_map.readers import OVERTURE_UNIT_STRIP_DEG  # noqa: E402
from wif_map.readers import OVERTURE_UNIT_STRIP_REACH_DEG  # noqa: E402
OVERTURE_UNITS_CUT_ALGORITHM_VERSION = 1


def cut_units(frame: gpd.GeoDataFrame, units: dict[str, tuple[str, str, str, tuple[str, ...], BaseGeometry]]
              ) -> gpd.GeoDataFrame:
    """``frame`` with each unit of ``units`` (code -> (name_en, name_local, item, givers, clip)) added, cut
    out of its givers by ``clip``, the givers' strips along the cut going with it (`OVERTURE_UNITS_CUT`;
    `wif_map.readers.cut_units`). The table's units are the Republic of the Congo's departments, so each new row
    is typed `department`. A fragment the cuts leave goes to the unit it shares the longest edge with (measured on
    Congo's cuts, 2026-10-20: nine fragments of 0.3 km2 or less, Pool's 120 km from the rest of Pool)."""
    return _readers.cut_units(frame, units, local_type="department", label="boundaries.OVERTURE_UNITS_CUT")


# Ground an Overture county holds that is no part of it, cut out of the county as a second level is read from it
# (`BoundaryStore.admin2_ovt`): a city the law makes independent of its province that Overture draws inside the
# province's county. The ground cut is another polygon, named by its own key: an Overture division's land area
# (``("ovt", None, division id)``, a city Overture draws as a locality) or a COD-AB unit (``("cod", level, P-code)``,
# `codab.EDITION`), where Overture draws none. What is cut goes to no unit: it is the tier's gap. A guard point inside
# the cut ground must lie in the county before the cut and outside it after, so a county Overture redraws without
# the city refuses the row. **Ids and keys only, never names**; a county the release does not hold, a clip the
# edition does not hold, or a cut that takes no ground refuses the country. county division id -> ((country, clip,
# guard point), ...).
# The rows: assets/notes/geometry_repairs.tsv, rows `ovt county-cut`.
OVERTURE_COUNTY_CUTS: dict[str, tuple[tuple[str, tuple[str, int | None, str], tuple[float, float]], ...]] = \
    _JUDGEMENTS['OVERTURE_COUNTY_CUTS']


def cut_counties(frame: gpd.GeoDataFrame, iso3: str, clip_of, cuts: dict | None = None) -> gpd.GeoDataFrame:
    """``frame`` (a country's Overture counties, by division id) with every cut :data:`OVERTURE_COUNTY_CUTS` (or
    ``cuts``) gives the country made (`cut_county`), ``clip_of(clip)`` reading each clip's polygon; the frame itself
    where there is none. Raises LookupError for a county the frame does not hold."""
    cuts = OVERTURE_COUNTY_CUTS if cuts is None else cuts
    mine = {county: [c for c in entries if c[0] == iso3] for county, entries in sorted(cuts.items())}
    mine = {county: entries for county, entries in mine.items() if entries}
    if not mine:
        return frame
    lost = sorted(set(mine) - set(frame.index))
    if lost:
        raise LookupError(f"boundaries.OVERTURE_COUNTY_CUTS: Overture's counties of {iso3} hold no {', '.join(lost)}")
    frame = frame.copy()
    for county, entries in mine.items():
        geometry = frame.loc[county, "geometry"]
        for _country, clip, point in entries:
            geometry = cut_county(geometry, clip_of(clip), point,
                                  f"boundaries.OVERTURE_COUNTY_CUTS {county} less {' '.join(map(str, clip))}")
        frame.loc[county, "geometry"] = geometry
    return frame


def cut_county(county: BaseGeometry, clip: BaseGeometry, point: tuple[float, float], label: str) -> BaseGeometry:
    """``county`` less ``clip`` (`OVERTURE_COUNTY_CUTS`): the guard ``point`` must lie in both before the cut and
    outside what is left; raises LookupError otherwise, or where the cut takes no ground. The cut is the plain
    difference: a fragment of the county the clip's line leaves stays the county's, as the clip's dataset draws it."""
    import shapely
    from shapely.geometry import Point

    guard = Point(*point)
    if not county.covers(guard):
        raise LookupError(f"{label}: the county no longer holds the guard point {point}: Overture redrew it")
    if not clip.covers(guard):
        raise LookupError(f"{label}: the ground cut does not hold its guard point {point}")
    left = make_valid(make_valid(county).difference(make_valid(clip)))
    left = union_all([p for p in shapely.get_parts(left) if p.geom_type in ("Polygon", "MultiPolygon")])
    if left.is_empty or left.area >= county.area or left.covers(guard):
        raise LookupError(f"{label}: the cut takes no ground at the guard point {point}")
    return left


# Ground an Overture county holds that the law gives another county, moved to it as a second level is read
# (`BoundaryStore.admin2_ovt`), and with it from the one's region to the other's (`BoundaryStore.admin1_ovt`): the
# Tanggula exclave of Golmud, which the law places in Qinghai's Haixi and Overture draws inside Tibet's Nagqu. The
# ground moved is the giving county's land inside another polygon, named by its own key: an Overture division's land
# area (``("ovt", None, division id)``), a COD-AB unit (``("cod", level, P-code)``) or a GADM unit (``("gadm",
# level, GID)``). A guard point inside the ground must lie in the giver and the clip and not in the receiver before
# the move, and in the receiver after it, so a release that redraws either county refuses the row. A fragment the
# clip's line cuts off the giver goes to the receiver where it touches the receiver and every other county it
# touches lies in the receiver's region (`move_county_ground`), so the counties stay nested in their regions. A
# county whose whole ground is moved (its own land area the clip) is folded into the receiver and leaves the frame:
# Pingtan into Fuzhou and Xiong'an into Baoding, areas Overture draws as counties that the law keeps inside those
# prefecture-level cities. A clip ``("part", None, giving division id)`` (the row's `how` is `part`) is the giver's
# own whole part that holds the guard point, for an exclave the law gives the county round it: no other dataset's
# line is drawn, and where the receiver's own land already covers the part (the two counties overlap there) the
# giver only loses it. **Ids and keys only, never names**; a county the release does not hold, or a move that adds
# no ground, refuses the country.
# giving county division id -> ((country, receiving county division id, clip, guard point), ...).
# The rows: assets/notes/geometry_repairs.tsv, rows `ovt ground-moved`.
OVERTURE_GROUND_MOVED: dict[str, tuple[tuple[str, str, tuple[str, int | None, str], tuple[float, float]], ...]] = \
    _JUDGEMENTS['OVERTURE_GROUND_MOVED']


# Below this area, in square degrees (about a tenth of a square metre), a part of a county a move leaves is the noise of
# cutting two outlines that share an edge, no ground (`tidy_moved`).
MOVED_NOISE_DEG2 = 1e-11


def tidy_moved(frame: gpd.GeoDataFrame, first: dict[str, BaseGeometry], givers, touched) -> gpd.GeoDataFrame:
    """``frame`` (counties by division id, every move made) less what the moves' lines leave behind, ``first`` being
    each county's ground before them: of a county in ``touched``, a part that is only noise (`MOVED_NOISE_DEG2`) is
    dropped, and of one in ``givers``, a fragment - a part that did not exist before, is not its largest, and is cut
    off by the clip's line running just inside Overture's - goes to the county it shares the longest edge with, as a
    unit cut out of its region leaves none (`wif_map.readers.cut_units`)."""
    import shapely

    frame = frame.copy()
    for county in sorted(set(touched) & set(frame.index)):
        parts = sorted(shapely.get_parts(frame.loc[county, "geometry"]), key=lambda p: p.area)
        old = shapely.get_parts(first[county])
        kept = [parts[-1]]
        for part in parts[:-1]:
            if any(abs(part.area - q.area) <= 1e-9 * q.area and part.intersects(q) for q in old):
                kept.append(part)
            elif part.area <= MOVED_NOISE_DEG2:
                continue
            elif county in givers:
                edges = {c: part.boundary.intersection(g.buffer(PIECE_TOUCH_DEG)).length
                         for c, g in zip(frame.index, frame.geometry)
                         if c != county and g.distance(part) <= PIECE_TOUCH_DEG}
                best = max(sorted(edges), key=edges.get) if edges else None
                if best is None:
                    kept.append(part)
                else:
                    frame.loc[best, "geometry"] = _polygonal(make_valid(
                        union_all([frame.loc[best, "geometry"], part])))
            else:
                kept.append(part)
        if len(kept) < len(parts):
            frame.loc[county, "geometry"] = union_all(kept)
    return frame


def move_county_ground(frame: gpd.GeoDataFrame, iso3: str, clip_of, moves: dict | None = None
                       ) -> tuple[gpd.GeoDataFrame, dict[str, tuple[BaseGeometry, BaseGeometry]]]:
    """``(frame with every move :data:`OVERTURE_GROUND_MOVED` (or ``moves``) gives the country made, {region code:
    (ground its counties gained, ground they lost)})``, each region's net change, the union of its counties after
    against before, so a move inside one region changes none; a county left with no ground, or folded into one that
    already holds all of it, is not in the frame returned. ``frame`` is a country's Overture
    counties by division id, with each county's `region`; ``clip_of(clip)`` reads a clip's polygon.

    Each move is `move_pieces`'s: the giver's land inside the clip goes to the receiver and leaves every other
    county, and a fragment cut off a giver that touches the receiver and no other county goes with it. **A fragment
    that also touches other counties goes too where all of them lie in the receiver's region**: a clip's line never
    follows Overture's, and what lies between them along the receiver's region's other counties would otherwise
    stay an enclave of the giver's region (measured 2026-12-23 on Tanggula: 51 fragments of Nagqu, 65 km2 in all,
    each touching Haixi and Yushu). A move by the giver's own part takes that part whole and cuts no other line; the
    counties it does not touch keep their geometry as it was. Raises LookupError for a county the frame does not hold and where the guard
    point does not lie where the row says, before or after."""
    from shapely.geometry import Point

    moves = OVERTURE_GROUND_MOVED if moves is None else moves
    mine = [(giver, receiver, clip, point) for giver, entries in sorted(moves.items())
            for country, receiver, clip, point in entries if country == iso3]
    if not mine:
        return frame, {}
    lost = sorted({c for giver, receiver, _, _ in mine for c in (giver, receiver)} - set(frame.index))
    if lost:
        raise LookupError(f"boundaries.OVERTURE_GROUND_MOVED: Overture's counties of {iso3} hold no {', '.join(lost)}")
    first = {c: g for c, g in zip(frame.index, frame.geometry)}
    regions = {c: frame.loc[c, "region"] for c in frame.index}
    for giver, receiver, clip, point in mine:
        if giver not in frame.index or receiver not in frame.index:
            raise LookupError(f"boundaries.OVERTURE_GROUND_MOVED: {giver} or {receiver} was folded by an earlier row")
        label = f"boundaries.OVERTURE_GROUND_MOVED {giver} to {receiver} by {' '.join(map(str, clip))}"
        guard = Point(*point)
        if clip[0] == "part":
            held = [p for p in shapely.get_parts(frame.loc[giver, "geometry"]) if p.covers(guard)]
            if len(held) != 1 or shapely.get_num_geometries(frame.loc[giver, "geometry"]) < 2:
                raise LookupError(f"{label}: no part of its own of the giver holds the guard point {point}")
            piece, rest = held[0], [p for p in shapely.get_parts(frame.loc[giver, "geometry"]) if not p.covers(guard)]
            frame = frame.copy()
            frame.loc[giver, "geometry"] = union_all(rest)
            for county in frame.index.difference([giver, receiver]):    # only the counties the part overlaps are cut
                if frame.loc[county, "geometry"].intersection(piece).area > 0:
                    frame.loc[county, "geometry"] = make_valid(frame.loc[county, "geometry"].difference(piece))
            if not frame.loc[receiver, "geometry"].covers(piece):
                frame.loc[receiver, "geometry"] = close_seams(
                    make_valid(union_all([frame.loc[receiver, "geometry"], piece])))
            if not frame.loc[receiver, "geometry"].covers(guard):
                raise LookupError(f"{label}: the receiver does not hold the guard point {point} after the move")
            continue
        piece = make_valid(frame.loc[giver, "geometry"].intersection(make_valid(clip_of(clip))))
        if not frame.loc[giver, "geometry"].covers(guard) or not piece.covers(guard):
            raise LookupError(f"{label}: the giver's ground in the clip no longer holds the guard point {point}")
        if clip == ("ovt", None, giver) and piece.difference(frame.loc[receiver, "geometry"]).area <= 0:
            # A county folded whole into one that already holds all its ground (Overture's Fuzhou holds Pingtan's)
            # only leaves the frame.
            frame = frame.drop(index=giver)
            continue
        if frame.loc[receiver, "geometry"].covers(guard):
            raise LookupError(f"{label}: the receiver already holds the guard point {point}: Overture redrew it")
        before = frame.loc[giver, "geometry"]
        frame = _readers.move_pieces(frame, receiver, [piece], label=label)
        region = frame.loc[receiver, "region"]
        old_parts = list(getattr(before, "geoms", [before]))
        now = frame.loc[giver, "geometry"]
        if now.is_empty or now.area <= 0:
            frame = frame.drop(index=giver)
            if not frame.loc[receiver, "geometry"].covers(guard):
                raise LookupError(f"{label}: the receiver does not hold the guard point {point} after the move")
            continue
        parts = sorted(getattr(now, "geoms", [now]), key=lambda p: p.area)
        kept, taken = [parts[-1]], []
        for part in parts[:-1]:
            existed = any(abs(part.area - q.area) <= 1e-9 * q.area and part.intersects(q) for q in old_parts)
            near = [c for c, g in zip(frame.index, frame.geometry)
                    if c != giver and part.distance(g) <= PIECE_TOUCH_DEG]
            if (not existed and receiver in near
                    and all(frame.loc[c, "region"] == region for c in near)):
                taken.append(part)
            else:
                kept.append(part)
        if taken:
            frame.loc[giver, "geometry"] = union_all(kept)
            frame.loc[receiver, "geometry"] = union_all([frame.loc[receiver, "geometry"], *taken])
        if not frame.loc[receiver, "geometry"].covers(guard):
            raise LookupError(f"{label}: the receiver does not hold the guard point {point} after the move")
    frame = tidy_moved(frame, first, {giver for giver, *_ in mine},
                       {c for giver, receiver, *_ in mine for c in (giver, receiver)})
    changed = sorted({regions[c] for c, g in first.items()
                      if c not in frame.index or not g.equals(frame.loc[c, "geometry"])})
    changes = {}
    for region in changed:
        before = union_all([g for c, g in first.items() if regions[c] == region])
        after = union_all([g for c, g in zip(frame.index, frame.geometry) if regions[c] == region])
        gained, lost = make_valid(after.difference(before)), make_valid(before.difference(after))
        if gained.area > 0 or lost.area > 0:
            changes[region] = (gained, lost)
    return frame, changes


# Overture counties clipped to their region's ground as a second level is read (`BoundaryStore.admin2_ovt`): a
# release's county land may hold ground its region's land leaves out, harbour and estuary water most of it (Xiamen's
# county 317 of its 1,914 km2 outside CN-FJ's land, Haikou's 301 of 2,549 outside CN-HI's), so a city's coast would not
# be its province's, and a county would fail `secondlevel.PARENT_SHARE`. A row names the county by its division id, the
# region it is clipped to by its code (the county's own `region`), and a guard point in the county's ground outside the
# region, which must lie there before the clip, so a release that redraws either refuses the row. The region's ground
# is `admin1_ovt`'s, every repair of the region made, so city and province agree on every card. **Ids and codes only,
# never names**; a county the frame does not hold, one Overture files under another region, or a clip that leaves
# nothing refuses the country. county division id -> (country, region code, guard point). The rows:
# assets/notes/geometry_repairs.tsv, rows `ovt clipped-to-region`.
OVERTURE_CLIPPED_TO_REGION: dict[str, tuple[str, str, tuple[float, float]]] = \
    _JUDGEMENTS['OVERTURE_CLIPPED_TO_REGION']


# Islands Overture draws in no county and no region, added to the county that holds them, and so to its region, from
# GADM's unit (`BoundaryStore.admin2_ovt`, `BoundaryStore.admin1_ovt`): Peru's guano islands, Sangayán, Lobos de
# Tierra and 56 more, which GADM and OpenStreetMap's own coast draw and Overture's divisions leave out. Each point names
# one island: the polygon part of the named GADM unit that covers it, whole as GADM draws it. The receiver is the row's
# county, never a nearest one. The part must touch no county of Overture's: one that does is a stretch of coast the two
# datasets draw apart, no island. A point already in a county (Overture has drawn the island: remove the point), or in
# no part of the unit (the data moved under the row), refuses the country. Read after the ground moved and before any
# county becomes a first-level card (`OVERTURE_COUNTY_UNITS`), so an island is its county's at both levels. **Ids and
# GIDs only, never names.** county division id -> ((country, ("gadm", level, GID), ((lon, lat) one point an island,
# ...)), ...). The rows: assets/notes/geometry_repairs.tsv, rows `ovt islands-from-gadm`.
OVERTURE_ISLANDS_FROM_GADM: dict[str, tuple[tuple[str, tuple[str, int, str], tuple[tuple[float, float], ...]], ...]] = \
    _JUDGEMENTS['OVERTURE_ISLANDS_FROM_GADM']
OVERTURE_ISLANDS_ALGORITHM_VERSION = 1


def add_county_islands(frame: gpd.GeoDataFrame, iso3: str, unit_of, rows: dict | None = None
                       ) -> tuple[gpd.GeoDataFrame, dict[str, BaseGeometry]]:
    """``(frame with every island :data:`OVERTURE_ISLANDS_FROM_GADM` (or ``rows``) gives the country's counties added,
    {region code: the islands its counties gained})``. ``frame`` is a country's Overture counties by division id, with
    each county's `region`; ``unit_of(source)`` reads the GADM unit a row names. Raises LookupError for a county the
    frame does not hold, a point in a county already, a point in no part of the unit, and a part that touches a
    county, every problem at once."""
    import shapely
    from shapely.geometry import Point

    rows = OVERTURE_ISLANDS_FROM_GADM if rows is None else rows
    mine = [(county, source, points) for county, entries in sorted(rows.items())
            for country, source, points in entries if country == iso3]
    if not mine:
        return frame, {}
    frame, problems, gained = frame.copy(), [], {}
    held = shapely.STRtree(list(frame.geometry))
    for county, source, points in mine:
        label = f"{county} from {' '.join(map(str, source))}"
        if county not in frame.index:
            problems.append(f"{label}: Overture draws no such county")
            continue
        parts, islands = list(shapely.get_parts(make_valid(unit_of(source)))), {}
        for lon, lat in points:
            point = Point(lon, lat)
            if len(held.query(point, predicate="intersects")):
                problems.append(f"{label}: {lon:g} {lat:g} already lies in a county (Overture has drawn the island: "
                                "remove the point)")
                continue
            hit = next((i for i, part in enumerate(parts)
                        if part.geom_type == "Polygon" and part.covers(point)), None)
            if hit is None:
                problems.append(f"{label}: no part of the unit covers {lon:g} {lat:g} (the data moved under the row)")
            elif hit in islands:
                problems.append(f"{label}: {lon:g} {lat:g} names an island another point names")
            elif len(held.query(parts[hit], predicate="intersects")):
                problems.append(f"{label}: the part at {lon:g} {lat:g} touches a county: it is no island")
            else:
                islands[hit] = parts[hit]
        if islands:
            region = frame.loc[county, "region"]
            frame.loc[county, "geometry"] = union_all([frame.loc[county, "geometry"], *islands.values()])
            gained[region] = union_all([*([gained[region]] if region in gained else []), *islands.values()])
    if problems:
        raise LookupError("boundaries.OVERTURE_ISLANDS_FROM_GADM: " + "; ".join(problems))
    return frame, gained


# Parts of an Overture county that are no ground of its, each named by a point, dropped from the county and so from its
# region (`BoundaryStore.admin2_ovt`, `BoundaryStore.admin1_ovt`), as `GADM_PARTS_DROPPED` drops a GADM unit's: a piece
# with straight edges laid over a lake, say. A row that names a water of Overture's base theme drops the ground of the
# parts the water covers and keeps what it leaves of them, their islands; one that names none drops the parts whole.
# Each dropped point must lie in a part of the county (else Overture has redrawn it: remove the point), each kept point
# in ground the row keeps, and something must be left. Read after the ground moved and the islands came. **Ids only,
# never names.** county division id -> (country, ((lon, lat) points in dropped parts, ...), ((lon, lat) points in kept
# ground, ...), the water's id or ""). The rows: assets/notes/geometry_repairs.tsv, rows `ovt parts-dropped`.
OVERTURE_PARTS_DROPPED: dict[str, tuple[str, tuple[tuple[float, float], ...], tuple[tuple[float, float], ...], str]] = \
    _JUDGEMENTS['OVERTURE_PARTS_DROPPED']
OVERTURE_PARTS_DROPPED_ALGORITHM_VERSION = 1


def drop_county_parts(frame: gpd.GeoDataFrame, iso3: str, water_of, rows: dict | None = None
                      ) -> tuple[gpd.GeoDataFrame, dict[str, BaseGeometry]]:
    """``(frame less the parts :data:`OVERTURE_PARTS_DROPPED` (or ``rows``) names of the country's counties, {region
    code: the ground its counties lost})``. ``frame`` is a country's Overture counties by division id, with each county's
    `region`; ``water_of(id, bounds)`` reads the water a row names, which meets the parts' bounds. **Raises LookupError**
    for a county the frame does not hold, a dropped point in no part of it, a kept point in no ground the row keeps, a
    water that covers none of the parts, or a county nothing would be left of, every problem at once."""
    import shapely
    from shapely.geometry import Point

    mine = {county: entry for county, entry in sorted((OVERTURE_PARTS_DROPPED if rows is None else rows).items())
            if entry[0] == iso3}
    if not mine:
        return frame, {}
    frame, problems, lost = frame.copy(), [], {}
    for county, (_country, dropped_points, kept_points, water) in mine.items():
        if county not in frame.index:
            problems.append(f"Overture draws no county {county}")
            continue
        parts = [p for p in shapely.get_parts(make_valid(frame.loc[county, "geometry"])) if p.geom_type == "Polygon"]
        dropped = set()
        for lon, lat in dropped_points:
            hit = [i for i, part in enumerate(parts) if part.covers(Point(lon, lat))]
            if not hit:
                problems.append(f"{lon:g} {lat:g} is in no part of {county} (Overture has redrawn it: remove the point)")
            dropped.update(hit)
        kept = [part for i, part in enumerate(parts) if i not in dropped]
        gone = union_all([parts[i] for i in sorted(dropped)])
        if water and dropped:
            covered = shapely.intersection(gone, make_valid(water_of(water, gone.bounds)))
            if covered.area == 0:
                problems.append(f"the water {water} covers none of the parts of {county} the row names")
            islands = gone.difference(covered)
            kept, gone = kept + [p for p in shapely.get_parts(islands) if p.geom_type == "Polygon"], covered
        for lon, lat in kept_points:
            if not any(part.covers(Point(lon, lat)) for part in kept):
                problems.append(f"{lon:g} {lat:g} is in no ground of {county} the row keeps")
        if not kept:
            problems.append(f"the row drops every part of {county}")
        elif dropped:
            region = frame.loc[county, "region"]
            frame.loc[county, "geometry"] = union_all(kept)
            lost[region] = union_all([*([lost[region]] if region in lost else []), gone])
    if problems:
        raise LookupError("boundaries.OVERTURE_PARTS_DROPPED: " + "; ".join(problems))
    return frame, lost


# Ground of a region Overture draws in none of its counties, given to the county that holds it as a second level is read
# (`BoundaryStore.admin2_ovt`): the hole north of Huamanga in Ayacucho, which would show as ground of no province. The
# point names it: the part of the region's ground (`admin1_ovt`'s, every repair made) less every county of the country
# that covers the point, whole. The region is the receiving county's own and does not change. The point must lie in the
# region and in no county (else Overture has drawn the ground: remove the row), and the part must share an edge with the
# receiver, so nothing is given to a county it does not touch. **Ids only, never names.** receiving county division id ->
# (country, (lon, lat) a point in the ground). The rows: assets/notes/geometry_repairs.tsv, rows `ovt gap-filled`.
OVERTURE_GAPS_FILLED: dict[str, tuple[str, tuple[float, float]]] = _JUDGEMENTS['OVERTURE_GAPS_FILLED']
OVERTURE_GAPS_FILLED_ALGORITHM_VERSION = 1


def fill_county_gaps(frame: gpd.GeoDataFrame, iso3: str, region_of, rows: dict | None = None) -> gpd.GeoDataFrame:
    """``frame`` (a country's Overture counties by division id, with each county's `region`) with the ground of no
    county :data:`OVERTURE_GAPS_FILLED` (or ``rows``) gives the country's counties added; ``frame`` itself where no row
    names the country. ``region_of(code)`` is a region's ground. **Raises LookupError** for a county the frame does not
    hold, a point outside the county's region or in a county, and ground that shares no edge with its county, every
    problem at once."""
    import shapely
    from shapely.geometry import Point

    mine = {county: entry for county, entry in sorted((OVERTURE_GAPS_FILLED if rows is None else rows).items())
            if entry[0] == iso3}
    if not mine:
        return frame
    first, frame, problems = frame, frame.copy(), []
    held = shapely.STRtree(list(first.geometry))
    for county, (_country, (lon, lat)) in mine.items():
        if county not in first.index:
            problems.append(f"Overture draws no county {county}")
            continue
        point, region = Point(lon, lat), region_of(first.loc[county, "region"])
        if len(held.query(point, predicate="intersects")):
            problems.append(f"{county}: {lon:g} {lat:g} lies in a county (Overture has drawn the ground: remove the row)")
            continue
        near = [first.geometry.iloc[i] for i in held.query(region, predicate="intersects")]
        ground = next((p for p in shapely.get_parts(make_valid(region).difference(union_all(near)))
                       if p.geom_type == "Polygon" and p.covers(point)), None)
        if ground is None:
            problems.append(f"{county}: {lon:g} {lat:g} lies outside the county's region")
        elif not shapely.length(shapely.intersection(ground.boundary, first.loc[county, "geometry"].boundary)) > 0:
            problems.append(f"{county}: the ground at {lon:g} {lat:g} shares no edge with the county")
        else:
            frame.loc[county, "geometry"] = union_all([first.loc[county, "geometry"], ground])
    if problems:
        raise LookupError("boundaries.OVERTURE_GAPS_FILLED: " + "; ".join(problems))
    return frame


# A first-level card Overture draws only as a county inside another first-level unit's region: Lima Province, a county
# of the region PE-LIM, which the law makes no part of the department (the ISO 3166-2 register's PE-LMA). The card is the
# county's ground as `BoundaryStore.admin2_ovt` first reads it, every repair of the counties made, and the region it is
# taken out of keeps the rest, so the two share one line and leave no gap. A code the release draws as a region already,
# a giver it does not draw, a county it files elsewhere, or one that leaves the giver nothing refuses the country.
# code -> (country, English name, native name, type, Wikidata item, the region it is taken out of, the county's
# division id). The rows: assets/notes/reorganised_units.tsv, rows `overture-county`.
OVERTURE_COUNTY_UNITS: dict[str, tuple[str, str, str, str, str, str, str]] = _JUDGEMENTS['OVERTURE_COUNTY_UNITS']
OVERTURE_COUNTY_UNITS_ALGORITHM_VERSION = 1


def take_county_units(frame: gpd.GeoDataFrame, iso3: str, counties: gpd.GeoDataFrame, units: dict | None = None
                      ) -> gpd.GeoDataFrame:
    """``frame`` (a country's Overture regions, by code) with every county :data:`OVERTURE_COUNTY_UNITS` (or ``units``)
    makes a first-level card added as a row of its own and taken out of its region. ``counties`` is the country's
    counties by division id, each with its `region`. A fragment of the region the cut leaves (a part that did not exist
    before it, and is not its largest) that touches the county goes to it where it touches no other region: the two
    outlines need not agree to the last vertex along the coast."""
    import shapely

    units = OVERTURE_COUNTY_UNITS if units is None else units
    for code, (country, name_en, name_local, kind, item, giver, county) in sorted(units.items()):
        if country != iso3:
            continue
        label = f"boundaries.OVERTURE_COUNTY_UNITS {code}"
        if code in frame.index:
            raise LookupError(f"{label}: Overture draws the region already: remove the row")
        if giver not in frame.index:
            raise LookupError(f"{label}: Overture draws no region {giver}")
        if county not in counties.index:
            raise LookupError(f"{label}: Overture's counties of {iso3} hold no {county}")
        if counties.loc[county, "region"] != giver:
            raise LookupError(f"{label}: Overture files {county} under {counties.loc[county, 'region']}, not {giver}")
        ground, before = make_valid(counties.loc[county, "geometry"]), frame.loc[giver, "geometry"]
        rest = _polygonal(make_valid(before.difference(ground)))
        if rest.is_empty or not rest.area < before.area:
            raise LookupError(f"{label}: the county takes no ground of {giver}, or all of it")
        parts = sorted(shapely.get_parts(rest), key=lambda p: p.area)
        old = shapely.get_parts(before)
        kept, taken = [parts[-1]], []
        for part in parts[:-1]:
            existed = any(abs(part.area - q.area) <= 1e-9 * q.area and part.intersects(q) for q in old)
            near = any(part.distance(g) <= PIECE_TOUCH_DEG
                       for c, g in zip(frame.index, frame.geometry) if c != giver)
            (kept if existed or near or part.distance(ground) > PIECE_TOUCH_DEG else taken).append(part)
        frame = frame.copy()
        frame.loc[giver, "geometry"] = union_all(kept)
        row = {column: "" for column in frame.columns if column != "geometry"}
        row.update({"code": code, "name_en": name_en, "name_local": name_local, "local_type": kind, "wikidata": item})
        added = gpd.GeoDataFrame([row], geometry=[union_all([ground, *taken])], crs=frame.crs)
        added.index = pd.Index([code], name=frame.index.name)
        frame = pd.concat([frame, added]).sort_index()
    return frame


def _polygonal(geometry: BaseGeometry) -> BaseGeometry:
    """``geometry``'s polygons only: an intersection's lines and points where two outlines share an edge dropped."""
    import shapely

    parts = [p for p in shapely.get_parts(geometry) if p.geom_type in ("Polygon", "MultiPolygon")]
    return union_all(parts) if parts else shapely.Polygon()


def close_seams(region: BaseGeometry) -> BaseGeometry:
    """``region`` without its seams: a hole whose mean width, twice its area over its outline's length, is under
    `PIECE_TOUCH_DEG` (a centimetre) is no ground but the rounding of two lines laid on each other, and is filled.
    Each ground moved between regions is cut and joined along lines computed apart, which leaves such holes
    kilometres long and under a millimetre wide on both sides' edge (sixteen in Qinghai, along the line of the
    fragments that came with Tanggula, 2 m2 in all); drawn, each is a border line across the region. A hole that is
    ground, however small, is kept."""
    def closed(part):
        rings = [r for r in part.interiors if 2 * shapely.Polygon(r).area / r.length >= PIECE_TOUCH_DEG]
        return part if len(rings) == len(part.interiors) else shapely.Polygon(part.exterior, rings)

    parts = shapely.get_parts(region)
    now = [closed(p) if p.geom_type == "Polygon" else p for p in parts]
    return region if all(a is b for a, b in zip(parts, now)) else union_all(now)


def clip_counties_to_regions(frame: gpd.GeoDataFrame, iso3: str, region_of, clips: dict | None = None
                             ) -> gpd.GeoDataFrame:
    """``frame`` (a country's Overture counties by division id, each with its `region`) with every county
    :data:`OVERTURE_CLIPPED_TO_REGION` (or ``clips``) names for the country clipped to its region's ground,
    ``region_of(code)``. Raises LookupError for a county the frame does not hold, one whose `region` is not the row's,
    a guard point no longer in the county's ground outside the region (Overture redrew one of them: remove the row),
    and a clip that leaves the county no ground."""
    from shapely.geometry import Point

    clips = OVERTURE_CLIPPED_TO_REGION if clips is None else clips
    mine = sorted((county, region, point) for county, (country, region, point) in clips.items() if country == iso3)
    if not mine:
        return frame
    lost = sorted(county for county, _, _ in mine if county not in frame.index)
    if lost:
        raise LookupError(f"boundaries.OVERTURE_CLIPPED_TO_REGION: Overture's counties of {iso3} hold no "
                          f"{', '.join(lost)}")
    frame = frame.copy()
    for county, region, point in mine:
        label = f"boundaries.OVERTURE_CLIPPED_TO_REGION {county} to {region}"
        if frame.loc[county, "region"] != region:
            raise LookupError(f"{label}: Overture files the county under {frame.loc[county, 'region']}")
        ground, guard = make_valid(region_of(region)), Point(*point)
        before = frame.loc[county, "geometry"]
        if not before.covers(guard) or ground.covers(guard):
            raise LookupError(f"{label}: the guard point {point} no longer lies in the county's ground outside the "
                              f"region: Overture redrew one of them; remove the row")
        after = _polygonal(make_valid(before.intersection(ground)))
        if after.is_empty or after.area <= 0:
            raise LookupError(f"{label}: the clip leaves the county no ground")
        frame.loc[county, "geometry"] = after
    return frame


# World Bank Official Boundaries (`src/worldbank.py`, version 3 of 2026-09-10) draw a country's cards
# where `subdivision_sources.toml` names `wb`. Its admin-1 units are keyed on SALB-style codes
# (`ADM1CD_c`, `AGO019`) nothing else knows, so every unit of such a country is given its deck code
# here, per code, as `CODAB_CODES` gives COD-AB's - never derived at run time. A code the register
# holds is used where the unit is the register's (the same ground and name, or the part of a split unit
# that keeps its name and seat); every other is provisional (`iso3166_2.PROVISIONAL`). A unit missing
# from its country's table, or a code the version no longer holds, refuses the country. The World Bank
# stays out of `connections.ISO_DATASETS`: its codes are a counterpart, never a crosswalk key.
# The rows: assets/notes/dataset_codes.tsv, rows `wb assigned`.
WORLDBANK_CODES: dict[str, dict[str, str]] = _JUDGEMENTS['WORLDBANK_CODES']
# The unit type where the register has none for the code (the provisional ones).
# The rows: assets/notes/dataset_types.tsv, rows `wb`.
WORLDBANK_CATEGORY = _JUDGEMENTS['WORLDBANK_CATEGORY']
# Wikidata items for the provisional codes, which no P300 join can reach - each checked by its label,
# P31 `province of Angola` and inception on 2026-10-20 (Q131747679's label is `Moxico Leste`).
# The rows: assets/notes/unit_items.tsv, rows `wb yes`.
WORLDBANK_ITEMS: dict[str, str] = _JUDGEMENTS['WORLDBANK_ITEMS']


# A unit a decree created out of GADM's ground, for a country still drawn from GADM: the unit is the
# union of GADM's lower-level units the decree names (by GID, never by name), removed from the
# first-level unit that held them. A unit may be a second-level GID (`GIN.8.1_1`) or a third-level one
# (`GIN.8.4.6_1`), told apart by the GID's own depth; every one must lie under the same first-level unit.
# The new unit takes a provisional ISO-shaped code (`iso3166_2.PROVISIONAL`), which no GADM file carries;
# the record is read from the carved frame.
# code -> (country, English name, English type, the GADM units by GID).
# The rows: assets/notes/reorganised_units.tsv, rows `gadm-carved`.
GADM_CARVED: dict[str, tuple[str, str, str, tuple[str, ...]]] = _JUDGEMENTS['GADM_CARVED']
# 2 (2026-10-21): a carved unit may take a third-level GADM unit (Kouankan into Beyla Region).
GADM_CARVED_ALGORITHM_VERSION = 2

# A unit of a GADM country made by dividing one GADM unit along another dataset's line: the part of the GADM unit
# inside an Overture division's land becomes the new unit, the rest stays the GADM unit's, and no ground outside the
# GADM unit is read, so its outer outline does not move. Each piece the line cuts off either unit goes to the one it
# lies against (`divide_gadm`), so neither card has crumbs.
# code -> (country, English name, English type, the GADM unit divided, the Overture division's id).
# The rows: assets/notes/reorganised_units.tsv, rows `gadm-divided`.
GADM_DIVIDED: dict[str, tuple[str, str, str, str, str]] = _JUDGEMENTS['GADM_DIVIDED']
GADM_DIVIDED_ALGORITHM_VERSION = 1

# A first-level unit GADM lacks altogether, added to its country's frame from an Overture region: the region's whole
# area, land and sea, cut to Overture's base land (`overture_land_cut`), as the atoll countries
# `subdivision_overture_land.tsv` lists are drawn. It takes no ground from a GADM unit, and one it meets is refused.
# code -> (country, English name, English type, the Overture region's division id).
# The rows: assets/notes/reorganised_units.tsv, rows `gadm-added`.
GADM_ADDED: dict[str, tuple[str, str, str, str]] = _JUDGEMENTS['GADM_ADDED']
GADM_ADDED_ALGORITHM_VERSION = 1

# A first-level card that is several whole first-level units of GADM taken as one, for a country whose first level GADM
# does not hold: GADM's units are the tier below it. `adm1` keeps GADM's own units; the card frame has the union in
# their place (`join_gadm`, `adm1_cards`), and a second level may be drawn from the units themselves
# (`secondlevel.READERS`, GADM level 1), so the two levels share every line.
# code -> (country, English name, English type, (GADM GID_1, ...)).
# The rows: assets/notes/reorganised_units.tsv, rows `gadm-joined`.
GADM_JOINED: dict[str, tuple[str, str, str, tuple[str, ...]]] = _JUDGEMENTS['GADM_JOINED']
GADM_JOINED_ALGORITHM_VERSION = 1

# Ground a law moved between two of a GADM country's units, which GADM still files under the giver: the
# part of the giver inside another dataset's polygon of the receiver goes to the receiver, a thin strip
# the clip leaves between the two lines going with it (`OVERTURE_UNIT_STRIP_DEG`). Codes, GIDs and region
# codes only, never names; a giver or receiver the file lacks, a clip the mirror lacks, or a move that
# adds no ground refuses the country. receiver -> (giver, the clip: ``("ovt", region code)``, Overture's
# region in the pinned release).
# The rows: assets/notes/geometry_repairs.tsv, rows `gadm ground-moved`.
GADM_GROUND_MOVED: dict[str, tuple[str, tuple[str, str]]] = _JUDGEMENTS['GADM_GROUND_MOVED']
# 2 (2026-10-22): the key holds the clip's polygons (`ground_clip_digest`), never the release.
GADM_GROUND_MOVED_ALGORITHM_VERSION = 2

# Points independent of GADM that a `GADM_GROUND_MOVED` entry moves: each must lie in the giver before the move (else
# GADM has been fixed - remove the entry) and in the receiver after it. receiver -> ((lon, lat), ...)
# The rows: assets/notes/geometry_repairs.tsv, rows `gadm ground-moved (its points)`.
GADM_GROUND_MOVED_GUARDS: dict[str, tuple[tuple[float, float], ...]] = _JUDGEMENTS['GADM_GROUND_MOVED_GUARDS']


def move_gadm_ground(adm1: gpd.GeoDataFrame, moves: dict[str, tuple[str, BaseGeometry]]) -> gpd.GeoDataFrame:
    """``adm1`` (indexed by GID_1) with, for each receiver -> (giver, clip), the giver's ground inside the
    clip moved to the receiver (`GADM_GROUND_MOVED`), guarded by `GADM_GROUND_MOVED_GUARDS`
    (`wif_map.readers.move_gadm_ground`)."""
    return _readers.move_gadm_ground(adm1, moves, GADM_GROUND_MOVED_GUARDS, label="boundaries.GADM_GROUND_MOVED")


# Ground a GADM country holds and administers that its file leaves in no unit, added to the unit that administers it:
# the area another dataset's polygon names, within the country card's own outline, less every GADM unit of the
# country. Keyed on the receiver's GID and the polygon's own key, never a name, and guarded by points from a source
# independent of GADM: each must lie in no GADM unit (else GADM has drawn the ground - remove the entry) and in the
# added ground (else the data moved under the entry); `adm1` raises on either.
#
#   Halaib Triangle (ruled 2026-11-12 by Jens Nordmark (@nordmarj): "Halaib to EG-BA"): Egypt holds and administers it
#   (`disputed_areas.tsv` B93, held EGY, claimed SDN), and Natural Earth's Egypt outline holds it, but GADM's EGY.2_1
#   Red Sea stops at the 1902 administrative line and GADM files the triangle under Sudan's Red Sea state, so all 27
#   Egyptian subdivision cards drew 18,170 km2 of Egypt's land white, as sea. The ground is Natural Earth's disputed
#   feature B93 (`ne_10m_admin_0_disputed_areas`) within Egypt's outline. Sudan's cards are untouched: GADM's SD-RS
#   keeps drawing it, as the claim.
#
#   receiver GID -> ((dataset, the polygon's key), ((lon, lat), ...) guard points)
# The rows: assets/notes/geometry_repairs.tsv, rows `gadm ground-added`.
GADM_GROUND_ADDED: dict[str, tuple[tuple[str, str], tuple[tuple[float, float], ...]]] = _JUDGEMENTS['GADM_GROUND_ADDED']
GADM_GROUND_ADDED_ALGORITHM_VERSION = 1
# The country's uncovered land within this reach of the polygon goes with it (`add_gadm_ground`): about 2 km.
from wif_map.readers import GADM_GROUND_ADDED_REACH_DEG  # noqa: E402

# A country card drawn from another dataset (`level0_sources.toml`) whose outline leaves out ground the country holds:
# the part of Natural Earth's outline of it lying in a World Bank Non-Determined Legal Status Area, or in a `held` area
# of `disputed_areas.tsv` it holds, is given back to it - fill follows the ground. Keyed on the country, guarded
# by points independent of both datasets, each outside the source's outline and inside the ground given back
# (`BoundaryStore._with_held_ground` raises otherwise). Measured over every listed country on 2026-11-18:
# only Bhutan has such ground (MYT's and SGS's gaps are coastline
# differences inside whole-card areas, which this leaves alone).
#
#   Bhutan  The World Bank's outline leaves Doklam (its NDLSA, 596 km2) to nobody and the northern valleys (B75, held by
#           Bhutan, claimed by China) to China, so Bhutan's cards drew Doklam white and the valleys grey; Natural Earth
#           draws both in Bhutan, and the table has Bhutan holding B75 and B76.
#
#   alpha-3: ((lon, lat), ...)
# The rows: assets/notes/held_ground.tsv, rows `level0-held`.
LEVEL0_HELD_GROUND: dict[str, tuple[tuple[float, float], ...]] = _JUDGEMENTS['LEVEL0_HELD_GROUND']
LEVEL0_HELD_GROUND_ALGORITHM_VERSION = 1


def add_gadm_ground(adm1: gpd.GeoDataFrame, additions: dict[str, BaseGeometry], outline: BaseGeometry,
                    iso3: str) -> gpd.GeoDataFrame:
    """``adm1`` (indexed by GID_1) with, for each receiver -> source polygon, the part of the polygon inside the
    country's ``outline`` and in no GADM unit added to the receiver (`GADM_GROUND_ADDED`, its guard points;
    `wif_map.readers.add_gadm_ground`). Halaib's slivers along the old administrative line (27.9 and 6.9 km2) go with
    it, else drawn as stray lines inside EG-BA. **Raises LookupError** where a guard point already lies in a GADM unit
    (fixed: remove the entry) or outside the added ground."""
    return _readers.add_gadm_ground(adm1, additions, outline, iso3,
                                    {receiver: entry[1] for receiver, entry in GADM_GROUND_ADDED.items()},
                                    label="boundaries.GADM_GROUND_ADDED")


def _new_gadm_rows(adm1: gpd.GeoDataFrame, units: dict[str, tuple[str, str, BaseGeometry]]) -> gpd.GeoDataFrame:
    """``adm1`` with a row for each of ``units`` (code -> (English name, English type, ground)), its country columns
    its neighbours' and every other column empty."""
    first = adm1.iloc[0]
    rows = []
    for code, (name, engtype, _ground) in units.items():
        row = {column: "" for column in adm1.columns if column != "geometry"}
        row.update({column: first[column] for column in ("GID_0", "COUNTRY") if column in row})
        row.update({"GID_1": code, "NAME_1": name, "ENGTYPE_1": engtype})
        rows.append(row)
    added = gpd.GeoDataFrame(rows, geometry=[ground for *_, ground in units.values()], crs=adm1.crs,
                             index=pd.Index(list(units), name=adm1.index.name))
    return pd.concat([adm1, added])


def divide_gadm(adm1: gpd.GeoDataFrame, units: dict[str, tuple[str, str, str, BaseGeometry]]) -> gpd.GeoDataFrame:
    """``adm1`` (indexed by GID_1) with each unit of ``units`` (code -> (English name, English type, the GADM unit
    divided, the clip)) cut out of that GADM unit by the clip (`GADM_DIVIDED`). The two together are the old unit.

    **No crumbs**: every piece of either but its largest goes to the other where the two share an edge - the GADM
    unit's pieces first, so an exclave the clip covers in part goes whole to the new unit; a whole part of the old unit
    that the line does not touch goes with the unit nearer to it. **Raises LookupError** where the code is drawn
    already, the GADM unit is missing, or the clip leaves either without ground."""
    adm1 = adm1.copy()
    rows = {}
    for code, (name, engtype, gid, clip) in units.items():
        label = f"boundaries.GADM_DIVIDED {code}"
        if code in adm1.index:
            raise LookupError(f"{label}: GADM already draws {code} - remove the entry")
        if gid not in adm1.index:
            raise LookupError(f"{label}: GADM has no unit {gid}")
        old = make_valid(adm1.loc[gid, "geometry"])
        ground = {code: _polygonal(old.intersection(clip)), gid: _polygonal(old.difference(clip))}
        for unit, side in (("the new unit", code), (gid, gid)):
            if ground[side] is None or ground[side].is_empty:
                raise LookupError(f"{label}: the clip leaves {unit} no ground")
        for side, other in ((gid, code), (code, gid)):
            *pieces, main = sorted(_parts_of(ground[side]), key=lambda p: p.area)
            reach = ground[other].buffer(PIECE_TOUCH_DEG)
            theirs = [p for p in pieces if p.boundary.intersection(reach).length > PIECE_TOUCH_DEG * 10
                      or p.distance(ground[other]) < p.distance(main)]
            if theirs:
                ground[other] = _polygonal(make_valid(union_all([ground[other], *theirs])))
                ground[side] = _polygonal(union_all([main, *(p for p in pieces if p not in theirs)]))
        adm1.loc[gid, "geometry"] = ground[gid]
        rows[code] = (name, engtype, ground[code])
    return _new_gadm_rows(adm1, rows)


def add_gadm_units(adm1: gpd.GeoDataFrame, units: dict[str, tuple[str, str, BaseGeometry]]) -> gpd.GeoDataFrame:
    """``adm1`` with each unit GADM lacks (`GADM_ADDED`: code -> (English name, English type, ground)) added. **Raises
    LookupError** where GADM draws the code or a unit on the ground: it has the unit now - remove the entry."""
    for code, (_name, _engtype, ground) in units.items():
        met = [str(g) for g, geometry in zip(adm1.index, adm1.geometry) if geometry.intersects(ground)]
        if code in adm1.index or met:
            raise LookupError(f"boundaries.GADM_ADDED {code}: GADM already draws {code if code in adm1.index else met}")
    return _new_gadm_rows(adm1, units)


def join_gadm(adm1: gpd.GeoDataFrame, units: dict[str, tuple[str, str, tuple[str, ...]]]) -> gpd.GeoDataFrame:
    """``adm1`` (indexed by GID_1) with the units each of ``units`` lists (`GADM_JOINED`: code -> (English name, English
    type, the GADM units)) replaced by one row, their ground taken as one, so no border between them is left; every
    other row as it was, and the joined rows last, in the table's order. **Raises LookupError** where GADM draws the
    code or lacks a unit, or where a unit is listed twice."""
    members = [gid for _name, _engtype, gids in units.values() for gid in gids]
    problems = [f"GADM already draws {code}" for code in units if code in adm1.index]
    problems += [f"GADM has no unit {gid}" for gid in sorted(set(members)) if gid not in adm1.index]
    problems += [f"{gid} is listed twice" for gid in sorted({g for g in members if members.count(g) > 1})]
    if problems:
        raise LookupError("boundaries.GADM_JOINED: " + "; ".join(problems))
    ground = {code: (name, engtype, make_valid(union_all([make_valid(adm1.loc[gid, "geometry"]) for gid in gids])))
              for code, (name, engtype, gids) in units.items()}
    return _new_gadm_rows(adm1, ground).drop(index=members)


def carved_levels(iso3: str) -> set[int]:
    """The GADM levels `GADM_CARVED` names for ``iso3``'s carved units."""
    return _readers.carved_levels(iso3, GADM_CARVED)


def carve_gadm(adm1: gpd.GeoDataFrame, adm2: gpd.GeoDataFrame, iso3: str,
               adm3: gpd.GeoDataFrame | None = None) -> gpd.GeoDataFrame:
    """``adm1`` (indexed by GID_1) with every `GADM_CARVED` unit of ``iso3`` added and removed from its parent
    (`wif_map.readers.carve_gadm`); its native name is left empty (`regions.tsv` adjudicates it)."""
    return _readers.carve_gadm(adm1, adm2, iso3, adm3, carved=GADM_CARVED, label="boundaries.GADM_CARVED")

# Inland water. Natural Earth's own country polygons are inconsistent about it: the
# Caspian, Lake Superior and Lake Geneva are holes, while the Aral Sea, Lake Victoria,
# Lake Baikal, Lake Chad, Great Bear Lake and the IJsselmeer are filled in as land. So a
# deck showed two lakes side by side, one a hole and one solid, decided by nothing the
# learner can see. Subtracting this layer from every land layer makes the whole set
# consistent - and holes read as water in both Anki themes, because the background is
# transparent and the ocean is drawn the same way.
NE_LAKES_URL = "https://naciscdn.org/naturalearth/10m/physical/ne_10m_lakes.zip"
NE_LAKES_MIRROR = "https://naturalearth.s3.amazonaws.com/10m_physical/ne_10m_lakes.zip"
# The Caspian is deliberately absent from this layer - Natural Earth treats it as ocean,
# which is why it already renders correctly.

# Overture Maps' `base` water, for the detail panels Natural Earth's lakes get visibly wrong
# (ruled 2026-09-26 by Jens Nordmark (@nordmarj)). Natural Earth's 1:10m lakes are right
# at every canvas this tool draws except the few panels zoomed to a few km: Lake Malawi's one
# hole sits half off Likoma and Chizumulu has none, so both islands were drawn as lake.
# **Only the cards listed in `assets/notes/panel_water.tsv` use it**, and only in the detail
# panel; the list is a person's decision, never a threshold
# evaluated at run time. Read from the local mirror `src.overture` pulls, never remotely.
OVERTURE_WATER_ATTRIBUTION = (
    "Overture Maps Foundation, base theme, water (© OpenStreetMap contributors, ODbL-1.0), "
    "https://overturemaps.org/"
)
# Which of Overture's water features are inland water a panel punches out of the land:
# lakes (with oxbows and lagoons), reservoirs, and the generic `water`/`water` polygons OSM's
# `natural=water` becomes. **Polygons only**: streams and rivers are lines, and rivers are
# deliberately not drawn anywhere in this deck. Ponds, basins, pools, canals and ditches are
# left out - at panel scale they are specks or human works, not the shape of a place. Keyed
# ``subtype -> classes``; part of the data key of every listed card.
from wif_map.readers import OVERTURE_WATER_KINDS  # noqa: E402
# The table of cards whose panel uses it, beside the master file of note text.
PANEL_WATER_FILE = "panel_water.tsv"
PANEL_WATER_COLUMNS = ("code", "reason")

# A deeper detail panel for the near-empty cards (ruled 2026-10-16 by Jens Nordmark (@nordmarj): "build
# it after the render"). **Only the cards `assets/notes/panel_zoom.tsv` lists**, each by a person's decision:
# the panel is framed on the row's `floor_km` instead of `RenderSpec.min_extent_m`
# (Sombrero's 0.3 km2 is a speck in a 40 km panel and a shape in a 5 km one), and where `context` is
# `overture` it is drawn from Overture's `base` land instead of the datasets' outlines (`render`'s panel
# zoom): the datasets' cays are 4-vertex triangles at that scale, and Overture's coast and the datasets'
# disagree by up to 300 m, so **a panel never mixes the two**.
PANEL_ZOOM_FILE = "panel_zoom.tsv"
PANEL_ZOOM_COLUMNS = ("code", "floor_km", "context", "reason", "evidence")
PANEL_ZOOM_CONTEXTS = ("dataset", "overture")
# An optional column (ruled 2026-10-20 by Jens Nordmark (@nordmarj), Kili): `frame_point`, `lat, lon` in decimal
# degrees as `capitalCoord` writes it, names the part of the region the panel frames on - the polygon holding the
# point, else the nearest (`render.part_at`) - instead of the region's dominant landmass (`render.primary_frame`).
# Empty frames as before. MH-KIL's is its seat's coordinate: Kili Island, not Bikini, the larger atoll.
PANEL_ZOOM_FRAME_POINT = "frame_point"


def parse_frame_point(text: str) -> tuple[float, float] | None:
    """A `panel_zoom.tsv` `frame_point` cell, `lat, lon`, as ``(lon, lat)``; None for an empty cell.
    Raises ValueError for anything else, a latitude outside +-90 or a longitude outside +-180 included."""
    text = (text or "").strip()
    if not text:
        return None
    parts = [p.strip() for p in text.split(",")]
    if len(parts) != 2:
        raise ValueError(f"frame_point {text!r} is not 'lat, lon'")
    lat, lon = float(parts[0]), float(parts[1])
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        raise ValueError(f"frame_point {text!r} is outside the globe")
    return lon, lat
# Overture's coast, as the panel draws it: `base` land of subtype `land` in these classes - the land polygons
# OpenStreetMap's coastline becomes, and its islands and islets. By geometry and class, never by name.
from wif_map.readers import OVERTURE_COAST_SUBTYPE  # noqa: E402
from wif_map.readers import OVERTURE_COAST_CLASSES  # noqa: E402
# The water a listed `overture` panel punches: `OVERTURE_WATER_KINDS` and **a river's own polygon** - the
# Tiber's bend beside the Vatican is what makes its 5 km panel readable (ruled 2026-10-16 by Jens Nordmark (@nordmarj)).
# **Rivers stay in these deeper panels only, as built** (ruled 2026-10-17 by Jens Nordmark (@nordmarj)):
# polygons only, undrawn on every other canvas, and as lines everywhere.
from wif_map.readers import PANEL_ZOOM_WATER_KINDS  # noqa: E402

# Lakes Natural Earth's 1:10m layer omits entirely, so the cards drew them as land: Lake Chilwa,
# Lake Lucerne, Lake Dojran, the Ebrie lagoon. Ruled 2026-09-27 by Jens Nordmark (@nordmarj):
# each is added, from Overture's `base` water, to the main
# map **and** the detail panel of the cards `assets/notes/added_lakes.tsv` lists, and drawn by the
# ordinary lake rule - punched out of the land beside Natural Earth's lakes, at the same pixel
# threshold. **A lake is named by a lon/lat point inside it**, never by name: the row's polygon is
# the one Overture water polygon of `OVERTURE_WATER_KINDS` that covers the point, and a point
# covering none, or several, stops the card - the data has moved under the row. The card list is
# measured, not evaluated at run time: every card on whose canvas the ordinary rule draws the lake,
# so no card of ours draws it as land beside one that draws it as water.
ADDED_LAKES_FILE = "added_lakes.tsv"
ADDED_LAKES_COLUMNS = ("lake", "points", "cards", "reason", "evidence")
# Bumped by hand when what `BoundaryStore.with_added_lakes` adds changes. In the data key of the
# listed cards only (`datastamp.added_lakes_component`).
# 2: the polygons are read simplified to ADDED_LAKES_READ_SIMPLIFY_DEG and drawn to each canvas's
# pixel (`render.to_pixel`), once 294 rule rows put Guri's million vertices on a hundred cards.
# 3: the key holds the drawn polygons (Overture id, sha256 of the WKB as read) in place of the release
# string (ruled 2026-10-21 by Jens Nordmark (@nordmarj)); nothing drawn changed.
ADDED_LAKES_ALGORITHM_VERSION = 3
# About 20 m: under a third of the finest pixel any canvas draws a lake at (about 70 m).
ADDED_LAKES_READ_SIMPLIFY_DEG = 0.0002

# **A lake Overture holds twice** - once as a lake and once as a reservoir or plain water, traced to nearly the same
# shore - is one lake (ruled 2026-12-30 by Jens Nordmark (@nordmarj)): two outlines are the same lake where the ground
# both cover is at least this share of the ground either covers (`near_identical`). Of the two, the one with the lower
# Overture id counts: an id is kept from release to release, while a shore, an area or a name may be edited. A pool
# inside a larger lake shares far less with it (Obersee and Lake Zurich, 0.23) and stays another polygon.
TWIN_MIN_SHARE = 0.9

# A subdivision whose dataset draws a lagoon or lake as land, where its country's card tints the
# same water as internal water: GADM's Balkan holds the whole Garabogazkol lagoon, so the
# lagoon was red on Balkan's card and grey on its siblings' while Turkmenistan's card drew it as
# water. Ruled 2026-09-27 by Jens Nordmark (@nordmarj): cut out of the subdivision exactly the
# water its country's card tints, so both cards share one shoreline. **Only the cards listed in
# `assets/notes/subdivision_water.tsv`**, never a rule evaluated at run time: 1,145 level-1 cards
# overlap their country's internal waters, and almost all of it is the finer dataset's islands
# and shores lying in channels Natural Earth's coarse coast leaves as water - a blanket cut would
# delete real islands in Canada's Arctic, Chile's fjords and Norway's skerries.
SUBDIVISION_WATER_FILE = "subdivision_water.tsv"
SUBDIVISION_WATER_COLUMNS = ("code", "country", "water", "points", "reason", "evidence")
# What is cut is a *piece*: a connected part of (the card's polygon intersect its country's internal
# waters). A row names its water body's pieces by a lon/lat point inside each (`points`), and only
# those are cut - never the listed card's other pieces, which are coastline: Balkan has a 94.5 km2
# piece along the Caspian shore that OpenStreetMap's coast draws as land (10% under Overture's water
# against 99.8% for the lagoon), and Chukotka's card beside Pekulney lagoon has pieces of 226 and 178
# km2 that are land. A named piece must also be at least this large, so a row cannot name a sliver
# where two datasets' shores differ: every listed water body measures at least 150 km2, and below
# 100 km2 the survey's pieces were coastline far more often than water. Part of every listed
# country's data key.
SUBDIVISION_WATER_MIN_KM2 = 100.0
# A row may go below that floor only where a person ruled on that water body: its optional `floor`
# column reads `<km2>: <the ruling>`, the ruling naming a date and the person in this file's form
# (`ruled 2026-09-27 by Jens Nordmark (@nordmarj)`), so the exception says who made it. The floor
# stays the default for every other row, and an empty cell is the default. Grevelingen (Zeeland
# 54 km2, South Holland 80 km2) is the first case.
SUBDIVISION_WATER_FLOOR = re.compile(
    r"(?P<km2>\d+(?:\.\d+)?)\s*:\s*(?P<ruling>.*\bruled \d{4}-\d{2}-\d{2} by [^()]+ \(@[\w-]+\).*)")
# **Marine Regions draws some zones up to the inner shore of a lagoon** - Venice, Marano-Grado, Songkhla
# Lake, the Etang de Berre, Aby Lagoon - so the country's card tints that lagoon as its zone and
# `BoundaryStore.internal_water`, which is what lies between the land and the zone, holds none of it.
# A row whose optional `within` cell reads `zone` measures its pieces on the whole water the country's
# card tints, the zone with the internal waters, less the country card's own land, which it draws over
# them (`BoundaryStore.tinted_water`: the zone runs up the Rhone and the Po, where the card draws
# land). The rule is the same: the subdivision loses exactly what its country's card draws as water.
# An empty cell is the internal waters alone, as every row measured before the column was.
SUBDIVISION_WATER_WITHIN = ("", "zone")
# Which water a row's pieces are taken from: its optional `from` column. Empty is the country card's internal waters,
# above. `sea` is what the released cards draw as sea: the card's polygon less its country card's land and, for a
# second-level card, less its first-level card's land too. A sea loch is no internal water, since it opens on the
# country's own zone, so no row could name one: Overture draws Strangford Lough as land in two of Northern Ireland's
# districts, where the United Kingdom's card and Northern Ireland's both have sea (ruled 2026-12-29 by Jens Nordmark
# (@nordmarj): cut from the councils' outlines, with three lochs of Scotland's west coast). Ground that either released
# card draws as land is never cut.
SUBDIVISION_WATER_SEA = "sea"
SUBDIVISION_WATER_FROM = ("", SUBDIVISION_WATER_SEA)
# How far a piece of the sea is widened before it is cut, in degrees: about a metre. The piece ends on the polygon's own
# coast, and rounding would leave a hair of land there, which a map draws as a line across the water.
SUBDIVISION_WATER_SEA_JOIN = 1e-5
# Bumped by hand when `BoundaryStore.drawn_geometry` changes what it cuts. In the data key of the
# listed countries' subdivision cards only (`datastamp.subdivision_water_component`), so neither
# `BOUNDARY_ALGORITHM_VERSION` nor `render.RENDER_ALGORITHM_VERSION` moves for it.
SUBDIVISION_WATER_ALGORITHM_VERSION = 1

# A country whose subdivisions are drawn clipped to its own country card's outline. Ruled
# 2026-10-03 by Jens Nordmark (@nordmarj) for South Sudan, drawn from Overture: Overture draws the
# country's claims - Kafia Kingi, about 13,074 km2 of Western Bahr el Ghazal, which Sudan's Natural
# Earth card holds - so its states overlapped Sudan's ground on their own cards while South Sudan's
# card (Natural Earth) left it out. **Only the countries listed in
# `assets/notes/subdivision_trim.tsv`**, never a rule for every country: a world-wide clip would cut
# every finer dataset's coast and islands back to Natural Earth's coarse outline. What the outline
# holds and no subdivision draws stays the parent gap it always was (`subdivision_gap`), never
# papered over. Only the drawing is clipped - the record, every report and the geometry key keep the
# dataset's polygon, as for `subdivision_water.tsv`.
SUBDIVISION_TRIM_FILE = "subdivision_trim.tsv"
SUBDIVISION_TRIM_COLUMNS = ("country", "reason", "ruled")
# The `ruled` cell names a date and a person, in this file's form: a trim nobody ruled on is a rule.
SUBDIVISION_TRIM_RULED = re.compile(r".*\bruled \d{4}-\d{2}-\d{2} by [^()]+ \(@[\w-]+\).*")
# Bumped by hand when `BoundaryStore.trimmed_geometry` changes what it clips. In the data key of
# the listed countries' subdivision cards only (`datastamp.subdivision_trim_component`).
# 2: a piece the clip cuts off one of a unit's parts is dropped (`_without_cut_off`).
SUBDIVISION_TRIM_ALGORITHM_VERSION = 2

# **A country's subdivisions cut to land, from a list** (ruled 2026-10-08 by Jens Nordmark (@nordmarj),
# "cut the existing UA-43 and UA-40 cards, and the other coastal Ukrainian units, to land.
# geoBoundaries includes territorial sea"). geoBoundaries draws Ukraine's coastal units out to the
# 12-mile limit: Crimea at 41,698 km2 against its 26,081, Sevastopol at 3,099 against 864. **Only the
# countries listed in `assets/notes/subdivision_land.tsv`**, never a rule for every country or dataset,
# as for `subdivision_trim.tsv`: other datasets draw their coasts finely, and cutting them to Natural
# Earth's would cost detail. The land is **Natural Earth's countries layer**, the fill every card draws
# around a subdivision (`context`'s world), so a cut unit's coast is the world's own coast and no grey
# shows beyond it; land borders lie inside that land and are never cut. **Every piece of land is kept**
# - an island, a spit - unlike the trim's `_without_cut_off`: the cut removes sea, not ground. A unit
# the cut leaves unchanged keeps its polygon, the same object. Only the drawing is cut - the record,
# every report and the geometry key keep the dataset's polygon, as for the trim; a claimant card drawn
# over a cut unit (`CLAIMANT_UNITS`) takes the cut ground as its own record.
SUBDIVISION_LAND_FILE = "subdivision_land.tsv"
# Bumped by hand when `BoundaryStore.land_geometry` changes what it cuts. In the data key of the listed
# countries' subdivision cards only (`datastamp.subdivision_land_component`).
SUBDIVISION_LAND_ALGORITHM_VERSION = 1
# A cut removing less than this share of a unit's area (planar, in degrees) leaves the unit as it was:
# an inland unit's border digitised a hair past Natural Earth's coast is not a coast.
SUBDIVISION_LAND_MIN_CUT = 1e-6

# **An atoll country's Overture units drawn as their whole region area cut to Overture's land, from a
# list** (ruled 2026-10-19 by Jens Nordmark (@nordmarj), the Maldives and the Marshall Islands).
# geoBoundaries drew six Maldivian atolls as their sea areas (2,800-7,521 km2, at most 0.4% land) and
# eight as islets leaving out the seat; MH-KIL at Bikini without Kili, three Marshallese units as sea
# polygons. Overture's division *land* rows hold the right islands under the right ISO codes but coarse
# (4-932 vertices, about half the land drawn). Its *maritime* rows split each country's sea between its
# units - no overlap, no island left to nobody - so a unit is the union of its region's rows, land and
# maritime, cut to Overture's `base` land (`read_overture_coast`: subtype `land`, classes
# `OVERTURE_COAST_CLASSES`, by geometry and class, never by name). **Only the countries listed in
# `assets/notes/subdivision_overture_land.tsv`**, whose `subdivision_sources.toml` row is `ovt`; a bare
# store reads Overture's land rows as published. **Polygons only** (`overture_land_cut`): where two
# regions' areas touch on the land the cut also returns points and lines (MV-26 against Malé), which a
# plot draws in matplotlib's default blue. **No fallback**: an absent or half-pulled `base` land mirror
# stops the read (`check_overture_base`), as for the deeper detail panels. Unlike the trim and the land cut, this is
# the unit's record - the country's dataset choice - so the geometry key, every report reading the
# store from the config and the capital checks see what the card draws.
SUBDIVISION_OVERTURE_LAND_FILE = "subdivision_overture_land.tsv"
# Bumped by hand when `overture_land_cut` or what `admin1_ovt` feeds it changes. In the data key of the
# listed countries' subdivision cards only (`datastamp.country_component`'s `ovt` part).
SUBDIVISION_OVERTURE_LAND_ALGORITHM_VERSION = 1


def overture_land_cut(areas: dict[str, list[BaseGeometry]], land: list[BaseGeometry]) -> dict[str, BaseGeometry]:
    """``code -> its region's area (every row, land and maritime) cut to ``land``, polygons only``
    (`wif_map.readers.overture_land_cut`). **Raises** LookupError naming every code the cut leaves no land - a card
    with no ground is a data change to look at, not a card to draw empty."""
    return _readers.overture_land_cut(areas, land, label=SUBDIVISION_OVERTURE_LAND_FILE)


# Capitals as *points*, which is the only way to check one without trusting a name. The
# layer marks 2,259 admin-1 capitals across 162 countries and 215 admin-0 capitals; a
# claimed capital can then be tested by whether it lies inside the region claiming it,
# rather than by matching a string that has forty transliterations.
#
# Public domain, like the rest of Natural Earth. Its own `ADM1NAME` column is not reliable
# - it spells Medenine's governorate "MUdenine" and files L'Ariana under Manouba - which is
# exactly why the point and not the label is what gets used.
NE_POPULATED_URL = "https://naciscdn.org/naturalearth/10m/cultural/ne_10m_populated_places.zip"
NE_POPULATED_MIRROR = (
    "https://naturalearth.s3.amazonaws.com/10m_cultural/ne_10m_populated_places.zip"
)
NE_CAPITAL_CLASSES = {
    0: ("Admin-0 capital", "Admin-0 capital alt", "Admin-0 region capital"),
    1: ("Admin-1 capital", "Admin-1 region capital"),
}

GADM_URL_TEMPLATE = "https://geodata.ucdavis.edu/gadm/gadm4.1/gpkg/gadm41_{iso3}.gpkg"
# GADM is credited by a plain attribution, as its users commonly do (ruled 2026-11-22 by Jens Nordmark
# (@nordmarj)). Austria is the exception: its data are the Government of Austria's under CC BY-SA 2.0, so
# cards drawn from them say so, and carry a share-alike obligation.
GADM_ATTRIBUTION = "GADM 4.1, https://gadm.org/"
# The rows: assets/notes/source_terms.tsv, rows `gadm`.
GADM_LICENCE_EXCEPTIONS = _JUDGEMENTS['GADM_LICENCE_EXCEPTIONS']


def gadm_attribution(iso3: str) -> str:
    """GADM's credit for a card of one country: the general terms, or the country's own where GADM names them."""
    exception = GADM_LICENCE_EXCEPTIONS.get(iso3)
    return f"GADM 4.1, https://gadm.org/: {iso3} data from the {exception}" if exception else GADM_ATTRIBUTION


# Codes GADM files under a different name than this project uses. Our ISO3 comes from
# Natural Earth, which has no ISO 3166-1 code for these and falls back to its own; GADM
# invents its own too, and they disagree. Without the mapping the fetch asks for a file
# that does not exist and the territory is simply unavailable.
GADM_CODE_ALIASES = {
    "KOS": "XKO",  # Kosovo - live, 7 first-level units
    "CYN": "ZNC",  # Northern Cyprus - live, 5 first-level units
    # Akrotiri and Dhekelia. Currently unexercised, because ESB is in `no_subdivisions`:
    # GADM's XAD splits into Akrotiri and Dhekelia, which are our two level-0 cards, so
    # asking it for subdivisions would return the halves a second time. Kept because the
    # mapping is a true fact about GADM's filing, not a guess, and it would be needed
    # again the moment that policy changed.
}
# A country whose first level GADM files inside another country's file, one level down: Hong Kong's 18 districts
# are GADM 4.1's China file at level 2 under the unit CHN.HKG (ruled 2026-12-21 by Jens Nordmark (@nordmarj)), and
# GADM has no file of Hong Kong's own. `adm1` reads that unit's children as the country's first level, each keyed on
# its own GID, which must already carry the country's code (`HKG.1_1`): no code is rewritten.
#   ISO3: the GADM unit (GID_1 of the holder's file) that is the country
# The rows: assets/notes/dataset_codes.tsv, rows `gadm filed-in`.
GADM_FILED_IN: dict[str, str] = _JUDGEMENTS['GADM_FILED_IN']
# Bumped by hand when the way `BoundaryStore._gadm_filed_in` reads a filed-in country changes. In those countries'
# keys only (`datastamp.country_component`).
GADM_FILED_IN_ALGORITHM_VERSION = 1


def gadm_file_code(iso3: str) -> str:
    """The code of the GADM file that holds a country's first level: the holder of the unit `GADM_FILED_IN` names,
    else the country's alias (`GADM_CODE_ALIASES`), else the country's own code."""
    if iso3 in GADM_FILED_IN:
        return GADM_FILED_IN[iso3].split(".")[0]
    return GADM_CODE_ALIASES.get(iso3, iso3)


# Two entries were removed here, both worth naming so they are not reinstated:
#
# "CLP": "XCL" was unreachable when it was removed: Natural Earth files Clipperton in the map-units
# layer under France's ISO code. Since 2026-09-14 `CLP` is a level-0 card (NE_REFILED_UNITS), but
# GADM's XCL carries no first-level layer, so the alias would still never fire.
#
# "SPI": "XSP" was *wrong*, and the comment beside it said "Spratly Islands" - which XSP
# is. But SPI is Natural Earth's code for the Southern Patagonian Ice Field, 17,000 km
# away; the Spratlys are PGA. Asking for SPI's subdivisions fetched the Spratly Islands
# file. It failed harmlessly only because XSP carries no ADM1 layer, so it raised instead
# of rendering Patagonian ice with Spratly reefs inside it. Almost certainly the same
# confusion that put "Wake Island" in Natural Earth's NAME_EN for PGA.

# Exclusive economic zones. Never downloaded: the file is behind a form asking for name,
# organisation and purpose, so the user fetches it once and points the config at it.
# Citation is the one the dataset's own LICENSE file asks for.
EEZ_ATTRIBUTION = (
    "Flanders Marine Institute (2023). Maritime Boundaries Geodatabase: Maritime Boundaries "
    "and Exclusive Economic Zones (200NM), version 12. https://doi.org/10.14284/632 (CC-BY 4.0)"
)
# The zones are the 200-nautical-mile rows. Overlapping claims and joint regimes, left out as a
# position the dataset declines to take, would leave Ukraine,
# Taiwan, the Falklands, South Georgia, Gibraltar, Mayotte and Western Sahara with no sea on their
# cards and holes in others' (the Kurils, the Korea/Japan joint zone). **A contested or joint sea
# is tinted on the card that holds it, as on land** (ruled 2026-11-12 by Jens Nordmark (@nordmarj)):
# `assets/notes/disputed_seas.tsv` names, per row by its MRGID, the holder's card(s) - the holder of
# `disputed_areas.tsv` where it holds the ground, both parties of a joint regime, none where no one
# state holds it - and `BoundaryStore.held_seas` joins them to that card's own waters only. The zone
# layer (`eez`, the maritime borders every card draws) stays the 200NM rows.
EEZ_POLICY_TYPE = "200NM"
DISPUTED_SEAS_FILE = "disputed_seas.tsv"
DISPUTED_SEAS_COLUMNS = ("mrgid", "geoname", "pol_type", "held_by", "case", "land_key", "checked", "source")
DISPUTED_SEAS_CASES = ("held", "joint", "none")
# Bumped by hand when `held_seas` changes what it joins. In the holder countries' entries' keys only
# (`datastamp.held_seas_component`).
DISPUTED_SEAS_ALGORITHM_VERSION = 1
EEZ_TERRITORY_COLUMN = "ISO_TER1"  # the territory, so French Polynesia is not France
# The card a zone belongs to: the dataset's territory code, else one found on geometry. A
# column of its own so that `ISO_TER1` stays what the dataset published.
EEZ_CARD_COLUMN = "deck_code"
# 18 of the 229 own zones carry no territory code at all, so keyed on `ISO_TER1` alone
# they reached no card: Chagos, Clipperton, Bajo Nuevo and Serranilla, whose cards are
# essentially a piece of ocean, drew no water whatever. `ISO_SOV1` is not the fallback - it
# would give Chagos to Mauritius, Clipperton to France and the two banks to Colombia, the very
# attributions the dataset declines to make by leaving the code blank. Instead a zone goes to
# the country card whose land lies almost wholly within the zone's reach, as measured over
# the remote islands on 2026-09-21 (land is a hole in its zone, hence the reach). That rule
# gives the four their own zones and leaves the other 14 - Hawaii, the Azores, the Galapagos -
# unassigned: a sovereign's card whose land lies elsewhere is not the zone's card, and whether
# to tint an outlying zone there is ruled below (`zone_islands`).
from wif_map.readers import EEZ_UNKEYED_REACH_KM  # noqa: E402
from wif_map.readers import EEZ_UNKEYED_MIN_SHARE  # noqa: E402


# How near the land a hole of (land union zone) is taken as the country's internal water (`internal_waters`), on a
# country `zone_hole_countries.tsv` lists (ruled 2026-11-12 by Jens Nordmark (@nordmarj)): the territorial sea's breadth.
ZONE_HOLE_REACH_NM = 12.0
ZONE_HOLE_ALGORITHM_VERSION = 1


# The 14 zones `card_for_zone` leaves on no card: each a sovereign's outlying water - Hawaii,
# Alaska, the Azores, Madeira, the Canaries, the Galapagos, the Andaman and Nicobar Islands, Easter
# Island, Trindade, the Prince Edward Islands, Macquarie, Serrana, Quitasueno and Oecusse. **Ruled
# 2026-10-13 and 2026-10-16 by Jens Nordmark (@nordmarj)**: such a zone is tinted on its sovereign's card
# only where the card's main map or its detail panel shows the zone's island - never for the locator
# alone, which left the Canaries' zone in Spain's empty corner - and never by `ISO_SOV1`. The island is found as `card_for_zone` finds a zone's card, part by
# part: **a part of a country card's land is the zone's island where at least `EEZ_UNKEYED_MIN_SHARE`
# of it lies within `EEZ_UNKEYED_REACH_KM` of the zone**, and the zone is the card's with the most
# island area (`zone_islands`). Serrana and Quitasueno reach no card: Natural Earth draws neither bank.
# Which cards draw one is measured and listed (`src/outlying.py`, `outlying_cards.tsv`).
#
# **Oecusse, a subdivision's zone**, is tinted on its own card as well (ruled the same day): the one
# listed exception to the rule that a subdivision draws its nation's whole waters or none
# (`workers.eez_for`), found by geometry - the zone whose island lies in the card's land.
# The rows: assets/notes/held_ground.tsv, rows `own-zones`.
SUBDIVISION_OWN_ZONES = _JUDGEMENTS['SUBDIVISION_OWN_ZONES']

# **A bank's reef is drawn in its detail panel** (ruled 2026-10-16 by Jens Nordmark (@nordmarj)):
# Bajo Nuevo, Serranilla and Scarborough Shoal are cards whose land - Natural Earth's speck of a cay - has
# no shape at any scale, and their panel was a contour on white. A card whose land is under
# `REEF_CARD_MAX_KM2` is a bank, and its panel draws every polygon of the pinned Overture release's
# `base` land that is a reef (subtype `reef`) within `REEF_REACH_KM` of its land - **by geometry and
# subtype, never by name** (`read_overture_reefs`). Natural Earth's speck for Serranilla lies 15 km west
# of the bank Overture draws, so the reach is wider than the bank. Natural Earth's `ne_10m_reefs` was not
# needed: the local mirror has all three.
REEF_CARD_MAX_KM2 = 1.0
REEF_REACH_KM = 25.0
from wif_map.readers import REEF_SUBTYPE  # noqa: E402
REEF_ALGORITHM_VERSION = 2         # bump when the selection changes; 2 (2026-10-22): keyed on the reefs drawn, not the release


DOWNLOAD_CHUNK = 1 << 20
DOWNLOAD_TIMEOUT = 120

# Natural Earth ISO columns, in the order we trust them. ``_EH`` variants fill in
# several entries the plain columns leave as "-99".
NE_ISO3_COLUMNS = ("ISO_A3_EH", "ISO_A3", "ADM0_A3")
NE_ISO2_COLUMNS = ("ISO_A2_EH", "ISO_A2")
from wif_map.readers import NE_MISSING  # noqa: E402

ISO3166_2_COLUMN = "iso_3166_2"

# Level-0 units with no ISO 3166-1 code, keyed on Natural Earth's own ADM0_A3 instead - all but
# the Antarctic claims, whose codes no dataset gives and which are minted (`ANTARCTIC_CLAIMS`).
# Pinned so a change in Natural Earth is *reported* rather than silently renaming a
# region: these codes are not ISO, so nothing external holds them steady, and a changed
# code is a changed GUID and an orphaned note on the next import.
#
# Kosovo, Northern Cyprus, Somaliland and the two Sovereign Base Areas are the entries
# worth having. The rest are uninhabited rocks (Bajo Nuevo, Serranilla, Scarborough
# Shoal), boundary artifacts (the Southern Patagonian Ice Field, Siachen, the Cyprus
# buffer zone) and leases (Guantanamo Bay, Wake Island) - kept because refusing them
# would need a rule, and "has no ISO code" is not one: Kosovo has no ISO code either.
#
# Minting replacements from ISO's permanently-reserved user ranges (AAA-AAZ, QMA-QZZ,
# XAA-XZZ, ZZA-ZZZ) was considered and rejected: it buys immunity from a collision that
# has never happened, at the cost of a mapping table to maintain, and it would discard
# codes that come straight from the dataset.
# The rows: assets/notes/level0_units.tsv, rows `non-iso`.
NON_ISO_LEVEL0 = _JUDGEMENTS['NON_ISO_LEVEL0']

# The Antarctic claims as level-0 cards: requested 2026-10-03 by Jens Nordmark (@nordmarj) ("add the
# unrecognized claims in the antarctic ... as level 0 units"). The eight Natural Earth types
# `Official` - seven territorial claims and Norway's Peter I Island; New Swabia (`Historic`) and
# Brazil's zone (`Unofficial`) are left out.
#
# **The code scheme: `XQ` and one letter, minted.** The other non-ISO codes above come from a dataset,
# and the rejection of minting recorded above was for codes a dataset already gives. Natural Earth's
# claims layer carries no code for a claim - only its claimant's sovereignty code, which Norway's two
# claims share - and no other dataset here draws the claims at all. So a code has to be minted, and
# it is taken from ISO 3166-1's user-assigned range `XAA-XZZ`, which ISO will never assign to a
# country: a minted code there cannot collide with an ISO alpha-3 now or later. `XQ` is a block
# nothing uses - no code in this repository, GADM (`XAD`, `XCA`, `XCL`, `XKO`, `XNC`, `XPI`, `XSP`)
# or the World Bank (`XKX`) - and `Q` echoes `AQ`, Antarctica's alpha-2. The third letter recalls
# the claim: the claimant where it has one claim (`A` Argentina, `B` Britain, `C` Chile, `F` France,
# `U` aUstralia, `Z` New Zealand), the claim's own name for Norway's two (`M` Queen Maud Land, `P`
# Peter I Island). The letters are pinned here and in the tests: **a note's GUID is derived from its
# code, so none of these may ever change**; a future claim takes a letter not used here.
#
# Each claim is found in the layer by its `sov_a3` and a point inside its sector - never by its name -
# and exactly one `Official` polygon must hold the point, or the lookup raises: the data moved under
# the row. The card draws the claim's **land**: the sector less the sea, i.e. the sector intersected
# with Antarctica's own outline (`ATA`), since every claimant's instrument claims the islands and
# territories south of 60 S, not the water. Antarctica stays one unit in the world layer every card
# draws; the claims are read only for their own cards (`_country_row`).
#
#   code: (the layer's `sov_a3`, the claimant's card, a point inside the claim's sector: lon, lat)
ANTARCTIC_CLAIM_TYPE = "Official"
# The rows: assets/notes/level0_units.tsv, rows `antarctic-claim`.
ANTARCTIC_CLAIMS: dict[str, tuple[str, str, float, float]] = _JUDGEMENTS['ANTARCTIC_CLAIMS']
# The continent card whose land the claims divide, and whose CONTINENT the claim cards take.
ANTARCTICA = "ATA"

# Antarctica's unclaimed land as a level-0 card: requested 2026-10-03 by Jens Nordmark (@nordmarj)
# ("add Marie Byrd Land", the sector between the Ross Dependency and the Chilean claim; New Swabia
# not). **Derived by a rule, never by a name**: Antarctica's land (`ANTARCTICA`, as that card draws
# it) less the union of every `Official` claim polygon. Natural Earth's claims layer draws no
# unclaimed polygon, and the rule needs none: what is left is the land between 90 W and 150 W - the
# mainland sector and the 29 islands off it (Thurston, Siple, Carney ...), 1,482,675 km2 in all as
# measured 2026-10-04 on EPSG:3031 against the 1,610,000 km2 English Wikipedia gives the unclaimed
# territory "including Eights Coast". Natural Earth draws Queen Maud Land to the pole, so nothing is
# left south of Norway's claim. **A piece under `ANTARCTIC_SLIVER_KM2` is a seam, not land**: the
# subtraction leaves two zero-area slivers on 44 38' E, where Queen Maud Land and the Australian
# Antarctic Territory meet, and they are dropped (0.000 km2 each; the smallest real island is 19 km2).
#
# The code takes the scheme of `ANTARCTIC_CLAIMS` - `XQ` and a letter not used there - with `N` for
# **no claimant**, the property the rule draws it by (accepted 2026-10-04 by Jens Nordmark
# (@nordmarj); never to change once a deck carries it). Its card has no sovereign, so `admin` is empty
# and the country tag is its own, as Antarctica's is.
#
#   code: (the card's derived name, a point that must lie in the unclaimed land: lon, lat)
#   The point is a guard, not a selector: every piece the rule leaves is kept. The name is only the
#   derived `placeEng` - no dataset names the land - and `regions.tsv` holds the adjudicated one.
# The rows: assets/notes/level0_units.tsv, rows `antarctic-unclaimed`.
ANTARCTIC_UNCLAIMED: dict[str, tuple[str, float, float]] = _JUDGEMENTS['ANTARCTIC_UNCLAIMED']
# A piece of the unclaimed land under this many square kilometres (EPSG:3031) is a slit the
# subtraction left along a claim-limit seam, never land a card should draw.
from wif_map.readers import ANTARCTIC_SLIVER_KM2  # noqa: E402
# The dataset's word for the unclaimed land's card, as `featurecla` is a claim's (`types.tsv`).
ANTARCTIC_UNCLAIMED_CATEGORY = "unclaimed territory"
# Every card that draws a share of Antarctica's land: the claims and the unclaimed land. Each is read
# only for its own card, framed on Antarctica and kept out of every other card's world and zones.
ANTARCTIC_SECTORS = frozenset(ANTARCTIC_CLAIMS) | frozenset(ANTARCTIC_UNCLAIMED)

# **Antarctica's ice shelves are land** (ruled 2026-10-13 by Jens Nordmark (@nordmarj), variant B of the
# samples): Natural Earth's shelves layer is joined to Antarctica's row of the countries layer when it is
# read (`BoundaryStore.countries`, `src/iceshelf.py`), so Antarctica's own card, every claim card (the
# claim's share of that land: `XQB` gains 605,705 km2 of shelf), the unclaimed land and every card's world
# draw them, and `render` washes them lighter (`render.SHELF_TINT`). The countries layer as published is
# kept beside it (`countries_as_published`) for the world component of the cache key, which every map
# carries; the shelves are keyed only on the cards `ice_shelf_cards.tsv` lists.
NE_ICE_SHELVES = "ne_10m_antarctic_ice_shelves_polys"
NE_ICE_SHELVES_URL = f"https://naciscdn.org/naturalearth/10m/physical/{NE_ICE_SHELVES}.zip"
NE_ICE_SHELVES_MIRROR = f"https://naturalearth.s3.amazonaws.com/10m_physical/{NE_ICE_SHELVES}.zip"

# Level-0 cards drawn from one polygon of Overture's `base` land, for land no boundary dataset draws
# as a unit of its own. Rockall: added 2026-10-04 at the request of Jens Nordmark (@nordmarj) ("yes,
# add Rockall as a card"). Natural Earth draws it only as a part of the United Kingdom (admin-0 `GBR`,
# admin-1 `GB-ELS`), GADM not at all, and Overture as an islet in its `base` theme (and a `locality`
# division with the same outline).
#
# **Picked by the polygon's Overture id, never by a name.** The id was found on 2026-10-04 by reading
# every `base` land row of release 2026-08-19.0 whose bbox lies within 0.05 deg of 57.5958 N 13.6875 W
# (the coordinates English Wikipedia gives): eight rows, of which three share one outline - `rock`/
# `bare_rock`, `land`/`land` and this one, `land`/`islet`, the row Overture names the islet by - with
# Hasselwood Rock's and Helen's Reef's `reef` polygons, two points and the `archipelago` multipolygon
# of Na h-Eileanan Siar around them. The islet is one polygon of 37 vertices, 558 m2 (English
# Wikipedia: 784.3 m2). **The point is a guard, not a selector**: the polygon must cover it, or the
# read raises - the data moved under the row.
#
# The code is minted in ISO 3166-1's user-assigned range, like the Antarctic claims' (`XQ?`): nothing
# draws Rockall under a code of its own. `XR` is a block nothing here uses (no code in this
# repository, Natural Earth, GADM, geoBoundaries, the World Bank or the EEZ dataset), `RK` for
# RocKall. **Accepted 2026-10-04 by Jens Nordmark (@nordmarj); never to change once a deck
# carries it** (a note's GUID is derived from its code).
#
# The card is read **for its own card only**: Natural Earth's United Kingdom, which every other card
# draws, keeps its own Rockall, and the UK's and Eilean Siar's cards are drawn exactly as before. It
# takes no EEZ zone (`_cards_for_zones`): its land is the UK's there already.
#
#   code: (the Overture `base` land id, the sovereign's card, a point the polygon must cover: lon, lat)
# The rows: assets/notes/level0_units.tsv, rows `overture-land`.
OVERTURE_LAND_UNITS: dict[str, tuple[str, str, float, float]] = _JUDGEMENTS['OVERTURE_LAND_UNITS']
# **A card whose sea is a territorial sea, not a zone** (ruled 2026-10-04 by Jens Nordmark
# (@nordmarj)): Rockall "cannot sustain human habitation", so it has a 12-mile territorial sea and no
# exclusive economic zone (UNCLOS art. 121(3)), and the United Kingdom has claimed none from it since
# acceding in 1997 - so it takes no EEZ zone (`_cards_for_zones`) and its card tinted no water at all.
# For an isolated rock the territorial sea *is* the band of that breadth around it, so the card's own
# waters are the land buffered by it, measured on a projection centred on the land - drawn as a zone
# would be, on this card only. A list, never a rule evaluated at run time.
#
#   code: the territorial sea's breadth in nautical miles
# The rows: assets/notes/level0_units.tsv, rows `territorial-sea-nm`.
TERRITORIAL_SEA_NM: dict[str, float] = _JUDGEMENTS['TERRITORIAL_SEA_NM']
from wif_map.readers import NAUTICAL_MILE_M  # noqa: E402
# Bump when the buffer's construction changes; it keys the listed cards' maps only
# (`datastamp.territorial_sea_component`).
TERRITORIAL_SEA_ALGORITHM_VERSION = 1


OVERTURE_LAND_ATTRIBUTION = (
    "Overture Maps Foundation, base theme, land (© OpenStreetMap contributors, ODbL-1.0), "
    "https://overturemaps.org/"
)

# **An Antarctic claim whose land is one Overture `base` polygon**, not Natural Earth's: requested
# 2026-10-11 by Jens Nordmark (@nordmarj) ("fix Peter I"). Natural Earth's Antarctica draws Peter I
# Island as a polygon of 43.45 km2 whose centroid lies 8.6 km north of the island's, overlapping it by
# 16.4 km2; the island is 154-156 km2 (English Wikipedia; Wikidata's 243 km2 is wrong), and the
# outline measurement failed the card on extent. Overture's pinned `base` land draws it as one
# polygon of 159.86 km2, 13.3 x 18.8 km, 1,256 vertices (measured geodesically 2026-10-11).
#
# **Picked by the polygon's Overture id, never by a name**, as Rockall's is (`OVERTURE_LAND_UNITS`).
# Two rows of release 2026-08-19.0 share the outline: this one, `land`/`island` with
# names.primary 'Peter 1s øy', and `99203b2b-1b0f-3266-aff6-389af1680050`, `land`/`land`, unnamed,
# one vertex more and no area of difference. The `island` row is the one Overture names the island
# by - the rule Rockall's `islet` row was picked by. **The point is a guard, not a selector**, and the
# polygon must also overlap the claim's land as Natural Earth draws it (the same island), or the read
# raises: the data moved under the row.
#
# **Only the card's land changes.** The claim stays an `ANTARCTIC_CLAIMS` card - its code (so its
# GUID), claimant, category, framing on Antarctica and absence from every other card's world are
# unchanged - and every other claim, the unclaimed land (`ANTARCTIC_UNCLAIMED`, derived from the
# claims' polygons, never from a claim card's land) and Antarctica's own card are drawn as before.
# Antarctica keeps Natural Earth's island in the world layer, as the United Kingdom keeps Natural
# Earth's Rockall: at a continent's scale it is a pixel. On the claim's own card the world loses both
# Natural Earth's island and the new outline (`_without_own_ground`), so the misplaced island cannot
# show beside the highlight. `natural_earth_geometry` still answers Natural Earth's island.
#
#   code: (the Overture `base` land id, a point the polygon must cover: lon, lat)
# The rows: assets/notes/level0_units.tsv, rows `antarctic-overture-land`.
ANTARCTIC_OVERTURE_LAND: dict[str, tuple[str, float, float]] = _JUDGEMENTS['ANTARCTIC_OVERTURE_LAND']

# **Disputed areas Natural Earth's layer lacks, as Overture parts** (accepted 2026-10-22 by Jens Nordmark
# (@nordmarj), the Qazax exclaves drawn as claimed, not held, where Armenia holds them). Natural Earth's
# `ne_10m_admin_0_disputed_areas` has no feature for the Armenia-Azerbaijan exclaves; release 2026-09-23.1
# draws them de jure, each a detached part of its region's land area. An `O`-key of `disputed_areas.tsv` is
# **the one polygon part of the region named by its ISO 3166-2 code that covers every guard point** - by
# code and geometry, never by a name - and never the region's largest part (`read_overture_parts` refuses).
# The guard points are the villages' GeoNames points (dump of 2026-10-18). Measured 2026-10-22 (km2, the
# World Bank's exclave polygon beside it): O01 25.54 (25.49), O02 10.20 (10.18), O03 8.38 (8.24), O04 37.95
# (38.07). Who holds each: `disputed_areas.tsv`, from the stored pages its rows cite.
#
#   key: (the Overture region's ISO 3166-2 code, ((lon, lat), ...) every point the part must cover)
# The rows: assets/notes/held_ground.tsv, rows `overture-part`.
OVERTURE_DISPUTED_PARTS: dict[str, tuple[str, tuple[tuple[float, float], ...]]] = _JUDGEMENTS['OVERTURE_DISPUTED_PARTS']
# **Ground a country holds that its Overture regions leave out, given back to the unit that holds it** (fill
# follows the ground; accepted 2026-10-22 by Jens Nordmark (@nordmarj)). Release 2026-09-23.1 moved
# Artsvashen out of AZ-GAD (2026-08-19.0 drew it there) into a detached part of Armenia's AM-GR; Azerbaijan has
# held it since 1992 (wiki:en:6251782@1377070396; web:3355000f23357472, 9 July 2026). The part is
# `OVERTURE_DISPUTED_PARTS[key]`, added to the receiving unit of the holder's Overture frame and taken from none
# of its units (none draws it). `admin1_ovt` raises where the receiver already covers the guard point (Overture
# reverted: remove the entry).
#
#   receiving region code: (the OVERTURE_DISPUTED_PARTS keys it receives, ...)
# The rows: assets/notes/held_ground.tsv, rows `overture-held`.
OVERTURE_HELD_GROUND: dict[str, tuple[str, ...]] = _JUDGEMENTS['OVERTURE_HELD_GROUND']
# **So is a country's ground that its release left in no region** (ruled 2026-10-27 by Jens Nordmark (@nordmarj)).
# Release 2026-09-23.1 redrew MR-11 Tiris Zemmour (division_area c634584a-897a-40eb-bd92-962925d94cf8, version 5 to 6)
# without its north-west corner, about 326 km2 at 12.00-11.67 W, 25.75-26.00 N: the land stays in Mauritania's
# country land row (47554412-...) but lies in no region, where 2026-08-19.0 drew it in MR-11 and the World Bank's
# version 3 puts it in MRT (admin 1 MRT012, Tiris Zemmour). The piece is **the one polygon of the country's land
# rows less every one of its regions' land rows that covers the guard point** - by code and geometry, never a name -
# and it must lie inside the box, so a gap that grows or moves raises rather than being drawn. `admin1_ovt` adds it to
# the receiving region and raises where the receiver already covers the point (Overture drew it there again: remove
# the entry), where no piece or more than one covers it, or where the piece leaves the box. Measured 2026-10-27: the
# only piece of Mauritania's land over 2 km2 in no region in either release; the other 12 km2, 38 coastal slivers
# both releases share, lie in the sea by the World Bank's line and are left alone.
#
#   receiving region code: ((lon, lat) a point the piece must cover, (xmin, ymin, xmax, ymax) a box it must lie in)
# The rows: assets/notes/held_ground.tsv, rows `overture-unassigned`.
OVERTURE_UNASSIGNED_GROUND: dict[str, tuple[tuple[float, float], tuple[float, float, float, float]]] = _JUDGEMENTS['OVERTURE_UNASSIGNED_GROUND']
# **Ground nobody holds, cut out of the Overture region that draws it** (fill follows the ground; ruled
# 2026-11-12 by Jens Nordmark (@nordmarj)). Overture's ES-CE Ceuta includes Isla de Perejil, which `disputed_areas.tsv`
# (B62) holds for nobody - deserted under the 2002 status quo, claimed by Spain and Morocco - so Ceuta's card drew and
# ringed it as Ceuta's own land; at 0.14 km2 it is under the overlay floor, so no disputed overlay could show it
# otherwise. Every polygon part of the region within the reach of the guard point and under the area is cut, by
# geometry and never a name; `admin1_ovt` raises where no part covers the point (Overture dropped it: remove the
# entry). Measured 2026-11-12 on 2026-09-23.1: two parts, the island (0.1416 km2) and a rock 399 m west (0.0003 km2);
# Ceuta's own land lies 3.4 km away and more.
#
#   region code: ((lon, lat) a point a cut part must cover, reach in metres, the largest part cut in km2)
# The rows: assets/notes/held_ground.tsv, rows `overture-unheld`.
OVERTURE_UNHELD_GROUND: dict[str, tuple[tuple[float, float], float, float]] = _JUDGEMENTS['OVERTURE_UNHELD_GROUND']
# **Disputed areas that are a whole card of ours, keyed on the card's code** (ruled 2026-10-22 by Jens
# Nordmark (@nordmarj)): Donetsk, Luhansk, Zaporizhzhia and Kherson oblasts are **Russia's claim not yet under its
# control** - Ukraine's ground, claimed by Russia and its claimant units (`CLAIMANT_UNITS`' `RU-DON`, `RU-LUG`,
# `RU-ZAP`, `RU-HRS`), drawn as claimed on Russia's cards and hatched nowhere on Ukraine's; no front line is sought.
# A `K`-key of `disputed_areas.tsv` is **the named card's own drawn ground** (`drawn_geometry` of its record) - the
# ground the claimant units' recipe draws, so the area and the claimant card's own ground are one polygon - joined
# on the code, never a name, and guarded by a point it must cover (the claimant unit's). Natural Earth's pre-2022
# DPR and LPR polygons (C02, C03) are superseded and stay `not-drawn`. Like an `O`-part a `K`-area adds no line
# zone (`disputed.PART_KEYS_DRAW_NO_LINES`; measured 2026-10-22: see `disputed`'s docstring).
#
#   key: (the card code whose ground the area is, (lon, lat) a point the ground must cover)
# The rows: assets/notes/held_ground.tsv, rows `card-area`.
CARD_DISPUTED_AREAS: dict[str, tuple[str, tuple[float, float]]] = _JUDGEMENTS['CARD_DISPUTED_AREAS']
# **A card is framed on the ground it holds** (ruled 2026-10-22 by Jens Nordmark (@nordmarj)): a polygon part of a
# card's own land lying at least this share inside a drawn disputed area another state holds is left out of the
# card's own framing and of its detail panel's decision (`BoundaryStore.held_elsewhere`, `engine.Card.decide`'s
# ``held_elsewhere``); it is still drawn. A part, not a share of a contiguous shape: the exclaves, never a strip of
# a mainland. Bump `HELD_ELSEWHERE_ALGORITHM_VERSION` when what it leaves out changes (`datastamp.held_ground_component`).
HELD_PART_MIN_SHARE = 0.5
# ... and only where those parts are less than this share of the card's land: a card another state holds the most
# of (Famagusta, Awdal, Western Sahara's GADM unit) is drawn by its claimant and keeps its framing.
HELD_CARD_MAX_SHARE = 0.5
HELD_ELSEWHERE_ALGORITHM_VERSION = 1

# **A country card whose own land is Overture's cays, picked by id** (ruled 2026-10-17 by Jens Nordmark
# (@nordmarj)): Serranilla Bank. Natural Earth's `SER` is a speck of 0.04 km2 some 15 km west of the bank
# (at 79.99 W, beside the West Breaker), where the pinned release's `base` land draws the bank's four cays on
# its reef. The card's land is those cays: the `land` rows of class `islet` Overture names - **picked
# by id, never by a name**, as Rockall's and Peter I Island's are - each guarded by a point it must cover.
# Each cay is drawn twice in the release, as `islet` and as an unnamed `land`/`land` row of the same outline;
# the `islet` row is the one picked, the rule Rockall's was. West Breaker is a point, not land, and is left
# out. Measured 2026-10-17: Isla Serranilla (Beacon Cay) 126,995 m2, Cayo del Este 5,368 m2, Rompiente
# Noreste 3,087 m2, Cayo del Medio 2,514 m2.
#
# **Only the card's land changes**, as for Peter I (`ANTARCTIC_OVERTURE_LAND`): the code (so the GUID), the
# category, the sovereign and the zone stay Natural Earth's card's; every other card's world keeps Natural
# Earth's speck, and which card an unkeyed zone belongs to is still decided on Natural Earth's outline
# (`natural_earth_geometry`). On the card's own canvases the world loses both the speck and the cays
# (`_without_own_ground`), so the misplaced speck cannot show beside the highlight; the card's frame, its
# panel and its reef (`reefs_for`, which no longer counts the speck as other land) follow the cays.
#
#   code: ((the Overture `base` land id, a point the polygon must cover: lon, lat), ...)
# The rows: assets/notes/level0_units.tsv, rows `overture-card-land`.
OVERTURE_CARD_LAND: dict[str, tuple[tuple[str, float, float], ...]] = _JUDGEMENTS['OVERTURE_CARD_LAND']

# De facto states as level-0 cards, drawn from Natural Earth's breakaway and disputed areas
# (`NE_DISPUTED_AREAS`). Ruled 2026-10-07 by Jens Nordmark (@nordmarj): "I would like to keep
# transnistria as a separate country cards, and similar with other de facto states ... yes, build
# all three and also sahravi democratic republic. It is ok to have overlapping claims such as
# moroccos too, although this will have to be judged depending on how much those claims exist on
# the ground."
#
# **A claim counts as far as it exists on the ground.** So each card is the ground the state actually
# governs, which is what Natural Earth's breakaway polygon draws: Transnistria (`B36`, "Self admin.;
# Claimed by Moldova"), Abkhazia (`B35`) and South Ossetia (`B37`, both "Self admin.; Claimed by
# Georgia"), and for the Sahrawi Arab Democratic Republic the part of Western Sahara east of the wall
# (`B28`, "Indeterminate", "Self admin.; Claimed by Morocco", `FORMAL_EN` "Sahrawi Arab Democratic
# Republic"), not the whole territory it claims - which the `ESH` card already draws.
#
# **Picked by `BRK_A3` and a point, never by a name**, as the Antarctic claims are picked by `sov_a3`:
# exactly one polygon with the entry's `BRK_A3` must cover the entry's point, or the read raises -
# Natural Earth may reissue its `B` codes, which is why they are a source column and not the code.
# The points are the capitals Tiraspol, Sukhumi and Tskhinvali, and Tifariti for the SADR's ground.
#
# **The codes are minted** in ISO 3166-1's user-assigned range, like `XQ?` and `XRK`: no dataset
# gives one (Natural Earth's `BRK_A3` is its own, the World Bank draws the three as admin-1 units of
# Georgia and Moldova, GADM likewise). Checked 2026-10-07 against ISO 3166-1, every code column of
# the Natural Earth admin-0 layers (default, map units, disputed areas and the eight points of view),
# GADM's and geoBoundaries' files, the EEZ dataset, the World Bank's admin 0 and admin 1, COD-AB and
# every code this repository holds: none uses `XAB`, `XSH`, `XSO` or `XTR`. The letters recall the
# name: `AB` Abkhazia, `SH` SaHrawi, `SO` South Ossetia, `TR` TRansnistria. **Never to change once
# a deck carries them** (a note's GUID is derived from its code; `tests/test_breakaway.py`).
#
# **Overlap is intended.** Each card is read **for its own card only**, like the Antarctic claims and
# Rockall: it is in neither the countries layer nor the map units, so the recognised state's cards -
# Moldova, Georgia, Western Sahara, their subdivisions, Morocco's southern regions - are drawn exactly
# as before, every other card's world keeps Natural Earth's Moldova, Georgia and Western Sahara whole,
# and no card draws a breakaway outline as a foreign country. None takes an EEZ zone
# (`_cards_for_zones`): Abkhazia's coast is Georgia's in the EEZ dataset, and the SADR's ground east
# of the wall has none.
#
#   code: (Natural Earth's `BRK_A3`, read 2026-10-07; the recognised card it is drawn over; a point
#          the polygon must cover: lon, lat)
# The rows: assets/notes/level0_units.tsv, rows `ne-breakaway`.
NE_BREAKAWAY_UNITS: dict[str, tuple[str, str, float, float]] = _JUDGEMENTS['NE_BREAKAWAY_UNITS']

# Natural Earth's physical geography regions (5.1.1, byte-identical since 5.0.0; on disk since before
# 2026-11-19, `data/boundaries/NE_EXTRA_LAYERS.md`): 1,047 named regions - deserts, ranges, peninsulas,
# islands - keyed on Natural Earth's `NE_ID`, with a `WIKIDATAID`. One is a level-0 card,
# `NE_GEOGRAPHY_UNITS`, beside `NON_ISO_LEVEL0`.
NE_GEOGRAPHY_REGIONS = "ne_10m_geography_regions_polys"
NE_GEOGRAPHY_REGIONS_URL = f"https://naciscdn.org/naturalearth/10m/physical/{NE_GEOGRAPHY_REGIONS}.zip"
NE_GEOGRAPHY_REGIONS_MIRROR = f"https://naturalearth.s3.amazonaws.com/10m_physical/{NE_GEOGRAPHY_REGIONS}.zip"

# **Level-0 cards drawn from one polygon of Natural Earth's geography regions** (`NE_GEOGRAPHY_REGIONS`).
# Null Island: ruled 2026-11-19 by Jens Nordmark (@nordmarj), "Null Island is an easter-egg card" - Natural
# Earth's deliberate 1 m2 square at 0 N 0 E (`FEATURECLA` `Dragons-be-here`, `SCALERANK` 100, `WIKIDATAID`
# Q16896007, the item of English Wikipedia's `Null Island`, wiki:en:40678171), which the dataset added to
# catch coordinates lost to 0, 0. No other dataset draws it.
#
# **Picked by `NE_ID` and `WIKIDATAID`, guarded by a point, never by a name**, as the breakaway states are
# picked by `BRK_A3` and a point: exactly one polygon with both ids must cover the point, or the read
# raises - the layer moved under the row.
#
# **The code is minted** in ISO 3166-1's user-assigned range, like `XQ?`, `XRK` and the de facto states':
# `XN` for Null, `I` for Island; checked 2026-11-19 against every code this repository holds (none uses
# `XNI`). **Never to change once a deck carries it** (`tests/test_null_island.py`).
#
# Read **for its own card only**, like Rockall and the breakaway states: it is in neither the countries
# layer nor the map units, so no other card draws it and no card's world changes. It has no sovereign and
# takes no EEZ zone (`_cards_for_zones`): 0, 0 lies on the high seas.
#
#   code: (Natural Earth's `NE_ID`, its `WIKIDATAID`, a point the polygon must cover: lon, lat)
# The rows: assets/notes/level0_units.tsv, rows `ne-geography`.
NE_GEOGRAPHY_UNITS: dict[str, tuple[int, str, float, float]] = _JUDGEMENTS['NE_GEOGRAPHY_UNITS']

# **A country card whose own outline is Natural Earth's disputed polygons, joined** - where the default
# countries layer draws only part of the card. Western Sahara (2026-10-08): the design ruled 2026-10-07
# and 2026-10-08 by Jens Nordmark (@nordmarj) is three cards, `ESH` the whole territory, `XSH` the ground
# east of the wall (`NE_BREAKAWAY_UNITS`) and Morocco's regions; but Natural Earth's countries layer gives the
# part west of the wall to Morocco (`B19`, all of it inside `MAR`'s row), so the `ESH` row is the ground
# east of the wall alone - 90,900 km2, the very polygon `B28` that draws `XSH`. The whole territory is
# `B19` and `B28` joined: one polygon, 269,524 km2 against the published 266,000 (+1.3%; Wikidata Q6250
# P2046). Chosen over the World Bank's Western Sahara (270,260 km2, 2,502 km2 of symmetric difference)
# and over `level0_sources.toml` (where `ESH` is contested, and which `src/level0_derive.py`
# writes): the two polygons are cut from the same Natural Earth base as every row around them, so the
# card's edges are Morocco's, Mauritania's and Algeria's own edges, no seam or gap opens on any card,
# and `ESH` less `XSH` is exactly the ground Morocco's card fills as held (`B19`).
#
# **Picked by `BRK_A3` and a point, as `NE_BREAKAWAY_UNITS` is**: each piece is the one polygon with its
# `BRK_A3` covering its point, or the read raises. **The card's own outline only**: every other card's
# world keeps the countries layer (Morocco with `B19`), and `MAR`'s card draws `B19` as held, as before.
# The outline also frames the territory's own subdivision cards (`country_geometry`), and a row holding
# most of it - Morocco's - is cut from the world on the territory's cards (`cut_own_ground`), as any
# sovereign's fold is.
#
#   code: ((Natural Earth's `BRK_A3`, a point the polygon must cover: lon, lat), ...)
# The rows: assets/notes/level0_units.tsv, rows `ne-disputed-outline`.
NE_DISPUTED_OUTLINES: dict[str, tuple[tuple[str, float, float], ...]] = _JUDGEMENTS['NE_DISPUTED_OUTLINES']


# **The claimant-subdivision cards**: ruled 2026-10-08 by Jens Nordmark (@nordmarj),
# "all as recommended" - **a unit the claimant regards as its own first-level subdivision gets a card
# under it, its `note` explaining the unusual status**. Each is a first-level card of its claimant -
# in Russia's, China's and Venezuela's sets (`adm1_codes`), its `admin` the claimant's name - drawn
# over the recognised card's ground, which stays exactly as it was.
#
# **Codes** (the same ruling): Russia's six take the three-letter codes of GOST 7.67-2024, Russia's own
# standard (wiki:ru:306293@155351948, `Коды субъектов Российской Федерации`), whose two-letter `RU-KR`
# is ISO's Karelia; Taiwan Province takes ISO 3166-2:CN's own `CN-TW`; Guayana Esequiba a minted
# `VE-GE`, two letters outside the register's one-letter Venezuelan scheme, so no later ISO letter can
# collide with it. **Never to change once a deck carries them** (a note's GUID is derived from its
# code; `tests/test_claimant_units.py` holds them and their freedom from collision).
#
# **Geometry, each by a recipe joined on codes** (measured 2026-10-08):
#
# - `subdivision`: the recognised first-level card's ground as its own card draws it
#   (`drawn_geometry`) - Ukraine's geoBoundaries oblast cut to land (`subdivision_land.tsv`), the
#   whole oblast: Russia's 2022 law defines no borders for Zaporozhye and Kherson, claims the 2014
#   borders of Donetsk and Luhansk, and the part of Mykolaiv Oblast merged into Kherson is not
#   added (ruled 2026-10-08: "Kherson Oblast as Ukraine draws it").
# - `disputed`: Natural Earth's disputed polygon by `BRK_A3` - Guayana Esequiba is `B56`, the land
#   west of the Essequibo River, the law's eastern limit (143,339 km2 against the cited 159,500).
# - `country`: a country card's outline less its parts near the `less` points - Taiwan Province is the
#   `TWN` card less Kinmen, which the PRC places in Fujian (Natural Earth's `TWN` holds no Matsu).
#
# Each recipe's result must cover the entry's point, or the read raises.
#
# **Its own ground is drawn in the disputed-area style of who holds it** (`ground`; ruled 2026-10-08): Crimea and
# Sevastopol are held by their claimant - the normal fill with the held hatch; the four oblasts of 2022
# are drawn whole as claimed (the hatch over grey with the red outline), "awaiting a front-line
# source" (none is open and citable: ISW, DeepStateMap, ACLED, OSM, Overture and OCHA checked);
# Taiwan Province and Guayana Esequiba, which their claimants never hold, as claimed. Unlike the
# overlays of `disputed_areas.tsv`, the own ground is never left out for size (`render.OWN_STYLES`).
#
# **Overlap is intended, and the units are kept out of every other card's world**: they are in no
# dataset's frame, so the recognised cards - Ukraine's, Taiwan's, Guyana's - and the claimant's other
# subdivision cards are drawn exactly as before, and no card draws a claimant unit as a sibling.
CLAIM_SUBDIVISION, CLAIM_DISPUTED, CLAIM_COUNTRY = "subdivision", "disputed", "country"
OWN_HELD, OWN_CLAIMED = "held", "claimed"


class ClaimantUnit(NamedTuple):
    """One claimant-subdivision card (`CLAIMANT_UNITS`)."""

    claimant: str            # the alpha-3 of the claimant, whose first level the card is in
    over: str                # the recognised card whose ground it is drawn over
    recipe: str              # CLAIM_SUBDIVISION | CLAIM_DISPUTED | CLAIM_COUNTRY
    source: str              # the recognised subdivision's code | the `BRK_A3` | the country card's code
    lon: float               # a point the result must cover
    lat: float
    ground: str              # OWN_HELD | OWN_CLAIMED: how its own ground is drawn on its own card
    name: str                # the dataset value for `placeEng`; regions.tsv holds the adjudicated one
    category: str            # likewise for `category`, the claimant's own type word
    less: tuple[tuple[float, float], ...] = ()   # CLAIM_COUNTRY: parts near these points are left out


# Parts of a `CLAIM_COUNTRY` source within this of a `less` point are left out: Kinmen's two islands lie
# within 12 km of Jincheng, and Taiwan's nearest other part (Penghu) is 160 km away.
CLAIMANT_LESS_REACH_KM = 20.0
# Bump when a recipe's construction changes; it keys the claimant cards' maps only
# (`datastamp.claimant_component`).
# 2: a claimant card is framed on its claimant's ground and claimant units together (`claimant_ground`).
CLAIMANT_ALGORITHM_VERSION = 2

# The rows: assets/notes/claimant_units.tsv.
CLAIMANT_UNITS: dict[str, ClaimantUnit] = {code: ClaimantUnit(*unit) for code, unit in _JUDGEMENTS['CLAIMANT_UNITS'].items()}

# First-level cards kept beside a country's first level and drawn from another dataset: two tiers on one level
# (ruled 2026-11-16 by Jens Nordmark (@nordmarj)). Palestine's first level is ISO 3166-2's only tier, the 16
# governorates, drawn from geoBoundaries' ADM2 (`gb2`); its West Bank and Gaza, GADM's two first-level units and
# cards since before the entity register, are kept beside them under their codes and GUIDs. Each is listed after
# its country's own first level (`adm1_codes`) and read from the dataset named here (`_adm1_record`); the
# country's frame (`subdivision_frame`) does not hold it, so no other card draws it as a sibling.
# **An other-area card is drawn without the subdivisions inside it, as a country card is** (ruled 2026-11-16 by
# Jens Nordmark (@nordmarj)): its siblings and its gap are its own dataset's (`apart_source`, as a defunct card's), so
# the West Bank and Gaza are each other's only sibling, with no governorate line on the main map, the detail panel or
# the locator; their store entries are their own (`prepared.apart_entries`), their shared base and question map
# another than the governorates' (`sharedmaps.frames`, `question_frames`).
#
#   card code: the dataset that draws it
# The rows: assets/notes/level0_units.tsv, rows `tier`.
TIER_UNITS: dict[str, str] = _JUDGEMENTS['TIER_UNITS']
# An other-area card no dataset draws as one unit, drawn as the union of listed cards (`TIER_UNITS` value `union`):
# the Kurdistan Region, the four governorates the deck draws, and Zanzibar, its five regions (ruled 2026-12-15 by Jens
# Nordmark (@nordmarj)). Its ground is its members' as their cards draw it, so it agrees with them exactly; its
# siblings are its country's other union cards and its gap the rest of the country (`union_frame`), so none of the
# cards inside it is drawn on it.
#   card code: (name, category, (member card code, ...))
# The rows: assets/notes/level0_units.tsv, rows `tier` whose source is `union`, the members in `ref`.
TIER_UNIONS: dict[str, tuple[str, str, tuple[str, ...]]] = _JUDGEMENTS['TIER_UNIONS']
# An other-area card drawn as one Overture division of any subtype, by its id (`TIER_UNITS` value `ovt-division`): an
# area no country's first level holds as a unit. Framed as a union card is (`division_frame`): its siblings its
# country's other such cards and the rest of the country.
#   card code: (name, category, division id)
# The rows: assets/notes/level0_units.tsv, rows `tier` whose source is `ovt-division`, the id in `ref`.
TIER_DIVISIONS: dict[str, tuple[str, str, str]] = _JUDGEMENTS['TIER_DIVISIONS']
# An other-area card that is a claim: the shape of one area of `disputed_areas.tsv` as Natural Earth draws it
# (`TIER_UNITS` value `ne-disputed`), by its `BRK_A3` and a point it must cover, so the card's fill and the dashed line
# drawn round the claim are one outline (ruled 2026-12-29 by Jens Nordmark (@nordmarj): "Fill to the line"). Framed as a
# division's card is (`claim_frame`). The area as other cards draw it, and the lines, are not touched.
#   card code: (name, category, `BRK_A3`, lon, lat)
# The rows: assets/notes/level0_units.tsv, rows `tier` whose source is `ne-disputed`, the `BRK_A3` in `ref`.
TIER_CLAIMS: dict[str, tuple[str, str, str, float, float]] = _JUDGEMENTS['TIER_CLAIMS']
# An other-area card that is several of a dataset's units taken as one, or one of them (`TIER_UNITS` value in
# `JOINED_SOURCES`, which says whose units they are): England's ceremonial counties, each its councils' ground among
# Overture's counties (`ovt-union`, ruled 2026-12-29 by Jens Nordmark (@nordmarj)), and Bavaria's districts, each its
# rural districts and cities in GADM's second level (`gadm-union`, ruled 2026-12-31 by Jens Nordmark (@nordmarj)). A
# row names the dataset whose units fit: for Bavaria's districts the one Germany's states are drawn from, so that a
# district's edge along Bavaria's border is the state's own line. It names them by id, of any level: an Overture county
# or municipality, a GADM unit of the first, second or third level. Such cards cover their part of a country side by
# side, so they are drawn as a tier is: each other's siblings, with the rest of the country as one plain row
# (`joined_frame`), from one store entry (`prepared.tier_entry`).
#   card code: (name, category, (unit id, ...), lon, lat)
# The rows: assets/notes/level0_units.tsv, rows `tier` whose source is one of `JOINED_SOURCES`, the ids in `ref`.
JOINED_SOURCES: dict[str, str] = _JOINED_SOURCES
# The first-level sources that draw a country from the same dataset as a joined card's units: the rest of the country is
# theirs where the units are of no one level that covers it (`joined_frame`).
JOINED_FIRST_LEVEL: dict[str, tuple[str, ...]] = {"ovt": ("ovt", "ovt2"), "gadm": ("gadm",)}
# Moves the key of every joined card, and of no other, when how the rest of its country is drawn changes (1: grey,
# `engine.Card.rest_apart`; 2: the gap beside it and beside other countries grey too, `engine.Card.gap_beside_land`).
JOINED_REST_VERSION = 2
# Two joined cards may share this much ground, in square degrees (0.01 km2 or less), before their rows are refused.
JOINED_OVERLAP_DEG2 = 1e-6
TIER_JOINED: dict[str, tuple[str, str, tuple[str, ...], float, float]] = _JUDGEMENTS['TIER_JOINED']
# The row of a union tier's frame (`BoundaryStore.union_frame`) holding the rest of its country: a sibling, no card.
UNION_REST_SUFFIX = "-rest"
# Moves the key of every card drawn by `union` where the frame's rows change (`datastamp.country_component`).
UNION_FRAME_VERSION = 2

# Level-0 units Natural Earth draws apart that this deck teaches as one. Ruled 2026-09-14: the
# Sovereign Base Areas are one British administration with one seat, Episkopi Cantonment, so two
# cards would share a capital answer and the `capital -> place` card could not be answered. Keyed
# `XAD`, GADM's code for the pair - taken from a dataset, like every other non-ISO level-0 code here.
# The rows: assets/notes/dataset_codes.tsv, rows `ne merged`.
NE_MERGED_LEVEL0 = _JUDGEMENTS['NE_MERGED_LEVEL0']
# The rows: assets/notes/level0_units.tsv, rows `ne-merged-name`.
NE_MERGED_NAMES = _JUDGEMENTS['NE_MERGED_NAMES']

# Map units Natural Earth files under another code, refiled by their own `GU_A3` (ruled 2026-09-14:
# remote islands get a card wherever the data draws them). Two kinds:
#
# - **Islands with no card at all**, folded into a sovereign's polygon: Clipperton (inside France's)
#   and the Paracel Islands (inside China's). Each becomes its own level-0 unit, keyed on Natural
#   Earth's code for it. Paracel is disputed - China holds it, Vietnam and Taiwan claim it - and a
#   card of its own takes no side that folding it into China did not already take.
# - **The US Minor Outlying Islands**, which Natural Earth files with ISO_A3 `USA`: the United States'
#   card was highlighting Midway, Wake and seven more islands that are UMI's own, and UMI's card
#   already draws them.
# The rows: assets/notes/dataset_codes.tsv, rows `ne refiled`.
NE_REFILED_UNITS = _JUDGEMENTS['NE_REFILED_UNITS']

# Natural Earth units drawn TWICE: still unioned into their sovereign's polygon, as the loader
# already did, and also as a level-0 unit of their own. Ruled 2026-09-21 by Jens Nordmark
# (@nordmarj) for Baikonur: a lease is a card like Guantanamo's, but the leased ground is still
# Kazakhstan's, so Kazakhstan's card keeps drawing it - folding it out left a white hole in the
# middle of the country, the reason the union exists. Guantanamo, the other lease, was the other
# way round - Natural Earth cuts it OUT of Cuba's polygon, a 65 km2 notch drawn as neutral land,
# though its status already read `territory of Cuba` - and was made consistent the same day:
# drawn inside Cuba too, ruled 2026-09-21 by Jens Nordmark (@nordmarj). GADM already agreed at
# level 1: its Guantanamo province covers 95% of the base.
#
# So the sovereign is named, not left to an ISO column. Baikonur's row reaches Kazakhstan through
# its `ISO_A3_EH`; Guantanamo's has no ISO code at all, and would stay a unit of its own.
#
# The copy is marked `also_own` (no leading underscore: `itertuples` renames such a column
# and `getattr` then silently finds nothing) and kept out of every card's world context (`context`), where
# it would otherwise draw the lease's outline as a border inside Kazakhstan on every nearby card.
# Keyed on `GU_A3`, like NE_REFILED_UNITS, and on Natural Earth's own code for the unit.
# The rows: assets/notes/level0_units.tsv, rows `ne-also-own`.
NE_ALSO_OWN_UNITS = _JUDGEMENTS['NE_ALSO_OWN_UNITS']

# Natural Earth units whose polygons sit on each other's rows - the code, the name and every
# other attribute are right, the geometry belongs to the other row. A geometric join of the zones
# to the cards puts the Serranilla Bank zone on BJN and Bajo Nuevo's on SER; the swap is
# settled by position rather than by name, from two sources independent of Natural Earth:
#
#   Bajo Nuevo Bank   English Wikipedia {{Coord|15|53|N|78|38|W}} (wiki:en:750900@1373603743);
#                     Marine Regions' zone centred at 78.63 W. Natural Earth's BJN row: 79.99 W.
#   Serranilla Bank   English Wikipedia {{Coord|15|50|N|79|50|W}} (wiki:en:750888@1364199132);
#                     Marine Regions' zone centred at 79.86 W. Natural Earth's SER row: 78.64 W.
#
# So the BJN card, answering "Bajo Nuevo Bank", drew Serranilla, and the SER card drew Bajo
# Nuevo. Keyed on the defective codes, like crosswalk.NE_CODE_CORRECTIONS: it states a fact
# about the dataset, and a later edition that fixes it makes the entry a swap back - which
# `tests/test_eez.py` catches by position.
# The rows: assets/notes/geometry_repairs.tsv, rows `ne swapped`.
NE_SWAPPED_GEOMETRY = _JUDGEMENTS['NE_SWAPPED_GEOMETRY']

# geoBoundaries (gbOpen) rows whose polygons sit on each other's rows - the code and the name are
# right, the geometry belongs to the other row. Malta's file
# puts Xgħajra's polygon (centroid 14.548 E 35.885 N, on the main island) under MT-61 Xagħra and
# Xagħra's (14.267 E 36.054 N, on Gozo) under MT-63 Xgħajra. Settled by position, from a source
# independent of geoBoundaries: English Wikipedia's coordinates,
#
#   Xagħra    {{coord|36|3|1|N|14|16|3|E}}    (wiki:en:3203836@1359994485)
#   Xgħajra   {{coord|35|53|11|N|14|32|50|E}} (wiki:en:3203931@1352210712)
#
# Keyed on the defective codes, like NE_SWAPPED_GEOMETRY, and **guarded by those points** where
# the Natural Earth swap is guarded only by a test: `admin1_gb` swaps two rows' polygons only while
# each row's polygon covers the *other* code's point and not its own; where every row covers its
# own the file has been fixed, and the read raises so the entry is removed rather than swapped
# back; anything else - a point in neither polygon - raises too. Only the geometry moves: the
# name, the code and every other column stay on their row.
#
# **No card is drawn from it since 2026-11-16** (Malta moved to Overture, ruled by Jens Nordmark
# (@nordmarj)), but the entry stays: it repairs the file for every tool that still reads geoBoundaries'
# Malta - the agreement, the crosswalk, the outline report - and its guard still raises once the file is fixed.
#
#   alpha-3: {code: (the code whose row holds this code's polygon, a point this code's own ground
#             covers: lon, lat)}
# The rows: assets/notes/geometry_repairs.tsv, rows `gb swapped`.
GB_SWAPPED_GEOMETRY: dict[str, dict[str, tuple[str, float, float]]] = _JUDGEMENTS['GB_SWAPPED_GEOMETRY']


def swap_gb_geometry(gdf: gpd.GeoDataFrame, iso3: str) -> gpd.GeoDataFrame:
    """``gdf`` (geoBoundaries' first level of ``iso3``, indexed by code) with the polygons
    `GB_SWAPPED_GEOMETRY` names moved back to their own rows; ``gdf`` itself where it names none
    (`wif_map.readers.swap_gb_geometry`, which raises once the file no longer holds the swap)."""
    return _readers.swap_gb_geometry(gdf, iso3, GB_SWAPPED_GEOMETRY.get(iso3), label="boundaries.GB_SWAPPED_GEOMETRY")

# geoBoundaries codes written wrong in the file: a stray mark or the wrong separator on a code the register
# holds. In Palestine's ADM2 (`gb2`, the 16 governorates), `PS-GZA*` and
# `PS-RBH*` carry a trailing asterisk, `PS_JEN` an underscore. **Keyed on the defective value**, never on a region,
# and rewritten before any other reading of the code - the general separator rule of
# `normalise_iso3166_2` would mend `PS_JEN` too, but the table is the record of what the file says. **Raises once
# the dataset is fixed**: a listed value the file no longer holds stops the read, so the entry is removed rather
# than left to rewrite nothing.
#
#   (alpha-3, the file's ADM level): {the value as the file writes it, upper-cased: the register's code}
# The rows: assets/notes/dataset_codes.tsv, rows `gb2 repaired`.
GB_CODE_REPAIRS: dict[tuple[str, int], dict[str, str]] = _JUDGEMENTS['GB_CODE_REPAIRS']


def repair_gb_codes(raw: pd.Series, iso3: str, level: int) -> pd.Series:
    """``raw`` (one geoBoundaries file's `shapeISO`, stripped and upper-cased) with the defective values
    `GB_CODE_REPAIRS` names rewritten; ``raw`` itself where it names none for the file
    (`wif_map.readers.repair_gb_codes`, which raises where a listed value is not in the file)."""
    return _readers.repair_gb_codes(raw, iso3, level, GB_CODE_REPAIRS.get((iso3, level)),
                                    label="boundaries.GB_CODE_REPAIRS")


def assigned_gb_codes(gdf: gpd.GeoDataFrame, raw: pd.Series, iso3: str, path) -> pd.Series:
    """The card codes of a geoBoundaries ADM1 file whose units `GB_ASSIGNED_CODES` codes by `shapeID`, in the file's
    row order. ``raw`` is the file's `shapeISO`, cleaned. **Raises LookupError**, every problem at once, where the
    file writes any `shapeISO` (the register's code would be hidden by ours), where a unit has no row, where a row
    names no unit of the file, or where a code is given twice."""
    table = GB_ASSIGNED_CODES[iso3]
    problems = []
    if "shapeID" not in gdf.columns:
        raise LookupError(f"{path} has no shapeID column, which boundaries.GB_ASSIGNED_CODES keys {iso3}'s units on")
    written = sorted({value for value in raw if value})
    if written:
        problems.append(f"the file writes shapeISO {', '.join(written)}, so its units are not coded by hand")
    ids = gdf["shapeID"].map(_text)
    missing = sorted(f"{name or '?'} ({sid})" for sid, name in zip(ids, gdf["shapeName"].map(_text)) if sid not in table)
    if missing:
        problems.append(f"no code for {', '.join(missing)}")
    stale = sorted(set(table) - set(ids))
    if stale:
        problems.append(f"no unit {', '.join(stale)} in the file (a new build renumbers shapeID)")
    twice = sorted(code for code, n in collections.Counter(table.values()).items() if n > 1)
    if twice:
        problems.append(f"{', '.join(twice)} given to more than one unit")
    if problems:
        raise LookupError(f"geoBoundaries' ADM1 file of {iso3} ({path}) against boundaries.GB_ASSIGNED_CODES: "
                          + "; ".join(problems))
    return ids.map(table).astype(object)


GADM_ADM1_LAYER_RE = re.compile(r"ADM_?ADM_1$|^ADM_1$", re.IGNORECASE)

# GADM's GID_1 is meant to read <ISO3>.<n>_<v>, and in 253 of the 254 files it does.
# Ghana's has no separator at all - GHA1_2, GHA2_2 ... GHA16_2 for its 16 regions - so
# every Ghanaian code the tool emitted was one it would then refuse as input, and the
# manifest of a world run could not be fed back to the tool that wrote it. Inserting the
# missing dot is lossless and unambiguous: the shape is ISO3 + digits + "_" + digits with
# nothing between the letters and the first digit, which no well-formed GID_1 can match.
from wif_map.readers import GADM_GID_NODOT_RE  # noqa: E402


def to_project_gid(value, iso3: str) -> str:
    """Rewrite a GADM GID's country prefix to the code this project keys on.

    ``GADM_CODE_ALIASES`` says which *file* holds a country, and that is the only thing it
    should ever say. Letting GADM's own code through as well made a country and its own
    subdivisions carry different country codes - `KOS` beside `XKO.1_1`, `CYN` beside
    `ZNC.1_1` - so `geo::country::KOS` selected the country card alone and
    `geo::country::XKO` selected the seven districts alone. The two could never be
    filtered together, and the manifest could not be fed back to the tool that wrote it.

    The code is the note GUID's only input, so this is identity rather than cosmetics.
    """
    text = _text(value)
    gadm_code = GADM_CODE_ALIASES.get(iso3)
    if not gadm_code or gadm_code == iso3:
        return text
    if text == gadm_code:
        return iso3
    return iso3 + text[len(gadm_code):] if text.startswith(gadm_code + ".") else text


# GADM 4.1 truncates every text column at exactly 32 characters - measured across all 230
# country files carrying an ADM_ADM_1 layer. The repair is
# keyed on the *defective value* rather than on a region, so it is a statement about the
# dataset and not a special case: any column yielding one of these strings is repaired.
#
# Length alone flags but does not convict, which is why this is a table and not a rule.
# Three COUNTRY values are exactly 32 characters and complete - "Democratic Republic of
# the Congo", "Saint Vincent and the Grenadines", "Bonaire, Sint Eustatius and Saba" - so
# GADM_COMPLETE_AT_32 records them as checked rather than overlooked.
#
# Every entry here is a pure extension of what GADM shipped. Where the full name is also
# spelled differently by other authorities - Chile's region is officially "Aysen del
# General Carlos Ibanez del Campo", with a "Carlos" GADM does not have - only the
# truncation is repaired. Correcting the spelling as well would smuggle a naming decision
# into a defect fix, and naming policy is settled in the master file, not here.
# The rows: assets/notes/text_repairs.tsv, rows `gadm truncation`.
GADM_TRUNCATIONS = _JUDGEMENTS['GADM_TRUNCATIONS']

# Checked and complete despite being exactly 32 characters long. Listed so the test that
# guards against truncation can tell "verified" from "not yet looked at".
# The rows: assets/notes/text_repairs.tsv, rows `gadm complete-at-32`.
GADM_COMPLETE_AT_32 = _JUDGEMENTS['GADM_COMPLETE_AT_32']


def repair_truncation(value) -> str:
    """Undo GADM's 32-character truncation where `GADM_TRUNCATIONS` knows the full value (`wif_map.readers`)."""
    return _readers.repair_truncation(value, GADM_TRUNCATIONS)


# Misspellings GADM ships in ENGTYPE_1 / TYPE_2, keyed on the defective value like
# GADM_TRUNCATIONS and for the same reason: it states a fact about the dataset rather than
# special-casing a place. Measured by listing every distinct value of the column - four typos
# hid among 78 legitimate ones, and none is visible without that list.
#
# `commissiary` is a misspelling of `commissary`, and correcting the spelling is all that
# happens here. Colombia's *comisarías* and *intendencias* were converted to departments by
# the 1991 constitution and Decree 2274 of 1991, so those nine rows carry a unit type
# abolished 35 years ago - a currency defect, not a spelling one, and not this table's job.
# The rows: assets/notes/text_repairs.tsv, rows `gadm type-spelling`.
GADM_TYPE_SPELLING = _JUDGEMENTS['GADM_TYPE_SPELLING']


def gadm_type(value) -> str:
    """GADM's unit type as one lowercase noun, with its own defects repaired (`wif_map.readers.gadm_type`).

    The single place that reads that column, so a repair added to either table - `GADM_TRUNCATIONS`,
    `GADM_TYPE_SPELLING` - reaches every caller: the record builders and the non-administrative filter alike.
    """
    return _readers.gadm_type(value, GADM_TRUNCATIONS, GADM_TYPE_SPELLING)


# First-level types that name a physical feature rather than an administrative unit. A row
# of one of these is dropped: the deck teaches administrative geography, and a card asking
# where Lake Ohrid is among North Macedonia's 80 municipalities is a different subject
# wearing the same clothes.
#
# **Keyed on the type, not on the region.** A lake is not a special case of North
# Macedonia; it is a kind of thing that belongs to a different layer, and if bodies of
# water are ever sourced from a dataset that holds them properly, this set names exactly
# what that layer would supply.
#
# Measured across the 220 countries actually sourced from GADM at level 1 - 2,916 rows,
# 78 distinct ENGTYPE_1 values - this drops **one row**, `MKD.42_1`. North Macedonia's
# layer is 80 municipalities and one lake, and no other country's file carries such a row:
# Albania and Greece, which share Ohrid and Prespa, do not. Estonia's GADM file does hold
# Lake Peipus, but Estonia is sourced elsewhere so it was never reached.
#
# **`national park` was considered and deliberately left in.** Northeast Greenland National
# Park is the unincorporated remainder of the territory and genuinely tiles the map, so
# dropping it would punch a hole in Greenland rather than remove an intruder.
#
# Not a violation of "do not special-case a region": nothing here names a place, and the
# rule reads the same for every country. Sudan's `Red Sea` state, Chad's `Lac` region and
# Australia's Coral Sea Islands Territory all survive it, because they are typed as the
# administrative units they are - which is why this keys on the type and never on the name.
# The rows: assets/notes/text_repairs.tsv, rows `gadm non-admin-type`.
GADM_NON_ADMIN_TYPES = _JUDGEMENTS['GADM_NON_ADMIN_TYPES']

# GADM rows holding ground that is another row's - the code, the name and every other column are
# right, part of the geometry is filed under the wrong unit. In
# the Bahamas (and, from the same lineage, in geoBoundaries, Natural Earth's admin-1 and the World
# Bank's admin 1 alike): `BHS.14_1` Harbour Island's polygon is the cays of Spanish Wells - St.
# George's Cay with Spanish Wells town, Russell Island, and a 0.04 km2 islet 1.5 km north of them -
# centroid 76.771 W 25.544 N, while Harbour Island itself (2.97 km2) is a part of `BHS.24_1` North
# Eleuthera. `BHS.31_1` Spanish Wells holds only Royal Island and the cays west of it. Settled by
# position, from two sources independent of GADM:
#
#   Spanish Wells    English Wikipedia {{coord|25|32|45|N|76|45|40|W}} (wiki:en:4124238@1376884299),
#                    "a medium-sized town on the island of St. George's Cay", linked by a bridge to
#                    Russell Island - inside GADM's BHS.14_1.
#   Harbour Island   English Wikipedia {{coord|25|30|N|76|38|W}} (wiki:en:2669092@1376080991) -
#                    inside the 2.97 km2 part of GADM's BHS.24_1.
#   Overture 2026-08-19.0's districts: BS-HI covers that part whole (and no other GADM part);
#                    BS-SW covers BHS.14_1 and BHS.31_1 together (0.59 and 0.69 of their land, the
#                    rest the coasts' mismatch), so Spanish Wells is both rows' ground.
#
# **Keyed on the defective codes, guarded by points**, like `GB_SWAPPED_GEOMETRY`. Each move takes
# ground from ``giver`` to ``receiver``: ``"row"`` the giver's whole polygon, ``"part"`` only the
# polygon part covering the point. Applied in order, so Harbour Island's row is emptied of Spanish
# Wells' cays and then given its own island. `adm1` raises where the dataset no longer holds the
# defect: every point already covered by its receiver and by no giver (GADM fixed it - remove the
# entry), or a point that is neither the giver's nor the receiver's (the data moved under the entry).
# Man Island and Jacobs Island, which Overture leaves in North Eleuthera, stay there.
#
#   alpha-3: ((giver GID, receiver GID, "row" | "part", the point: lon, lat), ...)
#
# **The kind ``"near"``** (2026-11-18): the giver's polygon part *nearest* the point, where it lies within
# `GADM_MISFILED_NEAR_M` - for an islet GADM draws so coarsely that no part covers the independent point (the
# Écréhous, Seymour Tower's rock).
#
# Verified 2026-11-18 by position (GeoNames dump of 2026-10-18, English
# Wikipedia, and geoBoundaries, Overture 2026-09-23.1, the World Bank v3 and Natural Earth admin 1, which agree
# with each other on every piece below):
#
#   Jersey     GADM files six offshore islets under JEY.5_1 Saint John, an inland parish: Elizabeth Castle and the
#              Hermitage Rock (St Helier), St Aubin's Fort (St Brelade), two rocks of the Écréhous (St Martin) and
#              Seymour Tower's rock (St Clement, as Overture draws it; Grouville's article also names the tower).
#   Japan      GADM files Oshima-Oshima, Oshima-Kojima and Ōhiyaku Jima under JPN.3_1 Aomori; they are Matsumae,
#              Hokkaido (GeoNames admin1 JP.12).
#   Martinique GADM files the commune of Sainte-Luce (22.4 km2) under MTQ.3_1 La Trinité; it is in the
#              arrondissement of Le Marin (wiki:en:3313940@1376113563).
# The rows: assets/notes/geometry_repairs.tsv, rows `gadm misfiled`.
GADM_MISFILED_GROUND: dict[str, tuple[tuple[str, str, str, float, float], ...]] = _JUDGEMENTS['GADM_MISFILED_GROUND']
# The reach of the kind ``"near"``: the giver's nearest part moves only within it, measured in metres.
from wif_map.readers import GADM_MISFILED_NEAR_M  # noqa: E402

# Many polygon parts GADM files under the wrong unit, too many for one point each: every part of the giver whose
# representative point lies in the box moves to the receiver. Guarded both ways by points independent of GADM:
# each ``moved`` point must lie in (or within `GADM_MISFILED_NEAR_M` of) a moved part, each ``kept`` point in a kept
# one; `adm1` raises where no part lies in the box (GADM fixed it - remove the entry) or a guard fails (the data
# moved under the entry). Verified 2026-11-18 as `GADM_MISFILED_GROUND` above:
#
#   French Polynesia  GADM's PYF.1_1 Îles Australes (96 parts, east to 134.45 W) holds 68 parts, 215 km2, that are the
#                     Gambier Islands and the south-east Tuamotus (Mangareva, Moruroa, Fangataufa, the Actéon group,
#                     Tematangi, Hereheretue ...): Overture's and Natural Earth's units agree part by part, and every
#                     GeoNames point in them is PF.03 Tuamotu-Gambier (or PF.00), none PF.05.
#   Belize            GADM's BLZ.3_1 Corozal holds Ambergris Caye (San Pedro) and 26 cays east of 88.09 W, which
#                     Belize District administers (wiki:en:172778@1375112246, wiki:en:172781@1375652896);
#                     geoBoundaries, Overture, the World Bank and Natural Earth end Corozal at the mainland coast.
#                     COD-AB's BZ03 is GADM's polygon.
#
#   alpha-3: ((giver GID, receiver GID, (west, south, east, north), moved points, kept points), ...)
# The rows: assets/notes/geometry_repairs.tsv, rows `gadm misfiled-parts`.
GADM_MISFILED_PARTS: dict[str, tuple[tuple[str, str, tuple[float, float, float, float],
                                           tuple[tuple[float, float], ...], tuple[tuple[float, float], ...]], ...]] = _JUDGEMENTS['GADM_MISFILED_PARTS']

# Ground GADM files under a unit that is another country's, with no receiver in the file: the unit keeps only its
# parts within ``reach`` metres of its own point, the rest leaving the file (the other country's card draws it).
# Guarded by points independent of GADM, each in (or within `GADM_MISFILED_NEAR_M` of) a dropped part; `adm1` raises
# where nothing lies beyond the reach (GADM fixed it - remove the entry) or a guard fails. Verified 2026-11-18:
#
#   Midway   GADM's UMI.6_1 holds Kure, Pearl and Hermes, Lisianski, Laysan and French Frigate Shoals, the State of
#            Hawaii's Northwestern Hawaiian Islands ("the only three islands in the Hawaiian Islands not part of the
#            state of Hawaii", wiki:en:19250@1370264178; GeoNames US.HI); Overture's and Natural Earth's UM-71 are
#            Midway Atoll alone.
#
#   GID: ((lon, lat) the unit's own point, reach in metres, ((lon, lat) dropped points, ...))
# The rows: assets/notes/geometry_repairs.tsv, rows `gadm ground-dropped`.
GADM_GROUND_DROPPED: dict[str, tuple[tuple[float, float], float, tuple[tuple[float, float], ...]]] = _JUDGEMENTS['GADM_GROUND_DROPPED']
# 1 (2026-11-18): the kind "near", `GADM_MISFILED_PARTS` and `GADM_GROUND_DROPPED`.
GADM_MISFILED_ALGORITHM_VERSION = 1


def refile_gadm_ground(gdf: gpd.GeoDataFrame, iso3: str) -> gpd.GeoDataFrame:
    """``gdf`` (GADM's first level of ``iso3``, indexed by GID_1) with the ground
    `GADM_MISFILED_GROUND` and `GADM_MISFILED_PARTS` name moved to its own row, and the ground
    `GADM_GROUND_DROPPED` names dropped; ``gdf`` itself where they name none.

    **Raises LookupError** where the file no longer holds the defect: every entry's point already in
    its receiver and in no giver (GADM fixed it - remove the entry), or an entry whose point its giver
    does not cover (the data moved under the entry)."""
    gdf = _refile_ground(gdf, iso3, GADM_MISFILED_GROUND.get(iso3), "GADM's", "boundaries.GADM_MISFILED_GROUND")
    gdf = _refile_parts(gdf, iso3, GADM_MISFILED_PARTS.get(iso3), "boundaries.GADM_MISFILED_PARTS")
    return _drop_ground(gdf, iso3, {gid: entry for gid, entry in GADM_GROUND_DROPPED.items()
                                    if gid.split(".")[0] == iso3}, "boundaries.GADM_GROUND_DROPPED")


# Ground geoBoundaries files under the wrong unit, moved as `GADM_MISFILED_GROUND` moves GADM's, keyed on
# the defective codes and guarded by a point; `admin1_gb` raises once the dataset no longer holds the defect.
#
#   Perim (ruled 2026-11-11 by Jens Nordmark (@nordmarj)): geoBoundaries draws the island in YE-AD Aden. Overture's
#   YE-TA, COD-AB's YE15 and the World Bank's YEM022 draw it in Ta'izz, and English Wikipedia's infobox gives
#   "Taiz governorate", Bab al-Mandab District (wiki:en:1907645@1380582667). GeoNames 77111 "Perim Island" files it
#   under YE.02 Aden, the one dissent beside geoBoundaries; its point is the guard.
#
#   alpha-3: ((giver code, receiver code, "row" | "part", the point: lon, lat), ...)
# The rows: assets/notes/geometry_repairs.tsv, rows `gb misfiled`.
GB_MISFILED_GROUND: dict[str, tuple[tuple[str, str, str, float, float], ...]] = _JUDGEMENTS['GB_MISFILED_GROUND']


def refile_gb_ground(gdf: gpd.GeoDataFrame, iso3: str) -> gpd.GeoDataFrame:
    """``gdf`` (geoBoundaries' first level of ``iso3``, indexed by code) with the ground
    `GB_MISFILED_GROUND` names moved to its own row; ``gdf`` itself where it names none. Raises as
    :func:`refile_gadm_ground` does."""
    return _refile_ground(gdf, iso3, GB_MISFILED_GROUND.get(iso3), "geoBoundaries'", "boundaries.GB_MISFILED_GROUND")


# Islands geoBoundaries leaves out of every unit, added from Overture's region of the same code. Greenland
# (ruled 2026-11-11 by Jens Nordmark (@nordmarj)): geoBoundaries' six units draw the mainland coast and leave out most
# islands - Disko (8,542 km2), Milne Land, Arveprinsen Ejland - which Natural Earth's country outline holds. Each listed
# unit takes every polygon part of its Overture region's land area (subtype `region`, `is_land`) at most
# `GB_ISLANDS_MAX_SHARED` inside geoBoundaries' units, less those units: the islands, never the coast's mismatch.
# geoBoundaries' units stay as they are; GL-UO, the national park, has no Overture region, so its islands stay out.
# Each point is a GeoNames island (feature ISL) inside the largest island the unit gains, and must lie in no
# geoBoundaries unit (else the dataset has been fixed: `admin1_gb` raises) and in its unit's added ground.
#
#   alpha-3: {code: ((lon, lat), ...)}
# The rows: assets/notes/geometry_repairs.tsv, rows `gb islands-from-overture`.
GB_ISLANDS_FROM_OVERTURE: dict[str, dict[str, tuple[tuple[float, float], ...]]] = _JUDGEMENTS['GB_ISLANDS_FROM_OVERTURE']
from wif_map.readers import GB_ISLANDS_MAX_SHARED  # noqa: E402
GB_ISLANDS_ALGORITHM_VERSION = 1


def add_gb_islands(gdf: gpd.GeoDataFrame, iso3: str, overture_dir: Path) -> gpd.GeoDataFrame:
    """``gdf`` (geoBoundaries' first level of ``iso3``, indexed by code) with the islands `GB_ISLANDS_FROM_OVERTURE`
    names added from Overture; ``gdf`` itself where it names none (`wif_map.readers.add_gb_islands`). **Raises**
    where the mirror is absent (no fallback), every point already lies in a geoBoundaries unit (fixed - remove the
    entry), or a point is not in its unit's added ground (the data moved under the entry)."""
    return _readers.add_gb_islands(
        gdf, iso3, GB_ISLANDS_FROM_OVERTURE.get(iso3),
        lambda code: read_ground_clip_rows(code, overture_dir, table="GB_ISLANDS_FROM_OVERTURE"),
        label="boundaries.GB_ISLANDS_FROM_OVERTURE")


# Parts of a GADM unit that lie on another country's ground, each named by a point: the unit keeps every other part.
# For ground a unit draws in pieces scattered among the other country's, where no reach from one point divides the
# kept from the dropped (`GADM_GROUND_DROPPED` cannot): fill follows the ground (ruled 2026-10-08 by Jens Nordmark
# (@nordmarj)). Keyed on the unit's GID, of either level: a first-level card's unit and its second-level units carry
# a row each, so both tiers draw the same ground; a country card `level0_sources.toml` draws from GADM is keyed on
# its file's code (`level0_geometry`). Each dropped point is a point inside a part lying wholly outside
# the country as a dataset independent of GADM draws it, and must lie in a part of the unit (else GADM has redrawn
# it: remove the entry, or the data moved under it); each kept point must lie in a part the entry keeps. A row acts
# after the ground moves above, so it names the unit that then holds the part.
#
#   Whole-degree squares: GADM draws a square one arc-second wide, about 0.0009 km2 (a few twice that), at points
#   where a whole meridian crosses a whole parallel, in the sea or a lake. No other dataset has an islet there, less
#   those whose file repeats the square. Each is dropped by its point, never by its size: an islet as small may be real.
#
#   Walpole, Matthew and Hunter: GADM files them in New Caledonia's Loyalty Islands Province; the organic law puts them
#   in no province, so no card of a province draws them.
#
#   Bangladesh's former enclaves (ruled 2026-12-15 by Jens Nordmark (@nordmarj)): GADM still draws the Bangladeshi
#   enclaves inside India's Cooch Behar, India's since the exchange of 2015-08-01, in Lalmonirhat and Kurigram and so
#   in the Rangpur Division card; Overture, COD-AB and the World Bank draw none of them. Dahagram-Angarpota, which
#   Bangladesh holds, is kept.
#
#   GID: (((lon, lat) points in dropped parts, ...), ((lon, lat) points in kept parts, ...))
# The rows: assets/notes/geometry_repairs.tsv, rows `gadm parts-dropped`.
GADM_PARTS_DROPPED: dict[str, tuple[tuple[tuple[float, float], ...], tuple[tuple[float, float], ...]]] = \
    _JUDGEMENTS['GADM_PARTS_DROPPED']
GADM_PARTS_DROPPED_ALGORITHM_VERSION = 1


def drop_gadm_parts(gdf: gpd.GeoDataFrame, iso3: str, level: int) -> gpd.GeoDataFrame:
    """``gdf`` (GADM's units of ``iso3`` at ``level``, indexed by GID) less the parts `GADM_PARTS_DROPPED` names;
    ``gdf`` itself where it names none at that level. **Raises LookupError** where a named unit is missing, a dropped
    point lies in no part of its unit, a kept point lies in no part the entry keeps, or nothing would be left - every
    problem at once."""
    entries = {gid: entry for gid, entry in GADM_PARTS_DROPPED.items()
               if gid.split(".")[0] == iso3 and _readers.gadm_gid_level(gid) == level}
    if not entries:
        return gdf
    from shapely.geometry import Point

    column = gdf.geometry.name
    gdf = gdf.copy()
    problems = []
    for gid, (dropped_points, kept_points) in sorted(entries.items()):
        if gid not in gdf.index:
            problems.append(f"GADM's {iso3} file has no {gid}")
            continue
        parts = _readers._parts_of(gdf.at[gid, column])
        dropped = set()
        for lon, lat in dropped_points:
            hit = [i for i, part in enumerate(parts) if part.covers(Point(lon, lat))]
            if not hit:
                problems.append(f"{lon:g} {lat:g} is in no part of {gid} (GADM has redrawn it: remove the point)")
            dropped.update(hit)
        kept = [part for i, part in enumerate(parts) if i not in dropped]
        for lon, lat in kept_points:
            if not any(part.covers(Point(lon, lat)) for part in kept):
                problems.append(f"{lon:g} {lat:g} is in no part of {gid} the entry keeps")
        if not kept:
            problems.append(f"the entry drops every part of {gid}")
            continue
        gdf.at[gid, column] = make_valid(union_all(kept))
    if problems:
        raise LookupError(f"GADM's {iso3} file no longer matches boundaries.GADM_PARTS_DROPPED: " + "; ".join(problems))
    return gdf


# Islands GADM draws in no unit, added to the unit that holds them from Overture's land. Each point names one island:
# the polygon part of the country's Overture county land areas (`BoundaryStore.admin2_ovt`, the source `ovt county`)
# that covers it, less GADM's units; the receiver is the row's, never Overture's county, which may file the island
# elsewhere. With the source `ovt land` it is the part of Overture's `base` land there instead, the coast as
# `read_overture_coast` reads it: for islets and rocks a division's land area leaves out (off Chichijima; Saint Peter and
# Saint Paul). Not clipped to the country card's outline, which may lack the island too. Keyed on the receiver's GID, of
# either level, as `GADM_PARTS_DROPPED`; each point must lie in no unit of GADM's frame (else GADM has drawn the
# island: remove the entry) and in a part of Overture's land (else the data moved under the entry).
#
#   Saint Martin's Island and Bhasan Char (ruled 2026-12-15 by Jens Nordmark (@nordmarj): "Add both from Overture"):
#   GADM, which draws Bangladesh's divisions and districts, has neither; Overture, COD-AB, the World Bank and
#   geoBoundaries put Saint Martin's in Cox's Bazar, COD-AB Bhasan Char in Noakhali (Overture files it under
#   Chattogram District); both go to the Chittagong Division card.
#
#   GID: (source, ((lon, lat) one point per island, ...))
# The rows: assets/notes/geometry_repairs.tsv, rows `gadm islands-from-overture`.
GADM_ISLANDS_FROM_OVERTURE: dict[str, tuple[str, tuple[tuple[float, float], ...]]] = \
    _JUDGEMENTS['GADM_ISLANDS_FROM_OVERTURE']
GADM_ISLANDS_LAND = "ovt land"
GADM_ISLANDS_SOURCES = ("ovt county", GADM_ISLANDS_LAND)
GADM_ISLANDS_LAND_BOX = 0.01     # degrees round a point: a row of `base` land covering the point meets the box
GADM_ISLANDS_ALGORITHM_VERSION = 1


def gadm_island_entries(iso3: str, level: int) -> dict[str, tuple[str, tuple[tuple[float, float], ...]]]:
    """The `GADM_ISLANDS_FROM_OVERTURE` entries of ``iso3`` whose receiver is a unit of ``level``."""
    return {gid: entry for gid, entry in GADM_ISLANDS_FROM_OVERTURE.items()
            if gid.split(".")[0] == iso3 and _readers.gadm_gid_level(gid) == level}


def gadm_overture_credits(iso3: str) -> list[str]:
    """The credits of what Overture draws among ``iso3``'s first-level GADM units: a line moved (`GADM_GROUND_MOVED`),
    a unit divided or added (`GADM_DIVIDED`, `GADM_ADDED`, a unit added being cut to its `base` land), border ground
    (`GADM_BORDER_FROM_OVERTURE`) or an island (`GADM_ISLANDS_FROM_OVERTURE`), its divisions and its `base` land each
    under its own credit."""
    sources = {source for source, _points in gadm_island_entries(iso3, 1).values()}
    counties = bool(gadm_border_entries(iso3, 1)) or any(source != GADM_ISLANDS_LAND for source in sources)
    added = any(entry[0] == iso3 for entry in GADM_ADDED.values())
    divisions = (added or any(r.split(".")[0] == iso3 for r in GADM_GROUND_MOVED)
                 or any(entry[0] == iso3 for entry in GADM_DIVIDED.values())
                 or counties)
    return _unique([*(overture_credits(iso3, 1) if divisions else []), *(overture_credits(iso3, 2) if counties else []),
                    *([OVERTURE_LAND_ATTRIBUTION] if added or GADM_ISLANDS_LAND in sources else [])])


def island_land_boxes(entries: dict) -> list[tuple[float, float, float, float]]:
    """The lon/lat box round each point of the ``entries`` whose source is Overture's `base` land, in the entries' order:
    what the islands are read from (`BoundaryStore._gadm_part_repairs`) and what the key holds the rows of."""
    pad = GADM_ISLANDS_LAND_BOX
    return [(lon - pad, lat - pad, lon + pad, lat + pad) for _gid, (source, points) in sorted(entries.items())
            if source == GADM_ISLANDS_LAND for lon, lat in points]


def add_gadm_islands(gdf: gpd.GeoDataFrame, iso3: str, entries: dict, land) -> gpd.GeoDataFrame:
    """``gdf`` (GADM's units of ``iso3`` at one level, indexed by GID) with each entry's islands added to its
    receiver: for each point, the part of ``land`` (the country's Overture land, polygons) covering it, less the
    frame's units. ``gdf`` itself where ``entries`` is empty. **Raises** ValueError for a source not in
    `GADM_ISLANDS_SOURCES`, and LookupError where a receiver is missing, a point already lies in a GADM unit, or no
    part of ``land`` covers it - every problem at once."""
    if not entries:
        return gdf
    from shapely.geometry import Point

    unknown = sorted({source for source, _points in entries.values()} - set(GADM_ISLANDS_SOURCES))
    if unknown:
        raise ValueError(f"boundaries.GADM_ISLANDS_FROM_OVERTURE: no reader for {', '.join(unknown)}")
    column = gdf.geometry.name
    units = make_valid(union_all([make_valid(g) for g in gdf.geometry if g is not None]))
    parts = _readers._parts_of(make_valid(union_all([make_valid(g) for g in land if g is not None])))
    gdf = gdf.copy()
    problems = []
    for gid, (_source, points) in sorted(entries.items()):
        if gid not in gdf.index:
            problems.append(f"GADM's {iso3} file has no {gid}")
            continue
        islands = []
        for lon, lat in points:
            point = Point(lon, lat)
            if units.covers(point):
                problems.append(f"{lon:g} {lat:g} already lies in a GADM unit of {iso3} (GADM has drawn the island: "
                                f"remove the point)")
                continue
            part = next((q for q in parts if q.covers(point)), None)
            if part is None:
                problems.append(f"no part of Overture's land covers {lon:g} {lat:g} (the data moved under the entry)")
                continue
            islands.append(make_valid(part.difference(units)))
        if islands:
            gdf.at[gid, column] = _readers._polygonal(make_valid(union_all([gdf.at[gid, column], *islands])))
    if problems:
        raise LookupError(f"GADM's {iso3} file no longer matches boundaries.GADM_ISLANDS_FROM_OVERTURE: "
                          + "; ".join(problems))
    return gdf


# Ground along a country's border that GADM leaves outside every unit of the country, added to the unit that holds it
# from Overture's counties. Each point names one piece: of the county land area (`BoundaryStore.admin2_ovt`, the source
# `ovt county`) that covers it, what no unit of GADM's frame holds, and of that the part covering the point. Never the
# whole difference of the two lines, which is noise along every border. Not clipped to the country card's outline, which
# another dataset draws. Keyed on the receiver's GID, of either level, as `GADM_ISLANDS_FROM_OVERTURE`: a district's
# points stand in its province's row too, so the province gains the same ground and stays its districts' union. Each
# point must lie in no unit of GADM's frame (else GADM has drawn the ground: remove the point) and in a county (else the
# data moved under the entry). Its neighbours in the frame keep their ground: a piece is what no unit holds.
#
#   Rwanda (ruled 2026-12-29 by Jens Nordmark (@nordmarj): "Repair both levels"): GADM gives 42.1 km2 along the borders
#   with the Democratic Republic of the Congo, Tanzania and Burundi to them, which geoBoundaries, the World Bank and
#   Overture all draw in Rwanda; the pieces of 0.2 km2 or more are named.
#
#   GID: (source, ((lon, lat) one point per piece, ...))
# The rows: assets/notes/geometry_repairs.tsv, rows `gadm border-from-overture`.
GADM_BORDER_FROM_OVERTURE: dict[str, tuple[str, tuple[tuple[float, float], ...]]] = \
    _JUDGEMENTS['GADM_BORDER_FROM_OVERTURE']
GADM_BORDER_SOURCES = ("ovt county",)
GADM_BORDER_ALGORITHM_VERSION = 1


def gadm_border_entries(iso3: str, level: int) -> dict[str, tuple[str, tuple[tuple[float, float], ...]]]:
    """The `GADM_BORDER_FROM_OVERTURE` entries of ``iso3`` whose receiver is a unit of ``level``."""
    return {gid: entry for gid, entry in GADM_BORDER_FROM_OVERTURE.items()
            if gid.split(".")[0] == iso3 and _readers.gadm_gid_level(gid) == level}


def add_gadm_border(gdf: gpd.GeoDataFrame, iso3: str, entries: dict, counties) -> gpd.GeoDataFrame:
    """``gdf`` (GADM's units of ``iso3`` at one level, indexed by GID) with each entry's pieces of border ground added
    to its receiver: for each point, the part covering it of what the one of ``counties`` (the country's Overture
    county land areas) that holds it has outside the frame's units. ``gdf`` itself where ``entries`` is empty.
    **Raises** ValueError for a source not in `GADM_BORDER_SOURCES`, and LookupError where a receiver is missing, a
    point already lies in a GADM unit, or no county covers it - every problem at once."""
    if not entries:
        return gdf
    from shapely.geometry import Point

    unknown = sorted({source for source, _points in entries.values()} - set(GADM_BORDER_SOURCES))
    if unknown:
        raise ValueError(f"boundaries.GADM_BORDER_FROM_OVERTURE: no reader for {', '.join(unknown)}")
    column = gdf.geometry.name
    units = make_valid(union_all([make_valid(g) for g in gdf.geometry if g is not None]))
    land = [make_valid(g) for g in counties if g is not None]
    gdf = gdf.copy()
    problems = []
    for gid, (_source, points) in sorted(entries.items()):
        if gid not in gdf.index:
            problems.append(f"GADM's {iso3} file has no {gid}")
            continue
        pieces = []
        for lon, lat in points:
            point = Point(lon, lat)
            if units.covers(point):
                problems.append(f"{lon:g} {lat:g} already lies in a GADM unit of {iso3} (GADM has drawn the ground: "
                                f"remove the point)")
                continue
            county = next((g for g in land if g.covers(point)), None)
            if county is None:
                problems.append(f"no Overture county covers {lon:g} {lat:g} (the data moved under the entry)")
                continue
            pieces.append(next(q for q in _readers._parts_of(make_valid(county.difference(units))) if q.covers(point)))
        if pieces:
            gdf.at[gid, column] = _readers._polygonal(make_valid(union_all([gdf.at[gid, column], *pieces])))
    if problems:
        raise LookupError(f"GADM's {iso3} file no longer matches boundaries.GADM_BORDER_FROM_OVERTURE: "
                          + "; ".join(problems))
    return gdf


GADM_ADM2_LAYER_RE = re.compile(r"ADM_?ADM_2$|^ADM_2$", re.IGNORECASE)
GADM_ADM3_LAYER_RE = re.compile(r"ADM_?ADM_3$|^ADM_3$", re.IGNORECASE)

EQUAL_AREA = "ESRI:54009"  # Mollweide; areas only, never for display


# A country card Natural Earth files under another state's sovereignty that the deck draws as a state of its
# own: no parent, so no `admin`, no sovereign tag, no 'Show country' button, and the card its own state in
# `state_of`. Keyed on the card's code and the `SOVEREIGNT` value refused, so the read raises once Natural Earth
# changes it. Palestine is drawn like Taiwan and Kosovo, its occupation in `note` (ruled 2026-11-08 by Jens
# Nordmark (@nordmarj)). The Siachen Glacier's `Kashmir` names no card: its `admin` is empty, India's holding and
# Pakistan's claim in `note` (ruled 2026-11-22 by Jens Nordmark (@nordmarj): "Empty admin, claim in note").
# The rows: assets/notes/level0_units.tsv, rows `sovereignty-refused`.
NE_SOVEREIGNTY_REFUSED: dict[str, str] = _JUDGEMENTS['NE_SOVEREIGNTY_REFUSED']


def ne_sovereignty(code: str, value: str) -> str:
    """A countries row's `SOVEREIGNT`, less a sovereignty `NE_SOVEREIGNTY_REFUSED` refuses for the card."""
    refused = NE_SOVEREIGNTY_REFUSED.get(code)
    if refused is None:
        return value
    if value != refused:
        raise LookupError(f"Natural Earth's SOVEREIGNT for {code} is {value!r}, no longer {refused!r}: "
                          "update boundaries.NE_SOVEREIGNTY_REFUSED")
    return ""


def classify(own_name: str, sovereign: str, ne_type: str) -> tuple[str, str]:
    """A level-0 region's ``category`` and ``admin``.

    ``TYPE`` alone is unreliable: Natural Earth calls most map units "Country", so French
    Guiana and Aland arrive labelled as countries governed by nobody. Whether the
    sovereign differs from the unit itself is the signal that actually holds, with a
    disputed or indeterminate TYPE outranking it where present.

    ``own_name`` must be whichever column names the unit itself in its own layer, never
    its display name. SOVEREIGNT is written in that vocabulary and NAME_EN is not, so
    comparing the two made nine sovereign states their own dependencies: NAME_EN for
    China is "People's Republic of China" while its SOVEREIGNT is plain "China".
    """
    dependent = bool(sovereign and sovereign != own_name)
    mapped = NE_TYPE_CATEGORY.get(ne_type.strip().lower(), "")
    if mapped and mapped != "country":
        category = mapped
    elif dependent:
        category = "dependency"
    else:
        category = "country"
    # For a dependency the sovereign is what a learner filters by; for a sovereign state
    # it would only repeat the name, so it stays empty.
    return category, (sovereign if dependent else "")


@dataclass
class RegionRecord:
    """Everything the note and render layers need about one region.

    Deliberately plain: no geometry-library types leak past ``geometry``, and no
    Anki concepts appear at all.
    """

    code: RegionCode
    name_en: str
    name_native: str
    category: str  # lowercase noun: country, oblast, canton, ...
    admin: str  # sovereign's English name; empty for a sovereign state itself
    continent: str
    geometry: BaseGeometry
    sources: list[str] = field(default_factory=list)
    # ISO3 of the sovereign, when that is not the region itself. Carries the tag that
    # makes "everything French" find French Guiana as well as France.
    sovereign_code: str = ""


class BoundaryStore:
    """Lazily-downloaded boundary datasets, cached under ``data_dir``."""

    def __init__(
        self,
        data_dir: Path,
        allow_download: bool = True,
        eez_path: Path | None = None,
        subdivision_default: str = "gadm",
        subdivision_sources: dict[str, str] | None = None,
        gadm_adm1_stale: set[str] | None = None,
        no_subdivisions: set[str] | None = None,
        panel_water: dict[str, dict[str, str]] | None = None,
        level0=None,
        subdivision_water: dict[str, dict[str, str]] | None = None,
        added_lakes: dict[str, dict] | None = None,
        zone_hole_countries: dict[str, dict[str, str]] | None = None,
        outline_island_countries: dict[str, dict[str, str]] | None = None,
        neighbour_outlines: dict[str, dict[str, str]] | None = None,
        subdivision_trim: dict[str, dict[str, str]] | None = None,
        defunct: dict[str, str] | None = None,
        subdivision_land: dict[str, dict[str, str]] | None = None,
        disputed_seas: dict[int, dict[str, str]] | None = None,
        disputed_areas: dict[str, dict[str, str]] | None = None,
        disputed_units: dict[str, tuple[str, ...]] | None = None,
        disputed_cards: dict[str, dict[str, str]] | None = None,
        ice_shelf_cards: dict[str, dict[str, str]] | None = None,
        outlying_cards: dict[str, dict[str, str]] | None = None,
        panel_ring_cards: dict[str, dict[str, str]] | None = None,
        panel_zoom: dict[str, dict[str, str]] | None = None,
        subdivision_overture_land: dict[str, dict[str, str]] | None = None,
    ) -> None:
        from . import level0 as level0_mod

        self.data_dir = Path(data_dir)
        # code -> its row in `outlying_cards.tsv`: the cards the outlying-part rules change (`src/outlying.py`) - the
        # only ones that apply them and whose cache key carries them. Empty for a bare store.
        self.outlying_cards: dict[str, dict[str, str]] = dict(outlying_cards or {})
        # code -> its row in `panel_ring_cards.tsv`: the cards whose detail panel's rings the panel-ring
        # rules change (`src/panelrings.py`, ruled 2026-10-17) - the only ones that apply them and whose
        # cache key carries them. Empty for a bare store.
        self.panel_ring_cards: dict[str, dict[str, str]] = dict(panel_ring_cards or {})
        # code -> its row in `panel_zoom.tsv`: the cards whose detail panel takes a floor of its
        # own, and Overture's coast where the row says so. Empty for a bare store.
        self.panel_zoom: dict[str, dict[str, str]] = dict(panel_zoom or {})
        # alpha-3 -> its row in `subdivision_overture_land.tsv`: the `ovt` countries whose units are their
        # Overture region's whole area cut to Overture's base land. Empty for a bare store, which reads
        # Overture's land rows as published.
        self.subdivision_overture_land: dict[str, dict[str, str]] = dict(subdivision_overture_land or {})
        # code -> its row in `ice_shelf_cards.tsv`: the cards measured to draw Antarctica's ice shelves
        # (`src/iceshelf.py`), the only ones whose cache key carries them. Empty for a bare store.
        self.ice_shelf_cards: dict[str, dict[str, str]] = dict(ice_shelf_cards or {})
        # Which dataset draws each country card's own outline: `level0_sources.toml`, read by
        # src/level0.py. Empty for a bare store, which is Natural Earth for every card - what
        # `src/agreement.py` wants when it compares every dataset whatever the deck uses.
        self.level0 = level0 if level0 is not None else level0_mod.EMPTY
        self._level0_geometry: dict[str, BaseGeometry] = {}
        self._level0_outlines: dict[tuple[str, str], BaseGeometry | None] = {}
        self._level0_fills: dict[str, dict[str, BaseGeometry]] = {}
        # code -> its row in `panel_water.tsv`: the cards whose detail panel draws Overture's
        # water instead of Natural Earth's lakes. Empty for a bare store.
        self.panel_water: dict[str, dict[str, str]] = dict(panel_water or {})
        # code -> its row in `subdivision_water.tsv`: the subdivision cards drawn less the internal
        # water their dataset draws as land. Empty for a bare store, which draws every dataset as
        # published - what `src/agreement.py`, the crosswalk and every report want.
        self.subdivision_water: dict[str, dict[str, str]] = dict(subdivision_water or {})
        self._internal_water: dict[str, BaseGeometry | None] = {}
        self._tinted_water: dict[str, BaseGeometry | None] = {}
        # alpha-3 -> its row in `zone_hole_countries.tsv`: the countries whose internal waters take the holes of their
        # zone within a territorial sea of the land (`ZONE_HOLE_REACH_NM`). Empty for a bare store.
        self.zone_hole_countries: dict[str, dict[str, str]] = dict(zone_hole_countries or {})
        # alpha-3 -> its row in `outline_island_countries.tsv`: the countries whose outline gains the islands only their
        # own units draw (`src/outlineislands.py`).
        self.outline_island_countries: dict[str, dict[str, str]] = dict(outline_island_countries or {})
        self._outlines_with_islands: dict[str, BaseGeometry] = {}
        # alpha-3 -> its row in `neighbour_outlines.tsv`: the countries whose row of the world layer is drawn from their
        # own card's outline (`src/neighbouroutlines.py`). Empty for a bare store, whose rows are Natural Earth's.
        self.neighbour_outlines: dict[str, dict[str, str]] = dict(neighbour_outlines or {})
        self._natural_earth_rows: gpd.GeoDataFrame | None = None
        # lake -> its row in `added_lakes.tsv`: lakes Natural Earth omits, drawn from Overture on
        # the cards the row lists. Empty for a bare store.
        self.added_lakes: dict[str, dict] = dict(added_lakes or {})
        self._added_lake_rows: dict[str, gpd.GeoDataFrame] = {}
        self._with_added: dict[tuple, gpd.GeoDataFrame] = {}
        self._water_cut: dict[str, BaseGeometry] = {}
        self._cut_frames: dict[tuple[str, int], gpd.GeoDataFrame] = {}
        # alpha-3 -> its row in `subdivision_trim.tsv`: the countries whose subdivisions are drawn
        # clipped to the country card's outline. Empty for a bare store, which draws every dataset
        # as published - what `src/agreement.py`, the crosswalk and every report want.
        self.subdivision_trim: dict[str, dict[str, str]] = dict(subdivision_trim or {})
        # MRGID -> its row in `disputed_seas.tsv`: the contested and joint seas, and the cards that hold
        # them. Empty for a bare store, whose zones are the dataset's 200NM rows alone.
        self.disputed_seas: dict[int, dict[str, str]] = dict(disputed_seas or {})
        self._trimmed: dict[tuple[str, int], BaseGeometry] = {}
        self._trimmed_frames: dict[tuple[str, int], gpd.GeoDataFrame] = {}
        # alpha-3 -> its row in `subdivision_land.tsv`: the countries whose subdivisions are drawn cut to
        # Natural Earth's land. Empty for a bare store, which draws every dataset as published.
        self.subdivision_land: dict[str, dict[str, str]] = dict(subdivision_land or {})
        self._landed: dict[tuple[str, int], BaseGeometry] = {}
        self._landed_frames: dict[tuple[str, int], gpd.GeoDataFrame] = {}
        self._land_near: dict[str, BaseGeometry] = {}
        # The claimant-subdivision cards' ground (`CLAIMANT_UNITS`), read once per store.
        self._claimant_geometry: dict[str, BaseGeometry] = {}
        self._claimant_ground: dict[str, BaseGeometry | None] = {}
        # A recognised state's claimed ground: the areas its claiming units claim, and its outline
        # with them, read once per store.
        self._claimed_keys: dict[str, list[str]] = {}
        self._claimed_ground: dict[str, BaseGeometry | None] = {}
        self._held_frames: dict[tuple[str, int], gpd.GeoDataFrame] = {}
        self._disputed_outline: dict[str, BaseGeometry] = {}
        # code -> the dataset key that still draws it, for the units `assets/notes/defunct.tsv`
        # lists (`defunct_drawn_by`): rendered from that dataset, with that dataset's siblings, even
        # where the country's first level now comes from another (North Korea's two, 2026-10-03).
        # Empty for a bare store.
        self.defunct: dict[str, str] = dict(defunct or {})
        # The disputed areas (`src/disputed.py`): `disputed_areas.tsv` by Natural Earth's `BRK_A3`,
        # `disputed_units.tsv` (subdivision card -> the areas it draws) and `disputed_cards.tsv`, the
        # cards that draw anything. Empty for a bare store, which draws no overlay and no line change.
        self.disputed_areas: dict[str, dict[str, str]] = dict(disputed_areas or {})
        # A `disputed.UnitTable` kept as it is: it carries the claimant a unit acts for (`disputed.UNITS_ACTS_FOR`).
        self.disputed_units: dict[str, tuple[str, ...]] = (disputed_units if hasattr(disputed_units, "acting")
                                                           else dict(disputed_units or {}))
        self.disputed_cards: dict[str, dict[str, str]] = dict(disputed_cards or {})
        self._disputed_features: dict[str, BaseGeometry] | None = None
        self._disputed_lines = None
        self.allow_download = allow_download
        self.eez_path = Path(eez_path) if eez_path else None
        self._countries: gpd.GeoDataFrame | None = None
        self._countries_published: gpd.GeoDataFrame | None = None
        self._ice_shelves: BaseGeometry | None = None
        self.ice_shelf_join = None             # `iceshelf.Joined`, once the countries layer is read
        self._map_units: gpd.GeoDataFrame | None = None
        self._map_units_raw: gpd.GeoDataFrame | None = None
        self._antarctic_sectors: gpd.GeoDataFrame | None = None
        self._antarctic_overture: dict[str, BaseGeometry] | None = None
        self._overture_card_land: dict[str, BaseGeometry] | None = None
        self._overture_land: gpd.GeoDataFrame | None = None
        self._breakaway: gpd.GeoDataFrame | None = None
        self._geography_units: gpd.GeoDataFrame | None = None
        self._sovereign_index: dict[str, str] | None = None
        self._adm1: dict[str, gpd.GeoDataFrame] = {}
        # The same frames keyed on the card codes (`adm1_cards`, `gadm_iso.tsv`).
        self._adm1_cards: dict[str, gpd.GeoDataFrame] = {}
        # GID -> the type it was dropped for, so the lookup can explain itself.
        self._adm1_excluded: dict[str, dict[str, str]] = {}
        self._adm2: dict[str, gpd.GeoDataFrame] = {}
        self._adm3: dict[str, gpd.GeoDataFrame] = {}
        self._second_level: dict[str, gpd.GeoDataFrame] = {}
        self.gadm_adm1_stale: set[str] = set(gadm_adm1_stale or ())
        self.no_subdivisions: set[str] = set(no_subdivisions or ())
        self._admin1_ne: gpd.GeoDataFrame | None = None
        # code -> (country, rows) for every Natural Earth code carried by more than one row,
        # filled when the layer is read; see the dissolve in `_admin1_ne_frame`.
        self._ne_dissolved: dict[str, tuple[str, int]] = {}
        self._populated: gpd.GeoDataFrame | None = None
        self._lakes: gpd.GeoDataFrame | None = None
        self._gaps: dict[tuple[str, str], BaseGeometry | None] = {}
        self._admin1_gb: dict = {}   # iso3 -> its ADM1 file; (iso3, level) -> another level's (`gb2`)
        self._admin1_ovt: dict[str, gpd.GeoDataFrame] = {}
        self._admin2_ovt: dict[str, gpd.GeoDataFrame] = {}
        self._admin2_cod: dict[str, gpd.GeoDataFrame] = {}
        self._admin1_cod: dict[str, gpd.GeoDataFrame] = {}
        self._admin1_wb: dict[str, gpd.GeoDataFrame] = {}
        # The mirror sits beside the boundary datasets: data/boundaries -> data/overture.
        self.overture_dir = self.data_dir.parent / "overture"
        # Natural Earth and geoBoundaries both key on ISO 3166-2, so a code like FI-18
        # does not say which dataset drew it - deliberately, since it is the same region
        # either way and a note should update rather than duplicate. Which one supplies
        # the geometry is policy, and the policy lives here.
        self.subdivision_default = subdivision_default
        self.subdivision_sources = dict(subdivision_sources or {})
        self._eez: gpd.GeoDataFrame | None = None
        self._eez_all: gpd.GeoDataFrame | None = None
        self._own_waters: dict[str, BaseGeometry | None] = {}
        # The zones no card holds, each with the card it is tinted on and its islands: computed
        # on first need (`outlying_zone_join`), which only a card `outlying_cards.tsv` lists has.
        self._outlying_join: list[tuple[BaseGeometry, str, BaseGeometry]] | None = None
        self._reefs: dict[str, BaseGeometry | None] = {}

    @classmethod
    def from_config(cls, cfg, allow_download: bool | None = None) -> "BoundaryStore":
        """The store a `RunConfig` describes: one call that cannot omit half the policy.

        Built by hand, this constructor defaults to plain GADM for every country, which is
        indistinguishable from a right answer until somebody checks a particular country.
        Built that way it produced 26 rows of `unit_types.tsv` keyed on
        categories the build never produces, 303 units never offered to the resolver, and a
        reconciliation that shared the defect and reported all clear. Passing three of the
        four arguments is the common near-miss - every reporting call site here passed
        `subdivision_*` and `no_subdivisions` and dropped `gadm_adm1_stale`.

        `allow_download` overrides the config's for a caller that only ever reads what is
        already mirrored (`--wikipedia`, `--pronunciation`).

        The bare constructor stays supported and unwarned: `src/agreement.py` builds one
        deliberately, because it compares every dataset for every country regardless of
        which one the deck uses, and a warning on the one legitimate case would teach
        people to ignore it.
        """
        return cls(
            cfg.data_dir,
            allow_download=cfg.allow_download if allow_download is None else allow_download,
            eez_path=cfg.eez_path,
            subdivision_default=cfg.subdivision_default,
            subdivision_sources=cfg.subdivision_sources,
            gadm_adm1_stale=cfg.gadm_adm1_stale,
            no_subdivisions=cfg.no_subdivisions,
            panel_water=load_panel_water(panel_water_path(cfg)),
            level0=getattr(cfg, "level0", None),
            subdivision_water=load_subdivision_water(subdivision_water_path(cfg)),
            added_lakes=load_added_lakes(added_lakes_path(cfg)),
            zone_hole_countries=_zone_hole_countries(cfg),
            outline_island_countries=_outline_island_countries(cfg),
            neighbour_outlines=_neighbour_outlines(cfg),
            subdivision_trim=load_subdivision_trim(subdivision_trim_path(cfg)),
            subdivision_land=load_subdivision_land(subdivision_land_path(cfg)),
            disputed_seas=load_disputed_seas(disputed_seas_path(cfg)),
            defunct=_defunct_drawn_by(cfg),
            **_disputed_tables(cfg),
            ice_shelf_cards=_ice_shelf_cards(cfg),
            outlying_cards=_outlying_cards(cfg),
            panel_ring_cards=_panel_ring_cards(cfg),
            panel_zoom=load_panel_zoom(panel_zoom_path(cfg)),
            subdivision_overture_land=load_subdivision_overture_land(subdivision_overture_land_path(cfg)),
        )

    def subdivision_policy(self) -> str:
        """What this store's subdivision policy says, as one line for a log.

        Counted from the policy alone, never from the datasets, so it costs nothing and
        works before any file is read. A store built without the policy reads
        `default gadm; no per-country sources` - the defect, stated rather than implied.
        """
        counts: dict[str, int] = {}
        for source in self.subdivision_sources.values():
            counts[source] = counts.get(source, 0) + 1
        assigned = ", ".join(f"{n} {s}" for s, n in sorted(counts.items(), key=lambda kv: -kv[1]))
        return (
            f"default {self.subdivision_default}; "
            + (f"per country {assigned}" if assigned else "no per-country sources")
            + f"; {len(self.no_subdivisions)} with no subdivisions"
            + f"; {len(self.gadm_adm1_stale)} with a stale GADM first level"
        )

    # --- fetching ---------------------------------------------------------

    def _fetch(self, url: str, dest: Path, mirror: str | None = None) -> Path:
        if dest.exists():
            return dest
        if not self.allow_download:
            raise FileNotFoundError(
                f"{dest} is missing: `uv run python -m src.fetch --maps` gets every listed map file; this one is from {url}"
            )
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        urls = [url] + ([mirror] if mirror else [])
        last_error: Exception | None = None
        for candidate in urls:
            try:
                with requests.get(candidate, stream=True, timeout=DOWNLOAD_TIMEOUT) as resp:
                    resp.raise_for_status()
                    with tmp.open("wb") as fh:
                        for chunk in resp.iter_content(DOWNLOAD_CHUNK):
                            fh.write(chunk)
                tmp.replace(dest)
                return dest
            except Exception as exc:  # noqa: BLE001 - reported verbatim below
                last_error = exc
                tmp.unlink(missing_ok=True)
        raise RuntimeError(f"could not download {dest.name} from {urls}: {last_error}")

    # --- Natural Earth ----------------------------------------------------

    def _read_ne_shapefile(self, name: str, url: str, mirror: str | None) -> gpd.GeoDataFrame:
        """One Natural Earth layer, exactly as published: its unpacked files where they are, else its zip."""
        zip_path = self.data_dir / f"{name}.zip"
        extracted = self.data_dir / name
        if not extracted.exists():
            self._fetch(url, zip_path, mirror=mirror)
            with zipfile.ZipFile(zip_path) as zf:
                zf.extractall(extracted)
        return gpd.read_file(next(extracted.rglob("*.shp")), engine="pyogrio")

    def _load_ne_raw(self, name: str, url: str, mirror: str | None) -> gpd.GeoDataFrame:
        """An admin-0 layer, with the ISO columns this project keys on added.

        Only for the country-level layers: the admin-1 layer names its columns in
        lowercase and carries ISO 3166-2 rather than ISO 3166-1.
        """
        gdf = self._read_ne_shapefile(name, url, mirror)
        gdf["iso3"] = _first_valid(gdf, NE_ISO3_COLUMNS)
        gdf["iso2"] = _first_valid(gdf, NE_ISO2_COLUMNS)
        swapped = gdf["iso3"].isin(list(NE_SWAPPED_GEOMETRY))
        gdf.loc[swapped, "iso3"] = gdf.loc[swapped, "iso3"].map(NE_SWAPPED_GEOMETRY)
        if "GU_A3" in gdf.columns:
            refiled = gdf["GU_A3"].isin(list(NE_REFILED_UNITS))
            gdf.loc[refiled, "iso3"] = gdf.loc[refiled, "GU_A3"].map(NE_REFILED_UNITS)
            gdf.loc[refiled, "iso2"] = None
        gdf["also_own"] = False
        if "GU_A3" in gdf.columns:
            twice = gdf["GU_A3"].isin(list(NE_ALSO_OWN_UNITS))
            own = gdf[twice].copy()
            if not own.empty:
                own["iso3"] = own["GU_A3"].map(lambda g: NE_ALSO_OWN_UNITS[g][0])
                own["iso2"] = None
                own["also_own"] = True
                # The row itself goes into its sovereign, and the union below does the rest.
                gdf.loc[twice, "iso3"] = gdf.loc[twice, "GU_A3"].map(lambda g: NE_ALSO_OWN_UNITS[g][1])
                gdf.loc[twice, "iso2"] = None
                gdf = gpd.GeoDataFrame(pd.concat([gdf, own], ignore_index=True), crs=gdf.crs)
        return gdf

    def lakes(self) -> gpd.GeoDataFrame:
        """Natural Earth's inland water, cached for the process.

        Supplied whole. Which lakes are worth drawing depends on the canvas they land on
        - the Canadian Shield's thousands of small lakes are a recognisable texture at
        province scale and measles at country scale - and that is render.py's business.
        """
        if self._lakes is None:
            gdf = self._read_ne_shapefile("ne_10m_lakes", NE_LAKES_URL, NE_LAKES_MIRROR)
            self._lakes = gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty].copy()
        return self._lakes

    def uses_panel_water(self, code: RegionCode | str) -> bool:
        """Whether this card's detail panel draws Overture's water (`panel_water.tsv`)."""
        return (code.value if isinstance(code, RegionCode) else str(code)) in self.panel_water

    def panel_zoom_for(self, code: RegionCode | str) -> dict[str, str] | None:
        """This card's row in `panel_zoom.tsv`, or None for every unlisted card."""
        return self.panel_zoom.get(code.value if isinstance(code, RegionCode) else str(code))

    def detail_read_box(self, code: RegionCode, spec) -> tuple[float, float, float, float]:
        """The lon/lat box a cache key reads Overture in for this card's detail panel (`render.detail_read_box`):
        framed on the land the worker hands the renderer - the drawn geometry less what another state holds -
        with the card's `panel_zoom.tsv` floor and point and, on a card `disputed_cards.tsv` lists, its claims."""
        from wif_map import render

        geometry = self.drawn_geometry(code, self.record(code).geometry)
        held = self.held_elsewhere(code) if hasattr(self, "held_elsewhere") else None
        row = self.panel_zoom_for(code) or {}
        floor_m = float(row["floor_km"]) * 1000.0 if row.get("floor_km") else None
        frame_point = parse_frame_point(row.get(PANEL_ZOOM_FRAME_POINT, ""))
        claims = None
        if code.value in (getattr(self, "disputed_cards", None) or {}):
            claims = render.panel_claims(list(self.disputed_overlays(code)))
        return render.detail_read_box(render.held_ground(geometry, held), spec, floor_m, frame_point, claims)

    def overture_base_digest(self, which: str, bbox: tuple[float, float, float, float]) -> list[list[str]]:
        """:func:`overture_base_digest` from this store's mirror, memoised for the store."""
        memo = self.__dict__.setdefault("_overture_base_digests", {})
        key = (which, tuple(float(v) for v in bbox))
        if key not in memo:
            memo[key] = overture_base_digest(which, bbox, self.overture_dir)
        return memo[key]

    def overture_coast(self, bbox: tuple[float, float, float, float]) -> list[BaseGeometry]:
        """Overture's coast in a lon/lat box. See :func:`read_overture_coast`."""
        return read_overture_coast(bbox, self.overture_dir)

    def overture_zoom_water(self, bbox: tuple[float, float, float, float]) -> gpd.GeoDataFrame:
        """The water a listed `overture` panel punches: `PANEL_ZOOM_WATER_KINDS`, rivers' own
        polygons with the rest. See :func:`read_overture_water`."""
        return read_overture_water(bbox, self.overture_dir, PANEL_ZOOM_WATER_KINDS)

    def overture_reefs(self, bbox: tuple[float, float, float, float]) -> list[BaseGeometry]:
        """Overture's reefs in a lon/lat box. See :func:`read_overture_reefs`."""
        return read_overture_reefs(bbox, self.overture_dir)

    def overture_water(self, bbox: tuple[float, float, float, float]) -> gpd.GeoDataFrame:
        """Overture's inland water polygons whose bounding box meets ``bbox`` (lon/lat), in id
        order, from the local mirror. See :func:`read_overture_water`."""
        return read_overture_water(bbox, self.overture_dir)

    # --- lakes Natural Earth omits (`added_lakes.tsv`) ------------------------

    def added_lakes_for(self, code: RegionCode | str) -> tuple[str, ...]:
        """The lakes `added_lakes.tsv` adds to this card, sorted; empty for every unlisted card."""
        value = code.value if isinstance(code, RegionCode) else str(code)
        return tuple(sorted(lake for lake, row in self.added_lakes.items() if value in row["_cards"]))

    def added_lake(self, lake: str) -> gpd.GeoDataFrame:
        """One row's lake: for each of its points, the one Overture water polygon covering it, a lake Overture holds
        twice counted once (:func:`without_twins`).

        Selected exactly as :func:`read_overture_water` selects a panel's water - by geometry and
        kind, from the pinned mirror - and then by the point, never by name. **Raises** where a
        point lies in no such polygon or in more than one: the data has moved under the row, and
        drawing whatever the point now falls in would be a guess. Two points in one polygon give
        it once. Columns `id`, `kind`, `lake`; cached for the process.
        """
        from shapely.geometry import Point

        if lake not in self._added_lake_rows:
            row = self.added_lakes[lake]
            ids, kinds, geoms, problems = [], [], [], []
            for lon, lat in row["_points"]:
                point = Point(lon, lat)
                near = self.overture_water((lon, lat, lon, lat))
                hit = without_twins(near[near.geometry.covers(point)])
                if len(hit) != 1:
                    problems.append(f"{lon:g} {lat:g} lies in {len(hit)} Overture water polygons "
                                    f"({', '.join(hit['id']) or 'none'}), not one")
                elif hit["id"].iloc[0] not in ids:
                    ids.append(hit["id"].iloc[0])
                    kinds.append(hit["kind"].iloc[0])
                    geoms.append(hit.geometry.iloc[0])
            if problems:
                raise LookupError(f"{lake} in {ADDED_LAKES_FILE}: " + "; ".join(problems)
                                  + " - the data changed under the row; re-measure it or remove the row")
            # Checked on the polygon as published, kept lightly simplified: Guri Reservoir is a
            # million vertices, and every card that lists it would project and repair them all
            # before `render.water_mask` draws it to the canvas's pixel.
            self._added_lake_rows[lake] = gpd.GeoDataFrame(
                {"id": ids, "kind": kinds, "lake": [lake] * len(ids)},
                geometry=[g.simplify(ADDED_LAKES_READ_SIMPLIFY_DEG, preserve_topology=True) for g in geoms],
                crs="EPSG:4326")
        return self._added_lake_rows[lake]

    def with_added_lakes(self, code: RegionCode | str, lakes: gpd.GeoDataFrame | None):
        """``lakes`` - Natural Earth's inland water - with the lakes `added_lakes.tsv` adds to this card.

        **An unlisted card gets ``lakes`` back as the very same object**, so it draws exactly what
        it drew before the table existed. A listed card gets Natural Earth's rows followed by the
        added polygons, numbered on after Natural Earth's index, in the order of the lakes' names;
        one object per set of lakes, so the siblings of a canvas share it. The added rows are then drawn by
        the ordinary lake rule
        (`render.water_mask`) on the main map, the detail panel and the locator alike.
        """
        names = self.added_lakes_for(code)
        if not names:
            return lakes
        key = (names, id(lakes))
        if key not in self._with_added:
            added = pd.concat([self.added_lake(n) for n in names], ignore_index=True)
            from wif_map.render import ADDED_WATER_COLUMN

            added[ADDED_WATER_COLUMN] = True          # `render.water_mask` draws these to the pixel
            if lakes is None or len(lakes) == 0:
                combined = gpd.GeoDataFrame(added, geometry="geometry", crs="EPSG:4326")
            else:
                start = int(lakes.index.max()) + 1
                added = gpd.GeoDataFrame(added, geometry="geometry", crs="EPSG:4326").to_crs(lakes.crs)
                added.index = pd.RangeIndex(start, start + len(added))
                combined = gpd.GeoDataFrame(pd.concat([lakes, added]), geometry="geometry", crs=lakes.crs)
            self._with_added[key] = combined
        return self._with_added[key]

    def _load_ne_layer(self, name: str, url: str, mirror: str | None) -> gpd.GeoDataFrame:
        """The same layer, indexed by ISO3."""
        gdf = self._load_ne_raw(name, url, mirror)
        gdf = gdf[gdf["iso3"].notna()].copy()
        # Merged units take one code here and are then unioned like any shared code below.
        merged = gdf["iso3"].isin(list(NE_MERGED_LEVEL0))
        if merged.any():
            gdf.loc[merged, "iso3"] = gdf.loc[merged, "iso3"].map(NE_MERGED_LEVEL0)
            for code, label in NE_MERGED_NAMES.items():
                at = gdf["iso3"] == code
                for column in ("ADMIN", "NAME", "NAME_EN", "NAME_LONG", "GEOUNIT", "SUBUNIT", "BRK_NAME", "FORMAL_EN"):
                    if column in gdf.columns:
                        gdf.loc[at, column] = label
                if "ADM0_A3" in gdf.columns:
                    gdf.loc[at, "ADM0_A3"] = code
        # Deterministic: if two rows claim one ISO3, the larger-area one supplies the
        # attributes - but the geometry is the union of the group, not just that row.
        # Natural Earth files Baikonur as a separate lease row carrying Kazakhstan's own
        # ISO3, and Kazakhstan's polygon has a hole where it sits, so keeping the larger
        # row alone punched a white circle in the middle of the country. Australia's
        # island territories, Brazil's islet and Clipperton are the same shape of case.
        gdf["_area"] = gdf.geometry.to_crs(EQUAL_AREA).area
        gdf = gdf.sort_values(["iso3", "_area"], ascending=[True, False])
        indexed = gdf.drop_duplicates(subset="iso3", keep="first").set_index("iso3", drop=False)

        shared = gdf[gdf.duplicated(subset="iso3", keep=False)]
        if not shared.empty:
            unioned = shared.groupby("iso3")["geometry"].apply(lambda rows: union_all(list(rows)))
            indexed.loc[unioned.index, "geometry"] = unioned
        return indexed

    def level0_codes(self) -> list[str]:
        """Every level-0 unit the tool can render, sorted.

        The countries layer alone is not the answer. It folds eleven ISO-coded
        territories into their sovereign - Svalbard into Norway, the French overseas
        departments into France, Bouvet, the Cocos and Christmas Islands, Tokelau, the
        Caribbean Netherlands - and the map-units layer splits exactly those. A world
        deck built from the countries layer was short all eleven, and nobody noticed
        because each one is small and far from anywhere.

        Derived rather than listed: a code counts if the map-units layer gives it a real
        ISO 3166-1 code that the countries layer does not already cover. That deliberately
        excludes the other map units, which carry no ISO code because they are
        subdivisions wearing a country's clothes - England, Wallonia, Iraqi Kurdistan.
        """
        covered = set(self.countries()["iso3"])
        raw = self._load_ne_raw(
            "ne_10m_admin_0_map_units", NE_MAP_UNITS_URL, NE_MAP_UNITS_MIRROR
        )
        folded = {code for code in NE_REFILED_UNITS.values() if code in set(raw["iso3"])}
        for column in ("ISO_A3_EH", "ISO_A3"):
            if column in raw.columns:
                for value in raw[column]:
                    text = _text(value)
                    if text and text not in NE_MISSING and text not in covered:
                        folded.add(text)
        # The Antarctic claims and the unclaimed land, from a layer of their own (`ANTARCTIC_SECTORS`),
        # the land drawn from one Overture polygon (`OVERTURE_LAND_UNITS`) and the de facto states
        # drawn from Natural Earth's breakaway polygons (`NE_BREAKAWAY_UNITS`), and the cards drawn from
        # Natural Earth's geography regions (`NE_GEOGRAPHY_UNITS`): pinned, like the non-ISO codes, so
        # the set does not depend on whether those layers were read.
        return sorted(covered | folded | set(ANTARCTIC_SECTORS) | set(OVERTURE_LAND_UNITS)
                      | set(NE_BREAKAWAY_UNITS) | set(NE_GEOGRAPHY_UNITS))

    def non_iso_level0(self) -> set[str]:
        """Level-0 codes that are Natural Earth's invention, not ISO 3166-1.

        A code lands here when both ISO columns are empty and the identity falls through
        to ``ADM0_A3``. Kosovo, Northern Cyprus, Somaliland and the Sovereign Base Areas
        are the ones worth having; the rest are uninhabited rocks and boundary artifacts.

        They are pinned in :data:`NON_ISO_LEVEL0` and checked, because nothing guarantees
        their stability: they are not ISO, so if Natural Earth revises one, the code
        changes, the GUID changes, and the note orphans on re-import. That is the same
        failure that made the ``~`` placeholder codes unusable, and the only defence is
        noticing.
        """
        gdf = self.countries()
        out = set()
        for row in gdf.itertuples():
            has_iso = any(
                _text(getattr(row, column, "")) not in NE_MISSING
                for column in ("ISO_A3_EH", "ISO_A3")
                if hasattr(row, column)
            )
            # A unit drawn twice keeps its sovereign's ISO column on the copy, but its own code
            # is Natural Earth's (`KAB`), so it is non-ISO like any other such code.
            if not has_iso or getattr(row, "also_own", False):
                out.add(row.iso3)
        # Refiled map units are not in the countries layer, but their codes are Natural Earth's too.
        units = set(self.map_units().index)
        refiled = {code for code in NE_REFILED_UNITS.values() if code != "UMI" and (code in units or code in gdf.index)}
        # The Antarctic claims, the unclaimed land, the Overture land units, the breakaway states and the
        # geography-region cards are minted, not Natural Earth's; non-ISO all the same.
        return (out | refiled | set(ANTARCTIC_SECTORS) | set(OVERTURE_LAND_UNITS) | set(NE_BREAKAWAY_UNITS)
                | set(NE_GEOGRAPHY_UNITS))

    def antarctic_sectors(self) -> gpd.GeoDataFrame:
        """The shares of Antarctica's land the deck draws as level-0 cards (`ANTARCTIC_SECTORS`),
        indexed by their minted code.

        One row per `ANTARCTIC_CLAIMS` entry: the one `Official` polygon of Natural Earth's claims
        layer with the entry's `sov_a3` that covers the entry's point, intersected with Antarctica's
        land (`ANTARCTICA`, as that card draws it). **Raises LookupError** where a point lies in no
        such polygon or in more than one - the layer changed under the table, and taking whatever the
        point now falls in would be a guess. Columns as the countries layer names them where a record
        reads them (`NAME_EN`, `ADMIN`, `SOVEREIGNT`, `TYPE`, `CONTINENT`), plus `claimant` (the
        sovereign's alpha-3), `featurecla` and Natural Earth's `note`. Read once per store.

        And one row per `ANTARCTIC_UNCLAIMED` entry: Antarctica's land less every `Official` claim,
        each piece under `ANTARCTIC_SLIVER_KM2` dropped as a seam (:func:`_unclaimed_land`), with no
        claimant and `ANTARCTIC_UNCLAIMED_CATEGORY` as its word. It raises too where the entry's
        point is in no piece kept.
        """
        if self._antarctic_sectors is None:
            from shapely.geometry import Point

            raw = self._read_ne_shapefile(NE_ANTARCTIC_CLAIMS, NE_ANTARCTIC_CLAIMS_URL,
                                          NE_ANTARCTIC_CLAIMS_MIRROR)
            land = make_valid(self.country_geometry(ANTARCTICA))
            continent = self._continent_of(ANTARCTICA)
            countries = self.countries()
            official = raw[raw["type"].astype("string").str.strip() == ANTARCTIC_CLAIM_TYPE]
            rows, problems = [], []
            for code, (sov, claimant, lon, lat) in sorted(ANTARCTIC_CLAIMS.items()):
                point = Point(lon, lat)
                hit = official[(official["sov_a3"].astype("string").str.strip() == sov)
                               & official.geometry.covers(point)]
                if len(hit) != 1:
                    problems.append(f"{code}: {len(hit)} {ANTARCTIC_CLAIM_TYPE} claims of {sov} "
                                    f"cover {lon:g} {lat:g}, not one")
                    continue
                row = hit.iloc[0]
                own = _polygonal(make_valid(make_valid(row.geometry).intersection(land)))
                if own is None:
                    problems.append(f"{code}: the claim of {sov} at {lon:g} {lat:g} holds no land")
                    continue
                name = _text(row.get("name")) or code
                rows.append({
                    "iso3": code, "iso2": None, "NAME_EN": name, "NAME": name, "ADMIN": name,
                    "GEOUNIT": name, "SOVEREIGNT": _text(countries.loc[claimant].get("SOVEREIGNT")),
                    "TYPE": _text(row.get("featurecla")), "CONTINENT": continent,
                    "claimant": claimant, "featurecla": _text(row.get("featurecla")),
                    "note": _text(row.get("note")), "also_own": False, "geometry": own,
                })
            unclaimed = _unclaimed_land(land, official.geometry, raw.crs)
            for code, (name, lon, lat) in sorted(ANTARCTIC_UNCLAIMED.items()):
                if unclaimed is None or not unclaimed.covers(Point(lon, lat)):
                    problems.append(f"{code}: no land outside every {ANTARCTIC_CLAIM_TYPE} claim "
                                    f"holds {lon:g} {lat:g}")
                    continue
                rows.append({
                    "iso3": code, "iso2": None, "NAME_EN": name, "NAME": name, "ADMIN": name,
                    "GEOUNIT": name, "SOVEREIGNT": "", "TYPE": ANTARCTIC_UNCLAIMED_CATEGORY,
                    "CONTINENT": continent, "claimant": "", "featurecla": ANTARCTIC_UNCLAIMED_CATEGORY,
                    "note": "", "also_own": False, "geometry": unclaimed,
                })
            if problems:
                raise LookupError(f"{NE_ANTARCTIC_CLAIMS} no longer matches ANTARCTIC_CLAIMS or "
                                  "ANTARCTIC_UNCLAIMED: "
                                  + "; ".join(problems))
            frame = gpd.GeoDataFrame(rows, geometry="geometry", crs=raw.crs)
            self._antarctic_sectors = frame.set_index("iso3", drop=False)
        return self._antarctic_sectors

    def antarctic_overture_land(self) -> dict[str, BaseGeometry]:
        """``code -> land`` for each claim `ANTARCTIC_OVERTURE_LAND` lists: its Overture `base` polygon,
        read by id from the pinned local mirror (:func:`read_overture_land`).

        **Raises LookupError** where the id is absent, the row is not a polygon, it does not cover the
        entry's guard point, or it does not overlap the claim's land as Natural Earth draws it
        (`antarctic_sectors`) - the data moved under the row. Read once per store, and only for a
        listed card: no other claim card reads the mirror."""
        if self._antarctic_overture is None:
            from shapely.geometry import Point

            found = read_overture_land(dict(ANTARCTIC_OVERTURE_LAND), self.overture_dir)
            sectors = self.antarctic_sectors()
            out, problems = {}, []
            for code, (row_id, lon, lat) in sorted(ANTARCTIC_OVERTURE_LAND.items()):
                hit = found.get(code)
                if hit is None:
                    problems.append(f"{code}: no Overture base land row with id {row_id}")
                    continue
                geometry = hit[2]
                if geometry.geom_type not in ("Polygon", "MultiPolygon") or geometry.is_empty:
                    problems.append(f"{code}: Overture row {row_id} is a {geometry.geom_type}, not land")
                elif not geometry.covers(Point(lon, lat)):
                    problems.append(f"{code}: Overture row {row_id} no longer covers {lon:g} {lat:g}")
                elif code not in sectors.index or not geometry.intersects(sectors.loc[code].geometry):
                    problems.append(f"{code}: Overture row {row_id} does not overlap the claim's land")
                else:
                    out[code] = make_valid(geometry)
            if problems:
                raise LookupError("the Overture base land mirror no longer matches ANTARCTIC_OVERTURE_LAND: "
                                  + "; ".join(problems))
            self._antarctic_overture = out
        return self._antarctic_overture

    def overture_card_land(self) -> dict[str, BaseGeometry]:
        """``code -> land`` for each card `OVERTURE_CARD_LAND` lists: its Overture `base` polygons, read by
        id from the pinned local mirror (:func:`read_overture_land`) and unioned.

        **Raises LookupError** where an id is absent, a row is not a polygon or does not cover its guard
        point - the data moved under the row. Read once per store, and only for a listed card."""
        if self._overture_card_land is None:
            from shapely.geometry import Point

            wanted = {f"{code}#{n}": entry for code, entries in OVERTURE_CARD_LAND.items()
                      for n, entry in enumerate(entries)}
            found = read_overture_land(wanted, self.overture_dir)
            out, problems = {}, []
            for code, entries in sorted(OVERTURE_CARD_LAND.items()):
                parts = []
                for n, (row_id, lon, lat) in enumerate(entries):
                    hit = found.get(f"{code}#{n}")
                    if hit is None:
                        problems.append(f"{code}: no Overture base land row with id {row_id}")
                        continue
                    geometry = hit[2]
                    if geometry.geom_type not in ("Polygon", "MultiPolygon") or geometry.is_empty:
                        problems.append(f"{code}: Overture row {row_id} is a {geometry.geom_type}, not land")
                    elif not geometry.covers(Point(lon, lat)):
                        problems.append(f"{code}: Overture row {row_id} no longer covers {lon:g} {lat:g}")
                    else:
                        parts.append(make_valid(geometry))
                if parts:
                    out[code] = make_valid(union_all(parts))
            if problems:
                raise LookupError("the Overture base land mirror no longer matches OVERTURE_CARD_LAND: "
                                  + "; ".join(problems))
            self._overture_card_land = out
        return self._overture_card_land

    def overture_land_units(self) -> gpd.GeoDataFrame:
        """The level-0 cards drawn from one Overture `base` land polygon (`OVERTURE_LAND_UNITS`),
        indexed by their minted code.

        One row per entry: the polygon with the entry's id, read from the pinned local mirror
        (:func:`read_overture_land`). **Raises** where the id is absent, the row is not a polygon, or
        it does not cover the entry's guard point - the data moved under the row, and drawing
        whatever is there now would be a guess. Columns as the countries layer names them where a
        record reads them (`NAME_EN` - Overture's own name for the polygon, the derived `placeEng` -
        `ADMIN`, `SOVEREIGNT`, `TYPE`, `CONTINENT`, the sovereign's), plus `sovereign` (its card's
        code), `featurecla` (Overture's `class`, the dataset's word for the unit) and `overture_id`.
        Read once per store.
        """
        if self._overture_land is None:
            from shapely.geometry import Point

            found = read_overture_land(
                {code: (row_id, lon, lat) for code, (row_id, _sov, lon, lat) in OVERTURE_LAND_UNITS.items()},
                self.overture_dir)
            countries = self.countries()
            rows, problems = [], []
            for code, (row_id, sovereign, lon, lat) in sorted(OVERTURE_LAND_UNITS.items()):
                hit = found.get(code)
                if hit is None:
                    problems.append(f"{code}: no Overture base land row with id {row_id}")
                    continue
                name, klass, geometry = hit
                if geometry.geom_type not in ("Polygon", "MultiPolygon") or geometry.is_empty:
                    problems.append(f"{code}: Overture row {row_id} is a {geometry.geom_type}, not land")
                    continue
                if not geometry.covers(Point(lon, lat)):
                    problems.append(f"{code}: Overture row {row_id} no longer covers {lon:g} {lat:g}")
                    continue
                if sovereign not in countries.index:
                    problems.append(f"{code}: its sovereign {sovereign} is not in the countries layer")
                    continue
                parent = countries.loc[sovereign]
                rows.append({
                    "iso3": code, "iso2": None, "NAME_EN": name or code, "NAME": name or code,
                    "ADMIN": name or code, "GEOUNIT": name or code,
                    "SOVEREIGNT": _text(parent.get("SOVEREIGNT")) or _text(parent.get("ADMIN")),
                    "TYPE": klass, "CONTINENT": _text(parent.get("CONTINENT")), "sovereign": sovereign,
                    "featurecla": klass, "overture_id": row_id, "also_own": False,
                    "geometry": make_valid(geometry),
                })
            if problems:
                raise LookupError("the Overture base land mirror no longer matches OVERTURE_LAND_UNITS: "
                                  + "; ".join(problems))
            frame = gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:4326")
            self._overture_land = frame.set_index("iso3", drop=False)
        return self._overture_land

    def breakaway_units(self) -> gpd.GeoDataFrame:
        """The de facto states drawn from Natural Earth's breakaway polygons (`NE_BREAKAWAY_UNITS`),
        indexed by their minted code.

        One row per entry: the one polygon of `NE_DISPUTED_AREAS` whose `BRK_A3` is the entry's and
        which covers the entry's point. **Raises LookupError** where no such polygon or more than one
        does, or where the recognised card it is drawn over is not in the countries layer - the
        layer changed under the table, and drawing whatever the point now falls in would be a guess.
        Columns as the countries layer names them where a record reads them (`NAME_EN` - the layer's
        `FORMAL_EN` where it gives one, so `B28` reads as the Republic and not as the territory,
        else its `NAME_EN` - `TYPE`, `CONTINENT`), plus `brk_a3`, `drawn_over` (the recognised
        card) and Natural Earth's `NOTE_BRK`. Read once per store.
        """
        if self._breakaway is None:
            from shapely.geometry import Point

            raw = self._read_ne_shapefile(NE_DISPUTED_AREAS, NE_DISPUTED_AREAS_URL,
                                          NE_DISPUTED_AREAS_MIRROR)
            countries = self.countries()
            brk = raw["BRK_A3"].astype("string").str.strip()
            rows, problems = [], []
            for code, (brk_a3, over, lon, lat) in sorted(NE_BREAKAWAY_UNITS.items()):
                hit = raw[(brk == brk_a3) & raw.geometry.covers(Point(lon, lat))]
                if len(hit) != 1:
                    problems.append(f"{code}: {len(hit)} polygons with BRK_A3 {brk_a3} cover "
                                    f"{lon:g} {lat:g}, not one")
                    continue
                if over not in countries.index:
                    problems.append(f"{code}: the card it is drawn over, {over}, is not in the "
                                    "countries layer")
                    continue
                row = hit.iloc[0]
                name = _text(row.get("FORMAL_EN")) or _text(row.get("NAME_EN")) or code
                rows.append({
                    "iso3": code, "iso2": None, "NAME_EN": name, "NAME": name, "ADMIN": name,
                    "GEOUNIT": name, "SOVEREIGNT": "", "TYPE": _text(row.get("TYPE")),
                    "CONTINENT": _text(row.get("CONTINENT")), "brk_a3": brk_a3, "drawn_over": over,
                    "featurecla": _text(row.get("featurecla")), "note": _text(row.get("NOTE_BRK")),
                    "also_own": False, "geometry": make_valid(row.geometry),
                })
            if problems:
                raise LookupError(f"{NE_DISPUTED_AREAS} no longer matches NE_BREAKAWAY_UNITS: "
                                  + "; ".join(problems))
            frame = gpd.GeoDataFrame(rows, geometry="geometry", crs=raw.crs)
            self._breakaway = frame.set_index("iso3", drop=False)
        return self._breakaway

    def geography_units(self) -> gpd.GeoDataFrame:
        """The cards drawn from one polygon of Natural Earth's geography regions (`NE_GEOGRAPHY_UNITS`),
        indexed by their minted code.

        One row per entry: the one polygon of `NE_GEOGRAPHY_REGIONS` whose `NE_ID` and `WIKIDATAID` are the
        entry's and which covers the entry's point. **Raises LookupError** where none or more than one does -
        the layer changed under the table. Columns as the countries layer names them where a record reads
        them (`NAME_EN`, the derived `placeEng`; `CONTINENT`, the layer's `REGION`), plus `ne_id`,
        `wikidata` and `featurecla` (the layer's `FEATURECLA`, the dataset's word for the unit). Read once
        per store.
        """
        if self._geography_units is None:
            from shapely.geometry import Point

            raw = self._read_ne_shapefile(NE_GEOGRAPHY_REGIONS, NE_GEOGRAPHY_REGIONS_URL,
                                          NE_GEOGRAPHY_REGIONS_MIRROR)
            ne_id = pd.to_numeric(raw["NE_ID"], errors="coerce")
            item = raw["WIKIDATAID"].astype("string").str.strip()
            rows, problems = [], []
            for code, (want_id, want_item, lon, lat) in sorted(NE_GEOGRAPHY_UNITS.items()):
                hit = raw[(ne_id == want_id) & (item == want_item) & raw.geometry.covers(Point(lon, lat))]
                if len(hit) != 1:
                    problems.append(f"{code}: {len(hit)} polygons with NE_ID {want_id} and WIKIDATAID "
                                    f"{want_item} cover {lon:g} {lat:g}, not one")
                    continue
                row = hit.iloc[0]
                name = _text(row.get("NAME_EN")) or _text(row.get("NAME")) or code
                rows.append({
                    "iso3": code, "iso2": None, "NAME_EN": name, "NAME": name, "ADMIN": name,
                    "GEOUNIT": name, "SOVEREIGNT": "", "TYPE": "", "CONTINENT": _text(row.get("REGION")),
                    "ne_id": int(want_id), "wikidata": want_item,
                    "featurecla": _text(row.get("FEATURECLA")), "also_own": False,
                    "geometry": make_valid(row.geometry),
                })
            if problems:
                raise LookupError(f"{NE_GEOGRAPHY_REGIONS} no longer matches NE_GEOGRAPHY_UNITS: "
                                  + "; ".join(problems))
            frame = gpd.GeoDataFrame(rows, geometry="geometry", crs=raw.crs)
            self._geography_units = frame.set_index("iso3", drop=False)
        return self._geography_units

    def unit_geometry(self, unit_code: str) -> BaseGeometry:
        """One Natural Earth map unit by its SU_A3 code.

        Deliberately not the ISO3 index: Jan Mayen shares Norway's ISO code and loses the
        de-duplication to the mainland, so it is only reachable by unit code.
        """
        if self._map_units_raw is None:
            self._map_units_raw = self._load_ne_raw(
                "ne_10m_admin_0_map_units", NE_MAP_UNITS_URL, NE_MAP_UNITS_MIRROR
            )
        raw = self._map_units_raw
        for column in ("SU_A3", "GU_A3"):
            if column not in raw.columns:
                continue
            rows = raw[raw[column].astype("string").str.strip() == unit_code]
            if not rows.empty:
                return rows.geometry.make_valid().union_all()
        raise LookupError(f"no Natural Earth map unit with code {unit_code!r}")

    def countries(self) -> gpd.GeoDataFrame:
        """World countries, indexed by ISO3. Downloaded once, then cached.

        Natural Earth's rows, those `neighbour_outlines.tsv` lists drawn from their own card's outline
        (`src/neighbouroutlines.py`), and Antarctica's with its ice shelves (`NE_ICE_SHELVES`, ruled 2026-10-13): the
        land every card draws for it. The layer before the shelves is `countries_as_published`.

        A map being drawn that asks for it reads the whole of it (`worldreads.whole`), unless the read is written down."""
        from . import worldreads

        worldreads.whole("countries")
        if self._countries is None:
            published = self._with_neighbour_outlines(self.natural_earth_rows())
            self._countries_published = published
            self._countries = self._with_ice_shelves(published)
        return self._countries

    def countries_as_published(self) -> gpd.GeoDataFrame:
        """The countries layer as assembled, the rows `neighbour_outlines.tsv` lists in place, before Antarctica's ice
        shelves are joined to its row: what the world component of every map's cache key hashes
        (`datastamp.countries_digest`), the shelves being keyed on the cards that draw them."""
        countries = self.countries()
        return self._countries_published if self._countries_published is not None else countries

    def natural_earth_rows(self) -> gpd.GeoDataFrame:
        """The countries layer as `_load_ne_layer` assembles it: every row Natural Earth's own."""
        if self._natural_earth_rows is None:
            self._natural_earth_rows = self._load_ne_layer(
                "ne_10m_admin_0_countries", NE_COUNTRIES_URL, NE_COUNTRIES_MIRROR)
        return self._natural_earth_rows

    def neighbour_reader(self, iso3: str):
        """``outline_for(neighbour, stage)`` for `level0.gap_fills`: a neighbour as the dataset of the card ``iso3``
        draws it (stage 0), then as GADM does (stage 1); None where that dataset does not draw it."""
        from . import level0 as level0_mod

        source = self.level0.source(iso3)
        try:
            alpha2 = self.alpha3_to_alpha2()
        except (FileNotFoundError, LookupError, RuntimeError):
            alpha2 = {}

        def outline_for(neighbour: str, stage: int):
            if stage == 0:
                return self._level0_outline(
                    source, level0_mod.neighbour_key(source, neighbour, alpha2.get(neighbour, "")))
            if source == "gadm":
                return None
            return self._level0_outline("gadm", level0_mod.neighbour_key("gadm", neighbour))

        return outline_for

    def _with_neighbour_outlines(self, rows: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
        """``rows``, Natural Earth's, with each row `neighbour_outlines.tsv` lists drawn from its own card's outline."""
        if not self.neighbour_outlines:
            return rows
        from . import neighbouroutlines

        # What reads the layer while a listed outline is assembled reads Natural Earth's rows.
        self._countries = self._countries_published = rows
        try:
            out = rows
            for iso3, row in sorted(self.neighbour_outlines.items()):
                out = neighbouroutlines.replaced(out, iso3, self.country_geometry(iso3),
                                                 neighbouroutlines.points(row["border_parts"]), self.neighbour_reader(iso3))
        finally:
            self._countries = self._countries_published = None
        return out

    def ice_shelves(self) -> BaseGeometry | None:
        """Antarctica's ice shelves alone, in lon/lat - the part of its row `countries` joined - for
        `render` to tint (`render.SHELF_TINT`); None where the layer has no Antarctica."""
        self.countries()
        return self._ice_shelves

    def _with_ice_shelves(self, published: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
        """``published`` with Natural Earth's ice shelves joined to Antarctica's row (`iceshelf.join_shelves`:
        the Ross Ice Shelf re-cut at 180 degrees, the hairline gaps closed); the same frame where it holds
        no Antarctica. The shelves layer is read like every Natural Earth layer, so a store that may not
        download raises where it is missing - never an Antarctica silently drawn without them."""
        if ANTARCTICA not in published.index:
            return published
        from . import iceshelf

        shelves = self._read_ne_shapefile(NE_ICE_SHELVES, NE_ICE_SHELVES_URL, NE_ICE_SHELVES_MIRROR)
        shelves = shelves[shelves.geometry.notna() & ~shelves.geometry.is_empty]
        joined = iceshelf.join_shelves(published.loc[ANTARCTICA].geometry, list(shelves.geometry))
        out = published.copy()
        out.loc[ANTARCTICA, "geometry"] = joined.land
        self._ice_shelves = joined.shelves
        self.ice_shelf_join = joined
        return out

    def map_units(self) -> gpd.GeoDataFrame:
        """Dependencies the countries layer folds into their sovereign. Fetched only when
        a code actually needs it, since most runs never touch one."""
        if self._map_units is None:
            self._map_units = self._load_ne_layer(
                "ne_10m_admin_0_map_units", NE_MAP_UNITS_URL, NE_MAP_UNITS_MIRROR
            )
        return self._map_units

    def sovereign_code(self, sovereign_name: str) -> str:
        """ISO3 of a sovereign state, by name. Empty when it cannot be resolved.

        Resolved by name rather than by column, because neither column works for both
        layers: map units carry the sovereign's ISO3 in ADM0_A3, while the countries
        layer puts the unit's own code there and uses Natural Earth's own sovereignty
        codes (``DN1``, ``GB1``) in SOV_A3, which are not ISO 3166 at all.
        """
        if not sovereign_name:
            return ""
        if self._sovereign_index is None:
            gdf = self.countries()
            index: dict[str, str] = {}
            for row in gdf.itertuples():
                name = _text(getattr(row, "SOVEREIGNT", ""))
                own = _text(getattr(row, "ADMIN", "")) or _text(getattr(row, "NAME_EN", ""))
                # Only a state's own row may define its code; a dependency's row names
                # its sovereign too, and would otherwise claim the mapping.
                if name and name == own:
                    index.setdefault(name, row.iso3)
            self._sovereign_index = index
        return self._sovereign_index.get(sovereign_name, "")

    def _country_row(self, iso3: str):
        """Countries layer first, then map units. Raises LookupError if neither has it."""
        countries = self.countries()
        if iso3 in countries.index:
            if iso3 in OVERTURE_CARD_LAND:
                # Its land from Overture (`OVERTURE_CARD_LAND`); every other column Natural Earth's.
                row = countries.loc[iso3].copy()
                row["geometry"] = self.overture_card_land()[iso3]
                return row
            return countries.loc[iso3]
        units = self.map_units()
        if iso3 in units.index:
            return units.loc[iso3]
        # An Antarctic claim, or the unclaimed land: its own card only. It is in neither layer above,
        # so no card's world (`context`) and no country-layer reader sees it, and Antarctica stays one
        # landmass there.
        if iso3 in ANTARCTIC_SECTORS:
            row = self.antarctic_sectors().loc[iso3]
            if iso3 in ANTARCTIC_OVERTURE_LAND:
                # Its land from Overture (`ANTARCTIC_OVERTURE_LAND`); every other column the claim's.
                row = row.copy()
                row["geometry"] = self.antarctic_overture_land()[iso3]
            return row
        # Land drawn from one Overture polygon (`OVERTURE_LAND_UNITS`): its own card only, likewise.
        if iso3 in OVERTURE_LAND_UNITS:
            return self.overture_land_units().loc[iso3]
        # A de facto state drawn from Natural Earth's breakaway polygons (`NE_BREAKAWAY_UNITS`): its
        # own card only, likewise - the recognised state stays whole in every card's world.
        if iso3 in NE_BREAKAWAY_UNITS:
            return self.breakaway_units().loc[iso3]
        # A card drawn from Natural Earth's geography regions (`NE_GEOGRAPHY_UNITS`): its own card only.
        if iso3 in NE_GEOGRAPHY_UNITS:
            return self.geography_units().loc[iso3]
        raise LookupError(f"no country boundary for {iso3}")

    def alpha3_to_alpha2(self) -> dict[str, str]:
        """The reverse table, for reading a source that writes codes in its own shape."""
        return {v: k for k, v in self.alpha2_to_alpha3().items()}

    def alpha2_to_alpha3(self) -> dict[str, str]:
        """Built from the dataset, so the accepted set is what we can actually render. Memoised per store on the
        countries frame it was built from (a copy returned each time): a world plan asked for it 1,236 times, about
        0.1 s each (measured 2026-11-03). Of the countries it reads the codes, no outline (`worldreads.excused`)."""
        from . import worldreads

        with worldreads.excused():
            gdf = self.countries()
        memo = self.__dict__.get("_alpha2_table")
        if memo is not None and memo[0] is gdf:
            return dict(memo[1])
        table = {
            row.iso2: row.iso3
            for row in gdf.itertuples()
            if isinstance(row.iso2, str) and row.iso2 not in NE_MISSING
        }
        # Namibia's alpha-2 is `NA`, which Natural Earth also writes for "not applicable" and
        # NE_MISSING therefore reads as absent - so NAM had no alpha-2 at all, and the day its
        # regions arrived (as `NA-ER` ...) every one failed to parse. The register holds it; a
        # country the layer has but whose alpha-2 was lost this way takes the register's.
        import pycountry

        for iso3 in gdf.index:
            if iso3 in table.values():
                continue
            found = pycountry.countries.get(alpha_3=str(iso3))
            if found and found.alpha_2 not in table:
                table[found.alpha_2] = str(iso3)
        # The territories the countries layer folds into their sovereign and the map-units layer
        # splits (`level0_codes`) are cards too, and a subdivision of one keyed on ISO 3166-2's
        # shape carries the territory's own alpha-2: French Guiana's arrondissements, drawn from
        # Overture since 2026-10-03, are `GF-1` ... `GF-3`, which no entry of the layer reaches.
        # The register gives the alpha-2, as for Namibia above.
        # Memoised per store: the map-units layer is read once, where the table is asked for once
        # per code by some callers.
        level0 = self.__dict__.get("_level0_for_alpha2")
        if level0 is None:
            try:
                level0 = self.level0_codes()
            except (FileNotFoundError, LookupError, RuntimeError, OSError):
                level0 = []
            self.__dict__["_level0_for_alpha2"] = level0
        for iso3 in level0:
            if iso3 in table.values():
                continue
            found = pycountry.countries.get(alpha_3=str(iso3))
            if found and found.alpha_2 not in table:
                table[found.alpha_2] = str(iso3)
        self.__dict__["_alpha2_table"] = (gdf, dict(table))
        return table

    # --- GADM -------------------------------------------------------------

    def admin1_ne(self, iso3: str) -> gpd.GeoDataFrame:
        """Natural Earth's first-level subdivisions of one country, by ISO 3166-2."""
        if self._admin1_ne is None:
            gdf = self._read_ne_shapefile(
                "ne_10m_admin_1_states_provinces", NE_ADMIN1_URL, NE_ADMIN1_MIRROR
            )
            codes = gdf[ISO3166_2_COLUMN].astype("string").str.strip().str.upper()
            # Greece's Attica arrives as `GR-A1`, which Natural Earth invented; the
            # register has `GR-I`. Rewritten before anything keys on it, so no stale code
            # reaches a RegionCode - the code is the GUID's only input.
            codes = codes.map(iso3166_2.current, na_action="ignore")
            gdf = gdf[codes.str.match(r"^[A-Z]{2}-\S+$", na=False)].copy()
            gdf[ISO3166_2_COLUMN] = codes
            # Natural Earth invents a code where ISO 3166-2 has none, marking it with a
            # trailing "~": 189 rows across 63 countries. All of them are dropped.
            #
            # This used to drop only the seven that also have no name - Mexico's is why
            # `MEX --level 1` failed validation despite the policy file saying 32 states.
            # Keeping the named ones was wrong twice over. An invented code is not
            # identity: note GUIDs come from the code, so if ISO later assigns a real one
            # the re-import duplicates the note instead of updating it, which is the
            # failure this whole project is built to avoid. And the rows themselves were
            # not the tier they sat in - only two ever reached output, and both were
            # wrong on the merits: CN-X01~ put the disputed Paracel Islands among China's
            # 31 provinces as a 32nd, and AZ-X01~ added the 7 km2 town of Susa beside
            # AZ-SUS, the 357 km2 rayon of the same name, so one country asked twice.
            #
            # Most such rows are places ISO does not subdivide at all (Kosovo's 30
            # districts, Hong Kong's 18, Aland's 11 municipalities) or a territory
            # standing in as its own subdivision (Monaco, Gibraltar, Jersey). Those
            # belong at level 0 or not at all, never here.
            gdf = gdf[~gdf[ISO3166_2_COLUMN].map(is_placeholder_code)]
            # Natural Earth repeats a code where one unit arrives as several rows: 60
            # codes across 24 countries, PH-MNL seventeen times for Metro Manila's
            # cities. Indexing without dissolving gives a duplicated index, and looking
            # a code up then returns a frame - which reached shapely as a
            # FeatureCollection and killed the run mid-render, having validated cleanly.
            #
            # **The dissolve is recorded, because it can rebuild a unit that no longer
            # exists.** Madagascar's 22 rows are the current regions, each stamped with the
            # code of the province it was carved from, so dissolving them reconstructed the
            # six provinces abolished in 2009 - and the agreement report then read Natural
            # Earth as *confirming* the deck's stale six, hiding the staleness the report
            # exists to find. The union is still right for Metro Manila's seventeen
            # `PH-MNL` cities, which really are one ISO unit; what was wrong was doing it
            # silently. `_ne_dissolved` says which codes were built this way, and
            # `agreement.dissolve_suspects` flags the countries where that union is the only
            # thing confirming the deck.
            counts = gdf.groupby(ISO3166_2_COLUMN)[ISO3166_2_COLUMN].size()
            merged = counts[counts > 1]
            if len(merged):
                by_code = gdf.set_index(ISO3166_2_COLUMN)
                self._ne_dissolved = {
                    str(code): (str(by_code.loc[code, "adm0_a3"].iloc[0]), int(rows))
                    for code, rows in merged.items()
                }
                gdf = gdf.dissolve(by=ISO3166_2_COLUMN, as_index=False, sort=True)
            self._admin1_ne = gdf.set_index(ISO3166_2_COLUMN, drop=False)
        gdf = self._admin1_ne
        return gdf[gdf["adm0_a3"] == iso3]

    def capital_points(self, level: int) -> gpd.GeoDataFrame:
        """Natural Earth's capitals for one level, as points, with a ``capital`` column.

        Points rather than names on purpose: a capital is checkable by whether it lies
        inside the region claiming it, and that survives transliteration where a string
        comparison does not.
        """
        if self._populated is None:
            self._populated = self._read_ne_shapefile(
                "ne_10m_populated_places", NE_POPULATED_URL, NE_POPULATED_MIRROR
            )
        frame = self._populated
        wanted = {c.lower() for c in NE_CAPITAL_CLASSES[level]}
        keep = frame["FEATURECLA"].astype(str).str.strip().str.lower().isin(wanted)
        frame = frame[keep & frame.geometry.notna()]
        return gpd.GeoDataFrame(
            {"capital": frame["NAME"].astype(str).values},
            geometry=frame.geometry.values,
            crs=frame.crs,
        ).reset_index(drop=True)

    def admin1_ne_all(self) -> gpd.GeoDataFrame:
        """Every Natural Earth first-level unit, cleaned the same way as one country's.

        The crosswalk needs the whole table at once - it asks which unit a *foreign*
        polygon lands in, and constraining that to one country in advance would hide the
        answer worth having, which is when a unit lands somewhere it should not.

        Goes through :meth:`admin1_ne` rather than reading the shapefile again so both
        callers see the same rows: invented ``~`` codes dropped, repeated codes dissolved.
        Reading the file directly would quietly reinstate 189 placeholder codes.
        """
        self.admin1_ne("")           # warms and cleans the table; the filter matches nothing
        return self._admin1_ne if self._admin1_ne is not None else gpd.GeoDataFrame()

    def subdivision_source(self, iso3: str) -> str:
        return self.subdivision_sources.get(iso3, self.subdivision_default)

    def apart_source(self, code: RegionCode) -> str | None:
        """The dataset a first-level card is drawn from apart from its country's first level, among that dataset's
        units: `defunct_drawn_by` for a unit `defunct.tsv` lists, `TIER_UNITS`' for a second tier on the level,
        `secondlevel.SOURCE` for a second-level card (`second_level_units.tsv`); None for every other card."""
        if code.level is not Level.ADM1:
            return None
        from . import secondlevel

        if secondlevel.is_unit(code):
            return secondlevel.SOURCE
        return self.defunct.get(code.value) or TIER_UNITS.get(code.value)

    def drawn_by(self, code: RegionCode) -> str:
        """The dataset a subdivision card is drawn from: `apart_source` for a defunct unit or a second tier's card,
        else its country's subdivision source."""
        return self.apart_source(code) or self.subdivision_source(code.country)

    def _gadm_iso_card(self, value: str) -> bool:
        """An ISO-shaped card code GADM's frame holds: a unit carved out of GADM's ground (`GADM_CARVED`), several of
        its units taken as one (`GADM_JOINED`), or a GADM unit `gadm_iso.tsv` keys on its ISO 3166-2 code (ruled
        2026-10-21 by Jens Nordmark (@nordmarj)). Every place that told a GADM card from an ISO-keyed one by the code's shape asks this instead."""
        from . import gadmiso

        return value in GADM_CARVED or value in GADM_JOINED or gadmiso.is_rekeyed(value)

    def defunct_codes(self, iso3: str) -> list[RegionCode]:
        """The units `defunct.tsv` lists for a country, in table order: rendered from the dataset
        that still draws them (`drawn_by`), never packaged (`defunct.for_package`)."""
        return [RegionCode(value=value, level=Level.ADM1, country=iso3)
                for value in self.defunct if self._country_of(value) == iso3]

    def _iso_readers(self) -> dict:
        """The readers of the ISO 3166-2-keyed first-level sources, by their name in `subdivision_sources.toml`."""
        return {"gb": self.admin1_gb, "gb2": self.admin1_gb2, "ne": self.admin1_ne, "ovt": self.admin1_ovt,
                "ovt2": self.admin1_ovt2,
                "cod": self.admin1_cod, "wb": self.admin1_wb}

    def _source_frame(self, iso3: str, source: str) -> gpd.GeoDataFrame:
        """A country's first level as one named dataset draws it, whatever the country uses."""
        from . import secondlevel

        if source == secondlevel.SOURCE:
            return self.second_level_frame(iso3)
        if source == "union":
            return self.union_frame(iso3)
        if source == "ovt-division":
            return self.division_frame(iso3)
        if source == "ne-disputed":
            return self.claim_frame(iso3)
        if source in JOINED_SOURCES:
            return self.joined_frame(iso3)
        readers = self._iso_readers()
        return readers[source](iso3) if source in readers else self.adm1_cards(iso3)

    def union_frame(self, iso3: str) -> gpd.GeoDataFrame:
        """A country's other-area cards drawn as unions of listed cards (`TIER_UNIONS`), indexed by card code,
        `GID_1` the card code too: each other's siblings, so none of the member cards is drawn on them; and one row
        more, ``<ISO3>-rest`` (`UNION_REST_SUFFIX`), the country's outline less those cards, a sibling row that is no
        card. The rest of the country is land no card holds, drawn as a sibling: left to the parent's gap it would
        meet the renderer's backfill test, which drops a wide gap piece touching the sea as a coarser coastline (the
        Kurdistan Region's card, 2026-12-18: the rest of Iraq, at the Gulf, was drawn as water)."""
        cache = self.__dict__.setdefault("_union_frames", {})
        if iso3 not in cache:
            codes = sorted(c for c in TIER_UNIONS if self._country_of(c) == iso3)
            if not codes:
                raise LookupError(f"{iso3} has no card drawn as a union of cards (TIER_UNIONS)")
            cache[iso3] = self._frame_with_rest(
                iso3, [self._union_record(RegionCode(value=c, level=Level.ADM1, country=iso3)) for c in codes])
        return cache[iso3]

    def _frame_with_rest(self, iso3: str, records: list[RegionRecord]) -> gpd.GeoDataFrame:
        """The cards of ``records`` and the rest of their country's outline as a sibling row that is no card."""
        rows, names, geoms = [r.code.value for r in records], [r.name_en for r in records], [r.geometry for r in records]
        parent = self.country_geometry(iso3)
        if parent is not None and not parent.is_empty:
            rest = make_valid(parent).difference(union_all([make_valid(g) for g in geoms]))
            if not rest.is_empty:
                rows.append(iso3 + UNION_REST_SUFFIX)
                names.append("")
                geoms.append(rest)
        return gpd.GeoDataFrame({"GID_1": rows, "name_en": names}, geometry=geoms, crs="EPSG:4326",
                                index=pd.Index(rows, name="code"))

    def division_frame(self, iso3: str) -> gpd.GeoDataFrame:
        """A country's other-area cards drawn as Overture divisions (`TIER_DIVISIONS`), with the rest of the country as
        `union_frame` has it: none of the country's subdivisions is drawn on them."""
        cache = self.__dict__.setdefault("_division_frames", {})
        if iso3 not in cache:
            codes = sorted(c for c in TIER_DIVISIONS if self._country_of(c) == iso3)
            if not codes:
                raise LookupError(f"{iso3} has no card drawn as an Overture division (TIER_DIVISIONS)")
            cache[iso3] = self._frame_with_rest(
                iso3, [self._division_record(RegionCode(value=c, level=Level.ADM1, country=iso3)) for c in codes])
        return cache[iso3]

    def claim_frame(self, iso3: str) -> gpd.GeoDataFrame:
        """A country's other-area cards that are claims (`TIER_CLAIMS`), with the rest of the country as `union_frame`
        has it: none of the country's subdivisions is drawn on them."""
        cache = self.__dict__.setdefault("_claim_frames", {})
        if iso3 not in cache:
            codes = sorted(c for c in TIER_CLAIMS if self._country_of(c) == iso3)
            if not codes:
                raise LookupError(f"{iso3} has no card drawn as a disputed area (TIER_CLAIMS)")
            cache[iso3] = self._frame_with_rest(
                iso3, [self._disputed_area_record(RegionCode(value=c, level=Level.ADM1, country=iso3)) for c in codes])
        return cache[iso3]

    def joined_frame(self, iso3: str) -> gpd.GeoDataFrame:
        """A country's other-area cards that are one dataset's units taken as one (`TIER_JOINED`), indexed by card code,
        `GID_1` the card code too: each other's siblings, no line between the units of one card; and one row more,
        ``<ISO3>-rest``, the ground no such card holds, a sibling row that is no card. The rest is the same dataset's,
        not the country's outline less the cards: two datasets' coasts would leave a grey sliver along every shore.
        Where every listed unit is of one level that covers the country (`joined_level`), it is that level's other
        units, one that is a second-level card as that card draws it (`drawn_geometry`); else the country's first
        level as that dataset draws it, less the cards (`_joined_by_id`).
        **Raises LookupError** where the cards name units of two datasets, whose borders would cross, where a listed unit
        is missing from the dataset, where two cards hold the same ground, or where a card's ground no longer covers its
        point (the units were renumbered or redrawn), every such row at once; and where the rest of the country would be
        a first level another dataset draws."""
        from shapely.geometry import Point

        from . import secondlevel

        cache = self.__dict__.setdefault("_joined_frames", {})
        if iso3 in cache:
            return cache[iso3]
        dataset, level = self.joined_level(iso3)
        listed = self._joined_cards(iso3)
        units_of = (secondlevel.dataset_frame(self, iso3, dataset, level) if level is not None
                    else self._joined_by_id(iso3, dataset, [u for entry in listed.values() for u in entry[2]]))
        where = dataset if level is None else f"{dataset} level {level}"
        problems, grounds = [], {}
        for code, (_name, _category, units, lon, lat) in listed.items():
            lost = [unit for unit in units if unit not in units_of.index]
            if lost:
                problems.append(f"{code}: {where} has no unit {', '.join(lost)}")
                continue
            ground = make_valid(union_all([make_valid(g) for g in units_of.loc[list(units)].geometry]))
            if not ground.covers(Point(lon, lat)):
                problems.append(f"{code}: its units no longer cover its point {lon:g} {lat:g}")
            if level is None:            # units of several levels may lie in one another
                problems += [f"{code} and {other} hold the same ground" for other, g in grounds.items()
                             if g.intersects(ground) and g.intersection(ground).area > JOINED_OVERLAP_DEG2]
            grounds[code] = ground
        if problems:
            raise LookupError(f"level0_units.tsv does not match {where}: " + "; ".join(problems))
        geoms = list(grounds.values())
        if level is None:
            first = self.subdivision_source(iso3)
            if first not in JOINED_FIRST_LEVEL[dataset]:
                raise LookupError(f"{iso3}'s joined cards name {dataset} units of no one level, and its first level is "
                                  f"drawn from {first}: the rest of the country would have another dataset's coast")
            ground = union_all([make_valid(g) for g in self._source_frame(iso3, first).geometry])
            rest = [make_valid(ground).difference(union_all(geoms))]
        else:
            held = {unit for entry in listed.values() for unit in entry[2]}
            by_unit = {unit: g for unit, g in zip(units_of.index, units_of.geometry) if unit not in held}
            for unit in secondlevel.of_country(iso3):
                if (unit.dataset, unit.level) == (dataset, level) and unit.unit in by_unit:
                    code = RegionCode(value=unit.code, level=Level.ADM1, country=iso3)
                    by_unit[unit.unit] = self.drawn_geometry(code, self.record(code).geometry)
            rest = list(by_unit.values())
        rows, names = list(listed), [entry[0] for entry in listed.values()]
        if rest:
            rows.append(iso3 + UNION_REST_SUFFIX)
            names.append("")
            geoms.append(make_valid(union_all([make_valid(g) for g in rest])))
        cache[iso3] = gpd.GeoDataFrame({"GID_1": rows, "name_en": names}, geometry=geoms, crs="EPSG:4326",
                                       index=pd.Index(rows, name="code"))
        return cache[iso3]

    def _joined_cards(self, iso3: str) -> dict[str, tuple[str, str, tuple[str, ...], float, float]]:
        """A country's rows of `TIER_JOINED`, by card code. Raises LookupError where it has none."""
        listed = {c: TIER_JOINED[c] for c in sorted(TIER_JOINED) if self._country_of(c) == iso3}
        if not listed:
            raise LookupError(f"{iso3} has no card drawn as a dataset's units taken as one (TIER_JOINED)")
        return listed

    def joined_level(self, iso3: str) -> tuple[str, int | None]:
        """The dataset a country's joined cards name units of (`TIER_JOINED`), and the level that holds every one of
        them and covers the country: the one GADM's ids say, Overture's counties; None where they are of several levels
        or of Overture's municipalities, which cover no country alone. Raises LookupError for units of two datasets."""
        listed = self._joined_cards(iso3)
        drawn_by = {JOINED_SOURCES[TIER_UNITS[c]] for c in listed}
        if len(drawn_by) > 1:
            raise LookupError(f"level0_units.tsv draws {iso3}'s joined cards from two datasets: "
                              + ", ".join(sorted({TIER_UNITS[c] for c in listed})))
        dataset, = drawn_by
        units = {unit for entry in listed.values() for unit in entry[2]}
        if dataset == "gadm":
            levels = {gadm_level(unit) for unit in units}
            return dataset, (levels.pop() if len(levels) == 1 else None)
        try:
            return dataset, 2 if units <= set(self.admin2_ovt(iso3).index) else None
        except LookupError:              # Overture has no county there
            return dataset, None

    def source_in_key(self, iso3: str, source: str) -> str:
        """A source as a cache key names it: a joined tier's with the level the rest of its country is read from
        (`joined_level`: ``ovt2-union``), so that a row naming a unit of another level moves the tier's cards; any other
        as it is."""
        if source not in JOINED_SOURCES:
            return source
        dataset, level = self.joined_level(iso3)
        return f"{dataset}{level or ''}-union"

    def _joined_by_id(self, iso3: str, dataset: str, units: list[str]) -> gpd.GeoDataFrame:
        """The named units of a dataset, of whatever level, by id: an Overture county as `admin2_ovt` repairs it and any
        other division as stored, a GADM unit from its own level's frame. A unit the dataset has not is left out."""
        from shapely import wkb

        from . import secondlevel

        if dataset == "gadm":
            frames = [secondlevel.dataset_frame(self, iso3, dataset, n) for n in sorted({gadm_level(u) for u in units})]
            found = {u: frame.geometry[u] for frame in frames for u in units if u in frame.index}
        else:
            try:
                counties = dict(self.admin2_ovt(iso3).geometry)
            except LookupError:          # Overture has no county there
                counties = {}
            found = {u: counties[u] for u in units if u in counties}
            stored = read_division_rows([u for u in units if u not in found], self.overture_dir)
            found |= {u: union_all([wkb.loads(blob) for blob in blobs]) for u, blobs in sorted(stored.items())}
        return gpd.GeoDataFrame(geometry=list(found.values()), index=list(found), crs="EPSG:4326")

    def second_level_frame(self, iso3: str) -> gpd.GeoDataFrame:
        """A country's second-level cards as their dataset draws them (`second_level_units.tsv`), indexed by card
        code, `GID_1` the card code too and the dataset's own id kept in its column: the tier's siblings and the
        ground its gap is cut from; a card whose row lists several units is their ground taken as one
        (`secondlevel.joined`). **Raises LookupError** where a listed unit is missing from the dataset or no longer
        covers its point (the dataset renumbered or redrew it), every such row at once."""
        from shapely.geometry import Point

        from . import secondlevel

        if iso3 in self._second_level:
            return self._second_level[iso3]
        units = secondlevel.of_country(iso3)
        if not units:
            raise LookupError(f"{iso3} has no second-level cards in {secondlevel.TABLE}")
        dataset, level = units[0].dataset, units[0].level
        frame = secondlevel.dataset_frame(self, iso3, dataset, level)
        problems, rows = [], []
        lost = {unit.code: [u for u in unit.units if u not in frame.index] for unit in units}
        frame = secondlevel.joined(frame, [unit.unit for unit in units if not lost[unit.code]])
        for unit in units:
            if lost[unit.code]:
                problems.append(f"{unit.code}: {dataset} level {level} has no unit {', '.join(lost[unit.code])}")
                continue
            row = frame.loc[unit.unit]
            if row.geometry is None or not row.geometry.covers(Point(*unit.point)):
                problems.append(f"{unit.code}: {dataset}'s {unit.unit} no longer covers its point {unit.point}")
                continue
            rows.append(unit.unit)
        if problems:
            raise LookupError(f"{secondlevel.TABLE} no longer matches {dataset} level {level}: " + "; ".join(problems))
        if (dataset, level) == ("gadm", 1) and self.subdivision_source(iso3) == "gadm":
            # GADM's first level is the tier below the cards' first level only where a joined card holds its units.
            joined = {gid for *_, gids in GADM_JOINED.values() for gid in gids}
            alone = sorted({gid for unit in rows for gid in unit.split()} - joined)
            if alone:
                raise LookupError(f"{secondlevel.TABLE}: {', '.join(alone)} are first-level cards of {iso3} too - no row "
                                  "`gadm-joined` of reorganised_units.tsv takes them")
        out = frame.loc[rows].copy()
        codes = [unit.code for unit in units]
        if (dataset, level) == ("gadm", 1):
            out["GADM_GID_1"] = rows
        out["GID_1"] = codes
        out.index = pd.Index(codes, name="code")
        self._second_level[iso3] = out
        return out

    def admin1_gb(self, iso3: str) -> gpd.GeoDataFrame:
        """geoBoundaries' first-level subdivisions of one country, by ISO 3166-2."""
        return self._geoboundaries(iso3, 1)

    def admin1_gb2(self, iso3: str) -> gpd.GeoDataFrame:
        """geoBoundaries' **second**-level units of one country, by ISO 3166-2, as its first level (`gb2`): for a
        country whose ISO 3166-2 tier is geoBoundaries' ADM2 (Palestine's governorates). Read as `admin1_gb`
        reads ADM1; only `GB_CODE_REPAIRS` keyed on the level apply, the ADM1 repairs being keyed on ADM1 rows."""
        return self._geoboundaries(iso3, 2)

    def _geoboundaries(self, iso3: str, level: int) -> gpd.GeoDataFrame:
        """One geoBoundaries file of a country (ADM ``level``), indexed by its ISO 3166-2 codes."""
        key = iso3 if level == 1 else (iso3, level)
        if key in self._admin1_gb:
            return self._admin1_gb[key]

        directory = self.data_dir / GEOBOUNDARIES_DIR
        path = directory / GEOBOUNDARIES_LEVEL_FILE.format(iso3=iso3, level=level)
        if not path.exists():
            self._fetch_geoboundaries(iso3, path, level)

        # geoBoundaries ships full-resolution GeoJSON, and GDAL refuses a single feature
        # larger than 200 MB by default. Several countries have one - the read fails with
        # DataSourceError, which is not a LookupError and so escapes validation entirely.
        pyogrio.set_gdal_config_options({"OGR_GEOJSON_MAX_OBJ_SIZE": "0"})
        gdf = gpd.read_file(path, engine="pyogrio")
        if GEOBOUNDARIES_ISO_COLUMN not in gdf.columns:
            raise LookupError(f"{path} has no {GEOBOUNDARIES_ISO_COLUMN} column")
        try:
            alpha2 = self.alpha3_to_alpha2().get(iso3, "")
        except (FileNotFoundError, LookupError, RuntimeError):
            alpha2 = ""  # without the country table, take the codes exactly as written
        raw = gdf[GEOBOUNDARIES_ISO_COLUMN].astype("string").str.strip().str.upper()
        raw = raw.fillna("").astype(str).map(_text)  # "NA"/"N/A" mean absent, not a code
        if level == 1 and iso3 in GB_ASSIGNED_CODES:
            # A file with no `shapeISO`, its units given their codes by `shapeID` (`GB_ASSIGNED_CODES`).
            codes = assigned_gb_codes(gdf, raw, iso3, path)
        else:
            # Codes the file writes wrong (`GB_CODE_REPAIRS`), rewritten from the defective value before anything else.
            raw = repair_gb_codes(raw, iso3, level)
            codes = raw.map(lambda value: normalise_iso3166_2(value, iso3, alpha2))
            # Estonia's counties and four Indian states arrive on codes ISO has since replaced.
            # Rewritten here so no stale code reaches a RegionCode, the same seam and the same
            # reason as to_project_gid for GADM's XKO/ZNC - the code is the GUID's only input.
            codes = codes.map(iso3166_2.current)
        addressable = codes.str.match(r"^[A-Z]{2}-\S+$", na=False)
        if not addressable.any():
            raise LookupError(
                f"geoBoundaries has no ISO 3166-2 codes for {iso3}, so its subdivisions "
                "cannot be addressed by code - use another source for this country"
            )
        if not addressable.all():
            missing = ", ".join(
                sorted(_text(n) or "?" for n in gdf.loc[~addressable, "shapeName"])
            )
            raise LookupError(
                f"geoBoundaries has no ISO 3166-2 code for {missing} in {iso3}, so the "
                "set would be silently incomplete - use another source for this country"
            )
        gdf = gdf.copy()
        gdf[GEOBOUNDARIES_ISO_COLUMN] = codes
        # Eight countries store a multipart region as several features sharing one code -
        # Mexico, Ecuador, Malta and Latvia among them. Indexing without dissolving gives
        # a duplicated index, and looking a code up then returns a frame rather than a
        # row, so the note would take its geometry from a column of parts.
        if not gdf[GEOBOUNDARIES_ISO_COLUMN].is_unique:
            gdf = gdf.dissolve(by=GEOBOUNDARIES_ISO_COLUMN, as_index=False, sort=True)
        gdf = gdf.set_index(GEOBOUNDARIES_ISO_COLUMN, drop=False)
        if level == 1:
            # The ADM1 repairs, each keyed on an ADM1 file's rows:
            # two rows whose polygons are each other's (`GB_SWAPPED_GEOMETRY`), put back by position;
            gdf = swap_gb_geometry(gdf, iso3)
            # ground filed under the wrong unit (`GB_MISFILED_GROUND`), moved back by position;
            gdf = refile_gb_ground(gdf, iso3)
            # islands no unit draws, added from Overture's region of the same code (`GB_ISLANDS_FROM_OVERTURE`).
            gdf = add_gb_islands(gdf, iso3, self.overture_dir)
        self._admin1_gb[key] = gdf
        return gdf

    def _fetch_geoboundaries(self, iso3: str, dest: Path, level: int = 1) -> None:
        """Resolve the release URL through the catalogue API, then fetch the file."""
        api = GEOBOUNDARIES_API.replace("ADM1", f"ADM{level}").format(iso3=iso3)
        if not self.allow_download:
            raise FileNotFoundError(
                f"{dest} is missing: `uv run python -m src.fetch --maps` gets every listed map file; this one is from {api}"
            )
        response = requests.get(api, timeout=DOWNLOAD_TIMEOUT)
        response.raise_for_status()
        meta = response.json()
        meta = meta[0] if isinstance(meta, list) else meta
        url = meta.get("gjDownloadURL")
        if not url:
            raise LookupError(f"geoBoundaries has no ADM{level} download for {iso3}")
        self._fetch(url, dest)

    def admin1_ovt(self, iso3: str) -> gpd.GeoDataFrame:
        """Overture's first-level regions of one country, by ISO 3166-2, from the local mirror.

        Each region's land area only: Overture also carries a maritime area per region, and the
        renderer draws waters from the EEZ layer, never from a subdivision. Names come from the
        division itself - English where Overture has it, the local name as the native one.
        """
        if iso3 in self._admin1_ovt:
            return self._admin1_ovt[iso3]
        import duckdb
        from shapely import wkb

        from . import overture

        land_cut = iso3 in self.subdivision_overture_land
        if land_cut:
            # Before anything is read: an absent or half-pulled base land mirror stops the listed
            # country here, loudly, never falling back to the land rows (`subdivision_overture_land.tsv`).
            check_overture_base(self.overture_dir, "land")
        area = overture.parquet_glob("division_area", self.overture_dir)
        division = overture.parquet_glob("division", self.overture_dir)
        if not list((self.overture_dir / overture.prefix()).glob("type=division_area/*.parquet")):
            raise FileNotFoundError(
                f"no Overture mirror at {self.overture_dir}; pull release {overture.RELEASE} with "
                f"`uv run python -m src.overture --pull`"
            )
        try:
            alpha2 = self.alpha3_to_alpha2().get(iso3, "")
        except (FileNotFoundError, LookupError, RuntimeError):
            alpha2 = ""
        if not alpha2:
            # Natural Earth's table cannot hold Namibia: its alpha-2 is `NA`, which that
            # dataset uses for "not applicable" and this module reads as missing. The register
            # holds it plainly.
            import pycountry

            found = pycountry.countries.get(alpha_3=iso3)
            alpha2 = found.alpha_2 if found else ""
        if not alpha2:
            raise LookupError(f"no ISO 3166-1 alpha-2 code for {iso3}, which Overture is keyed on")
        con = duckdb.connect()
        # Read geometry as the WKB it is stored as, rather than through DuckDB's spatial
        # extension - which would be a runtime download.
        con.execute("SET enable_geoparquet_conversion = false")
        rows = con.execute(f"""
            SELECT a.region, a.geometry, d.names.common['en'], d.names."primary", d.local_type['en'], d.wikidata,
                   a.division_id
            FROM read_parquet('{area}') a JOIN read_parquet('{division}') d ON d.id = a.division_id
            WHERE a.country = ? AND a.subtype = 'region' AND a.is_land""", [alpha2]).fetchall()
        con.close()
        if not rows:
            raise LookupError(f"Overture has no regions for {iso3}")
        not_units = set(OVERTURE_NOT_UNITS) | set(OVERTURE_COUNTRY_NOT_UNITS.get(iso3, ()))
        rows = [(OVERTURE_ASSIGNED_CODES.get(r[5] or "") or OVERTURE_ASSIGNED_CODES.get(r[6] or "") or r[0],)
                + tuple(r[1:]) for r in rows if (r[5] or "") not in not_units]
        unaddressable = sorted(
            f"{name_en or local} ({qid or 'no Wikidata item'})"
            for code, _, name_en, local, _, qid, _ in rows
            if not re.match(r"^[A-Z]{2}-\S+$", code or "") and qid not in not_units
        )
        if unaddressable:
            raise LookupError(
                f"Overture has no ISO 3166-2 code for {', '.join(unaddressable)} in {iso3}, so the "
                "set would be silently incomplete - use another source, or name the item in "
                "boundaries.OVERTURE_NOT_UNITS if it is not a first-level unit"
            )
        kept = [r for r in rows if re.match(r"^[A-Z]{2}-\S+$", r[0] or "")]
        gdf = gpd.GeoDataFrame(
            {
                "code": [r[0] for r in kept],
                "name_en": [_text(r[2]) or _text(r[3]) for r in kept],
                "name_local": [_text(r[3]) for r in kept],
                "local_type": [_text(r[4]) for r in kept],
                "wikidata": [_text(r[5]) for r in kept],
            },
            geometry=[wkb.loads(bytes(r[1])) for r in kept],
            crs="EPSG:4326",
        )
        for code, (parent_id, name_en, name_local, qid) in OVERTURE_GATHERED.items():
            if not (gdf["code"] == code).any():
                continue
            con = duckdb.connect()
            con.execute("SET enable_geoparquet_conversion = false")
            parts = [wkb.loads(bytes(r[0])) for r in con.execute(f"""
                SELECT a.geometry FROM read_parquet('{area}') a JOIN read_parquet('{division}') d ON d.id = a.division_id
                WHERE d.parent_division_id = ? AND a.is_land""", [parent_id]).fetchall()]
            # A locality's area includes its waters - Pirallahi's is 4,098 km2 of the Caspian - so the
            # parts are clipped to the country's own land area.
            land = [wkb.loads(bytes(r[0])) for r in con.execute(f"""
                SELECT geometry FROM read_parquet('{area}') WHERE country = ? AND subtype = 'country' AND is_land""",
                [alpha2]).fetchall()]
            con.close()
            if parts:
                from shapely import union_all

                others = union_all(list(gdf.geometry[gdf["code"] != code]))
                extra = union_all(parts).difference(others)
                if land:
                    extra = extra.intersection(union_all(land))
                gdf = pd.concat([gdf, gpd.GeoDataFrame({"code": [code], "name_en": [name_en], "name_local": [name_local],
                                                        "local_type": [""], "wikidata": [qid]},
                                                       geometry=[extra], crs=gdf.crs)], ignore_index=True)
        for qid, parent in OVERTURE_CARVED_FROM.items():
            child = gdf.index[gdf["wikidata"] == qid]
            at = gdf.index[gdf["code"] == parent]
            if len(child) and len(at):
                gdf.loc[at, "geometry"] = gdf.loc[at, "geometry"].difference(gdf.loc[child[0], "geometry"])
        if not gdf["code"].is_unique:
            gdf = gdf.dissolve(by="code", as_index=False, sort=True, aggfunc="first")
        for code, (_, name_en, name_local, qid) in OVERTURE_GATHERED.items():
            at = gdf["code"] == code
            gdf.loc[at, ["name_en", "name_local", "wikidata"]] = [name_en, name_local, qid]
        gdf = gdf.set_index("code", drop=False).sort_index()
        held = {code: keys for code, keys in OVERTURE_HELD_GROUND.items() if code.split("-")[0] == alpha2}
        if held:
            from shapely import union_all
            from shapely.geometry import Point

            parts = read_overture_parts({k for keys in held.values() for k in keys}, self.overture_dir)
            for code, keys in sorted(held.items()):
                if code not in gdf.index:
                    raise LookupError(f"boundaries.OVERTURE_HELD_GROUND: Overture {overture.RELEASE} draws no {code}")
                for key in keys:
                    _region, points = OVERTURE_DISPUTED_PARTS[key]
                    if any(gdf.loc[code, "geometry"].covers(Point(*p)) for p in points):
                        raise LookupError(f"boundaries.OVERTURE_HELD_GROUND: {code} already covers {key}'s guard "
                                          f"point in Overture {overture.RELEASE} - remove the entry")
                    gdf.loc[code, "geometry"] = make_valid(union_all([gdf.loc[code, "geometry"], parts[key]]))
        unassigned = {code: entry for code, entry in OVERTURE_UNASSIGNED_GROUND.items() if code.split("-")[0] == alpha2}
        if unassigned:
            from shapely import union_all
            from shapely.geometry import Point

            for code, (point, _box) in sorted(unassigned.items()):
                if code not in gdf.index:
                    raise LookupError(f"boundaries.OVERTURE_UNASSIGNED_GROUND: Overture {overture.RELEASE} draws no {code}")
                if gdf.loc[code, "geometry"].covers(Point(*point)):
                    raise LookupError(f"boundaries.OVERTURE_UNASSIGNED_GROUND: {code} already covers its guard point "
                                      f"{point} in Overture {overture.RELEASE} - remove the entry")
            pieces = read_overture_unassigned(alpha2, unassigned, self.overture_dir)
            for code, piece in sorted(pieces.items()):
                gdf.loc[code, "geometry"] = make_valid(union_all([gdf.loc[code, "geometry"], piece]))
        for code, (point, reach_m, max_km2) in sorted(OVERTURE_UNHELD_GROUND.items()):
            if code.split("-")[0] == alpha2:
                if code not in gdf.index:
                    raise LookupError(f"boundaries.OVERTURE_UNHELD_GROUND: Overture {overture.RELEASE} draws no {code}")
                gdf.loc[code, "geometry"] = cut_unheld(gdf.loc[code, "geometry"], point, reach_m, max_km2, code)
        for code, pieces in OVERTURE_PIECES_MOVED.items():
            if code.split("-")[0] == alpha2:
                gdf = move_pieces(gdf, code, [self._overture_piece(code, piece, area, division, iso3)
                                              for piece in pieces])
        cut = {code: entry for code, entry in OVERTURE_UNITS_CUT.items() if code.split("-")[0] == alpha2}
        if cut:
            gdf = cut_units(gdf, {code: (*entry[:4], self._unit_clip(code, entry[4], iso3))
                                  for code, entry in sorted(cut.items())})
            gdf["code"] = gdf.index
        moved = self.county_ground_moved(iso3)
        if moved:
            # A county's ground moved to another (`OVERTURE_GROUND_MOVED`) moves between their regions with it, and an
            # island given to a county (`OVERTURE_ISLANDS_FROM_GADM`) is its region's too, as is a part dropped from one
            # (`OVERTURE_PARTS_DROPPED`): each region loses what its counties no longer hold and gains what they hold
            # anew, so the counties stay nested.
            from shapely import union_all

            net = dict(moved)
            missing = sorted(r for r in net if r not in gdf.index)
            if missing:
                raise LookupError(f"boundaries.OVERTURE_GROUND_MOVED, _ISLANDS_FROM_GADM or _PARTS_DROPPED: Overture "
                                  f"{overture.RELEASE} draws no region "
                                  f"{', '.join(missing)} of {iso3}")
            for region, (_gained, lost) in sorted(net.items()):
                if not lost.is_empty:
                    gdf.loc[region, "geometry"] = make_valid(gdf.loc[region, "geometry"].difference(lost))
            for region, (gained, _lost) in sorted(net.items()):
                if not gained.is_empty:
                    gdf.loc[region, "geometry"] = close_seams(
                        make_valid(union_all([gdf.loc[region, "geometry"], gained])))
        if any(country == iso3 for country, *_ in OVERTURE_COUNTY_UNITS.values()):
            gdf = take_county_units(gdf, iso3, self._admin2_ovt_moved(iso3))
        kept = {code: gid for gid, code in OVERTURE_KEPT_GADM.items() if code.split("-")[0] == alpha2}
        if kept:
            # A card kept on GADM's unit (`OVERTURE_KEPT_GADM`) takes that unit's geometry, as GADM's frame draws it.
            gadm = self.adm1(iso3)
            for code, gid in sorted(kept.items()):
                if code not in gdf.index:
                    raise LookupError(f"boundaries.OVERTURE_KEPT_GADM: Overture {overture.RELEASE} draws no {code}")
                if gid not in gadm.index:
                    raise LookupError(f"boundaries.OVERTURE_KEPT_GADM: GADM draws no {gid} for {code}")
                gdf.loc[code, "geometry"] = gadm.loc[gid].geometry
        if land_cut:
            gdf = self._overture_land_frame(gdf, iso3, alpha2, area, division)
        self._admin1_ovt[iso3] = gdf
        return gdf

    def admin1_ovt2(self, iso3: str) -> gpd.GeoDataFrame:
        """Overture's counties of one country as its first level (`ovt2`, as `gb2` reads geoBoundaries' ADM2), by ISO
        3166-2: `admin2_ovt`'s land areas, each given its code by the item it names (`OVERTURE_COUNTY_CODES`), with
        the columns `admin1_ovt` gives. **Raises LookupError** where a county has no code, where a code's item names
        no county of the release, or where two counties take one code, every one at once: the set would be silently
        incomplete, or a card silently gone."""
        cache = self.__dict__.setdefault("_admin1_ovt2", {})
        if iso3 in cache:
            return cache[iso3]
        codes = OVERTURE_COUNTY_CODES.get(iso3, {})
        if not codes:
            raise LookupError(f"{iso3} has no rows `ovt2 assigned` in dataset_codes.tsv, so Overture's counties "
                              "cannot be addressed by code - use another source for this country")
        counties = self.admin2_ovt(iso3)
        from . import overture

        problems = sorted(f"{name} ({qid or 'no Wikidata item'}) has no code"
                          for qid, name in zip(counties["wikidata"], counties["name_en"]) if qid not in codes)
        problems += sorted(f"{code}'s item {qid} names no county of Overture {overture.RELEASE}"
                           for qid, code in codes.items() if qid not in set(counties["wikidata"]))
        taken = pd.Series([codes.get(q, "") for q in counties["wikidata"]])
        problems += sorted(f"{code} is taken by {n} counties"
                           for code, n in taken[taken != ""].value_counts().items() if n > 1)
        if problems:
            raise LookupError(f"Overture's counties of {iso3} do not match OVERTURE_COUNTY_CODES: "
                              + "; ".join(problems))
        gdf = gpd.GeoDataFrame(
            {"code": [codes[q] for q in counties["wikidata"]], "name_en": list(counties["name_en"]),
             "name_local": list(counties["name_local"]), "local_type": ["" for _ in range(len(counties))],
             "wikidata": list(counties["wikidata"]), "division": list(counties["division"])},
            geometry=list(counties.geometry), crs=counties.crs)
        gdf = gdf.set_index("code", drop=False).sort_index()
        cache[iso3] = gdf
        return gdf

    def admin2_ovt(self, iso3: str) -> gpd.GeoDataFrame:
        """Overture's second-level divisions of one country (its `county` subtype), by Overture's division id, from
        the local mirror: each division's land area, with its English and primary names (`name_en`, `name_local`) and
        the Wikidata item the division names (`wikidata`, empty where it names none).

        **No card frame, and keyed on no ISO code**: Overture writes a county's *region* code in `region` and gives
        the county none of its own, so a county is reached on geometry and identified by its item
        (`secondlevel.measure`); the frame of a second level drawn from it is `second_level_frame`'s. A county
        :data:`OVERTURE_COUNTY_CUTS` names is read less the ground the law gives no part of it (the Philippines'
        independent cities Overture draws inside their provinces), so the tier's gap holds that ground; ground
        :data:`OVERTURE_GROUND_MOVED` names is moved to the county the law gives it; an island Overture leaves out is
        added to its county from GADM (:data:`OVERTURE_ISLANDS_FROM_GADM`); a part that is no ground of its county is
        dropped (:data:`OVERTURE_PARTS_DROPPED`); a region's ground in no county is given to one
        (:data:`OVERTURE_GAPS_FILLED`); and a county :data:`OVERTURE_CLIPPED_TO_REGION` names is clipped to its region's
        ground as `admin1_ovt` draws it.
        Raises FileNotFoundError where the mirror is absent and LookupError where Overture
        has no county for the country, never an empty frame.
        """
        if iso3 in self._admin2_ovt:
            return self._admin2_ovt[iso3]
        gdf = self._admin2_ovt_moved(iso3)
        if any(country == iso3 for country, _, _ in OVERTURE_CLIPPED_TO_REGION.values()):
            # Read after the moves, which `admin1_ovt` reads the regions' changes from (`county_ground_moved`).
            regions = self.admin1_ovt(iso3)
            missing = sorted({region for country, region, _ in OVERTURE_CLIPPED_TO_REGION.values()
                              if country == iso3 and region not in regions.index})
            if missing:
                raise LookupError(f"boundaries.OVERTURE_CLIPPED_TO_REGION: {iso3}'s regions hold no "
                                  f"{', '.join(missing)}")
            gdf = clip_counties_to_regions(gdf, iso3, lambda code: regions.loc[code, "geometry"])
        # Read after the moves too, and after the regions: a gap is what the counties leave of their region.
        gdf = fill_county_gaps(gdf, iso3, lambda code: self.admin1_ovt(iso3).loc[code, "geometry"])
        self._admin2_ovt[iso3] = gdf
        return gdf

    def _admin2_ovt_moved(self, iso3: str) -> gpd.GeoDataFrame:
        """`admin2_ovt`'s frame before any county is clipped to its region: read, cut and moved. `admin1_ovt` reads
        the regions' changes from it (`county_ground_moved`), so the regions are drawn before the counties are clipped
        to them."""
        cache = self.__dict__.setdefault("_admin2_ovt_moved_cache", {})
        if iso3 in cache:
            return cache[iso3]
        import duckdb
        from shapely import wkb

        from . import overture

        if not list((self.overture_dir / overture.prefix()).glob("type=division_area/*.parquet")):
            raise FileNotFoundError(
                f"no Overture mirror at {self.overture_dir}; pull release {overture.RELEASE} with "
                f"`uv run python -m src.overture --pull`"
            )
        alpha2 = self.alpha3_to_alpha2().get(iso3, "")
        if not alpha2:
            raise LookupError(f"no ISO 3166-1 alpha-2 code for {iso3}, which Overture is keyed on")
        area = overture.parquet_glob("division_area", self.overture_dir)
        division = overture.parquet_glob("division", self.overture_dir)
        con = duckdb.connect()
        # The geometry as the WKB it is stored as, as `admin1_ovt` reads it.
        con.execute("SET enable_geoparquet_conversion = false")
        rows = con.execute(f"""
            SELECT a.division_id, a.geometry, d.wikidata, d.names.common['en'], d.names."primary", d.region
            FROM read_parquet('{area}') a JOIN read_parquet('{division}') d ON d.id = a.division_id
            WHERE a.country = ? AND a.subtype = 'county' AND a.is_land""", [alpha2]).fetchall()
        con.close()
        if not rows:
            raise LookupError(f"Overture has no counties for {iso3}")
        gdf = gpd.GeoDataFrame(
            {"division": [r[0] for r in rows], "wikidata": [_text(r[2]) for r in rows],
             "name_en": [_text(r[3]) or _text(r[4]) for r in rows], "name_local": [_text(r[4]) for r in rows],
             "region": [_text(r[5]) for r in rows]},
            geometry=[wkb.loads(bytes(r[1])) for r in rows], crs="EPSG:4326")
        if not gdf["division"].is_unique:
            gdf = gdf.dissolve(by="division", as_index=False, sort=True, aggfunc="first")
        gdf = gdf.set_index("division", drop=False).sort_index()
        gdf = cut_counties(gdf, iso3, lambda clip: self._county_clip(iso3, clip))
        gdf, moved = move_county_ground(gdf, iso3, lambda clip: self._county_clip(iso3, clip))
        gdf, islands = add_county_islands(gdf, iso3, lambda source: self._county_clip(iso3, source))
        for region, ground in sorted(islands.items()):
            gained, lost = moved.get(region, (None, ground.difference(ground)))
            moved[region] = (ground if gained is None else union_all([gained, ground]), lost)
        gdf, dropped = drop_county_parts(gdf, iso3, lambda water, near: overture_water_by_id(water, near, self.overture_dir))
        for region, ground in sorted(dropped.items()):
            gained, lost = moved.get(region, (ground.difference(ground), None))
            moved[region] = (gained, ground if lost is None else union_all([lost, ground]))
        self.__dict__.setdefault("_county_ground_moved", {})[iso3] = moved
        cache[iso3] = gdf
        return gdf

    def county_ground_moved(self, iso3: str) -> dict[str, tuple[BaseGeometry, BaseGeometry]]:
        """``{region code: (ground its counties gained, ground they lost)}`` for each of the country's regions whose
        counties :data:`OVERTURE_GROUND_MOVED`, :data:`OVERTURE_ISLANDS_FROM_GADM` or :data:`OVERTURE_PARTS_DROPPED`
        changes (`move_county_ground`, `add_county_islands`, `drop_county_parts`); empty where no row names the country,
        without reading the counties."""
        if not (any(country == iso3 for table in (OVERTURE_GROUND_MOVED, OVERTURE_ISLANDS_FROM_GADM)
                    for entries in table.values() for country, *_ in entries)
                or any(country == iso3 for country, *_ in OVERTURE_PARTS_DROPPED.values())):
            return {}
        self._admin2_ovt_moved(iso3)
        return self.__dict__["_county_ground_moved"][iso3]

    def admin2_cod(self, iso3: str) -> gpd.GeoDataFrame:
        """OCHA COD-AB's second-level units of one country (its `admin2` layer), by P-code, from the pinned edition
        mirrored beside the boundary datasets (`codab.read_tier`): each unit's names, its name columns and their tags
        as the edition has them, its version and the date it is valid from.

        **Keyed on no ISO code**: a P-code is OCHA's, so a unit is reached on geometry or a code column and identified
        by its P-code (`secondlevel.measure`); the frame of a second level drawn from it is `second_level_frame`'s.
        Raises FileNotFoundError where the edition is absent or half pulled and LookupError where it has no unit of
        the country at the level, never an empty frame and never another dataset in its place."""
        if iso3 not in self._admin2_cod:
            from . import codab

            self._admin2_cod[iso3] = codab.read_tier(iso3, 2, self.data_dir.parent / "codab")
        return self._admin2_cod[iso3]

    def _county_clip(self, iso3: str, clip: tuple[str, int | None, str]) -> BaseGeometry:
        """A clip of :data:`OVERTURE_COUNTY_CUTS` or :data:`OVERTURE_GROUND_MOVED`, or a source of
        :data:`OVERTURE_ISLANDS_FROM_GADM`, by its own key: an Overture division's land area, a COD-AB unit, or a GADM
        unit of any level."""
        dataset, level, key = clip
        if dataset == "ovt":
            return self.ovt_division_land([key])[key]
        if dataset == "cod":
            from . import codab

            return codab.read_unit(iso3, level, key, self.data_dir.parent / "codab")
        if dataset == "gadm" and level in (1, 2, 3):
            units = {1: self.adm1, 2: self.adm2, 3: self.adm3}[level](iso3)
            if key not in units.index:
                raise LookupError(f"GADM's level {level} of {iso3} holds no {key}")
            return make_valid(units.loc[key].geometry)
        raise ValueError(f"no reader for clip dataset {dataset!r} at level {level!r}")

    def ovt_division_land(self, ids) -> dict:
        """``{division id: its land area}`` for Overture divisions of any subtype, by id, from the pinned mirror:
        the union of each division's land rows. Raises LookupError for an id the release holds no land area of."""
        from shapely import wkb

        from . import overture

        ids = sorted(set(ids))
        cache = self.__dict__.setdefault("_ovt_division_land", {})
        wanted = [i for i in ids if i not in cache]
        if wanted:
            cache.update({i: union_all([wkb.loads(blob) for blob in blobs])
                          for i, blobs in read_division_rows(wanted, self.overture_dir).items()})
        missing = [i for i in ids if i not in cache]
        if missing:
            raise LookupError(f"Overture {overture.RELEASE} has no land area for division(s) "
                              f"{', '.join(missing)}")
        return {i: cache[i] for i in ids}

    def _overture_land_frame(self, gdf: gpd.GeoDataFrame, iso3: str, alpha2: str, area: str,
                             division: str) -> gpd.GeoDataFrame:
        """``gdf`` with each unit's geometry replaced by its region's whole area - every `division_area`
        row of the region, land and maritime - cut to Overture's base land (`overture_land_cut`), for a
        country `subdivision_overture_land.tsv` lists. The rows are joined to a unit exactly as
        `admin1_ovt` joins its land rows: the region code, `OVERTURE_ASSIGNED_CODES` first.

        **Refuses** a listed country that one of Overture's repair tables also names - gathered, carved or
        moved pieces are land-row repairs this cut would silently discard - and a unit with no row."""
        import duckdb
        from shapely import wkb
        from shapely.geometry import box

        repaired = sorted({c for c in (*OVERTURE_GATHERED, *OVERTURE_PIECES_MOVED) if c.split("-")[0] == alpha2}
                          | {p for p in OVERTURE_CARVED_FROM.values() if p.split("-")[0] == alpha2})
        if repaired:
            raise LookupError(f"{iso3} is listed in {SUBDIVISION_OVERTURE_LAND_FILE} but Overture's repair "
                              f"tables name {', '.join(repaired)}; the land cut would discard the repair")
        con = duckdb.connect()
        try:
            con.execute("SET enable_geoparquet_conversion = false")
            rows = con.execute(f"""
                SELECT a.region, a.geometry, d.wikidata, a.division_id
                FROM read_parquet('{area}') a JOIN read_parquet('{division}') d ON d.id = a.division_id
                WHERE a.country = ? AND a.subtype = 'region'
                ORDER BY a.id""", [alpha2]).fetchall()
        finally:
            con.close()
        areas: dict[str, list[BaseGeometry]] = {}
        for region, blob, qid, division_id in rows:
            if (qid or "") in OVERTURE_NOT_UNITS:
                continue
            code = OVERTURE_ASSIGNED_CODES.get(qid or "") or OVERTURE_ASSIGNED_CODES.get(division_id or "") or region
            if code in gdf.index:
                areas.setdefault(code, []).append(wkb.loads(bytes(blob)))
        missing = sorted(set(gdf.index) - set(areas))
        if missing:
            raise LookupError(f"{iso3}: Overture has no division area for {', '.join(missing)}")
        bounds = union_all([g for parts in areas.values() for g in parts]).bounds
        land = read_overture_coast(tuple(box(*bounds).bounds), self.overture_dir)
        cut = overture_land_cut(areas, land)
        gdf = gdf.copy()
        gdf["geometry"] = [cut[code] for code in gdf.index]
        return gdf

    def _overture_piece(self, code: str, piece: tuple[str, tuple[str, int, str] | None],
                        area: str, division: str, iso3: str) -> BaseGeometry:
        """One :data:`OVERTURE_PIECES_MOVED` piece: the division's land area, clipped where the entry says."""
        import duckdb
        from shapely import union_all, wkb

        division_id, clip = piece
        con = duckdb.connect()
        con.execute("SET enable_geoparquet_conversion = false")
        rows = con.execute(f"""
            SELECT a.geometry FROM read_parquet('{area}') a JOIN read_parquet('{division}') d ON d.id = a.division_id
            WHERE a.division_id = ? AND a.is_land""", [division_id]).fetchall()
        con.close()
        if not rows:
            raise LookupError(f"boundaries.OVERTURE_PIECES_MOVED: Overture has no land area for division "
                              f"{division_id} (a piece of {code}) - the id is wrong or the release moved on")
        geometry = union_all([wkb.loads(bytes(r[0])) for r in rows])
        if clip is not None:
            dataset, level, key = clip
            if dataset != "cod":
                raise ValueError(f"boundaries.OVERTURE_PIECES_MOVED: no reader for clip dataset {dataset!r}")
            from . import codab

            geometry = geometry.intersection(codab.read_unit(iso3, level, key, self.data_dir.parent / "codab"))
        if geometry.is_empty or geometry.area <= 0:
            raise LookupError(f"boundaries.OVERTURE_PIECES_MOVED: division {division_id} clipped to {clip} "
                              f"is empty - it adds nothing to {code}")
        return geometry

    def _added_ground(self, receiver: str, source: tuple[str, str]) -> BaseGeometry:
        """A :data:`GADM_GROUND_ADDED` source polygon: a Natural Earth disputed feature by its `BRK_A3`, read from the
        layer alone (never the Overture parts or the card areas `disputed_features` adds)."""
        dataset, key = source
        if dataset != "ne-disputed":
            raise ValueError(f"boundaries.GADM_GROUND_ADDED: no reader for dataset {dataset!r} ({receiver})")
        from . import disputed

        self._read_ne_shapefile(NE_DISPUTED_AREAS, NE_DISPUTED_AREAS_URL, NE_DISPUTED_AREAS_MIRROR)
        feature = disputed.read_features(next((self.data_dir / NE_DISPUTED_AREAS).rglob("*.shp"))).get(key)
        if feature is None:
            raise LookupError(f"boundaries.GADM_GROUND_ADDED: {NE_DISPUTED_AREAS} has no feature {key} ({receiver})")
        return feature

    def _ground_clip(self, receiver: str, clip: tuple[str, str]) -> BaseGeometry:
        """A :data:`GADM_GROUND_MOVED` clip: an Overture region's land area, by its region code, from the pinned mirror."""
        dataset, region = clip
        if dataset != "ovt":
            raise ValueError(f"boundaries.GADM_GROUND_MOVED: no reader for clip dataset {dataset!r} ({receiver})")
        from shapely import wkb

        return union_all([wkb.loads(bytes(blob)) for blob in read_ground_clip_rows(region, self.overture_dir)])

    def _unit_clip(self, code: str, clip: tuple[str, int, tuple[str, ...]], iso3: str) -> BaseGeometry:
        """An :data:`OVERTURE_UNITS_CUT` clip: the union of another dataset's units, by their own keys."""
        dataset, level, keys = clip
        if dataset != "cod":
            raise ValueError(f"boundaries.OVERTURE_UNITS_CUT: no reader for clip dataset {dataset!r} ({code})")
        from . import codab

        return union_all([codab.read_unit(iso3, level, key, self.data_dir.parent / "codab") for key in keys])

    def admin1_wb(self, iso3: str) -> gpd.GeoDataFrame:
        """The World Bank's first-level units of one country (version 3), each under the code
        `WORLDBANK_CODES` gives its SALB-style code. The release carries no local names."""
        if iso3 in self._admin1_wb:
            return self._admin1_wb[iso3]
        from . import worldbank

        table = WORLDBANK_CODES.get(iso3)
        if table is None:
            raise LookupError(f"{iso3} has no code table in boundaries.WORLDBANK_CODES, so the World Bank's "
                              "codes cannot be addressed - add one before using `wb` for this country")
        frame = worldbank.read_admin1(iso3, self.data_dir / "worldbank")
        if frame.empty:
            raise LookupError(f"World Bank Official Boundaries version {worldbank.VERSION} hold no first-level "
                              f"units for {iso3}")
        missing = sorted(f"{c} {n}" for c, n in zip(frame["code"], frame["name"]) if c not in table)
        if missing:
            raise LookupError(f"World Bank units without a code in boundaries.WORLDBANK_CODES for {iso3}: "
                              f"{', '.join(missing)} - the set would be silently incomplete")
        stale = sorted(set(table) - set(frame["code"]))
        if stale:
            raise LookupError(f"boundaries.WORLDBANK_CODES names codes version {worldbank.VERSION} no longer "
                              f"holds for {iso3}: {', '.join(stale)} - a new version renumbered the country")
        frame = frame.rename(columns={"code": "wb_code", "name": "name_en"})
        frame["code"] = frame["wb_code"].map(table)
        frame["name_local"] = ""
        if not frame["code"].is_unique:
            frame = frame.dissolve(by="code", as_index=False, aggfunc="first")
        frame = frame.set_index("code", drop=False).sort_index()
        self._admin1_wb[iso3] = frame
        return frame

    def _admin1_wb_record(self, code: RegionCode) -> RegionRecord:
        from . import worldbank

        gdf = self.admin1_wb(code.country)
        if code.value not in gdf.index:
            raise LookupError(f"no first-level subdivision {code.value} in the World Bank's for {code.country}")
        row = gdf.loc[code.value]
        parent = ""
        try:
            parent = _text(self._country_row(code.country).get("NAME_EN"))
        except LookupError:  # pragma: no cover - a subdivision without its country
            pass
        return RegionRecord(
            code=code,
            name_en=_named(code, _text(row.get("name_en")), "World Bank"),
            name_native="",
            category=(iso3166_2.category(code.value, code.country)
                      or WORLDBANK_CATEGORY.get(code.country) or "region"),
            admin=parent,
            continent=self._continent_of(code.country),
            geometry=row.geometry,
            sources=[worldbank.ATTRIBUTION],
            sovereign_code=code.country,
        )

    def admin1_cod(self, iso3: str) -> gpd.GeoDataFrame:
        """OCHA COD-AB's first-level units of one country, each under the code `CODAB_CODES` gives its P-code."""
        if iso3 in self._admin1_cod:
            return self._admin1_cod[iso3]
        from . import codab

        table = CODAB_CODES.get(iso3)
        if table is None:
            raise LookupError(f"{iso3} has no code table in boundaries.CODAB_CODES, so COD-AB's P-codes "
                              "cannot be addressed - add one before using `cod` for this country")
        frame = codab.read_admin1(iso3, self.data_dir.parent / "codab")
        if frame.empty:
            raise LookupError(f"COD-AB edition {codab.EDITION} holds no first-level units for {iso3}")
        missing = sorted(f"{p} {n}" for p, n in zip(frame["pcode"], frame["name_en"]) if p not in table)
        if missing:
            raise LookupError(f"COD-AB units without a code in boundaries.CODAB_CODES for {iso3}: "
                              f"{', '.join(missing)} - the set would be silently incomplete")
        stale = sorted(set(table) - set(frame["pcode"]))
        if stale:
            raise LookupError(f"boundaries.CODAB_CODES names P-codes COD-AB {codab.EDITION} no longer holds "
                              f"for {iso3}: {', '.join(stale)} - a new edition renumbered the country")
        frame = frame.copy()
        frame["code"] = frame["pcode"].map(table)
        if not frame["code"].is_unique:
            frame = frame.dissolve(by="code", as_index=False, aggfunc="first")
        frame = frame.set_index("code", drop=False).sort_index()
        self._admin1_cod[iso3] = frame
        return frame

    def _admin1_cod_record(self, code: RegionCode) -> RegionRecord:
        from . import codab

        gdf = self.admin1_cod(code.country)
        if code.value not in gdf.index:
            raise LookupError(f"no first-level subdivision {code.value} in COD-AB for {code.country}")
        row = gdf.loc[code.value]
        parent = ""
        try:
            parent = _text(self._country_row(code.country).get("NAME_EN"))
        except LookupError:  # pragma: no cover - a subdivision without its country
            pass
        return RegionRecord(
            code=code,
            name_en=_named(code, _text(row.get("name_en")), "COD-AB"),
            name_native=native_name(row.get("name_local"), code.country, code.value),
            category=(iso3166_2.category(code.value, code.country)
                      or CODAB_CATEGORY.get(code.country) or "region"),
            admin=parent,
            continent=self._continent_of(code.country),
            geometry=row.geometry,
            sources=[codab.ATTRIBUTION],
            sovereign_code=code.country,
        )

    def _iso_frame(self, iso3: str) -> gpd.GeoDataFrame:
        """The ISO 3166-2-keyed first level of a country, from whichever of those sources it uses."""
        source = self.subdivision_source(iso3)
        if source in GEOBOUNDARIES_SOURCES:
            return self._geoboundaries(iso3, GEOBOUNDARIES_SOURCES[source])
        if source == "ovt":
            return self.admin1_ovt(iso3)
        if source == "ovt2":
            return self.admin1_ovt2(iso3)
        if source == "cod":
            return self.admin1_cod(iso3)
        if source == "wb":
            return self.admin1_wb(iso3)
        return self.admin1_ne(iso3)

    def adm1(self, iso3: str) -> gpd.GeoDataFrame:
        """First-level subdivisions of one country, indexed by GID_1."""
        if iso3 in self._adm1:
            return self._adm1[iso3]

        if iso3 in GADM_FILED_IN:
            # GADM files the country's first level inside another country's file, one level down.
            gdf = self._gadm_filed_in(iso3)
        else:
            gadm_code = GADM_CODE_ALIASES.get(iso3, iso3)
            gpkg = self.data_dir / f"gadm41_{gadm_code}.gpkg"
            self._fetch(GADM_URL_TEMPLATE.format(iso3=gadm_code), gpkg)

            layers = [name for name, _ in pyogrio.list_layers(gpkg)]
            adm1_layers = [name for name in layers if GADM_ADM1_LAYER_RE.search(name)]
            if not adm1_layers:
                raise LookupError(
                    f"{iso3} has no first-level subdivision layer in GADM "
                    f"(layers present: {', '.join(layers)}). It is probably a single-level country."
                )
            gdf = gpd.read_file(gpkg, layer=adm1_layers[0], engine="pyogrio")
        gdf = drop_unidentified(gdf, "GID_1")
        gdf["GID_1"] = gdf["GID_1"].map(normalise_gid).map(lambda g: to_project_gid(g, iso3))
        gdf = gdf.set_index("GID_1", drop=False)
        # Physical features are not first-level units. Remembered rather than silently
        # discarded, so asking for one by code says why it is gone instead of claiming it
        # was never there. Dropping a row does not renumber the others - GADM's GIDs are
        # assigned, not positional - so no other note's identity moves.
        if "ENGTYPE_1" in gdf.columns:
            excluded = gdf["ENGTYPE_1"].map(
                lambda t: gadm_type(t) in GADM_NON_ADMIN_TYPES)
            if excluded.any():
                self._adm1_excluded[iso3] = {
                    str(g): gadm_type(t)
                    for g, t in zip(gdf.index[excluded], gdf["ENGTYPE_1"][excluded])
                }
                gdf = gdf[~excluded]
            # A whole empty type column is a signal, not a nuisance: GADM says what every
            # first-level unit *is*, and the one country where it says nothing at all - measured
            # across all 254 country files, Madagascar, where `ENGTYPE_1` is `NA` on every row -
            # is the one whose first level had been abolished. The fallback category `region`
            # then makes a card assert a type nobody wrote down, so say so rather than let it
            # pass. GBR and NLD have one blank row each and are not flagged.
            if len(gdf) and not any(gadm_type(t) for t in gdf["ENGTYPE_1"]):
                print(f"GADM's ENGTYPE_1 is empty for every one of {iso3}'s {len(gdf)} first-level "
                      f"rows, so each card would fall back to the category 'region'. The one country "
                      f"in this state has been a stale tier - check the set against another source "
                      f"(`uv run python -m src.agreement {iso3}`) before rendering it.", file=sys.stderr)
        # Ground filed under the wrong unit (`GADM_MISFILED_GROUND`), moved back by position.
        gdf = refile_gadm_ground(gdf, iso3)
        # A unit a decree carved out of GADM's ground (`GADM_CARVED`), under its provisional code.
        if any(entry[0] == iso3 for entry in GADM_CARVED.values()):
            gdf = carve_gadm(gdf, self.adm2(iso3), iso3, self.adm3(iso3) if 3 in carved_levels(iso3) else None)
        # A unit divided along an Overture division's line (`GADM_DIVIDED`), and one GADM lacks (`GADM_ADDED`).
        divided = {code: entry for code, entry in GADM_DIVIDED.items() if entry[0] == iso3}
        if divided:
            land = self.ovt_division_land([entry[4] for entry in divided.values()])
            gdf = divide_gadm(gdf, {code: (*entry[1:4], land[entry[4]]) for code, entry in divided.items()})
        lacked = {code: entry for code, entry in GADM_ADDED.items() if entry[0] == iso3}
        if lacked:
            area = self.ovt_division_land([entry[3] for entry in lacked.values()])
            gdf = add_gadm_units(gdf, {code: (*entry[1:3], self._division_on_land(area[entry[3]]))
                                       for code, entry in lacked.items()})
        # Ground a law moved between two units that GADM still files under the giver (`GADM_GROUND_MOVED`).
        moves = {receiver: (giver, self._ground_clip(receiver, clip))
                 for receiver, (giver, clip) in GADM_GROUND_MOVED.items() if receiver.split(".")[0] == iso3}
        if moves:
            gdf = move_gadm_ground(gdf, moves)
        # Ground the country holds that GADM leaves in no unit (`GADM_GROUND_ADDED`), given to the unit administering it.
        added = {receiver: self._added_ground(receiver, source)
                 for receiver, (source, _points) in GADM_GROUND_ADDED.items() if receiver.split(".")[0] == iso3}
        if added:
            gdf = add_gadm_ground(gdf, added, self.published_outline(iso3), iso3)
        # Parts on another country's ground, and islands GADM lacks (`GADM_PARTS_DROPPED`, `GADM_ISLANDS_FROM_OVERTURE`).
        gdf = self._gadm_part_repairs(gdf, iso3, 1)
        self._adm1[iso3] = gdf
        return gdf

    def _division_on_land(self, area: BaseGeometry) -> BaseGeometry:
        """An Overture division's area, sea included, cut to Overture's base land (`overture_land_cut`)."""
        return overture_land_cut({"": [area]}, read_overture_coast(area.bounds, self.overture_dir))[""]

    def _gadm_filed_in(self, iso3: str) -> gpd.GeoDataFrame:
        """The first level of a country GADM files inside another country's file (`GADM_FILED_IN`): the children of
        the unit that is the country, from the holder's level-2 layer, read as a first level - each column of the
        level (`GID_2`, `NAME_2`, `NL_NAME_2`, `ENGTYPE_2` ...) under the first level's name (`GID_1`, `NAME_1` ...),
        the parent's own columns (its `GID_1`, `NAME_1`, `NL_NAME_1`) dropped, `GID_0` and `COUNTRY` as the file
        writes them. Units sharing a GID are joined, as `adm2` joins them. **Raises LookupError** where the unit has
        no children, or where a child's GID does not carry the country's code: the codes are the cards' identity, and
        rewriting one would be a judgement no row made."""
        parent = GADM_FILED_IN[iso3]
        holder = parent.split(".")[0]
        gpkg = self.data_dir / f"gadm41_{holder}.gpkg"
        self._fetch(GADM_URL_TEMPLATE.format(iso3=holder), gpkg)
        layers = [name for name, _ in pyogrio.list_layers(gpkg)]
        found = [name for name in layers if GADM_ADM2_LAYER_RE.search(name)]
        if not found:
            raise LookupError(f"{iso3}: GADM's {holder} file has no second-level layer to read the units under "
                              f"{parent} from (layers present: {', '.join(layers)})")
        gdf = gpd.read_file(gpkg, layer=found[0], engine="pyogrio")
        gdf = gdf[gdf["GID_1"].map(_text) == parent]
        gdf = drop_unidentified(gdf, "GID_2")
        if gdf.empty:
            raise LookupError(f"{iso3}: GADM's {holder} file has no second-level unit under {parent} "
                              f"(boundaries.GADM_FILED_IN)")
        gids = gdf["GID_2"].map(normalise_gid)
        foreign = sorted({g for g in gids if not g.startswith(iso3 + ".")})
        if foreign:
            raise LookupError(f"{iso3}: GADM files the units under {parent} as {', '.join(foreign)}, which do not "
                              f"carry the code {iso3}, so they cannot be {iso3}'s cards as they are")
        gdf = gdf.drop(columns=[c for c in gdf.columns if c.endswith("_1")])
        gdf = gdf.rename(columns={c: c[:-2] + "_1" for c in gdf.columns if c.endswith("_2")})
        gdf["GID_1"] = gids.values
        if not gdf["GID_1"].is_unique:
            gdf = gdf.dissolve(by="GID_1", as_index=False, sort=True)
        return gdf.reset_index(drop=True)

    def _gadm_part_repairs(self, gdf: gpd.GeoDataFrame, iso3: str, level: int) -> gpd.GeoDataFrame:
        """``gdf`` (GADM's units of ``iso3`` at ``level``) with the rows of `GADM_PARTS_DROPPED`,
        `GADM_ISLANDS_FROM_OVERTURE` and `GADM_BORDER_FROM_OVERTURE` naming a unit of that level applied: the parts
        dropped first, then the islands, from the country's Overture counties or from Overture's `base` land as each
        entry's source says, then the border ground, from the counties (each read only where an entry names it)."""
        gdf = drop_gadm_parts(gdf, iso3, level)
        entries = gadm_island_entries(iso3, level)
        land = {gid: entry for gid, entry in entries.items() if entry[0] == GADM_ISLANDS_LAND}
        rest = {gid: entry for gid, entry in entries.items() if gid not in land}
        if rest:
            gdf = add_gadm_islands(gdf, iso3, rest, list(self.admin2_ovt(iso3).geometry))
        if land:
            coast = [g for bbox in island_land_boxes(land) for g in self.overture_coast(bbox)]
            gdf = add_gadm_islands(gdf, iso3, land, coast)
        border = gadm_border_entries(iso3, level)
        if border:
            gdf = add_gadm_border(gdf, iso3, border, list(self.admin2_ovt(iso3).geometry))
        return gdf

    def adm1_cards(self, iso3: str) -> gpd.GeoDataFrame:
        """`adm1`, keyed on the **card codes**: a unit `gadm_iso.tsv` re-keys (ruled 2026-10-21 by Jens
        Nordmark (@nordmarj)) under its ISO 3166-2 code, every other under its GID; index and ``GID_1``
        alike, the GID kept in ``GADM_GID_1``. Rows, columns and geometry are `adm1`'s, in its order, so a
        map draws the same pixels; only the keys a card is looked up by differ. **The one exception is a card that is
        several of GADM's units** (`GADM_JOINED`), which stands in their place (`join_gadm`).

        `adm1` stays keyed on GIDs: the agreement, the crosswalk, the carving, the refiling and the ground
        moves all act on GADM's own units. Every card path reads this one (`_adm1_record`, `context`,
        `subdivision_frame`, `_source_frame`, `adm1_codes`). The country's own frame where none is re-keyed.
        """
        if iso3 not in self._adm1_cards:
            from . import gadmiso

            frame = self.adm1(iso3)
            joined = {code: entry[1:] for code, entry in GADM_JOINED.items() if entry[0] == iso3}
            if joined:
                frame = join_gadm(frame, joined)
            to_card = gadmiso.tables()[1]
            if not any(g in to_card for g in frame.index):
                self._adm1_cards[iso3] = frame
            else:
                cards = frame.copy()
                gids = [str(g) for g in frame.index]
                cards["GADM_GID_1"] = gids
                codes = [to_card.get(g, g) for g in gids]
                cards["GID_1"] = codes
                cards.index = pd.Index(codes, name=frame.index.name)
                self._adm1_cards[iso3] = cards
        return self._adm1_cards[iso3]

    def adm2(self, iso3: str) -> gpd.GeoDataFrame:
        """Second-level subdivisions of one country, indexed by GID_2.

        GADM only. GID_2 is its identity scheme and neither of the other two sources has
        an equivalent - geoBoundaries ships ADM2 files but keys them on shapeISO, which
        at that depth is mostly absent.
        """
        if iso3 in self._adm2:
            return self._adm2[iso3]

        gadm_code = GADM_CODE_ALIASES.get(iso3, iso3)
        gpkg = self.data_dir / f"gadm41_{gadm_code}.gpkg"
        self._fetch(GADM_URL_TEMPLATE.format(iso3=gadm_code), gpkg)

        layers = [name for name, _ in pyogrio.list_layers(gpkg)]
        found = [name for name in layers if GADM_ADM2_LAYER_RE.search(name)]
        if not found:
            raise LookupError(
                f"{iso3} has no second-level subdivision layer in GADM "
                f"(layers present: {', '.join(layers)})."
            )
        gdf = gpd.read_file(gpkg, layer=found[0], engine="pyogrio")
        gdf = drop_unidentified(gdf, "GID_2")
        # Both columns: GID_2 is the identity, GID_1 is the parent `adm2_codes` filters on,
        # and a parent code that still said `XKO.1_1` would match nothing once level 1
        # emits `KOS.1_1`.
        for column in ("GID_1", "GID_2"):
            if column in gdf.columns:
                gdf[column] = gdf[column].map(
                    normalise_gid).map(lambda g: to_project_gid(g, iso3))
        if not gdf["GID_2"].is_unique:
            gdf = gdf.dissolve(by="GID_2", as_index=False, sort=True)
        gdf = gdf.set_index("GID_2", drop=False)
        # Parts on another country's ground, and islands GADM lacks, as on the first level (`_gadm_part_repairs`).
        gdf = self._gadm_part_repairs(gdf, iso3, 2)
        self._adm2[iso3] = gdf
        return gdf

    def adm3(self, iso3: str) -> gpd.GeoDataFrame:
        """Third-level subdivisions of one country, indexed by GID_3 - GADM only, read for a unit a decree
        carved out of them (`GADM_CARVED`). A file with no third level refuses, never falls back."""
        if iso3 in self._adm3:
            return self._adm3[iso3]
        gadm_code = GADM_CODE_ALIASES.get(iso3, iso3)
        gpkg = self.data_dir / f"gadm41_{gadm_code}.gpkg"
        self._fetch(GADM_URL_TEMPLATE.format(iso3=gadm_code), gpkg)
        layers = [name for name, _ in pyogrio.list_layers(gpkg)]
        found = [name for name in layers if GADM_ADM3_LAYER_RE.search(name)]
        if not found:
            raise LookupError(f"{iso3} has no third-level subdivision layer in GADM (layers present: {', '.join(layers)}).")
        gdf = gpd.read_file(gpkg, layer=found[0], engine="pyogrio")
        gdf = drop_unidentified(gdf, "GID_3")
        for column in ("GID_1", "GID_2", "GID_3"):
            if column in gdf.columns:
                gdf[column] = gdf[column].map(normalise_gid).map(lambda g: to_project_gid(g, iso3))
        if not gdf["GID_3"].is_unique:
            gdf = gdf.dissolve(by="GID_3", as_index=False, sort=True)
        gdf = gdf.set_index("GID_3", drop=False)
        self._adm3[iso3] = gdf
        return gdf

    def adm2_codes(self, parent: RegionCode) -> list[RegionCode]:
        """Every second-level code under a country or under one first-level subdivision.

        Refuses a stale country here as well as in the record, so expanding one reports a
        single problem against the code that was asked for rather than the same sentence
        once per child.
        """
        if self.subdivision_source(parent.country) != "gadm":
            raise LookupError(
                f"level 2 needs {parent.country} to use GADM at level 1 as well - it is set to "
                f"{self.subdivision_source(parent.country)!r}, whose codes are a different scheme "
                f"entirely, so the parent would not be the same region as the level-1 card for it. "
                f"Set {parent.country} = \"gadm\" in the subdivision-source file to enable it"
            )
        if parent.country in self.gadm_adm1_stale:
            raise LookupError(
                f"GADM's first-level subdivisions of {parent.country} are not current, so a "
                f"second-level card would be framed on a region that no longer exists; "
                f"level 2 is unavailable for this country"
            )
        gdf = self.adm2(parent.country)
        keep = gdf["GID_2"].astype(str)
        if parent.level is Level.ADM1:
            from . import gadmiso

            keep = keep[gdf["GID_1"].astype(str) == gadmiso.gid_of(parent.value)]
        return [
            RegionCode(value=str(gid), level=Level.ADM2, country=parent.country)
            for gid in keep.tolist()
        ]

    def _refuse_if_no_subdivisions(self, iso3: str) -> None:
        """Every dataset is out of date for this country, so no card can be honest."""
        if iso3 in self.no_subdivisions:
            raise LookupError(
                f"{iso3} has no subdivision set that any dataset holds correctly, so its "
                f"subdivisions are not rendered - see the `no_subdivisions` list in subdivision_sources.toml"
            )

    def adm1_codes(self, iso3: str, source: str = "gadm") -> list[RegionCode]:
        """Every first-level code of a country, in dataset order, from the chosen source.

        Used to expand ``--level 1``. The three sources do not agree on which tier is the
        first level - see ``NE_ADMIN1_URL`` - so which one a country uses is policy, and
        lives in the subdivision-source file rather than here.
        """
        self._refuse_if_no_subdivisions(iso3)
        readers = self._iso_readers()
        if source in readers:
            rows = readers[source](iso3)
            found = [
                RegionCode(value=str(code), level=Level.ADM1, country=iso3)
                for code in rows.index.tolist()
            ]
        else:
            found = [
                RegionCode(value=str(gid), level=Level.ADM1, country=iso3)
                for gid in self.adm1_cards(iso3)["GID_1"].tolist()
            ]
        # The cards of a second tier on the level (`TIER_UNITS`: Palestine's West Bank and Gaza beside its
        # governorates), each drawn from its own dataset, after the country's own first level.
        found += [RegionCode(value=value, level=Level.ADM1, country=iso3)
                  for value in TIER_UNITS if self._country_of(value) == iso3 and value not in found]
        # The second-level cards (`second_level_units.tsv`: Belgium's provinces), drawn apart as a tier of their own.
        from . import secondlevel

        found += [RegionCode(value=unit.code, level=Level.ADM1, country=iso3)
                  for unit in secondlevel.of_country(iso3) if unit.code not in found]
        # The claimant-subdivision cards (`CLAIMANT_UNITS`) after the dataset's own, whatever it is:
        # a first level of the claimant's by its own law, drawn from another dataset's ground.
        return found + self.claimant_codes(iso3)

    def claimant_codes(self, iso3: str) -> list[RegionCode]:
        """The claimant-subdivision cards of one claimant (`CLAIMANT_UNITS`), sorted by code."""
        return [RegionCode(value=value, level=Level.ADM1, country=iso3)
                for value, unit in sorted(CLAIMANT_UNITS.items()) if unit.claimant == iso3]

    # --- exclusive economic zones ----------------------------------------

    def eez(self) -> gpd.GeoDataFrame:
        """The EEZ table, indexed by territory ISO3. Never fetched, only read."""
        if self._eez is not None:
            return self._eez
        if self.eez_path is None:
            raise FileNotFoundError("no EEZ dataset configured ([paths].eez)")

        source = self._eez_source(self.eez_path)
        gdf = gpd.read_file(source, engine="pyogrio")
        missing = {EEZ_TERRITORY_COLUMN, "POL_TYPE"} - set(gdf.columns)
        if missing:
            raise LookupError(
                f"{self.eez_path} is not a Marine Regions EEZ dataset "
                f"(missing column(s): {', '.join(sorted(missing))})"
            )
        self._eez_all = gdf
        gdf = gdf[gdf["POL_TYPE"] == EEZ_POLICY_TYPE].copy()
        gdf[EEZ_CARD_COLUMN] = gdf[EEZ_TERRITORY_COLUMN]
        unkeyed = gdf[EEZ_CARD_COLUMN].isna()
        if unkeyed.any():
            gdf.loc[unkeyed, EEZ_CARD_COLUMN] = self._cards_for_zones(gdf.loc[unkeyed].geometry)
        gdf = gdf[gdf[EEZ_CARD_COLUMN].notna()]
        self._eez = gdf
        return gdf

    def _cards_for_zones(self, zones: gpd.GeoSeries) -> list[str | None]:
        """For each zone with no territory code, the country card it belongs to, or None.

        A card is the zone's when at least `EEZ_UNKEYED_MIN_SHARE` of its land lies within
        `EEZ_UNKEYED_REACH_KM` of the zone; of several, the smallest - the island, not a
        continent that happens to reach the same water. Never by name: see EEZ_CARD_COLUMN.
        """
        from .codes import parse_one

        a2 = self.alpha2_to_alpha3()
        cards = []
        for code in self.level0_codes():
            if (code in ANTARCTIC_SECTORS or code in OVERTURE_LAND_UNITS or code in NE_BREAKAWAY_UNITS
                    or code in NE_GEOGRAPHY_UNITS):
                # A geography-region card (`NE_GEOGRAPHY_UNITS`) is read for its own card only and lies on
                # the high seas, so it takes no zone either.
                # A claim's land is Antarctica's, already a card here, and so is the unclaimed land;
                # drawing a share of it twice must not let the smaller copy take a zone from every
                # other map's world. Rockall's is the United Kingdom's in Natural Earth, the same way,
                # and a breakaway state's is the recognised state's (`NE_BREAKAWAY_UNITS`).
                continue
            try:
                # Natural Earth's outline, never the level-0 table's: which card an unkeyed zone
                # belongs to is part of every map's world, and the table must not reach it.
                cards.append((code, self.natural_earth_geometry(parse_one(code, a2).value)))
            except Exception:  # noqa: BLE001 - a card that cannot be read claims no water
                continue
        cards_eq = gpd.GeoSeries([g for _, g in cards], crs="EPSG:4326").to_crs(EQUAL_AREA)
        lands = list(zip([code for code, _ in cards], cards_eq))
        return [card_for_zone(zone, lands) for zone in zones.to_crs(EQUAL_AREA)]


    def _eez_source(self, path: Path) -> Path:
        """Accept the downloaded zip, the extracted directory, or the file itself."""
        if path.is_dir():
            candidates = sorted(path.rglob("*.gpkg")) or sorted(path.rglob("*.shp"))
            if not candidates:
                raise FileNotFoundError(f"no .gpkg or .shp inside {path}")
            return candidates[0]
        if path.suffix.lower() == ".zip":
            extracted = path.with_suffix("")
            if not extracted.exists():
                with zipfile.ZipFile(path) as zf:
                    zf.extractall(path.parent)
            return self._eez_source(extracted)
        if not path.exists():
            raise FileNotFoundError(f"EEZ dataset not found: {path}")
        return path

    def eez_geometry(self, iso3: str) -> BaseGeometry | None:
        """One country's waters, unioned. Kiribati arrives as three island groups. With the contested and
        joint seas the card holds (`held_seas`)."""
        gdf = self.eez()
        rows = gdf[gdf[EEZ_CARD_COLUMN] == iso3]
        held = self.held_seas(iso3)
        if rows.empty:
            return held
        zone = rows.geometry.make_valid().union_all()
        return zone if held is None else make_valid(union_all([zone, held]))

    def held_sea_rows(self, iso3: str) -> list[int]:
        """The MRGIDs `disputed_seas.tsv` gives this card, in MRGID order."""
        return sorted(m for m, row in self.disputed_seas.items() if iso3 in row["_held"])

    def held_seas(self, iso3: str) -> BaseGeometry | None:
        """The contested and joint seas this card holds (`disputed_seas.tsv`), unioned, or None.

        Joined on the MRGID alone. The table must answer every row of the dataset that is not a 200NM
        zone, with the type it was ruled on: a new edition that adds, drops or retypes one stops the
        run, so a contested sea is never tinted, nor left out, unread."""
        if not self.disputed_seas or self.eez_path is None:
            return None
        self.eez()
        others = self._eez_all[self._eez_all["POL_TYPE"] != EEZ_POLICY_TYPE]
        found = {int(m): t for m, t in zip(others["MRGID"], others["POL_TYPE"])}
        problems = [f"MRGID {m} ({row['geoname']}) is not in {self.eez_path}" for m, row in self.disputed_seas.items()
                    if m not in found]
        problems += [f"MRGID {m} is a {found[m]!r} row; {DISPUTED_SEAS_FILE} ruled it as {row['pol_type']!r}"
                     for m, row in self.disputed_seas.items() if m in found and found[m] != row["pol_type"]]
        problems += [f"MRGID {m}, a {t!r} row of {self.eez_path}, has no row in {DISPUTED_SEAS_FILE}"
                     for m, t in found.items() if m not in self.disputed_seas]
        if problems:
            raise LookupError("; ".join(problems))
        mine = self.held_sea_rows(iso3)
        if not mine:
            return None
        rows = others[others["MRGID"].astype(int).isin(mine)]
        return make_valid(rows.geometry.make_valid().union_all())

    def own_waters(self, iso3: str) -> BaseGeometry | None:
        """A country's zone and the internal waters its land and zone enclose - what a card tints.

        Ruled 2026-09-25 by Jens Nordmark (@nordmarj): internal waters are tinted like the
        zone. The dataset's zones start at a state's baselines, so the water behind them was
        white inside a tinted sea - Turkmenistan's Garabogazkol, Japan's Seto Inland Sea,
        Canada's Arctic channels, Chile's fjords, 146 countries in all. The card already tints a
        region's own lakes in the same colour, so one colour now means one thing: water this
        region owns. `eez_geometry` stays the dataset's zone for everything else.
        """
        if iso3 in self._own_waters:
            return self._own_waters[iso3]
        if iso3 in TERRITORIAL_SEA_NM:
            # A territorial sea and no zone (`TERRITORIAL_SEA_NM`): the land's band, its card only.
            land = self.country_geometry(iso3)
            result = None if land is None or land.is_empty else                 territorial_sea(land, TERRITORIAL_SEA_NM[iso3])
            self._own_waters[iso3] = result
            return result
        zone = self.eez_geometry(iso3)
        result = zone
        if zone is not None and not zone.is_empty:
            water = self.internal_water(iso3)
            if water is not None and not water.is_empty:
                result = make_valid(union_all([zone, water]))
        self._own_waters[iso3] = result
        return result

    def unheld_zones(self) -> gpd.GeoDataFrame:
        """The rows of the EEZ table no card holds (`card_for_zone`), which `eez` leaves out: a sovereign's outlying
        zones. Tinted where `outlying_zones` says; their borders drawn by `src/zoneborders.py`."""
        held = self.eez()
        zones = self._eez_all
        return zones[(zones["POL_TYPE"] == EEZ_POLICY_TYPE) & zones[EEZ_TERRITORY_COLUMN].isna()
                     & ~zones.index.isin(held.index)]

    def outlying_zone_join(self) -> list[tuple[BaseGeometry, str, BaseGeometry]]:
        """``[(zone, card, islands)]``, lon/lat: every zone no card holds (`card_for_zone`), the country
        card it is tinted on where the card shows its islands, and those islands (`zone_islands`).
        A zone with no island on any card - Serrana, Quitasueno - is left out. Joined on Natural
        Earth's outlines, as `_cards_for_zones` joins, never on `ISO_SOV1`; computed once per store."""
        if self._outlying_join is not None:
            return self._outlying_join
        if self.eez_path is None:
            self._outlying_join = []
            return self._outlying_join
        zones = self.unheld_zones()
        joined: list[tuple[BaseGeometry, str, BaseGeometry]] = []
        if zones.empty:
            self._outlying_join = joined
            return joined
        from shapely import get_parts as _get_parts

        codes, parts = [], []
        for code in self.level0_codes():
            if (code in ANTARCTIC_SECTORS or code in OVERTURE_LAND_UNITS or code in NE_BREAKAWAY_UNITS
                    or code in NE_GEOGRAPHY_UNITS):
                continue                      # as `_cards_for_zones`: another card's land drawn twice
            try:
                land = self.natural_earth_geometry(code)
            except Exception:  # noqa: BLE001 - a card that cannot be read holds no island
                continue
            codes.append(code)
            parts.append([make_valid(p) for p in _get_parts(land)])
        # Each part projected on its own, so an index names the same part in both.
        flat = [p for own in parts for p in own]
        flat_eq = list(gpd.GeoSeries(flat, crs="EPSG:4326").to_crs(EQUAL_AREA).make_valid()) if flat else []
        lands, at = [], 0
        for code, own in zip(codes, parts):
            lands.append((code, flat_eq[at:at + len(own)]))
            at += len(own)
        by_code = dict(zip(codes, parts))
        for zone, zone_eq in zip(zones.geometry.make_valid(), zones.geometry.to_crs(EQUAL_AREA).make_valid()):
            code, found = zone_islands(zone_eq, lands)
            if code is not None:
                joined.append((zone, code, union_all([by_code[code][i] for i in found])))
        self._outlying_join = joined
        return joined

    def outlying_zones(self, code: RegionCode) -> list[tuple[BaseGeometry, BaseGeometry]]:
        """``[(zone, island)]``, lon/lat: the zones no card holds that this card tints where it shows
        the island. A country card's are the zones `outlying_zone_join` gives it; a subdivision
        `SUBDIVISION_OWN_ZONES` lists takes the zone whose island lies in its own land, the land its
        island (the Oecusse exception); every other card has none."""
        if code.is_country:
            return [(zone, islands) for zone, card, islands in self.outlying_zone_join() if card == code.value]
        if code.value not in SUBDIVISION_OWN_ZONES:
            return []
        land = make_valid(self.drawn_geometry(code, self.record(code).geometry))
        return [(zone, land) for zone, card, islands in self.outlying_zone_join()
                if card == code.country and make_valid(islands).intersects(land)]

    def reefs_for(self, code: RegionCode) -> BaseGeometry | None:
        """A bank's reef, lon/lat (ruled 2026-10-16 by Jens Nordmark (@nordmarj)): where the card's land is under
        `REEF_CARD_MAX_KM2`, every Overture reef polygon within `REEF_REACH_KM` of it, unioned; None for
        every other card, or where none is near. Measured in a projection centred on the land."""
        import math

        from wif_map import render

        if code.value in self._reefs:
            return self._reefs[code.value]
        result = None
        if self.land_area_km2(code) < REEF_CARD_MAX_KM2:
            land = make_valid(self.drawn_geometry(code, self.record(code).geometry))
            x0, y0, x1, y1 = land.bounds
            dlat = 1.2 * REEF_REACH_KM / 110.0
            dlon = 1.2 * REEF_REACH_KM / (110.0 * max(0.05, math.cos(math.radians(max(abs(y0), abs(y1))))))
            candidates = read_overture_reefs((x0 - dlon, y0 - dlat, x1 + dlon, y1 + dlat), self.overture_dir)
            if candidates:
                crs = render.projection_for(land)
                projected = gpd.GeoSeries([land, *candidates], crs="EPSG:4326").to_crs(crs).make_valid()
                near = [g for g, p in zip(candidates, projected.values[1:])
                        if p.distance(projected.values[0]) <= REEF_REACH_KM * 1000.0]
                # A card drawn from Overture's cays (`OVERTURE_CARD_LAND`): Natural Earth's own speck is
                # the card's ground misplaced, never other land beside it.
                own = self.natural_earth_geometry(code.value) if code.value in OVERTURE_CARD_LAND else None
                if near and not self._other_land_near(land, crs, (x0 - dlon, y0 - dlat, x1 + dlon, y1 + dlat),
                                                      own):
                    result = make_valid(union_all([make_valid(g) for g in near]))
        self._reefs[code.value] = result
        return result

    def _other_land_near(self, land: BaseGeometry, crs: str, window: tuple,
                         own: BaseGeometry | None = None) -> bool:
        """Whether any land of the world layer other than ``land`` itself lies within `REEF_REACH_KM` of
        it: a bank stands alone, and a reef beside other land - a Nauru district's, the island's fringing
        reef - is not the card's to draw."""
        from shapely.geometry import box as _box

        world = self.countries()
        rows = [make_valid(g) for g in world.geometry.values
                if g is not None and not g.is_empty and boxes_and_shapes_meet_lonlat(g, _box(*window))]
        if not rows:
            return False
        others = make_valid(make_valid(union_all(rows)).intersection(_box(*window)).difference(land))
        if own is not None and not own.is_empty:
            others = make_valid(others.difference(make_valid(own)))
        if others.is_empty:
            return False
        projected = gpd.GeoSeries([land, others], crs="EPSG:4326").to_crs(crs).make_valid()
        return bool(projected.iloc[0].distance(projected.iloc[1]) <= REEF_REACH_KM * 1000.0)

    def internal_water(self, iso3: str) -> BaseGeometry | None:
        """The internal waters a country's card tints beside its zone, without the zone.

        None where there is no EEZ dataset, no zone or no land - then the card tints none, and
        `subdivision_water.tsv` cuts nothing either, since what it cuts is defined as this.
        """
        if iso3 in self._internal_water:
            return self._internal_water[iso3]
        water = None
        zone = self.eez_geometry(iso3) if self.eez_path is not None else None
        if zone is not None and not zone.is_empty:
            try:
                land = self.record(RegionCode(value=iso3, level=Level.COUNTRY, country=iso3)).geometry
            except Exception:  # noqa: BLE001 - no land to enclose anything with
                land = None
            if land is not None and not land.is_empty:
                others = self._eez_all
                own_rows = ((others[EEZ_TERRITORY_COLUMN] == iso3) & (others["POL_TYPE"] == EEZ_POLICY_TYPE)) \
                    | others["MRGID"].astype(int).isin(self.held_sea_rows(iso3))
                claimed = self.eez()
                claimed_own = claimed.index[claimed[EEZ_CARD_COLUMN] == iso3]
                blockers = [g for g in others.loc[~own_rows & ~others.index.isin(claimed_own)].geometry]
                blockers += list(self.countries().geometry)
                reach = ZONE_HOLE_REACH_NM * NAUTICAL_MILE_M if iso3 in self.zone_hole_countries else None
                water = internal_waters(land, zone, blockers, reach)
        self._internal_water[iso3] = water
        return water

    def tinted_water(self, iso3: str) -> BaseGeometry | None:
        """All the water a country's card shows in its own tint: its zone and its internal waters, less
        the card's own land, which is drawn over them. None where the card tints none."""
        if iso3 not in self._tinted_water:
            zone = self.eez_geometry(iso3) if self.eez_path is not None else None
            tinted = [make_valid(g) for g in (self.internal_water(iso3), zone) if g is not None and not g.is_empty]
            land = self.record(RegionCode(value=iso3, level=Level.COUNTRY, country=iso3)).geometry if tinted else None
            self._tinted_water[iso3] = (make_valid(make_valid(union_all(tinted)).difference(make_valid(land)))
                                        if tinted else None)
        return self._tinted_water[iso3]

    # --- subdivision water (`subdivision_water.tsv`) ------------------------

    def subdivision_water_pieces(self, code: RegionCode | str, geometry: BaseGeometry) -> BaseGeometry | None:
        """The pieces of a listed card's polygon that its row names, which its country's card tints
        as internal water, or draws as sea where the row says so (`from`), unioned, in lon/lat.

        A piece is a connected part of (polygon intersect internal water), or of the polygon less the land
        of the released cards above it (`_land_above`); the row's `points` name the ones that are its water
        body. A row whose `within` is `zone` is measured on all the water its country's card tints
        (`tinted_water`). None where no EEZ dataset defines the waters.
        **Raises** where a point lies in no piece, or in one under the row's floor (the default
        `SUBDIVISION_WATER_MIN_KM2`, else the one its `floor` column names with a person's ruling):
        the data has moved under the row, and cutting whatever the point now falls in would be a guess.
        """
        from shapely import get_parts
        from shapely.geometry import Point

        value = code.value if isinstance(code, RegionCode) else str(code)
        row = self.subdivision_water.get(value)
        if row is None:
            return None
        if row.get("from") == SUBDIVISION_WATER_SEA:
            inside, kind = make_valid(geometry), "sea"
            for land in self._land_above(value, row["country"]):
                inside = make_valid(inside.difference(land))
        else:
            water, kind = ((self.tinted_water(row["country"]), "zone") if row.get("within")
                           else (self.internal_water(row["country"]), "internal-water"))
            if water is None or water.is_empty:
                return None
            inside = make_valid(make_valid(geometry).intersection(water))
        parts = [p for p in get_parts(inside) if p.geom_type == "Polygon" and not p.is_empty]
        areas = list(gpd.GeoSeries(parts, crs="EPSG:4326").to_crs(EQUAL_AREA).area / 1e6) if parts else []
        floor = row.get("_floor", SUBDIVISION_WATER_MIN_KM2)
        kept, problems = [], []
        for lon, lat in row["_points"]:
            point = Point(lon, lat)
            hit = [(p, a) for p, a in zip(parts, areas) if p.covers(point)]
            if not hit:
                problems.append(f"{lon:g} {lat:g} lies in none of its {kind} pieces")
            elif hit[0][1] < floor:
                problems.append(f"{lon:g} {lat:g} lies in a piece of {hit[0][1]:.1f} km2, under "
                                f"{floor:g}")
            elif not any(hit[0][0] is p for p in kept):
                kept.append(hit[0][0])
        if problems:
            raise LookupError(
                f"{value} in {SUBDIVISION_WATER_FILE}: " + "; ".join(problems)
                + " - the data changed under the row; re-measure it or remove the row")
        if not kept:
            return None
        return make_valid(union_all([p.buffer(SUBDIVISION_WATER_SEA_JOIN) for p in kept] if kind == "sea" else kept))

    def _land_above(self, code: str, iso3: str) -> list[BaseGeometry]:
        """The land of the released cards a subdivision lies inside, as they draw it: its country's card and, for a
        second-level card, its first-level card."""
        from . import secondlevel

        out = [make_valid(self.record(RegionCode(value=iso3, level=Level.COUNTRY, country=iso3)).geometry)]
        parent = secondlevel.region_of(code)
        if parent is not None and parent != code:
            above = RegionCode(value=parent, level=Level.ADM1, country=iso3)
            out.append(make_valid(self.drawn_geometry(above, self.record(above).geometry)))
        return out

    def drawn_geometry(self, code: RegionCode | str, geometry: BaseGeometry) -> BaseGeometry:
        """What a map draws of a region: its polygon, clipped to its country card's outline where
        `subdivision_trim.tsv` lists the country (`trimmed_geometry`), less the water
        `subdivision_water.tsv` names.

        Every other code, and every run without an EEZ dataset, gets ``geometry`` back unchanged -
        the same object. A listed card with nothing to cut is refused, loudly: the table would be
        naming a lagoon the data no longer draws, and a key saying the cut was made would lie.
        """
        value = code.value if isinstance(code, RegionCode) else str(code)
        geometry = self.trimmed_geometry(code, self.land_geometry(code, geometry))
        if value not in self.subdivision_water or self.eez_path is None:
            return geometry
        if value not in self._water_cut:
            pieces = self.subdivision_water_pieces(value, geometry)
            if pieces is None or pieces.is_empty:
                raise LookupError(
                    f"{value} is listed in {SUBDIVISION_WATER_FILE} but its country has no internal "
                    f"waters to cut - is the EEZ dataset the one the row was measured on?")
            self._water_cut[value] = make_valid(make_valid(geometry).difference(pieces))
        return self._water_cut[value]

    # --- subdivision trim (`subdivision_trim.tsv`) -----------------------------------

    def _country_of(self, code: RegionCode | str) -> str:
        """The alpha-3 a subdivision code belongs to: a GADM GID's prefix, an ISO 3166-2 code's
        country through the alpha-2 table (the register where Natural Earth lacks it)."""
        if isinstance(code, RegionCode):
            return code.country
        value = str(code)
        if re.match(r"^[A-Z]{3}\.", value):
            return value[:3]
        alpha2 = value.split("-")[0]
        try:
            found = self.alpha2_to_alpha3().get(alpha2, "")
        except (FileNotFoundError, LookupError, RuntimeError):
            found = ""
        if not found:
            import pycountry

            country = pycountry.countries.get(alpha_2=alpha2)
            found = country.alpha_3 if country else ""
        return found

    def trimmed_geometry(self, code: RegionCode | str, geometry: BaseGeometry) -> BaseGeometry:
        """A subdivision's polygon clipped to its country card's outline, where its country is
        listed in `subdivision_trim.tsv`; ``geometry`` itself, the same object, everywhere else.

        The outline is the one the country card draws (`country_geometry`: the level-0 table's
        where it names the country, else Natural Earth's). **Raises** where a listed country's
        subdivision keeps nothing - a card with no ground of its own is a data change to look at,
        not a card to draw empty.
        """
        if isinstance(code, RegionCode) and code.is_country:
            return geometry
        if not self.subdivision_trim:
            return geometry
        iso3 = self._country_of(code)
        if iso3 not in self.subdivision_trim:
            return geometry
        value = code.value if isinstance(code, RegionCode) else str(code)
        key = (value, id(geometry))
        if key not in self._trimmed:
            outline = self.country_geometry(iso3)
            if outline is None or outline.is_empty:
                raise LookupError(f"{iso3} is listed in {SUBDIVISION_TRIM_FILE} but has no country "
                                  "outline to clip its subdivisions to")
            clipped = _polygonal(make_valid(make_valid(geometry).intersection(make_valid(outline))))
            if clipped is None or clipped.is_empty:
                raise LookupError(f"{value} lies wholly outside {iso3}'s country outline, so "
                                  f"{SUBDIVISION_TRIM_FILE} would leave its card nothing to draw")
            self._trimmed[key] = _without_cut_off(make_valid(geometry), clipped)
        return self._trimmed[key]

    def _trimmed_frame(self, frame: gpd.GeoDataFrame, iso3: str) -> gpd.GeoDataFrame:
        """A country's first-level frame with every row clipped (`trimmed_geometry`); the frame
        itself where the country is not listed. Cached per frame, like `_with_water_cut`."""
        if iso3 not in self.subdivision_trim:
            return frame
        key = (iso3, id(frame))
        if key not in self._trimmed_frames:
            clipped = frame.copy()
            clipped["geometry"] = [self.trimmed_geometry(code, geometry)
                                   for code, geometry in zip(frame.index, frame.geometry)]
            self._trimmed_frames[key] = clipped
        return self._trimmed_frames[key]

    def _drawn_frame(self, frame: gpd.GeoDataFrame, iso3: str) -> gpd.GeoDataFrame:
        """A country's first-level frame as its maps draw it: cut to land where `subdivision_land.tsv`
        lists the country, clipped where `subdivision_trim.tsv` lists it, then cut where
        `subdivision_water.tsv` lists a card."""
        return self._with_water_cut(self._trimmed_frame(self._land_frame(frame, iso3), iso3), iso3)

    # --- subdivision land cut (`subdivision_land.tsv`) -------------------------------

    def _land_for(self, iso3: str) -> BaseGeometry:
        """Natural Earth's land around a listed country: the countries layer's rows that meet the
        country's own first level, joined - the fill every card draws around its subdivisions."""
        if iso3 not in self._land_near:
            from shapely.geometry import box

            frame = self.subdivision_frame(iso3)
            area = box(*frame.total_bounds)
            world = self.countries()
            rows = [make_valid(g) for g in world.geometry[world.geometry.intersects(area)]
                    if g is not None and not g.is_empty]
            if not rows:
                raise LookupError(f"{iso3} is listed in {SUBDIVISION_LAND_FILE} but no Natural Earth "
                                  "land lies around its subdivisions")
            self._land_near[iso3] = make_valid(union_all(rows))
        return self._land_near[iso3]

    def land_geometry(self, code: RegionCode | str, geometry: BaseGeometry) -> BaseGeometry:
        """A subdivision's polygon cut to Natural Earth's land, where its country is listed in
        `subdivision_land.tsv`; ``geometry`` itself, the same object, everywhere else and wherever the
        cut removes less than `SUBDIVISION_LAND_MIN_CUT` of it. Every land piece is kept. **Raises**
        where a listed country's subdivision keeps no land at all."""
        if isinstance(code, RegionCode) and code.is_country:
            return geometry
        if not self.subdivision_land:
            return geometry
        iso3 = self._country_of(code)
        if iso3 not in self.subdivision_land:
            return geometry
        value = code.value if isinstance(code, RegionCode) else str(code)
        key = (value, id(geometry))
        if key not in self._landed:
            whole = make_valid(geometry)
            cut = _polygonal(make_valid(whole.intersection(self._land_for(iso3))))
            if cut is None or cut.is_empty:
                raise LookupError(f"{value} lies wholly off Natural Earth's land, so "
                                  f"{SUBDIVISION_LAND_FILE} would leave its card nothing to draw")
            removed = whole.area - cut.area
            self._landed[key] = geometry if removed <= SUBDIVISION_LAND_MIN_CUT * whole.area else cut
        return self._landed[key]

    def _land_frame(self, frame: gpd.GeoDataFrame, iso3: str) -> gpd.GeoDataFrame:
        """A country's first-level frame with every row cut to land (`land_geometry`); the frame
        itself where the country is not listed. Cached per frame, like `_trimmed_frame`."""
        if iso3 not in self.subdivision_land:
            return frame
        key = (iso3, id(frame))
        if key not in self._landed_frames:
            cut = frame.copy()
            cut["geometry"] = [self.land_geometry(code, geometry)
                               for code, geometry in zip(frame.index, frame.geometry)]
            self._landed_frames[key] = cut
        return self._landed_frames[key]

    def _with_water_cut(self, frame: gpd.GeoDataFrame, iso3: str) -> gpd.GeoDataFrame:
        """A country's first-level frame as a map draws it: every listed card's row cut
        (`drawn_geometry`); the frame itself where the country has none. Cached per frame, so
        the siblings of a country share one frame object."""
        listed = sorted(c for c, row in self.subdivision_water.items() if row["country"] == iso3)
        if not listed or self.eez_path is None:
            return frame
        key = (iso3, id(frame))
        if key not in self._cut_frames:
            cut = frame.copy()
            for code in listed:
                if code in cut.index:
                    cut.loc[code, "geometry"] = self.drawn_geometry(code, frame.loc[code].geometry)
            self._cut_frames[key] = cut
        return self._cut_frames[key]

    def eez_area_km2(self, iso3: str) -> float:
        gdf = self.eez()
        rows = gdf[gdf[EEZ_CARD_COLUMN] == iso3]
        if rows.empty or "AREA_KM2" not in rows.columns:
            return 0.0
        return float(rows["AREA_KM2"].sum())

    def land_area_km2(self, code: RegionCode) -> float:
        """Land area of a region, used to decide whether its waters are worth drawing."""
        geometry = self.record(code).geometry
        return float(gpd.GeoSeries([geometry], crs="EPSG:4326").to_crs(EQUAL_AREA).area.iloc[0]) / 1e6

    # --- lookup -----------------------------------------------------------

    def record(self, code: RegionCode) -> RegionRecord:
        """Resolve one validated code to a full record. Raises LookupError if absent."""
        if not code.is_country:
            self._refuse_if_no_subdivisions(code.country)
        if code.is_country:
            record = self._country_record(code)
        elif code.level is Level.ADM2:
            record = self._adm2_record(code)
        else:
            record = self._adm1_record(code)
        from . import mapparts

        tap_map = mapparts.tap_map_of(code)
        if ((self.uses_panel_water(code) or self.added_lakes_for(code) or tap_map and self.added_lakes_for(tap_map))
                and OVERTURE_WATER_ATTRIBUTION not in record.sources):
            # Its detail panel, its lakes or those of the map its tap card asks on draw Overture's water, and a
            # rendered map needs the attribution.
            record.sources.append(OVERTURE_WATER_ATTRIBUTION)
        return record

    def _country_record(self, code: RegionCode) -> RegionRecord:
        if code.value in ANTARCTIC_SECTORS:
            return self._claim_record(code)
        if code.value in OVERTURE_LAND_UNITS:
            return self._overture_land_record(code)
        if code.value in NE_BREAKAWAY_UNITS:
            return self._breakaway_record(code)
        if code.value in NE_GEOGRAPHY_UNITS:
            return self._geography_record(code)
        row = self._country_row(code.value)
        name = _text(row.get("NAME_EN")) or _text(row.get("NAME")) or code.value
        # Which column names the unit itself depends on the layer the row came from. The
        # countries layer puts it in ADMIN, since every row there is an admin-0 unit; the
        # map units layer puts the *parent* in ADMIN and the unit in GEOUNIT. Neither
        # column works for both, and picking wrong flips a whole class of regions: ADMIN
        # in the map units layer makes French Guiana a country, GEOUNIT in the countries
        # layer makes Tanzania a dependency of the United Republic of Tanzania.
        own_column = "ADMIN" if code.value in self.countries().index else "GEOUNIT"
        own_name = _text(row.get(own_column)) or name
        category, admin = classify(own_name, ne_sovereignty(code.value, _text(row.get("SOVEREIGNT"))),
                                   _text(row.get("TYPE")))
        sovereign = self.sovereign_code(admin)

        geometry = row.geometry
        multi = ISO_MULTI_UNIT.get(code.value)
        if multi:
            # The ISO code covers units Natural Earth files separately. A missing unit
            # code raises, so a wrong entry here fails validation rather than quietly
            # producing a card with half its territory.
            parts = [geometry] + [self.unit_geometry(u) for u in multi["units"]]
            geometry = union_all([p for p in parts if p is not None and not p.is_empty])
            name = multi.get("name", name)
        sources = [NE_ATTRIBUTION]
        if code.value in OVERTURE_CARD_LAND:
            # The card's land is Overture's cays; the world around it Natural Earth's.
            sources = [OVERTURE_LAND_ATTRIBUTION, NE_ATTRIBUTION]
        if code.value in NE_DISPUTED_OUTLINES:
            # The card's own outline is Natural Earth's disputed polygons joined (Western Sahara).
            geometry = self.disputed_outline(code.value)
        if code.value in self.level0.rows:
            # The card's own outline from the dataset `level0_sources.toml` names; every other
            # card still draws Natural Earth's world around it, so both are credited.
            from . import level0 as level0_mod

            geometry = self.level0_geometry(code.value)
            sources = [level0_mod.attribution(self.level0.source(code.value), code.value), NE_ATTRIBUTION]
        if code.value in self.outline_island_countries:
            # The islands its dataset leaves out, under the credits of the datasets that draw them too.
            geometry = self.with_unit_islands(code.value, geometry)
            sources = _unique([*sources, *self._island_credits(code.value)])
        return RegionRecord(
            code=code,
            name_en=name,
            name_native="",
            category=category,
            admin=admin,
            continent=_text(row.get("CONTINENT")),
            geometry=geometry,
            sources=sources,
            sovereign_code=sovereign if sovereign != code.value else "",
        )

    def _claim_record(self, code: RegionCode) -> RegionRecord:
        """An Antarctic claim's card (`ANTARCTIC_CLAIMS`): the claim's land, its claimant as the
        sovereign - so `admin` is the claimant's card name, as for a dependency - and the layer's
        own word for the feature, `Antarctic claim`, as the dataset's category - lowercased, as every
        category cell is (`types.tsv`; the card sentence-cases it back).

        The unclaimed land (`ANTARCTIC_UNCLAIMED`) is read the same way: no claimant, so no sovereign
        and an empty `admin`, as on Antarctica's own card, and `ANTARCTIC_UNCLAIMED_CATEGORY`."""
        row = self._country_row(code.value)
        claimant = _text(row.get("claimant"))
        return RegionRecord(
            code=code,
            name_en=_text(row.get("NAME_EN")) or code.value,
            name_native="",
            category=(_text(row.get("featurecla")) or "Antarctic claim").lower(),
            admin=_text(row.get("SOVEREIGNT")),
            continent=_text(row.get("CONTINENT")),
            geometry=row.geometry,
            # A claim whose land is Overture's (`ANTARCTIC_OVERTURE_LAND`) credits it, and Natural
            # Earth for the world around it, as Rockall's card does.
            sources=([OVERTURE_LAND_ATTRIBUTION, NE_ATTRIBUTION] if code.value in ANTARCTIC_OVERTURE_LAND
                     else [NE_ATTRIBUTION]),
            sovereign_code=claimant,
        )

    def _overture_land_record(self, code: RegionCode) -> RegionRecord:
        """A card drawn from one Overture `base` land polygon (`OVERTURE_LAND_UNITS`): the polygon,
        its sovereign's card as the sovereign - so `admin` is that card's name, as for a dependency -
        and Overture's `class` (`islet`) as the dataset's category, lowercased as every category cell
        is (`types.tsv`)."""
        row = self._country_row(code.value)
        return RegionRecord(
            code=code,
            name_en=_text(row.get("NAME_EN")) or code.value,
            name_native="",
            category=_text(row.get("featurecla")).lower(),
            admin=_text(row.get("SOVEREIGNT")),
            continent=_text(row.get("CONTINENT")),
            geometry=row.geometry,
            sources=[OVERTURE_LAND_ATTRIBUTION, NE_ATTRIBUTION],
            sovereign_code=_text(row.get("sovereign")),
        )

    def _breakaway_record(self, code: RegionCode) -> RegionRecord:
        """A de facto state's card (`NE_BREAKAWAY_UNITS`): its breakaway polygon, **no sovereign** -
        so `admin` is empty and the country tag is its own, as on Somaliland's and Northern Cyprus's
        cards, whose status is the polity type and names no state - and the layer's own word for the
        polygon (`TYPE`: `Breakaway`, `Indeterminate`) as the dataset's category, lowercased as
        every category cell is (`types.tsv`); `regions.tsv` holds the adjudicated one."""
        row = self._country_row(code.value)
        return RegionRecord(
            code=code,
            name_en=_text(row.get("NAME_EN")) or code.value,
            name_native="",
            category=_text(row.get("TYPE")).lower(),
            admin="",
            continent=_text(row.get("CONTINENT")),
            geometry=row.geometry,
            sources=[NE_ATTRIBUTION],
            sovereign_code="",
        )

    def _geography_record(self, code: RegionCode) -> RegionRecord:
        """A card drawn from Natural Earth's geography regions (`NE_GEOGRAPHY_UNITS`): its polygon, **no
        sovereign** - so `admin` is empty and the country tag is its own - and the layer's `FEATURECLA`
        (`Dragons-be-here`) as the dataset's category, lowercased as every category cell is (`types.tsv`);
        `regions.tsv` holds the adjudicated one."""
        row = self._country_row(code.value)
        return RegionRecord(
            code=code,
            name_en=_text(row.get("NAME_EN")) or code.value,
            name_native="",
            category=_text(row.get("featurecla")).lower(),
            admin="",
            continent=_text(row.get("CONTINENT")),
            geometry=row.geometry,
            sources=[NE_ATTRIBUTION],
            sovereign_code="",
        )

    def natural_earth_geometry(self, iso3: str) -> BaseGeometry:
        """A country card's outline as the world layer (`countries`: Natural Earth) draws it, whatever
        `level0_sources.toml` says: the row, plus the units `ISO_MULTI_UNIT` joins to it. Raises LookupError if absent - and for a
        card drawn from Overture (`OVERTURE_LAND_UNITS`), which Natural Earth draws only inside its
        sovereign's polygon."""
        if iso3 in OVERTURE_LAND_UNITS:
            raise LookupError(f"Natural Earth draws no outline of its own for {iso3}; its card is "
                              f"drawn from Overture (OVERTURE_LAND_UNITS)")
        if iso3 in ANTARCTIC_OVERTURE_LAND:
            # Natural Earth's own island, which the claim's card no longer draws.
            return self.antarctic_sectors().loc[iso3].geometry
        if iso3 in OVERTURE_CARD_LAND:
            # Natural Earth's own speck, which the card no longer draws (`OVERTURE_CARD_LAND`).
            return self.countries().loc[iso3].geometry
        geometry = self._country_row(iso3).geometry
        multi = ISO_MULTI_UNIT.get(iso3)
        if multi:
            parts = [geometry] + [self.unit_geometry(u) for u in multi["units"]]
            geometry = union_all([p for p in parts if p is not None and not p.is_empty])
        return geometry

    def level0_geometry(self, iso3: str) -> BaseGeometry:
        """A listed country's outline from its chosen source, read once per store, with the ground it holds
        that the source leaves to nobody or to a claimant given back (`LEVEL0_HELD_GROUND`), and GADM's less the
        parts a row drops (`GADM_PARTS_DROPPED`)."""
        if iso3 not in self._level0_geometry:
            from . import level0 as level0_mod

            source, key = self.level0.source(iso3), self.level0.key(iso3)
            geometry = level0_mod.read(source, self.data_dir, key)
            if source == "gadm":
                frame = gpd.GeoDataFrame(geometry=[geometry], index=[key], crs="EPSG:4326")
                geometry = drop_gadm_parts(frame, key, 0).at[key, "geometry"]
            if iso3 in LEVEL0_HELD_GROUND:
                geometry = self._with_held_ground(iso3, geometry)
            self._level0_geometry[iso3] = geometry
        return self._level0_geometry[iso3]

    def _with_held_ground(self, iso3: str, new: BaseGeometry) -> BaseGeometry:
        """``new`` (a `LEVEL0_HELD_GROUND` country's outline from its source) with the part of Natural Earth's outline
        of it lying in a World Bank NDLSA or in a `held` area of `disputed_areas.tsv` the country holds, joined.
        **Raises LookupError** where a guard point is already in ``new`` (the source draws it: remove the entry) or
        is not in the ground added (the data moved under the entry)."""
        from shapely.geometry import Point

        from . import disputed, worldbank

        old = make_valid(self.natural_earth_geometry(iso3))
        new = make_valid(new)
        wb = worldbank.read_admin0_all(self.data_dir / "worldbank")
        pieces = list(wb.geometry[wb["status"] == worldbank.NDLSA_STATUS])
        features = self.disputed_features()
        pieces += [features[key] for key, row in sorted(self.disputed_areas.items())
                   if row["case"] == disputed.HELD and iso3 in disputed.codes(row["held_by"]) and key in features]
        added = _polygonal(make_valid(old.intersection(make_valid(union_all([make_valid(p) for p in pieces])))
                                      .difference(new)))
        problems = []
        for lon, lat in LEVEL0_HELD_GROUND[iso3]:
            point = Point(lon, lat)
            if new.covers(point):
                problems.append(f"{lon:g} {lat:g} already lies in {iso3}'s outline from {self.level0.source(iso3)} "
                                "(the source draws it: remove the entry)")
            elif added is None or not added.covers(point):
                problems.append(f"{lon:g} {lat:g} is not in the ground given back to {iso3}")
        if problems:
            raise LookupError("boundaries.LEVEL0_HELD_GROUND: " + "; ".join(problems))
        return _polygonal(make_valid(union_all([new, added]))) if added is not None else new

    def _level0_outline(self, source: str, key: str) -> BaseGeometry | None:
        """A neighbour's outline from one source, or None where that source does not draw it."""
        if (source, key) not in self._level0_outlines:
            from . import level0 as level0_mod

            try:
                self._level0_outlines[(source, key)] = level0_mod.read(source, self.data_dir, key)
            except (LookupError, FileNotFoundError, ValueError, OSError, RuntimeError):
                self._level0_outlines[(source, key)] = None
        return self._level0_outlines[(source, key)]

    def _world_without(self, iso3: str) -> gpd.GeoDataFrame:
        """The world layer as `context` draws it for a card of ``iso3``: every row but its own and
        but the units drawn twice (`NE_ALSO_OWN_UNITS`)."""
        world = self.countries()
        copies = (world["also_own"].astype(bool) if "also_own" in world.columns
                  else pd.Series(False, index=world.index))
        return world[(world["iso3"] != iso3) & ~copies]

    def level0_neighbours(self, iso3: str) -> list[str]:
        """The rows Natural Earth draws beside a listed country's old outline, which its gap can
        go to (`level0.neighbours`). From Natural Earth alone, so the parent can key on it."""
        from . import level0 as level0_mod

        return level0_mod.neighbours(self._world_without(iso3), make_valid(self.natural_earth_geometry(iso3)))

    def claimant_geometry(self, value: str) -> BaseGeometry:
        """A claimant-subdivision card's ground (`CLAIMANT_UNITS`), by its recipe, read once per store.
        **Raises LookupError** where the recipe's source is gone or its result does not cover the
        entry's point - the data changed under the table, and drawing whatever is there would be a
        guess."""
        if value not in self._claimant_geometry:
            from shapely.geometry import Point

            unit = CLAIMANT_UNITS[value]
            point = Point(unit.lon, unit.lat)
            if unit.recipe == CLAIM_SUBDIVISION:
                country = self._country_of(unit.source)
                source = RegionCode(value=unit.source, level=Level.ADM1, country=country)
                geometry = make_valid(self.drawn_geometry(source, self.record(source).geometry))
            elif unit.recipe == CLAIM_DISPUTED:
                features = self.disputed_features()
                if unit.source not in features:
                    raise LookupError(f"{value}: {NE_DISPUTED_AREAS} has no BRK_A3 {unit.source}")
                geometry = features[unit.source]
            elif unit.recipe == CLAIM_COUNTRY:
                whole = make_valid(self._country_record(
                    RegionCode(value=unit.source, level=Level.COUNTRY, country=unit.source)).geometry)
                reach = CLAIMANT_LESS_REACH_KM / 111.32
                near = [Point(lon, lat).buffer(reach) for lon, lat in unit.less]
                parts = list(getattr(whole, "geoms", [whole]))
                kept = [p for p in parts if not any(p.intersects(n) for n in near)]
                if unit.less and len(kept) == len(parts):
                    raise LookupError(f"{value}: no part of {unit.source} lies near the points it is to "
                                      f"be drawn less: {unit.less}")
                geometry = make_valid(union_all(kept)) if kept else None
            else:  # pragma: no cover - the table is checked by tests/test_claimant_units.py
                raise LookupError(f"{value}: unknown recipe {unit.recipe!r}")
            if geometry is None or geometry.is_empty or not geometry.covers(point):
                raise LookupError(f"{value}: its {unit.recipe} ground ({unit.source}) does not cover "
                                  f"{unit.lon:g} {unit.lat:g}; the data changed under CLAIMANT_UNITS")
            self._claimant_geometry[value] = geometry
        return self._claimant_geometry[value]

    def _claimant_record(self, code: RegionCode) -> RegionRecord:
        """A claimant-subdivision card (`CLAIMANT_UNITS`): its recipe's ground, its claimant as the
        sovereign - so `admin` is the claimant's card name, as on any of its subdivisions - and the
        table's name and category as the dataset values, which `regions.tsv` adjudicates."""
        unit = CLAIMANT_UNITS[code.value]
        if code.country != unit.claimant:
            raise LookupError(f"{code.value} is a card of {unit.claimant}'s, not of {code.country}'s")
        sources = {CLAIM_SUBDIVISION: [], CLAIM_DISPUTED: [NE_ATTRIBUTION],
                   CLAIM_COUNTRY: [NE_ATTRIBUTION]}[unit.recipe]
        if unit.recipe == CLAIM_SUBDIVISION:
            # The recognised unit's own source, whichever its country uses.
            country = self._country_of(unit.source)
            source = self.subdivision_source(country)
            sources = _unique([*([geoboundaries_attribution(country, 1)] if source == "gb" else
                                 overture_credits(country, 1) if source == "ovt" else
                                 [gadm_attribution(country)] if source == "gadm" else []), NE_ATTRIBUTION])
        parent = ""
        try:
            parent = _text(self._country_row(unit.claimant).get("NAME_EN"))
        except LookupError:  # pragma: no cover - a claimant without its country
            pass
        return RegionRecord(
            code=code,
            name_en=unit.name,
            name_native="",
            category=unit.category,
            admin=parent,
            continent=self._continent_of(unit.claimant),
            geometry=self.claimant_geometry(code.value),
            sources=sorted(set(sources), key=sources.index),
            sovereign_code=unit.claimant,
        )

    def _adm1_record(self, code: RegionCode) -> RegionRecord:
        # A claimant-subdivision card is read by its recipe (`CLAIMANT_UNITS`).
        if code.value in CLAIMANT_UNITS:
            return self._claimant_record(code)
        # A second-level card is read from its tier's frame (`second_level_units.tsv`).
        from . import secondlevel

        if secondlevel.is_unit(code):
            return self._second_level_record(code)
        # A defunct unit is read from the dataset that still draws it (`defunct_drawn_by`), a second tier's card
        # from its own (`TIER_UNITS`); every other code by its shape and its country's source.
        source = self.defunct.get(code.value) or TIER_UNITS.get(code.value)
        if source is None and "-" in code.value:
            source = self.subdivision_source(code.country)
            if source not in ("gb", "gb2", "ovt", "ovt2", "cod", "wb"):
                # A unit carved out of GADM's ground (`GADM_CARVED`) is read from the carved GADM frame, and a
                # GADM unit `gadm_iso.tsv` keys on its ISO code (ruled 2026-10-21) from GADM's frame.
                source = "gadm" if source == "gadm" and self._gadm_iso_card(code.value) else "ne"
        if source in GEOBOUNDARIES_SOURCES:
            level = GEOBOUNDARIES_SOURCES[source]
            return self._admin1_gb_record(code) if level == 1 else self._admin1_gb_record(code, level)
        if source == "ovt":
            return self._admin1_ovt_record(code)
        if source == "ovt2":
            return self._admin1_ovt_record(code, self.admin1_ovt2(code.country))
        if source == "union":
            return self._union_record(code)
        if source == "ovt-division":
            return self._division_record(code)
        if source == "ne-disputed":
            return self._disputed_area_record(code)
        if source in JOINED_SOURCES:
            return self._joined_record(code)
        if source == "cod":
            return self._admin1_cod_record(code)
        if source == "wb":
            return self._admin1_wb_record(code)
        if source == "ne":
            return self._admin1_ne_record(code)
        from . import gadmiso

        gdf = self.adm1_cards(code.country)
        # The GADM unit behind the card: its GID, the key of every repair made per GADM unit.
        gid = gadmiso.gid_of(code.value)
        if code.value not in gdf.index:
            dropped = self._adm1_excluded.get(code.country, {}).get(gid)
            if dropped:
                raise LookupError(
                    f"{code.value} is a {dropped}, not a first-level administrative unit, so "
                    f"it is not rendered - see boundaries.GADM_NON_ADMIN_TYPES"
                )
            raise LookupError(f"no first-level subdivision {code.value} in GADM for {code.country}")
        row = gdf.loc[code.value]
        engtype = gadm_type(row.get("ENGTYPE_1"))
        return RegionRecord(
            code=code,
            name_en=_named(code, _gadm_name(row, "NAME_1", "VARNAME_1"), "GADM"),
            name_native=native_name(repair_truncation(row.get("NL_NAME_1")),
                                    code.country, gid),
            category=engtype or "region",
            admin=repair_truncation(row.get("COUNTRY")),
            continent=self._continent_of(code.country),
            geometry=row.geometry,
            # Every card of a country with ground moved by an Overture region, an island or border ground added from
            # Overture, a unit divided along an Overture division's line or a unit added from Overture draws Overture's
            # line among its own or its siblings', so the licence trail names it too; a unit added is cut to Overture's
            # base land.
            sources=[gadm_attribution(code.country), *gadm_overture_credits(code.country)],
        )

    def _division_record(self, code: RegionCode) -> RegionRecord:
        """An other-area card drawn as one Overture division (`TIER_DIVISIONS`): the division's land, the table's name
        and category as the dataset values, which `regions.tsv` adjudicates."""
        name, category, division = TIER_DIVISIONS[code.value]
        return self._area_record(code, name, category, self.ovt_division_land([division])[division],
                                 OVERTURE_ATTRIBUTION)

    def _joined_record(self, code: RegionCode) -> RegionRecord:
        """An other-area card that is a dataset's units taken as one (`TIER_JOINED`): its row of `joined_frame`, that
        dataset's credit, the table's name and category as the dataset values, which `regions.tsv` adjudicates."""
        name, category = TIER_JOINED[code.value][:2]
        dataset = JOINED_SOURCES[TIER_UNITS[code.value]]
        return self._area_record(code, name, category, self.joined_frame(code.country).loc[code.value].geometry,
                                 *([GADM_ATTRIBUTION] if dataset == "gadm" else overture_credits(code.country, 2)))

    def _disputed_area_record(self, code: RegionCode) -> RegionRecord:
        """An other-area card that is a claim (`TIER_CLAIMS`): the disputed area's own polygon, the table's name and
        category as the dataset values, which `regions.tsv` adjudicates."""
        name, category = TIER_CLAIMS[code.value][:2]
        return self._area_record(code, name, category, self.claim_area(code.value), NE_ATTRIBUTION)

    def claim_area(self, value: str) -> BaseGeometry:
        """The disputed area a `TIER_CLAIMS` card takes its shape from. **Raises LookupError** where
        `disputed_areas.tsv` no longer draws the area, or Natural Earth's polygon of that `BRK_A3` is gone or no longer
        covers the row's point: the claim was taken out, renamed or redrawn under the card."""
        from shapely.geometry import Point

        from . import disputed

        _name, _category, key, lon, lat = TIER_CLAIMS[value]
        listed = self.disputed_areas.get(key)
        if listed is None or listed["case"] not in disputed.DRAWN_CASES:
            raise LookupError(f"{value} takes the shape of disputed area {key}, which {disputed.AREAS_FILE} "
                              + ("does not list" if listed is None else f"does not draw (case {listed['case']})"))
        area = self.disputed_features().get(key)
        if area is None or not area.covers(Point(lon, lat)):
            raise LookupError(f"{value} takes the shape of disputed area {key}, but {NE_DISPUTED_AREAS} "
                              + ("has no such area" if area is None else f"draws it without {lon:g} {lat:g}"))
        return area

    def _area_record(self, code: RegionCode, name: str, category: str, ground: BaseGeometry,
                     *credits: str) -> RegionRecord:
        """The record of an other-area card that is one polygon of a dataset, filed under its country."""
        parent = ""
        try:
            parent = _text(self._country_row(code.country).get("NAME_EN"))
        except LookupError:  # pragma: no cover - an area without its country
            pass
        return RegionRecord(
            code=code, name_en=name, name_native="", category=category, admin=parent,
            continent=self._continent_of(code.country), geometry=make_valid(ground), sources=list(credits),
            sovereign_code=code.country,
        )

    def _union_record(self, code: RegionCode) -> RegionRecord:
        """An other-area card drawn as the union of listed cards (`TIER_UNIONS`): its members' records' ground joined,
        so it is exactly their cards' ground, their credits, and the table's name and category as the dataset values,
        which `regions.tsv` adjudicates. **Raises LookupError** where a member is no card of the same country."""
        name, category, members = TIER_UNIONS[code.value]
        records, problems = [], []
        for member in members:
            if member in TIER_UNITS or self._country_of(member) != code.country:
                problems.append(f"{member} is no first-level card of {code.country}")
                continue
            records.append(self.record(RegionCode(value=member, level=Level.ADM1, country=code.country)))
        if problems:
            raise LookupError(f"{code.value} is drawn as a union of cards, but " + "; ".join(problems))
        return RegionRecord(
            code=code,
            name_en=name,
            name_native="",
            category=category,
            admin=records[0].admin,
            continent=records[0].continent,
            geometry=make_valid(union_all([r.geometry for r in records])),
            # Its members' credits; the water one is the card's own to earn (`record`).
            sources=_unique([s for r in records for s in r.sources if s != OVERTURE_WATER_ATTRIBUTION]),
            sovereign_code=code.country,
        )

    def _second_level_record(self, code: RegionCode) -> RegionRecord:
        """A second-level card (`second_level_units.tsv`): its dataset's names and ground, the table's category."""
        from . import secondlevel

        unit = secondlevel.units()[code.value]
        row = self.second_level_frame(code.country).loc[code.value]
        # Every card of the tier draws its country's listed gaps on its map, so a gap read from another
        # dataset (the Philippines' COD-AB units) puts that dataset in the licence trail too.
        gap_sources = []
        for gap in secondlevel.gaps_of(code.country):
            if gap.dataset != unit.dataset:
                gap_sources += self._gap_credits(code.country, gap.dataset)
        # A card drawn as several of the dataset's units has no name there: the table's, which `regions.tsv` adjudicates.
        several = len(unit.units) > 1
        named = secondlevel.JOINED_UNIT_NAMES.get(code.value, "")
        if unit.dataset == "ovt":
            parent = ""
            try:
                parent = _text(self._country_row(code.country).get("NAME_EN"))
            except LookupError:  # pragma: no cover - a unit without its country
                pass
            return RegionRecord(
                code=code,
                name_en=_named(code, named if several else row["name_en"], "Overture"),
                name_native="" if several else native_name(row["name_local"], code.country, unit.unit),
                category=unit.category,
                admin=parent,
                continent=self._continent_of(code.country),
                geometry=row.geometry,
                sources=_unique([*overture_credits(code.country, unit.level),
                                 *self._county_repair_sources(code.country), *gap_sources]),
            )
        if unit.dataset == "cod":
            from . import codab

            parent = ""
            try:
                parent = _text(self._country_row(code.country).get("NAME_EN"))
            except LookupError:  # pragma: no cover - a unit without its country
                pass
            return RegionRecord(
                code=code,
                name_en=_named(code, named if several else row["name_en"], "COD-AB"),
                name_native="" if several else native_name(row["name_local"], code.country, unit.unit),
                category=unit.category,
                admin=parent,
                continent=self._continent_of(code.country),
                geometry=row.geometry,
                sources=_unique([codab.ATTRIBUTION, *gap_sources]),
            )
        n = unit.level
        return RegionRecord(
            code=code,
            name_en=_named(code, named if several else _gadm_name(row, f"NAME_{n}", f"VARNAME_{n}"), "GADM"),
            name_native="" if several else
            native_name(repair_truncation(row.get(f"NL_NAME_{n}")), code.country, unit.unit),
            category=unit.category,
            admin=repair_truncation(row.get("COUNTRY")),
            continent=self._continent_of(code.country),
            geometry=row.geometry,
            # Border ground from Overture draws its line on every card of the tier, as on the first level.
            sources=_unique([gadm_attribution(code.country),
                             *(overture_credits(code.country, 2) if gadm_border_entries(code.country, n) else []),
                             *gap_sources]),
        )

    def _gap_credits(self, iso3: str, dataset: str) -> list[str]:
        """The credits of a dataset `second_level_gaps.tsv` reads a gap from."""
        if dataset == "cod":
            from . import codab

            return [codab.ATTRIBUTION]
        if dataset == "ovt":
            return overture_credits(iso3, 2)
        if dataset == "gadm":
            return [gadm_attribution(iso3)]
        raise LookupError(f"{iso3}: a second-level gap read from {dataset!r}, which has no credit here")

    def _adm2_record(self, code: RegionCode) -> RegionRecord:
        # A level-2 card takes its whole lineage from GADM: the parent it is framed on
        # and the peers it is tinted against. If GADM's first level is not the current
        # set, the card places its answer inside a region that no longer exists - two
        # tiers of subdivision on one card, one of them wrong. Refuse rather than teach
        # that.
        if self.subdivision_source(code.country) != "gadm":
            raise LookupError(
                f"level 2 needs {code.country} to use GADM at level 1 as well - it is set to "
                f"{self.subdivision_source(code.country)!r}, whose codes are a different scheme "
                f"entirely, so the parent would not be the same region as the level-1 card for it. "
                f"Set {code.country} = \"gadm\" in the subdivision-source file to enable it"
            )
        if code.country in self.gadm_adm1_stale:
            raise LookupError(
                f"GADM's first-level subdivisions of {code.country} are not current, so a "
                f"second-level card would be framed on a region that no longer exists; "
                f"level 2 is unavailable for this country"
            )
        parent = self.parent_code(code)
        try:
            self.record(parent)
        except LookupError as exc:
            raise LookupError(
                f"{code.value} cannot be placed: its parent {parent.value} is unusable ({exc})"
            ) from exc
        gdf = self.adm2(code.country)
        if code.value not in gdf.index:
            raise LookupError(f"no second-level subdivision {code.value} in GADM for {code.country}")
        row = gdf.loc[code.value]
        return RegionRecord(
            code=code,
            name_en=_named(code, _gadm_name(row, "NAME_2", "VARNAME_2"), "GADM"),
            name_native=native_name(repair_truncation(row.get("NL_NAME_2")),
                                    code.country, code.value),
            category=gadm_type(row.get("ENGTYPE_2")) or "region",
            admin=repair_truncation(row.get("COUNTRY")),
            continent=self._continent_of(code.country),
            geometry=row.geometry,
            sources=[gadm_attribution(code.country)],
        )

    def parent_code(self, code: RegionCode) -> RegionCode | None:
        """The region one level up, or None for a country."""
        if code.is_country:
            return None
        if code.level is Level.ADM2:
            # Read the parent from the row rather than rebuilding the string. GADM's
            # trailing "_n" is a version marker that differs between levels and between
            # countries - Mexico's GID_2 ends "_2" while its GID_1 ends "_1" - so surgery
            # on the code would invent a parent that does not exist.
            # A first-level unit `gadm_iso.tsv` keys on its ISO code is that card's parent under that code.
            from . import gadmiso

            try:
                row = self.adm2(code.country).loc[code.value]
                parent = gadmiso.code_of(_text(row.get("GID_1")))
            except (LookupError, KeyError, FileNotFoundError, RuntimeError):
                parent = ""
            if not parent:
                head = code.value.rsplit("_", 1)[0].rsplit(".", 1)[0]
                parent = gadmiso.code_of(f"{head}_1")
            return RegionCode(value=parent, level=Level.ADM1, country=code.country)
        return RegionCode(value=code.country, level=Level.COUNTRY, country=code.country)

    def parent_geometry(self, code: RegionCode) -> BaseGeometry | None:
        """What a subdivision card is framed on: its immediate parent.

        A second-level unit framed on its whole country is a speck - a French commune on
        France - so it is framed on the first-level subdivision that contains it.
        """
        parent = self.parent_code(code)
        if parent is None:
            return None
        if parent.is_country:
            if code.value in CLAIMANT_UNITS:
                # A claimant-subdivision card is framed on its claimant as the claimant counts itself:
                # its own ground and its claimant units together (`claimant_ground`), so a unit touching
                # neither (Zaporozhye) shares its siblings' frame rather than being taken as detached.
                return self.claimant_ground(parent.country)
            if self.frames_on_claimed_ground(code):
                # A claiming unit of a recognised state: framed on its state's ground with the
                # ground the state's claiming units claim, so Sevastopol and Awdal are not taken as
                # overseas where Natural Earth's outline follows who holds the ground.
                return self.claimed_ground(parent.country)
            return self.country_geometry(parent.country)
        try:
            return self.record(parent).geometry
        except LookupError:
            return None

    def claimant_ground(self, iso3: str) -> BaseGeometry | None:
        """A claimant's country outline (`country_geometry`) and all its claimant-subdivision cards'
        ground (`CLAIMANT_UNITS`) together - what a claimant card is framed on (the follow-up
        of 2026-10-09). The country outline itself where it has none. Read once per store."""
        if iso3 not in self._claimant_ground:
            own = self.country_geometry(iso3)
            units = [self.claimant_geometry(c.value) for c in self.claimant_codes(iso3)]
            parts = [make_valid(g) for g in [own, *units] if g is not None and not g.is_empty]
            self._claimant_ground[iso3] = (make_valid(union_all(parts)) if units and parts else own)
        return self._claimant_ground[iso3]

    def claimed_keys(self, iso3: str) -> list[str]:
        """The disputed areas a recognised state's claiming units claim and it does not hold: every
        row `disputed.card_rows` draws as `claimed` or `neutral` on a card of ``iso3`` that
        `disputed_units.tsv` names. Joined on codes only; sorted. Empty for a bare store."""
        if iso3 not in self._claimed_keys:
            from . import disputed

            keys: set[str] = set()
            for card in self.disputed_units:
                if card in CLAIMANT_UNITS or disputed.store_country(self, card) != iso3:
                    continue
                keys.update(key for key, style in disputed.card_rows(
                    self.disputed_areas, self.disputed_units, card, iso3, False) if style != disputed.STYLE_HELD)
            self._claimed_keys[iso3] = sorted(keys)
        return self._claimed_keys[iso3]

    def frames_on_claimed_ground(self, code: RegionCode) -> bool:
        """Whether a first-level card is framed on its country's claimed ground (`claimed_ground`):
        a claiming unit `disputed_units.tsv` names, of a country whose claiming units claim ground it
        does not hold. Never a claimant card, which `claimant_ground` frames."""
        return (code.level is Level.ADM1 and code.value in self.disputed_units
                and code.value not in CLAIMANT_UNITS and bool(self.claimed_keys(code.country)))

    def claimed_ground(self, iso3: str) -> BaseGeometry | None:
        """A recognised state's outline (`country_geometry`) with the ground its claiming units claim and
        it does not hold (`claimed_keys`): what its claiming units' cards are framed on (the
        claimant-ground idea for a recognised state). Fill follows the ground, so Natural Earth's
        outline leaves out Crimea, Somaliland and northern Cyprus; a card on that ground framed on the
        outline alone was taken as overseas. The outline itself where the state claims nothing. Read
        once per store."""
        if iso3 not in self._claimed_ground:
            own = self.country_geometry(iso3)
            keys = self.claimed_keys(iso3)
            features = self.disputed_features() if keys else {}
            areas = [features[k] for k in keys if features.get(k) is not None and not features[k].is_empty]
            parts = [make_valid(g) for g in [own, *areas] if g is not None and not g.is_empty]
            self._claimed_ground[iso3] = make_valid(union_all(parts)) if areas and parts else own
        return self._claimed_ground[iso3]

    def held_claimant_codes(self, iso3: str) -> list[str]:
        """The claimant-subdivision cards of ``iso3`` whose ground it holds (`OWN_HELD`: Crimea and
        Sevastopol for Russia), sorted. **These are siblings on every one of its subdivision cards**
        (fill follows the ground; the follow-up of 2026-10-09); a unit it only claims is not."""
        return [c.value for c in self.claimant_codes(iso3) if CLAIMANT_UNITS[c.value].ground == OWN_HELD]

    def _with_held_claimants(self, frame: gpd.GeoDataFrame, iso3: str) -> gpd.GeoDataFrame:
        """A country's first-level frame with its held claimant units added as rows (`held_claimant_codes`),
        each under its code (and `GID_1` where the frame has that column); the frame itself, the same
        object, for every country with none. Cached per frame, like `_trimmed_frame`."""
        held = self.held_claimant_codes(iso3)
        if not held:
            return frame
        key = (iso3, id(frame))
        if key not in self._held_frames:
            rows = {"geometry": [self.claimant_geometry(c) for c in held]}
            if "GID_1" in frame.columns:
                rows["GID_1"] = list(held)
            extra = gpd.GeoDataFrame(rows, index=pd.Index(held, name=frame.index.name),
                                     geometry="geometry", crs=frame.crs)
            self._held_frames[key] = pd.concat([frame, extra])
        return self._held_frames[key]

    def _admin1_ne_record(self, code: RegionCode) -> RegionRecord:
        gdf = self.admin1_ne(code.country)
        if code.value not in gdf.index:
            raise LookupError(
                f"no first-level subdivision {code.value} in Natural Earth for {code.country}"
            )
        row = gdf.loc[code.value]
        parent = ""
        try:
            parent = _text(self._country_row(code.country).get("NAME_EN"))
        except LookupError:  # pragma: no cover - a subdivision without its country
            pass
        return RegionRecord(
            code=code,
            name_en=_named(code, _text(row.get("name_en")) or _text(row.get("name")), "Natural Earth"),
            name_native=native_name(row.get("name_local"), code.country, code.value),
            category=_category(row.get("type_en")) or "region",
            admin=parent,
            continent=self._continent_of(code.country),
            geometry=row.geometry,
            sources=[NE_ATTRIBUTION],
            sovereign_code=code.country,
        )

    def _admin1_gb_record(self, code: RegionCode, level: int = 1) -> RegionRecord:
        """A card geoBoundaries draws: from its ADM1 file (`gb`), or its ADM2 taken as the first level (`gb2`)."""
        gdf = self._geoboundaries(code.country, level)
        if code.value not in gdf.index:
            raise LookupError(
                f"no first-level subdivision {code.value} in geoBoundaries for {code.country}"
            )
        row = gdf.loc[code.value]
        parent = ""
        try:
            parent = _text(self._country_row(code.country).get("NAME_EN"))
        except LookupError:  # pragma: no cover - a subdivision without its country
            pass
        return RegionRecord(
            code=code,
            name_en=_named(code, _text(row.get("shapeName")), "geoBoundaries"),
            name_native="",
            # geoBoundaries records the tier's local name once for the country, not per
            # row, so the feature carries no type at all. The layer is keyed on `shapeISO`,
            # which makes our code the ISO 3166-2 code, and the register publishes a
            # subdivision category per code - so the answer is a lookup rather than a
            # guess, and it distinguishes Latvia's 35 municipalities from its 7 state
            # cities without anyone deciding which is which.
            #
            # `region` remains for the codes the register does not hold - seventeen when
            # measured - because a placeholder is honest where an invented type is not; a country whose
            # units are coded by hand names their type (`GB_CATEGORY`).
            category=(iso3166_2.category(code.value, code.country) or GB_CATEGORY.get(code.country)
                      or "region"),
            admin=parent,
            continent=self._continent_of(code.country),
            geometry=row.geometry,
            sources=[geoboundaries_attribution(code.country, level)],
            sovereign_code=code.country,
        )

    def _admin1_ovt_record(self, code: RegionCode, gdf: gpd.GeoDataFrame | None = None) -> RegionRecord:
        """A card Overture draws: from its regions (`admin1_ovt`), or ``gdf``, its counties as a first level
        (`admin1_ovt2`)."""
        level = 1 if gdf is None else 2
        gdf = self.admin1_ovt(code.country) if gdf is None else gdf
        if code.value not in gdf.index:
            raise LookupError(f"no first-level subdivision {code.value} in Overture for {code.country}")
        row = gdf.loc[code.value]
        parent = ""
        try:
            parent = _text(self._country_row(code.country).get("NAME_EN"))
        except LookupError:  # pragma: no cover - a subdivision without its country
            pass
        sources = overture_credits(code.country, level)
        if code.country in self.subdivision_overture_land:
            sources.append(OVERTURE_LAND_ATTRIBUTION)
        if any(c.split("-")[0] == code.value.split("-")[0] for c in OVERTURE_UNITS_CUT):
            # Every card of a country with a unit cut by COD-AB's polygons draws COD-AB's lines among
            # its own or its siblings', so the licence trail names it too.
            from . import codab

            sources.append(codab.ATTRIBUTION)
        if any(c.split("-")[0] == code.value.split("-")[0] for c in OVERTURE_KEPT_GADM.values()):
            # Every card of a country with a card kept on GADM's unit draws that unit, its own or a sibling's.
            sources.append(GADM_ATTRIBUTION)
        sources = _unique([*sources, *self._county_repair_sources(code.country)])
        return RegionRecord(
            code=code,
            name_en=_named(code, _text(row.get("name_en")), "Overture"),
            name_native=native_name(row.get("name_local"), code.country, code.value),
            # The register's category where it holds the code, as for geoBoundaries; Overture's
            # own English type word where it does not - which is exactly the provisional codes,
            # Norway's 2024 counties among them.
            category=(iso3166_2.category(code.value, code.country)
                      or _category(row.get("local_type")) or "region"),
            admin=parent,
            continent=self._continent_of(code.country),
            geometry=row.geometry,
            # A country `subdivision_overture_land.tsv` lists draws its units cut to Overture's base
            # land, a second Overture theme, so the licence trail names it too.
            sources=sources,
            sovereign_code=code.country,
        )

    def _county_repair_sources(self, iso3: str) -> list[str]:
        """The credits of the datasets whose ground or lines the repairs of a country's Overture counties draw: GADM's
        where it gives them islands (`OVERTURE_ISLANDS_FROM_GADM`), GADM's or COD-AB's where ground moves by its line
        (`OVERTURE_GROUND_MOVED`), Overture's base theme where a water of it is cut out and leaves islands
        (`OVERTURE_PARTS_DROPPED`). Every card of the country draws them, its own or its siblings'."""
        out = []
        lines = {clip[0] for entries in OVERTURE_GROUND_MOVED.values() for country, _receiver, clip, _point in entries
                 if country == iso3}
        if "gadm" in lines or any(country == iso3 for entries in OVERTURE_ISLANDS_FROM_GADM.values()
                                  for country, *_ in entries):
            out.append(gadm_attribution(iso3))
        if "cod" in lines:
            from . import codab

            out.append(codab.ATTRIBUTION)
        if any(country == iso3 and water for country, _points, _kept, water in OVERTURE_PARTS_DROPPED.values()):
            out.append(OVERTURE_WATER_ATTRIBUTION)
        return out

    def _continent_of(self, iso3: str) -> str:
        try:
            return _text(self._country_row(iso3).get("CONTINENT"))
        except LookupError:
            return ""

    # --- context layers ---------------------------------------------------

    def context(
        self, code: RegionCode, eez_borders: bool = False, own_zone_tinted: bool = True
    ) -> list[tuple[gpd.GeoDataFrame, str]]:
        """Neutral layers drawn under the highlighted region, back to front.

        Country level: the rest of the world. Subdivision level: the world, plus the
        sibling subdivisions of the parent country. Each layer carries a role string;
        what a role *looks* like is render.py's business, not this module's.
        """
        world = self.countries()
        layers: list[tuple[gpd.GeoDataFrame, str]] = []
        if eez_borders and self.eez_path is not None:
            # Drawn first, so they sit under the land rather than across it.
            #
            # The region's own zone is excluded only when it is *being drawn as the tint* -
            # outlining it twice would put a context-coloured line over the highlight's own
            # edge. Excluding it unconditionally was wrong, and visibly so: a subdivision of
            # a large maritime country gets no tint (the waters belong to the nation, not
            # the part), so its own country's maritime boundary was drawn by nothing at all
            # while its neighbours' were drawn normally. Washington state showed Canada's
            # and Mexico's zones and not the United States', which reads as though there is
            # no boundary there rather than as a boundary left out.
            zones = self.eez()
            if own_zone_tinted:
                zones = zones[zones[EEZ_CARD_COLUMN] != code.country]
            layers.append((zones, "eez"))
        # A unit drawn twice (NE_ALSO_OWN_UNITS) is already inside its sovereign's polygon; as
        # world context it would draw its own outline as a border inside that country.
        # A Series in both branches: `~False` is -1, not True, and only works because
        # `mask & -1` happens to keep every row - Python 3.16 removes `~` on a bool outright.
        copies = (world["also_own"].astype(bool) if "also_own" in world.columns
                  else pd.Series(False, index=world.index))
        layers.append((self._without_own_ground(world[(world["iso3"] != code.country) & ~copies],
                                                code.country), "world"))
        if not code.is_country:
            # The parent country, under its own subdivisions. Two datasets never agree
            # exactly on one border: 3554 km2 of Natural Earth's Kenya is covered by no
            # geoBoundaries county, and that gap was drawn by nothing, so the transparent
            # background showed through as a hairline along the straight Kenya-Tanzania
            # border. Styled as a sibling so the backfill is invisible where it shows.
            gap = self.subdivision_gap(code)
            if gap is not None:
                layers.append(
                    (gpd.GeoDataFrame(geometry=[gap], crs=world.crs), "parent"), 
                )
            # First-level units of the country. On a level-1 card these are the region's
            # own siblings; on a level-2 card they are one tier further out, and the one
            # containing the region is excluded so the peers layer below can carry it.
            parent = self.parent_code(code)
            exclude = code.value if code.level is Level.ADM1 else parent.value
            # A sibling listed in `subdivision_water.tsv` is drawn less the water its dataset draws
            # as land, and a country listed in `subdivision_trim.tsv` has every sibling clipped to
            # its outline, each as on its own card; every other country's frame is passed through.
            # A defunct unit (`defunct.tsv`) is drawn among the siblings of the dataset that still
            # draws it, never among the current set, which already covers its ground; a second tier's
            # card (`TIER_UNITS`) among its own dataset's units, never the subdivisions inside it.
            defunct_source = self.apart_source(code)
            if defunct_source is not None:
                siblings = self._drawn_frame(self._source_frame(code.country, defunct_source), code.country)
                own = siblings["GID_1"] if defunct_source == "gadm" else siblings.index
                layers.append((siblings[own != exclude], "siblings"))
            elif code.value in CLAIMANT_UNITS:
                # A claimant-subdivision card (`CLAIMANT_UNITS`) among its claimant's own first level,
                # whatever dataset that is, and the claimant units its claimant holds, less itself.
                siblings = self._with_held_claimants(
                    self._drawn_frame(self.subdivision_frame(code.country), code.country), code.country)
                layers.append((siblings[siblings.index != exclude], "siblings"))
            elif "-" in code.value and not self._gadm_iso_card(code.value):
                # A country's held claimant units are its siblings too (`_with_held_claimants`). A unit
                # carved out of GADM's ground (`GADM_CARVED`) has an ISO-shaped code but its siblings are
                # GADM's carved first level, below, as on its parent's card - never the ISO-keyed frame,
                # which for a GADM country is Natural Earth's (Guinea's 34 prefectures).
                siblings = self._with_held_claimants(
                    self._drawn_frame(self._iso_frame(code.country), code.country), code.country)
                layers.append((siblings[siblings.index != exclude], "siblings"))
            else:
                siblings = self._with_held_claimants(
                    self._drawn_frame(self.adm1_cards(code.country), code.country), code.country)
                layers.append((siblings[siblings["GID_1"] != exclude], "siblings"))

            if code.level is Level.ADM2:
                # The other second-level units inside the same first-level one. This is
                # the third tint, and the reason a level-2 card is readable at all: the
                # region sits in a shape the learner can see the edges of.
                peers = self.adm2(code.country)
                from . import gadmiso

                inside = peers["GID_1"].astype(str) == gadmiso.gid_of(parent.value)
                peers = peers[inside & (peers.index != code.value)]
                if not peers.empty:
                    layers.append((peers, "peers"))
        return layers

    def _without_own_ground(self, world: gpd.GeoDataFrame, iso3: str) -> gpd.GeoDataFrame:
        """The world layer with the card's own country cut out of any row that contains it.

        Natural Earth's countries layer folds eleven territories into their sovereign - the
        French overseas departments into France, Svalbard into Norway - so on a card of
        Reunion or one of its subdivisions, France's polygon was drawn as foreign land under
        the island itself. Wherever Natural Earth's coast reaches past the subdivisions'
        coast it showed through: a band of foreign grey up to 20 px wide along Reunion's
        whole coastline, under the water tint. Only a row holding most of the country
        is cut, which is the fold and nothing else; a neighbour sharing a border overlaps it
        by nothing and is left exactly as it was.
        """
        if iso3 in self.level0.rows:
            return self._level0_world(world, iso3)
        if iso3 in ANTARCTIC_OVERTURE_LAND:
            # A claim drawn from Overture: Antarctica loses Natural Earth's island, as any fold loses
            # its card's ground, and every row loses the new outline, so the misplaced island cannot
            # show beside the highlight. What Natural Earth's island leaves outside it is sea.
            world = cut_own_ground(world, self.natural_earth_geometry(iso3))
            return cut_own_ground(world, self.country_geometry(iso3), min_share=0.0)
        if iso3 in OVERTURE_CARD_LAND:
            # A card whose land is Overture's cays: as for Peter I, the world loses Natural Earth's speck
            # and the cays, so neither shows beside the highlight.
            world = cut_own_ground(world, self.natural_earth_geometry(iso3), min_share=0.0)
            return cut_own_ground(world, self.country_geometry(iso3), min_share=0.0)
        try:
            own = self.record(RegionCode(value=iso3, level=Level.COUNTRY, country=iso3)).geometry
        except Exception:  # noqa: BLE001 - no country card to protect, nothing to cut
            return world
        return cut_own_ground(world, own)

    def _level0_world(self, world: gpd.GeoDataFrame, iso3: str) -> gpd.GeoDataFrame:
        """The world around a card whose outline `level0_sources.toml` moved off Natural Earth.

        Natural Earth's neighbours have a hole shaped like Natural Earth's outline, so three things
        change, on this country's cards alone:

        - a row holding most of the **old** outline - the sovereign it is folded into - loses it,
          exactly as for any card, so no sliver of the old coast shows beside the new one;
        - **every** row loses the new outline, so a neighbour drawn over part of it cannot show
          through the highlight;
        - the **gap** - Natural Earth's outline less the new one - goes to the neighbours as the
          card's own source draws them, then as GADM does, and what neither claims is water
          (`level0.gap_fills`). Monaco's 17 km2 goes back to France; Gibraltar's east face stays sea.

        Every other card keeps Natural Earth's world untouched, where the neighbour's hole and the
        old outline are one line and no gap can open.
        """
        from . import level0 as level0_mod

        new = make_valid(self.level0_geometry(iso3))
        old = make_valid(self.natural_earth_geometry(iso3))
        world = cut_own_ground(world, old)
        world = cut_own_ground(world, new, min_share=0.0)
        if iso3 not in self._level0_fills:
            gap = make_valid(old.difference(new))
            self._level0_fills[iso3] = ({} if gap.is_empty else level0_mod.gap_fills(
                gap, self.level0_neighbours(iso3), self.neighbour_reader(iso3)))
        fills = self._level0_fills[iso3]
        if fills:
            world = world.copy()
            for neighbour, piece in sorted(fills.items()):
                if neighbour in world.index:
                    joined = union_all([make_valid(world.loc[neighbour].geometry),
                                        piece.buffer(level0_mod.SEAM_DEG)])
                    world.loc[neighbour, "geometry"] = make_valid(joined).difference(new)
        return world

    def subdivision_gap(self, code: RegionCode) -> BaseGeometry | None:
        """The parent country's land that none of its own subdivisions covers.

        Two datasets never agree exactly on a border: 3554 km2 of Natural Earth's Kenya
        is covered by no geoBoundaries county, and nothing drew it, so the transparent
        background showed through as a hairline along the straight Kenya-Tanzania border.

        Only the gap, not the whole parent. Drawing the parent entire put Natural Earth's
        coarse Tuvalu beside GADM's finer atolls in the detail panel - a grey crescent
        that reads as a neighbouring island. render.py then keeps only the part of this
        that is hairline-thin *at the scale being drawn*, which is what a repair is.
        """
        source = self._gap_source(code)
        try:
            parent = self.country_geometry(code.country)
            siblings = self.gap_siblings(code)
        except (LookupError, FileNotFoundError, RuntimeError):
            return None
        if parent is None or parent.is_empty or siblings.empty:
            return None
        key = (code.country, source)
        if key not in self._gaps:
            covered = union_all(make_valid(siblings.geometry).values)
            gap = make_valid(parent).difference(covered)
            self._gaps[key] = None if gap.is_empty else gap
        return self._gaps[key]

    def _gap_source(self, code: RegionCode) -> str:
        return self.drawn_by(code) if code.level is Level.ADM1 else self.subdivision_source(code.country)

    def gap_siblings(self, code: RegionCode) -> gpd.GeoDataFrame:
        """The units :meth:`subdivision_gap` takes from the country's outline. A defunct unit's or a second tier's gap is
        its own dataset's (`apart_source`), the one its siblings come from."""
        return (self._source_frame(code.country, self._gap_source(code)) if self.apart_source(code) is not None
                else self.subdivision_frame(code.country))

    def subdivision_frame(self, iso3: str) -> gpd.GeoDataFrame:
        """A country's first-level subdivisions from whichever source it uses."""
        if self.subdivision_source(iso3) in ("gb", "gb2", "ne", "ovt", "ovt2", "cod", "wb"):
            return self._iso_frame(iso3)
        return self.adm1_cards(iso3)

    def country_geometry(self, iso3: str) -> BaseGeometry | None:
        """Whole-country outline, used to frame a subdivision on its parent: its dataset's
        (:meth:`published_outline`), with the islands only its own units draw where
        `outline_island_countries.tsv` lists it."""
        return self.with_unit_islands(iso3, self.published_outline(iso3))

    def with_unit_islands(self, iso3: str, outline: BaseGeometry | None) -> BaseGeometry | None:
        """``outline``, the country's from its dataset, joined with the islands it lacks (:meth:`outline_with_islands`),
        read once per store; ``outline`` itself for a country not listed."""
        if iso3 not in self.outline_island_countries or outline is None:
            return outline
        if iso3 not in self._outlines_with_islands:
            self._outlines_with_islands[iso3] = self.outline_with_islands(
                iso3, outline, self.outline_island_countries[iso3]["islands_from"])
        return self._outlines_with_islands[iso3]

    def outline_with_islands(self, iso3: str, outline: BaseGeometry, islands_from: str) -> BaseGeometry:
        """``outline`` with the islands its first-level units draw and it lacks and, ``islands_from`` naming Overture,
        those of Overture's land of the country neither draws (`outlineislands.with_islands`)."""
        from . import level0 as level0_mod
        from . import outlineislands

        whole = outlineislands.with_islands(list(self.subdivision_frame(iso3).geometry), outline)
        if islands_from == outlineislands.UNITS_AND_OVERTURE:
            whole = outlineislands.with_islands(
                [level0_mod.read("ovt", self.data_dir, self.alpha3_to_alpha2()[iso3])], whole)
        return whole

    def _island_credits(self, iso3: str) -> list[str]:
        """The credits of the datasets a listed country's islands come from: its first level's, as its subdivision cards
        carry them, and Overture's where its row names it."""
        from . import outlineislands

        codes = self.adm1_codes(iso3, self.subdivision_source(iso3))
        credits = [s for s in self._adm1_record(codes[0]).sources if s != OVERTURE_WATER_ATTRIBUTION]
        if self.outline_island_countries[iso3]["islands_from"] == outlineislands.UNITS_AND_OVERTURE:
            credits.append(OVERTURE_ATTRIBUTION)
        return _unique(credits)

    def published_outline(self, iso3: str) -> BaseGeometry | None:
        """The whole-country outline as its dataset draws it: the level-0 table's where it names the country, else
        Natural Earth's row."""
        if iso3 in self.level0.rows:
            return self.level0_geometry(iso3)
        if iso3 in NE_DISPUTED_OUTLINES:
            return self.disputed_outline(iso3)
        try:
            return self._country_row(iso3).geometry
        except LookupError:
            return None

    def disputed_outline(self, iso3: str) -> BaseGeometry:
        """A country card's own outline joined from Natural Earth's disputed polygons
        (`NE_DISPUTED_OUTLINES`), read once per store. **Raises LookupError** where a piece's
        `BRK_A3` no longer names a polygon covering its point."""
        if iso3 not in self._disputed_outline:
            from shapely.geometry import Point

            features = self.disputed_features()
            pieces, problems = [], []
            for brk_a3, lon, lat in NE_DISPUTED_OUTLINES[iso3]:
                piece = features.get(brk_a3)
                if piece is None or not piece.covers(Point(lon, lat)):
                    problems.append(f"{brk_a3} does not cover {lon:g} {lat:g}")
                    continue
                pieces.append(piece)
            if problems:
                raise LookupError(f"{NE_DISPUTED_AREAS} no longer matches NE_DISPUTED_OUTLINES[{iso3}]: "
                                  + "; ".join(problems))
            self._disputed_outline[iso3] = make_valid(union_all(pieces))
        return self._disputed_outline[iso3]

    # --- disputed areas ---------------------------------------------------

    def disputed_features(self) -> dict[str, BaseGeometry]:
        """Natural Earth's disputed areas by `BRK_A3`, read once per store (`disputed.read_features`), and
        the Overture parts `disputed_areas.tsv` names by `O`-key (`OVERTURE_DISPUTED_PARTS`) - read only where
        a row names one, so a store whose table has none never touches the Overture mirror."""
        if self._disputed_features is None:
            from . import disputed

            self._read_ne_shapefile(NE_DISPUTED_AREAS, NE_DISPUTED_AREAS_URL, NE_DISPUTED_AREAS_MIRROR)
            path = next((self.data_dir / NE_DISPUTED_AREAS).rglob("*.shp"))
            features = disputed.read_features(path)
            wanted = sorted(k for k in self.disputed_areas if disputed.is_part_key(k))
            unknown = [k for k in wanted if k not in OVERTURE_DISPUTED_PARTS]
            if unknown:
                raise LookupError(f"disputed_areas.tsv names {', '.join(unknown)}, which OVERTURE_DISPUTED_PARTS lacks")
            if wanted:
                features.update(read_overture_parts(wanted, self.overture_dir))
            cards = sorted(k for k in self.disputed_areas if disputed.is_card_key(k))
            unknown = [k for k in cards if k not in CARD_DISPUTED_AREAS]
            if unknown:
                raise LookupError(f"disputed_areas.tsv names {', '.join(unknown)}, which CARD_DISPUTED_AREAS lacks")
            for key in cards:
                features[key] = self.card_disputed_area(key)
            self._disputed_features = features
        return self._disputed_features

    def card_disputed_area(self, key: str) -> BaseGeometry:
        """A `K`-area of `disputed_areas.tsv` (`CARD_DISPUTED_AREAS`): the named card's own drawn ground, as the
        claimant units' recipe draws it. **Raises LookupError** where the ground does not cover the entry's point -
        the data moved under the entry."""
        from shapely.geometry import Point

        value, (lon, lat) = CARD_DISPUTED_AREAS[key]
        country = self._country_of(value)
        code = RegionCode(value=value, level=Level.ADM1, country=country)
        geometry = make_valid(self.drawn_geometry(code, self.record(code).geometry))
        if geometry.is_empty or not geometry.covers(Point(lon, lat)):
            raise LookupError(f"CARD_DISPUTED_AREAS[{key}]: {value}'s ground does not cover {lon:g} {lat:g}")
        return geometry

    def disputed_overlays(self, code: RegionCode) -> list:
        """A card's overlays in lon/lat: ``[Overlay(key, style, polygon)]``.

        `held` is the area clipped to the card's own outline; `claimed` and `neutral` are the whole
        area, which the renderer draws over grey, the card's own fill painted out from under it (fill
        follows the ground). Which rows a card draws is `disputed.card_rows`: joined on codes only, a
        subdivision card only where `disputed_units.tsv` names it, never on a whole-card claim's own
        card. Empty where the tables give the card nothing.
        """
        from . import disputed

        rows = disputed.card_rows(self.disputed_areas, self.disputed_units, code.value, code.country,
                                  code.is_country)
        unit = CLAIMANT_UNITS.get(code.value)
        if not rows and unit is None:
            return []
        geometry = self.drawn_geometry(code, self.record(code).geometry)
        overlays = (disputed.overlays_for(self.disputed_features(), rows, geometry,
                                          clip_claims=not code.is_country) if rows else [])
        if unit is not None:
            # A claimant-subdivision card draws its own ground in the style of who holds it, first,
            # under any area of the table's (`CLAIMANT_UNITS`, `disputed.own_style`).
            overlays.insert(0, disputed.Overlay(code.value, disputed.own_style(unit.ground), geometry))
        return overlays

    def held_elsewhere(self, code: RegionCode) -> BaseGeometry | None:
        """**A card is framed on the ground it holds** (ruled 2026-10-22 by Jens Nordmark (@nordmarj)): the parts
        of a card's own drawn land that another state holds - each polygon part of the drawn geometry lying at
        least `HELD_PART_MIN_SHARE` inside a drawn area of `disputed_areas.tsv` whose `held_by` names a holder
        and not the card's sovereign (the card itself at level 0, its country at level 1). Karki on AZ-NX, the
        Qazax exclaves on AZ-QAZ. The engine (`engine.Card.decide`) leaves them out of the card's own framing and of the detail
        panel's decision; they are still drawn, and hatched where the card draws its overlays.

        A holder is resolved to its state first - a subdivision code to its country, a dependency's card to its
        sovereign (`SOVEREIGNT`) - so Spain's Ceuta, France's Mayotte and the United States' Wake are not "another
        state". None where no part is - and where the parts held elsewhere are at least half the card's land
        (`HELD_CARD_MAX_SHARE`): a card its claimant draws but another holds (Famagusta, Awdal) keeps its framing.
        Joined on codes; the parts are chosen by geometry alone."""
        from shapely import get_parts
        from shapely.geometry import box as _box

        from . import disputed

        areas = self.disputed_areas
        if not areas:
            return None
        sovereign = self.state_of(code.value if code.is_country else code.country)
        held_rows = self.__dict__.setdefault("_held_rows", {})
        if sovereign not in held_rows:
            held_rows[sovereign] = [
                k for k, r in areas.items() if r["case"] in disputed.DRAWN_CASES and disputed.codes(r["held_by"])
                and sovereign not in {self.state_of(h) for h in disputed.codes(r["held_by"])}]
        rows = held_rows[sovereign]
        if not rows:
            return None
        geometry = make_valid(self.drawn_geometry(code, self.record(code).geometry))
        bounds = _box(*geometry.bounds)
        features = self.disputed_features()
        others = [features[k] for k in sorted(rows) if k in features and features[k].intersects(bounds)]
        if not others:
            return None
        held = make_valid(union_all(others))
        parts = [p for p in get_parts(geometry) if p.geom_type == "Polygon" and not p.is_empty]
        out = [p for p in parts if p.intersects(held)
               and make_valid(p.intersection(held)).area >= HELD_PART_MIN_SHARE * p.area]
        if not out or sum(p.area for p in out) >= HELD_CARD_MAX_SHARE * sum(p.area for p in parts):
            return None
        return make_valid(union_all(out))

    def state_of(self, card: str) -> str:
        """The state a card code stands for: a subdivision's country, a dependency's sovereign (its countries row's
        `SOVEREIGNT`, `sovereign_code`), else the code itself - a state, a de facto state, a minted unit."""
        cache = self.__dict__.setdefault("_state_of", {})
        if card not in cache:
            cache[card] = self._state_of_uncached(card)
        return cache[card]

    def _state_of_uncached(self, card: str) -> str:
        from . import disputed

        if "-" in card or "." in card:
            return self.state_of(disputed.store_country(self, card))
        try:
            row = self._country_row(card)
        except (FileNotFoundError, LookupError, RuntimeError):
            return card
        if isinstance(row, pd.DataFrame):
            row = row.iloc[0]
        sovereign = self.sovereign_code(ne_sovereignty(card, _text(row.get("SOVEREIGNT"))))
        return sovereign or card

    def disputed_lines(self):
        """The line changes near the drawn disputes (`disputed.compute_lines`), computed once per store:
        Natural Earth's countries as every card's fill, against the World Bank's official boundaries
        (`src/worldbank.py`, version 3). **Raises** where the World Bank's file is absent - a card listed
        for its lines is never drawn without them."""
        if self._disputed_lines is None:
            from . import disputed, worldbank

            path = self.data_dir / "worldbank" / worldbank.ADMIN0_ALL
            if not worldbank.is_present(worldbank.ADMIN0_ALL, self.data_dir / "worldbank"):
                raise FileNotFoundError(f"no {path} of version {worldbank.VERSION}; "
                                        f"`uv run python -m src.worldbank --pull`")
            world = self.countries()
            copies = (world["also_own"].astype(bool) if "also_own" in world.columns
                      else pd.Series(False, index=world.index))
            fills = [(str(code), make_valid(g)) for code, g in zip(world.index[~copies], world.geometry[~copies])
                     if g is not None and not g.is_empty]
            # An Overture part or a card's area adds no line zone (`disputed.PART_KEYS_DRAW_NO_LINES`): Natural
            # Earth's features only.
            ne_features = {k: g for k, g in self.disputed_features().items() if disputed.is_ne_key(k)}
            self._disputed_lines = disputed.compute_lines(
                fills, disputed.read_wb_units(path), ne_features, self.disputed_areas,
                de_facto=set(NE_BREAKAWAY_UNITS))
        return self._disputed_lines

    # --- validation -------------------------------------------------------

    def validate(self, codes: list[RegionCode]) -> list[CodeProblem]:
        """Existence check for a whole list. Every failure is reported, none raised."""
        problems: list[CodeProblem] = []
        for code in codes:
            try:
                self.record(code)
            except (LookupError, RuntimeError, FileNotFoundError) as exc:
                problems.append(CodeProblem(raw=code.value, reason=str(exc)))
        return problems

    def clear(self) -> None:  # pragma: no cover - maintenance helper
        shutil.rmtree(self.data_dir, ignore_errors=True)


# --- helpers -----------------------------------------------------------------


def _disputed_tables(cfg) -> dict:
    """The three tables of `src/disputed.py`, beside the run's notes file, as `BoundaryStore` takes them."""
    from . import disputed

    areas = disputed.load_areas(disputed.table_path(cfg, disputed.AREAS_FILE))
    return {
        "disputed_areas": areas,
        "disputed_units": disputed.load_units(disputed.table_path(cfg, disputed.UNITS_FILE), areas),
        "disputed_cards": disputed.load_cards(disputed.table_path(cfg, disputed.CARDS_FILE)),
    }


def _ice_shelf_cards(cfg) -> dict[str, dict[str, str]]:
    """`ice_shelf_cards.tsv` (`src/iceshelf.py`), beside the run's notes file; empty where there is none."""
    from . import iceshelf

    return iceshelf.load_cards(iceshelf.table_path(cfg))


def _outlying_cards(cfg) -> dict[str, dict[str, str]]:
    """`outlying_cards.tsv` (`src/outlying.py`), beside the run's notes file; empty where there is none."""
    from . import outlying

    return outlying.load_cards(outlying.table_path(cfg))


def _zone_hole_countries(cfg) -> dict[str, dict[str, str]]:
    """`zone_hole_countries.tsv` (`src/zoneholes.py`), beside the run's notes file; empty where there is none."""
    from . import zoneholes

    return zoneholes.load(zoneholes.table_path(cfg))


def _outline_island_countries(cfg) -> dict[str, dict[str, str]]:
    """`outline_island_countries.tsv` (`src/outlineislands.py`), beside the run's notes file; empty where there is none."""
    from . import outlineislands

    return outlineislands.load(outlineislands.table_path(cfg))


def _neighbour_outlines(cfg) -> dict[str, dict[str, str]]:
    """`neighbour_outlines.tsv` (`src/neighbouroutlines.py`), beside the run's notes file; empty where there is none."""
    from . import neighbouroutlines

    return neighbouroutlines.load(neighbouroutlines.table_path(cfg))


def _panel_ring_cards(cfg) -> dict[str, dict[str, str]]:
    """`panel_ring_cards.tsv` (`src/panelrings.py`), beside the run's notes file; empty where there is none."""
    from . import panelrings

    return panelrings.load_cards(panelrings.table_path(cfg))


def _defunct_drawn_by(cfg) -> dict[str, str]:
    """`defunct.tsv`'s `defunct_drawn_by`, found beside the configured notes file; empty for a
    config with none."""
    from . import defunct as defunct_mod

    return defunct_mod.drawn_by(getattr(cfg, "notes_file", None))


def panel_water_path(cfg) -> Path:
    """`panel_water.tsv`, beside the run's master file of note text (`assets/notes/`)."""
    notes = getattr(cfg, "notes_file", None)
    return (Path(notes).parent if notes else datasets.resolve("assets/notes")) / PANEL_WATER_FILE


def added_lakes_path(cfg) -> Path:
    """`added_lakes.tsv`, beside the run's master file of note text (`assets/notes/`)."""
    notes = getattr(cfg, "notes_file", None)
    return (Path(notes).parent if notes else datasets.resolve("assets/notes")) / ADDED_LAKES_FILE


def load_added_lakes(path: Path) -> dict[str, dict]:
    """The lakes Natural Earth omits and the cards that draw them from Overture: lake -> row.

    An absent file adds nothing - every card draws Natural Earth's lakes alone, as before the table
    existed. A file that is there is read strictly, every problem at once: a missing column, a lake
    named twice, no point inside it (`lon lat`, several separated by `;`, parsed into `_points`),
    no card (codes separated by spaces, parsed into `_cards`, a code listed twice refused), no
    reason or no evidence. Whether a card is live, and whether a point still lands in water, is
    `tests/test_added_lakes.py`'s to check.
    """
    path = Path(path)
    if not path.exists():
        return {}
    import csv

    text = path.read_text(encoding="utf-8-sig")
    reader = csv.DictReader(text.splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE)
    missing = [c for c in ADDED_LAKES_COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise ValueError(f"{path}: missing column(s) {', '.join(missing)}")
    rows: dict[str, dict] = {}
    problems: list[str] = []
    for line, row in enumerate(reader, start=2):
        row = {k: (v or "").strip() for k, v in row.items() if k is not None}
        lake = row.get("lake", "")
        if not lake:
            problems.append(f"line {line}: no lake")
            continue
        if lake in rows:
            problems.append(f"line {line}: {lake} is listed twice")
            continue
        for column in ("points", "cards", "reason", "evidence"):
            if not row.get(column):
                problems.append(f"line {line}: {lake} has no {column}")
        points = []
        for pair in filter(None, (p.strip() for p in row.get("points", "").split(";"))):
            try:
                lon, lat = (float(v) for v in pair.split())
            except ValueError:
                problems.append(f"line {line}: {lake} point {pair!r} is not `lon lat`")
                continue
            if not (-180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0):
                problems.append(f"line {line}: {lake} point {pair!r} is off the globe")
                continue
            points.append((lon, lat))
        cards = row.get("cards", "").split()
        twice = sorted({c for c in cards if cards.count(c) > 1})
        if twice:
            problems.append(f"line {line}: {lake} lists {', '.join(twice)} twice")
        row["_points"] = tuple(points)
        row["_cards"] = frozenset(cards)
        rows[lake] = row
    if problems:
        raise ValueError(f"{path}: " + "; ".join(problems))
    return rows


def subdivision_water_path(cfg) -> Path:
    """`subdivision_water.tsv`, beside the run's master file of note text (`assets/notes/`)."""
    notes = getattr(cfg, "notes_file", None)
    return (Path(notes).parent if notes else datasets.resolve("assets/notes")) / SUBDIVISION_WATER_FILE


def load_subdivision_water(path: Path) -> dict[str, dict[str, str]]:
    """The subdivision cards drawn less the internal water their dataset draws as land: code -> row.

    An absent file is an empty list - every subdivision drawn as its dataset publishes it. A file
    that is there is read strictly, every problem at once: a missing column, an empty code, a code
    listed twice, a row with no country, no water body named, no point inside it (`lon lat`, several
    separated by `;`, parsed into the row's `_points`), no reason or no evidence. A code
    naming a country card is refused, since a country card draws Natural Earth or the level-0 table
    and neither is cut; whether a code is live is `tests/test_subdivision_water.py`'s to check.

    The optional `floor` column lowers `SUBDIVISION_WATER_MIN_KM2` for its row only, parsed into
    `_floor` (the default where the cell is empty or the column absent). It must read `<km2>: <the
    ruling>`, the ruling naming a date and a person (`SUBDIVISION_WATER_FLOOR`), and the number must
    be positive and under the default: a floor nobody ruled on is exactly the sliver the default
    exists to refuse.

    The optional `within` column says which of the waters its country's card tints the row's pieces are
    measured on (`SUBDIVISION_WATER_WITHIN`): the internal waters where empty, the zone with them where
    it reads `zone`. The optional `from` column is empty or `sea` (`SUBDIVISION_WATER_SEA`).
    """
    path = Path(path)
    if not path.exists():
        return {}
    import csv

    text = path.read_text(encoding="utf-8-sig")
    reader = csv.DictReader(text.splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE)
    missing = [c for c in SUBDIVISION_WATER_COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise ValueError(f"{path}: missing column(s) {', '.join(missing)}")
    rows: dict[str, dict[str, str]] = {}
    problems: list[str] = []
    for line, row in enumerate(reader, start=2):
        row = {k: (v or "").strip() for k, v in row.items() if k is not None}
        code = row.get("code", "")
        if not code:
            problems.append(f"line {line}: no code")
            continue
        if code in rows:
            problems.append(f"line {line}: {code} is listed twice")
            continue
        country = row.get("country", "")
        if not re.fullmatch(r"[A-Z]{3}", country):
            problems.append(f"line {line}: {code} has no alpha-3 country")
        elif code == country:
            problems.append(f"line {line}: {code} is a country card, and only a subdivision is cut")
        for column in ("water", "points", "reason", "evidence"):
            if not row.get(column):
                problems.append(f"line {line}: {code} has no {column}")
        points = []
        for pair in filter(None, (p.strip() for p in row.get("points", "").split(";"))):
            try:
                lon, lat = (float(v) for v in pair.split())
            except ValueError:
                problems.append(f"line {line}: {code} point {pair!r} is not `lon lat`")
                continue
            if not (-180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0):
                problems.append(f"line {line}: {code} point {pair!r} is off the globe")
                continue
            points.append((lon, lat))
        row["_points"] = tuple(points)
        if row.get("within", "") not in SUBDIVISION_WATER_WITHIN:
            problems.append(f"line {line}: {code} within {row['within']!r} is not empty or `zone`")
        row["_floor"] = SUBDIVISION_WATER_MIN_KM2
        if row.get("floor"):
            match = SUBDIVISION_WATER_FLOOR.fullmatch(row["floor"])
            if match is None:
                problems.append(f"line {line}: {code} floor {row['floor']!r} is not `<km2>: ruled "
                                f"<date> by <name> (@<handle>)` - a lower floor needs the ruling")
            elif not 0 < float(match["km2"]) < SUBDIVISION_WATER_MIN_KM2:
                problems.append(f"line {line}: {code} floor {match['km2']} km2 is not between 0 and "
                                f"the default {SUBDIVISION_WATER_MIN_KM2:g}")
            else:
                row["_floor"] = float(match["km2"])
        if row.get("from", "") not in SUBDIVISION_WATER_FROM:
            problems.append(f"line {line}: {code} from {row['from']!r} is neither empty nor "
                            f"`{SUBDIVISION_WATER_SEA}`")
        rows[code] = row
    if problems:
        raise ValueError(f"{path}: " + "; ".join(problems))
    return rows


def subdivision_trim_path(cfg) -> Path:
    """`subdivision_trim.tsv`, beside the run's master file of note text (`assets/notes/`)."""
    notes = getattr(cfg, "notes_file", None)
    return (Path(notes).parent if notes else datasets.resolve("assets/notes")) / SUBDIVISION_TRIM_FILE


def disputed_seas_path(cfg) -> Path:
    """`disputed_seas.tsv`, beside the run's master file of note text (`assets/notes/`)."""
    notes = getattr(cfg, "notes_file", None)
    return (Path(notes).parent if notes else datasets.resolve("assets/notes")) / DISPUTED_SEAS_FILE


def load_disputed_seas(path: Path) -> dict[int, dict[str, str]]:
    """The contested and joint seas and the cards that hold them: MRGID -> row, with `_held` the tuple of
    `held_by`'s card codes. An absent file is an empty table; a file that is there is read strictly, every
    problem at once: a missing column, an MRGID that is not a number or is listed twice, a case not in
    `DISPUTED_SEAS_CASES`, a holder that is not an alpha-3 card, a `none` row naming one or a held row naming
    none, and a `joint` row with fewer than two."""
    path = Path(path)
    if not path.exists():
        return {}
    import csv

    text = path.read_text(encoding="utf-8-sig")
    reader = csv.DictReader(text.splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE)
    missing = [c for c in DISPUTED_SEAS_COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise ValueError(f"{path}: missing column(s) {', '.join(missing)}")
    rows: dict[int, dict[str, str]] = {}
    problems: list[str] = []
    for line, row in enumerate(reader, start=2):
        row = {k: (v or "").strip() for k, v in row.items() if k is not None}
        if not row["mrgid"].isdigit():
            problems.append(f"line {line}: MRGID {row['mrgid']!r} is not a number")
            continue
        mrgid = int(row["mrgid"])
        if mrgid in rows:
            problems.append(f"line {line}: MRGID {mrgid} is listed twice")
            continue
        held = () if row["held_by"] == "-" else tuple(c.strip() for c in row["held_by"].split(","))
        if row["case"] not in DISPUTED_SEAS_CASES:
            problems.append(f"line {line}: case {row['case']!r} is not one of {', '.join(DISPUTED_SEAS_CASES)}")
        if any(not re.fullmatch(r"[A-Z]{3}", c) for c in held):
            problems.append(f"line {line}: held_by {row['held_by']!r} is not a list of alpha-3 cards")
        if (row["case"] == "none") != (not held):
            problems.append(f"line {line}: a {row['case']!r} row with held_by {row['held_by']!r}")
        if row["case"] == "joint" and len(held) < 2:
            problems.append(f"line {line}: a joint regime held by {row['held_by']!r}")
        rows[mrgid] = {**row, "_held": held}
    if problems:
        raise ValueError(f"{path}: " + "; ".join(problems))
    return rows


def subdivision_land_path(cfg) -> Path:
    """`subdivision_land.tsv`, beside the run's master file of note text (`assets/notes/`)."""
    notes = getattr(cfg, "notes_file", None)
    return (Path(notes).parent if notes else datasets.resolve("assets/notes")) / SUBDIVISION_LAND_FILE


def subdivision_overture_land_path(cfg) -> Path:
    """`subdivision_overture_land.tsv`, beside the run's master file of note text (`assets/notes/`)."""
    notes = getattr(cfg, "notes_file", None)
    return (Path(notes).parent if notes else datasets.resolve("assets/notes")) / SUBDIVISION_OVERTURE_LAND_FILE


def load_subdivision_overture_land(path: Path) -> dict[str, dict[str, str]]:
    """The `ovt` countries whose units are drawn as their region's whole area cut to Overture's land:
    alpha-3 -> row. Read exactly as `subdivision_trim.tsv` is (`load_subdivision_trim`): absent is an
    empty list, a file that is there is read strictly, every problem at once, and a row needs its ruling."""
    return load_subdivision_trim(path, what="an Overture land cut")


def load_subdivision_land(path: Path) -> dict[str, dict[str, str]]:
    """The countries whose subdivisions are drawn cut to Natural Earth's land: alpha-3 -> row.

    Read exactly as `subdivision_trim.tsv` is (`load_subdivision_trim`): absent is an empty list, a
    file that is there is read strictly, every problem at once, and a row needs its ruling."""
    return load_subdivision_trim(path, what="a land cut")


def load_subdivision_trim(path: Path, what: str = "a trim") -> dict[str, dict[str, str]]:
    """The countries whose subdivisions are drawn clipped to the country card's outline: alpha-3 -> row.

    An absent file is an empty list - every subdivision drawn as its dataset publishes it. A file
    that is there is read strictly, every problem at once: a missing column, a country that is not
    an alpha-3, a country listed twice, no reason, or a `ruled` cell that does not name a date and a
    person (`SUBDIVISION_TRIM_RULED`).
    """
    path = Path(path)
    if not path.exists():
        return {}
    import csv

    text = path.read_text(encoding="utf-8-sig")
    reader = csv.DictReader(text.splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE)
    missing = [c for c in SUBDIVISION_TRIM_COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise ValueError(f"{path}: missing column(s) {', '.join(missing)}")
    rows: dict[str, dict[str, str]] = {}
    problems: list[str] = []
    for line, row in enumerate(reader, start=2):
        row = {k: (v or "").strip() for k, v in row.items() if k is not None}
        country = row.get("country", "")
        if not re.fullmatch(r"[A-Z]{3}", country):
            problems.append(f"line {line}: {country!r} is not an alpha-3 country")
            continue
        if country in rows:
            problems.append(f"line {line}: {country} is listed twice")
            continue
        if not row.get("reason"):
            problems.append(f"line {line}: {country} has no reason")
        if not SUBDIVISION_TRIM_RULED.fullmatch(row.get("ruled", "")):
            problems.append(f"line {line}: {country} ruled {row.get('ruled', '')!r} does not read "
                            f"`ruled <date> by <name> (@<handle>)` - {what} needs the ruling")
        rows[country] = row
    if problems:
        raise ValueError(f"{path}: " + "; ".join(problems))
    return rows


def load_panel_water(path: Path) -> dict[str, dict[str, str]]:
    """The cards whose detail panel draws Overture's water: code -> the row.

    An absent file is an empty list - every panel draws Natural Earth's lakes, which is what
    every card did before the table existed. A file that is there is read strictly: a missing
    column, an empty code or a code listed twice is refused, with every problem at once.
    """
    path = Path(path)
    if not path.exists():
        return {}
    import csv

    text = path.read_text(encoding="utf-8-sig")
    reader = csv.DictReader(text.splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE)
    missing = [c for c in PANEL_WATER_COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise ValueError(f"{path}: missing column(s) {', '.join(missing)}")
    rows: dict[str, dict[str, str]] = {}
    problems: list[str] = []
    for line, row in enumerate(reader, start=2):
        code = (row.get("code") or "").strip()
        if not code:
            problems.append(f"line {line}: no code")
        elif code in rows:
            problems.append(f"line {line}: {code} is listed twice")
        elif not (row.get("reason") or "").strip():
            problems.append(f"line {line}: {code} has no reason")
        else:
            rows[code] = {k: (v or "") for k, v in row.items() if k is not None}
    if problems:
        raise ValueError(f"{path}: " + "; ".join(problems))
    return rows


def panel_zoom_path(cfg) -> Path:
    """`panel_zoom.tsv`, beside the run's master file of note text (`assets/notes/`)."""
    notes = getattr(cfg, "notes_file", None)
    return (Path(notes).parent if notes else datasets.resolve("assets/notes")) / PANEL_ZOOM_FILE


def load_panel_zoom(path: Path) -> dict[str, dict[str, str]]:
    """The cards whose detail panel takes a floor of its own: code -> the row.

    An absent file is an empty list - every panel framed on `RenderSpec.min_extent_m` and drawn
    from the card's datasets, which is what every card did before the table existed. A file that
    is there is read strictly, every problem at once: a missing column, an empty or repeated code,
    a floor that is not a positive number of kilometres, a `context` other than
    `PANEL_ZOOM_CONTEXTS`, an empty `reason` or `evidence`, a `frame_point` that is not `lat, lon`
    (`parse_frame_point`; the column is optional and an empty cell frames as before).
    """
    path = Path(path)
    if not path.exists():
        return {}
    import csv
    import math

    text = path.read_text(encoding="utf-8-sig")
    reader = csv.DictReader(text.splitlines(), delimiter="	", quoting=csv.QUOTE_NONE)
    missing = [c for c in PANEL_ZOOM_COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise ValueError(f"{path}: missing column(s) {', '.join(missing)}")
    rows: dict[str, dict[str, str]] = {}
    problems: list[str] = []
    for line, raw in enumerate(reader, start=2):
        row = {k: (v or "").strip() for k, v in raw.items() if k is not None}
        code = row["code"]
        try:
            floor = float(row["floor_km"])
        except ValueError:
            floor = float("nan")
        if not code:
            problems.append(f"line {line}: no code")
        elif code in rows:
            problems.append(f"line {line}: {code} is listed twice")
        elif not (floor > 0 and math.isfinite(floor)):
            problems.append(f"line {line}: {code}: floor_km {row['floor_km']!r} is not a positive number")
        elif row["context"] not in PANEL_ZOOM_CONTEXTS:
            problems.append(f"line {line}: {code}: context {row['context']!r} is not one of "
                            f"{', '.join(PANEL_ZOOM_CONTEXTS)}")
        elif not row["reason"] or not row["evidence"]:
            problems.append(f"line {line}: {code} has no reason or no evidence")
        else:
            try:
                parse_frame_point(row.get(PANEL_ZOOM_FRAME_POINT, ""))
            except ValueError as exc:
                problems.append(f"line {line}: {code}: {exc}")
                continue
            rows[code] = row
    if problems:
        raise ValueError(f"{path}: " + "; ".join(problems))
    return rows


def _release() -> str:
    """The pinned Overture release (`overture.RELEASE`), read when asked."""
    from . import overture

    return overture.RELEASE


def overture_base_dir(overture_dir: Path, kind: str) -> Path:
    """Where one type of Overture's `base` theme (`water`, `land`) of the pinned release is mirrored."""
    return _readers.overture_base_dir(overture_dir, kind, _release())


def overture_water_dir(overture_dir: Path) -> Path:
    return overture_base_dir(overture_dir, "water")


def check_overture_base(overture_dir: Path, kind: str) -> Path:
    """The mirrored ``kind`` type of the pinned release's `base` theme, or a loud error saying how to get it
    (`wif_map.readers.check_overture_base`). **Never a silent fallback to Natural Earth**: an absent mirror, a file
    still downloading (`.part`) and a pull that never wrote its stamp are all refused."""
    release = _release()
    return _readers.check_overture_base(
        overture_dir, kind, release,
        how=f"pull it with `uv run python -m src.overture --theme base --type {kind} --pull` (release {release})")


def _check_base(overture_dir: Path, which: str) -> Path:
    """The mirror the `base` reader ``which`` reads, checked here first so a missing or half-pulled mirror is
    refused with this project's own instruction for pulling it (:func:`check_overture_base`)."""
    return check_overture_base(overture_dir, _readers._base_selection(which)[0])


def check_overture_water(overture_dir: Path) -> Path:
    """The mirrored `water` type of the pinned release (:func:`check_overture_base`)."""
    return check_overture_base(overture_dir, "water")


def read_overture_land(wanted: dict[str, tuple[str, float, float]],
                       overture_dir: Path) -> dict[str, tuple[str, str, BaseGeometry]]:
    """``code -> (name, class, geometry)`` for each ``code -> (id, lon, lat)`` in ``wanted``: the `base` land row with
    that **id** whose bbox holds the point, from the pinned local mirror (`wif_map.readers.read_overture_land`)."""
    check_overture_base(overture_dir, "land")
    return _readers.read_overture_land(wanted, overture_dir, _release())


def read_ground_clip_rows(region: str, overture_dir: Path, table: str = "GADM_GROUND_MOVED") -> list[bytes]:
    """The stored WKB of an Overture region's land area in the pinned mirror, by its region code: a
    :data:`GADM_GROUND_MOVED` clip, or a :data:`GB_ISLANDS_FROM_OVERTURE` unit (`wif_map.readers`). One read for the
    drawing and the key (:func:`ground_clip_digest`). **Raises** where the mirror or the region is absent."""
    return _readers.read_ground_clip_rows(region, overture_dir, _release(), label=f"boundaries.{table}")


_GROUND_CLIP_DIGESTS: dict[tuple[str, str], list[str]] = {}


def read_division_rows(ids, overture_dir: Path) -> dict[str, list[bytes]]:
    """``{division id: the stored WKB of each of its land rows}`` for Overture divisions of any subtype, from the pinned
    mirror; an id the release holds no land area of is left out."""
    import duckdb

    from . import overture

    ids, out = list(ids), {}
    area = overture.parquet_glob("division_area", overture_dir)
    con = duckdb.connect()
    try:
        con.execute("SET enable_geoparquet_conversion = false")
        rows = con.execute(f"""
            SELECT division_id, geometry FROM read_parquet('{area}')
            WHERE is_land AND division_id IN ({', '.join('?' for _ in ids)})""", ids).fetchall()
    finally:
        con.close()
    for division_id, blob in rows:
        out.setdefault(division_id, []).append(bytes(blob))
    return out


def gadm_level(gid: str) -> int:
    """The level of a GADM unit's id: 1 for ``DEU.2_1``, 2 for ``DEU.2.1_1``."""
    return gid.rpartition("_")[0].count(".")


_DIVISION_DIGESTS: dict[tuple[str, str], list[str]] = {}


def division_digest(division_id: str, overture_dir: Path) -> list[str]:
    """An Overture division a table names by id (`GADM_DIVIDED`, `GADM_ADDED`, `TIER_DIVISIONS`) as a cache key holds
    it: the sha256 of each stored WKB, sorted, never the release, as `ground_clip_digest` holds a clip; one that cannot
    be read is held as the error."""
    memo = (str(Path(overture_dir).resolve()), division_id)
    if memo not in _DIVISION_DIGESTS:
        try:
            blobs = read_division_rows([division_id], overture_dir).get(division_id)
            _DIVISION_DIGESTS[memo] = (sorted(hashlib.sha256(blob).hexdigest() for blob in blobs) if blobs
                                       else ["unreadable", f"no land area for division {division_id}"])
        except Exception as exc:  # duckdb's own errors among them: an absent mirror
            _DIVISION_DIGESTS[memo] = ["unreadable", type(exc).__name__]
    return _DIVISION_DIGESTS[memo]


def division_coast_digest(division_id: str, overture_dir: Path) -> list:
    """Overture's base land in a `GADM_ADDED` division's box, as a cache key holds it (`overture_base_digest`)."""
    from shapely import wkb

    try:
        blobs = read_division_rows([division_id], overture_dir).get(division_id) or []
        return overture_base_digest("coast", union_all([wkb.loads(b) for b in blobs]).bounds, overture_dir)
    except Exception as exc:  # as `division_digest`
        return ["unreadable", type(exc).__name__]


def ground_clip_digest(region: str, overture_dir: Path) -> list[str]:
    """A :data:`GADM_GROUND_MOVED` clip as a cache key holds it: the sha256 of each stored WKB the clip unions,
    sorted - the polygons, never the release (ruled 2026-10-22 by Jens Nordmark (@nordmarj)). Memoised for the
    process; a mirror or region that cannot be read is held as the error, so the key still computes and the
    card's worker raises the same error."""
    memo = (str(Path(overture_dir).resolve()), region)
    if memo not in _GROUND_CLIP_DIGESTS:
        try:
            _GROUND_CLIP_DIGESTS[memo] = sorted(hashlib.sha256(blob).hexdigest()
                                                for blob in read_ground_clip_rows(region, overture_dir))
        except (FileNotFoundError, LookupError, OSError) as exc:
            _GROUND_CLIP_DIGESTS[memo] = ["unreadable", str(exc)]
    return _GROUND_CLIP_DIGESTS[memo]


def overture_water_by_id(water: str, near: tuple[float, float, float, float], overture_dir: Path) -> BaseGeometry:
    """One water of the pinned release's base theme, by id, whole (:data:`OVERTURE_PARTS_DROPPED`), looked for among
    those whose box meets ``near`` (lon/lat bounds). **Raises** as :func:`check_overture_water` where the mirror is absent
    or half pulled, and LookupError where it holds no such water there."""
    import duckdb
    from shapely import wkb

    folder = check_overture_water(overture_dir)
    con = duckdb.connect()
    con.execute("SET enable_geoparquet_conversion = false")
    x0, y0, x1, y1 = (float(v) for v in near)
    rows = con.execute(f"""
        SELECT geometry FROM read_parquet('{Path(folder).as_posix()}/*.parquet')
        WHERE bbox.xmin <= ? AND bbox.xmax >= ? AND bbox.ymin <= ? AND bbox.ymax >= ? AND id = ?""",
        [x1, x0, y1, y0, water]).fetchall()
    con.close()
    if not rows:
        raise LookupError(f"Overture {_release()} has no water {water} at {x0:g} {y0:g} {x1:g} {y1:g}")
    return union_all([wkb.loads(bytes(blob)) for blob, in rows])


def cut_unheld(geometry, point: tuple[float, float], reach_m: float, max_km2: float, code: str = ""):
    """``geometry`` (lon/lat) less every polygon part within ``reach_m`` of ``point`` and under ``max_km2``
    (`OVERTURE_UNHELD_GROUND`; `wif_map.readers.cut_unheld`). **Raises** where no part cut covers the point."""
    return _readers.cut_unheld(geometry, point, reach_m, max_km2, code, release=_release(),
                               label="boundaries.OVERTURE_UNHELD_GROUND")


def read_overture_parts(keys, overture_dir: Path) -> dict[str, BaseGeometry]:
    """``key -> polygon`` for each `OVERTURE_DISPUTED_PARTS` key: the one part of the region's land area in the pinned
    release that covers every guard point (`wif_map.readers.read_overture_parts`, which raises where the data moved
    under the entry). Joined on the region's code; the points select; never a name."""
    return _readers.read_overture_parts({key: OVERTURE_DISPUTED_PARTS[key] for key in keys}, overture_dir, _release(),
                                        label="OVERTURE_DISPUTED_PARTS")


def read_overture_unassigned(alpha2: str, entries, overture_dir: Path) -> dict[str, BaseGeometry]:
    """``region code -> polygon`` for each :data:`OVERTURE_UNASSIGNED_GROUND` entry of one country, in the pinned
    release (`wif_map.readers.read_overture_unassigned`, which raises where the data moved under the entry)."""
    return _readers.read_overture_unassigned(alpha2, entries, overture_dir, _release(),
                                             label="boundaries.OVERTURE_UNASSIGNED_GROUND")


from wif_map.readers import _BASE_CONNECTIONS  # noqa: E402


def overture_base_digest(which: str, bbox: tuple[float, float, float, float], overture_dir: Path) -> list[list[str]]:
    """``[[id, sha256 of its WKB as stored], ...]`` of every row the reader ``which`` keeps in ``bbox``, in `id`
    order: what a cache key holds in place of the release (ruled 2026-10-22 by Jens Nordmark (@nordmarj)), so a
    release moves a card's key only where the rows it can read changed (`wif_map.readers.overture_base_digest`)."""
    _check_base(overture_dir, which)
    return _readers.overture_base_digest(which, bbox, overture_dir, _release())


def read_overture_base_rows(which: str, bbox: tuple[float, float, float, float], overture_dir: Path) -> list[tuple]:
    """``[(id, (xmin, xmax, ymin, ymax), kind, geometry), ...]``: the rows the reader ``which`` keeps in ``bbox``,
    what the prepared store keeps of a detail panel's Overture (`wif_map.readers.read_overture_base_rows`)."""
    _check_base(overture_dir, which)
    return _readers.read_overture_base_rows(which, bbox, overture_dir, _release())


def read_overture_reefs(bbox: tuple[float, float, float, float], overture_dir: Path) -> list[BaseGeometry]:
    """The pinned release's reefs in a lon/lat box (`wif_map.readers.read_overture_reefs`)."""
    _check_base(overture_dir, "reefs")
    return _readers.read_overture_reefs(bbox, overture_dir, _release())


def read_overture_coast(bbox: tuple[float, float, float, float], overture_dir: Path) -> list[BaseGeometry]:
    """The pinned release's coast in a lon/lat box (`wif_map.readers.read_overture_coast`)."""
    _check_base(overture_dir, "coast")
    return _readers.read_overture_coast(bbox, overture_dir, _release())


def near_identical(a: BaseGeometry, b: BaseGeometry) -> bool:
    """Whether two outlines are the same lake drawn twice: the ground both cover is at least :data:`TWIN_MIN_SHARE` of
    the ground either covers. In degrees, whose scale is one over a lake."""
    small, large = sorted((a.area, b.area))
    if large <= 0 or small < TWIN_MIN_SHARE * large or not a.intersects(b):      # the shared ground is at most the smaller
        return False
    a, b = make_valid(a), make_valid(b)
    shared = a.intersection(b).area
    return shared >= TWIN_MIN_SHARE * (a.area + b.area - shared)


def without_twins(water: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """``water`` less every polygon that is a :func:`near_identical` second outline of one with a lower Overture id. The
    very same frame where there is none."""
    import shapely

    if len(water) < 2:
        return water
    ids, geoms = list(water["id"]), list(water.geometry.values)
    pairs = zip(*shapely.STRtree(geoms).query(geoms, predicate="intersects"))
    twins = {ids[i] for i, j in pairs if ids[j] < ids[i] and near_identical(geoms[i], geoms[j])}
    return water[~water["id"].isin(twins)] if twins else water


def read_overture_water(bbox: tuple[float, float, float, float], overture_dir: Path,
                        kinds: dict | None = None) -> gpd.GeoDataFrame:
    """Overture's inland water polygons whose bounding box meets ``bbox`` (lon/lat), by geometry and kind, never by
    name, from the pinned local mirror (`wif_map.readers.read_overture_water`)."""
    _check_base(overture_dir, "water")
    return _readers.read_overture_water(bbox, overture_dir, _release(), kinds)


def _gadm_name(row, primary: str, variant: str) -> str:
    """GADM's English name, falling back to its variant name.

    GADM stores a missing value as R's "NA" marker, which :func:`_text` reads as empty.
    Five ADM1 rows in the whole dataset have no name in the primary column, and exactly
    one of them - Cork, whose ``VARNAME_1`` is "Corcaigh" - has a variant to fall back
    to. The other four have nothing anywhere and still raise.

    A local-language name in ``placeEng`` is not ideal, but it is a real name for the
    right place, which the alternatives are not: Natural Earth's Ireland labels the whole
    of County Tipperary "North Tipperary", a division abolished in 2014, and
    geoBoundaries has only the four provinces.
    """
    return repair_truncation(row.get(primary)) or repair_truncation(row.get(variant))


def _named(code: RegionCode, name: str, source: str) -> str:
    """The region's English name, or a refusal.

    ``placeEng`` is the answer side of every card this project emits, so falling back to
    the code would ship a note whose answer is "GBR.1_1". Four GADM countries have a row
    with no name at all (England, Cork, Zuid-Holland and one Marshallese atoll are stored
    as R's "NA" marker); the fix is not to invent a name here but to fail during
    validation, so the country is moved to another source in the subdivision-source file.
    """
    if name:
        return name
    if code.level is Level.ADM2:
        # No alternative to offer: GID_2 is GADM's scheme and the other sources have no
        # equivalent, so the honest advice is to drop the code, not to switch source.
        raise LookupError(f"{code.value} has no name in {source}; it cannot be a card")
    raise LookupError(
        f"{code.value} has no name in {source}; pick another source for {code.country} "
        f"in the subdivision-source file"
    )


# Both subdivision sources store alternative native names **pipe-separated** in one cell -
# GADM in `NL_NAME_1`, Natural Earth in `name_local` - and `placeOri` passed the cell
# through to the card, so 37 notes read `Տավուշ|Тавуш`. `_category` has split on this since
# it was written; this is the same dataset convention reaching a second field.
#
# Which half to keep is a naming decision and it is not the same answer everywhere, so it
# is written down rather than derived:
#
#   Armenia (11)  Armenian | Russian            the first; Russian is not a native name here
#   Korea (8)     Hangul | Hanja                the first; Korean is written in Hangul
#   China (18)    Traditional | Simplified      the *second*; the mainland writes Simplified
#
# So "take the first alternative", which is what `_category` does, is wrong for thirteen of
# China's eighteen - and a positional rule cannot be right for China either, because
# Natural Earth's own order is inconsistent: `CN-HL` alone is Simplified-first. That single
# row is the reason the exception is keyed on the code, in the idiom of GADM_TRUNCATIONS:
# it states a fact about one defective cell rather than special-casing a place.
from wif_map.readers import FIRST, SECOND  # noqa: E402
# The rows: assets/notes/text_repairs.tsv, rows `gadm native-alternative`.
NATIVE_ALTERNATIVE = _JUDGEMENTS['NATIVE_ALTERNATIVE']
# The rows: assets/notes/text_repairs.tsv, rows `gadm native-alternative-by-code`.
NATIVE_ALTERNATIVE_BY_CODE = _JUDGEMENTS['NATIVE_ALTERNATIVE_BY_CODE']

# One cell where GADM wrote the separator wrong. Every other Korean row reads
# `Hangul | Hanja`; Daejeon's opens a parenthesis and never closes it, so the Hanja reached
# the card as part of the name. Keyed on the defective value like GADM_TRUNCATIONS, and
# repaired into the separator the rest of the column uses rather than into an answer, so
# the choice of half stays in one place.
#
# Not a truncation: the cell is 11 characters, nowhere near GADM's 32-character cut.
# The rows: assets/notes/text_repairs.tsv, rows `gadm native-separator`.
GADM_NATIVE_SEPARATOR = _JUDGEMENTS['GADM_NATIVE_SEPARATOR']


def native_name(value, iso3: str = "", code: str = "") -> str:
    """One native name out of a cell that may hold several (`wif_map.readers.native_name`), the half chosen by
    `NATIVE_ALTERNATIVE_BY_CODE`, else `NATIVE_ALTERNATIVE`, the separator repaired by `GADM_NATIVE_SEPARATOR`."""
    return _readers.native_name(value, iso3, code, separators=GADM_NATIVE_SEPARATOR, by_country=NATIVE_ALTERNATIVE,
                                by_code=NATIVE_ALTERNATIVE_BY_CODE)


