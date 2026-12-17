#!/usr/bin/env python3
"""Secret scanner for CI (PLAN.md §15, §14.6).

Scans the files git would ship (tracked + untracked-but-not-ignored) for
high-confidence secret patterns. Exits 0 when clean, 1 when a candidate is
found. Deliberately high-precision (few false positives) — it is a tripwire,
not a DLP engine.

Usage:  python scripts/check_no_secrets.py
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# High-confidence secret patterns (avoid matching documented placeholders,
# env-var *names*, or example values that are clearly not real credentials).
_AWS_SECRET = (
    r"(?i)aws.{0,20}secret.{0,20}['\"]?\s*[:=]\s*['\"]?[A-Za-z0-9/+=]{40}"
)
_PEM_KEY = r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----"
_PRIVKEY_MAT = r"(?i)private[_-]?key\s*[:=]\s*['\"][A-Za-z0-9+/=]{32,}['\"]"
_CRED_ASSIGN = (
    r"(?i)\b(api[_-]?key|apikey|secret|token|passwd|password"
    r"|auth[_-]?token|access[_-]?key)\b\s*[:=]\s*['\"]?[A-Za-z0-9+/=_\-]{20,}['\"]?"
)

PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("AWS access key id", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("AWS secret access key", re.compile(_AWS_SECRET)),
    ("PEM private key", re.compile(_PEM_KEY)),
    ("GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("Private key material", re.compile(_PRIVKEY_MAT)),
    # Generic high-entropy credential assignment (name looks like a secret,
    # value is a long token). Excludes obvious placeholders.
    ("credential assignment", re.compile(_CRED_ASSIGN)),
]

# Values that are clearly placeholders / documentation, not real secrets.
PLACEHOLDER = re.compile(
    r"(?i)(your[_-]?|example|placeholder|changeme|redacted|xxx+|<.*>|dummy|sample|fake|test[_-]?token|none|null|true|false)"
)

MAX_BYTES = 2_000_000  # skip anything larger (binaries, datasets, wheels)


def _candidate_files() -> list[Path]:
    """Tracked files + untracked files that are not gitignored."""
    files: set[Path] = set()
    try:
        tracked = subprocess.run(
            ["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True
        ).stdout.splitlines()
        untracked = subprocess.run(
            ["git", "ls-files", "--others", "--exclude-standard"],
            cwd=REPO, capture_output=True, text=True, check=True,
        ).stdout.splitlines()
    except (subprocess.CalledProcessError, FileNotFoundError):
        # Not a git repo (shouldn't happen in CI); fall back to a tree walk.
        return [p for p in REPO.rglob("*") if p.is_file()]
    for rel in tracked + untracked:
        p = (REPO / rel).resolve()
        if p.is_file():
            files.add(p)
    return sorted(files)


def _is_binary(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            chunk = fh.read(4096)
    except OSError:
        return True
    return b"\x00" in chunk


def scan_file(path: Path) -> list[tuple[int, str, str]]:
    findings: list[tuple[int, str, str]] = []
    try:
        text = path.read_text(encoding="utf-8", errors="strict")
    except (UnicodeDecodeError, OSError):
        return findings
    for lineno, line in enumerate(text.splitlines(), start=1):
        for name, pat in PATTERNS:
            m = pat.search(line)
            if not m:
                continue
            if PLACEHOLDER.search(m.group(0)):
                continue
            findings.append((lineno, name, line.strip()[:120]))
    return findings


def main() -> int:
    findings_total = 0
    for path in _candidate_files():
        rel = path.relative_to(REPO)
        if path.stat().st_size > MAX_BYTES or _is_binary(path):
            continue
        for lineno, name, snippet in scan_file(path):
            findings_total += 1
            print(f"  {rel}:{lineno}  [{name}]  {snippet}")
    if findings_total:
        msg = f"\ncheck_no_secrets: {findings_total} candidate secret(s) found"
        print(msg + " — review before shipping.")
        return 1
    print("check_no_secrets: clean (no high-confidence secret patterns).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
