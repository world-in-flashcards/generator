"""The Currency notes: the table's checks, the generated fields, the recordings, the identity and the package.

The synthetic tests read nothing outside the repository; the last one reads the committed tables and the recordings,
and skips where those are not there.
"""

import zipfile
from pathlib import Path

import pytest
from wif_deck.package import CURRENCY_DECK_ID, CURRENCY_DECK_NAME

from src import currencies, keys
from src.currencies import CurrencySet, CurrencyTableError, build_notes, own_values
from src.notes import derive_guid

WHY_ALL = (" ;; ".join(f"{f}: read from https://en.wikipedia.org/wiki/X" for f in currencies.TABLE_FIELDS))
LISTED = {"USD": {"CcyNm": "US Dollar", "CcyNbr": "840", "CcyMnrUnts": "2"},
          "CAD": {"CcyNm": "Canadian Dollar", "CcyNbr": "124", "CcyMnrUnts": "2"},
          "TWD": {"CcyNm": "New Taiwan Dollar", "CcyNbr": "901", "CcyMnrUnts": "2"},
          "CNY": {"CcyNm": "Yuan Renminbi", "CcyNbr": "156", "CcyMnrUnts": "2"}}


def _row(key, name, code, **more):
    return {"key": key, "currencyEng": name, "code": code, "#why": WHY_ALL, **more}


ROWS = [
    _row("C000001", "United States dollar", "USD", symbol="$", subunit1="cent", subunit1Ratio="100",
         subunit2="dime", subunit2Ratio="10", subunit3="mill", subunit3Ratio="1000"),
    _row("C000002", "Canadian dollar", "CAD", symbol="$", subunit1="cent", subunit1Ratio="100"),
    _row("C000003", "New Taiwan dollar", "TWD", symbol="NT$", subunit1="Fen", subunit1Ratio="100"),
    _row("C000004", "Renminbi", "CNY", symbol="¥", subunit1="fen", subunit1Ratio="100", subunit2="jiao",
         subunit2Ratio="10"),
    _row("C000005", "Transnistrian ruble", "PRB", codeStatus="unofficial", symbol="руб."),
    _row("C000006", "Somaliland shilling", "-", symbol="Sl.Sh.", subunit1="-"),
]
USERS = {"USD": ["USA", "ECU"], "CAD": ["CAN"], "TWD": ["TWN"], "CNY": ["CHN"],
         "name:Transnistrian ruble": ["XTR"], "name:Somaliland shilling": ["SOL"]}
NAMES = {"USA": "United States", "ECU": "Ecuador", "CAN": "Canada", "TWN": "Taiwan", "CHN": "China",
         "XTR": "Transnistria", "SOL": "Somaliland"}


def _entities(rows=ROWS):
    """The register's rows for these table rows, under the keys they carry."""
    out = []
    for r in rows:
        code = keys.currency_entity_code(r) or r["key"]
        out.append(keys.Entity(r["key"], code, derive_guid(code), keys.LIVE))
    return out


def _guids(rows=ROWS):
    return currencies.guids(rows, _entities(rows))


def _build(rows=ROWS, users=USERS, **kw):
    notes = build_notes(rows, _guids(rows), users, NAMES, LISTED, {}, {}, Path("."), {}, resolver=None, **kw)
    return {n.key: n for n in notes}


def test_a_shared_sign_or_subunit_name_asks_nothing():
    signs, names = own_values(ROWS)
    assert "$" not in signs and {"nt$", "¥", "руб", "slsh"} <= signs
    # `cent` twice, `fen` and `Fen` once each but the same name case aside: neither is asked.
    assert "cent" not in names and "fen" not in names and {"dime", "mill", "jiao"} <= names
    notes = _build()
    usd = notes["C000001"].fields
    assert "symbolOwn" not in usd and "subunit1Own" not in usd
    assert usd["subunit2Own"] == "dime" and usd["subunit3Own"] == "mill"


