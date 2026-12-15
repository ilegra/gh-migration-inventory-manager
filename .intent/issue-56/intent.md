## Classification
- **Type:** bug
- **Labels:** none assigned

## Pre-Lock Checks
- **Open Issues Overlap:** No other open issue matched; #99 already delivered a specification, and draft PRs #103 and #104 also target #56.
- **Existing Capability Check:** Jenkins discovery and pipeline conversion currently infer project from SCM metadata and job paths; no existing option makes the requested values blank.
- **Consumer/Breaking Impact:** Jenkins library consumers and workflow project-based queries can no longer rely on inferred project values. Synchronization will clear previously inferred values on rediscovered workflow rows while preserving migration status. The spreadsheet schema remains unchanged.
- **README.md Alignment:** This corrects discovery metadata in the non-destructive CLI inventory workflow; repository-to-project correlation belongs to consumers.
- **Bug Reproducibility:** A nested Jenkins job or an SCM URL containing an owner/project yields a nonblank project through the existing scraper and converter paths, contrary to the requested blank.

## Objective
Always leave the project of Jenkins-discovered pipelines and their converted workflow rows blank.

## Rationale
Jenkins folder names, SCM URL owners, and other metadata do not reliably identify the SCM project key. Consumers can instead relate `Workflows.Repositório` to `Inventario.Repositório`.

## Constraints
- Preserve repository discovery, including repository name, URL, branch, and pipeline metadata.
- Do not infer the Jenkins workflow project from repository metadata, URLs, scripts, SCM sources, or job paths during discovery or conversion.
- Preserve the `Workflows` schema and migration status when synchronizing existing records.
- Correlation is consumer-side; do not implement a new join.

## Scope (In-Bounds & Out-of-Bounds)
- **In-Bounds:** Jenkins discovery in `src/gh_migration_inventory_manager/jenkins_scrap.py`, pipeline conversion and any directly necessary workflow persistence/diff handling, relevant unit and acceptance tests, and Jenkins documentation in `README.md`.
- **Out-of-Bounds:** Other platform scrapers, spreadsheet schema changes, migration lifecycle changes, and implementation of consumer-side correlation.

## Assumptions
- **non_blocking_inference:** The blank-project rule applies to Jenkins pipelines; conversion of non-Jenkins pipelines retains existing behavior.
- **codebase_grounding:** The project returned by the public SCM URL parser and repository metadata used for repository resolution need not change solely to blank the discovered pipeline's project.
- **codebase_grounding:** Existing workflow rows are updated on rediscovery, not via a separate bulk migration.

## Acceptance Criteria
- Every pipeline returned by Jenkins discovery has `project == ""`, including nested, multibranch, child, standalone, and SCM-linked jobs, regardless of available SCM or folder metadata.
- Converting Jenkins pipelines produces an empty project even if the pipeline, its repository, a composite repository name, or its workflow path contains a project-like value; `Workflows` column M (`Projeto`) is written as `""`.
- Repository names and other available SCM details remain usable for consumer-side matching, without substituting a Jenkins folder for an unknown repository.
- Rediscovering an existing Jenkins workflow with a populated project clears column M and preserves its migration status; repeating synchronization is idempotent.
- Non-Jenkins pipeline conversion and existing unrelated discovery and persistence behavior remain unchanged.
- Focused tests cover these behaviors and the Jenkins documentation describes the blank project and consumer-side correlation.
