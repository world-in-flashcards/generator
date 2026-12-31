import hashlib

import pytest

from src import datasets, overture

PAGE = """<?xml version="1.0" encoding="UTF-8"?>
<ListBucketResult><Name>overturemaps-us-west-2</Name>
<Contents><Key>release/R/theme=divisions/type=division/part-0.parquet</Key><Size>12</Size>
<ETag>&quot;0123abcd-3&quot;</ETag></Contents>
<Contents><Key>release/R/theme=divisions/type=division_area/part-0.parquet</Key><Size>5</Size>
<ETag>&quot;5d41402abc4b2a76b9719d911017c592&quot;</ETag></Contents>
<IsTruncated>true</IsTruncated><NextContinuationToken>abc==</NextContinuationToken>
</ListBucketResult>"""


def test_a_listing_page_yields_objects_and_the_next_token():
    objects, token = overture.parse_listing(PAGE)
    assert [o.size for o in objects] == [12, 5]
    assert objects[0].multipart and not objects[1].multipart
    assert objects[1].etag == "5d41402abc4b2a76b9719d911017c592"
    assert token == "abc=="
    assert overture.parse_listing("<ListBucketResult></ListBucketResult>") == ([], None)


class FakeResponse:
    def __init__(self, body: bytes, status: int = 200):
        self.body, self.status_code = body, status

    def raise_for_status(self):
        pass

    def iter_content(self, size):
        yield self.body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeSession:
    def __init__(self, body: bytes, honour_range: bool = True):
        self.body, self.honour_range, self.calls = body, honour_range, []

    def get(self, url, headers=None, stream=False, timeout=None):
        headers = headers or {}
        self.calls.append(headers)
        if "Range" in headers and self.honour_range:
            start = int(headers["Range"].split("=")[1].rstrip("-"))
            return FakeResponse(self.body[start:], 206)
        return FakeResponse(self.body)


def remote_for(body: bytes, key="release/R/theme=divisions/type=x/p.parquet", multipart=False):
    etag = "abc-2" if multipart else hashlib.md5(body).hexdigest()
    return overture.Remote(key, len(body), etag)


def test_a_partial_download_resumes_from_where_it_stopped(tmp_path):
    body = b"hello world"
    remote = remote_for(body)
    part = tmp_path / (remote.key + ".part")
    part.parent.mkdir(parents=True)
    part.write_bytes(body[:5])
    session = FakeSession(body)
    assert overture.fetch(session, remote, tmp_path) == "md5 ok"
    assert (tmp_path / remote.key).read_bytes() == body
    assert session.calls[0] == {"Range": "bytes=5-"}
    assert not part.exists()


def test_a_server_ignoring_the_range_restarts_rather_than_appends(tmp_path):
    body = b"hello world"
    remote = remote_for(body)
    part = tmp_path / (remote.key + ".part")
    part.parent.mkdir(parents=True)
    part.write_bytes(body[:5])
    assert overture.fetch(FakeSession(body, honour_range=False), remote, tmp_path, sleep=lambda s: None) == "md5 ok"
    assert (tmp_path / remote.key).read_bytes() == body


def test_a_corrupt_download_is_refused_and_not_kept(tmp_path):
    remote = overture.Remote("release/R/theme=divisions/type=x/p.parquet", 5, hashlib.md5(b"other").hexdigest())
    with pytest.raises(RuntimeError, match="checksum mismatch"):
        overture.fetch(FakeSession(b"hello"), remote, tmp_path)
    assert not (tmp_path / remote.key).exists()


def test_a_complete_file_is_not_fetched_again(tmp_path):
    body = b"hello"
    remote = remote_for(body, multipart=True)
    target = tmp_path / remote.key
    target.parent.mkdir(parents=True)
    target.write_bytes(body)
    session = FakeSession(body)
    assert overture.fetch(session, remote, tmp_path) == "present"
    assert session.calls == []


def test_the_query_pattern_points_into_the_pinned_release():
    # The pin moved to 2026-09-23.1 on 2026-10-22 (ruled 2026-10-21 by Jens Nordmark (@nordmarj)); a release bump
    # changes this line on purpose.
    pattern = overture.parquet_glob("division_area")
    assert datasets.label(pattern) == "data/overture/release/2026-09-23.1/theme=divisions/type=division_area/*.parquet"


