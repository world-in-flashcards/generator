"""FOTW's terms used as written (ruled 2026-10-21 by Jens Nordmark (@nordmarj)): the images of every
stored page mirrored, more pages stored, and the 5% counted on what the deck ships, never the store."""

import io

import pytest
from PIL import Image

from src import fotw
from src.assets import AssetProblem, attribution_for

PAGE = "xx-01"


def gif(colour=(200, 0, 0), size=(30, 20)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, format="GIF")
    return out.getvalue()


HTML = b"""<html><head><title>Province One (Xland)</title></head><body>
<h2>Flag</h2>
<p><a href="../images/x/xx-01b.gif"><img src="../images/x/xx-01.gif"></a>
<br>image by Jens Pattke , 28 April 2025
<h2>Older flag</h2>
<p><img src="../images/x/xx-01o.gif"><br>image located by William Garrison , 3 September 2021 Source: somewhere
<p><img src="../images/linea2.gif"><img src="../misc/email.png">
</body></html>"""


class Response:
    def __init__(self, status=200, content=b"", kind="image/gif"):
        self.status_code, self.content, self.headers = status, content, {"Content-Type": kind}


class FakeNet:
    def __init__(self, answers):
        self.answers, self.asked, self.requests = answers, [], 0

    def allowed(self, url):
        return True

    def get(self, url, headers=None):
        self.asked.append(url)
        self.requests += 1
        return self.answers.get(url, Response(404))


def make_store(tmp_path, html=HTML, codes="XX.1_1"):
    store = fotw.Store(tmp_path / "fotw")
    row = fotw.index_row(fotw.page_url(PAGE), PAGE, "XXX", codes, fotw.SUBDIVISION, "Province One (Xland)",
                         "2026-10-21", 200, html, fotw.BY_P3089 if codes else fotw.BY_NONE)
    store.put(row, html, "text")
    return store


def url(name):
    return f"https://www.crwflags.com/fotw/images/x/{name}"


# ---------------------------------------------------------------------------- captions


@pytest.mark.parametrize("caption, who, date, drawn", [
    ("image by Tomislav Šipek , 28 April 2025 Presentation of Artvin Province", "Tomislav Šipek", "28 April 2025", True),
    ("image by Mario Fabretto and António Martins-Tuválkin , 24 January 2008 A new book",
     "Mario Fabretto and António Martins-Tuválkin", "24 January 2008", True),
    ("image by Jan Oskar Engene image by Peter Diem (civil flag) adopted 25 June 1971", "Jan Oskar Engene", "", True),
    ("image by Bruce Berry, 02 Aug 2018 Background", "Bruce Berry", "02 Aug 2018", True),
    ("image located by William Garrison , 3 September 2021 Source: x", "William Garrison", "3 September 2021", False),
    ("image from < www.gobertolima.gov.co >", "", "", False),
    ("Flag of Le Lorrain - Image by Olivier Touzeau , 7 March 2023", "Olivier Touzeau", "7 March 2023", True),
])
def test_caption_credit_reads_who_and_when(caption, who, date, drawn):
    assert fotw.caption_credit(caption) == (who, date, drawn)


def test_the_drawn_column_is_the_staging_test():
    assert fotw.drawn_by_contributor("image by Ivan Sache , 2019")
    assert not fotw.drawn_by_contributor("image sent by Valentin Poposki , 18 June 2022")
    assert not fotw.drawn_by_contributor("image by Ivan Sache"[6:])          # "by Ivan Sache": no "image by"


def test_page_images_keeps_fotws_own_pictures_and_their_larger_links():
    got = fotw.page_images(PAGE, HTML)
    assert [(g["url"], g["shown"], g["drawn"]) for g in got] == [
        (url("xx-01.gif"), fotw.SHOWN, "yes"), (url("xx-01b.gif"), fotw.LINKED, "yes"),
        (url("xx-01o.gif"), fotw.SHOWN, "no")]
    assert got[0]["contributor"] == "Jens Pattke" and got[0]["date"] == "28 April 2025"


# ---------------------------------------------------------------------------- the mirror


