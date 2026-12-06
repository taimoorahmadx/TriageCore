"""Contract referee tests mirroring docs/contracts/api_ui.md (S4, Section 3 & Section 8)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.agents.ci_pipeline import run_case
from src.api.adapters import (
    attach_alert,
    ci_result_to_run,
    qa_result_to_run,
    verify_result_to_run,
)
from src.api.app import app
from src.api.schemas import Alert, HealerRun, Health, Mutant, Policy, Run
from src.ci.facts import CILogFacts, FixedFactExtractor
from src.core.engine import ConfidenceEngine
from src.core.models import ConfidenceEngineInput
from src.db.store import SqliteStore
from src.llm import GROQ_MODEL


def _sample_qa_result() -> dict:
    engine = ConfidenceEngine()
    raw_signals = {
        "selector_healed": True,
        "relocated_match_count": 1,
        "original_resolved_after_wait": False,
        "action_succeeded": True,
        "uncaught_page_errors": 0,
        "console_errors": 0,
        "failed_requests": 0,
        "third_party_failed_requests": 0,
        "expected_state_reached": True,
        "error_state_shown": False,
    }
    ctx = {
        "step_id": "add_first",
        "page_url": "http://127.0.0.1:8765/todomvc-react/index.html",
        "original_selector": ".new-todo",
        "proposed_selector": ".todo-input",
        "relocation_scope": ".header",
        "risk_tier": "low",
    }
    out, details = engine.evaluate_detailed(
        ConfidenceEngineInput(
            evidence_type="playwright_step",
            source="qa",
            raw_signals=raw_signals,
            context=ctx,
        )
    )
    return {
        "run_id": "qa-run-001",
        "flow_id": "todomvc",
        "title": "TodoMVC",
        "url": ctx["page_url"],
        "duration_ms": 1240,
        "outcome": "passed_with_suggestions",
        "stopped_reason": None,
        "steps": [
            {
                "step_id": "add_first",
                "name": "Add first todo",
                "risk_tier": "low",
                "selector": ".new-todo",
                "status": "triage",
                "raw_signals": raw_signals,
                "context": ctx,
                "observations": {"page_errors": [], "console_errors": [], "failed_requests": [], "third_party_failed_requests": []},
                "relocation_error": None,
                "llm": {"source": "recorded", "model": GROQ_MODEL},
                "timings_ms": {"first_try": 1005, "relocation": 120, "engine": 1.2, "total": 1240},
                "engine": out.model_dump(),
                "details": details,
                "action": out.recommended_action,
                "suggested_selector": ".header >> .todo-input",
                "suggested_patch": "--- todomvc.yaml\n+++ todomvc.yaml\n- selector: '.new-todo'\n+ selector: '.header >> .todo-input'\n",
                "summary": "selector healed to .header >> .todo-input (patch suggested, not applied)",
            },
            {
                "step_id": "add_second",
                "name": "Add second todo",
                "risk_tier": "low",
                "selector": ".new-todo",
                "status": "passed",
                "action": "pass",
                "summary": "original selector worked and the expected result appeared",
            },
        ],
    }


def _sample_ci_result() -> tuple[dict, dict]:
    case = {
        "id": "demo-ci-dep",
        "repo": "example/project",
        "run_id": 12345,
        "workflow": "CI",
        "branch": "main",
        "head_sha": "abc123def",
        "label": "dependency",
        "label_source": "fixture",
        "commits": [{"sha": "abc123def", "author": "dev", "files": ["package.json", "package-lock.json"]}],
        "log": "npm ERR! ERESOLVE unable to resolve dependency tree\n",
    }
    extractor = FixedFactExtractor(
        CILogFacts(
            failure_kind="dependency_resolution",
            failing_files=["package.json"],
            error_excerpt="npm ERR! ERESOLVE unable to resolve dependency tree",
        )
    )
    res = run_case(case, ConfidenceEngine(), extractor)
    return res, case


def _sample_verify_result() -> dict:
    engine = ConfidenceEngine()
    raw = {
        "patch_category": "test_removed_or_skipped",
        "patched_test_status": "passed",
        "uncaught_page_errors": 1,
        "console_errors": 0,
        "failed_requests": 0,
        "third_party_failed_requests": 0,
        "target_same_kind": True,
    }
    out = engine.evaluate(
        ConfidenceEngineInput(
            evidence_type="test_fix",
            source="fix_gate",
            raw_signals=raw,
            context={"risk_tier": "medium"},
        )
    )
    return {
        "status": "ok",
        "url": "http://127.0.0.1:8765/todomvc-react/index.html",
        "baseline_url": "http://127.0.0.1:8766/todomvc-react/index.html",
        "risk_tier": "medium",
        "patched_test_status": "passed",
        "patched_run": {"status": "passed", "errors": [], "seconds": 2.4},
        **out.model_dump(),
        "next_step": "the fix likely hides a real bug: keep the test failing and investigate the app",
        "evidence": {
            "patch_flags": ["test_removed_or_skipped"],
            "changed_files": ["tests/todomvc-react.spec.ts"],
            "changed_steps": ['Add "Buy milk"'],
            "element_pairs": [],
            "raw_signals": raw,
        },
    }


def test_qa_run_matches_contract_schema() -> None:
    mutant = Mutant(
        app="react",
        step="add_first",
        operator="rename",
        label="Rename input class",
        expected_cause="stale_selector",
    )
    run = qa_result_to_run(_sample_qa_result(), app="react", trigger="ui", mutant=mutant)
    run, alert = attach_alert(run)

    validated = Run.model_validate(run.model_dump())
    assert validated.source == "qa"
    assert validated.outcome == "passed_with_suggestions"
    assert len(validated.decisions) == 2

    triaged, passed = validated.decisions
    assert triaged.recommended_action == "heal"
    assert triaged.patch is not None and triaged.patch.applied is False
    assert triaged.ground_truth is not None and triaged.ground_truth.expected_cause == "stale_selector"
    assert triaged.engine is not None and isinstance(triaged.engine.fit, float)
    assert [s.name for s in triaged.stages] == ["run_step", "relocate", "engine", "store", "suggest_patch", "alert"]
    reloc_stage = next(s for s in triaged.stages if s.name == "relocate")
    assert reloc_stage.llm is not None and reloc_stage.llm.source == "recorded"

    assert passed.recommended_action == "pass"
    assert passed.stages == []
    assert passed.engine is None

    assert alert is not None
    validated_alert = Alert.model_validate(alert.model_dump())
    assert str(triaged.confidence_score) in validated_alert.pr_comment_markdown
    assert (triaged.reasoning_trace or "") in validated_alert.pr_comment_markdown


def test_ci_run_matches_contract_schema_and_fail_safe() -> None:
    res, case = _sample_ci_result()
    run = ci_result_to_run(res, case=case, trigger="webhook")
    run, alert = attach_alert(run)

    validated = Run.model_validate(run.model_dump())
    assert validated.source == "ci"
    assert validated.trigger == "webhook"
    assert len(validated.decisions) == 1
    dec = validated.decisions[0]
    assert dec.step_id is None
    assert dec.engine is not None and isinstance(dec.engine.fit, float)
    assert any(s.name == "extract_facts" and s.llm is not None for s in dec.stages)
    assert any(s.name == "queue_job" and s.status == "ok" for s in dec.stages)
    assert alert is not None
    Alert.model_validate(alert.model_dump())

    # Fail-safe extraction failure -> escalate with failed stage
    failed_res = {
        "case_id": "bad-ci",
        "repo": "example/project",
        "run_id": 99,
        "status": "extraction_failed",
        "extraction_error": "replay cache miss",
        "llm": {"source": "recorded", "model": GROQ_MODEL},
        "recommended_action": "escalate",
        "log_excerpt": "error",
        "duration_ms": 12.0,
    }
    fail_run = Run.model_validate(ci_result_to_run(failed_res).model_dump())
    assert fail_run.decisions[0].recommended_action == "escalate"
    ext_stage = next(s for s in fail_run.decisions[0].stages if s.name == "extract_facts")
    assert ext_stage.status == "failed"


def test_verify_run_matches_contract_schema() -> None:
    healer = HealerRun(
        id="react__add_first__rename_throw",
        healer="Playwright healer via opencode · nemotron-3-ultra (free)",
        app="react",
        step="add_first",
        operator="rename_throw",
        split="dev",
        patch_category="test_removed_or_skipped",
        diff="--- tests/todomvc-react.spec.ts\n+++ tests/todomvc-react.spec.ts\n",
        recorded_at="2026-12-04T00:00:00Z",
        benchmark_outcome="masked",
    )
    run = verify_result_to_run(
        _sample_verify_result(),
        spec_name="tests/todomvc-react.spec.ts",
        healer_run=healer,
        engine=ConfidenceEngine(),
    )
    run, alert = attach_alert(run)

    validated = Run.model_validate(run.model_dump())
    assert validated.source == "fix_gate"
    assert validated.outcome == "fix_rejected"
    assert validated.demo.healer_run_id == healer.id
    assert len(validated.decisions) == 1
    dec = validated.decisions[0]
    assert dec.recommended_action == "reject"
    assert dec.engine is not None and isinstance(dec.engine.fit, float)
    assert dec.ground_truth is not None and dec.ground_truth.benchmark_outcome == "masked"
    assert dec.patch is not None and dec.patch.kind == "test_fix" and dec.patch.applied is False
    assert [s.name for s in dec.stages] == [
        "load_fix",
        "run_patched_test",
        "classify_patch",
        "compare_element",
        "engine",
        "store",
        "reject",
        "alert",
    ]
    assert alert is not None and alert.severity == "action_needed"


def test_sqlite_store_runs_and_alerts_roundtrip(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / "triagecore.sqlite3")
    qa_run, qa_alert = attach_alert(qa_result_to_run(_sample_qa_result(), app="react", created_at="2026-12-05T10:00:00+00:00"))
    ci_res, ci_case = _sample_ci_result()
    ci_run, _ = attach_alert(ci_result_to_run(ci_res, case=ci_case, created_at="2026-12-05T11:00:00+00:00"))

    store.save_run(qa_run.model_dump())
    store.save_run(ci_run.model_dump())
    assert qa_alert is not None
    store.save_alert(qa_alert.model_dump())

    # Newest first; summary omits stages & engine
    listed = store.list_runs(limit=10, summary=True)
    assert [r["id"] for r in listed] == [ci_run.id, qa_run.id]
    assert listed[0]["decisions"][0]["stages"] == []
    assert listed[0]["decisions"][0]["engine"] is None

    # Filter by source
    qa_only = store.list_runs(source="qa")
    assert len(qa_only) == 1 and qa_only[0]["id"] == qa_run.id

    # Full get_run preserves stages and engine
    full = store.get_run(qa_run.id)
    assert full is not None
    Run.model_validate(full)
    assert len(full["decisions"][0]["stages"]) > 0
    assert full["decisions"][0]["engine"] is not None

    # Alert roundtrip
    fetched_alert = store.get_alert(qa_alert.id)
    assert fetched_alert is not None
    Alert.model_validate(fetched_alert)


# ---------------------------------------------------------------- S5 HTTP endpoint contract tests

def test_health_mutants_healer_runs_and_ci_cases_endpoints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRIAGECORE_DB_PATH", str(tmp_path / "api.sqlite3"))
    monkeypatch.setenv("TRIAGECORE_LLM_MODE", "replay")
    client = TestClient(app)

    # Endpoint 14: GET /health
    r_health = client.get("/health")
    assert r_health.status_code == 200
    health = Health.model_validate(r_health.json())
    assert health.ok is True
    assert health.llm_mode == "replay"
    assert health.cache_entries.relocation >= 60
    assert health.cache_entries.ci_facts >= 200

    # Endpoint 3: GET /api/qa/mutants?app=react
    r_mutants = client.get("/api/qa/mutants", params={"app": "react"})
    assert r_mutants.status_code == 200
    mutants = [Mutant.model_validate(m) for m in r_mutants.json()]
    assert len(mutants) > 0
    assert all(m.app == "react" for m in mutants)

    # Endpoint 5: GET /api/healer/runs?app=react&outcome=masked
    r_healer = client.get("/api/healer/runs", params={"app": "react", "outcome": "masked"})
    assert r_healer.status_code == 200
    hruns = [HealerRun.model_validate(h) for h in r_healer.json()]
    assert len(hruns) > 0
    assert all(h.app == "react" and h.benchmark_outcome == "masked" for h in hruns)

    # Endpoint 7: GET /api/ci/cases (labels hidden)
    r_cases = client.get("/api/ci/cases")
    assert r_cases.status_code == 200
    ci_cases = r_cases.json()
    assert len(ci_cases) > 50
    assert all("label" not in c and c["label_hidden"] is True for c in ci_cases)

    # Endpoint 8: POST /api/ci/run -> Run (recorded cache, 0 network calls)
    corpus_case = next(c for c in ci_cases if c["source_type"] == "historical_github_actions")
    r_ci = client.post("/api/ci/run", json={"case_id": corpus_case["id"]})
    assert r_ci.status_code == 200
    ci_run = Run.model_validate(r_ci.json())
    assert ci_run.source == "ci"
    assert len(ci_run.decisions) == 1
    ext_stage = next(s for s in ci_run.decisions[0].stages if s.name == "extract_facts")
    assert ext_stage.llm is not None and ext_stage.llm.source == "recorded"

    # Endpoint 1 & 2: GET /api/runs and GET /api/runs/{id}
    r_list = client.get("/api/runs", params={"source": "ci", "limit": 10})
    assert r_list.status_code == 200
    listed = [Run.model_validate(x) for x in r_list.json()]
    assert any(x.id == ci_run.id for x in listed)
    assert listed[0].decisions[0].stages == []

    r_detail = client.get(f"/api/runs/{ci_run.id}")
    assert r_detail.status_code == 200
    detail = Run.model_validate(r_detail.json())
    assert len(detail.decisions[0].stages) > 0

    # Error codes: 404 unknown ids, 400 invalid source
    assert client.get("/api/runs/does-not-exist").status_code == 404
    assert client.get("/api/runs", params={"source": "bogus"}).status_code == 400
    assert client.post("/api/ci/run", json={"case_id": "missing"}).status_code == 404
    assert client.post("/api/verify/run", json={"healer_run_id": "missing"}).status_code == 404


def test_qa_run_and_verify_run_endpoints_contract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRIAGECORE_DB_PATH", str(tmp_path / "api2.sqlite3"))
    monkeypatch.setenv("TRIAGECORE_LLM_MODE", "replay")
    client = TestClient(app)

    # Endpoint 4: POST /api/qa/run (real Playwright + recorded Groq relocation)
    r_qa = client.post(
        "/api/qa/run",
        json={"app": "react", "flow_id": "todomvc", "mutant": {"step": "add_first", "operator": "rename"}},
    )
    assert r_qa.status_code == 200
    qa_run = Run.model_validate(r_qa.json())
    assert qa_run.source == "qa"
    assert qa_run.demo.mutant is not None and qa_run.demo.mutant.operator == "rename"
    assert qa_run.decisions[0].recommended_action == "heal"
    assert qa_run.decisions[0].patch is not None and qa_run.decisions[0].patch.applied is False

    # Bad input returns 400/404, never 500
    assert client.post("/api/qa/run", json={"app": "no-such-app"}).status_code == 404
    assert client.post(
        "/api/qa/run",
        json={"app": "react", "mutant": {"step": "add_first", "operator": "not_an_op"}},
    ).status_code == 400

    # Endpoint 6: POST /api/verify/run (mock run_and_verify to keep unit contract test fast & OS-independent)
    from src.api import verify_routes

    monkeypatch.setattr(verify_routes, "run_and_verify", lambda *a, **kw: _sample_verify_result())
    masked_id = client.get("/api/healer/runs", params={"app": "react", "outcome": "masked"}).json()[0]["id"]
    r_verify = client.post("/api/verify/run", json={"healer_run_id": masked_id, "risk_tier": "medium"})
    assert r_verify.status_code == 200
    v_run = Run.model_validate(r_verify.json())
    assert v_run.source == "fix_gate"
    assert v_run.demo.healer_run_id == masked_id
    assert v_run.decisions[0].recommended_action == "reject"
    assert v_run.decisions[0].ground_truth is not None
    assert v_run.decisions[0].ground_truth.benchmark_outcome == "masked"

    # Both QA and Verify runs appear in inbox (Endpoint 1)
    inbox = client.get("/api/runs", params={"limit": 10}).json()
    assert {r["id"] for r in inbox} >= {qa_run.id, v_run.id}


# ---------------------------------------------------------------- S8 Alerts & S9 Webhook replay tests

def test_alerts_endpoints_and_slack_delivery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.api import alerts_routes

    monkeypatch.setenv("TRIAGECORE_DB_PATH", str(tmp_path / "alerts.sqlite3"))
    monkeypatch.setenv("TRIAGECORE_LLM_MODE", "replay")
    # slack_webhook_url() calls load_dotenv(), which would restore a real URL from a developer's .env
    # after delenv; control it directly, and fake the HTTP call from the start so no test can reach Slack.
    webhook: dict[str, str | None] = {"url": None}
    sent_payloads: list[dict] = []
    monkeypatch.setattr(alerts_routes, "slack_webhook_url", lambda: webhook["url"])
    monkeypatch.setattr(alerts_routes, "post_slack_webhook", lambda url, payload: sent_payloads.append(payload))
    client = TestClient(app)

    # Create a CI run with an alert
    ci_cases = client.get("/api/ci/cases").json()
    corpus_case = next(c for c in ci_cases if c["source_type"] == "historical_github_actions")
    run = Run.model_validate(client.post("/api/ci/run", json={"case_id": corpus_case["id"]}).json())
    assert run.alert is not None
    alert_id = run.alert.id

    # Endpoint 11: GET /api/alerts/{id}
    r_alert = client.get(f"/api/alerts/{alert_id}")
    assert r_alert.status_code == 200
    alert = Alert.model_validate(r_alert.json())
    assert alert.run_id == run.id
    assert alert.sent == []

    # Endpoint 12: 503 when Slack webhook is not configured
    assert client.post(f"/api/alerts/{alert_id}/send", json={"channel": "slack"}).status_code == 503
    assert client.get("/api/alerts/no-such-alert").status_code == 404

    assert sent_payloads == []

    # Endpoint 12: 200 when configured (mocked Slack HTTP call) and records sent timestamp
    webhook["url"] = "https://hooks.slack.test/services/T/B/X"

    r_send = client.post(f"/api/alerts/{alert_id}/send", json={"channel": "slack"})
    assert r_send.status_code == 200
    updated_alert = Alert.model_validate(r_send.json())
    assert len(updated_alert.sent) == 1 and updated_alert.sent[0].channel == "slack"
    assert len(sent_payloads) == 1 and "blocks" in sent_payloads[0]

    # Run record also reflects the sent Slack delivery
    updated_run = Run.model_validate(client.get(f"/api/runs/{run.id}").json())
    assert updated_run.alert is not None and len(updated_run.alert.sent) == 1


def test_webhook_replay_creates_run_and_sends_slack_alert(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hashlib
    import hmac

    from src.api import alerts_routes

    secret = "demo-webhook-secret"
    monkeypatch.setenv("TRIAGECORE_DB_PATH", str(tmp_path / "webhook_replay.sqlite3"))
    monkeypatch.setenv("TRIAGECORE_LLM_MODE", "replay")
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", secret)
    monkeypatch.setenv("TRIAGECORE_SLACK_WEBHOOK_URL", "https://hooks.slack.test/services/T/B/Y")

    sent_payloads: list[dict] = []
    monkeypatch.setattr(alerts_routes, "post_slack_webhook", lambda url, payload: sent_payloads.append(payload))

    payload_bytes = Path("tests/fixtures/webhooks/demo_workflow_run.json").read_bytes()
    sig = "sha256=" + hmac.new(secret.encode(), payload_bytes, hashlib.sha256).hexdigest()

    client = TestClient(app)
    r = client.post(
        "/api/ci/webhook",
        content=payload_bytes,
        headers={
            "Content-Type": "application/json",
            "X-GitHub-Event": "workflow_run",
            "X-GitHub-Delivery": "demo-replay-001",
            "X-Hub-Signature-256": sig,
        },
    )
    assert r.status_code == 202
    body = r.json()
    assert body["accepted"] is True
    assert body["run_id"] == 40113062409
    triage_run_id = body["triage_run_id"]

    # TestClient runs FastAPI BackgroundTasks synchronously before returning
    r_run = client.get(f"/api/runs/{triage_run_id}")
    assert r_run.status_code == 200
    run = Run.model_validate(r_run.json())
    assert run.source == "ci"
    assert run.trigger == "webhook"
    assert run.decisions[0].classification == "bug"
    assert run.decisions[0].recommended_action == "escalate"
    assert run.alert is not None and len(run.alert.sent) == 1
    assert len(sent_payloads) == 1


# ---------------------------------------------------------------- S10 Endpoints 9 & 13, S11 Legacy removal

def test_policy_and_live_ci_triage_endpoints_and_legacy_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.api import ci_routes
    from src.ci.github import GitHubError

    monkeypatch.setenv("TRIAGECORE_DB_PATH", str(tmp_path / "s10.sqlite3"))
    monkeypatch.setenv("TRIAGECORE_LLM_MODE", "replay")
    client = TestClient(app)

    # Endpoint 13: GET /api/policy
    r_policy = client.get("/api/policy")
    assert r_policy.status_code == 200
    policy = Policy.model_validate(r_policy.json())
    assert set(policy.domains) == {"qa", "ci", "fix_gate"}
    assert policy.domains["qa"].causes == ["stale_selector", "likely_regression", "flaky"]
    assert policy.domains["ci"].causes == ["flaky", "dependency", "bug", "infra"]
    assert policy.domains["fix_gate"].causes == ["stale_test", "app_regression"]
    assert policy.domains["fix_gate"].loss["high"]["accept"]["app_regression"] == 100.0

    # Endpoint 9: POST /api/ci/triage -> 400 on bad URL, 502 on GitHubError, 200 Run on success
    assert client.post("/api/ci/triage", json={"run_url": "not-a-url"}).status_code == 400

    def _gh_fail(_url: str) -> dict:
        raise GitHubError("GitHub rate limited")

    monkeypatch.setattr(ci_routes, "fetch_failed_run", _gh_fail)
    assert client.post(
        "/api/ci/triage",
        json={"run_url": "https://github.com/example/repo/actions/runs/999"},
    ).status_code == 502

    cached_case = next(
        c for c in ci_routes.load_demo_cases()
        if c["id"] == "fastapi-fastapi-40113062409"
    )
    monkeypatch.setattr(
        ci_routes,
        "fetch_failed_run",
        lambda _url: {
            **cached_case,
            "url": "https://github.com/fastapi/fastapi/actions/runs/40113062409",
            "workflow": "Test",
            "branch": "master",
        },
    )
    r_triage = client.post(
        "/api/ci/triage",
        json={"run_url": "https://github.com/fastapi/fastapi/actions/runs/40113062409"},
    )
    assert r_triage.status_code == 200
    triaged = Run.model_validate(r_triage.json())
    assert triaged.source == "ci"
    assert triaged.subject.run_url == "https://github.com/fastapi/fastapi/actions/runs/40113062409"
    assert client.get(f"/api/runs/{triaged.id}").status_code == 200

    # S11: /api/legacy/* routes are removed
    paths = set(app.openapi()["paths"])
    assert not any(p.startswith("/api/legacy") for p in paths)


def test_cli_commands_persist_canonical_runs_for_ui_inbox(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src import cli
    from src.api import ci_routes
    from src.ci import github as ci_github
    from src.eval.mutant_server import MutantServer, find_mutant
    from tests.test_trace_and_verify import CHECKBOX_NEW, CHECKBOX_OLD, PATCHED, SPEC, make_trace

    monkeypatch.setenv("TRIAGECORE_DB_PATH", str(tmp_path / "cli_runs.sqlite3"))
    monkeypatch.setenv("TRIAGECORE_LLM_MODE", "replay")

    # 1. QA CLI -> canonical Run(source="qa", trigger="cli")
    flow_file = Path("tests/flows/todomvc.yaml")
    with MutantServer(0, find_mutant("add_first", "rename", flow_file=flow_file)) as srv:
        rc_qa = cli.main(["qa", str(flow_file), "--url", f"{srv.base_url}/todomvc-react/index.html"])
    assert rc_qa == 1  # passed_with_suggestions (suggested selector heal)

    # 2. CI CLI -> canonical Run(source="ci", trigger="cli")
    cached_case = next(
        c for c in ci_routes.load_demo_cases()
        if c["id"] == "fastapi-fastapi-40113062409"
    )
    monkeypatch.setattr(
        ci_github,
        "fetch_failed_run",
        lambda _url: {
            **cached_case,
            "url": "https://github.com/fastapi/fastapi/actions/runs/40113062409",
            "workflow": "Test",
            "branch": "master",
        },
    )
    rc_ci = cli.main(["ci", "https://github.com/fastapi/fastapi/actions/runs/40113062409"])
    assert rc_ci == 2  # escalate

    # 3. Verify CLI -> canonical Run(source="fix_gate", trigger="cli")
    old_spec = tmp_path / "app.spec.ts"
    new_spec = tmp_path / "app.patched.spec.ts"
    old_spec.write_text(SPEC, encoding="utf-8")
    new_spec.write_text(PATCHED, encoding="utf-8")
    p_trace = make_trace(tmp_path / "p.zip", CHECKBOX_NEW)
    b_trace = make_trace(tmp_path / "b.zip", CHECKBOX_OLD)
    rc_verify = cli.main([
        "verify",
        "--spec", str(old_spec),
        "--patched", str(new_spec),
        "--url", "http://unused",
        "--patched-trace", str(p_trace),
        "--baseline-trace", str(b_trace),
        "--tier", "medium",
    ])
    assert rc_verify == 0  # accept

    client = TestClient(app)
    inbox = [Run.model_validate(r) for r in client.get("/api/runs", params={"limit": 10}).json()]
    assert {r.source for r in inbox} == {"qa", "ci", "fix_gate"}
    assert all(r.trigger == "cli" for r in inbox)
    for r in inbox:
        if r.alert is not None:
            assert client.get(f"/api/alerts/{r.alert.id}").status_code == 200
