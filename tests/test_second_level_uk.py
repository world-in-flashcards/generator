"""The United Kingdom's 65 councils and England's 48 ceremonial counties as the tables have them (ruled 2026-12-29 by Jens
Nordmark (@nordmarj))."""

from collections import Counter
from pathlib import Path

import pytest

from src import boundaries, datasets, iso3166_2, keys, mapparts, secondlevel, sharedmaps
from src.codes import Level, RegionCode

ENGLISH = {code: entry for code, entry in boundaries.TIER_JOINED.items() if code.startswith("GB-")}


def test_the_councils_by_country_and_by_kind():
    units = secondlevel.of_country("GBR")
    assert Counter((u.parent, u.category) for u in units) == {
        ("GB-SCT", "council area"): 32, ("GB-WLS", "county"): 11, ("GB-WLS", "county borough"): 11,
        ("GB-NIR", "district"): 11}
    assert {(u.dataset, u.level) for u in units} == {("ovt", 2)} and all(len(u.units) == 1 for u in units)
    assert all(iso3166_2.holds(u.code) for u in units)


def test_england_is_a_gap_and_its_counties_share_out_the_gaps_councils():
    (gap,) = secondlevel.gaps_of("GBR")
    assert gap.card == "GB-ENG" and len(gap.units) == len(set(gap.units)) == 151
    assert len(ENGLISH) == 48 and {entry[1] for entry in ENGLISH.values()} == {"ceremonial county"}
    assert sorted(unit for entry in ENGLISH.values() for unit in entry[2]) == sorted(gap.units)
    assert not {u.unit for u in secondlevel.of_country("GBR")} & set(gap.units)


def test_a_county_code_the_register_lacks_is_provisional_and_meets_no_iso_code():
    ours = {code for code in ENGLISH if not iso3166_2.holds(code)}
    assert len(ours) == 33 and ours <= set(iso3166_2.PROVISIONAL)
    assert all(code.startswith("GB-C") and len(code) == 7 for code in ours)


def test_each_card_is_framed_on_its_own_country_and_only_a_council_asks_on_the_kingdom():
    parts = {"GB-SCT": "scotland", "GB-WLS": "wales", "GB-NIR": "northern ireland"}
    for unit in secondlevel.of_country("GBR"):
        assert mapparts.part_of(unit.code) == ("GBR", parts[unit.parent])
        assert mapparts.tap_map_of(unit.code) == "GBR-l2"
    for code in ENGLISH:
        assert mapparts.tap_map_of(code) is None and sharedmaps.question_stem(code, "GBR") == "GBR-a"
    # Which part a county is in is read from the ground (below); the kingdom has one, its map named as the tier's is.
    assert {r: row for r, row in mapparts.tier_rows().items() if row[0] == "GBR"} == {"GB-ENG": ("GBR", "england", "main", "a")}
    assert "GB-ENG" not in mapparts.rows()


@pytest.mark.skipif(not (datasets.path() / "overture").exists(), reason="the Overture mirror is not here")
def test_all_48_counties_lie_in_england():
    from src.config import RunConfig

    store = boundaries.BoundaryStore.from_config(RunConfig.load(Path("config.toml")))
    assert mapparts.tier_homes(store, "GBR") == {code: ("GBR", "england") for code in sorted(ENGLISH)}
    assert mapparts.tier_stems(store, [RegionCode(value=c, level=Level.ADM1, country="GBR") for c in ENGLISH]) == {}


def test_every_card_has_a_live_key():
    held = {e.code: e for e in keys.load_entities()}
    for code in [*ENGLISH, *(u.code for u in secondlevel.of_country("GBR"))]:
        assert held[code].status == keys.LIVE, code


def test_stockton_is_shared_along_the_tees():
    moves = [move for giver, entries in boundaries.OVERTURE_GROUND_MOVED.items()
             if giver == "96c08ef9-c70d-429e-a762-7564a9ef7031" for move in entries]
    assert len(moves) == 5 and {move[1] for move in moves} == {"fc07d7ac-4de1-4080-8567-f515a9231756"}
    assert "96c08ef9-c70d-429e-a762-7564a9ef7031" in ENGLISH["GB-CDUR"][2]
    assert "fc07d7ac-4de1-4080-8567-f515a9231756" in ENGLISH["GB-CNYK"][2]
