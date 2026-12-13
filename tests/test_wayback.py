"""The Wayback Machine: the raw `id_` capture, the refusals that hold for archived copies, and the
role a picture's own page text suggests (never its filename)."""

import pytest

from src import fotw, wayback


def test_id_url_asks_for_the_raw_original():
    assert wayback.id_url("20120804025022", "http://www.ds.gov.lk/uploads/x.JPG") == \
        "https://web.archive.org/web/20120804025022id_/http://www.ds.gov.lk/uploads/x.JPG"
    assert "id_" not in wayback.capture_page_url("20120804025022", "http://a.gov/")


def test_refusals_hold_for_archived_copies():
    assert "social" in wayback.refusal("https://www.facebook.com/kakamegacounty/photos/1")
    assert "kurumlar" in wayback.refusal("https://www.corum.gov.tr/kurumlar/corum.gov.tr/logo.png")
    assert "robots" in wayback.refusal("https://x.gov.iq/", {"https://x.gov.iq/"})
    assert wayback.refusal("http://www.ds.gov.lk/uploads/galleflg.jpg") == ""


def test_latest_takes_the_newest_200():
    rows = [["timestamp", "original", "statuscode"], ["2010", "a", "200"], ["2026", "a", "200"], ["2027", "a", "404"]]
    assert wayback.latest(rows)["timestamp"] == "2026"
    assert wayback.latest([]) is None


def test_government_failures_skip_stored_and_robots(tmp_path):
    cols = ("url", "status", "code", "role")
    fotw.write_rows(tmp_path / "index.tsv", cols, [
        {"url": "u1", "status": "error", "code": "A"}, {"url": "u1", "status": "stored"},
        {"url": "u2", "status": "http-404", "code": "B"}, {"url": "u3", "status": "robots-disallowed"},
        {"url": "u4", "status": "error", "code": "C"}, {"url": "u5", "status": "http-503"}])
    failed, disallowed = wayback.government_failures(tmp_path / "index.tsv")
    assert sorted(r["url"] for r in failed) == ["u2", "u4", "u5"]
    assert disallowed == {"u3"}


PAGE = b"""<html><body><a href="/"><img src="/img/head.png"></a>
<p>Our symbols</p><img src="/img/a.png" alt="Bendera Kabupaten">
<img src="/img/flag_of_region.png">
<img src="/img/b.png" title="Coat of arms of the district">
<a href="/about/identity.html">Visual identity</a><a href="https://twitter.com/x">t</a></body></html>"""


def test_suggestions_come_from_the_page_text_never_the_filename():
    found, links = wayback.pictures(PAGE, "http://region.gov.xx/index.html")
    by_src = {i["src"].rsplit("/", 1)[-1]: wayback.suggest(i) for i in found}
    assert by_src["head.png"][0] == "emblem" and "header logo" in by_src["head.png"][1]
    assert by_src["a.png"] == ("flag", "alt: Bendera Kabupaten")
    assert by_src["flag_of_region.png"] == ("", "")       # only its filename says flag
    assert by_src["b.png"][0] == "emblem"
    assert ("http://region.gov.xx/about/identity.html", "Visual identity") in links


LIST_PAGE = b"""<html><head><title>Kazakhstan - Region flags</title></head><body>
<p>See also <a href="https://www.gov.kz/">the national government</a>.</p>
<h2><a name="abai">Abai Region</a></h2><p>Site: <a href="https://www.gov.kz/memleket/entities/abay">Abai akimat</a></p>
<h2><a name="akmola">Akmola Region</a></h2><p>Site: <a href="https://www.gov.kz/memleket/entities/aqmola">Akmola</a></p>
</body></html>"""


def _list_store(root, kind=fotw.SUBDIVISION):
    (root / "KAZ").mkdir(parents=True)
    (root / "KAZ" / "kz-oblys.html").write_bytes(LIST_PAGE)
    fotw.write_rows(root / fotw.INDEX, fotw.COLUMNS, [
        {"url": "https://www.crwflags.com/fotw/flags/kz-oblys.html", "page": "kz-oblys", "iso3": "KAZ",
         "codes": "KZ-10 KZ-11", "kind": kind, "http_status": "200", "sha16": "0123456789abcdef",
         "mapped_by": "reading"}])
    links = root / "fotw_links.tsv"
    fotw.write_rows(links, fotw.LINK_SECTION_COLUMNS, [
        {"code": "KZ-10", "page": "kz-oblys", "confidence": "high", "evidence": "Abai Region", "section": "abai"},
        {"code": "KZ-11", "page": "kz-oblys", "confidence": "medium", "evidence": "Akmola Region",
         "section": "akmola"}])
    return links


