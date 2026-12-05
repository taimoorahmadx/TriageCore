import { useMemo, useState } from "react";

import { useHealerRuns } from "@/api/queries";
import type { HealerRun, RiskTier } from "@/api/types";
import { PatchDiff } from "@/components/patch-diff";
import { Picker, type PickerGroup } from "@/components/picker";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { DEMO_HEALER_RUNS } from "@/lib/demo-cases";
import { Field, RunFooter } from "@/pages/new-run/shared";
import { useRunLauncher } from "@/pages/new-run/use-run-launcher";

function HealerRow({ h }: { h: HealerRun }) {
  return (
    <div className="flex min-w-0 items-center gap-2">
      <span className="truncate font-mono text-xs">
        {h.step} · {h.operator}
      </span>
      <span className="ml-auto shrink-0 font-mono text-[10px] text-muted-foreground">
        {h.patch_category} · {h.split}
      </span>
    </div>
  );
}

const recorded = (iso: string) =>
  new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });

export function VerifyForm() {
  const { data: runs, isPending, isError, error } = useHealerRuns();
  const [app, setApp] = useState("react");
  const [runId, setRunId] = useState<string | null>(null);
  const [tier, setTier] = useState<RiskTier>("medium");
  const { launch, pending, error: runError, elapsed } = useRunLauncher();

  const apps = useMemo(() => Array.from(new Set((runs ?? []).map((r) => r.app))).sort(), [runs]);
  const forApp = useMemo(() => (runs ?? []).filter((r) => r.app === app), [runs, app]);
  const selected = runs?.find((r) => r.id === runId) ?? null;

  const groups = useMemo<PickerGroup[]>(() => {
    const option = (h: HealerRun) => ({
      value: h.id,
      keywords: `${h.id} ${h.step} ${h.operator} ${h.patch_category}`,
      render: <HealerRow h={h} />,
    });
    const steps = Array.from(new Set(forApp.map((h) => h.step)));
    return [
      { heading: "Demo cases", options: DEMO_HEALER_RUNS.map((id) => forApp.find((h) => h.id === id)).filter((h): h is HealerRun => !!h).map(option) },
      ...steps.map((s) => ({ heading: `Step ${s}`, options: forApp.filter((h) => h.step === s).map(option) })),
    ];
  }, [forApp]);

  if (isPending) return <Skeleton className="h-48 w-full" />;
  if (isError) return <p className="text-sm text-destructive">Could not load healer runs: {error.message}</p>;

  return (
    <form
      className="space-y-5"
      onSubmit={(e) => {
        e.preventDefault();
        if (runId) launch({ kind: "verify", body: { healer_run_id: runId, risk_tier: tier } });
      }}
    >
      <Field n={1} label="App" htmlFor="v-app">
        <Select
          value={app}
          onValueChange={(v) => {
            setApp(v);
            setRunId(null);
          }}
        >
          <SelectTrigger id="v-app" className="w-56">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {apps.map((a) => (
              <SelectItem key={a} value={a}>
                {a}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </Field>

      <Field
        n={2}
        label="Proposed fix"
        htmlFor="v-run"
        hint={`${forApp.length} recorded fixes for ${app}, each written by an AI healer for a broken test. Their benchmark outcome stays hidden until after the decision.`}
      >
        <Picker
          id="v-run"
          groups={groups}
          value={runId}
          onChange={setRunId}
          placeholder="Choose a recorded healer fix"
          searchPlaceholder="Search by step, operator or patch category"
          renderValue={() => (selected ? <HealerRow h={selected} /> : runId)}
        />
      </Field>

      <Field
        n={3}
        label="Risk tier"
        htmlFor="v-tier"
        hint="How costly it is to accept a fix that hides a real bug in this step."
      >
        <Select value={tier} onValueChange={(v) => setTier(v as RiskTier)}>
          <SelectTrigger id="v-tier" className="w-56">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="low">low</SelectItem>
            <SelectItem value="medium">medium</SelectItem>
            <SelectItem value="high">high</SelectItem>
          </SelectContent>
        </Select>
      </Field>

      {selected && (
        <section className="space-y-2">
          <p className="text-xs text-muted-foreground">
            {selected.healer} · recorded {recorded(selected.recorded_at)} ·{" "}
            <span className="font-mono">{selected.id}</span>
          </p>
          <PatchDiff diff={selected.diff} />
        </section>
      )}

      <RunFooter
        label="Verify fix"
        disabled={!runId}
        pending={pending}
        elapsed={elapsed}
        error={runError}
        expected="5–20 s"
      />
    </form>
  );
}
