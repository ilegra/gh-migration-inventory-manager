"""Unit tests for scripts/intent/setup_intent_workflow.py."""

from __future__ import annotations

from typing import Any

import pytest
from scripts.intent.setup_intent_workflow import (
    build_intent_sub_issue_body,
    main,
    orchestrate_intent_setup,
)


class FakeIntentGitHubGateway:
    """In-memory stub implementing IntentGitHubGateway."""

    def __init__(
        self,
        *,
        repo_labels: set[str] | None = None,
        parent_issue: dict[str, Any] | None = None,
        has_parent: bool = False,
        sub_issues: list[dict[str, Any]] | None = None,
        fail_on_create: bool = False,
    ) -> None:
        self.repo_labels = set(repo_labels or set())
        self.parent_issue = parent_issue or {
            "number": 192,
            "title": "Support Github as source origin",
            "body": "We need to support Github as a new origin.",
            "user": {"login": "cyberjso", "type": "User"},
        }
        self.has_parent = has_parent
        self.sub_issues = list(sub_issues or [])
        self.fail_on_create = fail_on_create
        self.created_labels: list[str] = []
        self.created_issues: list[dict[str, Any]] = []
        self.attached_sub_issues: list[tuple[int, int]] = []
        self.added_assignees: list[tuple[int, str]] = []
        self.assignments: list[dict[str, Any]] = []

    def get_repo_labels(self, repo: str) -> set[str]:
        return set(self.repo_labels)

    def create_label(self, repo: str, name: str, color: str, description: str) -> None:
        self.repo_labels.add(name)
        self.created_labels.append(name)

    def get_issue(self, repo: str, issue_number: int) -> dict[str, Any]:
        return dict(self.parent_issue)

    def has_parent_issue(self, repo: str, issue_number: int) -> bool:
        return self.has_parent

    def list_sub_issues(
        self, repo: str, parent_issue_number: int
    ) -> list[dict[str, Any]]:
        return list(self.sub_issues)

    def create_issue(self, repo: str, title: str, body: str) -> dict[str, Any]:
        if self.fail_on_create:
            raise RuntimeError("GitHub API failure")
        created = {
            "number": 193,
            "id": 88193,
            "title": title,
            "body": body,
        }
        self.created_issues.append(created)
        return created

    def attach_sub_issue(
        self, repo: str, parent_issue_number: int, sub_issue_id: int
    ) -> None:
        self.attached_sub_issues.append((parent_issue_number, sub_issue_id))

    def add_issue_assignee(self, repo: str, issue_number: int, assignee: str) -> None:
        self.added_assignees.append((issue_number, assignee))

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


def test_given_top_level_human_issue_when_orchestrating_intent_setup_then_creates_sub_issue_attaches_and_assigns_intent_specifier() -> (
    None
):
    gateway = FakeIntentGitHubGateway()

    result = orchestrate_intent_setup(gateway, repo="ilegra/repo", issue_number=192)

    assert result == {
        "issue_number": 192,
        "sub_issue_number": 193,
        "skipped": False,
    }
    assert gateway.created_labels == ["intent:awaiting-reply"]
    assert len(gateway.created_issues) == 1
    created = gateway.created_issues[0]
    assert (
        created["title"]
        == "chore(intent): spec for #192 - Support Github as source origin"
    )
    assert "<!-- intent-sub-issue-for: #192 -->" in created["body"]
    assert "<!-- parent-issue: 192 -->" in created["body"]
    assert "<!-- base-branch: main -->" in created["body"]
    assert "- **Author:** @cyberjso" in created["body"]
    assert ".intent/issue-192/intent.md" in created["body"]
    assert gateway.attached_sub_issues == [(192, 88193)]
    assert gateway.added_assignees == [(193, "cyberjso")]
    assert len(gateway.assignments) == 1
    assert gateway.assignments[0]["issue_number"] == 193
    assert gateway.assignments[0]["base_branch"] == "main"
    assert gateway.assignments[0]["custom_agent"] == "intent-specifier"


