"""GitHub source acceptance spec.

Interface bindings: one ``scrape github --organization <org>`` CLI invocation
uses a synthetic token and ``--api-url`` pointing to a seeded local REST server,
then synchronizes to the existing four spreadsheet tabs.
Compatibility rules: repository settings and organization rulesets use
``project:<org>`` with an empty repository; repository rulesets use
``repo:<org>/<repo>``; raw policy JSON preserves source type and identity;
re-scrapes preserve migration history and existing row counts.
Red-state expectations: until GitHub source discovery is implemented, the CLI
does not accept ``github`` and cannot produce the expected four-tab inventory.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Generator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse

import pytest

from gh_migration_inventory_manager import Inventory, MigrationStatus, Spreadsheet
from gh_migration_inventory_manager.cli import build_parser, main, run_cli

_ORGANIZATION = "seeded-source"
_REPOSITORY = "payments-api"
_VALID_TOKEN = "synthetic-github-token"
_RESTRICTED_TOKEN = "synthetic-github-restricted-token"


@pytest.fixture
def github_rest_server() -> Generator[dict[str, Any], None, None]:
    """Serve deterministic GitHub REST responses without external API access."""
    request_paths: list[str] = []

    class GitHubHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            path = urlparse(self.path).path
            request_paths.append(path)
            authorization = self.headers.get("Authorization", "")
            valid_auth = "Bearer " + _VALID_TOKEN
            restricted_auth = "Bearer " + _RESTRICTED_TOKEN
            if authorization not in (valid_auth, restricted_auth):
                self._send_json(401, {"message": "Bad credentials"})
                return
            if authorization == restricted_auth and path == (
                f"/orgs/{_ORGANIZATION}/teams"
            ):
                self._send_json(
                    403, {"message": "Resource not accessible by integration"}
                )
                return

            repository = {
                "id": 101,
                "name": _REPOSITORY,
                "full_name": f"{_ORGANIZATION}/{_REPOSITORY}",
                "private": True,
                "default_branch": "main",
                "language": "Python",
                "pushed_at": "2026-11-02T12:00:00Z",
                "updated_at": "2026-11-02T12:00:00Z",
                "html_url": f"https://github.com/{_ORGANIZATION}/{_REPOSITORY}",
            }
            repository_ruleset = {
                "id": 301,
                "name": "payments-main-guard",
                "source_type": "Repository",
                "source": f"{_ORGANIZATION}/{_REPOSITORY}",
                "target": "branch",
                "enforcement": "active",
                "conditions": {"ref_name": {"include": ["refs/heads/main"]}},
                "rules": [
                    {
                        "type": "pull_request",
                        "parameters": {"required_approving_review_count": 2},
                    }
                ],
            }
            organization_ruleset = {
                "id": 401,
                "name": "organization-no-force-push",
                "source_type": "Organization",
                "source": _ORGANIZATION,
                "target": "branch",
                "enforcement": "active",
                "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"]}},
                "rules": [{"type": "non_fast_forward"}],
            }

            if path == f"/orgs/{_ORGANIZATION}":
                self._send_json(
                    200,
                    {
                        "login": _ORGANIZATION,
                        "default_repository_permission": "read",
                    },
                )
            elif path == f"/orgs/{_ORGANIZATION}/repos":
                self._send_json(200, [repository])
            elif path == f"/repos/{_ORGANIZATION}/{_REPOSITORY}":
                self._send_json(200, repository)
            elif path == f"/repos/{_ORGANIZATION}/{_REPOSITORY}/languages":
                self._send_json(200, {"Python": 100})
            elif path == f"/repos/{_ORGANIZATION}/{_REPOSITORY}/commits":
                self._send_json(
                    200,
                    [{"commit": {"committer": {"date": "2026-11-02T12:00:00Z"}}}],
                )
            elif path == (
                f"/repos/{_ORGANIZATION}/{_REPOSITORY}/actions/workflows"
            ):
                self._send_json(
                    200,
                    {
                        "total_count": 1,
                        "workflows": [
                            {
                                "id": 501,
                                "name": "Build and test",
                                "path": ".github/workflows/ci.yml",
                                "state": "active",
                                "url": "https://api.github.test/workflows/501",
                            }
                        ],
                    },
                )
            elif path == f"/orgs/{_ORGANIZATION}/teams":
                self._send_json(
                    200,
                    [
                        {
                            "id": 601,
                            "name": "Platform Engineering",
                            "slug": "platform-engineering",
                            "members_count": 4,
                        }
                    ],
                )
            elif path == (
                f"/orgs/{_ORGANIZATION}/teams/platform-engineering/repos"
            ):
                self._send_json(
                    200,
                    [
                        {
                            **repository,
                            "permissions": {
                                "admin": False,
                                "maintain": False,
                                "push": True,
                                "triage": False,
                                "pull": True,
                            },
                        }
                    ],
                )
            elif path == (
                f"/orgs/{_ORGANIZATION}/teams/platform-engineering/repos/"
                f"{_ORGANIZATION}/{_REPOSITORY}"
            ):
                self._send_json(
                    200,
                    {
                        **repository,
                        "permissions": {
                            "admin": False,
                            "maintain": False,
                            "push": True,
                            "triage": False,
                            "pull": True,
                        },
                    },
                )
            elif path == f"/orgs/{_ORGANIZATION}/rulesets":
                self._send_json(200, [organization_ruleset])
            elif path == f"/orgs/{_ORGANIZATION}/rulesets/401":
                self._send_json(200, organization_ruleset)
            elif path == (
                f"/repos/{_ORGANIZATION}/{_REPOSITORY}/rulesets"
            ):
                self._send_json(200, [repository_ruleset])
            elif path == (
                f"/repos/{_ORGANIZATION}/{_REPOSITORY}/rulesets/301"
            ):
                self._send_json(200, repository_ruleset)
            else:
                self._send_json(404, {"message": "Not Found"})

        def _send_json(self, status: int, payload: Any) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), GitHubHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield {
            "api_url": f"http://127.0.0.1:{server.server_address[1]}",
            "organization": _ORGANIZATION,
            "token": _VALID_TOKEN,
            "restricted_token": _RESTRICTED_TOKEN,
            "request_paths": request_paths,
        }
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _spreadsheet_for_tab(spreadsheet: Spreadsheet, tab_name: str) -> Spreadsheet:
    return Spreadsheet(
        id=spreadsheet.id,
        credentials=spreadsheet.credentials,
        sheet_name=tab_name,
    )


def _run_github_discovery(
    server: dict[str, Any],
    spreadsheet: Spreadsheet,
) -> int | None:
    args = build_parser().parse_args(
        [
            "scrape",
            "github",
            "--organization",
            server["organization"],
            "--token",
            server["token"],
            "--api-url",
            server["api_url"],
            "--spreadsheet-id",
            spreadsheet.id,
            "--credentials-path",
            spreadsheet.credentials.credentials_path,
        ]
    )
    return run_cli(args)


@pytest.mark.acceptance
def test_given_seeded_github_organization_when_running_cli_discovery_then_syncs_all_tabs(
    github_rest_server: dict[str, Any],
    isolated_spreadsheet: Spreadsheet,
) -> None:
    """Verify repositories, workflows, team grants, and policies use existing tabs."""
    result = _run_github_discovery(github_rest_server, isolated_spreadsheet)
    assert result is not None

    organization = github_rest_server["organization"]
    repositories = _spreadsheet_for_tab(isolated_spreadsheet, "Inventario")
    workflows = _spreadsheet_for_tab(isolated_spreadsheet, "Workflows")
    topology = _spreadsheet_for_tab(isolated_spreadsheet, "Topology")
    policies = _spreadsheet_for_tab(isolated_spreadsheet, "Policies")

    repository = next(
        row
        for row in repositories.get_all_rows()
        if row.data["name"] == _REPOSITORY
    )
    assert repository.data["project"] == organization
    assert repository.data["stack"] == "Python"
    assert repository.data["last_commit"] is not None

    workflow = next(
        row
        for row in workflows.get_all_rows()
        if row.data["file_path"] == ".github/workflows/ci.yml"
    )
    assert workflow.data["platform"] == "github_actions"
    assert workflow.data["project"] == organization
    assert workflow.data["repository"] == _REPOSITORY

    team = next(
        row
        for row in topology.get_all_rows()
        if row.data["team_slug"] == "platform-engineering"
    )
    assert team.data["member_count"] == "4"
    assert team.data["target_repo_or_project"] == f"{organization}/{_REPOSITORY}"
    assert team.data["normalized_role"] == "Write"

    policy_rows = policies.get_all_rows()
    repository_policy = next(
        row
        for row in policy_rows
        if row.data["repository"] == _REPOSITORY
        and row.data["normalized_rule_type"] == "RequirePullRequest"
    )
    assert repository_policy.data["policy_scope"] == (
        f"repo:{organization}/{_REPOSITORY}"
    )
    assert "required_approving_review_count: 2" in repository_policy.data[
        "rule_parameters"
    ]
    repository_raw = json.loads(repository_policy.data["origin_raw_policy"])
    assert repository_raw["source_type"] == "Repository"
    assert repository_raw["id"] == 301
    assert repository_raw["name"] == "payments-main-guard"
    assert repository_raw["rules"][0]["type"] == "pull_request"

    organization_policy = next(
        row
        for row in policy_rows
        if row.data["policy_scope"] == f"project:{organization}"
        and row.data["normalized_rule_type"] == "BlockForcePush"
    )
    assert organization_policy.data["project"] == organization
    assert organization_policy.data["repository"] == ""
    organization_raw = json.loads(organization_policy.data["origin_raw_policy"])
    assert organization_raw["source_type"] == "Organization"
    assert organization_raw["id"] == 401
    assert organization_raw["name"] == "organization-no-force-push"
    assert organization_raw["rules"][0]["type"] == "non_fast_forward"

    repository_setting = next(
        row
        for row in policy_rows
        if row.data["normalized_rule_type"] == "RepositorySetting"
    )
    assert repository_setting.data["policy_scope"] == f"project:{organization}"
    assert repository_setting.data["project"] == organization
    assert repository_setting.data["repository"] == ""
    assert "setting: default_repository_permission; value: read" in (
        repository_setting.data["rule_parameters"]
    )
    setting_raw = json.loads(repository_setting.data["origin_raw_policy"])
    assert setting_raw["source_type"] == "OrganizationSetting"
    assert setting_raw["default_repository_permission"] == "read"

    assert github_rest_server["request_paths"]
    assert all(
        path == f"/orgs/{organization}"
        or path.startswith(f"/orgs/{organization}/")
        or path.startswith(f"/repos/{organization}/")
        for path in github_rest_server["request_paths"]
    )
    assert not any(
        "/enterprises/" in path for path in github_rest_server["request_paths"]
    )
    assert not any(
        path.endswith("/members") for path in github_rest_server["request_paths"]
    )


@pytest.mark.acceptance
def test_given_existing_migration_history_when_rescraping_github_then_preserves_history(
    github_rest_server: dict[str, Any],
    isolated_spreadsheet: Spreadsheet,
) -> None:
    """Verify rediscovery preserves lifecycle timestamps and does not duplicate rows."""
    assert _run_github_discovery(github_rest_server, isolated_spreadsheet) is not None
    repositories = _spreadsheet_for_tab(isolated_spreadsheet, "Inventario")
    inventory = Inventory(spreadsheet=repositories)
    existing = next(
        record
        for record in inventory.get_all_repositories()
        if record.name == _REPOSITORY and record.project == _ORGANIZATION
    )
    inventory.update_progress(
        existing.name,
        MigrationStatus.MIGRATED,
        project=existing.project,
    )
    before = next(
        row
        for row in repositories.get_all_rows()
        if row.data["name"] == _REPOSITORY
    )
    history = before.values[4:8]
    tab_counts = {
        tab: len(_spreadsheet_for_tab(isolated_spreadsheet, tab).get_all_rows())
        for tab in ("Inventario", "Workflows", "Topology", "Policies")
    }

    assert _run_github_discovery(github_rest_server, isolated_spreadsheet) is not None

    after = next(
        row
        for row in repositories.get_all_rows()
        if row.data["name"] == _REPOSITORY
    )
    assert after.values[4:8] == history
    assert after.data["migration_status"] == MigrationStatus.MIGRATED
    assert {
        tab: len(_spreadsheet_for_tab(isolated_spreadsheet, tab).get_all_rows())
        for tab in tab_counts
    } == tab_counts


@pytest.mark.acceptance
def test_given_insufficient_github_access_when_running_cli_then_reports_denial_without_token(
    github_rest_server: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify API permission failures are surfaced without exposing credentials."""
    token = github_rest_server["restricted_token"]
    exit_code = main(
        [
            "scrape",
            "github",
            "--organization",
            github_rest_server["organization"],
            "--token",
            token,
            "--api-url",
            github_rest_server["api_url"],
            "--spreadsheet-id",
            "unused-spreadsheet",
            "--credentials-path",
            "unused-credentials.json",
        ]
    )
    captured = capsys.readouterr()

    assert exit_code == 1
    assert any(
        phrase in (captured.out + captured.err).lower()
        for phrase in ("access", "permission", "authentication")
    )
    assert token not in captured.out
    assert token not in captured.err


@pytest.mark.acceptance
def test_given_github_cli_without_organization_when_parsing_then_requires_explicit_org(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify GitHub discovery cannot silently select an organization."""
    with pytest.raises(SystemExit) as exc_info:
        build_parser().parse_args(
            ["scrape", "github", "--token", _VALID_TOKEN, "--api-url", "http://local"]
        )

    assert exc_info.value.code == 2
    assert "--organization" in capsys.readouterr().err
