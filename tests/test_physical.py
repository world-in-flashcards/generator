"""The Physical Feature notes: the table's checks, the generated fields, the tags, the choice of map and the package.

The synthetic tests read nothing outside the repository; the last ones read the committed tables, and skip where those are
not there.
"""

import zipfile

import pytest
import shapely
from wif_deck.package import PHYSICAL_DECK_ID, PHYSICAL_DECK_NAME

from src import keys, media, physical
from src.notes import derive_guid
from src.physical import FeatureTableError

ALL = ("placeEng", "category", "placeOri", "language", "placeIPA", "ocean", "flowsInto", "area", "depth", "elevation", "length", "note",
       "geomSource")
WHY = " ;; ".join(f"{f}: read from https://en.wikipedia.org/wiki/X" for f in ALL)
NAMES = {"ITA": "Italy", "HRV": "Croatia", "USA": "United States", "MEX": "Mexico", "US-TX": "Texas", "KEN": "Kenya",
         "ISL": "Iceland", "CAN": "Canada"}


def row(key, code, name, kind, category, **more):
    return {**dict.fromkeys(physical.COLUMNS, ""), "key": key, "code": code, "placeEng": name, "kind": kind, "category": category,
            "geomSource": "Natural Earth 10m", physical.WHY: WHY, **more}


ROWS = [
    row("P000001", "Q97", "Atlantic Ocean", "ocean", "ocean", area="85133000", countries="CAN | USA"),
    row("P000002", "Q4918", "Mediterranean Sea", "sea", "sea", ocean="Q97", outlineArea="2500000", countries="ITA | HRV"),
    row("P000003", "Q13924", "Adriatic Sea", "sea", "sea", ocean="Q97", partOf="Q4918", outlineArea="138600", countries="HRV | ITA",
        geomSource="IHO S-23 v3"),
    row("P000004", "Q1", "Laguna Madre", "sea", "lagoon", ocean="Q97", countries="USA", outlineArea="1300"),
    row("P000005", "Q2", "Laguna Madre", "sea", "lagoon", ocean="Q97", countries="MEX", outlineArea="2000"),
    row("P000006", "-", "Lake Turkana", "lake", "lake", area="6405", elevation="-28.4", depth="1.5", countries="KEN",
        geomSource="Overture Maps 2026-09-23.1"),
]


def write_table(path, rows):
    path.write_text("\t".join(physical.COLUMNS) + "\n" + "".join("\t".join(r[c] for c in physical.COLUMNS) + "\n" for r in rows),
                    encoding="utf-8")
    return path


def svg(*waters):
    return "<svg>" + "".join(f'<path data-code="{c}" data-in="{i}" d=""/>' for c, i in waters) + "</svg>"


@pytest.fixture
def built(tmp_path):
    waters = [("Q4918", "Q97"), ("Q13924", "Q4918 Q97"), ("Q1", "Q97"), ("Q2", "Q97"), ("P000006", "")]
    (tmp_path / "M49-039-w.svg").write_text(svg(*waters), encoding="utf-8")
    (tmp_path / "WLD-w.svg").write_text(svg(("Q97", ""), ("Q98", "")), encoding="utf-8")
    for r in ROWS:
        (tmp_path / f"{r['key']}-m.svg").write_text("<svg/>", encoding="utf-8")
    placed = {r["key"]: {"tapMap": "WLD-w.svg" if r["kind"] == "ocean" else "M49-039-w.svg", "subdivisions": ""} for r in ROWS}
    guid_of = {r["key"]: derive_guid(r["key"]) for r in ROWS}

    def build(**kw):
        return physical.build_notes(ROWS, placed, guid_of, NAMES, tmp_path, **kw)
    build.dir, build.placed = tmp_path, placed
    return build


def test_a_sound_table_loads(tmp_path):
    assert [r["key"] for r in physical.load_table(write_table(tmp_path / "t.tsv", ROWS), NAMES)] == [r["key"] for r in ROWS]


