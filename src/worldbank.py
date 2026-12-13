"""The World Bank Official Boundaries (WB GAD): a sixth boundary source, for comparison only.

The boundaries the World Bank itself draws its maps with - admin 0, 1 and 2, plus the areas it
declines to assign to anyone, the **Non-Determined Legal Status Areas** (NDLSA): Aksai Chin, the two
halves of Jammu and Kashmir, Arunachal Pradesh, Western Sahara, the Golan, Abyei, the Falklands and
twenty more. That last layer is why it is worth a mirror: it is an institution's published position
on exactly the disputes the cards have to take a position on, drawn as polygons rather than described in prose.

**The release, mirrored and pinned.** Dataset 0038272 on the World Bank Data Catalog, version 3,
published 2026-09-10 (the catalogue's version label is "june26 updates"; the maintenance log inside
it is the GAD v2 log of 2026-07-10). It is offered as Shapefile, GeoJSON and GeoPackage folders with
the same six files each; the **GeoPackage** set is mirrored, with the catalogue's side files, exactly
as published. :data:`FILES` pins every file by size and SHA-256, as ``codab.EDITION`` and
``overture.RELEASE`` pin theirs, because a later version can renumber a unit.

The current version carries **no boundary-line layer**, although the catalogue's description still
mentions one "in the shapefile folder": the folder holds polygons only. The line files the dataset
offered before version 3 (international borders, and disputed borders styled by World Bank drawing
rule - "Line of Control", "Lease limit") are still served under the dataset's resource history, and
are mirrored under ``history/`` as :data:`HISTORY_FILES`, pinned the same way. They are a different
edition and must never be joined with the version-3 polygons as if they were one.

**Codes are the World Bank's own, not ISO 3166-2.** Admin 0 carries ``ISO_A3`` and the Bank's
``WB_A3`` (``ROM`` for Romania, ``DRC``, ``TMP``, ``WBG`` for Palestine, ``FRA`` on the five
overseas departments, which ``ISO_A3`` keys as ``REU``, ``GUF``...); admin 1
carries ``ADM1CD_c``, a SALB-style ``<ISO3><nnn>`` code (``UKR001`` is Crimea). The additional-columns
table the data dictionary promises HASC and P-codes in holds only the SALB code and its temporary
twin in this version. So a World Bank unit reaches a deck code only through geometry, exactly as a
COD-AB unit does, or through a table written per unit: since 2026-10-20 (ruled by Jens Nordmark
(@nordmarj)) Angola's cards are drawn from it (`wb` in `subdivision_sources.toml`), each `ADM1CD_c` given its
deck code in `boundaries.WORLDBANK_CODES`. Everywhere else it feeds a comparison, never a card.

**Licence**: "Creative Commons Attribution 4.0", as the catalogue states it for the dataset and for
each resource.

    uv run python -m src.worldbank --pull      # mirror the pinned version into data/boundaries/worldbank/
    uv run python -m src.worldbank --check     # sizes and SHA-256 of what is on disk
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
from . import judgements as _judgements
from . import datasets

DEST = datasets.path("boundaries/worldbank")
DATASET = "0038272"
CATALOGUE = "https://datacatalog.worldbank.org/search/dataset/0038272/world-bank-official-boundaries"
VERSION = 3
EDITION = "2026-09-10"          # the catalogue's last_updated for version 3 and every file's Last-Modified
LICENCE = "CC BY 4.0"           # the catalogue: "Creative Commons Attribution 4.0"
ATTRIBUTION = (f"World Bank Official Boundaries (version {VERSION}, {EDITION}; {LICENCE}), "
               f"World Bank Data Catalog: {CATALOGUE}")
# The project's User-Agent, as src/wikidata.py sends it: the project and nothing about the person.
USER_AGENT = ("world-in-flashcards-map-renderer/1.0 (World in Flashcards, an Anki geography deck; "
              "https://github.com/world-in-flashcards/decks)")

_FILES_ROOT = "https://datacatalogfiles.worldbank.org/ddh-published/0038272"
_GPKG = f"{_FILES_ROOT}/3/DR0095370/World%20Bank%20Official%20Boundaries%20%28GeoPackage%29"

# name on disk -> (URL, bytes, SHA-256). Downloaded 2026-09-26, one at a time.
FILES: dict[str, tuple[str, int, str]] = {
    "World Bank Official Boundaries - Admin 0.gpkg": (
        f"{_GPKG}/World%20Bank%20Official%20Boundaries%20-%20Admin%200.gpkg",
        59_990_016, "7cf456ffa5c993232928fb040937bf00f4e8b24de8e6b970b15ac639a2bd1bbd"),
    "World Bank Official Boundaries - Admin 0_all_layers.gpkg": (
        f"{_GPKG}/World%20Bank%20Official%20Boundaries%20-%20Admin%200_all_layers.gpkg",
        60_555_264, "0c8d22b6ad2a951dd1287677d321ec53f8013f6c65ba93362663fb0195fcab7f"),
    "World Bank Official Boundaries - Admin 1.gpkg": (
        f"{_GPKG}/World%20Bank%20Official%20Boundaries%20-%20Admin%201.gpkg",
        92_266_496, "12a0b0c4d8ecc8664f0b6647592626ab982b2ce9c718276afbd045c5291be2b6"),
    "World Bank Official Boundaries - Admin 2.gpkg": (
        f"{_GPKG}/World%20Bank%20Official%20Boundaries%20-%20Admin%202.gpkg",
        216_096_768, "8b6ab90a7a956a90d3f6361355df88b4f1212ad0beb53664aa9aa0a77725fc83"),
    "World Bank Official Boundaries - NDLSA.gpkg": (
        f"{_GPKG}/World%20Bank%20Official%20Boundaries%20-%20NDLSA.gpkg",
        663_552, "dcf9b7e3ef73e147e47dc37026e6371908a8891401090edd03a7e2af3bd55662"),
    "World Bank Official Boundaries - Ocean Mask.gpkg": (
        f"{_GPKG}/World%20Bank%20Official%20Boundaries%20-%20Ocean%20Mask.gpkg",
        48_676_864, "93a71c34161a509b9b98c9836571ba38aa9c3c4802e748116e39dfdbdace5552"),
    # The catalogue's side files: the three folders' file lists, the dictionary, the log, the extra columns.
    "DR0095370.csv": (f"{_FILES_ROOT}/3/DR0095370/DR0095370.csv", 1_443,
                      "f1e58d00be915f2519068b26b77be633f373e0ca4fa6285772b4a1fcdc8ba45c"),
    "DR0095371.csv": (f"{_FILES_ROOT}/3/DR0095371/DR0095371.csv", 1_431,
                      "0e42ae2233e2084f60d33717f7c7467f2ce796c7a828e179561b61b3e34c06a8"),
    "DR0095369.csv": (f"{_FILES_ROOT}/3/DR0095369/DR0095369.csv", 1_461,
                      "0e6eddfd7f3c411630477db2c7f1e496aef8912af6db24ca80388d560ba7cbfe"),
    "DataDictionary.xlsx": (f"{_FILES_ROOT}/DR0095372/DataDictionary.xlsx", 16_467,
                            "012aefc5f5b8a4b36cf8c43e18a233f8e4bb44b47f4c4f8ad43bb9472102541c"),
    "20260710_GAD_v2_Maintenance_Log.xlsx": (
        f"{_FILES_ROOT}/DR0096204/20260710_GAD_v2_Maintenance_Log.xlsx", 24_684,
        "326d13a4510ac0c5c55b4233b2e09882abd55cb108613dc9e39f36dbdc989852"),
    "WB_GAD_adm1_additional_columns.csv": (
        f"{_FILES_ROOT}/DR0095373/WB_GAD_adm1_additional_columns.csv", 102_204,
        "f9dbce7e1cb8b27dc9ecd2e7aeb9e63b20b159419cc61287ec106c5fd04c72f5"),
    "WB_GAD_adm2_additional_columns.csv": (
        f"{_FILES_ROOT}/DR0095374/WB_GAD_adm2_additional_columns.csv", 5_751_473,
        "202c881a3455c1974da9971ee434c305d282bb09b7b2fa5bf0947a6c5b338ad2"),
}

# The pre-version-3 line and disputed-area files, from the dataset's resource history (Last-Modified
# 2026-05-14). The only boundary-line layers the dataset has published; not the same edition.
HISTORY_FILES: dict[str, tuple[str, int, str]] = {
    "history/wb_adm0_boundary_lines_10m.zip": (
        f"{_FILES_ROOT}/DR0046661/wb_adm0_boundary_lines_10m.zip", 1_000_522,
        "7c6ccbc10ebda1caa64809698922a9b04fce4d330361dd600810191206293619"),
    "history/wb_adm0_boundary_lines_disputed_areas_10m.zip": (
        f"{_FILES_ROOT}/DR0046662/wb_adm0_boundary_lines_disputed_areas_10m.zip", 31_867,
        "1002f17d6ebbae1dea68a6ed9340f73310d3d92a001db870a11fcc2e4ec041a7"),
    "history/wb_disputed_areas_admin0_10m.zip": (
        f"{_FILES_ROOT}/DR0046660/wb_disputed_areas_admin0_10m.zip", 25_679,
        "6eefcbab7b6bd2a7db5bd0e1740d0ac63835e9fead72ae08fbb0024fa7e0c253"),
    "history/wb_countries_admin0_10m.zip": (
        f"{_FILES_ROOT}/DR0046659/wb_countries_admin0_10m.zip", 6_304_345,
        "019642b2a80f07fdae56baf15760971bf45119110bb0d9a90255df89be7e635c"),
}

ADMIN0 = "World Bank Official Boundaries - Admin 0.gpkg"
ADMIN0_ALL = "World Bank Official Boundaries - Admin 0_all_layers.gpkg"   # admin 0 plus the NDLSA
ADMIN1 = "World Bank Official Boundaries - Admin 1.gpkg"
NDLSA_STATUS = "Non-determined legal status area"

# A project code -> the World Bank's ISO_A3 for the same country, where they differ. Kosovo is
# ``XKX`` there and ``KOS`` here (boundaries.NON_ISO_LEVEL0); the reader takes either.
# The rows: assets/notes/dataset_codes.tsv, rows `wb country-alias`.
CODE_ALIASES = _judgements.loaded()['worldbank.CODE_ALIASES']


def path(name: str, dest: Path = DEST) -> Path:
    return Path(dest) / name


def is_present(name: str, dest: Path = DEST) -> bool:
    """The file is on disk at its pinned size. The hash is :func:`check`'s job - it reads 480 MB."""
    size = {**FILES, **HISTORY_FILES}[name][1]
    p = path(name, dest)
    return p.exists() and p.stat().st_size == size


