from __future__ import annotations

import os
from dataclasses import dataclass

from .crm import CRM
from .schemas import ActionResult, LeadInput, LeadStatus, Qualification, RouteAction, ScoreLabel, ScoreResult
from .scoring import LOW_CONFIDENCE_THRESHOLD

MAX_AUTOMATED_MESSAGES_PER_LEAD = int(os.getenv("MAX_AUTOMATED_MESSAGES_PER_LEAD", "2"))
BOOKING_LINK = os.getenv("BOOKING_LINK", "https://example.com/book-consultation")


@dataclass
class DeliveryOutcome:
    status: str
    attempts: int
    error: str | None = None


def choose_route(score: ScoreResult, q: Qualification) -> tuple[RouteAction, str | None, str]:
    """Map score + guardrails to the next action.

    Returns (action, handover_reason, owner). Sensitive and manipulated content always
    wins over commercial automation.
    """
    if q.opt_out_requested:
        return RouteAction.OPT_OUT, "Lead requested opt-out; suppress all outreach.", "compliance"
    if q.sensitive_flags:
        return RouteAction.HUMAN_REVIEW, "Sensitive case: " + ", ".join(q.sensitive_flags), "human-inbox"
    if q.injection_detected:
        return RouteAction.HUMAN_REVIEW, "Prompt-injection/score-manipulation attempt requires review.", "human-inbox"
    if score.confidence < LOW_CONFIDENCE_THRESHOLD:
        return RouteAction.HUMAN_REVIEW, f"Low confidence ({score.confidence:.2f}) requires human review.", "human-inbox"
    if score.score is ScoreLabel.HOT:
        if not (q.contact_email or q.contact_phone):
            return RouteAction.HUMAN_REVIEW, "Hot lead has no usable contact channel.", "human-inbox"
        return RouteAction.BOOK_CONSULTATION, None, "automation"
    if score.score is ScoreLabel.WARM:
        if not (q.contact_email or q.contact_phone):
            return RouteAction.HUMAN_REVIEW, "Warm lead has no usable contact channel.", "human-inbox"
        return RouteAction.SEND_FOLLOW_UP, None, "automation"
    return RouteAction.NURTURE, None, "automation"


def compose_followup(action: RouteAction, lead: LeadInput, q: Qualification) -> tuple[str, str, str]:
    name = lead.name or "there"
    need = q.need_summary or "your enquiry"
    if action is RouteAction.BOOK_CONSULTATION:
        template_key = "hot-consultation-v1"
        subject = "Consultation booking"
        body = (
            f"Hi {name}, thanks for reaching out about {need}. "
            f"You can book a Teams or Google Meet consultation here: {BOOKING_LINK}. "
            "If the link does not work for you, reply with two suitable times and we will help coordinate."
        )
        return template_key, subject, body
    if action is RouteAction.SEND_FOLLOW_UP:
        template_key = "warm-clarification-v1"
        questions = q.clarifying_questions or [
            "Do you have an approximate budget range for this project?",
            "When would you like to start or go live?",
        ]
        subject = "A couple of details about your enquiry"
        body = (
            f"Hi {name}, thanks for your enquiry about {need}. "
            "To point you to the right person, could you share: " + " ".join(questions[:2])
        )
        return template_key, subject, body
    template_key = "cold-nurture-v1"
    subject = "Thanks for your interest"
    body = (
        f"Hi {name}, thanks for your interest. We will keep your details for occasional relevant updates. "
        "If your plans change, reply with what you are trying to build and your expected timeline."
    )
    return template_key, subject, body


def simulate_delivery(recipient: str | None, lead: LeadInput, max_attempts: int = 3) -> DeliveryOutcome:
    """Delivery adapter boundary.

    This implementation intentionally logs rather than sending real email/WhatsApp. It still
    exercises retry/failure semantics. Set metadata.simulate_delivery_failure to
    "transient" or "always" in a synthetic payload to test retry behaviour.
    """
    if not recipient:
        return DeliveryOutcome(status="failed", attempts=0, error="missing recipient")
    mode = str(lead.metadata.get("simulate_delivery_failure", "")).lower()
    last_error = "delivery failed"
    for attempt in range(1, max_attempts + 1):
        if mode == "always":
            last_error = "simulated permanent delivery failure"
        elif mode == "transient" and attempt < 2:
            last_error = "simulated transient delivery failure"
        else:
            return DeliveryOutcome(status="sent", attempts=attempt)
    return DeliveryOutcome(status="failed", attempts=max_attempts, error=last_error)


