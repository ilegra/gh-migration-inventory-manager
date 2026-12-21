"""Unit tests for scripts/implementation/setup_implementation_workflow.py."""

from __future__ import annotations

from typing import Any

import pytest
from scripts.implementation.setup_implementation_workflow import (
    main,
    orchestrate_implementation_setup,
    resolve_branch_prefix,
)


class FakeGitHubGateway:
    """In-memory stub implementing GitHubGateway."""

    def __init__(
        self,
        *,
        repo_labels: set[str] | None = None,
        parent_issue: dict[str, Any] | None = None,
        sub_issues: list[dict[str, Any]] | None = None,
    ) -> None:
        self.repo_labels = set(repo_labels or set())
        self.parent_issue = parent_issue or {
            "number": 195,
            "title": "Add GitHub source",
            "labels": [{"name": "enhancement"}],
        }
        self.sub_issues = list(sub_issues or [])
        self.created_labels: list[str] = []
        self.created_issues: list[dict[str, Any]] = []
        self.attached_sub_issues: list[tuple[int, int]] = []
        self.assignments: list[dict[str, Any]] = []

    def get_repo_labels(self, repo: str) -> set[str]:
        return set(self.repo_labels)

    def create_label(self, repo: str, name: str, color: str, description: str) -> None:
        self.repo_labels.add(name)
        self.created_labels.append(name)

    def get_issue(self, repo: str, issue_number: int) -> dict[str, Any]:
        return dict(self.parent_issue)

    def list_sub_issues(
        self, repo: str, parent_issue_number: int
    ) -> list[dict[str, Any]]:
        return list(self.sub_issues)

    def create_issue(
        self, repo: str, title: str, body: str, labels: list[str]
    ) -> dict[str, Any]:
        created = {"number": 501, "id": 99501, "title": title, "body": body}
        self.created_issues.append(created)
        return created

    def attach_sub_issue(
        self, repo: str, parent_issue_number: int, sub_issue_id: int
    ) -> None:
        self.attached_sub_issues.append((parent_issue_number, sub_issue_id))

    def assign_copilot_agent(
        self,
        repo: str,
        issue_number: int,
        base_branch: str,
        custom_agent: str,
        custom_instructions: str,
    ) -> None:
        self.assignments.append(
            {
                "issue_number": issue_number,
                "base_branch": base_branch,
                "custom_agent": custom_agent,
                "custom_instructions": custom_instructions,
            }
        )


def test_given_parent_labels_when_resolving_branch_prefix_then_maps_correctly() -> None:
    assert resolve_branch_prefix({"bug"}) == "fix"
    assert resolve_branch_prefix({"enhancement"}) == "feat"
    assert resolve_branch_prefix({"documentation"}) == "chore"
    assert resolve_branch_prefix(set()) == "feat"


def test_given_no_existing_impl_sub_issue_when_setting_up_then_creates_labels_issue_and_assigns_tech_lead() -> (
    None
):
    gateway = FakeGitHubGateway()

    result = orchestrate_implementation_setup(
        gateway, repo="ilegra/repo", issue_number=195
    )

    assert result == {
        "issue_number": 195,
        "feature_branch": "feat/issue-195",
        "sub_issue_number": 501,
        "skipped": False,
        "reason": "created",
    }
    assert set(gateway.created_labels) == {
        "plan:review",
        "needs-human",
        "acceptance:dispute",
    }
    assert gateway.attached_sub_issues == [(195, 99501)]
    assert len(gateway.assignments) == 1
    assert gateway.assignments[0]["custom_agent"] == "tech-lead"
    assert gateway.assignments[0]["base_branch"] == "feat/issue-195"


def test_given_closed_impl_sub_issue_when_setting_up_then_skips_without_recreating() -> (
    None
):
    gateway = FakeGitHubGateway(
        sub_issues=[
            {
                "number": 501,
                "state": "closed",
                "body": "<!-- impl-sub-issue-for: #195 -->",
            }
        ]
    )

    result = orchestrate_implementation_setup(
        gateway, repo="ilegra/repo", issue_number=195, reassign=True
    )

    assert result["skipped"] is True
    assert result["reason"] == "already_closed"
    assert gateway.created_issues == []
    assert gateway.assignments == []


def test_given_open_impl_sub_issue_when_setting_up_without_reassign_then_skips_assignment() -> (
    None
):
    gateway = FakeGitHubGateway(
        sub_issues=[
            {
                "number": 501,
                "state": "open",
                "body": "<!-- impl-sub-issue-for: #195 -->",
            }
        ]
    )

    result = orchestrate_implementation_setup(
        gateway, repo="ilegra/repo", issue_number=195, reassign=False
    )

    assert result["skipped"] is True
    assert result["reason"] == "already_open"
    assert gateway.assignments == []


def test_given_missing_env_vars_when_running_cli_then_exits_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("REPO", raising=False)
    monkeypatch.delenv("ISSUE_NUMBER", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("COPILOT_GITHUB_TOKEN", raising=False)

    assert main([]) == 1
