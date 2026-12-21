"""Planned second-level units (`src/planned.py`, `second_level_planned.tsv`): listed ahead of their cards so that
their sources can be fetched in advance (ruled 2026-12-10 by Jens Nordmark (@nordmarj)). A planned unit is no
card; each store files it under its key and the card it becomes finds what was fetched. No test asks the network."""

import json
from pathlib import Path

import pytest

from src import commons, commonsdepicts, fotw, hotw, keys, planned, pronunciation, secondlevel
from src import wikipedia as wp
from src.planned import Unit

HEADER = "code\tcountry\tname\titem\tparent\t#why"
WHY = "name and item: a dataset row. A planned unit."
CODED = Unit("IT-AL", "ITA", "Alessandria", "Q15097", "IT-21", WHY)
BY_ITEM = Unit("", "NPL", "Dang", "Q28066", "NP-P5", WHY)


def _table(tmp_path, units=(CODED, BY_ITEM)):
    path = tmp_path / planned.TABLE
    path.write_text(planned.render(units), encoding="utf-8", newline="")
    return path


# --- the table ---------------------------------------------------------------------------------------------------------

def test_a_unit_is_identified_by_its_code_else_by_its_item(tmp_path):
    units = planned.load(_table(tmp_path))
    assert [u.key for u in units] == ["IT-AL", "Q28066"]
    assert planned.country_of(units) == {"IT-AL": "ITA", "Q28066": "NPL"}


@pytest.mark.parametrize("row, message", [
    ("IT_AL\tITA\tAlessandria\tQ15097\tIT-21\tx", "not an ISO 3166-2 code"),
    ("IT-AL\tIT\tAlessandria\tQ15097\tIT-21\tx", "not an alpha-3 code"),
    ("IT-AL\tITA\tAlessandria\t15097\tIT-21\tx", "not a Wikidata item"),
    ("\tITA\tAlessandria\t\tIT-21\tx", "neither a code nor an item"),
    ("IT-AL\tITA\t\tQ15097\tIT-21\tx", "no name"),
    ("IT-AL\tITA\tAlessandria\tQ15097\tPiedmont\tx", "not a first-level card code"),
    ("IT-AL\tITA\tAlessandria\tQ15097\tFR-ARA\tx", "another country"),
    ("IT-AL\tITA\tAlessandria\tQ15097\tIT-AL\tx", "its own parent"),
    ("IT-AL\tITA\tAlessandria\tQ15097\tIT-21\t", "no #why"),
    ("IT-AL\tITA\tAlessandria\tQ15097\tIT-21\tx\nIT-AL\tITA\tAsti\tQ15089\tIT-21\tx", "IT-AL is listed twice"),
    ("IT-AL\tITA\tAlessandria\tQ15097\tIT-21\tx\nIT-AT\tITA\tAsti\tQ15097\tIT-21\tx", "Q15097 is listed twice"),
])
def test_a_malformed_row_is_refused(row, message):
    with pytest.raises(planned.PlannedTableError, match=message):
        planned.parse(f"{HEADER}\n{row}\n")


def test_a_missing_table_or_other_columns_are_errors(tmp_path):
    with pytest.raises(planned.PlannedTableError, match="missing"):
        planned.load(tmp_path / planned.TABLE)
    with pytest.raises(planned.PlannedTableError, match="columns"):
        planned.parse("code\tcountry\tname\titem\t#why\n")


def test_the_table_round_trips_and_is_ordered_by_country_code_then_item():
    units = [BY_ITEM, Unit("", "ITA", "Bari", "Q18241854", "IT-75", WHY), CODED]
    assert [u.key for u in planned.ordered(units)] == ["IT-AL", "Q18241854", "Q28066"]
    assert planned.parse(planned.render(units)) == units


def test_a_unit_that_is_a_card_by_now_no_longer_waits_and_one_without_an_item_is_not_fetched(tmp_path, monkeypatch):
    no_item = Unit("SN-XX", "SEN", "Somewhere", "", "", WHY)
    assert planned.waiting([CODED, BY_ITEM], cards={"IT-AL"}) == [BY_ITEM]
    assert planned.fetchable([CODED, no_item]) == ([CODED], [no_item])
    assert [u.key for u in planned.select([CODED, BY_ITEM], ["NPL"])] == ["Q28066"]
    assert [u.key for u in planned.select([CODED, BY_ITEM], ["Q15097"])] == ["IT-AL"]
    said = []
    path = _table(tmp_path, [CODED, no_item])
    monkeypatch.setattr(planned, "card_codes", lambda: set())         # Alessandria is a card by now in the tables
    assert planned.units_for(path, None, log=said.append) == [CODED]
    assert "1 of 2 units name no Wikidata item" in said[0]


def test_a_card_finds_the_key_its_unit_was_stored_under():
    units = [CODED, BY_ITEM]
    assert planned.key_for(units, code="IT-AL", item="Q15097") == "IT-AL"
    assert planned.key_for(units, code="NP-DAN", item="Q28066") == "Q28066"     # keyed by item until the key is ruled
    assert planned.key_for(units, code="NP-XYZ", item="Q1") is None
    rows = [{"code": "Q28066", "fotw_id": "np-dang"}, {"code": "IT-AL", "fotw_id": "it-al"}]
    assert planned.rekeyed(rows, {"Q28066": "NP-DAN"}) == [{"code": "NP-DAN", "fotw_id": "np-dang"}]


# --- a planned unit is no card -----------------------------------------------------------------------------------------

def _tables(tmp_path, monkeypatch):
    """A tables root holding one card of each kind and a planned table whose units have codes of their own."""
    root = tmp_path / "tables"
    root.mkdir()
    (root / "regions.tsv").write_text("code\tplaceEng\nITA\tItaly\nIT-21\tPiedmont\n", encoding="utf-8")
    (root / secondlevel.TABLE).write_text(
        "code\tcountry\tdataset\tlevel\tunit\tparent\tcategory\tlon\tlat\t#why\n"
        "IT-TO\tITA\tgadm\t2\tITA.13.8_1\tIT-21\tmetropolitan city\t7.7\t45.1\tjoined on geometry\n", encoding="utf-8")
    (root / "defunct.tsv").write_text("code\n", encoding="utf-8")
    _table(root, [CODED, Unit("IT-AT", "ITA", "Asti", "Q15089", "IT-21", WHY)])
    monkeypatch.setenv("WIF_TABLES", str(root))
    secondlevel.units.cache_clear()
    return root


