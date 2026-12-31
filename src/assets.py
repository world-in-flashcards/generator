"""Sourced flags and emblems -> the PNGs a note references.

``assets/media/`` holds what a person sourced, in whatever format it arrived in.
``build/media/`` holds what the deck embeds. This module is the step between: it finds
the assets belonging to a code, normalises them to one consistent form, and reports the
attribution that has to travel with them.

**The imported set is not consistent enough to pass through.** Measured across the 2,004
files imported from geosiwk: 235 distinct heights, only 965 of them 768 px, and five
different colour modes (RGBA, P, RGB, L, and one bilevel). A deck whose flags vary that
way looks broken for the same reason a deck of mixed-projection maps does, which is why
the render spec pins a dimension. So flags and emblems are pinned too - by height, since
their aspect ratios legitimately differ from 0.47 to 2.79.

**Downscale only.** Upscaling invents detail, and it invents it worst on the emblems,
which are the images that carry fine line work. A source shorter than the pin keeps its
own height and the deck accepts the variation, because a blurry emblem is worse than a
small one.

The cache key here is deliberately *not* the map render fingerprint. A flag depends on
its source bytes and the two constants below, and on nothing else; sharing the map key
would re-rasterise every flag in the deck whenever a lake threshold moved.
"""

from __future__ import annotations

import codecs
import hashlib
import html
import io
import json
import re
import zlib
from dataclasses import asdict, dataclass
from pathlib import Path

from .media import ASSET_EXTENSIONS, PICTURE_EXTENSIONS, asset_basename, basename_for
from .notedata import read_table

# Bump when the normalisation below changes pixels. Part of the asset cache key.
# 2: SVG is rasterised rather than refused.
# 3: written losslessly recompressed (oxipng, or lossless WebP), and a masked picture as an overlay (2026-11-14).
ASSET_ALGORITHM_VERSION = 3

ATTRIBUTION_FILE = "sources.tsv"

# SVG is rasterised with `resvg`. `cairosvg` and `svglib` both install and then fail on Windows
# for want of Cairo, which is the same native-dependency wall that keeps QGIS out of this project;
# `resvg` has no native dependency at all - it is a self-contained Rust extension.
#
# Checked rather than assumed, against Wikimedia's own render of the same files: a trivial
# flag, a flag carrying text, and the 184 KB coat of arms of Bavaria, which takes 0.14s and
# comes out the same picture. A pixel-difference metric scored that last one at 76% and was
# wrong - fine black line work on yellow moves a great many edge pixels for no visible
# change, and looking at the two images settled in a second what the number could not.
#
# This matters beyond the handful of hand-sourced files: Wikidata names a flag for 1,418 of
# our codes and an emblem for 1,288, and 1,278 of those flags are SVG.
SVG_EXTENSION = "svg"
RASTER_EXTENSIONS = ASSET_EXTENSIONS

# The reference pixel density SVG and CSS define: 96 px to the inch. `resvg-py` defaults to
# **zero**, and at zero DPI a point or a millimetre converts to zero pixels - so every SVG
# sized in physical units would fail with "SVG has an invalid size": 3 of the first 110 Commons
# files, all sized in `pt` or `mm`. It is not a rare class - Inkscape saves in millimetres by
# default - and a test set sized only in pixels does not show it.
CSS_DPI = 96.0


FLAG = "flag"

# The constants that only matter to an asset drawn with a keyline. Kept out of the shared part
# of the fingerprint, so moving the keyline re-renders the flags that carry one and leaves every
# emblem, and every exempt flag, in the cache - the argument that keeps a map constant out of
# the asset key, one level down.
FLAG_ONLY_FIELDS = ("flag_border_px", "flag_border_colour")

# `sources.tsv`'s column saying a flag must *not* get a keyline. Empty means it does.
#
# Opt-out rather than opt-in, deliberately, because the two fail differently. Opt-in touches
# no existing row, but a new flag nobody remembers to mark silently brings back the bug the
# keyline fixes - a white field vanishing on a white card, Limon's flag reading as two stripes
# instead of three. Opt-out fails the other way: a forgotten mark adds one visible, harmless
# line to a flag that did not need it.
#
# In the attribution row rather than a list of exempt names, because rows move with their
# files and lists do not: renaming `IN-CT` to `IN-CG` carried its `sources.tsv` row along,
# and a separate exemption list would have gone quietly stale on that rename.
KEYLINE_COLUMN = "keyline"
NO_KEYLINE = "no"


