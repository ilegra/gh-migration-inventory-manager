# Agent Development & Architecture Guidelines

This document outlines key architectural principles and testing conventions to adhere to across the codebase. These guidelines apply universally to any module and file.

---

## Coding Guidelines

### 1. Project Structure & Platform Scraper Architecture

```
src/gh_migration_inventory_manager/
├── scrap.py                # Canonical domain models (Repository, Pipeline, TeamPermission, BranchPolicy, Stack) & protocols (Scraper, ScraperProvider, Authenticator)
├── converter.py            # Domain-to-inventory converters (RepositoryConverter, PipelineConverter, TeamConverter, PolicyConverter)
├── scrap_diff.py           # In-memory diff computation engine (RecordDiff, RepositoryDiffer, etc.)
├── <platform>_scrap.py     # Platform discovery adapters & transport clients (svn_scrap.py, jenkins_scrap.py, bitbucket_scrap.py, bitbucket_cloud_scrap.py)
├── inventory.py            # Migration lifecycle orchestration (Inventory, PipelineInventory, TeamInventory, PolicyInventory, InventoryGraph)
├── google.py               # Inventory persistence backend (Google Sheets: Inventario, Workflows, Topology, Policies tabs)
└── cli.py                  # Unified CLI entrypoint and platform subcommands
tests/
├── unit/                   # Fast, offline validation via client dependency injection
├── integration/            # Protocol & schema verification against external environments (Docker SVN/Jenkins/Bitbucket, Google Sheets)
└── acceptance/             # Requirement-driven end-to-end scenarios (CLI + isolated template spreadsheets)
```

- **Core Architectural Strategy**:
  - **Decoupled Source Discovery**: Scrapers act strictly as discovery adapters. They normalize external platform structures into standard domain instances (`Repository` for VCS, `Pipeline` for CI/CD, `TeamPermission` for access/topology, `BranchPolicy` for branch protection) without awareness of the spreadsheet or migration tracking logic.
  - **Two-Tier Platform Design**: Each platform module separates raw communication from domain parsing:
    - *Transport Client*: Handles network protocol operations, raw payload retrieval, standard library retries/exponential backoff (`urllib3.util.Retry`), and authentication with the remote platform.
    - *Platform Scraper*: Traverses platform hierarchies (SVN repository trees or Jenkins folder hierarchies), resolves structural layouts or pipeline types (declarative, scripted, multibranch, freestyle), extracts SCM repository linkages, detects technology stacks, and normalizes items.
  - **Discovery Abstractions**:
    - `RepositoryScraper(Scraper[Repository])`: Discovers source repositories from VCS platforms (SVN, Bitbucket).
    - `PipelineScraper(Scraper[Pipeline])`: Discovers CI/CD workflows and pipelines from orchestration platforms (Jenkins).
    - `TeamScraper(Scraper[TeamPermission])`: Discovers team/group access permissions and repository topology (SVN authz, Bitbucket).
    - `PolicyScraper(Scraper[BranchPolicy])`: Discovers branch restrictions and protection policies (Bitbucket).
  - **Hierarchy Flattening**: External platforms organize code and jobs under diverse grouping structures (e.g., SVN standard trunks vs multi-project folders, Jenkins nested folders and organization folders, Bitbucket projects/workspaces). The platform scraper is responsible for traversing and flattening these hierarchies into discrete, trackable migration units.
  - **Injectable Transports**: Scrapers must receive their transport client through dependency injection to allow comprehensive offline unit testing without live network services.

### 2. Data Classes & Separation of Concerns

- **Pure Data Containers**: Data classes, models, and data transfer objects (DTOs) should represent state and hold data only. They must not contain business rules, validation workflows, or external serialization logic. Pure, read-only derived `@property` accessors (no I/O, no side effects, no external serialization — e.g., `Repository.qualified_name`, `RecordDiff.has_changes`) are permissible and must be unit tested per §4.
- **Service/Client Encapsulation**: Any formatting, parsing, padding, or protocol-specific serialization rules for external systems belong inside the responsible client/service (as private helper methods) or within dedicated converter components, never inside the data models.

### 3. Code Comments & Documentation

- **Minimal & Purposeful Comments**: Code comments should only be added in public methods or complex logic and is not reasonable only looking at the code.
- **Self-Documenting Code**: Avoid redundant comments that merely restate what readable code is doing.
- **Public API Documentation**: Use clear, concise docstrings on public classes, methods, and functions to describe parameters, return types, and exceptions.

### 4. Testing Principles

#### Unit Tests (`tests/unit/`)

