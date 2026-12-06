import "@git-diff-view/react/styles/diff-view-pure.css";

import { DiffModeEnum, DiffView } from "@git-diff-view/react";
import { Columns2, Rows3 } from "lucide-react";
import { useState } from "react";

import { useTheme } from "@/components/theme-provider";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";

/** File name from the first `+++` (or `---`) header line of a unified diff. */
function fileName(diff: string): string {
  const line = diff.split("\n").find((l) => l.startsWith("+++ ")) ?? diff.split("\n").find((l) => l.startsWith("--- "));
  return (line?.slice(4).trim() ?? "patch").replace(/^[ab]\//, "");
}

function lang(name: string): string {
  if (name.endsWith(".ts")) return "typescript";
  if (name.endsWith(".yaml") || name.endsWith(".yml")) return "yaml";
  return "plaintext";
}

export function PatchDiff({ diff }: { diff: string }) {
  const { resolvedTheme } = useTheme();
  const [mode, setMode] = useState<"unified" | "split">("unified");
  if (!diff.trim()) {
    return (
      <div className="rounded-lg border bg-muted/30 px-3 py-4 font-mono text-xs text-muted-foreground">
        No file changes in this patch.
      </div>
    );
  }
  const name = fileName(diff);

  return (
    <div className="overflow-hidden rounded-lg border">
      <div className="flex items-center justify-between gap-2 border-b bg-muted/40 px-3 py-1.5">
        <span className="truncate font-mono text-xs">{name}</span>
        <ToggleGroup
          type="single"
          size="sm"
          value={mode}
          onValueChange={(v) => v && setMode(v as "unified" | "split")}
          aria-label="Diff layout"
        >
          <ToggleGroupItem value="unified" aria-label="Unified" title="Unified">
            <Rows3 />
          </ToggleGroupItem>
          <ToggleGroupItem value="split" aria-label="Split" title="Split">
            <Columns2 />
          </ToggleGroupItem>
        </ToggleGroup>
      </div>
      <div className="overflow-x-auto text-xs">
        <DiffView
          data={{
            oldFile: { fileName: name, fileLang: lang(name) },
            newFile: { fileName: name, fileLang: lang(name) },
            hunks: [diff],
          }}
          diffViewMode={mode === "split" ? DiffModeEnum.Split : DiffModeEnum.Unified}
          diffViewTheme={resolvedTheme}
          diffViewHighlight
          diffViewWrap
          diffViewFontSize={12}
        />
      </div>
    </div>
  );
}
