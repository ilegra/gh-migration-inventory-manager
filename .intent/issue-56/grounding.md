# Issue 56 grounding

## Four-signal decomposition

- **Objective:** Make Jenkins-discovered pipeline records expose `project == ""` unconditionally and make workflow spreadsheet conversion write a blank `Projeto` value.
- **Rationale:** Jenkins data cannot consistently identify SCM project keys; repository-based correlation is intended to happen downstream through `Workflows.Repositório` and `Inventario`.
- **Constraints:** Preserve repository extraction and workflow/repository correlation data; avoid changing unrelated platform scrapers or spreadsheet schemas.
- **Candidate non-goals:** Do not infer or restore project values from SCM URLs, Jenkins folders, script text, or child-job metadata; do not alter consumer-side correlation behavior.

## Grounding

- `README.md` documents Jenkins discovery as populating `Workflows`, including a `Projeto` column and a distinct `Repositório` column. It also describes repository/workflow relational querying, so the requested consumer-side correlation aligns with the tool's documented purpose.
- `src/gh_migration_inventory_manager/jenkins_scrap.py` currently derives project values from SCM URLs, SCM source metadata, pipeline scripts, and Jenkins paths. The current behavior therefore does not satisfy the requested invariant.
- `src/gh_migration_inventory_manager/converter.py` currently falls back through repository, pipeline, association, and workflow path data when producing pipeline records, so conversion must be explicitly constrained for Jenkins pipeline project output.
- `tests/unit/test_jenkins_scraper.py` contains existing assertions expecting inferred projects, which will need focused updates/additions by the implementation agent.

## Pre-lock checks

- **Open issues overlap:** Issue #56 is open and has an open WIP pull request #109 titled “Fix Jenkins scraper to always set project to blank for discovered pipelines”. The issue also lists merged/closed attempts (#99, #103, #104, #107). This is a concrete consolidation/ownership ambiguity.
- **Existing capability check:** No existing CLI option or documented alternative provides the requested always-blank Jenkins project behavior; current implementation infers projects.
- **Consumer/breaking impact:** Existing pipeline rows and tests expecting inferred `Projeto` values will change. Repository and workflow identifiers remain available for downstream correlation. This is an intentional data-output change requiring implementation/test updates.
- **README alignment:** The request is within Mode 1 Jenkins discovery and preserves the documented Workflows tab; only the semantics of the unreliable `Projeto` field change.
- **Bug reproducibility:** The issue provides a concrete code path and examples of inconsistent Jenkins metadata. Local source inspection confirms the inference paths.

## Blocking question

Please confirm how this work should be handled given the existing open WIP PR #109 for the same issue:

1. **(recommended)** Continue this intent contract and have the implementation replace/update the existing WIP effort.
2. Treat #109 as the implementation vehicle and close/abandon this draft intent effort.
3. Keep both efforts separate with an explicitly distinct scope (please specify the distinction).
