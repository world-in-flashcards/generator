"""The pronunciation mirror's parsing of query-service rows, and the choices that shape what it stores."""

from src import pronunciation as pr

E = "http://www.wikidata.org/entity/"
S = "http://www.wikidata.org/entity/statement/"
Q = "http://www.wikidata.org/prop/qualifier/"
RANK = "http://wikiba.se/ontology#"


def uri(value):
    return {"type": "uri", "value": value}


def lit(value, lang=None):
    out = {"type": "literal", "value": value}
    if lang:
        out["xml:lang"] = lang
    return out


def test_ids_come_back_as_the_api_writes_them():
    assert pr.entity_id(E + "Q90") == "Q90"
    assert pr.entity_id(E + "L7-F4") == "L7-F4"
    assert pr.statement_id(S + "Q1297-9a2f4eb6-4c09-53f9-5ffc-3d624684759b") == "Q1297$9a2f4eb6-4c09-53f9-5ffc-3d624684759b"
    assert pr.statement_id(S + "L7-F4-6ab3b35a-42f2") == "L7-F4$6ab3b35a-42f2"


def test_a_uuid_starting_like_a_form_id_is_not_read_as_one():
    assert pr.statement_id(S + "Q30-F1234567-4106") == "Q30$F1234567-4106"


def test_rank_and_commons_file():
    assert pr.rank(RANK + "PreferredRank") == "preferred"
    assert pr.rank(RANK + "DeprecatedRank") == "deprecated"
    assert pr.rank("nonsense") == "normal"
    assert pr.commons_file("http://commons.wikimedia.org/wiki/Special:FilePath/En%20-%20France.wav") == "En - France.wav"


def test_values_are_stored_plain():
    assert pr.value_of(uri(E + "Q150")) == "Q150"
    assert pr.value_of(uri("http://commons.wikimedia.org/wiki/Special:FilePath/Hu-francia.ogg")) == "Hu-francia.ogg"
    assert pr.value_of(lit("ʃɪˈkɔːɡoʊ")) == "ʃɪˈkɔːɡoʊ"
    assert pr.value_of(None) == ""


def test_batches_respect_the_politeness_limits():
    ids = [f"Q{n}" for n in range(1, 302)]
    assert [len(b) for b in pr.batches(ids)] == [150, 150, 1]
    assert [len(b) for b in pr.batches(ids, pr.LABEL_BATCH)][0] == 50
    assert pr.BATCH <= 150 and pr.LABEL_BATCH <= 50


def test_ids_order_by_number_not_by_text():
    assert pr.by_number(["Q100", "Q9", "Q30", "Q9"]) == ["Q9", "Q30", "Q100"]


def test_render_fills_values_and_the_per_property_template():
    text = pr.render(pr.statements_query("P898"), ["Q1", "Q2"])
    assert "VALUES ?item { wd:Q1 wd:Q2 }" in text
    assert "p:P898" in text and "ps:P898" in text and "%" not in text
    assert "p:P443" in pr.render(pr.forms_query("P443"), ["L1"])


def test_every_item_of_an_ambiguous_record_is_kept():
    records = [{"code": "AAA", "item": ["Q1", "Q2"]}, {"code": "BBB", "item": ["Q3"]}, {"code": "CCC", "item": []}]
    assert pr.region_items(records, ["AAA", "BBB", "CCC", "DDD"]) == {"AAA": ("Q1", "Q2"), "BBB": ("Q3",)}


def capital_row(item, st, cap, rank="Normal", start=None, end=None):
    row = {"item": uri(E + item), "st": uri(S + st), "cap": uri(cap), "rank": uri(RANK + rank + "Rank")}
    if start:
        row["start"] = lit(start)
    if end:
        row["end"] = lit(end)
    return row


def test_capitals_keep_rank_and_dates_and_drop_unknown_values():
    rows = [
        capital_row("Q142", "Q142-a", E + "Q90"),
        capital_row("Q142", "Q142-b", E + "Q84", end="1942-01-01T00:00:00Z"),
        capital_row("Q142", "Q142-c", "http://www.wikidata.org/.well-known/genid/abc"),
    ]
    links = pr.group_capitals(rows)["Q142"]
    assert [link["capital"] for link in links] == ["Q90", "Q84"]
    assert links[1]["end"].startswith("1942") and links[0]["statement"] == "Q142$a"


