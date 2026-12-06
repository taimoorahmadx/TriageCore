import { Braces, Copy, ExternalLink, Eye, EyeOff, Link2, MoreHorizontal } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useLocation, useParams, useSearchParams } from "react-router";
import { toast } from "sonner";

import { ApiError } from "@/api/errors";
import { useRun } from "@/api/queries";
import type { Decision, Run } from "@/api/types";
import { ActionBadge, DecisionIcon, OutcomeBadge, SourceIcon } from "@/components/status";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Kbd } from "@/components/ui/kbd";
import { Skeleton } from "@/components/ui/skeleton";
import { dateTime, duration, shortSha } from "@/lib/format";
import { SOURCE } from "@/lib/labels";
import { cn } from "@/lib/utils";
import { AlertSheet } from "@/pages/run/alert-sheet";
import { DecisionPanel } from "@/pages/run/decision-panel";

const needsAttention = (d: Decision) => d.status === "triaged" || d.status === "error";

function Meta({ run }: { run: Run }) {
  const s = run.subject;
  const items: React.ReactNode[] = [
    SOURCE[run.source].long,
    `via ${run.trigger}`,
    <span key="t" title={run.created_at}>{dateTime(run.created_at)}</span>,
    duration(run.duration_ms),
  ];
  if (s.app) items.push(<span key="app" className="font-mono">{s.flow_id ? `${s.app} · ${s.flow_id}` : s.app}</span>);
  if (s.repo) {
    items.push(
      s.run_url ? (
        <a key="repo" href={s.run_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-mono hover:text-foreground">
          {s.repo}
          <ExternalLink className="size-3" />
        </a>
      ) : (
        <span key="repo" className="font-mono">{s.repo}</span>
      ),
    );
  }
  if (s.branch) items.push(<span key="br" className="font-mono">{s.branch}</span>);
  if (s.head_sha) items.push(<span key="sha" className="font-mono" title={s.head_sha}>{shortSha(s.head_sha)}</span>);
  if (s.spec_name) items.push(<span key="spec" className="font-mono">{s.spec_name}</span>);
  if (run.demo.mutant) {
    const m = run.demo.mutant;
    items.push(<span key="mut" className="font-mono">mutant {m.step}/{m.operator}</span>);
  }
  if (run.demo.healer_run_id) {
    items.push(<span key="heal" className="font-mono">healer run {run.demo.healer_run_id}</span>);
  }
  return (
    <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
      {items.map((it, i) => (
        <span key={i} className="flex items-center gap-2">
          {i > 0 && <span aria-hidden>·</span>}
          {it}
        </span>
      ))}
    </p>
  );
}

function StepList({
  decisions,
  selectedId,
  onSelect,
}: {
  decisions: Decision[];
  selectedId: string;
  onSelect: (id: string) => void;
}) {
  const attention = decisions.filter(needsAttention).length;
  return (
    <nav aria-label="Steps" className="lg:sticky lg:top-16 lg:self-start">
      <div className="mb-2 flex items-center justify-between px-1 text-xs text-muted-foreground">
        <span>
          {decisions.length} steps · {attention} triaged
        </span>
        {attention > 0 && (
          <span className="flex items-center gap-1">
            first triaged <Kbd>F</Kbd>
          </span>
        )}
      </div>
      <ol className="space-y-0.5">
        {decisions.map((d) => (
          <li key={d.id}>
            <button
              type="button"
              onClick={() => onSelect(d.id)}
              aria-current={d.id === selectedId}
              className={cn(
                "flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm transition-colors hover:bg-muted",
                "focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
                d.id === selectedId && "bg-muted font-medium",
                !needsAttention(d) && d.id !== selectedId && "text-muted-foreground",
              )}
            >
              <DecisionIcon decision={d} />
              <span className="min-w-0 flex-1 truncate">{d.title}</span>
              {d.recommended_action !== "pass" && d.status !== "not_run" && (
                <ActionBadge action={d.recommended_action} className="h-5 px-1.5 text-[11px]" />
              )}
            </button>
          </li>
        ))}
      </ol>
    </nav>
  );
}

function redactRunGroundTruth(run: Run): unknown {
  return {
    ...run,
    demo: {
      ...run.demo,
      mutant: run.demo.mutant
        ? {
            ...run.demo.mutant,
            label: "[hidden until revealed]",
            expected_cause: "[hidden until revealed]",
          }
        : null,
    },
    decisions: run.decisions.map((d) => ({
      ...d,
      ground_truth: d.ground_truth ? "[hidden until revealed]" : null,
    })),
  };
}

function RunMenu({ run }: { run: Run }) {
  const [json, setJson] = useState(false);
  const [showTruth, setShowTruth] = useState(false);
  const copy = (text: string, what: string) => {
    void navigator.clipboard.writeText(text);
    toast(`${what} copied`);
  };
  const displayJson = useMemo(
    () => JSON.stringify(showTruth ? run : redactRunGroundTruth(run), null, 2),
    [run, showTruth],
  );
  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="outline" size="icon" className="size-8" aria-label="More actions">
            <MoreHorizontal />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuItem onSelect={() => copy(run.id, "Run id")}>
            <Copy />
            Copy run id
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={() => copy(window.location.href, "Link")}>
            <Link2 />
            Copy link
          </DropdownMenuItem>
          <DropdownMenuItem
            onSelect={() => {
              setShowTruth(false);
              setJson(true);
            }}
          >
            <Braces />
            View raw JSON
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <Dialog open={json} onOpenChange={setJson}>
        <DialogContent className="max-h-[85vh] sm:max-w-3xl">
          <DialogHeader>
            <div className="flex flex-wrap items-center justify-between gap-2 pr-6">
              <div>
                <DialogTitle>Run JSON</DialogTitle>
                <DialogDescription className="font-mono">GET /api/runs/{run.id}</DialogDescription>
              </div>
              <Button variant="outline" size="sm" onClick={() => setShowTruth((s) => !s)}>
                {showTruth ? <EyeOff /> : <Eye />}
                {showTruth ? "Hide ground truth" : "Show ground truth"}
              </Button>
            </div>
          </DialogHeader>
          <pre className="max-h-[65vh] overflow-auto rounded-md border bg-muted/40 p-3 text-xs">
            {displayJson}
          </pre>
        </DialogContent>
      </Dialog>
    </>
  );
}