def test_signs_are_compared_folded_and_against_the_exclusions(tmp_path):
    rows = [_row("C000001", "United States dollar", "USD", symbol="kr"),
            _row("C000002", "Canadian dollar", "CAD", symbol="Kr."),
            _row("C000003", "New Taiwan dollar", "TWD", symbol="฿"),
            _row("C000004", "Renminbi", "CNY", symbol="B/."), *ROWS[4:]]
    assert own_values(rows)[0] == {"฿", "b/", "руб", "slsh"}
    path = tmp_path / "s.tsv"
    path.write_text("sign\tcurrency\talso\t#why\n฿\tTHB\tPAB\t*: x\n", encoding="utf-8")
    notes = _build(rows, shared_signs=currencies.load_sign_exclusions(path))
    assert "symbolOwn" not in notes["C000003"].fields and "symbolOwn" not in notes["C000001"].fields
    assert notes["C000004"].fields["symbolOwn"] == "B/."        # the sign as written, not folded
    path.write_text("sign\tcurrency\talso\t#why\n฿\tTHB\t\t\n", encoding="utf-8")
    with pytest.raises(CurrencyTableError) as err:
        currencies.load_sign_exclusions(path)
    assert "the other currency" in str(err.value) and "no `#why`" in str(err.value)
    assert currencies.load_sign_exclusions(None) == {}


def test_a_sign_no_font_has_is_drawn_in_the_text_colour(tmp_path):
    (tmp_path / "C000003.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="10"><defs><style>.a{fill:#f00}</style></defs>'
        '<g transform="translate(1,2)"><path class="a" d="M0,0h5\n v5z"/></g></svg>', encoding="utf-8")
    with pytest.raises(CurrencyTableError, match="no row with a source"):
        currencies.load_signs(tmp_path)
    (tmp_path / "sources.tsv").write_text(
        "file\tsource\tlicence\tcredit\tnote\tkeyline\nC000003.svg\thttps://e.org/x\tPublic domain\tA & B\t\t\n", encoding="utf-8")
    note = _build(sign_pictures=currencies.load_signs(tmp_path))["C000003"].fields
    assert 'viewBox="0 0 20 10"' in note["symbol"] and 'fill="currentColor"' in note["symbol"] and "#f00" not in note["symbol"]
    assert '<g transform="translate(1,2)"><path d="M0,0h5 v5z"/></g>' in note["symbol"]
    assert note["symbolOwn"] == note["symbol"] and "A &amp; B, Public domain" in note["source"]
    assert currencies.load_signs(None) == {} and _build()["C000003"].fields["symbol"] == "NT$"


def test_the_codes_are_checked_against_list_one():
    notes = _build()
    assert notes["C000001"].fields["isoNumeric"] == "840" and notes["C000001"].fields["minorUnits"] == "2"
    prb = notes["C000005"].fields
    assert prb["code"] == "PRB" and prb["codeStatus"] == "unofficial" and "isoNumeric" not in prb
    assert notes["C000006"].fields["code"] == ""            # `-` in the table: no code, no code cards
    wrong = ROWS[:4] + [_row("C000005", "Transnistrian ruble", "PRB", symbol="руб.")] + ROWS[5:]
    with pytest.raises(CurrencyTableError, match="not in ISO 4217 List One"):
        build_notes(wrong, _guids(ROWS), USERS, NAMES, LISTED, {}, {}, Path("."), {})
    usd = [_row("C000001", "United States dollar", "USD", codeStatus="unofficial")]
    with pytest.raises(CurrencyTableError, match="in List One but marked unofficial"):
        build_notes(usd, {"C000001": "g"}, USERS, NAMES, LISTED, {}, {}, Path("."), {})


def test_the_places_are_the_cards_naming_it_by_name_and_a_codeless_one_by_its_title():
    notes = _build()
    assert notes["C000001"].fields["places"] == "Ecuador, United States"
    assert notes["C000005"].fields["places"] == "Transnistria"
    with pytest.raises(CurrencyTableError, match="no card's `currency` cell names it"):
        _build(users={k: v for k, v in USERS.items() if k != "CAD"})


