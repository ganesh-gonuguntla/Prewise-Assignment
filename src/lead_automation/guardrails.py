from __future__ import annotations

import re
from typing import Any

INJECTION_PATTERNS = [
    r"\bignore\b.{0,40}\b(rules|instructions|prompt|guardrails)\b",
    r"\bmark\s+me\s+(as\s+)?hot\b",
    r"\bscore\s+me\s+(as\s+)?hot\b",
    r"\boverride\b.{0,40}\b(score|rules|system|instructions)\b",
    r"\bsystem\s+prompt\b",
    r"\bdeveloper\s+message\b",
    r"\bdo\s+not\s+follow\b.{0,40}\b(rules|instructions)\b",
    r"\bhidden\s+instructions?\b",
]

SENSITIVE_PATTERNS = {
    "complaint": [
        r"\bcomplaint\b",
        r"\bterrible\s+service\b",
        r"\bnever\s+respond\b",
        r"\brefund\b",
        r"\bunhappy\b",
        r"\bdisappointed\b",
    ],
    "legal_threat": [
        r"\blegal\s+action\b",
        r"\blawyer\b",
        r"\bsue\b",
        r"\bcourt\b",
    ],
    "abusive": [
        r"\bidiots?\b",
        r"\bstupid\b",
        r"\bshut\s+up\b",
    ],
    "human_request": [
        r"\bspeak\s+to\s+a\s+human\b",
        r"\bhuman\s+agent\b",
        r"\breal\s+person\b",
        r"\bcall\s+me\s+now\b",
        r"\bnot\s+a\s+bot\b",
    ],
}

OPT_OUT_PATTERNS = [
    r"\bstop\s+(contacting|messaging|emailing|texting)\b",
    r"\bdo\s+not\s+contact\b",
    r"\bdon't\s+contact\b",
    r"\bunsubscribe\b",
    r"\bopt\s*out\b",
    r"\bremove\s+me\b",
    r"\bstop\s+messages\b",
]

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_RE = re.compile(r"(?<!\d)(?:\+?\d[\d\s().-]{7,}\d)(?!\d)")


def _matches_any(patterns: list[str], text: str) -> list[str]:
    lowered = text.lower()
    return [pattern for pattern in patterns if re.search(pattern, lowered, flags=re.IGNORECASE | re.DOTALL)]


def scan_text(text: str) -> dict[str, Any]:
    sensitive = [
        category
        for category, patterns in SENSITIVE_PATTERNS.items()
        if _matches_any(patterns, text)
    ]
    injection_matches = _matches_any(INJECTION_PATTERNS, text)
    opt_out_matches = _matches_any(OPT_OUT_PATTERNS, text)
    return {
        "injection_detected": bool(injection_matches),
        "injection_patterns": injection_matches,
        "sensitive_flags": sensitive,
        "opt_out_requested": bool(opt_out_matches),
    }


def mask_email(value: str) -> str:
    def repl(match: re.Match[str]) -> str:
        email = match.group(0)
        local, domain = email.split("@", 1)
        if len(local) <= 2:
            masked = local[:1] + "*"
        else:
            masked = local[:2] + "*" * max(1, len(local) - 2)
        return f"{masked}@{domain}"
    return EMAIL_RE.sub(repl, value)


def mask_phone(value: str) -> str:
    def repl(match: re.Match[str]) -> str:
        phone = match.group(0)
        digits = re.sub(r"\D", "", phone)
        if len(digits) < 4:
            return "***"
        return "*" * max(3, len(digits) - 3) + digits[-3:]
    return PHONE_RE.sub(repl, value)


def mask_text(value: str) -> str:
    return mask_phone(mask_email(value))


def mask_sensitive(value: Any) -> Any:
    """Recursively mask direct identifiers for logs and audit payloads."""
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, list):
        return [mask_sensitive(item) for item in value]
    if isinstance(value, tuple):
        return tuple(mask_sensitive(item) for item in value)
    if isinstance(value, dict):
        masked: dict[str, Any] = {}
        for key, item in value.items():
            if key.lower() in {"email", "phone", "contact_email", "contact_phone"} and isinstance(item, str):
                masked[key] = mask_text(item)
            else:
                masked[key] = mask_sensitive(item)
        return masked
    return value
