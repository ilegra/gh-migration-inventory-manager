"""Unit tests for scripts/acceptance/resolve_not_applicable.py."""

from __future__ import annotations

from typing import Any

import pytest
from scripts.acceptance.resolve_not_applicable import (
    main,
    resolve_not_applicable_sub_issue,
)


class FakeNotApplicableGateway:
    """In-memory stub implementing NotApplicableGateway."""

    def __init__(
        self,
        *,
        issues: dict[str, dict[str, Any]] | None = None,
        comments: dict[str, list[dict[str, Any]]] | None = None,
        fail_on_close: bool = False,
    ) -> None:
        self.issues = dict(issues or {})
        self.comments = dict(comments or {})
        self.fail_on_close = fail_on_close
        self.posted_comments: list[tuple[str, str]] = []
        self.removed_labels: list[tuple[str, str]] = []
        self.closed_issues: list[str] = []

    def get_issue(self, repo: str, issue_number: str) -> dict[str, Any]:
        return dict(
            self.issues.get(issue_number, {"state": "OPEN", "body": "", "labels": []})
        )

    def get_issue_comments(self, repo: str, issue_number: str) -> list[dict[str, Any]]:
        return list(self.comments.get(issue_number, []))

    def post_issue_comment(self, repo: str, issue_number: str, body: str) -> None:
        self.posted_comments.append((issue_number, body))

    def remove_issue_label(self, repo: str, issue_number: str, label: str) -> None:
        self.removed_labels.append((issue_number, label))

    def close_issue(self, repo: str, issue_number: str) -> None:
        if self.fail_on_close:
            raise RuntimeError("Close API failed")
        self.closed_issues.append(issue_number)


def test_given_labeled_acceptance_sub_issue_when_resolving_then_closes_sub_issue_and_notifies_parent() -> (
    None
):
    gateway = FakeNotApplicableGateway(
        issues={
            "201": {
                "state": "OPEN",
                "body": (
                    "<!-- acceptance-sub-issue-for: #100 -->\n"
                    "<!-- base-branch: chore/issue-100 -->"
                ),
                "labels": [
                    {"name": "acceptance:not-applicable"},
                ],
            }
        }
    )

    resolved = resolve_not_applicable_sub_issue(
        gateway, repo="org/repo", sub_issue_number="201"
    )

    assert resolved is True
    assert gateway.removed_labels == []
    assert gateway.closed_issues == ["201"]
    assert len(gateway.posted_comments) == 1
    assert gateway.posted_comments[0][0] == "100"
    assert "chore/issue-100" in gateway.posted_comments[0][1]
    assert (
        "<!-- acceptance-not-applicable-for: #100 -->" in gateway.posted_comments[0][1]
    )


def test_given_parent_already_notified_when_resolving_again_then_skips_duplicate_parent_comment() -> (
    None
):
    gateway = FakeNotApplicableGateway(
        issues={
            "201": {
                "state": "CLOSED",
                "body": (
                    "<!-- acceptance-sub-issue-for: #100 -->\n"
                    "<!-- base-branch: chore/issue-100 -->"
                ),
                "labels": [{"name": "acceptance:not-applicable"}],
            }
        },
        comments={
            "100": [{"body": "Ready <!-- acceptance-not-applicable-for: #100 -->"}]
        },
    )

    resolved = resolve_not_applicable_sub_issue(
        gateway, repo="org/repo", sub_issue_number="201"
    )

    assert resolved is True
    assert gateway.closed_issues == []
    assert gateway.posted_comments == []


def test_given_regular_parent_issue_labeled_not_applicable_when_resolving_then_returns_false_without_closing() -> (
    None
):
    gateway = FakeNotApplicableGateway(
        issues={
            "100": {
                "state": "OPEN",
                "body": "Regular parent issue without sub-issue markers",
                "labels": [{"name": "acceptance:not-applicable"}],
            }
        }
    )

    resolved = resolve_not_applicable_sub_issue(
        gateway, repo="org/repo", sub_issue_number="100"
    )

    assert resolved is False
    assert gateway.closed_issues == []
    assert gateway.posted_comments == []


def test_given_gateway_failure_when_closing_sub_issue_then_propagates_runtime_error() -> (
    None
):
    gateway = FakeNotApplicableGateway(
        issues={
            "201": {
                "state": "OPEN",
                "body": (
                    "<!-- acceptance-sub-issue-for: #100 -->\n"
                    "<!-- base-branch: chore/issue-100 -->"
                ),
                "labels": [{"name": "acceptance:not-applicable"}],
            }
        },
        fail_on_close=True,
    )

    with pytest.raises(RuntimeError, match="Close API failed"):
        resolve_not_applicable_sub_issue(
            gateway, repo="org/repo", sub_issue_number="201"
        )


def test_given_invalid_repo_when_running_resolve_main_then_returns_non_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REPO", "bad-repo")
    monkeypatch.setenv("ISSUE_NUMBER", "201")

    assert main() == 1


def test_given_resolved_sub_issue_when_running_main_then_writes_parent_issue_output(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
) -> None:
    output_file = tmp_path / "github_output.txt"
    gateway = FakeNotApplicableGateway(
        issues={
            "201": {
                "state": "CLOSED",
                "body": (
                    "<!-- acceptance-sub-issue-for: #100 -->\n"
                    "<!-- base-branch: feat/issue-100 -->"
                ),
                "labels": [{"name": "acceptance:not-applicable"}],
            }
        }
    )
    monkeypatch.setenv("REPO", "org/repo")
    monkeypatch.setenv("ISSUE_NUMBER", "201")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_file))
    monkeypatch.setattr(
        "scripts.acceptance.resolve_not_applicable.GhCliNotApplicableGateway",
        lambda: gateway,
    )

    assert main() == 0
    assert output_file.read_text(encoding="utf-8") == (
        "resolved=true\nparent_issue_number=100\n"
    )
