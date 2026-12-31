"""Deciding what to fetch from Commons, before any network call is made.

The fetch itself is a download. What is worth testing is the selection - which filenames are
set aside, and why - because that is where a hypothetical or superseded flag would otherwise
walk onto a card.
"""

from __future__ import annotations

import json
import re
from types import SimpleNamespace

import pytest

from src import commons, pace
from src import datasets


class Record:
    def __init__(self, flag=(), arms=()):
        self.flag, self.arms = tuple(flag), tuple(arms)


def pick(flag=(), arms=()):
    return commons.candidates({"XXX.1_1": Record(flag, arms)}, ["XXX.1_1"])


def test_one_current_file_is_chosen_under_this_projects_name():
    got = pick(flag=["Flag of Harju.svg"], arms=["Coat of arms of Harju.png"])
    chosen = {c.target: c.filename for c in got if not c.set_aside}
    assert chosen == {"XXX.1_1-f1.svg": "Flag of Harju.svg",
                      "XXX.1_1-e1.png": "Coat of arms of Harju.png"}


def test_the_filename_is_decoded_because_wikidata_percent_encodes_it():
    got = pick(flag=["Flag%20of%20Tiran%C3%AB.svg"])
    assert got[0].filename == "Flag of Tiran\u00eb.svg"


def test_a_hypothetical_flag_is_set_aside():
    # Wikidata names this for a parish that has no flag. A card would teach a thing that
    # does not exist.
    got = pick(flag=["Hypothetical flag of Ordino.svg"])
    assert got[0].set_aside == commons.SET_ASIDE_NOT_CURRENT


def test_a_date_ranged_flag_is_set_aside():
    for name in ("Flag of Fujairah (1952\u20131961).svg", "Flag of Kalkara (1993-2009).svg",
                 "North Sinai Flag (Old).svg"):
        assert pick(flag=[name])[0].set_aside == commons.SET_ASIDE_NOT_CURRENT, name


def test_when_every_candidate_is_superseded_nothing_is_chosen():
    # North Jeolla's five flags are all date-ranged. The honest outcome is no flag, not the
    # least-old one.
    got = pick(flag=[f"Flag of North Jeolla Province ({a}\u2013{b}).svg"
                     for a, b in (("1969", "1987"), ("1987", "1991"), ("2009", "2024"))])
    assert got and all(c.set_aside == commons.SET_ASIDE_NOT_CURRENT for c in got)


def test_several_current_candidates_are_all_set_aside_rather_than_the_first_taken():
    got = pick(flag=["Flag of A.svg", "Flag of A (civil).svg"])
    assert len(got) == 2 and all(c.set_aside == commons.SET_ASIDE_SEVERAL for c in got)


def test_the_filter_and_the_several_rule_compose():
    # One superseded and one current is not "several": the superseded one is set aside
    # for its own reason and the current one is chosen.
    got = pick(flag=["Flag of B (1990-1992).svg", "Flag of B.svg"])
    chosen = [c for c in got if not c.set_aside]
    assert [c.filename for c in chosen] == ["Flag of B.svg"]


def test_a_region_with_no_record_yields_nothing():
    assert commons.candidates({}, ["XXX.1_1"]) == []


def test_credit_arrives_as_html_and_leaves_as_one_line():
    raw = '<a href="//commons.wikimedia.org/wiki/User:X">Some&nbsp;Artist</a>\n<br/>2011'
    assert commons._clean(raw) == "Some Artist 2011"     # a non-breaking space is still a space


def test_the_attribution_table_has_the_shape_assets_media_expects(tmp_path):
    # So a build accepts the staging folder as an assets directory, and a promoted file
    # carries its row unchanged.
    from src import assets

    chosen = [commons.Candidate("XXX.1_1", "flag", "Flag of X.svg")]
    commons.write_sources(tmp_path, chosen, {"Flag of X.svg": {"licence": "CC BY-SA 4.0",
                                                               "credit": "Someone"}})
    table = assets.load_attribution(tmp_path)
    assert "XXX.1_1-f1.svg" in table
    assert table["XXX.1_1-f1.svg"]["licence"] == "CC BY-SA 4.0"


# --- being told to slow down ---------------------------------------------------


class Response:
    def __init__(self, status, retry_after=None):
        self.status_code = status
        self.headers = {"Retry-After": retry_after} if retry_after is not None else {}

    def raise_for_status(self):
        import requests

        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}")


def test_retry_after_in_seconds_is_honoured():
    # A run of 110 requests got 22 answered with 429. That is the service asking for
    # less traffic, and it says how long to wait.
    assert commons.wait_for(Response(429, "7"), attempt=0) == 7.0


def test_without_retry_after_the_wait_backs_off_and_is_capped():
    first = commons.wait_for(Response(429), attempt=0)
    later = commons.wait_for(Response(429), attempt=3)
    assert later > first
    assert commons.wait_for(Response(429), attempt=20) == commons.MAX_WAIT_SECONDS
    assert commons.wait_for(Response(429, "120"), attempt=0) == commons.MAX_WAIT_SECONDS


def test_retry_after_as_a_date_is_waited_for_and_one_already_past_is_the_usual_pause():
    assert 58 <= commons.wait_for(Response(429, http_date(60)), attempt=0) <= 60
    assert commons.wait_for(Response(429, http_date(-60)), attempt=0) == commons.PAUSE_SECONDS


@pytest.mark.parametrize("header", ("121", "99999", "soon"))
def test_an_api_that_asks_for_more_than_two_minutes_ends_the_run_and_is_not_asked_again(header):
    asked = []

    class Http:
        def get(self, url, **k):
            asked.append(url)
            return Response(429, header)

    with pytest.raises(pace.ServerStop, match="example.org answered 429 .Retry-After: " + header):
        commons._get(Http(), "https://example.org/w/api.php", sleep=lambda s: pytest.fail("nothing is waited for"))
    assert len(asked) == 1


def test_a_429_is_retried_and_a_success_after_it_is_returned():
    answers = iter([Response(429, "2"), Response(429, "2"), Response(200)])
    slept = []

    class Http:
        def get(self, *a, **k):
            return next(answers)

    got = commons._get(Http(), "https://example.org", sleep=slept.append)
    assert got.status_code == 200 and slept == [2.0, 2.0]


def test_any_other_error_is_not_retried():
    # A 404 will be a 404 again. Retrying it is a hammer, not patience.
    import pytest
    import requests

    calls = []

    class Http:
        def get(self, *a, **k):
            calls.append(1)
            return Response(404)

    with pytest.raises(requests.HTTPError):
        commons._get(Http(), "https://example.org", sleep=lambda s: None)
    assert len(calls) == 1


def test_the_query_service_overload_codes_are_retried():
    # Measured: the query service answers overload with 502, not only 429.
    answers = iter([Response(502), Response(503), Response(200)])

    class Http:
        def get(self, *a, **k):
            return next(answers)

    assert commons._get(Http(), "https://example.org", sleep=lambda s: None).status_code == 200


# --- what Wikidata's own statement says ----------------------------------------

S = commons.Statement
TODAY = "2026-09-13"


def decide(*statements):
    return {(c.filename, c.set_aside) for c in commons.choose("X.1_1", list(statements), TODAY)}


def chosen_names(*statements):
    return [c.filename for c in commons.choose("X.1_1", list(statements), TODAY)
            if not c.set_aside]


def test_an_end_dated_statement_is_set_aside_even_with_a_clean_filename():
    # The measured case: 34 flags Wikidata dates as ended came through the truthy pull as
    # current. Budapest's arms ended in 1930 and its filename says nothing about it.
    got = commons.choose("HU-BU", [S("arms", "Coa Hungary Town Budapest big.svg",
                                     end="1930-05-28T00:00:00Z")], TODAY)
    assert got[0].set_aside == commons.SET_ASIDE_ENDED
    assert got[0].detail == "1930-05-28"


def test_a_future_end_date_is_still_current():
    got = chosen_names(S("flag", "Flag of X.svg", end="2099-01-01T00:00:00Z"))
    assert got == ["Flag of X.svg"]


def test_an_end_date_that_does_not_parse_is_not_trusted():
    # Wikidata stores dates at varying precision. A statement somebody bothered to end is
    # not one to take on trust because its date is oddly shaped.
    assert chosen_names(S("flag", "Flag of X.svg", end="+1850-00-00")) == []


def test_a_deprecated_statement_is_set_aside():
    assert decide(S("flag", "Flag of X.svg", rank="deprecated")) == {
        ("Flag of X.svg", commons.SET_ASIDE_DEPRECATED)}


def test_a_preferred_statement_is_chosen_over_normal_ones():
    # Wikidata has already chosen. Without this the pair would be "several" and go unfetched.
    got = decide(S("flag", "Flag of X.svg", rank="preferred"),
                 S("flag", "Flag of X civil.svg"))
    assert ("Flag of X.svg", "") in got
    assert ("Flag of X civil.svg", commons.SET_ASIDE_NOT_PREFERRED) in got


def test_one_image_stated_twice_is_one_candidate_not_several():
    got = chosen_names(S("flag", "Flag of X.svg"), S("flag", "Flag of X.svg", start="2001-01-01"))
    assert got == ["Flag of X.svg"]


def test_statements_take_precedence_over_the_truthy_filenames():
    record = Record(flag=["Flag of X.svg"])
    got = commons.candidates({"X.1_1": record}, ["X.1_1"],
                             {"X.1_1": [S("flag", "Flag of X.svg", end="1999-01-01")]}, TODAY)
    assert got[0].set_aside == commons.SET_ASIDE_ENDED


# --- the two filename gaps the measurement found -------------------------------


def test_a_date_connective_in_another_language_is_caught():
    for name in ("Bandera de la Provincia de Madrid hasta 1983.svg",
                 "Flagge bis 1990.svg", "Drapeau jusqu'en 1975.svg",
                 "Bandeira até 1964.svg"):
        assert commons.NOT_CURRENT.search(name), name


def test_a_year_range_without_brackets_is_caught():
    for name in ("Coat of arms of Midlothian District Council 1975-1996.svg",
                 "Ropažu novads COA 2012-2021.svg"):
        assert commons.NOT_CURRENT.search(name), name


def test_a_lone_year_bracketed_or_bare_is_a_version_not_a_date_range():
    # Measured over every candidate the project has seen - the store, the infobox offers and
    # fetch, and the staged files: reading `(2021)` as the start of a range set aside 38
    # filenames, 21 of which the filename rule alone decided, and 20 of those 21 are the
    # current picture. Eleven were for a region with nothing in that role, and a file set
    # aside here never reaches the licence check or the offers list.
    for name in ("Flag of Cusco (2021).svg", "Flag of Busan (2023).svg",
                 "Emblem of Gyeonggi Province (2021).svg",
                 "Coat of arms of Kisela Voda Municipality (2015).svg",
                 "Coat of arms of Trinidad and Tobago (2025).svg",
                 "Escudo de San Salvador (1943).svg",
                 "Coat of arms of North Kalimantan (2021 version).svg"):
        assert not commons.NOT_CURRENT.search(name), name
    # Brackets do not change what a lone year means: Mongolia's `... 2011.svg` is the flag adopted in 2011, and
    # San Salvador's `(1943)` arms are its current ones; neither is set aside.
    for name in ("Mn flag govi-altai aimag 2011.svg", "Escudo de San Salvador (1943).svg"):
        assert not pick(flag=[name])[0].set_aside, name


def test_a_bracketed_year_range_that_closes_is_still_caught():
    # What the check exists for, and it must keep catching all of it - including the en dash
    # Commons uses as often as the hyphen.
    for name in ("Flag of Fujairah (1952-1961).svg", "Flag of Fujairah (1952–1961).svg",
                 "Flag of Afghanistan (1909–1926).svg", "Flag of Somali Region (1994-2008).svg",
                 "Flag 1975-1996.svg", "Hypothetical flag of Ordino.svg"):
        assert commons.NOT_CURRENT.search(name), name


def test_a_range_still_open_to_the_present_is_current():
    # Ruled 2026-10-19 by Jens Nordmark (@nordmarj): these are current pictures; read as a closed
    # range, Laos' and Burkina Faso's would need a person's choice to reach a card.
    for name in ("Flag of Budapest (2011-).svg", "Flag of Syria (2025-).svg",
                 "Emblem of Laos (2025-).svg", "Coat of arms of Burkina Faso (2025-present).svg",
                 "Flag of Qatar (1971–present).svg",
                 "Coat of arms of Honduras (1949–2022, 2026–present).svg"):
        assert not commons.NOT_CURRENT.search(name), name


def test_a_proposal_is_not_current_the_noun_as_well_as_the_participle():
    # `Proposal for Flag of Western Sahara.svg` sits in the store: it says `proposal`, not `proposed`.
    for name in ("Flag proposal for Ordino.svg", "Proposal for Flag of Western Sahara.svg",
                 "Proposal_for_Flag_of_Western_Sahara.svg", "Flag of Kirkuk (proposal).svg",
                 "Kirkuk flag proposals 2.svg", "Flag_proposal2.svg"):
        assert commons.NOT_CURRENT.search(name), name
    # bounded by letters: a longer word that only contains it is somebody's name
    for name in ("Flag of Proposalia.svg", "Coat of arms of Kisela Voda Municipality (2015).svg"):
        assert not commons.NOT_CURRENT.search(name), name


