"""Closed-form prices and Greeks for European options."""

import math

_SQRT2 = math.sqrt(2.0)
_SQRT_2PI = math.sqrt(2.0 * math.pi)


def norm_pdf(x):
    return math.exp(-0.5 * x * x) / _SQRT_2PI


def norm_cdf(x):
    return 0.5 * math.erfc(-x / _SQRT2)


def bs_price(S0, K, r, sigma, T, call):
    """Black-Scholes price."""
    discounted_strike = K * math.exp(-r * T)
    spread = sigma * math.sqrt(T)
    if spread == 0.0:
        # No randomness left: the option is worth its discounted intrinsic value.
        intrinsic = S0 - discounted_strike if call else discounted_strike - S0
        return max(intrinsic, 0.0)
    d1 = (math.log(S0 / K) + (r + 0.5 * sigma * sigma) * T) / spread
    d2 = d1 - spread
    if call:
        return S0 * norm_cdf(d1) - discounted_strike * norm_cdf(d2)
    return discounted_strike * norm_cdf(-d2) - S0 * norm_cdf(-d1)


def bs_greeks(S0, K, r, sigma, T, call):
    """Return (delta, gamma, vega, theta).

    Vega is per volatility point (0.01). Theta is per calendar day.
    """
    discounted_strike = K * math.exp(-r * T)
    spread = sigma * math.sqrt(T)
    if spread == 0.0:
        if S0 > discounted_strike:
            exercise = 1.0
        elif S0 < discounted_strike:
            exercise = 0.0
        else:
            exercise = 0.5
        carry = r * discounted_strike / 365.0 if T > 0.0 else 0.0
        if call:
            return exercise, 0.0, 0.0, -carry * exercise
        return exercise - 1.0, 0.0, 0.0, carry * (1.0 - exercise)

    root_t = math.sqrt(T)
    d1 = (math.log(S0 / K) + (r + 0.5 * sigma * sigma) * T) / spread
    d2 = d1 - spread
    density = norm_pdf(d1)
    gamma = density / (S0 * spread)
    vega = S0 * density * root_t / 100.0
    decay = -(S0 * density * sigma) / (2.0 * root_t)
    if call:
        delta = norm_cdf(d1)
        theta = (decay - r * discounted_strike * norm_cdf(d2)) / 365.0
    else:
        delta = -norm_cdf(-d1)
        theta = (decay + r * discounted_strike * norm_cdf(-d2)) / 365.0
    return delta, gamma, vega, theta


def merton_price(S0, K, r, sigma, T, lam, mu_j, sigma_j, call):
    """Merton (1976) jump diffusion price: Black-Scholes prices averaged over
    the number of jumps before expiry."""
    log_jump = mu_j + 0.5 * sigma_j * sigma_j
    k_bar = math.exp(log_jump) - 1.0
    mean = lam * math.exp(log_jump) * T
    if mean == 0.0:
        return bs_price(S0, K, r, sigma, T, call)
    # Calls get most of their value near `mean` jumps and puts near lam * T jumps.
    peak = max(mean, lam * T)
    last = math.ceil(peak + 12.0 * math.sqrt(peak) + 40.0)
    total = 0.0
    for n in range(last + 1):
        weight = math.exp(-mean + n * math.log(mean) - math.lgamma(n + 1.0))
        sigma_n = math.sqrt(sigma * sigma + n * sigma_j * sigma_j / T)
        r_n = r - lam * k_bar + n * log_jump / T
        total += weight * bs_price(S0, K, r_n, sigma_n, T, call)
    return total
