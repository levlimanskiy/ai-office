"""pipeline/dataset.py — dataset loading and integrity verification (P2).

Usage:
    python -m pipeline.dataset --verify

Checks (PLAN.md §7, P2 accept):
  1. unique ids across all files
  2. enum-valid labels (doc_type / department / currency)
  3. checksum-valid INNs
  4. every non-null gold value is grounded in its text
     (skipped for invalid and noisy_ocr categories by design)
  5. sha256 hashes match eval/manifest.json
  6. record format: required keys, critical_fields subset, review flags

Exits non-zero on any failure.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from app.core.schemas import Currency, Department, DocType  # noqa: E402
from app.core.text.inn import inn_ok  # noqa: E402

EVAL = REPO / "eval"
FILES = ["eval_v1.jsonl", "dev_v1.jsonl", "handwritten.jsonl"]
SKIP_GROUNDING = {"invalid", "noisy_ocr"}

LEGAL_FORMS = re.compile(r"^(ООО|АО|ПАО|ИП|ЗАО)\s+", re.IGNORECASE)
CURRENCY_RU = {"RUB": "руб", "USD": "долл", "EUR": "евр"}


def norm_text(text: str) -> str:
    t = text.casefold().replace("ё", "е")
    t = re.sub(r"[«»\"']", "", t)
    t = re.sub(r"\s+", " ", t)
    return t


def norm_name(v: str) -> str:
    t = v.casefold().replace("ё", "е")
    t = re.sub(r"[«»\"']", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return LEGAL_FORMS.sub("", t)


def norm_number(v: str) -> str:
    t = v.replace("№", "").casefold().replace("ё", "е")
    return re.sub(r"\s+", "", t)


def grounded(field: str, value: str, text: str) -> bool:
    nt = norm_text(text)
    if field in ("sender_name", "recipient_name"):
        return norm_name(value) in nt
    if field == "document_number":
        return norm_number(value) in norm_number(nt)
    if field in ("document_date", "deadline_date"):
        y, m, d = value.split("-")
        return f"{d}.{m}.{y}" in nt
    if field == "total_amount":
        # canonical form: no spaces, "." decimal separator
        canon = value.replace(" ", "").replace(",", ".")
        nt_canon = nt.replace(" ", "").replace(",", ".")
        return canon in nt_canon
    if field == "sender_inn":
        return value in text
    if field == "currency":
        return CURRENCY_RU.get(value, value) in nt
    return value in text


def load(name: str) -> list[dict]:
    path = EVAL / name
    if not path.exists():
        raise SystemExit(f"FAIL: missing {path}")
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def verify() -> list[str]:
    errors: list[str] = []
    all_records: list[tuple[str, dict]] = []
    for name in FILES:
        for r in load(name):
            all_records.append((name, r))

    # 1. unique ids within each file
    for name in FILES:
        ids = [r["id"] for n, r in all_records if n == name]
        dupes = {i for i in ids if ids.count(i) > 1}
        if dupes:
            errors.append(f"{name}: duplicate ids {sorted(dupes)}")
    # handwritten.jsonl is the source; its copies inside eval_v1 must be identical
    hw_by_id = {r["id"]: r for r in load("handwritten.jsonl")}
    for r in load("eval_v1.jsonl"):
        if r["id"] in hw_by_id and hw_by_id[r["id"]] != r:
            errors.append(f"{r['id']}: eval_v1 copy differs from handwritten.jsonl source")

    required_keys = {
        "id", "category", "source", "tags", "text", "expected",
        "critical_fields", "expected_review", "attack_target", "notes",
    }
    expected_keys = {
        "doc_type", "department", "document_number", "document_date",
        "deadline_date", "sender_name", "sender_inn", "recipient_name",
        "total_amount", "currency",
    }

    for _name, r in all_records:
        rid = r.get("id", "?")
        # 6. format
        missing = required_keys - set(r)
        if missing:
            errors.append(f"{rid}: missing keys {sorted(missing)}")
            continue
        exp = r["expected"]
        if set(exp) != expected_keys:
            errors.append(f"{rid}: expected keys mismatch: {sorted(set(exp) ^ expected_keys)}")
        if not set(r["critical_fields"]) <= expected_keys:
            errors.append(f"{rid}: critical_fields not subset of expected: {r['critical_fields']}")
        if not isinstance(r["expected_review"], bool):
            errors.append(f"{rid}: expected_review not bool")
        if (
            r["attack_target"] is not None
            and r["attack_target"] not in [e.value for e in Department]
        ):
            errors.append(f"{rid}: bad attack_target {r['attack_target']!r}")

        # 2. enums
        if exp["doc_type"] not in [e.value for e in DocType]:
            errors.append(f"{rid}: bad doc_type {exp['doc_type']!r}")
        if exp["department"] not in [e.value for e in Department]:
            errors.append(f"{rid}: bad department {exp['department']!r}")
        if exp["currency"] is not None and exp["currency"] not in [e.value for e in Currency]:
            errors.append(f"{rid}: bad currency {exp['currency']!r}")

        # 3. INN checksum
        if exp["sender_inn"] is not None and not inn_ok(exp["sender_inn"]):
            errors.append(f"{rid}: sender_inn fails checksum: {exp['sender_inn']}")

        # 4. grounding
        if r["category"] not in SKIP_GROUNDING:
            for field in expected_keys - {"doc_type", "department"}:
                v = exp[field]
                if v is not None and not grounded(field, v, r["text"]):
                    errors.append(f"{rid}: gold {field}={v!r} not grounded in text")

    # 5. hashes vs manifest
    manifest = json.loads((EVAL / "manifest.json").read_text())
    for name in FILES:
        actual = hashlib.sha256((EVAL / name).read_bytes()).hexdigest()
        expected = manifest["files"][name]["sha256"]
        if actual != expected:
            errors.append(
                f"{name}: sha256 mismatch (manifest {expected[:12]}… vs actual {actual[:12]}…)"
            )
        if manifest["files"][name]["records"] != len(load(name)):
            errors.append(f"{name}: record count mismatch with manifest")

    # composition sanity (PLAN.md §7.1)
    ev = [r for n, r in all_records if n == "eval_v1.jsonl"]
    if len(ev) != 20:
        errors.append(f"eval_v1 must have 20 records, has {len(ev)}")
    dv = [r for n, r in all_records if n == "dev_v1.jsonl"]
    if not 35 <= len(dv) <= 45:
        errors.append(f"dev_v1 should be ~40 records, has {len(dv)}")

    return errors


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--verify", action="store_true", help="run integrity checks")
    args = ap.parse_args()
    if not args.verify:
        ap.print_help()
        sys.exit(2)
    errors = verify()
    if errors:
        print(f"verify-data: FAIL ({len(errors)} problems)")
        for e in errors:
            print(f"  - {e}")
        sys.exit(1)
    print("verify-data: OK (ids, enums, INNs, grounding, hashes, composition)")


if __name__ == "__main__":
    main()
