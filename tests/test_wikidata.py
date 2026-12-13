"""The Wikidata pull, tested without the network.

`fetch` and `query` talk to a public endpoint, so what is tested is everything around them:
how a multi-valued answer is split, how batches are cut, and that the report round trips.
The join itself needs no test here because it is not a match - it is a code lookup, which
is the entire reason this module exists rather than a name search.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from src import codab, wikidata, worldbank
from src.wikidata import Record


def test_a_multi_valued_answer_is_split_into_its_parts():
    # A region can hold several of everything: Bolivia has two capitals, Brussels six
    # native labels, and Karelia is both a federal subject and a republic of Russia.
    assert wikidata._split("Sucre | La Paz") == ("Sucre", "La Paz")
    assert wikidata._split("federal subject of Russia | republic of Russia") == (
        "federal subject of Russia", "republic of Russia")


def test_an_empty_answer_is_no_values_rather_than_one_empty_one():
    # The query always returns the column; a region with no P36 returns it empty. An
    # empty string in the tuple would read downstream as "the capital is ''".
    assert wikidata._split("") == ()
    assert wikidata._split(None) == ()
    assert wikidata._split(" | ") == ()


def test_batches_cover_every_code_exactly_once():
    items = list(range(455))
    batches = list(wikidata._batches(items, wikidata.BATCH))
    assert sum(len(b) for b in batches) == len(items)
    assert [x for b in batches for x in b] == items
    assert all(len(b) <= wikidata.BATCH for b in batches)


def test_the_query_asks_for_the_properties_the_schema_needs():
    # P31 is the point of the exercise: it returns the phrase `status` wants, already
    # written - "prefecture of Japan", "oblast of Russia".
    body = wikidata.QUERY.format(values='"FI-10"', prop=wikidata.ISO_3166_2,
                                 sep=wikidata.SEPARATOR,
                                 current=wikidata.current_code(wikidata.ISO_3166_2))
    for prop in ("wdt:P31", "wdt:P36", "wdt:P131", "wdt:P1705"):
        assert prop in body
    assert "wdt:P300" in body
    assert '"FI-10"' in body


def test_every_query_joining_on_a_code_drops_an_item_whose_claim_to_it_ended():
    # Morocco's 1997 regions still carry MA-01..MA-12 with the claim ended in 2018, so a join
    # by code would return both generations and MA-04 answer Oujda and Rabat.
    from src import commons, infobox, native

    ended = "pq:P582"
    assert ended in wikidata.current_code("P300") and "ps:P300 ?code" in wikidata.current_code("P300")
    bodies = [
        wikidata.QUERY.format(values='"MA-04"', prop="P300", sep=" | ",
                              current=wikidata.current_code("P300")),
        commons.STATEMENT_QUERY.format(values='"MA-04"', idprop="P300",
                                       current=wikidata.current_code("P300")),
        infobox.ARTICLE_QUERY.format(values='"MA-04"', idprop="P300",
                                     current=wikidata.current_code("P300")),
        native.QUERY % ('"MA-04"', "P300", wikidata.current_code("P300")),
    ]
    for body in bodies:
        assert "FILTER NOT EXISTS" in body and ended in body


def test_a_country_is_asked_by_its_alpha3_and_a_subdivision_by_its_iso_3166_2_code(monkeypatch):
    from src import commons

    asked: list[str] = []

    class Answer:
        def json(self):
            return {"results": {"bindings": []}}

    monkeypatch.setattr(commons, "_get", lambda http, url, params, accept: asked.append(params["query"]) or Answer())
    for code, prop, published, other in (("FIN", wikidata.ISO_ALPHA3, "P298", "P300"),
                                         ("FI-10", wikidata.ISO_3166_2, "P300", "P298")):
        asked.clear()
        assert wikidata.query([code], prop, session=object(), sleep=lambda s: None) == {}
        assert len(asked) == 2                                   # the base query and the extra fields
        for body in asked:                                       # Wikidata's own properties for the two codes
            assert published in body and other not in body and f'"{code}"' in body


@pytest.mark.parametrize("agent", [wikidata.USER_AGENT, worldbank.USER_AGENT, codab.USER_AGENT])
def test_a_descriptive_user_agent_names_the_tool_and_nothing_private(agent):
    # The service asks for one so it can contact whoever is responsible for a misbehaving
    # client; a default `python-requests` string is how a tool gets blocked. It carries the tool's
    # ruled name (2026-11-09), and its contact, if any, is public: no person's name, no private repository.
    assert agent.startswith("world-in-flashcards-map-renderer")
    assert "geo-deck-generator" not in agent
    for private in ("nordmarj", "Nordmark", "@", "gmail"):
        assert private not in agent
    urls = re.findall(r"https?://\S+?(?=[)\s]|$)", agent)
    assert all(url.startswith("https://github.com/world-in-flashcards/") for url in urls)


def test_summary_counts_each_property_separately():
    records = [
        Record(code="A", external="X-1", capital=("Oulu",), status=("region of Finland",),
               flag=("Flag of Oulu.svg",)),
        Record(code="B", external="X-2", status=("region of Finland",), native=("Lappi",),
               language=("Finnish",)),
    ]
    s = wikidata.summary(records)
    assert s["records"] == 2
    assert s["with_capital"] == 1 and s["with_status"] == 2 and s["with_parent"] == 0
    assert s["with_native"] == 1 and s["with_language"] == 1 and s["with_official"] == 0
    assert s["with_flag"] == 1 and s["with_arms"] == 0


def test_summary_counts_every_property_the_record_carries():
    """A property nobody counts is a property whose emptiness reads as an answer.

    The counts are what decide whether a newly pulled property earns its place, so the
    summary is derived from `Record` rather than listed by hand - and this asserts the
    derivation, so adding a field to the record cannot quietly leave it uncounted.
    """
    from dataclasses import fields

    s = wikidata.summary([Record(code="A", external="X-1")])
    for f in fields(Record):
        if f.name in wikidata.NOT_A_PROPERTY:
            assert f"with_{f.name}" not in s
        else:
            assert f"with_{f.name}" in s, f"{f.name} is pulled but never counted"


def test_a_report_written_before_a_property_existed_still_loads(tmp_path):
    """The report is a cache, not a schema: adding a property must not strand an old one."""
    import json

    (tmp_path / wikidata.REPORT_FILE).write_text(json.dumps({
        "summary": {},
        "records": [{"code": "A", "external": "X-1", "capital": ["Oulu"],
                     "status": [], "parent": [], "native": []}],
    }), encoding="utf-8")
    loaded = wikidata.load_report(tmp_path)
    assert loaded[0].capital == ("Oulu",)
    assert loaded[0].flag == () and loaded[0].language == ()
    assert loaded[0].area == ()


def test_the_area_is_asked_for_with_its_unit():
    """P2046 is a quantity, and the unit is part of the answer.

    Items store square kilometres, square metres and hectares, so a bare `wdt:P2046` would
    put 0.49 and 490000 in one column with nothing to tell them apart. The statement node is
    asked for instead, and the unit kept as its Q-id rather than normalised here - the point
    of the field is to weigh one boundary dataset's polygon against another's, and a
    silent conversion is the kind of thing that check must not rest on.
    """
    body = wikidata.EXTRA_QUERY.format(values='"MC"', prop=wikidata.ISO_ALPHA3,
                                       sep=wikidata.SEPARATOR,
                                       current=wikidata.current_code(wikidata.ISO_ALPHA3))
    assert "p:P2046" in body and "psv:P2046" in body
    assert "wikibase:quantityAmount" in body and "wikibase:quantityUnit" in body
    assert "?area" in body


def test_the_area_is_read_from_the_best_ranked_statements_only():
    """Ruled 2026-09-26 by Jens Nordmark (@nordmarj), as population already is.

    Every statement brought in Norway's and Latvia's land-use breakdowns - up to 26 values on
    one county, each a land-use share - and stray values beside the preferred one (LV-JEL at
    60,000,000 km2). The rank must sit on the area's own statement node, not on some other.
    """
    import re

    body = wikidata.EXTRA_QUERY.format(values='"NO-32"', prop=wikidata.ISO_3166_2,
                                       sep=wikidata.SEPARATOR,
                                       current=wikidata.current_code(wikidata.ISO_3166_2))
    area = body[body.index("p:P2046"):body.index("AS ?areaQ")]
    assert re.search(r"\?areaSt a wikibase:BestRank\b", area)
    population = body[body.index("p:P1082"):body.index("AS ?popQ")]
    assert re.search(r"\?popSt a wikibase:BestRank\b", population)
    # The value is still read through the statement node, with its unit.
    assert "psv:P2046 ?areaVal" in area and "wikibase:quantityUnit" in area


def test_several_best_ranked_areas_are_all_kept(monkeypatch):
    """Best rank is not one value: statements sharing preferred rank, or all normal, all come back.

    Nothing between the query and the record may reduce them to one - choosing among them is a
    reader's business, with every value in front of it.
    """
    body = wikidata.EXTRA_QUERY
    assert "GROUP_CONCAT(DISTINCT ?areaQ" in body and "SAMPLE(" not in body and "LIMIT" not in body

    monkeypatch.setattr(wikidata, "query", lambda codes, prop, session=None: {
        "NO-32": {"item": "Q1", "area": "5891.73 Q712226 | 5894 Q712226"}})
    monkeypatch.setattr(wikidata.time, "sleep", lambda seconds: None)
    records = wikidata.fetch({"NO-32": "NO-32"}, wikidata.ISO_3166_2)
    assert records[0].area == ("5891.73 Q712226", "5894 Q712226")


def test_a_full_batch_still_fits_in_a_get_url():
    """The query goes as a GET URL, and the service refuses a long one (HTTP 431, 2026-09-26).

    A comment inside EXTRA_QUERY travels with it, and a ten-line one takes a batch of 200
    subdivision codes past the limit; the explanation belongs in Python, outside the query.
    Measured: the query without the comment, over 200 six-character codes, was 6,512 characters
    and worked; the batch with it failed at 7,339. The bound sits between.
    """
    from urllib.parse import urlencode

    joins = ((wikidata.ISO_3166_2, '"GB-XXX"'), (wikidata.ITEM, "wd:Q123456789"))
    for template in (wikidata.QUERY, wikidata.EXTRA_QUERY):
        for prop, value in joins:
            body = wikidata.by_item(template, prop).format(
                values=" ".join([value] * wikidata.BATCH), prop=prop, sep=wikidata.SEPARATOR,
                current=wikidata.current_code(prop))
            assert len(urlencode({"query": body, "format": "json"})) < 7000, (prop, template[:40])


def _extra(code: str = '"LV-JEL"') -> str:
    return wikidata.EXTRA_QUERY.format(values=code, prop=wikidata.ISO_3166_2, sep=wikidata.SEPARATOR,
                                       current=wikidata.current_code(wikidata.ISO_3166_2))


def _area_clause() -> str:
    body = _extra()
    return body[body.index("p:P2046"):body.index("AS ?areaQ")]


def test_each_area_value_is_asked_for_with_its_qualifiers():
    """Ruled 2026-09-26 by Jens Nordmark (@nordmarj): each area value keeps its qualifiers.

    Read off the same best-ranked statement node as the number - a qualifier read off another
    statement would pair a date with the wrong area - and each optional, since most carry none.
    """
    area = _area_clause()
    for qualifier in ("P518", "P585", "P580", "P582"):
        assert re.search(rf"OPTIONAL\s*\{{\s*\?areaSt pq:{qualifier} ", area), qualifier
    # P518 names an item: its Q-id is kept, and its English label beside it where there is one.
    assert re.search(r"\?aP rdfs:label \?aL FILTER\(LANG\(\?aL\)\s*=\s*\"en\"\)", area)
    # The unit is still kept as its Q-id.
    assert 'STRAFTER(STR(?aU),"entity/")' in area


def test_the_value_and_its_qualifiers_are_one_token_so_distinct_folds_only_identical_ones():
    """GROUP_CONCAT(DISTINCT) folds equal strings, so every qualifier must be inside the string.

    A qualifier left out of the token would fold Latvia's preferred whole and land areas into one
    value wherever the two numbers happen to agree, and keep them apart only by accident elsewhere.
    """
    area = _area_clause()
    bind = area[area.index("BIND(CONCAT("):]
    for variable in ("?aA", "?aU", "?aT", "?aF", "?aE", "?aP", "?aL"):
        assert variable in bind, f"{variable} is read but not part of the token"
    assert "GROUP_CONCAT(DISTINCT ?areaQ;" in wikidata.EXTRA_QUERY


def test_an_area_token_reads_back_into_its_statement():
    assert wikidata.area_parts("5891.73 Q712226") == {"amount": "5891.73", "unit": "Q712226"}
    assert wikidata.area_parts("56.97 Q712226 @2021-07-01 of Q11081619 land area") == {
        "amount": "56.97", "unit": "Q712226", "when": "2021-07-01",
        "part": "Q11081619", "part_label": "land area"}
    assert wikidata.area_parts("21011 Q712226 from 2008-01-01 until 2019-12-31") == {
        "amount": "21011", "unit": "Q712226", "start": "2008-01-01", "end": "2019-12-31"}
    # A P518 item with no English label keeps its Q-id alone.
    assert wikidata.area_parts("10 Q712226 of Q187223") == {
        "amount": "10", "unit": "Q712226", "part": "Q187223"}
    with pytest.raises(ValueError):
        wikidata.area_parts("5891.73")


def test_an_area_with_its_part_and_date_round_trips_into_the_record(monkeypatch, tmp_path):
    """From the service's answer to the record, the report on disk, and back - qualifiers intact."""
    from src import commons

    answer = "60.56 Q712226 @2021-07-01 of Q59213 whole | 56.97 Q712226 @2021-07-01 of Q11081619 land area"

    class Answer:
        def __init__(self, bindings):
            self._bindings = bindings

        def json(self):
            return {"results": {"bindings": self._bindings}}

    def fake_get(http, url, params=None, accept=None):
        if "P2046" in params["query"]:
            return Answer([{"code": {"value": "LV-JEL"}, "item": {"value": "Q179830"},
                            "area": {"value": answer}}])
        return Answer([{"code": {"value": "LV-JEL"}, "item": {"value": "Q179830"}}])

    monkeypatch.setattr(commons, "_get", fake_get)
    monkeypatch.setattr(wikidata.time, "sleep", lambda seconds: None)
    records = wikidata.fetch({"LV-JEL": "LV-JEL"}, wikidata.ISO_3166_2)
    wikidata.write_report(records, tmp_path)
    loaded = wikidata.load_report(tmp_path)
    assert loaded == records
    assert loaded[0].area == ("56.97 Q712226 @2021-07-01 of Q11081619 land area",
                              "60.56 Q712226 @2021-07-01 of Q59213 whole")
    parts = [wikidata.area_parts(value) for value in loaded[0].area]
    assert [(p["part"], p["part_label"], p["when"]) for p in parts] == [
        ("Q11081619", "land area", "2021-07-01"), ("Q59213", "whole", "2021-07-01")]


