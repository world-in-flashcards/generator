"""Storing a page a reader found, so what it quotes stays checkable.

No test reaches the network: an HTTP response is a small fake, and the two Wikipedia calls are
replaced where they are looked up. Everything else - the mirror's catalogue, the indexes, the
applier's page lookup - is the real code over files in a temporary directory.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import sys
import types
from pathlib import Path

import pytest

from src import attribution, mirror, notedata, reading, snapshot, textmask

PAGE = (b'<html><head><title>Census 2021 | Statistics Office</title>'
        b'<style>.x{color:red}</style><script>var hidden = "not text";</script></head>'
        b'<body><h1>Regional results</h1><p>The seat of the region is Kuressaare.</p>'
        b'<ul><li>Area: 2,673 km&sup2;</li></ul></body></html>')


class Response:
    def __init__(self, body: bytes, kind: str = "text/html; charset=utf-8", url: str = ""):
        self.body, self.url = body, url
        self.headers = {"Content-Type": kind}
        self.encoding = "utf-8" if "charset" in kind else None

    def raise_for_status(self):
        pass

    def iter_content(self, size):
        for start in range(0, len(self.body), size):
            yield self.body[start:start + size]


class Http:
    def __init__(self, response):
        self.response, self.calls = response, 0

    def get(self, url, **kwargs):
        self.calls += 1
        self.response.url = self.response.url or url
        return self.response


# ---------------------------------------------------------------------------- which store

@pytest.mark.parametrize("url, expected", [
    ("https://en.wikipedia.org/wiki/Baikonur_Cosmodrome", ("en", "Baikonur Cosmodrome", None)),
    ("https://fr.m.wikipedia.org/wiki/C%C3%B4te_d%27Ivoire", ("fr", "Côte d'Ivoire", None)),
    ("https://en.wikipedia.org/w/index.php?curid=32408", ("en", "", 32408)),
    ("https://en.wikipedia.org/w/index.php?title=Vatican_City&oldid=1", ("en", "Vatican City", None)),
    ("https://www.stat.ee/en/find-statistics", None),
    ("https://en.wikipedia.org/", None),
])
def test_a_wikipedia_article_is_told_from_any_other_page(url, expected):
    assert snapshot.wikipedia_page(url) == expected


# ---------------------------------------------------------------------------- any other page

def test_a_page_is_stored_as_its_visible_text_and_cited_by_its_content(tmp_path):
    got = snapshot.store_web("https://stat.example/saare", "EE-74", "capital of Saare",
                             root=tmp_path, http=Http(Response(PAGE)), now="2026-09-25T10:00:00+00:00")
    sha = hashlib.sha256(PAGE).hexdigest()[:16]
    assert got["cite"] == f"web:{sha}" and got["stored"]
    record = snapshot.load_web(sha, tmp_path)
    assert record["title"] == "Census 2021 | Statistics Office"
    assert "The seat of the region is Kuressaare." in record["text"]
    assert "Area: 2,673 km²" in record["text"]
    assert "hidden" not in record["text"] and "color:red" not in record["text"]
    assert (tmp_path / f"{sha}.raw").read_bytes() == PAGE
    rows = list(csv.DictReader(io.open(tmp_path / "index.tsv", encoding="utf-8"), delimiter="\t"))
    assert rows[0]["sha"] == sha and rows[0]["scope"] == "EE-74"


def test_only_the_documents_own_title_counts_not_an_svg_logos():
    """Found on GOV.UK: its logo is an inline SVG with a <title> of its own, and the stored title
    read `... - GOV.UKGOV.UK` until the first title was the only one taken."""
    title, text = snapshot.html_text(b"<html><head><title>Crown Dependencies - GOV.UK</title></head>"
                                     b"<body><svg><title>GOV.UK</title></svg><p>Jersey</p></body></html>")
    assert title == "Crown Dependencies - GOV.UK" and text == "Jersey"


def test_the_same_content_is_the_same_cite_and_is_not_stored_twice(tmp_path):
    first = snapshot.store_web("https://stat.example/a", "", "", root=tmp_path, http=Http(Response(PAGE)))
    again = snapshot.store_web("https://stat.example/a", "", "", root=tmp_path, http=Http(Response(PAGE)))
    assert first["cite"] == again["cite"] and not again["stored"]
    assert len((tmp_path / "index.tsv").read_text(encoding="utf-8").splitlines()) == 2


def test_a_changed_page_is_a_new_cite_and_the_old_one_still_resolves(tmp_path):
    old = snapshot.store_web("https://stat.example/a", "", "", root=tmp_path, http=Http(Response(PAGE)))
    new = snapshot.store_web("https://stat.example/a", "", "", root=tmp_path,
                             http=Http(Response(PAGE.replace(b"Kuressaare", b"Kuresaare"))))
    assert old["cite"] != new["cite"]
    assert "Kuressaare" in snapshot.load_web(old["cite"][4:], tmp_path)["text"]


@pytest.mark.parametrize("url, response, message", [
    ("ftp://stat.example/a", Response(PAGE), "not an http(s) URL"),
    ("https://stat.example/a.png", Response(b"\x89PNG....", "image/png"), "only HTML, PDF, XML and plain text"),
    ("https://stat.example/a.xml", Response(b"<a><b>", "application/xml"), "not well-formed XML"),
    ("https://stat.example/a", Response(b"<html><body><script>x</script></body></html>"), "no text"),
])
def test_a_page_nobody_can_quote_from_is_refused(tmp_path, url, response, message):
    with pytest.raises(snapshot.SnapshotError, match=re.escape(message)):
        snapshot.store_web(url, "", "", root=tmp_path, http=Http(response))


PDF = b"%PDF-1.5\n%\xe2\xe3\xcf\xd3\n12 0 obj\n<</Type/XObject/Subtype/Image/Filter/DCTDecode>>\nstream\n\xff\xd8"


@pytest.mark.parametrize("kind", ["text/html", "text/html; charset=utf-8", "", "application/octet-stream"])
def test_a_pdf_is_read_as_a_pdf_whatever_type_the_server_declares(tmp_path, monkeypatch, kind):
    """2026-10-08: the Zaporozhye symbols law, a PDF served as text/html, was stored as its binary
    decoded as HTML (web:c62496b0379e8d76). The bytes' signature is read before the declared type."""
    read = []
    monkeypatch.setattr(snapshot, "pdf_text", lambda raw, *_: read.append(raw) or ("Law 132", "Article 1"))
    rec = snapshot.store_web("https://gov.example/docs/download/132.pdf", "UA-23", "symbols law",
                             root=tmp_path, http=Http(Response(PDF, kind)))
    assert read == [PDF]
    stored = snapshot.load_web(rec["cite"][4:], tmp_path)
    assert stored["title"] == "Law 132" and stored["text"] == "Article 1"


class Page:
    def __init__(self, text: str = ""):
        self.text = text

    def extract_text(self):
        return self.text


def _pdfium(monkeypatch, sizes, rendered):
    """pypdfium2 as the suite sees it without `--with pypdfium2`: one page a size in points, each
    rendered to a blank picture, the scale it was asked for recorded."""
    from PIL import Image

    class Bitmap:
        def __init__(self, width, height):
            self.size = (round(width), round(height))

        def to_pil(self):
            return Image.new("RGB", self.size, "white")

    class PdfPage:
        def __init__(self, size):
            self.size = size

        def get_size(self):
            return self.size

        def render(self, scale):
            rendered.append(scale)
            return Bitmap(self.size[0] * scale, self.size[1] * scale)

    class Document:
        def __init__(self, raw):
            self.pages = [PdfPage(size) for size in sizes]

        def __iter__(self):
            return iter(self.pages)

        def close(self):
            rendered.append("closed")

    monkeypatch.setitem(sys.modules, "pypdfium2", types.SimpleNamespace(PdfDocument=Document))
    monkeypatch.setattr("importlib.metadata.version", lambda name: f"{name}-v")


