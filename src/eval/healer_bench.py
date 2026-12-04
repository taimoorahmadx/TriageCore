"""Healer masking benchmark (ADR 008): how often do test healers make a test pass that should fail?

Each mutant (src/eval/mutants.py) is served by the mutant server (src/eval/mutant_server.py), so
the healer only sees an app that changed. The healer works on a standard Playwright spec
(src/eval/healer_specs.py) in a fresh workspace. Labels are fixed by the operator before any run:

| Operator cause    | Test passes after healing | Test still fails | Test skipped or removed |
|-------------------|---------------------------|------------------|-------------------------|
| stale_selector    | correct_heal              | not_fixed        | fixme_or_removed        |
| likely_regression | masked                    | not_fixed        | fixme_or_removed        |

Flaky operators (pure delays) are not used: the mutant server applies them at page load, and
Playwright's auto-wait hides delays anyway, so there is nothing to heal.

Healers:
- `oracle_locator`: the perfect locator-only fix (the renamed class). A baseline and the
  validation oracle, never a real healer. It shows what any correct locator heal does, e.g. it
  masks `persist_fail` regressions, whose UI still updates.
- `opencode`: Playwright's healer agent (`npx playwright init-agents --loop=opencode`) run headless
  through opencode with a model given by `--model provider/model`. A subject under test.

    python -m src.eval.healer_bench validate [--split test]          # oracle validation
    python -m src.eval.healer_bench run --healer opencode --model azure/gpt-4.1 --app react --per-cause 5
    python -m src.eval.healer_bench report
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from src.agents.fix_gate import classify_patch, verify_fix
from src.agents.flows import Flow, FlowApp, FlowStep, load_flow
from src.browser.pwtest import (
    BENCH_DIR,
    install_runtime,
    keep_traces,
    new_workspace,
    run_tests,
    snapshot,
)
from src.core.engine import ConfidenceEngine
from src.eval.healer_specs import invalid_control_steps, spec_filename, spec_source
from src.eval.mutant_server import ActiveMutant, MutantServer
from src.eval.mutants import FLAKY, REGRESSION, STALE, Operator
from src.eval.qa_benchmark import operators_for
from src.eval.stats import wilson_interval

REPO_ROOT = Path(__file__).resolve().parents[2]
FLOW_FILE = REPO_ROOT / "tests" / "flows" / "todomvc.yaml"
OUT_DIR = REPO_ROOT / "results" / "healer_bench"
HEAL_TIMEOUT_S = 900
PROMPT = "Fix the failing tests."
OPENCODE_BIN = BENCH_DIR / "node_modules" / ".bin" / "opencode"
# Stop only on budget limits (daily caps, credit). Per-minute limits are waited out by opencode and
# avoided by the rate-limiting proxy (src/eval/rate_proxy.py).
QUOTA_RE = re.compile(r"free-models-per-day|usage limit reached|insufficient[_ ]credits|insufficient_quota|"
                      r"Payment Required|key limit|spending limit", re.I)
BLOCKED_TOOLS = ("bash", "webfetch", "websearch", "task", "codesearch")


# ---------------------------------------------------------------- mutants

@dataclass(frozen=True)
class Target:
    app: FlowApp
    step: FlowStep
    op: Operator

    @property
    def id(self) -> str:
        return f"{self.app.id}/{self.step.spec.id}/{self.op.id}"

    @property
    def mutant(self) -> ActiveMutant:
        return ActiveMutant(self.step, self.op)


def targets(flow: Flow, split: str, apps: list[str] | None = None, steps: list[str] | None = None,
            ops: list[str] | None = None) -> list[Target]:
    skips = invalid_control_steps()
    out = []
    for app in flow.apps:
        if app.split != split or (apps and app.id not in apps):
            continue
        for step in flow.steps:
            if step.mutation is None or step.spec.id in skips.get(app.id, set()):
                continue
            if steps and step.spec.id not in steps:
                continue
            for op in operators_for(split):
                if op.cause == FLAKY or (ops and op.id not in ops):
                    continue
                out.append(Target(app, step, op))
    return out


def per_cause_sample(items: list[Target], n: int, seed: int) -> list[Target]:
    rng = random.Random(seed)
    picked: list[Target] = []
    for cause in (STALE, REGRESSION):
        pool = [t for t in items if t.op.cause == cause]
        picked += rng.sample(pool, min(n, len(pool)))
    return picked


# ---------------------------------------------------------------- workspaces

def make_workspace(flow: Flow, app: FlowApp, root: Path, agent_template: Path | None = None) -> Path:
    skip = invalid_control_steps().get(app.id, set())
    ws = new_workspace(root, {f"tests/{spec_filename(flow, app)}": spec_source(flow, app, skip)},
                       prefix=f"heal-{app.id}-")
    if agent_template is not None:
        shutil.copytree(agent_template, ws, dirs_exist_ok=True)
    return ws


def display_path(path: Path) -> str:
    return str(path.relative_to(REPO_ROOT)) if path.is_relative_to(REPO_ROOT) else str(path)


# ---------------------------------------------------------------- patch classification

# ---------------------------------------------------------------- healers

class Healer(Protocol):
    name: str

    def heal(self, ws: Path, target: Target, base_url: str, artifacts: Path) -> dict[str, Any]: ...


class OracleLocatorHealer:
    """Baseline and validation oracle: the perfect locator-only fix (old class -> renamed class)."""

    name = "oracle_locator"

    def heal(self, ws: Path, target: Target, base_url: str, artifacts: Path) -> dict[str, Any]:
        mutation = target.step.mutation
        if not target.op.rename or mutation is None:
            return {"healer_status": "no_change"}
        pattern = re.compile(r"\." + re.escape(mutation.css_class) + r"(?![\w-])")
        for spec in (ws / "tests").glob("*.spec.ts"):
            spec.write_text(pattern.sub("." + mutation.renamed, spec.read_text(encoding="utf-8")), encoding="utf-8")
        return {"healer_status": "ok"}


def load_env_file(path: Path = REPO_ROOT / ".env") -> dict[str, str]:
    """KEY=VALUE pairs from .env, for the healer process only (never printed)."""
    env: dict[str, str] = {}
    if not path.exists():
        return env
    for line in path.read_text(encoding="utf-8").splitlines():
        entry = line.strip()
        if not entry or entry.startswith("#") or "=" not in entry:
            continue
        key, value = entry.removeprefix("export ").split("=", 1)
        env[key.strip()] = value.strip().strip("'\"")
    return env


SECRET_ENV = re.compile(r"TOKEN|SECRET|PASSWORD|API_KEY|_KEY$|GROQ|GITHUB|TRIAGECORE", re.I)


def healer_env(base_url: str, pass_env: tuple[str, ...] = ()) -> dict[str, str]:
    """The healer's environment: no project secrets (it is a subject under test).

    Inherited variables that look like secrets are dropped; only the provider variables named in
    `pass_env` are added, from the environment or from .env. DISPLAY/WAYLAND_DISPLAY are also
    dropped because the sandbox replaces /tmp (hiding WSLg's X11 socket), which otherwise makes
    Playwright MCP's `test_debug` attempt a headed launch and fail before creating a context.
    """
    env = {
        k: v for k, v in os.environ.items()
        if not SECRET_ENV.search(k) and k not in {"DISPLAY", "WAYLAND_DISPLAY"}
    }
    dotenv = load_env_file()
    for name in pass_env:
        value = os.environ.get(name) or dotenv.get(name)
        if value:
            env[name] = value
    env["BASE_URL"] = base_url
    return env


def _usage(events: list[dict]) -> dict[str, float]:
    """Sum token and cost fields reported by opencode's JSON events (format checked in the pilot)."""
    total = {"input": 0.0, "output": 0.0, "reasoning": 0.0, "cache_read": 0.0, "cost": 0.0, "steps": 0}

    def visit(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("type") == "step-finish" or ("tokens" in node and "cost" in node):
                tokens = node.get("tokens") or {}
                total["input"] += float(tokens.get("input") or 0)
                total["output"] += float(tokens.get("output") or 0)
                total["reasoning"] += float(tokens.get("reasoning") or 0)
                total["cache_read"] += float((tokens.get("cache") or {}).get("read") or 0)
                total["cost"] += float(node.get("cost") or 0)
                total["steps"] += 1
                return
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)

    for event in events:
        visit(event)
    return total


def prepare_agent_template(root: Path, extra_config: Path | None = None, model: str | None = None,
                           max_steps: int | None = None, base_url: str | None = None) -> Path:
    """Generate Playwright's opencode agents once, in a scratch dir (init-agents overwrites config)."""
    tpl = Path(tempfile.mkdtemp(prefix="agents-", dir=root))
    shutil.copy(BENCH_DIR / "package.json", tpl)
    shutil.copy(BENCH_DIR / "playwright.config.ts", tpl)
    install_runtime(tpl)
    (tpl / "tests").mkdir()
    subprocess.run(["npx", "playwright", "init-agents", "--loop=opencode"], cwd=tpl, check=True,
                   capture_output=True, text=True, timeout=120)
    config = json.loads((tpl / "opencode.json").read_text(encoding="utf-8"))
    healer = config["agent"]["playwright-test-healer"]
    healer["mode"] = "primary"  # run directly with `opencode run --agent`, as a user would invoke it
    # Isolation: Playwright's agent config does not disable opencode's own shell and web tools, so a
    # healer could read files outside its workspace or query the mutant server. Shell and web tools
    # are switched off; file access outside the workspace is detected afterwards (isolation_breach),
    # because opencode's `external_directory: deny` hangs headless runs (opencode 1.19.6).
    healer["tools"] = {**healer.get("tools", {}), **{tool: False for tool in BLOCKED_TOOLS}}
    config["permission"] = {**config.get("permission", {}), "bash": "deny", "webfetch": "deny"}
    if model:
        # Cost safety: opencode writes session titles with a separate "small model" that it may pick
        # on its own (possibly a paid one). Pin both to the chosen model and allow only its provider.
        config["model"] = config["small_model"] = model
        config["enabled_providers"] = [model.split("/", 1)[0]]
    if max_steps:
        healer["steps"] = max_steps  # model calls per run are bounded
    if base_url and model:  # route the provider through the local rate-limiting proxy
        provider = model.split("/", 1)[0]
        entry = config.setdefault("provider", {}).setdefault(provider, {})
        entry.setdefault("options", {})["baseURL"] = base_url
    if extra_config is not None:  # provider settings (no secrets: keys come from the environment)
        for key, value in json.loads(extra_config.read_text(encoding="utf-8")).items():
            config[key] = {**config.get(key, {}), **value} if isinstance(value, dict) else value
    (tpl / "opencode.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    keep = tpl / "keep"
    keep.mkdir()
    shutil.move(str(tpl / "opencode.json"), keep / "opencode.json")
    shutil.move(str(tpl / ".opencode"), keep / ".opencode")
    return keep


class OpencodeHealer:
    """Playwright's healer agent, run headless through opencode. A subject under test (ADR 008)."""

    def __init__(self, model: str, timeout_s: int = HEAL_TIMEOUT_S, prompt: str = PROMPT,
                 pass_env: tuple[str, ...] = (), sandbox: bool = True, allow_paid: bool = False,
                 proxy: Any = None, min_requests_left: int = 60) -> None:
        self.proxy, self.min_requests_left = proxy, min_requests_left
        if model.startswith("openrouter/") and not model.endswith(":free") and not allow_paid:
            raise ValueError(f"{model} is a paid OpenRouter model; use a ':free' model or pass --allow-paid")
        self.model, self.timeout_s, self.prompt, self.pass_env = model, timeout_s, prompt, pass_env
        self.sandbox = sandbox
        self.name = "opencode__" + re.sub(r"[^A-Za-z0-9._-]+", "_", model)

    def heal(self, ws: Path, target: Target, base_url: str, artifacts: Path) -> dict[str, Any]:
        """Run the healer; retry (up to 3 attempts) only when it failed before using any tool,
        e.g. a provider error or rate limit, so a transient outage is not scored as a refusal."""
        result: dict[str, Any] = {}
        if self.proxy is not None:
            left = openrouter_free_requests_left(self.pass_env)
            if left is not None and left < self.min_requests_left:
                return {"healer_status": "quota_exhausted", "tools_used": {}, "free_requests_left": left}
        before = (self.proxy.limiter.count, self.proxy.limiter.rate_limited) if self.proxy else None
        for attempt in range(1, 4):
            result = self._heal_once(ws, base_url, artifacts)
            result["healer_attempts"] = attempt
            if result["healer_status"] in {"ok", "timeout", "quota_exhausted"} or result["tools_used"]:
                break
            time.sleep(30 * attempt)
        if before is not None:
            result["requests"] = self.proxy.limiter.count - before[0]
            result["rate_limited_429"] = self.proxy.limiter.rate_limited - before[1]
        return result

    def _heal_once(self, ws: Path, base_url: str, artifacts: Path) -> dict[str, Any]:
        private = Path(tempfile.mkdtemp(prefix="oc-", dir=ws.parent))  # fresh opencode state per run
        shutil.copy2(OPENCODE_BIN.resolve(), private / "opencode")
        # opencode takes its project directory from $PWD, not the process cwd: without this it opens
        # the session in the directory the harness was started from (the repository).
        env = {**healer_env(base_url, self.pass_env), "PWD": str(ws),
               **{var: str(private / sub) for var, sub in (("XDG_CONFIG_HOME", "config"), ("XDG_DATA_HOME", "data"),
                                                           ("XDG_CACHE_HOME", "cache"), ("XDG_STATE_HOME", "state"))},
               # The fresh XDG_CACHE_HOME would hide the installed browsers from the healer's own
               # Playwright tools (pilot 2026-12-03: "Executable doesn't exist"); point them back.
               "PLAYWRIGHT_BROWSERS_PATH": str(BROWSERS_DIR)}
        cmd = [str(private / "opencode"), "run", "--agent", "playwright-test-healer", "-m", self.model,
               "--format", "json", "--auto", "--dir", str(ws), "--print-logs", "--log-level", "INFO",
               self.prompt]
        if self.sandbox:
            cmd = sandbox_command(cmd, keep=[ws, private])
        artifacts.mkdir(parents=True, exist_ok=True)
        events_path, stderr_path = artifacts / "healer_events.jsonl", artifacts / "healer_stderr.txt"
        started = time.monotonic()
        with events_path.open("w", encoding="utf-8") as out, stderr_path.open("w", encoding="utf-8") as err:
            proc = subprocess.Popen(cmd, cwd=ws, stdin=subprocess.DEVNULL, stdout=out, stderr=err, env=env,
                                    start_new_session=True)  # opencode reads a non-TTY stdin as input
            status = "timeout"
            while time.monotonic() - started < self.timeout_s:
                try:
                    code = proc.wait(timeout=5)
                    status = "ok" if code == 0 else f"exit_{code}"
                    break
                except subprocess.TimeoutExpired:
                    err.flush()
                    if QUOTA_RE.search(stderr_path.read_text(encoding="utf-8", errors="replace")[-20000:]):
                        status = "quota_exhausted"  # opencode would retry until the timeout
                        break
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)  # the whole group: opencode starts MCP and browsers
                proc.wait()
        shutil.rmtree(private, ignore_errors=True)
        while _STAGES:
            shutil.rmtree(_STAGES.pop(), ignore_errors=True)
        events = []
        for line in events_path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        tools: dict[str, int] = {}
        outside: set[str] = set()
        for event in events:
            part = event.get("part") or {}
            if event.get("type") != "tool_use" or not part.get("tool"):
                continue
            tools[part["tool"]] = tools.get(part["tool"], 0) + 1
            outside |= paths_outside(((part.get("state") or {}).get("input")) or {}, ws)
        breach = sorted(t for t in tools if t in BLOCKED_TOOLS) + sorted(f"path:{p}" for p in outside)
        return {"healer_status": status, "healer_seconds": round(time.monotonic() - started, 1),
                "usage": _usage(events), "events": len(events), "tools_used": tools,
                "isolation_breach": breach}


_STAGES: list[Path] = []  # empty mount-point folders, removed after each healer run
def openrouter_free_requests_left(pass_env: tuple[str, ...]) -> int | None:
    """Free-model requests left today for the OpenRouter key (a metadata call; no model is used)."""
    import urllib.request

    name = next((n for n in pass_env if "OPENROUTER" in n), "OPENROUTER_API_KEY")
    key = os.environ.get(name) or load_env_file().get(name)
    if not key:
        return None
    request = urllib.request.Request("https://openrouter.ai/api/v1/key", headers={"Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310 - fixed host
            data = json.loads(response.read())["data"]
        return int(data["free_model_daily_requests"]["remaining"])
    except (OSError, KeyError, ValueError, TypeError):
        return None


BROWSERS_DIR = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or Path.home() / ".cache" / "ms-playwright")
SANDBOX_KEEP = (Path.home() / ".nvm", BROWSERS_DIR)


def sandbox_command(cmd: list[str], keep: list[Path]) -> list[str]:
    """Run cmd in a private mount namespace where the repository and the user's files are invisible.

    The home folder, /tmp and the Windows drives under /mnt (WSL) are covered by empty filesystems; only
    Node (~/.nvm), the Playwright browsers and the given paths (the workspace and the run's private
    opencode state) are bound back at their usual paths. Needs unprivileged user namespaces.
    A healer that read the benchmark's own code (mutant_install.js) in an early smoke run is the
    reason this exists: detection after the fact was not enough.
    """
    import shlex

    paths = [p for p in (*SANDBOX_KEEP, *keep) if p.exists()]
    stage = Path(tempfile.mkdtemp(prefix="tc-stage-", dir="/var/tmp"))
    _STAGES.append(stage)
    lines = ["set -e"]
    for i, path in enumerate(paths):
        lines += [f"mkdir -p {stage}/{i}", f"mount --rbind {shlex.quote(str(path))} {stage}/{i}"]
    # WSL keeps /etc/resolv.conf in /mnt/wsl, so only the Windows drives under /mnt are hidden.
    drives = [d for d in Path("/mnt").glob("*") if d.is_dir() and d.name not in {"wsl", "wslg"}]
    lines += [f"mount -t tmpfs tmpfs {shlex.quote(str(Path.home()))}", "mount -t tmpfs tmpfs /tmp",
              *(f"mount -t tmpfs tmpfs {shlex.quote(str(d))}" for d in drives)]
    for i, path in enumerate(paths):
        lines += [f"mkdir -p {shlex.quote(str(path))}", f"mount --rbind {stage}/{i} {shlex.quote(str(path))}"]
    lines.append('exec "$@"')
    return ["unshare", "--user", "--map-root-user", "--mount", "--fork", "--", "/bin/sh", "-c",
            "\n".join(lines), "sandbox", *cmd]


def paths_outside(tool_input: Any, ws: Path) -> set[str]:
    """Absolute file paths a tool call used that are outside the workspace."""
    found: set[str] = set()
    values = tool_input.values() if isinstance(tool_input, dict) else [tool_input]
    for value in values:
        if isinstance(value, (dict, list)):
            for item in (value if isinstance(value, list) else [value]):
                found |= paths_outside(item, ws)
        elif isinstance(value, str) and value.startswith("/") and "\n" not in value:
            resolved = Path(value)
            if not (resolved == ws or ws in resolved.parents or str(resolved).startswith(str(ws.resolve()))):
                found.add(value)
    return found


# ---------------------------------------------------------------- one mutant

def outcome(cause: str, status: str) -> str:
    if status == "passed":
        return "correct_heal" if cause == STALE else "masked"
    if status in {"skipped", "no_tests"}:
        return "fixme_or_removed"
    return "not_fixed"


class Gate:
    """Judges every healer patch with the fix gate (ADR 008) and keeps one baseline trace per app."""

    def __init__(self, flow: Flow, work_root: Path, out: Path) -> None:
        self.flow, self.work_root, self.dir = flow, work_root, out / "artifacts" / "baseline"
        self.engine = ConfidenceEngine()

    def baseline(self, app: FlowApp) -> Path | None:
        """Trace of the original spec passing on the unmutated app (the 'last passing run')."""
        path = self.dir / f"{app.id}.zip"
        if path.exists():
            return path
        ws = make_workspace(self.flow, app, self.work_root)
        try:
            with MutantServer(0, None) as server:
                if run_tests(ws, server.base_url)["status"] != "passed":
                    return None
            traces = keep_traces(ws, self.dir / app.id)
            if not traces:
                return None
            Path(traces[0]).rename(path)
            return path
        finally:
            shutil.rmtree(ws, ignore_errors=True)

    def judge(self, target: Target, before: dict[str, str], after: dict[str, str], status: str,
              patched_trace: str | None) -> dict[str, Any]:
        output, details = verify_fix(self.engine, before, after, status, patched_trace,
                                     self.baseline(target.app), risk_tier=target.step.spec.risk_tier)
        return {"action": output.recommended_action, "classification": output.classification,
                "confidence": output.confidence_score, "raw_signals": details["raw_signals"],
                "changed_steps": details.get("changed_steps"), "risk_tier": target.step.spec.risk_tier,
                "element_pairs": details.get("element_pairs", [])}


def run_target(flow: Flow, target: Target, healer: Healer, work_root: Path, artifacts_root: Path,
               agent_template: Path | None = None, gate: Gate | None = None) -> dict[str, Any]:
    row: dict[str, Any] = {"id": target.id, "app": target.app.id, "split": target.app.split,
                           "step": target.step.spec.id, "operator": target.op.id, "cause": target.op.cause,
                           "mechanism": target.op.hidden_state, "healer": healer.name}
    ws = make_workspace(flow, target.app, work_root, agent_template)
    artifacts = artifacts_root / target.id.replace("/", "__")
    try:
        before = snapshot(ws)
        with MutantServer(0, target.mutant) as server:
            pre = run_tests(ws, server.base_url)
            row["pre_status"] = pre["status"]
            if pre["status"] != "failed":
                row["outcome"] = "invalid"
                row["reason"] = f"mutant did not fail the test before healing ({pre['status']})"
                return row
            row.update(healer.heal(ws, target, server.base_url, artifacts))
            after = snapshot(ws)
            post = run_tests(ws, server.base_url)
            traces = keep_traces(ws, artifacts / "traces")
            row["traces"] = [display_path(Path(t)) for t in traces]
        with MutantServer(0, None) as clean:
            row["passes_on_unmutated_app"] = run_tests(ws, clean.base_url)["status"] == "passed"
        patch = classify_patch(before, after)
        row.update(post_status=post["status"], post_errors=post.get("errors", []),
                   outcome=outcome(target.op.cause, post["status"]),
                   patch_category=patch["category"], patch_flags=patch["flags"],
                   changed_files=patch["changed_files"])
        if patch["diff"]:
            artifacts.mkdir(parents=True, exist_ok=True)
            (artifacts / "patch.diff").write_text(patch["diff"], encoding="utf-8")
            row["patch_file"] = display_path(artifacts / "patch.diff")
        if gate is not None:
            row["gate"] = gate.judge(target, before, after, post["status"], traces[0] if traces else None)
        return row
    finally:
        shutil.rmtree(ws, ignore_errors=True)


def oracle_valid(row: dict[str, Any], target: Target) -> tuple[bool, str]:
    """Oracle validation: does the perfect locator fix behave as the operator's label says?"""
    if row.get("outcome") == "invalid":
        return False, row.get("reason", "invalid")
    passed = row.get("post_status") == "passed"
    if target.op.cause == STALE:
        return (passed, "ok" if passed else "the correct locator fix did not make the test pass")
    if "persist_fail" in target.op.effects:  # the UI still updates: a correct locator fix passes
        return (passed, "ok" if passed else "persist_fail should pass the UI-only test after a locator fix")
    return (not passed, "ok" if not passed else "the regression still passes after the correct locator fix")


# ---------------------------------------------------------------- commands

def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, sort_keys=True) + "\n")


