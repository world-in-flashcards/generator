"""The Commons category walk: what it follows, what it matches, and every refusal.

A file belongs to a region only by sitting in that region's own Commons category tree, reached
from the region's Wikidata item - never by what its name says. The fixture tree below is shaped
like Basra Governorate's real one (2026-10-05): the governorate's flag beside a campaign flag, an
old flag and photographs, a city subcategory, and the symbol subcategories the walk enters.
"""

from __future__ import annotations

import json

from src import commons


TREE = {
    "Category:Basra Governorate": [
        {"type": "file", "title": "File:Flag of Basra Governorate.svg"},
        {"type": "file", "title": "File:Old Flag of Basra Governorate.svg"},
        {"type": "file", "title": "File:Basra Times Square Shopping centre.jpg"},
        {"type": "file", "title": "File:Flag-map of Basra Governorate.svg"},
        {"type": "file", "title": "File:Seal of Basra Governorate.svg"},
        {"type": "file", "title": "File:Flag and coat of arms of Basra.svg"},
        {"type": "file", "title": "File:Basra dialect in Abu al-Khasib.ogg"},
        {"type": "subcat", "title": "Category:Basra"},
        {"type": "subcat", "title": "Category:Flags of Basra Governorate"},
        {"type": "subcat", "title": "Category:Historical flags of Basra Governorate"},
        {"type": "subcat", "title": "Category:Symbols of Basra Governorate"},
        {"type": "subcat", "title": "Category:Logos of Basra Governorate"},
        {"type": "subcat", "title": "Category:Coats of arms of Basra Governorate on stamps"},
    ],
    # The capital city's category: never entered, so its flag is never this region's candidate.
    "Category:Basra": [
        {"type": "file", "title": "File:Flag of Basra.svg"},
    ],
    "Category:Flags of Basra Governorate": [
        {"type": "file", "title": "File:Basra flag waving.jpg"},
        {"type": "file", "title": "File:Flag of Basra Governorate.svg"},
        {"type": "subcat", "title": "Category:Flags of municipalities of Basra Governorate"},
        {"type": "subcat", "title": "Category:Flag of Basra Governorate"},
        {"type": "subcat", "title": "Category:Flags of Abu al-Khasib"},
    ],
    "Category:Flag of Basra Governorate": [
        {"type": "file", "title": "File:Basra governorate 2010.png"},
    ],
    "Category:Flags of municipalities of Basra Governorate": [
        {"type": "file", "title": "File:Flag of Zubair.svg"},
    ],
    "Category:Flags of Abu al-Khasib": [
        {"type": "file", "title": "File:Flag of Abu al-Khasib.svg"},
    ],
    "Category:Historical flags of Basra Governorate": [
        {"type": "file", "title": "File:Flag of Basra Governorate 1990.svg"},
    ],
    "Category:Symbols of Basra Governorate": [
        {"type": "file", "title": "File:Something of Basra.svg"},
        {"type": "subcat", "title": "Category:Coats of arms of Basra Governorate"},
    ],
    "Category:Coats of arms of Basra Governorate": [
        {"type": "file", "title": "File:Basra governorate device.svg"},
    ],
    "Category:Logos of Basra Governorate": [
        {"type": "file", "title": "File:Logo of the Basra Sheraton.png"},
    ],
}


def members(asked=None):
    def members_of(title):
        if asked is not None:
            asked.append(title)
        return TREE.get(title, [])
    return members_of


def find_all(roles=("flag", "arms")):
    found, skipped = commons.finds_for("IQ-BA", [("Category:Basra Governorate", "P373")],
                                       members(), roles)
    return {(f.role, f.filename): f for f in found}, dict(skipped)


# --- what is followed ------------------------------------------------------------------------


def test_the_walk_enters_only_symbol_categories_below_the_regions_own():
    asked = []
    commons.finds_for("IQ-BA", [("Category:Basra Governorate", "P373")], members(asked))
    assert asked == ["Category:Basra Governorate", "Category:Flags of Basra Governorate",
                     "Category:Symbols of Basra Governorate", "Category:Flag of Basra Governorate",
                     "Category:Coats of arms of Basra Governorate"]


