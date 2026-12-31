"""Second-level subdivisions: a fourth level of cards, declared per country by one table.

**Second-level subdivisions get cards where the tier is region-like, Belgium's ten provinces the pilot** (ruled
2026-12-08 by Jens Nordmark (@nordmarj), all as recommended): a fourth level, tagged
`WiF::level::second-level-subdivision`, its captions `Flag of a second-level subdivision`, `Emblem of a second-level
subdivision` and `Capital of a second-level subdivision`; the first-level cards stay beside them; a second-level card
is also tagged under its first-level unit (`WiF::country::Belgium::Flemish_Region`), and that unit's own card gains the
same tag; ground no second-level unit holds is a grey gap on their maps and a miss on their tap card (the
Brussels-Capital Region, which belongs to no province); the tier gets shared bases of its own, numbered after the first
level's.

**The table** (`assets/notes/second_level_units.tsv`) is the whole declaration: one row per card, naming its code (an
ISO 3166-2 code), its country, the dataset and level that draw it, the dataset's own unit (its id there, GADM's
`GID_2` or Overture's division id), the first-level card it lies in, its category, and a point inside its ground that
guards the join: the frame is refused where the unit no longer covers its point (the dataset was renumbered or
redrawn). A country has one dataset and level for its whole tier: GADM's second or third level, or its first where the
first-level cards are unions of GADM's units (`boundaries.GADM_JOINED`: Sri Lanka's districts), Overture's counties
(`--dataset ovt`), or OCHA COD-AB's `admin2` units by P-code (`--dataset cod`), from the pinned edition (`READERS`). Adding a country is adding its rows: measured by
`uv run python -m src.secondlevel --measure ISO3 --category WORD` and two routes to the codes (below), which joins
each unit to its first-level card on geometry, never on a name; `--apply` adds the rows the table lacks.

**A card the dataset draws as several units lists them all in its `unit` cell**, separated by single spaces, as a gap's
row does: its ground is theirs taken as one, so no border between them is left (`joined`). A unit of the dataset
belongs to one row only. No tier has such a card now: Bavaria's districts are other areas (`boundaries.TIER_JOINED`;
ruled 2026-12-31 by Jens Nordmark (@nordmarj)). The dataset has no name for such a card; the English name its record
starts from is a row of `card_rulings.tsv` (`JOINED_UNIT_NAMES`), which `regions.tsv` adjudicates as it does a
dataset's. The measurement reads which units belong together from the table, or from the person's row of
`code_keys.tsv` that names them all, and then codes and measures the joined unit as any other (`joined_cells`).

**A unit's code is found by two routes that must agree.** A route is one way of reading a unit's ISO 3166-2 code:
the drawing dataset's own code column (`--column CC_2`: GADM's holds France's department numbers, the part of the
code after `FR-`), or a join on geometry to another dataset's units that carry a code or lead to one
(`--reference`, `REFERENCES`), or GeoNames' admin-2 code of the unit, joined by the entry's point lying inside the
unit (`--reference gn2`, `ADMIN2_POINTS`: `ES.51.AL` gives `ES-AL`; the dump on disk, never fetched). The two must
read their codes from different datasets (`Route.reads`), each must
give the unit a code, the codes must be the same, and the ISO 3166-2 register must hold it (or
`iso3166_2.PROVISIONAL` name it); a code two units take keys neither. Every other unit is left out and listed with
what each route gave. A code the register has replaced is followed through `iso3166_2.current`, whichever route
read it. Geometry, codes and ids only: no route reads a name.

**Several pairs of routes may be asked at once** (`--pair gn2,ne --pair gn2,ovt2-ne`), for a tier no one pair covers:
a unit takes the code the first pair that agrees gives it, and none where two pairs agree on different codes or where
a person's row (`--pair ruled,gn2`) names another code than the pairs agree on. **A tier of several kinds** takes its
category from `--category` and the units of another kind from `--category-for`, or each unit's from the ISO 3166-2
register's category of its code (`--register-category`). **A code that waits for a person's ruling is held**
(`--hold`): its unit is left out and listed with what the routes gave it, whatever they say.

**The ISO 3166-2 article is a route of its own** (`--reference ovt2-iso`, `src/isolinks.py`): the code whose link in
the country's ISO 3166-2 article on English Wikipedia reaches the unit's own English article, the article its
Overture county's item names, a redirect followed through the action API's stored answer; joined on items and page
ids. It reads its codes from Wikipedia, so it pairs with `ovt2-wd` on a tier Overture draws: there the county is the
unit itself and its item the card's own identity (`own_items`), so Overture gives neither route its code. Both routes
then rest on that one item, as every Overture-drawn tier's pairs do.

**A code may be read from English Wikipedia's ISO 3166-2 article** (`--reference wp-iso`, `ISO_ARTICLE`), for a tier
whose units GeoNames and Natural Earth do not code: the stored article's row links the code to the unit's own
article, that page is the article of the item the unit's Overture county names, and the code is the unit's
(`src.isoarticle`: the mirror, and the action API's stored answers on the links it does not resolve). It reads
Wikipedia and Overture, so it may stand beside `gn2-wd`, which reads GeoNames and Wikidata's `P300`. **This route
alone joins a unit to the county it lies in**: the unit lying `MATCH_SHARE` in the county, each the other's best
match, whatever share of the county the unit covers, since a county's land may run into river channels and sea the
unit leaves out (six of Bangladesh's coastal districts; ruled 2026-12-15 by Jens Nordmark (@nordmarj)). The code
must still be the one the article links to that county's item.

**China's national division code is read by two routes of its own** (`DIVISION_CODES`, `ovt2-p442`, Wikidata's
`P442` of the item Overture's county names; `INFOBOX_DIVISION_CODES`, `wp-division`, the code that item's English
article gives in its lead infobox under a label naming it, or in the first column of its table of division codes),
each pairing with `gn2`, and with each other on a tier Overture draws, as `ovt2-iso` pairs with `ovt2-wd`.

**A unit whose dataset names no item is reached by a point** (`--reference wp-point`, `wd-point`, `ne-point`,
`src/pointroutes.py`): the English article whose own coordinates lie inside the unit, and the code the country's ISO
3166-2 article links to it, or its item's in Wikidata's stored answers; or Natural Earth's polygon that holds the unit's
inner point and whose own the unit holds.

**A provisional code may be read from COD-AB's P-code** (`--reference cod1` or `cod2`, `CODAB_TIER`), for a tier
the register holds no codes of whose provisional codes number COD-AB's units (Côte d'Ivoire's `CI-R03` is COD-AB's
`CI03`): the unit joined to COD-AB's unit on geometry, each the other's best match, and the code a person's row gives
that P-code (`dataset_codes.tsv`, rows `cod tier-code`). It stands beside `ruled`, the person's rows naming the
drawing dataset's units: the two agree where the person's unit is COD-AB's by its ground.

**Drawn as a first level of its own.** A second-level card is a first-level `RegionCode` to the map pipeline - framed
on its country, read, keyed and drawn as one - drawn apart from its country's first level as the other-area cards are
(`boundaries.BoundaryStore.apart_source`, `prepared.apart_entries`): its siblings are the other units of its tier, its
gap the country's ground none of them holds, its store entry one its whole tier shares
(`prepared.second_level_entry`). Only its level (`notes.card_level`), its region
tag and its shared bases' group (`sharedmaps.group_of`) say it is the second level.

**The first-level borders are drawn heavier on a second-level card's maps** (ruled 2026-12-09 by Jens Nordmark
(@nordmarj): "if the second level aligns with the first level boundaries, such that all second level units belong
exclusively to one first level unit for a particular nation, then we draw first order boundaries thicker on the
second level map"): the borders between first-level units drawn again at `REGION_BORDER_LINEWIDTH` points, three
times the tier's own edge, in the same colour, on the main map, in the detail panel and on the tap card's map alike.
The lines follow the tier's own geometry (`region_border_lines`): the pieces of one first-level group's outline that
lie along another group, a group being the units that share a `parent`, so no second dataset's line is drawn beside
the tier's; the coast and the country's outline are not redrawn, and no parent is tinted. Nesting is what the table
records: `measure` admits a unit only where one first-level card holds `PARENT_SHARE` of it.

**The edge of a gap is heavy too, where the gap is a first-level card** (the same ruling: the ring round the
Brussels-Capital Region), never a seam sliver between two datasets' outlines. The gaps that count are a measured
list, `assets/notes/second_level_gaps.tsv`: one row per first-level card that the tier's dataset holds as a unit of
its own and that holds no unit of the tier, with a point deep inside its ground. A part of the gap is that card's
ground where it holds the row's point (`gap_parts_listed`); every other part gets no line. The measurement writes
the rows beside the units' (`measure_tier`), and a tier's key holds them (`gap_stamp`).

**A unit that is a first-level card is no unit of the tier, and the gaps' table is the record of it.** The dataset
may hold a first-level card as a unit of the tier's level under the card's own code (Brussels, `BE-BRU`) or under
another (GADM's Madrid is the province `ES-M`, the card the community `ES-MD`). The measurement finds the second
kind by its ground: the unit lies `PARENT_SHARE` in the card, holds `MATCH_SHARE` of it, and is the only unit of the
dataset lying in it. Either kind is left out of the tier and written as a gap row with its measurement, and from
then on the two tables decide, not the measurement: a unit the gaps' table lists is that card and never a row of the
tier, a unit the units' table lists stays a unit of the tier, and the tables are refused where they contradict each
other (`parse_gaps`). So a gap row a person wrote, for a unit the measurement's shares do not reach, stands, and the
measurement says it read it.

**Ground that is no card is a gap row too, with the ordinary edge** (ruled 2026-12-15 by Jens Nordmark (@nordmarj):
the Philippines' cities independent of a province, "Grey, ordinary border", and Bangsamoro's Special Geographic Area,
"One grey gap, COD-AB"). Its `card` cell is `NO_CARD`, and its unit is read from another dataset or level than the
tier's (`NO_CARD_LEVELS`): an Overture locality by its division id, a COD-AB unit by its P-code. Such a row is written
by a person, never by the measurement, which says where its point still lies in a unit of the tier. On the tier's
maps its part of the gap is kept wherever the sea is, as a card's is (`engine.Card.gap_keep`), and gets no heavier
line (`engine.Card.region_borders` reads only the cards' parts); where two such gaps touch (Cebu City and Mandaue)
the border between them is drawn at the tier's own weight (`gap_divide_lines`), and where one touches a card's gap
the card's edge is heavy. Where the tier's dataset draws such ground inside a unit, the unit is read less it
(`boundaries.OVERTURE_COUNTY_CUTS`). **Two routes that share a dataset** are refused unless a person accepted that
pair for the country (`SHARED_PAIRS`; the Philippines' `ovt2-ne` with `ovt2-wd`), and a row coded by such a pair says
so.

    uv run python -m src.secondlevel --status
    uv run python -m src.secondlevel --measure BEL --category province --reference gb2 --reference ne [--apply]
    uv run python -m src.secondlevel --measure FRA --category department --column CC_2 --reference ne [--apply]
    uv run python -m src.secondlevel --measure ESP --category province --reference ne --reference gn2 [--apply]
    uv run python -m src.secondlevel --pull-items BIH --like Q18248 --in Q225
    uv run python -m src.secondlevel --measure BIH --category canton --reference ruled --reference gn2-wd [--apply]
    uv run python -m src.secondlevel --measure ITA --dataset ovt --category province --pair gn2,ne \
        --pair gn2,ovt2-wd [--apply]
    uv run python -m src.secondlevel --measure BGD --category district --category-for BD-01,BD-29,BD-56="hill district" \
        --reference wp-iso --reference gn2-wd [--apply]
    uv run python -m src.secondlevel --measure MAR --dataset ovt --register-category --reference ovt2-wd \
        --reference ovt2-iso [--hold CODE,...] [--apply]
    uv run python -m src.secondlevel --measure PHL --dataset ovt --category province --pair ne,ovt2-wd \
        --pair gn2,ovt2-wd --pair ovt2-ne,ovt2-wd --pair ruled,ovt2-wd [--apply]
    uv run python -m src.secondlevel --measure CIV --category region --reference ruled --reference cod1 [--apply]
    uv run python -m src.secondlevel --measure ZAF --dataset cod --category "district municipality" \
        --category-for ZA-CPT,ZA-BUF,...="metropolitan municipality" --column adm2_name1 --reference ruled [--apply]
    uv run python -m src.secondlevel --measure RWA --category district --column CC_2 --reference gn2 [--apply]
    uv run python -m src.secondlevel --measure DEU --category district --column CC_2:3 --reference gn2 [--apply]
    uv run python -m src.secondlevel --measure NPL --dataset cod --category district --column pcode:-3 \
        --reference ruled [--apply]
    uv run python -m src.secondlevel --measure GBR --dataset ovt --category "council area" \
        --category-for GB-AGY,...=county --pair ruled,ne --pair ruled,wd-point --pair ruled,wp-point [--apply]
    uv run python -m src.secondlevel --pull-division-codes CHN
    uv run python -m src.secondlevel --pull-division-items CHN
    uv run python -m src.secondlevel --measure CHN --dataset ovt --category "prefecture-level city" \
        --category-for CN-2224,...="autonomous prefecture" --reference gn2 --reference ovt2-p442 [--apply]
    uv run python -m src.secondlevel --measure CHN --dataset ovt --category "prefecture-level city" ... \
        --pair gn2,ovt2-p442 --pair gn2,wp-division --pair ovt2-p442,wp-division [--apply]
"""
from __future__ import annotations

import argparse
import csv
import functools
import re
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from . import datasets, judgements as _judgements

TABLE = "second_level_units.tsv"
COLUMNS = ("code", "country", "dataset", "level", "unit", "parent", "category", "lon", "lat")
# The level's name in its tag, its captions and its shared bases' group (ruled 2026-12-08 by Jens Nordmark (@nordmarj)).
LEVEL_NAME = "second-level-subdivision"
# The name `BoundaryStore.apart_source` gives the tier's frame: never a dataset's name, so a key naming it names this
# table's frame (its dataset, level and rows), and no first-level source can be mistaken for it.
SOURCE = "level2"
# The datasets a second level may be drawn from, each with the levels it has and the `BoundaryStore` reader of each,
# whose frame is indexed by the dataset's unit: GADM's `GID_n` units (its first level where `tier_level` says so),
# Overture's `county` divisions by division id, and OCHA COD-AB's `admin2` units by P-code, from the pinned edition
# (`codab.read_tier`; a missing or half-pulled edition stops the run).
READERS = {("gadm", 1): "adm1", ("gadm", 2): "adm2", ("gadm", 3): "adm3", ("ovt", 2): "admin2_ovt",
           ("cod", 2): "admin2_cod"}
