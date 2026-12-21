"""Close an acceptance sub-issue labeled not-applicable and notify parent issue."""

from __future__ import annotations

import json
import os
import re
import subprocess  # nosec B404
import sys
from typing import Any, Protocol

_NOT_APPLICABLE_LABEL = "acceptance:not-applicable"
_SUB_ISSUE_FOR_RE = re.compile(r"<!--\s*acceptance-sub-issue-for:\s*#(\d+)\s*-->")
_BASE_BRANCH_RE = re.compile(r"<!--\s*base-branch:\s*([^\s>]+)\s*-->")


class NotApplicableGateway(Protocol):
    """Protocol abstracting GitHub CLI calls for not-applicable sub-issue closure."""

    def get_issue(self, repo: str, issue_number: str) -> dict[str, Any]:
        """Return issue payload (state, body, labels)."""

    def get_issue_comments(self, repo: str, issue_number: str) -> list[dict[str, Any]]:
        """Return issue comments."""

    def post_issue_comment(self, repo: str, issue_number: str, body: str) -> None:
        """Post a comment on an issue."""

    def remove_issue_label(self, repo: str, issue_number: str, label: str) -> None:
        """Remove a label from an issue."""

    def close_issue(self, repo: str, issue_number: str) -> None:
        """Close an issue."""


class GhCliNotApplicableGateway:
    """NotApplicableGateway implementation backed by the gh CLI."""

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


def _resolve_not_applicable_with_parent(
    gateway: NotApplicableGateway,
    *,
    repo: str,
    sub_issue_number: str,
) -> tuple[bool, str | None]:
    if not repo or "/" not in repo:
        raise ValueError("REPO must be in 'owner/name' format.")
    if not sub_issue_number.isdigit() or int(sub_issue_number) <= 0:
        raise ValueError(f"Invalid ISSUE_NUMBER: {sub_issue_number!r}")

    sub_issue = gateway.get_issue(repo, sub_issue_number)
    labels = _extract_label_names(sub_issue)
    if _NOT_APPLICABLE_LABEL not in labels:
        return False, None

    body = str(sub_issue.get("body") or "")
    parent_match = _SUB_ISSUE_FOR_RE.search(body)
    branch_match = _BASE_BRANCH_RE.search(body)
    if not parent_match or not branch_match:
        return False, None

    parent_issue_number = parent_match.group(1)
    base_branch = branch_match.group(1)

    if str(sub_issue.get("state") or "").upper() != "CLOSED":
        gateway.close_issue(repo, sub_issue_number)

    parent_marker = f"<!-- acceptance-not-applicable-for: #{parent_issue_number} -->"
    parent_comments = gateway.get_issue_comments(repo, parent_issue_number)
    if not any(parent_marker in str(c.get("body") or "") for c in parent_comments):
        parent_comment = (
            f"No black-box acceptance specification required for `{base_branch}` "
            f"(verified on sub-issue #{sub_issue_number}). Ready for feature "
            "implementation.\n\n"
            f"{parent_marker}"
        )
        gateway.post_issue_comment(repo, parent_issue_number, parent_comment)

    return True, parent_issue_number


def resolve_not_applicable_sub_issue(
    gateway: NotApplicableGateway,
    *,
    repo: str,
    sub_issue_number: str,
) -> bool:
    """Close acceptance sub-issue labeled acceptance:not-applicable and notify parent.

    Returns True when resolved, or False if the issue does not carry the label/markers.
    """
    resolved, _ = _resolve_not_applicable_with_parent(
        gateway, repo=repo, sub_issue_number=sub_issue_number
    )
    return resolved


def main() -> int:
    """CLI entrypoint for resolving acceptance:not-applicable sub-issues."""
    repo = os.environ.get("REPO", "").strip()
    issue_number = os.environ.get("ISSUE_NUMBER", "").strip()

    try:
        resolved, parent_issue_number = _resolve_not_applicable_with_parent(
            GhCliNotApplicableGateway(),
            repo=repo,
            sub_issue_number=issue_number,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    github_output = os.environ.get("GITHUB_OUTPUT", "").strip()
    if github_output:
        with open(github_output, "a", encoding="utf-8") as handle:
            handle.write(f"resolved={'true' if resolved else 'false'}\n")
            if parent_issue_number:
                handle.write(f"parent_issue_number={parent_issue_number}\n")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
