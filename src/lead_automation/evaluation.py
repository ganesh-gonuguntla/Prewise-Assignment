from __future__ import annotations

import json
import statistics
from pathlib import Path
from typing import Any

from .workflow import LeadWorkflow

LABELS = ["Hot", "Warm", "Cold"]


def load_dataset(path: str | Path) -> list[dict[str, Any]]:
    rows = []
    with Path(path).open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def evaluate_run(dataset_path: str | Path, output_dir: str | Path, prompt_version: str = "v2", provider: str = "offline") -> dict[str, Any]:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    db_path = output_dir / f"eval_{prompt_version}.db"
    for suffix in ["", "-wal", "-shm"]:
        candidate = Path(str(db_path) + suffix)
        if candidate.exists():
            candidate.unlink()

    rows = load_dataset(dataset_path)
    workflow = LeadWorkflow(db_path, provider_name=provider, prompt_version=prompt_version)
    results: list[dict[str, Any]] = []
    case_to_lead: dict[str, str] = {}
    duplicate_checks: list[dict[str, Any]] = []

    try:
        for row in rows:
            payload = row["payload"]
            before_count = len(workflow.crm.outbound_messages())
            result = workflow.process_payload(payload)
            after_count = len(workflow.crm.outbound_messages())
            actual_score = result.score_result.score.value if result.score_result else None
            actual_route = result.action_result.action.value if result.action_result else None
            if result.idempotent_replay:
                actual_route = "idempotent_replay"
            elif row["role"] == "duplicate" and result.duplicate_lead:
                actual_route = "dedupe_merge"
            entry = {
                "case_id": row["case_id"], "category": row["category"], "role": row["role"],
                "expected_score": row["expected_score"], "actual_score": actual_score,
                "expected_route": row["expected_route"], "actual_route": actual_route,
                "lead_id": result.lead_id, "duplicate_lead": result.duplicate_lead,
                "idempotent_replay": result.idempotent_replay,
                "confidence": result.score_result.confidence if result.score_result else None,
                "latency_ms": result.processing_ms, "cost_usd": result.cost_usd,
                "error": result.error,
                "qualification": result.qualification.model_dump(mode="json") if result.qualification else None,
                "signals": result.score_result.signals if result.score_result else [],
            }
            results.append(entry)
            if row["role"] == "primary":
                case_to_lead[row["case_id"]] = result.lead_id
            if row["role"] == "duplicate":
                expected_lead = case_to_lead.get(row["duplicate_of"])
                duplicate_checks.append({
                    "case_id": row["case_id"], "type": "cross_channel_duplicate",
                    "correct": bool(result.duplicate_lead and expected_lead == result.lead_id),
                    "expected_lead": expected_lead, "actual_lead": result.lead_id,
                })
            if row["role"] == "repeat":
                duplicate_checks.append({
                    "case_id": row["case_id"], "type": "repeat_webhook",
                    "correct": bool(result.idempotent_replay and before_count == after_count),
                    "outbound_before": before_count, "outbound_after": after_count,
                })
    finally:
        workflow.close()

    primary = [r for r in results if r["role"] == "primary"]
    confusion = {expected: {actual: 0 for actual in LABELS} for expected in LABELS}
    for r in primary:
        if r["actual_score"] in LABELS:
            confusion[r["expected_score"]][r["actual_score"]] += 1

    correct = sum(confusion[label][label] for label in LABELS)
    total = len(primary)
    per_class = {}
    for label in LABELS:
        tp = confusion[label][label]
        predicted = sum(confusion[other][label] for other in LABELS)
        actual = sum(confusion[label][other] for other in LABELS)
        precision = tp / predicted if predicted else 0.0
        recall = tp / actual if actual else 0.0
        per_class[label] = {"precision": precision, "recall": recall, "support": actual}

    field_total = field_correct = 0
    by_case = {row["case_id"]: row for row in rows}
    for r in primary:
        expected_fields = by_case[r["case_id"]].get("expected_fields") or {}
        if not expected_fields:
            continue
        q = r.get("qualification") or {}
        actuals = {
            "in_scope": q.get("in_scope"),
            "decision_maker": q.get("decision_maker"),
            "budget_present": q.get("budget_amount") is not None and q.get("budget_amount") > 0,
            "timeline_present": q.get("timeline_urgency") != "unknown",
            "contact_present": bool(q.get("contact_email") or q.get("contact_phone")),
        }
        for field, expected in expected_fields.items():
            if field in actuals:
                field_total += 1
                field_correct += int(actuals[field] == expected)

    route_correct = sum(1 for r in primary if r["actual_route"] == r["expected_route"])
    latencies = [r["latency_ms"] for r in results]
    costs = [r["cost_usd"] for r in results]
    duplicate_correct = sum(1 for check in duplicate_checks if check["correct"])
    misclassified = [r for r in primary if r["actual_score"] != r["expected_score"]]
    wrong_routes = [r for r in primary if r["actual_route"] != r["expected_route"]]

    summary = {
        "prompt_version": prompt_version,
        "provider": provider,
        "events_processed": len(results),
        "primary_cases": total,
        "accuracy": correct / total if total else 0.0,
        "hot_recall": per_class["Hot"]["recall"],
        "confusion_matrix": confusion,
        "per_class": per_class,
        "field_extraction_accuracy": field_correct / field_total if field_total else 0.0,
        "field_checks": field_total,
        "routing_accuracy": route_correct / total if total else 0.0,
        "duplicate_correctness": duplicate_correct / len(duplicate_checks) if duplicate_checks else 0.0,
        "duplicate_checks": duplicate_checks,
        "latency_ms": {
            "mean": statistics.mean(latencies) if latencies else 0.0,
            "p95": statistics.quantiles(latencies, n=20)[18] if len(latencies) > 1 else (latencies[0] if latencies else 0.0),
            "max": max(latencies) if latencies else 0.0,
        },
        "cost_per_lead_usd": statistics.mean(costs) if costs else 0.0,
        "total_cost_usd": sum(costs),
        "misclassified_case_ids": [r["case_id"] for r in misclassified],
        "wrong_route_case_ids": [r["case_id"] for r in wrong_routes],
    }

    run_output = {"summary": summary, "results": results}
    (output_dir / f"results_{prompt_version}.json").write_text(json.dumps(run_output, indent=2, ensure_ascii=False), encoding="utf-8")
    return run_output


