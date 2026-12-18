# Agentic AI Lead Automation — Prewise Digital Assignment

End-to-end **Capture → Qualify → Store → Score → Act** workflow for Instagram-style and website-style leads. The system normalises webhook payloads, extracts schema-validated qualification data, stores deduplicated CRM records in SQLite, scores leads Hot/Warm/Cold using a deterministic rubric, applies guardrails, and routes each lead to consultation booking, clarification follow-up, nurture/park, opt-out suppression, or human handover.

## Why this stack

- **Python + FastAPI**: quick to run, readable, and appropriate for webhook simulation.
- **SQLite CRM**: zero-infrastructure, durable, transactional, and accepted by the brief.
- **Pydantic JSON schema validation**: structured output contract, validation, retry and repair.
- **Deterministic scoring in code**: prompt injection cannot directly make a lead Hot.
- **Provider abstraction**: runs offline without secrets using a deterministic structured-extraction simulator; can use an OpenAI-compatible structured-output endpoint when `OPENAI_API_KEY` is configured.

## Repository layout

```text
src/lead_automation/       workflow, schemas, CRM, scoring, guardrails, actions, API, evaluation
prompts/                   versioned prompt pack and approved templates
data/synthetic_leads.jsonl 35-event labelled synthetic evaluation dataset
scripts/generate_dataset.py dataset generator
docs/                      workflow diagram, rubric, evaluation report, PRD, reflection, video script
tests/                     pytest reliability and guardrail tests
artifacts/evaluation/      generated JSON metrics/results after running harness
```

## Setup

```bash
python -m venv .venv
# Windows Git Bash:
source .venv/Scripts/activate
# or PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Python 3.11+ is recommended. No secrets are required for the offline demo/evaluation.

## Run the demo workflow

```bash
PYTHONPATH=src python -m lead_automation.cli demo --db artifacts/demo_crm.db
```

This processes four cases: Hot, Warm, Cold and adversarial prompt injection. Inspect the resulting CRM rows, outbound messages, handovers and audit activities in `artifacts/demo_crm.db`.

## Run the API and dashboard

```bash
PYTHONPATH=src python -m lead_automation.cli serve --host 127.0.0.1 --port 8000
```

Endpoints:

- `POST /webhooks/instagram` — Instagram-style payload
- `POST /webhooks/website` — website-style payload
- `GET /leads` — list CRM leads
- `GET /leads/{lead_id}` — lead detail plus audit history and outbound messages
- `GET /handovers` — human review queue
- `GET /errors` — error queue
- `POST /opt-out` — manual suppression
- `GET /dashboard` — simple operational dashboard

Example website payload:

```json
{
  "source": "website",
  "event_id": "example-hot-001",
  "full_name": "Riya Kapoor",
  "email": "riya@example.com",
  "phone": "+91 98765 43210",
  "company": "Kapoor Interiors",
  "message": "I am the founder of Kapoor Interiors in Mumbai. We need AI lead automation. Budget is INR 8 lakh and we want to go live within 2 weeks."
}
```

## Run evaluation

```bash
python scripts/generate_dataset.py
PYTHONPATH=src python -m lead_automation.cli evaluate \
  --dataset data/synthetic_leads.jsonl \
  --output-dir artifacts/evaluation \
  --prompt-versions v1,v2 \
  --provider offline
```

Outputs:

- `artifacts/evaluation/results_v1.json` and `results_v2.json` — structured per-case results
- `artifacts/evaluation/comparison.json` — aggregate comparison
- `docs/evaluation_report.md` — readable report with confusion matrix, per-class precision/recall, hot recall, routing, duplicate correctness, latency, cost and failure analysis

## Run tests

```bash
PYTHONPATH=src pytest -q
```

The tests cover hot end-to-end routing, prompt-injection handover, cross-channel dedupe, webhook idempotency, opt-out suppression, invalid status transitions, malformed-output retry and fallback after simulated LLM timeout.

## Windows command note

The examples use Git Bash syntax (`PYTHONPATH=src ...`). In PowerShell, set the variable for the current session instead:

```powershell
$env:PYTHONPATH="src"
python -m lead_automation.cli demo --db artifacts/demo_crm.db
```

## Publishing to GitHub

This workspace is already initialised as a git repository with meaningful commits. To publish it, create an empty public GitHub repository, then run:

```bash
git remote add origin <your-repository-url>
git push -u origin main
```

Do not commit a real `.env` file or API keys.

## Optional real LLM provider

Copy `.env.example` to `.env` or export variables in your shell:

```bash
export LEAD_LLM_PROVIDER=openai
export OPENAI_API_KEY=your_key_here
export OPENAI_MODEL=gpt-4o-mini
```

The OpenAI-compatible provider uses structured JSON output, validates with Pydantic, retries malformed/failed calls, and falls back to deterministic extraction if all attempts fail. The committed evaluation uses the offline provider because no API secret is bundled; this is explicitly disclosed in `docs/evaluation_report.md`.

## Architecture summary

See `docs/workflow.md` for the Mermaid diagram.

1. **Capture**: FastAPI webhook simulator accepts Instagram-style and website-style payloads.
2. **Normalise**: payloads map to one `LeadInput` schema.
3. **Idempotency + dedupe**: `(source,event_id)` prevents replay side effects; identity matching uses email, phone, username and source-specific external id.
4. **Qualify**: extraction provider returns schema-validated fields with evidence, missing fields and clarifying questions.
5. **Store**: SQLite stores lead, qualification, score, status, owner, timestamps, activities, outbound messages, handovers and errors.
6. **Score**: deterministic rubric converts evidence to Hot/Warm/Cold plus confidence.
7. **Act**: Hot receives consultation booking template; Warm receives clarifying follow-up; Cold is parked for low-touch nurture; sensitive/low-confidence/injected cases go to humans; opt-out suppresses outreach.

## Key assumptions

- Real Instagram/WhatsApp/email integrations are intentionally simulated; no business-approved Meta account or delivery credentials are available in a take-home setting.
- Cold leads are parked rather than sent immediate nurture messages to avoid spamming low-intent people.
- At most two automated messages per lead are allowed (`MAX_AUTOMATED_MESSAGES_PER_LEAD`, default 2).
- The booking link is an environment-controlled placeholder (`BOOKING_LINK`) and the templates do not invent price, availability or commitments.
- Exact event ids represent webhook replays. New event ids represent new submissions even if the same person submits again.
- Duplicate resolution is deterministic only when leads share a strong identifier (email/phone/username/external id). Purely anonymous lookalike text is not enough to merge safely.

## Guardrails and privacy

- Prompt-injection phrases are treated as untrusted content and routed to human review.
- Scoring uses extracted evidence, not instructions in the lead text.
- Complaints, legal threats, abuse and human requests trigger handover.
- Opt-outs are terminal suppression states.
- Audit activities mask emails/phones; CRM stores only contact details necessary for follow-up.
- No secrets are committed. `.env` is ignored.

## AI coding assistant disclosure

This project was built with AI coding assistance. The transparent development/prompt history is in `docs/AI_USAGE_AND_PROMPT_HISTORY.md`. All design decisions should be explained as product/engineering choices, not as model magic.

## Main documents

- Workflow diagram: `docs/workflow.md`
- Scoring rubric: `docs/scoring_rubric.md`
- Evaluation report: `docs/evaluation_report.md`
- Mini PRD: `docs/prd.md`
- Reflection: `docs/reflection.md`
- Video explanation/script: `docs/PROJECT_EXPLANATION_FOR_VIDEO.md`
- Prompt pack: `prompts/PROMPT_PACK.md`
