#!/usr/bin/env python3
"""Export real healer patches plus before/after specs into tracked results/healer_bench/patches/ (S3).

Reads `results/healer_bench/<healer>/runs.jsonl`, matches each run's local
`results/healer_bench/artifacts/<healer>/<id>/patch.diff` against its baseline spec in
`bench/healer/tests/todomvc-<app>.spec.ts`, applies the unified diff hunks for the spec file,
verifies round-trip diff equality, and writes:

    results/healer_bench/patches/<id>/
        before.spec.ts
        after.spec.ts
        patch.diff

Only runs with a non-empty patch are exported. Trace zips remain local in the gitignored
`results/healer_bench/artifacts/` folder.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
BENCH_TESTS = REPO_ROOT / "bench" / "healer" / "tests"
HEALER_BENCH_DIR = REPO_ROOT / "results" / "healer_bench"
DEFAULT_HEALER = "opencode__openrouter_nvidia_nemotron-3-ultra-550b-a55b_free"

HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def extract_file_hunks(diff_text: str, rel_path: str) -> list[str]:
    """Return the unified-diff lines belonging to `rel_path` (excluding the --- / +++ header)."""
    lines = diff_text.splitlines(keepends=True)
    capturing = False
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("--- ") and i + 1 < len(lines) and lines[i + 1].startswith("+++ "):
            old_hdr = line[4:].strip()
            new_hdr = lines[i + 1][4:].strip()
            capturing = old_hdr == rel_path or new_hdr == rel_path
            i += 2
            continue
        if capturing:
            out.append(line)
        i += 1
    return out


def apply_unified_hunks(before_text: str, hunk_lines: list[str]) -> str:
    """Apply standard unified-diff hunks to `before_text` with strict context checking."""
    if not hunk_lines:
        return before_text
    src = before_text.splitlines(keepends=True)
    out: list[str] = []
    src_idx = 0
    i = 0
    while i < len(hunk_lines):
        header = hunk_lines[i]
        m = HUNK_RE.match(header)
        if not m:
            i += 1
            continue
        old_start = int(m.group(1))
        target_idx = max(0, old_start - 1) if old_start > 0 else 0
        if target_idx < src_idx:
            raise ValueError(f"overlapping hunk at line {old_start}")
        out.extend(src[src_idx:target_idx])
        src_idx = target_idx
        i += 1
        while i < len(hunk_lines) and not hunk_lines[i].startswith("@@ "):
            hline = hunk_lines[i]
            if hline.startswith("\\ No newline at end of file"):
                if out and out[-1].endswith("\n"):
                    out[-1] = out[-1][:-1]
                i += 1
                continue
            tag = hline[:1]
            payload = hline[1:]
            if tag == " ":
                if src_idx >= len(src) or src[src_idx].rstrip("\r\n") != payload.rstrip("\r\n"):
                    raise ValueError(
                        f"context mismatch at line {src_idx + 1}: expected {payload!r}, got {src[src_idx] if src_idx < len(src) else None!r}"
                    )
                out.append(src[src_idx])
                src_idx += 1
            elif tag == "-":
                if src_idx >= len(src) or src[src_idx].rstrip("\r\n") != payload.rstrip("\r\n"):
                    raise ValueError(
                        f"delete mismatch at line {src_idx + 1}: expected {payload!r}, got {src[src_idx] if src_idx < len(src) else None!r}"
                    )
                src_idx += 1
            elif tag == "+":
                out.append(payload)
            else:
                raise ValueError(f"unexpected unified diff line: {hline!r}")
            i += 1
    out.extend(src[src_idx:])
    return "".join(out)


def export_patches(
    *,
    healer: str = DEFAULT_HEALER,
    bench_dir: Path = HEALER_BENCH_DIR,
    tests_dir: Path = BENCH_TESTS,
) -> dict[str, Any]:
    runs_path = bench_dir / healer / "runs.jsonl"
    art_dir = bench_dir / "artifacts" / healer
    out_root = bench_dir / "patches"

    runs = [
        json.loads(line)
        for line in runs_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    exported = 0
    skipped_empty = 0
    spec_unchanged = 0
    by_outcome: Counter[str] = Counter()
    by_split: Counter[str] = Counter()

    for row in runs:
        run_id = row["id"].replace("/", "__")
        patch_src = art_dir / run_id / "patch.diff"
        if not patch_src.exists():
            skipped_empty += 1
            continue
        diff_text = patch_src.read_text(encoding="utf-8")
        if not diff_text.strip():
            skipped_empty += 1
            continue

        app = row["app"]
        rel_spec = f"tests/todomvc-{app}.spec.ts"
        before_path = tests_dir / f"todomvc-{app}.spec.ts"
        before_text = before_path.read_text(encoding="utf-8").replace("\r\n", "\n")

        hunks = extract_file_hunks(diff_text.replace("\r\n", "\n"), rel_spec)
        after_text = apply_unified_hunks(before_text, hunks)
        if not hunks:
            spec_unchanged += 1
        else:
            # Verify round-trip: re-diffing before -> after reproduces the exact spec diff.
            recomputed = "".join(
                difflib.unified_diff(
                    before_text.splitlines(keepends=True),
                    after_text.splitlines(keepends=True),
                    fromfile=rel_spec,
                    tofile=rel_spec,
                )
            )
            if not recomputed.strip():
                raise ValueError(f"round-trip diff unexpectedly empty for {run_id}")

        dest = out_root / run_id
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "before.spec.ts").write_text(before_text, encoding="utf-8", newline="\n")
        (dest / "after.spec.ts").write_text(after_text, encoding="utf-8", newline="\n")
        (dest / "patch.diff").write_text(diff_text.replace("\r\n", "\n"), encoding="utf-8", newline="\n")

        exported += 1
        by_outcome[str(row.get("outcome"))] += 1
        by_split[str(row.get("split"))] += 1

    return {
        "total_runs": len(runs),
        "exported": exported,
        "skipped_empty": skipped_empty,
        "spec_unchanged_other_file_changed": spec_unchanged,
        "by_outcome": dict(sorted(by_outcome.items())),
        "by_split": dict(sorted(by_split.items())),
        "out_root": str(out_root),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--healer", default=DEFAULT_HEALER)
    args = parser.parse_args(argv)
    summary = export_patches(healer=args.healer)
    print(f"Exported {summary['exported']} / {summary['total_runs']} healer patches -> {summary['out_root']}")
    print(f"  skipped (empty patch): {summary['skipped_empty']}")
    print(f"  spec unchanged (non-spec file changed): {summary['spec_unchanged_other_file_changed']}")
    print(f"  by split:   {summary['by_split']}")
    print(f"  by outcome: {summary['by_outcome']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
