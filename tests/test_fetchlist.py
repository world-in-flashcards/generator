"""The fetch lists: written from a trace and the mirrors' indexes, never dropped on a warm trace, checked against the disk."""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from src import citations, datasets, fetchlist, safewrite

GADM = "data/boundaries/gadm41_SWE.gpkg"


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A datasets folder and a data checkout of a few rows, in place of the project's."""
    data, tables = tmp_path / "datasets", tmp_path / "tables"
    monkeypatch.setenv(datasets.ENV, str(data))
    monkeypatch.setenv(datasets.TABLES_ENV, str(tables))
    monkeypatch.setattr(safewrite, "NOTES_ROOT", tables.resolve())
    monkeypatch.setattr(fetchlist, "MIRRORS", tuple(
        m for m in fetchlist.MIRRORS if m.path in ("audio/sources.tsv", "web/index.tsv", fetchlist.READER)))
    fetchlist._LISTED.clear()

    def put(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="")
    put(data / "audio/sources.tsv", "﻿file\tsource\nSWE-pa1.mp3\thttps://x.example/1\nSWE-pa2.mp3\thttps://x.example/2\n")
    put(data / "web/index.tsv", "sha\turl\ttitle\twhy\n1111111111111111\thttps://a.example\tRoom #4\tthe flag\n"
                                "2222222222222222\thttps://b.example\tB\tthe arms\n")
    put(data / fetchlist.READER, "scope\tkind\twiki\ttitle\tpageid\trevid\tfile\twhy\tstatus\tredirected_from\n"
                                 "\treader\ten\tKingdom of Sweden\t7\t70\t\tredirects to Sweden\tstored\t\n")
    put(data / "wikipedia/en/7.json", json.dumps({"title": "Sweden", "revid": 70, "redirected_from": "Sverige"}))
    put(data / "wikipedia/en/8@80.json", json.dumps({"title": "Norway", "revid": 80}))
    put(data / "boundaries/gadm41_SWE.gpkg", "polygons")
    put(tables / "regions.tsv", "code\t#why\nSWE\tplaceEng: web:1111111111111111, wiki:en:7@70 ;; note: wiki:en:8@80\n")
    return data, tables


