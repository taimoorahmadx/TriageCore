// The run's stages laid out in the four zones of the proposal architecture diagram (contract
// section 1). Stages keep their execution number, so grouping by zone never hides the real order.
import { ChevronRight } from "lucide-react";
import { useState } from "react";

import type { Stage, Zone } from "@/api/types";
import { KvView } from "@/components/kv-view";
import { LlmBadge, StageKindIcon, StageStatusIcon } from "@/components/status";
import { duration } from "@/lib/format";
import { STAGE_KIND } from "@/lib/labels";
import { cn } from "@/lib/utils";

const COLUMNS: { title: string; zones: Zone[] }[] = [
  { title: "Ingestion & data sources", zones: ["ingestion"] },
  { title: "Orchestration & persistence", zones: ["persistence"] },
  { title: "Central decision engine", zones: ["extraction", "engine"] },
  { title: "Remediation", zones: ["remediation"] },
];

function StageCard({
  stage,
  index,
  selected,
  animate,
  onSelect,
}: {
  stage: Stage;
  index: number;
  selected: boolean;
  animate: boolean;
  onSelect: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      style={animate ? { animationDelay: `${index * 180}ms` } : undefined}
      className={cn(
        "w-full rounded-md border bg-card p-2.5 text-left transition-colors hover:border-foreground/30",
        "focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
        stage.status === "failed" && "border-destructive/50 bg-destructive/5",
        stage.status === "skipped" && "border-dashed bg-transparent text-muted-foreground",
        selected && "border-foreground/60 ring-1 ring-foreground/20",
        animate && "animate-in fade-in slide-in-from-left-1 fill-mode-both duration-300",
      )}
    >
      <div className="flex items-center gap-1.5">
        <span className="w-4 font-mono text-[10px] text-muted-foreground tabular-nums">{index + 1}</span>
        <StageKindIcon kind={stage.kind} />
        <span className="min-w-0 flex-1 truncate font-mono text-xs">{stage.name}</span>
        <StageStatusIcon status={stage.status} />
      </div>
      <p className="mt-1 pl-5.5 text-xs leading-snug">{stage.label}</p>
      {(stage.llm || stage.duration_ms !== null) && (
        <div className="mt-1.5 flex flex-wrap items-center gap-1.5 pl-5.5">
          {stage.llm && <LlmBadge llm={stage.llm} />}
          {stage.duration_ms !== null && (
            <span className="font-mono text-[10px] text-muted-foreground">{duration(stage.duration_ms)}</span>
          )}
        </div>
      )}
      {stage.note && stage.status !== "ok" && (
        <p className={cn("mt-1.5 pl-5.5 text-xs", stage.status === "failed" && "text-destructive")}>
          {stage.note}
        </p>
      )}
    </button>
  );
}

function StageDetail({ stage, index }: { stage: Stage; index: number }) {
  return (
    <div className="mt-4 rounded-lg border">
      <div className="flex flex-wrap items-center gap-2 border-b bg-muted/40 px-3 py-2 text-xs">
        <span className="font-mono text-muted-foreground">#{index + 1}</span>
        <span className="font-mono font-medium">{stage.name}</span>
        <span className="text-muted-foreground">
          {STAGE_KIND[stage.kind]?.label} · {stage.zone} · {stage.status}
          {stage.duration_ms !== null && ` · ${duration(stage.duration_ms)}`}
        </span>
        {stage.llm && (
          <span className="font-mono text-muted-foreground">
            · model {stage.llm.model} ({stage.llm.source})
          </span>
        )}
      </div>
      {stage.note && <p className="border-b px-3 py-2 text-xs">{stage.note}</p>}
      <div className="grid gap-4 p-3 md:grid-cols-2">
        <section>
          <h4 className="mb-2 text-xs font-medium text-muted-foreground">Inputs</h4>
          <KvView data={stage.inputs} />
        </section>
        <section>
          <h4 className="mb-2 text-xs font-medium text-muted-foreground">Outputs</h4>
          <KvView data={stage.outputs} />
        </section>
      </div>
    </div>
  );
}

export function PipelineView({ stages, animate }: { stages: Stage[]; animate: boolean }) {
  const firstFailed = stages.findIndex((s) => s.status === "failed");
  const [selected, setSelected] = useState<number | null>(firstFailed >= 0 ? firstFailed : null);
  const indexed = stages.map((stage, index) => ({ stage, index }));

  return (
    <div>
      <div className="grid gap-2 lg:grid-cols-[1fr_auto_1fr_auto_1fr_auto_1fr]">
        {COLUMNS.map((col, ci) => {
          const items = indexed.filter(({ stage }) => col.zones.includes(stage.zone));
          return (
            <div key={col.title} className="contents">
              {ci > 0 && (
                <ChevronRight className="hidden size-4 self-center text-muted-foreground lg:block" aria-hidden />
              )}
              <section className="rounded-lg bg-muted/40 p-2">
                <h4 className="mb-2 px-1 text-[11px] font-medium tracking-wide text-muted-foreground uppercase">
                  {col.title}
                </h4>
                <div className="space-y-2">
                  {items.length === 0 && <p className="px-1 text-xs text-muted-foreground">No stages</p>}
                  {items.map(({ stage, index }) => (
                    <StageCard
                      key={index}
                      stage={stage}
                      index={index}
                      animate={animate}
                      selected={selected === index}
                      onSelect={() => setSelected(selected === index ? null : index)}
                    />
                  ))}
                </div>
              </section>
            </div>
          );
        })}
      </div>
      {selected !== null && stages[selected] ? (
        <StageDetail stage={stages[selected]} index={selected} />
      ) : (
        <p className="mt-3 text-xs text-muted-foreground">Select a stage to see its inputs and outputs.</p>
      )}
    </div>
  );
}
