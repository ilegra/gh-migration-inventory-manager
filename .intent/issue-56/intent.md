## Classification

- **Type:** bug
- **Labels:** bug

## Objective

Return a blank project for every pipeline discovered from Jenkins and write a blank `Projeto` value in workflow records converted from discovered pipelines.

## Rationale

Jenkins folders, SCM URL namespaces, and script matches do not reliably identify SCM project keys. Consumers will correlate `Workflows.Repositório` with `Inventario.Nome do Repositório` to identify projects instead.

## Constraints

- Preserve discovery of pipeline identifiers, repository names and URLs, branches, and other metadata; do not treat a Jenkins folder or SCM namespace as a verified project.
- Preserve the existing spreadsheet schema and migration-status preservation during synchronization.
- Do not implement consumer-side correlation.

## Scope (In-Bounds & Out-of-Bounds)

- **In bounds:** Jenkins pipeline discovery in `src/gh_migration_inventory_manager/jenkins_scrap.py`, pipeline conversion in `src/gh_migration_inventory_manager/converter.py`, and directly related tests and documentation.
- **Out of bounds:** Changes to other platform scrapers, spreadsheet schema, project correlation logic, and manually supplied workflow records unrelated to pipeline conversion.

## Assumptions

- **codebase_grounding:** `Pipeline.project` is distinct from the nested `Repository.project`; the requirement applies to the discovered pipeline and converted workflow project, not the public SCM URL parser's return contract.
- **non_blocking_inference:** The conversion requirement applies to all discovered pipelines handled by `PipelineConverter`, even if the input pipeline or its repository carries a nonblank project.
- **codebase_grounding:** Existing workflow synchronization replaces discovered metadata while retaining migration status; rediscovering a workflow therefore clears its previously populated project rather than requiring a separate data migration.

## Acceptance Criteria

1. Every pipeline returned by the Jenkins scraper has `project == ""`, including nested jobs, multibranch jobs, inline scripts, SCM definitions, and jobs without an SCM repository.
2. Converting a pipeline produces a record with `project == ""` regardless of its repository project, pipeline project, repository name, or workflow path. A newly persisted converted record writes `""` to `Workflows` column M (`Projeto`).
3. Synchronizing a previously recorded, rediscovered workflow with a nonblank project clears column M and preserves its migration status. Existing rows not rediscovered are not subject to a bulk migration.
4. Repository names, repository URLs, branches, workflow identifiers, and other discovery metadata remain available for existing consumers; no project lookup or cross-tab join is added.
5. Focused offline tests cover the discovery and conversion cases above, including the spreadsheet serialization or synchronization path and regression coverage for unaffected metadata.