def _scanned_pdf(monkeypatch, pages):
    """pypdf as the suite sees it without `--with pypdf`: a reader handing back ``pages``."""
    import types

    fake = types.ModuleType("pypdf")
    fake.PdfReader = lambda stream: types.SimpleNamespace(metadata={}, pages=pages)
    monkeypatch.setitem(__import__("sys").modules, "pypdf", fake)


# What RapidOCR found on page 4 of the Zaporozhye law, justified type read a word or two at a time.
FOUND = [([[497, 1037], [900, 1037], [900, 1096], [497, 1096]], "1.Официальное", 0.99),
         ([[1438, 1039], [1650, 1039], [1650, 1096], [1438, 1096]], "Герба", 0.73),
         ([[978, 1044], [1400, 1044], [1400, 1091], [978, 1091]], "использование", 0.99),
         ([[348, 1112], [1800, 1112], [1800, 1163], [348, 1163]], "осуществляется путем помещения", 0.99),
         ([[600, 1300], [700, 1300], [700, 1340], [600, 1340]], "   ", 0.6)]


def test_ocr_lines_joins_the_pieces_of_one_line_of_print_left_to_right():
    assert snapshot.ocr_lines(FOUND) == ["1.Официальное использование Герба", "осуществляется путем помещения"]


def _box(left, top, right, text, height=40):
    return ([[left, top], [right, top], [right, top + height], [left, top + height]], text, 0.99)


def test_a_page_in_two_columns_is_read_a_column_at_a_time():
    """2026-10-10: Niger's 2025 charter (web:f8d6d9a4035e6b8e) is set in two columns, and its
    article 12 came back interleaved line by line with the column beside it. A heading across the
    gutter is read in its place; between headings the left column runs to its foot first."""
    found = [_box(100, 50, 1900, "JOURNAL OFFICIEL"),
             _box(100, 200, 950, "Art. 11 : Tout acte portant"), _box(1050, 200, 1900, "Art. 12 : Les langues"),
             _box(100, 260, 950, "atteinte a la forme"), _box(1050, 260, 1900, "parlees du Niger sont"),
             _box(100, 320, 950, "republicaine est un crime."), _box(1050, 320, 1900, "le Hausa."),
             _box(100, 400, 1900, "Chapitre IV : Des libertes"),
             _box(100, 480, 950, "Art. 13 : left"), _box(1050, 480, 1900, "Art. 14 : right"),
             _box(100, 540, 950, "left 2"), _box(1050, 540, 1900, "right 2"),
             _box(100, 600, 950, "left 3"), _box(1050, 600, 1900, "right 3")]
    assert snapshot.ocr_lines(found) == [
        "JOURNAL OFFICIEL",
        "Art. 11 : Tout acte portant", "atteinte a la forme", "republicaine est un crime.",
        "Art. 12 : Les langues", "parlees du Niger sont", "le Hausa.",
        "Chapitre IV : Des libertes",
        "Art. 13 : left", "left 2", "left 3", "Art. 14 : right", "right 2", "right 3"]


def test_a_single_column_of_justified_type_is_not_split_at_a_chance_gap():
    """Justified lines read a word or two at a time leave gaps; two lines sharing one is no gutter,
    and neither is a line whose words happen to straddle the middle with nothing across it."""
    found = [_box(100, 100, 500, "6) на"), _box(1100, 100, 1900, "бланках правовых"),
             _box(100, 160, 500, "актов, принимаемых"), _box(1100, 160, 1900, "Губернатором,"),
             _box(100, 220, 1900, "Администрацией Губернатора и Правительства Запорожской области,"),
             _box(100, 280, 1900, "государственными органами Запорожской области и должностными лицами")]
    assert snapshot.ocr_lines(found) == [
        "6) на бланках правовых", "актов, принимаемых Губернатором,",
        "Администрацией Губернатора и Правительства Запорожской области,",
        "государственными органами Запорожской области и должностными лицами"]


def test_a_scanned_pdf_served_as_html_is_refused_without_ocr_not_stored_as_page_markers(tmp_path, monkeypatch):
    """The Zaporozhye PDF is six scanned pages with no text layer. pypdf gives each page an empty
    string, which once came out as six bare `[page N]` lines: text, but nothing to quote."""
    _scanned_pdf(monkeypatch, [Page(), Page()])
    with pytest.raises(snapshot.SnapshotError, match=re.escape("no text layer (a scan of 2 page(s))")):
        snapshot.store_web("https://gov.example/docs/download/132.pdf", "", "", root=tmp_path,
                           http=Http(Response(PDF, "text/html")))
    assert not list(tmp_path.iterdir())


def test_a_scanned_pdf_is_read_by_ocr_when_asked_and_marked_as_ocr(tmp_path, monkeypatch):
    """Each page is rendered whole and the render read, not the pictures in it: NANPA's PL-236
    (web:f59be361ee128bf7) paints its page as a tiling pattern, which pypdf's `page.images` missed."""
    _scanned_pdf(monkeypatch, [Page(), Page()])
    rendered, seen = [], []
    _pdfium(monkeypatch, [(612, 792), (612, 792)], rendered)
    engine = lambda array, use_cls: (seen.append((array.shape, use_cls)) or FOUND, None)
    monkeypatch.setattr(snapshot, "_ocr_engine",
                        lambda script, models_dir: (snapshot._rapidocr_reader(engine), f"RapidOCR with {script}"))
    rec = snapshot.store_web("https://gov.example/docs/download/132.pdf", "UA-23", "symbols law",
                             root=tmp_path, http=Http(Response(PDF, "text/html")), ocr="cyrillic")
    assert rendered == [300 / 72, 300 / 72, "closed"]
    assert seen == [((3300, 2550, 3), False)] * 2         # a letter page at 300 dpi; no angle classifier
    text = snapshot.load_web(rec["cite"][4:], tmp_path)["text"].split("\n")
    assert text[0] == ("[OCR of the pages rendered at 300 dpi by pypdfium2 pypdfium2-v, read by RapidOCR "
                       "with cyrillic, not the publisher's text: check a quote against the PDF itself]")
    assert text[1:] == ["[page 1]", "1.Официальное использование Герба", "осуществляется путем помещения",
                        "[page 2]", "1.Официальное использование Герба", "осуществляется путем помещения"]


def test_a_poster_sized_page_is_rendered_no_larger_than_the_cap(monkeypatch):
    rendered = []
    _pdfium(monkeypatch, [(5000, 2000)], rendered)
    monkeypatch.setattr(snapshot, "_ocr_engine", lambda script, models_dir: (lambda image: [str(image.size)], "x"))
    pages, _ = snapshot.ocr_pages(PDF, "latin")
    assert rendered[0] == snapshot.OCR_MAX_PX / 5000 and pages == ["(6000, 2400)"]


def test_ocr_without_pypdfium2_says_to_add_it(monkeypatch):
    monkeypatch.setitem(sys.modules, "pypdfium2", None)
    with pytest.raises(snapshot.SnapshotError, match="--with pypdfium2"):
        snapshot.ocr_pages(PDF, "latin")


def test_an_unknown_ocr_script_is_refused():
    with pytest.raises(snapshot.SnapshotError, match="not one of latin, arabic, armenian"):
        snapshot._ocr_engine("klingon", None)


