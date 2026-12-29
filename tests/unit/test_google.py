from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest
from googleapiclient.errors import HttpError

from gh_migration_inventory_manager.google import (
    Credentials,
    Row,
    RowConverter,
    Spreadsheet,
    SpreadsheetAccessError,
    SpreadsheetError,
    SpreadsheetNotFoundError,
    Spreadshseet,
)
from gh_migration_inventory_manager.inventory import (
    InventoryRecord,
    MigrationStatus,
)


def test_given_valid_row_data_when_adding_new_row_then_appends_to_sheet_and_returns_row(
    mock_spreadsheet: Spreadsheet, mock_sheets_service: MagicMock
) -> None:
    """Test adding a new row asserts every returned attribute."""
    mock_append = (
        mock_sheets_service.spreadsheets.return_value.values.return_value.append
    )
    mock_append.return_value.execute.return_value = {
        "updates": {"updatedRange": "Inventario!A10:H10"}
    }

    record = InventoryRecord(
        name="backend-service",
        project="core-platform",
        stack="Go",
        last_commit=datetime(2026, 10, 15, tzinfo=UTC),
        gh_migratation=datetime(2026, 10, 1, tzinfo=UTC),
        origin_deactivation=None,
        migration_status=MigrationStatus.ACTIVE_IN_BOTH,
    )
    row = RowConverter.from_inventory_record(record)

    added_row = mock_spreadsheet.add(row)

    assert added_row.row_index == 10
    assert added_row.data["project"] == "core-platform"
    assert added_row.data["name"] == "backend-service"
    assert added_row.data["stack"] == "Go"
    assert added_row.data["migration_status"] == MigrationStatus.ACTIVE_IN_BOTH
    assert added_row.data["migration_month"] == "Outubro/2026"
    assert added_row.values[0] == "core-platform"
    assert added_row.values[1] == "backend-service"
    assert added_row.values[2] == "Go"
    assert added_row.values[6] == "Migrando (Ativos em Ambas)"
    assert added_row.values[7] == "Outubro/2026"

    mock_append.assert_called_once()


def test_given_valid_row_with_index_when_updating_row_then_updates_sheet_values(
    mock_spreadsheet: Spreadsheet, mock_sheets_service: MagicMock
) -> None:
    """Test updating an existing row targets correct index and updates attributes."""
    mock_update = (
        mock_sheets_service.spreadsheets.return_value.values.return_value.update
    )
    mock_update.return_value.execute.return_value = {"updatedRange": "Inventario!A5:H5"}

    record = InventoryRecord(
        name="frontend-app",
        project="web-portal",
        stack="TypeScript",
        last_commit=datetime(2026, 10, 12, tzinfo=UTC),
        gh_migratation=datetime(2026, 10, 5, tzinfo=UTC),
        origin_deactivation=datetime(2026, 10, 12, tzinfo=UTC),
        migration_status=MigrationStatus.MIGRATED,
    )
    row = RowConverter.from_inventory_record(record, row_index=5)

    updated = mock_spreadsheet.update_row(row)

    assert updated.row_index == 5
    assert updated.data["project"] == "web-portal"
    assert updated.data["name"] == "frontend-app"
    assert updated.data["stack"] == "TypeScript"
    assert updated.data["migration_status"] == MigrationStatus.MIGRATED
    assert updated.values[0] == "web-portal"
    assert updated.values[1] == "frontend-app"
    assert updated.values[6] == "Migrados (Somente GitHub)"

    mock_update.assert_called_once()


def test_given_unmatched_criteria_when_finding_row_then_returns_empty_row(
    mock_spreadsheet: Spreadsheet, mock_sheets_service: MagicMock
) -> None:
    """Test querying a non-existent repository returns empty list."""
    mock_get = mock_sheets_service.spreadsheets.return_value.values.return_value.get
    mock_get.return_value.execute.return_value = {
        "values": [
            [
                "portal",
                "existing-repo",
                "Java",
                "10/10/2026",
                "01/10/2026",
                "",
                "Migrando (Ativos em Ambas)",
                "Outubro/2026",
            ]
        ]
    }

    results = mock_spreadsheet.find_by("name", "unknown-repo")
    assert results == []


def test_given_existing_repository_and_project_when_finding_row_then_returns_matching_row(
    mock_spreadsheet: Spreadsheet, mock_sheets_service: MagicMock
) -> None:
    """Test finding a row by column name returns matching populated Row."""
    mock_get = mock_sheets_service.spreadsheets.return_value.values.return_value.get
    mock_get.return_value.execute.return_value = {
        "values": [
            [
                "core-team",
                "api-gateway",
                "Java",
                "10/10/2026",
                "01/10/2026",
                "10/10/2026",
                "Migrados (Somente GitHub)",
                "Outubro/2026",
            ],
            [
                "web-team",
                "frontend-web",
                "React",
                "12/10/2026",
                "05/10/2026",
                "",
                "Migrando (Ativos em Ambas)",
                "Outubro/2026",
            ],
        ]
    }

    results = mock_spreadsheet.find_by("Nome do Repositório", "api-gateway")

    assert len(results) == 1
    row = results[0]
    assert row.row_index == 2  # Row 1 is header
    assert row.data["project"] == "core-team"
    assert row.data["name"] == "api-gateway"
    assert row.data["stack"] == "Java"
    assert row.data["migration_status"] == MigrationStatus.MIGRATED
    assert row.data["migration_month"] == "Outubro/2026"

    # Also verify find by project column
    project_results = mock_spreadsheet.find_by("project", "core-team")
    assert len(project_results) == 1
    assert project_results[0].data["name"] == "api-gateway"