def trace(tmp_path, *labels) -> Path:
    lines = ["kind\tlabel\tpath\tis_file\tbytes\tprocesses\tvia"]
    lines += [f"read\t{label}\tx\t1\t1\t1\topen" for label in labels]
    (tmp_path / "reads.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return tmp_path / "reads.tsv"


def flags(tables, path) -> dict[str, str]:
    rows = fetchlist.read_table(tables / "mirrors" / path)[1]
    return {r.get("file") or r["sha"]: r["needed"] for r in rows}


def test_an_update_flags_what_a_build_opens_and_what_a_table_cites(home, tmp_path):
    _data, tables = home
    assert fetchlist.update(trace(tmp_path, GADM, "data/audio/swe-pa1.mp3"), cold=True, apply=True) == 0
    assert flags(tables, "audio/sources.tsv") == {"SWE-pa1.mp3": "build", "SWE-pa2.mp3": ""}
    assert flags(tables, "web/index.tsv") == {"1111111111111111": "cited", "2222222222222222": ""}
    row, = fetchlist.current_files()
    assert (row["file"], row["how"], row["bytes"]) == (GADM, "url", "8")
    assert row["address"].endswith("/gadm41_SWE.gpkg") and len(row["sha256"]) == 64
    assert fetchlist.check() == []


def test_a_cited_page_no_index_names_gets_a_row_and_its_title_back(home, tmp_path):
    data, tables = home
    fetchlist.update(None, cold=False, apply=True)
    # The row that names no file is a lookup's record, not the page's row.
    rows = {r["pageid"]: r for r in fetchlist.read_table(data / fetchlist.READER)[1] if r["file"]}
    assert (rows["7"]["title"], rows["7"]["scope"], rows["7"]["redirected_from"]) == ("Sweden", "SWE", "Sverige")
    assert rows["8"]["file"] == "en/8@80.json"                       # only a kept revision is on disk
    (tables / "mirrors/wikipedia/index.tsv").write_text("wiki\ttitle\tpageid\trevid\tfile\n", encoding="utf-8")
    links = citations.Resolver.load().links("wiki:en:8@80; https://en.wikipedia.org/wiki/Sverige")
    assert links == [("Norway (en.wikipedia)", "https://en.wikipedia.org/w/index.php?oldid=80"),
                     ("Sweden (en.wikipedia)", "https://en.wikipedia.org/w/index.php?oldid=70")]
    fetchlist.update(None, cold=False, apply=True)
    assert len(fetchlist.read_table(data / fetchlist.READER)[1]) == 3   # each once, beside the lookup


def test_only_a_cold_trace_drops_a_file(home, tmp_path):
    _data, tables = home
    fetchlist.update(trace(tmp_path, GADM, "data/audio/SWE-pa1.mp3"), cold=True, apply=True)
    warm = trace(tmp_path, "data/audio/SWE-pa2.mp3")
    fetchlist.update(warm, cold=False, apply=True)
    assert [r["file"] for r in fetchlist.current_files()] == [GADM]
    assert set(flags(tables, "audio/sources.tsv").values()) == {"build"}
    fetchlist.update(warm, cold=True, apply=True)
    assert fetchlist.current_files() == []
    assert flags(tables, "audio/sources.tsv") == {"SWE-pa1.mp3": "", "SWE-pa2.mp3": "build"}


def test_the_check_names_every_disagreement(home, tmp_path):
    data, tables = home
    fetchlist.update(trace(tmp_path, GADM), cold=True, apply=True)
    (data / "boundaries/gadm41_SWE.gpkg").write_text("polygonz", encoding="utf-8")
    with (data / "web/index.tsv").open("a", encoding="utf-8") as handle:
        handle.write("3333333333333333\thttps://c.example\tC\tthe seal\n")
    (data / "audio/SWE-pa1.mp3").write_text("x", encoding="utf-8")
    problems = "\n".join(fetchlist.check(trace(tmp_path, "data/audio/SWE-pa1.mp3", "data/codab/x.gdb")))
    assert "mirrors/web/index.tsv: behind" in problems
    assert f"{GADM}: its hash moved" in problems
    assert "data/audio/SWE-pa1.mp3: read by a build, on no list" in problems
    assert "data/codab/x.gdb: read by a build, on no list" in problems
    assert fetchlist.check(hash_files=False) == ["mirrors/web/index.tsv: behind the mirror's index or the tables' cites"]


def test_the_check_opens_the_archive_a_listed_file_is_inside(home):
    data, tables = home
    archive, member = "data/boundaries/World_EEZ_v12_x.zip", "World_EEZ_v12_x/zones.gpkg"
    with zipfile.ZipFile(data / "boundaries/World_EEZ_v12_x.zip", "w") as held:
        held.writestr(member, "zones")
    row = {"file": f"data/boundaries/{member}", "how": "member", "address": archive, "bytes": "5", "sha256": "0" * 64,
           "dataset": "D", "licence": "L"}
    for name, right in ((member, True), ("zones.gpkg", False)):
        (tables / fetchlist.LIST).write_text(fetchlist.render(fetchlist.LIST_COLUMNS, [{**row, "member": name}]),
                                             encoding="utf-8")
        said = [p for p in fetchlist.check(hash_files=False) if "holds no such" in p]
        assert bool(said) is not right


def test_a_file_of_unknown_origin_or_a_lost_cite_writes_nothing(home, tmp_path):
    data, tables = home
    (data / "boundaries/mystery.gpkg").write_text("x", encoding="utf-8")
    assert fetchlist.update(trace(tmp_path, "data/boundaries/mystery.gpkg"), cold=True, apply=True) == 1
    (tables / "regions.tsv").write_text("code\t#why\nSWE\tplaceEng: wiki:en:99@1\n", encoding="utf-8")
    assert fetchlist.update(None, cold=False, apply=True) == 1
    assert not (tables / "mirrors").exists() and not (tables / fetchlist.LIST).exists()


def test_a_reason_with_a_working_label_is_not_published_and_a_served_title_is(home, tmp_path):
    data, tables = home
    assert fetchlist.compose_mirrors().problems == []                # `Room #4` is the page's own title
    (data / "web/index.tsv").write_text("sha\turl\ttitle\twhy\n1111111111111111\thttps://a.example\tA\tbatch 3\n",
                                        encoding="utf-8")
    assert fetchlist.update(None, cold=False, apply=True) == 1
    with pytest.raises(safewrite.ProcessText):
        safewrite.write_text(tables / "mirrors/web/index.tsv", "sha\ttitle\twhy\n1\tA\tfor #62\n")


def test_an_authors_e_mail_address_is_not_published(home):
    data, tables = home
    path = data / "audio/sources.tsv"
    path.write_text("file\tcredit\nSWE-pa1.mp3\tA. Singer (a.singer@mail.example.com)\nSWE-pa2.mp3\tB @handle\n", encoding="utf-8")
    assert fetchlist.update(None, cold=False, apply=True) == 0
    rows = fetchlist.read_table(tables / "mirrors/audio/sources.tsv")[1]
    assert [r["credit"] for r in rows] == ["A. Singer (an e-mail address)", "B @handle"]
    assert "a.singer@" in path.read_text(encoding="utf-8")


def test_every_listed_source_has_an_address():
    for label, how in ((GADM, "url"), ("data/boundaries/ne_10m_lakes/ne_10m_lakes.dbf", "url"),
                       ("data/boundaries/geoboundaries/geoBoundaries-BEL-ADM0.geojson", "url"),
                       ("data/boundaries/World_EEZ_v12_20231025_LR.zip", "hand"),
                       ("data/marine/iho_sea_areas/World_Seas_IHO_v3.zip", "hand"),
                       ("data/hydrolakes_inbox/HydroLAKES_polys_v10.gdb.zip", "hand"),
                       ("data/marine/gazetteer/geometries/18005.jsonld", "url"),
                       ("data/boundaries/ne_10m_geography_marine_polys/ne_10m_geography_marine_polys.shp", "url"),
                       ("data/boundaries/World_EEZ_v12_20231025_LR/eez_v12_lowres.gpkg", "member"),
                       ("data/codab/global_admin_boundaries_original_latest.gdb.zip", "hand"),
                       ("data/boundaries/worldbank/World Bank Official Boundaries - Admin 0.gpkg", "hand")):
        source = fetchlist.source_of(label)
        assert source.how == how and source.address and source.licence
        if how == "member":                                                  # its whole name inside the zip
            assert source.member == label.removeprefix("data/boundaries/")
    assert fetchlist.source_of("data/boundaries/unknown.gpkg") is None
    assert not fetchlist.listable("data/boundaries/ne_10m_lakes.zip")        # opened for its hash alone
    assert not fetchlist.listable("data/commons/SWE-f1.svg") and not fetchlist.listable("data/wikipedia/en/7.json")


def test_links_come_from_the_published_indexes_and_their_absence_stops_the_run(home):
    with pytest.raises(FileNotFoundError, match="no published mirror indexes"):
        citations.Resolver.load()


def test_a_stored_page_a_build_reads_is_listed_from_its_address(home):
    """The currencies read ISO 4217 List One from the web store: its file is listed with the page's address, put in
    place by the fetcher only while the page is still the stored one."""
    data, _tables = home
    (data / "web/1111111111111111.raw").write_bytes(b"<ISO_4217/>")
    source = fetchlist.source_of("data/web/1111111111111111.raw")
    assert (source.how, source.address, source.dataset) == ("url", "https://a.example", "Room #4")
    assert fetchlist.listable("data/web/1111111111111111.raw")
    assert fetchlist.source_of("data/web/3333333333333333.raw") is None          # no index row: nothing says where
    assert fetchlist.source_of("data/web/1111111111111111.json") is None         # the store's own record, no page
