"""The PCGN factfile mirror: the list read from gov.uk's content API, each PDF kept and cited.

No test reaches the network: the polite fetcher is a fake answering three URLs, and pypdf is a
small fake module, as in `test_snapshot.py`.
"""
from __future__ import annotations

import csv
import hashlib
import io
import sys
import types

import pytest

from src import pcgn, snapshot

PDF = b"%PDF-1.7 fake factfile bytes"


def content(*names):
    return {"public_updated_at": "2026-09-29T11:36:00+01:00", "details": {"attachments": [
        {"attachment_type": "file", "content_type": "application/pdf", "filename": n,
         "url": f"https://assets.publishing.service.gov.uk/media/{i:024x}/{n}", "title": f" {n[:-4]}: toponymic factfile ",
         "id": str(9527780 + i), "file_size": len(PDF)} for i, n in enumerate(names)]}}


class Response:
    def __init__(self, body=b"", data=None, kind="application/pdf", url=""):
        self.content, self._data, self.url, self.status_code = body, data, url, 200
        self.headers = {"Content-Type": kind}
        self.encoding = "utf-8" if "charset" in kind else None

    def json(self):
        return self._data

    def raise_for_status(self):
        pass

    def iter_content(self, size):
        yield self.content


class Hosts:
    def __init__(self, listing):
        self.listing, self.calls = listing, []

    def get(self, url, **_):
        self.calls.append(url)
        if url == pcgn.API:
            return Response(data=self.listing, kind="application/json")
        if url == pcgn.PAGE:
            return Response(b"<html><title>Toponymic factfiles</title><body>PCGN</body></html>",
                            kind="text/html; charset=utf-8", url=url)
        return Response(PDF, url=url)


@pytest.fixture
def fake_pypdf(monkeypatch):
    class Page:
        def extract_text(self):
            return "ALBANIA Toponymic factfile"

    fake = types.ModuleType("pypdf")
    fake.PdfReader = lambda _stream: types.SimpleNamespace(metadata={}, pages=[Page()])
    monkeypatch.setitem(sys.modules, "pypdf", fake)


def test_attachments_keep_the_published_names_and_refuse_a_path():
    got = pcgn.attachments(content("Albania_Toponymic_Factfile.pdf"))
    assert got[0]["file"] == "Albania_Toponymic_Factfile.pdf"
    assert got[0]["title"] == "Albania_Toponymic_Factfile: toponymic factfile"
    with pytest.raises(pcgn.PcgnProblem):
        pcgn.attachments(content("../evil.pdf"))
    with pytest.raises(pcgn.PcgnProblem):
        pcgn.attachments(content("A.pdf", "A.pdf"))


def test_fetch_stores_indexes_cites_and_resumes(tmp_path, fake_pypdf):
    dest, web = tmp_path / "pcgn", tmp_path / "web"
    hosts = Hosts(content("Albania_Toponymic_Factfile.pdf", "Algeria_Toponymic_Factfile.pdf"))
    counts = pcgn.fetch(hosts, dest, web_root=web, now=lambda: "2026-10-20T10:00:00+00:00", log=lambda *_: None)
    assert counts == {"held": 0, "fetched": 2, "failed": 0}
    rows = list(csv.DictReader(io.open(dest / pcgn.INDEX, encoding="utf-8"), delimiter="\t"))
    assert [r["file"] for r in rows] == ["pdf/Albania_Toponymic_Factfile.pdf", "pdf/Algeria_Toponymic_Factfile.pdf"]
    assert rows[0]["sha256"] == hashlib.sha256(PDF).hexdigest() and rows[0]["bytes"] == str(len(PDF))
    assert rows[0]["cite"] == f"web:{hashlib.sha256(PDF).hexdigest()[:snapshot.SHA_DIGITS]}"
    assert snapshot.load_web(rows[0]["cite"][4:], web)["text"].startswith("[page 1]")
    assert (dest / "PAGE").read_text(encoding="utf-8").startswith(pcgn.PAGE + "\tweb:")

    again = Hosts(hosts.listing)
    counts = pcgn.fetch(again, dest, web_root=web, log=lambda *_: None)
    assert counts == {"held": 2, "fetched": 0, "failed": 0}
    assert again.calls == [pcgn.API, pcgn.PAGE]          # no PDF requested twice


