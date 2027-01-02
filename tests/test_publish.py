"""The website's release: every value, picture and credit of a finished deck, and nothing it cannot credit."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import subprocess
import zipfile

import pytest
from PIL import Image

from src import languagetags, publish
from src.citations import PRIVATE, Resolver
from src.publish import PublishError

COMMONS = "https://commons.wikimedia.org/wiki/File:"
WEB = "0123456789abcdef"


def resolver() -> Resolver:
    return Resolver(titles={("nl", "13"): "Vlaanderen"}, web={WEB: "https://www.belgium.be/flanders"})


# ---------------------------------------------------------------------------- text

def test_text_becomes_strings_and_links_with_its_markup_gone():
    assert publish.linked('Data from <a href="https://a.example/?x=1&amp;y=2">A &amp; B</a> (ODbL), <i>see</i> '
                          "https://b.example/c") == [
        "Data from ", ["A & B", "https://a.example/?x=1&y=2"], " (ODbL), see ",
        ["https://b.example/c", "https://b.example/c"]]
    assert publish.linked("") == []


@pytest.mark.parametrize("url", ["javascript:alert(1)", " https://a.example/", "//a.example/", "data:text/html,x", "https:///x"])
def test_a_link_that_is_no_web_address_stops_the_run(url):
    with pytest.raises(PublishError, match="no web address"):
        publish.linked(f'<a href="{url}">A</a>')


SIGN = ('<svg class="csign" viewBox="0 0 1 2" fill="currentColor" style="height:.72em"><title>Sign</title>'
        '<g transform="scale(2)"><path d="M0 0h1"/></g></svg>')


def test_a_drawn_sign_and_a_written_one_pass():
    for sign in ("", "€", "R$", "&lt;", SIGN):
        assert publish.checked_sign(sign) == sign


@pytest.mark.parametrize("sign", [
    '<img src="x" onerror="alert(1)">', "<script>1</script>", SIGN.replace("<path", '<path onclick="x"'), SIGN + "<b>x</b>",
    SIGN.replace("height:.72em", "background:url(https://a.example/x)"), "<svg", SIGN.replace(' fill="currentColor"', " fill=x"),
])
def test_a_sign_with_other_markup_stops_the_run(sign):
    with pytest.raises(PublishError, match="no drawing"):
        publish.checked_sign(sign)


def test_a_drawing_may_point_into_itself_and_hold_a_picture():
    for svg in (b'<svg xmlns:xlink="http://www.w3.org/1999/xlink"><use xlink:href="#a"/><path clip-path="url(#c)" d="M0 0"/></svg>',
                b'<svg><image href="data:image/png;base64,AA=="/><style>.a{fill:url("#p")}</style></svg>'):
        assert publish.checked_svg("a.svg", svg) == svg


@pytest.mark.parametrize("inside", [
    b"<script>1</script>", b"<SCRIPT/>", b'<path onload="x"/>', b"<path\nonclick='x'/>", b"<foreignObject/>",
    b'<a href="javascript:x"/>', b'<image href="https://a.example/x.png"/>', b"<use xlink:href='//a.example/x#y'/>", b"<a href=x>",
    b'<image href="data:image/svg+xml;base64,AA=="/>', b"<style>@import 'x';</style>", b'<path fill="url(https://a.example/#p)"/>',
])
def test_a_drawing_that_could_run_or_fetch_something_stops_the_run(inside):
    with pytest.raises(PublishError, match="more than a drawing"):
        publish.checked_svg("a.svg", b"<svg>" + inside + b"</svg>")


def test_a_reason_keeps_its_quotations_and_turns_its_cites_into_links():
    assert publish.why_tokens(f"the article `Vlaanderen` (wiki:nl:13@270), web:{WEB}", resolver()) == [
        "the article ", {"q": "Vlaanderen"}, " (",
        ["Vlaanderen (nl.wikipedia)", "https://nl.wikipedia.org/w/index.php?oldid=270"], "), ",
        ["belgium.be", "https://www.belgium.be/flanders"]]


def test_a_cite_that_should_have_a_link_and_has_none_stays_as_written():
    r = resolver()
    assert publish.why_tokens("from web:ffffffffffffffff alone, hotw:1@2", r) == [
        "from web:ffffffffffffffff alone, hotw:1@2"]
    assert r.unresolved == {"web": 1}


def test_a_reason_for_a_blank_value_does_not_open_with_the_blanks_sign():
    assert publish.why_tokens("`-`, it lies between several countries", resolver()) == ["It lies between several countries"]
    assert publish.why_tokens("`-` in the source", resolver()) == [{"q": "-"}, " in the source"]


@pytest.mark.parametrize("url, name", [
    ("https://www.a.example/x?y=1", "a.example"),
    ("https://web.archive.org/web/20200101000000/http://www.a.example/x", "a.example"),
    ("https://web.archive.org/web/2020id_/https:/a.example/x", "a.example"),
    ("https://doi.org/10.1/22", "doi.org/10.1/22"),
    ("https://af.wikipedia.org/wiki/X", "wikipedia.org"),
    ("https://laws.bahamas.gov.bs/x", "bahamas.gov.bs"),
    ("https://www.anglesey.gov.uk/x", "anglesey.gov.uk"),
    ("https://cdn.www.gob.pe/x", "gob.pe"),
    ("https://assets.publishing.service.gov.uk/x", "gov.uk"),
    ("https://someone.blogspot.com/x", "someone.blogspot.com"),
    ("https://www.sg/x", "www.sg"),
    ("https://www.provincia.cs.it/x", "provincia.cs.it"),
    ("http://157.9.1.2/x", "157.9.1.2"),
    ("https://raw.githubusercontent.com/who/what/main/x.csv", "github.com/who/what"),
])
def test_a_source_is_named_by_its_own_site(url, name):
    assert publish.site(url) == name


def test_the_sources_tell_what_is_used_from_what_a_reason_names():
    pages = {"A": {"note": {"fields": {"source": '<a href="https://a.example/1">x</a>'}},
                   "why": {"f": ["see ", ["y", "https://a.example/2"], ["z", "https://b.example/"]]}},
             "B": {"noImage": {"flag": [["y", "https://a.example/3"]]}}}
    assert publish.sources_of(pages) == [["a.example", 1, 1], ["b.example", 0, 1]]


FEATURE = "overture:0123abcd-0123-4567-89ab-0123456789ab"


@pytest.mark.parametrize("text, shown", [
    (f"Kabul 34.5, 69.1 from Overture, {FEATURE} (release 1); rule R1", "Kabul 34.5, 69.1 from Overture (release 1); rule R1"),
    (f"0.8 km from it [{FEATURE} (release 1)]", "0.8 km from it [Overture (release 1)]"),
    ("confirmed against data:0123456789abcdef (the source: Wikidata Q1)",
     "confirmed against the stored datasets (the source: Wikidata Q1)"),
    ("the cell (data:regions.tsv)", "the cell (data:regions.tsv)"),
    ('12.9, -0.1 from Natural Earth, naturalearth:ne_10m_populated_places 5.1.2 "Bogandé"',
     '12.9, -0.1 from Natural Earth, ne_10m_populated_places 5.1.2 "Bogandé"'),
])
def test_a_cite_no_page_answers_to_is_named_in_words(text, shown):
    assert publish.why_tokens(text, resolver()) == [shown]


def test_a_wikidata_item_is_a_link_to_its_page():
    assert publish.why_tokens("the label | wikidata:Q45604 P1705 (ps)", resolver()) == [
        "the label | ", ["Wikidata Q45604", "https://www.wikidata.org/wiki/Q45604"], " P1705 (ps)"]


def test_a_sources_site_never_takes_the_bracket_after_its_address():
    pages = {"A": {"note": "a drawing (https://a.example)", "why": {}}}
    assert publish.sources_of(pages) == [["a.example", 1, 0]]


def test_a_quotation_keeps_a_code_as_written():
    assert publish.why_tokens(f"`{FEATURE}`", resolver()) == [{"q": FEATURE}]


def test_a_quotation_loses_its_page_s_markup_and_the_prose_around_it_does_not():
    assert publish.why_tokens("the [[box]] says `a [[lake|salt lake]] of {{convert|53|km2|sqmi}}`", resolver()) == [
        "the [[box]] says ", {"q": "a salt lake of 53 km2"}]


@pytest.mark.parametrize("text, shown", [
    ("from notes:AFG language; stored", ["from regions.tsv AFG language; stored"]),
    ("from notes:AFG.11_1 capitalOri", ["from regions.tsv AFG.11_1 capitalOri"]),
    ("the page notes: the name is old", ["the page notes: the name is old"]),
    ("`notes:AFG language`", [{"q": "notes:AFG language"}]),
])
def test_another_cell_is_named_by_its_table_s_name(text, shown):
    assert publish.why_tokens(text, resolver()) == shown


LINK, WIKI = ["belgium.be", "https://www.belgium.be/flanders"], ["Vlaanderen (nl.wikipedia)",
                                                                  "https://nl.wikipedia.org/w/index.php?oldid=270"]


@pytest.mark.parametrize("text, tokens", [
    (f"from web:{WEB} https://www.belgium.be/flanders (Region)", ["from ", LINK, " (Region)"]),
    (f"web:{WEB} (http://belgium.be/flanders/): it says", [LINK, ": it says"]),
    (f"web:{WEB} (https://www.belgium.be/flanders, stored 2026-12-10)", [LINK, " (stored 2026-12-10)"]),
    ("(wiki:nl:13@270, wiki:nl:13@270)", ["(", WIKI, ")"]),
    ("wiki:nl:13@270 (Vlaanderen) `Vlaams`", [WIKI, " ", {"q": "Vlaams"}]),
    ("wiki:nl:13@270 (Vlaanderen, wiki:nl:13@270) says", [WIKI, " says"]),
    ("wiki:nl:13@270 (Vlaanderen \u2014 WikiWoordenboek)", [WIKI]),
    # Another page, another title, or words of its own between them: nothing is said twice.
    (f"web:{WEB} https://www.belgium.be/wallonia", [LINK, " ", ["belgium.be", "https://www.belgium.be/wallonia"]]),
    ("wiki:nl:13@270 (Vlaanderen in 1830)", [WIKI, " (Vlaanderen in 1830)"]),
    (f"web:{WEB} and web:{WEB}", [LINK, " and ", LINK]),
])
def test_a_source_named_twice_side_by_side_is_named_once(text, tokens):
    assert publish.why_tokens(text, resolver()) == tokens


def test_a_private_link_in_a_reason_stops_the_run():
    with pytest.raises(PublishError, match="private link"):
        publish.why_tokens(f"see {PRIVATE[0]}/issues/1", resolver())


# ---------------------------------------------------------------------------- credits

def test_a_picture_credit_is_read_as_its_parts_and_a_mask_is_no_change():
    assert publish.picture_credit(f"{COMMONS}A b.svg (credit: Tomia &amp; Co) [CC BY-SA 4.0; changes: masked, keyline added]") == {
        "url": f"{COMMONS}A%20b.svg", "author": "Tomia & Co", "licence": "CC BY-SA 4.0", "changes": "keyline added"}
    assert publish.picture_credit(f"{COMMONS}A.svg [Public domain; changes: masked]") == {
        "url": f"{COMMONS}A.svg", "author": "", "licence": "Public domain"}


def test_a_fotw_picture_names_the_site_and_its_terms():
    credit = publish.picture_credit("https://www.crwflags.com/fotw/images/x/xx.gif (image by A. Vexillologist, FOTW "
                                    "Flags Of The World website at https://www.fotw.info/)")
    assert credit["author"] == "A. Vexillologist"
    assert credit["site"] == "FOTW Flags Of The World website at https://www.fotw.info/"
    assert "non-commercial" in credit["licence"]


@pytest.mark.parametrize("tail, changes", [("", None), (" [changes: masked, keyline added]", "keyline added")])
@pytest.mark.parametrize("part", ["", " (the emblem of the flag drawing)"])
def test_a_fotw_credit_keeps_what_part_of_the_drawing_the_picture_is(part, tail, changes):
    site = f"FOTW Flags Of The World website at https://www.fotw.info/{part}"
    credit = publish.picture_credit(f"https://www.crwflags.com/fotw/images/b/bw-franc.gif (image by O. Touzeau (2012), {site}){tail}")
    assert (credit["author"], credit["site"], credit.get("changes")) == ("O. Touzeau (2012)", site, changes)


def test_a_source_group_not_known_here_stops_the_run():
    assert publish.source_groups("<b>Map</b><br>one<br>two<br><b>Audio</b><br>three") == {
        "Map": ["one", "two"], "Audio": ["three"]}
    with pytest.raises(PublishError, match="Posters"):
        publish.source_groups("<b>Posters</b><br>one")


def test_two_pictures_from_one_file_are_told_apart_by_the_keyline():
    flag, arms = (f"{COMMONS}A.svg (credit: T) [CC0; changes: keyline added]", f"{COMMONS}A.svg (credit: T) [CC0]")
    row = {"source": f"{COMMONS}A.svg", "credit": "T"}
    assert publish._credit_line("flag1", row, [arms, flag]) == flag
    assert publish._credit_line("emblem1", row, [arms, flag]) == arms


def test_lines_that_do_not_settle_one_credit_give_none():
    lines = [f"{COMMONS}A.svg (credit: T) [CC0]", f"{COMMONS}A.svg (credit: U) [CC0]"]
    assert publish._credit_line("emblem1", {"source": f"{COMMONS}A.svg", "credit": "V"}, lines) is None
    assert publish._credit_line("emblem1", {"source": f"{COMMONS}B.svg", "credit": "T"}, lines) is None


def recording(name: str) -> dict:
    return {"key": "T1", "audio": [{"field": "placeAudio", "basename": "a.mp3", "commons_file": name, "spelling": "Gent"}]}


def test_a_recording_is_found_by_its_file_name_and_never_shown_uncredited():
    media = {"a.mp3": "media/00.mp3"}
    line = f"{COMMONS}Nl-Gent%C3%A9_x.ogg (audio: Ann, CC BY 3.0)"
    assert publish.audio_of(recording("Nl-Genté x.ogg"), media, [line]) == {"placeAudio": [
        {"file": "media/00.mp3", "spelling": "Gent",
         "credit": {"url": f"{COMMONS}Nl-Gent%C3%A9_x.ogg", "text": "Ann, CC BY 3.0"}}]}
    with pytest.raises(PublishError, match="no credit"):
        publish.audio_of(recording("Other.ogg"), media, [line])


def test_a_voice_of_america_sound_is_credited_by_its_page():
    line = "https://pronounce.voanews.com/modal.phrasedetail.php?id=77 (audio: Voice of America, Public domain)"
    got = publish.audio_of(recording("https://pronounce.voanews.com/sounds/77.mp3"), {"a.mp3": "media/00.mp3"}, [line])
    assert got["placeAudio"][0]["credit"]["text"] == "Voice of America, Public domain"


# ---------------------------------------------------------------------------- maps

def test_the_area_of_a_path_in_relative_and_absolute_steps():
    assert publish.drawn_area("M0 0H10V10H0Z") == 100
    assert publish.drawn_area("m5,5 10,0 0,10 -10,0z") == 100
    assert publish.drawn_area("M0 0L4 0L4 4L0 4ZM10 0l2 0l0 2l-2 0z") == 20
    with pytest.raises(PublishError, match="command c"):
        publish.drawn_area("M0 0c1 1 2 2 3 3")


def outline(code: str, side: int) -> str:
    return f'<path class="rg" data-code="{code}" d="M0 0h{side}v{side}h-{side}z"/>'


def test_the_reach_of_a_sea_zone_comes_from_the_regions_true_areas():
    # 100 tenths a side are 10 units, 100 units squared; 10,000 km2 on them makes a unit 10 km.
    assert publish.zone_reach(outline("BEL", 100), {"BEL": 10_000.0}) == 37.0
    assert publish.zone_reach(outline("BEL", 5), {"BEL": 10_000.0}) is None
    assert publish.zone_reach(outline("BEL", 100), {}) is None


def test_an_inset_has_a_reach_of_its_own_and_a_click_outline_gives_none():
    svg = (outline("BEL", 100) + '<g class="wifinset">' + outline("FRA", 100) + '</g><g class="wifq">'
           + outline("BEL", 400) + "</g>")
    assert publish.zone_reaches(svg, {"BEL": 10_000.0, "FRA": 40_000.0}) == [37.0, 18.5]


# ---------------------------------------------------------------------------- a whole deck

def png(size: tuple[int, int], colour: tuple[int, ...] = (200, 30, 40, 255)) -> bytes:
    out = io.BytesIO()
    Image.new("RGBA", size, colour).save(out, "PNG")
    return out.getvalue()


def note(code: str, key: str, level: int, tag: str, **fields) -> dict:
    source = fields.pop("source", "<b>Map</b><br>Natural Earth, https://www.naturalearthdata.com/")
    values = {"placeEng": code, "category": "Region", "source": source, "area": "10000",
              "map": f'<img src="{code}-m.svg">', "questionMap": '<img src="Q-b1.svg">', **fields}
    return {"code": code, "key": key, "level": level, "guid": f"guid-{key}", "media": [f"{code}-m.svg", "Q-b1.svg"],
            "tags": [f"WiF::level::{tag}", "WiF::continent::europe::western-europe"],
            "frame": {"width": 900, "height": 700}, "fields": values}


FLAG, ARMS = f"{COMMONS}Flanders.svg", f"{COMMONS}Arms.svg"

TABLES = {
    "regions.tsv": [{"code": "BE-VLG", "#why": f"placeOri: as web:{WEB} writes it"}],
    "currencies.tsv": [{"key": "C1", "#why": "code: ISO 4217"}],
    "second_level_units.tsv": [{"code": "BE-VAN", "parent": "BE-VLG"}],
    "m49.tsv": [{"Region Name": "Europe", "Sub-region Name": "Western Europe", "Country or Area": "Belgium"}],
    "no_image.tsv": [{"code": "BE-VAN", "role": "flag", "reason": "none found", "source": f"web:{WEB}"}],
    "pictures.tsv": [{"file": "assets/media/BE-VLG-f1.svg", "source": FLAG, "credit": "T"}],
    "mirrors/web/index.tsv": [{"sha": WEB, "url": "https://www.belgium.be/flanders"}],
    "mirrors/wikipedia/index.tsv": [{"code": "BEL", "wiki": "en", "title": "Belgium", "pageid": "3", "revid": "9",
                                     "file": "en/3.json"}],
}


@pytest.fixture
def world(tmp_path):
    """A data repository of one commit and a deck of three regions and a currency built from it."""
    repo, deck, out = tmp_path / "data", tmp_path / "deck", tmp_path / "site"
    for name, rows in TABLES.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8-sig" if name == "regions.tsv" else "utf-8", newline="") as fh:
            table = csv.DictWriter(fh, list(rows[0]), delimiter="\t")
            table.writeheader()
            table.writerows(rows)

    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(repo), "-c", "user.name=test", "-c", "user.email=test@example.org",
                               *args], check=True, capture_output=True, encoding="utf-8").stdout.strip()

    git("init", "-q")
    git("add", ".")
    git("commit", "-q", "-m", "tables")

    flanders = note(
        "BE-VLG", "T2", 1, "subdivision", placeEng="Flanders", placeOri="Vlaanderen", flag1='<img src="BE-VLG-f1.png">',
        descFlag1='<span class="lvl">Flag of a subdivision</span>',
        source=f"<b>Map</b><br>Natural Earth<br><b>Pictures</b><br>{FLAG} (credit: T) [CC0; changes: keyline added]")
    flanders["media"].append("BE-VLG-f1.png")
    manifest = {
        "data": {"commit": git("rev-parse", "HEAD")}, "copyright": {"fotw": "terms"},
        "notes": [note("BEL", "T1", 0, "country-or-territory", placeEng="Belgium", currency="Euro (EUR)"), flanders,
                  note("BE-VAN", "T3", 2, "second-level-subdivision", placeEng="Antwerp")],
        "currencies": {"notes": [{"key": "C1", "guid": "guid-C1", "tags": [], "media": [], "places": ["BEL"], "fields": {
            "currencyEng": "Euro", "code": "EUR", "subunit1": "cent", "source": "<b>Values</b><br>ISO 4217"}}]},
    }
    files = {"BEL-m.svg": b"<svg>1</svg>", "BE-VLG-m.svg": b"<svg>2</svg>", "BE-VAN-m.svg": b"<svg>2</svg>",
             "Q-b1.svg": f"<svg>{outline('BEL', 100)}{outline('BE-VLG', 50)}</svg>".encode(), "BE-VLG-f1.png": png((400, 200))}

    class World:
        def save(self, **parts) -> None:
            manifest.update(parts)
            deck.mkdir(exist_ok=True)
            (deck / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            with zipfile.ZipFile(deck / publish.PACKAGE, "w") as pack:
                pack.writestr("media", json.dumps({str(i): name for i, name in enumerate(files)}))
                for i, blob in enumerate(files.values()):
                    pack.writestr(str(i), blob)

        def publish(self) -> str:
            return publish.publish(deck, out, repo)

        @property
        def release(self) -> Path:
            return out / "releases" / json.loads((out / "current.json").read_text(encoding="utf-8"))["release"]

        def read(self, name: str):
            return json.loads((self.release / name).read_text(encoding="utf-8"))

    made = World()
    made.manifest, made.files, made.out, made.repo, made.deck, made.git = manifest, files, out, repo, deck, git
    made.save()
    return made


def test_a_release_holds_every_page_and_file_and_is_pointed_at(world):
    assert "3 regions, 1 currencies, 5 files" in world.publish()
    assert re.fullmatch(r"\d{4}-\d\d-\d\d-[0-9a-f]{8}", world.release.name)
    assert world.read("index.json")["data"] == world.manifest["data"]["commit"]
    media = world.read("media.json")
    assert set(media) == set(world.files)
    for name, path in media.items():
        assert path.split("/")[1].split(".")[0] == hashlib.sha256((world.out / path).read_bytes()).hexdigest()
        assert (world.out / path).read_bytes() == world.files[name]
    assert media["BE-VLG-m.svg"] == media["BE-VAN-m.svg"], "equal files are stored once"
    assert {p.stem for p in (world.release / "entities").iterdir()} == {"T1", "T2", "T3", "C1", "sources"}


def test_a_release_lists_every_site_its_pages_link_to(world):
    world.publish()
    listed = {name for name, _, _ in world.read("entities/sources.json")}
    linked = {publish.site(url) for page in (world.release / "entities").glob("*.json")
              for url in re.findall(r'https?://[^\s"<>\\]+', page.read_text(encoding="utf-8"))}
    assert linked and listed == linked


def test_the_index_has_a_row_for_every_card(world):
    world.publish()
    index = world.read("index.json")
    rows = [dict(zip(index["regionColumns"], row, strict=True)) for row in index["regions"]]
    assert [(r["code"], r["level"], r["country"], r["parent"], r["flags"]) for r in rows] == [
        ("BEL", 0, "BEL", "", 0), ("BE-VLG", 1, "BEL", "", 1), ("BE-VAN", 2, "BEL", "BE-VLG", 0)]
    assert index["labels"] == {"europe": "Europe", "western-europe": "Western Europe"}
    money = dict(zip(index["currencyColumns"], index["currencies"][0], strict=True))
    assert (money["code"], money["places"], money["subunits"]) == ("EUR", ["BEL"], ["cent"])


def test_the_index_holds_the_iso_codes_that_are_not_the_cards_own(world):
    belgium, flanders, antwerp = world.manifest["notes"]
    belgium["fields"].update(iso3166_1Alpha2="BE", iso3166_1Alpha3="BEL", iso3166_1Numeric="056")
    flanders["fields"]["iso3166_2"] = "BE-VLG"
    antwerp["fields"]["iso3166_2"] = "BE-ANT"
    world.save()
    world.publish()
    index = world.read("index.json")
    assert [dict(zip(index["regionColumns"], row))["iso"] for row in index["regions"]] == [["BE", "056"], [], ["BE-ANT"]]


@pytest.mark.parametrize("fields, signs", [
    ({"symbol": "&euro;", "subunit1Symbol": "c", "subunit3Symbol": "c"}, ["€", "c"]),
    ({"symbol": '<svg viewBox="0 0 1 1"><title>\u20c1</title><path d="M0 0"/></svg>'}, ["\u20c1"]),
    ({"symbol": '<svg viewBox="0 0 1 1"><path d="M0 0"/></svg>', "subunit2Symbol": "<b>¢</b>"}, ["¢"]),
    ({}, []),
])
def test_the_index_holds_a_currencys_signs_as_text(world, fields, signs):
    money = world.manifest["currencies"]["notes"][0]["fields"]
    money.update(fields, source=f"<b>Sign</b><br>{COMMONS}Sign.svg")
    world.save()
    world.publish()
    index = world.read("index.json")
    assert dict(zip(index["currencyColumns"], index["currencies"][0]))["signs"] == signs


@pytest.mark.parametrize("name, language, territory, tags", [
    # As many parts as languages, and as many once English is left out.
    ("België / Belgique", "Dutch / French", "BEL", ["nl", "fr"]),
    ("ئۈرۈمچى / 乌鲁木齐", "Uyghur / Mandarin Chinese", "CHN", ["ug", "zh-Hans"]),
    ("الإمارات العربية المتحدة", "English / Arabic", "ARE", ["ar"]),
    ("Akrotiri and Dhekelia / Ακρωτήρι και Δεκέλεια", "English / Greek", "XAD", ["en", "el"]),
    # One part of several languages: by its script, else the first.
    ("केंद्रीय प्रभाग", "Hindi / Fijian / English", "FJI", ["hi"]),
    ("Vunisea", "Hindi / Fijian / English", "FJI", ["fj"]),
    ("افغانستان", "Dari / Pashto", "AFG", ["prs"]),
    # One language for several parts, and parts whose languages cannot be told.
    ("Кемеровская область / Кузбасс", "Russian", "RUS", ["ru", "ru"]),
    ("cent / цент", "English / Greek / Bulgarian", "", ["en", "bg"]),
    ("Мордовиясь / Мордовия", "Erzya / Moksha / Russian", "RUS", ["", ""]),
    # A language of two scripts, the letterforms of Chinese, and a language without a code.
    ("ᠥᠪᠥᠷ ᠮᠣᠩᠭᠣᠯ / 内蒙古", "Mongolian / Mandarin Chinese", "CHN", ["mn-Mong", "zh-Hans"]),
    ("Монгол Улс", "Mongolian", "MNG", ["mn"]),
    ("香港", "Cantonese / English", "HKG", ["zh-Hant-HK"]),
    ("Nzwani / Anjouan", "Comorian / French", "COM", ["", "fr"]),
    ("Val d'Aran / Vall d'Aran", "Occitan / Catalan", "ESP", ["oc", "ca"]),
    # Two languages of one name, kept apart by their articles' titles.
    ("Bulawayo", "Northern Ndebele / Shona / English", "ZWE", ["nd"]),
    ("UMasipala wesiYingi weNkangala", "Southern Ndebele", "ZAF", ["nr"]),
])
def test_each_part_of_a_native_name_has_the_tag_of_its_own_language(name, language, territory, tags):
    assert languagetags.tags(name, language, territory) == tags


@pytest.mark.parametrize("name, language, tags", [
    ("लेह / कारगिल", "Hindi / English", ["hi", "hi"]),
    ("Cluain Meala / An tAonach", "English / Irish", ["ga", "ga"]),
    ("سِریٖنَگَر / جۆم", "Kashmiri / Hindi / English", ["ks", "ks"]),
    ("Kotka / Kouvola", "Finnish / Swedish", ["", ""]),
    ("Pretoria / Kaapstad / Bloemfontein", "Zulu / Xhosa / English", ["", "", ""]),
])
def test_two_capitals_are_not_one_name_in_two_languages(name, language, tags):
    assert languagetags.tags(name, language, places=name.count(" / ") + 1) == tags


def test_two_capitals_in_two_languages_go_city_by_city():
    name = "ශ්‍රී ජයවර්ධනපුර කෝට්ටේ / ஸ்ரீ ஜெயவர்தனபுர கோட்டே / කොළඹ / கொழும்பு"
    assert languagetags.tags(name, "Sinhala / Tamil", places=2) == ["si", "ta", "si", "ta"]


def test_the_release_gives_the_language_of_each_native_name(world):
    flanders, money = world.manifest["notes"][1]["fields"], world.manifest["currencies"]["notes"][0]["fields"]
    flanders.update(language="Dutch", capitalEng="Leuven / Hasselt", capitalOri="Leuven / Hasselt")
    money.update(language="English / Greek / Bulgarian", currencyOri="Euro / Ευρώ / Евро", subunit1Ori="cent / цент")
    world.save()
    world.publish()
    assert world.read("entities/T2.json")["lang"] == {"placeOri": ["nl"], "capitalOri": ["nl", "nl"]}
    assert world.read("entities/C1.json")["lang"] == {"currencyOri": ["en", "el", "bg"], "subunit1Ori": ["en", "bg"]}
    index = world.read("index.json")
    row = dict(zip(index["regionColumns"], index["regions"][1], strict=True))
    assert (row["nativeLang"], row["capitalLang"]) == (["nl"], ["nl", "nl"])
    assert dict(zip(index["currencyColumns"], index["currencies"][0], strict=True))["nativeLang"] == ["en", "el", "bg"]


def test_a_language_without_a_row_stops_the_run(world):
    world.manifest["notes"][1]["fields"]["language"] = "Dutch / Klingon"
    world.save()
    with pytest.raises(PublishError, match="T2: no tag for Klingon"):
        world.publish()


def test_a_page_carries_its_picture_its_credit_and_its_reasons(world):
    world.publish()
    page = world.read("entities/T2.json")
    (flag,) = page["pictures"]
    assert (flag["file"], flag["width"], flag["height"], flag["caption"]) == (world.read("media.json")["BE-VLG-f1.png"], 400, 200, "")
    assert flag["credit"] == {"url": FLAG, "author": "T", "licence": "CC0", "changes": "keyline added"}
    assert page["why"] == {"placeOri": ["as ", ["belgium.be", "https://www.belgium.be/flanders"], " writes it"]}
    assert world.read("entities/T3.json")["noImage"]["flag"][0] == "none found. "
    assert world.read("entities/T1.json")["currencies"] == [{"text": "Euro (EUR)", "key": "C1"}]
    with Image.open(world.release / "thumbs/T2.webp") as small:
        assert small.size == (128, 64)


GREEN, BLUE = (20, 160, 60, 255), (30, 60, 200, 255)


def give_emblem(world, at: int) -> None:
    """A masked emblem for the note at ``at``, blue, with its unmasked twin, green."""
    note = world.manifest["notes"][at]
    code, fields = note["code"], note["fields"]
    world.files |= {f"{code}-e1.png": png((100, 200), BLUE), f"{code}-e1u.png": png((100, 200), GREEN)}
    note["media"] += [f"{code}-e1.png", f"{code}-e1u.png"]
    credit = f"{ARMS} (credit: T) [CC0]"
    fields.update(emblem1=f'<img src="{code}-e1.png">', emblem1Full=f'<img src="{code}-e1u.png">',
                  source=fields["source"] + ("<br>" if "<b>Pictures</b>" in fields["source"] else "<br><b>Pictures</b><br>") + credit)
    with (world.repo / "pictures.tsv").open("a", encoding="utf-8", newline="") as fh:
        fh.write(f"assets/media/{code}-e1.svg\t{ARMS}\tT\n")
    world.git("commit", "-q", "-a", "-m", "an emblem")
    world.save(data={"commit": world.git("rev-parse", "HEAD")})


def thumbnails(world) -> dict[str, tuple[tuple[int, int], str]]:
    """``key -> (size, the strongest colour)`` of the release's thumbnails."""
    out = {}
    for path in (world.release / "thumbs").iterdir():
        with Image.open(path) as small:
            red, green, blue = small.convert("RGB").getpixel((small.width // 2, small.height // 2))
            out[path.stem] = small.size, max((red, "red"), (green, "green"), (blue, "blue"))[1]
    return out


def test_a_thumbnail_is_the_first_flag_else_the_first_emblem_unmasked(world):
    give_emblem(world, 1)     # beside its flag
    give_emblem(world, 2)     # and no flag
    world.publish()
    assert thumbnails(world) == {"T2": ((128, 64), "red"), "T3": ((32, 64), "green")}, "BEL has neither"
    index = world.read("index.json")
    rows = [dict(zip(index["regionColumns"], row)) for row in index["regions"]]
    assert {r["key"] for r in rows if r["flags"] or r["emblems"]} == set(thumbnails(world))


def test_a_masked_picture_without_a_twin_is_its_own_thumbnail(world):
    give_emblem(world, 2)
    del world.manifest["notes"][2]["fields"]["emblem1Full"]
    world.save()
    world.publish()
    assert thumbnails(world)["T3"] == ((32, 64), "blue")


def test_thumbnails_kept_from_another_rule_are_made_again(world):
    give_emblem(world, 2)
    world.publish()
    made = thumbnails(world)
    cache = world.out / "unpacked.json"
    kept = json.loads(cache.read_text(encoding="utf-8"))
    (world.out / "thumbs" / "T3.webp").unlink()
    flag_only = {name: kept["stamp"][name] for name in ("size", "mtime")} | {"thumb": publish.THUMB_BOX[1]}
    cache.write_text(json.dumps(kept | {"stamp": flag_only}), encoding="utf-8")
    world.publish()
    assert thumbnails(world) == made


def test_a_map_to_browse_by_says_whom_it_does_not_show(world):
    world.publish()
    maps = world.read("maps.json")
    assert set(maps) == {"europe::western-europe:0", "BEL:1"}, "no map shows the second-level unit"
    assert maps["BEL:1"]["missing"] == [] and maps["BEL:1"]["reach"] == [[37.0]]


def test_the_same_deck_gives_the_same_bytes_again(world):
    def written() -> dict[str, bytes]:
        return {p.relative_to(world.out).as_posix(): p.read_bytes() for p in world.out.rglob("*") if p.is_file()}

    world.publish()
    first = written()
    world.publish()                                     # from what the first run kept
    assert written() == first
    (world.out / "unpacked.json").unlink()
    world.publish()                                     # from the package again
    assert written() == first


def test_another_deck_from_the_same_data_is_another_release(world):
    world.publish()
    first, before = world.release, world.read("media.json")
    world.files["BEL-m.svg"] = b"<svg>drawn again</svg>"
    world.save()
    world.publish()
    assert world.release != first and world.read("media.json") != before
    assert json.loads((first / "media.json").read_text(encoding="utf-8")) == before, "a release never changes"


def test_the_tables_are_read_at_the_decks_commit_not_as_they_stand(world):
    (world.repo / "regions.tsv").write_text("code\t#why\nBE-VLG\tplaceOri: edited since\n", encoding="utf-8")
    world.publish()
    assert "edited since" not in json.dumps(world.read("entities/T2.json"))


WATER_WHY = "placeEng: the title of its article, wiki:en:3@9 ;; geomSource, geomId: read off the chart"
WATERS = [
    {"key": "P1", "code": "Q1", "kind": "ocean", "area": "", "outlineArea": "900", "countries": "", "partOf": "", "ocean": "",
     "flowsIntoCode": "", "#why": ""},
    {"key": "P2", "code": "Q2", "kind": "sea", "area": "", "outlineArea": "30", "countries": "BEL", "partOf": "Q1", "ocean": "Q1",
     "flowsIntoCode": "", "#why": ""},
    {"key": "P3", "code": "-", "kind": "sea", "area": "", "outlineArea": "50", "countries": "BEL", "partOf": "Q2", "ocean": "Q1",
     "flowsIntoCode": "", "#why": WATER_WHY},
    {"key": "P4", "code": "Q4", "kind": "lake", "area": "7", "outlineArea": "8", "countries": "BEL", "partOf": "", "ocean": "",
     "flowsIntoCode": "Q2", "#why": ""},
]
OSM = 'Overture; © OpenStreetMap contributors, <a href="https://www.openstreetmap.org/copyright">licence</a>'


def add_waters(world) -> list[dict]:
    """An ocean, a sea in it, a bay in the sea and a lake that drains to it."""
    with (world.repo / "physical_features.tsv").open("w", encoding="utf-8-sig", newline="") as fh:
        table = csv.DictWriter(fh, list(WATERS[0]), delimiter="\t")
        table.writeheader()
        table.writerows(WATERS)
    world.git("add", ".")
    world.git("commit", "-q", "-m", "waters")
    notes = []
    for row, name, group in zip(WATERS, ("Ocean", "Sea", "Bay", "Lake"), ("ocean", "sea", "bay", "lake")):
        key = row["key"]
        world.files[f"{key}-m.svg"] = f'<svg xmlns="http://www.w3.org/2000/svg" width="1332" height="768"><path id="{key}"/></svg>'.encode()
        notes.append({"key": key, "guid": f"guid-{key}", "tags": [f"WiF::physical-type::water::{group}"],
                      "media": [f"{key}-m.svg", "T-w.svg"], "fields": {
                          "placeEng": name, "category": group, "featureCode": row["code"], "map": f'<img src="{key}-m.svg">',
                          "questionMap": '<img src="T-w.svg" data-code="Q1">', "mapCredit": "Contains OpenStreetMap data",
                          "source": f"<b>Map</b><br>Natural Earth<br>On the map to tap: {OSM}<br><b>Values</b><br>An article"}})
    world.files["T-w.svg"] = b"<svg>tap</svg>"
    notes[2]["fields"].update(placeOri="Baai", language="Dutch", qualifier="Belgium")
    world.save(features={"notes": notes}, data={"commit": world.git("rev-parse", "HEAD")})
    return notes


def test_a_release_with_waters_lists_them_largest_first_and_links_them(world):
    add_waters(world)
    assert "3 regions, 1 currencies, 4 waters, 10 files" in world.publish()
    index = world.read("index.json")
    rows = [dict(zip(index["waterColumns"], row, strict=True)) for row in index["waters"]]
    assert [(r["key"], r["name"], r["group"], r["countries"], r["partOf"]) for r in rows] == [
        ("P1", "Ocean", "ocean", [], []), ("P3", "Bay (Belgium)", "bay", ["BEL"], ["P2", "P1"]),
        ("P2", "Sea", "sea", ["BEL"], ["P1"]), ("P4", "Lake", "lake", ["BEL"], [])]
    assert (rows[1]["native"], rows[1]["nativeLang"]) == ("Baai", ["nl"])
    assert world.read("entities/P4.json")["flowsInto"] == "P2" and world.read("entities/P3.json")["flowsInto"] is None


def test_a_waters_page_carries_its_map_its_credits_and_its_reasons(world):
    notes = add_waters(world)
    world.publish()
    page = world.read("entities/P3.json")
    assert page["map"] == {"layers": [world.read("media.json")["P3-m.svg"]], "width": 1332, "height": 768, "dots": [],
                           "credit": [], "sources": [["Natural Earth"]]}, "the credit is the other map's"
    assert page["tapMap"]["file"] == world.read("media.json")["T-w.svg"]
    assert page["tapMap"]["sources"][1] == ["Overture; © OpenStreetMap contributors, ",
                                            ["licence", "https://www.openstreetmap.org/copyright"]]
    assert page["why"]["geomSource"] == ["read off the chart"]
    assert page["why"]["placeEng"][1] == ["Belgium (en.wikipedia)", "https://en.wikipedia.org/w/index.php?oldid=9"]
    notes[2]["fields"]["source"] = notes[2]["fields"]["source"].replace("On the map to tap: ", "")
    world.save()
    world.publish()
    assert world.read("entities/P3.json")["map"]["credit"] == ["Contains OpenStreetMap data"]


def test_a_release_without_waters_says_nothing_of_them(world):
    world.publish()
    assert not {"waters", "waterColumns"} & set(world.read("index.json"))


@pytest.mark.parametrize("spoil, message", [
    (lambda notes: notes.pop(), r"alone: \['P4'\]"),
    (lambda notes: notes[0]["fields"].update(source="<b>Map</b><br>A<br><b>Audio</b><br>B"), "no place for the credits of"),
    (lambda notes: notes[0].update(tags=["WiF::physical-type::ice::glacier"]), "no water: ice"),
    (lambda notes: notes[0]["media"].append("gone.svg"), "not in the package"),
])
def test_waters_that_cannot_be_published_whole_stop_the_run(world, spoil, message):
    spoil(add_waters(world))
    world.save()
    with pytest.raises(PublishError, match=message):
        world.publish()
    assert not (world.out / "current.json").exists()


@pytest.mark.parametrize("spoil, message", [
    (lambda w: w.save(data={**w.manifest["data"], "state": "the data checkout has uncommitted changes"}), "uncommitted"),
    (lambda w: w.save(data={"commit": "0" * 40}), "not a tree object"),
    (lambda w: w.save(currencies=None), "world deck"),
    (lambda w: (w.files.pop("BE-VAN-m.svg"), w.save()), "not in the package"),
    (lambda w: (w.manifest["notes"][1]["fields"].update(source="<b>Map</b><br>Natural Earth"), w.save()), "no one credit"),
    (lambda w: (w.manifest["notes"][0]["fields"].update(currency="Franc"), w.save()), "no currency note"),
    (lambda w: w.save(notes=w.manifest["notes"][1:]), "no country card BEL"),
    (lambda w: (w.files.update({"BEL-m.svg": b"<svg><script>1</script></svg>"}), w.save()), "BEL-m.svg holds more than a drawing"),
    (lambda w: (w.manifest["currencies"]["notes"][0]["fields"].update(symbol="<b>x</b>"), w.save()), "no drawing"),
])
def test_what_cannot_be_published_whole_is_not_pointed_at(world, spoil, message):
    spoil(world)
    with pytest.raises(PublishError, match=message):
        world.publish()
    assert not (world.out / "current.json").exists()


def test_a_run_that_stops_leaves_the_release_before_it_whole(world):
    world.publish()
    before = {p: p.read_bytes() for p in world.out.rglob("*") if p.is_file()}
    world.manifest["currencies"]["notes"][0]["places"] = ["XXX"]     # the last thing worked out
    world.save()
    with pytest.raises(PublishError, match="unknown places"):
        world.publish()
    assert {p: p.read_bytes() for p in before if p.name != "unpacked.json"} == {
        p: blob for p, blob in before.items() if p.name != "unpacked.json"}


def test_the_command_says_why_it_stopped(world, monkeypatch, capsys):
    monkeypatch.setenv("WIF_TABLES", str(world.repo))
    assert publish.main([str(world.deck), "--to", str(world.out)]) == 0
    assert "3 regions" in capsys.readouterr().out
    world.save(currencies=None)
    assert publish.main([str(world.deck), "--to", str(world.out)]) == 1
    assert "world deck" in capsys.readouterr().err
