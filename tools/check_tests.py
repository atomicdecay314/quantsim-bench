#!/usr/bin/env python3
"""Check the hidden tests themselves.

Each wrong solution is the reference solution with one mistake; the tests must reject
it. Each valid variant does the job differently; the tests must accept it. Must run as
root, because the tests use chroot.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TASK = Path(__file__).resolve().parent.parent / "quantsim-cpp-port"

DIRECT_PRICER = """
class SpotPricer {
public:
    SpotPricer(const std::vector<double>& draws, const Market& m)
        : K_(m.K), call_(m.call), discount_(std::exp(-m.r * m.T)) {
        for (double z : draws) growth_.push_back(std::exp((m.r - 0.5 * m.sigma * m.sigma) * m.T + m.sigma * std::sqrt(m.T) * z));
    }
    double operator()(double spot) const {
        double total = 0.0;
        for (double g : growth_) total += std::max(call_ ? spot * g - K_ : K_ - spot * g, 0.0);
        return discount_ * total / static_cast<double>(growth_.size());
    }
private:
    double K_;
    bool call_;
    double discount_;
    std::vector<double> growth_;
};

}  // namespace
"""

# name -> list of (file, old text, new text)
WRONG = {
    "Merton weights use lam, as in the JavaScript version": [
        ("analytic.cpp", "j.lam * std::exp(log_jump) * m.T", "j.lam * m.T")],
    "Merton series stops at the first small weight": [
        ("analytic.cpp", "        Market term = m;", "        if (weight < 1e-12) return total;\n        Market term = m;")],
    "Merton series stops when the weights fade, too early for puts": [
        ("analytic.cpp", "        Market term = m;", "        if (n > mean && weight < 1e-18) return total;\n        Market term = m;")],
    "normal CDF from the 5-digit textbook approximation": [
        ("analytic.cpp", "return 0.5 * std::erfc(-x / M_SQRT2);",
         "double t = 1 / (1 + 0.2316419 * std::fabs(x)); double p = norm_pdf(x) * t * (0.319381530 + t * (-0.356563782"
         " + t * (1.781477937 + t * (-1.821255978 + t * 1.330274429)))); return x >= 0 ? 1 - p : p;")],
    "normal CDF loses the lower tail": [
        ("analytic.cpp", "return 0.5 * std::erfc(-x / M_SQRT2);", "return 0.5 * (1.0 + std::erf(x / M_SQRT2));")],
    "zero volatility divides by zero": [
        ("analytic.cpp", "if (spread == 0.0) return std::max(m.call ? S0 - strike : strike - S0, 0.0);", "")],
    "theta per year": [("analytic.cpp", "* norm_cdf(d2)) / 365.0", "* norm_cdf(d2))")],
    "second Box-Muller value thrown away": [("rng.cpp", "has_spare_ = true;", "")],
    "spare normal survives into the next request": [
        ("montecarlo.cpp", "    Rng rng(seed);\n    const double dt", "    static Rng rng(seed);\n    const double dt")],
    "diffusion drawn before the jump": [
        ("montecarlo.cpp", "            const int jumps", "            const double z = rng.normal();\n            const int jumps"),
        ("montecarlo.cpp", "diffusion * rng.normal() + jump_noise", "diffusion * z + jump_noise")],
    "mirrored path keeps the jump noise": [
        ("montecarlo.cpp", "mirror += drift + jump_mean - noise;", "mirror += drift + jump_mean - noise + 2.0 * jump_noise;")],
    "standard error divides by n": [("montecarlo.cpp", "/ (n - 1.0) / n", "/ n / n")],
    "seed cut to 32 bits": [("montecarlo.cpp", "Rng rng(seed);", "Rng rng(static_cast<std::uint32_t>(seed));")],
    "spot grid misses the last point": [("montecarlo.cpp", "* i / (points - 1)", "* i / points")],
    "tomorrow priced with today's discount": [
        ("montecarlo.cpp", "has_tomorrow ? pricer(m.sigma, m.T - kOneDay) : price",
         "has_tomorrow ? SpotPricer(draws, {m.K, m.r * (m.T - kOneDay) / m.T, m.sigma, m.T, m.call}) : price")],
    "volatility bump stopped at zero": [
        ("montecarlo.cpp", "pricer(m.sigma - kVolBump, m.T)", "pricer(std::max(m.sigma - kVolBump, 0.0), m.T)")],
    "numbers parsed by strtod alone": [("protocol.cpp", "if (!looks_real(text)) return std::nullopt;", "")],
    "bad values reported before unknown fields": [
        ("protocol.cpp", 'if (!known) throw RequestError("unknown " + std::string(key));', "if (!known) continue;")],
    "only 6 digits printed": [("protocol.cpp", "%.17g", "%.6g")],
    "comments must start in column one": [("main.cpp", "text[first] == '#'", "text[0] == '#'")],
    "every path revisited for every spot": [("montecarlo.cpp", "DIRECT", DIRECT_PRICER)],
}

VALID = {
    "plain sums in place of compensated ones": [
        ("montecarlo.cpp", "carry_ += std::fabs(sum_) >= std::fabs(x) ? (sum_ - t) + x : (x - t) + sum_;", "")],
    "output flushed after every line": [("main.cpp", "<< '\\n';", "<< std::endl;")],
    "15 digits printed": [("protocol.cpp", "%.17g", "%.15g")],
    "erfc computed in long double": [
        ("analytic.cpp", "0.5 * std::erfc(-x / M_SQRT2)", "static_cast<double>(0.5L * std::erfc(-static_cast<long double>(x) / std::sqrt(2.0L)))")],
    "growth sorted the other way": [
        ("montecarlo.cpp", "std::sort(growth_.begin(), growth_.end(), std::greater<>());",
         "std::sort(growth_.begin(), growth_.end()); std::reverse(growth_.begin(), growth_.end());")],
}


def grade(edits):
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "cpp"
        shutil.copytree(TASK / "solution" / "src", source)
        for name, old, new in edits:
            path = source / name
            text = path.read_text()
            if old == "DIRECT":
                start, end = text.index("// Prices one option"), text.index("}  // namespace\n")
                text = text[:start] + new + text[end + len("}  // namespace\n"):]
            else:
                assert old in text, f"edit no longer applies: {old}"
                text = text.replace(old, new)
            path.write_text(text)
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rfE", "--tb=line",
             str(TASK / "tests" / "test_outputs.py")],
            env={**os.environ, "QUANTSIM_CPP": str(source), "PYTHONDONTWRITEBYTECODE": "1"},
            capture_output=True, text=True,
        )
    failed = re.findall(r"^(?:FAILED|ERROR) \S+::(\S+)", result.stdout, re.M)
    broken_build = "build failed" in result.stdout
    return result.returncode, failed, broken_build


def main():
    if os.geteuid() != 0:
        sys.exit("run as root: the tests use chroot")
    jobs = [("reject", n, e) for n, e in WRONG.items()] + [("accept", n, e) for n, e in VALID.items()]
    problems = 0
    with ThreadPoolExecutor(max(1, (os.cpu_count() or 2) - 1)) as pool:
        for (goal, name, _), (code, failed, broken) in zip(jobs, pool.map(lambda j: grade(j[2]), jobs)):
            right = not broken and (code == 1 if goal == "reject" else code == 0)
            problems += not right
            detail = "did not build" if broken else ", ".join(failed) or "passed everything"
            print(f"{'ok  ' if right else 'FAIL'} {goal} | {name} | {detail}")
    print(f"{len(WRONG)} wrong, {len(VALID)} valid, {problems} problems")
    sys.exit(problems > 0)


if __name__ == "__main__":
    main()