def test_a_pdf_fetched_without_pypdf_is_cited_on_the_next_run(tmp_path, monkeypatch):
    dest, web = tmp_path / "pcgn", tmp_path / "web"
    monkeypatch.setitem(sys.modules, "pypdf", None)          # import fails
    pcgn.fetch(Hosts(content("Albania_Toponymic_Factfile.pdf")), dest, web_root=web, log=lambda *_: None)
    assert pcgn.load_index(dest).popitem()[1]["cite"] == ""

    class Page:
        def extract_text(self):
            return "text"

    fake = types.ModuleType("pypdf")
    fake.PdfReader = lambda _s: types.SimpleNamespace(metadata={}, pages=[Page()])
    monkeypatch.setitem(sys.modules, "pypdf", fake)
    pcgn.fetch(Hosts(content("Albania_Toponymic_Factfile.pdf")), dest, web_root=web, log=lambda *_: None)
    assert pcgn.load_index(dest).popitem()[1]["cite"].startswith("web:")


def test_a_new_edition_under_the_same_name_moves_the_old_aside(tmp_path, fake_pypdf):
    dest, web = tmp_path / "pcgn", tmp_path / "web"
    pcgn.fetch(Hosts(content("Egypt_Toponymic_Factfile.pdf")), dest, web_root=web, log=lambda *_: None)
    newer = content("Egypt_Toponymic_Factfile.pdf")
    item = newer["details"]["attachments"][0]
    item["url"] = item["url"].replace("/media/0", "/media/f")

    class Newer(Hosts):
        def get(self, url, **kw):
            got = super().get(url, **kw)
            if url == item["url"]:
                got.content = PDF + b" 2026"
            return got

    item["file_size"] = len(PDF) + 5
    pcgn.fetch(Newer(newer), dest, web_root=web, log=lambda *_: None)
    rows = pcgn.load_index(dest)
    assert sorted(r["file"] for r in rows.values()) == [
        "pdf/Egypt_Toponymic_Factfile.pdf", f"superseded/{hashlib.sha256(PDF).hexdigest()[:16]}_Egypt_Toponymic_Factfile.pdf"]
    assert (dest / "pdf/Egypt_Toponymic_Factfile.pdf").read_bytes() == PDF + b" 2026"
    assert (dest / "superseded").iterdir().__next__().read_bytes() == PDF


# ------------------------------------------------------------------ the first-level extraction's helpers

def test_coordinates_in_every_notation_the_factfiles_use():
    def pair(text):
        return [(round(a, 4), round(b, 4)) for a, b, _, _ in pcgn.parse_coords(text)]

    assert pair("Al Manşūrah (31° 02’ 11” N 031° 22’ 50” E)") == [(31.0364, 31.3806)]
    assert pair("8°34’48”S 13°39’51”E") == [(-8.58, 13.6642)]                 # south
    assert pair("27°52′15″N 00°58′04″W") == [(27.8708, -0.9678)]              # west
    assert pair("13˚47′10′′N 046˚08′30′′E") == [(13.7861, 46.1417)]           # ring degree, doubled primes
    assert pair("Al Kufrah (24°02'N  21°30'E)") == [(24.0333, 21.5)]          # no seconds
    assert pair("Dakar (14:43:25 N, 17:27:19 W)") == [(14.7236, -17.4553)]    # colons
    assert pair("Centre-point 38 35N 23 01E") == [(38.5833, 23.0167)]         # degrees and minutes only
    assert pair('48° 28\' 58"N 135° 05° 02"E') == [(48.4828, 135.0839)]       # Russia's degree for minutes
    assert pair('021°15\' 00"E 13° 30\' 00" N') == []                          # a longitude first pairs with nothing
    name, coords = pcgn.strip_coords('Khatlon - 37° 50\' 00" N 069° 00\' 00" E')
    assert name == "Khatlon" and coords == [(37.833333, 69.0)]