class ListingSession:
    """Answers a bucket listing per prefix, and serves each object's body."""

    def __init__(self, objects: dict[str, bytes]):
        self.objects, self.prefixes = objects, []

    def get(self, url, params=None, headers=None, stream=False, timeout=None):
        if params is not None:
            self.prefixes.append(params["prefix"])
            body = "".join(f"<Contents><Key>{k}</Key><Size>{len(v)}</Size>"
                           f"<ETag>&quot;{hashlib.md5(v).hexdigest()}&quot;</ETag></Contents>"
                           for k, v in self.objects.items() if k.startswith(params["prefix"]))
            return FakeListing(f"<ListBucketResult>{body}</ListBucketResult>")
        return FakeResponse(self.objects[url.split("/", 3)[3]])


class FakeListing:
    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        pass


BASE = {
    "release/R/theme=base/type=water/part-0.parquet": b"water",
    "release/R/theme=base/type=land/part-0.parquet": b"land",
    "release/R/theme=base/type=land_cover/part-0.parquet": b"land cover, far too big",
}


def test_a_typed_pull_lists_and_mirrors_only_the_types_named(tmp_path):
    session = ListingSession(BASE)
    assert overture.pull(session, "R", "base", tmp_path, ("water", "land")) == 0
    assert session.prefixes == ["release/R/theme=base/type=water/", "release/R/theme=base/type=land/"]
    here = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*.parquet"))
    assert here == ["release/R/theme=base/type=land/part-0.parquet", "release/R/theme=base/type=water/part-0.parquet"]
    assert overture.parquet_glob("water", tmp_path, "R", "base").endswith("theme=base/type=water/*.parquet")


def test_a_typed_pull_leaves_the_divisions_stamp_alone(tmp_path):
    divisions = tmp_path / "release/R" / overture.STAMP
    divisions.parent.mkdir(parents=True)
    divisions.write_text("2026-09-14 divisions\n", encoding="utf-8")
    overture.pull(ListingSession(BASE), "R", "base", tmp_path, ("water", "land"))
    assert divisions.read_text(encoding="utf-8") == "2026-09-14 divisions\n"
    assert "theme=base/type=water/" in (tmp_path / "release/R/PULLED-base-water-land").read_text(encoding="utf-8")
    # The whole divisions theme still stamps where it always has.
    assert overture.stamp_path(tmp_path, "R") == divisions


def test_a_type_that_lists_nothing_is_refused_without_a_stamp(tmp_path):
    assert overture.pull(ListingSession(BASE), "R", "base", tmp_path, ("waters",)) == 1
    assert not list(tmp_path.rglob("PULLED*"))


def test_survey_classes_read_a_different_count_as_a_question_not_a_gain():
    base = dict(ours_level0=True, no_subdivisions=False, ours=12, overture=12, coded=12, same=12)
    assert overture.survey_class(base) == "identical"
    assert overture.survey_class({**base, "same": 10}) == "same-count"
    assert overture.survey_class({**base, "overture": 212, "coded": 212, "same": 0}) == "counts-differ"
    assert overture.survey_class({**base, "no_subdivisions": True, "ours": 0, "overture": 38}) == "refused-here"
    assert overture.survey_class({**base, "ours": 0, "overture": 19}) == "no-first-level-here"
    assert overture.survey_class({**base, "ours_level0": False}) == "not-ours"
    assert overture.survey_class({**base, "overture": 0}) == "none-in-overture"


# --- reading the mirror as a boundary source ----------------------------------------------------

@pytest.fixture(autouse=True)
def no_unheld_ground(monkeypatch):
    """Every release here is synthetic: its Ceuta is a square holding no Perejil, so the cut of 2026-11-12
    (`boundaries.OVERTURE_UNHELD_GROUND`) would raise on it. The cut's guard is for the pinned release, held by
    `tests/test_unheld_ground.py`, and stays on everywhere else."""
    from src import boundaries

    monkeypatch.setattr(boundaries, "OVERTURE_UNHELD_GROUND", {})


