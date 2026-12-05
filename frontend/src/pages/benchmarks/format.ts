// Formatting for report values. The only arithmetic is k / n, shown next to the count the report gives.
import { prob } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { Interval } from "@/pages/benchmarks/report-types";

export const INTERVAL_HINT = "95% Wilson interval, from the report";

export function pct(rate: number | null | undefined): string {
  return rate === null || rate === undefined ? "–" : prob(rate);
}

export function interval(ci: Interval | undefined): string | null {
  return ci ? `${pct(ci[0])}–${pct(ci[1])}` : null;
}

export function ratio(k: number | undefined, n: number | undefined): string {
  if (k === undefined || n === undefined) return "–";
  return n === 0 ? `${k} / ${n}` : `${k} / ${n} (${pct(k / n)})`;
}

export function rowClass(highlight: boolean) {
  return cn(highlight && "bg-muted/50 font-medium");
}
