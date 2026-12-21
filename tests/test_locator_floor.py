"""The locator's floor on the main map (ruled 2026-11-20 by Jens Nordmark (@nordmarj), the map design sweep's rulings).

A card `locator_floor_cards.tsv` lists draws its locator at least `prepared.LOCATOR_MAIN_FLOOR` (1.5) times its main
canvas wide, at most `locator_max_extent_km`; every other card's locator is the width its region's area gives, as
before, and only a listed card carries the rule in its key.
"""

import math
from types import SimpleNamespace

import numpy as np
import pytest
from shapely.geometry import box

from src import datasets, engine, locatorfloor, prepared
from src.codes import Level, RegionCode
from wif_map.render import DEFAULT_SPEC

LEAST = DEFAULT_SPEC.inset_extent_km * 1000.0
CAP = DEFAULT_SPEC.locator_max_extent_km * 1000.0


def test_the_floor_is_one_and_a_half_times_the_main_map_capped():
    small = 1.0e9                                   # 1,000 km2: the 12,000 km locator by its area
    assert prepared.locator_extent_m(small, DEFAULT_SPEC) == LEAST
    # Russia's shared 10,800 km frame: 16,200 km
    assert math.isclose(prepared.locator_extent_m(small, DEFAULT_SPEC, 10_800_000.0), 16_200_000.0)
    # the US Minor Outlying Islands' 15,600 km map: capped at 18,000 km
    assert prepared.locator_extent_m(small, DEFAULT_SPEC, 15_600_000.0) == CAP
    # a floor below the area's width changes nothing
    assert prepared.locator_extent_m(small, DEFAULT_SPEC, 2_000_000.0) == LEAST
    wide = 0.05 * 15_000_000.0 ** 2                 # an area that already makes a 15,000 km locator
    assert math.isclose(prepared.locator_extent_m(wide, DEFAULT_SPEC, 9_000_000.0), 15_000_000.0)
    # no main width, no floor: exactly as before
    assert prepared.locator_extent_m(wide, DEFAULT_SPEC, None) == prepared.locator_extent_m(wide, DEFAULT_SPEC)


def _stand_in(geometry, area_m2):
    layer = SimpleNamespace(area_m2=np.asarray([area_m2]))
    return SimpleNamespace(spec=DEFAULT_SPEC, card={"geometry": geometry}, _layer_of_target=lambda: (layer, 0, "own"))


def test_the_locator_canvas_takes_the_floor_only_where_given():
    region = box(40.0, 55.0, 41.0, 56.0)
    card = _stand_in(region, 1.0e9)
    _crs, extent, _c, (_lon, _lat, reach_km) = engine.Card.locator_canvas(card)
    assert extent[2] - extent[0] == LEAST
    _crs, extent, _c, (_lon, _lat, reach_km) = engine.Card.locator_canvas(card, 10_800_000.0)
    assert math.isclose(extent[2] - extent[0], 16_200_000.0)
    assert math.isclose(reach_km, 16_200.0 / 2 * math.sqrt(2) * 1.05)


@pytest.fixture(scope="module")
def real_engine():
    """The engine on the real prepared store, where it is built (`uv run python -m src.prepared --build`)."""
    eez = datasets.path("boundaries/World_EEZ_v12_20231025_LR.zip")
    if not eez.exists():
        pytest.skip("no boundary data")
    from src import lakesurvey

    cfg = lakesurvey._config(eez)
    if not (prepared.store_dir(cfg) / "world.pkl").exists():
        pytest.skip("no prepared store (uv run python -m src.prepared --build)")
    return engine.Engine(cfg)


def test_the_engine_floors_a_listed_cards_locator_on_its_main_canvas(real_engine, monkeypatch):
    # The engine asks its host for the floor with the card's own main canvas, and the host answers from the run's
    # `locator_floor_cards.tsv`: Moscow Oblast is listed, its locator 1.5 times Russia's shared frame.
    eng, rc = real_engine, RegionCode(value="RU-MOS", level=Level.ADM1, country="RUS")
    asked = []
    host = eng.locator_floor_main_m
    monkeypatch.setattr(eng, "locator_floor_main_m",
                        lambda code, extent: asked.append((code, tuple(extent))) or host(code, extent))
    plan = engine.Card(eng, rc).decide()
    main, locator = plan["main"].extent, plan["locator"][1]
    assert asked == [("RU-MOS", tuple(main))]
    assert math.isclose(locator[2] - locator[0], 1.5 * (main[2] - main[0]))
    # with no floor the same card's locator is the width its area gives
    monkeypatch.setattr(eng, "locator_floor_main_m", lambda code, extent: None)
    locator = engine.Card(eng, rc).decide()["locator"][1]
    assert locator[2] - locator[0] == LEAST


