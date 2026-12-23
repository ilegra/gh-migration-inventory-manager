"""Unit tests for scripts/implementation/setup_implementation_workflow.py."""

from __future__ import annotations

from typing import Any

import pytest
from scripts.implementation.setup_implementation_workflow import (
    build_arch_sub_issue_body,
    build_impl_sub_issue_body,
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
        fail_assign: Exception | None = None,
    ) -> None:
        self.repo_labels = set(repo_labels or set())
        self.parent_issue = parent_issue or {
            "number": 195,
            "title": "Add GitHub source",
            "labels": [{"name": "enhancement"}],
        }
        self.sub_issues = list(sub_issues or [])
        self.fail_assign = fail_assign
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
        next_num = 501 + len(self.created_issues)
        created = {
            "number": next_num,
            "id": 99000 + next_num,
            "title": title,
            "body": body,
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
        *,
        model: str | None = None,
        reasoning_effort: str | None = None,
    ) -> None:
        if self.fail_assign is not None:
            raise self.fail_assign
        self.assignments.append(
            {
                "issue_number": issue_number,
                "base_branch": base_branch,
                "custom_agent": custom_agent,
                "custom_instructions": custom_instructions,
                "model": model,
                "reasoning_effort": reasoning_effort,
            }
        )


def _approved_arch_sub_issue(number: int = 401, parent: int = 195) -> dict[str, Any]:
    return {
        "number": number,
        "state": "closed",
        "body": f"<!-- arch-sub-issue-for: #{parent} -->\nDesign body",
        "labels": [{"name": "plan:approved"}],
    }


def test_given_parent_labels_when_resolving_branch_prefix_then_maps_correctly() -> None:
    assert resolve_branch_prefix({"bug"}) == "fix"
    assert resolve_branch_prefix({"enhancement"}) == "feat"
    assert resolve_branch_prefix({"documentation"}) == "chore"
    assert resolve_branch_prefix(set()) == "feat"


def test_given_issue_and_branch_when_building_sub_issue_bodies_then_includes_expected_markers() -> (
    None
):
    arch_body = build_arch_sub_issue_body(195, "feat/issue-195")
    impl_body = build_impl_sub_issue_body(
        195, "feat/issue-195", arch_sub_issue_number=401
    )

    assert "<!-- arch-sub-issue-for: #195 -->" in arch_body
    assert "feat/issue-195" in arch_body
    assert "<!-- impl-sub-issue-for: #195 -->" in impl_body
    assert "<!-- approved-arch-sub-issue: #401 -->" in impl_body
    assert "#401 (closed)" in impl_body


def test_given_no_existing_arch_sub_issue_when_setting_up_arch_phase_then_creates_labels_issue_and_assigns_tech_lead() -> (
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
        "phase": "arch",
        "arch_sub_issue_number": None,
        "model": "gpt-6-luna",
        "reasoning_effort": "medium",
        "skipped": False,
        "reason": "created",
    }
    assert set(gateway.created_labels) == {
        "plan:review",
        "plan:approved",
        "needs-human",
        "acceptance:dispute",
    }
    assert gateway.attached_sub_issues == [(195, 99501)]
    assert "<!-- arch-sub-issue-for: #195 -->" in gateway.created_issues[0]["body"]
    assert len(gateway.assignments) == 1
    assert gateway.assignments[0]["custom_agent"] == "tech-lead"
    assert gateway.assignments[0]["base_branch"] == "feat/issue-195"
    assert gateway.assignments[0]["model"] == "gpt-6-luna"
    assert gateway.assignments[0]["reasoning_effort"] == "medium"
    assert "plan:approved" in gateway.assignments[0]["custom_instructions"]


def test_given_closed_approved_arch_sub_issue_when_setting_up_impl_phase_then_creates_impl_sub_issue_linking_arch() -> (
    None
):
    gateway = FakeGitHubGateway(sub_issues=[_approved_arch_sub_issue(401, 195)])

    result = orchestrate_implementation_setup(
        gateway,
        repo="ilegra/repo",
        issue_number=195,
        phase="impl",
        arch_sub_issue_number=401,
    )

    assert result == {
        "issue_number": 195,
        "feature_branch": "feat/issue-195",
        "sub_issue_number": 501,
        "phase": "impl",
        "arch_sub_issue_number": 401,
        "model": "gpt-6-luna",
        "reasoning_effort": "low",
        "skipped": False,
        "reason": "created",
    }
    created_body = gateway.created_issues[0]["body"]
    assert "<!-- impl-sub-issue-for: #195 -->" in created_body
    assert "<!-- approved-arch-sub-issue: #401 -->" in created_body
    assert gateway.assignments[0]["model"] == "gpt-6-luna"
    assert gateway.assignments[0]["reasoning_effort"] == "low"
    assert (
        "Architecture Sub-Issue #401" in gateway.assignments[0]["custom_instructions"]
    )


