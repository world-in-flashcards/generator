"""The crosswalk's judgement, tested without 17 GB of boundary data.

`build` needs the real datasets, so what is tested here is everything that *decides*:
which codes count, when a match is trusted, and what counts as a name disagreement. Those
are the parts that can be wrong in a way nobody notices, because a wrong answer here looks
exactly like a right one.
"""

from __future__ import annotations

import json
from pathlib import Path

from src import crosswalk
from src.crosswalk import (
    GADM_COARSER,
    MATCHED,
    NE_COARSER,
    NO_OVERLAP,
    UNCODED,
    Match,
)


def match(code="FIN.1_1", country="FIN", name="Lapland", iso="FI-10",
          ne_name="Lapland", ne_local="Lappi", verdict=MATCHED, forward=1, reverse=1):
    return Match(code=code, country=country, name=name, category="region",
                 iso_3166_2=iso, ne_name=ne_name, ne_local=ne_local,
                 verdict=verdict, forward=forward, reverse=reverse)


# --- which codes are real ----------------------------------------------------


def test_a_missing_code_is_never_mistaken_for_a_real_one():
    # NaN is the trap: a left join writes it for a unit that matched nothing, and str(nan) is
    # "nan" - an ordinary-looking string. Every unmatched unit would then share one invented
    # code, which makes them all look like a tier mismatch and reports zero uncoded units -
    # a zero only suspicion would catch.
    assert crosswalk.usable_code(float("nan")) is None
    assert crosswalk.usable_code(None) is None
    assert crosswalk.usable_code("") is None
    assert crosswalk.usable_code("  ") is None
    assert crosswalk.usable_code("-99") is None
    assert crosswalk.usable_code("NA") is None


def test_an_invented_code_is_refused():
    # Natural Earth marks a code it made up with a trailing "~". An invented code is not
    # identity - note GUIDs come from codes - so it must not become a join key either.
    assert crosswalk.usable_code("AX-X09~") is None
    assert crosswalk.usable_code("FI-10") == "FI-10"


# --- when a match is trusted -------------------------------------------------


def test_alone_in_both_directions_is_the_only_trusted_verdict():
    assert crosswalk._verdict("FI-10", forward=1, reverse=1) == MATCHED
    # Several of ours in one of theirs: their tier is coarser, or stale.
    assert crosswalk._verdict("CD-BN", forward=3, reverse=1) == NE_COARSER
    # One of ours holding several of theirs: ours is coarser. This is the case a one-way
    # match cannot see, and it is why the reverse count exists at all - Italy's Abruzzo
    # lands inside Pescara province and looks like a perfect 1:1.
    assert crosswalk._verdict("IT-65", forward=1, reverse=4) == GADM_COARSER
    assert crosswalk._verdict("XX-01", forward=1, reverse=0) == NO_OVERLAP
    assert crosswalk._verdict(None, forward=0, reverse=0) == UNCODED


def test_a_tier_mismatch_never_becomes_a_join_key():
    # The whole point. Handing an external source the wrong code writes a wrong capital or
    # a wrong status into a card with nothing to flag it.
    matches = [
        match(code="FIN.1_1", iso="FI-10"),
        match(code="COD.12_1", iso="CD-BN", verdict=NE_COARSER, forward=3),
        match(code="ITA.1_1", iso="IT-65", verdict=GADM_COARSER, reverse=4),
        match(code="XXX.1_1", iso=None, verdict=UNCODED),
    ]
    assert crosswalk.join_keys(matches) == {"FIN.1_1": "FI-10"}


# --- what counts as a disagreement -------------------------------------------


def test_a_name_matching_either_of_natural_earths_is_agreement():
    # It carries an English name and a local one, and GADM's NAME_1 is sometimes one and
    # sometimes the other. Comparing against only the English column turned 140 real
    # disagreements into 568, burying them.
    assert match(name="Lapland", ne_name="Lapland", ne_local="Lappi").names_agree
    assert match(name="Lappi", ne_name="Lapland", ne_local="Lappi").names_agree
    assert not match(name="Kainuu", ne_name="Lapland", ne_local="Lappi").names_agree


def test_agreement_ignores_case_diacritics_and_punctuation():
    # Blunt on purpose: this decides what a person is shown, never what a place is called.
    assert match(name="Córdoba", ne_name="Cordoba").names_agree
    assert match(name="Nord-Trøndelag", ne_name="nord trondelag").names_agree
    assert match(name="Saint-Denis", ne_name="Saint Denis").names_agree


