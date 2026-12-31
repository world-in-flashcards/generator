"""Pronunciation recordings (src/audio.py; ruled 2026-11-01 by Jens Nordmark (@nordmarj)): the chooser, the
naming, the two appended fields, the templates, the attribution refusal, the package and the manifest."""

import json
import re
import zipfile
from pathlib import Path

import pytest
from shapely.geometry import Point

from src import audio, defunct, media, notedata, wiktionary
from src.boundaries import RegionRecord
from src.codes import parse_one
from src.deck import write_manifest, write_package
from wif_deck.package import DEFAULT_DECK_ID
from wif_deck.region import MODEL_ID, build_model
from src.notes import FIELD_NAMES, build_note, guid_for


def cand(**kw):
    base = dict(code="FIN", field="placeOri", half=1, spelling="Suomi", language="Finnish", file="Fi-Suomi.ogg",
                sources=("commons-title",), licence="CC BY-SA 3.0", author="A", duration=1.2, mp3=True,
                match="exact", tie="spelling-only")
    base.update(kw)
    return audio.Candidate(**base)


# --- the chooser ----------------------------------------------------------------------------------


def test_an_abjad_counts_only_a_tied_recording():
    untied = cand(code="EG-C", spelling="القاهرة", language="Arabic", file="Ar-القاهرة.ogg")
    tied = cand(code="EG-C", spelling="القاهرة", language="Arabic", file="LL-Q13955 (ara)-X-القاهرة.wav",
                tie="tied", sources=("lingua-libre", "wikidata-P443-item"))
    assert audio.refusal(untied) == "abjad, not tied"
    assert audio.refusal(tied) == ""
    for lang in ("Persian", "Dari", "Urdu", "Pashto", "Hebrew", "Sindhi", "Kurdish"):
        assert lang in audio.ABJAD_LANGUAGES
    # Uyghur's Arabic script writes its vowels; a Latin-script Kurdish name writes them too.
    assert not audio.in_abjad("Uyghur", "ئۈرۈمچی")
    assert not audio.in_abjad("Kurdish", "Amed")
    assert audio.in_abjad("Dari / Pashto", "کابل")
    assert not audio.in_abjad("Dhivehi", "މާލެ")


def test_duration_transcode_and_the_language_anomalies_refuse():
    assert audio.refusal(cand(duration=3265.2)) == "over 10 s"
    assert audio.refusal(cand(duration=13.8)) == "over 10 s"
    assert audio.refusal(cand(duration=9.9)) == ""
    assert audio.refusal(cand(mp3=False)) == "no MP3 transcode"
    assert audio.refusal(cand(duration=None)) == "no duration"
    assert audio.refusal(cand(code="NG-AK", spelling="Akwa Ibom", language="English", tie="tied",
                              file="LL-Q1860 (eng)-GideonEkam-Akwa Ibom.wav")) == "language anomaly"
    # MA-SAL's two English fields: a file titled `Sale` says the English word, not Salé (ruled 2026-12-15)
    # TZ-ZN's recording of its capital is six seconds of silence after the name (ruled 2026-12-19)
    # Four Philippine cards' recordings of a namesake or a word (ruled 2026-12-17): Jordan, Kalinga, San Jose, Pili
    # ZA-DC2's and HKG.11_1's English capitals: recordings of Worcester, Massachusetts and Aberdeen, Scotland
    # (ruled 2026-12-22)
    # CN-6230's capital `合作`: a recording of the common word "cooperation", not the city of Hezuo; CN-3702's place
    # half: a non-native speaker's tied file, so the half takes a native speaker's (both ruled 2026-12-24)
    # US-FL's, US-GA's and CA-BC's halves: a second file where the English field plays a better one; VE-G's capital: a
    # Spanish Valencia that may be said the Castilian way (ruled 2026-12-24)
    # DE-WEL's English capital: a file titled `Munster`, which is also the Irish province (ruled 2026-12-31)
    assert {k[0] for k in audio.REFUSED} == {"NG-AD", "NG-AK", "NG-NI", "HUN", "ES-EX", "MA-SAL",
                                             "PH-GUI", "PH-KAL", "PH-DIN", "PH-CAS", "TZ-ZN", "CI-MG", "CI-R32",
                                             "CD-BU", "NE-2", "DZ-01", "MAC", "ZA-DC2", "HKG.11_1", "CN-6230",
                                             "CN-3702", "US-FL", "US-GA", "CA-BC", "VE-G", "DE-WEL"}
    assert ("CN-6230", "capitalOri", "Zh-hézuò.ogg") in audio.REFUSED
    assert ("CN-3702", "placeOri", "Zh-Qingdao.ogg") in audio.REFUSED
    # MAC's Portuguese half `Macau`: a file tied to its item says the full official name (ruled 2026-12-22)
    assert ("MAC", "placeOri 2", "Portuguese-Macau full name.ogg") in audio.REFUSED
    # the `Zgh` series' Standard Moroccan Amazigh `adrar` on Algeria's Adrar Province, both of its files (ruled
    # 2026-12-21): the Tamazight half takes neither
    assert {k for k in audio.REFUSED if k[0] == "DZ-01"} == {
        ("DZ-01", "placeOri 2", f) for f in ("Zgh adrar ⴰⴷⵔⴰⵔ.ogg", "Zgh-shi ⴰⴷⵔⴰⵔ adrar.ogg")}
    adrar = dict(code="DZ-01", half=2, spelling="ⴰⴷⵔⴰⵔ", language="Tamazight", match="less-type-word")
    assert audio.refusal(cand(**adrar, file="Zgh adrar ⴰⴷⵔⴰⵔ.ogg")) == "language anomaly"
    assert audio.refusal(cand(**adrar, file="Zgh-shi ⴰⴷⵔⴰⵔ adrar.ogg")) == "language anomaly"
    assert {k for k in audio.REFUSED if k[0] == "PH-KAL"} == {("PH-KAL", "placeEng", "EN-AU ck1 Kalinga.ogg")}
    assert {k for k in audio.REFUSED if k[0] == "MA-SAL"} == {
        ("MA-SAL", f, "LL-Q1860 (eng)-BigDom-Sale.wav") for f in ("placeEng", "capitalEng")}
    # the English word `man`, not the Ivorian city of Man, on the two cards whose capital it is (ruled 2026-12-19)
    assert {k for k in audio.REFUSED if k[2] == "En-us-Man.ogg"} == {
        (c, "capitalEng", "En-us-Man.ogg") for c in ("CI-MG", "CI-R32")}
    # `buta`, also a French verb form, on Buta's card; a French `diffa` on the Hausa half of NE-2's name and on no
    # other half or field of the card (ruled 2026-12-19)
    assert {k for k in audio.REFUSED if k[0] == "CD-BU"} == {
        ("CD-BU", "capitalOri", "LL-Q150 (fra)-Mathieu Kappler-buta.wav")}
    diffa = dict(code="NE-2", spelling="Diffa", language="French", file="LL-Q150 (fra)-Lyokoï-diffa.wav")
    assert audio.refusal(cand(**diffa, field="placeOri", half=1, match="less-type-word")) != ""
    assert audio.refusal(cand(**diffa, field="placeOri", half=2, match="less-type-word")) == ""
    assert audio.refusal(cand(**diffa, field="capitalOri", half=1)) == ""
    # A file refused on one card by a ruling (2026-12-11): on Extremadura's capital and nowhere else, so the half
    # takes the one other recording that counts.
    merida = dict(field="capitalOri", spelling="Mérida", language="Spanish")
    named = dict(file="LL-Q1321 (spa)-Enohecruzl79-Mérida.wav", sources=("wiktionary-eswiktionary",))
    series = cand(code="ES-EX", **merida, file="Pronunciation of Mérida in Spanish.ogg", sources=(audio.SERIES_SOURCE,))
    assert audio.refusal(cand(code="ES-EX", **merida, **named)) != ""
    assert audio.refusal(cand(code="MX-YUC", **merida, **named)) == ""
    assert audio.refusal(cand(code="VE-L", **merida, **named)) == ""
    assert audio.refusal(cand(code="ES-EX", **{**merida, "field": "placeOri"}, **named)) == ""
    chosen, _, counted = audio.choose([cand(code="ES-EX", **merida, **named), series,
                                       cand(code="MX-YUC", **merida, **named)])
    assert chosen[("ES-EX", "capitalOri", 1)] == series and len(counted[("ES-EX", "capitalOri", 1)]) == 1
    assert chosen[("MX-YUC", "capitalOri", 1)].file == named["file"]
    # Standard German for Zürich and Quebec French for New Brunswick are the half's language.
    assert not any(k[0] in ("CH-ZH", "CA-NB") for k in audio.REFUSED)


def test_an_english_recording_of_a_half_less_a_type_word_not_english_does_not_count():
    # `Mkoa wa Dar es Salaam` is one half taking both of `Swahili / English`, but the half is Swahili: an English
    # recording of the bare `Dar es Salaam` is not it in its own language; the Swahili one counts (TZ-02, 2026-11-22).
    key = ("TZ-02", "placeOri", 1)
    eng = cand(code="TZ-02", spelling="Dar es Salaam", language="English", match="less-type-word",
               file="LL-Q1860 (eng)-Vealhurl-Dar es Salaam.wav", sources=("lingua-libre",))
    swa = cand(code="TZ-02", spelling="Dar es Salaam", language="Swahili", match="less-type-word",
               file="LL-Q7838 (swa)-Byera04-Dar es Salaam.wav", sources=("lingua-libre",))
    halves = {key: "Mkoa wa Dar es Salaam"}
    assert audio.refusal(eng, "Mkoa wa Dar es Salaam") == "English, type word not English"
    chosen, refused, _ = audio.choose([eng, swa], halves)
    assert chosen[key].file == swa.file and refused["English, type word not English"] == 1
    # Alone, it leaves the half with none.
    assert key not in audio.choose([eng], halves)[0]
    for half in ("Province de Bujumbura", "Kaunti ya Nairobi", "Rehiyon ng Davao"):
        assert audio.refusal(eng, half) == "English, type word not English"
    # An English type word keeps an English recording (`Ashanti Region`, the Ghana convention); an exact match and
    # another language are untouched.
    assert audio.refusal(cand(code="GH-AH", spelling="Ashanti", language="English", match="less-type-word"),
                         "Ashanti Region") == ""
    assert audio.refusal(cand(code="KE-30", spelling="Nairobi", language="English", field="capitalOri"),
                         "Nairobi") == ""
    assert audio.refusal(swa, "Mkoa wa Dar es Salaam") == ""
    from src import wiktionary
    assert audio.ENGLISH_TYPE_WORDS <= {w for _where, w in wiktionary.TYPE_WORDS + wiktionary.country_type_words("GBR")}


def test_a_half_in_another_language_too_plays_no_english_recording():
    # Ruled 2026-11-22 by Jens Nordmark (@nordmarj), "Move to the English field": `Nairobi` on a `Swahili / English`
    # card takes both languages, so an English recording of it plays in `capitalEngAudio`, not `capitalAudio`; the
    # half keeps a Swahili one where there is one.
    key = ("KE-30", "capitalOri", 1)
    eng = cand(code="KE-30", field="capitalOri", spelling="Nairobi", language="English",
               file="LL-Q1860 (eng)-Vealhurl-Nairobi.wav", sources=("lingua-libre",))
    swa = cand(code="KE-30", field="capitalOri", spelling="Nairobi", language="Swahili",
               file="LL-Q7838 (swa)-X-Nairobi.wav", sources=("lingua-libre",))
    both = {key: ("Swahili", "English")}
    assert audio.refusal(eng, "Nairobi", ("Swahili", "English")) == audio.NOT_ENGLISH_ALONE
    assert key not in audio.choose([eng], {key: "Nairobi"}, both)[0]
    chosen, refused, _ = audio.choose([eng, swa], {key: "Nairobi"}, both)
    assert chosen[key].file == swa.file and refused[audio.NOT_ENGLISH_ALONE] == 1
    # A half in English alone keeps it: the Ghana convention, a bare common word included (ruled the same day).
    gh = cand(code="GH-EP", spelling="Eastern", language="English", match="less-type-word")
    assert audio.refusal(gh, "Eastern Region", ("English",)) == ""
    assert audio.refusal(swa, "Nairobi", ("Swahili", "English")) == ""


def test_a_split_capitals_cities_each_take_every_language(tmp_path):
    # `Bacolod / Dumaguete` on a `Filipino / English` card is two cities, not a Filipino and an English name.
    notes = tmp_path / "regions.tsv"
    notes.write_text("code\tcapitalEng\tcapitalOri\tlanguage\n"
                     "PH-18\tBacolod / Dumaguete\tBacolod / Dumaguete\tFilipino / English\n"
                     "XX-1\tKokshetau\tКөкшетау / Кокшетау\tKazakh / Russian\n", encoding="utf-8")
    halves = [audio.Half("PH-18", "capitalOri", 2, "Dumaguete", "", ("English",), ()),
              audio.Half("XX-1", "capitalOri", 2, "Кокшетау", "", ("Russian",), ())]
    langs = audio.half_languages(halves, notes)
    assert langs[("PH-18", "capitalOri", 2)] == ("Filipino", "English")
    assert langs[("XX-1", "capitalOri", 2)] == ("Russian",)
    # Two cities, each in two languages: city by city, in the order of the languages.
    pairs = wiktionary.halves("කෝට්ටේ / கோட்டே / කොළඹ / கொழும்பு", "Sinhala / Tamil")
    assert [spoken for _half, spoken in pairs] == [("Sinhala",), ("Tamil",), ("Sinhala",), ("Tamil",)]


def test_the_order_is_tie_match_source_then_filename_never_the_licence():
    rows = [
        cand(file="z-title.ogg", sources=("commons-title",)),
        cand(file="y-wiktionary.ogg", sources=("wiktionary-enwiktionary",)),
        cand(file="x-wikidata.ogg", sources=("wikidata-P443-item",)),
        cand(file="w-ll.wav", sources=("lingua-libre",)),
        cand(file="v-less.wav", sources=("lingua-libre",), match="less-type-word", spelling="Suom"),
    ]
    order = [c.file for c in sorted(rows, key=audio.Candidate.order)]
    assert order == ["w-ll.wav", "x-wikidata.ogg", "y-wiktionary.ogg", "z-title.ogg", "v-less.wav"]
    # A tied row beats every spelling-only one, even one said less its type word.
    tied = cand(file="u-tied.ogg", match="less-type-word", tie="tied", sources=("commons-title",))
    chosen, _, counted = audio.choose(rows + [tied])
    assert chosen[("FIN", "placeOri", 1)].file == "u-tied.ogg" and len(counted[("FIN", "placeOri", 1)]) == 6
    # Equal in everything else, the filename decides; the licence does not.
    a, b = cand(file="b.ogg", licence="CC0"), cand(file="a.ogg", licence="CC BY-SA 4.0")
    assert audio.choose([a, b])[0][("FIN", "placeOri", 1)].file == "a.ogg"


def test_the_candidates_merge_one_file_from_several_sources(tmp_path):
    header = "code\tfield\thalf\tspelling\tlanguage\tsource\tfile\tlicence\tauthor\tduration\tmp3_transcode\tmatch\ttie\n"
    (tmp_path / audio.CANDIDATES).write_text(
        header
        + "FIN\tplaceOri\t1\tSuomi\tFinnish\tlingua-libre\tLL-Q1412 (fin)-X-Suomi.wav\tCC0\tX\t1.0\tyes\texact\tspelling-only\n"
        + "FIN\tcapitalOri\t1\tHelsinki\tFinnish\t\t\t\t\t\t\t\t\n", encoding="utf-8")
    (tmp_path / audio.UNPROVEN).write_text(
        header
        + "FIN\tplaceOri\t1\tSuomi\tFinnish\twiktionary-enwiktionary\tLL-Q1412 (fin)-X-Suomi.wav\tCC0\tX\t1.0\tyes\texact\tno-items\n"
        + "FIN\tplaceOri\t1\tSuomi\tFinnish\twiktionary-enwiktionary\tFi-Suomi.ogg\tCC0\tY\t1.0\tyes\texact\tother-items:Q1\n",
        encoding="utf-8")
    found = audio.read_candidates(tmp_path)
    assert [(c.file, c.sources) for c in found] == [
        ("Fi-Suomi.ogg", ("wiktionary-enwiktionary",)),
        ("LL-Q1412 (fin)-X-Suomi.wav", ("lingua-libre", "wiktionary-enwiktionary"))]
    assert not any(c.tied for c in found)                     # no-items and other-items rank as spelling-only


def test_a_persons_row_is_never_overwritten():
    person = {**audio.row_for(cand(file="other.ogg"), 1), "file": "-",
              "#why": "placeAudio: none of them says the name; ruled 2026-11-01 by Jens Nordmark (@nordmarj)"}
    machine = audio.row_for(cand(code="NOR", file="old.ogg"), 1)
    chosen, _, counted = audio.choose([cand(), cand(code="NOR", spelling="Norge", file="new.ogg")])
    rows, tally = audio.merge({("FIN", "placeOri", 1): person, ("NOR", "placeOri", 1): machine}, chosen, counted)
    assert rows[("FIN", "placeOri", 1)] == person
    assert rows[("NOR", "placeOri", 1)]["file"] == "new.ogg" and tally["changed"] == 1
    assert audio.wanted(rows) == {"NOR-pa1.mp3": rows[("NOR", "placeOri", 1)]}


def test_the_table_round_trips(tmp_path):
    chosen, _, counted = audio.choose([cand(), cand(field="capitalOri", spelling="Helsinki", file='He "x".ogg')])
    rows, _ = audio.merge({}, chosen, counted)
    path = tmp_path / "audio.tsv"
    audio.write(path, rows)
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")
    assert audio.load(path) == rows


# --- the naming -----------------------------------------------------------------------------------


