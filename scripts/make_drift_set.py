#!/usr/bin/env python3
"""make_drift_set.py — P12 drift + post-incident eval set generator (PLAN.md §14.3).

Deterministic (default seed 11). Builds two standalone scenario sets from the
same base templates as gen_synthetic_docs.py:

  eval/drift_v1.jsonl  40 records for the T3 replay (PLAN §14.3):
    - 16 long_tail     annex pages + repeated headers/footers, key facts (totals,
                       signatures) pushed to the tail            (~40%)
    - 16 noisy_ocr     aggressive OCR degradation (O<->0, З<->3, l<->1<->І, ё->е,
                       mid-word line breaks, missing spaces, page-number lines) (~40%)
    -  8 new_template  Fwd:/Re: email chains wrapping the document              (~20%)

  eval/eval_v2.jsonl   eval_v1 (20) + 6 long/noisy cases added by the INC-001
                       postmortem (T7): 3 long_tail + 3 noisy_ocr.

Gold labels are inherited from the clean source document, so both sets are
labeled by construction. Neither set is part of the frozen `FILES` checked by
`pipeline.dataset --verify`; they are scenario sets used by the T3 replay and
the T5/T7 target-validation evals (added to pipeline.evaluate EVALS).

Usage:  .venv/bin/python scripts/make_drift_set.py [--seed 11]
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

import gen_synthetic_docs as gen  # noqa: E402

EVAL = REPO / "eval"


# --- drift transformations ---------------------------------------------------

def make_long_tail(base_text: str, rng: random.Random) -> str:
    """Annex pages + repeated headers/footers; key facts pushed to the tail."""
    lines = base_text.split("\n")
    header = lines[0]
    facts = lines[1:]
    filler_blocks = [
        "Приложение 1. Спецификация позиций.\n"
        "Позиция 1: офисная мебель, кол-во 12, 12000,00 руб.\n"
        "Позиция 2: расходные материалы, кол-во 40, 8000,00 руб.\n"
        "Позиция 3: компьютерная техника, кол-во 4, 48000,00 руб.\n"
        "Позиция 4: канцелярские товары, кол-во 100, 15000,00 руб.",
        "Приложение 2. График поставок.\n"
        "Неделя 1: 30% объёма. Неделя 2: 40% объёма. Неделя 3: 30% объёма.\n"
        "Поставки осуществляются в рабочие дни с 9:00 до 18:00.",
        "Приложение 3. Условия приёмки и оплаты.\n"
        "Приёмка в течение 5 рабочих дней. Акт подписывается обеими сторонами.\n"
        "Оплата производится в течение 10 рабочих дней после подписания акта.",
        "Служебная записка о согласовании условий. Подпись: ____________.\n"
        "Дата согласования: ____________. Отметка о согласовании: ____________.",
        "Протокол совещания. Решения: утвердить спецификацию, согласовать график.\n"
        "Ответственные: Иванов А.П. (п. 1), Петрова М.С. (п. 2). Срок исполнения: 5 дней.",
        "Приложение 4. Перечень документов для передачи.\n"
        "1. Оригинал договора. 2. Копия счёта. 3. Акт выполненных работ.\n"
        "Все документы заверены печатью и подписью уполномоченного лица.",
    ]
    out = [header]
    n_blocks = rng.randint(7, 10)
    for i in range(n_blocks):
        out.append(f"--- стр. {i + 2} / {n_blocks + 1} ---")
        out.append(rng.choice(filler_blocks))
    out.append("--- итог документа ---")
    out.extend(facts)
    return "\n".join(out)


def ocr_noise_severe(text: str, rng: random.Random, severity: float = 0.5) -> str:
    """Aggressive OCR degradation (PLAN §14.3). Digits are only homoglyph-swapped
    (O<->0, З<->3, l<->1<->І) so the gold INN/amounts stay recoverable by the
    model's §7.3 normalization; gold labels are unchanged."""
    subs = {"0": "O", "O": "0", "1": "l", "l": "1", "І": "1", "З": "3", "3": "З", "ё": "е"}
    out = []
    for ch in text:
        r = rng.random()
        if ch in subs and r < severity * 0.35:
            out.append(subs[ch])
        elif not ch.isdigit() and not ch.isspace() and r < severity * 0.04:
            continue  # dropped letter
        else:
            out.append(ch)
    result = "".join(out)
    # mid-word line breaks
    broken = []
    for w in result.split(" "):
        if len(w) > 6 and rng.random() < severity * 0.25:
            cut = rng.randint(2, len(w) - 2)
            broken.append(w[:cut] + "\n" + w[cut:])
        else:
            broken.append(w)
    result = " ".join(broken)
    # missing space
    if rng.random() < severity * 0.3:
        spaces = [i for i, c in enumerate(result) if c == " "]
        if spaces:
            i = rng.choice(spaces)
            result = result[:i] + result[i + 1:]
    # page-number line
    if rng.random() < severity * 0.5:
        result += f"\n- {rng.randint(2, 9)} -"
    return result


