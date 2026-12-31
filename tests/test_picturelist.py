"""The picture list: every picture a live card uses, got from a named place and proved against its bytes."""
from __future__ import annotations

import hashlib
import io

import pytest
from PIL import Image

from src import assets, datasets, government, picturelist, safewrite

COMMONS = "https://commons.wikimedia.org/wiki/File:"
GIF = "https://www.crwflags.com/fotw/images/x/xx.gif"
FOTW_CREDIT = "A. Vexillologist, FOTW Flags Of The World website at https://www.fotw.info/"
RECIPE = ("drawn by hand (phase 2, reports/x.md); recipe: kind=redrawn ;; design_from=https://a.example/x.png ;; "
          "design_cite=web:1111111111111111 ;; colours=black #111, red #c8202c ;; simplified=the wreath ;; "
          "lettering=none ;; staging_checks=none failed ;; tool=phase2 tools/batch.py")


def png(size=(8, 6), colour=(200, 30, 40, 255)) -> bytes:
    out = io.BytesIO()
    Image.new("RGBA", size, colour).save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A media checkout, a data checkout and a fetched store of a few pictures, in place of the project's."""
    data, tables, media = tmp_path / "datasets", tmp_path / "tables", tmp_path / "media"
    monkeypatch.setenv(datasets.ENV, str(data))
    monkeypatch.setenv(datasets.TABLES_ENV, str(tables))
    monkeypatch.setenv(datasets.MEDIA_ENV, str(media))
    monkeypatch.setattr(safewrite, "NOTES_ROOT", tables.resolve())

    def put(path, content):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))

    gif = io.BytesIO()
    picture = Image.new("P", (30, 20))
    picture.putpalette([0, 0, 0, 200, 30, 40] + [0] * 762)
    picture.paste(1, (5, 5, 15, 15))
    picture.save(gif, "GIF")
    put(data / "fotw/images/XXX/xx.gif", gif.getvalue())
    put(data / "fotw/images/index.tsv", f"page\turl\tfile\nxx\t{GIF}\tXXX/xx.gif\n")
    original = data / "fotw/images/XXX/xx.gif"

    head = "file\tsource\tlicence\tcredit\tnote\tkeyline\n"
    put(media / "checked/SWE-f1.svg", "<svg/>")
    put(media / "checked/OLD-f1.svg", "<svg>defunct</svg>")
    put(media / "checked/sources.tsv", head + f"SWE-f1.svg\t{COMMONS}Flag_of_Sweden.svg\tPublic domain\tA\tseen #5\tno\n"
                                              f"OLD-f1.svg\t{COMMONS}Old.svg\tPublic domain\tA\t\t\n")
    put(media / "commons/NOR-f1.png", png())
    put(media / "commons/SWE-f1.png", png((4, 4)))                # an earlier layer has the role: no card shows it
    put(media / "commons/sources.tsv", head + f"NOR-f1.png\t{COMMONS}Flag%20of_Norway.png\tCC0\tB\t\t\n"
                                              f"SWE-f1.png\t{COMMONS}X.png\tCC0\tB\t\t\n")
    put(media / "government/sources.tsv", head)
    put(media / "reconstructed/DNK-e1.svg", "<svg>ours</svg>")
    put(media / "reconstructed/sources.tsv", head + "DNK-e1.svg\thttps://a.example/x.png\tCC0\t"
                                                    f"{government.REDRAW_CREDIT}\t{RECIPE}\t\n")
    put(media / "fotw_images/FIN-e1.png", picturelist.cut(original, (5, 5, 15, 15), picturelist.DISC))
    put(media / "fotw_images/FIN-f1.gif", gif.getvalue())
    note = "page https://www.crwflags.com/fotw/flags/xx.html (web:2222222222222222)"
    put(media / "fotw_images/sources.tsv",
        head + f"FIN-e1.png\t{GIF}\t{picturelist.fotw.IMAGE_LICENCE}\t{FOTW_CREDIT}\t{note}; recipe: "
               f"kind=cropped-from-publication ;; box=5,5,15,15 ;; original={GIF} ;; "
               f"original_cite=web:2222222222222222 ;; size=10x10\t\n"
               f"FIN-f1.gif\t{GIF}\t{picturelist.fotw.IMAGE_LICENCE}\t{FOTW_CREDIT}\t{note}\t\n")
    put(tables / "entities.tsv", "key\tcode\tguid\tstatus\t#note\n" + "".join(
        f"T{i}\t{code}\tg{i}\t{status}\t\n" for i, (code, status) in enumerate(
            [("SWE", "live"), ("NOR", "live"), ("DNK", "live"), ("FIN", "live"), ("OLD", "defunct")])))
    return tables, media


