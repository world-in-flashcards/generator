"""The seven registry fields, 37-43: four ISO codes generated from the card's code, three values read.

Ruled 2026-09-29 by Jens Nordmark (@nordmarj): the value an international registry assigns to the unit itself,
appended after `otherLanguages` in this order, on no card template; the ISO codes are derived at build
time and refused in the master file; `currency`, `callingCode` and `ccTld` are filled by the reading
and held to their shape here, against the committed file.
"""

from __future__ import annotations

import io
import json
import re
from pathlib import Path

import pytest
from shapely.geometry import Point

from src import notedata, reading, unitcodes
from src.boundaries import NON_ISO_LEVEL0, RegionRecord
from src.codes import parse_one
from src.deck import write_manifest
from wif_deck.package import DEFAULT_DECK_ID
from wif_deck.region import MODEL_ID, build_model
from src.notes import FIELD_NAMES, build_note, guid_for
from src import datasets

NOTES = datasets.resolve("assets/notes/regions.tsv")
SEVEN = ["iso3166_1Alpha2", "iso3166_1Alpha3", "iso3166_1Numeric", "iso3166_2",
         "currency", "callingCode", "ccTld"]

# The 36 fields as they stood before the seven, position for position: appending may not move one.
BEFORE = [
    "placeEng", "placeOri", "capitalEng", "capitalOri", "placeIPA", "capitalIPA",
    "descFlag1", "descFlag2", "descFlag3", "descFlag4", "descFlag5",
    "flag1", "flag2", "flag3", "flag4", "flag5", "descEmblem1", "descEmblem2", "emblem1", "emblem2",
    "map", "note", "language", "category", "admin", "mem", "source", "status",
    "flag1Full", "flag2Full", "flag3Full", "flag4Full", "flag5Full", "emblem1Full", "emblem2Full",
    "otherLanguages",
]


def record(code: str, **kwargs) -> RegionRecord:
    defaults = dict(name_en=code, name_native="", category="country", admin="", continent="Europe",
                    geometry=Point(0, 0), sources=["Natural Earth"])
    defaults.update(kwargs)
    import pycountry

    alpha3 = {c.alpha_2: c.alpha_3 for c in pycountry.countries}
    return RegionRecord(code=parse_one(code, alpha3), **defaults)


# --- the schema ------------------------------------------------------------------------------

def test_the_seven_are_appended_after_other_languages_in_order_and_move_nothing():
    assert FIELD_NAMES[:36] == BEFORE
    assert FIELD_NAMES[36:43] == SEVEN
    # Fields 44 and 45, the capital's coordinate and its dot (2026-10-19), follow them: tests/test_capital_dot.py.
    assert list(unitcodes.FIELDS) == SEVEN
    assert len(set(FIELD_NAMES)) == len(FIELD_NAMES)


def test_the_note_type_and_deck_keep_their_ids_and_the_guid_its_derivation():
    # A field is appended to the same note type, never a new one: the ids and the GUID rule are
    # the re-import-is-an-update contract: changed, a re-import makes a duplicate note type and deck.
    assert MODEL_ID == 1734829105
    assert DEFAULT_DECK_ID == 1734829106
    assert build_model().model_id == MODEL_ID
    assert [f["name"] for f in build_model().fields] == FIELD_NAMES
    assert guid_for("FIN") == 'cJg|2KJC1!'
    note = build_note(record("SWE"))
    assert note.guid == guid_for("SWE")


def test_the_seven_are_shown_only_in_the_backs_fold():
    # Shown since 2026-11-15 in every back's "More" fold, never on a front, so none can generate a card - except
    # `ccTld`, which has its own two cards since 2026-12-05, `currency`, asked since 2026-12-06, and `callingCode`, both ways since
    # 2026-12-06 (data RULES.md).
    for template in build_model().templates:
        fold = template["afmt"].split('<details class="more">', 1)
        assert len(fold) == 2, template["name"]
        for name in SEVEN:
            if (name, template["name"]) in (("ccTld", "domain -> place"), ("ccTld", "place -> domain"),
                                            ("currency", "place -> currency"),
                                            ("callingCode", "calling code -> place"),
                                            ("callingCode", "place -> calling code")):
                assert name in template["qfmt"] and name in fold[1], template["name"]
                continue
            assert name not in template["qfmt"] and name not in fold[0], (template["name"], name)
            assert name in fold[1], (template["name"], name)


