"""Unit tests for scripts/implementation/verify_green_state.py."""

from __future__ import annotations

from pathlib import Path

from scripts.implementation.verify_green_state import evaluate_junit_xml, main


def test_given_all_passing_junit_xml_when_evaluating_then_returns_valid_green_state(
    tmp_path: Path,
) -> None:
    xml_path = tmp_path / "green.xml"
    xml_path.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<testsuite tests="2" failures="0" errors="0" skipped="0">'
        '<testcase name="test_given_a_when_b_then_c" />'
        '<testcase name="test_given_x_when_y_then_z" />'
        "</testsuite>",
        encoding="utf-8",
    )

    report = evaluate_junit_xml(xml_path)
    markdown = report.to_markdown()

    assert report.is_valid is True
    assert report.total == 2
    assert report.passed == 2
    assert report.failed == 0
    assert report.skipped == 0
    assert report.errors == 0
    assert "<!-- implementation-green-state -->" in markdown
    assert "GREEN STATE PASSED" in markdown


def test_given_failed_and_skipped_tests_when_evaluating_then_returns_invalid(
    tmp_path: Path,
) -> None:
    xml_path = tmp_path / "red.xml"
    xml_path.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<testsuite tests="3" failures="1" errors="1" skipped="1">'
        '<testcase name="test_fail"><failure message="boom">trace</failure></testcase>'
        '<testcase name="test_skip"><skipped message="missing env" /></testcase>'
        '<testcase name="test_err"><error message="fixture error" /></testcase>'
        "</testsuite>",
        encoding="utf-8",
    )

    report = evaluate_junit_xml(xml_path)

    assert report.is_valid is False
    assert report.total == 3
    assert report.failed == 1
    assert report.skipped == 1
    assert report.errors == 1
    assert len(report.reasons) == 3


def test_given_empty_testsuite_when_evaluating_then_returns_invalid(
    tmp_path: Path,
) -> None:
    xml_path = tmp_path / "empty.xml"
    xml_path.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<testsuite tests="0" failures="0" errors="0" skipped="0" />',
        encoding="utf-8",
    )

    report = evaluate_junit_xml(xml_path)

    assert report.is_valid is False
    assert report.total == 0
    assert any("No @pytest.mark.acceptance" in r for r in report.reasons)


def test_given_missing_or_malformed_xml_when_evaluating_then_returns_invalid(
    tmp_path: Path,
) -> None:
    missing_report = evaluate_junit_xml(tmp_path / "missing.xml")
    bad_path = tmp_path / "bad.xml"
    bad_path.write_text("<testsuite><unclosed>", encoding="utf-8")
    malformed_report = evaluate_junit_xml(bad_path)

    assert missing_report.is_valid is False
    assert malformed_report.is_valid is False


def test_given_valid_xml_when_running_cli_with_markdown_out_then_writes_report_and_exits_zero(
    tmp_path: Path,
) -> None:
    xml_path = tmp_path / "green.xml"
    md_out = tmp_path / "report.md"
    xml_path.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<testsuite tests="1"><testcase name="test_ok" /></testsuite>',
        encoding="utf-8",
    )

    exit_code = main(["--junit-xml", str(xml_path), "--markdown-out", str(md_out)])

    assert exit_code == 0
    assert "GREEN STATE PASSED" in md_out.read_text(encoding="utf-8")