@pytest.mark.parametrize("change, said", [
    ({"key": "X1"}, "not a feature's key"),
    ({"partOf": "Q999"}, "no feature's code"),
    ({"ocean": "Q4918"}, "is no ocean"),
    ({"depth": "deep"}, "not a number"),
    ({"countries": "ITA | ATL"}, "no card for ATL"),
    ({"category": "puddle"}, "no type tag"),
    ({physical.WHY: "placeEng: x"}, "has a value and no `#why`"),
    ({"partOf": "Q13924"}, "in a circle"),
])
def test_each_fault_is_refused(tmp_path, change, said):
    rows = [dict(r) for r in ROWS]
    rows[2].update(change)
    with pytest.raises(FeatureTableError, match=said):
        physical.load_table(write_table(tmp_path / "t.tsv", rows), NAMES)


def test_every_fault_is_reported_at_once(tmp_path):
    rows = [dict(r) for r in ROWS]
    rows[0]["depth"], rows[2]["partOf"] = "deep", "Q999"
    with pytest.raises(FeatureTableError, match="2 problem"):
        physical.load_table(write_table(tmp_path / "t.tsv", rows), NAMES)


def test_the_chain_ends_in_the_ocean_and_says_nothing_twice():
    by_code = {physical.code_of(r): r for r in ROWS}
    assert physical.chain(ROWS[2], by_code) == ["Q4918", "Q97"]
    assert physical.chain(ROWS[1], by_code) == ["Q97"]
    assert physical.chain(ROWS[0], by_code) == physical.chain(ROWS[5], by_code) == []


def test_the_fields(built):
    by_key = {n.key: n.fields for n in built()}
    adriatic, turkana = by_key["P000003"], by_key["P000006"]
    assert adriatic["partOf"] == "Mediterranean Sea, Atlantic Ocean" and adriatic["kind"] == "body of water"
    assert adriatic["area"] == "138\u202f600" and adriatic["countries"] == "Croatia, Italy"
    assert adriatic["questionMap"] == '<img src="M49-039-w.svg" data-code="Q13924">'
    assert turkana["elevation"] == "Surface 28 m below sea level" and turkana["depth"] == "1.5"
    assert turkana["featureCode"] == "P000006" and 'data-code="P000006"' in turkana["questionMap"]
    assert by_key["P000004"]["qualifier"] == "United States" and by_key["P000005"]["qualifier"] == "Mexico"
    assert "qualifier" not in adriatic


def test_the_credits_name_every_outline_the_maps_draw(built):
    by_key = {n.key: n.fields for n in built()}
    assert "naturalearthdata.com" in by_key["P000003"]["source"] and "10.14284/323" in by_key["P000003"]["source"]
    assert "OpenStreetMap" in by_key["P000003"]["mapCredit"]          # Turkana, on the same tap map, is drawn from Overture
    assert "mapCredit" not in by_key["P000001"]                       # nothing on the world's map is


def test_the_tags(built):
    by_key = {n.key: set(n.tags) for n in built()}
    assert "WiF::ocean::atlantic::mediterranean-sea::adriatic-sea" in by_key["P000003"]
    assert "WiF::physical-type::water::ocean" in by_key["P000001"] and "WiF::ocean::atlantic" in by_key["P000001"]
    assert "WiF::physical-type::water::lake" in by_key["P000004"]
    assert not any(t.startswith("WiF::ocean") for t in by_key["P000006"])
    assert not any("::level::" in t for tags in by_key.values() for t in tags)


def test_a_seas_tag_keeps_the_base_letter_of_an_accented_one():
    from src.notes import slug

    assert slug("Río de la Plata") == "rio-de-la-plata" and slug("La Pérouse Strait") == "la-perouse-strait"
    assert slug("Øresund") == "oresund" and slug("Päijänne") == "paijanne"
    assert slug("M'Clure Strait") == "m-clure-strait" and slug("O'Higgins/San Martín Lake") == "o-higgins-san-martin-lake"
    assert slug("Northern Asia") == "northern-asia"


