import { FlaskConical } from "lucide-react";

import { PageHeader } from "@/components/page-header";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { CiSection } from "@/pages/benchmarks/ci-section";
import { HealerSection } from "@/pages/benchmarks/healer-section";
import { QaSection } from "@/pages/benchmarks/qa-section";

export function ResultsPage() {
  return (
    <>
      <PageHeader
        title="Results"
        description="Latest benchmark reports from results/, in the story order: QA agent, CI agent, verifier."
      />
      <div className="space-y-6">
        <Alert>
          <FlaskConical />
          <AlertTitle>Offline benchmarks, not inbox runs</AlertTitle>
          <AlertDescription>
            Each report was produced by an evaluation script over a fixed set of cases. These numbers are
            not counted from the runs in the Runs list. Ratios and 95% Wilson intervals are shown as the
            report gives them.
          </AlertDescription>
        </Alert>
        <QaSection />
        <CiSection />
        <HealerSection />
      </div>
    </>
  );
}
