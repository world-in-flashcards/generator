"""The fetcher: a file is put in place only at its listed hash, and whatever cannot be got is listed, not fatal."""
from __future__ import annotations

import csv
import hashlib
import io
import zipfile

import pytest
from PIL import Image

from src import datalock, datasets, fetch, government, picturelist, safewrite
from src.fetchlist import LIST_COLUMNS, render

COMMONS = "https://commons.wikimedia.org/wiki/File:"
UPLOAD = "https://upload.wikimedia.org/wikipedia/commons"
GIF = "https://www.crwflags.com/fotw/images/x/xx.gif"
SWE, NOR, OURS, SOUND, GADM, EEZ = b"<svg>swe</svg>", b"norway", b"<svg>ours</svg>", b"mp3", b"gadm" * 50, b"zone"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Response:
    def __init__(self, data: bytes = b"", status: int = 200, headers: dict | None = None, cut: bool = False):
        self.content, self.status_code, self.url, self.cut = data, status, "", cut
        self.headers = {"Content-Length": str(len(data)), **(headers or {})}
        self.encoding = "utf-8"
        self.text = data.decode("utf-8", "replace")

    def iter_content(self, _size):
        yield self.content[:2]
        if self.cut:
            raise ConnectionError("cut off")
        yield self.content[2:]

    def close(self):
        pass


class Web:
    """Answers by address, in place of `requests`; a list is answered one by one."""

    def __init__(self, pages: dict):
        self.pages, self.asked = pages, []

    def get(self, url, **_):
        self.asked.append(url)
        found = self.pages.get(url)
        if isinstance(found, list):
            found = found.pop(0)
        if found is None:
            return Response(b"", 404)
        return found if isinstance(found, Response) else Response(found)


@pytest.fixture
def gif() -> bytes:
    out = io.BytesIO()
    picture = Image.new("P", (30, 20))
    picture.putpalette([0, 0, 0, 200, 30, 40] + [0] * 762)
    picture.paste(1, (5, 5, 15, 15))
    picture.save(out, "GIF")
    return out.getvalue()


@pytest.fixture
def home(tmp_path, monkeypatch, gif):
    """A data checkout with the lists, and nothing fetched."""
    data, tables, media = tmp_path / "datasets", tmp_path / "tables", tmp_path / "media"
    monkeypatch.setenv(datasets.ENV, str(data))
    monkeypatch.setenv(datasets.TABLES_ENV, str(tables))
    monkeypatch.setenv(datasets.MEDIA_ENV, str(media))
    monkeypatch.setattr(safewrite, "NOTES_ROOT", tables.resolve())
    data.mkdir()
    media.mkdir()
    (tables / "redraws").mkdir(parents=True)
    (tables / "redraws/DNK-e1.svg").write_bytes(OURS)
    original = tmp_path / "xx.gif"
    original.write_bytes(gif)
    piece = picturelist.cut(original, (5, 5, 15, 15), picturelist.DISC)

    def picture(file, how, address, content, **more):
        return {**{c: "" for c in picturelist.COLUMNS}, "file": file, "how": how, "address": address,
                "bytes": str(len(content)), "sha256": sha(content), "licence": "CC0", "credit": "A", **more}

    (tables / "pictures.tsv").write_text(render(picturelist.COLUMNS, [
        picture("assets/media/SWE-f1.svg", "url", f"{UPLOAD}/1/Sweden.svg", SWE, version="2026-01-01T00:00:00Z",
                source=f"{COMMONS}Sweden.svg"),
        picture("data/commons/NOR-f1.png", "url", f"{UPLOAD}/2/Norway.png", NOR, source=f"{COMMONS}Norway.png"),
        picture("data/fotw_images/FIN-e1.png", "disc", GIF, piece, box="5,5,15,15", source=GIF),
        picture("data/reconstructed/DNK-e1.svg", "own", "redraws/DNK-e1.svg", OURS, source="https://a.example/x"),
    ]), encoding="utf-8")
    head = "file\tsource\tlicence\tauthor\tcommons_file\tmp3\tbytes\tsha256\tneeded\n"
    (tables / "mirrors/audio").mkdir(parents=True)
    (tables / "mirrors/audio_currency").mkdir()
    (tables / "mirrors/audio/sources.tsv").write_text(
        head + f"SWE-pa1.mp3\tp\tCC0\tB\tx.ogg\t{UPLOAD}/x.mp3\t{len(SOUND)}\t{sha(SOUND)}\tbuild\n"
               f"OLD-pa1.mp3\tp\tCC0\tB\ty.ogg\t{UPLOAD}/y.mp3\t{len(SOUND)}\t{sha(SOUND)}\t\n", encoding="utf-8")
    (tables / "mirrors/audio_currency/sources.tsv").write_text(head, encoding="utf-8")
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as held:
        held.writestr("folder/eez.gpkg", EEZ)
    archive = archive.getvalue()

    def boundary(file, how, address, content, member=""):
        return {"file": file, "how": how, "address": address, "member": member, "bytes": str(len(content)),
                "sha256": sha(content), "dataset": "D", "licence": "L"}

    (tables / "fetch_list.tsv").write_text(render(LIST_COLUMNS, [
        boundary("data/boundaries/eez.gpkg", "member", "data/boundaries/eez.zip", EEZ, "folder/eez.gpkg"),
        boundary("data/boundaries/eez.zip", "hand", "https://form.example/", archive),
        boundary("data/boundaries/gadm.gpkg", "url", "https://gadm.example/gadm.gpkg", GADM),
    ]), encoding="utf-8")
    return tmp_path, archive