def test_current_capitals_prefer_preferred_and_drop_ended_and_deprecated():
    links = [
        {"capital": "Q1", "rank": "normal", "end": ""},
        {"capital": "Q2", "rank": "preferred", "end": ""},
        {"capital": "Q3", "rank": "preferred", "end": "2019-01-01"},
        {"capital": "Q4", "rank": "deprecated", "end": ""},
    ]
    assert [l["capital"] for l in pr.current(links)] == ["Q2"]
    assert [l["capital"] for l in pr.current(links[:1] + links[3:])] == ["Q1"]
    assert pr.current([links[2]]) == []


def statement_row(item, st, value, rank="Normal", pq=None, qvalue=None, prop="P898"):
    row = {"item": uri(E + item), "st": uri(S + st), "value": value, "rank": uri(RANK + rank + "Rank"),
           "prop": {"value": prop}}
    if pq:
        row["pq"] = uri(Q + pq)
        row["qvalue"] = qvalue
    return row


def test_a_statement_is_assembled_from_one_row_per_qualifier():
    rows = [
        statement_row("Q30", "Q30-x", lit("ˈmeɪ.ɹɪkə"), pq="P407", qvalue=uri(E + "Q1860")),
        statement_row("Q30", "Q30-x", lit("ˈmeɪ.ɹɪkə"), pq="P5237", qvalue=uri(E + "Q7976")),
        statement_row("Q30", "Q30-x", lit("ˈmeɪ.ɹɪkə"), pq="P5237", qvalue=uri(E + "Q120768597")),
        statement_row("Q30", "Q30-x", lit("ˈmeɪ.ɹɪkə"), pq="P5237", qvalue=uri(E + "Q7976")),
        statement_row("Q30", "Q30-y", lit("uːɛˈsɑː")),
    ]
    grouped = pr.group_statements(rows)["Q30"]["P898"]
    assert [s["statement"] for s in grouped] == ["Q30$x", "Q30$y"]
    assert grouped[0]["qualifiers"] == {"P407": ["Q1860"], "P5237": ["Q7976", "Q120768597"]}
    assert grouped[1]["qualifiers"] == {}


def test_a_monolingual_value_keeps_its_language_tag():
    rows = [statement_row("Q142", "Q142-n", lit("République française", "fr"), prop="P1448")]
    entry = pr.native_name_entry(pr.group_statements(rows)["Q142"]["P1448"][0])
    assert entry["value"] == "République française" and entry["lang"] == "fr" and entry["prop"] == "P1448"


TERMS = {
    "Q1860": {"label": "English", "P218": ["en"], "P220": ["eng"]},
    "Q150": {"label": "French", "P218": ["fr"]},
    "Q7976": {"label": "American English", "P305": ["en-US"]},
    "Q36236": {"label": "Malayalam", "P220": ["mal"], "P305": ["ml"]},
}


def test_language_code_prefers_iso_639_1_then_the_ietf_tag():
    assert pr.language_code(TERMS["Q1860"]) == "en"
    assert pr.language_code(TERMS["Q36236"]) == "ml"
    assert pr.language_code({"P220": ["zzz"]}) == "zzz"
    assert pr.language_code(None) == ""


def test_group_terms_collects_every_code():
    rows = [{"e": uri(E + "Q150"), "label": lit("French", "en"), "P218": lit("fr"), "P305": lit("fr")},
            {"e": uri(E + "Q150"), "P305": lit("fr-FR")}]
    assert pr.group_terms(rows)["Q150"] == {"label": "French", "P218": ["fr"], "P305": ["fr", "fr-FR"]}


def test_an_ipa_entry_resolves_language_variety_and_name_form():
    statement = {"prop": "P898", "statement": "Q1$a", "value": "pəˈɹiː", "rank": "normal",
                 "qualifiers": {"P407": ["Q1860"], "P5237": ["Q7976"], "P1810": ["Paris"]}}
    refs = {"Q1$a": [{"P854": ["https://example.org"]}]}
    entry = pr.pronunciation_entry(statement, TERMS, refs)
    assert (entry["value"], entry["lang"], entry["lang_label"]) == ("pəˈɹiː", "en", "English")
    assert entry["variety"] == "American English" and entry["name_form"] == "Paris"
    assert entry["references"] == refs["Q1$a"]


def test_an_audio_entry_names_the_file():
    statement = {"prop": "P443", "statement": "Q1$b", "value": "Fr-Paris.ogg", "rank": "normal",
                 "qualifiers": {"P407": ["Q150"]}}
    entry = pr.pronunciation_entry(statement, TERMS)
    assert entry["file"] == "Fr-Paris.ogg" and entry["lang"] == "fr" and "references" not in entry


