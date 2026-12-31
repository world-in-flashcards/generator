"""The government and reconstructed staging layers: their order, their rows' rules, the fetcher."""

from pathlib import Path

import pytest
from PIL import Image

from src import assets, datasets, government
from src.config import RunConfig

REPO = Path(__file__).resolve().parent.parent

GOOD_GOV = {"file": "TUR.2_1-e1.png", "source": "https://www.adiyaman.gov.tr/logo",
            "licence": government.NO_LICENCE_STATED, "credit": "T.C. Adıyaman Valiliği",
            "note": "fetched from the governorship's own site; page snapshot web:0123456789abcdef", "keyline": ""}

RECIPE = {"kind": government.EMBLEM_ON_FIELD,
          "fotw": "https://www.crwflags.com/fotw/flags/tr-02.html", "fotw_cite": "web:00be8bbe267a63e4",
          "fotw_quote": "The flag of Adıyaman Province (photo) is white with the provincial emblem.",
          "field": "#FFFFFF", "ratio": "2:3", "emblem": "https://www.adiyaman.gov.tr/logo",
          "emblem_cite": "web:0123456789abcdef", "emblem_size": "0.5 of the field's height",
          "placement": "centred"}


def recon_row(recipe=RECIPE, licence=government.NO_LICENCE_STATED):
    return {"file": "TUR.2_1-f1.svg", "source": recipe.get("emblem") or recipe.get("fotw", ""),
            "licence": licence, "credit": "composed by geo-deck-generator",
            "note": government.recipe_note(recipe, "composed from the governorship's logo;"), "keyline": ""}


def test_the_layers_come_in_the_ruled_order():
    """assets/media, then Commons, then government files as published, then reconstructions - and
    last, Flags of the World's pictures (ruled 2026-10-19), for a role no other layer fills."""
    layers = [p.as_posix() for p in RunConfig.load(REPO / "config.toml").asset_layers]
    tail = [datasets.label(p) for p in layers[1:]]
    assert tail == ["data/commons", "data/government", "data/reconstructed", "data/fotw_images"]


def test_a_published_file_outranks_a_reconstruction_of_the_same_flag(tmp_path):
    commons, gov, recon = (tmp_path / n for n in ("commons", "government", "reconstructed"))
    for d in (commons, gov, recon):
        d.mkdir()
    (recon / "TUR.2_1-f1.svg").write_text("<svg/>")
    (gov / "TUR.2_1-e1.png").write_bytes(b"x")
    layers = [tmp_path / "media", commons, gov, recon]
    (tmp_path / "media").mkdir()
    assert set(assets.find_layered(layers, "TUR.2_1")) == {("flag", 1, recon / "TUR.2_1-f1.svg"),
                                                           ("emblem", 1, gov / "TUR.2_1-e1.png")}
    (gov / "TUR.2_1-f1.png").write_bytes(b"x")
    assert ("flag", 1, gov / "TUR.2_1-f1.png") in assets.find_layered(layers, "TUR.2_1")
    assert ("flag", 1, recon / "TUR.2_1-f1.svg") not in assets.find_layered(layers, "TUR.2_1")
    (commons / "TUR.2_1-f1.svg").write_text("<svg/>")
    assert ("flag", 1, commons / "TUR.2_1-f1.svg") in assets.find_layered(layers, "TUR.2_1")
    assert ("flag", 1, gov / "TUR.2_1-f1.png") not in assets.find_layered(layers, "TUR.2_1")


def test_a_reconstruction_must_carry_its_whole_recipe():
    assert government.row_problems("reconstructed", recon_row()) == []
    for key in (*government.RECIPE_REQUIRED, *government.RECIPE_EMBLEM):
        recipe = {k: v for k, v in RECIPE.items() if k != key}
        problems = government.row_problems("reconstructed", recon_row(recipe))
        assert any(f"`{key}`" in p for p in problems), key
    drawn = {k: v for k, v in RECIPE.items() if k not in government.RECIPE_EMBLEM} | {"kind": government.DRAWN}
    assert government.row_problems("reconstructed", recon_row(drawn)) == []
    bare = dict(recon_row(), note="composed from the governorship's logo")
    assert any("no recipe" in p for p in government.row_problems("reconstructed", bare))
    uncited = RECIPE | {"fotw_cite": "https://www.crwflags.com/fotw/flags/tr-02.html"}
    assert any("snapshot cite" in p for p in government.row_problems("reconstructed", recon_row(uncited)))


