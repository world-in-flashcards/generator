"""The WikiPron mirror: one archive of a pinned commit, only its scraped TSVs kept, indexed.

The archive is built here in memory; no test reaches the network.
"""
from __future__ import annotations

import csv
import hashlib
import io
import tarfile

import pytest

from src import wikipron

TOP = f"wikipron-{wikipron.COMMIT}"
ENG = "Edinburgh\tˈ ɛ d ɪ n b ə ɹ ə\n".encode("utf-8")


def archive(members: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, body in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
    return out.getvalue()


class Response:
    status_code = 200

    def __init__(self, body):
        self.body = body

    def iter_content(self, size):
        yield self.body


class Hosts:
    def __init__(self, body):
        self.body, self.calls = body, []

    def get(self, url, **_):
        self.calls.append(url)
        return Response(self.body)


@pytest.mark.parametrize("name, kept", [
    (f"{TOP}/data/scrape/tsv/eng_latn_uk_broad.tsv", "tsv/eng_latn_uk_broad.tsv"),
    (f"{TOP}/data/scrape/summary.tsv", "summary.tsv"),
    (f"{TOP}/LICENSE.txt", "wikipron_LICENSE.txt"),
    (f"{TOP}/data/scrape/README.md", "wikipron_scrape_README.md"),
    (f"{TOP}/data/covering_grammar/tsv/fre_latn_broad.tsv", None),
    (f"{TOP}/wikipron/scrape.py", None),
    (f"{TOP}/data/scrape/tsv/../../../evil.tsv", None),
    ("data/scrape/tsv/eng.tsv", None),                  # no top folder: not the archive's shape
])
def test_only_the_scraped_lists_are_kept(name, kept):
    assert wikipron.wanted(name) == kept


def test_fetch_extracts_indexes_and_resumes(tmp_path):
    body = archive({f"{TOP}/data/scrape/tsv/eng_latn_uk_broad.tsv": ENG,
                    f"{TOP}/data/scrape/summary.tsv": b"eng\t1\n",
                    f"{TOP}/LICENSE.txt": b"Apache",
                    f"{TOP}/tests/x.py": b"print(1)"})
    hosts = Hosts(body)
    assert wikipron.fetch(hosts, dest=tmp_path, now="2026-10-20T10:00:00+00:00", log=lambda *_: None) == 3
    assert (tmp_path / "tsv/eng_latn_uk_broad.tsv").read_bytes() == ENG
    assert not (tmp_path / "tests").exists()
    rows = {r["file"]: r for r in csv.DictReader(io.open(tmp_path / wikipron.INDEX, encoding="utf-8"), delimiter="\t")}
    assert rows[f"wikipron-{wikipron.COMMIT}.tar.gz"]["sha256"] == hashlib.sha256(body).hexdigest()
    assert rows["tsv/eng_latn_uk_broad.tsv"]["sha256"] == hashlib.sha256(ENG).hexdigest()

    again = Hosts(b"")
    wikipron.fetch(again, dest=tmp_path, log=lambda *_: None)
    assert again.calls == []                              # the archive held is not fetched again
    assert "2026-10-20T10:00:00+00:00" in (tmp_path / "COMMIT").read_text(encoding="utf-8")


def test_an_archive_without_lists_is_refused(tmp_path):
    with pytest.raises(wikipron.WikipronProblem):
        wikipron.fetch(Hosts(archive({f"{TOP}/README.md": b"x"})), dest=tmp_path, log=lambda *_: None)


# --- the join (ruled 2026-10-18 and 2026-10-20 by Jens Nordmark (@nordmarj)) ---------------------

SUMMARY = (
    "eng_latn_uk_broad.tsv\teng\tEnglish\tEnglish\tLatin\tUK, Received Pronunciation\tFalse\tBroad\t3\n"
    "eng_latn_uk_broad_filtered.tsv\teng\tEnglish\tEnglish\tLatin\tUK, Received Pronunciation\tTrue\tBroad\t3\n"
    "eng_latn_us_broad.tsv\teng\tEnglish\tEnglish\tLatin\tUS, General American\tFalse\tBroad\t3\n"
    "fra_latn_broad.tsv\tfra\tFrench\tFrench\tLatin\t\tFalse\tBroad\t3\n"
    "por_latn_po_broad.tsv\tpor\tPortuguese\tPortuguese\tLatin\tPortugal\tFalse\tBroad\t1\n"
    "por_latn_bz_broad.tsv\tpor\tPortuguese\tPortuguese\tLatin\tBrazil\tFalse\tBroad\t1\n"
    "rus_cyrl_narrow.tsv\trus\tRussian\tRussian\tCyrillic\t\tFalse\tNarrow\t1\n"
    "vie_latn_hanoi_broad.tsv\tvie\tVietnamese\tVietnamese\tLatin\tHà Nội\tFalse\tBroad\t1\n"
    "vie_latn_saigon_broad.tsv\tvie\tVietnamese\tVietnamese\tLatin\tSaigon\tFalse\tBroad\t1\n"
)
TSVS = {
    "eng_latn_uk_broad.tsv": "rock\tɹ ɒ k\nSouthern\ts ʌ ð ə n\ndistrict\td ɪ s t ɹ ɪ k t\nParish\tp æ ɹ ɪ ʃ\n"
                             "crooked\tk ɹ ʊ k ɪ d\ncrooked\tk ɹ ʊ k t\nisland\taɪ l ə n d\n"
                             "Side\ts iː d e ɪ\nside\ts a ɪ d\nNorth\tn ɔː θ\n",
    "eng_latn_us_broad.tsv": "rock\tɹ ɑ k\nSound\ts a ʊ n d\nAndrew\tæ n d ɹ u\n",
    "fra_latn_broad.tsv": "région\tʁ e ʒ j ɔ̃\ndu\td y\nSud\ts y d\n",
}


def entry(title, pageid, revid, rendered):
    return {"wiki": "enwiktionary", "title": title, "pageid": pageid, "revid": revid, "rendered": rendered}


ENTRIES = {
    "rock": entry("rock", 1, 11, "== English ==\n=== Pronunciation ===\n"
                                 "* (Received Pronunciation) IPA(key): /ɹɒk/\n* (General American) IPA(key): /ɹɑk/"),
    "Sound": entry("Sound", 2, 12, "== English ==\n* (General American) IPA(key): /saʊnd/"),
    "Southern": entry("Southern", 3, 13, "== English ==\n* (Received Pronunciation or non-rhotic) IPA(key): /ˈsʌð.ən/\n"
                                         "* (General American, rhotic) IPA(key): /ˈsʌð.ɚn/"),
    "district": entry("district", 4, 14, "== English ==\n* enPR: dĭs′trĭkt, IPA(key): /ˈdɪstɹɪkt/\n"
                                         "* (nonstandard, obsolete) IPA(key): /ˈdiːstɹɪkt/[1]\n== French ==\n"
                                         "* IPA(key): /dis.tʁikt/"),
    "crooked": entry("crooked", 5, 15, "== English ==\n=== Etymology 1 ===\n* IPA(key): /ˈkɹʊkɪd/\n"
                                       "=== Etymology 2 ===\n* IPA(key): /kɹʊkt/"),
    "island": entry("island", 6, 16, "== English ==\n* IPA(key): /ˈaɪlənd/"),
    "Andrew": entry("Andrew", 7, 17, "== English ==\n* (US) IPA(key): /ˈændɹu/"),
    "région": entry("région", 8, 18, "== French ==\n* IPA(key): /ʁe.ʒjɔ̃/"),
    "du": entry("du", 9, 19, "== French ==\n* IPA(key): /dy/"),
    "Sud": entry("Sud", 10, 20, "== French ==\n* IPA(key): /syd/"),
    "Side": entry("Side", 21, 31, "== English ==\n* (Received Pronunciation) IPA(key): /ˈsiː.deɪ/"),
    "side": entry("side", 22, 32, "== English ==\n* IPA(key): /saɪd/"),
    "North": entry("North", 23, 33, "== English ==\n* IPA(key): /nɔːθ/"),
}


@pytest.fixture
def world(tmp_path):
    import json

    from src import wikipedia

    dest, store = tmp_path / "wikipron", tmp_path / "wikipedia"
    (dest / "tsv").mkdir(parents=True)
    (dest / "summary.tsv").write_text(SUMMARY, encoding="utf-8")
    for name, body in TSVS.items():
        (dest / "tsv" / name).write_text(body, encoding="utf-8")
    (store / "enwiktionary").mkdir(parents=True)
    rows = []
    for head, rec in ENTRIES.items():
        file = f"enwiktionary/{rec['pageid']}.json"
        (store / file).write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        rows.append({"headword": head, "wiki": "enwiktionary", "pageid": rec["pageid"], "revid": rec["revid"],
                     "file": file, "status": "stored", "checked": "2026-10-20"})
    wikipedia.write_tsv(dest / wikipron.ENTRIES, wikipron.ENTRY_COLUMNS, rows)
    wikipron._TABLES.clear()
    yield dest, store
    wikipron._TABLES.clear()


def test_english_takes_the_uk_file_and_the_us_only_where_no_uk_line_exists(world):
    dest, _ = world
    srcs, why = wikipron.sources_for("English", "BHS", dest)
    assert why == "" and [s.file for s in srcs] == ["eng_latn_uk_broad.tsv", "eng_latn_us_broad.tsv"]
    assert wikipron.lookup("Rock", srcs, dest).source.variety == "UK"          # first letter lowered
    assert wikipron.lookup("Rock", srcs, dest).headword == "rock"
    assert wikipron.lookup("Sound", srcs, dest).source.variety == "US"         # no UK line at all
    assert wikipron.lookup("Nowhere", srcs, dest) is None


def test_which_file_a_language_takes(world):
    dest, _ = world
    assert [s.file for s in wikipron.sources_for("Portuguese", "CPV", dest)[0]] == ["por_latn_po_broad.tsv"]
    assert [s.file for s in wikipron.sources_for("Portuguese", "BRA", dest)[0]] == ["por_latn_bz_broad.tsv"]
    assert [s.file for s in wikipron.sources_for("Russian", "RUS", dest)[0]] == ["rus_cyrl_narrow.tsv"]
    assert wikipron.sources_for("Vietnamese", "VNM", dest)[0] == []           # dialects, none ruled
    assert wikipron.sources_for("Tok Pisin", "PNG", dest)[0] == []


def test_the_entry_must_confirm_the_line_on_the_right_variety(world):
    dest, _ = world
    srcs, _ = wikipron.sources_for("English", "BHS", dest)
    got, why = wikipron.confirm(ENTRIES["rock"], wikipron.lookup("Rock", srcs, dest))
    assert why == "" and got.ipa == "/ɹɒk/" and got.cite == "wiki:enwiktionary:1@11" and got.variety == "UK"
    got, _ = wikipron.confirm(ENTRIES["district"], wikipron.lookup("District", srcs, dest))
    assert got.ipa == "/ˈdɪstɹɪkt/"                      # IPA(key) is no label; the obsolete line is left out
    got, _ = wikipron.confirm(ENTRIES["Sound"], wikipron.lookup("Sound", srcs, dest))
    assert got.ipa == "/saʊnd/" and got.variety == "US"


def test_an_unconfirmed_word_is_refused(world):
    dest, _ = world
    srcs, _ = wikipron.sources_for("English", "BHS", dest)
    hit = wikipron.lookup("Rock", srcs, dest)
    changed = entry("rock", 1, 99, "== English ==\n* (Received Pronunciation) IPA(key): /ɹɔk/")
    got, why = wikipron.confirm(changed, hit)
    assert got is None and "not WikiPron's" in why
    got, why = wikipron.confirm(entry("Rock", 1, 11, ENTRIES["rock"]["rendered"]), hit)
    assert got is None and "exact headword" in why                       # another title is another entry
    got, why = wikipron.confirm(ENTRIES["crooked"], wikipron.lookup("Crooked", srcs, dest))
    assert got is None and "different pronunciations" in why             # a heteronym is never guessed
    assert wikipron.confirm({}, hit)[0] is None


def test_a_type_word_the_card_keeps_is_left_out_unless_the_rest_is_an_adjective():
    assert wikipron.spoken("Saint Andrew Parish", "English") == ("Saint Andrew", "Parish", False)
    assert wikipron.spoken("Southern District", "English") == ("Southern District", "", True)
    assert wikipron.spoken("Région du Sud", "French") == ("Région du Sud", "", True)
    assert wikipron.spoken("Rock Sound", "English") == ("Rock Sound", "", False)


def rows_for(*rows):
    return [{"code": c, "placeOri": p, "capitalOri": k, "placeIPA": pi, "capitalIPA": ki, "language": lang}
            for c, p, k, pi, ki, lang in rows]


def test_every_word_or_nothing(world):
    dest, store = world
    rows = rows_for(
        ("BWA.15_1", "Southern District", "", "", "", "English"),
        ("BHS.30_1", "", "Rock Sound", "", "", "English"),
        ("BHS.10_1", "Crooked Island", "", "", "", "English"),
        ("BHS.99_1", "Rock Nowhere", "", "", "", "English"),
        ("CMR.10_1", "Région du Sud", "", "", "", "French / English"),
        ("JAM.6_1", "Saint Andrew Parish", "", "", "", "English"),
        ("XXX.1_1", "Rock", "", "", "", "English"),
    )
    halves, _ = wikipron.halves_to_join(rows, dest)
    wikipron.confirm_halves(halves, dest, store)
    writes = {(w.code, w.field): w for w in wikipron.plan_fill(rows, halves, "2026-10-20")}
    assert writes[("BWA.15_1", "placeIPA")].value == "/ˈsʌð.ən ˈdɪstɹɪkt/"
    assert writes[("BHS.30_1", "capitalIPA")].value == "/ɹɒk saʊnd/"          # UK rock, US Sound
    assert writes[("CMR.10_1", "placeIPA")].value == "/ʁe.ʒjɔ̃ dy syd/"
    assert ("BHS.10_1", "placeIPA") not in writes          # crooked is a heteronym: nothing written
    assert ("BHS.99_1", "placeIPA") not in writes          # one word not indexed: nothing written
    assert ("XXX.1_1", "placeIPA") not in writes           # one word is no join
    assert ("JAM.6_1", "placeIPA") not in writes           # Saint is not indexed here
    why = writes[("BWA.15_1", "placeIPA")].whys[0]
    assert "Southern wiki:enwiktionary:3@13" in why and "District (as district) wiki:enwiktionary:4@14" in why
    assert "WikiPron v2.2.0 (d282e848) as the index" in why and ";;" not in why


def test_a_homograph_is_never_joined(world):
    dest, store = world
    rows = rows_for(("CYM.6_1", "North Side", "", "", "", "English"),       # Side, the Turkish town
                    ("XXX.2_1", "North Rock", "", "", "", "English"))
    halves, _ = wikipron.halves_to_join(rows, dest)
    wikipron.confirm_halves(halves, dest, store)
    writes = {w.code: w.value for w in wikipron.plan_fill(rows, halves, "2026-10-20")}
    assert writes == {"XXX.2_1": "/nɔːθ ɹɒk/"}
    side = [w for h in halves if h.code == "CYM.6_1" for w in h.words if w.word == "Side"][0]
    assert "homograph" in side.why_not
    assert wikipron.word_refusal(wikipron.Word("I")) and wikipron.word_refusal(wikipron.Word("II"))


def test_a_half_is_labelled_and_merged_beside_the_half_already_there(world):
    dest, store = world
    rows = rows_for(("CMR.9_1", "Région du Sud / South Region", "", "English : /saʊθ/", "", "French / English"))
    halves, _ = wikipron.halves_to_join(rows, dest)
    wikipron.confirm_halves(halves, dest, store)
    (w,) = wikipron.plan_fill(rows, halves, "2026-10-20")
    assert w.value == "French : /ʁe.ʒjɔ̃ dy syd/ - English : /saʊθ/"
    assert w.whys[0].startswith("the French half joined word by word 2026-10-20 from placeOri")