def test_the_iso_codes_are_generated_and_the_read_fields_editable():
    for name in unitcodes.GENERATED:
        assert name in notedata.GENERATED_FIELDS and name not in notedata.EDITABLE_FIELDS
    for name in unitcodes.READ:
        assert name in notedata.EDITABLE_FIELDS and name in notedata.ATTRIBUTABLE
    assert notedata.FIELD_GROUPS["facts"] == ("currency", "callingCode", "ccTld")


def test_the_master_file_may_not_set_an_iso_code(tmp_path):
    path = tmp_path / "regions.tsv"
    path.write_text("code\tplaceEng\tiso3166_1Numeric\nSWE\tSweden\t752\n", encoding="utf-8-sig")
    with pytest.raises(notedata.NoteDataError) as caught:
        notedata.load(path)
    assert any("computed by the tool" in p.reason for p in caught.value.problems)


def test_an_entered_iso_code_cannot_reach_the_note():
    note = build_note(record("SWE"), entered={"iso3166_1Alpha2": "XX", "currency": "Swedish krona (SEK)"})
    assert note.fields["iso3166_1Alpha2"] == "SE"
    assert note.fields["currency"] == "Swedish krona (SEK)"


# --- the generated ISO codes ------------------------------------------------------------------

def test_a_country_card_takes_its_three_iso_3166_1_codes():
    assert unitcodes.generated("SWE") == {"iso3166_1Alpha2": "SE", "iso3166_1Alpha3": "SWE",
                                          "iso3166_1Numeric": "752", "iso3166_2": ""}


def test_the_numeric_code_keeps_its_leading_zeros():
    assert unitcodes.country_codes("AFG")["iso3166_1Numeric"] == "004"
    assert unitcodes.country_codes("ALA")["iso3166_1Numeric"] == "248"
    for alpha3, (_, _, numeric) in unitcodes._countries().items():
        assert re.fullmatch(r"[0-9]{3}", numeric), alpha3


def test_a_non_iso_country_card_takes_none():
    for code in ("KOS", "CYN", "XAD", "KAB", "SOL"):
        assert set(unitcodes.generated(code).values()) == {""}


def test_every_committed_country_card_is_the_register_or_a_pinned_non_iso_code():
    header, rows = notedata.read_table(NOTES)
    level0 = {r[0].strip() for r in rows if r and r[0].strip() and unitcodes.is_country(r[0].strip())}
    registered = {c for c in level0 if unitcodes.country_codes(c)["iso3166_1Alpha3"]}
    assert level0 - registered == set(NON_ISO_LEVEL0) & level0
    assert not registered & set(NON_ISO_LEVEL0)


def test_an_iso_keyed_subdivision_takes_its_own_code_where_the_register_holds_it():
    assert unitcodes.generated("SE-AB") == {"iso3166_1Alpha2": "", "iso3166_1Alpha3": "",
                                            "iso3166_1Numeric": "", "iso3166_2": "SE-AB"}


def test_a_provisional_code_is_not_shown():
    # NO-31 is Norway's 2024 Østfold: ours until ISO publishes one, and MG-11 is invented.
    assert unitcodes.generated("NO-31")["iso3166_2"] == ""
    assert unitcodes.generated("MG-11")["iso3166_2"] == ""


def test_the_caribbean_netherlands_show_the_codes_under_bq():
    # Ruled 2026-09-30 by Jens Nordmark (@nordmarj): the register holds each island twice, and
    # the card, under BES, shows the code under BQ - whatever key the crosswalk carries.
    nl = {"BQ-BO": "NL-BQ1", "BQ-SA": "NL-BQ2", "BQ-SE": "NL-BQ3"}
    for keys in ({}, nl):
        assert [unitcodes.generated(c, keys)["iso3166_2"] for c in sorted(nl)] == ["BQ-BO", "BQ-SA", "BQ-SE"]


def test_svalbard_shows_norway_s_no_21():
    # Ruled 2026-09-30 by Jens Nordmark (@nordmarj), the other way from the Caribbean
    # Netherlands: the register's only code for Svalbard is NO-21, under Norway's NO, and it holds
    # none under SJ, the country code the card sits under - so the card shows NO-21 whatever the key.
    assert unitcodes.registered("NO-21")
    assert not [s for s in pycountry_subdivisions() if s.startswith("SJ-")]
    for keys in ({}, {"SJM.2_1": "NO-21"}):
        assert unitcodes.generated("SJM.2_1", keys)["iso3166_2"] == "NO-21"


