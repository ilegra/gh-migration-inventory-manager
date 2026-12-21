"""Provision the single Implementation Sub-Issue and assign the tech-lead agent."""

from __future__ import annotations

import argparse
import json
import os
import subprocess  # nosec B404
import sys
from typing import Any, Protocol

_IMPL_LABELS: tuple[tuple[str, str, str], ...] = (
    ("plan:review", "fbca04", "Implementation plan awaiting human approval"),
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
    ) -> None:
        payload = {
            "assignees": ["copilot-swe-agent[bot]"],
            "agent_assignment": {
                "target_repo": repo,
                "base_branch": base_branch,
                "custom_agent": custom_agent,
                "custom_instructions": custom_instructions,
            },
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


def build_impl_sub_issue_body(issue_number: int, feature_branch: str) -> str:
    """Build the initial placeholder body for the single Implementation Sub-Issue."""
    return (
        f"<!-- impl-sub-issue-for: #{issue_number} -->\n"
        f"## Implementation Phase Tracking\n\n"
        f"- **Parent Issue:** #{issue_number}\n"
        f"- **Base Branch:** `{feature_branch}`\n"
        f"- **Intent Spec:** `.intent/issue-{issue_number}/intent.md`\n"
        f"- **Status:** Awaiting `tech-lead` Phase A technical design & DAG plan.\n"
    )


def orchestrate_implementation_setup(
    gateway: GitHubGateway,
    *,
    repo: str,
    issue_number: int,
    feature_branch: str = "",
    reassign: bool = False,
) -> dict[str, Any]:
    """Idempotently provision Implementation Sub-Issue and assign tech-lead."""
    parent_issue = gateway.get_issue(repo, issue_number)
    parent_title = str(parent_issue.get("title") or f"Issue #{issue_number}")
    parent_labels = {
        str(item.get("name", ""))
        for item in (parent_issue.get("labels") or [])
        if isinstance(item, dict)
    }
    resolved_branch = feature_branch.strip() or (
        f"{resolve_branch_prefix(parent_labels)}/issue-{issue_number}"
    )

    repo_labels = gateway.get_repo_labels(repo)
    for name, color, description in _IMPL_LABELS:
        if name not in repo_labels:
            gateway.create_label(repo, name, color, description)
            repo_labels.add(name)

    marker = f"<!-- impl-sub-issue-for: #{issue_number} -->"
    existing_sub: dict[str, Any] | None = None
    for sub in gateway.list_sub_issues(repo, issue_number):
        if marker in str(sub.get("body") or ""):
            existing_sub = sub
            break

    if existing_sub is not None:
        sub_num = int(existing_sub["number"])
        sub_state = str(existing_sub.get("state") or "open").lower()
        if sub_state == "closed":
            return {
                "issue_number": issue_number,
                "feature_branch": resolved_branch,
                "sub_issue_number": sub_num,
                "skipped": True,
                "reason": "already_closed",
            }
        if not reassign:
            return {
                "issue_number": issue_number,
                "feature_branch": resolved_branch,
                "sub_issue_number": sub_num,
                "skipped": True,
                "reason": "already_open",
            }
        sub_issue_number = sub_num
    else:
        sub_body = build_impl_sub_issue_body(issue_number, resolved_branch)
        created = gateway.create_issue(
            repo,
            f"feat(impl): plan & implement #{issue_number} - {parent_title}",
            sub_body,
            [],
        )
        sub_issue_number = int(created["number"])
        gateway.attach_sub_issue(repo, issue_number, int(created["id"]))

    custom_instructions = (
        f"Act as tech-lead for Parent Issue #{issue_number} on base branch "
        f"`{resolved_branch}`. Start in Phase A (read-only planning): inspect the "
        f"current architecture, `.intent/issue-{issue_number}/intent.md`, and frozen "
        f"acceptance tests under `tests/acceptance/`; validate your JSON DAG with "
        f"`scripts/implementation/validate_plan.py`; persist plan and `plan:review` "
        f"label via `.github/workflows/impl-sub-issue-update.yaml`; post the review "
        f"request with `issue-reply.yaml` (`include_session_link: true`); and HALT "
        f"for interactive human approval before creating worktrees or delegating tasks."
    )
    gateway.assign_copilot_agent(
        repo,
        sub_issue_number,
        resolved_branch,
        "tech-lead",
        custom_instructions,
    )

    return {
        "issue_number": issue_number,
        "feature_branch": resolved_branch,
        "sub_issue_number": sub_issue_number,
        "skipped": False,
        "reason": "reassigned" if existing_sub is not None else "created",
    }


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for post-acceptance implementation setup."""
    parser = argparse.ArgumentParser(
        description="Provision Implementation Sub-Issue and assign tech-lead agent."
    )
    parser.add_argument(
        "--reassign",
        action="store_true",
        help="Re-assign tech-lead if an open Implementation Sub-Issue already exists",
    )
    args = parser.parse_args(argv)

    repo = os.environ.get("REPO", "").strip()
    issue_raw = os.environ.get("ISSUE_NUMBER", "").strip()
    feature_branch = os.environ.get("FEATURE_BRANCH", "").strip()
    app_token = os.environ.get("GH_TOKEN", "").strip()
    copilot_token = os.environ.get("COPILOT_GITHUB_TOKEN", "").strip()

    if not repo or "/" not in repo:
        print("REPO must be in 'owner/name' format.", file=sys.stderr)
        return 1
    if not issue_raw.isdigit() or int(issue_raw) <= 0:
        print(f"Invalid ISSUE_NUMBER: {issue_raw!r}", file=sys.stderr)
        return 1
    if not app_token or not copilot_token:
        print("Both GH_TOKEN and COPILOT_GITHUB_TOKEN are required.", file=sys.stderr)
        return 1

    gateway = GhCliGateway(app_token=app_token, copilot_token=copilot_token)
    result = orchestrate_implementation_setup(
        gateway,
        repo=repo,
        issue_number=int(issue_raw),
        feature_branch=feature_branch,
        reassign=args.reassign,
    )
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
