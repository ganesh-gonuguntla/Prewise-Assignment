from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from .actions import execute_action
from .crm import CRM
from .guardrails import mask_sensitive
from .llm import extract_qualification, make_provider
from .normalizer import normalize_payload
from .schemas import ActionResult, LeadStatus, RouteAction, WorkflowResult
from .scoring import score_lead


class LeadWorkflow:
    """End-to-end Capture -> Qualify -> Store -> Score -> Act orchestrator."""

    def __init__(self, db_path: str | Path = "artifacts/lead_crm.db", provider_name: str | None = None, prompt_version: str = "v2"):
        self.crm = CRM(db_path)
        self.prompt_version = prompt_version
        self.provider = make_provider(provider_name, prompt_version=prompt_version)

    def close(self) -> None:
        self.crm.close()

    def _event_row(self, source: str, event_id: str) -> dict[str, Any] | None:
        row = self.crm.conn.execute(
            "SELECT * FROM webhook_events WHERE source=? AND event_id=?",
            (source, event_id),
        ).fetchone()
        return dict(row) if row else None

    def process_payload(self, payload: dict[str, Any]) -> WorkflowResult:
        started = time.perf_counter()
        lead_id: str | None = None
        lead = None
        try:
            lead = normalize_payload(payload)
            replay = self.crm.begin_event(lead.event_id, lead.source.value, payload)
            if replay:
                event = self._event_row(lead.source.value, lead.event_id) or {}
                existing_lead_id = event.get("lead_id") or "unknown"
                existing = self.crm.get_lead(existing_lead_id) if existing_lead_id != "unknown" else None
                return WorkflowResult(
                    lead_id=existing_lead_id,
                    event_id=lead.event_id,
                    idempotent_replay=True,
                    duplicate_lead=True,
                    status=LeadStatus(existing["status"]) if existing else None,
                    processing_ms=(time.perf_counter() - started) * 1000,
                )

            lead_id, duplicate = self.crm.upsert_lead(lead)
            crm_lead = self.crm.get_lead(lead_id) or {}
            self.crm.add_activity(
                lead_id,
                "input_received",
                {
                    "source": lead.source.value,
                    "event_id": lead.event_id,
                    "duplicate_lead": duplicate,
                    "payload": mask_sensitive(payload),
                },
            )

            if crm_lead.get("opted_out") or crm_lead.get("status") == LeadStatus.OPTED_OUT.value:
                action = ActionResult(
                    action=RouteAction.OPT_OUT,
                    status=LeadStatus.OPTED_OUT,
                    handover_reason="Existing lead is opted out; webhook was suppressed.",
                    delivery_status="suppressed",
                    owner="compliance",
                )
                self.crm.add_activity(lead_id, "opted_out_webhook_suppressed", {"event_id": lead.event_id})
                self.crm.complete_event(lead.event_id, lead.source.value, lead_id)
                return WorkflowResult(
                    lead_id=lead_id,
                    event_id=lead.event_id,
                    duplicate_lead=duplicate,
                    action_result=action,
                    status=LeadStatus.OPTED_OUT,
                    processing_ms=(time.perf_counter() - started) * 1000,
                )

            self.crm.set_status(lead_id, LeadStatus.QUALIFYING)
            qualification, llm_result = extract_qualification(
                lead,
                provider=self.provider,
                prompt_version=self.prompt_version,
                max_attempts=3,
            )
            self.crm.update_qualification(lead_id, qualification)
            self.crm.add_activity(
                lead_id,
                "model_output",
                {
                    "qualification": mask_sensitive(qualification.model_dump(mode="json")),
                    "raw_output": mask_sensitive(llm_result.raw_text[:4000]),
                    "attempts": llm_result.attempts,
                    "repaired": llm_result.repaired,
                    "cost_usd": llm_result.cost_usd,
                },
                model=llm_result.model,
                prompt_version=llm_result.prompt_version,
            )

            self.crm.set_status(lead_id, LeadStatus.SCORED)
            score = score_lead(lead, qualification)
            self.crm.update_score(lead_id, score)
            self.crm.add_activity(
                lead_id,
                "score_decision",
                score.model_dump(mode="json"),
                model=llm_result.model,
                prompt_version=llm_result.prompt_version,
            )

            action = execute_action(self.crm, lead_id, lead, qualification, score)
            self.crm.add_activity(
                lead_id,
                "action_taken",
                action.model_dump(mode="json"),
                model=llm_result.model,
                prompt_version=llm_result.prompt_version,
            )
            self.crm.complete_event(lead.event_id, lead.source.value, lead_id)
            return WorkflowResult(
                lead_id=lead_id,
                event_id=lead.event_id,
                duplicate_lead=duplicate,
                qualification=qualification,
                score_result=score,
                action_result=action,
                status=action.status,
                processing_ms=(time.perf_counter() - started) * 1000,
                cost_usd=llm_result.cost_usd,
            )
        except Exception as exc:
            if lead is not None:
                try:
                    self.crm.queue_error(
                        lead_id,
                        getattr(lead, "event_id", None),
                        type(exc).__name__,
                        str(exc),
                        mask_sensitive(payload),
                    )
                    if lead_id:
                        self.crm.complete_event(lead.event_id, lead.source.value, lead_id, status="error", error=str(exc))
                except Exception:
                    pass
                return WorkflowResult(
                    lead_id=lead_id or "unstored",
                    event_id=getattr(lead, "event_id", "unknown"),
                    error=f"{type(exc).__name__}: {exc}",
                    processing_ms=(time.perf_counter() - started) * 1000,
                )
            # Normalisation failure before an event/lead exists: no CRM row can be trusted.
            raise
