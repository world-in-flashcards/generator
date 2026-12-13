"""Join keys from several datasets, and the per-unit connections they are read from.

Synthetic agreement results stand in for the real 6.5 MB report: what is tested is what decides -
which identifiers are ISO codes, which verdicts make two units the same, and what happens when the
datasets drawing one unit give it different codes.
"""

from __future__ import annotations

from pathlib import Path

import pycountry
import pytest

from src import connections, crosswalk, evidence
from src.config import load_subdivision_sources


def result(iso3, pairs, names):
    return {"iso3": iso3, "deck_source": "gadm", "datasets": {d: len(n) for d, n in names.items()},
            "names": names, "pairs": [{"a": a, "b": b, "units": units} for a, b, units in pairs],
            "deck_units": []}


def gadm_unit(code, iso3="KEN", name="Baringo", **legacy):
    fields = dict(code=code, country=iso3, name=name, category="county", iso_3166_2=None,
                  ne_name=None, ne_local=None, verdict=crosswalk.NO_OVERLAP)
    fields.update(legacy)
    return crosswalk.Match(**fields)


# --- which identifiers are ISO codes --------------------------------------------------------------


def test_geoboundaries_spellings_are_normalised_and_shape_ids_are_not_codes():
    assert connections.iso_code("gb", "KP07", "PRK") == ("KP-07", connections.OK)
    assert connections.iso_code("gb", "49756563B34226909336254", "SGP") == (None, connections.UNCODED)
    assert connections.iso_code("ovt", "a7acf829-cc0b-4c23-8f1d-e5a6bfb4b839", "SGP")[0] is None


def test_a_withdrawn_code_is_renamed_before_the_register_is_asked():
    assert connections.iso_code("gb", "EE-44", "EST") == ("EE-45", connections.OK)


def test_natural_earths_corrections_apply_to_its_own_codes_only():
    names = {"IR-15": "Kerman"}
    assert connections.iso_code("ne", "IR-15", "IRN", names) == ("IR-08", connections.OK)
    # The same code from geoBoundaries is taken as written: the correction is keyed on
    # Natural Earth's polygon name, and says nothing about another dataset's polygon.
    assert connections.iso_code("gb", "IR-15", "IRN", names) == ("IR-15", connections.OK)


def test_a_code_the_register_lacks_is_not_a_key_unless_it_is_provisional():
    assert connections.iso_code("ne", "BM-DEV", "BMU") == (None, connections.NOT_IN_REGISTER)
    assert connections.iso_code("ovt", "NO-31", "NOR") == ("NO-31", connections.OK)
    assert connections.iso_code("ne", "AX-X09~", "ALA") == (None, connections.UNCODED)


# --- the per-unit table ---------------------------------------------------------------------------


def kenya(gb_code="KE-01", ovt_code="KE-01", gb_verdict="same", ovt_verdict="redrawn"):
    return result("KEN", [
        ("gadm", "gb", [["KEN.1_1", gb_code, 0.98, 0.98, gb_verdict]]),
        ("gb", "gadm", [[gb_code, "KEN.1_1", 0.98, 0.98, gb_verdict]]),
        ("gadm", "ovt", [["KEN.1_1", ovt_code, 0.8, 0.8, ovt_verdict]]),
        ("gadm", "ne", [["KEN.1_1", "KE-700", 1.0, 0.0, "unmatched"]]),
    ], {"gadm": {"KEN.1_1": "Baringo"}, "gb": {gb_code: "Baringo"}, "ovt": {ovt_code: "Baringo County"},
        "ne": {"KE-700": "Rift Valley"}})


def test_every_unit_carries_its_counterpart_in_every_other_dataset():
    table = connections.build([kenya()])
    unit = table["countries"]["KEN"]["units"]["gadm"]["KEN.1_1"]
    assert set(unit["to"]) == {"gb", "ovt", "ne"}
    assert table["countries"]["KEN"]["units"]["gb"]["KE-01"]["iso"] == "KE-01"
    assert table["countries"]["KEN"]["units"]["ne"]["KE-700"]["iso_status"] == connections.NOT_IN_REGISTER


