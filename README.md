# GitHub Migration Inventory Manager

**GitHub Migration Inventory Manager** is a specialized CLI tool and Python library designed to automate the discovery of source code repositories (Subversion / SVN, Bitbucket), CI/CD pipelines (Jenkins), access topologies, and branch governance policies. It registers and maintains a centralized inventory in Google Sheets and programmatically tracks migration lifecycles during large-scale enterprise GitHub migrations.

---

## Why It Was Created

In enterprise GitHub migration initiatives, organizations often need to migrate hundreds or thousands of repositories and CI/CD workflows scattered across legacy VCS platforms (e.g., Subversion / SVN, Bitbucket Cloud, Bitbucket Data Center / Server) and CI/CD controllers (e.g., Jenkins). These migrations present critical operational challenges:

- **Lack of Central Visibility Across Four Key Dimensions**:
  1. **Repositories & Stacks**: Undocumented repositories, heterogeneous directory structures (multi-project SVN, flat trees), and unidentified technology stacks.
  2. **CI/CD Pipelines**: Deeply nested Jenkins job folders, disparate pipeline archetypes (Declarative, Scripted, Multibranch, Freestyle), and unmapped repository linkages.
  3. **Access Topology & RBAC**: Diverse permission models (SVN `authz` paths, Bitbucket project/repo group permissions) that must be mapped to GitHub Organization Teams and normalized roles (`Admin`, `Maintain`, `Write`, `Triage`, `Read`).
  4. **Branch Governance & Policies**: Branch protection rules, minimum approval requirements, and required build checks in source platforms that must be translated into GitHub Rulesets.
- **Tracking Migration Progress Across Lifecycle States**: Migrations are iterative, phased operations rather than instantaneous cutovers. Repositories, workflows, and governance items transition through progressive lifecycle stages:
  1. `Aguardando Migração` (*Waiting*): Discovered in the legacy system and queued for migration.
  2. `Migrando (Ativos em Ambas)` (*Active in Both*): Synchronized or mirrored to GitHub / GitHub Actions; active development or verification occurs in both systems during the transition window.
  3. `Migrados (Somente GitHub)` (*Migrated*): Migration complete and verified; the legacy origin repository or Jenkins job is deactivated or archived.
  4. `Ignorado` (*Skipped*): Deprecated, empty, or obsolete codebases and jobs explicitly excluded from migration.
- **Keeping the Inventory Continuously Up to Date**: Without automation, static tracking sheets fall out of sync immediately. Migration teams need a live, automated inventory connected directly into their migration pipelines to update statuses, record exact migration and deactivation dates, generate monthly cohorts, and provide executive visibility through real-time analytics.

---

## Two Core Modes of Operation

The project is structured around two distinct operational modes that cover the entire migration lifecycle:

```mermaid
flowchart TD
    subgraph Mode1["Mode 1: Building the Inventory (CLI Discovery)"]
        direction TB
        SVN["Subversion (SVN)"] -->|"scrape svn"| SVN_R["Repo Scraper"]
        SVN -->|"scrape svn-teams"| SVN_T["Team Scraper (authz)"]

        JK["Jenkins Controller"] -->|"scrape jenkins"| JK_P["Pipeline Scraper"]

        BB["Bitbucket Server / DC"] -->|"scrape bitbucket"| BB_R["Repo Scraper"]
        BB -->|"scrape bitbucket-policies"| BB_POL["Policy Scraper"]
        BB -->|"scrape bitbucket-teams"| BB_T["Team Scraper (RBAC)"]

        BBC["Bitbucket Cloud (REST 2.0)"] -->|"scrape bitbucket-cloud"| BBC_R["Repo Scraper (3-Tier)"]
        BBC -->|"scrape bitbucket-cloud-policies"| BBC_POL["Policy Scraper (Native)"]
        BBC -->|"scrape bitbucket-cloud-teams"| BBC_T["Team Scraper (Groups)"]

        SVN_R -->|"Seed / Register"| TAB_INV[("Google Sheets: Inventario")]
        BB_R -->|"Seed / Register"| TAB_INV
        BBC_R -->|"Seed / Register"| TAB_INV
        JK_P -->|"Seed / Register"| TAB_WF[("Google Sheets: Workflows")]
        SVN_T -->|"Seed / Register"| TAB_TOP[("Google Sheets: Topology")]
        BB_T -->|"Seed / Register"| TAB_TOP
        BBC_T -->|"Seed / Register"| TAB_TOP
        BB_POL -->|"Seed / Register"| TAB_POL[("Google Sheets: Policies")]
        BBC_POL -->|"Seed / Register"| TAB_POL[("Google Sheets: Policies")]
    end

    subgraph Mode2["Mode 2: Updating the Inventory (Embedded Library)"]
        direction TB
        MIG["Migration Runner / Automation Pipelines"] -->|"Inventory.update_progress()"| TAB_INV
        MIG -->|"PipelineInventory.update_progress()"| TAB_WF
        MIG -->|"PolicyInventory.update_progress()"| TAB_POL
        MIG -->|"TeamInventory.update_progress()"| TAB_TOP
        TAB_INV -->|"Consolidated KPIs"| DASH["Executive Analytics Dashboard"]
    end
```