def test_an_unresolvable_language_is_marked_not_dropped():
    lang, item, label = pr.resolve_languages(["Q999"], TERMS)
    assert (lang, item, label) == ("?", "Q999", "Q999")


def test_references_group_by_statement():
    rows = [{"st": uri(S + "Q1-a"), "ref": uri("r1"), "rp": uri("http://www.wikidata.org/prop/reference/P854"),
             "rvalue": lit("https://example.org")},
            {"st": uri(S + "Q1-a"), "ref": uri("r1"), "rp": uri("http://www.wikidata.org/prop/reference/P813"),
             "rvalue": lit("2020-01-01")}]
    assert pr.group_references(rows) == {"Q1$a": [{"P854": ["https://example.org"], "P813": ["2020-01-01"]}]}


def test_lexemes_merge_both_links_and_all_lemmas():
    senses = [{"item": uri(E + "Q90"), "sense": uri(E + "L1-S1"), "lexeme": uri(E + "L1"),
               "lemma": lit("Paris", "fr"), "lang": uri(E + "Q150")}]
    subject = [{"item": uri(E + "Q90"), "lexeme": uri(E + "L1"), "lemma": lit("Paris", "fr"), "lang": uri(E + "Q150")}]
    entry = pr.group_lexemes(senses, subject)["Q90"]["L1"]
    assert entry["via"] == ["P5137", "P6254"] and entry["senses"] == ["L1-S1"] and entry["lemmas"] == {"fr": "Paris"}


def test_a_form_statement_without_p407_takes_its_lexemes_language():
    rows = [{"lexeme": uri(E + "L1"), "form": uri(E + "L1-F1"), "rep": lit("Paris", "fr"), "st": uri(S + "L1-F1-z"),
             "value": lit("pa.ʁi"), "rank": uri(RANK + "NormalRank"), "kind": {"value": "P898"}}]
    forms = pr.group_forms(rows, TERMS)
    assert forms["L1"][0]["representations"] == {"fr": "Paris"}
    lexeme = {"lexeme": "L1", "via": ["P5137"], "senses": ["L1-S1"], "lemmas": {"fr": "Paris"}, "language_item": "Q150"}
    record = pr.lexeme_record(lexeme, forms["L1"], TERMS)
    ipa = record["forms"][0]["ipa"][0]
    assert (ipa["value"], ipa["lang"], ipa["lang_from"], ipa["statement"]) == ("pa.ʁi", "fr", "lexeme", "L1-F1$z")


def test_labels_are_kept_in_english_mul_and_native_languages_only():
    labels = {"en": "Serbia", "sr": "Србија", "sr-el": "Srbija", "de": "Serbien", "mul": "Srbija"}
    assert pr.keep_labels(labels, {"sr"}) == {"en": "Serbia", "mul": "Srbija", "sr": "Србија", "sr-el": "Srbija"}


def test_official_name_tags_do_not_widen_the_labels():
    record = {"native_names": [{"prop": "P1705", "lang": "fr"}, {"prop": "P1448", "lang": "sv"}],
              "official_languages": [{"code": "fr"}], "ipa": [{"lang": "en | fr"}, {"lang": ""}]}
    assert pr.item_languages(record) == {"fr", "en"}


def test_index_row_counts_current_capitals_and_marks_the_rest():
    capitals = {"Q1": [
        {"capital": "Q10", "rank": "normal", "start": "", "end": "", "statement": "Q1$a"},
        {"capital": "Q11", "rank": "normal", "start": "", "end": "1990-01-01T00:00:00Z", "statement": "Q1$b"},
    ]}
    records = {
        "Q1": {"ipa": [{"lang": "fr"}], "audio": [{}], "lexemes": []},
        "Q10": {"ipa": [{"lang": "fr"}, {"lang": ""}], "audio": [], "lexemes": [
            {"forms": [{"ipa": [{"lang": "fr"}], "audio": []}]}]},
        "Q11": {"ipa": [{"lang": "de"}], "audio": [], "lexemes": []},
    }
    row = pr.index_row("AAA", ("Q1",), capitals, records)
    assert row["capital_items"] == "Q10 | Q11 (ended 1990-01-01)"
    assert (row["region_ipa_count"], row["capital_ipa_count"], row["capital_lexeme_ipa_count"]) == (1, 2, 1)
    assert row["languages"] == "fr, (none)" and row["flags"] == ""


