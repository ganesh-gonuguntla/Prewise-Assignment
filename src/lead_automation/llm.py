from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Protocol

from pydantic import ValidationError

from .heuristics import heuristic_extract
from .schemas import LeadInput, LLMResult, Qualification

PROMPT_DIR = Path(__file__).resolve().parents[2] / "prompts"


class ProviderError(RuntimeError):
    pass


class StructuredProvider(Protocol):
    name: str

    def generate(self, lead: LeadInput, prompt: str, prompt_version: str) -> LLMResult:
        ...


def load_prompt(prompt_version: str) -> str:
    path = PROMPT_DIR / f"qualification_{prompt_version}.md"
    if not path.exists():
        raise FileNotFoundError(f"prompt version not found: {path}")
    return path.read_text(encoding="utf-8")


def extract_json_candidate(text: str) -> str:
    """Extract a JSON object from a model response, including fenced text."""
    stripped = text.strip()
    stripped = re.sub(r"^```(?:json)?\s*", "", stripped)
    stripped = re.sub(r"\s*```$", "", stripped)
    try:
        json.loads(stripped)
        return stripped
    except json.JSONDecodeError:
        pass
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start >= 0 and end > start:
        return stripped[start : end + 1]
    return stripped


def validate_with_repair(result: LLMResult) -> Qualification:
    try:
        return Qualification.model_validate(result.data)
    except ValidationError:
        candidate = extract_json_candidate(result.raw_text)
        parsed = json.loads(candidate)
        result.repaired = True
        return Qualification.model_validate(parsed)


class OfflineHeuristicProvider:
    """Secret-free deterministic provider implementing the same structured contract.

    This is deliberately named as a fallback/simulator in documentation. It lets the
    workflow and evaluation run without external network access while the OpenAI-compatible
    provider remains available for real LLM execution.
    """

    name = "offline-heuristic"

    def __init__(self, variant: str = "v2"):
        self.variant = variant

    def generate(self, lead: LeadInput, prompt: str, prompt_version: str) -> LLMResult:
        qualification = heuristic_extract(lead, variant=self.variant)
        data = qualification.model_dump(mode="json")
        return LLMResult(
            data=data,
            raw_text=json.dumps(data, sort_keys=True),
            model=f"offline-heuristic-{self.variant}",
            prompt_version=prompt_version,
            attempts=1,
            cost_usd=0.0,
        )


class OpenAICompatibleProvider:
    """Minimal OpenAI Chat Completions structured-output client using stdlib HTTP."""

    name = "openai-compatible"

    def __init__(
        self,
        api_key: str | None = None,
        model: str = "gpt-4o-mini",
        base_url: str = "https://api.openai.com/v1",
        timeout_seconds: float = 20.0,
    ):
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        if not self.api_key:
            raise ProviderError("OPENAI_API_KEY is not configured")

    def generate(self, lead: LeadInput, prompt: str, prompt_version: str) -> LLMResult:
        schema = Qualification.model_json_schema()
        payload = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": prompt},
                {
                    "role": "user",
                    "content": "Extract qualification data for this normalised lead. Return only schema-valid JSON.\n"
                    + json.dumps(lead.model_dump(mode="json"), ensure_ascii=False),
                },
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "Qualification", "schema": schema, "strict": False},
            },
        }
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.URLError as exc:
            raise ProviderError(f"LLM request failed: {exc}") from exc

        content = body["choices"][0]["message"]["content"]
        candidate = extract_json_candidate(content)
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError as exc:
            raise ProviderError(f"LLM returned malformed JSON: {content[:300]}") from exc

        usage = body.get("usage") or {}
        cost = estimate_cost_usd(self.model, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0))
        return LLMResult(
            data=parsed,
            raw_text=content,
            model=self.model,
            prompt_version=prompt_version,
            attempts=1,
            cost_usd=cost,
        )


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    # Conservative list for common small OpenAI models; override/extend as needed.
    pricing_per_million = {
        "gpt-4o-mini": (0.15, 0.60),
        "gpt-4.1-mini": (0.40, 1.60),
        "gpt-4.1-nano": (0.10, 0.40),
    }
    input_rate, output_rate = pricing_per_million.get(model, (0.0, 0.0))
    return (input_tokens * input_rate + output_tokens * output_rate) / 1_000_000


def make_provider(provider_name: str | None = None, prompt_version: str = "v2") -> StructuredProvider:
    provider_name = (provider_name or os.getenv("LEAD_LLM_PROVIDER") or "offline").lower()
    if provider_name in {"offline", "heuristic", "mock"}:
        return OfflineHeuristicProvider(variant=prompt_version)
    if provider_name in {"openai", "openai-compatible"}:
        return OpenAICompatibleProvider(model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"))
    raise ValueError(f"unknown provider: {provider_name}")


def extract_qualification(
    lead: LeadInput,
    provider: StructuredProvider,
    prompt_version: str = "v2",
    max_attempts: int = 3,
) -> tuple[Qualification, LLMResult]:
    """Extract schema-validated qualification with timeout/retry/repair/fallback.

    The retry boundary is here rather than in prompts: malformed JSON is repaired once
    possible, otherwise the provider is retried. If all model attempts fail, deterministic
    heuristic extraction is used and the fallback is visible in model metadata.
    """
    prompt = load_prompt(prompt_version)
    last_error: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            result = provider.generate(lead, prompt=prompt, prompt_version=prompt_version)
            result.attempts = attempt
            qualification = validate_with_repair(result)
            return qualification, result
        except Exception as exc:  # provider, timeout, malformed JSON and validation errors
            last_error = exc
            if attempt < max_attempts:
                time.sleep(min(0.25 * attempt, 1.0))

    fallback = heuristic_extract(lead, variant="v2")
    fallback.evidence.append("fallback extractor used after LLM failure")
    data = fallback.model_dump(mode="json")
    return fallback, LLMResult(
        data=data,
        raw_text=json.dumps(data, sort_keys=True),
        model="offline-heuristic-fallback",
        prompt_version=prompt_version,
        attempts=max_attempts,
        repaired=False,
        cost_usd=0.0,
    )
