"""Unit tests for repository scraping CLI module."""

from __future__ import annotations

import argparse
import io
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from gh_migration_inventory_manager.cli import (
    build_parser,
    main,
    run_cli,
)
from gh_migration_inventory_manager.converter import RepositoryConverter
from gh_migration_inventory_manager.google import Spreadsheet
from gh_migration_inventory_manager.inventory import (
    Inventory,
    InventoryAccessError,
    InventoryError,
    InventoryNotFoundError,
    InventoryRecord,
)
from gh_migration_inventory_manager.scrap import (
    Repository,
    RepositoryScraper,
    ScraperAuthenticationError,
    ScraperConnectionError,
    ScraperError,
    ScraperProvider,
    ScraperRegistry,
    Stack,
)


@pytest.fixture
def mock_provider() -> MagicMock:
    """Fixture providing a mock ScraperProvider for testing."""
    provider = MagicMock(spec=ScraperProvider)
    provider.platform_name = "mock-plat"
    provider.description = "Mock platform description"

    def configure(parser: Any) -> None:
        parser.add_argument("--repo-url", required=True, help="Repository URL")

    provider.configure_parser.side_effect = configure
    return provider


@pytest.fixture
def test_registry(mock_provider: MagicMock) -> ScraperRegistry:
    """Fixture providing a ScraperRegistry populated with mock_provider."""
    registry = ScraperRegistry()
    registry.register(mock_provider)
    return registry


def test_given_registered_scraper_provider_when_building_parser_then_registers_platform_subcommands(
    test_registry: ScraperRegistry,
) -> None:
    """Test build_parser dynamically creates subparsers from registry providers."""
    parser = build_parser(test_registry)
    args = parser.parse_args(
        [
            "scrape",
            "mock-plat",
            "--repo-url",
            "https://mock.example.com",
            "--spreadsheet-id",
            "sheet-123",
            "--credentials-path",
            "key.json",
        ]
    )

    assert args.command == "scrape"
    assert args.platform == "mock-plat"
    assert args.repo_url == "https://mock.example.com"
    assert args.spreadsheet_id == "sheet-123"
    assert args.credentials_path == "key.json"
    assert args.sheet_name == "Inventario"
    assert args.initial_status == "waitting"


def test_given_deprecated_format_flag_when_building_parser_then_rejects_argument(
    test_registry: ScraperRegistry,
) -> None:
    """Test that removed --format parameter is rejected by argument parser."""
    parser = build_parser(test_registry)
    with pytest.raises(SystemExit):
        parser.parse_args(
            [
                "scrape",
                "mock-plat",
                "--repo-url",
                "https://mock.example.com",
                "--format",
                "json",
            ]
        )


def test_given_deprecated_dry_run_flag_when_building_parser_then_rejects_argument(
    test_registry: ScraperRegistry,
) -> None:
    """Test that removed --dry-run parameter is rejected by argument parser."""
    parser = build_parser(test_registry)
    with pytest.raises(SystemExit):
        parser.parse_args(
            [
                "scrape",
                "mock-plat",
                "--repo-url",
                "https://mock.example.com",
                "--dry-run",
            ]
        )


def test_given_default_registry_when_building_parser_then_includes_default_svn_arguments() -> (
    None
):
    """Test default build_parser correctly binds built-in SVN provider arguments."""
    parser = build_parser()
    args = parser.parse_args(
        [
            "scrape",
            "svn",
            "--url",
            "http://svn.example.com/repos/app",
            "--username",
            "svnuser",
            "--password",
            "svnpass",
            "--layout",
            "multi_project",
        ]
    )

    assert args.command == "scrape"
    assert args.platform == "svn"
    assert args.url == "http://svn.example.com/repos/app"
    assert args.username == "svnuser"
    assert args.password == "svnpass"
    assert args.layout == "multi_project"


def test_given_valid_args_and_credentials_when_running_cli_then_synchronizes_repositories_with_google_sheets(
    test_registry: ScraperRegistry, mock_provider: MagicMock, tmp_path: Any
) -> None:
    """Test full CLI flow synchronizing records and returning inventoried item count."""
    creds_file = tmp_path / "service_account.json"
    creds_file.write_text('{"type": "service_account"}')

    fake_repos = [
        Repository(
            name="cloud-app",
            project="infra",
            stacks=[Stack.TERRAFORM],
        )
    ]
    mock_scraper = MagicMock(spec=RepositoryScraper)
    mock_scraper.scrape.return_value = fake_repos
    mock_provider.create_scraper.return_value = mock_scraper

    parser = build_parser(test_registry)
    args = parser.parse_args(
        [
            "scrape",
            "mock-plat",
            "--repo-url",
            "http://test",
            "--spreadsheet-id",
            "sheet-456",
            "--credentials-path",
            str(creds_file),
            "--sheet-name",
            "Inventario",
        ]
    )

    out_stream = io.StringIO()
    with patch("gh_migration_inventory_manager.cli.Inventory") as mock_inv_cls:
        mock_inv = mock_inv_cls.return_value
        mock_inv.sync_records.return_value = [
            InventoryRecord(name="cloud-app", project="infra", stack="Terraform")
        ]

        result = run_cli(args, registry=test_registry, out_stream=out_stream)

        assert result == 1
        mock_inv_cls.assert_called_once_with(
            spreadsheet=None,
            spreadsheet_id="sheet-456",
            credentials_path=str(creds_file),
            sheet_name="Inventario",
            converter=mock_inv_cls.call_args[1]["converter"],
        )
        mock_inv.sync_records.assert_called_once()
        synced_records = mock_inv.sync_records.call_args[0][0]
        assert len(synced_records) == 1
        assert synced_records[0].name == "cloud-app"
        assert synced_records[0].stack == "Terraform"

        assert out_stream.getvalue().strip() == "1"


