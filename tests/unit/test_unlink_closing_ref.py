"""Unit tests for scripts.intent.unlink_closing_ref."""

from __future__ import annotations

from typing import Any

import pytest
from scripts.intent.unlink_closing_ref import main, unlink_closing_reference


class _StubClosingRefGateway:
    def __init__(
        self,
        payload: dict[str, Any],
        *,
        error: Exception | None = None,
    ) -> None:
        self._payload = payload
        self._error = error
        self.removed_calls: list[tuple[str, str]] = []

    def get_closing_ref_state(
        self, repo: str, issue_number: int, pr_number: int
    ) -> dict[str, Any]:
        del repo, issue_number, pr_number
        if self._error is not None:
            raise self._error
        return self._payload

    def remove_closing_reference(self, issue_id: str, pr_id: str) -> None:
        if self._error is not None:
            raise self._error
        self.removed_calls.append((issue_id, pr_id))


def test_given_linked_pr_in_closing_references_when_unlinking_then_calls_remove_mutation() -> (
    None
):
    gateway = _StubClosingRefGateway(
        {
            "data": {
                "repository": {
                    "issue": {
                        "id": "ISSUE_NODE_1",
                        "closedByPullRequestsReferences": {
                            "nodes": [{"id": "PR_NODE_214", "number": 214}]
                        },
                    },
                    "pullRequest": {"id": "PR_NODE_214"},
                }
            }
        }
    )

    removed = unlink_closing_reference(gateway, "ilegra/repo", 213, 214)

    assert removed is True
    assert gateway.removed_calls == [("ISSUE_NODE_1", "PR_NODE_214")]


def test_given_pr_not_in_closing_references_when_unlinking_then_skips_mutation() -> (
    None
):
    gateway = _StubClosingRefGateway(
        {
            "data": {
                "repository": {
                    "issue": {
                        "id": "ISSUE_NODE_1",
                        "closedByPullRequestsReferences": {
                            "nodes": [{"id": "PR_NODE_99", "number": 99}]
                        },
                    },
                    "pullRequest": {"id": "PR_NODE_214"},
                }
            }
        }
    )

    removed = unlink_closing_reference(gateway, "ilegra/repo", 213, 214)

    assert removed is False
    assert gateway.removed_calls == []


def test_given_missing_issue_or_pr_node_when_unlinking_then_raises_runtime_error() -> (
    None
):
    missing_issue_gateway = _StubClosingRefGateway(
        {"data": {"repository": {"issue": None, "pullRequest": {"id": "PR_NODE_214"}}}}
    )
    with pytest.raises(RuntimeError, match="Issue #213 not found"):
        unlink_closing_reference(missing_issue_gateway, "ilegra/repo", 213, 214)

    missing_pr_gateway = _StubClosingRefGateway(
        {"data": {"repository": {"issue": {"id": "ISSUE_NODE_1"}, "pullRequest": None}}}
    )
    with pytest.raises(RuntimeError, match="Pull request #214 not found"):
        unlink_closing_reference(missing_pr_gateway, "ilegra/repo", 213, 214)


def test_given_gateway_failure_when_unlinking_then_propagates_error() -> None:
    gateway = _StubClosingRefGateway({}, error=RuntimeError("graphql timeout"))

    with pytest.raises(RuntimeError, match="graphql timeout"):
        unlink_closing_reference(gateway, "ilegra/repo", 213, 214)


@pytest.mark.parametrize(
    ("env_overrides", "expected_stderr"),
    [
        ({"GH_TOKEN": ""}, "GH_TOKEN"),
        ({"REPO": "invalid-repo"}, "REPO"),
        ({"ISSUE_NUMBER": "0"}, "ISSUE_NUMBER"),
        ({"PR_NUMBER": "abc"}, "PR_NUMBER"),
    ],
)
def test_given_invalid_env_vars_when_running_main_then_returns_nonzero(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    env_overrides: dict[str, str],
    expected_stderr: str,
) -> None:
    base_env = {
        "GH_TOKEN": "token",
        "REPO": "ilegra/repo",
        "ISSUE_NUMBER": "213",
        "PR_NUMBER": "214",
    }
    base_env.update(env_overrides)
    for key, value in base_env.items():
        monkeypatch.setenv(key, value)

    exit_code = main()

    assert exit_code == 1
    assert expected_stderr in capsys.readouterr().err
