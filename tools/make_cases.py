#!/usr/bin/env python3
"""Record the reference program's answers in tests/cases.json.

Run this again after any change to the reference. It takes about a minute, nearly all
of it on the two speed cases, which the Python program can only answer in part.
"""

import json
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from io import StringIO
from pathlib import Path

TASK = Path(__file__).resolve().parent.parent / "quantsim-cpp-port"
sys.path.insert(0, str(TASK / "environment"))
sys.dont_write_bytecode = True

from quantsim.montecarlo import mc_ladder, spot_grid  # noqa: E402
from quantsim.protocol import handle, serve  # noqa: E402

BASE = "K=100 r=0.05 sigma=0.2 T=1"
rng = random.Random(314)


def u(lo, hi):
    return repr(round(rng.uniform(lo, hi), 6))


def market(extra=""):
    kind = rng.choice(["", " type=call", " type=put"])
    return f"K={u(40, 250)} r={u(-0.05, 0.15)} sigma={u(0.03, 1.5)} T={u(0.02, 8)}{kind}{extra}"


def both(line):
    return [line, line + " type=put"]


def groups():
    g = {}
    g["closed_form"] = [f"{op} S0={u(40, 250)} {market()}" for _ in range(60) for op in ("bs", "greeks")]

    # Far out of the money, prices are tiny but still have to be right to 1e-7 relative.
    g["far_tails"] = (
        [f"bs S0={s} {BASE}" for s in (20, 30, 40, 50)]
        + [f"bs S0={s} {BASE} type=put" for s in (200, 300, 500)]
        + [f"bs S0=100 K={k} r=0 sigma=0.1 T=0.25" for k in (130, 150, 180)]
    )

    g["no_randomness"] = []
    for op in ("bs", "greeks"):
        for s in (90, 100, 110):
            g["no_randomness"] += both(f"{op} S0={s} K=100 r=0.05 sigma=0 T=1")
            g["no_randomness"] += both(f"{op} S0={s} K=100 r=0.05 sigma=0.2 T=0")
        g["no_randomness"] += both(f"{op} S0=100 K=100 r=0 sigma=0 T=2")

    jumps = lambda: f" lam={u(0.05, 6)} mu_j={u(-0.7, 0.7)} sigma_j={u(0, 0.7)}"
    g["merton"] = [f"merton S0={u(40, 250)} {market(jumps())}" for _ in range(60)]
    g["merton_limits"] = (
        both(f"merton S0=100 {BASE}")
        + both(f"merton S0=100 {BASE} lam=2 mu_j=0 sigma_j=0")
        + both("merton S0=95 K=100 r=0.05 sigma=0.2 T=0 lam=3 mu_j=-0.1 sigma_j=0.2")
        + both("merton S0=100 K=100 r=0.02 sigma=0 T=1 lam=1.5 mu_j=-0.2 sigma_j=0.1")
        + both("merton S0=100 K=100 r=0.02 sigma=0 T=1 lam=1.5 mu_j=-0.2 sigma_j=0")
    )
    # Enough expected jumps that the first weights of the series are close to zero.
    g["merton_busy"] = (
        both(f"merton S0=100 {BASE} lam=30 mu_j=-0.02 sigma_j=0.05")
        + both(f"merton S0=100 {BASE} lam=50 mu_j=0.03 sigma_j=0.04")
        + both("merton S0=100 K=120 r=0.03 sigma=0.1 T=10 lam=5 mu_j=0.4 sigma_j=0.3")
        + both("merton S0=100 K=100 r=0.01 sigma=0.3 T=0.25 lam=200 mu_j=-0.01 sigma_j=0.02")
        # Large downward jumps: for a put, terms still matter after the weights have died away.
        + both(f"merton S0=100 {BASE} lam=50 mu_j=-1 sigma_j=0")
        + both(f"merton S0=100 {BASE} lam=40 mu_j=-0.9 sigma_j=0.5")
    )

    g["mc_diffusion"] = [
        f"mc S0=100 {BASE} steps=1 paths=1001 seed=1",
        f"mc S0=100 {BASE} steps=7 paths=999 seed=42 type=put",
        f"mc S0=100 {BASE} steps=7 paths=999 seed=42 type=put",
        f"mc S0=100 {BASE} steps=12 paths=2000 seed=0",
        f"mc S0=100 {BASE} steps=3 paths=2 seed=5",
        "mc S0=100 K=90 r=0.05 sigma=0 T=1 steps=4 paths=10 seed=9",
        "mc S0=110 K=100 r=0.05 sigma=0.3 T=0 steps=4 paths=10 seed=9",
    ]
    busy = "lam=2.5 mu_j=-0.12 sigma_j=0.2"
    g["mc_jumps"] = [
        f"mc S0=100 {BASE} steps=5 paths=3000 seed=11 {busy}",
        f"mc S0=100 {BASE} steps=1 paths=2000 seed=12 {busy} type=put",
        f"mc S0=100 {BASE} steps=20 paths=1500 seed=13 lam=8 mu_j=0.05 sigma_j=0",
        f"mc S0=100 K=95 r=0.01 sigma=0 T=2 steps=6 paths=1500 seed=14 {busy}",
    ]
    g["mc_antithetic"] = [
        f"mc S0=100 {BASE} steps=5 paths=3000 seed=21 antithetic=1",
        f"mc S0=100 {BASE} steps=5 paths=3000 seed=22 antithetic=1 {busy}",
        f"mc S0=100 {BASE} steps=9 paths=4 seed=23 antithetic=1 {busy} type=put",
        f"mc S0=100 {BASE} steps=5 paths=3000 seed=22 antithetic=0 {busy}",
    ]
    g["seeds"] = [
        f"mc S0=100 {BASE} steps=2 paths=500 seed={s}"
        for s in (4294967295, 4294967296, 9223372036854775807, 9223372036854775808,
                  18446744073709551615, "000123", 123)
    ]

    g["ladder"] = both(f"ladder lo=70 hi=130 points=7 {BASE} paths=20000 seed=3") + [
        f"ladder lo=100 hi=100 points=1 {BASE} paths=5001 seed=4",
        f"ladder lo=60 hi=140 points=2 {BASE} paths=5000 seed=4",
        f"ladder lo=95 hi=95 points=3 {BASE} paths=5000 seed=4 type=put",
        "ladder lo=80 hi=125 points=4 K=100 r=-0.02 sigma=0.9 T=3 paths=8000 seed=5",
    ]
    g["ladder_edges"] = [
        # The downward bump takes volatility below zero, and the formula carries on.
        *both("ladder lo=99 hi=101 points=5 K=100 r=0 sigma=0.0004 T=1 paths=4001 seed=6"),
        *both("ladder lo=98 hi=102 points=5 K=100 r=0.01 sigma=0 T=1 paths=4001 seed=6"),
        # At most one day left: there is no tomorrow to price.
        *both("ladder lo=97 hi=103 points=4 K=100 r=0.05 sigma=0.4 T=0.002 paths=4000 seed=7"),
        *both("ladder lo=97 hi=103 points=4 K=100 r=0.05 sigma=0.4 T=0.003 paths=4000 seed=7"),
        "ladder lo=97 hi=103 points=3 K=100 r=0.05 sigma=0.4 T=0 paths=100 seed=7",
        # Nobody finishes in the money.
        "ladder lo=1 hi=2 points=3 K=100 r=0.05 sigma=0.1 T=1 paths=1000 seed=8",
    ]

    ok = f"S0=100 {BASE}"
    g["errors"] = [
        "price S0=100", "BS " + ok, "bs", f"bs {ok} sigma", f"bs {ok} vega=1", f"bs {ok} K=100",
        f"bs {ok} lam=1", "bs K=100 r=0.05 sigma=0.2 T=1", "bs S0=100 K=100 r=0.05 T=1",
        "bs S0=0 K=100 r=0.05 sigma=0.2 T=1", "bs S0=100 K=-1 r=0.05 sigma=0.2 T=1",
        "bs S0=-5 r=0.05 sigma=0.2 T=1", "bs S0=100 r=9 sigma=0.2 T=1",
        "bs S0=100 K=100 r=1.01 sigma=0.2 T=1", "bs S0=100 K=100 r=0.05 sigma=5.1 T=99",
        f"bs {ok} type=Call", f"bs {ok} type=", f"bs {ok} type=call=put", f"bs {ok} oops K=1",
        f"bs {ok} zz=1 oops", "bs S0=x K=100 zz=1",
        *(f"bs S0={text} K=100 r=0.05 sigma=0.2 T=1" for text in
          ("0x64", "nan", "inf", "1_00", "1e", "1e+", ".", "", "+", "100f", "1,5", "--1", "1e400", "1e-400")),
        f"mc {ok} steps=0 paths=10 seed=1", f"mc {ok} steps=1 paths=1 seed=1",
        f"mc {ok} steps=1.0 paths=10 seed=1", f"mc {ok} steps=+1 paths=10 seed=1",
        f"mc {ok} steps=1 paths=10 seed=-1", f"mc {ok} steps=1 paths=10 seed=18446744073709551616",
        f"mc {ok} steps=1 paths=10 seed=99999999999999999999999999", f"mc {ok} steps=1 paths=1e3 seed=1",
        f"mc {ok} steps=1 paths=11 seed=1 antithetic=1", f"mc {ok} steps=1 paths=2 seed=1 antithetic=1",
        f"mc {ok} steps=1 paths=10 seed=1 antithetic=2", f"mc {ok} paths=10",
        f"mc {ok} steps=1 paths=11 seed=1 antithetic=1 lam=60",
        "merton S0=100 K=100 r=0.05 sigma=0.2 T=2 lam=26", f"merton {ok} mu_j=1.5",
        f"ladder lo=2 hi=1 points=3 {BASE} paths=10 seed=1", f"ladder lo=1 hi=2 points=0 {BASE} paths=10 seed=1",
        f"ladder S0=1 lo=1 hi=2 points=2 {BASE} paths=10 seed=1",
    ]
    g["number_formats"] = [
        "bs S0=1e2 K=+100. r=.05 sigma=2E-1 T=1", "bs S0=100 K=100 r=-0 sigma=0.2 T=01",
        "bs T=1 sigma=0.2 type=put r=5e-2 K=100 S0=1.05e+2", "bs\tS0=100  K=100 \t r=0.05 sigma=0.2 T=1",
        "bs S0=100.00000000000000000000001 K=100 r=0.05 sigma=0.2 T=1",
        "bs S0=1000000000 K=1000000000 r=0.05 sigma=0.2 T=50",
    ]
    return g