def test_a_list_pages_government_links_go_only_to_the_region_whose_section_holds_them(tmp_path):
    links = _list_store(tmp_path)
    got = wayback.fotw_government_links({"KZ-10", "KZ-11"}, tmp_path, links)
    assert sorted(got) == [("KZ-10", "https://www.gov.kz/memleket/entities/abay", "kz-oblys"),
                           ("KZ-11", "https://www.gov.kz/memleket/entities/aqmola", "kz-oblys")]
    # Without the reading table the page is read whole, as a code-joined page is: every link to every code.
    assert len(wayback.fotw_government_links({"KZ-10"}, tmp_path, tmp_path / "absent.tsv")) == 3


def test_an_index_page_gives_only_a_sections_links_and_never_the_whole_page(tmp_path):
    links = _list_store(tmp_path, kind=fotw.SUBDIVISION_INDEX)
    assert wayback.fotw_government_links({"KZ-10"}, tmp_path, links) == [
        ("KZ-10", "https://www.gov.kz/memleket/entities/abay", "kz-oblys")]
    assert wayback.fotw_government_links({"KZ-10"}, tmp_path, tmp_path / "absent.tsv") == []


def test_government_hosts_and_home_targets():
    assert wayback.government_host("https://kakamega.go.ke/")
    assert wayback.government_host("http://www.regione.lombardia.it/")
    assert not wayback.government_host("https://en.wikipedia.org/wiki/X")
    assert wayback.is_home({"kind": "page", "target": "https://meemu.gov.mv/"})
    assert not wayback.is_home({"kind": "page", "target": "https://meemu.gov.mv/about"})
    assert wayback.single("A") == "A" and wayback.single("A B") == ""


def test_add_refuses_and_merges(tmp_path):
    rows = {}
    wayback.add(rows, "https://x.gov.lk/", wayback.KIND_HOST, "LKA.3_1")
    wayback.add(rows, "https://x.gov.lk/", wayback.KIND_HOST, "LKA.6_1")
    assert rows["https://x.gov.lk/"]["code"] == "LKA.3_1 LKA.6_1"
    row = wayback.add(rows, "https://instagram.com/p/1", wayback.KIND_PAGE, "Z")
    assert row["status"] == wayback.REFUSED
    wayback.save_targets(rows, tmp_path)
    assert wayback.load_targets(tmp_path)["https://x.gov.lk/"]["code"] == "LKA.3_1 LKA.6_1"


class _Resp:
    headers: dict = {}

    def __init__(self, body: bytes, status: int = 200):
        self.content, self.status_code, self.text = body, status, body.decode()


class _Net:
    def __init__(self, body):
        self.body, self.asked = body, []

    def get(self, url):
        self.asked.append(url)
        return _Resp(self.body)


def test_a_cdx_answer_naming_a_captcha_url_is_no_bot_check(tmp_path):
    body = b'[["original"],["http://x.cv/contact?captcha=1"]]'
    cache = wayback.Cache(tmp_path / "cdx.jsonl")
    assert wayback.cdx_rows(_Net(body), cache, "x.cv/*")[1] == ["http://x.cv/contact?captcha=1"]
    net = _Net(b"<html>please solve this captcha</html>")
    try:
        wayback.cdx_rows(net, wayback.Cache(tmp_path / "c2.jsonl"), "y.cv/*")
    except wayback.BotCheckStop:
        pass
    else:
        raise AssertionError("a challenge page must stop the run")


def test_cdx_url_keeps_the_200_filter_beside_another():
    url = wayback.cdx_url("a.gov/*", {"filter": "mimetype:text/html"})
    assert "filter=statuscode:200&filter=mimetype:text/html" in url


# --- a refusal is sticky (thiqar.gov.iq, 2026-10-18) -----------------------------------------

THIQAR_NOTE = ("the live site's robots.txt disallowed it (retry 2026-10-18); archived copy fetched before "
               "this refusal was added - used by the owner's choice 2026-10-19, Jens Nordmark (@nordmarj)")