def test_only_same_or_redrawn_is_a_counterpart():
    table = connections.build([kenya()])
    assert connections.counterpart(table, "KEN", "gadm", "KEN.1_1", "ovt")["verdict"] == "redrawn"
    # Rift Valley holds all of Baringo, but Baringo is a sliver of it: the Abruzzo-in-Pescara trap.
    assert connections.counterpart(table, "KEN", "gadm", "KEN.1_1", "ne") is None
    assert connections.counterpart(table, "KEN", "gadm", "KEN.9_1", "gb") is None


def test_a_country_that_failed_is_kept_with_its_error():
    table = connections.build([{"iso3": "CAN", "error": "boom"}])
    assert table["countries"]["CAN"] == {"error": "boom"}


def test_why_a_dataset_has_no_units_here_travels_with_the_country():
    # Otherwise a dataset that failed and one that draws nothing look alike here too.
    record = kenya()
    record["missing"] = {"cod": {"reason": "absent", "detail": "no first-level units for KEN"}}
    assert connections.build([record])["countries"]["KEN"]["missing"]["cod"]["reason"] == "absent"
    assert "missing" not in connections.build([kenya()])["countries"]["KEN"]


def test_the_report_round_trips(tmp_path: Path):
    table = connections.build([kenya()])
    connections.write(table, tmp_path)
    loaded = connections.load(tmp_path)
    assert loaded["countries"] == table["countries"]
    assert loaded["summary"]["gadm~gb"] == {"units": 1, "with_counterpart": 1}


# --- combining the datasets' codes ----------------------------------------------------------------


def test_datasets_that_agree_give_the_key_and_say_who_agreed():
    [m] = crosswalk.combine([gadm_unit("KEN.1_1")], connections.build([kenya()]))
    assert (m.join_key, m.key_verdict, m.key_from) == ("KE-01", crosswalk.AGREED, ["gb", "ovt"])
    assert crosswalk.join_keys([m]) == {"KEN.1_1": "KE-01"}


def test_datasets_that_disagree_give_no_key_and_the_disagreement_is_recorded():
    [m] = crosswalk.combine([gadm_unit("KEN.1_1")], connections.build([kenya(ovt_code="KE-02")]))
    assert m.join_key is None and m.key_verdict == crosswalk.DISAGREED
    assert {n: c["code"] for n, c in m.candidates.items()} == {"gb": "KE-01", "ovt": "KE-02"}


def test_one_dataset_alone_is_a_key_and_says_so():
    [m] = crosswalk.combine([gadm_unit("KEN.1_1")], connections.build([kenya(ovt_verdict="split")]))
    assert (m.join_key, m.key_verdict, m.key_from) == ("KE-01", crosswalk.ONE_SOURCE, ["gb"])


def test_a_code_the_register_lacks_does_not_vote():
    [m] = crosswalk.combine([gadm_unit("KEN.1_1")], connections.build([kenya(ovt_code="KE-999")]))
    assert (m.join_key, m.key_verdict) == ("KE-01", crosswalk.ONE_SOURCE)
    assert m.candidates["ovt"]["status"] == connections.NOT_IN_REGISTER


def test_natural_earths_point_match_and_area_match_are_one_voter():
    ne = result("IRN", [("gadm", "ne", [["IRN.13_1", "IR-15", 0.99, 0.99, "same"]])],
                {"gadm": {"IRN.13_1": "Kerman"}, "ne": {"IR-15": "Kerman"}})
    point = gadm_unit("IRN.13_1", "IRN", "Kerman", iso_3166_2="IR-08", ne_code="IR-15",
                      ne_name="Kerman", verdict=crosswalk.MATCHED, forward=1, reverse=1)
    [m] = crosswalk.combine([point], connections.build([ne], {"IR-15": "Kerman"}))
    # The correction of a valid code on the wrong polygon reaches the area match too, so both halves say IR-08.
    assert (m.join_key, m.key_verdict, m.key_from) == ("IR-08", crosswalk.ONE_SOURCE, ["ne"])
    assert set(m.candidates) == {"ne-point", "ne"}


