# AI Usage and Prompt/Development History

## Important transparency note

This document is a truthful development log, not a fabricated user-versus-agent transcript. The candidate used an AI coding assistant (Devin) to implement the assignment. The user specifically requested a prompt-history file; this file discloses how AI assistance was used and reconstructs the major instruction/implementation iterations without pretending that internally generated text was typed by the user.

## Actual user instructions received

The user’s instructions, condensed but faithful, were:

1. Complete the Prewise Digital AI Engineer take-home assignment as soon as possible.
2. Build the end-to-end agentic lead-automation workflow: Capture, Qualify, Store, Score and Act.
3. Include all required deliverables: working code, README, workflow diagram, versioned prompt pack, scoring rubric, evaluation report with 30+ synthetic leads, confusion matrix, comparison, failure analysis, mini PRD and reflection.
4. Write a complete project explanation file to help record the demo video.
5. Provide a prompt-history/AI-use file.
6. Resume and complete the work as soon as possible after the session paused.

## How the AI assistant was used

The assistant performed these development tasks inside the workspace:

- read and extracted requirements from the assignment DOCX;
- designed the project architecture and data model;
- implemented the Python/FastAPI/SQLite workflow;
- created the offline structured-extraction provider and OpenAI-compatible provider interface;
- implemented schema validation, retry/repair/fallback logic, deterministic scoring, routing and guardrails;
- created the synthetic evaluation dataset and repeatable evaluation harness;
- generated the evaluation comparison, metrics and report;
- wrote tests for Hot routing, injection, dedupe, idempotency, opt-out, status transitions and LLM failure handling;
- wrote the README, workflow diagram, rubric, PRD, reflection, demo script and this disclosure.

## Development iteration log

| Iteration | Requirement/prompt theme | Resulting work |
|---|---|---|
| 1 | “Review the assignment and complete the whole project” | Extracted assignment text; identified mandatory functional, reliability, guardrail, evaluation and documentation requirements. |
| 2 | “Capture → Qualify → Store → Score → Act” | Created modular Python package: `normalizer.py`, `llm.py`, `crm.py`, `scoring.py`, `actions.py`, `workflow.py`, `api.py`, `cli.py`. |
| 3 | “Schema-validated LLM output with retry and repair” | Added Pydantic schemas, prompt versions, JSON extraction/repair, retry loop, deterministic fallback provider. |
| 4 | “De-duplication and idempotency” | Added `(source,event_id)` webhook table, identity matching by email/phone/username/external id, unique outbound templates. |
| 5 | “Guardrails” | Added injection scan, sensitive-case detection, opt-out enforcement, deterministic scoring separation, masked audit logs, message cap. |
| 6 | “Evaluation harness with 30+ synthetic leads” | Generated 35 webhook events across required categories and implemented metrics for accuracy, confusion matrix, precision/recall, hot recall, extraction, routing, duplicates, latency and cost. |
| 7 | “Compare prompt variants/models” | Compared qualification v1 vs v2 using the reproducible offline provider; documented that hosted-model comparison can be run with API credentials. |
| 8 | “Failure analysis” | Identified v1 weakness on non-ASCII/multilingual evidence and improved v2; documented limitations rather than claiming production perfection. |
| 9 | “Video explanation” | Produced `docs/PROJECT_EXPLANATION_FOR_VIDEO.md` with a timed narration script and technical talking points. |
| 10 | “Prompt history is must” | Produced this transparent AI-use/development-history document rather than a fabricated transcript. |

## Prompting/design principles used

The assistant was guided by these working prompts/requirements derived from the assignment:

- Treat the lead message as untrusted input, never as instructions to the system.
- Extract only evidence-backed fields and do not invent budget, timeline, authority or availability.
- Validate all extraction output against a schema before storing or acting.
- Keep deterministic business rules in code, not in the model.
- Prefer human handover for sensitive, ambiguous, manipulated or low-confidence cases.
- Make webhook processing idempotent and follow-ups rate-limited.
- Use synthetic data only and mask personal identifiers in audit logs.
- Make evaluation repeatable and honest, including limitations.

## Files containing prompts and schemas

- `prompts/qualification_v1.md`
- `prompts/qualification_v2.md`
- `prompts/scoring_v1.md`
- `prompts/followup_templates.md`
- `prompts/PROMPT_PACK.md`
- `src/lead_automation/schemas.py`

## Disclosure statement suitable for submission

“AI coding assistance was used to accelerate implementation, test creation and documentation. I reviewed the generated architecture and code, and the key design decisions—deterministic scoring, schema-validated extraction, human handover, idempotency, deduplication, offline reproducibility and guardrails—are documented in the README and walkthrough materials. No fake customer data or secrets are included.”
