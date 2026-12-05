import {
  createSortedRowModel,
  flexRender,
  rowSortingFeature,
  sortFn_basic,
  sortFn_datetime,
  tableFeatures,
  useTable,
  type ColumnDef,
} from "@tanstack/react-table";
import { ArrowDown, ArrowUp, Inbox, Play, RotateCw, Search } from "lucide-react";
import { useEffect, useMemo, useRef } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { toast } from "sonner";

import { useRuns } from "@/api/queries";
import type { Run, RunOutcome, Source } from "@/api/types";
import { PageHeader } from "@/components/page-header";
import { OutcomeBadge, SourceIcon } from "@/components/status";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { dateTime, duration, shortSha, timeAgo } from "@/lib/format";
import { OUTCOME, SOURCE } from "@/lib/labels";

const SOURCES: Source[] = ["qa", "ci", "fix_gate"];

/** The line under a run's title: what was triaged, in the user's terms. */
function subjectLine(run: Run): string {
  const s = run.subject;
  const parts: string[] = [];
  if (run.source === "ci") {
    if (s.branch) parts.push(s.branch);
    if (s.head_sha) parts.push(shortSha(s.head_sha));
  } else if (s.app) {
    parts.push(s.app);
  }
  if (s.spec_name) parts.push(s.spec_name);
  const m = run.demo.mutant;
  if (m) parts.push(`mutant ${m.step}/${m.operator}`);
  if (run.demo.healer_run_id && !m) parts.push(`healer run ${run.demo.healer_run_id}`);
  return parts.join(" · ");
}

/** Decisions the engine handed to a human. Steps that never ran (after an earlier escalation) do not count. */
function escalations(run: Run): number {
  return run.decisions.filter(
    (d) => (d.status === "triaged" || d.status === "error") && d.recommended_action === "escalate",
  ).length;
}

// TanStack Table v9: features (and the sort functions they use) are registered explicitly.
const features = tableFeatures({
  rowSortingFeature,
  sortedRowModel: createSortedRowModel(),
  sortFns: { datetime: sortFn_datetime, basic: sortFn_basic },
});

const columns: ColumnDef<typeof features, Run>[] = [
  {
    id: "run",
    header: "Run",
    enableSorting: false,
    cell: ({ row }) => {
      const run = row.original;
      return (
        <div className="flex min-w-0 items-center gap-3">
          <SourceIcon source={run.source} />
          <div className="min-w-0">
            <div className="truncate font-medium">{run.title}</div>
            <div className="truncate font-mono text-xs text-muted-foreground">
              {subjectLine(run) || run.id}
            </div>
          </div>
        </div>
      );
    },
  },
  {
    id: "outcome",
    header: "Outcome",
    enableSorting: false,
    cell: ({ row }) => <OutcomeBadge outcome={row.original.outcome} />,
  },
  {
    id: "escalated",
    header: () => <span title="Decisions handed to a human">Escalated</span>,
    enableSorting: false,
    cell: ({ row }) => {
      const n = escalations(row.original);
      const total = row.original.decisions.length;
      if (n === 0) return <span className="text-muted-foreground">–</span>;
      return (
        <span className="tabular-nums">
          {n}
          {total > 1 && <span className="text-muted-foreground"> / {total}</span>}
        </span>
      );
    },
  },
  {
    id: "trigger",
    header: "Trigger",
    enableSorting: false,
    cell: ({ row }) => <span className="font-mono text-xs">{row.original.trigger}</span>,
  },
  {
    id: "created_at",
    accessorKey: "created_at",
    header: "Started",
    sortFn: "datetime",
    cell: ({ row }) => (
      <span className="whitespace-nowrap tabular-nums" title={dateTime(row.original.created_at)}>
        {timeAgo(row.original.created_at)}
      </span>
    ),
  },
  {
    id: "duration_ms",
    accessorKey: "duration_ms",
    header: "Duration",
    sortFn: "basic",
    cell: ({ row }) => (
      <span className="whitespace-nowrap tabular-nums text-muted-foreground">
        {duration(row.original.duration_ms)}
      </span>
    ),
  },
];