# The same query run by a real SPARQL engine over a toy graph shaped like Wikidata's. It needs
# rdflib, a dev dependency.
_PREFIXES = """
PREFIX wd: <http://www.wikidata.org/entity/>
PREFIX wdt: <http://www.wikidata.org/prop/direct/>
PREFIX p: <http://www.wikidata.org/prop/>
PREFIX ps: <http://www.wikidata.org/prop/statement/>
PREFIX psv: <http://www.wikidata.org/prop/statement/value/>
PREFIX pq: <http://www.wikidata.org/prop/qualifier/>
PREFIX wikibase: <http://wikiba.se/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
"""

_GRAPH = _PREFIXES.replace("PREFIX ", "@prefix ").replace(">\n", "> .\n") + """
wd:Q1 wdt:P300 "LV-JEL" ; p:P2046 wd:S1, wd:S2, wd:S3, wd:S4, wd:S5 .
# The same number, whole and land: both must survive.
wd:S1 a wikibase:BestRank ; psv:P2046 wd:V1 ; pq:P518 wd:Q59213 .
wd:S2 a wikibase:BestRank ; psv:P2046 wd:V1 ; pq:P518 wd:Q11081619 .
# The same number, part and date as S2, on another statement: folds into S2's token.
wd:S3 a wikibase:BestRank ; psv:P2046 wd:V1 ; pq:P518 wd:Q11081619 .
# Dated and bounded.
wd:S4 a wikibase:BestRank ; psv:P2046 wd:V2 ; pq:P585 "2014-01-01T00:00:00Z"^^xsd:dateTime ;
      pq:P580 "1984-01-01T00:00:00Z"^^xsd:dateTime ; pq:P582 "2008-01-01T00:00:00Z"^^xsd:dateTime .
# Not best-ranked: never read.
wd:S5 psv:P2046 wd:V3 ; pq:P518 wd:Q59213 .
wd:V1 wikibase:quantityAmount 60.56 ; wikibase:quantityUnit wd:Q712226 .
wd:V2 wikibase:quantityAmount 2420 ; wikibase:quantityUnit wd:Q712226 .
wd:V3 wikibase:quantityAmount 60000000 ; wikibase:quantityUnit wd:Q712226 .
wd:Q59213 rdfs:label "whole"@en, "viss"@lv .
wd:Q11081619 rdfs:label "land area"@en .
"""


