#include "protocol.hpp"

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <limits>
#include <map>
#include <optional>
#include <stdexcept>
#include <variant>
#include <vector>

#include "analytic.hpp"
#include "montecarlo.hpp"

namespace {

struct RequestError : std::runtime_error {
    using std::runtime_error::runtime_error;
};

struct Real {
    double lo, hi;
    bool lo_open = false;
};
struct Whole {
    std::uint64_t lo, hi;
};
struct OptionType {};

struct Field {
    std::string_view name;
    std::variant<Real, Whole, OptionType> kind;
    const char* fallback = nullptr;  // null when the field is required
};
using Schema = std::vector<Field>;

struct Value {
    double real = 0.0;
    std::uint64_t whole = 0;
};
using Values = std::map<std::string_view, Value>;

bool is_digit(char c) { return c >= '0' && c <= '9'; }

// strtod alone would also accept hex, "inf", "nan" and leading spaces.
bool looks_real(std::string_view s) {
    std::size_t i = 0;
    const auto digits = [&] {
        const std::size_t start = i;
        while (i < s.size() && is_digit(s[i])) ++i;
        return i - start;
    };
    const auto sign = [&] {
        if (i < s.size() && (s[i] == '+' || s[i] == '-')) ++i;
    };
    sign();
    std::size_t mantissa = digits();
    if (i < s.size() && s[i] == '.') {
        ++i;
        mantissa += digits();
    }
    if (mantissa == 0) return false;
    if (i < s.size() && (s[i] == 'e' || s[i] == 'E')) {
        ++i;
        sign();
        if (digits() == 0) return false;
    }
    return i == s.size();
}

std::optional<Value> parse(const Real& kind, std::string_view text) {
    if (!looks_real(text)) return std::nullopt;
    const double x = std::strtod(std::string(text).c_str(), nullptr);
    if (x < kind.lo || x > kind.hi || (kind.lo_open && x == kind.lo)) return std::nullopt;
    return Value{x, 0};
}

std::optional<Value> parse(const Whole& kind, std::string_view text) {
    constexpr std::uint64_t kMax = std::numeric_limits<std::uint64_t>::max();
    if (text.empty()) return std::nullopt;
    std::uint64_t x = 0;
    for (char c : text) {
        if (!is_digit(c)) return std::nullopt;
        const std::uint64_t digit = static_cast<std::uint64_t>(c - '0');
        if (x > (kMax - digit) / 10) return std::nullopt;
        x = x * 10 + digit;
    }
    if (x < kind.lo || x > kind.hi) return std::nullopt;
    return Value{0.0, x};
}

std::optional<Value> parse(const OptionType&, std::string_view text) {
    if (text == "call") return Value{0.0, 1};
    if (text == "put") return Value{0.0, 0};
    return std::nullopt;
}

Schema join(std::initializer_list<Schema> parts) {
    Schema all;
    for (const Schema& part : parts) all.insert(all.end(), part.begin(), part.end());
    return all;
}

// Field order matters: it decides which problem is reported first.
const std::map<std::string_view, Schema>& schemas() {
    static const std::map<std::string_view, Schema> all = [] {
        const Real positive{0.0, 1e9, true};
        const Schema spot{{"S0", positive}};
        const Schema market{{"K", positive},
                            {"r", Real{-1.0, 1.0}},
                            {"sigma", Real{0.0, 5.0}},
                            {"T", Real{0.0, 50.0}},
                            {"type", OptionType{}, "call"}};
        const Schema jumps{{"lam", Real{0.0, 200.0}, "0"},
                           {"mu_j", Real{-1.0, 1.0}, "0"},
                           {"sigma_j", Real{0.0, 1.0}, "0"}};
        const Schema sampling{
            {"paths", Whole{2, 10'000'000}},
            {"seed", Whole{0, std::numeric_limits<std::uint64_t>::max()}}};
        const Schema stepping{{"steps", Whole{1, 100'000}}, {"antithetic", Whole{0, 1}, "0"}};
        const Schema grid{{"lo", positive}, {"hi", positive}, {"points", Whole{1, 1'000'000}}};
        return std::map<std::string_view, Schema>{
            {"bs", join({spot, market})},
            {"greeks", join({spot, market})},
            {"merton", join({spot, market, jumps})},
            {"mc", join({spot, market, jumps, sampling, stepping})},
            {"ladder", join({grid, market, sampling})}};
    }();
    return all;
}

std::vector<std::string_view> split(std::string_view line) {
    std::vector<std::string_view> tokens;
    std::size_t i = 0;
    while (true) {
        i = line.find_first_not_of(" \t", i);
        if (i == std::string_view::npos) return tokens;
        const std::size_t end = std::min(line.find_first_of(" \t", i), line.size());
        tokens.push_back(line.substr(i, end - i));
        i = end;
    }
}

Values read_fields(const Schema& schema, const std::vector<std::string_view>& tokens) {
    std::map<std::string_view, std::string_view> given;
    for (std::size_t i = 1; i < tokens.size(); ++i) {
        const std::size_t equals = tokens[i].find('=');
        if (equals == std::string_view::npos) throw RequestError("syntax");
        const std::string_view key = tokens[i].substr(0, equals);
        bool known = false;
        for (const Field& field : schema) known = known || field.name == key;
        if (!known) throw RequestError("unknown " + std::string(key));
        if (!given.emplace(key, tokens[i].substr(equals + 1)).second) {
            throw RequestError("duplicate " + std::string(key));
        }
    }

    Values values;
    for (const Field& field : schema) {
        const auto found = given.find(field.name);
        if (found == given.end() && !field.fallback) {
            throw RequestError("missing " + std::string(field.name));
        }
        const std::string_view text = found == given.end() ? field.fallback : found->second;
        const std::optional<Value> value =
            std::visit([&](const auto& kind) { return parse(kind, text); }, field.kind);
        if (!value) throw RequestError("value " + std::string(field.name));
        values[field.name] = *value;
    }
    return values;
}

void append(std::string& out, double x) {
    char buffer[40];
    out.append(buffer, static_cast<std::size_t>(std::snprintf(buffer, sizeof buffer, " %.17g", x)));
}

void append(std::string& out, const Greeks& g) {
    for (double x : {g.delta, g.gamma, g.vega, g.theta}) append(out, x);
}

std::string answer(std::string_view line) {
    const std::vector<std::string_view> tokens = split(line);
    const std::string_view op = tokens.front();
    const auto schema = schemas().find(op);
    if (schema == schemas().end()) throw RequestError("op");
    const Values values = read_fields(schema->second, tokens);

    const auto real = [&](std::string_view key) { return values.at(key).real; };
    const auto whole = [&](std::string_view key) { return values.at(key).whole; };
    const auto count = [&](std::string_view key) { return static_cast<int>(whole(key)); };

    const Market market{real("K"), real("r"), real("sigma"), real("T"), whole("type") == 1};
    Jumps jumps{0.0, 0.0, 0.0};
    if (values.count("lam")) jumps = {real("lam"), real("mu_j"), real("sigma_j")};
    if (jumps.lam * market.T > 50.0) throw RequestError("value lam");

    std::string out = "ok";
    if (op == "bs") {
        append(out, bs_price(real("S0"), market));
    } else if (op == "greeks") {
        append(out, bs_greeks(real("S0"), market));
    } else if (op == "merton") {
        append(out, merton_price(real("S0"), market, jumps));
    } else if (op == "mc") {
        const bool antithetic = whole("antithetic") == 1;
        const int paths = count("paths");
        if (antithetic && (paths % 2 != 0 || paths < 4)) throw RequestError("value paths");
        const Estimate e = mc_price(real("S0"), market, jumps, count("steps"), paths,
                                    whole("seed"), antithetic);
        append(out, e.price);
        append(out, e.standard_error);
    } else {
        if (real("hi") < real("lo")) throw RequestError("value hi");
        const std::vector<double> spots = spot_grid(real("lo"), real("hi"), count("points"));
        for (const Greeks& row : mc_ladder(spots, market, count("paths"), whole("seed"))) {
            append(out, row);
        }
    }
    return out;
}

}  // namespace

std::string handle(std::string_view line) {
    try {
        return answer(line);
    } catch (const RequestError& error) {
        return std::string("err ") + error.what();
    }
}
