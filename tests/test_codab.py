"""The COD-AB reader's name handling, and the pins that keep the mirror one edition."""

import pytest

from src import codab


def test_native_name_is_the_first_name_not_in_english():
    iraq = {"adm1_name": "Al-Najaf", "lang": "en", "adm1_name1": "النجف", "lang1": "ar"}
    assert codab.native_name(iraq) == "النجف"
    assert codab.english_name(iraq) == "Al-Najaf"


def test_a_country_with_one_non_english_name_uses_it_for_both():
    madagascar = {"adm1_name": "Analamanga", "lang": "fr", "adm1_name1": None, "lang1": None}
    assert codab.native_name(madagascar) == "Analamanga"
    assert codab.english_name(madagascar) == "Analamanga"


def test_english_only_rows_repeat_the_english_name():
    south_sudan = {"adm1_name": "Jonglei", "lang": "en", "adm1_name1": float("nan"), "lang1": float("nan")}
    assert codab.native_name(south_sudan) == "Jonglei"


def test_the_edition_is_the_original_geometry_never_the_edge_matched():
    assert codab.FILE.endswith("_original_latest.gdb.zip")


class _Session:
    """Answers the geodatabase's URL with ``body`` and the metadata table's with a header."""

    def __init__(self, body: bytes):
        self.body = body

    def get(self, url, **kwargs):
        body = self.body if url == codab.URL else b"country_iso3\n"

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def raise_for_status(self):
                pass

            def iter_content(self, n):
                yield body
        return Response()


def test_the_edition_is_pinned_by_its_size(tmp_path, monkeypatch):
    monkeypatch.setattr(codab, "FILE_BYTES", len(b"the pinned edition"))
    with pytest.raises(RuntimeError, match="different edition"):
        codab.pull(tmp_path, session=_Session(b"a republished, longer edition"))
    assert not codab.is_present(tmp_path)
    assert codab.pull(tmp_path, session=_Session(b"the pinned edition")) == codab.path(tmp_path)
    assert codab.is_present(tmp_path)
    codab.path(tmp_path).write_bytes(b"cut short")
    assert not codab.is_present(tmp_path)


def test_the_request_names_no_person():
    assert "@" not in codab.USER_AGENT
