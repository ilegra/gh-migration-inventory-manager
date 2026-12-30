"""Provision Architecture or Implementation Sub-Issue and assign tech-lead."""

from __future__ import annotations

import argparse
import json
import os
import subprocess  # nosec B404
import sys
from typing import Any, Protocol

_IMPL_LABELS: tuple[tuple[str, str, str], ...] = (
    ("plan:review", "fbca04", "Implementation plan awaiting human approval"),
    (
        "plan:approved",
        "0e8a16",
        "Technical design approved by human architect; ready for implementation",
    ),
    ("needs-human", "d93f0b", "Automated implementation paused; human review needed"),
    (
        "acceptance:dispute",
        "b60205",
        "Frozen acceptance test conflicts with intent or appears defective",
    ),
)
_LABEL_PREFIX_MAP: dict[str, str] = {
    "bug": "fix",
    "enhancement": "feat",
    "documentation": "chore",
}
_VALID_PHASES: frozenset[str] = frozenset({"arch", "impl"})
_VALID_REASONING_EFFORTS: frozenset[str] = frozenset(
    {"none", "minimal", "low", "medium", "high", "xhigh", "max"}
)
_DEFAULT_PHASE_AGENT_CONFIG: dict[str, tuple[str, str]] = {
    "arch": ("gpt-6-luna", "medium"),
    "impl": ("gpt-6-luna", "low"),
}


class GitHubGateway(Protocol):
    """Protocol abstracting GitHub API operations for implementation setup."""

    def get_repo_labels(self, repo: str) -> set[str]:
        """Return existing label names in the repository."""

    def create_label(self, repo: str, name: str, color: str, description: str) -> None:
        """Create a repository label."""

    def get_issue(self, repo: str, issue_number: int) -> dict[str, Any]:
        """Return issue payload (title, body, id, number, labels)."""

    def list_sub_issues(
        self, repo: str, parent_issue_number: int
    ) -> list[dict[str, Any]]:
        """Return all sub-issues (open and closed) attached to parent."""

    def create_issue(
        self, repo: str, title: str, body: str, labels: list[str]
    ) -> dict[str, Any]:
        """Create an issue and return its payload (including numeric id and number)."""

    def attach_sub_issue(
        self, repo: str, parent_issue_number: int, sub_issue_id: int
    ) -> None:
        """Attach an existing issue as a sub-issue of the parent issue."""

    def assign_copilot_agent(
        self,
        repo: str,
        issue_number: int,
        base_branch: str,
        custom_agent: str,
        custom_instructions: str,
        *,
        model: str | None = None,
        reasoning_effort: str | None = None,
    ) -> None:
        """Assign copilot-swe-agent[bot] to an issue with agent_assignment."""