def test_a_refused_home_page_refuses_its_whole_site_www_folded():
    refused = {"https://thiqar.gov.iq/"}
    assert wayback.refusal("https://www.thiqar.gov.iq/sites/all/logo.png", refused) == wayback.ROBOTS_SITE
    assert wayback.refusal("http://thiqar.gov.iq/x", refused) == wayback.ROBOTS_SITE
    assert wayback.refusal("https://other.gov.iq/", refused) == ""
    # a refused deeper path refuses only itself: the same host may allow the rest (gob.pe)
    deep = {"https://www.gob.pe/rails/blob/1"}
    assert wayback.refusal("https://www.gob.pe/rails/blob/1", deep) == wayback.ROBOTS_URL
    assert wayback.refusal("https://www.gob.pe/institucion/x/logo.png", deep) == ""


class _Fake:
    """Every request recorded; the CDX answers one capture for anything."""

    def __init__(self):
        self.asked = []

    def get(self, url):
        self.asked.append(url)
        body = b'[["timestamp","original","statuscode","mimetype","digest"],["20250101000000","http://x/","200","text/html","D"]]'
        return _Resp(body)


def _thiqar_fixture(tmp_path, monkeypatch):
    from src import government

    store = tmp_path / "government_store"
    store.mkdir()
    fotw.write_rows(store / "index.tsv", ("url", "status", "code", "role", "page"), [
        {"url": "https://www.thiqar.gov.iq/sites/all/themes/logo2.png", "status": "error", "code": "IQ-DQ",
         "role": "emblem"},
        {"url": "https://ok.gov.lk/flag.png", "status": "http-404", "code": "LKA.1_1", "role": "flag"}])
    monkeypatch.setattr(government, "STORE_DIR", store)
    monkeypatch.setattr(wayback, "undecided", lambda cfg: (set(), set()))
    monkeypatch.setattr(wayback, "fotw_government_links", lambda codes: [])
    root = tmp_path / "wayback"
    row = {c: "" for c in wayback.TARGET_COLUMNS}
    row.update(target="https://thiqar.gov.iq/", kind=wayback.KIND_PAGE, code="IQ-DQ", origin="retry",
               status=wayback.REFUSED, timestamp="20260520222007",
               capture_url="https://web.archive.org/web/20260520222007id_/https://www.thiqar.gov.iq/",
               cite="web:a4c89481a514bc55", note=THIQAR_NOTE)
    wayback.save_targets({row["target"]: row}, root)
    return root, row


def test_find_without_the_retry_report_keeps_thiqar_refused_and_asks_nothing_of_it(tmp_path, monkeypatch):
    root, row = _thiqar_fixture(tmp_path, monkeypatch)
    net = _Fake()
    wayback.find(root, net, None, tmp_path / "config.toml", log=lambda *_: None)
    rows = wayback.load_targets(root)
    assert rows[row["target"]] == row                       # the hand-written mark untouched
    new = rows["https://www.thiqar.gov.iq/sites/all/themes/logo2.png"]
    assert new["status"] == wayback.REFUSED and new["note"] == wayback.ROBOTS_SITE
    assert not any("thiqar" in url for url in net.asked)    # the guard ran before any archive request
    assert any("ok.gov.lk" in url for url in net.asked)     # an unrefused target is still looked up
    assert "https://www.thiqar.gov.iq/" not in rows         # no host target derived from a refused one


def test_fetch_never_reopens_a_refused_row_and_holds_one_found_on_a_refused_site(tmp_path, monkeypatch):
    from src import government, snapshot

    root, row = _thiqar_fixture(tmp_path, monkeypatch)
    rows = wayback.load_targets(root)
    found = {c: "" for c in wayback.TARGET_COLUMNS}
    found.update(target="https://www.thiqar.gov.iq/about", kind=wayback.KIND_PAGE, code="IQ-DQ",
                 status=wayback.FOUND, timestamp="20250101000000",
                 capture_url="https://web.archive.org/web/20250101000000id_/https://www.thiqar.gov.iq/about")
    rows[found["target"]] = found
    wayback.save_targets(rows, root)
    asked = []
    monkeypatch.setattr(government, "fetch_file", lambda *a, **k: asked.append(a) or {"status": "stored"})
    monkeypatch.setattr(snapshot, "store_web", lambda *a, **k: asked.append(a) or {"cite": "web:0"})
    net = _Fake()
    wayback.fetch(root, net, log=lambda *_: None)
    rows = wayback.load_targets(root)
    assert rows[row["target"]] == row
    held = rows[found["target"]]
    assert held["status"] == wayback.REFUSED and held["note"].startswith(wayback.ROBOTS_SITE)
    assert "was found" in held["note"] and held["capture_url"] == found["capture_url"]
    assert not asked and not net.asked
    # and a second find leaves both exactly as they are
    wayback.find(root, _Fake(), None, tmp_path / "config.toml", log=lambda *_: None)
    again = wayback.load_targets(root)
    assert again[row["target"]] == row and again[found["target"]] == held


