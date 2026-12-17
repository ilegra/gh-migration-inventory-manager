"""Provision branch, Draft PR, Sub-Issue, and Copilot assignment for a locked intent."""

from __future__ import annotations

import json
import os
import re
import subprocess  # nosec B404
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

_TYPE_TO_PREFIX: dict[str, str] = {
    "feature": "feat",
    "bug": "fix",
    "maintenance": "chore",
}
_AWAITING_REPLY_LABEL = "acceptance:awaiting-reply"
_MAX_BODY_CHARS = 60000


@dataclass(frozen=True)
class IntentMetadata:
    """Parsed metadata from .intent/issue-<N>/intent.md."""

    issue_number: int
    issue_type: str
    branch_prefix: str
    labels: list[str]
    raw_content: str


class GitHubGateway(Protocol):
    """Protocol abstracting GitHub API operations for testable orchestration."""

    def get_repo_labels(self, repo: str) -> set[str]:
        """Return existing label names in the repository."""

    def create_label(self, repo: str, name: str, color: str, description: str) -> None:
        """Create a repository label."""

    def branch_exists(self, repo: str, branch: str) -> bool:
        """Return True if the remote branch exists."""

    def create_bootstrap_branch(
        self, repo: str, branch: str, base_branch: str, commit_message: str
    ) -> None:
        """Create a new branch with an empty bootstrap commit."""

    def find_open_pr(self, repo: str, head_branch: str, base_branch: str) -> int | None:
        """Return open PR number matching head->base, or None."""

    def create_draft_pr(
        self, repo: str, title: str, body: str, head_branch: str, base_branch: str
    ) -> int:
        """Create a Draft PR and return its PR number."""

    def get_issue(self, repo: str, issue_number: int) -> dict[str, Any]:
        """Return issue payload (title, body, id, number)."""

    def get_issue_comments(self, repo: str, issue_number: int) -> list[dict[str, Any]]:
        """Return issue comments."""

    def list_sub_issues(
        self, repo: str, parent_issue_number: int
    ) -> list[dict[str, Any]]:
        """Return sub-issues attached to the parent issue."""

    def create_issue(
        self, repo: str, title: str, body: str, labels: list[str]
    ) -> dict[str, Any]:
        """Create an issue and return its payload (including numeric id and number)."""

    def attach_sub_issue(
        self, repo: str, parent_issue_number: int, sub_issue_id: int
    ) -> None:
        """Attach an existing issue as a sub-issue of the parent issue."""

    def assign_copilot_agent(
        self,
        repo: str,
        issue_number: int,
        base_branch: str,
        custom_agent: str,
        custom_instructions: str,
    ) -> None:
        """Assign copilot-swe-agent[bot] to an issue with agent_assignment."""


