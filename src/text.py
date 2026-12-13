"""Name comparison, shared by everything that has to decide whether two names are the same.

Two callers need this and they need it to agree: the crosswalk, deciding whether two
datasets disagree about a place, and the qualifier planner, deciding whether two card
answers would collide. A place that folds one way in one and another way in the other is a
bug in whichever is looser.
"""

from __future__ import annotations

import unicodedata

# Latin letters that are letters in their own right rather than a base plus a combining
# mark. NFD leaves them whole, so stripping marks does nothing and `Nord-Trondelag` reads
# as a different place from `Nord-Trøndelag` - a false disagreement in exactly the
# languages whose names most often differ between sources for real reasons.
_TRANSLATE = str.maketrans({
    "ø": "o", "Ø": "O", "ı": "i", "İ": "I", "ł": "l", "Ł": "L",
    "đ": "d", "Đ": "D", "ð": "d", "Ð": "D", "ħ": "h", "Ħ": "H",
    "ŧ": "t", "Ŧ": "T", "ʻ": "", "'": "", "’": "", "`": "",
})
# Armenian `և` is the ligature of `ե` and `վ`, and has no capital: `Երևան` is written `ԵՐԵՎԱՆ` in
# capitals, so a reading of a capitalised name never folded to the name until `և` expanded too
# (2026-09-28, Tesseract reading Yerevan's arms and flag).
_EXPAND = {"ß": "ss", "æ": "ae", "Æ": "Ae", "œ": "oe", "Œ": "Oe", "þ": "th", "Þ": "Th", "և": "եվ"}


def fold_marks(text: str | None) -> str:
    """Diacritics and letter-shape differences removed, case kept: `São Tomé` -> `Sao Tome`.

    For a name a learner types, as a country tag (ruled 2026-11-08 by Jens Nordmark (@nordmarj)).
    """
    value = str(text or "")
    for letter, expansion in _EXPAND.items():
        value = value.replace(letter, expansion)
    value = value.translate(_TRANSLATE)
    decomposed = unicodedata.normalize("NFD", value)
    return "".join(c for c in decomposed if unicodedata.category(c) != "Mn")


def fold_letters(text: str | None) -> str:
    """Lowercase, with diacritics and letter-shape differences removed.

    Punctuation and spacing are left alone: callers differ on whether a space matters, and
    this is the part they must share.
    """
    return fold_marks(text).lower()


def fold_tight(text: str | None) -> str:
    """...and with everything that is not a letter or digit removed.

    For deciding whether two datasets mean the same place, where `Saint-Denis` and
    `Saint Denis` are not a disagreement worth a person's time.
    """
    return "".join(ch for ch in fold_letters(text) if ch.isalnum())


def fold_words(text: str | None) -> list[str]:
    """...as a word list, so a phrase can be searched for whole words.

    ``Kagoshima Prefecture`` already contains ``prefecture``; ``Cork`` does not contain
    ``county`` and ``Islands`` is not ``island``.
    """
    return fold_letters(text).replace("-", " ").split()
