"""Unit tests for scripts/implementation/update_sub_issue.py."""

from __future__ import annotations

import json
from typing import Any

import pytest
from scripts.implementation.update_sub_issue import handle_sub_issue_update


class FakeSubIssueUpdateGateway:
    """In-memory stub implementing SubIssueUpdateGateway."""

    def __init__(
        self,
        *,
        existing_body: str = "<!-- impl-sub-issue-for: #195 -->\n",
        repo_labels: set[str] | None = None,
    ) -> None:
        self.existing_body = existing_body
        self.repo_labels = set(
            repo_labels or {"plan:review", "needs-human", "acceptance:dispute"}
        )
        self.updated_bodies: list[str] = []
        self.added_labels: list[list[str]] = []
        self.removed_labels: list[list[str]] = []

    def get_issue(self, repo: str, issue_number: str) -> dict[str, Any]:
        return {"number": int(issue_number), "body": self.existing_body}

    def get_repo_labels(self, repo: str) -> set[str]:
        return set(self.repo_labels)

    def update_issue_body(self, repo: str, issue_number: str, body: str) -> None:
        self.updated_bodies.append(body)

    def add_issue_labels(self, repo: str, issue_number: str, labels: list[str]) -> None:
        self.added_labels.append(labels)

    def remove_issue_labels(
        self, repo: str, issue_number: str, labels: list[str]
    ) -> None:
        self.removed_labels.append(labels)


def _valid_plan_body(*, checked: bool = False) -> str:
    mark = "x" if checked else " "
    dag = {
        "issue_number": 195,
        "max_retries": 3,
        "acceptance_map": {"test_a": ["T1"]},
        "tasks": [
            {
                "id": "T1",
                "wave": 1,
                "depends_on": [],
                "allowed_files": ["src/a.py"],
                "summary": "Task one",
                "verification": "pytest",
            }
        ],
    }
    return (
        "<!-- impl-sub-issue-for: #195 -->\n"
        f"- [{mark}] `T1` Task one\n\n"
        "<details>\n"
        "<summary>Structured Task DAG</summary>\n\n"
        "```json\n"
        f"{json.dumps(dag)}\n"
        "```\n\n"
        "</details>\n"
    )


def test_given_non_impl_issue_when_updating_then_raises_value_error() -> None:
    gateway = FakeSubIssueUpdateGateway(existing_body="Regular issue body")

    with pytest.raises(ValueError, match="not an Implementation Sub-Issue"):
        handle_sub_issue_update(
            gateway,
            repo="ilegra/repo",
            sub_issue_number="501",
            body=_valid_plan_body(),
        )


def test_given_invalid_dag_body_when_updating_then_raises_value_error() -> None:
    gateway = FakeSubIssueUpdateGateway()

    with pytest.raises(ValueError, match="Invalid implementation plan DAG"):
        handle_sub_issue_update(
            gateway,
            repo="ilegra/repo",
            sub_issue_number="501",
            body="<!-- impl-sub-issue-for: #195 -->\nNo DAG here\n",
        )


def test_given_valid_plan_and_enforce_unchecked_when_updating_then_resets_checkboxes_and_filters_labels() -> (
    None
):
    gateway = FakeSubIssueUpdateGateway()

    handle_sub_issue_update(
        gateway,
        repo="ilegra/repo",
        sub_issue_number="501",
        body=_valid_plan_body(checked=True),
        raw_add_labels="plan:review,unknown-label",
        raw_remove_labels="needs-human,missing-label",
        enforce_unchecked_on_plan=True,
    )

    assert len(gateway.updated_bodies) == 1
    assert "- [ ] `T1` Task one" in gateway.updated_bodies[0]
    assert "- [x]" not in gateway.updated_bodies[0]
    assert gateway.added_labels == [["plan:review"]]
    assert gateway.removed_labels == [["needs-human"]]


def test_given_empty_mutation_when_updating_then_raises_value_error() -> None:
    gateway = FakeSubIssueUpdateGateway()

    with pytest.raises(ValueError, match="At least one of"):
        handle_sub_issue_update(gateway, repo="ilegra/repo", sub_issue_number="501")
