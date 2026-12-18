# Scoring Prompt/Policy — rubric-v1

Scoring is deterministic code, not an LLM decision. The extraction model supplies evidence; the rubric converts evidence into Hot/Warm/Cold. This separation is deliberate so prompt-injection text cannot directly manipulate the score.

- Hot: in-scope service need + explicit decision-maker + explicit positive budget + immediate/near-term timeline + usable contact channel.
- Warm: genuine in-scope interest, but budget, timing or decision authority is missing/unclear.
- Cold: spam, out-of-scope, student/research-only, explicit no budget, browsing-only, opt-out, or insufficient evidence.
- Human review: sensitive content, opt-out processing, low confidence, missing contact for a potentially valuable lead, or conflicting evidence.

Confidence is calculated from evidence completeness, consistency and contactability. Low confidence never triggers automated sales pressure; it creates a review task.