def pycountry_subdivisions() -> list[str]:
    import pycountry

    return [s.code for s in pycountry.subdivisions]


def test_every_ruled_code_is_the_register_s_under_the_card_s_country():
    import pycountry

    for code, (shown, ruling) in unitcodes.RULED_CODES.items():
        # A ruled card keyed on its ISO code since 2026-10-21 (gadm_iso.tsv) is under its prefix's country.
        alpha2 = pycountry.countries.get(alpha_3=notedata.country_of(code)).alpha_2
        assert unitcodes.registered(shown), code
        if not shown.startswith(alpha2 + "-"):
            # A code under another country's alpha-2 stands only where the ruling says why, and
            # only while the register has no code under the card's own country to show instead.
            other = shown.split("-")[0]
            assert f"under {other}" in ruling and f"no code under {alpha2}" in ruling, code
            assert not [s for s in pycountry_subdivisions() if s.startswith(alpha2 + "-")], code
        assert "ruled" in ruling and "(@" in ruling, code


def test_a_gadm_keyed_subdivision_takes_its_crosswalk_key_or_nothing():
    keys = {"DEU.2_1": "DE-BY"}
    assert unitcodes.generated("DEU.2_1", keys)["iso3166_2"] == "DE-BY"
    assert unitcodes.generated("AIA.1_1", keys)["iso3166_2"] == ""
    assert unitcodes.generated("DEU.2_1")["iso3166_2"] == ""
    assert unitcodes.generated("DEU.2_1", keys)["iso3166_1Alpha2"] == ""


def test_the_note_build_carries_the_codes():
    country = build_note(record("AFG"))
    assert (country.fields["iso3166_1Alpha2"], country.fields["iso3166_1Alpha3"],
            country.fields["iso3166_1Numeric"], country.fields["iso3166_2"]) == ("AF", "AFG", "004", "")
    sub = build_note(record("DE-BY", category="state"))
    assert sub.fields["iso3166_2"] == "DE-BY"
    assert sub.fields["iso3166_1Alpha2"] == ""


def test_the_manifest_writes_the_numeric_code_as_a_string(tmp_path):
    manifest = tmp_path / "manifest.json"
    write_manifest([build_note(record("AFG"))], manifest, "T::Test", "fp")
    fields = json.loads(manifest.read_text(encoding="utf-8"))["notes"][0]["fields"]
    assert fields["iso3166_1Numeric"] == "004"
    assert fields["iso3166_1Alpha2"] == "AF" and "iso3166_2" not in fields


def _report(tmp_path, matches):
    (tmp_path / "crosswalk.json").write_text(json.dumps({"matches": matches}), encoding="utf-8")
    return tmp_path


def test_only_agreed_or_confirmed_register_keys_are_read(tmp_path):
    report = _report(tmp_path, [
        {"code": "DEU.2_1", "key": "DE-BY", "key_verdict": "agreed"},
        {"code": "BES.2_1", "key": "NL-BQ2", "key_verdict": "one-source"},      # nobody confirmed it
        {"code": "LBY.20_1", "key": "LY-TB", "key_verdict": "one-source"},      # CONFIRMED_KEYS
        {"code": "XXX.1_1", "key": "DE-BE", "key_verdict": "disagreed"},
        {"code": "NOR.1_1", "key": "NO-31", "key_verdict": "agreed"},           # provisional
        {"code": "AIA.1_1", "key": None, "key_verdict": "no-key"},
    ])
    assert unitcodes.load_keys(report) == {"DEU.2_1": "DE-BY", "LBY.20_1": "LY-TB"}


def test_a_key_two_units_share_keys_neither(tmp_path):
    report = _report(tmp_path, [{"code": "A.1_1", "key": "DE-BY", "key_verdict": "agreed"},
                                {"code": "A.2_1", "key": "DE-BY", "key_verdict": "agreed"}])
    assert unitcodes.load_keys(report) == {}


def test_no_report_is_said_rather_than_read_as_no_keys(tmp_path):
    assert unitcodes.load_keys(tmp_path) is None