- **Scope & Isolation**: Unit tests must execute fast, deterministically, and offline without accessing external systems, APIs, or databases. All external dependencies and I/O collaborators must be mocked or injected.
- **Mandatory Behavior Coverage (Exclude Pure Dataclasses)**: Every class that encapsulates behavior, business logic, workflows, or transformations must be covered by unit tests. Pure dataclasses, models, and DTOs that serve strictly as data containers without business logic must not be unit tested; test data structures only if they encapsulate custom validation, state transitions, or computed properties (`@property` with logic).
- **Test Exclusively via Public Methods**: Tests must only exercise behaviors through public methods and public APIs. Never test, invoke, or inspect private methods (`_method`) in unit tests.
- **Required Test Scenarios**: A comprehensive unit test suite for any behavioral class must systematically cover:
  1. *Successful Collaboration (Valid Input & Valid Dependency Output)*: Valid input is given, external dependencies/collaborators return valid outputs, and the method orchestrates and returns the expected results.
  2. *Internal Behavior & State (Valid Input)*: Valid input is given, validating internal business logic, data transformations, calculations, and expected state mutations.
  3. *Dependency Failure Handling (Valid Input & Failing Dependencies)*: Valid input is given, but external dependencies or collaborators reply with errors or raise exceptions (e.g., network timeouts, HTTP 4xx/5xx responses), validating proper error translation, logging, resilience, or exception propagation.
  4. *Invalid Input Handling (Negative Scenarios)*: Invalid, missing, null, empty, or malformed inputs are given, validating that proper validation errors or domain exceptions (`ValueError`, `TypeError`) are raised.
- **Scenario Naming ("Given..When..Then" Pattern)**: Test function and method names must strictly follow the `test_given_<precondition>_when_<action>_then_<outcome>` pattern to clearly document test intent and expected behavior.
  - *Examples*:
    - `test_given_valid_repo_url_and_successful_client_when_scraping_then_returns_repository`
    - `test_given_unregistered_repository_when_updating_progress_then_creates_new_record_and_marks_in_progress`
    - `test_given_network_timeout_from_transport_when_listing_directory_then_raises_scraper_connection_error`
    - `test_given_empty_repository_url_when_scraping_then_raises_value_error`
    - `test_given_existing_repository_when_registering_then_preserves_status_and_migration_dates`

#### Integration Tests (`tests/integration/`)

- **Scope & Validation**: Integration tests validate protocol compliance, schema wiring, and persistence mechanics between the implementation and external dependencies (e.g., Dockerized SVN/Jenkins/Bitbucket, live Google Sheets API). Keep them focused on adapter/API contracts (e.g., tab/header creation, canary read/write round-trips, retries, error mapping) rather than duplicating business-condition matrices covered by unit or acceptance tests.
- **Execution & Isolation Constraints**: Run against configured local test containers or integration environments. Avoid parallel execution when tests share state or external resources to prevent race conditions and cross-test contamination.
- **Environment-Only IDs**: Never hardcode Google Spreadsheet or Shared Drive IDs in test code (not even as defaults); read them exclusively from environment variables (e.g., `INTEGRATION_SPREADSHEET_ID` via `.env`).

#### Acceptance Tests (`tests/acceptance/`)

- **Requirement-Driven (ATDD)**: Acceptance tests are written prior to implementation based strictly on user requirements / Product Owner acceptance criteria, marked with `@pytest.mark.acceptance`, and named using `test_given_<precondition>_when_<action>_then_<outcome>`.
- **User-Facing Boundary**: Exercise the system exclusively through its user-facing boundary (Mode 1 CLI via `build_parser()` + `run_cli()` without internal DI overrides, or Mode 2 public library APIs) and assert business outcomes (exit code, stdout/stderr, and semantic spreadsheet state via `get_all_rows()` / `find_by()`), avoiding internal scraper/converter imports. Enforced offline by `tests/acceptance/test_architectural_guards.py`.
- **Isolated Template Spreadsheets**: Use the `isolated_spreadsheet` fixture to clone a clean spreadsheet from `ACCEPTANCE_TEMPLATE_SPREADSHEET_ID` into `ACCEPTANCE_SHARED_DRIVE_ID` per test and trash it during teardown so tests never interfere with one another.
- **Zero-Skip Rule**: Fixtures skip when `ACCEPTANCE_TEMPLATE_SPREADSHEET_ID`, `ACCEPTANCE_SHARED_DRIVE_ID`, GCP credentials, or Docker are missing. A `SKIPPED` result must **never** be treated as passing or as a valid Red State (`0 skipped` required).
- **Frozen Contract Rule**: Once merged into a feature branch, downstream implementation agents must treat `tests/acceptance/` as immutable acceptance criteria and never weaken or delete assertions to force a green build.
- **Documentation Lookup (`README.md`)**: Retrieve operational details from `README.md` rather than duplicating them here:
  - Operational modes & main public interfaces: `## Two Core Modes of Operation` and `## Updating and Querying the Inventory (Embedded Python Library)`
  - Command-line examples & CLI flags: `## Platform Extraction Guides (CLI Discovery)` and `## Scraper CLI Options Reference`
  - Spreadsheet tabs & column schemas: `## Spreadsheet Structure & Schemas`
  - How to run quality gates, architectural guards, and test suites: `## Running Quality Checks & Tests`

