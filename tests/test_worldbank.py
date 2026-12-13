"""The World Bank boundaries reader, on a fixture shaped like the release, and the pins on the mirror."""

import geopandas as gpd
import pytest
from shapely.geometry import box

from src import worldbank


def _admin1(tmp_path):
    rows = [
        ("UKR", "UKR", "Ukraine", "Autonomous Republic of Crimea", "UKR001", box(32, 44, 36, 46)),
        ("UKR", "UKR", "Ukraine", "Sevastopol", "UKR020", box(33.3, 44.4, 33.8, 44.8)),
        ("XKX", "XKX", "Kosovo", "Prishtinë", "XKX006", box(20.9, 42.5, 21.4, 42.9)),
        # Two rows under one code are one unit, as every reader here treats a repeated code.
        ("GEO", "GEO", "Georgia", "Adjara (Adjaria) Autonomous Republic", "GEO002", box(41.5, 41.5, 42.0, 41.8)),
        ("GEO", "GEO", "Georgia", "Adjara (Adjaria) Autonomous Republic", "GEO002", box(42.0, 41.5, 42.5, 41.8)),
    ]
    frame = gpd.GeoDataFrame(
        {"ISO_A3": [r[0] for r in rows], "ISO_A2": ["", "", "", "", ""], "WB_A3": [r[1] for r in rows],
         "WB_REGION": ["ECA"] * 5, "WB_STATUS": ["Member State"] * 5, "NAM_0": [r[2] for r in rows],
         "NAM_1": [r[3] for r in rows], "ADM1CD_c": [r[4] for r in rows]},
        geometry=[r[5] for r in rows], crs="EPSG:4326")
    target = tmp_path / worldbank.ADMIN1
    frame.to_file(target, driver="GPKG", engine="pyogrio")
    return target


def test_admin1_reads_one_country_in_place(tmp_path):
    units = worldbank.read_admin1_file(_admin1(tmp_path), "ukr")
    assert list(units["code"]) == ["UKR001", "UKR020"]
    assert list(units["name"]) == ["Autonomous Republic of Crimea", "Sevastopol"]
    assert units.crs.to_epsg() == 4326


def test_our_kosovo_code_reads_the_world_banks(tmp_path):
    assert list(worldbank.read_admin1_file(_admin1(tmp_path), "KOS")["code"]) == ["XKX006"]


def test_a_repeated_code_is_one_unit(tmp_path):
    adjara = worldbank.read_admin1_file(_admin1(tmp_path), "GEO")
    assert list(adjara["code"]) == ["GEO002"]
    assert adjara.geometry.iloc[0].bounds == (41.5, 41.5, 42.5, 41.8)


def test_a_country_with_no_units_is_empty_not_an_error(tmp_path):
    # Taiwan is drawn as China's CHN032 and Northern Cyprus inside Cyprus's districts.
    assert worldbank.read_admin1_file(_admin1(tmp_path), "TWN").empty


def test_a_code_that_is_not_alpha3_is_refused(tmp_path):
    with pytest.raises(ValueError):
        worldbank.read_admin1_file(_admin1(tmp_path), "UKR' OR '1'='1")


def test_a_missing_mirror_says_how_to_pull(tmp_path):
    with pytest.raises(FileNotFoundError, match="--pull"):
        worldbank.read_admin1("UKR", tmp_path)


def test_every_pinned_file_is_on_the_catalogue_and_history_is_kept_apart():
    for name, (url, size, digest) in {**worldbank.FILES, **worldbank.HISTORY_FILES}.items():
        assert url.startswith("https://datacatalogfiles.worldbank.org/ddh-published/0038272/"), name
        assert size > 0 and len(digest) == 64 and int(digest, 16) >= 0, name
    # The pre-version-3 resources (DR00466xx) are kept apart, under history/, never mixed into FILES.
    assert not any("/DR00466" in url for url, _, _ in worldbank.FILES.values())
    assert all(n.startswith("history/") and "/DR00466" in url for n, (url, _, _) in worldbank.HISTORY_FILES.items())


