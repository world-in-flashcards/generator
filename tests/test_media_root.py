"""The pictures' root (`src/datasets.py`; ruled 2026-11-24 by Jens Nordmark (@nordmarj): the full picture set in the
private media repo, a sibling checkout pinned in `media.lock`). The old paths stay the pictures' names."""
from pathlib import Path

import pytest

from src import datalock, datasets


@pytest.fixture()
def media(tmp_path, monkeypatch):
    monkeypatch.setenv(datasets.MEDIA_ENV, str(tmp_path / "media"))
    monkeypatch.setenv(datasets.ENV, str(tmp_path / "datasets"))
    return tmp_path


def test_each_picture_name_reads_its_media_folder(media, monkeypatch):
    monkeypatch.chdir(datasets.REPO)
    root = media / "media"
    assert datasets.resolve("assets/media/SWE-f1.svg") == root / "checked" / "SWE-f1.svg"
    for layer in ("commons", "government", "reconstructed", "fotw_images", "government_inbox"):
        assert datasets.resolve(f"data/{layer}/X-e1.png") == root / layer / "X-e1.png"
        assert datasets.path(layer) == root / layer
        assert datasets.path(layer, "sources.tsv") == root / layer / "sources.tsv"


def test_other_data_stays_in_the_datasets_root(media):
    assert datasets.resolve("data/boundaries/x.zip") == media / "datasets" / "boundaries" / "x.zip"
    assert datasets.path("commons_store") == media / "datasets" / "commons_store"
    assert datasets.path("government_store", "index.tsv") == media / "datasets" / "government_store" / "index.tsv"


def test_a_label_names_the_picture_as_the_tables_do(media):
    root = media / "media"
    assert datasets.label(root / "checked" / "SWE-f1.svg") == "assets/media/SWE-f1.svg"
    assert datasets.label(root / "commons" / "X-e1.png") == "data/commons/X-e1.png"
    assert datasets.label(root / "fotw_images" / "a.gif") == "data/fotw_images/a.gif"


def test_assets_media_elsewhere_stays_relative(media, monkeypatch):
    """A test's own `assets/media` in a temporary tree keeps it, as `assets/notes` does."""
    monkeypatch.chdir(media)
    assert datasets.resolve("assets/media/X-f1.png") == Path("assets/media/X-f1.png")
    assert datasets.under(media, "assets/media") == media / "assets/media"


def test_under_this_repository_reads_the_media_root(media):
    assert datasets.under(datasets.REPO, "assets/media") == media / "media" / "checked"
    assert datasets.under(datasets.REPO, "data/reconstructed") == media / "media" / "reconstructed"


def test_media_lock_pins_a_commit():
    assert datalock.pinned(datalock.MEDIA_LOCK) is not None, "media.lock pins no commit"


def test_a_media_state_names_its_checkout():
    sha = "a" * 40
    s = datalock.State(sha, "b" * 40, False, datalock.MEDIA)
    assert "media checkout" in s.problem and "media.lock" in s.problem
    assert "no media commit" in datalock.State(None, sha, False, datalock.MEDIA).problem
