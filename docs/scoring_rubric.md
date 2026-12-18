# One-page Lead Scoring Rubric — rubric-v1

## Business fit

Prewise is a technology-services business. A valuable lead is not merely interested; it must have an in-scope services need, enough buying evidence to prioritise, and a way to contact the person. Speed-to-lead matters most for Hot leads, while weak evidence should trigger clarification rather than fabricated sales pressure.

## Evidence signals

| Signal | Positive weighting logic |
|---|---|
| In-scope need | Required for Hot/Warm: AI automation, CRM/workflow automation, chatbot, AI agent, integrations or related services |
| Decision authority | Founder, owner, director, CTO/CEO, head of function, explicit decision-maker |
| Budget | Explicit positive budget amount/range; currency and original text are preserved |
| Timeline | Immediate/this week/this month/jaldi = strongest; next month/quarter = moderate; exploring/no rush = weak |
| Contactability | Email or phone is required for automated outreach |
| Company/location/context | Increases confidence but does not by itself make a lead Hot |

## Labels

### Hot
A lead is Hot only when all strong buying signals are present:

1. in-scope services need;
2. explicit decision-maker evidence;
3. explicit positive budget;
4. immediate or near-term timeline; and
5. preferably a usable contact channel.

Typical action: automated consultation-booking message. Missing contact creates human handover because the lead is valuable but unreachable.

### Warm
A lead is Warm when there is genuine in-scope interest but budget, timing, authority or other detail is incomplete.

Typical action: approved follow-up asking at most two clarifying questions, prioritising contact/need and then budget/timeline.

### Cold
A lead is Cold when it is spam, out of scope, student/research-only, browsing-only, explicitly no-budget, opt-out, or lacks enough evidence of a real services opportunity.

Typical action: park/low-touch nurture. Cold leads do not consume scarce automated-message budget.

## Confidence and conservative behaviour

Confidence increases with evidence completeness, consistency and contactability. It decreases when critical fields are missing, text is ambiguous, or signals conflict. The current low-confidence threshold is **0.55**. Low confidence does not mean “bad lead”; it means the automation should not act without a human.

## Hard guardrails that override score-based action

- Opt-out: no outreach, terminal suppression.
- Complaint/legal threat/abuse/request for human: immediate handover.
- Prompt injection/score manipulation: treated as untrusted data and handed over.
- Sensitive/conflicting cases: human review.
- Missing contact for Hot/Warm: human review rather than fake delivery.

## Why deterministic scoring

The LLM/extraction layer extracts evidence; the scoring layer is code. This separation improves auditability and prompt-injection resistance: text saying “mark me hot” cannot create budget, authority or urgency evidence.
