"""Overture as a third capital source: the fill rule over three sources, and how a region reaches
its Overture division.

The rule is the part that can be wrong silently - a fill looks the same whether two sources agreed
or two sources lagged together - so it is tested on synthetic inputs, not on the datasets.
"""

from __future__ import annotations

from pathlib import Path

from src import capitals
from src.capitals import DISPUTE, FILL, NATURAL_EARTH, NO_AGREEMENT, OVERTURE, WIKIDATA, Row, decide
from src.overture import Capitals


# --- the three-source rule ---------------------------------------------------------------------


def test_two_agree_and_the_third_is_silent_fills():
    d = decide(["Herat"], ["Herat"], [])
    assert (d.outcome, d.value, d.agreeing, d.dissenting) == (FILL, "Herat", (NATURAL_EARTH, WIKIDATA), ())
    assert decide([], ["Kabul"], ["Kabul"]).agreeing == (WIKIDATA, OVERTURE)
    assert decide(["Hamburg"], [], ["Hamburg"]).outcome == FILL


def test_two_agree_and_the_third_names_another_is_a_dispute():
    # Vietnam's An Giang is the reason: two sources can share a stale capital, and a third that
    # names somewhere else is evidence too.
    d = decide(["Long Xuyên"], ["Long Xuyên"], ["Rạch Giá"])
    assert (d.outcome, d.value, d.dissenting) == (DISPUTE, "Long Xuyên", (OVERTURE,))
    assert decide(["Kondoz"], ["Kunduz"], ["Kunduz"]).dissenting == (NATURAL_EARTH,)
    assert decide(["Babol"], ["Sari"], ["Sari"]).outcome == DISPUTE


def test_all_three_agreeing_fills():
    d = decide(["Charikar"], ["Charikar"], ["Charikar"])
    assert (d.outcome, d.agreeing) == (FILL, (NATURAL_EARTH, WIKIDATA, OVERTURE))


def test_one_source_alone_or_three_different_answers_fill_nothing():
    assert decide([], ["Kabul"], []).outcome == NO_AGREEMENT
    assert decide(["A"], ["B"], ["C"]).outcome == NO_AGREEMENT
    assert decide([], [], []).outcome == NO_AGREEMENT


def test_a_source_holding_the_agreed_capital_among_others_does_not_dissent():
    # Natural Earth marks every capital point inside a polygon: Rio de Janeiro state holds
    # Niterói too. Holding the agreed one among several is agreement, not dissent.
    d = decide(["Niterói", "Rio de Janeiro"], ["Rio de Janeiro"], ["Rio de Janeiro"])
    assert (d.outcome, d.dissenting) == (FILL, ())


def test_two_pairs_agreeing_on_different_capitals_is_a_dispute():
    # A merged province holds both old capitals' points; one source names each.
    d = decide(["Long Xuyên", "Rạch Giá"], ["Long Xuyên"], ["Rạch Giá"])
    assert d.outcome == DISPUTE and d.candidates == ("Long Xuyên", "Rạch Giá") and d.value == ""


def test_the_spelling_is_wikidatas_where_it_agrees_else_overtures():
    assert decide(["Miercurea Cuic"], ["Miercurea-Ciuc"], ["Miercurea Ciuc"]).value == "Miercurea-Ciuc"
    # Natural Earth can never spell alone: a fill needs two, so Overture spells when Wikidata is out.
    assert decide(["Tizi-Ouzou"], [], ["Tizi Ouzou"]).value == "Tizi Ouzou"
    assert decide(["Artashat"], ["Artashat (Armenia)"], []).value == "Artashat"


def test_the_slash_convention_holds_across_three_sources():
    assert decide(["Sucre"], ["Sucre / La Paz"], ["La Paz"]).value == "Sucre / La Paz"


def test_a_required_source_must_be_among_the_agreeing_two():
    assert decide([], ["Kabul"], ["Kabul"], required=(NATURAL_EARTH,)).outcome == NO_AGREEMENT
    assert decide(["Kabul"], ["Kabul"], [], required=(NATURAL_EARTH,)).outcome == FILL