def _cfg(tmp_path, text=None):
    notes = tmp_path / "regions.tsv"
    if text is not None:
        (tmp_path / prepared.LOCATOR_FLOOR_FILE).write_text(text, encoding="utf-8")
    return SimpleNamespace(notes_file=notes)


def test_only_a_listed_card_is_floored(tmp_path):
    cfg = _cfg(tmp_path, "code\tmain_km\tlocator_km\tmeasured\nRU-MOS\t10819\t12000\t2026-11-20\n")
    extent = (-5_409_730.0, -3_689_762.0, 5_409_730.0, 3_689_762.0)
    assert math.isclose(prepared.locator_floor_main_m(cfg, "RU-MOS", extent), 10_819_460.0)
    assert prepared.locator_floor_main_m(cfg, "RU-SPE", extent) is None
    empty = tmp_path / "empty"
    empty.mkdir()
    assert prepared.locator_floor_main_m(_cfg(empty), "RU-MOS", extent) is None    # no table: no card is listed


def test_the_table_refuses_other_columns_and_a_card_twice(tmp_path):
    path = tmp_path / prepared.LOCATOR_FLOOR_FILE
    path.write_text("code\tmain_km\n", encoding="utf-8")
    with pytest.raises(ValueError, match="columns"):
        prepared.load_locator_floor(path)
    path.write_text("code\tmain_km\tlocator_km\tmeasured\nUMI\t1\t2\t3\nUMI\t1\t2\t3\n", encoding="utf-8")
    with pytest.raises(ValueError, match="twice"):
        prepared.load_locator_floor(path)


class _NoSea:
    """A store whose cards are all on large countries: the sea guard never fires."""

    def land_area_km2(self, code):
        return 1.0e6


def test_only_a_listed_card_carries_the_rule_in_its_key(tmp_path):
    cfg = _cfg(tmp_path, "code\tmain_km\tlocator_km\tmeasured\nUM-67\t15691\t12000\t2026-11-20\n")
    cfg.eez_path, cfg.eez_mode, cfg.eez_max_land_km2 = "x", "always", 10_000.0
    listed = RegionCode(value="UM-67", level=Level.ADM1, country="UMI")
    other = RegionCode(value="US-HI", level=Level.ADM1, country="USA")
    assert prepared.own_card_parts(_NoSea(), cfg, listed) == [("locator_floor", prepared.locator_floor_component())]
    assert prepared.own_card_parts(_NoSea(), cfg, other) == []
    assert "locator_floor" in prepared.MAP_PARTS and "locator_floor" not in prepared.SUPPLY_PARTS


def test_the_measurement_lists_a_card_narrower_than_its_floor():
    spec = DEFAULT_SPEC
    # Only a main map past 8,000 km can set a floor past the narrowest locator.
    widths = {"RU-MOS": 10_819_460.0, "FIN": 3_000_000.0, "UMI": 15_573_000.0, "EDGE": 8_000_000.0}
    assert locatorfloor.candidates(widths, spec) == ["RU-MOS", "UMI"]
    assert math.isclose(locatorfloor.floor_m(10_819_460.0, spec), 16_229_190.0)
    assert locatorfloor.floor_m(15_573_000.0, spec) == CAP
    record = {"RU-MOS-m.svg": {"canvases": {"main": {"extent": [-1.0, 0.0, 1.0, 1.0]}}},
              "RU-MOS-m.png": {"canvases": {"main": {"extent": [-1.0, 0.0, 1.0, 1.0]}}},
              "RU-MOS-q.svg": {"canvases": {"main": {"extent": [0.0, 0.0, 9.0, 1.0]}}},
              # an old PNG render's entry (UMI's 6,000 km map) does not stand for the SVG the deck ships
              "UMI-m.png": {"canvases": {"main": {"extent": [0.0, 0.0, 6.0, 1.0]}}},
              "UMI-m.svg": {"canvases": {"main": {"extent": [0.0, 0.0, 15.0, 1.0]}}},
              "FIN-m.png": {"canvases": {"main": {"extent": [0.0, 0.0, 3.0, 1.0]}}}}
    assert locatorfloor.main_widths(record) == {"RU-MOS": 2.0, "UMI": 15.0, "FIN": 3.0}


def test_the_committed_table_lists_russias_and_the_minor_outlying_islands_cards():
    rows = prepared.load_locator_floor(prepared.locator_floor_path(SimpleNamespace(notes_file=None)))
    assert len(rows) == 99
    assert {c for c in rows if c.startswith("RU-")} == {c for c in rows if c.startswith("RU")}
    assert sum(c.startswith("RU-") for c in rows) == 89 and "RU-MOW" in rows
    assert {"UMI"} | {c for c in rows if c.startswith("UM-")} == {c for c in rows if c.startswith("UM")}
    assert sum(c.startswith("UM-") for c in rows) == 9 and "RUS" not in rows
