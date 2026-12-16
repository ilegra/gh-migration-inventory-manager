## Issue grounding

- Issue: #112, “Change Inventory report format”
- Objective stated: provide the inventory as JSON instead of exporting it to Google Spreadsheet.
- Rationale stated: the requester needs an inventory report in JSON format.

## Repository findings

- The documented Mode 1 CLI currently discovers repositories, pipelines, teams, and policies and synchronizes them to Google Sheets.
- `src/gh_migration_inventory_manager/cli.py` requires spreadsheet-oriented options (`--spreadsheet-id`, `--credentials-path`, and `--sheet-name`) and calls inventory synchronization; no JSON output option is present.
- The Python library contains multiple inventory record types and Google Sheets persistence, but the issue does not define the JSON shape, output destination, or whether Google Sheets synchronization remains available.
- Open issue overlap: draft PR #115 is explicitly implementing JSON report changes for #112. Its description does not establish a finalized JSON contract.
- No other open issue overlaps this request.

## Pre-lock checks

- Open Issues Overlap: blocking overlap with draft PR #115; scope must be confirmed rather than duplicating or diverging from that work.
- Existing Capability Check: no JSON report/output mode was found in the CLI or documented README usage.
- Consumer/Breaking Impact: replacing Google Sheets would change the documented CLI behavior and affect existing spreadsheet-based consumers; additive JSON output is a possible alternative.
- README Alignment: JSON export can fit the discovery/reporting goal, but the current documented persistence contract is Google Sheets.
- Bug Reproducibility: not applicable; this is a feature request.

## Blocking questions

1. Should issue #112 adopt the implementation already underway in draft PR #115, and should that PR remain the sole implementation vehicle? (Recommended: yes, coordinate with #115.)
2. Is JSON intended to replace Google Sheets synchronization, or should the CLI support both formats? (Recommended: add an explicit JSON mode while preserving the existing Google Sheets mode.)
3. What is the required JSON interface: stdout or file output, and should it contain all discovered records or one platform-specific collection? Please specify the expected top-level shape and an example. (Recommended: UTF-8 JSON to stdout, with an optional output-file flag, containing the same normalized records produced by the selected scraper.)
