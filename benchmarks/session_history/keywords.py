"""Deterministic keyword queries from a question. No model, no corpus statistics.

Method (``keywords(question)``):

1. Unicode NFKC, lower case, curly apostrophes to ``'``.
2. Drop the English clitics ``'s 're 've 'll 'd 'm n't`` (``I've`` -> ``i``).
3. Split on anything that is not a letter or a digit.
4. Drop stop words (``STOPWORDS``: function words, pronouns, auxiliaries) and the
   words a question uses to point at the past rather than at its topic
   (``QUESTION_WORDS``: remember, mentioned, conversation, previous, ...).
5. Drop one-letter tokens that are not digits.
6. Keep the first occurrence of each word, in question order.

If nothing is left, the question's tokens from step 3 are used. The words are joined
with single spaces; each system gets that string as its query, unchanged.
"""

from __future__ import annotations

import re
import unicodedata

STOPWORDS = frozenset(
    """
    a about above after again against all also am an and any are aren as at be because
    been before being below between both but by can cannot could couldn did didn do does
    doesn doing don down during each either else ever few for from further get gets got
    had hadn has hasn have haven having he her here hers herself him himself his how
    however i if in into is isn it its itself just let me might more most must mustn my
    myself no nor not now of off on once only or other ought our ours ourselves out over
    own same shall shan she should shouldn so some such than that the their theirs them
    themselves then there these they this those through to too under until up upon us
    very was wasn we were weren what whatever when whenever where wherever whether which
    while who whom whose why will with won would wouldn yet you your yours yourself
    yourselves
    """.split()  # noqa: SIM905
)

QUESTION_WORDS = frozenset(
    """
    remember remembered recall recalled remind reminded mention mentioned mentioning
    tell told telling say said saying talk talked talking discuss discussed discussing
    chat chatted conversation conversations previous previously earlier past ago last
    recently recent already back again know knew wondering wonder thinking think thought
    tried trying please could can help like many much
    """.split()  # noqa: SIM905
)

_APOSTROPHES = str.maketrans({"’": "'", "‘": "'", "ʼ": "'"})
_CLITIC = re.compile(r"(?<=[a-z0-9])(?:'s|'re|'ve|'ll|'d|'m|n't)\b")
_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)


def tokens(text: str) -> list[str]:
    text = unicodedata.normalize("NFKC", text).lower().translate(_APOSTROPHES)
    text = _CLITIC.sub(" ", text)
    return _TOKEN.findall(text)


def keyword_list(question: str) -> list[str]:
    raw = tokens(question)
    kept = [
        t
        for t in raw
        if t not in STOPWORDS and t not in QUESTION_WORDS and (len(t) > 1 or t.isdigit())
    ]
    chosen = kept or raw
    return list(dict.fromkeys(chosen))


def keywords(question: str) -> str:
    return " ".join(keyword_list(question))
