"""Unit tests for scripts/issue_reply.py."""

from __future__ import annotations

from typing import Any

import pytest
from scripts.issue_reply import handle_issue_reply, main


class FakeIssueReplyGateway:
    """In-memory stub implementing IssueReplyGateway."""

    def __init__(
        self,
        *,
        repo_labels: set[str] | None = None,
        issues: dict[str, dict[str, Any]] | None = None,
        comments: dict[str, list[dict[str, Any]]] | None = None,
        fail_on_comment: bool = False,
    ) -> None:
        self.repo_labels = set(
            repo_labels or {"intent:awaiting-reply", "acceptance:awaiting-reply"}
        )
        self.issues = dict(issues or {})
        self.comments = dict(comments or {})
        self.fail_on_comment = fail_on_comment
        self.posted_comments: list[tuple[str, str]] = []
        self.added_labels: list[tuple[str, list[str]]] = []
        self.removed_labels: list[tuple[str, str]] = []
        self.closed_issues: list[str] = []

    def get_repo_labels(self, repo: str) -> set[str]:
        return set(self.repo_labels)

    def get_issue(self, repo: str, issue_number: str) -> dict[str, Any]:
        return dict(
            self.issues.get(issue_number, {"state": "OPEN", "body": "", "labels": []})
        )

    def get_issue_comments(self, repo: str, issue_number: str) -> list[dict[str, Any]]:
        return list(self.comments.get(issue_number, []))

    def post_issue_comment(self, repo: str, issue_number: str, body: str) -> None:
        if self.fail_on_comment:
            raise RuntimeError("API error")
        self.posted_comments.append((issue_number, body))

    def add_issue_labels(self, repo: str, issue_number: str, labels: list[str]) -> None:
        self.added_labels.append((issue_number, labels))

    def remove_issue_label(self, repo: str, issue_number: str, label: str) -> None:
        self.removed_labels.append((issue_number, label))

    def close_issue(self, repo: str, issue_number: str) -> None:
        self.closed_issues.append(issue_number)


def test_given_internal_sub_issue_when_resolving_no_acceptance_test_then_posts_reply_closes_sub_issue_and_notifies_parent() -> (
    None
):
    gateway = FakeIssueReplyGateway(
        issues={
            "201": {
                "state": "OPEN",
                "body": "<!-- acceptance-sub-issue-for: #100 -->\n<!-- base-branch: chore/issue-100 -->",
                "labels": [{"name": "acceptance:awaiting-reply"}],
            }
        }
    )

    handle_issue_reply(
        gateway,
        repo="org/repo",
        issue_number="201",
        body="Internal-only CI change; no black-box acceptance test applies.",
        agent_name="acceptance-tester",
        no_acceptance_test=True,
    )

    assert gateway.removed_labels == [("201", "acceptance:awaiting-reply")]
    assert gateway.closed_issues == ["201"]
    assert gateway.posted_comments[0][0] == "201"
    assert "<!-- acceptance-tester-agent -->" in gateway.posted_comments[0][1]
    assert gateway.posted_comments[1][0] == "100"
    assert "chore/issue-100" in gateway.posted_comments[1][1]
    assert (
        "<!-- acceptance-not-applicable-for: #100 -->" in gateway.posted_comments[1][1]
    )


def test_given_parent_already_notified_when_resolving_no_acceptance_test_then_skips_duplicate_parent_comment() -> (
    None
):
    gateway = FakeIssueReplyGateway(
        issues={
            "201": {
                "state": "OPEN",
                "body": "<!-- acceptance-sub-issue-for: #100 -->\n<!-- base-branch: chore/issue-100 -->",
                "labels": [],
            }
        },
        comments={
            "100": [
                {
                    "body": "Already notified <!-- acceptance-not-applicable-for: #100 -->"
                }
            ]
        },
    )

    handle_issue_reply(
        gateway,
        repo="org/repo",
        issue_number="201",
        body="No acceptance test needed.",
        agent_name="acceptance-tester",
        no_acceptance_test=True,
    )

    assert len(gateway.posted_comments) == 1
    assert gateway.posted_comments[0][0] == "201"


def test_given_non_sub_issue_when_no_acceptance_test_true_then_raises_value_error_before_mutating() -> (
    None
):
    gateway = FakeIssueReplyGateway(
        issues={"100": {"state": "OPEN", "body": "Regular parent issue", "labels": []}}
    )

    with pytest.raises(ValueError, match="acceptance-sub-issue-for"):
        handle_issue_reply(
            gateway,
            repo="org/repo",
            issue_number="100",
            body="Should fail",
            agent_name="acceptance-tester",
            no_acceptance_test=True,
        )

    assert gateway.posted_comments == []
    assert gateway.closed_issues == []


def test_given_intent_specifier_when_no_acceptance_test_true_then_raises_value_error() -> (
    None
):
    gateway = FakeIssueReplyGateway()

    with pytest.raises(ValueError, match="acceptance-tester"):
        handle_issue_reply(
            gateway,
            repo="org/repo",
            issue_number="201",
            body="Invalid agent",
            agent_name="intent-specifier",
            no_acceptance_test=True,
        )


def test_given_gateway_failure_when_posting_reply_then_propagates_runtime_error() -> (
    None
):
    gateway = FakeIssueReplyGateway(fail_on_comment=True)

    with pytest.raises(RuntimeError, match="API error"):
        handle_issue_reply(
            gateway,
            repo="org/repo",
            issue_number="100",
            body="Hello",
            awaiting_reply=True,
            agent_name="intent-specifier",
        )


def test_given_empty_body_when_running_issue_reply_main_then_returns_non_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REPO", "org/repo")
    monkeypatch.setenv("ISSUE_NUMBER", "100")
    monkeypatch.setenv("REPLY_BODY", "")

    assert main() == 1
