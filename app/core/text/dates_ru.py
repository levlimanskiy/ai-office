from __future__ import annotations

import re

_MONTHS = {
    "январ": 1, "феврал": 2, "мар": 3, "апрел": 4, "ма": 5, "июн": 6,
    "июл": 7, "август": 8, "сентябр": 9, "октябр": 10, "ноябр": 11, "декабр": 12,
}
_MONTH_NAMES = "|".join(_MONTHS)

_NUMERIC = re.compile(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})")
_NAMED = re.compile(
    r"(\d{1,2})\s+([а-яё]+)\s+(\d{4})", re.IGNORECASE
)


def _to_iso(day: int, month: int, year: int) -> str | None:
    if not (1 <= day <= 31 and 1 <= month <= 12 and 2000 <= year <= 2100):
        return None
    return f"{year:04d}-{month:02d}-{day:02d}"


def _month_from_name(name: str) -> int | None:
    n = name.lower()
    for prefix, num in _MONTHS.items():
        if n.startswith(prefix):
            return num
    return None


def find_dates(text: str) -> set[str]:
    found: set[str] = set()
    for m in _NUMERIC.finditer(text):
        iso = _to_iso(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if iso:
            found.add(iso)
    for m in _NAMED.finditer(text):
        month = _month_from_name(m.group(2))
        if month is None:
            continue
        iso = _to_iso(int(m.group(1)), month, int(m.group(3)))
        if iso:
            found.add(iso)
    return found


def is_date_grounded(iso: str, text: str) -> bool:
    return iso in find_dates(text)
