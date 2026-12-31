"""Uploads a release that `src.publish` wrote, and says which release a site shows.

    uv run --with boto3 python -m src.upload                       # what would go up; changes nothing
    uv run --with boto3 python -m src.upload --apply               # uploads the release, and points the test site at it
    uv run --with boto3 python -m src.upload --point <id> --site live --apply     # a release that is up already

It signs in with the profile AWS_PROFILE names (``aws sso login`` first). In the bucket::

    media/<sha256>.<ext>, releases/<id>/...     shared by both sites, never changed once there
    current-test.json, current.json             {"release": "<id>"}: what the test site and the live site show

**The order keeps a visitor from ever seeing half a release**: the files, then the release's pages, then a count of what the
bucket holds against what the release names, and the pointer last. Only what the bucket does not hold goes up, so a run cut
off goes on where it stopped. Nothing is ever deleted. Only the files the release names go up: a release folder on disk may
hold pictures of an older deck.
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .publish import LOCAL

BUCKET, REGION = "world-in-flashcards", "eu-north-1"
POINTERS = {"test": "current-test.json", "live": "current.json"}
TYPES = {".json": "application/json; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp",
         ".mp3": "audio/mpeg"}
FOREVER, A_MINUTE = "public, max-age=31536000, immutable", "public, max-age=60"
UPLOADERS = 16


class UploadError(Exception):
    """Something that keeps a site from being pointed at a release."""


def held(s3, prefix: str) -> dict[str, int]:
    """``key -> size`` of what the bucket holds under a prefix."""
    pages = s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=prefix)
    return {item["Key"]: item["Size"] for page in pages for item in page.get("Contents", [])}


def wanted(folder: Path, release: str) -> tuple[dict[str, Path], dict[str, Path]]:
    """``key -> file`` of the media a release names, and of its own pages."""
    root = folder / "releases" / release
    if not (root / "media.json").exists():
        raise UploadError(f"no release {release} in {folder}")
    named = set(json.loads((root / "media.json").read_text(encoding="utf-8")).values())
    media = {key: folder / key for key in sorted(named)}
    if absent := [key for key, path in media.items() if not path.exists()]:
        raise UploadError(f"{len(absent)} files the release names are not on this disk: {absent[:3]}")
    pages = {f"releases/{release}/{path.relative_to(root).as_posix()}": path for path in sorted(root.rglob("*")) if path.is_file()}
    if unknown := {path.suffix for path in [*media.values(), *pages.values()]} - set(TYPES):
        raise UploadError(f"no content type is known for {sorted(unknown)}")
    return media, pages


def missing(files: dict[str, Path], there: dict[str, int]) -> dict[str, Path]:
    return {key: path for key, path in files.items() if there.get(key) != path.stat().st_size}


def send(s3, files: dict[str, Path], log=print) -> None:
    def one(item: tuple[str, Path]) -> None:
        key, path = item
        s3.put_object(Bucket=BUCKET, Key=key, Body=path.read_bytes(), ContentType=TYPES[path.suffix], CacheControl=FOREVER,
                      StorageClass="INTELLIGENT_TIERING")

    with ThreadPoolExecutor(UPLOADERS) as pool:
        for done, _ in enumerate(pool.map(one, files.items()), 1):
            if done % 1000 == 0:
                log(f"  {done} of {len(files)}")


def upload(s3, folder: Path, release: str, apply: bool, log=print) -> None:
    media, pages = wanted(folder, release)
    for name, files, prefix in (("media", media, "media/"), ("pages", pages, f"releases/{release}/")):
        new = missing(files, held(s3, prefix))
        log(f"{name}: {len(files)} files, {len(new)} to upload, {sum(p.stat().st_size for p in new.values()) / 1e6:.1f} MB")
        if apply and new:
            send(s3, new, log)
            if left := missing(new, held(s3, prefix)):
                raise UploadError(f"{len(left)} {name} files did not arrive: {list(left)[:3]}")


def point(s3, release: str, site: str, apply: bool, log=print) -> None:
    """Lets a site show a release, once everything the release names is in the bucket."""
    if apply:
        prefix = f"releases/{release}/"
        pages = held(s3, prefix)
        if not {prefix + name for name in ("index.json", "maps.json", "media.json")} <= set(pages):
            raise UploadError(f"the bucket does not hold release {release}")
        named = json.loads(s3.get_object(Bucket=BUCKET, Key=prefix + "media.json")["Body"].read())
        if absent := set(named.values()) - set(held(s3, "media/")):
            raise UploadError(f"the bucket lacks {len(absent)} files that release {release} names")
        s3.put_object(Bucket=BUCKET, Key=POINTERS[site], Body=json.dumps({"release": release}).encode(),
                      ContentType=TYPES[".json"], CacheControl=A_MINUTE, StorageClass="INTELLIGENT_TIERING")
    log(f"the {site} site {'shows' if apply else 'would show'} {release}")


def main(argv: list[str] | None = None, s3=None) -> int:
    ap = argparse.ArgumentParser(prog="upload", description=__doc__.split("\n\n")[0])
    ap.add_argument("--from", dest="folder", type=Path, default=LOCAL, help="the release folder (default: ../website/local-release)")
    ap.add_argument("--release", help="the release to upload (default: the one the folder's current.json names)")
    ap.add_argument("--point", metavar="ID", help="upload nothing: point the site at a release the bucket holds")
    ap.add_argument("--site", choices=POINTERS, default="test")
    ap.add_argument("--apply", action="store_true", help="do it; without it nothing changes")
    args = ap.parse_args(argv)
    if s3 is None:
        import boto3
        from botocore.config import Config

        s3 = boto3.client("s3", region_name=REGION, config=Config(max_pool_connections=UPLOADERS))
    try:
        release = args.point or args.release or json.loads((args.folder / "current.json").read_text(encoding="utf-8"))["release"]
        if not args.point:
            upload(s3, args.folder, release, args.apply)
        point(s3, release, args.site, args.apply)
    except UploadError as error:
        print(f"upload: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
