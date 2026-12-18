"""Post issue replies, manage labels, and resolve internal-only sub-issues."""

from __future__ import annotations

import json
import os
import re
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

_SUB_ISSUE_FOR_RE = re.compile(r"<!--\s*acceptance-sub-issue-for:\s*#(\d+)\s*-->")
_BASE_BRANCH_RE = re.compile(r"<!--\s*base-branch:\s*([^\s>]+)\s*-->")


class IssueReplyGateway(Protocol):
    """Protocol abstracting GitHub CLI operations for issue reply orchestration."""

    def get_repo_labels(self, repo: str) -> set[str]:
        """Return existing label names in the repository."""

    def get_issue(self, repo: str, issue_number: str) -> dict[str, Any]:
        """Return issue payload (state, body, labels)."""

    def get_issue_comments(self, repo: str, issue_number: str) -> list[dict[str, Any]]:
        """Return issue comments."""

    def post_issue_comment(self, repo: str, issue_number: str, body: str) -> None:
        """Post a comment on an issue."""

    def add_issue_labels(self, repo: str, issue_number: str, labels: list[str]) -> None:
        """Add labels to an issue."""

    def remove_issue_label(self, repo: str, issue_number: str, label: str) -> None:
        """Remove a label from an issue."""

    def close_issue(self, repo: str, issue_number: str) -> None:
        """Close an issue."""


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

    def get_issue(self, repo: str, issue_number: str) -> dict[str, Any]:
        raw = self._run_gh(
            [
                "issue",
                "view",
                issue_number,
                "--repo",
                repo,
                "--json",
                "state,body,labels",
            ]
        )
        result: dict[str, Any] = json.loads(raw)
        return result

    def get_issue_comments(self, repo: str, issue_number: str) -> list[dict[str, Any]]:
        raw = self._run_gh(
            ["api", f"/repos/{repo}/issues/{issue_number}/comments", "--paginate"]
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

    def close_issue(self, repo: str, issue_number: str) -> None:
        self._run_gh(["issue", "close", issue_number, "--repo", repo])


def _extract_label_names(issue_payload: dict[str, Any]) -> set[str]:
    raw_labels = issue_payload.get("labels")
    if not isinstance(raw_labels, list):
        return set()
    return {
        item["name"]
        for item in raw_labels
        if isinstance(item, dict) and isinstance(item.get("name"), str)
    }


def _parse_sub_issue_metadata(issue_body: str) -> tuple[str, str]:
    parent_match = _SUB_ISSUE_FOR_RE.search(issue_body)
    branch_match = _BASE_BRANCH_RE.search(issue_body)
    if not parent_match or not branch_match:
        raise ValueError(
            "no_acceptance_test=True requires an acceptance sub-issue containing "
            "'<!-- acceptance-sub-issue-for: #<N> -->' and "
            "'<!-- base-branch: <branch> -->'."
        )
    return parent_match.group(1), branch_match.group(1)


def handle_issue_reply(
    gateway: IssueReplyGateway,
    *,
    repo: str,
    issue_number: str,
    body: str,
    raw_labels: str = "",
    awaiting_reply: bool = False,
    agent_name: str = "intent-specifier",
    no_acceptance_test: bool = False,
) -> None:
    """Validate inputs, post reply, update labels, and optionally close sub-issue."""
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

    if no_acceptance_test:
        if agent_name != "acceptance-tester":
            raise ValueError(
                "no_acceptance_test=True is only supported for 'acceptance-tester'."
            )
        sub_issue = gateway.get_issue(repo, issue_number)
        parent_issue_number, base_branch = _parse_sub_issue_metadata(
            str(sub_issue.get("body") or "")
        )
        available_labels = gateway.get_repo_labels(repo)
        requested_labels = [
            lbl.strip().strip("`") for lbl in raw_labels.split(",") if lbl.strip()
        ]
        valid_labels = [lbl for lbl in requested_labels if lbl in available_labels]

        gateway.post_issue_comment(repo, issue_number, formatted_body)
        if valid_labels:
            gateway.add_issue_labels(repo, issue_number, valid_labels)
        if awaiting_reply_label in _extract_label_names(sub_issue):
            gateway.remove_issue_label(repo, issue_number, awaiting_reply_label)
        if str(sub_issue.get("state") or "").upper() != "CLOSED":
            gateway.close_issue(repo, issue_number)

        parent_marker = (
            f"<!-- acceptance-not-applicable-for: #{parent_issue_number} -->"
        )
        parent_comments = gateway.get_issue_comments(repo, parent_issue_number)
        if not any(parent_marker in str(c.get("body") or "") for c in parent_comments):
            parent_comment = (
                f"No black-box acceptance specification required for `{base_branch}` "
                f"(verified on sub-issue #{issue_number}). Ready for feature "
                "implementation.\n\n"
                f"{agent_marker}\n"
                f"{parent_marker}"
            )
            gateway.post_issue_comment(repo, parent_issue_number, parent_comment)
        return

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
        current_issue = gateway.get_issue(repo, issue_number)
        if awaiting_reply_label in _extract_label_names(current_issue):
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
    no_acceptance_test = (
        os.environ.get("NO_ACCEPTANCE_TEST", "false").strip().lower() == "true"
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
            no_acceptance_test=no_acceptance_test,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
