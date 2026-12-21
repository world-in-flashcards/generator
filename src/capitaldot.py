"""The capital's dot on the capital cards' map: `capitalDot`, field 45.

    uv run geo-deck --config config.toml --codes-file <list> \
        --eez data/boundaries/World_EEZ_v12_20231025_LR.zip --capital-dots [--jobs 8]
                                    # every listed card's dots -> reports/capital_dots.tsv; renders nothing

Ruled 2026-10-19 by Jens Nordmark (@nordmarj): *"we will handle the dot inside anki,
reusing the already rendered maps and placing a dot on top using whatever markup is appropriate. But we
must map the coordinates to the pixels."* So **no map is re-rendered and no map key moves**: the two
capital cards (`capital -> place`, `place -> capital`) show the card's own `map` picture on their back
with a dot laid over it in HTML, and the `map -> place` card never shows it - `map` is one field shared
by the three, so the dot needs a field of its own.

Where the dot goes
------------------

**The pixel mapping is the render's own.** `engine.Card.decide` tells `render.CANVAS_OBSERVER` - and
returns in the render's stats (`workers.CANVASES_KEY`) - every panel's projection and extent, and the image layout
`render.card_layout` computes, the one function the drawing itself uses. A point is projected into a
panel's projection exactly as the render projects geometry (`GeoSeries.to_crs`) and placed with
`render.image_fraction`, the linear map of matplotlib's equal-aspect axes. Nothing here re-derives a
frame: a card whose map was rendered before its canvases were kept gets them by running the render
up to the observer and stopping there (`lakesurvey.record_canvases`), as every canvas survey does.

**One dot per city, on the panel that shows the region largest**: of the main map and the detail panel,
the finer scale (fewer metres a pixel) whose frame holds the point; **never the locator**, whose scale
puts every capital on the region's own dot. A city outside both frames has no dot, and a card none of
whose cities is placed has an empty field - its cards render exactly as before. A split capital
(``Gwangju / Muan / Suncheon``) has one dot per city, in the order ``capitalEng`` names them.

**The point is the card's ``capitalCoord``** (field 44, `regions.tsv`, src/capitalcoord.py: the real
coordinate is an adjudicated fact, ruled 2026-10-19 by Jens Nordmark (@nordmarj)), one point per city in
``capitalEng``'s order; a cell whose points do not pair one to one with the cities gives no dot
(`MISMATCH`). `capital_points.tsv`, R1's working table, is read only to name the source and cite of a
coordinate it agrees with.

The field
---------

HTML, one ``<span>`` per dot, concatenated - the same kind of value as ``map``'s ``<img>``::

    <span class="capdot" data-lat="59.329323" data-lon="18.068581" data-city="Stockholm" style="left:41.27%;top:55.02%"></span>

``left``/``top`` are percentages of the whole PNG's width and height, two decimals (0.15 px on the widest
card), so the dot sits right at any display size; **the real coordinate travels with it** (6 decimals,
requested 2026-10-19 by Jens Nordmark (@nordmarj): "in case the projection changes"), so a note in Anki
keeps the point even when a later render moves the pixel. Pre-rendered markup because Anki's templates
have no loop and no arithmetic, and a script would not run alike on every client; the template only
places ``{{capitalDot}}`` in a positioned box over ``{{map}}`` (`wif_deck.region`). :func:`parse` reads a
field back.

Where the canvases are kept
---------------------------

``build/media/canvases.json`` (`CANVASES_FILE`, beside the render cache's index, a cache like it):
``basename -> {key, canvases}``, where ``key`` is :func:`render_key` of the map's own cache key - the run's
render fingerprint, the map's geometry key and its data stamp, exactly what `MediaCache.is_fresh` checks.
**A canvas is used only under the key it was recorded with**: a changed render constant, boundary or data
stamp re-renders the map, and the map's fresh canvases replace the stale ones; a canvas recorded under
another key is never reused. A file of its own rather than a column of ``index.json``, so a run of this
command cannot race a build over the index.

The real coordinate's authoritative store is ``capitalCoord`` in `regions.tsv`; the manifest carries each dot with
its point, source, cite, panel, fractions and the map's render key, and ``reports/capital_dots.tsv``
lists every card's dots and every point that falls outside every panel.
"""

