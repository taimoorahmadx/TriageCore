// The engine's numbers (evaluate_detailed() output) shown as data. Nothing here is computed beyond
// scaling bars; values and the chosen action come from the API.
import type { Action, Decision, EngineDetails } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { num, prob } from "@/lib/format";
import { cn } from "@/lib/utils";

function Section({ title, aside, children }: { title: string; aside?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="rounded-lg border p-4">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-sm font-medium">{title}</h3>
        {aside && <span className="text-xs text-muted-foreground">{aside}</span>}
      </div>
      {children}
    </section>
  );
}

function Bar({ fraction, strong }: { fraction: number; strong: boolean }) {
  return (
    <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
      <div
        className={cn("h-full rounded-full", strong ? "bg-foreground" : "bg-muted-foreground/40")}
        style={{ width: `${Math.max(0, Math.min(1, fraction)) * 100}%` }}
      />
    </div>
  );
}

function Posterior({ engine, classification }: { engine: EngineDetails; classification: string | null }) {
  const rows = Object.entries(engine.posterior).sort((a, b) => b[1] - a[1]);
  return (
    <Section title="Cause probabilities" aside="P(cause | evidence)">
      <div className="space-y-2">
        {rows.map(([cause, p]) => (
          <div key={cause} className="grid grid-cols-[9rem_1fr_3.5rem] items-center gap-3 text-sm">
            <span className={cn("truncate font-mono text-xs", cause !== classification && "text-muted-foreground")}>
              {cause}
            </span>
            <Bar fraction={p} strong={cause === classification} />
            <span className="text-right font-mono text-xs tabular-nums">{prob(p)}</span>
          </div>
        ))}
      </div>
      {engine.diagnosis_reliability_reason && (
        <p className="mt-3 text-xs text-warning">Diagnosis unreliable: {engine.diagnosis_reliability_reason}</p>
      )}
    </Section>
  );
}

function ExpectedLoss({ engine, chosen }: { engine: EngineDetails; chosen: Action }) {
  const rows = Object.entries(engine.expected_loss).sort((a, b) => a[1] - b[1]);
  const max = Math.max(...rows.map(([, v]) => v), 1e-9);
  const blocked = Object.entries(engine.blocked);
  return (
    <Section title="Expected loss by action" aside={`risk tier ${engine.risk_tier} · lowest wins`}>
      <div className="space-y-2">
        {rows.map(([action, loss]) => (
          <div key={action} className="grid grid-cols-[9rem_1fr_3.5rem] items-center gap-3">
            <span className="flex items-center gap-1.5 font-mono text-xs">
              <span className={cn(action !== chosen && "text-muted-foreground")}>{action}</span>
              {action === chosen && (
                <Badge variant="outline" className="h-4 px-1 text-[10px]">
                  chosen
                </Badge>
              )}
            </span>
            <Bar fraction={loss / max} strong={action === chosen} />
            <span className="text-right font-mono text-xs tabular-nums">{num(loss)}</span>
          </div>
        ))}
        {blocked.map(([action, reason]) => (
          <div key={action} className="grid grid-cols-[9rem_1fr] items-center gap-3">
            <span className="font-mono text-xs text-muted-foreground line-through">{action}</span>
            <span className="text-xs text-muted-foreground">blocked: {reason}</span>
          </div>
        ))}
      </div>
      {Object.keys(engine.thresholds).length > 0 && (
        <p className="mt-3 font-mono text-xs text-muted-foreground">
          break-even P(cause):{" "}
          {Object.entries(engine.thresholds)
            .map(([a, t]) => `${a} ≥ ${num(t)}`)
            .join(" · ")}
        </p>
      )}
    </Section>
  );
}

/** Background strength for a log-likelihood: likelihood near 1 is strong support. */
function cellStyle(lnP: number): React.CSSProperties {
  const pct = Math.round(Math.exp(lnP) * 22);
  return { backgroundColor: `color-mix(in oklch, var(--info) ${pct}%, transparent)` };
}

function Evidence({ engine }: { engine: EngineDetails }) {
  const groups = Object.keys(engine.group_states);
  const hypotheses = Array.from(
    new Set(Object.values(engine.contributions).flatMap((c) => Object.keys(c))),
  );
  return (
    <Section title="Evidence" aside={`ln P(state | hypothesis) · fit ${num(engine.fit)}`}>
      <div className="overflow-x-auto">
        <Table className="font-mono text-xs">
          <TableHeader>
            <TableRow>
              <TableHead>group</TableHead>
              <TableHead>observed</TableHead>
              {hypotheses.map((h) => (
                <TableHead key={h} className="text-right">
                  {h}
                </TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {groups.map((g) => {
              const state = engine.group_states[g];
              const c = engine.contributions[g];
              const missing = engine.missing_groups.includes(g) || !c;
              const vals = c ? Object.values(c) : [];
              const informative = vals.length > 1 && Math.max(...vals) - Math.min(...vals) >= 1e-6;
              return (
                <TableRow key={g} className={cn(missing && "text-muted-foreground")}>
                  <TableCell>{g}</TableCell>
                  <TableCell>{state ?? "–"}</TableCell>
                  {hypotheses.map((h) => (
                    <TableCell
                      key={h}
                      className="text-right tabular-nums"
                      style={informative && c?.[h] !== undefined ? cellStyle(c[h]) : undefined}
                    >
                      {c?.[h] !== undefined ? num(c[h]) : ""}
                    </TableCell>
                  ))}
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      </div>
      {engine.missing_groups.length > 0 && (
        <p className="mt-2 text-xs text-muted-foreground">
          Not observed, left out of the calculation: {engine.missing_groups.join(", ")}
        </p>
      )}
    </Section>
  );
}

export function EnginePanel({ decision }: { decision: Decision }) {
  const engine = decision.engine;
  if (!engine) {
    return <p className="text-sm text-muted-foreground">The engine did not run for this decision.</p>;
  }
  return (
    <div className="space-y-4">
      <div className="grid gap-4 xl:grid-cols-2">
        <Posterior engine={engine} classification={decision.classification} />
        <ExpectedLoss engine={engine} chosen={decision.recommended_action} />
      </div>
      <Evidence engine={engine} />
    </div>
  );
}
