"""Overture Maps' divisions theme: a local mirror of one pinned release.

Overture Maps (founded by Amazon, Microsoft, Meta and TomTom) publishes administrative divisions
built mostly from OpenStreetMap, as GeoParquet, monthly. The same files are served from AWS S3 and
Azure and exposed through BigQuery; there is no separate dataset per cloud. They are read here
from the public, anonymous S3 bucket - no account, no billing.

**Mirrored, not queried remotely.** The files are not partitioned by country, so a filter reads
most of every file anyway: three countries took about five minutes over the network on
2026-09-14, and a count of all 5.8 million rows takes 0.2 s locally. So a release is pulled once,
exactly as published, into ``data/overture/release/<release>/theme=divisions/`` - gitignored like
every boundary dataset - and every query reads that.

**A release is pinned.** The code is the GUID's only input, and Overture's regions carry ISO
3166-2 codes that a later release could change; a card built from one release must be rebuildable
from the same one. :data:`RELEASE` names it, and the ``PULLED`` stamp beside the files records when
and from where.

Licence: the OpenStreetMap part is ODbL-1.0, the Esri Community Maps part CC0-1.0. A rendered map
is a produced work, which needs attribution; only redistributing the data itself would bring in
share-alike, and this tool does not.

    uv run python -m src.overture                 # list what the release holds, and what is here
    uv run python -m src.overture --pull          # download what is missing or incomplete

**Other themes, one type at a time.** ``--theme base --type water --type land`` lists or mirrors
only those types of the same pinned release, beside divisions under
``data/overture/release/<release>/theme=base/``, by the same rules, with a stamp of its own
(:func:`stamp_path`). Measured 2026-09-26 from the bucket listing: `water` 28.39 GB in 32 files,
`land` 29.92 GB in 47 - `base` as a whole is 199.7 GB, most of it `land_cover` (109 GB).
Both pulled on the ruling of 2026-09-26 by Jens Nordmark (@nordmarj). `water` is read by
`boundaries.read_overture_water`, for the detail panels listed in `assets/notes/panel_water.tsv`
only; `land` is mirrored for later physical-feature work and nothing reads it yet.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from . import datasets

# The pinned release, 2026-09-23.1 (ruled 2026-10-21 by Jens Nordmark (@nordmarj)). One pin
# for both themes: .1 is Overture's patch of 2026-09-23.0 that corrected `base`'s ids, and its divisions are
# byte-identical to .0's, so they were copied into this release's folder (its README). Every hard-coded `base` and
# division id in `boundaries` exists in it with the same geometry (measured 2026-10-20).
RELEASE = "2026-09-23.1"
BUCKET = "https://overturemaps-us-west-2.s3.amazonaws.com"
THEME = "divisions"
DEST = datasets.path("overture")
STAMP = "PULLED"
CHUNK = 8 << 20
RETRIES = 8


@dataclass(frozen=True)
class Remote:
    key: str
    size: int
    etag: str

    @property
    def multipart(self) -> bool:
        # A multipart upload's ETag is `md5-of-md5s-<parts>`, not the file's MD5, so only the
        # size can be checked. Every divisions file in 2026-08-19.0 and 2026-09-23.x is multipart.
        return "-" in self.etag


def prefix(release: str = RELEASE, theme: str = THEME, kind: str | None = None) -> str:
    """The bucket prefix of a theme, or of one type within it."""
    base = f"release/{release}/theme={theme}/"
    return base + f"type={kind}/" if kind else base


def local_dir(dest: Path = DEST, release: str = RELEASE, theme: str = THEME) -> Path:
    return Path(dest) / prefix(release, theme)


def parquet_glob(kind: str, dest: Path = DEST, release: str = RELEASE, theme: str = THEME) -> str:
    """The `read_parquet` pattern for one type: `division`, `division_area` or `division_boundary`,
    or with ``theme="base"`` one of that theme's types (`water`, `land`)."""
    return (local_dir(dest, release, theme) / f"type={kind}" / "*.parquet").as_posix()


