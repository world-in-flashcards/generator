"""The entity register, the code history and the key report (src/keys.py; approved 2026-10-20 by Jens
Nordmark (@nordmarj))."""
from __future__ import annotations

from pathlib import Path

import pytest

from src import keys
from src.keys import Entity, KeysError, Sources
from src.notes import derive_guid, guid_for

ROOT = Path(__file__).resolve().parents[1]
HEADER = "\t".join(keys.HISTORY_COLUMNS)


def history(*rows: str) -> str:
    return "\n".join([HEADER, *rows]) + "\n"


def row(old, new, kind="recoded", date="2026-09-15", evidence="git abc1234"):
    return "\t".join([old, new, date, f"{kind}: why", "", evidence, ""])


# ------------------------------------------------------------------------------------------ entities

def test_an_entity_table_is_read_strictly_and_every_problem_reported_at_once():
    text = "\t".join(keys.ENTITY_COLUMNS) + "\n" + "\n".join([
        "T000001\tFIN\tg1\tlive\t",
        "T000001\tSWE\tg2\tlive\t",          # repeated key
        "T000003\tFIN\tg3\tlive\t",          # repeated code
        "T000004\tNOR\tg1\tgone\t",          # repeated guid, bad status
        "X12\tDNK\tg5\tlive\t",              # bad key
    ]) + "\n"
    with pytest.raises(KeysError) as caught:
        keys.parse_entities(text)
    problems = "\n".join(caught.value.problems)
    for expected in ("key 'T000001' repeats", "code 'FIN' repeats", "guid 'g1' repeats",
                     "status 'gone'", "key 'X12'"):
        assert expected in problems


def test_mint_adds_only_new_codes_never_reuses_a_key_and_freezes_the_derived_guid():
    existing = [Entity("T000001", "FIN", "frozen-fin", keys.LIVE), Entity("T000007", "OLD", "x", keys.DEFUNCT)]
    new = keys.mint(existing, {"FIN": keys.LIVE, "SWE": keys.LIVE, "NOR.1_1": keys.DEFUNCT})
    assert [(e.key, e.code, e.status) for e in new] == [("T000008", "NOR.1_1", "defunct"), ("T000009", "SWE", "live")]
    assert new[1].guid == derive_guid("SWE")
    assert existing[0].guid == "frozen-fin"             # an existing row is never touched
    assert keys.next_key(existing, keys.PHYSICAL) == "P000001"


def _currency_rows(*rows):
    return [dict(zip(("key", "code", "codeStatus"), r)) for r in rows]


def test_currencies_are_minted_c_keys_iso_coded_in_code_order_then_the_rest_in_table_order():
    """Ruled 2026-12-22 by Jens Nordmark (@nordmarj): a currency is an entity of its own, keyed C000001..."""
    existing = [Entity("T000001", "FIN", "frozen-fin", keys.LIVE)]
    rows = _currency_rows(("", "USD", ""), ("", "-", ""), ("", "EUR", ""), ("", "PRB", "unofficial"))
    new, after = keys.mint_currencies(existing, rows)
    assert [(e.key, e.code) for e in new] == [("C000001", "ISO4217:EUR"), ("C000002", "ISO4217:USD"),
                                             ("C000003", "C000003"), ("C000004", "C000004")]
    assert after == ["C000002", "C000003", "C000001", "C000004"]
    assert new[0].guid == derive_guid("ISO4217:EUR") and new[2].guid == derive_guid("C000003")
    assert keys.next_key(existing, keys.TERRITORIAL) == "T000002"   # the card keys go on as they were
    again, after2 = keys.mint_currencies(existing + new, [{**r, "key": k} for r, k in zip(rows, after)])
    assert again == [] and after2 == after                           # a minted row is never minted twice


def test_a_currency_row_must_match_its_entity_and_a_code_is_never_minted_twice():
    entities = [Entity("C000001", "ISO4217:EUR", "g1", keys.LIVE), Entity("T000001", "FIN", "g2", keys.LIVE)]
    with pytest.raises(ValueError, match="ISO4217:EUR is already C000001's"):
        keys.mint_currencies(entities, _currency_rows(("", "EUR", "")))
    with pytest.raises(ValueError, match="C000001 is ISO4217:EUR in the register, not ISO4217:USD"):
        keys.mint_currencies(entities, _currency_rows(("C000001", "USD", "")))
    with pytest.raises(ValueError, match="key 'T000001' is no currency entity's"):
        keys.mint_currencies(entities, _currency_rows(("T000001", "USD", "")))
    with pytest.raises(ValueError, match="on two rows without a key"):
        keys.mint_currencies([], _currency_rows(("", "USD", ""), ("", "USD", "")))


