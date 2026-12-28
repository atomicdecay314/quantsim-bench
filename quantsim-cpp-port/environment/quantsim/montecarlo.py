"""Monte Carlo prices and finite-difference Greeks."""

import math

from .rng import Rng

_VOL_BUMP = 0.001
_ONE_DAY = 1.0 / 365.0


def mc_price(S0, K, r, sigma, T, steps, paths, seed, antithetic, lam, mu_j, sigma_j, call):
    """Return (price, standard error) for Merton jump diffusion.

    With lam = 0 this is geometric Brownian motion. With antithetic sampling,
    each pair of mirrored paths counts as one sample.
    """
    rng = Rng(seed)
    dt = T / steps
    k_bar = math.exp(mu_j + 0.5 * sigma_j * sigma_j) - 1.0
    drift = (r - lam * k_bar - 0.5 * sigma * sigma) * dt
    diffusion = sigma * math.sqrt(dt)
    discount = math.exp(-r * T)

    def payoff(log_return):
        terminal = S0 * math.exp(log_return)
        gain = terminal - K if call else K - terminal
        return discount * max(gain, 0.0)

    samples = []
    for _ in range(paths // 2 if antithetic else paths):
        x = 0.0
        mirror = 0.0
        for _ in range(steps):
            jumps = rng.poisson(lam * dt)
            jump_mean = 0.0
            jump_noise = 0.0
            if jumps > 0:
                jump_mean = jumps * mu_j
                jump_noise = math.sqrt(jumps) * sigma_j * rng.normal()
            noise = diffusion * rng.normal() + jump_noise
            x += drift + jump_mean + noise
            mirror += drift + jump_mean - noise
        if antithetic:
            samples.append(0.5 * (payoff(x) + payoff(mirror)))
        else:
            samples.append(payoff(x))

    n = len(samples)
    price = math.fsum(samples) / n
    variance = math.fsum((s - price) ** 2 for s in samples) / (n - 1)
    return price, math.sqrt(variance / n)


def spot_grid(lo, hi, points):
    if points == 1:
        return [lo]
    return [lo + (hi - lo) * i / (points - 1) for i in range(points)]


def mc_ladder(spots, K, r, sigma, T, paths, seed, call):
    """Return [(delta, gamma, vega, theta), ...], one entry for each spot.

    Every price in every row uses the same normal draws, so the noise largely
    cancels in the differences. Units match analytic.bs_greeks.
    """
    rng = Rng(seed)
    draws = [rng.normal() for _ in range(paths)]

    def price(spot, vol, tau):
        drift = (r - 0.5 * vol * vol) * tau
        diffusion = vol * math.sqrt(tau)
        gains = []
        for z in draws:
            terminal = spot * math.exp(drift + diffusion * z)
            gain = terminal - K if call else K - terminal
            gains.append(max(gain, 0.0))
        return math.exp(-r * tau) * math.fsum(gains) / paths

    rows = []
    for spot in spots:
        bump = 0.01 * spot
        mid = price(spot, sigma, T)
        up = price(spot + bump, sigma, T)
        down = price(spot - bump, sigma, T)
        delta = (up - down) / (2.0 * bump)
        gamma = (up - 2.0 * mid + down) / (bump * bump)
        vol_up = price(spot, sigma + _VOL_BUMP, T)
        vol_down = price(spot, sigma - _VOL_BUMP, T)
        vega = (vol_up - vol_down) / (2.0 * _VOL_BUMP) / 100.0
        theta = price(spot, sigma, T - _ONE_DAY) - mid if T > _ONE_DAY else 0.0
        rows.append((delta, gamma, vega, theta))
    return rows
