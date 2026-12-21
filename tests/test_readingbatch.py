"""The reading packet: what it offers, the template it carries, and the checks across packets."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path

import pytest

from src import attribution, databundle, notedata, reading, readingbatch

HEADER = list(notedata.COLUMNS) + list(notedata.EXTRA_COLUMNS)


def _tsv(path: Path, header, rows) -> Path:
    with io.open(path, "w", encoding="utf-8-sig", newline="") as handle:
        w = csv.writer(handle, delimiter="\t", lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)
    return path


def _row(code, why=None, **values):
    out = [""] * len(HEADER)
    out[0] = code
    for name, value in values.items():
        out[HEADER.index(name)] = value
    if why:
        out[HEADER.index("#why")] = attribution.format(why)
    return out


def test_a_country_is_kept_whole_and_a_big_one_is_cut_evenly_in_order():
    codes = ["ABW", "TKL", "TKL.1_1"] + [f"RUS.{n}_1" for n in range(1, 43)] + ["HTI"]
    packets = readingbatch.split(codes, 20)
    flat = [c for p in packets for c in p]
    assert flat == codes                                              # order kept
    assert all(len(p) <= 20 for p in packets)
    rus = [p for p in packets if any(c.startswith("RUS") for c in p)]
    assert [len([c for c in p if c.startswith("RUS")]) for p in rus] == [14, 14, 14]
    assert packets[0][:3] == ["ABW", "TKL", "TKL.1_1"]                 # small countries fill a packet up


def test_a_packet_never_offers_mem_or_a_level_1_status():
    spec = readingbatch.Spec()
    assert "mem" not in readingbatch.offered("FI-18", spec)
    assert "status" not in readingbatch.offered("FI-18", spec)
    assert "status" in readingbatch.offered("FIN", spec)
    assert "otherLanguages" in readingbatch.offered("FIN", spec)


def test_the_template_has_a_line_per_offered_cell_picture_slot_and_row():
    spec = readingbatch.Spec()
    rows = readingbatch.template_rows([{"code": "FI-18"}, {"code": "FIN"}], spec)
    fields_18 = [r[1] for r in rows if r[0] == "FI-18"]
    assert fields_18 == readingbatch.offered("FI-18", spec) + ["flag1", "emblem1", "emblem2", "*"]
    assert all(len(r) == len(readingbatch.COLUMNS) and not any(r[2:]) for r in rows)
    narrow = readingbatch.Spec(fields=("capitalEng",), pictures=False, row_flags=False)
    assert readingbatch.template_rows([{"code": "FI-18"}], narrow) == [["FI-18", "capitalEng"] + [""] * 6]


def test_a_spec_refuses_a_field_or_task_it_does_not_know():
    with pytest.raises(ValueError):
        readingbatch.Spec(fields=("map",))
    with pytest.raises(ValueError):
        readingbatch.Spec(tasks=("everything",))


def test_finalise_drops_the_blank_template_lines_and_names_them(tmp_path: Path):
    path = _tsv(tmp_path / "rulings.tsv", readingbatch.COLUMNS, [
        ["FI-18", "placeEng", "value", "Uusimaa", "wiki:en:1@2", "Uusimaa", "", "r"],
        ["FI-18", "capitalEng", "", "", "", "", "", ""],                 # not ruled
        ["FI-18", "language", "", "Finnish", "", "", "", ""],            # half-written: kept, refused later
        ["", "", "", "", "", "", "", ""],
    ])
    out, unruled = readingbatch.finalise(path)
    assert unruled == [("FI-18", "capitalEng")]
    got, problems = reading.load(out)
    assert [r.field for r in got] == ["placeEng"]
    assert problems and all(p.startswith("rulings.final.tsv:3:") for p in problems)


def test_whether_a_name_carries_its_type_word():
    assert readingbatch.type_word_in("Moscow Oblast", "oblast")
    assert readingbatch.type_word_in("Khanty-Mansi Autonomous Okrug", "autonomous okrug")
    assert not readingbatch.type_word_in("Mari El", "republic")
    assert not readingbatch.type_word_in("Oblastnaya", "oblast")


def _notes(tmp_path: Path) -> Path:
    applied = {"category": f"confirmed 2026-09-26 against wiki:en:1@2, {reading.READ_BY}{reading.AGENT}"}
    return _tsv(tmp_path / "regions.tsv", HEADER, [
        _row("RUS", placeEng="Russia", category="sovereign state", status="sovereign state"),
        _row("RUS.1_1", placeEng="Adygea", category="republic", language="Russian"),
        _row("RUS.2_1", placeEng="Altai Krai", category="krai", language="Russian"),
        _row("RUS.3_1", placeEng="Amur Oblast", category="oblast", language="Russian", why=applied),
        _row("RUS.4_1", placeEng="Arkhangelsk", category="region", language="Russian"),
    ])


SIGS = {"RUS.1_1": (("republic",), ("republic of Russia",), ()),
        "RUS.2_1": (("administrative territory",), ("krai of Russia",), ()),
        "RUS.3_1": (("administrative region",), ("oblast of Russia",), ("gadm:region",)),
        "RUS.4_1": (("administrative region",), ("oblast of Russia",), ("gadm:region",))}


@pytest.fixture
def signed(monkeypatch):
    monkeypatch.setattr(databundle, "signature", lambda code, reports: SIGS[code])


def test_a_reading_is_recognised_in_todays_wording_and_the_older_one():
    assert reading.applied("confirmed 2026-09-26 against wiki:en:1@2, read by hand, by an agent")
    assert reading.applied("written 2026-10-01, read by hand, by Jens Nordmark (@nordmarj)")
    assert reading.applied(f"confirmed 2026-09-26 against wiki:en:1@2 by {reading.APPLIED_BY} 2026-09-26")
    assert not reading.applied("Wikidata P31 gives \"oblast of Russia\"; filled by rule 2026-09-10")


def test_consistency_names_like_rows_that_ended_differently(tmp_path, signed):
    _, notes = readingbatch.load_notes(_notes(tmp_path))
    found = readingbatch.consistency(notes, ["RUS"], reports=None)
    cats = [g for g in found if g["field"] == "category"]
    assert len(cats) == 1 and cats[0]["values"] == ["oblast", "region"]
    assert {r["code"] for r in cats[0]["rows"]} == {"RUS.3_1", "RUS.4_1"}
    words = [g for g in found if g["field"] == "type word"]
    assert words and {r["value"] for r in words[0]["rows"]} == {"carries", "does not carry"}
    assert not [g for g in found if g["field"] == "language"]            # all Russian: consistent


def test_a_packet_carries_evidence_signatures_and_what_was_decided(tmp_path, signed):
    notes = _notes(tmp_path)
    root = tmp_path / "wikipedia"
    root.mkdir()
    out = tmp_path / "packet"
    rec = readingbatch.build_packet(["RUS.1_1", "RUS.4_1"], notes, out, "t-1",
                                    reports=databundle.Reports(tmp_path / "noreports"), root=root,
                                    data_root=tmp_path / "evidence", today="2026-09-26")
    sha = rec["evidence"]["cite"].split(":", 1)[1]
    assert databundle.load(sha, tmp_path / "evidence")                  # frozen, citable
    assert all(r["evidence"] for r in rec["regions"])
    country = rec["countries"][0]
    decided = country["decided_so_far"]
    assert [d["code"] for d in decided] == ["RUS.3_1"]                   # outside the packet, applied
    assert decided[0]["group"] == next(r["signature_group"] for r in rec["regions"] if r["code"] == "RUS.4_1")
    group = next(g for g in country["signature_groups"] if any(r["code"] == "RUS.4_1" for r in g["rows"]))
    assert {r["code"] for r in group["rows"]} == {"RUS.3_1", "RUS.4_1"}  # like shown beside like
    cells = rec["regions"][0]["cells"]
    assert cells["status"]["rulable"] is False and "mem" not in cells
    text = (out / "packet.md").read_text(encoding="utf-8")
    assert "Decided so far in this country" in text and rec["evidence"]["cite"] in text
    body = list(csv.reader(io.open(out / "rulings.tsv", encoding="utf-8-sig"), delimiter="\t"))
    assert body[0] == list(readingbatch.COLUMNS)
    assert ("RUS.1_1", "*") in {(r[0], r[1]) for r in body[1:]}
    assert ("RUS.1_1", "status") not in {(r[0], r[1]) for r in body[1:]}
    assert json.loads((out / "packet.json").read_text(encoding="utf-8"))["packet"] == "t-1"


def test_a_flag_gallery_taken_only_on_a_section_heading_is_a_weak_match():
    assert readingbatch.weak_match("linked from en:Flag of Armenia; a section heading names subdivisions "
                                   "(`Municipalities`) and the title `Armenian`; neither title nor lead does")
    assert not readingbatch.weak_match("sitelink of Q1; its title names subdivisions (`states`) and the title `the U.S.`")
    assert not readingbatch.weak_match("")


def test_fotw_pages_are_matched_on_the_code_else_on_the_country(tmp_path):
    fotw = tmp_path / "fotw"
    fotw.mkdir()
    (fotw / "index.tsv").write_text(
        "url\tpage\tiso3\tcodes\tkind\ttitle\tfetched\thttp_status\tsha16\tbytes\n"
        "https://x/fi-18.html\tfi-18\tFIN\tFI-18\tsubdivision\tUusimaa\t2026-09-26\t200\t0123456789abcdef\t10\n"
        "https://x/fi.html\tfi\tFIN\t\tcountry\tFinland\t2026-09-26\t200\tfedcba9876543210\t10\n",
        encoding="utf-8")
    own = readingbatch._fotw("FI-18", "FIN", fotw)
    assert [(f["cite"], f["match"]) for f in own] == [("web:0123456789abcdef", "code")]
    other = readingbatch._fotw("FI-19", "FIN", fotw)
    assert [(f["cite"], f["match"]) for f in other] == [("web:fedcba9876543210", "country")]
    assert readingbatch._fotw("FI-18", "FIN", tmp_path / "absent") == []


def _fotw_store(root: Path, text: str) -> Path:
    (root / "RUS").mkdir(parents=True)
    (root / "index.tsv").write_text(
        "url\tpage\tiso3\tcodes\tkind\ttitle\tfetched\thttp_status\tsha16\tbytes\tmapped_by\n"
        "https://x/ru-ad.html\tru-ad\tRUS\tRUS.1_1\tsubdivision\tAdygea (Russia)\t2026-09-26\t200\t"
        "0123456789abcdef\t10\treading\n"
        "https://x/ru.html\tru\tRUS\t\tcountry\tRussia\t2026-09-26\t200\tfedcba9876543210\t10\tnone\n",
        encoding="utf-8")
    (root / "RUS" / "ru-ad.txt").write_text(text, encoding="utf-8")
    return root


def test_the_regions_own_fotw_page_comes_with_its_stored_text(tmp_path, monkeypatch):
    long = "Adygea (Russia)\nThe flag is green with twelve stars.\n" + "x" * 5000
    fotw = _fotw_store(tmp_path / "fotw", long)
    own = readingbatch._fotw("RUS.1_1", "RUS", fotw)
    assert own[0]["file"] == (fotw / "RUS" / "ru-ad.txt").as_posix() and own[0]["mapped_by"] == "reading"
    assert own[0]["text"] == long[:readingbatch.FOTW_TEXT_CHARS] and own[0]["truncated"]
    assert own[0]["chars"] == len(long)
    other = readingbatch._fotw("RUS.2_1", "RUS", fotw)                  # no link: the country's pages,
    assert other[0]["match"] == "country" and "text" not in other[0]    # named, with no text

    monkeypatch.setattr(databundle, "signature", lambda code, reports: SIGS[code])
    notes = _notes(tmp_path)
    (tmp_path / "wikipedia").mkdir()
    out = tmp_path / "packet"
    readingbatch.build_packet(["RUS.1_1"], notes, out, "t-f", reports=databundle.Reports(tmp_path / "none"),
                              root=tmp_path / "wikipedia", data_root=tmp_path / "evidence",
                              today="2026-09-29", fotw_root=fotw)
    text = (out / "packet.md").read_text(encoding="utf-8")
    assert "The flag is green with twelve stars." in text and "`web:0123456789abcdef`" in text
    assert f"the first {readingbatch.FOTW_TEXT_CHARS} of {len(long)} characters" in text


def test_a_region_linked_to_a_list_pages_section_is_given_that_section_alone(tmp_path):
    from src import fotw as fotw_store

    root = tmp_path / "fotw"
    (root / "KAZ").mkdir(parents=True)
    (root / "KAZ" / "kz-oblys.html").write_bytes(
        b"<html><head><title>Kazakhstan - Region flags</title></head><body><p>Introduction to all regions.</p>"
        b"<h2><a name=\"abai\">Abai Region</a></h2><p>The Abai flag is blue.</p>"
        b"<h2><a name=\"akmola\">Akmola Region</a></h2><p>The Akmola flag is green.</p></body></html>")
    (root / "KAZ" / "kz-oblys.txt").write_text("Kazakhstan - Region flags\nIntroduction ... blue ... green",
                                               encoding="utf-8")
    fotw_store.write_rows(root / "index.tsv", fotw_store.COLUMNS, [
        {"url": "https://x/kz-oblys.html", "page": "kz-oblys", "iso3": "KAZ", "codes": "KZ-10 KZ-11",
         "kind": "subdivision", "title": "Kazakhstan - Region flags", "http_status": "200",
         "sha16": "0123456789abcdef", "mapped_by": "reading"}])
    links = tmp_path / "fotw_links.tsv"
    fotw_store.write_rows(links, fotw_store.LINK_SECTION_COLUMNS, [
        {"code": "KZ-10", "page": "kz-oblys", "confidence": "high", "evidence": "Abai Region", "section": "abai"},
        {"code": "KZ-11", "page": "kz-oblys", "confidence": "high", "evidence": "Akmola Region",
         "section": "akmola"}])
    abai = readingbatch._fotw("KZ-10", "KAZ", root, links)[0]
    assert abai["section"] == "abai" and abai["url"] == "https://x/kz-oblys.html#abai"
    assert "The Abai flag is blue." in abai["text"] and "green" not in abai["text"]
    assert "Introduction" not in abai["text"]
    akmola = readingbatch._fotw("KZ-11", "KAZ", root, links)[0]
    assert "green" in akmola["text"] and "blue" not in akmola["text"]
    # A test's store is never read against the committed table: no table, the whole page as before.
    whole = readingbatch._fotw("KZ-10", "KAZ", root)[0]
    assert "section" not in whole and "blue ... green" in whole["text"]
    # A section no longer on the page gives no text rather than the whole page.
    fotw_store.write_rows(links, fotw_store.LINK_SECTION_COLUMNS, [
        {"code": "KZ-10", "page": "kz-oblys", "confidence": "high", "evidence": "x", "section": "gone"}])
    gone = readingbatch._fotw("KZ-10", "KAZ", root, links)[0]
    assert gone["section"] == "gone" and "text" not in gone


def test_a_picture_names_its_layer_its_recipe_and_a_keep_by_hand(tmp_path, monkeypatch):
    from PIL import Image

    from src import textmask

    build = tmp_path / "build"
    build.mkdir()
    Image.new("RGBA", (300, 200), (255, 0, 0, 255)).save(build / "RUS.1_1-f1.png")
    Image.new("RGBA", (300, 200), (255, 0, 0, 255)).save(build / "RUS.1_1-e1.png")
    recon = tmp_path / "data" / "reconstructed"
    recon.mkdir(parents=True)
    (recon / "RUS.1_1-f1.svg").write_bytes(b"<svg/>")
    recipe = "composed; recipe: kind=emblem-on-field ;; fotw=https://x/ru-ad.html ;; field=#FFFFFF"
    _tsv(recon / "sources.tsv", ["file", "source", "licence", "credit", "note"],
         [["RUS.1_1-f1.svg", "https://example.gov/logo.svg", "No licence stated", "", recipe]])
    gov = tmp_path / "data" / "government"
    gov.mkdir()
    (gov / "RUS.1_1-e1.png").write_bytes(b"png")
    _tsv(gov / "sources.tsv", ["file", "source", "licence", "credit", "note"],
         [["RUS.1_1-e1.png", "https://example.gov/e.png", "No licence stated", "", "page web:1234"]])
    monkeypatch.setattr(databundle, "signature", lambda code, reports: SIGS[code])
    notes = _notes(tmp_path)
    sha = textmask.source_sha(gov / "RUS.1_1-e1.png")
    _tsv(notes.with_name(textmask.MASKS_FILE), textmask.COLUMNS, [
        [sha, "data/government/RUS.1_1-e1.png", "", "", "", "none", "no",
         "by hand 2026-09-28, Jens Nordmark (@nordmarj): the logo is kept unmasked"],
        [textmask.source_sha(recon / "RUS.1_1-f1.svg"), "data/reconstructed/RUS.1_1-f1.svg", "", "", "",
         "none", "no", "kept unmasked by hand; superseded by a later ruling 2026-09-28"]])
    (tmp_path / "wikipedia").mkdir()
    out = tmp_path / "packet"
    rec = readingbatch.build_packet(["RUS.1_1"], notes, out, "t-p", reports=databundle.Reports(tmp_path / "none"),
                                    root=tmp_path / "wikipedia", data_root=tmp_path / "evidence",
                                    layers=[recon, gov], today="2026-09-29", build_media=build,
                                    fotw_root=tmp_path / "nofotw")
    pics = rec["regions"][0]["pictures"]
    assert Path(pics["flag1"]["layer"]).name == "reconstructed" and pics["flag1"]["kept_by_hand"] is False
    assert pics["flag1"]["attribution"]["note"] == recipe                 # a superseded keep is no keep
    assert Path(pics["emblem1"]["layer"]).name == "government" and pics["emblem1"]["kept_by_hand"] is True
    text = (out / "packet.md").read_text(encoding="utf-8")
    assert "kind=emblem-on-field" in text and "yes: by hand 2026-09-28" in text


def test_an_ipa_packet_offers_only_the_empty_ipa_cells_and_no_row_line():
    spec = readingbatch.Spec(**readingbatch.IPA_SPEC)
    regions = [{"code": "KE-10", "cells": {"placeIPA": {"value": ""}, "capitalIPA": {"value": "[x]"}}},
               {"code": "KE-11", "cells": {"placeIPA": {"value": ""}, "capitalIPA": {"value": ""}}}]
    rows = readingbatch.template_rows(regions, spec)
    assert [(r[0], r[1]) for r in rows] == [("KE-10", "placeIPA"), ("KE-11", "placeIPA"), ("KE-11", "capitalIPA")]
    assert spec.evidence is False and spec.pictures is False


def test_countries_expand_to_their_rows_with_an_empty_ipa_cell():
    notes = {"KEN": {"placeIPA": "[k]", "capitalIPA": "[n]"}, "KE-10": {"placeIPA": "", "capitalIPA": "[x]"},
             "KE-11": {"placeIPA": "[y]", "capitalIPA": "[z]"}, "MT-01": {"placeIPA": "", "capitalIPA": ""}}
    assert readingbatch.rows_with_empty(notes, ["ken", "MLT"], readingbatch.IPA_FIELDS) == ["KE-10", "MT-01"]
    assert readingbatch.rows_with_empty(notes, ["KEN"]) == ["KEN", "KE-10", "KE-11"]


def test_the_rows_with_a_wiktionary_entry_are_its_scope_codes():
    catalogue = ({("enwiktionary", "1"): {"kind": "wiktionary", "scope": "MT-01 MT-02"},
                  ("en", "2"): {"kind": "region", "scope": "KE-10"}}, {})
    assert readingbatch.with_wiktionary_entry(catalogue) == {"MT-01", "MT-02"}
