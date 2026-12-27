"""The website's release: every value, picture and credit of a finished deck, and nothing it cannot credit."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import subprocess
import zipfile

import pytest
from PIL import Image

from src import publish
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


def test_a_reason_keeps_its_quotations_and_turns_its_cites_into_links():
    assert publish.why_tokens(f"the article `Vlaanderen` (wiki:nl:13@270), web:{WEB}", resolver()) == [
        "the article ", {"q": "Vlaanderen"}, " (",
        ["Vlaanderen (nl.wikipedia)", "https://nl.wikipedia.org/w/index.php?oldid=270"], "), ",
        ["belgium.be", "https://www.belgium.be/flanders"]]


def test_a_cite_with_no_public_address_stays_as_written():
    r = resolver()
    assert publish.why_tokens("from web:ffffffffffffffff alone", r) == ["from web:ffffffffffffffff alone"]
    assert r.unresolved == {"web": 1}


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


# ---------------------------------------------------------------------------- a whole deck

def png(size: tuple[int, int]) -> bytes:
    out = io.BytesIO()
    Image.new("RGBA", size, (200, 30, 40, 255)).save(out, "PNG")
    return out.getvalue()


def note(code: str, key: str, level: int, tag: str, **fields) -> dict:
    source = fields.pop("source", "<b>Map</b><br>Natural Earth, https://www.naturalearthdata.com/")
    values = {"placeEng": code, "category": "Region", "source": source, "area": "10000",
              "map": f'<img src="{code}-m.svg">', "questionMap": '<img src="Q-b1.svg">', **fields}
    return {"code": code, "key": key, "level": level, "guid": f"guid-{key}", "media": [f"{code}-m.svg", "Q-b1.svg"],
            "tags": [f"WiF::level::{tag}", "WiF::continent::europe::western-europe"],
            "frame": {"width": 900, "height": 700}, "fields": values}


FLAG = f"{COMMONS}Flanders.svg"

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

        def read(self, name: str):
            return json.loads((out / "releases" / manifest["data"]["commit"] / name).read_text(encoding="utf-8"))

    made = World()
    made.manifest, made.files, made.out, made.repo, made.deck = manifest, files, out, repo, deck
    made.save()
    return made


def test_a_release_holds_every_page_and_file_and_is_pointed_at(world):
    assert "3 regions, 1 currencies, 5 files" in world.publish()
    commit = world.manifest["data"]["commit"]
    assert json.loads((world.out / "current.json").read_text(encoding="utf-8")) == {"release": commit}
    media = world.read("media.json")
    assert set(media) == set(world.files)
    for name, path in media.items():
        assert path.split("/")[1].split(".")[0] == hashlib.sha256((world.out / path).read_bytes()).hexdigest()
        assert (world.out / path).read_bytes() == world.files[name]
    assert media["BE-VLG-m.svg"] == media["BE-VAN-m.svg"], "equal files are stored once"
    assert {p.stem for p in (world.out / "releases" / commit / "entities").iterdir()} == {"T1", "T2", "T3", "C1"}


def test_the_index_has_a_row_for_every_card(world):
    world.publish()
    index = world.read("index.json")
    rows = [dict(zip(index["regionColumns"], row, strict=True)) for row in index["regions"]]
    assert [(r["code"], r["level"], r["country"], r["parent"], r["flags"]) for r in rows] == [
        ("BEL", 0, "BEL", "", 0), ("BE-VLG", 1, "BEL", "", 1), ("BE-VAN", 2, "BEL", "BE-VLG", 0)]
    assert index["labels"] == {"europe": "Europe", "western-europe": "Western Europe"}
    money = dict(zip(index["currencyColumns"], index["currencies"][0], strict=True))
    assert (money["code"], money["places"], money["subunits"]) == ("EUR", ["BEL"], ["cent"])


def test_a_page_carries_its_picture_its_credit_and_its_reasons(world):
    world.publish()
    page = world.read("entities/T2.json")
    (flag,) = page["pictures"]
    assert (flag["file"], flag["width"], flag["height"], flag["caption"]) == (world.read("media.json")["BE-VLG-f1.png"], 400, 200, "")
    assert flag["credit"] == {"url": FLAG, "author": "T", "licence": "CC0", "changes": "keyline added"}
    assert page["why"] == {"placeOri": ["as ", ["belgium.be", "https://www.belgium.be/flanders"], " writes it"]}
    assert world.read("entities/T3.json")["noImage"]["flag"][0] == "none found. "
    assert world.read("entities/T1.json")["currencies"] == [{"text": "Euro (EUR)", "key": "C1"}]
    with Image.open(world.out / "releases" / world.manifest["data"]["commit"] / "thumbs/T2.webp") as small:
        assert small.size == (128, 64)


def test_a_map_to_browse_by_says_whom_it_does_not_show(world):
    world.publish()
    maps = world.read("maps.json")
    assert set(maps) == {"europe::western-europe:0", "BEL:1"}, "no map shows the second-level unit"
    assert maps["BEL:1"]["missing"] == [] and maps["BEL:1"]["reach"] == [37.0]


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


def test_the_tables_are_read_at_the_decks_commit_not_as_they_stand(world):
    (world.repo / "regions.tsv").write_text("code\t#why\nBE-VLG\tplaceOri: edited since\n", encoding="utf-8")
    world.publish()
    assert "edited since" not in json.dumps(world.read("entities/T2.json"))


@pytest.mark.parametrize("spoil, message", [
    (lambda w: w.save(data={**w.manifest["data"], "state": "the data checkout has uncommitted changes"}), "uncommitted"),
    (lambda w: w.save(data={"commit": "0" * 40}), "not a tree object"),
    (lambda w: w.save(currencies=None), "world deck"),
    (lambda w: (w.files.pop("BE-VAN-m.svg"), w.save()), "not in the package"),
    (lambda w: (w.manifest["notes"][1]["fields"].update(source="<b>Map</b><br>Natural Earth"), w.save()), "no one credit"),
    (lambda w: (w.manifest["notes"][0]["fields"].update(currency="Franc"), w.save()), "no currency note"),
    (lambda w: w.save(notes=w.manifest["notes"][1:]), "no country card BEL"),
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