def test_the_audio_basenames_round_trip_and_stay_apart_from_pictures():
    assert media.basename_for("US-WA", "placeAudio", 2) == "US-WA-pa2.mp3"
    assert media.basename_for(parse_one("FIN"), "capitalAudio", 1) == "FIN-ca1.mp3"
    assert media.parse_basename("US-WA-pa2.mp3") == ("US-WA", "placeAudio", 2)
    assert media.parse_basename("DEU.2_1-ca3.mp3") == ("DEU.2_1", "capitalAudio", 3)
    assert media.parse_basename("US-WA-f2.png") == ("US-WA", "flag", 2)      # pictures unchanged
    for bad in ("US-WA-pa1.png", "US-WA-f1.mp3", "US-WA-pa0.mp3", "US-WA-pa.mp3", "US-WA-pa1u.mp3"):
        with pytest.raises(ValueError):
            media.parse_basename(bad)
    with pytest.raises(ValueError):
        media.basename_for("US-WA", "placeAudio", 10)
    with pytest.raises(ValueError):
        media.basename_for("US-WA", "placeAudio", 1, full=True)
    with pytest.raises(ValueError):
        media.basename_for("XX~", "placeAudio", 1)                   # the permitted character set holds
    with pytest.raises(ValueError):
        media.asset_basename("FIN", "placeAudio", 1, "mp3")
    assert audio.basename("FIN", "capitalOri", 2) == "FIN-ca2.mp3"


# --- the fields -----------------------------------------------------------------------------------


def test_the_two_audio_fields_are_appended_last_under_the_pinned_ids():
    assert FIELD_NAMES[44] == "capitalDot"                               # field 45, counting from one
    assert FIELD_NAMES[45:47] == ["placeAudio", "capitalAudio"]          # fields 46 and 47
    assert FIELD_NAMES[47:49] == ["placeEngAudio", "capitalEngAudio"]    # fields 48 and 49 (src/audio_eng.py)
    assert [f["name"] for f in build_model().fields] == FIELD_NAMES
    assert MODEL_ID == 1734829105 and DEFAULT_DECK_ID == 1734829106 and guid_for("FIN") == 'cJg|2KJC1!'


def test_the_audio_fields_are_generated_and_refused_in_the_master_file(tmp_path):
    for field in ("placeAudio", "capitalAudio"):
        assert field in notedata.GENERATED_FIELDS and field not in notedata.EDITABLE_FIELDS
        p = tmp_path / f"{field}.tsv"
        p.write_text(f"code\t{field}\nFIN\t[sound:x.mp3]\n", encoding="utf-8")
        with pytest.raises(notedata.NoteDataError) as excinfo:
            notedata.load(p)
        assert "computed by the tool" in str(excinfo.value.problems[0])


# --- the templates --------------------------------------------------------------------------------


def _templates():
    return {t["name"]: t for t in build_model().templates}


def _shows(t, field):
    """Does this back show the field - itself, or through `{{FrontSide}}`? The "More" fold is left out: it names the
    capital without a button (2026-11-15), as Anki's autoplay would otherwise speak it on every flag back."""
    back = re.sub(r'<details class="more">.*?</details>', "", t["afmt"], flags=re.S)
    return "{{" + field + "}}" in back or ("{{FrontSide}}" in back and "{{" + field + "}}" in t["qfmt"])


NAMES = {"placeOri": "placeAudio", "capitalOri": "capitalAudio",
         "placeEng": "placeEngAudio", "capitalEng": "capitalEngAudio"}


def _buttons(t, audio):
    """How many times this back plays the field - itself, plus the front's through `{{FrontSide}}`."""
    tag = "{{" + audio + "}}"
    return t["afmt"].count(tag) + (t["qfmt"].count(tag) if "{{FrontSide}}" in t["afmt"] else 0)


def test_a_front_plays_exactly_the_names_it_prints():
    # Ruled 2026-11-08 by Jens Nordmark (@nordmarj): a front that prints a name plays it; a front never
    # plays a name it does not print, so the answer is never heard before it is shown.
    for name, t in _templates().items():
        for field, audio in NAMES.items():
            assert ("{{" + audio + "}}" in t["qfmt"]) is ("{{" + field + "}}" in t["qfmt"]), (name, audio)
    templates = _templates()
    assert "Audio" not in "".join(templates[n]["qfmt"] for n in templates if n.endswith("-> place")
                                  and n != "capital -> place")
    assert "{{placeAudio}}" not in templates["capital -> place"]["qfmt"]
    assert "{{capitalAudio}}" not in templates["place -> capital"]["qfmt"]


def test_every_back_plays_each_name_it_shows_once():
    templates = _templates()
    for name, t in templates.items():
        for field, audio in NAMES.items():
            assert _buttons(t, audio) == (1 if _shows(t, field) else 0), (name, audio)
    assert all(_shows(templates[n], "placeOri") for n in templates)        # every back names the place
    assert _buttons(templates["map -> place"], "capitalAudio") == 0


AUDIO = ("placeAudio", "capitalAudio", "placeEngAudio", "capitalEngAudio")


def _render_empty(template: str) -> str:
    from wif_deck.region import NATIVE_SAME_SCRIPT, PLACE_COUNTRY

    # Neither the native-line script nor the country under a named place (both 2026-11-20) is a recording.
    template = template.removesuffix(NATIVE_SAME_SCRIPT).replace("{{FrontSide}}" + PLACE_COUNTRY, "{{FrontSide}}")
    for field in AUDIO:
        template = re.sub(r"\{\{#" + field + r"\}\}.*?\{\{/" + field + r"\}\}", "", template, flags=re.S)
    # The currency card's answer line (2026-12-06): with no recording, the plain cell.
    template = re.sub(r"\{\{#currencyAudio\}\}.*?\{\{/currencyAudio\}\}", "", template, flags=re.S)
    template = re.sub(r"\{\{\^currencyAudio\}\}(.*?)\{\{/currencyAudio\}\}", r"\1", template, flags=re.S)
    return template


def test_an_empty_audio_field_renders_the_back_as_before():
    """Each recording is a section opened with no whitespace before it: removing it leaves the back as it was
    before the fields existed - no stray space, line or empty element."""
    for name, t in _templates().items():
        for field in AUDIO:
            inner = re.findall(r"\{\{#" + field + r"\}\}(.*?)\{\{/" + field + r"\}\}", t["afmt"], flags=re.S)
            assert t["afmt"].count("{{" + field + "}}") == len(inner), name     # always inside its section
        empty = _render_empty(t["afmt"])
        assert "Audio" not in empty and "<div class=\"native\"></div>" not in empty, name
        assert "{{placeOri}}</div>" in empty or "{{placeOri}}" not in empty, name
        assert "{{FrontSide}}\n<hr id=answer>" in empty or "{{FrontSide}}" not in empty, name


def _anki(template: str, fields: dict) -> str:
    """Anki's substitution, as far as these templates use it (as tests/test_capital_dot.py's)."""
    def section(match):
        return match["body"] if bool(fields.get(match["name"])) != (match["kind"] == "^") else ""
    pattern = re.compile(r"\{\{(?P<kind>[#^])(?P<name>\w+)\}\}(?P<body>.*?)\{\{/(?P=name)\}\}", re.S)
    while pattern.search(template):
        template = pattern.sub(section, template)
    return re.sub(r"\{\{(\w+)\}\}", lambda m: fields.get(m[1], ""), template)


def test_a_filled_audio_field_only_adds_its_buttons():
    full = {f: f"<{f}>" for f in FIELD_NAMES}
    sounds = {"placeAudio": "[sound:X-pa1.mp3]", "capitalAudio": "[sound:X-ca1.mp3]",
              "placeEngAudio": "[sound:X-pe1.mp3]", "capitalEngAudio": "[sound:X-ce1.mp3]"}
    silent = dict.fromkeys(sounds, "")
    fronts_with = {"capital -> place": {"ca", "ce"}, "place -> capital": {"pa", "pe"}, "place -> flag": {"pa", "pe"},
                   "place -> map": {"pa", "pe"}, "place -> domain": {"pa", "pe"},
                   "place -> currency": {"pa", "pe"}, "place -> calling code": {"pa", "pe"}}
    for t in build_model().templates:
        front_empty = _anki(t["qfmt"], {**full, **silent})
        front = _anki(t["qfmt"], {**full, **sounds})
        assert set(re.findall(r"\[sound:X-(\w\w)1\.mp3\]", front)) == fronts_with.get(t["name"], set()), t["name"]
        empty = _anki(t["afmt"], {**full, **silent, "FrontSide": front_empty})
        filled = _anki(t["afmt"], {**full, **sounds, "FrontSide": front})
        played = re.findall(r"\[sound:X-(\w\w)1\.mp3\]", filled)
        assert len(played) == len(set(played)), t["name"]                     # one button per name
        assert "pa" in played and "pe" in played, t["name"]
        assert ("ca" in played) is (t["name"] in ("capital -> place", "place -> capital")), t["name"]
        for rendered, before in ((front, front_empty), (filled, empty)):
            for piece in sounds.values():
                rendered = rendered.replace(" " + piece, "")
            assert rendered == before, t["name"]


# --- the build ------------------------------------------------------------------------------------


def _note(code="FIN", native="Suomi / Finland", capital="Helsinki / Helsingfors", language="Finnish / Swedish"):
    record = RegionRecord(code=parse_one(code), name_en=code, name_native=native, category="country", admin="",
                          continent="Europe", geometry=Point(25, 62), sources=["Natural Earth"])
    return build_note(record, entered={"capitalOri": capital, "language": language, "capitalEng": "Helsinki"})


def _table(*rows):
    out = {}
    for code, field, half, spelling, file, match in rows:
        out[(code, field, half)] = {"code": code, "field": field, "half": str(half), "spelling": spelling,
                                    "file": file, "match": match, "#why": ""}
    return out


def _files(tmp_path, names_files):
    sources = {}
    for name, file in names_files:
        (tmp_path / name).write_bytes(b"ID3fake")
        sources[name] = {"file": name, "source": audio.file_page(file), "licence": "CC BY-SA 4.0",
                         "author": "Speaker: X Recorder: X", "commons_file": file}
    return sources


def test_attach_fills_the_fields_in_the_halves_order_and_credits_each_recording(tmp_path):
    note = _note()
    table = _table(("FIN", "placeOri", 1, "Suomi", "LL-Q1412 (fin)-X-Suomi.wav", "exact"),
                   ("FIN", "placeOri", 2, "Finland", "Sv-Finland.ogg", "exact"),
                   ("FIN", "capitalOri", 2, "Helsingfors", "Sv-Helsingfors.ogg", "exact"))
    sources = _files(tmp_path, [("FIN-pa1.mp3", "LL-Q1412 (fin)-X-Suomi.wav"), ("FIN-pa2.mp3", "Sv-Finland.ogg"),
                                ("FIN-ca2.mp3", "Sv-Helsingfors.ogg")])
    got = audio.attach(note, table, tmp_path, sources)
    assert not got.problems and not got.stale and not got.missing
    assert note.fields["placeAudio"] == "[sound:FIN-pa1.mp3] [sound:FIN-pa2.mp3]"
    assert note.fields["capitalAudio"] == "[sound:FIN-ca2.mp3]"
    assert [p.name for p in got.paths] == ["FIN-pa1.mp3", "FIN-pa2.mp3", "FIN-ca2.mp3"]
    assert "FIN-ca2.mp3" in note.media_basenames
    assert ("https://commons.wikimedia.org/wiki/File:Sv-Helsingfors.ogg (audio: Speaker: X Recorder: X, "
            "CC BY-SA 4.0)") in note.fields["source"].split("<br>")
    assert note.fields["source"].startswith("Natural Earth<br>")


def test_a_file_with_no_attribution_row_is_refused(tmp_path):
    note = _note()
    (tmp_path / "FIN-pa1.mp3").write_bytes(b"ID3fake")
    got = audio.attach(note, _table(("FIN", "placeOri", 1, "Suomi", "Fi-Suomi.ogg", "exact")), tmp_path, {})
    assert len(got.problems) == 1 and "no row in" in got.problems[0]
    assert note.fields["placeAudio"] == "" and not got.paths
    # A row naming another Commons file is refused too: the file on disk is not the chosen one.
    sources = _files(tmp_path, [("FIN-pa1.mp3", "Fi-Other.ogg")])
    got = audio.attach(_note(), _table(("FIN", "placeOri", 1, "Suomi", "Fi-Suomi.ogg", "exact")), tmp_path, sources)
    assert len(got.problems) == 1 and "names 'Fi-Other.ogg'" in got.problems[0]


def test_a_renamed_half_loses_its_stale_recording_and_a_type_word_need_not_be_said(tmp_path):
    note = _note(code="FIN", native="Suomen tasavalta", language="Finnish", capital="Helsinki")
    sources = _files(tmp_path, [("FIN-pa1.mp3", "Fi-Suomi.ogg"), ("FIN-ca1.mp3", "Fi-Helsinki.ogg")])
    got = audio.attach(note, _table(("FIN", "placeOri", 1, "Suomi", "Fi-Suomi.ogg", "exact"),
                                    ("FIN", "capitalOri", 1, "Helsinki", "Fi-Helsinki.ogg", "exact")),
                       tmp_path, sources)
    assert len(got.stale) == 1 and note.fields["placeAudio"] == "" and note.fields["capitalAudio"]
    assert audio.spoken_forms("Provincia de Buenos Aires", "Spanish") == [("Provincia de Buenos Aires", "Buenos Aires")]


def test_the_package_carries_exactly_the_referenced_recordings_and_the_manifest_records_them(tmp_path):
    note = _note()
    sources = _files(tmp_path, [("FIN-pa1.mp3", "Fi-Suomi.ogg"), ("STRAY-pa1.mp3", "Fi-Stray.ogg")])
    got = audio.attach(note, _table(("FIN", "placeOri", 1, "Suomi", "Fi-Suomi.ogg", "exact")), tmp_path, sources)
    apkg, manifest = tmp_path / "deck.apkg", tmp_path / "manifest.json"
    write_package([note], got.paths, apkg, deck_name="T::Test")
    with zipfile.ZipFile(apkg) as zf:
        media_map = json.loads(zf.read("media"))
    assert sorted(media_map.values()) == ["FIN-pa1.mp3"]
    write_manifest([note], manifest, "T::Test", "fp")
    entry = json.loads(manifest.read_text(encoding="utf-8"))["notes"][0]
    assert "FIN-pa1.mp3" in entry["media"]
    assert entry["audio"] == [{"field": "placeAudio", "half": 1, "basename": "FIN-pa1.mp3",
                               "commons_file": "Fi-Suomi.ogg", "spelling": "Suomi"}]
    assert entry["fields"]["placeAudio"] == "[sound:FIN-pa1.mp3]"


def test_a_defunct_unit_leaves_its_recordings_out_of_the_package(tmp_path):
    note = _note()
    paths = [tmp_path / "FIN-m.png", tmp_path / "FIN-pa1.mp3", tmp_path / "FIN-ca2.mp3", tmp_path / "NOR-pa1.mp3"]
    kept, media_paths, left = defunct.for_package([note], paths, {"FIN"})
    assert kept == [] and left == ["FIN"] and [Path(p).name for p in media_paths] == ["NOR-pa1.mp3"]


def test_the_committed_table_is_well_formed():
    """Every row names a field and half, and every machine row's spelling is that half's today (or the half
    less its type word): a renamed card's row is a stale row, re-run `--select --apply`."""
    rows = audio.load()
    from src import wiktionary
    from src.notedata import country_of

    notes = wiktionary.load_rows(wiktionary.NOTES)
    stale = []
    for (code, field, half), row in rows.items():
        if audio.by_person(row) or row["file"] == audio.NONE:
            continue
        forms = audio.spoken_forms(notes.get(code, {}).get(field, ""), notes.get(code, {}).get("language", ""),
                                   country_of(code))
        if half > len(forms) or row["spelling"] != forms[half - 1][row["match"] == "less-type-word"]:
            stale.append((code, field, half))
        assert row["match"] in audio.MATCH_RANK and row["tie"] in ("tied", "spelling-only")
    assert not stale, stale[:10]


# --- a measurement read as the cards stand today (2026-12-08) --------------------------------------------------

_COLS = "code\tfield\thalf\tspelling\tlanguage\tsource\tfile\tlicence\tauthor\tduration\tmp3_transcode\tmatch\ttie"


def _measured(*rows):
    return "\n".join((_COLS,) + tuple("\t".join(r) for r in rows)) + "\n"


def test_the_history_gives_an_old_code_the_code_of_today(tmp_path):
    history = tmp_path / "code_history.tsv"
    history.write_text(
        "old_code\tnew_code\tdate\treason\truling\tevidence\t#note\n"
        "XKO.1_1\tKOS.1_1\t2026-09-07\trecoded: the prefix rewritten\t\tx\t\n"
        "KOS.1_1\tXK-01\t2026-10-21\trecoded: GADM GID to ISO 3166-2\t\tx\t\n"
        "KGZ.6_1\tKG-GO\t2026-11-29\trecoded: GADM GID to ISO 3166-2\t\tx\t\n"
        "AGO.5_1\tAO-CDO\t2026-10-20\tsplit: two units of today's dataset\t\tx\t\n"
        "AGO.5_1\tAO-CGO\t2026-10-20\tsplit: two units of today's dataset\t\tx\t\n"
        "OLD.1_1\t-\t2026-10-03\tdefunct: dissolved\t\tx\t\n", encoding="utf-8-sig")
    moved = audio.recoded_codes(history)
    assert moved == {"XKO.1_1": "XK-01", "KOS.1_1": "XK-01", "KGZ.6_1": "KG-GO"}   # a chain to its end; no split