def execute_action(crm: CRM, crm_lead_id: str, lead: LeadInput, q: Qualification, score: ScoreResult) -> ActionResult:
    action, handover_reason, owner = choose_route(score, q)
    crm.update_owner(crm_lead_id, owner)

    if action is RouteAction.OPT_OUT:
        crm.force_status_for_terminal_event(crm_lead_id, LeadStatus.OPTED_OUT)
        crm.add_activity(crm_lead_id, "opt_out_enforced", {"reason": handover_reason})
        return ActionResult(
            action=action,
            status=LeadStatus.OPTED_OUT,
            handover_reason=handover_reason,
            delivery_status="suppressed",
            owner="compliance",
        )

    if action is RouteAction.HUMAN_REVIEW:
        crm.create_handover(crm_lead_id, handover_reason or "Human review required", priority="high" if q.sensitive_flags else "normal")
        crm.set_status(crm_lead_id, LeadStatus.HANDED_OVER)
        crm.add_activity(crm_lead_id, "handover_created", {"reason": handover_reason})
        return ActionResult(
            action=action,
            status=LeadStatus.HANDED_OVER,
            handover_reason=handover_reason,
            delivery_status="not_applicable",
            owner=owner,
        )

    if action is RouteAction.NURTURE:
        # Cold leads are parked by default. This is a deliberate anti-spam choice: a cold or
        # irrelevant enquiry should not consume the limited automated-message budget.
        crm.set_status(crm_lead_id, LeadStatus.NURTURED)
        crm.add_activity(crm_lead_id, "lead_parked", {"reason": score.reason})
        return ActionResult(
            action=action,
            status=LeadStatus.NURTURED,
            message="Parked for low-touch nurture; no immediate outbound message.",
            delivery_status="suppressed",
            owner=owner,
        )

    current_count = crm.outbound_count(crm_lead_id)
    if current_count >= MAX_AUTOMATED_MESSAGES_PER_LEAD:
        crm.create_handover(crm_lead_id, "Automated message cap reached", priority="normal")
        crm.set_status(crm_lead_id, LeadStatus.HANDED_OVER)
        return ActionResult(
            action=RouteAction.HUMAN_REVIEW,
            status=LeadStatus.HANDED_OVER,
            handover_reason="Automated message cap reached",
            delivery_status="suppressed",
            owner="human-inbox",
        )

    template_key, subject, body = compose_followup(action, lead, q)
    recipient = q.contact_email or q.contact_phone
    outcome = simulate_delivery(recipient, lead)
    if outcome.status == "sent":
        message_id, created = crm.record_outbound(
            crm_lead_id, template_key, recipient, subject, body, "sent", outcome.attempts, None
        )
        crm.set_status(crm_lead_id, LeadStatus.FOLLOW_UP_SENT)
        crm.add_activity(
            crm_lead_id,
            "followup_sent",
            {"message_id": message_id, "template_key": template_key, "created": created, "attempts": outcome.attempts},
        )
        return ActionResult(
            action=action,
            status=LeadStatus.FOLLOW_UP_SENT,
            message=body,
            delivery_status="sent",
            owner=owner,
        )

    error = outcome.error or "delivery failed"
    crm.record_outbound(crm_lead_id, template_key, recipient, subject, body, "failed", outcome.attempts, error)
    crm.queue_error(crm_lead_id, lead.event_id, "delivery_failure", error, {"recipient_present": bool(recipient), "template_key": template_key})
    crm.create_handover(crm_lead_id, "Delivery failed after retries; manual follow-up required", priority="high")
    crm.set_status(crm_lead_id, LeadStatus.HANDED_OVER)
    return ActionResult(
        action=RouteAction.HUMAN_REVIEW,
        status=LeadStatus.HANDED_OVER,
        handover_reason="Delivery failed after retries; manual follow-up required",
        delivery_status="failed",
        error=error,
        owner="human-inbox",
    )
