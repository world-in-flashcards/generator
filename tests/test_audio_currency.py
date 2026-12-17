"""The currencies' English recordings (src/audio_currency.py; ruled 2026-12-06 by Jens Nordmark (@nordmarj))."""

import pytest

from src import audio_currency as ac
from src import media, notedata


def _note(code, currency):
    class Note:
        pass

    note = Note()
    note.code = type("C", (), {"value": code})()
    note.fields = {"currency": currency, "source": "x"}
    note.media_basenames, note.audio = [], []
    return note


def _row(file, spelling):
    return {"file": file, "spelling": spelling, "field": "currency", "half": "1"}


def test_a_spelling_says_the_whole_name_or_its_unit_word():
    assert ac.says("Swiss franc", "Swiss franc") and ac.says("krona", "Swedish krona")
    assert ac.says("euro", "Euro") and ac.says("pound sterling", "Pound sterling")
    assert ac.says("zloty", "Polish złoty") and ac.says("dong", "Vietnamese đồng")      # diacritics and strokes aside
    assert ac.says("CFA franc", "Central African CFA franc")
    assert not ac.says("ona", "Swedish krona")                                          # whole words only
    assert not ac.says("Swedish", "Swedish krona")                                      # the unit word is the last
    assert not ac.says("", "Swedish krona")


def test_the_basename_is_the_currency_code_and_parses_as_a_recording():
    assert ac.basename("SEK") == "SEK-cu1.mp3"
    assert media.parse_basename("SEK-cu1.mp3")[:2] == ("SEK", "currencyAudio")
    with pytest.raises(ValueError):
        ac.basename("sek")


def test_the_field_is_generated_never_typed():
    assert "currencyAudio" in notedata.GENERATED_FIELDS and "currencyAudio" not in notedata.EDITABLE_FIELDS


def test_attach_plays_each_recording_once_in_the_cells_order_and_credits_it(tmp_path):
    for code in ("HTG", "USD", "VES", "VED"):
        (tmp_path / f"{code}-cu1.mp3").write_bytes(b"x")
    table = {"HTG": _row("gourde.wav", "gourde"), "USD": _row("En-uk-dollar.ogg", "dollar"),
             "VES": _row("bolivar.wav", "bolívar"), "VED": _row("bolivar.wav", "bolívar")}
    sources = {f"{c}-cu1.mp3": {"commons_file": table[c]["file"], "source": f"https://c/{c}", "author": "A",
                                "licence": "CC0"} for c in table}
    haiti = _note("HTI", "Haitian gourde (HTG) / United States dollar (USD)")
    got = ac.attach(haiti, table, tmp_path, sources)
    assert haiti.fields["currencyAudio"] == ("Haitian gourde (HTG) [sound:HTG-cu1.mp3] / "
                                            "United States dollar (USD) [sound:USD-cu1.mp3]")
    assert not got.problems and not got.stale and len(got.paths) == 2
    assert haiti.fields["source"] == "x<br>https://c/HTG (audio: A, CC0)<br>https://c/USD (audio: A, CC0)"
    # Venezuela's two bolívars share a file: one button (ruled 2026-12-06).
    venezuela = _note("VEN", "Venezuelan sovereign bolívar (VES) / Venezuelan digital bolívar (VED)")
    ac.attach(venezuela, table, tmp_path, sources)
    assert venezuela.fields["currencyAudio"] == ("Venezuelan sovereign bolívar (VES) [sound:VES-cu1.mp3] / "
                                                "Venezuelan digital bolívar (VED)")
    # Each button beside its own currency: Bhutan's rupee is recorded, its ngultrum not.
    bhutan = _note("BTN", "Indian rupee (INR) / Bhutanese ngultrum (BTN)")
    (tmp_path / "INR-cu1.mp3").write_bytes(b"x")
    ac.attach(bhutan, {"INR": _row("rupee.wav", "rupee")}, tmp_path,
              {"INR-cu1.mp3": {"commons_file": "rupee.wav", "source": "https://c/INR"}})
    assert bhutan.fields["currencyAudio"] == "Indian rupee (INR) [sound:INR-cu1.mp3] / Bhutanese ngultrum (BTN)"
    # A currency with no code keeps its place on the answer line, with no button (ruled 2026-12-17).
    mixed = _note("XTR", "Transnistrian ruble / Indian rupee (INR)")
    ac.attach(mixed, {"INR": _row("rupee.wav", "rupee")}, tmp_path,
              {"INR-cu1.mp3": {"commons_file": "rupee.wav", "source": "https://c/INR"}})
    assert mixed.fields["currencyAudio"] == "Transnistrian ruble / Indian rupee (INR) [sound:INR-cu1.mp3]"
    alone = _note("XTR", "Transnistrian ruble")
    assert not ac.attach(alone, {}, tmp_path, {}).problems and alone.fields["currencyAudio"] == ""


def test_attach_leaves_out_a_stale_row_a_none_and_refuses_an_unattributed_file(tmp_path):
    (tmp_path / "SEK-cu1.mp3").write_bytes(b"x")
    (tmp_path / "NOK-cu1.mp3").write_bytes(b"x")
    table = {"SEK": _row("krona.wav", "krona"), "NOK": _row("krone.wav", "krone"), "UZS": _row("-", "")}
    sweden = _note("SWE", "Swedish krona (SEK)")
    assert ac.attach(sweden, table, tmp_path, {}).problems                              # no attribution row
    assert sweden.fields["currencyAudio"] == ""
    renamed = _note("SWE", "Swedish riksdaler (SEK)")
    assert ac.attach(renamed, table, tmp_path, {"SEK-cu1.mp3": {"commons_file": "krona.wav"}}).stale
    uzbek = _note("UZB", "Uzbekistani sum (UZS)")
    got = ac.attach(uzbek, table, tmp_path, {})
    assert uzbek.fields["currencyAudio"] == "" and not got.problems and not got.missing
    norway = _note("NOR", "Norwegian krone (NOK)")
    assert ac.attach(norway, table, tmp_path, {"NOK-cu1.mp3": {"commons_file": "other.wav"}}).problems


def test_load_refuses_a_bad_row(tmp_path):
    path = tmp_path / "audio_currency.tsv"
    path.write_text("code\tfield\thalf\tspelling\tfile\nSEK\tcurrency\t1\tkrona\tkrona.wav\n"
                    "sek\tcurrency\t1\tkrona\tkrona.wav\n", encoding="utf-8-sig")
    with pytest.raises(ValueError, match="ISO 4217"):
        ac.load(path)
    assert ac.load(tmp_path / "missing.tsv") == {}
