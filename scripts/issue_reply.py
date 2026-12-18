"""Post a formatted reply and assign validated labels on a GitHub issue."""

from __future__ import annotations

import json
import os
import subprocess  # nosec B404
import sys
from typing import Any, Protocol

AGENT_CONFIGS: dict[str, tuple[str, str]] = {
    "intent-specifier": ("<!-- intent-specifier-agent -->", "intent:awaiting-reply"),
    "acceptance-tester": (
        "<!-- acceptance-tester-agent -->",
        "acceptance:awaiting-reply",
    ),
}


class IssueReplyGateway(Protocol):
    """Protocol abstracting GitHub CLI operations for issue reply orchestration."""

    def get_repo_labels(self, repo: str) -> set[str]:
        """Return existing label names in the repository."""

    def get_issue_labels(self, repo: str, issue_number: str) -> set[str]:
        """Return label names currently applied to the issue."""

    def post_issue_comment(self, repo: str, issue_number: str, body: str) -> None:
        """Post a comment on an issue."""

    def add_issue_labels(self, repo: str, issue_number: str, labels: list[str]) -> None:
        """Add labels to an issue."""

    def remove_issue_label(self, repo: str, issue_number: str, label: str) -> None:
        """Remove a label from an issue."""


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

    def get_issue_labels(self, repo: str, issue_number: str) -> set[str]:
        raw = self._run_gh(
            ["issue", "view", issue_number, "--repo", repo, "--json", "labels"]
        )
        data: dict[str, list[dict[str, Any]]] = json.loads(raw)
        return {
            item["name"]
            for item in data.get("labels", [])
            if isinstance(item.get("name"), str)
        }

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

    def remove_issue_label(self, repo: str, issue_number: str, label: str) -> None:
        self._run_gh(
            [
                "issue",
                "edit",
                issue_number,
                "--repo",
                repo,
                "--remove-label",
                label,
            ]
        )


def handle_issue_reply(
    gateway: IssueReplyGateway,
    *,
    repo: str,
    issue_number: str,
    body: str,
    raw_labels: str = "",
    awaiting_reply: bool = False,
    agent_name: str = "intent-specifier",
) -> None:
    """Validate inputs, post issue comment, and update issue labels."""
    if agent_name not in AGENT_CONFIGS:
        raise ValueError(f"Unsupported AGENT_NAME: {agent_name!r}")
    if not repo:
        raise ValueError("REPO environment variable is required.")
    if not issue_number.isdigit() or int(issue_number) <= 0:
        raise ValueError(f"Invalid ISSUE_NUMBER: {issue_number!r}")
    if not body.strip():
        raise ValueError("REPLY_BODY cannot be empty.")

    agent_marker, awaiting_reply_label = AGENT_CONFIGS[agent_name]
    formatted_body = body.strip()
    if agent_marker not in formatted_body:
        formatted_body = f"{formatted_body}\n\n{agent_marker}"

    available_labels = gateway.get_repo_labels(repo)
    requested_labels = [
        lbl.strip().strip("`") for lbl in raw_labels.split(",") if lbl.strip()
    ]
    valid_labels = [lbl for lbl in requested_labels if lbl in available_labels]

    if (
        awaiting_reply
        and awaiting_reply_label in available_labels
        and awaiting_reply_label not in valid_labels
    ):
        valid_labels.append(awaiting_reply_label)

    gateway.post_issue_comment(repo, issue_number, formatted_body)

    if valid_labels:
        gateway.add_issue_labels(repo, issue_number, valid_labels)

    if not awaiting_reply:
        current_labels = gateway.get_issue_labels(repo, issue_number)
        if awaiting_reply_label in current_labels:
            gateway.remove_issue_label(repo, issue_number, awaiting_reply_label)


def main() -> int:
    """CLI entrypoint for issue reply orchestration."""
    repo = os.environ.get("REPO", "").strip()
    issue_number = os.environ.get("ISSUE_NUMBER", "").strip()
    body = os.environ.get("REPLY_BODY", "").strip()
    raw_labels = os.environ.get("REPLY_LABELS", "")
    awaiting_reply = os.environ.get("AWAITING_REPLY", "false").strip().lower() == "true"
    agent_name = (
        os.environ.get("AGENT_NAME", "intent-specifier").strip() or "intent-specifier"
    )

    try:
        handle_issue_reply(
            GhCliIssueReplyGateway(),
            repo=repo,
            issue_number=issue_number,
            body=body,
            raw_labels=raw_labels,
            awaiting_reply=awaiting_reply,
            agent_name=agent_name,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
