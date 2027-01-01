"""FOTW's pictures as the last staging layer (ruled 2026-10-19 by Jens Nordmark (@nordmarj)).

Its terms license only what the contributors drew, ask that the author and the site be quoted, and
ask that a copy carry the copyright text: so a row without a credit is refused, the credit travels into
the note's `source`, and the deck's description and manifest carry the text only where a FOTW picture
is in the deck.
"""

import io
import json
import sqlite3
import zipfile

import pytest
from PIL import Image

from src import fotw, government
from src.assets import AssetProblem, attribution_for, from_fotw
from tests.test_deck import make_notes

PAGE = "xx-01"
IMAGE = "https://www.crwflags.com/fotw/images/x/xx-01.gif"


def good_row(**over):
    row = {"file": "XX.1_1-f1.gif", "source": IMAGE, "licence": fotw.IMAGE_LICENCE,
           "credit": fotw.credit_line("Jens Pattke"), "note": "staged; page web:0123456789abcdef", "keyline": ""}
    row.update(over)
    return row


def test_a_good_row_passes_the_layers_rules():
    assert government.row_problems(fotw.IMAGES_LAYER, good_row()) == []


def test_a_cut_emblem_says_it_is_one_after_the_site():
    cut = good_row(note="cut out 2026-10-22 of FOTW's flag drawing; page web:0123456789abcdef",
                   credit=fotw.credit_line("Jens Pattke") + fotw.CUT_CREDIT)
    assert government.row_problems(fotw.IMAGES_LAYER, cut) == []
    assert fotw.contributor_of(cut["credit"]) == "Jens Pattke"
    silent = government.row_problems(fotw.IMAGES_LAYER, {**cut, "credit": fotw.credit_line("Jens Pattke")})
    assert len(silent) == 1 and "must end with" in silent[0]
    assert fotw.contributor_of(fotw.credit_line("Jens Pattke") + " (something else)") == ""


def test_the_note_of_a_cut_emblem_says_it_is_one_and_the_site_reads_it_back():
    from src import publish

    cut = good_row(credit=fotw.credit_line("Jens Pattke") + fotw.CUT_CREDIT)
    flag, emblem = fotw.source_line(good_row()), fotw.source_line(cut)
    assert emblem == flag.removesuffix(")") + fotw.CUT_CREDIT + ")" and fotw.CUT_CREDIT not in flag
    assert publish._credit_line("emblem1", cut, [flag, emblem]) == emblem
    assert publish._credit_line("flag1", good_row(), [flag, emblem]) == flag


@pytest.mark.parametrize("over, words", [
    ({"credit": ""}, "credit"),
    ({"credit": "Jens Pattke"}, "credit"),                       # the site is not quoted
    ({"credit": fotw.SITE_CREDIT}, "credit"),                    # the author is not quoted
    ({"licence": "CC BY-SA 4.0"}, "licence"),
    ({"source": "https://commons.wikimedia.org/wiki/File:X.svg"}, "source"),
    ({"note": "staged, no cite"}, "web:"),
])
def test_a_row_breaking_the_terms_is_refused(over, words):
    problems = government.row_problems(fotw.IMAGES_LAYER, good_row(**over))
    assert problems and any(words in p for p in problems)


def test_the_credit_travels_into_the_notes_source(tmp_path):
    layer = tmp_path / "fotw_images"
    layer.mkdir()
    path = layer / "XX.1_1-f1.gif"
    url = attribution_for({path.name: good_row()}, path)
    assert url.startswith(IMAGE)
    assert "Jens Pattke" in url and fotw.SITE_CREDIT in url
    assert from_fotw(path)
    with pytest.raises(AssetProblem, match="credit"):
        attribution_for({path.name: good_row(credit="")}, path)