def test_a_french_title_counts_as_its_english_one_does():
    # Ruled 2026-12-09 by Jens Nordmark (@nordmarj). Measured the same day over the 5,611 file names the project
    # knew: 15 newly set aside, every one a French department's flag or arms titled so, and none released.
    for name in ("Proposition de drapeau fr département Bouches-du-Rhône.svg",
                 "Proposition_de_drapeau_pour_le_Var.svg", "Proposition d'armoiries pour l'Ariège.svg",
                 "Drapeau proposé pour le département Puy-de-Dôme.svg", "Bannière proposée.svg",
                 "Drapeau non-officiel fr département Gard.svg", "Blason non-officiel département fr Aude.svg",
                 "Drapeau non officiel.svg"):
        assert commons.NOT_CURRENT.search(name), name
    # `proposition` only before `de` or `d'`, `proposé` only with its accent, and a longer word passes
    for name in ("California Proposition 8 map.svg", "Flag of Propose.svg", "Drapeau de Proposéville.svg",
                 "Drapeau officiel du département.svg", "Blason département fr Moselle.svg"):
        assert not commons.NOT_CURRENT.search(name), name


def test_the_new_patterns_do_not_refuse_ordinary_names():
    # `bis` and `hasta` are ordinary words, Antigua is a country, and a single year is when a
    # flag was adopted. Each needs a year after the connective, or a second year, to count.
    for name in ("Mn flag govi-altai aimag 2011.svg", "Flag of Antigua and Barbuda.svg",
                 "Bandera de Hasta el Final.svg", "Wappen Bischofsheim.svg",
                 "Flag of Oblast 1993 adopted.svg"):
        assert not commons.NOT_CURRENT.search(name), name


# --- what Commons' categories say -----------------------------------------------


def test_a_file_commons_files_as_historical_is_set_aside():
    # Bulgan aimag's flag and emblem pass every other signal; only their category is historical.
    found = [commons.Candidate("MNG.4_1", "flag", "Mn flag bulgan aimag.svg")]
    cats = {"Mn flag bulgan aimag.svg": ["SVG historical flags of provinces of Mongolia",
                                         "Flags of Bulgan Province"]}
    got = commons.apply_categories(found, cats)[0]
    assert got.set_aside == commons.SET_ASIDE_CATEGORY
    assert "historical" in got.detail


def test_a_fictional_flags_category_is_caught_without_matching_special():
    found = [commons.Candidate("CRI.7_1", "flag", "Bandera.svg"),
             commons.Candidate("HKG", "flag", "Flag of Hong Kong.svg")]
    cats = {"Bandera.svg": ["SVG special or fictional flags"],
            "Flag of Hong Kong.svg": ["Flags of special administrative regions of China"]}
    got = {c.filename: c.set_aside for c in commons.apply_categories(found, cats)}
    assert got["Bandera.svg"] == commons.SET_ASIDE_CATEGORY
    assert got["Flag of Hong Kong.svg"] == ""


@pytest.mark.parametrize("category", [
    # Every one of these would set aside a current flag or arms.
    "SVG flags of former colonies of the United Kingdom",          # six Australian states
    "Coats of arms of former colonies of the United Kingdom",      # Fiji, Tuvalu, Newfoundland
    "SVG coats of arms of historical regions of Finland",          # Satakunta, Aland
    "Flags of special administrative regions of China",
])
def test_a_word_describing_the_place_rather_than_the_image_is_not_a_signal(category):
    assert not commons.NOT_CURRENT_CATEGORY.search(category), category


@pytest.mark.parametrize("category", [
    "SVG historical flags of provinces of Mongolia",     # Bulgan - the catch this exists for
    "Historical coats of arms of provinces of Mongolia",
    "SVG historical provincial flags of Thailand",       # one word between
    "SVG historical national flags of Canada",
    "SVG special or fictional flags",
    "Proposed flags of Asia",
    "Chatham Islands Flag (unofficial)",                 # the bracketed form
    "Hypothetical emblems",
    "Former seals of Ohio",
    "Proposals for municipality flags of East Timor 2014",   # the noun (2026-10-19)
    "Proposal flags of Kirkuk",
    "Flag proposals of Wales",
    "Flag (proposal)",
])
def test_a_word_describing_the_image_is_still_a_signal(category):
    assert commons.NOT_CURRENT_CATEGORY.search(category), category


def category_aside(code, name, category="SVG historical flags of Iceland"):
    return commons.Candidate(code, "flag", name, commons.SET_ASIDE_CATEGORY, category)


def test_wikidata_and_the_infobox_together_outweigh_one_category():
    # Denmark's flag is filed among Iceland's historical flags. Wikidata names it and English
    # Wikipedia's infobox shows it: two sources against a category about another place.
    found = [category_aside("DNK", "Flag of Denmark.svg")]
    got = commons.apply_corroboration(found, {("DNK", "flag", "Flag_of_Denmark.svg")})[0]
    assert got.set_aside == "" and got.detail == ""


def test_corroboration_follows_a_commons_redirect_on_either_side():
    found = [category_aside("ARG.13_1", "Bandera de la Provincia de Mendoza.svg")]
    shown = {("ARG.13_1", "flag", "Flag of Mendoza Province, Argentina.svg")}
    redirects = {"Flag of Mendoza Province, Argentina.svg":
                 "Bandera de la Provincia de Mendoza.svg"}
    assert commons.apply_corroboration(found, shown)[0].set_aside       # not without it
    assert commons.apply_corroboration(found, shown, redirects)[0].set_aside == ""


def test_corroboration_takes_back_only_a_category_and_only_the_same_file():
    ended = commons.Candidate("MNG.16_1", "flag", "Orkhon.svg", commons.SET_ASIDE_ENDED, "2024")
    several = commons.Candidate("GBR", "flag", "Flag (1-2).svg", commons.SET_ASIDE_SEVERAL)
    other_file = category_aside("GBR", "Flag (3-5).svg")
    other_region = category_aside("NLD", "Flag of Denmark.svg")
    shown = {("MNG.16_1", "flag", "Orkhon.svg"), ("GBR", "flag", "Flag (1-2).svg"),
             ("DNK", "flag", "Flag of Denmark.svg")}
    got = commons.apply_corroboration([ended, several, other_file, other_region], shown)
    assert [c.set_aside for c in got] == [commons.SET_ASIDE_ENDED, commons.SET_ASIDE_SEVERAL,
                                          commons.SET_ASIDE_CATEGORY, commons.SET_ASIDE_CATEGORY]


def test_a_file_commons_publishes_no_licence_for_is_not_staged():
    # Quebec's arms: named by Wikidata and shown by Wikipedia, and no licence template at all.
    found = [commons.Candidate("CAN.11_1", "arms", "Coat of arms of Quebec (without crown).svg"),
             commons.Candidate("CAN.11_1", "flag", "Flag of Quebec.svg")]
    licences = {"Coat of arms of Quebec (without crown).svg": {"licence": "", "credit": "Louloumra59"},
                "Flag of Quebec.svg": {"licence": "Public domain", "credit": ""}}
    got = commons.apply_licences(found, licences)
    assert [c.set_aside for c in got] == [commons.SET_ASIDE_NO_LICENCE, ""]
    assert got[0].detail == "credited to Louloumra59"
    assert [(code, role) for code, role, _ in commons.gaps(got)] == [("CAN.11_1", "arms")]


def test_a_file_commons_did_not_answer_for_is_not_staged_either():
    # A deleted or renamed file has no metadata at all; it cannot carry a licence trail.
    got = commons.apply_licences([commons.Candidate("X", "flag", "Gone.svg")], {})
    assert got[0].set_aside == commons.SET_ASIDE_NO_LICENCE


QC_CHOICE = {("CAN.11_1", "arms"): ("Coat of arms of Quebec (de facto).svg", "licensed")}


def test_a_chosen_file_replaces_what_wikidata_named():
    found = [commons.Candidate("CAN.11_1", "arms", "Coat of arms of Quebec (without crown).svg"),
             commons.Candidate("CAN.11_1", "flag", "Flag of Quebec.svg")]
    got = commons.apply_choices(found, QC_CHOICE, ["CAN.11_1"])
    assert [(c.role, c.filename, c.set_aside) for c in got] == [
        ("arms", "Coat of arms of Quebec (without crown).svg", commons.SET_ASIDE_CHOSEN_OTHER),
        ("flag", "Flag of Quebec.svg", ""),
        ("arms", "Coat of arms of Quebec (de facto).svg", "")]
    assert got[2].target == "CAN.11_1-e1.svg"


def test_a_choice_outranks_a_mechanical_set_aside_of_the_same_file():
    found = [commons.Candidate("CAN.11_1", "arms", "Coat_of_arms_of_Quebec_(de_facto).svg",
                               commons.SET_ASIDE_CATEGORY, "Historical coats of arms")]
    got = commons.apply_choices(found, QC_CHOICE, ["CAN.11_1"])
    assert len(got) == 1 and got[0].set_aside == ""


def test_a_choice_outside_the_countries_being_fetched_is_left_alone():
    assert commons.apply_choices([], QC_CHOICE, ["EE-37"]) == []


def test_a_chosen_file_still_needs_a_licence():
    got = commons.apply_licences(commons.apply_choices([], QC_CHOICE, ["CAN.11_1"]), {})
    assert got[0].set_aside == commons.SET_ASIDE_NO_LICENCE


def test_the_choices_file_reports_every_problem_at_once(tmp_path):
    path = tmp_path / "choices.tsv"
    path.write_text("code\tfield\tfile\twhy\n"
                    "CAN.11_1\temblem1\tCoat_of_arms_of_Quebec_%28de_facto%29.svg\tx\n"
                    "CAN.11_1\temblem1\tOther.svg\tagain\n"
                    "CAN.9_1\tflag2\tFlag.svg\t\n"
                    "CAN.8_1\tflag1\t\t\n", encoding="utf-8")
    with pytest.raises(commons.ChoicesError) as excinfo:
        commons.load_choices(path)
    assert len(excinfo.value.problems) == 3


def test_a_choice_marks_its_attribution_row_as_a_persons(tmp_path):
    from src import assets

    chosen = [commons.Candidate("CAN.11_1", "arms", "Coat of arms of Quebec (de facto).svg"),
              commons.Candidate("CAN.11_1", "flag", "Flag of Quebec.svg")]
    commons.write_sources(tmp_path, chosen, {}, ["CAN.11_1"], {("CAN.11_1", "arms")})
    table = assets.load_attribution(tmp_path)
    assert table["CAN.11_1-e1.svg"]["note"] == commons.CHOSEN_NOTE
    assert table["CAN.11_1-f1.svg"]["note"] == commons.SOURCES_NOTE


def test_categories_never_revive_a_file_already_set_aside():
    found = [commons.Candidate("X", "flag", "a.svg", commons.SET_ASIDE_ENDED, "1990-01-01")]
    got = commons.apply_categories(found, {"a.svg": []})[0]
    assert got.set_aside == commons.SET_ASIDE_ENDED


# --- nothing dropped silently -----------------------------------------------------


def test_a_region_with_nothing_chosen_is_a_gap():
    found = [commons.Candidate("MNG.4_1", "flag", "a.svg", commons.SET_ASIDE_CATEGORY)]
    assert [(c, r) for c, r, _ in commons.gaps(found)] == [("MNG.4_1", "flag")]


def test_a_set_aside_candidate_beside_a_chosen_one_is_not_a_gap():
    # The 1990 flag next to the current one is history, not a question.
    found = [commons.Candidate("X", "flag", "old.svg", commons.SET_ASIDE_ENDED),
             commons.Candidate("X", "flag", "new.svg")]
    assert commons.gaps(found) == []


# --- two failures a mass download would hit -----------------------------------


def test_prune_removes_a_staged_file_no_longer_chosen(tmp_path):
    # The build finds assets by name, so a stale file would reach a card, as Bulgan's would.
    for name in ("MNG.4_1-f1.svg", "MNG.4_1-e1.svg", "MNG.5_1-f1.svg", "EE-37-f1.svg"):
        (tmp_path / name).write_text("<svg/>", encoding="utf-8")
    (tmp_path / "sources.tsv").write_text("file\n", encoding="utf-8")
    keep = [commons.Candidate("MNG.5_1", "flag", "Flag.svg")]
    removed = {p.name for p in commons.prune(tmp_path, ["MNG.4_1", "MNG.5_1"], keep)}
    assert removed == {"MNG.4_1-f1.svg", "MNG.4_1-e1.svg"}
    left = {p.name for p in tmp_path.iterdir()}
    assert {"MNG.5_1-f1.svg", "EE-37-f1.svg", "sources.tsv"} <= left   # other codes untouched


def test_the_attribution_table_is_merged_across_runs_not_overwritten(tmp_path):
    # Rewritten per run, fetching Lithuania would delete Estonia's rows, and the build refuses an
    # asset with no row - so Estonia's flags would stop building.
    from src import assets

    commons.write_sources(tmp_path, [commons.Candidate("EE-37", "flag", "Harju.svg")], {},
                          ["EE-37"])
    commons.write_sources(tmp_path, [commons.Candidate("LTU.1_1", "flag", "Alytus.svg")], {},
                          ["LTU.1_1"])
    assert {"EE-37-f1.svg", "LTU.1_1-f1.svg"} <= set(assets.load_attribution(tmp_path))