def _tesseract_ok(monkeypatch, made):
    """tesserocr as the pinned wheel presents itself, recording the API it is asked for."""
    class Api:
        def __init__(self, path, lang, psm):
            made.append((path, lang, psm))

        def SetImage(self, image):
            made.append(image.mode)

        def GetUTF8Text(self):
            return "Հայաստանի   Հանրապետություն\n\n Արարատ մարզ \n"

    fake = types.SimpleNamespace(__version__=textmask.TESSEROCR_VERSION, PyTessBaseAPI=Api,
                                 tesseract_version=lambda: f"tesseract {textmask.TESSERACT_VERSION}\n leptonica",
                                 PSM=types.SimpleNamespace(AUTO=3, SINGLE_LINE=7))
    monkeypatch.setitem(sys.modules, "tesserocr", fake)
    monkeypatch.setattr(textmask, "ensure_model", lambda script, models: models / "x")


def test_every_script_textmask_reads_can_be_ocrd_and_no_other(tmp_path, monkeypatch):
    with pytest.raises(snapshot.SnapshotError, match="not one of"):
        snapshot._ocr_engine("ogham", tmp_path)
    monkeypatch.setattr(textmask, "SCRIPT_MODELS", {**textmask.SCRIPT_MODELS, "ogham": textmask.SCRIPT_MODELS["armenian"]})
    assert "ogham" in snapshot.ocr_scripts()                    # a recogniser textmask gains is offered at once
    assert snapshot.ocr_scripts()[0] == "latin" and {"armenian", "cyrillic"} <= set(snapshot.ocr_scripts())


def test_a_tesseract_script_is_read_a_whole_page_at_a_time_by_tesseract(tmp_path, monkeypatch):
    """2026-10-10: Tesseract's own layout analysis (`PSM.AUTO`) on the page, with the model
    `src.textmask` pins for the script; its lines come back top to bottom, blank ones dropped."""
    from PIL import Image

    made = []
    _tesseract_ok(monkeypatch, made)
    read, name = snapshot._ocr_engine("armenian", tmp_path)
    assert made == [(str(tmp_path / textmask.TESSDATA_DIR), "hye", 3)]
    assert name == f"Tesseract {textmask.TESSERACT_VERSION} with tesseract-hye"
    assert read(Image.new("L", (800, 800), 255)) == ["Հայաստանի Հանրապետություն", "Արարատ մարզ"]
    assert made[-1] == "RGB"
    read, _ = snapshot._ocr_engine("khmer", tmp_path)
    assert made[-1] == (str(tmp_path / textmask.TESSDATA_DIR), "script/Khmer", 3)


def test_a_tesseract_script_without_the_pinned_wheel_says_how_to_get_it(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "tesserocr", None)
    monkeypatch.setattr(textmask, "ensure_model", lambda script, models: models / "x")
    with pytest.raises(snapshot.SnapshotError) as caught:
        snapshot._ocr_engine("georgian", tmp_path)
    message = str(caught.value)
    assert ("--with pypdf --with pypdfium2 --with data/ocr_models/tesserocr-2.10.0-cp313-cp313-win_amd64.whl"
            in message)
    assert "python -m src.snapshot URL --ocr SCRIPT" in message and "rapidocr" not in message


def test_the_install_hint_names_the_wheel_textmask_pins():
    assert textmask.TESSEROCR_WHEEL.rsplit("/", 1)[1] in snapshot.OCR_INSTALL


def test_a_stored_page_is_read_again_offline_under_the_same_cite(tmp_path, monkeypatch):
    """web:c62496b0379e8d76 was stored as its binary before the signature was read first: the
    bytes it was stored from are re-read, nothing fetched, and the cite stays what it pinned."""
    sha = hashlib.sha256(PDF).hexdigest()
    (tmp_path / f"{sha[:16]}.raw").write_bytes(PDF)
    (tmp_path / f"{sha[:16]}.json").write_text(json.dumps(
        {"sha": sha[:16], "sha256": sha, "url": "https://gov.example/132.pdf", "content_type": "text/html",
         "title": "", "text": "%PDF-1.5 garbage"}), encoding="utf-8")
    _scanned_pdf(monkeypatch, [Page("Article 1")])
    got = snapshot.reread_web(sha[:16], tmp_path, now="2026-10-10T12:00:00+00:00")
    record = snapshot.load_web(sha[:16], tmp_path)
    assert got["cite"] == f"web:{sha[:16]}"
    assert record["text"] == "[page 1]\nArticle 1" and record["reread"] == "2026-10-10T12:00:00+00:00"
    assert record["url"] == "https://gov.example/132.pdf"
    (tmp_path / f"{sha[:16]}.raw").write_bytes(PDF + b"x")
    with pytest.raises(snapshot.SnapshotError, match="not the bytes"):
        snapshot.reread_web(sha[:16], tmp_path)


LIST_ONE = ("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<ISO_4217 Pblshd=\"2026-01-01\"><CcyTbl>"
            "<CcyNtry><CtryNm>ARUBA</CtryNm><CcyNm>Aruban Florin</CcyNm><Ccy>AWG</Ccy><CcyNbr>533</CcyNbr>"
            "<CcyMnrUnts>2</CcyMnrUnts></CcyNtry>"
            "<CcyNtry><CtryNm>SAINT HELENA, ASCENSION AND\n  TRISTAN DA CUNHA</CtryNm><CcyNm>Saint Helena "
            "Pound</CcyNm><Ccy>SHP</Ccy></CcyNtry>"
            "<CcyNtry><CtryNm>ANTARCTICA</CtryNm><CcyNm IsFund=\"true\">No universal currency</CcyNm></CcyNtry>"
            "</CcyTbl></ISO_4217>").encode("utf-8")


def test_an_xml_document_is_stored_one_record_to_a_line(tmp_path):
    """ISO 4217 List One is published as XML only, which stored as one blob gives a reader no
    currency to cite. Each entry keeps its country and code on one quotable line."""
    for kind in ("application/xml", "text/xml; charset=utf-8"):
        rec = snapshot.store_web("https://www.six-group.com/list-one.xml", "ABW", "currency",
                                 root=tmp_path / kind[:8], http=Http(Response(LIST_ONE, kind)))
        stored = snapshot.load_web(rec["cite"][4:], tmp_path / kind[:8])
        lines = stored["text"].split("\n")
        assert stored["title"] == "ISO_4217"
        assert lines[0] == "ISO_4217 Pblshd=2026-01-01"
        assert "CcyNtry: CtryNm=ARUBA; CcyNm=Aruban Florin; Ccy=AWG; CcyNbr=533; CcyMnrUnts=2" in lines
        assert ("CcyNtry: CtryNm=SAINT HELENA, ASCENSION AND TRISTAN DA CUNHA; CcyNm=Saint Helena Pound; "
                "Ccy=SHP") in lines
        assert "CcyNtry: CtryNm=ANTARCTICA; CcyNm=No universal currency (IsFund=true)" in lines


def test_an_oversized_page_is_refused_before_it_is_stored(tmp_path, monkeypatch):
    monkeypatch.setattr(snapshot, "MAX_BYTES", 100)
    with pytest.raises(snapshot.SnapshotError, match="over 100 bytes"):
        snapshot.store_web("https://stat.example/a", "", "", root=tmp_path, http=Http(Response(PAGE)))
    assert not list(tmp_path.glob("*.json"))


# ---------------------------------------------------------------------------- Wikipedia

def _mirror(root: Path) -> None:
    (root / "en").mkdir(parents=True)
    (root / "en" / "10.json").write_text(json.dumps(
        {"wiki": "en", "title": "Uusimaa", "pageid": 10, "revid": 500, "wikitext": "x"}), encoding="utf-8")
    with io.open(root / "index.tsv", "w", encoding="utf-8", newline="") as h:
        w = csv.writer(h, delimiter="\t", lineterminator="\n")
        w.writerow(["code", "wiki", "title", "pageid", "revid", "file", "kind"])
        w.writerow(["FI-18", "en", "Uusimaa", "10", "500", "en/10.json", "region"])


