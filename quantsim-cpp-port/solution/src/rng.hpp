#pragma once

#include <cstdint>

// xoshiro256** seeded with splitmix64, matching quantsim/rng.py draw for draw.
class Rng {
public:
    explicit Rng(std::uint64_t seed);

    std::uint64_t next_u64();
    double uniform();
    double normal();
    int poisson(double mean);

private:
    std::uint64_t s_[4];
    double spare_ = 0.0;
    bool has_spare_ = false;
};