@pytest.fixture
def tables(tmp_path, monkeypatch):
    yield _tables(tmp_path, monkeypatch)
    secondlevel.units.cache_clear()


def test_the_second_level_cards_are_the_units_table_alone(tables):
    assert set(secondlevel.units()) == {"IT-TO"}
    assert not secondlevel.is_unit("IT-AL")
    assert [u.code for u in secondlevel.of_country("ITA")] == ["IT-TO"]


def test_minting_reads_no_planned_row(tables, monkeypatch):
    for name, file in (("NOTES_FILE", "regions.tsv"), ("SECOND_LEVEL_FILE", secondlevel.TABLE), ("DEFUNCT_FILE", "defunct.tsv")):
        monkeypatch.setattr(keys, name, tables / file)
    cards = keys.card_tables()
    assert set(cards) == {"ITA", "IT-21", "IT-TO"}
    assert {e.code for e in keys.mint([], cards)} == {"ITA", "IT-21", "IT-TO"}


def test_a_world_run_and_a_build_hold_no_planned_unit(tables):
    from src import cli, lakesurvey
    from src.codes import Level, RegionCode

    class Store:
        no_subdivisions: set = set()
        defunct: dict = {}

        def alpha2_to_alpha3(self):
            return {"IT": "ITA"}

        def level0_codes(self):
            return ["ITA"]

        def adm1_codes(self, iso3, source):
            return [RegionCode(value="IT-21", level=Level.ADM1, country="ITA")]

    class Config:
        def subdivision_source(self, iso3):
            return "gadm"

    assert [c.value for c in lakesurvey.world_codes(Store(), Config())] == ["ITA", "IT-21", "IT-TO"]
    assert cli._asset_codes(None, [], ["ITA", "IT-21"]) == ["IT-21", "IT-TO", "ITA"]
    assert wp.parent_cards() == {"IT-TO": "IT-21"}


def test_only_the_planned_module_reads_the_planned_table():
    """The source tools reach the table through `planned.units_for`; no module names its file to read it."""
    src = Path(planned.__file__).parent
    naming = {p.name for p in src.glob("*.py") if planned.TABLE in p.read_text(encoding="utf-8")}
    assert naming == {"planned.py", "wikipedia.py", "pronunciation.py", "commonsdepicts.py", "fotw.py", "hotw.py"}
    for name in naming - {"planned.py"}:
        text = (src / name).read_text(encoding="utf-8")
        assert "tables(" + repr(planned.TABLE) not in text and f'/ "{planned.TABLE}"' not in text
        assert "planned.units_for(" in text


# --- listing units from the datasets on disk ---------------------------------------------------------------------------

COUNTIES = [{"id": "c1", "item": "Q15097", "name": "Alessandria", "region": "IT-21"},
            {"id": "c2", "item": "Q18288162", "name": "Torino", "region": "IT-21"},
            {"id": "c3", "item": "", "name": "Nowhere", "region": "IT-21"}]
NE = [{"code": "IT-AL", "item": "Q15097", "name": "Alessandria", "type": "Province", "id": "ITA-1"},
      {"code": "IT-TO", "item": "Q16287", "name": "Turin", "type": "Province", "id": "ITA-2"},
      {"code": "IT-21", "item": "Q1216", "name": "Piemonte", "type": "Region", "id": "ITA-3"},
      {"code": "IT-ZZ", "item": "Q999", "name": "Invented", "type": "Province", "id": "ITA-4"}]


def test_overture_lists_the_units_and_natural_earth_gives_a_code_through_the_item():
    units, notes = planned.list_units("ITA", "ovt2", "ne", counties=COUNTIES, ne=NE, cards={"ITA", "IT-21"})
    assert [(u.code, u.item, u.parent) for u in units] == [("IT-AL", "Q15097", "IT-21"), ("", "Q18288162", "IT-21")]
    assert "Natural Earth's states-and-provinces row ITA-1, which names the same item" in units[0].why
    assert "parent: Overture's region of the division" in units[1].why and "code:" not in units[1].why
    assert any(n.startswith("Nowhere: left out") for n in notes)
    assert all(u.why.endswith(planned.NOT_A_CARD) for u in units)


def test_a_code_is_written_only_where_the_register_holds_it_as_a_second_tier_entry_and_no_card_has_it():
    cards = {"ITA", "IT-21"}
    units, notes = planned.list_units("ITA", "ne", ne=NE, cards=cards)
    by_item = {u.item: u for u in units}
    assert by_item["Q15097"].code == "IT-AL" and by_item["Q16287"].code == "IT-TO"
    assert by_item["Q1216"].code == "" and by_item["Q999"].code == ""       # a first-level code; an invented one
    assert any("IT-21: the register gives it no parent" in n for n in notes)
    assert any("IT-ZZ: the ISO 3166-2 register does not hold it" in n for n in notes)
    assert planned.code_problem("IT-AL", "ITA", cards | {"IT-AL"}) == "IT-AL: a card has this code"
    assert "not ITA" in planned.code_problem("FR-01", "ITA", cards)


def test_a_tier_whose_key_is_not_ruled_is_listed_by_item_alone_and_a_cut_by_its_parent():
    units, _ = planned.list_units("ITA", "ne", ne=NE, cards={"ITA", "IT-21"}, items_only=True, under=["IT-21"],
                                  note="The cut is not ruled.")
    assert [(u.code, u.item, u.parent) for u in units] == [("", "Q15097", "IT-21"), ("", "Q16287", "IT-21")]
    assert "parent: the ISO 3166-2 register's parent of IT-AL" in units[0].why
    assert "The cut is not ruled. " + planned.NOT_A_CARD in units[0].why


def test_adding_rows_never_changes_a_row_the_table_has():
    mine = Unit("IT-AL", "ITA", "Alessandria (as ruled)", "Q15097", "IT-21", "by hand")
    table, added = planned.merged([mine], [CODED, BY_ITEM])
    assert added == [BY_ITEM] and mine in table and CODED not in table


def _bindings(*rows):
    return [{k: {"value": ("http://www.wikidata.org/entity/" + v) if k == "item" else v} for k, v in row.items()}
            for row in rows]