from __future__ import annotations

import hashlib
import html
import io
import json
import re
from dataclasses import dataclass
from pathlib import Path

from wif_deck.markup import CAPDOT_CLASS

from . import capitalpick, safewrite

FIELD = "capitalDot"
CANVASES_FILE = "canvases.json"
REPORT_FILE = "capital_dots.tsv"
REPORT_COLUMNS = ("code", "city", "lat", "lon", "source", "panel", "x", "y", "map", "render_key")

# The panels a dot may sit on, finest scale chosen; the locator never (see the module docstring).
PANELS = ("detail", "main")
# What a report row's `panel` says where no panel holds the dot.
OUTSIDE = "outside"           # the point lies outside the main map's and the detail panel's frames
NO_CANVAS = "no-canvas"       # the map's canvases are not known under its current key (a stale map)
MISMATCH = "mismatch"         # capitalCoord's points do not pair one to one with capitalEng's cities
# A coordinate's source where R1's table does not give the same point: the person's own, in regions.tsv.
NOTES_SOURCE = "regions.tsv"

PERCENT_DECIMALS = 2
COORD_DECIMALS = 6
CSS_CLASS = CAPDOT_CLASS   # the deck writer's class name, which its CSS styles

_SPAN_RE = re.compile(
    r'<span class="' + CSS_CLASS + r'" data-lat="(?P<lat>-?\d+\.\d+)" data-lon="(?P<lon>-?\d+\.\d+)" '
    r'data-city="(?P<city>[^"]*)" style="left:(?P<x>\d+\.\d+)%;top:(?P<y>\d+\.\d+)%"></span>')


@dataclass(frozen=True)
class Dot:
    """One city's dot: the real point, where it came from, and where it falls on the map."""

    city: str
    lat: float
    lon: float
    source: str
    cite: str
    panel: str
    x: float          # fraction of the PNG's width, from the left
    y: float          # fraction of the PNG's height, from the top

    def markup(self) -> str:
        return (f'<span class="{CSS_CLASS}" data-lat="{self.lat:.{COORD_DECIMALS}f}" '
                f'data-lon="{self.lon:.{COORD_DECIMALS}f}" data-city="{html.escape(self.city, quote=True)}" '
                f'style="left:{100 * self.x:.{PERCENT_DECIMALS}f}%;top:{100 * self.y:.{PERCENT_DECIMALS}f}%"></span>')


@dataclass(frozen=True)
class Miss:
    """A city with a decided point that has no dot, and why (`OUTSIDE` or `NO_CANVAS`)."""

    city: str
    lat: float
    lon: float
    source: str
    reason: str


def field_value(dots: list[Dot]) -> str:
    """The `capitalDot` field: every dot's markup, in order; empty where there is none."""
    return "".join(d.markup() for d in dots)


def parse(value: str) -> list[dict]:
    """A `capitalDot` field read back: ``[{city, lat, lon, x, y}]``, x and y as percentages. Raises on
    anything that is not exactly the markup :meth:`Dot.markup` writes."""
    out, at = [], 0
    for match in _SPAN_RE.finditer(value):
        if match.start() != at:
            raise ValueError(f"not a capitalDot value at {at}: {value[at:at + 40]!r}")
        at = match.end()
        out.append({"city": html.unescape(match["city"]), "lat": float(match["lat"]),
                    "lon": float(match["lon"]), "x": float(match["x"]), "y": float(match["y"])})
    if at != len(value):
        raise ValueError(f"not a capitalDot value at {at}: {value[at:at + 40]!r}")
    return out


# --- the pixel mapping -----------------------------------------------------------------------------


