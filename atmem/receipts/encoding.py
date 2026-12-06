"""RFC 8785 canonical JSON and protocol byte encodings."""

import hashlib
import hmac
import json
import math

MAX_SAFE = 2**53 - 1
ZERO = bytes(32)


def _number(value):
    if not math.isfinite(value):
        raise ValueError("non-finite JSON number")
    if value == 0:
        return "0"
    # Python and ECMAScript both choose the shortest round-trip significand,
    # breaking ties to even. Their fixed/scientific formatting cutoffs differ.
    mantissa, _, exponent = repr(abs(value)).partition("e")
    whole, _, fraction = mantissa.partition(".")
    digits = (whole + fraction).rstrip("0")
    point = len(whole) + int(exponent or 0)
    leading = len(digits) - len(digits.lstrip("0"))
    digits = digits[leading:]
    point -= leading
    if -6 < point <= 0:
        result = "0." + "0" * -point + digits
    elif 0 < point <= 21:
        result = digits[:point].ljust(point, "0")
        if point < len(digits):
            result += "." + digits[point:]
    else:
        result = digits[0]
        if digits[1:]:
            result += "." + digits[1:]
        result += f"e{point - 1:+d}"
    return "-" + result if value < 0 else result


def _encode(value):
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise ValueError("non-string JSON key")
        keys = sorted(value, key=lambda key: key.encode("utf-16-be"))
        return "{" + ",".join(_encode(k) + ":" + _encode(value[k]) for k in keys) + "}"
    if isinstance(value, list):
        return "[" + ",".join(map(_encode, value)) + "]"
    if type(value) is float:
        return _number(value)
    if type(value) is int and abs(value) > MAX_SAFE:
        try:
            return _number(float(value))
        except OverflowError as exc:
            raise ValueError("number outside binary64 range") from exc
    if value is None or isinstance(value, (bool, int, str)):
        return json.dumps(value, ensure_ascii=False)
    raise ValueError("unsupported JSON value")


def jcs(value):
    return _encode(value).encode("utf-8")


def loads(data):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate JSON key")
        return result

    def integer(token):
        if len(token.lstrip("-")) <= 16:
            parsed = int(token)
            if abs(parsed) <= MAX_SAFE:
                return parsed
        return float(token)

    result = json.loads(data, object_pairs_hook=unique, parse_int=integer)
    jcs(result)  # Reject invalid Unicode, non-finite numbers.
    return result


def unhex(value, size=None):
    if not isinstance(value, str):
        raise ValueError("expected lowercase hex")  # noqa: TRY004 -- protocol decoding uses ValueError
    if size is not None and len(value) != size * 2:
        raise ValueError("wrong byte length")
    decoded = bytes.fromhex(value)
    if decoded.hex() != value:
        raise ValueError("expected lowercase hex")
    return decoded


def uint(value):
    if type(value) is not int or not 0 <= value <= MAX_SAFE:
        raise ValueError("expected nonnegative exact JSON integer")
    return value


def tag(name):
    return f"ctxproof/{name}/v1\x00".encode("ascii")


def sha(data):
    return hashlib.sha256(data).digest()


def keyed(key, name, data):
    if not isinstance(key, bytes) or len(key) != 32:
        raise ValueError("workspace secret must be 32 bytes")
    return hmac.digest(key, tag(name) + data, "sha256")
