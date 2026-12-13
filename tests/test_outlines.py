"""The outline measurement (`src/outlines.py`): its tests on synthetic outlines, no dataset read.

Every geometry here is already projected, in metres, on a 100 m pixel: a 10 km square is 100 px a
side. The figures a measure step would read off the datasets (area, vertex spacing) are given."""

import json
import pickle
from pathlib import Path

import pytest
import shapely
from shapely.affinity import translate
from shapely.geometry import MultiPolygon, box

from src import outlines

REPO = Path(__file__).resolve().parents[1]
PX = 100.0
SQUARE = box(0, 0, 10_000, 10_000)            # 100 x 100 px, 100 km2
STRIP = box(0, 0, 200_000, 10_000)           # 2000 x 100 px, 2,000 km2
TH = outlines.Thresholds()


def _pub(km2, infobox=None):
    """A published entry: one unqualified Wikidata figure, and optionally an infobox total."""
    pub = {"wikidata_item": "Q1",
           "wikidata": [{"km2": km2, "kind": "unqualified", "when": "", "raw": []}],
           "wikidata_primary": {"km2": km2, "kind": "unqualified", "when": "", "raw": []}}
    if infobox is not None:
        pub["wikipedia"] = {"title": "T", "cite": "wiki:en:1@2",
                            "area_km2": {"km2": infobox, "refs": [], "ref_kinds": []}}
    return pub


def _rec(code, geoms, areas=None, spacing=None, px=PX):
    """A measure record as `outlines.measure` writes it, from projected outlines."""
    figures, pairs = outlines.round_one(geoms, px)
    per = {}
    for s, g in geoms.items():
        per[s] = {"area_km2": (areas or {}).get(s, g.area / 1e6), "spacing_m": (spacing or {}).get(s, 50.0),
                  "vertices": 5, **figures[s]}
    return {"code": code, "join": {s: "synthetic" for s in geoms}, "sources": sorted(geoms), "render": None,
            "main_m_per_px": px, "detail_m_per_px": None, "px_m": px, "per_source": per, "pairs": pairs,
            "seconds": 0.0}


def _analyse(geoms, pub, **kw):
    return outlines.analyse(_rec("AAA", geoms, kw.pop("areas", None), kw.pop("spacing", None)), pub, TH,
                            geoms, **kw)


# --------------------------------------------------------------------------- the consensus

def test_the_consensus_is_the_majority_with_ties_counted_half():
    left, right = box(0, 0, 10_000, 10_000), box(5_000, 0, 15_000, 10_000)
    # Two others, which overlap on half: the overlap is the majority, each one's own half a tie.
    c = outlines.against_consensus(left, [left, right])
    assert c["consensus_km2"] == pytest.approx(50 + 0.5 * 100)
    # Against itself and its twin, a source differs by the tied half it does not cover, counted half.
    assert c["sd_km2"] == pytest.approx(0.5 * 100)
    # Three others: a strict majority is two of them.
    levels = outlines.cover_levels([left, right, left])
    assert levels[1].area == pytest.approx(left.area)
    assert outlines.against_consensus(left, [left, right, left])["sd_km2"] == pytest.approx(0)


def test_a_grossly_wrong_source_leaves_everyone_elses_consensus():
    # Four agree; one is 40 times too big, and fails extent, so it leaves the others' pool.
    bad = shapely.affinity.scale(SQUARE, 6.3, 6.3)
    geoms = {"ne": SQUARE, "gadm": SQUARE, "gb": SQUARE, "ovt": SQUARE, "cod": bad}
    out = _analyse(geoms, _pub(100))
    assert out["excluded_from_consensus"] == ["cod"]
    assert out["consensus_pool"] == ["ne", "gadm", "gb", "ovt"]
    assert out["sources"]["ne"]["test"]["consensus_of"] == ["gadm", "gb", "ovt"]
    assert out["sources"]["cod"]["fails"][0] == "extent"
    # With fewer than two clean sources left, nobody is excluded.
    out = _analyse({"ne": SQUARE, "gadm": bad}, _pub(100))
    assert out["excluded_from_consensus"] == []


# --------------------------------------------------------------------------- the three correctness tests