DATASETS = {dataset: tuple(level for d, level in READERS if d == dataset) for dataset, _ in READERS}
# Moves every second-level card's key: how the frame is read from the table and the dataset, and how its gap is drawn
# (2: the ground no unit of the tier holds grey, `engine.Card.land_layers`; 3: the borders between first-level units
# and the edge of a listed gap drawn heavier, `engine.Card.paint_claimed_ground`; 4: a listed gap kept where it
# touches the sea, `engine.Card.gap_keep`).
ALGORITHM_VERSION = 4
# How the units one row lists are taken as one (`joined`); in the key of a country with such a row, and of no other
# (`stamp_joined`). Bump it when the way they are joined changes.
JOINED_VERSION = 1
# The English name a card drawn as several units starts from, which no dataset gives (`card_rulings.tsv`, rows
# `joined-unit-name`): ``card code -> name``; `regions.tsv` holds the adjudicated one.
JOINED_UNIT_NAMES: dict[str, str] = _judgements.loaded()["secondlevel.JOINED_UNIT_NAMES"]
# The border between two listed gaps that touch (Asturias and Cantabria, Navarre and La Rioja on Spain's provinces),
# drawn like every other first-level border (ruled 2026-12-11 by Jens Nordmark (@nordmarj)). It is in the key of a
# country that lists two gaps or more, and of no other (`gap_stamp`); bump it when how the line is found changes.
GAP_DIVIDE_VERSION = 1
GAP_DIVIDE_SIMPLIFY_PX = 0.25
# The gaps whose edge is a first-level border: the first-level cards that hold no unit of the tier.
GAPS_TABLE = "second_level_gaps.tsv"
GAP_COLUMNS = ("country", "card", "dataset", "level", "unit", "lon", "lat")
# A gap row that is no card: ground the law puts in no unit of the tier and that is no first-level card either (the
# Philippines' independent cities, ruled 2026-12-15 by Jens Nordmark (@nordmarj): "Grey, ordinary border"). Its
# `card` cell is `NO_CARD`; its ground is read from a dataset and level of `NO_CARD_LEVELS`, by the unit's own key:
# an Overture division of the subtype named (its id), or a COD-AB unit of the level named (its P-code). China's
# county-level units directly under a province are no part of any prefecture-level unit (ruled 2026-12-23 by Jens
# Nordmark (@nordmarj): "Grey gap rows"): Overture draws most as a `localadmin` under the region, and two, the XPCC's
# 4th Division and Caohu, as counties (`ovt` 2, read from the tier's frame) that are no unit of the tier.
NO_CARD = "-"
NO_CARD_LEVELS = {"ovt": ("locality", "localadmin", 2), "cod": (2, 3)}
# The border between two gaps that are no card, drawn at the tier's own weight; in the key of a country that lists
# such a gap, and of no other (`gap_stamp`).
NO_CARD_LINES_VERSION = 1
# The first-level borders on a second-level card's maps (ruled 2026-12-09 by Jens Nordmark (@nordmarj): "2.4"): their
# weight in points, three times the tier's own edge (`RenderSpec.sibling_linewidth`, 0.8); how near another group or a
# listed gap a group's outline must lie to be their border, in canvas pixels (a drawn outline is simplified, punched
# and clipped, so two neighbours' edges are not always the same line; the gap is simplified apart from the units); and
# the shortest line drawn, in canvas pixels (a crumb where three outlines meet is no border).
REGION_BORDER_LINEWIDTH = 2.4
REGION_BORDER_TOLERANCE_PX = 0.75
REGION_BORDER_MIN_PX = 3.0
# The measurement's thresholds: a unit takes a reference code where each is the other's best match and both shares
# reach this; a unit lies in the first-level card holding at least this share of it.
MATCH_SHARE = 0.9
PARENT_SHARE = 0.9
# The ISO 3166-2-keyed datasets a measurement joins to (`BoundaryStore._iso_readers`), as a row's `#why` names
# them, and the dataset each reads its codes from. COD-AB's P-codes and the World Bank's codes are never ISO codes,
# and neither dataset is a reference.
REFERENCES = {"gb2": "geoBoundaries' ADM2", "ovt": "Overture's divisions", "gb": "geoBoundaries' ADM1",
              "ne": "Natural Earth's states and provinces"}
REFERENCE_READS = {"gb2": "geoBoundaries", "gb": "geoBoundaries", "ovt": "Overture", "ne": "Natural Earth"}
# The reference that reaches a code through an item: Overture's counties carry no code of their own, but each names
# a Wikidata item, and Natural Earth's states and provinces name an item beside their code (`NE_ITEM_COLUMN`). Its
# geometry is Overture's and its codes Natural Earth's, so it is independent of neither.
COUNTY_ITEMS = "ovt2-ne"
NE_ITEM_COLUMN = "wikidataid"
# The same county and item, the code read from the item itself: its ISO 3166-2 code (P300), from the newest answer of
# Wikidata that asked the item (`planned.PULLS`, `--pull-codes`). Independent of Natural Earth and of GeoNames.
COUNTY_ITEM_CODES = "ovt2-wd"
# The reference that reads GeoNames' admin-2 codes (`admin2Codes.txt`: `ES.51.AL`, the country, GeoNames' own
# first-level code and the admin-2 code), each entry joined to the unit its feature's point lies in. GeoNames has no
# boundaries, so the join is a point in a polygon; the code is the part after the second dot, read as the part of
# the ISO 3166-2 code after the country's alpha-2 and the hyphen. Where a country's admin-2 codes are not ISO's,
# the other route and the register refuse them.
ADMIN2_POINTS = "gn2"
GEONAMES_ADMIN2_FILE = "admin2Codes.txt"
GEONAMES_FEATURE_FILE = "allCountries.txt"
# The reference that reads a code through a Wikidata item, for units GeoNames numbers by its own ids: the GeoNames
# admin-2 entry whose feature's point lies in the unit, the one item that names its geonameid (P1566), and that item's
# ISO 3166-2 code (P300), from the answer `pull_items` stored. Joined on the point and the id, never on a name.
POINT_ITEMS = "gn2-wd"
ITEM_PULLS = datasets.path("wikidata/second_level/items")
# The reference that is a person's: the codes of `code_keys.tsv` whose row names the unit the code is for, a provisional
# one (`judgements.provisional_units`), for a unit the ISO 3166-2 register holds no code of, or one of the register's
# that a person ruled is the unit's (`judgements.ruled_units`). The second route must still give the same code.
RULED_UNITS = "ruled"
# The second kind: ``code -> why`` the register's code is the unit's (`code_keys.tsv`, rows `ruled-unit`).
RULED_UNIT_CODES: dict[str, str] = _judgements.loaded()["secondlevel.RULED_UNIT_CODES"]
OTHER_REFERENCES = (COUNTY_ITEMS, COUNTY_ITEM_CODES, ADMIN2_POINTS, POINT_ITEMS, RULED_UNITS)
# The reference that reads a code from English Wikipedia's ISO 3166-2 article of the country, as stored in the mirror
# (`src.isoarticle`): the article's row links the code to the unit's own article, that page is a Wikidata item's
# article, and the item is the one the unit's Overture county names (`_county_items`). Joined on the link, the page's
# id, the item's id and geometry, never on a name; independent of Wikidata's `P300` and of GeoNames.
ISO_ARTICLE = "wp-iso"
OTHER_REFERENCES = (*OTHER_REFERENCES, ISO_ARTICLE)
# The reference that reads a code from Wikipedia's copy of the register: the county's item, its English article as the
# mirror stores it, and the code whose link in the country's ISO 3166-2 article reaches that article, a redirect
# followed through the action API's stored answer (`src/isolinks.py`). Joined on items and page ids, never on a name.
ARTICLE_LINKS = "ovt2-iso"
OTHER_REFERENCES = (*OTHER_REFERENCES, ARTICLE_LINKS)
# The reference that reads a national division code from the item Overture's county names: the People's Republic of
# China's administrative division code (GB/T 2260; Wikidata `DIVISION_CODE_PROPERTY`, P442), its current statements
# only (no end time, not deprecated), from the newest answer `pull_division_codes` stored. The unit's code is the
# country's alpha-2 and the first `DIVISION_CODE_DIGITS` digits, the prefecture level's (`CN-4403`, Shenzhen's `44 03`:
# ruled 2026-12-23 by Jens Nordmark (@nordmarj): "CN-4403 style"); a value with any other digit after them is a county's
# or a township's, never the tier's, and is refused. Joined on the county's division id and the item's id, never on a
# name; independent of GeoNames.
DIVISION_CODES = "ovt2-p442"
DIVISION_CODE_PROPERTY = "P442"
DIVISION_CODE_DIGITS = 4
OTHER_REFERENCES = (*OTHER_REFERENCES, DIVISION_CODES)
# The reference that reads the same national division code from English Wikipedia (ruled 2026-12-23 by Jens Nordmark
# (@nordmarj): "Build a third route", for the units one route misses): the item the unit's Overture county names
# (`_county_items`), the item's English article as the mirror stores it (`isolinks.item_pages`, the revision the index
# names), and the code the article's lead infobox gives under a label naming the division code
# (`infobox_division_codes`) or its table of division codes gives in the column that table opens with
# (`table_division_codes`: ruled the same day, "Widen route; rows for two", for Zhuhai and Zhongshan, whose infoboxes
# give none), its first `DIVISION_CODE_DIGITS` digits the tier's (`division_code`); a page whose infobox and tables give
# two codes gives none. Joined on items, page ids, a parameter's label and a column's heading, never on a name. It
# reads its codes from Wikipedia, so it may stand beside `ovt2-p442` (Wikidata) and `gn2` (GeoNames); on a tier
# Overture draws the county is the unit itself and its item the card's own identity, so Overture gives it no code, as
# `ovt2-iso`'s (`isolinks.route`); any other tier reads Overture's counties too.
INFOBOX_DIVISION_CODES = "wp-division"
OTHER_REFERENCES = (*OTHER_REFERENCES, INFOBOX_DIVISION_CODES)
# A lead infobox's parameters that label another's value, with the value's parameter: `custom_label4_sec1` labels
# `custom_data4_sec1` (the form China's prefecture pages use most), `blank1_name_sec2` labels `blank1_info_sec2`,
# `subdivision_type2` labels `subdivision_name2` (four of Yunnan's pages). A label names the division code where it says so, or names the
# standard or its article.
INFOBOX_LABEL_RE = re.compile(r"^(custom_label|custom_type|subdivision_type|blank(\d*)_name)(.*)$")
INFOBOX_LABEL_VALUE = {"custom_label": "custom_data", "custom_type": "custom_data",
                       "subdivision_type": "subdivision_name"}
DIVISION_CODE_LABEL_RE = re.compile(r"division\s+codes?|GB/T\s*2260|行政区划代码", re.IGNORECASE)
# The references that read a unit's P-code from OCHA COD-AB by geometry, for a tier the register holds no codes of
# whose provisional codes number COD-AB's units (ruled 2026-12-15 by Jens Nordmark (@nordmarj): Côte d'Ivoire's
# regions `CI-R` and COD-AB's two digits, "with a route reading COD-AB's P-code by geometry as the second"): each unit
# joined to COD-AB's unit of the layer named (`cod1` its `admin1`, `cod2` its `admin2`), each the other's best match
# with both shares at `MATCH_SHARE` (`_mutual`), and the code the P-code's row of `dataset_codes.tsv` (rows `cod
# tier-code`) gives it, written per P-code by a person, never derived at run time. It reads COD-AB, so it may stand
# beside `ruled`, which reads `code_keys.tsv`'s rows naming the drawing dataset's units.
CODAB_TIER = {"cod1": 1, "cod2": 2}
OTHER_REFERENCES = (*OTHER_REFERENCES, *CODAB_TIER)
# The references that join on a point inside the unit, for a tier whose units name no item (`src/pointroutes.py`): its
# English article's own coordinates, with the code the country's ISO 3166-2 article links to that article (`wp-point`) or
# the ISO 3166-2 code (P300) of the article's item in Wikidata's stored answers (`wd-point`); or the points deep inside
# the unit and Natural Earth's polygon, each inside the other (`ne-point`).
UNIT_POINTS = ("wp-point", "wd-point", "ne-point")
OTHER_REFERENCES = (*OTHER_REFERENCES, *UNIT_POINTS)
# ``country -> {P-code: code}``: the provisional codes a tier's rows number COD-AB's units by (`CODAB_TIER`).
# The rows: assets/notes/dataset_codes.tsv, rows `cod tier-code`.
CODAB_TIER_CODES: dict[str, dict[str, str]] = _judgements.loaded()["secondlevel.CODAB_TIER_CODES"]
# Two routes that share a dataset are not independent, and `check_routes` refuses them, unless a person accepted that
# pair for a country (`code_keys.tsv`, rows `shared-pair`): ``(country, frozenset of the two routes) -> why``. The
# Philippines' `ovt2-ne` and `ovt2-wd`, which read one Overture county's item and its code from Natural Earth and
# from Wikidata (ruled 2026-12-15 by Jens Nordmark (@nordmarj): "Accept 37, rule 3").
SHARED_PAIRS: dict[tuple[str, frozenset], str] = _judgements.loaded()["secondlevel.SHARED_PAIRS"]

# A card's code: an ISO 3166-2 code, or a provisional code of its shape with a tail of up to four characters (South
# Africa's district municipalities keyed on the Municipal Demarcation Board's codes, `ZA-DC21`: ruled 2026-12-21 by Jens
# Nordmark (@nordmarj)). No ISO 3166-2 code has a four-character tail, so such a code never meets one.
_CODE_RE = re.compile(r"^[A-Z]{2}-[A-Z0-9]{1,4}$")
# A code read from GeoNames' admin-2 codes is ISO 3166-2's shape, its tail one to three characters, or a provisional
# code's (`_CODE_RE`, four), which the register and `iso3166_2.PROVISIONAL` then decide (`measure_tier`): China's
# admin-2 codes are GB/T 2260's four digits (`CN.30.4403`), the tier's provisional codes (`CN-4403`).
_ISO_CODE_RE = re.compile(r"^[A-Z]{2}-[A-Z0-9]{1,3}$")
_ISO3_RE = re.compile(r"^[A-Z]{3}$")
_GID1_RE = re.compile(r"^[A-Z]{3}\.\d+_\d+$")


class SecondLevelTableError(ValueError):
    """The second-level table is missing, malformed or contradicts itself: every problem at once."""


@dataclass(frozen=True)
class Unit:
    """One second-level card: its code, its country, the dataset and level drawing it, the dataset's unit, or its
    units separated by spaces as the table's cell lists them, its first-level card, its category and the point its
    ground covers (lon, lat)."""

    code: str
    country: str
    dataset: str
    level: int
    unit: str
    parent: str
    category: str
    point: tuple[float, float]

    @property
    def units(self) -> tuple[str, ...]:
        """The dataset's units that are the card: one, or every one the row's cell lists."""
        return tuple(self.unit.split())


def joined(frame, cells: Sequence[str]):
    """``frame`` (a tier's dataset, `dataset_frame`) with the units each cell lists taken as one: a row indexed by the
    cell, its ground the union of theirs, each column the value they all share and empty where they differ; their own
    rows left out, every other row as it was. A cell of one unit changes nothing, and with no cell of several the frame
    itself is returned. **Raises LookupError** for a unit the dataset does not hold or one that two cells list."""
    import geopandas as gpd
    import pandas as pd
    import shapely

    several = [cell for cell in dict.fromkeys(cells) if len(cell.split()) > 1]
    if not several:
        return frame
    members = [unit for cell in several for unit in cell.split()]
    lost = sorted(set(members) - set(frame.index))
    if lost:
        raise LookupError(f"the dataset has no unit {', '.join(lost)}")
    twice = sorted({unit for unit in members if members.count(unit) > 1})
    if twice:
        raise LookupError(f"a unit is part of one card only, and two take {', '.join(twice)}")
    rows = []
    for cell in several:
        part = frame.loc[cell.split()]
        row = {column: (part[column].iloc[0] if part[column].nunique(dropna=False) == 1 else "")
               for column in frame.columns if column != frame.geometry.name}
        row[frame.geometry.name] = shapely.union_all([shapely.make_valid(g) for g in part.geometry])
        rows.append(row)
    made = gpd.GeoDataFrame(rows, index=pd.Index(several, name=frame.index.name), geometry=frame.geometry.name,
                            crs=frame.crs)[list(frame.columns)]
    return pd.concat([frame.drop(index=members), made])


def joined_cells(iso3: str, dataset: str) -> list[str]:
    """The cells that list several of a dataset's units as one card of a country: the table's rows, then the rows of
    `code_keys.tsv` that give such a card its code (`judgements._named_units`), one that lists the units of a row of the
    table in another order left to that row."""
    from . import judgements

    cells = [u.unit for u in of_country(iso3) if u.dataset == dataset and len(u.units) > 1]
    held = {frozenset(cell.split()) for cell in cells}
    for named in (judgements.provisional_units(), judgements.ruled_units()):
        cells += [unit for country, drawn_by, unit in named if (country, drawn_by) == (iso3, dataset)
                  and len(unit.split()) > 1 and frozenset(unit.split()) not in held]
    return cells


def dataset_frame(store, iso3: str, dataset: str, level: int):
    """A country's units as a tier's dataset draws them, indexed by the dataset's unit (`READERS`). Raises LookupError
    for a dataset or level that has no reader."""
    if (dataset, level) not in READERS:
        raise LookupError(f"{iso3}'s second level is drawn from {dataset} level {level}, which has no reader")
    return getattr(store, READERS[(dataset, level)])(iso3)


def own_items(store, dest: Path | None = None) -> dict[str, str]:
    """``card -> Wikidata item`` for the cards of every tier Overture draws: the item its own division names, which says
    which unit the card is where its code does not (a code Wikidata gives no item, or gives another unit's). A card
    whose division names none takes the one item whose current national division code is the card's code, where its
    country's answer is stored (`division_code_items`, ruled 2026-12-24); else it is left out."""
    out: dict[str, str] = {}
    for iso3 in sorted({u.country for u in units().values() if u.dataset == "ovt"}):
        items = dataset_frame(store, iso3, "ovt", 2)["wikidata"]
        out.update({u.code: items[u.unit] for u in of_country(iso3) if items.get(u.unit)})
        unnamed = [u.code for u in of_country(iso3) if not items.get(u.unit)]
        if unnamed:
            by_code = division_code_items(iso3, dest)
            taken = set(out.values())
            out.update({code: by_code[code][0] for code in unnamed
                        if len(by_code.get(code, ())) == 1 and by_code[code][0] not in taken})
    return out


