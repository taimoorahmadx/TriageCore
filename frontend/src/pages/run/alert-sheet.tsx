// The alert a run produced: a faithful preview of the Slack message, the PR comment and the check
// run, plus the one outward-facing action in the UI, sending to Slack.
import { Bell, Send } from "lucide-react";
import { Fragment } from "react";
import { toast } from "sonner";

import { ApiError } from "@/api/errors";
import { useAlert, useHealth, useSendAlert } from "@/api/queries";
import type { Alert, AlertRef } from "@/api/types";
import { ToneBadge } from "@/components/status";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { dateTime } from "@/lib/format";
import { useState } from "react";

// ---- Minimal Slack mrkdwn: *bold*, _italic_, `code`, <url|text>, newlines. Text is never HTML. ----

function Mrkdwn({ text }: { text: string }) {
  const tokens = text.split(/(`[^`]+`|\*[^*\n]+\*|_[^_\n]+_|<[^>]+>)/g);
  return (
    <span className="whitespace-pre-wrap">
      {tokens.map((t, i) => {
        if (t.startsWith("`") && t.endsWith("`") && t.length > 1) {
          return (
            <code key={i} className="rounded border bg-muted px-1 font-mono text-[0.85em] text-destructive">
              {t.slice(1, -1)}
            </code>
          );
        }
        if (t.startsWith("*") && t.endsWith("*") && t.length > 1) return <strong key={i}>{t.slice(1, -1)}</strong>;
        if (t.startsWith("_") && t.endsWith("_") && t.length > 1) return <em key={i}>{t.slice(1, -1)}</em>;
        if (t.startsWith("<") && t.endsWith(">")) {
          const [url, label] = t.slice(1, -1).split("|");
          if (/^https?:\/\//i.test(url)) {
            return (
              <a key={i} href={url} className="text-info underline-offset-2 hover:underline" target="_blank" rel="noreferrer">
                {label ?? url}
              </a>
            );
          }
          return <Fragment key={i}>{t}</Fragment>;
        }
        return <Fragment key={i}>{t}</Fragment>;
      })}
    </span>
  );
}

type Text = { type: string; text: string };
type Block = {
  type: string;
  text?: Text;
  fields?: Text[];
  elements?: { type: string; text?: Text | string; url?: string }[];
};

function SlackBlock({ block }: { block: Block }) {
  switch (block.type) {
    case "header":
      return <p className="text-base font-bold">{block.text?.text}</p>;
    case "section":
      return (
        <div className="space-y-2 text-sm">
          {block.text && <Mrkdwn text={block.text.text} />}
          {block.fields && (
            <div className="grid grid-cols-2 gap-x-4 gap-y-2">
              {block.fields.map((f, i) => (
                <Mrkdwn key={i} text={f.text} />
              ))}
            </div>
          )}
        </div>
      );
    case "context":
      return (
        <p className="text-xs text-muted-foreground">
          {block.elements?.map((e, i) => (
            <Mrkdwn key={i} text={typeof e.text === "string" ? e.text : (e.text?.text ?? "")} />
          ))}
        </p>
      );
    case "divider":
      return <hr />;
    case "actions":
      return (
        <div className="flex flex-wrap gap-2">
          {block.elements?.map((e, i) => (
            <Button key={i} variant="outline" size="sm" asChild={!!e.url}>
              {e.url ? (
                <a href={e.url}>{typeof e.text === "string" ? e.text : e.text?.text}</a>
              ) : (
                <span>{typeof e.text === "string" ? e.text : e.text?.text}</span>
              )}
            </Button>
          ))}
        </div>
      );
    default:
      return (
        <pre className="overflow-auto rounded border bg-muted/40 p-2 text-xs">{JSON.stringify(block, null, 2)}</pre>
      );
  }
}

function SlackPreview({ alert }: { alert: Alert }) {
  return (
    <div className="rounded-lg border bg-card p-4">
      <div className="mb-3 flex items-center gap-2">
        <img src="/logo.svg" alt="" className="size-9 rounded-md" />
        <div className="leading-tight">
          <span className="text-sm font-bold">TriageCore</span>
          <span className="ml-1.5 rounded bg-muted px-1 text-[10px] font-medium text-muted-foreground">APP</span>
          <p className="text-xs text-muted-foreground">incoming webhook</p>
        </div>
      </div>
      <div className="space-y-3 border-l-4 border-l-border pl-3">
        {(alert.slack.blocks as Block[]).map((b, i) => (
          <SlackBlock key={i} block={b} />
        ))}
      </div>
    </div>
  );
}

function SendButton({ alert, runId }: { alert: Alert; runId: string }) {
  const { data: health } = useHealth();
  const send = useSendAlert(runId);
  const configured = health?.slack_configured ?? false;

  const trigger = (
    <Button size="sm" disabled={!configured || send.isPending}>
      <Send />
      {send.isPending ? "Sending…" : alert.sent.length > 0 ? "Send again" : "Send to Slack"}
    </Button>
  );

  if (!configured) {
    return (
      <Tooltip>
        <TooltipTrigger asChild>
          <span tabIndex={0}>{trigger}</span>
        </TooltipTrigger>
        <TooltipContent>Slack is not configured: set TRIAGECORE_SLACK_WEBHOOK_URL on the API</TooltipContent>
      </Tooltip>
    );
  }

  return (
    <AlertDialog>
      <AlertDialogTrigger asChild>{trigger}</AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Send this alert to Slack?</AlertDialogTitle>
          <AlertDialogDescription>
            The message in the preview is posted to the channel behind the configured webhook. It cannot
            be unsent from here.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction
            onClick={() =>
              send.mutate(alert.id, {
                onSuccess: () => toast.success("Alert sent to Slack"),
                onError: (e) =>
                  toast.error("Slack did not accept the alert", {
                    description: e instanceof ApiError ? e.detail : e.message,
                  }),
              })
            }
          >
            Send
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

function AlertBody({ alertRef, runId }: { alertRef: AlertRef; runId: string }) {
  const { data: alert, isPending, isError, error } = useAlert(alertRef.id, true);

  if (isPending) return <Skeleton className="h-64 w-full" />;
  if (isError) {
    return <p className="text-sm text-destructive">Could not load the alert: {error.message}</p>;
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <ToneBadge tone={alert.severity === "action_needed" ? "warning" : "info"}>
          {alert.severity === "action_needed" ? "Action needed" : "Info"}
        </ToneBadge>
        <SendButton alert={alert} runId={runId} />
      </div>

      <Tabs defaultValue="slack">
        <TabsList>
          <TabsTrigger value="slack">Slack</TabsTrigger>
          <TabsTrigger value="pr">PR comment</TabsTrigger>
          <TabsTrigger value="check">Check run</TabsTrigger>
        </TabsList>
        <TabsContent value="slack" className="mt-3 space-y-3">
          <SlackPreview alert={alert} />
          <p className="text-xs text-muted-foreground">
            Notification text: <span className="font-mono">{alert.slack.text}</span>
          </p>
        </TabsContent>
        <TabsContent value="pr" className="mt-3 space-y-2">
          <p className="text-xs text-muted-foreground">Preview only. TriageCore does not post to GitHub.</p>
          <pre className="max-h-[60vh] overflow-auto rounded-lg border bg-muted/40 p-3 text-xs whitespace-pre-wrap">
            {alert.pr_comment_markdown}
          </pre>
        </TabsContent>
        <TabsContent value="check" className="mt-3 space-y-2">
          <p className="text-xs text-muted-foreground">Preview only. TriageCore does not create check runs.</p>
          <p className="text-sm">
            Conclusion: <span className="font-mono">{alert.check_run.conclusion}</span>
          </p>
          <pre className="max-h-[60vh] overflow-auto rounded-lg border bg-muted/40 p-3 text-xs whitespace-pre-wrap">
            {alert.check_run.summary_markdown}
          </pre>
        </TabsContent>
      </Tabs>

      <section>
        <h4 className="mb-1 text-xs font-medium text-muted-foreground">Delivery</h4>
        {alert.sent.length === 0 ? (
          <p className="text-sm text-muted-foreground">Not sent.</p>
        ) : (
          <ul className="space-y-1 text-sm">
            {alert.sent.map((s, i) => (
              <li key={i}>
                Sent to {s.channel} · {dateTime(s.at)}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

export function AlertSheet({ alertRef, runId }: { alertRef: AlertRef; runId: string }) {
  const [open, setOpen] = useState(false);
  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger asChild>
        <Button variant="outline" size="sm">
          <Bell />
          Alert
          {alertRef.sent.length > 0 && <span className="text-xs text-muted-foreground">· sent</span>}
        </Button>
      </SheetTrigger>
      <SheetContent className="w-full overflow-y-auto sm:max-w-xl">
        <SheetHeader>
          <SheetTitle>Alert</SheetTitle>
          <SheetDescription className="font-mono">{alertRef.id}</SheetDescription>
        </SheetHeader>
        <div className="px-4 pb-6">{open && <AlertBody alertRef={alertRef} runId={runId} />}</div>
      </SheetContent>
    </Sheet>
  );
}