def test_a_crop_carries_its_own_recipe_and_needs_no_fotw():
    """A crop from a publication (ruled 2026-10-13): a clean emblem cut from a lockup names its original and the box."""
    crop = {"kind": government.CROPPED, "original": "https://transnzoia.go.ke/logo.png",
            "original_cite": "web:6367e82165a59151", "box": "0,0,300,282", "size": "300x282"}
    row = {"file": "KE-42-e1.png", "source": crop["original"], "licence": government.NO_LICENCE_STATED,
           "credit": "cropped by geo-deck-generator", "note": government.recipe_note(crop, "cropped;"),
           "keyline": ""}
    assert government.row_problems("reconstructed", row) == []
    for key in government.RECIPE_CROPPED:
        bare = {k: v for k, v in crop.items() if k != key}
        if key == "kind":
            continue
        problems = government.row_problems("reconstructed", dict(row, note=government.recipe_note(bare)))
        assert any(f"`{key}`" in p for p in problems), key
    loose = crop | {"original_cite": "https://example.org/page"}
    assert any("original_cite" in p for p in
               government.row_problems("reconstructed", dict(row, note=government.recipe_note(loose))))


REDRAW = {"kind": government.REDRAWN,
          "design_from": "https://en.wikipedia.org/wiki/File:Roche_caiman_emblem.png",
          "design_cite": "https://en.wikipedia.org/wiki/File:Roche_caiman_emblem.png",
          "colours": "olive #9db43c, terracotta #d0785a", "simplified": "herons as flat shapes",
          "lettering": "the district's name left out; the motto set as paths"}


def redraw_row(recipe=REDRAW, licence=government.REDRAW_LICENCE, credit=government.REDRAW_CREDIT):
    return {"file": "SC-25-e1.svg", "source": recipe.get("design_from", ""), "licence": licence,
            "credit": credit, "note": government.recipe_note(recipe, "drawn by hand;"), "keyline": ""}


def test_a_redraw_carries_its_own_recipe_and_needs_no_fotw():
    """Our own redraws (ruled 2026-10-23): the picture looked at and its cite, the
    colours, the simplifications and the lettering - no FOTW, field or ratio, as nothing is copied."""
    assert government.row_problems("reconstructed", redraw_row()) == []
    for key in government.RECIPE_REDRAWN:
        bare = {k: v for k, v in REDRAW.items() if k != key}
        problems = government.row_problems("reconstructed", redraw_row(bare))
        assert any(f"lacks `{key}`" in p or "kind" in p for p in problems), key
    datei = REDRAW | {"design_cite": "https://de.wikipedia.org/wiki/Datei:Coat_of_arms_of_Erongo_Region.svg"}
    assert government.row_problems("reconstructed", redraw_row(datei)) == []
    article = REDRAW | {"design_cite": "https://de.wikipedia.org/wiki/Erongo"}
    assert any("design_cite" in p for p in government.row_problems("reconstructed", redraw_row(article)))
    loose = REDRAW | {"design_cite": "https://www.example.gov/logo"}
    assert any("design_cite" in p for p in government.row_problems("reconstructed", redraw_row(loose)))
    social = REDRAW | {"design_from": "https://www.facebook.com/x/photos/1"}
    assert any("social media" in p for p in government.row_problems("reconstructed", redraw_row(social)))
    for kind in government.REDRAW_KINDS:
        assert kind in government.RECIPE_KINDS


def test_arms_from_a_blazon_quote_and_cite_it():
    arms = REDRAW | {"kind": government.REDRAWN_FROM_BLAZON}
    problems = government.row_problems("reconstructed", redraw_row(arms))
    assert any("lacks `blazon`" in p for p in problems) and any("lacks `blazon_cite`" in p for p in problems)
    cited = arms | {"blazon": "Sable a pelican in her piety Argent", "blazon_cite": "web:6953a26d79140d32"}
    assert government.row_problems("reconstructed", redraw_row(cited)) == []
    wiki = cited | {"blazon_cite": "wiki:es:4105506@174854302"}
    assert government.row_problems("reconstructed", redraw_row(wiki)) == []
    loose = cited | {"blazon_cite": "data/fotw/ZAF/za-kn.txt"}
    assert any("blazon_cite" in p for p in government.row_problems("reconstructed", redraw_row(loose)))
    collage = REDRAW | {"kind": government.STYLISED_REDRAW}
    assert government.row_problems("reconstructed", redraw_row(collage)) == []


def test_a_redraw_is_cc0_and_credited_to_the_project():
    assert any("CC0" in p for p in government.row_problems("reconstructed", redraw_row(licence="Fair use")))
    assert any("credit" in p for p in government.row_problems("reconstructed", redraw_row(credit="someone")))
    # The rule is the redraw's: a composition keeps the licence of what it composed.
    assert government.row_problems("reconstructed", recon_row()) == []


def test_a_flag_may_be_composed_on_our_own_redraw_of_its_emblem():
    own = RECIPE | {"emblem": "data/reconstructed/TUR.2_1-e1.svg",
                    "emblem_cite": "data/reconstructed/TUR.2_1-e1.svg"}
    # its `source` is still a URL: the page describing the field
    row = recon_row(own, licence="CC0") | {"source": RECIPE["fotw"]}
    assert government.row_problems("reconstructed", row) == []
    elsewhere = own | {"emblem_cite": "data/government/TUR.2_1-e1.png"}
    assert any("emblem_cite" in p for p in government.row_problems("reconstructed", recon_row(elsewhere)))


