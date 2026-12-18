"""Provision an Intent Sub-Issue and assign intent-specifier when an issue opens."""

from __future__ import annotations

import json
import os
import subprocess  # nosec B404
import sys
from typing import Any, Protocol

_AWAITING_REPLY_LABEL = "intent:awaiting-reply"
_INTENT_MARKER_PREFIX = "<!-- intent-sub-issue-for: #"
_ACCEPTANCE_MARKER_PREFIX = "<!-- acceptance-sub-issue-for: #"
_MAX_BODY_CHARS = 60000


class IntentGitHubGateway(Protocol):
    """Protocol abstracting GitHub API operations for intent sub-issue setup."""

    def get_repo_labels(self, repo: str) -> set[str]:
        """Return existing label names in the repository."""

    def create_label(self, repo: str, name: str, color: str, description: str) -> None:
        """Create a repository label."""

    def get_issue(self, repo: str, issue_number: int) -> dict[str, Any]:
        """Return issue payload."""

    def has_parent_issue(self, repo: str, issue_number: int) -> bool:
        """Return True if the issue is already a sub-issue of a parent issue."""

    def list_sub_issues(
        self, repo: str, parent_issue_number: int
    ) -> list[dict[str, Any]]:
        """Return sub-issues attached to the parent issue."""

    def create_issue(self, repo: str, title: str, body: str) -> dict[str, Any]:
        """Create an issue and return its payload (including numeric id and number)."""

    def attach_sub_issue(
        self, repo: str, parent_issue_number: int, sub_issue_id: int
    ) -> None:
        """Attach an existing issue as a sub-issue of the parent issue."""

    def add_issue_assignee(self, repo: str, issue_number: int, assignee: str) -> None:
        """Best-effort assign a human user to the sub-issue for notifications."""

    def assign_copilot_agent(
        self,
        repo: str,
        issue_number: int,
        base_branch: str,
        custom_agent: str,
        custom_instructions: str,
    ) -> None:
        """Assign copilot-swe-agent[bot] to an issue with agent_assignment."""


