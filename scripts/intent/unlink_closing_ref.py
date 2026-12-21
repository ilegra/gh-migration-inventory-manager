"""Remove a pull request's native closing reference from its parent GitHub issue."""

from __future__ import annotations

import json
import os
import subprocess  # nosec B404
import sys
from typing import Any, Protocol

_CLOSING_REF_QUERY = """
query($owner: String!, $name: String!, $issueNumber: Int!, $prNumber: Int!) {
  repository(owner: $owner, name: $name) {
    issue(number: $issueNumber) {
      id
      closedByPullRequestsReferences(first: 20) {
        nodes {
          id
          number
        }
      }
    }
    pullRequest(number: $prNumber) {
      id
    }
  }
}
""".strip()

_REMOVE_CLOSE_REF_MUTATION = """
mutation($issueId: ID!, $pullRequestIds: [ID!]!) {
  removeCloseIssueReferences(
    input: { issueId: $issueId, pullRequestIds: $pullRequestIds }
  ) {
    issue {
      number
    }
  }
}
""".strip()


class ClosingRefGateway(Protocol):
    """Protocol abstracting GitHub GraphQL operations for unlinking closing refs."""

    def get_closing_ref_state(
        self, repo: str, issue_number: int, pr_number: int
    ) -> dict[str, Any]:
        """Return GraphQL payload with issue id, PR id, and closing references."""

    def remove_closing_reference(self, issue_id: str, pr_id: str) -> None:
        """Remove a manually/auto-connected PR closing reference from an issue."""


class GhCliClosingRefGateway:
    """ClosingRefGateway implementation backed by the gh CLI."""

    def __init__(self, *, token: str) -> None:
        self._token = token

    def _run_gh(self, args: list[str]) -> str:
        env = dict(os.environ)
        env["GH_TOKEN"] = self._token
        result = subprocess.run(  # nosec B603, B607
            ["gh", *args],
            text=True,
            capture_output=True,
            env=env,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(f"gh {' '.join(args)} failed: {result.stderr.strip()}")
        return result.stdout

    def get_closing_ref_state(
        self, repo: str, issue_number: int, pr_number: int
    ) -> dict[str, Any]:
        owner, name = repo.split("/", 1)
        raw = self._run_gh(
            [
                "api",
                "graphql",
                "-f",
                f"query={_CLOSING_REF_QUERY}",
                "-f",
                f"owner={owner}",
                "-f",
                f"name={name}",
                "-F",
                f"issueNumber={issue_number}",
                "-F",
                f"prNumber={pr_number}",
            ]
        )
        payload: dict[str, Any] = json.loads(raw)
        return payload

    def remove_closing_reference(self, issue_id: str, pr_id: str) -> None:
        self._run_gh(
            [
                "api",
                "graphql",
                "-f",
                f"query={_REMOVE_CLOSE_REF_MUTATION}",
                "-f",
                f"issueId={issue_id}",
                "-f",
                f"pullRequestIds[]={pr_id}",
            ]
        )


def unlink_closing_reference(
    gateway: ClosingRefGateway,
    repo: str,
    issue_number: int,
    pr_number: int,
) -> bool:
    """Remove PR from issue's closing references if linked.

    Returns True when a closing reference was removed, or False if it was not linked.
    """
    payload = gateway.get_closing_ref_state(repo, issue_number, pr_number)
    repository = payload.get("data", {}).get("repository") or {}
    issue = repository.get("issue")
    pull_request = repository.get("pullRequest")

    if not isinstance(issue, dict) or not isinstance(issue.get("id"), str):
        raise RuntimeError(f"Issue #{issue_number} not found in {repo}.")
    if not isinstance(pull_request, dict) or not isinstance(
        pull_request.get("id"), str
    ):
        raise RuntimeError(f"Pull request #{pr_number} not found in {repo}.")

    issue_id = issue["id"]
    pr_id = pull_request["id"]
    nodes: list[dict[str, Any]] = (
        issue.get("closedByPullRequestsReferences", {}).get("nodes") or []
    )
    is_linked = any(
        isinstance(node, dict) and node.get("number") == pr_number for node in nodes
    )
    if not is_linked:
        return False

    gateway.remove_closing_reference(issue_id, pr_id)
    return True


def main() -> int:
    """Validate environment inputs and unlink the PR from the parent issue."""
    token = os.environ.get("GH_TOKEN", "").strip()
    repo = os.environ.get("REPO", "").strip()
    issue_number_raw = os.environ.get("ISSUE_NUMBER", "").strip()
    pr_number_raw = os.environ.get("PR_NUMBER", "").strip()

    if not token:
        print("GH_TOKEN environment variable is required.", file=sys.stderr)
        return 1
    if not repo or "/" not in repo:
        print(
            "REPO environment variable must be in 'owner/name' format.",
            file=sys.stderr,
        )
        return 1
    if not issue_number_raw.isdigit() or int(issue_number_raw) <= 0:
        print(f"Invalid ISSUE_NUMBER: {issue_number_raw!r}", file=sys.stderr)
        return 1
    if not pr_number_raw.isdigit() or int(pr_number_raw) <= 0:
        print(f"Invalid PR_NUMBER: {pr_number_raw!r}", file=sys.stderr)
        return 1

    issue_number = int(issue_number_raw)
    pr_number = int(pr_number_raw)
    gateway = GhCliClosingRefGateway(token=token)
    removed = unlink_closing_reference(gateway, repo, issue_number, pr_number)
    if removed:
        print(
            f"Removed closing reference from issue #{issue_number} for PR #{pr_number}."
        )
    else:
        print(
            f"PR #{pr_number} is not listed in closing references for "
            f"issue #{issue_number}."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
