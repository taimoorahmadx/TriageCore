// Read-only view of the decision policy per domain (endpoint 13, read from weights.yaml): the causes,
// which action fixes which cause, and the loss of each action under each true cause per risk tier.
// The engine picks the action with the lowest expected loss; this page only shows the tables.
import { useState } from "react";

import { usePolicy } from "@/api/queries";
import type { PolicyDomain, RiskTier, Source } from "@/api/types";
import { PageHeader } from "@/components/page-header";
import { ToneBadge } from "@/components/status";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { SOURCE, type Tone } from "@/lib/labels";
import { cn } from "@/lib/utils";

const SOURCES: Source[] = ["qa", "ci", "fix_gate"];
const TIER_ORDER: RiskTier[] = ["low", "medium", "high", "default"];

/** "fitted (ADR 007)" is settled; "preliminary" or "provisional" asks the reader for caution. */
function statusTone(status: string): Tone {
  if (/preliminary|provisional|hand|draft/i.test(status)) return "warning";
  if (/fitted/i.test(status)) return "success";
  return "neutral";
}

function Block({ title, aside, children }: { title: string; aside?: string; children: React.ReactNode }) {
  return (
    <section className="space-y-2">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-sm font-medium">{title}</h2>
        {aside && <span className="text-xs text-muted-foreground">{aside}</span>}
      </div>
      {children}
    </section>
  );
}

function CauseActions({ domain }: { domain: PolicyDomain }) {
  const fixers = (cause: string) =>
    Object.entries(domain.actions)
      .filter(([, causes]) => causes.includes(cause))
      .map(([action]) => action);

  return (
    <div className="overflow-x-auto rounded-md border">
      <Table className="font-mono text-xs">
        <TableHeader className="bg-muted/40">
          <TableRow>
            <TableHead>cause</TableHead>
            <TableHead>action that fixes it</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {domain.causes.map((cause) => {
            const actions = fixers(cause);
            return (
              <TableRow key={cause}>
                <TableCell>{cause}</TableCell>
                <TableCell className={cn(actions.length === 0 && "text-muted-foreground")}>
                  {actions.length ? actions.join(", ") : "none (a human decides)"}
                </TableCell>
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
    </div>
  );
}

function LossGrid({ table, causes }: { table: Record<string, Record<string, number>>; causes: string[] }) {
  const max = Math.max(1, ...Object.values(table).flatMap((row) => Object.values(row)));
  return (
    <div className="overflow-x-auto rounded-md border">
      <Table className="font-mono text-xs">
        <TableHeader className="bg-muted/40">
          <TableRow>
            <TableHead>action \ true cause</TableHead>
            {causes.map((c) => (
              <TableHead key={c} className="text-right">
                {c}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {Object.entries(table).map(([action, row]) => (
            <TableRow key={action}>
              <TableCell>{action}</TableCell>
              {causes.map((c) => {
                const v = row[c];
                return (
                  <TableCell
                    key={c}
                    className={cn("text-right tabular-nums", v === 0 && "text-muted-foreground")}
                    style={
                      v
                        ? { backgroundColor: `color-mix(in oklch, var(--foreground) ${Math.round((v / max) * 14)}%, transparent)` }
                        : undefined
                    }
                  >
                    {v === undefined ? "–" : v}
                  </TableCell>
                );
              })}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

function DomainView({ domain }: { domain: PolicyDomain }) {
  const tiers = TIER_ORDER.filter((t) => domain.loss[t]);
  const [chosen, setTier] = useState<RiskTier>(tiers[0] ?? "default");
  const tier = domain.loss[chosen] ? chosen : tiers[0];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-sm">
        <span className="flex items-center gap-2">
          <span className="text-muted-foreground">Weights</span>
          <ToneBadge tone={statusTone(domain.status)}>{domain.status}</ToneBadge>
        </span>
        <span className="flex items-center gap-2">
          <span className="text-muted-foreground">Unknown-pattern floor</span>
          <span className="font-mono tabular-nums">{domain.unknown_pattern_floor}</span>
        </span>
      </div>

      <Block title="Causes and actions" aside="Any cause can always be escalated to a human.">
        <CauseActions domain={domain} />
      </Block>

      <Block
        title="Loss of each action under each true cause"
        aside="The engine picks the action with the lowest expected loss."
      >
        {tiers.length > 1 && (
          <ToggleGroup
            type="single"
            variant="outline"
            size="sm"
            value={tier}
            onValueChange={(v) => v && setTier(v as RiskTier)}
            aria-label="Risk tier"
          >
            {tiers.map((t) => (
              <ToggleGroupItem key={t} value={t} className="font-mono text-xs">
                risk: {t}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
        )}
        {tier && <LossGrid table={domain.loss[tier]} causes={domain.causes} />}
        {tiers.length === 1 && (
          <p className="font-mono text-xs text-muted-foreground">One tier: {tiers[0]}</p>
        )}
      </Block>
    </div>
  );
}

export function PolicyPage() {
  const { data, isPending, isError, error, refetch } = usePolicy();
  const sources = SOURCES.filter((s) => data?.domains[s]);

  return (
    <>
      <PageHeader
        title="Policy"
        description="Loss tables and fit status per domain, read from weights.yaml. Read-only."
      />
      {isPending ? (
        <div className="space-y-3">
          <Skeleton className="h-8 w-72" />
          <Skeleton className="h-40 w-full" />
        </div>
      ) : isError ? (
        <Alert variant="destructive">
          <AlertTitle>Could not load the policy</AlertTitle>
          <AlertDescription>
            <p>{error.message}</p>
            <Button variant="outline" size="sm" className="mt-2" onClick={() => refetch()}>
              Retry
            </Button>
          </AlertDescription>
        </Alert>
      ) : (
        <Tabs defaultValue={sources[0]}>
          <TabsList>
            {sources.map((s) => {
              const Icon = SOURCE[s].icon;
              return (
                <TabsTrigger key={s} value={s}>
                  <Icon />
                  {SOURCE[s].long}
                </TabsTrigger>
              );
            })}
          </TabsList>
          {sources.map((s) => (
            <TabsContent key={s} value={s} className="pt-4">
              <DomainView domain={data.domains[s]} />
            </TabsContent>
          ))}
        </Tabs>
      )}
      <p className="mt-8 border-t pt-3 font-mono text-xs text-muted-foreground">
        Source: src/core/weights.yaml via GET /api/policy
      </p>
    </>
  );
}