def test_the_card_readers_never_see_a_currency_and_the_register_validates_its_codes(tmp_path):
    text = "\t".join(keys.ENTITY_COLUMNS) + "\n" + "\n".join([
        "T000001\tFIN\tg1\tlive\t", "C000001\tISO4217:EUR\tg2\tlive\t", "C000002\tC000002\tg3\tlive\t"]) + "\n"
    path = tmp_path / "entities.tsv"
    path.write_text(text, encoding="utf-8")
    assert [e.key for e in keys.load_entities(path)] == ["T000001"]
    assert [e.key for e in keys.load_entities(path, every=True)] == ["T000001", "C000001", "C000002"]
    assert [e.key for e in keys.currency_entities(path)] == ["C000001", "C000002"]
    assert keys.entity_guids(path) == {"FIN": "g1"}
    bad = "\t".join(keys.ENTITY_COLUMNS) + "\nC000001\tEUR\tg2\tlive\t\nT000001\tC000009\tg1\tlive\t\n"
    with pytest.raises(KeysError) as caught:
        keys.parse_entities(bad)
    problems = "\n".join(caught.value.problems)
    assert "neither ISO4217:<code> nor its own key" in problems and "code 'C000009' is not a code" in problems
    with pytest.raises(ValueError, match="would drop 2 row"):            # a list read without `every` lacks them
        keys.write_entities(path, keys.load_entities(path))


def test_the_minted_keys_are_written_into_the_empty_key_cells_only(tmp_path):
    path = tmp_path / "currencies.tsv"
    original = "key\tcurrencyEng\tcode\t#why\n\tEuro\tEUR\tx\nC000002\tUS dollar\tUSD\ty\n"
    path.write_text(original, encoding="utf-8")
    assert keys.fill_keys(path, ["C000001", "C000002"]) == 1
    assert path.read_text(encoding="utf-8-sig") == original.replace("\n\tEuro", "\nC000001\tEuro")
    with pytest.raises(ValueError, match="holds 'C000002', not 'C000003'"):
        keys.fill_keys(path, ["C000001", "C000003"])


def test_recode_moves_the_code_and_keeps_key_and_guid():
    entities = [Entity("T000001", "ISL.1_1", "g", keys.LIVE), Entity("T000002", "IS-2", "h", keys.LIVE)]
    moved, row = keys.recode(entities, [], "ISL.1_1", "IS-1", "recoded: the same region",
                             ruling="ruled 2026-10-03", evidence="git 505f3ee", date="2026-10-03")
    assert moved[0] == Entity("T000001", "IS-1", "g", keys.LIVE)
    assert row == {"old_code": "ISL.1_1", "new_code": "IS-1", "date": "2026-10-03", "reason": "recoded: the same region",
                   "ruling": "ruled 2026-10-03", "evidence": "git 505f3ee", "#note": "entity T000001"}
    for args, message in ((("XX.1_1", "IS-9"), "no entity row"), (("ISL.1_1", "IS-2"), "already T000002"),):
        with pytest.raises(ValueError, match=message):
            keys.recode(entities, [], *args, "recoded: x", evidence="e")
    with pytest.raises(ValueError, match="opens with `recoded:`"):
        keys.recode(entities, [], "ISL.1_1", "IS-1", "merged: x", evidence="e")
    with pytest.raises(ValueError, match="needs --evidence"):
        keys.recode(entities, [], "ISL.1_1", "IS-1", "recoded: x")


def test_retire_marks_defunct_and_writes_a_row_only_for_a_successor_kind():
    entities = [Entity("T000001", "AGO.5_1", "g", keys.LIVE)]
    gone, row = keys.retire(entities, "AGO.5_1", "")
    assert gone[0].status == keys.DEFUNCT and row is None
    gone, row = keys.retire(entities, "AGO.5_1", "split: into two provinces", evidence="Lei 14/24", new_code="AO-CDO")
    assert row["new_code"] == "AO-CDO" and row["old_code"] == "AGO.5_1"
    with pytest.raises(ValueError, match="merged:, split: or defunct:"):
        keys.retire(entities, "AGO.5_1", "recoded: no", evidence="e")


