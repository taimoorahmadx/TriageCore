import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import type {
  Alert,
  BenchmarkKind,
  BenchmarkReport,
  CiCase,
  Health,
  HealerRun,
  Mutant,
  Policy,
  QaRunRequest,
  Run,
  Source,
  VerifyRunRequest,
} from "@/api/types";

export const queryKeys = {
  health: ["health"] as const,
  runs: (source?: Source) => ["runs", source ?? "all"] as const,
  run: (id: string) => ["run", id] as const,
  mutants: ["mutants"] as const,
  healerRuns: ["healer-runs"] as const,
  ciCases: ["ci-cases"] as const,
  alert: (id: string) => ["alert", id] as const,
  policy: ["policy"] as const,
  benchmark: (kind: BenchmarkKind) => ["benchmark", kind] as const,
};

export function useHealth() {
  return useQuery({
    queryKey: queryKeys.health,
    queryFn: () => api.get<Health>("/health"),
    refetchInterval: 15_000,
    refetchIntervalInBackground: false,
    retry: false,
  });
}

/** Polls so that runs started elsewhere (webhook, CLI) appear without a reload. */
export function useRuns(source?: Source) {
  return useQuery({
    queryKey: queryKeys.runs(source),
    queryFn: () => api.get<Run[]>(`/api/runs?limit=100${source ? `&source=${source}` : ""}`),
    refetchInterval: 4_000,
    refetchIntervalInBackground: false,
  });
}

export function useRun(id: string) {
  return useQuery({
    queryKey: queryKeys.run(id),
    queryFn: () => api.get<Run>(`/api/runs/${id}`),
    staleTime: Infinity, // a finished run does not change, except its alert's sent list
  });
}

export function useMutants() {
  return useQuery({
    queryKey: queryKeys.mutants,
    queryFn: () => api.get<Mutant[]>("/api/qa/mutants"),
    staleTime: Infinity,
  });
}

export function useHealerRuns() {
  return useQuery({
    queryKey: queryKeys.healerRuns,
    queryFn: () => api.get<HealerRun[]>("/api/healer/runs"),
    staleTime: Infinity,
  });
}

export function useCiCases() {
  return useQuery({
    queryKey: queryKeys.ciCases,
    queryFn: () => api.get<CiCase[]>("/api/ci/cases"),
    staleTime: Infinity,
  });
}

export function usePolicy() {
  return useQuery({
    queryKey: queryKeys.policy,
    queryFn: () => api.get<Policy>("/api/policy"),
    staleTime: Infinity,
  });
}

/** Endpoint 15: the latest offline benchmark report. 404 means that benchmark has not been run. */
export function useBenchmark<T = BenchmarkReport>(kind: BenchmarkKind) {
  return useQuery({
    queryKey: queryKeys.benchmark(kind),
    queryFn: () => api.get<T>(`/api/${kind}/benchmark/latest`),
    staleTime: Infinity,
    retry: false,
  });
}

export function useAlert(id: string | undefined, enabled: boolean) {
  return useQuery({
    queryKey: queryKeys.alert(id ?? ""),
    queryFn: () => api.get<Alert>(`/api/alerts/${id}`),
    enabled: enabled && !!id,
    retry: false,
  });
}

export function useSendAlert(runId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (alertId: string) =>
      api.post<Alert>(`/api/alerts/${alertId}/send`, { channel: "slack" }),
    onSuccess: (alert) => {
      qc.setQueryData(queryKeys.alert(alert.id), alert);
      void qc.invalidateQueries({ queryKey: queryKeys.run(runId) });
      void qc.invalidateQueries({ queryKey: ["runs"] });
    },
  });
}

export type StartRun =
  | { kind: "qa"; body: QaRunRequest }
  | { kind: "ci_case"; body: { case_id: string } }
  | { kind: "ci_url"; body: { run_url: string } }
  | { kind: "verify"; body: VerifyRunRequest };

const START_PATH: Record<StartRun["kind"], string> = {
  qa: "/api/qa/run",
  ci_case: "/api/ci/run",
  ci_url: "/api/ci/triage",
  verify: "/api/verify/run",
};

/** Every triage endpoint returns the finished Run (contract principle 2). */
export function useStartRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (req: StartRun) => api.post<Run>(START_PATH[req.kind], req.body),
    onSuccess: (run) => {
      qc.setQueryData(queryKeys.run(run.id), run);
      void qc.invalidateQueries({ queryKey: ["runs"] });
    },
  });
}