def test_the_world_bank_is_a_counterpart_and_never_a_key():
    # The Bank's ADM1CD_c is a SALB-style code, not ISO 3166-2. A unit it draws the same is a
    # counterpart like any other, but it carries no `iso`, and the key is what the ISO datasets give.
    record = kenya(ovt_verdict="split")
    record["pairs"].append({"a": "gadm", "b": "wb", "units": [["KEN.1_1", "KEN001", 0.99, 0.99, "same"]]})
    record["names"]["wb"] = {"KEN001": "Baringo"}
    table = connections.build([record])
    assert "wb" in connections.DATASETS and "wb" not in connections.ISO_DATASETS
    assert "iso" not in table["countries"]["KEN"]["units"]["wb"]["KEN001"]
    assert connections.counterpart(table, "KEN", "gadm", "KEN.1_1", "wb")["unit"] == "KEN001"
    [m] = crosswalk.combine([gadm_unit("KEN.1_1")], table)
    assert (m.join_key, m.key_verdict, m.key_from) == ("KE-01", crosswalk.ONE_SOURCE, ["gb"])
    assert "wb" not in m.candidates
    # Even an ISO-shaped World Bank unit is no key: the dataset is not asked.
    assert connections.iso_code("wb", "KE-01", "KEN") == (None, connections.UNCODED)


def test_a_ruling_decides_a_disagreement_and_says_why(monkeypatch):
    monkeypatch.setitem(crosswalk.SOURCE_REFUSALS, ("ovt", "KEN"), (frozenset({"KE-02"}), "swapped"))
    [m] = crosswalk.combine([gadm_unit("KEN.1_1")], connections.build([kenya(ovt_code="KE-02")]))
    assert (m.join_key, m.key_from) == ("KE-01", ["gb"])
    assert m.candidates["ovt"]["status"] == crosswalk.REFUSED and m.candidates["ovt"]["refused"] == "swapped"


def test_a_ruling_on_natural_earth_covers_its_point_match_too(monkeypatch):
    monkeypatch.setitem(crosswalk.SOURCE_REFUSALS, ("ne", "GIN"), (None, "prefectures"))
    gin = result("GIN", [("gadm", "gb", [["GIN.2_1", "GN-C", 0.99, 0.99, "same"]])],
                 {"gadm": {"GIN.2_1": "Conakry"}, "gb": {"GN-C": "Conakry"}})
    point = gadm_unit("GIN.2_1", "GIN", "Conakry", iso_3166_2="GN-DU", ne_code="GN-DU",
                      ne_name="Dubréka", verdict=crosswalk.MATCHED, forward=1, reverse=1)
    [m] = crosswalk.combine([point], connections.build([gin]))
    assert (m.join_key, m.key_from) == ("GN-C", ["gb"])
    assert m.candidates["ne-point"]["status"] == crosswalk.REFUSED


def test_one_code_keying_two_of_our_units_keys_neither():
    two = result("KEN", [("gadm", "gb", [["KEN.1_1", "KE-01", 0.95, 0.95, "same"]]),
                         ("gadm", "ovt", [["KEN.2_1", "KE-01", 0.8, 0.8, "redrawn"]])],
                 {"gadm": {"KEN.1_1": "A", "KEN.2_1": "B"}, "gb": {"KE-01": "A"}, "ovt": {"KE-01": "A"}})
    got = crosswalk.combine([gadm_unit("KEN.1_1"), gadm_unit("KEN.2_1")], connections.build([two]))
    assert [(m.join_key, m.key_verdict) for m in got] == [(None, crosswalk.COLLIDED)] * 2


def test_a_report_written_before_keys_were_combined_reads_as_it_always_did():
    legacy = gadm_unit("FIN.1_1", "FIN", "Lapland", iso_3166_2="FI-10", verdict=crosswalk.MATCHED,
                       forward=1, reverse=1)
    assert legacy.key_verdict is None and crosswalk.join_keys([legacy]) == {"FIN.1_1": "FI-10"}


def test_a_combined_report_round_trips_and_carries_the_keys(tmp_path: Path):
    got = crosswalk.combine([gadm_unit("KEN.1_1")], connections.build([kenya()]))
    crosswalk.write_report(got, tmp_path)
    assert crosswalk.load_report(tmp_path) == got
    assert crosswalk.summary(got)["keys"]["by_country"] == {"KEN": [0, 1]}


