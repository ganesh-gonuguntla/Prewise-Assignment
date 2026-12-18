from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from .schemas import LeadInput, Source


def _parse_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value.strip():
        candidate = value.strip().replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(candidate)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return datetime.now(timezone.utc)


def stable_event_id(payload: dict[str, Any], source: str) -> str:
    canonical = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))
    return f"{source}-{hashlib.sha256(canonical.encode()).hexdigest()[:24]}"


def normalize_payload(payload: dict[str, Any]) -> LeadInput:
    """Normalise supported source-specific webhooks into one lead schema.

    Instagram-style simulator payload keys: ig_user_id, username, message_type, text.
    Website-style simulator payload keys: full_name, email, phone, company, message.
    Unknown extra keys are retained in metadata/raw_payload for auditability.
    """
    if not isinstance(payload, dict):
        raise TypeError("webhook payload must be a JSON object")

    source_value = str(payload.get("source") or "").lower()
    if not source_value:
        if "ig_user_id" in payload or "instagram" in str(payload.get("platform", "")).lower():
            source_value = Source.INSTAGRAM.value
        else:
            source_value = Source.WEBSITE.value
    try:
        source = Source(source_value)
    except ValueError as exc:
        raise ValueError(f"unsupported source: {source_value}") from exc

    if source is Source.INSTAGRAM:
        message = payload.get("text") or payload.get("message") or payload.get("caption") or ""
        name = payload.get("name") or payload.get("full_name") or payload.get("username")
        received_at = payload.get("timestamp") or payload.get("received_at") or payload.get("created_at")
        metadata = dict(payload.get("metadata") or {})
        metadata.setdefault("message_type", payload.get("message_type", "dm"))
        email = payload.get("email") or metadata.get("email")
        phone = payload.get("phone") or metadata.get("phone")
        company = payload.get("company") or metadata.get("company")
        location = payload.get("location") or metadata.get("location")
        external_user_id = payload.get("ig_user_id") or payload.get("external_user_id")
        username = payload.get("username")
        page_url = None
    else:
        message = payload.get("message") or payload.get("text") or payload.get("enquiry") or ""
        name = payload.get("full_name") or payload.get("name")
        received_at = payload.get("submitted_at") or payload.get("timestamp") or payload.get("received_at")
        metadata = dict(payload.get("metadata") or {})
        for key in ("utm_source", "utm_medium", "utm_campaign", "form_name"):
            if payload.get(key) is not None:
                metadata[key] = payload.get(key)
        email = payload.get("email")
        phone = payload.get("phone")
        company = payload.get("company")
        location = payload.get("location")
        external_user_id = payload.get("external_user_id") or payload.get("visitor_id")
        username = payload.get("username")
        page_url = payload.get("page_url")

    if isinstance(message, list):
        message = " ".join(str(item) for item in message)
    message = str(message)
    if not message.strip():
        raise ValueError("payload does not contain a message/text field")

    event_id = str(payload.get("event_id") or stable_event_id(payload, source.value))
    return LeadInput(
        event_id=event_id,
        source=source,
        received_at=_parse_datetime(received_at),
        external_user_id=str(external_user_id) if external_user_id else None,
        username=str(username).lstrip("@") if username else None,
        name=str(name).strip() if name else None,
        email=email,
        phone=str(phone).strip() if phone else None,
        company=str(company).strip() if company else None,
        location=str(location).strip() if location else None,
        message=message,
        page_url=page_url,
        metadata=metadata,
        raw_payload=payload,
    )