def test_every_category_not_entered_says_why():
    _, skipped = find_all()
    assert skipped["Category:Basra"] == commons.NOT_FOLLOWED_NOT_SYMBOL
    assert skipped["Category:Historical flags of Basra Governorate"] == commons.NOT_FOLLOWED_NOT_CURRENT
    assert (skipped["Category:Flags of municipalities of Basra Governorate"]
            == commons.NOT_FOLLOWED_SUBUNIT)
    # Below `Flags of X`, the next `Flags of Y` is a place inside X: its town's, not X's.
    assert skipped["Category:Flags of Abu al-Khasib"] == commons.NOT_FOLLOWED_COLLECTION
    assert skipped["Category:Logos of Basra Governorate"] == commons.NOT_FOLLOWED_LOGOS
    assert skipped["Category:Coats of arms of Basra Governorate on stamps"] == commons.NOT_FOLLOWED_NOT_PICTURE


def test_the_depth_is_bounded():
    assert commons.follow("Category:Flag of X", commons.CATEGORY_DEPTH + 1, True) == \
        commons.NOT_FOLLOWED_DEPTH
    assert commons.follow("Category:Flag of X", commons.CATEGORY_DEPTH, False) == ""


def test_a_proposals_category_is_not_entered():
    assert commons.follow("Category:Proposals for municipality flags of East Timor 2014", 1,
                          True) == commons.NOT_FOLLOWED_NOT_CURRENT


# --- the matching rule: by category, never by name ---------------------------------------------


def test_files_are_found_in_the_regions_tree_with_their_role():
    found, _ = find_all()
    assert set(found) == {
        ("flag", "Flag of Basra Governorate.svg"),
        ("flag", "Old Flag of Basra Governorate.svg"),
        ("flag", "Flag-map of Basra Governorate.svg"),
        ("arms", "Seal of Basra Governorate.svg"),
        ("flag", "Basra flag waving.jpg"),
        # No role word in the name: the role is the category's (`Flag of ...`, `Coats of arms`).
        ("flag", "Basra governorate 2010.png"),
        ("arms", "Basra governorate device.svg"),
    }


def test_a_file_seen_twice_is_kept_at_its_shallower_depth():
    found, _ = find_all()
    hit = found[("flag", "Flag of Basra Governorate.svg")]
    assert hit.depth == 0 and hit.how == commons.HOW_OWN
    deeper = found[("arms", "Basra governorate device.svg")]
    assert deeper.depth == 2 and deeper.how == commons.HOW_SUB


def test_the_capitals_flag_is_never_found_however_it_is_named():
    # `Flag of Basra.svg` sits in the city's category. A filename match would take it for the
    # governorate; the walk never enters the city's category, so it is never a candidate.
    found, _ = find_all()
    assert not any(name == "Flag of Basra.svg" for _, name in found)
    # Nor is a town's flag in a lower-unit or a nested collecting category.
    assert not any(name in ("Flag of Zubair.svg", "Flag of Abu al-Khasib.svg") for _, name in found)


def test_a_file_named_for_the_region_outside_its_tree_is_not_found():
    tree = {"Category:Wajir County": [{"type": "file", "title": "File:Wajir airstrip.JPG"}]}
    found, _ = commons.finds_for("KE-46", [("Category:Wajir County", "P373")],
                                 lambda title: tree.get(title, []))
    assert found == []


def test_a_file_with_no_role_word_in_a_root_or_symbols_category_is_no_candidate():
    found, _ = find_all()
    assert not any(name in ("Basra Times Square Shopping centre.jpg", "Something of Basra.svg",
                            "Flag and coat of arms of Basra.svg",
                            "Basra dialect in Abu al-Khasib.ogg") for _, name in found)


def test_only_the_wanted_roles_are_kept():
    found, _ = find_all(roles=("arms",))
    assert {role for role, _ in found} == {"arms"}


