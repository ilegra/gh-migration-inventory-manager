"""Validate human plan approval on an Architecture Sub-Issue and launch Phase B."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess  # nosec B404
import sys
from datetime import UTC, datetime
from typing import Any, Protocol

_ARCH_MARKER_RE = re.compile(r"<!--\s*arch-sub-issue-for:\s*#(\d+)\s*-->")
_ALLOWED_APPROVER_PERMISSIONS: frozenset[str] = frozenset(
    {"admin", "maintain", "write"}
)
_SETUP_WORKFLOW_FILE = "implementation-setup.yaml"


class PlanApprovalGateway(Protocol):
    """Protocol abstracting GitHub API operations for architecture plan approval."""

    def get_issue(self, repo: str, issue_number: int) -> dict[str, Any]:
        """Return issue payload (state, body, labels, pull_request)."""

    def get_user_permission(self, repo: str, username: str) -> str:
        """Return repository collaborator permission level for username."""

    def remove_issue_label(self, repo: str, issue_number: int, label: str) -> None:
        """Remove a label from an issue if present."""

    def post_issue_comment(self, repo: str, issue_number: int, body: str) -> None:
        """Post a comment on an issue."""

    def close_issue(self, repo: str, issue_number: int) -> None:
        """Close an issue."""

    def dispatch_workflow(
        self, repo: str, workflow_file: str, inputs: dict[str, str]
    ) -> None:
        """Trigger a GitHub Actions workflow_dispatch event."""


class GhCliPlanApprovalGateway:
    """PlanApprovalGateway implementation backed by the gh CLI."""

    def _run_gh(self, args: list[str], *, input_text: str | None = None) -> str:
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

    def get_issue(self, repo: str, issue_number: int) -> dict[str, Any]:
        raw = self._run_gh(["api", f"/repos/{repo}/issues/{issue_number}"])
        result: dict[str, Any] = json.loads(raw)
        return result

    def get_user_permission(self, repo: str, username: str) -> str:
        result = subprocess.run(  # nosec B603, B607
            [
                "gh",
                "api",
                f"/repos/{repo}/collaborators/{username}/permission",
                "-q",
                ".permission",
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        if result.returncode != 0:
            return "none"
        return result.stdout.strip().lower() or "none"

    def remove_issue_label(self, repo: str, issue_number: int, label: str) -> None:
        self._run_gh(
            [
                "issue",
                "edit",
                str(issue_number),
                "--repo",
                repo,
                "--remove-label",
                label,
            ]
        )

    def post_issue_comment(self, repo: str, issue_number: int, body: str) -> None:
        self._run_gh(
            [
                "issue",
                "comment",
                str(issue_number),
                "--repo",
                repo,
                "--body-file",
                "-",
            ],
            input_text=body,
        )

    def close_issue(self, repo: str, issue_number: int) -> None:
        self._run_gh(["issue", "close", str(issue_number), "--repo", repo])

    def dispatch_workflow(
        self, repo: str, workflow_file: str, inputs: dict[str, str]
    ) -> None:
        args = ["workflow", "run", workflow_file, "--repo", repo]
        for key, value in inputs.items():
            args.extend(["-f", f"{key}={value}"])
        self._run_gh(args)


def _extract_label_names(issue: dict[str, Any]) -> set[str]:
    return {
        str(item.get("name", ""))
        for item in (issue.get("labels") or [])
        if isinstance(item, dict)
    }


def _is_bot_actor(actor: str, sender_type: str) -> bool:
    return sender_type.strip().lower() == "bot" or actor.strip().lower().endswith(
        "[bot]"
    )


def approve_arch_plan(
    gateway: PlanApprovalGateway,
    *,
    repo: str,
    issue_number: int,
    actor: str,
    sender_type: str = "User",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Validate human approval, audit & close arch sub-issue, and trigger Phase B."""
    if not repo or "/" not in repo:
        raise ValueError("repo must be in 'owner/name' format.")
    if issue_number <= 0:
        raise ValueError(f"issue_number must be positive, got {issue_number}.")
    clean_actor = actor.strip()
    if not clean_actor:
        raise ValueError("actor must not be empty.")

    issue = gateway.get_issue(repo, issue_number)
    if issue.get("pull_request") is not None:
        return {
            "issue_number": issue_number,
            "skipped": True,
            "reason": "pull_request",
        }

    body = str(issue.get("body") or "")
    match = _ARCH_MARKER_RE.search(body)
    if match is None:
        return {
            "issue_number": issue_number,
            "skipped": True,
            "reason": "not_arch_sub_issue",
        }
    parent_issue_number = int(match.group(1))

    if str(issue.get("state") or "open").lower() != "open":
        return {
            "issue_number": issue_number,
            "parent_issue_number": parent_issue_number,
            "skipped": True,
            "reason": "already_closed",
        }

    labels = _extract_label_names(issue)
    is_bot = _is_bot_actor(clean_actor, sender_type)
    permission = (
        "none" if is_bot else gateway.get_user_permission(repo, clean_actor).lower()
    )
    if is_bot or permission not in _ALLOWED_APPROVER_PERMISSIONS:
        if "plan:approved" in labels:
            gateway.remove_issue_label(repo, issue_number, "plan:approved")
        gateway.post_issue_comment(
            repo,
            issue_number,
            (
                f"Rejected `plan:approved` from `@{clean_actor}`: only human "
                f"collaborators with `write`, `maintain`, or `admin` permission "
                f"may approve an architecture design (bots cannot self-approve)."
            ),
        )
        return {
            "issue_number": issue_number,
            "parent_issue_number": parent_issue_number,
            "skipped": True,
            "reason": "unauthorized_actor",
        }

    timestamp = (now or datetime.now(UTC)).astimezone(UTC).isoformat()
    design_sha256 = hashlib.sha256(body.encode("utf-8")).hexdigest()

    if "plan:review" in labels:
        gateway.remove_issue_label(repo, issue_number, "plan:review")

    audit_comment = (
        f"<!-- plan-approved: actor=@{clean_actor} timestamp={timestamp} "
        f"sha256={design_sha256} parent=#{parent_issue_number} -->\n"
        f"## Architecture Design Approved\n\n"
        f"- **Approved by:** @{clean_actor} (`{permission}`)\n"
        f"- **Approved at:** `{timestamp}`\n"
        f"- **Parent Issue:** #{parent_issue_number}\n"
        f"- **Design Body SHA-256:** `{design_sha256}`\n\n"
        f"Closing this Architecture Sub-Issue as the immutable approved design "
        f"and triggering Phase B (`implementation-setup.yaml`, `phase=impl`)."
    )
    gateway.post_issue_comment(repo, issue_number, audit_comment)
    gateway.close_issue(repo, issue_number)
    gateway.dispatch_workflow(
        repo,
        _SETUP_WORKFLOW_FILE,
        {
            "issue_number": str(parent_issue_number),
            "phase": "impl",
            "arch_sub_issue_number": str(issue_number),
        },
    )

    return {
        "issue_number": issue_number,
        "parent_issue_number": parent_issue_number,
        "approved_by": clean_actor,
        "permission": permission,
        "design_sha256": design_sha256,
        "skipped": False,
        "reason": "approved_and_dispatched",
    }


def main() -> int:
    """CLI entrypoint for architecture plan approval handling."""
    repo = os.environ.get("REPO", "").strip()
    issue_raw = os.environ.get("ISSUE_NUMBER", "").strip()
    actor = os.environ.get("ACTOR", "").strip()
    sender_type = os.environ.get("SENDER_TYPE", "User").strip()

    if not repo or "/" not in repo:
        print("REPO must be in 'owner/name' format.", file=sys.stderr)
        return 1
    if not issue_raw.isdigit() or int(issue_raw) <= 0:
        print(f"Invalid ISSUE_NUMBER: {issue_raw!r}", file=sys.stderr)
        return 1
    if not actor:
        print("ACTOR environment variable is required.", file=sys.stderr)
        return 1

    result = approve_arch_plan(
        GhCliPlanApprovalGateway(),
        repo=repo,
        issue_number=int(issue_raw),
        actor=actor,
        sender_type=sender_type,
    )
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
