"""GeoNames joined on its own wkdt rows: the join never reads a name, every flag survives, the big files are
streamed, and every value a reader returns is cited with the dump's date and the downloaded file's hash."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src import geonames as gn
from src.wikidata import ReportMissing

NAMES_SHA = "355e714ec01f472dc968d528ab079994640a5d61e9d7ffd87b4524ce0f69729f"
FEATURES_SHA = "1ac89fd7434fabd843412c24913ab44bffb7c3216e4e0ab1a7d7acb69166e1b9"


def _tsv(path: Path, rows) -> None:
    path.write_text("".join("\t".join(map(str, r)) + "\n" for r in rows), encoding="utf-8", newline="")


def _feature(gid, name, lat, lon, fclass="P", fcode="PPLC", cc="AW", admin1="00", pop=29998):
    return (gid, name, name, f"{name},Other", lat, lon, fclass, fcode, cc, "", admin1, "", "", "", pop, "", 5,
            "America/Aruba", "2026-01-01")


@pytest.fixture
def world(tmp_path: Path) -> dict:
    """A miniature deck and dump: Aruba (region Q21203, capital Q131243), a city-state whose region and
    capital items share one geonameid, a card with no item, one whose capital is `-`, and one code the
    pronunciation store never saw."""
    dest = tmp_path / "geonames"
    dest.mkdir()
    _tsv(dest / gn.INDEX_FILE, [
        ("file", "bytes", "sha256", "url", "downloaded"),
        ("alternateNamesV2.zip", 1, NAMES_SHA, "https://download.geonames.org/export/dump/alternateNamesV2.zip",
         "downloaded by hand 2026-10-18 by Jens Nordmark (@nordmarj)"),
        ("allCountries.zip", 1, FEATURES_SHA, "https://download.geonames.org/export/dump/allCountries.zip",
         "downloaded by hand 2026-10-18 by Jens Nordmark (@nordmarj)"),
    ])
    _tsv(dest / gn.NAMES_FILE, [
        # id, geonameid, lang, name, preferred, short, colloquial, historic, from, to
        (10, 3577279, "wkdt", "Q21203", "", "", "", "", "", ""),
        (11, 3577279, "pap", "Aruba", "1", "", "", "", "", ""),
        (12, 3577279, "nl", "Aruba", "1", "", "", "", "", ""),
        (13, 3577279, "link", "https://en.wikipedia.org/wiki/Aruba", "", "", "", "", "", ""),
        (20, 3577154, "wkdt", "Q131243", "", "", "", "", "", ""),
        (21, 3577154, "nl", "Oranjestad", "1", "", "", "", "", ""),
        (22, 3577154, "pap", "Playa", "", "1", "1", "", "", ""),
        (23, 3577154, "nl", "Ouranjestad", "", "", "", "1", "1800", "1900"),
        # a second geonameid naming the capital item: kept and flagged
        (30, 9999001, "wkdt", "Q131243", "", "", "", "", "", ""),
        # the city-state: one geonameid, two of our items
        (40, 1880252, "wkdt", "Q334", "", "", "", "", "", ""),
        (41, 1880252, "wkdt", "Q1990000", "", "", "", "", "", ""),
        (42, 1880252, "en", "Singapore", "1", "", "", "", "", ""),
        # a row named exactly like ours but tied to no item of ours: never joined
        (50, 5555555, "nl", "Oranjestad", "1", "", "", "", "", ""),
        (51, 5555555, "wkdt", "Q42", "", "", "", "", "", ""),
        # the link join: Switzerland and Bern have no wkdt row, only a link to their enwiki sitelink
        (60, 2658434, "link", "https://en.wikipedia.org/wiki/Switzerland", "", "", "", "", "", ""),
        (61, 2658434, "de", "Schweiz", "1", "", "", "", "", ""),
        (62, 1111111, "link", "https://en.wikipedia.org/wiki/Switzerland#History", "", "", "", "", "", ""),
        (70, 2661552, "link", "https://en.wikipedia.org/wiki/Bern", "", "", "", "", "", ""),
        (71, 2661552, "de", "Bern", "1", "", "", "", "", ""),
        (72, 7285212, "link", "https://en.wikipedia.org/wiki/Bern", "", "", "", "", "", ""),
        # the capital's sitelink linked from another geonameid than its wkdt rows name
        (80, 3577155, "link", "https://en.wikipedia.org/wiki/Oranjestad,_Aruba", "", "", "", "", "", ""),
        # a link-joined geonameid whose own wkdt row names another item
        (90, 4444444, "link", "https://en.wikipedia.org/wiki/Newland", "", "", "", "", "", ""),
        (91, 4444444, "wkdt", "Q4444", "", "", "", "", "", ""),
        # Managua: its wkdt row names the municipality (A.ADM2); its sitelink's link names the city (P.PPLC)
        (100, 3617476, "wkdt", "Q811", "", "", "", "", "", ""),
        (101, 3617760, "wkdt", "Q3274", "", "", "", "", "", ""),
        (102, 3617760, "es", "Municipio de Managua", "1", "", "", "", "", ""),
        (103, 3617763, "link", "https://en.wikipedia.org/wiki/Managua", "", "", "", "", "", ""),
        (104, 3617763, "es", "Managua", "1", "", "", "", "", ""),
    ])
    _tsv(dest / "allCountries.txt", [
        _feature(3577279, "Aruba", 12.5, -69.96667, "A", "PCLD", pop=106766),
        _feature(3577154, "Oranjestad", 12.52398, -70.02703),
        _feature(1880252, "Singapore", 1.28967, 103.85007, cc="SG", admin1="01", pop=3547809),
        _feature(5555555, "Oranjestad", 17.4818, -62.98611, cc="BQ"),
        _feature(2658434, "Switzerland", 47.00016, 8.01427, "A", "PCLI", cc="CH"),
        _feature(1111111, "History Village", 46.0, 8.0, cc="CH"),
        _feature(2661552, "Bern", 46.94809, 7.44744, cc="CH", admin1="BE", pop=121631),
        _feature(7285212, "Bern", 46.95, 7.45, "A", "ADM3", cc="CH", admin1="BE"),
        _feature(3577155, "Oranjestad West", 12.6, -70.1, "P", "PPL"),
        _feature(4444444, "Newland", 10.0, 10.0, "A", "ADM1", cc="XX"),
        _feature(3617476, "Nicaragua", 13.0, -85.0, "A", "PCLI", cc="NI"),
        _feature(3617760, "Municipio de Managua", 12.06, -86.25, "A", "ADM2", cc="NI"),
        _feature(3617763, "Managua", 12.13282, -86.2504, "P", "PPLC", cc="NI", pop=973087),
    ])
    _tsv(dest / "no-country.txt", [])
    _tsv(dest / gn.ADM5_FILE, [(1880252, "SG01X")])
    notes = tmp_path / "regions.tsv"
    _tsv(notes, [
        ("code", "placeOri", "capitalEng", "capitalOri", "language"),
        ("ABW", "Aruba", "Oranjestad", "Oranjestad / Playa", "Dutch / Papiamento"),
        ("SGP", "Singapura", "Singapore", "Singapore", "Malay"),
        ("XNO", "Nowhere", "", "", "English"),
        ("XDA", "Dashland", "-", "-", "English"),
        ("XNEW", "Newland", "", "", "English"),
        ("CHE", "Schweiz", "Bern", "Bern", "German"),
        ("NIC", "Nicaragua", "Managua", "Managua", "Spanish"),
    ])
    report = tmp_path / "wikidata.json"
    report.write_text(json.dumps({"records": [
        {"code": "ABW", "item": ["Q21203"]}, {"code": "SGP", "item": ["Q334"]},
        {"code": "XDA", "item": ["Q77"]}, {"code": "XNEW", "item": ["Q78"]},
        {"code": "CHE", "item": ["Q39"]}, {"code": "NIC", "item": ["Q811"]}]}), encoding="utf-8")
    store = tmp_path / "items.jsonl"
    store.write_text("".join(json.dumps(r) + "\n" for r in [
        {"item": "Q21203", "codes": [{"code": "ABW", "role": "region"}]},
        {"item": "Q131243", "codes": [{"code": "ABW", "role": "capital", "via": "Q21203", "current": True,
                                       "rank": "normal", "start": "", "end": "", "statement": "Q21203$a"}]},
        {"item": "Q1990000", "codes": [{"code": "SGP", "role": "capital", "via": "Q334", "current": True,
                                        "rank": "normal", "start": "", "end": "", "statement": "Q334$b"}]},
        # a link through an item reports/wikidata.json no longer gives the card: dropped
        {"item": "Q9", "codes": [{"code": "SGP", "role": "capital", "via": "Q8", "current": True}]},
        {"item": "Q77", "codes": [{"code": "XDA", "role": "region"}]},
        {"item": "Q70", "codes": [{"code": "CHE", "role": "capital", "via": "Q39", "current": True,
                                   "rank": "preferred", "start": "", "end": "", "statement": "Q39$c"}]},
        {"item": "Q3274", "codes": [{"code": "NIC", "role": "capital", "via": "Q811", "current": True,
                                     "rank": "normal", "start": "", "end": "", "statement": "Q811$d"}]},
    ]), encoding="utf-8")
    _tsv(tmp_path / "sitelinks.tsv", [
        ("code", "item", "site", "wiki", "title"),
        ("ABW", "Q21203", "enwiki", "en", "Aruba"),
        ("CHE", "Q39", "dewiki", "de", "Bern"),        # another wiki's title: never read
        ("CHE", "Q39", "enwiki", "en", "Switzerland"),
        ("XNEW", "Q78", "enwiki", "en", "Newland"),
    ])
    _tsv(tmp_path / "followups.tsv", [
        ("scope", "kind", "wiki", "title", "exists", "why"),
        ("ABW", "capital", "en", "Oranjestad, Aruba", "yes", "sitelink of Q131243: capital (P36) of Q21203"),
        ("CHE", "capital", "en", "Bern", "yes", "sitelink of Q70: capital (P36) of Q39"),
        ("NIC", "capital", "en", "Managua", "yes", "sitelink of Q3274: capital (P36) of Q811"),
        ("CHE", "flag", "en", "Flag of Bern", "yes", "sitelink of Q70: capital (P36) of Q39"),
    ])
    _build(dest, tmp_path)
    return {"dest": dest, "notes": notes, "tmp": tmp_path}


def _build(dest: Path, tmp: Path) -> None:
    gn.build(dest, notes=tmp / "regions.tsv", wikidata_report=tmp / "wikidata.json", store=tmp / "items.jsonl",
             inbox=tmp / "no-inbox", sitelinks=tmp / "sitelinks.tsv", followups=tmp / "followups.tsv",
             log=lambda *_: None)


def test_the_join_is_on_wkdt_rows_and_never_on_a_name(world):
    items, codes, _ = gn.load(str(world["dest"]))
    assert codes["ABW"]["region_geonameids"] == "3577279"
    # 5555555 is named Oranjestad in Dutch, preferred, and still not joined: no wkdt row names our item
    assert "5555555" not in codes["ABW"]["capital_geonameids"]
    assert all(g["geonameid"] != 5555555 for r in items.values() for g in r["geonames"])
    assert "Q42" not in items


def test_several_geonameids_and_a_shared_one_are_kept_and_flagged(world):
    items, codes, _ = gn.load(str(world["dest"]))
    capital = items["Q131243"]
    assert [g["geonameid"] for g in capital["geonames"]] == [3577154, 9999001]
    assert gn.SEVERAL_GEONAMEIDS in capital["flags"] and gn.NO_FEATURE in capital["flags"]
    assert capital["geonames"][1] == {"geonameid": 9999001, "missing": True, "join": "wkdt",
                                     "other_items": [], "names": []}
    assert "capital:several-geonameids" in codes["ABW"]["flags"]
    shared = items["Q334"]["geonames"][0]
    assert shared["other_items"] == ["Q1990000"] and gn.SHARED_GEONAMEID in items["Q334"]["flags"]
    assert items["Q1990000"]["geonames"][0]["other_items"] == ["Q334"]
    assert shared["admin5"] == "SG01X"


def test_every_name_keeps_its_language_flags_and_period(world):
    rows = {n["id"]: n for n in gn.names("Q131243", world["dest"])}
    assert rows[22]["short"] and rows[22]["colloquial"] and not rows[22]["preferred"]
    assert rows[23]["historic"] and (rows[23]["from"], rows[23]["to"]) == ("1800", "1900")
    assert rows[21]["preferred"] and rows[21]["lang"] == "nl"
    # links and Wikidata ids are not names unless asked for
    assert all(n["lang"] != "link" for n in gn.names("Q21203", world["dest"]))
    assert any(n["lang"] == "link" for n in gn.names("Q21203", world["dest"], codes=True))
    assert [n["name"] for n in gn.preferred("Q131243", {"nl"}, world["dest"])] == ["Oranjestad"]


def test_a_point_and_a_name_are_cited_with_the_dump_date_and_the_files_hash(world):
    [p] = gn.point("Q131243", world["dest"])
    assert (p["latitude"], p["longitude"]) == (12.52398, -70.02703)
    assert p["feature_code"] == "P.PPLC"
    assert p["cite"] == f"geonames:3577154 (GeoNames dump 2026-10-18, allCountries.zip sha256:{FEATURES_SHA[:16]})"
    assert gn.names("Q21203", world["dest"])[0]["cite"].startswith(
        f"geonames:3577279 (GeoNames dump 2026-10-18, alternateNamesV2.zip sha256:{NAMES_SHA[:16]}")


def test_a_city_point_is_a_populated_place_never_an_areas(world, tmp_path):
    found, why = gn.city_point("Q131243", world["dest"])
    assert why == "" and found["geonameid"] == 3577154 and found["place"]
    # Aruba's own item is a country feature (A.PCLD): a point, but not a city's
    assert gn.city_point("Q21203", world["dest"]) == (None, "no-place-feature")
    assert gn.city_point("Q77", world["dest"]) == (None, "not-joined")


def test_language_names_resolve_through_geonames_own_table(world):
    (world["dest"] / gn.LANGUAGE_FILE).write_text(
        "ISO 639-3\tISO 639-2\tISO 639-1\tLanguage Name\n"
        "nep\tnep\tne\tNepali (macrolanguage)\nmri\tmri / mao* \tmi\tMaori\n", encoding="utf-8")
    gn._language_table.cache_clear()
    assert {"ne", "nep"} <= gn.language_codes("Nepali", world["dest"])
    assert {"mi", "mri", "mao"} <= gn.language_codes("Māori", world["dest"])
    assert "el" in gn.language_codes("Greek", world["dest"])


def test_each_card_says_why_a_side_has_no_geonameid(world):
    _, codes, _ = gn.load(str(world["dest"]))
    assert (codes["XNO"]["region"], codes["XNO"]["capital"]) == (gn.NO_ITEM, gn.NO_ITEM)
    assert (codes["XDA"]["region"], codes["XDA"]["capital"]) == (gn.NO_WKDT, gn.DASH)
    assert codes["XNEW"]["capital"] == gn.NOT_IN_STORE
    assert codes["SGP"]["capital_items"] == "Q1990000"      # Q9's link ran through an item the card lost
    s = gn.status(world["dest"])
    assert s["cards"] == 7 and s["region"][gn.JOINED] == 3 and s["region"][gn.JOINED_LINK] == 2
    assert s["capital"][gn.JOINED_LINK] == 1 and s["capital_items_with_point"] == 4


def test_the_build_is_byte_stable(world):
    first = {f: (world["dest"] / f).read_bytes() for f in (gn.JOINED_FILE, gn.CODES_FILE, gn.META_FILE)}
    _build(world["dest"], world["tmp"])
    assert {f: (world["dest"] / f).read_bytes() for f in first} == first


def test_the_big_files_are_streamed_line_by_line(world, monkeypatch):
    """No pass reads a whole file: each takes the lines from one generator."""
    seen = []
    real = gn._lines

    def counting(path):
        seen.append(Path(path).name)
        yield from real(path)

    monkeypatch.setattr(gn, "_lines", counting)
    monkeypatch.setattr(Path, "read_text", lambda *a, **k: pytest.fail("a big file read whole"), raising=True)
    gids = {3577154}
    assert gn.wkdt_links(world["dest"] / gn.NAMES_FILE, {"Q131243"}) == {"Q131243": [3577154, 9999001]}
    assert [r["id"] for r in gn.name_rows(world["dest"] / gn.NAMES_FILE, gids)[3577154]] == [20, 21, 22, 23]
    assert set(gn.feature_rows([world["dest"] / "allCountries.txt"], gids)) == gids
    assert seen == [gn.NAMES_FILE, gn.NAMES_FILE, "allCountries.txt"]


def test_halves_pair_a_native_field_with_its_languages():
    assert gn.halves("Oranjestad / Playa", "Dutch / Papiamento") == [("Oranjestad", ("Dutch",)), ("Playa", ("Papiamento",))]
    assert gn.halves("Attard", "Maltese / English") == [("Attard", ("Maltese",))]
    assert gn.halves("Erzä", "Erzya / Moksha") == [("Erzä", ("Erzya", "Moksha"))]
    assert gn.halves("Limburg (Nederland)", "Dutch") == [("Limburg", ("Dutch",))]
    assert gn.halves("-", "English") == []
    # English named in `language` with no English half of its own
    assert gn.halves("Éire", "English / Irish") == [("Éire", ("Irish",))]
    assert gn.halves("Scotland / Alba", "English / Scots / Scottish Gaelic") == [
        ("Scotland", ("Scots",)), ("Alba", ("Scottish Gaelic",))]


def test_compare_names_is_evidence_with_a_verdict(world):
    result = gn.compare_names(world["dest"], world["notes"])
    same = {(r["code"], r["ours"]) for r in result["capitalOri"]["same"]}
    assert ("ABW", "Oranjestad") in same
    # Playa is listed in Papiamento but not as a preferred name
    assert [r["ours"] for r in result["capitalOri"]["no-preferred-one-listed-equal"]] == ["Playa"]
    assert [r["code"] for r in result["placeOri"]["no-name-in-language"]] == ["NIC", "SGP", "XNEW"]
    assert ("CHE", "Schweiz") in {(r["code"], r["ours"]) for r in result["placeOri"]["same"]}      # via link


def test_points_are_compared_by_distance(world, tmp_path):
    report = tmp_path / "capitals.json"
    report.write_text(json.dumps({"rows": [{"code": "ABW", "natural_earth_points": [["Oranjestad", -70.025526, 12.521503]],
                                            "overture_points": [["x", "Kralendijk", -68.27, 12.15]],
                                            "decision": {"value": "Oranjestad"}, "ours": "Oranjestad"}]}),
                      encoding="utf-8")
    result = gn.compare_points(world["dest"], report)
    assert result["naturalearth"][0]["km"] < 1
    assert result["overture"][0]["km"] > gn.FAR_KM


# --- the second join, through link rows (ruled 2026-10-18 by Jens Nordmark (@nordmarj)) --------------------


def test_a_link_url_is_read_as_its_sitelink_and_never_a_section():
    assert gn.link_title("https://en.wikipedia.org/wiki/Oranjestad,_Aruba") == "Oranjestad, Aruba"
    assert gn.link_title("http://en.wikipedia.org/wiki/S%C3%A3o_Tom%C3%A9") == "São Tomé"
    assert gn.link_title("https://en.wikipedia.org/wiki/Switzerland#History") is None
    assert gn.link_title("https://de.wikipedia.org/wiki/Bern") is None


def test_the_link_join_reaches_an_item_no_wkdt_row_names(world):
    items, codes, _ = gn.load(str(world["dest"]))
    [entry] = items["Q39"]["geonames"]
    assert (entry["geonameid"], entry["join"], entry["link_row"]) == (2658434, "link", 60)
    assert gn.NO_WKDT in items["Q39"]["flags"]
    assert codes["CHE"]["region"] == gn.JOINED_LINK
    # the section link names the same page and is still not the identifier
    assert all(g["geonameid"] != 1111111 for r in items.values() for g in r["geonames"])
    # a region item keeps its area feature
    assert entry["feature_class"] == "A"


def test_limit_1_a_capital_takes_only_a_populated_place_from_the_link_join(world):
    items, codes, _ = gn.load(str(world["dest"]))
    assert [g["geonameid"] for g in items["Q70"]["geonames"]] == [2661552]      # 7285212 is an A.ADM3
    assert codes["CHE"]["capital"] == gn.JOINED_LINK and codes["CHE"]["capital_geonameids"] == "2661552"
    found, why = gn.city_point("Q70", world["dest"])
    assert why == "" and found["geonameid"] == 2661552


def test_limit_2_where_the_joins_disagree_the_wkdt_row_wins_and_is_flagged(world):
    items, codes, _ = gn.load(str(world["dest"]))
    capital = items["Q131243"]
    assert [(g["geonameid"], g["join"]) for g in capital["geonames"]] == [(3577154, "wkdt"), (9999001, "wkdt")]
    assert gn.LINK_DISAGREES in capital["flags"] and capital["link_geonameids"] == [3577155]
    assert "capital:link-disagrees" in codes["ABW"]["flags"]
    # the wkdt row gives a populated place, so the link's city is not taken either
    assert gn.CITY_VIA_LINK not in capital["flags"] and gn.city_point("Q131243", world["dest"])[0]["geonameid"] == 3577154
    # Aruba's link names its wkdt geonameid: they agree, nothing to flag
    assert gn.LINK_DISAGREES not in items["Q21203"]["flags"] and "link_geonameids" not in items["Q21203"]


def test_limit_3_every_value_the_link_join_reached_says_so_in_its_cite(world):
    [p] = gn.point("Q70", world["dest"])
    assert p["join"] == "link"
    assert p["cite"] == f"geonames:2661552 via link (GeoNames dump 2026-10-18, allCountries.zip sha256:{FEATURES_SHA[:16]})"
    assert all(n["cite"].startswith("geonames:2661552 via link (") for n in gn.names("Q70", world["dest"]))
    # a wkdt value's cite is as before
    assert gn.point("Q131243", world["dest"])[0]["cite"].startswith("geonames:3577154 (GeoNames dump")


def test_a_link_joined_geonameid_another_item_holds_is_flagged(world):
    items, codes, _ = gn.load(str(world["dest"]))
    assert items["Q78"]["geonames"][0]["other_items"] == ["Q4444"]
    assert gn.LINK_OTHER_ITEM in items["Q78"]["flags"] and "region:link-other-item" in codes["XNEW"]["flags"]


def test_a_capital_whose_wkdt_rows_give_no_place_takes_the_links_city(world):
    """Ruled 2026-10-18 by Jens Nordmark (@nordmarj): only where no wkdt row is a populated place."""
    items, codes, _ = gn.load(str(world["dest"]))
    managua = items["Q3274"]
    assert [(g["geonameid"], g["join"]) for g in managua["geonames"]] == [(3617760, "wkdt"), (3617763, "link")]
    assert gn.CITY_VIA_LINK in managua["flags"] and gn.LINK_DISAGREES in managua["flags"]
    assert "capital:city-via-link" in codes["NIC"]["flags"] and codes["NIC"]["capital"] == gn.JOINED
    found, why = gn.city_point("Q3274", world["dest"])
    assert why == "" and found["geonameid"] == 3617763 and found["join"] == "link"
    assert found["cite"].startswith("geonames:3617763 via link (GeoNames dump 2026-10-18")


# --- what the build reads ---------------------------------------------------------------------------------------------

def _stored(world):
    return {name: (world["dest"] / name).read_bytes() for name in (gn.JOINED_FILE, gn.CODES_FILE, gn.META_FILE)}


def _report(world, drop=(), **more):
    path = world["tmp"] / "wikidata.json"
    records = json.loads(path.read_text(encoding="utf-8"))["records"]
    path.write_text(json.dumps({"records": [r for r in records if r["code"] not in drop], **more}), encoding="utf-8")


@pytest.mark.parametrize("name", ["wikidata.json", "items.jsonl", "sitelinks.tsv", "followups.tsv"])
def test_a_build_without_one_of_its_inputs_is_refused_and_writes_nothing(world, name):
    before = _stored(world)
    (world["tmp"] / name).unlink()
    with pytest.raises(ReportMissing, match=rf"{name}.*`.*--(wikidata|pull|followups)`"):
        _build(world["dest"], world["tmp"])
    assert _stored(world) == before


def test_a_card_the_report_lost_keeps_its_geonames_record(world):
    before = _stored(world)
    _report(world, drop={"ABW", "CHE"})
    with pytest.raises(ReportMissing, match="no record for 2 of the regions asked for: ABW CHE;"):
        _build(world["dest"], world["tmp"])
    assert _stored(world) == before


def test_a_card_only_the_pronunciation_store_joins_is_missed_too(world):
    # The extract was already built without it, so what it holds cannot tell: the store it reads beside can.
    for name in (gn.JOINED_FILE, gn.CODES_FILE):
        (world["dest"] / name).unlink()
    _report(world, drop={"ABW"})
    with pytest.raises(ReportMissing, match="ABW"):
        _build(world["dest"], world["tmp"])


def test_a_card_wikidata_no_longer_answers_leaves_the_extract(world):
    _report(world, drop={"ABW"}, unanswered=["ABW"])
    _build(world["dest"], world["tmp"])
    _, codes, _ = gn.load(str(world["dest"]))
    assert codes["ABW"]["region"] == gn.NO_ITEM and codes["SGP"]["region_items"] == "Q334"