def test_index_row_flags_the_gaps():
    assert pr.index_row("AAA", (), {}, {})["flags"] == "no-region-item"
    row = pr.index_row("BBB", ("Q1", "Q2"), {}, {"Q1": {"ipa": [], "audio": [], "lexemes": []}})
    assert row["flags"] == "ambiguous-region-item, no-capital"
    capitals = {"Q1": [{"capital": "Q5", "rank": "preferred", "start": "", "end": "", "statement": "a"},
                       {"capital": "Q6", "rank": "normal", "start": "", "end": "", "statement": "b"}]}
    assert pr.index_row("CCC", ("Q1",), capitals, {})["capital_items"] == "Q5 | Q6 (not preferred)"


def test_language_names_split_on_the_slash():
    assert pr.language_names("Irish / English") == ["Irish", "English"]
    assert pr.language_names("English/ Scots / Scottish Gaelic") == ["English", "Scots", "Scottish Gaelic"]
    assert pr.language_names("") == []


def test_an_entry_matches_the_rows_language_by_code_or_label():
    french = {"lang": "fr", "lang_label": "French"}
    assert pr.entry_matches_language(french, ["French", "Corsican"])
    assert not pr.entry_matches_language(french, ["English"])
    assert pr.entry_matches_language({"lang": "nb", "lang_label": "Bokmål"}, ["Norwegian"])
    assert pr.entry_matches_language({"lang": "?", "lang_label": "Moore"}, ["Mooré"])
    assert not pr.entry_matches_language({"lang": "", "lang_label": ""}, ["French"])


def test_the_request_names_no_person():
    from src.wikidata import USER_AGENT

    assert "@" not in USER_AGENT


# --- some codes pulled again and merged into the store --------------------------------------------------------------


def _link(code, role, **more):
    return {"code": code, "role": role, **more}


def test_added_codes_join_the_store_and_no_other_code_moves():
    # Namur is Wallonia's capital in the store already; the province of Namur, a new card, names it too.
    store = {
        "Q231": {"item": "Q231", "role": ["region"], "codes": [_link("BE-WAL", "region")], "labels": {"en": "Wallonia"}},
        "Q134121": {"item": "Q134121", "role": ["capital"], "codes": [_link("BE-WAL", "capital", via="Q231")],
                    "labels": {"en": "Namur", "wa": "Nameur"}, "ipa": ["old"]},
        "Q90": {"item": "Q90", "role": ["capital"], "codes": [_link("FRA", "capital", via="Q142")], "labels": {}},
    }
    index = [{"code": "BE-WAL", "region_item": "Q231"}, {"code": "FRA", "region_item": "Q142"}]
    pulled = {
        "Q1125": {"item": "Q1125", "role": ["region"], "codes": [_link("BE-WNA", "region")], "labels": {"en": "Namur"}},
        "Q134121": {"item": "Q134121", "role": ["capital"], "codes": [_link("BE-WNA", "capital", via="Q1125")],
                    "labels": {"en": "Namur", "nl": "Namen"}, "ipa": ["new"]},
    }
    items, rows = pr.merged(store, index, pulled, [{"code": "BE-WNA", "region_item": "Q1125"}], ["BE-WNA"])
    by_item = {r["item"]: r for r in items}
    assert [r["item"] for r in items] == ["Q90", "Q231", "Q1125", "Q134121"]        # by Q number
    namur = by_item["Q134121"]
    assert [(l["code"], l["role"]) for l in namur["codes"]] == [("BE-WAL", "capital"), ("BE-WNA", "capital")]
    assert namur["ipa"] == ["new"] and namur["labels"] == {"en": "Namur", "wa": "Nameur", "nl": "Namen"}
    assert by_item["Q90"] is store["Q90"] and by_item["Q231"] is store["Q231"]
    assert [r["code"] for r in rows] == ["BE-WAL", "FRA", "BE-WNA"]