def test_a_home_page_the_probe_found_refused_refuses_its_site(tmp_path, monkeypatch):
    root, _ = _thiqar_fixture(tmp_path, monkeypatch)
    wayback.Cache(root / wayback.PROBE_CACHE).put("http://www.state.gov/", "refused: robots.txt disallows")
    refused = wayback.standing_refusals(wayback.load_targets(root), root)
    assert wayback.refusal("https://state.gov/flag.png", refused) == wayback.ROBOTS_SITE


def test_a_layout_banner_is_no_flag():
    image = {"alt": "", "title": "", "before": "Banner Image Mobile", "home_link": False}
    assert wayback.suggest(image) == ("", "")


# --- what a run would ask for, and a capped, resumable run (fake HTTP, no network) -----------------

OK_FILE, OK_HOST = "https://ok.gov.lk/flag.png", "https://ok.gov.lk/"
DEAD_LINK, DEAD_HOME = "https://dead.gov.xx/symbols", "https://dead.gov.xx/"
NEW_LINK, NEW_HOME = "https://new.gov.xx/flag", "https://new.gov.xx/"
SYMBOLS, FLAG_FILE = "http://region.gov.xx/symbols.html", "http://region.gov.xx/flag.png"
PICTURES = b"""<html><body><p>Our symbols</p><img src="/img/a.png" alt="Bendera Kabupaten">
<img src="/img/b.png" title="Coat of arms of the district"></body></html>"""
CITE = "web:00000000000000aa"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """No test here may reach the network: a session made where a fake was not passed fails at once."""
    import requests

    def refuse(*_args, **_kwargs):
        raise AssertionError("a test reached for the network: pass a fake `http`")

    monkeypatch.setattr(requests, "Session", refuse)


class _Site:
    """A host, faked: every request recorded with its User-Agent. `answers` maps a piece of a URL to the
    response for it; otherwise robots.txt is a 404 (nothing disallowed), the CDX has no capture - except
    for a URL naming one of `captured` - and anything else is a page."""

    def __init__(self, answers=None, captured=()):
        self.answers, self.captured, self.asked, self.agents = dict(answers or {}), tuple(captured), [], set()

    def get(self, url, headers=None, allow_redirects=False, timeout=None, stream=False):
        self.asked.append(url)
        self.agents.add((headers or {}).get("User-Agent", ""))
        for piece, response in self.answers.items():
            if piece in url:
                return response
        if url.endswith("/robots.txt"):
            return _Resp(b"", 404)
        if "/cdx/search/cdx" in url:
            original = url.split("url=", 1)[1].split("&", 1)[0]
            if any(piece in original for piece in self.captured):
                return _Resp(('[["timestamp","original","statuscode","mimetype","digest"],'
                              f'["20250101000000","{original}","200","text/html","D"]]').encode())
            return _Resp(b"[]")
        return _Resp(b"<html><body><p>a page</p></body></html>")

    def cdx(self, piece=""):
        return [u for u in self.asked if "/cdx/search/cdx" in u and piece in u]

    def captures(self, piece=""):
        return [u for u in self.asked if "id_/" in u and piece in u]


def _paced(site, cap=None, budget=None, log=None):
    slept = []
    net = wayback.Paced(http=site, delay=15, sleep=slept.append, clock=iter(range(10**6)).__next__,
                        backoff=(1, 2), log=log or (lambda *_: None), budget=budget or wayback.Budget(cap))
    net.slept = slept
    return net


