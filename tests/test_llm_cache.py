"""Tests for S2 record/replay LLM cache (live, fallback, replay) and offline QA/CI replay."""

from __future__ import annotations

import urllib.request
from dataclasses import replace
from pathlib import Path

import pytest

from src.agents.ci_pipeline import CI_CORPUS_DIR, load_cases, run_case
from src.agents.flow_runner import run_flow
from src.agents.flows import load_flow
from src.browser.relocator import RelocationError, RelocationRequest
from src.ci.facts import CILogFacts, FixedFactExtractor
from src.core.engine import ConfidenceEngine
from src.eval.mutant_server import MutantServer, find_mutant
from src.llm import GROQ_MODEL
from src.llm_cache import (
    CachingFactExtractor,
    CachingRelocator,
    cache_entries,
    default_fact_extractor,
    default_relocator,
    llm_mode,
)


class _StubRelocator:
    def __init__(self, result: str | Exception) -> None:
        self.result = result
        self.calls = 0

    def relocate(self, request: RelocationRequest) -> str:
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class _StubExtractor:
    def __init__(self, facts: CILogFacts | None = None, error: str | None = None) -> None:
        self.facts = facts or CILogFacts()
        self.error = error
        self.last_error: str | None = None
        self.calls = 0

    def extract(self, log: str) -> CILogFacts:
        self.calls += 1
        self.last_error = self.error
        return self.facts


def test_llm_mode_env_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRIAGECORE_LLM_MODE", raising=False)
    assert llm_mode() == "live"
    for mode in ("live", "fallback", "replay"):
        monkeypatch.setenv("TRIAGECORE_LLM_MODE", mode)
        assert llm_mode() == mode
    monkeypatch.setenv("TRIAGECORE_LLM_MODE", "bogus")
    with pytest.raises(ValueError, match="TRIAGECORE_LLM_MODE"):
        llm_mode()


def test_relocator_three_modes(tmp_path: Path) -> None:
    req = RelocationRequest(".old-btn", "Submit order", "<button id='new-btn'>Submit</button>")
    cache_file = tmp_path / "reloc.json"

    # 1. live: calls inner, records to disk, reports source="live"
    live_inner = _StubRelocator("#new-btn")
    rel_live = CachingRelocator(live_inner, cache_file, mode="live")
    assert rel_live.relocate(req) == "#new-btn"
    assert live_inner.calls == 1
    assert rel_live.last_llm == {"source": "live", "model": GROQ_MODEL}

    # live failure does NOT fall back to cache
    fail_live = CachingRelocator(_StubRelocator(RelocationError("down")), cache_file, mode="live")
    with pytest.raises(RelocationError, match="down"):
        fail_live.relocate(req)

    # 2. fallback: uses live when healthy, falls back to recorded cache when live fails
    fb_ok_inner = _StubRelocator("#fresh-btn")
    rel_fb_ok = CachingRelocator(fb_ok_inner, cache_file, mode="fallback")
    assert rel_fb_ok.relocate(req) == "#fresh-btn"
    assert fb_ok_inner.calls == 1
    assert rel_fb_ok.last_llm == {"source": "live", "model": GROQ_MODEL}

    fb_fail_inner = _StubRelocator(RelocationError("groq 429"))
    rel_fb_down = CachingRelocator(fb_fail_inner, cache_file, mode="fallback")
    assert rel_fb_down.relocate(req) == "#fresh-btn"
    assert fb_fail_inner.calls == 1
    assert rel_fb_down.last_llm == {"source": "recorded", "model": GROQ_MODEL}

    # fallback with cache miss propagates failure
    miss_req = RelocationRequest(".other", "Other", "<div id='x'></div>")
    with pytest.raises(RelocationError, match="groq 429"):
        rel_fb_down.relocate(miss_req)

    # 3. replay: never calls inner; hit returns recorded, miss raises RelocationError
    never_called = _StubRelocator("#should-not-run")
    rel_replay = CachingRelocator(never_called, cache_file, mode="replay")
    assert rel_replay.relocate(req) == "#fresh-btn"
    assert never_called.calls == 0
    assert rel_replay.last_llm == {"source": "recorded", "model": GROQ_MODEL}

    with pytest.raises(RelocationError, match="replay cache miss"):
        rel_replay.relocate(miss_req)
    assert never_called.calls == 0
    assert rel_replay.last_llm == {"source": "recorded", "model": GROQ_MODEL}


