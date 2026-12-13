"""English recordings of `placeEng` and `capitalEng` (src/audio_eng.py; requested and ruled 2026-11-07): what a
card says, what a title says, the chooser, the naming, the cache and the guards that keep it out of every deck."""

import json

import pytest

from src import audio, audio_eng as ae, media
from src.notes import FIELD_NAMES

TERMS = ("Prefecture", "Province", "Region", "State")


def test_a_cell_is_said_less_its_qualifier_and_split_per_city():
    assert ae.spoken_halves("La Rioja (Argentina)") == ["La Rioja"]
    assert ae.spoken_halves("Cocos (Keeling) Islands") == ["Cocos (Keeling) Islands"]   # only a trailing qualifier
    assert ae.spoken_halves("Gwangju / Muan / Suncheon") == ["Gwangju", "Muan", "Suncheon"]
    assert ae.spoken_halves("-") == [] and ae.spoken_halves("") == []


def test_a_place_name_may_be_said_less_its_type_word_and_a_capital_never():
    assert ae.less_type_word("Kagoshima Prefecture", TERMS) == "Kagoshima"
    assert ae.less_type_word("Province of Bergamo", TERMS) == "Bergamo"
    assert ae.less_type_word("Prefecture", TERMS) == ""                      # the word alone is the name
    assert ae.less_type_word("Kansas", TERMS) == ""
    keys = ae.card_keys({"JP-46": {"placeEng": "Kagoshima Prefecture", "capitalEng": "Kagoshima"}}, TERMS)
    assert [(k.field, k.match) for k in keys["Kagoshima"]] == [("placeEng", "less-type-word"),
                                                               ("capitalEng", "exact")]
    assert [k.match for k in keys["Kagoshima Prefecture"]] == ["exact"]


def test_an_english_type_word_may_lead_the_name():
    terms = ae.type_terms()
    assert ae.less_type_word("County Clare", terms) == "Clare"
    assert ae.less_type_word("Canton of Jura", terms) == "Jura"
    assert ae.less_type_word("Emirate of Dubai", terms) == "Dubai"


def test_a_bare_common_word_is_refused():
    assert ae.refuse(cand(spelling="Eastern", match="less-type-word")) == "a bare common word"
    assert ae.refuse(cand(spelling="Eastern", match="exact")) == ""


def test_names_that_are_not_type_words_are_never_stripped():
    terms = ae.type_terms()
    for word in ("City", "Islands", "Island", "Reef", "Territory", "Republic"):
        assert word not in terms
    assert ae.less_type_word("Mexico City", terms) == ""
    assert ae.less_type_word("Cook Islands", terms) == ""


def test_what_a_title_says():
    assert ae.parse_title("En-uk-London.ogg") == [ae.Said("London", "UK")]
    assert ae.parse_title("File:En-us-Kansas_City.ogg") == [ae.Said("Kansas City", "US")]
    assert ae.parse_title("En-Bay-of-Plenty.ogg") == [ae.Said("Bay-of-Plenty", ae.UNSPECIFIED)]
    assert ae.parse_title("Fr-Paris.ogg") == [] and ae.parse_title("Aruba anthem.ogg") == []
    ll = ae.parse_title("LL-Q1860 (eng)-Vealhurl-Saint-Mary.wav")
    assert ae.Said("Saint-Mary", ae.UNSPECIFIED, "Vealhurl") in ll and ae.Said("Mary", ae.UNSPECIFIED, "Vealhurl-Saint") in ll
    assert ae.speaker_ok("Vealhurl", "Speaker: Vealhurl Recorder: Vealhurl")
    assert ae.speaker_ok("Andre Vitor Kerr Lima (Andrevitorkerr)", "Speaker: Andre Vitor Kerr Lima Recorder: Andrevitorkerr")
    assert not ae.speaker_ok("Vealhurl-Saint", "Speaker: Vealhurl Recorder: Vealhurl")
    assert ae.parse_title("En-Angola-pronunciation.ogg") == [ae.Said("Angola", ae.UNSPECIFIED)]
    assert ae.Said("Pakistan", "US") in ae.parse_title("En-us-Pakistan-2.ogg")
    assert ae.parse_title("En - United States.wav") == [ae.Said("United States", ae.UNSPECIFIED)]
    assert ae.parse_title("Italy en gb.ogg") == [ae.Said("Italy", "UK")]
    assert ae.less_type_word("County Clare", ("County",)) == "Clare"
    assert ae.parse_title("En-us-Nagoya from Japan pronunciation (Voice of America).ogg") == [ae.Said("Nagoya", "US")]


def test_a_lead_plays_its_pronunciation_never_its_anthem():
    text = ("{{Infobox country|anthem=[[File:Anthem.ogg]]}}\n'''Ghana''',{{efn|{{IPAc-en|audio=En-us-Ghana.ogg|ˈ|ɡ|ɑː}}}}"
            "\n== History ==\n{{IPAc-en|audio=En-us-Later.ogg}}")
    assert ae.lead_files(text) == ["En-us-Ghana.ogg"]


