"""Checking a sourced image's URL against the picture - every rule on the case that made it."""

from __future__ import annotations

import io

from PIL import Image

from src import reattribute as r


# --- reading what the import recorded ---------------------------------------------------


def test_every_recorded_url_shape_gives_the_filename():
    cases = {
        "https://en.wikipedia.org/wiki/File:Flag_of_Kansas.svg": "Flag of Kansas.svg",
        "https://en.wikipedia.org/wiki/File:Flag_of_Hawaii.svg-": "Flag of Hawaii.svg",
        "https://en.wikipedia.org/wiki/File:Coat_of_arms_of_Namibia.svg -": "Coat of arms of Namibia.svg",
        "https://en.wikipedia.org/wiki/File:Emblem_of_Qatar.svghttps://en.wikipedia.org/wiki/File:X.svg":
            "Emblem of Qatar.svg",
        "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Foo_bar.svg/120px-Foo_bar.svg.png":
            "Foo bar.svg",
        "https://fr.m.wikipedia.org/wiki/Fichier": "",
    }
    for url, name in cases.items():
        assert r.filename_of(url)[1] == name, url
    assert r.filename_of("https://fr.m.wikipedia.org/wiki/File:A.svg")[0] == "fr.wikipedia.org"


# --- the decision ---------------------------------------------------------------------


def test_a_url_dealt_to_the_wrong_slot_is_corrected_to_the_regions_own_file():
    # Albania's emblem slot recorded the naval ensign; the picture is the coat of arms.
    got = r.decide("ALB-e1.png", "Naval Ensign of Albania.svg",
                   {"Naval Ensign of Albania.svg": 123.2, "Coat of arms of Albania.svg": 1.0,
                    "Flag of Albania.svg": 105.4})
    assert (got.verdict, got.chosen) == (r.CORRECTED, "Coat of arms of Albania.svg")


def test_the_recorded_file_is_confirmed_even_when_a_duplicate_scores_a_hair_better():
    # Tierra del Fuego: two files of one flag, 1.93 against 1.91. Nothing is wrong.
    got = r.decide("ARG.23_1-f1.png", "A.svg", {"A.svg": 1.93, "B.svg": 1.91})
    assert got.verdict == r.CONFIRMED and got.chosen == "A.svg"


def test_a_small_improvement_never_moves_a_url():
    # Casanare: `Flag of Casanare Department.svg` at 1.1 against `Flag of Casanare.svg` at 0.03.
    got = r.decide("COL.10_2-f1.png", "Dept.svg", {"Dept.svg": 1.1, "Plain.svg": 0.03})
    assert got.verdict == r.CONFIRMED


def test_a_recorded_file_no_candidate_resembles_is_left_unclear():
    got = r.decide("WSM-f1.png", "Flag of Samoa.svg", {"Flag of Samoa.svg": 114.9, "Arms.svg": 65.1})
    assert got.verdict == r.UNCLEAR and got.chosen == ""


def test_a_row_without_a_url_is_found_only_when_one_candidate_clearly_matches():
    assert r.decide("CAN-f1.png", "", {"Flag.svg": 1.0, "Arms.svg": 90.0}).verdict == r.FOUND
    assert r.decide("X-f1.png", "", {"A.svg": 12.0, "B.svg": 14.0}).verdict == r.NO_URL
    assert r.decide("X-f1.png", "", {}).verdict == r.NO_URL


def test_two_slots_of_one_region_never_share_a_source():
    # Argentina's flag and its sunless civil flag both came out nearest the national flag.
    decisions = [r.Decision("ARG-f1.png", r.FOUND, "", "Flag of Argentina.svg", None, 0.5),
                 r.Decision("ARG-f2.png", r.FOUND, "", "Flag of Argentina.svg", None, 3.0),
                 r.Decision("BGR-f1.png", r.FOUND, "", "Flag of Argentina.svg", None, 9.0)]
    got = {d.file: (d.verdict, d.chosen) for d in r.one_file_per_region(decisions)}
    assert got["ARG-f1.png"] == (r.FOUND, "Flag of Argentina.svg")
    assert got["ARG-f2.png"] == (r.NO_URL, "")
    assert got["BGR-f1.png"] == (r.FOUND, "Flag of Argentina.svg")     # another region


# --- the picture comparison -------------------------------------------------------------


