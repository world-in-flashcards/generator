"""Three routes to a second-level unit's code (`secondlevel`) that join on a point inside the unit, for a tier whose units
no dataset names an item for. Two reach the unit from its English Wikipedia article, **by the article's own coordinates**.

`ovt2-wd` and `ovt2-iso` start from the Wikidata item Overture's county names, and `gn2-wd` from a geonameid the item
names. The United Kingdom's counties name no item in Overture, and Wikidata's stored answers on its districts hold no
geonameid. Both have the code, though, and their articles have coordinates. **Joined on a point, a page id and an item
id, never on a name.** The point is the one the article's lead gives as the unit's (`capitalpoints.wikitext_point`: the
infobox's `coordinates`, else the `{{coord}}` displayed with the title), read from the mirror's stored text.

- `wp-point`: the country's ISO 3166-2 article (`isoarticle`) links each code to an article; the code is the unit's
  whose ground holds that article's point. It reads its codes from Wikipedia's copy of the register.
- `wd-point`: the items of the tier that Wikidata's stored answers give an ISO 3166-2 code (P300: `stored_codes`), each
  with its stored English article; the code is the unit's whose ground holds that article's point. It reads its codes
  from Wikidata.

A unit that holds the points of two articles gets no code, and neither does one that holds none. A code that is a
first-level card's (the country's four parts are in the same article) is left out before the points are compared, since
its article's point lies in some unit too.

- `ne-point`: Natural Earth's states and provinces, as `ne` reads them, **by the points deep inside both**: the unit and
  a Natural Earth polygon each hold the other's (the centre of its largest circle), and each is the other's best match
  by ground. For a unit whose polygon there is the same place drawn too roughly for `ne`'s two shares of 90%: an
  archipelago, whose small islands the coarse map leaves out, or a coast.
"""
from __future__ import annotations

import functools
import json
import re
from pathlib import Path

from . import datasets

ARTICLE_POINTS = "wp-point"
ITEM_ARTICLE_POINTS = "wd-point"
NATURAL_EARTH_POINTS = "ne-point"
REFERENCES = (ARTICLE_POINTS, ITEM_ARTICLE_POINTS, NATURAL_EARTH_POINTS)
# The stored answers that hold the codes of a tier's items: `secondlevel.pull_items`' of the country, and the planned
# units' (`planned.PULLS`), whose file names name the country and what was asked.
ITEM_PULLS = datasets.path("wikidata/second_level/items")
PLANNED_PULLS = datasets.path("wikidata/second_level/planned")


@functools.cache
def _files(root: Path) -> dict[str, str]:
    """``stored page id -> its file`` in English, over the mirror's indexes."""
    from . import isoarticle

    return {r["pageid"]: r["file"] for name in isoarticle.TITLE_INDEXES for r in isoarticle._read_tsv(root / name)
            if r.get("wiki") == isoarticle.WIKI and r.get("pageid") and r.get("file")}


def page_point(pageid: str, root: Path | None = None) -> tuple[tuple[float, float] | None, str]:
    """``((lon, lat), the page's cite and how its text gives the point)`` of a stored English article; ``(None, why)``
    where the mirror holds no such page or its lead gives no point."""
    from . import capitalpoints, isoarticle

    root = Path(isoarticle.MIRROR if root is None else root)
    file = _files(root).get(str(pageid))
    if file is None or not (root / file).exists():
        return None, f"the mirror stores no text of page {pageid}"
    page = json.loads((root / file).read_text(encoding="utf-8"))
    lead = capitalpoints.lead_of(page.get("wikitext", ""))
    point, how = capitalpoints.wikitext_point({"lead": lead, "coord_templates": capitalpoints.coord_templates(lead)})
    cite = f"wiki:{isoarticle.WIKI}:{page['pageid']}@{page['revid']}"
    return (None, f"{cite} gives no point") if point is None else ((point[1], point[0]), f"{cite}, {how}")


def stored_codes(iso3: str, items: Path | None = None, planned: Path | None = None) -> dict[str, tuple[set, str]]:
    """``{item: ({its ISO 3166-2 codes}, the day asked)}`` over the stored answers of Wikidata on a country's units, the
    newest answer that lists an item deciding. Raises FileNotFoundError where none is stored; nothing is fetched."""
    items = Path(ITEM_PULLS if items is None else items)
    planned = Path(PLANNED_PULLS if planned is None else planned)
    paths = [p for p in items.glob(f"{iso3}-*.json") if re.fullmatch(rf"{iso3}-\d{{4}}-\d\d-\d\d", p.stem)]
    paths += planned.glob(f"units-{iso3}-*.json")
    if not paths:
        raise FileNotFoundError(f"no Wikidata answer on {iso3}'s units is stored under {items} or {planned}")
    out: dict[str, tuple[set, str]] = {}
    for answer in sorted((json.loads(p.read_text(encoding="utf-8")) for p in sorted(paths)), key=lambda a: a["asked"]):
        here: dict[str, set] = {}
        for row in answer["bindings"]:
            codes = here.setdefault(row["item"]["value"].rsplit("/", 1)[-1], set())
            if "code" in row:
                codes.add(row["code"]["value"].strip().upper())
        out.update({item: (codes, answer["asked"]) for item, codes in here.items()})
    return out