def test_the_row_decides_from_its_three_columns_and_round_trips(tmp_path: Path):
    original = [Row(code="VN-44", country="VNM", natural_earth=("Long Xuyen",), wikidata=("Long Xuyên",),
                    overture=("Rạch Giá",), overture_join="overture-source", overture_ids=("r1",),
                    overture_capital_ids=("c1",))]
    assert original[0].decision.outcome == DISPUTE
    capitals.write_report(original, tmp_path)
    assert capitals.load_report(tmp_path) == original


def test_withheld_regions_say_why():
    for code, reason in capitals.WITHHELD.items():
        assert code.startswith("VN-"), code
        assert len(reason) > 40, code
    assert "VN-44" in capitals.WITHHELD          # all three sources name the pre-merger capital
    assert "VN-01" not in capitals.WITHHELD      # Lai Châu did not merge; its sources are current


# --- agreement by position ---------------------------------------------------------------------

# Kunduz, and a point ~1.2 km away; and one ~55 km away (about half a degree of latitude).
KUNDUZ = ("c1", "Kunduz", 68.86, 36.73)
NEAR = ("Kondoz", 68.87, 36.72)
FAR = ("Kondoz", 68.86, 37.23)


def row(ne_points, wikidata, ovt_points, code="AFG.19_1"):
    return Row(code=code, country=code[:3], natural_earth=tuple(p[0] for p in ne_points),
               wikidata=tuple(wikidata), overture=tuple(p[1] for p in ovt_points),
               natural_earth_points=tuple(ne_points), overture_points=tuple(ovt_points))


def test_distances_are_geodesic_metres():
    (d,) = capitals.distances([NEAR], [KUNDUZ])
    assert 1_000 < d.metres < 1_600 and not d.names_agree
    (far,) = capitals.distances([FAR], [KUNDUZ])
    assert 50_000 < far.metres < 60_000


def test_a_near_natural_earth_point_agrees_with_overture_whatever_its_spelling():
    d = row([NEAR], ["Kunduz"], [KUNDUZ]).decision
    assert (d.outcome, d.value, d.dissenting) == (FILL, "Kunduz", ())
    assert d.agreeing == (NATURAL_EARTH, WIKIDATA, OVERTURE) and d.by_position == (("Kondoz", "Kunduz"),)
    # Wikidata silent: Natural Earth by position and Overture are two, spelt Overture's way.
    d = row([NEAR], [], [KUNDUZ]).decision
    assert (d.outcome, d.value, d.agreeing) == (FILL, "Kunduz", (NATURAL_EARTH, OVERTURE))


def test_a_far_natural_earth_point_still_dissents():
    d = row([FAR], ["Kunduz"], [KUNDUZ]).decision
    assert (d.outcome, d.dissenting, d.by_position) == (DISPUTE, (NATURAL_EARTH,), ())
    assert row([FAR], [], [KUNDUZ]).decision.outcome == NO_AGREEMENT


def test_a_third_place_from_wikidata_is_still_a_dispute():
    d = row([NEAR], ["Baghlan"], [KUNDUZ]).decision
    assert (d.outcome, d.value, d.dissenting) == (DISPUTE, "Kunduz", (WIKIDATA,))


def test_the_spelling_is_never_natural_earths():
    # Wikidata agreeing with Overture by name spells it; Natural Earth's form is gone entirely.
    d = row([("Pakxe", 105.82, 15.12)], ["Pāksē"], [("c", "Pakse", 105.83, 15.12)]).decision
    assert d.value == "Pāksē"
    d = row([("Pakxe", 105.82, 15.12)], [], [("c", "Pakse", 105.83, 15.12)]).decision
    assert d.value == "Pakse"


def test_only_the_near_one_of_several_natural_earth_places_counts():
    fushun = ("Fushun", 123.95, 41.88)          # a different city, ~45 km away
    d = row([fushun, ("Shenyeng", 123.44, 41.80)], ["Shenyang"], [("c", "Shenyang", 123.43, 41.81)],
            code="CN-LN").decision
    assert (d.outcome, d.by_position) == (FILL, (("Shenyeng", "Shenyang"),))
    # Fushun alone is too far to back anything.
    assert row([fushun], ["Shenyang"], [("c", "Shenyang", 123.43, 41.81)], code="CN-LN").decision.outcome == DISPUTE