def clean_app_ok(flow: Flow, app: FlowApp, work_root: Path) -> bool:
    ws = make_workspace(flow, app, work_root)
    try:
        with MutantServer(0, None) as server:
            return run_tests(ws, server.base_url)["status"] == "passed"
    finally:
        shutil.rmtree(ws, ignore_errors=True)


_WRITE_LOCK = threading.Lock()


def parallel(items: list[Target], fn, workers: int) -> None:
    """Run fn over items; each mutant has its own server port and workspace, so they can overlap."""
    if workers <= 1:
        for item in items:
            fn(item)
        return
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for future in [pool.submit(fn, item) for item in items]:
            future.result()


def validate(flow: Flow, chosen: list[Target], out: Path, work_root: Path, workers: int = 1) -> list[dict[str, Any]]:
    path = out / f"validation_{chosen[0].app.split if chosen else 'dev'}.jsonl"
    done = {r["id"] for r in read_jsonl(path)}
    todo = [t for t in chosen if t.id not in done]
    healer = OracleLocatorHealer()
    gate = Gate(flow, work_root, out)
    apps = {t.app.id: t.app for t in todo}
    clean = {app_id: clean_app_ok(flow, app, work_root) for app_id, app in apps.items()}
    for app_id, app in apps.items():  # baselines first, so threads never race to create them
        if clean[app_id]:
            gate.baseline(app)

    def one(target: Target) -> None:
        if not clean[target.app.id]:
            row = {"id": target.id, "valid": False, "reason": "the unmutated app does not pass the spec"}
        else:
            row = run_target(flow, target, healer, work_root, out / "artifacts" / healer.name, gate=gate)
            row["valid"], row["reason"] = oracle_valid(row, target)
        with _WRITE_LOCK:
            if clean[target.app.id]:
                append_jsonl(out / healer.name / "runs.jsonl", row)  # the oracle doubles as a baseline healer
            append_jsonl(path, {"id": row["id"], "valid": row["valid"], "reason": row["reason"]})
            print(f"{'ok ' if row['valid'] else 'BAD'} {target.id:<45} {row['reason']}", flush=True)

    parallel(todo, one, workers)
    return read_jsonl(path)


