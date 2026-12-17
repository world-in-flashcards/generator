"""The zone-hole measurement reads the render's canvases under the maps' own names."""

from __future__ import annotations

import pandas as pd
import pytest
from shapely.geometry import box

from src import workers, zoneholes
from src.boundaries import EEZ_CARD_COLUMN


class _Store:
    disputed_seas: dict = {}

    def eez(self):
        return pd.DataFrame({EEZ_CARD_COLUMN: ["MYT"]})

    def alpha2_to_alpha3(self):
        return {"YT": "MYT"}


def _canvas():
    return {"canvases": {"main": {"crs": "EPSG:4326", "extent": [0.0, 0.0, 10.0, 10.0], "mpp": 0.01}}}


@pytest.fixture
def holes(monkeypatch):
    monkeypatch.setattr(zoneholes, "added_holes", lambda store, iso3: box(0.0, 0.0, 1.0, 1.0))
    monkeypatch.setattr(workers, "tinted_waters", lambda store, cfg, code: object())


def test_a_card_drawn_as_svg_is_measured(holes):
    rows = zoneholes.measure(_Store(), None, {"MYT-m.svg": _canvas(), "YT-01-m.svg": _canvas()}, 0.0)
    assert rows["MYT"]["cards"] == "2"
    assert float(rows["MYT"]["max_px2"]) >= zoneholes.MIN_PX2


def test_an_older_png_record_is_still_read(holes):
    assert zoneholes.measure(_Store(), None, {"MYT-m.png": _canvas()}, 0.0)["MYT"]["cards"] == "1"


def test_a_record_naming_no_main_map_refuses_rather_than_empty_the_list(holes):
    with pytest.raises(SystemExit, match="no main map"):
        zoneholes.measure(_Store(), None, {"MYT-b1.svg": _canvas()}, 0.0)
