"""What a simulation run can detect (Appendix D).

Task completion is a proportion per copy. With a one-sided test at significance alpha and
the given power, two copies of n calls each detect a gap of

    d = (z_(1-alpha) + z_power) * sqrt(2 p (1 - p) / n)

where p is the completion rate the two copies sit around. A gap far from p (for example
a copy falling to 80% from 90%) has more spread and is detected somewhat less often. No
allowance is made for judge variance, which widens every figure.
"""

from __future__ import annotations

import math
from statistics import NormalDist

_Z = NormalDist()


def _z(alpha: float, power: float, one_sided: bool) -> float:
    a = alpha if one_sided else alpha / 2
    return _Z.inv_cdf(1 - a) + _Z.inv_cdf(power)


def detectable_gap(n: int, p: float = 0.9, alpha: float = 0.05, power: float = 0.8,
                   one_sided: bool = True) -> float | None:
    """Smallest completion gap (a fraction) two copies of n calls each can detect."""
    if n <= 0:
        return None
    p = min(max(p, 0.01), 0.99)  # a perfect or empty run still has some spread
    return _z(alpha, power, one_sided) * math.sqrt(2 * p * (1 - p) / n)


def calls_needed(gap: float, p: float = 0.9, alpha: float = 0.05, power: float = 0.8,
                 one_sided: bool = True) -> int:
    """Calls per copy to detect a completion gap (a fraction)."""
    p = min(max(p, 0.01), 0.99)
    return math.ceil((_z(alpha, power, one_sided) ** 2) * 2 * p * (1 - p) / gap ** 2)


SIZES = [(180, "Broken flows and large regressions"), (500, "Moderate budget"),
         (1000, "Regulated buyers before a canary"), (2800, "An equivalence claim")]


def table(p: float = 0.9, sizes=SIZES) -> list[dict]:
    return [{"calls": n, "gap": detectable_gap(n, p), "use": use} for n, use in sizes]
