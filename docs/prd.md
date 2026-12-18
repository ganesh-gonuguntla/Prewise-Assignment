# Mini PRD — Agentic Lead Automation

## Problem

A small technology-services business receives enquiries from Instagram and its website. Today a person manually reads each message, copies details into a sheet, decides whether it is promising, and chooses whom to chase. This causes slow response times, inconsistent qualification, duplicated records and lost Hot leads.

## Users

- **Sales owner/founder**: wants Hot leads surfaced quickly with enough context to act.
- **Sales/operations executive**: wants fewer copy-paste tasks and a clean handover queue.
- **Prospective customer**: wants a fast, relevant response without spam or fabricated claims.
- **Compliance/operations reviewer**: wants opt-outs, complaints and sensitive cases handled safely.

## Scope

### Automated

1. Capture Instagram-style and website-style webhook payloads.
2. Normalise both sources into one schema.
3. Extract need, budget, timeline, authority, company/location, contact details, missing fields and clarifying questions.
4. Store a deduplicated CRM record with status, owner, timestamps and audit history.
5. Score Hot/Warm/Cold with reason, confidence and evidence signals.
6. Route Hot leads to booking, Warm leads to clarification, Cold leads to park/nurture.
7. Suppress replays, duplicate follow-ups and outreach to opted-out leads.

### Human-owned

- Complaints, legal threats, abuse and explicit requests for a human.
- Prompt-injection or manipulation attempts.
- Low-confidence or conflicting cases.
- Hot/Warm leads with no usable contact channel.
- Delivery failures after retries.
- Final consultation scheduling, commercial negotiation and commitments.

## Success metrics

- **Speed-to-lead**: median time from webhook receipt to first automated action. Target: under 1 minute for Hot/Warm.
- **Hot-lead capture rate / recall**: percentage of labelled Hot leads correctly identified. Target: 95%+ in evaluation.
- **Handover acceptance rate**: percentage of automation-created handovers accepted by a human as correct. Target: 80%+.
- **Duplicate rate**: duplicate CRM records per 100 leads. Target: below 2%.
- **Follow-up compliance**: zero messages to opted-out leads and no more than two automated messages per lead.
- **Manual copying time saved**: minutes saved per lead. Target: 3–5 minutes.

## Requirements

### Functional

- At least two input payload formats with a shared normalised schema.
- Schema-validated extraction with retries and repair.
- CRM status flow enforced in code: New → Qualifying → Scored → Follow-up Sent / Handed Over / Nurtured / Closed / Opted-out.
- Dedupe across Instagram and website using email, phone, username or external id.
- Idempotent webhook processing.
- Auditable activities for input, model output, score decision and action.

### Non-functional

- No secrets in code.
- Synthetic data only in the repository.
- Local processing must be reproducible without paid services.
- Cost per lead visible in evaluation; offline replay cost is zero and hosted-model cost is estimated from tokens.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| Prompt injection manipulates score | Evidence extraction + deterministic scoring + injection handover |
| Model hallucinates budget/timeline | Schema rules, evidence strings, conservative confidence, no unsupported template slots |
| Duplicate outreach annoys lead | Event idempotency, identity dedupe, unique outbound template per lead, rate cap |
| Sensitive complaint receives sales message | Sensitive-case guardrail overrides commercial automation |
| Delivery provider fails | Retry, error queue, human fallback |
| Anonymous duplicates cannot be proven | Do not merge without strong identifier; create separate records rather than corrupt identity |

## Release plan for this assignment

- v1: offline reproducible simulation with SQLite and structured provider abstraction.
- Next: connect real webhooks/forms, a real calendar/scheduling provider and delivery provider.
- Later: dashboard analytics, human feedback labels and model/prompt iteration loop.