def test_given_inventory_parameter_when_running_cli_then_uses_provided_inventory_and_returns_item_count(
    test_registry: ScraperRegistry, mock_provider: MagicMock
) -> None:
    """Test passing inventory directly as parameter to run_cli."""
    fake_repos = [Repository(name="direct-app", project="direct")]
    mock_scraper = MagicMock(spec=RepositoryScraper)
    mock_scraper.scrape.return_value = fake_repos
    mock_provider.create_scraper.return_value = mock_scraper

    parser = build_parser(test_registry)
    args = parser.parse_args(["scrape", "mock-plat", "--repo-url", "http://test"])

    out_stream = io.StringIO()
    mock_inv = MagicMock()
    mock_inv.sync_records.return_value = [
        InventoryRecord(name="direct-app", project="direct")
    ]
    result = run_cli(
        args,
        registry=test_registry,
        inventory=mock_inv,
        out_stream=out_stream,
    )

    assert result == 1
    mock_inv.sync_records.assert_called_once()
    assert out_stream.getvalue().strip() == "1"


def test_given_spreadsheet_parameter_when_running_cli_then_uses_spreadsheet_and_returns_item_count(
    test_registry: ScraperRegistry, mock_provider: MagicMock
) -> None:
    """Test passing spreadsheet directly as parameter to run_cli for backward compatibility."""
    fake_repos = [Repository(name="direct-app", project="direct")]
    mock_scraper = MagicMock(spec=RepositoryScraper)
    mock_scraper.scrape.return_value = fake_repos
    mock_provider.create_scraper.return_value = mock_scraper

    parser = build_parser(test_registry)
    args = parser.parse_args(["scrape", "mock-plat", "--repo-url", "http://test"])

    mock_sheet = MagicMock(spec=Spreadsheet)
    mock_sheet.id = "passed-sheet-id"

    out_stream = io.StringIO()
    with patch("gh_migration_inventory_manager.cli.Inventory") as mock_inv_cls:
        mock_inv = mock_inv_cls.return_value
        mock_inv.sync_records.return_value = [
            InventoryRecord(name="direct-app", project="direct")
        ]
        result = run_cli(
            args,
            registry=test_registry,
            spreadsheet=mock_sheet,
            out_stream=out_stream,
        )

        assert result == 1
        mock_inv_cls.assert_called_once_with(
            spreadsheet=mock_sheet,
            spreadsheet_id=None,
            credentials_path=None,
            sheet_name="Inventario",
            converter=mock_inv_cls.call_args[1]["converter"],
        )
        mock_inv.sync_records.assert_called_once()
        assert out_stream.getvalue().strip() == "1"


def test_given_non_existent_inventory_when_running_cli_then_reports_error_and_returns_none(
    test_registry: ScraperRegistry, mock_provider: MagicMock
) -> None:
    """Test run_cli catches InventoryNotFoundError during validation."""
    mock_scraper = MagicMock(spec=RepositoryScraper)
    mock_scraper.scrape.return_value = [Repository(name="app")]
    mock_provider.create_scraper.return_value = mock_scraper

    parser = build_parser(test_registry)
    args = parser.parse_args(["scrape", "mock-plat", "--repo-url", "http://test"])

    mock_sheet = MagicMock(spec=Spreadsheet)
    mock_sheet.id = "invalid-sheet"
    mock_sheet.validate.side_effect = InventoryNotFoundError(
        "Inventory not found: 'invalid-sheet'."
    )

    err_stream = io.StringIO()
    result = run_cli(
        args,
        registry=test_registry,
        spreadsheet=mock_sheet,
        err_stream=err_stream,
    )

    assert result is None
    assert "Inventory not found" in err_stream.getvalue()


def test_given_inventory_access_error_when_running_cli_then_reports_error_and_returns_none(
    test_registry: ScraperRegistry, mock_provider: MagicMock
) -> None:
    """Test run_cli catches InventoryAccessError during validation."""
    mock_scraper = MagicMock(spec=RepositoryScraper)
    mock_scraper.scrape.return_value = [Repository(name="app")]
    mock_provider.create_scraper.return_value = mock_scraper

    parser = build_parser(test_registry)
    args = parser.parse_args(["scrape", "mock-plat", "--repo-url", "http://test"])

    mock_sheet = MagicMock(spec=Spreadsheet)
    mock_sheet.id = "forbidden-sheet"
    mock_sheet.validate.side_effect = InventoryAccessError(
        "Access denied to inventory."
    )

    err_stream = io.StringIO()
    result = run_cli(
        args,
        registry=test_registry,
        spreadsheet=mock_sheet,
        err_stream=err_stream,
    )

    assert result is None
    assert "Access denied to inventory" in err_stream.getvalue()


def test_given_missing_spreadsheet_id_when_running_cli_sync_then_returns_none(
    test_registry: ScraperRegistry, mock_provider: MagicMock
) -> None:
    """Test run_cli without spreadsheet ID in non-dry-run mode returns None and logs error."""
    mock_scraper = MagicMock(spec=RepositoryScraper)
    mock_scraper.scrape.return_value = []
    mock_provider.create_scraper.return_value = mock_scraper

    parser = build_parser(test_registry)
    args = parser.parse_args(
        [
            "scrape",
            "mock-plat",
            "--repo-url",
            "http://test",
            "--credentials-path",
            "key.json",
        ]
    )

    err_stream = io.StringIO()
    result = run_cli(args, registry=test_registry, err_stream=err_stream)

    assert result is None
    assert "Missing Google Spreadsheet ID" in err_stream.getvalue()


def test_given_missing_credentials_path_when_running_cli_sync_then_returns_none(
    test_registry: ScraperRegistry, mock_provider: MagicMock
) -> None:
    """Test run_cli without credentials path in non-dry-run mode returns None and logs error."""
    mock_scraper = MagicMock(spec=RepositoryScraper)
    mock_scraper.scrape.return_value = []
    mock_provider.create_scraper.return_value = mock_scraper

    parser = build_parser(test_registry)
    args = parser.parse_args(
        [
            "scrape",
            "mock-plat",
            "--repo-url",
            "http://test",
            "--spreadsheet-id",
            "id-123",
        ]
    )

    err_stream = io.StringIO()
    result = run_cli(args, registry=test_registry, err_stream=err_stream)

    assert result is None
    assert "Missing Google credentials path" in err_stream.getvalue()