@pytest.fixture
def world(tmp_path, monkeypatch):
    """The thiqar fixture, a dead and an unprobed site behind two Flags of the World links, and the stores
    a capture is written to faked so that each still asks through the run's own network. The live sites
    are a fake too (`world.live`), under the run's budget."""
    from src import government, snapshot

    root, _ = _thiqar_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(wayback, "fotw_government_links",
                        lambda codes: [("X-1", DEAD_LINK, "xx-a"), ("X-2", NEW_LINK, "xx-b")])
    wayback.Cache(root / wayback.PROBE_CACHE).put(DEAD_HOME, "dead: http 503")
    live = _Site()
    monkeypatch.setattr(wayback, "live_sites", lambda log, budget: _paced(live, budget=budget, log=log))
    web = tmp_path / "web"
    web.mkdir()
    (web / "00000000000000aa.raw").write_bytes(PICTURES)
    monkeypatch.setattr(snapshot, "WEB", web)

    def store_web(url, scope="", why="", http=None):
        http.get(url, stream=True)
        return {"cite": CITE}

    def fetch_file(hosts, url, **_):
        status = hosts.get(url, stream=True).status_code
        return {"status": "stored", "sha": "f" * 8, "file": "f.png"} if status == 200 else {"status": f"http-{status}"}

    monkeypatch.setattr(snapshot, "store_web", store_web)
    monkeypatch.setattr(government, "fetch_file", fetch_file)
    return root


def _probed(root):
    """The one unprobed site, answered: a run then asks the archive only."""
    wayback.Cache(root / wayback.PROBE_CACHE).put(NEW_HOME, "answers")


def _files(root):
    return {p.name: p.read_bytes() for p in root.rglob("*") if p.is_file()}


def _target(root, target, kind=wayback.KIND_PAGE, status=wayback.FOUND, note=""):
    rows = wayback.load_targets(root)
    row = {c: "" for c in wayback.TARGET_COLUMNS}
    row.update(target=target, kind=kind, code="X-9", status=status, timestamp="20250101000000",
               capture_url=wayback.id_url("20250101000000", target), note=note)
    rows[target] = row
    wayback.save_targets(rows, root)


def _args(root, **over):
    import argparse

    base = {"find": False, "fetch": False, "root": root, "retry_report": None, "config": root / "config.toml",
            "every_region": False, "retry_errors": False}
    return argparse.Namespace(**{**base, **over})


def _statuses(root):
    return sorted(r["status"] for r in wayback.load_targets(root).values())


def test_the_plan_counts_what_a_run_would_ask_for_and_writes_nothing(world, tmp_path):
    before = _files(world)
    plan = wayback.plan(world, None, tmp_path / "config.toml")
    assert _files(world) == before                                           # measured offline, nothing written
    # the failed government file and its host, the dead site's linked page and its host; thiqar's file is refused
    assert plan["lookups"] == plan["lookups_to_ask"] == 4 and plan["new"] == 5
    assert plan["answered"] == {wayback.REFUSED: 2}
    assert plan["sites_to_probe"] == 1 and plan["links_to_probe"] == 1       # new.gov.xx: never probed
    assert plan["find_requests"] == 4 + 1 + 2 and plan["fetch_requests"] == 0
    report = wayback.plan_report(plan, world, pause=15, cap=5)
    assert "    4 targets wait a lookup" in report and "    1 sites not yet probed, behind 1 Flags" in report
    assert "--find 7 requests" in report and "5 of them to the archive, about 75 s at 15 s a request" in report
    assert "at --max-requests 5: 2 runs" in report
    # the run asks for exactly what the plan counted, the refused site never among it
    archive, live = _Site(), _Site()
    net = _paced(archive)
    wayback.find(world, net, None, tmp_path / "config.toml", probe_hosts=_paced(live, budget=net.budget),
                 log=lambda *_: None)
    assert net.budget.spent == plan["find_requests"] == len(archive.asked) + len(live.asked)
    assert archive.asked[0] == "https://web.archive.org/robots.txt" and len(archive.cdx()) == 4
    assert live.asked == [NEW_HOME + "robots.txt", NEW_HOME]                 # robots.txt first, then the home page
    assert not any("thiqar" in url for url in archive.asked + live.asked)
    agents = archive.agents | live.agents
    assert len(agents) == 1 and "@" not in next(iter(agents))                # the project's User-Agent, no address
    assert all(gap == 14 for gap in net.slept) and len(net.slept) == 4       # one request at a time, the pause between
    # every lookup answered (no capture) is answered: the plan now waits for nothing, and a rerun asks nothing
    after = wayback.plan(world, None, tmp_path / "config.toml")
    assert after["lookups"] == 0 and after["find_requests"] == 0 and after["answered"][wayback.NO_CAPTURE] == 4
    assert "would request nothing" in wayback.plan_report(after, world)
    again = _Site()
    wayback.find(world, _paced(again), None, tmp_path / "config.toml", probe_hosts=_paced(_Site()), log=lambda *_: None)
    assert again.asked == []


