#!/usr/bin/env python3
"""Check the Python reference against maths that shares no code with it.

A wrong reference would make every test wrong. Needs numpy and scipy.
"""

import math
import random
import sys
from pathlib import Path

import numpy as np
from scipy.integrate import quad
from scipy.stats import norm, poisson

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "quantsim-cpp-port" / "environment"))
sys.dont_write_bytecode = True

from quantsim.analytic import bs_greeks, bs_price, merton_price  # noqa: E402
from quantsim.montecarlo import mc_ladder, mc_price  # noqa: E402
from quantsim.rng import Rng  # noqa: E402

rng = random.Random(1)


def report(name, worst, limit):
    print(f"{'ok  ' if worst <= limit else 'FAIL'} {name}: worst {worst:.2e}, limit {limit:.0e}")
    if worst > limit:
        sys.exit(1)


def by_integration(S0, K, r, sigma, T, call, lam=0.0, mu_j=0.0, sigma_j=0.0):
    """Discounted expected payoff, integrated over the terminal price for each jump count."""
    k_bar = math.exp(mu_j + 0.5 * sigma_j**2) - 1
    total = 0.0
    for n in range(int(lam * T + 12 * math.sqrt(lam * T) + 25)):
        mean = math.log(S0) + (r - lam * k_bar - 0.5 * sigma**2) * T + n * mu_j
        sd = math.sqrt(sigma**2 * T + n * sigma_j**2)
        edge = (math.log(K) - mean) / sd
        gain = lambda z: abs(math.exp(mean + sd * z) - K) * norm.pdf(z)
        lo, hi = (max(edge, -40), max(edge, sd) + 12) if call else (min(edge, 0) - 12, edge)
        total += poisson.pmf(n, lam * T) * quad(gain, lo, hi, epsabs=1e-12, epsrel=1e-11, limit=200)[0]
    return math.exp(-r * T) * total


def random_market():
    return (rng.uniform(60, 160), rng.uniform(60, 160), rng.uniform(-0.05, 0.1),
            rng.uniform(0.1, 0.7), rng.uniform(0.1, 3), rng.random() < 0.5)


worst = max(abs(bs_price(*m) - by_integration(*m)) for m in (random_market() for _ in range(60)))
report("Black-Scholes price against integration", worst, 1e-7)

worst = 0.0
for _ in range(12):
    *m, call = random_market()
    j = (rng.uniform(0.2, 5), rng.uniform(-0.4, 0.4), rng.uniform(0.05, 0.5))
    worst = max(worst, abs(merton_price(*m, *j, call) - by_integration(*m, call, *j)))
report("Merton price against integration", worst, 1e-6)

worst = 0.0
for _ in range(300):
    S0, K, r, sigma, T, _call = random_market()
    j = (rng.uniform(0, 50) / T, rng.uniform(-1, 1), rng.uniform(0, 1))
    call, put = (merton_price(S0, K, r, sigma, T, *j, side) for side in (True, False))
    worst = max(worst, abs(call - put - (S0 - K * math.exp(-r * T))))
report("Merton put-call parity over the whole allowed range", worst, 1e-7)

worst = 0.0
for _ in range(60):
    S0, K, r, sigma, T, call = random_market()
    f = lambda s=S0, v=sigma, t=T: bs_price(s, K, r, v, t, call)
    h = 1e-3
    numeric = (
        (f(s=S0 + h) - f(s=S0 - h)) / (2 * h),
        (f(s=S0 + 0.05) - 2 * f() + f(s=S0 - 0.05)) / 0.05**2,
        (f(v=sigma + 1e-5) - f(v=sigma - 1e-5)) / 2e-5 / 100,
        (f(t=T - 1e-5) - f(t=T + 1e-5)) / 2e-5 / 365,
    )
    worst = max(worst, *(abs(a - b) for a, b in zip(bs_greeks(S0, K, r, sigma, T, call), numeric)))
report("Greeks against numerical derivatives", worst, 1e-6)

mix = Rng(1234567)  # the splitmix64 outputs for this seed are widely published
published = [6457827717110365317, 3203168211198807973, 9817491932198370423, 4593380528125082431]
report("splitmix64 seeding against published values", float(mix._s != published), 0.0)

draws = Rng(99)
z = np.array([draws.normal() for _ in range(200_000)])
report("normal draws, moments in standard errors",
       max(abs(z.mean()) * 447, abs(z.var() - 1) * 316, abs((z**3).mean()) * 115), 4.0)
n = np.array([draws.poisson(2.5) for _ in range(100_000)])
report("Poisson draws, mean and variance in standard errors",
       max(abs(n.mean() - 2.5) * 200, abs(n.var() - 2.5) * 80), 4.0)

worst = 0.0
for antithetic in (0, 1):
    for call in (True, False):
        args = (100, 105, 0.03, 0.25, 1.5)
        j = (1.2, -0.15, 0.2)
        price, error = mc_price(*args, 6, 40_000, 5, antithetic, *j, call)
        worst = max(worst, abs(price - merton_price(*args, *j, call)) / error)
report("Monte Carlo against Merton, in standard errors", worst, 4.0)

row = mc_ladder([100.0], 100, 0.05, 0.2, 1.0, 200_000, 8, True)[0]
exact = bs_greeks(100, 100, 0.05, 0.2, 1.0, True)
report("ladder against exact Greeks, relative", max(abs(a / b - 1) for a, b in zip(row, exact)), 0.03)
