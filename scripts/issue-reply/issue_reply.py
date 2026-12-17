"""Post a formatted reply and assign validated labels on a GitHub issue."""

from __future__ import annotations

import json
import os
import subprocess  # nosec B404
import sys

AGENT_CONFIGS: dict[str, tuple[str, str]] = {
    "intent-specifier": ("<!-- intent-specifier-agent -->", "intent:awaiting-reply"),
    "acceptance-tester": (
        "<!-- acceptance-tester-agent -->",
        "acceptance:awaiting-reply",
    ),
}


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


def _get_repo_labels(repo: str) -> set[str]:
    """Return the set of existing label names in the repository."""
    raw = _run_gh(["label", "list", "--repo", repo, "--limit", "100", "--json", "name"])
    data: list[dict[str, str]] = json.loads(raw)
    return {item["name"] for item in data if "name" in item}


def _get_issue_labels(repo: str, issue_number: str) -> set[str]:
    """Return the set of label names currently applied to the issue."""
    raw = _run_gh(["issue", "view", issue_number, "--repo", repo, "--json", "labels"])
    data: dict[str, list[dict[str, str]]] = json.loads(raw)
    return {item["name"] for item in data.get("labels", []) if "name" in item}


def main() -> int:
    """Validate inputs, post issue comment, and update issue labels."""
    repo = os.environ.get("REPO", "").strip()
    issue_number = os.environ.get("ISSUE_NUMBER", "").strip()
    body = os.environ.get("REPLY_BODY", "").strip()
    raw_labels = os.environ.get("REPLY_LABELS", "")
    awaiting_reply = os.environ.get("AWAITING_REPLY", "false").strip().lower() == "true"
    agent_name = (
        os.environ.get("AGENT_NAME", "intent-specifier").strip() or "intent-specifier"
    )

    if agent_name not in AGENT_CONFIGS:
        print(f"Unsupported AGENT_NAME: {agent_name!r}", file=sys.stderr)
        return 1

    agent_marker, awaiting_reply_label = AGENT_CONFIGS[agent_name]

    if not repo:
        print("REPO environment variable is required.", file=sys.stderr)
        return 1
    if not issue_number.isdigit() or int(issue_number) <= 0:
        print(f"Invalid ISSUE_NUMBER: {issue_number!r}", file=sys.stderr)
        return 1
    if not body:
        print("REPLY_BODY cannot be empty.", file=sys.stderr)
        return 1

    if agent_marker not in body:
        body = f"{body}\n\n{agent_marker}"

    available_labels = _get_repo_labels(repo)
    requested_labels = [
        lbl.strip().strip("`") for lbl in raw_labels.split(",") if lbl.strip()
    ]
    valid_labels = [lbl for lbl in requested_labels if lbl in available_labels]

    if (
        awaiting_reply
        and awaiting_reply_label in available_labels
        and awaiting_reply_label not in valid_labels
    ):
        valid_labels.append(awaiting_reply_label)

    _run_gh(
        ["issue", "comment", issue_number, "--repo", repo, "--body-file", "-"],
        input_text=body,
    )

    if valid_labels:
        _run_gh(
            [
                "issue",
                "edit",
                issue_number,
                "--repo",
                repo,
                "--add-label",
                ",".join(valid_labels),
            ]
        )

    if not awaiting_reply:
        current_labels = _get_issue_labels(repo, issue_number)
        if awaiting_reply_label in current_labels:
            _run_gh(
                [
                    "issue",
                    "edit",
                    issue_number,
                    "--repo",
                    repo,
                    "--remove-label",
                    awaiting_reply_label,
                ]
            )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