def test_given_closed_impl_sub_issue_when_setting_up_impl_phase_then_skips_without_recreating() -> (
    None
):
    gateway = FakeGitHubGateway(
        sub_issues=[
            _approved_arch_sub_issue(401, 195),
            {
                "number": 501,
                "state": "closed",
                "body": "<!-- impl-sub-issue-for: #195 -->",
            },
        ]
    )

    result = orchestrate_implementation_setup(
        gateway, repo="ilegra/repo", issue_number=195, phase="impl", reassign=True
    )

    assert result["skipped"] is True
    assert result["reason"] == "already_closed"
    assert gateway.created_issues == []
    assert gateway.assignments == []


def test_given_open_arch_sub_issue_when_setting_up_without_reassign_then_skips_assignment() -> (
    None
):
    gateway = FakeGitHubGateway(
        sub_issues=[
            {
                "number": 401,
                "state": "open",
                "body": "<!-- arch-sub-issue-for: #195 -->",
            }
        ]
    )

    result = orchestrate_implementation_setup(
        gateway, repo="ilegra/repo", issue_number=195, phase="arch", reassign=False
    )

    assert result["skipped"] is True
    assert result["reason"] == "already_open"
    assert gateway.assignments == []


def test_given_open_or_unapproved_arch_sub_issue_when_setting_up_impl_phase_then_raises_value_error() -> (
    None
):
    open_gateway = FakeGitHubGateway(
        sub_issues=[
            {
                "number": 401,
                "state": "open",
                "body": "<!-- arch-sub-issue-for: #195 -->",
                "labels": [{"name": "plan:approved"}],
            }
        ]
    )
    with pytest.raises(ValueError, match="must be closed"):
        orchestrate_implementation_setup(
            open_gateway, repo="ilegra/repo", issue_number=195, phase="impl"
        )

    unlabeled_gateway = FakeGitHubGateway(
        sub_issues=[
            {
                "number": 401,
                "state": "closed",
                "body": "<!-- arch-sub-issue-for: #195 -->",
                "labels": [],
            }
        ]
    )
    with pytest.raises(ValueError, match="plan:approved"):
        orchestrate_implementation_setup(
            unlabeled_gateway, repo="ilegra/repo", issue_number=195, phase="impl"
        )

    missing_gateway = FakeGitHubGateway(sub_issues=[])
    with pytest.raises(ValueError, match="No approved Architecture Sub-Issue"):
        orchestrate_implementation_setup(
            missing_gateway, repo="ilegra/repo", issue_number=195, phase="impl"
        )


def test_given_invalid_phase_when_setting_up_then_raises_value_error() -> None:
    gateway = FakeGitHubGateway()

    with pytest.raises(ValueError, match="Invalid phase"):
        orchestrate_implementation_setup(
            gateway, repo="ilegra/repo", issue_number=195, phase="unknown"
        )


def test_given_invalid_reasoning_effort_when_setting_up_then_raises_value_error() -> (
    None
):
    gateway = FakeGitHubGateway()

    with pytest.raises(ValueError, match="Invalid reasoning_effort"):
        orchestrate_implementation_setup(
            gateway,
            repo="ilegra/repo",
            issue_number=195,
            phase="arch",
            reasoning_effort="turbo",
        )


def test_given_custom_model_and_effort_when_setting_up_then_overrides_defaults() -> (
    None
):
    gateway = FakeGitHubGateway()

    result = orchestrate_implementation_setup(
        gateway,
        repo="ilegra/repo",
        issue_number=195,
        phase="arch",
        model="custom-model",
        reasoning_effort="HIGH",
    )

    assert result["model"] == "custom-model"
    assert result["reasoning_effort"] == "high"
    assert gateway.assignments[0]["model"] == "custom-model"
    assert gateway.assignments[0]["reasoning_effort"] == "high"


def test_given_failing_assignment_from_gateway_when_setting_up_then_propagates_error() -> (
    None
):
    gateway = FakeGitHubGateway(fail_assign=RuntimeError("copilot api failed"))

    with pytest.raises(RuntimeError, match="copilot api failed"):
        orchestrate_implementation_setup(
            gateway, repo="ilegra/repo", issue_number=195, phase="arch"
        )


def test_given_missing_env_vars_when_running_cli_then_exits_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("REPO", raising=False)
    monkeypatch.delenv("ISSUE_NUMBER", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("COPILOT_GITHUB_TOKEN", raising=False)

    assert main([]) == 1


def test_given_invalid_arch_sub_issue_env_when_running_cli_then_exits_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REPO", "ilegra/repo")
    monkeypatch.setenv("ISSUE_NUMBER", "195")
    monkeypatch.setenv("GH_TOKEN", "fake-app-token")
    monkeypatch.setenv("COPILOT_GITHUB_TOKEN", "fake-copilot-token")
    monkeypatch.setenv("ARCH_SUB_ISSUE_NUMBER", "abc")

    assert main(["--phase", "impl"]) == 1
