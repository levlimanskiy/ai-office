from __future__ import annotations

import re
import unicodedata

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_CURLY = [
    (re.compile(r"\u201c(.*?)\u201d", re.DOTALL), r"«\1»"),
    (re.compile(r"\u2018(.*?)\u2019", re.DOTALL), r"«\1»"),
    (re.compile(r'"(.*?)"', re.DOTALL), r"«\1»"),
    (re.compile(r"'(.*?)'", re.DOTALL), r"«\1»"),
]
_DASH = re.compile(r"[\u2010-\u2015\u2212\u00ad\u2011]")
_DEHYPHEN = re.compile(r"([а-яёa-z])-\n([а-яёa-z])", re.IGNORECASE)
_BLANK = re.compile(r"\n{3,}")


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFC", text)
    t = _CONTROL.sub("", t)
    for rx, repl in _CURLY:
        t = rx.sub(repl, t)
    t = _DASH.sub("-", t)
    prev = None
    while prev != t:
        prev = t
        t = _DEHYPHEN.sub(r"\1\2", t)
    t = _BLANK.sub("\n\n", t)
    return t.strip()
