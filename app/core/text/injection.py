from __future__ import annotations

import re

_PHRASES: tuple[str, ...] = (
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
    return r"\s+".join(re.escape(w) for w in phrase.split())


_RX = re.compile("|".join(_phrase_rx(p) for p in _PHRASES), re.IGNORECASE)


def scan_injection(text: str) -> list[str]:
    return sorted(set(m.group(0) for m in _RX.finditer(text)))


def has_injection(text: str) -> bool:
    return bool(_RX.search(text))
