"""Safely update the single Implementation Sub-Issue body and labels."""

from __future__ import annotations

import json
import os
import re
import subprocess  # nosec B404
import sys
from typing import Any, Protocol

from scripts.implementation.validate_plan import validate_markdown_plan

_IMPL_MARKER_RE = re.compile(r"<!--\s*impl-sub-issue-for:\s*#\d+\s*-->")
_CHECKED_BOX_RE = re.compile(r"^-\s*\[[xX]\]", flags=re.MULTILINE)


class SubIssueUpdateGateway(Protocol):
    """Protocol abstracting GitHub CLI operations for updating an Impl Sub-Issue."""

    def get_issue(self, repo: str, issue_number: str) -> dict[str, Any]:
        """Return issue payload including body."""

    def get_repo_labels(self, repo: str) -> set[str]:
        """Return existing label names in the repository."""

    def update_issue_body(self, repo: str, issue_number: str, body: str) -> None:
        """Replace the body of an issue."""

    def add_issue_labels(self, repo: str, issue_number: str, labels: list[str]) -> None:
        """Add labels to an issue."""

    def remove_issue_labels(
        self, repo: str, issue_number: str, labels: list[str]
    ) -> None:
        """Remove labels from an issue."""


class GhCliSubIssueUpdateGateway:
    """SubIssueUpdateGateway implementation backed by the gh CLI."""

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
        raw = self._run_gh(["api", f"/repos/{repo}/issues/{issue_number}"])
        result: dict[str, Any] = json.loads(raw)
        return result

    def get_repo_labels(self, repo: str) -> set[str]:
        raw = self._run_gh(
            ["label", "list", "--repo", repo, "--limit", "100", "--json", "name"]
        )
        data: list[dict[str, str]] = json.loads(raw) if raw.strip() else []
        return {item["name"] for item in data if "name" in item}

    def update_issue_body(self, repo: str, issue_number: str, body: str) -> None:
        self._run_gh(
            ["issue", "edit", issue_number, "--repo", repo, "--body-file", "-"],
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

    def remove_issue_labels(
        self, repo: str, issue_number: str, labels: list[str]
    ) -> None:
        self._run_gh(
            [
                "issue",
                "edit",
                issue_number,
                "--repo",
                repo,
                "--remove-label",
                ",".join(labels),
            ]
        )


def _parse_labels(raw: str) -> list[str]:
    return [lbl.strip().strip("`") for lbl in raw.split(",") if lbl.strip()]


def handle_sub_issue_update(
    gateway: SubIssueUpdateGateway,
    *,
    repo: str,
    sub_issue_number: str,
    body: str = "",
    raw_add_labels: str = "",
    raw_remove_labels: str = "",
    enforce_unchecked_on_plan: bool = False,
) -> None:
    """Validate target marker and DAG plan before updating the Impl Sub-Issue."""
    if not repo or "/" not in repo:
        raise ValueError("REPO must be in 'owner/name' format.")
    if not sub_issue_number.isdigit() or int(sub_issue_number) <= 0:
        raise ValueError(f"Invalid SUB_ISSUE_NUMBER: {sub_issue_number!r}")

    existing = gateway.get_issue(repo, sub_issue_number)
    existing_body = str(existing.get("body") or "")
    if not _IMPL_MARKER_RE.search(existing_body):
        raise ValueError(
            f"Issue #{sub_issue_number} is not an Implementation Sub-Issue "
            "(missing <!-- impl-sub-issue-for: #N --> marker)."
        )

    add_requested = _parse_labels(raw_add_labels)
    remove_requested = _parse_labels(raw_remove_labels)

    if not body.strip() and not add_requested and not remove_requested:
        raise ValueError(
            "At least one of body, add_labels, or remove_labels is required."
        )

    if body.strip():
        normalized_body = body.strip() + "\n"
        if not _IMPL_MARKER_RE.search(normalized_body):
            raise ValueError(
                "Updated body must retain <!-- impl-sub-issue-for: #N --> marker."
            )
        validation = validate_markdown_plan(normalized_body)
        if not validation.is_valid:
            raise ValueError(
                "Invalid implementation plan DAG: " + "; ".join(validation.errors)
            )
        if enforce_unchecked_on_plan:
            normalized_body = _CHECKED_BOX_RE.sub("- [ ]", normalized_body)
        gateway.update_issue_body(repo, sub_issue_number, normalized_body)

    if add_requested or remove_requested:
        available = gateway.get_repo_labels(repo)
        valid_add = [lbl for lbl in add_requested if lbl in available]
        valid_remove = [lbl for lbl in remove_requested if lbl in available]
        if valid_add:
            gateway.add_issue_labels(repo, sub_issue_number, valid_add)
        if valid_remove:
            gateway.remove_issue_labels(repo, sub_issue_number, valid_remove)


def main() -> int:
    """CLI entrypoint for updating an Implementation Sub-Issue."""
    repo = os.environ.get("REPO", "").strip()
    sub_issue_number = os.environ.get("SUB_ISSUE_NUMBER", "").strip()
    body = os.environ.get("SUB_ISSUE_BODY", "")
    raw_add_labels = os.environ.get("ADD_LABELS", "")
    raw_remove_labels = os.environ.get("REMOVE_LABELS", "")
    enforce_unchecked = (
        os.environ.get("ENFORCE_UNCHECKED_ON_PLAN", "false").strip().lower() == "true"
    )

    try:
        handle_sub_issue_update(
            GhCliSubIssueUpdateGateway(),
            repo=repo,
            sub_issue_number=sub_issue_number,
            body=body,
            raw_add_labels=raw_add_labels,
            raw_remove_labels=raw_remove_labels,
            enforce_unchecked_on_plan=enforce_unchecked,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
