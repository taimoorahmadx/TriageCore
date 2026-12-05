// Renders a stage's inputs or outputs exactly as the API returned them: keys stay as they are,
// scalars inline, long text and nested values as preformatted blocks.
import { cn } from "@/lib/utils";

function isScalar(v: unknown): v is string | number | boolean | null {
  return v === null || ["string", "number", "boolean"].includes(typeof v);
}

function Scalar({ value }: { value: string | number | boolean | null }) {
  if (value === null) return <span className="text-muted-foreground">null</span>;
  if (typeof value === "boolean") {
    return <span className={value ? "text-success" : "text-warning"}>{String(value)}</span>;
  }
  if (typeof value === "number") {
    return <span className="tabular-nums">{Number.isInteger(value) ? value : value.toFixed(4)}</span>;
  }
  return <span className="break-all">{value}</span>;
}

function Value({ value }: { value: unknown }) {
  if (isScalar(value) && !(typeof value === "string" && (value.length > 120 || value.includes("\n")))) {
    return <Scalar value={value} />;
  }
  if (Array.isArray(value) && value.length === 0) return <span className="text-muted-foreground">[]</span>;
  if (Array.isArray(value) && value.every((v) => isScalar(v) && String(v).length < 60)) {
    return <span className="break-all">{value.map(String).join(", ")}</span>;
  }
  const text = typeof value === "string" ? value : JSON.stringify(value, null, 2);
  return (
    <pre className="max-h-64 overflow-auto rounded-md border bg-muted/40 p-2 text-xs leading-relaxed whitespace-pre-wrap">
      {text}
    </pre>
  );
}

export function KvView({ data, className }: { data: Record<string, unknown>; className?: string }) {
  const entries = Object.entries(data);
  if (entries.length === 0) return <p className="text-xs text-muted-foreground">none</p>;
  return (
    <dl className={cn("grid grid-cols-[minmax(8rem,auto)_1fr] gap-x-4 gap-y-1.5 font-mono text-xs", className)}>
      {entries.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-muted-foreground">{k}</dt>
          <dd className="min-w-0">
            <Value value={v} />
          </dd>
        </div>
      ))}
    </dl>
  );
}
