"""Shared pytest fixtures for requirement-driven acceptance tests."""

from __future__ import annotations

import logging
import os
import uuid
from collections.abc import Generator
from typing import Any

import pytest
from google.oauth2 import service_account
from googleapiclient.discovery import build

from gh_migration_inventory_manager.google import Credentials, Spreadsheet

logger = logging.getLogger(__name__)

_DRIVE_SCOPES = ["https://www.googleapis.com/auth/drive"]


def _require_env(name: str) -> str:
    """Return a non-empty environment variable or skip the test."""
    value = os.environ.get(name, "").strip()
    if not value:
        pytest.skip(
            f"{name} environment variable is not set; skipping acceptance tests."
        )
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
    pytest.skip("GCP credentials file not found; skipping acceptance tests.")


@pytest.fixture(scope="module")
def _drive_service(gcp_credentials_path: str) -> Any:
    """Build a Google Drive v3 client for provisioning isolated spreadsheets."""
    loader: Any = service_account.Credentials.from_service_account_file
    creds = loader(
        gcp_credentials_path,
        scopes=_DRIVE_SCOPES,
    )
    return build("drive", "v3", credentials=creds, cache_discovery=False)


@pytest.fixture
def isolated_spreadsheet(
    gcp_credentials_path: str,
    _drive_service: Any,
    request: pytest.FixtureRequest,
) -> Generator[Spreadsheet, None, None]:
    """Provision a clean, isolated spreadsheet cloned from the official acceptance template.

    Clones ``acceptance-test-template`` into the configured Shared Drive before
    the test runs and moves the temporary spreadsheet to trash during teardown.
    """
    template_id = _require_env("ACCEPTANCE_TEMPLATE_SPREADSHEET_ID")
    shared_drive_id = _require_env("ACCEPTANCE_SHARED_DRIVE_ID")
    copy_name = f"acceptance-{request.node.name[:40]}-{uuid.uuid4().hex[:8]}"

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
    logger.info("Created isolated acceptance spreadsheet %s (%s)", copy_name, copied_id)

    try:
        yield Spreadsheet(
            id=copied_id,
            credentials=Credentials(credentials_path=gcp_credentials_path),
            sheet_name="Inventario",
        )
    finally:
        try:
            _drive_service.files().update(
                fileId=copied_id,
                body={"trashed": True},
                supportsAllDrives=True,
            ).execute()
            logger.info("Trashed isolated acceptance spreadsheet %s", copied_id)
        except Exception as err:
            logger.warning(
                "Failed to trash isolated acceptance spreadsheet %s: %s",
                copied_id,
                err,
            )
