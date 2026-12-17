# Issue 171 grounding

## Four-signal decomposition

- **Objective:** Change the inventory report output from Google Spreadsheet to JSON.
- **Rationale:** Make the discovered inventory available as JSON rather than requiring Google Sheets export.
- **Constraints:** Preserve the repository's existing CLI/library behavior unless the requested replacement is explicitly confirmed; avoid exposing credentials or other secrets in report output.
- **Candidate non-goals:** Unrelated scraper behavior, inventory schema changes, and Google Sheets persistence changes unless the requested report replacement requires them.

## Repository findings

- `README.md` documents the primary Mode 1 behavior as discovery and synchronization into Google Sheets.
- `src/gh_migration_inventory_manager/cli.py` currently defines `scrape` platform commands with Google Sheets options (`--spreadsheet-id`, `--credentials-path`, and `--sheet-name`) and synchronizes records through inventory classes.
- `src/gh_migration_inventory_manager/inventory.py` models inventory, pipeline, team, and policy records, but no JSON report boundary is currently evident.
- Existing unit and integration test suites cover CLI, inventory, and Google Sheets behavior.

## Pre-lock checks

- **Open issue overlap:** Open issue #56 is unrelated (Jenkins project inference). Issue #171 has an open WIP pull request #172 titled “[WIP] Change inventory report format to JSON”; this is directly overlapping implementation work and must be confirmed as the intended scope/source of truth.
- **Existing capability:** No documented JSON report option was found in the inspected README/CLI; current CLI behavior is Google Sheets synchronization.
- **Consumer/breaking impact:** Replacing Google Sheets output would affect documented CLI behavior, Google credentials/spreadsheet options, and consumers relying on spreadsheet tabs. The issue does not state whether JSON should replace or coexist with Sheets.
- **README alignment:** JSON output can fit the discovery/reporting goal, but the requested replacement conflicts with the currently documented Google Sheets persistence workflow until the output contract is defined.
- **Bug reproducibility:** This is a feature/change request, not a bug report; reproduction gating does not apply.

## Blocking questions

1. Should JSON **replace** Google Sheets synchronization, or should the CLI support both outputs? (Recommended: add an explicit JSON output mode while preserving Sheets as the default for backward compatibility.)
2. What JSON delivery and shape are required: print to stdout, write to a path, or both; and should it contain one normalized array or a structured object containing repositories, pipelines, teams, and policies?
3. Should this apply to every supported scrape platform/entity type, or only repository inventory (`Inventario`)?