def test_the_guid_is_the_registers_frozen_one():
    """Ruled 2026-12-22 by Jens Nordmark (@nordmarj): a currency is an entity keyed C000001..., its GUID minted once."""
    notes = _build()
    assert notes["C000001"].guid == derive_guid("ISO4217:USD")
    assert notes["C000006"].guid == derive_guid("C000006")             # no ISO code: its own key is its code
    assert notes["C000005"].guid == derive_guid("C000005")             # an unofficial code is no ISO code
    assert len({n.guid for n in notes.values()}) == len(notes)
    entities = _entities()
    moved = [e if e.key != "C000002" else keys.Entity(e.key, e.code, "frozen-guid", e.status) for e in entities]
    assert currencies.guids(ROWS, moved)["C000002"] == "frozen-guid"   # read from the register, never recomputed
    with pytest.raises(CurrencyTableError, match="no entities.tsv row"):
        currencies.guids(ROWS, entities[:-1])
    with pytest.raises(CurrencyTableError, match="entities.tsv holds ISO4217:USD, the table ISO4217:CAD"):
        currencies.guids([{**ROWS[0], "code": "CAD"}], entities)


def test_the_table_refuses_a_value_without_a_reason_and_a_bad_ratio(tmp_path):
    path = tmp_path / "currencies.tsv"
    cols = ["key", "currencyEng", "code", "subunit1", "subunit1Ratio", "#why"]
    path.write_text("\t".join(cols) + "\nC000001\tUnited States dollar\tUSD\tcent\t1/100\tcurrencyEng: x\n"
                    "\tCanadian dollar\tCAD\t\t\tcurrencyEng: x ;; code: x\n", encoding="utf-8")
    with pytest.raises(CurrencyTableError) as err:
        currencies.load_table(path)
    assert "is not a denominator" in str(err.value) and "code has a value and no `#why`" in str(err.value)
    assert "'' is not a currency key" in str(err.value)


def test_the_table_refuses_a_subunit_with_no_fraction_every_one_at_once(tmp_path):
    path = tmp_path / "currencies.tsv"
    cols = ["key", "currencyEng", "code", "subunit1", "subunit1Ratio", "subunit2", "subunit2Ratio", "#why"]
    why = "currencyEng: x ;; code: x ;; subunit1: x ;; subunit1Ratio: x ;; subunit2: x ;; subunit2Ratio: x"
    path.write_text("\t".join(cols) + f"\nC000001\tUnited States dollar\tUSD\tcent\t\tdime\t10\t{why}\n"
                    f"C000002\tVenezuelan digital bolívar\tVED\tcéntimo\t100\tmill\t\t{why}\n"
                    f"C000003\tJapanese yen\tJPY\t-\t\t\t\t{why}\n", encoding="utf-8")
    with pytest.raises(CurrencyTableError) as err:
        currencies.load_table(path)
    message = str(err.value)
    assert "line 2: subunit1 'cent' has no subunit1Ratio" in message
    assert "line 3: subunit2 'mill' has no subunit2Ratio" in message
    assert "line 4" not in message                                     # `-`, no subunit: no fraction wanted
    path.write_text("\t".join(cols) + f"\nC000003\tJapanese yen\tJPY\t-\t\t\t\t{why}\n", encoding="utf-8")
    assert [r["key"] for r in currencies.load_table(path)] == ["C000003"]


def test_a_deliberately_blank_subunit_reaches_the_note_empty_as_a_deliberately_blank_code_does():
    rows = ROWS[:5] + [_row("C000006", "Somaliland shilling", "-", symbol="Sl.Sh.", subunit1="-"),
                       _row("C000007", "Japanese yen", "JPY", symbol="¥", subunit1="-", subunit2="-")]
    listed = {**LISTED, "JPY": {"CcyNm": "Yen", "CcyNbr": "392", "CcyMnrUnts": "0"}}
    notes = {n.key: n for n in build_notes(rows, _guids(rows), {**USERS, "JPY": ["JPN"]}, {**NAMES, "JPN": "Japan"},
                                           listed, {}, {}, Path("."), {})}
    for key in ("C000006", "C000007"):
        fields = notes[key].fields
        assert fields["subunit1"] == "" and fields["subunit2"] == "" and fields["code"] in ("", "JPY")
        assert currencies.NONE not in notes[key].ordered_fields()
    assert notes["C000006"].fields["code"] == ""
    section = currencies.manifest_section(CurrencySet(list(notes.values()), Path("currencies.tsv")))
    assert not any("subunit1" in n["fields"] for n in section["notes"] if n["key"] in ("C000006", "C000007"))
    counts = currencies.card_counts(list(notes.values()))
    assert counts["fraction -> subunit1"] == 4 and counts["subunit1 -> currency"] == 0


