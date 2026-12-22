"""Strict JSON at the agent, operator and browser boundaries."""

import hashlib
import json
import math


def canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value: object) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def decode(data: str | bytes) -> object:
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Duplicate JSON field")
        return result

    def finite(token):
        # parse_constant rejects Infinity literals but misses exponent overflow.
        number = float(token)
        if not math.isfinite(number):
            raise ValueError("Invalid JSON number")
        return number

    try:
        return json.loads(data, object_pairs_hook=unique, parse_constant=finite, parse_float=finite)
    except RecursionError as error:
        raise ValueError("JSON nesting too deep") from error