def test_codes_are_filled_from_the_items_and_a_code_the_table_has_is_only_checked(tmp_path):
    table = [CODED, Unit("", "ITA", "Asti", "Q15089", "", WHY), Unit("", "ITA", "Torino", "Q18288162", "", WHY),
             Unit("", "ITA", "Two", "Q2", "", WHY), BY_ITEM]
    asked = []

    def sparql(http, query):
        asked.append(query)
        return _bindings({"item": "Q15097", "code": "IT-AT"}, {"item": "Q15089", "code": "IT-AT"},
                         {"item": "Q2", "code": "IT-BI"}, {"item": "Q2", "code": "IT-CN"})

    out, notes = planned.pull_codes(table, ["ITA"], sparql=sparql, dest=tmp_path / "pulls", today="2026-12-10",
                                    cards={"ITA", "IT-21"}, sleep=lambda s: None)
    assert len(asked) == 1 and "wd:Q28066" not in asked[0] and "wdt:P300" in asked[0]
    by_item = {u.item: u for u in out}
    assert by_item["Q15097"] == CODED                                   # never rewritten
    assert any(n.startswith("IT-AL (Alessandria): Wikidata gives Q15097 the code IT-AT") for n in notes)
    assert by_item["Q15089"].code == ""
    assert "Q15089 (Asti): code left empty - another unit has or takes it" in notes
    assert by_item["Q2"].code == "" and any("2 codes (IT-BI IT-CN)" in n for n in notes)
    assert any(n.startswith("Q18288162 (Torino): Wikidata gives the item no ISO 3166-2 code") for n in notes)
    stored = json.loads((tmp_path / "pulls" / "codes-2026-12-10-r001-001.json").read_text(encoding="utf-8"))
    assert stored["query"] == asked[0] and len(stored["bindings"]) == 4


def test_two_code_pulls_the_same_day_keep_both_answers_and_the_later_one_is_the_newest(tmp_path):
    from src import secondlevel

    table = [Unit("", "ITA", "Asti", "Q15089", "", WHY)]
    pulls = tmp_path / "pulls"
    # An answer kept under the old name (date and batch only) is left as it is, and read as the oldest that day.
    (pulls).mkdir()
    (pulls / "codes-2026-12-10-001.json").write_text(json.dumps(
        {"asked": "2026-12-10", "query": "wd:Q15089", "bindings": _bindings({"item": "Q15089", "code": "IT-XX"})}),
        encoding="utf-8")
    for code in ("IT-AT", "IT-AS"):
        planned.pull_codes(table, None, sparql=lambda http, q, code=code: _bindings({"item": "Q15089", "code": code}),
                           dest=pulls, today="2026-12-10", cards={"ITA", "IT-21"}, sleep=lambda s: None)
    names = sorted(p.name for p in pulls.glob("*.json"))
    assert names == ["codes-2026-12-10-001.json", "codes-2026-12-10-r001-001.json", "codes-2026-12-10-r002-001.json"]
    given = [json.loads((pulls / n).read_text(encoding="utf-8"))["bindings"][0]["code"]["value"] for n in names]
    assert given == ["IT-XX", "IT-AT", "IT-AS"]
    assert secondlevel.stored_item_codes(pulls)["Q15089"] == (("IT-AS",), "2026-12-10")


def test_two_unit_pulls_the_same_day_keep_both_answers_and_a_kept_answer_is_never_overwritten(tmp_path):
    pulls = tmp_path / "pulls"
    for label in ("Asti", "Asti again"):
        planned.pull_units("ITA", "Q15089", "Q38", sparql=lambda http, q, label=label: _bindings(
            {"item": "Q500", "label": label}), dest=pulls, today="2026-12-10", cards={"IT-21"})
    names = sorted(p.name for p in pulls.glob("*.json"))
    assert names == ["units-ITA-Q15089-2026-12-10-r001.json", "units-ITA-Q15089-2026-12-10-r002.json"]
    with pytest.raises(FileExistsError):
        planned._keep(pulls, "units-ITA-Q15089-2026-12-10-r001", "q", [], "2026-12-10")
    assert json.loads((pulls / names[0]).read_text(encoding="utf-8"))["bindings"][0]["label"]["value"] == "Asti"


def test_a_filled_code_takes_the_registers_parent_and_says_where_it_came_from():
    table = [Unit("", "ITA", "Asti", "Q15089", "", WHY)]
    out, notes = planned.pull_codes(table, None, sparql=lambda http, q: _bindings({"item": "Q15089", "code": "IT-AT"}),
                                    today="2026-12-10", cards={"ITA", "IT-21"}, sleep=lambda s: None)
    assert (out[0].code, out[0].parent, notes) == ("IT-AT", "IT-21", [])
    assert "code: the item's ISO 3166-2 code in Wikidata (P300), read 2026-12-10" in out[0].why
    assert out[0].why.endswith(planned.NOT_A_CARD) and out[0].why.count(planned.NOT_A_CARD) == 1


def test_units_no_dataset_lists_are_read_from_one_wikidata_class():
    def sparql(http, query):
        assert "wdt:P31 wd:Q15089" in query and "wdt:P17 wd:Q38" in query and "P576" in query
        return _bindings({"item": "Q500", "label": "Asti", "code": "IT-AT"}, {"item": "Q400", "label": "Nova"},
                         {"item": "Q600"})

    units, notes = planned.pull_units("ITA", "Q15089", "Q38", sparql=sparql, today="2026-12-10", cards={"IT-21"})
    assert [(u.code, u.name, u.item, u.parent) for u in units] == [("", "Nova", "Q400", ""), ("IT-AT", "Asti", "Q500", "IT-21")]
    assert notes == ["Q600: left out - the item has no English label"]
    with pytest.raises(ValueError):
        planned.pull_units("ITA", "province", "Q38", sparql=sparql)
    by_item, _ = planned.pull_units("ITA", "Q15089", "Q38", sparql=sparql, today="2026-12-10", cards={"IT-21"},
                                    items_only=True)
    assert [(u.code, u.item, u.parent) for u in by_item] == [("", "Q400", ""), ("", "Q500", "IT-21")]
    assert "code:" not in by_item[1].why and "parent: the ISO 3166-2 register's parent of IT-AT" in by_item[1].why
    kept, said = planned.pull_units("ITA", "Q15089", "Q38", sparql=sparql, today="2026-12-10", cards={"IT-21"},
                                    without=frozenset({"Q400"}))
    assert [u.item for u in kept] == ["Q500"]                           # an item named as no unit of the tier
    assert "Q400 (Nova): left out - named as no unit of the tier" in said