def test_a_code_pulled_again_loses_the_links_it_no_longer_has():
    # The capital moved: the old capital's item served only this code and leaves; one serving another code stays.
    store = {
        "Q1": {"item": "Q1", "role": ["region"], "codes": [_link("XX-1", "region")], "labels": {}},
        "Q5": {"item": "Q5", "role": ["capital"], "codes": [_link("XX-1", "capital", via="Q1")], "labels": {}},
        "Q6": {"item": "Q6", "role": ["region", "capital"],
               "codes": [_link("XX-1", "capital", via="Q1"), _link("XX-2", "region")], "labels": {}},
    }
    index = [{"code": "XX-1", "region_item": "Q1", "capital_items": "Q5 | Q6"}, {"code": "XX-2", "region_item": "Q6"}]
    pulled = {
        "Q1": {"item": "Q1", "role": ["region"], "codes": [_link("XX-1", "region")], "labels": {}},
        "Q7": {"item": "Q7", "role": ["capital"], "codes": [_link("XX-1", "capital", via="Q1")], "labels": {}},
    }
    items, rows = pr.merged(store, index, pulled, [{"code": "XX-1", "region_item": "Q1", "capital_items": "Q7"}],
                            ["XX-1"])
    by_item = {r["item"]: r for r in items}
    assert sorted(by_item) == ["Q1", "Q6", "Q7"]
    assert by_item["Q6"]["codes"] == [_link("XX-2", "region")] and by_item["Q6"]["role"] == ["region"]
    assert rows == [{"code": "XX-1", "region_item": "Q1", "capital_items": "Q7"}, {"code": "XX-2", "region_item": "Q6"}]


# --- a record a later pull replaces is kept ----------------------------------------------------------

def _item(item, ipa, fetched="2026-09-15T11:00:00Z", codes=("FIN",)):
    return {"item": item, "role": ["region"], "codes": [_link(c, "region") for c in codes], "labels": {"en": item},
            "native_names": [], "official_languages": [], "ipa": [{"value": ipa, "statement": f"{item}$1"}],
            "audio": [], "lexemes": [], "fetched": fetched}


def test_a_replaced_record_is_kept_as_it_stood_and_an_unchanged_one_is_not(tmp_path):
    old = {"Q1": _item("Q1", "a"), "Q2": _item("Q2", "b"), "Q3": _item("Q3", "c"), "Q4": _item("Q4", "d")}
    new = {"Q1": _item("Q1", "a", fetched="2026-12-10T08:00:00Z", codes=("FIN", "ALA")),   # the same, fetched again
           "Q2": _item("Q2", "B", fetched="2026-12-10T08:00:00Z"),                        # Wikidata says something else
           "Q4": _item("Q4", "d")}                                                        # Q3 is no longer held
    assert pr.keep_replaced(tmp_path, old, new) == 2
    assert pr.load_replaced(tmp_path) == [old["Q2"], old["Q3"]]
    assert pr.keep_replaced(tmp_path, new, {**new, "Q2": _item("Q2", "BB")}) == 1          # appended, never rewritten
    assert [(r["item"], r["ipa"][0]["value"], r["fetched"][:10]) for r in pr.load_replaced(tmp_path)] == [
        ("Q2", "b", "2026-09-15"), ("Q3", "c", "2026-09-15"), ("Q2", "B", "2026-12-10")]
    assert pr.keep_replaced(tmp_path, new, new) == 0 and len(pr.load_replaced(tmp_path)) == 3


def test_adding_codes_keeps_the_records_it_replaces(tmp_path, monkeypatch):
    import csv
    import json

    def write(dest, items, codes):
        dest.mkdir(parents=True, exist_ok=True)
        (dest / pr.ITEMS_FILE).write_text("".join(json.dumps(r) + "\n" for r in items), encoding="utf-8")
        with open(dest / pr.INDEX_FILE, "w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=pr.INDEX_COLUMNS, delimiter="\t", lineterminator="\n")
            writer.writeheader()
            writer.writerows({"code": c} for c in codes)

    write(tmp_path, [_item("Q1", "a", codes=("FIN",)), _item("Q2", "b", codes=("SWE",))], ["FIN", "SWE"])

    def pull(codes, dest, *args, **kwargs):
        write(dest, [_item("Q1", "A", fetched="2026-12-10T08:00:00Z", codes=("FIN",))], ["FIN"])
        return {"codes": 1}

    monkeypatch.setattr(pr, "pull", pull)
    pr.add(["FIN"], tmp_path, report=tmp_path / "none.json")
    assert {i: r["ipa"][0]["value"] for i, r in pr.load_items(tmp_path).items()} == {"Q1": "A", "Q2": "b"}
    assert [(r["item"], r["ipa"][0]["value"], r["fetched"]) for r in pr.load_replaced(tmp_path)] == [
        ("Q1", "a", "2026-09-15T11:00:00Z")]