def test_a_composition_may_be_measured_from_the_current_flag_instead_of_fotw():
    """EG-MT-f1 (ruled 2026-10-23): FOTW describes no flag, so the basis is the deck's current flag."""
    measured = {k: v for k, v in RECIPE.items() if k not in government.RECIPE_FOTW} | {
        "basis": "measured from the current flag", "basis_cite": "assets/media/EG-MT-f1.png"}
    assert government.row_problems("reconstructed", recon_row(measured)) == []
    uncited = {k: v for k, v in measured.items() if k != "basis_cite"}
    assert any("basis_cite" in p for p in government.row_problems("reconstructed", recon_row(uncited)))
    loose = measured | {"basis_cite": "a photograph somewhere"}
    assert any("basis_cite" in p for p in government.row_problems("reconstructed", recon_row(loose)))
    # without a basis, FOTW's description is still required
    bare = {k: v for k, v in RECIPE.items() if k not in government.RECIPE_FOTW}
    assert any("lacks `fotw`" in p for p in government.row_problems("reconstructed", recon_row(bare)))


def test_the_recipe_round_trips_through_the_note():
    note = government.recipe_note(RECIPE, "composed;")
    assert government.parse_recipe(note) == RECIPE
    assert note.startswith("composed; recipe: kind=emblem-on-field ;; fotw=")


def test_no_licence_stated_is_its_own_marker_and_never_fair_use():
    assert government.NO_LICENCE_STATED != government.FAIR_USE
    assert government.NO_LICENCE_STATED.lower() != "fair use"
    assert government.row_problems("government", GOOD_GOV) == []
    for layer in ("government", "reconstructed"):
        row = GOOD_GOV if layer == "government" else recon_row()
        assert any("Fair use" in p for p in government.row_problems(layer, dict(row, licence="Fair use")))
        assert any("licence" in p for p in government.row_problems(layer, dict(row, licence="")))
    # Another layer's fair-use rows are not this module's business.
    assert government.row_problems("commons", dict(GOOD_GOV, licence="Fair use")) == []


def test_a_government_file_must_cite_its_page_snapshot():
    row = dict(GOOD_GOV, note="fetched from the governorship's own site")
    assert any("snapshot" in p for p in government.row_problems("government", row))


@pytest.mark.parametrize("url", ["https://www.facebook.com/adiyamanvaliligi/photos/1",
                                 "https://m.facebook.com/x", "https://scontent.xx.fbcdn.net/v/t1/a.jpg",
                                 "https://www.instagram.com/p/x", "https://x.com/valilik/status/1"])
def test_a_facebook_or_other_social_url_is_refused_as_a_source(url):
    assert government.social_host(url)
    assert any("social media" in p for p in government.row_problems("government", dict(GOOD_GOV, source=url)))
    with pytest.raises(government.GovernmentProblem, match="social media"):
        government.Hosts(http=Never()).get(url)
    with pytest.raises(government.GovernmentProblem):
        government.snapshot_page(government.Hosts(http=Never()), url)
    assert not government.social_host("https://www.adiyaman.gov.tr/")
    assert not government.social_host("https://notfacebook.com.example.org/")


def test_the_build_refuses_a_government_asset_whose_row_breaks_a_ruling(tmp_path):
    gov = tmp_path / "government"
    gov.mkdir()
    path = gov / "TUR.2_1-e1.png"
    free = dict(GOOD_GOV, licence="CC BY 4.0")
    assert assets.attribution_for({path.name: free}, path) == \
        f"{free['source']} (credit: {free['credit']})"
    with pytest.raises(assets.AssetProblem, match="Fair use"):
        assets.attribution_for({path.name: dict(GOOD_GOV, licence="Fair use")}, path)


@pytest.mark.parametrize("layer", ["government", "commons", "reconstructed", "media"])
@pytest.mark.parametrize("licence", ["Fair use", "No licence stated", "PD-Amtliches Werk", " fair use "])
def test_no_unfree_picture_ships_from_any_layer(tmp_path, layer, licence):
    # No unfree picture ships (ruled 2026-10-20 by Jens Nordmark (@nordmarj)): a row staged as
    # `No licence stated` is a valid row for its layer, but it may not reach a card, and neither
    # may `Fair use` from any layer, Commons included.
    path = tmp_path / layer / "TUR.2_1-e1.png"
    with pytest.raises(assets.AssetProblem, match="no unfree picture ships"):
        assets.attribution_for({path.name: dict(GOOD_GOV, licence=licence)}, path)


# ---------------------------------------------------------------------------- the fetcher

class Never:
    def get(self, *a, **k):
        raise AssertionError("no request may be made")


class Response:
    def __init__(self, status=200, text="", headers=None, body=b""):
        self.status_code, self.text, self.headers, self.content = status, text, headers or {}, body or text.encode()
        self.url = ""

    def iter_content(self, _):
        yield self.content

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class Site:
    ROBOTS = "User-agent: *\nDisallow: /kurumlar\n"

    def __init__(self):
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append(url)
        if url.endswith("/robots.txt"):
            return Response(text=self.ROBOTS)
        if url.endswith("/old"):
            return Response(301, headers={"Location": "/kurumlar/x/logo.png"})
        return Response(headers={"Content-Type": "image/png"}, body=b"\x89PNG\r\n\x1a\nrest")


