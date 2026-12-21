"""Unit tests for scripts/implementation/validate_plan.py."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from scripts.implementation.validate_plan import (
    main,
    validate_json_plan,
    validate_markdown_plan,
)


def _wrap_markdown(payload: dict[str, object]) -> str:
    return (
        "<!-- impl-sub-issue-for: #195 -->\n"
        "## Plan\n\n"
        "<details>\n"
        "<summary>Structured Task DAG</summary>\n\n"
        "```json\n"
        f"{json.dumps(payload, indent=2)}\n"
        "```\n\n"
        "</details>\n"
    )


def _valid_payload() -> dict[str, object]:
    return {
        "issue_number": 195,
        "max_retries": 3,
        "acceptance_map": {
            "test_given_org_when_discovering_then_writes_inventario": [
                "T1",
                "T2",
                "T4",
            ]
        },
        "tasks": [
            {
                "id": "T1",
                "wave": 1,
                "depends_on": [],
                "allowed_files": ["src/gh_migration_inventory_manager/scrap.py"],
                "summary": "Add shared domain protocols",
                "verification": "PYTHONPATH=src poetry run pytest tests/unit/test_scrap_diff.py",
            },
            {
                "id": "T2",
                "wave": 2,
                "depends_on": ["T1"],
                "allowed_files": [
                    "src/gh_migration_inventory_manager/github_scrap.py",
                    "tests/unit/test_github_scrap.py",
                ],
                "summary": "Implement GitHub scraper",
                "verification": "PYTHONPATH=src poetry run pytest tests/unit/test_github_scrap.py",
            },
            {
                "id": "T3",
                "wave": 2,
                "depends_on": ["T1"],
                "allowed_files": [
                    "src/gh_migration_inventory_manager/converter.py",
                    "tests/unit/test_repository_converter.py",
                ],
                "summary": "Update converters",
                "verification": "PYTHONPATH=src poetry run pytest tests/unit/test_repository_converter.py",
            },
            {
                "id": "T4",
                "wave": 3,
                "depends_on": ["T2", "T3"],
                "allowed_files": ["src/gh_migration_inventory_manager/cli.py"],
                "summary": "Wire CLI subcommand",
                "verification": "PYTHONPATH=src poetry run pytest tests/unit/test_cli.py",
            },
        ],
    }


def test_given_valid_multi_wave_markdown_plan_when_validating_then_returns_valid() -> (
    None
):
    result = validate_markdown_plan(_wrap_markdown(_valid_payload()))

    assert result.is_valid is True
    assert result.errors == ()


def test_given_malformed_json_when_validating_then_returns_error() -> None:
    result = validate_json_plan("{not valid json")

    assert result.is_valid is False
    assert any("Malformed plan JSON" in err for err in result.errors)


def test_given_markdown_without_dag_block_when_validating_then_returns_error() -> None:
    result = validate_markdown_plan("## Plan\nNo details block here.\n")

    assert result.is_valid is False
    assert any("Structured Task DAG" in err for err in result.errors)


def test_given_dependency_cycle_when_validating_then_detects_cycle() -> None:
    payload = _valid_payload()
    payload["tasks"] = [
        {
            "id": "T1",
            "wave": 1,
            "depends_on": ["T2"],
            "allowed_files": ["src/a.py"],
            "summary": "A",
            "verification": "pytest",
        },
        {
            "id": "T2",
            "wave": 2,
            "depends_on": ["T1"],
            "allowed_files": ["src/b.py"],
            "summary": "B",
            "verification": "pytest",
        },
    ]
    payload["acceptance_map"] = {"test_case": ["T1", "T2"]}

    result = validate_json_plan(json.dumps(payload))

    assert result.is_valid is False
    assert any("cycle" in err.lower() for err in result.errors)


def test_given_dependency_in_same_or_later_wave_when_validating_then_reports_wave_error() -> (
    None
):
    payload = _valid_payload()
    payload["tasks"] = [
        {
            "id": "T1",
            "wave": 2,
            "depends_on": [],
            "allowed_files": ["src/a.py"],
            "summary": "A",
            "verification": "pytest",
        },
        {
            "id": "T2",
            "wave": 2,
            "depends_on": ["T1"],
            "allowed_files": ["src/b.py"],
            "summary": "B",
            "verification": "pytest",
        },
    ]
    payload["acceptance_map"] = {"test_case": ["T1", "T2"]}

    result = validate_json_plan(json.dumps(payload))

    assert result.is_valid is False
    assert any("later wave" in err for err in result.errors)


def test_given_overlapping_allowed_files_in_same_wave_when_validating_then_rejects() -> (
    None
):
    payload = _valid_payload()
    payload["tasks"] = [
        {
            "id": "T1",
            "wave": 1,
            "depends_on": [],
            "allowed_files": ["src/gh_migration_inventory_manager/*.py"],
            "summary": "A",
            "verification": "pytest",
        },
        {
            "id": "T2",
            "wave": 1,
            "depends_on": [],
            "allowed_files": ["src/gh_migration_inventory_manager/cli.py"],
            "summary": "B",
            "verification": "pytest",
        },
    ]
    payload["acceptance_map"] = {"test_case": ["T1", "T2"]}

    result = validate_json_plan(json.dumps(payload))

    assert result.is_valid is False
    assert any("overlapping allowed_files" in err for err in result.errors)


@pytest.mark.parametrize(
    "forbidden_path",
    [
        "tests/acceptance/test_issue_195.py",
        ".intent/issue-195/intent.md",
        ".github/workflows/ci.yaml",
        "AGENTS.md",
        "README.md",
        "pyproject.toml",
        "poetry.lock",
        "../outside.py",
    ],
)
def test_given_hard_forbidden_or_traversal_path_when_validating_then_rejects(
    forbidden_path: str,
) -> None:
    payload = _valid_payload()
    payload["tasks"] = [
        {
            "id": "T1",
            "wave": 1,
            "depends_on": [],
            "allowed_files": [forbidden_path],
            "summary": "Bad task",
            "verification": "pytest",
        }
    ]
    payload["acceptance_map"] = {"test_case": ["T1"]}

    result = validate_json_plan(json.dumps(payload))

    assert result.is_valid is False
    assert len(result.errors) >= 1


def test_given_unknown_task_in_acceptance_map_when_validating_then_rejects() -> None:
    payload = _valid_payload()
    payload["acceptance_map"] = {"test_case": ["T99"]}

    result = validate_json_plan(json.dumps(payload))

    assert result.is_valid is False
    assert any("T99" in err for err in result.errors)


def test_given_valid_markdown_file_when_running_cli_then_exits_zero(
    tmp_path: Path,
) -> None:
    md_path = tmp_path / "plan.md"
    md_path.write_text(_wrap_markdown(_valid_payload()), encoding="utf-8")

    exit_code = main(["--markdown", str(md_path)])

    assert exit_code == 0


def test_given_missing_plan_file_when_running_cli_then_exits_nonzero(
    tmp_path: Path,
) -> None:
    exit_code = main(["--plan", str(tmp_path / "missing.json")])

    assert exit_code == 1