/** Toast once for each run that arrives while the inbox is open (webhook, CLI or another tab). */
function useArrivalToasts(runs: Run[] | undefined) {
  const seen = useRef<Set<string> | null>(null);
  const navigate = useNavigate();
  useEffect(() => {
    if (!runs) return;
    if (seen.current === null) {
      seen.current = new Set(runs.map((r) => r.id));
      return;
    }
    for (const run of runs) {
      if (seen.current.has(run.id)) continue;
      seen.current.add(run.id);
      if (run.trigger === "ui") continue; // started here; the user is already looking at it
      toast(`New ${SOURCE[run.source].long.toLowerCase()} via ${run.trigger}`, {
        description: `${run.title} · ${OUTCOME[run.outcome].label}`,
        action: { label: "Open", onClick: () => navigate(`/runs/${run.id}`) },
      });
    }
  }, [runs, navigate]);
}

export function RunsPage() {
  const [params, setParams] = useSearchParams();
  const source = (params.get("source") as Source | null) ?? undefined;
  const outcome = (params.get("outcome") as RunOutcome | null) ?? undefined;
  const q = params.get("q") ?? "";
  const navigate = useNavigate();

  const { data, isPending, isError, error, refetch, isFetching } = useRuns();
  useArrivalToasts(data);

  const setParam = (key: string, value: string | undefined) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };

  const counts = useMemo(() => {
    const c: Partial<Record<RunOutcome, number>> = {};
    for (const r of data ?? []) {
      if (source && r.source !== source) continue;
      c[r.outcome] = (c[r.outcome] ?? 0) + 1;
    }
    return c;
  }, [data, source]);

  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return (data ?? []).filter(
      (r) =>
        (!source || r.source === source) &&
        (!outcome || r.outcome === outcome) &&
        (!needle ||
          r.title.toLowerCase().includes(needle) ||
          subjectLine(r).toLowerCase().includes(needle) ||
          r.id.startsWith(needle)),
    );
  }, [data, source, outcome, q]);

  const table = useTable({ features, data: rows, columns, getRowId: (r) => r.id });

  const filtered = !!(source || outcome || q);

  return (
    <>
      <PageHeader
        title="Runs"
        description="Triaged QA flows, CI runs and fix verifications, newest first."
        actions={
          <Button asChild size="sm">
            <Link to="/new">
              <Play />
              New run
            </Link>
          </Button>
        }
      />

      <div className="mb-3 flex flex-wrap items-center gap-2">
        <ToggleGroup
          type="single"
          variant="outline"
          size="sm"
          value={source ?? "all"}
          onValueChange={(v) => setParam("source", v && v !== "all" ? v : undefined)}
          aria-label="Filter by source"
        >
          <ToggleGroupItem value="all">All</ToggleGroupItem>
          {SOURCES.map((s) => (
            <ToggleGroupItem key={s} value={s} className="gap-1.5">
              <SourceIcon source={s} className="size-3.5" />
              {SOURCE[s].label}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>

        <Select
          value={outcome ?? "any"}
          onValueChange={(v) => setParam("outcome", v === "any" ? undefined : v)}
        >
          <SelectTrigger size="sm" className="w-48" aria-label="Filter by outcome">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="any">Any outcome</SelectItem>
            {(Object.keys(OUTCOME) as RunOutcome[]).map((o) => (
              <SelectItem key={o} value={o}>
                <span className="flex w-full justify-between gap-4">
                  {OUTCOME[o].label}
                  <span className="tabular-nums text-muted-foreground">{counts[o] ?? 0}</span>
                </span>
              </SelectItem>
            ))}
          </SelectContent>
        </Select>

        <div className="relative w-full sm:w-64">
          <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={q}
            onChange={(e) => setParam("q", e.target.value || undefined)}
            placeholder="Filter by title, app, repo or id"
            className="h-8 pl-8"
            aria-label="Filter runs"
          />
        </div>

        {filtered && (
          <Button variant="ghost" size="sm" onClick={() => setParams({}, { replace: true })}>
            Clear filters
          </Button>
        )}

        <span className="ml-auto flex items-center gap-1.5 text-xs text-muted-foreground">
          <RotateCw className={isFetching ? "size-3 animate-spin" : "size-3"} aria-hidden />
          {data ? `${rows.length} of ${data.length} runs` : ""}
        </span>
      </div>

      {isError ? (
        <Alert variant="destructive">
          <AlertTitle>Could not load runs</AlertTitle>
          <AlertDescription>
            <p>{error.message}</p>
            <Button variant="outline" size="sm" className="mt-2" onClick={() => refetch()}>
              Retry
            </Button>
          </AlertDescription>
        </Alert>
      ) : (
        <div className="overflow-hidden rounded-lg border">
          <Table>
            <TableHeader className="bg-muted/40">
              {table.getHeaderGroups().map((hg) => (
                <TableRow key={hg.id}>
                  {hg.headers.map((h) => {
                    const sortable = h.column.getCanSort();
                    const dir = h.column.getIsSorted();
                    return (
                      <TableHead key={h.id} className={h.id === "run" ? "w-[45%]" : undefined}>
                        {sortable ? (
                          <button
                            type="button"
                            className="inline-flex items-center gap-1 hover:text-foreground"
                            onClick={h.column.getToggleSortingHandler()}
                          >
                            {flexRender(h.column.columnDef.header, h.getContext())}
                            {dir === "asc" && <ArrowUp className="size-3" />}
                            {dir === "desc" && <ArrowDown className="size-3" />}
                          </button>
                        ) : (
                          flexRender(h.column.columnDef.header, h.getContext())
                        )}
                      </TableHead>
                    );
                  })}
                </TableRow>
              ))}
            </TableHeader>
            <TableBody>
              {isPending &&
                Array.from({ length: 5 }, (_, i) => (
                  <TableRow key={i}>
                    {columns.map((_, j) => (
                      <TableCell key={j}>
                        <Skeleton className={j === 0 ? "h-8 w-72" : "h-4 w-16"} />
                      </TableCell>
                    ))}
                  </TableRow>
                ))}
              {table.getRowModel().rows.map((row) => (
                <TableRow
                  key={row.id}
                  tabIndex={0}
                  className="cursor-pointer focus-visible:bg-muted/60 focus-visible:outline-none"
                  onClick={() => navigate(`/runs/${row.original.id}`)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") navigate(`/runs/${row.original.id}`);
                    if (e.key === "ArrowDown") (e.currentTarget.nextElementSibling as HTMLElement | null)?.focus();
                    if (e.key === "ArrowUp") (e.currentTarget.previousElementSibling as HTMLElement | null)?.focus();
                  }}
                >
                  {row.getAllCells().map((cell) => (
                    <TableCell key={cell.id} className="py-2.5">
                      {flexRender(cell.column.columnDef.cell, cell.getContext())}
                    </TableCell>
                  ))}
                </TableRow>
              ))}
            </TableBody>
          </Table>

          {data && rows.length === 0 && (
            <Empty className="rounded-none border-t">
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <Inbox />
                </EmptyMedia>
                <EmptyTitle>{filtered ? "No runs match these filters" : "No runs yet"}</EmptyTitle>
                <EmptyDescription>
                  {filtered
                    ? "Change or clear the filters to see more runs."
                    : "Runs started here, from the CLI or by a GitHub webhook appear in this list."}
                </EmptyDescription>
              </EmptyHeader>
              <EmptyContent>
                {filtered ? (
                  <Button variant="outline" size="sm" onClick={() => setParams({}, { replace: true })}>
                    Clear filters
                  </Button>
                ) : (
                  <Button asChild size="sm">
                    <Link to="/new">Start a run</Link>
                  </Button>
                )}
              </EmptyContent>
            </Empty>
          )}
        </div>
      )}
    </>
  );
}