@dataclass(frozen=True)
class AssetSpec:
    """Every constant that changes an asset's pixels."""

    height_px: int = 512
    upscale: bool = False
    mode: str = "RGBA"
    # A keyline drawn just inside the edge of every flag. A flag with a white field - Estonia's
    # county flags are the arms on white over a green band, Alajuela's is its arms on white -
    # has no visible edge on a white card and reads as a floating emblem. The data was right
    # in every case checked; the rectangle simply was not visible.
    #
    # Mid-grey, so it reads on Anki's night mode as well as its white one, and thin enough
    # that a flag with a dark field does not look framed. Zero turns it off.
    flag_border_px: int = 2
    flag_border_colour: str = "#8c8c8c"
    # How the pixels are written, never what they are (ruled 2026-11-14 by Jens Nordmark
    # (@nordmarj): "lossless recompression and use of overlays is clearly worthwhile"). `png` is recompressed by
    # oxipng at `oxipng_level`, which takes an exact palette wherever a picture has at most 256 colours (109 MB of the
    # 495 measured); `webp` is lossless WebP at `webp_method`, 23% smaller again, chosen only once a test
    # shows all four Anki clients reading it. Every picture is pixel-identical either way.
    format: str = "png"
    oxipng_level: int = 4
    webp_method: int = 4
    # A masked picture ships as its unmasked twin with an overlay of the painted pixels stacked over it, never as a
    # second whole copy (83 MB of copies -> 0.66 MB of overlays), wherever the stack draws the masked picture exactly.
    mask_overlays: bool = True

    def fingerprint(self, keyline: bool = False) -> str:
        fields = asdict(self)
        if not keyline:
            for name in FLAG_ONLY_FIELDS:
                fields.pop(name)
        payload = json.dumps({"algorithm": ASSET_ALGORITHM_VERSION, **fields},
                             sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


DEFAULT_ASSET_SPEC = AssetSpec()


class AssetProblem(RuntimeError):
    """An asset that cannot be used. Always reported, never skipped quietly."""


def find(assets_dir: Path, code: str) -> list[tuple[str, int, Path]]:
    """Every flag and emblem belonging to one code, as ``(role, ordinal, path)``.

    Discovery is by filename, which is the whole reason the naming grammar makes the role
    recoverable by regex: nothing here needs an index, and a file that is dropped into the
    directory correctly named is picked up on the next run.
    """
    from .media import ROLE_SLOTS

    found = []
    for role in ("flag", "emblem"):
        for ordinal in range(1, ROLE_SLOTS[role] + 1):
            for ext in ASSET_EXTENSIONS:
                candidate = Path(assets_dir) / asset_basename(code, role, ordinal, ext)
                if candidate.exists():
                    found.append((role, ordinal, candidate))
                    break
    return found


# A slot a later layer may fill beside an earlier layer's files of the same role: the secondary
# emblem, which the Commons fetch uses for a region's official seal (ruled 2026-09-14).
SECONDARY_SLOTS = frozenset({("emblem", 2)})


def source_name(url: str) -> str:
    """The Commons file a source URL names, folded for comparison: `.../File:Seal_of_Ohio.svg` -> `seal of ohio.svg`."""
    from urllib.parse import unquote

    name = unquote(str(url or "").rsplit("/", 1)[-1]).replace("_", " ").strip()
    return name.split(":", 1)[1].lower() if name.lower().startswith("file:") else name.lower()


def find_layered(assets_dirs, code: str, tables=None) -> list[tuple[str, int, Path]]:
    """:func:`find` over several folders, the first authoritative.

    A later folder supplies a *role* - flags, or emblems - only where every earlier one has no
    file for that role at all. Per slot would be wrong: `assets/media/` holds geosiwk's flag as
    `-f1`, and a staged Commons `-f1` for the same region is usually the same design redrawn,
    which as `-f2` would put one flag on two cards. So a region shows geosiwk's flags, or
    Commons' flag where geosiwk had none - never both.

    **One exception, the secondary emblem** (:data:`SECONDARY_SLOTS`): an official seal is included
    beside a coat of arms, so a later folder's `-e2` is taken where no earlier folder fills that
    slot. geosiwk often carries a US state's seal as its `-e1`, so with ``tables`` (folder ->
    attribution table) an `-e2` whose source names the same Commons file as a file already taken is
    skipped - one seal, one card.

    **A lone secondary emblem is the first** (ruled 2026-09-14: "if there's only a seal use it as
    emblem1"). Where every layer together gives a region an `-e2` and no `-e1`, it is returned as
    ordinal 1, so the card is `emblem1` - decided here, after layering, because the coat of arms a
    seal would sit beside may be in any layer.
    """
    found: list[tuple[str, int, Path]] = []
    covered: set[str] = set()
    for directory in assets_dirs:
        layer = find(directory, code)
        taken_slots = {(role, ordinal) for role, ordinal, _ in found}
        for role, ordinal, path in layer:
            if role not in covered:
                found.append((role, ordinal, path))
            elif (role, ordinal) in SECONDARY_SLOTS and (role, ordinal) not in taken_slots:
                if tables is not None and _same_source(tables, found, directory, path):
                    continue
                found.append((role, ordinal, path))
        covered |= {role for role, _, _ in layer}
    emblems = [item for item in found if item[0] == "emblem"]
    if emblems and all(ordinal == 2 for _, ordinal, _ in emblems):
        found = [("emblem", 1, path) if role == "emblem" else (role, ordinal, path) for role, ordinal, path in found]
    return found


def _same_source(tables, found, directory, path) -> bool:
    def name_of(folder, file_path):
        row = tables.get(Path(folder), {}).get(Path(file_path).name, {})
        return source_name(row.get("source", ""))

    mine = name_of(directory, path)
    return bool(mine) and any(name_of(Path(p).parent, p) == mine for _, _, p in found)


def source_fingerprint(path: Path, spec: AssetSpec, keyline: bool = False,
                       redact=(), masks=()) -> str:
    """Cache key: the source bytes plus the constants that reshape them.

    Hashing the bytes rather than the mtime means replacing an asset with a different
    file of the same size and date still re-renders, and copying the tree around does not.
    ``keyline`` decides whether the keyline constants count, which is only when one is drawn.
    ``redact`` counts for an SVG only - a raster is never redacted - so a renamed region
    re-renders its vector files and nothing else. ``masks`` (`textmask`) count only when there
    are some, so an unmasked asset keeps the key it always had.
    """
    from . import textmask

    digest = hashlib.sha256()
    digest.update(spec.fingerprint(keyline).encode("utf-8"))
    if masks:
        digest.update(textmask.fingerprint(masks).encode("utf-8"))
    redacted = bool(redact) and Path(path).suffix.lower() == "." + SVG_EXTENSION
    if redacted:
        digest.update(f"redact-v{REDACT_VERSION}-o{REDACTED_OVERLAY_VERSION}:{'|'.join(sorted(redact))}"
                      .encode("utf-8"))
    if (masks or redacted) and spec.mask_overlays:
        digest.update(f"overlay-grow{MASK_OVERLAY_GROW_PX}".encode("utf-8"))
    with io.open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()[:16]


def svg_variants(source: Path, redact=()) -> tuple[str, str, int]:
    """One SVG read once, as ``(as published, with the region's name removed, removals)``.

    Both texts come from a single read and a single parse, because `prepare` may need to
    render each of them - the masked picture for the question and the unmasked one for the
    answer - and reading the file twice to learn the same thing is waste. Where nothing was
    removed the two are the same string, which is precisely the case where no second render
    and no second file are needed.
    """
    try:
        base = drop_empty_paint(declare_prefixes(svg_text(Path(source).read_bytes())))
    except (UnicodeDecodeError, LookupError) as exc:   # an SVGZ, or a mislabelled binary
        raise AssetProblem(f"{source.name}: not readable as SVG text ({exc})") from exc
    if not redact:
        return base, base, 0
    redacted, removed = redact_text(base, redact)
    return base, redacted, removed


def render_svg(text: str, height: int, name: str = "SVG") -> bytes:
    """SVG text to PNG bytes at the pinned height. ``name`` only names the file in errors."""
    import resvg_py

    try:
        return _on_a_deep_stack(lambda: bytes(resvg_py.svg_to_bytes(svg_string=text, height=height, dpi=CSS_DPI)))
    except Exception as exc:               # noqa: BLE001 - the renderer's own errors vary
        raise AssetProblem(f"{name}: could not be rendered ({exc})") from exc


def rasterise(source: Path, height: int, redact=()) -> bytes:
    """One SVG to PNG bytes, rendered at the pinned height.

    Rendered *at* the height rather than rendered and resampled, which is the whole reason
    to keep the vector: resampling a raster to 512px and rendering the vector at 512px are
    not the same picture, and the difference shows worst on the fine line work an emblem is
    mostly made of.
    """
    _, text, _ = svg_variants(Path(source), redact)
    return render_svg(text, height, Path(source).name)


# resvg recurses into nested groups on the calling thread, and Windows gives the main thread 1 MB.
# Missouri's seal (1,050 nested groups, 665 KB) overflows it and kills the whole
# process - no exception, exit 0xC00000FD. 128 MB is within what CPython allows a thread and
# rendered it; the stack is reserved, not committed, so it costs nothing for ordinary files.
RENDER_STACK_BYTES = 128 * 1024 * 1024


def _on_a_deep_stack(work):
    import threading

    outcome: dict = {}

    def run():
        try:
            outcome["value"] = work()
        except BaseException as exc:          # noqa: BLE001 - re-raised on the calling thread
            outcome["error"] = exc

    previous = threading.stack_size(RENDER_STACK_BYTES)
    try:
        worker = threading.Thread(target=run, name="resvg")
        worker.start()
    finally:
        threading.stack_size(previous)
    worker.join()
    if "error" in outcome:
        raise outcome["error"]
    return outcome["value"]


# Longest first: a UTF-32 little-endian mark begins with the UTF-16 one.
_BOMS = ((codecs.BOM_UTF32_LE, "utf-32"), (codecs.BOM_UTF32_BE, "utf-32"),
         (codecs.BOM_UTF8, "utf-8-sig"),
         (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16"))
_DECLARED_ENCODING = re.compile(rb"""^\s*<\?xml[^>]*\bencoding\s*=\s*["']([A-Za-z0-9._-]+)["']""")


def svg_text(data: bytes) -> str:
    """An SVG file's bytes as text, in whatever encoding it was saved.

    XML is not always UTF-8: three coats of arms on Commons
    (`ARM.4_1`, `RUS.70_1`, `SLV.5_1`) are UTF-16 with a byte order mark, and reading them
    as UTF-8 refuses all three. A byte order mark decides first,
    then the XML declaration, then UTF-8 - the order the XML spec itself gives.
    """
    for mark, codec in _BOMS:
        if data.startswith(mark):
            return data.decode(codec)
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        declared = _DECLARED_ENCODING.match(data)
        if not declared:
            raise
        return data.decode(declared.group(1).decode("ascii"))


# A qualified name: `sodipodi:cx` in an attribute, `<inkscape:grid` in a tag.
_PREFIXED_NAME = re.compile(r"(?:<|\s)([A-Za-z_][\w.-]*):[A-Za-z_][\w.-]*(?=\s*=|[\s/>])")
_DECLARED_PREFIX = re.compile(r"\bxmlns:([A-Za-z_][\w.-]*)\s*=")
_SVG_ROOT = re.compile(r"<svg\b")


def declare_prefixes(text: str) -> str:
    """Declare every namespace prefix the file uses and forgot to declare.

    An editor's own attributes - Inkscape's `sodipodi:` and `inkscape:` - are routinely left in
    a file whose declarations were stripped, which is not well-formed XML, and resvg refuses
    it where a browser shrugs (`HND.14_1`'s arms). Those attributes never draw
    anything, so what the prefix is bound to does not matter, only that it is bound. A name
    matched by mistake in text content gains one harmless unused declaration.
    """
    used = set(_PREFIXED_NAME.findall(text)) - {"xml", "xmlns"}
    missing = sorted(used - set(_DECLARED_PREFIX.findall(text)))
    root = _SVG_ROOT.search(text)
    if not missing or not root:
        return text
    declarations = "".join(f' xmlns:{p}="urn:x-undeclared:{p}"' for p in missing)
    return text[:root.end()] + declarations + text[root.end():]


# Presentation attributes whose value is a paint, colour or number. Not `d`, `points` or
# `style`: an empty one of those draws nothing either way, and 700 of them are in the download.
_PAINT_ATTRIBUTES = ("fill", "stroke", "color", "stop-color", "flood-color", "lighting-color",
                     "fill-opacity", "stroke-opacity", "stop-opacity", "opacity",
                     "stroke-width")
_EMPTY_PAINT = re.compile(r"""\s(?:%s)\s*=\s*(["'])\s*\1""" % "|".join(_PAINT_ATTRIBUTES))


def drop_empty_paint(text: str) -> str:
    """Remove a paint attribute written with an empty value, so the element inherits.

    The SVG spec says an invalid presentation attribute is ignored, as if it were not there,
    and browsers do that. resvg does not: Hamburg's arms (`DEU.6_1`) outline the shield with
    `fill=""` inside a red group, and resvg paints it black over everything else - a solid
    black shield. Measured over every
    staged and committed SVG it is the only empty paint attribute, so this changes one file.
    """
    return _EMPTY_PAINT.sub("", text)


# --- text that names the answer -------------------------------------------------------

REDACT_VERSION = 2   # 2: only the lines (`<tspan>`) that spell the name go, where they alone do
# The overlay of a redacted SVG is drawn against its published render, never the redacted one (2026-11-18): a part of
# the masked picture's key only, so every overlay drawn the old way over a cached twin is redrawn and no twin moves.
REDACTED_OVERLAY_VERSION = 2
# How far a masked picture's overlay reaches beyond the paint (`overlay_of`; 2026-11-20, Liberia's ghost `LIBERIA` on
# AnkiDroid): a phone smooths the twin and the overlay apart, and a smoothing kernel at up to 4x reduction spans about
# 4 source pixels. Part of the masked picture's key only, so no twin and no unmasked picture moves.
MASK_OVERLAY_GROW_PX = 4
REDACT_MIN = 4          # folded letters: a shorter name matches inside ordinary words


def redaction_names(*values) -> tuple[str, ...]:
    """The folded names a card's image must not spell out, from the note's name fields.

    A trailing qualifier is not part of the name (`La Rioja (Argentina)`) and `/` separates
    two names; a name under :data:`REDACT_MIN` letters is left out, because `Van` would take
    `VANGUARD` with it.
    """
    from .text import fold_tight

    out = set()
    for value in values:
        stripped = re.sub(r"\s*\([^)]*\)\s*$", "", str(value or ""))
        for part in re.split(r"\s*/\s*", stripped):
            folded = fold_tight(part)
            if len(folded) >= REDACT_MIN:
                out.add(folded)
    return tuple(sorted(out))


def redact_text(text: str, names) -> tuple[str, int]:
    """The SVG with every `<text>` element that spells one of ``names`` removed, and a count.

    geosiwk covered `KANSAS` with a bar; a Commons file spells it out, and a flag card whose
    picture names the answer tests reading. Removing the element is the clean way: it needs
    no layout, so curved text on a seal goes as cleanly as a straight line, and the field or
    banner behind it simply shows. Measured over the download, 69 of 2,307 SVGs carry real
    text and 6 name their region - Chubut, Chalatenango, Beheira in Arabic.

    **Text drawn as outlines is out of reach** and is left as it is: Utah's `UTAH` and
    Nauru's `NAOERO` are paths, not text. A file that does not parse as XML - an unresolved
    entity, a stray byte - is rendered untouched rather than refused.
    """
    import xml.etree.ElementTree as ET

    from .text import fold_tight

    names = [n for n in names if n]
    if not names or "<text" not in text:
        return text, 0
    try:
        root = ET.fromstring(text.encode("utf-8"))
    except ET.ParseError:
        return text, 0
    parents = {child: parent for parent in root.iter() for child in parent}
    removed = 0

    def spells(value: str) -> bool:
        folded = fold_tight(value)
        return bool(folded) and any(name in folded for name in names)

    for element in [e for e in root.iter() if e.tag.rsplit("}", 1)[-1] == "text"]:
        if not spells("".join(element.itertext())) or element not in parents:
            continue
        # A `<text>` set as several lines is one `<tspan>` per line: only the lines that spell
        # the name go, so Kruševo's arms keep the date `2-12-VIII-1903`, another line of the
        # same `<text>` as the name. Where no single line spells it, or the rest still does - a name split
        # across lines, or written in the element's own text - the element goes whole.
        lines = [c for c in element if c.tag.rsplit("}", 1)[-1] == "tspan"]
        naming = [c for c in lines if spells("".join(c.itertext()))]
        kept = [c for c in element if c not in naming]
        rest = (element.text or "") + "".join("".join(c.itertext()) + (c.tail or "") for c in kept)
        if naming and rest.strip() and not spells(rest):     # something is left that is not the name
            for line in naming:
                element.remove(line)
        else:
            parents[element].remove(element)
        removed += 1
    if not removed:
        return text, 0
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    return ET.tostring(root, encoding="unicode"), removed


def png_without_broken_chunks(data: bytes) -> bytes:
    """A PNG with any damaged *ancillary* chunk dropped, so the image itself can be read.

    `IRL.4_1`'s arms carry a colour profile whose checksum is wrong, and Pillow refuses the
    whole file for it although every pixel is intact. The PNG spec lets a decoder skip an
    ancillary chunk it cannot trust - those are the ones named with a lowercase first letter,
    and none of them holds image data - so only those are dropped. A damaged critical chunk is
    kept, and the file still fails loudly rather than rendering half an image.
    """
    signature = b"\x89PNG\r\n\x1a\n"
    if not data.startswith(signature):
        return data
    out, at = [signature], len(signature)
    while at + 12 <= len(data):
        length = int.from_bytes(data[at:at + 4], "big")
        end = at + 12 + length
        if end > len(data):
            break
        kind, crc = data[at + 4:at + 8], data[end - 4:end]
        intact = zlib.crc32(data[at + 4:end - 4]).to_bytes(4, "big") == crc
        if intact or not kind[:1].islower():
            out.append(data[at:end])
        at = end
    out.append(data[at:])
    return b"".join(out)


def draw_keyline(image, width: int, colour: str):
    """Draw a keyline just inside the edge of the flag's *opaque shape*, not its canvas.

    Following the shape rather than drawing a rectangle is what keeps a non-rectangular flag
    right: Nepal's double pennant and Ohio's swallowtail get an outline that traces them,
    where a rectangle would box in the transparent corners.

    Drawn inside rather than around, so the pinned height is exactly what it was - a border
    added outside would make every flag four pixels taller than every emblem.

    The alpha is padded with transparency before it is eroded. Without that the canvas edge
    does not count as an edge at all - a minimum filter extends the border pixels outward -
    and a plain rectangular flag, opaque to its very edge, would receive no keyline anywhere,
    which is precisely the case this exists for.
    """
    from PIL import Image, ImageChops, ImageFilter, ImageOps

    if width <= 0:
        return image
    alpha = image.getchannel("A")
    padded = ImageOps.expand(alpha, border=width, fill=0)
    eroded = padded.filter(ImageFilter.MinFilter(2 * width + 1))
    eroded = eroded.crop((width, width, width + alpha.width, width + alpha.height))
    # The band: opaque in the flag, but no longer opaque once eroded - its outer `width` px.
    band = Image.eval(alpha, lambda v: 255 if v >= 128 else 0)
    inner = Image.eval(eroded, lambda v: 255 if v >= 128 else 0)
    band = ImageChops.subtract(band, inner)
    line = Image.new("RGBA", image.size, colour)
    out = image.copy()
    out.paste(line, (0, 0), band)
    return out


def encode(image, spec: AssetSpec = DEFAULT_ASSET_SPEC) -> bytes:
    """One picture's bytes in the run's format, losslessly: the pixels decoded back are the pixels given.

    PNG is written by Pillow, then recompressed by oxipng, which also takes an exact palette wherever the picture has
    at most 256 colours; WebP is lossless at ``spec.webp_method``, alpha included (checked over every shipped picture
    on 2026-11-14).
    """
    buffer = io.BytesIO()
    if spec.format == "png":
        import oxipng

        image.save(buffer, format="PNG")
        return oxipng.optimize_from_memory(buffer.getvalue(), level=spec.oxipng_level,
                                           strip=oxipng.StripChunks.safe())
    if spec.format == "webp":
        image.save(buffer, format="WEBP", lossless=True, quality=100, method=spec.webp_method, exact=True)
        return buffer.getvalue()
    raise AssetProblem(f"{spec.format!r} is not a picture format this project writes")


def overlay_of(unmasked, masked, grow_px: int | None = None):
    """The masked picture's painted pixels and a margin round them, transparent elsewhere - or None where no overlay
    draws it.

    Stacked over ``unmasked`` an overlay must draw ``masked`` exactly, and it can only where every pixel the paint
    changed is opaque in the masked picture: a pixel the paint left partly transparent, over lettering the twin still
    holds, would let the lettering through. Such a picture keeps its whole masked copy.

    **The overlay reaches ``grow_px`` (`MASK_OVERLAY_GROW_PX`) beyond the paint** wherever the masked picture is opaque
    there (without it AnkiDroid showed Liberia's arms with `LIBERIA` as ghost outlines). A phone draws the picture
    2-4x its size and smooths the twin and the overlay each on its own, so an overlay holding only the changed pixels -
    letter-shaped where the paint matched the scroll - turns partly transparent along its own edge, over the letters'
    edge in the twin. Grown, the smoothing at its edge mixes pixels the twin and the overlay share, and the stack still
    draws the masked picture exactly: a grown pixel is opaque and the same in both. Only opaque pixels are grown into, as
    a partly transparent one stacked over its own copy would darken.
    """
    import numpy as np
    from PIL import Image

    grow = MASK_OVERLAY_GROW_PX if grow_px is None else grow_px
    before = np.asarray(unmasked.convert("RGBA"))
    after = np.asarray(masked.convert("RGBA"))
    if before.shape != after.shape:
        return None
    changed = np.any(before != after, axis=2)
    if not changed.any() or (after[changed][:, 3] != 255).any():
        return None
    reach = changed.copy()
    for _ in range(grow):   # a square step per pixel: the reach is a box, as wide as a smoothing kernel's
        step = reach.copy()
        step[1:, :] |= reach[:-1, :]
        step[:-1, :] |= reach[1:, :]
        step[:, 1:] |= reach[:, :-1]
        step[:, :-1] |= reach[:, 1:]
        step[1:, 1:] |= reach[:-1, :-1]
        step[:-1, :-1] |= reach[1:, 1:]
        step[1:, :-1] |= reach[:-1, 1:]
        step[:-1, 1:] |= reach[1:, :-1]
        reach = step
    keep = changed | (reach & (after[:, :, 3] == 255))
    layer = np.zeros_like(after)
    layer[keep] = after[keep]
    return Image.fromarray(layer, "RGBA")


def stacked(unmasked, overlay):
    """What a card draws from a twin and its overlay, one over the other: the masked picture."""
    from PIL import Image

    return Image.alpha_composite(unmasked.convert("RGBA"), overlay.convert("RGBA"))


def prepare(source: Path, target: Path, spec: AssetSpec = DEFAULT_ASSET_SPEC,
            keyline: bool = False, redact=(), masks=(), unmasked_target: Path | None = None,
            overlay_target: Path | None = None) -> dict:
    """Normalise one asset into the deck's form. Returns what it measured.

    ``masks`` are `textmask` quads painted out after resizing and before the keyline, so the
    line is drawn over the paint rather than under it.

    ``unmasked_target`` asks for the twin the *answer* side shows: the same picture with
    neither the paint nor the `<text>` removal, and every other normalisation kept - the
    pinned height, RGBA, the keyline - because the consistent-set argument is about how the
    deck looks, not about what the card tests.

    **It is written only where the two pictures differ.** A file with no painted box and no
    removed element renders identically twice, so a copy of it would be 348 MB of duplicate
    across a world deck's 3,789 assets and nothing a learner could see - against 362 files
    and 30 MB for the ones where something really was taken out. `prepare` is the one place that
    knows: it is handed the masks and :func:`redact_text` counts what it took out. The
    returned ``unmasked`` says what it decided, so a caller can fill the note field - and
    can trust the answer on a cache hit, because every input to the decision is already in
    the masked file's fingerprint.

    ``overlay_target`` asks for the masked picture as an overlay on the twin instead of a whole copy
    (:func:`overlay_of`): where the picture differs and the stack draws it exactly, the twin and the
    overlay are written and ``target`` is not, and the returned ``overlay`` says so; otherwise the
    masked picture is written to ``target`` as before. The overlay is drawn over the twin
    ``unmasked_target`` names, or over one already written by an earlier call with the same
    source, spec and keyline, which is how a mask edit leaves a cached twin alone.

    **One decode, not two.** The branch point is after the resize and before the paint, so
    both pictures come from the same decoded image. The exception is an SVG whose text was
    redacted: that happens before any pixel exists, so those files genuinely rasterise
    twice. There are four of them in a deck - ten SVGs in the store carry a `<text>` naming
    their region, but for six of those an earlier layer already fills the region's role with
    a raster, and a raster is never redacted.
    """
    extension = source.suffix.lower().lstrip(".")
    if extension not in RASTER_EXTENSIONS:
        raise AssetProblem(
            f"{source.name}: {extension!r} is not an image format this project reads"
        )
    from PIL import Image

    plain_bytes = None          # the SVG as published, where redaction changed it
    if extension == SVG_EXTENSION:
        base, text, removed = svg_variants(source, redact)
        opened = io.BytesIO(render_svg(text, spec.height_px, source.name))
        # The published render is the twin, and the overlay is drawn against the twin: it is needed
        # whenever either is asked for, also where a cached twin is reused and only the overlay is
        # written. Drawn against the redacted render instead, the overlay would hold only the mask paint and,
        # stacked over the cached published twin, let the removed `<text>` show (AR-U, EG-BH and SYR.5_1
        # showed their names that way).
        if removed and (unmasked_target is not None or overlay_target is not None):
            plain_bytes = render_svg(base, spec.height_px, source.name)
    elif extension == "png":
        removed = 0
        opened = io.BytesIO(png_without_broken_chunks(Path(source).read_bytes()))
    else:
        removed = 0
        opened = source

    def normalise(image):
        if image.mode != spec.mode:
            image = image.convert(spec.mode)
        height = spec.height_px
        if image.height > height or (spec.upscale and image.height < height):
            width = max(1, round(image.width * height / image.height))
            image = image.resize((width, height), Image.LANCZOS)
        return image

    def finish(image):
        # After resizing, so the line is the specified width in the pixels the card shows
        # rather than a wider line shrunk to a hairline or a thinner one blurred.
        if keyline:
            image = draw_keyline(image.convert("RGBA"), spec.flag_border_px,
                                 spec.flag_border_colour)
        return image

    def save(image, path: Path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(encode(image, spec))

    differs = bool(masks) or bool(removed)
    twin = None
    with Image.open(opened) as image:
        original = image.size
        resized = normalise(image)
        if (unmasked_target is not None or overlay_target is not None) and differs:
            # Copied inside the `with`: normalising may hand back the opened image itself, and
            # Pillow reads the pixels only when they are used.
            if plain_bytes is None:
                twin = finish(resized).copy()
            else:
                with Image.open(io.BytesIO(plain_bytes)) as vector:
                    twin = finish(normalise(vector)).copy()
            if unmasked_target is not None:
                save(twin, unmasked_target)
        if masks:
            from . import textmask

            resized = textmask.paint(resized.convert("RGBA"), masks)
        final = finish(resized)
        layer = overlay_of(twin, final) if overlay_target is not None and twin is not None else None
        if layer is not None:
            save(layer, overlay_target)
        else:
            save(final, target)
        return {"width": final.width, "height": final.height,
                "source_width": original[0], "source_height": original[1],
                # Whether this asset's picture was changed at all, and so whether the twin
                # exists. Recorded in the cache index, which is how a warm run knows.
                "unmasked": differs,
                # Whether the masked picture was written as an overlay on the twin, not a copy.
                "overlay": layer is not None}


def load_attribution(assets_dir: Path) -> dict[str, dict[str, str]]:
    """The attribution table, by filename. Missing file means an empty table."""
    path = Path(assets_dir) / ATTRIBUTION_FILE
    if not path.exists():
        return {}
    header, rows = read_table(path)
    if not header or "file" not in header:
        return {}
    at = header.index("file")
    table = {}
    for cells in rows:
        if len(cells) > at and cells[at].strip():
            table[cells[at].strip()] = {
                name: (cells[i].strip() if i < len(cells) else "")
                for i, name in enumerate(header)
            }
    return table


# The licences replaced under the ruling that no unfree picture ships (2026-10-20 by Jens Nordmark
# (@nordmarj)), folded to lower case: fair use, a government site
# that states none, and German Wikipedia's `PD-Amtliches Werk` (German law, not the source's).
UNFREE_LICENCES = frozenset({"fair use", "no licence stated", "pd-amtliches werk"})


def attribution_for(table: dict, asset_path: Path) -> str:
    """The `source` line recorded for an asset - its URL and any credit - or a refusal.

    `source` is the licence trail and the note schema says to populate it always, so an
    asset nobody has recorded a source for must not reach a deck. The check is here rather
    than at import time because an asset can also arrive by hand.
    """
    row = table.get(asset_path.name)
    if row is None:
        raise AssetProblem(
            f"{asset_path.name}: no row in {ATTRIBUTION_FILE}. Every asset needs one - "
            "it is the licence trail, and an image without it cannot be shipped."
        )
    # No unfree picture ships (ruled 2026-10-20 by Jens Nordmark (@nordmarj)): a row whose licence
    # is one the ruling replaces stops the build, whatever layer it is in. Such a file may stay
    # staged where an earlier layer fills its role, since only the file a card uses reaches here.
    licence = (row.get("licence") or "").strip()
    if licence.lower() in UNFREE_LICENCES:
        raise AssetProblem(
            f"{asset_path.name}: its licence is `{licence}`, and no unfree picture ships "
            "(ruled 2026-10-20): replace it with a free file, a public-domain basis or a redraw.")
    # The government and reconstructed layers carry rules of their own on the row: a page
    # snapshot, no fair use, no social media, and a recipe for anything this project composed.
    from .government import row_problems

    problems = row_problems(Path(asset_path).parent.name, row)
    if problems:
        raise AssetProblem(f"{asset_path.name}: " + "; ".join(problems))
    # A FOTW picture's terms ask that the author and the site be quoted wherever it is used, so its
    # credit travels into the note's `source` with the URL (ruled 2026-10-19 by Jens Nordmark (@nordmarj)).
    from . import fotw

    if fotw.is_image_layer(Path(asset_path).parent):
        return fotw.source_line(row)
    return source_line(row)


# How a non-FOTW picture's credit is written after its URL in the note's `source`.
CREDIT_FORMAT = "{source} (credit: {credit})"


def source_line(row: dict) -> str:
    """What a picture outside the FOTW layer puts in a note's `source`: its URL, and its row's
    `credit` where the row has one (ruled 2026-10-23 by Jens Nordmark (@nordmarj)).

    A designer who released a flag on condition of credit (Guam's village flags, "Designed by Gerard
    V. Aflague") and a CC BY or CC BY-SA author are credited wherever the picture is used, and `source`
    is the licence trail that travels with the note. The credit is written as the row has it, on one
    line, after the URL in FOTW's shape (:func:`src.fotw.source_line`); `source` is HTML (its entries
    are joined with `<br>`), so `&`, `<` and `>` in it are escaped. A row with no credit gives its URL
    alone, byte for byte as before.
    """
    source = row.get("source", "")
    credit = " ".join(str(row.get("credit", "") or "").split())
    if not credit:
        return source
    credit = html.escape(credit, quote=False)
    if not source:
        return f"(credit: {credit})"
    return CREDIT_FORMAT.format(source=source, credit=credit)


def licence_label(licence: str) -> str:
    """A row's licence as a card names it: the licence, never the reasoning a row gives after a colon or a
    bracket (`Public domain in Nigeria: Copyright Act 2022 s. 3(c) ...` is `Public domain in Nigeria`)."""
    text = " ".join(str(licence or "").split())
    for stop in (":", " ("):
        text = text.split(stop)[0]
    return text.strip()


def cut_out(row: dict) -> str:
    """What this project cut the picture out of, or ``""`` where nothing was cut or the credit already says it.

    The recipe names it: a page of a document, or what its box is a box of (`189,81,411,293 of the 600x360 flag`)."""
    from . import government

    recipe = government.parse_recipe(row.get("note", ""))
    if recipe.get("kind") != government.CROPPED or "by World in Flashcards" in row.get("credit", ""):
        return ""
    whole = re.search(r" of the \S+ (flag|page)\b", recipe.get("box", ""))
    if recipe.get("page") or whole and whole[1] == "page":
        return "cut out of a page of the document"
    return f"cut out of the {whole[1] if whole else 'original'}"


def with_terms(line: str, row: dict, keyline: bool, masked: bool) -> str:
    """A non-FOTW picture's `source` line with its licence named and our changes to it stated.

    A CC BY or CC BY-SA licence asks for its name beside the credit and for any change to be indicated
    (the 4.0 legal code's s. 3(a)(1)(A)(iii) and (B)); every row names its licence, so every picture shows
    it, whatever it is. The changes are this project's own: a picture cut out of another (:func:`cut_out`),
    the grey keyline every newly sourced flag gets, and the card's name painted out of the question's copy. A
    FOTW picture keeps its own line (:func:`src.fotw.source_line`): FOTW's terms are the deck description's, and
    its keyline and masks were ruled presentation, not alteration (2026-10-19 by Jens Nordmark (@nordmarj))."""
    terms = [t for t in (licence_label(row.get("licence", "")),) if t]
    cut = cut_out(row)
    changes = [c for c, on in ((cut, cut), ("keyline added", keyline), ("name masked on the question", masked)) if on]
    if changes:
        terms.append("changes: " + ", ".join(changes))
    if not terms:
        return line
    return f"{line} [{html.escape('; '.join(terms), quote=False)}]"


def from_fotw(asset_path: Path) -> bool:
    """Is this asset a FOTW picture, whose terms put FOTW's copyright text in the deck?"""
    from . import fotw

    return fotw.is_image_layer(Path(asset_path).parent)


def wants_keyline(table: dict, asset_path: Path, role: str) -> bool:
    """Should this asset be drawn with a keyline?

    Only a flag, and only one whose attribution row does not exempt it. The flags imported from
    `geosiwk` are exempt, as that deck already prepared them for a card - except those whose white
    or near-white edge vanishes on a white card (ruled 2026-11-19 by Jens Nordmark (@nordmarj): 571
    of the 1,080, their rows set to `yes`). Every other flag - fetched from Commons, or found
    by hand - gets one unless somebody marks it otherwise.
    """
    if role != FLAG:
        return False
    row = table.get(asset_path.name) or {}
    return row.get(KEYLINE_COLUMN, "").strip().lower() != NO_KEYLINE


def deck_basename(code: str, role: str, ordinal: int, full: bool = False, overlay: bool = False,
                  spec: AssetSpec = DEFAULT_ASSET_SPEC) -> str:
    """What the note references, in the run's format (``spec.format``), whatever the source format was.

    ``full`` names the unmasked twin the answer side shows - ``FIN-f1u.png``; ``overlay`` the
    masked picture's overlay stacked over it - ``FIN-f1o.png``.
    """
    return basename_for(code, role, ordinal, full, overlay, ext=spec.format)


@dataclass(frozen=True)
class Prepared:
    """One asset through the cache: the picture a card asks with, and its twin if any.

    ``basename`` is the masked picture's own name, ``FIN-f1.png``. **Where the masked picture is an
    overlay** (``overlay_basename``), that file does not exist: the question stacks the overlay over the
    twin, :attr:`shown`, and :meth:`question_image` composes it for a tool that reads the picture.
    """

    basename: str
    path: Path
    unmasked_basename: str | None
    unmasked_path: Path | None
    rendered: bool                 # something was actually drawn this run
    stats: dict
    overlay_basename: str | None = None
    overlay_path: Path | None = None

    @property
    def shown(self) -> tuple[str, ...]:
        """What the question's field draws, bottom first: the twin and its overlay, or the one picture."""
        if self.overlay_basename:
            return (self.unmasked_basename, self.overlay_basename)
        return (self.basename,)

    @property
    def files(self) -> tuple[Path, ...]:
        """Every file the note references: the question's pictures, and the twin the answer shows."""
        if self.overlay_path:
            return (self.unmasked_path, self.overlay_path)
        return (self.path,) + ((self.unmasked_path,) if self.unmasked_path else ())

    def question_image(self):
        """The picture the question shows, as one RGBA image."""
        return question_image(self.files[:2] if self.overlay_path else (self.path,))


def question_image(paths):
    """``(picture,)`` or ``(twin, overlay)`` -> the picture a card shows, as one RGBA image."""
    from PIL import Image

    with Image.open(paths[0]) as bottom:
        image = bottom.convert("RGBA")
    if len(paths) > 1:
        with Image.open(paths[1]) as top:
            image = stacked(image, top)
    return image


def question_files(media_dir: Path, code: str, role: str, ordinal: int) -> tuple[Path, ...]:
    """The rendered files a card's question draws for one slot, in either format: the masked picture, or the twin and
    its overlay. Empty where nothing is rendered."""
    for ext in PICTURE_EXTENSIONS:
        overlay = Path(media_dir) / basename_for(code, role, ordinal, overlay=True, ext=ext)
        twin = Path(media_dir) / basename_for(code, role, ordinal, full=True, ext=ext)
        if overlay.exists() and twin.exists():
            return (twin, overlay)
        plain = Path(media_dir) / basename_for(code, role, ordinal, ext=ext)
        if plain.exists():
            return (plain,)
    return ()


def prepare_cached(cache, code, source: Path, role: str, ordinal: int,
                   spec: AssetSpec = DEFAULT_ASSET_SPEC, keyline: bool = False,
                   redact=(), masks=()) -> Prepared:
    """Every render of one asset, through the media cache. The one place that decides.

    Two fingerprints. The masked picture's - its copy or its overlay - counts the masks and the
    redaction; **the twin's counts neither**, because it does not depend on them - so editing a mask
    box re-renders the overlay (or copy) alone and leaves its twin where it is. That is the same
    argument that keeps a map constant out of the asset key, one level down.

    Whether a twin exists, and whether the masked picture is an overlay on it, is recorded in the
    entry's stats, and can be trusted on a cache hit because every input to the decision - the source
    bytes, the spec, the keyline, the masks, the redaction names - is in that entry's fingerprint.
    """
    value = code.value if hasattr(code, "value") else str(code)
    name = deck_basename(value, role, ordinal, spec=spec)
    twin = deck_basename(value, role, ordinal, full=True, spec=spec)
    over = deck_basename(value, role, ordinal, overlay=True, spec=spec)
    fingerprint = source_fingerprint(source, spec, keyline, redact, masks)
    twin_fingerprint = source_fingerprint(source, spec, keyline)
    twin_fresh = cache.is_fresh(twin, code, twin_fingerprint)

    def made(stats: dict, rendered: bool) -> Prepared:
        differs, overlay = stats.get("unmasked"), stats.get("overlay")
        return Prepared(basename=name, path=cache.path(name),
                        unmasked_basename=twin if differs else None,
                        unmasked_path=cache.path(twin) if differs else None,
                        rendered=rendered, stats=dict(stats),
                        overlay_basename=over if overlay else None,
                        overlay_path=cache.path(over) if overlay else None)

    if twin_fresh and cache.is_fresh(over, code, fingerprint):
        return made(cache.stats(over), False)
    if cache.is_fresh(name, code, fingerprint):
        stats = cache.stats(name)
        if "unmasked" in stats and (not stats["unmasked"] or twin_fresh):
            return made(stats, False)

    stats = prepare(source, cache.path(name), spec, keyline, redact, masks,
                    unmasked_target=None if twin_fresh else cache.path(twin),
                    overlay_target=cache.path(over) if spec.mask_overlays else None)
    cache.record(over if stats["overlay"] else name, code, stats, fingerprint)
    if stats["unmasked"] and not twin_fresh:
        cache.record(twin, code, {k: v for k, v in stats.items() if k not in ("unmasked", "overlay")},
                     twin_fingerprint)
    return made(stats, True)