def test_robots_txt_is_obeyed_redirects_included_and_the_delay_is_per_host(tmp_path):
    site, slept, now = Site(), [], [0.0]
    hosts = government.Hosts(http=site, sleep=lambda s: (slept.append(s), now.__setitem__(0, now[0] + s)),
                             clock=lambda: now[0], log=lambda *a: None)
    with pytest.raises(government.RobotsRefused):
        hosts.get("https://www.adiyaman.gov.tr/kurumlar/adiyaman.gov.tr/Kurumsal/adiyaman_logo.png")
    with pytest.raises(government.RobotsRefused):
        hosts.get("https://www.adiyaman.gov.tr/old")          # the redirect lands where robots forbids
    assert not any("/kurumlar" in c for c in site.calls)
    row = government.fetch_file(hosts, "https://www.adiyaman.gov.tr/kurumlar/a.png", root=tmp_path)
    assert row["status"] == "robots-disallowed"
    # The refusal is indexed, and a rerun does not ask again.
    assert government.load_index(tmp_path)["https://www.adiyaman.gov.tr/kurumlar/a.png"]["status"] == "robots-disallowed"
    stored = government.fetch_file(hosts, "https://www.adiyaman.gov.tr/logo.png", root=tmp_path)
    assert stored["status"] == "stored" and (tmp_path / stored["file"]).read_bytes().startswith(b"\x89PNG")
    calls = len(site.calls)
    assert government.fetch_file(hosts, "https://www.adiyaman.gov.tr/logo.png", root=tmp_path)["status"] == "stored"
    assert len(site.calls) == calls                           # resumable: not fetched twice
    # Every request to one host waited out the delay; a second host did not wait on the first.
    assert slept and all(s <= government.DELAY_SECONDS for s in slept)
    before = len(slept)
    hosts.get("https://www.izmir.gov.tr/logo.png")
    assert len(slept) == before + 1        # izmir's robots.txt went at once; only its second request waited


def test_a_robots_txt_the_host_will_not_serve_is_never_permission():
    class Challenged:                       # a bot check answers every request, robots.txt included
        def __init__(self, status):
            self.status, self.calls = status, []

        def get(self, url, **kwargs):
            self.calls.append(url)
            return Response(self.status, text="<title>POW</title>")

    for status in (503, 500, 429, 400, 451):
        site = Challenged(status)
        hosts = government.Hosts(http=site, sleep=lambda s: None, log=lambda *a: None)
        assert not hosts.allowed("https://www.heraldry-wiki.com/heraldrywiki/index.php?title=Kenya")
        with pytest.raises(government.RobotsRefused):
            hosts.get("https://www.heraldry-wiki.com/heraldrywiki/index.php?title=Kenya")
        assert all(c.endswith("/robots.txt") for c in site.calls)      # the page itself was never asked for
    missing = government.Hosts(http=Challenged(404), sleep=lambda s: None, log=lambda *a: None)
    assert missing.allowed("https://example.org/page")                 # no robots.txt at all still allows


def test_a_wildcard_rule_and_a_redirected_robots_txt_are_obeyed():
    class Moved:                            # http://...'s robots.txt redirects to https://www....'s
        def __init__(self):
            self.calls = []

        def get(self, url, **kwargs):
            self.calls.append(url)
            if url == "http://a.example/robots.txt":
                return Response(301, headers={"Location": "https://www.a.example/robots.txt"})
            return Response(text="User-agent: *\nCrawl-delay: 30\nDisallow: /*?sheet=\n")

    site = Moved()
    hosts = government.Hosts(http=site, sleep=lambda s: None, log=lambda *a: None)
    assert hosts.allowed("http://a.example/n") and not hosts.allowed("http://a.example/n?sheet=5")
    assert site.calls == ["http://a.example/robots.txt", "https://www.a.example/robots.txt"]
    assert hosts.delays["http://a.example"] == 30


def test_a_host_that_does_not_answer_for_its_robots_txt_is_not_allowed():
    class Silent:
        def get(self, url, **kwargs):
            raise ConnectionError("no route")

    hosts = government.Hosts(http=Silent(), sleep=lambda s: None, log=lambda *a: None)
    assert not hosts.allowed("https://a.example/page")
    with pytest.raises(government.GovernmentProblem, match="does not answer"):
        hosts.get("https://a.example/page")


def test_a_composed_flag_embeds_the_emblem_unchanged_on_the_field(tmp_path):
    Image.new("RGBA", (200, 100), (200, 0, 0, 255)).save(tmp_path / "e.png")
    geometry = government.compose_emblem_flag(tmp_path / "e.png", tmp_path / "f.svg", field="#FFFFFF",
                                              emblem_height=0.5)
    assert geometry["ratio"] == "2:3" and geometry["placement"] == "centred"
    picture = Image.open(__import__("io").BytesIO(assets.rasterise(tmp_path / "f.svg", 300))).convert("RGBA")
    assert picture.size == (450, 300)
    assert picture.getpixel((5, 5)) == (255, 255, 255, 255)
    assert picture.getpixel((225, 150)) == (200, 0, 0, 255)