def write_release(root, regions):
    """A miniature release: `regions` is (id, country, code, en, local, type, qid, land_wkt, sea_wkt),
    optionally followed by the division's subtype (`region` where absent)."""
    import duckdb

    regions = [tuple(r) if len(r) == 10 else (*r, "region") for r in regions]
    base = root / "overture" / overture.prefix()
    (base / "type=division").mkdir(parents=True)
    (base / "type=division_area").mkdir(parents=True)
    con = duckdb.connect()
    divisions = " UNION ALL ".join(
        f"SELECT '{i}' AS id, '{c}' AS country, '{s}' AS subtype, "
        f"{{'primary': '{loc}', 'common': MAP {{'en': '{en}'}}}} AS names, MAP {{'en': '{t}'}} AS local_type, "
        f"{('NULL' if q is None else repr(q))} AS wikidata"
        for i, c, code, en, loc, t, q, land, sea, s in regions)
    con.execute(f"COPY ({divisions}) TO '{(base / 'type=division' / 'part-0.parquet').as_posix()}' (FORMAT parquet)")
    from shapely import wkt
    areas = []
    for i, c, code, en, loc, t, q, land, sea, s in regions:
        for wkt_text, is_land in ((land, True), (sea, False)):
            if wkt_text:
                areas.append((i, c, code, wkt.loads(wkt_text).wkb, is_land, s))
    con.execute("CREATE TABLE a (division_id VARCHAR, country VARCHAR, region VARCHAR, geometry BLOB, "
                "is_land BOOLEAN, subtype VARCHAR)")
    con.executemany("INSERT INTO a VALUES (?, ?, ?, ?, ?, ?)", areas)
    con.execute(f"COPY (SELECT * FROM a) TO "
                f"'{(base / 'type=division_area' / 'part-0.parquet').as_posix()}' (FORMAT parquet)")
    return root / "boundaries"


SQUARE = "POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))"
SEA = "POLYGON((1 0, 2 0, 2 1, 1 1, 1 0))"


def store_for(data_dir, alpha2=None):
    from src.boundaries import BoundaryStore

    store = BoundaryStore(data_dir, allow_download=False, subdivision_sources={"ESP": "ovt", "NAM": "ovt"})
    store.alpha3_to_alpha2 = lambda: dict(alpha2 or {})

    def no_country_table(iso3):
        raise LookupError(iso3)

    store._country_row = no_country_table  # the parent name and continent are not under test
    return store


def test_overture_regions_are_read_by_code_with_their_land_area_only(tmp_path, monkeypatch):
    # The nation's second-level cards and its other areas are listed from tables of their own and are not under test here.
    monkeypatch.setattr("src.secondlevel.of_country", lambda iso3: [])
    monkeypatch.setattr("src.boundaries.TIER_UNITS", {})
    data = write_release(tmp_path, [
        ("a", "ES", "ES-CE", "Ceuta", "Ceuta", "community", "Q5823", SQUARE, SEA),
        ("b", "ES", "ES-ML", "Melilla", "Melilla", "community", "Q5831", SQUARE, None),
    ])
    store = store_for(data, {"ESP": "ES"})
    frame = store.admin1_ovt("ESP")
    assert list(frame.index) == ["ES-CE", "ES-ML"]
    assert frame.loc["ES-CE", "geometry"].area == 1.0  # the maritime area is not part of it
    codes = [c.value for c in store.adm1_codes("ESP", "ovt")]
    assert codes == ["ES-CE", "ES-ML"]
    record = store.record(store.adm1_codes("ESP", "ovt")[0])
    assert record.name_en == "Ceuta" and record.category == "autonomous city"


def test_an_uncoded_overture_region_is_refused_unless_it_is_named_as_no_unit(tmp_path):
    import pytest

    data = write_release(tmp_path, [
        ("a", "ES", "ES-CE", "Ceuta", "Ceuta", "community", "Q5823", SQUARE, None),
        ("p", "ES", None, "Plazas de Soberanía", "Plazas de Soberanía", "community", "Q191011", SQUARE, None),
    ])
    assert list(store_for(data, {"ESP": "ES"}).admin1_ovt("ESP").index) == ["ES-CE"]

    other = write_release(tmp_path / "second", [
        ("a", "ES", "ES-CE", "Ceuta", "Ceuta", "community", "Q5823", SQUARE, None),
        ("x", "ES", None, "Somewhere New", "Somewhere New", "community", "Q999", SQUARE, None),
    ])
    with pytest.raises(LookupError, match="silently incomplete"):
        store_for(other, {"ESP": "ES"}).admin1_ovt("ESP")


def test_namibia_is_found_although_its_alpha2_reads_as_missing(tmp_path):
    data = write_release(tmp_path, [("n", "NA", "NA-ER", "Erongo", "Erongo", "region", "Q281", SQUARE, None)])
    assert list(store_for(data, {}).admin1_ovt("NAM").index) == ["NA-ER"]


def test_an_uncoded_region_with_an_assigned_code_takes_it(tmp_path):
    # The Negros Island Region: no code in Overture, keyed provisionally on its Wikidata item.
    data = write_release(tmp_path, [
        ("w", "PH", "PH-06", "Western Visayas", "Western Visayas", "region", "Q13665", SQUARE, None),
        ("n", "PH", None, "Negros Island Region", "Negros Island Region", "region", "Q17081785", SQUARE, None),
    ])
    assert list(store_for(data, {"PHL": "PH"}).admin1_ovt("PHL").index) == ["PH-06", "PH-18"]