def test_a_unit_with_no_natural_earth_name_does_not_silently_agree():
    assert not match(ne_name=None, ne_local=None).names_agree
    assert not match(name="", ne_name=None, ne_local=None).names_agree


def test_only_trusted_matches_are_reported_as_disagreements():
    # A tier mismatch always has different names, and reporting those would drown the
    # bucket that is worth reading.
    matches = [
        match(code="GUY.4_1", name="Cuyuni-Mazaruni", ne_name="Pomeroon-Supenaam",
              ne_local="Pomeroon-Supenaam"),
        match(code="COD.12_1", name="Kwango", ne_name="Bandundu", ne_local="Bandundu",
              verdict=NE_COARSER, forward=3),
        match(code="FIN.1_1"),
    ]
    assert [m.code for m in crosswalk.disagreements(matches)] == ["GUY.4_1"]


# --- the report round trip ---------------------------------------------------


def test_summary_counts_every_verdict_even_the_empty_ones():
    s = crosswalk.summary([match(), match(code="B", verdict=NE_COARSER, forward=2)])
    assert s["units"] == 2 and s["trusted"] == 1
    assert set(s["verdicts"]) == set(crosswalk.VERDICTS)
    assert s["verdicts"][UNCODED] == 0
    assert s["trusted_names_agree"] + s["trusted_names_differ"] == s["trusted"]


def test_the_report_round_trips(tmp_path: Path):
    original = [match(), match(code="COD.12_1", iso="CD-BN", verdict=NE_COARSER, forward=3)]
    crosswalk.write_report(original, tmp_path)
    assert crosswalk.load_report(tmp_path) == original


def test_the_report_carries_the_join_keys_ready_to_use(tmp_path: Path):
    crosswalk.write_report([match(), match(code="B", iso="X-1", verdict=NO_OVERLAP, reverse=0)],
                           tmp_path)
    payload = json.loads((tmp_path / crosswalk.REPORT_FILE).read_text(encoding="utf-8"))
    assert payload["join_keys"] == {"FIN.1_1": "FI-10"}


# --- valid codes on the wrong polygon ---------------------------------------------------

import pycountry

from src.config import load_subdivision_sources

# What the register calls each corrected target, read once by a person and pinned here: a
# table that maps a polygon to a code is only as good as the code's meaning.
REGISTER_NAME = {
    "IR-00": "Markazī", "IR-01": "Gīlān", "IR-02": "Māzandarān", "IR-03": "Āz̄ārbāyjān-e Shārqī",
    "IR-04": "Āz̄ārbāyjān-e Ghārbī", "IR-05": "Kermānshāh", "IR-06": "Khūzestān",
    "IR-07": "Fārs", "IR-08": "Kermān", "IR-09": "Khorāsān-e Raẕavī", "IR-10": "Eşfahān",
    "IR-11": "Sīstān va Balūchestān", "IR-12": "Kordestān", "IR-13": "Hamadān",
    "IR-14": "Chahār Maḩāl va Bakhtīārī", "IR-15": "Lorestān", "IR-16": "Īlām",
    "IR-17": "Kohgīlūyeh va Bowyer Aḩmad", "IR-18": "Būshehr", "IR-19": "Zanjān",
    "IR-20": "Semnān", "IR-21": "Yazd", "IR-22": "Hormozgān", "IR-23": "Tehrān",
    "IR-24": "Ardabīl", "IR-25": "Qom", "IR-26": "Qazvīn", "IR-28": "Khorāsān-e Shomālī",
    "ER-AN": "Ansabā", "ER-DU": "Al Janūbī", "ER-MA": "Al Awsaţ",
    "ER-SK": "Shimālī al Baḩrī al Aḩmar",
    "AF-PIA": "Paktiyā", "AF-PKA": "Paktīkā",
}


def test_every_correction_lands_on_a_code_the_register_holds():
    for (code, ne_name), target in crosswalk.NE_CODE_CORRECTIONS.items():
        assert pycountry.subdivisions.get(code=target) is not None, (code, ne_name, target)


def test_a_valid_code_moved_to_other_ground_lands_where_the_register_names_that_province():
    # This kind: the source is a real code, on the wrong polygon. Nothing about the code
    # itself says it is wrong, so what it is corrected *to* is pinned name by name.
    moved = {(c, n): t for (c, n), t in crosswalk.NE_CODE_CORRECTIONS.items()
             if pycountry.subdivisions.get(code=c) is not None}
    assert len(moved) == 33          # the 34 found, less IR-31, which the register withdrew
    for (code, ne_name), target in moved.items():
        assert pycountry.subdivisions.get(code=target).name == REGISTER_NAME[target], (code, target)