def table_path(notes_dir: Path | None = None) -> Path:
    return Path(notes_dir if notes_dir is not None else datasets.tables()) / TABLE


def parse(text: str, where: str = TABLE) -> dict[str, Unit]:
    """``code -> Unit``, in the table's order. **Strict**: the columns exactly, every cell well formed, a code, and
    a country's dataset unit, listed once, one dataset and level per country, a parent in the card's own country, a
    `#why` on every row. Raises `SecondLevelTableError` with every problem at once."""
    lines = text.lstrip("﻿").splitlines()
    reader = csv.DictReader(lines, delimiter="\t", quoting=csv.QUOTE_NONE)
    want = [*COLUMNS, "#why"]
    if reader.fieldnames != want:
        raise SecondLevelTableError(f"{where}: columns {reader.fieldnames} are not {want}")
    out: dict[str, Unit] = {}
    problems: list[str] = []
    tier: dict[str, tuple[str, int]] = {}
    units: set[tuple[str, str]] = set()
    for line, row in enumerate(reader, start=2):
        at = f"{where} line {line}"
        if None in row or any(v is None for v in row.values()):
            problems.append(f"{at}: not {len(want)} cells")
            continue
        r = {k: v.strip() for k, v in row.items()}
        code, country, dataset = r["code"], r["country"], r["dataset"]
        if not _CODE_RE.match(code):
            problems.append(f"{at}: {code!r} is not an ISO 3166-2 code")
        if not _ISO3_RE.match(country):
            problems.append(f"{at}: {country!r} is not an alpha-3 code")
        if dataset not in DATASETS:
            problems.append(f"{at}: dataset {dataset!r} is not one of {sorted(DATASETS)}")
        try:
            level = int(r["level"])
        except ValueError:
            problems.append(f"{at}: level {r['level']!r} is not a number")
            continue
        if dataset in DATASETS and level not in DATASETS[dataset]:
            problems.append(f"{at}: {dataset} has no level {level} a second level is drawn from")
        if not r["unit"]:
            problems.append(f"{at}: no dataset unit")
        if not _CODE_RE.match(r["parent"]) and not re.match(r"^[A-Z]{3}\.\d+_\d+$", r["parent"]):
            problems.append(f"{at}: parent {r['parent']!r} is not a first-level card code")
        elif r["parent"] == code:
            problems.append(f"{at}: {code} is its own parent")
        elif _CODE_RE.match(code) and _CODE_RE.match(r["parent"]) and r["parent"][:2] != code[:2]:
            problems.append(f"{at}: parent {r['parent']} is in another country than {code}")
        if not r["category"] or r["category"] != r["category"].lower():
            problems.append(f"{at}: category {r['category']!r} is not a lower-case term")
        try:
            lon, lat = float(r["lon"]), float(r["lat"])
        except ValueError:
            problems.append(f"{at}: point {r['lon']!r} {r['lat']!r} is not a pair of numbers")
            continue
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            problems.append(f"{at}: point {lon} {lat} is not a longitude and latitude")
        if not r["#why"]:
            problems.append(f"{at}: no #why")
        if country in tier and tier[country] != (dataset, level):
            problems.append(f"{at}: {country}'s second level is drawn from {tier[country][0]} level "
                            f"{tier[country][1]}, not also {dataset} level {level}")
        tier.setdefault(country, (dataset, level))
        for unit in r["unit"].split():
            if (country, unit) in units:
                problems.append(f"{at}: {country}'s unit {unit} is listed twice")
            units.add((country, unit))
        if r["unit"] != " ".join(r["unit"].split()):
            problems.append(f"{at}: the units {r['unit']!r} are not separated by single spaces")
        if code in out:
            problems.append(f"{at}: {code} is listed twice")
            continue
        out[code] = Unit(code, country, dataset, level, r["unit"], r["parent"], r["category"], (lon, lat))
    if problems:
        raise SecondLevelTableError("\n".join(problems))
    return out


def load(path: Path | None = None) -> dict[str, Unit]:
    """The table read strictly (`parse`); a missing table is an error, never an empty tier."""
    path = table_path() if path is None else Path(path)
    if not path.exists():
        raise SecondLevelTableError(f"{path}: the table is missing")
    return parse(path.read_text(encoding="utf-8-sig"), str(path))


@functools.cache
def units() -> dict[str, Unit]:
    """:func:`load` of the data repo's table, read once per process."""
    return load()


def is_unit(code) -> bool:
    """Whether a card code (or `RegionCode`) is a second-level card."""
    return str(getattr(code, "value", code)) in units()


def of_country(iso3: str) -> list[Unit]:
    """A country's second-level cards, sorted by code."""
    return sorted((u for u in units().values() if u.country == iso3), key=lambda u: u.code)


def parents() -> dict[str, list[str]]:
    """``first-level card -> its second-level cards``: the first-level cards that gain the region tag."""
    out: dict[str, list[str]] = {}
    for u in sorted(units().values(), key=lambda u: u.code):
        out.setdefault(u.parent, []).append(u.code)
    return out


def region_of(code) -> str | None:
    """The first-level card a card's region tag names: a second-level card's parent, or a first-level card's own code
    where it holds a second level; None for every other card (ruled 2026-12-08 by Jens Nordmark (@nordmarj))."""
    value = str(getattr(code, "value", code))
    if value in units():
        return units()[value].parent
    return value if value in parents() else None


def stamp(iso3: str) -> list[list]:
    """A country's rows as its second-level cards' key holds them: everything the frame is read from."""
    return [[u.code, u.dataset, u.level, u.unit, u.parent, list(u.point)] for u in of_country(iso3)]


def stamp_joined(iso3: str) -> dict:
    """What a country's second-level cards' key holds of how the units one row lists are taken as one (`joined`):
    nothing for a country with no such row, whose key is what it was."""
    return {"joined": JOINED_VERSION} if any(len(u.units) > 1 for u in of_country(iso3)) else {}


# ============================================================ the gaps that are first-level cards, and the borders

@dataclass(frozen=True)
class Gap:
    """One first-level card that the tier's dataset holds as a unit of its own and that holds no unit of the tier
    (the Brussels-Capital Region among Belgium's provinces), or as several that together are the card (the seven units
    GADM draws in Republika Srpska): its country, the card, the dataset and level that hold it, the dataset's unit, or
    its units separated by spaces as the table's cell lists them, and a point deep inside its ground (lon, lat).

    Or ground that is no card (`NO_CARD`): a city the law makes independent of every unit of the tier, its ground
    read from another dataset or level (`NO_CARD_LEVELS`), its level the subtype or level named there. It is a grey
    gap kept on every canvas as a card's is, with the tier's ordinary edge, never the heavier one."""

    country: str
    card: str
    dataset: str
    level: int | str
    unit: str
    point: tuple[float, float]

    @property
    def units(self) -> tuple[str, ...]:
        """The dataset's units that are the card: one, or every one the row's cell lists."""
        return tuple(self.unit.split())

    @property
    def is_card(self) -> bool:
        """Whether the gap is a first-level card; a row whose card is `NO_CARD` is ground that is no card."""
        return self.card != NO_CARD

    @property
    def key(self) -> str:
        """The row's key in the gaps' table: its card, or for ground that is no card its dataset and unit."""
        return self.card if self.is_card else f"{self.dataset}:{self.unit}"


def gaps_table_path(notes_dir: Path | None = None) -> Path:
    return Path(notes_dir if notes_dir is not None else datasets.tables()) / GAPS_TABLE


def parse_gaps(text: str, where: str = GAPS_TABLE, tier: dict[str, Unit] | None = None) -> dict[str, Gap]:
    """``key -> Gap`` (`Gap.key`: the card), in the table's order. **Strict**: the columns exactly, every cell well
    formed, a card, and a country's dataset unit, listed once, one dataset and level per country, a `#why` on every
    row. With ``tier`` (the units' table) a gap must also fit it: its country has a second level, drawn from the row's
    dataset and level, and the card is no unit of it, no unit's parent, and its dataset unit no unit's.

    A row whose card is `NO_CARD` is ground that is no card: its dataset and level are one of `NO_CARD_LEVELS`, not
    the tier's, and need not be the country's other gaps'; it is keyed on its dataset and unit. Raises
    `SecondLevelTableError` with every problem at once."""
    lines = text.lstrip("﻿").splitlines()
    reader = csv.DictReader(lines, delimiter="\t", quoting=csv.QUOTE_NONE)
    want = [*GAP_COLUMNS, "#why"]
    if reader.fieldnames != want:
        raise SecondLevelTableError(f"{where}: columns {reader.fieldnames} are not {want}")
    out: dict[str, Gap] = {}
    problems: list[str] = []
    drawn: dict[str, tuple[str, int]] = {}
    seen: set[tuple[str, str]] = set()
    tiers: dict[str, tuple[str, int]] = {}
    for u in (tier or {}).values():
        tiers.setdefault(u.country, (u.dataset, u.level))
    held = {u.parent for u in (tier or {}).values()}
    taken = {(u.country, unit) for u in (tier or {}).values() for unit in u.units}
    for line, row in enumerate(reader, start=2):
        at = f"{where} line {line}"
        if None in row or any(v is None for v in row.values()):
            problems.append(f"{at}: not {len(want)} cells")
            continue
        r = {k: v.strip() for k, v in row.items()}
        country, card, dataset = r["country"], r["card"], r["dataset"]
        no_card = card == NO_CARD
        if not _ISO3_RE.match(country):
            problems.append(f"{at}: {country!r} is not an alpha-3 code")
        if not no_card and not _CODE_RE.match(card) and not _GID1_RE.match(card):
            problems.append(f"{at}: card {card!r} is not a first-level card code")
        if no_card:
            level = int(r["level"]) if r["level"].isdigit() else r["level"]
            if dataset not in NO_CARD_LEVELS or level not in NO_CARD_LEVELS[dataset]:
                problems.append(f"{at}: ground that is no card is read from one of "
                                + ", ".join(f"{d} {lv}" for d, levels in NO_CARD_LEVELS.items() for lv in levels)
                                + f", not {dataset} {r['level']}")
        else:
            if dataset not in DATASETS:
                problems.append(f"{at}: dataset {dataset!r} is not one of {sorted(DATASETS)}")
            try:
                level = int(r["level"])
            except ValueError:
                problems.append(f"{at}: level {r['level']!r} is not a number")
                continue
            if dataset in DATASETS and level not in DATASETS[dataset]:
                problems.append(f"{at}: {dataset} has no level {level} a second level is drawn from")
        if not r["unit"]:
            problems.append(f"{at}: no dataset unit")
        try:
            lon, lat = float(r["lon"]), float(r["lat"])
        except ValueError:
            problems.append(f"{at}: point {r['lon']!r} {r['lat']!r} is not a pair of numbers")
            continue
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            problems.append(f"{at}: point {lon} {lat} is not a longitude and latitude")
        if not r["#why"]:
            problems.append(f"{at}: no #why")
        if not no_card and country in drawn and drawn[country] != (dataset, level):
            problems.append(f"{at}: {country}'s gaps are held by {drawn[country][0]} level {drawn[country][1]}, "
                            f"not also {dataset} level {level}")
        if not no_card:
            drawn.setdefault(country, (dataset, level))
        for unit in r["unit"].split():
            if (country, unit) in seen:
                problems.append(f"{at}: {country}'s unit {unit} is listed twice")
            seen.add((country, unit))
        if r["unit"] != " ".join(r["unit"].split()):
            problems.append(f"{at}: the units {r['unit']!r} are not separated by single spaces")
        if tier is not None:
            if country not in tiers:
                problems.append(f"{at}: {country} has no second level in {TABLE}")
            elif not no_card and tiers[country] != (dataset, level):
                problems.append(f"{at}: {country}'s second level is drawn from {tiers[country][0]} level "
                                f"{tiers[country][1]}, not {dataset} level {level}")
            if card in tier:
                problems.append(f"{at}: {card} is a unit of the second level, not a gap of it")
            if card in held:
                problems.append(f"{at}: {card} holds units of the second level, and is no gap of it")
            problems += [f"{at}: {country}'s unit {unit} is a unit of the second level in {TABLE}"
                         for unit in r["unit"].split() if (country, unit) in taken]
        gap = Gap(country, card, dataset, level, r["unit"], (lon, lat))
        if gap.key in out:
            problems.append(f"{at}: {gap.key} is listed twice")
            continue
        out[gap.key] = gap
    if problems:
        raise SecondLevelTableError("\n".join(problems))
    return out


def load_gaps(path: Path | None = None, tier: dict[str, Unit] | None = None) -> dict[str, Gap]:
    """The gaps' table read strictly (`parse_gaps`); a missing table is an error, never a tier without gaps."""
    path = gaps_table_path() if path is None else Path(path)
    if not path.exists():
        raise SecondLevelTableError(f"{path}: the table is missing")
    return parse_gaps(path.read_text(encoding="utf-8-sig"), str(path), tier)


@functools.cache
def gaps() -> dict[str, Gap]:
    """:func:`load_gaps` of the data repo's table, checked against the units' (`units`), read once per process."""
    return load_gaps(tier=units())


def gaps_of(iso3: str) -> list[Gap]:
    """A country's listed gaps, sorted by key (`Gap.key`: the card, for a gap that is one)."""
    return sorted((g for g in gaps().values() if g.country == iso3), key=lambda g: g.key)


def gap_stamp(iso3: str) -> dict:
    """What a country's second-level cards' key holds of the heavier borders: its listed gaps, each with its unit
    and point, and the three numbers the lines are drawn by; and, for a country that lists two gaps or more, how the
    border between two of them is found (`gap_divide_lines`) - no other country's key holds that - and, for a country
    that lists ground that is no card (`NO_CARD`), how the ordinary border between two such gaps is drawn."""
    listed = gaps_of(iso3)
    out = {"rows": [[g.card, g.dataset, g.level, g.unit, list(g.point)] for g in listed],
           "linewidth": REGION_BORDER_LINEWIDTH, "tolerance_px": REGION_BORDER_TOLERANCE_PX,
           "min_px": REGION_BORDER_MIN_PX}
    if len(out["rows"]) >= 2:
        out["between"] = [GAP_DIVIDE_VERSION, GAP_DIVIDE_SIMPLIFY_PX]
    if any(not g.is_card for g in listed):
        out["no_card"] = [NO_CARD_LINES_VERSION]
    return out


def gap_ground(store, iso3: str, gap: Gap):
    """A listed gap's ground (longitude and latitude): its dataset unit, or its units as one. A unit of the tier's
    dataset and level is read from that frame (`dataset_frame`); any other Overture division by its id, whatever its
    subtype (`BoundaryStore.ovt_division_land`: a region that is a gap, as the Philippines' Metro Manila, or a
    locality that is no card); a COD-AB unit by its P-code. **Raises LookupError** for a unit none of them holds."""
    import shapely

    # Ground that is no card read from COD-AB is read by its P-code (below), whatever level the tier is drawn from.
    if (gap.dataset, gap.level) in READERS and (gap.is_card or gap.dataset != "cod"):
        frame = dataset_frame(store, iso3, gap.dataset, gap.level)
        held = {unit: frame.loc[unit].geometry for unit in gap.units if unit in frame.index}
    else:
        held = {}
    rest = [unit for unit in gap.units if unit not in held]
    if rest and gap.dataset == "ovt":
        held.update(store.ovt_division_land(rest))
    elif rest and gap.dataset == "cod":
        from . import codab

        held.update({unit: codab.read_unit(iso3, int(gap.level), unit, store.data_dir.parent / "codab")
                     for unit in rest})
    lost = [unit for unit in gap.units if unit not in held]
    if lost:
        raise LookupError(f"{gap.key}: {GAPS_TABLE} names {', '.join(lost)}, which {gap.dataset} level {gap.level} "
                          f"does not hold")
    ground = [held[unit] for unit in gap.units]
    return ground[0] if len(ground) == 1 else shapely.union_all(ground)


