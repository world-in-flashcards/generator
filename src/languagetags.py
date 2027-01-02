"""The language of each part of a native name, as the tag a page marks it with (BCP 47).

A native field writes a name in up to three languages, its parts between " / "; the note's ``language`` names the
languages. **Part 1 is not always language 1** (`RULES.md`, "Native names"): a name is not written in English where
another language is named, and one spelled alike in two languages is written once. So :func:`tags` matches the parts to
the languages in their order, by the script of each part, and **a part it cannot be certain of has no tag**: a page
without one is read as before, a wrong one is read wrongly.
"""

from __future__ import annotations

import unicodedata
from itertools import combinations

SEPARATOR = " / "

#: ``language | tag | scripts``, a script by the first word of its letters' Unicode names. A language of two scripts has
#: a row for each, the tag naming the script that the language alone does not imply. ``-`` is a language without a code
#: of its own: a code of a wider group or of a neighbour would be a guess.
_TABLE = """
Abkhaz | ab | CYRILLIC
Acehnese | ace | LATIN
Adyghe | ady | CYRILLIC
Afar | aa | LATIN
Afrikaans | af | LATIN
Albanian | sq | LATIN
Altai | alt | CYRILLIC
Amharic | am | ETHIOPIC
Arabic | ar | ARABIC
Armenian | hy | ARMENIAN
Assamese | as | BENGALI
Auregnais | - | LATIN
Avar | av | CYRILLIC
Aymara | ay | LATIN
Azerbaijani | az | LATIN
Bambara | bm | LATIN
Bambara | bm-Nkoo | NKO
Bashkir | ba | CYRILLIC
Basque | eu | LATIN
Belarusian | be | CYRILLIC
Bengali | bn | BENGALI
Bislama | bi | LATIN
Boro | brx | DEVANAGARI
Bosnian | bs | LATIN
Bosnian | bs-Cyrl | CYRILLIC
Bulgarian | bg | CYRILLIC
Burmese | my | MYANMAR
Buryat | bua | CYRILLIC
Cantonese | zh-Hant | CJK
Catalan | ca | LATIN
Chamorro | ch | LATIN
Chechen | ce | CYRILLIC
Chhattisgarhi | hne | DEVANAGARI
Chuvash | cv | CYRILLIC
Comorian | - | LATIN
Cook Islands Māori | rar | LATIN
Crimean Tatar | crh-Cyrl | CYRILLIC
Crimean Tatar | crh-Latn | LATIN
Croatian | hr | LATIN
Czech | cs | LATIN
Danish | da | LATIN
Dari | prs | ARABIC
Dutch | nl | LATIN
Dzongkha | dz | TIBETAN
English | en | LATIN
Erzya | myv | CYRILLIC
Estonian | et | LATIN
Faroese | fo | LATIN
Fijian | fj | LATIN
Filipino | fil | LATIN
Finnish | fi | LATIN
French | fr | LATIN
Fula | ff | LATIN
Gagauz | gag | LATIN
Galician | gl | LATIN
Garo | grt-Latn | LATIN
Georgian | ka | GEORGIAN
German | de | LATIN
Greek | el | GREEK
Greenlandic | kl | LATIN
Guarani | gn | LATIN
Guernésiais | nrf | LATIN
Gujarati | gu | GUJARATI
Haitian Creole | ht | LATIN
Harari | har | ETHIOPIC
Hausa | ha | LATIN
Hawaiian | haw | LATIN
Hebrew | he | HEBREW
Hindi | hi | DEVANAGARI
Hiri Motu | ho | LATIN
Hungarian | hu | LATIN
Icelandic | is | LATIN
Ilocano | ilo | LATIN
Indonesian | id | LATIN
Ingush | inh | CYRILLIC
Inuktitut | iu | CANADIAN
Irish | ga | LATIN
Italian | it | LATIN
Japanese | ja | CJK HIRAGANA KATAKANA
Javanese | jv-Java | JAVANESE
Jèrriais | nrf | LATIN
Kabardian | kbd | CYRILLIC
Kalmyk Oirat | xal | CYRILLIC
Kannada | kn | KANNADA
Karachay-Balkar | krc | CYRILLIC
Karakalpak | kaa-Latn | LATIN
Kashmiri | ks | ARABIC
Kazakh | kk | CYRILLIC
Khakas | kjh | CYRILLIC
Khasi | kha | LATIN
Khmer | km | KHMER
Khortha | - | DEVANAGARI
Kinyarwanda | rw | LATIN
Kiribati | gil | LATIN
Kirundi | rn | LATIN
Kokborok | trp | LATIN
Kokborok | trp-Beng | BENGALI
Komi | kv | CYRILLIC
Konkani | kok | DEVANAGARI
Korean | ko | HANGUL
Kurdish | ku-Arab | ARABIC
Kurdish | ku | LATIN
Kyrgyz | ky | CYRILLIC
Lao | lo | LAO
Latvian | lv | LATIN
Lisu | lis | LISU
Lithuanian | lt | LATIN
Lule Sámi | smj | LATIN
Luxembourgish | lb | LATIN
Macedonian | mk | CYRILLIC
Malagasy | mg | LATIN
Malay | ms | LATIN
Malayalam | ml | MALAYALAM
Maldivian | dv | THAANA
Maltese | mt | LATIN
Mandarin Chinese | zh-Hans | CJK
Manx | gv | LATIN
Marathi | mr | DEVANAGARI
Marshallese | mh | LATIN
Meadow Mari | mhr | CYRILLIC
Meitei | mni-Mtei | MEETEI
Mizo | lus | LATIN
Moksha | mdf | CYRILLIC
Moldovan | ro-Cyrl | CYRILLIC
Mongolian | mn | CYRILLIC
Mongolian | mn-Mong | MONGOLIAN
Montenegrin | cnr | LATIN
Mooré | mos | LATIN
Māori | mi | LATIN
Nauruan | na | LATIN
Ndebele | nd | LATIN
Nepali | ne | DEVANAGARI
Niuean | niu | LATIN
Norfuk | pih | LATIN
Northern Ndebele | nd | LATIN
Northern Sotho | nso | LATIN
Northern Sámi | se | LATIN
Norwegian | no | LATIN
Nuosu | ii | YI
Occitan | oc | LATIN
Odia | or | ORIYA
Oromo | om | LATIN
Ossetian | os | CYRILLIC
Palauan | pau | LATIN
Papiamento | pap | LATIN
Pashto | ps | ARABIC
Persian | fa | ARABIC
Pitkern | pih | LATIN
Polish | pl | LATIN
Portuguese | pt | LATIN
Pukapukan | pkp | LATIN
Punjabi | pa | GURMUKHI
Quechua | qu | LATIN
Romani | rom | LATIN
Romanian | ro | LATIN
Romansh | rm | LATIN
Rotuman | rtm | LATIN
Russian | ru | CYRILLIC
Samoan | sm | LATIN
Sango | sg | LATIN
Sanskrit | sa | DEVANAGARI
Scots | sco | LATIN
Scottish Gaelic | gd | LATIN
Sercquiais | - | LATIN
Serbian | sr | CYRILLIC
Serbian | sr-Latn | LATIN
Seychellois Creole | crs | LATIN
Shona | sn | LATIN
Sidama | sid | LATIN
Sikkimese Bhutia | sip | TIBETAN
Sindhi | sd | ARABIC
Sinhala | si | SINHALA
Slovak | sk | LATIN
Slovene | sl | LATIN
Somali | so | LATIN
Sonsorolese | sov | LATIN
Sotho | st | LATIN
Southern Ndebele | nr | LATIN
Southern Sámi | sma | LATIN
Spanish | es | LATIN
Standard Moroccan Amazigh | zgh | TIFINAGH
Swahili | sw | LATIN
Swazi | ss | LATIN
Swedish | sv | LATIN
Tai Lue | khb | NEW
Tai Nuea | tdd | TAI
Taiwanese Mandarin | zh-Hant | CJK
Tajik | tg | CYRILLIC
Tamazight | - | TIFINAGH LATIN
Tamil | ta | TAMIL
Tatar | tt | CYRILLIC
Telugu | te | TELUGU
Tetun | tet | LATIN
Thai | th | THAI
Tibetan | bo | TIBETAN
Tigrinya | ti | ETHIOPIC
Tobian | tox | LATIN
Tok Pisin | tpi | LATIN
Tokelauan | tkl | LATIN
Tongan | to | LATIN
Tswana | tn | LATIN
Turkish | tr | LATIN
Turkmen | tk | LATIN
Tuvaluan | tvl | LATIN
Tuvan | tyv | CYRILLIC
Udmurt | udm | CYRILLIC
Ukrainian | uk | CYRILLIC
Urdu | ur | ARABIC
Uyghur | ug | ARABIC
Uzbek | uz | LATIN
Valencian | ca-valencia | LATIN
Venda | ve | LATIN
Vietnamese | vi | LATIN
Wayuu | guc | LATIN
Welsh | cy | LATIN
West Frisian | fy | LATIN
Xhosa | xh | LATIN
Yakut | sah | CYRILLIC
Yi | - | YI
Yoruba | yo | LATIN
Zhuang | za | LATIN
Zulu | zu | LATIN
"""
#: Han letterforms differ by territory, and a font goes by the tag.
TERRITORIES = {"HKG": "zh-Hant-HK", "MAC": "zh-Hant-MO"}