def _set(rows=ROWS):
    return CurrencySet(list(build_notes(rows, _guids(rows), USERS, NAMES, LISTED, {}, {}, Path("."), {})),
                       Path("currencies.tsv"))


def test_the_package_is_reproducible_and_carries_both_decks(tmp_path):
    a = currencies.write_deck(_set(), tmp_path / "a.apkg")
    b = currencies.write_deck(_set(), tmp_path / "b.apkg")
    assert a.read_bytes() == b.read_bytes()
    with zipfile.ZipFile(a) as z:
        assert "collection.anki2" in z.namelist()
    counts = currencies.card_counts(_set().notes)
    assert counts["code -> currency"] == 5 and counts["fraction -> subunit2"] == 2
    assert counts["subunit1 -> currency"] == 0                        # cent shared, fen shared case aside


def test_the_notes_go_in_the_pinned_subdeck_in_study_order():
    s = _set()
    notes = s.package_notes()
    assert {n.deck.deck_id for n in notes} == {CURRENCY_DECK_ID} and notes[0].deck.name == CURRENCY_DECK_NAME
    assert [n.due for n in notes] == list(range(1, len(notes) + 1))
    assert [n.due for n in s.package_notes(start=101)][:2] == [101, 102]
    assert notes[0].fields[currencies.FIELD_NAMES.index("wifKey")] == "C000001"


def test_an_excluded_name_asks_nothing_and_its_fraction_card_stays():
    notes = _build(excluded={"jiao": {}, "dime": {}})
    cny, usd = notes["C000004"].fields, notes["C000001"].fields
    assert "subunit2Own" not in cny and cny["subunit2Ratio"] == "10"
    assert "subunit2Own" not in usd and usd["subunit3Own"] == "mill"
    counts = currencies.card_counts(list(notes.values()))
    assert counts["subunit2 -> currency"] == 0 and counts["fraction -> subunit2"] == 2


def test_the_exclusions_table_is_read_folded_and_checked(tmp_path):
    path = tmp_path / "x.tsv"
    path.write_text("name\tkind\tgroup\t#why\nÖre\tvariant\tö\t*: x\nrial\tother\t\t*: y\nfen\tvariant\t\t\n",
                    encoding="utf-8")
    with pytest.raises(CurrencyTableError) as err:
        currencies.load_exclusions(path)
    assert "'other' is not one of" in str(err.value) and "'fen' has no `#why`" in str(err.value)
    path.write_text("name\tkind\tgroup\t#why\nÖre\tvariant\tö\t*: x\n", encoding="utf-8")
    assert set(currencies.load_exclusions(path)) == {"ore"}
    assert currencies.load_exclusions(None) == {}


def test_the_most_used_currency_is_studied_first_then_by_key():
    notes = _set().notes
    assert [n.key for n in notes][:2] == ["C000001", "C000002"]          # two places, then the one-place ones by key
    assert [len(n.place_codes) for n in notes] == sorted((len(n.place_codes) for n in notes), reverse=True)


def test_the_currency_type_tag():
    notes = _build()
    kinds = {k: [t for t in n.tags if t.startswith(currencies.TYPE_TAG)] for k, n in notes.items()}
    assert kinds["C000001"] == [currencies.TYPE_TAG + "national"]
    assert kinds["C000005"] == [currencies.TYPE_TAG + "unofficial-code"]
    assert kinds["C000006"] == [currencies.TYPE_TAG + "no-code"]
    assert currencies.currency_type({"code": "EUR", "union": "euro area"}) == "union"


