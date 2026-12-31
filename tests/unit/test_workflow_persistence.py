from __future__ import annotations

import logging
from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest

from gh_migration_inventory_manager.google import (
    WORKFLOW_HEADERS,
    Credentials,
    Row,
    Spreadsheet,
    WorkflowRowConverter,
)
from gh_migration_inventory_manager.inventory import (
    MigrationStatus,
    PipelineInventory,
    PipelineRecord,
)


@pytest.fixture
def sample_pipeline_record() -> PipelineRecord:
    return PipelineRecord(
        workflow_id="deployments/prod-deploy",
        platform="jenkins",
        pipeline_type="declarative",
        repository_association="org/prod-deploy-scripts",
        repository_url="https://github.com/org/prod-deploy-scripts.git",
        file_path="Jenkinsfile",
        shared_components="pipeline-lib",
        execution_environment="docker, linux",
        branch="main",
        last_build=datetime(2026, 10, 27, 10, 0, 0, tzinfo=UTC),
        last_status="SUCCESS",
        migration_status=MigrationStatus.ACTIVE_IN_BOTH,
        project="org",
        repository="prod-deploy-scripts",
    )


@pytest.fixture
def mock_workflow_spreadsheet(mock_sheets_service: MagicMock) -> Spreadsheet:
    return Spreadsheet(
        id="workflows-sheet-id",
        credentials=Credentials(credentials_path="dummy-path.json"),
        sheet_name="Workflows",
        service=mock_sheets_service,
    )


