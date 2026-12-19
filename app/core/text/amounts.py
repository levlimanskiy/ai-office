from __future__ import annotations

import re
from decimal import Decimal

_NUM = re.compile(
    r"\b(\d{1,3}(?:[ ,]\d{3})+|\d+)(?:[.,](\d{1,2}))?(?!\d)"
)


def _canonical(token: str) -> str | None:
    t = token.strip()
    last_sep = max(t.rfind(","), t.rfind("."))
    if last_sep == -1:
        int_part, frac = t, ""
    else:
        int_part, frac = t[:last_sep], t[last_sep + 1:]
    int_part = int_part.replace(" ", "").replace(",", "").replace(".", "")
    if not int_part.isdigit():
        return None
    if frac and (not frac.isdigit() or len(frac) > 2):
        return None
    try:
        d = Decimal(int_part + "." + (frac or "00"))
    except Exception:
        return None
    if d < 0 or d >= 10**12:
        return None
    return str(d.quantize(Decimal("0.01")))


def find_amounts(text: str) -> set[str]:
    found: set[str] = set()
    for m in _NUM.finditer(text):
        canon = _canonical(m.group(0))
        if canon is not None:
            found.add(canon)
    return found


def is_amount_grounded(value: str, text: str) -> bool:
    try:
        canon = str(Decimal(value).quantize(Decimal("0.01")))
    except Exception:
        return False
    return canon in find_amounts(text)
