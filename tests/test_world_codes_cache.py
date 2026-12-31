"""The kept list of the world's cards is rebuilt when a table declares a card it lacks."""

import json

import pytest

from src import boundaries, lakesurvey, overlaycards, secondlevel
from src.codes import Level, RegionCode


@pytest.fixture
def rebuilt(monkeypatch):
    """Tables that declare one card of each kind, and how often the list is built anew."""
    cards = [RegionCode(value=v, level=Level(1), country="XXX") for v in ("XX-1", "XX-1-01", "XX-AREA")]
    calls = []
    monkeypatch.setattr(secondlevel, "units", lambda: {"XX-1-01": None})
    monkeypatch.setattr(boundaries, "TIER_UNITS", {"XX-AREA": None})
    monkeypatch.setattr(boundaries.BoundaryStore, "from_config", classmethod(lambda cls, cfg: None))
    monkeypatch.setattr(lakesurvey, "world_codes", lambda store, cfg: calls.append(1) or cards)
    return calls


@pytest.mark.parametrize("kept, builds", [
    (["XX-1", "XX-1-01", "XX-AREA"], 0),
    (["XX-1", "XX-AREA"], 1),
    (["XX-1", "XX-1-01"], 1),
])
def test_a_list_that_lacks_a_declared_card_is_built_anew(rebuilt, tmp_path, kept, builds):
    cache = tmp_path / "codes.json"
    cache.write_text(json.dumps([[v, 1, "XXX"] for v in kept]), encoding="utf-8")
    codes = overlaycards.world_codes(None, cache)
    assert len(rebuilt) == builds
    assert {c.value for c in codes} == {"XX-1", "XX-1-01", "XX-AREA"}
