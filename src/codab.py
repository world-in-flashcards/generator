"""OCHA's Common Operational Datasets for administrative boundaries (COD-AB): a fifth boundary source.

The CODs are the boundaries the UN humanitarian system agrees to use in a country, each compiled
from that country's own mapping or statistics agency and reviewed by the OCHA office there - which
is why they are sometimes the only dataset holding a reorganisation: Mali's 20 regions (2025, from
the Institut Géographique du Mali), Burkina Faso's 17 (2025), Madagascar's 24.

**The global edition, mirrored and pinned.** HDX publishes one dataset per country and an
aggregate of the 113 with full-coverage layers (``cod-ab-global``), in three geometries. This
reads **original** - each country's boundaries unmodified, with gaps and overlaps at international
borders - because the comparison with the other four datasets is about what a source draws, and
edge-matching rewrites exactly the borders being compared. The file is pulled once, exactly as
published, and checked against the size HDX lists; :data:`EDITION` pins it, as ``overture.RELEASE``
does, because a later edition can renumber a unit.

**Codes are P-codes, not ISO 3166-2.** ``adm1_pcode`` is OCHA's own scheme (``ML01``, ``IQG04``,
``LB6``) - stable within a COD version but carrying nothing the register or Wikidata knows. So a
COD unit reaches a deck code only through geometry: where it draws the same unit as an ISO-keyed
dataset (``reports/connections.json``), it takes that dataset's code; where nothing does, a code has
to be assigned by hand, like ``boundaries.OVERTURE_ASSIGNED_CODES``. Until that exists this module
feeds the comparison only.

    uv run python -m src.codab --pull      # mirror the pinned edition into data/codab/
    uv run python -m src.codab --survey    # per country, COD against the deck: reports/codab_survey.tsv
"""

from __future__ import annotations

import argparse
import csv
import io
import json
from pathlib import Path
from . import datasets

DEST = datasets.path("codab")
DATASET = "cod-ab-global"
EDITION = "2026-09-10"          # HDX's last_modified for the resource below
FILE = "global_admin_boundaries_original_latest.gdb.zip"
FILE_BYTES = 1_360_236_069
URL = ("https://data.humdata.org/dataset/70f1cb54-a30c-43b2-a751-44e77d8f5ade/resource/"
       "6f24d308-a096-4280-8b51-e3b9f4526445/download/global_admin_boundaries_original_latest.gdb.zip")
METADATA_FILE = "global_admin_boundaries_metadata_latest.csv"
METADATA_URL = ("https://data.humdata.org/dataset/70f1cb54-a30c-43b2-a751-44e77d8f5ade/resource/"
                "6f58b11a-89f3-4ebe-b352-5e08b728d34f/download/global_admin_boundaries_metadata_latest.csv")
LICENCE = "CC BY-IGO"
ATTRIBUTION = (f"OCHA Common Operational Datasets (COD-AB; {LICENCE}), via HDX: "
               "https://data.humdata.org/dataset/cod-ab-global")
SURVEY = "codab_survey.tsv"
# A request that names this project and nothing about the person running it.
USER_AGENT = "world-in-flashcards-map-renderer (boundary mirror)"


def path(dest: Path = DEST) -> Path:
    return Path(dest) / FILE


def source(dest: Path = DEST) -> str:
    """The GDAL path of the geodatabase inside the zip; read in place, never extracted."""
    return f"/vsizip/{path(dest).as_posix()}"


def is_present(dest: Path = DEST) -> bool:
    p = path(dest)
    return p.exists() and p.stat().st_size == FILE_BYTES


def pull(dest: Path = DEST, session=None) -> Path:
    """Download the pinned edition and its metadata table, unless already present and complete."""
    import requests

    session = session or requests.Session()
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    for url, name, size in ((METADATA_URL, METADATA_FILE, None), (URL, FILE, FILE_BYTES)):
        target = dest / name
        if target.exists() and (size is None or target.stat().st_size == size):
            continue
        partial = target.with_suffix(target.suffix + ".part")
        with session.get(url, headers={"User-Agent": USER_AGENT}, stream=True, timeout=600) as response:
            response.raise_for_status()
            with open(partial, "wb") as handle:
                for chunk in response.iter_content(1 << 20):
                    handle.write(chunk)
        if size is not None and partial.stat().st_size != size:
            raise RuntimeError(f"{name}: {partial.stat().st_size} bytes, HDX lists {size} - a different edition?")
        partial.replace(target)
    return path(dest)


