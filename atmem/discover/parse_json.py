"""Decode JSON and JSON with comments, rejecting ambiguous duplicate fields."""
import json
import re


def jsonc_text(text):
    """Blank comments and trailing commas without changing string contents."""
    chars = list(text)
    i = 0
    previous = None
    comma_allowed = False
    while i < len(text):
        char = text[i]
        if char == '"':
            _, i = json.decoder.scanstring(text, i + 1)
            previous = "value"
            continue
        if text.startswith(("//", "/*"), i):
            if text[i + 1] == "/":
                end = _LINE_END.search(text, i + 2)
                stop = end.start() if end else len(text)
            else:
                stop = text.find("*/", i + 2)
                if stop == -1:
                    raise ValueError
                stop += 2
            chars[i:stop] = " " * (stop - i)
            i = stop
            continue
        if not char.isspace():
            if char == ",":
                comma_allowed = previous not in (None, "[", "{", ":", ",")
                comma = i
            elif char in "]}" and previous == "," and comma_allowed:
                chars[comma] = " "
            previous = char
        i += 1
    return "".join(chars)


_LINE_END = re.compile(r"[\r\n]")


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def invalid_constant(_):
    raise ValueError


def loads(text, comments=False):
    return json.loads(jsonc_text(text) if comments else text, object_pairs_hook=unique,
                      parse_constant=invalid_constant)