def test_the_query_keeps_same_numbers_with_different_parts_and_folds_identical_statements():
    rdflib = pytest.importorskip("rdflib")
    graph = rdflib.Graph().parse(data=_GRAPH, format="turtle")
    # rdflib's GROUP_CONCAT raises on an unbound value where the query service skips it, so the
    # projections this graph gives nothing to are left out; the WHERE clause is the query's own.
    body = "\n".join(line for line in _extra().splitlines()
                     if not re.search(r"AS \?(population|elevation|borders|highest|waters)\)", line))
    rows = list(graph.query(_PREFIXES + body))
    assert len(rows) == 1
    area = sorted(wikidata._split(str(rows[0]["area"])))
    assert area == ["2420 Q712226 @2014-01-01 from 1984-01-01 until 2008-01-01",
                    "60.56 Q712226 of Q11081619 land area",
                    "60.56 Q712226 of Q59213 whole"]


NEW_PROPERTIES = ("P2046", "P1082", "P2044", "P47", "P610", "P206")


def test_the_many_valued_properties_are_not_asked_beside_the_first_eight():
    """Asked in QUERY, the six multiplied its rows past what the service finishes (504, 2026-09-25).

    Every OPTIONAL multiplies the others' rows before GROUP_CONCAT folds them, and P47 and P206
    run to eighteen values each on Russia. They live in EXTRA_QUERY, as one UNION - a sum of rows.
    """
    old = wikidata.QUERY.format(values='"RUS"', prop="P298", sep=" | ", current=wikidata.current_code("P298"))
    new = wikidata.EXTRA_QUERY.format(values='"RUS"', prop="P298", sep=" | ",
                                      current=wikidata.current_code("P298"))
    for prop in NEW_PROPERTIES:
        assert f":{prop} " not in old, f"{prop} is back in QUERY"
        assert f":{prop} " in new, f"{prop} is asked nowhere"
    assert new.count("UNION") == len(NEW_PROPERTIES) - 1
    # The one around the union; inside it, population's P585 and area's P585, P580, P582, P518
    # and P518's label - each on its own statement, so none multiplies another property's rows.
    assert len(re.findall(r"OPTIONAL\s*\{", new)) == 7