class GhCliIntentGateway:
    """IntentGitHubGateway implementation backed by the gh CLI."""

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

    def has_parent_issue(self, repo: str, issue_number: int) -> bool:
        env = dict(os.environ)
        env["GH_TOKEN"] = self._app_token
        result = subprocess.run(  # nosec B603, B607
            ["gh", "api", f"/repos/{repo}/issues/{issue_number}/parent"],
            text=True,
            capture_output=True,
            env=env,
            check=False,
        )
        return result.returncode == 0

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

    def create_issue(self, repo: str, title: str, body: str) -> dict[str, Any]:
        payload: dict[str, Any] = {"title": title, "body": body}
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

    def add_issue_assignee(self, repo: str, issue_number: int, assignee: str) -> None:
        env = dict(os.environ)
        env["GH_TOKEN"] = self._app_token
        subprocess.run(  # nosec B603, B607
            [
                "gh",
                "api",
                "--method",
                "POST",
                f"/repos/{repo}/issues/{issue_number}/assignees",
                "--input",
                "-",
            ],
            input=json.dumps({"assignees": [assignee]}),
            text=True,
            capture_output=True,
            env=env,
            check=False,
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


def build_intent_sub_issue_body(
    issue_number: int,
    parent_issue: dict[str, Any],
) -> str:
    """Build the Intent Sub-Issue markdown body embedding Parent Issue context."""
    parent_title = str(parent_issue.get("title") or f"Issue #{issue_number}").strip()
    parent_body = str(parent_issue.get("body") or "").strip()
    user_info = parent_issue.get("user")
    author_login = (
        str(user_info.get("login") or "").strip() if isinstance(user_info, dict) else ""
    )

    author_line = f"- **Author:** @{author_login}\n" if author_login else ""
    rendered_body = parent_body if parent_body else "_(No description provided.)_"

    body = (
        f"<!-- intent-sub-issue-for: #{issue_number} -->\n"
        f"<!-- parent-issue: {issue_number} -->\n"
        f"<!-- base-branch: main -->\n\n"
        f"## Intent Specification Task for Issue #{issue_number}\n\n"
        f"- **Parent Issue:** #{issue_number}\n"
        f"{author_line}"
        f"- **Target Base Branch:** `main`\n"
        f"- **Authoritative Output Path:** `.intent/issue-{issue_number}/intent.md`\n\n"
        f"---\n\n"
        f"## Original Issue Description (Parent Issue #{issue_number})\n\n"
        f"### {parent_title}\n\n"
        f"{rendered_body}\n"
    )
    if len(body) > _MAX_BODY_CHARS:
        body = (
            body[: _MAX_BODY_CHARS - 80] + "\n\n...[parent description truncated]...\n"
        )
    return body


def _should_skip_issue(parent_issue: dict[str, Any], *, has_parent: bool) -> str | None:
    """Return skip reason if issue is a PR, bot-authored task, or sub-issue."""
    if parent_issue.get("pull_request") is not None:
        return "pull_request"

    body = str(parent_issue.get("body") or "")
    if _INTENT_MARKER_PREFIX in body or _ACCEPTANCE_MARKER_PREFIX in body:
        return "automated_sub_issue"

    user_info = parent_issue.get("user")
    if isinstance(user_info, dict) and str(user_info.get("type") or "") == "Bot":
        return "bot_authored"

    if parent_issue.get("parent_issue_url") or has_parent:
        return "sub_issue"

    return None


def orchestrate_intent_setup(
    gateway: IntentGitHubGateway,
    *,
    repo: str,
    issue_number: int,
) -> dict[str, Any]:
    """Create an idempotent Intent Sub-Issue and assign intent-specifier."""
    parent_issue = gateway.get_issue(repo, issue_number)
    has_parent = gateway.has_parent_issue(repo, issue_number)
    skip_reason = _should_skip_issue(parent_issue, has_parent=has_parent)
    if skip_reason is not None:
        return {
            "issue_number": issue_number,
            "skipped": True,
            "reason": skip_reason,
        }

    repo_labels = gateway.get_repo_labels(repo)
    if _AWAITING_REPLY_LABEL not in repo_labels:
        gateway.create_label(
            repo,
            _AWAITING_REPLY_LABEL,
            "fbca04",
            "Intent-specifier agent is awaiting human reply",
        )

    marker = f"<!-- intent-sub-issue-for: #{issue_number} -->"
    existing_subs = gateway.list_sub_issues(repo, issue_number)
    sub_issue_number: int | None = None
    for sub in existing_subs:
        if marker in str(sub.get("body") or ""):
            num = sub.get("number")
            if isinstance(num, int):
                sub_issue_number = num
                break

    parent_title = str(parent_issue.get("title") or f"Issue #{issue_number}").strip()
    user_info = parent_issue.get("user")
    author_login = (
        str(user_info.get("login") or "").strip() if isinstance(user_info, dict) else ""
    )
    author_type = (
        str(user_info.get("type") or "").strip() if isinstance(user_info, dict) else ""
    )

    if sub_issue_number is None:
        sub_body = build_intent_sub_issue_body(issue_number, parent_issue)
        created = gateway.create_issue(
            repo,
            f"chore(intent): spec for #{issue_number} - {parent_title}",
            sub_body,
        )
        sub_issue_number = int(created["number"])
        sub_issue_db_id = int(created["id"])
        gateway.attach_sub_issue(repo, issue_number, sub_issue_db_id)

        if author_login and author_type != "Bot" and not author_login.endswith("[bot]"):
            gateway.add_issue_assignee(repo, sub_issue_number, author_login)

    custom_instructions = (
        f"Capture and lock `.intent/issue-{issue_number}/intent.md` for Parent Issue "
        f"#{issue_number} via this Intent Sub-Issue #{sub_issue_number} on base branch "
        f"`main`. Post all clarifying questions or status updates to Sub-Issue "
        f"#{sub_issue_number} via `issue-reply.yaml`, check only top-level open "
        f"issues (ignore all pull requests, Parent Issue #{issue_number}, and "
        f"sub-issues), and reference only Sub-Issue #{sub_issue_number} in the PR."
    )
    gateway.assign_copilot_agent(
        repo,
        sub_issue_number,
        "main",
        "intent-specifier",
        custom_instructions,
    )

    return {
        "issue_number": issue_number,
        "sub_issue_number": sub_issue_number,
        "skipped": False,
    }


def main() -> int:
    """CLI entrypoint for intent sub-issue setup."""
    repo = os.environ.get("REPO", "").strip()
    issue_raw = os.environ.get("ISSUE_NUMBER", "").strip()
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

    gateway = GhCliIntentGateway(app_token=app_token, copilot_token=copilot_token)
    result = orchestrate_intent_setup(
        gateway,
        repo=repo,
        issue_number=int(issue_raw),
    )
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
