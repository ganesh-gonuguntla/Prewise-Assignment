# Prompt Pack and Schema Versions

| Version | File | Purpose | Design notes |
|---|---|---|---|
| qualification-v1 | `prompts/qualification_v1.md` | Baseline structured extraction | Literal English extraction, conservative inference. |
| qualification-v2 | `prompts/qualification_v2.md` | Production candidate extraction | Adds injection handling, Hinglish/mixed-language normalisation, typo tolerance and explicit evidence capture. |
| rubric-v1 | `prompts/scoring_v1.md` | Deterministic scoring policy | Scoring is implemented in code so score manipulation text does not directly alter the result. |
| followup-v1 | `prompts/followup_templates.md` | Approved outbound templates | Template slots only; no invented claims, prices, availability or commitments. |

The runtime JSON schema is generated from `Qualification` in `src/lead_automation/schemas.py`; a committed snapshot is `prompts/qualification.schema.json`. Model outputs are parsed, repaired when possible, and validated with Pydantic before storage.