def metadata(dest: Path = DEST) -> dict[str, dict]:
    """``iso3 -> OCHA's metadata row``: version, the date the boundaries are valid from, source agency."""
    p = Path(dest) / METADATA_FILE
    if not p.exists():
        return {}
    return {row["country_iso3"]: row for row in csv.DictReader(io.open(p, encoding="utf-8-sig"))}


def native_name(row) -> str:
    """The first of a unit's names not in English, else its English name.

    COD rows carry up to four names with a language tag each (``lang`` for ``adm1_name``,
    ``lang1`` for ``adm1_name1``...): Iraq's are English then Arabic, Madagascar's French only.
    """
    names = [(row.get("lang"), row.get("adm1_name"))] + [(row.get(f"lang{i}"), row.get(f"adm1_name{i}")) for i in (1, 2, 3)]
    for lang, name in names:
        if isinstance(name, str) and name.strip() and isinstance(lang, str) and lang.strip() and lang != "en":
            return name.strip()
    return str(row.get("adm1_name") or "").strip()


def english_name(row) -> str:
    names = [(row.get("lang"), row.get("adm1_name"))] + [(row.get(f"lang{i}"), row.get(f"adm1_name{i}")) for i in (1, 2, 3)]
    for lang, name in names:
        if lang == "en" and isinstance(name, str) and name.strip():
            return name.strip()
    return str(row.get("adm1_name") or "").strip()


def read_admin1(iso3: str, dest: Path = DEST):
    """One country's first-level units: ``pcode``, ``name_en``, ``name_local``, ``version``, ``valid_on``, geometry.

    Empty when the global edition does not hold the country. Rows sharing a P-code are dissolved,
    as every other reader here dissolves a repeated code.
    """
    import geopandas as gpd
    import pyogrio

    if not is_present(dest):
        raise FileNotFoundError(f"no COD-AB edition {EDITION} at {path(dest)}; `uv run python -m src.codab --pull`")
    if not iso3.isalpha() or len(iso3) != 3:
        raise ValueError(f"not an ISO 3166-1 alpha-3 code: {iso3!r}")
    # GDAL otherwise re-derives which rings are holes for every multipart polygon, which took 10.6s
    # of Mali's 12.8. A FileGDB writes outer rings clockwise, so only counter-clockwise rings need
    # placing: measured on Mali, 2.2s, every geometry valid and the same 1,261,207 km2 to the km2.
    # SKIP was faster still and left invalid geometry.
    pyogrio.set_gdal_config_options({"OGR_ORGANIZE_POLYGONS": "ONLY_CCW"})
    frame = pyogrio.read_dataframe(source(dest), layer="admin1", where=f"iso3 = '{iso3.upper()}'")
    if frame.empty:
        return gpd.GeoDataFrame({"pcode": [], "name_en": [], "name_local": [], "version": [], "valid_on": []},
                                geometry=[], crs="EPSG:4326")
    records = frame.drop(columns="geometry").to_dict("records")
    out = gpd.GeoDataFrame({
        "pcode": frame["adm1_pcode"].astype(str).values,
        "name_en": [english_name(r) for r in records],
        "name_local": [native_name(r) for r in records],
        "version": frame["version"].astype(str).values,
        "valid_on": frame["valid_on"].astype(str).str[:10].values,
    }, geometry=frame.geometry.values, crs=frame.crs).to_crs("EPSG:4326")
    if not out["pcode"].is_unique:
        out = out.dissolve(by="pcode", as_index=False, aggfunc="first")
    return out.reset_index(drop=True)


def read_level(iso3: str, level: int, dest: Path = DEST):
    """One country's units at any level: ``pcode``, ``version``, ``valid_on``, geometry, rows sharing a P-code
    dissolved. For a route that reads a unit's P-code by geometry (`secondlevel.CODAB_TIER`). Raises LookupError
    where the edition holds no unit of the country at that level, never an empty frame."""
    import pyogrio

    if not is_present(dest):
        raise FileNotFoundError(f"no COD-AB edition {EDITION} at {path(dest)}; `uv run python -m src.codab --pull`")
    if not iso3.isalpha() or len(iso3) != 3 or level not in (1, 2, 3, 4):
        raise ValueError(f"not a COD-AB layer: {iso3!r} admin{level}")
    pyogrio.set_gdal_config_options({"OGR_ORGANIZE_POLYGONS": "ONLY_CCW"})
    frame = pyogrio.read_dataframe(source(dest), layer=f"admin{level}", where=f"iso3 = '{iso3.upper()}'",
                                   columns=[f"adm{level}_pcode", "iso3", "version", "valid_on"])
    if frame.empty:
        raise LookupError(f"COD-AB edition {EDITION} holds no admin{level} unit of {iso3}")
    out = frame.drop(columns="iso3").rename(columns={f"adm{level}_pcode": "pcode"}).to_crs("EPSG:4326")
    out["pcode"] = out["pcode"].astype(str)
    out["version"] = out["version"].astype(str)
    out["valid_on"] = out["valid_on"].astype(str).str[:10]
    if not out["pcode"].is_unique:
        out = out.dissolve(by="pcode", as_index=False, aggfunc="first")
    return out.set_index("pcode")


