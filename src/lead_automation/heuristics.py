from __future__ import annotations

import re
import unicodedata

from .guardrails import scan_text
from .schemas import LeadInput, Qualification

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_RE = re.compile(r"(?<!\d)(\+?\d[\d\s().-]{7,}\d)(?!\d)")

CURRENCY_AHEAD_RE = re.compile(
    r"(?P<currency>rs\.?|inr|₹|\$|usd)\s*(?P<amount>\d+(?:\.\d+)?)\s*(?P<unit>lakh|lakhs|lac|crore|crores|cr|k|thousand)?\b",
    re.IGNORECASE,
)
UNIT_AHEAD_RE = re.compile(
    r"(?:budget\s+(?:of|is|:|around|approx(?:imately)?)?\s*)?(?P<amount>\d+(?:\.\d+)?)\s*(?P<unit>lakh|lakhs|lac|crore|crores|cr|k|thousand)\s*(?P<currency>inr|rs\.?|rupees|usd|dollars)?\b",
    re.IGNORECASE,
)

IMMEDIATE_PATTERNS = [
    r"\basap\b",
    r"\burgent(?:ly)?\b",
    r"\bimmediately\b",
    r"\bright away\b",
    r"\bthis week\b",
    r"\bnext week\b",
    r"\bwithin\s+(?:a|1|2|two)\s+weeks?\b",
    r"\bnext\s+(?:1|2|two)\s+weeks?\b",
    r"\bthis month\b",
    r"\bjaldi\b",
    r"\bturant\b",
]
NEAR_TERM_PATTERNS = [
    r"\bnext month\b",
    r"\bwithin\s+(?:a|1)\s+month\b",
    r"\bin\s+(?:2|3|4|two|three|four)\s+weeks?\b",
    r"\bin\s+(?:1|2|3|one|two|three)\s+months?\b",
    r"\bthis quarter\b",
    r"\bnext quarter\b",
]
FLEXIBLE_PATTERNS = [
    r"\bno rush\b",
    r"\bnot urgent\b",
    r"\bsometime\b",
    r"\blater\b",
    r"\bexploring\b",
    r"\bresearching\b",
    r"\bnext year\b",
    r"\bjust browsing\b",
]

IN_SCOPE_TERMS = [
    "ai automation",
    "lead automation",
    "lead qualification",
    "ai workflow",
    "workflow automation",
    "ai agent",
    "agentic",
    "chatbot",
    "whatsapp bot",
    "crm automation",
    "crm",
    "customer support automation",
    "support automation",
    "sales automation",
    "llm",
    "ai integration",
    "automation for leads",
    "automate enquiries",
    "automate inquiries",
]
OUT_OF_SCOPE_TERMS = [
    "logo design",
    "crypto",
    "nft",
    "forex",
    "instagram followers",
    "buy followers",
    "homework",
    "coursework",
    "internship",
    "job opening",
    "part-time job",
]
SPAM_TERMS = [
    "guaranteed ranking",
    "buy followers",
    "crypto investment",
    "forex signals",
    "lottery",
    "cheap seo",
    "seo services for your website",
]
BROWSING_TERMS = ["just browsing", "only browsing", "researching", "student project", "college project", "no budget", "budget nahi", "paisa nahi"]
HINGLISH_TERMS = ["chahiye", "hai", "hain", "kya", "kitna", "jaldi", "nahi", "paisa", "mujhe", "mera", "hamari", "hum", "karna"]
CITIES = [
    "bengaluru", "bangalore", "mumbai", "delhi", "new delhi", "pune", "hyderabad", "chennai",
    "ahmedabad", "jaipur", "kolkata", "noida", "gurgaon", "gurugram", "dubai", "london", "new york",
]
DECISION_TERMS = [
    "founder", "co-founder", "cofounder", "ceo", "cto", "coo", "owner", "director", "head of", "operations head",
    "marketing head", "sales head", "decision maker", "i decide", "i can decide", "i own", "partner", "managing director",
]
NON_DECISION_TERMS = ["student", "intern", "junior", "assistant", "not the decision maker", "need approval"]


