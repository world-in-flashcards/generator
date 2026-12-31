"""The credit for the sea-zone borders, on every card whose map draws one.

The maritime borders on the maps are the Flanders Marine Institute's (`boundaries.EEZ_ATTRIBUTION`), whose licence, CC BY
4.0, asks for credit. A card that tints its own country's zone names the institute for the tint; **a card that draws a line
of a sea zone credits it in its own `source` too** (ruled 2026-12-30 by Jens Nordmark (@nordmarj)).

**Read from the finished map, never from a list**: a border is drawn in a style of its own (`RenderSpec.eez_border_edge`,
a stroke nothing else on a map has), so the file says whether it holds one. The engine leaves out what the land covers, and
a line outside the map's own box is not on the map: where one zone fills a map, the edge of what was read runs just outside
the box. Both maps a card shows are read, its own (a shared base and its overlay) and the one its click card asks on, as the
World Bank's credit is given (`mapparts.shows`).

A raster map cannot be read: there every card is credited where the maritime borders are switched on.
"""

from __future__ import annotations

import re
from pathlib import Path

_TAG = re.compile(r"<(clipPath|rect|g|path)\b([^>]*)>")
_ATTRIBUTE = re.compile(r'([\w:-]+)="([^"]*)"')
_TOKEN = re.compile(r"([A-Za-z])|(-?(?:\d+\.?\d*|\.\d+))")
_STEP = {"M": 2, "L": 2, "H": 1, "V": 1}


def _segments(d: str):
    """A path's straight pieces, as ``(x0, y0, x1, y1)``. The maps are drawn with M, L, H, V and Z alone; another command
    is an error, so a change in how they are written cannot pass as a map without a line."""
    tokens = [(m.group(1), m.group(2)) for m in _TOKEN.finditer(d)]
    x = y = sx = sy = 0.0
    command, i = "", 0
    while i < len(tokens):
        letter, number = tokens[i]
        if letter:
            command, i = letter, i + 1
            if command in "Zz":
                yield x, y, sx, sy
                x, y = sx, sy
            elif command.upper() not in _STEP:
                raise ValueError(f"a map path holds the command {command!r}, which is not read here")
            continue
        n = _STEP.get(command.upper())
        values = [t[1] for t in tokens[i:i + n]] if n else []
        if not n or len(values) < n or None in values:
            raise ValueError(f"a map path is not readable at {number!r}: {d[:80]!r}")
        i += n
        v = [float(t) for t in values]
        dx, dy = (x, y) if command.islower() else (0.0, 0.0)
        kind = command.upper()
        nx = v[0] + dx if kind != "V" else x
        ny = v[-1] + dy if kind != "H" else y
        if kind == "M":
            sx, sy = nx, ny
            command = "l" if command == "m" else "L"          # the pairs after a move are lines
        else:
            yield x, y, nx, ny
        x, y = nx, ny


def _touches(segment, box) -> bool:
    """Whether a straight piece has a part inside a box (Liang and Barsky's clipping)."""
    x0, y0, x1, y1 = segment
    left, top, right, bottom = box
    near, far = 0.0, 1.0
    for p, q in ((x0 - x1, x0 - left), (x1 - x0, right - x0), (y0 - y1, y0 - top), (y1 - y0, bottom - y0)):
        if p == 0:
            if q <= 0:
                return False
        elif p < 0:
            near = max(near, q / p)
        else:
            far = min(far, q / p)
    return near < far


def in_svg(svg_text: str, colour: str) -> bool:
    """Whether a map's SVG shows a sea-zone border: a line in the borders' own colour, inside the box it is clipped to."""
    colour = colour.lower()
    if colour not in svg_text.lower():
        return False
    boxes: dict[str, tuple] = {}
    clip = box = None
    scale, border = 1.0, False
    for tag, rest in _TAG.findall(svg_text):
        a = dict(_ATTRIBUTE.findall(rest))
        if tag == "clipPath":
            clip = a.get("id")
        elif tag == "rect" and clip is not None:
            x, y, w, h = (float(a[k]) for k in ("x", "y", "width", "height"))
            boxes[clip], clip = (x, y, x + w, y + h), None
        elif tag == "g":
            border = a.get("stroke", "").lower() == colour
            if "clip-path" in a:
                box, scale = boxes[a["clip-path"][len("url(#"):-1]], 1.0
            if a.get("transform", "").startswith("scale("):
                scale = float(a["transform"][len("scale("):-1])
        elif tag == "path" and border:
            if box is None:
                raise ValueError("a sea-zone border is drawn outside every clipped panel")
            inner = tuple(v / scale for v in box)
            if any(_touches(s, inner) for s in _segments(a["d"])):
                return True
    return False


class Reader:
    """Whether a card's maps show a sea-zone border, each file read once: thousands of cards share a few hundred bases."""

    def __init__(self, cfg):
        self.colour = cfg.spec.eez_border_edge
        self.borders = bool(cfg.eez_path and cfg.eez_borders)
        self._seen: dict[Path, bool] = {}

    def shown(self, paths) -> bool:
        """Whether any of a card's map files shows one."""
        return self.borders and any([self._file(Path(p)) for p in paths])

    def _file(self, path: Path) -> bool:
        if path not in self._seen:
            self._seen[path] = path.suffix != ".svg" or in_svg(path.read_text(encoding="utf-8"), self.colour)
        return self._seen[path]