def gap_divide_lines(units: dict, tolerance: float, min_length: float, simplify: float = 0.0,
                     other: Sequence = ()) -> list:
    """The borders between a country's listed gaps, as lines: ``units`` is ``first-level card -> its dataset unit as
    the canvas projects it`` (`second_level_gaps.tsv` names the unit), and a border is the piece of one unit's outline
    that lies within ``tolerance`` of another's, taken once (`region_border_lines`, each unit a group of its own).
    Two gaps that do not touch give no line, and one gap alone gives none: the gap's edge along the tier's units is
    the units' own, drawn already. ``other`` is ground that is no card (`NO_CARD`), projected the same way: a card's
    edge along it is a border too, as a card's edge always is, and it adds no line of its own. ``simplify`` thins a
    line's points by that distance, never its course."""
    import shapely

    lines = region_border_lines({card: [geom] for card, geom in units.items()}, list(other), tolerance, min_length)
    if simplify > 0:
        lines = [shapely.simplify(line, simplify, preserve_topology=True) for line in lines]
    return [line for line in lines if not line.is_empty]


def gap_parts_listed(parts: Sequence, points: Sequence[tuple[float, float]]) -> list[int | None]:
    """For each listed point (lon, lat), the index of the gap's part that holds it, or None where none does.
    ``parts`` are the polygons of a tier's gap in longitude and latitude, as its store entry keeps them: a part cut at
    the antimeridian and joined again lies past 180 degrees, so a western point is also tried 360 degrees east."""
    from shapely.geometry import Point

    out: list[int | None] = []
    for lon, lat in points:
        tries = [Point(lon, lat), *([Point(lon + 360.0, lat)] if lon < 0 else [])]
        out.append(next((i for i, part in enumerate(parts) if any(part.covers(p) for p in tries)), None))
    return out


def gap_parts_within(parts: Sequence, ground) -> set[int]:
    """The indexes of the gap's parts whose representative point ``ground`` covers: the parts of a listed gap that is
    no card (`NO_CARD`), whose ground may fall in several (the Special Geographic Area's eight municipalities lie in
    eleven), where one point names only one. ``parts`` as `gap_parts_listed` takes them; a part past 180 degrees is
    tried 360 degrees west."""
    from shapely.geometry import Point

    out = set()
    for i, part in enumerate(parts):
        point = part.representative_point()
        tries = [point, *([Point(point.x - 360.0, point.y)] if point.x > 180 else [])]
        if any(ground.covers(p) for p in tries):
            out.add(i)
    return out


def region_border_lines(groups: dict, gaps: Sequence, tolerance: float, min_length: float) -> list:
    """The first-level borders of a second-level map, as lines along the tier's own drawn geometry.

    ``groups`` is ``first-level card -> the polygons of its units as the canvas draws them`` (projected, in the
    canvas's metres), ``gaps`` the parts of the tier's gap that are first-level cards, drawn the same way. A border is
    a piece of one group's outline that lies within ``tolerance`` of another group or of such a gap: the edge two
    groups share is taken from the first of them by name, so it is one line, never two; the outline along the sea, a
    neighbouring country or a part of the gap that is not listed lies along none of them and is left out, so one
    group with no listed gap gives no line at all. Pieces shorter than ``min_length`` are dropped. The order of the
    lines depends only on the geometry and the groups' names."""
    import shapely

    shapes = {}
    for name in sorted(groups):
        polys = [g for g in groups[name] if g is not None and not g.is_empty]
        if polys:
            shapes[name] = shapely.make_valid(shapely.union_all(polys))
    ground = [g for g in gaps if g is not None and not g.is_empty]
    names = list(shapes)
    pieces = []
    for n, name in enumerate(names):
        # Only what may lie within ``tolerance`` of this group's outline can give it a border: a shape whose bounds,
        # widened by ``tolerance``, miss the group's adds nothing near its outline, and buffering the union of every
        # other group in the country once per group cost minutes on a country of many groups and gaps (China).
        reach = _widened(shapes[name].bounds, tolerance)
        others = [shape for shape in [shapes[other] for other in names[n + 1:]] + ground
                  if _overlap(reach, shape.bounds)]
        if not others:
            continue
        near = shapely.buffer(shapely.union_all(others), tolerance)
        pieces += _lines(shapely.intersection(shapely.boundary(shapes[name]), near))
    if not pieces:
        return []
    return [line for line in _lines(shapely.line_merge(shapely.union_all(pieces))) if line.length >= min_length]


def _widened(bounds, by: float) -> tuple:
    """Bounds (min x, min y, max x, max y) widened by ``by`` on every side."""
    return bounds[0] - by, bounds[1] - by, bounds[2] + by, bounds[3] + by


def _overlap(a, b) -> bool:
    """Whether two bounds (min x, min y, max x, max y) meet."""
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def _lines(geometry) -> list:
    """Every line of a geometry, in its order, whatever collection holds it; its points and polygons left out."""
    import shapely

    if geometry.geom_type in ("LineString", "LinearRing"):
        return [] if geometry.is_empty else [geometry]
    if geometry.geom_type in ("MultiLineString", "GeometryCollection"):
        return [line for part in shapely.get_parts(geometry) for line in _lines(part)]
    return []


# ======================================================================================== the measurement

def _shares(left, right):
    """``{(i, j): (share of left i, share of right j)}`` for every overlapping pair, measured in an equal-area
    projection (EPSG:6933). An outline that crosses itself is mended first (`shapely.make_valid`): the intersection of
    an invalid polygon loses ground without an error."""
    import shapely

    def mended(frame):
        return [g if g is None or g.is_valid else shapely.make_valid(g) for g in frame.to_crs(6933).geometry]

    rights = list(zip(right.index, mended(right)))
    out = {}
    for i, ga in zip(left.index, mended(left)):
        for j, gb in rights:
            if not ga.intersects(gb):
                continue
            inter = ga.intersection(gb).area
            if inter > 0:
                out[(i, j)] = (inter / ga.area, inter / gb.area)
    return out


@dataclass(frozen=True)
class Answer:
    """What one route says of one unit: its code and how the route found it (a clause of the row's `#why`), or no
    code and why not (a clause of the unit's "left out" line)."""

    code: str | None
    text: str


@dataclass(frozen=True)
class Route:
    """One way of finding the units' ISO 3166-2 codes: its name on the command line, the datasets it reads its codes
    from (two routes that share one are not independent), and the search,
    ``find(store, iso3, units) -> {unit: Answer}`` over the drawing dataset's frame, every unit answered."""

    name: str
    reads: frozenset[str]
    find: Callable


def _mutual(units, other, contained: bool = False) -> tuple[dict, dict]:
    """``({unit: (row, share of the unit, share of the row)}, {unit: why not})``: each unit of ``units`` joined to
    the row of ``other`` where each is the other's best match and both shares reach `MATCH_SHARE`; every other unit
    with the reason, naming the row it overlaps most. With ``contained`` the row's own share is not asked: the unit
    lying `MATCH_SHARE` in the row, each the other's best match, is enough (a county whose land runs into river
    channels and sea that the unit leaves out)."""
    shares = _shares(units, other)
    best_of_unit: dict = {}
    best_of_row: dict = {}
    for (i, j), (sa, sb) in shares.items():
        if sa > best_of_unit.get(i, (None, -1))[1]:
            best_of_unit[i] = (j, sa)
        if sb > best_of_row.get(j, (None, -1))[1]:
            best_of_row[j] = (i, sb)
    matched, unmatched = {}, {}
    for unit in units.index:
        j, sa = best_of_unit.get(unit, (None, 0.0))
        if j is None:
            unmatched[unit] = f"no mutual match of {MATCH_SHARE:.0%}: nothing overlaps the unit"
            continue
        sb = shares[(unit, j)][1]
        if best_of_row[j][0] != unit:
            unmatched[unit] = (f"no mutual match of {MATCH_SHARE:.0%}: the unit lies {sa:.1%} in {j}, whose own best "
                               f"match is {best_of_row[j][0]}")
        elif sa < MATCH_SHARE or (sb < MATCH_SHARE and not contained):
            unmatched[unit] = (f"no mutual match of {MATCH_SHARE:.0%}: the unit lies {sa:.1%} in {j}, and {j} "
                               f"{sb:.1%} in the unit")
        else:
            matched[unit] = (j, sa, sb)
    return matched, unmatched


# The datasets whose own columns a code may be read from (`column_route`), as a row's `#why` names them and as a route
# names what it reads.
COLUMN_DATASETS = {"gadm": "GADM", "cod": "COD-AB"}


def column_route(column: str, dataset: str = "gadm") -> Route:
    """The route through the drawing dataset's own code column: a cell is the code, or the part of it after the
    country's alpha-2 and the hyphen (GADM's `CC_2` holds `01` for `FR-01`; COD-AB's `adm2_name1` holds `DC21` for
    South Africa's `ZA-DC21`, the Municipal Demarcation Board's code). An empty cell, GADM's `NA` and a value that
    makes no code of a card code's shape give nothing; whether the register holds the code, or a person's row makes it
    provisional, is the measurement's question, asked of both routes. Raises ValueError for a dataset with no
    columns to read (`COLUMN_DATASETS`).

    **`COLUMN:3` reads a cell's first three characters and `COLUMN:-3` its last three**: a code that opens with the
    code of the unit above it (`CC_2` of a German `Kreis`, 09161, whose first three digits are its `Bezirk`'s), or ends
    in the unit's own number (COD-AB's `NP0101`). Such a part is a unit's code only where it is no other unit's: one
    that a unit of the dataset outside the card shares gives nothing, so a unit left out of a card drawn as several is
    told. **A card drawn as several units** (`joined`) takes the value all of them give, read unit by unit."""
    column, _, cut = column.partition(":")
    if cut and not re.match(r"^-?[1-9]\d*$", cut):
        raise ValueError(f"{column}:{cut} is not a column and a number of characters")
    part = int(cut or 0)
    if dataset not in COLUMN_DATASETS:
        raise ValueError(f"a code column is read from {', '.join(COLUMN_DATASETS)}'s own units, not {dataset}'s")
    label = COLUMN_DATASETS[dataset]

    def find(store, iso3: str, units) -> dict:
        from . import iso3166_2
        from .boundaries import _text

        if column not in units.columns:
            raise LookupError(f"{iso3}'s units have no column {column!r}; they have "
                              f"{', '.join(c for c in units.columns if c != 'geometry')}")
        alpha2 = store.alpha3_to_alpha2().get(iso3, "")
        if not alpha2:
            raise LookupError(f"no ISO 3166-1 alpha-2 code for {iso3}, which its ISO 3166-2 codes open with")
        def cut_of(cell) -> str:
            value = _text(cell).upper()
            return value if not part else value[:part] if part > 0 else value[part:]

        said = f"`{column}`" if not part else f"`{column}`'s {'first' if part > 0 else 'last'} {abs(part)} characters"
        several = [unit for unit in units.index if len(str(unit).split()) > 1]
        raw = dataset_frame(store, iso3, dataset, 2)[column] if several or part else units[column]
        sharing: dict[str, set] = {}
        if part:
            for unit, cell in zip(raw.index, raw):
                sharing.setdefault(cut_of(cell), set()).add(unit)
        out = {}
        for unit, cell in zip(units.index, units[column]):
            members = str(unit).split() if unit in several else [unit]
            values = sorted({cut_of(raw[member]) for member in members}) if unit in several else [cut_of(cell)]
            if len(values) > 1:
                out[unit] = Answer(None, f"its {len(members)} units' {said} hold {', '.join(values)}, no one code")
                continue
            (value,) = values
            if not value:
                out[unit] = Answer(None, f"its `{column}` is empty")
                continue
            others = sorted(sharing.get(value, set()) - set(members)) if part else []
            if others:
                out[unit] = Answer(None, f"its {said} hold {value}, as {len(others)} other unit(s) of the dataset do: "
                                         f"{', '.join(str(o) for o in others[:3])}{', ...' if len(others) > 3 else ''}")
                continue
            whole = value.startswith(f"{alpha2}-")
            read = value if whole else f"{alpha2}-{value}"
            code = iso3166_2.current(read)
            if not _CODE_RE.match(code):
                out[unit] = Answer(None, f"its `{column}` holds {value!r}, which makes no code of ISO 3166-2's shape")
                continue
            text = ((f"{label}'s own `{column}`, which holds {value}, " if not part and unit not in several else
                     f"{label}'s own {said}, which {'hold' if part else 'holds'} {value}"
                     + (f" on all {len(members)} of its units" if unit in several else "") + ", ")
                    + ("the code" if whole else f"the part of the code after `{alpha2}-`")
                    + ("" if code == read else f" ({read}, which the register has replaced by {code})"))
            out[unit] = Answer(code, text)
        return out

    return Route(f"{column}:{cut}" if cut else column, frozenset({label}), find)


def _county_items(store, iso3: str, units, contained: bool = False) -> tuple[dict, dict]:
    """``({unit: (item, clause saying how)}, {unit: why not})``: the Wikidata item of the Overture county each unit is.
    A tier Overture draws has its counties for units, each with its own item; any other unit is joined to its county on
    geometry (`_mutual`, ``contained`` passed on: a route that may take a unit lying in its county)."""
    from . import overture

    counties = store.admin2_ovt(iso3)
    own = units.index.equals(counties.index)
    matched, unmatched = (({unit: (unit, 1.0, 1.0) for unit in units.index}, {}) if own
                          else _mutual(units, counties, contained))
    found, missing = {}, dict(unmatched)
    for unit, (division, sa, sb) in matched.items():
        item = counties.loc[division, "wikidata"]
        county = f"Overture {overture.RELEASE}'s county {division}"
        if not item:
            missing[unit] = "its division names no Wikidata item" if own else \
                f"{county}, its match, names no Wikidata item"
        elif own:
            found[unit] = (item, f"its own division's Wikidata item {item}, which", "its own division")
        else:
            within = (f"the unit lying {sa:.1%} in the county, the county {sb:.1%} in the unit, each the other's best "
                      f"match" if sb < MATCH_SHARE else
                      f"{sa:.1%} of the unit, {sb:.1%} of the county, each the other's best match")
            found[unit] = (item, f"a join on geometry to {county} ({within}), whose Wikidata item {item}",
                           f"{county}, its match,")
    return found, missing


def _find_by_county_item(store, iso3: str, units) -> dict:
    """`COUNTY_ITEMS`' search: each unit's Overture county (`_county_items`), the county's Wikidata item looked up among
    the items Natural Earth's states and provinces name, and that row's code taken where one row names the item. Joined
    on the item's id, never on a name."""
    from .boundaries import _text

    coded = store.admin1_ne(iso3)
    codes_of: dict[str, list[str]] = {}
    if NE_ITEM_COLUMN in coded.columns:
        for code, cell in zip(coded.index, coded[NE_ITEM_COLUMN]):
            if _text(cell):
                codes_of.setdefault(_text(cell), []).append(str(code))
    found, missing = _county_items(store, iso3, units)
    out = {unit: Answer(None, why) for unit, why in missing.items()}
    for unit, (item, how, county) in found.items():
        codes = sorted(codes_of.get(item, []))
        if len(codes) != 1:
            out[unit] = Answer(None, f"{county} names {item}, to which Natural Earth gives "
                                     + (f"the codes {', '.join(codes)}" if codes else "no code"))
        else:
            out[unit] = Answer(codes[0], f"{how} is the item of {codes[0]} in {REFERENCES['ne']}")
    return out


def stored_item_codes(dest: Path | None = None) -> dict[str, tuple[tuple[str, ...], str]]:
    """``{item: (its ISO 3166-2 codes, the day Wikidata was asked)}`` from the stored answers of
    `python -m src.planned --pull-codes`, the newest answer that asked an item standing; an item asked and given no code
    has none, and one never asked is not listed."""
    import json

    from . import planned

    answers = []
    for path in sorted(Path(planned.PULLS if dest is None else dest).glob("codes-*.json")):
        answer = json.loads(path.read_text(encoding="utf-8"))
        answers.append((answer["asked"], path.name, answer))
    out: dict[str, tuple[tuple[str, ...], str]] = {}
    for asked, _name, answer in sorted(answers, key=lambda a: a[:2]):
        codes: dict[str, set[str]] = {item: set() for item in re.findall(r"\bwd:(Q\d+)\b", answer["query"])}
        for b in answer["bindings"]:
            codes.setdefault(b["item"]["value"].rsplit("/", 1)[-1], set()).add(b["code"]["value"].strip().upper())
        out.update({item: (tuple(sorted(given)), asked) for item, given in codes.items()})
    return out