# --- pieces moved from one unit to another (boundaries.OVERTURE_PIECES_MOVED) -------------------

def _box(x0, y0, x1, y1):
    return f"POLYGON(({x0} {y0}, {x1} {y0}, {x1} {y1}, {x0} {y1}, {x0} {y0}))"


def iraq_like(tmp_path):
    """Sulaymaniyah 0-3, Halabja 3-4 (uncoded, its item assigned a code), and two lower-level
    divisions inside Sulaymaniyah: Bamu 1-2 (not touching Halabja) and the strip 2-3 between them."""
    return write_release(tmp_path, [
        ("su", "IQ", "IQ-SU", "Sulaymaniyah", "Sulaymaniyah", "governorate", "Q213182", _box(0, 0, 3, 1), None),
        ("ha", "IQ", None, "Halabja", "Halabja", "governorate", "Q15631321", _box(3, 0, 4, 1), None),
        ("bamu", "IQ", None, "Bamu", "Bamu", "subdistrict", None, _box(1, 0, 2, 1), None, "localadmin"),
        ("dc", "IQ", None, "Darbandikhan", "Darbandikhan", "subdistrict", None, _box(2, 0, 3, 1), None, "localadmin"),
    ])


def test_a_moved_piece_leaves_its_unit_for_the_one_the_table_names(tmp_path, monkeypatch):
    from src import boundaries

    monkeypatch.setattr(boundaries, "OVERTURE_PIECES_MOVED", {"IQ-HA": (("bamu", None), ("dc", None))})
    frame = store_for(iraq_like(tmp_path), {"IRQ": "IQ"}).admin1_ovt("IRQ")
    assert list(frame.index) == ["IQ-HA", "IQ-SU"]          # the pieces are not units of their own
    assert frame.loc["IQ-HA", "geometry"].area == pytest.approx(3.0)
    assert frame.loc["IQ-HA", "geometry"].geom_type == "Polygon"   # one polygon, Bamu joined by the strip
    assert frame.loc["IQ-SU", "geometry"].area == pytest.approx(1.0)  # the donor lost both
    assert frame.loc["IQ-SU", "geometry"].intersection(frame.loc["IQ-HA", "geometry"]).area == pytest.approx(0.0)


def test_a_clipped_piece_moves_only_the_part_inside_the_clip(tmp_path, monkeypatch):
    from shapely.geometry import box

    from src import boundaries, codab

    asked = []

    def unit(iso3, level, pcode, dest):
        asked.append((iso3, level, pcode))
        return box(2.5, -1, 3.5, 2)      # the eastern half of the strip, and some of Halabja

    monkeypatch.setattr(codab, "read_unit", unit)
    monkeypatch.setattr(boundaries, "OVERTURE_PIECES_MOVED", {"IQ-HA": (("dc", ("cod", 3, "IQG06Q05N03")),)})
    frame = store_for(iraq_like(tmp_path), {"IRQ": "IQ"}).admin1_ovt("IRQ")
    assert asked == [("IRQ", 3, "IQG06Q05N03")]
    assert frame.loc["IQ-HA", "geometry"].area == pytest.approx(1.5)
    assert frame.loc["IQ-SU", "geometry"].area == pytest.approx(2.5)


def test_an_unknown_piece_refuses_the_country(tmp_path, monkeypatch):
    from src import boundaries

    monkeypatch.setattr(boundaries, "OVERTURE_PIECES_MOVED", {"IQ-HA": (("no-such-division", None),)})
    with pytest.raises(LookupError, match="no land area for division no-such-division"):
        store_for(iraq_like(tmp_path), {"IRQ": "IQ"}).admin1_ovt("IRQ")


def test_a_piece_for_a_unit_the_release_does_not_draw_refuses_the_country(tmp_path, monkeypatch):
    from src import boundaries

    monkeypatch.setattr(boundaries, "OVERTURE_PIECES_MOVED", {"IQ-XX": (("bamu", None),)})
    with pytest.raises(LookupError, match="IQ-XX, which the dataset does not draw"):
        store_for(iraq_like(tmp_path), {"IRQ": "IQ"}).admin1_ovt("IRQ")


def test_another_countrys_pieces_are_not_read(tmp_path, monkeypatch):
    from src import boundaries

    monkeypatch.setattr(boundaries, "OVERTURE_PIECES_MOVED", {"IQ-HA": (("no-such-division", None),)})
    data = write_release(tmp_path, [("a", "ES", "ES-CE", "Ceuta", "Ceuta", "community", "Q5823", SQUARE, None)])
    assert list(store_for(data, {"ESP": "ES"}).admin1_ovt("ESP").index) == ["ES-CE"]


