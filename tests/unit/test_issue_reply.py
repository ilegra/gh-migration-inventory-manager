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
        open_prs: list[dict[str, Any]] | None = None,
        fail_on_comment: bool = False,
    ) -> None:
        self.repo_labels = set(
            repo_labels or {"acceptance:not-applicable", "bug", "enhancement"}
        )
        self.open_prs = list(open_prs or [])
        self.fail_on_comment = fail_on_comment
        self.posted_comments: list[tuple[str, str]] = []
        self.added_labels: list[tuple[str, list[str]]] = []

    def get_repo_labels(self, repo: str) -> set[str]:
        return set(self.repo_labels)

    def list_open_prs(self, repo: str) -> list[dict[str, Any]]:
        return list(self.open_prs)

    def post_issue_comment(self, repo: str, issue_number: str, body: str) -> None:
        if self.fail_on_comment:
            raise RuntimeError("API error")
        self.posted_comments.append((issue_number, body))

    def add_issue_labels(self, repo: str, issue_number: str, labels: list[str]) -> None:
        self.added_labels.append((issue_number, labels))


def test_given_session_link_requested_with_open_copilot_pr_when_handling_reply_then_appends_pr_and_agents_links() -> (
    None
):
    gateway = FakeIssueReplyGateway(
        open_prs=[
            {
                "number": 215,
                "url": "https://github.com/org/repo/pull/215",
                "headRefName": "copilot/issue-201",
                "title": "Clarify CLI flag",
                "body": "Relates to #201",
                "files": [],
            }
        ]
    )

    handle_issue_reply(
        gateway,
        repo="org/repo",
        issue_number="201",
        body="Need clarification on CLI flag.",
        raw_labels="`bug`, nonexistent-label",
        include_session_link=True,
    )

    assert len(gateway.posted_comments) == 1
    issue_num, comment = gateway.posted_comments[0]
    assert issue_num == "201"
    assert "PR #215 (Draft PR & Copilot session)" in comment
    assert "https://github.com/org/repo/pull/215" in comment
    assert "https://github.com/org/repo/agents" in comment
    assert gateway.added_labels == [("201", ["bug"])]


def test_given_explicit_session_url_when_handling_reply_then_uses_provided_url() -> (
    None
):
    gateway = FakeIssueReplyGateway()

    handle_issue_reply(
        gateway,
        repo="org/repo",
        issue_number="201",
        body="Please confirm scope.",
        include_session_link=True,
        session_url="https://github.com/org/repo/sessions/abc123",
    )

    assert len(gateway.posted_comments) == 1
    assert (
        "https://github.com/org/repo/sessions/abc123" in gateway.posted_comments[0][1]
    )


def test_given_session_link_requested_without_matching_pr_when_handling_reply_then_falls_back_to_agents_tab() -> (
    None
):
    gateway = FakeIssueReplyGateway(open_prs=[])

    handle_issue_reply(
        gateway,
        repo="org/repo",
        issue_number="201",
        body="Need reproduction steps.",
        include_session_link=True,
    )

    assert len(gateway.posted_comments) == 1
    comment = gateway.posted_comments[0][1]
    assert "https://github.com/org/repo/agents" in comment


def test_given_session_link_disabled_when_handling_reply_then_posts_body_unchanged_with_valid_labels() -> (
    None
):
    gateway = FakeIssueReplyGateway()

    handle_issue_reply(
        gateway,
        repo="org/repo",
        issue_number="201",
        body="Internal-only CI change; no black-box acceptance test applies.",
        raw_labels="acceptance:not-applicable",
        include_session_link=False,
    )

    assert gateway.posted_comments == [
        ("201", "Internal-only CI change; no black-box acceptance test applies.")
    ]
    assert gateway.added_labels == [("201", ["acceptance:not-applicable"])]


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
        )


def test_given_empty_body_when_running_issue_reply_main_then_returns_non_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REPO", "org/repo")
    monkeypatch.setenv("ISSUE_NUMBER", "100")
    monkeypatch.setenv("REPLY_BODY", "")

    assert main() == 1