#### Suite Selection Rule (Avoid Ambiguity)

- Testing **edge cases of formatting, parsing, diffing, or state transitions**? → `tests/unit/`
- Testing **a single adapter's external protocol, schema, or API error handling**? → `tests/integration/`
- Testing **a user requirement / business condition end-to-end**? → `tests/acceptance/`

> For test class organization, typing, fixture design, mocking, and `pytest` conventions, follow the `python-testing-patterns` skill (`.agents/skills/python-testing-patterns/SKILL.md`).

### 5. Logging Guidelines & Standards

- **Default Level**: The application-wide default logging level is `INFO`. Operational execution should provide meaningful progress and lifecycle visibility out-of-the-box without inundating stdout/stderr.
- **Logger Initialization**: Always declare a module-level logger via standard library:
  ```python
  import logging

  logger = logging.getLogger(__name__)
  ```
- **Level Standards & Criteria**:
  - `DEBUG`: Fine-grained operational tracing and diagnostic diagnostics intended for debugging and troubleshooting.
    - *When to use*: Detailed in-memory diff breakdowns (counts of added, updated, unchanged records per entity key), skipped malformed spreadsheet rows (with row index and reason), chunk partition sizes and ranges during batch processing, raw response status and parsed entity keys.
  - `INFO`: Coarse-grained operational milestones and lifecycle progress markers (default visibility).
    - *When to use*: Initiation and completion of inventory synchronization workflows, high-level summary metrics (e.g., `"Synchronized %d records (added=%d, updated=%d, unchanged=%d)"`), start and completion of batch persistence chunks to external storage (e.g., `"Batch appending %d rows to '%s' tab..."`).
  - `WARNING`: Recoverable anomalies or degraded conditions that do not abort the current workflow.
    - *When to use*: Retriable transport/API hiccups, skipped malformed input records that do not prevent sync completion, or fallback defaults when optional metadata is missing.
  - `ERROR`: Unrecoverable errors, unexpected operational failures, network drops, or corrupt configuration states.
    - *When to use*: Unhandled exceptions, failed non-retriable Google Sheets API executions, authentication failures, missing/corrupted credential files, or fatal payload conversions before domain exception translation.
- **Rules of Conduct**:
  - **Zero Secret Leakage**: Never log credentials, bearer tokens, passwords, API keys, or private authorization headers.
  - **Parameterized Formatting**: Use parameterized format arguments (`logger.info("Processed %d items", count)`) rather than f-strings to avoid unnecessary string interpolation overhead when log levels are inactive.
  - **Domain Separation**: Do not pollute pure dataclasses or abstract structural protocols with logging statements. Logging belongs within service orchestrators, diff computation engines, transport adapters, and CLI dispatchers.

### 6. Skill Routing & Precedence

- **Authoritative Contract**: `AGENTS.md` is always the authoritative project contract when any general convention conflicts with repository rules.
- **`python-pro` (`.agents/skills/python-pro/SKILL.md`)**: Use for Python implementation in `src/`, architectural/typing patterns, and toolchain/quality gates (`Poetry`, `ruff`, `mypy --strict`, `bandit`) across `src/` and `tests/`.
- **`python-testing-patterns` (`.agents/skills/python-testing-patterns/SKILL.md`)**: Use for test structure, fixtures, mocking, and `pytest` conventions in `tests/`.
- **Combined Usage**: When implementing a feature alongside its tests, follow both skills under `AGENTS.md`.

### 7. Sandbox & Token-Optimized CLI (RTK)

- **Use `rtk` when available:** In environments where `rtk` is installed on `PATH` (including the Copilot coding agent sandbox), prefix repetitive shell commands with `rtk` (e.g., `rtk poetry run pytest ...`, `rtk poetry run ruff check ...`, `rtk git status`) to compress output and preserve context window.
- **Fallback:** If `rtk` is not installed in a local environment, run the underlying `poetry run ...` commands directly.

---