def stamp_path(dest: Path = DEST, release: str = RELEASE, theme: str = THEME,
               kinds: tuple[str, ...] = ()) -> Path:
    """Where a pull records itself. The whole divisions theme keeps the ``PULLED`` it has always
    written; any other pull gets a stamp of its own, so mirroring `base` beside it cannot
    overwrite the record of when divisions was pulled."""
    if theme == THEME and not kinds:
        return Path(dest) / f"release/{release}" / STAMP
    return Path(dest) / f"release/{release}" / "-".join((STAMP, theme, *kinds))


def parse_listing(xml: str) -> tuple[list[Remote], str | None]:
    """One page of an S3 ListObjectsV2 answer: its objects, and the token for the next page."""
    objects = []
    for block in re.findall(r"<Contents>(.*?)</Contents>", xml, re.S):
        key = re.search(r"<Key>(.*?)</Key>", block).group(1)
        size = int(re.search(r"<Size>(\d+)</Size>", block).group(1))
        etag = re.search(r"<ETag>(.*?)</ETag>", block).group(1).replace("&quot;", "").strip('"')
        objects.append(Remote(key, size, etag))
    token = re.search(r"<NextContinuationToken>(.*?)</NextContinuationToken>", xml)
    return objects, token.group(1) if token else None


def listing(session, release: str = RELEASE, theme: str = THEME,
            kinds: tuple[str, ...] = ()) -> list[Remote]:
    """Every object under the theme, or under each of ``kinds`` within it, in listing order."""
    if kinds:
        return [o for kind in kinds for o in _listing(session, prefix(release, theme, kind))]
    return _listing(session, prefix(release, theme))


def _listing(session, key_prefix: str) -> list[Remote]:
    out, token = [], None
    while True:
        params = {"list-type": "2", "prefix": key_prefix}
        if token:
            params["continuation-token"] = token
        response = session.get(BUCKET + "/", params=params, timeout=60)
        response.raise_for_status()
        page, token = parse_listing(response.text)
        out += page
        if not token:
            return out


def releases(session) -> list[str]:
    """Every release the bucket holds, oldest first."""
    response = session.get(BUCKET + "/", params={"list-type": "2", "prefix": "release/", "delimiter": "/"},
                           timeout=60)
    response.raise_for_status()
    return sorted(re.findall(r"<Prefix>release/([^/<]+)/</Prefix>", response.text))


def is_present(remote: Remote, dest: Path = DEST) -> bool:
    target = Path(dest) / remote.key
    return target.exists() and target.stat().st_size == remote.size


def fetch(session, remote: Remote, dest: Path = DEST, sleep=time.sleep) -> str:
    """Download one object, resuming a partial `.part` file; verify it; move it into place."""
    target = Path(dest) / remote.key
    if is_present(remote, dest):
        return "present"
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(target.suffix + ".part")
    for attempt in range(RETRIES):
        have = part.stat().st_size if part.exists() else 0
        if have > remote.size:
            part.unlink()
            have = 0
        headers = {"Range": f"bytes={have}-"} if have else {}
        try:
            with session.get(f"{BUCKET}/{remote.key}", headers=headers, stream=True, timeout=120) as r:
                if have and r.status_code != 206:
                    part.unlink()   # the server ignored the range; start over rather than append
                    continue
                r.raise_for_status()
                with open(part, "ab") as fh:
                    for chunk in r.iter_content(CHUNK):
                        fh.write(chunk)
        except OSError as exc:   # requests' exceptions are OSErrors too
            print(f"   retry {attempt + 1} for {remote.key}: {exc}", flush=True)
            sleep(min(60, 5 * (attempt + 1)))
            continue
        if part.stat().st_size == remote.size:
            break
    else:
        raise RuntimeError(f"gave up on {remote.key} after {RETRIES} attempts")
    if remote.multipart:
        check = "size ok (multipart ETag)"
    else:
        md5 = hashlib.md5()
        with open(part, "rb") as fh:
            for chunk in iter(lambda: fh.read(CHUNK), b""):
                md5.update(chunk)
        if md5.hexdigest() != remote.etag:
            part.unlink()
            raise RuntimeError(f"checksum mismatch on {remote.key}")
        check = "md5 ok"
    part.replace(target)
    return check