def test_a_staged_file_is_refused_when_it_is_the_national_picture_another_regions_or_rejected(tmp_path):
    media, gov = tmp_path / "media", tmp_path / "government"
    for d in (media, gov):
        d.mkdir()
    crescent = Image.new("RGBA", (300, 200), (227, 10, 23, 255))
    crescent.save(media / "TUR-f1.png")                       # the country's own flag
    logo = Image.new("RGBA", (200, 200), (255, 255, 255, 255))
    logo.paste((20, 60, 160, 255), (40, 40, 160, 160))
    logo.save(gov / "TUR.7_1-e1.png")                         # Ankara's, already staged
    national = tmp_path / "national.png"
    crescent.resize((600, 400)).save(national)                # the same picture, saved again
    shared = tmp_path / "shared.png"
    shared.write_bytes((gov / "TUR.7_1-e1.png").read_bytes())
    own = tmp_path / "own.png"
    Image.new("RGBA", (200, 200), (0, 140, 60, 255)).save(own)
    layers = [media, gov]
    assert any("country's own" in p for p in government.staging_problems(national, "TUR.2_1", "flag", layers))
    assert any("same file" in p for p in government.staging_problems(shared, "TUR.2_1", "emblem", layers))
    assert government.staging_problems(own, "TUR.2_1", "emblem", layers) == []
    rejected = tmp_path / "rejected.tsv"
    rejected.write_text("code\trole\tfilename\treason\tevidence\tdate\n"
                        "TUR.40_1\tarms\tCoat of arms İstanbul.svg\tbrand mark\truled\t2026-09-17\n",
                        encoding="utf-8")
    problems = government.staging_problems(own, "TUR.40_1", "emblem", layers,
                                           "https://example.gov.tr/Coat_of_arms_İstanbul.svg", rejected)
    assert any("rejected.tsv" in p for p in problems)
    # Istanbul's governorship logo is a different file from the rejected municipal mark.
    assert government.staging_problems(own, "TUR.40_1", "emblem", layers,
                                       "https://www.istanbul.gov.tr/valilik_logo.png", rejected) == []


def test_a_host_that_does_not_answer_is_asked_once_not_once_per_file(tmp_path):
    class Dead:
        calls = 0

        def get(self, url, **kwargs):
            Dead.calls += 1
            raise ConnectionError("no route")

    hosts = government.Hosts(http=Dead(), sleep=lambda s: None, backoff=(1,), log=lambda *a: None)
    first = government.fetch_file(hosts, "https://www.isay.gov.tr/a.rar", root=tmp_path)
    asked = Dead.calls
    second = government.fetch_file(hosts, "https://www.isay.gov.tr/b.rar", root=tmp_path)
    assert first["status"] == second["status"] == "error" and "does not answer" in second["why"]
    assert Dead.calls == asked == 2                      # robots.txt, once retried; nothing after


def test_a_hand_download_is_indexed_as_such_and_never_fetched(tmp_path):
    """The governorships' robots.txt forbids this tool their files, so a person downloads them."""
    picture = tmp_path / "logo.png"
    Image.new("RGBA", (40, 40), (200, 0, 0, 255)).save(picture)
    url = "https://www.adiyaman.gov.tr/kurumlar/adiyaman.gov.tr/Kurumsal/adiyaman_logo.png"
    row = government.record_by_hand(picture, url, code="TUR.2_1", role="emblem",
                                    page="https://www.adiyaman.gov.tr/kurumsal-kimlik",
                                    page_cite="web:0123456789abcdef", who="Jens Nordmark (@nordmarj)",
                                    root=tmp_path / "store")
    assert row["status"] == government.BY_HAND == "downloaded-by-hand"
    assert "Jens Nordmark (@nordmarj)" in row["why"] and (tmp_path / "store" / row["file"]).exists()
    assert government.load_index(tmp_path / "store")[url]["status"] == government.BY_HAND
    again = government.record_by_hand(picture, url, code="TUR.2_1", role="emblem", page="https://x.gov.tr/",
                                      page_cite="web:0123456789abcdef", who="Jens Nordmark (@nordmarj)",
                                      root=tmp_path / "store")
    assert again["file"] == row["file"]
    assert len((tmp_path / "store" / "index.tsv").read_text(encoding="utf-8").splitlines()) == 2
    for bad in ({"page_cite": "https://x"}, {"who": ""}, {"page": "https://www.facebook.com/valilik"}):
        args = {"code": "TUR.2_1", "role": "emblem", "page": "https://x.gov.tr/",
                "page_cite": "web:0123456789abcdef", "who": "J", **bad}
        with pytest.raises(government.GovernmentProblem):
            government.record_by_hand(picture, url, root=tmp_path / "store", **args)