def test_both_queries_join_exactly_alike():
    """The merge is per code, so the two queries must reach the same items the same way."""
    for prop in (wikidata.ISO_ALPHA3, wikidata.ISO_3166_2):
        current = wikidata.current_code(prop)
        for template in (wikidata.QUERY, wikidata.EXTRA_QUERY):
            body = template.format(values='"X"', prop=prop, sep=" | ", current=current)
            assert f"?item wdt:{prop} ?code ." in body and current in body
    # Joined on items, both lose the code join - `by_item` rewrites the text they share.
    for template in (wikidata.QUERY, wikidata.EXTRA_QUERY):
        body = wikidata.by_item(template, wikidata.ITEM).format(
            values="wd:Q1246", prop=wikidata.ITEM, sep=" | ", current="")
        assert "VALUES ?item { wd:Q1246 }" in body and "?item wdt:" not in body.split("OPTIONAL")[0]


def test_the_two_answers_merge_per_code():
    base = {"RU": {"item": "Q159", "capital": "Moscow"}, "FI": {"item": "Q33"}}
    extra = {"RU": {"item": "Q159", "borders": "Finland | Norway", "area": "17098246 Q712226"},
             "EE": {"item": "Q191", "area": "45339 Q712226"}}
    merged = wikidata.merge(base, extra)
    assert merged["RU"] == {"item": "Q159", "capital": "Moscow", "borders": "Finland | Norway",
                            "area": "17098246 Q712226"}
    assert merged["FI"] == {"item": "Q33"}
    assert merged["EE"]["area"] == "45339 Q712226"
    # Items that somehow differ are shown together rather than one kept silently.
    assert wikidata.merge({"A": {"item": "Q1"}}, {"A": {"item": "Q2"}})["A"]["item"] == "Q1 | Q2"
    assert base["RU"] == {"item": "Q159", "capital": "Moscow"}     # the inputs are not modified


