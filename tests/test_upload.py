"""Uploading a release (`src/upload.py`), against a bucket kept in memory."""

import io
import json

import pytest

from src import upload

RELEASE = "2026-12-28-00000000"


class Bucket:
    def __init__(self):
        self.objects, self.log, self.lose = {}, [], None

    def get_paginator(self, _name):
        return self

    def paginate(self, Bucket, Prefix):
        found = [{"Key": key, "Size": len(put["Body"])} for key, put in sorted(self.objects.items()) if key.startswith(Prefix)]
        return [{"Contents": found[:1]}, {"Contents": found[1:]}, {}]

    def put_object(self, **put):
        self.log.append(put["Key"])
        if put["Key"] != self.lose:
            self.objects[put["Key"]] = put

    def get_object(self, Bucket, Key):
        return {"Body": io.BytesIO(self.objects[Key]["Body"])}


@pytest.fixture
def site(tmp_path):
    def file(path, blob):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_bytes(blob)

    file("media/a.svg", b"<svg/>")
    file("media/b.mp3", b"sound")
    file("media/old.png", b"a picture no longer shown")
    file(f"releases/{RELEASE}/media.json", json.dumps({"A-m.svg": "media/a.svg", "A-a.mp3": "media/b.mp3"}).encode())
    file(f"releases/{RELEASE}/index.json", b"{}")
    file(f"releases/{RELEASE}/maps.json", b"{}")
    file(f"releases/{RELEASE}/thumbs/T1.webp", b"small")
    file("current.json", json.dumps({"release": RELEASE}).encode())
    return tmp_path


def run(site, s3, *args):
    return upload.main(["--from", str(site), *args], s3=s3)


def test_a_dry_run_changes_nothing(site, capsys):
    s3 = Bucket()
    assert run(site, s3) == 0
    assert s3.log == [] and "2 to upload" in capsys.readouterr().out


def test_the_pointer_goes_last_and_an_unnamed_file_never(site):
    s3 = Bucket()
    assert run(site, s3, "--apply") == 0
    assert s3.log[-1] == "current-test.json" and "current.json" not in s3.log
    assert "media/old.png" not in s3.log
    assert max(s3.log.index(k) for k in s3.log if k.startswith("media/")) < min(s3.log.index(k) for k in s3.log if k.startswith("rel"))
    assert json.loads(s3.objects["current-test.json"]["Body"]) == {"release": RELEASE}
    assert s3.objects["media/a.svg"]["ContentType"] == "image/svg+xml" and "immutable" in s3.objects["media/a.svg"]["CacheControl"]
    assert "immutable" not in s3.objects["current-test.json"]["CacheControl"]


def test_a_second_run_uploads_only_what_is_missing(site):
    s3 = Bucket()
    run(site, s3, "--apply")
    del s3.objects["media/b.mp3"]
    s3.log.clear()
    assert run(site, s3, "--apply") == 0
    assert s3.log == ["media/b.mp3", "current-test.json"]


def test_a_file_that_does_not_arrive_leaves_the_pointer(site, capsys):
    s3 = Bucket()
    s3.lose = "media/b.mp3"
    assert run(site, s3, "--apply") == 1
    assert "current-test.json" not in s3.objects and "did not arrive" in capsys.readouterr().err


def test_a_site_is_pointed_only_at_a_whole_release(site, capsys):
    s3 = Bucket()
    assert run(site, s3, "--point", RELEASE, "--site", "live", "--apply") == 1
    run(site, s3, "--apply")
    del s3.objects["media/a.svg"]
    assert run(site, s3, "--point", RELEASE, "--site", "live", "--apply") == 1
    assert "lacks 1 files" in capsys.readouterr().err and "current.json" not in s3.objects
    run(site, s3, "--apply")
    s3.log.clear()
    assert run(site, s3, "--point", RELEASE, "--site", "live", "--apply") == 0
    assert s3.log == ["current.json"]


def test_a_named_file_not_on_this_disk_stops_the_run(site, capsys):
    (site / "media/a.svg").unlink()
    s3 = Bucket()
    assert run(site, s3, "--apply") == 1
    assert s3.log == [] and "not on this disk" in capsys.readouterr().err