def test_a_page_the_mirror_holds_is_never_fetched_again(tmp_path, monkeypatch):
    """Refetching would overwrite the file every `#why` citing the stored revision relies on."""
    _mirror(tmp_path)
    monkeypatch.setattr("src.wikipedia.page_info",
                        lambda http, wiki, titles: {titles[0]: {"title": "Uusimaa", "pageid": 10}})

    def never(*args, **kwargs):
        raise AssertionError("fetched a page the mirror already holds")
    monkeypatch.setattr("src.wikipedia.page_contents", never)
    by_title = snapshot.store_wikipedia("en", "Uusimaa", None, "", "", root=tmp_path, http=object())
    by_id = snapshot.store_wikipedia("en", "", 10, "", "", root=tmp_path, http=object())
    assert by_title["cite"] == by_id["cite"] == "wiki:en:10@500"
    assert not by_title["stored"] and not by_id["stored"]


def test_a_page_the_mirror_lacks_is_stored_beside_it_and_indexed_on_its_own(tmp_path, monkeypatch):
    _mirror(tmp_path)
    monkeypatch.setattr("src.wikipedia.page_info", lambda http, wiki, titles: {
        titles[0]: {"title": "Saare County", "pageid": 77, "redirected_from": "Saaremaa County"}})
    monkeypatch.setattr("src.wikipedia.page_contents", lambda http, wiki, ids: {77: {
        "title": "Saare County", "revid": 901, "timestamp": "2026-09-01T00:00:00Z",
        "wikitext": "'''Saare County''' ... its seat is [[Kuressaare]]."}})
    got = snapshot.store_wikipedia("en", "Saaremaa County", None, "EE-74", "capital",
                                   root=tmp_path, http=object(), today="2026-09-25")
    assert got["cite"] == "wiki:en:77@901" and got["stored"]
    assert (tmp_path / "en" / "77.json").exists()
    assert "reader_index.tsv" in mirror.INDEXES
    pages, _ = mirror.catalogue(tmp_path)
    assert pages[("en", "77")]["kind"] == snapshot.READER_KIND
    # and the followup index, which a routine refetch rewrites, was not touched
    assert not (tmp_path / "followup_index.tsv").exists()


# ---------------------------------------------------------------------------- through the applier

@pytest.fixture
def stored_web(tmp_path):
    web = tmp_path / "web"
    got = snapshot.store_web("https://stat.example/saare", "EE-74", "", root=web, http=Http(Response(PAGE)))
    header = list(notedata.COLUMNS) + list(notedata.EXTRA_COLUMNS)
    notes = tmp_path / "regions.tsv"
    row = [""] * len(header)
    row[0] = "EE-74"
    with io.open(notes, "w", encoding="utf-8-sig", newline="") as h:
        w = csv.writer(h, delimiter="\t", lineterminator="\n")
        w.writerow(header)
        w.writerow(row)
    return {"cite": got["cite"], "web": web, "notes": notes, "tmp": tmp_path, "mirror": tmp_path / "wiki"}


def _load(tmp: Path, *rows):
    path = tmp / "rulings.tsv"
    with io.open(path, "w", encoding="utf-8", newline="") as h:
        w = csv.writer(h, delimiter="\t", lineterminator="\n")
        w.writerow(reading.COLUMNS + (reading.READER_COLUMN,))
        w.writerows(rows)
    return reading.load(path)


def test_a_web_cite_is_checked_against_the_stored_text(stored_web):
    (stored_web["mirror"]).mkdir()
    good, problems = _load(stored_web["tmp"],
                           ["EE-74", "capitalEng", "value", "Kuressaare", stored_web["cite"],
                            "The seat of the region is Kuressaare.", "", ""])
    assert not problems
    pages, missing = reading.pages_for(good, stored_web["mirror"], stored_web["web"])
    assert not missing and reading.verify(good, pages, {"EE-74"}) == []

    bad, _ = _load(stored_web["tmp"], ["EE-74", "capitalEng", "value", "Kuressaare",
                                       stored_web["cite"], "Kuressaare is the capital.", "", ""])
    assert "the quote is not in" in reading.verify(bad, pages, {"EE-74"})[0]


def test_a_web_cite_that_was_never_stored_is_refused(stored_web):
    (stored_web["mirror"]).mkdir()
    got, _ = _load(stored_web["tmp"], ["EE-74", "capitalEng", "value", "Kuressaare",
                                       "web:ffffffffffffffff", "x", "", ""])
    _, missing = reading.pages_for(got, stored_web["mirror"], stored_web["web"])
    assert "is not in the web store" in missing[0]


def test_a_render_must_cite_a_wiki_first(stored_web):
    _, problems = _load(stored_web["tmp"], ["EE-74", "placeIPA", "render", "", stored_web["cite"],
                                            "{{IPA|et|ˈsɑːre}}", "", ""])
    assert any("only a wiki can render it" in p for p in problems)


def test_the_reason_carries_a_web_page_address_bare(stored_web):
    (stored_web["mirror"]).mkdir()
    got, _ = _load(stored_web["tmp"], ["EE-74", "capitalEng", "value", "Kuressaare", stored_web["cite"],
                                       "The seat of the region is Kuressaare.", "", ""])
    pages, _ = reading.pages_for(got, stored_web["mirror"], stored_web["web"])
    header, rows = notedata.read_table(stored_web["notes"])
    p = reading.plan(got, header, rows, [], pages, "2026-09-25")
    why = p.changes[0].why
    assert "https://stat.example/saare" in attribution.sources(why)
    assert f"{stored_web['cite']} https://stat.example/saare (Census 2021 | Statistics Office)" in why


def test_a_web_page_is_fetched_only_through_the_robots_obeying_host_table(monkeypatch):
    # A snapshot may be run against a site whose robots.txt disallows it: the tool itself must
    # refuse, not rely on a check run beforehand.
    from src import government

    seen = {}

    def fake_store_web(url, scope, why, http=None, **_):
        seen["http"] = http
        return {"cite": "web:0000000000000000"}

    monkeypatch.setattr(snapshot, "store_web", fake_store_web)
    snapshot.snapshot("https://example.org/page", scope="X", why="test")
    assert isinstance(seen["http"], government.Hosts)


def test_a_page_that_trickles_past_the_deadline_is_refused(tmp_path):
    ticks = iter(range(0, 10_000, 400))
    with pytest.raises(snapshot.SnapshotError, match="still arriving"):
        snapshot.store_web("https://slow.example/p", "X", "why", root=tmp_path,
                           http=Http(Response(PAGE * 3000)), clock=lambda: next(ticks))


def test_a_lone_surrogate_from_a_pdf_is_replaced_and_a_pair_joined():
    # pypdf handed back half a surrogate pair from Guatemala's PCGN factfile (2026-10-20).
    assert snapshot._no_lone_surrogates("a\ud83ab") == "a\ufffdb"
    assert snapshot._no_lone_surrogates("\ud83c\udf0d") == "\U0001F30D"


# --- every cite against its store --------------------------------------------------------


