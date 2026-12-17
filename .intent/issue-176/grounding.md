## Issue grounding

- **Objective:** Replace or supplement the current inventory report export to provide JSON instead of Google Spreadsheet output.
- **Rationale:** The requester needs the inventory as JSON.
- **Constraints:** Preserve the existing repository's inventory and CLI behavior unless the requested report change is explicitly confirmed as breaking.
- **Candidate non-goals:** Unrelated scraper discovery, migration lifecycle behavior, and Google Sheets persistence should remain unchanged unless the clarified contract requires otherwise.

## Codebase findings

- The documented tool currently uses Google Sheets as its inventory persistence/reporting backend.
- `src/gh_migration_inventory_manager/cli.py` exposes `scrape <platform>` with required Google Spreadsheet ID/credentials options and currently prints only the synchronized record count on success.
- Inventory records include repositories, pipelines, teams, and policies, with separate converters and inventory classes.
- No existing JSON report/export option was found in the inspected CLI, inventory, or public package surface.

## Pre-lock checks

- **Open issues and pull requests overlap:** Issue #176 is linked to open draft PR #177, titled “[WIP] Change report format to JSON for inventory export”. This is a concrete implementation overlap and must be clarified before locking intent. No issue comments provide additional scope.
- **Existing capability:** No JSON export capability was found; current CLI behavior is Google Sheets synchronization.
- **Consumer/breaking impact:** Replacing Google Sheets output would affect documented CLI usage, Google Sheets persistence, and consumers of the existing command. Whether JSON is additive or replaces Sheets is unspecified.
- **README alignment:** JSON output could fit the CLI discovery mode, but the README currently defines Google Sheets as the centralized inventory destination; the placement and persistence model need confirmation.
- **Bug reproducibility:** This is a feature request, not a bug report; reproduction details are not applicable.

## Blocking questions

1. Is PR #177 the intended implementation for issue #176, or should this request be treated as separate work? If it is intended, please confirm its scope.
2. Should JSON output **replace** Google Sheets synchronization (breaking existing CLI behavior), or should it be an **additional opt-in export mode** while preserving the current default? (Recommended: additive opt-in mode.)
3. What JSON contract is required: one JSON document containing all discovered records, and should it cover repositories only or also pipeline/team/policy inventory types?