def test_no_correction_is_cited_for_a_natural_earth_key_that_was_refused(monkeypatch):
    monkeypatch.setitem(crosswalk.SOURCE_REFUSALS, ("ne", "IRN"), (None, "test"))
    point = gadm_unit("IRN.13_1", "IRN", "Kerman", iso_3166_2="IR-08", ne_code="IR-15",
                      verdict=crosswalk.MATCHED, forward=1, reverse=1)
    [m] = crosswalk.combine([point], connections.build([]))
    assert m.join_key is None and evidence.corrections([m]) == {}
    assert evidence.corrections([point]) == {"IRN.13_1": "IR-15"}


# --- the committed rulings ------------------------------------------------------------------------


@pytest.mark.parametrize("entry", sorted(crosswalk.SOURCE_REFUSALS.items()))
def test_every_ruling_names_a_dataset_a_country_and_its_evidence(entry):
    (dataset, iso3), (codes, reason) = entry
    assert dataset in connections.ISO_DATASETS
    assert pycountry.countries.get(alpha_3=iso3) is not None
    assert len(reason) > 40
    for code in codes or ():
        # A refused code must be one the register holds: a code it lacks never votes anyway,
        # so a ruling on one would be dead weight that reads like evidence.
        assert pycountry.subdivisions.get(code=code) is not None, code
        assert code.startswith(pycountry.countries.get(alpha_3=iso3).alpha_2 + "-")


def test_rulings_only_touch_countries_keyed_on_gadm():
    # Keys are only derived for GADM units; a ruling anywhere else would silently do nothing.
    default, sources = load_subdivision_sources(Path("subdivision_sources.toml"))
    for _, iso3 in crosswalk.SOURCE_REFUSALS:
        assert sources.get(iso3, default) == "gadm", iso3


def test_singapores_planning_regions_take_no_community_development_council_code():
    # Ruled 2026-09-18. Natural Earth holds the five Community Development Councils and GADM the five
    # planning regions, so the register's SG-03 `North West` is not our North Region however
    # neatly the two polygons match. The ruling has to reach the *point* match, which is where
    # this key came from - geoBoundaries and Overture draw the regions but code neither.
    sgp = result("SGP", [("gadm", "gb", [["SGP.3_1", "49756563B73572011151336", 0.99, 0.99, "same"]])],
                 {"gadm": {"SGP.3_1": "North"}, "gb": {"49756563B73572011151336": "NORTH REGION"}})
    point = gadm_unit("SGP.3_1", "SGP", "North", iso_3166_2="SG-03", ne_code="SG-03",
                      ne_name="North West", verdict=crosswalk.MATCHED, forward=1, reverse=1)
    [m] = crosswalk.combine([point], connections.build([sgp]))
    assert (m.join_key, m.key_verdict) == (None, crosswalk.NO_KEY)
    assert m.candidates["ne-point"]["status"] == crosswalk.REFUSED


def test_overtures_freeport_does_not_key_west_grand_bahama():
    # Ruled 2026-09-18. Overture draws City of Freeport over most of the district, and Freeport is a district
    # of its own (BHS.9_1). Refusing that one code is what lets the two datasets that draw the
    # district agree on it, so the ruling has to be narrow enough to leave the rest of Overture's
    # Bahamas voting.
    bhs = result("BHS", [
        ("gadm", "gb", [["BHS.32_1", "BS-WG", 0.999, 1.0, "same"], ["BHS.11_1", "BS-EG", 1.0, 1.0, "same"]]),
        ("gadm", "ne", [["BHS.32_1", "BS-WG", 0.982, 0.98, "same"]]),
        ("gadm", "ovt", [["BHS.32_1", "BS-FP", 0.8, 0.807, "redrawn"],
                         ["BHS.11_1", "BS-EG", 0.862, 0.982, "redrawn"]]),
    ], {"gadm": {"BHS.32_1": "West Grand Bahama", "BHS.11_1": "East Grand Bahama"},
        "gb": {"BS-WG": "West Grand Bahama", "BS-EG": "East Grand Bahama"},
        "ne": {"BS-WG": "West Grand Bahama"},
        "ovt": {"BS-FP": "City of Freeport", "BS-EG": "East Grand Bahama"}})
    table = connections.build([bhs])
    west, east = crosswalk.combine([gadm_unit("BHS.32_1", "BHS", "West Grand Bahama"),
                                    gadm_unit("BHS.11_1", "BHS", "East Grand Bahama")], table)
    assert (west.join_key, west.key_verdict, west.key_from) == ("BS-WG", crosswalk.AGREED, ["gb", "ne"])
    assert west.candidates["ovt"]["status"] == crosswalk.REFUSED
    assert (east.join_key, east.key_from) == ("BS-EG", ["gb", "ovt"])