def test_an_error_is_answered_unless_asked_again_and_every_region_is_off_unless_given(world, tmp_path, monkeypatch):
    _target(world, SYMBOLS)
    _target(world, "http://region.gov.xx/broken.pdf", status=wayback.ERROR, note="SnapshotError: a PDF")
    rows = wayback.load_targets(world)
    wayback.add(rows, "http://region.gov.xx/lost", wayback.KIND_PAGE, "X-9").update(
        status=wayback.ERROR, note="retry http-404 | CDX: GovernmentProblem: CDX answered 503")
    wayback.save_targets(rows, world)
    plan = wayback.plan(world, None, tmp_path / "config.toml")
    assert plan["captures"] == {"page": 1} and plan["answered"][wayback.ERROR] == 2 and plan["fetch_requests"] == 2
    line = wayback.waiting_line(world)
    assert "2 errors are answered" in line and "1 captures wait a fetch" in line
    again = wayback.plan(world, None, tmp_path / "config.toml", retry_errors=True)
    assert again["captures"] == {"page": 2} and again["lookups"] == plan["lookups"] + 1
    assert again["reopened"] == {"lookups": 1, "captures": 1} and wayback.ERROR not in again["answered"]
    reopened = wayback.load_targets(world)
    assert wayback.reopen(reopened, lookups=True)["lookups"] == 1
    assert reopened["http://region.gov.xx/lost"]["note"] == "retry http-404"   # the old failure leaves the note
    # the wider reading of the links: every live card's, only when asked for
    asked = []
    monkeypatch.setattr(wayback, "every_region", lambda: {"X-1", "X-2", "X-3"})
    monkeypatch.setattr(wayback, "fotw_government_links", lambda codes: asked.append(set(codes)) or [])
    wayback.plan(world, None, tmp_path / "config.toml")
    wayback.plan(world, None, tmp_path / "config.toml", every=True)
    assert asked == [set(), {"X-1", "X-2", "X-3"}]


def test_status_and_plan_open_nothing_for_writing(world, tmp_path, capsys):
    before = _files(world)
    assert wayback.main(["--status", "--root", str(world)]) == 0
    assert wayback.main(["--plan", "--pause", "15", "--root", str(world), "--config", str(tmp_path / "c.toml")]) == 0
    out = capsys.readouterr().out
    assert "targets wait a lookup (--find)" in out and "--find 7 requests" in out
    assert _files(world) == before and not (world / wayback.LOG).exists()
    assert wayback.main(["--status", "--root", str(tmp_path / "absent")]) == 0 and not (tmp_path / "absent").exists()


def test_a_capped_find_stops_cleanly_and_the_same_command_resumes(world, tmp_path, capsys):
    _probed(world)
    lines = []
    args = _args(world, find=True, config=tmp_path / "config.toml")
    first = _Site()
    assert wayback.run(args, _paced(first, cap=3, log=lines.append), lines.append) == 0
    assert len(first.asked) == 3 and len(first.cdx()) == 2                   # robots.txt and two lookups
    assert "the cap of 3 requests is spent - the same command resumes" in lines[-2]
    assert lines[-1] == "this run: 3 requests."
    assert _statuses(world).count(wayback.NO_CAPTURE) == 2 and _statuses(world).count("") == 2   # the answered are kept
    second = _Site()
    assert wayback.run(args, _paced(second, cap=3, log=lines.append), lines.append) == 0
    assert len(second.cdx()) == 2 and not set(first.cdx()) & set(second.cdx())       # nothing asked twice
    assert lines[-1] == "this run: 3 requests." and "" not in _statuses(world)


def test_the_cap_counts_the_probes_of_live_sites_too(world, tmp_path, capsys):
    lines = []
    archive = _Site()
    assert wayback.run(_args(world, find=True, config=tmp_path / "config.toml"),
                       _paced(archive, cap=1, log=lines.append), lines.append) == 0
    assert archive.asked == [] and lines[-1] == "this run: 1 requests."      # the one request went to a probe
    assert NEW_HOME not in wayback.Cache(world / wayback.PROBE_CACHE)          # which was not finished: asked again


