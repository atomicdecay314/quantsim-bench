"""The line protocol.

A request is an operation name followed by key=value fields, separated by
spaces or tabs. Each request produces exactly one line of output:

    ok <number> <number> ...
    err <reason> [<field>]

Blank lines and lines whose first visible character is '#' produce nothing.
"""

import re

from .analytic import bs_greeks, bs_price, merton_price
from .montecarlo import mc_ladder, mc_price, spot_grid

_REAL = re.compile(r"[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?")
_WHOLE = re.compile(r"[0-9]+")
_U64_MAX = (1 << 64) - 1


class RequestError(Exception):
    pass


def _real(lo, hi, lo_open=False):
    def parse(text):
        if not _REAL.fullmatch(text):
            return None
        value = float(text)
        if value < lo or value > hi or (lo_open and value == lo):
            return None
        return value

    return parse


def _whole(lo, hi):
    def parse(text):
        if not _WHOLE.fullmatch(text):
            return None
        value = int(text)
        return value if lo <= value <= hi else None

    return parse


def _choice(**options):
    return lambda text: options.get(text)


_POSITIVE = _real(0.0, 1e9, lo_open=True)

# Field name -> (parser, default text or None when the field is required).
_MARKET = {
    "K": (_POSITIVE, None),
    "r": (_real(-1.0, 1.0), None),
    "sigma": (_real(0.0, 5.0), None),
    "T": (_real(0.0, 50.0), None),
    "type": (_choice(call=True, put=False), "call"),
}
_SPOT = {"S0": (_POSITIVE, None)}
_JUMPS = {
    "lam": (_real(0.0, 200.0), "0"),
    "mu_j": (_real(-1.0, 1.0), "0"),
    "sigma_j": (_real(0.0, 1.0), "0"),
}
_SAMPLING = {
    "paths": (_whole(2, 10_000_000), None),
    "seed": (_whole(0, _U64_MAX), None),
}

_SCHEMAS = {
    "bs": {**_SPOT, **_MARKET},
    "greeks": {**_SPOT, **_MARKET},
    "merton": {**_SPOT, **_MARKET, **_JUMPS},
    "mc": {
        **_SPOT,
        **_MARKET,
        **_JUMPS,
        **_SAMPLING,
        "steps": (_whole(1, 100_000), None),
        "antithetic": (_whole(0, 1), "0"),
    },
    "ladder": {
        "lo": (_POSITIVE, None),
        "hi": (_POSITIVE, None),
        "points": (_whole(1, 1_000_000), None),
        **_MARKET,
        **_SAMPLING,
    },
}


def _parse(line):
    op, *tokens = re.split(r"[ \t]+", line)
    schema = _SCHEMAS.get(op)
    if schema is None:
        raise RequestError("op")

    given = {}
    for token in tokens:
        key, equals, text = token.partition("=")
        if not equals:
            raise RequestError("syntax")
        if key not in schema:
            raise RequestError(f"unknown {key}")
        if key in given:
            raise RequestError(f"duplicate {key}")
        given[key] = text

    fields = {}
    for key, (parser, default) in schema.items():
        text = given.get(key, default)
        if text is None:
            raise RequestError(f"missing {key}")
        value = parser(text)
        if value is None:
            raise RequestError(f"value {key}")
        fields[key] = value

    if fields.get("lam", 0.0) * fields["T"] > 50.0:
        raise RequestError("value lam")
    if fields.get("antithetic") and (fields["paths"] % 2 or fields["paths"] < 4):
        raise RequestError("value paths")
    if op == "ladder" and fields["hi"] < fields["lo"]:
        raise RequestError("value hi")
    return op, fields


def handle(line):
    """Answer one request line that is not blank and not a comment."""
    try:
        op, f = _parse(line)
    except RequestError as error:
        return f"err {error}"

    call = f.pop("type")
    if op == "bs":
        numbers = [bs_price(**f, call=call)]
    elif op == "greeks":
        numbers = bs_greeks(**f, call=call)
    elif op == "merton":
        numbers = [merton_price(**f, call=call)]
    elif op == "mc":
        numbers = mc_price(**f, call=call)
    else:
        spots = spot_grid(f.pop("lo"), f.pop("hi"), f.pop("points"))
        numbers = [x for row in mc_ladder(spots, **f, call=call) for x in row]
    return "ok " + " ".join(repr(float(x)) for x in numbers)


def serve(stdin, stdout):
    for raw in stdin:
        line = raw.strip(" \t\r\n")
        if line and not line.startswith("#"):
            stdout.write(handle(line) + "\n")