class TestWorkflowRowConverter:
    def test_given_pipeline_record_when_converting_to_row_then_maps_all_fourteen_columns(
        self,
        sample_pipeline_record: PipelineRecord,
        mock_workflow_spreadsheet: Spreadsheet,
        mock_sheets_service: MagicMock,
    ) -> None:
        row = WorkflowRowConverter.from_pipeline_record(
            sample_pipeline_record, row_index=5
        )

        assert row.row_index == 5
        assert row.data["workflow_id"] == "deployments/prod-deploy"
        assert row.data["platform"] == "jenkins"
        assert row.data["pipeline_type"] == "declarative"
        assert row.data["repository_association"] == "org/prod-deploy-scripts"
        assert (
            row.data["repository_url"]
            == "https://github.com/org/prod-deploy-scripts.git"
        )
        assert row.data["file_path"] == "Jenkinsfile"
        assert row.data["shared_components"] == "pipeline-lib"
        assert row.data["execution_environment"] == "docker, linux"
        assert row.data["branch"] == "main"
        assert row.data["last_status"] == "SUCCESS"
        assert row.data["migration_status"] == MigrationStatus.ACTIVE_IN_BOTH
        assert row.data["project"] == "org"
        assert row.data["repository"] == "prod-deploy-scripts"

        mock_append = (
            mock_sheets_service.spreadsheets.return_value.values.return_value.append
        )
        mock_append.return_value.execute.return_value = {
            "updates": {"updatedRange": "Workflows!A5:N5"}
        }

        added_row = mock_workflow_spreadsheet.add(row)
        assert len(added_row.values) == 14
        assert added_row.values[0] == "deployments/prod-deploy"
        assert added_row.values[1] == "jenkins"
        assert added_row.values[2] == "declarative"
        assert added_row.values[3] == "org/prod-deploy-scripts"
        assert added_row.values[4] == "https://github.com/org/prod-deploy-scripts.git"
        assert added_row.values[5] == "Jenkinsfile"
        assert added_row.values[6] == "pipeline-lib"
        assert added_row.values[7] == "docker, linux"
        assert added_row.values[8] == "main"
        assert "27/10/2026" in added_row.values[9]
        assert added_row.values[10] == "SUCCESS"
        assert added_row.values[11] == "Migrando (Ativos em Ambas)"
        assert added_row.values[12] == "org"
        assert added_row.values[13] == "prod-deploy-scripts"

    def test_given_row_when_converting_to_pipeline_record_then_populates_pipeline_record(
        self,
    ) -> None:
        row = Row(
            data={
                "workflow_id": "services/auth-service",
                "platform": "jenkins",
                "pipeline_type": "multibranch",
                "repository_association": "fintech/auth-service",
                "repository_url": "https://github.com/fintech/auth-service.git",
                "file_path": "Jenkinsfile",
                "shared_components": "common-security-lib",
                "execution_environment": "k8s-agent",
                "branch": "develop",
                "last_build": "2026-10-25T14:30:00",
                "last_status": "FAILURE",
                "migration_status": "Migrados (Somente GitHub)",
                "project": "fintech",
                "repository": "auth-service",
            },
            row_index=3,
        )

        record = WorkflowRowConverter.to_pipeline_record(row)

        assert record.workflow_id == "services/auth-service"
        assert record.platform == "jenkins"
        assert record.pipeline_type == "multibranch"
        assert record.repository_association == "fintech/auth-service"
        assert record.repository_url == "https://github.com/fintech/auth-service.git"
        assert record.file_path == "Jenkinsfile"
        assert record.shared_components == "common-security-lib"
        assert record.execution_environment == "k8s-agent"
        assert record.branch == "develop"
        assert record.last_status == "FAILURE"
        assert record.migration_status == MigrationStatus.MIGRATED
        assert record.last_build == datetime(2026, 10, 25, 14, 30, 0)
        assert record.project == "fintech"
        assert record.repository == "auth-service"

    def test_given_none_pipeline_record_when_converting_to_row_then_raises_value_error(
        self,
    ) -> None:
        with pytest.raises(ValueError, match="PipelineRecord cannot be None"):
            WorkflowRowConverter.from_pipeline_record(None)  # type: ignore[arg-type]

    def test_given_none_row_when_converting_to_pipeline_record_then_raises_value_error(
        self,
    ) -> None:
        with pytest.raises(ValueError, match="Row cannot be None"):
            WorkflowRowConverter.to_pipeline_record(None)  # type: ignore[arg-type]

    def test_given_localized_status_label_when_converting_row_then_maps_to_migration_status(
        self,
    ) -> None:
        row_waiting = Row(
            data={"workflow_id": "w1", "migration_status": "Aguardando Migração"}
        )
        assert (
            WorkflowRowConverter.to_pipeline_record(row_waiting).migration_status
            == MigrationStatus.WAITTING
        )

        row_migrated = Row(
            data={"workflow_id": "w2", "migration_status": "Migrados (Somente GitHub)"}
        )
        assert (
            WorkflowRowConverter.to_pipeline_record(row_migrated).migration_status
            == MigrationStatus.MIGRATED
        )

        row_both = Row(
            data={"workflow_id": "w3", "migration_status": "Migrando (Ativos em Ambas)"}
        )
        assert (
            WorkflowRowConverter.to_pipeline_record(row_both).migration_status
            == MigrationStatus.ACTIVE_IN_BOTH
        )

        row_skipped = Row(data={"workflow_id": "w4", "migration_status": "Ignorado"})
        assert (
            WorkflowRowConverter.to_pipeline_record(row_skipped).migration_status
            == MigrationStatus.SKIPPED
        )