def cand(**kw):
    base = dict(code="GHA", field="placeEng", half=1, spelling="Ghana", match="exact", file="En-us-Ghana.ogg",
                sources={"commons-title"}, accent="US", duration=1.0, mp3=True)
    base.update(kw)
    return ae.Cand(**base)


def test_the_recommended_order_is_exact_then_uk_then_us_then_tied():
    us_tied = cand(file="En-us-Ghana.ogg", tie="tied", sources={"enwiki-lead"})
    uk = cand(file="En-uk-Ghana.ogg", accent="UK")
    ll = cand(file="LL-Q1860 (eng)-X-Ghana.wav", accent=ae.UNSPECIFIED, sources={"lingua-libre"})
    short = cand(file="En-uk-Gh.ogg", accent="UK", match="less-type-word")
    pool = {(c.file,): c for c in (us_tied, uk, ll, short)}
    assert ae.choose(pool, "uk-first")[0][("GHA", "placeEng", 1)].file == "En-uk-Ghana.ogg"
    assert ae.choose(pool, "as-native")[0][("GHA", "placeEng", 1)].file == "En-us-Ghana.ogg"   # tied first
    del pool[("En-uk-Ghana.ogg",)]
    assert ae.choose(pool, "uk-first")[0][("GHA", "placeEng", 1)].file == "En-us-Ghana.ogg"    # US where no UK


def test_a_recording_refused_on_a_card_by_a_ruling_is_refused_there_and_nowhere_else(monkeypatch):
    # ruled 2026-12-11: a recording of a namesake is refused on the card it does not name
    voa = "En-us-Merida from Venezuela pronunciation (Voice of America).ogg"
    native = "LL-Q1321 (spa)-Enohecruzl79-Mérida.wav"
    assert ("ES-EX", "capitalEng", voa) in audio.REFUSED                  # the row of the data repo's table
    monkeypatch.setattr(audio, "REFUSED", {("ES-EX", "capitalEng", voa): "why", ("ES-EX", "capitalOri", native): "why"})
    merida = dict(field="capitalEng", spelling="Mérida", match="diacritics-folded", file=voa)
    assert ae.refuse(cand(code="ES-EX", **merida)) == ae.RULED_OUT
    assert ae.refuse(cand(code="MX-YUC", **merida)) == ""
    assert ae.refuse(cand(code="VE-L", **merida)) == ""
    assert ae.refuse(cand(code="VE-L", **{**merida, "field": "placeEng"})) == ""
    assert ae.refuse(cand(code="ES-EX", **{**merida, "field": "placeEng"})) == ""
    # the half has no other candidate, so it takes no row; the other cards keep the file
    cands = {(c.code, c.field): c for c in (cand(code="ES-EX", **merida), cand(code="MX-YUC", **merida))}
    for c in cands.values():
        c.refusal = ae.refuse(c)
    chosen, _ = ae.choose(cands)
    assert set(chosen) == {("MX-YUC", "capitalEng", 1)}
    # a key on a native field refuses nothing on the English side, and an English key nothing on the native side
    assert ae.refuse(cand(code="ES-EX", field="capitalEng", spelling="Mérida", file=native)) == ""
    base = dict(code="ES-EX", field="capitalOri", half=1, spelling="Mérida", language="Spanish",
                sources=("commons-title",), licence="Public domain", author="A", duration=1.2, mp3=True,
                match="exact", tie="spelling-only")
    assert audio.refusal(audio.Candidate(file=voa, **base)) == ""
    assert audio.refusal(audio.Candidate(file=native, **base)) != ""


def test_refusals_and_the_licence_never_decides():
    assert ae.refuse(cand(duration=10.5)) == "over 10 s"
    assert ae.refuse(cand(mp3=False)) == "no MP3 transcode"
    assert ae.refuse(cand(missing=True)) == "missing on Commons"
    assert ae.refuse(cand(speaker="Bob", author="Speaker: Alice")) == "speaker is not the author"
    a, b = cand(file="En-uk-A.ogg", accent="UK", licence="GFDL"), cand(file="En-uk-B.ogg", accent="UK", licence="CC0")
    assert ae.choose({1: a, 2: b})[0][("GHA", "placeEng", 1)].file == "En-uk-A.ogg"


def test_the_gather_joins_tied_files_on_the_card_and_titles_on_the_spelling():
    keys = ae.card_keys({"GHA": {"placeEng": "Ghana", "capitalEng": "Accra"},
                         "XXX": {"placeEng": "Elsewhere", "capitalEng": "Accra"}}, TERMS)
    listed = {"commons-title": ["En-uk-Accra.ogg", "En-us-ghana.ogg"]}       # the second is not the spelling
    tied = [{"code": "GHA", "field": "placeEng", "file": "En-us-Ghana.ogg", "source": "enwiki-lead", "variety": "",
             "spelling": "", "item": "wiki:en:1@2"},
            {"code": "GHA", "field": "placeEng", "file": "Ghana anthem.ogg", "source": "enwiki-lead", "variety": "",
             "spelling": "", "item": "wiki:en:1@2"},
            {"code": "GHA", "field": "capitalEng", "file": "En-us-accra.ogg", "source": "wikidata-P443-item",
             "variety": "", "spelling": "", "item": "Q3761"}]                    # tied: case ignored
    cands, unverified = ae.gather(keys, listed, tied, {})
    got = {(c.code, c.field, c.file, c.tie, c.accent) for c in cands.values()}
    assert got == {("GHA", "capitalEng", "En-uk-Accra.ogg", "spelling-only", "UK"),
                   ("XXX", "capitalEng", "En-uk-Accra.ogg", "spelling-only", "UK"),
                   ("GHA", "placeEng", "En-us-Ghana.ogg", "tied", "US"),
                   ("GHA", "capitalEng", "En-us-accra.ogg", "tied", "US")}
    assert [u["file"] for u in unverified] == ["Ghana anthem.ogg"]


