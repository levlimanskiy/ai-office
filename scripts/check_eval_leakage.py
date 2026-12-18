#!/usr/bin/env python3
"""B5: hash-overlap leakage check across eval sets and few-shot files.

Purpose
-------
Guard eval integrity: make sure the held-out eval sets (the ones the gate is
scored on) are not contaminated by the few-shot examples the model is shown at
inference time. If an eval document is (nearly) identical to a few-shot
example, the model has effectively seen that eval case, and the metric is
inflated.

What it checks
--------------
1. EXACT hash overlap (the core requirement): normalize each document's text
   (lowercase, strip punctuation, collapse whitespace), SHA256 it, and report
   any identical hashes across the sets.
2. NEAR-duplicate overlap (a secondary "review" signal, not a gate): Jaccard
   word-set similarity >= threshold, to catch lightly-edited copies that an
   exact hash would miss. This can false-positive on shared business
   boilerplate, so it is reported for human review and never fails the build.

Severity model (exact overlaps only)
------------------------------------
- FAIL  : an EVAL set (eval_v1 / eval_v2) exactly matches a few-shot example.
          This is real contamination of the gate set. Exits 1.
- WARN  : dev_v1 / drift_v1 / handwritten exactly matches a few-shot example,
          or any cross-set overlap that is not a documented intentional one.
          Reported, exits 0.
- INFO  : a documented intentional relationship (eval_v2 is a superset of
          eval_v1; handwritten is a subset of eval_v1). Exits 0.

The intentional relationships are documented in eval/README.md; keep the two
in sync.

Exit code: 1 if any FAIL-severity overlap, else 0.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
EVAL_DIR = REPO / "eval"
FEWSHOT_DIR = REPO / "prompts" / "v2"

# Jaccard similarity threshold for the near-duplicate "review" signal.
# 0.85 = "shares 85% of its words". Catches lightly-edited copies while
# allowing legitimately similar business documents (same boilerplate,
# different names/numbers). This is a review aid, not a gate.
NEAR_DUP_THRESHOLD = 0.85

# Set roles. EVAL sets are the gate-relevant held-out sets; contamination of
# these by few-shot examples is the serious case.
EVAL_SETS = {"eval_v1", "eval_v2"}
DEV_SETS = {"dev_v1"}
DRIFT_SETS = {"drift_v1"}
SUBSET_SETS = {"handwritten"}  # intentionally a subset of eval_v1

# (set_a, set_b) pairs that are intentional by design (see eval/README.md).
# Order-insensitive.
INTENTIONAL_PAIRS = {
    frozenset({"eval_v1", "eval_v2"}),   # eval_v2 is a superset of eval_v1
    frozenset({"eval_v1", "handwritten"}),  # handwritten is a subset of eval_v1
    frozenset({"eval_v2", "handwritten"}),  # transitive
}


def normalize(text: str) -> str:
    """Lowercase, remove punctuation, collapse whitespace."""
    text = text.lower()
    text = re.sub(r"[^\w\s]", "", text, flags=re.UNICODE)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def hash_text(text: str) -> str:
    return hashlib.sha256(normalize(text).encode("utf-8")).hexdigest()


def word_set(text: str) -> set[str]:
    """Tokenize normalized text into a set of words (for Jaccard similarity)."""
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
    """Extract document texts from a few-shot file.

    Format: blocks separated by blank lines, each block is
      Документ:
      <document text lines>
      Ответ:
      <JSON response>
    We take the lines between 'Документ:' and 'Ответ:'.
    """
    content = path.read_text(encoding="utf-8")
    docs: list[str] = []
    current: list[str] = []
    in_doc = False
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("Документ:"):
            in_doc = True
            current = []
        elif stripped.startswith("Ответ:"):
            in_doc = False
            if current:
                docs.append("\n".join(current))
        elif in_doc:
            current.append(line)
    return docs


def severity_for(pair: frozenset[str], involves_fewshot: bool) -> str:
    """Classify an exact overlap between two named sets.

    'fewshot' is used as the pseudo-name for the few-shot side.
    """
    if pair in INTENTIONAL_PAIRS:
        return "INFO"
    if involves_fewshot:
        other = (pair - {"fewshot"})
        other_set = next(iter(other))
        if other_set in EVAL_SETS:
            return "FAIL"
        return "WARN"
    # Cross-set overlap that is not intentional and not few-shot related.
    return "WARN"


def main() -> int:
    # --- load all sets ---
    sets: dict[str, dict[str, str]] = {}  # name -> {hash: id}
    set_texts: dict[str, list[tuple[str, str]]] = {}  # name -> [(id, text)]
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

    # --- load few-shot ---
    fewshot_texts: list[str] = []
    for fs_file in sorted(FEWSHOT_DIR.glob("fewshot*.txt")):
        fewshot_texts.extend(load_fewshot_texts(fs_file))
    fewshot_hashes = {hash_text(t): f"fewshot:{i}" for i, t in enumerate(fewshot_texts)}
    fewshot_words = [word_set(t) for t in fewshot_texts]

    # --- exact hash overlap ---
    findings: list[tuple[str, str]] = []  # (severity, line)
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

    # --- set <-> few-shot exact overlap ---
    for name in set_names:
        overlap = sets[name].keys() & fewshot_hashes.keys()
        for h in sorted(overlap):
            pair = frozenset({name, "fewshot"})
            sev = severity_for(pair, involves_fewshot=True)
            findings.append((sev, f"{name}:{sets[name][h]}  ==  {fewshot_hashes[h]}"))

    # --- near-duplicate check (Jaccard) — review signal, not a gate ---
    near_dups: list[str] = []
    # set <-> set
    for i, name_a in enumerate(set_names):
        for name_b in set_names[i + 1:]:
            if frozenset({name_a, name_b}) in INTENTIONAL_PAIRS:
                continue  # already explained by the exact-overlap INFO
            for id_a, text_a in set_texts[name_a]:
                words_a = word_set(text_a)
                for id_b, text_b in set_texts[name_b]:
                    sim = jaccard(words_a, word_set(text_b))
                    if sim >= NEAR_DUP_THRESHOLD:
                        near_dups.append(f"{sim:.2f}  {name_a}:{id_a}  ~  {name_b}:{id_b}")
    # set <-> few-shot
    for name in set_names:
        for id_a, text_a in set_texts[name]:
            words_a = word_set(text_a)
            for j, ws in enumerate(fewshot_words):
                sim = jaccard(words_a, ws)
                if sim >= NEAR_DUP_THRESHOLD:
                    near_dups.append(f"{sim:.2f}  {name}:{id_a}  ~  fewshot:{j}")

    # --- report ---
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
