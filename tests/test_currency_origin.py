"""The currencies' name origins (src/currency_origin.py; ruled 2026-12-17 by Jens Nordmark (@nordmarj))."""

import pytest

from src import currency_origin as co
from src import notedata
from src.notes import FIELD_NAMES

QUETZAL = "The quetzal is named after the resplendent quetzal, Guatemala's national bird."
RUPEE = "The rupee's name comes from the Sanskrit rūpya, wrought silver."
BOLIVAR = "The bolívar is named after Simón Bolívar."


def _note(code, currency):
    class Note:
        pass

    note = Note()
    note.code = type("C", (), {"value": code})()
    note.fields = {"currency": currency, "source": "x"}
    return note


def _row(code, currency, origin, cite="wiki:en:1@2"):
    return {"code": code, "currency": currency, "origin": origin, "#why": f"origin: read 2026-12-17 from {cite} `q`"}


TABLE = {"GTQ": _row("GTQ", "Guatemalan quetzal", QUETZAL, "wiki:en:10@11"),
         "INR": _row("INR", "Indian rupee", RUPEE, "wiki:en:20@21"),
         "VES": _row("VES", "Venezuelan sovereign bolívar", BOLIVAR, "wiki:en:30@31"),
         "VED": _row("VED", "Venezuelan digital bolívar", BOLIVAR, "wiki:en:30@31")}


def test_the_field_is_appended_last_and_generated_never_typed():
    assert FIELD_NAMES[64] == "currencyOrigin" and FIELD_NAMES[-1] == "currencyOrigin"
    assert "currencyOrigin" in notedata.GENERATED_FIELDS and "currencyOrigin" not in notedata.EDITABLE_FIELDS


def test_one_sentence_per_currency_of_the_cell_in_its_order_each_once():
    guatemala = _note("GTM", "Guatemalan quetzal (GTQ)")
    assert co.attach(guatemala, TABLE).shown == ["GTQ"]
    assert guatemala.fields["currencyOrigin"] == QUETZAL
    # Bhutan: the rupee has a row, the ngultrum none - the rupee's sentence alone, the ngultrum shows nothing.
    bhutan = _note("BTN", "Indian rupee (INR) / Bhutanese ngultrum (BTN)")
    assert co.attach(bhutan, TABLE).shown == ["INR"] and bhutan.fields["currencyOrigin"] == RUPEE
    both = dict(TABLE, BTN=_row("BTN", "Bhutanese ngultrum", "The ngultrum's name means silver coin."))
    co.attach(bhutan, both)
    assert bhutan.fields["currencyOrigin"] == RUPEE + "<br>" + "The ngultrum's name means silver coin."
    # Venezuela's two bolívars, one article: the sentence once.
    venezuela = _note("VEN", "Venezuelan sovereign bolívar (VES) / Venezuelan digital bolívar (VED)")
    got = co.attach(venezuela, TABLE)
    assert venezuela.fields["currencyOrigin"] == BOLIVAR and got.shown == ["VES", "VED"] and len(got.cites) == 1
    sweden = _note("SWE", "Swedish krona (SEK)")
    assert not co.attach(sweden, TABLE).shown and sweden.fields["currencyOrigin"] == ""
    none = _note("XKX", "-")
    co.attach(none, TABLE)
    assert none.fields["currencyOrigin"] == ""


def test_the_sentence_is_shown_as_text_never_as_markup():
    note = _note("GTM", "Guatemalan quetzal (GTQ)")
    co.attach(note, {"GTQ": _row("GTQ", "Guatemalan quetzal", "The quetzal & co.")})
    assert note.fields["currencyOrigin"] == "The quetzal &amp; co."


def test_a_row_read_under_another_name_is_stale_and_left_out():
    renamed = _note("GTM", "Guatemalan peso (GTQ)")
    got = co.attach(renamed, TABLE)
    assert got.stale and not got.shown and renamed.fields["currencyOrigin"] == ""


def test_the_values_line_links_the_revision_read():
    class Resolver:
        def links(self, text):
            return [(f"page {c}", f"https://en.wikipedia.org/w/index.php?oldid={c.split('@')[1]}")
                    for c in text.split()]

    got = co.attach(_note("VEN", "Venezuelan sovereign bolívar (VES) / Venezuelan digital bolívar (VED)"), TABLE)
    assert co.values_line(got, Resolver()) == ("<i>Currency's name origin</i>: "
                                               '<a href="https://en.wikipedia.org/w/index.php?oldid=31">'
                                               "page wiki:en:30@31</a>")
    assert co.values_line(co.Attached(), Resolver()) == ""


@pytest.mark.parametrize("bad", ["", "the quetzal is named after a bird.", "The quetzal is named after a bird",
                                 "The quetzal is named after a bird. It flies.", "The <b>quetzal</b>.",
                                 " The quetzal.", "The quetzal is [[named]]."])
def test_a_sentence_of_the_wrong_shape_is_refused(bad):
    assert co.sentence_problems(bad)


