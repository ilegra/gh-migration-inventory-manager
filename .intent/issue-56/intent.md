## Classification
- **Type:** bug
- **Labels:** bug, jenkins

## Pre-Lock Checks
- **Open Issues Overlap:** No other open issue was returned by the repository issue query; issue #56 is the sole matching open request. Existing related pull requests are implementation history, not separate open issues.
- **Existing Capability Check:** The current Jenkins scraper still derives `project` from discovered SCM and Jenkins path data (`src/gh_migration_inventory_manager/jenkins_scrap.py`, pipeline construction near the discovered pipeline result). The current `PipelineConverter` also derives a project from the repository and pipeline identifiers (`src/gh_migration_inventory_manager/converter.py`, `PipelineConverter.to_pipeline_record`).
- **Consumer/Breaking Impact:** The change intentionally makes the pipeline project and spreadsheet “Projeto” value blank; repository association and repository URL remain available for consumer-side correlation. No new schema columns or CLI changes are required.
- **README Alignment:** This preserves the repository’s inventory-discovery role while moving unreliable Jenkins SCM-project correlation to the consumer-side `workflows.repositorio` → `inventario.repositorio` relationship.
- **Bug Reproducibility:** Confirmed by code inspection: both discovery and conversion currently contain fallback project inference paths, matching the issue’s reported inconsistent Jenkins metadata.

## Objective
Ensure every pipeline discovered from Jenkins has `project == ""`, and ensure conversion of any discovered pipeline writes an empty project value to the pipeline record and therefore the spreadsheet “Projeto” column.

## Rationale
Jenkins metadata cannot reliably provide SCM project keys. Workspace slugs, folder names, child-job metadata, and script matches are not authoritative project keys, so preserving them produces incorrect inventory data.

## Constraints
- Keep repository URL, repository name/association, branch, and other pipeline fields unchanged.
- Do not infer or restore a project from SCM URLs, repository metadata, Jenkins paths, workflow identifiers, or scripts during pipeline conversion.
- Preserve existing public APIs, spreadsheet column ordering, and consumer-side correlation behavior.

## Scope (In-Bounds & Out-of-Bounds)
- **In-Bounds:** Jenkins pipeline project assignment and pipeline-to-record conversion of the project field; focused unit tests covering blank project output.
- **Out-of-Bounds:** Repository discovery project handling, spreadsheet schema changes, CLI changes, and implementation of consumer-side workflow/inventory correlation.

## Assumptions
- `PipelineRecord.project` is the source used for the spreadsheet “Projeto” column (codebase grounding: `PipelineConverter.to_pipeline_record`).
- Blank means the exact empty string `""`, not `None` or whitespace (issue requirement).
- Existing tests that assert inferred Jenkins pipeline projects should be updated only where they conflict with this locked behavior (non-blocking inference based on the stated requirement).

## Acceptance Criteria
1. Every pipeline returned by the Jenkins scraper has `project == ""`, regardless of SCM URL, Jenkins folder path, job type, child-job metadata, or script contents.
2. Converting a pipeline with project information in either the pipeline or its repository produces a `PipelineRecord` whose `project == ""`.
3. The generated spreadsheet row has an empty value in the “Projeto” column (Column M).
4. Repository association and repository URL remain populated from the discovered repository where available.
5. Focused tests cover representative inferred-project inputs and assert the exact empty-string result without requiring external Jenkins services.
