## Issue grounding

- **Issue:** #112, “Change Inventory report format”
- **Objective:** Provide the discovered inventory as JSON instead of exporting it to Google Sheets.
- **Rationale:** The requester needs an inventory report in JSON format.
- **Constraints identified:** The current CLI (`src/gh_migration_inventory_manager/cli.py`) requires Google Spreadsheet configuration, synchronizes records through `Inventory`/specialized inventory classes, and prints only the synchronized record count. The README documents Google Sheets as the current Mode 1 persistence/reporting destination and the Python library as a separate lifecycle-tracking mode.
- **Candidate non-goals:** Unrelated scraper behavior, inventory domain models, and Google Sheets schema should remain unchanged unless the requested output mode explicitly requires compatibility changes.

## Pre-lock checks

- **Open issue overlap:** No overlapping open issue found. Open issue #56 concerns Jenkins project detection and is unrelated. Draft PRs #113, #115, and #116 are not issues and do not establish accepted requirements.
- **Existing capability:** No JSON output flag, serializer, or report destination is documented or present in the inspected CLI path. Current behavior is Google Sheets synchronization plus a numeric stdout result.
- **Consumer/breaking impact:** Replacing Google Sheets would change the documented CLI contract and affect consumers relying on spreadsheet persistence, credentials, tabs, or the numeric stdout count. A coexistence mode may avoid breakage but requires an explicit interface choice.
- **README alignment:** JSON output can fit the discovery/reporting mode, but the README currently describes Google Sheets as the centralized inventory destination; the requested replacement needs an explicit compatibility decision.
- **Bug reproducibility:** This is a feature request, not a bug report; reproduction gating does not apply.

## Blocking questions

1. Should JSON be an additive output mode while retaining Google Sheets as the default, or should JSON replace spreadsheet synchronization by default? (Recommended: additive `--format json`/equivalent mode, preserving current default.)
2. Where should JSON be written: stdout, a required output file, or both? (Recommended: stdout for pipeline use, with an optional output-file flag.)
3. What JSON shape and scope are required: the records for the selected platform only, or a combined report containing repositories, pipelines, teams, and policies? (Recommended: selected-platform records serialized from the existing converted inventory records, with a documented stable schema.)

## Clarification history

- No issue comments were present as of 2026-12-16. The available issue-comment API is not exposed in this environment, so the questions must be reported in the session response unless the API becomes available.
