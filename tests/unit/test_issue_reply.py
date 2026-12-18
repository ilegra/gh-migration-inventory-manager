"""Unit tests for scripts/issue_reply.py."""

from __future__ import annotations

import pytest
from scripts.issue_reply import handle_issue_reply, main


class FakeIssueReplyGateway:
    """In-memory stub implementing IssueReplyGateway."""

    def __init__(
        self,
        *,
        repo_labels: set[str] | None = None,
        issue_labels: dict[str, set[str]] | None = None,
        fail_on_comment: bool = False,
    ) -> None:
        self.repo_labels = set(
            repo_labels
            or {
                "intent:awaiting-reply",
                "acceptance:awaiting-reply",
                "acceptance:not-applicable",
                "bug",
            }
        )
        self.issue_labels = {k: set(v) for k, v in (issue_labels or {}).items()}
        self.fail_on_comment = fail_on_comment
        self.posted_comments: list[tuple[str, str]] = []
        self.added_labels: list[tuple[str, list[str]]] = []
        self.removed_labels: list[tuple[str, str]] = []

    def get_repo_labels(self, repo: str) -> set[str]:
        return set(self.repo_labels)

    def get_issue_labels(self, repo: str, issue_number: str) -> set[str]:
        return set(self.issue_labels.get(issue_number, set()))

    def post_issue_comment(self, repo: str, issue_number: str, body: str) -> None:
        if self.fail_on_comment:
            raise RuntimeError("API error")
        self.posted_comments.append((issue_number, body))

    def add_issue_labels(self, repo: str, issue_number: str, labels: list[str]) -> None:
        self.issue_labels.setdefault(issue_number, set()).update(labels)
        self.added_labels.append((issue_number, labels))

    def remove_issue_label(self, repo: str, issue_number: str, label: str) -> None:
        self.issue_labels.setdefault(issue_number, set()).discard(label)
        self.removed_labels.append((issue_number, label))


def test_given_valid_reply_with_awaiting_reply_true_when_handling_reply_then_posts_comment_and_adds_awaiting_label() -> (
    None
):
    gateway = FakeIssueReplyGateway()

    handle_issue_reply(
        gateway,
        repo="org/repo",
        issue_number="201",
        body="Need clarification on CLI flag.",
        raw_labels="`bug`, nonexistent-label",
        awaiting_reply=True,
        agent_name="acceptance-tester",
    )

    assert len(gateway.posted_comments) == 1
    assert gateway.posted_comments[0][0] == "201"
    assert "<!-- acceptance-tester-agent -->" in gateway.posted_comments[0][1]
    assert gateway.added_labels == [("201", ["bug", "acceptance:awaiting-reply"])]
    assert gateway.removed_labels == []


def test_given_not_applicable_label_and_awaiting_false_when_handling_reply_then_applies_label_and_removes_awaiting_label() -> (
    None
):
    gateway = FakeIssueReplyGateway(issue_labels={"201": {"acceptance:awaiting-reply"}})

    handle_issue_reply(
        gateway,
        repo="org/repo",
        issue_number="201",
        body="Internal-only CI change; no black-box acceptance test applies.",
        raw_labels="acceptance:not-applicable",
        awaiting_reply=False,
        agent_name="acceptance-tester",
    )

    assert gateway.added_labels == [("201", ["acceptance:not-applicable"])]
    assert gateway.removed_labels == [("201", "acceptance:awaiting-reply")]


def test_given_unsupported_agent_when_handling_reply_then_raises_value_error() -> None:
    gateway = FakeIssueReplyGateway()

    with pytest.raises(ValueError, match="Unsupported AGENT_NAME"):
        handle_issue_reply(
            gateway,
            repo="org/repo",
            issue_number="201",
            body="Hello",
            agent_name="unknown-agent",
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