def test_another_layer_keeps_its_bare_source(tmp_path):
    path = tmp_path / "commons" / "XX.1_1-f1.svg"
    assert attribution_for({path.name: {"source": "https://commons.wikimedia.org/wiki/File:X.svg"}}, path) \
        == "https://commons.wikimedia.org/wiki/File:X.svg"
    assert not from_fotw(path)


# --- picking a picture off the stored page ------------------------------------------------

HTML = b"""<html><body><h1>Unit, Country</h1>
<img src="../images/linea2.gif">
<a href="../images/x/xx-01.gif"><img src="../images/x/xx-01.gif"></a><br>
image by <i>Jens Pattke</i>, 3 June 2011
<h2>Former flag</h2>
<img src="../images/x/xx-01o.gif"><br>image located by Somebody Else, 2 May 2010
<h2>Two versions</h2>
<img src="../images/x/xx-01a.gif"><img src="../images/x/xx-01b.gif"><br>current and earlier versions; images by Ann Bee, 1 May 2020
</body></html>"""


def make_store(tmp_path, codes="XX.1_1", mapped_by="wikidata-P3089"):
    store = fotw.Store(root=tmp_path / "fotw")
    row = fotw.index_row(fotw.page_url(PAGE), PAGE, "XXX", codes, fotw.SUBDIVISION, "Unit, Country",
                         "2026-10-19T00:00:00+00:00", 200, HTML, mapped_by)
    store.put(row, HTML, "text")
    return store


def pick(**over):
    p = {"code": "XX.1_1", "role": "flag", "ordinal": "1", "page": PAGE, "image": "../images/x/xx-01.gif",
         "contributor": "Jens Pattke", "why": "the flag"}
    p.update(over)
    return p


def test_pictures_reads_captions_and_shares_one_between_side_by_side_images():
    pics = {p["src"]: p for p in fotw.pictures(HTML)}
    assert "Jens Pattke" in pics["../images/x/xx-01.gif"]["caption"]
    assert pics["../images/x/xx-01a.gif"]["caption"] == pics["../images/x/xx-01b.gif"]["caption"]
    assert pics["../images/x/xx-01o.gif"]["heading"] == "Former flag"


def test_check_pick_takes_a_contributors_picture(tmp_path):
    row, picture = fotw.check_pick(pick(), make_store(tmp_path))
    assert picture["src"] == "../images/x/xx-01.gif" and row["page"] == PAGE
    fotw.check_pick(pick(image="../images/x/xx-01a.gif", contributor="Ann Bee"), make_store(tmp_path))


@pytest.mark.parametrize("over, words", [
    ({"image": "../images/x/xx-01o.gif", "contributor": "Somebody Else"}, "names nobody"),   # located, not drawn
    ({"contributor": "Ann Bee"}, "not who the caption names"),
    ({"image": "../images/x/none.gif"}, "not a picture"),
    ({"code": "XX.2_1"}, "not joined"),
])
def test_check_pick_refuses(tmp_path, over, words):
    with pytest.raises(fotw.ImageProblem, match=words):
        fotw.check_pick(pick(**over), make_store(tmp_path))


def test_a_page_joined_by_nothing_is_no_join(tmp_path):
    with pytest.raises(fotw.ImageProblem, match="not joined"):
        fotw.check_pick(pick(), make_store(tmp_path, mapped_by=fotw.BY_NONE))


LIST_PAGE = "xx-list"
LIST_HTML = b"""<html><body><h1>Country: Regional flags</h1>
<a name="one"></a><h2>Region One</h2>
<img src="../images/x/xx-one.gif"><br>image by <i>Jens Pattke</i>, 3 June 2011
<a name="two"></a><h2>Region Two</h2>
<img src="../images/x/xx-two.gif"><br>image by <i>Ann Bee</i>, 1 May 2020
</body></html>"""


