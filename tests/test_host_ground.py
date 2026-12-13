"""The host's ground under a moved card on a region question map (ruled 2026-11-20 by Jens Nordmark (@nordmarj)):
Svalbard, Baikonur and Western Sahara west of the Berm (B19) are cut out of Norway's, Kazakhstan's and Morocco's rows
and drawn as their own cards; under each the map carries an invisible path tagged with the host's code, so the front
still answers the moved card (the topmost tagged element) while the host's back judges a tap there inside the host
(`isPointInFill` on its elements). `sharedmaps.host_ground`, `host_ground_layer`, `with_host_ground`;
`questionmaps.HOST_GROUND_MAPS`, `host_ground_for`, `job_key`."""

from __future__ import annotations

import dataclasses
import re

import pytest

from src import questionmaps, sharedmaps
from src.clickcheck import QuestionMap
from src.codes import Level

SQUARE = "M0,0 10,0 10,10 0,10Z"
DRAWN = ('<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100" viewBox="0 0 100 100">'
         '<g fill="#dcdcdc"><path class="rg" data-code="NOR" d="M20,20 60,20 60,60 20,60Z"/>'
         f'<path class="rg" data-code="SJM" d="{SQUARE}"/></g></svg>')
NAMES = {"NOR": "Norway", "SJM": "Svalbard and Jan Mayen"}


def test_the_pairs_are_the_three_ruled():
    assert sharedmaps.HOST_GROUND_UNDER == {"ESH": ("MAR", "B19"), "KAB": ("KAZ", None), "SJM": ("NOR", None)}
    assert set(sharedmaps.HOST_GROUND_UNDER) <= sharedmaps.moved_land_codes()
    assert questionmaps.HOST_GROUND_MAPS == {"M49-015", "M49-143", "M49-154"}


def test_the_host_ground_is_the_moved_cards_land_as_drawn_only_where_the_host_is_asked():
    ground = sharedmaps.host_ground(None, {}, DRAWN, NAMES, frozenset({"NOR"}))
    assert set(ground) == {"NOR"} and ground["NOR"].equals(QuestionMap(DRAWN, land_fills=frozenset()).rg[1][2])
    assert sharedmaps.host_ground(None, {}, DRAWN, NAMES, frozenset({"SJM"})) == {}       # the host not asked here
    assert sharedmaps.host_ground(None, {}, DRAWN, {"NOR": "Norway"}, frozenset({"NOR"})) == {}   # no moved card


def test_the_layer_is_drawn_first_unpainted_and_read_as_the_hosts_land_under_the_card():
    layer = sharedmaps.host_ground_layer(sharedmaps.host_ground(None, {}, DRAWN, NAMES, frozenset({"NOR"})), NAMES)
    assert sharedmaps.host_ground_layer({}, NAMES) == "" and sharedmaps.with_host_ground(DRAWN, "") == DRAWN
    svg = sharedmaps.with_host_ground(DRAWN, layer)
    assert svg.startswith('<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100" viewBox="0 0 100 100">'
                          '<g class="wifhost"')
    path = re.search(r'<path class="rg hg"[^>]*>', svg).group(0)
    assert 'data-code="NOR"' in path and 'data-name="Norway"' in path
    # Never painted, even where the back highlights the host's elements (`.target` sets fill-opacity !important).
    assert sharedmaps.HOST_UNDER_STYLE in path and "fill-opacity:0 !important" in sharedmaps.HOST_UNDER_STYLE
    # Not a fill the drawing tags: the base's tagged codes are unchanged.
    assert sharedmaps.tagged_codes(svg) == sharedmaps.tagged_codes(DRAWN)
    # Read in document order, the host's path lies under the moved card's fill, which the front answers first.
    rg = QuestionMap(svg, land_fills=frozenset()).rg
    order = {code: o for o, code, _g, _i in reversed(rg)}
    assert [c for _o, c, _g, _i in rg] == ["NOR", "NOR", "SJM"] and order["NOR"] < order["SJM"]


def _job(stem: str):
    return questionmaps.QuestionJob(stem=stem, host="NOR", host_level=int(Level.COUNTRY), host_country="NOR",
                                    names=dict(NAMES), cards=("NOR", "SJM"), out_dir=".", config=None,
                                    members=("NOR", "SJM"), level=int(Level.COUNTRY))


def test_an_unlisted_map_that_would_carry_it_raises_and_a_listed_one_carries_it(monkeypatch):
    fields = {f.name for f in dataclasses.fields(questionmaps.QuestionJob)}
    assert {"stem", "host", "names", "cards", "level"} <= fields
    with pytest.raises(sharedmaps.HostGroundUnlisted, match=r"question_map_lists\.tsv \(host-ground-map\)"):
        questionmaps.host_ground_for(None, {}, DRAWN, _job("M49-151"), ("NOR",), "M49-151-q.svg")
    layer = questionmaps.host_ground_for(None, {}, DRAWN, _job("M49-154"), ("NOR",), "M49-154-q.svg")
    assert 'data-code="NOR"' in layer
    # A tile on which the host is not asked carries none, listed or not.
    assert questionmaps.host_ground_for(None, {}, DRAWN, _job("M49-151"), ("SJM",), "x.svg") == ""
    # A subdivision map carries none.
    sub = dataclasses.replace(_job("M49-151"), level=int(Level.ADM1))
    assert questionmaps.host_ground_for(None, {}, DRAWN, sub, ("NOR",), "x.svg") == ""


def test_only_the_listed_maps_keys_move(monkeypatch):
    listed, other = _job("M49-154"), _job("M49-151")
    before = {j.stem: questionmaps.job_key(j, {}) for j in (listed, other)}
    monkeypatch.setattr(sharedmaps, "HOST_UNDER_VERSION", sharedmaps.HOST_UNDER_VERSION + 1)
    assert questionmaps.job_key(listed, {}) != before["M49-154"]
    assert questionmaps.job_key(other, {}) == before["M49-151"]