class GhCliGateway:
    """GitHubGateway implementation backed by the gh CLI."""

    def __init__(self, *, app_token: str, copilot_token: str) -> None:
        self._app_token = app_token
        self._copilot_token = copilot_token

    def _run_gh(
        self,
        args: list[str],
        *,
        token: str | None = None,
        input_text: str | None = None,
    ) -> str:
        env = dict(os.environ)
        env["GH_TOKEN"] = token if token is not None else self._app_token
        result = subprocess.run(  # nosec B603, B607
            ["gh", *args],
            input=input_text,
            text=True,
            capture_output=True,
            env=env,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(f"gh {' '.join(args)} failed: {result.stderr.strip()}")
        return result.stdout

    def get_repo_labels(self, repo: str) -> set[str]:
        raw = self._run_gh(
            ["label", "list", "--repo", repo, "--limit", "100", "--json", "name"]
        )
        data: list[dict[str, str]] = json.loads(raw) if raw.strip() else []
        return {item["name"] for item in data if "name" in item}

    def create_label(self, repo: str, name: str, color: str, description: str) -> None:
        self._run_gh(
            [
                "label",
                "create",
                name,
                "--repo",
                repo,
                "--color",
                color,
                "--description",
                description,
            ]
        )

    def branch_exists(self, repo: str, branch: str) -> bool:
        env = dict(os.environ)
        env["GH_TOKEN"] = self._app_token
        result = subprocess.run(  # nosec B603, B607
            ["gh", "api", f"/repos/{repo}/git/ref/heads/{branch}"],
            text=True,
            capture_output=True,
            env=env,
            check=False,
        )
        return result.returncode == 0

    def create_bootstrap_branch(
        self, repo: str, branch: str, base_branch: str, commit_message: str
    ) -> None:
        base_ref = json.loads(
            self._run_gh(["api", f"/repos/{repo}/git/ref/heads/{base_branch}"])
        )
        base_sha = str(base_ref["object"]["sha"])
        base_commit = json.loads(
            self._run_gh(["api", f"/repos/{repo}/git/commits/{base_sha}"])
        )
        tree_sha = str(base_commit["tree"]["sha"])

        commit_payload = json.dumps(
            {
                "message": commit_message,
                "tree": tree_sha,
                "parents": [base_sha],
            }
        )
        new_commit = json.loads(
            self._run_gh(
                ["api", f"/repos/{repo}/git/commits", "-X", "POST", "--input", "-"],
                input_text=commit_payload,
            )
        )
        new_sha = str(new_commit["sha"])
        ref_payload = json.dumps({"ref": f"refs/heads/{branch}", "sha": new_sha})
        self._run_gh(
            ["api", f"/repos/{repo}/git/refs", "-X", "POST", "--input", "-"],
            input_text=ref_payload,
        )

    def find_open_pr(self, repo: str, head_branch: str, base_branch: str) -> int | None:
        raw = self._run_gh(
            [
                "pr",
                "list",
                "--repo",
                repo,
                "--state",
                "open",
                "--head",
                head_branch,
                "--base",
                base_branch,
                "--json",
                "number",
            ]
        )
        prs: list[dict[str, Any]] = json.loads(raw) if raw.strip() else []
        if not prs:
            return None
        number = prs[0].get("number")
        return int(number) if isinstance(number, int) else None

    def create_draft_pr(
        self, repo: str, title: str, body: str, head_branch: str, base_branch: str
    ) -> int:
        raw = self._run_gh(
            [
                "pr",
                "create",
                "--repo",
                repo,
                "--draft",
                "--title",
                title,
                "--body-file",
                "-",
                "--head",
                head_branch,
                "--base",
                base_branch,
            ],
            input_text=body,
        )
        match = re.search(r"/pull/(\d+)", raw)
        if not match:
            raise RuntimeError(f"Could not parse PR number from gh output: {raw!r}")
        return int(match.group(1))

    def get_issue(self, repo: str, issue_number: int) -> dict[str, Any]:
        raw = self._run_gh(["api", f"/repos/{repo}/issues/{issue_number}"])
        result: dict[str, Any] = json.loads(raw)
        return result

    def get_issue_comments(self, repo: str, issue_number: int) -> list[dict[str, Any]]:
        raw = self._run_gh(
            ["api", f"/repos/{repo}/issues/{issue_number}/comments", "--paginate"]
        )
        result: list[dict[str, Any]] = json.loads(raw) if raw.strip() else []
        return result

    def list_sub_issues(
        self, repo: str, parent_issue_number: int
    ) -> list[dict[str, Any]]:
        raw = self._run_gh(
            [
                "api",
                f"/repos/{repo}/issues/{parent_issue_number}/sub_issues",
                "--paginate",
            ]
        )
        result: list[dict[str, Any]] = json.loads(raw) if raw.strip() else []
        return result

    def create_issue(
        self, repo: str, title: str, body: str, labels: list[str]
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"title": title, "body": body}
        if labels:
            payload["labels"] = labels
        raw = self._run_gh(
            ["api", f"/repos/{repo}/issues", "-X", "POST", "--input", "-"],
            input_text=json.dumps(payload),
        )
        result: dict[str, Any] = json.loads(raw)
        return result

    def attach_sub_issue(
        self, repo: str, parent_issue_number: int, sub_issue_id: int
    ) -> None:
        self._run_gh(
            [
                "api",
                f"/repos/{repo}/issues/{parent_issue_number}/sub_issues",
                "-X",
                "POST",
                "--input",
                "-",
            ],
            input_text=json.dumps({"sub_issue_id": sub_issue_id}),
        )

    def assign_copilot_agent(
        self,
        repo: str,
        issue_number: int,
        base_branch: str,
        custom_agent: str,
        custom_instructions: str,
    ) -> None:
        payload = {
            "assignees": ["copilot-swe-agent[bot]"],
            "agent_assignment": {
                "target_repo": repo,
                "base_branch": base_branch,
                "custom_agent": custom_agent,
                "custom_instructions": custom_instructions,
            },
        }
        self._run_gh(
            [
                "api",
                "--method",
                "POST",
                "-H",
                "Accept: application/vnd.github+json",
                "-H",
                "X-GitHub-Api-Version: 2022-11-28",
                f"/repos/{repo}/issues/{issue_number}/assignees",
                "--input",
                "-",
            ],
            token=self._copilot_token,
            input_text=json.dumps(payload),
        )


def parse_intent_file(intent_path: Path, issue_number: int) -> IntentMetadata:
    """Parse classification type and labels from an intent.md file."""
    content = intent_path.read_text(encoding="utf-8")
    type_match = re.search(
        r"^\s*-\s*\*\*Type:\*\*\s*(feature|bug|maintenance)\b",
        content,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    issue_type = type_match.group(1).lower() if type_match else "feature"
    branch_prefix = _TYPE_TO_PREFIX.get(issue_type, "feat")

    labels_match = re.search(
        r"^\s*-\s*\*\*Labels:\*\*\s*(.+)$", content, flags=re.MULTILINE
    )
    labels: list[str] = []
    if labels_match:
        labels = [
            lbl.strip().strip("`")
            for lbl in labels_match.group(1).split(",")
            if lbl.strip()
        ]

    return IntentMetadata(
        issue_number=issue_number,
        issue_type=issue_type,
        branch_prefix=branch_prefix,
        labels=labels,
        raw_content=content,
    )


def _format_advisory_thread(
    parent_issue: dict[str, Any], comments: list[dict[str, Any]]
) -> str:
    """Render parent issue body and discussion comments as advisory context."""
    parts: list[str] = []
    parent_body = str(parent_issue.get("body") or "").strip()
    if parent_body:
        parts.append(f"### Original Issue Description\n\n{parent_body}")

    if comments:
        comment_lines = ["### Issue Discussion Thread"]
        for comment in comments:
            user_info = comment.get("user") or {}
            author = str(user_info.get("login") or "unknown")
            body = str(comment.get("body") or "").strip()
            if body:
                comment_lines.append(f"**@{author}:**\n{body}")
        if len(comment_lines) > 1:
            parts.append("\n\n---\n\n".join(comment_lines))

    return "\n\n".join(parts)


def build_sub_issue_body(
    metadata: IntentMetadata,
    feature_branch: str,
    feature_pr_number: int,
    parent_issue: dict[str, Any],
    comments: list[dict[str, Any]],
) -> str:
    """Build the Sub-Issue markdown body embedding intent.md and advisory thread."""
    advisory_thread = _format_advisory_thread(parent_issue, comments)
    header = (
        f"<!-- acceptance-sub-issue-for: #{metadata.issue_number} -->\n"
        f"<!-- parent-issue: {metadata.issue_number} -->\n"
        f"<!-- base-branch: {feature_branch} -->\n"
        f"<!-- feature-pr: {feature_pr_number} -->\n\n"
        f"## Acceptance Spec Task for Issue #{metadata.issue_number}\n\n"
        f"- **Parent Issue:** #{metadata.issue_number}\n"
        f"- **Target Feature Branch:** `{feature_branch}`\n"
        f"- **Feature Draft PR:** #{feature_pr_number}\n"
        f"- **Authoritative Intent:** "
        f"`.intent/issue-{metadata.issue_number}/intent.md`\n\n"
        f"---\n\n"
        f"## Locked Intent (Authoritative Specification)\n\n"
        f"{metadata.raw_content.strip()}\n"
    )

    if not advisory_thread:
        return header

    advisory_section = (
        "\n---\n\n"
        "## Parent Issue Thread (Advisory Context Only)\n\n"
        "> Use this discussion only to understand rationale and surface in-scope "
        "edge cases. "
        "`intent.md` above remains the single authoritative specification.\n\n"
        f"{advisory_thread}\n"
    )
    combined = header + advisory_section
    if len(combined) > _MAX_BODY_CHARS:
        combined = (
            combined[: _MAX_BODY_CHARS - 80] + "\n\n...[advisory thread truncated]...\n"
        )
    return combined


def orchestrate_acceptance_setup(
    gateway: GitHubGateway,
    *,
    repo: str,
    issue_number: int,
    intent_path: Path,
) -> dict[str, Any]:
    """Execute idempotent post-intent setup and assign acceptance-tester."""
    metadata = parse_intent_file(intent_path, issue_number)
    feature_branch = f"{metadata.branch_prefix}/issue-{issue_number}"

    repo_labels = gateway.get_repo_labels(repo)
    if _AWAITING_REPLY_LABEL not in repo_labels:
        gateway.create_label(
            repo,
            _AWAITING_REPLY_LABEL,
            "fbca04",
            "Acceptance-tester agent is awaiting human/architect reply",
        )
        repo_labels.add(_AWAITING_REPLY_LABEL)

    if not gateway.branch_exists(repo, feature_branch):
        gateway.create_bootstrap_branch(
            repo,
            feature_branch,
            "main",
            f"chore(intent): initialize branch for #{issue_number} [skip ci]",
        )

    parent_issue = gateway.get_issue(repo, issue_number)
    parent_title = str(parent_issue.get("title") or f"Issue #{issue_number}")

    feature_pr_number = gateway.find_open_pr(repo, feature_branch, "main")
    if feature_pr_number is None:
        pr_title = f"{metadata.branch_prefix}(issue-{issue_number}): {parent_title}"
        pr_body = (
            f"Closes #{issue_number}\n\n"
            f"Feature implementation PR initialized from "
            f"`.intent/issue-{issue_number}/intent.md`.\n"
            f"Awaiting frozen black-box acceptance specification merge into "
            f"`{feature_branch}`."
        )
        feature_pr_number = gateway.create_draft_pr(
            repo, pr_title, pr_body, feature_branch, "main"
        )

    marker = f"<!-- acceptance-sub-issue-for: #{issue_number} -->"
    existing_subs = gateway.list_sub_issues(repo, issue_number)
    sub_issue_number: int | None = None
    for sub in existing_subs:
        if marker in str(sub.get("body") or ""):
            num = sub.get("number")
            if isinstance(num, int):
                sub_issue_number = num
                break

    if sub_issue_number is None:
        comments = gateway.get_issue_comments(repo, issue_number)
        sub_body = build_sub_issue_body(
            metadata, feature_branch, feature_pr_number, parent_issue, comments
        )
        valid_labels = [lbl for lbl in metadata.labels if lbl in repo_labels]
        created = gateway.create_issue(
            repo,
            f"test(acceptance): spec for #{issue_number} - {parent_title}",
            sub_body,
            valid_labels,
        )
        sub_issue_number = int(created["number"])
        sub_issue_db_id = int(created["id"])
        gateway.attach_sub_issue(repo, issue_number, sub_issue_db_id)

    custom_instructions = (
        f"Author the frozen black-box acceptance test suite for Parent Issue "
        f"#{issue_number} from `.intent/issue-{issue_number}/intent.md` on base branch "
        f"`{feature_branch}` (stacked PR targeting `{feature_branch}`)."
    )
    gateway.assign_copilot_agent(
        repo,
        sub_issue_number,
        feature_branch,
        "acceptance-tester",
        custom_instructions,
    )

    return {
        "issue_number": issue_number,
        "feature_branch": feature_branch,
        "feature_pr_number": feature_pr_number,
        "sub_issue_number": sub_issue_number,
    }


def main() -> int:
    """CLI entrypoint for post-intent acceptance setup."""
    repo = os.environ.get("REPO", "").strip()
    issue_raw = os.environ.get("ISSUE_NUMBER", "").strip()
    intent_raw = os.environ.get("INTENT_PATH", "").strip()
    app_token = os.environ.get("GH_TOKEN", "").strip()
    copilot_token = os.environ.get("COPILOT_GITHUB_TOKEN", "").strip()

    if not repo or "/" not in repo:
        print("REPO must be in 'owner/name' format.", file=sys.stderr)
        return 1
    if not issue_raw.isdigit() or int(issue_raw) <= 0:
        print(f"Invalid ISSUE_NUMBER: {issue_raw!r}", file=sys.stderr)
        return 1
    if not app_token or not copilot_token:
        print("Both GH_TOKEN and COPILOT_GITHUB_TOKEN are required.", file=sys.stderr)
        return 1

    issue_number = int(issue_raw)
    intent_path = Path(intent_raw or f".intent/issue-{issue_number}/intent.md")
    if not intent_path.is_file():
        print(f"Intent file not found: {intent_path}", file=sys.stderr)
        return 1

    gateway = GhCliGateway(app_token=app_token, copilot_token=copilot_token)
    result = orchestrate_acceptance_setup(
        gateway,
        repo=repo,
        issue_number=issue_number,
        intent_path=intent_path,
    )
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
