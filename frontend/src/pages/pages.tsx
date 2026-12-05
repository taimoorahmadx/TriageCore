import { Link } from "react-router";

import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";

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