# --- the keys a person read and confirmed ---------------------------------------------------------


@pytest.mark.parametrize("entry", sorted(crosswalk.CONFIRMED_KEYS.items()))
def test_every_confirmed_key_is_the_register_s_code_for_that_unit_s_country(entry):
    code, (key, reason) = entry
    iso3 = code.split(".")[0]
    assert pycountry.countries.get(alpha_3=iso3) is not None, code
    assert key.startswith(pycountry.countries.get(alpha_3=iso3).alpha_2 + "-"), key
    assert pycountry.subdivisions.get(code=key) is not None, key
    # A confirmation is worth nothing without the reading behind it.
    assert len(reason) > 200


def test_a_confirmed_key_that_no_longer_comes_out_is_reported():
    moved = gadm_unit("KEN.1_1", key="KE-02", key_verdict=crosswalk.AGREED)
    held = gadm_unit("KEN.1_1", key="KE-01", key_verdict=crosswalk.AGREED)
    table = {"KEN.1_1": ("KE-01", "read by hand")}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(crosswalk, "CONFIRMED_KEYS", table)
        assert crosswalk.confirmations_broken([moved]) == [("KEN.1_1", "KE-01", "KE-02")]
        assert crosswalk.confirmations_broken([held]) == []
        # A report written before keys were combined says nothing either way, and must not
        # read as a broken confirmation.
        assert crosswalk.confirmations_broken([gadm_unit("KEN.1_1")]) == []


# --- Wikidata items through the Overture counterpart ----------------------------------------------


def two_counties(first_verdict="redrawn", second_verdict="same", second_unit="KE-02"):
    return connections.build([result("KEN", [
        ("gadm", "ovt", [["KEN.1_1", "KE-01", 0.8, 0.8, first_verdict],
                         ["KEN.2_1", second_unit, 0.95, 0.95, second_verdict]]),
    ], {"gadm": {"KEN.1_1": "Baringo", "KEN.2_1": "Bomet"},
        "ovt": {"KE-01": "Baringo County", "KE-02": "Bomet County"}})])


def test_a_region_takes_the_item_of_the_overture_region_drawn_the_same():
    joined, refused = connections.overture_items(
        two_counties(), [("KEN.1_1", "KEN", "gadm"), ("KEN.2_1", "KEN", "gadm")],
        {("KE", "KE-01"): ("Q1",), ("KE", "KE-02"): ("Q2",)})
    assert joined == {"KEN.1_1": "Q1", "KEN.2_1": "Q2"} and refused == {}


def test_no_counterpart_no_item_or_several_items_is_no_join():
    joined, refused = connections.overture_items(
        two_counties(first_verdict="split"), [("KEN.1_1", "KEN", "gadm"), ("KEN.2_1", "KEN", "gadm")],
        {("KE", "KE-01"): ("Q1",), ("KE", "KE-02"): ("Q2", "Q3")})
    assert joined == {}
    assert "counterpart" in refused["KEN.1_1"] and "several" in refused["KEN.2_1"]
    joined, refused = connections.overture_items(two_counties(), [("KEN.2_1", "KEN", "gadm")], {})
    assert joined == {} and "no item" in refused["KEN.2_1"]


def test_an_item_two_regions_would_share_joins_neither():
    # Overture's Cayman districts all carry the territory's government: a tier trap by another name.
    joined, refused = connections.overture_items(
        two_counties(), [("KEN.1_1", "KEN", "gadm"), ("KEN.2_1", "KEN", "gadm")],
        {("KE", "KE-01"): ("Q5589389",), ("KE", "KE-02"): ("Q5589389",)})
    assert joined == {} and set(refused) == {"KEN.1_1", "KEN.2_1"}