def pull(session, release: str = RELEASE, theme: str = THEME, dest: Path = DEST,
         kinds: tuple[str, ...] = ()) -> int:
    """Mirror the theme, or only ``kinds`` of it (``base`` with ``("water", "land")``), as published."""
    objects = listing(session, release, theme, kinds)
    where = ", ".join(prefix(release, theme, k) for k in kinds) if kinds else prefix(release, theme)
    if not objects:
        # A misspelt type lists nothing, and a stamp over nothing would read as a finished pull.
        print(f"nothing under {where} - check the release, theme and type names", flush=True)
        return 1
    total = sum(o.size for o in objects)
    print(f"{len(objects)} objects, {total / 1e9:.2f} GB under {where}", flush=True)
    done, start = 0, time.time()
    for remote in objects:
        result = fetch(session, remote, dest)
        done += remote.size
        rate = done / max(time.time() - start, 1) / 1e6
        print(f"{done / 1e9:6.2f}/{total / 1e9:.2f} GB  {rate:5.1f} MB/s  {result:24} "
              f"{remote.key.split('/', 2)[2]}", flush=True)
    stamp = stamp_path(dest, release, theme, kinds)
    stamp.write_text(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {len(objects)} objects {total} bytes "
                     f"from {BUCKET}/{where}\n", encoding="utf-8")
    print("complete", flush=True)
    return 0


INDEX = "index.tsv"
INDEX_COLUMNS = ("file", "url", "bytes", "sha256", "fetched", "etag")