def net(pages: dict, versions=None) -> tuple[fetch.Net, Web]:
    web = Web(pages)
    hosts = government.Hosts(web, sleep=lambda _s: None, backoff=(0,), log=lambda _t: None)
    return fetch.Net(hosts, versions or (lambda wanted: {})), web


def everything(gif) -> dict:
    return {f"{UPLOAD}/1/Sweden.svg": SWE, f"{UPLOAD}/2/Norway.png": NOR, GIF: gif, f"{UPLOAD}/x.mp3": SOUND,
            "https://gadm.example/gadm.gpkg": GADM}


def run(home, client, *args) -> tuple[int, list[dict]]:
    report = home[0] / "missing.tsv"
    code = fetch.main([*args, "--report", str(report)], client)
    return code, list(csv.DictReader(report.open(encoding="utf-8"), delimiter="\t"))


def test_pictures_come_from_their_source_the_data_repository_or_a_cut(home, gif):
    client, _web = net(everything(gif))
    code, missing = run(home, client, "--pictures")
    assert (code, missing) == (0, [])
    media = home[0] / "media"
    assert (media / "checked/SWE-f1.svg").read_bytes() == SWE
    assert (media / "reconstructed/DNK-e1.svg").read_bytes() == OURS
    assert Image.open(media / "fotw_images/FIN-e1.png").size == (10, 10)
    assert not list(media.rglob("*.part"))
    assert (media / "commons/sources.tsv").read_text(encoding="utf-8-sig") == \
        f"file\tsource\tlicence\tcredit\tnote\tkeyline\nNOR-f1.png\t{COMMONS}Norway.png\tCC0\tA\t\t\n"