# The language tag COD-AB gives a name column that holds a code, not a name: South Africa's `adm1_name1`, `adm2_name1`
# and `adm3_name1` hold the Municipal Demarcation Board's codes (`WC`, `DC21`, `ETH`), tagged so; measured on the
# edition, no other country's column carries the tag. A tier's reader keeps such a column as it is, for a route
# that reads it, and never takes it for a name.
CODE_TAG = "id"
# The name columns a unit has at a level, with their tags: ``adm{n}_name`` tagged ``lang``, ``adm{n}_name1`` ``lang1``...
NAME_SLOTS = ("", "1", "2", "3")


def _tagged_names(row, level: int) -> list[tuple[str, str]]:
    """``[(tag, name)]`` of a unit's name columns at a level, in the columns' order, the empty ones left out."""
    out = []
    for slot in NAME_SLOTS:
        lang, name = row.get(f"lang{slot}"), row.get(f"adm{level}_name{slot}")
        if isinstance(name, str) and name.strip():
            out.append((lang.strip() if isinstance(lang, str) else "", name.strip()))
    return out


def tier_names(row, level: int) -> tuple[str, str]:
    """``(English name, native name)`` of a unit at any level: the first name tagged English, else the first name; the
    first name tagged neither English nor `CODE_TAG`, else the English name. A column tagged `CODE_TAG` is no name."""
    names = [(lang, name) for lang, name in _tagged_names(row, level) if lang != CODE_TAG]
    english = next((name for lang, name in names if lang == "en"), names[0][1] if names else "")
    native = next((name for lang, name in names if lang and lang != "en"), english)
    return english, native


def read_tier(iso3: str, level: int, dest: Path = DEST):
    """One country's units at a level as a tier of cards is drawn from them (`BoundaryStore.admin2_cod`), indexed by
    P-code: ``pcode``, ``name_en`` and ``name_local`` (`tier_names`), ``version``, ``valid_on``, every name column
    and its tag as the edition has them (``adm2_name``, ``lang``, ``adm2_name1``, ``lang1``...), and the geometry;
    rows sharing a P-code dissolved. **Raises FileNotFoundError** where the pinned edition is absent or half pulled,
    and LookupError where it holds no unit of the country at that level, never an empty frame: a tier is never read
    from anything else."""
    import geopandas as gpd
    import pyogrio

    if not is_present(dest):
        raise FileNotFoundError(f"no complete COD-AB edition {EDITION} at {path(dest)} ({FILE_BYTES} bytes); "
                                f"`uv run python -m src.codab --pull`")
    if not iso3.isalpha() or len(iso3) != 3 or level not in (1, 2, 3, 4):
        raise ValueError(f"not a COD-AB layer: {iso3!r} admin{level}")
    pyogrio.set_gdal_config_options({"OGR_ORGANIZE_POLYGONS": "ONLY_CCW"})
    names = [f"adm{level}_name{slot}" for slot in NAME_SLOTS] + [f"lang{slot}" for slot in NAME_SLOTS]
    frame = pyogrio.read_dataframe(source(dest), layer=f"admin{level}", where=f"iso3 = '{iso3.upper()}'",
                                   columns=[f"adm{level}_pcode", "iso3", *names, "version", "valid_on"])
    if frame.empty:
        raise LookupError(f"COD-AB edition {EDITION} holds no admin{level} unit of {iso3}")
    records = frame.drop(columns=["geometry", "iso3"]).to_dict("records")
    pairs = [tier_names(r, level) for r in records]
    columns = {"pcode": frame[f"adm{level}_pcode"].astype(str).values,
               "name_en": [english for english, _ in pairs], "name_local": [native for _, native in pairs],
               "version": frame["version"].astype(str).values,
               "valid_on": frame["valid_on"].astype(str).str[:10].values}
    columns.update({column: [r[column] if isinstance(r[column], str) else "" for r in records] for column in names})
    out = gpd.GeoDataFrame(columns, geometry=frame.geometry.values, crs=frame.crs).to_crs("EPSG:4326")
    if not out["pcode"].is_unique:
        out = out.dissolve(by="pcode", as_index=False, aggfunc="first")
    return out.set_index("pcode", drop=False).sort_index()