def test_rerunning_a_code_replaces_its_rows_rather_than_duplicating_them(tmp_path):
    commons.write_sources(tmp_path, [commons.Candidate("EE-37", "flag", "Old.svg")], {},
                          ["EE-37"])
    commons.write_sources(tmp_path, [commons.Candidate("EE-37", "flag", "New.png")], {},
                          ["EE-37"])
    rows = (tmp_path / "sources.tsv").read_text(encoding="utf-8-sig").splitlines()
    assert [r.split("\t")[0] for r in rows[1:]] == ["EE-37-f1.png"]


def test_the_report_merges_by_code_too(tmp_path):
    commons.write_report([commons.Candidate("EE-37", "flag", "a.svg")], tmp_path, ["EE-37"])
    commons.write_report([commons.Candidate("LTU.1_1", "flag", "b.svg")], tmp_path,
                         ["LTU.1_1"])
    rows = json.loads((tmp_path / commons.REPORT_FILE).read_text(encoding="utf-8"))["rows"]
    assert {r["code"] for r in rows} == {"EE-37", "LTU.1_1"}


# --- a rejection lasts beyond the next fetch --------------------------------------


def test_a_file_the_infobox_comparison_rejected_is_not_chosen_again():
    # Without this, rejecting retroactively lasts exactly until the next fetch, which chooses
    # the same file from the same Wikidata statement and downloads it back.
    found = [commons.Candidate("MNG.16_1", "flag", "Orkhon_Aimag_Flag.svg"),
             commons.Candidate("MNG.5_1", "flag", "Mn flag darkhan uul aymag.svg")]
    rejected = {("MNG.16_1", "flag", "Orkhon Aimag Flag.svg")}
    got = {c.code: c.set_aside for c in commons.apply_rejections(found, rejected)}
    assert got == {"MNG.16_1": commons.SET_ASIDE_REJECTED, "MNG.5_1": ""}


def test_a_rejection_leaves_a_gap_so_the_region_is_still_asked_about():
    found = commons.apply_rejections(
        [commons.Candidate("MNG.16_1", "flag", "Orkhon Aimag Flag.svg")],
        {("MNG.16_1", "flag", "Orkhon Aimag Flag.svg")})
    assert [(c, r) for c, r, _ in commons.gaps(found)] == [("MNG.16_1", "flag")]


def test_a_rejection_is_specific_to_its_region_and_role():
    found = [commons.Candidate("MNG.16_1", "arms", "Orkhon Aimag Flag.svg")]
    rejected = {("MNG.16_1", "flag", "Orkhon Aimag Flag.svg")}
    assert commons.apply_rejections(found, rejected)[0].set_aside == ""


def test_the_store_keeps_set_aside_files_and_merges_its_index(tmp_path, monkeypatch):
    from src import commons

    monkeypatch.setattr(commons, "FILE_PAUSE_SECONDS", 0)
    found = [commons.Candidate("NO-31", "flag", "Flag of Østfold.svg"),
             commons.Candidate("NO-31", "flag", "Flag of Østfold (1958).svg", set_aside="the filename says it is not current")]
    licences = {n.filename: {"licence": "Public domain", "credit": "x"} for n in found}
    session = Upload(["Flag of Østfold.svg", "Flag of Østfold (1958).svg", "Akershus våpen.svg"])
    commons.PAUSE_SECONDS, pause = 0, commons.PAUSE_SECONDS
    try:
        downloaded, present, failed = commons.store(found, tmp_path, session, licences, "2026-09-14")
        assert (downloaded, present, failed) == (2, 0, [])
        assert (tmp_path / "Flag_of_Østfold_(1958).svg").exists()
        # A second country's run keeps the first's rows; a rerun downloads nothing again.
        other = [commons.Candidate("NO-32", "arms", "Akershus våpen.svg")]
        commons.store(other, tmp_path, session, {"Akershus våpen.svg": {}}, "2026-09-14")
        asked = len(session.asked)
        assert commons.store(found, tmp_path, session, licences, "2026-09-14")[:2] == (0, 2)
        assert len(session.asked) == asked
    finally:
        commons.PAUSE_SECONDS = pause
    rows = (tmp_path / commons.STORE_INDEX).read_text(encoding="utf-8-sig").splitlines()
    assert len(rows) == 4 and any("not current" in r for r in rows)


def test_an_official_seal_is_the_secondary_emblem_whether_or_not_arms_exist():
    from src import commons
    from src.commons import Statement

    found = commons.choose("THA.20_1", [Statement("flag", "Flag of Lamphun.svg"),
                                        Statement("seal", "Seal Lamphun.png")], "2026-09-14")
    found += commons.choose("US-OH", [Statement("arms", "Coat of arms of Ohio.svg"),
                                      Statement("seal", "Seal of Ohio.svg")], "2026-09-14")
    result = {(c.code, c.filename): c for c in commons.apply_seals(found)}
    for key in (("THA.20_1", "Seal Lamphun.png"), ("US-OH", "Seal of Ohio.svg")):
        seal = result[key]
        assert (seal.role, seal.set_aside, seal.detail) == ("seal", "", commons.SEAL_DETAIL)
        assert seal.target == f"{key[0]}-e2.{key[1].rsplit('.', 1)[1].lower()}"
    assert result[("US-OH", "Coat of arms of Ohio.svg")].target == "US-OH-e1.svg"
    # A region without a seal is not a gap to ask about.
    assert all(role != "seal" for _, role, _ in commons.gaps(commons.apply_seals(found)))
    assert commons.FIELD_ROLE["emblem2"] == "seal" and commons.FIELD_ROLE["emblem1"] == "arms"


def test_a_logo_filed_as_a_seal_is_not_one():
    from src import commons
    from src.commons import Statement

    [logo] = commons.choose("X.1_1", [Statement("seal", "Logo of X Province.svg")], "2026-09-14")
    assert logo.set_aside == commons.SET_ASIDE_LOGO


def test_a_dated_seal_is_set_aside_like_any_other_file():
    from src import commons
    from src.commons import Statement

    [seal] = commons.choose("X.1_1", [Statement("seal", "Seal of X (1950-1990).svg")], "2026-09-14")
    assert seal.set_aside == commons.SET_ASIDE_NOT_CURRENT


def test_a_staged_file_is_fetched_again_when_another_file_is_chosen_for_its_name(tmp_path, monkeypatch):
    from src import commons
    from src.commons import Candidate

    (tmp_path / "ECU.16_1-e1.svg").write_bytes(b"tungurahua")
    (tmp_path / "ECU.17_1-e1.svg").write_bytes(b"right already")
    (tmp_path / "sources.tsv").write_text(
        "file\tsource\n"
        "ECU.16_1-e1.svg\thttps://commons.wikimedia.org/wiki/File:Coat_of_arms_of_Tungurahua.svg\n"
        "ECU.17_1-e1.svg\thttps://commons.wikimedia.org/wiki/File:Coat_of_arms_of_Pastaza.svg\n", encoding="utf-8")
    fetched = []

    class Response:
        content = b"napo"

    monkeypatch.setattr(commons, "addresses", lambda names, *a: {n: ON_SERVER + n.replace(" ", "_") for n in names})
    monkeypatch.setattr(commons.FileServer, "allowed", lambda self, url: True)
    monkeypatch.setattr(commons, "_get", lambda http, url, **kw: fetched.append(url) or Response())
    monkeypatch.setattr(commons, "PAUSE_SECONDS", 0)
    commons.fetch([Candidate("ECU.16_1", "arms", "Coat of arms of Napo.svg"),
                   Candidate("ECU.17_1", "arms", "Coat of arms of Pastaza.svg")], tmp_path)
    assert (tmp_path / "ECU.16_1-e1.svg").read_bytes() == b"napo"
    assert (tmp_path / "ECU.17_1-e1.svg").read_bytes() == b"right already"
    assert fetched == [ON_SERVER + "Coat_of_arms_of_Napo.svg"]


ON_SERVER = "https://upload.wikimedia.org/wikipedia/commons/a/ab/"


class Upload:
    """Commons, English Wikipedia and the file server, as :func:`commons._get` asks them."""

    status_code = 200
    headers: dict = {}

    def __init__(self, commons_files=(), english_files=(), renamed=None, robots="User-agent: *\nDisallow: /wikipedia/commons/archive/"):
        self.files = {commons.API: set(commons_files), commons.EN_API: set(english_files)}
        self.renamed, self.robots, self.asked = renamed or {}, robots, []

    def get(self, url, params=None, headers=None, timeout=None):
        self.asked.append(url)
        answer = Upload.__new__(Upload)
        if url in self.files:
            wiki = "commons" if url == commons.API else "en"
            titles = [t.removeprefix("File:").replace("_", " ") for t in params["titles"].split("|")]
            now = {t: self.renamed.get(t, t) for t in titles}
            pages = {str(n): {"title": "File:" + t} | ({"imageinfo": [{"url": f"https://upload.wikimedia.org/wikipedia/{wiki}/1/12/"
                     + t.replace(" ", "_") + "?utm_source=x"}]} if t in self.files[url] else {"missing": ""})
                     for n, t in enumerate(now.values())}
            answer.payload = {"query": {"pages": pages, "redirects": [{"from": "File:" + a, "to": "File:" + b}
                                                                         for a, b in now.items() if a != b]}}
        else:
            answer.content = (self.robots if url.endswith("/robots.txt") else url).encode()
        return answer

    def json(self):
        return self.payload

    def raise_for_status(self):
        return None


def test_a_files_bytes_come_from_the_file_server_at_the_address_the_api_gives(tmp_path, monkeypatch):
    # Ruled 2026-12-29 by Jens Nordmark (@nordmarj): the wikis' /wiki/Special: pages are never asked.
    from src.commons import Candidate

    monkeypatch.setattr(commons.time, "sleep", lambda seconds: None)
    web = Upload(["A.svg", "New name.svg"], ["Local.png"], {"Old name.svg": "New name.svg"})
    got = commons.fetch([Candidate("X", "flag", "A.svg"), Candidate("Y", "flag", "Old name.svg"),
                         Candidate("Z", "arms", "Local.png"), Candidate("Q", "arms", "Nowhere.png")], tmp_path, web)
    assert (tmp_path / "X-f1.svg").read_bytes() == b"https://upload.wikimedia.org/wikipedia/commons/1/12/A.svg"
    assert (tmp_path / "Y-f1.svg").read_bytes() == b"https://upload.wikimedia.org/wikipedia/commons/1/12/New_name.svg"
    assert (tmp_path / "Z-e1.png").read_bytes() == b"https://upload.wikimedia.org/wikipedia/en/1/12/Local.png"
    assert [(c.code, why) for c, why in got.failed] == [("Q", commons.NO_SUCH_FILE)]
    assert web.asked.count("https://upload.wikimedia.org/robots.txt") == 1
    assert web.asked.index("https://upload.wikimedia.org/robots.txt") < web.asked.index(
        "https://upload.wikimedia.org/wikipedia/commons/1/12/A.svg")


def test_an_old_version_another_host_and_a_special_page_are_refused(monkeypatch):
    monkeypatch.setattr(commons.time, "sleep", lambda seconds: None)
    for url in ("https://upload.wikimedia.org/wikipedia/commons/archive/1/12/20200101000000%21A.svg",
                "https://upload.wikimedia.org/wikipedia/en/archive/1/12/20200101000000%21A.svg",
                "https://commons.wikimedia.org/wiki/File:A.svg", "http://upload.wikimedia.org/wikipedia/commons/1/12/A.svg"):
        with pytest.raises(PermissionError):
            commons.FileServer(Upload()).read(url)
    web = Upload()
    for url in ("https://commons.wikimedia.org/wiki/Special:FilePath/A.svg", "https://en.wikipedia.org/wiki/Special%3AFilePath/A.svg"):
        with pytest.raises(PermissionError):
            commons._get(web, url)
    assert web.asked == []
    with pytest.raises(PermissionError):
        commons.FileServer(Upload(robots="User-agent: *\nDisallow: /")).read("https://upload.wikimedia.org/wikipedia/commons/1/12/A.svg")


class Server:
    """The file server, answering its files from a list of ``(status, Retry-After)`` or exceptions, then 200s; with
    a clock that only a sleep moves, one second a request."""

    def __init__(self, monkeypatch, *answers, robots=b"User-agent: *\nDisallow: /wikipedia/commons/archive/\n"):
        self.answers, self.robots, self.now, self.asked = list(answers), robots, 1000.0, []
        monkeypatch.setattr(pace, "time", SimpleNamespace(monotonic=lambda: self.now, sleep=self.sleep))
        monkeypatch.setattr(commons, "FILE_PACE", pace.Pace(commons.FILE_SERVER))

    def sleep(self, seconds):
        self.now += seconds

    def get(self, url, **kwargs):
        import requests

        self.asked.append((self.now, url.rsplit("/", 1)[1]))
        self.now += 1
        answer = requests.Response()
        answer.status_code, answer._content = 200, self.robots if url.endswith("/robots.txt") else b"bytes"
        if self.answers and not url.endswith("/robots.txt"):
            said = self.answers.pop(0)
            if isinstance(said, Exception):
                raise said
            answer.status_code = said[0]
            if said[1]:
                answer.headers["Retry-After"] = said[1]
        return answer

    def gaps(self):
        """The seconds from the end of each request to the start of the next."""
        return [b - a - 1 for (a, _), (b, _) in zip(self.asked, self.asked[1:])]


def http_date(seconds, zone="GMT"):
    from datetime import datetime, timedelta, timezone

    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).strftime(f"%a, %d %b %Y %H:%M:%S {zone}")