def test_two_composed_flags_with_different_emblems_are_not_the_same_picture(tmp_path):
    """Mostly white field: at 24 px the whole pictures agree, so the check compares their ink."""
    recon = tmp_path / "reconstructed"
    recon.mkdir()
    one, two = tmp_path / "one.png", tmp_path / "two.png"
    Image.new("RGBA", (120, 120), (200, 0, 0, 255)).save(one)
    ring = Image.new("RGBA", (120, 120), (0, 0, 0, 0))
    ring.paste((0, 90, 160, 255), (0, 0, 120, 40))
    ring.paste((230, 170, 0, 255), (0, 80, 120, 120))
    ring.save(two)
    government.compose_emblem_flag(one, recon / "TUR.2_1-f1.svg", emblem_height=0.3)
    government.compose_emblem_flag(two, tmp_path / "TUR.3_1-f1.svg", emblem_height=0.3)
    assert government.staging_problems(tmp_path / "TUR.3_1-f1.svg", "TUR.3_1", "flag", [recon]) == []
    government.compose_emblem_flag(one, tmp_path / "TUR.7_1-f1.svg", emblem_height=0.35)
    assert government.staging_problems(tmp_path / "TUR.7_1-f1.svg", "TUR.7_1", "flag", [recon])


def test_pictures_told_apart_only_by_a_kept_name_pass_only_between_regions_so_ruled(tmp_path):
    """Turkey's 13 header lockups (ruled 2026-09-27): at 24 px their names are a smear."""
    gov = tmp_path / "government"
    gov.mkdir()

    def lockup(path, words):
        im = Image.new("RGBA", (280, 65), (255, 255, 255, 255))
        im.paste((200, 20, 30, 255), (4, 4, 60, 60))
        from PIL import ImageDraw
        ImageDraw.Draw(im).text((70, 25), words, fill=(0, 0, 0, 255))
        im.save(path)

    lockup(gov / "TUR.6_1-e1.png", "T.C. AMASYA VALILIGI")
    lockup(tmp_path / "ardahan.png", "T.C. ARDAHAN VALILIGI")
    both = frozenset({"TUR.6_1", "TUR.9_1"})
    assert government.staging_problems(tmp_path / "ardahan.png", "TUR.9_1", "emblem", [gov])
    assert government.staging_problems(tmp_path / "ardahan.png", "TUR.9_1", "emblem", [gov], legible=both) == []
    # Not ruled on both sides: the check stands.
    assert government.staging_problems(tmp_path / "ardahan.png", "TUR.9_1", "emblem", [gov],
                                       legible=frozenset({"TUR.9_1"}))
    # The same bytes are refused whatever the ruling.
    (tmp_path / "copy.png").write_bytes((gov / "TUR.6_1-e1.png").read_bytes())
    assert any("same file" in p for p in government.staging_problems(
        tmp_path / "copy.png", "TUR.9_1", "emblem", [gov], legible=both))


def test_a_cmyk_jpeg_emblem_is_embedded_as_its_rgb_conversion(tmp_path):
    # resvg decodes a CMYK JPEG wrongly; the composer embeds Pillow's RGB conversion as PNG and says so.
    Image.new("CMYK", (100, 100), (0, 255, 255, 0)).save(tmp_path / "e.jpg")       # red, in CMYK
    geometry = government.compose_emblem_flag(tmp_path / "e.jpg", tmp_path / "f.svg", field="#FFFFFF")
    assert "CMYK" in geometry["emblem_converted"]
    assert "image/png" in (tmp_path / "f.svg").read_text(encoding="utf-8")
    picture = Image.open(__import__("io").BytesIO(assets.rasterise(tmp_path / "f.svg", 300))).convert("RGB")
    r, g, b = picture.getpixel((225, 150))
    assert r > 200 and g < 60 and b < 60
    Image.new("RGB", (100, 100), (0, 0, 255)).save(tmp_path / "rgb.jpg")
    assert "emblem_converted" not in government.compose_emblem_flag(tmp_path / "rgb.jpg", tmp_path / "g.svg")


# ---------------------------------------------------------------------------- divided fields

def _render(path, height=300):
    return Image.open(__import__("io").BytesIO(assets.rasterise(path, height))).convert("RGBA")


def _near(pixel, colour, slack=6):
    return all(abs(a - b) <= slack for a, b in zip(pixel, colour))


GREEN, YELLOW, BLUE, WHITE = (0, 154, 73, 255), (252, 209, 22, 255), (0, 80, 160, 255), (255, 255, 255, 255)