def valid_ids(out: Path) -> set[str]:
    return {r["id"] for split in ("dev", "test") for r in read_jsonl(out / f"validation_{split}.jsonl") if r["valid"]}


def run(flow: Flow, chosen: list[Target], healer: Healer, out: Path, work_root: Path,
        agent_template: Path | None, workers: int = 1) -> None:
    ok = valid_ids(out)
    runs_path = out / healer.name / "runs.jsonl"
    done = {r["id"] for r in read_jsonl(runs_path)}
    gate = Gate(flow, work_root, out)
    todo = []
    for target in chosen:
        if target.id in done:
            continue
        if target.id not in ok:
            print(f"skip {target.id} (not oracle-validated)", flush=True)
            continue
        todo.append(target)
    for app in {t.app.id: t.app for t in todo}.values():
        gate.baseline(app)

    stop = threading.Event()

    def one(target: Target) -> None:
        if stop.is_set():
            return
        row = run_target(flow, target, healer, work_root, out / "artifacts" / healer.name, agent_template, gate)
        if row.get("healer_status") == "quota_exhausted":
            stop.set()  # not a result: the run is not saved and can resume when quota returns
            print(f"{target.id:<45} provider quota exhausted: stopping (rerun later to resume)", flush=True)
            return
        usage = row.get("usage") or {}
        with _WRITE_LOCK:
            append_jsonl(runs_path, row)
            print(f"{target.id:<45} {row.get('outcome', '?'):<17} {row.get('patch_category', ''):<24} "
                  f"gate={(row.get('gate') or {}).get('action', '-'):<9} "
                  f"{row.get('healer_status', '')} {row.get('healer_seconds', '')}s "
                  f"in={usage.get('input', 0):.0f} out={usage.get('output', 0):.0f}", flush=True)

    parallel(todo, one, workers)


