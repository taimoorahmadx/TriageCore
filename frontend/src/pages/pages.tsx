import { Link } from "react-router";

import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import { Placeholder } from "@/pages/placeholder";

export function ResultsPage() {
  return (
    <>
      <PageHeader
        title="Results"
        description="Benchmark results from results/. These are offline evaluations, not inbox runs."
      />
      <Placeholder checkpoint="C3" />
    </>
  );
}

export function PolicyPage() {
  return (
    <>
      <PageHeader
        title="Policy"
        description="Loss tables and fit status per domain, read from weights.yaml. Read-only."
      />
      <Placeholder checkpoint="C3" />
    </>
  );
}

export function NotFoundPage() {
  return (
    <>
      <PageHeader title="Page not found" />
      <Button asChild variant="outline" size="sm">
        <Link to="/runs">Go to Runs</Link>
      </Button>
    </>
  );
}