def test_a_capped_fetch_puts_the_page_it_stopped_in_back_and_the_rerun_finishes_it(world):
    _target(world, SYMBOLS)
    _target(world, FLAG_FILE, kind=wayback.KIND_FILE)
    first = _Site(captured=("img/",))
    with pytest.raises(wayback.CapReached):
        # robots.txt, the file, the page, the first picture's lookup and capture - and no more
        wayback.fetch(world, _paced(first, cap=5), log=lambda *_: None)
    assert len(first.asked) == 5 and len(first.captures()) == 3
    rows = wayback.load_targets(world)
    assert rows[FLAG_FILE]["status"] == wayback.ARCHIVED
    assert rows[SYMBOLS]["status"] == wayback.FOUND and rows[SYMBOLS]["cite"] == ""    # waits, whole
    stored = fotw.read_rows(world / wayback.IMAGES)
    assert [(r["original_url"], r["store_status"]) for r in stored] == [("http://region.gov.xx/img/a.png", "stored")]
    second = _Site(captured=("img/",))
    counts = wayback.fetch(world, _paced(second), log=lambda *_: None)
    rows = wayback.load_targets(world)
    assert rows[SYMBOLS]["status"] == wayback.ARCHIVED and rows[SYMBOLS]["cite"] == CITE
    assert counts[wayback.ARCHIVED] == 1 and len(fotw.read_rows(world / wayback.IMAGES)) == 2
    # the stored picture, its lookup and the file are not asked for again; the page is, its pictures not done
    assert not [u for u in second.asked if "img/a.png" in u or "flag.png" in u]
    assert len(second.captures("symbols.html")) == 1 and len([u for u in second.asked if "img/b.png" in u]) == 2
    third = _Site()
    wayback.fetch(world, _paced(third), log=lambda *_: None)
    assert third.asked == []                                                 # nothing waits: nothing is asked


@pytest.mark.parametrize("status, marked", [(429, False), (403, True)])
def test_the_archives_refusal_stops_the_run_at_once_with_no_retry(world, tmp_path, capsys, status, marked):
    _probed(world)
    lines = []
    site = _Site(answers={"url=" + OK_FILE: _Resp(b"no", status)})
    args = _args(world, find=True, config=tmp_path / "config.toml")
    net = _paced(site, log=lines.append)
    assert wayback.run(args, net, lines.append) == 4
    assert len(site.cdx(OK_FILE)) == 1 and "url=" + OK_FILE in site.asked[-1]        # asked once, nothing after it
    assert f"answered {status} - stopping" in lines[-2] and lines[-1] == f"this run: {len(site.asked)} requests."
    assert all(gap == 14 for gap in net.slept)                               # the pause, never a backoff
    row = wayback.load_targets(world)[OK_FILE]
    # a 429 marks nothing; a 403 is also the archive's answer for a URL it excludes, so the rerun passes it
    assert (row["status"], wayback.EXCLUDED in row["note"]) == ((wayback.ERROR, True) if marked else ("", False))
    again = _Site()
    assert wayback.run(args, _paced(again, log=lines.append), lines.append) == 0
    assert bool(again.cdx(OK_FILE)) is not marked
    if marked:                                                               # and only --retry-errors asks it again
        retry = _Site()
        assert wayback.run(_args(world, find=True, config=tmp_path / "config.toml", retry_errors=True),
                           _paced(retry, log=lines.append), lines.append) == 0
        assert len(retry.cdx(OK_FILE)) == 1 and wayback.load_targets(world)[OK_FILE]["status"] == wayback.NO_CAPTURE


