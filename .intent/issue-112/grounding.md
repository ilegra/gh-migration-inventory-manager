## Issue #112 grounding

## Four-signal decomposition
- **Objective:** Change the inventory report from Google Spreadsheet export to JSON.
- **Rationale:** The customer needs the inventory as JSON.
- **Constraints:** The reporter explicitly confirmed awareness of breaking impacts and requested implementation despite them.
- **Candidate non-goals:** Unrelated scraper discovery, inventory domain models, and Google Sheets schema changes unless required by the selected export path.

## Repository findings
- `README.md` documents the current CLI as discovering repositories, pipelines, teams, and policies and synchronizing them to four Google Sheets tabs.
- `src/gh_migration_inventory_manager/cli.py` currently requires/constructs Google Sheets inventory synchronization for every `scrape <platform>` command and prints only the synchronized count to stdout.
- `tests/unit/test_cli.py` verifies the current Google Sheets behavior and explicitly verifies that a removed `--format` argument is rejected.
- No JSON export option or defined JSON report schema was found.

## Pre-lock checks
- **Open issue overlap:** No overlapping open issue was returned. Open PRs #117 and #118 concern this issue and are not separate issues to consolidate.
- **Existing capability:** No existing JSON export capability or documented alternative was found.
- **Breaking impact:** Replacing spreadsheet synchronization changes the documented CLI output and removes the current Google Sheets workflow for scrape commands. The reporter explicitly confirmed awareness and requested the breaking change.
- **README alignment:** JSON output is a change to the documented CLI reporting boundary; it remains within the CLI's discovery/reporting purpose but requires documentation updates.
- **Bug reproducibility:** This is a feature/change request, not a bug report; reproduction gating does not apply.

## Blocking questions
1. Should JSON replace Google Sheets synchronization for all existing scrape commands, or should a JSON mode coexist with spreadsheet synchronization?
2. Should the report cover all supported types (repositories, pipelines, teams, and policies), or repositories only? Should the JSON be a grouped object or a top-level array?
3. Should JSON be emitted to stdout, written to a required file path, or support both? Where should the item-count/status output go?

## Clarification history
- Reporter confirmed on issue #112: “I am aware this is a breaking change but i need it be implemented anyway. I have already cleared the impacts with the customer.”