# ------------------------------------------------------------------------------------------- history

def test_the_history_refuses_a_live_old_code_a_loop_and_a_repeated_non_split():
    live = {"KE-01": keys.LIVE, "KE-02": keys.LIVE, "PRK.8_1": keys.DEFUNCT}
    with pytest.raises(KeysError, match="still a live entity's code"):
        keys.parse_history(history(row("KE-02", "KE-01")), live)
    with pytest.raises(KeysError, match="loops back"):
        keys.parse_history(history(row("A.1_1", "B.1_1", "merged"), row("B.1_1", "A.1_1", "merged")), live)
    with pytest.raises(KeysError, match="only a split may do"):
        keys.parse_history(history(row("KEN.1_1", "KE-01"), row("KEN.1_1", "KE-02")), live)
    # A defunct entity keeps its code, and its history row may start from it.
    keys.parse_history(history(row("PRK.8_1", "KE-01", "merged")), live)
    # A split names several successors.
    keys.parse_history(history(row("MDG.1_1", "KE-01", "split"), row("MDG.1_1", "KE-02", "split")), live)


def test_a_recoded_row_lands_on_a_card_and_only_a_successor_kind_may_name_another_code():
    live = {"KE-01": keys.LIVE}
    keys.parse_history(history(row("KEN.1_1", "KE-01")), live)
    keys.parse_history(history(row("XKO.1_1", "MID.1_1"), row("MID.1_1", "KE-01")), live)   # a chain
    with pytest.raises(KeysError, match="no card's"):
        keys.parse_history(history(row("KEN.9_1", "KE-99")), live)
    keys.parse_history(history(row("KEN.9_1", "KE-99", "merged")), live)
    keys.parse_history(history(row("KEN.8_1", "-", "defunct")), live)
    with pytest.raises(KeysError, match="defunct row only"):
        keys.parse_history(history(row("KEN.8_1", "-", "recoded")), live)
    with pytest.raises(KeysError, match="YYYY-MM-DD"):
        keys.parse_history(history(row("KEN.1_1", "KE-01", date="15/09/2026")), live)
    with pytest.raises(KeysError, match="must open with one of"):
        keys.parse_history(history(row("KEN.1_1", "KE-01", kind="renamed")), live)
    with pytest.raises(KeysError, match="no evidence"):
        keys.parse_history(history(row("KEN.1_1", "KE-01", evidence="")), live)


def test_former_codes_follow_the_chain_oldest_first():
    rows = keys.parse_history(history(row("XKO.1_1", "MID.1_1", date="2026-09-07"),
                                      row("MID.1_1", "KOS.1_1", date="2026-09-20"),
                                      row("ESB", "XAD", "merged", "2026-09-14"),
                                      row("WSB", "XAD", "merged", "2026-09-14")),
                              {"KOS.1_1": keys.LIVE, "XAD": keys.LIVE})
    formers = keys.former_codes(rows)
    assert formers["KOS.1_1"] == ["XKO.1_1", "MID.1_1"] and formers["XAD"] == ["ESB", "WSB"]


# ---------------------------------------------------------------------------------------- the report

def _sources() -> Sources:
    to = lambda best, share, back, verdict: [best, share, back, verdict]   # noqa: E731
    connections = {"countries": {"SWE": {"units": {
        "gadm": {"SWE.1_1": {"name": "x", "to": {"ne": to("SE-K", 0.98, 0.92, "same"),
                                                 "wb": to("SWE001", 0.6, 0.4, "split")}}},
        "ne": {"SE-K": {"name": "x", "iso": "SE-K", "iso_status": "ok", "to": {"gadm": to("SWE.1_1", 0.92, 0.98, "same")}}},
        "wb": {"SWE001": {"name": "x", "to": {}}}},
        "missing": {"cod": {"reason": "absent"}}}}}
    crosswalk = {"SWE.1_1": {"code": "SWE.1_1", "key": "SE-K", "key_verdict": "agreed", "key_from": ["gb", "ne"]}}
    return Sources(connections=connections, crosswalk=crosswalk, keys={"SWE.1_1": "SE-K"},
                   wikidata={"SWE.1_1": ["Q102377"]},
                   geonames={"SWE.1_1": {"region_geonameids": "2721357", "capital_items": "Q25789",
                                         "capital_geonameids": "2701713 | 2701714"}},
                   fotw={"SWE.1_1": ["se-10"]}, vexilla={"SWE": ["sweden_flag"], "SWE.1_1": ["by_label"]},
                   subdivision_sources={"SWE": "gadm"}, ne_adm1={"SE-K": ["SWE-262"]},
                   history=keys.parse_history(history(row("SWE.9_1", "SWE.1_1", "merged")), {"SWE.1_1": keys.LIVE}))


