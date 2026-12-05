import { useSearchParams } from "react-router";

import { PageHeader } from "@/components/page-header";
import { SourceIcon } from "@/components/status";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { CiForm } from "@/pages/new-run/ci-form";
import { QaForm } from "@/pages/new-run/qa-form";
import { VerifyForm } from "@/pages/new-run/verify-form";

const TABS = [
  { id: "qa", label: "QA flow", source: "qa", form: QaForm,
    blurb: "Run the TodoMVC journey in Chromium. A failing step is triaged: heal, flag or escalate." },
  { id: "ci", label: "CI run", source: "ci", form: CiForm,
    blurb: "Triage a failed GitHub Actions run from its logs and recent commits: rerun, auto-fix or escalate." },
  { id: "verify", label: "Verify a fix", source: "fix_gate", form: VerifyForm,
    blurb: "Re-run a test fix written by an AI healer and decide whether to accept it, reject it or escalate." },
] as const;

export function NewRunPage() {
  const [params, setParams] = useSearchParams();
  const tab = TABS.find((t) => t.id === params.get("tab")) ?? TABS[0];

  return (
    <div className="max-w-3xl">
      <PageHeader title="New run" />
      <Tabs value={tab.id} onValueChange={(v) => setParams({ tab: v }, { replace: true })}>
        <TabsList>
          {TABS.map((t) => (
            <TabsTrigger key={t.id} value={t.id} className="gap-1.5">
              <SourceIcon source={t.source} className="size-3.5" />
              {t.label}
            </TabsTrigger>
          ))}
        </TabsList>
        {TABS.map((t) => (
          <TabsContent key={t.id} value={t.id} className="mt-4 rounded-lg border p-5">
            <p className="mb-5 text-sm text-muted-foreground">{t.blurb}</p>
            <t.form />
          </TabsContent>
        ))}
      </Tabs>
    </div>
  );
}