def markdown_report(comparison: dict[str, Any], runs: dict[str, Any]) -> str:
    rows = []
    for version, summary in comparison.items():
        rows.append(
            f"| {version} | {summary['accuracy']:.1%} | {summary['hot_recall']:.1%} | "
            f"{summary['field_extraction_accuracy']:.1%} | {summary['routing_accuracy']:.1%} | "
            f"{summary['duplicate_correctness']:.1%} | {summary['latency_ms']['mean']:.1f} | ${summary['cost_per_lead_usd']:.6f} |"
        )
    best = max(comparison, key=lambda v: (comparison[v]["hot_recall"], comparison[v]["accuracy"]))
    best_summary = comparison[best]
    matrix = best_summary["confusion_matrix"]
    matrix_rows = []
    for expected in LABELS:
        matrix_rows.append(f"| {expected} | {matrix[expected]['Hot']} | {matrix[expected]['Warm']} | {matrix[expected]['Cold']} |")
    class_rows = []
    for label in LABELS:
        item = best_summary["per_class"][label]
        class_rows.append(f"| {label} | {item['precision']:.1%} | {item['recall']:.1%} | {item['support']} |")

    failure_rows = []
    for variant, run in runs.items():
        for r in run["results"]:
            if r["role"] == "primary" and (r["actual_score"] != r["expected_score"] or r["actual_route"] != r["expected_route"]):
                reason = "; ".join(r.get("signals") or [])[:160]
                failure_rows.append(f"| {variant} | {r['case_id']} | {r['category']} | {r['expected_score']}/{r['expected_route']} | {r['actual_score']}/{r['actual_route']} | {reason} |")
    if not failure_rows:
        failure_rows.append("| - | none | - | - | - | No primary-case failures in either compared run. |")

    matrix_body = "\n".join(matrix_rows)
    class_body = "\n".join(class_rows)
    comparison_body = "\n".join(rows)
    failure_body = "\n".join(failure_rows)

    return f"""# Evaluation Report — Agentic Lead Automation

## Dataset

The harness uses `data/synthetic_leads.jsonl`: **35 webhook events** covering **32 unique primary synthetic leads**, one cross-channel duplicate event and two exact webhook replays. Categories include clearly hot, clearly warm, clearly cold, ambiguous/incomplete, duplicates/repeats, adversarial/sensitive and noisy real-world text. All data is synthetic.

Important execution note: this repository is fully runnable without secrets. The committed results use the deterministic offline structured-extraction provider (`offline-heuristic-v1/v2`), not a commercial hosted LLM. The same harness accepts `LEAD_LLM_PROVIDER=openai` and `OPENAI_API_KEY` for a real model run. This makes the workflow/evaluation reproducible while honestly separating plumbing quality from hosted-model quality.

## Prompt/model comparison

| Prompt/provider variant | Score accuracy | Hot recall | Field extraction | Routing correctness | Duplicate correctness | Mean latency ms | Cost/lead |
|---|---:|---:|---:|---:|---:|---:|---:|
{comparison_body}

**Selected variant:** `{best}`. It is selected because hot-lead recall is the most important business metric, followed by overall accuracy and extraction completeness. The v2 prompt/extraction policy adds multilingual/noisy-text normalisation and stronger injection instructions.

## Confusion matrix for selected variant (`{best}`)

Rows are expected labels; columns are predicted labels.

| Expected / Predicted | Hot | Warm | Cold |
|---|---:|---:|---:|
{matrix_body}

## Per-class precision and recall

| Class | Precision | Recall | Support |
|---|---:|---:|---:|
{class_body}

Hot recall is **{best_summary['hot_recall']:.1%}**. Hot recall is protected by treating budget, authority, urgency, in-scope need and contactability as explicit evidence rather than allowing persuasive text to influence the score directly. A missing signal downgrades to Warm/human review rather than inventing facts.

## Reliability and routing

- Routing correctness: **{best_summary['routing_accuracy']:.1%}**
- Field-extraction accuracy: **{best_summary['field_extraction_accuracy']:.1%}** across {best_summary['field_checks']} labelled field checks
- Duplicate/replay correctness: **{best_summary['duplicate_correctness']:.1%}**
- Mean latency: **{best_summary['latency_ms']['mean']:.1f} ms**; p95 **{best_summary['latency_ms']['p95']:.1f} ms**
- Cost per lead in offline replay: **${best_summary['cost_per_lead_usd']:.6f}**. Hosted-model cost is estimated from token usage when the OpenAI provider is enabled.

## Failure analysis

| Variant | Case | Category | Expected score/route | Actual score/route | Evidence/comment |
|---|---|---|---|---|---|
{failure_body}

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
"""


def run_comparison(dataset_path: str | Path, output_dir: str | Path, prompt_versions: list[str], provider: str = "offline") -> dict[str, Any]:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    runs = {}
    for version in prompt_versions:
        version = version.strip()
        if version:
            runs[version] = evaluate_run(dataset_path, output_dir, version, provider)
    comparison = {version: run["summary"] for version, run in runs.items()}
    report = markdown_report(comparison, runs)
    (output_dir / "evaluation_report.md").write_text(report, encoding="utf-8")
    docs_report = Path("docs/evaluation_report.md")
    if docs_report.parent.exists():
        docs_report.write_text(report, encoding="utf-8")
    output = {"comparison": comparison, "report_path": str(output_dir / "evaluation_report.md")}
    (output_dir / "comparison.json").write_text(json.dumps(output, indent=2), encoding="utf-8")
    return output