def test_the_english_basenames_round_trip_and_parse_as_no_existing_role():
    assert ae.basename("US-WA", "placeEng", 2) == "US-WA-pe2.mp3"
    assert ae.basename("DEU.2_1", "capitalEng", 1) == "DEU.2_1-ce1.mp3"
    assert ae.parse_basename("US-WA-pe2.mp3") == ("US-WA", "placeEngAudio", 2)
    assert media.parse_basename("US-WA-pe2.mp3") == ("US-WA", "placeEngAudio", 2)   # wired into media
    assert media.basename_for("FIN", "capitalEngAudio", 1) == ae.basename("FIN", "capitalEng", 1)
    for name in ("US-WA-pa1.mp3", "US-WA-e1.png", "US-WA-pe1.png", "US-WA-pe0.mp3"):
        with pytest.raises(ValueError):
            ae.parse_basename(name)
    with pytest.raises(ValueError):
        ae.basename("XX~", "placeEng", 1)
    with pytest.raises(ValueError):
        ae.basename("FIN", "placeEng", 10)


def test_the_ruling_is_in_force_and_the_fields_are_appended_last():
    assert FIELD_NAMES[47:49] == ["placeEngAudio", "capitalEngAudio"]    # fields 48 and 49
    assert ae.RULED == "2026-11-07"


def test_the_english_field_is_left_empty_where_the_native_half_says_it_in_english():
    cards = {"AG-03": {"placeEng": "Saint George Parish", "capitalEng": "-"},
             "ABW": {"placeEng": "Aruba", "capitalEng": "Oranjestad"},
             "IE-CE": {"placeEng": "County Clare", "capitalEng": "Ennis"}}
    native = {("AG-03", "placeOri", 1): {"spelling": "Saint George", "language": "English", "file": "LL-x.wav"},
              ("ABW", "placeOri", 1): {"spelling": "Aruba", "language": "Dutch", "file": "Nl-Aruba.ogg"},
              ("IE-CE", "placeOri", 2): {"spelling": "Contae an Chláir", "language": "Irish", "file": "x.ogg"},
              ("IE-CE", "capitalOri", 1): {"spelling": "Ennis", "language": "English", "file": "-"}}
    plays = ae.native_plays(cards, ("Parish", "County"), native)
    assert set(plays) == {("AG-03", "placeEng", 1)}        # Dutch says Aruba otherwise; a '-' row plays nothing


def test_the_cache_reads_the_old_answers_through_and_never_asks_offline(tmp_path):
    old = tmp_path / "old.jsonl"
    params = {"action": "query", "list": "allimages", "aiprefix": "LL-Q1860 (eng)-"}
    old.write_text(json.dumps({"key": ae.cache_key(ae.COMMONS_API, params), "api": ae.COMMONS_API, "params": params,
                               "response": {"query": {"allimages": [{"title": "File:LL-Q1860 (eng)-A-B.wav"}]}}})
                   + "\n", encoding="utf-8")
    cache = ae.Cache(tmp_path / "new.jsonl", old=old, offline=True)
    assert cache.get(ae.COMMONS_API, {**params, "maxlag": "5"})["query"]["allimages"][0]["title"].endswith("A-B.wav")
    with pytest.raises(LookupError):
        cache.get(ae.COMMONS_API, {"action": "query", "list": "allimages", "aiprefix": "En-"})


class _Listings:
    """Commons' `allimages` and `categorymembers`, counting the pages asked."""

    def __init__(self, prefixes=None, categories=None):
        self.prefixes, self.categories, self.asked = prefixes or {}, categories or {}, []

    def get(self, url, params=None):
        self.asked.append(params.get("aiprefix") or params.get("cmtitle"))
        if params.get("list") == "allimages":
            body = {"query": {"allimages": [{"title": "File:" + t} for t in self.prefixes[params["aiprefix"]]]}}
        else:
            titles = self.categories[params["cmtitle"].removeprefix("Category:")]
            body = {"query": {"categorymembers": [{"title": "File:" + t} for t in titles]}}
        return type("Response", (), {"json": lambda self: body})()


def _listing_line(prefix, titles):
    params = {"format": "json", "formatversion": "2", "action": "query", "list": "allimages", "aiprefix": prefix,
              "ailimit": "500", "aiprop": ""}
    return json.dumps({"key": ae.cache_key(ae.COMMONS_API, params), "api": ae.COMMONS_API, "params": params,
                       "response": {"query": {"allimages": [{"title": "File:" + t} for t in titles]}}}) + "\n"


