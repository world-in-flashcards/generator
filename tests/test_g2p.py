"""Rule-derived IPA (src/g2p.py, adopted 2026-10-19 by Jens Nordmark (@nordmarj)).

The regression is the measurement itself: every sourced IPA in the four languages, frozen in
`tests/g2p_pairs.tsv`, must keep matching at least as often as when the rules were adopted - a
rule change that lowers a language's rate fails here, whatever it was meant to fix."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from src import g2p

PAIRS = Path(__file__).with_name("g2p_pairs.tsv")
EXACT_AT_ADOPTION = {"Spanish": 764, "Macedonian": 44, "Azerbaijani": 39, "Swahili": 8}


def _pairs():
    with PAIRS.open(encoding="utf-8", newline="") as fh:
        rows = [r for r in csv.reader(fh, delimiter="\t") if r and not r[0].startswith("#")]
    header = rows[0]
    return [dict(zip(header, r)) for r in rows[1:]]


def _measure():
    uniq = {}
    for p in _pairs():
        lang, name, country = p["language"], p["name"], p["country"]
        spoken = g2p.without_type_word(lang, name)
        if g2p.refusal(lang, spoken, country):
            continue
        uniq[(lang, name, p["sourced"])] = any(
            g2p.matches(p["sourced"], g2p.transcribe(lang, n, country), lang) for n in {name, spoken})
    out = {}
    for (lang, _, _), ok in uniq.items():
        hit, n = out.get(lang, (0, 0))
        out[lang] = (hit + ok, n + 1)
    return out


def test_no_language_matches_fewer_sourced_names_than_at_adoption():
    measured = _measure()
    for lang, floor in EXACT_AT_ADOPTION.items():
        hit, n = measured[lang]
        assert hit >= floor, f"{lang}: {hit} of {n} exact, {floor} at adoption"


def test_measured_is_what_the_why_quotes():
    measured = _measure()
    for lang, (rate, n) in g2p.MEASURED.items():
        hit, total = measured[lang]
        assert total == n
        assert f"{round(100 * EXACT_AT_ADOPTION[lang] / n)}%" == rate


# --- the guard ---------------------------------------------------------------------------------

@pytest.mark.parametrize("name,country", [
    ("Oaxaca", "MEX"), ("Xalapa", "MEX"), ("México", "MEX"), ("Tlaxcala", "MEX"),
    ("Mexicali", "MEX"), ("Quetzaltenango", "GTM"),
    ("Bluefields", "NIC"), ("St. John's", "ATG"), ("Sancti Spíritus", "CUB"), ("Puerto Montt", "CHL"),
    ("Annobón", "GNQ"), ("Comarca Ngäbe-Buglé", "PAN"), ("Kié-Ntem", "GNQ"), ("Pucallpa", "PER"),
    ("Áncash", "PER"), ("Gaigirgordub", "PAN"), ("Sieyic", "PAN"), ("Djibloho", "GNQ"), ("Escuintla", "GTM"),
])
def test_the_spanish_guard_refuses(name, country):
    assert g2p.derive("Spanish", name, country) is None


def test_x_outside_mesoamerica_is_ks():
    assert g2p.derive("Spanish", "Extremadura", "ESP") == "/ekstɾemaˈduɾa/"


@pytest.mark.parametrize("country", ["KEN", "UGA", "COD"])
def test_swahili_is_derived_in_tanzania_only(country):
    assert g2p.derive("Swahili", "Kaunti ya Kajiado", country) is None
    assert g2p.derive("Swahili", "Lindi", country) is None
    assert g2p.derive("Swahili", "Lindi", "TZA") == "/ˈlindi/"


def test_a_loanword_republic_is_refused():
    assert g2p.derive("Azerbaijani", "Naxçıvan Muxtar Respublikası", "AZE") is None


def test_only_the_four_languages():
    assert g2p.derive("Italian", "Milano", "ITA") is None
    assert g2p.refusal("Turkish", "Ankara", "TUR")


# --- each language's rules -------------------------------------------------------------------------

@pytest.mark.parametrize("name,country,ipa", [
    ("Provincia de Las Tunas", "CUB", "/las ˈtunas/"),          # type word left out; las unstressed
    ("Zaragoza", "ESP", "/θaɾaˈɡoθa/"),                          # distinción in Spain
    ("Zaragoza", "MEX", "/saɾaˈɡosa/"),                          # seseo in the Americas
    ("Rincón", "PRI", "/rinˈkon/"),                              # written accent; initial trill
    ("Las Marías", "PRI", "/las maˈɾias/"),                      # stressed í is a nucleus, intervocalic tap
    ("Valladolid", "ESP", "/baʝadoˈlid/"),                       # final consonant: last syllable
    ("Chihuahua", "CHL", "/tʃiˈwawa/"),                          # hu + vowel is /w/
    ("Departamento Central", "PRY", "/depaɾtaˈmento senˈtɾal/"),  # an adjective keeps its type word
    ("Provincia de La Pampa", "ARG", "/la ˈpampa/"),            # the article is part of the name
    ("Mérida (Venezuela)", "VEN", "/ˈmeɾida/"),                  # a qualifier is never pronounced
    ("Departamento del Atlántico", "COL", "/aˈtlantiko/"),       # Spanish tl is not Nahuatl tl
    ("Adjuntas", "PRI", "/adˈxuntas/"),                          # nor is a Spanish dj
])
def test_spanish(name, country, ipa):
    assert g2p.derive("Spanish", name, country) == ipa


@pytest.mark.parametrize("name,ipa", [
    ("Кавадарци", "/kaˈvadartsi/"),       # antepenultimate
    ("Струга", "/ˈstruɡa/"),
    ("Општина Велес", "/ˈvɛlɛs/"),        # type word left out
    ("Ѓорче Петров", "/ˈɟɔrtʃɛ ˈpɛtrɔf/"),  # final devoicing
    ("Брвеница", "/br̩ˈvɛnitsa/"),          # syllabic r counts for the antepenult
    ("Маврово и Ростуше", "/ˈmavrɔvɔ i ˈrɔstuʃɛ/"),
])
def test_macedonian(name, ipa):
    assert g2p.derive("Macedonian", name, "MKD") == ipa


@pytest.mark.parametrize("name,ipa", [
    ("Bakı", "/bɑˈcɯ/"),
    ("Şuşa rayonu", "/ʃuˈʃɑ/"),           # the kept type word is not pronounced, so has no stress to get wrong
    ("İmişli", "/imiʃˈli/"),
    ("Gəncə", "/ɟænˈdʒæ/"),
    ("Saatlı rayonu", "/sɑːtˈlɯ/"),      # a doubled vowel is long; no tl onset
])
def test_azerbaijani(name, ipa):
    assert g2p.derive("Azerbaijani", name, "AZE") == ipa


@pytest.mark.parametrize("name,ipa", [
    ("Mkoa wa Tanga", "/ˈtaŋɡa/"),        # nasal + g stays two phonemes; type word left out
    ("Mtwara", "/m̩ˈtwara/"),              # syllabic m
    ("Mbeya", "/ˈmbeja/"),                # m before b is no syllable
    ("Dar es Salaam", "/ˈdar ˈes saˈlaam/"),
])
def test_swahili(name, ipa):
    assert g2p.derive("Swahili", name, "TZA") == ipa


def test_deterministic():
    assert g2p.derive("Spanish", "Bajo Nuevo", "COL") == g2p.derive("Spanish", "Bajo Nuevo", "COL") == "/ˈbaxo ˈnwebo/"
