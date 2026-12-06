// CI corpus benchmark (src/eval/ci_benchmark.py): real GitHub Actions failures with human-reviewed
// labels, scored by repository-grouped cross-validation.
import { TriangleAlert } from "lucide-react";
import { useState } from "react";

import { useBenchmark } from "@/api/queries";
import { Alert, AlertDescription } from "@/components/ui/alert";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { cn } from "@/lib/utils";
import type { CiReport } from "@/pages/benchmarks/report-types";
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

/** The CI tables in weights.yaml are the fitted ones (Policy page: "fitted, preliminary (E5)"). */
const IN_USE = "fitted";

/** Rows: true cause. Columns: the cause the policy diagnosed ("None": it gave none). */
function Confusion({ matrix, labels }: { matrix: Record<string, Record<string, number>>; labels: string[] }) {
  const truths = labels.length ? labels : Object.keys(matrix);
  const predicted = Array.from(
    new Set([...truths, ...Object.values(matrix).flatMap((r) => Object.keys(r))]),
  ).sort((a, b) => Number(a === "None") - Number(b === "None"));
  const max = Math.max(1, ...Object.values(matrix).flatMap((r) => Object.values(r)));

  return (
    <div className="overflow-x-auto rounded-md border">
      <Table className="font-mono text-xs">
        <TableHeader className="bg-muted/40">
          <TableRow>
            <TableHead>true \ diagnosed</TableHead>
            {predicted.map((p) => (
              <TableHead key={p} className="text-right">
                {p === "None" ? "no cause" : p}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {truths.map((t) => (
            <TableRow key={t}>
              <TableCell>{t}</TableCell>
              {predicted.map((p) => {
                const v = matrix[t]?.[p] ?? 0;
                return (
                  <TableCell
                    key={p}
                    className={cn("text-right tabular-nums", p === t && "font-semibold", v === 0 && "text-muted-foreground")}
                    style={
                      v
                        ? { backgroundColor: `color-mix(in oklch, var(--foreground) ${Math.round((v / max) * 14)}%, transparent)` }
                        : undefined
                    }
                  >
                    {v}
                  </TableCell>
                );
              })}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

function CiBody({ report }: { report: CiReport }) {
  const policies = Object.entries(report.summary);
  const main = report.summary[IN_USE];
  const confusion = report.confusion ?? {};
  const matrixPolicies = Object.keys(confusion);
  const [selected, setSelected] = useState(
    matrixPolicies.includes(IN_USE) ? IN_USE : (matrixPolicies[0] ?? ""),
  );
  const labels = Object.keys(report.labels ?? {});

  return (
    <ResultSection
      title="CI agent · corpus benchmark"
      source="GET /api/ci/benchmark/latest"
      meta={
        <>
          {report.method && <p>{report.method}</p>}
          <p className="mt-1 font-mono text-xs">
            {report.cases !== undefined && `${report.cases} cases`}
            {report.scored !== undefined && ` · ${report.scored} scored`}
            {report.awaiting_relabel ? ` · ${report.awaiting_relabel} awaiting relabel` : ""}
            {report.extraction_failed ? ` · ${report.extraction_failed} extraction failed` : ""}
            {report.labels &&
              ` · labels: ${Object.entries(report.labels)
                .map(([c, n]) => `${c} ${n}`)
                .join(", ")}`}
          </p>
        </>
      }
    >
      {report.limitation && (
        <Alert>
          <TriangleAlert />
          <AlertDescription>Limitation (from the report): {report.limitation}</AlertDescription>
        </Alert>
      )}

      {main && (
        <StatGrid>
          <StatTile
            label="Correct action"
            value={ratio(main.action_correct, main.n)}
            sub={interval(main.action_accuracy_ci)}
            hint={INTERVAL_HINT}
          />
          <StatTile
            label="Harmful actions"
            value={ratio(main.harmful, main.n)}
            sub={interval(main.harmful_rate_ci)}
            hint={INTERVAL_HINT}
          />
          <StatTile label="Escalations" value={ratio(main.escalations, main.n)} />
          <StatTile
            label="Cause accuracy"
            value={main.cause_correct === null ? "–" : ratio(main.cause_correct, main.n)}
            sub={`policy: ${IN_USE}`}
          />
        </StatGrid>
      )}

      <div className="space-y-2">
        <SubHeading aside="correct action: higher is better · harmful: lower is better">
          Correct and harmful actions
        </SubHeading>
        <PolicyBars
          rows={policies.map(([policy, s]) => ({
            policy,
            action_accuracy: s.action_accuracy,
            harmful_rate: s.harmful_rate,
          }))}
          series={[
            { key: "action_accuracy", label: "correct action", color: "var(--info)" },
            { key: "harmful_rate", label: "harmful action", color: "var(--destructive)" },
          ]}
          highlight={IN_USE}
        />
      </div>

      <div className="space-y-2">
        <SubHeading>All policies</SubHeading>
        <div className="overflow-x-auto rounded-md border">
          <Table className="font-mono text-xs">
            <TableHeader className="bg-muted/40">
              <TableRow>
                <TableHead>policy</TableHead>
                <TableHead>correct action</TableHead>
                <TableHead>harmful</TableHead>
                <TableHead className="text-right">escalations</TableHead>
                <TableHead className="text-right">cause accuracy</TableHead>
                <TableHead>actions taken</TableHead>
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
                    <RateCell rate={s.action_accuracy} ci={s.action_accuracy_ci} count={`${s.action_correct}/${s.n}`} />
                  </TableCell>
                  <TableCell>
                    <RateCell rate={s.harmful_rate} ci={s.harmful_rate_ci} count={`${s.harmful}/${s.n}`} />
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{s.escalations}</TableCell>
                  <TableCell className="text-right tabular-nums">{pct(s.cause_accuracy)}</TableCell>
                  <TableCell className="text-muted-foreground">
                    {Object.entries(s.actions ?? {})
                      .map(([a, n]) => `${a} ${n}`)
                      .join(" · ")}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      </div>

      {matrixPolicies.length > 0 && (
        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-medium">Confusion matrix</h3>
            <ToggleGroup
              type="single"
              variant="outline"
              size="sm"
              value={selected}
              onValueChange={(v) => v && setSelected(v)}
            >
              {matrixPolicies.map((p) => (
                <ToggleGroupItem key={p} value={p} className="font-mono text-xs">
                  {p}
                </ToggleGroupItem>
              ))}
            </ToggleGroup>
          </div>
          <Confusion matrix={confusion[selected] ?? {}} labels={labels} />
        </div>
      )}
    </ResultSection>
  );
}

export function CiSection() {
  const query = useBenchmark<CiReport>("ci");
  return (
    <ReportState query={query} name="CI benchmark">
      {(report) => <CiBody report={report} />}
    </ReportState>
  );
}