def test_the_class_can_be_read_off_a_unit_already_listed():
    asked = []

    def sparql(http, query):
        asked.append(query)
        return _bindings({"item": "Q400", "label": "Keur Massar"})

    units, _ = planned.pull_units("SEN", "Q255486", "Q1041", sparql=sparql, today="2026-12-10", cards=set(), like=True)
    assert "wd:Q255486 wdt:P31 ?cls ." in asked[0] and "?item wdt:P31 ?cls ; wdt:P17 wd:Q1041 ." in asked[0]
    assert "an item sharing a class (P31) with the unit Q255486 in Q1041 (P17)" in units[0].why
    table, added = planned.merged([Unit("", "SEN", "Pikine", "Q255486", "SN-DK", WHY)], units)
    assert [u.item for u in added] == ["Q400"] and len(table) == 2


def test_the_table_is_written_through_safewrite_after_its_own_reader_checked_it(tmp_path, monkeypatch):
    from src import safewrite

    written = []
    monkeypatch.setattr(safewrite, "write_text", lambda path, text, **kw: written.append((path, text)))
    planned.write(tmp_path / planned.TABLE, [CODED])
    assert written == [(tmp_path / planned.TABLE, planned.render([CODED]))]
    with pytest.raises(planned.PlannedTableError):
        planned.write(tmp_path / planned.TABLE, [Unit("", "ITA", "x", "", "", WHY)])


# --- the estimate --------------------------------------------------------------------------------------------------------

def test_the_estimate_counts_requests_per_nation_and_source_from_the_table_alone():
    units = [Unit(f"IT-{i:02d}", "ITA", f"u{i}", f"Q{i + 1}", "IT-21", WHY) for i in range(109)] + [BY_ITEM]
    rows = planned.estimate(units, {u.key: ["en", "it"] for u in units if u.country == "ITA"}, followup_ratio=0.5)
    ita = {r["source"]: r for r in rows if r["country"] == "ITA"}
    assert set(ita) == {"wikipedia pages", "wikipedia follow-ups", "wikidata pronunciation", "commons listings",
                        "fotw ids and pages"}
    assert ita["wikipedia pages"]["requests"] == 3 + 1 + 2 * (3 + 3)         # sitelinks, sitematrix, info and text
    assert ita["fotw ids and pages"]["requests"] == 1 + 109
    assert ita["fotw ids and pages"]["seconds"] == round(110 * (fotw.DELAY_SECONDS + planned.ANSWER_SECONDS))
    assert [r["units"] for r in rows if r["country"] == "NPL"] == [1] * 5
    assert planned.estimate_lines(rows)[-1].startswith("all\tfotw ids and pages\t\t112\t")


# --- the Wikipedia mirror ------------------------------------------------------------------------------------------------

class _Record:
    def __init__(self, item=(), language=()):
        self.item, self.language = tuple(item), tuple(language)


def _fake_wikipedia(monkeypatch, tmp_path, live=("ITA", "IT-21")):
    """The mirror's network, faked: two units with English and Italian pages; counts what is downloaded."""
    from src import wikidata

    sitelinks = {"Q15097": {"enwiki": "Province of Alessandria", "itwiki": "Provincia di Alessandria"},
                 "Q28066": {"enwiki": "Dang District, Nepal"}}
    pages = {("en", "Province of Alessandria"): (11, 110), ("it", "Provincia di Alessandria"): (12, 120),
             ("en", "Dang District, Nepal"): (13, 130), ("en", "Flag of Alessandria"): (14, 140)}
    calls = {"sitelinks": [], "contents": []}

    def entity_sitelinks(http, items, sites=None, progress=None):
        calls["sitelinks"].append(sorted(items))
        return {q: sitelinks[q] for q in items if q in sitelinks}

    def page_info(http, wiki, titles):
        return {t: ({"title": t, "pageid": pages[(wiki, t)][0], "lastrevid": pages[(wiki, t)][1], "redirected_from": ""}
                    if (wiki, t) in pages else {"missing": True, "title": t}) for t in titles}

    def page_contents(http, wiki, pageids):
        calls["contents"].append((wiki, sorted(pageids)))
        by_id = {pid: (title, rev) for (w, title), (pid, rev) in pages.items() if w == wiki}
        return {pid: {"title": by_id[pid][0], "revid": by_id[pid][1], "timestamp": "T",
                      "wikitext": "[[Flag of Alessandria]] {{FOTW|id=it-al}} https://www.heraldry-wiki.com/wiki/Alessandria_(province)"}
                for pid in pageids}

    records = {"ITA": _Record(["Q38"], ["Q652"]), "IT-21": _Record(["Q1216"]), "NPL": _Record(["Q837"]),
               "IT-AL": _Record(["Q15097"])}
    monkeypatch.setattr(wp, "_session", lambda: None)
    monkeypatch.setattr(wp, "_say", lambda text: None)
    monkeypatch.setattr(wp, "live_codes", lambda: list(live))
    monkeypatch.setattr(wp, "parent_cards", lambda: {"IT-AL": "IT-21"})
    monkeypatch.setattr(wp, "open_wikipedias", lambda http: {"en", "it", "ne"})
    monkeypatch.setattr(wp, "entity_sitelinks", entity_sitelinks)
    monkeypatch.setattr(wp, "page_info", page_info)
    monkeypatch.setattr(wp, "page_contents", page_contents)
    monkeypatch.setattr(wikidata, "load_report", lambda directory: [type("R", (), {"code": c, **vars(r)}) for c, r in records.items()])
    notes = tmp_path / "regions.tsv"
    notes.write_text("code\tlanguage\nITA\tItalian\nIT-21\tItalian\nNPL\tNepali\n", encoding="utf-8")
    return calls, notes


