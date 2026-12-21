"""Scoring a model against the researched categories, and the guards that keep a farmed-out answer checkable."""

import json

from src import categoryread as cr

CLAUSE = ("What each source says: GADM 4.1 `Province` on AFG.10_1, the dataset this card is drawn "
          "from; Natural Earth `Province` on AF-GHO (same); Overture `province` on AF-GHO (same); "
          "ISO 3166-2 register `province` for AF-GHO; Wikidata P31 `province of Afghanistan`, "
          "`region` https://www.wikidata.org/wiki/Q186392. Recheck in reports/connections.json")


def test_sources_said_reads_every_source_back_out_of_a_reason():
    got = cr.sources_said("`province`: the term the derivation gave. NOT RESEARCHED. " + CLAUSE)
    assert got == {"gadm": ["Province"], "ne": ["Province"], "ovt": ["province"],
                   "register": ["province"], "wikidata_p31": ["province of Afghanistan", "region"]}
    assert cr.sources_said("a reason with no source clause") == {}


def test_the_clause_ends_with_its_own_sentence_once_the_recheck_pointer_is_gone():
    """`#why` is content-only since 2026-11-17: "Recheck in reports/connections.json" is dropped, so the clause
    ends at its own `. `, or at a `; ` that opens no other source - never in a later Wikidata or GADM mention."""
    want = {"gadm": ["Province"], "ne": ["Province"], "ovt": ["province"],
            "register": ["province"], "wikidata_p31": ["province of Afghanistan", "region"]}
    bare = CLAUSE.split(". Recheck", 1)[0]
    for tail in (". Wikidata P31 `later`, GADM 4.1 `Later` on AFG.9_1, x", "; confirmed 2026-10-01 against "
                 "wiki:en:1@2 `Wikidata P31 `later``", ""):
        assert cr.sources_said("`province`: NOT RESEARCHED. " + bare + tail) == want


def _notes(tmp_path, rows):
    path = tmp_path / "regions.tsv"
    body = "code\tplaceEng\tcategory\t#why\n" + "".join(
        f"{code}\t{name}\t{cat}\tcategory: {why} {CLAUSE}\n" for code, name, cat, why in rows)
    path.write_text(body, encoding="utf-8")
    return path


def test_a_group_is_a_gate_question_only_if_every_unit_was_researched(tmp_path):
    notes = _notes(tmp_path, [
        ("AFG.1_1", "Badakhshan", "province", "researched"),
        ("AFG.2_1", "Badghis", "province", "NOT RESEARCHED: a seeded row"),
        ("AGO.1_1", "Bengo", "province", "researched"),
        ("AFG", "Afghanistan", "sovereign state", "level 0 has its own rule"),
    ])
    gate, live = cr.bundle(notes, root=tmp_path / "no-mirror")
    assert [q["id"] for q in live] == ["AFG::province"]              # mixed: live work
    assert [(q["id"], q["KNOWN_ANSWER"]) for q in gate] == [("AGO::province", "province")]
    assert live[0]["units"] == 2
    assert all("::sovereign" not in q["id"] for q in gate + live)   # level 0 excluded


def test_the_prompt_never_shows_the_answer():
    q = {"id": "POL::voivodeship", "country_iso3": "POL", "KNOWN_ANSWER": "voivodeship"}
    assert "KNOWN_ANSWER" not in cr.prompt(q)


def test_a_quote_is_checked_against_the_prompt_as_sent():
    # A quote spanning a brace, copied as the model saw it (indented), is in the prompt as sent
    # and NOT in a compact re-rendering - so the check must be built from what was sent.
    q = {"id": "AUT::state", "what_each_dataset_calls_them": {"gadm": {"State": 9}}}
    shown = [cr.prompt(q)]
    spans_a_brace = '"gadm": {\n   "State": 9\n  }'
    assert cr.unsupplied([spans_a_brace], shown) == []
    assert cr.unsupplied([spans_a_brace], [json.dumps(q)]) == [spans_a_brace]


def test_the_check_is_strict_a_dequoted_key_is_not_verbatim():
    # What the 2026-09-20 rejections actually were: `State: 9` for `"State": 9`.
    shown = [cr.prompt({"id": "AUT::state", "what_each_dataset_calls_them": {"gadm": {"State": 9}}})]
    assert cr.unsupplied(["State: 9"], shown) == ["State: 9"]
    assert cr.unsupplied(["Austria has nine Bundeslaender"], shown) == ["Austria has nine Bundeslaender"]
    assert cr.unsupplied(['  "State":   9  '], shown) == []              # whitespace aside
    # The id is `<ISO3>::<term>` - the answer - and is never shown (2026-09-30), so it cannot be quoted.
    assert cr.unsupplied(["AUT::state"], shown) == ["AUT::state"]


def _write(path, recs):
    path.write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")


def test_the_last_answer_wins_and_an_empty_one_is_a_miss_not_a_gap(tmp_path):
    path = tmp_path / "a.jsonl"
    _write(path, [{"id": "X", "term": "province"}, {"id": "X", "term": "region"},
                  {"id": "Y", "term": ""}, {"id": "Z", "error": "timeout"}])
    assert {k: v["term"] for k, v in cr.load_answers(path).items()} == {"X": "region", "Y": ""}
    assert set(cr.load_answers(path, answered_only=True)) == {"X"}   # what a resume re-asks


def _q(qid, answer, units, words):
    return {"id": qid, "units": units, "KNOWN_ANSWER": answer,
            "what_each_dataset_calls_them": {"gadm": {w: units for w in words}}}


def test_score_separates_the_hard_questions_and_counts_parroting():
    gate = {q["id"]: q for q in (
        _q("POL::voivodeship", "voivodeship", 16, ["Voivodeship"]),   # easy: a dataset says it
        _q("AZE::city", "city", 10, ["Municipality"]),                # hard: none does
        _q("SLE::area", "area", 1, ["District"]))}
    answers = {"POL::voivodeship": {"term": "voivodeship"},
               "AZE::city": {"term": "municipality"},
               "SLE::area": {"term": ""}}
    t = cr.score(gate, answers)["tally"]
    assert (t["n"], t["hit"], t["hard_n"], t["hard_hit"], t["parroted"]) == (3, 1, 2, 0, 2)


def test_unanimity_counts_only_questions_every_model_answered():
    gate = {q["id"]: q for q in (_q("A::x", "x", 1, []), _q("B::y", "y", 1, []), _q("C::z", "z", 1, []))}
    one = {"A::x": {"term": "x"}, "B::y": {"term": "wrong"}, "C::z": {"term": "z"}}
    two = {"A::x": {"term": "x"}, "B::y": {"term": "wrong"}}
    assert cr.unanimity(gate, {"m1": one, "m2": two}) == {"shared": 2, "unanimous": 2, "right": 1}


def test_norm_ignores_case_articles_and_a_trailing_full_stop():
    assert cr.norm("  The Province. ") == "province"
    assert cr.norm("An  Autonomous   Region") == "autonomous region"
    # An article only counts as a leading word: "Theatre" keeps its "the".
    assert cr.norm("Theatre district") == "theatre district"
