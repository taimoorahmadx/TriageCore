// Building blocks shared by the three benchmark sections. They format report values; they never
// compute a new metric. The only arithmetic is k / n for a percentage next to a count the report gives.
import type { UseQueryResult } from "@tanstack/react-query";
import { Bar, BarChart, CartesianGrid, Cell, XAxis, YAxis } from "recharts";

import { ApiError } from "@/api/errors";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  ChartContainer,
  ChartLegend,
  ChartLegendContent,
  ChartTooltip,
  ChartTooltipContent,
  type ChartConfig,
} from "@/components/ui/chart";
import { Skeleton } from "@/components/ui/skeleton";
import { interval, INTERVAL_HINT, pct } from "@/pages/benchmarks/format";
import type { Interval } from "@/pages/benchmarks/report-types";

export function ResultSection({
  title,
  source,
  meta,
  children,
}: {
  title: string;
  source: string;
  meta?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <section className="space-y-4 rounded-lg border p-5">
      <header className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h2 className="text-base font-semibold">{title}</h2>
        <span className="font-mono text-xs text-muted-foreground">{source}</span>
      </header>
      {meta && <div className="text-sm text-muted-foreground">{meta}</div>}
      {children}
    </section>
  );
}

export function SubHeading({ children, aside }: { children: React.ReactNode; aside?: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-2">
      <h3 className="text-sm font-medium">{children}</h3>
      {aside && <span className="text-xs text-muted-foreground">{aside}</span>}
    </div>
  );
}

export function StatTile({
  label,
  value,
  sub,
  hint,
}: {
  label: string;
  value: React.ReactNode;
  sub?: React.ReactNode;
  hint?: string;
}) {
  return (
    <div className="rounded-md border px-3 py-2.5" title={hint}>
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="mt-1 font-mono text-lg font-semibold tabular-nums">{value}</dd>
      {sub && <dd className="font-mono text-xs text-muted-foreground tabular-nums">{sub}</dd>}
    </div>
  );
}

export function StatGrid({ children }: { children: React.ReactNode }) {
  return <dl className="grid grid-cols-2 gap-3 md:grid-cols-4">{children}</dl>;
}

/** Marks the policy whose weights are the ones in use, so the panel can find it in a table. */
export function InUse() {
  return (
    <Badge variant="outline" className="ml-1.5 h-4 px-1 font-sans text-[10px] font-normal">
      in use
    </Badge>
  );
}

/** Rate with its interval underneath, for table cells. */
export function RateCell({ rate, ci, count }: { rate: number; ci?: Interval; count?: string }) {
  return (
    <div className="tabular-nums" title={ci ? INTERVAL_HINT : undefined}>
      <span>{count ?? pct(rate)}</span>
      {ci && <span className="ml-1.5 text-muted-foreground">{interval(ci)}</span>}
    </div>
  );
}

/**
 * Horizontal bars comparing policies on two rates. Bars are neutral; the policy in use is drawn
 * darker. Colour is kept for status elsewhere on the page.
 */
export function PolicyBars({
  rows,
  series,
  highlight,
}: {
  rows: { policy: string; [key: string]: number | string }[];
  series: { key: string; label: string; color?: string }[];
  highlight?: string;
}) {
  const config = Object.fromEntries(
    series.map((s, i) => [s.key, { label: s.label, color: s.color ?? (i === 0 ? "var(--chart-4)" : "var(--chart-2)") }]),
  ) satisfies ChartConfig;
  const height = Math.max(140, rows.length * series.length * 14 + rows.length * 14 + 48);

  return (
    <ChartContainer config={config} className="aspect-auto w-full" style={{ height }}>
      <BarChart data={rows} layout="vertical" margin={{ left: 8, right: 16 }} barGap={2}>
        <CartesianGrid horizontal={false} />
        <XAxis
          type="number"
          domain={[0, 1]}
          tickFormatter={(v: number) => `${Math.round(v * 100)}%`}
          tickLine={false}
          axisLine={false}
          fontSize={11}
        />
        <YAxis
          type="category"
          dataKey="policy"
          width={170}
          tickLine={false}
          axisLine={false}
          fontSize={11}
          fontFamily="var(--font-mono)"
        />
        <ChartTooltip
          cursor={false}
          content={
            <ChartTooltipContent
              formatter={(value, name) => (
                <div className="flex w-full justify-between gap-4">
                  <span className="text-muted-foreground">{config[name as string]?.label ?? name}</span>
                  <span className="font-mono tabular-nums">{pct(Number(value))}</span>
                </div>
              )}
            />
          }
        />
        <ChartLegend content={<ChartLegendContent />} />
        {series.map((s) => (
          <Bar
            key={s.key}
            dataKey={s.key}
            fill={`var(--color-${s.key})`}
            radius={2}
            barSize={10}
            isAnimationActive={false}
          >
            {rows.map((r) => (
              <Cell
                key={r.policy}
                fillOpacity={highlight === undefined || r.policy === highlight ? 1 : 0.45}
              />
            ))}
          </Bar>
        ))}
      </BarChart>
    </ChartContainer>
  );
}

/** Loading, "not run yet" (404) and error states for one benchmark query. */
export function ReportState<T>({
  query,
  name,
  children,
}: {
  query: UseQueryResult<T>;
  name: string;
  children: (data: T) => React.ReactNode;
}) {
  if (query.isPending) {
    return (
      <div className="space-y-3 rounded-lg border p-5">
        <Skeleton className="h-5 w-64" />
        <Skeleton className="h-16 w-full" />
        <Skeleton className="h-40 w-full" />
      </div>
    );
  }
  if (query.isError) {
    const missing = query.error instanceof ApiError && query.error.status === 404;
    return (
      <Alert variant={missing ? "default" : "destructive"}>
        <AlertTitle>{missing ? `No ${name} report yet` : `Could not load the ${name} report`}</AlertTitle>
        <AlertDescription>
          <p>{query.error.message}</p>
          {!missing && (
            <Button variant="outline" size="sm" className="mt-2" onClick={() => query.refetch()}>
              Retry
            </Button>
          )}
        </AlertDescription>
      </Alert>
    );
  }
  return <>{children(query.data)}</>;
}
