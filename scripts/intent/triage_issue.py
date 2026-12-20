"""Assign intent-specifier directly to a triaged GitHub issue."""

from __future__ import annotations

import json
import os
import re
import subprocess  # nosec B404
import sys
from typing import Any, Protocol

_ACCEPTANCE_MARKER_PREFIX = "<!-- acceptance-sub-issue-for: #"


class TriageGitHubGateway(Protocol):
    """Protocol abstracting GitHub API operations for intent triage."""

    def get_issue(self, repo: str, issue_number: int) -> dict[str, Any]:
        """Return issue payload."""

    def has_parent_issue(self, repo: str, issue_number: int) -> bool:
        """Return True if the issue is a sub-issue of a parent issue."""

    def list_open_prs(self, repo: str) -> list[dict[str, Any]]:
        """Return open pull requests with number, headRefName, title, body, files."""

    def assign_copilot_agent(
        self,
        repo: str,
        issue_number: int,
        base_branch: str,
        custom_agent: str,
        custom_instructions: str,
    ) -> None:
        """Assign copilot-swe-agent[bot] to an issue with agent_assignment."""


class GhCliTriageGateway:
    """TriageGitHubGateway implementation backed by the gh CLI."""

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

    def list_open_prs(self, repo: str) -> list[dict[str, Any]]:
        raw = self._run_gh(
            [
                "pr",
                "list",
                "--repo",
                repo,
                "--state",
                "open",
                "--limit",
                "100",
                "--json",
                "number,headRefName,title,body,files",
            ]
        )
        result: list[dict[str, Any]] = json.loads(raw) if raw.strip() else []
        return result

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


def _find_existing_copilot_pr(
    open_prs: list[dict[str, Any]], issue_number: int
) -> int | None:
    """Return PR number if an open copilot/* PR already targets the issue."""
    ref_re = re.compile(rf"(?<!\w)#{issue_number}(?!\d)")
    intent_prefix = f".intent/issue-{issue_number}/"
    for pr in open_prs:
        head = str(pr.get("headRefName") or "")
        if not head.startswith("copilot/"):
            continue
        text = f"{pr.get('title') or ''}\n{pr.get('body') or ''}"
        files = [
            str(f.get("path", ""))
            for f in (pr.get("files") or [])
            if isinstance(f, dict)
        ]
        if ref_re.search(text) or any(p.startswith(intent_prefix) for p in files):
            num = pr.get("number")
            if isinstance(num, int):
                return num
    return None


def _should_skip_issue(issue: dict[str, Any], *, has_parent: bool) -> str | None:
    """Return skip reason if issue is a PR, closed, sub-issue, or acceptance task."""
    if issue.get("pull_request") is not None:
        return "pull_request"
    if str(issue.get("state") or "open").lower() != "open":
        return "closed"
    if _ACCEPTANCE_MARKER_PREFIX in str(issue.get("body") or ""):
        return "acceptance_sub_issue"
    if issue.get("parent_issue_url") or has_parent:
        return "sub_issue"
    return None


def triage_issue(
    gateway: TriageGitHubGateway,
    *,
    repo: str,
    issue_number: int,
) -> dict[str, Any]:
    """Assign intent-specifier directly to an open top-level issue idempotently."""
    issue = gateway.get_issue(repo, issue_number)
    has_parent = gateway.has_parent_issue(repo, issue_number)
    skip_reason = _should_skip_issue(issue, has_parent=has_parent)
    if skip_reason is not None:
        return {"issue_number": issue_number, "skipped": True, "reason": skip_reason}

    existing_pr = _find_existing_copilot_pr(gateway.list_open_prs(repo), issue_number)
    if existing_pr is not None:
        return {
            "issue_number": issue_number,
            "skipped": True,
            "reason": f"existing_pr:#{existing_pr}",
        }

    custom_instructions = (
        f"Capture and lock `.intent/issue-{issue_number}/intent.md` for Issue "
        f"#{issue_number} on base branch `main`. If blocking questions exist, post "
        f"a one-way comment via `issue-reply.yaml` with `include_session_link: true` "
        f"asking the user to reply in this Copilot session. When locked, post a final "
        f"structured summary via `issue-reply.yaml` with `labels` matching "
        f"`## Classification` and reference only `Relates to #{issue_number}` "
        f"in the PR."
    )
    gateway.assign_copilot_agent(
        repo,
        issue_number,
        "main",
        "intent-specifier",
        custom_instructions,
    )
    return {"issue_number": issue_number, "skipped": False}


def main() -> int:
    """CLI entrypoint for intent triage assignment."""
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

    gateway = GhCliTriageGateway(app_token=app_token, copilot_token=copilot_token)
    result = triage_issue(gateway, repo=repo, issue_number=int(issue_raw))
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
