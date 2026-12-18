from __future__ import annotations

import html
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from .schemas import WorkflowResult
from .workflow import LeadWorkflow

DB_PATH = os.getenv("LEAD_CRM_DB", "artifacts/lead_crm.db")
PROMPT_VERSION = os.getenv("LEAD_PROMPT_VERSION", "v2")
PROVIDER = os.getenv("LEAD_LLM_PROVIDER", "offline")

app = FastAPI(title="Prewise Lead Automation", version="1.0.0")
workflow = LeadWorkflow(DB_PATH, provider_name=PROVIDER, prompt_version=PROMPT_VERSION)


class OptOutRequest(BaseModel):
    lead_id: str
    reason: str = "manual opt-out"


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/webhooks/instagram", response_model=WorkflowResult)
def instagram_webhook(payload: dict[str, Any]) -> WorkflowResult:
    payload = dict(payload)
    payload.setdefault("source", "instagram")
    result = workflow.process_payload(payload)
    if result.error:
        raise HTTPException(status_code=500, detail=result.error)
    return result


@app.post("/webhooks/website", response_model=WorkflowResult)
def website_webhook(payload: dict[str, Any]) -> WorkflowResult:
    payload = dict(payload)
    payload.setdefault("source", "website")
    result = workflow.process_payload(payload)
    if result.error:
        raise HTTPException(status_code=500, detail=result.error)
    return result


@app.get("/leads")
def list_leads() -> list[dict[str, Any]]:
    return workflow.crm.list_leads()


@app.get("/leads/{lead_id}")
def get_lead(lead_id: str) -> dict[str, Any]:
    lead = workflow.crm.get_lead(lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="lead not found")
    lead["activities"] = workflow.crm.activities_for(lead_id)
    lead["outbound_messages"] = workflow.crm.outbound_messages(lead_id)
    return lead


@app.get("/handovers")
def handovers() -> list[dict[str, Any]]:
    return workflow.crm.list_handovers()


@app.get("/errors")
def errors() -> list[dict[str, Any]]:
    return workflow.crm.list_errors()


@app.post("/opt-out")
def opt_out(request: OptOutRequest) -> dict[str, str]:
    lead = workflow.crm.get_lead(request.lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="lead not found")
    from .schemas import LeadStatus

    workflow.crm.force_status_for_terminal_event(request.lead_id, LeadStatus.OPTED_OUT)
    workflow.crm.add_activity(request.lead_id, "manual_opt_out", {"reason": request.reason})
    return {"status": "opted_out", "lead_id": request.lead_id}


@app.get("/dashboard", response_class=HTMLResponse)
def dashboard() -> str:
    leads = workflow.crm.list_leads()
    rows = []
    for lead in leads:
        rows.append(
            "<tr>"
            f"<td>{html.escape(lead.get('name') or lead.get('username') or 'unknown')}</td>"
            f"<td>{html.escape(lead.get('source') or '')}</td>"
            f"<td>{html.escape(lead.get('score') or '-')}</td>"
            f"<td>{html.escape(str(round(lead.get('confidence') or 0, 2)))}</td>"
            f"<td>{html.escape(lead.get('status') or '')}</td>"
            f"<td>{html.escape(lead.get('owner') or '')}</td>"
            f"<td><a href='/leads/{lead.get('id')}'>view</a></td>"
            "</tr>"
        )
    return """
    <html><head><title>Lead Automation Dashboard</title>
    <style>body{font-family:system-ui;margin:2rem}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ddd;padding:.5rem}th{background:#f4f4f4}</style>
    </head><body>
    <h1>Prewise Lead Automation Dashboard</h1>
    <p>Simple operational view of CRM state. Data is synthetic/demo only.</p>
    <table><thead><tr><th>Name</th><th>Source</th><th>Score</th><th>Confidence</th><th>Status</th><th>Owner</th><th>Detail</th></tr></thead>
    <tbody>""" + "\n".join(rows) + "</tbody></table></body></html>"


@app.on_event("shutdown")
def shutdown() -> None:
    workflow.close()
