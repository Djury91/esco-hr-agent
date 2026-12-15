"""The 95% Wilson score interval of a proportion (DESIGN 15.2, T-41).

Sixteen questions are few: every rate of the report carries its count and this interval, never a
bare percentage. The interval stays inside [0, 1] and is not degenerate at 0 or at n, which is why
it is used instead of the normal approximation.
"""

from math import sqrt
from typing import Final, NamedTuple

Z_95: Final = 1.96


class Tally(NamedTuple):
    """`k` of `n`: a count of successes (or a sum) over the things looked at."""

    k: float
    n: int


def wilson(k: float, n: int, z: float = Z_95) -> tuple[float, float] | None:
    """The interval of `k` successes in `n` trials, or `None` when there is no trial (`n == 0`).

    `k` is an integer count for a rate; a fractional `k` is refused so that a mean is never
    presented as a proportion.
    """
    if n < 0 or k < 0 or k > n or int(k) != k:
        raise ValueError(f"érvénytelen arány: {k}/{n}")
    if n == 0:
        return None
    p = k / n
    denominator = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denominator
    half = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    lower = 0.0 if k == 0 else max(0.0, centre - half)
    upper = 1.0 if k == n else min(1.0, centre + half)
    return lower, upper