def test_extent_is_measured_against_the_closest_published_figure():
    geoms = {"ne": SQUARE, "gadm": SQUARE, "gb": SQUARE}
    out = _analyse(geoms, _pub(100), areas={"ne": 130.0, "gadm": 120.0, "gb": 100.0})
    assert out["sources"]["ne"]["fails"] == ["extent"]          # 30% off
    assert out["sources"]["gadm"]["extent_fail"] is False       # 20% off, within 25%
    assert out["published"]["from"] == "Wikidata Q1 P2046 (unqualified)"
    # A second published figure: 130 km2 is then within it, and the test says which it passed against.
    out = _analyse(geoms, _pub(100, infobox=130.0), areas={"ne": 130.0, "gadm": 120.0, "gb": 100.0})
    ne = out["sources"]["ne"]
    assert ne["extent_fail"] is False and ne["extent_rel"] == pytest.approx(0.3)
    assert ne["extent_best_against"].startswith("English Wikipedia infobox area_km2")
    # No published figure: extent is not tested.
    out = _analyse(geoms, {})
    assert out["sources"]["ne"]["extent_fail"] is None and out["published"] is None


def test_ground_fails_on_more_than_a_pixel_of_edge():
    fat = SQUARE.buffer(2 * PX, join_style="mitre")             # every edge 2 px out
    slim = SQUARE.buffer(0.5 * PX, join_style="mitre")          # half a pixel out
    out = _analyse({"ne": fat, "gadm": SQUARE, "gb": SQUARE, "ovt": SQUARE, "cod": slim}, _pub(110))
    assert out["sources"]["ne"]["test"]["sd_px"] == pytest.approx(2.0, rel=0.05)
    assert out["sources"]["ne"]["fails"] == ["ground"]
    assert out["sources"]["cod"]["fails"] == []
    # Disjoint from the consensus: ground fails whatever the figures.
    far = translate(SQUARE, 1_000_000, 0)
    out = _analyse({"ne": far, "gadm": SQUARE, "gb": SQUARE}, _pub(100))
    assert out["sources"]["ne"]["test"].get("disjoint") and "ground" in out["sources"]["ne"]["fails"]


def test_position_fails_on_a_centroid_more_than_two_pixels_off():
    # A long strip moved along itself: under a tenth of a pixel of edge, but the centroid moves.
    moved = translate(STRIP, 2.5 * PX, 0)
    nudged = translate(STRIP, 1.5 * PX, 0)
    out = _analyse({"ne": moved, "gadm": STRIP, "gb": STRIP, "ovt": STRIP, "cod": nudged}, _pub(2000))
    ne = out["sources"]["ne"]
    assert ne["test"]["sd_px"] < 0.2
    assert ne["position_px"] > 2 and ne["fails"] == ["position"]
    assert out["sources"]["cod"]["fails"] == []


def test_position_is_per_landmass_where_posfix_measured_it():
    # Two landmasses far apart; one source draws the small one 5 px east of the others. posfix
    # weighs each landmass's centroid offset by its consensus area.
    small = box(0, 0, 1_000, 1_000)
    far = translate(SQUARE, 500_000, 0)
    shifted = MultiPolygon([translate(small, 5 * PX, 0), far])
    whole = MultiPolygon([small, far])
    geoms = {"ne": shifted, "gadm": whole, "gb": whole, "ovt": whole}
    a = _analyse(geoms, _pub(101))
    fix = outlines.per_landmass(geoms, a)
    assert fix["clusters"] == 2
    assert fix["ne"] == pytest.approx(5 * 1 / 101) and fix["gadm"] == pytest.approx(0)
    assert outlines.per_landmass({"ne": SQUARE, "gadm": SQUARE}, a) == {"clusters": 1}
    # analyse takes the per-landmass figure in place of the single centroid, and says so.
    out = _analyse(geoms, _pub(101), posfix={"clusters": 2, "ne": 2.5, "gadm": 0.1})
    ne = out["sources"]["ne"]
    assert ne["position_landmasses"] == 2 and ne["position_px"] == 2.5 and ne["fails"] == ["position"]
    assert ne["position_px_single_centroid"] == pytest.approx(a["sources"]["ne"]["position_px"])
    assert "position_landmasses" not in out["sources"]["gb"]


def test_composition_is_reported_not_failed():
    island = translate(box(0, 0, 2_000, 2_000), 50_000, 0)
    geoms = {"ne": MultiPolygon([SQUARE, island]), "gadm": SQUARE, "gb": SQUARE}
    out = _analyse(geoms, _pub(100))
    ne = out["sources"]["ne"]
    assert ne["composition_differs"] and ne["test"]["only_here_km2"] == pytest.approx(4.0)
    assert ne["fails"] == []