def _find_by_county_item_code(store, iso3: str, units) -> dict:
    """`COUNTY_ITEM_CODES`' search: each unit's Overture county (`_county_items`) and the one ISO 3166-2 code its
    Wikidata item has in the stored answers."""
    from . import iso3166_2

    stored = stored_item_codes()
    found, missing = _county_items(store, iso3, units)
    out = {unit: Answer(None, why) for unit, why in missing.items()}
    for unit, (item, how, county) in found.items():
        if item not in stored:
            out[unit] = Answer(None, f"{county} names {item}, whose code no stored answer of Wikidata asked for")
            continue
        codes, asked = stored[item]
        if len(codes) != 1:
            out[unit] = Answer(None, f"{county} names {item}, which has {len(codes)} ISO 3166-2 codes (P300), read "
                                     f"{asked}")
            continue
        code = iso3166_2.current(codes[0])
        out[unit] = Answer(code, f"{how} has the ISO 3166-2 code {codes[0]} (P300), read {asked}"
                                 + ("" if code == codes[0] else f", which the register has replaced by {code}"))
    return out


@dataclass(frozen=True)
class Admin2Entry:
    """One admin-2 entry of GeoNames' dump: its code (`ES.51.AL`), its geonameid, its feature's point (lon, lat; None
    where the dump holds no feature of that id) and the feature's cite."""

    code: str
    geonameid: int
    point: tuple[float, float] | None
    cite: str


def geonames_admin2(alpha2: str, dest: Path | None = None, inbox: Path | None = None) -> list[Admin2Entry]:
    """A country's admin-2 entries in GeoNames' dump on disk (``dest``, `geonames.DEST`; ``inbox`` its downloads),
    sorted by code: `GEONAMES_ADMIN2_FILE` lists each code with its geonameid, `GEONAMES_FEATURE_FILE` holds that
    feature's point. **Read from the disk only** (GeoNames is never fetched): raises FileNotFoundError where either
    file is missing and LookupError where the dump lists no admin-2 code for the country, never an empty list."""
    from . import geonames

    dest = Path(geonames.DEST if dest is None else dest)
    inbox = Path(geonames.INBOX if inbox is None else inbox)
    listing, features = dest / GEONAMES_ADMIN2_FILE, dest / GEONAMES_FEATURE_FILE
    for path in (listing, features):
        if not path.exists():
            raise FileNotFoundError(f"{path}: GeoNames' dump is not on disk; it is downloaded by hand, never fetched")
    ids: dict[int, str] = {}
    with listing.open(encoding="utf-8", newline="") as handle:
        for line in handle:
            cells = line.rstrip("\r\n").split("\t")
            if len(cells) >= 4 and cells[0].startswith(f"{alpha2}.") and cells[0].count(".") == 2 \
                    and cells[3].isdigit():
                ids[int(cells[3])] = cells[0]
    if not ids:
        raise LookupError(f"GeoNames' {GEONAMES_ADMIN2_FILE} lists no admin-2 code for {alpha2}")
    rows = geonames.feature_rows([features], set(ids))
    date, sha = geonames.dump_date(dest, inbox), geonames.sha_of(GEONAMES_FEATURE_FILE, dest)
    return sorted((Admin2Entry(code, gid,
                               (rows[gid]["longitude"], rows[gid]["latitude"]) if gid in rows else None,
                               geonames.cite(gid, GEONAMES_FEATURE_FILE, date, sha))
                   for gid, code in ids.items()), key=lambda e: (e.code, e.geonameid))


def _find_by_admin2_point(store, iso3: str, units) -> dict:
    """`ADMIN2_POINTS`' search: each GeoNames admin-2 entry of the country joined to the unit that covers its
    feature's point, and the unit's code read from the entry's where one entry's point lies in it. Joined on the
    point and the geonameid, never on a name."""
    import shapely

    from . import iso3166_2

    alpha2 = store.alpha3_to_alpha2().get(iso3, "")
    if not alpha2:
        raise LookupError(f"no ISO 3166-1 alpha-2 code for {iso3}, which GeoNames' admin-2 codes open with")
    entries = geonames_admin2(alpha2)
    placed = [e for e in entries if e.point is not None]
    points = shapely.points([e.point for e in placed]) if placed else []
    out = {}
    for unit, geometry in zip(units.index, units.geometry):
        inside = [e for e, point in zip(placed, points) if geometry.covers(point)]
        if not inside:
            out[unit] = Answer(None, f"no GeoNames admin-2 entry of {alpha2} has its point in the unit "
                                     f"({len(entries)} entries, {len(placed)} with a point in the dump)")
            continue
        if len(inside) > 1:
            out[unit] = Answer(None, f"the points of {len(inside)} GeoNames admin-2 entries lie in the unit: "
                                     + ", ".join(e.code for e in inside))
            continue
        (entry,) = inside
        part = entry.code.split(".", 2)[2].upper()
        read = f"{alpha2}-{part}"
        code = iso3166_2.current(read)
        found = (f"GeoNames' admin-2 code {entry.code}, whose feature {entry.cite} has its point (longitude "
                 f"{entry.point[0]}, latitude {entry.point[1]}) inside the unit")
        if not _CODE_RE.match(code):
            out[unit] = Answer(None, f"{found}, makes no code of ISO 3166-2's shape")
            continue
        out[unit] = Answer(code, f"{found}: {part}, the part of the code after `{alpha2}-`"
                                 + ("" if code == read else f" ({read}, which the register has replaced by {code})"))
    return out


# Every item sharing a class (P31) with a unit already known, in one country, with the codes and the GeoNames ids it
# has. An item Wikidata gives an end (P576) is left out.
ITEMS_QUERY = """SELECT ?item ?label ?code ?geonames WHERE {
  wd:%(like)s wdt:P31 ?cls .
  ?item wdt:P31 ?cls ; wdt:P17 wd:%(country)s .
  FILTER NOT EXISTS { ?item wdt:P576 ?end }
  OPTIONAL { ?item rdfs:label ?label . FILTER(LANG(?label) = "en") }
  OPTIONAL { ?item wdt:P300 ?code }
  OPTIONAL { ?item wdt:P1566 ?geonames }
}"""


def pull_items(iso3: str, like: str, country_item: str, today: str, http=None, sparql=None,
               dest: Path | None = None) -> Path:
    """Asks Wikidata for the items sharing a class with the unit ``like`` in a country, with their ISO 3166-2 codes
    and GeoNames ids, and stores the answer with its query and date; `item_codes` reads the newest. Raises
    LookupError for an empty answer, which is never stored."""
    import json

    from . import wikipedia

    for item in (like, country_item):
        if not re.match(r"^Q\d+$", item):
            raise ValueError(f"{item!r} is not a Wikidata item")
    query = ITEMS_QUERY % {"like": like, "country": country_item}
    ask = sparql or wikipedia.sparql
    bindings = ask(http if http is not None or sparql is not None else wikipedia._session(), query)
    if not bindings:
        raise LookupError(f"Wikidata lists no item like {like} in {country_item}")
    path = Path(ITEM_PULLS if dest is None else dest) / f"{iso3}-{today}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"asked": today, "query": query, "bindings": bindings}, ensure_ascii=False, indent=1),
                    encoding="utf-8", newline="\n")
    return path


def item_codes(iso3: str, dest: Path | None = None) -> tuple[dict[str, set[str]], dict[str, set[str]], str]:
    """``({geonameid: items}, {item: codes}, the day Wikidata was asked)`` from a country's newest stored answer
    (`pull_items`). Raises FileNotFoundError where none is stored."""
    import json

    dest = Path(ITEM_PULLS if dest is None else dest)
    stored = sorted(dest.glob(f"{iso3}-????-??-??.json"))
    if not stored:
        raise FileNotFoundError(f"{dest}: no Wikidata answer stored for {iso3}; run --pull-items {iso3} first")
    answer = json.loads(stored[-1].read_text(encoding="utf-8"))
    items: dict[str, set[str]] = {}
    codes: dict[str, set[str]] = {}
    for b in answer["bindings"]:
        item = b["item"]["value"].rsplit("/", 1)[-1]
        if "geonames" in b:
            items.setdefault(b["geonames"]["value"].strip(), set()).add(item)
        if "code" in b:
            codes.setdefault(item, set()).add(b["code"]["value"].strip().upper())
    return items, codes, answer["asked"]


def _find_by_point_item(store, iso3: str, units) -> dict:
    """`POINT_ITEMS`' search: the one GeoNames admin-2 entry whose feature's point lies in the unit, the one Wikidata
    item naming its geonameid, and the item's one ISO 3166-2 code."""
    import shapely

    alpha2 = store.alpha3_to_alpha2().get(iso3, "")
    if not alpha2:
        raise LookupError(f"no ISO 3166-1 alpha-2 code for {iso3}, which GeoNames' admin-2 codes open with")
    items, codes, asked = item_codes(iso3)
    placed = [e for e in geonames_admin2(alpha2) if e.point is not None]
    points = shapely.points([e.point for e in placed]) if placed else []
    out = {}
    for unit, geometry in zip(units.index, units.geometry):
        inside = [e for e, point in zip(placed, points) if geometry.covers(point)]
        if len(inside) != 1:
            out[unit] = Answer(None, f"the points of {len(inside)} GeoNames admin-2 entries lie in the unit"
                                     + (": " + ", ".join(e.code for e in inside) if inside else ""))
            continue
        (entry,) = inside
        found = (f"GeoNames' admin-2 entry {entry.cite}, whose point (longitude {entry.point[0]}, latitude "
                 f"{entry.point[1]}) is inside the unit")
        named = sorted(items.get(str(entry.geonameid), ()))
        given = sorted(codes.get(named[0], ())) if len(named) == 1 else []
        if len(named) != 1:
            out[unit] = Answer(None, f"{found}, is named by {len(named)} Wikidata items (P1566) of the tier")
        elif len(given) != 1:
            out[unit] = Answer(None, f"{found}, is Wikidata's {named[0]}, which has {len(given)} ISO 3166-2 codes (P300)")
        else:
            out[unit] = Answer(given[0], f"{found}, and whose geonameid Wikidata's {named[0]} names (P1566), the item "
                                         f"with the ISO 3166-2 code {given[0]} (P300), read {asked}")
    return out


# The national division codes (`DIVISION_CODE_PROPERTY`) of the items listed, every statement with its rank and end
# time, so the reader can keep the current ones.
DIVISION_CODES_QUERY = """SELECT ?item ?code ?rank ?end WHERE {
  VALUES ?item { %s }
  ?item p:%s ?st . ?st ps:%s ?code ; wikibase:rank ?rank .
  OPTIONAL { ?st pq:P582 ?end }
}"""


def pull_division_codes(iso3: str, items: Sequence[str], today: str, http=None, sparql=None, dest: Path | None = None,
                        sleep=None) -> list[Path]:
    """Asks Wikidata for the national division codes (`DIVISION_CODE_PROPERTY`) of ``items`` - the items a country's
    Overture counties name - in batches of `planned.SPARQL_BATCH`, one request at a time, and stores each answer as
    received with its query and date under ``dest`` (`ITEM_PULLS`), named ``<ISO3>-p442-<day>-r<run>-<batch>``
    (`planned.run_stem`), never overwriting one. Raises ValueError for anything but an item, and LookupError where no
    item is given."""
    import time

    from . import planned

    items = sorted(set(items))
    if not items:
        raise LookupError(f"no item to ask Wikidata the division codes of for {iso3}")
    bad = [i for i in items if not re.match(r"^Q\d+$", i)]
    if bad:
        raise ValueError(f"{', '.join(bad)} is not a Wikidata item")
    dest = Path(ITEM_PULLS if dest is None else dest)
    run = planned.run_stem(dest, f"{iso3}-{DIVISION_CODE_PROPERTY.lower()}-{today}")
    paths = []
    for start in range(0, len(items), planned.SPARQL_BATCH):
        chunk = items[start:start + planned.SPARQL_BATCH]
        query = DIVISION_CODES_QUERY % (" ".join(f"wd:{i}" for i in chunk), DIVISION_CODE_PROPERTY,
                                        DIVISION_CODE_PROPERTY)
        bindings = planned._ask(query, http, sparql)
        name = f"{run}-{start // planned.SPARQL_BATCH + 1:03d}"
        planned._keep(dest, name, query, bindings, today)
        paths.append(dest / f"{name}.json")
        (sleep or time.sleep)(planned.PAUSE_SECONDS)
    return paths


def stored_division_codes(iso3: str, dest: Path | None = None) -> dict[str, tuple[tuple[str, ...], str]]:
    """``{item: (its current national division codes, the day Wikidata was asked)}`` from the country's stored answers
    (`pull_division_codes`), the newest answer that asked an item standing: a statement with an end time (P582) or the
    deprecated rank is not current. An item asked and given no current code has none; one never asked is not listed.
    Raises FileNotFoundError where no answer is stored."""
    import json

    dest = Path(ITEM_PULLS if dest is None else dest)
    stem = f"{iso3}-{DIVISION_CODE_PROPERTY.lower()}-"
    stored = sorted(dest.glob(f"{stem}*.json"))
    if not stored:
        raise FileNotFoundError(f"{dest}: no answer of Wikidata's {DIVISION_CODE_PROPERTY} stored for {iso3}; run "
                                f"--pull-division-codes {iso3} first")
    answers = []
    for path in stored:
        answer = json.loads(path.read_text(encoding="utf-8"))
        answers.append((answer["asked"], path.name, answer))
    out: dict[str, tuple[tuple[str, ...], str]] = {}
    for asked, _name, answer in sorted(answers, key=lambda a: a[:2]):
        codes: dict[str, set[str]] = {item: set() for item in re.findall(r"\bwd:(Q\d+)\b", answer["query"])}
        for b in answer["bindings"]:
            item = b["item"]["value"].rsplit("/", 1)[-1]
            if "end" in b or b.get("rank", {}).get("value", "").endswith("DeprecatedRank"):
                codes.setdefault(item, set())
                continue
            codes.setdefault(item, set()).add(b["code"]["value"].strip())
        out.update({item: (tuple(sorted(given)), asked) for item, given in codes.items()})
    return out


def division_code(alpha2: str, value: str) -> str | None:
    """The tier's code a national division code gives (`DIVISION_CODES`): ``alpha2``, a hyphen and its first
    `DIVISION_CODE_DIGITS` digits, where the value's digits (Wikidata writes them in pairs, `44 03` for Shenzhen) are
    four, six or twelve and every digit after those four is 0; None for any other value (a county's `44 03 05`)."""
    digits = re.sub(r"\s", "", value)
    if not re.match(r"^\d{4}(\d{2}|\d{8})?$", digits) or set(digits[DIVISION_CODE_DIGITS:]) - {"0"}:
        return None
    return f"{alpha2}-{digits[:DIVISION_CODE_DIGITS]}"


def _find_by_county_item_division_code(store, iso3: str, units) -> dict:
    """`DIVISION_CODES`' search: each unit's Overture county and its item (`_county_items`), and the one tier code
    its item's current national division codes give (`division_code`), from the stored answer."""
    alpha2 = store.alpha3_to_alpha2().get(iso3, "")
    if not alpha2:
        raise LookupError(f"no ISO 3166-1 alpha-2 code for {iso3}, which the tier's codes open with")
    stored = stored_division_codes(iso3)
    found, missing = _county_items(store, iso3, units)
    out = {unit: Answer(None, why) for unit, why in missing.items()}
    prop = DIVISION_CODE_PROPERTY
    for unit, (item, how, county) in found.items():
        if item not in stored:
            out[unit] = Answer(None, f"{county} names {item}, whose division code ({prop}) no stored answer asked for")
            continue
        values, asked = stored[item]
        codes = sorted({division_code(alpha2, v) for v in values} - {None})
        if not values:
            out[unit] = Answer(None, f"{county} names {item}, which has no current division code ({prop}), read {asked}")
        elif len(codes) != 1:
            out[unit] = Answer(None, f"{county} names {item}, whose current division codes ({prop}) "
                                     f"{', '.join(values)}, read {asked}, give "
                                     + (f"the codes {', '.join(codes)}" if codes else "no prefecture-level code"))
        else:
            out[unit] = Answer(codes[0], f"{how} has the division code {', '.join(values)} ({prop}, current), read "
                                         f"{asked}: {codes[0]}, its first {DIVISION_CODE_DIGITS} digits")
    return out


# A card whose Overture county names no Wikidata item finds its item by its national division code (ruled 2026-12-24 by
# Jens Nordmark (@nordmarj), by quiz, as recommended: "By its division code"): the item whose current
# `DIVISION_CODE_PROPERTY` statement gives the card's code (`division_code`). Wikidata is asked by value, every way it
# may write the code (`division_code_values`), for the cards of a country whose counties name none
# (`pull_division_code_items`), and the answer is stored under `ITEM_PULLS` as `<ISO3>-p442value-<day>-r<run>-<batch>`.
# `own_items` takes an item only where exactly one answers and no other card holds it; codes and items, never a name.
DIVISION_CODE_ITEMS_QUERY = """SELECT ?item ?code ?rank ?end WHERE {
  VALUES ?code { %s }
  ?st ps:%s ?code . ?item p:%s ?st . ?st wikibase:rank ?rank .
  OPTIONAL { ?st pq:P582 ?end }
}"""
DIVISION_CODE_ITEMS_STEM = f"{DIVISION_CODE_PROPERTY.lower()}value"


