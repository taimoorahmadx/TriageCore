// Serves the responses saved from real runs in src/mocks (task S5) under the same paths as the API.
// Only used with VITE_API_MODE=mock, e.g. to work on the UI without the backend running.
import { ApiError } from "@/api/errors";
import type { Alert, CiCase, Health, HealerRun, Mutant, Policy, Run } from "@/api/types";
import alerts from "@/mocks/alerts.json";
import benchmarkCi from "@/mocks/benchmark_ci.json";
import benchmarkQa from "@/mocks/benchmark_qa.json";
import benchmarkVerify from "@/mocks/benchmark_verify.json";
import ciCases from "@/mocks/ci_cases.json";
import healerRuns from "@/mocks/healer_runs_react.json";
import health from "@/mocks/health.json";
import mutants from "@/mocks/mutants_react.json";
import policy from "@/mocks/policy.json";
import runCiAction from "@/mocks/run_ci_action.json";
import runCiEscalate from "@/mocks/run_ci_escalate.json";
import runQaEscalate from "@/mocks/run_qa_escalate.json";
import runQaHeal from "@/mocks/run_qa_heal.json";
import runVerifyAccept from "@/mocks/run_verify_accept.json";
import runVerifyReject from "@/mocks/run_verify_reject.json";
import runsInbox from "@/mocks/runs_inbox.json";

// JSON imports widen string unions to string; the files were produced by the API's own schemas.
const RUNS = [runVerifyAccept, runVerifyReject, runCiEscalate, runCiAction, runQaEscalate, runQaHeal]
  .map((r) => r as unknown as Run);
const INBOX = runsInbox as unknown as Run[];
const MUTANTS = mutants as unknown as Mutant[];
const HEALER_RUNS = healerRuns as unknown as HealerRun[];
const ALERTS = alerts as unknown as Alert[];

const BENCHMARKS: Record<string, unknown> = {
  qa: benchmarkQa,
  ci: benchmarkCi,
  verify: benchmarkVerify,
};

const LATENCY_MS = 250;
const RUN_LATENCY_MS = 1500;

function notFound(path: string): never {
  throw new ApiError(404, `no saved response for ${path}`);
}

function get(path: string): unknown {
  const url = new URL(path, "http://mock");
  const p = url.pathname;
  const q = url.searchParams;

  if (p === "/health") return health as Health;
  if (p === "/api/runs") return INBOX.filter((r) => !q.get("source") || r.source === q.get("source"));
  const run = p.match(/^\/api\/runs\/([^/]+)$/);
  if (run) return RUNS.find((r) => r.id === run[1]) ?? notFound(p);
  if (p === "/api/qa/mutants") return MUTANTS.filter((m) => !q.get("app") || m.app === q.get("app"));
  if (p === "/api/healer/runs") {
    return HEALER_RUNS.filter((h) => !q.get("app") || h.app === q.get("app"));
  }
  if (p === "/api/ci/cases") return ciCases as unknown as CiCase[];
  if (p === "/api/policy") return policy as unknown as Policy;
  const alert = p.match(/^\/api\/alerts\/([^/]+)$/);
  if (alert) return ALERTS.find((a) => a.id === alert[1]) ?? notFound(p);
  const bench = p.match(/^\/api\/(qa|ci|verify)\/benchmark\/latest$/);
  if (bench) return BENCHMARKS[bench[1]];
  return notFound(p);
}

/** POSTs return the saved run closest to the request, so the New run flow can be clicked through. */
function post(path: string, body: unknown): unknown {
  const b = (body ?? {}) as Record<string, unknown>;
  const pick = (source: Run["source"], prefer: (r: Run) => boolean) =>
    RUNS.find((r) => r.source === source && prefer(r)) ?? RUNS.find((r) => r.source === source);

  if (path === "/api/qa/run") {
    const op = (b.mutant as { operator?: string } | undefined)?.operator;
    return pick("qa", (r) => r.demo.mutant?.operator === op);
  }
  if (path === "/api/ci/run" || path === "/api/ci/triage") {
    return pick("ci", (r) => r.decisions[0]?.title === b.case_id);
  }
  if (path === "/api/verify/run") return pick("fix_gate", (r) => r.demo.healer_run_id === b.healer_run_id);
  if (/^\/api\/alerts\/[^/]+\/send$/.test(path)) {
    throw new ApiError(503, "Slack sending is not available with saved responses");
  }
  return notFound(path);
}

export async function mockRequest<T>(method: string, path: string, body?: unknown): Promise<T> {
  await new Promise((r) => setTimeout(r, method === "POST" ? RUN_LATENCY_MS : LATENCY_MS));
  return structuredClone(method === "POST" ? post(path, body) : get(path)) as T;
}
