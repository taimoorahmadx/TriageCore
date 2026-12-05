import { useMemo, useState } from "react";

import { useCiCases, useHealth } from "@/api/queries";
import type { CiCase } from "@/api/types";
import { Picker, type PickerGroup } from "@/components/picker";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Skeleton } from "@/components/ui/skeleton";
import { DEMO_CI_CASES } from "@/lib/demo-cases";
import { Field, RunFooter } from "@/pages/new-run/shared";
import { useRunLauncher } from "@/pages/new-run/use-run-launcher";

const RUN_URL = /^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/actions\/runs\/\d+/;

function CaseRow({ c }: { c: CiCase }) {
  return (
    <div className="min-w-0">
      <div className="truncate text-xs">{c.title}</div>
      <div className="truncate font-mono text-[10px] text-muted-foreground">{c.id}</div>
    </div>
  );
}

export function CiForm() {
  const { data: cases, isPending, isError, error } = useCiCases();
  const { data: health } = useHealth();
  const [mode, setMode] = useState<"case" | "url">("case");
  const [caseId, setCaseId] = useState<string | null>(null);
  const [url, setUrl] = useState("");
  const { launch, pending, error: runError, elapsed } = useRunLauncher();
  const githubReady = health?.github_token ?? false;

  const groups = useMemo<PickerGroup[]>(() => {
    const list = cases ?? [];
    const option = (c: CiCase) => ({ value: c.id, keywords: `${c.title} ${c.repo} ${c.id}`, render: <CaseRow c={c} /> });
    const bySource = new Map<string, CiCase[]>();
    for (const c of list) {
      const k = c.source_type ?? "cases";
      bySource.set(k, [...(bySource.get(k) ?? []), c]);
    }
    return [
      { heading: "Demo cases", options: DEMO_CI_CASES.map((id) => list.find((c) => c.id === id)).filter((c): c is CiCase => !!c).map(option) },
      ...Array.from(bySource, ([k, cs]) => ({ heading: `${k} (${cs.length})`, options: cs.map(option) })),
    ];
  }, [cases]);

  const selected = cases?.find((c) => c.id === caseId);
  const urlValid = RUN_URL.test(url.trim());

  if (isPending) return <Skeleton className="h-48 w-full" />;
  if (isError) return <p className="text-sm text-destructive">Could not load CI cases: {error.message}</p>;

  return (
    <form
      className="space-y-5"
      onSubmit={(e) => {
        e.preventDefault();
        if (mode === "case" && caseId) launch({ kind: "ci_case", body: { case_id: caseId } });
        if (mode === "url" && urlValid) launch({ kind: "ci_url", body: { run_url: url.trim() } });
      }}
    >
      <Field n={1} label="Failure source">
        <RadioGroup value={mode} onValueChange={(v) => setMode(v as "case" | "url")} className="gap-2">
          <Label className="flex items-start gap-3 rounded-md border p-3 font-normal has-[[data-state=checked]]:border-foreground/40">
            <RadioGroupItem value="case" className="mt-0.5" />
            <span>
              <span className="block text-sm font-medium">Corpus case</span>
              <span className="block text-xs text-muted-foreground">
                A real failed workflow run from the benchmark corpus, with its log stored locally.
              </span>
            </span>
          </Label>
          <Label className="flex items-start gap-3 rounded-md border p-3 font-normal has-[[data-state=checked]]:border-foreground/40">
            <RadioGroupItem value="url" className="mt-0.5" disabled={!githubReady} />
            <span>
              <span className="block text-sm font-medium">Live GitHub run</span>
              <span className="block text-xs text-muted-foreground">
                {githubReady
                  ? "Fetches the run and its logs from GitHub now."
                  : "Needs GITHUB_TOKEN on the API."}
              </span>
            </span>
          </Label>
        </RadioGroup>
      </Field>

      {mode === "case" ? (
        <Field
          n={2}
          label="Case"
          htmlFor="ci-case"
          hint={`${cases.length} cases. Their human labels stay hidden until after the decision.`}
        >
          <Picker
            id="ci-case"
            groups={groups}
            value={caseId}
            onChange={setCaseId}
            placeholder="Choose a failed CI run"
            searchPlaceholder="Search by repo, title or id"
            renderValue={() => (selected ? <CaseRow c={selected} /> : caseId)}
          />
        </Field>
      ) : (
        <Field n={2} label="Run URL" htmlFor="ci-url" hint="https://github.com/<owner>/<repo>/actions/runs/<id>">
          <Input
            id="ci-url"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="https://github.com/owner/repo/actions/runs/123"
            className="font-mono text-xs"
            aria-invalid={url.length > 0 && !urlValid}
          />
        </Field>
      )}

      <RunFooter
        label="Triage CI run"
        disabled={mode === "case" ? !caseId : !urlValid}
        pending={pending}
        elapsed={elapsed}
        error={runError}
        expected={mode === "case" ? "a few seconds" : "5–30 s"}
      />
    </form>
  );
}
