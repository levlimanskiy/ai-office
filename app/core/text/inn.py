"""INN (Russian taxpayer ID) checksum — official algorithm (PLAN.md §8.2).

The checksum is the unit-test oracle: `inn_ok` must accept the valid examples and
reject the invalid one from the plan. `make_inn` generates checksum-valid INNs for
the synthetic documents (never looked up).
"""

from collections.abc import Sequence


def _chk(d: Sequence[int], weights: Sequence[int], n: int) -> int:
    return sum(a * b for a, b in zip(weights, d[:n], strict=True)) % 11 % 10


def inn_ok(s: str) -> bool:
    """Return True if `s` is a checksum-valid 10- or 12-digit INN."""
    if not s.isdigit():
        return False
    d = [int(c) for c in s]
    if len(d) == 10:
        return _chk(d, [2, 4, 10, 3, 5, 9, 4, 6, 8], 9) == d[9]
    if len(d) == 12:
        return (
            _chk(d, [7, 2, 4, 10, 3, 5, 9, 4, 6, 8], 10) == d[10]
            and _chk(d, [3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8], 11) == d[11]
        )
    return False


def make_inn(rng, length: int = 10) -> str:
    """Generate a checksum-valid INN of `length` (10 or 12) using `rng`.

    The check digit(s) are computed directly (the checksum is a function mod 10, so
    exactly one digit satisfies it) — no rejection loop needed.
    """
    if length not in (10, 12):
        raise ValueError("INN length must be 10 or 12")
    body = "".join(str(rng.randint(0, 9)) for _ in range(length - (2 if length == 12 else 1)))
    if set(body) == {"0"}:
        body = body[:-1] + "1" + body[-1]  # avoid an all-zero body
    d = [int(c) for c in body]
    if length == 10:
        c1 = _chk(d, [2, 4, 10, 3, 5, 9, 4, 6, 8], 9)
        return body + str(c1)
    c1 = _chk(d, [7, 2, 4, 10, 3, 5, 9, 4, 6, 8], 10)
    d.append(c1)
    c2 = _chk(d, [3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8], 11)
    return body + str(c1) + str(c2)