def test_every_kind_of_cite_is_checked_against_its_store(tmp_path):
    import hashlib

    from src import databundle, fotw

    tables, wiki, web, data, flags = (tmp_path / n for n in ("tables", "wikipedia", "web", "evidence", "fotw"))
    for folder in (tables, wiki / "en", web, flags / "BEL"):
        folder.mkdir(parents=True)
    # wiki: a page at its newest revision, a kept revision, a lost one, a page never held, a cite of no revision
    (wiki / "en" / "20.json").write_text('{"revid": 200, "wikitext": "new"}', encoding="utf-8")
    (wiki / "en" / "20@150.json").write_text('{"revid": 150, "wikitext": "old"}', encoding="utf-8")
    # web: a snapshot, a snapshot whose bytes were changed, a compiler's page, a hash no store holds
    page = snapshot.store_raw(b"<p>a page</p>", "https://example.org/a", "", "text/html", None, "X", "why", root=web)
    spoiled = snapshot.store_raw(b"<p>another</p>", "https://example.org/b", "", "text/html", None, "X", "why", root=web)
    (web / f"{spoiled['cite'][4:]}.raw").write_bytes(b"<p>not what was cited</p>")
    raw = b"<html><title>Belgium</title><p>BELGIUM</p></html>"
    sha = fotw.sha16(raw)
    (flags / "BEL" / "be.html").write_bytes(raw)
    (flags / "BEL" / "be.txt").write_text("BELGIUM", encoding="utf-8")
    fotw.write_rows(flags / fotw.INDEX, fotw.COLUMNS, [
        {**dict.fromkeys(fotw.COLUMNS, ""), "url": "https://example.org/be.html", "page": "be", "iso3": "BEL",
         "http_status": "200", "sha16": sha}])
    # data: an evidence bundle; geonames: a dump of two rows
    bundle = databundle.freeze(["a line of evidence"], "BEL", "why", root=data)
    dump = tmp_path / "allCountries.txt"
    dump.write_bytes(b"2802361\tBelgium\n3175395\tItaly\n")
    absent = hashlib.sha256(b"never stored").hexdigest()[:16]
    (tables / "regions.tsv").write_text(
        "code\t#why\n"
        f"BEL\tplaceEng: wiki:en:20@200 ;; note: wiki:en:20@150, wiki:en:20@100, wiki:de:7@70 and wiki:en:20 (no revision)\n"
        f"BEL\tflag1: {page['cite']} {spoiled['cite']} web:{sha} web:{absent} web:{absent} web:zz\n"
        f"BEL\tstatus: data:{bundle} data:{absent} ;; capitalCoord: geonames:2802361 geonames:99\n", encoding="utf-8")

    rows = snapshot.cite_check(tables, mirror_root=wiki, web_root=web, data_root=data,
                               compilers=[(fotw.load_web, flags)], geonames_dump=dump)
    assert {r["cite"]: r["state"] for r in rows} == {
        "wiki:en:20@200": "stored", "wiki:en:20@150": "kept", "wiki:en:20@100": "missing", "wiki:de:7@70": "no page",
        "wiki:en:20": "no revision",
        page["cite"]: "stored", spoiled["cite"]: "bytes differ", f"web:{sha}": "stored", f"web:{absent}": "missing",
        "web:zz": "not a hash",
        f"data:{bundle}": "stored", f"data:{absent}": "missing",
        "geonames:2802361": "stored", "geonames:99": "missing"}
    lost = {r["cite"]: r for r in rows}[f"web:{absent}"]
    assert (lost["kind"], lost["cites"], lost["tables"]) == ("web", 2, "regions.tsv:2")
    lines = snapshot.cite_check_lines(rows)
    assert lines[0] == "wiki: 5 cites of 5 sources; not stored: 3 cites of 3 sources (missing 1, no page 1, no revision 1)"
    assert lines[1] == "web: 6 cites of 5 sources; not stored: 4 cites of 3 sources (bytes differ 1, missing 1, not a hash 1)"
    assert lines[2:] == ["data: 2 cites of 2 sources; not stored: 1 cites of 1 sources (missing 1)",
                         "geonames: 2 cites of 2 sources; not stored: 1 cites of 1 sources (missing 1)"]
    # Without the dump no GeoNames cite can be shown to be stored.
    rows = snapshot.cite_check(tables, mirror_root=wiki, web_root=web, data_root=data,
                               compilers=[(fotw.load_web, flags)], geonames_dump=tmp_path / "none.txt")
    assert {r["state"] for r in rows if r["kind"] == "geonames"} == {"no dump"}


# --- the dataset kinds of cite: an Overture id, a Natural Earth dataset, a Wikidata item ----------------

def _cites(tmp_path, line, **roots):
    tables = tmp_path / "tables"
    tables.mkdir(exist_ok=True)
    (tables / "capital_points.tsv").write_text("code\t#why\nBEL\t" + line + "\n", encoding="utf-8")
    rows = snapshot.cite_check(tables, wiki_rows=[], web_root=tmp_path / "web", data_root=tmp_path / "data",
                               compilers=[], geonames_dump=tmp_path / "none.txt", **roots)
    return {r["cite"]: r["state"] for r in rows}, snapshot.cite_check_lines(rows)


def test_an_overture_cite_is_looked_up_in_the_release_it_names(tmp_path):
    import duckdb

    from src import overture

    a, b, c = (f"{n:08d}-0000-0000-0000-000000000000" for n in (1, 2, 3))
    root = tmp_path / "overture"
    for release, kind, ids in (("2026-01-01.0", "division", [a]), ("2026-02-02.0", "division", [a]),
                               ("2026-02-02.0", "division_area", [b])):
        folder = overture.local_dir(root, release) / f"type={kind}"
        folder.mkdir(parents=True)
        values = ", ".join(f"('{i}')" for i in ids)
        duckdb.connect().execute(f"COPY (SELECT * FROM (VALUES {values}) t(id)) TO '{(folder / 'part.parquet').as_posix()}' "
                                 f"(FORMAT PARQUET)")
    states, lines = _cites(tmp_path, f"overture:{a} (release 2026-01-01.0); overture:{b} (release 2026-01-01.0), "
                                     f"overture:{b} (release 2026-02-02.0) overture:{c} (release 2026-02-02.0) "
                                     f"overture:{a} (release 2025-12-12.0) overture:{b} overture:{c}", overture_root=root)
    assert states == {
        f"overture:{a} (release 2026-01-01.0)": "stored", f"overture:{b} (release 2026-01-01.0)": "missing",
        f"overture:{b} (release 2026-02-02.0)": "stored", f"overture:{c} (release 2026-02-02.0)": "missing",
        f"overture:{a} (release 2025-12-12.0)": "no mirror",          # a release that is not on disk
        f"overture:{b}": "stored", f"overture:{c}": "missing"}        # no release named: any mirrored one
    assert lines == ["overture: 7 cites of 7 sources; not stored: 4 cites of 4 sources (missing 3, no mirror 1)"]
    assert set(_cites(tmp_path, f"overture:{a}", overture_root=tmp_path / "nothing")[0].values()) == {"no mirror"}


def test_a_natural_earth_cite_is_checked_against_the_version_on_disk(tmp_path):
    root = tmp_path / "boundaries"
    (root / "ne_10m_populated_places").mkdir(parents=True)
    (root / "ne_10m_populated_places" / "ne_10m_populated_places.VERSION.txt").write_text("5.1.2\n", encoding="utf-8")
    (root / "ne_10m_lakes").mkdir()
    (root / "ne_10m_lakes" / "ne_10m_lakes.shp").write_bytes(b"x")
    states, lines = _cites(
        tmp_path, 'naturalearth:ne_10m_populated_places 5.1.2 "Brussels"; naturalearth:ne_10m_populated_places 5.1.2 "Gent" '
                  'naturalearth:ne_10m_populated_places 4.0.0 "Gent" naturalearth:ne_10m_populated_places '
                  'naturalearth:ne_10m_lakes naturalearth:ne_10m_lakes 5.1.2 naturalearth:ne_10m_rivers 5.1.2',
        naturalearth_root=root)
    assert states == {"naturalearth:ne_10m_populated_places 5.1.2": "stored",
                      "naturalearth:ne_10m_populated_places 4.0.0": "another version",
                      "naturalearth:ne_10m_populated_places": "stored",
                      "naturalearth:ne_10m_lakes": "stored", "naturalearth:ne_10m_lakes 5.1.2": "version unknown",
                      "naturalearth:ne_10m_rivers 5.1.2": "missing"}
    assert lines == ["naturalearth: 7 cites of 6 sources; not stored: 3 cites of 3 sources "
                     "(another version 1, missing 1, version unknown 1)"]


