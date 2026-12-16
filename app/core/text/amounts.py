"""Amount finding for grounding (PLAN.md §8.2 component h).

Given a gold amount (canonical decimal string, e.g. "125000.00"), decide whether
it is present in the text in any common Russian format:
"125 000,00", "125000.00", "125 000 руб.", "125000", "125,000.00".
Pure and deterministic.
"""

from __future__ import annotations

import re
from decimal import Decimal

# A number with optional thousands separators (space or comma) and optional
# decimal part (comma or dot). Captures the full numeric token.
_NUM = re.compile(
    r"\b(\d{1,3}(?:[ ,]\d{3})+|\d+)(?:[.,](\d{1,2}))?(?!\d)"
)


def _canonical(token: str) -> str | None:
    """Normalize a numeric token to canonical decimal (2 dp) or None.

    The decimal separator is the LAST `,` or `.` in the token; everything before
    it is the integer part (any separators there are thousands). This handles
    "125 000,00", "125000.00", "45 900", and US "125,000.00" uniformly.
    """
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
    """Return the set of canonical amounts present in `text`."""
    found: set[str] = set()
    for m in _NUM.finditer(text):
        canon = _canonical(m.group(0))
        if canon is not None:
            found.add(canon)
    return found


def is_amount_grounded(value: str, text: str) -> bool:
    """True if the canonical amount `value` appears in `text` in any format."""
    try:
        canon = str(Decimal(value).quantize(Decimal("0.01")))
    except Exception:
        return False
    return canon in find_amounts(text)
