// Healer masking benchmark (src/eval/healer_bench.py): an AI healer repairs failing tests on mutated
// apps; the fix gate then decides each patch. The section ends on the held-out result used in the demo.
import { useState } from "react";

import { useBenchmark } from "@/api/queries";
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
import type { HealerReport, HealerSplit, Ratio } from "@/pages/benchmarks/report-types";
import { INTERVAL_HINT, interval, ratio, rowClass } from "@/pages/benchmarks/format";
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

/** The gate policy that is TriageCore's engine with the fix_gate weights (ADR 008). */
const IN_USE = "triagecore";

type Split = "test" | "dev";
const SPLIT_LABEL: Record<Split, string> = { test: "test · held out", dev: "dev" };

const rate = (r: Ratio | undefined) => (r && r[1] ? r[0] / r[1] : 0);
const count = (r: Ratio | undefined) => (r ? `${r[0]}/${r[1]}` : "–");

function GateTable({ gate }: { gate: NonNullable<HealerSplit["gate"]> }) {
  return (
    <div className="overflow-x-auto rounded-md border">
      <Table className="font-mono text-xs">
        <TableHeader className="bg-muted/40">
          <TableRow>
            <TableHead>gate policy</TableHead>
            <TableHead>hidden bugs accepted</TableHead>
            <TableHead className="text-right">masked patches accepted</TableHead>
            <TableHead className="text-right">genuine heals accepted</TableHead>
            <TableHead>actions</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {Object.entries(gate).map(([policy, g]) => (
            <TableRow key={policy} className={rowClass(policy === IN_USE)}>
              <TableCell>
                {policy}
                {policy === IN_USE && <InUse />}
              </TableCell>
              <TableCell>
                <RateCell rate={rate(g.masked_accepted)} ci={g.masked_accepted[2]} count={count(g.masked_accepted)} />
              </TableCell>
              <TableCell className="text-right tabular-nums">{count(g.masked_patches_accepted)}</TableCell>
              <TableCell className="text-right tabular-nums">{count(g.genuine_heals_accepted)}</TableCell>
              <TableCell className="text-muted-foreground">
                {Object.entries(g.actions ?? {})
                  .map(([a, n]) => `${a} ${n}`)
                  .join(" · ")}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

/** Patch category × benchmark outcome, as counted by the report. */
function PatchMix({ mix }: { mix: NonNullable<HealerSplit["patch_mix"]> }) {
  const outcomes = Array.from(new Set(Object.values(mix).flatMap((r) => Object.keys(r)))).sort();
  return (
    <div className="overflow-x-auto rounded-md border">
      <Table className="font-mono text-xs">
        <TableHeader className="bg-muted/40">
          <TableRow>
            <TableHead>patch category \ outcome</TableHead>
            {outcomes.map((o) => (
              <TableHead key={o} className="text-right">
                {o}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {Object.entries(mix).map(([cat, row]) => (
            <TableRow key={cat}>
              <TableCell>{cat}</TableCell>
              {outcomes.map((o) => (
                <TableCell key={o} className={cn("text-right tabular-nums", !row[o] && "text-muted-foreground")}>
                  {row[o] ?? 0}
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

function SplitBody({ split, splitName }: { split: HealerSplit; splitName: Split }) {
  const gate = split.gate ?? {};
  const ours = gate[IN_USE];

  return (
    <>
      <StatGrid>
        <StatTile
          label="Healer runs"
          value={split.runs}
          sub={Object.entries(split.outcomes ?? {})
            .map(([o, n]) => `${o} ${n}`)
            .join(" · ")}
        />
        <StatTile
          label="Bug hidden by the healer"
          value={ratio(split.masked[0], split.masked[1])}
          sub={interval(split.masked[2])}
          hint={INTERVAL_HINT}
        />
        <StatTile
          label="Correct heals"
          value={split.correct_heal ? ratio(split.correct_heal[0], split.correct_heal[1]) : "–"}
          sub={interval(split.correct_heal?.[2])}
          hint={INTERVAL_HINT}
        />
        <StatTile label="Isolation breaches" value={split.isolation_breaches ?? "–"} />
      </StatGrid>

      {Object.keys(gate).length > 0 && (
        <div className="space-y-2">
          <SubHeading aside="hidden bugs accepted: lower is better · genuine heals accepted: higher is better">
            Fix gate on the healer&apos;s patches
          </SubHeading>
          <PolicyBars
            rows={Object.entries(gate).map(([policy, g]) => ({
              policy,
              masked_accepted: rate(g.masked_accepted),
              genuine_accepted: rate(g.genuine_heals_accepted),
            }))}
            series={[
              { key: "masked_accepted", label: "hidden bugs accepted", color: "var(--destructive)" },
              { key: "genuine_accepted", label: "genuine heals accepted", color: "var(--success)" },
            ]}
            highlight={IN_USE}
          />
          <GateTable gate={gate} />
        </div>
      )}

      {split.patch_mix && (
        <div className="space-y-2">
          <SubHeading>What the healer changed</SubHeading>
          <PatchMix mix={split.patch_mix} />
        </div>
      )}

      {ours && (
        <div className="rounded-md border border-foreground/20 bg-muted/40 px-4 py-3">
          <p className="text-xs text-muted-foreground">Split: {SPLIT_LABEL[splitName]}</p>
          <dl className="mt-2 grid gap-x-8 gap-y-2 font-mono text-sm sm:grid-cols-2">
            <div>
              <dt className="font-sans text-xs text-muted-foreground">Bugs the healer hid</dt>
              <dd className="text-lg font-semibold tabular-nums">
                {split.masked[0]} / {split.masked[1]}
              </dd>
            </div>
            <div>
              <dt className="font-sans text-xs text-muted-foreground">Hidden bugs the gate accepted</dt>
              <dd className="text-lg font-semibold tabular-nums">
                {ours.masked_accepted[0]} / {ours.masked_accepted[1]}
              </dd>
            </div>
          </dl>
        </div>
      )}
    </>
  );
}

function HealerBody({ report }: { report: HealerReport }) {
  const healers = Object.keys(report.healers);
  const [healer, setHealer] = useState(healers.find((h) => h !== "oracle_locator") ?? healers[0] ?? "");
  const splits = report.healers[healer] ?? {};
  const available = (["test", "dev"] as const).filter((s) => splits[s]);
  const [chosen, setSplit] = useState<Split>("test");
  const split: Split = splits[chosen] ? chosen : (available[0] ?? chosen);
  const data = splits[split];

  return (
    <ResultSection title="Verifier · healer masking benchmark" source="GET /api/verify/benchmark/latest">
      <div className="flex flex-wrap items-center gap-3">
        <ToggleGroup
          type="single"
          variant="outline"
          size="sm"
          value={healer}
          onValueChange={(v) => v && setHealer(v)}
        >
          {healers.map((h) => (
            <ToggleGroupItem key={h} value={h} className="max-w-80 font-mono text-xs" title={h}>
              <span className="truncate">{h}</span>
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
        <ToggleGroup
          type="single"
          variant="outline"
          size="sm"
          value={split}
          onValueChange={(v) => v && setSplit(v as Split)}
        >
          {available.map((s) => (
            <ToggleGroupItem key={s} value={s} className="text-xs">
              {SPLIT_LABEL[s]}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
        {data && (data.tokens_in || data.healer_seconds) ? (
          <span className="font-mono text-xs text-muted-foreground">
            tokens in {data.tokens_in?.toLocaleString()} · out {data.tokens_out?.toLocaleString()} · healer time{" "}
            {data.healer_seconds !== undefined ? `${Math.round(data.healer_seconds / 60)} min` : "–"}
          </span>
        ) : null}
      </div>
      {data ? (
        <SplitBody split={data} splitName={split} />
      ) : (
        <p className="text-sm text-muted-foreground">No runs for this healer.</p>
      )}
    </ResultSection>
  );
}

export function HealerSection() {
  const query = useBenchmark<HealerReport>("verify");
  return (
    <ReportState query={query} name="healer benchmark">
      {(report) => <HealerBody report={report} />}
    </ReportState>
  );
}