### 1. Building the Inventory (Discovery & Scraper Mode)
- **Form**: Command-Line Interface (`gh-migration-inventory scrape <platform>`).
- **Role**:
  - **Repositories (`scrape svn`, `scrape bitbucket`)**: Discovers repositories, inspects structures, detects technology stacks (Java, Python, TypeScript/Node, C#/.NET Core, Bash, Terraform), extracts last commit dates, and seeds the `Inventario` tab.
  - **Workflows (`scrape jenkins`)**: Traverses Jenkins controllers, classifies pipeline archetypes, maps SCM URLs and SCMSource attributes to extract discrete project and repository relationships, checks build staleness, and seeds the `Workflows` tab.
  - **Team Topology (`scrape svn-teams`, `scrape bitbucket-teams`)**: Parses SVN `authz` or Bitbucket project/repo group permissions, resolves distinct project and repository scopes, normalizes roles into GitHub equivalents, tallies member counts without PII sprawl, and seeds the `Topology` tab.
  - **Branch Policies (`scrape bitbucket-policies`)**: Discovers push restrictions and PR merge checks (approvals, builds, comment resolution), formats canonical `repo:{project}/{repo}` scopes and distinct project/repository fields, and seeds the `Policies` tab.
- **Idempotency**: Discovery operations are non-destructive—newly discovered items are inserted, while existing records strictly preserve their migration status and historical timestamps.

### 2. Updating and Querying the Inventory (Lifecycle Tracking & Relational Graph)
- **Form**: Python library (`gh_migration_inventory_manager`) embedded directly into migration pipelines, GitHub Actions workflows, Jenkins jobs, or orchestration scripts.
- **Role**:
  - Programmatically advances statuses as migration milestones complete (`waitting` → `active_in_both` → `migrated`) via [`Inventory`](src/gh_migration_inventory_manager/inventory.py), [`PipelineInventory`](src/gh_migration_inventory_manager/inventory.py), [`PolicyInventory`](src/gh_migration_inventory_manager/inventory.py), and [`TeamInventory`](src/gh_migration_inventory_manager/inventory.py). Automatically manages timestamps (`Data de Migração (GitHub)`, `Data de Desativação (Origem)`) and calculates the cohort month (`Mês de Migração`).
  - Provides rich collection and relational query APIs across all inventory dimensions (`get_all_*`, `get_*_for_project`, `get_*_for_repository`).
  - Synthesizes cross-tab dependencies into unified repository and project profiles via [`InventoryGraph`](src/gh_migration_inventory_manager/inventory.py).

---

## Getting Started

### 1. Prerequisites
- Python `>= 3.10`
- [Poetry](https://python-poetry.org/) `>= 2.0`
- A Google Cloud Platform (GCP) project with the Google Sheets and Drive APIs enabled.

### 2. Prepare Google Cloud Credentials
1. In the [Google Cloud Console](https://console.cloud.google.com/), enable the **Google Sheets API** and **Google Drive API**.
2. Navigate to **IAM & Admin > Service Accounts** and create a service account (e.g., `github-migration-inventory@<your-project>.iam.gserviceaccount.com`).
3. Under the **Keys** tab, click **Add Key > Create new key > JSON**.
4. Download the JSON key file and store it securely (e.g., `./gcp-key.json`).

### 3. Prepare the Google Spreadsheet

You have two flexible options to set up the spreadsheet:

#### Option A: Copy the Official Pre-Configured Template (Recommended)
1. Open the [Example Google Spreadsheet Template](https://docs.google.com/spreadsheets/d/1Z0PAjv8KK6WBrS2356gtR3VE0ulD1-8LM4DPQiG-Nkk).
2. Click **File > Make a copy** to clone it to your Google Drive.
3. Share the spreadsheet with your GCP Service Account email address (found in `client_email` within `gcp-key.json`) and grant the **Editor** role.
4. Extract the **Spreadsheet ID** from the URL:
   ```text
   https://docs.google.com/spreadsheets/d/<SPREADSHEET_ID>/edit
   ```

#### Option B: Automatic Provisioning and Schema Upgrades on a New or Existing Sheet
`gh-migration-inventory-manager` includes **automatic tab and header provisioning with transparent schema upgrades**:
1. Create a blank Google Spreadsheet (or use an existing team spreadsheet).
2. Share the spreadsheet with your GCP Service Account email and grant the **Editor** role.
3. Simply execute any scraper command with `--spreadsheet-id <ID>`. The tool will automatically create missing worksheets (`Inventario`, `Workflows`, `Topology`, or `Policies`) and initialize the exact header columns if they do not exist.
4. **Transparent Header Upgrades**: If your spreadsheet was created with earlier schema versions (e.g., 8-column `Inventario`, 12-column `Workflows`, or 7-column `Topology`/`Policies`), the engine automatically detects missing headers and upgrades row 1 in-place (adding `Branch Padrão` to `Inventario`, or `Projeto` and `Repositório` to the relational tabs) without altering or overwriting your existing migration records.
5. **Rate-Limit Resilience**: The Google Sheets client is hardened with exponential backoff and jitter, gracefully handling HTTP `429` (Quota / Rate Limit Exceeded) and `5xx` transient server errors during high-volume synchronizations.

---

## Spreadsheet Structure & Schemas

The spreadsheet serves as the single source of truth across four structured relational tabs:

### 1. `Inventario` (Repositories & Stacks — 9 Columns)
Populated by `scrape svn`, `scrape bitbucket`, and `scrape bitbucket-cloud`:
- `Projeto`: Project or workspace grouping key.
- `Nome do Repositório`: Repository slug or component identifier.
- `Tecnologia`: Detected technology stack (e.g., `Java`, `Python`, `TypeScript`, `C#`, `Terraform`, `Bash`).
- `Data do Último Commit`: UTC timestamp or formatted date of the latest commit on the source platform.
- `Data de Migração (GitHub)`: Date when the repository was migrated to GitHub.
- `Data de Desativação (Origem)`: Date when the legacy origin repository was deactivated.
- `Status da Migração`: Current lifecycle state (`Aguardando Migração`, `Migrando (Ativos em Ambas)`, `Migrados (Somente GitHub)`, `Ignorado`).
- `Mês de Migração`: Cohort month string (e.g., `Novembro/2026`).
- `Branch Padrão`: Default branch name of the source repository (e.g., `main`, `master`, `develop`, `trunk`; blank when unavailable or for empty repositories).

### 2. `Workflows` (CI/CD Pipelines — 14 Columns)
Populated by `scrape jenkins`:
- `ID do Workflow`: Full job path/identifier (e.g., `services/payment/payment-service-build`).
- `Plataforma`: CI/CD platform (`jenkins`, `gitlab`, `azure_devops`, `github_actions`).
- `Tipo de Pipeline`: Classification (`declarative`, `scripted`, `multibranch`, `freestyle`, `matrix`).
- `Repositório Associado`: Formatted repository association (`<project>/<repo>` or `<repo>`).
- `URL do Repositório`: Git or SVN clone/remote URL for the repository.
- `Caminho do Workflow`: Path to workflow file in repository (e.g., `Jenkinsfile`).
- `Componentes Compartilhados`: Referenced shared libraries, templates, or reusable workflows.
- `Ambiente de Execução`: Runner labels, agent labels, or node pool demands.
- `Branch Padrão`: Target or default branch configured for the job (e.g., `main`).
- `Último Build`: Formatted date/timestamp of the most recent build execution.
- `Status do Último Build`: Outcome of the most recent build (`SUCCESS`, `FAILURE`, `UNSTABLE`).
- `Status da Migração`: Current lifecycle state (`Aguardando Migração`, `Migrando (Ativos em Ambas)`, etc.).
- `Projeto`: Normalized project key, organization, or workspace grouping extracted from SCM URLs, SCMSource, or inline pipeline steps.
- `Repositório`: Distinct repository slug or component identifier linked to the pipeline (empty for standalone/utility jobs without SCM associations).

### 3. `Topology` (Team Permissions & RBAC — 9 Columns)
Populated by `scrape svn-teams` and `scrape bitbucket-teams`:
- `Nome do Time`: Original team or group identifier from source.
- `Slug do Time`: GitHub-compatible lowercase hyphenated slug (e.g., `core-devs`).
- `Contagem de Membros`: Total active member count (aggregated to eliminate PII sprawl).
- `Repositório / Projeto`: Raw target repository path or project scope (`*` for global).
- `Papel Normalizado (GitHub)`: Normalized GitHub role (`Admin`, `Maintain`, `Write`, `Triage`, `Read`).
- `Papel de Origem`: Raw platform role or permission string (e.g., `PROJECT_ADMIN`, `rw`).
- `Status da Migração`: Current lifecycle state.
- `Projeto`: Extracted origin project key, workspace, or top-level SVN repository/directory name.
- `Repositório`: Specific repository slug (or sub-directory in SVN) for repository-scoped permissions (empty for project-wide or global permissions).

### 4. `Policies` (Branch Governance & Merge Checks — 9 Columns)
Populated by `scrape bitbucket-policies`:
- `Escopo da Política`: Canonical scope identifier: `project:<KEY>` for project-wide governance or canonical `repo:<KEY>/<SLUG>` for repository-specific rules (with backwards-compatible fallback support for legacy un-namespaced `repo:<SLUG>` or `global`).
- `Padrão de Ref / Branch`: Target branch pattern (e.g., `refs/heads/main`, `release/*`).
- `Tipo de Regra (GitHub)`: Normalized rule archetype (`RequirePullRequest`, `RequireStatusChecks`, `PreventBranchDeletion`, `BlockForcePush`, `RequireLinearHistory`, `RequireSignedCommits`, `RepositorySetting`, `NoOp`, `Unsupported`, `Unmapped`).

  Non-rule classification behavior:

  | Rule Type | Meaning | Scraper Logging | `Parâmetros da Regra` | Expected Downstream Behavior |
  | :--- | :--- | :--- | :--- | :--- |
  | **`NoOp`** | Known source platform restriction already covered by GitHub defaults (e.g., Bitbucket Cloud `enforce_merge_checks`, covered by GitHub Rulesets' default `enforcement: "active"`). | `DEBUG` (no warning noise) | Structured context (e.g., `enforcement: active; origin_kind: enforce_merge_checks`). | Skip cleanly without creating an extra ruleset rule or warning; row remains in `Policies` for auditability. |
  | **`Unsupported`** | Known source platform restriction with **no 1-to-1 equivalent in GitHub Rulesets** (e.g., Bitbucket Cloud `reset_pullrequest_changes_requested_on_change`). | `WARNING` | `origin_kind`, `github_equivalent: none`, and actionable `migration_note`. | Cannot be automated; surface the `migration_note` for manual follow-up or review. |
  | **`Unmapped`** | Unknown/unrecognized source platform restriction kind or unsupported parameter value (e.g., `require_commits_behind` with `value > 0`). | `WARNING` (for unsupported values) / silent fallback | `unmapped_kind` (and `value` when present). | Signals a mapping gap requiring investigation or new scraper support. |
- `Parâmetros da Regra`: Canonical sorted semicolon-delimited `key: value` parameters (e.g., `contexts: ci/build, ci/test; min_successful_builds: 1; strict_required_status_checks_policy: true`).

  **`RequireStatusChecks` Job/Context Mapping**:

  GitHub Repository Rulesets require at least one status check `context` name inside `parameters.required_status_checks`. Because source platforms such as Bitbucket Cloud (`require_passing_builds_to_merge`, `require_commits_behind`) do not expose specific check names in branch restriction payloads, job/context names are mapped using the following canonical schema and precedence:

  | Parameter Key | Format | Description |
  | :--- | :--- | :--- |
  | `contexts` | Comma-separated strings (e.g. `ci/build, ci/test`) | Canonical list of required status check context/job names. Sequence values (`list`, `tuple`, `set`) passed to `format_rule_parameters()` are serialized into this format automatically. (`required_status_checks` is also accepted as a backwards-compatible read alias by `extract_status_check_contexts()`.) |
  | `min_successful_builds` | Integer (e.g. `1`) | Minimum passing builds required from the source platform. |
  | `strict_required_status_checks_policy` | Boolean (`true`/`false`) | Strict up-to-date branch requirement (e.g. Bitbucket Cloud `require_commits_behind == 0`). |

  Resolution precedence when correlating jobs via `InventoryGraph.enrich_status_check_policies(project_slug, repo_slug)`:
  1. **Manual spreadsheet curation (or explicit scraper output)**: If `contexts` (or `required_status_checks`) is already populated in `Parâmetros da Regra`, it is always preserved as-is.
  2. **Automatic `Workflows` tab correlation**: If `contexts` is missing on a `RequireStatusChecks` policy, `enrich_status_check_policies()` collects all `PipelineRecord.workflow_id` values correlated to the repository, deduplicates and sorts them, and merges them into `contexts` on a new `PolicyRecord` copy (without mutating the original record).
  3. **No correlated pipelines**: If no pipelines are linked to the repository, `rule_parameters` is left unchanged so downstream consumers can skip or log a warning.

  Downstream migration tools can use `parse_rule_parameters(policy.rule_parameters)` and `extract_status_check_contexts(policy.rule_parameters)` to reliably translate `RequireStatusChecks` rows into GitHub Ruleset `required_status_checks` payloads.
- `Slugs de Times de Bypass`: Comma-separated list of GitHub team slugs exempted from restrictions.
- `Política de Origem (Raw)`: Raw Bitbucket restriction or merge check payload.
- `Status da Migração`: Current lifecycle state.
- `Projeto`: Origin project key or workspace slug.
- `Repositório`: Target repository slug for repository-scoped policies (empty for project-level policies).

### 5. `Analytics`
Consolidated executive dashboard with real-time charts:
- Inactive repository indicators (*Sem Commit há > 1 Ano*, *Sem Commit há > 6 Meses*).
- Migration status distribution pie/bar charts.
- Monthly cohort migration velocity.

---

## Platform Extraction Guides (CLI Discovery)

Discover remote repositories, pipelines, teams, and branch rules and synchronize them directly to Google Sheets:

### 1. Subversion (SVN)

#### A. SVN Repositories (`scrape svn`)
Scans SVN repositories or server directories, detects layouts (`standard`, `multi_project`, `flat`, `collection`), and detects root manifest stacks.
```bash
poetry run gh-migration-inventory scrape svn \
  --url https://svn.internal.company.com/svn/core-apps \
  --username "$SVN_USER" \
  --password "$SVN_PASSWORD" \
  --organization "Engineering" \
  --spreadsheet-id "$SPREADSHEET_ID" \
  --credentials-path "./gcp-key.json" \
  --sheet-name "Inventario"
```

#### B. SVN Team Topology (`scrape svn-teams`)
Parses SVN `authz` access files from a local file or remote WebDAV URL. It automatically parses repository paths and directory scopes (e.g. `[repo:/path]` or `[/path]`) into distinct `project` and `repository` fields, normalizes permissions to GitHub equivalents, and synchronizes into the `Topology` tab.
```bash
# Using a local authz file:
poetry run gh-migration-inventory scrape svn-teams \
  --authz-path /path/to/subversion-access.file \
  --spreadsheet-id "$SPREADSHEET_ID" \
  --credentials-path "./gcp-key.json"

# Or using a remote HTTP/WebDAV URL:
poetry run gh-migration-inventory scrape svn-teams \
  --authz-url https://svn.internal.company.com/svn/core-apps/trunk/authz \
  --username "$SVN_USER" \
  --password "$SVN_PASSWORD" \
  --spreadsheet-id "$SPREADSHEET_ID" \
  --credentials-path "./gcp-key.json"
```

---

### 2. Jenkins CI/CD

#### Jenkins Pipelines (`scrape jenkins`)
Recursively traverses Jenkins folders, classifies pipeline archetypes, checks build staleness, and seeds the `Workflows` tab. It features **multi-layer SCM resolution** to correlate pipelines with repositories:
- **SCM URL Resolution**: Extracts repository and project slugs from Git/SVN URLs (Bitbucket Server HTTP/browse/SSH, GitHub, GitLab nested subgroups, SVN multi-project layouts).
- **SCMSource Introspection**: Inspects Multibranch Pipelines and Organization Folders for `projectKey`, `repositorySlug`, `repoOwner`, and `repository` properties.
- **Inline Script Fallback**: Analyzes scripted and declarative pipeline definitions for embedded `git` and `checkout` steps.
- **Standalone Job Classification**: Classifies utility, trigger, or system jobs without SCM linkages with `repository=None` and empty project.
```bash
poetry run gh-migration-inventory scrape jenkins \
  --url https://jenkins.internal.company.com \
  --username "$JENKINS_USER" \
  --password "$JENKINS_API_TOKEN" \
  --tree-depth 5 \
  --staleness-days 180 \
  --page-size 250 \
  --spreadsheet-id "$SPREADSHEET_ID" \
  --credentials-path "./gcp-key.json"
```

---

### 3. Bitbucket Server / Data Center

Works with on-premise **Bitbucket Server / Data Center** (`https://bitbucket.corp.local`).

#### A. Bitbucket Server Repositories (`scrape bitbucket`)
Discovers repositories, clones, default branches, recent commit timestamps, and manifest technology stacks. Synchronizes into the `Inventario` tab.
```bash
poetry run gh-migration-inventory scrape bitbucket \
  --url https://bitbucket.corp.local \
  --token "$BITBUCKET_PAT" \
  --project-key "CORE" \
  --spreadsheet-id "$SPREADSHEET_ID" \
  --credentials-path "./gcp-key.json"
```

#### B. Bitbucket Server Branch Policies (`scrape bitbucket-policies`)
Discovers branch restrictions and pull request merge checks into the `Policies` tab.
```bash
poetry run gh-migration-inventory scrape bitbucket-policies \
  --url https://bitbucket.corp.local \
  --token "$BITBUCKET_PAT" \
  --project-key "CORE" \
  --repo-slug "payment-service" \
  --spreadsheet-id "$SPREADSHEET_ID" \
  --credentials-path "./gcp-key.json"
```

#### C. Bitbucket Server Teams (`scrape bitbucket-teams`)
Discovers group permissions and synchronizes into the `Topology` tab.
```bash
poetry run gh-migration-inventory scrape bitbucket-teams \
  --url https://bitbucket.corp.local \
  --token "$BITBUCKET_PAT" \
  --project-key "CORE" \
  --include-repo-level \
  --spreadsheet-id "$SPREADSHEET_ID" \
  --credentials-path "./gcp-key.json"
```

---

### 4. Bitbucket Cloud (REST 2.0 Native)

Dedicated scraping capability for **Bitbucket Cloud** (`https://bitbucket.org`) supporting full 3-tier hierarchy (`Workspace` $\rightarrow$ `Project` $\rightarrow$ `Repository`), native REST 2.0 cursor pagination, and branch governance.

> [!TIP]
> **HTTP Optimization via `--workspace` / `-w`**: Specifying `--workspace <slug>` directly from the CLI bypasses the `GET /2.0/workspaces` network round-trip, immediately targeting the workspace's resources and enabling seamless operation with Workspace Access Tokens (WAT).

#### A. Bitbucket Cloud Repositories (`scrape bitbucket-cloud`)
Discovers repositories, accurately preserves true project keys (`repo.project.key`), workspace affiliation, clone URLs, commit dates, and stacks.
```bash
# Using Atlassian Account email + App Password:
poetry run gh-migration-inventory scrape bitbucket-cloud \
  --workspace "my-corp-workspace" \
  --username "developer@corp.com" \
  --app-password "$BITBUCKET_APP_PASSWORD" \
  --project "CORE" \
  --spreadsheet-id "$SPREADSHEET_ID" \
  --credentials-path "./gcp-key.json"

# Using a Workspace Access Token (WAT) or Bearer token:
poetry run gh-migration-inventory scrape bitbucket-cloud \
  --workspace "my-corp-workspace" \
  --token "$BITBUCKET_CLOUD_TOKEN" \
  --spreadsheet-id "$SPREADSHEET_ID" \
  --credentials-path "./gcp-key.json"
```

#### B. Bitbucket Cloud Branch Governance (`scrape bitbucket-cloud-policies`)
Discovers branch restrictions via `/2.0/.../branch-restrictions` and maps to canonical GitHub Rulesets (`RequirePullRequest`, `RequireStatusChecks`, `PreventBranchDeletion`, `BlockForcePush`, `RepositorySetting`). Known restrictions already covered by GitHub defaults (such as `enforce_merge_checks`, covered by default `enforcement: "active"`) are emitted as `NoOp`; known restrictions without a GitHub Ruleset equivalent (such as `reset_pullrequest_changes_requested_on_change`) are emitted as `Unsupported` with a `migration_note` in `Parâmetros da Regra`; unknown restriction kinds or unsupported parameter values fall back to `Unmapped`.
```bash
poetry run gh-migration-inventory scrape bitbucket-cloud-policies \
  --workspace "my-corp-workspace" \
  --token "$BITBUCKET_CLOUD_TOKEN" \
  --project "CORE" \
  --repo "payment-api" \
  --spreadsheet-id "$SPREADSHEET_ID" \
  --credentials-path "./gcp-key.json"
```

#### C. Bitbucket Cloud Team Topology (`scrape bitbucket-cloud-teams`)
Discovers workspace-level and repository-level group permissions via `/permissions-config/groups` into the `Topology` tab.
```bash
poetry run gh-migration-inventory scrape bitbucket-cloud-teams \
  --workspace "my-corp-workspace" \
  --token "$BITBUCKET_CLOUD_TOKEN" \
  --include-repo-level \
  --spreadsheet-id "$SPREADSHEET_ID" \
  --credentials-path "./gcp-key.json"
```

---

## Scraper CLI Options Reference

```bash
gh-migration-inventory scrape <platform> [OPTIONS]
```

### Shared Synchronization Options (All Scrapers)

| Option | Default | Description |
| :--- | :--- | :--- |
| `--spreadsheet-id <ID>` | *(Required)* | Google Spreadsheet ID |
| `--credentials-path <PATH>` | *(Required)* | Path to GCP Service Account JSON key file (`gcp-key.json`) |
| `--sheet-name <NAME>` | Platform Default | Target worksheet/tab (`Inventario`, `Workflows`, `Topology`, `Policies`) |
| `--initial-status <STATUS>` | `waitting` | Initial status for newly discovered items (`waitting`, `waiting`, `active_in_both`, `migrated`, `skipped`) |

### Subversion Options (`scrape svn` & `scrape svn-teams`)

| Subcommand | Option | Default | Description |
| :--- | :--- | :--- | :--- |
| `svn` | `--url <URL>` | *(Required)* | SVN repository or server URL (`http://` or `https://`) |
| `svn` | `--layout <TYPE>` | `auto` | Repository layout: `auto`, `standard`, `multi_project`, `flat`, `collection` |
| `svn` | `--organization <ORG>` | — | Organization tag for discovered repositories |
| `svn` | `--project <NAME>` | — | Project name override for discovered repositories |
| `svn` | `--username <USER>` | — | HTTP Basic username |
| `svn` | `--password <PASS>` | — | HTTP Basic password |
| `svn` | `--token <TOKEN>` | — | HTTP Bearer token |
| `svn-teams` | `--authz-path <PATH>` | — | Path to local SVN `authz` configuration file |
| `svn-teams` | `--authz-url <URL>` | — | Remote SVN `authz` configuration HTTP/WebDAV URL |
| `svn-teams` | `--username <USER>` | — | HTTP Basic username for remote authz URL |
| `svn-teams` | `--password <PASS>` | — | HTTP Basic password for remote authz URL |
| `svn-teams` | `--token <TOKEN>` | — | HTTP Bearer token for remote authz URL |

### Jenkins Options (`scrape jenkins`)

| Option | Default | Description |
| :--- | :--- | :--- |
| `--url <URL>` | *(Required)* | Jenkins controller base URL (`http://` or `https://`) |
| `--username <USER>` | — | Jenkins authentication username |
| `--password <PASS>` | — | Jenkins authentication password or API token |
| `--token <TOKEN>` | — | Jenkins API token or Bearer token |
| `--tree-depth <N>` | `5` | Maximum recursion depth for nested folder hierarchies |
| `--staleness-days <DAYS>` | `180` | Age threshold in days to flag/decommission inactive jobs |
| `--page-size <N>` | `250` | Maximum number of jobs fetched per page in folder queries |

### Bitbucket Options (`scrape bitbucket`, `scrape bitbucket-policies`, `scrape bitbucket-teams`)

| Subcommand | Option | Default | Description |
| :--- | :--- | :--- | :--- |
| `bitbucket` | `--url <URL>` | *(Required)* | Bitbucket Server/DC base URL or Cloud API base URL |
| `bitbucket` | `--project-key <KEY>`| — | Project key (DC) or Workspace slug (Cloud). Scrapes all if omitted |
| `bitbucket` | `--token <TOKEN>` | — | Personal Access Token (PAT) or Bearer token |
| `bitbucket` | `--username <USER>` | — | Basic auth username (Atlassian email for Cloud) |
| `bitbucket` | `--password <PASS>` | — | Basic auth password (App Password for Cloud) |
| `bitbucket` | `--organization <ORG>`| — | Organization tag override for discovered repositories |
| `bitbucket` | `--include-archived` | `false` | Include archived repositories |
| `bitbucket` | `--page-size <N>` | `100` | Pagination page size |
| `bitbucket` | `--timeout <SEC>` | `15.0` | HTTP request timeout |
| `bitbucket-policies` | `--url <URL>` | *(Required)* | Bitbucket Server/DC base URL or Cloud API base URL |
| `bitbucket-policies` | `--project-key <KEY>`| *(Required)* | Bitbucket project key (DC) or workspace (Cloud) |
| `bitbucket-policies` | `--repo-slug <SLUG>` | — | Target repository slug (scrapes project-level rules if omitted) |
| `bitbucket-policies` | `--token / --user` | — | Auth credentials |
| `bitbucket-teams` | `--url <URL>` | *(Required)* | Bitbucket Server/DC base URL or Cloud API base URL |
| `bitbucket-teams` | `--project-key <KEY>`| — | Optional project key filter (scrapes all projects if omitted) |
| `bitbucket-teams` | `--repo-slug <SLUG>` | — | Optional repository slug filter |
| `bitbucket-teams` | `--include-repo-level`| `true` | Scrape repository-specific group permissions in addition to project |
| `bitbucket-teams` | `--token / --user` | — | Auth credentials |

---

## Updating and Querying the Inventory (Embedded Python Library)

Embed [`gh_migration_inventory_manager`](src/gh_migration_inventory_manager) into migration pipelines, GitHub Actions workflows, or orchestration scripts to programmatically transition items across lifecycle states, perform relational queries, and synthesize unified migration graphs.

### Migration Status Lifecycle & Automated Timestamps

| Transition Status | Spreadsheet Label | Automatic Timestamp Behavior |
| :--- | :--- | :--- |
| `MigrationStatus.WAITTING` (`"waitting"`) | `Aguardando Migração` | Initial discovery state; timestamps remain empty. |
| `MigrationStatus.ACTIVE_IN_BOTH` (`"active_in_both"`) | `Migrando (Ativos em Ambas)` | Sets `Data de Migração (GitHub)` to current UTC date and sets `Mês de Migração` (e.g. `Novembro/2026`). |
| `MigrationStatus.MIGRATED` (`"migrated"`) | `Migrados (Somente GitHub)` | Sets `Data de Desativação (Origem)` to current UTC date. Also sets migration date if missing. |
| `MigrationStatus.SKIPPED` (`"skipped"`) | `Ignorado` | Clears migration timestamps. |

### Data Structures & Models Reference

The library provides structured dataclasses representing discrete records in each sheet:

| Model / Dataclass | Target Tab | Key Fields & Relational Attributes |
| :--- | :--- | :--- |
| [`InventoryRecord`](src/gh_migration_inventory_manager/inventory.py) | `Inventario` | `name`, `project`, `stack`, `last_commit`, `gh_migration`, `origin_deactivation`, `migration_status`, `migration_month` |
| [`PipelineRecord`](src/gh_migration_inventory_manager/inventory.py) | `Workflows` | `workflow_id`, `platform`, `pipeline_type`, `repository_association`, `repository_url`, `file_path`, `shared_components`, `execution_environment`, `branch`, `last_build`, `last_status`, `migration_status`, `project`, `repository` |
| [`TeamRecord`](src/gh_migration_inventory_manager/inventory.py) | `Topology` | `team_name`, `team_slug`, `member_count`, `target_repo_or_project`, `normalized_role`, `origin_role`, `migration_status`, `project`, `repository` |
| [`PolicyRecord`](src/gh_migration_inventory_manager/inventory.py) | `Policies` | `policy_scope`, `target_ref_pattern`, `normalized_rule_type`, `rule_parameters`, `bypass_team_slugs`, `origin_raw_policy`, `migration_status`, `project`, `repository` |

#### Relational Synthesis Profiles
- [`CorrelatedRepositoryProfile`](src/gh_migration_inventory_manager/inventory.py): Aggregated view for a single repository (`project_slug`, `repo_slug`), containing its `repository` record, `pipelines`, `teams`, and `effective_policies` (which automatically consolidates repository-specific, project-inherited, and global rules).
- [`CorrelatedProjectProfile`](src/gh_migration_inventory_manager/inventory.py): Aggregated view for an entire project (`project_slug`), containing all project `repositories`, `project_policies`, `pipelines`, and `teams`.
- [`InventoryGraph`](src/gh_migration_inventory_manager/inventory.py): In-memory relational synthesis engine that connects records across all four tabs. Can be instantiated with zero I/O via `InventoryGraph.from_records(...)` or concurrently from live sheets via `InventoryGraph.from_inventories(...)`.

### Collection & Relational Query APIs

Each inventory manager supports high-level query methods to inspect records without manual spreadsheet lookups:

- **[`Inventory`](src/gh_migration_inventory_manager/inventory.py)**:
  - `get_repository(name: str) -> InventoryRecord | None`
  - `get_all_repositories() -> list[InventoryRecord]`
  - `get_repositories_for_project(project_slug: str) -> list[InventoryRecord]`
- **[`PipelineInventory`](src/gh_migration_inventory_manager/inventory.py)**:
  - `get_pipeline(workflow_id: str) -> PipelineRecord | None`
  - `get_all_pipelines() -> list[PipelineRecord]`
  - `get_pipelines_for_project(project_slug: str) -> list[PipelineRecord]`
  - `get_pipelines_for_repository(repo_slug: str, project_slug: str | None = None) -> list[PipelineRecord]`
- **[`TeamInventory`](src/gh_migration_inventory_manager/inventory.py)**:
  - `get_team_permission(team_slug: str, target_repo_or_project: str, normalized_role: str | None = None) -> TeamRecord | None`
  - `get_all_teams() -> list[TeamRecord]`
  - `get_teams_for_project(project_slug: str) -> list[TeamRecord]`
  - `get_teams_for_repository(repo_slug: str, project_slug: str | None = None, include_inherited: bool = True) -> list[TeamRecord]`
- **[`PolicyInventory`](src/gh_migration_inventory_manager/inventory.py)**:
  - `get_policy(policy_scope: str, target_ref_pattern: str, normalized_rule_type: str) -> PolicyRecord | None`
  - `get_all_policies() -> list[PolicyRecord]`
  - `get_policies_for_project(project_slug: str) -> list[PolicyRecord]`
  - `get_policies_for_repository(repo_slug: str, project_slug: str | None = None, include_inherited: bool = True) -> list[PolicyRecord]`
- **[`Spreadsheet`](src/gh_migration_inventory_manager/google.py)**:
  - `ensure_all_tabs() -> None`: Provisions missing tabs and upgrades existing row 1 headers across all four canonical sheets (`Inventario`, `Workflows`, `Topology`, `Policies`).

### In-Memory Read Cache (`use_cache=True`)

By default (`use_cache=False`), every lookup (`get_repository`, `update_progress`, `find_by`, `get_all_rows`) issues a live `spreadsheets().values().get(...)` request to the Google Sheets API. For migration waves or batch workflows that read and update many items in a single run, you can opt in to an in-memory row cache:

```python
from gh_migration_inventory_manager import (
    Inventory,
    MigrationStatus,
    PolicyInventory,
)

repo_inv = Inventory(
    spreadsheet_id="1Z0PAjv8KK6WBrS2356gtR3VE0ulD1-8LM4DPQiG-Nkk",
    credentials_path="gcp-key.json",
    use_cache=True,
)
policy_inv = PolicyInventory(
    spreadsheet_id="1Z0PAjv8KK6WBrS2356gtR3VE0ulD1-8LM4DPQiG-Nkk",
    credentials_path="gcp-key.json",
    use_cache=True,
)

# 1st read on Inventario -> 1 API GET (populates Inventario cache)
repo = repo_inv.get_repository("payment-service", project="CORE")

# 1st read on Policies -> 1 API GET (Policies tab is cold, fetches live data & caches it)
policies = policy_inv.get_policies_for_repository("CORE", "payment-service")

# Subsequent lookups and write-through updates -> 0 extra API GETs
repo_inv.update_progress(
    "payment-service", MigrationStatus.ACTIVE_IN_BOTH, project="CORE"
)
updated = repo_inv.get_repository("payment-service", project="CORE")  # cache hit

# Explicitly clear the cache if external edits occurred in the spreadsheet
repo_inv.invalidate_cache()
```

**How it works:**
- **Opt-in by default (`use_cache=False`)**: Available on `Spreadsheet`, `Inventory`, `PipelineInventory`, `TeamInventory`, and `PolicyInventory`. Existing live-read behavior is preserved unless explicitly enabled.
- **Lazy, per-tab caching (cold vs. empty)**: Each tab (`Inventario`, `Workflows`, `Topology`, `Policies`) is cached independently on its own first read. Reading repositories only caches `Inventario` — subsequent reads on `Policies`, `Topology`, or `Workflows` still fetch their own tab from Google Sheets rather than returning empty results.
- **Write-through consistency**: `add`, `batch_add`, `update_row`, `batch_update_rows`, `clear_row`, and `clear_tab` update the cache immediately (including tracking newly assigned `row_index` values). If a write fails or returns an unparseable range, the affected tab's cache is automatically invalidated so the next read fetches fresh data.
- **Thread safety**: Cache access and inventory read-modify-write operations are guarded with re-entrant locks (`threading.RLock`), allowing an inventory instance to be safely shared across worker threads.
- **Diagnostics (`DEBUG` logging)**: Cache hits, misses, write-through updates, and invalidations are logged at `DEBUG` level under `gh_migration_inventory_manager.google`.

### Python Library Usage Example

```python
from gh_migration_inventory_manager import (
    Credentials,
    Inventory,
    InventoryGraph,
    MigrationStatus,
    PipelineInventory,
    PolicyInventory,
    Spreadsheet,
    TeamInventory,
)

# 1. Initialize credentials and spreadsheet client
credentials = Credentials(credentials_path="gcp-key.json")
spreadsheet = Spreadsheet(
    id="1Z0PAjv8KK6WBrS2356gtR3VE0ulD1-8LM4DPQiG-Nkk",
    credentials=credentials,
    sheet_name="Inventario",
)

# Optional: ensure all worksheets exist and headers are up to date
spreadsheet.ensure_all_tabs()

# 2. Advance a repository's migration lifecycle
inventory = Inventory(spreadsheet=spreadsheet)

# Step A: Mark repository as mirrored / active in both systems
record = inventory.update_progress(
    repository_name="payment-service",
    status=MigrationStatus.ACTIVE_IN_BOTH,
)
print(f"Repository: {record.name}")
print(
    f"Status: {record.migration_status.to_sheet_label()}"
)  # Migrando (Ativos em Ambas)
print(f"Migration Month: {record.migration_month}")  # Novembro/2026

# Step B: Mark repository as fully migrated and origin deactivated
completed = inventory.update_progress(
    repository_name="payment-service",
    status=MigrationStatus.MIGRATED,
)
print(f"Deactivated: {completed.origin_deactivation}")

# 3. Update CI/CD Pipeline status in the Workflows tab
pipeline_inv = PipelineInventory(
    spreadsheet_id="1Z0PAjv8KK6WBrS2356gtR3VE0ulD1-8LM4DPQiG-Nkk",
    credentials_path="gcp-key.json",
    sheet_name="Workflows",
)
pipeline_inv.update_progress(
    workflow_id="services/payment/payment-service-build",
    status=MigrationStatus.MIGRATED,
)

# 4. Query relationships across inventory managers
core_repos = inventory.get_repositories_for_project("CORE")
payment_pipelines = pipeline_inv.get_pipelines_for_repository(
    repo_slug="payment-service", project_slug="CORE"
)
print(f"Found {len(payment_pipelines)} pipeline(s) for CORE/payment-service")

# 5. Build an InventoryGraph for cross-tab relational correlation
team_inv = TeamInventory(
    spreadsheet_id="1Z0PAjv8KK6WBrS2356gtR3VE0ulD1-8LM4DPQiG-Nkk",
    credentials_path="gcp-key.json",
)
policy_inv = PolicyInventory(
    spreadsheet_id="1Z0PAjv8KK6WBrS2356gtR3VE0ulD1-8LM4DPQiG-Nkk",
    credentials_path="gcp-key.json",
)

# Concurrently loads all 4 sheets into memory
graph = InventoryGraph.from_inventories(
    inventory=inventory,
    pipeline_inventory=pipeline_inv,
    policy_inventory=policy_inv,
    team_inventory=team_inv,
)

# Get unified correlated profile for a specific repository
profile = graph.get_repository_profile(project_slug="CORE", repo_slug="payment-service")
print(f"Correlated Repository: {profile.repo_slug}")
print(f"Linked Pipelines: {len(profile.pipelines)}")
print(
    f"Effective Policies (repo + project + global): {len(profile.effective_policies)}"
)
print(f"Associated Teams: {len(profile.teams)}")

# Enrich RequireStatusChecks policies with correlated workflow IDs as status check contexts
from gh_migration_inventory_manager import extract_status_check_contexts

enriched_policies = graph.enrich_status_check_policies(
    project_slug="CORE", repo_slug="payment-service"
)
for policy in enriched_policies:
    contexts = extract_status_check_contexts(policy.rule_parameters)
    if contexts:
        print(f"Required status checks for {policy.target_ref_pattern}: {contexts}")
```

> [!NOTE]
> Re-running discovery scrapers will **never** overwrite statuses or timestamps already updated by your migration pipeline. Existing records have their migration status and dates strictly preserved.

---

## Supported Platform Scrapers Summary

| Platform | Scraper Identifier | Target Sheet | Discovery Capabilities |
| :--- | :--- | :--- | :--- |
| **Subversion (SVN)** | `svn` | `Inventario` | Layout auto-detection (`standard`, `multi_project`, `flat`, `collection`), stack detection (Java, Python, TypeScript, C#, Bash, Terraform), commit timestamps. |
| **Subversion (SVN)** | `svn-teams` | `Topology` | `authz` file parsing (local or WebDAV), extracts discrete `project` and `repository` fields, group membership counts, GitHub role normalization. |
| **Jenkins CI/CD** | `jenkins` | `Workflows` | Recursive folder traversal, job classification (Declarative, Scripted, Multibranch, Freestyle), multi-layer SCM resolution (URL parsing, `SCMSource`, inline scripts) extracting distinct `project` and `repository`, build staleness filtering. |
| **Bitbucket** | `bitbucket` | `Inventario` | Cloud & DC support, clone URL resolution, default branch detection, manifest stack analysis, commit timestamps. |
| **Bitbucket** | `bitbucket-policies`| `Policies` | Branch restrictions (prevent deletion, fast-forward only, read-only) and PR merge checks, canonical `repo:{project}/{repo}` scopes, distinct `project` and `repository` fields. |
| **Bitbucket** | `bitbucket-teams` | `Topology` | Project & repository group permissions, extracts distinct `project` and `repository` fields, role normalization (`Admin`, `Write`, `Read`), member count aggregation. |

---

## Installation & Setup

### Prerequisites
- Python `>= 3.10`
- [Poetry](https://python-poetry.org/) `>= 2.0`

### 1. Install Dependencies
```bash
git clone git@github.com:ilegra/gh-migration-inventory-manager.git
cd gh-migration-inventory-manager

poetry install --with dev
```

### 2. Set Up Pre-Commit Hooks
```bash
poetry run pre-commit install
poetry run pre-commit run --all-files
```

---

## Running Quality Checks & Tests

```bash
# Linting & Formatting Check
poetry run ruff check src tests
poetry run ruff format --check src tests

# Static Type Checking
poetry run mypy src tests

# Security Scanning
poetry run bandit -r src

# Unit Tests (Fast & Offline)
poetry run pytest tests/unit -v

# Integration Tests (Requires local test containers & GCP credentials)
poetry run pytest tests/integration -v

# Acceptance Architectural Guards (Fast & Offline AST boundary checks)
poetry run pytest tests/acceptance/test_architectural_guards.py -v

# Acceptance Tests (Requires ACCEPTANCE_TEMPLATE_SPREADSHEET_ID,
# ACCEPTANCE_SHARED_DRIVE_ID, GCP credentials, and Docker when applicable;
# always run serially without parallel workers)
poetry run pytest -m acceptance tests/acceptance -v
```

---

## Automated CI/CD Workflows & Documentation Updates

- **`ci.yaml`**: Runs quality gates (Ruff, Mypy, Bandit, Gitleaks, Unit & Integration tests) on PRs and merges to `main`. For code-changing, non-fork PRs targeting `main`, the CI summary also requires the live acceptance suite to pass. That job uses the `copilot` environment and requires `GCP_SA_KEY`, `ACCEPTANCE_TEMPLATE_SPREADSHEET_ID`, and `ACCEPTANCE_SHARED_DRIVE_ID`; missing prerequisites, pytest failures, invalid/empty reports, test errors, and skipped tests all fail the gate. Fork PRs and non-code changes do not run live acceptance tests, and a skipped job is not reported as passed.
- **`cd.yaml`**: Automates semantic version bumping, Git tagging, wheel/tarball packaging, and GitHub Release publication.
- **Agent-Guided Implementation Phase** (`.github/agents/tech-lead.agent.md`, `.github/agents/impl-worker.agent.md`):
  - **Handoff:** When `acceptance-spec-pr.yaml` merges a `copilot/*` PR that closes an open `<!-- acceptance-sub-issue-for: #N -->` sub-issue, it auto-dispatches `implementation-setup.yaml` (manual maintenance/refactor PRs do not trigger it).
  - **Single Implementation Sub-Issue:** Tagged `<!-- impl-sub-issue-for: #N -->`; holds the Phase A technical design (Mermaid diagram(s), repository structure fit, proposed architecture/state, contract-level interfaces, intent & acceptance coverage, tradeoffs/deferred tech debt, and risks) plus the Phase B execution wave checkboxes added after approval, maintained directly by `tech-lead` via `issue_write`.
  - **Interactive Approval Gate:** `tech-lead` writes the Phase A technical design (no low-level tasks yet) with `plan:review` via `issue_write` and posts a Copilot session link via `issue-reply.yaml`, halting until approved inside the session.
  - **Delegated Execution & Incremental Checkpoints:** After approval, `tech-lead` derives the wave DAG checklist once, appends it to the sub-issue, and executes one wave per turn — delegating each task (production code plus `tests/unit/` and `tests/integration/` per `AGENTS.md` §4) to a fresh `impl-worker` sub-agent inside an isolated `.worktrees/<task-id>` (`PYTHONPATH=src`). Merged commits carry `Impl-Task: <id>` trailers so `tech-lead` reconciles checkboxes safely against `git log` on resume.
  - **PR Gate & Labels:** `impl-pr-gate.yaml` runs offline checks on intermediate wave checkpoints (keeping Draft), executes the live Green-State Gate (`scripts/implementation/verify_green_state.py`) once all tasks complete, marks the PR ready when green, and on merge closes the Implementation Sub-Issue and opens the final PR targeting `main`. Labels used: `plan:review`, `needs-human`, `acceptance:dispute`.
  - **Environment Secrets (`copilot`):** Configure `GCP_SA_KEY`, `ACCEPTANCE_TEMPLATE_SPREADSHEET_ID`, and `ACCEPTANCE_SHARED_DRIVE_ID` in the `copilot` environment for serial Tech Lead live acceptance verification (never passed to `impl-worker` sub-agents).

### Documentation & Non-Code Updates
Both CI and CD pipelines employ intelligent **path filtering** (`dorny/paths-filter`):
- Changes strictly touching documentation (`README.md`, `docs/**`, or markdown artifacts) **automatically bypass code quality checks and release jobs**.
- Updates to documentation do not bump versions or publish software releases.
- Conventional commits such as `docs: ...` or adding `[skip ci]` to your commit message can be used to explicitly communicate documentation-only updates.

---

## License

This project is licensed under the Apache 2.0 License.