def wikimedia(media, asked=None):
    """Wikimedia's answer: Sweden's file as it is today, Norway's only in its history."""
    def answer(wanted):
        if asked is not None:
            asked.append(wanted)
        files = {"Flag of Sweden.svg": ("checked/SWE-f1.svg", "https://upload.example/s.svg", "2026-01-01T00:00:00Z"),
                 "Flag of Norway.png": ("commons/NOR-f1.png", "https://upload.example/archive/n.png", "2020-01-01T00:00:00Z")}
        return {("commons.wikimedia.org", name): {hashlib.sha1((media / path).read_bytes()).hexdigest():
                                                  {"address": address, "version": version}}
                for name, (path, address, version) in files.items()}
    return answer


def written(home, monkeypatch, **kw):
    tables, media = home
    monkeypatch.setattr(picturelist, "wiki_versions", wikimedia(media, **kw))
    assert picturelist.update(apply=True) == 0
    return picturelist.current()


def test_the_list_is_the_live_cards_pictures_each_with_a_way_to_get_it(home, monkeypatch):
    rows = written(home, monkeypatch)
    assert {f: r["how"] for f, r in rows.items()} == {
        "assets/media/SWE-f1.svg": "url", "data/commons/NOR-f1.png": "url", "data/reconstructed/DNK-e1.svg": "own",
        "data/fotw_images/FIN-e1.png": "disc", "data/fotw_images/FIN-f1.gif": "url"}
    assert rows["data/commons/NOR-f1.png"]["version"] == "2020-01-01T00:00:00Z"
    assert rows["assets/media/SWE-f1.svg"]["keyline"] == "no"
    assert rows["data/fotw_images/FIN-e1.png"]["box"] == "5,5,15,15"
    assert picturelist.check() == []


PDF = "https://gov.example/ViewDocument?id=7"


def pdf_of(*pictures: Image.Image) -> bytes:
    """A PDF of one picture per page, each stored as a JPEG, as a scanned notification is."""
    out = io.BytesIO()
    pictures[0].save(out, "PDF", save_all=True, append_images=list(pictures[1:]))
    return out.getvalue()


def scan(tmp_path) -> tuple[bytes, object]:
    second = Image.new("RGB", (30, 20), (200, 30, 40))
    second.paste((255, 255, 255), (8, 6, 20, 14))
    held = tmp_path / "scan.pdf"
    held.write_bytes(pdf_of(Image.new("RGB", (30, 20), (0, 0, 200)), second))
    return held.read_bytes(), held


def test_a_page_disc_is_cut_from_the_one_picture_on_its_page_with_a_smooth_edge(tmp_path):
    _pdf, held = scan(tmp_path)
    second = picturelist.cut(held, (4, 4, 16, 16), picturelist.PAGE_DISC, 2)
    assert second != picturelist.cut(held, (4, 4, 16, 16), picturelist.PAGE_DISC, 1)
    with Image.open(io.BytesIO(second)) as piece:
        assert piece.size == (12, 12) and piece.mode == "RGBA"
        alpha = piece.getchannel("A").histogram()
    # Not the hard circle of `disc`: the edge takes values between none and all.
    assert sum(1 for level, n in enumerate(alpha) if n and 0 < level < 255) > 2
    with pytest.raises(OSError, match="not a page 3"):
        picturelist.cut(held, (4, 4, 16, 16), picturelist.PAGE_DISC, 3)
    with pytest.raises(OSError, match="names a page"):
        picturelist.cut(held, (4, 4, 16, 16), picturelist.PAGE_DISC)
    assert picturelist.split_page(f"{PDF}#page=2") == (PDF, 2)
    assert picturelist.split_page(PDF) == (PDF, None)


