"""Unit tests for scripts/acceptance/setup_acceptance_workflow.py."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from scripts.acceptance.setup_acceptance_workflow import (
    extract_issue_labels,
    main,
    orchestrate_acceptance_setup,
    resolve_branch_prefix,
)


class FakeGitHubGateway:
    """In-memory stub implementing GitHubGateway."""

    def __init__(
        self,
        *,
        repo_labels: set[str] | None = None,
        branches: set[str] | None = None,
        parent_issue: dict[str, Any] | None = None,
        comments: list[dict[str, Any]] | None = None,
        sub_issues: list[dict[str, Any]] | None = None,
    ) -> None:
        self.repo_labels = set(repo_labels or set())
        self.branches = set(branches or {"main"})
        self.parent_issue = parent_issue or {
            "number": 42,
            "title": "Sample issue",
            "body": "Body",
            "labels": [],
        }
        self.comments = list(comments or [])
        self.comments_by_issue: dict[int, list[dict[str, Any]]] = {}
        self.sub_issues = list(sub_issues or [])
        self.created_labels: list[str] = []
        self.created_branches: list[tuple[str, str]] = []
        self.created_issues: list[dict[str, Any]] = []
        self.attached_sub_issues: list[tuple[int, int]] = []
        self.assignments: list[dict[str, Any]] = []

    def get_repo_labels(self, repo: str) -> set[str]:
        return set(self.repo_labels)

    def create_label(self, repo: str, name: str, color: str, description: str) -> None:
        self.repo_labels.add(name)
        self.created_labels.append(name)

    def branch_exists(self, repo: str, branch: str) -> bool:
        return branch in self.branches

    def create_branch(self, repo: str, branch: str, base_branch: str) -> None:
        self.branches.add(branch)
        self.created_branches.append((branch, base_branch))

    def get_issue(self, repo: str, issue_number: int) -> dict[str, Any]:
        return dict(self.parent_issue)

    def get_issue_comments(self, repo: str, issue_number: int) -> list[dict[str, Any]]:
        if issue_number in self.comments_by_issue:
            return list(self.comments_by_issue[issue_number])
        return list(self.comments)

    def list_sub_issues(
        self, repo: str, parent_issue_number: int
    ) -> list[dict[str, Any]]:
        return list(self.sub_issues)

    def create_issue(
        self, repo: str, title: str, body: str, labels: list[str]
    ) -> dict[str, Any]:
        created = {
            "number": 401,
            "id": 99401,
            "title": title,
            "body": body,
            "labels": labels,
        }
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


def _write_intent(tmp_path: Path, issue_type: str = "feature") -> Path:
    intent_path = tmp_path / "intent.md"
    intent_path.write_text(
        f"# Intent\n\n## Classification\n- **Type:** {issue_type}\n- **Labels:** enhancement\n",
        encoding="utf-8",
    )
    return intent_path


def test_given_issue_labels_when_resolving_branch_prefix_then_maps_bug_enhancement_and_documentation() -> (
    None
):
    assert resolve_branch_prefix({"bug"}, "feature") == "fix"
    assert resolve_branch_prefix({"enhancement"}, "maintenance") == "feat"
    assert resolve_branch_prefix({"documentation"}, "feature") == "chore"
    assert resolve_branch_prefix({"bug", "enhancement"}, "feature") == "fix"
    assert resolve_branch_prefix(set(), "maintenance") == "chore"


def test_given_issue_payload_when_extracting_labels_then_returns_label_names() -> None:
    payload = {"labels": [{"name": "bug"}, {"name": "svn"}, "extra"]}
    assert extract_issue_labels(payload) == {"bug", "svn", "extra"}


def test_given_valid_intent_and_bug_label_when_orchestrating_setup_then_creates_fix_branch_sub_issue_and_assigns_agent(
    tmp_path: Path,
) -> None:
    intent_path = _write_intent(tmp_path, issue_type="feature")
    gateway = FakeGitHubGateway(
        repo_labels={"bug", "enhancement"},
        parent_issue={
            "number": 42,
            "title": "Fix crash",
            "body": "Crash details",
            "labels": [{"name": "bug"}],
        },
    )

    result = orchestrate_acceptance_setup(
        gateway, repo="org/repo", issue_number=42, intent_path=intent_path
    )

    assert result == {
        "issue_number": 42,
        "feature_branch": "fix/issue-42",
        "sub_issue_number": 401,
    }
    assert gateway.created_branches == [("fix/issue-42", "main")]
    assert "acceptance:awaiting-reply" in gateway.created_labels
    assert "acceptance:not-applicable" in gateway.created_labels
    assert len(gateway.created_issues) == 1
    sub_body = gateway.created_issues[0]["body"]
    assert "<!-- acceptance-sub-issue-for: #42 -->" in sub_body
    assert "<!-- base-branch: fix/issue-42 -->" in sub_body
    assert "`.intent/issue-42/intent.md`" in sub_body
    assert "## Locked Intent" not in sub_body
    assert "## Classification" not in sub_body
    assert "<!-- feature-pr:" not in sub_body
    assert gateway.attached_sub_issues == [(42, 99401)]
    assert gateway.assignments[0]["custom_agent"] == "acceptance-tester"
    assert gateway.assignments[0]["base_branch"] == "fix/issue-42"


def test_given_existing_branch_and_sub_issue_when_orchestrating_setup_then_is_idempotent(
    tmp_path: Path,
) -> None:
    intent_path = _write_intent(tmp_path, issue_type="maintenance")
    gateway = FakeGitHubGateway(
        repo_labels={"acceptance:awaiting-reply", "acceptance:not-applicable"},
        branches={"main", "chore/issue-42"},
        parent_issue={
            "number": 42,
            "title": "Docs update",
            "body": "",
            "labels": [{"name": "documentation"}],
        },
        sub_issues=[{"number": 555, "body": "<!-- acceptance-sub-issue-for: #42 -->"}],
    )

    result = orchestrate_acceptance_setup(
        gateway, repo="org/repo", issue_number=42, intent_path=intent_path
    )

    assert result["sub_issue_number"] == 555
    assert gateway.created_branches == []
    assert gateway.created_issues == []
    assert gateway.attached_sub_issues == []


def test_given_existing_intent_sub_issue_comments_when_orchestrating_setup_then_embeds_intent_discussion_in_advisory_thread(
    tmp_path: Path,
) -> None:
    intent_path = _write_intent(tmp_path, issue_type="feature")
    gateway = FakeGitHubGateway(
        repo_labels={"acceptance:awaiting-reply", "acceptance:not-applicable"},
        parent_issue={
            "number": 42,
            "title": "Support Github origin",
            "body": "Parent description",
            "labels": [{"name": "enhancement"}],
        },
        sub_issues=[
            {
                "number": 193,
                "body": "<!-- intent-sub-issue-for: #42 -->\nIntent task",
            }
        ],
    )
    gateway.comments_by_issue = {
        42: [{"user": {"login": "cyberjso"}, "body": "Parent note"}],
        193: [
            {
                "user": {"login": "cyberjso"},
                "body": "Include repositories, teams, and branch policies.",
            }
        ],
    }

    orchestrate_acceptance_setup(
        gateway, repo="org/repo", issue_number=42, intent_path=intent_path
    )

    assert len(gateway.created_issues) == 1
    sub_body = gateway.created_issues[0]["body"]
    assert "Parent note" in sub_body
    assert "Include repositories, teams, and branch policies." in sub_body


def test_given_invalid_env_when_running_setup_main_then_returns_non_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REPO", "invalid-repo")
    monkeypatch.setenv("ISSUE_NUMBER", "42")
    monkeypatch.setenv("GH_TOKEN", "tok")
    monkeypatch.setenv("COPILOT_GITHUB_TOKEN", "tok2")

    assert main() == 1
