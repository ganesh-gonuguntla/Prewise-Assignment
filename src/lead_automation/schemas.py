from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Source(str, Enum):
    INSTAGRAM = "instagram"
    WEBSITE = "website"


class LeadStatus(str, Enum):
    NEW = "New"
    QUALIFYING = "Qualifying"
    SCORED = "Scored"
    FOLLOW_UP_SENT = "Follow-up Sent"
    HANDED_OVER = "Handed Over"
    NURTURED = "Nurtured"
    CLOSED = "Closed"
    OPTED_OUT = "Opted-out"


class ScoreLabel(str, Enum):
    HOT = "Hot"
    WARM = "Warm"
    COLD = "Cold"


class RouteAction(str, Enum):
    BOOK_CONSULTATION = "book_consultation"
    SEND_FOLLOW_UP = "send_follow_up"
    NURTURE = "nurture"
    HUMAN_REVIEW = "human_review"
    OPT_OUT = "opt_out"
    NO_ACTION = "no_action"


class LeadInput(BaseModel):
    event_id: str
    source: Source
    received_at: datetime = Field(default_factory=utcnow)
    external_user_id: str | None = None
    username: str | None = None
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    company: str | None = None
    location: str | None = None
    message: str
    page_url: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    raw_payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("email")
    @classmethod
    def normalise_email(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip().lower()
        return value or None

    @field_validator("message")
    @classmethod
    def message_must_exist(cls, value: str) -> str:
        value = " ".join(str(value).split())
        if not value:
            raise ValueError("message must not be empty")
        return value


class Qualification(BaseModel):
    need_summary: str = ""
    service_interest: str | None = None
    in_scope: bool = False
    budget_amount: float | None = None
    budget_currency: str | None = None
    budget_text: str | None = None
    timeline: str | None = None
    timeline_urgency: Literal["immediate", "near_term", "flexible", "unknown"] = "unknown"
    decision_maker: bool | None = None
    company: str | None = None
    location: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    contact_preference: str | None = None
    intent: Literal["buying", "inquiry", "browsing", "spam", "complaint", "opt_out", "other"] = "other"
    missing_critical_fields: list[str] = Field(default_factory=list)
    clarifying_questions: list[str] = Field(default_factory=list, max_length=2)
    language: str = "unknown"
    sensitive_flags: list[str] = Field(default_factory=list)
    injection_detected: bool = False
    opt_out_requested: bool = False
    evidence: list[str] = Field(default_factory=list)


class ScoreResult(BaseModel):
    score: ScoreLabel
    reason: str
    confidence: float = Field(ge=0.0, le=1.0)
    signals: list[str] = Field(default_factory=list)
    scoring_version: str = "rubric-v1"


class ActionResult(BaseModel):
    action: RouteAction
    status: LeadStatus
    message: str | None = None
    handover_reason: str | None = None
    delivery_status: Literal["not_applicable", "sent", "failed", "suppressed"] = "not_applicable"
    error: str | None = None
    owner: str = "automation"


class WorkflowResult(BaseModel):
    lead_id: str
    event_id: str
    duplicate_lead: bool = False
    idempotent_replay: bool = False
    qualification: Qualification | None = None
    score_result: ScoreResult | None = None
    action_result: ActionResult | None = None
    status: LeadStatus | None = None
    processing_ms: float = 0.0
    cost_usd: float = 0.0
    error: str | None = None


class LLMResult(BaseModel):
    data: dict[str, Any]
    raw_text: str
    model: str
    prompt_version: str
    attempts: int = 1
    repaired: bool = False
    cost_usd: float = 0.0


class LeadRecord(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    dedupe_key: str
    source: Source
    status: LeadStatus = LeadStatus.NEW
    owner: str = "automation"