def test_mirror_downloads_each_picture_once_and_resumes(tmp_path):
    store = make_store(tmp_path)
    images = fotw.ImageStore(tmp_path / "fotw" / "images")
    net = FakeNet({url("xx-01.gif"): Response(content=gif()), url("xx-01b.gif"): Response(content=gif(size=(60, 40))),
                   url("xx-01o.gif"): Response(404)})
    tally = fotw.mirror_images(store, images, net, [PAGE], log=lambda m: None)
    assert tally["fetched"] == 3 and len(net.asked) == 3
    again = fotw.ImageStore.open(images.root)
    rows = {r["url"]: r for r in again.rows.values()}
    assert rows[url("xx-01.gif")]["file"] == "XXX/xx-01.gif"
    assert (rows[url("xx-01b.gif")]["width"], rows[url("xx-01b.gif")]["height"]) == ("60", "40")
    assert rows[url("xx-01.gif")]["sha256"] and rows[url("xx-01.gif")]["contributor"] == "Jens Pattke"
    assert rows[url("xx-01o.gif")]["http_status"] == "404" and not rows[url("xx-01o.gif")]["file"]
    assert (images.root / "XXX" / "xx-01.gif").read_bytes() == gif()
    net2 = FakeNet({})
    tally = fotw.mirror_images(store, again, net2, [PAGE], log=lambda m: None)
    assert net2.asked == [] and tally["held"] == 3                 # a rerun requests nothing


def test_a_connection_failure_is_left_to_retry(tmp_path):
    store = make_store(tmp_path)
    images = fotw.ImageStore(tmp_path / "fotw" / "images")
    net = FakeNet({url("xx-01.gif"): Response(503), url("xx-01b.gif"): Response(content=gif()),
                   url("xx-01o.gif"): Response(content=b"<html>", kind="text/html")})
    tally = fotw.mirror_images(store, images, net, [PAGE], log=lambda m: None)
    assert tally["failed"] == 1
    rows = {r["url"]: r for r in fotw.ImageStore.open(images.root).rows.values()}
    assert url("xx-01.gif") not in rows                            # asked again next run
    assert rows[url("xx-01o.gif")]["http_status"] == fotw.NOT_IMAGE


def test_a_seed_is_copied_not_requested(tmp_path):
    store = make_store(tmp_path)
    seed = tmp_path / "seed"
    (seed / "img").mkdir(parents=True)
    (seed / "img" / "xx-01.gif").write_bytes(gif())
    (seed / "pics.tsv").write_text(f"code\turl\tlocal\nXX.1_1\t{url('xx-01.gif')}\txx-01.gif\n", encoding="utf-8")
    images = fotw.ImageStore(tmp_path / "fotw" / "images")
    net = FakeNet({url("xx-01b.gif"): Response(content=gif()), url("xx-01o.gif"): Response(404)})
    estimate = fotw.mirror_estimate(store, images, [PAGE], fotw.load_seed(seed))
    assert (estimate["urls"], estimate["seeded"], estimate["requests"]) == (3, 1, 2)
    fotw.mirror_images(store, images, net, [PAGE], fotw.load_seed(seed), log=lambda m: None)
    assert url("xx-01.gif") not in net.asked
    row = next(r for r in images.rows.values() if r["url"] == url("xx-01.gif"))
    assert row["via"].startswith("seed") and row["sha256"]


def test_two_urls_with_one_name_get_two_files(tmp_path):
    images = fotw.ImageStore(tmp_path)
    taken = {"xxx/a.gif": url("a.gif")}
    assert images.file_for("XXX", url("a.gif"), taken) == "XXX/a.gif"
    other = "https://www.crwflags.com/fotw/images/y/a.gif"
    assert images.file_for("XXX", other, taken).startswith("XXX/a~")


def test_a_page_whose_bytes_changed_is_skipped(tmp_path):
    store = make_store(tmp_path)
    store.path("XXX", PAGE, ".html").write_bytes(HTML + b"<!-- edited -->")
    tally = fotw.mirror_images(store, fotw.ImageStore(tmp_path / "img"), FakeNet({}), [PAGE], log=lambda m: None)
    assert tally["page-skipped"] == 1


def test_joined_only_takes_pages_with_codes(tmp_path):
    store = make_store(tmp_path)
    assert fotw.mirror_pages(store) == [PAGE]
    other = make_store(tmp_path / "b", codes="")
    assert fotw.mirror_pages(other, joined_only=True) == [] and fotw.mirror_pages(other) == [PAGE]


# ---------------------------------------------------------------------------- more pages


