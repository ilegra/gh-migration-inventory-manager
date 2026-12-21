"""Reconcile Implementation Sub-Issue checkboxes against Impl-Task git trailers."""

from __future__ import annotations

import argparse
import json
import re
import subprocess  # nosec B404
import sys
from pathlib import Path
from typing import Any

from scripts.implementation.validate_plan import extract_plan_json, parse_plan_dict

_CHECKBOX_RE = re.compile(
    r"^(?P<prefix>-\s*\[)(?P<mark>[ xX])(?P<mid>\]\s*`(?P<id>[TF][0-9]+)`)"
    r"(?P<rest>.*?)(?P<commit_suffix>\s+[—-]\s+commit\s+`[0-9a-fA-F]{7,40}`)?\s*$"
)
_GIT_LOG_FORMAT = "%H%x1f%(trailers:key=Impl-Task,valueonly,separator=,)%x1e"


def extract_task_commits(git_log_output: str) -> dict[str, str]:
    """Parse git log output into a mapping of task ID -> full commit SHA."""
    task_commits: dict[str, str] = {}
    for record in git_log_output.split("\x1e"):
        cleaned = record.strip()
        if not cleaned or "\x1f" not in cleaned:
            continue
        sha, raw_trailers = cleaned.split("\x1f", maxsplit=1)
        sha = sha.strip()
        if not sha:
            continue
        for token in raw_trailers.split(","):
            task_id = token.strip()
            if task_id and task_id not in task_commits:
                task_commits[task_id] = sha
    return task_commits


def _compute_wave_progress(
    markdown_body: str, task_commits: dict[str, str]
) -> tuple[list[str], int | None]:
    """Compute remaining task IDs and next incomplete wave from embedded DAG."""
    try:
        plan = parse_plan_dict(json.loads(extract_plan_json(markdown_body)))
    except (ValueError, json.JSONDecodeError):
        return ([], None)

    remaining = [t.id for t in plan.tasks if t.id not in task_commits]
    remaining_waves = sorted({t.wave for t in plan.tasks if t.id not in task_commits})
    next_wave = remaining_waves[0] if remaining_waves else None
    return (remaining, next_wave)


def reconcile_checkboxes(
    markdown_body: str, task_commits: dict[str, str]
) -> tuple[str, dict[str, Any]]:
    """Sync Markdown task checkboxes strictly against verified git commit trailers."""
    checked: list[str] = []
    unchecked: list[str] = []
    unchanged: list[str] = []
    seen_ids: set[str] = set()
    updated_lines: list[str] = []

    for line in markdown_body.splitlines():
        match = _CHECKBOX_RE.match(line)
        if not match:
            updated_lines.append(line)
            continue

        task_id = match.group("id")
        seen_ids.add(task_id)
        old_mark = match.group("mark").lower()
        rest = match.group("rest") or ""

        if task_id in task_commits:
            short_sha = task_commits[task_id][:7]
            new_line = (
                f"{match.group('prefix')}x{match.group('mid')}"
                f"{rest} — commit `{short_sha}`"
            )
            if old_mark != "x" or new_line != line:
                checked.append(task_id)
            else:
                unchanged.append(task_id)
            updated_lines.append(new_line)
        else:
            new_line = f"{match.group('prefix')} {match.group('mid')}{rest}"
            if old_mark == "x" or new_line != line:
                unchecked.append(task_id)
            else:
                unchanged.append(task_id)
            updated_lines.append(new_line)

    updated_body = "\n".join(updated_lines)
    if markdown_body.endswith("\n"):
        updated_body += "\n"

    dag_remaining, next_wave = _compute_wave_progress(markdown_body, task_commits)
    checkbox_remaining = sorted(tid for tid in seen_ids if tid not in task_commits)
    remaining_tasks = (
        dag_remaining
        if dag_remaining or next_wave is not None
        else (checkbox_remaining)
    )
    all_tasks_complete = len(remaining_tasks) == 0 and (
        len(seen_ids) > 0 or len(task_commits) > 0
    )

    report: dict[str, Any] = {
        "checked": checked,
        "unchecked": unchecked,
        "unchanged": unchanged,
        "remaining_tasks": remaining_tasks,
        "next_wave": next_wave,
        "all_tasks_complete": all_tasks_complete,
        "in_sync": len(checked) == 0 and len(unchecked) == 0,
    }
    return (updated_body, report)


def _read_git_log(base_ref: str, head_ref: str) -> str:
    rev_range = f"{base_ref}..{head_ref}" if base_ref else head_ref
    result = subprocess.run(  # nosec B603, B607
        ["git", "log", f"--format={_GIT_LOG_FORMAT}", rev_range],
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"git log failed for {rev_range}: {result.stderr.strip()}")
    return result.stdout


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for reconciling task checkboxes against git trailers."""
    parser = argparse.ArgumentParser(
        description="Reconcile Impl Sub-Issue checkboxes with Impl-Task trailers."
    )
    parser.add_argument("--markdown", required=True, help="Path to sub-issue markdown")
    parser.add_argument("--base-ref", default="", help="Base git ref (optional)")
    parser.add_argument("--head-ref", default="HEAD", help="Head git ref")
    parser.add_argument("--out", default="", help="Optional path for updated markdown")
    parser.add_argument(
        "--json-out", default="", help="Optional path for JSON sync report"
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Exit non-zero if any checkbox disagrees with git history",
    )
    args = parser.parse_args(argv)

    md_path = Path(args.markdown)
    if not md_path.is_file():
        print(f"Markdown file not found: {md_path}", file=sys.stderr)
        return 1

    try:
        git_log = _read_git_log(args.base_ref, args.head_ref)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    task_commits = extract_task_commits(git_log)
    updated_body, report = reconcile_checkboxes(
        md_path.read_text(encoding="utf-8"), task_commits
    )

    if args.out:
        Path(args.out).write_text(updated_body, encoding="utf-8")
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(report, indent=2), encoding="utf-8")
    else:
        print(json.dumps(report))

    if args.check_only and not report["in_sync"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