def test_picture_role_reads_many_languages_and_refuses_both():
    assert commons.picture_role("Wappen Gamprin.svg") == "arms"
    assert commons.picture_role("Bauskas novads COA.svg") == "arms"
    assert commons.picture_role("Escudo de Jutiapa.svg") == "arms"
    assert commons.picture_role("Herb powiatu.svg") == "arms"
    assert commons.picture_role("Bandera de Jutiapa.svg") == "flag"
    assert commons.picture_role("علم إقليم البصرة.jpg") == "flag"
    assert commons.picture_role("Flagstaff Arizona.jpg") == ""
    # Slavic `selo` is a village: Vidin Province's walk entered Novo Selo municipality on it.
    assert commons.picture_role("Novo selo Municipality, Bulgaria") == ""
    assert commons.picture_role("Flag and coat of arms of X.svg") == ""


# --- the checks ------------------------------------------------------------------------------


def judge(finds, **kwargs):
    licences = kwargs.pop("licences", None)
    names = [f.filename for f in finds]
    evidence = commons.WalkEvidence(
        licences=licences if licences is not None else {n: {"licence": "CC0"} for n in names},
        regions={f.code: ["Basra Governorate"] for f in finds}, **kwargs)
    return {r["file"]: r for r in commons.judge_walk(finds, evidence)}


def find(name, role="flag", code="IQ-BA", depth=0):
    return commons.CategoryFind(code, role, name, "Category:Basra Governorate",
                                "Category:Basra Governorate", "P373", depth)


def test_a_clean_file_is_an_offer_with_its_match_written_down():
    row = judge([find("Flag of Basra Governorate.svg")])["Flag of Basra Governorate.svg"]
    assert row["state"] == commons.WALK_OFFER
    assert row["how"] == commons.HOW_OWN and row["via"] == "P373" and row["rivals"] == 1
    assert row["category"] == "Basra Governorate"


def test_every_refusal_state():
    finds = [find("Rejected flag.svg"), find("Flag-map of Basra Governorate.svg"),
             find("Old Flag of Basra Governorate.svg"), find("Flag filed as proposal.svg"),
             find("Basra council logo.svg", "arms"), find("Basra flag waving.jpg"),
             find("Flag shown by the capital.svg"), find("Flag of Iraq.svg"),
             find("Flag of Wasit.svg"), find("Coat of arms of Basra Governorate.svg", "arms"),
             find("Flag of Basra (city).svg"), find("Unlicensed flag.svg")]
    names = [f.filename for f in finds]
    rows = judge(
        finds,
        rejected={("IQ-BA", "flag", "Rejected flag.svg")},
        file_categories={"Flag filed as proposal.svg": ["Proposals for flags of Iraq 2014"]},
        capital_files={"IQ-BA": {"Flag shown by the capital.svg"}},
        capitals={"IQ-BA": ["Basra"]},
        national={"IRQ": {"Flag of Iraq.svg"}},
        used={"Flag of Wasit.svg": "IQ-WA", "Coat of arms of Basra Governorate.svg": "IQ-BA"},
        licences={n: ({} if n == "Unlicensed flag.svg" else {"licence": "CC0"}) for n in names})
    states = {name: rows[name]["state"] for name in names}
    assert states == {
        "Rejected flag.svg": commons.WALK_REJECTED,
        "Flag-map of Basra Governorate.svg": commons.WALK_NOT_PICTURE,
        "Old Flag of Basra Governorate.svg": commons.WALK_NOT_CURRENT,
        "Flag filed as proposal.svg": commons.WALK_NOT_CURRENT,
        "Basra council logo.svg": commons.WALK_LOGO,
        "Basra flag waving.jpg": commons.WALK_PHOTO,
        "Flag shown by the capital.svg": commons.WALK_CAPITAL,
        "Flag of Iraq.svg": commons.WALK_NATIONAL,
        "Flag of Wasit.svg": commons.WALK_DUPLICATE,
        "Coat of arms of Basra Governorate.svg": commons.WALK_OWN_CARD,
        "Flag of Basra (city).svg": commons.WALK_LOOK,
        "Unlicensed flag.svg": commons.WALK_NO_LICENCE,
    }