def test_a_cached_listing_is_read_while_it_is_young_and_listed_anew_when_it_is_old(tmp_path):
    import datetime

    old = tmp_path / "old.jsonl"                                   # the 2026-11-01 measurement's listing
    old.write_text(_listing_line("LL-Q1860 (eng)-", ["LL-Q1860 (eng)-A-Paris.wav"]), encoding="utf-8")
    own = tmp_path / "cache.jsonl"                                 # this module's own, of 2026-11-07
    own.write_text(_listing_line("En-", ["En-Paris.ogg"]), encoding="utf-8")
    web = _Listings(prefixes={"LL-Q1860 (eng)-": ["LL-Q1860 (eng)-A-Paris.wav", "LL-Q1860 (eng)-B-Dijon.wav"],
                              "En-": ["En-Paris.ogg", "En-Dijon.ogg"]},
                    categories={"Names": ["Dijon English pronunciation.mp3"]})
    store = tmp_path / "listings"
    quiet = dict(directory=store, log=lambda *a: None)

    def cache(offline=False):
        return ae.Cache(own, old=old, offline=offline, http=web)

    # young enough: the cached listings stand, each as of the day it was made, and nothing is asked
    young = datetime.date(2026, 11, 20)
    assert ae.listing(cache(), "LL-Q1860 (eng)-", max_age=60, today=young, **quiet) == (
        ["LL-Q1860 (eng)-A-Paris.wav"], audio.OLD_LISTED)
    assert ae.listing(cache(), "En-", max_age=60, today=young, **quiet) == (["En-Paris.ogg"], ae.OWN_LISTED)
    assert web.asked == [] and not store.exists()
    # too old: listed anew, kept under the day, and the caches' own answers are left as they were
    late = datetime.date(2026, 12, 11)
    before = (own.read_bytes(), old.read_bytes())
    c = cache()
    assert ae.listing(c, "LL-Q1860 (eng)-", max_age=30, today=late, **quiet) == (
        ["LL-Q1860 (eng)-A-Paris.wav", "LL-Q1860 (eng)-B-Dijon.wav"], "2026-12-11")
    assert ae.listing(c, "En-", max_age=30, today=late, **quiet) == (["En-Paris.ogg", "En-Dijon.ogg"], "2026-12-11")
    assert web.asked == ["LL-Q1860 (eng)-", "En-"] and c.hits["fetched"] == 2
    assert (own.read_bytes(), old.read_bytes()) == before
    kept = json.loads((store / "LL_Q1860_eng.json").read_text(encoding="utf-8"))
    assert (kept["listed"], len(kept["titles"])) == ("2026-12-11", 2)
    # the native measurement reads the same store, so the series is listed once for both
    assert audio.listing("LL-Q1860 (eng)-", cache(), store, 30, today=late, log=lambda *a: None)[1] == "2026-12-11"
    # the new listing is read while it is young, and offline whatever its age
    assert ae.listing(cache(), "En-", max_age=30, today=late, **quiet)[1] == "2026-12-11"
    assert ae.listing(cache(offline=True), "En-", max_age=1, today=datetime.date(2027, 6, 1), **quiet) == (
        ["En-Paris.ogg", "En-Dijon.ogg"], "2026-12-11")
    assert web.asked == ["LL-Q1860 (eng)-", "En-"]
    # `EN-` is a series of its own: where the file system folds case it is neither read from `En-`'s file nor kept in it
    web.prefixes["EN-"] = ["EN-AU ck1 Perth.ogg"]
    assert ae.listing(cache(), "EN-", max_age=30, today=late, **quiet) == (["EN-AU ck1 Perth.ogg"], "2026-12-11")
    assert ae.listing(cache(), "En-", max_age=30, today=late, **quiet)[0] == ["En-Paris.ogg", "En-Dijon.ogg"]
    assert len({p.name.lower() for p in store.iterdir()}) == len(list(store.iterdir())) == 3
    # and a kept listing found under another's name stops the run
    (store / "LL_Q7976.json").write_text(json.dumps({"prefix": "LL-Q7979", "listed": "2026-12-11", "titles": []}),
                                         encoding="utf-8")
    with pytest.raises(ValueError):
        ae.listing(cache(), "LL-Q7976", today=late, **quiet)
    (store / "LL_Q7976.json").unlink()
    web.asked.clear()
    # a category is kept likewise, under its own name; one never listed cannot be read offline
    with pytest.raises(LookupError):
        ae.listing(cache(offline=True), "Names", category=True, today=late, **quiet)
    assert ae.listing(cache(), "Names", category=True, today=late, **quiet) == (
        ["Dijon English pronunciation.mp3"], "2026-12-11")
    assert (store / "Category_Names.json").exists() and web.asked[-1] == "Category:Names"