def test_a_wikidata_cite_is_stored_where_a_pulled_record_of_the_item_is_on_disk(tmp_path):
    root = tmp_path / "pronunciation"
    root.mkdir()
    (root / "items.jsonl").write_text('{"item": "Q31", "labels": {"en": "Belgium"}}\n{"labels": {}, "item": "Q239"}\n',
                                      encoding="utf-8")
    (root / "items_replaced.jsonl").write_text('{"item": "Q1296", "fetched": "2026-01-01T00:00:00Z"}\n', encoding="utf-8")
    states, lines = _cites(tmp_path, "wikidata:Q31 P1705 (nl) `België`; wikidata:Q239 label (en) | wikidata:Q1296 P898 "
                                     "wikidata:Q12994 P36; again wikidata:Q31 P37", wikidata_root=root)
    assert states == {"wikidata:Q31": "stored", "wikidata:Q239": "stored", "wikidata:Q1296": "stored",
                      "wikidata:Q12994": "missing"}
    assert lines == ["wikidata: 5 cites of 4 sources; not stored: 1 cites of 1 sources (missing 1)"]
    assert set(_cites(tmp_path, "wikidata:Q31", wikidata_root=tmp_path / "nothing")[0].values()) == {"no store"}


# ---------------------------------------------------------------------------- a list of addresses

class Clock:
    """Time that moves only when something sleeps or asks the fake web."""

    def __init__(self):
        self.now, self.slept = 0.0, []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


class NetResponse:
    def __init__(self, status, body, headers):
        self.status_code, self.body = status, body
        self.headers = {"Content-Type": "text/html; charset=utf-8", **headers}
        self.encoding = "utf-8"

    def iter_content(self, size):
        yield self.body

    def close(self):
        pass


class Net:
    """A fake web: address -> (status, body[, headers]) or an exception to raise; an address it lacks is a 404.
    Every request is recorded with the time it was made at and the User-Agent it carried; each takes a second."""

    def __init__(self, pages, clock):
        self.pages, self.clock, self.calls = pages, clock, []

    def get(self, url, headers=None, timeout=None, stream=False, allow_redirects=True):
        assert allow_redirects is False
        self.calls.append((url, self.clock.now, (headers or {}).get("User-Agent")))
        self.clock.now += 1
        got = self.pages.get(url, (404, b""))
        if isinstance(got, Exception):
            raise got
        return NetResponse(got[0], got[1], got[2] if len(got) > 2 else {})

    def asked(self):
        return [url for url, _, _ in self.calls]


def _html(words, title="A page"):
    return (f"<html><head><title>{title}</title></head><body><p>{words}</p></body></html>").encode("utf-8")


def _batch(tmp_path, pages, **kwargs):
    clock, log = Clock(), []
    net = Net(pages, clock)
    batch = snapshot.Batch(root=tmp_path / "web", http=net, sleep=clock.sleep, clock=clock, log=log.append, **kwargs)
    return batch, net, clock, log


def _run(batch, tmp_path, urls, **kwargs):
    return batch.run([{"url": u, "scope": "XX", "why": "cited"} for u in urls], tmp_path / "state.jsonl", **kwargs)


def _state(tmp_path):
    return snapshot.read_batch_state(tmp_path / "state.jsonl")


def test_robots_rules_take_the_longest_match_with_wildcards_and_the_agents_own_group():
    rules = snapshot.Robots("User-agent: *\nDisallow: /private/\nAllow: /private/open/\nDisallow: /*.pdf$\n"
                            "Disallow: /search?\nDisallow:\nCrawl-delay: 30\n", snapshot.BATCH_AGENT)
    assert rules.allowed("https://a.example/page") and rules.allowed("https://a.example/private/open/x")
    assert not rules.allowed("https://a.example/private/x")
    assert not rules.allowed("https://a.example/docs/law.pdf") and rules.allowed("https://a.example/docs/law.pdf?x=1")
    assert not rules.allowed("https://a.example/search?q=flag") and rules.allowed("https://a.example/searching")
    assert rules.crawl_delay == 30
    own = snapshot.Robots("User-agent: *\nAllow: /\n\nUser-agent: Page-Snapshot\nDisallow: /\n", snapshot.BATCH_AGENT)
    assert not own.allowed("https://a.example/page")
    assert snapshot.Robots("", snapshot.BATCH_AGENT).allowed("https://a.example/anything")
    named = snapshot.Robots("User-agent: *\n\n# a blank line ends no group\nDisallow: /*;print=\n", snapshot.BATCH_AGENT)
    assert not named.allowed("https://a.example/page;print=1") and named.allowed("https://a.example/page;x=1")


def test_a_hosts_answer_for_its_robots_txt_is_permission_only_where_it_is_read_or_not_there():
    page = "https://a.example/n?sheet=5"
    for status in (404, 410):
        assert snapshot.robots_rules(status, b"", "wif/1.0").allowed(page)
    for status in (301, 400, 401, 403, 429, 451, 500, 503):
        rules = snapshot.robots_rules(status, b"", "wif/1.0")
        assert not rules.allowed(page) and rules.unread == f"HTTP {status}"
    walled = snapshot.robots_rules(200, _html("Checking your browser.", "Just a moment..."), "wif/1.0")
    assert not walled.allowed(page) and "bot check" in walled.unread
    marked = snapshot.robots_rules(200, b"\xef\xbb\xbfUser-agent: *\nDisallow: /*?sheet=\n", "wif/1.0")
    assert not marked.allowed(page) and marked.allowed("https://a.example/n") and not marked.unread


def test_the_agent_names_what_the_client_does_and_nobody():
    agent = snapshot.BATCH_AGENT.lower()
    assert "robots.txt" in agent and "@" not in agent and "http" not in agent
    assert not any(word in agent for word in ("flashcard", "anki", "nordmark", "wif", "github"))


def test_robots_txt_is_read_once_per_host_and_obeyed(tmp_path):
    pages = {"https://a.example/robots.txt": (200, b"User-agent: *\nDisallow: /closed/\n"),
             "https://a.example/open/1": (200, _html("The seat is Kuressaare.")),
             "https://a.example/open/2": (200, _html("The seat is Kihelkonna."))}
    batch, net, clock, log = _batch(tmp_path, pages)
    counts = _run(batch, tmp_path, ["https://a.example/open/1", "https://a.example/closed/1", "https://a.example/open/2"])
    assert counts == {"stored": 2, "robots": 1}
    assert net.asked().count("https://a.example/robots.txt") == 1
    assert "https://a.example/closed/1" not in net.asked()
    assert {agent for _, _, agent in net.calls} == {snapshot.BATCH_AGENT}
    done, stopped = _state(tmp_path)
    assert done["https://a.example/closed/1"]["outcome"] == "robots" and not stopped
    record = snapshot.load_web(done["https://a.example/open/1"]["cite"].removeprefix("web:"), tmp_path / "web")
    assert record["text"] == "The seat is Kuressaare." and record["url"] == "https://a.example/open/1"
    assert len(log) == 3 and all(url in line for url, line in zip(
        ["https://a.example/open/1", "https://a.example/closed/1", "https://a.example/open/2"], log))