def test_a_measurement_is_read_under_todays_code_and_half(tmp_path):
    # The measurement of 2026-11-01 keyed Osh on its GADM code (recoded 2026-11-29) and Debar's Macedonian name as
    # half 1 of a capital since written `Dibër / Дебар`: read as keyed, a selection put Osh's recording under a code
    # no card has, Debar's under the Albanian half, and dropped the rows the cards play.
    (tmp_path / audio.CANDIDATES).write_text(_measured(
        ("KGZ.6_1", "placeOri", "1", "Ош", "Kyrgyz", "lingua-libre", "LL-Q9255 (kir)-A-Ош.wav", "CC0", "A", "0.6", "yes",
         "exact", "spelling-only"),
        ("MK-303", "capitalOri", "1", "Дебар", "Macedonian", "wiktionary-enwiktionary", "Mk-Debar.ogg", "CC BY-SA 3.0",
         "I", "1.0", "yes", "exact", "spelling-only"),
        ("MK-303", "placeOri", "1", "Дебар", "Macedonian", "wiktionary-enwiktionary", "Mk-Debar.ogg", "CC BY-SA 3.0",
         "I", "1.0", "yes", "less-type-word", "spelling-only"),
        ("VE-L", "placeOri", "1", "Mérida (Venezuela)", "Spanish", "commons-title", "Es-Mérida (Venezuela).ogg", "CC0",
         "B", "1.0", "yes", "exact", "spelling-only"),
        ("XX-GONE", "placeOri", "1", "Gone", "English", "commons-title", "En-Gone.ogg", "CC0", "B", "1.0", "yes", "exact",
         "spelling-only")), encoding="utf-8")
    (tmp_path / audio.MORE_CANDIDATES).write_text(_measured(           # measured after the recode, under today's code
        ("KG-GO", "placeOri", "1", "Ош", "Kyrgyz", "wiktionary-kywiktionary", "LL-Q9255 (kir)-A-Ош.wav", "CC0", "A", "0.6",
         "yes", "exact", "spelling-only")), encoding="utf-8")
    halves = [audio.Half("KG-GO", "placeOri", 1, "Ош", "", ("Kyrgyz", "Russian"), ()),
              audio.Half("MK-303", "capitalOri", 1, "Dibër", "", ("Albanian",), ()),
              audio.Half("MK-303", "capitalOri", 2, "Дебар", "", ("Macedonian",), ()),
              audio.Half("MK-303", "placeOri", 1, "Komuna e Dibrës", "", ("Albanian",), ()),
              audio.Half("MK-303", "placeOri", 2, "Општина Дебар", "Дебар", ("Macedonian",), ()),
              audio.Half("VE-L", "placeOri", 1, "Mérida", "", ("Spanish",), ())]
    today = audio.Today(halves, {"KGZ.6_1": "KG-GO"})
    found = audio.read_candidates(tmp_path, today)
    assert [(c.code, c.field, c.half, c.match, c.sources) for c in found] == [
        ("KG-GO", "placeOri", 1, "exact", ("lingua-libre", "wiktionary-kywiktionary")),    # one candidate, both sources
        ("MK-303", "capitalOri", 2, "exact", ("wiktionary-enwiktionary",)),
        ("MK-303", "placeOri", 2, "less-type-word", ("wiktionary-enwiktionary",))]
    assert today.tally == {audio.STALE: 2, "read under the card's code of today": 1,
                           "read under the half's number of today": 2}
    # The table the cards play is then what the selection keeps: nothing dropped, nothing under an old key.
    chosen, _refused, counted = audio.choose(found)
    existing = {k: audio.row_for(c, len(counted[k])) for k, c in chosen.items()}
    rows, tally = audio.merge(existing, chosen, counted)
    assert rows == existing and tally["dropped"] == 0 and not tally["changed"] and not tally["added"]
    # Read as keyed, the same rows come back under the old code and half, and a renamed card's old spelling with them.
    as_keyed = {(c.code, c.field, c.half) for c in audio.read_candidates(tmp_path)}
    assert {("KGZ.6_1", "placeOri", 1), ("MK-303", "capitalOri", 1), ("XX-GONE", "placeOri", 1)} <= as_keyed


def test_a_half_keeps_its_number_where_two_halves_are_spelled_alike():
    halves = [audio.Half("XX", "capitalOri", 1, "Suva", "", ("Fijian",), ()),
              audio.Half("XX", "capitalOri", 2, "Suva", "", ("English",), ())]
    today = audio.Today(halves)
    assert today.key("XX", "capitalOri", 2, "Suva", "exact") == ("XX", 2)
    assert today.key("XX", "capitalOri", 3, "Suva", "exact") == ("XX", 1)
    assert today.key("XX", "capitalOri", 1, "", "exact") is None
    assert today.key("XX", "placeOri", 1, "Suva", "exact") is None             # another field's half is not this one's


def test_a_selection_keeps_every_row_the_cards_play():
    """The committed table against the measurement on disk, read as the cards stand today: no row is dropped and
    none moves to another file's key. (A dropped row here is a recording the deck would lose on the next
    `--select --apply`; on 2026-12-08 eleven were, under three recoded cards and five reordered capitals.)"""
    if not (audio.MEASUREMENT_DIR / audio.CANDIDATES).exists():
        pytest.skip("the measurement is not on this machine (data/audio/measurement/)")
    halves = audio.native_halves()
    found = audio.read_candidates(audio.MEASUREMENT_DIR, audio.Today(halves, audio.recoded_codes()))
    chosen, _refused, counted = audio.choose(found, {(h.code, h.field, h.half): h.spelling for h in halves},
                                             audio.half_languages(halves))
    existing = audio.load()
    rows, _tally = audio.merge(existing, chosen, counted)
    live = {h.code for h in halves}
    assert not [k for k in chosen if k[0] not in live]
    assert sorted(k for k in existing if k not in rows) == []


def test_dutch_provincie_is_a_type_word_the_card_keeps():
    from src import wiktionary

    assert wiktionary.less_type_word("Provincie Antwerpen") == ("Antwerpen", "Provincie ")
    assert audio.spoken_forms("Provincie Antwerpen", "Dutch") == [("Provincie Antwerpen", "Antwerpen")]
    assert wiktionary.less_type_word("Provincie") == ("", "")                     # the word alone is the name
    # a Dutch recording of the bare name counts for the half; an English one does not (the type word is not English)
    dutch = cand(code="BE-VAN", spelling="Antwerpen", language="Dutch", match="less-type-word", file="Nl-Antwerpen.ogg")
    assert audio.refusal(dutch, "Provincie Antwerpen", ("Dutch",)) == ""
    assert "Provincie " not in audio.ENGLISH_TYPE_WORDS


# --- the two sources of 2026-11-08: Commons series by prefix, the half's own-language Wiktionary ---------------


def half(code="PT-10", field="placeOri", n=1, spelling="Distrito de Leiria", short="Leiria",
         languages=("Portuguese",), wikis=(("pt", "Portuguese"),)):
    return audio.Half(code, field, n, spelling, short, languages, wikis)


def test_a_title_names_its_language_only_by_a_tag():
    assert audio.title_language("LL-Q150 (fra)-Lepticed7-Paris.wav") == "fr"
    assert audio.title_language("File:Zh-Anhui.ogg") == "zh"
    assert audio.title_language("Pt-pt Leiria FF.ogg") == "pt"
    assert audio.title_language("FR-BE-BW--Kisangani.ogg") == "fr"
    assert audio.title_language("en-uk-David.ogg") == "en"
    assert audio.title_language("Zh-nan-czhu, tai5 uang1.ogg") == "zh-min-nan"   # Min Nan, not Mandarin
    assert audio.title_language("LL-Q9186 (yue)-Justinrleung-臺灣.wav") == "zh-yue"
    assert audio.title_language("Zh-hak-Hakka.ogg") == "hak"
    for untagged in ("Hanoi.ogg", "La Paz.ogg", "Cao Bang.ogg", "Alytus.ogg", "Yuengling.ogg", "Yue.ogg"):
        assert audio.title_language(untagged) == "", untagged
    assert audio.commons_title("it-Lombardia.ogg") == "It-Lombardia.ogg"


def test_a_series_title_joins_on_the_exact_spelling_in_the_series_language():
    halves = [half(), half(field="capitalOri", spelling="Leiria", short=""),
              half(code="XXX", spelling="Leiria", short="", languages=("Spanish",), wikis=(("es", "Spanish"),))]
    rows = audio.series_candidates(halves, {"Pt-pt ": ["Pt-pt Leiria FF.ogg", "Pt-pt Lisboa FF.ogg"],
                                            "Es-mx-": ["Es-mx-leiria.ogg"]})          # a first letter is spelling
    got = {(r["code"], r["field"], r["match"], r["spelling"], r["source"]) for r in rows}
    assert got == {("PT-10", "placeOri", "less-type-word", "Leiria", "commons-title-series"),
                   ("PT-10", "capitalOri", "exact", "Leiria", "commons-title-series")}
    # it ranks with the Commons title probe, so the written order (and every `#why`'s rule) stands
    assert cand(sources=(audio.SERIES_SOURCE,)).source_rank() == cand(sources=("commons-title",)).source_rank()


def test_a_title_that_names_its_language_in_words_tags_it():
    # ruled 2026-12-11: `Pronunciation of <name> in <Language>` is tagged with the language it names
    assert audio.title_language("Pronunciation of Burgos in Spanish.ogg") == "es"
    assert audio.title_language("File:Pronunciation_of_Girona_in_Catalan.ogg") == "ca"
    assert audio.title_language("Pronunciation of Ourense in Galician.ogg") == "gl"
    for unnamed in ("Pronunciation of Bruxelles in Brussels French.wav", "Pronunciation of j in European languages.png",
                    'Pronunciation of "Chen".oga', "Pronunciation of Annapolis (a city in Maryland).ogg"):
        assert audio.title_language(unnamed) == "", unnamed
    assert audio.NAMED_PREFIX in audio.SERIES                     # listed whole by prefix, as every series is


def test_the_peruvian_series_joins_perus_cards_and_no_other_countrys():
    # Ruled 2026-12-29 by Jens Nordmark (@nordmarj), on `ES-pe - Moquegua.ogg` and its like.
    spanish = dict(field="capitalOri", short="", languages=("Spanish",), wikis=(("es", "Spanish"),))
    halves = [half(code="PE-MOQ", spelling="Moquegua", **spanish), half(code="PE-ANC", spelling="Trujillo", **spanish),
              half(code="VE-T", spelling="Trujillo", **spanish), half(code="ES-CC", spelling="Trujillo", **spanish)]
    assert "ES-pe - " in audio.SERIES                              # listed whole by prefix, as every series is
    rows = audio.series_candidates(halves, {"ES-pe - ": ["ES-pe - Moquegua.ogg", "ES-pe - Trujillo.oga",
                                                         "ES-pe - trujillo.ogg"]})
    assert {(r["code"], r["file"], r["language"]) for r in rows} == {
        ("PE-MOQ", "ES-pe - Moquegua.ogg", "Spanish"), ("PE-ANC", "ES-pe - Trujillo.oga", "Spanish")}
    # Whatever finds the file: a Wiktionary entry that uses it gives it to no other country's card either.
    counting, untagged = audio.wiktionary_candidates(halves, {("es", "Trujillo"): ["ES-pe - Trujillo.oga"]})
    assert {r["code"] for r in counting} == {"PE-ANC"} and untagged == []
    assert audio.series_may_join("ES-pe - Trujillo.oga", "PER") and not audio.series_may_join("ES-pe - Trujillo.oga", "HND")


def test_a_named_language_series_joins_on_the_exact_spelling_in_the_language_it_names():
    spanish = dict(languages=("Spanish",), wikis=(("es", "Spanish"),))
    catalan = dict(languages=("Catalan",), wikis=(("ca", "Catalan"),))
    halves = [half(code="ES-BU", spelling="Provincia de Burgos", short="Burgos", **spanish),
              half(code="ES-BU", field="capitalOri", spelling="Burgos", short="", **spanish),
              half(code="ES-C", field="capitalOri", n=2, spelling="La Coruña", short="", **spanish),
              half(code="ES-GI", field="capitalOri", spelling="Girona", short="", **catalan),
              half(code="ES-GI", field="capitalOri", n=2, spelling="Gerona", short="", **spanish),
              half(code="ES-T", field="capitalOri", spelling="Tarragona", short="",
                   languages=("Catalan", "Spanish"), wikis=(("ca", "Catalan"), ("es", "Spanish")))]
    listed = {audio.NAMED_PREFIX: [
        "Pronunciation of Burgos in Spanish.ogg",
        "Pronunciation of A Coruña in Spanish.ogg",               # another form than the card's La Coruña
        "Pronunciation of Girona in Spanish.ogg",                 # the Spanish half is spelled Gerona
        "Pronunciation of Girona in Catalan.ogg",
        "Pronunciation of Tarragona in Spanish.ogg",
        "Pronunciation of Burgos in European languages.png",      # names no language
        "Pronunciation of burgos in Spanish.ogg"]}                # a first letter is spelling
    rows = audio.series_candidates(halves, listed)
    got = {(r["code"], r["field"], r["half"], r["match"], r["language"], r["file"]) for r in rows}
    assert got == {
        ("ES-BU", "placeOri", "1", "less-type-word", "Spanish", "Pronunciation of Burgos in Spanish.ogg"),
        ("ES-BU", "capitalOri", "1", "exact", "Spanish", "Pronunciation of Burgos in Spanish.ogg"),
        ("ES-GI", "capitalOri", "1", "exact", "Catalan", "Pronunciation of Girona in Catalan.ogg"),
        ("ES-T", "capitalOri", "1", "exact", "Spanish", "Pronunciation of Tarragona in Spanish.ogg")}
    assert {r["source"] for r in rows} == {audio.SERIES_SOURCE}
    assert {r["tie"] for r in rows} == {"spelling-only"}


def test_a_series_bound_to_a_country_joins_that_countrys_cards_only():
    # ruled 2026-12-11: the Spanish files of the named-language series join Spain's cards only
    spanish = dict(languages=("Spanish",), wikis=(("es", "Spanish"),))
    cordoba = dict(field="capitalOri", spelling="Córdoba", short="", **spanish)
    halves = [half(code="ES-CO", **cordoba), half(code="AR-X", **cordoba),
              half(code="CO-COR", spelling="Departamento de Córdoba", short="Córdoba", **spanish),
              half(code="ES-EX", field="capitalOri", spelling="Mérida", short="", **spanish),
              half(code="VE-L", field="capitalOri", spelling="Mérida", short="", **spanish),
              half(code="ESP", field="capitalOri", spelling="Madrid", short="", **spanish)]
    rows = audio.series_candidates(halves, {
        audio.NAMED_PREFIX: ["Pronunciation of Córdoba in Spanish.ogg", "Pronunciation of Mérida in Spanish.ogg",
                             "Pronunciation of Madrid in Spanish.ogg"],
        "Es-mx-": ["Es-mx-Córdoba.ogg"]})                           # a series bound to no country joins any card
    named = {(r["code"], r["file"]) for r in rows if r["file"].startswith(audio.NAMED_PREFIX)}
    assert named == {("ES-CO", "Pronunciation of Córdoba in Spanish.ogg"),
                     ("ES-EX", "Pronunciation of Mérida in Spanish.ogg"),
                     ("ESP", "Pronunciation of Madrid in Spanish.ogg")}
    assert {r["code"] for r in rows if r["file"] == "Es-mx-Córdoba.ogg"} == {"ES-CO", "AR-X", "CO-COR"}
    assert audio.series_may_join("File:Pronunciation_of_Córdoba_in_Spanish.ogg", "ES-CO")
    assert not audio.series_may_join("Pronunciation of Córdoba in Spanish.ogg", "AR-X")
    assert audio.series_may_join("Pronunciation of Girona in Catalan.ogg", "AD-07")      # only the Spanish files are bound
    assert audio.series_may_join("LL-Q1321 (spa)-Ana-Córdoba.wav", "AR-X")
    # the same file found on a Wiktionary entry is bound no less
    counting, untagged = audio.wiktionary_candidates(
        halves[:2], {("es", "Córdoba"): ["Pronunciation of Córdoba in Spanish.ogg"]})
    assert [r["code"] for r in counting] == ["ES-CO"] and untagged == []
    counting, untagged = audio.enwiktionary_candidates(
        halves[:2], {("en", "Córdoba"): ["Pronunciation of Córdoba in Spanish.ogg"]})
    assert [r["code"] for r in counting] == ["ES-CO"] and untagged == []


def test_a_wiktionary_file_counts_only_where_its_title_names_the_halfs_language():
    halves = [half(code="CN-AH", spelling="安徽", short="", languages=("Mandarin Chinese",), wikis=(("zh", "Mandarin Chinese"),)),
              half(code="AE-AJ", spelling="عجمان", short="", languages=("Arabic",), wikis=(("ar", "Arabic"),))]
    entries = {("zh", "安徽"): ["Zh-Anhui.ogg", "Zh-nan-czhu, an1 hui1.ogg", "Anhui pronunciation.ogg",
                               "LL-Q1860 (eng)-X-Anhui.wav"],
               ("ar", "عجمان"): ["Ar-Ajman.ogg"]}                                   # an abjad: never asked
    counting, untagged = audio.wiktionary_candidates(halves, entries)
    assert [(r["code"], r["file"], r["source"]) for r in counting] == [("CN-AH", "Zh-Anhui.ogg", "wiktionary-zhwiktionary")]
    assert [r["file"] for r in untagged] == ["Anhui pronunciation.ogg"]             # for a reader, not counted
    assert cand(sources=("wiktionary-zhwiktionary",)).source_rank() == cand(sources=("wiktionary-enwiktionary",)).source_rank()


class _Pages:
    def __init__(self, response):
        self.response = response

    def get(self, api, params):
        assert api == "https://th.wiktionary.org/w/api.php" and params["redirects"] == "1"
        return self.response


