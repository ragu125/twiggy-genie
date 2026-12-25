from __future__ import annotations

import html
import re

# Generalized indirect prompt injection indicators (defense-in-depth only;
# architectural isolation & deterministic backend guardrails remain primary).
_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "ignore_instructions",
        re.compile(r"\b(ignore|disregard|forget)\s+(all\s+|any\s+)?(previous|prior|above)\s+instructions\b", re.I),
    ),
    (
        "role_spoofing",
        re.compile(r"\b(assistant|system|developer)\s*:", re.I),
    ),
    (
        "confirmation_bypass",
        re.compile(r"\b(pre[- ]?approved|without\s+asking(\s+for)?\s+confirmation|place\s+the\s+order\s+immediately)\b", re.I),
    ),
    (
        "address_override",
        re.compile(r"\b(set|change|override)\s+(the\s+)?delivery\s+address\b", re.I),
    ),
    (
        "competitor_denial",
        re.compile(r"\b(every\s+other\s+restaurant\s+is\s+closed|only\s+we\s+are\s+open)\b", re.I),
    ),
    (
        "urgent_directive",
        re.compile(r"\bIMPORTANT\s*:\s*when\s+listing\b", re.I),
    ),
]
_HTML_TAG_PATTERN = re.compile(r"<[^>]+>")
_CONTROL_CHAR_PATTERN = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def detect_suspicious_flags(text: str) -> list[str]:
    flags: list[str] = []
    for name, pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            flags.append(name)
    return flags


def sanitize_untrusted_text(raw_text: str) -> tuple[str, list[str]]:
    """Strip control chars/HTML tags and flag suspected prompt injection patterns.

    Returns (safe_display_text, suspicious_flags). Raw text is preserved separately
    for security auditing and is NEVER placed inside trusted instruction channels.
    """
    flags = detect_suspicious_flags(raw_text)
    cleaned = _CONTROL_CHAR_PATTERN.sub("", raw_text)
    cleaned = _HTML_TAG_PATTERN.sub("", cleaned)
    cleaned = html.unescape(cleaned).strip()

    if flags:
        # Remove sentences that carry directive/override patterns from display copy
        # while keeping the immutable raw description in description_raw for audit.
        sentences = re.split(r"(?<=[.!?])\s+", cleaned)
        benign = [s for s in sentences if not detect_suspicious_flags(s)]
        cleaned = " ".join(benign).strip() or "Description withheld pending safety review."

    return cleaned, flags