def test_attach_plays_a_current_spelling_and_refuses_an_unattributed_file(tmp_path):
    class Note:
        code = type("C", (), {"value": "JP-46"})()
        fields = {"placeEng": "Kagoshima Prefecture", "capitalEng": "Kagoshima", "source": "x"}
        media_basenames, audio = [], []

    (tmp_path / "JP-46-pe1.mp3").write_bytes(b"x")
    (tmp_path / "JP-46-ce1.mp3").write_bytes(b"x")
    table = {("JP-46", "placeEng", 1): {"file": "En-uk-Kagoshima.ogg", "spelling": "Kagoshima", "match": "less-type-word"},
             ("JP-46", "capitalEng", 1): {"file": "En-us-Kagoshima.ogg", "spelling": "Kagoshima", "match": "exact"}}
    sources = {"JP-46-pe1.mp3": {"commons_file": "En-uk-Kagoshima.ogg", "source": "https://c/F", "author": "A",
                                 "licence": "CC0"}}
    note = Note()
    got = ae.attach(note, table, tmp_path, sources, TERMS)
    assert note.fields["placeEngAudio"] == "[sound:JP-46-pe1.mp3]" and note.fields["capitalEngAudio"] == ""
    assert len(got.problems) == 1 and "JP-46-ce1.mp3" in got.problems[0]
    assert note.fields["source"] == "x<br>https://c/F (audio: A, CC0)"
    note.fields["placeEng"] = "Satsuma Prefecture"                         # renamed: the old recording is stale
    assert ae.attach(note, table, tmp_path, sources, TERMS).stale


def test_a_proposal_measured_before_the_cards_changed_is_out_of_date():
    # `--select` writes the last `--measure`'s proposal: a card recoded or renamed since is under its old code or
    # spelling there, so those rows are named and `--apply` refused until the measurement is rerun.
    cards = {"RU-MOW": {"placeEng": "Moscow", "capitalEng": "Moscow"},
             "JEY.8_1": {"placeEng": "St Mary", "capitalEng": "St Mary"},
             "JP-46": {"placeEng": "Kagoshima Prefecture", "capitalEng": "Kagoshima"}}
    rows = {("RUS.43_1", "placeEng", 1): {"spelling": "Moscow", "match": "exact", "file": "a.ogg"},
            ("RU-MOW", "placeEng", 1): {"spelling": "Moscow", "match": "exact", "file": "a.ogg"},
            ("JEY.8_1", "capitalEng", 1): {"spelling": "Saint Mary", "match": "exact", "file": "b.wav"},
            ("JP-46", "placeEng", 1): {"spelling": "Kagoshima", "match": "less-type-word", "file": "c.ogg"},
            ("JP-46", "capitalEng", 2): {"spelling": "Kagoshima", "match": "exact", "file": "c.ogg"}}
    old = ae.out_of_date(rows, cards, TERMS)
    assert [line.split(":")[0] for line in old] == ["JEY.8_1 capitalEng half 1", "JP-46 capitalEng half 2",
                                                    "RUS.43_1 placeEng half 1"]


def test_the_committed_english_table_holds_no_row_the_build_would_leave_out():
    """Every machine row's code is a live card's and its spelling is still that half's: a stale row plays nothing
    (JEY.8_1's `Saint Mary`, after the card became `St Mary`, shipped as one on 2026-12-06)."""
    rows = {k: r for k, r in ae.load().items() if not ae.by_person(r) and r["file"] != audio.NONE}
    assert ae.out_of_date(rows, ae.load_cards(), ae.type_terms()) == []


def test_the_native_fetcher_names_files_through_the_hook():
    rows = {("FIN", "placeEng", 1): {"file": "En-uk-Finland.ogg"}, ("FIN", "capitalEng", 1): {"file": "-"}}
    assert set(audio.wanted(rows, ae.basename)) == {"FIN-pe1.mp3"}
    tally = audio.fetch(rows, apply=False, name_of=ae.basename)
    assert tally["wanted"] == 1


# --- the second measurement's routes and the diacritics rule (ruled 2026-11-07 by Jens Nordmark (@nordmarj)) ---


def test_lingua_libre_variety_files_and_the_capitalised_series_say_their_variety():
    assert ae.parse_title("LL-Q7976 (mis)-GaoKyle-Rye Lake.wav")[0] == ae.Said("Rye Lake", "US", "GaoKyle")
    assert ae.parse_title("LL-Q7979-Soundguys-Sidcup.wav")[0] == ae.Said("Sidcup", "UK", "Soundguys")
    assert ae.parse_title("EN-AU ck1 Bracken Ridge.ogg") == [ae.Said("Bracken Ridge", "AU")]
    assert ae.parse_title("EN-US-Boston.ogg") == [ae.Said("Boston", "US")]
    assert ae.parse_title("LL-Q150 (fra)-X-Paris.wav") == []                 # another language's Lingua Libre file


def test_a_lingua_libre_take_number_is_dropped():
    said = ae.parse_title("LL-Q1860 (eng)-Vealhurl-Acre1.wav")
    assert ae.Said("Acre", ae.UNSPECIFIED, "Vealhurl") in said and ae.Said("Acre1", ae.UNSPECIFIED, "Vealhurl") in said


