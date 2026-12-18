"""Close open pull requests linked to a closed GitHub issue."""

from __future__ import annotations

import json
import os
import re
import subprocess  # nosec B404
import sys
from typing import Any

_TIMELINE_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    issue(number: $number) {
      timelineItems(
        first: 100
        itemTypes: [CROSS_REFERENCED_EVENT, CONNECTED_EVENT]
      ) {
        nodes {
          ... on CrossReferencedEvent {
            source {
              ... on PullRequest {
                number
                state
                repository {
                  nameWithOwner
                }
              }
            }
          }
          ... on ConnectedEvent {
            subject {
              ... on PullRequest {
                number
                state
                repository {
                  nameWithOwner
                }
              }
            }
          }
        }
      }
    }
  }
}
""".strip()


def _run_gh(args: list[str], *, input_text: str | None = None) -> str:
    """Execute a gh CLI command and return stdout."""
    result = subprocess.run(  # nosec B603, B607
        ["gh", *args],
        input=input_text,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def _find_timeline_prs(repo: str, issue_number: int) -> set[int]:
    """Return open PR numbers linked to the issue via GitHub timeline events."""
    owner, name = repo.split("/", 1)
    raw = _run_gh(
        [
            "api",
            "graphql",
            "-f",
            f"query={_TIMELINE_QUERY}",
            "-f",
            f"owner={owner}",
            "-f",
            f"name={name}",
            "-F",
            f"number={issue_number}",
        ]
    )
    payload: dict[str, Any] = json.loads(raw)
    nodes: list[dict[str, Any]] = (
        payload.get("data", {})
        .get("repository", {})
        .get("issue", {})
        .get("timelineItems", {})
        .get("nodes", [])
    )

    pr_numbers: set[int] = set()
    for node in nodes:
        pr = node.get("source") or node.get("subject")
        if not isinstance(pr, dict):
            continue
        if pr.get("state") != "OPEN":
            continue
        if pr.get("repository", {}).get("nameWithOwner") != repo:
            continue
        number = pr.get("number")
        if isinstance(number, int):
            pr_numbers.add(number)
    return pr_numbers


def _find_matching_open_prs(repo: str, issue_number: int) -> set[int]:
    """Return open PR numbers referencing the issue or its .intent directory."""
    raw = _run_gh(
        [
            "pr",
            "list",
            "--repo",
            repo,
            "--state",
            "open",
            "--limit",
            "100",
            "--json",
            "number,title,body,files",
        ]
    )
    prs: list[dict[str, Any]] = json.loads(raw)
    issue_ref_pattern = re.compile(rf"(?<!\w)#{issue_number}(?!\d)")
    intent_prefix = f".intent/issue-{issue_number}/"

    pr_numbers: set[int] = set()
    for pr in prs:
        number = pr.get("number")
        if not isinstance(number, int):
            continue
        title = pr.get("title") or ""
        body = pr.get("body") or ""
        files = pr.get("files") or []

        matches_ref = bool(
            issue_ref_pattern.search(title) or issue_ref_pattern.search(body)
        )
        matches_intent = any(
            isinstance(f, dict) and str(f.get("path", "")).startswith(intent_prefix)
            for f in files
        )
        if matches_ref or matches_intent:
            pr_numbers.add(number)
    return pr_numbers


def find_linked_open_prs(repo: str, issue_number: int) -> list[int]:
    """Return sorted open PR numbers linked to the given issue."""
    linked = _find_timeline_prs(repo, issue_number) | _find_matching_open_prs(
        repo, issue_number
    )
    return sorted(linked)


def find_open_sub_issues(repo: str, issue_number: int) -> list[int]:
    """Return sorted open sub-issue numbers for the given parent issue."""
    raw = _run_gh(
        [
            "api",
            f"/repos/{repo}/issues/{issue_number}/sub_issues",
            "--paginate",
        ]
    )
    items: list[dict[str, Any]] = json.loads(raw) if raw.strip() else []
    sub_numbers = {
        item["number"]
        for item in items
        if isinstance(item, dict)
        and item.get("state") == "open"
        and isinstance(item.get("number"), int)
    }
    return sorted(sub_numbers)


def close_related_prs(repo: str, issue_number: int) -> list[int]:
    """Close all open PRs and open sub-issues linked to the given issue."""
    open_sub_issues = find_open_sub_issues(repo, issue_number)
    linked_prs = set(find_linked_open_prs(repo, issue_number))
    for sub_issue_number in open_sub_issues:
        linked_prs.update(find_linked_open_prs(repo, sub_issue_number))

    pr_numbers = sorted(linked_prs)
    comment = f"Closing automatically because related issue #{issue_number} was closed."
    for pr_number in pr_numbers:
        _run_gh(
            [
                "pr",
                "close",
                str(pr_number),
                "--repo",
                repo,
                "--comment",
                comment,
            ]
        )

    for sub_issue_number in open_sub_issues:
        _run_gh(
            [
                "issue",
                "close",
                str(sub_issue_number),
                "--repo",
                repo,
                "--comment",
                f"Closing automatically because parent issue #{issue_number} "
                "was closed.",
            ]
        )
    return pr_numbers


def main() -> int:
    """Validate environment inputs and close open PRs linked to the closed issue."""
    repo = os.environ.get("REPO", "").strip()
    issue_number_raw = os.environ.get("ISSUE_NUMBER", "").strip()

    if not repo or "/" not in repo:
        print(
            "REPO environment variable must be in 'owner/name' format.",
            file=sys.stderr,
        )
        return 1
    if not issue_number_raw.isdigit() or int(issue_number_raw) <= 0:
        print(f"Invalid ISSUE_NUMBER: {issue_number_raw!r}", file=sys.stderr)
        return 1

    issue_number = int(issue_number_raw)
    closed_prs = close_related_prs(repo, issue_number)
    if closed_prs:
        print(
            f"Closed {len(closed_prs)} related PR(s) for issue #{issue_number}: "
            f"{', '.join(f'#{n}' for n in closed_prs)}"
        )
    else:
        print(f"No open related PRs found for issue #{issue_number}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
