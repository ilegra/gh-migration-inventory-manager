"""Validate structured JSON task DAG plans embedded in Implementation Sub-Issues."""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_TASK_ID_RE = re.compile(r"^[TF][0-9]+$")
_DETAILS_JSON_RE = re.compile(
    r"<details>\s*<summary>\s*Structured Task DAG\s*</summary>\s*"
    r"```json\s*(.*?)\s*```\s*</details>",
    flags=re.DOTALL | re.IGNORECASE,
)

_HARD_FORBIDDEN_EXACT: frozenset[str] = frozenset(
    {
        "AGENTS.md",
        "README.md",
        "pyproject.toml",
        "poetry.lock",
    }
)
_HARD_FORBIDDEN_PREFIXES: tuple[str, ...] = (
    "tests/acceptance/",
    ".intent/",
    ".github/",
)


@dataclass(frozen=True)
class TaskNode:
    """Single bounded implementation task inside a DAG wave."""

    id: str
    wave: int
    depends_on: tuple[str, ...]
    allowed_files: tuple[str, ...]
    summary: str
    verification: str


@dataclass(frozen=True)
class ImplementationPlan:
    """Structured implementation plan parsed from JSON."""

    issue_number: int
    tasks: tuple[TaskNode, ...]
    acceptance_map: dict[str, tuple[str, ...]]
    max_retries: int = 3


@dataclass(frozen=True)
class PlanValidationResult:
    """Outcome of deterministic plan DAG validation."""

    is_valid: bool
    errors: tuple[str, ...]


def _normalize_path(raw: str) -> str:
    """Normalize a repository-relative POSIX path."""
    path = raw.strip().replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path.rstrip("/") if path != "/" else path


def _has_glob(pattern: str) -> bool:
    return any(ch in pattern for ch in ("*", "?", "["))


def _is_protected_path(path: str) -> bool:
    """Return True if a path or glob overlaps a hard-forbidden repository path."""
    norm = _normalize_path(path)
    if norm in _HARD_FORBIDDEN_EXACT:
        return True
    for exact in _HARD_FORBIDDEN_EXACT:
        if _has_glob(norm) and fnmatch.fnmatch(exact, norm):
            return True
    for prefix in _HARD_FORBIDDEN_PREFIXES:
        bare = prefix.rstrip("/")
        if norm == bare or norm.startswith(prefix):
            return True
        if _has_glob(norm):
            static_prefix = re.split(r"[*?\[]", norm, maxsplit=1)[0].rstrip("/")
            if not static_prefix:
                return True
            if (
                bare.startswith(static_prefix + "/")
                or static_prefix == bare
                or static_prefix.startswith(prefix)
            ):
                return True
    return False


def _static_prefix_parts(pattern: str) -> list[str]:
    """Return leading path segments before the first glob wildcard."""
    parts: list[str] = []
    for part in _normalize_path(pattern).split("/"):
        if not part:
            continue
        if _has_glob(part):
            break
        parts.append(part)
    return parts


def _paths_overlap(a: str, b: str) -> bool:
    """Return True if two normalized paths/globs can match the same file."""
    na = _normalize_path(a)
    nb = _normalize_path(b)
    if not na or not nb:
        return False
    if na == nb:
        return True

    a_glob = _has_glob(na)
    b_glob = _has_glob(nb)

    if not a_glob and not b_glob:
        return na.startswith(nb + "/") or nb.startswith(na + "/")
    if a_glob and not b_glob:
        return fnmatch.fnmatch(nb, na) or nb.startswith(
            "/".join(_static_prefix_parts(na)) + "/"
        )
    if b_glob and not a_glob:
        return fnmatch.fnmatch(na, nb) or na.startswith(
            "/".join(_static_prefix_parts(nb)) + "/"
        )

    pa = _static_prefix_parts(na)
    pb = _static_prefix_parts(nb)
    if not pa or not pb:
        return True
    shared_len = min(len(pa), len(pb))
    return pa[:shared_len] == pb[:shared_len]


def extract_plan_json(markdown_body: str) -> str:
    """Extract the JSON payload from the collapsed Structured Task DAG block."""
    match = _DETAILS_JSON_RE.search(markdown_body)
    if not match:
        raise ValueError(
            "Could not find collapsed <details><summary>Structured Task DAG</summary> "
            "JSON block in markdown."
        )
    return match.group(1).strip()