def test_position_never_unmakes_a_name_agreement():
    # Natural Earth and Wikidata both write Qabala; Overture's Gabala stands 400 m away. That stays
    # the Overture-dissent it was by name rather than becoming a Wikidata dissent.
    d = row([("Qabala", 47.85, 40.98)], ["Qabala"], [("c", "Gabala", 47.85, 40.9836)], code="AZ-QAB").decision
    assert (d.outcome, d.value, d.dissenting, d.by_position) == (DISPUTE, "Qabala", (OVERTURE,), ())


def test_a_twin_town_named_by_hand_does_not_count():
    nazareth = ("Nazareth", 35.295509, 32.703984)
    nof = ("c", "Nof HaGalil", 35.318322, 32.702306)
    assert row([nazareth], ["Nof HaGalil"], [nof], code="IL-Z").decision.dissenting == (NATURAL_EARTH,)
    assert row([nazareth], ["Nof HaGalil"], [nof], code="XX-1").decision.outcome == FILL
    for code, refused in capitals.NOT_SAME_PLACE.items():
        assert refused and all(len(why) > 40 for why in refused.values()), code


def test_the_threshold_is_applied_as_given():
    found = capitals.distances([NEAR], [KUNDUZ])
    assert capitals.same_place(found, threshold=500) == ()
    assert len(capitals.same_place(found, threshold=5_000)) == 1


def test_points_round_trip_through_the_report(tmp_path: Path):
    original = [row([NEAR], ["Kunduz"], [KUNDUZ])]
    capitals.write_report(original, tmp_path)
    assert capitals.load_report(tmp_path) == original
    assert capitals.load_report(tmp_path)[0].decision.by_position == (("Kondoz", "Kunduz"),)


def test_position_evidence_cites_both_points_the_id_and_the_distance():
    r = row([NEAR], ["Kunduz"], [KUNDUZ])
    text = capitals.position_evidence(r.decision, r.distances)
    for part in ("`Kondoz`", "`Kunduz`", "c1", "68.870000,36.720000", "68.860000,36.730000", " m from ",
                 f"{capitals.SAME_PLACE_METRES:,} m"):
        assert part in text, part


# --- the join ----------------------------------------------------------------------------------

ENTRY = lambda division, capital, name: (division, ((capital, name),))  # noqa: E731

TABLE = Capitals(
    countries={"FI": (ENTRY("fi", "hel", "Helsinki"),)},
    regions={"FI-10": (ENTRY("r10", "c10", "Vaasa"),), "LV-073": (ENTRY("preili", "cp", "Preiļi"),),
             "LV-077": (ENTRY("rezekne", "cr", "Rēzekne"),)},
    divisions={"uuid-1": (ENTRY("uuid-1", "cu", "Kuopio"),)},
)


def connections(units: dict) -> dict:
    return {"countries": {"FIN": {"units": units}, "LVA": {"units": units}}}


def test_a_country_joins_on_its_alpha2():
    how, entries = capitals.overture_join("FIN", "FIN", 0, "", "FI", TABLE, None)
    assert how == "country" and capitals.overture_columns(entries) == (("Helsinki",), ("fi",), ("hel",))


def test_an_overture_sourced_region_joins_on_its_own_code():
    assert capitals.overture_join("FI-10", "FIN", 1, "ovt", "FI", TABLE, None)[0] == "overture-source"
    assert capitals.overture_join("FI-99", "FIN", 1, "ovt", "FI", TABLE, None) == ("", ())


def test_a_gadm_region_joins_only_through_a_same_or_redrawn_counterpart():
    units = {"gadm": {"FIN.1_1": {"to": {"ovt": ["uuid-1", 0.95, 0.97, "same"]}},
                      "FIN.2_1": {"to": {"ovt": ["FI-10", 0.99, 0.6, "split"]}}},
             "ovt": {"uuid-1": {"name": "x", "to": {}}, "FI-10": {"name": "y", "iso": "FI-10", "to": {}}}}
    how, entries = capitals.overture_join("FIN.1_1", "FIN", 1, "gadm", "FI", TABLE, connections(units))
    assert how == "gadm~ovt same" and capitals.overture_columns(entries)[0] == ("Kuopio",)
    # A best match that is not mutual is not a counterpart, however large its share.
    assert capitals.overture_join("FIN.2_1", "FIN", 1, "gadm", "FI", TABLE, connections(units)) == ("", ())
    # And nothing joins by name: a GADM code no connection names reaches nothing.
    assert capitals.overture_join("FIN.3_1", "FIN", 1, "gadm", "FI", TABLE, connections(units)) == ("", ())