@pytest.mark.parametrize("cell, shown", [
    ("20.5", "21"), ("19.5", "20"), ("20.4", "20"), ("-28.4", "28"), ("2.6", "2.6"), ("0.5", "0.5"), ("10911", "10\u202f911"),
])
def test_a_number_is_shown_rounded_a_half_upwards(cell, shown):
    assert physical.number(cell) == shown


def test_the_study_order_is_oceans_seas_lakes_each_the_largest_first(built):
    assert [n.key for n in built()] == ["P000001", "P000002", "P000003", "P000005", "P000004", "P000006"]


def test_a_map_not_drawn_and_a_feature_not_shown_are_refused_together(built):
    (built.dir / "P000002-m.svg").unlink()
    (built.dir / "M49-039-w.svg").write_text(svg(("Q4918", "Q97"), ("Q1", "Q97"), ("Q2", "Q97"), ("P000006", "")), encoding="utf-8")
    with pytest.raises(FeatureTableError, match=r"(?s)2 problem.*P000002-m.svg is not drawn.*does not show it"):
        built()


def test_a_tap_map_must_offer_a_wrong_answer(built):
    # a water lying inside the asked one is a right answer, so it does not count
    (built.dir / "M49-039-w.svg").write_text(svg(("Q4918", "Q97"), ("Q13924", "Q4918 Q97")), encoding="utf-8")
    with pytest.raises(FeatureTableError, match="offers no wrong answer"):
        built(only={"P000002"})
    assert len(built(only={"P000003"})) == 1


def test_a_long_list_of_countries_folds():
    names = {f"C{i:02}": f"Country {i}" for i in range(12)}
    text = physical.country_list(list(names), names)
    assert text.startswith("Country 0, ") and "<summary>and 4 more</summary>" in text and "Country 11" in text
    assert "details" not in physical.country_list(list(names)[:10], names)


def test_the_map_that_shows_most_wins_and_then_the_largest():
    ortho = "+proj=ortho +lat_0=0 +lon_0={} +R=6371008.8"
    wide, near, far = [-5e6, -5e6, 5e6, 5e6], [-2e6, -2e6, 2e6, 2e6], [-2e6, -2e6, 2e6, 2e6]
    views = {"M49-wide": (ortho.format(0), wide, 750, 750), "M49-near": (ortho.format(0), near, 750, 750),
             "M49-far": (ortho.format(180), far, 750, 750)}
    stem, share, px = physical.best_map(physical.sample(shapely.box(-1, -1, 1, 1)), views)
    assert stem == "M49-near" and share == 1 and 15 < px < 25
    assert physical.best_map(physical.sample(shapely.box(-30, -5, 30, 5)), views)[0] == "M49-wide"


def test_a_country_is_named_as_the_region_cards_label_it(tmp_path):
    (tmp_path / "r.tsv").write_text("code\tplaceEng\nGEO\tGeorgia (country)\nUS-GA\tGeorgia (state)\n", encoding="utf-8")
    assert physical.countries_of(tmp_path / "r.tsv") == {"GEO": "Georgia", "US-GA": "Georgia (state)"}


def test_guids_come_from_the_register():
    entities = [keys.Entity("P000001", "Q97", "g1", "live"), keys.Entity("P000002", "Q0", "g2", "live")]
    assert physical.guids(ROWS[:1], entities) == {"P000001": "g1"}
    with pytest.raises(FeatureTableError, match="2 problem"):
        physical.guids(ROWS[:3], entities)


def test_the_media_names_parse():
    assert media.parse_basename("P000123-m.svg")[:2] == ("P000123", "map")
    assert media.parse_basename("M49-039-w.svg")[:2] == ("M49-039", media.WATERS_MAP_ROLE)