class TestPipelineInventory:
    def test_given_unregistered_pipeline_when_registering_then_creates_new_row_in_sheet(
        self,
        sample_pipeline_record: PipelineRecord,
    ) -> None:
        mock_sheet = MagicMock(spec=Spreadsheet)
        mock_sheet.find_by.return_value = []
        mock_sheet.add.return_value = Row(
            data={"workflow_id": sample_pipeline_record.workflow_id},
            values=["deployments/prod-deploy"] + [""] * 9,
            row_index=12,
        )

        inv = PipelineInventory(spreadsheet=mock_sheet)
        result = inv.register_record(sample_pipeline_record)

        mock_sheet.find_by.assert_called_once_with(
            "workflow_id", sample_pipeline_record.workflow_id
        )
        mock_sheet.add.assert_called_once()
        assert result.workflow_id == sample_pipeline_record.workflow_id

    def test_given_existing_pipeline_when_registering_then_preserves_migration_status(
        self,
        sample_pipeline_record: PipelineRecord,
    ) -> None:
        mock_sheet = MagicMock(spec=Spreadsheet)
        existing_row = Row(
            data={
                "workflow_id": sample_pipeline_record.workflow_id,
                "migration_status": "Migrados (Somente GitHub)",
            },
            values=[sample_pipeline_record.workflow_id]
            + [""] * 8
            + ["Migrados (Somente GitHub)"],
            row_index=4,
        )
        mock_sheet.find_by.return_value = [existing_row]
        mock_sheet.update_row.return_value = existing_row

        inv = PipelineInventory(spreadsheet=mock_sheet)
        sample_pipeline_record.migration_status = MigrationStatus.WAITTING
        result = inv.register_record(sample_pipeline_record)

        mock_sheet.update_row.assert_called_once()
        assert result.migration_status == MigrationStatus.MIGRATED

    def test_given_valid_pipeline_when_updating_progress_then_updates_row_in_sheet(
        self,
    ) -> None:
        mock_sheet = MagicMock(spec=Spreadsheet)
        existing_row = Row(
            data={"workflow_id": "job-100", "migration_status": "Aguardando Migração"},
            values=["job-100"] + [""] * 8 + ["Aguardando Migração"],
            row_index=7,
        )
        mock_sheet.find_by.return_value = [existing_row]
        updated_row = Row(
            data={
                "workflow_id": "job-100",
                "migration_status": "Migrados (Somente GitHub)",
            },
            values=["job-100"] + [""] * 8 + ["Migrados (Somente GitHub)"],
            row_index=7,
        )
        mock_sheet.update_row.return_value = updated_row

        inv = PipelineInventory(spreadsheet=mock_sheet)
        result = inv.update_progress("job-100", MigrationStatus.MIGRATED)

        assert result.migration_status == MigrationStatus.MIGRATED
        mock_sheet.update_row.assert_called_once()

    def test_given_existing_workflow_id_when_getting_pipeline_then_returns_record(
        self,
    ) -> None:
        mock_sheet = MagicMock(spec=Spreadsheet)
        row = Row(
            data={"workflow_id": "ci/test", "platform": "jenkins"},
            values=["ci/test", "jenkins"] + [""] * 8,
            row_index=2,
        )
        mock_sheet.find_by.return_value = [row]

        inv = PipelineInventory(spreadsheet=mock_sheet)
        result = inv.get_pipeline("ci/test")

        assert result is not None
        assert result.workflow_id == "ci/test"
        assert result.platform == "jenkins"

    def test_given_non_existing_workflow_id_when_getting_pipeline_then_returns_none(
        self,
    ) -> None:
        mock_sheet = MagicMock(spec=Spreadsheet)
        mock_sheet.find_by.return_value = []

        inv = PipelineInventory(spreadsheet=mock_sheet)
        result = inv.get_pipeline("non-existent-job")

        assert result is None

    def test_given_pipeline_records_when_syncing_records_then_registers_all_records(
        self,
        sample_pipeline_record: PipelineRecord,
    ) -> None:
        mock_sheet = MagicMock(spec=Spreadsheet)
        mock_sheet.get_all_rows.return_value = []
        mock_sheet.batch_add.return_value = []

        inv = PipelineInventory(spreadsheet=mock_sheet)
        results = inv.sync_records([sample_pipeline_record])

        assert len(results) == 1
        assert results[0].workflow_id == sample_pipeline_record.workflow_id
        mock_sheet.batch_add.assert_called_once()
        added_rows = mock_sheet.batch_add.call_args.args[0]
        assert len(added_rows) == 1
        assert added_rows[0].data["workflow_id"] == sample_pipeline_record.workflow_id
        assert added_rows[0].data["platform"] == sample_pipeline_record.platform

    def test_given_none_record_when_registering_pipeline_then_raises_value_error(
        self,
    ) -> None:
        mock_sheet = MagicMock(spec=Spreadsheet)
        inv = PipelineInventory(spreadsheet=mock_sheet)
        with pytest.raises(ValueError, match="PipelineRecord cannot be None"):
            inv.register_record(None)  # type: ignore[arg-type]

    def test_given_empty_workflow_id_when_updating_pipeline_progress_then_raises_value_error(
        self,
    ) -> None:
        mock_sheet = MagicMock(spec=Spreadsheet)
        inv = PipelineInventory(spreadsheet=mock_sheet)
        with pytest.raises(ValueError, match="Workflow ID cannot be empty"):
            inv.update_progress("", MigrationStatus.MIGRATED)

    def test_given_pipeline_inventory_when_querying_collections_then_filters_properly(
        self,
    ) -> None:
        mock_sheet = MagicMock(spec=Spreadsheet)
        r1 = Row(
            data={"workflow_id": "w1", "project": "proj-a", "repository": "repo-1"},
            row_index=2,
        )
        r2 = Row(
            data={"workflow_id": "w2", "project": "proj-a", "repository": "repo-2"},
            row_index=3,
        )
        mock_sheet.get_all_rows.return_value = [r1, r2]
        mock_sheet.find_by.side_effect = lambda field, val: (
            [r1, r2]
            if field == "project" and val == "proj-a"
            else ([r1] if field == "repository" and val == "repo-1" else [])
        )

        inv = PipelineInventory(spreadsheet=mock_sheet)

        assert len(inv.get_all_pipelines()) == 2
        assert len(inv.get_pipelines_for_project("proj-a")) == 2
        assert len(inv.get_pipelines_for_repository("proj-a", "repo-1")) == 1

        with pytest.raises(ValueError, match="Project slug cannot be empty"):
            inv.get_pipelines_for_project("")
        with pytest.raises(ValueError, match="Project slug cannot be empty"):
            inv.get_pipelines_for_repository("", "repo-1")
        with pytest.raises(ValueError, match="Repository slug cannot be empty"):
            inv.get_pipelines_for_repository("proj-a", "")

    def test_given_workflow_with_blank_project_when_getting_pipelines_for_repository_then_matches_by_repo_slug(
        self,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        mock_sheet = MagicMock(spec=Spreadsheet)
        row = Row(
            data={
                "workflow_id": "Terraform-Modules/terraform-module-sqs-amz",
                "platform": "jenkins",
                "project": "",
                "repository": "terraform-module-sqs-amz",
                "repository_association": "terraform-module-sqs-amz",
                "repository_url": "git@ssh.bitbucket.org:my-workspace/terraform-module-sqs-amz.git",
            },
            row_index=2,
        )
        mock_sheet.get_all_rows.return_value = [row]

        inv = PipelineInventory(spreadsheet=mock_sheet)

        with caplog.at_level(logging.WARNING):
            matched = inv.get_pipelines_for_repository(
                "terraform-project", "terraform-module-sqs-amz"
            )

        assert len(matched) == 1
        assert matched[0].workflow_id == "Terraform-Modules/terraform-module-sqs-amz"
        assert matched[0].project == ""
        assert matched[0].repository == "terraform-module-sqs-amz"
        assert not [r for r in caplog.records if r.levelno == logging.WARNING]

    def test_given_no_matching_workflows_when_getting_pipelines_for_repository_then_returns_empty_and_logs_warning(
        self,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        mock_sheet = MagicMock(spec=Spreadsheet)
        mock_sheet.get_all_rows.return_value = [
            Row(
                data={
                    "workflow_id": "other/job",
                    "project": "other-project",
                    "repository": "other-repo",
                },
                row_index=2,
            )
        ]

        inv = PipelineInventory(spreadsheet=mock_sheet)

        with caplog.at_level(logging.WARNING):
            matched = inv.get_pipelines_for_repository(
                "terraform-project", "terraform-module-sqs-amz"
            )

        assert matched == []
        warnings = [
            r.getMessage() for r in caplog.records if r.levelno == logging.WARNING
        ]
        assert len(warnings) == 1
        assert "terraform-project/terraform-module-sqs-amz" in warnings[0]
        assert "Workflows" in warnings[0]


class TestMultiTabWorkflowSpreadsheet:
    def test_given_workflows_sheet_name_when_finding_row_then_queries_fourteen_column_range(
        self, mock_workflow_spreadsheet: Spreadsheet, mock_sheets_service: MagicMock
    ) -> None:
        mock_get = mock_sheets_service.spreadsheets.return_value.values.return_value.get
        mock_get.return_value.execute.return_value = {
            "values": [
                [
                    "ci/deploy",
                    "jenkins",
                    "declarative",
                    "org/repo",
                    "https://github.com/org/repo.git",
                    "Jenkinsfile",
                    "shared-lib",
                    "linux-docker",
                    "main",
                    "2026-10-27 10:00:00",
                    "SUCCESS",
                    "Aguardando Migração",
                    "org",
                    "repo",
                ]
            ]
        }

        results = mock_workflow_spreadsheet.find_by("workflow_id", "ci/deploy")

        assert len(results) == 1
        assert results[0].data["workflow_id"] == "ci/deploy"
        assert results[0].data["shared_components"] == "shared-lib"
        assert results[0].data["execution_environment"] == "linux-docker"
        assert results[0].data["project"] == "org"
        assert results[0].data["repository"] == "repo"
        mock_get.assert_called_once_with(
            spreadsheetId="workflows-sheet-id",
            range="Workflows!A2:N",
        )

    def test_given_ensure_sheet_when_workflows_tab_missing_then_adds_sheet_with_headers(
        self, mock_workflow_spreadsheet: Spreadsheet, mock_sheets_service: MagicMock
    ) -> None:
        mock_get = mock_sheets_service.spreadsheets.return_value.get
        mock_get.return_value.execute.return_value = {
            "sheets": [{"properties": {"title": "Inventario"}}]
        }
        mock_batch = mock_sheets_service.spreadsheets.return_value.batchUpdate
        mock_batch.return_value.execute.return_value = {}
        mock_update = (
            mock_sheets_service.spreadsheets.return_value.values.return_value.update
        )
        mock_update.return_value.execute.return_value = {}

        mock_workflow_spreadsheet.ensure_sheet("Workflows")

        mock_batch.assert_called_once()
        mock_update.assert_called_once()
        call_kwargs = mock_update.call_args[1]
        assert call_kwargs["range"] == "Workflows!A1:N1"
        assert call_kwargs["body"]["values"] == [WORKFLOW_HEADERS]

    def test_given_project_alias_when_finding_by_project_then_queries_correct_column(
        self, mock_workflow_spreadsheet: Spreadsheet, mock_sheets_service: MagicMock
    ) -> None:
        mock_get = mock_sheets_service.spreadsheets.return_value.values.return_value.get
        mock_get.return_value.execute.return_value = {
            "values": [
                [
                    "ci/deploy-1",
                    "jenkins",
                    "declarative",
                    "org/repo-1",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "SUCCESS",
                    "Migrado",
                    "org",
                    "repo-1",
                ],
                [
                    "ci/deploy-2",
                    "jenkins",
                    "declarative",
                    "other/repo-2",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "SUCCESS",
                    "Migrado",
                    "other",
                    "repo-2",
                ],
            ]
        }

        results = mock_workflow_spreadsheet.find_by("project", "org")

        assert len(results) == 1
        assert results[0].data["workflow_id"] == "ci/deploy-1"
        assert results[0].data["project"] == "org"

    def test_given_repository_alias_when_finding_by_repository_then_queries_correct_column(
        self, mock_workflow_spreadsheet: Spreadsheet, mock_sheets_service: MagicMock
    ) -> None:
        mock_get = mock_sheets_service.spreadsheets.return_value.values.return_value.get
        mock_get.return_value.execute.return_value = {
            "values": [
                [
                    "ci/deploy-1",
                    "jenkins",
                    "declarative",
                    "org/repo-1",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "SUCCESS",
                    "Migrado",
                    "org",
                    "repo-1",
                ],
            ]
        }

        results = mock_workflow_spreadsheet.find_by("repository", "repo-1")

        assert len(results) == 1
        assert results[0].data["repository"] == "repo-1"


class TestResolvePipelineProjects:
    """Unit tests for resolve_pipeline_projects."""

    def test_given_unambiguous_inventario_match_when_resolving_then_sets_project_and_association(
        self,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        from gh_migration_inventory_manager.inventory import (
            InventoryRecord,
            resolve_pipeline_projects,
        )

        records = [
            PipelineRecord(
                workflow_id="Terraform-Modules/terraform-module-sqs-amz",
                repository="Terraform-Module-SQS-AMZ",
                repository_association="Terraform-Module-SQS-AMZ",
                project="",
            )
        ]
        repositories = [
            InventoryRecord(
                name="terraform-module-sqs-amz",
                project="terraform-project",
            )
        ]

        with caplog.at_level(logging.WARNING):
            resolved = resolve_pipeline_projects(records, repositories)

        assert len(resolved) == 1
        assert resolved[0].project == "terraform-project"
        assert (
            resolved[0].repository_association
            == "terraform-project/Terraform-Module-SQS-AMZ"
        )
        assert not [r for r in caplog.records if r.levelno == logging.WARNING]

    def test_given_prepopulated_project_when_resolving_then_always_uses_inventario_value(
        self,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        from gh_migration_inventory_manager.inventory import (
            InventoryRecord,
            resolve_pipeline_projects,
        )

        records = [
            PipelineRecord(
                workflow_id="job-matched",
                repository="billing-api",
                repository_association="old-slug/billing-api",
                project="old-slug",
            ),
            PipelineRecord(
                workflow_id="job-missing",
                repository="orphan-repo",
                repository_association="stale-proj/orphan-repo",
                project="stale-proj",
            ),
        ]
        repositories = [
            InventoryRecord(name="billing-api", project="finance-project"),
        ]

        with caplog.at_level(logging.WARNING):
            resolved = resolve_pipeline_projects(records, repositories)

        assert resolved[0].project == "finance-project"
        assert resolved[0].repository_association == "finance-project/billing-api"
        assert resolved[1].project == ""
        assert resolved[1].repository_association == "orphan-repo"
        warnings = [
            r.getMessage() for r in caplog.records if r.levelno == logging.WARNING
        ]
        assert len(warnings) == 1
        assert "job-missing" in warnings[0]
        assert "orphan-repo" in warnings[0]

    def test_given_missing_or_blank_project_in_inventario_when_resolving_then_leaves_blank_and_warns(
        self,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        from gh_migration_inventory_manager.inventory import (
            InventoryRecord,
            resolve_pipeline_projects,
        )

        records = [
            PipelineRecord(
                workflow_id="Apps/unknown-repo-ci",
                repository="unknown-repo",
                repository_association="unknown-repo",
            ),
            PipelineRecord(
                workflow_id="Apps/blank-proj-ci",
                repository="blank-proj-repo",
                repository_association="blank-proj-repo",
            ),
        ]
        repositories = [
            InventoryRecord(name="blank-proj-repo", project=""),
        ]

        with caplog.at_level(logging.WARNING):
            resolved = resolve_pipeline_projects(records, repositories)

        assert resolved[0].project == ""
        assert resolved[0].repository_association == "unknown-repo"
        assert resolved[1].project == ""
        assert resolved[1].repository_association == "blank-proj-repo"
        warnings = [
            r.getMessage() for r in caplog.records if r.levelno == logging.WARNING
        ]
        assert len(warnings) == 2
        assert any(
            "Apps/unknown-repo-ci" in msg and "unknown-repo" in msg for msg in warnings
        )
        assert any(
            "Apps/blank-proj-ci" in msg and "blank-proj-repo" in msg for msg in warnings
        )

    def test_given_ambiguous_projects_in_inventario_when_resolving_then_leaves_blank_and_warns(
        self,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        from gh_migration_inventory_manager.inventory import (
            InventoryRecord,
            resolve_pipeline_projects,
        )

        records = [
            PipelineRecord(
                workflow_id="Shared/shared-lib-ci",
                repository="shared-lib",
                repository_association="shared-lib",
            )
        ]
        repositories = [
            InventoryRecord(name="shared-lib", project="proj-alpha"),
            InventoryRecord(name="shared-lib", project="proj-beta"),
        ]

        with caplog.at_level(logging.WARNING):
            resolved = resolve_pipeline_projects(records, repositories)

        assert resolved[0].project == ""
        assert resolved[0].repository_association == "shared-lib"
        warnings = [
            r.getMessage() for r in caplog.records if r.levelno == logging.WARNING
        ]
        assert len(warnings) == 1
        assert "Shared/shared-lib-ci" in warnings[0]
        assert "shared-lib" in warnings[0]
        assert "proj-alpha" in warnings[0]
        assert "proj-beta" in warnings[0]

    def test_given_case_only_duplicate_projects_in_inventario_when_resolving_then_treats_as_unambiguous(
        self,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        from gh_migration_inventory_manager.inventory import (
            InventoryRecord,
            resolve_pipeline_projects,
        )

        records = [
            PipelineRecord(
                workflow_id="Core/auth-ci",
                repository="auth-service",
                repository_association="auth-service",
            )
        ]
        repositories = [
            InventoryRecord(name="auth-service", project="Core"),
            InventoryRecord(name="auth-service", project="core"),
        ]

        with caplog.at_level(logging.WARNING):
            resolved = resolve_pipeline_projects(records, repositories)

        assert resolved[0].project == "Core"
        assert resolved[0].repository_association == "Core/auth-service"
        assert not [r for r in caplog.records if r.levelno == logging.WARNING]

    def test_given_standalone_pipeline_without_repository_when_resolving_then_leaves_blank_and_warns(
        self,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        from gh_migration_inventory_manager.inventory import (
            InventoryRecord,
            resolve_pipeline_projects,
        )

        records = [
            PipelineRecord(
                workflow_id="Infraestrutura/nightly-cleanup",
                repository="",
                repository_association="",
                project="",
            )
        ]
        repositories = [InventoryRecord(name="other-repo", project="core")]

        with caplog.at_level(logging.WARNING):
            resolved = resolve_pipeline_projects(records, repositories)

        assert resolved[0].project == ""
        assert resolved[0].repository_association == ""
        warnings = [
            r.getMessage() for r in caplog.records if r.levelno == logging.WARNING
        ]
        assert len(warnings) == 1
        assert "Infraestrutura/nightly-cleanup" in warnings[0]

    def test_given_none_inputs_when_resolving_pipeline_projects_then_raises_value_error(
        self,
    ) -> None:
        from gh_migration_inventory_manager.inventory import resolve_pipeline_projects

        with pytest.raises(ValueError, match="Pipeline records collection"):
            resolve_pipeline_projects(None, [])  # type: ignore[arg-type]

        with pytest.raises(ValueError, match="Repositories collection"):
            resolve_pipeline_projects([], None)  # type: ignore[arg-type]
