"""Which Commons file each imported flag and emblem actually is - decided by looking at it.

The 2,004 files imported from geosiwk carry the source URL that deck recorded for the note,
assigned to image slots in order. That assignment was measured as *count*-consistent and never
checked image by image, and it is wrong in a recognisable way: Albania's, Poland's and India's
emblem slots cite a **naval ensign** while the image is the coat of arms, Curacao's flag cites
Aruba's, Perak's and Perlis's arms both cite Penang's. The images were right; the URLs had been
dealt to the wrong slots. `source` is the licence trail, so a wrong one is the defect that
matters most when a deck is shared.

So each image is compared, as a picture, with every file that could be its source:

- every URL recorded for the **same region** - a URL dealt to the wrong slot is still one of
  the region's own;
- the files Wikidata names for the region's flag or arms, and the one Wikipedia's infobox shows.

A small render of each candidate is compared with the image. The recorded URL is **confirmed**
when it is the best match, **corrected** only when another candidate matches clearly better and
well, and otherwise the row is left alone and listed - an unclear picture never moves a URL.

The distance is deliberately blunt (a 24x24 colour thumbnail on white, plus an aspect-ratio
term), because the choice is among one region's candidates - a coat of arms against a naval
ensign, not two county flags - and it only has to rank them. The geosiwk files also carry bars
over the region's name, which cost every candidate the same.
"""

from __future__ import annotations

import collections
import io
import math
import re
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlparse
from . import safewrite

SIZE = 24
ASPECT_WEIGHT = 40.0       # distance units per unit of |log aspect ratio|
MATCH_AT = 30.0            # a candidate this close is the same picture
CLEARLY_BETTER = 0.6       # a correction's distance must be this fraction of the recorded one's
GAP = 5.0                  # ...and this much smaller: two files of one design differ by less
IDENTICAL_AT = 5.0         # below this a candidate is the same file in all but name
PAUSE_SECONDS = 1.0
THUMB_WIDTH = 120

CONFIRMED = "confirmed"
CORRECTED = "corrected"
UNCLEAR = "unclear"
FOUND = "found"                         # no usable URL was recorded; one candidate matches
NO_SOURCE_FILE = "recorded source not fetchable"
NO_URL = "no source recorded"
VERDICTS = (CONFIRMED, CORRECTED, FOUND, UNCLEAR, NO_SOURCE_FILE, NO_URL)

COMMONS_API = "https://commons.wikimedia.org/w/api.php"


def filename_of(url: str) -> tuple[str, str]:
    """``(wiki host, normalised filename)`` from any of the URL shapes the import recorded."""
    from .infobox import normalise

    text = unquote(str(url or "")).strip()
    host = urlparse(text).netloc.replace(".m.", ".")
    m = re.search(r"File:([^?#]+)", text)
    if m:
        # Two recorded shapes the import let through: a trailing ` -` (`Flag of Hawaii.svg-`)
        # and a second URL run straight on (`Emblem of Qatar (2022-present).svghttps://...`).
        name = re.split(r"https?://", m.group(1))[0]
        return host, normalise(re.sub(r"[\s-]+$", "", name))
    if "upload.wikimedia.org" in text:
        parts = urlparse(text).path.split("/")
        name = parts[-2] if "/thumb/" in text else parts[-1]
        return host, normalise(name)
    # Another wiki's file page writes its own name for the File namespace (`/wiki/Αρχείο:X.png`,
    # `/wiki/Fichier:X.svg`); `normalise` drops a namespace it knows, and a page that is not a
    # file page keeps its colon-free title and is no filename at all.
    m = re.search(r"/wiki/([^?#]+)", text)
    if m and ":" in m.group(1):
        name = normalise(m.group(1))
        if ":" not in name:
            return host, name
    return host, ""


@dataclass(frozen=True)
class Decision:
    file: str               # our asset basename, e.g. "ALB-e1.png"
    verdict: str
    recorded: str           # the filename the import recorded, or ""
    chosen: str             # the filename that matched, or ""
    recorded_distance: float | None = None
    chosen_distance: float | None = None
    runner_up: str = ""


