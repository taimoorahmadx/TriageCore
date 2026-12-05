import { Bot } from "lucide-react";

import { API_MODE } from "@/api/client";
import { useHealth } from "@/api/queries";
import type { Health } from "@/api/types";
import { HoverCard, HoverCardContent, HoverCardTrigger } from "@/components/ui/hover-card";
import { DOT_CLASS, type Tone } from "@/lib/labels";
import { cn } from "@/lib/utils";

interface Check {
  label: string;
  ok: boolean;
  /** What stops working when the check fails. */
  impact: string;
}

function checks(h: Health): Check[] {
  return [
    { label: "Chromium", ok: h.chromium, impact: "QA runs and fix verification" },
    { label: "Groq key", ok: h.groq_key, impact: "live LLM stages (recorded answers still work)" },
    { label: "GitHub token", ok: h.github_token, impact: "triage of a live CI run URL" },
    { label: "Webhook secret", ok: h.webhook_secret, impact: "signed GitHub webhooks" },
    { label: "Slack", ok: h.slack_configured, impact: "sending alerts (previews still work)" },
  ];
}

const LLM_MODE: Record<Health["llm_mode"], string> = {
  live: "LLM calls go to Groq",
  fallback: "Recorded LLM answers first, Groq on a miss",
  replay: "Recorded LLM answers only; a miss escalates",
};

function Dot({ tone }: { tone: Tone }) {
  return <span className={cn("inline-block size-2 shrink-0 rounded-full", DOT_CLASS[tone])} aria-hidden />;
}

export function HealthStrip() {
  const { data, isPending, isError } = useHealth();

  if (isPending) {
    return <span className="text-xs text-muted-foreground">Checking API…</span>;
  }
  if (isError) {
    return (
      <span className="flex items-center gap-2 text-xs font-medium text-destructive" role="status">
        <Dot tone="danger" />
        API unreachable on :8000
      </span>
    );
  }

  const list = checks(data);
  const failing = list.filter((c) => !c.ok);
  const tone: Tone = failing.length === 0 ? "success" : "warning";

  return (
    <div className="flex items-center gap-3 text-xs" role="status">
      <span
        className="flex items-center gap-1.5 rounded-md border px-2 py-1 font-mono"
        title={LLM_MODE[data.llm_mode]}
      >
        <Bot className="size-3.5 text-muted-foreground" aria-hidden />
        llm: {data.llm_mode}
      </span>

      {/* Wide screens: every check inline. */}
      <ul className="hidden items-center gap-3 xl:flex">
        {list.map((c) => (
          <li
            key={c.label}
            className={cn("flex items-center gap-1.5", !c.ok && "text-warning")}
            title={c.ok ? `${c.label}: ready` : `${c.label} missing: affects ${c.impact}`}
          >
            <Dot tone={c.ok ? "success" : "warning"} />
            {c.label}
          </li>
        ))}
      </ul>

      {/* Narrow screens: one summary with the details on hover or focus. */}
      <HoverCard openDelay={100}>
        <HoverCardTrigger asChild>
          <button
            type="button"
            className="flex items-center gap-1.5 rounded-md px-1 py-1 outline-none focus-visible:ring-2 focus-visible:ring-ring xl:hidden"
          >
            <Dot tone={tone} />
            {failing.length === 0 ? "All checks ready" : `${failing.length} not configured`}
          </button>
        </HoverCardTrigger>
        <HoverCardContent align="end" className="w-80 text-xs">
          <ul className="space-y-2">
            {list.map((c) => (
              <li key={c.label} className="flex items-start gap-2">
                <span className="mt-1">
                  <Dot tone={c.ok ? "success" : "warning"} />
                </span>
                <span>
                  <span className="font-medium">{c.label}</span>
                  {!c.ok && <span className="text-muted-foreground"> · affects {c.impact}</span>}
                </span>
              </li>
            ))}
          </ul>
          <p className="mt-3 border-t pt-2 text-muted-foreground">
            {LLM_MODE[data.llm_mode]}. Cache: {data.cache_entries.relocation} relocations,{" "}
            {data.cache_entries.ci_facts} CI fact sets.
            {API_MODE === "mock" && " Values are mock data."}
          </p>
        </HoverCardContent>
      </HoverCard>
    </div>
  );
}