def division_code_values(code: str) -> list[str]:
    """Every way Wikidata may write the national division code a tier code stands for, each of which `division_code`
    reads back to it: its four, six or twelve digits, bare or in groups (`43 31`, `43 31 00`, `43 31 00 000 000`)."""
    digits = code.split("-", 1)[1]
    if not re.match(rf"^\d{{{DIVISION_CODE_DIGITS}}}$", digits):
        raise ValueError(f"{code} is not a tier code of {DIVISION_CODE_DIGITS} digits")
    groups = [[digits[:2], digits[2:]], [digits[:2], digits[2:], "00"], [digits[:2], digits[2:], "00", "000", "000"]]
    return sorted({form for g in groups for form in ("".join(g), " ".join(g))})


def pull_division_code_items(iso3: str, codes: Sequence[str], today: str, http=None, sparql=None,
                             dest: Path | None = None, sleep=None) -> list[Path]:
    """Asks Wikidata which items hold the national division codes (`DIVISION_CODE_PROPERTY`) of ``codes`` - cards whose
    Overture county names no item - in batches of `planned.SPARQL_BATCH` values, one request at a time, and stores
    each answer as received with its query and date under ``dest`` (`ITEM_PULLS`), named
    ``<ISO3>-p442value-<day>-r<run>-<batch>``, never overwriting one. Raises LookupError where no code is given."""
    import time

    from . import planned

    values = sorted({v for code in codes for v in division_code_values(code)})
    if not values:
        raise LookupError(f"no card of {iso3} to ask Wikidata the item of by its division code")
    dest = Path(ITEM_PULLS if dest is None else dest)
    run = planned.run_stem(dest, f"{iso3}-{DIVISION_CODE_ITEMS_STEM}-{today}")
    paths = []
    for start in range(0, len(values), planned.SPARQL_BATCH):
        chunk = values[start:start + planned.SPARQL_BATCH]
        query = DIVISION_CODE_ITEMS_QUERY % (" ".join(f'"{v}"' for v in chunk), DIVISION_CODE_PROPERTY,
                                             DIVISION_CODE_PROPERTY)
        bindings = planned._ask(query, http, sparql)
        name = f"{run}-{start // planned.SPARQL_BATCH + 1:03d}"
        planned._keep(dest, name, query, bindings, today)
        paths.append(dest / f"{name}.json")
        (sleep or time.sleep)(planned.PAUSE_SECONDS)
    return paths


def division_code_items(iso3: str, dest: Path | None = None) -> dict[str, tuple[str, ...]]:
    """``{card code: the items whose current national division code gives it}`` from the country's stored answers
    (`pull_division_code_items`), the newest answer that asked a value standing; a statement with an end time (P582)
    or the deprecated rank is not current. A code asked and held by no item maps to ``()``; one never asked is not
    listed, nor is anything where no answer is stored."""
    import json

    dest = Path(ITEM_PULLS if dest is None else dest)
    stored = sorted(dest.glob(f"{iso3}-{DIVISION_CODE_ITEMS_STEM}-*.json"))
    alpha2: str | None = None
    out: dict[str, tuple[str, ...]] = {}
    answers = sorted(((a["asked"], p.name, a) for p in stored
                      for a in [json.loads(p.read_text(encoding="utf-8"))]), key=lambda a: a[:2])
    for _asked, _name, answer in answers:
        asked = re.findall(r'"([\d ]+)"', answer["query"].split("}", 1)[0])
        found: dict[str, set[str]] = {}
        for b in answer["bindings"]:
            if "end" in b or b.get("rank", {}).get("value", "").endswith("DeprecatedRank"):
                continue
            found.setdefault(b["code"]["value"].strip(), set()).add(b["item"]["value"].rsplit("/", 1)[-1])
        codes: dict[str, set[str]] = {}
        for value in asked:
            alpha2 = alpha2 or next((u.code.split("-")[0] for u in of_country(iso3)), None)
            code = division_code(alpha2, value) if alpha2 else None
            if code:
                codes.setdefault(code, set()).update(found.get(value, set()))
        out.update({code: tuple(sorted(items)) for code, items in codes.items()})
    return out


def infobox_division_codes(wikitext: str) -> list[tuple[str, str, str, str]]:
    """``[(label's parameter, the label as read, value's parameter, the digits)]``: every national division code a
    page's lead infobox (`infobox.lead_infobox`) gives under a label naming it (`INFOBOX_LABEL_RE`,
    `DIVISION_CODE_LABEL_RE`), each run of six or twelve digits of the value (pairs separated by spaces allowed), its
    references and comments left out. A value under any other label (a postal code, a population) is never read,
    whatever its digits."""
    from .capitalpoints import plain, template_params
    from .infobox import lead_infobox

    box = lead_infobox(wikitext or "")
    if not box.startswith("{{"):
        return []
    params = template_params(box)
    out = []
    for key, label in params.items():
        m = INFOBOX_LABEL_RE.match(key)
        if not m or not DIVISION_CODE_LABEL_RE.search(label):
            continue
        head = m.group(1)
        value_key = (f"blank{m.group(2)}_info{m.group(3)}" if head.startswith("blank")
                     else f"{INFOBOX_LABEL_VALUE[head]}{m.group(3)}")
        value = re.sub(r"<ref[^>/]*/>|<ref[^>]*>.*?</ref>|<!--.*?-->", "", params.get(value_key, ""),
                       flags=re.DOTALL | re.IGNORECASE)
        for digits in re.findall(r"(?<!\d)(?<!\d )(\d{2}(?:\s?\d{2}){2}(?:\s?\d{2}){0,3})(?!\s?\d)", value):
            out.append((key, plain(label), value_key, re.sub(r"\s", "", digits)))
    return out


def table_division_codes(wikitext: str) -> list[str]:
    """Every national division code a page's division-code tables give, in the page's order: a wikitable is read from
    a header row whose **first** cell names the division code (`DIVISION_CODE_LABEL_RE`; China's prefecture pages head
    their table of districts and counties with a link to *Administrative division codes of the People's Republic of
    China*), and of every row after it **the first cell only**, where that cell is nothing but a run of six or twelve
    digits (pairs separated by spaces allowed). A table whose division codes stand in another column is not read, and
    no other column ever is: the same tables list postal codes, six digits ending in zeros (Guangzhou's 510000). A
    cell's attributes, references, comments, bold and line breaks are left out first."""
    out = []
    for table in re.findall(r"^\{\|.*?^\|\}", wikitext or "", flags=re.MULTILINE | re.DOTALL):
        table = re.sub(r"<ref[^>/]*/>|<ref[^>]*>.*?</ref>|<!--.*?-->", "", table, flags=re.DOTALL | re.IGNORECASE)
        reading = False
        for row in re.split(r"\n\|-[^\n]*", table):
            lines = [line for line in row.split("\n")
                     if line[:1] in ("|", "!") and not line.startswith(("{|", "|}", "|+"))]
            if not lines:
                continue
            first = _table_first_cell(lines[0])
            if lines[0].startswith("!") and DIVISION_CODE_LABEL_RE.search(first):
                reading = True
            elif reading and re.fullmatch(r"\d{2}(?:\s?\d{2}){2}(?:(?:\s?\d{2}){3})?", first):
                out.append(re.sub(r"\s", "", first))
    return out


def _table_first_cell(line: str) -> str:
    """The text of the first cell of a wikitable line (`! a !! b`, `| a || b`): its attributes (`scope="col" | a`),
    bold and tags left out, a line break read as a space."""
    cell = re.split(r"\|\||!!", line.lstrip("!|"), maxsplit=1)[0]
    attributes = re.match(r"^[^\[\]{}|]*=[^\[\]{}|]*\|(?!\|)", cell)
    cell = cell[attributes.end():] if attributes else cell
    cell = re.sub(r"<br\s*/?>", " ", re.sub(r"'{2,}", "", cell), flags=re.IGNORECASE)
    return re.sub(r"<[^>]*>", "", cell).strip()


def _find_by_infobox_division_code(store, iso3: str, units, dest: Path | None = None) -> dict:
    """`INFOBOX_DIVISION_CODES`' search: each unit's Overture county and its item (`_county_items`), the item's
    English article as the mirror stores it, and the one tier code its lead infobox (`infobox_division_codes`) and its
    division-code tables (`table_division_codes`, their prefecture-level codes only: a table's other rows are the
    unit's districts and counties) give together (`division_code`). An item the mirror's indexes hold no article of, a
    revision the store does not hold, a page giving no code, one whose infobox and tables give two codes between them,
    and one whose infobox gives a code that is no prefecture's (a county's article), give nothing."""
    from . import isolinks, wikipedia

    alpha2 = store.alpha3_to_alpha2().get(iso3, "")
    if not alpha2:
        raise LookupError(f"no ISO 3166-1 alpha-2 code for {iso3}, which the tier's codes open with")
    dest = Path(wikipedia.DEST if dest is None else dest)
    by_item, _by_title = isolinks.item_pages(dest)
    found, missing = _county_items(store, iso3, units)
    out = {unit: Answer(None, why) for unit, why in missing.items()}
    for unit, (item, how, county) in found.items():
        page = by_item.get(item)
        if page is None:
            out[unit] = Answer(None, f"{county} names {item}, for which the mirror's indexes hold no English article")
            continue
        record = wikipedia.stored_revision(dest, isolinks.WIKI, page.pageid, page.revid)
        article = f"`{page.title}` ({page.cite})"
        if record is None:
            out[unit] = Answer(None, f"{county} names {item}, whose English article {article} the store does not hold")
            continue
        text = record.get("wikitext", "")
        given = [(f"its infobox gives the division code {digits} (`{value}`, labelled `{label}`)", digits)
                 for _key, label, value, digits in infobox_division_codes(text)]
        given += [(f"its division-code table gives the division code {digits} in a row's first cell", digits)
                  for digits in dict.fromkeys(table_division_codes(text)) if division_code(alpha2, digits)]
        codes = sorted({division_code(alpha2, digits) for _, digits in given} - {None})
        lower = [digits for _, digits in given if division_code(alpha2, digits) is None]
        if not given:
            out[unit] = Answer(None, f"{county} names {item}, whose English article {article} gives no division code "
                                     f"in its infobox or a division-code table")
        elif len(codes) != 1 or lower:
            # Two codes, or an infobox naming a county's or a township's code: the page is no one prefecture's.
            gives = ([f"the code{'s' if len(codes) > 1 else ''} {', '.join(codes)}"] if codes else []) + (
                ["no prefecture-level code"] if lower else [])
            out[unit] = Answer(None, f"{county} names {item}, whose English article {article} gives the division "
                                     f"codes {', '.join(d for _, d in given)}, which give {' and '.join(gives)}")
        else:
            out[unit] = Answer(codes[0], f"{how} has the English article {article}: "
                                         f"{'; '.join(dict.fromkeys(where for where, _ in given))}: "
                                         f"{codes[0]}, its first {DIVISION_CODE_DIGITS} digits")
    return out


def _find_by_iso_article(store, iso3: str, units) -> dict:
    """`ISO_ARTICLE`'s search: each unit's Overture county and its item (`_county_items`), and the one code whose row
    of the stored ISO 3166-2 article links the item's article (`isoarticle.links`). A link no stored row resolves (a
    redirect the mirror has not recorded) reaches no item, and is named in the answer of every unit left without a
    code, so the page to store is listed."""
    from . import isoarticle, iso3166_2

    alpha2 = store.alpha3_to_alpha2().get(iso3, "")
    if not alpha2:
        raise LookupError(f"no ISO 3166-1 alpha-2 code for {iso3}, which its ISO 3166-2 article lists codes under")
    linked, refused, cite = isoarticle.links(iso3, alpha2)
    by_item: dict[str, list] = {}
    for link in linked:
        if link.item:
            by_item.setdefault(link.item, []).append(link)
    unresolved = [f"{link.code} `{link.title}`" for link in linked if link.pageid is None]
    article = f"English Wikipedia's ISO 3166-2:{alpha2} article ({cite})"
    lost = "; ".join(x for x in (
        f"links no stored page resolves: {', '.join(unresolved)}" if unresolved else "",
        f"codes refused: {'; '.join(refused)}" if refused else "") if x)
    found, missing = _county_items(store, iso3, units, contained=True)
    out = {unit: Answer(None, why) for unit, why in missing.items()}
    for unit, (item, how, county) in found.items():
        given = by_item.get(item, [])
        if len(given) != 1:
            out[unit] = Answer(None, f"{county} names {item}, whose article {len(given)} rows of {article} link"
                                     + (f" ({lost})" if lost and not given else ""))
            continue
        (link,) = given
        code = iso3166_2.current(link.code)
        page = link.page
        if link.redirect:
            source = (f"as the action API answered on {link.answered}" if link.answered
                      else "as the mirror records")
            text = (f"{how} has the article {page}, which {article} links from the code {link.code} through the "
                    f"redirect `{link.title}` ({source})")
        else:
            text = f"{how} has the article `{link.title}` ({page}), which {article} links from the code {link.code}"
        out[unit] = Answer(code, text + ("" if code == link.code else f", which the register has replaced by {code}"))
    return out


def _find_by_codab_pcode(level: int) -> Callable:
    """`CODAB_TIER`'s search over COD-AB's units of one layer: each unit joined to COD-AB's unit on geometry
    (`_mutual`), and the code `CODAB_TIER_CODES` gives that unit's P-code. A P-code with no row gives nothing; so does
    a row naming a P-code the edition does not hold, which is refused: the table no longer matches COD-AB."""

    def find(store, iso3: str, units) -> dict:
        from . import codab

        table = CODAB_TIER_CODES.get(iso3, {})
        if not table:
            raise LookupError(f"{iso3} has no rows `cod tier-code` in dataset_codes.tsv, so COD-AB's P-codes give "
                              f"no code")
        frame = codab.read_level(iso3, level)
        stale = sorted(set(table) - set(frame.index))
        if stale:
            raise LookupError(f"dataset_codes.tsv's rows `cod tier-code` name P-codes COD-AB {codab.EDITION}'s "
                              f"admin{level} of {iso3} does not hold: {', '.join(stale)}")
        matched, unmatched = _mutual(units, frame)
        out = {unit: Answer(None, f"COD-AB's admin{level}: {why}") for unit, why in unmatched.items()}
        for unit, (pcode, sa, sb) in matched.items():
            edition = (f"COD-AB edition {codab.EDITION}'s admin{level} unit {pcode} (version "
                       f"{frame.loc[pcode, 'version']}, valid {frame.loc[pcode, 'valid_on']})")
            code = table.get(pcode)
            if code is None:
                out[unit] = Answer(None, f"a join on geometry to {edition}, whose P-code no row `cod tier-code` of "
                                         f"dataset_codes.tsv gives a code")
                continue
            out[unit] = Answer(code, f"a join on geometry to {edition} ({sa:.1%} of the unit, {sb:.1%} of {pcode}, "
                                     f"each the other's best match), whose P-code dataset_codes.tsv gives the code "
                                     f"{code}")
        return out

    return find


def _find_ruled(dataset: str) -> Callable:
    """`RULED_UNITS`' search over a dataset's units: the code whose row in `code_keys.tsv` names the unit, a provisional
    one or one of the register's a person ruled is the unit's. A row naming a unit the dataset does not have is refused:
    the table no longer matches it."""

    def find(store, iso3: str, units) -> dict:
        from . import judgements

        answers = {unit: Answer(code, f"{said} `code_keys.tsv` gives the unit, {code}")
                   for said, named in (("the provisional code", judgements.provisional_units()),
                                       ("the register's code that a person's row of", judgements.ruled_units()))
                   for (country, drawn_by, unit), code in named.items() if (country, drawn_by) == (iso3, dataset)}
        # A card drawn as several units is one whatever order its row lists them in.
        drawn = {frozenset(str(unit).split()): unit for unit in units.index}
        answers = {drawn.get(frozenset(unit.split()), unit): answer for unit, answer in answers.items()}
        lost = sorted(set(answers) - set(units.index))
        if lost:
            raise LookupError(f"code_keys.tsv names units of {iso3} the dataset does not have: {', '.join(lost)}")
        ruled = {unit for country, drawn_by, unit in judgements.ruled_units() if (country, drawn_by) == (iso3, dataset)}
        kinds = "provisional or ruled" if ruled else "provisional"
        return {unit: answers.get(unit, Answer(None, f"no {kinds} code of `code_keys.tsv` names the unit"))
                for unit in units.index}

    return find


