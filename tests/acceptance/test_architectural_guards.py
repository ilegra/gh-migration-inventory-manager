"""Architectural guards for acceptance tests using PyTestArch and AST checks."""

from __future__ import annotations

import ast
import re
from pathlib import Path

from pytestarch import Rule, get_evaluable_architecture

_REPO_ROOT = Path(__file__).resolve().parents[2]
_ACCEPTANCE_DIR = Path(__file__).resolve().parent
_GUARD_FILENAME = Path(__file__).name
_BDD_TEST_PATTERN = re.compile(r"^test_given_.+_when_.+_then_.+$")

_FORBIDDEN_MODULES_REGEX = (
    r".*(?:"
    r"gh_migration_inventory_manager\."
    r"(?:svn_scrap|jenkins_scrap|bitbucket_scrap|bitbucket_cloud_scrap|"
    r"converter|scrap_diff|scrap)"
    r"|unittest\.mock|pytest_mock"
    r")$"
)

_ALLOWED_TOP_LEVEL_SYMBOLS: frozenset[str] = frozenset(
    {
        "__version__",
        "CorrelatedProjectProfile",
        "CorrelatedRepositoryProfile",
        "Credentials",
        "Inventory",
        "InventoryAccessError",
        "InventoryError",
        "InventoryGraph",
        "InventoryNotFoundError",
        "InventoryRecord",
        "MigrationStatus",
        "POLICIES_HEADERS",
        "PipelineInventory",
        "PipelineRecord",
        "PolicyInventory",
        "PolicyRecord",
        "Row",
        "Spreadsheet",
        "SpreadsheetAccessError",
        "SpreadsheetError",
        "SpreadsheetNotFoundError",
        "TeamInventory",
        "TeamRecord",
        "extract_status_check_contexts",
    }
)

_FORBIDDEN_RUN_CLI_KWARGS: frozenset[str] = frozenset(
    {
        "registry",
        "inventory",
        "converter",
        "spreadsheet",
        "pipeline_converter",
        "pipeline_inventory",
        "team_converter",
        "team_inventory",
        "policy_converter",
        "policy_inventory",
    }
)


def _is_acceptance_marker(decorator: ast.expr) -> bool:
    """Return True if an AST decorator represents @pytest.mark.acceptance."""
    if not isinstance(decorator, ast.Attribute) or decorator.attr != "acceptance":
        return False
    mark_node = decorator.value
    if not isinstance(mark_node, ast.Attribute) or mark_node.attr != "mark":
        return False
    pytest_node = mark_node.value
    return isinstance(pytest_node, ast.Name) and pytest_node.id == "pytest"


def _check_top_level_symbol_imports(tree: ast.AST, file_label: str) -> list[str]:
    """Ensure top-level package imports only use approved black-box symbols."""
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module == "gh_migration_inventory_manager":
                for alias in node.names:
                    if alias.name not in _ALLOWED_TOP_LEVEL_SYMBOLS:
                        violations.append(
                            f"{file_label}:{node.lineno}: forbidden symbol "
                            f"'{alias.name}' from '{module}'"
                        )
    return violations


def _check_run_cli_calls(tree: ast.AST, file_label: str) -> list[str]:
    """Reject run_cli() calls that inject internal collaborators."""
    violations: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        is_run_cli = (isinstance(func, ast.Name) and func.id == "run_cli") or (
            isinstance(func, ast.Attribute) and func.attr == "run_cli"
        )
        if not is_run_cli:
            continue
        if len(node.args) > 1:
            violations.append(
                f"{file_label}:{node.lineno}: run_cli() accepts at most 1 positional "
                "argument (args)"
            )
        for kw in node.keywords:
            if kw.arg in _FORBIDDEN_RUN_CLI_KWARGS:
                violations.append(
                    f"{file_label}:{node.lineno}: forbidden run_cli() DI override "
                    f"'{kw.arg}='"
                )
    return violations


def _check_test_functions(
    tree: ast.AST, file_label: str, is_test_file: bool
) -> list[str]:
    """Verify @pytest.mark.acceptance and BDD naming on test_* functions."""
    if not is_test_file:
        return []
    violations: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        if not node.name.startswith("test_"):
            continue
        if not _BDD_TEST_PATTERN.match(node.name):
            violations.append(
                f"{file_label}:{node.lineno}: test '{node.name}' must match "
                "test_given_<precondition>_when_<action>_then_<outcome>"
            )
        if not any(_is_acceptance_marker(dec) for dec in node.decorator_list):
            violations.append(
                f"{file_label}:{node.lineno}: test '{node.name}' must be decorated "
                "with @pytest.mark.acceptance"
            )
    return violations