def test_the_same_picture_is_near_zero_and_a_different_one_is_far():
    red = Image.new("RGB", (300, 200), (200, 16, 46))
    red2 = Image.new("RGB", (150, 100), (200, 16, 46))
    blue = Image.new("RGB", (300, 200), (0, 56, 168))
    tall = Image.new("RGB", (100, 200), (200, 16, 46))
    assert r.distance(r.thumbnail(red), r.thumbnail(red2)) < 1
    assert r.distance(r.thumbnail(red), r.thumbnail(blue)) > r.MATCH_AT
    assert r.distance(r.thumbnail(red), r.thumbnail(tall)) > r.GAP      # shape counts


# --- writing it -------------------------------------------------------------------------


def table(tmp_path, rows):
    path = tmp_path / "sources.tsv"
    with io.open(path, "w", encoding="utf-8-sig", newline="") as fh:
        fh.write("file\tsource\tlicence\tcredit\tnote\tkeyline\n")
        for row in rows:
            fh.write("\t".join(row) + "\n")
    return path


def read(path):
    from src import assets

    return assets.load_attribution(path.parent)


PAGES = {"Coat of arms of Albania.svg": {"page": "https://commons.wikimedia.org/wiki/File:Coat_of_arms_of_Albania.svg",
                                         "licence": "Public domain", "credit": "Government of Albania"},
         "Flag of Hawaii.svg": {"page": "https://commons.wikimedia.org/wiki/File:Flag_of_Hawaii.svg",
                                "licence": "Public domain", "credit": "Dbenbenn"}}


def test_a_correction_moves_the_url_fills_the_terms_and_records_what_it_replaced(tmp_path):
    path = table(tmp_path, [["ALB-e1.png", "https://en.wikipedia.org/wiki/File:Naval_Ensign_of_Albania.svg",
                             "", "", "", ""]])
    d = r.Decision("ALB-e1.png", r.CORRECTED, "Naval Ensign of Albania.svg",
                   "Coat of arms of Albania.svg", 123.2, 1.0)
    r.apply(path, [d], PAGES, "2026-09-14")
    row = read(path)["ALB-e1.png"]
    assert row["source"] == PAGES["Coat of arms of Albania.svg"]["page"]
    assert row["licence"] == "Public domain" and row["credit"] == "Government of Albania"
    assert "Naval_Ensign_of_Albania.svg" in row["note"]


def test_a_rerun_keeps_the_record_of_the_correction(tmp_path):
    path = table(tmp_path, [["ALB-e1.png", "https://en.wikipedia.org/wiki/File:Naval_Ensign_of_Albania.svg",
                             "", "", "", ""]])
    r.apply(path, [r.Decision("ALB-e1.png", r.CORRECTED, "Naval Ensign of Albania.svg",
                              "Coat of arms of Albania.svg", 123.2, 1.0)], PAGES, "2026-09-14")
    first = read(path)["ALB-e1.png"]["note"]
    r.apply(path, [r.Decision("ALB-e1.png", r.CONFIRMED, "Coat of arms of Albania.svg",
                              "Coat of arms of Albania.svg", 1.0, 1.0)], PAGES, "2026-09-15")
    assert read(path)["ALB-e1.png"]["note"] == first


def test_a_confirmed_file_under_a_broken_url_gets_its_page(tmp_path):
    path = table(tmp_path, [["US-HI-f1.png", "https://en.wikipedia.org/wiki/File:Flag_of_Hawaii.svg-",
                             "", "", "", "no"]])
    r.apply(path, [r.Decision("US-HI-f1.png", r.CONFIRMED, "Flag of Hawaii.svg", "Flag of Hawaii.svg",
                              1.5, 1.5)], PAGES, "2026-09-14")
    assert read(path)["US-HI-f1.png"]["source"] == PAGES["Flag of Hawaii.svg"]["page"]
    assert read(path)["US-HI-f1.png"]["keyline"] == "no"                 # other columns kept


def test_a_licence_a_person_typed_is_never_overwritten(tmp_path):
    path = table(tmp_path, [["ALB-e1.png", "https://commons.wikimedia.org/wiki/File:Coat_of_arms_of_Albania.svg",
                             "CC BY-SA 4.0", "someone", "", ""]])
    r.apply(path, [r.Decision("ALB-e1.png", r.CONFIRMED, "Coat of arms of Albania.svg",
                              "Coat of arms of Albania.svg", 1.0, 1.0)], PAGES, "2026-09-14")
    row = read(path)["ALB-e1.png"]
    assert (row["licence"], row["credit"]) == ("CC BY-SA 4.0", "someone")


