"""Text normalization (PLAN.md §8.2 component a).

Deterministic, pure functions. Order matters and is fixed:
NFC → control chars → quotes/dashes → de-hyphenate → blank lines.
"""

from __future__ import annotations

import re
import unicodedata

# Control chars except \t \n \r (kept: they carry line structure we de-hyphenate on)
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
# Curly quotes → Russian guillemets (paired, so open/close map correctly)
_CURLY = [
    (re.compile(r"\u201c(.*?)\u201d", re.DOTALL), r"«\1»"),
    (re.compile(r"\u2018(.*?)\u2019", re.DOTALL), r"«\1»"),
    (re.compile(r'"(.*?)"', re.DOTALL), r"«\1»"),
    (re.compile(r"'(.*?)'", re.DOTALL), r"«\1»"),
]
# En/em dash and non-breaking hyphen → ASCII hyphen
_DASH = re.compile(r"[\u2010-\u2015\u2212\u00ad\u2011]")
# Word-hyphen at end of line: "доку-\nмент" → "документ" (Cyrillic or latin on both sides)
_DEHYPHEN = re.compile(r"([а-яёa-z])-\n([а-яёa-z])", re.IGNORECASE)
# 3+ newlines → exactly 2
_BLANK = re.compile(r"\n{3,}")


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFC", text)
    t = _CONTROL.sub("", t)
    for rx, repl in _CURLY:
        t = rx.sub(repl, t)
    t = _DASH.sub("-", t)
    prev = None
    while prev != t:  # repeated splits ("до-ку-\nмент") need a second pass
        prev = t
        t = _DEHYPHEN.sub(r"\1\2", t)
    t = _BLANK.sub("\n\n", t)
    return t.strip()
