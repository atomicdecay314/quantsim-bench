"""Random numbers. Every Monte Carlo result depends on the exact draw order."""

import math

_MASK = (1 << 64) - 1


def _rotl(x, k):
    return ((x << k) | (x >> (64 - k))) & _MASK


class Rng:
    """xoshiro256** seeded with splitmix64."""

    def __init__(self, seed):
        state = []
        x = seed & _MASK
        for _ in range(4):
            x = (x + 0x9E3779B97F4A7C15) & _MASK
            z = x
            z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & _MASK
            z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & _MASK
            state.append(z ^ (z >> 31))
        self._s = state
        self._spare = None

    def next_u64(self):
        s = self._s
        result = (_rotl((s[1] * 5) & _MASK, 7) * 9) & _MASK
        t = (s[1] << 17) & _MASK
        s[2] ^= s[0]
        s[3] ^= s[1]
        s[1] ^= s[2]
        s[0] ^= s[3]
        s[2] ^= t
        s[3] = _rotl(s[3], 45)
        return result

    def uniform(self):
        """A double in [0, 1) with 53 random bits."""
        return (self.next_u64() >> 11) * 2.0**-53

    def normal(self):
        """Standard normal by Box-Muller. The second value is kept for later."""
        if self._spare is not None:
            z, self._spare = self._spare, None
            return z
        u = 0.0
        while u == 0.0:
            u = self.uniform()
        v = self.uniform()
        radius = math.sqrt(-2.0 * math.log(u))
        angle = 2.0 * math.pi * v
        self._spare = radius * math.sin(angle)
        return radius * math.cos(angle)

    def poisson(self, mean):
        """Poisson count by Knuth's method."""
        if mean <= 0.0:
            return 0
        limit = math.exp(-mean)
        k = 0
        p = 1.0
        while True:
            k += 1
            p *= self.uniform()
            if p <= limit:
                return k - 1
