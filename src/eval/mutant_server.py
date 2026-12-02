"""Static server for the healer masking benchmark that applies one mutant server-side.

The QA benchmark injects mutants with Playwright (`page.evaluate`, `page.route`). A third-party
healer runs its own Playwright, so here the mutation lives in the served app instead, outside the
healer's workspace: the healer sees only an app whose markup or behaviour changed, as after a real
refactor or a real bug.

- HTML pages get the shared installer (`src/eval/mutant_install.js`), run on the `load` event, so
  the mutation is active before any test step interacts with the page.
- Any path containing `/api/` answers 500 (the first-party save the regression mutants call).
- `/collect` answers 404. The installer sends tracking pixels to `http://localhost:<port>`, while
  the app is served from `http://127.0.0.1:<port>`, so those requests are on another origin, as a
  third-party analytics call would be.

Differences from the QA benchmark, by design: the mutation is active from page load, so a rename
breaks every step that uses the class (as a real refactor does), and delay operators are not
meaningful (the delay expires before the step; Playwright's auto-wait also hides it).

    python -m src.eval.mutant_server --port 8765                                  # clean apps
    python -m src.eval.mutant_server --port 8765 --step add_first --op rename_throw
"""

from __future__ import annotations

import argparse
import json
import threading
from dataclasses import dataclass
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from src.agents.flows import FlowStep, load_flow
from src.eval.mutants import OPERATORS_BY_ID, Operator, install_js_source

REPO_ROOT = Path(__file__).resolve().parents[2]
APPS_ROOT = REPO_ROOT / "tests" / "apps"
FLOW_FILE = REPO_ROOT / "tests" / "flows" / "todomvc.yaml"


@dataclass(frozen=True)
class ActiveMutant:
    step: FlowStep
    op: Operator

    def install_args(self, third_party: str) -> dict:
        if self.step.mutation is None:
            raise ValueError(f"step {self.step.spec.id} has no mutation hook")
        return {
            "cls": self.step.mutation.css_class,
            "renamed": self.step.mutation.renamed,
            "rename": self.op.rename,
            "block": self.op.block,
            "effects": list(self.op.effects),
            "delayMs": self.op.delay_ms,
            "isFill": self.step.spec.action == "fill",
            "thirdParty": third_party,
        }


def injection_script(mutant: ActiveMutant, port: int) -> str:
    args = json.dumps(mutant.install_args(f"http://localhost:{port}"))
    return (
        "<script>(function () {\n"
        f"const install = {install_js_source()};\n"
        f"const go = () => install({args});\n"
        "if (document.readyState === 'complete') go(); else window.addEventListener('load', go);\n"
        "})();</script>"
    )


def inject(html: str, script: str) -> str:
    lower = html.lower()
    at = lower.rfind("</body>")
    if at == -1:
        at = lower.rfind("</html>")
    return html + script if at == -1 else html[:at] + script + html[at:]


class MutantHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, mutant: ActiveMutant | None, port: int, **kwargs) -> None:
        self.mutant, self.port = mutant, port
        super().__init__(*args, **kwargs)

    def log_message(self, format: str, *args) -> None:  # noqa: A002 - quiet server
        return

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _plain(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _special(self) -> bool:
        path = self.path.split("?", 1)[0]
        if "/api/" in path:
            self._plain(500, b'{"error": "internal"}', "application/json")
            return True
        if path.startswith("/collect"):
            self._plain(404, b"not found", "text/plain")
            return True
        return False

    def do_GET(self) -> None:  # noqa: N802 - http.server naming
        if self._special():
            return
        path = Path(self.translate_path(self.path))
        if self.mutant is not None and path.is_file() and path.suffix.lower() in {".html", ".htm"}:
            html = path.read_text(encoding="utf-8", errors="replace")
            body = inject(html, injection_script(self.mutant, self.port)).encode("utf-8")
            self._plain(200, body, "text/html; charset=utf-8")
            return
        super().do_GET()

    def do_POST(self) -> None:  # noqa: N802
        if not self._special():
            self._plain(404, b"not found", "text/plain")

    do_PUT = do_POST
    do_DELETE = do_POST


class MutantServer:
    """Serve `tests/apps/` on 127.0.0.1:<port> with at most one mutant active."""

    def __init__(self, port: int = 0, mutant: ActiveMutant | None = None, root: Path = APPS_ROOT) -> None:
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), SimpleHTTPRequestHandler)
        self.port = self.httpd.server_address[1]  # real port when 0 was asked; the injected URL needs it
        self.httpd.RequestHandlerClass = partial(MutantHandler, directory=str(root), mutant=mutant, port=self.port)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def __enter__(self) -> MutantServer:
        self.thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


def find_mutant(step_id: str, op_id: str, flow_file: Path = FLOW_FILE) -> ActiveMutant:
    flow = load_flow(flow_file)
    steps = {s.spec.id: s for s in flow.steps}
    if step_id not in steps:
        raise ValueError(f"unknown step {step_id!r}; known: {sorted(steps)}")
    if op_id not in OPERATORS_BY_ID:
        raise ValueError(f"unknown operator {op_id!r}; known: {sorted(OPERATORS_BY_ID)}")
    return ActiveMutant(steps[step_id], OPERATORS_BY_ID[op_id])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--step", help="step id whose mutation hook to use")
    parser.add_argument("--op", help="operator id")
    args = parser.parse_args(argv)
    if bool(args.step) != bool(args.op):
        parser.error("--step and --op go together")
    mutant = find_mutant(args.step, args.op) if args.step else None
    server = MutantServer(args.port, mutant)
    print(f"serving {APPS_ROOT} on {server.base_url} ({'clean' if mutant is None else f'{args.step}/{args.op}'})",
          flush=True)
    try:
        server.httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