def test_a_batch_asks_both_queries_and_pauses_between(monkeypatch):
    from src import commons

    asked, paused = [], []

    class Answer:
        def __init__(self, bindings):
            self._bindings = bindings

        def json(self):
            return {"results": {"bindings": self._bindings}}

    def fake_get(http, url, params=None, accept=None):
        body = params["query"]
        asked.append("extra" if "P2046" in body else "base")
        if "P2046" in body:
            return Answer([{"code": {"value": "EE"}, "item": {"value": "Q191"},
                            "area": {"value": "45339 Q712226"}}])
        return Answer([{"code": {"value": "EE"}, "item": {"value": "Q191"},
                        "capital": {"value": "Tallinn"}}])

    monkeypatch.setattr(commons, "_get", fake_get)
    found = wikidata.query(["EE"], wikidata.ISO_ALPHA3, session=object(), sleep=paused.append)
    assert asked == ["base", "extra"] and paused == [wikidata.PAUSE_SECONDS]
    assert found == {"EE": {"item": "Q191", "capital": "Tallinn", "area": "45339 Q712226"}}


def test_capitals_by_code_omits_regions_with_none():
    records = [Record(code="A", external="X-1", capital=("Oulu",)),
               Record(code="B", external="X-2")]
    assert wikidata.capitals_by_code(records) == {"A": ("Oulu",)}