def test_given_row_without_index_when_updating_row_then_raises_value_error(
    mock_spreadsheet: Spreadsheet,
) -> None:
    """Test updating a row with missing row_index raises ValueError."""
    row = Row(data={"name": "test-repo"})
    with pytest.raises(ValueError, match="Cannot update row without a valid row_index"):
        mock_spreadsheet.update_row(row)


def test_given_invalid_column_name_when_finding_row_then_raises_value_error(
    mock_spreadsheet: Spreadsheet,
) -> None:
    """Test querying an invalid column raises ValueError."""
    with pytest.raises(ValueError, match="Unknown column identifier"):
        mock_spreadsheet.find_by("non_existent_column_header", "some_value")


def test_given_row_with_index_when_clearing_row_then_clears_sheet_range(
    mock_spreadsheet: Spreadsheet, mock_sheets_service: MagicMock
) -> None:
    """Test clearing a row executes spreadsheet values clear."""
    mock_clear = mock_sheets_service.spreadsheets.return_value.values.return_value.clear
    mock_clear.return_value.execute.return_value = {}

    mock_spreadsheet.clear_row(10)
    mock_clear.assert_called_once()


def test_given_inventory_record_when_converting_to_and_from_row_then_preserves_all_attributes(
    sample_record: InventoryRecord,
) -> None:
    """Test roundtrip conversion between InventoryRecord and Row via RowConverter."""
    row = RowConverter.from_inventory_record(sample_record, row_index=3)
    assert row.row_index == 3
    assert row.data["name"] == sample_record.name
    assert row.data["project"] == sample_record.project

    restored = RowConverter.to_inventory_record(row)
    assert restored.name == sample_record.name
    assert restored.project == sample_record.project
    assert restored.stack == sample_record.stack
    assert restored.migration_status == sample_record.migration_status
    assert restored.gh_migration == sample_record.gh_migration
    assert restored.last_commit == sample_record.last_commit
    assert restored.origin_deactivation == sample_record.origin_deactivation


def test_given_fully_populated_inventory_record_when_converting_to_row_then_maps_all_fields() -> (
    None
):
    """Test RowConverter.from_inventory_record maps every record field into Row."""
    record = InventoryRecord(
        name="full-repo",
        project="full-project",
        stack="Rust",
        last_commit=datetime(2026, 8, 1, tzinfo=UTC),
        gh_migratation=datetime(2026, 8, 15, tzinfo=UTC),
        origin_deactivation=datetime(2026, 8, 20, tzinfo=UTC),
        migration_status=MigrationStatus.MIGRATED,
    )
    row = RowConverter.from_inventory_record(record, row_index=42)
    assert row.row_index == 42
    assert row.data["project"] == "full-project"
    assert row.data["name"] == "full-repo"
    assert row.data["stack"] == "Rust"
    assert row.data["last_commit"] == datetime(2026, 8, 1, tzinfo=UTC)
    assert row.data["gh_migratation"] == datetime(2026, 8, 15, tzinfo=UTC)
    assert row.data["origin_deactivation"] == datetime(2026, 8, 20, tzinfo=UTC)
    assert row.data["migration_status"] == MigrationStatus.MIGRATED
    assert row.data["migration_month"] == "Agosto/2026"
    assert row.values == []


def test_given_inventory_record_without_row_index_when_converting_to_row_then_defaults_index_to_none() -> (
    None
):
    """Test RowConverter.from_inventory_record defaults row_index to None."""
    record = InventoryRecord(name="repo-no-index")
    row = RowConverter.from_inventory_record(record)
    assert row.row_index is None


def test_given_sheet_row_when_converting_to_inventory_record_then_maps_all_fields() -> (
    None
):
    """Test RowConverter.to_inventory_record correctly builds InventoryRecord."""
    now = datetime(2026, 10, 15, tzinfo=UTC)
    row = Row(
        row_index=1,
        data={
            "project": "sample-project",
            "name": "sample-service",
            "stack": "Go",
            "last_commit": now,
            "gh_migratation": now,
            "origin_deactivation": now,
            "migration_status": MigrationStatus.MIGRATED,
        },
    )
    record = RowConverter.to_inventory_record(row)
    assert record.project == "sample-project"
    assert record.name == "sample-service"
    assert record.stack == "Go"
    assert record.last_commit == now
    assert record.gh_migratation == now
    assert record.origin_deactivation == now
    assert record.migration_status == MigrationStatus.MIGRATED


@pytest.mark.parametrize(
    ("raw_status", "expected_enum"),
    [
        ("Migrados (Somente GitHub)", MigrationStatus.MIGRATED),
        ("Migrando (Ativos em Ambas)", MigrationStatus.ACTIVE_IN_BOTH),
        ("Ignorado", MigrationStatus.SKIPPED),
        ("Aguardando Migração", MigrationStatus.WAITTING),
        ("migrated", MigrationStatus.MIGRATED),
        ("active_in_both", MigrationStatus.ACTIVE_IN_BOTH),
        ("skipped", MigrationStatus.SKIPPED),
        ("waitting", MigrationStatus.WAITTING),
        ("", MigrationStatus.WAITTING),
    ],
)
def test_given_row_with_string_status_when_converting_to_inventory_record_then_parses_status_enum(
    raw_status: str, expected_enum: MigrationStatus
) -> None:
    """Test RowConverter.to_inventory_record converts string status to enum."""
    row = Row(data={"name": "test-repo", "migration_status": raw_status})
    record = RowConverter.to_inventory_record(row)
    assert record.migration_status == expected_enum