def test_a_field_cut_follows_each_stripe_in_its_own_colour(tmp_path):
    flag = Image.new("RGB", (30, 20), (200, 180, 140))
    flag.paste((255, 255, 255), (0, 10, 30, 20))                 # brown over white
    flag.paste((10, 10, 10), (10, 4, 20, 16))                    # the emblem, over both
    flag.paste((255, 255, 255), (12, 1, 18, 4))                  # its white ribbon, on the brown
    flag.paste((255, 255, 255), (13, 12, 16, 14))                # white the emblem encloses
    held = tmp_path / "flag.png"
    flag.save(held)
    with Image.open(io.BytesIO(picturelist.cut(held, (5, 0, 25, 20), picturelist.CUT_FIELD))) as piece:
        alpha = piece.getchannel("A")
        assert [alpha.getpixel(at) for at in ((1, 1), (1, 18), (8, 2), (7, 8), (9, 13))] == [0, 0, 255, 255, 255]


def booklet(tmp_path, matrix: str = "30 0 0 -20 0 20", stamp: bool = True):
    """A page whose scan is stored upside down and turned by its matrix, with an editor's stamp over it in a form."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject, NumberObject

    shown = Image.new("RGB", (30, 20), (255, 255, 255))
    shown.paste((200, 30, 40), (8, 4, 20, 14))
    shown.paste((255, 255, 255), (12, 7, 16, 10))                # white within the seal
    stored = shown.transpose(Image.Transpose.FLIP_TOP_BOTTOM) if "-20" in matrix else shown
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf_of(stored, Image.new("RGB", (4, 4), (0, 0, 0))))))
    page, other = writer.pages
    name = page.images.keys()[0]
    content = DecodedStreamObject()
    drawn = f"q {matrix} cm {name} Do Q"
    if stamp:
        form = DecodedStreamObject()
        form.set_data(b"q 4 0 0 4 0 0 cm /Mark Do Q")
        form.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"),
                     NameObject("/BBox"): ArrayObject(NumberObject(v) for v in (0, 0, 30, 20)),
                     NameObject("/Resources"): DictionaryObject({NameObject("/XObject"): DictionaryObject(
                         {NameObject("/Mark"): other["/Resources"]["/XObject"].raw_get(other.images.keys()[0])})})})
        page["/Resources"]["/XObject"][NameObject("/Stamp")] = writer._add_object(form)
        drawn += " q /Stamp Do Q"
    content.set_data(drawn.encode())
    page[NameObject("/Contents")] = writer._add_object(content)
    held = tmp_path / "booklet.pdf"
    writer.write(held)
    return held


def test_a_page_cut_is_read_as_the_page_shows_it_and_leaves_the_paper_behind(tmp_path):
    held = booklet(tmp_path)
    with Image.open(io.BytesIO(picturelist.cut(held, (6, 2, 22, 16), picturelist.PAGE_CUT, 1))) as piece:
        assert piece.size == (16, 14)
        assert piece.getpixel((0, 0))[3] == 0 and piece.getpixel((15, 13))[3] == 0      # the paper round the seal
        assert piece.getpixel((3, 3))[3] == 255                                         # the seal
        assert piece.getpixel((8, 6))[3] == 255 and min(piece.getpixel((8, 6))[:3]) > 215   # white the seal encloses
        assert piece.getpixel((3, 12))[3] == 0                  # below the seal: only upright does it end at row 14
    with pytest.raises(OSError, match="on its side"):
        picturelist.cut(booklet(tmp_path, "0 20 30 0 0 0"), (6, 2, 22, 16), picturelist.PAGE_CUT, 1)


def test_a_picture_cut_from_a_stored_pdf_is_listed_with_its_page(home, monkeypatch):
    tables, media = home
    data = tables.parent / "datasets"
    pdf, held = scan(tables.parent)
    (data / "web").mkdir(parents=True)
    (data / "web/3333333333333333.raw").write_bytes(pdf)
    (data / "web/index.tsv").write_text(f"sha\turl\n3333333333333333\t{PDF}\n", encoding="utf-8")
    (media / "government/EST-e1.png").write_bytes(picturelist.cut(held, (4, 4, 16, 16), picturelist.PAGE_DISC, 2))
    with (media / "government/sources.tsv").open("a", encoding="utf-8") as out:
        out.write(f"EST-e1.png\t{PDF}\tFree reproduction\tGovernment\tthe emblem as notified (web:3333333333333333); "
                  f"recipe: kind=cropped-from-publication ;; box=4,4,16,16 ;; original={PDF} ;; "
                  f"original_cite=web:3333333333333333 ;; page=2 ;; size=12x12\t\n")
    with (tables / "entities.tsv").open("a", encoding="utf-8") as out:
        out.write("T9\tEST\tg9\tlive\t\n")
    row = written(home, monkeypatch)["data/government/EST-e1.png"]
    assert (row["how"], row["address"], row["box"]) == ("page-disc", f"{PDF}#page=2", "4,4,16,16")
    assert picturelist.check() == []


def test_only_our_own_pictures_are_copied_into_the_data_repo(home, monkeypatch):
    tables, media = home
    (tables / "redraws").mkdir()
    (tables / "redraws/GONE-e1.svg").write_text("<svg/>")
    written(home, monkeypatch)
    assert [p.name for p in (tables / "redraws").iterdir()] == ["DNK-e1.svg"]
    assert (tables / "redraws/DNK-e1.svg").read_bytes() == (media / "reconstructed/DNK-e1.svg").read_bytes()


def test_a_note_keeps_what_the_build_asks_for_and_nothing_of_how_the_work_was_run(home, monkeypatch):
    rows = written(home, monkeypatch)
    assert rows["assets/media/SWE-f1.svg"]["note"] == ""
    assert rows["data/fotw_images/FIN-f1.gif"]["note"] == "page web:2222222222222222"
    ours = rows["data/reconstructed/DNK-e1.svg"]["note"]
    assert "batch" not in ours and "phase" not in ours and "#111111" in ours
    # A layer's attribution table written from the list passes the rules a build holds it to.
    for folder, layer_rows in picturelist.attribution_rows(rows.values()).items():
        name = datasets.resolve(folder).name
        assert [government.row_problems(name, row) for row in layer_rows] == [[]] * len(layer_rows)


def test_the_page_published_is_the_one_on_the_pictures_own_site(home, tmp_path):
    tables, _media = home
    flags, council, law = "web:3333333333333333", "web:4444444444444444", "web:5555555555555555"
    head = "sha\turl\n"
    for path, lines in ((tmp_path / "datasets/web/index.tsv", f"{council[4:]}\thttps://www.council.example/arms\n"),
                        (tables / "mirrors/web/index.tsv", f"{law[4:]}\thttps://law.example/1\n")):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(head + lines, encoding="utf-8")
    mirror = tables / "mirrors/fotw/index.tsv"
    mirror.parent.mkdir(parents=True)
    mirror.write_text(f"url\tsha16\nhttps://www.crwflags.com/fotw/flags/xx.html\t{flags[4:]}\n", encoding="utf-8")

    def note(layer, source, text):
        return picturelist.public_note(layer, {"source": source, "note": text})

    terms = picturelist.fotw.TERMS_CITE
    said = f"as on the council's site ({council}) and in the law ({law}); page xx.html ({flags}); terms ({terms})"
    assert note("fotw_images", GIF, said) == f"page {flags}"
    assert note("government", "https://council.example/img/arms.png", f"seen on {flags}; page ({council})") == f"page {council}"
    capture = "https://web.archive.org/web/20131226112203id_/http://www.council.example/arms.png"
    assert note("government", capture, f"{law}; {council}") == f"page {council}"
    # The one page cited is the page, wherever it is; of several, none is guessed.
    assert note("government", "https://cdn.example/arms.png", f"page ({council})") == f"page {council}"
    assert note("government", "https://cdn.example/arms.png", f"{law}; {council}") == ""


def test_a_known_picture_is_not_asked_about_again(home, monkeypatch):
    _tables, media = home
    written(home, monkeypatch)
    asked = []
    (media / "commons/NOR-f1.png").write_bytes(png(colour=(0, 0, 0, 255)))
    written(home, monkeypatch, asked=asked)
    assert [set(w) for w in asked] == [{("commons.wikimedia.org", "Flag of Norway.png")}]


def test_a_picture_nothing_gives_the_bytes_of_stops_the_update(home, monkeypatch, capsys):
    tables, media = home
    monkeypatch.setattr(picturelist, "wiki_versions", lambda wanted: {})
    assert picturelist.update(apply=True) == 1
    assert "no version of Flag of Sweden.svg" in capsys.readouterr().out
    assert not (tables / picturelist.LIST).exists()


def test_the_check_names_what_moved(home, monkeypatch):
    tables, media = home
    written(home, monkeypatch)
    (media / "commons/NOR-f1.png").write_bytes(png((9, 9)))
    (tables / "redraws/DNK-e1.svg").write_text("<svg>other</svg>")
    (media / "checked/SWE-f1.svg").unlink()
    found = "\n".join(picturelist.check())
    assert "data/commons/NOR-f1.png: its bytes moved" in found
    assert "redraws/DNK-e1.svg: not the file the list names" in found
    assert "assets/media/SWE-f1.svg: on the list, used by no card" in found
    assert "data/commons/SWE-f1.png: used by a card, not on the list" in found


def test_the_public_repositories_alone_can_be_checked(home, monkeypatch, tmp_path):
    written(home, monkeypatch)
    monkeypatch.setenv(datasets.MEDIA_ENV, str(tmp_path / "none"))
    assert picturelist.check() == []


@pytest.mark.parametrize("source, name", [
    (COMMONS + "Flag_of_the_Cocos_(Keeling)_Island.svg", ("commons.wikimedia.org", "Flag of the Cocos (Keeling) Island.svg")),
    ("https://de.wikipedia.org/wiki/Datei:Wappen_%C3%96.svg", ("de.wikipedia.org", "Wappen Ö.svg")),
    ("https://commons.wikimedia.org/w/index.php?title=File:Armoiries_R%C3%A9union.svg",
     ("commons.wikimedia.org", "Armoiries Réunion.svg")),
    ("https://www.crwflags.com/fotw/images/x/xx.gif", None)])
def test_a_file_page_is_read_in_every_spelling(source, name):
    assert picturelist.wiki_file(source) == name


def test_versions_follow_a_redirect_and_read_a_history_only_where_needed():
    calls = []

    def get(host, titles, iilimit, **_):
        calls.append((titles, iilimit))
        pages = {"1": [{"title": "File:B.svg", "imageinfo": [{"sha1": "new", "url": "https://u/b.svg?x=1", "timestamp": "t2"}]}],
                 "max": [{"title": "File:B.svg", "imageinfo": [{"sha1": "new", "url": "https://u/b.svg", "timestamp": "t2"},
                                                               {"timestamp": "t1"}, {"sha1": "old", "url": "https://u/o.svg", "timestamp": "t0"}]}]}
        return {"redirects": [{"from": "File:A.svg", "to": "File:B.svg"}], "pages": pages[iilimit]}
    key = ("commons.wikimedia.org", "A.svg")
    assert picturelist.wiki_versions({key: {"new"}}, get)[key]["new"] == {"address": "https://u/b.svg", "version": "t2"}
    assert len(calls) == 1
    assert picturelist.wiki_versions({key: {"old"}}, get)[key]["old"] == {"address": "https://u/o.svg", "version": "t0"}


def test_the_committed_list_agrees_with_the_pictures():
    if not datasets.tables(picturelist.LIST).exists():
        pytest.skip("no picture list beside this checkout")
    assert picturelist.check(hash_files=False) == []
    assert all(row["sha256"] and row["address"] for row in picturelist.current().values())
    assert assets.UNFREE_LICENCES.isdisjoint(r["licence"].lower() for r in picturelist.current().values())
