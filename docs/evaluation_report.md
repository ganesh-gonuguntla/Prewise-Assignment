# Evaluation Report — Agentic Lead Automation

## Dataset

The harness uses `data/synthetic_leads.jsonl`: **35 webhook events** covering **32 unique primary synthetic leads**, one cross-channel duplicate event and two exact webhook replays. Categories include clearly hot, clearly warm, clearly cold, ambiguous/incomplete, duplicates/repeats, adversarial/sensitive and noisy real-world text. All data is synthetic.

Important execution note: this repository is fully runnable without secrets. The committed results use the deterministic offline structured-extraction provider (`offline-heuristic-v1/v2`), not a commercial hosted LLM. The same harness accepts `LEAD_LLM_PROVIDER=openai` and `OPENAI_API_KEY` for a real model run. This makes the workflow/evaluation reproducible while honestly separating plumbing quality from hosted-model quality.

## Prompt/model comparison

| Prompt/provider variant | Score accuracy | Hot recall | Field extraction | Routing correctness | Duplicate correctness | Mean latency ms | Cost/lead |
|---|---:|---:|---:|---:|---:|---:|---:|
| v1 | 96.9% | 87.5% | 96.1% | 96.9% | 100.0% | 17.4 | $0.000000 |
| v2 | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | 15.9 | $0.000000 |

**Selected variant:** `v2`. It is selected because hot-lead recall is the most important business metric, followed by overall accuracy and extraction completeness. The v2 prompt/extraction policy adds multilingual/noisy-text normalisation and stronger injection instructions.

## Confusion matrix for selected variant (`v2`)

Rows are expected labels; columns are predicted labels.

| Expected / Predicted | Hot | Warm | Cold |
|---|---:|---:|---:|
| Hot | 8 | 0 | 0 |
| Warm | 0 | 10 | 0 |
| Cold | 0 | 0 | 14 |

## Per-class precision and recall

| Class | Precision | Recall | Support |
|---|---:|---:|---:|
| Hot | 100.0% | 100.0% | 8 |
| Warm | 100.0% | 100.0% | 10 |
| Cold | 100.0% | 100.0% | 14 |

Hot recall is **100.0%**. Hot recall is protected by treating budget, authority, urgency, in-scope need and contactability as explicit evidence rather than allowing persuasive text to influence the score directly. A missing signal downgrades to Warm/human review rather than inventing facts.

## Reliability and routing

- Routing correctness: **100.0%**
- Field-extraction accuracy: **100.0%** across 76 labelled field checks
- Duplicate/replay correctness: **100.0%**
- Mean latency: **15.9 ms**; p95 **21.1 ms**
- Cost per lead in offline replay: **$0.000000**. Hosted-model cost is estimated from token usage when the OpenAI provider is enabled.

## Failure analysis

| Variant | Case | Category | Expected score/route | Actual score/route | Evidence/comment |
|---|---|---|---|---|---|
| v1 | hot006 | clearly_hot | Hot/book_consultation | Cold/nurture | explicit budget (₹6 lakh); usable contact channel; company identified; no clear in-scope need |

The selected v2 run has no primary-case classification or routing failures on this synthetic harness. That is not treated as proof of production perfection: the dataset is small and synthetic, the committed provider is deterministic, and real mixed-language/injection inputs will be broader. The v1 failure is still important because it demonstrates why multilingual/noisy-text normalisation was added in v2.

### Changes made after inspecting failures

1. Added cross-channel identity matching by email, phone, username and source-specific external id rather than relying only on the initial dedupe key.
2. Added deterministic status transitions and idempotent outbound templates so repeated webhooks cannot create duplicate CRM rows or duplicate follow-ups.
3. Added conservative handling for mixed-language and incomplete messages: missing information lowers confidence and sensitive/injected content is routed to humans.
4. Added an offline fallback extraction provider so LLM timeout/malformed-output failures do not lose the lead.

## Reproduce

```bash
python scripts/generate_dataset.py
PYTHONPATH=src python -m lead_automation.cli evaluate --dataset data/synthetic_leads.jsonl --output-dir artifacts/evaluation --prompt-versions v1,v2 --provider offline
```

Structured outputs are written to `artifacts/evaluation/results_v1.json` and `artifacts/evaluation/results_v2.json`.
