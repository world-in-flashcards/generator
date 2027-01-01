"""A quotation from Wikipedia as a reader of the article sees it, its wiki markup turned into text.

The tables quote an article's source word for word, markup included, so that a quotation can be checked against the stored
page. The website shows the same quotation plain (ruled 2027-01-01 by Jens Nordmark (@nordmarj))::

    the maximum depth, reached in the [[Okinawa Trough]], is {{convert|2716|m|ft}}
    the maximum depth, reached in the Okinawa Trough, is 2716 m

**Nothing is invented and nothing is lost**:

- a template is turned into text only where :data:`TEMPLATES` knows its reading and every part of it is understood;
  any other stands as written, code and all;
- a measure is given in the source's own unit alone, as the source writes the number;
- a footnote's text, which the article prints below the page, follows in brackets: ``[note: ...]``;
- a quotation often begins or ends inside markup. A link cut short is its text; a template cut short is read only where
  what is missing could not change the text (:data:`CUT`); the rest stands as written;
- a quotation without markup, and one that would come out empty, is returned as it is.

A language is named in English, whatever the article's own language, since the website is in English.
"""
from __future__ import annotations

import functools
import html
import re
import unicodedata
from collections.abc import Callable
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

import pycountry

#: What a quotation with markup holds at least one of.
_MARKUP = re.compile(r"\[\[|\]\]|\{\{|\}\}|''|</?[a-z]|<!--|&#?\w+;|\[(?:https?:)?//", re.I)

_NOTE_TAGS = r"<ref\b[^>]*/\s*>|<ref\b[^>]*>.*?(?:</ref\s*>|\Z)|<ref\b[^>]*\Z"
_TOKEN = re.compile(
    r"(?P<hidden><!--.*?(?:-->|\Z)|<nowiki\s*/>|" + _NOTE_TAGS + r")"
    r"|<nowiki>(?P<literal>.*?)</nowiki>"
    r"|(?P<note_end></ref\s*>)"
    r"|(?P<line><br\b[^<>]*>)"
    r"|<(?P<raised>sup|sub)>(?P<digits>[^<>]*)</(?P=raised)>"
    r"|(?P<tag></?(?:small|big|sup|sub|span|div|center|abbr|nobr|i|b|u|s)\b[^<>]*>)"
    r"|(?P<quotes>'{2,})"
    r"|(?P<entity>&(?:\#\d+|\#x[0-9a-f]+|[a-z]\w*);)"
    r"|(?P<template>\{\{)|(?P<link>\[\[)|(?P<link_end>\]\])|(?P<template_end>\}\})"
    r"|\[(?:https?:)?//[^\s\[\]]+(?:\s+(?P<label>[^\[\]]*))?\]", re.S | re.I)