def _rows() -> dict[str, list[tuple[str, frozenset[str]]]]:
    out: dict[str, list[tuple[str, frozenset[str]]]] = {}
    for line in _TABLE.strip().splitlines():
        language, tag, scripts = line.split(" | ")
        out.setdefault(language, []).append((tag.strip("-"), frozenset(scripts.split())))
    return out


LANGUAGES = _rows()


def scripts(text: str) -> frozenset[str]:
    """The scripts of a text's letters; a letter shared by all of them (the ʻokina, a tone mark) is none."""
    return frozenset(unicodedata.name(char, "?").split()[0] for char in text
                     if unicodedata.category(char) in ("Lu", "Ll", "Lt", "Lo"))


def _tag(language: str, part: str) -> str | None:
    """The tag of ``language`` in the script of ``part``, empty for a language without one; None where ``part`` cannot be
    in it."""
    return next((tag for tag, written in LANGUAGES[language] if scripts(part) <= written), None)


def tags(name: str, language: str, territory: str = "", places: int = 1) -> list[str]:
    """One tag for each part of ``name``, empty where the language is not certain or has no code.

    ``language`` is the note's own field; a language the table does not hold raises ``KeyError``. ``places`` is how many
    places the name names: the parts of `Leh / Kargil` are two cities in one language, not one city in two."""
    if not name:
        return []
    parts, languages = name.split(SEPARATOR), language.split(SEPARATOR) if language else []
    if unknown := [spoken for spoken in languages if spoken not in LANGUAGES]:
        raise KeyError(f"no tag for {', '.join(unknown)}")
    own = [spoken for spoken in languages if spoken != "English"] or languages
    if len(parts) == places > 1 or len(languages) == 1:
        # Every part is in one language: it must be the only one the script leaves.
        fit = [[spoken for spoken in own if _tag(spoken, part) is not None] for part in parts]
        chosen = [found[0] if len(found) == 1 else None for found in fit]
    elif places > 1 and len(parts) == places * len(own):
        # Each place in turn, in each language: the two names of Kotte, then the two of Colombo.
        chosen = [spoken if _tag(spoken, part) is not None else None for spoken, part in zip(own * places, parts)]
    else:
        # In order, English only where the parts are too many or too foreign without it.
        for among in (own, languages):
            ways = [way for way in combinations(among, len(parts)) if None not in map(_tag, way, parts)]
            if ways:
                break
        if len(parts) == 1:         # spelled alike in each, so the first stands for all
            ways = ways[:1]
        chosen = [each[0] if len(set(each)) == 1 else None for each in zip(*ways)] or [None] * len(parts)
    found = [_tag(spoken, part) if spoken else "" for spoken, part in zip(chosen, parts)]
    return [TERRITORIES.get(territory, tag) if tag.startswith("zh") else tag for tag in found]