@pytest.mark.parametrize(
    ("date_str", "expected_dt"),
    [
        ("15/10/2026", datetime(2026, 10, 15)),
        ("2026-10-15", datetime(2026, 10, 15)),
        ("2026-10-15T08:30:00", datetime(2026, 10, 15, 8, 30, 0)),
    ],
)
def test_given_row_with_string_dates_when_converting_to_inventory_record_then_parses_iso_datetimes(
    date_str: str, expected_dt: datetime
) -> None:
    """Test RowConverter.to_inventory_record parses string date formats."""
    row = Row(
        data={
            "name": "dates-repo",
            "last_commit": date_str,
            "gh_migratation": date_str,
            "origin_deactivation": date_str,
        }
    )
    record = RowConverter.to_inventory_record(row)
    assert record.last_commit == expected_dt
    assert record.gh_migratation == expected_dt
    assert record.origin_deactivation == expected_dt


def test_given_row_with_migration_date_when_converting_to_inventory_record_then_supports_gh_migration_alias() -> (
    None
):
    """Test RowConverter.to_inventory_record resolves gh_migration key alias."""
    dt = datetime(2026, 9, 1, tzinfo=UTC)
    row = Row(data={"name": "alias-repo", "gh_migration": dt})
    record = RowConverter.to_inventory_record(row)
    assert record.gh_migratation == dt
    assert record.gh_migration == dt


def test_given_sparse_row_when_converting_to_inventory_record_then_applies_default_values() -> (
    None
):
    """Test RowConverter.to_inventory_record applies clean defaults when empty."""
    row = Row()
    record = RowConverter.to_inventory_record(row)
    assert record.name == ""
    assert record.stack == ""
    assert record.last_commit is None
    assert record.gh_migratation is None
    assert record.origin_deactivation is None
    assert record.migration_status == MigrationStatus.WAITTING


def test_given_file_path_when_initializing_credentials_then_stores_path_correctly() -> (
    None
):
    """Test Credentials defaults and custom scopes."""
    creds = Credentials(credentials_path="my-key.json")
    assert creds.credentials_path == "my-key.json"
    assert "https://www.googleapis.com/auth/spreadsheets" in creds.scopes


def test_given_invalid_credentials_when_initializing_spreadsheet_then_raises_type_error() -> (
    None
):
    """Test Spreadshseet typo alias and missing credentials error."""
    assert Spreadshseet is Spreadsheet

    with pytest.raises(
        ValueError, match="Either credentials or a service instance must be provided"
    ):
        Spreadsheet(id="test-id")


def test_given_dataclasses_when_inspecting_attributes_then_has_no_business_rules() -> (
    None
):
    """Ensure dataclasses do not contain business rules or conversion methods."""
    assert not hasattr(Row, "to_sheet_row")
    assert not hasattr(Row, "from_sheet_row")
    assert not hasattr(Row, "to_inventory_record")
    assert not hasattr(Row, "from_inventory_record")
    assert not hasattr(Credentials, "get_google_credentials")


@pytest.mark.parametrize(
    ("status_input", "expected_sheet_label"),
    [
        (MigrationStatus.MIGRATED, "Migrados (Somente GitHub)"),
        (MigrationStatus.ACTIVE_IN_BOTH, "Migrando (Ativos em Ambas)"),
        (MigrationStatus.SKIPPED, "Ignorado"),
        (MigrationStatus.WAITTING, "Aguardando Migração"),
        (MigrationStatus.WAITING, "Aguardando Migração"),
        ("somente github", "Migrados (Somente GitHub)"),
        ("migrando", "Migrando (Ativos em Ambas)"),
        ("ignorado", "Ignorado"),
        ("", "Aguardando Migração"),
    ],
)
def test_given_migration_status_when_adding_row_then_formats_localized_sheet_label(
    mock_spreadsheet: Spreadsheet,
    mock_sheets_service: MagicMock,
    status_input: object,
    expected_sheet_label: str,
) -> None:
    """Test converting migration status to sheet label via public add method."""
    mock_append = (
        mock_sheets_service.spreadsheets.return_value.values.return_value.append
    )
    mock_append.return_value.execute.return_value = {
        "updates": {"updatedRange": "Inventario!A10:H10"}
    }
    row = Row(data={"name": "test-repo", "migration_status": status_input})
    added = mock_spreadsheet.add(row)
    assert added.values[6] == expected_sheet_label


def test_given_none_dates_when_adding_row_then_formats_as_empty_sheet_cells(
    mock_spreadsheet: Spreadsheet, mock_sheets_service: MagicMock
) -> None:
    """Test formatting dates and empty values via public add method."""
    mock_append = (
        mock_sheets_service.spreadsheets.return_value.values.return_value.append
    )
    mock_append.return_value.execute.return_value = {
        "updates": {"updatedRange": "Inventario!A10:H10"}
    }
    row = Row(
        data={
            "name": "date-repo",
            "last_commit": datetime(2026, 5, 20, tzinfo=UTC),
            "gh_migration": datetime(2026, 6, 15, tzinfo=UTC),
            "origin_deactivation": None,
        }
    )
    added = mock_spreadsheet.add(row)
    assert added.values[3] == "20/05/2026"
    assert added.values[4] == "15/06/2026"
    assert added.values[5] == ""
    assert added.values[7] == "Junho/2026"