def test_the_report_round_trips_and_comes_back_sorted(tmp_path: Path):
    # Written sorted by code, so the same pull twice gives a byte-identical file. The
    # output must be reproducible, and a report that reshuffles is a report whose diff
    # cannot be read.
    original = [
        Record(code="JPN.18_1", external="JP-46", capital=("Kagoshima",),
               status=("prefecture of Japan",), parent=("Japan",), native=("鹿児島県",)),
        Record(code="B", external="X-2"),
    ]
    wikidata.write_report(original, tmp_path)
    loaded = wikidata.load_report(tmp_path)
    assert loaded == sorted(original, key=lambda r: r.code)
    assert [r.code for r in loaded] == ["B", "JPN.18_1"]


def test_an_absent_report_is_empty_rather_than_an_error(tmp_path: Path):
    # `--capitals` reads it opportunistically; the pull is a separate command because it is
    # the only one that touches the network, so its absence is the normal case.
    assert wikidata.load_report(tmp_path) == []


def test_the_report_keeps_our_code_as_the_key(tmp_path: Path):
    # Ours, not theirs. `JP-46` is how we reached it; `JPN.18_1` is what the note is.
    wikidata.write_report([Record(code="JPN.18_1", external="JP-46")], tmp_path)
    payload = json.loads((tmp_path / wikidata.REPORT_FILE).read_text(encoding="utf-8"))
    assert payload["records"][0]["code"] == "JPN.18_1"
    assert payload["records"][0]["external"] == "JP-46"