def parse_plan_dict(data: Any) -> ImplementationPlan:
    """Parse a raw JSON object into an ImplementationPlan with schema checks."""
    if not isinstance(data, dict):
        raise ValueError("Plan JSON root must be an object.")

    issue_number = data.get("issue_number")
    if (
        not isinstance(issue_number, int)
        or isinstance(issue_number, bool)
        or issue_number <= 0
    ):
        raise ValueError("'issue_number' must be a positive integer.")

    max_retries = data.get("max_retries", 3)
    if (
        not isinstance(max_retries, int)
        or isinstance(max_retries, bool)
        or not (1 <= max_retries <= 5)
    ):
        raise ValueError("'max_retries' must be an integer between 1 and 5.")

    raw_tasks = data.get("tasks")
    if not isinstance(raw_tasks, list) or not raw_tasks:
        raise ValueError("'tasks' must be a non-empty list.")

    tasks: list[TaskNode] = []
    for idx, item in enumerate(raw_tasks):
        if not isinstance(item, dict):
            raise ValueError(f"tasks[{idx}] must be an object.")
        task_id = item.get("id")
        wave = item.get("wave")
        depends_on = item.get("depends_on")
        allowed_files = item.get("allowed_files")
        summary = item.get("summary")
        verification = item.get("verification")

        if not isinstance(task_id, str) or not task_id.strip():
            raise ValueError(f"tasks[{idx}].id must be a non-empty string.")
        if not isinstance(wave, int) or isinstance(wave, bool) or wave <= 0:
            raise ValueError(f"tasks[{idx}].wave must be a positive integer.")
        if not isinstance(depends_on, list) or not all(
            isinstance(d, str) for d in depends_on
        ):
            raise ValueError(f"tasks[{idx}].depends_on must be a list of strings.")
        if (
            not isinstance(allowed_files, list)
            or not allowed_files
            or not all(isinstance(p, str) and p.strip() for p in allowed_files)
        ):
            raise ValueError(
                f"tasks[{idx}].allowed_files must be a non-empty list of strings."
            )
        if not isinstance(summary, str) or not summary.strip():
            raise ValueError(f"tasks[{idx}].summary must be a non-empty string.")
        if not isinstance(verification, str) or not verification.strip():
            raise ValueError(f"tasks[{idx}].verification must be a non-empty string.")

        tasks.append(
            TaskNode(
                id=task_id.strip(),
                wave=wave,
                depends_on=tuple(d.strip() for d in depends_on),
                allowed_files=tuple(_normalize_path(p) for p in allowed_files),
                summary=summary.strip(),
                verification=verification.strip(),
            )
        )

    raw_map = data.get("acceptance_map")
    if not isinstance(raw_map, dict) or not raw_map:
        raise ValueError("'acceptance_map' must be a non-empty object.")

    acceptance_map: dict[str, tuple[str, ...]] = {}
    for test_name, mapped_ids in raw_map.items():
        if not isinstance(test_name, str) or not test_name.strip():
            raise ValueError("'acceptance_map' keys must be non-empty strings.")
        if (
            not isinstance(mapped_ids, list)
            or not mapped_ids
            or not all(isinstance(t, str) and t.strip() for t in mapped_ids)
        ):
            raise ValueError(
                f"acceptance_map[{test_name!r}] must be a non-empty list of task IDs."
            )
        acceptance_map[test_name.strip()] = tuple(t.strip() for t in mapped_ids)

    return ImplementationPlan(
        issue_number=issue_number,
        tasks=tuple(tasks),
        acceptance_map=acceptance_map,
        max_retries=max_retries,
    )


def _detect_cycles(tasks_by_id: dict[str, TaskNode]) -> list[str]:
    """Detect cycles in the task dependency graph using 3-color DFS."""
    errors: list[str] = []
    # 0 = unvisited, 1 = visiting, 2 = visited
    state: dict[str, int] = {tid: 0 for tid in tasks_by_id}

    def dfs(tid: str, stack: list[str]) -> None:
        state[tid] = 1
        stack.append(tid)
        for dep in tasks_by_id[tid].depends_on:
            if dep not in tasks_by_id:
                continue
            if state[dep] == 1:
                cycle_start = stack.index(dep)
                cycle = " -> ".join([*stack[cycle_start:], dep])
                errors.append(f"Dependency cycle detected: {cycle}")
            elif state[dep] == 0:
                dfs(dep, stack)
        stack.pop()
        state[tid] = 2

    for tid in tasks_by_id:
        if state[tid] == 0:
            dfs(tid, [])
    return errors


