"""Pytest configuration and shared fixtures."""

from __future__ import annotations

import logging
import os
import uuid
from collections.abc import Callable, Generator, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from fakes.github_server import GitHubFakeServer, ScenarioConfig
from gh_migration_inventory_manager.google import (
    Credentials,
    Row,
    RowConverter,
    Spreadsheet,
)
from gh_migration_inventory_manager.inventory import (
    InventoryRecord,
    MigrationStatus,
)


def pytest_configure(config: pytest.Config) -> None:
    """Load environment variables from the repository .env file if present."""
    del config
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip("'\"")
        if key:
            os.environ.setdefault(key, value)


@pytest.fixture
def sample_record() -> InventoryRecord:
    """Fixture providing a sample InventoryRecord."""
    return InventoryRecord(
        name="test-org/sample-repo",
        project="sample-project",
        stack="Python",
        last_commit=datetime(2026, 10, 10, tzinfo=UTC),
        gh_migratation=datetime(2026, 10, 1, tzinfo=UTC),
        origin_deactivation=None,
        migration_status=MigrationStatus.ACTIVE_IN_BOTH,
    )


@pytest.fixture
def sample_row(sample_record: InventoryRecord) -> Row:
    """Fixture providing a sample Row derived from sample_record."""
    return RowConverter.from_inventory_record(sample_record, row_index=2)


@pytest.fixture
def mock_sheets_service() -> MagicMock:
    """Fixture providing a mocked Google Sheets API service."""
    return MagicMock()


@pytest.fixture
def mock_spreadsheet(mock_sheets_service: MagicMock) -> Spreadsheet:
    """Fixture providing a Spreadsheet instance using the mocked service."""
    return Spreadsheet(
        id="test-sheet-id",
        credentials=Credentials(credentials_path="dummy-path.json"),
        sheet_name="Inventario",
        service=mock_sheets_service,
    )


@pytest.fixture
def github_fake_factory() -> Generator[Callable[..., GitHubFakeServer], None, None]:
    """Create isolated local GitHub fakes and stop all of them at teardown."""
    servers: list[GitHubFakeServer] = []

    def create_server(
        seed_overrides: Mapping[str, object] | None = None,
        scenario: ScenarioConfig | None = None,
    ) -> GitHubFakeServer:
        server = GitHubFakeServer(seed_overrides, scenario)
        servers.append(server)
        server.start()
        return server

    try:
        yield create_server
    finally:
        failures: list[Exception] = []
        for server in reversed(servers):
            try:
                server.stop()
            except Exception as error:
                failures.append(error)
        if failures:
            raise RuntimeError(
                f"Failed to stop {len(failures)} GitHub fake server(s)"
            ) from failures[0]


_logger = logging.getLogger(__name__)
_DRIVE_SCOPES = ["https://www.googleapis.com/auth/drive"]


def _require_env(name: str) -> str:
    """Return a non-empty environment variable or skip the test."""
    value = os.environ.get(name, "").strip()
    if not value:
        pytest.skip(f"{name} environment variable is not set; skipping live tests.")
    return value


@pytest.fixture(scope="module")
def gcp_credentials_path() -> str:
    """Provide path to a valid GCP service account JSON file or skip."""
    for candidate in (
        "gcp-key.json",
        os.environ.get("GCP_KEY_PATH"),
        os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"),
        "gcp-api-keys.json",
    ):
        if candidate and os.path.exists(candidate):
            return candidate
    pytest.skip("GCP credentials file not found; skipping live Google Sheets tests.")


@pytest.fixture(scope="module")
def _drive_service(gcp_credentials_path: str) -> Any:
    """Build a Google Drive v3 client for provisioning isolated spreadsheets."""
    loader: Any = service_account.Credentials.from_service_account_file
    creds = loader(gcp_credentials_path, scopes=_DRIVE_SCOPES)
    return build("drive", "v3", credentials=creds, cache_discovery=False)


@pytest.fixture
def isolated_spreadsheet(
    gcp_credentials_path: str,
    _drive_service: Any,
    request: pytest.FixtureRequest,
) -> Generator[Spreadsheet, None, None]:
    """Provision a clean, isolated spreadsheet cloned from the official template.

    Clones ``ACCEPTANCE_TEMPLATE_SPREADSHEET_ID`` into
    ``ACCEPTANCE_SHARED_DRIVE_ID`` before each test and moves the temporary
    spreadsheet to trash during teardown.
    """
    template_id = _require_env("ACCEPTANCE_TEMPLATE_SPREADSHEET_ID")
    shared_drive_id = _require_env("ACCEPTANCE_SHARED_DRIVE_ID")
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    copy_name = f"test-{request.node.name[:40]}-{timestamp}-{uuid.uuid4().hex[:8]}"

    copied = (
        _drive_service.files()
        .copy(
            fileId=template_id,
            body={"name": copy_name, "parents": [shared_drive_id]},
            supportsAllDrives=True,
        )
        .execute()
    )
    copied_id = str(copied["id"])
    _logger.info("Created isolated test spreadsheet %s (%s)", copy_name, copied_id)

    try:
        yield Spreadsheet(
            id=copied_id,
            credentials=Credentials(credentials_path=gcp_credentials_path),
            sheet_name="Inventario",
        )
    finally:
        try:
            _drive_service.files().delete(
                fileId=copied_id,
                supportsAllDrives=True,
            ).execute()
            _logger.info("Deleted isolated test spreadsheet %s", copied_id)
        except HttpError as err:
            status = getattr(getattr(err, "resp", None), "status", None)
            if status in (403, 404):
                try:
                    _drive_service.files().update(
                        fileId=copied_id,
                        body={"trashed": True},
                        supportsAllDrives=True,
                    ).execute()
                    _logger.warning(
                        "Permanent delete denied (HTTP %s; Manager role required); trashed isolated test spreadsheet %s",
                        status,
                        copied_id,
                    )
                except Exception as trash_err:
                    _logger.warning(
                        "Failed to trash isolated test spreadsheet %s: %s",
                        copied_id,
                        trash_err,
                    )
            else:
                _logger.warning(
                    "Failed to delete isolated test spreadsheet %s: %s",
                    copied_id,
                    err,
                )
        except Exception as err:
            _logger.warning(
                "Failed to delete isolated test spreadsheet %s: %s",
                copied_id,
                err,
            )