def test_a_dissolved_item_gives_way_only_to_a_current_one_holding_the_code():
    # Latvia's pre-2021 municipalities keep their codes with no end date on the claim; the item's
    # own P576 is the signal, and only where a current item holds the same code.
    clause = wikidata.current_code("P300")
    assert "wdt:P576 ?dissolved" in clause and "?successor wdt:P300 ?code" in clause
    assert "FILTER NOT EXISTS { ?successor wdt:P576" in clause
    assert wikidata.current_code(wikidata.ITEM) == ""


def test_a_fallback_item_replaces_a_code_that_answered_nothing_or_answered_it_among_several():
    by_code = {
        "ARG.20_1": Record(code="ARG.20_1", external="AR-Z", item=("Q215992", "Q44821")),
        "UA-40": Record(code="UA-40", external="UA-40", item=("Q7525", "Q4456205")),
        "FIN.1_1": Record(code="FIN.1_1", external="FI-01", item=("Q5698",)),
    }
    fallback = {"ARG.20_1": "Q44821", "UA-40": "Q2659239", "FIN.1_1": "Q9", "NP-P4": "Q25104016"}
    retry = wikidata.fallback_joins(by_code, fallback)
    assert set(retry) == {"ARG.20_1", "NP-P4"}
    # A single answer is never second-guessed, and a fallback that is none of several settles nothing.
    assert "FIN.1_1" not in retry and "UA-40" not in retry


def test_every_non_iso_country_joins_on_an_item():
    from src.boundaries import NON_ISO_LEVEL0

    assert NON_ISO_LEVEL0 <= set(wikidata.ITEMS_BY_CODE)


def test_a_fields_values_are_written_in_the_same_order_whatever_order_they_came_in(tmp_path: Path):
    """The service's GROUP_CONCAT order changes between pulls; the report must not."""
    shuffled = [Record(code="NO-32", external="NO-32", item=("Q2", "Q1"),
                       borders=("Viken", "Akershus", "Buskerud"), area=("5894 Q712226", "5891.73 Q712226")),
                Record(code="NO-32", external="NO-32", item=("Q1", "Q2"),
                       borders=("Buskerud", "Viken", "Akershus"), area=("5891.73 Q712226", "5894 Q712226"))]
    written = []
    for n, record in enumerate(shuffled):
        folder = tmp_path / str(n)
        wikidata.write_report([record], folder)
        written.append((folder / wikidata.REPORT_FILE).read_bytes())
    assert written[0] == written[1]
    loaded = wikidata.load_report(tmp_path / "0")[0]
    assert loaded.borders == ("Akershus", "Buskerud", "Viken") and loaded.item == ("Q1", "Q2")
