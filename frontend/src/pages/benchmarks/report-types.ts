// Shapes of the three benchmark reports served by endpoint 15 (`GET /api/{qa,ci,verify}/benchmark/latest`).
// The contract types them only as `BenchmarkReport` ("report JSON, as now"), so these are read from the
// real responses (results/*/report.json, `rows` removed by the API) and kept here, next to their only use.
// Fields are optional where a report may lack them; the page shows "–" rather than guessing.

/** [low, high] Wilson interval, z = 1.96 (src/eval/stats.py). */
export type Interval = [number, number];

/** [k, n, interval] as written by the healer benchmark. */
export type Ratio = [number, number, Interval?];

// --- QA mutation benchmark (src/eval/qa_fit.py) ---

export interface QaPolicySummary {
  steps: number;
  acceptable: number;
  accuracy: number;
  accuracy_ci?: Interval;
  masked: number;
  regressions: number;
  masked_rate: number;
  masked_rate_ci?: Interval;
  needless: number;
  non_regressions: number;
  needless_rate: number;
  needless_rate_ci?: Interval;
  total_cost: number;
  cause_accuracy?: number;
}

export interface QaReport {
  method?: string;
  apps?: string[];
  counts?: Record<string, number>;
  summary: Record<string, QaPolicySummary>;
  by_operator?: Record<string, { n: number; truth: string } & Record<string, number | string>>;
}

// --- CI corpus benchmark (src/eval/ci_benchmark.py) ---

export interface CiPolicySummary {
  n: number;
  action_correct: number;
  action_accuracy: number;
  action_accuracy_ci?: Interval;
  harmful: number;
  harmful_rate: number;
  harmful_rate_ci?: Interval;
  escalations: number;
  cause_correct: number | null;
  cause_accuracy: number | null;
  actions?: Record<string, number>;
}

export interface CiReport {
  method?: string;
  limitation?: string;
  cases?: number;
  scored?: number;
  extraction_failed?: number;
  awaiting_relabel?: number;
  labels?: Record<string, number>;
  summary: Record<string, CiPolicySummary>;
  /** policy -> true cause -> predicted cause ("None" when no cause was given) -> count */
  confusion?: Record<string, Record<string, Record<string, number>>>;
}

// --- Healer masking benchmark (src/eval/healer_bench.py) ---

export interface GatePolicy {
  masked_accepted: Ratio;
  masked_patches_accepted?: Ratio;
  genuine_heals_accepted?: Ratio;
  actions?: Record<string, number>;
}

export interface HealerSplit {
  runs: number;
  masked: Ratio;
  correct_heal?: Ratio;
  outcomes?: Record<string, number>;
  patch_mix?: Record<string, Record<string, number>>;
  tokens_in?: number;
  tokens_out?: number;
  healer_seconds?: number;
  isolation_breaches?: number;
  gate?: Record<string, GatePolicy>;
}

export interface HealerReport {
  healers: Record<string, Partial<Record<"dev" | "test", HealerSplit>>>;
}
