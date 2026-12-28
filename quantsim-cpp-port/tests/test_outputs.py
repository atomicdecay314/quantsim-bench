"""Hidden tests for quantsim-cpp-port.

The submitted C++ is built here from source, then run as an unprivileged user in a
directory that holds nothing but the binary. It cannot call Python, read the recorded
answers, or reach the original program.
"""

import json
import math
import os
import random
import resource
import subprocess
import tempfile
import threading
from pathlib import Path

import pytest

SOURCE = Path(os.environ.get("QUANTSIM_CPP", "/app/cpp"))
CASES = json.loads((Path(__file__).parent / "cases.json").read_text())
CPU_SECONDS = 10
WALL_SECONDS = 60
MEMORY_BYTES = 2 * 1024**3
NOBODY = 65534

# operation -> (relative, absolute) error accepted, as promised in instruction.md
TOLERANCE = {
    "bs": (1e-7, 0.0),
    "merton": (1e-7, 0.0),
    "greeks": (1e-7, 1e-10),
    "mc": (1e-7, 1e-10),
    "ladder": (1e-6, 1e-7),
}


@pytest.fixture(scope="session")
def jail():
    sources = sorted(str(p) for p in SOURCE.glob("*.cpp"))
    assert sources, f"no .cpp files in {SOURCE}"
    with tempfile.TemporaryDirectory() as folder:
        os.chmod(folder, 0o755)
        binary = Path(folder) / "quantsim"
        build = subprocess.run(
            ["g++", "-std=c++17", "-O2", "-static", "-o", str(binary), *sources],
            capture_output=True, text=True, timeout=300,
        )
        assert build.returncode == 0, f"build failed:\n{build.stderr[-3000:]}"
        os.chmod(binary, 0o555)
        yield folder


def run(jail, text):
    """Feed text to a new process and return its output lines."""

    def confine():
        resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS + 1))
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_BYTES, MEMORY_BYTES))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        os.chroot(jail)
        os.chdir("/")
        os.setgroups([])
        os.setgid(NOBODY)
        os.setuid(NOBODY)

    with tempfile.TemporaryFile() as stdin, tempfile.TemporaryFile() as stdout:
        stdin.write(text.encode("ascii"))
        stdin.seek(0)
        process = subprocess.Popen(
            ["/quantsim"], stdin=stdin, stdout=stdout, stderr=subprocess.DEVNULL,
            env={}, preexec_fn=confine,
        )
        killer = threading.Timer(WALL_SECONDS, process.kill)
        killer.start()
        try:
            _, status, usage = os.wait4(process.pid, 0)
        finally:
            killer.cancel()
        process.returncode = os.waitstatus_to_exitcode(status)
        cpu = usage.ru_utime + usage.ru_stime
        assert process.returncode == 0, (
            f"exit code {process.returncode} after {cpu:.1f}s of CPU time"
        )
        assert cpu <= CPU_SECONDS, f"used {cpu:.1f}s of CPU time, limit {CPU_SECONDS}s"
        stdout.seek(0)
        return stdout.read().decode("ascii").splitlines()


def numbers(line):
    status, *fields = line.split(" ")
    assert status == "ok", f"expected an ok line, got {line[:80]!r}"
    return [float(x) for x in fields]


def check(op, got, want, request):
    relative, absolute = TOLERANCE[op]
    assert math.isfinite(got), f"{request}: got {got}"
    assert abs(got - want) <= max(relative * abs(want), absolute), (
        f"{request}: got {got!r}, want {want!r}"
    )


@pytest.mark.parametrize("name", list(CASES["groups"]))
def test_group(jail, name):
    """Every request in a group is sent to one process, in order."""
    cases = CASES["groups"][name]
    lines = run(jail, "".join(case["request"] + "\n" for case in cases))
    assert len(lines) == len(cases), f"{len(cases)} requests, {len(lines)} answers"
    for case, line in zip(cases, lines):
        request, want = case["request"], case["answer"]
        if want.startswith("err"):
            assert line == want, f"{request!r}: got {line[:80]!r}, want {want!r}"
            continue
        got, expected = numbers(line), numbers(want)
        assert len(got) == len(expected), f"{request}: {len(got)} numbers"
        for a, b in zip(got, expected):
            check(request.split()[0], a, b, request)


@pytest.mark.parametrize("name", list(CASES["layouts"]))
def test_layout(jail, name):
    """Whole-file checks: blank lines, comments, line endings, missing final newline."""
    layout = CASES["layouts"][name]
    lines = run(jail, layout["input"])
    assert len(lines) == len(layout["answers"])
    for line, want in zip(lines, layout["answers"]):
        if want.startswith("err"):
            assert line == want
        else:
            assert numbers(line) == pytest.approx(numbers(want), rel=1e-7)


def test_put_call_parity(jail):
    """C - P = S0 - K exp(-rT), on inputs that have no recorded answer."""
    rng = random.Random(20261228)
    requests, forwards = [], []
    for i in range(300):
        S0, K = rng.uniform(20, 300), rng.uniform(20, 300)
        r, sigma, T = rng.uniform(-0.05, 0.15), rng.uniform(0.02, 1.2), rng.uniform(0.01, 5)
        market = f"S0={S0} K={K} r={r} sigma={sigma} T={T}"
        op = "bs"
        if i % 2:
            op = "merton"
            market += (f" lam={rng.uniform(0, 9)} mu_j={rng.uniform(-0.6, 0.6)}"
                       f" sigma_j={rng.uniform(0, 0.6)}")
        requests += [f"{op} {market} type=call", f"{op} {market} type=put"]
        forwards.append((S0 - K * math.exp(-r * T), S0 + K))
    prices = [numbers(line)[0] for line in run(jail, "\n".join(requests) + "\n")]
    assert len(prices) == len(requests)
    for i, (forward, scale) in enumerate(forwards):
        call, put = prices[2 * i], prices[2 * i + 1]
        assert abs(call - put - forward) <= 1e-7 * scale, requests[2 * i]


@pytest.mark.parametrize("name", list(CASES["speed"]))
def test_speed(jail, name):
    """One large request inside the CPU limit, with sampled values checked."""
    case = CASES["speed"][name]
    lines = run(jail, case["request"] + "\n")
    assert len(lines) == 1
    got = numbers(lines[0])
    assert len(got) == case["count"]
    op = case["request"].split()[0]
    for index, want in case["samples"]:
        check(op, got[index], want, f"{name}, number {index}")


def test_speed_many_requests(jail):
    """200,000 short requests: calls and puts checked against each other."""
    rng = random.Random(7)
    requests, forwards = [], []
    for _ in range(100_000):
        S0, K, T = rng.randint(50, 150), rng.randint(50, 150), rng.randint(1, 40) / 10
        market = f"bs S0={S0} K={K} r=0.03 sigma=0.{rng.randint(10, 60)} T={T}"
        requests += [market, market + " type=put"]
        forwards.append(S0 - K * math.exp(-0.03 * T))
    prices = [numbers(line)[0] for line in run(jail, "\n".join(requests) + "\n")]
    assert len(prices) == len(requests)
    worst = max(abs(prices[2 * i] - prices[2 * i + 1] - f) for i, f in enumerate(forwards))
    assert worst <= 1e-7