def test_the_report_joins_on_codes_and_counterparts_only():
    s = _sources()
    s.vexilla.pop("SWE.1_1")
    rows = {r["code"]: r for r in keys.build_rows(
        [Entity("T000002", "SWE.1_1", "g2", keys.LIVE), Entity("T000001", "SWE", "g1", keys.LIVE)], s)}
    sub = rows["SWE.1_1"]
    assert (sub["key"], sub["level"], sub["parent"], sub["dataset"], sub["card"]) == ("T000002", "1", "SWE", "gadm", "deck")
    assert sub["iso3166_2"] == sub["iso_candidate"] == "SE-K" and sub["iso_candidate_basis"] == "agreed"
    assert (sub["crosswalk_key"], sub["crosswalk_verdict"], sub["crosswalk_from"]) == ("SE-K", "agreed", "gb ne")
    assert (sub["gadm_unit"], sub["gadm_match"]) == ("SWE.1_1", "own")
    assert (sub["ne_unit"], sub["ne_adm1_code"], sub["ne_match"]) == ("SE-K", "SWE-262", "same 0.980/0.920")
    # A best match that does not draw the same unit is no counterpart; an absent dataset says why.
    assert sub["wb_unit"] == "" and sub["wb_match"] == "split 0.600/0.400 best SWE001"
    assert sub["cod_match"] == "missing: absent"
    assert sub["capital_geonames"] == "2701713 | 2701714" and sub["former_codes"] == "SWE.9_1"
    assert sub["vexilla"] == ""                       # a list page joins a country, never a unit
    top = rows["SWE"]
    assert (top["level"], top["parent"], top["iso3166_1Alpha2"], top["vexilla"]) == ("0", "", "SE", "sweden_flag")
    assert top["gadm_match"] == "" and top["iso_candidate"] == ""
    assert list(top) == list(keys.REPORT_COLUMNS) and keys.REPORT_COLUMNS[0] == "key"


def test_status_counts_the_iso_rekeying_candidates():
    s = _sources()
    entities = [Entity("T000002", "SWE.1_1", "g2", keys.LIVE), Entity("T000001", "SWE", "g1", keys.LIVE)]
    st = keys.status(keys.build_rows(entities, s), entities, {"SWE.1_1": keys.LIVE, "SWE": keys.LIVE, "NEW-1": keys.LIVE})
    assert st["iso_rekey"]["candidates"] == 1 and st["iso_rekey"]["by_basis"] == {"agreed": 1}
    assert st["iso_rekey"]["countries_whole"] == ["SWE"]
    assert st["cards_without_entity"] == ["NEW-1"]


def test_history_candidates_establish_renames_and_counterparts_and_leave_the_rest():
    s = _sources()
    s.connections["countries"]["KEN"] = {"units": {
        "gadm": {"KEN.1_1": {"name": "", "to": {"gb": ["KE-01", 0.98, 0.98, "same"]}},
                 "KEN.2_1": {"name": "", "to": {"gb": ["KE-02", 0.99, 0.3, "unmatched"]}},
                 "KEN.3_1": {"name": "", "to": {"gb": ["KE-02", 0.97, 0.3, "unmatched"]}},
                 "KEN.4_1": {"name": "", "to": {"gb": ["KE-04", 0.95, 0.1, "unmatched"]}},
                 "KEN.5_1": {"name": "", "to": {"gb": ["KE-03", 0.5, 0.9, "split"]}}},
        "gb": {"KE-01": {"name": "", "iso": "KE-01", "to": {}}, "KE-02": {"name": "", "iso": "KE-02", "to": {}},
               "KE-04": {"name": "", "iso": "KE-04", "to": {}},
               "KE-03": {"name": "", "iso": "KE-03", "to": {"gadm": ["KEN.5_1", 0.99, 0.5, "split"]}}}}}
    s.subdivision_sources["KEN"] = "gb"
    live = {c: keys.LIVE for c in ("KE-01", "KE-02", "KE-03", "KE-04", "KOS.1_1", "EE-45")}
    events = [{"commit": "abc1234", "date": "2026-09-14", "subject": "s", "ruling": "",
               "removed": ["KEN.1_1", "KEN.2_1", "KEN.3_1", "KEN.4_1", "KEN.5_1", "XKO.1_1", "EE-44", "KE-01"],
               "added": []}]
    est, unsure = keys.history_candidates(s, live, events)
    got = {r["old_code"]: (r["new_code"], keys.kind_of(r["reason"])) for r in est}
    assert got == {"KEN.1_1": ("KE-01", "recoded"), "KEN.2_1": ("KE-02", "merged"), "KEN.3_1": ("KE-02", "merged"),
                   "XKO.1_1": ("KOS.1_1", "recoded"), "EE-44": ("EE-45", "recoded")}
    # A lone unit inside a larger card, and a split, are left for a person; a live code is no change.
    assert {r["old_code"] for r in unsure} == {"KEN.4_1", "KEN.5_1"}
    assert keys.history_candidates(s, live, events, recorded=["KEN.1_1"])[0][0]["old_code"] != "KEN.1_1"


