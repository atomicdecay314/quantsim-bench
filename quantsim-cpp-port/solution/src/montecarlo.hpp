#pragma once

#include <cstdint>
#include <vector>

#include "analytic.hpp"

struct Estimate {
    double price, standard_error;
};

Estimate mc_price(double S0, const Market& m, const Jumps& j, int steps, int paths,
                  std::uint64_t seed, bool antithetic);

std::vector<double> spot_grid(double lo, double hi, int points);

std::vector<Greeks> mc_ladder(const std::vector<double>& spots, const Market& m, int paths,
                              std::uint64_t seed);
