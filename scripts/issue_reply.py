"""Post a one-way comment (with optional session link) and labels on an issue."""

from __future__ import annotations

import json
import os
import re
import subprocess  # nosec B404
import sys
from typing import Any, Protocol


class IssueReplyGateway(Protocol):
    """Protocol abstracting GitHub CLI operations for one-way issue comments."""

    def get_repo_labels(self, repo: str) -> set[str]:
        """Return existing label names in the repository."""

    def list_open_prs(self, repo: str) -> list[dict[str, Any]]:
        """Return open PRs with number, url, headRefName, title, body, and files."""

    def post_issue_comment(self, repo: str, issue_number: str, body: str) -> None:
        """Post a comment on an issue."""

    def add_issue_labels(self, repo: str, issue_number: str, labels: list[str]) -> None:
        """Add labels to an issue."""


class GhCliIssueReplyGateway:
    """IssueReplyGateway implementation backed by the gh CLI."""

    def _run_gh(self, args: list[str], *, input_text: str | None = None) -> str:
        result = subprocess.run(  # nosec B603, B607
            ["gh", *args],
            input=input_text,
            text=True,
            capture_output=True,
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
                "number,url,headRefName,title,body,files",
            ]
        )
        result: list[dict[str, Any]] = json.loads(raw) if raw.strip() else []
        return result

    def post_issue_comment(self, repo: str, issue_number: str, body: str) -> None:
        self._run_gh(
            ["issue", "comment", issue_number, "--repo", repo, "--body-file", "-"],
            input_text=body,
        )

    def add_issue_labels(self, repo: str, issue_number: str, labels: list[str]) -> None:
        self._run_gh(
            [
                "issue",
                "edit",
                issue_number,
                "--repo",
                repo,
                "--add-label",
                ",".join(labels),
            ]
        )


def _find_linked_copilot_pr(
    open_prs: list[dict[str, Any]], issue_number: str
) -> tuple[int | None, str]:
    """Find the open copilot/* PR linked to the issue, returning (number, url)."""
    ref_re = re.compile(rf"(?<!\w)#{re.escape(issue_number)}(?!\d)")
    intent_prefix = f".intent/issue-{issue_number}/"
    for pr in open_prs:
        if not str(pr.get("headRefName") or "").startswith("copilot/"):
            continue
        text = f"{pr.get('title') or ''}\n{pr.get('body') or ''}"
        files = [
            str(f.get("path", ""))
            for f in (pr.get("files") or [])
            if isinstance(f, dict)
        ]
        if ref_re.search(text) or any(p.startswith(intent_prefix) for p in files):
            num = pr.get("number")
            url = str(pr.get("url") or "")
            if url:
                return (num if isinstance(num, int) else None, url)
    return (None, "")


def _format_session_footer(repo: str, pr_number: int | None, target_url: str) -> str:
    """Render the footer directing the user to reply inside the Copilot session."""
    agents_url = f"https://github.com/{repo}/agents"
    if target_url:
        link_label = (
            f"PR #{pr_number} (Draft PR & Copilot session)"
            if pr_number is not None
            else "Copilot session"
        )
        return (
            "\n\n---\n"
            "> **Waiting for reply in the Copilot session** "
            f"(do not reply on this issue): [{link_label}]({target_url}) "
            f"· [Agents tab]({agents_url})"
        )
    return (
        "\n\n---\n"
        "> **Waiting for reply in the Copilot session** "
        "(do not reply on this issue): open the active session in the "
        f"[Repository Agents tab]({agents_url})."
    )


def handle_issue_reply(
    gateway: IssueReplyGateway,
    *,
    repo: str,
    issue_number: str,
    body: str,
    raw_labels: str = "",
    include_session_link: bool = False,
    session_url: str = "",
) -> None:
    """Validate inputs, optionally append session link, post comment, and add labels."""
    if not repo:
        raise ValueError("REPO environment variable is required.")
    if not issue_number.isdigit() or int(issue_number) <= 0:
        raise ValueError(f"Invalid ISSUE_NUMBER: {issue_number!r}")
    if not body.strip():
        raise ValueError("REPLY_BODY cannot be empty.")

    formatted_body = body.strip()
    if include_session_link:
        target_url = session_url.strip()
        pr_number: int | None = None
        if not target_url:
            pr_number, target_url = _find_linked_copilot_pr(
                gateway.list_open_prs(repo), issue_number
            )
        formatted_body += _format_session_footer(repo, pr_number, target_url)

    available_labels = gateway.get_repo_labels(repo)
    requested_labels = [
        lbl.strip().strip("`") for lbl in raw_labels.split(",") if lbl.strip()
    ]
    valid_labels = [lbl for lbl in requested_labels if lbl in available_labels]

    gateway.post_issue_comment(repo, issue_number, formatted_body)

    if valid_labels:
        gateway.add_issue_labels(repo, issue_number, valid_labels)


def main() -> int:
    """CLI entrypoint for one-way issue comment orchestration."""
    repo = os.environ.get("REPO", "").strip()
    issue_number = os.environ.get("ISSUE_NUMBER", "").strip()
    body = os.environ.get("REPLY_BODY", "").strip()
    raw_labels = os.environ.get("REPLY_LABELS", "")
    include_session_link = (
        os.environ.get("INCLUDE_SESSION_LINK", "false").strip().lower() == "true"
    )
    session_url = os.environ.get("SESSION_URL", "").strip()

    try:
        handle_issue_reply(
            GhCliIssueReplyGateway(),
            repo=repo,
            issue_number=issue_number,
            body=body,
            raw_labels=raw_labels,
            include_session_link=include_session_link,
            session_url=session_url,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