def test_diacritics_fold_only_where_the_card_carries_them_and_rank_below_exact():
    keys = ae.card_keys({"COL": {"placeEng": "Colombia", "capitalEng": "Bogotá"},
                         "TR-21": {"placeEng": "Diyarbakır Province", "capitalEng": "Diyarbakır"},
                         "CN-SN": {"placeEng": "Shaanxi", "capitalEng": "Xi'an"},
                         "GH-NP": {"placeEng": "Northern Region", "capitalEng": "Tamale"}}, TERMS)
    listed = {"lingua-libre": ["LL-Q1860 (eng)-V-Bogota.wav", "LL-Q1860 (eng)-V-Bogotá.wav", "LL-Q1860 (eng)-S-Xi’an.wav",
                               "LL-Q1860 (eng)-V-tamale.wav"],
              "commons-title": ["En-us-Diyarbakir from Turkey pronunciation (Voice of America).ogg", "En-us-Colómbia.ogg"]}
    cands, _ = ae.gather(keys, listed, [], {})
    got = {(c.code, c.field, c.match, c.file, c.said) for c in cands.values()}
    assert ("COL", "capitalEng", "diacritics-folded", "LL-Q1860 (eng)-V-Bogota.wav", "Bogota") in got
    assert ("COL", "capitalEng", "exact", "LL-Q1860 (eng)-V-Bogotá.wav", "") in got
    assert ("TR-21", "placeEng", "less-type-word-diacritics-folded",
            "En-us-Diyarbakir from Turkey pronunciation (Voice of America).ogg", "Diyarbakir") in got
    assert ("CN-SN", "capitalEng", "exact", "LL-Q1860 (eng)-S-Xi’an.wav", "") in got      # typography only
    assert not any(c.file == "En-us-Colómbia.ogg" for c in cands.values())   # Colombia carries no diacritic
    assert not any(c.code == "GH-NP" for c in cands.values())                # a lower-case first letter is no match
    pool = {k: c for k, c in cands.items() if c.code == "COL"}
    for c in pool.values():
        c.duration, c.mp3, c.accent = 1.0, True, ae.UNSPECIFIED
    assert ae.choose(pool)[0][("COL", "capitalEng", 1)].file == "LL-Q1860 (eng)-V-Bogotá.wav"
    assert ae.MATCH_RANK["less-type-word"] < ae.MATCH_RANK["diacritics-folded"]
    assert ae.refuse(cand(spelling="Central", match="less-type-word-diacritics-folded")) == "a bare common word"


def test_the_voa_guide_joins_on_the_spelling_and_is_cited_by_its_detail_page():
    keys = ae.card_keys({"ET-TI": {"placeEng": "Tigray Region", "capitalEng": "Mekelle"}}, TERMS)
    cands, _ = ae.gather(keys, {}, [], {}, {"20101": "Mekelle", "20102": "Tigray", "7": "MEKELLE"})
    got = {(c.field, c.match, c.file, c.accent) for c in cands.values()}
    assert got == {("capitalEng", "exact", "https://pronounce.voanews.com/sounds/20101.mp3", "US"),
                   ("placeEng", "less-type-word", "https://pronounce.voanews.com/sounds/20102.mp3", "US")}
    assert ae.page_of("https://pronounce.voanews.com/sounds/20101.mp3") == \
        "https://pronounce.voanews.com/modal.phrasedetail.php?id=20101"
    assert ae.page_of("En-uk-A.ogg").startswith("https://commons.wikimedia.org/wiki/File:")


def test_an_mp3_original_needs_no_transcode():
    assert ae.refuse(cand(file="Crimea pronunciation.mp3", mp3=False)) == ""
    assert ae.refuse(cand(file="https://pronounce.voanews.com/sounds/1.mp3", mp3=False)) == ""
    assert ae.refuse(cand(file="Crimea.ogg", mp3=False)) == "no MP3 transcode"
    assert ae.original_url("File:Crimea pronunciation.mp3") == (
        "https://upload.wikimedia.org/wikipedia/commons/" + __import__("hashlib").md5(
            b"Crimea_pronunciation.mp3").hexdigest()[0] + "/" + __import__("hashlib").md5(
            b"Crimea_pronunciation.mp3").hexdigest()[:2] + "/Crimea_pronunciation.mp3")


def test_an_mp3_duration_is_read_off_its_frames():
    # MPEG-1 Layer III, 128 kbit/s, 44.1 kHz: 417-byte frames of 1152 samples; 10 frames ~ 0.261 s.
    header = bytes([0xFF, 0xFB, 0x90, 0x00])
    frame = header + bytes(417 - 4)
    assert ae.mp3_seconds(b"ID3" + bytes([4, 0, 0, 0, 0, 0, 5]) + b"xxxxx" + frame * 10) == round(10 * 1152 / 44100, 3)
    assert ae.mp3_seconds(b"not an mp3") is None


