"""The GADM edition stamp carries the repairs that redraw a country's ground (ruled 2026-10-21 by Jens
Nordmark (@nordmarj)).

A stamp of the GPKG's size and mtime alone lets a comparison made before a carve, a refiled part or a
moved border read as current: on 2026-10-21 Bahamas, Egypt and Guinea were three reports behind their
cards and nothing said so. So `agreement.edition` takes `datastamp.gadm_repairs`, the slice the map key
uses, and `crosswalk --combine` names such a report stale - and only that country's.
"""

from pathlib import Path

import pytest

from src import agreement, boundaries, datastamp
from src import datasets

DATA = datasets.path("boundaries")


def _gadm(iso3: str) -> dict:
    return agreement.edition("gadm", iso3, DATA)


def test_a_country_no_repair_touches_is_stamped_exactly_as_before():
    assert datastamp.gadm_repairs("SWE") == {}
    assert set(_gadm("SWE")) == {"version", "file"}


def test_each_committed_repair_is_in_its_own_countrys_stamp():
    for iso3 in boundaries.GADM_MISFILED_GROUND:
        assert "misfiled" in _gadm(iso3)
    for entry in boundaries.GADM_CARVED.values():
        assert _gadm(entry[0])["carved"]["algorithm"] == boundaries.GADM_CARVED_ALGORITHM_VERSION
    for receiver in boundaries.GADM_GROUND_MOVED:
        assert "ground_moved" in _gadm(receiver.split(".")[0])


def _stored(*countries: str) -> list[dict]:
    """Reports as a run would have written them today."""
    return [{"iso3": c, "editions": {"gadm": _gadm(c)}} for c in countries]


def _stale(results) -> list[str]:
    return sorted({s["iso3"] for s in agreement.stale_editions(results, DATA)})


def test_a_report_made_before_a_new_carve_is_stale_and_no_other_country_is(monkeypatch):
    results = _stored("SWE", "FIN", "GIN")
    assert _stale(results) == []
    monkeypatch.setitem(boundaries.GADM_CARVED, "SE-XX", ("SWE", "Test", "Region", ("SWE.1.1_1",)))
    assert _stale(results) == ["SWE"]


def test_a_carve_version_bump_stales_only_the_carved_countries(monkeypatch):
    results = _stored("SWE", *sorted({entry[0] for entry in boundaries.GADM_CARVED.values()}))
    monkeypatch.setattr(boundaries, "GADM_CARVED_ALGORITHM_VERSION", boundaries.GADM_CARVED_ALGORITHM_VERSION + 1)
    assert _stale(results) == sorted({entry[0] for entry in boundaries.GADM_CARVED.values()})


@pytest.mark.parametrize("table, key, value", [
    ("GADM_MISFILED_GROUND", "FIN", (("FIN.1_1", "FIN.2_1", "row", 25.0, 65.0),)),
    ("GADM_GROUND_MOVED", "FIN.1_1", ("FIN.2_1", ("ovt", "FI-10"))),
])
def test_a_report_made_before_ground_was_moved_is_stale(monkeypatch, table, key, value):
    results = _stored("SWE", "FIN")
    monkeypatch.setitem(getattr(boundaries, table), key, value)
    assert _stale(results) == ["FIN"]


def test_a_report_stamped_before_the_repairs_entered_the_stamp_reads_stale_where_one_applies():
    # A report stamped with the file alone, as one written before the repairs entered the stamp is.
    old = [{"iso3": c, "editions": {"gadm": {"version": "4.1", "file": _gadm(c)["file"]}}} for c in ("SWE", "GIN")]
    assert _stale(old) == ["GIN"]


def test_combine_announces_such_a_report(capsys):
    from src import crosswalk

    old = [{"iso3": "GIN", "editions": {"gadm": {"version": "4.1", "file": _gadm("GIN")["file"]}}}]
    stale = crosswalk.report_stale(old, DATA)
    assert [s["iso3"] for s in stale] == ["GIN"]
    assert "GIN: gadm (the geometry was compared)" in capsys.readouterr().out