def test_an_entry_answers_for_every_title_that_reaches_it():
    response = {"query": {"redirects": [{"from": "จังหวัดเชียงใหม่", "to": "เชียงใหม่"}],
                          "pages": [{"title": "เชียงใหม่", "images": [{"title": "File:Th-Chiang Mai.ogg"},
                                                                    {"title": "File:Thailand flag.svg"}]},
                                    {"title": "ไม่มี", "missing": True}]}}
    got = audio.entry_files(_Pages(response), "th", ["จังหวัดเชียงใหม่", "เชียงใหม่", "ไม่มี"])
    assert got == {("th", "จังหวัดเชียงใหม่"): ["Th-Chiang Mai.ogg"], ("th", "เชียงใหม่"): ["Th-Chiang Mai.ogg"]}


def test_an_entrys_answer_is_reused_per_title_whatever_its_batch(tmp_path):
    # A narrowed run batches the titles anew; each takes its latest cached answer, and only a title no answer
    # holds is asked.
    from src import audio_eng

    api = "https://es.wiktionary.org/w/api.php"

    def line(titles, pages):
        params = {"format": "json", "formatversion": "2", "action": "query", "prop": "images",
                  "titles": "|".join(titles), "imlimit": "max", "redirects": "1"}
        return json.dumps({"key": audio_eng.cache_key(api, params), "api": api, "params": params,
                           "response": {"query": {"pages": pages}}}) + "\n"

    path = tmp_path / "cache.jsonl"
    path.write_text(
        line(["Burgos", "Lugo"], [{"title": "Burgos", "images": [{"title": "File:Es-Burgos.ogg"}]},
                                  {"title": "Lugo", "images": [{"title": "File:Es-Lugo-old.ogg"}]}])
        + line(["Lugo", "Oviedo"], [{"title": "Lugo", "images": [{"title": "File:Es-Lugo.ogg"}]},
                                    {"title": "Oviedo", "missing": True}]), encoding="utf-8")
    cache = audio_eng.Cache(path, old=None, offline=True)
    got = audio.entry_files(cache, "es", ["Burgos", "Lugo", "Oviedo"])      # a batch neither cached answer is keyed on
    assert got == {("es", "Burgos"): ["Es-Burgos.ogg"], ("es", "Lugo"): ["Es-Lugo.ogg"]}
    with pytest.raises(LookupError):
        audio.entry_files(cache, "es", ["Burgos", "Zamora"])               # no answer holds Zamora: it is asked


def test_a_wiktionary_api_is_used_under_the_api_etiquette_not_robots():
    http = audio.Http(session=object())
    assert http.allowed("https://zh.wiktionary.org/w/api.php")
    assert http.allowed("https://www.wikidata.org/w/api.php")
    assert not audio.WIKIMEDIA_API.match("https://zh.wiktionary.org/wiki/安徽")


class Host:
    """A host answering its robots.txt with one status and body, and every other address with a file."""

    def __init__(self, status=200, robots=b""):
        self.status, self.robots, self.asked = status, robots, []

    def get(self, url, **kwargs):
        import requests

        self.asked.append(url)
        answer = requests.Response()
        answer.status_code, answer._content = (self.status, self.robots) if url.endswith("/robots.txt") else (200, b"mp3")
        return answer


def test_robots_txt_is_read_once_with_its_wildcards_and_its_crawl_delay():
    host, slept = Host(robots=b"User-agent: *\nCrawl-delay: 9\nDisallow: /*?sheet=\n"), []
    http = audio.Http(session=host, sleep=slept.append)
    assert http.get("https://a.example/a.mp3").content == b"mp3"
    assert slept == [9, 9]                                    # after robots.txt, and after the file
    with pytest.raises(PermissionError):
        http.get("https://a.example/n?sheet=5")
    assert host.asked == ["https://a.example/robots.txt", "https://a.example/a.mp3"]


UPLOAD = "https://upload.wikimedia.org/wikipedia/commons/"


@pytest.fixture
def clock(monkeypatch):
    """The shared pace on a clock that only a sleep moves; the list of its sleeps."""
    from types import SimpleNamespace

    from src import commons, pace

    slept = []
    monkeypatch.setattr(pace, "time", SimpleNamespace(monotonic=lambda: 1000.0 + sum(slept), sleep=slept.append))
    monkeypatch.setattr(commons, "FILE_PACE", pace.Pace(commons.FILE_SERVER))
    return slept


def test_recordings_and_pictures_ask_the_file_server_at_one_pace(clock):
    from src import audio_eng, commons

    host, own = Host(), []
    audio.Http(session=host, sleep=own.append).get(UPLOAD + "a.mp3")
    audio_eng.EngHttp(session=host, sleep=own.append).get(UPLOAD + "b.mp3")
    commons.FileServer(host).read(UPLOAD + "1/12/c.svg")
    assert [u.rsplit("/", 1)[1] for u in host.asked] == ["robots.txt", "a.mp3", "robots.txt", "b.mp3", "robots.txt", "c.svg"]
    assert clock == [commons.FILE_PAUSE_SECONDS] * 5 and own == []


def test_a_refused_recording_ends_the_run_and_those_before_it_keep_their_rows(tmp_path, clock):
    from src import pace

    class Refusing(Host):
        def get(self, url, **kwargs):
            answer = super().get(url, **kwargs)
            if url.endswith("b.mp3"):
                answer.status_code, answer.headers["Retry-After"] = 429, "600"
            return answer

    rows = {(c, "placeOri", 1): {**audio.row_for(cand(code=c, file=f"{n}.ogg"), 1)} for c, n in (("FIN", "a"), ("NOR", "b"))}
    (tmp_path / audio.VIDEOINFO_FILE).write_text(json.dumps(
        {f"{n}.ogg": {"mp3": f"{UPLOAD}{n}.mp3", "licence": "CC0", "author": "X"} for n in "ab"}), encoding="utf-8")
    host = Refusing()
    with pytest.raises(pace.ServerStop, match="Retry-After: 600"):
        audio.fetch(rows, tmp_path, apply=True, http=audio.Http(session=host, sleep=lambda s: None), progress=lambda *_: None)
    assert [r["commons_file"] for r in audio.load_sources(tmp_path).values()] == ["a.ogg"]
    assert host.asked.count(UPLOAD + "b.mp3") == 1


def test_a_lagged_api_is_waited_for_as_long_as_it_asks():
    import requests

    from src import pace

    def http(*waits):
        answers = [(b'{"error": {"code": "maxlag"}}', w) for w in waits] + [(b"{}", "")]

        class Api:
            def get(self, url, **kwargs):
                answer = requests.Response()
                answer.status_code, (answer._content, wait) = 200, answers.pop(0)
                answer.headers = {"Retry-After": wait} if wait else {}
                return answer

        return audio.Http(session=Api(), sleep=slept.append)

    slept = []
    http("90", "").get(audio.API)
    assert slept == [1.0, 90.0, 1.0, 10.0, 1.0]
    with pytest.raises(pace.ServerStop):
        http("600").get(audio.API)


def test_a_robots_txt_that_is_not_there_allows_and_one_not_served_never_does():
    for status, allows in ((404, True), (410, True), (400, False), (403, False), (500, False)):
        assert audio.Http(session=Host(status), sleep=lambda s: None).allowed("https://a.example/a.mp3") is allows


def test_the_further_candidates_are_read_beside_the_measurement(tmp_path):
    cols = "code\tfield\thalf\tspelling\tlanguage\tsource\tfile\tlicence\tauthor\tduration\tmp3_transcode\tmatch\ttie"
    (tmp_path / audio.CANDIDATES).write_text(cols + "\n", encoding="utf-8")
    (tmp_path / audio.MORE_CANDIDATES).write_text(
        cols + "\nPT-10\tcapitalOri\t1\tLeiria\tPortuguese\tcommons-title-series\tPt-pt Leiria FF.ogg\tCC BY-SA 3.0\tA"
        "\t1.29\tyes\texact\tspelling-only\n", encoding="utf-8")
    [c] = audio.read_candidates(tmp_path)
    assert (c.code, c.file, c.sources) == ("PT-10", "Pt-pt Leiria FF.ogg", ("commons-title-series",))


# --- English Wiktionary's entries for the native spellings (ruled 2026-11-19) -----------------------------------


def test_an_english_wiktionary_file_counts_by_its_tag_or_by_the_section_that_sets_it():
    halves = [half(code="MK-201", spelling="Берово", short="", languages=("Macedonian",), wikis=(("mk", "Macedonian"),)),
              half(code="KE-02", spelling="Kaunti ya Baringo", short="Baringo", languages=("Swahili",),
                   wikis=(("sw", "Swahili"),)),
              half(code="AZ-BA", spelling="Bərdə", short="", languages=("Azerbaijani",), wikis=(("az", "Azerbaijani"),)),
              half(code="EG-C", spelling="القاهرة", short="", languages=("Arabic",), wikis=(("ar", "Arabic"),))]
    wikitext = ("==English==\n{{audio|en|Baringo untagged.ogg|Audio}}\n"
                "==Macedonian==\n===Pronunciation===\n* {{audio|mk|Berovo.ogg|Audio}}\n")
    sections = {"Берово": audio.wikitext_sections(wikitext)}
    entries = {("en", "Берово"): ["Mk-Berovo.ogg", "Berovo.ogg", "Sr-Berovo.ogg"],     # tag, section, another language
               ("en", "Baringo"): ["Sw-ke-Baringo.flac"],                               # the half less its type word
               ("en", "Bərdə"): ["Barda.ogg"],                                          # untagged, no section read
               ("en", "القاهرة"): ["Ar-al-Qahira.ogg"]}                                 # an abjad: never asked
    counting, untagged = audio.enwiktionary_candidates(halves, entries, sections)
    got = {(r["code"], r["file"], r["match"], r["language"], r["source"]) for r in counting}
    assert got == {("MK-201", "Mk-Berovo.ogg", "exact", "Macedonian", "wiktionary-enwiktionary"),
                   ("MK-201", "Berovo.ogg", "exact", "Macedonian", "wiktionary-enwiktionary"),
                   ("KE-02", "Sw-ke-Baringo.flac", "less-type-word", "Swahili", "wiktionary-enwiktionary")}
    assert [(r["code"], r["file"]) for r in untagged] == [("AZ-BA", "Barda.ogg")]   # for a reader, not counted
    # an English section's untagged file is not a Macedonian half's
    assert "macedonian" not in audio.wikitext_sections(wikitext).get("Baringo untagged.ogg", set())


def test_the_english_wiktionary_candidates_are_read_beside_the_measurement(tmp_path):
    cols = "code\tfield\thalf\tspelling\tlanguage\tsource\tfile\tlicence\tauthor\tduration\tmp3_transcode\tmatch\ttie"
    (tmp_path / audio.CANDIDATES).write_text(cols + "\n", encoding="utf-8")
    (tmp_path / audio.ENWIKT_CANDIDATES).write_text(
        cols + "\nMK-201\tplaceOri\t1\tБерово\tMacedonian\twiktionary-enwiktionary\tMk-Berovo.ogg\tCC BY-SA 4.0\tA"
        "\t1.1\tyes\texact\tspelling-only\n", encoding="utf-8")
    [c] = audio.read_candidates(tmp_path)
    assert (c.code, c.file, c.sources) == ("MK-201", "Mk-Berovo.ogg", ("wiktionary-enwiktionary",))
    chosen, _refused, _counted = audio.choose([c])
    assert "rule of 2026-11-01 on native recordings" in audio.why_for(chosen[("MK-201", "placeOri", 1)], 1)


def test_english_wiktionary_is_asked_every_half_of_the_cards_named_and_the_decks_empty_or_measured_halves():
    halves = [half(code="CN-3702", spelling="青岛市", languages=("Chinese",), wikis=(("zh", "Chinese"),)),
              half(code="CN-3702", field="capitalOri", spelling="青岛", short="", languages=("Chinese",),
                   wikis=(("zh", "Chinese"),)),
              half(code="MK-303", field="capitalOri", n=2, spelling="Дебар", short="", languages=("Macedonian",),
                   wikis=(("mk", "Macedonian"),)),
              half(code="FIN", spelling="Suomi", short="", languages=("Finnish",), wikis=(("fi", "Finnish"),))]
    have = {("CN-3702", "placeOri", 1), ("MK-303", "capitalOri", 2), ("FIN", "placeOri", 1)}
    measured = {("MK-303", "capitalOri", 2)}
    named, why = audio.enwiktionary_halves(halves, have, measured, frozenset({"CN-3702"}))
    assert [h.code for h in named] == ["CN-3702", "CN-3702"]       # a half with a row in the table too
    assert why == {"halves of the cards named": 2}
    whole, why = audio.enwiktionary_halves(halves, have, measured)
    assert [(h.code, h.field) for h in whole] == [("CN-3702", "capitalOri"), ("MK-303", "capitalOri")]
    assert why == {"halves with no row": 1, "halves with a row, measured before": 1}      # never FIN: no row of it


ENWIKT_COLS = ("code", "field", "half", "spelling", "language", "source", "file", "licence", "author", "duration",
               "mp3_transcode", "match", "tie")


def _enwikt_row(code, field, n, spelling, file, language="Chinese", match="exact"):
    return dict(zip(ENWIKT_COLS, (code, field, str(n), spelling, language, audio.ENWIKT_SOURCE, file, "CC BY-SA 4.0",
                                  "A", "1.0", "yes", match, "spelling-only")))


def _measure_offline(monkeypatch, tmp_path, halves, have, entries, codes=None):
    """`measure_enwiktionary` on stand-ins for the deck, the table and the answers; the two files it writes, read."""
    from src import audio_eng

    monkeypatch.setattr(audio, "native_halves", lambda: halves)
    monkeypatch.setattr(audio, "load", lambda table: {k: {} for k in have})
    monkeypatch.setattr(audio, "recoded_codes", lambda: {})
    monkeypatch.setattr(audio, "entry_files", lambda cache, wiki, titles: {
        (wiki, t): files for t, files in entries.items() if t in titles})
    monkeypatch.setattr(audio, "entry_wikitext", lambda cache, titles: {})
    monkeypatch.setattr(audio_eng, "videoinfo", lambda cache, files, log=None: {
        f: {"missing": False, "licence": "CC BY-SA 4.0", "author": "A", "duration": 1.0, "mp3": True}
        for f in files})
    cache = type("NoCache", (), {"hits": {}})()
    audio.measure_enwiktionary(out_dir=tmp_path, table=tmp_path / "audio.tsv", untagged_path=tmp_path / "u.tsv",
                               codes=codes, cache=cache, log=lambda *a: None)
    return ({(r["code"], r["field"], r["half"], r["file"]) for r in audio._read_tsv(tmp_path / audio.ENWIKT_CANDIDATES)},
            (tmp_path / audio.ENWIKT_CANDIDATES).read_text(encoding="utf-8-sig"))


def _seed(tmp_path, rows):
    audio.safewrite.write_text(tmp_path / audio.ENWIKT_CANDIDATES, "\n".join(
        ["\t".join(ENWIKT_COLS)] + ["\t".join(r[c] for c in ENWIKT_COLS) for r in rows]) + "\n",
        encoding="utf-8-sig", newline="\n")


def test_a_narrowed_english_wiktionary_rerun_keeps_and_refreshes_its_cards_rows_and_no_other_cards(
        monkeypatch, tmp_path):
    # Round 2 of 2026-12-24: a narrowed rerun after the selection asked only the halves the table had no row for, and
    # dropped the cards' earlier rows. Now every half of a card named is asked, whatever the table holds.
    halves = [half(code="CN-3702", spelling="青岛市", short="青岛", languages=("Chinese",), wikis=(("zh", "Chinese"),)),
              half(code="CN-6230", field="capitalOri", spelling="合作", short="", languages=("Chinese",),
                   wikis=(("zh", "Chinese"),)),
              half(code="HU-BU", field="capitalOri", spelling="Budapest", short="", languages=("Hungarian",),
                   wikis=(("hu", "Hungarian"),))]
    other = _enwikt_row("HU-BU", "capitalOri", 1, "Budapest", "Hu-Budapest-old.ogg", language="Hungarian")
    _seed(tmp_path, [_enwikt_row("CN-3702", "placeOri", 1, "青岛", "Zh-old.ogg", match="less-type-word"), other])
    have = {("CN-3702", "placeOri", 1), ("HU-BU", "capitalOri", 1)}        # the selection has written both
    entries = {"青岛": ["Zh-Qingdao.ogg"], "合作": ["Zh-hézuò.ogg"], "Budapest": ["Hu-Budapest.ogg"]}
    got, text = _measure_offline(monkeypatch, tmp_path, halves, have, entries, codes=frozenset({"CN-3702", "CN-6230"}))
    assert got == {("CN-3702", "placeOri", "1", "Zh-Qingdao.ogg"),        # refreshed, though the table has its row
                   ("CN-6230", "capitalOri", "1", "Zh-hézuò.ogg"),
                   ("HU-BU", "capitalOri", "1", "Hu-Budapest-old.ogg")}   # another card's row, as it stood
    assert "\t".join(other[c] for c in ENWIKT_COLS) in text.splitlines()


