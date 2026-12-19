from __future__ import annotations

_ELLIPSIS = "\n[… текст сокращён …]\n"


def truncate_head_tail(text: str, max_chars: int, head_ratio: float = 0.6) -> tuple[str, bool]:
    if len(text) <= max_chars:
        return text, False
    if not 0.0 < head_ratio < 1.0:
        raise ValueError("head_ratio must be in (0, 1)")
    head_len = int(max_chars * head_ratio)
    tail_len = max(0, max_chars - head_len - len(_ELLIPSIS))
    tail = text[-tail_len:] if tail_len else ""
    return text[:head_len] + _ELLIPSIS + tail, True


def truncate_head(text: str, max_chars: int) -> tuple[str, bool]:
    if len(text) <= max_chars:
        return text, False
    return text[:max_chars], True