def test_more_candidates_only_where_a_region_lacks_a_page(tmp_path):
    store = make_store(tmp_path)
    fotw.write_rows(store.root / fotw.PLAN, fotw.PLAN_COLUMNS, [
        {"iso3": "XXX", "page": "xx-02", "kind": fotw.SUBDIVISION, "found_on": "xx-", "decision": fotw.OVER_CAP},
        {"iso3": "XXX", "page": PAGE, "kind": fotw.SUBDIVISION, "found_on": "xx-", "decision": fotw.FETCH},
        {"iso3": "YYY", "page": "yy-01", "kind": fotw.SUBDIVISION, "found_on": "yy-", "decision": fotw.OVER_CAP},
        {"iso3": "XXX", "page": "xx-", "kind": fotw.SUBDIVISION_INDEX, "found_on": "xx", "decision": fotw.FETCH},
    ])
    regions = fotw.Regions(by_country={"XXX": ["XX.1_1", "XX.2_1"], "YYY": ["YY.1_1"]})
    store.rows["yy-00"] = {**store.rows[PAGE], "page": "yy-00", "iso3": "YYY", "codes": "YY.1_1"}
    got = fotw.more_candidates(store, regions)
    assert [(c.iso3, c.page, c.decision) for c in got] == [("XXX", "xx-02", fotw.MORE)]   # YYY is all joined
    assert [c.page for c in fotw.more_candidates(store, regions, every_country=True)] == ["xx-02", "yy-01"]


# ---------------------------------------------------------------------------- the 5%


def test_the_limit_is_five_percent_of_the_site():
    assert fotw.share_limit() == 11_250


def fotw_row(name, source):
    return {"file": name, "source": source, "licence": fotw.IMAGE_LICENCE, "credit": fotw.credit_line("Jens Pattke"),
            "note": "staged; page web:0123456789abcdef", "keyline": ""}


def write_layer(folder, rows):
    folder.mkdir(parents=True, exist_ok=True)
    cols = ("file", "source", "licence", "credit", "note", "keyline")
    lines = ["\t".join(cols)] + ["\t".join(r.get(c, "") for c in cols) for r in rows]
    (folder / "sources.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    for r in rows:
        (folder / r["file"]).write_bytes(gif())


def test_count_shipped_counts_only_what_a_card_takes(tmp_path):
    media, layer = tmp_path / "media", tmp_path / "fotw_images"
    write_layer(media, [{"file": "AA.1_1-f1.svg", "source": "https://commons.wikimedia.org/wiki/File:A.svg"},
                        {"file": "AA.3_1-e1.gif", "source": url("aa-3.gif")}])       # a FOTW picture promoted
    write_layer(layer, [fotw_row("AA.1_1-f1.gif", url("aa-1.gif")),          # shadowed: media fills the flag
                        fotw_row("AA.2_1-f1.gif", url("aa-2.gif")),
                        fotw_row("AA.4_1-f1.gif", url("aa-2.gif")),          # the same picture on two cards
                        fotw_row("AA.9_1-f1.gif", url("aa-9.gif"))])         # no live card
    got = fotw.count_shipped([media, layer], ["AA.1_1", "AA.2_1", "AA.3_1", "AA.4_1"])
    assert set(got) == {url("aa-2.gif"), url("aa-3.gif")}
    assert got[url("aa-2.gif")] == ["AA.2_1 flag1", "AA.4_1 flag1"]


def test_a_build_past_the_limit_fails_loudly(tmp_path, monkeypatch):
    monkeypatch.setattr(fotw, "SITE_IMAGE_COUNT", 40)               # 5% of 40: two images
    fotw.reset_shipped()
    layer = tmp_path / "fotw_images"
    layer.mkdir()
    try:
        for n in (1, 2, 2, 1):
            attribution_for({f"X.{n}_1-f1.gif": fotw_row(f"X.{n}_1-f1.gif", url(f"x{n}.gif"))}, layer / f"X.{n}_1-f1.gif")
        with pytest.raises(AssetProblem, match="5% exceeded"):
            attribution_for({"X.3_1-f1.gif": fotw_row("X.3_1-f1.gif", url("x3.gif"))}, layer / "X.3_1-f1.gif")
    finally:
        fotw.reset_shipped()


def test_the_image_share_command_exits_1_above_the_limit(monkeypatch, capsys):
    monkeypatch.setattr(fotw, "image_share", lambda config: {
        "cards": 5, "images": 3, "limit": 2, "cards_with_fotw": 3, "share": 3 / 40, "by_image": {}})
    assert fotw.main(["--image-share"]) == 1
    assert "OVER THE LIMIT" in capsys.readouterr().out
