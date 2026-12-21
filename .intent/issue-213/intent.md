## Classification
- **Type:** feature
- **Labels:** enhancement, Github

## Pre-Lock Checks
- **Open Issues Overlap:** No duplicate top-level open issue found. Open issue #195 requests GitHub source discovery; this issue provides reusable test infrastructure for that separate feature.
- **Existing Capability Check:** Integration tests already use local fixtures for other services, including a Bitbucket Cloud HTTP server in `tests/integration/conftest.py`; there is no GitHub fake server.
- **Consumer/Breaking Impact:** Test-only infrastructure; no production API, CLI behavior, spreadsheet schema, or migration lifecycle changes.
- **README.md Alignment:** Supports deterministic integration and acceptance testing for source discovery while retaining the four existing spreadsheet tabs and schemas (`README.md`, “Spreadsheet Structure & Schemas”).
- **Bug Reproducibility:** Not applicable; this is a feature request.

## Objective
Provide reusable local fake GitHub server infrastructure for acceptance and integration tests. It must simulate the GitHub resources that source discovery needs to populate the existing `Inventario`, `Workflows`, `Topology`, and `Policies` tabs: repositories, GitHub Actions workflows, team-to-repository permissions, rulesets, and repository permissions.

## Rationale
Tests need reliable, controllable GitHub responses to exercise different source-discovery scenarios without connecting to a real GitHub environment.

## Constraints
- Keep the fake server test-only and local; tests must not require live GitHub access or real GitHub credentials.
- Support the GitHub.com / GitHub Enterprise Cloud organization-scoped discovery described by issue #195. The fake should expose the API behavior consumed by that discovery; the implementation defines concrete routes and payload fields.
- Allow tests to select representative response scenarios, including successful discovery and authentication, authorization, missing-resource, and pagination conditions where applicable.
- Do not change production discovery behavior, CLI contracts, spreadsheet schemas, or migration lifecycle behavior as part of this issue.

## Scope (In-Bounds & Out-of-Bounds)
- **In-Bounds:** Reusable fake server and test fixtures for GitHub API interactions used by acceptance and integration tests; deterministic responses for the GitHub source resources associated with all four existing tabs.
- **Out-of-Bounds:** Implementing the GitHub scraper or CLI, which belongs to issue #195; changes to production code or spreadsheet schemas; connecting tests to live GitHub; emulating GitHub APIs beyond the resources and behaviors needed by the existing tabs; GitHub Enterprise Server.

## Assumptions
- “All resources to fill up currently spreadsheet tabs and columns” refers to the GitHub source resources specified in issue #195: repository inventory, Actions workflows, team repository permissions, rulesets, and repository permissions (`codebase_grounding`: `.intent/issue-195/intent.md`, “Objective” and “Scope”; `README.md`, “Spreadsheet Structure & Schemas”).
- The fake server is shared test infrastructure only, and the production GitHub scraper remains in issue #195 (`codebase_grounding`: user clarification in this session and `.intent/issue-195/intent.md`).
- “Different test scenarios under certain conditions” requires tests to control fake responses for normal and failure/edge conditions (`non_blocking_inference`: original issue description).

## Acceptance Criteria
- Integration and acceptance tests can use a local fake GitHub server without contacting GitHub or requiring real GitHub credentials.
- The fake can return deterministic GitHub data for repository discovery, GitHub Actions workflows, team-to-repository permissions, rulesets, and repository permissions, covering the source data needed for the existing `Inventario`, `Workflows`, `Topology`, and `Policies` schemas.
- Tests can select representative success and failure scenarios, including pagination and authentication or authorization errors where those behaviors are used by discovery.
- The fake server can be started and stopped through reusable test infrastructure without leaving a running server or shared mutable state that contaminates other tests.
- No production scraper, CLI, spreadsheet schema, or migration lifecycle behavior is changed by this issue.