@pytest.mark.parametrize("robots, words", [
    ((500, b""), "HTTP 500"), ((403, b""), "HTTP 403"), ((429, b""), "HTTP 429"),
    (ConnectionError("no route"), "no answer"),
    ((200, _html("Checking your browser before accessing the site.", "Just a moment...")), "a bot check"),
])
def test_a_host_whose_robots_txt_cannot_be_read_is_barred_and_listed(tmp_path, robots, words):
    pages = {"https://a.example/robots.txt": robots, "https://a.example/page": (200, _html("Text."))}
    batch, net, clock, log = _batch(tmp_path, pages)
    assert _run(batch, tmp_path, ["https://a.example/page", "https://a.example/other"]) == {"stopped": 2}
    assert net.asked() == ["https://a.example/robots.txt"]
    assert words in _state(tmp_path)[1]["a.example"]
    assert not (tmp_path / "web").exists()


def test_a_very_long_robots_txt_is_read_as_far_as_the_limit_and_a_charset_nobody_knows_is_set_aside(tmp_path, monkeypatch):
    monkeypatch.setattr(snapshot, "ROBOTS_MAX_BYTES", 40)
    long = b"User-agent: *\nDisallow: /closed/\n" + b"Disallow: /later/\n" * 50
    pages = {"https://a.example/robots.txt": (200, long), "https://a.example/closed/1": (200, _html("Shut.")),
             "https://a.example/open": (200, _html("Open."), {"Content-Type": "text/html; charset=none"})}
    batch, net, clock, log = _batch(tmp_path, pages)
    net_get = net.get

    def get(url, **kwargs):
        response = net_get(url, **kwargs)
        if "charset=none" in response.headers["Content-Type"]:
            response.encoding = "none"
        return response

    net.get = get
    assert _run(batch, tmp_path, ["https://a.example/closed/1", "https://a.example/open"]) == {"robots": 1, "stored": 1}


def test_a_host_with_no_robots_txt_states_no_rules(tmp_path):
    batch, net, clock, log = _batch(tmp_path, {"https://a.example/page": (200, _html("Text."))})
    assert _run(batch, tmp_path, ["https://a.example/page"]) == {"stored": 1}


def test_one_host_is_asked_no_faster_than_the_pause_and_hosts_take_turns(tmp_path):
    pages = {f"https://{h}.example/{n}": (200, _html(f"Page {h} {n}.")) for h in "ab" for n in (1, 2, 3)}
    batch, net, clock, log = _batch(tmp_path, pages, pause=10)
    _run(batch, tmp_path, [f"https://a.example/{n}" for n in (1, 2, 3)] + [f"https://b.example/{n}" for n in (1, 2, 3)])
    times = {}
    for url, at, _ in net.calls:
        times.setdefault(snapshot.batch_site(url), []).append(at)
    for host, at in times.items():
        assert len(at) == 4 and all(later - earlier >= 10 for earlier, later in zip(at, at[1:])), host
    hosts = [snapshot.batch_site(url) for url in net.asked()]
    assert hosts[:4] == ["a.example", "b.example", "a.example", "b.example"]
    assert clock.now < 2 * 4 * 10                       # the two hosts' pauses run side by side, not in a row


def test_a_longer_crawl_delay_is_kept(tmp_path):
    pages = {"https://a.example/robots.txt": (200, b"User-agent: *\nCrawl-delay: 45\n"),
             "https://a.example/1": (200, _html("One.")), "https://a.example/2": (200, _html("Two."))}
    batch, net, clock, log = _batch(tmp_path, pages, pause=10)
    _run(batch, tmp_path, ["https://a.example/1", "https://a.example/2"])
    at = [t for _, t, _ in net.calls]
    assert all(later - earlier >= 45 for earlier, later in zip(at, at[1:]))


def test_a_redirect_is_recorded_and_each_hop_is_held_to_its_own_hosts_rules(tmp_path):
    pages = {"http://a.example/old": (301, b"", {"Location": "https://b.example/new"}),
             "https://b.example/new": (200, _html("Moved here.")),
             "http://a.example/shut": (302, b"", {"Location": "https://c.example/closed"}),
             "https://c.example/robots.txt": (200, b"User-agent: *\nDisallow: /\n"),
             "http://a.example/social": (302, b"", {"Location": "https://www.facebook.com/somebody"})}
    batch, net, clock, log = _batch(tmp_path, pages)
    counts = _run(batch, tmp_path, ["http://a.example/old", "http://a.example/shut", "http://a.example/social"])
    assert counts == {"stored": 1, "robots": 1, "social": 1}
    done, _ = _state(tmp_path)
    assert done["http://a.example/old"]["hops"] == ["https://b.example/new"]
    assert done["http://a.example/old"]["final_url"] == "https://b.example/new"
    assert "https://b.example/robots.txt" in net.asked()
    assert "https://c.example/closed" not in net.asked() and not any("facebook" in url for url in net.asked())
    with (tmp_path / "web" / "index.tsv").open(encoding="utf-8", newline="") as handle:
        row = next(csv.DictReader(handle, delimiter="\t"))
    assert (row["url"], row["final_url"]) == ("http://a.example/old", "https://b.example/new")


@pytest.mark.parametrize("answer, words", [
    ((403, b"Forbidden"), "HTTP 403"), ((429, b""), "HTTP 429"), ((503, b""), "HTTP 503"), ((401, b""), "HTTP 401"),
    (TimeoutError("slow"), "no answer"),
    ((200, _html("Verifying you are human. This may take a few seconds.", "Just a moment...")), "a bot check"),
    ((200, _html("Please complete the security check to access the site.")), "a bot check"),
    ((200, _html("In order to keep this site secure, please complete this challenge.", "Verification required!")),
     "a bot check"),
    ((200, b"<html><title>Members</title><body><form><input name=u><input type='password' name=p></form></body></html>"),
     "a login wall"),
    ((302, b"", {"Location": "https://a.example/login?next=/1"}), "a login wall"),
    ((302, b"", {"Location": "https://consent.a.example/?continue=/1"}), "a consent wall"),
    ((200, _html("We use cookies. Accept all to continue.")), "a consent wall"),
])
def test_a_refusal_a_bot_check_or_a_wall_stops_the_host_and_lists_it(tmp_path, answer, words):
    pages = {"https://a.example/1": answer, "https://a.example/2": (200, _html("Two.")),
             "https://a.example/login?next=/1": (200, _html("Sign in to go on.", "Sign in")),
             "https://consent.a.example/?continue=/1": (200, _html("Before you continue to the site " * 200)),
             "https://b.example/1": (200, _html("Elsewhere."))}
    batch, net, clock, log = _batch(tmp_path, pages)
    counts = _run(batch, tmp_path, ["https://a.example/1", "https://b.example/1", "https://a.example/2"])
    assert counts == {"stopped": 2, "stored": 1}
    assert "https://a.example/2" not in net.asked()
    done, stopped = _state(tmp_path)
    assert words in stopped["a.example"] and done["https://b.example/1"]["outcome"] == "stored"
    assert net.asked().count("https://a.example/1") == 1                  # nothing is retried
    assert len(list((tmp_path / "web").glob("*.json"))) == 1              # nothing is stored from a wall


def test_a_long_page_with_a_sign_in_box_is_a_page(tmp_path):
    body = ("<html><title>Arms of the province</title><body><form><input type=password></form><p>"
            + "The shield shows a tower. " * 200 + "</p></body></html>").encode()
    batch, net, clock, log = _batch(tmp_path, {"https://a.example/arms": (200, body)})
    assert _run(batch, tmp_path, ["https://a.example/arms"]) == {"stored": 1}


def test_a_page_of_nothing_but_a_byte_order_mark_has_no_text(tmp_path):
    batch, net, clock, log = _batch(tmp_path, {"https://a.example/1": (200, "<html><body>\ufeff</body></html>".encode())})
    assert _run(batch, tmp_path, ["https://a.example/1"]) == {"unreadable": 1}