def write_index(objects: list[Remote], release: str = RELEASE, dest: Path = DEST) -> tuple[int, list[str]]:
    """``index.tsv`` beside a mirrored release: every object present, its bucket URL, size, SHA-256 and
    when it was written; the keys of objects absent or short are returned rather than indexed. For a
    mirror kept beside the pinned one (2026-09-23.0, downloaded 2026-10-20), so it is auditable."""
    import csv
    from datetime import datetime, timezone

    rows, missing = [], []
    for remote in objects:
        path = Path(dest) / remote.key
        if not is_present(remote, dest):
            missing.append(remote.key)
            continue
        digest = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(CHUNK), b""):
                digest.update(chunk)
        when = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")
        rows.append((remote.key.split("/", 2)[2], f"{BUCKET}/{remote.key}", remote.size, digest.hexdigest(),
                     when, remote.etag))
    target = Path(dest) / f"release/{release}" / INDEX
    with open(target, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(INDEX_COLUMNS)
        writer.writerows(sorted(rows))
    return len(rows), missing


# --- capitals ----------------------------------------------------------------------------------
#
# A `country`, `dependency` or `region` division names its capital in `capital_division_ids`, each
# another division (almost always a `locality`) with a name and a point. OpenStreetMap records it
# as the boundary relation's `admin_centre` member. Read here for `geo-deck --capitals`, which
# joins our regions to these by code or geometry and never by name.


@dataclass(frozen=True)
class Capitals:
    """What the release says each division's capital is.

    ``countries`` is keyed on the alpha-2 (`country` and `dependency` divisions alike), ``regions`` on
    the region's ISO 3166-2 code as Overture writes it, ``divisions`` on the division id - the unit
    key the connections report uses for a region Overture leaves uncoded. Each value is a tuple of
    ``(division id, ((capital division id, name), ...))``, since a code can be carried by several
    divisions.
    """

    countries: dict
    regions: dict
    divisions: dict
    # Wikidata item -> entries, for the `county` divisions a caller asked for by item: the division a
    # second-level card is, which carries its parent region's code and so is in none of the three above.
    items: dict = field(default_factory=dict, kw_only=True)
    # county division id -> entries, for the `county` divisions a caller asked for by id: the unit an
    # Overture-drawn second-level card is drawn from, reached so even where the division names no item.
    units: dict = field(default_factory=dict, kw_only=True)
    # capital division id -> (lon, lat). Every capital division in 2026-08-19.0 is a point (3,765
    # localities, 21 macrohoods, one neighborhood, one microhood); `--capitals` measures Natural
    # Earth's populated places against it, since a point survives the transliteration a name does not.
    points: dict = field(default_factory=dict)


def read_capitals(dest: Path = DEST, release: str = RELEASE, assigned: dict | None = None,
                  items=(), units=()) -> Capitals:
    """Every capital the release records. ``assigned`` is ``boundaries.OVERTURE_ASSIGNED_CODES``:
    a region Overture leaves uncoded is also indexed under the code the deck gives it, so a
    region of ours reaches it exactly as the Overture reader keyed it.

    ``items`` are Wikidata items (`Q...`) of second-level cards: a `county` division carrying one is
    read too and indexed under it in ``Capitals.items``, and nowhere else, so no first-level join sees it.
    ``units`` are division ids of the counties second-level cards are drawn from: each is read too and
    indexed under its id in ``Capitals.units``, likewise nowhere else."""
    import collections

    assigned = assigned or {}
    wanted_items = sorted({q for q in items if re.fullmatch(r"Q[1-9][0-9]*", q or "")})
    wanted_units = sorted({u for u in units if re.fullmatch(r"[0-9a-f-]{36}", u or "")})
    counties = (f" OR (subtype = 'county' AND wikidata IN ({', '.join(repr(q) for q in wanted_items)}))"
                if wanted_items else "")
    counties += (f" OR (subtype = 'county' AND id IN ({', '.join(repr(u) for u in wanted_units)}))"
                 if wanted_units else "")

    import duckdb

    division = parquet_glob("division", dest, release)
    con = duckdb.connect()
    con.execute("SET enable_geoparquet_conversion = false")
    import shapely.wkb

    found = con.execute(
        f"""WITH wanted AS (SELECT DISTINCT unnest(capital_division_ids) AS id FROM read_parquet('{division}')
                            WHERE subtype IN ('country', 'dependency', 'region'){counties})
            SELECT d.id, coalesce(d.names.common['en'], d.names."primary"), d.geometry
            FROM read_parquet('{division}') d JOIN wanted USING (id)""").fetchall()
    names = {id_: name for id_, name, _ in found}
    points = {}
    for id_, _, wkb in found:
        shape = shapely.wkb.loads(bytes(wkb)) if wkb is not None else None
        if shape is not None and not shape.is_empty:
            point = shape if shape.geom_type == "Point" else shape.representative_point()
            points[id_] = (round(point.x, 6), round(point.y, 6))
    rows = con.execute(
        f"""SELECT id, subtype, country, region, wikidata, capital_division_ids FROM read_parquet('{division}')
            WHERE (subtype IN ('country', 'dependency', 'region'){counties})
              AND len(capital_division_ids) > 0""").fetchall()
    con.close()
    countries, regions, divisions, by_item, by_unit = (collections.defaultdict(list) for _ in range(5))
    unit_set = set(wanted_units)
    for id_, subtype, country, region, qid, capital_ids in rows:
        caps = tuple((c, names[c]) for c in capital_ids if names.get(c))
        if not caps:
            continue
        entry = (id_, caps)
        if subtype == "county":
            if qid in wanted_items:
                by_item[qid].append(entry)
            if id_ in unit_set:
                by_unit[id_].append(entry)
            continue
        divisions[id_].append(entry)
        if subtype in ("country", "dependency"):
            countries[country].append(entry)
            continue
        for code in {region, assigned.get(qid or ""), assigned.get(id_)} - {None, ""}:
            regions[code].append(entry)
    # Sorted, because DuckDB's scan order is not stable and the report must be.
    freeze = lambda table: {k: tuple(sorted(v)) for k, v in sorted(table.items())}  # noqa: E731
    return Capitals(freeze(countries), freeze(regions), freeze(divisions), dict(sorted(points.items())),
                    items=freeze(by_item), units=freeze(by_unit))


def region_items(dest: Path = DEST, release: str = RELEASE) -> dict[tuple[str, str], tuple[str, ...]]:
    """``(alpha-2, unit) -> Wikidata items`` for every region with a land area.

    ``unit`` is the key the connections report gives an Overture region - its ISO 3166-2 code, else
    its division id - exactly as :func:`src.agreement._read_overture` builds it, so a counterpart the
    report names is a lookup here. A code several divisions carry may hold several items; the caller
    decides what that means (it refuses the join).
    """
    import collections

    import duckdb

    con = duckdb.connect()
    rows = con.execute(
        f"""SELECT a.country, coalesce(a.region, a.division_id), d.wikidata
            FROM read_parquet('{parquet_glob('division_area', dest, release)}') a
            JOIN read_parquet('{parquet_glob('division', dest, release)}') d ON d.id = a.division_id
            WHERE a.subtype = 'region' AND a.is_land""").fetchall()
    con.close()
    found: dict[tuple[str, str], set[str]] = collections.defaultdict(set)
    for country, unit, qid in rows:
        if qid:
            found[(country, unit)].add(str(qid))
    return {key: tuple(sorted(qids)) for key, qids in sorted(found.items())}


def assigned_units(assigned: dict[str, str],
                   items_of: dict[tuple[str, str], tuple[str, ...]]) -> dict[str, tuple[str, ...]]:
    """``our code -> the unit keys the geometry comparison gives the Overture regions we assign it to``.

    ``assigned`` is :data:`src.boundaries.OVERTURE_ASSIGNED_CODES` and ``items_of``
    :func:`region_items`, so the join is our code -> a **curated Wikidata item** -> Overture's own
    region -> the key ``agreement._read_overture`` stores, which for an uncoded region is its
    division id. Never a name, and no second read of the mirror: this is `region_items` inverted.

    It exists because ``reports/agreement.json`` keys an Overture unit on
    ``coalesce(region, division_id)`` while the build keys it on the code this project assigns, so
    31 live units - Madagascar's 24, six provisional codes and Baku - are unreachable from our code
    without it. The value is a tuple because a code may reach several regions and picking one
    would be a guess: ``AZ-BA`` is assigned to Overture's uncoded Baku core *and* to Karadag, and
    only the second has an item, so by item alone Baku would come out as one of its own districts.
    A key that is not a Wikidata item - Baku's core, keyed on its division id - has no item to join
    on and is left out; :func:`src.connections.unit_status` refuses that code anyway, because the
    card's Baku is gathered from areas the comparison never compared.
    """
    reached: dict[str, list[str]] = {}
    by_item: dict[str, list[str]] = {}
    for (_country, unit), qids in items_of.items():
        for qid in qids:
            by_item.setdefault(qid, []).append(unit)
    for key, code in assigned.items():
        reached.setdefault(code, []).extend(by_item.get(key, ()))
    return {code: tuple(sorted(set(units))) for code, units in sorted(reached.items()) if units}


# --- what the mirror would add -----------------------------------------------------------------
#
# The classes are what a person reads, because a count that differs is as often a different tier (Slovenia's 212
# municipalities against our 12 statistical regions) as a newer set (Vietnam's 34 provinces after
# the 2025 merger, against our 63).

SURVEY_FILE = "overture_survey.tsv"
SURVEY_COLUMNS = ("iso3", "class", "source", "ours", "ours_with_iso", "overture", "coded", "uncoded",
                  "same", "new_codes", "wikidata", "counties", "uncoded_names")


def survey_class(row: dict) -> str:
    if not row["ours_level0"]:
        return "not-ours"
    if row["no_subdivisions"]:
        return "refused-here"
    if row["overture"] == 0:
        return "none-in-overture" if row["ours"] else "neither"
    if row["ours"] == 0:
        return "no-first-level-here"
    if row["overture"] == row["ours"] and row["same"] == row["coded"] == row["ours"]:
        return "identical"
    if row["overture"] == row["ours"]:
        return "same-count"
    return "counts-differ"


def survey(reports_dir: Path = Path("reports"), dest: Path = DEST, release: str = RELEASE) -> list[dict]:
    """Every country: our first level beside Overture's `region` divisions that have a land area.

    ``coded`` counts regions whose ISO 3166-2 code the register (pycountry) holds; ``same`` those
    whose code is one of our units' identities - the code itself for ISO-keyed units, the trusted
    crosswalk key for GADM ones. Reads the local mirror only.
    """
    import collections
    import json
    import tomllib

    import pycountry

    try:
        import duckdb
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise SystemExit("the survey needs duckdb, which is not a project dependency - run it with:\n"
                         "    uv run --with duckdb python -m src.overture --survey") from exc

    from .notedata import country_of

    codes = sorted({r["code"] for r in json.loads((Path(reports_dir) / "crosscheck.json")
                                                    .read_text(encoding="utf-8"))["rows"]})
    level0 = {c for c in codes if "." not in c and "-" not in c}
    ours: dict[str, list[str]] = collections.defaultdict(list)
    for code in codes:
        if code not in level0:
            ours[country_of(code)].append(code)
    join = json.loads((Path(reports_dir) / "crosswalk.json").read_text(encoding="utf-8"))["join_keys"]
    conf = tomllib.loads(Path("subdivision_sources.toml").read_text(encoding="utf-8"))
    refused = set(conf.get("no_subdivisions", ()))
    register = {s.code for s in pycountry.subdivisions}

    con = duckdb.connect()
    division, area = parquet_glob("division", dest, release), parquet_glob("division_area", dest, release)
    land = {r[0] for r in con.execute(
        f"SELECT DISTINCT division_id FROM read_parquet('{area}') WHERE is_land AND subtype = 'region'").fetchall()}
    counties = dict(con.execute(
        f"SELECT country, count(*) FROM read_parquet('{division}') WHERE subtype = 'county' GROUP BY 1").fetchall())
    by_country: dict[str, list[tuple]] = collections.defaultdict(list)
    for id_, country, region, wikidata, name in con.execute(
            f"""SELECT id, country, region, wikidata, coalesce(names.common['en'], names."primary")
                FROM read_parquet('{division}') WHERE subtype = 'region'""").fetchall():
        if id_ in land:
            by_country[country].append((region, wikidata, name))

    def alpha2(iso3: str) -> str | None:
        if iso3 == "KOS":
            return "XK"
        found = pycountry.countries.get(alpha_3=iso3)
        return found.alpha_2 if found else None

    def alpha3(a2: str) -> str:
        if a2 == "XK":
            return "KOS"
        found = pycountry.countries.get(alpha_2=a2)
        return found.alpha_3 if found else a2

    rows = []
    for iso3 in sorted(level0 | {alpha3(a2) for a2 in by_country}):
        mine = ours.get(iso3, [])
        identities = {c if "-" in c else join.get(c) for c in mine} - {None}
        theirs = by_country.get(alpha2(iso3) or "", [])
        coded = [r for r in theirs if r[0] in register]
        same = [r for r in coded if r[0] in identities]
        row = dict(iso3=iso3, ours_level0=iso3 in level0, no_subdivisions=iso3 in refused,
                   source="-" if iso3 in refused else conf.get("country", {}).get(iso3, conf.get("default", "gadm")),
                   ours=len(mine), ours_with_iso=len(identities), overture=len(theirs), coded=len(coded),
                   uncoded=len(theirs) - len(coded), same=len(same), new_codes=len(coded) - len(same),
                   wikidata=sum(1 for r in theirs if r[1]), counties=counties.get(alpha2(iso3) or "", 0),
                   uncoded_names="; ".join(f"{r[2]} ({r[0] or 'no code'})" for r in theirs if r[0] not in register))
        row["class"] = survey_class(row)
        rows.append(row)
    return rows


def write_survey(rows: list[dict], reports_dir: Path = Path("reports")) -> Path:
    import csv

    path = Path(reports_dir) / SURVEY_FILE
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, delimiter="\t", lineterminator="\n")
        writer.writerow(SURVEY_COLUMNS)
        for row in rows:
            writer.writerow([row[c] for c in SURVEY_COLUMNS])
    return path