def test_the_crosswalk_keys_on_disk_are_register_codes_one_unit_each():
    keys = unitcodes.load_keys(Path("reports"))
    if keys is None:
        pytest.skip("no reports/crosswalk.json")
    assert all(unitcodes.registered(k) for k in keys.values())
    assert len(set(keys.values())) == len(keys)
    assert not any(unitcodes.iso_shaped(code) for code in keys)


# --- the read fields: their shape --------------------------------------------------------------

@pytest.mark.parametrize("field,value", [
    ("ccTld", ""), ("ccTld", "-"), ("ccTld", ".se"), ("ccTld", ".ac"), ("ccTld", ".uk / .gb"),
    ("callingCode", "+46"), ("callingCode", "+599 7"), ("callingCode", "+1 684"),
    ("callingCode", "+7 / +997"), ("callingCode", "-"),
    # A North American Numbering Plan member: `+1` and the area code that identifies the unit, several
    # where it has several (ruled 2026-09-30 by Jens Nordmark (@nordmarj)).
    ("callingCode", "+1 264"), ("callingCode", "+1 809 / +1 829 / +1 849"),
    ("currency", "Swedish krona (SEK)"), ("currency", "euro (EUR)"),
    ("currency", "CFA franc BEAC (XAF)"), ("currency", "Pound sterling (GBP) / Saint Helena pound (SHP)"),
    # Several currencies List One lists for the entity, in its order (ruled 2026-09-30 by Jens
    # Nordmark (@nordmarj)): Haiti's gourde and the US dollar.
    ("currency", "Haitian gourde (HTG) / US dollar (USD)"),
    # The English Wikipedia title, its ʻokina a modifier letter, not a letter of another script (RULES.md
    # #currency-name, ruled 2026-11-29 by Jens Nordmark (@nordmarj)).
    ("currency", "Tongan paʻanga (TOP)"),
    ("currency", "-"),
])
def test_a_value_of_the_right_shape_passes(field, value):
    assert unitcodes.value_problems(field, value) == []


@pytest.mark.parametrize("field,value", [
    ("ccTld", "se"), ("ccTld", ".SE"), ("ccTld", ".cat"), ("ccTld", ".рф"), ("ccTld", ".ru / .рф"),
    ("ccTld", ".se/.nu"), ("ccTld", ".se / .se"), ("ccTld", " .se"), ("ccTld", ".se / -"),
    ("callingCode", "46"), ("callingCode", "+046"), ("callingCode", "+46-8"), ("callingCode", "00 46"),
    ("callingCode", "+4 6 12345"), ("callingCode", "+1234"),
    ("currency", "SEK"), ("currency", "Swedish krona"), ("currency", "Swedish krona (sek)"),
    ("currency", "Swedish krona (SEKR)"), ("currency", "Swedish krona(SEK)"), ("currency", "(SEK)"),
    ("currency", "Шведская крона (SEK)"), ("currency", "Swedish krona (SEK), Euro (EUR)"),
])
def test_a_value_of_the_wrong_shape_fails(field, value):
    assert unitcodes.value_problems(field, value) != []


def _committed() -> tuple[list[str], list[dict[str, str]]]:
    header, rows = notedata.read_table(NOTES)
    return header, [dict(zip(header, r + [""] * (len(header) - len(r)))) for r in rows if r and r[0].strip()]


def test_a_currency_without_a_code_passes_only_on_the_card_it_was_ruled_for():
    # Ruled 2026-12-17 by Jens Nordmark (@nordmarj): ISO 4217 assigns the Transnistrian ruble no code.
    assert ("XTR", "Transnistrian ruble") in unitcodes.CODELESS_CURRENCIES
    assert unitcodes.value_problems("currency", "Transnistrian ruble", "XTR") == []
    assert unitcodes.value_problems("currency", "Transnistrian ruble", "MDA") != []
    assert unitcodes.value_problems("currency", "Transnistrian ruble") != []
    assert unitcodes.value_problems("currency", "Swedish krona", "SWE") != []
    assert unitcodes.value_problems("currency", "Transnistrian ruble / Russian ruble (RUB)", "XTR") == []