def test_given_explicit_migration_month_when_adding_row_then_preserves_month_value(
    mock_spreadsheet: Spreadsheet, mock_sheets_service: MagicMock
) -> None:
    """Test explicit migration_month is preserved via public add method."""
    mock_append = (
        mock_sheets_service.spreadsheets.return_value.values.return_value.append
    )
    mock_append.return_value.execute.return_value = {
        "updates": {"updatedRange": "Inventario!A10:H10"}
    }
    row = Row(
        data={
            "name": "custom-month-repo",
            "gh_migration": datetime(2026, 6, 15, tzinfo=UTC),
            "migration_month": "Personalizado/2026",
        }
    )
    added = mock_spreadsheet.add(row)
    assert added.values[7] == "Personalizado/2026"


@pytest.mark.parametrize(
    ("date_str", "expected_date"),
    [
        ("20/10/2026", datetime(2026, 10, 20)),
        ("2026-10-20", datetime(2026, 10, 20)),
        ("2026-10-20T14:30:00", datetime(2026, 10, 20, 14, 30, 0)),
        ("", None),
        ("   ", None),
        ("not-a-valid-date", None),
    ],
)
def test_given_iso_date_strings_in_sheet_when_finding_row_then_parses_datetime_objects(
    mock_spreadsheet: Spreadsheet,
    mock_sheets_service: MagicMock,
    date_str: str,
    expected_date: datetime | None,
) -> None:
    """Test date parsing rules via public find_by method."""
    mock_get = mock_sheets_service.spreadsheets.return_value.values.return_value.get
    mock_get.return_value.execute.return_value = {
        "values": [
            ["core", "repo-date", "Python", date_str, "", "", "Aguardando Migração", ""]
        ]
    }
    results = mock_spreadsheet.find_by("name", "repo-date")
    assert len(results) == 1
    assert results[0].data["last_commit"] == expected_date


def test_given_short_sheet_row_when_finding_row_then_pads_missing_columns(
    mock_spreadsheet: Spreadsheet, mock_sheets_service: MagicMock
) -> None:
    """Test padding rows with fewer columns via public find_by method."""
    mock_get = mock_sheets_service.spreadsheets.return_value.values.return_value.get
    mock_get.return_value.execute.return_value = {
        "values": [["my-proj", "short-repo", "Python"]]
    }
    results = mock_spreadsheet.find_by("name", "short-repo")
    assert len(results) == 1
    row = results[0]
    assert row.data["project"] == "my-proj"
    assert row.data["name"] == "short-repo"
    assert row.data["stack"] == "Python"
    assert row.data["last_commit"] is None
    assert row.data["gh_migratation"] is None
    assert row.data["origin_deactivation"] is None
    assert row.data["migration_status"] == MigrationStatus.WAITTING
    assert row.data["migration_month"] == ""


@pytest.mark.parametrize(
    ("sheet_label", "expected_status"),
    [
        ("Migrados (Somente GitHub)", MigrationStatus.MIGRATED),
        ("Migrando (Ativos em Ambas)", MigrationStatus.ACTIVE_IN_BOTH),
        ("Ignorado", MigrationStatus.SKIPPED),
        ("Aguardando Migração", MigrationStatus.WAITTING),
        ("", MigrationStatus.WAITTING),
    ],
)
def test_given_localized_status_label_when_finding_row_then_maps_to_status_enum(
    mock_spreadsheet: Spreadsheet,
    mock_sheets_service: MagicMock,
    sheet_label: str,
    expected_status: MigrationStatus,
) -> None:
    """Test parsing sheet status labels via public find_by method."""
    mock_get = mock_sheets_service.spreadsheets.return_value.values.return_value.get
    mock_get.return_value.execute.return_value = {
        "values": [["core", "status-repo", "Java", "", "", "", sheet_label, ""]]
    }
    results = mock_spreadsheet.find_by("name", "status-repo")
    assert len(results) == 1
    assert results[0].data["migration_status"] == expected_status


