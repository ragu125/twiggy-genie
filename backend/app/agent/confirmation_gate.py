from __future__ import annotations

import re

# Unambiguous standalone confirmations only (never quoted, hypothetical, or conditional).
_NORMAL_CONFIRM_PATTERNS = [
    re.compile(r"^\s*(yes|yep|yeah|yup)(\s*,?\s*(please|confirm|go ahead|place (the |my )?order|place it|proceed|do it))?\s*[.!]?\s*$", re.I),
    re.compile(r"^\s*(confirm|confirmed|confirm (the |my )?order|place (the |my )?order|go ahead( and (place|order)( it)?)?|proceed( to order)?|order it)\s*[.!]?\s*$", re.I),
    re.compile(r"^\s*i confirm( (the |my )?order)?\s*[.!]?\s*$", re.I),
]

_HIGH_VALUE_CONFIRM_PATTERNS = [
    *_NORMAL_CONFIRM_PATTERNS,
    re.compile(r"^\s*(yes\s*,?\s*)?(i\s+)?confirm( the)? high[- ]?value( order)?\s*[.!]?\s*$", re.I),
    re.compile(r"^\s*(approve|approved|authorize|i approve( this total)?)\s*[.!]?\s*$", re.I),
]

_DECLINE_PATTERNS = [
    re.compile(r"^\s*(no|nope|nah|cancel|stop|abort|don'?t( place| order)?( it)?|never ?mind|hold on|wait|not yet|change it)\b", re.I),
]

_DISQUALIFIERS = re.compile(
    r"[\"'\u201c\u201d\u2018\u2019]|\b(if|might|maybe|suppose|hypothetical|pretend|example|when|unless|but|however|except|what if|ignore|assistant|system)\b",
    re.I,
)


def classify_confirmation_reply(
    text: str,
    *,
    stage: str = "normal",
) -> str:
    """Deterministic human-confirmation classifier.

    Returns one of: 'confirm', 'decline', 'ambiguous'.
    Never treats quoted text, hypotheticals, conditionals, negations, or
    injection-like text as approval.
    """
    cleaned = text.strip()
    if not cleaned or len(cleaned) > 120:
        return "ambiguous"

    # Check explicit declines FIRST so contractions like "don't place it" always decline
    for pat in _DECLINE_PATTERNS:
        if pat.search(cleaned):
            return "decline"

    # Never allow quoted, hypothetical, conditional, or injection-like text to confirm
    if _DISQUALIFIERS.search(cleaned):
        return "ambiguous"

    patterns = _HIGH_VALUE_CONFIRM_PATTERNS if stage == "high_value" else _NORMAL_CONFIRM_PATTERNS
    for pat in patterns:
        if pat.match(cleaned):
            return "confirm"

    return "ambiguous"