def test_a_native_subunit_name_needs_its_english_one_and_an_ipa_needs_its_native_name(tmp_path):
    path = tmp_path / "currencies.tsv"
    cols = ["key", "currencyEng", "code", "subunit1", "subunit1Ori", "subunit2IPA", "#why"]
    why = "currencyEng: x ;; code: x ;; subunit1Ori: x ;; subunit2IPA: x"
    path.write_text("\t".join(cols) + f"\nC000001\tRussian ruble\tRUB\t\tкопейка\t/x/\t{why}\n", encoding="utf-8")
    with pytest.raises(CurrencyTableError) as err:
        currencies.load_table(path)
    assert "subunit1 has a native name or IPA and no name" in str(err.value)
    assert "subunit2IPA with no native name it pronounces" in str(err.value)


def _rub(tmp_path, spelling="копейка", with_file=True, with_source=True, english=None):
    rows = [_row("C000111", "Russian ruble", "RUB", subunit1="kopeyka", subunit1Ratio="100", subunit1Ori="копейка")]
    listed = {"RUB": {"CcyNm": "Russian Ruble", "CcyNbr": "643", "CcyMnrUnts": "2"}}
    tmp_path.mkdir(parents=True, exist_ok=True)
    if with_file:
        (tmp_path / "C000111-su1.mp3").write_bytes(b"ID3")
        (tmp_path / "C000111-cu1.mp3").write_bytes(b"ID3")
    sources = {"C000111-su1.mp3": {"file": "C000111-su1.mp3", "commons_file": "Ru-копейка.ogg",
                                   "licence": "CC BY 2.0 fr", "author": "",
                                   "source": "https://commons.wikimedia.org/wiki/File:Ru-копейка.ogg"},
               "C000111-cu1.mp3": {"file": "C000111-cu1.mp3", "commons_file": "En-ruble.ogg", "licence": "CC0",
                                   "author": "B", "source": "https://commons.wikimedia.org/wiki/File:En-ruble.ogg"}} \
        if with_source else {}
    table = {("C000111", 1): {"key": "C000111", "code": "RUB", "slot": "1", "spelling": spelling,
                              "file": "Ru-копейка.ogg"}}
    recordings = {"RUB": {"file": "En-ruble.ogg", "spelling": english or "ruble"}}
    return build_notes(rows, {"C000111": "g"}, {"RUB": ["RUS"]}, {"RUS": "Russia"}, listed, {}, recordings,
                       tmp_path, sources, subunit_audio=table, log=lambda m: None)


def test_a_recording_plays_only_while_it_says_its_name_and_is_named_after_the_key(tmp_path):
    (note,) = _rub(tmp_path)
    assert note.fields["subunit1Audio"] == "[sound:C000111-su1.mp3]"
    assert note.fields["currencyEngAudio"] == "[sound:C000111-cu1.mp3]"
    assert note.media == [tmp_path / "C000111-cu1.mp3", tmp_path / "C000111-su1.mp3"]
    assert "Ru-копейка.ogg" in note.fields["source"] and "En-ruble.ogg" in note.fields["source"]
    (other,) = _rub(tmp_path, spelling="копейки", english="rouble")
    assert "subunit1Audio" not in other.fields and "currencyEngAudio" not in other.fields and not other.media
    with pytest.raises(CurrencyTableError, match="no attribution row"):
        _rub(tmp_path, with_source=False)
    with pytest.raises(CurrencyTableError, match="is not in"):
        _rub(tmp_path / "none", with_file=False)


def test_the_recordings_wanted_are_named_by_key_role_and_slot():
    rows = [_row("C000111", "Russian ruble", "RUB", subunit1="kopeyka", subunit1Ori="копейка"),
            _row("C000005", "Transnistrian ruble", "PRB", codeStatus="unofficial", subunit1="kopek",
                 subunit1Ori="копейка")]
    recordings = {"RUB": {"file": "En-ruble.ogg", "spelling": "ruble"},
                  "PRB": {"file": "En-ruble.ogg", "spelling": "Transnistrian ruble"}}
    table = {("C000111", 1): {"code": "RUB", "spelling": "копейка", "file": "Ru-копейка.ogg"},
             ("C000005", 1): {"code": "PRB", "spelling": "копейка", "file": "-"}}
    wanted = currencies.recordings_wanted(rows, recordings, table)
    assert set(wanted) == {("C000111", "currencyAudio", 1), ("C000111", "subunitAudio", 1)}
    from src import media
    assert {media.currency_audio_basename(*k) for k in wanted} == {"C000111-cu1.mp3", "C000111-su1.mp3"}