def test_a_whole_deck_english_wiktionary_rerun_refreshes_the_measured_halves_under_todays_half(monkeypatch, tmp_path):
    # `Дебар` was MK-303's first capital half when measured and is its second since `Dibër / Дебар`: the row is read
    # under today's half, as the selection reads it, refreshed there, and not dropped for the table's row.
    halves = [half(code="MK-303", field="capitalOri", n=1, spelling="Dibër", short="", languages=("Albanian",),
                   wikis=(("sq", "Albanian"),)),
              half(code="MK-303", field="capitalOri", n=2, spelling="Дебар", short="", languages=("Macedonian",),
                   wikis=(("mk", "Macedonian"),)),
              half(code="FIN", spelling="Suomi", short="", languages=("Finnish",), wikis=(("fi", "Finnish"),))]
    _seed(tmp_path, [_enwikt_row("MK-303", "capitalOri", 1, "Дебар", "Mk-Debar.ogg", language="Macedonian")])
    have = {("MK-303", "capitalOri", 2), ("FIN", "placeOri", 1)}
    entries = {"Дебар": ["Mk-Debar.ogg"], "Suomi": ["Fi-Suomi.ogg"]}
    got, _text = _measure_offline(monkeypatch, tmp_path, halves, have, entries)
    assert got == {("MK-303", "capitalOri", "2", "Mk-Debar.ogg")}        # FIN has a row and was never measured: not asked


def test_an_entrys_wikitext_is_reused_per_title_whatever_its_batch(tmp_path):
    from src import audio_eng

    api = "https://en.wiktionary.org/w/api.php"

    def line(titles, pages):
        params = {"format": "json", "formatversion": "2", "action": "query", "prop": "revisions",
                  "rvprop": "content", "rvslots": "main", "titles": "|".join(titles), "redirects": "1"}
        return json.dumps({"key": audio_eng.cache_key(api, params), "api": api, "params": params,
                           "response": {"query": {"pages": pages}}}) + "\n"

    def page(title, text):
        return {"title": title, "revisions": [{"slots": {"main": {"content": text}}}]}

    path = tmp_path / "cache.jsonl"
    path.write_text(line(["中山", "佛山"], [page("中山", "old"), page("佛山", "==Chinese==")])
                    + line(["中山", "珠海"], [page("中山", "==Chinese== new"), page("珠海", "==Chinese==")]),
                    encoding="utf-8")
    cache = audio_eng.Cache(path, old=None, offline=True)
    assert audio.entry_wikitext(cache, ["佛山", "中山"]) == {"佛山": "==Chinese==", "中山": "==Chinese== new"}
    with pytest.raises(LookupError):
        audio.entry_wikitext(cache, ["中山", "惠州"])                     # no answer holds 惠州: it is asked


def test_the_english_wiktionary_measurement_reads_the_table_and_folder_named(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr(audio, "measure_enwiktionary", lambda **kw: seen.update(kw) or {})
    assert audio.main(["--measure-enwiktionary", "--offline", "--table", str(tmp_path / "t.tsv"),
                       "--candidates", str(tmp_path)]) == 0
    assert (seen["table"], seen["out_dir"], seen["offline"], seen["codes"]) == (tmp_path / "t.tsv", tmp_path, True, None)


# --- codes narrow a run; a trial never writes the measurement on record ------------------------------------------


def _entities(tmp_path, *codes):
    path = tmp_path / "entities.tsv"
    path.write_text("code\tstatus\n" + "".join(f"{c}\tlive\n" for c in codes) + "OLD\tdefunct\n", encoding="utf-8-sig")
    return path


def test_every_word_that_is_no_live_cards_code_is_refused_at_once(tmp_path):
    entities = _entities(tmp_path, "FIN", "NOR")
    assert audio.narrowed([], entities) is None and audio.narrowed(None, entities) is None
    assert audio.narrowed(["NOR", "FIN", "NOR"], entities) == frozenset({"FIN", "NOR"})
    with pytest.raises(SystemExit) as refusal:
        audio.narrowed(["FIN", "XX-1", "OLD", "fin"], entities)
    assert "XX-1, OLD, fin" in str(refusal.value)


def test_a_narrowed_selection_leaves_every_other_cards_row_as_it_stands():
    person = {**audio.row_for(cand(code="SWE", spelling="Sverige", file="x.ogg"), 1), "file": "-",
              "#why": "placeAudio: none says the name; ruled 2026-11-01 by Jens Nordmark (@nordmarj)"}
    old_nor = audio.row_for(cand(code="NOR", spelling="Norge", file="old.ogg"), 1)
    existing = {("NOR", "placeOri", 1): old_nor, ("SWE", "placeOri", 1): person}
    chosen, _, counted = audio.choose([cand(), cand(code="NOR", spelling="Norge", file="new.ogg"),
                                       cand(code="DNK", spelling="Danmark", file="Da-Danmark.ogg"),
                                       cand(code="SWE", spelling="Sverige", file="Sv-Sverige.ogg")])
    rows, tally = audio.merge(existing, chosen, counted, frozenset({"FIN", "SWE"}))
    assert rows[("NOR", "placeOri", 1)] == old_nor                 # the choice would have changed it
    assert ("DNK", "placeOri", 1) not in rows                      # and added this one
    assert rows[("FIN", "placeOri", 1)]["file"] == "Fi-Suomi.ogg" and tally["added"] == 1
    assert rows[("SWE", "placeOri", 1)] == person                  # a person's row of a narrowed card still stands
    assert tally[audio.OTHER_CARD] == 1 and tally["dropped"] == 0
    whole, _ = audio.merge(existing, chosen, counted)
    assert whole[("NOR", "placeOri", 1)]["file"] == "new.ogg" and ("DNK", "placeOri", 1) in whole
    assert audio.of_cards(whole, frozenset({"DNK"})) == {("DNK", "placeOri", 1): whole[("DNK", "placeOri", 1)]}
    assert audio.of_cards(whole, None) is whole


def _selection(tmp_path, monkeypatch):
    """A deck of two cards, a measurement on record, the table the build reads, and a scratch measurement."""
    halves = [half("FIN", "placeOri", 1, "Suomi", "", ("Finnish",), (("fi", "Finnish"),)),
              half("NOR", "placeOri", 1, "Norge", "", ("Norwegian",), (("no", "Norwegian"),))]
    monkeypatch.setattr(audio, "native_halves", lambda: halves)
    monkeypatch.setattr(audio, "half_languages", lambda hs: {(h.code, h.field, h.half): h.languages for h in hs})
    monkeypatch.setattr(audio, "recoded_codes", lambda: {})
    entities = _entities(tmp_path, "FIN", "NOR")
    whole = audio.narrowed
    monkeypatch.setattr(audio, "narrowed", lambda words: whole(words, entities))
    record = tmp_path / "record"
    record.mkdir()
    (record / audio.CANDIDATES).write_bytes(b"the measurement on record\r\n")
    (record / "summary.json").write_bytes(b"{}\n")
    monkeypatch.setattr(audio, "MEASUREMENT_DIR", record)
    live = tmp_path / "live.tsv"
    monkeypatch.setattr(audio, "TABLE", live)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    (scratch / audio.CANDIDATES).write_text(_measured(
        ("FIN", "placeOri", "1", "Suomi", "Finnish", "commons-title", "Fi-Suomi.ogg", "CC0", "A", "1.0", "yes",
         "exact", "spelling-only"),
        ("NOR", "placeOri", "1", "Norge", "Norwegian", "commons-title", "No-Norge.ogg", "CC0", "A", "1.0", "yes",
         "exact", "spelling-only")), encoding="utf-8")
    (scratch / "summary.json").write_bytes(b'{"scratch": true}\n')
    return record, live, scratch


def _bytes(folder):
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir())}


def test_a_trial_apply_never_writes_the_measurement_on_record(tmp_path, monkeypatch, capsys):
    record, live, scratch = _selection(tmp_path, monkeypatch)
    before = _bytes(record)
    trial = tmp_path / "trial.tsv"
    assert audio.main(["--select", "--apply", "--table", str(trial), "--candidates", str(scratch)]) == 0
    assert _bytes(record) == before and not live.exists()
    assert sorted(audio.load(trial)) == [("FIN", "placeOri", 1), ("NOR", "placeOri", 1)]
    assert "is not copied into" in capsys.readouterr().out


def test_a_narrowed_apply_writes_only_its_cards_and_leaves_the_measurement_on_record(tmp_path, monkeypatch, capsys):
    record, live, scratch = _selection(tmp_path, monkeypatch)
    before = _bytes(record)
    assert audio.main(["--select", "--apply", "--candidates", str(scratch), "FIN"]) == 0
    assert _bytes(record) == before
    assert sorted(audio.load(live)) == [("FIN", "placeOri", 1)]
    out = capsys.readouterr().out
    assert "narrowed to 1 cards" in out and "FIN placeOri half 1: no row -> Fi-Suomi.ogg" in out


def test_a_whole_selection_into_the_builds_table_still_puts_its_measurement_on_record(tmp_path, monkeypatch):
    record, live, scratch = _selection(tmp_path, monkeypatch)
    assert audio.main(["--select", "--apply", "--candidates", str(scratch)]) == 0
    assert (record / audio.CANDIDATES).read_bytes() == (scratch / audio.CANDIDATES).read_bytes()
    assert (record / "summary.json").read_bytes() == b'{"scratch": true}\n'
    assert sorted(audio.load(live)) == [("FIN", "placeOri", 1), ("NOR", "placeOri", 1)]


def test_a_narrowed_fetch_asks_only_for_its_cards_files(tmp_path, monkeypatch):
    record, live, scratch = _selection(tmp_path, monkeypatch)
    assert audio.main(["--select", "--apply", "--candidates", str(scratch)]) == 0
    seen = []
    monkeypatch.setattr(audio, "fetch", lambda rows, directory, apply=False: seen.append(sorted(rows)) or {})
    assert audio.main(["--fetch", "--dir", str(tmp_path / "files"), "NOR"]) == 0
    assert audio.main(["--fetch", "--dir", str(tmp_path / "files")]) == 0
    assert seen == [[("NOR", "placeOri", 1)], [("FIN", "placeOri", 1), ("NOR", "placeOri", 1)]]


# --- the base measurement for given cards -------------------------------------------------------------------------


class _Answer:
    def __init__(self, data):
        self.data, self.headers = data, {}

    def json(self):
        return self.data


class _Commons:
    """Commons' API as the base measurement asks it: `allimages` by prefix and `videoinfo` by title."""

    def __init__(self, files=None, listings=None):
        self.files, self.listings, self.asked, self.requests = files or {}, listings or {}, [], 0

    def get(self, url, params=None):
        assert url == audio.API
        self.requests += 1
        self.asked.append(dict(params))
        if params.get("list") == "allimages":
            return _Answer({"query": {"allimages": [{"title": "File:" + t}
                                                    for t in self.listings.get(params["aiprefix"], [])]}})
        pages = []
        for title in params["titles"].split("|"):
            facts = self.files.get(title.removeprefix("File:"))
            if facts is None:
                pages.append({"title": title, "missing": True})
            else:
                pages.append({"title": title, "videoinfo": [{
                    "duration": 1.25, "derivatives": [{"transcodekey": "mp3"}],
                    "extmetadata": {"LicenseShortName": {"value": "CC0"}, "Artist": {"value": facts}}}]})
        return _Answer({"query": {"pages": pages}})


def _base_cache(tmp_path, commons, offline=False):
    from src import audio_eng

    return audio_eng.Cache(path=tmp_path / "cache.jsonl", old=None, offline=offline, http=commons,
                           log=lambda *a: None)


def _spanish(code="ES-SE", field="placeOri", spelling="Provincia de Sevilla", short="Sevilla"):
    return half(code, field, 1, spelling, short, ("Spanish",), (("es", "Spanish"),))


def test_a_lingua_libre_title_joins_on_the_exact_spelling_in_its_own_language():
    halves = [_spanish(), _spanish(field="capitalOri", spelling="Sevilla", short=""),
              half("ES-GI", "capitalOri", 1, "Girona", "", ("Catalan",), (("ca", "Catalan"),))]
    listed = {"LL-Q1321 (spa)-": ["LL-Q1321 (spa)-Ana-Sevilla.wav", "LL-Q1321 (spa)-Ana-sevilla.wav",
                                  "LL-Q1321 (spa)-Jean-Luc-Nueva-Sevilla.wav", "LL-Q1321 (spa)-Ana-Girona.wav"],
              "LL-Q7026 (cat)-": ["LL-Q7026 (cat)-Pau (Marta)-Girona.wav"]}
    got = audio.lingua_libre_candidates(halves, listed)
    assert sorted((r["code"], r["field"], r["match"], r["language"], r["file"], r["_speaker"]) for r in got) == [
        ("ES-GI", "capitalOri", "exact", "Catalan", "LL-Q7026 (cat)-Pau (Marta)-Girona.wav", "Pau (Marta)"),
        ("ES-SE", "capitalOri", "exact", "Spanish", "LL-Q1321 (spa)-Ana-Sevilla.wav", "Ana"),
        ("ES-SE", "capitalOri", "exact", "Spanish", "LL-Q1321 (spa)-Jean-Luc-Nueva-Sevilla.wav", "Jean-Luc-Nueva"),
        ("ES-SE", "placeOri", "less-type-word", "Spanish", "LL-Q1321 (spa)-Ana-Sevilla.wav", "Ana"),
        ("ES-SE", "placeOri", "less-type-word", "Spanish", "LL-Q1321 (spa)-Jean-Luc-Nueva-Sevilla.wav",
         "Jean-Luc-Nueva")]                 # a Spanish `Girona` is no recording of the Catalan half; case is spelling
    assert audio.prefixes_for("es") == ["LL-Q1321 (spa)-"]
    assert audio.prefixes_for("ca") == ["LL-Q7026 (cat)-", "LL-Q32641-"]
    assert audio.prefixes_for("eu") == ["LL-Q8752 (eus)-"] and audio.prefixes_for("xx") == []


def _french(code="CI-R06", field="capitalOri", spelling="Toumodi", short=""):
    return half(code, field, 1, spelling, short, ("French",), (("fr", "French"),))


def test_a_french_title_joins_whatever_its_case_and_no_other_languages_does():
    halves = [_french(), _french("CI-R33", spelling="Séguéla"), _french("CI-R06", "placeOri", "Région du Bélier", "Bélier"),
              _spanish(field="capitalOri", spelling="Sevilla", short=""),
              half("BE-X", "placeOri", 1, "Tournai", "", ("French", "Dutch"), (("fr", "French"), ("nl", "Dutch")))]
    listed = {"LL-Q150 (fra)-": ["LL-Q150 (fra)-Oueta-toumodi.wav", "LL-Q150 (fra)-Ana-Toumodi.wav",
                                 "LL-Q150 (fra)-Kemso0504-séguéla.wav", "LL-Q150 (fra)-Kemso0504-seguela.wav",
                                 "LL-Q150 (fra)-Lepticed7-bélier.wav", "LL-Q150 (fra)-Ana-sevilla.wav",
                                 "LL-Q150 (fra)-Ana-tournai.wav", "LL-Q150 (fra)-Ana-toumodien.wav"],
              "LL-Q1321 (spa)-": ["LL-Q1321 (spa)-Ana-sevilla.wav"],
              "LL-Q7411 (nld)-": ["LL-Q7411 (nld)-Ana-tournai.wav"]}
    got = audio.lingua_libre_candidates(halves, listed)
    assert sorted((r["code"], r["field"], r["spelling"], r["match"], r["language"], r["file"], r["_speaker"])
                  for r in got) == [
        ("BE-X", "placeOri", "Tournai", "exact", "French", "LL-Q150 (fra)-Ana-tournai.wav", "Ana"),
        ("CI-R06", "capitalOri", "Toumodi", "exact", "French", "LL-Q150 (fra)-Ana-Toumodi.wav", "Ana"),
        ("CI-R06", "capitalOri", "Toumodi", "exact", "French", "LL-Q150 (fra)-Oueta-toumodi.wav", "Oueta"),
        ("CI-R06", "placeOri", "Bélier", "less-type-word", "French", "LL-Q150 (fra)-Lepticed7-bélier.wav", "Lepticed7"),
        ("CI-R33", "capitalOri", "Séguéla", "exact", "French", "LL-Q150 (fra)-Kemso0504-séguéla.wav", "Kemso0504")]
    # the row carries the card's spelling, whatever the title's case, so the build still finds it the half's own
    series = audio.series_candidates([_french("CD-KS", spelling="Kisangani")],
                                     {"FR-BE-BW--": ["FR-BE-BW--kisangani.ogg"]})
    assert [(r["spelling"], r["file"]) for r in series] == [("Kisangani", "FR-BE-BW--kisangani.ogg")]


def test_a_french_title_in_another_case_ranks_behind_one_spelled_as_the_card_is():
    def french(**kw):
        return cand(code="CI-R06", field="capitalOri", spelling="Toumodi", language="French", **kw)

    key = ("CI-R06", "capitalOri", 1)
    lower = french(file="LL-Q150 (fra)-Ana-toumodi.wav", sources=("lingua-libre",))
    assert lower.other_case() and "in another case (the rule of 2026-12-19" in audio.why_for(lower, 1)
    assert not audio.by_person({"#why": audio.why_for(lower, 1)})             # the rule's choice, not a person's
    # a later filename, and even a lower source, spelled as the card is comes first
    for other in (french(file="LL-Q150 (fra)-Zoé-Toumodi.wav", sources=("lingua-libre",)),
                  french(file="Fr-Toumodi.ogg", sources=("commons-title",))):
        assert not other.other_case() and "another case" not in audio.why_for(other, 1)
        assert audio.choose([lower, other])[0][key] is other
    # the speaker's name does not stand in for the spelling, and a title that names neither case is not judged
    assert audio.other_case("LL-Q150 (fra)-Manuel-man.wav", "Man")
    assert not audio.other_case("Fr-Normandie (région).ogg", "Normandie")
    # another language's case is spelling: such a file keeps its place
    spanish = cand(file="LL-Q1321 (spa)-Ana-sevilla.wav", spelling="Sevilla", language="Spanish")
    assert not spanish.other_case()


