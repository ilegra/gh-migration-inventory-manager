# Issue 112 grounding

## Request
- Objective: change inventory reporting from Google Spreadsheet export to JSON.
- Rationale: the requester needs inventory data as JSON rather than a spreadsheet.
- Constraints/non-goals: not yet specified; preserve existing spreadsheet/library behavior unless explicitly changed.

## Repository findings
- `README.md` documents the current product model as CLI discovery synchronized to Google Sheets and a Python library for spreadsheet-backed lifecycle tracking.
- `src/gh_migration_inventory_manager/cli.py` currently exposes only spreadsheet-oriented options (`--spreadsheet-id`, `--credentials-path`, and `--sheet-name`) and calls inventory `sync_records`.
- No JSON report/output option was found in the CLI or README.
- Existing JSON usage in source is for parsing remote API payloads and serializing raw metadata, not report output.
- Existing unit and integration test suites are present, including CLI and inventory tests.

## Pre-lock checks
- Open issue overlap: issue #112 has an open WIP pull request #113 titled “[WIP] Change inventory report format to JSON”, indicating an active implementation path. No other open issue requesting JSON report output was found.
- Existing capability: no existing user-facing JSON report/export capability was found.
- Consumer/breaking impact: replacing spreadsheet export would affect the documented CLI contract and spreadsheet-backed inventory workflows; an additive or opt-in JSON output is likely safer, but the issue does not specify whether spreadsheet output should be removed.
- README alignment: JSON output can fit the CLI discovery mode, but the requested replacement conflicts with the currently documented Google Sheets synchronization behavior unless scope is clarified.
- Bug reproducibility: this is a feature request, not a bug report; reproduction gating does not apply.

## Blocking clarification
1. Is open PR #113 the intended implementation for issue #112, and should this intent capture its scope rather than define a separate change?
2. Should JSON output be additive/opt-in while retaining Google Sheets synchronization (recommended), or should it replace spreadsheet export entirely?
3. What exact JSON boundary is required: stdout, a file path option, or both; and should it cover repository inventory only or all scraper types (pipelines, teams, and policies)?