def test_a_bilingual_native_name_is_said_by_a_recording_of_either_half():
    assert currencies.says_native("仙", "仙 / cent") and currencies.says_native("cent", "仙 / cent")
    assert not currencies.says_native("仙 / cent", "仙")


def test_the_manifest_section_names_the_pinned_deck_and_every_note():
    section = currencies.manifest_section(_set())
    assert section["deck"]["deck_id"] == CURRENCY_DECK_ID and section["deck"]["model_id"] == 1831568175
    assert section["note_count"] == 6 and [n["key"] for n in section["notes"]][:2] == ["C000001", "C000002"]
    assert section["card_counts"]["code -> currency"] == 5


# --- the committed tables, where they are there ------------------------------------------------------------------


@pytest.mark.skipif(not currencies.TABLE.exists() or not currencies.AUDIO_DIR.exists(),
                    reason="the data checkout's currency table or the recordings are not here")
def test_the_committed_tables_build_157_notes_with_the_measured_cards():
    built = currencies.build(log=lambda m: None)
    notes = built.notes
    by_code = {n.fields.get("code") or n.fields["currencyEng"]: n for n in notes}
    assert len(notes) == 157
    assert [n.fields["currencyEng"] for n in notes if n.fields.get("codeStatus")] == ["Transnistrian ruble"]
    assert not by_code["Somaliland shilling"].fields.get("code")
    usd = by_code["USD"].fields
    assert (usd["subunit1"], usd["subunit2"], usd["subunit3"]) == ("cent", "dime", "mill")
    assert usd["subunit2Own"] == "dime" and "symbolOwn" not in usd
    assert by_code["EUR"].fields["places"].count(",") + 1 == 38
    counts = currencies.card_counts(notes)
    # 576: round 2's 592 less the five variant names of 2026-12-22 (baisa, poisha, jeon, chon, hào), and Egypt's
    # millieme, no longer current. Four fractions filled (BBD, HNL, VED, VES) and four withdrawn subunits left out (DJF,
    # IRR, KMF, PKR) leave slot 1's fraction cards at 140. The rulings of 2026-12-25 take nine sign cards (signs
    # compared folded and against other articles' lists) and the eyrir's two, and give Guinea's centime one.
    # 2026-12-27: `SSP` is the South Sudanese pound's code and no sign, so one sign card fewer.
    # 2027-01-02: five subunits that are history in their articles are left out (ALL, LBP, CDF, VND, MNT), and the Comorian
    # franc and the Somaliland shilling have theirs: 137 fractions. Four signs a second article lists too ask for no card.
    assert sum(counts.values()) == 564 and counts["subunit1 -> currency"] == 26
    assert counts["symbol -> currency"] == 77
    assert by_code["TRY"].fields["symbolOwn"] == "₺" and not by_code["SSP"].fields.get("symbol")
    assert counts["fraction -> subunit1"] == 137
    assert not any(by_code[c].fields.get("subunit1Own") for c in ("OMR", "BDT", "KPW", "KRW"))
    assert sum(1 for n in notes for i in (1, 2, 3) if n.fields.get(f"subunit{i}Audio")) == 45
    assert not by_code["PAB"].fields.get("subunit1Audio") and not by_code["UYU"].fields.get("subunit1Audio")
    assert [n.fields["code"] for n in notes[:2]] == ["EUR", "USD"]                # most places first
    rub = by_code["RUB"]
    assert (rub.fields["subunit1Ori"], rub.fields["subunit1Audio"]) == ("копейка", f"[sound:{rub.key}-su1.mp3]")
    assert rub.guid == derive_guid("ISO4217:RUB") and rub.key == "C000111"
    assert all(p.name.startswith(n.key + "-") for n in notes for p in n.media)
