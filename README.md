# quantsim-bench

A benchmark task for AI coding agents, in [Harbor](https://harborframework.com/docs) format. The agent gets a correct but slow Python option pricing service and has to port it to C++17, matching its answers and staying inside a CPU limit.

The pricing code comes from my QuantSim Pro project. The task was built with Claude Code.

| Check | Result |
|---|---|
| Reference solution | 1.0, on 4 of 4 runs |
| Untouched start | 0.0 |
| Solutions with one planted mistake | 21 of 21 rejected |
| Correct solutions written differently | 5 of 5 accepted |
| `mc` test, 40,000 paths of 252 steps | Python 17.1 s, C++ 0.22 s |
| `ladder` test, 20,000 spots on 1,000,000 paths | C++ 0.36 s, Python about 4 hours (estimated from one spot) |

No AI agent has been scored on it yet.

## What makes it hard

- **The source is the specification.** The instructions do not list the edge cases. Zero volatility, expiry today, an option with less than a day left and the order in which bad fields are reported are all decided by the Python code.
- **Draw order.** Monte Carlo answers must match, so the port has to use random numbers in the same order. The generator keeps the second Box-Muller value for later, even across Poisson draws.
- **The jump series.** It has three traps, two of them from real bugs in QuantSim Pro. The JavaScript version weighted jumps by `lam` where the formula needs `lam * (1 + k)`, which broke put-call parity by about a dollar. The original Python version stopped at the first tiny weight, so with 30 expected jumps it priced the option at zero. The third is that a put with large downward jumps still gains value after the weights have died away.
- **The speed limit needs an idea.** Translating the ladder line by line means 120 billion path evaluations. The final price is `spot * growth`, and growth does not depend on the spot, so the growths can be sorted once and each price read from running totals with a binary search.

## How grading stays fair

- The submission is compiled in a separate container, then run as an unprivileged user in a directory that holds only the binary. It cannot call Python, read the recorded answers or reach the original program.
- The limit counts CPU time, not clock time, so a busy machine matters less. The reference solution uses under a tenth of it.
- Every tolerance and limit used by the tests is stated in the instructions.
- The recorded answers come from the Python reference, which was itself checked against numerical integration, numerical derivatives and published generator values.

## Run it

Needs Docker and Harbor (`uv tool install harbor`; built with 0.31.0).

```bash
harbor run --path quantsim-cpp-port --agent oracle
```

```bash
harbor run --path quantsim-cpp-port --agent nop
```

The checks on the tests and the reference need `g++`, `pytest`, `numpy` and `scipy`. The first one needs root, because the tests use `chroot`.

```bash
sudo python3 tools/check_tests.py
```

```bash
python3 tools/check_reference.py
```

## Layout

- `quantsim-cpp-port/instruction.md`: what the agent is told
- `quantsim-cpp-port/environment/`: the agent's container and the Python program
- `quantsim-cpp-port/solution/`: the reference C++ port
- `quantsim-cpp-port/tests/`: the hidden tests and recorded answers
- `tools/`: regenerates the answers, and checks the reference and the tests
