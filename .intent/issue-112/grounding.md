## Issue grounding

### Four-signal decomposition

- **Objective:** Replace or supplement the current Google Sheets inventory report with JSON.
- **Rationale:** The requester needs the inventory in JSON rather than an exported Google Spreadsheet.
- **Constraints:** Preserve the repository's two supported usage modes unless a breaking change is explicitly confirmed; keep existing inventory data semantics and platform discovery behavior intact.
- **Candidate non-goals:** Changes to platform scrapers, migration status semantics, Google Sheets schemas, or unrelated report consumers.

### Repository findings

- `README.md` documents the CLI as discovering platforms and synchronizing inventory into Google Sheets; the Python library is also centered on Google Sheets persistence.
- `src/gh_migration_inventory_manager/cli.py` exposes only `scrape` commands with `--spreadsheet-id`, `--credentials-path`, and `--sheet-name`; it currently synchronizes records and does not expose a JSON output option.
- `src/gh_migration_inventory_manager/inventory.py` contains separate inventory record types and persistence services for repositories, pipelines, teams, and policies. JSON serialization shape is not defined.
- Existing tests are primarily unit tests for converters/inventory and integration tests for CLI and Google Sheets. No JSON report contract or output fixture was found.

### Pre-lock checks

- **Open issue overlap:** No open issue with the same JSON-report request was found. PR #117 is open and linked to this issue but is not an issue; its requirements must not be assumed without issue-author confirmation.
- **Existing capability:** No documented or implemented JSON report/export option was found.
- **Consumer/breaking impact:** The request says “instead” of Google Spreadsheet, which may remove or alter the current Google Sheets CLI contract. This is a potential breaking change requiring explicit confirmation, or the contract must specify additive coexistence.
- **README alignment:** JSON output can align with the CLI/library goals if defined as a report/export boundary; the current documented Google Sheets workflow should remain unchanged unless the author confirms replacement.
- **Bug reproducibility:** This is a feature/change request, not a bug report.

### Blocking questions

1. Should JSON be **(recommended) an additional CLI export option** while retaining Google Sheets synchronization, or should it **replace** Google Sheets synchronization for the existing scrape commands?
2. What JSON scope and shape is required: repositories only, or all report types (repositories, pipelines, teams, and policies), and should the output be a top-level array or an object grouped by inventory type?
3. Where should JSON be written: stdout (**recommended** for CLI composability), a required file path, or both; and should existing CLI exit/status output remain on stderr/stdout?