def test_a_vertical_triband_keeps_its_band_widths_and_its_emblem_in_the_centre_band(tmp_path):
    """Tunapuna-Piarco: green-white-green about 2:3:2, the seal in the white (ruled 2026-10-13)."""
    Image.new("RGBA", (100, 100), (200, 0, 0, 255)).save(tmp_path / "e.png")
    geometry = government.compose_flag(tmp_path / "e.png", tmp_path / "f.svg", "triband-vertical",
                                       ["#009A49", "#FFFFFF", "#009A49"], ratio=(1, 2), bands=(2, 3, 2),
                                       emblem_height=0.6)
    assert geometry["field"] == "vertical triband #009A49 | #FFFFFF | #009A49, bands 2:3:2"
    picture = _render(tmp_path / "f.svg")
    assert picture.size == (600, 300)
    edge = 600 * 2 / 7                                       # 171.4: the hoist band's width
    assert _near(picture.getpixel((int(edge) - 3, 10)), GREEN)
    assert _near(picture.getpixel((int(edge) + 3, 10)), WHITE)
    assert _near(picture.getpixel((600 - int(edge) + 3, 10)), GREEN)
    assert _near(picture.getpixel((300, 150)), (200, 0, 0, 255))
    # Penal-Debe's narrow yellow band: the emblem is shrunk to stay inside it.
    Image.new("RGBA", (300, 100), (200, 0, 0, 255)).save(tmp_path / "wide.png")
    government.compose_flag(tmp_path / "wide.png", tmp_path / "g.svg", "triband-vertical",
                            ["#009A49", "#FCD116", "#009A49"], ratio=(3, 5), emblem_height=0.6)
    picture = _render(tmp_path / "g.svg")                      # 500 x 300; centre band 166.7 wide
    assert _near(picture.getpixel((250 - 83 + 4, 150)), YELLOW)   # inside the band, beside the emblem
    assert _near(picture.getpixel((250, 150)), (200, 0, 0, 255))


def test_a_horizontal_triband_and_the_two_diagonal_divisions(tmp_path):
    Image.new("RGBA", (20, 20), (200, 0, 0, 255)).save(tmp_path / "e.png")
    government.compose_flag(tmp_path / "e.png", tmp_path / "h.svg", "triband-horizontal",
                            ["#0050A0", "#FFFFFF", "#009A49"], emblem_height=0.2)
    picture = _render(tmp_path / "h.svg")
    assert _near(picture.getpixel((10, 20)), BLUE) and _near(picture.getpixel((10, 280)), GREEN)
    # The Maldives' Faafu: blue (upper hoist) over green (lower fly) - per bend sinister.
    geometry = government.compose_flag(tmp_path / "e.png", tmp_path / "d.svg", "per-bend-sinister",
                                       ["#0050A0", "#009A49"], emblem_height=0.2)
    assert "lower hoist to upper fly" in geometry["field"]
    picture = _render(tmp_path / "d.svg")
    assert _near(picture.getpixel((10, 10)), BLUE) and _near(picture.getpixel((440, 290)), GREEN)
    government.compose_flag(tmp_path / "e.png", tmp_path / "b.svg", "per-bend", ["#0050A0", "#009A49"],
                            emblem_height=0.2)
    picture = _render(tmp_path / "b.svg")
    assert _near(picture.getpixel((440, 10)), BLUE) and _near(picture.getpixel((10, 290)), GREEN)
    government.compose_flag(tmp_path / "e.png", tmp_path / "band.svg", "bend",
                            ["#0050A0", "#FCD116", "#009A49"], band_width=0.2, emblem_height=0.1)
    picture = _render(tmp_path / "band.svg")
    assert _near(picture.getpixel((75, 50)), YELLOW)           # on the diagonal, off the emblem
    assert _near(picture.getpixel((400, 30)), BLUE) and _near(picture.getpixel((30, 270)), GREEN)


def test_a_turned_emblem_fits_its_turned_box_and_the_output_is_deterministic(tmp_path):
    """Iraq's "logo placed diagonally": a tall bar turned 45 degrees anticlockwise."""
    bar = Image.new("RGBA", (40, 200), (0, 0, 0, 0))
    bar.paste((200, 0, 0, 255), (0, 0, 40, 200))
    bar.save(tmp_path / "bar.png")
    geometry = government.compose_flag(tmp_path / "bar.png", tmp_path / "t.svg", "plain", ["#FFFFFF"],
                                       emblem_height=0.8, rotation=-45)
    assert geometry["placement"] == "centred, turned 45 degrees anticlockwise"
    picture = _render(tmp_path / "t.svg")                      # 450 x 300, centre (225, 150)
    assert _near(picture.getpixel((225, 150)), (200, 0, 0, 255))
    assert _near(picture.getpixel((225 - 60, 150 - 60)), (200, 0, 0, 255))   # the bar's top leans to the hoist
    assert _near(picture.getpixel((225 + 60, 150 - 60)), WHITE)
    assert _near(picture.getpixel((225, 150 - 100)), WHITE)
    red_rows = [y for y in range(300) if any(picture.getpixel((x, y))[1] < 100 for x in range(0, 450, 2))]
    assert max(red_rows) - min(red_rows) <= 0.8 * 300 + 2       # the turned box, not the bar, is sized
    before = (tmp_path / "t.svg").read_bytes()
    government.compose_flag(tmp_path / "bar.png", tmp_path / "t.svg", "plain", ["#FFFFFF"],
                            emblem_height=0.8, rotation=-45)
    assert (tmp_path / "t.svg").read_bytes() == before