def test_the_package_holds_both_decks_and_is_the_same_twice(built, tmp_path):
    notes = built()
    a, b = (physical.write_deck(notes, tmp_path / n) for n in ("a.apkg", "b.apkg"))
    assert a.read_bytes() == b.read_bytes()
    with zipfile.ZipFile(a) as z:
        assert len([n for n in z.namelist() if n.isdigit()]) == len(ROWS) + 2
    section = physical.manifest_section(notes)
    assert section["deck"]["name"] == PHYSICAL_DECK_NAME and section["deck"]["deck_id"] == PHYSICAL_DECK_ID
    assert section["card_counts"] == {"map -> feature": 6, "feature -> map": 6}


def test_the_committed_table_loads_and_every_row_has_its_guid():
    if not physical.TABLE.exists():
        pytest.skip("no physical_features.tsv")
    rows = physical.load_table(physical.TABLE, physical.countries_of())
    assert len(physical.guids(rows, keys.load_entities(every=True))) == len(rows)
    placed = {r["key"]: r for r in physical.read_tsv(physical.MAPS_TABLE)}
    assert set(placed) == {r["key"] for r in rows}


def test_a_water_map_is_drawn_again_only_where_the_land_it_read_moved(tmp_path, monkeypatch):
    """The store's outlines moving redraws the maps that read them; anything else of the store moving redraws every map."""
    import concurrent.futures
    from types import SimpleNamespace

    from src import prepared, worldreads

    held = {"world": {"countries": "c1", "lakes": "l1"}, "sea": {"zones": "z1", "world_crossings": "x1"}}
    answers = {"near": "n1", "far": "f1"}
    monkeypatch.setattr(prepared, "contents", lambda root, kind, name=None: held[kind])

    class Now:
        def __init__(self, root):
            self.at = {"world": held["world"]["countries"]}

    class Book:
        """The record, its reads stood in for by one named outline a map."""
        kept: dict = {}

        def __init__(self, folder, now):
            pass

        def key(self, name, inputs, narrow):
            e = self.kept.get(name)
            same = e and (e[0] == inputs or (e[1] == narrow() and e[2] == answers[e[3]]))
            return e[0] if same else inputs

        def put(self, name, inputs, narrow, stats):
            self.kept[name] = (inputs, narrow, answers[stats], stats)

        def flush(self):
            pass

    class Pool:
        def __init__(self, max_workers):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return None

        def submit(self, f, task):
            done = concurrent.futures.Future()
            done.set_result(f(task))
            return done

    drawn = []

    def draw(task):
        _kind, name, _given, _view, _store, out = task
        drawn.append(name)
        (physical.Path(out) / name).write_text("<svg/>", encoding="utf-8")
        return name, {worldreads.READS_KEY: "near" if name.startswith("PHL") else "far"}

    monkeypatch.setattr(worldreads, "Now", Now)
    monkeypatch.setattr(worldreads, "Book", Book)
    monkeypatch.setattr(concurrent.futures, "ProcessPoolExecutor", Pool)
    monkeypatch.setattr(physical, "_draw", draw)
    sea = SimpleNamespace(key="PHL-sea", geom=shapely.box(0, 0, 1, 1), old=None, code="a", name="A", inside=())
    far = SimpleNamespace(key="XXX-sea", geom=shapely.box(5, 0, 6, 1), old=None, code="b", name="B", inside=())
    monkeypatch.setattr(physical, "waters", lambda rows, outlines: [sea, far])
    rows = [{"kind": "sea"}, {"kind": "sea"}]
    placed = {w.key: {"tapMap": "M49-011-w.svg"} for w in (sea, far)}

    def run():
        drawn.clear()
        physical.draw(rows, placed, {}, {"M49-011": [1]}, tmp_path, tmp_path / "maps", log=lambda *_: None)
        return sorted(drawn)

    everything = ["M49-011-w.svg", "PHL-sea-m.svg", "XXX-sea-m.svg"]
    assert run() == everything and run() == []
    held["world"]["countries"], answers["near"] = "c2", "n2"
    assert run() == ["PHL-sea-m.svg"] and run() == []
    held["world"]["lakes"] = "l2"
    assert run() == everything
    held["sea"]["zones"] = "z2"
    assert run() == everything and run() == []
