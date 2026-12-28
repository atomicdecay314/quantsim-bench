#include "montecarlo.hpp"

#include <algorithm>
#include <cmath>
#include <functional>

#include "rng.hpp"

namespace {

constexpr double kVolBump = 0.001;
constexpr double kOneDay = 1.0 / 365.0;

// Kahan-Babuska summation, to stay close to Python's math.fsum.
class Sum {
public:
    void add(double x) {
        const double t = sum_ + x;
        carry_ += std::fabs(sum_) >= std::fabs(x) ? (sum_ - t) + x : (x - t) + sum_;
        sum_ = t;
    }
    double value() const { return sum_ + carry_; }

private:
    double sum_ = 0.0;
    double carry_ = 0.0;
};

// Prices one option for any spot, for a fixed set of draws, volatility and expiry.
//
// terminal = spot * growth[i], and growth does not depend on the spot. So the paths
// that finish in the money are exactly those with growth above (or below) K / spot.
// Sorting growth once and keeping running totals turns each price into one binary
// search, where a direct port would revisit every path for every spot.
class SpotPricer {
public:
    SpotPricer(const std::vector<double>& draws, const Market& m)
        : K_(m.K), call_(m.call), discount_(std::exp(-m.r * m.T)), growth_(draws.size()),
          total_(draws.size() + 1) {
        const double drift = (m.r - 0.5 * m.sigma * m.sigma) * m.T;
        const double diffusion = m.sigma * std::sqrt(m.T);
        std::transform(draws.begin(), draws.end(), growth_.begin(),
                       [&](double z) { return std::exp(drift + diffusion * z); });
        // Order growth from deepest in the money, so totals start with the few paths
        // that matter for an out-of-the-money option.
        if (call_) {
            std::sort(growth_.begin(), growth_.end(), std::greater<>());
        } else {
            std::sort(growth_.begin(), growth_.end());
        }
        Sum running;
        for (std::size_t i = 0; i < growth_.size(); ++i) {
            running.add(growth_[i]);
            total_[i + 1] = running.value();
        }
    }

    double operator()(double spot) const {
        const auto in_the_money = [&](double g) {
            return call_ ? spot * g > K_ : spot * g < K_;
        };
        const auto end = std::partition_point(growth_.begin(), growth_.end(), in_the_money);
        const std::size_t count = static_cast<std::size_t>(end - growth_.begin());
        const double value = spot * total_[count] - K_ * static_cast<double>(count);
        return discount_ * (call_ ? value : -value) / static_cast<double>(growth_.size());
    }

private:
    double K_;
    bool call_;
    double discount_;
    std::vector<double> growth_;
    std::vector<double> total_;  // total_[k] is the sum of the first k growths
};

}  // namespace

Estimate mc_price(double S0, const Market& m, const Jumps& j, int steps, int paths,
                  std::uint64_t seed, bool antithetic) {
    Rng rng(seed);
    const double dt = m.T / steps;
    const double k_bar = std::exp(j.mu_j + 0.5 * j.sigma_j * j.sigma_j) - 1.0;
    const double drift = (m.r - j.lam * k_bar - 0.5 * m.sigma * m.sigma) * dt;
    const double diffusion = m.sigma * std::sqrt(dt);
    const double discount = std::exp(-m.r * m.T);
    const auto payoff = [&](double log_return) {
        const double terminal = S0 * std::exp(log_return);
        return discount * std::max(m.call ? terminal - m.K : m.K - terminal, 0.0);
    };

    std::vector<double> samples(static_cast<std::size_t>(antithetic ? paths / 2 : paths));
    for (double& sample : samples) {
        double x = 0.0;
        double mirror = 0.0;
        for (int step = 0; step < steps; ++step) {
            // Draw order matters: jump count, then jump size if any, then diffusion.
            const int jumps = rng.poisson(j.lam * dt);
            double jump_mean = 0.0;
            double jump_noise = 0.0;
            if (jumps > 0) {
                jump_mean = jumps * j.mu_j;
                jump_noise = std::sqrt(static_cast<double>(jumps)) * j.sigma_j * rng.normal();
            }
            const double noise = diffusion * rng.normal() + jump_noise;
            x += drift + jump_mean + noise;
            mirror += drift + jump_mean - noise;
        }
        sample = antithetic ? 0.5 * (payoff(x) + payoff(mirror)) : payoff(x);
    }

    const double n = static_cast<double>(samples.size());
    Sum sum;
    for (double s : samples) sum.add(s);
    const double price = sum.value() / n;
    Sum squares;
    for (double s : samples) squares.add((s - price) * (s - price));
    return {price, std::sqrt(squares.value() / (n - 1.0) / n)};
}

std::vector<double> spot_grid(double lo, double hi, int points) {
    if (points == 1) return {lo};
    std::vector<double> spots(static_cast<std::size_t>(points));
    for (int i = 0; i < points; ++i) spots[i] = lo + (hi - lo) * i / (points - 1);
    return spots;
}

std::vector<Greeks> mc_ladder(const std::vector<double>& spots, const Market& m, int paths,
                              std::uint64_t seed) {
    Rng rng(seed);
    std::vector<double> draws(static_cast<std::size_t>(paths));
    for (double& z : draws) z = rng.normal();

    const auto pricer = [&](double sigma, double T) {
        return SpotPricer(draws, {m.K, m.r, sigma, T, m.call});
    };
    const SpotPricer price = pricer(m.sigma, m.T);
    const SpotPricer vol_up = pricer(m.sigma + kVolBump, m.T);
    const SpotPricer vol_down = pricer(m.sigma - kVolBump, m.T);
    const bool has_tomorrow = m.T > kOneDay;
    const SpotPricer tomorrow = has_tomorrow ? pricer(m.sigma, m.T - kOneDay) : price;

    std::vector<Greeks> rows;
    rows.reserve(spots.size());
    for (double spot : spots) {
        const double bump = 0.01 * spot;
        const double mid = price(spot);
        const double up = price(spot + bump);
        const double down = price(spot - bump);
        rows.push_back({(up - down) / (2.0 * bump), (up - 2.0 * mid + down) / (bump * bump),
                        (vol_up(spot) - vol_down(spot)) / (2.0 * kVolBump) / 100.0,
                        has_tomorrow ? tomorrow(spot) - mid : 0.0});
    }
    return rows;
}