_BRACKETS = re.compile(r"<nowiki>.*?</nowiki>|<!--.*?-->|\{\{|\}\}|\[\[|\]\]", re.S | re.I)
_RAISED = str.maketrans("0123456789+-−n", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻ⁿ")
_LOWERED = str.maketrans("0123456789+-−", "₀₁₂₃₄₅₆₇₈₉₊₋₋")
_PICTURE = re.compile(r"[^:|]+:[^|]*\.(?:svg|png|jpe?g|gif|webp|tiff?|og[gav]|wav|webm)\s*", re.I)
_PICTURE_OPTION = re.compile(r"\s*(?:\d*x?\d+\s*px|thumb|thumbnail|mini|miniatur|frame|framed|frameless|border|left|right|center|"
                             r"none|baseline|middle|sub|super|top|bottom|upright.*|\w+\s*=.*|)\s*", re.I | re.S)
_CATEGORY = re.compile(r"\s*category\s*:", re.I)


class Unread(Exception):
    """A template whose reading is not known for certain: it stands as written."""


# ---------------------------------------------------------------------------- languages

#: What English Wikipedia calls a language, where the ISO 639 name is another, a formal one or missing.
_LANGUAGES = {
    "ab": "Abkhaz", "ace": "Acehnese", "av": "Avar", "ber": "Berber", "bua": "Buryat", "ca-valencia": "Valencian",
    "de-at": "Austrian German", "de-ch": "Swiss Standard German", "dv": "Dhivehi", "el": "Greek", "en-au": "Australian English",
    "es-419": "Latin American Spanish", "fr-ca": "Canadian French", "fy": "West Frisian", "ht": "Haitian Creole",
    "kaa": "Karakalpak", "kj": "Kwanyama", "kl": "Greenlandic", "ky": "Kyrgyz", "lus": "Mizo", "may": "Malay",
    "mey": "Hassaniya Arabic", "mfe": "Mauritian Creole", "mi": "Māori", "mni": "Meitei", "na": "Nauruan", "nah": "Nahuatl",
    "or": "Odia", "pa": "Punjabi", "ps": "Pashto", "pt-br": "Brazilian Portuguese", "pt-pt": "European Portuguese",
    "rus": "Russian", "sv-fi": "Finland Swedish", "tkl": "Tokelauan", "to": "Tongan", "trp": "Kokborok", "tyv": "Tuvan",
    "ug": "Uyghur", "yua": "Yucatec Maya",
}


@functools.lru_cache(maxsize=None)
def language(code: str) -> str:
    """A language's English name by its tag; a tag that names none is unread."""
    tag = code.strip().lower()
    base = tag.partition("-")[0]
    if not re.fullmatch(r"[a-z]{2,3}(?:-[a-z0-9-]+)?", tag) or base == "und":
        raise Unread(code)
    for known in (tag, base):
        if known in _LANGUAGES:
            return _LANGUAGES[known]
    found = pycountry.languages.get(**{f"alpha_{len(base)}": base})
    if found is None:
        raise Unread(code)
    return re.sub(r"\s*\(.*\)", "", found.name)


# ---------------------------------------------------------------------------- a template's parts

class Call:
    """One template as it is used: its parts read as text, and whether the quotation's end cut it short."""

    def __init__(self, parts: list[str], cut: bool = False):
        self.cut, self.named, self.plain = cut, {}, []
        numbered: dict[int, str] = {}
        for part in parts:
            if match := re.match(r"\s*([\w -]*?)\s*=(.*)\Z", part, re.S):
                key, value = match.groups()
                if re.fullmatch(r"[1-9]", key):        # "3=text" stands in the third place
                    numbered[int(key) - 1] = value
                else:
                    self.named[key.lower()] = value
            else:
                self.plain.append(part)
        for at, value in sorted(numbered.items()):
            self.plain += [""] * (at + 1 - len(self.plain))
            self.plain[at] = value or self.plain[at]

    def arg(self, at: int) -> str:
        """The plain part at ``at`` (from 0) as text, empty where there is none."""
        return _text(self.plain[at]).strip() if at < len(self.plain) else ""

    def args(self, start: int = 0) -> list[str]:
        """The plain parts from ``start`` on that hold text."""
        return [text for at in range(start, len(self.plain)) if (text := self.arg(at))]

    def get(self, *names: str) -> str:
        return next((text for name in names if (text := _text(self.named.get(name, "")).strip())), "")

    def only(self, *names: str) -> None:
        """Refuse a named part that is neither one of ``names`` nor known to change no word (:data:`_SILENT`)."""
        if unknown := [name for name, value in self.named.items() if value.strip() and name not in names and name not in _SILENT]:
            raise Unread(", ".join(unknown))

    def at_most(self, count: int) -> None:
        if len(self.args(count)):
            raise Unread(f"more than {count} parts")


#: Named parts that set a look, a link, a sound file or a footnote's group, never a word of the text.
_SILENT = {"abbr", "adj", "attribution", "audio", "ayuda", "class", "color", "cat", "disp", "df", "engvar", "first", "float",
           "group", "help", "italic", "italics", "lang", "lead", "link", "links", "lk", "longname", "name", "nobold", "order", "paren",
           "rtl", "sigfig", "size", "small", "sortable", "sp", "spell", "style", "tondatei", "translit-std"}


def _joined(parts: list[str], between: str = ", ") -> str:
    return between.join(part for part in parts if part)


def _literally(meaning: str) -> str:
    return f"lit. '{meaning}'" if meaning else ""


def _shown(call: Call) -> str:
    """A template that only sets a look: its one part."""
    call.only()
    call.at_most(1)
    return call.arg(0)


def _nothing(call: Call) -> str:
    """A template that prints no word: an anchor, a sort key, a small picture, a footnote's mark."""
    return ""


def _always(text: str) -> Callable[[Call], str]:
    return lambda call: text


def _part(at: int, most: int | None = None) -> Callable[[Call], str]:
    """A template that prints the plain part ``at`` and, before it, only what prints no word."""
    def read(call: Call) -> str:
        call.only()
        call.at_most(most or at + 1)
        return call.arg(at)
    return read


def _list(between: str) -> Callable[[Call], str]:
    def read(call: Call) -> str:
        call.only()
        return _joined(call.args(), between)
    return read


def _note(call: Call) -> str:
    call.only()
    text = _joined(call.args())
    return f" [note: {text}]" if text else ""


# ---------------------------------------------------------------------------- names in a language

def _in_language(label: str, text: str, roman: str = "", meaning: str = "") -> str:
    return (f"{label}: " if label else "") + _joined([text, f"romanized: {roman}" if roman else "", _literally(meaning)])


def _langx(call: Call) -> str:
    """``{{langx|ru|Москва|Moskva|..}}``: the language, the text, its romanization, its meaning."""
    call.only("label", "text", "translit", "lit", "translation")
    call.at_most(4)
    label = call.get("label") or language(call.arg(0))
    text, rest = (call.get("text"), 1) if "text" in call.named else (call.arg(1), 2)
    return _in_language("" if label == "none" else label.rstrip(":"), _needed(text), call.arg(rest) or call.get("translit"),
                        call.arg(rest + 1) or call.get("lit", "translation"))


def _needed(text: str) -> str:
    if not text:
        raise Unread("no text")
    return text


def _lang_in(code: str) -> Callable[[Call], str]:
    """``{{lang-ka|თბილისი}}``: :func:`_langx` with the language in the template's name."""
    def read(call: Call) -> str:
        call.only()
        call.at_most(3)
        return _in_language(language(code), _needed(call.arg(0)), call.arg(1), call.arg(2))
    return read


def _two_scripts(code: str) -> Callable[[Call], str]:
    def read(call: Call) -> str:
        call.only("separator")
        call.at_most(2)
        if call.cut and not call.arg(1):
            raise Unread("cut")
        return f"{language(code)}: {_joined(call.args(), ' / ')}"
    return read


def _lang(call: Call) -> str:
    call.only()
    if set(call.args(2)) - {"rtl", "ltr"}:
        raise Unread("a third part")
    return _needed(call.arg(1))


def _named_in(label: str) -> Callable[[Call], str]:
    def read(call: Call) -> str:
        return f"{label}: {_needed(_shown(call))}"
    return read


def _meaning_in(call: Call) -> str:
    """``{{langnf|pt||Fortress}}``: what a name means in a language."""
    call.only()
    call.at_most(3)
    if call.arg(1):
        return f"{language(call.arg(0))}: {call.arg(1)}, '{_needed(call.arg(2))}'"
    return f"{language(call.arg(0))} for '{_needed(call.arg(2))}'"


def _native_name(call: Call) -> str:
    """``{{native name|sv|Landskapet Åland}}``: the name, its language behind it in brackets unless told not to."""
    call.only()
    call.at_most(2)
    name = _needed(call.arg(1))
    if call.cut or call.get("paren").lower() in ("omit", "off", "no"):
        return name
    return f"{name} ({language(call.arg(0))})"


def _native_names(call: Call) -> str:
    tags = {key[3:]: _text(value).strip() for key, value in call.named.items() if re.fullmatch(r"tag\d+", key)}
    names = {key[4:]: _text(value).strip() for key, value in call.named.items() if re.fullmatch(r"name\d+", key)}
    call.only(*(f"tag{n}" for n in tags), *(f"name{n}" for n in names))
    call.at_most(0)
    if not names or set(names) - set(tags):
        raise Unread("a name without its language")
    return _joined([f"{names[n]} ({language(tags[n])})" for n in names])


def _russian(call: Call) -> str:
    call.only("r", "p", "a", "t")
    call.at_most(3)
    roman, sound = call.arg(1) or call.get("r"), call.arg(2) or call.get("p")
    return _joined([_in_language("Russian", _needed(call.arg(0)), roman), sound and f"IPA: {_bracketed(sound)}",
                    _literally(call.get("t"))])


_CHINESE = {"c": "Chinese", "s": "simplified Chinese", "t": "traditional Chinese", "p": "pinyin", "l": "lit"}


def _chinese(call: Call) -> str:
    call.only("labels", *_CHINESE)
    call.at_most(0)
    order = ["c", "t", "s"] if call.get("first") == "t" else ["c", "s", "t"]
    given = [name for name in (*order, "p") if call.get(name)]
    if not given:
        raise Unread("no text")
    bare = call.get("labels") == "no"
    return _joined([*(call.get(name) if bare else f"{_CHINESE[name]}: {call.get(name)}" for name in given),
                    _literally(call.get("l"))], "; ")


def _korean(call: Call) -> str:
    call.only("hangul", "hanja", "lit", "labels")
    call.at_most(1)
    text = _joined([_needed(call.get("hangul") or call.arg(0)), call.get("hanja"), _literally(call.get("lit"))])
    return text if call.get("labels") == "no" else f"Korean: {text}"


def _labelled(**labels: str) -> Callable[[Call], str]:
    """A template of named parts alone, each printed behind its label, the first of them required."""
    def read(call: Call) -> str:
        call.only(*labels)
        call.at_most(0)
        _needed(call.get(next(iter(labels))))
        return _joined([(f"{label}: " if label else "") + call.get(name) for name, label in labels.items() if call.get(name)])
    return read


def _japanese(call: Call) -> str:
    """``{{nihongo|English|kanji|romaji|extra}}``."""
    call.only()
    call.at_most(4)
    more = _joined(call.args(1))
    return _needed(call.arg(0)) + (f" ({more})" if more else "")


def _transliteration(call: Call) -> str:
    call.only()
    call.at_most(3)
    return _needed(call.arg(len(call.plain) - 1) if len(call.plain) > 1 else "")


def _origin(call: Call) -> str:
    """``{{eti|náhuatl|Cuauhnahuac|Al lado del bosque}}``: the language, the word there, its meaning."""
    call.only()
    call.at_most(3)
    meaning = call.arg(2)
    return f"({_needed(call.arg(0))}: {_needed(call.arg(1))}" + (f", '{meaning}'" if meaning else "") + ")"


def _instead(call: Call) -> str:
    """A link to an article another Wikipedia has: its text."""
    return call.get("lt") or _needed(call.arg(0))


# ---------------------------------------------------------------------------- pronunciations

def _bracketed(sound: str) -> str:
    return sound if sound[:1] in "[/\\" else f"[{sound}]"


#: The third part of ``{{IPA|..}}``: what stands before the sounds, ``%s`` the language.
_IPA_LABELS = {"": "", "-": "", ".": "", "...": "", "audio": "", "lang": "%s: ", "langx": "%s: ", "pron": "pronounced ",
               "local": "locally ", "also": "also ", "ipa": "IPA: ", "pronunciation": "%s pronunciation: ",
               "langpron": "%s pronunciation: "}


#: An accent's name where ``a=`` gives a code.
_ACCENTS = {"cy-N": "North Wales"}


def _ipa(call: Call, code: str = "") -> str:
    """``{{IPA|es|koˈrjentes|lang|file.ogg}}``; a Wiktionary's ``{{IPA|en|/a/|/b/|a=RP}}``; the sounds alone."""
    call.only("label", "a")
    parts = [code] * bool(code) + [call.arg(at) for at in range(len(call.plain))]
    accent = f"({_ACCENTS.get(call.get('a'), call.get('a'))}) " if call.get("a") else ""
    sounds = [part for part in parts if part[:1] in ("[", "/")]
    if sounds and (len(sounds) > 1 or parts[0] in sounds):
        rest = [part for part in parts if part not in sounds]
        if len(rest) > 1 and any(part.lower() not in _IPA_LABELS for part in rest[1:]):
            raise Unread(f"more than sounds: {rest}")
        return accent + _joined(sounds)
    if len(parts) == 1:
        if re.fullmatch(r"[A-Za-z-]*", parts[0]):
            raise Unread("a language alone")
        return parts[0]
    sound, label = _bracketed(_needed(parts[1])), parts[2] if len(parts) > 2 else ""
    if "label" in call.named:
        before = f"{call.get('label')} ".lstrip()
    elif label.lower() in _IPA_LABELS:
        bare = len(parts) == 2 and not call.cut
        before = _IPA_LABELS["pronunciation" if bare else label.lower()]
        before = before % language(parts[0]) if "%s" in before else before
    elif label.endswith(":"):
        before = f"{label} "
    elif re.search(r"\.(?:og[ga]|wav|mp3)$", label, re.I) or re.fullmatch(r"[a-z]{2}", label):    # a sound file, a country
        before = ""
    else:
        raise Unread(label)
    return accent + before + sound


def _recording(call: Call) -> str:
    """``{{audio|file.ogg|[a]}}``: what the link to the sound file reads, unless it only says to listen."""
    text = _part(1, 3)(call)
    return "" if text.lower() == "listen" else text


def _ipa_in(code: str) -> Callable[[Call], str]:
    return lambda call: _ipa(call, code)


def _indic(call: Call) -> str:
    """``{{Indic Transl|hi|Paṭanā|ˈpəʈnaː|file}}``: a transliteration and its sounds."""
    call.only()
    call.at_most(4)
    return _joined([_needed(call.arg(1)), call.arg(2) and _bracketed(call.arg(2))])


def _sounds(call: Call) -> str:
    """The sounds alone, in one part or in one each, in the brackets they are written in."""
    call.only()
    return _bracketed(_needed("".join(call.args())))


#: Written as typed in ``{{IPAc-en|..}}`` -> as the article prints it.
_ENGLISH = {
    "_": " ", ",_": ", ", ",": "ˌ", "'": "ˈ", "@": "ə", "g": "ɡ", "I": "ɪ", "ᵻ": "ɪ", "y": "j", "ae": "æ", "ai": "aɪ",
    "ou": "oʊ", "ch": "tʃ", "dZ": "dʒ", "u:": "uː", "ɔ:": "ɔː", "A:": "ɑː", "a:": "ɑː", "ɑr": "ɑːr", "ɑɹ": "ɑːr", "ɔr": "ɔːr",
    "Or": "ɔːr", "ɜr": "ɜːr", "ɝ": "ɜːr", "3r": "ɜːr", "ɪəɹ": "ɪər",
}
_ENGLISH_SOUND = re.compile(r"[a-zæðŋɑɒɔəɛɜɡɪɹʃʊʌʒθˈˌː.()̃-]+")
_ENGLISH_LABELS = {"lang": "English: ", "pron": "pronounced ", "uk": "UK: ", "us": "US: ", "local": "locally "}


def _english(call: Call) -> str:
    """``{{IPAc-en|ˈ|k|æ|n|b|r|ə}}``: one sound in each part."""
    call.only()
    before, out = "", ""
    for part in (part.strip() for part in call.plain):
        if part.lower() in _ENGLISH_LABELS and not out:
            before += _ENGLISH_LABELS[part.lower()]
        elif part in _ENGLISH:
            out += _ENGLISH[part]
        elif not part or (_ENGLISH_SOUND.fullmatch(part) and len(part) <= 3):
            out += part
        else:
            raise Unread(part)
    return f"{before}/{_needed(out)}/"


_MANDARIN_START = {"b": "p", "p": "pʰ", "m": "m", "f": "f", "d": "t", "t": "tʰ", "n": "n", "l": "l", "g": "k", "k": "kʰ",
                   "h": "x", "j": "tɕ", "q": "tɕʰ", "x": "ɕ", "zh": "ʈʂ", "ch": "ʈʂʰ", "sh": "ʂ", "r": "ɻ", "z": "ts",
                   "c": "tsʰ", "s": "s"}
#: The rest of a syllable, or a whole one; ``*`` is where the tone's mark goes.
_MANDARIN_END = {
    "a": "a*", "ai": "a*ɪ", "an": "a*n", "ang": "a*ŋ", "ao": "a*ʊ", "e": "ɤ*", "ei": "e*ɪ", "en": "ə*n", "eng": "ə*ŋ",
    "er": "a*ɚ", "i": "i*", "ia": "ja*", "ian": "jɛ*n", "iang": "ja*ŋ", "iao": "ja*ʊ", "ie": "je*", "in": "i*n", "ing": "i*ŋ",
    "iong": "jʊ*ŋ", "iu": "jo*ʊ", "o": "wo*", "ong": "ʊ*ŋ", "ou": "o*ʊ", "u": "u*", "ua": "wa*", "uai": "wa*ɪ", "uan": "wa*n",
    "uang": "wa*ŋ", "ui": "we*ɪ", "un": "wə*n", "uo": "wo*", "van": "ɥɛ*n", "ü": "y*", "üan": "ɥɛ*n", "wa": "wa*", "wan": "wa*n",
    "wang": "wa*ŋ", "wei": "we*ɪ", "wen": "wə*n", "wu": "u*", "ya": "ja*", "yan": "jɛ*n", "yang": "ja*ŋ", "yao": "ja*ʊ",
    "yi": "i*", "yin": "i*n", "yong": "jʊ*ŋ", "you": "jo*ʊ", "yu": "y*", "yuan": "ɥɛ*n", "yue": "ɥe*", "yun": "y*n",
    "^": "ɨ*", "qu": "tɕʰy*", "zhi": "ʈʂɻ̩*", "chi": "ʈʂʰɻ̩*", "shi": "ʂɻ̩*", "ri": "ɻɻ̩*", "si": "sɹ̩*", "zi": "tsɹ̩*",
}
_MANDARIN_TONE = {"1": "\u0301", "2": "\u030c", "3": "\u0300", "4": "\u0302"}
_CANTONESE_START = {"b": "p", "p": "pʰ", "m": "m", "f": "f", "d": "t", "t": "tʰ", "n": "n", "l": "l", "g": "k", "k": "kʰ",
                    "gw": "kʷ", "kw": "kʷʰ", "w": "w", "h": "h", "z": "ts", "c": "tsʰ", "s": "s", "j": "j"}
_CANTONESE_END = {
    "aa": "a*", "aai": "aj*", "aam": "am*", "aan": "an*", "ai": "ɐj*", "ak": "ɐk̚*", "am": "ɐm*", "an": "ɐn*", "au": "ɐw*",
    "ei": "ej*", "eng": "ɛŋ*", "eoi": "ɵɥ*", "i": "i*", "im": "im*", "in": "in*", "ing": "ɪŋ*", "oeng": "œŋ*", "ong": "ɔŋ*",
    "ou": "ɔw*", "un": "un*", "ung": "ʊŋ*", "yun": "yn*",
}
_CANTONESE_TONE = {"1": "˥", "2": "˧˥", "3": "˧", "4": "˩", "5": "˩˧", "6": "˨"}


def _syllables(starts: dict[str, str], ends: dict[str, str], tones: dict[str, str]) -> Callable[[Call], str]:
    """``{{IPAc-cmn|b|ei|3|.|j|ing|1}}``: a syllable's start, its end, its tone, in the parts' order."""
    def read(call: Call) -> str:
        call.only()
        parts = [part.strip() for part in call.plain if part.strip()]
        if parts[:1] == ["AUD"]:
            parts = parts[2:]
        out, open_end = "", False
        for part in parts:
            if part in tones and open_end:
                out, open_end = out.replace("*", tones[part]), False
            elif part in (".", "-") and not open_end:
                out += " " if part == "-" else part
            elif part in starts and not open_end:
                out += starts[part]
            elif part in ends and not open_end:
                out, open_end = out + ends[part], True
            else:
                raise Unread(part)
        if open_end or not out:
            raise Unread("a syllable without its tone")
        return f"[{unicodedata.normalize('NFC', out)}]"
    return read


def _respelled(call: Call) -> str:
    """``{{respell|PORT|_|oh|_|PRINSS}}``: syllables, hyphens between them."""
    call.only()
    out = ""
    for part in (part.strip() for part in call.plain):
        if part in ("_", ",_"):
            out += " " if part == "_" else ", "
        elif part:
            out += ("-" if out and out[-1] not in " -" and part != "-" else "") + part
    return _needed(out)


# ---------------------------------------------------------------------------- numbers

_NUMBER = re.compile(r"[-−]?[\d.,]*\d(?:\s*[-–]\s*[\d.,]*\d)?")
_BETWEEN = {"to": " to ", "and": " and ", "or": " or ", "-": "–", "–": "–", "x": " x ", "by": " by "}
_UNITS = {**{unit: unit for unit in ("m", "km", "cm", "mm", "ft", "in", "mi", "nmi", "yd", "km2", "km²", "m2", "ha", "acre", "acres",
                                     "meters", "metres", "feet", "miles", "fathom", "fathoms", "km3", "m3")},
          "sqmi": "sq mi", "mi2": "sq mi", "sqkm": "km2", "sqft": "sq ft", "cumi": "cu mi"}


def _measure(call: Call) -> str:
    """``{{convert|50|to|70|km|mi}}``: the measure as the source gives it, without what the article reckons from it."""
    call.only()
    parts = [_text(part).strip() for part in call.plain]
    out, at = "", 0
    while True:
        if at >= len(parts) or not _NUMBER.fullmatch(parts[at]):
            raise Unread("no number")
        out += parts[at]
        at += 1
        if at < len(parts) and parts[at] in _BETWEEN:
            out += _BETWEEN[parts[at]]
            at += 1
            continue
        break
    if at >= len(parts) or parts[at] not in _UNITS:
        raise Unread("no unit known here")
    if parts[at + 1:at + 2] and _NUMBER.fullmatch(parts[at + 1]) and any(parts[at + 2:]):    # {{convert|5|ft|3|in}}
        raise Unread("a measure of two units")
    return f"{out} {_UNITS[parts[at]]}"


def _decimal(text: str) -> Decimal:
    try:
        return Decimal(text.replace(",", ""))
    except InvalidOperation:
        raise Unread(text) from None


def _share(call: Call) -> str:
    """``{{pct|19849|182258|1}}``: one number as a percentage of another."""
    call.only()
    call.at_most(3)
    whole, places = _decimal(call.arg(1)), call.arg(2) or "0"
    if not whole or not re.fullmatch(r"\d", places):
        raise Unread("no share")
    return f"{(_decimal(call.arg(0)) * 100 / whole).quantize(Decimal(1).scaleb(-int(places)), ROUND_HALF_UP)}%"


def _rounded(significant: bool) -> Callable[[Call], str]:
    """A number rounded to so many places, or to so many significant figures."""
    def read(call: Call) -> str:
        call.only()
        call.at_most(2)
        number, count = _decimal(call.arg(0)), call.arg(1)
        if not number or not re.fullmatch(r"\d", count):
            raise Unread("no rounding")
        places = int(count) - 1 - number.adjusted() if significant else int(count)
        return f"{number.quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP):,f}"
    return read


def _bar(call: Call) -> str:
    """``{{bar percent|label|colour|35.00}}``, a count before the percentage in the Serbian one."""
    call.only()
    label, numbers = call.arg(0), call.args(2)
    if not label or len(numbers) not in (1, 2) or len(call.plain) < 3:
        raise Unread("no share")
    return f"{label} {numbers[0]}%" if len(numbers) == 1 else f"{label} {numbers[0]} ({numbers[1]}%)"


def _place(call: Call) -> str:
    """``{{coord|22|54|40|S|43|12|20|W|..}}``: degrees, minutes, seconds."""
    parts = "|".join(_text(part).strip() for part in call.plain)
    found = re.match(r"((?:[\d.]+\|){1,3})([NS])\|((?:[\d.]+\|){1,3})([EW])(?:\||\Z)", parts)
    if not found:
        raise Unread("no place")
    north, ns, east, ew = found.groups()
    return " ".join("".join(number + mark for number, mark in zip(side.split("|"), "°′″") if number) + end
                    for side, end in ((north, ns), (east, ew)))


def _fraction(call: Call) -> str:
    """``{{frac|100}}`` is 1/100, ``{{frac|3|4}}`` 3/4 and ``{{frac|1|3|4}}`` 1 3/4."""
    call.only()
    numbers = call.args()
    if not 1 <= len(numbers) <= 3 or not all(_NUMBER.fullmatch(number) for number in numbers):
        raise Unread("no fraction")
    return _joined([*numbers[:-2], "/".join(numbers[-2:] if len(numbers) > 1 else ["1", *numbers])], " ")


def _about(call: Call) -> str:
    call.only()
    call.at_most(1)
    return _joined(["c.", call.arg(0)], " ")


# ---------------------------------------------------------------------------- the templates

def _table(*rows: tuple[str, Callable[[Call], str]]) -> dict[str, Callable[[Call], str]]:
    return {name: read for names, read in rows for name in names.split("; ")}


_LISTS = _table(
    ("hlist", _list(" · ")),
    ("unbulleted list; unbulleted; ubl; ubli; bulleted list; bulletedlist; lista; flatlist; plainlist", _list(", ")),
)
_LOOKS = _table(
    ("nowrap; small; nobold; noitalic; noitalics; nq; nastaliq; naskh; mono; italics correction; bo-textonly; script/arabic; "
     "flag; флагификация; linktext; visible anchor; iso 4217; i̇lknot; short description; date", _shown),
    ("mongolunicode", _shown),
)
_NAMES = _table(
    ("langx", _langx), ("lang; språk", _lang), ("native name; nativename", _native_name), ("dil", _langx),
    ("jawi", _named_in("Jawi")), ("moldovan cyrillic", _named_in("Moldovan Cyrillic")),
    ("lang-sr-cyrl", _named_in("Serbian Cyrillic")), ("lang-os-ir", _lang_in("os")),
    *((f"lang-{code}", _lang_in(code)) for code in ("av", "eu", "ka", "kv", "mhr", "os", "yua")),
    ("lang-rus", _russian), ("lang-zh; zh", _chinese), ("korean", _korean), ("native name list", _native_names), ("bo", _labelled(t="Tibetan", w="Wylie")), ("mong", _labelled(m="")),
    ("myname", _labelled(my="Burmese", mlcts="MLCTS")), ("lang-my-name-mlcts", _labelled(my="Burmese", mlcts="MLCTS")),
)
_SOUNDS = _table(
    ("ipa", _ipa), ("ipa-may", _ipa_in("ms")), ("api-fr", _ipa_in("fr")),
    ("indic transl", _indic), *((f"ipa-{code}", _ipa_in(code)) for code in ("ca", "gd", "id", "pt")),
)
_NOTES = _table(("efn; efn-lr; refn; notetag; adn", _note))

#: A template's name, in small letters -> how it is read.
TEMPLATES: dict[str, Callable[[Call], str]] = {
    **_LISTS, **_LOOKS, **_NAMES, **_SOUNDS, **_NOTES, **_table(
        ("anchor; hs; simbolo; flagicon image; lrm; ref", _nothing),
        ("okina", _always("ʻ")), ("snd", _always(" – ")), ("spaces", _always(" ")), ("·", _always(" · ")), ("*", _always(" • ")),
        ("convert; cvt", _measure), ("pct; percentage", _share), ("round", _rounded(False)), ("sigfig", _rounded(True)),
        ("bar percent; врста са постотком", _bar), ("coord", _place), ("circa", _about),
        ("nihongo", _japanese), ("transliteration; transl", _transliteration), ("frac; fraction", _fraction), ("км2", _always("km2")),
        ("langnf", _meaning_in), ("lit; literally; literal; literal translation", lambda call: _literally(_needed(_shown(call)))),
        ("eti; etimología", _origin), ("interlanguage link; ill", _instead),
        ("sort", lambda call: call.arg(1) or call.arg(0)),
        ("ipac-en", _english), ("respell", _respelled),
        ("ipac-cmn", _syllables(_MANDARIN_START, _MANDARIN_END, _MANDARIN_TONE)),
        ("ipac-yue", _syllables(_CANTONESE_START, _CANTONESE_END, _CANTONESE_TONE)),
        ("lautschrift; afi; afi2; api; msapi", _sounds),
        ("pron", lambda call: f"\\{_needed(_part(0, 2)(call))}\\"),
        ("audio; audio-ipa; pronunciation", _recording),
        *((f"lang-{names}", _two_scripts(code)) for names, code in (
            ("sh-latn-cyrl", "sh"), ("sr-cyrl-latn", "sr"), ("cnr-latn-cyrl", "cnr"), ("uz-latn-cyrl", "uz"),
            ("kaa-latn-cyrl", "kaa"))),
    )}

#: Templates read although the quotation ends inside them: what follows could only add to the text, never change it.
CUT = {**_LISTS, **_LOOKS, **_NAMES, **_SOUNDS, **_NOTES}



# ---------------------------------------------------------------------------- the text

def _end(text: str, start: int) -> int | None:
    """Where the markup opened at ``start`` closes (the place after it), or None where it does not."""
    opened = []
    for match in _BRACKETS.finditer(text, start):
        mark = match.group(0)
        if mark in ("{{", "[["):
            opened.append(mark)
        elif mark in ("}}", "]]"):
            if not opened or opened[-1] != ("{{" if mark == "}}" else "[["):
                return None
            opened.pop()
            if not opened:
                return match.end()
    return None


def _parts(inside: str) -> list[str]:
    """The parts of a template or link, split at its own bars alone."""
    parts, last, depth = [], 0, 0
    for match in re.finditer(r"<nowiki>.*?</nowiki>|<!--.*?-->|<ref\b[^>]*>.*?</ref\s*>|\{\{|\[\[|\}\}|\]\]|\|", inside, re.S | re.I):
        mark = match.group(0)
        if mark == "|" and depth <= 0:
            parts.append(inside[last:match.start()])
            last = match.end()
        elif len(mark) == 2:
            depth += 1 if mark in ("{{", "[[") else -1
    return [*parts, inside[last:]]


def _template(inside: str, cut: bool) -> str:
    name, *parts = _parts(inside)
    name = re.sub(r"[\s_]+", " ", re.sub(r"<!--.*?-->", "", name, flags=re.S)).strip().lower()
    said = [part for part in parts if part.strip()]
    if cut and name in TEMPLATES and (not said or name in ("ipa", "lang", "langx") and re.fullmatch(r"\s*[a-z]{2,3}\s*", "".join(said))):
        return ""                                # nothing of its text is there to lose
    read = (CUT if cut else TEMPLATES).get(name)
    if read is None:
        raise Unread(name)
    return read(Call(parts, cut))


def _link(inside: str) -> str:
    target, *parts = _parts(inside)
    if _PICTURE.fullmatch(target):
        caption = parts[-1] if parts and not _PICTURE_OPTION.fullmatch(parts[-1]) else ""
        return _text(caption)
    if _CATEGORY.match(target) or not parts or not parts[-1].strip():
        return _text(target.strip().removeprefix(":"))
    return _text("|".join(parts))


def _opening(text: str) -> str:
    """What stands before the end of a template whose beginning the quotation lacks: read where the template's name is
    there, ``audio-IPA|file.ogg|[a]``, and nothing where a sound file's name ends it."""
    if re.fullmatch(r"(?:o?g?g|oga|wav|mp3)", text.strip()):
        return ""
    if "|" in text:
        try:
            return _template(text.lstrip("{"), False)
        except Unread:
            pass
    return text


class _Out:
    """Text put together piece by piece. Where markup falls away between two spaces, or a space and a comma, one space goes
    with it."""

    def __init__(self) -> None:
        self.text, self.joint = "", False

    def add(self, piece: str) -> None:
        if self.joint and piece[:1] == " " and (not self.text or self.text[-1] in " ("):
            piece = piece[1:]
        if self.joint and piece[:1] in tuple(",;)"):
            self.text = self.text.rstrip(" ")
        if piece:
            self.text, self.joint = self.text + piece, False

    def gap(self) -> None:
        self.joint = True


def _text(text: str) -> str:
    """Wikitext as text; what is not understood stays as written."""
    out, pos = _Out(), 0
    while match := _TOKEN.search(text, pos):
        out.add(text[pos:match.start()])
        kind, pos = match.lastgroup, match.end()
        if kind == "literal":
            out.add(match.group("literal"))
        elif kind == "note_end":                 # the quotation begins inside a reference: none of it is in the article's text
            out = _Out()
            out.gap()
        elif kind == "line":
            out.gap()
            out.add(" ")
            out.gap()
        elif kind == "digits":
            digits, table = match.group("digits"), _RAISED if match.group("raised").lower() == "sup" else _LOWERED
            out.add(digits.translate(table) if all(ord(char) in table for char in digits) else _text(digits))
        elif kind == "quotes":                   # four are an apostrophe and bold
            out.add("'" * (1 if len(match.group(0)) == 4 else max(0, len(match.group(0)) - 5)))
        elif kind == "entity":
            out.add(html.unescape(match.group(0)).replace("\u00a0", " "))
        elif kind == "label":
            out.add(match.group("label"))
        elif kind == "link_end":                 # the quotation begins inside a link: what stands before its bar is the target
            target, bar, shown = out.text.partition("|")
            if bar and target.strip() and "[[" not in text[:match.start()]:
                out.text = shown
        elif kind == "template_end":             # the quotation begins inside a template
            out.text = _opening(out.text) if "{{" not in text[:match.start()] else out.text
            if "|" in re.sub(r"\{\{.*?\}\}", "", out.text):
                out.add("}}")                    # which of its parts are text cannot be told
        elif kind in ("template", "link"):
            end = _end(text, match.start())
            cut = end is None
            inside = text[match.end():len(text) if cut else end - 2]
            try:
                if cut and kind == "link" and _BRACKETS.search(inside):
                    raise Unread("a link cut short that holds more markup")
                shown = _template(inside, cut) if kind == "template" else _link(inside)
            except Unread:
                out.add(text[match.start():len(text) if cut else end])
            else:
                out.gap() if not shown else out.add(shown)
            pos = len(text) if cut else end
        else:                                    # a comment, a reference, a tag, an address without a text
            if match.group("hidden") is None and match.group("tag") is None:
                out.add(match.group(0))
            else:
                out.gap()
    out.add(text[pos:])
    return out.text


@functools.lru_cache(maxsize=4096)
def plain(quotation: str) -> str:
    """A quotation as the article's reader sees it; one without markup as it is."""
    if not _MARKUP.search(quotation):
        return quotation
    text = _text(quotation)
    if not text.strip() and (picture := re.fullmatch(r"\s*\[\[\s*([^\[\]|]+?)\s*(?:\|[^\[\]]*)?(?:\]\])?\s*", quotation)):
        return picture.group(1)                  # a picture quoted for itself: its name
    return text.strip() if text.strip() and text != quotation else quotation
