"""Remove personal data from an improvement request before it leaves the machine.

The repository must never hold user data (spec section 2.5), and an issue is one step from
the repository. This runs before the approval card is built, so the user approves exactly
the redacted text. It is a safety net, not a guarantee: the approval card asks him to check.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[email]"),
    (re.compile(r"https?://\S+"), "[link]"),
    (re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                r"[0-9a-fA-F]{12}\b"), "[id]"),
    # IBAN before card/phone patterns, which would otherwise eat its digits.
    (re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){3,7}(?:\s?[A-Z0-9]{1,4})?\b"),
     "[account]"),
    (re.compile(r"\b\d(?:[ -]?\d){12,18}\b"), "[number]"),
    (re.compile(r"\b(?:eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
                r"|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,})\b"),
     "[secret]"),
    # Money amounts: the request is about behaviour, not his figures.
    (re.compile(r"[$€£]\s?\d[\d.,]*(?:\s?[kKmM]\b)?|\b\d[\d.,]*\s?[kKmM]?\s?(?:USD|EUR|DOP|"
                r"GBP|dollars?|euros?|pesos?)\b"), "[amount]"),
]
_PHONE_CANDIDATE = re.compile(r"(?<!\w)\+?\(?\d[\d\s().-]{6,}\d(?!\w)")
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}[/.]\d{1,2}[/.]\d{2,4}\b")


def _phone(match: re.Match[str]) -> str:
    text = match.group(0)
    digits = sum(ch.isdigit() for ch in text)
    if _DATE.fullmatch(text.strip()) or not 9 <= digits <= 15:
        return text
    return "[phone]"


# Titles before a personal name, in English, French and Spanish.
_TITLED_NAME = re.compile(
    r"\b(?:Mr|Mrs|Ms|Dr|M\.|Mme|Mlle|Sr|Sra|Srta|Don|Doña|Ing|Lic)\.?\s+"
    r"[A-ZÀ-ÖØ-Þ][\wÀ-ÿ'-]+(?:\s+[A-ZÀ-ÖØ-Þ][\wÀ-ÿ'-]+)?")


def redact(text: str, terms: Iterable[str] = ()) -> tuple[str, list[str]]:
    """Return (redacted text, kinds of things removed)."""
    removed: list[str] = []
    out = text
    for term in sorted({t.strip() for t in terms if t.strip()}, key=len, reverse=True):
        pattern = re.compile(rf"(?<!\w){re.escape(term)}(?!\w)", re.IGNORECASE)
        if pattern.search(out):
            out = pattern.sub("[name]", out)
            removed.append("name")
    if _TITLED_NAME.search(out):
        out = _TITLED_NAME.sub("[name]", out)
        removed.append("name")
    for pattern, token in _PATTERNS:
        if pattern.search(out):
            out = pattern.sub(token, out)
            removed.append(token.strip("[]"))
    phoned = _PHONE_CANDIDATE.sub(_phone, out)
    if phoned != out:
        out = phoned
        removed.append("phone")
    return out, sorted(set(removed))
