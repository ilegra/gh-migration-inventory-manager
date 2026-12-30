"""Unit tests for the live acceptance CI gate contract."""

from __future__ import annotations

from pathlib import Path

_CI_WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "ci.yaml"


def test_given_pull_request_when_acceptance_gate_is_configured_then_limits_live_runs_to_eligible_code_prs() -> (
    None
):
    workflow = _CI_WORKFLOW.read_text(encoding="utf-8")
    acceptance_job = workflow.split("  acceptance-tests:", maxsplit=1)[1].split(
        "\n  security-gitleaks:", maxsplit=1
    )[0]

    assert "acceptance-tests:" in workflow
    assert "github.event_name == 'pull_request'" in acceptance_job
    assert "github.event.pull_request.base.ref == 'main'" in acceptance_job
    assert "needs.filter.outputs.code == 'true'" in acceptance_job
    assert "github.event.pull_request.head.repo.fork == false" in acceptance_job
    assert "environment: copilot" in acceptance_job
    assert "permissions:\n      contents: read" in acceptance_job


def test_given_live_acceptance_job_when_running_then_checks_prerequisites_report_and_cleanup() -> (
    None
):
    workflow = _CI_WORKFLOW.read_text(encoding="utf-8")
    acceptance_job = workflow.split("  acceptance-tests:", maxsplit=1)[1].split(
        "\n  security-gitleaks:", maxsplit=1
    )[0]

    assert "GCP_SA_KEY is required for live acceptance tests" in acceptance_job
    assert (
        "ACCEPTANCE_TEMPLATE_SPREADSHEET_ID is required for live acceptance tests"
        in acceptance_job
    )
    assert (
        "ACCEPTANCE_SHARED_DRIVE_ID is required for live acceptance tests"
        in acceptance_job
    )
    assert (
        "poetry run pytest -m acceptance tests/acceptance -v "
        "--junitxml=/tmp/acceptance.xml"
    ) in acceptance_job
    assert "pytest_status=$?" in acceptance_job
    assert "scripts.implementation.verify_green_state" in acceptance_job
    assert "if: always()" in acceptance_job
    assert "run: rm -f gcp-key.json" in acceptance_job


def test_given_acceptance_job_result_when_evaluating_summary_then_requires_success_only_for_eligible_prs() -> (
    None
):
    workflow = _CI_WORKFLOW.read_text(encoding="utf-8")
    summary = workflow.split("  ci-gate:", maxsplit=1)[1]

    assert "acceptance-tests" in summary.split("    if: always()", maxsplit=1)[0]
    assert '"$ACCEPTANCE_ELIGIBLE" = "true"' in summary
    assert '"$ACCEPTANCE_RESULT" != "success"' in summary
    assert '"$ACCEPTANCE_RESULT" = "skipped"' in summary
    assert "were not required for this event or PR" in summary
