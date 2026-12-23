"""Versioned canonicalization for untrusted fact-key grouping hints."""

from __future__ import annotations

from itertools import product
import re
import unicodedata


FACT_KEY_VERSION = "atmem-fact-key-v1"
_PART = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


def canonicalize_fact_key(value: str | None) -> str | None:
    if value is None or not str(value).strip():
        return None
    normalized = unicodedata.normalize("NFKC", str(value)).casefold().strip()
    parts = [part.strip() for part in normalized.split("::")]
    if not 1 <= len(parts) <= 8 or any(not _PART.fullmatch(part) for part in parts):
        raise ValueError(
            "fact_key must contain 1-8 safe namespace parts separated by ::"
        )
    result = "::".join(parts)
    if len(result) > 256:
        raise ValueError("fact_key exceeds 256 characters")
    return result


_SPELLINGS = (("favorite", "favourite", "fav", "fave"), ("color", "colour"))
_USER = ("", "user::", "the user::")


def same_fact_keys(key: str) -> list[str]:
    """Every way agents write this key: "my fav colour" and "the user's favorite color" are one fact."""
    bare = next((key[len(owner):] for owner in _USER[1:] if key.startswith(owner)), key)
    owners = _USER if bare != key or "::" not in key else ("",)
    words = [next((group for group in _SPELLINGS if word in group), (word,)) for word in bare.split(" ")]
    if sum(len(group) > 1 for group in words) > 3:
        words = [(word,) for word in bare.split(" ")]
    return [key, *(found for owner in owners for parts in product(*words) if (found := owner + " ".join(parts)) != key)]