def reference_route(reference: str, dataset: str = "gadm") -> Route:
    """The route through another dataset's units, joined on geometry (`_mutual`): an ISO 3166-2-keyed dataset
    (`REFERENCES`), whose row's code the unit takes, or Overture's counties and their items (`COUNTY_ITEMS`, the code
    Natural Earth's; `COUNTY_ITEM_CODES`, the item's own); or through GeoNames' admin-2 codes, each joined by its point
    lying inside the unit (`ADMIN2_POINTS`), or through the Wikidata item of such an entry (`POINT_ITEMS`); or the units
    of ``dataset``, the one drawing the tier, that a person's codes name (`RULED_UNITS`); or through the link of the
    country's ISO 3166-2 article that reaches the item's English article (`ARTICLE_LINKS`); or through the item's
    national division code, in Wikidata (`DIVISION_CODES`) or in the infobox of its English article
    (`INFOBOX_DIVISION_CODES`); or by a point inside the unit, its article's or Natural Earth's (`UNIT_POINTS`). Raises ValueError for any other name."""
    if reference == COUNTY_ITEMS:
        return Route(reference, frozenset({"Overture", "Natural Earth"}), _find_by_county_item)
    if reference == COUNTY_ITEM_CODES:
        return Route(reference, frozenset({"Overture", "Wikidata"}), _find_by_county_item_code)
    if reference == ADMIN2_POINTS:
        return Route(reference, frozenset({"GeoNames"}), _find_by_admin2_point)
    if reference == POINT_ITEMS:
        return Route(reference, frozenset({"GeoNames", "Wikidata"}), _find_by_point_item)
    if reference == RULED_UNITS:
        return Route(reference, frozenset({"code_keys.tsv"}), _find_ruled(dataset))
    if reference == ISO_ARTICLE:
        return Route(reference, frozenset({"Wikipedia", "Overture"}), _find_by_iso_article)
    if reference == DIVISION_CODES:
        return Route(reference, frozenset({"Overture", "Wikidata"}), _find_by_county_item_division_code)
    if reference == INFOBOX_DIVISION_CODES:
        return Route(reference, frozenset({"Wikipedia"} | ({"Overture"} if dataset != "ovt" else set())),
                     lambda store, iso3, units: _find_by_infobox_division_code(store, iso3, units))
    if reference in CODAB_TIER:
        return Route(reference, frozenset({"COD-AB"}), _find_by_codab_pcode(CODAB_TIER[reference]))
    if reference == ARTICLE_LINKS:
        from . import isolinks

        return isolinks.route(dataset)
    if reference in UNIT_POINTS:
        from . import pointroutes

        return pointroutes.route(reference)
    if reference not in REFERENCES:
        raise ValueError(f"{reference!r} is no reference: one of "
                         f"{', '.join([*REFERENCES, *OTHER_REFERENCES])}")

    def find(store, iso3: str, units) -> dict:
        matched, unmatched = _mutual(units, store._iso_readers()[reference](iso3))
        out = {unit: Answer(None, why) for unit, why in unmatched.items()}
        for unit, (code, sa, sb) in matched.items():
            out[unit] = Answer(str(code), f"a join on geometry to {code} of {REFERENCES[reference]} ({sa:.1%} of the "
                                          f"unit, {sb:.1%} of {code}, each the other's best match)")
        return out

    return Route(reference, frozenset({REFERENCE_READS[reference]}), find)


def shared_pair(routes: Sequence[Route], iso3: str | None) -> str | None:
    """Why a person accepted these two routes for a country though they share a dataset (`SHARED_PAIRS`), or None."""
    if iso3 is None or len(routes) != 2:
        return None
    return SHARED_PAIRS.get((iso3, frozenset(route.name for route in routes)))


def check_routes(routes: Sequence[Route], iso3: str | None = None) -> None:
    """Raises ValueError unless ``routes`` are two that read their codes from different datasets, or two a person
    accepted for the country ``iso3`` though they share one (`SHARED_PAIRS`)."""
    if len(routes) != 2:
        raise ValueError(f"a measurement takes two routes to the codes, not {len(routes)}: --column and --reference, "
                         f"or --reference twice")
    shared = routes[0].reads & routes[1].reads
    if shared and shared_pair(routes, iso3) is None:
        raise ValueError(f"{routes[0].name} and {routes[1].name} both read their codes from "
                         f"{' and '.join(sorted(shared))}: the two routes must be independent")


def _unit_text(dataset: str, level: int, unit: str, row=None) -> str:
    """How a row's `#why` names the dataset's unit; a COD-AB unit with its version and the date it is valid from, read
    from its ``row`` of the tier's frame where given. A card drawn as several is said to be the units its `unit` cell
    lists, by their number."""
    several = len(str(unit).split())
    if several > 1:
        from . import codab, overture

        of = {"ovt": f"counties of Overture release {overture.RELEASE}",
              "cod": f"admin{level} units of COD-AB edition {codab.EDITION}"}.get(
            dataset, f"level {level} units of GADM 4.1")
        return f"The {several} {of} that the row lists, taken as one"
    if dataset == "ovt":
        from . import overture

        return f"Overture county {unit} (release {overture.RELEASE})"
    if dataset == "cod":
        from . import codab

        dated = "" if row is None else f" ({row['version']}, valid {row['valid_on']})"
        return f"COD-AB edition {codab.EDITION}'s admin{level} unit {unit}{dated}"
    return f"GADM 4.1 level {level} unit {unit}"


def _pairs(routes: Sequence, iso3: str | None = None) -> list[Sequence[Route]]:
    """``routes`` as pairs: two routes are one pair, anything else the pairs it lists, each checked (`check_routes`)."""
    pairs = [routes] if not routes or isinstance(routes[0], Route) else list(routes)
    for pair in pairs:
        check_routes(pair, iso3)
    return pairs


def _agreeing_pair(pairs: Sequence[Sequence[Route]], answers: dict[str, dict], unit) -> Sequence[Route] | None:
    """The first pair whose two routes give the unit one code, as `_agreed` takes it; None where none does."""
    for pair in pairs:
        one, two = (answers[route.name][unit] for route in pair)
        if one.code is not None and one.code == two.code:
            return pair
    return None


def _agreed(pairs: Sequence[Sequence[Route]], answers: dict[str, dict], unit) -> tuple[Answer, Answer, str]:
    """``(one answer, the other, what every route said)`` for a unit: the answers of the first pair that agrees on a
    code. Where none does - or two pairs agree on different codes, or a person's row (`RULED_UNITS`) names another than
    the pairs agree on - the first pair's answers, its codes struck out where they agree."""
    said = ", ".join(f"{name} gives {found[unit].code}" if found[unit].code
                     else f"{name} gives nothing ({found[unit].text})" for name, found in answers.items())
    given = [tuple(answers[route.name][unit] for route in pair) for pair in pairs]
    agreeing = [(one, two) for one, two in given if one.code is not None and one.code == two.code]
    codes = {one.code for one, _two in agreeing}
    if agreeing and RULED_UNITS in answers and answers[RULED_UNITS][unit].code:
        codes.add(answers[RULED_UNITS][unit].code)
    if len(codes) == 1:
        return (*agreeing[0], said)
    one, two = given[0]
    return (Answer(None, one.text), Answer(None, two.text), said) if agreeing else (one, two, said)


def tier_level(iso3: str, dataset: str) -> int:
    """The level of a dataset a country's second level is measured on: 2, or GADM's first level where the country's
    first-level cards are unions of its units (`boundaries.GADM_JOINED`)."""
    from .boundaries import GADM_JOINED

    return 1 if dataset == "gadm" and any(entry[0] == iso3 for entry in GADM_JOINED.values()) else 2


def measure(store, iso3: str, category: str, routes: Sequence, dataset: str = "gadm") -> tuple[list[dict], list[str]]:
    """The rows a country's second level would take, and what the measurement left out (`measure_tier`, less its
    gaps)."""
    rows, _gaps, left_out = measure_tier(store, iso3, category, routes, dataset=dataset)
    return rows, left_out


def measure_tier(store, iso3: str, category: str, routes: Sequence, listed: dict[str, Gap] | None = None,
                 dataset: str = "gadm", categories: dict[str, str] | None = None, register_categories: bool = False
                 ) -> tuple[list[dict], list[dict], list[str]]:
    """The rows a country's second level would take, the rows of its gaps that are first-level cards, and what the
    measurement left out: each of the ``dataset``'s units of the tier's level (`tier_level`) coded where the two
    ``routes``, or one of several pairs of them (`_agreed`), give it one code and the register holds it (the module's
    docstring), and joined to the first-level card holding `PARENT_SHARE` of it. ``category`` is the tier's term, and
    ``categories`` (``code -> term``) names the units of another kind. With ``register_categories`` a unit's category
    is the ISO 3166-2 register's for its code (`iso3166_2.category`: a tier of prefectures and provinces in one run),
    ``categories`` still winning; a unit whose code the register gives no category is left out.

    **A unit that is a first-level card is no unit of the tier.** It is one by its code, where the two routes give it
    a first-level card's (Brussels, `BE-BRU`); or by its ground under another code, where it lies `PARENT_SHARE` in a
    first-level card, holds `MATCH_SHARE` of it and is the only unit of the dataset lying `PARENT_SHARE` in it
    (GADM's Madrid, the province `ES-M`, is the community's card `ES-MD`) - whatever the routes say of its own code,
    and never a unit the units' table already holds as a unit of the tier. Either is a gap row (`GAPS_TABLE`) where
    the unit lies `PARENT_SHARE` in that card, holds `MATCH_SHARE` of it, and no unit of the tier lies in the card -
    its point the centre of the largest circle inside the unit, so the gap as drawn at any scale holds it.

    **``listed`` is the record**: the gaps' table as it stands (``card -> Gap``). A unit it lists is that card and no
    unit of the tier, whether or not this measurement would give the row: where it would not (a row a person wrote),
    the unit is left out on the table's word, with what was measured. Geometry, codes and ids only."""
    from collections import Counter

    import shapely
    from shapely.geometry import Point

    from . import iso3166_2

    pairs = _pairs(routes, iso3)
    level = tier_level(iso3, dataset)
    categories = dict(categories or {})
    # The units a row of the units' table or of `code_keys.tsv` lists as one card are measured as one.
    frame = joined(dataset_frame(store, iso3, dataset, level), joined_cells(iso3, dataset))
    answers: dict[str, dict] = {}        # route -> unit -> its answer, each route asked once
    for route in (route for pair in pairs for route in pair):
        if route.name not in answers:
            answers[route.name] = route.find(store, iso3, frame)
    # The store lists a country's second-level cards after its first level's: a tier already in the table is no
    # first-level card of its own.
    first = {c.value for c in store.adm1_codes(iso3, store.subdivision_source(iso3))} - set(units())
    parents_frame = store.subdivision_frame(iso3)
    parent_shares = _shares(frame, parents_frame)
    # The records: the units the units' table holds as units of the tier, and the units the gaps' table lists.
    in_tier = {u.unit for u in units().values() if u.country == iso3}
    listed_as = {unit: g.card for g in (listed or {}).values() for unit in g.units
                 if g.is_card and (g.country, g.dataset, g.level) == (iso3, dataset, level)}
    # The units that are a first-level card by their ground: `unit -> (card, share of the unit, share of the card)`.
    lying: dict[str, list] = {}
    for (g, p), s in parent_shares.items():
        if s[0] >= PARENT_SHARE:
            lying.setdefault(str(p), []).append(g)
    whole = {g: (str(p), *s) for (g, p), s in parent_shares.items()
             if s[0] >= PARENT_SHARE and s[1] >= MATCH_SHARE and lying[str(p)] == [g]
             and str(p) in first and g not in in_tier}
    rows, left_out = [], []
    # The units that are first-level cards: (unit, card, whether by its code, its own code where the routes agree).
    cards: list[tuple] = []
    said: dict = {}                 # unit -> what each route said of it
    for gid in frame.index:
        one, two, _ = said[gid] = _agreed(pairs, answers, gid)
        code = one.code if one.code is not None and one.code == two.code else None
        by_code = code is not None and code in first
        measured = code if by_code else whole.get(gid, (None,))[0]
        if gid in listed_as and listed_as[gid] != measured:
            card = listed_as[gid]
            share = next((s for (g, p), s in parent_shares.items() if g == gid and str(p) == card), None)
            left_out.append(
                f"{gid}: the first-level card {card} by its row in {GAPS_TABLE}, no unit of the tier; this "
                f"measurement does not give the row ("
                + ("the unit does not overlap the card" if share is None else
                   f"the unit lies {share[0]:.1%} in the card and holds {share[1]:.1%} of it")
                + f"; {said[gid][2]})")
            continue
        if by_code:
            cards.append((gid, code, True, code))
            left_out.append(f"{gid}: {code}, a first-level card, no unit of the tier")
            continue
        if measured is not None:
            _card, share_in, share_of = whole[gid]
            cards.append((gid, measured, False, code))
            left_out.append(
                f"{gid}: the first-level card {measured} under another code, no unit of the tier: the unit lies "
                f"{share_in:.1%} in the card and holds {share_of:.1%} of it, the only unit lying in it; "
                + (f"{code} by both routes" if code is not None else said[gid][2]))
            continue
        if code is None:
            left_out.append(f"{gid}: {said[gid][2]}")
            continue
        if code in iso3166_2.PROVISIONAL:
            register = (f"{code} is a provisional code for the unit: the ISO 3166-2 register holds it for another "
                        f"(`code_keys.tsv`)." if iso3166_2.holds(code) else
                        f"{code} is a provisional code, which the ISO 3166-2 register does not hold.")
        elif iso3166_2.holds(code):
            register = f"The ISO 3166-2 register holds {code}."
        else:
            left_out.append(f"{gid}: {code} by both routes, a code the ISO 3166-2 register does not hold")
            continue
        held = sorted(((s[0], p) for (g, p), s in parent_shares.items() if g == gid), reverse=True)
        cut = held and held[0][0] < PARENT_SHARE and code in (getattr(store, "subdivision_water", None) or {})
        if cut:
            # A unit whose water its dataset draws as land (`subdivision_water.tsv`) is measured as its card draws it: a
            # sea lough no first-level card holds is no ground of the unit's.
            whole_unit = shapely.make_valid(frame.loc[gid].geometry)
            water = store.subdivision_water_pieces(code, whole_unit)
            drawn = frame.loc[[gid]].copy()
            drawn.geometry = [whole_unit if water is None else whole_unit.difference(water)]
            held = sorted(((s[0], p) for (_, p), s in _shares(drawn, parents_frame).items()), reverse=True)
        less = ", less the water its card leaves out (subdivision_water.tsv)," if cut else ""
        if not held or held[0][0] < PARENT_SHARE:
            row = next((u for u in units().values() if (u.country, u.dataset, u.unit) == (iso3, dataset, str(gid))),
                       None)
            shares = ", ".join(f"{share:.2%} in {p}" for share, p in held)
            left_out.append(f"{gid} ({code}): no first-level card holds {PARENT_SHARE:.0%} of it ({shares})"
                            + ("" if row is None else
                               f"; its row in {TABLE}, a person's, stands: {row.code} under {row.parent}"))
            continue
        geometry = frame.loc[gid].geometry
        point = geometry.representative_point()
        for digits in (4, 5, 6):
            lon, lat = round(point.x, digits), round(point.y, digits)
            if geometry.covers(Point(lon, lat)):
                break
        parent = str(held[0][1])
        term = categories.get(code, category)
        kind = (f"{term}, the tier's term" if code not in categories else
                f"{term}, the term of the unit's own kind, not the tier's {category}")
        if register_categories and code not in categories:
            term = iso3166_2.category(code, iso3)
            if not term:
                left_out.append(f"{gid} ({code}): the ISO 3166-2 register gives {code} no category")
                continue
            kind = f"{term}, the ISO 3166-2 register's category of {code}"
        pair = _agreeing_pair(pairs, answers, gid)
        accepted = shared_pair(pair, iso3) if pair is not None and pair[0].reads & pair[1].reads else None
        shares_note = ("" if accepted is None else
                       f" The two routes share {' and '.join(sorted(pair[0].reads & pair[1].reads))}, a pair a "
                       f"person accepted for {iso3} (`code_keys.tsv`, `shared-pair`): {accepted}")
        rows.append({"code": code, "country": iso3, "dataset": dataset, "level": str(level), "unit": str(gid),
                     "parent": parent, "category": term, "lon": f"{lon}", "lat": f"{lat}",
                     "#why": (f"{_unit_text(dataset, level, gid, frame.loc[gid])}, coded {code} by two routes that agree: {one.text}; "
                              f"and {two.text}.{shares_note} {register} The unit{less} lies {held[0][0]:.1%} in the "
                              f"first-level card "
                              f"{parent}; the point is inside the unit and guards the join. Its category is "
                              f"{kind}. Second-level subdivisions get cards where the tier is "
                              f"region-like (ruled 2026-12-08 by Jens Nordmark (@nordmarj))."),
                     })
    # A code two units take keys neither.
    taken = Counter(r["code"] for r in rows)
    for r in rows:
        if taken[r["code"]] > 1:
            others = ", ".join(o["unit"] for o in rows if o["code"] == r["code"] and o is not r)
            left_out.append(f"{r['unit']}: {r['code']} by both routes, as {others}: a code two units take keys neither")
    rows = [r for r in rows if taken[r["code"]] == 1]
    left_out += [f"{code}: a category of its own, and no unit of this measurement has the code"
                 for code in sorted(set(categories) - {r["code"] for r in rows})]
    # The gaps that are first-level cards: a card the dataset holds as a unit of its own, holding no unit of the tier.
    held_cards = {r["parent"] for r in rows} | {u.parent for u in units().values() if u.country == iso3}
    twice = Counter(card for _gid, card, *_ in cards)
    gap_rows = []
    for gid, code, by_code, own in cards:
        one, two, routes_said = said[gid]
        share = next((s for (g, p), s in parent_shares.items() if g == gid and str(p) == code), None)
        if code in held_cards:
            why_not = "units of the tier lie in the card"
        elif twice[code] > 1:
            why_not = "the dataset holds the card as more than one unit"
        elif share is None or share[0] < PARENT_SHARE or share[1] < MATCH_SHARE:
            why_not = ("the unit does not overlap the card" if share is None else
                       f"the unit lies {share[0]:.1%} in the card and holds {share[1]:.1%} of it")
        else:
            why_not = None
        if why_not is not None:
            left_out.append(f"{gid} ({code}): no gap row: {why_not}")
            continue
        geometry = frame.loc[gid].geometry
        centre = shapely.get_point(shapely.maximum_inscribed_circle(geometry), 0)
        for digits in (4, 5, 6):
            lon, lat = round(centre.x, digits), round(centre.y, digits)
            if geometry.covers(Point(lon, lat)):
                break
        point = ("The point is the centre of the largest circle inside the unit: the part of the gap that holds it "
                 "is the card's ground, and its edge is drawn as a first-level border; a seam sliver between two "
                 "datasets' outlines holds no point and gets no line (ruled 2026-12-09 by Jens Nordmark (@nordmarj)).")
        if by_code:
            why = (f"{_unit_text(dataset, level, gid, frame.loc[gid])} is the first-level card {code}, by two routes "
                   f"that agree: {one.text}; and {two.text}. The unit lies {share[0]:.1%} in the card "
                   f"and holds {share[1]:.1%} of it, and no unit of {iso3}'s second level lies in the "
                   f"card, so its ground is a gap on the second level's maps. {point}")
        else:
            if not parents_frame.loc[code].geometry.covers(Point(lon, lat)):
                left_out.append(f"{gid} ({code}): no gap row: the card does not cover the unit's point {lon} {lat}")
                continue
            coded = (f"The two routes that agree give the unit the code {own}, not the card's: {one.text}; and "
                     f"{two.text}." if own is not None else
                     f"The two routes give the unit no one code: {routes_said}.")
            why = (f"{_unit_text(dataset, level, gid, frame.loc[gid])} is the first-level card {code} under another code, by its "
                   f"ground: the unit lies {share[0]:.1%} in the card and holds {share[1]:.1%} of it, and no other "
                   f"unit of the dataset lies {PARENT_SHARE:.0%} in the card. {coded} A unit that is a first-level "
                   f"card is no unit of the second level, and no unit of {iso3}'s second level lies in the card, so "
                   f"its ground is a gap on the second level's maps (ruled 2026-12-08 by Jens Nordmark (@nordmarj): "
                   f"ground no second-level unit holds is a grey gap). {point}")
        gap_rows.append({"country": iso3, "card": code, "dataset": dataset, "level": str(level), "unit": str(gid),
                         "lon": f"{lon}", "lat": f"{lat}", "#why": why})
    # The listed ground that is no card: its point must lie in no unit of the tier, or the unit still holds it. A unit
    # of the tier's own dataset and level listed as no card (a county that is no unit of the register) holds its own.
    # Nor outside the country's outline, which the tier's gap is cut from (`BoundaryStore.subdivision_gap`): a unit
    # drawn by another dataset than the outline may reach past it, and the map then finds no part holding the point.
    no_card = sorted((g for g in (listed or {}).values() if g.country == iso3 and not g.is_card), key=lambda g: g.key)
    outline = store.country_geometry(iso3) if no_card else None
    for g in no_card:
        own = set(g.units) if (g.dataset, g.level) == (dataset, 2) else set()
        holding = [str(u) for u, geometry in zip(frame.index, frame.geometry)
                   if str(u) not in own and geometry.covers(Point(*g.point))]
        if holding:
            left_out.append(f"gap {g.key}: ground that is no card by its row in {GAPS_TABLE}, but its point "
                            f"{g.point[0]} {g.point[1]} lies in {', '.join(holding)}: cut it out of the unit "
                            f"(`geometry_repairs.tsv`, `ovt county-cut`) or mend the row")
        elif outline is not None and not outline.covers(Point(*g.point)):
            left_out.append(f"gap {g.key}: ground that is no card by its row in {GAPS_TABLE}, but its point "
                            f"{g.point[0]} {g.point[1]} lies outside {iso3}'s outline, which the tier's gap is cut "
                            f"from: move the point to the centre of the largest circle inside its ground in the gap")
    return sorted(rows, key=lambda r: r["code"]), sorted(gap_rows, key=lambda r: r["card"]), left_out


