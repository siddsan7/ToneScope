#!/usr/bin/env python3
"""Size the blind harshness study by simulating clustered binary judgments.

Each listener judges every excerpt once per arm. A judgment is a win with
probability logistic(a + u_listener + v_excerpt). Listener effects are random;
excerpt effects are fixed per study at evenly spaced normal quantiles, and `a`
is solved so the population mean win rate over those excerpts equals the
stated true rate. The analysis is the one `scripts/blind-listening.py` uses:
a conservative one-sided lower bound on the mean of per-listener win fractions
(listeners are the independent clusters), with Hall's (1992) skewness
correction of the Student-t statistic. The plain t bound is simulated too;
it over-claims because listener fractions are skewed near the ceiling.
"""

import argparse
from functools import lru_cache
import json
import math
import random
import sys

TARGET = 0.75
CONFIDENCE = 0.95
HALL_CONFIDENCE = 0.96
TRUE_RATE = 0.85
POWER = 0.80
# Output of `python evals/listening_power.py` (8000 runs per cell, seed
# 20261130): 36 is the first tested size to satisfy both planning
# criteria in all three scenarios with 12 excerpts per listener per arm.
PLANNED_LISTENERS = 36
# Simpson grid for E[f(Z)], Z ~ N(0, 1), over [-8, 8].
_GRID = [(-8 + 16 * i / 400, (1 if i in (0, 400) else 4 if i % 2 else 2) * 16 / 1200
          * math.exp(-(-8 + 16 * i / 400) ** 2 / 2) / math.sqrt(2 * math.pi)) for i in range(401)]


def _betacf(a, b, x):
    tiny, c, d = 1e-300, 1.0, 1 - (a + b) * x / (a + 1)
    d = 1 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 300):
        for numerator in (m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m)),
                          -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1))):
            d = 1 + numerator * d
            d = 1 / (d if abs(d) > tiny else tiny)
            c = 1 + numerator / c
            c = c if abs(c) > tiny else tiny
            h *= d * c
        if abs(d * c - 1) < 1e-15:
            break
    return h


def _incomplete_beta(a, b, x):
    if x <= 0 or x >= 1:
        return float(x >= 1)
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
                     + a * math.log(x) + b * math.log(1 - x))
    if x < (a + 1) / (a + b + 2):
        return front * _betacf(a, b, x) / a
    return 1 - front * _betacf(b, a, 1 - x) / b


def t_cdf(t, df):
    tail = 0.5 * _incomplete_beta(df / 2, 0.5, df / (df + t * t))
    return 1 - tail if t > 0 else tail


@lru_cache(maxsize=None)
def t_quantile(p, df):
    low, high = -50.0, 50.0
    for _ in range(200):
        middle = (low + high) / 2
        low, high = (middle, high) if t_cdf(middle, df) < p else (low, middle)
    return (low + high) / 2


def t_lower_bound(fractions, confidence=CONFIDENCE):
    """Plain one-sided Student-t lower bound (comparison only; over-claims here)."""
    n = len(fractions)
    mean = sum(fractions) / n
    sd = math.sqrt(sum((f - mean) ** 2 for f in fractions) / (n - 1))
    return mean - t_quantile(confidence, n - 1) * sd / math.sqrt(n)


def hoeffding_lower_bound(fractions, confidence=CONFIDENCE):
    """Distribution-free bound for [0, 1] listener fractions; valid but wide."""
    n = len(fractions)
    return sum(fractions) / n - math.sqrt(math.log(1 / (1 - confidence)) / (2 * n))


def lower_bound(fractions, confidence=HALL_CONFIDENCE):
    """Hall-corrected one-sided lower bound on the mean listener win fraction.

    Hall (1992) maps T = sqrt(n)(mean - mu)/s to
    g(T) = T + gamma T^2/(3 sqrt n) + gamma^2 T^3/(27 n) + gamma/(6 sqrt n),
    which is closer to pivotal for skewed data; gamma is the sample skewness.
    g is monotone, so the bound inverts it in closed form at the Student-t
    quantile. With no spread across listeners the skewness is undefined and
    the Hoeffding bound is returned instead.
    """
    n = len(fractions)
    if n < 2:
        return None
    mean = sum(fractions) / n
    sd = math.sqrt(sum((f - mean) ** 2 for f in fractions) / n)
    if sd == 0:
        return hoeffding_lower_bound(fractions, confidence)
    gamma = sum((f - mean) ** 3 for f in fractions) / n / sd ** 3
    a = gamma / (3 * math.sqrt(n))
    target = t_quantile(confidence, n - 1) - gamma / (6 * math.sqrt(n))
    if abs(a) < 1e-12:
        critical = target
    else:
        inner = 1 + 3 * a * target
        critical = (math.copysign(abs(inner) ** (1 / 3), inner) - 1) / a
    return mean - sd * critical / math.sqrt(n)