def test_an_iso_keyed_region_finds_its_unit_by_the_code_the_unit_carries():
    table = connections.build([result("KEN", [("gb", "ovt", [["KE-01", "KE-01", 0.99, 0.99, "same"]])],
                                      {"gb": {"KE-01": "Baringo"}, "ovt": {"KE-01": "Baringo County"}})])
    assert connections.unit_for(table, "KEN", "gb", "KE-01") == "KE-01"
    joined, _ = connections.overture_items(table, [("KE-01", "KEN", "gb")], {("KE", "KE-01"): ("Q7",)})
    assert joined == {"KE-01": "Q7"}


# --- our code reaching an Overture unit the comparison keys on a division id ----------------------


def madagascar():
    # The comparison keys Analamanga on its division UUID, because Overture codes none of the 24
    # regions; the build calls it MG-11 (boundaries.OVERTURE_ASSIGNED_CODES, via its Wikidata item).
    return connections.build([result("MDG", [
        ("ovt", "cod", [["97ab711b", "MG11", 0.99, 0.99, "same"]]),
    ], {"ovt": {"97ab711b": "Analamanga"}, "cod": {"MG11": "Analamanga"}})])


def test_an_assigned_code_reaches_the_overture_unit_through_its_item():
    table, units_of = madagascar(), {"MG-11": ("97ab711b",)}
    assert connections.unit_status(table, "MDG", "ovt", "MG-11") == (None, connections.NO_UNIT)
    assert connections.unit_status(table, "MDG", "ovt", "MG-11", units_of) == ("97ab711b", connections.OK)
    assert connections.unit_for(table, "MDG", "ovt", "MG-11", units_of) == "97ab711b"
    # And the correspondence it exists for is then reachable from the card's own code.
    unit = connections.unit_for(table, "MDG", "ovt", "MG-11", units_of)
    assert connections.counterpart(table, "MDG", "ovt", unit, "cod")["unit"] == "MG11"
    # The map only answers for Overture, and only where it has an entry.
    assert connections.unit_for(table, "MDG", "cod", "MG-11", units_of) is None
    assert connections.unit_for(table, "MDG", "ovt", "MG-12", units_of) is None


def test_baku_is_refused_because_the_card_draws_more_than_the_compared_unit():
    # Overture draws a 165 km2 Baku core plus Karadag at the first level; the build gathers
    # AZ-BA to 2,144 km2 from the city's lower-level areas, so neither compared unit is the card's.
    # The refusal must hold even when a unit is there to return, and whether or not the caller
    # passed a map - otherwise the wrong answer arrives silently.
    from src.boundaries import OVERTURE_GATHERED

    assert "AZ-BA" in OVERTURE_GATHERED
    table = connections.build([result("AZE", [("ovt", "gadm", [["AZ-BA", "AZE.1_1", 0.2, 1.0, "unmatched"]])],
                                      {"ovt": {"AZ-BA": "Baku"}, "gadm": {"AZE.1_1": "Baki"}})])
    assert connections.unit_status(table, "AZE", "ovt", "AZ-BA") == (None, connections.GATHERED)
    assert connections.unit_status(table, "AZE", "ovt", "AZ-BA", {"AZ-BA": ("AZ-GAR",)})[1] == connections.GATHERED
    assert connections.unit_for(table, "AZE", "ovt", "AZ-BA") is None


def test_a_unit_taking_pieces_is_refused_and_the_unit_giving_them_is_not():
    # Overture's Halabja region is about three quarters of the card's Halabja, which takes Bamo and
    # the Sirwan strip from Sulaymaniyah's subdistricts (boundaries.OVERTURE_PIECES_MOVED): its shares
    # against the other datasets are shares of a smaller unit. Sulaymaniyah is still the compared unit.
    from src.boundaries import OVERTURE_PIECES_MOVED

    assert "IQ-HA" in OVERTURE_PIECES_MOVED
    table = connections.build([result("IRQ", [("ovt", "cod", [["IQ-SU", "IQG06", 0.97, 0.9, "same"],
                                                               ["e1e6e049", "IQG06", 0.95, 0.05, "split"]])],
                                      {"ovt": {"IQ-SU": "Sulaymaniyah", "e1e6e049": "Halabja"},
                                       "cod": {"IQG06": "Al-Sulaymaniyah"}})])
    assert connections.unit_status(table, "IRQ", "ovt", "IQ-HA", {"IQ-HA": ("e1e6e049",)}) == \
        (None, connections.PIECES_MOVED)
    assert connections.unit_status(table, "IRQ", "ovt", "IQ-SU") == ("IQ-SU", connections.OK)
    # Only the Overture side is refused: another dataset's unit of the same code is its own question.
    assert connections.unit_status(table, "IRQ", "cod", "IQ-HA")[1] == connections.NO_UNIT


