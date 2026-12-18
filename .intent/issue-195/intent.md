## Classification
- **Type:** feature
- **Labels:** enhancement, Github

## Pre-Lock Checks
- **Open Issues Overlap:** No overlapping top-level open issue found. The unrelated open Jenkins issue #187 concerns pipeline project attribution.
- **Existing Capability Check:** There is no GitHub organization discovery scraper or CLI source. Existing GitHub URL handling is limited to resolving SCM links in Jenkins; existing Bitbucket, Jenkins, and SVN discovery establishes the analogous inventory and tab behavior.
- **Consumer/Breaking Impact:** Additive source discovery; retain the existing spreadsheet tabs and schemas, and preserve migration state and historical dates for records already present.
- **README.md Alignment:** Fits Mode 1 non-destructive CLI discovery into the existing inventory tabs and supports GitHub migration workflows.
- **Bug Reproducibility:** Not applicable; this is a feature request.

## Objective
Add GitHub.com / GitHub Enterprise Cloud as a source origin, with each discovery run targeting one explicitly specified organization. Discover:
- repositories and their inventory metadata;
- GitHub Actions workflows and their associated repositories;
- team-to-repository permissions for the `Topology` tab;
- rulesets and repository permissions for the `Policies` tab.

## Rationale
Organizations moving repositories and workflows between GitHub organizations or enterprises need to inventory source configuration and access before migration, alongside the information currently collected from other source platforms.

## Constraints
- Target GitHub.com and GitHub Enterprise Cloud organizations; do not include GitHub Enterprise Server.
- Scope each run to an explicitly named organization. Organizations within an enterprise are inventoried separately; do not add enterprise-wide organization discovery.
- Use the existing `Inventario`, `Workflows`, `Topology`, and `Policies` tabs and their current schemas.
- Follow existing non-destructive synchronization behavior: add newly discovered records and preserve migration status and historical dates for existing records.
- Keep credentials out of logs and avoid collecting unnecessary individual-user data.

## Scope (In-Bounds & Out-of-Bounds)
- **In-Bounds:** GitHub source discovery for repositories, GitHub Actions workflows, team-to-repository permissions, rulesets, and repository permissions; CLI integration and mapping discovered records to the existing inventory tabs.
- **Out-of-Bounds:** Enterprise-wide automatic organization discovery; GitHub Enterprise Server; changes to spreadsheet schemas or migration lifecycle behavior; migration execution or changes to GitHub as a migration destination.
- **Out-of-Bounds:** Classic branch protection discovery unless it is exposed through GitHub rulesets; the requested governance scope is rulesets and repository permissions.

## Assumptions
- “Option A” in the reply selects GitHub.com / GitHub Enterprise Cloud with one explicit organization per run, excluding GitHub Enterprise Server and enterprise-wide discovery (`codebase_grounding`: the clarified option on #196).
- “Rulesets and repository Permissions (Policies tab)” means repository permission configuration belongs in `Policies`, distinct from team-to-repository grants in `Topology` (`codebase_grounding`: the clarified requested tab placement and the existing separate Topology and Policies schemas in `README.md`).
- Where GitHub does not expose a requested field to the authenticated caller, discovery reports the access/API limitation rather than silently treating that data as absent (`non_blocking_inference`: the source API is permission-scoped).

## Acceptance Criteria
- A user can invoke GitHub source discovery for one explicitly named GitHub.com or GitHub Enterprise Cloud organization; the command does not enumerate other organizations in the enterprise.
- Repository discovery writes repository inventory records, including available repository metadata and detected technology information, to `Inventario`.
- GitHub Actions workflow discovery writes available workflow details and repository associations to `Workflows`.
- Team-to-repository permission discovery writes team grants and normalized roles to `Topology`, without exposing individual-user data.
- Ruleset and repository permission discovery writes corresponding governance/permission records to `Policies`.
- Re-running discovery is non-destructive and preserves existing migration status and historical timestamps.
- The new discovery is reachable through the unified CLI and reports authentication or insufficient-access failures without logging credentials.