def test_the_file_server_is_asked_at_one_pace_by_every_caller_in_the_process(monkeypatch):
    web = Server(monkeypatch)
    first, second = commons.FileServer(web), commons.FileServer(web)
    for server, name in ((first, "A.svg"), (second, "B.svg"), (first, "C.svg")):
        assert server.read(ON_SERVER + name) == b"bytes"
    assert [name for _, name in web.asked] == ["robots.txt", "A.svg", "robots.txt", "B.svg", "C.svg"]
    assert web.gaps() == [commons.FILE_PAUSE_SECONDS] * 4 and commons.FILE_PAUSE_SECONDS >= 4
    slow = Server(monkeypatch, robots=b"User-agent: *\nCrawl-delay: 20\n")
    server = commons.FileServer(slow)
    server.read(ON_SERVER + "A.svg")
    server.read(ON_SERVER + "B.svg")
    assert slow.gaps()[1:] == [20]


@pytest.mark.parametrize("status", (429, 503))
def test_the_pause_the_file_server_asks_for_is_waited_out(monkeypatch, status):
    for header, least, most in (("90", 90, 90), ("120", 120, 120), ("1", 4, 4), ("0", 4, 4), ("", 10, 10),
                                (http_date(60), 58, 60), (http_date(60, "-0000"), 58, 60), (http_date(-60), 4, 4)):
        web = Server(monkeypatch, (status, header))
        assert commons.FileServer(web).read(ON_SERVER + "A.svg") == b"bytes"
        assert [name for _, name in web.asked] == ["robots.txt", "A.svg", "A.svg"]
        assert least <= web.gaps()[1] <= most, header


@pytest.mark.parametrize("header", ("121", "3600", http_date(3600), "soon"))
def test_a_pause_over_two_minutes_ends_the_run_and_nothing_more_is_asked(monkeypatch, tmp_path, header):
    from src.commons import Candidate

    web = Server(monkeypatch, (429, header))
    monkeypatch.setattr(commons, "addresses", lambda names, *a: {n: ON_SERVER + n for n in names})
    with pytest.raises(pace.ServerStop, match="Retry-After: .*at most 120 s"):
        commons.fetch([Candidate("X", "flag", "A.svg"), Candidate("Y", "flag", "B.svg")], tmp_path, web)
    with pytest.raises(pace.ServerStop):                      # nor by another caller later in the process
        commons.FileServer(web).read(ON_SERVER + "C.svg")
    assert [name for _, name in web.asked] == ["robots.txt", "A.svg"]


def test_a_second_refusal_in_a_row_ends_the_run_and_an_answer_between_two_does_not(monkeypatch):
    web = Server(monkeypatch, (429, "5"), (503, "5"))
    with pytest.raises(pace.ServerStop, match="refusal 2 in a row"):
        commons.FileServer(web).read(ON_SERVER + "A.svg")
    assert len(web.asked) == 3
    web = Server(monkeypatch, (429, "5"), (200, ""), (429, "5"), (200, ""))
    server = commons.FileServer(web)
    assert server.read(ON_SERVER + "A.svg") == server.read(ON_SERVER + "B.svg") == b"bytes"


def test_a_file_that_is_not_there_is_that_files_failure_alone(monkeypatch):
    import requests

    web = Server(monkeypatch, (404, ""))
    server = commons.FileServer(web)
    with pytest.raises(requests.HTTPError):
        server.read(ON_SERVER + "A.svg")
    assert server.read(ON_SERVER + "B.svg") == b"bytes"
    assert web.gaps() == [4, 4]


def test_a_wildcard_rule_of_the_file_servers_robots_txt_is_obeyed(monkeypatch):
    web = Server(monkeypatch, robots=b"User-agent: *\nDisallow: /*.tif$\n")
    server = commons.FileServer(web)
    with pytest.raises(PermissionError):
        server.read(ON_SERVER + "A.tif")
    assert server.read(ON_SERVER + "A.svg") == b"bytes"