def test_a_varietys_own_series_joins_a_half_in_that_variety_only():
    valencian = half("ES-V", "capitalOri", 1, "València", "", ("Valencian",), (("ca", "Valencian"),))
    catalan = half("ES-L", "capitalOri", 1, "Lleida", "", ("Catalan",), (("ca", "Catalan"),))
    listed = {"LL-Q32641-": ["LL-Q32641-Pep-València.wav", "LL-Q32641-Pep-Lleida.wav"],
              "LL-Q7026 (cat)-": ["LL-Q7026 (cat)-Pau-València.wav", "LL-Q7026 (cat)-Pau-Lleida.wav"]}
    got = audio.lingua_libre_candidates([valencian, catalan], listed)
    assert sorted((r["code"], r["language"], r["file"], r["_speaker"]) for r in got) == [
        ("ES-L", "Catalan", "LL-Q7026 (cat)-Pau-Lleida.wav", "Pau"),
        ("ES-V", "Valencian", "LL-Q32641-Pep-València.wav", "Pep"),
        ("ES-V", "Valencian", "LL-Q7026 (cat)-Pau-València.wav", "Pau")]


def test_the_title_probe_asks_each_form_under_each_of_the_halfs_languages():
    lugo = half("ES-LU", "placeOri", 1, "Provincia de Lugo", "Lugo", ("Galician", "Spanish"),
                (("gl", "Galician"), ("es", "Spanish")))
    titles = {(r["file"], r["language"], r["match"]) for r in audio.title_candidates([lugo])}
    assert ("Gl-Lugo.ogg", "Galician", "less-type-word") in titles
    assert ("Es-Provincia de Lugo.wav", "Spanish", "exact") in titles
    assert len(titles) == 2 * 2 * len(audio.PROBE_EXTENSIONS)
    assert audio.title_candidates([half("XX", "placeOri", 1, "A [b]", "", ("Spanish",), (("es", "Spanish"),))]) == []


def _item(**kw):
    return {"item": "Q1", "codes": [{"code": "ES-SE", "role": "region"}], "audio": [], "native_names": [],
            "lexemes": [], **kw}


def test_wikidata_ties_a_recording_by_its_statements_language_and_a_name_by_its_spelling():
    halves = [_spanish(), _spanish(field="capitalOri", spelling="Sevilla", short="")]
    records = [
        _item(audio=[{"file": "Es-Provincia de Sevilla.ogg", "lang": "es", "lang_label": "Spanish"},
                     {"file": "It-Siviglia.ogg", "lang": "it", "lang_label": "Italian"},
                     {"file": "Sevilla-GT.wav", "lang": "", "lang_label": ""},
                     {"file": "Fr-Séville.ogg", "lang": "es", "lang_label": "Spanish"}],
              native_names=[{"value": "Sevilla", "lang": "es", "prop": "P1705", "qualifiers": {"P443": ["a.ogg"]}},
                            {"value": "Hispalis", "lang": "es", "prop": "P1448", "qualifiers": {"P443": ["b.ogg"]}}]),
        _item(item="Q2", codes=[{"code": "ES-SE", "role": "capital"},
                                {"code": "ES-AN", "role": "capital", "end": "1900"}],
              lexemes=[{"language": "es", "language_label": "Spanish", "forms": [
                  {"representations": {"es": "Sevilla"}, "audio": [{"file": "c.wav", "lang": "es"}]},
                  {"representations": {"es": "sevillas"}, "audio": [{"file": "d.wav", "lang": "es"}]}]}])]
    rows, notes = audio.wikidata_candidates(halves, records)
    assert sorted((r["field"], r["source"], r["file"], r["spelling"], r["match"], r["tie"]) for r in rows) == [
        ("capitalOri", "wikidata-lexeme", "C.wav", "Sevilla", "exact", "tied"),
        ("placeOri", "wikidata-P443-P1705", "A.ogg", "Sevilla", "less-type-word", "tied"),
        ("placeOri", "wikidata-P443-item", "Es-Provincia de Sevilla.ogg", "Provincia de Sevilla", "exact", "tied"),
        ("placeOri", "wikidata-P443-item", "Fr-Séville.ogg", "Provincia de Sevilla", "exact", "tied")]
    assert len(notes) == 4
    assert any("Sevilla-GT.wav has no language on its statement" in n for n in notes)
    assert any("Fr-Séville.ogg is stated as Spanish, its title names 'fr'" in n for n in notes)
    assert any("b.ogg says 'Hispalis'" in n for n in notes) and any("d.wav says ['sevillas']" in n for n in notes)


class _Wikidata:
    """Wikidata's API as `wbgetentities` answers it, from a dict of entities."""

    def __init__(self, entities):
        self.entities, self.asked = entities, []

    def get(self, api, params):
        assert api == "https://www.wikidata.org/w/api.php" and params["action"] == "wbgetentities"
        self.asked.append((params["ids"], params["props"]))
        return {"entities": {i: self.entities[i] for i in params["ids"].split("|") if i in self.entities}}


def _string(value):
    return {"snaktype": "value", "datavalue": {"value": value}}


def test_a_card_the_mirror_lacks_is_read_through_wikidatas_api(tmp_path):
    report = tmp_path / "wikidata.json"
    report.write_text(json.dumps({"records": [{"code": "ES-SE", "item": ["Q10"]}, {"code": "ES-ZZ", "item": []}]}),
                      encoding="utf-8")
    spanish = {"P407": [_string({"id": "Q1321"})]}
    wikidata = _Wikidata({
        "Q10": {"claims": {
            "P36": [{"mainsnak": _string({"id": "Q20"}), "rank": "normal"},
                    {"mainsnak": _string({"id": "Q21"}), "rank": "normal", "qualifiers": {"P582": [_string("1833")]}},
                    {"mainsnak": _string({"id": "Q22"}), "rank": "deprecated"}],
            "P443": [{"mainsnak": _string("Es-Provincia de Sevilla.ogg"), "rank": "normal", "qualifiers": spanish},
                     {"mainsnak": _string("Withdrawn.ogg"), "rank": "deprecated", "qualifiers": spanish}],
            "P1705": [{"mainsnak": _string({"text": "Sevilla", "language": "es"}), "rank": "normal",
                       "qualifiers": {"P443": [_string("a.ogg")]}},
                      {"mainsnak": _string({"text": "Sevilla", "language": "es"}), "rank": "normal"}]}},
        "Q20": {"claims": {"P443": [{"mainsnak": _string("Sevilla-GT.wav"), "rank": "normal"}]}},
        "Q1321": {"labels": {"en": {"value": "Spanish"}}, "claims": {"P218": [{"mainsnak": _string("es")}]}}})
    records, notes = audio.wikidata_records(["ES-SE", "ES-ZZ", "ES-YY"], wikidata, report)
    assert notes == ["ES-ZZ: no item in wikidata.json, so no tied recording is read",
                     "ES-YY: no item in wikidata.json, so no tied recording is read"]
    assert wikidata.asked == [("Q10", "claims"), ("Q20", "claims"), ("Q1321", "labels|claims")]
    region, capital = records
    assert region["codes"] == [{"code": "ES-SE", "role": "region"}] and region["lexemes"] == []
    assert [(a["file"], a["lang"], a["lang_label"]) for a in region["audio"]] == [
        ("Es-Provincia de Sevilla.ogg", "es", "Spanish")]
    assert [(n["value"], n["lang"], n["prop"], n["qualifiers"]) for n in region["native_names"]] == [
        ("Sevilla", "es", "P1705", {"P443": ["a.ogg"]})]
    assert capital["item"] == "Q20" and capital["codes"] == [{"code": "ES-SE", "role": "capital", "via": "Q10"}]
    rows, listed = audio.wikidata_candidates(
        [_spanish(), _spanish(field="capitalOri", spelling="Sevilla", short="")], records)
    assert sorted((r["field"], r["source"], r["file"]) for r in rows) == [
        ("placeOri", "wikidata-P443-P1705", "A.ogg"), ("placeOri", "wikidata-P443-item", "Es-Provincia de Sevilla.ogg")]
    assert len(listed) == 1 and "Sevilla-GT.wav has no language on its statement" in listed[0]


def test_a_listing_is_read_while_it_is_fresh_and_made_again_when_it_is_old(tmp_path):
    import datetime

    prefix = "LL-Q1321 (spa)-"
    commons = _Commons(listings={prefix: ["LL-Q1321 (spa)-Ana-Sevilla.wav", "LL-Q1321 (spa)-Ana-Soria.wav"]})
    cache = _base_cache(tmp_path, commons)
    store = tmp_path / "listings"
    store.mkdir()
    stored = store / "LL_Q1321_spa.json"
    stored.write_text(json.dumps({"prefix": prefix, "listed": "2026-11-01", "titles": ["old.wav"]}), encoding="utf-8")
    day = datetime.date(2026, 12, 10)
    assert audio.listing(prefix, cache, store, 60, False, day) == (["old.wav"], "2026-11-01")
    assert commons.requests == 0                                      # 39 days old, within 60
    assert audio.listing(prefix, cache, store, 30, True, day) == (["old.wav"], "2026-11-01")     # offline: as it is
    titles, listed = audio.listing(prefix, cache, store, 30, False, day)
    assert (len(titles), listed, commons.requests) == (2, "2026-12-10", 1)
    assert json.loads(stored.read_text(encoding="utf-8"))["listed"] == "2026-12-10"
    assert audio.listing("LL-Q8752 (eus)-", cache, store, 30, True, day) == (None, "")       # none on disk, offline


def test_the_base_rows_replace_only_their_cards_base_rows(tmp_path):
    path = tmp_path / audio.CANDIDATES
    other = "FIN\tplaceOri\t1\tSuomi\tFinnish\tlingua-libre\tLL-Q1412 (fin)-X-Suomi.wav\tCC0\tX\t1.0\tyes\texact\tspelling-only"
    kept = "ES-SE\tplaceOri\t1\tSevilla\tSpanish\twiktionary-enwiktionary\tEs-Sevilla.ogg\tCC0\tY\t1.0\tyes\tless-type-word\tspelling-only"
    path.write_bytes(("\n".join([
        _COLS, other + "\r",
        "ES-SE\tplaceOri\t1\tProvincia de Sevilla\tSpanish\t\t\t\t\t\t\t\t",
        "ES-SE\tcapitalOri\t1\tSevilla\tSpanish\tcommons-title+lingua-libre\tOld.ogg\tCC0\tZ\t1.0\tyes\texact\tspelling-only",
        kept]) + "\n").encode("utf-8"))
    audio.write_base(path, frozenset({"ES-SE"}), [{"code": "ES-SE", "field": "capitalOri", "half": "1",
                                                   "spelling": "Sevilla", "language": "Spanish"}])
    assert path.read_bytes() == ("\n".join([_COLS, other + "\r", kept, "ES-SE\tcapitalOri\t1\tSevilla\tSpanish"
                                            + "\t" * 8]) + "\n").encode("utf-8")


def test_the_base_measurement_writes_the_cards_rows_in_the_measurements_shape(tmp_path):
    import datetime

    prefix = "LL-Q1321 (spa)-"
    commons = _Commons(files={"LL-Q1321 (spa)-Ana-Sevilla.wav": "Speaker: Ana Recorder: Ana",
                              "LL-Q1321 (spa)-Jean-Luc-Nueva-Sevilla.wav": "Speaker: Jean-Luc Recorder: Jean-Luc",
                              "Es-Sevilla.ogg": "B", "Es-Provincia de Sevilla.ogg": "C"})
    store = tmp_path / "listings"
    store.mkdir()
    (store / "LL_Q1321_spa.json").write_text(json.dumps({"prefix": prefix, "listed": "2026-12-01", "titles": [
        "LL-Q1321 (spa)-Ana-Sevilla.wav", "LL-Q1321 (spa)-Jean-Luc-Nueva-Sevilla.wav"]}), encoding="utf-8")
    items = tmp_path / "items.jsonl"
    items.write_text(json.dumps(_item(audio=[{"file": "Es-Provincia de Sevilla.ogg", "lang": "es"},
                                             {"file": "Gone.ogg", "lang": "es"}])) + "\n", encoding="utf-8")
    out = tmp_path / "measurement"
    out.mkdir()
    (out / audio.CANDIDATES).write_text(_measured(("FIN", "placeOri", "1", "Suomi", "Finnish") + ("",) * 8),
                                        encoding="utf-8")
    halves = [_spanish(), _spanish(field="capitalOri", spelling="Sevilla", short=""),
              _spanish(code="ES-SO", spelling="Provincia de Soria", short="Soria"),
              half("FIN", "placeOri", 1, "Suomi", "", ("Finnish",), (("fi", "Finnish"),))]
    report = tmp_path / "wikidata.json"
    report.write_text(json.dumps({"records": [{"code": "ES-SE", "item": ["Q1"]}]}), encoding="utf-8")
    said = []
    tally = audio.measure_base(frozenset({"ES-SE", "ES-SO"}), out_dir=out, cache=_base_cache(tmp_path, commons),
                               items=items, listings=store, today=datetime.date(2026, 12, 10), halves=halves,
                               log=said.append, report=report)
    rows = audio._read_tsv(out / audio.CANDIDATES)
    assert [(r["code"], r["field"], r["match"], r["source"], r["file"], r["tie"]) for r in rows] == [
        ("FIN", "placeOri", "", "", "", ""),
        ("ES-SE", "capitalOri", "exact", "commons-title", "Es-Sevilla.ogg", "spelling-only"),
        ("ES-SE", "capitalOri", "exact", "lingua-libre", "LL-Q1321 (spa)-Ana-Sevilla.wav", "spelling-only"),
        ("ES-SE", "placeOri", "exact", "commons-title+wikidata-P443-item", "Es-Provincia de Sevilla.ogg", "tied"),
        ("ES-SE", "placeOri", "less-type-word", "commons-title", "Es-Sevilla.ogg", "spelling-only"),
        ("ES-SE", "placeOri", "less-type-word", "lingua-libre", "LL-Q1321 (spa)-Ana-Sevilla.wav", "spelling-only"),
        ("ES-SO", "placeOri", "", "", "", "")]                    # a half with nothing still has its row
    assert rows[1]["duration"] == "1.25" and rows[1]["mp3_transcode"] == "yes" and rows[1]["licence"] == "CC0"
    assert tally["lingua-libre: the title's speaker is not the file's, dropped"] == 2
    assert tally["wikidata: missing on Commons, dropped"] == 1 and tally["halves with a candidate"] == 2
    assert tally["cards not in the Wikidata pronunciation mirror, asked of Wikidata's API"] == 1          # ES-SO
    assert any("listed 2026-12-01, 9 days old" in line for line in said)
    assert any("ES-SO: no item in wikidata.json" in line for line in said)
    assert not any(a.get("list") == "allimages" for a in commons.asked)          # the listing on disk was fresh
    # every candidate the selection reads back is one the measurement's reader understands
    found = audio.read_candidates(out)
    assert {c.code for c in found} == {"ES-SE"} and sum(c.tied for c in found) == 1


def test_an_item_the_mirror_holds_for_another_card_lends_its_lexemes(tmp_path):
    import datetime

    class Web(_Commons):
        def get(self, url, params=None):
            if url != "https://www.wikidata.org/w/api.php":
                return super().get(url, params)
            entities = {"Q10": {"claims": {"P36": [{"mainsnak": _string({"id": "Q20"}), "rank": "normal"}]}},
                        "Q20": {"claims": {}}}
            return _Answer({"entities": {i: entities[i] for i in params["ids"].split("|")}})

    file = "LL-Q1321 (spa)-Ana-Sevilla.wav"
    web = Web(files={file: "Speaker: Ana Recorder: Ana"})
    items = tmp_path / "items.jsonl"
    items.write_text(json.dumps(_item(item="Q20", codes=[{"code": "ES-AN", "role": "capital"}], lexemes=[
        {"language": "es", "language_label": "Spanish",
         "forms": [{"representations": {"es": "Sevilla"}, "audio": [{"file": file, "lang": "es"}]}]}])) + "\n",
        encoding="utf-8")
    report = tmp_path / "wikidata.json"
    report.write_text(json.dumps({"records": [{"code": "ES-SE", "item": ["Q10"]}]}), encoding="utf-8")
    store = tmp_path / "listings"
    store.mkdir()
    (store / "LL_Q1321_spa.json").write_text(json.dumps({"prefix": "LL-Q1321 (spa)-", "listed": "2026-12-01",
                                                         "titles": [file]}), encoding="utf-8")
    out = tmp_path / "measurement"
    tally = audio.measure_base(frozenset({"ES-SE"}), out_dir=out, cache=_base_cache(tmp_path, web), items=items,
                               listings=store, today=datetime.date(2026, 12, 10), log=lambda *a: None, report=report,
                               halves=[_spanish(field="capitalOri", spelling="Sevilla", short="")])
    [row] = audio._read_tsv(out / audio.CANDIDATES)
    assert (row["file"], row["source"], row["tie"]) == (file, "lingua-libre+wikidata-lexeme", "tied")
    assert tally["items whose lexemes the mirror lent"] == 1