# --------------------------------------------------------------------------- economy

def test_economy_takes_the_coarsest_within_a_pixel_else_the_finest():
    geoms = {"ne": SQUARE, "gadm": SQUARE, "gb": SQUARE, "ovt": SQUARE}
    out = _analyse(geoms, _pub(100), spacing={"ne": 30.0, "gadm": 80.0, "gb": 150.0, "ovt": 50.0})
    assert out["passers"] == ["ne", "gadm", "gb", "ovt"]
    assert out["recommended"] == "gadm"                       # 80 m on a 100 m pixel
    assert out["recommended_why"].startswith("coarsest passing source")
    out = _analyse(geoms, _pub(100), spacing={"ne": 300.0, "gadm": 180.0, "gb": 150.0, "ovt": 500.0})
    assert out["recommended"] == "gb"                         # none resolves: the finest
    # The five-source rule leaves the World Bank out; CGAZ is never a candidate.
    extra = {"wb": {"area_km2": 100.0, "spacing_m": 90.0, "vertices": 5,
                    "test": outlines.test_against(SQUARE, [SQUARE] * 4, ["ne", "gadm", "gb", "ovt"], PX, 2.0)},
             "cgaz": {"area_km2": 100.0, "spacing_m": 99.0, "vertices": 5,
                      "test": outlines.test_against(SQUARE, [SQUARE] * 4, ["ne", "gadm", "gb", "ovt"], PX, 2.0)}}
    out = _analyse(geoms, _pub(100), spacing={"ne": 30.0, "gadm": 80.0, "gb": 150.0, "ovt": 50.0}, extra=extra)
    assert out["recommended"] == "wb" and out["recommended_five"] == "gadm"
    assert out["sources"]["cgaz"]["candidate"] is False and "cgaz" not in out["passers"]


def test_no_passer_names_a_provisional_source_failing_only_on_position():
    # Two sources 2.5 px apart: each is the other's consensus, and both fail on position alone.
    out = _analyse({"ne": STRIP, "gadm": translate(STRIP, 2.5 * PX, 0)}, _pub(2000),
                   areas={"ne": 2010.0, "gadm": 2001.0})
    assert out["recommended"] is None and out["passers"] == []
    assert out["provisional"] == "gadm"


# --------------------------------------------------------------------------- the published area

def test_the_published_area_prefers_whole_then_unqualified_then_land_then_the_latest():
    vals = outlines.wikidata_areas({"area": [
        "100 Q712226 @2010-01-01",
        "120 Q712226 @2020-01-01",
        "90 Q712226 @2021-01-01 of Q11081619 land",
        "5 Q712226 @2021-01-01 of Q165 sea",
        "1 Q232291",
    ]})
    kinds = {(v["kind"], v["km2"]) for v in vals}
    assert ("unqualified", 120.0) in kinds and ("land", 90.0) in kinds and ("sea", 5.0) in kinds
    assert ("unqualified", 2.589988) in kinds                  # square miles, converted
    assert outlines.primary(vals)["km2"] == 120.0              # unqualified beats land; the latest
    assert outlines.primary(vals + [{"km2": 130.0, "kind": "whole", "when": "", "raw": []}])["km2"] == 130.0
    assert outlines.primary([v for v in vals if v["kind"] == "land"])["km2"] == 90.0
    # Two P518 values on one statement are one figure for both parts.
    both = outlines.wikidata_areas({"area": ["50 Q712226 of Q11081619 land", "50 Q712226 of Q165 sea"]})
    assert len(both) == 1 and both[0]["kind"] == "land+sea"


def test_the_infobox_figure_is_a_candidate_and_stands_in_without_wikidata():
    text = ("{{Infobox country\n| area_km2 = 1,234.5<ref>{{cite web |url=https://www.stat.gov.xx/a }}</ref>\n"
            "| area_label2 = [[Land]]\n| area_data2 = 1,200\n}}")
    ib = outlines.infobox_area(text)
    assert ib["area_km2"] == {"km2": 1234.5, "refs": ["https://www.stat.gov.xx/a"], "ref_kinds": ["official"]}
    assert ib["area_label2"] == "Land" and ib["area_data2"]["km2"] == 1200.0
    pub = {"wikipedia": {"title": "X", "cite": "wiki:en:1@2", **ib}}
    prim, cands = outlines.published(pub)
    assert prim["km2"] == 1234.5 and [c["kind"] for c in cands] == ["total", "Land"]
    prim, cands = outlines.published({**_pub(1000), **pub})
    assert prim["from"] == "Wikidata Q1 P2046 (unqualified)" and len(cands) == 3