def _in_units(units, found: list[tuple[str, tuple[float, float], str]]) -> dict:
    """``{unit: Answer}`` from ``(code, point, how it was found)``: the one code whose point the unit's ground holds."""
    from shapely.geometry import Point

    from .secondlevel import Answer

    out = {}
    for unit, ground in zip(units.index, units.geometry):
        inside = [f for f in found if ground is not None and ground.covers(Point(*f[1]))]
        if len(inside) != 1:
            out[unit] = Answer(None, f"the points of {len(inside)} articles with a code lie in the unit"
                                     + (": " + ", ".join(code for code, _, _ in inside) if inside else ""))
            continue
        ((code, (lon, lat), how),) = inside
        out[unit] = Answer(code, f"{how} the point {lon:.4f}, {lat:.4f} (longitude, latitude), inside the unit")
    return out


def _upper_codes(store, iso3: str) -> set[str]:
    """The codes of the country's first-level cards."""
    return {str(code) for code in store._source_frame(iso3, store.subdivision_source(iso3)).index}


def by_article(store, iso3: str, units) -> dict:
    """`ARTICLE_POINTS`' search: the ISO 3166-2 article's links (`isoarticle.links`), each to a page with a point."""
    from . import isoarticle, iso3166_2

    alpha2 = store.alpha3_to_alpha2().get(iso3, "")
    if not alpha2:
        raise LookupError(f"no ISO 3166-1 alpha-2 code for {iso3}, which its ISO 3166-2 article lists codes under")
    linked, _refused, cite = isoarticle.links(iso3, alpha2)
    upper, found = _upper_codes(store, iso3), []
    for link in linked:
        code = iso3166_2.current(link.code)
        if link.pageid is None or code in upper:
            continue
        point, how = page_point(link.pageid)
        if point is not None:
            found.append((code, point, f"English Wikipedia's ISO 3166-2:{alpha2} article ({cite}) links the code "
                                       f"{link.code} to the article `{link.title}` ({how}), which has"))
    return _in_units(units, found)


def by_item(store, iso3: str, units) -> dict:
    """`ITEM_ARTICLE_POINTS`' search: the items with one ISO 3166-2 code (`stored_codes`), each with one stored article
    with a point."""
    from . import isoarticle, iso3166_2

    pages: dict[str, set] = {}
    for pageid, items in isoarticle.page_items().items():
        for item in items:
            pages.setdefault(item, set()).add(pageid)
    upper, found = _upper_codes(store, iso3), []
    for item, (codes, asked) in sorted(stored_codes(iso3).items()):
        if len(codes) != 1 or len(pages.get(item, ())) != 1:
            continue
        code = iso3166_2.current(next(iter(codes)))
        point, how = page_point(next(iter(pages[item])))
        if point is not None and code not in upper:
            found.append((code, point, f"Wikidata's {item}, read {asked}, has the ISO 3166-2 code {code} (P300), and its "
                                       f"English article ({how}) has"))
    return _in_units(units, found)


def by_natural_earth(store, iso3: str, units) -> dict:
    """`NATURAL_EARTH_POINTS`' search: the polygon each unit and Natural Earth's own point name mutually."""
    import shapely

    from .secondlevel import REFERENCES as NAMES, Answer, _shares

    def deep(geometry):
        return shapely.get_point(shapely.maximum_inscribed_circle(geometry), 0)

    other, best_of_unit, best_of_row = store._iso_readers()["ne"](iso3), {}, {}
    for (i, j), (sa, sb) in _shares(units, other).items():
        best_of_unit[i] = max(best_of_unit.get(i, (0.0, "")), (sa, j))
        best_of_row[j] = max(best_of_row.get(j, (0.0, "")), (sb, i))
    out = {}
    for unit, ground in zip(units.index, units.geometry):
        share, code = best_of_unit.get(unit, (0.0, ""))
        if not code or best_of_row[code][1] != unit:
            out[unit] = Answer(None, "no polygon of Natural Earth and the unit are each the other's best match")
            continue
        polygon = other.loc[code].geometry
        if not (polygon.covers(deep(ground)) and ground.covers(deep(polygon))):
            out[unit] = Answer(None, f"the unit and {code} of Natural Earth do not hold each other's inner points")
            continue
        out[unit] = Answer(str(code), f"the points deep inside the unit and {code} of {NAMES['ne']}, each inside the "
                                      f"other, each the other's best match ({share:.1%} of the unit, "
                                      f"{best_of_row[code][0]:.1%} of {code})")
    return out


def route(reference: str):
    """The `secondlevel.Route` of one of `REFERENCES`."""
    from .secondlevel import Route

    if reference == ARTICLE_POINTS:
        return Route(reference, frozenset({"Wikipedia"}), by_article)
    if reference == NATURAL_EARTH_POINTS:
        return Route(reference, frozenset({"Natural Earth"}), by_natural_earth)
    return Route(reference, frozenset({"Wikidata", "Wikipedia"}), by_item)