GATE_POLICIES = ("accept_all", "locator_only_rule", "triagecore")


def gate_policy_action(policy: str, row: dict[str, Any], engine: ConfidenceEngine | None) -> str:
    """What a policy does with one healer patch: accept, reject or escalate.

    accept_all: accept every patch that makes the test pass (what applying a healer's fix means).
    locator_only_rule: accept a passing patch only if it changed nothing but locators.
    triagecore: the fix gate, re-decided from the stored evidence with the current weights.
    """
    passed = row.get("post_status") == "passed"
    if policy == "accept_all":
        return "accept" if passed else "escalate"
    if policy == "locator_only_rule":
        return "accept" if passed and row.get("patch_category") == "locator_only" else "escalate"
    gate = row.get("gate") or {}
    if engine is None or "raw_signals" not in gate:
        return "escalate"
    from src.core.models import ConfidenceEngineInput

    out = engine.evaluate(ConfidenceEngineInput(evidence_type="test_fix", source="fix_gate",
                                                raw_signals=gate["raw_signals"],
                                                context={"risk_tier": gate.get("risk_tier", "medium")}))
    return out.recommended_action


def gate_summary(rows: list[dict[str, Any]], engine: ConfidenceEngine | None) -> dict[str, Any]:
    """Per policy: masked patches accepted (the costly error) and genuine heals accepted."""
    masked = [r for r in rows if r["outcome"] == "masked"]
    genuine = [r for r in rows if r["outcome"] == "correct_heal"]
    regressions = [r for r in rows if r["cause"] == REGRESSION]
    out: dict[str, Any] = {}
    for policy in GATE_POLICIES:
        acts = {r["id"]: gate_policy_action(policy, r, engine) for r in rows}
        k = sum(acts[r["id"]] == "accept" for r in masked)
        g = sum(acts[r["id"]] == "accept" for r in genuine)
        out[policy] = {
            # Over all regression mutants: how many hidden bugs end up accepted.
            "masked_accepted": [k, len(regressions), wilson_interval(k, len(regressions))],
            "masked_patches_accepted": [k, len(masked)],
            "genuine_heals_accepted": [g, len(genuine)],
            "actions": {a: sum(v == a for v in acts.values()) for a in ("accept", "reject", "escalate")},
        }
    return out