def test_attach_plays_a_voa_recording_and_credits_its_page(tmp_path):
    class Note:
        code = type("C", (), {"value": "ET-TI"})()
        fields = {"placeEng": "Tigray Region", "capitalEng": "Mekelle", "source": ""}
        media_basenames, audio = [], []

    url = "https://pronounce.voanews.com/sounds/20101.mp3"
    (tmp_path / "ET-TI-ce1.mp3").write_bytes(b"x")
    table = {("ET-TI", "capitalEng", 1): {"file": url, "spelling": "Mekelle", "match": "exact"}}
    sources = {"ET-TI-ce1.mp3": {"commons_file": url, "source": ae.page_of(url), "author": ae.VOA_AUTHOR,
                                 "licence": ae.VOA_LICENCE}}
    note = Note()
    ae.attach(note, table, tmp_path, sources, TERMS)
    assert note.fields["capitalEngAudio"] == "[sound:ET-TI-ce1.mp3]"
    assert note.fields["source"] == ("https://pronounce.voanews.com/modal.phrasedetail.php?id=20101 "
                                     "(audio: Voice of America, Public domain (VOA))")


def test_attach_keeps_a_diacritics_folded_row_while_its_spelling_stands(tmp_path):
    class Note:
        code = type("C", (), {"value": "TR-21"})()
        fields = {"placeEng": "Diyarbakır Province", "capitalEng": "-", "source": ""}
        media_basenames, audio = [], []

    (tmp_path / "TR-21-pe1.mp3").write_bytes(b"x")
    table = {("TR-21", "placeEng", 1): {"file": "En-us-D.ogg", "spelling": "Diyarbakır",
                                        "match": "less-type-word-diacritics-folded"}}
    sources = {"TR-21-pe1.mp3": {"commons_file": "En-us-D.ogg", "source": "https://c/D", "author": "A", "licence": "CC0"}}
    note = Note()
    got = ae.attach(note, table, tmp_path, sources, TERMS)
    assert note.fields["placeEngAudio"] == "[sound:TR-21-pe1.mp3]" and not got.stale


def test_a_generated_row_is_not_a_persons_and_a_persons_row_is():
    c = cand(duration=1.0)
    assert not ae.by_person(ae.row_for(c, 1, "uk-first"))
    assert not ae.by_person({"#why": "placeEngAudio: x; rule of 2026-11-07 (Jens Nordmark (@nordmarj)), order uk-first"})
    assert ae.by_person({"#why": "placeEngAudio: '-', no recording says it; ruled 2026-11-08 by Jens Nordmark (@nordmarj)"})


def test_a_title_naming_english_and_a_category_naming_it_say_the_word():
    # The title says the language: read from any listing (`Ürümqi English pronunciation.mp3`, added 2026-11-08).
    assert ae.parse_title("Ürümqi English pronunciation.mp3") == [ae.Said("Ürümqi", ae.UNSPECIFIED)]
    # Only the category says it: `<word> pronunciation` is read off a NAMES_CATEGORIES listing and nowhere else.
    assert ae.parse_title("Crimea pronunciation.mp3") == []
    assert ae.parse_category_title("Crimea pronunciation.mp3") == [ae.Said("Crimea", ae.UNSPECIFIED)]
    assert ae.parse_category_title("En-uk-London.ogg") == [ae.Said("London", "UK")]
    assert ae.parse_category_title("Sligeach.ogg") == []
    assert ae.parse_category_title("Abkhazia alternate pronunciation.mp3") == [ae.Said("Abkhazia alternate",
                                                                                       ae.UNSPECIFIED)]
    assert ae.described_accent('Pronunciation of "Crimea" by a native male speaker of Canadian English') == "CA"
    assert ae.described_accent("English pronunciation of the word 'Manga'") == ae.UNSPECIFIED
    keys = ae.card_keys({"UA-43": {"placeEng": "Autonomous Republic of Crimea", "capitalEng": "Simferopol"},
                         "CN-XJ": {"placeEng": "Xinjiang", "capitalEng": "Ürümqi"}}, ae.type_terms())
    cands, _ = ae.gather(keys, {ae.CATEGORY_SOURCE: ["Crimea pronunciation.mp3", "Ürümqi English pronunciation.mp3"],
                                "commons-title": ["Rakhine pronunciation.mp3"]}, [], {})
    got = {(c.code, c.field, c.match, c.file, c.sources == {ae.CATEGORY_SOURCE}) for c in cands.values()}
    assert got == {("UA-43", "placeEng", "less-type-word", "Crimea pronunciation.mp3", True),
                   ("CN-XJ", "capitalEng", "exact", "Ürümqi English pronunciation.mp3", True)}


