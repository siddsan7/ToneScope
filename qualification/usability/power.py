"""Exact paired sample size for the unassisted task pilot (standard library only).

Each musician attempts a task in both arms. The test is the exact McNemar test:
a two-sided binomial test at p=0.5 on the discordant pairs (success in one arm
only). Power counts rejections in favor of the Microscope. No simulation.
"""
from functools import lru_cache
import math

ALPHA, TARGET_POWER, LIMIT = 0.05, 0.80, 600
# (label, true Microscope rate, true baseline rate)
SCENARIOS = [("gate rates", 0.90, 0.75), ("both higher", 0.95, 0.80),
             ("mid range", 0.80, 0.65), ("near half", 0.575, 0.425)]


def pmf(k, n, p):
    if p <= 0 or p >= 1:
        return float(k == (n if p >= 1 else 0))
    return math.exp(math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)
                    + k * math.log(p) + (n - k) * math.log1p(-p))


def p_value(wins, losses):
    n = wins + losses
    tail = sum(math.comb(n, k) for k in range(min(wins, losses) + 1))
    return min(1.0, 2 * tail / 2 ** n)


@lru_cache(maxsize=None)
def critical_wins(discordant):
    """Fewest Microscope-only successes that reject, or None if none can."""
    for wins in range(discordant // 2 + 1, discordant + 1):
        if p_value(wins, discordant - wins) <= ALPHA:
            return wins
    return None


@lru_cache(maxsize=None)
def reject_given(discordant, share):
    first = critical_wins(discordant)
    if first is None:
        return 0.0
    return math.fsum(pmf(k, discordant, share) for k in range(first, discordant + 1))


def discordance(microscope, baseline, joint):
    """Return (P microscope only, P baseline only) for a joint-outcome assumption."""
    if joint == "nested":  # nobody succeeds with the baseline but fails with Microscope
        return microscope - baseline, 0.0
    return microscope * (1 - baseline), baseline * (1 - microscope)  # independent


def power(n, only_microscope, only_baseline):
    total = only_microscope + only_baseline
    share = only_microscope / total
    return math.fsum(pmf(d, n, total) * reject_given(d, share) for d in range(n + 1))


def sample_size(only_microscope, only_baseline):
    """(first n reaching target power, n from which it stays there up to LIMIT)."""
    curve = [power(n, only_microscope, only_baseline) for n in range(1, LIMIT + 1)]
    first = next(n for n, value in enumerate(curve, 1) if value >= TARGET_POWER)
    below = [n for n, value in enumerate(curve, 1) if value < TARGET_POWER]
    stable = below[-1] + 1
    if stable > LIMIT:
        raise ValueError("raise LIMIT")
    return first, stable


def check():
    assert p_value(6, 0) == 0.03125 and p_value(5, 0) == 0.0625
    assert critical_wins(5) is None and critical_wins(6) == 6
    assert all(2 * reject_given(d, 0.5) <= ALPHA for d in range(1, 120))
    assert abs(power(6, 1.0 - 1e-12, 1e-12) - 1) < 1e-9
    # Brute force over every paired outcome table for a small cohort.
    n, a, b = 9, 0.4, 0.1
    brute = sum(math.factorial(n) / (math.factorial(w) * math.factorial(l) * math.factorial(n - w - l))
                * a ** w * b ** l * (1 - a - b) ** (n - w - l)
                for w in range(n + 1) for l in range(n + 1 - w) if w > l and p_value(w, l) <= ALPHA)
    assert abs(brute - power(n, a, b)) < 1e-12


def main():
    check()
    print(f"exact McNemar, two-sided alpha {ALPHA}, target power {TARGET_POWER}")
    print("scenario | rates | joint outcomes | only Microscope | only baseline | pairs (first) | pairs (stable) | power at 5 | power at 8")
    for label, microscope, baseline in SCENARIOS:
        for joint in ("nested", "independent"):
            only = discordance(microscope, baseline, joint)
            first, stable = sample_size(*only)
            print(f"{label} | {microscope:g} vs {baseline:g} | {joint} | {only[0]:.4f} | {only[1]:.4f} | "
                  f"{first} | {stable} | {power(5, *only):.3f} | {power(8, *only):.3f}")


if __name__ == "__main__":
    main()
