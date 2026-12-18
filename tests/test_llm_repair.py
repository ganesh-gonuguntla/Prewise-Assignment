import json

from lead_automation.heuristics import heuristic_extract
from lead_automation.llm import extract_qualification
from lead_automation.normalizer import normalize_payload
from lead_automation.schemas import LLMResult


def sample_lead():
    return normalize_payload({
        "source": "website", "event_id": "repair-test", "full_name": "Test User", "email": "test@example.com",
        "message": "I am the founder and need AI automation. Budget is INR 5 lakh this month.",
    })


class MalformedOnceProvider:
    name = "malformed-once"

    def __init__(self):
        self.calls = 0

    def generate(self, lead, prompt, prompt_version):
        self.calls += 1
        if self.calls == 1:
            return LLMResult(data={"timeline_urgency": "not-a-valid-value"}, raw_text='prefix {"timeline_urgency": "not-a-valid-value"} suffix', model="test", prompt_version=prompt_version)
        q = heuristic_extract(lead)
        return LLMResult(data=q.model_dump(mode="json"), raw_text=json.dumps(q.model_dump(mode="json")), model="test", prompt_version=prompt_version)


class AlwaysBrokenProvider:
    name = "broken"

    def generate(self, lead, prompt, prompt_version):
        raise TimeoutError("simulated timeout")


def test_malformed_output_retries():
    provider = MalformedOnceProvider()
    q, meta = extract_qualification(sample_lead(), provider, prompt_version="v2", max_attempts=2)
    assert provider.calls == 2
    assert q.in_scope is True
    assert meta.attempts == 2


def test_llm_failure_falls_back_without_losing_lead():
    q, meta = extract_qualification(sample_lead(), AlwaysBrokenProvider(), prompt_version="v2", max_attempts=2)
    assert q.in_scope is True
    assert meta.model == "offline-heuristic-fallback"
    assert "fallback extractor used after LLM failure" in q.evidence