class GhCliGateway:
    """GitHubGateway implementation backed by the gh CLI."""

    def __init__(self, *, app_token: str, copilot_token: str) -> None:
        self._app_token = app_token
        self._copilot_token = copilot_token

    def _run_gh(
        self,
        args: list[str],
        *,
        token: str | None = None,
        input_text: str | None = None,
    ) -> str:
        env = dict(os.environ)
        env["GH_TOKEN"] = token if token is not None else self._app_token
        result = subprocess.run(  # nosec B603, B607
            ["gh", *args],
            input=input_text,
            text=True,
            capture_output=True,
            env=env,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(f"gh {' '.join(args)} failed: {result.stderr.strip()}")
        return result.stdout

    def get_repo_labels(self, repo: str) -> set[str]:
        raw = self._run_gh(
            ["label", "list", "--repo", repo, "--limit", "100", "--json", "name"]
        )
        data: list[dict[str, str]] = json.loads(raw) if raw.strip() else []
        return {item["name"] for item in data if "name" in item}

    def create_label(self, repo: str, name: str, color: str, description: str) -> None:
        self._run_gh(
            [
                "label",
                "create",
                name,
                "--repo",
                repo,
                "--color",
                color,
                "--description",
                description,
            ]
        )

    def get_issue(self, repo: str, issue_number: int) -> dict[str, Any]:
        raw = self._run_gh(["api", f"/repos/{repo}/issues/{issue_number}"])
        result: dict[str, Any] = json.loads(raw)
        return result

    def list_sub_issues(
        self, repo: str, parent_issue_number: int
    ) -> list[dict[str, Any]]:
        raw = self._run_gh(
            [
                "api",
                f"/repos/{repo}/issues/{parent_issue_number}/sub_issues",
                "--paginate",
            ]
        )
        result: list[dict[str, Any]] = json.loads(raw) if raw.strip() else []
        return result

    def create_issue(
        self, repo: str, title: str, body: str, labels: list[str]
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"title": title, "body": body}
        if labels:
            payload["labels"] = labels
        raw = self._run_gh(
            ["api", f"/repos/{repo}/issues", "-X", "POST", "--input", "-"],
            input_text=json.dumps(payload),
        )
        result: dict[str, Any] = json.loads(raw)
        return result

    def attach_sub_issue(
        self, repo: str, parent_issue_number: int, sub_issue_id: int
    ) -> None:
        self._run_gh(
            [
                "api",
                f"/repos/{repo}/issues/{parent_issue_number}/sub_issues",
                "-X",
                "POST",
                "--input",
                "-",
            ],
            input_text=json.dumps({"sub_issue_id": sub_issue_id}),
        )

    def assign_copilot_agent(
        self,
        repo: str,
        issue_number: int,
        base_branch: str,
        custom_agent: str,
        custom_instructions: str,
        *,
        model: str | None = None,
        reasoning_effort: str | None = None,
    ) -> None:
        agent_assignment: dict[str, str] = {
            "target_repo": repo,
            "base_branch": base_branch,
            "custom_agent": custom_agent,
            "custom_instructions": custom_instructions,
        }
        if model:
            agent_assignment["model"] = model
        if reasoning_effort:
            agent_assignment["reasoning_effort"] = reasoning_effort
        payload = {
            "assignees": ["copilot-swe-agent[bot]"],
            "agent_assignment": agent_assignment,
        }
        self._run_gh(
            [
                "api",
                "--method",
                "POST",
                "-H",
                "Accept: application/vnd.github+json",
                "-H",
                "X-GitHub-Api-Version: 2022-11-28",
                f"/repos/{repo}/issues/{issue_number}/assignees",
                "--input",
                "-",
            ],
            token=self._copilot_token,
            input_text=json.dumps(payload),
        )


def resolve_branch_prefix(parent_labels: set[str]) -> str:
    """Resolve feature branch prefix from parent issue labels."""
    normalized = {lbl.strip().lower() for lbl in parent_labels}
    for label_name, prefix in _LABEL_PREFIX_MAP.items():
        if label_name in normalized:
            return prefix
    return "feat"


def build_arch_sub_issue_body(issue_number: int, feature_branch: str) -> str:
    """Build the initial body for the Phase A Architecture Sub-Issue."""
    return (
        f"<!-- arch-sub-issue-for: #{issue_number} -->\n"
        f"## Architecture Design Review\n\n"
        f"- **Parent Issue:** #{issue_number}\n"
        f"- **Base Branch:** `{feature_branch}`\n"
        f"- **Intent Spec:** `.intent/issue-{issue_number}/intent.md`\n"
        f"- **Status:** Awaiting `tech-lead` Phase A technical design proposal.\n"
    )


def build_impl_sub_issue_body(
    issue_number: int,
    feature_branch: str,
    *,
    arch_sub_issue_number: int | None = None,
) -> str:
    """Build the initial body for the Phase B Implementation Sub-Issue."""
    marker_lines = [f"<!-- impl-sub-issue-for: #{issue_number} -->"]
    arch_line = ""
    if arch_sub_issue_number is not None:
        marker_lines.append(
            f"<!-- approved-arch-sub-issue: #{arch_sub_issue_number} -->"
        )
        arch_line = f"- **Approved Architecture:** #{arch_sub_issue_number} (closed)\n"
    markers = "\n".join(marker_lines)
    return (
        f"{markers}\n"
        f"## Implementation Phase Tracking\n\n"
        f"- **Parent Issue:** #{issue_number}\n"
        f"{arch_line}"
        f"- **Base Branch:** `{feature_branch}`\n"
        f"- **Intent Spec:** `.intent/issue-{issue_number}/intent.md`\n"
        f"- **Status:** Awaiting `tech-lead` Phase B task breakdown and execution.\n"
    )


def _extract_label_names(issue: dict[str, Any]) -> set[str]:
    return {
        str(item.get("name", ""))
        for item in (issue.get("labels") or [])
        if isinstance(item, dict)
    }


def _find_sub_issue(
    sub_issues: list[dict[str, Any]],
    marker: str,
    *,
    target_number: int | None = None,
) -> dict[str, Any] | None:
    for sub in sub_issues:
        if target_number is not None and int(sub.get("number") or 0) != target_number:
            continue
        if marker in str(sub.get("body") or ""):
            return sub
    return None


def _ensure_impl_labels(gateway: GitHubGateway, repo: str) -> None:
    repo_labels = gateway.get_repo_labels(repo)
    for name, color, description in _IMPL_LABELS:
        if name not in repo_labels:
            gateway.create_label(repo, name, color, description)
            repo_labels.add(name)


def _resolve_approved_arch_sub_issue(
    sub_issues: list[dict[str, Any]],
    *,
    issue_number: int,
    arch_sub_issue_number: int | None,
) -> int:
    arch_marker = f"<!-- arch-sub-issue-for: #{issue_number} -->"
    arch_sub = _find_sub_issue(
        sub_issues, arch_marker, target_number=arch_sub_issue_number
    )
    if arch_sub is None:
        raise ValueError(
            f"No approved Architecture Sub-Issue found for issue #{issue_number}."
        )
    sub_num = int(arch_sub["number"])
    if str(arch_sub.get("state") or "open").lower() != "closed":
        raise ValueError(
            f"Architecture Sub-Issue #{sub_num} must be closed before Phase B setup."
        )
    if "plan:approved" not in _extract_label_names(arch_sub):
        raise ValueError(
            f"Architecture Sub-Issue #{sub_num} is missing the 'plan:approved' label."
        )
    return sub_num


def orchestrate_implementation_setup(
    gateway: GitHubGateway,
    *,
    repo: str,
    issue_number: int,
    feature_branch: str = "",
    reassign: bool = False,
    phase: str = "arch",
    arch_sub_issue_number: int | None = None,
    model: str | None = None,
    reasoning_effort: str | None = None,
) -> dict[str, Any]:
    """Idempotently provision an Architecture or Implementation sub-issue."""
    normalized_phase = phase.strip().lower()
    if normalized_phase not in _VALID_PHASES:
        raise ValueError(
            f"Invalid phase {phase!r}; expected one of {sorted(_VALID_PHASES)}."
        )

    default_model, default_effort = _DEFAULT_PHASE_AGENT_CONFIG[normalized_phase]
    resolved_model = (model.strip() if model is not None else "") or default_model
    resolved_effort = (
        reasoning_effort.strip().lower() if reasoning_effort is not None else ""
    ) or default_effort
    if resolved_effort not in _VALID_REASONING_EFFORTS:
        raise ValueError(
            f"Invalid reasoning_effort {resolved_effort!r}; "
            f"expected one of {sorted(_VALID_REASONING_EFFORTS)}."
        )

    parent_issue = gateway.get_issue(repo, issue_number)
    parent_title = str(parent_issue.get("title") or f"Issue #{issue_number}")
    parent_labels = _extract_label_names(parent_issue)
    resolved_branch = feature_branch.strip() or (
        f"{resolve_branch_prefix(parent_labels)}/issue-{issue_number}"
    )

    _ensure_impl_labels(gateway, repo)
    sub_issues = gateway.list_sub_issues(repo, issue_number)

    resolved_arch_number: int | None = None
    if normalized_phase == "arch":
        marker = f"<!-- arch-sub-issue-for: #{issue_number} -->"
        title = f"feat(arch): design #{issue_number} - {parent_title}"
        body = build_arch_sub_issue_body(issue_number, resolved_branch)
    else:
        resolved_arch_number = _resolve_approved_arch_sub_issue(
            sub_issues,
            issue_number=issue_number,
            arch_sub_issue_number=arch_sub_issue_number,
        )
        marker = f"<!-- impl-sub-issue-for: #{issue_number} -->"
        title = f"feat(impl): implement #{issue_number} - {parent_title}"
        body = build_impl_sub_issue_body(
            issue_number,
            resolved_branch,
            arch_sub_issue_number=resolved_arch_number,
        )

    existing_sub = _find_sub_issue(sub_issues, marker)
    if existing_sub is not None:
        sub_num = int(existing_sub["number"])
        sub_state = str(existing_sub.get("state") or "open").lower()
        if sub_state == "closed":
            return {
                "issue_number": issue_number,
                "feature_branch": resolved_branch,
                "sub_issue_number": sub_num,
                "phase": normalized_phase,
                "arch_sub_issue_number": resolved_arch_number,
                "skipped": True,
                "reason": "already_closed",
            }
        if not reassign:
            return {
                "issue_number": issue_number,
                "feature_branch": resolved_branch,
                "sub_issue_number": sub_num,
                "phase": normalized_phase,
                "arch_sub_issue_number": resolved_arch_number,
                "skipped": True,
                "reason": "already_open",
            }
        sub_issue_number = sub_num
    else:
        created = gateway.create_issue(repo, title, body, [])
        sub_issue_number = int(created["number"])
        gateway.attach_sub_issue(repo, issue_number, int(created["id"]))

    if normalized_phase == "arch":
        custom_instructions = (
            f"Act as tech-lead (Phase A: architecture design) for Parent Issue "
            f"#{issue_number} on base branch `{resolved_branch}`. Inspect the "
            f"current architecture, `.intent/issue-{issue_number}/intent.md`, and "
            f"frozen acceptance tests under `tests/acceptance/`; write the technical "
            f"design and `plan:review` label directly to this Architecture Sub-Issue "
            f"via `issue_write`; notify the human architect via `issue-reply.yaml` "
            f"(`include_session_link: true`) asking them to iterate in this session "
            f"and apply the `plan:approved` label when ready to approve; and HALT "
            f"with zero tasks, zero worktrees, and zero code edits."
        )
    else:
        custom_instructions = (
            f"Act as tech-lead (Phase B: task decomposition & execution) for Parent "
            f"Issue #{issue_number} on base branch `{resolved_branch}`. Read the "
            f"closed, approved Architecture Sub-Issue #{resolved_arch_number} "
            f"(including its `<!-- plan-approved:` audit comment), "
            f"`.intent/issue-{issue_number}/intent.md`, and frozen acceptance tests "
            f"under `tests/acceptance/`; write the Pointer+Delta, parallel-first "
            f"Execution Plan (Wave Checkboxes) with unified acceptance/intent "
            f"traceability to this Implementation Sub-Issue via `issue_write`; "
            f"and coordinate `impl-worker` sub-agents wave-by-wave on isolated local "
            f"worktrees until complete."
        )

    gateway.assign_copilot_agent(
        repo,
        sub_issue_number,
        resolved_branch,
        "tech-lead",
        custom_instructions,
        model=resolved_model,
        reasoning_effort=resolved_effort,
    )

    return {
        "issue_number": issue_number,
        "feature_branch": resolved_branch,
        "sub_issue_number": sub_issue_number,
        "phase": normalized_phase,
        "arch_sub_issue_number": resolved_arch_number,
        "model": resolved_model,
        "reasoning_effort": resolved_effort,
        "skipped": False,
        "reason": "reassigned" if existing_sub is not None else "created",
    }


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for architecture/implementation sub-issue setup."""
    parser = argparse.ArgumentParser(
        description=(
            "Provision Architecture (Phase A) or Implementation (Phase B) "
            "Sub-Issue and assign tech-lead agent."
        )
    )
    parser.add_argument(
        "--reassign",
        action="store_true",
        help="Re-assign tech-lead if an open target sub-issue already exists",
    )
    parser.add_argument(
        "--phase",
        choices=("arch", "impl"),
        default=None,
        help="Workflow phase to provision: 'arch' (Phase A) or 'impl' (Phase B)",
    )
    parser.add_argument(
        "--arch-sub-issue-number",
        type=int,
        default=None,
        help="Closed approved Architecture Sub-Issue number (for --phase impl)",
    )
    args = parser.parse_args(argv)

    repo = os.environ.get("REPO", "").strip()
    issue_raw = os.environ.get("ISSUE_NUMBER", "").strip()
    feature_branch = os.environ.get("FEATURE_BRANCH", "").strip()
    app_token = os.environ.get("GH_TOKEN", "").strip()
    copilot_token = os.environ.get("COPILOT_GITHUB_TOKEN", "").strip()
    phase = (args.phase or os.environ.get("PHASE", "arch")).strip().lower()
    arch_raw = os.environ.get("ARCH_SUB_ISSUE_NUMBER", "").strip()
    phase_env_prefix = "TECH_LEAD_ARCH" if phase == "arch" else "TECH_LEAD_IMPL"
    model = os.environ.get(f"{phase_env_prefix}_MODEL", "").strip() or None
    reasoning_effort = os.environ.get(f"{phase_env_prefix}_EFFORT", "").strip() or None

    arch_sub_issue_number = args.arch_sub_issue_number
    if arch_sub_issue_number is None and arch_raw:
        if not arch_raw.isdigit() or int(arch_raw) <= 0:
            print(f"Invalid ARCH_SUB_ISSUE_NUMBER: {arch_raw!r}", file=sys.stderr)
            return 1
        arch_sub_issue_number = int(arch_raw)

    if not repo or "/" not in repo:
        print("REPO must be in 'owner/name' format.", file=sys.stderr)
        return 1
    if not issue_raw.isdigit() or int(issue_raw) <= 0:
        print(f"Invalid ISSUE_NUMBER: {issue_raw!r}", file=sys.stderr)
        return 1
    if phase not in _VALID_PHASES:
        print(f"Invalid PHASE: {phase!r}", file=sys.stderr)
        return 1
    if not app_token or not copilot_token:
        print("Both GH_TOKEN and COPILOT_GITHUB_TOKEN are required.", file=sys.stderr)
        return 1

    gateway = GhCliGateway(app_token=app_token, copilot_token=copilot_token)
    try:
        result = orchestrate_implementation_setup(
            gateway,
            repo=repo,
            issue_number=int(issue_raw),
            feature_branch=feature_branch,
            reassign=args.reassign,
            phase=phase,
            arch_sub_issue_number=arch_sub_issue_number,
            model=model,
            reasoning_effort=reasoning_effort,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
