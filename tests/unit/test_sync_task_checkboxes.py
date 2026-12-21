"""Unit tests for scripts/implementation/sync_task_checkboxes.py."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from scripts.implementation.sync_task_checkboxes import (
    extract_task_commits,
    main,
    reconcile_checkboxes,
)


def _sample_markdown(t1_checked: bool = False, t2_checked: bool = False) -> str:
    m1 = "x" if t1_checked else " "
    m2 = "x" if t2_checked else " "
    dag = {
        "issue_number": 195,
        "max_retries": 3,
        "acceptance_map": {"test_a": ["T1", "T2"]},
        "tasks": [
            {
                "id": "T1",
                "wave": 1,
                "depends_on": [],
                "allowed_files": ["src/a.py"],
                "summary": "Task one",
                "verification": "pytest",
            },
            {
                "id": "T2",
                "wave": 2,
                "depends_on": ["T1"],
                "allowed_files": ["src/b.py"],
                "summary": "Task two",
                "verification": "pytest",
            },
        ],
    }
    return (
        "<!-- impl-sub-issue-for: #195 -->\n"
        "## Tasks\n"
        f"- [{m1}] `T1` Add shared contracts\n"
        f"- [{m2}] `T2` Implement scraper — commit `deadbee`\n\n"
        "<details>\n"
        "<summary>Structured Task DAG</summary>\n\n"
        "```json\n"
        f"{json.dumps(dag)}\n"
        "```\n\n"
        "</details>\n"
    )


def test_given_git_log_with_trailers_when_extracting_then_maps_task_ids_to_shas() -> (
    None
):
    raw_log = (
        "1111111111111111111111111111111111111111\x1fT1\x1e"
        "2222222222222222222222222222222222222222\x1f\x1e"
        "3333333333333333333333333333333333333333\x1fT2,F1\x1e"
    )

    commits = extract_task_commits(raw_log)

    assert commits == {
        "T1": "1111111111111111111111111111111111111111",
        "T2": "3333333333333333333333333333333333333333",
        "F1": "3333333333333333333333333333333333333333",
    }


def test_given_verified_t1_and_stale_t2_when_reconciling_then_checks_t1_and_unchecks_t2() -> (
    None
):
    body = _sample_markdown(t1_checked=False, t2_checked=True)
    updated, report = reconcile_checkboxes(
        body, {"T1": "abcdef1234567890abcdef1234567890abcdef12"}
    )

    assert "- [x] `T1` Add shared contracts — commit `abcdef1`" in updated
    assert "- [ ] `T2` Implement scraper\n" in updated
    assert report["checked"] == ["T1"]
    assert report["unchecked"] == ["T2"]
    assert report["remaining_tasks"] == ["T2"]
    assert report["next_wave"] == 2
    assert report["all_tasks_complete"] is False
    assert report["in_sync"] is False


def test_given_all_tasks_verified_in_git_when_reconciling_then_marks_all_complete() -> (
    None
):
    body = (
        "<!-- impl-sub-issue-for: #195 -->\n"
        "- [x] `T1` Add shared contracts — commit `abcdef1`\n"
        "- [x] `T2` Implement scraper — commit `1234567`\n"
    )
    updated, report = reconcile_checkboxes(
        body,
        {
            "T1": "abcdef1000000000000000000000000000000000",
            "T2": "1234567000000000000000000000000000000000",
        },
    )

    assert updated == body
    assert report["all_tasks_complete"] is True
    assert report["remaining_tasks"] == []
    assert report["next_wave"] is None
    assert report["in_sync"] is True


def test_given_drifted_checkboxes_when_running_cli_check_only_then_exits_one(
    tmp_path: Path,
) -> None:
    md_path = tmp_path / "issue.md"
    md_path.write_text(
        _sample_markdown(t1_checked=False, t2_checked=True), encoding="utf-8"
    )

    with patch(
        "scripts.implementation.sync_task_checkboxes.subprocess.run"
    ) as mock_run:
        mock_run.return_value.returncode = 0
        mock_run.return_value.stdout = (
            "abcdef1234567890abcdef1234567890abcdef12\x1fT1\x1e"
        )
        mock_run.return_value.stderr = ""
        exit_code = main(["--markdown", str(md_path), "--check-only"])

    assert exit_code == 1
