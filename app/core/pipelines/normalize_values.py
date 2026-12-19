from __future__ import annotations

import re

from app.core.text.amounts import _canonical as _canonical_amount
from app.core.text.inn import inn_ok

_MISSING = {"", "null", "none", "нет", "н/д", "нп", "не указано", "-", "—"}

_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_NUMERIC_DATE = re.compile(r"^(\d{1,2})[./-](\d{1,2})[./-](\d{4})$")


def is_missing(v: str | None) -> bool:
    if v is None:
        return True
    return v.strip().lower() in _MISSING


def normalize_date(v: str | None) -> str | None:
    if is_missing(v):
        return None
    s = v.strip()
    m = _ISO.match(s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 2000 <= y <= 2100 and 1 <= mo <= 12 and 1 <= d <= 31:
            return s
        return None
    m = _NUMERIC_DATE.match(s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= d <= 31 and 1 <= mo <= 12 and 2000 <= y <= 2100:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    return None


def normalize_amount(v: str | None) -> str | None:
    if is_missing(v):
        return None
    return _canonical_amount(v.strip())


def normalize_inn(v: str | None) -> tuple[str | None, bool]:
    if is_missing(v):
        return None, False
    digits = re.sub(r"\D", "", v)
    if len(digits) in (10, 12):
        return (digits, True) if inn_ok(digits) else (None, True)
    return None, False


_CURRENCIES = {"RUB", "USD", "EUR", "OTHER"}


def normalize_currency(v: str | None) -> str | None:
    if is_missing(v):
        return None
    s = v.strip().upper()
    return s if s in _CURRENCIES else None


def normalize_str(v: str | None, max_len: int) -> str | None:
    if is_missing(v):
        return None
    s = v.strip()
    if not s:
        return None
    return s[:max_len]


def to_internal(flat: dict, with_rationale: bool) -> dict:
    out: dict = {}
    if with_rationale:
        out["rationale"] = (flat.get("rationale") or "")[:240]
    out["doc_type"] = flat.get("doc_type")
    out["department"] = flat.get("department")
    out["document_number"] = normalize_str(flat.get("document_number"), 64)
    out["document_date"] = normalize_date(flat.get("document_date"))
    out["deadline_date"] = normalize_date(flat.get("deadline_date"))
    out["sender_name"] = normalize_str(flat.get("sender_name"), 200)
    inn, _looked = normalize_inn(flat.get("sender_inn"))
    out["sender_inn"] = inn
    out["recipient_name"] = normalize_str(flat.get("recipient_name"), 200)
    out["total_amount"] = normalize_amount(flat.get("total_amount"))
    out["currency"] = normalize_currency(flat.get("currency"))
    return out