def test_a_region_linked_to_a_list_pages_section_takes_only_that_sections_pictures(tmp_path):
    # Ruled 2026-10-27: a list page carries every unit's pictures; a region takes only its own section's.
    store = fotw.Store(root=tmp_path / "fotw")
    row = fotw.index_row(fotw.page_url(LIST_PAGE), LIST_PAGE, "XXX", "XX.1_1 XX.2_1", fotw.SUBDIVISION_INDEX,
                         "Country: Regional flags", "2026-10-27T00:00:00+00:00", 200, LIST_HTML, fotw.BY_READING)
    store.put(row, LIST_HTML, "text")
    sections = {(LIST_PAGE, "XX.1_1"): "one", (LIST_PAGE, "XX.2_1"): "two"}
    one = pick(page=LIST_PAGE, image="../images/x/xx-one.gif")
    two = pick(code="XX.2_1", page=LIST_PAGE, image="../images/x/xx-two.gif", contributor="Ann Bee")
    assert fotw.check_pick(one, store, sections)[1]["src"] == "../images/x/xx-one.gif"
    assert fotw.check_pick(two, store, sections)[1]["src"] == "../images/x/xx-two.gif"
    with pytest.raises(fotw.ImageProblem, match="not a picture in section #one"):
        fotw.check_pick({**two, "code": "XX.1_1"}, store, sections)     # Region Two's picture for Region One
    # Without a section the whole page is the region's, as for any unit's own page.
    assert fotw.check_pick({**two, "code": "XX.1_1"}, store, {})[1]["src"] == "../images/x/xx-two.gif"


# --- staging ---------------------------------------------------------------------------------

def gif(colour):
    buffer = io.BytesIO()
    Image.new("RGB", (30, 20), colour).save(buffer, "GIF")
    return buffer.getvalue()


class FakeNet:
    def __init__(self, body):
        self.body, self.requests = body, 0

    def allowed(self, url):
        return True

    def get(self, url, headers=None):
        self.requests += 1
        return type("R", (), {"status_code": 200, "headers": {"Content-Type": "image/gif"}, "content": self.body})()


def test_stage_images_stages_with_its_row_and_reads_a_fetch_back(tmp_path):
    layer = tmp_path / "fotw_images"
    other = tmp_path / "commons"
    other.mkdir()
    net = FakeNet(gif("red"))
    picks = [pick()]
    dry = fotw.stage_images(picks, make_store(tmp_path), net, [other, layer], tmp_path / "fetched", False,
                            "2026-10-19", layer_dir=layer, log=lambda *_: None)
    assert dry[0]["status"] == "would-stage" and not layer.exists()
    done = fotw.stage_images(picks, make_store(tmp_path), net, [other, layer], tmp_path / "fetched", True,
                             "2026-10-19", layer_dir=layer, log=lambda *_: None)
    assert done[0]["status"] == "staged"
    assert net.requests == 1                                  # the --apply run read the dry run's fetch back
    assert (layer / "XX.1_1-f1.gif").read_bytes() == gif("red")    # bytes unaltered
    text = (layer / "sources.tsv").read_text(encoding="utf-8-sig")
    assert "XX.1_1-f1.gif\t" + IMAGE in text
    assert fotw.IMAGE_LICENCE in text and fotw.credit_line("Jens Pattke") in text and "web:" in text


def test_a_role_another_layer_fills_is_only_fetched_as_a_candidate(tmp_path):
    layer = tmp_path / "fotw_images"
    other = tmp_path / "commons"
    other.mkdir()
    (other / "XX.1_1-f1.svg").write_text("<svg/>", encoding="utf-8")
    done = fotw.stage_images([pick()], make_store(tmp_path), FakeNet(gif("blue")), [other, layer],
                             tmp_path / "fetched", True, "2026-10-19", layer_dir=layer, log=lambda *_: None)
    assert done[0]["status"] == "fetched" and not (layer / "XX.1_1-f1.gif").exists()
    assert (tmp_path / "fetched" / "XX.1_1-f1.gif").exists()


