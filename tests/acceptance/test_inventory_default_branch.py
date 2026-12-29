"""Acceptance tests verifying default branch visibility in the Inventario tab (#236)."""

from __future__ import annotations

import io
import json
import threading
import uuid
from collections.abc import Generator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest

from gh_migration_inventory_manager import (
    Inventory,
    InventoryRecord,
    MigrationStatus,
    Spreadsheet,
)
from gh_migration_inventory_manager.cli import build_parser, run_cli


@pytest.fixture
def local_bitbucket_cloud_api() -> Generator[str, None, None]:
    """Start an ephemeral local HTTP server serving Bitbucket Cloud REST 2.0 payloads."""
    workspace = "acceptance-ws"
    populated_repo: dict[str, Any] = {
        "slug": "payments-api",
        "name": "payments-api",
        "project": {"key": "FIN", "name": "Finance"},
        "mainbranch": {"name": "main", "type": "branch"},
        "links": {
            "clone": [
                {
                    "name": "https",
                    "href": "https://bitbucket.org/acceptance-ws/payments-api.git",
                }
            ]
        },
    }
    empty_repo: dict[str, Any] = {
        "slug": "empty-sandbox",
        "name": "empty-sandbox",
        "project": {"key": "FIN", "name": "Finance"},
        "mainbranch": None,
        "links": {
            "clone": [
                {
                    "name": "https",
                    "href": "https://bitbucket.org/acceptance-ws/empty-sandbox.git",
                }
            ]
        },
    }

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            del format, args

        def _send_json(self, payload: dict[str, Any], status: int = 200) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0].rstrip("/")
            if path == f"/repositories/{workspace}":
                self._send_json({"values": [populated_repo, empty_repo]})
                return
            if path == f"/repositories/{workspace}/payments-api":
                self._send_json(populated_repo)
                return
            if path == f"/repositories/{workspace}/empty-sandbox":
                self._send_json(empty_repo)
                return
            if path.endswith("/commits") or "/src/" in path:
                self._send_json({"values": []})
                return
            self._send_json({"error": {"message": "not found"}}, status=404)

    server = HTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.mark.acceptance
def test_given_acceptance_template_when_inspecting_inventario_headers_then_includes_default_branch_column(
    isolated_spreadsheet: Spreadsheet,
) -> None:
    """Verify the acceptance template spreadsheet includes 'Branch Padrão' in column I1."""
    service = isolated_spreadsheet._service
    res = (
        service.spreadsheets()
        .values()
        .get(spreadsheetId=isolated_spreadsheet.id, range="Inventario!A1:I1")
        .execute()
    )
    headers = res.get("values", [[]])[0]
    assert len(headers) == 9
    assert headers[8] == "Branch Padrão"


@pytest.mark.acceptance
def test_given_bitbucket_cloud_repos_with_and_without_default_branch_when_scraping_via_cli_then_persists_branch_and_blank_cell(
    isolated_spreadsheet: Spreadsheet,
    gcp_credentials_path: str,
    local_bitbucket_cloud_api: str,
) -> None:
    """Verify Mode 1 CLI scrapes default branch and leaves indeterminate repos blank."""
    parser = build_parser()
    args = parser.parse_args(
        [
            "scrape",
            "bitbucket-cloud",
            "--workspace",
            "acceptance-ws",
            "--base-url",
            local_bitbucket_cloud_api,
            "--token",
            "acceptance-test-token",
            "--spreadsheet-id",
            isolated_spreadsheet.id,
            "--credentials-path",
            gcp_credentials_path,
        ]
    )
    out_buf = io.StringIO()
    err_buf = io.StringIO()

    synced_count = run_cli(args, out_stream=out_buf, err_stream=err_buf)

    assert err_buf.getvalue() == ""
    assert synced_count == 2

    inventory = Inventory(spreadsheet=isolated_spreadsheet)
    records = {r.name: r for r in inventory.get_all_repositories()}
    assert records["payments-api"].default_branch == "main"
    assert records["empty-sandbox"].default_branch == ""

    rows = {r.data["name"]: r for r in isolated_spreadsheet.get_all_rows()}
    assert rows["payments-api"].data["default_branch"] == "main"
    assert rows["empty-sandbox"].data["default_branch"] == ""


@pytest.mark.acceptance
def test_given_repository_records_when_registering_and_syncing_via_inventory_api_then_persists_updates_and_preserves_migration_status(
    isolated_spreadsheet: Spreadsheet,
) -> None:
    """Verify Mode 2 Inventory API persists default_branch, leaves empty blank, and preserves status on sync."""
    inventory = Inventory(spreadsheet=isolated_spreadsheet)
    suffix = uuid.uuid4().hex[:8]
    repo_with_branch = f"billing-service-{suffix}"
    repo_without_branch = f"empty-archive-{suffix}"

    registered = inventory.register_repository(
        repo_with_branch,
        project="FIN",
        stack="Python",
        default_branch="develop",
    )
    blank = inventory.register_repository(
        repo_without_branch,
        project="FIN",
    )

    assert registered.default_branch == "develop"
    assert blank.default_branch == ""

    migrated = inventory.update_progress(
        repo_with_branch, MigrationStatus.MIGRATED, project="FIN"
    )
    assert migrated.migration_status == MigrationStatus.MIGRATED
    assert migrated.gh_migratation is not None
    assert migrated.origin_deactivation is not None

    inventory.sync_records(
        [
            InventoryRecord(
                name=repo_with_branch,
                project="FIN",
                stack="Python",
                default_branch="main",
            ),
            InventoryRecord(
                name=repo_without_branch,
                project="FIN",
                default_branch="",
            ),
        ]
    )

    reloaded_main = inventory.get_repository(repo_with_branch, project="FIN")
    reloaded_blank = inventory.get_repository(repo_without_branch, project="FIN")
    assert reloaded_main is not None
    assert reloaded_main.default_branch == "main"
    assert reloaded_main.migration_status == MigrationStatus.MIGRATED
    assert reloaded_main.gh_migratation is not None
    assert reloaded_main.origin_deactivation is not None

    assert reloaded_blank is not None
    assert reloaded_blank.default_branch == ""