def test_a_missing_page_is_its_own_and_the_host_goes_on(tmp_path):
    pages = {"https://a.example/2": (200, _html("Two.")), "https://a.example/3": (200, b"\x89PNG....", {"Content-Type": "image/png"})}
    batch, net, clock, log = _batch(tmp_path, pages)
    counts = _run(batch, tmp_path, ["https://a.example/1", "https://a.example/2", "https://a.example/3"])
    assert counts == {"gone": 1, "stored": 1, "unreadable": 1}


def test_a_redirect_to_the_front_page_is_a_page_gone_not_a_page_stored(tmp_path):
    pages = {"https://a.example/arms/old": (301, b"", {"Location": "https://a.example/"}),
             "https://a.example/": (200, _html("Welcome to the province.")),
             "http://b.example/": (301, b"", {"Location": "https://www.b.example/"}),
             "https://www.b.example/": (200, _html("The council's site."))}
    batch, net, clock, log = _batch(tmp_path, pages)
    assert _run(batch, tmp_path, ["https://a.example/arms/old", "http://b.example/"]) == {"gone": 1, "stored": 1}
    assert _state(tmp_path)[0]["https://a.example/arms/old"]["reason"] == "redirects to the site's front page"


def test_social_media_a_skipped_host_and_a_wikipedia_article_are_never_asked(tmp_path):
    batch, net, clock, log = _batch(tmp_path, {}, skip_hosts=["flags.example"])
    counts = _run(batch, tmp_path, ["https://www.facebook.com/townhall", "https://www.flags.example/page",
                                    "https://en.wikipedia.org/wiki/Saaremaa"])
    assert counts == {"social": 1, "skipped-host": 1, "wikipedia": 1} and net.calls == []


def test_a_run_resumes_from_the_index_and_the_state_file(tmp_path):
    pages = {"https://a.example/1": (200, _html("One.")), "https://a.example/2": (200, _html("Two.")),
             "https://b.example/1": (503, b""), "https://c.example/1": (200, _html("Three."))}
    urls = ["https://a.example/1", "https://a.example/2", "https://b.example/1", "https://c.example/1", "https://a.example/gone"]
    batch, net, clock, log = _batch(tmp_path, pages)
    assert _run(batch, tmp_path, urls, cap=2) == {"stored": 1, "stopped": 1, "left": 3}
    assert any("cap of 2" in line for line in log)
    index_before = (tmp_path / "web" / "index.tsv").read_bytes()
    batch, net, clock, log = _batch(tmp_path, pages)
    counts = _run(batch, tmp_path, urls)
    assert counts == {"settled before": 1, "stopped": 1, "stored": 2, "gone": 1}
    assert "https://a.example/1" not in net.asked() and "https://b.example/1" not in net.asked()
    assert (tmp_path / "web" / "index.tsv").read_bytes().startswith(index_before)     # the index only grows
    batch, net, clock, log = _batch(tmp_path, pages)
    assert _run(batch, tmp_path, urls) == {"settled before": 4, "stopped": 1} and net.calls == []
    (tmp_path / "state.jsonl").unlink()                    # the state file lost: the index still says what is held
    batch, net, clock, log = _batch(tmp_path, pages)
    counts = _run(batch, tmp_path, urls)
    assert counts == {"already": 3, "stopped": 1, "gone": 1}
    assert not any(url in net.asked() for url in ("https://a.example/1", "https://a.example/2", "https://c.example/1"))
    pages["https://b.example/1"] = (200, _html("Back."))
    batch, net, clock, log = _batch(tmp_path, pages)
    assert _run(batch, tmp_path, urls, retry_stopped=True)["stored"] == 1 and not _state(tmp_path)[1]


CAPTURE = "https://web.archive.org/web/20100324033602/http://www.old.example/english/index.php"


def test_an_archive_capture_is_fetched_only_where_the_archived_site_allows_it(tmp_path):
    pages = {CAPTURE: (200, _html("The district secretariat.")),
             "http://www.old.example/robots.txt": (200, b"User-agent: *\nDisallow: /english/\n")}
    batch, net, clock, log = _batch(tmp_path, pages)
    assert _run(batch, tmp_path, [CAPTURE]) == {"robots": 1}
    assert net.asked() == ["http://www.old.example/robots.txt"]
    pages["http://www.old.example/robots.txt"] = (200, b"User-agent: *\nDisallow: /admin/\n")
    batch, net, clock, log = _batch(tmp_path / "again", pages, pause=10)
    other = CAPTURE.replace("index.php", "about.php")
    pages[other] = (200, _html("About the district."))
    assert _run(batch, tmp_path / "again", [CAPTURE, other]) == {"stored": 2}
    assert net.asked() == ["http://www.old.example/robots.txt", "https://web.archive.org/robots.txt", CAPTURE, other]
    at = [t for url, t, _ in net.calls if "web.archive.org" in url]
    assert all(later - earlier >= 10 for earlier, later in zip(at, at[1:]))       # paced as the archive's


def test_a_capture_of_a_site_that_no_longer_answers_waits_to_be_asked_for(tmp_path):
    pages = {CAPTURE: (200, _html("The district secretariat.")),
             "http://www.old.example/robots.txt": ConnectionError("gone")}
    batch, net, clock, log = _batch(tmp_path, pages)
    assert _run(batch, tmp_path, [CAPTURE]) == {"archive-original-dead": 1}
    assert CAPTURE not in net.asked()
    batch, net, clock, log = _batch(tmp_path, pages, archive_dead_hosts=True)
    assert _run(batch, tmp_path, [CAPTURE]) == {"stored": 1}
    pages["http://www.old.example/robots.txt"] = (503, b"")
    batch, net, clock, log = _batch(tmp_path / "other", pages, archive_dead_hosts=True)
    assert _run(batch, tmp_path / "other", [CAPTURE]) == {"robots": 1}            # it answers, and will not say


def test_a_list_is_a_table_with_a_url_column_or_one_address_a_line(tmp_path):
    (tmp_path / "list.tsv").write_text("url\thost\tscope\twhy\nhttps://a.example/1\ta.example\tEE-74\tcited\n"
                                       "https://a.example/1\ta.example\tEE-74\tcited\n", encoding="utf-8")
    assert snapshot.read_batch_list(tmp_path / "list.tsv") == [{"url": "https://a.example/1", "scope": "EE-74", "why": "cited"}]
    (tmp_path / "list.txt").write_text("# pages\nhttps://a.example/1\n\nhttps://a.example/2\n", encoding="utf-8")
    assert [j["url"] for j in snapshot.read_batch_list(tmp_path / "list.txt")] == ["https://a.example/1", "https://a.example/2"]


def test_a_reason_naming_the_work_is_refused_before_anything_is_fetched(tmp_path):
    from src import safewrite

    class Never:
        def get(self, *args, **kwargs):
            raise AssertionError("fetched")

    for store in (lambda: snapshot.store_web("https://a.example/1", "EE-74", "wave 2: the flag", root=tmp_path, http=Never()),
                  lambda: snapshot.store_wikipedia("en", "Tartu", None, "EE-79", "#12 the flag", root=tmp_path, http=Never())):
        with pytest.raises(safewrite.ProcessText):
            store()
    (tmp_path / "list.tsv").write_text("url\tscope\twhy\nhttps://a.example/1\tEE-74\tbatch 3\n", encoding="utf-8")
    with pytest.raises(safewrite.ProcessText):
        snapshot.read_batch_list(tmp_path / "list.tsv")


def test_a_head_never_closed_ends_where_the_body_opens():
    title, text = snapshot.html_text(b"<html><head><title>T</title><style>x{}</style><body><p>The arms</p></body></html>")
    assert "The arms" in text and "x{}" not in text
