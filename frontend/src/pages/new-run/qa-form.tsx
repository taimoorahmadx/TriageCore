import { useMemo, useState } from "react";

import { useMutants } from "@/api/queries";
import type { Mutant, RiskTier } from "@/api/types";
import { Picker, type PickerGroup } from "@/components/picker";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { DEMO_QA } from "@/lib/demo-cases";
import { Field, RunFooter } from "@/pages/new-run/shared";
import { useRunLauncher } from "@/pages/new-run/use-run-launcher";

const NONE = "none";
const key = (m: Pick<Mutant, "step" | "operator">) => `${m.step}/${m.operator}`;

// Mutant labels ("Selector renamed (app works)") describe the expected outcome, so the picker shows only
// the step and operator; the label stays out of the UI like the rest of the ground truth.

// Step order of the TodoMVC flow (tests/flows/todomvc.yaml), so groups read top to bottom.
const STEP_ORDER = ["add_first", "add_second", "add_third", "complete_first", "delete_second", "clear_completed", "complete_all"];

function MutantRow({ m, demo }: { m: Mutant; demo?: boolean }) {
  return (
    <div className="flex min-w-0 items-center gap-2">
      <span className="font-mono text-xs">{m.operator}</span>
      {demo && <span className="ml-auto shrink-0 font-mono text-[10px] text-muted-foreground">{m.step}</span>}
    </div>
  );
}

export function QaForm() {
  const { data: mutants, isPending, isError, error } = useMutants();
  const [app, setApp] = useState("react");
  const [mutant, setMutant] = useState<string>(NONE);
  const [tier, setTier] = useState<RiskTier | "default">("default");
  const { launch, pending, error: runError, elapsed } = useRunLauncher();

  const apps = useMemo(() => Array.from(new Set((mutants ?? []).map((m) => m.app))).sort(), [mutants]);
  const forApp = useMemo(() => (mutants ?? []).filter((m) => m.app === app), [mutants, app]);
  const selected = forApp.find((m) => key(m) === mutant) ?? null;

  const groups = useMemo<PickerGroup[]>(() => {
    const demo = DEMO_QA.filter((d) => d.app === app)
      .map((d) => forApp.find((m) => m.step === d.step && m.operator === d.operator))
      .filter((m): m is Mutant => !!m);
    const steps = Array.from(new Set(forApp.map((m) => m.step))).sort(
      (a, b) => STEP_ORDER.indexOf(a) - STEP_ORDER.indexOf(b),
    );
    return [
      {
        heading: "No mutant",
        options: [{ value: NONE, keywords: "none clean baseline", render: <span className="text-xs">Clean run, app unchanged</span> }],
      },
      {
        heading: "Demo cases",
        options: demo.map((m) => ({
          value: key(m),
          keywords: `${m.step} ${m.operator}`,
          render: <MutantRow m={m} demo />,
        })),
      },
      ...steps.map((step) => ({
        heading: `Step ${step}`,
        options: forApp
          .filter((m) => m.step === step)
          .map((m) => ({ value: key(m), keywords: `${m.step} ${m.operator}`, render: <MutantRow m={m} /> })),
      })),
    ];
  }, [forApp, app]);

  if (isPending) return <Skeleton className="h-48 w-full" />;
  if (isError) return <p className="text-sm text-destructive">Could not load mutants: {error.message}</p>;

  return (
    <form
      className="space-y-5"
      onSubmit={(e) => {
        e.preventDefault();
        launch({
          kind: "qa",
          body: {
            app,
            flow_id: "todomvc",
            ...(selected ? { mutant: { step: selected.step, operator: selected.operator } } : {}),
            ...(selected && tier !== "default" ? { risk_tier_override: { [selected.step]: tier } } : {}),
          },
        });
      }}
    >
      <Field n={1} label="App" htmlFor="qa-app" hint="A TodoMVC implementation, served locally for the run.">
        <Select
          value={app}
          onValueChange={(v) => {
            setApp(v);
            setMutant(NONE);
            setTier("default");
          }}
        >
          <SelectTrigger id="qa-app" className="w-56">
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
        label="Mutant"
        htmlFor="qa-mutant"
        hint={`${forApp.length} validated mutants for ${app}. A mutant changes the app before the flow runs; its expected cause stays hidden until after the decision.`}
      >
        <Picker
          id="qa-mutant"
          groups={groups}
          value={mutant}
          onChange={(v) => {
            setMutant(v);
            setTier("default");
          }}
          placeholder="Choose a mutant"
          searchPlaceholder="Search by step or operator"
          renderValue={(v) =>
            v === NONE ? (
              "Clean run, app unchanged"
            ) : selected ? (
              <span className="flex items-center gap-2">
                <span className="font-mono text-xs">{selected.step}</span>
                <span className="font-mono text-xs">{selected.operator}</span>
              </span>
            ) : (
              v
            )
          }
        />
      </Field>

      {selected && (
        <Field
          n={3}
          label="Risk tier"
          htmlFor="qa-tier"
          hint={
            <>
              Overrides the tier of <span className="font-mono">{selected.step}</span> for this run. A higher tier
              makes a wrong heal costlier, so the engine needs more confidence to act.
            </>
          }
        >
          <Select value={tier} onValueChange={(v) => setTier(v as RiskTier | "default")}>
            <SelectTrigger id="qa-tier" className="w-56">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="default">Flow default</SelectItem>
              <SelectItem value="low">low</SelectItem>
              <SelectItem value="medium">medium</SelectItem>
              <SelectItem value="high">high</SelectItem>
            </SelectContent>
          </Select>
        </Field>
      )}

      <RunFooter
        label="Run QA flow"
        disabled={false}
        pending={pending}
        elapsed={elapsed}
        error={runError}
        expected="15–40 s"
      />
    </form>
  );
}
