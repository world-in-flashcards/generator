"""The feature tags (ruled 2026-11-09 by Jens Nordmark (@nordmarj)): which cards carry each."""

import json
from pathlib import Path

import pytest

from src import features
from src.notes import feature_tags
from src import datasets

ROOT = Path(__file__).resolve().parent.parent


def test_the_tables_give_each_feature_its_cards():
    found = features.by_code(datasets.tables("disputed_areas.tsv"))
    assert found["XAD"] == ["sovereign-base-area"]
    assert "unrecognised-claim" in found["RU-KRY"] and "unrecognised-claim" in found["CN-TW"]
    assert "limited-recognition" in found["TWN"] and "limited-recognition" in found["XTR"]
    # A whole card another state claims, from `disputed_areas.tsv`'s `whole-card` rows.
    for code in ("FLK", "GIB", "ES-CE", "KOS", "UA-14", "USG"):
        assert "claimed-by-another-state" in found[code], code
    # Ground another state claims only in part is not the whole card.
    assert "claimed-by-another-state" not in found.get("BLZ", [])
    assert "enclave" in found["VAT"] and "enclave" not in found.get("ITA", [])


def test_the_enclaves_are_wikidatas_enclaved_countries():
    report = ROOT / "reports/wikidata.json"
    if not report.exists():
        pytest.skip("no reports/wikidata.json")
    records = json.loads(report.read_text(encoding="utf-8"))["records"]
    said = {r["code"] for r in records if len(r["code"]) == 3 and "enclave" in r.get("status", [])}
    assert said == features.ENCLAVES


def test_a_capital_of_several_cities_is_split():
    fields = {"placeEng": "Bolivia", "capitalEng": "Sucre / La Paz", "category": "sovereign state"}
    assert feature_tags(fields) == ["WiF::feature::split-capital"]
    fields = {"placeEng": "Kabul Province", "capitalEng": "Kabul", "category": "province"}
    assert feature_tags(fields, ["enclave"]) == ["WiF::feature::enclave", "WiF::feature::eponymous"]


def test_the_landlocked_countries_are_wikipedias_list():
    found = features.by_code(datasets.tables("disputed_areas.tsv"))
    table = features.load_landlocked(datasets.tables("landlocked.tsv"))
    assert len(table) == 47
    for code in ("AND", "PRY", "KOS", "XTR", "BOL"):
        assert "landlocked" in found[code], code
    # A doubly landlocked country carries both tags; a coastal one neither.
    assert found["LIE"] == ["doubly-landlocked", "landlocked"]
    assert "landlocked" not in found.get("FRA", [])
    assert "landlocked" in found["VAT"] and "enclave" in found["VAT"]


def test_the_list_table_and_its_doubly_landlocked_section_are_read():
    text = ("== List of landlocked countries ==\n{| class=\"wikitable\"\n|-\n| {{flag|Andorra}}\n| 468\n"
            "|-\n| {{flag|Uzbekistan}}{{ref label|Double landlocked|d|d}}\n|}\n\n"
            "=== Doubly landlocked ===\nThere are two:\n* [[Liechtenstein]] in [[Western Europe]]\n"
            "* [[Uzbekistan]] in [[Central Asia]]\n== See also ==\n* [[Enclave]]\n")
    assert features.landlocked_titles(text) == (["Andorra", "Uzbekistan"], ["Liechtenstein", "Uzbekistan"])


def test_the_un_non_self_governing_territories_are_its_seventeen():
    found = features.by_code(datasets.tables("disputed_areas.tsv"))
    listed = {code for code, names in found.items() if "un-non-self-governing" in names}
    assert len(listed) == 17
    assert {"ESH", "MSR", "GIB", "NCL", "TKL", "PCN"} <= listed
    # A territory the UN removed from the list is not on it: Puerto Rico (1953), Greenland (1954).
    assert not {"PRI", "GRL"} & listed


def test_the_row_headers_name_their_territory_by_flag_or_link():
    text = ("== Current entries ==\n{| class=\"wikitable\"\n!scope=\"col\" | Territory\n|-\n"
            "!scope=\"row\"| {{Flag|Guam}}\n| x\n|-\n!scope=\"row\"| {{nowrap|{{Flag|Montserrat}}}}\n|-\n"
            "![[Western Sahara]]\n|}\n")
    assert features.nsgt_titles(text) == ["Guam", "Montserrat", "Western Sahara"]
