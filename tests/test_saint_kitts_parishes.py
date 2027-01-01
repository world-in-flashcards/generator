"""Saint Kitts and Nevis's 14 parishes drawn from Overture's counties, under their ISO 3166-2 codes: GADM 4.1 draws
Dieppe Bay Town, the capital of Saint John Capisterre (KN-06), in Saint Paul Capisterre (KN-09)."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest
from shapely.geometry import Point
from shapely.ops import unary_union

from src import boundaries, config, datasets, overture

AREAS = datasets.path("overture") / overture.prefix(overture.RELEASE, "divisions", "division_area")
PARISHES = {f"KN-{n:02d}" for n in range(1, 16)} - {"KN-14"}
needs_data = pytest.mark.skipif(not any(AREAS.glob("*.parquet")), reason="Overture not mirrored")


@pytest.fixture(scope="module")
def store():
    return boundaries.BoundaryStore.from_config(config.RunConfig.load(Path("config.toml")), allow_download=False)


def test_the_tables_name_every_parish():
    assert set(boundaries.OVERTURE_COUNTY_CODES["KNA"].values()) == PARISHES


@needs_data
def test_every_parish_holds_its_own_capital(store):
    parishes = store.subdivision_frame("KNA")
    assert store.subdivision_source("KNA") == "ovt2" and set(parishes.index) == PARISHES
    with open(datasets.tables("capital_points.tsv"), encoding="utf-8-sig", newline="") as fh:
        points = {row["code"]: Point(float(row["lon"]), float(row["lat"]))
                  for row in csv.DictReader(fh, delimiter="\t") if row["code"] in PARISHES}
    assert set(points) == PARISHES
    for code, point in points.items():
        assert [c for c, g in parishes.geometry.items() if g.covers(point)] == [code]


@needs_data
def test_the_countrys_outline_is_the_parishes_coast(store):
    outline, parishes = store.country_geometry("KNA"), unary_union(list(store.subdivision_frame("KNA").geometry))
    assert outline.symmetric_difference(parishes).area / outline.area < 0.01