def test_a_code_assigned_to_several_overture_units_reaches_none_of_them():
    table = madagascar()
    # A unit the report does not hold is not a second candidate - the ambiguity has to be one the
    # comparison itself contains, or every code the mirror has moved on would read as ambiguous.
    assert connections.unit_status(table, "MDG", "ovt", "MG-11",
                                   {"MG-11": ("97ab711b", "MG-XX")}) == ("97ab711b", connections.OK)
    table["countries"]["MDG"]["units"]["ovt"]["MG-XX"] = {"name": "Other", "to": {}}
    assert connections.unit_status(table, "MDG", "ovt", "MG-11",
                                  {"MG-11": ("97ab711b", "MG-XX")}) == (None, connections.SEVERAL_UNITS)


def test_the_assigned_units_map_is_region_items_inverted_and_names_nothing():
    # A division id key - Baku's uncoded core - has no item to join on, so it contributes nothing.
    from src import overture

    items_of = {("MG", "97ab711b"): ("Q484625",), ("AZ", "AZ-GAR"): ("Q4818249",),
                ("MG", "other"): ("Q9",)}
    assigned = {"Q484625": "MG-11", "Q4818249": "AZ-BA", "b5a686dc": "AZ-BA"}
    assert overture.assigned_units(assigned, items_of) == {"AZ-BA": ("AZ-GAR",), "MG-11": ("97ab711b",)}


def test_the_hand_tables_of_items_are_items_and_do_not_contradict_each_other():
    from src import wikidata
    from src.boundaries import CODAB_ITEMS, OVERTURE_ITEM_REFUSED, WIKIDATA_ITEMS

    tables = (WIKIDATA_ITEMS, CODAB_ITEMS, wikidata.ITEMS_BY_CODE)
    for table in tables:
        assert all(qid[0] == "Q" and qid[1:].isdigit() for qid in table.values())
    every = [qid for table in tables for qid in table.values()]
    assert len(every) == len(set(every)), "one item keys two regions"
    assert not set(WIKIDATA_ITEMS) & set(CODAB_ITEMS)
    # A refused Overture item either stays refused or is replaced by the unit's own - never by itself.
    for code, why in OVERTURE_ITEM_REFUSED.items():
        if code in WIKIDATA_ITEMS:
            assert WIKIDATA_ITEMS[code] not in why


def test_what_a_dataset_says_a_unit_is_travels_onto_the_unit():
    # The type word sits beside the correspondence it will be weighed against, and a dataset
    # with no type word gets no key - geoBoundaries has none per feature.
    record = kenya()
    record["types"] = {"gadm": {"KEN.1_1": {"type": "County", "type_local": "Kaunti"}},
                       "ovt": {"KE-01": {"type": "county"}}}
    units = connections.build([record])["countries"]["KEN"]["units"]
    assert units["gadm"]["KEN.1_1"]["type"] == "County"
    assert units["gadm"]["KEN.1_1"]["type_local"] == "Kaunti"
    assert units["ovt"]["KE-01"]["type"] == "county"
    assert "type" not in units["gb"]["KE-01"]
    assert set(units["gadm"]["KEN.1_1"]["to"]) == {"gb", "ovt", "ne"}  # the join is untouched


def test_the_editions_a_comparison_was_made_on_travel_with_the_country():
    # connections.json is rebuilt from agreement.json on every --combine, so a stamp that lived
    # only here would be erased by the next run. It is carried, never invented.
    record = kenya()
    record["editions"] = {"gadm": {"file": "123:456"}}
    record["type_editions"] = {"gadm": {"file": "123:456"}}
    country = connections.build([record])["countries"]["KEN"]
    assert country["editions"] == {"gadm": {"file": "123:456"}}
    assert country["type_editions"] == {"gadm": {"file": "123:456"}}
    # A result compared before stamps existed carries none - "not recorded", never "unchanged".
    bare = connections.build([kenya()])["countries"]["KEN"]
    assert "editions" not in bare and "type_editions" not in bare