def test_a_planned_pull_indexes_the_units_under_their_keys_beside_the_cards_files(tmp_path, monkeypatch):
    calls, notes = _fake_wikipedia(monkeypatch, tmp_path)
    dest = tmp_path / "wikipedia"
    dest.mkdir()
    cards_index = "code\tcountry\titem\twiki\ttitle\tpageid\trevid\tfile\twhy\nITA\tITA\tQ38\ten\tItaly\t1\t1\ten/1.json\tenglish\n"
    (dest / wp.INDEX_FILE).write_text(cards_index, encoding="utf-8")

    wp.pull(dest, notes_file=notes, followups=False, planned=[CODED, BY_ITEM])

    assert (dest / wp.INDEX_FILE).read_text(encoding="utf-8") == cards_index        # the cards' index is not touched
    assert not (dest / wp.SITELINKS_FILE).exists() and not (dest / wp.GAPS_FILE).exists()
    assert not (dest / wp.LANGUAGES_FILE).exists()
    rows = {(r.code, r.wiki): r for r in wp.read_index(dest / "planned_index.tsv")}
    assert set(rows) == {("IT-AL", "en"), ("IT-AL", "it"), ("Q28066", "en")}
    assert (rows[("IT-AL", "it")].country, rows[("IT-AL", "it")].item, rows[("IT-AL", "it")].file) == ("ITA", "Q15097", "it/12.json")
    assert rows[("Q28066", "en")].country == "NPL"
    assert (dest / "en" / "11.json").exists() and (dest / "en" / "13.json").exists()   # stored where a card's page is
    gaps = wp.read_tsv(dest / "planned_gaps.tsv")
    assert [(g["code"], g["wiki"]) for g in gaps] == [("Q28066", "ne")]                # the parent's language, no sitelink
    assert wp.planned_status(dest)["planned_units_indexed"] == 2
    assert wp.status(dest)["regions_indexed"] == 1


def test_one_nations_planned_pull_keeps_anothers_rows_and_a_unit_given_its_code_leaves_its_item_key(tmp_path, monkeypatch):
    calls, notes = _fake_wikipedia(monkeypatch, tmp_path)
    dest = tmp_path / "wikipedia"
    by_item = Unit("", "ITA", "Alessandria", "Q15097", "IT-21", WHY)
    wp.pull(dest, notes_file=notes, followups=False, planned=[by_item, BY_ITEM])
    assert {r.code for r in wp.read_index(dest / "planned_index.tsv")} == {"Q15097", "Q28066"}
    wp.pull(dest, notes_file=notes, followups=False, planned=[CODED])
    assert {r.code for r in wp.read_index(dest / "planned_index.tsv")} == {"IT-AL", "Q28066"}
    assert {r["code"] for r in wp.read_tsv(dest / "planned_sitelinks.tsv")} == {"IT-AL", "Q28066"}
    assert calls["contents"] == [("en", [11, 13]), ("it", [12])]                       # nothing downloaded twice


def test_the_card_a_unit_becomes_finds_its_pages_stored_and_downloads_nothing(tmp_path, monkeypatch):
    calls, notes = _fake_wikipedia(monkeypatch, tmp_path, live=("ITA", "IT-21", "IT-AL"))
    dest = tmp_path / "wikipedia"
    wp.pull(dest, notes_file=notes, followups=False, planned=[CODED])
    planned_rows = {(r.wiki, r.pageid, r.revid, r.file) for r in wp.read_index(dest / "planned_index.tsv")}
    downloaded = list(calls["contents"])

    wp.pull(dest, notes_file=notes, followups=False, only={"IT-AL"})                 # the card's own pull, later

    assert calls["contents"] == downloaded
    card_rows = {(r.wiki, r.pageid, r.revid, r.file) for r in wp.read_index(dest / wp.INDEX_FILE) if r.code == "IT-AL"}
    assert card_rows == planned_rows and len(card_rows) == 2
    # ... and offline, the planned rows are the card's by the key the unit was stored under.
    key = planned.key_for([CODED], code="IT-AL", item="Q15097")
    rekeyed = planned.rekeyed(wp.read_tsv(dest / "planned_index.tsv"), {key: "IT-AL"})
    assert {(r["wiki"], r["file"]) for r in rekeyed} == {(w, f) for w, _, _, f in card_rows}


def test_planned_follow_ups_are_built_and_fetched_in_files_of_their_own(tmp_path, monkeypatch):
    calls, notes = _fake_wikipedia(monkeypatch, tmp_path)
    dest = tmp_path / "wikipedia"
    monkeypatch.setattr(wp, "relations", lambda http, items: {"Q15097": {"P163": ["Q777"], "P31": ["Q15089"]}})
    monkeypatch.setattr(wp, "type_countries", lambda http, types: {"Q15089": {"Q38"}})
    monkeypatch.setattr(wp, "list_items", lambda http, types: {})
    real = wp.entity_sitelinks
    monkeypatch.setattr(wp, "entity_sitelinks", lambda http, items, sites=None, progress=None:
                        {"Q777": {"enwiki": "Flag of Alessandria"}} if "Q777" in items else real(http, items))
    (dest).mkdir()
    (dest / wp.FOLLOWUPS_FILE).write_text("scope\tkind\twiki\ttitle\texists\twhy\n", encoding="utf-8")
    (dest / "planned_followups.tsv").write_text(
        "scope\tkind\twiki\ttitle\texists\twhy\nQ28066\tflag\ten\tFlag of Dang\tyes\tkept\n", encoding="utf-8")

    wp.pull(dest, notes_file=notes, planned=[CODED])

    rows = wp.read_tsv(dest / "planned_followups.tsv")
    assert {"scope": "IT-AL", "kind": "flag", "wiki": "en", "title": "Flag of Alessandria", "exists": "yes",
            "why": "sitelink of Q777: flag (P163) of Q15097"} in rows
    assert any(r["scope"] == "Q28066" and r["why"] == "kept" for r in rows)            # another nation's row stays
    assert wp.read_tsv(dest / wp.FOLLOWUPS_FILE) == []

    wp.fetch_followups("flag", dest, planned={"IT-AL", "ITA"})
    fetched = wp.read_tsv(dest / "planned_followup_index.tsv")
    assert [(r["scope"], r["title"], r["status"], r["file"]) for r in fetched] == [("IT-AL", "Flag of Alessandria", "stored", "en/14.json")]
    assert not (dest / wp.FOLLOWUP_INDEX_FILE).exists()


# --- Wikidata's pronunciation pull ---------------------------------------------------------------------------------------