def test_rulings_and_questions_come_last_and_a_choice_lifts_a_look():
    finds = [find("Flag of Basra Governorate.svg"), find("Basra council logo.svg", "arms")]
    rows = judge(finds, ruled={("IQ-BA", "flag")},
                 chosen={("IQ-BA", "arms"): "Basra council logo.svg"})
    assert rows["Flag of Basra Governorate.svg"]["state"] == commons.WALK_RULED
    assert rows["Basra council logo.svg"]["state"] == commons.WALK_OFFER
    rows = judge([find("Flag of Basra Governorate.svg")], asked={("IQ-BA", "flag"): "flag1"})
    assert rows["Flag of Basra Governorate.svg"]["state"] == commons.WALK_ASKED


def test_a_placeholder_is_its_own_state_in_the_walk_too():
    rows = judge([find("Flag of None.svg"), find("Flag of Basra Governorate.svg")],
                 chosen={("IQ-BA", "flag"): "Flag of None.svg"})
    assert rows["Flag of None.svg"]["state"] == commons.WALK_PLACEHOLDER
    assert rows["Flag of Basra Governorate.svg"]["state"] == commons.WALK_OFFER


def test_a_rejection_outranks_a_choice():
    rows = judge([find("Flag of Basra Governorate.svg")],
                 rejected={("IQ-BA", "flag", "Flag of Basra Governorate.svg")},
                 chosen={("IQ-BA", "flag"): "Flag of Basra Governorate.svg"})
    assert rows["Flag of Basra Governorate.svg"]["state"] == commons.WALK_REJECTED


def test_a_named_region_shows_its_own_card_and_a_filled_role():
    finds = [find("Flag of Basra Governorate.svg"), find("Another flag of Basra.svg")]
    rows = judge(finds, on_card={("IQ-BA", "flag"): "Flag of Basra Governorate.svg"},
                 filled={"IQ-BA": {"flag"}})
    assert rows["Flag of Basra Governorate.svg"]["state"] == commons.WALK_ON_ITS_CARD
    assert rows["Another flag of Basra.svg"]["state"] == commons.WALK_FILLED


def test_a_file_offered_to_two_regions_is_nobodys_and_rivals_are_counted():
    finds = [find("Shared flag.svg"), find("Shared flag.svg", code="IQ-MU"),
             find("Flag A of Basra.svg"), find("Flag B of Basra.svg")]
    rows = commons.judge_walk(finds, commons.WalkEvidence(
        licences={f.filename: {"licence": "CC0"} for f in finds}))
    shared = [r for r in rows if r["file"] == "Shared flag.svg"]
    assert {r["state"] for r in shared} == {commons.WALK_DUPLICATE}
    standing = [r for r in rows if r["code"] == "IQ-BA" and r["state"] == commons.WALK_OFFER]
    assert len(standing) == 2 and {r["rivals"] for r in standing} == {2}


def _png(path, colour):
    from PIL import Image

    Image.new("RGB", (60, 40), colour).save(path)
    return path


def test_the_picture_checks_refuse_the_national_flag_and_the_other_roles_picture(tmp_path):
    finds = [find("Copy of the national flag.png"), find("Copy of its own emblem.png", "arms"),
             find("A real flag.png", code="IQ-MU")]
    rows = commons.judge_walk(finds, commons.WalkEvidence(
        licences={f.filename: {"licence": "CC0"} for f in finds}))
    files = {"Copy of the national flag.png": _png(tmp_path / "a.png", (200, 0, 0)),
             "Copy of its own emblem.png": _png(tmp_path / "b.png", (0, 0, 200)),
             "A real flag.png": _png(tmp_path / "c.png", (0, 200, 0))}
    national = _png(tmp_path / "IRQ-f1.png", (200, 0, 0))
    its_flag = _png(tmp_path / "IQ-BA-f1.png", (0, 0, 200))
    rows = commons.refuse_walk_pictures(
        rows, lambda row: files[row["file"]],
        lambda country, role: national if role == "flag" else None,
        lambda code, role: [its_flag] if code == "IQ-BA" else [])
    states = {r["file"]: r["state"] for r in rows}
    assert states == {"Copy of the national flag.png": commons.WALK_NATIONAL,
                      "Copy of its own emblem.png": commons.WALK_OWN_CARD,
                      "A real flag.png": commons.WALK_OFFER}


