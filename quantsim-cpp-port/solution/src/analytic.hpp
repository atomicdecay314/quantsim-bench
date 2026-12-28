#pragma once

struct Market {
    double K, r, sigma, T;
    bool call;
};

struct Jumps {
    double lam, mu_j, sigma_j;
};

struct Greeks {
    double delta, gamma, vega, theta;
};

double bs_price(double S0, const Market& m);
Greeks bs_greeks(double S0, const Market& m);
double merton_price(double S0, const Market& m, const Jumps& j);