def _record(item, links, labels=None):
    return {"item": item, "role": sorted({l["role"] for l in links}, key=["region", "capital"].index), "codes": links,
            "labels": labels or {"en": item}, "native_names": [], "official_languages": [], "ipa": [], "audio": [],
            "lexemes": [], "fetched": "2026-12-10"}


def _index(code, item, capital=""):
    return {**{c: "" for c in pronunciation.INDEX_COLUMNS}, "code": code, "region_item": item, "capital_items": capital}


def test_a_planned_pull_is_kept_in_a_store_of_its_own_a_nation_at_a_time(tmp_path, monkeypatch):
    pulls = []

    def fake_pull(codes, dest, report=None, refresh=False, log=print, notes=None, regions=None, languages=None):
        pulls.append((list(codes), Path(dest).name, regions, languages))
        items = [_record(regions[c][0], [{"code": c, "role": "region"}]) for c in codes]
        pronunciation._write_store(dest, items, [_index(c, regions[c][0]) for c in codes])
        return {"codes": len(codes), "requests": 3}

    monkeypatch.setattr(pronunciation, "pull", fake_pull)
    monkeypatch.setattr(pronunciation, "note_languages", lambda notes: {"IT-21": {"it"}, "ITA": {"it", "en"}, "NPL": {"ne"}})
    dest = tmp_path / "pronunciation_planned"
    by_item = Unit("", "ITA", "Alessandria", "Q15097", "IT-21", WHY)

    counts = pronunciation.pull_planned([by_item, BY_ITEM], dest, log=lambda m: None)
    assert [(p[0], p[1]) for p in pulls] == [(["Q15097"], "ITA"), (["Q28066"], "NPL")]
    assert pulls[0][2] == {"Q15097": ("Q15097",)} and pulls[0][3] == {"Q15097": {"it", "en"}}
    assert (counts["requests"], counts["store_keys"]) == (6, 2)
    assert (dest / "pulls" / "ITA" / pronunciation.ITEMS_FILE).exists()

    pronunciation.pull_planned([CODED], dest, log=lambda m: None)                      # the table gave it its code
    assert sorted(row["code"] for row in pronunciation.load_index(dest)) == ["IT-AL", "Q28066"]
    assert pronunciation.load_items(dest)["Q15097"]["codes"] == [{"code": "IT-AL", "role": "region"}]
    assert pronunciation.planned_status(dest) == {
        "planned_keys": 2, "planned_keys_by_code": 1, "planned_keys_by_item": 1, "planned_items": 2,
        "planned_region_items_with_ipa": 0, "planned_region_items_with_audio": 0, "planned_capital_items": 0}


def test_a_new_card_adopts_its_planned_units_records_by_code_or_by_item_asking_nothing(tmp_path):
    planned_dest, dest, report = tmp_path / "planned", tmp_path / "store", tmp_path / "wikidata.json"
    for d in (planned_dest, dest):
        d.mkdir()
    pronunciation._write_store(planned_dest, [
        _record("Q100", [{"code": "Q28066", "role": "capital", "via": "Q28066"}]),
        _record("Q15097", [{"code": "IT-AL", "role": "region"}]),
        _record("Q28066", [{"code": "Q28066", "role": "region"}], {"ne": "Dang"}),
    ], [_index("IT-AL", "Q15097"), _index("Q28066", "Q28066", "Q100")])
    pronunciation._write_store(dest, [_record("Q38", [{"code": "ITA", "role": "region"}])], [_index("ITA", "Q38")])
    report.write_text(json.dumps({"records": [{"code": "NP-DAN", "item": ["Q28066"]}, {"code": "IT-AL", "item": ["Q15097"]},
                                              {"code": "NP-XX", "item": ["Q5"]}]}), encoding="utf-8")

    assert pronunciation.planned_keys(["IT-AL", "NP-DAN", "NP-XX"], planned_dest, report) == {"IT-AL": "IT-AL", "Q28066": "NP-DAN"}
    said = []
    counts = pronunciation.adopt(["IT-AL", "NP-DAN", "NP-XX"], dest, planned_dest, report, log=said.append)

    assert counts["adopted"] == 2 and "NP-XX" in said[0]
    items = pronunciation.load_items(dest)
    assert items["Q28066"]["codes"] == [{"code": "NP-DAN", "role": "region"}] and items["Q28066"]["labels"] == {"ne": "Dang"}
    assert items["Q100"]["codes"] == [{"code": "NP-DAN", "role": "capital", "via": "Q28066"}]
    assert items["Q38"]["codes"] == [{"code": "ITA", "role": "region"}]               # the cards' own records stay
    assert [row["code"] for row in pronunciation.load_index(dest)] == ["ITA", "IT-AL", "NP-DAN"]
    assert sorted(row["code"] for row in pronunciation.load_index(planned_dest)) == ["IT-AL", "Q28066"]   # only read


# --- Commons: listings only ------------------------------------------------------------------------------------------------

def _fake_commons(monkeypatch):
    asked = {"entities": [], "search": [], "files": []}
    entity = {"claims": {
        "P163": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"value": {"id": "Q777"}}}}],
        "P41": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"value": "Flag of Alessandria.svg"}}}]}}

    def read_entities(items, props, session=None):
        asked["entities"].append(sorted(items))
        return {q: entity for q in items if q == "Q15097"}

    def search(query, session):
        asked["search"].append(query)
        return ["Provincia di Alessandria-Bandiera.png"] if "Q777" in query else []

    def listing(kind, value):
        def ask(names, session=None, **kw):
            asked["files"].append((kind, sorted(names)))
            return {n: value for n in names}
        return ask

    monkeypatch.setattr(commons, "read_entities", read_entities)
    monkeypatch.setattr(commonsdepicts, "search", search)
    monkeypatch.setattr(commons, "categories", listing("categories", ["Category:Flags of provinces of Piedmont"]))
    monkeypatch.setattr(commons, "metadata", listing("meta", {"licence": "Public domain", "credit": "x"}))
    monkeypatch.setattr(commonsdepicts, "sizes", listing("size", {"width": 900, "height": 600, "bytes": 1, "mime": "image/png"}))
    return asked