def _pin(monkeypatch, body: bytes, size: int | None = None, digest: str | None = None) -> str:
    import hashlib

    name = "pinned.gpkg"
    monkeypatch.setattr(worldbank, "FILES", {name: ("https://example.invalid/pinned.gpkg", len(body) if size is None
                                                     else size, digest or hashlib.sha256(body).hexdigest())})
    monkeypatch.setattr(worldbank, "HISTORY_FILES", {})
    return name


class _Session:
    def __init__(self, body: bytes):
        self.body = body

    def get(self, url, **kwargs):
        body = self.body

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


def test_a_file_is_accepted_only_at_its_pinned_size_and_hash(tmp_path, monkeypatch):
    name = _pin(monkeypatch, b"version three")
    assert worldbank.check(tmp_path) == {name: "missing"}
    (tmp_path / name).write_bytes(b"version three")
    assert worldbank.check(tmp_path) == {name: "ok"} and worldbank.is_present(name, tmp_path)
    (tmp_path / name).write_bytes(b"version four, longer")
    assert worldbank.check(tmp_path) == {name: "size"} and not worldbank.is_present(name, tmp_path)
    (tmp_path / name).write_bytes(b"version 3 too")                     # the same size, other bytes
    assert worldbank.check(tmp_path) == {name: "sha256"}


def test_a_download_of_another_size_or_hash_is_refused(tmp_path, monkeypatch):
    name = _pin(monkeypatch, b"version three")
    with pytest.raises(RuntimeError, match="different version"):
        worldbank.pull(tmp_path / "a", session=_Session(b"version four, longer"))
    assert not (tmp_path / "a" / name).exists()
    with pytest.raises(RuntimeError, match="SHA-256 differs"):
        worldbank.pull(tmp_path / "b", session=_Session(b"version 3 too"))     # the same size, other bytes
    assert worldbank.pull(tmp_path / "c", session=_Session(b"version three")) == [tmp_path / "c" / name]


def test_the_request_names_no_person():
    assert "@" not in worldbank.USER_AGENT


def _admin0_all(tmp_path):
    rows = [
        ("UKR", "UKR_01", "Ukraine", "Member State", "UKR", box(22, 44, 40, 52)),
        ("ESP", "ESP_01", "Ceuta (Sp.)", "Territory", "ESP", box(-5.4, 35.8, -5.2, 35.95)),
        (None, None, "Jammu and Kashmir", worldbank.NDLSA_STATUS, "IND", box(73, 32, 80, 36)),
        (None, None, "Jammu and Kashmir", worldbank.NDLSA_STATUS, "PAK", box(72, 33, 76, 37)),
        (None, None, "Kauirik\r\n", worldbank.NDLSA_STATUS, None, box(78.5, 31.8, 78.8, 32.0)),
        ("ESH", None, "Western Sahara", worldbank.NDLSA_STATUS, None, box(-17, 21, -8.7, 27.7)),
    ]
    frame = gpd.GeoDataFrame(
        {"ISO_A3": [r[0] for r in rows], "ISO_A2": [None] * 6, "WB_A3": [r[0] for r in rows],
         "WB_STATUS": [r[3] for r in rows], "SOV_ISO_A3": [r[4] for r in rows], "SOV_NAME": [None] * 6,
         "NAM_0": [r[2] for r in rows], "CONTINENT": [None] * 6, "WB_REGION": [None] * 6,
         "WB_INCOME": [None] * 6, "ADM0CD_c": [r[1] for r in rows]},
        geometry=[r[5] for r in rows], crs="EPSG:4326")
    target = tmp_path / worldbank.ADMIN0_ALL
    frame.to_file(target, driver="GPKG", engine="pyogrio")
    return target


def test_every_admin0_and_ndlsa_row_has_a_unique_label(tmp_path):
    rows = worldbank.read_admin0_all_file(_admin0_all(tmp_path))
    assert list(rows["unit"]) == ["UKR_01", "ESP_01", "NDLSA Jammu and Kashmir (IND)",
                                  "NDLSA Jammu and Kashmir (PAK)", "NDLSA Kauirik", "NDLSA Western Sahara"]
    # The two halves of Kashmir share a name and are told apart only by who administers them.
    assert list(rows["sovereign"][2:4]) == ["IND", "PAK"]
    assert rows["iso3"].iloc[5] == "ESH" and rows["iso3"].iloc[2] == ""