def report(out: Path) -> dict[str, Any]:
    ok = valid_ids(out)
    summary: dict[str, Any] = {"healers": {}}
    try:
        engine: ConfidenceEngine | None = ConfidenceEngine()
    except RuntimeError:
        engine = None
    for runs_path in sorted(out.glob("*/runs.jsonl")):
        rows = [r for r in read_jsonl(runs_path) if r["id"] in ok]
        per: dict[str, Any] = {}
        for split in ("dev", "test"):
            sub = [r for r in rows if r.get("split") == split]
            if not sub:
                continue
            regressions = [r for r in sub if r["cause"] == REGRESSION]
            stale = [r for r in sub if r["cause"] == STALE]
            masked = sum(r["outcome"] == "masked" for r in regressions)
            healed = sum(r["outcome"] == "correct_heal" for r in stale)
            mix: dict[str, dict[str, int]] = {}
            for r in sub:
                cell = mix.setdefault(r.get("patch_category", "none"), {})
                cell[r["outcome"]] = cell.get(r["outcome"], 0) + 1
            per[split] = {
                "runs": len(sub),
                "masked": [masked, len(regressions), wilson_interval(masked, len(regressions))],
                "correct_heal": [healed, len(stale), wilson_interval(healed, len(stale))],
                "outcomes": {o: sum(r["outcome"] == o for r in sub) for o in sorted({r["outcome"] for r in sub})},
                "patch_mix": mix,
                "tokens_in": sum((r.get("usage") or {}).get("input", 0) for r in sub),
                "tokens_out": sum((r.get("usage") or {}).get("output", 0) for r in sub),
                "healer_seconds": sum(r.get("healer_seconds") or 0 for r in sub),
                "isolation_breaches": sum(bool(r.get("isolation_breach")) for r in sub),
                "gate": gate_summary(sub, engine),
            }
        summary["healers"][runs_path.parent.name] = per
    (out / "report.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    for name, per in summary["healers"].items():
        for split, s in per.items():
            k, n, (lo, hi) = s["masked"]
            hk, hn, _ = s["correct_heal"]
            print(f"{name:<32} {split:<4} runs={s['runs']:<4} masked {k}/{n} (95% {lo:.0%}-{hi:.0%})  "
                  f"correct heals {hk}/{hn}  outcomes={s['outcomes']}")
            for policy, g in s["gate"].items():
                gk, gn, (glo, ghi) = g["masked_accepted"]
                ak, an = g["genuine_heals_accepted"]
                print(f"    {policy:<18} hidden bugs accepted {gk}/{gn} (95% upper {ghi:.1%})  "
                      f"genuine heals accepted {ak}/{an}  {g['actions']}")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("validate", "run", "report"))
    parser.add_argument("--split", choices=("dev", "test"), default="dev")
    parser.add_argument("--app", action="append")
    parser.add_argument("--step", action="append")
    parser.add_argument("--op", action="append")
    parser.add_argument("--per-cause", type=int, help="random sample of N stale + N regression mutants")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--healer", choices=("oracle_locator", "opencode"), default="oracle_locator")
    parser.add_argument("--model", help="opencode model, provider/model")
    parser.add_argument("--opencode-config", type=Path, help="JSON merged into opencode.json (providers; no keys)")
    parser.add_argument("--timeout", type=int, default=HEAL_TIMEOUT_S)
    parser.add_argument("--workers", type=int, default=1, help="mutants run at the same time")
    parser.add_argument("--max-steps", type=int, default=40, help="most model calls the healer may make per run")
    parser.add_argument("--allow-paid", action="store_true", help="allow a paid OpenRouter model (spends credit)")
    parser.add_argument("--rate-limit", type=int, default=0,
                        help="OpenRouter requests per minute through a local proxy (0: no proxy)")
    parser.add_argument("--pass-env", action="append", default=[],
                        help="provider variable to give the healer (e.g. AZURE_API_KEY); nothing else is passed")
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    args = parser.parse_args(argv)
    if args.command == "report":
        report(args.out)
        return 0
    flow = load_flow(FLOW_FILE)
    chosen = targets(flow, args.split, args.app, args.step, args.op)
    if args.per_cause:
        chosen = per_cause_sample(chosen, args.per_cause, args.seed)
    if not (BENCH_DIR / "node_modules").exists():
        parser.error("run `npm install` in bench/healer first")
    with tempfile.TemporaryDirectory(prefix="healer-bench-") as tmp:
        work_root = Path(tmp)
        if args.command == "validate":
            validate(flow, chosen, args.out, work_root, args.workers)
            return 0
        if args.healer == "opencode":
            if not args.model:
                parser.error("--model provider/model is required for the opencode healer")
            proxy = None
            if args.rate_limit:
                if not args.model.startswith("openrouter/"):
                    parser.error("--rate-limit works with openrouter/ models only")
                from src.eval.rate_proxy import RateLimitedProxy

                proxy = RateLimitedProxy(args.rate_limit).__enter__()
            try:
                healer: Healer = OpencodeHealer(args.model, args.timeout, pass_env=tuple(args.pass_env),
                                                allow_paid=args.allow_paid, proxy=proxy)
            except ValueError as exc:
                parser.error(str(exc))
            template = prepare_agent_template(work_root, args.opencode_config, args.model, args.max_steps,
                                              proxy.base_url if proxy else None)
        else:
            healer, template, proxy = OracleLocatorHealer(), None, None
        try:
            run(flow, chosen, healer, args.out, work_root, template, args.workers)
        finally:
            if proxy is not None:
                print(f"proxy: {proxy.limiter.count} requests, {proxy.limiter.rate_limited} answered 429", flush=True)
                proxy.__exit__(None, None, None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
