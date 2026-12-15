## Classification

- **Type:** bug
- **Labels:** bug, jenkins

## Pre-Lock Checks

- **Open Issues Overlap:** Issue #56 is the only open issue returned. PR #99 previously specified this issue; PR #107 also references it.
- **Existing Capability Check:** Jenkins discovery derives `Pipeline.project` from SCM metadata or the job path; `PipelineConverter` independently infers the workflow project. There is no existing blank-project option.
- **Consumer/Breaking Impact:** Discovered pipeline projects and converted workflow projects change to blank, including on subsequent synchronization of existing rows. Consumers of project-based queries or the Python conversion API must not rely on these values; `Repositório Associado` remains a separate existing association.
- **README.md Alignment:** The change supports discovery and inventory maintenance, but the README currently describes Jenkins project extraction and must be corrected. Migration status remains preserved during synchronization.
- **Bug Reproducibility:** Existing Jenkins unit tests exercise SCM URLs, source metadata, scripts and folder paths that currently produce nonblank projects; the converter also falls back to repository and workflow paths.

## Objective

Always leave the project blank for discovered Jenkins pipelines and in converted workflow records, so workflow-to-project correlation can be performed by consumers using the workflow repository and the `Inventario` repository.

## Rationale

Jenkins metadata and folder paths do not consistently identify an SCM project key; inferred values can instead represent a workspace, organization or unrelated folder.

## Constraints

- `Pipeline.project` for every pipeline discovered by `jenkins_scrap.py` is exactly `""`.
- Pipeline conversion writes `""` to the workflow record's `project` field and therefore to `Workflows` column M (`Projeto`), regardless of available project metadata or fallback paths.
- Preserve repository discovery, repository names and URLs, other workflow metadata, sheet schema, and migration status during synchronization.
- Correlation is a consumer responsibility; do not introduce a cross-tab join.

## Scope (In-Bounds & Out-of-Bounds)

- **In-Bounds:** Jenkins discovery, pipeline conversion and relevant synchronization behavior; focused tests for discovery, conversion and updating existing rows; directly affected README descriptions.
- **Out-of-Bounds:** Changes to other scrapers, repository inventory project fields, sheet schemas, consumer-side correlation and unrelated lifecycle behavior.

## Assumptions

- **codebase_grounding:** Repository-level project metadata and existing repository association formatting may still be needed for repository identification; the blank guarantee applies to `Pipeline.project` and converted workflow `project`, not to `Repository.project`.
- **non_blocking_inference:** The conversion requirement applies to pipeline conversion generally, including non-Jenkins inputs, because it specifies blank output without a platform exception.
- **codebase_grounding:** Existing workflow rows synchronized from discovery are updated to the incoming blank project, while their migration status is retained.

## Acceptance Criteria

1. Jenkins discovery returns `project == ""` for jobs with SCM URLs, SCM source project or owner metadata, inline script matches, nested folder paths, and no SCM information.
2. Converting a pipeline with any combination of repository project, pipeline project, repository path or workflow path produces a record with `project == ""`; the serialized `Workflows` row has an empty column M.
3. Synchronizing an existing workflow with a nonblank project clears column M and preserves its migration status; newly inserted workflows also have a blank project.
4. Repository identifiers, URLs and association formatting remain available as before, and the change does not alter other inventory schemas or scraper behavior.
5. Focused regression tests cover these cases, and directly affected documentation describes blank workflow projects and consumer-side repository correlation.