def test_a_planned_listing_fills_the_cache_the_cards_run_reads_and_judges_nothing(tmp_path, monkeypatch):
    asked = _fake_commons(monkeypatch)
    root = tmp_path / "commons_depicts"
    counts = commonsdepicts.run_planned([CODED, BY_ITEM], root, session=object(), log=lambda m: None, today="2026-12-10")

    assert asked["entities"] == [["Q15097", "Q28066"]]                                  # one request for the items
    rows = fotw.read_rows(root / commonsdepicts.PLANNED_LISTING)
    assert [(r["key"], r["role"], r["file"], r["via"], r["via_item"], r["licence"], r["listed"]) for r in rows] == [
        ("IT-AL", "flag", "Provincia di Alessandria-Bandiera.png", "P163", "Q777", "Public domain", "2026-12-10"),
        ("IT-AL", "flag", "Flag of Alessandria.svg", "P41", "Q15097", "Public domain", "2026-12-10")]
    assert counts == {("ITA", "flag"): 2}
    assert not (root / commonsdepicts.FINDS).exists() and not (root / commonsdepicts.OFFERS).exists()

    # The card's run asks by the same keys - its item's relations, the searches they give, a file's name.
    cache = commons.WalkCache(root / commonsdepicts.CACHE)
    assert cache.get("rel", "Q15097") == {"P163": ["Q777"], "P237": []} and cache.get("rel", "Q28066") == {"P163": [], "P237": []}
    for role in ("flag", "arms"):
        for query, _, _ in commonsdepicts.queries("Q15097", cache.get("rel", "Q15097"), role):
            assert cache.has("search", query)
    assert all(cache.has(kind, "Provincia di Alessandria-Bandiera.png") for kind in ("categories", "meta", "size"))

    # ... so a second run, the unit keyed by its item or by its code, asks nothing at all.
    before = {k: list(v) for k, v in asked.items()}
    commonsdepicts.run_planned([CODED, BY_ITEM], root, session=object(), log=lambda m: None, today="2026-12-11")
    assert asked == before
    assert {r["listed"] for r in fotw.read_rows(root / commonsdepicts.PLANNED_LISTING)} == {"2026-12-10"}
    assert "2 files listed for 1 planned units" in commonsdepicts.planned_status(root)


def test_a_planned_listing_offline_asks_nothing_and_keeps_other_units_rows(tmp_path, monkeypatch):
    asked = _fake_commons(monkeypatch)
    root = tmp_path / "commons_depicts"
    commonsdepicts.run_planned([CODED], root, session=object(), log=lambda m: None, today="2026-12-10")
    before = {k: list(v) for k, v in asked.items()}
    commonsdepicts.run_planned([BY_ITEM], root, offline=True, log=lambda m: None)
    assert asked == before
    assert {r["key"] for r in fotw.read_rows(root / commonsdepicts.PLANNED_LISTING)} == {"IT-AL"}


# --- Flags of the World and Heraldry of the World ------------------------------------------------------------------------

class _Sparql:
    """Wikidata's query service, answering the FOTW id query for one flag item."""

    def __init__(self):
        self.posts = []

    def post(self, url, data=None, headers=None, timeout=None):
        self.posts.append((url, data["query"], headers))
        http = self

        class Response:
            status_code = 200

            def json(self):
                return {"results": {"bindings": [
                    {"item": {"value": "http://www.wikidata.org/entity/Q15097"}, "via": {"value": "P163"}, "id": {"value": "it-al"}},
                    {"item": {"value": "http://www.wikidata.org/entity/Q28066"}, "via": {"value": "item"}, "id": {"value": "Not A Page"}}]}}
        return Response()


def test_planned_fotw_ids_are_kept_under_the_units_key_and_listed_as_pages_to_fetch(tmp_path):
    http = _Sparql()
    root = tmp_path / "fotw"
    rows = fotw.planned_pull_ids([CODED, BY_ITEM], root, http=http, sleep=lambda s: None, log=lambda m: None)

    assert len(http.posts) == 1 and "wd:Q15097 wd:Q28066" in http.posts[0][1]
    assert "User-Agent" in http.posts[0][2] and "@" not in http.posts[0][2]["User-Agent"]
    assert [(r["code"], r["item"], r["via"], r["fotw_id"]) for r in rows] == [
        ("IT-AL", "Q15097", "P163", "it-al"), ("Q28066", "Q28066", "item", "Not A Page")]
    assert fotw.read_rows(root / fotw.PLANNED_IDS) == rows
    assert not (root / fotw.IDS).exists() and not (root / fotw.PLAN).exists()            # no table of the cards'
    pages = fotw.planned_pages(root, [CODED, BY_ITEM])
    assert pages == [{"page": "it-al", "code": "ITA", "found_on": fotw.FOUND_BY_WIKIDATA, "key": "IT-AL", "item": "Q15097"}]
    # The list is in the shape `--owner-list` plans from: the page, and a code that places it in its country.
    plan, problems = fotw.owner_list_plan(pages, [], "2026-12-10")
    assert problems == [] and [(c.iso3, c.page, c.decision) for c in plan] == [("ITA", "it-al", "owner-list:2026-12-10")]


def test_the_card_a_unit_becomes_joins_the_fotw_page_fetched_for_it(tmp_path):
    root = tmp_path / "fotw"
    by_item = Unit("", "ITA", "Alessandria", "Q15097", "IT-21", WHY)
    fotw.planned_pull_ids([by_item], root, http=_Sparql(), sleep=lambda s: None, log=lambda m: None)
    stored = fotw.read_rows(root / fotw.PLANNED_IDS)
    assert {r["code"] for r in stored} == {"Q15097"}
    key = planned.key_for([by_item], code="IT-AL", item="Q15097")
    assert fotw.ids_by_page(planned.rekeyed(stored, {key: "IT-AL"})) == {"it-al": {"IT-AL"}}
    # A later pull under the code the table gave it replaces the item-keyed rows.
    fotw.planned_pull_ids([CODED], root, http=_Sparql(), sleep=lambda s: None, log=lambda m: None)
    assert {r["code"] for r in fotw.read_rows(root / fotw.PLANNED_IDS)} == {"IT-AL"}


