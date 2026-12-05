import { useEffect, useState } from "react";
import { useNavigate } from "react-router";

import { useStartRun, type StartRun } from "@/api/queries";

/** Seconds since `since` (ms epoch), ticking while it is set. */
function useElapsed(since: number | null): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (since === null) return;
    const id = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(id);
  }, [since]);
  return since === null ? 0 : Math.max(0, Math.floor((now - since) / 1000));
}

/** Starts a run, reports honest progress (elapsed time only) and opens the finished run. */
export function useRunLauncher() {
  const start = useStartRun();
  const navigate = useNavigate();
  const elapsed = useElapsed(start.isPending ? start.submittedAt : null);
  const launch = (req: StartRun) =>
    start.mutate(req, {
      onSuccess: (run) => navigate(`/runs/${run.id}`, { state: { fresh: true } }),
    });
  return { launch, pending: start.isPending, error: start.error, elapsed };
}