def test_a_narrowed_measurement_keeps_every_other_cards_rows(tmp_path, monkeypatch):
    leiria = half(code="PT-10", field="capitalOri", spelling="Leiria", short="")
    monkeypatch.setattr(audio, "native_halves", lambda: [leiria, _spanish()])
    monkeypatch.setattr(audio, "_open_wiktionaries", lambda cache: set())
    cols = audio.MEASURE_COLUMNS
    other = ("ES-SE", "placeOri", "1", "Sevilla", "Spanish", "commons-title-series", "Es-mx-Sevilla.ogg", "CC0", "A",
             "1.0", "yes", "less-type-word", "spelling-only")
    stale = ("PT-10", "capitalOri", "1", "Leiria", "Portuguese", "commons-title-series", "Pt-br-Leiria.ogg", "CC0",
             "A", "1.0", "yes", "exact", "spelling-only")
    out = tmp_path / "measurement"
    out.mkdir()
    (out / audio.MORE_CANDIDATES).write_text(_measured(other, stale), encoding="utf-8-sig")
    untagged = tmp_path / "untagged.tsv"
    untagged.write_text("\t".join(audio.UNTAGGED_COLUMNS) + "\nES-SE\tplaceOri\t1\tSevilla\tSpanish\tSevilla.ogg\n",
                        encoding="utf-8-sig")
    commons = _Commons(files={"Pt-pt Leiria FF.ogg": "B"}, listings={"Pt-pt ": ["Pt-pt Leiria FF.ogg"]})
    tally = audio.measure_more(out_dir=out, untagged_path=untagged, log=lambda *a: None,
                               codes=frozenset({"PT-10"}), cache=_base_cache(tmp_path, commons))
    rows = audio._read_tsv(out / audio.MORE_CANDIDATES)
    assert [tuple(r[c] for c in cols) for r in rows if r["code"] == "ES-SE"] == [other]
    assert [(r["code"], r["file"]) for r in rows if r["code"] == "PT-10"] == [("PT-10", "Pt-pt Leiria FF.ogg")]
    assert tally["candidate rows"] == 1
    assert [r["file"] for r in audio._read_tsv(untagged)] == ["Sevilla.ogg"]


def test_the_measurement_lists_the_named_language_series_by_its_prefix(tmp_path, monkeypatch):
    burgos = _spanish(code="ES-BU", spelling="Provincia de Burgos", short="Burgos")
    coruna = _spanish(code="ES-C", field="capitalOri", spelling="La Coruña", short="")
    monkeypatch.setattr(audio, "native_halves", lambda: [burgos, coruna])
    monkeypatch.setattr(audio, "_open_wiktionaries", lambda cache: set())
    titles = ["Pronunciation of Burgos in Spanish.ogg", "Pronunciation of A Coruña in Spanish.ogg"]
    commons = _Commons(files={t: "N" for t in titles}, listings={audio.NAMED_PREFIX: titles})
    out = tmp_path / "measurement"
    audio.measure_more(out_dir=out, untagged_path=tmp_path / "untagged.tsv", log=lambda *a: None,
                       cache=_base_cache(tmp_path, commons))
    assert audio.NAMED_PREFIX in [a.get("aiprefix") for a in commons.asked]
    [row] = audio._read_tsv(out / audio.MORE_CANDIDATES)
    assert (row["code"], row["field"], row["spelling"], row["language"], row["source"], row["file"], row["match"],
            row["tie"]) == ("ES-BU", "placeOri", "Burgos", "Spanish", "commons-title-series",
                            "Pronunciation of Burgos in Spanish.ogg", "less-type-word", "spelling-only")


def test_catalan_and_galician_type_words_with_their_articles_are_ones_the_card_keeps():
    from src import wiktionary

    assert wiktionary.less_type_word("Província d'Alacant") == ("Alacant", "Província d'")
    assert wiktionary.less_type_word("Provincia da Coruña") == ("Coruña", "Provincia da ")
    assert wiktionary.less_type_word("Provincia de La Coruña") == ("La Coruña", "Provincia de ")
    assert wiktionary.less_type_word("Província de Girona") == ("Girona", "Província de ")


# --- the second level of Italy, Bangladesh and Morocco (ruled 2026-12-15) --------------------------------------


def test_the_second_levels_type_words_are_ones_the_card_keeps():
    from src import wiktionary

    assert wiktionary.less_type_word("Provincia di Alessandria") == ("Alessandria", "Provincia di ")
    assert wiktionary.less_type_word("Provincia dell'Aquila") == ("Aquila", "Provincia dell'")
    assert wiktionary.less_type_word("Provincia della Spezia") == ("Spezia", "Provincia della ")
    assert wiktionary.less_type_word("Provincia del Sud Sardegna") == ("Sud Sardegna", "Provincia del ")
    assert wiktionary.less_type_word("Città metropolitana di Bologna") == ("Bologna", "Città metropolitana di ")
    assert wiktionary.less_type_word("Libero consorzio comunale di Agrigento") == (
        "Agrigento", "Libero consorzio comunale di ")
    assert wiktionary.less_type_word("Provincia de Burgos") == ("Burgos", "Provincia de ")      # Spain's, as it was
    # a hill district loses both words, an ordinary one its one
    assert wiktionary.less_type_word("বান্দরবান পার্বত্য জেলা") == ("বান্দরবান", " পার্বত্য জেলা")
    assert wiktionary.less_type_word("সিলেট জেলা") == ("সিলেট", " জেলা")
    assert wiktionary.less_type_word("عمالة فاس") == ("فاس", "عمالة ")
    assert wiktionary.less_type_word("ⵜⴰⵙⴳⴰ ⵏ ⵓⵣⵉⵍⴰⵍ") == ("ⵓⵣⵉⵍⴰⵍ", "ⵜⴰⵙⴳⴰ ⵏ ")
    assert wiktionary.less_type_word("ⵜⴰⵎⵏⴱⴰⴹⵜ ⵏ ⴼⴰⵙ") == ("ⴼⴰⵙ", "ⵜⴰⵎⵏⴱⴰⴹⵜ ⵏ ")
    assert wiktionary.less_type_word("Provincia di") == ("", "")
    assert not {"Provincia di ", " জেলা", "عمالة "} & audio.ENGLISH_TYPE_WORDS


def test_lingua_libres_bengali_series_serves_bengali_halves():
    assert audio.prefixes_for("bn") == ["LL-Q9610 (ben)-"]
    assert audio.title_language("LL-Q9610 (ben)-Tahmid-সিলেট.wav") == "bn"


def test_standard_moroccan_amazigh_is_searched_in_its_own_language():
    from src import wikipedia

    assert wikipedia.wikis_for_language("Standard Moroccan Amazigh", "MAR") == ("zgh",)
    assert audio.prefixes_for("zgh") == ["LL-Q7598268 (zgh)-"]


def _amazigh(code, field, n, spelling, short=""):
    return half(code, field, n, spelling, short, ("Standard Moroccan Amazigh",), (("zgh", "Standard Moroccan Amazigh"),))


def test_the_zgh_series_says_the_tifinagh_its_title_writes():
    # ruled 2026-12-21: `Zgh <latin> <tifinagh>`, `Zgh-shi ...` and `Zgh shi ...` say the Tifinagh they write
    assert audio.zgh_series("Zgh midelt ⵎⵉⴷⵍⵜ.ogg") == (frozenset(), "ⵎⵉⴷⵍⵜ")
    assert audio.zgh_series("File:Zgh_tinrhir_ⵜⵉⵏⵖⵉⵔ.oga") == (frozenset(), "ⵜⵉⵏⵖⵉⵔ")
    assert audio.zgh_series("Zgh shi ifran ⵉⴼⵔⴰⵏ.ogg") == (frozenset({"shi"}), "ⵉⴼⵔⴰⵏ")
    assert audio.zgh_series("Zgh-shi TaTa ⵟⴰⵟⴰ.ogg") == (frozenset({"shi"}), "ⵟⴰⵟⴰ")
    assert audio.zgh_series("Zgh-shi ⴰⴷⵔⴰⵔ adrar.ogg") == (frozenset({"shi"}), "ⴰⴷⵔⴰⵔ")         # Tifinagh first
    assert audio.zgh_series("Zgh-shi-ⴰⵎⵥ-amẓ.ogg") == (frozenset({"shi"}), "ⴰⵎⵥ")
    assert audio.zgh_series("Zgh-shi tawrirt n izran ⵜⴰⵡⵔⵉⵔⵜ ⵏ ⵉⵣⵔⴰⵏ.ogg") == (frozenset({"shi"}), "ⵜⴰⵡⵔⵉⵔⵜ ⵏ ⵉⵣⵔⴰⵏ")
    assert audio.zgh_series("Zgh-shi-tmz tawrirt ⵜⴰⵡⵔⵉⵔⵜ.ogg") == (frozenset({"shi", "tmz"}), "ⵜⴰⵡⵔⵉⵔⵜ")
    assert audio.zgh_series("Zgh shi tzm afus ⴰⴼⵓⵙ.oga") == (frozenset({"shi", "tzm"}), "ⴰⴼⵓⵙ")
    # two Tifinagh words, or none: no word the tool reads
    assert audio.zgh_series("Zgh ideqqi ⵉⴷⵇⵇⵉ tzm idqi ⵉⴷⵇⵉ.oga") == (frozenset(), "")
    assert audio.zgh_series("Zgh shi abaxxu ⴰⴱⴰⵅⵅⵓ (ⴰⴱⴻⵅⵅⵓ).ogg") == (frozenset({"shi"}), "")
    assert audio.zgh_series("Zgh demnat2.ogg") == (frozenset(), "")
    for other in ("Ary j-jdida جّديدة zgh ⵊⵊⴷⵉⴷⴰ.oga", "LL-Q7598268 (zgh)-Lhoussine AIT TAYFST-ⴰⵣⵉⵍⴰⵍ.wav",
                  "Zghawa.ogg", "Shi ifran ⵉⴼⵔⴰⵏ.ogg",
                  "Zgh plake otovoye Tandjî-Rabat ⵛⴼⵛⴰⵡⵏ.jpg", "Zgh-fl asfi-pt Bijhe-gr ⴰⵙⴼⵉ.jpg"):   # pictures
        assert audio.zgh_series(other) is None, other
    # only `Zgh` alone, or with Tachelhit or `tmz` beside it, is Standard Moroccan Amazigh (both ruled 2026-12-21)
    assert audio.ZGH_WITH == {"shi", "tmz"}
    assert audio.zgh_word("Zgh shi ifran ⵉⴼⵔⴰⵏ.ogg") == "ⵉⴼⵔⴰⵏ"
    assert audio.zgh_word("Zgh-shi-tmz tawrirt ⵜⴰⵡⵔⵉⵔⵜ.ogg") == "ⵜⴰⵡⵔⵉⵔⵜ"
    assert audio.zgh_word("Zgh tmz shi ayt bogemmaz ⴰⵢⵜ ⴱⵓⴳⵎⵎⴰⵣ.ogg") == "ⴰⵢⵜ ⴱⵓⴳⵎⵎⴰⵣ"
    assert audio.zgh_word("Zgh tzm izem ⵉⵣⵎ.ogg") == ""                 # any other tag still keeps a file out
    assert audio.zgh_word("Zgh-shi-tzm aydi ⴰⵢⴷⵉ.ogg") == ""
    assert audio.zgh_word("Zgh-ary aççefçaf ⴰⵚⵚⴼⵚⴰⴼ.ogg") == ""
    assert audio.title_language("Zgh midelt ⵎⵉⴷⵍⵜ.ogg") == "zgh"
    assert audio.title_language("Zgh-shi TaTa ⵟⴰⵟⴰ.ogg") == "zgh"
    assert audio.title_language("Zgh-shi-tmz tawrirt ⵜⴰⵡⵔⵉⵔⵜ.ogg") == "zgh"
    assert audio.title_language("Zgh tzm izem ⵉⵣⵎ.ogg") == ""
    assert {"Zgh ", "Zgh-"} <= set(audio.SERIES)                  # listed whole by prefix, as every series is


def test_the_zgh_series_joins_a_standard_moroccan_amazigh_half_on_its_exact_spelling():
    halves = [_amazigh("MA-MID", "placeOri", 2, "ⵜⴰⵙⴳⴰ ⵏ ⵎⵉⴷⵍⵜ", "ⵎⵉⴷⵍⵜ"), _amazigh("MA-MID", "capitalOri", 2, "ⵎⵉⴷⵍⵜ"),
              _amazigh("MA-TAT", "placeOri", 2, "ⵜⴰⵙⴳⴰ ⵏ ⵟⴰⵟⴰ", "ⵟⴰⵟⴰ"),
              _amazigh("MA-TAI", "capitalOri", 2, "ⵜⴰⵡⵔⵉⵔⵜ"),
              _amazigh("MA-AZI", "placeOri", 2, "ⵜⴰⵙⴳⴰ ⵏ ⵓⵣⵉⵍⴰⵍ", "ⵓⵣⵉⵍⴰⵍ"),
              half("MA-MID", "placeOri", 1, "إقليم ميدلت", "ميدلت", ("Arabic",), (("ar", "Arabic"),)),
              half("XX-1", "placeOri", 1, "ⵎⵉⴷⵍⵜ", "", ("Tachelhit",), (("shi", "Tachelhit"),))]
    listed = {"Zgh ": ["Zgh midelt ⵎⵉⴷⵍⵜ.ogg", "Zgh midelt.ogg", "Zgh tzm ⵓⵣⵉⵍⴰⵍ.ogg", "Zgh azilal ⴰⵣⵉⵍⴰⵍ.ogg"],
              "Zgh-": ["Zgh-shi TaTa ⵟⴰⵟⴰ.ogg", "Zgh-shi-tmz tawrirt ⵜⴰⵡⵔⵉⵔⵜ.ogg", "Zgh-shi-tzm tawrirt ⵜⴰⵡⵔⵉⵔⵜ.oga"]}
    rows = audio.series_candidates(halves, listed)
    got = {(r["code"], r["field"], r["half"], r["match"], r["spelling"], r["language"], r["file"]) for r in rows}
    assert got == {
        ("MA-MID", "placeOri", "2", "less-type-word", "ⵎⵉⴷⵍⵜ", "Standard Moroccan Amazigh", "Zgh midelt ⵎⵉⴷⵍⵜ.ogg"),
        ("MA-MID", "capitalOri", "2", "exact", "ⵎⵉⴷⵍⵜ", "Standard Moroccan Amazigh", "Zgh midelt ⵎⵉⴷⵍⵜ.ogg"),
        ("MA-TAT", "placeOri", "2", "less-type-word", "ⵟⴰⵟⴰ", "Standard Moroccan Amazigh", "Zgh-shi TaTa ⵟⴰⵟⴰ.ogg"),
        ("MA-TAI", "capitalOri", "2", "exact", "ⵜⴰⵡⵔⵉⵔⵜ", "Standard Moroccan Amazigh",
         "Zgh-shi-tmz tawrirt ⵜⴰⵡⵔⵉⵔⵜ.ogg")}
    # a Tachelhit half is not joined by the series, nor the Arabic half; a free form is not the construct state
    assert {r["source"] for r in rows} == {audio.SERIES_SOURCE} and {r["tie"] for r in rows} == {"spelling-only"}
    # the `#why` names the rule that let it count
    tata = cand(code="MA-TAT", half=2, spelling="ⵟⴰⵟⴰ", language="Standard Moroccan Amazigh", match="less-type-word",
                file="Zgh-shi TaTa ⵟⴰⵟⴰ.ogg", sources=(audio.SERIES_SOURCE,))
    assert "the rule of 2026-12-21" in audio.why_for(tata, 1) and "tagged Tachelhit as well" in audio.why_for(tata, 1)
    midelt = cand(code="MA-MID", half=2, spelling="ⵎⵉⴷⵍⵜ", language="Standard Moroccan Amazigh",
                  file="Zgh midelt ⵎⵉⴷⵍⵜ.ogg", sources=(audio.SERIES_SOURCE,))
    assert "the rule of 2026-12-21" in audio.why_for(midelt, 1) and "Tachelhit" not in audio.why_for(midelt, 1)
    tawrirt = cand(code="MA-TAI", field="capitalOri", half=2, spelling="ⵜⴰⵡⵔⵉⵔⵜ", language="Standard Moroccan Amazigh",
                   file="Zgh-shi-tmz tawrirt ⵜⴰⵡⵔⵉⵔⵜ.ogg", sources=(audio.SERIES_SOURCE,))
    assert "tagged `tmz` (Tamazight) besides counts too" in audio.why_for(tawrirt, 1)
    assert "`tmz`" not in audio.why_for(tata, 1)


def test_the_zgh_series_counts_where_a_wiktionary_entry_uses_it():
    halves = [_amazigh("MA-TIN", "capitalOri", 2, "ⵜⵉⵏⵖⵉⵔ")]
    counting, untagged = audio.enwiktionary_candidates(
        halves, {("en", "ⵜⵉⵏⵖⵉⵔ"): ["Zgh tinrhir ⵜⵉⵏⵖⵉⵔ.oga", "Zgh-shi-tzm tinrhir ⵜⵉⵏⵖⵉⵔ.ogg"]})
    assert [r["file"] for r in counting] == ["Zgh tinrhir ⵜⵉⵏⵖⵉⵔ.oga"]
    assert [r["file"] for r in untagged] == ["Zgh-shi-tzm tinrhir ⵜⵉⵏⵖⵉⵔ.ogg"]     # a tag not ruled on: a reader's


def test_the_measurement_lists_the_zgh_series_by_its_prefixes(tmp_path, monkeypatch):
    tata = _amazigh("MA-TAT", "placeOri", 2, "ⵜⴰⵙⴳⴰ ⵏ ⵟⴰⵟⴰ", "ⵟⴰⵟⴰ")
    monkeypatch.setattr(audio, "native_halves", lambda: [tata])
    monkeypatch.setattr(audio, "_open_wiktionaries", lambda cache: set())
    commons = _Commons(files={"Zgh-shi TaTa ⵟⴰⵟⴰ.ogg": "Lucyin"}, listings={"Zgh-": ["Zgh-shi TaTa ⵟⴰⵟⴰ.ogg"]})
    out = tmp_path / "measurement"
    audio.measure_more(out_dir=out, untagged_path=tmp_path / "untagged.tsv", log=lambda *a: None,
                       cache=_base_cache(tmp_path, commons))
    assert {"Zgh ", "Zgh-"} <= {a.get("aiprefix") for a in commons.asked}
    [row] = audio._read_tsv(out / audio.MORE_CANDIDATES)
    assert (row["code"], row["field"], row["half"], row["spelling"], row["language"], row["source"], row["file"],
            row["match"]) == ("MA-TAT", "placeOri", "2", "ⵟⴰⵟⴰ", "Standard Moroccan Amazigh", "commons-title-series",
                              "Zgh-shi TaTa ⵟⴰⵟⴰ.ogg", "less-type-word")