def test_given_existing_intent_sub_issue_when_orchestrating_intent_setup_then_reuses_sub_issue_idempotently() -> (
    None
):
    gateway = FakeIntentGitHubGateway(
        repo_labels={"intent:awaiting-reply"},
        sub_issues=[
            {
                "number": 250,
                "body": "<!-- intent-sub-issue-for: #192 -->\nExisting sub-issue",
            }
        ],
    )

    result = orchestrate_intent_setup(gateway, repo="ilegra/repo", issue_number=192)

    assert result == {
        "issue_number": 192,
        "sub_issue_number": 250,
        "skipped": False,
    }
    assert gateway.created_labels == []
    assert gateway.created_issues == []
    assert gateway.attached_sub_issues == []
    assert gateway.assignments[0]["issue_number"] == 250


@pytest.mark.parametrize(
    ("issue_payload", "has_parent", "expected_reason"),
    [
        (
            {
                "number": 193,
                "title": "PR disguised as issue",
                "body": "PR body",
                "pull_request": {"url": "https://api.github.com/pulls/193"},
                "user": {"login": "cyberjso", "type": "User"},
            },
            False,
            "pull_request",
        ),
        (
            {
                "number": 194,
                "title": "chore(intent): spec for #192",
                "body": "<!-- intent-sub-issue-for: #192 -->",
                "user": {"login": "cyberjso", "type": "User"},
            },
            False,
            "automated_sub_issue",
        ),
        (
            {
                "number": 195,
                "title": "test(acceptance): spec for #192",
                "body": "<!-- acceptance-sub-issue-for: #192 -->",
                "user": {"login": "cyberjso", "type": "User"},
            },
            False,
            "automated_sub_issue",
        ),
        (
            {
                "number": 196,
                "title": "Automated bot issue",
                "body": "Created by bot",
                "user": {"login": "gh-sync-bot[bot]", "type": "Bot"},
            },
            False,
            "bot_authored",
        ),
        (
            {
                "number": 197,
                "title": "Child sub-issue",
                "body": "Manually attached child task",
                "user": {"login": "cyberjso", "type": "User"},
            },
            True,
            "sub_issue",
        ),
    ],
)
def test_given_non_top_level_or_bot_issue_when_orchestrating_intent_setup_then_skips_without_side_effects(
    issue_payload: dict[str, Any],
    has_parent: bool,
    expected_reason: str,
) -> None:
    gateway = FakeIntentGitHubGateway(
        parent_issue=issue_payload,
        has_parent=has_parent,
    )

    result = orchestrate_intent_setup(
        gateway,
        repo="ilegra/repo",
        issue_number=int(issue_payload["number"]),
    )

    assert result == {
        "issue_number": int(issue_payload["number"]),
        "skipped": True,
        "reason": expected_reason,
    }
    assert gateway.created_issues == []
    assert gateway.attached_sub_issues == []
    assert gateway.assignments == []


def test_given_parent_issue_without_body_when_building_intent_sub_issue_body_then_renders_placeholder_and_markers() -> (
    None
):
    rendered = build_intent_sub_issue_body(
        42,
        {"number": 42, "title": "Empty body issue", "body": None, "user": None},
    )

    assert "<!-- intent-sub-issue-for: #42 -->" in rendered
    assert "<!-- parent-issue: 42 -->" in rendered
    assert "_(No description provided.)_" in rendered
    assert "- **Author:**" not in rendered


def test_given_gateway_failure_when_orchestrating_intent_setup_then_propagates_runtime_error() -> (
    None
):
    gateway = FakeIntentGitHubGateway(fail_on_create=True)

    with pytest.raises(RuntimeError, match="GitHub API failure"):
        orchestrate_intent_setup(gateway, repo="ilegra/repo", issue_number=192)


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
def test_given_invalid_env_when_running_intent_setup_main_then_returns_non_zero(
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