def test_a_tinted_emblem_drops_its_published_ground_and_keeps_its_marks_in_one_colour(tmp_path):
    """Faafu's "white logo" where the council publishes a coloured one on white."""
    logo = Image.new("RGB", (100, 100), (249, 249, 249))      # a JPEG's near-white ground
    logo.paste((200, 0, 0), (30, 30, 70, 70))
    logo.save(tmp_path / "logo.jpg", quality=95)
    geometry = government.compose_flag(tmp_path / "logo.jpg", tmp_path / "w.svg", "per-bend-sinister",
                                       ["#0050A0", "#009A49"], emblem_height=0.6, tint="#FFFFFF")
    assert "#FFFFFF" in geometry["emblem_tint"]
    import base64
    assert base64.b64encode((tmp_path / "logo.jpg").read_bytes()).decode() in (tmp_path / "w.svg").read_text()
    picture = _render(tmp_path / "w.svg")                      # emblem 180 px square at the centre
    assert _near(picture.getpixel((225, 150)), WHITE, slack=12)      # the red mark, now white
    assert _near(picture.getpixel((225 - 75, 150 - 75)), BLUE, slack=2)    # the ground, dropped: no faint box


def test_a_divided_field_refuses_what_it_cannot_draw(tmp_path):
    Image.new("RGBA", (20, 20), (200, 0, 0, 255)).save(tmp_path / "e.png")
    for kind, colours, extra in (("triband-vertical", ["#FFFFFF", "#000000"], {}),
                                 ("plain", ["white"], {}), ("chequy", ["#FFFFFF"], {}),
                                 ("bend", ["#FFFFFF", "#000000", "#FFFFFF"], {}),
                                 ("triband-vertical", ["#FFFFFF"] * 3, {"bands": (1, 0, 1)})):
        with pytest.raises(government.GovernmentProblem):
            government.compose_flag(tmp_path / "e.png", tmp_path / "x.svg", kind, colours, **extra)


def test_a_composed_emblem_may_be_cited_by_its_commons_file_page():
    """Andorra's comús are composed from the card's Commons emblem (ruled 2026-10-13)."""
    commons = RECIPE | {"emblem": "https://commons.wikimedia.org/wiki/File:Emblem_of_Canillo.svg",
                        "emblem_cite": "https://commons.wikimedia.org/wiki/File:Emblem_of_Canillo.svg"}
    assert government.row_problems("reconstructed", recon_row(commons, licence="CC BY-SA 4.0")) == []
    loose = RECIPE | {"emblem_cite": "https://www.canillo.ad/manual-de-marca"}
    assert any("emblem_cite" in p for p in government.row_problems("reconstructed", recon_row(loose)))


def test_a_long_retry_after_gives_up_rather_than_sleeping(tmp_path):
    """A Retry-After beyond the cap is a host to give up on: honouring one, a fetch sat 23 minutes (2026-10-18)."""
    class Busy:
        status_code = 503
        headers = {"Retry-After": "1380"}

    class Http:
        def get(self, url, **kwargs):
            return Busy()

    slept = []
    hosts = government.Hosts(http=Http(), sleep=slept.append, backoff=(1, 2), log=lambda *a: None)
    assert hosts._raw("https://slow.example/a.png", {}).status_code == 503
    assert all(s <= government.MAX_RETRY_AFTER_SECONDS for s in slept) and len(slept) <= 1


def test_a_pause_asked_for_as_a_date_is_waited_out():
    from datetime import datetime, timedelta, timezone

    when = (datetime.now(timezone.utc) + timedelta(seconds=90)).strftime("%a, %d %b %Y %H:%M:%S GMT")
    answers, slept = [Response(503, headers={"Retry-After": when}), Response(200)], []

    class Http:
        def get(self, url, **kwargs):
            return answers.pop(0)

    hosts = government.Hosts(http=Http(), sleep=slept.append, clock=lambda: 0.0, backoff=(1, 2), log=lambda *a: None)
    assert hosts._raw("https://a.example/a.png", {}).status_code == 200
    assert 87 <= slept[0] <= 90


def test_a_body_that_trickles_past_the_deadline_is_abandoned(tmp_path):
    class Trickle:
        status_code = 200
        headers = {"Content-Type": "image/png"}

        def iter_content(self, size):
            for _ in range(5):
                yield b"x" * 10

    class Http:
        def get(self, url, **kwargs):
            return Trickle()

    ticks = iter(range(0, 10_000, 400))
    hosts = government.Hosts(http=Http(), sleep=lambda s: None, clock=lambda: next(ticks), log=lambda *a: None)
    hosts.robots["https://slow.example"] = government.snapshot.Robots("", hosts.agent)
    row = government.fetch_file(hosts, "https://slow.example/a.png", root=tmp_path)
    assert row["status"] == "error" and "still arriving" in row["why"]