def test_a_page_disc_is_cut_from_the_page_its_address_names(home, gif):
    """The PDF is asked for without its `#page=N`, and the disc is cut from that page's picture."""
    pages = [Image.new("RGB", (30, 20), (0, 0, 200)), Image.new("RGB", (30, 20), (200, 30, 40))]
    pages[1].paste((255, 255, 255), (8, 6, 20, 14))
    pdf = io.BytesIO()
    pages[0].save(pdf, "PDF", save_all=True, append_images=pages[1:])
    pdf = pdf.getvalue()
    address = "https://gov.example/ViewDocument?id=7"
    held = home[0] / "notification.pdf"
    held.write_bytes(pdf)
    piece = picturelist.cut(held, (4, 4, 16, 16), picturelist.PAGE_DISC, 2)
    table = home[0] / "tables/pictures.tsv"
    row = {**{c: "" for c in picturelist.COLUMNS}, "file": "data/government/EST-e1.png", "how": "page-disc",
           "address": f"{address}#page=2", "box": "4,4,16,16", "bytes": str(len(piece)), "sha256": sha(piece),
           "source": address, "licence": "Free reproduction", "credit": "Government", "note": "page web:3333333333333333"}
    with table.open("a", encoding="utf-8", newline="") as out:
        out.write("\t".join(row[c] for c in picturelist.COLUMNS) + "\n")
    client, web = net({**everything(gif), address: pdf})
    code, missing = run(home, client, "--pictures")
    assert (code, missing) == (0, [])
    assert (home[0] / "media/government/EST-e1.png").read_bytes() == piece
    assert address in web.asked and not any("#page" in url for url in web.asked)


def test_what_cannot_be_got_is_listed_and_the_rest_is_fetched(home, gif):
    pages = {**everything(gif), f"{UPLOAD}/2/Norway.png": b"n0rway"}
    del pages["https://gadm.example/gadm.gpkg"]
    client, _web = net(pages)
    code, missing = run(home, client, "--all")
    assert code == 1
    reasons = {row["file"]: row["reason"] for row in missing}
    assert set(reasons) == {"data/commons/NOR-f1.png", "data/boundaries/gadm.gpkg", "data/boundaries/eez.zip",
                            "data/boundaries/eez.gpkg"}
    assert "another version" in reasons["data/commons/NOR-f1.png"]
    assert "404" in reasons["data/boundaries/gadm.gpkg"]
    assert "a person downloads it" in reasons["data/boundaries/eez.zip"]
    assert not (home[0] / "media/commons/NOR-f1.png").exists()
    assert (home[0] / "datasets/audio/SWE-pa1.mp3").read_bytes() == SOUND


def test_a_run_again_asks_only_for_what_is_missing(home, gif):
    client, _web = net(everything(gif))
    run(home, client, "--pictures", "--recordings")
    client, web = net(everything(gif))
    assert run(home, client, "--pictures", "--recordings") == (0, [])
    assert web.asked == []


def test_only_the_recordings_a_build_reads_are_fetched(home, gif):
    client, _web = net(everything(gif))
    run(home, client, "--recordings")
    folder = home[0] / "datasets/audio"
    assert sorted(p.name for p in folder.iterdir()) == ["SWE-pa1.mp3", "sources.tsv"]
    assert "needed" not in (folder / "sources.tsv").read_text(encoding="utf-8-sig")


def test_a_hand_download_is_taken_by_its_hash_whatever_its_name(home, gif):
    inbox = home[0] / "inbox"
    inbox.mkdir()
    (inbox / "download (1)").write_bytes(home[1])
    client, web = net(everything(gif))
    assert run(home, client, "--maps", "--from", str(inbox)) == (0, [])
    assert (home[0] / "datasets/boundaries/eez.gpkg").read_bytes() == EEZ
    assert not any("form.example" in url for url in web.asked)


def test_another_file_in_place_is_kept_until_told(home, gif):
    path = home[0] / "media/checked/SWE-f1.svg"
    path.parent.mkdir()
    path.write_bytes(b"older")
    client, _web = net(everything(gif))
    code, missing = run(home, client, "--pictures")
    assert code == 1 and path.read_bytes() == b"older"
    assert "--replace" in missing[0]["reason"]
    assert run(home, client, "--pictures", "--replace") == (0, [])
    assert path.read_bytes() == SWE


