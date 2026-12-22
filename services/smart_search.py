"""
services/smart_search.py

Zero-dependency smart search for desktop tables and New Bill item lookup:
  - Multi-word token matching in any order ("teak 6" -> "6-Seater Burma Teak Table")
  - Subsequence / fuzzy matching ("rmsh" -> "Ramesh", "ganesh" -> "Ganesha")
  - Relevance scoring so exact & prefix hits rank first
"""

from difflib import SequenceMatcher


def _is_subsequence(needle: str, haystack: str) -> bool:
    it = iter(haystack)
    return all(ch in it for ch in needle)


def _token_score(token: str, text: str) -> int:
    if not token:
        return 10
    if token in text:
        if text.startswith(token):
            return 100
        if f" {token}" in text:
            return 90
        return 75
    words = text.split()
    if len(token) >= 3 and any(_is_subsequence(token, w) for w in words):
        return 45
    if len(token) >= 4:
        for word in words:
            if SequenceMatcher(None, token, word).ratio() >= 0.78:
                return 35
    return 0


def smart_score(query: str, *fields: object) -> int:
    """Return a positive relevance score if `query` smart-matches `fields`, else 0."""
    q = " ".join((query or "").lower().split())
    if not q:
        return 1
    hay = " ".join(str(f or "").lower() for f in fields if f is not None)
    if not hay:
        return 0
    if q == hay:
        return 200
    if hay.startswith(q):
        return 150
    if q in hay:
        return 120

    tokens = q.split()
    total = 0
    for tok in tokens:
        s = _token_score(tok, hay)
        if s == 0:
            return 0
        total += s
    return total // len(tokens)


def smart_match(query: str, *fields: object) -> bool:
    """True when `query` matches `fields` via tokens, subsequence, or close typo."""
    return smart_score(query, *fields) > 0
