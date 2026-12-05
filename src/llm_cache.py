"""Record/replay LLM cache shared by QA relocation and CI fact extraction (S2).

Controlled by ``TRIAGECORE_LLM_MODE`` (default ``live``):
- ``live``:     always call the live LLM (records successful answers to the cache); fail if live fails.
- ``fallback``: try the live LLM first (records on success); if live fails, serve a cached answer
                (``llm.source = "recorded"``), else fail -> escalate. Used for live demos.
- ``replay``:   never call the network; serve cached answers (``llm.source = "recorded"``). Any cache
                miss fails the stage -> escalate (AGENTS rule 5).

Benchmark batch scripts pass ``prefer_cache=True`` so resumed runs reuse saved entries before calling
Groq while still supporting ``cached_only=True`` (replay).
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv

from src.browser.relocator import (
    GroqRelocator,
    RelocationError,
    RelocationRequest,
    Relocator,
)
from src.browser.relocator import (
    build_prompt as build_relocation_prompt,
)
from src.ci.facts import (
    CILogFacts,
    FactExtractor,
    GroqFactExtractor,
)
from src.ci.facts import (
    build_prompt as build_ci_prompt,
)
from src.llm import GROQ_MODEL

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RELOCATION_CACHE = REPO_ROOT / "results" / "qa_benchmark" / "relocation_cache"
DEFAULT_CI_FACTS_CACHE = REPO_ROOT / "results" / "ci_benchmark" / "facts_cache.json"

LLMMode = Literal["live", "fallback", "replay"]
LLMSource = Literal["live", "recorded"]
VALID_MODES: tuple[LLMMode, ...] = ("live", "fallback", "replay")


def llm_mode() -> LLMMode:
    """Read TRIAGECORE_LLM_MODE from environment/.env (default: 'live')."""
    load_dotenv()
    raw = os.environ.get("TRIAGECORE_LLM_MODE", "live").strip().lower()
    if raw not in VALID_MODES:
        raise ValueError(f"invalid TRIAGECORE_LLM_MODE={raw!r}; expected one of {VALID_MODES}")
    return raw  # type: ignore[return-value]


def _load_json_dict(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _load_cache_store(path: Path) -> tuple[dict[str, Any], Path]:
    """Load cache from either a single JSON file or a directory of *.json files.

    Returns ``(combined_entries, write_target_file)``.
    """
    if path.suffix == ".json":
        return _load_json_dict(path), path
    entries: dict[str, Any] = {}
    recorded = path / "recorded.json"
    if path.is_dir():
        for file in sorted(path.glob("*.json")):
            if file == recorded:
                continue
            entries.update(_load_json_dict(file))
        entries.update(_load_json_dict(recorded))
    return entries, recorded


def _save_entry(target: Path, key: str, value: Any) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    current = _load_json_dict(target)
    current[key] = value
    target.write_text(json.dumps(current, indent=1, sort_keys=True), encoding="utf-8")


def cache_entries(
    relocation_path: Path = DEFAULT_RELOCATION_CACHE,
    ci_facts_path: Path = DEFAULT_CI_FACTS_CACHE,
) -> dict[str, int]:
    """Count unique recorded entries in the relocation and CI-facts caches (for /health)."""
    reloc, _ = _load_cache_store(relocation_path)
    facts, _ = _load_cache_store(ci_facts_path)
    return {"relocation": len(reloc), "ci_facts": len(facts)}


def llm_meta(actor: Any, default_source: LLMSource = "live") -> dict[str, str]:
    """Return contract Stage.llm metadata ``{'source': 'live'|'recorded', 'model': ...}``."""
    meta = getattr(actor, "last_llm", None)
    if isinstance(meta, dict) and meta.get("source") in {"live", "recorded"} and meta.get("model"):
        return {"source": str(meta["source"]), "model": str(meta["model"])}
    source = getattr(actor, "last_source", None)
    model = getattr(actor, "model", None) or GROQ_MODEL
    return {
        "source": source if source in {"live", "recorded"} else default_source,
        "model": str(model),
    }


class CachingRelocator:
    """Record/replay wrapper for QA selector relocation (Groq runs at temperature 0).

    Failures are never cached, so a transient error is retried on the next call.
    """

    def __init__(
        self,
        inner: Relocator | None,
        path: Path = DEFAULT_RELOCATION_CACHE,
        *,
        mode: LLMMode | None = None,
        prefer_cache: bool = False,
        model: str = GROQ_MODEL,
    ) -> None:
        self.inner = inner
        self.path = path
        self.mode = mode
        self.prefer_cache = prefer_cache
        self.model = model
        self.cache, self._write_path = _load_cache_store(path)
        self.hits = 0
        self.misses = 0
        self.last_source: LLMSource | None = None

    @property
    def last_llm(self) -> dict[str, str] | None:
        return {"source": self.last_source, "model": self.model} if self.last_source else None

    def _call_live(self, request: RelocationRequest, key: str) -> str:
        if self.inner is None:
            raise RelocationError("no live relocator configured")
        selector = self.inner.relocate(request)
        self.cache[key] = selector
        _save_entry(self._write_path, key, selector)
        self.misses += 1
        self.last_source = "live"
        return selector

    def _from_cache(self, key: str) -> str:
        self.hits += 1
        self.last_source = "recorded"
        return str(self.cache[key])

    def relocate(self, request: RelocationRequest) -> str:
        key = hashlib.sha256(build_relocation_prompt(request).encode()).hexdigest()
        active = self.mode or llm_mode()

        if self.prefer_cache:
            if key in self.cache:
                return self._from_cache(key)
            if active == "replay":
                self.misses += 1
                self.last_source = "recorded"
                raise RelocationError("replay cache miss: no recorded relocation for this prompt")
            return self._call_live(request, key)

        if active == "replay":
            if key in self.cache:
                return self._from_cache(key)
            self.misses += 1
            self.last_source = "recorded"
            raise RelocationError("replay cache miss: no recorded relocation for this prompt")

        if active == "live":
            self.last_source = "live"
            return self._call_live(request, key)

        # fallback: try live first (recording on success); fall back to cache on RelocationError.
        try:
            return self._call_live(request, key)
        except RelocationError:
            if key in self.cache:
                return self._from_cache(key)
            self.misses += 1
            self.last_source = "live"
            raise


class CachingFactExtractor:
    """Record/replay wrapper for CI log fact extraction. Failed extractions are never cached."""

    def __init__(
        self,
        inner: FactExtractor | None,
        path: Path = DEFAULT_CI_FACTS_CACHE,
        cached_only: bool = False,
        *,
        mode: LLMMode | None = None,
        prefer_cache: bool = False,
        not_extracted_error: str | None = None,
        model: str = GROQ_MODEL,
    ) -> None:
        self.inner = inner
        self.path = path
        self.cached_only = cached_only
        self.mode = mode
        self.prefer_cache = prefer_cache
        self.not_extracted_error = not_extracted_error
        self.model = model
        self.cache, self._write_path = _load_cache_store(path)
        self.last_error: str | None = None
        self.hits = 0
        self.misses = 0
        self.last_source: LLMSource | None = None

    @property
    def last_llm(self) -> dict[str, str] | None:
        return {"source": self.last_source, "model": self.model} if self.last_source else None

    def _from_cache(self, key: str) -> CILogFacts:
        self.hits += 1
        self.last_error = None
        self.last_source = "recorded"
        return CILogFacts.model_validate(self.cache[key])

    def _call_live(self, log: str, key: str) -> tuple[CILogFacts, str | None]:
        if self.inner is None:
            return CILogFacts(), "no live fact extractor configured"
        facts = self.inner.extract(log)
        err = getattr(self.inner, "last_error", None)
        if not err:
            dumped = facts.model_dump()
            self.cache[key] = dumped
            _save_entry(self._write_path, key, dumped)
        return facts, err

    def _replay_miss(self) -> CILogFacts:
        self.misses += 1
        self.last_source = "recorded"
        self.last_error = self.not_extracted_error or "replay cache miss: no recorded CI facts for this prompt"
        return CILogFacts()

    def extract(self, log: str) -> CILogFacts:
        key = hashlib.sha256(build_ci_prompt(log).encode()).hexdigest()
        active: LLMMode = "replay" if self.cached_only else (self.mode or llm_mode())

        if self.prefer_cache:
            if key in self.cache:
                return self._from_cache(key)
            if active == "replay":
                return self._replay_miss()
            self.misses += 1
            self.last_source = "live"
            facts, err = self._call_live(log, key)
            self.last_error = err
            return facts

        if active == "replay":
            if key in self.cache:
                return self._from_cache(key)
            return self._replay_miss()

        if active == "live":
            self.misses += 1
            self.last_source = "live"
            facts, err = self._call_live(log, key)
            self.last_error = err
            return facts

        # fallback: try live first (recording on success); fall back to cache on failure.
        facts, err = self._call_live(log, key)
        if not err:
            self.misses += 1
            self.last_source = "live"
            self.last_error = None
            return facts
        if key in self.cache:
            return self._from_cache(key)
        self.misses += 1
        self.last_source = "live"
        self.last_error = err
        return facts


def default_relocator(
    *,
    mode: LLMMode | None = None,
    path: Path = DEFAULT_RELOCATION_CACHE,
) -> CachingRelocator:
    """Default QA relocator obeying TRIAGECORE_LLM_MODE."""
    active = mode or llm_mode()
    inner = None if active == "replay" else GroqRelocator()
    return CachingRelocator(inner, path, mode=active)


def default_fact_extractor(
    *,
    mode: LLMMode | None = None,
    path: Path = DEFAULT_CI_FACTS_CACHE,
) -> CachingFactExtractor:
    """Default CI fact extractor obeying TRIAGECORE_LLM_MODE."""
    active = mode or llm_mode()
    inner = None if active == "replay" else GroqFactExtractor()
    return CachingFactExtractor(inner, path, mode=active)