def held_back(rows: list[dict], left_out: list[str], held: set[str]) -> tuple[list[dict], list[str]]:
    """``(rows, left out)`` less the rows whose code waits for a person's ruling (`--hold`): each such unit is left out
    and listed with the routes' answers as its row would have said them, and a held code no row has is listed too."""
    kept = [r for r in rows if r["code"] not in held]
    out = list(left_out)
    for r in rows:
        if r["code"] in held:
            said = r["#why"].split(" by two routes that agree: ", 1)[-1].split(". The ISO 3166-2 register", 1)[0]
            out.append(f"{r['unit']}: {r['code']} is held for a person's ruling (--hold); the two routes agree: {said}")
    out += [f"{code}: held for a person's ruling (--hold), and no unit of this measurement has the code"
            for code in sorted(held - {r["code"] for r in rows})]
    return kept, out


def _render(columns: Sequence[str], rows: list[dict]) -> str:
    names = [*columns, "#why"]
    return "\n".join(["\t".join(names), *("\t".join(r[c] for c in names) for r in rows)]) + "\n"


def render_rows(rows: list[dict]) -> str:
    return _render(COLUMNS, rows)


def render_gap_rows(rows: list[dict]) -> str:
    return _render(GAP_COLUMNS, rows)


def _added(path: Path, new: list[dict], render: Callable[[list[dict]], str]) -> str:
    """A table's text with ``new`` rows added below the rows it has, none of which is touched; a table not there yet
    starts with its header."""
    old = path.read_text(encoding="utf-8-sig") if path.exists() else render([])
    return old.rstrip("\n") + "\n" + render(new).split("\n", 1)[1]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.secondlevel", description=__doc__.split("\n\n")[0])
    ap.add_argument("--status", action="store_true", help="the table, per country")
    ap.add_argument("--measure", metavar="ISO3", help="a country's rows: each unit coded by two routes that agree, "
                                                      "and joined to its first-level card on geometry")
    ap.add_argument("--dataset", choices=sorted(DATASETS), help="with --measure: the dataset that draws the tier "
                                                                "(default: the one its rows name, else gadm)")
    ap.add_argument("--category", help="with --measure: the tier's category, the term its law gives the units")
    ap.add_argument("--register-category", action="store_true",
                    help="with --measure: each unit's category is the ISO 3166-2 register's for its code (a tier of "
                         "several kinds in one run); --category-for still wins")
    ap.add_argument("--hold", action="append", default=[], metavar="CODE[,CODE...]",
                    help="with --measure: codes that wait for a person's ruling: their units are left out and listed, "
                         "whatever the routes say; repeated")
    ap.add_argument("--category-for", action="append", default=[], metavar="CODE[,CODE...]=TERM",
                    help="with --measure: the units of another kind than the tier's, and its term; repeated")
    ap.add_argument("--column", help="with --measure, a route to the codes: the drawing dataset's own code column "
                                     "(GADM's CC_2, COD-AB's adm2_name1), or part of it: CC_2:3 the first three "
                                     "characters, pcode:-3 the last three")
    ap.add_argument("--reference", action="append", default=[], metavar="NAME",
                    help=f"with --measure, a route to the codes: a dataset joined on geometry "
                         f"({', '.join([*REFERENCES, COUNTY_ITEMS])}), the item of Overture's county and its code "
                         f"({COUNTY_ITEM_CODES}), GeoNames' admin-2 codes joined by their points ({ADMIN2_POINTS}) or "
                         f"through their Wikidata items ({POINT_ITEMS}), or the codes a person's rows give a unit "
                         f"({RULED_UNITS}), or the stored ISO 3166-2 article's links ({ISO_ARTICLE}), or the "
                         f"article's link to the item's English article ({ARTICLE_LINKS}), or COD-AB's P-code by "
                         f"geometry and the code a person's row gives it ({', '.join(CODAB_TIER)}), or the national "
                         f"division code of the item Overture's county names ({DIVISION_CODES}); twice for two")
    ap.add_argument("--pair", action="append", default=[], metavar="NAME,NAME",
                    help="with --measure: two references that must agree, repeated for a tier no one pair covers; a "
                         "unit takes the code of the first pair that agrees")
    ap.add_argument("--pull-items", metavar="ISO3", help="ask Wikidata for a country's items like one unit, with their "
                                                         "codes and GeoNames ids, and store the answer")
    ap.add_argument("--pull-division-codes", metavar="ISO3",
                    help=f"ask Wikidata for the national division codes ({DIVISION_CODE_PROPERTY}) of the items a "
                         f"country's Overture counties name, and store the answers")
    ap.add_argument("--pull-division-items", metavar="ISO3",
                    help=f"ask Wikidata for the items whose national division code ({DIVISION_CODE_PROPERTY}) is the "
                         f"code of a country's card whose Overture county names no item, and store the answers")
    ap.add_argument("--like", metavar="ITEM", help="with --pull-items: one unit of the tier")
    ap.add_argument("--in", dest="country_item", metavar="ITEM", help="with --pull-items: the country's item")
    ap.add_argument("--apply", action="store_true", help="with --measure: add the rows (never touching one there)")
    args = ap.parse_args(argv)
    if args.pull_division_codes:
        import datetime

        from .boundaries import BoundaryStore
        from .config import RunConfig

        iso3 = args.pull_division_codes.upper()
        store = BoundaryStore.from_config(RunConfig.load(Path("config.toml")))
        items = [q for q in store.admin2_ovt(iso3)["wikidata"] if q]
        for path in pull_division_codes(iso3, items, datetime.date.today().isoformat()):
            print(f"stored {path}")
        return 0
    if args.pull_division_items:
        import datetime

        from .boundaries import BoundaryStore
        from .config import RunConfig

        iso3 = args.pull_division_items.upper()
        store = BoundaryStore.from_config(RunConfig.load(Path("config.toml")))
        items = dataset_frame(store, iso3, "ovt", 2)["wikidata"]
        codes = sorted(u.code for u in of_country(iso3) if u.dataset == "ovt" and not items.get(u.unit))
        print(f"{iso3}: {len(codes)} card(s) whose county names no item: {', '.join(codes) or 'none'}")
        if codes:
            for path in pull_division_code_items(iso3, codes, datetime.date.today().isoformat()):
                print(f"stored {path}")
        return 0
    if args.pull_items:
        import datetime

        if not args.like or not args.country_item:
            ap.error("--pull-items needs --like and --in")
        path = pull_items(args.pull_items.upper(), args.like, args.country_item,
                          datetime.date.today().isoformat())
        print(f"stored {path}")
        return 0
    if args.measure:
        if not args.category and not args.register_category:
            ap.error("--measure needs --category or --register-category")
        iso3 = args.measure.upper()
        path, gaps_path = table_path(), gaps_table_path()
        existing = load(path) if path.exists() else {}
        dataset = args.dataset or next((u.dataset for u in existing.values() if u.country == iso3), "gadm")
        if args.column and dataset not in COLUMN_DATASETS:
            ap.error(f"--column reads a code column of {', '.join(sorted(COLUMN_DATASETS))}'s own units, and "
                     f"{iso3}'s units are {dataset}'s")
        categories: dict[str, str] = {}
        for given in args.category_for:
            codes, _, term = given.partition("=")
            if not term.strip():
                ap.error(f"--category-for {given!r} is not CODE[,CODE...]=TERM")
            categories.update({code.strip(): term.strip() for code in codes.split(",")})
        try:
            routes = [*([column_route(args.column, dataset)] if args.column else []),
                      *(reference_route(name, dataset) for name in args.reference)]
            pairs = [routes] if routes or not args.pair else []
            pairs += [[reference_route(name.strip(), dataset) for name in pair.split(",")] for pair in args.pair]
            for pair in pairs:
                check_routes(pair, iso3)
        except ValueError as error:
            ap.error(str(error))
        from .boundaries import BoundaryStore
        from .config import RunConfig

        store = BoundaryStore.from_config(RunConfig.load(Path("config.toml")))
        listed = load_gaps(gaps_path) if gaps_path.exists() else {}
        rows, gap_rows, left_out = measure_tier(store, iso3, args.category or "", pairs, listed, dataset, categories,
                                                register_categories=args.register_category)
        rows, left_out = held_back(rows, left_out, {c.strip() for given in args.hold for c in given.split(",")
                                                    if c.strip()})
        for r in rows:
            print("\t".join(r[c] for c in [*COLUMNS, "#why"]))
        for line in left_out:
            print(f"  left out: {line}")
        for r in gap_rows:
            print("  gap: " + "\t".join(r[c] for c in [*GAP_COLUMNS, "#why"]))
        new = [r for r in rows if r["code"] not in existing]
        new_gaps = [r for r in gap_rows if r["card"] not in listed]
        # The rows of the gaps' table this measurement does not give: a person's, which stand as they are.
        kept = sorted(g.key for g in listed.values()
                      if g.country == iso3 and g.key not in {r["card"] for r in gap_rows})
        dry = "" if args.apply else " (dry run; --apply to write)"
        print(f"{len(new)} new row(s), {len(rows) - len(new)} already in {TABLE}{dry}")
        print(f"{len(new_gaps)} new gap row(s), {len(gap_rows) - len(new_gaps)} already in {GAPS_TABLE}{dry}")
        if kept:
            print(f"{len(kept)} gap row(s) of {GAPS_TABLE} the measurement does not give, left as they are: "
                  f"{', '.join(kept)}")
        if args.apply and (new or new_gaps):
            from . import safewrite

            # Both tables checked before either is written, the gaps against the units as they will stand.
            text = _added(path, new, render_rows)
            tier = parse(text, str(path))
            gaps_text = _added(gaps_path, new_gaps, render_gap_rows)
            parse_gaps(gaps_text, str(gaps_path), tier)
            if new:
                safewrite.write_text(path, text, encoding="utf-8")
            if new_gaps:
                safewrite.write_text(gaps_path, gaps_text, encoding="utf-8")
        return 0
    found = units()
    by_country: dict[str, list[Unit]] = {}
    for u in found.values():
        by_country.setdefault(u.country, []).append(u)
    for iso3, us in sorted(by_country.items()):
        cards = [g.card for g in gaps_of(iso3) if g.is_card]
        other = [g for g in gaps_of(iso3) if not g.is_card]
        print(f"{iso3}: {len(us)} card(s), {us[0].dataset} level {us[0].level}, "
              f"under {', '.join(sorted({u.parent for u in us}))}"
              + (f"; a gap that is a first-level card: {', '.join(cards)}" if cards else "")
              + (f"; {len(other)} gap(s) of ground that is no card" if other else ""))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