def test_a_withdrawn_code_is_the_only_other_kind_of_correction():
    # The other kind on join keys: the source is a code the register no longer holds. Anything
    # else in the table would be a correct code rewritten, which is the defect it exists to fix.
    withdrawn = [(c, n) for (c, n) in crosswalk.NE_CODE_CORRECTIONS
                 if pycountry.subdivisions.get(code=c) is None]
    assert len(withdrawn) + 33 == len(crosswalk.NE_CODE_CORRECTIONS)
    assert ("PL-DS", "Lower Silesian Voivodeship") in withdrawn
    assert crosswalk.corrected_code("PL-DS", "Lower Silesian Voivodeship") == "PL-02"
    assert crosswalk.corrected_code("MK-85", "Skopje") == "MK-85"   # deliberately left out


def test_no_two_polygons_are_corrected_onto_one_code():
    # Both readers dissolve duplicate codes: a collision would merge two provinces silently.
    targets = list(crosswalk.NE_CODE_CORRECTIONS.values())
    assert len(targets) == len(set(targets))


def test_a_correction_is_never_the_identity():
    assert all(code != target for (code, _), target in crosswalk.NE_CODE_CORRECTIONS.items())


def test_no_correction_touches_a_country_whose_codes_are_note_identities():
    # Where Natural Earth is the subdivision source, its code is the region code and the GUID's
    # only input. Correcting the join key is free; correcting an identity orphans a note.
    _, sources = load_subdivision_sources(Path("subdivision_sources.toml"))
    by_alpha2 = {c.alpha_2: c.alpha_3 for c in pycountry.countries}
    for code, _ in crosswalk.NE_CODE_CORRECTIONS:
        assert sources.get(by_alpha2[code.split("-")[0]], "gadm") != "ne", code


def test_a_correction_needs_the_code_and_the_polygon_name_together():
    assert crosswalk.corrected_code("IR-15", "Kerman") == "IR-08"
    assert crosswalk.corrected_code("IR-15", "Lorestan") == "IR-15"   # a correct IR-15 stays
    assert crosswalk.corrected_code("IR-27", "Golestan") == "IR-27"
    assert crosswalk.corrected_code(float("nan"), "Kerman") is None


def test_name_types_key_natural_earth_rows_on_the_corrected_code(monkeypatch):
    # The crosswalk's join keys are corrected, so a lookup under the raw code would hand a
    # unit another province's row. No corrected polygon is a name-type row today, which is
    # exactly why this is pinned with a made-up entry rather than left to chance.
    import pandas as pd

    from src import nametypes

    monkeypatch.setitem(crosswalk.NE_CODE_CORRECTIONS, ("XX-01", "Alpha Province"), "XX-02")
    rows = pd.DataFrame([{"name": "Alpha", "name_en": "Alpha Province", "type_en": "Province",
                          "iso_3166_2": "XX-01", "adm0_a3": "XXX"}])
    assert set(nametypes.candidates_from(rows)) == {"XX-02"}


def _trusted(code, name, iso, ne_name=None):
    return crosswalk.Match(code, code[:3], name, "province", iso, ne_name or name, ne_name or name,
                           crosswalk.MATCHED, 1, 1)


def test_the_guard_reports_a_code_on_the_wrong_ground_and_passes_a_transliteration():
    names = {"IR-15": "Lorestān", "IR-08": "Kermān", "BY-HO": "Homieĺskaja voblasć",
             "JO-KA": "Al Karak"}
    matches = [_trusted("IRN.13_1", "Kerman", "IR-15"),      # a valid code on the wrong polygon
               _trusted("IRN.4_1", "Kerman", "IR-08"),       # corrected
               _trusted("JOR.7_1", "Karak", "JO-KA"),        # an article, not a difference
               _trusted("POL.1_1", "Dolnośląskie", "PL-DS")]  # a code the register dropped
    got = {m.code: held for m, held in crosswalk.register_suspects(matches, names.get)}
    assert got == {"IRN.13_1": "Lorestān", "POL.1_1": "(not in the register)"}


def test_the_guard_ignores_what_is_not_a_join_key():
    tier = crosswalk.Match("IRN.28_1", "IRN", "Tehran", "province", "IR-07", "Tehran", "Tehran",
                           crosswalk.NE_COARSER, 2, 1)
    assert crosswalk.register_suspects([tier], {"IR-07": "Fārs"}.get) == []