def read_unit(iso3: str, level: int, pcode: str, dest: Path = DEST):
    """One unit's polygon at any level, by its P-code - for ``boundaries.OVERTURE_PIECES_MOVED``'s clips.

    Refuses a P-code the edition does not hold in that country, so a renumbering edition fails loudly.
    """
    import pyogrio
    from shapely import union_all

    if not is_present(dest):
        raise FileNotFoundError(f"no COD-AB edition {EDITION} at {path(dest)}; `uv run python -m src.codab --pull`")
    if not iso3.isalpha() or len(iso3) != 3 or level not in (1, 2, 3, 4) or not str(pcode).isalnum():
        raise ValueError(f"not a COD-AB unit key: {iso3!r} admin{level} {pcode!r}")
    pyogrio.set_gdal_config_options({"OGR_ORGANIZE_POLYGONS": "ONLY_CCW"})
    frame = pyogrio.read_dataframe(source(dest), layer=f"admin{level}",
                                   where=f"iso3 = '{iso3.upper()}' AND adm{level}_pcode = '{pcode}'")
    if frame.empty:
        raise LookupError(f"COD-AB edition {EDITION} holds no admin{level} unit {pcode} in {iso3}")
    return union_all(list(frame.to_crs("EPSG:4326").geometry))


def survey(reports_dir: Path = Path("reports"), dest: Path = DEST, sources: Path = Path("subdivision_sources.toml")) -> list[dict]:
    """Per COD country: OCHA's version and date beside the deck's source, and how their units correspond.

    Read from ``reports/connections.json`` after an agreement run that included ``cod``: for every
    deck unit, whether COD draws it (same or redrawn), and every COD unit no deck unit matches.
    """
    import tomllib

    conf = tomllib.loads(Path(sources).read_text(encoding="utf-8"))
    refused = set(conf.get("no_subdivisions", ()))
    connections = json.loads((Path(reports_dir) / "connections.json").read_text(encoding="utf-8"))["countries"]
    rows = []
    for iso3, meta in sorted(metadata(dest).items()):
        deck = "-" if iso3 in refused else conf.get("country", {}).get(iso3, conf.get("default", "gadm"))
        country = connections.get(iso3, {})
        units = country.get("units", {})
        cod = units.get("cod", {})
        ours = units.get(deck, {}) if deck != "-" else {}
        drawn = [u for u, e in ours.items() if (e["to"].get("cod") or [None, 0, 0, ""])[3] in ("same", "redrawn")]
        cod_only = [f"{u} {e['name']}" for u, e in cod.items()
                    if deck == "-" or (e["to"].get(deck) or [None, 0, 0, ""])[3] not in ("same", "redrawn")]
        deck_only = [f"{u} {e['name']}" for u, e in ours.items() if u not in set(drawn)]
        rows.append({
            "iso3": iso3, "deck_source": deck, "deck_units": len(ours), "cod_units": len(cod),
            "cod_admin1_count": meta.get("admin_1_count", ""), "cod_version": meta.get("version", ""),
            "cod_valid_on": meta.get("date_valid_on", ""), "cod_updated": meta.get("date_updated", ""),
            "deck_units_cod_draws": len(drawn), "cod_units_not_in_deck": len(cod_only),
            "cod_only": "; ".join(cod_only), "deck_only": "; ".join(deck_only),
            "cod_source": " ".join(str(meta.get("source", "")).split())[:120],
        })
    return rows


def write_survey(rows: list[dict], reports_dir: Path = Path("reports")) -> Path:
    out = Path(reports_dir) / SURVEY
    with open(out, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else ["iso3"], delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="codab", description=__doc__.split("\n")[0])
    ap.add_argument("--pull", action="store_true", help=f"mirror edition {EDITION} into {DEST}")
    ap.add_argument("--survey", action="store_true", help="write reports/codab_survey.tsv from connections.json")
    args = ap.parse_args(argv)
    if args.pull:
        print(f"{pull()} ({'complete' if is_present() else 'incomplete'})")
    if args.survey:
        rows = survey()
        print(f"wrote {write_survey(rows)}: {len(rows)} countries")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
