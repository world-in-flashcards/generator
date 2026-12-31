"""The level-0 outline table: its format, the readers per source, and the world around a
card whose outline changed."""

from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import Polygon, box

from src import level0
from src import level0_derive as derive
from src.config import RunConfig
from src import datasets

REPO = Path(__file__).resolve().parents[1]
TABLE = REPO / "level0_sources.toml"

ROW = """
[country.MCO]
source = "gb"
key = "MCO"
area_km2 = 2.03
published_km2 = 2.08
published_from = "Wikidata Q235 P2046"
ground_px = 0.48
position_px = 0.36
spacing_m = 10.4
pixel_m = 167.3
reason = "Natural Earth draws it 9x too big"
"""


def _write(tmp_path, text, name="level0_sources.toml"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


# --------------------------------------------------------------------------- the committed table

def test_the_committed_table_follows_the_rulings():
    table = level0.load(TABLE)
    # Ruled 2026-09-26 by Jens Nordmark (@nordmarj): the 11 with no passing source and the 9 contested
    # keep Natural Earth - less Hong Kong, ruled 2026-09-27 onto the World Bank (below). The outline
    # report of 2026-10-11 adds two Antarctic claim cards only Natural Earth draws, and drops Western Sahara, which Natural
    # Earth passes since ESH draws the whole territory (2026-10-08). Since the ice shelves (2026-10-13)
    # the British claim passes, and Antarctica and the Argentine and New Zealand claims, stitched from
    # two Natural Earth layers, have nothing to pass against.
    assert set(table.held["flagged"]) == {"BJN", "PFA", "USG", "CLP", "PGA", "BVT", "DJI",
                                          "MAC", "MHL", "TCA", "XQP", "ATA", "XQA", "XQZ"}
    assert set(table.held["contested"]) == {"CYP", "MAR", "SOM", "UKR", "SDN", "PSE", "KOS", "SPI"}
    # Ruled 2026-09-27 by Jens Nordmark (@nordmarj): Turkmenistan keeps Natural Earth, because every
    # passing source draws the Garabogazkol lagoon as land and the published area counts it.
    assert set(table.held["ruled"]) == {"TKM"}
    assert "Jens Nordmark (@nordmarj)" in table.held["ruled"]["TKM"]["reason"]
    assert table.source("TKM") == "ne"
    assert len(table.rows) == 69
    # Ruled 2026-12-28 by Jens Nordmark (@nordmarj): Spain and Fiji, which Natural Earth passes, take the outline that
    # follows their units: Natural Earth draws Ceuta at twice its size and Fiji's islands a kilometre or more off.
    assert table.source("ESP") == "gb" and table.source("FJI") == "ovt"
    assert all(table.rows[c]["reason"].startswith("ruled 2026-12-28 by Jens Nordmark (@nordmarj)") for c in ("ESP", "FJI"))
    # Ruled 2026-10-27 by Jens Nordmark (@nordmarj): the Congo, which Natural Earth passes, takes the
    # World Bank, the line Overture's subdivisions follow since 2026-09-23.1.
    assert table.source("COG") == "wb" and table.key("COG") == "COG"
    assert table.rows["COG"]["reason"].startswith("ruled 2026-10-27 by Jens Nordmark (@nordmarj)")
    # Ruled 2026-09-27 by Jens Nordmark (@nordmarj): Hong Kong, where no source passes, takes a
    # source that draws its islands - the World Bank, Overture's polygon being straight facets.
    assert table.source("HKG") == "wb" and table.key("HKG") == "HKG"
    assert table.rows["HKG"]["reason"].startswith("ruled 2026-09-27 by Jens Nordmark (@nordmarj)")
    # Armenia keeps COD-AB, Artsvashen left out as held by Azerbaijan (ruled 2026-10-11).
    assert table.source("ARM") == "cod" and "ruled 2026-10-11" in table.rows["ARM"]["reason"]
    # Ruled 2026-09-27 by Jens Nordmark (@nordmarj): the Caribbean Netherlands takes GADM, which
    # draws all four islands, where the one passing source (Overture) misses Saba and Sint Eustatius.
    assert table.source("BES") == "gadm" and table.key("BES") == "BES"
    assert table.rows["BES"]["reason"].startswith("ruled 2026-09-27 by Jens Nordmark (@nordmarj)")
    # The 4 px cap moved Anguilla off Overture (7.5 px between vertices) onto GADM (2.9 px).
    assert table.source("AIA") == "gadm" and table.key("AIA") == "AIA"
    assert "4 px vertex-spacing cap" in table.rows["AIA"]["reason"]
    # Monaco and Vatican City, whose Natural Earth outlines are far too coarse, move.
    assert table.source("MCO") != "ne" and table.source("VAT") != "ne"
    # A country with no row is Natural Earth's.
    assert table.source("RUS") == "ne" and table.key("RUS") is None


def test_every_row_carries_the_evidence_for_its_choice():
    table = level0.load(TABLE)
    for code, row in table.rows.items():
        assert row["source"] in ("gadm", "gb", "cod", "ovt", "wb"), code
        ruled = row["reason"].startswith("ruled ")
        assert ruled or row["reason"].startswith("Natural Earth fails"), code
        if ruled:
            assert "Jens Nordmark (@nordmarj)" in row["reason"], code
        # Rule 1: the chosen source is the one closest to the published area, or tied with it.
        assert abs(row["area_km2"] - row["published_km2"]) / row["published_km2"] <= 0.25, code
        # The cap (2026-09-27): no replacement more than 4 card pixels between vertices.
        assert row["spacing_m"] / row["pixel_m"] <= derive.MAX_SPACING_PX, code


def test_the_row_digest_is_the_rows_content():
    table = level0.load(TABLE)
    assert table.row_digest("MCO") and table.row_digest("RUS") == ""
    assert table.row_digest("MCO") != table.row_digest("VAT")


# --------------------------------------------------------------------------- the format

def test_an_absent_file_is_all_natural_earth(tmp_path):
    assert level0.load(tmp_path / "nothing.toml") is level0.EMPTY
    assert level0.EMPTY.source("MCO") == "ne"


def test_a_row_loads(tmp_path):
    table = level0.load(_write(tmp_path, ROW))
    assert table.source("MCO") == "gb" and table.key("MCO") == "MCO"
    assert table.pairs() == (("MCO", "gb", "MCO"),)


def test_every_problem_is_reported_at_once(tmp_path):
    text = (ROW.replace('"gb"', '"osm"')
            + '\n[country.VAT]\nsource = "ne"\nkey = "VAT"\n'
            + '\n[flagged.MCO]\nreason = "x"\n'
            + '\n[contested.CYP]\n')
    with pytest.raises(level0.Level0Error) as caught:
        level0.load(_write(tmp_path, text))
    problems = " | ".join(caught.value.problems)
    assert "'osm'" in problems                        # an unknown source
    assert "[country.VAT] lacks" in problems           # no evidence
    assert "Natural Earth needs no row" in problems    # a row for the default
    assert "both in [country] and in [flagged]" in problems
    assert "[contested.CYP] needs a reason" in problems


def test_a_ruled_card_naming_a_source_is_drawn_from_it(tmp_path):
    text = ROW.replace("[country.MCO]", "[ruled.MCO]").replace(
        'reason = "Natural Earth', 'reason = "ruled 2026-09-27 by Jens Nordmark (@nordmarj): Natural Earth')
    table = level0.load(_write(tmp_path, text + '\n[ruled.TKM]\nreason = "ruled: kept"\n'))
    assert table.source("MCO") == "gb" and table.key("MCO") == "MCO"
    assert set(table.held["ruled"]) == {"TKM"} and table.source("TKM") == "ne"


def test_a_ruled_source_needs_the_evidence_and_the_ruling(tmp_path):
    text = '[ruled.MCO]\nsource = "gb"\nkey = "MCO"\nreason = "Natural Earth draws it 9x too big"\n'
    with pytest.raises(level0.Level0Error) as caught:
        level0.load(_write(tmp_path, ROW + "\n" + text))
    problems = " | ".join(caught.value.problems)
    assert "[ruled.MCO] lacks" in problems
    assert "must open with the ruling" in problems
    assert "MCO is both in [country] and in [ruled]" in problems


# --------------------------------------------------------------------------- the derivation

def _card(ne, published=100.0, **sources):
    """A report entry: ``ne`` and each source as ``(area_km2, spacing_px, passes)`` on a 100 m pixel."""
    def entry(area, spacing, passes):
        return {"area_km2": area, "spacing_m": spacing * 100.0, "spacing_px": spacing,
                "passes": passes, "fails": [] if passes else ["ground"], "position_px": 0.5,
                "test": {"k_others": 2, "sd_px": 0.5 if passes else 2.0}}
    return {"px_m": 100.0, "published": {"km2": published, "from": "test"}, "recommended": "gadm",
            "join": {"gadm": "same code: gadm41_XXX.gpkg/ADM_ADM_0", "ovt": "alpha-2 XX (pycountry)"},
            "sources": {"ne": entry(*ne), **{k: entry(*v) for k, v in sources.items()}}}


def _derive(**cards):
    report = {"thresholds": {"extent_rel": 0.25}, "countries": cards}
    text, summary = derive.derive(report, ruled={})
    return text, summary


def test_the_cap_refuses_a_replacement_coarser_than_four_pixels():
    # Overture is closest to the published area but 7.5 px between vertices: GADM, at 2.9, is taken.
    _, summary = _derive(AAA=_card((87, 4.2, False), 91, gadm=(79.9, 2.9, True), ovt=(82.1, 7.5, True)))
    assert summary["rows"] == {"AAA": "gadm"}
    # At exactly 4 px a source may still be picked, and 3.97 px is well inside: Faroe's Overture.
    _, summary = _derive(AAA=_card((87, 2.5, False), 91, gadm=(80, 0.2, True), ovt=(90, 4.0, True)))
    assert summary["rows"] == {"AAA": "ovt"}


def test_the_cap_never_touches_the_fallback():
    # Natural Earth 9.75 px between vertices: a card it passes keeps it, however coarse...
    _, summary = _derive(AAA=_card((100, 9.75, True), gadm=(100, 0.2, True)))
    assert summary["rows"] == {}
    # ...and a card whose every passing source is over the cap keeps it too, and says why.
    text, summary = _derive(AAA=_card((95, 9.75, False), ovt=(99, 18.3, True)))
    assert summary["rows"] == {} and summary["capped"] == ["AAA"]
    assert "every passing source is over the 4 px cap" in text


def test_a_ruling_moves_a_card_natural_earth_passes():
    # The Congo's shape (2026-10-27): Natural Earth passes, and the ruling still draws it from the World Bank.
    report = {"thresholds": {"extent_rel": 0.25},
              "countries": {"AAA": _card((100, 1.0, True), wb=(100.5, 0.1, True)),
                            "BBB": _card((100, 1.0, True), wb=(100.5, 0.1, True))}}
    ruling = "ruled 2026-10-27 by Jens Nordmark (@nordmarj): AAA takes the World Bank"
    text, summary = derive.derive(report, ruled={"AAA": {"source": "wb", "ruling": ruling}})
    assert summary["rows"] == {"AAA": "wb"} and summary["ruled"] == ["AAA"]
    assert "[ruled.AAA]" in text and "Natural Earth passes" in text and "BBB" not in text
    # Without the ruling the pass keeps Natural Earth, as before.
    assert derive.derive(report, ruled={})[1]["rows"] == {}


def test_the_cap_rewords_only_the_rows_it_moves():
    # A tie Overture shared and the finer source won anyway: the pick and its reason are unchanged.
    # Guam's shape: the row is the one the rule wrote before the cap, so its cards' key does not move.
    report = {"thresholds": {"extent_rel": 0.25},
              "countries": {"AAA": _card((95, 5, False), 544, ovt=(542.9, 9.6, True), wb=(543.0, 3.0, True))}}
    capped, summary = derive.derive(report, ruled={})
    uncapped, _ = derive.derive(report, ruled={}, cap=float("inf"))
    assert summary["rows"] == {"AAA": "wb"} and capped == uncapped and "tie on area" in capped


def test_the_derivation_reproduces_the_committed_table():
    report = REPO / "reports" / "outline_sources.json"
    if not report.exists() or not derive.ISLANDS.exists():
        pytest.skip("reports/outline_sources.json or outline_islands.json is not on disk "
                    "(reports/ is not committed): regenerate them with "
                    "`uv run python -m src.outlines --all`, then "
                    "`uv run python -m src.level0_derive --islands`")
    import json

    text, summary = derive.derive(json.loads(report.read_text(encoding="utf-8")),
                                  islands=derive.load_islands())
    assert text == TABLE.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert summary["rows"]["AIA"] == "gadm" and summary["rows"]["BES"] == "gadm"
    # The island rule (2026-09-27) moved exactly two cards, and Armenia is exempt (2026-10-11).
    assert summary["rows"]["MUS"] == "gadm" and summary["rows"]["SGP"] == "wb"
    assert summary["rows"]["ARM"] == "cod" and summary["islanded"] == []


def test_the_committed_table_follows_the_island_rule():
    table = level0.load(TABLE)
    # Mauritius: the World Bank misses a Rodrigues islet GADM and Overture draw at 5.7-5.8 px.
    assert table.source("MUS") == "gadm" and "misses 1 island" in table.rows["MUS"]["reason"]
    # Singapore: geoBoundaries misses four islands; the World Bank, next closest, draws them.
    assert table.source("SGP") == "wb" and "misses 4 islands" in table.rows["SGP"]["reason"]
    # Armenia keeps COD-AB by the ruling of 2026-10-11, and the reason says what the rule would do.
    reason = table.rows["ARM"]["reason"]
    assert table.source("ARM") == "cod"
    assert "is not applied to it" in reason and "fill follows the ground" in reason
    assert "would refuse COD-AB" in reason


# --------------------------------------------------------------------------- the island rule

def _sq(x, y, side):
    """A square island ``side`` metres across, its lower-left corner at (x, y), in a metric frame."""
    return box(x, y, x + side, y + side)


def _geo(**sources):
    from shapely.ops import unary_union
    return {k: unary_union(v) for k, v in sources.items()}


MAINLAND = _sq(0, 0, 10_000)  # 100 px on a 100 m pixel


def test_a_candidate_missing_an_island_two_others_draw_is_refused():
    # A 600 m island (6 px), 5 km off the coast, drawn by GADM and Overture; the World Bank has
    # only the mainland, geoBoundaries draws it a pixel off and smaller, which still counts.
    isle = _sq(15_000, 0, 600)
    geo = _geo(ne=[MAINLAND], gadm=[MAINLAND, isle], ovt=[MAINLAND, isle],
               wb=[MAINLAND], gb=[MAINLAND, _sq(15_100, 100, 400)])
    missed = derive.missed_islands(geo, 100.0, ["wb", "gb", "gadm"])
    assert [i["across_px"] for i in missed["wb"]] == [6.0]
    assert missed["wb"][0]["drawn_by"] == {"gadm": 6.0, "gb": 4.0, "ovt": 6.0}
    assert missed["gb"] == [] and missed["gadm"] == []
    # A source whose own ground covers it draws it too.
    geo["wb"] = _geo(wb=[MAINLAND, _sq(14_000, -500, 2_000)])["wb"]
    assert derive.missed_islands(geo, 100.0, ["wb"])["wb"] == []


def test_one_sources_island_is_no_island():
    # Agaléga: Natural Earth alone puts it 18 px from where the four others do. Its copy is no
    # island, and the World Bank, drawing the others' Agaléga, misses nothing.
    theirs, ne_copy = _sq(30_000, 0, 1_000), _sq(32_800, 0, 1_000)  # 18 px apart
    geo = _geo(ne=[MAINLAND, ne_copy], gadm=[MAINLAND, theirs], gb=[MAINLAND, theirs],
               ovt=[MAINLAND, theirs], wb=[MAINLAND, theirs])
    assert derive.missed_islands(geo, 100.0, ["wb", "gadm"]) == {"wb": [], "gadm": []}
    # Both of two other sources are needed: with only GADM drawing it, it is no island for the WB.
    geo = _geo(ne=[MAINLAND], gadm=[MAINLAND, theirs], wb=[MAINLAND])
    assert derive.missed_islands(geo, 100.0, ["wb"])["wb"] == []


def test_both_supporting_sources_must_draw_it_at_five_pixels():
    # Malta's St Paul's Islands: GADM 5.1 px, Overture 4.9 - the strict rule counts one source.
    isle = _sq(15_000, 0, 510)
    geo = _geo(ne=[MAINLAND], gadm=[MAINLAND, isle], ovt=[MAINLAND, _sq(15_000, 0, 490)], wb=[MAINLAND])
    assert derive.missed_islands(geo, 100.0, ["wb"])["wb"] == []
    geo["ovt"] = _geo(ovt=[MAINLAND, _sq(15_000, 0, 500)])["ovt"]
    assert len(derive.missed_islands(geo, 100.0, ["wb"])["wb"]) == 1


def test_a_part_joined_to_a_coast_does_not_draw_an_island():
    # GADM draws a 600 m piece apart; the others join it to a mainland more than 3x its size, so
    # none of them draws it as an island, and the World Bank, which omits it, misses nothing.
    piece = _sq(10_100, 0, 600)
    joined = MAINLAND.union(box(10_000, 0, 10_700, 600))
    geo = _geo(ne=[joined], gadm=[MAINLAND, piece], ovt=[joined], gb=[joined], wb=[MAINLAND])
    assert derive.missed_islands(geo, 100.0, ["wb"])["wb"] == []
    # At up to 3x the island's size the other sources' parts do draw it as one.
    geo = _geo(ne=[MAINLAND], gadm=[MAINLAND, piece], ovt=[MAINLAND, _sq(10_100, 0, 1_800)],
               wb=[MAINLAND.difference(box(9_900, 0, 10_000, 10_000))])
    assert len(derive.missed_islands(geo, 100.0, ["wb"])["wb"]) == 1


def _islands(card_missed):
    return {"cards": {code: {"missed": missed} for code, missed in card_missed.items()}}


ISLE = {"source": "gadm", "lat": 1.0, "lon": 2.0, "km2": 0.25, "across_px": 5.7,
        "drawn_by": {"gadm": 5.7, "ovt": 5.8}, "nearest_px": 13.6}


def test_the_island_rule_falls_to_the_next_eligible_source():
    card = _card((95, 5, False), 100.1, gadm=(97, 0.3, True), wb=(99, 2.0, True))
    report = {"thresholds": {"extent_rel": 0.25}, "countries": {"AAA": card}}
    text, summary = derive.derive(report, ruled={}, islands=_islands({"AAA": {"gadm": [], "wb": [ISLE]}}))
    assert summary["rows"] == {"AAA": "gadm"}
    assert "World Bank is closer at 99 km2 but misses 1 island" in text
    # A card the rule does not move keeps the reason it had.
    unmoved, _ = derive.derive(report, ruled={}, islands=_islands({"AAA": {"gadm": [], "wb": []}}))
    assert unmoved == derive.derive(report, ruled={})[0]
    # Every eligible source missing one keeps Natural Earth, which is exempt, and says why.
    text, summary = derive.derive(report, ruled={}, islands=_islands({"AAA": {"gadm": [ISLE], "wb": [ISLE]}}))
    assert summary["rows"] == {} and summary["islanded"] == ["AAA"]
    assert "misses an island" in text
    # A card the measurement did not reach is an error, not a pass.
    with pytest.raises(KeyError):
        derive.derive(report, ruled={}, islands=_islands({}))


def test_armenia_is_exempt_from_the_island_rule():
    card = _card((95, 5, False), 100.1, cod=(99, 0.3, True), wb=(97, 2.0, True))
    card["join"]["cod"] = ""
    missed = {"cod": [dict(ISLE, source="gb", km2=38.5, across_px=7.1)], "wb": []}
    report = {"thresholds": {"extent_rel": 0.25}, "countries": {"ARM": card, "AAA": card}}
    text, summary = derive.derive(report, ruled={}, islands=_islands({"ARM": missed, "AAA": missed}))
    assert summary["rows"] == {"ARM": "cod", "AAA": "wb"}
    assert "fill follows the ground" in text and "would refuse COD-AB" in text
    assert "ARM" in derive.ISLAND_HOLDS


# --------------------------------------------------------------------------- the run config

def test_a_named_file_that_is_missing_is_an_error(tmp_path):
    config = _write(tmp_path, '[level0]\nsources_file = "gone.toml"\n', "config.toml")
    with pytest.raises(FileNotFoundError, match=r"\[level0\] sources_file"):
        RunConfig.load(config)


def test_a_named_file_is_loaded_beside_the_config(tmp_path):
    _write(tmp_path, ROW, "outlines.toml")
    config = _write(tmp_path, '[level0]\nsources_file = "outlines.toml"\n', "config.toml")
    assert RunConfig.load(config).level0.source("MCO") == "gb"


def test_an_unnamed_absent_file_is_the_default(tmp_path):
    config = _write(tmp_path, '[deck]\nname = "x"\n', "config.toml")
    assert RunConfig.load(config).level0.rows == {}


def test_the_project_config_names_the_table():
    assert RunConfig.load(REPO / "config.toml").level0.rows.keys() == level0.load(TABLE).rows.keys()


# --------------------------------------------------------------------------- the readers

BOWTIE = Polygon([(0, 0), (1, 1), (1, 0), (0, 1)])   # invalid: repaired, never refused


def _frame(**columns):
    geometry = columns.pop("geometry")
    return gpd.GeoDataFrame(columns, geometry=geometry, crs="EPSG:4326")


def test_gadm_reads_the_adm0_layer_of_the_keyed_file(tmp_path):
    _frame(GID_0=["XKO", "XKO"], geometry=[box(0, 0, 1, 1), BOWTIE]).to_file(
        tmp_path / "gadm41_XKO.gpkg", layer="ADM_ADM_0", driver="GPKG", engine="pyogrio")
    geometry = level0.read("gadm", tmp_path, "XKO")
    assert geometry.is_valid and geometry.bounds == (0.0, 0.0, 1.0, 1.0)
    with pytest.raises(FileNotFoundError):
        level0.read("gadm", tmp_path, "KOS")


def test_geoboundaries_reads_the_adm0_file(tmp_path):
    folder = tmp_path / "geoboundaries"
    folder.mkdir()
    _frame(shapeGroup=["MCO"], geometry=[box(7.4, 43.72, 7.44, 43.75)]).to_file(
        folder / "geoBoundaries-MCO-ADM0.geojson", driver="GeoJSON", engine="pyogrio")
    assert level0.read("gb", tmp_path, "MCO").bounds == (7.4, 43.72, 7.44, 43.75)


def test_codab_reads_admin0_by_iso3(tmp_path, monkeypatch):
    fixture = tmp_path / "cod.gpkg"
    _frame(iso3=["LBN", "SYR"], geometry=[box(35, 33, 36, 34), box(36, 33, 42, 37)]).to_file(
        fixture, layer="admin0", driver="GPKG", engine="pyogrio")
    monkeypatch.setattr(level0, "cod_source", lambda data_dir: str(fixture))
    assert level0.read("cod", tmp_path, "LBN").bounds == (35.0, 33.0, 36.0, 34.0)
    with pytest.raises(LookupError, match="draws nothing"):
        level0.read("cod", tmp_path, "ISR")
    with pytest.raises(ValueError):
        level0.read("cod", tmp_path, "LBN' OR '1'='1")


def test_world_bank_unions_every_row_of_the_code(tmp_path, monkeypatch):
    fixture = tmp_path / "wb.gpkg"
    _frame(ISO_A3=["SMR", "SMR", "ITA"], geometry=[box(0, 0, 1, 1), box(1, 0, 2, 1), box(5, 5, 6, 6)]).to_file(
        fixture, driver="GPKG", engine="pyogrio")
    monkeypatch.setattr(level0, "wb_path", lambda data_dir: fixture)
    monkeypatch.setattr(level0, "_WB_FRAMES", {})
    assert level0.read("wb", tmp_path, "SMR").bounds == (0.0, 0.0, 2.0, 1.0)


def test_overture_reads_country_and_dependency_land_by_alpha2(tmp_path):
    import duckdb
    import shapely

    from src import overture

    folder = tmp_path / "overture" / overture.prefix() / "type=division_area"
    folder.mkdir(parents=True)
    rows = [("VA", "country", True, box(12.44, 41.9, 12.46, 41.91), "a"),
            ("VA", "country", False, box(12, 41, 13, 42), "b"),      # a maritime area: never
            ("VA", "region", True, box(0, 0, 1, 1), "c"),            # a region: never
            ("IT", "country", True, box(6, 36, 19, 47), "d")]
    con = duckdb.connect()
    con.execute("CREATE TABLE t (country VARCHAR, subtype VARCHAR, is_land BOOLEAN, geometry BLOB, division_id VARCHAR)")
    for country, subtype, land, geom, ident in rows:
        con.execute("INSERT INTO t VALUES (?, ?, ?, ?, ?)", [country, subtype, land, shapely.to_wkb(geom), ident])
    con.execute(f"COPY t TO '{(folder / 'part.parquet').as_posix()}' (FORMAT PARQUET)")
    con.close()
    assert level0.read("ovt", tmp_path / "boundaries", "VA").bounds == (12.44, 41.9, 12.46, 41.91)
    with pytest.raises(ValueError):
        level0.read("ovt", tmp_path / "boundaries", "VAT")


# --------------------------------------------------------------------------- the gap

def _world(**rows):
    return gpd.GeoDataFrame({"iso3": list(rows)}, geometry=list(rows.values()), crs="EPSG:4326",
                            index=list(rows))


def test_folds_and_neighbours():
    old = box(0, 0, 2, 2)
    world = _world(FRA=box(-10, -10, 0, 10), SEA=box(20, 20, 21, 21), FOLD=box(-1, -1, 3, 3))
    assert level0.folds(world, old, None) == ["FOLD"]
    assert level0.neighbours(world, old) == ["FRA"]


def test_the_gap_goes_to_the_neighbour_as_the_cards_source_then_gadm_draw_it():
    # Old Natural Earth outline 0..2; the new one is only 0..1 x 0..1. West of it lies FRA.
    gap = box(0, 0, 2, 2).difference(box(0, 0, 1, 1))
    own = {"FRA": box(-5, 0, 1.5, 1.2)}        # the card's source: FRA reaches 1.5 across
    gadm = {"FRA": box(-5, 1.2, 1.5, 2)}       # GADM adds the strip above it
    fills = level0.gap_fills(gap, ["FRA"], lambda n, stage: (own if stage == 0 else gadm).get(n))
    assert fills["FRA"].area == pytest.approx(box(0, 0, 1.5, 2).difference(box(0, 0, 1, 1)).area)
    # What neither claims (x 1.5..2) is water: never handed to the nearest neighbour.
    assert not fills["FRA"].intersects(box(1.6, 0, 2, 2))


def test_a_gap_nobody_claims_is_water():
    assert level0.gap_fills(box(0, 0, 1, 1), ["FRA"], lambda n, stage: None) == {}


# --------------------------------------------------------------------------- the real data

DATA = datasets.path() / "boundaries"


@pytest.mark.parametrize("code", ["GIB", "MCO", "MAF", "VAT", "SMR", "AIA", "BES"])
def test_each_source_reads_what_the_comparison_measured(code):
    """One card per source: the reader must draw the area the table was chosen on. A tripwire on
    the join, since a reader that found a different polygon would still return a valid one."""
    from pyproj import Geod

    table = level0.load(TABLE)
    row = table.rows[code]
    try:
        geometry = level0.read(row["source"], DATA, row["key"])
    except FileNotFoundError:
        pytest.skip(f"{row['source']} not on disk")
    area = sum(abs(Geod(ellps="WGS84").geometry_area_perimeter(p)[0])
               for p in getattr(geometry, "geoms", [geometry])) / 1e6
    assert area == pytest.approx(row["area_km2"], rel=0.005)


# --------------------------------------------------------------------------- the store

def _store(tmp_path, monkeypatch, rows_text=ROW):
    """A store over three Natural Earth rows - France, Monaco drawn 3x3 too big over France's
    ground, Italy far away - with Monaco's new outline and France's, as geoBoundaries would give
    them, supplied by a stub reader."""
    from src.boundaries import BoundaryStore

    table = level0.load(_write(tmp_path, rows_text))
    store = BoundaryStore(tmp_path, allow_download=False, level0=table)
    old_mco = box(0, 0, 3, 3)
    france = box(-10, -10, 10, 10).difference(old_mco)
    store._countries = gpd.GeoDataFrame(
        {"iso3": ["FRA", "MCO", "ITA"], "iso2": ["FR", "MC", "IT"], "NAME_EN": ["France", "Monaco", "Italy"],
         "ADMIN": ["France", "Monaco", "Italy"], "SOVEREIGNT": ["France", "Monaco", "Italy"],
         "TYPE": ["Sovereign country"] * 3, "CONTINENT": ["Europe"] * 3},
        geometry=[france, old_mco, box(20, 0, 30, 10)], crs="EPSG:4326").set_index("iso3", drop=False)
    outlines = {("gb", "MCO"): box(1, 1, 2, 2),
                # geoBoundaries' France reaches only halfway into the old Monaco...
                ("gb", "FRA"): box(-10, -10, 10, 10).difference(box(1.5, 0, 3, 3)).difference(box(1, 1, 2, 2)),
                # ...and GADM's reaches further, leaving the strip x 2.5..3 to the sea.
                ("gadm", "FRA"): box(-10, -10, 2.5, 10)}

    def fake_read(source, data_dir, key):
        if (source, key) not in outlines:
            raise LookupError(f"{source} draws nothing for {key}")
        return outlines[(source, key)]

    monkeypatch.setattr(level0, "read", fake_read)
    return store


def _world_layer(store, code):
    from src.codes import parse_one

    return next(frame for frame, role in store.context(parse_one(code, {})) if role == "world")


def test_a_listed_card_draws_its_new_outline(tmp_path, monkeypatch):
    from src.boundaries import NE_ATTRIBUTION, geoboundaries_attribution
    from src.citations import OSM_MARK
    from src.codes import parse_one

    store = _store(tmp_path, monkeypatch)
    record = store.record(parse_one("MCO", {}))
    assert record.geometry.equals(box(1, 1, 2, 2))
    # geoBoundaries' Monaco is OpenStreetMap's, so its credit carries the mark the map credit reads.
    assert record.sources == [geoboundaries_attribution("MCO", 0), NE_ATTRIBUTION]
    assert OSM_MARK in record.sources[0]
    assert store.natural_earth_geometry("MCO").equals(box(0, 0, 3, 3))
    assert store.country_geometry("MCO").equals(box(1, 1, 2, 2))
    # An unlisted card is exactly Natural Earth's.
    assert store.record(parse_one("ITA", {})).geometry.equals(box(20, 0, 30, 10))


def test_the_gap_goes_to_the_neighbour_and_the_rest_is_water(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    assert store.level0_neighbours("MCO") == ["FRA"]
    france = _world_layer(store, "MCO").loc["FRA"].geometry
    new = box(1, 1, 2, 2)
    assert france.intersection(new).area == pytest.approx(0, abs=1e-9)     # never under the card
    # The old outline's ground west of x = 2.5 is France again: geoBoundaries' share and GADM's.
    assert france.intersection(box(0, 0, 2.5, 3)).area == pytest.approx(7.5 - 1, abs=1e-4)
    # East of it neither source claims anything: water, not the nearest neighbour.
    assert france.intersection(box(2.51, 0, 3, 3)).area == pytest.approx(0, abs=1e-4)


def test_every_other_card_keeps_natural_earths_world(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    world = _world_layer(store, "ITA")
    assert world.loc["MCO"].geometry.equals(box(0, 0, 3, 3))
    assert world.loc["FRA"].geometry.equals(box(-10, -10, 10, 10).difference(box(0, 0, 3, 3)))


def test_a_fold_loses_the_old_outline_as_well_as_the_new(tmp_path, monkeypatch):
    # Reunion inside France's row: the row must lose Natural Earth's island too, or its coast
    # shows as a grey band round the new one.
    text = ROW.replace("[country.MCO]", "[country.REU]").replace('key = "MCO"', 'key = "REU"')
    store = _store(tmp_path, monkeypatch, text)
    island = box(50, 50, 52, 52)
    store._countries.loc["FRA", "geometry"] = store._countries.loc["FRA"].geometry.union(island)
    store._map_units = gpd.GeoDataFrame(
        {"iso3": ["REU"], "iso2": ["RE"], "NAME_EN": ["Reunion"], "GEOUNIT": ["Reunion"], "SOVEREIGNT": ["France"],
         "TYPE": ["Dependency"], "CONTINENT": ["Africa"]},
        geometry=[island], crs="EPSG:4326").set_index("iso3", drop=False)
    level0_read = level0.read

    def read(source, data_dir, key):
        return box(50.2, 50.2, 52.3, 51.8) if key == "REU" else level0_read(source, data_dir, key)

    monkeypatch.setattr(level0, "read", read)
    france = _world_layer(store, "REU").loc["FRA"].geometry
    assert france.intersection(box(49, 49, 53, 53)).area == pytest.approx(0, abs=1e-9)


def test_the_cache_key_moves_for_the_listed_country_alone(tmp_path, monkeypatch):
    from src import datastamp
    from src.codes import parse_one

    store = _store(tmp_path, monkeypatch)
    bare = _store(tmp_path, monkeypatch, "")
    cfg = type("Cfg", (), {"eez_path": None})()
    with_table = datastamp.dataset_stamp(store, cfg)
    without = datastamp.dataset_stamp(bare, cfg)
    assert with_table.world == without.world
    assert with_table.key(parse_one("ITA", {})) == without.key(parse_one("ITA", {}))
    assert with_table.key(parse_one("FRA", {})) == without.key(parse_one("FRA", {}))
    assert with_table.key(parse_one("MCO", {})) != without.key(parse_one("MCO", {}))
    # The row itself is in the key: an edited row re-renders its own cards.
    edited = _store(tmp_path, monkeypatch, ROW.replace("9x too big", "nine times too big"))
    assert (datastamp.dataset_stamp(edited, cfg).key(parse_one("MCO", {}))
            != with_table.key(parse_one("MCO", {})))