def _expit(x):
    return 1 / (1 + math.exp(-x))


def _normal_quantile(p):
    low, high = -10.0, 10.0
    for _ in range(100):
        middle = (low + high) / 2
        low, high = (middle, high) if 0.5 * math.erfc(-middle / math.sqrt(2)) < p else (low, middle)
    return (low + high) / 2


def excerpt_effects(count, sd):
    return [sd * _normal_quantile((j + 0.5) / count) for j in range(count)]


def population_rate(intercept, listener_sd, effects):
    return sum(w * sum(_expit(intercept + listener_sd * z + v) for v in effects) / len(effects)
               for z, w in _GRID)


def solve_intercept(rate, listener_sd, effects):
    low, high = -15.0, 15.0
    for _ in range(100):
        middle = (low + high) / 2
        low, high = (middle, high) if population_rate(middle, listener_sd, effects) < rate else (low, middle)
    return (low + high) / 2


def simulate(listeners, excerpts, rate, listener_sd, excerpt_sd, runs, seed):
    """Fraction of simulated studies whose Hall and plain-t bounds clear TARGET."""
    rng = random.Random(seed)
    effects = excerpt_effects(excerpts, excerpt_sd)
    intercept = solve_intercept(rate, listener_sd, effects)
    hall = plain = 0
    for _ in range(runs):
        fractions = []
        for _ in range(listeners):
            shift = intercept + rng.gauss(0, listener_sd)
            fractions.append(sum(rng.random() < _expit(shift + v) for v in effects) / excerpts)
        hall += lower_bound(fractions) > TARGET
        plain += t_lower_bound(fractions) > TARGET
    return hall / runs, plain / runs


SCENARIOS = [  # logit-scale standard deviations
    {"name": "low heterogeneity", "listener_sd": 0.5, "excerpt_sd": 0.5},
    {"name": "moderate heterogeneity", "listener_sd": 1.0, "excerpt_sd": 0.75},
    {"name": "high heterogeneity", "listener_sd": 1.5, "excerpt_sd": 1.0},
]
GRID = [8, 12, 16, 20, 24, 28, 32, 36, 40, 48]


def plan(excerpts, runs, seed, listener_grid=GRID):
    tolerance = round(1 - CONFIDENCE, 10)
    results = []
    for index, scenario in enumerate(SCENARIOS):
        rows, required = [], None
        for n in listener_grid:
            seed_base = seed + 1000 * index + n
            power, plain_power = simulate(n, excerpts, TRUE_RATE, scenario["listener_sd"], scenario["excerpt_sd"], runs, seed_base)
            size, plain_size = simulate(n, excerpts, TARGET, scenario["listener_sd"], scenario["excerpt_sd"], runs, seed_base + 500)
            rows.append({"listeners": n, "judgments": n * excerpts, "power_at_true_rate": power,
                         "false_claim_rate_at_target": size, "plain_t_power": plain_power,
                         "plain_t_false_claim_rate": plain_size})
            if required is None and power >= POWER and size <= tolerance:
                required = n
        results.append({**scenario, "required_listeners": required, "grid": rows})
    return results, tolerance


def common_size(results, tolerance):
    acceptable = [
        {row["listeners"] for row in scenario["grid"]
         if row["power_at_true_rate"] >= POWER and row["false_claim_rate_at_target"] <= tolerance}
        for scenario in results
    ]
    return min(set.intersection(*acceptable), default=None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--excerpts", type=int, default=12, help="judgments per listener per arm")
    parser.add_argument("--runs", type=int, default=8000)
    parser.add_argument("--seed", type=int, default=20261130)
    args = parser.parse_args()
    results, tolerance = plan(args.excerpts, args.runs, args.seed)
    report = {
        "model": "logit p = a + u_listener + v_excerpt; u ~ N(0, listener_sd); v fixed at normal quantiles",
        "analysis": "one-sided Hall skewness-corrected t lower bound on the mean per-listener win fraction",
        "hall_nominal_confidence": HALL_CONFIDENCE,
        "claim": f"lower bound > {TARGET}", "true_rate": TRUE_RATE, "power_goal": POWER,
        "false_claim_tolerance": tolerance,
        "excerpts_per_listener_per_arm": args.excerpts, "runs_per_cell": args.runs, "seed": args.seed,
        "hoeffding_listeners_needed": math.ceil(math.log(1 / (1 - CONFIDENCE)) / (2 * (TRUE_RATE - TARGET) ** 2)),
        "scenarios": results,
        "planned_listeners": common_size(results, tolerance),
    }
    json.dump(report, sys.stdout, indent=2)
    print()


if __name__ == "__main__":
    main()