def test_footnote_markers_and_numbering_are_stripped_from_names():
    assert pcgn.clean_name("Dande/Caxito7")[0] == "Dande/Caxito"
    name, coords, notes = pcgn.clean_name("2. Al Baḩr al Aḩmar (Red Sea)19 (25° 24’ 00” N 033° 12’ 00” E)")
    assert name == "Al Baḩr al Aḩmar (Red Sea)" and coords == [(25.4, 33.2)] and "19" in notes[0]
    assert pcgn.clean_name("1 1 . Makkah (Mecca)")[0] == "Makkah (Mecca)"
    assert pcgn.clean_name("7 Dande/Caxito")[0] == "Dande/Caxito"           # a marker drawn ahead of its word
    assert pcgn.clean_name("Ad Dawḩah (Doha) 12")[0] == "Ad Dawḩah (Doha)"
    assert pcgn.outside_brackets("Al Baḩr al Aḩmar (Red Sea)") == ("Al Baḩr al Aḩmar", ["Red Sea"])
    assert pcgn.strip_footnotes("NL-BQ3")[0] == "NL-BQ"                      # which is why codes never pass here


def test_visual_arabic_is_put_in_reading_order_with_lam_alef_kept_whole():
    # glyphs as drawn, left to right; `لا` is one lam-alef glyph whose text is already logical
    assert pcgn.logical_order(["ر", "ض", "خ", "لا", "ا"]) == "الاخضر"
    assert pcgn.logical_order(["ر", "ض", "خ", "لا", "ا", " ", "ل", "ب", "ج", "ل", "ا"]) == "الجبل الاخضر"
    assert pcgn.logical_order(["ل", "ب", "ج", "ل", "ا"]) == "الجبل"          # separate glyphs reverse
    # a Latin run keeps its order inside a right-to-left line; in a left-to-right line the Arabic run turns
    assert pcgn.logical_order(list("ARA ") + ["ة", "ي", "ب", "ر", "ع", "ل", "ا"], rtl=True) == "العربية ARA"
    assert pcgn.logical_order(list("Full form: ") + ["ة", "ي", "ب", "ر", "ع", "ل", "ا"]) == "Full form: العربية"


def _frag(x, end, text, order, y=100.0):
    return pcgn.Frag(x, y, 10.0, text, end, ("لا",) if text == "لا" else tuple(text), order)


def test_arabic_lines_follow_the_stream_in_chunks_placed_by_position():
    # Egypt draws the `ال` of `السكندرية` first, at the right, then the rest from the left
    frags = [_frag(510.7, 516.7, "ل", 1), _frag(516.6, 518.7, "ا", 2), _frag(479.7, 487.2, "ةي", 3),
             _frag(485.7, 490.3, "ر", 4), _frag(490.3, 495.7, "د", 5), _frag(495.7, 498.9, "ن", 6),
             _frag(498.9, 510.9, "كس", 7)]
    assert pcgn.logical_order(pcgn._arabic_tokens(frags)) == "السكندرية"
    # Mauritania draws the `آ` of `آدرار` first and a space after the word, outside its letters
    frags = [_frag(244.8, 247.1, "آ", 1), _frag(229.6, 234.7, "ر", 2), _frag(234.8, 237.1, "ا", 3),
             _frag(237.1, 242.2, "ر", 4), _frag(242.0, 245.7, "د", 5), _frag(246.8, 249.4, " ", 6)]
    assert pcgn.logical_order(pcgn._arabic_tokens(frags)) == "آدرار"
    # Egypt's zero-width dot mapped to `ز` beside a zero-width `ر` is the letter `ز`
    frags = [_frag(497.6, 501.4, "ة", 1), _frag(502.9, 502.9, "ز", 2), _frag(505.7, 505.6, "ر", 3),
             _frag(499.9, 507.1, "ي", 4), _frag(507.1, 514.1, "ج", 5), _frag(514.2, 516.6, "ل", 6),
             _frag(516.6, 518.7, "ا", 7)]
    assert pcgn.logical_order(pcgn._arabic_tokens(frags)) == "الجيزة"


def test_a_line_of_fragments_drops_footnote_markers_and_overprinted_spaces():
    frags = [pcgn.Frag(10, 100, 10, "Dande/Caxito", 70, tuple("Dande/Caxito"), 1),
             pcgn.Frag(70, 103, 6, "7", 73, ("7",), 2)]
    lines, markers = pcgn.frag_lines(frags)
    assert lines == ["Dande/Caxito"] and markers == ["7"]
    frags = [_frag(131.0, 137.7, "ل", 1), _frag(131.1, 134.6, " ", 2), _frag(137.8, 153.0, "بجلا", 3)]
    assert pcgn.frag_lines(frags)[0] == ["الجبل"]


