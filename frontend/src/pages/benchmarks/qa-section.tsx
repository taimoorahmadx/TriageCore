// QA mutation benchmark (src/eval/qa_fit.py): every policy decides the same mutated steps; the
// mutation operator fixes the true cause. Column names follow the script's own printout.
import { ChevronRight } from "lucide-react";

import { useBenchmark } from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { cn } from "@/lib/utils";
import type { QaReport } from "@/pages/benchmarks/report-types";
import { INTERVAL_HINT, interval, pct, ratio, rowClass } from "@/pages/benchmarks/format";
import {
  InUse,
  PolicyBars,
  RateCell,
  ReportState,
  ResultSection,
  StatGrid,
  StatTile,
  SubHeading,
} from "@/pages/benchmarks/shared";

/** The weights in weights.yaml for QA are the fitted tables (Policy page: "fitted (ADR 007)"). */
const IN_USE = "fitted";

/** Ablations stay in the table but not in the chart, which compares the policies themselves. */
const isAblation = (policy: string) => policy.includes("_without_") || policy.includes("_no_");

function QaBody({ report }: { report: QaReport }) {
  const policies = Object.entries(report.summary);
  const main = report.summary[IN_USE];
  const operators = Object.entries(report.by_operator ?? {});

  return (
    <ResultSection
      title="QA agent · mutation benchmark"
      source="GET /api/qa/benchmark/latest"
      meta={
        <>
          {report.method && <p>{report.method}</p>}
          <p className="mt-1 font-mono text-xs">
            {report.apps && `${report.apps.length} apps: ${report.apps.join(", ")}`}
            {report.counts &&
              ` · steps by true cause: ${Object.entries(report.counts)
                .map(([c, n]) => `${c} ${n}`)
                .join(", ")}`}
          </p>
        </>
      }
    >
      {main && (
        <StatGrid>
          <StatTile
            label="Acceptable decisions"
            value={ratio(main.acceptable, main.steps)}
            sub={interval(main.accuracy_ci)}
            hint={INTERVAL_HINT}
          />
          <StatTile
            label="Masked regressions (healed a real bug)"
            value={ratio(main.masked, main.regressions)}
            sub={interval(main.masked_rate_ci)}
            hint={INTERVAL_HINT}
          />
          <StatTile
            label="Needless escalations"
            value={ratio(main.needless, main.non_regressions)}
            sub={interval(main.needless_rate_ci)}
            hint={INTERVAL_HINT}
          />
          <StatTile label="Cause accuracy" value={pct(main.cause_accuracy)} sub={`policy: ${IN_USE}`} />
        </StatGrid>
      )}

      <div className="space-y-2">
        <SubHeading aside="lower is better for both">Masked regressions and needless escalations</SubHeading>
        <PolicyBars
          rows={policies
            .filter(([p]) => !isAblation(p))
            .map(([policy, s]) => ({ policy, masked_rate: s.masked_rate, needless_rate: s.needless_rate }))}
          series={[
            { key: "masked_rate", label: "masked regressions", color: "var(--destructive)" },
            { key: "needless_rate", label: "needless escalations", color: "var(--warning)" },
          ]}
          highlight={IN_USE}
        />
      </div>

      <div className="space-y-2">
        <SubHeading aside="ablations included">All policies</SubHeading>
        <div className="overflow-x-auto rounded-md border">
          <Table className="font-mono text-xs">
            <TableHeader className="bg-muted/40">
              <TableRow>
                <TableHead>policy</TableHead>
                <TableHead>acceptable</TableHead>
                <TableHead>masked regressions</TableHead>
                <TableHead>needless escalations</TableHead>
                <TableHead className="text-right">total cost</TableHead>
                <TableHead className="text-right">cause accuracy</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {policies.map(([policy, s]) => (
                <TableRow key={policy} className={rowClass(policy === IN_USE)}>
                  <TableCell>
                    {policy}
                    {policy === IN_USE && <InUse />}
                  </TableCell>
                  <TableCell>
                    <RateCell rate={s.accuracy} ci={s.accuracy_ci} count={`${s.acceptable}/${s.steps}`} />
                  </TableCell>
                  <TableCell>
                    <RateCell rate={s.masked_rate} ci={s.masked_rate_ci} count={`${s.masked}/${s.regressions}`} />
                  </TableCell>
                  <TableCell>
                    <RateCell
                      rate={s.needless_rate}
                      ci={s.needless_rate_ci}
                      count={`${s.needless}/${s.non_regressions}`}
                    />
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{s.total_cost}</TableCell>
                  <TableCell className="text-right tabular-nums">{pct(s.cause_accuracy)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      </div>

      {operators.length > 0 && (
        <Collapsible>
          <CollapsibleTrigger asChild>
            <Button variant="ghost" size="sm" className="group -ml-2">
              <ChevronRight className="transition-transform group-data-[state=open]:rotate-90" />
              Acceptable decisions per mutation operator
            </Button>
          </CollapsibleTrigger>
          <CollapsibleContent className="pt-2">
            <div className="overflow-x-auto rounded-md border">
              <Table className="font-mono text-xs">
                <TableHeader className="bg-muted/40">
                  <TableRow>
                    <TableHead>operator</TableHead>
                    <TableHead>true cause</TableHead>
                    <TableHead className="text-right">n</TableHead>
                    {policies.map(([p]) => (
                      <TableHead key={p} className="text-right">
                        {p}
                      </TableHead>
                    ))}
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {operators.map(([op, row]) => (
                    <TableRow key={op}>
                      <TableCell>{op}</TableCell>
                      <TableCell>{row.truth}</TableCell>
                      <TableCell className="text-right tabular-nums">{row.n}</TableCell>
                      {policies.map(([p]) => (
                        <TableCell key={p} className={cn(rowClass(p === IN_USE), "text-right tabular-nums")}>
                          {row[p] ?? "–"}
                        </TableCell>
                      ))}
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          </CollapsibleContent>
        </Collapsible>
      )}
    </ResultSection>
  );
}

export function QaSection() {
  const query = useBenchmark<QaReport>("qa");
  return (
    <ReportState query={query} name="QA benchmark">
      {(report) => <QaBody report={report} />}
    </ReportState>
  );
}