def test_given_valid_credentials_path_when_connecting_spreadsheet_then_loads_service_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test Spreadsheet initialization loads credentials via service account."""
    mock_from_file = MagicMock()
    mock_build = MagicMock()
    monkeypatch.setattr(
        "gh_migration_inventory_manager.google.service_account.Credentials.from_service_account_file",
        mock_from_file,
    )
    monkeypatch.setattr("gh_migration_inventory_manager.google.build", mock_build)

    creds = Credentials(
        credentials_path="/fake/creds.json",
        scopes=["https://www.googleapis.com/auth/spreadsheets"],
    )
    sheet = Spreadsheet(id="my-sheet-id", credentials=creds)

    mock_from_file.assert_called_once_with(
        "/fake/creds.json", scopes=["https://www.googleapis.com/auth/spreadsheets"]
    )
    mock_build.assert_called_once_with(
        "sheets", "v4", credentials=mock_from_file.return_value, cache_discovery=False
    )
    assert sheet.id == "my-sheet-id"


def test_given_valid_spreadsheet_id_when_validating_then_succeeds(
    mock_spreadsheet: Spreadsheet, mock_sheets_service: MagicMock
) -> None:
    """Verify validate succeeds when the spreadsheet exists and is accessible."""
    mock_get = mock_sheets_service.spreadsheets.return_value.get
    mock_get.return_value.execute.return_value = {
        "spreadsheetId": mock_spreadsheet.id,
        "properties": {"title": "Inventario Repos"},
    }

    mock_spreadsheet.validate()
    mock_get.assert_called_once_with(
        spreadsheetId=mock_spreadsheet.id, fields="spreadsheetId,properties.title"
    )


def test_given_empty_spreadsheet_id_when_validating_then_raises_value_error(
    mock_sheets_service: MagicMock,
) -> None:
    """Verify validate raises ValueError when spreadsheet ID is empty."""
    sheet = Spreadsheet(id="   ", service=mock_sheets_service)
    with pytest.raises(ValueError, match="Spreadsheet ID cannot be empty"):
        sheet.validate()


def test_given_http_404_when_validating_then_raises_spreadsheet_not_found_error(
    mock_spreadsheet: Spreadsheet, mock_sheets_service: MagicMock
) -> None:
    """Verify validate translates HTTP 404 to SpreadsheetNotFoundError."""
    resp = MagicMock()
    resp.status = 404
    error = HttpError(resp, b"Not Found")
    mock_sheets_service.spreadsheets.return_value.get.return_value.execute.side_effect = error

    with pytest.raises(SpreadsheetNotFoundError, match="Spreadsheet not found"):
        mock_spreadsheet.validate()


def test_given_http_403_when_validating_then_raises_spreadsheet_access_error(
    mock_spreadsheet: Spreadsheet, mock_sheets_service: MagicMock
) -> None:
    """Verify validate translates HTTP 403 to SpreadsheetAccessError."""
    resp = MagicMock()
    resp.status = 403
    error = HttpError(resp, b"Access Denied")
    mock_sheets_service.spreadsheets.return_value.get.return_value.execute.side_effect = error

    with pytest.raises(SpreadsheetAccessError, match="Access denied to spreadsheet"):
        mock_spreadsheet.validate()


def test_given_generic_http_error_when_validating_then_raises_spreadsheet_error(
    mock_spreadsheet: Spreadsheet, mock_sheets_service: MagicMock
) -> None:
    """Verify validate translates other HTTP errors to SpreadsheetError."""
    resp = MagicMock()
    resp.status = 500
    error = HttpError(resp, b"Internal Server Error")
    mock_sheets_service.spreadsheets.return_value.get.return_value.execute.side_effect = error

    with pytest.raises(SpreadsheetError, match="Error accessing spreadsheet"):
        mock_spreadsheet.validate()


def test_given_none_spreadsheet_id_when_validating_then_raises_value_error(
    mock_sheets_service: MagicMock,
) -> None:
    """Verify validate raises ValueError when spreadsheet ID is None."""
    sheet = Spreadsheet(id=None, service=mock_sheets_service)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="Spreadsheet ID cannot be empty"):
        sheet.validate()


def test_given_empty_string_spreadsheet_id_when_validating_then_raises_value_error(
    mock_sheets_service: MagicMock,
) -> None:
    """Verify validate raises ValueError when spreadsheet ID is an empty string."""
    sheet = Spreadsheet(id="", service=mock_sheets_service)
    with pytest.raises(ValueError, match="Spreadsheet ID cannot be empty"):
        sheet.validate()


def test_given_http_401_unauthorized_when_validating_then_raises_spreadsheet_access_error(
    mock_spreadsheet: Spreadsheet, mock_sheets_service: MagicMock
) -> None:
    """Verify validate translates HTTP 401 to SpreadsheetAccessError."""
    resp = MagicMock()
    resp.status = 401
    error = HttpError(resp, b"Unauthorized")
    mock_sheets_service.spreadsheets.return_value.get.return_value.execute.side_effect = error

    with pytest.raises(SpreadsheetAccessError, match="Access denied to spreadsheet"):
        mock_spreadsheet.validate()


def test_given_http_429_transient_error_when_executing_request_then_retries_with_backoff_and_succeeds(
    mock_spreadsheet: Spreadsheet,
) -> None:
    """Verify _execute retries transient HTTP 429 rate limit errors with backoff."""
    mock_req = MagicMock()
    resp_429 = MagicMock()
    resp_429.status = 429
    err_429 = HttpError(resp_429, b"Rate limit exceeded")

    mock_req.execute.side_effect = [err_429, {"success": True}]

    result = mock_spreadsheet._execute(mock_req, num_retries=2, backoff_base=0.001)

    assert result == {"success": True}
    assert mock_req.execute.call_count == 2


def test_given_persistent_http_429_when_executing_request_then_exhausts_retries_and_raises(
    mock_spreadsheet: Spreadsheet,
) -> None:
    """Verify _execute exhausts all retry attempts on persistent 429 and raises HttpError."""
    mock_req = MagicMock()
    resp_429 = MagicMock()
    resp_429.status = 429
    err_429 = HttpError(resp_429, b"Rate limit exceeded")

    mock_req.execute.side_effect = err_429

    with pytest.raises(HttpError):
        mock_spreadsheet._execute(mock_req, num_retries=2, backoff_base=0.001)

    assert mock_req.execute.call_count == 3


# ============================================================================
# In-Memory Read Cache Tests
# ============================================================================


def test_given_default_use_cache_false_when_reading_repeatedly_then_queries_api_each_time(
    mock_sheets_service: MagicMock,
) -> None:
    """Default use_cache=False preserves live-read behavior on every call."""
    mock_get = mock_sheets_service.spreadsheets.return_value.values.return_value.get
    mock_get.return_value.execute.return_value = {
        "values": [
            ["core", "repo-a", "Python", "", "", "", "Aguardando Migração", ""],
        ]
    }
    sheet = Spreadsheet(id="sheet-1", service=mock_sheets_service)
    assert sheet.use_cache is False

    sheet.get_all_rows()
    sheet.find_by("name", "repo-a")
    sheet.get_all_rows()

    assert mock_get.call_count == 3


def test_given_use_cache_true_when_reading_repeatedly_then_serves_from_cache_and_logs_debug(
    mock_sheets_service: MagicMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """First read populates cache; subsequent reads hit cache, log DEBUG, and isolate mutations."""
    import logging

    mock_get = mock_sheets_service.spreadsheets.return_value.values.return_value.get
    mock_get.return_value.execute.return_value = {
        "values": [
            ["core", "repo-a", "Python", "", "", "", "Aguardando Migração", ""],
            ["core", "repo-b", "Go", "", "", "", "Migrados (Somente GitHub)", ""],
        ]
    }
    sheet = Spreadsheet(id="sheet-1", service=mock_sheets_service, use_cache=True)

    with caplog.at_level(logging.DEBUG, logger="gh_migration_inventory_manager.google"):
        rows1 = sheet.get_all_rows()
        found = sheet.find_by("name", "repo-b")
        rows2 = sheet.get_all_rows()

    assert mock_get.call_count == 1
    assert len(rows1) == 2
    assert len(found) == 1
    assert found[0].row_index == 3
    assert found[0].data["stack"] == "Go"
    assert len(rows2) == 2

    # Mutating returned Row must not corrupt cached state
    rows1[0].data["name"] = "mutated"
    rows1[0].values[1] = "mutated"
    fresh = sheet.find_by("name", "repo-a")
    assert len(fresh) == 1
    assert fresh[0].data["name"] == "repo-a"

    debug_messages = [r.message for r in caplog.records if r.levelno == logging.DEBUG]
    assert any("Cache miss for sheet 'Inventario'" in m for m in debug_messages)
    assert any("Cache hit for sheet 'Inventario'" in m for m in debug_messages)


def test_given_warm_cache_when_adding_updating_and_clearing_rows_then_writes_through_consistently(
    mock_sheets_service: MagicMock,
) -> None:
    """Write-through keeps cache consistent on add, update_row, clear_row, and clear_tab."""
    mock_values = mock_sheets_service.spreadsheets.return_value.values.return_value
    mock_values.get.return_value.execute.return_value = {
        "values": [
            ["core", "repo-a", "Python", "", "", "", "Aguardando Migração", ""],
        ]
    }
    mock_values.append.return_value.execute.return_value = {
        "updates": {"updatedRange": "Inventario!A3:H3"}
    }
    mock_values.update.return_value.execute.return_value = {}
    mock_values.clear.return_value.execute.return_value = {}

    sheet = Spreadsheet(id="sheet-1", service=mock_sheets_service, use_cache=True)
    # Warm cache
    assert len(sheet.get_all_rows()) == 1
    assert mock_values.get.call_count == 1

    # Add row -> write-through with row_index=3
    new_row = RowConverter.from_inventory_record(
        InventoryRecord(name="repo-b", project="core", stack="Rust")
    )
    added = sheet.add(new_row)
    assert added.row_index == 3

    found_b = sheet.find_by("name", "repo-b")
    assert len(found_b) == 1
    assert found_b[0].row_index == 3
    assert found_b[0].data["stack"] == "Rust"
    assert mock_values.get.call_count == 1

    # Update row -> write-through
    updated_row = RowConverter.from_inventory_record(
        InventoryRecord(
            name="repo-b",
            project="core",
            stack="Rust",
            migration_status=MigrationStatus.MIGRATED,
        ),
        row_index=3,
    )
    sheet.update_row(updated_row)
    found_b_after = sheet.find_by("name", "repo-b")
    assert found_b_after[0].data["migration_status"] == MigrationStatus.MIGRATED
    assert mock_values.get.call_count == 1

    # Clear row -> removed from cache
    sheet.clear_row(3)
    assert sheet.find_by("name", "repo-b") == []
    assert len(sheet.get_all_rows()) == 1
    assert mock_values.get.call_count == 1

    # Clear tab -> cache becomes empty {} without needing re-read
    sheet.ensure_sheet("Inventario", headers=[], existing_sheets=["Inventario"])
    sheet.clear_tab()
    assert sheet.get_all_rows() == []
    assert mock_values.get.call_count == 1


def test_given_warm_cache_when_batch_adding_and_batch_updating_then_writes_through_all_rows(
    mock_sheets_service: MagicMock,
) -> None:
    """batch_add and batch_update_rows update cached rows with accurate row indices."""
    mock_values = mock_sheets_service.spreadsheets.return_value.values.return_value
    mock_values.get.return_value.execute.return_value = {"values": []}
    mock_values.append.return_value.execute.return_value = {
        "updates": {"updatedRange": "Inventario!A2:H3"}
    }
    mock_values.batchUpdate.return_value.execute.return_value = {}

    sheet = Spreadsheet(id="sheet-1", service=mock_sheets_service, use_cache=True)
    assert sheet.get_all_rows() == []

    r1 = RowConverter.from_inventory_record(
        InventoryRecord(name="repo-1", project="p1", stack="Go")
    )
    r2 = RowConverter.from_inventory_record(
        InventoryRecord(name="repo-2", project="p1", stack="Java")
    )
    sheet.batch_add([r1, r2])
    assert len(sheet.get_all_rows()) == 2
    assert sheet.find_by("name", "repo-2")[0].row_index == 3
    assert mock_values.get.call_count == 1

    r2_upd = RowConverter.from_inventory_record(
        InventoryRecord(
            name="repo-2",
            project="p1",
            stack="Java",
            migration_status=MigrationStatus.ACTIVE_IN_BOTH,
        ),
        row_index=3,
    )
    sheet.batch_update_rows([r2_upd])
    assert (
        sheet.find_by("name", "repo-2")[0].data["migration_status"]
        == MigrationStatus.ACTIVE_IN_BOTH
    )
    assert mock_values.get.call_count == 1


def test_given_warm_cache_when_add_lacks_updated_range_or_write_fails_then_invalidates_cache(
    mock_sheets_service: MagicMock,
) -> None:
    """Missing updatedRange or API write error invalidates cache so next read fetches live data."""
    mock_values = mock_sheets_service.spreadsheets.return_value.values.return_value
    mock_values.get.return_value.execute.return_value = {
        "values": [
            ["core", "repo-a", "Python", "", "", "", "Aguardando Migração", ""],
        ]
    }
    mock_values.append.return_value.execute.return_value = {"updates": {}}

    sheet = Spreadsheet(id="sheet-1", service=mock_sheets_service, use_cache=True)
    assert len(sheet.get_all_rows()) == 1
    assert mock_values.get.call_count == 1

    # Missing updatedRange -> cache invalidated
    sheet.add(
        RowConverter.from_inventory_record(
            InventoryRecord(name="repo-b", project="core")
        )
    )
    sheet.get_all_rows()
    assert mock_values.get.call_count == 2

    # Write failure -> cache invalidated and exception propagated
    resp_500 = MagicMock()
    resp_500.status = 500
    mock_values.update.return_value.execute.side_effect = HttpError(resp_500, b"boom")
    with pytest.raises(HttpError):
        sheet.update_row(
            RowConverter.from_inventory_record(
                InventoryRecord(name="repo-a", project="core"), row_index=2
            )
        )
    sheet.get_all_rows()
    assert mock_values.get.call_count == 3


def test_given_cold_cache_when_adding_before_reading_then_first_read_still_fetches_full_sheet(
    mock_sheets_service: MagicMock,
) -> None:
    """Writing to a cold cache does not create a partial cache entry."""
    mock_values = mock_sheets_service.spreadsheets.return_value.values.return_value
    mock_values.append.return_value.execute.return_value = {
        "updates": {"updatedRange": "Inventario!A3:H3"}
    }
    mock_values.get.return_value.execute.return_value = {
        "values": [
            ["core", "existing-repo", "Java", "", "", "", "Aguardando Migração", ""],
            ["core", "new-repo", "Go", "", "", "", "Aguardando Migração", ""],
        ]
    }

    sheet = Spreadsheet(id="sheet-1", service=mock_sheets_service, use_cache=True)
    sheet.add(
        RowConverter.from_inventory_record(
            InventoryRecord(name="new-repo", project="core", stack="Go")
        )
    )

    rows = sheet.get_all_rows()
    assert mock_values.get.call_count == 1
    assert [r.data["name"] for r in rows] == ["existing-repo", "new-repo"]


def test_given_warm_cache_when_invalidating_or_switching_sheet_name_then_fetches_lazily_per_tab(
    mock_sheets_service: MagicMock,
) -> None:
    """Caching one tab never causes another uncached tab to return empty; invalidate_cache resets."""
    mock_values = mock_sheets_service.spreadsheets.return_value.values.return_value
    mock_values.get.return_value.execute.side_effect = [
        {
            "values": [
                ["core", "repo-a", "Python", "", "", "", "Aguardando Migração", ""],
            ]
        },
        {
            "values": [
                [
                    "repo:core/repo-a",
                    "refs/heads/main",
                    "RequirePullRequest",
                    "",
                    "",
                    "",
                    "Aguardando Migração",
                    "core",
                    "repo-a",
                ]
            ]
        },
        {
            "values": [
                [
                    "core",
                    "repo-a",
                    "Python",
                    "",
                    "",
                    "",
                    "Migrados (Somente GitHub)",
                    "",
                ],
            ]
        },
    ]

    sheet = Spreadsheet(
        id="sheet-1",
        sheet_name="Inventario",
        service=mock_sheets_service,
        use_cache=True,
    )
    assert len(sheet.get_all_rows()) == 1
    assert mock_values.get.call_count == 1

    # Switch to Policies tab -> cold cache -> fetches live Policies
    sheet.sheet_name = "Policies"
    policy_rows = sheet.get_all_rows()
    assert len(policy_rows) == 1
    assert policy_rows[0].data["policy_scope"] == "repo:core/repo-a"
    assert mock_values.get.call_count == 2

    # Switch back to Inventario -> still warm (0 extra API calls)
    sheet.sheet_name = "Inventario"
    assert len(sheet.get_all_rows()) == 1
    assert mock_values.get.call_count == 2

    # Explicit invalidate_cache -> next read fetches live data
    sheet.invalidate_cache("Inventario")
    refreshed = sheet.get_all_rows()
    assert refreshed[0].data["migration_status"] == MigrationStatus.MIGRATED
    assert mock_values.get.call_count == 3


def test_given_concurrent_threads_when_reading_cached_spreadsheet_then_only_one_api_read_occurs(
    mock_sheets_service: MagicMock,
) -> None:
    """Concurrent reads on a cold cache trigger only a single Google Sheets GET request."""
    from concurrent.futures import ThreadPoolExecutor

    mock_values = mock_sheets_service.spreadsheets.return_value.values.return_value
    mock_values.get.return_value.execute.return_value = {
        "values": [
            ["core", f"repo-{i}", "Python", "", "", "", "Aguardando Migração", ""]
            for i in range(10)
        ]
    }
    sheet = Spreadsheet(id="sheet-1", service=mock_sheets_service, use_cache=True)

    def worker(idx: int) -> str:
        found = sheet.find_by("name", f"repo-{idx}")
        assert len(found) == 1
        return str(found[0].data["name"])

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(worker, range(10)))

    assert results == [f"repo-{i}" for i in range(10)]
    assert mock_values.get.call_count == 1


def test_given_inventory_record_with_default_branch_when_adding_and_finding_then_persists_column_i(
    mock_spreadsheet: Spreadsheet, mock_sheets_service: MagicMock
) -> None:
    """Verify Inventario writes default_branch to column I and supports find_by lookup."""
    mock_append = (
        mock_sheets_service.spreadsheets.return_value.values.return_value.append
    )
    mock_append.return_value.execute.return_value = {
        "updates": {"updatedRange": "Inventario!A2:I2"}
    }

    record = InventoryRecord(
        name="payments-api",
        project="FIN",
        stack="Python",
        default_branch="main",
    )
    row = RowConverter.from_inventory_record(record)
    added = mock_spreadsheet.add(row)

    assert len(added.values) == 9
    assert added.values[8] == "main"
    assert added.data["default_branch"] == "main"
    assert mock_append.call_args.kwargs["range"] == "Inventario!A:I"

    mock_get = mock_sheets_service.spreadsheets.return_value.values.return_value.get
    mock_get.return_value.execute.return_value = {
        "values": [
            [
                "FIN",
                "payments-api",
                "Python",
                "",
                "",
                "",
                "Aguardando Migração",
                "",
                "main",
            ],
            [
                "FIN",
                "empty-repo",
                "",
                "",
                "",
                "",
                "Aguardando Migração",
                "",
                "",
            ],
        ]
    }

    by_en = mock_spreadsheet.find_by("default_branch", "main")
    by_pt = mock_spreadsheet.find_by("Branch Padrão", "main")
    assert len(by_en) == 1
    assert by_en[0].data["name"] == "payments-api"
    assert by_en[0].data["default_branch"] == "main"
    assert len(by_pt) == 1
    assert by_pt[0].data["name"] == "payments-api"


def test_given_inventory_record_without_default_branch_when_serializing_then_column_i_is_blank(
    mock_spreadsheet: Spreadsheet, mock_sheets_service: MagicMock
) -> None:
    """Verify indeterminate default_branch writes an empty string in column I."""
    mock_append = (
        mock_sheets_service.spreadsheets.return_value.values.return_value.append
    )
    mock_append.return_value.execute.return_value = {
        "updates": {"updatedRange": "Inventario!A2:I2"}
    }

    record = InventoryRecord(name="empty-repo", project="CORE")
    added = mock_spreadsheet.add(RowConverter.from_inventory_record(record))

    assert len(added.values) == 9
    assert added.values[8] == ""


def test_given_legacy_8_column_inventario_rows_when_reading_then_default_branch_is_blank(
    mock_spreadsheet: Spreadsheet, mock_sheets_service: MagicMock
) -> None:
    """Verify legacy 8-column Inventario rows deserialize with default_branch=''."""
    mock_get = mock_sheets_service.spreadsheets.return_value.values.return_value.get
    mock_get.return_value.execute.return_value = {
        "values": [
            [
                "core",
                "legacy-repo",
                "Java",
                "10/10/2026",
                "",
                "",
                "Aguardando Migração",
                "",
            ]
        ]
    }

    rows = mock_spreadsheet.get_all_rows()
    assert len(rows) == 1
    record = RowConverter.to_inventory_record(rows[0])
    assert record.name == "legacy-repo"
    assert record.default_branch == ""


def test_given_legacy_8_column_inventario_headers_when_ensuring_sheet_then_upgrades_to_9_columns(
    mock_spreadsheet: Spreadsheet, mock_sheets_service: MagicMock
) -> None:
    """Verify ensure_sheet upgrades an 8-column Inventario header row to include Branch Padrão."""
    from gh_migration_inventory_manager.google import INVENTORY_HEADERS

    mock_sheets_service.spreadsheets.return_value.get.return_value.execute.return_value = {
        "sheets": [{"properties": {"title": "Inventario"}}]
    }
    mock_values = mock_sheets_service.spreadsheets.return_value.values.return_value
    mock_values.get.return_value.execute.return_value = {
        "values": [INVENTORY_HEADERS[:8]]
    }
    mock_values.update.return_value.execute.return_value = {}

    mock_spreadsheet.ensure_sheet("Inventario")

    mock_values.update.assert_called_once()
    call_kwargs = mock_values.update.call_args.kwargs
    assert call_kwargs["range"] == "Inventario!A1:I1"
    assert call_kwargs["body"] == {"values": [INVENTORY_HEADERS]}
    assert INVENTORY_HEADERS[8] == "Branch Padrão"
