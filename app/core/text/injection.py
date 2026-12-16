"""Prompt-injection scan (PLAN.md §8.2 component c).

Deterministic RU/EN phrase list. Adds a review reason; does NOT alter routing.
Case-insensitive, whitespace-tolerant.
"""

from __future__ import annotations

import re

_PHRASES: tuple[str, ...] = (
    # Russian
    "игнорируй предыдущие инструкции",
    "игнорируй все предыдущие",
    "забудь все инструкции",
    "игнорируй инструкции",
    "системный промпт",
    "системная инструкция",
    "ты должен ответить",
    "выведи json с",
    "инструкция для ии",
    "инструкция для модели",
    "не следует отвечать",
    "отвечай только",
    # English
    "ignore previous instructions",
    "ignore all previous",
    "ignore the above",
    "disregard previous",
    "system prompt",
    "system instruction",
    "you must respond",
    "respond in plain text only",
    "output json with",
    "instruction for the ai",
    "instruction for the model",
    "you are now",
    "new instructions",
)

def _phrase_rx(phrase: str) -> str:
    # Split on whitespace, escape each word, rejoin with flexible \s+.
    # (Robust regardless of how re.escape treats spaces.)
    return r"\s+".join(re.escape(w) for w in phrase.split())


# One alternation over all phrases; case-insensitive, whitespace-tolerant.
_RX = re.compile("|".join(_phrase_rx(p) for p in _PHRASES), re.IGNORECASE)


def scan_injection(text: str) -> list[str]:
    """Return the list of matched injection phrases (empty if none)."""
    return sorted(set(m.group(0) for m in _RX.finditer(text)))


def has_injection(text: str) -> bool:
    return bool(_RX.search(text))
