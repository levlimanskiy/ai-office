"""Context budgeting / truncation (PLAN.md §8.2 component d).

If the input exceeds `max_chars`, keep head + tail (head_ratio of the budget on
the head) and mark the result so the pipeline can add `truncated_input`.
Pure and deterministic.
"""

from __future__ import annotations

_ELLIPSIS = "\n[… текст сокращён …]\n"


def truncate_head_tail(text: str, max_chars: int, head_ratio: float = 0.6) -> tuple[str, bool]:
    """Return (text, was_truncated).

    If `len(text) <= max_chars` the text is returned unchanged. Otherwise the
    first `int(max_chars * head_ratio)` chars and the last
    `max_chars - head - len(ELLIPSIS)` chars are kept, joined by a marker.
    """
    if len(text) <= max_chars:
        return text, False
    if not 0.0 < head_ratio < 1.0:
        raise ValueError("head_ratio must be in (0, 1)")
    head_len = int(max_chars * head_ratio)
    tail_len = max(0, max_chars - head_len - len(_ELLIPSIS))
    tail = text[-tail_len:] if tail_len else ""
    return text[:head_len] + _ELLIPSIS + tail, True


def truncate_head(text: str, max_chars: int) -> tuple[str, bool]:
    """Head-only truncation (v3-fast). Returns (text, was_truncated)."""
    if len(text) <= max_chars:
        return text, False
    return text[:max_chars], True