def test_an_unverified_row_keeps_its_url_and_says_so(tmp_path):
    path = table(tmp_path, [["WSM-f1.png", "https://en.wikipedia.org/wiki/File:Flag_of_Samoa.svg", "", "",
                             "", "no"]])
    r.apply(path, [r.Decision("WSM-f1.png", r.UNCLEAR, "Flag of Samoa.svg", "", 114.9, 65.1, "Arms.svg")],
            PAGES, "2026-09-14")
    row = read(path)["WSM-f1.png"]
    assert row["source"].endswith("Flag_of_Samoa.svg") and "unverified" in row["note"]


# --- the author of a page whose `Artist` is silent ----------------------------------------


class Pages:
    """A wiki answering `imageinfo`, then the wikitext of the files it named no author for."""

    status_code = 200
    headers = {}

    def __init__(self):
        self.asked = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.asked.append((url, params["prop"], params["titles"]))
        self.payload = {"query": {"pages": [self.page(t, params["prop"]) for t in params["titles"].split("|")]}}
        return self

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload

    @staticmethod
    def page(title, prop):
        if prop == "revisions":
            text = {"File:Arms.svg": "{{COAInformation\n |artist = {{U|Spedona}}\n |source = {{Own}}}}"}
            return {"title": title, "revisions": [{"slots": {"main": {"content": text.get(title, "")}}}]}
        meta = {"File:Arms.svg": {"LicenseShortName": {"value": "CC BY-SA 3.0"}},
                "File:Flag.svg": {"LicenseShortName": {"value": "CC BY-SA 3.0"}, "Attribution": {"value": "Willtron"}},
                "File:Seal.svg": {"LicenseShortName": {"value": "CC0"}, "Artist": {"value": "<b>Ana</b>"}}}
        return {"title": title, "imageinfo": [{"descriptionurl": "https://commons.wikimedia.org/wiki/" + title,
                                               "extmetadata": meta[title]}]}


def test_a_file_page_names_its_author_as_attribution_or_in_its_own_template(monkeypatch):
    monkeypatch.setattr(r.time, "sleep", lambda seconds: None)
    wiki = Pages()
    got = r.file_pages(["Arms.svg", "Flag.svg", "Seal.svg"], wiki)
    assert {name: page["credit"] for name, page in got.items()} == {
        "Arms.svg": "Spedona", "Flag.svg": "Willtron", "Seal.svg": "Ana"}
    # The wikitext is asked for only where neither `Artist` nor `Attribution` answered.
    assert [(prop, titles) for _, prop, titles in wiki.asked] == [
        ("imageinfo", "File:Arms.svg|File:Flag.svg|File:Seal.svg"), ("revisions", "File:Arms.svg")]


# --- the renders the comparison uses ----------------------------------------------------


def test_the_renders_are_asked_of_the_file_server_at_its_pace_and_only_where_it_allows(monkeypatch, tmp_path):
    from src import commons, pace

    class Answer:
        status_code, headers = 200, {}

        def __init__(self, content=b"", data=None):
            self.content, self.data = content, data

        def json(self):
            return self.data

        def raise_for_status(self):
            pass

    server = f"https://{commons.FILE_SERVER}"
    asked, paces = [], []

    class Session:
        def get(self, url, params=None, **kwargs):
            asked.append(url)
            if url.endswith("/robots.txt"):
                return Answer(b"User-agent: *\nDisallow: /barred/\n")
            if url.endswith("/w/api.php"):
                return Answer(data={"query": {"pages": [
                    {"title": "File:A.svg", "imageinfo": [{"thumburl": f"{server}/thumb/A.png"}]},
                    {"title": "File:B.svg", "imageinfo": [{"thumburl": f"{server}/barred/B.png"}]}]}})
            return Answer(b"png")

    class Counted(pace.Pace):
        def ask(self, send, seconds):
            paces.append(seconds)
            return send()

    monkeypatch.setattr(commons, "FILE_PACE", Counted(commons.FILE_SERVER))
    monkeypatch.setattr(r.time, "sleep", lambda seconds: None)
    said = []
    got = r.thumbnails(["A.svg", "B.svg"], tmp_path, Session(), log=said.append)
    assert set(got) == {"A.svg"} and got["A.svg"].read_bytes() == b"png"
    assert f"{server}/barred/B.png" not in asked and any("robots.txt disallows" in s for s in said)
    assert paces == [commons.FILE_PAUSE_SECONDS] * 2, "robots.txt and one render, each at the server's pace"
