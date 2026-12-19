#!/usr/bin/env python3

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
EVAL_DIR = REPO / "eval"
FEWSHOT_DIR = REPO / "prompts" / "v2"

NEAR_DUP_THRESHOLD = 0.85

EVAL_SETS = {"eval_v1", "eval_v2"}
DEV_SETS = {"dev_v1"}
DRIFT_SETS = {"drift_v1"}
SUBSET_SETS = {"handwritten"}

INTENTIONAL_PAIRS = {
    frozenset({"eval_v1", "eval_v2"}),
    frozenset({"eval_v1", "handwritten"}),
    frozenset({"eval_v2", "handwritten"}),
}


def normalize(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^\w\s]", "", text, flags=re.UNICODE)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def hash_text(text: str) -> str:
    return hashlib.sha256(normalize(text).encode("utf-8")).hexdigest()


def word_set(text: str) -> set[str]:
    return set(normalize(text).split())


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def load_jsonl(path: Path) -> list[dict]:
    records = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def load_fewshot_texts(path: Path) -> list[str]:
    content = path.read_text(encoding="utf-8")
    docs: list[str] = []
    current: list[str] = []
    in_doc = False
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith(("Document:", "Документ:")):
            in_doc = True
            current = []
        elif stripped.startswith(("Answer:", "Ответ:")):
            in_doc = False
            if current:
                docs.append("\n".join(current))
        elif in_doc:
            current.append(line)
    return docs


def severity_for(pair: frozenset[str], involves_fewshot: bool) -> str:
    if pair in INTENTIONAL_PAIRS:
        return "INFO"
    if involves_fewshot:
        other = (pair - {"fewshot"})
        other_set = next(iter(other))
        if other_set in EVAL_SETS:
            return "FAIL"
        return "WARN"
    return "WARN"


def main() -> int:
    sets: dict[str, dict[str, str]] = {}
    set_texts: dict[str, list[tuple[str, str]]] = {}
    for name, filename in [
        ("dev_v1", "dev_v1.jsonl"),
        ("eval_v1", "eval_v1.jsonl"),
        ("drift_v1", "drift_v1.jsonl"),
        ("eval_v2", "eval_v2.jsonl"),
        ("handwritten", "handwritten.jsonl"),
    ]:
        path = EVAL_DIR / filename
        if not path.exists():
            continue
        records = load_jsonl(path)
        sets[name] = {}
        set_texts[name] = []
        for r in records:
            h = hash_text(r["text"])
            sets[name][h] = r.get("id", "?")
            set_texts[name].append((r.get("id", "?"), r["text"]))

    fewshot_texts: list[str] = []
    for fs_file in sorted(FEWSHOT_DIR.glob("fewshot*.txt")):
        fewshot_texts.extend(load_fewshot_texts(fs_file))
    fewshot_hashes = {hash_text(t): f"fewshot:{i}" for i, t in enumerate(fewshot_texts)}
    fewshot_words = [word_set(t) for t in fewshot_texts]

    findings: list[tuple[str, str]] = []
    set_names = list(sets.keys())
    for i, name_a in enumerate(set_names):
        for name_b in set_names[i + 1:]:
            overlap = sets[name_a].keys() & sets[name_b].keys()
            for h in sorted(overlap):
                pair = frozenset({name_a, name_b})
                sev = severity_for(pair, involves_fewshot=False)
                findings.append(
                    (sev, f"{name_a}:{sets[name_a][h]}  ==  {name_b}:{sets[name_b][h]}")
                )

    for name in set_names:
        overlap = sets[name].keys() & fewshot_hashes.keys()
        for h in sorted(overlap):
            pair = frozenset({name, "fewshot"})
            sev = severity_for(pair, involves_fewshot=True)
            findings.append((sev, f"{name}:{sets[name][h]}  ==  {fewshot_hashes[h]}"))

    near_dups: list[str] = []
    for i, name_a in enumerate(set_names):
        for name_b in set_names[i + 1:]:
            if frozenset({name_a, name_b}) in INTENTIONAL_PAIRS:
                continue
            for id_a, text_a in set_texts[name_a]:
                words_a = word_set(text_a)
                for id_b, text_b in set_texts[name_b]:
                    sim = jaccard(words_a, word_set(text_b))
                    if sim >= NEAR_DUP_THRESHOLD:
                        near_dups.append(f"{sim:.2f}  {name_a}:{id_a}  ~  {name_b}:{id_b}")
    for name in set_names:
        for id_a, text_a in set_texts[name]:
            words_a = word_set(text_a)
            for j, ws in enumerate(fewshot_words):
                sim = jaccard(words_a, ws)
                if sim >= NEAR_DUP_THRESHOLD:
                    near_dups.append(f"{sim:.2f}  {name}:{id_a}  ~  fewshot:{j}")

    total_sets = sum(len(v) for v in sets.values())
    print(f"Checked {len(sets)} sets ({total_sets} docs) + {len(fewshot_texts)} few-shot examples")
    print(f"  sets: {', '.join(f'{k}({len(v)})' for k, v in sets.items())}")
    print(f"  near-dup review threshold: Jaccard >= {NEAR_DUP_THRESHOLD}")
    print()

    fails = [line for sev, line in findings if sev == "FAIL"]
    warns = [line for sev, line in findings if sev == "WARN"]
    infos = [line for sev, line in findings if sev == "INFO"]

    if infos:
        print(f"INFO  {len(infos)} intentional overlap(s) (documented in eval/README.md):")
        for line in infos:
            print(f"  {line}")
    if warns:
        print(f"WARN  {len(warns)} overlap(s) to review (not a gate failure):")
        for line in warns:
            print(f"  {line}")
    if fails:
        print(f"FAIL  {len(fails)} eval-set contamination(s) by few-shot examples:")
        for line in fails:
            print(f"  {line}")
    if not (infos or warns or fails):
        print("  no exact hash overlaps found")

    if near_dups:
        print(f"\nREVIEW  {len(near_dups)} near-duplicate(s) >= {NEAR_DUP_THRESHOLD} "
              f"(may be shared boilerplate; human review, not a gate):")
        for line in near_dups:
            print(f"  {line}")

    print()
    if fails:
        print("RESULT: FAIL — eval set contaminated by few-shot examples")
        return 1
    print("RESULT: PASS — no eval-set contamination by few-shot examples")
    return 0


if __name__ == "__main__":
    sys.exit(main())