def test_a_403_for_a_capture_marks_that_target_and_one_for_a_picture_marks_the_picture(world):
    _target(world, SYMBOLS)
    _target(world, FLAG_FILE, kind=wayback.KIND_FILE)
    site = _Site(answers={"id_/" + FLAG_FILE: _Resp(b"excluded", 403)}, captured=("img/",))
    with pytest.raises(wayback.ArchiveRefused):
        wayback.fetch(world, _paced(site), log=lambda *_: None)
    rows = wayback.load_targets(world)
    assert rows[FLAG_FILE]["status"] == wayback.ERROR and rows[FLAG_FILE]["note"] == f"{wayback.EXCLUDED} for its capture"
    assert rows[SYMBOLS]["status"] == wayback.FOUND and not site.captures("symbols")  # the run stopped there
    site = _Site(answers={"id_/http://region.gov.xx/img/a.png": _Resp(b"excluded", 403)}, captured=("img/",))
    with pytest.raises(wayback.ArchiveRefused):
        wayback.fetch(world, _paced(site), log=lambda *_: None)
    assert not site.captures("flag.png")                                     # the excluded file: not asked again
    assert wayback.load_targets(world)[SYMBOLS]["status"] == wayback.FOUND   # the page waits; its picture is marked
    assert [(r["original_url"], r["store_status"]) for r in fotw.read_rows(world / wayback.IMAGES)] == \
        [("http://region.gov.xx/img/a.png", wayback.EXCLUDED_IMAGE)]
    last = _Site(captured=("img/",))
    wayback.fetch(world, _paced(last), log=lambda *_: None)
    assert not [u for u in last.asked if "img/a.png" in u and "id_/" in u]   # the excluded picture: not asked again
    assert wayback.load_targets(world)[SYMBOLS]["status"] == wayback.ARCHIVED
    assert sorted(r["store_status"] for r in fotw.read_rows(world / wayback.IMAGES)) == [wayback.EXCLUDED_IMAGE, "stored"]
    retry = _Site()
    wayback.fetch(world, _paced(retry), log=lambda *_: None)
    assert retry.asked == []
    wayback.fetch(world, _paced(retry), log=lambda *_: None, retry_errors=True)
    assert len(retry.captures("flag.png")) == 1 and wayback.load_targets(world)[FLAG_FILE]["status"] == wayback.ARCHIVED


def test_a_bot_check_or_a_refusing_robots_txt_stops_before_anything_is_recorded(world, tmp_path, capsys):
    _probed(world)
    args = _args(world, find=True, config=tmp_path / "config.toml")
    lines = []
    site = _Site(answers={"/cdx/": _Resp(b"<html>Please solve this CAPTCHA</html>", 503)})
    assert wayback.run(args, _paced(site, log=lines.append), lines.append) == 5
    assert len(site.cdx()) == 1 and "bot check" in lines[-2]
    assert set(_statuses(world)) == {"", wayback.REFUSED}                    # no target failed for it
    for robots in (_Resp(b"User-agent: *\nDisallow: /\n"), _Resp(b"", 403), _Resp(b"", 503)):
        site = _Site(answers={"web.archive.org/robots.txt": robots})
        assert wayback.run(args, _paced(site, log=lines.append), lines.append) == 4
        assert set(site.asked) == {"https://web.archive.org/robots.txt"}     # robots.txt first, and nothing after it
        assert lines[-1] == f"this run: {len(site.asked)} requests."
        assert set(_statuses(world)) == {"", wayback.REFUSED}


def test_an_archive_that_does_not_answer_stops_the_run_instead_of_failing_every_target(world, tmp_path, capsys):
    _probed(world)
    lines = []
    site = _Site(answers={"/cdx/": _Resp(b"", 500)})
    args = _args(world, find=True, config=tmp_path / "config.toml")
    assert wayback.run(args, _paced(site, log=lines.append), lines.append) == 3
    by = _statuses(world)
    assert by.count(wayback.ERROR) == 2 and by.count("") == 2                # not one more target spent on it
    assert "did not answer 3 requests in a row" in lines[-2]
    healthy = _Site()
    assert wayback.run(_args(world, find=True, config=tmp_path / "config.toml", retry_errors=True),
                       _paced(healthy, log=lines.append), lines.append) == 0
    assert len(healthy.cdx()) == 4 and not {"", wayback.ERROR} & set(_statuses(world))


def test_a_live_sites_403_is_its_own_answer_and_never_the_runs(world, tmp_path):
    archive, live = _Site(), _Site(answers={NEW_HOME: _Resp(b"no", 403)})
    net = _paced(archive)
    wayback.find(world, net, None, tmp_path / "config.toml", probe_hosts=_paced(live, budget=net.budget),
                 log=lambda *_: None)
    assert wayback.Cache(world / wayback.PROBE_CACHE).get(NEW_HOME).startswith("refused")
    assert wayback.refusal(NEW_LINK, wayback.standing_refusals(wayback.load_targets(world), world))