def test_a_replaced_wikimedia_file_is_taken_from_its_history(home, gif):
    old = f"{UPLOAD}/archive/Sweden.svg"
    pages = {**everything(gif), f"{UPLOAD}/1/Sweden.svg": b"a newer drawing", old: SWE}

    def versions(wanted):
        assert list(wanted) == [("commons.wikimedia.org", "Sweden.svg")]
        return {key: {"a": {"address": f"{UPLOAD}/1/Sweden.svg", "version": "2026-12-01T00:00:00Z"},
                      "b": {"address": old, "version": "2026-01-01T00:00:00Z"}} for key in wanted}

    client, _web = net(pages, versions)
    assert run(home, client, "--pictures") == (0, [])


def test_a_replaced_file_whose_history_robots_txt_closes_is_left_to_a_person(home, gif):
    old = f"{UPLOAD}/archive/Sweden.svg"
    pages = {**everything(gif), f"{UPLOAD}/1/Sweden.svg": b"a newer drawing", old: SWE,
             "https://upload.wikimedia.org/robots.txt": b"User-agent: *\nDisallow: /wikipedia/commons/archive/"}

    def versions(wanted):
        return {key: {"b": {"address": old, "version": "2026-01-01T00:00:00Z"}} for key in wanted}

    client, web = net(pages, versions)
    code, missing = run(home, client, "--pictures")
    assert code == 1 and old not in web.asked
    reason = missing[0]["reason"]
    assert "2026-01-01T00:00:00Z" in reason and f"{COMMONS}Sweden.svg" in reason and "--from" in reason
    inbox = home[0] / "inbox"
    inbox.mkdir()
    (inbox / "Sweden.svg").write_bytes(SWE)                                 # what the person downloaded
    assert run(home, client, "--pictures", "--from", str(inbox)) == (0, [])


def test_a_listed_address_robots_txt_closes_is_left_to_a_person(home, gif):
    old = f"{UPLOAD}/archive/Norway.png"
    rows = (home[0] / "tables/pictures.tsv").read_text(encoding="utf-8").replace(f"{UPLOAD}/2/Norway.png", old)
    (home[0] / "tables/pictures.tsv").write_text(rows, encoding="utf-8")
    client, web = net({**everything(gif), "https://upload.wikimedia.org/robots.txt":
                       b"User-agent: *\nDisallow: /wikipedia/commons/archive/"})
    code, missing = run(home, client, "--pictures")
    assert code == 1 and old not in web.asked
    assert missing[0]["reason"].startswith("a person downloads it") and f"{COMMONS}Norway.png" in missing[0]["reason"]


def test_a_recording_commons_has_replaced_says_only_a_copy_will_do(home, gif):
    client, _web = net({**everything(gif), f"{UPLOAD}/x.mp3": b"a newer recording"})
    code, missing = run(home, client, "--recordings")
    assert code == 1 and "no earlier transcode" in missing[0]["reason"]


def test_a_body_cut_off_is_asked_for_again(home, gif):
    client, _web = net({**everything(gif), f"{UPLOAD}/x.mp3": [Response(SOUND, cut=True), Response(SOUND)]})
    assert run(home, client, "--recordings") == (0, [])


def test_a_host_that_refuses_is_not_asked_again(home, gif):
    pages = {**everything(gif), f"{UPLOAD}/1/Sweden.svg": Response(b"", 403)}
    client, web = net(pages)
    code, missing = run(home, client, "--pictures")
    assert code == 1
    assert {r["file"] for r in missing} == {"assets/media/SWE-f1.svg", "data/commons/NOR-f1.png"}
    assert f"{UPLOAD}/2/Norway.png" not in web.asked


def refusing(home, gif, *answers, backoff=(0, 0, 0)):
    """A run for the pictures whose first Wikimedia file gets ``answers``: its result, the web and what was slept."""
    slept, web = [], Web({**everything(gif), f"{UPLOAD}/1/Sweden.svg": list(answers)})
    hosts = government.Hosts(web, sleep=slept.append, clock=lambda: sum(slept), backoff=backoff, log=lambda _t: None)
    code, missing = run(home, fetch.Net(hosts, lambda wanted: {}), "--pictures")
    return code, missing, web, slept