def sha256(p: Path) -> str:
    digest = hashlib.sha256()
    with open(p, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check(dest: Path = DEST, history: bool = True) -> dict[str, str]:
    """``name -> ok | missing | size | sha256``, for every pinned file."""
    out = {}
    for name, (_url, size, digest) in {**FILES, **(HISTORY_FILES if history else {})}.items():
        p = path(name, dest)
        if not p.exists():
            out[name] = "missing"
        elif p.stat().st_size != size:
            out[name] = "size"
        else:
            out[name] = "ok" if sha256(p) == digest else "sha256"
    return out


def pull(dest: Path = DEST, history: bool = True, session=None) -> list[Path]:
    """Download every pinned file not already on disk at its size, one at a time; verify each hash.

    A file of the right size but the wrong hash is not replaced silently - it raises, because it
    means the World Bank republished under the same name and the pin must be looked at.
    """
    import requests

    session = session or requests.Session()
    done = []
    for name, (url, size, digest) in {**FILES, **(HISTORY_FILES if history else {})}.items():
        target = path(name, dest)
        target.parent.mkdir(parents=True, exist_ok=True)
        if not (target.exists() and target.stat().st_size == size):
            partial = target.with_name(target.name + ".part")
            with session.get(url, headers={"User-Agent": USER_AGENT}, stream=True, timeout=600) as response:
                response.raise_for_status()
                with open(partial, "wb") as handle:
                    for chunk in response.iter_content(1 << 20):
                        handle.write(chunk)
            if partial.stat().st_size != size:
                raise RuntimeError(f"{name}: {partial.stat().st_size} bytes, pinned {size} - a different version?")
            partial.replace(target)
        if sha256(target) != digest:
            raise RuntimeError(f"{name}: SHA-256 differs from the pin - republished under the same name?")
        done.append(target)
    return done


def _iso3(code: str) -> str:
    code = code.upper()
    if not code.isalpha() or len(code) != 3:
        raise ValueError(f"not an ISO 3166-1 alpha-3 code: {code!r}")
    return CODE_ALIASES.get(code, code)


def _require(name: str, dest: Path) -> Path:
    if not is_present(name, dest):
        raise FileNotFoundError(f"no {name} of version {VERSION} ({EDITION}) in {Path(dest)}; "
                                f"`uv run python -m src.worldbank --pull`")
    return path(name, dest)


def read_admin1_file(source: Path | str, iso3: str):
    """One country's admin 1 units from an admin 1 GeoPackage: ``code``, ``name``, ``country``, ``status``.

    Read in place with an attribute filter on ``ISO_A3``, as ``codab.read_admin1`` reads its zip.
    Rows sharing a code are dissolved, as every reader here dissolves a repeated code (none do in
    version 3). A country the release draws no units for comes back empty, not as an error.
    """
    import geopandas as gpd
    import pyogrio

    iso3 = _iso3(iso3)
    frame = pyogrio.read_dataframe(source, where=f"ISO_A3 = '{iso3}'")
    if frame.empty:
        return gpd.GeoDataFrame({"code": [], "name": [], "country": [], "status": []}, geometry=[], crs="EPSG:4326")
    out = gpd.GeoDataFrame({
        "code": frame["ADM1CD_c"].astype(str).values,
        "name": frame["NAM_1"].astype(str).str.strip().values,
        "country": frame["NAM_0"].astype(str).values,
        "status": frame["WB_STATUS"].astype(str).values,
    }, geometry=frame.geometry.values, crs=frame.crs).to_crs("EPSG:4326")
    if not out["code"].is_unique:
        out = out.dissolve(by="code", as_index=False, aggfunc="first")
    return out.reset_index(drop=True)


def read_admin1(iso3: str, dest: Path = DEST):
    """One country's first-level units from the pinned mirror (see :func:`read_admin1_file`)."""
    return read_admin1_file(_require(ADMIN1, dest), iso3)


def ndlsa_label(name: str, sovereign: str = "") -> str:
    """A stable label for an NDLSA polygon, which carries no code: its name, and the administering
    state where two share a name (the two halves of Jammu and Kashmir)."""
    name = str(name).strip()
    return f"NDLSA {name}" + (f" ({sovereign})" if sovereign else "")


def read_admin0_all_file(source: Path | str):
    """Every row of the admin 0 + NDLSA layer: ``unit``, ``iso3``, ``name``, ``status``, ``sovereign``.

    ``unit`` is the row's ``ADM0CD_c`` (``ESP_01`` is Ceuta), or :func:`ndlsa_label` for the
    Non-Determined Legal Status Areas, which have none - so every row has a label that is unique.
    """
    import geopandas as gpd
    import pyogrio

    frame = pyogrio.read_dataframe(source)

    def text(column):
        return [("" if v is None or v != v else str(v).strip()) for v in frame[column]]

    iso3, name, status, sovereign, code = (text("ISO_A3"), text("NAM_0"), text("WB_STATUS"),
                                           text("SOV_ISO_A3"), text("ADM0CD_c"))
    unit = [c if c else (ndlsa_label(n, s) if st == NDLSA_STATUS else i)
            for c, n, st, s, i in zip(code, name, status, sovereign, iso3)]
    out = gpd.GeoDataFrame({"unit": unit, "iso3": iso3, "name": name, "status": status, "sovereign": sovereign},
                           geometry=frame.geometry.values, crs=frame.crs).to_crs("EPSG:4326")
    if not out["unit"].is_unique:
        raise ValueError(f"{source}: admin 0 labels are not unique: "
                         f"{sorted(out['unit'][out['unit'].duplicated()])}")
    return out


def read_admin0_all(dest: Path = DEST):
    """The admin 0 + NDLSA layer from the pinned mirror (see :func:`read_admin0_all_file`)."""
    return read_admin0_all_file(_require(ADMIN0_ALL, dest))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="worldbank", description=__doc__.split("\n")[0])
    ap.add_argument("--pull", action="store_true", help=f"mirror version {VERSION} ({EDITION}) into {DEST}")
    ap.add_argument("--check", action="store_true", help="verify every pinned file's size and SHA-256")
    ap.add_argument("--no-history", action="store_true", help="leave out the pre-version-3 line files")
    args = ap.parse_args(argv)
    if args.pull:
        for p in pull(history=not args.no_history):
            print(p)
    if args.check:
        bad = 0
        for name, state in check(history=not args.no_history).items():
            print(f"{state:8} {name}")
            bad += state != "ok"
        return 1 if bad else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