def main(argv: list[str] | None = None) -> int:
    import requests

    from .wikidata import USER_AGENT

    ap = argparse.ArgumentParser(prog="overture", description=__doc__.split("\n")[0])
    ap.add_argument("--release", default=RELEASE)
    ap.add_argument("--theme", default=THEME)
    ap.add_argument("--dest", type=datasets.resolve, default=DEST)
    ap.add_argument("--type", dest="kinds", action="append", default=[], metavar="TYPE",
                    help="only this type of the theme (repeatable): --theme base --type water --type land")
    ap.add_argument("--pull", action="store_true", help="download what is missing; otherwise only report")
    ap.add_argument("--index", action="store_true",
                    help="write index.tsv (SHA-256 per file): divisions and the --type base types, or with --theme base only those")
    ap.add_argument("--survey", action="store_true",
                    help="compare the mirror's regions with ours; writes reports/overture_survey.tsv")
    args = ap.parse_args(argv)

    if args.survey:
        import collections

        rows = survey(dest=args.dest, release=args.release)
        path = write_survey(rows)
        by_class = collections.defaultdict(list)
        for row in rows:
            by_class[row["class"]].append(row)
        for name in sorted(by_class):
            group = by_class[name]
            print(f"{name:22} {len(group):3} countries   ours {sum(r['ours'] for r in group):5}   "
                  f"overture {sum(r['overture'] for r in group):5} (coded {sum(r['coded'] for r in group)})")
        print(f"every country in {path}")
        return 0

    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    kinds = tuple(args.kinds)
    if args.index:
        # Divisions whole plus the --type base types; with --theme base, only those types.
        objects = [] if args.theme != THEME else listing(session, args.release, THEME)
        objects += listing(session, args.release, "base", kinds) if kinds else []
        count, missing = write_index(objects, args.release, args.dest)
        print(f"indexed {count} files in {Path(args.dest) / f'release/{args.release}' / INDEX}; "
              f"{len(missing)} missing")
        for key in missing:
            print(f"  missing {key}")
        return 1 if missing else 0
    if args.pull:
        return pull(session, args.release, args.theme, args.dest, kinds)
    latest = releases(session)
    objects = listing(session, args.release, args.theme, kinds)
    have = [o for o in objects if is_present(o, args.dest)]
    print(f"release {args.release} ({'latest' if latest and latest[-1] == args.release else 'latest is ' + latest[-1]}): "
          f"{len(objects)} objects, {sum(o.size for o in objects) / 1e9:.2f} GB; "
          f"{len(have)} present in {local_dir(args.dest, args.release, args.theme)}")
    for kind in kinds:
        these = [o for o in objects if o.key.startswith(prefix(args.release, args.theme, kind))]
        print(f"  type={kind}: {len(these)} objects, {sum(o.size for o in these) / 1e9:.2f} GB, "
              f"{sum(is_present(o, args.dest) for o in these)} present")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