# --- resumability and the network shapes --------------------------------------------------------


def test_the_cache_survives_a_restart_and_a_line_cut_off(tmp_path):
    path = tmp_path / "walk.jsonl"
    cache = commons.WalkCache(path)
    cache.put("members", "Category:A", [{"type": "file", "title": "File:Flag of A.svg"}])
    cache.put("item", "Q1", [["Category:A", "P373"]])
    with open(path, "a", encoding="utf-8") as handle:
        handle.write('{"kind": "members", "key": "Category:B", "val')      # an interrupted write
    again = commons.WalkCache(path)
    assert again.has("members", "Category:A") and again.has("item", "Q1")
    assert not again.has("members", "Category:B")
    assert again.get("item", "Q1") == [["Category:A", "P373"]]


class Response:
    def __init__(self, payload):
        self.payload, self.status_code, self.headers = payload, 200, {}

    def json(self):
        return self.payload

    def raise_for_status(self):
        pass


class Session:
    def __init__(self, payloads):
        self.payloads, self.calls = list(payloads), []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append(dict(params or {}))
        return Response(self.payloads.pop(0))


def test_category_members_follows_every_page(monkeypatch):
    monkeypatch.setattr(commons.time, "sleep", lambda s: None)
    session = Session([
        {"query": {"categorymembers": [{"type": "file", "title": "File:A.svg"}]},
         "continue": {"cmcontinue": "next"}},
        {"query": {"categorymembers": [{"type": "subcat", "title": "Category:Flags of A"}]}},
    ])
    got = commons.category_members("Category:A", session)
    assert got == [{"type": "file", "title": "File:A.svg"},
                   {"type": "subcat", "title": "Category:Flags of A"}]
    assert session.calls[1]["cmcontinue"] == "next"


def test_item_categories_prefers_p373_and_ignores_a_gallery(monkeypatch):
    monkeypatch.setattr(commons.time, "sleep", lambda s: None)
    entity = "http://www.wikidata.org/entity/"
    session = Session([{"results": {"bindings": [
        {"item": {"value": entity + "Q1"}, "cat": {"value": "Basra Governorate"},
         "link": {"value": "Category:Basra Governorate"}},
        {"item": {"value": entity + "Q2"}, "link": {"value": "Category:Utirik"}},
        {"item": {"value": entity + "Q3"}, "link": {"value": "Aruba"}},
    ]}}])
    got = commons.item_categories(["Q1", "Q2", "Q3", "Q4"], session)
    assert got == {"Q1": [["Category:Basra Governorate", "P373"]],
                   "Q2": [["Category:Utirik", "sitelink"]], "Q3": [], "Q4": []}


def test_the_offers_list_merges_by_region(tmp_path):
    row = {name: "" for name in commons.CATEGORY_OFFER_COLUMNS}
    first = [dict(row, code="IQ-BA", role="flag", file="A.svg", state="offer"),
             dict(row, code="IQ-MU", role="flag", file="B.svg", state="offer")]
    commons.write_category_offers(first, tmp_path)
    commons.write_category_offers([dict(row, code="IQ-BA", role="arms", file="C.svg",
                                        state="offer")], tmp_path, codes=["IQ-BA"])
    got = {(r["code"], r["file"]) for r in commons.read_category_offers(
        tmp_path / commons.CATEGORY_OFFERS_FILE)}
    assert got == {("IQ-BA", "C.svg"), ("IQ-MU", "B.svg")}