def test_the_master_files_read_cells_have_the_right_shape():
    # Empty in every row on 2026-09-29, when the columns arrived; a reading of the registries' pages fills
    # them, and this is what holds each value it writes to the ruling.
    _, rows = _committed()
    bad = [(row["code"], name, row.get(name, ""), p) for row in rows for name in unitcodes.READ
           for p in unitcodes.value_problems(name, row.get(name, ""), row["code"])]
    assert bad == [], f"cells of the wrong shape: {bad}"


def test_the_master_file_has_the_read_columns_and_none_of_the_generated():
    header = io.open(NOTES, encoding="utf-8-sig").readline().rstrip("\r\n").split("\t")
    # The three read columns, then `capitalCoord` (field 44, 2026-10-19), appended by its fill, then the seven picture
    # meanings (ruled 2026-12-01).
    assert header[-11:-7] == ["currency", "callingCode", "ccTld", "capitalCoord"]
    assert header[-7:] == ["flagMeaning1", "flagMeaning2", "flagMeaning3", "flagMeaning4", "flagMeaning5",
                           "emblemMeaning1", "emblemMeaning2"]
    assert not set(unitcodes.GENERATED) & set(header)


def test_a_reading_value_of_the_wrong_shape_is_refused():
    def ruling(value):
        return reading.Ruling(code="SWE", field="ccTld", ruling="value", value=value,
                              cites=("web:0123456789abcdef",), quote="se", note="IANA root zone")
    assert any("ccTld" in p for p in reading._shape_problems(ruling(".cat")))
    assert not any("ccTld" in p for p in reading._shape_problems(ruling(".se")))


def test_a_packet_offers_the_read_fields_and_never_the_generated():
    from src import readingbatch

    for name in unitcodes.READ:
        assert name in readingbatch.DEFAULT_FIELDS
    assert not set(unitcodes.GENERATED) & set(readingbatch.DEFAULT_FIELDS)
    assert "facts" in readingbatch.TASKS


def test_coverage_counts_the_facts_group(tmp_path):
    path = tmp_path / "regions.tsv"
    path.write_text("code\tcurrency\tcallingCode\tccTld\nSWE\tSwedish krona (SEK)\t+46\t-\n",
                    encoding="utf-8-sig")
    rows = {(r.country, r.group): r for r in notedata.coverage(path)}
    facts = rows[("SWE", "facts")]
    assert (facts.cells, facts.decided, facts.filled, facts.declared) == (3, 3, 2, "todo")


# --- a shared calling code (ruled 2026-12-06) -----------------------------------------------------------------------


def test_a_shared_calling_code_names_the_other_places_and_a_lone_one_none():
    rows = {"RUS": {"placeEng": "Russia", "callingCode": "+7"}, "KAZ": {"placeEng": "Kazakhstan", "callingCode": "+7"},
            "SWE": {"placeEng": "Sweden", "callingCode": "+46"}, "AUS": {"placeEng": "Australia", "callingCode": "+61"},
            "CXR": {"placeEng": "Christmas Island", "callingCode": "+61"},
            "CCK": {"placeEng": "Cocos (Keeling) Islands", "callingCode": "+61"},
            "SHN": {"placeEng": "Saint Helena", "callingCode": "+247 / +290"},
            "SH-AC": {"placeEng": "Ascension Island", "callingCode": "+247"},
            "CAN": {"placeEng": "Canada", "callingCode": "+1"}, "AIA": {"placeEng": "Anguilla", "callingCode": "+1 264"},
            "ATA": {"placeEng": "Antarctica", "callingCode": "-"}, "OLD": {"placeEng": "Gone", "callingCode": "+46"}}
    got = unitcodes.calling_code_sharers(rows, leave_out={"OLD"})
    assert got["RUS"] == "Kazakhstan" and got["KAZ"] == "Russia"
    assert got["AUS"] == "Christmas Island, Cocos (Keeling) Islands"           # by English name
    assert got["SHN"] == "Ascension Island (+247)"                              # several values: the shared one named
    assert got["SH-AC"] == "Saint Helena"
    # A lone code, a NANP area code beside a bare +1, the sentinel and a defunct unit share nothing.
    assert not {"SWE", "CAN", "AIA", "ATA", "OLD"} & set(got)


def test_the_shared_calling_code_field_is_generated():
    assert unitcodes.CALLING_SHARED in notedata.GENERATED_FIELDS
    assert unitcodes.CALLING_SHARED not in notedata.EDITABLE_FIELDS