def test_a_shared_iso_code_is_refused_where_the_geometry_draws_another_place():
    # geoBoundaries' LV-073 is Rēzekne and Preiļi drawn as one; Overture's LV-073 is Preiļi.
    units = {"gb": {"LV-073": {"iso": "LV-073", "to": {"ovt": ["LV-077", 0.665, 0.999, "split"]}},
                    "LV-077": {"iso": "LV-077", "to": {"ovt": ["LV-077", 0.99, 0.99, "same"]}}},
             "ovt": {"LV-077": {"name": "Rēzeknes novads", "iso": "LV-077", "to": {}}}}
    how, entries = capitals.overture_join("LV-073", "LVA", 1, "gb", "LV", TABLE, connections(units))
    assert how.startswith("refused") and entries == ()
    how, _ = capitals.overture_join("LV-077", "LVA", 1, "gb", "LV", TABLE, connections(units))
    assert how == "iso-code, gb~ovt same"
    # With no geometry to contradict it, the code alone joins.
    assert capitals.overture_join("FI-10", "FIN", 1, "gb", "FI", TABLE, None)[0] == "iso-code"


# --- a second-level card: Overture's `county` division, on the Wikidata item both sides carry -----

COUNTIES = Capitals(
    countries={}, regions={"BE-VLG": (ENTRY("vlg", "bru", "Brussels"),)}, divisions={},
    items={"Q1116": (ENTRY("antwerp-county", "antwerp", "Antwerp"),)},
)


def test_a_second_level_card_joins_on_its_wikidata_item():
    how, entries = capitals.overture_item_join(("Q1116",), COUNTIES)
    assert how == "wikidata-item"
    assert capitals.overture_columns(entries) == (("Antwerp",), ("antwerp-county",), ("antwerp",))


def test_a_second_level_card_joins_nothing_without_one_item_overture_carries():
    # No item pulled, an item no county carries, or a code that matched several items: no join, never a guess.
    assert capitals.overture_item_join((), COUNTIES) == ("", ())
    assert capitals.overture_item_join(None, COUNTIES) == ("", ())
    assert capitals.overture_item_join(("Q1118",), COUNTIES) == ("", ())
    assert capitals.overture_item_join(("Q1116", "Q1118"), COUNTIES) == ("", ())
    # A table read without items (every earlier caller) holds none.
    assert capitals.overture_item_join(("Q1116",), TABLE) == ("", ())


def test_the_item_index_is_out_of_reach_of_the_first_level_join():
    # The county carries its parent region's code: neither the code nor a division id may reach it.
    assert capitals.overture_join("BE-VAN", "BEL", 1, "ovt", "BE", COUNTIES, None) == ("", ())
    assert capitals.overture_join("BE-VAN", "BEL", 1, "gb", "BE", COUNTIES, None) == ("", ())


# --- a second-level card whose county names no Wikidata item: reached by the division id it is drawn from --------

UNITS = Capitals(
    countries={}, regions={}, divisions={},
    items={"Q1116": (ENTRY("antwerp-county", "antwerp", "Antwerp"),)},
    units={"antwerp-county": (ENTRY("antwerp-county", "antwerp", "Antwerp"),),
           "unnamed-county": (ENTRY("unnamed-county", "seat", "Seat"),)},
)


def test_a_county_naming_no_item_is_reached_by_the_cards_own_division():
    how, entries = capitals.overture_item_join(("Q763069",), UNITS, "unnamed-county")
    assert how == "division-unit"
    assert capitals.overture_columns(entries) == (("Seat",), ("unnamed-county",), ("seat",))
    assert capitals.overture_item_join((), UNITS, "unnamed-county")[0] == "division-unit"


def test_the_item_join_comes_first_and_an_unknown_unit_joins_nothing():
    assert capitals.overture_item_join(("Q1116",), UNITS, "unnamed-county")[0] == "wikidata-item"
    assert capitals.overture_item_join(("Q1118",), UNITS, "no-such-county") == ("", ())
    assert capitals.overture_item_join(("Q1118",), UNITS) == ("", ())
    assert capitals.overture_item_join(("Q1118",), COUNTIES, "unnamed-county") == ("", ())   # a table read without units
