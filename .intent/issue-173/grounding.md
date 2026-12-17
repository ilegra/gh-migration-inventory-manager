## Issue grounding

- **Issue:** #173, “new report format”
- **Objective:** Export the discovered inventory as JSON instead of Google Spreadsheet output.
- **Rationale:** The requester needs the inventory in JSON format.
- **Current evidence:** `README.md` documents Google Sheets as the persistence/reporting backend and the CLI description says it synchronizes with Google Sheets. `src/gh_migration_inventory_manager/cli.py` requires spreadsheet-related options and constructs `Inventory`, `PipelineInventory`, `TeamInventory`, or `PolicyInventory` backed by Sheets. No CLI JSON output/export option or general JSON report API was found. Existing JSON usage is for platform payloads and field serialization, not inventory reports.
- **Open-issue check:** No overlapping open issue found. Open issue #56 is unrelated Jenkins project handling.
- **Related work:** Draft PR #174 is linked to this issue but contains no implementation details in its description.
- **README alignment:** JSON output is a new reporting mode adjacent to the existing discovery/library modes; the documented Google Sheets behavior should not be assumed removable without explicit confirmation.

## Blocking questions

1. Should JSON **replace** Google Sheets persistence, or should JSON be an **additional output mode** while retaining the current Sheets mode? (Recommended: additional mode for backward compatibility.)
2. What JSON output contract is required: which inventory dimensions (`Inventario`, `Workflows`, `Topology`, `Policies`) and which field names/shape should be emitted? (Recommended: one JSON document containing those four collections using the existing domain record fields.)
3. Where should JSON be written and how should users select it? (Recommended: a CLI output path such as `--output <path>`, with `-` meaning stdout, and no Google credentials required in JSON mode.)
