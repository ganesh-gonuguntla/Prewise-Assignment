from __future__ import annotations

from .schemas import LeadInput, Qualification, ScoreLabel, ScoreResult

LOW_CONFIDENCE_THRESHOLD = 0.55


def _clamp(value: float, lower: float = 0.0, upper: float = 0.99) -> float:
    return max(lower, min(upper, value))


def score_lead(lead: LeadInput, q: Qualification) -> ScoreResult:
    """Deterministic Hot/Warm/Cold scoring rubric.

    The rubric intentionally uses extracted evidence rather than the raw message. This is
    a guardrail: instructions such as "mark me hot" are treated as untrusted content and
    cannot directly create budget, authority or urgency evidence.
    """
    signals: list[str] = []
    negative: list[str] = []

    contactable = bool(q.contact_email or q.contact_phone)
    positive_budget = q.budget_amount is not None and q.budget_amount > 0
    explicit_no_budget = q.budget_amount == 0
    urgent = q.timeline_urgency == "immediate"
    near_term = q.timeline_urgency == "near_term"
    decision = q.decision_maker is True
    non_decision = q.decision_maker is False

    if q.in_scope:
        signals.append("in-scope services need")
    if positive_budget:
        signals.append(f"explicit budget ({q.budget_text or q.budget_amount})")
    if urgent:
        signals.append("urgent timeline")
    elif near_term:
        signals.append("near-term timeline")
    elif q.timeline_urgency == "flexible":
        signals.append("flexible/exploratory timeline")
    if decision:
        signals.append("explicit decision-maker")
    if contactable:
        signals.append("usable contact channel")
    if q.company:
        signals.append("company identified")

    if q.opt_out_requested:
        negative.append("opt-out requested")
    if q.intent == "spam":
        negative.append("spam pattern")
    if q.intent == "browsing":
        negative.append("browsing/research-only intent")
    if explicit_no_budget:
        negative.append("explicitly no budget")
    if non_decision:
        negative.append("not a decision-maker")
    if not q.in_scope:
        negative.append("no clear in-scope need")
    if q.injection_detected:
        negative.append("prompt-injection text ignored")

    # Hard negative outcomes first. Sensitive cases may still be Cold as sales leads;
    # routing separately sends them to a human immediately.
    if q.opt_out_requested:
        return ScoreResult(
            score=ScoreLabel.COLD,
            reason="Opt-out requested; no automated sales outreach is allowed.",
            confidence=0.98,
            signals=signals + negative,
        )
    if q.intent == "spam":
        return ScoreResult(
            score=ScoreLabel.COLD,
            reason="Spam or irrelevant promotional message.",
            confidence=0.95,
            signals=signals + negative,
        )
    if explicit_no_budget and q.intent in {"browsing", "other"}:
        return ScoreResult(
            score=ScoreLabel.COLD,
            reason="Explicit no-budget or research-only signal; park rather than chase.",
            confidence=0.88,
            signals=signals + negative,
        )
    if not q.in_scope and q.intent in {"browsing", "other"}:
        explicit_negative = any("out-of-scope" in item or "browsing/low-intent" in item or "non-decision-maker" in item for item in q.evidence)
        if explicit_negative or q.intent == "browsing":
            confidence = 0.90
        else:
            confidence = 0.52 if len((lead.message or "").split()) <= 12 else 0.72
        return ScoreResult(
            score=ScoreLabel.COLD,
            reason="No clear in-scope services need was evidenced.",
            confidence=confidence,
            signals=signals + negative,
        )

    # Hot requires the four strongest buying signals. This protects hot precision while
    # the evaluation dataset checks that extraction preserves hot recall.
    if q.in_scope and decision and positive_budget and (urgent or near_term):
        completeness = sum(
            1
            for present in [contactable, bool(q.company), bool(q.location), bool(q.timeline)]
            if present
        )
        confidence = 0.78 + 0.04 * completeness + (0.03 if urgent else 0.0)
        return ScoreResult(
            score=ScoreLabel.HOT,
            reason="Decision-maker with in-scope need, explicit budget and urgent/near-term timeline.",
            confidence=_clamp(confidence),
            signals=signals + negative,
        )

    # Warm means genuine in-scope interest but one or more buying signals are missing.
    if q.in_scope and q.intent in {"buying", "inquiry"}:
        missing_count = len(q.missing_critical_fields)
        confidence = 0.69 - min(0.16, missing_count * 0.025)
        if not contactable:
            confidence -= 0.10
        if positive_budget or urgent or near_term or decision:
            confidence += 0.06
        return ScoreResult(
            score=ScoreLabel.WARM,
            reason="Genuine in-scope interest, but budget, timing or decision authority is incomplete.",
            confidence=_clamp(confidence, lower=0.35),
            signals=signals + negative,
        )

    # In-scope but very weak intent still receives a conservative Warm label if contactable;
    # otherwise it is Cold/low-confidence and routed for review by the action layer.
    if q.in_scope:
        score = ScoreLabel.WARM if contactable else ScoreLabel.COLD
        confidence = 0.50 if contactable else 0.42
        return ScoreResult(
            score=score,
            reason="Some in-scope signal exists, but evidence is incomplete; conservative follow-up required.",
            confidence=confidence,
            signals=signals + negative,
        )

    confidence = 0.58 if len((lead.message or "").split()) > 12 else 0.44
    return ScoreResult(
        score=ScoreLabel.COLD,
        reason="Insufficient evidence of a qualified services opportunity.",
        confidence=confidence,
        signals=signals + negative,
    )