def test_given_non_existent_credentials_path_when_running_cli_sync_then_returns_none(
    test_registry: ScraperRegistry, mock_provider: MagicMock
) -> None:
    """Test run_cli with non-existent credentials path returns None and logs error."""
    mock_scraper = MagicMock(spec=RepositoryScraper)
    mock_scraper.scrape.return_value = []
    mock_provider.create_scraper.return_value = mock_scraper

    parser = build_parser(test_registry)
    args = parser.parse_args(
        [
            "scrape",
            "mock-plat",
            "--repo-url",
            "http://test",
            "--spreadsheet-id",
            "id-123",
            "--credentials-path",
            "/non/existent/path/key.json",
        ]
    )

    err_stream = io.StringIO()
    result = run_cli(args, registry=test_registry, err_stream=err_stream)

    assert result is None
    assert "Google credentials file not found" in err_stream.getvalue()


def test_given_no_cli_arguments_when_invoking_main_then_prints_help_and_exits_successfully(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Test main without arguments prints help message and returns 0."""
    exit_code = main([])
    assert exit_code == 0
    captured = capsys.readouterr()
    assert "usage: gh-migration-inventory" in captured.out


@pytest.mark.parametrize(
    ("exception_cls", "expected_code", "expected_msg"),
    [
        (ScraperAuthenticationError, 1, "Authentication Error"),
        (ScraperConnectionError, 1, "Connection Error"),
        (ScraperError, 1, "Scraper Error"),
        (InventoryAccessError, 1, "Access Error"),
        (InventoryNotFoundError, 2, "Inventory Error"),
        (InventoryError, 2, "Inventory Error"),
        (ValueError, 2, "Configuration Error"),
        (RuntimeError, 1, "Unexpected Error"),
    ],
)
def test_given_scraper_error_when_invoking_main_then_logs_error_and_returns_exit_code_1(
    exception_cls: type[Exception],
    expected_code: int,
    expected_msg: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Test main handles exceptions gracefully and maps to proper exit codes."""
    with patch(
        "gh_migration_inventory_manager.cli.run_cli",
        side_effect=exception_cls("test failure"),
    ):
        exit_code = main(["scrape", "svn", "--url", "http://svn.example.com"])
        assert exit_code == expected_code
        captured = capsys.readouterr()
        assert expected_msg in captured.err


def test_given_failed_run_cli_when_invoking_main_then_returns_exit_code_2() -> None:
    """Test main returns 2 when run_cli returns None."""
    with patch("gh_migration_inventory_manager.cli.run_cli", return_value=None):
        exit_code = main(
            [
                "scrape",
                "svn",
                "--url",
                "http://svn.example.com",
                "--spreadsheet-id",
                "x",
            ]
        )
        assert exit_code == 2


def test_given_keyboard_interrupt_when_invoking_main_then_returns_exit_code_130() -> (
    None
):
    """Test main returns 130 on KeyboardInterrupt."""
    with patch(
        "gh_migration_inventory_manager.cli.run_cli", side_effect=KeyboardInterrupt
    ):
        exit_code = main(["scrape", "svn", "--url", "http://svn.example.com"])
        assert exit_code == 130


def test_given_custom_converter_when_running_cli_then_uses_injected_converter(
    test_registry: ScraperRegistry, mock_provider: MagicMock
) -> None:
    """Test run_cli uses the injected RepositoryConverter instance."""
    mock_scraper = MagicMock(spec=RepositoryScraper)
    mock_scraper.scrape.return_value = [Repository(name="injected-repo")]
    mock_provider.create_scraper.return_value = mock_scraper

    mock_converter = MagicMock(spec=RepositoryConverter)
    mock_converter.to_inventory_records.return_value = [
        InventoryRecord(name="injected-repo")
    ]

    mock_inv = MagicMock()
    mock_inv.sync_records.return_value = [InventoryRecord(name="injected-repo")]

    parser = build_parser(test_registry)
    args = parser.parse_args(["scrape", "mock-plat", "--repo-url", "http://x"])

    out = io.StringIO()
    result = run_cli(
        args,
        registry=test_registry,
        inventory=mock_inv,
        converter=mock_converter,
        out_stream=out,
    )

    mock_converter.to_inventory_records.assert_called_once()
    assert result == 1
    assert out.getvalue().strip() == "1"


def test_given_jenkins_platform_when_building_parser_then_defaults_to_workflows_sheet_name() -> (
    None
):
    """Test build_parser sets default sheet-name to Workflows for jenkins platform."""
    parser = build_parser()
    args = parser.parse_args(["scrape", "jenkins", "--url", "http://jenkins:8080"])
    assert args.sheet_name == "Workflows"
    assert args.platform == "jenkins"
    assert args.url == "http://jenkins:8080"


def test_given_jenkins_args_and_mock_services_when_running_cli_then_synchronizes_pipelines_with_workflows_tab() -> (
    None
):
    """Test executing run_cli with jenkins platform invokes pipeline sync flow."""
    from gh_migration_inventory_manager.inventory import PipelineRecord
    from gh_migration_inventory_manager.jenkins_scrap import JenkinsPipelineScraper
    from gh_migration_inventory_manager.scrap import Pipeline, PipelineType

    mock_scraper = MagicMock(spec=JenkinsPipelineScraper)
    mock_scraper.scraper_type = "pipeline"
    mock_pipeline = Pipeline(
        name="api-ci",
        platform="jenkins",
        full_path="api-ci",
        url="http://jenkins:8080/job/api-ci",
        pipeline_type=PipelineType.DECLARATIVE,
    )
    mock_scraper.scrape.return_value = [mock_pipeline]

    mock_p_inv = MagicMock()
    mock_p_inv.sync_records.return_value = [
        PipelineRecord(workflow_id="api-ci", platform="jenkins")
    ]

    parser = build_parser()
    args = parser.parse_args(["scrape", "jenkins", "--url", "http://jenkins:8080"])

    with patch(
        "gh_migration_inventory_manager.jenkins_scrap.JenkinsScraperProvider.create_scraper",
        return_value=mock_scraper,
    ):
        out = io.StringIO()
        result = run_cli(
            args,
            pipeline_inventory=mock_p_inv,
            out_stream=out,
        )

    mock_p_inv.sync_records.assert_called_once()
    assert result == 1
    assert out.getvalue().strip() == "1"


def test_given_custom_sheet_name_for_jenkins_when_running_cli_then_honors_sheet_name_override() -> (
    None
):
    """Test passing --sheet-name explicitly overrides default Workflows tab for Jenkins."""
    from gh_migration_inventory_manager.jenkins_scrap import JenkinsPipelineScraper
    from gh_migration_inventory_manager.scrap import Pipeline

    mock_scraper = MagicMock(spec=JenkinsPipelineScraper)
    mock_scraper.scraper_type = "pipeline"
    mock_scraper.scrape.return_value = [
        Pipeline(
            name="job-1",
            platform="jenkins",
            full_path="job-1",
            url="http://jenkins:8080/job/job-1",
        )
    ]

    mock_sheet = MagicMock(spec=Spreadsheet)
    mock_sheet.id = "custom-sheet-id"
    mock_sheet.find_by.return_value = []
    mock_sheet.add.return_value = MagicMock(row_index=2)

    parser = build_parser()
    args = parser.parse_args(
        [
            "scrape",
            "jenkins",
            "--url",
            "http://jenkins:8080",
            "--sheet-name",
            "CustomPipelinesTab",
            "--spreadsheet-id",
            "custom-sheet-id",
        ]
    )

    with patch(
        "gh_migration_inventory_manager.jenkins_scrap.JenkinsScraperProvider.create_scraper",
        return_value=mock_scraper,
    ):
        out = io.StringIO()
        result = run_cli(
            args,
            spreadsheet=mock_sheet,
            out_stream=out,
        )

    mock_sheet.ensure_sheet.assert_called_with("CustomPipelinesTab")
    assert result == 1


def test_given_svn_teams_platform_when_building_parser_then_defaults_to_topology_sheet_name() -> (
    None
):
    """Test build_parser registers svn-teams with default Topology sheet name."""
    parser = build_parser()
    args = parser.parse_args(
        [
            "scrape",
            "svn-teams",
            "--authz-path",
            "/path/to/authz",
        ]
    )

    assert args.command == "scrape"
    assert args.platform == "svn-teams"
    assert args.authz_path == "/path/to/authz"
    assert args.sheet_name == "Topology"
    assert args.initial_status == "waitting"


def test_given_svn_teams_args_and_mock_services_when_running_cli_then_synchronizes_teams_with_topology_tab() -> (
    None
):
    """Test executing run_cli with svn-teams platform invokes team sync flow."""
    from gh_migration_inventory_manager.inventory import TeamRecord
    from gh_migration_inventory_manager.scrap import NormalizedRole, TeamPermission
    from gh_migration_inventory_manager.svn_scrap import SvnTeamScraper

    mock_scraper = MagicMock(spec=SvnTeamScraper)
    mock_scraper.scraper_type = "team"
    mock_perm = TeamPermission(
        team_name="core-devs",
        member_count=3,
        target_repo_or_project="/trunk",
        normalized_role=NormalizedRole.WRITE,
        origin_role="rw",
    )
    mock_scraper.scrape.return_value = [mock_perm]

    mock_team_inv = MagicMock()
    mock_team_inv.sync_records.return_value = [
        TeamRecord(team_name="core-devs", team_slug="core-devs")
    ]

    parser = build_parser()
    args = parser.parse_args(["scrape", "svn-teams", "--authz-path", "/test/authz"])

    with patch(
        "gh_migration_inventory_manager.svn_scrap.SvnTeamsScraperProvider.create_scraper",
        return_value=mock_scraper,
    ):
        out = io.StringIO()
        result = run_cli(
            args,
            team_inventory=mock_team_inv,
            out_stream=out,
        )

    mock_team_inv.sync_records.assert_called_once()
    assert result == 1
    assert out.getvalue().strip() == "1"


def test_given_custom_sheet_name_for_svn_teams_when_running_cli_then_honors_sheet_name_override() -> (
    None
):
    """Test passing --sheet-name explicitly overrides default Topology tab for svn-teams."""
    from gh_migration_inventory_manager.scrap import NormalizedRole, TeamPermission
    from gh_migration_inventory_manager.svn_scrap import SvnTeamScraper

    mock_scraper = MagicMock(spec=SvnTeamScraper)
    mock_scraper.scraper_type = "team"
    mock_scraper.scrape.return_value = [
        TeamPermission(
            team_name="devs",
            member_count=2,
            target_repo_or_project="/tags",
            normalized_role=NormalizedRole.MAINTAIN,
            origin_role="rw",
        )
    ]

    mock_sheet = MagicMock(spec=Spreadsheet)
    mock_sheet.id = "custom-teams-sheet"
    mock_sheet.find_by.return_value = []
    mock_sheet.add.return_value = MagicMock(row_index=2)

    parser = build_parser()
    args = parser.parse_args(
        [
            "scrape",
            "svn-teams",
            "--authz-path",
            "/authz",
            "--sheet-name",
            "CustomTeamsTab",
            "--spreadsheet-id",
            "custom-teams-sheet",
        ]
    )

    with patch(
        "gh_migration_inventory_manager.svn_scrap.SvnTeamsScraperProvider.create_scraper",
        return_value=mock_scraper,
    ):
        out = io.StringIO()
        result = run_cli(
            args,
            spreadsheet=mock_sheet,
            out_stream=out,
        )

    mock_sheet.ensure_sheet.assert_called_with("CustomTeamsTab")
    assert result == 1


def test_given_bitbucket_teams_platform_when_building_parser_then_defaults_to_topology_sheet_name() -> (
    None
):
    """Test build_parser registers bitbucket-teams with default Topology sheet name."""
    parser = build_parser()
    args = parser.parse_args(
        [
            "scrape",
            "bitbucket-teams",
            "--base-url",
            "https://bitbucket.example.com",
            "--project",
            "CORE",
        ]
    )

    assert args.command == "scrape"
    assert args.platform == "bitbucket-teams"
    assert args.base_url == "https://bitbucket.example.com"
    assert args.project_key == "CORE"
    assert args.sheet_name == "Topology"
    assert args.include_repo_level is True
    assert args.initial_status == "waitting"


def test_given_bitbucket_teams_args_and_mock_services_when_running_cli_then_synchronizes_teams_with_topology_tab() -> (
    None
):
    """Test executing run_cli with bitbucket-teams invokes team sync flow."""
    from gh_migration_inventory_manager.bitbucket_scrap import BitbucketTeamScraper
    from gh_migration_inventory_manager.inventory import TeamRecord
    from gh_migration_inventory_manager.scrap import NormalizedRole, TeamPermission

    mock_scraper = MagicMock(spec=BitbucketTeamScraper)
    mock_scraper.scraper_type = "team"
    mock_perm = TeamPermission(
        team_name="core-devs",
        member_count=5,
        target_repo_or_project="project:CORE",
        normalized_role=NormalizedRole.WRITE,
        origin_role="PROJECT_WRITE",
    )
    mock_scraper.scrape.return_value = [mock_perm]

    mock_team_inv = MagicMock()
    mock_team_inv.sync_records.return_value = [
        TeamRecord(team_name="core-devs", team_slug="core-devs")
    ]

    parser = build_parser()
    args = parser.parse_args(
        [
            "scrape",
            "bitbucket-teams",
            "--base-url",
            "https://bitbucket.example.com",
            "--project",
            "CORE",
        ]
    )

    with patch(
        "gh_migration_inventory_manager.bitbucket_scrap.BitbucketTeamsScraperProvider.create_scraper",
        return_value=mock_scraper,
    ):
        out = io.StringIO()
        result = run_cli(
            args,
            team_inventory=mock_team_inv,
            out_stream=out,
        )

    mock_team_inv.sync_records.assert_called_once()
    assert result == 1
    assert out.getvalue().strip() == "1"


def test_given_custom_sheet_name_for_bitbucket_teams_when_running_cli_then_honors_sheet_name_override() -> (
    None
):
    """Test passing --sheet-name explicitly overrides default Topology tab for bitbucket-teams."""
    from gh_migration_inventory_manager.bitbucket_scrap import BitbucketTeamScraper
    from gh_migration_inventory_manager.scrap import NormalizedRole, TeamPermission

    mock_scraper = MagicMock(spec=BitbucketTeamScraper)
    mock_scraper.scraper_type = "team"
    mock_scraper.scrape.return_value = [
        TeamPermission(
            team_name="leads",
            member_count=2,
            target_repo_or_project="project:CORE",
            normalized_role=NormalizedRole.ADMIN,
            origin_role="PROJECT_ADMIN",
        )
    ]

    mock_sheet = MagicMock(spec=Spreadsheet)
    mock_sheet.id = "custom-bb-sheet"
    mock_sheet.find_by.return_value = []
    mock_sheet.add.return_value = MagicMock(row_index=2)

    parser = build_parser()
    args = parser.parse_args(
        [
            "scrape",
            "bitbucket-teams",
            "--base-url",
            "https://bitbucket.example.com",
            "--sheet-name",
            "CustomTopologyTab",
            "--spreadsheet-id",
            "custom-bb-sheet",
        ]
    )

    with patch(
        "gh_migration_inventory_manager.bitbucket_scrap.BitbucketTeamsScraperProvider.create_scraper",
        return_value=mock_scraper,
    ):
        out = io.StringIO()
        result = run_cli(
            args,
            spreadsheet=mock_sheet,
            out_stream=out,
        )

    mock_sheet.ensure_sheet.assert_called_with("CustomTopologyTab")
    assert result == 1


def test_given_bitbucket_policies_platform_when_building_parser_then_defaults_to_policies_sheet_name() -> (
    None
):
    """Test bitbucket-policies platform subcommand defaults --sheet-name to 'Policies'."""
    parser = build_parser()
    args = parser.parse_args(
        [
            "scrape",
            "bitbucket-policies",
            "--url",
            "https://bitbucket.corp.local",
            "--project",
            "MIG",
        ]
    )

    assert args.platform == "bitbucket-policies"
    assert args.sheet_name == "Policies"
    assert args.project_key == "MIG"


def test_given_bitbucket_policies_when_project_omitted_then_parses_project_as_none() -> (
    None
):
    """Test bitbucket-policies platform subcommand allows omitting --project and defaults to None."""
    parser = build_parser()
    args = parser.parse_args(
        [
            "scrape",
            "bitbucket-policies",
            "--url",
            "https://bitbucket.corp.local",
        ]
    )

    assert args.platform == "bitbucket-policies"
    assert args.sheet_name == "Policies"
    assert args.project_key is None


def test_given_bitbucket_policies_args_and_mock_services_when_running_cli_then_synchronizes_policies_with_policies_tab() -> (
    None
):
    """Test running CLI with bitbucket-policies synchronizes records to PolicyInventory."""
    from gh_migration_inventory_manager.bitbucket_scrap import BitbucketPolicyScraper
    from gh_migration_inventory_manager.scrap import BranchPolicy, NormalizedRuleType

    mock_scraper = MagicMock(spec=BitbucketPolicyScraper)
    mock_scraper.target_type = "policy"
    mock_scraper.scrape.return_value = [
        BranchPolicy(
            policy_scope="repo:payment-service",
            target_ref_pattern="refs/heads/main",
            normalized_rule_type=NormalizedRuleType.REQUIRE_PULL_REQUEST,
            rule_parameters={"min_approvals": 2},
            bypass_team_slugs=["release-leads"],
        )
    ]

    mock_policy_inv = MagicMock()
    mock_policy_inv.sync_records.return_value = [MagicMock()]

    parser = build_parser()
    args = parser.parse_args(
        [
            "scrape",
            "bitbucket-policies",
            "--url",
            "https://bitbucket.corp.local",
            "--project",
            "PAY",
            "--repo",
            "payment-service",
            "--token",
            "dummy-token",
        ]
    )

    with patch(
        "gh_migration_inventory_manager.bitbucket_scrap.BitbucketPoliciesScraperProvider.create_scraper",
        return_value=mock_scraper,
    ):
        out = io.StringIO()
        result = run_cli(
            args,
            policy_inventory=mock_policy_inv,
            out_stream=out,
        )

    mock_policy_inv.sync_records.assert_called_once()
    assert result == 1
    assert out.getvalue().strip() == "1"


def test_given_custom_sheet_name_for_bitbucket_policies_when_running_cli_then_honors_sheet_name_override() -> (
    None
):
    """Test passing --sheet-name explicitly overrides default Policies tab for bitbucket-policies."""
    from gh_migration_inventory_manager.bitbucket_scrap import BitbucketPolicyScraper
    from gh_migration_inventory_manager.scrap import BranchPolicy, NormalizedRuleType

    mock_scraper = MagicMock(spec=BitbucketPolicyScraper)
    mock_scraper.target_type = "policy"
    mock_scraper.scrape.return_value = [
        BranchPolicy(
            policy_scope="repo:app",
            target_ref_pattern="refs/heads/main",
            normalized_rule_type=NormalizedRuleType.BLOCK_FORCE_PUSH,
        )
    ]

    mock_sheet = MagicMock(spec=Spreadsheet)
    mock_sheet.id = "custom-policies-sheet"
    mock_sheet.find_by.return_value = []
    mock_sheet.add.return_value = MagicMock(row_index=2)

    parser = build_parser()
    args = parser.parse_args(
        [
            "scrape",
            "bitbucket-policies",
            "--url",
            "https://bitbucket.corp.local",
            "--project",
            "CORE",
            "--sheet-name",
            "GovernanceTab",
            "--spreadsheet-id",
            "custom-policies-sheet",
        ]
    )

    with patch(
        "gh_migration_inventory_manager.bitbucket_scrap.BitbucketPoliciesScraperProvider.create_scraper",
        return_value=mock_scraper,
    ):
        out = io.StringIO()
        result = run_cli(
            args,
            spreadsheet=mock_sheet,
            out_stream=out,
        )

    mock_sheet.ensure_sheet.assert_called_with("GovernanceTab")
    assert result == 1


def test_given_bitbucket_platform_when_building_parser_then_defaults_to_inventario_sheet_name() -> (
    None
):
    """Test bitbucket platform subcommand defaults --sheet-name to 'Inventario'."""
    parser = build_parser()
    args = parser.parse_args(
        [
            "scrape",
            "bitbucket",
            "--url",
            "https://bitbucket.corp.local",
            "--spreadsheet-id",
            "sheet-bb-123",
        ]
    )
    assert args.platform == "bitbucket"
    assert args.sheet_name == "Inventario"
    assert args.base_url == "https://bitbucket.corp.local"


def test_given_bitbucket_args_and_mock_services_when_running_cli_then_synchronizes_repositories_with_inventario_tab() -> (
    None
):
    """Test running CLI with bitbucket synchronizes records to Inventory."""
    from gh_migration_inventory_manager.bitbucket_scrap import (
        BitbucketRepositoryScraper,
    )

    mock_scraper = MagicMock(spec=BitbucketRepositoryScraper)
    mock_scraper.target_type = "repository"
    mock_scraper.scrape.return_value = [
        Repository(
            name="auth-service",
            project="CORE",
            organization="bitbucket.corp.local",
            url="https://bitbucket.corp.local/scm/core/auth-service.git",
            stacks=[Stack.JAVA],
        )
    ]

    mock_inv = MagicMock(spec=Inventory)
    mock_inv.sync_records.return_value = [
        InventoryRecord(name="auth-service", project="CORE", stack="Java")
    ]

    parser = build_parser()
    args = parser.parse_args(
        [
            "scrape",
            "bitbucket",
            "--base-url",
            "https://bitbucket.corp.local",
            "--project",
            "CORE",
            "--spreadsheet-id",
            "test-sheet-id",
        ]
    )

    with patch(
        "gh_migration_inventory_manager.bitbucket_scrap.BitbucketScraperProvider.create_scraper",
        return_value=mock_scraper,
    ):
        out = io.StringIO()
        result = run_cli(
            args,
            inventory=mock_inv,
            out_stream=out,
        )

    mock_inv.sync_records.assert_called_once()
    assert result == 1
    assert out.getvalue().strip() == "1"


def test_given_custom_sheet_name_for_bitbucket_when_running_cli_then_honors_sheet_name_override() -> (
    None
):
    """Test passing --sheet-name explicitly overrides default Inventario tab for bitbucket."""
    from gh_migration_inventory_manager.bitbucket_scrap import (
        BitbucketRepositoryScraper,
    )

    mock_scraper = MagicMock(spec=BitbucketRepositoryScraper)
    mock_scraper.target_type = "repository"
    mock_scraper.scrape.return_value = [
        Repository(
            name="payment-svc",
            project="PAY",
            stacks=[Stack.PYTHON],
        )
    ]

    mock_sheet = MagicMock(spec=Spreadsheet)
    mock_sheet.id = "custom-bb-sheet"

    parser = build_parser()
    args = parser.parse_args(
        [
            "scrape",
            "bitbucket",
            "--base-url",
            "https://bitbucket.corp.local",
            "--sheet-name",
            "CustomRepos",
            "--spreadsheet-id",
            "custom-bb-sheet",
        ]
    )

    with (
        patch(
            "gh_migration_inventory_manager.bitbucket_scrap.BitbucketScraperProvider.create_scraper",
            return_value=mock_scraper,
        ),
        patch("gh_migration_inventory_manager.cli.Inventory") as mock_inv_cls,
    ):
        mock_inv = mock_inv_cls.return_value
        mock_inv.sync_records.return_value = [
            InventoryRecord(name="payment-svc", project="PAY", stack="Python")
        ]
        out = io.StringIO()
        result = run_cli(
            args,
            spreadsheet=mock_sheet,
            out_stream=out,
        )

    mock_inv_cls.assert_called_once_with(
        spreadsheet=mock_sheet,
        spreadsheet_id="custom-bb-sheet",
        credentials_path=None,
        sheet_name="CustomRepos",
        converter=mock_inv_cls.call_args[1]["converter"],
    )
    assert result == 1


def test_given_bitbucket_cloud_platforms_when_building_parser_then_registers_all_three_subcommands() -> (
    None
):
    """Test build_parser registers bitbucket-cloud, bitbucket-cloud-policies, and bitbucket-cloud-teams."""
    parser = build_parser()
    subparsers_action = next(
        action
        for action in parser._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    scrape_subparser = subparsers_action.choices["scrape"]
    platform_action = next(
        action
        for action in scrape_subparser._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    assert "bitbucket-cloud" in platform_action.choices
    assert "bitbucket-cloud-policies" in platform_action.choices
    assert "bitbucket-cloud-teams" in platform_action.choices


def test_given_bitbucket_cloud_args_when_parsing_then_captures_workspace_and_options() -> (
    None
):
    """Test bitbucket-cloud argument parsing handles workspace, app password, and sheet name."""
    parser = build_parser()
    args = parser.parse_args(
        [
            "scrape",
            "bitbucket-cloud",
            "--workspace",
            "corp-cloud",
            "--project",
            "MIG",
            "--username",
            "dev@corp.com",
            "--app-password",
            "secret_pass",
            "--spreadsheet-id",
            "sheet-123",
        ]
    )
    assert args.platform == "bitbucket-cloud"
    assert args.workspace == "corp-cloud"
    assert args.project_key == "MIG"
    assert args.username == "dev@corp.com"
    assert args.app_password == "secret_pass"
    assert args.sheet_name == "Inventario"


def test_given_bitbucket_cloud_policies_and_teams_when_parsing_then_sets_default_sheets() -> (
    None
):
    """Test bitbucket-cloud-policies and bitbucket-cloud-teams default to Policies and Topology tabs."""
    parser = build_parser()
    pol_args = parser.parse_args(["scrape", "bitbucket-cloud-policies"])
    assert pol_args.sheet_name == "Policies"

    teams_args = parser.parse_args(["scrape", "bitbucket-cloud-teams"])
    assert teams_args.sheet_name == "Topology"


def test_given_bitbucket_cloud_args_and_mock_services_when_running_cli_then_synchronizes_repositories() -> (
    None
):
    """Test running CLI with bitbucket-cloud coordinates with Inventory to sync records."""
    from gh_migration_inventory_manager.bitbucket_cloud_scrap import (
        BitbucketCloudRepositoryScraper,
    )

    mock_scraper = MagicMock(spec=BitbucketCloudRepositoryScraper)
    mock_scraper.target_type = "repository"
    mock_scraper.scrape.return_value = [
        Repository(
            name="cloud-api",
            project="CORE",
            organization="my-corp",
            url="https://bitbucket.org/my-corp/cloud-api.git",
            stacks=[Stack.PYTHON],
        )
    ]

    mock_inv = MagicMock(spec=Inventory)
    mock_inv.sync_records.return_value = [
        InventoryRecord(name="cloud-api", project="CORE", stack="Python")
    ]

    parser = build_parser()
    args = parser.parse_args(
        [
            "scrape",
            "bitbucket-cloud",
            "--workspace",
            "my-corp",
            "--spreadsheet-id",
            "test-sheet-id",
        ]
    )

    with patch(
        "gh_migration_inventory_manager.bitbucket_cloud_scrap.BitbucketCloudScraperProvider.create_scraper",
        return_value=mock_scraper,
    ):
        out = io.StringIO()
        result = run_cli(
            args,
            inventory=mock_inv,
            out_stream=out,
        )

    mock_inv.sync_records.assert_called_once()
    assert result == 1
    assert out.getvalue().strip() == "1"


def test_given_bitbucket_cloud_policies_args_and_mock_services_when_running_cli_then_synchronizes_policies() -> (
    None
):
    """Test running CLI with bitbucket-cloud-policies coordinates with PolicyInventory."""
    from gh_migration_inventory_manager.bitbucket_cloud_scrap import (
        BitbucketCloudPolicyScraper,
    )
    from gh_migration_inventory_manager.inventory import PolicyInventory, PolicyRecord
    from gh_migration_inventory_manager.scrap import BranchPolicy, NormalizedRuleType

    mock_scraper = MagicMock(spec=BitbucketCloudPolicyScraper)
    mock_scraper.target_type = "policy"
    mock_scraper.scrape.return_value = [
        BranchPolicy(
            policy_scope="repo:CORE/cloud-api",
            target_ref_pattern="refs/heads/main",
            normalized_rule_type=NormalizedRuleType.REQUIRE_PULL_REQUEST,
            project="CORE",
            repository="cloud-api",
            platform="bitbucket-cloud",
        )
    ]

    mock_pol_inv = MagicMock(spec=PolicyInventory)
    mock_pol_inv.sync_records.return_value = [
        PolicyRecord(
            policy_scope="repo:CORE/cloud-api",
            target_ref_pattern="refs/heads/main",
            normalized_rule_type="RequirePullRequest",
        )
    ]

    parser = build_parser()
    args = parser.parse_args(
        [
            "scrape",
            "bitbucket-cloud-policies",
            "--workspace",
            "my-corp",
            "--spreadsheet-id",
            "test-sheet-id",
        ]
    )

    with patch(
        "gh_migration_inventory_manager.bitbucket_cloud_scrap.BitbucketCloudPoliciesScraperProvider.create_scraper",
        return_value=mock_scraper,
    ):
        out = io.StringIO()
        result = run_cli(
            args,
            policy_inventory=mock_pol_inv,
            out_stream=out,
        )

    mock_pol_inv.sync_records.assert_called_once()
    assert result == 1


def test_given_bitbucket_cloud_teams_args_and_mock_services_when_running_cli_then_synchronizes_teams() -> (
    None
):
    """Test running CLI with bitbucket-cloud-teams coordinates with TeamInventory."""
    from gh_migration_inventory_manager.bitbucket_cloud_scrap import (
        BitbucketCloudTeamScraper,
    )
    from gh_migration_inventory_manager.inventory import TeamInventory, TeamRecord
    from gh_migration_inventory_manager.scrap import NormalizedRole, TeamPermission

    mock_scraper = MagicMock(spec=BitbucketCloudTeamScraper)
    mock_scraper.target_type = "team"
    mock_scraper.scrape.return_value = [
        TeamPermission(
            team_name="leads",
            member_count=0,
            target_repo_or_project="repo:CORE/cloud-api",
            normalized_role=NormalizedRole.ADMIN,
            origin_role="admin",
            project="CORE",
            repository="cloud-api",
            team_slug="leads",
        )
    ]

    mock_team_inv = MagicMock(spec=TeamInventory)
    mock_team_inv.sync_records.return_value = [
        TeamRecord(
            team_name="leads",
            team_slug="leads",
            origin_role="admin",
            normalized_role="Admin",
            member_count=0,
        )
    ]

    parser = build_parser()
    args = parser.parse_args(
        [
            "scrape",
            "bitbucket-cloud-teams",
            "--workspace",
            "my-corp",
            "--spreadsheet-id",
            "test-sheet-id",
        ]
    )

    with patch(
        "gh_migration_inventory_manager.bitbucket_cloud_scrap.BitbucketCloudTeamsScraperProvider.create_scraper",
        return_value=mock_scraper,
    ):
        out = io.StringIO()
        result = run_cli(
            args,
            team_inventory=mock_team_inv,
            out_stream=out,
        )

    mock_team_inv.sync_records.assert_called_once()
    assert result == 1


def test_given_jenkins_scrape_and_populated_inventario_when_running_cli_then_resolves_projects_once_and_warns_unmatched(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test run_cli loads Inventario once during scrape jenkins and resolves workflow projects."""
    import logging

    from gh_migration_inventory_manager.inventory import PipelineRecord
    from gh_migration_inventory_manager.jenkins_scrap import JenkinsPipelineScraper
    from gh_migration_inventory_manager.scrap import Pipeline, PipelineType

    mock_scraper = MagicMock(spec=JenkinsPipelineScraper)
    mock_scraper.scraper_type = "pipeline"
    mock_scraper.scrape.return_value = [
        Pipeline(
            name="terraform-module-sqs-amz",
            platform="jenkins",
            full_path="Terraform-Modules/terraform-module-sqs-amz",
            url="http://jenkins:8080/job/Terraform-Modules/job/terraform-module-sqs-amz",
            pipeline_type=PipelineType.DECLARATIVE,
            repository=Repository(
                name="terraform-module-sqs-amz",
                project=None,
                url="https://github.com/naturapay/terraform-module-sqs-amz.git",
            ),
        ),
        Pipeline(
            name="unmatched-app",
            platform="jenkins",
            full_path="Apps/unmatched-app",
            url="http://jenkins:8080/job/Apps/job/unmatched-app",
            pipeline_type=PipelineType.DECLARATIVE,
            repository=Repository(
                name="unmatched-app",
                project=None,
                url="https://github.com/naturapay/unmatched-app.git",
            ),
        ),
        Pipeline(
            name="nightly-cleanup",
            platform="jenkins",
            full_path="Infraestrutura/nightly-cleanup",
            url="http://jenkins:8080/job/Infraestrutura/job/nightly-cleanup",
            pipeline_type=PipelineType.SCRIPTED,
            repository=None,
        ),
    ]

    mock_repo_inv = MagicMock(spec=Inventory)
    mock_repo_inv.get_all_repositories.return_value = [
        InventoryRecord(
            name="terraform-module-sqs-amz",
            project="terraform-project",
        )
    ]

    captured_records: list[PipelineRecord] = []

    def _capture_sync(records: list[PipelineRecord]) -> list[PipelineRecord]:
        captured_records.extend(records)
        return records

    mock_p_inv = MagicMock()
    mock_p_inv.sync_records.side_effect = _capture_sync

    parser = build_parser()
    args = parser.parse_args(["scrape", "jenkins", "--url", "http://jenkins:8080"])

    with (
        patch(
            "gh_migration_inventory_manager.jenkins_scrap.JenkinsScraperProvider.create_scraper",
            return_value=mock_scraper,
        ),
        caplog.at_level(logging.WARNING),
    ):
        out = io.StringIO()
        result = run_cli(
            args,
            inventory=mock_repo_inv,
            pipeline_inventory=mock_p_inv,
            out_stream=out,
        )

    assert result == 3
    mock_repo_inv.get_all_repositories.assert_called_once()
    assert len(captured_records) == 3

    by_id = {r.workflow_id: r for r in captured_records}
    assert (
        by_id["Terraform-Modules/terraform-module-sqs-amz"].project
        == "terraform-project"
    )
    assert (
        by_id["Terraform-Modules/terraform-module-sqs-amz"].repository_association
        == "terraform-project/terraform-module-sqs-amz"
    )
    assert by_id["Apps/unmatched-app"].project == ""
    assert by_id["Infraestrutura/nightly-cleanup"].project == ""

    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any(
        "Apps/unmatched-app" in msg and "unmatched-app" in msg for msg in warnings
    )
    assert any("Infraestrutura/nightly-cleanup" in msg for msg in warnings)


def test_given_jenkins_scrape_when_inventario_not_found_then_reports_error_and_returns_none(
    tmp_path: Any,
) -> None:
    """Test run_cli reports InventoryNotFoundError cleanly when Inventario lookup fails."""
    from gh_migration_inventory_manager.jenkins_scrap import JenkinsPipelineScraper
    from gh_migration_inventory_manager.scrap import Pipeline

    creds_file = tmp_path / "creds.json"
    creds_file.write_text('{"type": "service_account"}')

    mock_scraper = MagicMock(spec=JenkinsPipelineScraper)
    mock_scraper.scraper_type = "pipeline"
    mock_scraper.scrape.return_value = [
        Pipeline(
            name="api-ci",
            platform="jenkins",
            full_path="api-ci",
            url="http://jenkins:8080/job/api-ci",
        )
    ]

    parser = build_parser()
    args = parser.parse_args(
        [
            "scrape",
            "jenkins",
            "--url",
            "http://jenkins:8080",
            "--spreadsheet-id",
            "missing-sheet-id",
            "--credentials-path",
            str(creds_file),
        ]
    )

    err = io.StringIO()
    with (
        patch(
            "gh_migration_inventory_manager.jenkins_scrap.JenkinsScraperProvider.create_scraper",
            return_value=mock_scraper,
        ),
        patch("gh_migration_inventory_manager.cli.Inventory") as mock_inv_cls,
    ):
        mock_inv_cls.return_value.get_all_repositories.side_effect = (
            InventoryNotFoundError("Inventory not found: 'missing-sheet-id'.")
        )
        result = run_cli(args, err_stream=err)

    assert result is None
    assert "Inventory not found" in err.getvalue()