def test_keys_and_headers_are_read_as_roles():
    assert pcgn.key_role("Lon g form na me") == "long_form"                 # letters drawn apart
    assert pcgn.key_role("Long form name in Arabic Script") == "long_form_script"
    assert pcgn.key_role("14 ISO 3166-2 code") == "iso"
    assert pcgn.key_role("Name of administrative centre in Arabic Script") == "centre_script"
    assert pcgn.key_role("Centre") == "centre"
    assert pcgn.key_role("Variant names of centre") == "other"
    assert pcgn.key_role("Country name") is None
    assert pcgn.column_role("ISO 3166-2 code") == "iso"
    assert pcgn.column_role("PPLA Arabic name") == "centre_script"
    assert pcgn.column_role("PPLA location") == "centre_coords"
    assert pcgn.column_role("Approximate centre point of state") == "unit_coords"
    assert pcgn.column_role("ADM1 Arabic long-form name") == "long_form_script"
    assert pcgn.column_role("Administrative centre (PPLA) French name [variant names for reference]") == "centre"
    assert pcgn.column_role("ADM1 name (romanized Arabic)") == "name_bgn"
    assert pcgn.column_role("ADM1 Serbian Roman") == "name"
    assert pcgn.column_role("ADM2s PCGN recommended names") == "adm2"


def test_a_printed_code_is_corrected_only_where_the_ruling_is_written():
    a2 = {"EG": "EGY"}
    assert pcgn._fix_code("EGY", "AG-ALX", a2)[:2] == ("AG-ALX", "EG-ALX")
    assert pcgn._fix_code("EGY", "EG-DK", a2) == ("EG-DK", "", "")
    printed, fixed, note = pcgn._fix_code("EGY", "AG-XYZ", a2)
    assert fixed == "" and "not the factfile's country" in note
    assert pcgn._fix_code("AGO", "N/A", {"AO": "AGO"})[:2] == ("", "")


def test_the_join_is_on_codes_and_never_on_a_name():
    def card(code, parent, iso="", cross="", former=""):
        return {"code": code, "level": "1", "parent": parent, "iso3166_2": iso, "crosswalk_key": cross,
                "iso_candidate": "", "former_codes": former}

    cards = pcgn.CardIndex([card("EGY.13_1", "EGY"), card("EGY.1_1", "EGY", "EG-DK", "EG-DK"),
                            card("EE-37", "EST", cross="EE-37"), card("BF-02", "BFA", "BF-02", former="BFA.2_1")],
                           renamed={"EE-OLD": "EE-37"})
    assert cards.join("EG-DK") == ("EGY.1_1", "iso3166_2")
    assert cards.join("EE-37") == ("EE-37", "crosswalk_key")
    assert cards.join("EE-OLD") == ("EE-37", "renamed->crosswalk_key")
    assert cards.join("BFA.2_1") == ("BF-02", "former_codes")
    assert cards.join("EG-LX") == ("", "no card carries the code")       # Luxor's card has no ISO code: no join
    assert cards.join("") == ("", "no code")
    assert cards.join("Al Uqşur") == ("", "no card carries the code")    # a name is never a key


def test_a_row_without_a_code_points_at_a_card_for_a_person_and_is_not_joined():
    class Notes:
        def for_code(self, code):
            return {"BHR.1_1": {"placeEng": "Capital Governorate"}, "BHR.3_1": {"placeEng": "Al Janūbīyah"}}.get(code, {})

    cards = pcgn.CardIndex([{"code": c, "level": "1", "parent": "BHR"} for c in ("BHR.1_1", "BHR.3_1")])
    row = {"name": "Al Janūbīyah", "country_iso3": "BHR", "iso3166_2": ""}
    assert pcgn.name_pointer(row, cards, Notes()) == "BHR.3_1"
    assert cards.join(row["iso3166_2"])[0] == ""


def test_script_folding_for_the_comparison():
    assert pcgn.fold_script("الإسكندرية") == pcgn.fold_script("الاسكندريه")
    assert pcgn.fold_script("کابل") == pcgn.fold_script("كابل")
    assert pcgn.fold_script("مُحَافَظَة  الدقهلية") == "محافظه الدقهليه"
    assert pcgn.parse_capital_coord("24.1, 46.7 / 21.4, 39.8") == [(24.1, 46.7), (21.4, 39.8)]
