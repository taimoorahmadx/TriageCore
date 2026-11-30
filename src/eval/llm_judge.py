"""LLM-only action baseline for the QA evaluation."""

from __future__ import annotations

import json
import re
from typing import Any, Protocol

from src.llm import LLMError, chat, groq_api_key


class Judge(Protocol):
    def decide(self, step: dict[str, Any]) -> str: ...


def build_prompt(step: dict[str, Any]) -> str:
    observations = step.get("observations") or {}
    bounded: dict[str, list[str]] = {}
    if isinstance(observations, dict):
        for name, messages in observations.items():
            if isinstance(messages, list):
                bounded[str(name)] = [str(message)[:200] for message in messages[:5]]
    return (
        "Decide the action for this failed browser test step.\n"
        f"Step name: {step.get('name', step.get('step_id', 'unknown'))}\n"
        f"Risk tier: {step.get('risk_tier', 'unknown')}\n"
        f"Raw signals: {json.dumps(step.get('raw_signals') or {}, ensure_ascii=True)}\n"
        f"Observations: {json.dumps(bounded, ensure_ascii=True)}\n"
        "Reply with exactly one word in backticks: `heal`, `flag` or `escalate`."
    )


def parse_action(reply: str) -> str:
    matches = re.findall(r"`([^`\n]+)`", reply)
    return matches[0] if len(matches) == 1 and matches[0] in {"heal", "flag", "escalate"} else "escalate"


class GroqJudge:
    def __init__(self, api_key: str | None = None, timeout_s: float | None = None, retries: int = 2) -> None:
        self.api_key = api_key or groq_api_key()
        self.timeout_s = timeout_s
        self.retries = retries

    def decide(self, step: dict[str, Any]) -> str:
        if not self.api_key:
            return "escalate"
        try:
            reply = chat(build_prompt(step), api_key=self.api_key, timeout_s=self.timeout_s, retries=self.retries)
        except LLMError:
            return "escalate"
        return parse_action(reply)


class FixedJudge:
    """Deterministic judge for evaluation tests."""

    def __init__(self, answer: str) -> None:
        self.answer = answer

    def decide(self, step: dict[str, Any]) -> str:
        del step
        return self.answer if self.answer in {"heal", "flag", "escalate"} else "escalate"