def project(lon: float, lat: float, crs: str) -> tuple[float, float]:
    """A lon/lat point in a panel's projection, through the path the render projects geometry by."""
    import geopandas as gpd
    from shapely.geometry import Point

    from wif_map.render import WGS84

    at = gpd.GeoSeries([Point(lon, lat)], crs=WGS84).to_crs(crs).iloc[0]
    return float(at.x), float(at.y)


def place(lon: float, lat: float, canvases: dict) -> tuple[str, float, float] | None:
    """``(panel, x, y)`` for a point on a card's map - x and y fractions of the PNG from its top left -
    on the finest-scale panel of `PANELS` whose frame holds it; None where none does."""
    from wif_map.render import image_fraction

    layout = canvases.get("layout") or {}
    best = None
    for panel in PANELS:
        canvas, rect = canvases.get(panel), layout.get(panel)
        if not canvas or rect is None:
            continue
        x, y = project(lon, lat, canvas["crs"])
        at = image_fraction(x, y, canvas["extent"], rect)
        if at is None:
            continue
        if best is None or canvas["mpp"] < best[0]:
            best = (canvas["mpp"], panel, at)
    if best is None:
        return None
    return best[1], best[2][0], best[2][1]


# --- the coordinates -------------------------------------------------------------------------------


def load_evidence(notes_file: Path) -> dict[str, dict[str, dict[str, str]]]:
    """``code -> city -> row`` of `capital_points.tsv` beside the notes file: R1's working table, read
    only to name the source and cite of a coordinate it agrees with; an absent table is no rows."""
    out: dict[str, dict[str, dict[str, str]]] = {}
    for (code, city), row in capitalpick.load(capitalpick.table_path(Path(notes_file))).items():
        out.setdefault(code, {})[city] = row
    return out


def _provenance(city: str, lat: float, lon: float, evidence: dict[str, dict[str, str]]) -> tuple[str, str]:
    """The source and cite R1's table gives a coordinate, where its point is the cell's to the written
    precision; else the cell's own: a person wrote another point into `regions.tsv`."""
    from .capitalcoord import format_point

    row = evidence.get(city)
    if row and row.get("lat") and row.get("lon") and             format_point(float(row["lat"]), float(row["lon"])) == format_point(lat, lon):
        return row.get("source", ""), row.get("cite", "")
    return NOTES_SOURCE, ""


def dots_for(capital_eng: str, capital_coord: str, canvases: dict | None,
             evidence: dict[str, dict[str, str]] | None = None) -> tuple[list[Dot], list[Miss]]:
    """A card's dots, one per city its ``capitalEng`` names, at the point its ``capitalCoord`` gives in
    the same order, and the cities with a point but no dot. A cell whose points do not pair with the
    cities one to one gives no dot at all (`MISMATCH`): which point is which city would be a guess."""
    from .capitalcoord import parse

    cities = capitalpick.cities_of(capital_eng)
    try:
        points = parse(capital_coord)
    except ValueError:
        points = None
    if not points:
        return [], ([Miss(", ".join(cities), 0.0, 0.0, NOTES_SOURCE, MISMATCH)]
                    if points is None and cities else [])
    if len(points) != len(cities):
        return [], [Miss(", ".join(cities), points[0][0], points[0][1], NOTES_SOURCE, MISMATCH)]
    dots, misses = [], []
    for city, (lat, lon) in zip(cities, points):
        source, cite = _provenance(city, lat, lon, evidence or {})
        if canvases is None:
            misses.append(Miss(city, lat, lon, source, NO_CANVAS))
            continue
        at = place(lon, lat, canvases)
        if at is None:
            misses.append(Miss(city, lat, lon, source, OUTSIDE))
            continue
        dots.append(Dot(city, lat, lon, source, cite, *at))
    return dots, misses


def attach(note, dots: list[Dot], map_basename: str, key: str) -> None:
    """Set a built note's `capitalDot` field and its manifest record; derived on every build, so it
    replaces whatever the note held (a typed cell cannot exist: `notedata` refuses the column)."""
    note.fields[FIELD] = field_value(dots)
    note.capital_dots = manifest_entry(dots, map_basename, key)


