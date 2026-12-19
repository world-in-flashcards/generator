"""Heraldry of the World one level down: the second-level units' lists and pages.

No test reaches the network: the wiki's API and robots.txt are the small fakes of ``test_hotw``, and any other
attempt to open a connection fails the test. The plan, the store, the joins and the sizing are the real code over
files in a temporary directory.
"""
from __future__ import annotations

import hashlib
import socket
from pathlib import Path

import pytest

from src import fotw, hotw, planned
from tests.test_hotw import MISSING, Resp, _args, api_list, api_page, net


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Every connection the fakes do not answer fails the test."""
    def refuse(*args, **kwargs):
        pytest.fail("a test tried to reach the network")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    import requests

    monkeypatch.setattr(requests.Session, "request", refuse)


# A country page whose own text offers its regions; each region page's own text offers its provinces, as a
# heading's links or as a category linked by name. A membership category (`[[Category:Abruzzo]]`) holds every
# page under the region and is never read; nor is a list whose label carries no noun of the deck's levels.
ITALY_TEXT = """'''ITALY'''
==Administrative division==
Italy is divided into regions and provinces.
==Heraldry==
* [[:Category:Italian Regions|Arms of Regions]]
* [[:Category:Italian Towns|Arms of towns]]
{{it}}
[[Category:Italy]]
"""
ABRUZZO_TEXT = """'''ABRUZZO'''
[[File:abruzzo.jpg|center|Arms of {{PAGENAME}}]]
==Provinces==
* [[L'Aquila (province)]]
* [[Chieti (province)]]
==Municipalities==
* [[Pescara]]
[[Category:Italian Regions]]
[[Category:Abruzzo]]
"""
LAZIO_TEXT = """'''LAZIO'''
The region's provinces: [[:Category:Provinces of Lazio|Provinces]].
[[Category:Italian Regions]]
[[Category:Lazio]]
"""
AOSTA_TEXT = """'''VALLE D'AOSTA'''
==Provinces==
* [[Aosta (town)]]
[[Category:Italian Regions]]
"""
ROUTES = {
    "Italy": Resp(200, api_page("Italy", 1, 11, "<p>Italy.</p>", ["Contact", "Abruzzo"], ITALY_TEXT)),
    "Category:Italian Regions": Resp(200, api_list("Category:Italian Regions", 2, ["Abruzzo", "Lazio", "Valle d'Aosta"])),
    "Abruzzo": Resp(200, api_page("Abruzzo", 3, 13, "<p>Abruzzo.</p>", ["Contact"], ABRUZZO_TEXT)),
    "Lazio": Resp(200, api_page("Lazio", 4, 14, "<p>Lazio.</p>", ["Contact"], LAZIO_TEXT)),
    "Valle d'Aosta": Resp(200, api_page("Valle d'Aosta", 5, 15, "<p>Aosta.</p>", [], AOSTA_TEXT)),
    "Category:Provinces of Lazio": Resp(200, api_list("Category:Provinces of Lazio", 6,
                                                      ["Roma (province)", "Frosinone (province)"])),
    "L'Aquila (province)": Resp(200, api_page("L'Aquila (province)", 7, 17, "<p>Arms. ISO 3166-2: IT-AQ.</p>")),
    "Chieti (province)": Resp(200, api_page("Chieti (province)", 8, 18, "<p>Arms of Chieti.</p>")),
    "Roma (province)": Resp(200, api_page("Roma (province)", 9, 19, "<p>Arms of Rome's province.</p>")),
    "Frosinone (province)": Resp(200, api_page("Frosinone (province)", 10, 20, "<p>Arms of Frosinone.</p>")),
}
FIRST = ["IT-65", "IT-62", "IT-23"]                    # Abruzzo, Lazio, Valle d'Aosta
SECOND = {"IT-AQ": "IT-65", "IT-CH": "IT-65", "IT-RM": "IT-62", "IT-FR": "IT-62"}
TIERS = {"ITA": [(frozenset({"region"}), 3), (frozenset({"province"}), 4)]}
# The country's page, Abruzzo's and Valle d'Aosta's are named by their own Wikipedia pages, as is Rome's province.
WIKI = {"Italy": {"ITA"}, "Abruzzo": {"IT-65"}, "Valle d'Aosta": {"IT-23"}, "Roma (province)": {"IT-RM"}}
PROVINCES = ["L'Aquila (province)", "Chieti (province)", "Roma (province)", "Frosinone (province)"]


def italy() -> fotw.Regions:
    r = fotw.Regions()
    r.by_country["ITA"] = FIRST + list(SECOND)
    r.iso_to_code = {c: c for c in r.by_country["ITA"]}
    r.second, r.second_parent = set(SECOND), dict(SECOND)
    # Each card's name is the very title of a page: a title is still no join.
    r.names = {"IT-CH": "Chieti (province)", "IT-FR": "Frosinone (province)", "IT-65": "Abruzzo"}
    return r


def plan_of(n, root: Path):
    below: dict = {}
    plan, missing, capped = hotw.discover(n, hotw.Store.open(root), ["ITA"], italy(), WIKI, {}, tiers=TIERS,
                                          below=below)
    return plan, below, capped


@pytest.fixture
def italy_store(tmp_path, monkeypatch):
    """A store's folder whose joins are the ones above."""
    monkeypatch.setattr(hotw, "joins", lambda args, store, log=None: (italy(), WIKI, {}))
    monkeypatch.setattr(hotw, "load_tiers", lambda regions, notes_path=None: TIERS)
    monkeypatch.setattr(hotw, "planned_units", lambda countries=None: [], raising=False)
    fotw.write_rows(tmp_path / hotw.WIKI_IDS, hotw.WIKI_ID_COLUMNS, [])
    return tmp_path


# ---------------------------------------------------------------------------- the planner, one level down

def test_a_label_matches_a_levels_noun_whatever_its_diacritics():
    tiers = [(frozenset({"region"}), 12), (frozenset({"prefecture", "province"}), 75)]
    assert hotw.list_tier("Préfectures of Morocco Préfectures", tiers) == [75]
    assert hotw.list_levels("Préfectures of Morocco Préfectures", tiers) == [2]
    assert hotw.list_levels("Wilayas of Morocco Wilayas", tiers) == []
    assert hotw.list_levels("Former provinces of the Philippines", tiers) == []


def test_the_planner_goes_one_level_down_from_each_first_level_page_it_holds(tmp_path):
    n, http, _ = net(ROUTES)
    n.check_robots()
    plan, below, capped = plan_of(n, tmp_path)
    assert not capped
    # The region pages are not held yet: the level below waits for them, and nothing of it is asked for. Valle
    # d'Aosta's card holds no second-level card, so its page is not waited for.
    assert below["ITA"].unread == ["Abruzzo", "Lazio"] and below["ITA"].parents == []
    assert below["ITA"].pages == ["Roma (province)"]       # named by its own Wikipedia page, held or not
    store = hotw.Store.open(tmp_path)
    for region in ("Abruzzo", "Lazio", "Valle d'Aosta"):
        hotw.fetch_title(n, store, region, "ITA", hotw.SUBDIVISION)
    hotw.remap(store, italy(), WIKI, {})
    asked = len(http.asked)
    plan, below, capped = plan_of(n, tmp_path)
    got = {(c.page, c.kind, c.found_on, c.decision) for c in plan}
    assert ("Category:Provinces of Lazio", hotw.SUBDIVISION_INDEX, "Lazio", fotw.FETCH) in got
    assert {(c.page, c.found_on) for c in plan if c.page in PROVINCES} == {
        ("L'Aquila (province)", "Abruzzo"), ("Chieti (province)", "Abruzzo"),
        ("Roma (province)", hotw.FOUND_BY_WIKIPEDIA), ("Frosinone (province)", "Category:Provinces of Lazio")}
    b = below["ITA"]
    assert b.parents == ["Abruzzo", "Lazio"] and b.unread == [] and b.lists == ["Category:Provinces of Lazio"]
    assert sorted(b.pages) == sorted(PROVINCES) and b.over == []
    # One request: Lazio's list of provinces. No membership category, no municipality list, nothing of Valle
    # d'Aosta, whose card holds no second-level card.
    assert len(http.asked) == asked + 1 and "Provinces_of_Lazio" in http.asked[-1].replace("+", "_").replace("%20", "_")
    titles = {c.page for c in plan}
    assert not titles & {"Pescara", "Aosta (town)", "Category:Abruzzo", "Category:Lazio", "Category:Italian Towns"}


def test_a_first_level_pages_list_is_judged_by_the_second_level_cards_in_that_unit(tmp_path):
    crowded = [f"Comune {i}" for i in range(12)] + ["Roma (province)"]
    routes = {**ROUTES, "Category:Provinces of Lazio": Resp(200, api_list("Category:Provinces of Lazio", 6, crowded))}
    n, _, _ = net(routes)
    n.check_robots()
    store = hotw.Store.open(tmp_path)
    for region in ("Abruzzo", "Lazio"):
        hotw.fetch_title(n, store, region, "ITA", hotw.SUBDIVISION)
    hotw.remap(store, italy(), {**WIKI, "Lazio": {"IT-62"}}, {})
    below: dict = {}
    plan, _, _ = hotw.discover(n, hotw.Store.open(tmp_path), ["ITA"], italy(), {**WIKI, "Lazio": {"IT-62"}}, {},
                               tiers=TIERS, below=below)
    decisions = {c.page: c.decision for c in plan}
    # Lazio holds two provinces: a list of 13 is longer than 2 and five more, so only the page a code join names.
    assert decisions["Roma (province)"] == fotw.FETCH and decisions["Comune 0"] == fotw.OVER_CAP
    assert len(below["ITA"].over) == 12


def test_a_page_of_the_second_level_is_joined_by_a_code_never_by_its_title(italy_store):
    root = italy_store
    n, http, _ = net(ROUTES)
    assert hotw.run(_args(root, fetch=True, countries=["ITA"]), lambda m: None, n) == 0
    store = hotw.Store.open(root)
    rows = {t: (store.rows[t]["iso3"], store.rows[t]["kind"], store.rows[t]["codes"], store.rows[t]["mapped_by"])
            for t in PROVINCES}
    assert rows["L'Aquila (province)"] == ("ITA", hotw.SUBDIVISION, "IT-AQ", hotw.BY_ISO)
    assert rows["Roma (province)"] == ("ITA", hotw.SUBDIVISION, "IT-RM", hotw.BY_WIKIPEDIA)
    # Each is a card's name exactly, and no code join names it: filed under Italy, joined to nothing.
    assert rows["Chieti (province)"] == ("ITA", hotw.SUBDIVISION, "", hotw.BY_NONE)
    assert rows["Frosinone (province)"] == ("ITA", hotw.SUBDIVISION, "", hotw.BY_NONE)
    assert {r["code"] for r in fotw.read_rows(root / hotw.UNMAPPED)} >= {"IT-CH", "IT-FR"}
    # A page that is a card's name and on no list is never asked for.
    assert not any("Pescara" in u or "Aosta_(town)" in u for u in http.asked)


# ---------------------------------------------------------------------------- the fetch: both levels, capped

def test_one_fetch_takes_the_first_level_then_the_level_below_it_and_a_cap_resumes(italy_store):
    root = italy_store
    said = []
    # robots.txt, Italy, its regions' list, Abruzzo and Lazio: the cap falls before Valle d'Aosta.
    n, http, _ = net(ROUTES, cap=5, log=said.append)
    assert hotw.run(_args(root, fetch=True, countries=["ITA"]), said.append, n) == 0
    assert len(http.asked) == 5 and any("the cap of 5 requests is spent" in m for m in said)
    plan_rows = {r["page"] for r in fotw.read_rows(root / hotw.PLAN)}
    assert "Category:Provinces of Lazio" not in plan_rows             # the level below is read once its page is held
    n, http, _ = net(ROUTES, cap=100, log=said.append)
    assert hotw.run(_args(root, fetch=True, countries=["ITA"]), said.append, n) == 0
    store = hotw.Store.open(root)
    assert all(store.held(t) for t in PROVINCES + ["Category:Provinces of Lazio"])
    # The second run asked only for what waited: robots.txt, Lazio's list, Valle d'Aosta, Rome's province (named by
    # its own Wikipedia page) and the three provinces the region pages give.
    assert len(http.asked) == 7
    plan_rows = {r["page"]: r for r in fotw.read_rows(root / hotw.PLAN)}
    assert plan_rows["Category:Provinces of Lazio"]["found_on"] == "Lazio"
    index = (root / hotw.INDEX).read_bytes()
    n, http, _ = net(ROUTES, cap=100)
    assert hotw.run(_args(root, fetch=True, countries=["ITA"]), said.append, n) == 0
    assert http.asked == [hotw.ROBOTS] and (root / hotw.INDEX).read_bytes() == index   # a rerun asks for nothing


def test_one_fetch_reads_a_first_level_page_it_has_just_stored(italy_store):
    root = italy_store
    n, http, _ = net(ROUTES, cap=100)
    assert hotw.run(_args(root, fetch=True, countries=["ITA"]), lambda m: None, n) == 0
    store = hotw.Store.open(root)
    assert all(store.held(t) for t in PROVINCES)
    asked = [u for u in http.asked if u != hotw.ROBOTS]
    assert len(asked) == len(set(asked)) == 10                       # each page and list once, in one command


def test_a_level_run_asks_only_for_its_level_and_the_plan_keeps_both(italy_store):
    root = italy_store
    store = hotw.Store.open(root)
    n, http, _ = net(ROUTES)
    n.check_robots()
    hotw.fetch_title(n, store, "Italy", "ITA", hotw.COUNTRY)
    hotw.fetch_list(n, store, "Category:Italian Regions", "ITA")
    hotw.fetch_title(n, store, "Lazio", "ITA", hotw.SUBDIVISION)
    # Level 2: Lazio's list and its provinces, and Rome's; not Abruzzo's or Valle d'Aosta's page, the first level.
    n, http, _ = net(ROUTES, cap=100)
    assert hotw.run(_args(root, fetch=True, countries=["ITA"], level=2), lambda m: None, n) == 0
    store = hotw.Store.open(root)
    assert store.held("Frosinone (province)") and store.held("Roma (province)")
    assert not store.held("Abruzzo") and not store.held("L'Aquila (province)")
    assert not any("Abruzzo" in u for u in http.asked)
    # Level 1: the region pages only; the rows of the level below stay in the plan, and nothing of it is asked.
    rows = len(fotw.read_rows(root / hotw.PLAN))
    n, http, _ = net(ROUTES, cap=100)
    assert hotw.run(_args(root, fetch=True, countries=["ITA"], level=1), lambda m: None, n) == 0
    store = hotw.Store.open(root)
    assert store.held("Abruzzo") and not store.held("L'Aquila (province)")
    assert not any("Aquila" in u for u in http.asked)
    assert len(fotw.read_rows(root / hotw.PLAN)) >= rows
    assert {r["page"] for r in fotw.read_rows(root / hotw.PLAN)} >= {"Frosinone (province)", "Roma (province)"}


def test_a_bot_check_one_level_down_stops_the_run_at_once(italy_store):
    root = italy_store
    challenge = Resp(503, b"<html><title>POW</title>proof-of-work</html>", "text/html")
    n, http, _ = net({**ROUTES, "Category:Provinces of Lazio": challenge}, cap=100)
    assert hotw.run(_args(root, fetch=True, countries=["ITA"]), lambda m: None, n) == 5
    assert "Provinces_of_Lazio" in http.asked[-1].replace("+", "_").replace("%20", "_")


# ---------------------------------------------------------------------------- the sizing, offline

def _hashes(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def test_the_sizing_asks_nothing_writes_nothing_and_counts_what_waits(italy_store, monkeypatch, capsys):
    root = italy_store
    store = hotw.Store.open(root)
    n, _, _ = net(ROUTES)
    n.check_robots()
    for title in ("Italy", "Abruzzo", "L'Aquila (province)"):
        hotw.fetch_title(n, store, title, "ITA", hotw.COUNTRY if title == "Italy" else hotw.SUBDIVISION)
    hotw.fetch_list(n, store, "Category:Italian Regions", "ITA")
    plan, _, _ = plan_of(fotw.Offline(lambda m: None), root)
    fotw.write_plan(root, plan, replan=True)
    hotw.remap(hotw.Store.open(root), italy(), WIKI, {})
    unit = planned.Unit("", "GRC", "Achaea", "Q209487", "", "why")
    fotw.write_rows(root / hotw.PLANNED_TITLES, hotw.PLANNED_TITLE_COLUMNS,
                    [{"page": "Achaea", "key": "Q209487", "country": "GRC", "item": "Q209487"}])
    monkeypatch.setattr(hotw, "planned_units", lambda countries=None: [unit])
    before = _hashes(root)
    got = hotw.size_second_level(hotw.Store.open(root), italy(), WIKI, {}, [], [unit], 15.0, tiers=TIERS)
    assert _hashes(root) == before                                   # nothing written, not even a lock
    ita, grc = got["countries"]["ITA"], got["countries"]["GRC"]
    assert (ita["cards"], ita["cards_with_a_page"], ita["planned"]) == (4, 1, 0)       # L'Aquila, by its ISO code
    assert ita["parents_read"] == 1 and ita["parents_unread"] == ["Lazio"]
    assert sorted(ita["pages"]) == ["Chieti (province)", "L'Aquila (province)", "Roma (province)"]
    assert ita["pages_held"] == 1 and ita["pages_to_fetch"] == 2
    # Two pages known to wait, and at most the level's allowance (4 cards and five more) from the unread page,
    # which is itself a request and may offer a list.
    assert ita["pages_bound"] == 2 + hotw.list_allowance(4) == 11
    assert ita["requests"] == 2 + 11 + ita["pictures"]
    assert (grc["planned"], grc["planned_cited"], grc["planned_cited_held"], grc["country_page"]) == (1, 1, 0, "")
    assert grc["pages_to_fetch"] == 1
    assert got["requests"] == ita["requests"] + grc["requests"] + 1 and got["hours"] == got["requests"] * 15 / 3600
    # The command: the same figures, printed; still nothing written and no request.
    monkeypatch.setattr(hotw.Net, "_request", lambda *a, **k: pytest.fail("the sizing made a request"))
    assert hotw.main(["--plan", "--offline", "--level", "2", "--pause", "15", "--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert "ITA: 4 second-level cards (1 with a joined page)" in out and "first-level page not yet held: Lazio" in out
    assert f"In all at most {got['requests']} requests" in out and _hashes(root) == before


def test_level_goes_with_a_plan_or_a_fetch(tmp_path):
    for argv in (["--remap", "--level", "2"], ["--plan", "--offline", "--level", "1"]):
        with pytest.raises(SystemExit):
            hotw.main([*argv, "--root", str(tmp_path)])
    assert not any(tmp_path.iterdir())