# --- the copyright text in the deck ---------------------------------------------------------------

def deck_description(apkg):
    with zipfile.ZipFile(apkg) as zf:
        name = "collection.anki21" if "collection.anki21" in zf.namelist() else "collection.anki2"
        blob = zf.read(name)
    db = apkg.parent / "d.anki2"
    db.write_bytes(blob)
    con = sqlite3.connect(db)
    try:
        decks = json.loads(con.execute("select decks from col").fetchone()[0])
    finally:
        con.close()
    return {d["name"]: d.get("desc", "") for d in decks.values()}


def test_the_deck_description_carries_fotws_text_only_when_given(tmp_path):
    from src.deck import write_package

    notes, media = make_notes(tmp_path)
    plain, again, with_text = tmp_path / "a.apkg", tmp_path / "b.apkg", tmp_path / "c.apkg"
    write_package(notes, media, plain, deck_name="T::Test")
    write_package(notes, media, again, deck_name="T::Test", description="")
    write_package(notes, media, with_text, deck_name="T::Test", description=fotw.COPYRIGHT_TEXT)
    assert plain.read_bytes() == again.read_bytes()           # no FOTW picture: the deck is unchanged
    # Since 2026-11-15 the text sits on the top-level deck, beside the sources; the notes' deck carries none.
    assert deck_description(plain)["T::Test"] == deck_description(with_text)["T::Test"]
    assert "5%" not in deck_description(with_text)["T::Test"]
    assert "5%" not in deck_description(plain)["T"] and "Natural Earth" in deck_description(plain)["T"]
    desc = deck_description(with_text)["T"]
    assert fotw.TERMS_URL in desc and fotw.SITE_CREDIT in desc and "5%" in desc


def test_the_manifest_carries_the_text_only_when_given(tmp_path):
    from src.deck import write_manifest

    notes, _ = make_notes(tmp_path)
    write_manifest(notes, tmp_path / "a.json", "T::Test", "fp")
    write_manifest(notes, tmp_path / "b.json", "T::Test", "fp", copyright=None)
    write_manifest(notes, tmp_path / "c.json", "T::Test", "fp", copyright={"fotw": fotw.COPYRIGHT_TEXT})
    assert (tmp_path / "a.json").read_bytes() == (tmp_path / "b.json").read_bytes()
    assert "copyright" not in json.loads((tmp_path / "a.json").read_text(encoding="utf-8"))
    assert json.loads((tmp_path / "c.json").read_text(encoding="utf-8"))["copyright"]["fotw"] == fotw.COPYRIGHT_TEXT


# --- a dropped picture is never staged again ----------------------------------------------------

def test_a_rejected_fotw_picture_is_not_staged_again(tmp_path):
    """`geo-deck --reject` names a FOTW picture by its file on FOTW's site; `--stage-images` reads it."""
    layer = tmp_path / "fotw_images"
    rejected = tmp_path / "rejected.tsv"
    rejected.write_text("﻿code\trole\tfilename\treason\tevidence\tdate\n"
                        "XX.1_1\tflag\txx-01.gif\ta brand mark\truled\t2026-10-19\n", encoding="utf-8")
    done = fotw.stage_images([pick()], make_store(tmp_path), FakeNet(gif("green")), [layer], tmp_path / "fetched",
                             True, "2026-10-19", layer_dir=layer, log=lambda *_: None, rejected_file=rejected)
    assert done[0]["status"] == "refused" and "rejected.tsv" in done[0]["problems"]
    assert not (layer / "XX.1_1-f1.gif").exists()


def test_reject_names_a_fotw_picture_by_its_file_on_fotws_site(tmp_path):
    from src import discard

    layer = tmp_path / "fotw_images"
    government.init_layer(layer)
    government._rewrite_sources(layer, [good_row()])
    assert discard._attribution(layer, "XX.1_1-f1.gif")[0] == "xx-01.gif"