export function RunDetailPage() {
  const { runId = "" } = useParams();
  const { data: run, isPending, isError, error } = useRun(runId);
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const fresh = (location.state as { fresh?: boolean } | null)?.fresh === true;

  const defaultId = useMemo(() => {
    if (!run) return "";
    return (run.decisions.find(needsAttention) ?? run.decisions[0])?.id ?? "";
  }, [run]);
  const selectedId = params.get("step") ?? defaultId;
  const decision = run?.decisions.find((d) => d.id === selectedId) ?? run?.decisions[0];

  const select = useCallback(
    (id: string) => {
      const next = new URLSearchParams(params);
      next.set("step", id);
      setParams(next, { replace: true, state: location.state });
    },
    [params, setParams, location.state],
  );

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() !== "f" || e.metaKey || e.ctrlKey || e.altKey) return;
      const t = e.target as HTMLElement;
      if (t.closest("input, textarea, select, [contenteditable=true], [role=dialog], [role=combobox]")) return;
      const first = run?.decisions.find(needsAttention);
      if (first) select(first.id);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [run, select]);

  if (isPending) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-8 w-96" />
        <Skeleton className="h-4 w-[32rem]" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  if (isError) {
    const notFound = error instanceof ApiError && error.status === 404;
    return (
      <Alert variant={notFound ? "default" : "destructive"}>
        <AlertTitle>{notFound ? "Run not found" : "Could not load the run"}</AlertTitle>
        <AlertDescription>
          <p>{notFound ? `No run with id ${runId}.` : error.message}</p>
          <Button asChild variant="outline" size="sm" className="mt-2">
            <Link to="/runs">Back to runs</Link>
          </Button>
        </AlertDescription>
      </Alert>
    );
  }

  const multi = run.decisions.length > 1;

  return (
    <div className="space-y-6">
      <header className="space-y-2">
        <div className="flex flex-wrap items-center gap-3">
          <SourceIcon source={run.source} className="size-5" />
          <h1 className="min-w-0 truncate text-xl font-semibold tracking-tight">{run.title}</h1>
          <OutcomeBadge outcome={run.outcome} />
          <div className="ml-auto flex items-center gap-2">
            {run.alert && <AlertSheet alertRef={run.alert} runId={run.id} />}
            <RunMenu run={run} />
          </div>
        </div>
        <Meta run={run} />
      </header>

      <div className={cn("grid gap-6", multi && "lg:grid-cols-[17rem_1fr]")}>
        {multi && <StepList decisions={run.decisions} selectedId={decision?.id ?? ""} onSelect={select} />}
        {decision && <DecisionPanel decision={decision} source={run.source} animate={fresh} />}
      </div>
    </div>
  );
}