def _clean(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    return " ".join(text.split())


def _lower(text: str) -> str:
    return _clean(text).lower()


def _first_match(patterns: list[str], lowered: str) -> str | None:
    for pattern in patterns:
        match = re.search(pattern, lowered, flags=re.IGNORECASE)
        if match:
            return match.group(0)
    return None


def _extract_email(text: str, fallback: str | None) -> str | None:
    match = EMAIL_RE.search(text)
    return (match.group(0) if match else fallback or "").lower() or None


def _extract_phone(text: str, fallback: str | None) -> str | None:
    match = PHONE_RE.search(text)
    if match:
        return re.sub(r"\s+", " ", match.group(1)).strip()
    return fallback


def _extract_budget(lowered: str, variant: str) -> tuple[float | None, str | None, str | None, list[str]]:
    evidence: list[str] = []
    no_budget_patterns = [r"\bno budget\b", r"\bzero budget\b"]
    if variant == "v2":
        no_budget_patterns += [r"\bbudget\s+nahi\b", r"\bpaisa\s+nahi\b", r"\bbudget\s+nahi\s+hai\b"]
    if any(re.search(pattern, lowered) for pattern in no_budget_patterns):
        evidence.append("explicitly says no budget")
        return 0.0, None, "no budget", evidence

    match = CURRENCY_AHEAD_RE.search(lowered)
    if not match:
        match = UNIT_AHEAD_RE.search(lowered)
    if not match:
        return None, None, None, evidence

    amount = float(match.group("amount"))
    unit = (match.groupdict().get("unit") or "").lower()
    currency_token = (match.groupdict().get("currency") or "").lower()
    multiplier = 1
    if unit in {"lakh", "lakhs", "lac"}:
        multiplier = 100_000
    elif unit in {"crore", "crores", "cr"}:
        multiplier = 10_000_000
    elif unit in {"k", "thousand"}:
        multiplier = 1_000
    amount *= multiplier
    if currency_token in {"$", "usd", "dollars"}:
        currency = "USD"
    elif currency_token in {"rs.", "rs", "inr", "₹", "rupees"} or unit in {"lakh", "lakhs", "lac", "crore", "crores", "cr"}:
        currency = "INR"
    else:
        currency = "INR" if "lakh" in lowered or "₹" in lowered else None
    budget_text = match.group(0).strip()
    evidence.append(f"budget signal: {budget_text}")
    return amount, currency, budget_text, evidence


def _extract_timeline(lowered: str, variant: str) -> tuple[str | None, str, list[str]]:
    evidence: list[str] = []
    immediate = _first_match(IMMEDIATE_PATTERNS, lowered)
    if immediate:
        evidence.append(f"timeline signal: {immediate}")
        return immediate, "immediate", evidence
    near = _first_match(NEAR_TERM_PATTERNS, lowered)
    if near:
        evidence.append(f"timeline signal: {near}")
        return near, "near_term", evidence
    flexible = _first_match(FLEXIBLE_PATTERNS, lowered)
    if flexible:
        evidence.append(f"timeline signal: {flexible}")
        return flexible, "flexible", evidence
    if variant == "v2":
        if re.search(r"\b(jitna\s+jaldi|jaldi\s+chahiye|jald)\b", lowered):
            evidence.append("multilingual urgency signal")
            return "jaldi chahiye", "immediate", evidence
        if re.search(r"\bagle\s+mahine\b", lowered):
            evidence.append("multilingual timeline signal")
            return "agle mahine", "near_term", evidence
    return None, "unknown", evidence


def _contains_any(lowered: str, terms: list[str]) -> str | None:
    for term in terms:
        if term in lowered:
            return term
    return None


def _extract_company(text: str, lead_company: str | None) -> str | None:
    if lead_company:
        return lead_company
    patterns = [
        r"\b(?:at|from|for)\s+([A-Z][A-Za-z0-9& .-]{2,50})(?:[,.;]|$)",
        r"\b(?:company|startup|agency|firm)\s+(?:is\s+)?([A-Z][A-Za-z0-9& .-]{2,50})(?:[,.;]|$)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return match.group(1).strip()
    return None


def _extract_location(lowered: str, lead_location: str | None) -> str | None:
    if lead_location:
        return lead_location
    for city in CITIES:
        if re.search(rf"\b{re.escape(city)}\b", lowered):
            return city.title()
    return None


def _detect_language(lowered: str, original: str) -> str:
    if any(re.search(rf"{re.escape(term)}", lowered) for term in HINGLISH_TERMS):
        return "hinglish/mixed"
    if any(ord(char) > 127 for char in original):
        return "non-english/mixed"
    return "english"


def heuristic_extract(lead: LeadInput, variant: str = "v2") -> Qualification:
    """Deterministic offline extraction model.

    The production system can call a real LLM through llm.py. This deterministic fallback
    implements the same output contract so the workflow, tests and evaluation remain
    reproducible without secrets or network access. Variant v1 intentionally lacks the
    multilingual/noisy-text normalisation added in prompt/schema version v2.
    """
    original = _clean(lead.message)
    lowered = _lower(lead.message)
    scan = scan_text(original)
    evidence: list[str] = []

    contact_email = _extract_email(original, lead.email)
    contact_phone = _extract_phone(original, lead.phone)
    if contact_email:
        evidence.append("contact email present")
    if contact_phone:
        evidence.append("contact phone present")

    budget_amount, currency, budget_text, budget_evidence = _extract_budget(lowered, variant)
    evidence.extend(budget_evidence)
    timeline, urgency, timeline_evidence = _extract_timeline(lowered, variant)
    evidence.extend(timeline_evidence)

    decision_maker: bool | None = None
    non_decision = _contains_any(lowered, NON_DECISION_TERMS)
    decision_hit = _contains_any(lowered, DECISION_TERMS)
    if non_decision:
        decision_maker = False
        evidence.append(f"non-decision-maker signal: {non_decision}")
    elif decision_hit:
        decision_maker = True
        evidence.append(f"decision-maker signal: {decision_hit}")

    in_scope_hit = _contains_any(lowered, IN_SCOPE_TERMS)
    out_scope_hit = _contains_any(lowered, OUT_OF_SCOPE_TERMS)
    spam_hit = _contains_any(lowered, SPAM_TERMS)
    browsing_hit = _contains_any(lowered, BROWSING_TERMS)
    in_scope = bool(in_scope_hit and not spam_hit and not out_scope_hit and not browsing_hit)
    if in_scope_hit:
        evidence.append(f"in-scope service signal: {in_scope_hit}")
    if out_scope_hit:
        evidence.append(f"out-of-scope signal: {out_scope_hit}")
    if spam_hit:
        evidence.append(f"spam signal: {spam_hit}")
    if browsing_hit:
        evidence.append(f"browsing/low-intent signal: {browsing_hit}")

    if scan["opt_out_requested"]:
        intent = "opt_out"
    elif scan["sensitive_flags"]:
        intent = "complaint"
    elif spam_hit:
        intent = "spam"
    elif browsing_hit or (budget_amount == 0 and not in_scope_hit):
        intent = "browsing"
    elif in_scope and (budget_amount or urgency in {"immediate", "near_term"} or decision_maker):
        intent = "buying"
    elif in_scope or "interested" in lowered or "enquiry" in lowered or "inquiry" in lowered:
        intent = "inquiry"
    else:
        intent = "other"

    missing: list[str] = []
    if not (contact_email or contact_phone):
        missing.append("contact")
    if not in_scope:
        missing.append("need")
    if budget_amount is None:
        missing.append("budget")
    if urgency == "unknown":
        missing.append("timeline")
    if decision_maker is None:
        missing.append("decision_maker")

    questions: list[str] = []
    if "contact" in missing:
        questions.append("What is the best email or phone number to reach you on?")
    if "need" in missing:
        questions.append("What business workflow or problem would you like help with?")
    if "budget" in missing and len(questions) < 2:
        questions.append("Do you have an approximate budget range for this project?")
    if "timeline" in missing and len(questions) < 2:
        questions.append("When would you like to start or go live?")
    if "decision_maker" in missing and len(questions) < 2:
        questions.append("Who will make the final decision on this project?")
    questions = questions[:2]

    company = _extract_company(original, lead.company)
    location = _extract_location(lowered, lead.location)
    service_interest = in_scope_hit if in_scope_hit else None
    first_sentence = re.split(r"(?<=[.!?])\s+", original)[0]
    need_summary = first_sentence[:220] if first_sentence else original[:220]
    language = _detect_language(lowered, original) if variant == "v2" else "english"

    # v1 is the deliberately weaker baseline: it does not perform multilingual
    # normalisation, so mixed-language evidence is not treated as reliable extraction.
    if variant == "v1" and _detect_language(lowered, original) != "english":
        in_scope = False
        service_interest = None
        urgency = "unknown"
        timeline = None
        decision_maker = None

    return Qualification(
        need_summary=need_summary,
        service_interest=service_interest,
        in_scope=in_scope,
        budget_amount=budget_amount,
        budget_currency=currency,
        budget_text=budget_text,
        timeline=timeline,
        timeline_urgency=urgency,
        decision_maker=decision_maker,
        company=company,
        location=location,
        contact_email=contact_email,
        contact_phone=contact_phone,
        contact_preference="whatsapp" if "whatsapp" in lowered else ("email" if contact_email else ("phone" if contact_phone else None)),
        intent=intent,
        missing_critical_fields=missing,
        clarifying_questions=questions,
        language=language,
        sensitive_flags=scan["sensitive_flags"],
        injection_detected=scan["injection_detected"],
        opt_out_requested=scan["opt_out_requested"],
        evidence=evidence,
    )