def thumbnail(image, size: int = SIZE):
    """An RGB ``size x size`` array of the picture fitted on white, and its aspect ratio."""
    import numpy as np
    from PIL import Image

    rgba = image.convert("RGBA")
    ratio = rgba.width / max(1, rgba.height)
    canvas = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    canvas.alpha_composite(rgba)
    fitted = canvas.convert("RGB")
    fitted.thumbnail((size, size), Image.LANCZOS)
    square = Image.new("RGB", (size, size), (255, 255, 255))
    square.paste(fitted, ((size - fitted.width) // 2, (size - fitted.height) // 2))
    return np.asarray(square, dtype="float32"), ratio


def distance(a, b) -> float:
    """Mean absolute colour difference, plus a penalty for a different shape."""
    import numpy as np

    (pa, ra), (pb, rb) = a, b
    return float(np.abs(pa - pb).mean()) + ASPECT_WEIGHT * abs(math.log(ra / rb))


def decide(file: str, recorded: str, scores: dict[str, float]) -> Decision:
    """The verdict for one asset, from the distance to each candidate that could be rendered.

    Two files of one design - `Flag of Casanare.svg` and `Flag of Casanare Department.svg` -
    differ by a point or two, so a better score alone never moves a URL: a correction must be
    both a fraction of the recorded distance and :data:`GAP` smaller.
    """
    ranked = sorted(scores.items(), key=lambda kv: kv[1])
    if not recorded or recorded not in scores:
        verdict = NO_URL if not recorded else NO_SOURCE_FILE
        if not ranked:
            return Decision(file, verdict, recorded, "")
        best, second = ranked[0], (ranked[1] if len(ranked) > 1 else ("", math.inf))
        clear = best[1] <= IDENTICAL_AT or second[1] - best[1] >= GAP
        if best[1] <= MATCH_AT and clear:
            return Decision(file, FOUND, recorded, best[0], None, best[1], second[0])
        return Decision(file, verdict, recorded, "", None, best[1], best[0])
    own = scores[recorded]
    others = [(f, s) for f, s in ranked if f != recorded]
    best_other = others[0] if others else ("", math.inf)
    if own <= MATCH_AT and own <= best_other[1] + GAP:
        return Decision(file, CONFIRMED, recorded, recorded, own, own, best_other[0])
    if (best_other[1] <= MATCH_AT and best_other[1] <= CLEARLY_BETTER * own
            and own - best_other[1] >= GAP):
        return Decision(file, CORRECTED, recorded, best_other[0], own, best_other[1],
                        others[1][0] if len(others) > 1 else "")
    return Decision(file, UNCLEAR, recorded, "", own,
                    best_other[1] if others else None, best_other[0])


def region_candidates(table, records, infobox_rows) -> dict[str, set[str]]:
    """``asset basename -> candidate filenames``: the region's recorded URLs, Wikidata, infobox."""
    from pathlib import PurePath

    from .infobox import normalise
    from .media import parse_basename

    by_code: dict[str, set[str]] = collections.defaultdict(set)
    parsed = {}
    for name, row in table.items():
        code, role, _ = parse_basename(PurePath(name).stem + ".png")
        parsed[name] = (code, role)
        _, recorded = filename_of(row.get("source", ""))
        if recorded:
            by_code[code].add(recorded)
    boxes = {(c.code, c.role): c.infobox for c in infobox_rows}
    out = {}
    for name, (code, role) in parsed.items():
        kind = "flag" if role == "flag" else "arms"
        found = set(by_code[code])
        record = records.get(code)
        found |= {normalise(unquote(f)) for f in getattr(record, kind, ()) if f}
        if boxes.get((code, kind)):
            found.add(boxes[(code, kind)])
        out[name] = found
    return out


def thumbnails(filenames, directory: Path, session, hosts=None, log=print) -> dict[str, Path]:
    """Fetch a small render of each file into ``directory`` - Commons first, then its own wiki.

    Asks the API for a thumbnail URL rather than the original: an SVG coat of arms can be a
    megabyte, and a 120px PNG is all the comparison uses. A file Commons does not hold (a local
    upload to one Wikipedia) is asked for on the wiki its URL named. The renders come from Wikimedia's
    file server, at its pace (`commons.FileServer`).
    """
    from .commons import FileServer, _get

    files = FileServer(session)

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    hosts = hosts or {}
    have: dict[str, Path] = {}
    wanted = []
    for name in sorted(set(filenames)):
        path = directory / (re.sub(r"[^\w.\-]", "_", name) + ".png")
        if path.exists() and path.stat().st_size:
            have[name] = path
        else:
            wanted.append(name)
    pending = list(wanted)
    for api_host in ["commons.wikimedia.org"] + sorted({h for h in hosts.values() if h and h != "commons.wikimedia.org"}):
        names = pending if api_host == "commons.wikimedia.org" else \
            [n for n in pending if hosts.get(n) == api_host]
        if not names:
            continue
        api = f"https://{api_host}/w/api.php"
        urls = {}
        for start in range(0, len(names), 50):
            batch = names[start:start + 50]
            r = _get(session, api, params={
                "action": "query", "format": "json", "formatversion": "2", "redirects": "1",
                "prop": "imageinfo", "iiprop": "url", "iiurlwidth": str(THUMB_WIDTH),
                "titles": "|".join("File:" + n for n in batch)})
            query = r.json().get("query", {})
            back = {}
            for hop in query.get("normalized", []) + query.get("redirects", []):
                back[hop["to"]] = back.get(hop["from"], hop["from"])
            for page in query.get("pages", []):
                info = (page.get("imageinfo") or [{}])[0]
                url = info.get("thumburl") or info.get("url")
                if not url:
                    continue
                title = page.get("title", "")
                original = back.get(title, title)
                urls[original.removeprefix("File:").replace("_", " ")] = url
            time.sleep(PAUSE_SECONDS)
        from .infobox import normalise

        urls = {normalise(k): v for k, v in urls.items()}
        for n, name in enumerate(names, start=1):
            url = urls.get(name)
            if not url:
                continue
            try:
                if not files.allowed(url):
                    raise PermissionError(f"robots.txt disallows {url}")
                r = _get(files, url)
            except Exception as exc:          # noqa: BLE001 - one bad file never stops the run
                log(f"  could not fetch {name}: {exc}")
                continue
            path = directory / (re.sub(r"[^\w.\-]", "_", name) + ".png")
            path.write_bytes(r.content)
            have[name] = path
            if n % 50 == 0:
                log(f"  {api_host}: {n}/{len(names)}")
        pending = [n for n in pending if n not in have]
    return have


def open_any(path: Path):
    """A PIL image from a PNG, JPEG, GIF - or an SVG, rendered - or ``None``."""
    from PIL import Image

    from .assets import png_without_broken_chunks, rasterise

    path = Path(path)
    try:
        if path.suffix.lower() == ".svg":
            return Image.open(io.BytesIO(rasterise(path, 96)))
        data = path.read_bytes()
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            data = png_without_broken_chunks(data)
        image = Image.open(io.BytesIO(data))
        image.load()
        if getattr(image, "is_animated", False):
            image.seek(0)
        return image
    except Exception:                          # noqa: BLE001 - an unreadable file is no candidate
        return None


# --- running it over the whole attribution table ---------------------------------------


def local_files(staging: Path, infobox_cache: Path, candidates) -> dict[str, Path]:
    """Candidate files already on disk: the Commons staging folder and the infobox cache."""
    from .infobox import normalise, staged

    found: dict[str, Path] = {}
    for (code, role), name in staged(staging).items():
        suffix = "f1" if role == "flag" else "e1"
        hit = next(Path(staging).glob(f"{code}-{suffix}.*"), None)
        if hit is not None:
            found[normalise(name)] = hit
    wanted = {re.sub(r"[^\w.\-]", "_", n): n for names in candidates for n in names}
    if Path(infobox_cache).exists():
        for path in Path(infobox_cache).iterdir():
            name = wanted.get(path.name)
            if name and name not in found:
                found[name] = path
    return found


def score_all(table, assets_dir: Path, candidates, paths) -> dict[str, dict]:
    """``asset -> {recorded, scores}`` for every asset, rendering each candidate once."""
    cache: dict[str, object] = {}

    def thumb(name):
        if name not in cache:
            image = open_any(paths[name]) if name in paths else None
            cache[name] = thumbnail(image) if image is not None else None
        return cache[name]

    out = {}
    for file, names in sorted(candidates.items()):
        _, recorded = filename_of(table[file].get("source", ""))
        mine = open_any(Path(assets_dir) / file)
        scores = {}
        if mine is not None:
            own = thumbnail(mine)
            scores = {n: distance(own, thumb(n)) for n in sorted(names) if thumb(n) is not None}
        out[file] = {"recorded": recorded, "scores": scores}
    return out


def file_pages(filenames, session, hosts=None) -> dict[str, dict]:
    """``filename -> {page, licence, credit}``: where the file lives, and its terms.

    Commons first; a file Commons does not hold is asked for on the wiki its URL named, which
    is where a local upload - a US state seal on English Wikipedia - lives. ``page`` is the
    file's own description page, so the URL written is the one that states the licence.
    """
    from .commons import CREDIT_FILTER, _clean, _get, credit_of, needs_page, template_credits
    from .infobox import normalise

    hosts = hosts or {}
    out: dict[str, dict] = {}
    reread: set[str] = set()
    pending = sorted(set(filenames))
    for host in ["commons.wikimedia.org"] + sorted({h for h in hosts.values()
                                                    if h and "wikipedia.org" in h}):
        names = [n for n in pending if host == "commons.wikimedia.org" or hosts.get(n) == host]
        for start in range(0, len(names), 50):
            batch = names[start:start + 50]
            r = _get(session, f"https://{host}/w/api.php", params={
                "action": "query", "format": "json", "formatversion": "2", "redirects": "1",
                "prop": "imageinfo", "iiprop": "url|extmetadata",
                "iiextmetadatafilter": "LicenseShortName|" + CREDIT_FILTER,
                "titles": "|".join("File:" + n for n in batch)})
            query = r.json().get("query", {})
            back = {}
            for hop in query.get("normalized", []) + query.get("redirects", []):
                back[hop["to"]] = back.get(hop["from"], hop["from"])
            for page in query.get("pages", []):
                info = (page.get("imageinfo") or [{}])[0]
                if not info.get("descriptionurl"):
                    continue
                title = page.get("title", "")
                name = normalise(back.get(title, title).removeprefix("File:"))
                meta = info.get("extmetadata", {})
                out[name] = {
                    "page": info["descriptionurl"],
                    "licence": _clean(meta.get("LicenseShortName", {}).get("value", "")),
                    "credit": credit_of(meta),
                }
                if needs_page(meta):
                    reread.add(name)
            time.sleep(PAUSE_SECONDS)
        # A file whose page names its author in a template of its own, not where the API reads it,
        # or whose `Artist` is template text.
        uncredited = [n for n in names if out.get(normalise(n), {}).get("licence")
                      and normalise(n) in reread]
        if uncredited:
            for name, credit in template_credits(uncredited, session, f"https://{host}/w/api.php").items():
                if normalise(name) in out:
                    out[normalise(name)]["credit"] = credit
        pending = [n for n in pending if n not in out]
    return out


NOTE_PREFIX = "source checked"
RECORDED_BEFORE = "geosiwk recorded"


def _well_formed(url: str, filename: str) -> bool:
    """Does the URL end in exactly this file's page name - no stray `-`, no second URL?"""
    from .infobox import normalise

    m = re.search(r"File:(.+)$", unquote(str(url or "")))
    return bool(m) and normalise(m.group(1)) == filename and m.group(1) == m.group(1).strip(" -")


def apply(path: Path, decisions, pages, today: str) -> dict[str, int]:
    """Write what was learned into `sources.tsv`, recording what it replaced.

    - **confirmed**: the recorded URL stays; an empty licence and credit are filled from it.
    - **corrected / found**: the URL becomes the matching file's page, its licence and credit
      filled, and the note says what geosiwk had recorded and how the match was made.
    - anything else: nothing moves; the note says the source is unverified and why.

    A licence or credit a person already typed is never overwritten - only empty cells fill.
    """
    import csv

    from .notedata import read_table

    header, rows = read_table(path)
    col = {name: i for i, name in enumerate(header)}
    by_file = {d.file: d for d in decisions}
    counts: collections.Counter = collections.Counter()
    for row in rows:
        row += [""] * (len(header) - len(row))
        d = by_file.get(row[col["file"]])
        if d is None:
            continue
        note = row[col["note"]]
        chosen = pages.get(d.chosen) if d.chosen else None
        # A rerun confirms a URL an earlier run corrected, and rewriting the note then would
        # erase the only record of what geosiwk had cited. That note stays as it is.
        if RECORDED_BEFORE in note and d.verdict == CONFIRMED:
            for field in ("licence", "credit"):
                if chosen and not row[col[field]].strip():
                    row[col[field]] = chosen[field]
            counts["already checked"] += 1
            continue
        if NOTE_PREFIX in note:
            note = note[:note.index(NOTE_PREFIX)].rstrip(" ;")
        if d.verdict in (CONFIRMED, CORRECTED, FOUND) and chosen:
            if d.verdict == CONFIRMED and not _well_formed(row[col["source"]], d.recorded):
                # `Flag_of_Hawaii.svg-`: the right file under a URL that does not resolve.
                row[col["source"]] = chosen["page"]
            if d.verdict != CONFIRMED:
                old = row[col["source"]] or "nothing"
                row[col["source"]] = chosen["page"]
                why = (f"{NOTE_PREFIX} {today} by `geo-deck --check-attribution`: geosiwk recorded "
                       f"{old}; the image matches {d.chosen} (distance {d.chosen_distance:.1f}"
                       + (f", the recorded file {d.recorded_distance:.1f})" if d.recorded_distance is not None else ")"))
            else:
                why = (f"{NOTE_PREFIX} {today} by `geo-deck --check-attribution`: the image matches "
                       f"the recorded file (distance {d.chosen_distance:.1f})")
            for field in ("licence", "credit"):
                if not row[col[field]].strip():
                    row[col[field]] = chosen[field]
            counts[d.verdict] += 1
        else:
            why = (f"{NOTE_PREFIX} {today} by `geo-deck --check-attribution`: source unverified - "
                   f"{d.verdict}" + (f"; nearest candidate {d.runner_up} at {d.chosen_distance:.1f}"
                                     if d.runner_up and d.chosen_distance is not None else ""))
            counts["unverified"] += 1
        row[col["note"]] = f"{note}; {why}" if note else why
    with safewrite.text_file(path, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    return dict(counts)


def one_file_per_region(decisions) -> list[Decision]:
    """Two image slots of one region are two pictures, so they cannot share a source.

    Argentina's first two flag slots both came out nearest to `Flag of Argentina.svg` - the
    second is its sunless civil flag, a few units away because the sun is small. Where a file
    is chosen for several slots of a region, the closest keeps it; the others are left
    unverified rather than handed a source that is not theirs.
    """
    from pathlib import PurePath

    from .media import parse_basename

    claims: dict[tuple[str, str], list[Decision]] = collections.defaultdict(list)
    for d in decisions:
        if d.chosen:
            code = parse_basename(PurePath(d.file).stem + ".png")[0]
            claims[(code, d.chosen)].append(d)
    demote = set()
    for group in claims.values():
        if len(group) > 1:
            keep = min(group, key=lambda d: (d.chosen_distance, d.verdict != CONFIRMED))
            demote |= {d.file for d in group if d is not keep}
    out = []
    for d in decisions:
        if d.file in demote:
            verdict = UNCLEAR if d.recorded else NO_URL
            out.append(Decision(d.file, verdict, d.recorded, "", d.recorded_distance,
                                d.chosen_distance, d.chosen))
        else:
            out.append(d)
    return out
