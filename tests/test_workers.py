"""The country batches a world render is cut into, the backfill role, and `borders_in_water`'s quiet
handling of a row that misses the lake.

A country's cards share its prepared store entry (`src/prepared.py`), built once, so a country goes to
one batch unless it is bigger than a worker's fair share.
"""

import warnings
from concurrent.futures import Future

import geopandas as gpd
from shapely.geometry import box

from src import cli
from src.config import RunConfig
from wif_map.render import PARENT, borders_in_water
from src.workers import RenderJob, plan_batches


def test_only_the_parent_gap_is_backfilled_against_the_sea(monkeypatch):
    # The parent gap is backfilled against the sea (`render.backfill`, `engine.Card.gap_keep`); other land is drawn
    # as it is, and the sea is computed only for a canvas that draws a gap.
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from wif_map import render

    filled, seas = [], []
    monkeypatch.setattr(render, "backfill", lambda geoms, mpp, sea, spec: filled.append(len(geoms)) or [])

    def layer(role, shape):
        return render.ContextLayer(frame=gpd.GeoDataFrame(geometry=[shape], crs=render.WGS84), role=role)

    crs = render.laea(10.0, 0.0)
    fig, ax = plt.subplots()
    try:
        for layers in ([layer(render.WORLD, box(9, -1, 10, 1))],
                       [layer(render.WORLD, box(9, -1, 10, 1)), layer(PARENT, box(10, -1, 11, 1))]):
            render._draw_panel_context(ax, layers, crs, (10.0, 0.0, 1000.0), 100.0, render.DEFAULT_SPEC,
                                       metres_per_px=100.0, sea=lambda: seas.append(1) or box(0, 0, 1, 1))
    finally:
        plt.close(fig)
    assert filled == [1] and seas == [1]


# --- the GeoSeries.notna warning ----------------------------------------------------------


def test_lake_crossings_do_not_warn_about_empty_geometries():
    shapes = gpd.GeoSeries([box(0, 0, 1, 1), box(5, 5, 6, 6)])
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        lines = borders_in_water(shapes, box(0.5, 0.5, 2, 2))   # the second row misses the lake
    assert len(lines) == 1


# --- batches ------------------------------------------------------------------------------


def _jobs(*codes):
    config = RunConfig()
    return [
        RenderJob(code=c, level=0 if "." not in c else 1, country=c.split(".")[0],
                  out_path=f"{c}-m.png", config=config)
        for c in codes
    ]


def test_a_country_goes_to_one_batch_largest_first():
    jobs = _jobs("AND", "DEU", "DEU.1_1", "DEU.2_1", "FRA", "FRA.1_1", "RUS", "RUS.1_1",
                 "RUS.2_1", "RUS.3_1")
    batches = plan_batches(jobs, workers=2)
    codes = [[jobs[i].code for i in batch] for batch in batches]
    assert codes == [
        ["RUS", "RUS.1_1", "RUS.2_1", "RUS.3_1"],
        ["DEU", "DEU.1_1", "DEU.2_1"],
        ["FRA", "FRA.1_1"],
        ["AND"],
    ]


def test_a_batch_bigger_than_a_workers_share_is_split_in_order():
    jobs = _jobs("CHE", *[f"RUS.{n}_1" for n in range(1, 10)])
    batches = plan_batches(jobs, workers=4)          # fair share ceil(10 / 4) = 3
    codes = [[jobs[i].code for i in batch] for batch in batches]
    assert codes[:3] == [["RUS.1_1", "RUS.2_1", "RUS.3_1"], ["RUS.4_1", "RUS.5_1", "RUS.6_1"],
                         ["RUS.7_1", "RUS.8_1", "RUS.9_1"]]
    assert codes[3] == ["CHE"]
    assert sorted(i for batch in batches for i in batch) == list(range(len(jobs)))


def test_one_worker_or_none_needs_no_split():
    jobs = _jobs("RUS", "RUS.1_1", "RUS.2_1")
    assert plan_batches(jobs, workers=1) == [[0, 1, 2]]
    assert plan_batches([], workers=4) == []


def test_results_and_progress_come_in_input_order_whatever_finishes_first(monkeypatch):
    """Batches finish in any order; the stats, and the progress lines, never follow it."""
    jobs = _jobs("AND", "DEU", "DEU.1_1", "RUS", "RUS.1_1", "RUS.2_1", "ZWE")

    class InlinePool:
        def __init__(self, max_workers):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def submit(self, fn, batch):
            future = Future()
            future.set_result(fn(batch))
            return future

    def fake_batch(batch):
        return [(job.code, {"code": job.code}) for job in batch]

    reported = []
    monkeypatch.setattr(cli, "ProcessPoolExecutor", InlinePool)
    monkeypatch.setattr(cli, "render_batch", fake_batch)
    # The last batch submitted - the smallest - finishes first.
    monkeypatch.setattr(cli, "as_completed", lambda futures: list(reversed(futures)))
    monkeypatch.setattr(cli, "_report", lambda done, total, code, stats: reported.append((done, code)))

    stats = cli._render_all(jobs, workers=3)

    order = [job.code for job in jobs]
    assert list(stats) == order
    assert all(stats[code] == {"code": code} for code in order)
    assert reported == list(enumerate(order, start=1))
