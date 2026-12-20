"""Unit tests for scripts/intent/triage_issue.py."""

from __future__ import annotations

from typing import Any

import pytest
from scripts.intent.triage_issue import main, triage_issue


class FakeTriageGateway:
    """In-memory stub implementing TriageGitHubGateway."""

    def __init__(
        self,
        *,
        issue: dict[str, Any] | None = None,
        has_parent: bool = False,
        open_prs: list[dict[str, Any]] | None = None,
        fail_on_assign: bool = False,
    ) -> None:
        self.issue = issue or {
            "number": 192,
            "state": "open",
            "title": "Support Github as source origin",
            "body": "Need Github org discovery.",
        }
        self.has_parent = has_parent
        self.open_prs = list(open_prs or [])
        self.fail_on_assign = fail_on_assign
        self.assignments: list[dict[str, Any]] = []

    def get_issue(self, repo: str, issue_number: int) -> dict[str, Any]:
        return dict(self.issue)

    def has_parent_issue(self, repo: str, issue_number: int) -> bool:
        return self.has_parent

    def list_open_prs(self, repo: str) -> list[dict[str, Any]]:
        return list(self.open_prs)

    def assign_copilot_agent(
        self,
        repo: str,
        issue_number: int,
        base_branch: str,
        custom_agent: str,
        custom_instructions: str,
    ) -> None:
        if self.fail_on_assign:
            raise RuntimeError("Assignment API failed")
        self.assignments.append(
            {
                "repo": repo,
                "issue_number": issue_number,
                "base_branch": base_branch,
                "custom_agent": custom_agent,
                "custom_instructions": custom_instructions,
            }
        )


def test_given_open_top_level_issue_without_copilot_pr_when_triaging_then_assigns_intent_specifier() -> (
    None
):
    gateway = FakeTriageGateway()

    result = triage_issue(gateway, repo="ilegra/repo", issue_number=192)

    assert result == {"issue_number": 192, "skipped": False}
    assert len(gateway.assignments) == 1
    assert gateway.assignments[0]["issue_number"] == 192
    assert gateway.assignments[0]["base_branch"] == "main"
    assert gateway.assignments[0]["custom_agent"] == "intent-specifier"
    assert "include_session_link: true" in gateway.assignments[0]["custom_instructions"]


def test_given_existing_open_copilot_pr_when_triaging_then_skips_idempotently() -> None:
    gateway = FakeTriageGateway(
        open_prs=[
            {
                "number": 210,
                "headRefName": "copilot/issue-192",
                "title": "Intent for #192",
                "body": "Relates to #192",
                "files": [],
            }
        ]
    )

    result = triage_issue(gateway, repo="ilegra/repo", issue_number=192)

    assert result == {
        "issue_number": 192,
        "skipped": True,
        "reason": "existing_pr:#210",
    }
    assert gateway.assignments == []


@pytest.mark.parametrize(
    ("issue_payload", "has_parent", "expected_reason"),
    [
        (
            {
                "number": 193,
                "state": "open",
                "pull_request": {"url": "https://api.github.com/pulls/193"},
            },
            False,
            "pull_request",
        ),
        (
            {"number": 194, "state": "closed", "body": "Done"},
            False,
            "closed",
        ),
        (
            {
                "number": 195,
                "state": "open",
                "body": "<!-- acceptance-sub-issue-for: #192 -->",
            },
            False,
            "acceptance_sub_issue",
        ),
        (
            {"number": 196, "state": "open", "body": "Child task"},
            True,
            "sub_issue",
        ),
    ],
)
def test_given_ineligible_issue_when_triaging_then_skips_without_assignment(
    issue_payload: dict[str, Any],
    has_parent: bool,
    expected_reason: str,
) -> None:
    gateway = FakeTriageGateway(issue=issue_payload, has_parent=has_parent)

    result = triage_issue(
        gateway, repo="ilegra/repo", issue_number=int(issue_payload["number"])
    )

    assert result == {
        "issue_number": int(issue_payload["number"]),
        "skipped": True,
        "reason": expected_reason,
    }
    assert gateway.assignments == []


def test_given_gateway_failure_when_assigning_then_propagates_runtime_error() -> None:
    gateway = FakeTriageGateway(fail_on_assign=True)

    with pytest.raises(RuntimeError, match="Assignment API failed"):
        triage_issue(gateway, repo="ilegra/repo", issue_number=192)


@pytest.mark.parametrize(
    ("repo", "issue_num", "gh_token", "copilot_token"),
    [
        ("invalid-repo", "192", "tok1", "tok2"),
        ("ilegra/repo", "0", "tok1", "tok2"),
        ("ilegra/repo", "abc", "tok1", "tok2"),
        ("ilegra/repo", "192", "", "tok2"),
        ("ilegra/repo", "192", "tok1", ""),
    ],
)
def test_given_invalid_env_when_running_triage_main_then_returns_non_zero(
    monkeypatch: pytest.MonkeyPatch,
    repo: str,
    issue_num: str,
    gh_token: str,
    copilot_token: str,
) -> None:
    monkeypatch.setenv("REPO", repo)
    monkeypatch.setenv("ISSUE_NUMBER", issue_num)
    monkeypatch.setenv("GH_TOKEN", gh_token)
    monkeypatch.setenv("COPILOT_GITHUB_TOKEN", copilot_token)

    assert main() == 1