def validate_acceptance_source(
    source: str,
    *,
    file_label: str = "<string>",
    is_test_file: bool = True,
) -> list[str]:
    """Validate acceptance test source against symbol, DI, and ATDD rules."""
    try:
        tree = ast.parse(source, filename=file_label)
    except SyntaxError as exc:
        return [f"{file_label}:{exc.lineno}: syntax error: {exc.msg}"]

    violations: list[str] = []
    violations.extend(_check_top_level_symbol_imports(tree, file_label))
    violations.extend(_check_run_cli_calls(tree, file_label))
    violations.extend(_check_test_functions(tree, file_label, is_test_file))
    return violations


def validate_acceptance_directory(directory: Path = _ACCEPTANCE_DIR) -> list[str]:
    """Validate all acceptance test modules in the given directory."""
    violations: list[str] = []
    for py_file in sorted(directory.rglob("*.py")):
        if py_file.name in {_GUARD_FILENAME, "__init__.py", "conftest.py"}:
            continue
        is_test_file = py_file.name.startswith("test_")
        source = py_file.read_text(encoding="utf-8")
        violations.extend(
            validate_acceptance_source(
                source,
                file_label=str(py_file.relative_to(directory)),
                is_test_file=is_test_file,
            )
        )
    return violations


def test_given_acceptance_modules_when_checking_pytestarch_boundaries_then_no_internal_imports_found() -> (
    None
):
    """Enforce module-level black-box boundaries via PyTestArch."""
    evaluable = get_evaluable_architecture(
        str(_REPO_ROOT),
        str(_REPO_ROOT),
        exclusions=("*test_architectural_guards*",),
        exclude_external_libraries=False,
    )
    rule = (
        Rule()
        .modules_that()
        .have_name_matching(r".*tests\.acceptance\..+")
        .should_not()
        .import_modules_that()
        .have_name_matching(_FORBIDDEN_MODULES_REGEX)
    )
    rule.assert_applies(evaluable)


def test_given_acceptance_directory_when_checking_symbol_di_and_atdd_guards_then_no_violations_found() -> (
    None
):
    """Verify all acceptance test modules comply with symbol, DI, and ATDD rules."""
    assert validate_acceptance_directory(_ACCEPTANCE_DIR) == []


def test_given_valid_cli_and_library_acceptance_test_when_validating_then_returns_empty_violations() -> (
    None
):
    """Verify valid black-box CLI and library acceptance tests pass AST checks."""
    source = """
import pytest
from gh_migration_inventory_manager import Inventory, MigrationStatus
from gh_migration_inventory_manager.cli import build_parser, run_cli

@pytest.mark.acceptance
def test_given_valid_args_when_running_cli_then_succeeds(isolated_spreadsheet):
    parser = build_parser()
    args = parser.parse_args(["scrape", "svn", "--url", "https://svn.example.com"])
    assert run_cli(args) == 0
"""
    assert validate_acceptance_source(source, file_label="test_valid.py") == []


def test_given_forbidden_top_level_symbol_when_validating_then_reports_violation() -> (
    None
):
    """Verify unallowlisted symbols from top-level package are rejected."""
    source = """
import pytest
from gh_migration_inventory_manager import SvnRepositoryScraper

@pytest.mark.acceptance
def test_given_internal_symbol_when_importing_then_fails():
    assert True
"""
    violations = validate_acceptance_source(source, file_label="test_bad_symbol.py")
    assert len(violations) == 1
    assert "SvnRepositoryScraper" in violations[0]


def test_given_run_cli_with_di_override_when_validating_then_reports_violation() -> (
    None
):
    """Verify run_cli() calls with internal DI kwargs are rejected."""
    source = """
import pytest
from gh_migration_inventory_manager.cli import run_cli

@pytest.mark.acceptance
def test_given_args_when_overriding_inventory_then_fails():
    run_cli(args, inventory=object())
"""
    violations = validate_acceptance_source(source, file_label="test_di.py")
    assert len(violations) == 1
    assert "inventory=" in violations[0]


def test_given_missing_marker_or_non_bdd_name_when_validating_then_reports_violations() -> (
    None
):
    """Verify missing @pytest.mark.acceptance and non-BDD names are rejected."""
    source = """
def test_plain_name():
    assert True
"""
    violations = validate_acceptance_source(source, file_label="test_naming.py")
    assert len(violations) == 2
    assert any("test_given_" in v for v in violations)
    assert any("@pytest.mark.acceptance" in v for v in violations)