def test_wiktionary_answers_are_reused_per_title_whatever_their_batch(tmp_path):
    # A renamed card reshuffles the batches of 50; each title takes its latest cached answer, and offline a title
    # no answer holds is reported instead of stopping the run (found 2026-11-22).
    def line(titles, pages):
        params = {"format": "json", "formatversion": "2", "action": "query", "prop": "images",
                  "titles": "|".join(titles), "imlimit": "max"}
        return json.dumps({"key": ae.cache_key(ae.WIKTIONARY_API, params), "api": ae.WIKTIONARY_API,
                           "params": params, "response": {"query": {"pages": pages}}}) + "\n"
    path = tmp_path / "cache.jsonl"
    path.write_text(line(["Accra", "Lima"], [{"title": "Accra", "images": [{"title": "File:En-Accra.ogg"}]},
                                             {"title": "Lima", "images": [{"title": "File:En-us-Lima.ogg"}]}])
                    + line(["Lima", "Quito"], [{"title": "Lima", "images": []},
                                               {"title": "Quito", "missing": True}]), encoding="utf-8")
    cache = ae.Cache(path, old=None, offline=True)
    unanswered = []
    got = ae.wiktionary_images(cache, ["Accra", "Lima", "Quito", "Jeju City"], log=lambda m: None,
                               unanswered=unanswered)
    assert got == {"Accra": ["En-Accra.ogg"]}
    assert unanswered == ["Jeju City"]
    with pytest.raises(LookupError):
        ae.wiktionary_images(cache, ["Jeju City"], log=lambda m: None)


# --- codes narrow a selection and a fetch --------------------------------------------------------------------------


def _english_row(code, file, why="placeEngAudio: chosen by the rule"):
    return {**{c: "" for c in ae.COLUMNS}, "code": code, "field": "placeEng", "half": "1", "spelling": code.title(),
            "language": "English", "file": file, "source": "commons-title", "licence": "CC0", "author": "A",
            "tie": "spelling-only", "match": "exact", "accent": "UK", "#why": why}


def _english_deck(tmp_path, monkeypatch):
    entities = tmp_path / "entities.tsv"
    entities.write_text("code\tstatus\nFIN\tlive\nNOR\tlive\nSWE\tlive\n", encoding="utf-8-sig")
    whole = audio.narrowed
    monkeypatch.setattr(audio, "narrowed", lambda words: whole(words, entities))
    monkeypatch.setattr(ae, "REPORT_DIR", tmp_path)
    monkeypatch.setattr(ae, "load_cards", lambda: {})
    monkeypatch.setattr(ae, "type_terms", lambda: ())
    monkeypatch.setattr(ae, "out_of_date", lambda rows, cards, terms: [])
    ae.write_table(tmp_path / "proposed_uk-first.tsv", {
        ("FIN", "placeEng", 1): _english_row("FIN", "En-Finland.ogg"),
        ("NOR", "placeEng", 1): _english_row("NOR", "En-uk-Norway.ogg"),
        ("SWE", "placeEng", 1): _english_row("SWE", "En-Sweden.ogg")})
    table = tmp_path / "audio_eng.tsv"
    person = _english_row("SWE", "-", "placeEngAudio: none; ruled 2026-11-07 by Jens Nordmark (@nordmarj)")
    ae.write_table(table, {("NOR", "placeEng", 1): _english_row("NOR", "En-us-Norway.ogg"),
                           ("SWE", "placeEng", 1): person})
    return table, person


def test_a_narrowed_english_selection_leaves_every_other_cards_row_as_it_stands(tmp_path, monkeypatch, capsys):
    table, person = _english_deck(tmp_path, monkeypatch)
    assert ae.main(["--select", "--apply", "--table", str(table), "FIN", "SWE"]) == 0
    rows = ae.load(table)
    assert rows[("NOR", "placeEng", 1)]["file"] == "En-us-Norway.ogg"       # the proposal would have changed it
    assert rows[("FIN", "placeEng", 1)]["file"] == "En-Finland.ogg"
    assert rows[("SWE", "placeEng", 1)] == person                           # a person's row still stands
    out = capsys.readouterr().out
    assert "narrowed to 2 cards" in out and "FIN placeEng half 1: no row -> En-Finland.ogg" in out
    # the proposal is the whole deck's: what the narrowed run left apart from it is named, a person's row never
    assert "left as they stand: 1 halves of other cards, where the proposal and the table differ: NOR placeEng 1" in out
    assert ae.main(["--select", "--apply", "--table", str(table)]) == 0     # the whole deck's run changes Norway's
    assert ae.load(table)[("NOR", "placeEng", 1)]["file"] == "En-uk-Norway.ogg"


def test_every_unknown_code_is_refused_before_the_english_table_is_read(tmp_path, monkeypatch):
    table, _person = _english_deck(tmp_path, monkeypatch)
    before = table.read_bytes()
    with pytest.raises(SystemExit) as refusal:
        ae.main(["--select", "--apply", "--table", str(table), "FIN", "XX-9", "ZZZ"])
    assert "XX-9, ZZZ" in str(refusal.value) and table.read_bytes() == before


def test_a_narrowed_english_fetch_asks_only_for_its_cards_files(tmp_path, monkeypatch):
    table, _person = _english_deck(tmp_path, monkeypatch)
    assert ae.main(["--select", "--apply", "--table", str(table)]) == 0
    seen = []
    monkeypatch.setattr(ae, "fetch", lambda rows, directory, **kw: seen.append(sorted(rows)) or {})
    assert ae.main(["--fetch", "--table", str(table), "--dir", str(tmp_path / "files"), "FIN"]) == 0
    assert seen == [[("FIN", "placeEng", 1)]]