def test_a_piece_that_adds_nothing_is_refused():
    import geopandas as gpd
    from shapely.geometry import box

    from src.boundaries import move_pieces

    frame = gpd.GeoDataFrame({"code": ["A", "B"]}, geometry=[box(0, 0, 1, 1), box(1, 0, 2, 1)],
                             crs="EPSG:4326").set_index("code", drop=False)
    with pytest.raises(LookupError, match="adds no ground"):
        move_pieces(frame, "B", [box(1.2, 0.2, 1.8, 0.8)])     # already the target's


def test_a_fragment_the_move_cuts_off_goes_with_the_pieces():
    # A clip never follows the giver's own lines: what is left between the piece and the edge of the
    # country, touching the receiver and nothing else, is an enclave of the giver unless it moves too.
    import geopandas as gpd
    from shapely.geometry import box

    from src.boundaries import move_pieces

    frame = gpd.GeoDataFrame(
        {"code": ["SU", "HA", "DI"]},
        geometry=[box(0, 0, 5, 1).union(box(10, 10, 11, 11)),   # the giver, with an island of its own
                  box(5, 0, 6, 1),                              # the receiver
                  box(0, -1, 2, 0)],                            # a neighbour of the giver's main part
        crs="EPSG:4326").set_index("code", drop=False)
    out = move_pieces(frame, "HA", [box(2, 0, 4, 1)])
    # 4-5 is cut off, touches only the receiver: it moves. The island existed before: it stays.
    assert out.loc["HA", "geometry"].area == pytest.approx(4.0)
    assert out.loc["HA", "geometry"].geom_type == "Polygon"
    assert out.loc["SU", "geometry"].area == pytest.approx(3.0)
    assert out.loc["SU", "geometry"].contains(box(10.2, 10.2, 10.8, 10.8))
    assert out.loc["DI", "geometry"].equals(frame.loc["DI", "geometry"])


def test_a_cut_off_fragment_touching_another_unit_stays_with_its_unit():
    import geopandas as gpd
    from shapely.geometry import box

    from src.boundaries import move_pieces

    frame = gpd.GeoDataFrame(
        {"code": ["SU", "HA", "KI"]},
        geometry=[box(0, 0, 5, 1), box(5, 0, 6, 1), box(4, 1, 5, 2)],   # Kirkuk borders the 4-5 fragment
        crs="EPSG:4326").set_index("code", drop=False)
    out = move_pieces(frame, "HA", [box(2, 0, 4, 1)])
    assert out.loc["HA", "geometry"].area == pytest.approx(3.0)
    assert out.loc["SU", "geometry"].area == pytest.approx(3.0)


def test_halabja_takes_bamo_and_the_sirwan_strip_from_sulaymaniyah():
    # Ruled 2026-10-03 (option C): ids and keys, never names, and the code is the provisional one.
    from src import boundaries, iso3166_2

    assert boundaries.OVERTURE_ASSIGNED_CODES["Q15631321"] == "IQ-HA"
    assert "IQ-HA" in iso3166_2.PROVISIONAL and not iso3166_2.holds("IQ-HA")
    assert boundaries.OVERTURE_PIECES_MOVED["IQ-HA"] == (
        ("984a9430-6b70-4a55-93ff-4e381c5e464e", None),
        ("3956dc2c-e51d-4836-8dc2-68d48081b188", ("cod", 3, "IQG06Q05N03")),
    )


def test_write_index_records_present_files_and_names_missing_ones(tmp_path):
    import csv
    import hashlib

    from src import overture

    body = b"parquet bytes"
    here = overture.Remote("release/R/theme=divisions/type=division/part-0.parquet", len(body), "x-2")
    gone = overture.Remote("release/R/theme=base/type=land/part-0.parquet", 99, "y-2")
    (tmp_path / here.key).parent.mkdir(parents=True)
    (tmp_path / here.key).write_bytes(body)
    count, missing = overture.write_index([here, gone], "R", tmp_path)
    assert (count, missing) == (1, [gone.key])
    rows = list(csv.DictReader(open(tmp_path / "release/R/index.tsv", encoding="utf-8"), delimiter="\t"))
    assert rows[0]["file"] == "theme=divisions/type=division/part-0.parquet"
    assert rows[0]["sha256"] == hashlib.sha256(body).hexdigest() and rows[0]["bytes"] == str(len(body))
    assert rows[0]["url"] == f"{overture.BUCKET}/{here.key}"
