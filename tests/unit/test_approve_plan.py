"""Unit tests for scripts/implementation/approve_plan.py."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Any

import pytest
from scripts.implementation.approve_plan import approve_arch_plan, main


class FakePlanApprovalGateway:
    """In-memory stub implementing PlanApprovalGateway."""

    def __init__(
        self,
        *,
        issue: dict[str, Any],
        permission: str = "write",
        fail_dispatch: Exception | None = None,
    ) -> None:
        self.issue = dict(issue)
        self.permission = permission
        self.fail_dispatch = fail_dispatch
        self.removed_labels: list[tuple[int, str]] = []
        self.comments: list[tuple[int, str]] = []
        self.closed_issues: list[int] = []
        self.dispatched_workflows: list[tuple[str, dict[str, str]]] = []

    def get_issue(self, repo: str, issue_number: int) -> dict[str, Any]:
        return dict(self.issue)

    def get_user_permission(self, repo: str, username: str) -> str:
        return self.permission

    def remove_issue_label(self, repo: str, issue_number: int, label: str) -> None:
        self.removed_labels.append((issue_number, label))

    def post_issue_comment(self, repo: str, issue_number: int, body: str) -> None:
        self.comments.append((issue_number, body))

    def close_issue(self, repo: str, issue_number: int) -> None:
        self.closed_issues.append(issue_number)

    def dispatch_workflow(
        self, repo: str, workflow_file: str, inputs: dict[str, str]
    ) -> None:
        if self.fail_dispatch is not None:
            raise self.fail_dispatch
        self.dispatched_workflows.append((workflow_file, dict(inputs)))


def _arch_issue(
    *,
    state: str = "open",
    labels: list[str] | None = None,
    body: str = "<!-- arch-sub-issue-for: #195 -->\n# Design",
    pull_request: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "number": 401,
        "state": state,
        "body": body,
        "labels": [{"name": name} for name in (labels or [])],
    }
    if pull_request is not None:
        payload["pull_request"] = pull_request
    return payload


def test_given_authorized_human_when_approving_arch_plan_then_audits_closes_and_dispatches_impl_setup() -> (
    None
):
    body = "<!-- arch-sub-issue-for: #195 -->\n# Technical Design"
    expected_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()
    fixed_now = datetime(2026, 12, 22, 23, 0, tzinfo=UTC)
    gateway = FakePlanApprovalGateway(
        issue=_arch_issue(labels=["plan:review", "plan:approved"], body=body),
        permission="maintain",
    )

    result = approve_arch_plan(
        gateway,
        repo="ilegra/repo",
        issue_number=401,
        actor="alice",
        sender_type="User",
        now=fixed_now,
    )

    assert result == {
        "issue_number": 401,
        "parent_issue_number": 195,
        "approved_by": "alice",
        "permission": "maintain",
        "design_sha256": expected_hash,
        "skipped": False,
        "reason": "approved_and_dispatched",
    }
    assert gateway.removed_labels == [(401, "plan:review")]
    assert len(gateway.comments) == 1
    comment = gateway.comments[0][1]
    assert (
        f"<!-- plan-approved: actor=@alice timestamp=2026-12-22T23:00:00+00:00 "
        f"sha256={expected_hash} parent=#195 -->"
    ) in comment
    assert gateway.closed_issues == [401]
    assert gateway.dispatched_workflows == [
        (
            "implementation-setup.yaml",
            {
                "issue_number": "195",
                "phase": "impl",
                "arch_sub_issue_number": "401",
            },
        )
    ]


def test_given_bot_actor_when_approving_arch_plan_then_removes_label_and_rejects() -> (
    None
):
    gateway = FakePlanApprovalGateway(
        issue=_arch_issue(labels=["plan:review", "plan:approved"]),
        permission="admin",
    )

    result = approve_arch_plan(
        gateway,
        repo="ilegra/repo",
        issue_number=401,
        actor="copilot-swe-agent[bot]",
        sender_type="Bot",
    )

    assert result == {
        "issue_number": 401,
        "parent_issue_number": 195,
        "skipped": True,
        "reason": "unauthorized_actor",
    }
    assert gateway.removed_labels == [(401, "plan:approved")]
    assert len(gateway.comments) == 1
    assert "bots cannot self-approve" in gateway.comments[0][1]
    assert gateway.closed_issues == []
    assert gateway.dispatched_workflows == []


def test_given_read_only_human_when_approving_arch_plan_then_removes_label_and_rejects() -> (
    None
):
    gateway = FakePlanApprovalGateway(
        issue=_arch_issue(labels=["plan:approved"]),
        permission="read",
    )

    result = approve_arch_plan(
        gateway,
        repo="ilegra/repo",
        issue_number=401,
        actor="viewer",
        sender_type="User",
    )

    assert result["skipped"] is True
    assert result["reason"] == "unauthorized_actor"
    assert gateway.removed_labels == [(401, "plan:approved")]
    assert gateway.closed_issues == []
    assert gateway.dispatched_workflows == []


def test_given_non_arch_or_closed_or_pr_issue_when_approving_then_skips_safely() -> (
    None
):
    pr_gw = FakePlanApprovalGateway(
        issue=_arch_issue(pull_request={"url": "https://api.github.com/pulls/1"})
    )
    assert (
        approve_arch_plan(pr_gw, repo="ilegra/repo", issue_number=401, actor="alice")[
            "reason"
        ]
        == "pull_request"
    )

    other_gw = FakePlanApprovalGateway(
        issue=_arch_issue(body="<!-- impl-sub-issue-for: #195 -->")
    )
    assert (
        approve_arch_plan(
            other_gw, repo="ilegra/repo", issue_number=401, actor="alice"
        )["reason"]
        == "not_arch_sub_issue"
    )

    closed_gw = FakePlanApprovalGateway(issue=_arch_issue(state="closed"))
    assert (
        approve_arch_plan(
            closed_gw, repo="ilegra/repo", issue_number=401, actor="alice"
        )["reason"]
        == "already_closed"
    )
    assert closed_gw.closed_issues == []
    assert closed_gw.dispatched_workflows == []


def test_given_failing_workflow_dispatch_when_approving_then_propagates_error() -> None:
    gateway = FakePlanApprovalGateway(
        issue=_arch_issue(labels=["plan:review", "plan:approved"]),
        permission="admin",
        fail_dispatch=RuntimeError("dispatch failed"),
    )

    with pytest.raises(RuntimeError, match="dispatch failed"):
        approve_arch_plan(
            gateway,
            repo="ilegra/repo",
            issue_number=401,
            actor="alice",
            sender_type="User",
        )


def test_given_invalid_inputs_when_approving_then_raises_value_error() -> None:
    gateway = FakePlanApprovalGateway(issue=_arch_issue())

    with pytest.raises(ValueError, match="owner/name"):
        approve_arch_plan(gateway, repo="invalid", issue_number=401, actor="alice")
    with pytest.raises(ValueError, match="positive"):
        approve_arch_plan(gateway, repo="ilegra/repo", issue_number=0, actor="alice")
    with pytest.raises(ValueError, match="actor"):
        approve_arch_plan(gateway, repo="ilegra/repo", issue_number=401, actor="  ")


def test_given_missing_env_vars_when_running_cli_then_exits_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("REPO", raising=False)
    monkeypatch.delenv("ISSUE_NUMBER", raising=False)
    monkeypatch.delenv("ACTOR", raising=False)

    assert main() == 1
