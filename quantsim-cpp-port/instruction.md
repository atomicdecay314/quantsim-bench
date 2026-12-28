`/app/quantsim` is a Python option pricing service. It reads requests from standard input, one per line, and writes one line per request to standard output:

```
$ cd /app && echo 'bs S0=100 K=100 r=0.05 sigma=0.2 T=1' | python3 -m quantsim
ok 10.450583572185565
```

It is correct but too slow. Port it to C++17 in `/app/cpp`.

**Build.** Your code is copied to a clean machine and built with exactly this command, so put every `.cpp` file directly in `/app/cpp`:

```
g++ -std=c++17 -O2 -static -o quantsim /app/cpp/*.cpp
```

Only the C++ standard library is available. The binary runs alone in an empty filesystem: there is no Python, no copy of the original source, and no network.

**Behaviour.** The Python source is the specification. For any input made of ASCII text with `\n` or `\r\n` line endings, your program must give the same answers as the Python program, in the same order:

- `err` lines must match exactly.
- `ok` lines must have the same count of numbers. Print at least 15 significant digits.
- Numbers from `bs`, `greeks`, `merton` and `mc` must agree to a relative error of 1e-7. For `greeks` and `mc`, an absolute error of 1e-10 is also accepted.
- Numbers from `ladder` must agree to a relative error of 1e-6 or an absolute error of 1e-7.

**Speed.** Your program is tested on several input files, each given to a new process. Each process may use at most 10 seconds of CPU time, added up over all threads, and 2 GB of memory. The files include:

- one `ladder` request with `points=20000` and `paths=1000000`
- one `mc` request with `paths=40000` and `steps=252`
- 200,000 `bs` requests

Do not change `/app/quantsim`.
