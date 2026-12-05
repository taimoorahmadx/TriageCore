import { Loader2, Play } from "lucide-react";

import { ApiError } from "@/api/errors";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";

/** A numbered form row: the number tells the order, the hint says what the field changes. */
export function Field({
  n,
  label,
  htmlFor,
  hint,
  children,
}: {
  n: number;
  label: string;
  htmlFor?: string;
  hint?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <div className="grid gap-x-4 gap-y-2 sm:grid-cols-[10rem_1fr]">
      <Label htmlFor={htmlFor} className="items-start pt-2 sm:justify-start">
        <span className="font-mono text-xs text-muted-foreground">{n}</span>
        {label}
      </Label>
      <div className="min-w-0 space-y-1.5">
        {children}
        {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
      </div>
    </div>
  );
}

export function RunFooter({
  label,
  disabled,
  pending,
  elapsed,
  error,
  expected,
}: {
  label: string;
  disabled: boolean;
  pending: boolean;
  elapsed: number;
  error: Error | null;
  expected: string;
}) {
  return (
    <div className="space-y-3 border-t pt-4">
      {error && (
        <Alert variant="destructive">
          <AlertTitle>The run was not started</AlertTitle>
          <AlertDescription>
            {error instanceof ApiError ? `${error.status}: ${error.detail}` : error.message}
          </AlertDescription>
        </Alert>
      )}
      <div className="flex flex-wrap items-center justify-end gap-3">
        <span className="text-xs text-muted-foreground" aria-live="polite">
          {pending ? `Running · ${elapsed} s` : `Usually takes ${expected}.`}
        </span>
        <Button type="submit" disabled={disabled || pending}>
          {pending ? <Loader2 className="animate-spin" /> : <Play />}
          {label}
        </Button>
      </div>
    </div>
  );
}