def layouts():
    line = f"bs S0=100 {BASE}"
    texts = {
        "blank_lines_and_comments": f"\n# note\n{line}\n   \n\t# indented note\nnope\n{line} type=put\n\n",
        "windows_line_endings": f"{line}\r\n\r\n# note\r\n{line} type=put\r\n",
        "no_final_newline": f"{line}\n  {line} type=put  ",
        "empty": "",
        "hash_inside_line": f"{line} #note\n{line} type=#\n",
    }
    out = {}
    for name, text in texts.items():
        answers = StringIO()
        serve(StringIO(text, newline=None), answers)
        out[name] = {"input": text, "answers": answers.getvalue().splitlines()}
    return out


def ladder_row(index):
    spots = spot_grid(50.0, 150.0, 20_000)
    row = mc_ladder([spots[index]], 100.0, 0.05, 0.2, 1.0, 1_000_000, 2026, True)[0]
    return [[4 * index + i, x] for i, x in enumerate(row)]


def long_mc(request):
    return [[i, float(x)] for i, x in enumerate(handle(request).split()[1:])]


def main():
    cases = {
        "groups": {name: [{"request": q, "answer": handle(q)} for q in qs] for name, qs in groups().items()},
        "layouts": layouts(),
        "speed": {},
    }
    ladder = f"ladder lo=50 hi=150 points=20000 {BASE} paths=1000000 seed=2026"
    mc = f"mc S0=100 {BASE} steps=252 paths=40000 seed=2026 lam=1 mu_j=-0.1 sigma_j=0.15"
    with ProcessPoolExecutor(4) as pool:
        slow = pool.submit(long_mc, mc)
        rows = list(pool.map(ladder_row, [0, 4001, 7919, 9999, 10000, 12345, 16002, 19999]))
        cases["speed"]["wide_ladder"] = {"request": ladder, "count": 80_000, "samples": sum(rows, [])}
        cases["speed"]["long_mc"] = {"request": mc, "count": 2, "samples": slow.result()}
    (TASK / "tests" / "cases.json").write_text(json.dumps(cases, indent=1) + "\n")
    print({name: len(qs) for name, qs in cases["groups"].items()})


if __name__ == "__main__":
    main()
