"""The Swan Islands (Islas del Cisne) are the Bay Islands' (HN-IB), where GADM 4.1 files them in Gracias a Dios (HN-GD)."""

from __future__ import annotations

from pathlib import Path

import pytest
from shapely.geometry import Point

from src import boundaries, config, datasets

needs_data = pytest.mark.skipif(not datasets.path("boundaries", "gadm41_HND.gpkg").exists(), reason="GADM not mirrored")


@needs_data
@pytest.mark.parametrize("island", [(-83.92889, 17.40917), (-83.89722, 17.41222)])
def test_both_islands_are_the_bay_islands(island):
    store = boundaries.BoundaryStore.from_config(config.RunConfig.load(Path("config.toml")), allow_download=False)
    units = store.adm1("HND").geometry
    assert [gid for gid, ground in units.items() if ground.covers(Point(island))] == ["HND.11_1"]