def _mirror(tmp_path, planned_rows=True):
    """A Wikipedia mirror holding one unit's article and flag page, each citing FOTW and HotW."""
    mirror = tmp_path / "wikipedia"
    (mirror / "en").mkdir(parents=True)
    text = "{{FOTW|id=it-al|title=x}} [https://www.heraldry-wiki.com/wiki/Alessandria_(province) arms]"
    (mirror / "en" / "11.json").write_text(json.dumps({"wikitext": text}), encoding="utf-8")
    (mirror / "en" / "14.json").write_text(json.dumps({"wikitext": "http://www.crwflags.com/fotw/flags/it-al.html"}), encoding="utf-8")
    (mirror / "en" / "15.json").write_text(json.dumps({"wikitext": "{{FOTW|id=it}} https://www.heraldry-wiki.com/wiki/Italy"}), encoding="utf-8")
    prefix = "planned_" if planned_rows else ""
    key = "IT-AL"
    (mirror / f"{prefix}index.tsv").write_text(
        "code\tcountry\titem\twiki\ttitle\tpageid\trevid\tfile\twhy\n"
        f"{key}\tITA\tQ15097\ten\tProvince of Alessandria\t11\t110\ten/11.json\tenglish\n", encoding="utf-8")
    (mirror / f"{prefix}followup_index.tsv").write_text(
        "scope\tkind\twiki\ttitle\tpageid\trevid\tfile\twhy\tstatus\n"
        f"{key}\tflag\ten\tFlag of Alessandria\t14\t140\ten/14.json\tx\tstored\n"
        f"ITA\tsubdivision-list\ten\tProvinces of Italy\t15\t150\ten/15.json\tx\tstored\n"
        f"{key} Q28066\tpronunciation-help\ten\tHelp:IPA/Italian\t16\t160\ten/16.json\tx\tstored\n", encoding="utf-8")
    return mirror


def test_the_pages_a_planned_units_wikipedia_pages_cite_are_read_offline_and_listed_only_on_request(tmp_path):
    mirror, root = _mirror(tmp_path), tmp_path / "fotw"
    rows = fotw.planned_wikipedia_ids([CODED], root, mirror, log=lambda m: None)
    assert [(r["code"], r["via"], r["fotw_id"]) for r in rows] == [("IT-AL", "article", "it-al"), ("IT-AL", "flag", "it-al")]
    assert fotw.pull_wikipedia_ids(mirror) == []                                         # the cards' files hold nothing
    assert fotw.planned_pages(root, [CODED]) == []                                        # the conservative list: Wikidata's
    assert [(p["page"], p["found_on"]) for p in fotw.planned_pages(root, [CODED], cited=True)] == [("it-al", fotw.FOUND_BY_WIKIPEDIA)]


def test_planned_hotw_titles_are_a_title_list_and_the_card_reads_the_same_citation(tmp_path):
    rows = hotw.planned_titles([CODED], _mirror(tmp_path))
    assert rows == [{"page": "Alessandria (province)", "key": "IT-AL", "country": "ITA", "item": "Q15097", "wiki": "en",
                     "pageid": "11", "revid": "110", "title": "Province of Alessandria", "via": "article"}]
    listing = tmp_path / hotw.PLANNED_TITLES
    fotw.write_rows(listing, hotw.PLANNED_TITLE_COLUMNS, rows)
    assert hotw.titles_in_file(listing) == ["Alessandria (province)"]                    # what `--store --titles` takes
    # Once the unit is a card, its own index row gives the code the same title.
    card = hotw.pull_wikipedia_ids(_mirror(tmp_path / "later", planned_rows=False))
    assert ("IT-AL", "Alessandria (province)") in {(r["code"], r["hotw_title"]) for r in card}
    assert hotw.pull_wikipedia_ids(_mirror(tmp_path / "again")) == []                    # planned rows are no card's


def test_a_unit_filed_under_its_item_in_the_mirror_is_listed_under_the_key_the_table_gives_it_now(tmp_path):
    mirror = _mirror(tmp_path)
    for name in ("planned_index.tsv", "planned_followup_index.tsv"):
        path = mirror / name
        path.write_text(path.read_text(encoding="utf-8").replace("IT-AL", "Q15097"), encoding="utf-8")
    assert {r["key"] for r in hotw.planned_titles([CODED], mirror)} == {"IT-AL"}
    assert {r["code"] for r in fotw.planned_wikipedia_ids([CODED], tmp_path / "fotw", mirror, log=lambda m: None)} == {"IT-AL"}


# --- the commands ----------------------------------------------------------------------------------------------------------

def test_each_tool_takes_the_planned_table_by_flag_and_a_bare_flag_means_the_data_repos_table(tmp_path, monkeypatch, capsys):
    path = _table(tmp_path)
    seen = []
    monkeypatch.setattr(planned, "card_codes", lambda notes_dir=None: set())
    monkeypatch.setattr(wp, "pull", lambda dest, **kw: seen.append(("wikipedia", [u.key for u in kw["planned"]])))
    monkeypatch.setattr(wp, "status", lambda dest: {})
    monkeypatch.setattr(pronunciation, "pull_planned", lambda units, dest, refresh=False: seen.append(
        ("pronunciation", [u.key for u in units], Path(dest).name)) or {})
    monkeypatch.setattr(commonsdepicts, "run_planned", lambda units, root, offline, log: seen.append(
        ("commons", [u.key for u in units])) or {})
    monkeypatch.setattr(hotw, "planned_titles", lambda units, mirror=None: seen.append(("hotw", [u.key for u in units])) or [])

    assert wp.main(["--dest", str(tmp_path / "w"), "--pull", "--planned", str(path), "--only", "NPL"]) == 0
    assert pronunciation.main(["--pull", "--planned", str(path), "--dest", str(tmp_path / "p")]) == 0
    assert commonsdepicts.main(["--planned", str(path), "--only", "ITA", "--root", str(tmp_path / "c")]) == 0
    assert hotw.main(["--wikipedia-ids", "--planned", str(path), "--root", str(tmp_path / "h"), "ITA"]) == 0
    assert seen == [("wikipedia", ["Q28066"]), ("pronunciation", ["IT-AL", "Q28066"], "p"), ("commons", ["IT-AL"]),
                    ("hotw", ["IT-AL"])]
    assert pronunciation.PLANNED_DEST != pronunciation.DEST
    with pytest.raises(SystemExit):
        hotw.main(["--status", "--planned", str(path), "--root", str(tmp_path / "h")])
    with pytest.raises(SystemExit):
        fotw.main(["--status", "--planned", str(path), "--root", str(tmp_path / "f")])
    capsys.readouterr()
