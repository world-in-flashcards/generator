"""geoBoundaries CGAZ (Comprehensive Global Administrative Zones): a pinned comparison source.

CGAZ is geoBoundaries' global composite of ADM0, ADM1 and ADM2. It differs from the per-country
gbOpen files ``boundaries.GEOBOUNDARIES_FILE`` reads in two ways that matter here, both measured
2026-09-26:

- **Level 0 is the US Department of State's**, not geoBoundaries' own ADM0: the builder
  (wmgeolab/geoBoundaryBot, ``geoBoundaryBuilder/archive/cgazBuild.py``) reads
  ``usDoSLSIB_Mar2020.geojson`` - the Large Scale International Boundaries of March 2020 - merges
  every dependency but Greenland into its sovereign (198 ``ADM0`` rows, named as the State
  Department names them - ``Burma``, ``Korea, South``; no Puerto Rico, Hong Kong or Svalbard
  row), and lifts each area LSIB marks ``(disp)`` into a
  row of its own with ``shapeType`` = ``DISP`` (20 of them: Western Sahara, the West Bank, Gaza,
  the Falklands, Aksai Chin, Siachen, Abyei...). Their ``shapeGroup`` is a number (111-129), not
  an ISO code, except Western Sahara's ``ESH``.
- **Levels 1 and 2 are gbOpen, simplified (the builder asks for 10% of the vertices) and clipped
  to that level 0**, then gap-filled. They carry no ``shapeISO`` column, but ``shapeID`` is gbOpen's
  own: 195 of 195 ADM1 units in eight countries matched the per-country files on disk (commit
  9469f09) by ``shapeID``, so a CGAZ unit reaches its ISO 3166-2 code through that file. A
  disputed area appears in all three layers as the same ``DISP`` row, cutting a hole in the
  country's own units.
- **It is not uniformly coarser than gbOpen.** ADM0 is LSIB at its own resolution: coasts at a
  median 220-280 m between vertices against gbOpen's 10-60 m (Monaco 53 m against 10 m, the
  Vatican 36 m against 4 m), while land borders are often denser than gbOpen's (Moldova 72 m
  against 847 m, Somalia 302 m against 1,220 m).

So it is a second opinion on outlines and on one consistent rule for disputed ground, never a
subdivision source. No reader: the files sit in ``data/`` exactly as published, for one-off
comparisons. The layers declare an undefined geographic CRS on the WGS84
ellipsoid with latitude-first axis order; the coordinates are longitude first, so read them as
EPSG:4326 in x=lon order (``set_crs(4326, allow_override=True)``).

The files are Git LFS objects in wmgeolab/geoBoundaries. ``main`` rewrites them with every
nightly build (same sizes, different bytes), so the pin is the **commit that last changed
them** and each file's LFS SHA-256, fetched from GitHub's LFS media URL at that commit.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from . import datasets

DEST = datasets.path("boundaries/geoboundaries/CGAZ")
REPOSITORY = "wmgeolab/geoBoundaries"
# The last commit on `main` to touch releaseData/CGAZ/ (gB Core Data Update 2024-04-20 06:23),
# checked 2026-09-26; `main` itself was at 5c25134 (2026-04-15) with these same LFS objects.
COMMIT = "4004e96433a2bdc54cac2b88d7d2e694c89cb818"
COMMIT_DATE = "2024-04-20"
MEDIA_URL = "https://media.githubusercontent.com/media/{repo}/{commit}/releaseData/CGAZ/{name}"
LICENCE = "CC BY 4.0"
ATTRIBUTION = ("geoBoundaries CGAZ, https://www.geoboundaries.org/ - Runfola et al. (2020), PLoS ONE "
               "15(4): e0231866; international boundaries from the US Department of State's LSIB")
# name -> (bytes, sha256), as the LFS pointers at COMMIT state them and the download reproduced.
FILES = {
    "geoBoundariesCGAZ_ADM0.gpkg": (162_144_256, "6bdeb27072cf3759edfe9d31e037ebaf2481d9e0fa5ad18c1036346e42b4c41a"),
    "geoBoundariesCGAZ_ADM1.gpkg": (144_470_016, "d2f2f7854e887c99a23f2ad1c9e7627c05db15ecc4d9f94972c0d193d255a63d"),
    "geoBoundariesCGAZ_ADM2.gpkg": (240_824_320, "6bc948cdd84575b733573d7983cf2503e1c71d66d2434db04502ae5fba60eec1"),
}
LAYERS = {"geoBoundariesCGAZ_ADM0.gpkg": "globalADM0",
          "geoBoundariesCGAZ_ADM1.gpkg": "globalADM1",
          "geoBoundariesCGAZ_ADM2.gpkg": "globalADM2"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify(dest: Path = DEST) -> list[str]:
    """Every pinned file that is missing or differs from its pin; empty when the mirror is exact."""
    problems = []
    for name, (size, digest) in FILES.items():
        p = Path(dest) / name
        if not p.exists():
            problems.append(f"{name}: missing")
        elif p.stat().st_size != size or sha256(p) != digest:
            problems.append(f"{name}: not the pinned file")
    return problems


def pull(dest: Path = DEST, session=None) -> None:
    """Download each pinned file that is missing or wrong, refusing any whose hash is not the pin."""
    import requests

    from .wikidata import USER_AGENT

    session = session or requests.Session()
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    for name, (size, digest) in FILES.items():
        target = dest / name
        if target.exists() and target.stat().st_size == size and sha256(target) == digest:
            continue
        url = MEDIA_URL.format(repo=REPOSITORY, commit=COMMIT, name=name)
        partial = target.with_suffix(target.suffix + ".part")
        with session.get(url, headers={"User-Agent": USER_AGENT}, stream=True, timeout=600) as response:
            response.raise_for_status()
            with open(partial, "wb") as handle:
                for chunk in response.iter_content(1 << 20):
                    handle.write(chunk)
        if partial.stat().st_size != size or sha256(partial) != digest:
            raise RuntimeError(f"{name}: downloaded bytes are not the pinned object - {url}")
        partial.replace(target)


if __name__ == "__main__":
    import sys

    if "--pull" in sys.argv:
        pull()
    bad = verify()
    print("\n".join(bad) if bad else f"CGAZ at {COMMIT[:7]}: all {len(FILES)} files match their pins")
    sys.exit(1 if bad else 0)