def test_a_batch_of_titles_stays_short_enough_for_commons_to_answer():
    from urllib.parse import urlencode

    tifinagh = [f"Zgh-ⵜⴰⵙⴳⴰ ⵏ ⵜⴰⵔⵓⴷⴰⵏⵜ{n}.ogg" for n in range(50)]      # 50 such were a `414 URI Too Long`
    cut = audio.batches(tifinagh, "File:")
    assert [t for b in cut for t in b] == tifinagh and len(cut) > 1
    assert all(len(urlencode({"titles": "|".join("File:" + t for t in b)})) <= audio.TITLES_BYTES for b in cut)
    # Latin titles are batched by count alone, as before
    latin = [f"It-Agrigento{n}.ogg" for n in range(120)]
    assert [len(b) for b in audio.batches(latin, "File:")] == [50, 50, 20]
    assert audio.batches([]) == []


def test_the_title_probe_asks_commons_in_batches_it_answers(tmp_path):
    from urllib.parse import urlencode

    from src import audio_eng

    tifinagh = [f"Zgh-ⵜⴰⵙⴳⴰ ⵏ ⵜⴰⵔⵓⴷⴰⵏⵜ{n}.ogg" for n in range(50)]     # one batch by count alone
    commons = _Commons(files={tifinagh[0]: "A"})
    infos = audio_eng.videoinfo(_base_cache(tmp_path, commons), tifinagh, log=lambda *a: None)
    assert set(infos) == set(tifinagh) and not infos[tifinagh[0]]["missing"]
    assert commons.requests >= 2
    assert all(len(urlencode({"titles": a["titles"]})) <= audio.TITLES_BYTES for a in commons.asked)


def _cantonese(code, field, spelling, short="", english=True):
    langs = ("Cantonese", "English") if english else ("Cantonese",)
    wikis = (("zh-yue", "Cantonese"), ("en", "English")) if english else (("zh-yue", "Cantonese"),)
    return half(code, field, 1, spelling, short, langs, wikis)


def test_cantonese_and_hokkien_titles_are_read_as_their_editions():
    # ruled 2026-12-22, "Fix, measure, then apply": the tags `yue` and `nan` are the editions `zh-yue` and `zh-min-nan`
    from src import wikipedia

    assert wikipedia.wikis_for_language("Cantonese", "HKG") == ("zh-yue",)
    assert wikipedia.wikis_for_language("Taiwanese Hokkien", "TWN") == ("zh-min-nan",)
    assert audio.title_language("LL-Q9186 (yue)-Justinrleung-香港.wav") == "zh-yue"
    assert audio.title_language("File:Zh-yue-香港.ogg") == "zh-yue"
    assert audio.title_language("Zh-yue-南京.opus") == "zh-yue"
    assert audio.title_language("LL-Q36495 (nan)-Kokhanloong2019-福建.wav") == "zh-min-nan"
    assert audio.title_language("Zh-nan-czhu, Dong1-hua5 Ming5-gog4.ogg") == "zh-min-nan"
    assert audio.title_language("LL-Q9192 (cmn)-Assassas77-香港.wav") == "zh"          # Mandarin as before
    # Lingua Libre's Cantonese series now serves the Cantonese edition, and no other
    assert audio.prefixes_for("zh-yue") == ["LL-Q9186 (yue)-"]
    assert "LL-Q9186 (yue)-" not in audio.prefixes_for("zh")
    assert audio.prefixes_for("zh-min-nan") == []                  # no Min Nan series is listed


def test_a_yue_title_is_cantonese():
    # ruled 2026-12-22, "Teach the tool, take it": English Wiktionary's `Yue-<jyutping>` recordings are Cantonese
    for title in ("Yue-jung1waan4.ogg", "File:Yue-gwong2zau1.opus", "Yue-yat6bun2.ogg", "Yue-香港.oga", "yue-香港.oga"):
        assert audio.title_language(title) == "zh-yue", title
    for other in ("Yuen Long.ogg", "Yue.ogg", "Yue Fei.ogg", "Hyue-x.ogg"):
        assert audio.title_language(other) == "", other


def test_a_yue_file_an_english_wiktionary_entry_uses_counts_for_a_cantonese_half_only():
    central = [_cantonese("HKG.1_1", "capitalOri", "中環"), _cantonese("HKG.3_1", "capitalOri", "中環")]
    canton = half("CN-GD", "capitalOri", 1, "广州", "", ("Mandarin Chinese",), (("zh", "Mandarin Chinese"),))
    japan = half("JPN", "placeOri", 1, "日本", "", ("Japanese",), (("ja", "Japanese"),))
    entries = {("en", "中環"): ["Yue-jung1waan4.ogg"], ("en", "广州"): ["Yue-gwong2zau1.opus"],
               ("en", "日本"): ["Yue-yat6bun2.ogg", "Ja-nihon.ogg"]}
    counting, untagged = audio.enwiktionary_candidates(central + [canton, japan], entries)
    assert sorted((r["code"], r["language"], r["file"]) for r in counting) == [
        ("HKG.1_1", "Cantonese", "Yue-jung1waan4.ogg"), ("HKG.3_1", "Cantonese", "Yue-jung1waan4.ogg"),
        ("JPN", "Japanese", "Ja-nihon.ogg")]
    assert untagged == []          # a `Yue-` file on a Mandarin or a Japanese half is refused, not left to a reader
    # the same in a half's own-language Wiktionary
    counting, untagged = audio.wiktionary_candidates([canton, japan], {("zh", "广州"): ["Yue-gwong2zau1.opus"],
                                                                       ("ja", "日本"): ["Yue-yat6bun2.ogg"]})
    assert counting == [] and untagged == []
    # the `#why` names the rule that let it count
    c = cand(code="HKG.1_1", field="capitalOri", spelling="中環", language="Cantonese", file="Yue-jung1waan4.ogg",
             sources=(audio.ENWIKT_SOURCE,))
    assert "the rule of 2026-12-22: a `Yue-` title is Cantonese" in audio.why_for(c, 1)
    assert "Yue-" not in audio.why_for(cand(file="LL-Q9186 (yue)-Justinrleung-香港.wav"), 1).split("; says")[1]


def test_lingua_libres_cantonese_series_joins_a_cantonese_half_only():
    halves = [_cantonese("HKG", "placeOri", "香港"),
              half("CN-GD", "capitalOri", 1, "香港", "", ("Mandarin Chinese",), (("zh", "Mandarin Chinese"),))]
    got = audio.lingua_libre_candidates(halves, {"LL-Q9186 (yue)-": ["LL-Q9186 (yue)-Justinrleung-香港.wav"],
                                                 "LL-Q9192 (cmn)-": ["LL-Q9192 (cmn)-Assassas77-香港.wav"]})
    assert sorted((r["code"], r["language"], r["file"], r["_speaker"]) for r in got) == [
        ("CN-GD", "Mandarin Chinese", "LL-Q9192 (cmn)-Assassas77-香港.wav", "Assassas77"),
        ("HKG", "Cantonese", "LL-Q9186 (yue)-Justinrleung-香港.wav", "Justinrleung")]


def test_a_hokkien_file_counts_for_a_hokkien_half_in_its_own_wiktionary():
    hokkien = half("XX", "placeOri", 1, "臺灣", "", ("Taiwanese Hokkien",), (("zh-min-nan", "Taiwanese Hokkien"),))
    mandarin = half("YY", "placeOri", 1, "臺灣", "", ("Taiwanese Mandarin",), (("zh", "Taiwanese Mandarin"),))
    counting, untagged = audio.wiktionary_candidates(
        [hokkien, mandarin], {("zh-min-nan", "臺灣"): ["Zh-nan-czhu, tai5 uang1.ogg"],
                              ("zh", "臺灣"): ["Zh-nan-czhu, tai5 uang1.ogg"]})
    assert [(r["code"], r["language"], r["file"]) for r in counting] == [
        ("XX", "Taiwanese Hokkien", "Zh-nan-czhu, tai5 uang1.ogg")]
    assert untagged == []


def test_the_title_probe_asks_a_cantonese_half_under_both_its_tags():
    hk = _cantonese("HKG", "placeOri", "香港", english=False)
    titles = {r["file"] for r in audio.title_candidates([hk])}
    assert titles == {f"{tag}-香港.{ext}" for tag in ("Zh-yue", "Yue") for ext in audio.PROBE_EXTENSIONS}
    assert audio.probe_tags("gl") == ("Gl",) and audio.probe_tags("zh-yue") == ("Zh-yue", "Yue")


def _capital_record(item, label, files, code="IT-FC"):
    return {"item": item, "codes": [{"code": code, "role": "capital", "rank": "normal", "end": ""}],
            "labels": {"it": label, "en": label}, "native_names": [{"value": label, "lang": "it", "prop": "P1448"}],
            "audio": [{"file": f, "lang": "it", "lang_label": "Italian"} for f in files]}


def test_a_capital_items_recording_joins_only_the_half_naming_its_city():
    halves = [audio.Half("IT-FC", "capitalOri", 1, "Forlì", "", ("Italian",), (("it", "Italian"),)),
              audio.Half("IT-FC", "capitalOri", 2, "Cesena", "", ("Italian",), (("it", "Italian"),))]
    rows, _notes = audio.wikidata_candidates(halves, [_capital_record("Q13367", "Forlì", ["It-Forli.ogg"]),
                                                      _capital_record("Q6662", "Cesena", [])])
    assert [(r["half"], r["file"], r["tie"]) for r in rows] == [("1", "It-Forli.ogg", "tied")]
    # an item that names neither half (a label spelled otherwise) still joins every half of its language
    rows, _notes = audio.wikidata_candidates(halves, [_capital_record("Q1", "Forli", ["It-Forli.ogg"])])
    assert sorted(r["half"] for r in rows) == ["1", "2"]


def test_a_one_city_capital_in_two_languages_keeps_its_recording_by_language():
    halves = [audio.Half("XX", "capitalOri", 1, "Helsinki", "", ("Finnish",), (("fi", "Finnish"),)),
              audio.Half("XX", "capitalOri", 2, "Helsingfors", "", ("Swedish",), (("sv", "Swedish"),))]
    record = {"item": "Q1757", "codes": [{"code": "XX", "role": "capital", "rank": "normal", "end": ""}],
              "labels": {"fi": "Helsinki", "sv": "Helsingfors"}, "native_names": [],
              "audio": [{"file": "Fi-Helsinki.ogg", "lang": "fi", "lang_label": "Finnish"},
                        {"file": "Sv-Helsingfors.ogg", "lang": "sv", "lang_label": "Swedish"}]}
    rows, _notes = audio.wikidata_candidates(halves, [record])
    assert sorted((r["half"], r["file"]) for r in rows) == [("1", "Fi-Helsinki.ogg"), ("2", "Sv-Helsingfors.ogg")]
    # an item whose names give one language's spelling only (LU-CL `Klierf / Clervaux`, labelled `Clierf`) still
    # joins its recording in the other language to that language's half
    record["labels"] = {"fi": "Helsinki"}
    rows, _notes = audio.wikidata_candidates(halves, [record])
    assert sorted((r["half"], r["file"]) for r in rows) == [("1", "Fi-Helsinki.ogg"), ("2", "Sv-Helsingfors.ogg")]


# --- a Cantonese capital by its Jyutping (ruled 2026-12-25) -----------------------------------------------------


def test_jyutping_is_read_off_a_template_value_and_never_half_read():
    assert audio.jyutping_syllables("waan<sup>1</sup> zai<sup>2</sup>") == ("waan1", "zai2")
    assert audio.jyutping_syllables("Hoeng<sup>1</sup>gong<sup>2</sup>zai<sup>2</sup>") == ("hoeng1", "gong2", "zai2")
    assert audio.jyutping_syllables("{{tonesup|gun1 tong4 keoi1}}") == ("gun1", "tong4", "keoi1")
    assert audio.jyutping_syllables("Sai<sup>1</sup> Waan<sup>1</sup> Ho<sup>4*2</sup>") == ("sai1", "waan1", "ho2")
    for other in ("", "Wāan jái", "{{kCantonese|灣仔}}", "{{unbulleted list|hoeng1 gong2|hoeng1 gong1}}", "wong6 or mong4"):
        assert audio.jyutping_syllables(other) == ()


def test_jyutping_is_written_in_yale():
    said = {"zai2": ("jai2", "jái"), "zung1": ("jung1", "jūng"), "waan4": ("waan4", "wàahn"), "wong6": ("wong6", "wohng"),
            "gok3": ("gok3", "gok"), "hoeng1": ("heung1", "hēung"), "seoi2": ("seui2", "séui"), "cung1": ("chung1", "chūng"),
            "jyun4": ("yun4", "yùhn"), "long5": ("long5", "lóhng"), "saa1": ("sa1", "sā"), "jau4": ("yau4", "yàuh"),
            "zyu1": ("jyu1", "jyū"), "deon6": ("deun6", "deuhn"), "m4": ("m4", audio.nfc("m\u0300h"))}
    assert {j: (audio.yale(j), audio.yale_accented(audio.yale(j))) for j in said} == said


def _wan_chai(wikis=(("zh-yue", "Cantonese"), ("en", "English")), field="capitalOri"):
    return half("HKG.15_1", field, 1, "灣仔", "", tuple(name for _w, name in wikis), wikis)


def _article(tmp_path, wikitext, pageid=165213, revid=7):
    (tmp_path / "en").mkdir(exist_ok=True)
    (tmp_path / "en" / f"{pageid}.json").write_text(
        json.dumps({"pageid": pageid, "revid": revid, "title": "Wan Chai", "wikitext": wikitext}), encoding="utf-8")


def test_a_capitals_jyutping_is_read_off_the_article_its_card_cites(tmp_path):
    notes = tmp_path / "regions.tsv"
    notes.write_text("code\t#why\nHKG.15_1\tcapitalEng: wiki:en:165213@7 (Wan Chai) ;; x: wiki:en:9@9\n", encoding="utf-8")
    key = ("HKG.15_1", "capitalOri", 1)
    good = "{{Infobox Chinese|t={{linktext|灣|仔}}<br/>(old)|j=waan<sup>1</sup> zai<sup>2</sup>|t2=灣仔區|j2=waan1 zai2 keoi1}}"
    _article(tmp_path, good + " {{zh|t=灣仔道|j=waan1 zai2 dou6}} {{zh|j=waan4 zai2}}")
    assert audio.stored_jyutping([_wan_chai()], notes, tmp_path) == {key: ("waan1", "zai2")}
    # a place, a capital in another language, and a card citing another revision are given none
    assert audio.stored_jyutping([_wan_chai(field="placeOri")], notes, tmp_path) == {}
    assert audio.stored_jyutping([_wan_chai((("zh", "Mandarin Chinese"),))], notes, tmp_path) == {}
    _article(tmp_path, good, revid=8)
    assert audio.stored_jyutping([_wan_chai()], notes, tmp_path) == {}
    # two readings of the same characters are no reading, and are said
    log = []
    _article(tmp_path, good + " {{zh|t=灣仔|j=waan4 zai2}}")
    assert audio.stored_jyutping([_wan_chai()], notes, tmp_path, log=log.append) == {}
    assert len(log) == 1 and "more than one Jyutping" in log[0]


def test_a_yue_title_joins_the_capital_whose_jyutping_it_writes_in_either_spelling():
    said = {("HKG.15_1", "capitalOri", 1): ("waan1", "zai2")}
    titles = ["Yue-waan1jai2.ogg", "Yue-waan1zai2.opus", "Yue-waan1jai3.ogg", "Yue-siu2waan1jai2.ogg", "Yue-waan1jai2.jpg"]
    rows = audio.jyutping_candidates([_wan_chai()], titles, said)
    assert sorted(r["file"] for r in rows) == ["Yue-waan1jai2.ogg", "Yue-waan1zai2.opus"]
    assert {(r["code"], r["spelling"], r["language"], r["source"], r["match"], r["tie"], r["_yale"]) for r in rows} == {
        ("HKG.15_1", "灣仔", "Cantonese", audio.JYUTPING_SOURCE, "exact", "spelling-only", "wāanjái")}
    # the two spellings alike: the title is unambiguous, and nothing is asked of the description
    same = audio.jyutping_candidates([_wan_chai()], ["Yue-wong6gok3.ogg"], {("HKG.15_1", "capitalOri", 1): ("wong6", "gok3")})
    assert [("_yale" in r) for r in same] == [False]
    # where they differ the letters alone do not say which is meant, and the description must give the name in accents
    assert audio.described_as_said(rows[0], "Pronunciation of waan1jai2 (wāanjái) in Cantonese.")
    assert not audio.described_as_said(rows[0], "Pronunciation of waan1jai2 in Cantonese.")
    assert audio.described_as_said(same[0], "")
    assert audio.described_as_said({"_yale": "jūngwàahn"}, "Pronunciation of jung1waan4 (jūngwàan) in Cantonese.")
    assert not audio.described_as_said({"_yale": "wohngchūng"}, "Pronunciation of wong3chung1 (wongchūng) in Cantonese.")
    # it ranks with the title probe, below a Lingua Libre recording of the spelling, and its `#why` names the rule
    joined = cand(code="HKG.15_1", field="capitalOri", spelling="灣仔", language="Cantonese", file="Yue-waan1jai2.ogg",
                  sources=(audio.JYUTPING_SOURCE,))
    assert joined.source_rank() == cand(sources=("commons-title",)).source_rank()
    assert "the rule of 2026-12-25" in audio.why_for(joined, 1) and "2026-12-22" not in audio.why_for(joined, 1)
