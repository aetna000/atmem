import struct

import pytest

from atmem.receipts.encoding import jcs, loads, unhex


# RFC 8785 sections 3.2.2 and 3.2.3, and Appendix B (binary64 in network order).
def test_rfc_serialization():
    value = loads(r"""{"numbers":[333333333.33333329,1E30,4.50,2e-3,1e-27],
        "string":"\u20ac$\u000F\nA'B\"\\\u0022/","literals":[null,true,false]}""")
    assert jcs(value).decode() == (
        r"""{"literals":[null,true,false],"numbers":[333333333.3333333,1e+30,4.5,0.002,1e-27],"""
        r""""string":"€$\u000f\nA'B\"\\\"/"}"""
    )


def test_utf16_sort_recursively_without_normalization():
    keys = ["€", "\r", "דּ", "1", "😀", "\u0080", "ö"]
    ordered = ["\r", "1", "\u0080", "ö", "€", "😀", "דּ"]
    obj = {k: 0 for k in keys}
    assert list(loads(jcs([obj]))[0]) == ordered
    assert jcs("e\u0301") != jcs("é")


@pytest.mark.parametrize(
    "bits,expected",
    [
        line.split()
        for line in """
0000000000000000 0
8000000000000000 0
0000000000000001 5e-324
8000000000000001 -5e-324
7fefffffffffffff 1.7976931348623157e+308
ffefffffffffffff -1.7976931348623157e+308
4340000000000000 9007199254740992
c340000000000000 -9007199254740992
4430000000000000 295147905179352830000
44b52d02c7e14af5 9.999999999999997e+22
44b52d02c7e14af6 1e+23
44b52d02c7e14af7 1.0000000000000001e+23
444b1ae4d6e2ef4e 999999999999999700000
444b1ae4d6e2ef4f 999999999999999900000
444b1ae4d6e2ef50 1e+21
3eb0c6f7a0b5ed8c 9.999999999999997e-7
3eb0c6f7a0b5ed8d 0.000001
41b3de4355555553 333333333.3333332
41b3de4355555554 333333333.33333325
41b3de4355555555 333333333.3333333
41b3de4355555556 333333333.3333334
41b3de4355555557 333333333.33333343
becbf647612f3696 -0.0000033333333333333333
43143ff3c1cb0959 1424953923781206.2
""".splitlines()
        if line
    ],
)
def test_rfc_number(bits, expected):
    (value,) = struct.unpack(">d", bytes.fromhex(bits))
    assert jcs(value).decode() == expected
    assert jcs(loads(expected)).decode() == expected


@pytest.mark.parametrize("value", [float("nan"), float("inf"), {1: 2}, b"", "\ud800", 10**400])
def test_reject_invalid_jcs(value):
    with pytest.raises(ValueError):
        jcs(value)


def test_reject_invalid_wire():
    assert jcs(2**64) == jcs(float(2**64))
    for data in ['{"x":0,"x":1}', "Infinity", '"\\udc00"']:
        with pytest.raises(ValueError):
            loads(data)
    for data in ["AA", "1", "gg", 1, "12  "]:
        with pytest.raises(ValueError):
            unhex(data, 1)