def test_no_module_asks_a_wikis_special_page():
    # The one address left is `pronunciation.FILE_PATH`: the prefix a recording's value carries in Wikidata's
    # answers, cut off to read the file's name and never requested.
    import ast

    found = {}
    for path in sorted(Path(commons.__file__).parent.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        prose = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in prose \
                    and re.search(r"(/wiki/|title=)Special(:|%3A)", node.value, re.IGNORECASE):
                found.setdefault(path.name, []).append(node.value)
    assert found == {"pronunciation.py": ["http://commons.wikimedia.org/wiki/Special:FilePath/"]}
    source = (Path(commons.__file__).parent / "pronunciation.py").read_text(encoding="utf-8")
    assert not re.search(r"(?:get|request|open)\([^\n]*\bFILE_PATH\b", source)


# --- two provenances in one staging folder ---------------------------------------
#
# `data/commons/` holds files Wikidata named and files only an English
# Wikipedia infobox named. A fetch that knows nothing about the second kind must leave them,
# and their attribution rows, exactly where they are.

import csv  # noqa: E402
import io  # noqa: E402
from pathlib import Path  # noqa: E402

from src.infobox import INFOBOX_MARKER, INFOBOX_NOTE  # noqa: E402


def infobox_row(name: str) -> list[str]:
    note = INFOBOX_NOTE.format(citation="wiki:en:1@2", article="Bungoma County")
    return [name, "https://commons.wikimedia.org/wiki/File:Flag_of_Bungoma_County.gif",
            "CC BY-SA 4.0", "someone", note, ""]


def staging(tmp_path: Path, rows: list[list[str]]) -> Path:
    with io.open(tmp_path / "sources.tsv", "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh, delimiter="\t", lineterminator="\n")
        writer.writerow(commons.SOURCES_COLUMNS)
        for row in rows:
            writer.writerow(row)
            (tmp_path / row[0]).write_text("x", encoding="utf-8")
    return tmp_path


def test_pruning_a_country_leaves_a_file_another_path_staged(tmp_path):
    # KE-03 has a Wikidata emblem and an infobox flag. A Wikidata fetch that no longer chooses
    # anything for KE-03 must not take the flag with it.
    staging(tmp_path, [infobox_row("KE-03-f1.gif"),
                       ["KE-03-e1.svg", "https://commons.wikimedia.org/wiki/File:A.svg",
                        "PD", "", commons.SOURCES_NOTE, ""]])
    removed = commons.prune(tmp_path, ["KE-03"], [])
    assert [p.name for p in removed] == ["KE-03-e1.svg"]
    assert (tmp_path / "KE-03-f1.gif").exists()


def test_pruning_a_country_leaves_a_file_a_category_search_staged(tmp_path):
    # MH-ARN's flag was found in its Commons category (2026-09-27);
    # Wikidata names none, so a later `--fetch-commons MHL` would otherwise delete it.
    note = (f"{commons.CATEGORY_SEARCH_MARKER} of 2026-09-27 (Category:Arno Atoll); "
            "FOTW https://www.crwflags.com/fotw/flags/mh-arn.html")
    staging(tmp_path, [["MH-ARN-f1.svg", "https://commons.wikimedia.org/wiki/File:Flag_of_Arno_Atoll.svg",
                        "CC BY 4.0", "", note, ""]])
    assert commons.prune(tmp_path, ["MH-ARN"], []) == []
    commons.write_sources(tmp_path, [], {}, codes=["MH-ARN"])
    assert set(commons.load_attribution_rows(tmp_path)) == {"MH-ARN-f1.svg"}


def test_pruning_a_country_leaves_a_file_staged_from_another_wikis_infobox(tmp_path):
    # NA-KA's arms are a German Wikipedia upload tagged PD-Amtliches Werk, staged by hand on the
    # ruling of 2026-10-19 by Jens Nordmark (@nordmarj). Wikidata names none, so a later `--fetch-commons NAM` would
    # otherwise delete the file and its row.
    note = (f"fetched from German Wikipedia's infobox (param `Wappen`, wiki:de:313218@266285468), "
            f"{commons.OTHER_WIKI_MARKER} of 2026-10-19")
    staging(tmp_path, [["NA-KA-e1.gif", "https://de.wikipedia.org/wiki/Datei:Wappen_Karas_Regional_Council.gif",
                        "PD-Amtliches Werk (German law)", "Karas Regional Council", note, ""],
                       ["NA-KA-f1.svg", "https://commons.wikimedia.org/wiki/File:A.svg",
                        "PD", "", commons.SOURCES_NOTE, ""]])
    removed = commons.prune(tmp_path, ["NA-KA"], [])
    assert [p.name for p in removed] == ["NA-KA-f1.svg"]
    assert (tmp_path / "NA-KA-e1.gif").exists()
    commons.write_sources(tmp_path, [], {}, codes=["NA-KA"])
    assert set(commons.load_attribution_rows(tmp_path)) == {"NA-KA-e1.gif"}


def test_a_chosen_file_a_category_search_staged_keeps_one_row(tmp_path):
    # Bermuda's town flags (2026-09-28): a person's choice of a file only a category search found.
    # The refetch chooses it again; the marked row stays and no second row is written for it.
    source = "https://commons.wikimedia.org/wiki/File:Flag_of_Hamilton%2C_Bermuda.svg"
    note = f"{commons.CHOSEN_NOTE}; {commons.CATEGORY_SEARCH_MARKER} (Category:Hamilton, Bermuda)"
    staging(tmp_path, [["BMU.3_1-f1.svg", source, "CC BY-SA 4.0", "Vexald", note, ""]])
    chosen = commons.Candidate("BMU.3_1", "flag", "Flag of Hamilton, Bermuda.svg")
    licences = {chosen.filename: {"licence": "CC BY-SA 4.0", "credit": "Vexald"}}
    commons.write_sources(tmp_path, [chosen], licences, ["BMU.3_1"], {("BMU.3_1", "flag")})
    lines = (tmp_path / "sources.tsv").read_text(encoding="utf-8-sig").splitlines()
    assert [line.split("\t")[0] for line in lines[1:]] == ["BMU.3_1-f1.svg"]
    assert commons.load_attribution_rows(tmp_path)["BMU.3_1-f1.svg"]["note"] == note
    # A different file chosen under the same name is this run's: its row replaces the marked one.
    other = commons.Candidate("BMU.3_1", "flag", "Other flag.svg")
    commons.write_sources(tmp_path, [other], {}, ["BMU.3_1"], {("BMU.3_1", "flag")})
    rows = commons.load_attribution_rows(tmp_path)
    assert list(rows) == ["BMU.3_1-f1.svg"] and rows["BMU.3_1-f1.svg"]["note"] == commons.CHOSEN_NOTE


def test_rewriting_a_country_keeps_the_other_paths_attribution_row(tmp_path):
    # The build refuses an asset with no attribution row, so dropping the row would break the
    # card as surely as deleting the file.
    staging(tmp_path, [infobox_row("KE-03-f1.gif"),
                       ["KE-03-e1.svg", "https://commons.wikimedia.org/wiki/File:A.svg",
                        "PD", "", commons.SOURCES_NOTE, ""]])
    commons.write_sources(tmp_path, [], {}, codes=["KE-03"])
    rows = commons.load_attribution_rows(tmp_path)
    assert set(rows) == {"KE-03-f1.gif"}
    assert INFOBOX_MARKER in rows["KE-03-f1.gif"]["note"]


def test_attribution_rows_merge_by_file_not_by_code(tmp_path):
    # `write_sources` replaces per code, which is right for a fetch deciding every role of a
    # region at once and wrong for one filling a single empty slot.
    staging(tmp_path, [["KE-03-e1.svg", "https://commons.wikimedia.org/wiki/File:A.svg",
                        "PD", "", commons.SOURCES_NOTE, ""]])
    commons.add_sources(tmp_path, [dict(zip(commons.SOURCES_COLUMNS, infobox_row("KE-03-f1.gif")))])
    rows = commons.load_attribution_rows(tmp_path)
    assert sorted(rows) == ["KE-03-e1.svg", "KE-03-f1.gif"]
    assert rows["KE-03-e1.svg"]["note"] == commons.SOURCES_NOTE


# --- a file a person staged is theirs, whatever its note says ---------------------------------
#
# Hand rows carry no marker: an Italian province's gonfalone is staged as its second flag, a
# restored arms file says who restored it. The fetch knows its own rows instead - a slot it
# fills, a note it writes, no person named - and leaves every other row and file alone.

GONFALONE = ("the gonfalone, the second flag under the ruling of 2026-12-14 by Jens Nordmark (@nordmarj); "
             "flag2 is no fetch slot, so no choices.tsv row")
RESTORED = "restored 2026-09-17 by Jens Nordmark (@nordmarj) from the store after being dropped the same day"
MOVED = (f"{commons.SOURCES_NOTE}; moved from the flag slot to the emblem slot 2026-09-17 by "
         "Jens Nordmark (@nordmarj)")
CREDIT_READ = f"{commons.SOURCES_NOTE}; credit read on 2026-12-11 from the author cell of the file page"


def fetched_row(name: str, note: str = commons.SOURCES_NOTE, page: str = "A.svg") -> list[str]:
    return [name, f"https://commons.wikimedia.org/wiki/File:{page}", "PD", "", note, ""]


def test_a_second_flag_staged_by_hand_survives_a_fetch_of_its_code(tmp_path):
    # Milan's blue sun flag and every gonfalone: flag2 is no fetch slot, and their notes carry
    # no marker. A refetch that chooses Milan's first flag again must keep the second.
    staging(tmp_path, [fetched_row("IT-MI-f1.svg"), fetched_row("IT-MI-f2.svg", GONFALONE, "B.svg"),
                       fetched_row("IT-MI-e1.svg")])
    (tmp_path / "IT-MI-f3.png").write_bytes(b"a slot the fetch never fills, with no row at all")
    chosen = [commons.Candidate("IT-MI", "flag", "A.svg")]
    removed = commons.prune(tmp_path, ["IT-MI"], chosen)
    assert [p.name for p in removed] == ["IT-MI-e1.svg"]           # the fetch's own, no longer chosen
    assert (tmp_path / "IT-MI-f2.svg").exists() and (tmp_path / "IT-MI-f3.png").exists()
    commons.write_sources(tmp_path, chosen, {}, ["IT-MI"])
    rows = commons.load_attribution_rows(tmp_path)
    assert sorted(rows) == ["IT-MI-f1.svg", "IT-MI-f2.svg"]
    assert rows["IT-MI-f2.svg"]["note"] == GONFALONE


def test_a_hand_row_in_a_fetch_slot_survives_and_the_fetchs_own_rows_still_go(tmp_path):
    # A restored arms file and a fetched file a person moved name that person; a fetched row
    # whose credit was re-read later is still the fetch's own, and goes when no longer chosen.
    staging(tmp_path, [fetched_row("IN-AN-e1.svg", RESTORED), fetched_row("BH-13-e1.svg", MOVED),
                       fetched_row("BE-BRU-e1.svg", CREDIT_READ), fetched_row("BE-BRU-f1.svg")])
    codes = ["IN-AN", "BH-13", "BE-BRU"]
    assert commons.staged_by_hand(tmp_path) == {"IN-AN-e1.svg", "BH-13-e1.svg"}
    removed = commons.prune(tmp_path, codes, [])
    assert sorted(p.name for p in removed) == ["BE-BRU-e1.svg", "BE-BRU-f1.svg"]
    assert (tmp_path / "IN-AN-e1.svg").exists() and (tmp_path / "BH-13-e1.svg").exists()
    commons.write_sources(tmp_path, [], {}, codes)
    assert sorted(commons.load_attribution_rows(tmp_path)) == ["BH-13-e1.svg", "IN-AN-e1.svg"]


def test_nothing_is_staged_over_a_slot_a_person_filled(tmp_path):
    # Fetched over, the hand file would be replaced; beside it under another extension, the
    # build would take the fetched file in its place.
    staging(tmp_path, [fetched_row("FR-18-e1.png", "the departmental council's logo, ruled 2026-12-11 by "
                                                   "Jens Nordmark (@nordmarj)", "Logo.png")])
    arms = commons.Candidate("FR-18", "arms", "Blason.svg")
    flag = commons.Candidate("FR-18", "flag", "Flag.svg")
    stage, held = commons.hold_hand_slots([arms, flag], tmp_path)
    assert stage == [flag] and held == [(arms, "FR-18-e1.png")]


def test_another_paths_picture_is_kept_from_the_fetch_where_its_row_names_a_person(tmp_path):
    # Anambra's seal came from English Wikipedia's infobox and was then ruled on: a different file
    # on Wikidata is reported, not staged over it. A marked row naming nobody still gives way.
    ruled, plain = infobox_row("NG-AN-e1.png"), infobox_row("KE-03-e1.png")
    ruled[4] += "; kept 2026-10-20 on a ruling by Jens Nordmark (@nordmarj)"
    staging(tmp_path, [ruled, plain])
    assert commons.staged_by_hand(tmp_path) == {"NG-AN-e1.png"}
    arms = [commons.Candidate(code, "arms", "Arms.svg") for code in ("NG-AN", "KE-03")]
    stage, held = commons.hold_hand_slots(arms, tmp_path)
    assert stage == [arms[1]] and held == [(arms[0], "NG-AN-e1.png")]
    commons.write_sources(tmp_path, stage, {}, ["NG-AN", "KE-03"])
    assert commons.load_attribution_rows(tmp_path)["NG-AN-e1.png"]["note"] == ruled[4]


def test_a_code_with_no_record_and_no_statements_is_not_read():
    # IT-MI is in no Wikidata report: nothing is chosen for it because nothing is known.
    records = {"XX-1": Record(flag=["Flag.svg"]), "XX-3": Record()}
    statements = {"XX-2": [], "XX-4": [commons.Statement("arms", "Arms.svg")]}
    assert commons.unread(["XX-1", "XX-2", "XX-3", "XX-4", "IT-MI"], records, statements) == ["XX-3", "IT-MI"]


def test_a_seal_a_person_staged_or_chose_is_not_unstaged_as_a_duplicate(tmp_path):
    from PIL import Image

    layer, staged = tmp_path / "layer", tmp_path / "staged"
    layer.mkdir()
    staged.mkdir()
    picture = Image.new("RGB", (64, 64), (200, 30, 30))
    staging(staged, [fetched_row("XA-1-e2.png", commons.SEAL_NOTE, "Seal.png"),
                     fetched_row("XB-1-e2.png", RESTORED, "Seal.png"),
                     fetched_row("XC-1-e2.png", commons.CHOSEN_NOTE, "Seal.png")])
    for code in ("XA-1", "XB-1", "XC-1"):
        picture.save(layer / f"{code}-e1.png")
        picture.save(staged / f"{code}-e2.png")
    removed = commons.unstage_duplicate_seals(staged, [layer], dry_run=True)
    assert [name for name, _, _ in removed] == ["XA-1-e2.png"]



def test_staging_copies_out_of_the_store_and_says_what_is_missing(tmp_path):
    # One download per file: the store already has the bytes, so staging is a local copy.
    store_dir, staged_dir = tmp_path / "store", tmp_path / "staged"
    store_dir.mkdir()
    (store_dir / commons.store_name("Flag of Bungoma County.gif")).write_bytes(b"GIF89a")
    here = commons.Candidate("KE-03", "flag", "Flag of Bungoma County.gif")
    gone = commons.Candidate("KE-30", "flag", "Never downloaded.svg")
    staged, missing = commons.stage_from_store([here, gone], staged_dir, store_dir)
    assert [c.code for c in staged] == ["KE-03"] and [c.code for c in missing] == ["KE-30"]
    assert (staged_dir / "KE-03-f1.gif").read_bytes() == b"GIF89a"


# --- a non-free upload to English Wikipedia (ruled 2026-09-17 by Jens Nordmark (@nordmarj)) --
#
# Measured that day over the 175 standing infobox offers: **137 had no Commons licence, and
# every one of them was an English Wikipedia local upload** - 133 non-free, 4 free. So a blank
# Commons licence says "not on Commons" far more often than "nobody licensed it", and refusing
# it outright would throw away a licence that exists on the file's own page.


class Answer:
    """Just enough of a `requests` response for :func:`commons._get`."""

    status_code = 200

    def __init__(self, payload):
        self.payload = payload
        self.headers = {}

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class TwoWikis:
    """Commons and English Wikipedia, each answering from its own table of file pages."""

    def __init__(self, commons_pages, english_pages):
        self.commons_pages, self.english_pages = commons_pages, english_pages
        self.asked = []

    def get(self, url, params=None, headers=None, timeout=None):
        pages = self.english_pages if url == commons.EN_API else self.commons_pages
        self.asked.append((url, params.get("titles", "")))
        titles = params["titles"].split("|")
        out = {}
        for number, title in enumerate(titles):
            name = title.removeprefix("File:")
            page = pages.get(name)
            if page is None:
                out[str(-number - 1)] = {"title": title, "missing": ""}
                continue
            out[str(number)] = dict(page, title=title)
        return Answer({"query": {"pages": out}})


def file_page(licence="", credit="", repository="local", nonfree=False):
    meta = {}
    if licence:
        meta["LicenseShortName"] = {"value": licence}
    if credit:
        meta["Artist"] = {"value": credit}
    if nonfree:
        meta["NonFree"] = {"value": "true"}
    return {"imagerepository": repository, "imageinfo": [{"extmetadata": meta}]}


FAIR = "Seal of Ebonyi State of Nigeria.png"
FREE = "Flag of Benue State.png"
NOWHERE = "Coat of arms of Quebec (without crown).svg"


@pytest.fixture
def two_wikis(monkeypatch):
    monkeypatch.setattr(commons.time, "sleep", lambda seconds: None)
    return TwoWikis(
        # Commons has neither file, and answers the Quebec arms with no licence template at all.
        commons_pages={NOWHERE: file_page(credit="Louloumra59", repository="shared")},
        english_pages={
            FAIR: file_page("Fair use", "Government of Ebonyi State", nonfree=True),
            FREE: file_page("CC0", repository="local"),
            # Commons' own copy, mirrored: English Wikipedia describes it but does not hold it.
            NOWHERE: file_page(credit="Louloumra59", repository="shared"),
        })


def test_a_non_free_upload_to_english_wikipedia_is_set_aside_never_staged(tmp_path, two_wikis):
    # No unfree picture ships (ruled 2026-10-20 by Jens Nordmark (@nordmarj), superseding the
    # 2026-09-17 fair-use keeping): English Wikipedia's licence is read, then the file is set
    # aside with a reason of its own, not mistaken for a file nobody licenses.
    licences = commons.metadata([FAIR, FREE], two_wikis)
    assert licences[FAIR]["licence"] == commons.FAIR_USE and licences[FAIR]["nonfree"]
    assert licences[FAIR]["credit"] == "Government of Ebonyi State"
    # A free local upload keeps the licence it actually has, and is staged.
    assert licences[FREE]["licence"] == "CC0" and not licences[FREE]["nonfree"]

    found = [commons.Candidate("NGA.11_1", "arms", FAIR),
             commons.Candidate("NGA.7_1", "flag", FREE)]
    got = commons.apply_licences(found, licences)
    assert [c.set_aside for c in got] == [commons.SET_ASIDE_NONFREE, ""]
    assert got[0].detail == "Fair use"

    # A free English Wikipedia upload's bytes and page are English Wikipedia's, never Commons'.
    web = Upload([FREE], [FREE])
    assert commons.addresses([FREE], web, licences)[FREE].startswith("https://upload.wikimedia.org/wikipedia/en/")
    assert web.asked == [commons.EN_API]
    assert commons.page_for(found[1], licences).startswith(commons.EN_FILE_PAGE)

    commons.write_sources(tmp_path, [c for c in got if not c.set_aside], licences)
    rows = commons.load_attribution_rows(tmp_path)
    assert "NGA.11_1-e1.png" not in rows
    assert rows["NGA.7_1-f1.png"]["licence"] == "CC0"
    assert not any(commons.is_unfree(r) for r in rows.values())


def test_a_licence_written_fair_use_is_unfree_without_the_flag():
    # The flag is English Wikipedia's; a row or a record carrying only the words must still fail.
    assert commons.is_unfree({"licence": "Fair use"})
    assert commons.is_unfree({"licence": " fair use "})
    assert commons.is_unfree({"licence": "CC BY-SA 4.0", "nonfree": True})
    assert not commons.is_unfree({"licence": "CC BY-SA 4.0"})
    assert not commons.is_unfree({})
    got = commons.apply_licences([commons.Candidate("X", "flag", "A.png")],
                                 {"A.png": {"licence": "Fair use"}})
    assert got[0].set_aside == commons.SET_ASIDE_NONFREE


class CategorisedWikis(TwoWikis):
    """English Wikipedia answering `prop=imageinfo|categories` as it does, filtered by `clcategories`."""

    def __init__(self, commons_pages, english_pages, categories):
        super().__init__(commons_pages, english_pages)
        self.categories = categories

    def get(self, url, params=None, headers=None, timeout=None):
        answer = super().get(url, params, headers, timeout)
        if url == commons.EN_API and "categories" in params.get("prop", ""):
            wanted = params.get("clcategories", "")
            for page in answer.payload["query"]["pages"].values():
                cats = [c for c in self.categories.get(page["title"].removeprefix("File:"), ())
                        if not wanted or c in wanted.split("|")]
                if cats:
                    page["categories"] = [{"ns": 14, "title": c} for c in cats]
        return answer


def us_page(licence, terms):
    page = file_page(licence, "Somebody")
    page["imageinfo"][0]["extmetadata"]["UsageTerms"] = {"value": terms}
    return page


# English Wikipedia's own records, as read on 2026-12-22: Hong Kong's district logo is tagged
# `{{PD-ineligible-USonly}}` and its record reads `PD` / `Public domain` like any free file; only
# its category tells; Sancti Spiritus's arms are `{{PD-US}}`; Jeju's seal is plain `{{PD}}`.
EASTERN = "Eastern D.svg"
SANCTI = "Coat of arms of Sancti Spiritus Province.svg"
JEJU = "Seal of Jeju.svg"
US_TERMS = '<a href="//en.wikipedia.org/wiki/Public_domain" title="Public domain">Public domain</a> in the United States'


@pytest.fixture
def us_only_wikis(monkeypatch):
    monkeypatch.setattr(commons.time, "sleep", lambda seconds: None)
    return CategorisedWikis(
        commons_pages={},
        english_pages={EASTERN: us_page("PD", "Public domain"),
                       SANCTI: us_page("PD-US", US_TERMS),
                       JEJU: us_page("PD", "Public domain")},
        categories={EASTERN: ["Category:Governmental logos", commons.US_ONLY_CATEGORY,
                              "Category:All free in US media trademark"],
                    SANCTI: ["Category:All free media"], JEJU: ["Category:All free media"]})


def test_a_file_free_in_the_united_states_alone_is_set_aside(us_only_wikis):
    # No "too simple to copyright" route and every picture shareable (ruled 2026-10-20 and
    # 2026-10-21 by Jens Nordmark (@nordmarj)): a local upload free only in the United States is
    # refused like a non-free one, by the one licence check both fetches share.
    licences = commons.metadata([EASTERN, SANCTI, JEJU], us_only_wikis)
    assert licences[EASTERN]["us_only"] and licences[EASTERN]["licence"] == "PD"
    assert not licences[SANCTI]["us_only"] and not licences[JEJU]["us_only"]
    asked = [p for url, p in us_only_wikis.asked if url == commons.EN_API]
    assert asked, "English Wikipedia was asked"
    found = [commons.Candidate("HKG.2_1", "arms", EASTERN), commons.Candidate("CUB.14_1", "arms", SANCTI),
             commons.Candidate("KR-49", "arms", JEJU)]
    got = commons.apply_licences(found, licences)
    assert [c.set_aside for c in got] == [commons.SET_ASIDE_US_ONLY, commons.SET_ASIDE_US_ONLY, ""]
    assert got[0].detail == f"the file page is in {commons.US_ONLY_CATEGORY}"
    assert got[1].detail == "licence PD-US"


def test_the_us_only_signs_each_suffice_and_nothing_else_trips_them():
    assert commons.is_us_only({"licence": "PD", "us_only": True})
    assert commons.is_us_only({"licence": "PD-USonly"}) and commons.is_us_only({"licence": "pd-us"})
    assert commons.is_us_only({"licence": "Public domain", "terms": US_TERMS})
    for free in ({"licence": "Public domain", "terms": "Public domain"}, {"licence": "PD-US-expired"},
                 {"licence": "CC BY-SA 4.0"}, {"licence": "PD", "terms": "Public domain in the United States and Cuba"},
                 {}):
        assert not commons.is_us_only(free), free
    # A non-free file keeps its own, earlier reason.
    got = commons.apply_licences([commons.Candidate("X", "flag", "A.png")],
                                 {"A.png": {"licence": "Fair use", "us_only": True}})
    assert got[0].set_aside == commons.SET_ASIDE_NONFREE


def test_a_file_with_no_licence_and_no_fair_use_rationale_is_still_refused(tmp_path, two_wikis):
    # Quebec's arms: no licence template on Commons, and English Wikipedia only mirrors the
    # Commons file (`shared`) rather than holding a non-free upload of its own. Nothing licenses
    # it anywhere, so the attribution rule still refuses it.
    licences = commons.metadata([NOWHERE], two_wikis)
    assert licences[NOWHERE]["licence"] == ""
    assert "source" not in licences[NOWHERE]        # never English Wikipedia's URL for a Commons file

    found = [commons.Candidate("CAN.11_1", "arms", NOWHERE)]
    got = commons.apply_licences(found, licences)
    assert got[0].set_aside == commons.SET_ASIDE_NO_LICENCE
    assert got[0].detail == "credited to Louloumra59"
    assert commons.addresses([NOWHERE], Upload([NOWHERE]), licences)[NOWHERE].startswith(
        "https://upload.wikimedia.org/wikipedia/commons/")
    assert commons.page_for(found[0], licences).startswith(commons.FILE_PAGE)


def test_english_wikipedia_is_asked_only_about_what_commons_could_not_licence(two_wikis):
    commons.metadata([FAIR, NOWHERE], two_wikis)
    asked = {url: titles for url, titles in two_wikis.asked}
    assert FAIR in asked[commons.API] and NOWHERE in asked[commons.API]
    assert asked[commons.EN_API] == "File:" + FAIR + "|File:" + NOWHERE
    two_wikis.asked.clear()
    commons.metadata([FAIR], two_wikis, fallback=False)
    assert commons.EN_API not in {url for url, _ in two_wikis.asked}


# --- a role move that must survive a re-fetch ---------------------------------------
#
# Bahrain's four governorate pictures were moved from the flag slot to the emblem slot on
# 2026-09-17 (the rule: a picture in the wrong role is moved, not discarded). Wikidata still
# names each as its `P41`, so a re-fetch would choose it as `-f1` again and `prune`, which keeps
# only what was chosen, would delete the `-e1` file - undoing the ruling. The committed tables are
# what stop it, so this replays the fetch's selection against them.

BAHRAIN_EMBLEMS = {
    "BH-13": "Bahrain Capital Governorate Flag.svg",
    "BH-15": "Muharraq Governorate Flag.png",
    "BH-17": "Northern Governorate Logo.jpg",
    "BH-14": "Bahrain Southern Governorate Flag.svg",
}


def test_a_refetch_keeps_bahrains_governorate_emblems_where_the_ruling_put_them():
    from src import infobox

    notes = datasets.resolve("assets/notes")
    records = {code: Record(flag=[name]) for code, name in BAHRAIN_EMBLEMS.items()}
    found = commons.candidates(records, sorted(records))
    found = commons.apply_rejections(
        found, infobox.rejected_files(notes / infobox.REJECTED_FILE, old=None))
    found = commons.apply_choices(found, commons.load_choices(notes / commons.CHOICES_FILE),
                                  sorted(records))
    chosen = {c.target for c in found if not c.set_aside}
    assert chosen == {f"{code}-e1.{name.rsplit('.', 1)[1]}"
                      for code, name in BAHRAIN_EMBLEMS.items()}
    assert not any(c.role == "flag" and not c.set_aside for c in found)


# --- whose choice: a person's or a reading's ---------------------------------------------
#
# Ruled 2026-09-26 by Jens Nordmark (@nordmarj): a reading's choice ranks below a person's, and the
# two are told apart by a `by` column. An empty cell, or no column at all, reads as a person's.

def test_the_committed_choices_are_a_persons_or_a_readings_never_both_on_one_cell():
    path = datasets.resolve("assets/notes") / commons.CHOICES_FILE
    person = commons.load_choices(path)
    assert person
    # A reading puts files forward as `by` = `reading` rows; they sit beside the person's rows, never on the
    # same cell, and never count as a person's choice.
    reading = commons.load_choices(path, by=commons.BY_READING)
    assert not set(reading) & set(person)
    assert commons.load_choices(path, by=None) == {**person, **reading}


def test_the_by_column_separates_the_two_kinds_and_the_default_is_a_persons(tmp_path):
    path = tmp_path / commons.CHOICES_FILE
    path.write_text("code\tfield\tfile\twhy\tby\n"
                    "AA-1\tflag1\tA.svg\tmine\t\n"
                    "AA-2\temblem1\tB.svg\tmine too\tperson\n"
                    "AA-3\tflag1\tC.svg\tread\treading\n", encoding="utf-8")
    assert set(commons.load_choices(path)) == {("AA-1", "flag"), ("AA-2", "arms")}
    assert commons.load_choices(path, by=commons.BY_READING) == {("AA-3", "flag"): ("C.svg", "read")}
    assert commons.choices_by(path) == {("AA-1", "flag"): ("A.svg", "person"),
                                        ("AA-2", "arms"): ("B.svg", "person"),
                                        ("AA-3", "flag"): ("C.svg", "reading")}


def test_a_bad_by_a_readings_seal_and_two_kinds_on_one_cell_are_refused(tmp_path):
    path = tmp_path / commons.CHOICES_FILE
    path.write_text("code\tfield\tfile\twhy\tby\n"
                    "AA-1\tflag1\tA.svg\tx\tagent\n"
                    "AA-2\temblem2\tSeal.svg\tx\treading\n"
                    "AA-3\tflag1\tC.svg\tx\t\n"
                    "AA-3\tflag1\tD.svg\tx\treading\n", encoding="utf-8")
    with pytest.raises(commons.ChoicesError) as excinfo:
        commons.load_choices(path)
    text = " | ".join(excinfo.value.problems)
    assert len(excinfo.value.problems) == 3
    assert "by 'agent'" in text and "rule on `emblem1`" in text and "chosen twice" in text


def test_adding_a_readings_row_keeps_every_committed_row_and_its_standing(tmp_path):
    path = tmp_path / commons.CHOICES_FILE
    path.write_bytes((datasets.resolve("assets/notes") / commons.CHOICES_FILE).read_bytes())
    before = commons.load_choices(path)
    readings = commons.load_choices(path, by=commons.BY_READING)
    commons.add_choices(path, [{"code": "ZZ-9", "field": "flag1", "file": "Flag of ZZ.svg",
                                "why": "read", "by": commons.BY_READING}])
    assert commons.load_choices(path) == before
    assert commons.load_choices(path, by=commons.BY_READING) == {
        **readings, ("ZZ-9", "flag"): ("Flag of ZZ.svg", "read")}
    with pytest.raises(commons.ChoicesError):
        commons.add_choices(path, [{"code": "ZZ-9", "field": "flag1", "file": "Other.svg",
                                    "why": "again", "by": commons.BY_READING}])


# --- a `reject` outranks every choice, a person's too --------------------------------------

REJECTED_QC = {("CAN.11_1", "arms", "Coat of arms of Quebec (de facto).svg")}


def test_a_choice_does_not_re_admit_a_file_rejected_since():
    # The chosen file Wikidata also names, set aside by the rejection before the choice runs.
    found = commons.apply_rejections(
        [commons.Candidate("CAN.11_1", "arms", "Coat of arms of Quebec (de facto).svg")],
        REJECTED_QC)
    got = commons.apply_choices(found, QC_CHOICE, ["CAN.11_1"], REJECTED_QC)
    assert [c.set_aside for c in got] == [commons.SET_ASIDE_REJECTED]
    # The chosen file Wikidata does not name, which no check had seen.
    got = commons.apply_choices([], QC_CHOICE, ["CAN.11_1"], REJECTED_QC)
    assert [c.set_aside for c in got] == [commons.SET_ASIDE_REJECTED]


def test_the_infobox_fetch_does_not_let_a_choice_erase_a_rejection():
    # `--fetch-infobox` runs the choice after the rejection: rebuilding the candidate clean would erase it.
    chosen = {("VN-02", "arms"): ("Logo tinh Lao Cai.svg", "a person's")}
    found = [commons.Candidate("VN-02", "arms", "Logo tinh Lao Cai.svg", commons.SET_ASIDE_REJECTED),
             commons.Candidate("VN-03", "arms", "Flag.svg", commons.SET_ASIDE_NOT_CURRENT)]
    chosen[("VN-03", "arms")] = ("Flag.svg", "x")
    got = commons.choose_offered(found, chosen)
    assert [c.set_aside for c in got] == [commons.SET_ASIDE_REJECTED, ""]


# --- the statements read from a region's own item, through Wikidata's api.php -----------------


def claim(name, rank="normal", **qualifiers):
    """One `wbgetentities` claim on a Commons file: ``P582="+2001-..."``, ``"somevalue"`` or ``"novalue"``."""
    found = {}
    for prop, value in qualifiers.items():
        found[prop] = [{"snaktype": value} if value in ("somevalue", "novalue")
                       else {"snaktype": "value", "datavalue": {"value": {"time": value}}}]
    return {"mainsnak": {"snaktype": "value", "datavalue": {"value": name}}, "rank": rank,
            "qualifiers": found}


def test_an_items_claims_are_read_with_rank_and_dates():
    entity = {"claims": {
        "P41": [claim("Flag of X.svg", "preferred", P580="+2004-05-01T00:00:00Z"),
                claim("Flag of X (1950).svg", P582="+2004-00-00T00:00:00Z")],
        "P94": [claim("Arms of X.svg")],
        "P158": [claim("Seal of X.svg", "deprecated")],
        "P18": [claim("A view of X.jpg")]}}
    assert commons.entity_statements(entity) == [
        commons.Statement("flag", "Flag of X.svg", "preferred", "2004-05-01T00:00:00Z", ""),
        commons.Statement("flag", "Flag of X (1950).svg", "normal", "", "2004-00-00T00:00:00Z"),
        commons.Statement("arms", "Arms of X.svg"),
        commons.Statement("seal", "Seal of X.svg", "deprecated")]


def test_an_unknown_end_date_ends_a_statement_and_a_stated_absence_of_one_does_not():
    entity = {"claims": {"P41": [claim("Old flag.svg", P582="somevalue")],
                         "P94": [claim("Arms.svg", P582="novalue")]}}
    got = {c.filename: c.set_aside for c in commons.choose(
        "XX-1", commons.entity_statements(entity), "2026-12-10")}
    assert got == {"Old flag.svg": commons.SET_ASIDE_ENDED, "Arms.svg": ""}


def test_a_claim_naming_no_file_is_no_statement():
    entity = {"claims": {"P41": [{"mainsnak": {"snaktype": "novalue"}, "rank": "normal"}]}}
    assert commons.entity_statements(entity) == []


class EntityApi:
    """`wbgetentities` over fixtures: records every request, answers a redirect at its target."""

    def __init__(self, entities):
        self.entities, self.requests = entities, []

    def __call__(self, http, url, params=None, **kwargs):
        self.requests.append((url, dict(params)))
        found = {}
        for asked in params["ids"].split("|"):
            entity = self.entities.get(asked)
            if entity is None:
                found[asked] = {"id": asked, "missing": ""}
            elif "redirects" in entity:
                found[entity["redirects"]["to"]] = entity
            else:
                found[asked] = entity

        class Response:
            def json(self):
                return {"entities": found}

        return Response()


def test_item_statements_asks_api_php_in_batches_and_never_the_query_service(monkeypatch):
    entities = {f"Q{n}": {"claims": {"P41": [claim(f"Flag {n}.svg")]}} for n in range(1, 61)}
    api = EntityApi(entities)
    monkeypatch.setattr(commons, "_get", api)
    monkeypatch.setattr(commons.time, "sleep", lambda seconds: None)
    got = commons.item_statements({f"XX-{n}": (f"Q{n}",) for n in range(1, 61)})
    assert len(got) == 60 and got["XX-7"] == [commons.Statement("flag", "Flag 7.svg")]
    assert [url for url, _ in api.requests] == [commons.WIKIDATA_API] * 2
    assert all(p["action"] == "wbgetentities" and p["props"] == "claims" for _, p in api.requests)
    assert [len(p["ids"].split("|")) for _, p in api.requests] == [50, 10]


def test_item_statements_follows_a_redirect_joins_several_items_and_leaves_out_a_missing_one(monkeypatch):
    api = EntityApi({
        "Q1": {"redirects": {"from": "Q1", "to": "Q9"}, "claims": {"P94": [claim("Arms.svg")]}},
        "Q2": {"claims": {"P41": [claim("Flag a.svg")]}},
        "Q3": {"claims": {"P41": [claim("Flag b.svg")]}}})
    monkeypatch.setattr(commons, "_get", api)
    monkeypatch.setattr(commons.time, "sleep", lambda seconds: None)
    got = commons.item_statements({"XX-1": ("Q1",), "XX-2": ("Q2", "Q3"), "XX-3": ("Q404",), "XX-4": ()})
    assert got == {"XX-1": [commons.Statement("arms", "Arms.svg")],
                   "XX-2": [commons.Statement("flag", "Flag a.svg"), commons.Statement("flag", "Flag b.svg")]}
    # A code the API answered nothing for is judged on its record's filenames, not on nothing.
    found = commons.candidates({"XX-3": Record(flag=["Flag c.svg"])}, ["XX-3"], got)
    assert [(c.filename, c.set_aside) for c in found] == [("Flag c.svg", "")]


def test_a_dry_prune_names_the_stale_files_and_leaves_them(tmp_path):
    (tmp_path / "XX-1-f1.svg").write_bytes(b"stale")
    (tmp_path / "XX-2-f1.svg").write_bytes(b"another code's")
    assert [p.name for p in commons.prune(tmp_path, ["XX-1"], [], dry_run=True)] == ["XX-1-f1.svg"]
    assert (tmp_path / "XX-1-f1.svg").exists()
    assert [p.name for p in commons.prune(tmp_path, ["XX-1"], [])] == ["XX-1-f1.svg"]
    assert not (tmp_path / "XX-1-f1.svg").exists() and (tmp_path / "XX-2-f1.svg").exists()


def test_an_items_category_is_read_from_its_entity_as_the_query_gives_it():
    entity = {"claims": {"P373": [
        {"rank": "deprecated", "mainsnak": {"snaktype": "value", "datavalue": {"value": "Old name"}}},
        {"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"value": "Province of X"}}}]},
        "sitelinks": {"commonswiki": {"title": "Category:X Province"}}}
    assert commons.entity_categories(entity) == [["Category:Province of X", "P373"],
                                                 ["Category:X Province", "sitelink"]]
    # a gallery sitelink is not a category; the sitelink already named by P373 is not repeated
    assert commons.entity_categories({"sitelinks": {"commonswiki": {"title": "X Province"}}}) == []
    same = {"claims": entity["claims"], "sitelinks": {"commonswiki": {"title": "Category:Province of X"}}}
    assert commons.entity_categories(same) == [["Category:Province of X", "P373"]]


def test_item_categories_through_the_api_answer_every_item_asked(monkeypatch):
    asked = []

    class Answer:
        def json(self):
            return {"entities": {"Q1": {"claims": {}, "sitelinks": {"commonswiki": {"title": "Category:One"}}},
                                 "Q2": {"missing": ""}}}

    def get(http, url, params=None, **kwargs):
        asked.append((url, params["action"], params["props"], params["ids"]))
        return Answer()

    monkeypatch.setattr(commons, "_get", get)
    monkeypatch.setattr(commons.time, "sleep", lambda s: None)
    assert commons.item_categories_api(["Q2", "Q1", "x"], session=object()) == {
        "Q1": [["Category:One", "sitelink"]], "Q2": []}
    assert asked == [(commons.WIKIDATA_API, "wbgetentities", "claims|sitelinks", "Q1|Q2")]


# --- the author, where the API's `Artist` is silent ----------------------------------------
#
# Measured 2026-12-11 on staged files whose credit cell was empty though the page names its
# author: `extmetadata.Artist` is the author cell of `{{Information}}` alone. A coat of arms
# described with `{{COAInformation |artist=}}` answers no `Artist`, and a page whose licence
# template names the author answers it as `Attribution`.

COA_PAGE = """== {{int:filedesc}} ==
{{COAInformation
 |blazon of      = {{en|1=''[[Corr\u00e8ze]], [[France]]''. Created in 1975.}}{{fr|1=''[[:Category:Corr\u00e8ze|Corr\u00e8ze]]''}}
 |blazon         = {{en|1=''Quarterly, first or two lions passant gules''}}
 |references     =
 |date = 2007-10-30
 |artist = %s
 |source = {{Own}}
 |image = Sp}}

== {{int:license-header}} ==
{{Self|cc-by-sa-3.0,2.5,2.0,1.0|GFDL}}
"""


class FilePages:
    """One wiki's file pages: `extmetadata` values, wikitext, and how it renders a cell."""

    def __init__(self, meta, wikitext=None, rendered=None):
        self.meta, self.wikitext, self.rendered = meta, wikitext or {}, rendered or {}
        self.asked = []

    def get(self, url, params=None, headers=None, timeout=None):
        if params["action"] == "parse":
            self.asked.append(("parse", params["title"], params["text"]))
            return Answer({"parse": {"title": params["title"],
                                     "text": '<div class="mw-parser-output"><style>.x{}</style><p>%s\n</p></div>'
                                             % self.rendered[params["text"]]}})
        self.asked.append((params["prop"], params.get("iiextmetadatafilter", ""), params["titles"]))
        pages = {}
        for number, title in enumerate(params["titles"].split("|")):
            name = title.removeprefix("File:")
            if params["prop"] == "revisions":
                page = {"title": title}
                if name in self.wikitext:
                    page["revisions"] = [{"slots": {"main": {"*": self.wikitext[name]}}}]
            else:
                values = {key: {"value": value} for key, value in self.meta.get(name, {}).items()}
                page = {"title": title, "imagerepository": "local", "imageinfo": [{"extmetadata": values}]}
            pages[str(number)] = page
        return Answer({"query": {"pages": pages}})


@pytest.fixture
def no_pause(monkeypatch):
    monkeypatch.setattr(commons.time, "sleep", lambda seconds: None)


def test_a_credit_is_the_artist_else_the_attribution(no_pause):
    wiki = FilePages({
        "Both.svg": {"LicenseShortName": "CC BY-SA 3.0", "Artist": '<a href="//x/User:A">Ana</a>',
                     "Attribution": "Somebody else"},
        "Flag of Zaragoza (province).svg": {"LicenseShortName": "CC BY-SA 3.0", "Attribution": "Willtron"},
    })
    got = commons.metadata(["Both.svg", "Flag of Zaragoza (province).svg"], wiki, fallback=False)
    assert got["Both.svg"]["credit"] == "Ana"                                   # `Artist` wins where it speaks
    assert got["Flag of Zaragoza (province).svg"]["credit"] == "Willtron"       # a licence template's author
    # Both keys are asked for, and nothing more is asked once every file has an author.
    assert wiki.asked == [("imageinfo", "LicenseShortName|UsageTerms|Artist|Attribution",
                           "File:Both.svg|File:Flag of Zaragoza (province).svg")]


def test_a_coat_of_arms_template_names_the_author_the_api_does_not(no_pause):
    arms = "Blason d\u00e9partement fr Corr\u00e8ze.svg"
    wiki = FilePages({arms: {"LicenseShortName": "CC BY-SA 3.0"},
                      "Named.svg": {"LicenseShortName": "CC0", "Artist": "Ana"},
                      "Silent.gif": {"LicenseShortName": "CC BY-SA 3.0"},
                      "Unlicensed.png": {}},
                     wikitext={arms: COA_PAGE % "{{U|Spedona}}",
                               "Silent.gif": "from: http://example.org/flags.htm\n{{GFDL|migration=relicense}}"})
    got = commons.metadata([arms, "Named.svg", "Silent.gif", "Unlicensed.png"], wiki, fallback=False)
    assert got[arms] == {"licence": "CC BY-SA 3.0", "credit": "Spedona", "terms": ""}
    assert got["Silent.gif"]["credit"] == ""           # a page that names nobody keeps an empty credit
    assert got["Unlicensed.png"] == {"licence": "", "credit": "", "terms": ""}
    # The wikitext is asked for once, and only for the licensed files the API named nobody for.
    assert [a for a in wiki.asked if a[0] == "revisions"] == [("revisions", "", "File:" + arms + "|File:Silent.gif")]
    assert not [a for a in wiki.asked if a[0] == "parse"]


@pytest.mark.parametrize("cell, credit", [
    ("{{U|Spedona}}", "Spedona"),
    ("{{U|Flying jacket||fr}}", "Flying jacket"),               # the third value is the user's wiki
    ("{{Uwt|Alex erson}}", "Alex erson"),
    ("[[User:Asqueladd|Asqueladd]]", "Asqueladd"),
    ('[[User:MiguelAngel fotografo|Miguel \u00c1ngel "fot\u00f3grafo"]]', 'Miguel \u00c1ngel "fot\u00f3grafo"'),
    ("[[User:Spedona]] 28/01/2007", "Spedona 28/01/2007"),      # the page's own words, less the markup
    ("[[:fr:User:Jimmy44]]", "Jimmy44"),
    ("Conseil d\u00e9partemental", "Conseil d\u00e9partemental"),
])
def test_an_author_cell_of_links_is_read_without_asking(cell, credit):
    assert commons.author_cell(COA_PAGE % cell) == cell
    assert commons.plain_credit(cell) == credit


@pytest.mark.parametrize("cell", [
    "{{User:Adelbrecht/attribution}}",                           # a user's own attribution template
    "{{Author|vectorization|[[User:Arch|Arch]]}}",
    "{{AutVec|v=[[User:Tom-L|Tom Lemmens]]}}",
])
def test_an_author_cell_only_its_wiki_can_render_is_never_guessed(cell):
    assert commons.author_cell(COA_PAGE % cell) == cell
    assert commons.plain_credit(cell) is None


def test_a_cell_that_is_a_template_is_rendered_by_the_wiki(no_pause):
    cell = "{{Author|vectorization|[[User:Arch|Arch]]}}"
    wiki = FilePages({}, wikitext={"Limburg B wapen.svg": COA_PAGE % cell},
                     rendered={cell: 'Vectorization: <a href="/wiki/User:Arch">Arch</a>'})
    assert commons.template_credits(["Limburg B wapen.svg"], wiki) == {"Limburg B wapen.svg": "Vectorization: Arch"}
    assert ("parse", "File:Limburg B wapen.svg", cell) in wiki.asked


def test_an_empty_author_cell_or_another_template_gives_no_credit():
    assert commons.author_cell(COA_PAGE % "") == ""
    assert commons.author_cell("{{Artwork |description = arms |author = [[User:X]] |source = own}}") == ""
    assert commons.author_cell("{{COAInformation |artist = <!-- unknown --> |source = {{Own}}}}") == ""
    assert commons.author_cell("") == "" and commons.author_cell(None) == ""
    # `{{Information}}`'s cell is read too, for a page whose `Artist` was silent or template text.
    assert commons.author_cell("{{Information |description = arms |author = [[User:X]] |source = own}}") == "[[User:X]]"


# --- template text is not an author ---------------------------------------------------------------
# Hamburg's flag as Commons served it on 2026-12-17 (revision 1291262691): the author cell names
# two users and then `{{attribSVG}}`, and the API's `Artist` answers the derived-from notice alone.
# The credit cell said "This vector image includes elements that have been taken or adapted from
# this file:" on 43 rows of the checked and Commons layers.

HAMBURG = "Flagge Hamburg.svg"
HAMBURG_ARTIST = ('This <a href="https://en.wikipedia.org/wiki/vector_image" class="extiw" '
                  'title="w:vector image">vector image</a> includes elements that have been taken '
                  'or adapted from this file:')
HAMBURG_PAGE = """== {{int:filedesc}} ==
{{Information
|Description={{de|1=Staatsflagge der Freien und Hansestadt Hamburg.}}
|Source={{own}}
*http://www.hamburg.de/wappen/
|Author=*{{U|MaxxL}}; reworking {{U|Perhelion}}
*{{attribSVG|Wappen der Hamburgischen Bürgerschaft.svg}}
|Date=2013-03-02; Sie wurde 1897 zur Einweihung des Rathauses geschaffen.
|Permission= Die Staatsflagge darf nur vom Senat in seiner Eigenschaft als Staatsoberhaupt geführt werden.
|other versions= {{other|Flag of the Senate of Hamburg.png|PNG}}
*[[:Category:Flags of Hamburg]]
|other fields={{Image generation|I||+|s=f|gd}}
}}

== {{int:license-header}} ==
{{PD-GermanGov}}
{{DEFAULTSORT:Hamburg, Staatsflagge}}
[[Category:SVG flags of Hamburg]]
"""

# Udine's provincial flag (revision 1317475338): `{{Attrib|part=...}}` puts what was taken in place
# of "elements", and the API answers that notice for the author.
UDINE = "Provincia di Udine-Bandiera.svg"
UDINE_ARTIST = ('This <a href="https://en.wikipedia.org/wiki/vector_image" class="extiw" '
                'title="w:vector image">vector image</a> includes aquila, corona ducale e corona '
                'provinciale, adattate allo scudo senza bordura del bozzetto that have been taken or '
                'adapted from this file:')
UDINE_PAGE = """=={{int:filedesc}}==
{{Information
|description={{it|1=Bandiera della provincia di Udine, Friuli Venezia Giulia}}
|date=2026-12-15
|source=[https://presidenza.governo.it/onorificenze_araldica/araldica/emblemi/2006/province/udine.html Presidenza del Consiglio dei ministri, Ufficio Onorificenze e Araldica], bozzetto e descrizione della bandiera.
|author={{U|Jilligate}}<br />
{{Attrib|1=Provincia di Udine-Stemma2.svg|by=Ashoppio|part=aquila, corona ducale e corona provinciale, adattate allo scudo senza bordura del bozzetto}}
|permission= {{ITA-Civ-CoA|attribution=y}}
{{Coa blazon}}
|other versions=
}}

=={{int:license-header}}==
{{Cc-by-sa-4.0}}
"""

# East Java's flag (revision 1120902117): two users, then two tool badges.
EAST_JAVA = "Flag of East Java.svg"
EAST_JAVA_ARTIST = ('<a href="//commons.wikimedia.org/wiki/User:Fred_the_Oyster" title="User:Fred the Oyster">'
                    'Fred the Oyster</a><br><a href="//commons.wikimedia.org/wiki/User:Muffin_Wizard" '
                    'title="User:Muffin Wizard">Muffin Wizard</a><br><div style="display:table"><span>'
                    'This W3C-unspecified <a href="//en.wikipedia.org/wiki/Vector_images">vector image</a> '
                    'was created with <a href="//en.wikipedia.org/wiki/Adobe_Illustrator">Adobe Illustrator</a>.'
                    '</span></div>')
EAST_JAVA_PAGE = """== {{int:filedesc}} ==
{{Information
|Description    ={{en|1=Flag of East Java}}
|Source         =[[File:East Java Flag.png|100px]]
|Author         =[[User:Fred the Oyster|Fred the Oyster]]<br/>[[User:Muffin Wizard|Muffin Wizard]]<br/>{{Created with Adobe Illustrator}}{{Created with Inkscape}}
|Date           =2014-10-07
|Permission     ={{self|GFDL|cc-by-sa-all|migration=redundant}}
|other_versions =
}}
"""


def test_a_derived_from_notice_is_not_the_author(no_pause):
    wiki = FilePages({HAMBURG: {"LicenseShortName": "Public domain", "Artist": HAMBURG_ARTIST},
                      UDINE: {"LicenseShortName": "CC BY-SA 4.0", "Artist": UDINE_ARTIST},
                      EAST_JAVA: {"LicenseShortName": "CC BY-SA 3.0", "Artist": EAST_JAVA_ARTIST}},
                     wikitext={HAMBURG: HAMBURG_PAGE, UDINE: UDINE_PAGE, EAST_JAVA: EAST_JAVA_PAGE})
    got = commons.metadata([HAMBURG, UDINE, EAST_JAVA], wiki, fallback=False)
    # Before the fix the first two credited "This vector image includes elements that have been ...".
    assert got[HAMBURG]["credit"] == "MaxxL; reworking Perhelion"
    assert got[UDINE]["credit"] == "Jilligate"
    assert got[EAST_JAVA]["credit"] == "Fred the Oyster; Muffin Wizard"      # the badges dropped
    # Every name is read from the links in the cell: nothing is sent to the wiki to render.
    assert not [a for a in wiki.asked if a[0] == "parse"]


@pytest.mark.parametrize("artist, credit", [
    (HAMBURG_ARTIST, ""),
    (UDINE_ARTIST, ""),
    ("This image includes elements that have been taken or adapted from this file:", ""),
    ("This vector image includes elements from this file:", ""),
    ("This SVG coat of arms includes elements that have been taken or adapted from this coat of arms :", ""),
    ('King John of Bohemia (vectorized by <a href="//x/User:Gothika">Gothika</a>)<div>This W3C-unspecified '
     '<a href="//x">vector image</a> was created with <a href="//y">Adobe Illustrator</a>.</div>',
     "King John of Bohemia (vectorized by Gothika )"),
    ('<a href="//x/User:Zirland">Zirland</a> <div>i The source code of this SVG is valid . '
     'This vector image was created with Inkscape by v .</div>', "Zirland"),
    ("Guilherme Paula , Mike Rohsopht Insignia This image shows a flag , a coat of arms , a seal or some "
     "other official insignia . The use of such symbols is restricted in many countries.", "Guilherme Paula , Mike Rohsopht"),
    # Flevoland's flag: `{{PD-self}}` in the author cell, which still names the author.
    ("Public domain Public domain false false This work has been released into the public domain by its author, "
     "GeeKaa . This applies worldwide.", "GeeKaa"),
])
def test_template_text_is_cut_out_of_the_artist(artist, credit):
    meta = {"Artist": {"value": artist}}
    assert commons.credit_of(meta) == credit
    assert commons.needs_page(meta)                     # and the page is read for the author


def test_a_clean_artist_does_not_send_for_the_page():
    assert not commons.needs_page({"Artist": {"value": '<a href="//x/User:A">Ana</a>'}})
    assert not commons.needs_page({"Attribution": {"value": "Willtron"}})
    assert commons.needs_page({})


def test_a_host_is_not_an_author(no_pause):
    # Palermo's arms: `{{self|...|attribution=Wikimedia Commons}}` answers the host as `Attribution`,
    # while `{{COAInformation |artist = {{u|Ruthven}}}}` names the author.
    arms = "Provincia di Palermo-Stemma.svg"
    wiki = FilePages({arms: {"LicenseShortName": "CC BY-SA 4.0", "Attribution": "Wikimedia Commons"}},
                     wikitext={arms: COA_PAGE % "{{u|Ruthven}}"})
    assert commons.metadata([arms], wiki, fallback=False)[arms]["credit"] == "Ruthven"


@pytest.mark.parametrize("cell, text", [
    ("*{{U|MaxxL}}; reworking {{U|Perhelion}}\n*{{attribSVG|W.svg}}", "{{U|MaxxL}}; reworking {{U|Perhelion}}"),
    ("{{U|Jilligate}}<br />\n{{Attrib|1=X.svg|by=Ashoppio|part=a {{lang|it|b}}}}", "{{U|Jilligate}}"),
    ("Government of Adamawa State {{Attrib|Coat of arms of Nigeria}}", "Government of Adamawa State"),
    ("{{U|Zirland}} {{Inkscape|v}}", "{{U|Zirland}}"),
    ("{{attribSVG|W.svg}}", ""),                                   # nothing but the notice
    ("{{Author|vectorization|[[User:Arch|Arch]]}}", "{{Author|vectorization|[[User:Arch|Arch]]}}"),
])
def test_an_author_cell_loses_only_the_templates_that_name_nobody(cell, text):
    assert commons.author_text(cell) == text


def test_a_local_upload_takes_its_credit_the_same_way(no_pause):
    wiki = FilePages({"Seal.svg": {"LicenseShortName": "CC BY-SA 4.0", "Attribution": "Ana"},
                      "Arms.svg": {"LicenseShortName": "CC0"}},
                     wikitext={"Arms.svg": COA_PAGE % "[[User:Bo|Bo]]"})
    got = commons.local_metadata(["Seal.svg", "Arms.svg"], wiki)
    assert got["Seal.svg"]["credit"] == "Ana" and got["Arms.svg"]["credit"] == "Bo"
    assert got["Arms.svg"]["repository"] == commons.LOCAL


# --- a pasted talk-page signature is the user -----------------------------------------------------
# Hr-Livno.ogg's `Artist` as Commons serves it (cached by the native-recordings search): the
# uploader signed the author cell with `~~~~`, and the credit read the signature, timestamp and all.

LIVNO_ARTIST = ('<a href="//commons.wikimedia.org/wiki/User:Aradic-es" class="mw-redirect" title="User:Aradic-es">'
                'A\u00f1t\u00f3| \u00c0nt\u00f3</a> (<a href="//commons.wikimedia.org/wiki/User_talk:Aradic-es" '
                'title="User talk:Aradic-es"><span class="signature-talk">talk</span></a>) 10:10, 2 March 2010 (UTC)')


def test_a_signature_is_read_as_its_user():
    assert commons.credit_of({"Artist": {"value": LIVNO_ARTIST}}) == "\u00c0nt\u00f3 (User:Aradic-es)"
    # The same signature already flattened to text keeps the label; the account went with the markup.
    flat = "A\u00f1t\u00f3| \u00c0nt\u00f3 ( talk ) 10:10, 2 March 2010 (UTC)"
    assert commons.signature_text(flat) and commons._clean(flat) == "\u00c0nt\u00f3"
    # A signature whose label is the account is just the account.
    gibraltar = ('this version uploaded by <a href="//x/wiki/User:Denelson83" title="User:Denelson83">Denelson83</a> '
                 '(<a href="//x/wiki/User_talk:Denelson83" title="User talk:Denelson83">talk</a> \u00b7 '
                 '<a href="//x/wiki/Special:Contributions/Denelson83" title="Special:Contributions/Denelson83">contribs</a>)')
    assert commons._clean(gibraltar) == "this version uploaded by Denelson83"
    assert not commons.signature_text("Roland zh (talk page archive)")


def test_a_recording_credit_is_read_the_same_way(tmp_path):
    from src import audio

    class Http:
        def __init__(self):
            self.asked = []

        def get(self, url, params=None):
            titles = params["titles"].split("|")
            self.asked += titles
            return Answer({"query": {"pages": [
                {"title": t, "videoinfo": [{"derivatives": [{"transcodekey": "mp3", "src": "https://x/a.mp3"}],
                                            "extmetadata": {"LicenseShortName": {"value": "Public domain"},
                                                            "Artist": {"value": LIVNO_ARTIST}}}]}
                for t in titles]}})

    cache = tmp_path / "videoinfo.json"
    # One answer stored with the signature as it used to be read, one stored clean.
    cache.write_text(json.dumps({
        "Hr-Livno.ogg": {"author": "A\u00f1t\u00f3| \u00c0nt\u00f3 ( talk ) 10:10, 2 March 2010 (UTC)",
                         "licence": "Public domain", "missing": False, "mp3": "https://x/a.mp3",
                         "title": "File:Hr-Livno.ogg"},
        "Fi-Helsinki.ogg": {"author": "Ana", "licence": "CC0", "missing": False, "mp3": "https://x/b.mp3",
                            "title": "File:Fi-Helsinki.ogg"}}), encoding="utf-8")
    http = Http()
    got = audio.videoinfo(["Hr-Livno.ogg", "Fi-Helsinki.ogg"], http, cache)
    assert http.asked == ["File:Hr-Livno.ogg"]                 # the signed answer is asked again, the clean one not
    assert got["Hr-Livno.ogg"]["author"] == "\u00c0nt\u00f3 (User:Aradic-es)"
    assert got["Fi-Helsinki.ogg"]["author"] == "Ana"


def test_a_signature_never_takes_an_earlier_users_link():
    # A derived file names the original's author, then signs: the signature is the second user's alone.
    artist = ('<a href="//x/File:A.svg">A.svg</a> : <a href="//x/wiki/User:Sodacan" title="User:Sodacan">Sodacan</a> '
              'derivative work: <a href="//x/wiki/User:Fry1989" title="User:Fry1989">Fry1989</a> '
              '(<a href="//x/wiki/User_talk:Fry1989" title="User talk:Fry1989">talk</a>)')
    assert commons._clean(artist) == "A.svg : Sodacan derivative work: Fry1989"


def test_more_author_cells_are_read():
    # Bergamo's arms (revision 1236316155): `{{COAInformation}}` with `|author=`; the credit was empty.
    page = "{{COAInformation\n |blazon = x\n |author = {{U|Gb89.2}}\n |source = {{own based}}\n{{Attrib|File:A.svg|Mnemoc}}\n}}"
    assert commons.author_cell(page) == "{{U|Gb89.2}}"
    assert commons.credit_from_cell(commons.author_cell(page), render=None) == "Gb89.2"
    # A creator box gives its name, an external link its label.
    assert commons.author_text("{{Creator:Yevgeny Ukhnalyov}}") == "Yevgeny Ukhnalyov"
    assert commons.plain_credit("[http://katyshev.livejournal.com Katyshev]") == "Katyshev"


def test_a_creator_box_rendered_inside_another_template_leaves_its_name():
    rendered = ("Original: Tibor Piros (1922–2010) Description Hungarian graphic artist Date of birth/death "
                "27 January 1922 28 July 2010 Authority file : Q62648253 creator QS:P170,Q62648253 Vector: Thommy")
    cell = "{{AutVec|{{Creator|Wikidata=Q62648253}}|Thommy}}"
    assert commons.credit_from_cell(cell, lambda text: rendered) == "Original: Tibor Piros Vector: Thommy"
    assert commons.author_text("{{AutVec|{{Creator:Tibor Piros}}|Thommy}}") == "{{AutVec|Tibor Piros|Thommy}}"