def test_a_host_that_says_not_now_is_asked_again_after_the_pause_it_asks_for(home, gif):
    code, missing, web, slept = refusing(home, gif, Response(b"", 429, {"Retry-After": "90"}), Response(SWE))
    assert (code, missing) == (0, []) and 90 in slept
    assert min(s for s in slept if s) == fetch.WIKIMEDIA_DELAY


@pytest.mark.parametrize("answers", (
    [Response(b"", 429, {"Retry-After": "121"})], [Response(b"", 503, {"Retry-After": "soon"})],
    [Response(b"", 429, {"Retry-After": "5"}), Response(b"", 503)]))
def test_a_long_pause_or_a_second_refusal_leaves_that_host_and_the_others_are_asked(home, gif, answers):
    count = len(answers)
    code, missing, web, _ = refusing(home, gif, *answers)
    assert code == 1 and web.asked.count(f"{UPLOAD}/1/Sweden.svg") == count
    assert {r["file"] for r in missing} == {"assets/media/SWE-f1.svg", "data/commons/NOR-f1.png"}
    assert all("not asked again in this run" in r["reason"] for r in missing)
    assert f"{UPLOAD}/2/Norway.png" not in web.asked and GIF in web.asked


def test_a_robots_txt_refused_for_now_is_not_a_file_for_a_person_to_download(home, gif):
    client, web = net({**everything(gif), "https://upload.wikimedia.org/robots.txt": Response(b"", 429)})
    _code, missing = run(home, client, "--pictures")
    assert {r["file"] for r in missing} == {"assets/media/SWE-f1.svg", "data/commons/NOR-f1.png"}
    assert all("robots.txt was not read (HTTP 429)" in r["reason"] and "a person" not in r["reason"] for r in missing)


def test_a_wiki_that_asks_for_a_long_pause_is_not_asked_for_another_history(home, gif):
    from src import pace

    asked = []

    def versions(wanted):
        asked.append(wanted)
        raise pace.ServerStop("commons.wikimedia.org answered 429 (Retry-After: 600)")

    pages = {**everything(gif), f"{UPLOAD}/1/Sweden.svg": b"another", f"{UPLOAD}/2/Norway.png": b"another"}
    table = home[0] / "tables/pictures.tsv"
    table.write_text(table.read_text(encoding="utf-8").replace("Norway.png\t\t", "Norway.png\tV\t"), encoding="utf-8")
    client, web = net(pages, versions)
    code, missing = run(home, client, "--pictures")
    assert code == 1 and len(asked) == 1 and GIF in web.asked
    assert len(missing) == 2 and all("Retry-After: 600" in r["reason"] for r in missing)


def test_robots_txt_is_obeyed(home, gif):
    robots = b"User-agent: *\nDisallow: /"
    client, web = net({**everything(gif), "https://gadm.example/robots.txt": robots})
    _code, missing = run(home, client, "--maps")
    assert any("robots.txt" in r["reason"] for r in missing)
    assert "https://gadm.example/gadm.gpkg" not in web.asked


def test_nothing_named_downloads_nothing(home, capsys, monkeypatch):
    monkeypatch.setattr(fetch, "wiki_missing", lambda: [])
    client, web = net({})
    assert fetch.main([], client) == 1
    said = capsys.readouterr().out
    assert web.asked == [] and "form.example" in said and "--pictures" in said


def test_a_checkout_of_the_pictures_keeps_its_own_attribution(home, gif):
    (home[0] / "media/.git").mkdir()
    client, _web = net(everything(gif))
    run(home, client, "--pictures")
    assert not list((home[0] / "media").rglob("sources.tsv"))