def validate_plan(plan: ImplementationPlan) -> PlanValidationResult:
    """Validate all deterministic invariants on a parsed ImplementationPlan."""
    errors: list[str] = []
    tasks_by_id: dict[str, TaskNode] = {}

    for task in plan.tasks:
        if not _TASK_ID_RE.match(task.id):
            errors.append(
                f"Invalid task ID {task.id!r}; expected pattern ^[TF][0-9]+$."
            )
        if task.id in tasks_by_id:
            errors.append(f"Duplicate task ID: {task.id!r}.")
        else:
            tasks_by_id[task.id] = task

        for raw_path in task.allowed_files:
            if raw_path.startswith("/") or ".." in raw_path.split("/"):
                errors.append(
                    f"Task {task.id} has invalid relative path: {raw_path!r}."
                )
            elif _is_protected_path(raw_path):
                errors.append(
                    f"Task {task.id} targets hard-forbidden path: {raw_path!r}."
                )

    for task in plan.tasks:
        for dep in task.depends_on:
            if dep not in tasks_by_id:
                errors.append(f"Task {task.id} depends on unknown task ID: {dep!r}.")
            elif tasks_by_id[dep].wave >= task.wave:
                errors.append(
                    f"Task {task.id} (wave {task.wave}) must be in a later wave "
                    f"than dependency {dep} (wave {tasks_by_id[dep].wave})."
                )

    errors.extend(_detect_cycles(tasks_by_id))

    waves: dict[int, list[TaskNode]] = {}
    for task in plan.tasks:
        waves.setdefault(task.wave, []).append(task)

    for wave_num, wave_tasks in sorted(waves.items()):
        for i in range(len(wave_tasks)):
            for j in range(i + 1, len(wave_tasks)):
                t_a = wave_tasks[i]
                t_b = wave_tasks[j]
                for path_a in t_a.allowed_files:
                    for path_b in t_b.allowed_files:
                        if _paths_overlap(path_a, path_b):
                            errors.append(
                                f"Wave {wave_num} tasks {t_a.id} and {t_b.id} have "
                                f"overlapping allowed_files: {path_a!r} vs {path_b!r}."
                            )

    for test_name, mapped_ids in plan.acceptance_map.items():
        for tid in mapped_ids:
            if tid not in tasks_by_id:
                errors.append(
                    f"acceptance_map[{test_name!r}] references unknown task: {tid!r}."
                )

    return PlanValidationResult(is_valid=len(errors) == 0, errors=tuple(errors))


def validate_json_plan(raw_json: str) -> PlanValidationResult:
    """Parse and validate a raw JSON plan string."""
    try:
        data = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        return PlanValidationResult(
            is_valid=False, errors=(f"Malformed plan JSON: {exc}",)
        )
    try:
        plan = parse_plan_dict(data)
    except ValueError as exc:
        return PlanValidationResult(is_valid=False, errors=(str(exc),))
    return validate_plan(plan)


def validate_markdown_plan(markdown_body: str) -> PlanValidationResult:
    """Extract, parse, and validate the embedded JSON DAG from markdown."""
    try:
        raw_json = extract_plan_json(markdown_body)
    except ValueError as exc:
        return PlanValidationResult(is_valid=False, errors=(str(exc),))
    return validate_json_plan(raw_json)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for deterministic implementation plan validation."""
    parser = argparse.ArgumentParser(
        description="Validate a structured JSON implementation task DAG."
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--plan", help="Path to standalone JSON plan file")
    group.add_argument(
        "--markdown", help="Path to Markdown file containing Structured Task DAG"
    )
    args = parser.parse_args(argv)

    if args.plan:
        plan_path = Path(args.plan)
        if not plan_path.is_file():
            print(f"Plan file not found: {plan_path}", file=sys.stderr)
            return 1
        result = validate_json_plan(plan_path.read_text(encoding="utf-8"))
    else:
        md_path = Path(args.markdown)
        if not md_path.is_file():
            print(f"Markdown file not found: {md_path}", file=sys.stderr)
            return 1
        result = validate_markdown_plan(md_path.read_text(encoding="utf-8"))

    print(json.dumps({"is_valid": result.is_valid, "errors": list(result.errors)}))
    return 0 if result.is_valid else 1


if __name__ == "__main__":
    raise SystemExit(main())
