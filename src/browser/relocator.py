"""Selector relocation: when a test's selector no longer finds its element, ask an LLM
(Groq, see ADR 003) to propose a new CSS selector from the surrounding HTML.

The LLM only *proposes*. Whether the proposal is used is decided later by the
ConfidenceEngine from post-click evidence. If Groq is unavailable, relocation
fails, and the engine sees "no element relocated" and escalates (fail safe).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

from src.llm import LLMError, chat, groq_api_key

MAX_HTML_CHARS = 6000


class RelocationError(RuntimeError):
    """The relocator could not produce a selector (missing key, network, unparseable reply)."""


@dataclass(frozen=True)
class RelocationRequest:
    original_selector: str
    intent: str  # what the element is for, e.g. "Add to cart button for the laptop stand"
    html: str  # DOM snippet around where the element should be


class Relocator(Protocol):
    def relocate(self, request: RelocationRequest) -> str: ...


def build_prompt(request: RelocationRequest) -> str:
    html = request.html[:MAX_HTML_CHARS]
    return (
        f"A browser test step failed: no element matches the CSS selector `{request.original_selector}`.\n"
        f"The element's purpose: {request.intent}.\n"
        f"Here is the current HTML around where it should be:\n\n{html}\n\n"
        "Reply with ONLY one CSS selector for the element that serves this purpose, wrapped in single backticks, "
        "e.g. `#new-id`. The selector is evaluated inside the HTML shown above, so do not include the "
        "elements that wrap it. Prefer an id; otherwise a specific class or attribute selector."
    )


def extract_selector(reply: str) -> str:
    matches = re.findall(r"`([^`\n]+)`", reply)
    if not matches:
        raise RelocationError(f"LLM reply contained no backticked selector: {reply[:200]!r}")
    return matches[-1].strip()


class GroqRelocator:
    def __init__(self, api_key: str | None = None, timeout_s: float | None = None, retries: int = 2) -> None:
        self.api_key = api_key or groq_api_key()
        self.timeout_s = timeout_s
        self.retries = retries

    def relocate(self, request: RelocationRequest) -> str:
        try:
            reply = chat(build_prompt(request), api_key=self.api_key, timeout_s=self.timeout_s, retries=self.retries)
        except LLMError as exc:
            raise RelocationError(f"Groq relocation failed: {exc}") from exc
        return extract_selector(reply)