def test_a_fetched_picture_folder_counts_as_pinned_where_it_matches_the_list(home, gif, monkeypatch, tmp_path):
    lock = tmp_path / "media.lock"
    lock.write_text("a" * 40 + "\n", encoding="utf-8")
    checkout = datalock.Checkout("media", lock, "", datasets.media_root)
    assert "4 pictures" in datalock.state(checkout).problem
    client, _web = net(everything(gif))
    run(home, client, "--pictures")
    assert datalock.state(checkout).problem is None
    (home[0] / "media/checked/SWE-f1.svg").write_bytes(b"changed")
    assert "1 pictures" in datalock.state(checkout).problem


# ---------------------------------------------------------------------------- the cited pages

@pytest.fixture
def cited(home):
    page = b"<html><head><title>Flag</title></head><body>The flag of Aruba was adopted in 1976.</body></html>"
    tables = home[0] / "tables"
    (tables / "mirrors/web").mkdir()
    (tables / "mirrors/web/index.tsv").write_text(
        "sha\turl\tfinal_url\tfetched\tcontent_type\ttitle\tscope\twhy\tneeded\n"
        f"{sha(page)[:16]}\thttps://a.example/flag\thttps://a.example/flag\t\ttext/html\tFlag\tABW\tits flag\tcited\n"
        f"{sha(b'old')[:16]}\thttps://a.example/gone\thttps://a.example/gone\t\ttext/html\tGone\tABW\tits flag\tcited\n"
        f"{sha(b'not')[:16]}\thttps://a.example/uncited\thttps://a.example/uncited\t\ttext/html\tU\tABW\t\t\n",
        encoding="utf-8")
    return page


def test_cited_pages_are_stored_where_they_still_hash_to_the_cite(home, cited, monkeypatch):
    monkeypatch.setattr(fetch, "get_wiki", lambda limit: [])
    html = {"Content-Type": "text/html; charset=utf-8"}
    client, web = net({"https://a.example/flag": Response(cited, headers=html),
                       "https://a.example/gone": Response(b"<html>a new page</html>", headers=html)})
    code, missing = run(home, client, "--cited")
    assert code == 1
    assert [(r["address"], r["reason"]) for r in missing] == [
        ("https://a.example/gone", "the address does not give the bytes that were read: the page has changed, or is made anew for each visit")]
    assert (home[0] / f"datasets/web/{sha(cited)[:16]}.raw").read_bytes() == cited
    assert "https://a.example/uncited" not in web.asked
    client, web = net({})
    run(home, client, "--cited")
    assert "https://a.example/flag" not in web.asked                       # stored: not asked for again


def test_the_hosts_take_turns():
    def page(url):
        return fetch.Page("", url, url, "", {})

    got = [p.url for p in fetch.spread([page(u) for u in ("http://a/1", "http://a/2", "http://a/3", "http://b/1")])]
    assert got == ["http://a/1", "http://b/1", "http://a/2", "http://a/3"]


def test_a_complete_overture_type_gets_the_stamp_a_build_asks_for(home, gif):
    from wif_map.readers import check_overture_base

    tables, folder = home[0] / "tables", "data/overture/release/R/theme=base/type=water"
    rows = [{"file": f"{folder}/part-{n}.parquet", "how": "url", "address": f"https://o.example/{n}", "member": "",
             "bytes": "4", "sha256": sha(b"wet" + bytes([n])), "dataset": "Overture", "licence": "ODbL"} for n in (1, 2)]
    (tables / "fetch_list.tsv").write_text(render(LIST_COLUMNS, rows), encoding="utf-8")
    overture = home[0] / "datasets/overture"
    client, _web = net({"https://o.example/1": b"wet\x01"})
    run(home, client, "--maps")
    assert not list((overture / "release/R").glob("PULLED*"))             # one of two files: no stamp
    client, _web = net({"https://o.example/2": b"wet\x02"})
    assert run(home, client, "--maps") == (0, [])
    assert check_overture_base(overture, "water", "R") == overture / "release/R/theme=base/type=water"