def test_a_good_sentence_passes():
    for good in (QUETZAL, RUPEE, BOLIVAR, "The dollar takes its name from the thaler, a 16th-century coin.",
                 "The U.S. dollar is named after the thaler."):
        assert not co.sentence_problems(good), good


def test_load_reads_the_table_and_refuses_every_bad_row_at_once(tmp_path):
    path = tmp_path / "currency_origin.tsv"
    path.write_text(co.render(TABLE), encoding="utf-8-sig")
    assert co.load(path) == TABLE
    bad = co.render(TABLE) + "gtq\tx\tThe x.\torigin: wiki:en:1@2\nSEK\tSwedish krona\tthe krona.\tno cite\n"
    path.write_text(bad, encoding="utf-8-sig")
    with pytest.raises(ValueError) as exc:
        co.load(path)
    assert "ISO 4217" in str(exc.value) and "capital" in str(exc.value) and "stored revision" in str(exc.value)
    assert co.load(tmp_path / "missing.tsv") == {}


def test_a_reading_is_written_only_with_its_quote_found_and_never_over_a_row():
    text = "The quetzal (sign: Q; ISO code: GTQ) is the currency of Guatemala. It is named after the national bird."
    fetched = {"GTQ": {"code": "GTQ", "title": "Guatemalan quetzal", "cite": "wiki:en:10@11"},
               "SEK": {"code": "SEK", "title": "Swedish krona", "cite": "wiki:en:40@41"},
               "INR": {"code": "INR", "title": "Indian rupee", "cite": "wiki:en:20@21"}}
    currencies = {c: {"names": {n}} for c, n in (("GTQ", "Guatemalan quetzal"), ("SEK", "Swedish krona"),
                                                 ("INR", "Indian rupee"))}
    readings = [{"code": "GTQ", "origin": QUETZAL, "quote": "It is named   after the national bird."},
                {"code": "SEK", "origin": "-", "quote": ""},
                {"code": "INR", "origin": RUPEE, "quote": "from rupya"}]
    got = co.plan(readings, fetched, currencies, {"INR": TABLE["INR"]}, "2026-12-17",
                  text_of=lambda cite: ("Guatemalan quetzal", text))
    assert list(got.rows) == ["GTQ"] and got.kept == ["INR"] and [r["code"] for r in got.none] == ["SEK"]
    assert not got.problems
    why = got.rows["GTQ"]["#why"]
    assert why.startswith("origin: read 2026-12-17 from wiki:en:10@11 (Guatemalan quetzal, "
                          "https://en.wikipedia.org/wiki/Guatemalan_quetzal) `It is named after the national bird.`")
    assert got.rows["GTQ"]["currency"] == "Guatemalan quetzal"
    # A quote not on the page is refused, as is a code no cell names.
    missing = co.plan([{"code": "GTQ", "origin": QUETZAL, "quote": "named after a hummingbird"},
                       {"code": "XXX", "origin": QUETZAL, "quote": "x"}], fetched, currencies, {}, "2026-12-17",
                      text_of=lambda cite: ("Guatemalan quetzal", text))
    assert not missing.rows and len(missing.problems) == 2


def test_a_reading_may_quote_two_places_on_the_page_each_found_by_itself():
    text = "The lek was named after Leke. Other text. It is also named after Alexander."
    fetched = {"ALL": {"code": "ALL", "title": "Albanian lek", "cite": "wiki:en:30@31"}}
    currencies = {"ALL": {"names": {"Albanian lek"}}}
    reading = {"code": "ALL", "origin": "The lek is named after Leke, or after Alexander.",
               "quote": "The lek was named after Leke.||It is also named after Alexander."}
    got = co.plan([reading], fetched, currencies, {}, "2026-12-17", text_of=lambda cite: ("Albanian lek", text))
    assert "`The lek was named after Leke.` ... `It is also named after Alexander.`" in got.rows["ALL"]["#why"]
    # One of the two not on the page refuses the reading.
    reading["quote"] = "The lek was named after Leke.||It is named after Skanderbeg."
    got = co.plan([reading], fetched, currencies, {}, "2026-12-17", text_of=lambda cite: ("Albanian lek", text))
    assert not got.rows and len(got.problems) == 1


def test_the_page_text_keeps_the_prose_a_self_closing_ref_or_a_deep_infobox_would_swallow():
    wikitext = ("{{Infobox currency\n| name = Som {{nowrap|{{lang|ky|сом}} {{small|x}}}}\n}}\n"
                "The som is a currency.<ref name=\"a\" /> ==Etymology==\n"
                "The word means {{gloss|pure}} in {{lang|ky|[[wikt:таза|таза]]}}.<ref>A {{cite web|t=1}}</ref> "
                "Named after the [[Kwanza River|river]].\n{|class=\"wikitable\"\n|-\n| cell {{x}}\n|}\nAfter the table.")
    text = " ".join(co.plain_text(wikitext).split())
    assert "Infobox" not in text and "cell" not in text and "cite web" not in text
    assert "The som is a currency. ==Etymology== The word means pure in таза." in text
    assert "Named after the river. After the table." in text
