"""Validate pytest JUnit XML output against Red-State Baseline invariants."""

from __future__ import annotations

import argparse
import xml.etree.ElementTree as ET  # nosec B405
from dataclasses import dataclass
from pathlib import Path

_FORBIDDEN_FAILURE_TYPES: tuple[str, ...] = (
    "SyntaxError",
    "IndentationError",
    "ImportError",
    "ModuleNotFoundError",
    "NameError",
)


@dataclass(frozen=True)
class TestCaseOutcome:
    """Single test case outcome extracted from JUnit XML."""

    name: str
    status: str  # "failed" | "passed" | "skipped" | "error"
    detail: str = ""


@dataclass(frozen=True)
class RedStateReport:
    """Aggregated Red-State verification result."""

    total: int
    passed: int
    failed: int
    skipped: int
    errors: int
    is_valid: bool
    reasons: list[str]
    cases: list[TestCaseOutcome]

    def to_markdown(self) -> str:
        """Render a concise Markdown Red-State Baseline report."""
        status_badge = "VALID RED STATE" if self.is_valid else "INVALID RED STATE"
        lines = [
            "<!-- acceptance-red-state-baseline -->",
            f"## Red-State Baseline: `{status_badge}`",
            "",
            f"- **Total:** {self.total} | **Failed (Expected):** {self.failed} "
            f"| **Passed:** {self.passed} | **Skipped:** {self.skipped} "
            f"| **Errors:** {self.errors}",
        ]
        if self.reasons:
            lines.append("")
            lines.append("### Validation Issues")
            for reason in self.reasons:
                lines.append(f"- {reason}")

        if self.cases:
            lines.extend(
                ["", "| Test Case | Status | Details |", "| :--- | :--- | :--- |"]
            )
            for case in self.cases:
                safe_detail = case.detail.replace("\n", " ").replace("|", "\\|")[:140]
                lines.append(f"| `{case.name}` | `{case.status}` | {safe_detail} |")

        return "\n".join(lines) + "\n"


def evaluate_junit_xml(xml_path: Path) -> RedStateReport:
    """Parse JUnit XML and verify strict Red-State Baseline invariants."""
    if not xml_path.is_file():
        return RedStateReport(
            total=0,
            passed=0,
            failed=0,
            skipped=0,
            errors=0,
            is_valid=False,
            reasons=[f"JUnit XML report not found: {xml_path}"],
            cases=[],
        )

    try:
        tree = ET.parse(xml_path)  # nosec B314
    except ET.ParseError as exc:
        return RedStateReport(
            total=0,
            passed=0,
            failed=0,
            skipped=0,
            errors=0,
            is_valid=False,
            reasons=[f"Malformed JUnit XML: {exc}"],
            cases=[],
        )

    root = tree.getroot()
    cases: list[TestCaseOutcome] = []
    passed = 0
    failed = 0
    skipped = 0
    errors = 0
    reasons: list[str] = []

    for tc in root.iter("testcase"):
        name = tc.attrib.get("name", "<unknown>")
        failure_el = tc.find("failure")
        error_el = tc.find("error")
        skipped_el = tc.find("skipped")

        if error_el is not None:
            errors += 1
            msg = error_el.attrib.get("message") or (error_el.text or "").strip()
            cases.append(TestCaseOutcome(name=name, status="error", detail=msg))
        elif skipped_el is not None:
            skipped += 1
            msg = skipped_el.attrib.get("message") or (skipped_el.text or "").strip()
            cases.append(TestCaseOutcome(name=name, status="skipped", detail=msg))
        elif failure_el is not None:
            failed += 1
            msg = failure_el.attrib.get("message") or (failure_el.text or "").strip()
            failure_type = failure_el.attrib.get("type", "")
            combined = f"{failure_type} {msg}"
            for forbidden in _FORBIDDEN_FAILURE_TYPES:
                if forbidden in combined:
                    reasons.append(
                        f"Test '{name}' failed due to authoring error "
                        f"({forbidden}): {msg[:120]}"
                    )
                    break
            cases.append(TestCaseOutcome(name=name, status="failed", detail=msg))
        else:
            passed += 1
            cases.append(TestCaseOutcome(name=name, status="passed", detail=""))

    total = len(cases)
    if total == 0:
        reasons.append("No @pytest.mark.acceptance tests were executed.")
    if skipped > 0:
        reasons.append(f"{skipped} test(s) were skipped (0 skipped required).")
    if errors > 0:
        reasons.append(
            f"{errors} test(s) had fixture/collection errors (0 errors required)."
        )
    if total > 0 and failed == 0:
        reasons.append(
            "0 tests failed; expected >= 1 failure before feature implementation."
        )

    return RedStateReport(
        total=total,
        passed=passed,
        failed=failed,
        skipped=skipped,
        errors=errors,
        is_valid=len(reasons) == 0,
        reasons=reasons,
        cases=cases,
    )


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for Red-State JUnit XML verification."""
    parser = argparse.ArgumentParser(description="Verify Red-State Baseline JUnit XML.")
    parser.add_argument("--junit-xml", required=True, help="Path to pytest JUnit XML")
    parser.add_argument(
        "--markdown-out",
        default="",
        help="Optional path to write Markdown summary report",
    )
    args = parser.parse_args(argv)

    report = evaluate_junit_xml(Path(args.junit_xml))
    markdown = report.to_markdown()
    if args.markdown_out:
        Path(args.markdown_out).write_text(markdown, encoding="utf-8")
    else:
        print(markdown)

    return 0 if report.is_valid else 1


if __name__ == "__main__":
    raise SystemExit(main())