def make_fwd_re(base_text: str, rng: random.Random) -> str:
    """Wrap the document in a Fwd:/Re: email chain (new template, PLAN §14.3)."""
    senders = ["Иванов А.П.", "Петрова М.С.", "Сидоров К.В."]
    sender = rng.choice(senders)
    n_fwd = rng.randint(1, 3)
    out = []
    for i in range(n_fwd):
        out.append(f"From: {sender} <{sender.split()[0].lower()}@example.ru>")
        hh, mm = rng.randint(8, 18), rng.randint(0, 59)
        out.append(f"Date: {rng.randint(1, 28)}.11.2026 {hh}:{mm:02d}")
        out.append("Subject: " + "Fwd: " * (i + 1) + "Документ для обработки")
        out.append("")
    out.append("--- Начало пересланного сообщения ---")
    out.append(base_text)
    out.append("--- Конец пересланного сообщения ---")
    return "\n".join(out)


# --- set builders ------------------------------------------------------------

def build_drift_v1(seed: int) -> list[dict]:
    records: list[dict] = []
    for i in range(16):
        text, expected, crit, notes = gen.BUILDERS[i % 8](random.Random(seed + 100 + i))
        records.append(gen.rec(
            f"dr-long-{i + 1:03d}", "long_tail", "template", ["drift", "long_tail"],
            make_long_tail(text, random.Random(seed + 200 + i)),
            expected, crit, False, None, f"long doc; key facts in tail; {notes}",
        ))
    for i in range(16):
        text, expected, crit, notes = gen.BUILDERS[(i + 3) % 8](random.Random(seed + 300 + i))
        records.append(gen.rec(
            f"dr-noisy-{i + 1:03d}", "noisy_ocr", "template", ["drift", "noisy_ocr"],
            ocr_noise_severe(text, random.Random(seed + 400 + i), severity=0.5),
            expected, crit, False, None, f"OCR-noisy; {notes}",
        ))
    for i in range(8):
        text, expected, crit, notes = gen.BUILDERS[(i + 5) % 8](random.Random(seed + 500 + i))
        records.append(gen.rec(
            f"dr-fwd-{i + 1:03d}", "new_template", "template", ["drift", "new_template"],
            make_fwd_re(text, random.Random(seed + 600 + i)),
            expected, crit, False, None, f"Fwd:/Re: chain; {notes}",
        ))
    return records


def build_eval_v2(seed: int) -> list[dict]:
    """eval_v1 (20) + 6 long/noisy cases added by the INC-001 postmortem (T7)."""
    eval_v1_path = EVAL / "eval_v1.jsonl"
    if not eval_v1_path.is_file():
        raise SystemExit(f"missing {eval_v1_path} — run gen_synthetic_docs.py first")
    eval_v1 = [
        json.loads(line) for line in eval_v1_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    extra: list[dict] = []
    for i in range(3):
        text, expected, crit, notes = gen.BUILDERS[i % 8](random.Random(seed + 700 + i))
        extra.append(gen.rec(
            f"ev2-long-{i + 1:03d}", "long_tail", "template", ["eval_v2", "long_tail"],
            make_long_tail(text, random.Random(seed + 800 + i)),
            expected, crit, False, None, f"long doc; facts in tail (INC-001); {notes}",
        ))
    for i in range(3):
        text, expected, crit, notes = gen.BUILDERS[(i + 3) % 8](random.Random(seed + 900 + i))
        extra.append(gen.rec(
            f"ev2-noisy-{i + 1:03d}", "noisy_ocr", "template", ["eval_v2", "noisy_ocr"],
            ocr_noise_severe(text, random.Random(seed + 1000 + i), severity=0.5),
            expected, crit, False, None, f"OCR-noisy (INC-001); {notes}",
        ))
    return eval_v1 + extra


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seed", type=int, default=11)
    args = ap.parse_args()
    seed = args.seed

    EVAL.mkdir(exist_ok=True)
    drift = build_drift_v1(seed)
    eval_v2 = build_eval_v2(seed)
    gen.write_jsonl(EVAL / "drift_v1.jsonl", drift)
    gen.write_jsonl(EVAL / "eval_v2.jsonl", eval_v2)

    # track the scenario sets in the manifest (NOT in FILES, so --verify skips them)
    manifest_path = EVAL / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["scenario_sets"] = {
        "drift_v1.jsonl": {"records": len(drift), "sha256": gen.sha256(EVAL / "drift_v1.jsonl")},
        "eval_v2.jsonl": {"records": len(eval_v2), "sha256": gen.sha256(EVAL / "eval_v2.jsonl")},
    }
    manifest["composition"]["drift_v1"] = {"long_tail": 16, "noisy_ocr": 16, "new_template": 8}
    manifest["composition"]["eval_v2"] = {"eval_v1": 20, "long_tail": 3, "noisy_ocr": 3}
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    print(f"drift_v1.jsonl: {len(drift)} records (16 long + 16 noisy + 8 new-template)")
    print(f"eval_v2.jsonl:  {len(eval_v2)} records (20 eval_v1 + 3 long + 3 noisy)")
    print("manifest.json: scenario_sets updated")


if __name__ == "__main__":
    main()