# --------------------------------------------------------------------------- --only and the report

def _work(tmp_path, cards):
    work = outlines.Work(tmp_path / "work")
    work.geoms.mkdir(parents=True)
    lines, pub = [], {}
    for code, geoms in cards.items():
        lines.append(json.dumps(_rec(code, geoms)))
        pub[code] = _pub(100)
        with open(work.geoms / f"{code}.pkl", "wb") as fh:
            pickle.dump({"crs": "synthetic", "px": PX, "geoms": {s: shapely.to_wkb(g) for s, g in geoms.items()}}, fh)
    work.measure.write_text("\n".join(lines) + "\n", encoding="utf-8")
    work.published.write_text(json.dumps(pub), encoding="utf-8")
    return work


def test_an_only_run_gives_the_card_the_row_a_full_run_gives_it(tmp_path):
    cards = {"AAA": {"ne": SQUARE, "gadm": SQUARE, "gb": SQUARE},
             "BBB": {"ne": SQUARE.buffer(3 * PX, join_style="mitre"), "gadm": SQUARE, "gb": SQUARE},
             "CCC": {"ne": SQUARE, "gadm": translate(SQUARE, 3 * PX, 0), "gb": SQUARE}}
    full = _work(tmp_path / "full", cards)
    alone = _work(tmp_path / "alone", cards)
    outlines.main(["--analyse", "--report", "--work", str(full.root), "--out", str(tmp_path / "full")])
    outlines.main(["--analyse", "--report", "--only", "BBB", "--work", str(alone.root),
                   "--out", str(tmp_path / "alone")])
    a = json.loads((tmp_path / "full" / "outline_sources.json").read_text(encoding="utf-8"))
    b = json.loads((tmp_path / "alone" / "outline_sources.json").read_text(encoding="utf-8"))
    assert list(b["countries"]) == ["BBB"]
    assert b["countries"]["BBB"] == a["countries"]["BBB"]
    assert set(a) == set(b)
    assert a["countries"]["BBB"]["ne_fails"] == ["ground"]
    # A later --only run replaces its card's row and keeps the rest.
    outlines.main(["--analyse", "--only", "CCC", "--work", str(full.root)])
    kept = json.loads(full.analysis.read_text(encoding="utf-8"))["countries"]
    assert set(kept) == {"AAA", "BBB", "CCC"} and full.analysis_prev.exists()
    # The stored report, where it is on disk, has the same shape.
    stored = REPO / "reports" / "outline_sources.json"
    if stored.exists():
        s = json.loads(stored.read_text(encoding="utf-8"))
        assert set(s) == set(a)
        row = next(iter(s["countries"].values()))
        assert set(a["countries"]["BBB"]) - {"provisional", "provisional_why", "error"} <= set(row)
        assert set(a["countries"]["BBB"]["sources"]["ne"]) <= set(row["sources"]["ne"]) | {
            "position_px_single_centroid", "position_landmasses"}


def test_a_partial_report_never_replaces_the_full_one(tmp_path):
    with pytest.raises(SystemExit):
        outlines.main(["--report", "--only", "AAA", "--work", str(tmp_path)])


def test_compare_separates_verdicts_from_figures():
    old = {"recommended": "gb", "sources": {"ne": {"fails": ["ground"], "area_km2": 1.0, "test": {"sd_px": 2.0}}}}
    new = {"recommended": "gb", "sources": {"ne": {"fails": ["ground"], "area_km2": 1.0 + 1e-12,
                                                   "test": {"sd_px": 2.5}}}}
    r = outlines.compare_rows(new, old)
    assert r["verdicts"] == [] and [f[0] for f in r["figures"]] == ["sources.ne.test.sd_px"] and r["close"] == 1
    new["sources"]["ne"]["fails"] = []
    assert [f[0] for f in outlines.compare_rows(new, old)["verdicts"]] == ["sources.ne.fails"]
