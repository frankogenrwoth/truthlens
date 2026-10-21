"""Deterministic keyword matching of untrusted historical claim text.

Matching supplies contextual leads, never evidence or verification decisions.
No historical text is executed or interpreted as agent instructions.
"""

from __future__ import annotations

import re
import unicodedata


# A small, fixed English stopword list; this is not language detection.
_STOPWORDS = frozenset("""
a about above after again against all also am an and any are as at be
because been before being below between both but by can could did do does
doing down during each few for from further had has have having he her
here hers herself him himself his how i if in into is it its itself just
me more most my myself no nor not of off on once only or other our ours
ourselves out over own same she should so some such than that the their
theirs them themselves then there these they this those through to too
under until up us very was we were what when where which while who whom
why will with would you your yours yourself yourselves
aren couldn didn doesn don hadn hasn haven isn mustn shouldn wasn weren
won wouldn s t d ll m re ve
""".split())


def meaningful_terms(text: str) -> frozenset[str]:
    """Normalize Unicode/case and split whole alphanumeric terms.

    Punctuation, underscores and all whitespace delimit terms. Repetition
    does not inflate relevance; stopwords and punctuation alone do not match.
    """
    normalized = unicodedata.normalize("NFKC", text).casefold()
    normalized = unicodedata.normalize("NFC", normalized)
    return frozenset(re.findall(r"[^\W_]+", normalized)) - _STOPWORDS


def matched_terms(query_terms: frozenset[str], historical_claim: str) -> tuple[str, ...]:
    """Sorted distinct overlap; its length is the explainable relevance score."""
    return tuple(sorted(query_terms & meaningful_terms(historical_claim)))
