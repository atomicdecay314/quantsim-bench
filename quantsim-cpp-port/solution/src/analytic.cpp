#include "analytic.hpp"

#include <algorithm>
#include <cmath>

namespace {

double norm_pdf(double x) { return std::exp(-0.5 * x * x) / std::sqrt(2.0 * M_PI); }

// erfc keeps full relative accuracy in the lower tail, where 1 - cdf would not.
double norm_cdf(double x) { return 0.5 * std::erfc(-x / M_SQRT2); }

}  // namespace

double bs_price(double S0, const Market& m) {
    const double strike = m.K * std::exp(-m.r * m.T);
    const double spread = m.sigma * std::sqrt(m.T);
    if (spread == 0.0) return std::max(m.call ? S0 - strike : strike - S0, 0.0);
    const double d1 = (std::log(S0 / m.K) + (m.r + 0.5 * m.sigma * m.sigma) * m.T) / spread;
    const double d2 = d1 - spread;
    if (m.call) return S0 * norm_cdf(d1) - strike * norm_cdf(d2);
    return strike * norm_cdf(-d2) - S0 * norm_cdf(-d1);
}

Greeks bs_greeks(double S0, const Market& m) {
    const double strike = m.K * std::exp(-m.r * m.T);
    const double spread = m.sigma * std::sqrt(m.T);
    if (spread == 0.0) {
        const double exercise = S0 > strike ? 1.0 : S0 < strike ? 0.0 : 0.5;
        const double carry = m.T > 0.0 ? m.r * strike / 365.0 : 0.0;
        if (m.call) return {exercise, 0.0, 0.0, -carry * exercise};
        return {exercise - 1.0, 0.0, 0.0, carry * (1.0 - exercise)};
    }
    const double root_t = std::sqrt(m.T);
    const double d1 = (std::log(S0 / m.K) + (m.r + 0.5 * m.sigma * m.sigma) * m.T) / spread;
    const double d2 = d1 - spread;
    const double density = norm_pdf(d1);
    const double decay = -(S0 * density * m.sigma) / (2.0 * root_t);
    Greeks g;
    g.gamma = density / (S0 * spread);
    g.vega = S0 * density * root_t / 100.0;
    if (m.call) {
        g.delta = norm_cdf(d1);
        g.theta = (decay - m.r * strike * norm_cdf(d2)) / 365.0;
    } else {
        g.delta = -norm_cdf(-d1);
        g.theta = (decay + m.r * strike * norm_cdf(-d2)) / 365.0;
    }
    return g;
}

double merton_price(double S0, const Market& m, const Jumps& j) {
    const double log_jump = j.mu_j + 0.5 * j.sigma_j * j.sigma_j;
    const double k_bar = std::exp(log_jump) - 1.0;
    // The weights use the risk-neutral intensity lam * (1 + k_bar), not lam:
    // each term discounts at r_n, and this is what makes the sum come out at r.
    const double mean = j.lam * std::exp(log_jump) * m.T;
    if (mean == 0.0) return bs_price(S0, m);
    // Weights rise before they fall, so a small early one is not the end. Calls get most
    // of their value near `mean` jumps and puts near lam * T jumps, so run past both.
    const double peak = std::max(mean, j.lam * m.T);
    const int last = static_cast<int>(std::ceil(peak + 12.0 * std::sqrt(peak) + 40.0));
    double total = 0.0;
    for (int n = 0; n <= last; ++n) {
        const double weight = std::exp(-mean + n * std::log(mean) - std::lgamma(n + 1.0));
        Market term = m;
        term.sigma = std::sqrt(m.sigma * m.sigma + n * j.sigma_j * j.sigma_j / m.T);
        term.r = m.r - j.lam * k_bar + n * log_jump / m.T;
        total += weight * bs_price(S0, term);
    }
    return total;
}