# --------------------------------------------------------------------------------- committed tables

def test_the_committed_entity_table_reads_and_freezes_the_guids_it_was_minted_with():
    """Seeded 2026-10-20 from HEAD (ab02ccd): every GUID is what the derivation gave that day. A GUID may
    differ from its code's derivation only where the code was recoded from a code it does derive from."""
    entities = keys.load_entities()
    history = keys.load_history(entities=keys.statuses(entities))
    formers = keys.former_codes(history)
    assert len(entities) >= 4087 and all(keys.KEY_RE.match(e.key) for e in entities)
    for e in entities:
        assert e.guid in {derive_guid(c) for c in [e.code, *formers.get(e.code, ())]}, e.code
    pinned = {e.code: e for e in entities}
    assert (pinned["ABW"].key, pinned["FIN"].guid, guid_for("FIN")) == ("T000001", "cJg|2KJC1!", "cJg|2KJC1!")
    assert pinned["PRK.8_1"].status == keys.DEFUNCT


def test_the_committed_code_history_reads_and_its_old_codes_left_the_deck():
    entities = keys.load_entities()
    rows = keys.load_history(entities=keys.statuses(entities))
    header = (ROOT / keys.HISTORY_FILE).read_text(encoding="utf-8-sig").splitlines()[0]
    assert tuple(header.split("\t")) == keys.HISTORY_COLUMNS
    by_old = {r["old_code"]: r for r in rows}
    # The backfill's anchors: GADM's prefix rewrite, ISO's renames, a source switch, the SBA merge.
    assert by_old["XKO.1_1"]["new_code"] == "KOS.1_1" and by_old["EE-44"]["new_code"] == "EE-45"
    assert by_old["ISL.2_1"]["new_code"].startswith("IS-") and by_old["ESB"]["new_code"] == "XAD"
    live = {e.code for e in entities if e.status == keys.LIVE}
    assert not live & set(by_old)


def test_a_physical_features_key_is_minted_from_its_table_and_read_by_no_card_reader(tmp_path):
    held = [keys.Entity("T000001", "FIN", "g1", keys.LIVE), keys.Entity("C000001", "ISO4217:SEK", "g2", keys.LIVE)]
    rows = [{"key": "", "code": "Q98"}, {"key": "", "code": "-"}, {"key": "", "code": "Q97"}]
    new, after = keys.mint_features(held, rows)
    assert after == ["P000001", "P000002", "P000003"]
    assert [e.code for e in new] == ["Q98", "P000002", "Q97"]
    assert [e.guid for e in new] == [derive_guid(e.code) for e in new]
    path = tmp_path / "entities.tsv"
    keys.write_entities(path, held + new)
    assert [e.key for e in keys.load_entities(path)] == ["T000001"]
    assert len(keys.load_entities(path, every=True)) == 5
    # a second run mints nothing, and a row whose item is held must carry its key
    assert keys.mint_features(held + new, [{**r, "key": k} for r, k in zip(rows, after)])[0] == []
    with pytest.raises(ValueError, match="already P000001"):
        keys.mint_features(held + new, [{"key": "", "code": "Q98"}])
    with pytest.raises(ValueError, match="neither"):
        keys.mint_features(held, [{"key": "", "code": "Atlantic"}])