def manifest_entry(dots: list[Dot], map_basename: str, key: str) -> list[dict]:
    """The manifest's record of a note's dots: each with its point and where it fell, and the map file and
    render key it was computed against, so a stale position is detectable."""
    return [{"city": d.city, "lat": round(d.lat, COORD_DECIMALS), "lon": round(d.lon, COORD_DECIMALS),
             "source": d.source, "cite": d.cite, "panel": d.panel,
             "x": round(d.x, 6), "y": round(d.y, 6), "map": map_basename, "render_key": key}
            for d in dots]


# --- the canvases, kept under the map's key --------------------------------------------------------


def render_key(fingerprint: str, geometry: str, data: str) -> str:
    """The map's own cache key, as one short string: what `MediaCache.is_fresh` compares."""
    payload = json.dumps([fingerprint, geometry, data], separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


class CanvasStore:
    """``build/media/canvases.json``: each map's canvases under the key they were recorded with."""

    def __init__(self, cache_dir: Path) -> None:
        self.path = Path(cache_dir) / CANVASES_FILE
        self._entries: dict[str, dict] = {}
        self._dirty = False
        if self.path.exists():
            try:
                self._entries = json.loads(self.path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                self._entries = {}

    def get(self, basename: str, key: str) -> dict | None:
        """The canvases recorded for this map under this key, or None - never another key's."""
        entry = self._entries.get(basename)
        if not entry or entry.get("key") != key:
            return None
        return entry.get("canvases")

    def put(self, basename: str, key: str, canvases: dict) -> None:
        entry = {"key": key, "canvases": canvases}
        if self._entries.get(basename) != entry:
            self._entries[basename] = entry
            self._dirty = True

    def flush(self) -> None:
        if not self._dirty:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(dict(sorted(self._entries.items())), sort_keys=True, separators=(",", ":"))
        safewrite.write_text(self.path, payload + "\n", encoding="utf-8")
        self._dirty = False


def record(cfg, codes: list, jobs: int | None) -> tuple[dict, dict]:
    """``code -> canvases`` for maps rendered before their canvases were kept, by running the render up
    to `render.CANVAS_OBSERVER` and stopping there (`lakesurvey.record_canvases`): nothing is drawn, and
    the framing is the render's own. Also ``code -> problem``."""
    import tempfile

    from .lakesurvey import record_canvases

    if not codes:
        return {}, {}
    with tempfile.TemporaryDirectory() as scratch:
        return record_canvases(cfg, codes, max(1, min(jobs or 8, len(codes))), Path(scratch))


# --- the report ------------------------------------------------------------------------------------


def report_rows(code: str, dots: list[Dot], misses: list[Miss], map_basename: str, key: str) -> list[dict]:
    rows = [{"code": code, "city": d.city, "lat": f"{d.lat:.{COORD_DECIMALS}f}",
             "lon": f"{d.lon:.{COORD_DECIMALS}f}", "source": d.source, "panel": d.panel,
             "x": f"{d.x:.6f}", "y": f"{d.y:.6f}", "map": map_basename, "render_key": key} for d in dots]
    rows += [{"code": code, "city": m.city, "lat": f"{m.lat:.{COORD_DECIMALS}f}",
              "lon": f"{m.lon:.{COORD_DECIMALS}f}", "source": m.source, "panel": m.reason,
              "x": "", "y": "", "map": map_basename, "render_key": key} for m in misses]
    return rows


def write_report(path: Path, rows: list[dict]) -> None:
    buf = io.StringIO()
    buf.write("\t".join(REPORT_COLUMNS) + "\n")
    for row in sorted(rows, key=lambda r: (r["code"], r["panel"] in (OUTSIDE, NO_CANVAS, MISMATCH))):
        buf.write("\t".join(str(row[c]).replace("\t", " ") for c in REPORT_COLUMNS) + "\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    safewrite.write_text(path, buf.getvalue(), encoding="utf-8", newline="\n")