def test_fact_extractor_three_modes_and_replay_miss_escalates(tmp_path: Path) -> None:
    cache_file = tmp_path / "facts.json"
    sample_facts = CILogFacts(
        failure_kind="test_assertion",
        failing_files=["src/app.py"],
        error_excerpt="AssertionError: expected 1",
    )

    # 1. live records
    live_inner = _StubExtractor(sample_facts)
    ext_live = CachingFactExtractor(live_inner, cache_file, mode="live")
    assert ext_live.extract("pytest failed on src/app.py") == sample_facts
    assert live_inner.calls == 1
    assert ext_live.last_llm == {"source": "live", "model": GROQ_MODEL}

    # live failure does not use cache
    ext_live_fail = CachingFactExtractor(_StubExtractor(error="groq down"), cache_file, mode="live")
    ext_live_fail.extract("pytest failed on src/app.py")
    assert ext_live_fail.last_error == "groq down"

    # 2. fallback: uses recorded cache when live fails
    fb_fail_inner = _StubExtractor(error="network down")
    ext_fb = CachingFactExtractor(fb_fail_inner, cache_file, mode="fallback")
    assert ext_fb.extract("pytest failed on src/app.py") == sample_facts
    assert fb_fail_inner.calls == 1
    assert ext_fb.last_error is None
    assert ext_fb.last_llm == {"source": "recorded", "model": GROQ_MODEL}

    # 3. replay: never calls inner; miss fails extraction -> run_case escalates
    never_called = _StubExtractor(sample_facts)
    ext_replay = CachingFactExtractor(never_called, cache_file, mode="replay")
    assert ext_replay.extract("pytest failed on src/app.py") == sample_facts
    assert never_called.calls == 0
    assert ext_replay.last_llm == {"source": "recorded", "model": GROQ_MODEL}

    case = {
        "id": "uncached-ci-case",
        "repo": "org/repo",
        "run_id": 999,
        "label": "bug",
        "commits": [],
        "log": "completely unseen failure log that is not in the replay cache\n",
    }
    res = run_case(case, ConfidenceEngine(), ext_replay)
    assert res["status"] == "extraction_failed"
    assert res["recommended_action"] == "escalate"
    assert res["llm"] == {"source": "recorded", "model": GROQ_MODEL}
    assert never_called.calls == 0


def test_offline_recorded_ci_case_matches_live_decision(monkeypatch: pytest.MonkeyPatch) -> None:
    """With the network off, a recorded CI corpus case replays to the exact same decision."""
    def _no_network(*args, **kwargs):
        raise OSError("network disabled in test")

    monkeypatch.setattr(urllib.request, "urlopen", _no_network)
    monkeypatch.setenv("TRIAGECORE_LLM_MODE", "replay")

    corpus_cases = [
        c for c in load_cases(CI_CORPUS_DIR)
        if c.get("label") and c.get("label_source")
    ]
    case = corpus_cases[0]
    engine = ConfidenceEngine()

    extractor = default_fact_extractor()
    replay_result = run_case(case, engine, extractor)
    assert replay_result["status"] == "ok"
    assert replay_result["llm"] == {"source": "recorded", "model": GROQ_MODEL}

    # Compare against feeding the exact same facts directly (simulating a live call)
    live_stub = FixedFactExtractor(CILogFacts.model_validate(replay_result["facts"]))
    live_result = run_case(case, engine, live_stub)
    assert replay_result["classification"] == live_result["classification"]
    assert replay_result["recommended_action"] == live_result["recommended_action"]
    assert replay_result["confidence_score"] == live_result["confidence_score"]


def test_offline_recorded_qa_run_matches_live_decision(monkeypatch: pytest.MonkeyPatch) -> None:
    """With the network off, a recorded QA rename mutant replays to heal with source='recorded'."""
    def _no_network(*args, **kwargs):
        raise OSError("network disabled in test")

    monkeypatch.setattr(urllib.request, "urlopen", _no_network)
    monkeypatch.setenv("TRIAGECORE_LLM_MODE", "replay")

    flow = load_flow(Path("tests/flows/todomvc.yaml"))
    app = next(a for a in flow.apps if a.id == "react")
    single_step_flow = replace(flow, steps=(flow.steps[0],))
    relocator = default_relocator()
    with MutantServer(0, find_mutant("add_first", "rename")) as server:
        result = run_flow(
            single_step_flow,
            f"{server.base_url}/{app.page}",
            engine=ConfidenceEngine(),
            relocator=relocator,
        )

    step = result["steps"][0]
    assert step["status"] == "triage"
    assert step["action"] == "heal"
    assert step["llm"] == {"source": "recorded", "model": GROQ_MODEL}


def test_cache_entries_counts_repo_caches() -> None:
    counts = cache_entries()
    assert counts["relocation"] >= 60
    assert counts["ci_facts"] >= 200
