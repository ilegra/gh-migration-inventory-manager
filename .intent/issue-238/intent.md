## Classification

- **Type:** maintenance
- **Labels:** enhancement, breaking-change

## Pre-Lock Checks

- **Open Issues Overlap:** No other open top-level issue requests this CI gate. Issue #213 concerns a GitHub test fake, not gating PRs to `main`.
- **Existing Capability Check:** `.github/workflows/ci.yaml` runs offline acceptance architectural guards, but not live acceptance tests. `acceptance-spec-pr.yaml` and `impl-pr-gate.yaml` run live tests on feature-branch PRs. `scripts/implementation/verify_green_state.py` already validates zero skips.
- **Consumer/Breaking Impact:** Code-changing, non-fork PRs to `main` that previously passed may now fail when acceptance tests fail, skip, or cannot run. The user confirmed the new gate, keeping existing feature-branch checks, and exempting fork PRs from live acceptance.
- **README.md Alignment:** The request strengthens the documented quality checks and preserves the existing acceptance and implementation workflows. The README documents live acceptance prerequisites and serial execution.
- **Bug Reproducibility:** Not applicable; this is a CI enhancement.

## Objective

Require live acceptance verification in the existing CI summary for code-changing, non-fork pull requests targeting `main`, while preserving existing feature-branch acceptance checks.

## Rationale

The current main-branch PR quality gate can pass without running the live acceptance suite, allowing incomplete or unstable changes through despite the existing earlier checks.

## Constraints

- Run the new live acceptance job only for pull requests targeting `main` whose changed paths match the existing `code` filter, except fork PRs. Do not run this new job on pushes or manual workflow dispatches.
- Keep the existing feature-branch red-state and green-state acceptance checks unchanged.
- Fork PRs may proceed without live acceptance; never expose repository credentials to fork PR code. Other CI checks remain applicable.
- Use Python 3.11 and `poetry install --with dev`; run `poetry run pytest -m acceptance tests/acceptance -v` serially.
- Provision `gcp-key.json` from `secrets.GCP_SA_KEY`; use `ACCEPTANCE_TEMPLATE_SPREADSHEET_ID` and `ACCEPTANCE_SHARED_DRIVE_ID` from the same secrets-or-variables sources as `impl-pr-gate.yaml`. Always clean up the temporary credentials with an `if: always()` step.
- Do not log, commit, or expose credentials or spreadsheet identifiers.
- Enforce zero skipped acceptance tests. A missing or malformed report, no tests executed, pytest failure, errors, or skipped tests must not be reported as a successful acceptance gate.
- Preserve the behavior of other quality and security checks and the existing documented CLI, library, and spreadsheet contracts.

## Scope (In-Bounds & Out-of-Bounds)

- **In-Bounds:** `.github/workflows/ci.yaml`, focused verification of its event, filter, fork, credential-cleanup and gate behavior, and directly related CI documentation.
- **Out-of-Bounds:** Changing application functionality, spreadsheet schemas, existing acceptance test assertions, or the feature-branch acceptance and implementation workflows. Changing GitHub branch-protection settings is outside the repository change.

## Assumptions

- **codebase_grounding:** The existing `CI Quality & Security Gate Summary` is the integration point for the required status; repository branch protection must already require that summary for it to enforce merge policy.
- **non_blocking_inference:** Non-code PRs may skip the new acceptance job, consistent with the existing path filter. A fork exemption applies only to live acceptance, not to other CI checks.
- **codebase_grounding:** The existing green-state verifier can be reused if the workflow also preserves pytest's own exit status.

## Acceptance Criteria

1. For a non-fork PR targeting `main` with code-filter changes, `acceptance-tests` runs the live marked acceptance suite with the specified Python, Poetry, credentials, and spreadsheet configuration. A passing run requires at least one test, zero failures, errors, or skips, and a successful pytest exit.
2. The CI summary depends on `acceptance-tests` and fails when that job fails or is cancelled. An unexpectedly skipped job for an eligible non-fork PR must not make the summary pass.
3. Missing credentials, spreadsheet settings, required infrastructure, invalid reports, collection failures, and skipped tests cannot produce a passing acceptance result for eligible non-fork PRs.
4. Fork PRs targeting `main` skip live acceptance without exposing secrets and may pass the CI summary if all other applicable checks pass; the summary must not claim the acceptance suite passed.
5. The new acceptance job does not run on non-code PRs, pushes, or manual dispatches. Existing feature-branch red-state and green-state checks remain in place.
6. Credential cleanup is configured to run with `if: always()` after the acceptance job's setup, including after failures.
7. Existing non-acceptance CI gates retain their behavior. Any directly related documentation accurately states the trigger, fork exception, prerequisites, and zero-skip policy.
