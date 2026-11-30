# Python Testing Patterns Implementation Playbook

Detailed `pytest` patterns, fixtures, mocking techniques, and code examples aligned with `AGENTS.md` §4 and `pyproject.toml`.

> **Project Alignment (`AGENTS.md` §4 & `pyproject.toml`)**:
> - Target Python `>=3.10,<3.13` with `from __future__ import annotations`.
> - All test files must pass `mypy --strict` (annotate every test function with `-> None`, type fixture parameters and helper stubs) and `ruff` (`collections.abc.Generator`, `X | Y` unions).
> - Exercise only public APIs, skip pure dataclasses/DTOs without custom logic or derived `@property` methods, assert all relevant attributes of returned objects, and name every test `test_given_<precondition>_when_<action>_then_<outcome>`.
> - Use only installed tools (`pytest`, `pytest-cov`, stdlib `unittest.mock`, `urllib3`).

---

## Core Concepts

### 1. Test Suites in This Repository
- **Unit Tests (`tests/unit/`)**: Fast, deterministic, completely offline tests validating behavioral classes through public APIs with injected stubs or mocks.
- **Integration Tests (`tests/integration/`)**: End-to-end protocol and persistence tests against Dockerized platforms (SVN, Jenkins, Bitbucket via `tests/integration/conftest.py`) and live Google Sheets API. Avoid parallel execution when tests share external state.

### 2. Test Structure (AAA Pattern)
- **Arrange**: Set up typed fixtures, stubs, and preconditions.
- **Act**: Invoke a single public method or function under test.
- **Assert**: Verify all relevant return attributes, state transitions, or raised exceptions.

### 3. Four Mandatory Behavioral Scenarios (`AGENTS.md` §4)
Every behavioral class should cover:
1. **Successful collaboration** (valid input + valid dependency outputs)
2. **Internal behavior & state** (transformations, calculations, state mutations)
3. **Dependency failure handling** (timeouts, HTTP 4xx/5xx, transport/API exceptions)
4. **Invalid input handling** (`ValueError`, `TypeError`, empty/missing/malformed inputs)

---

## Fundamental Patterns

### Pattern 1: Class-Based Unit Tests & Thorough Assertions

Mirror implementation classes with `class Test<ClassName>:` and validate all relevant fields on returned domain objects.

```python
from __future__ import annotations

import pytest

from gh_migration_inventory_manager.converter import RepositoryConverter
from gh_migration_inventory_manager.scrap import Repository, Stack


class TestRepositoryConverter:
    def test_given_valid_repository_when_converting_then_maps_all_record_fields(
        self,
    ) -> None:
        repo = Repository(
            name="payments-api",
            organization="acme",
            project="core",
            stacks=[Stack.PYTHON],
        )

        record = RepositoryConverter.to_inventory_record(repo)

        assert record.name == "acme/core/payments-api"
        assert record.project == "core"
        assert record.stack == "python"
        assert record.origin_deactivation is None

    def test_given_empty_repository_name_when_converting_then_raises_value_error(
        self,
    ) -> None:
        repo = Repository(name="")

        with pytest.raises(ValueError):
            RepositoryConverter.to_inventory_record(repo)
```

### Pattern 2: Fixtures for Setup and Teardown

Use `collections.abc.Generator` (required by `ruff UP035`) and explicit type annotations on fixture definitions and consumers.

```python
from __future__ import annotations

from collections.abc import Generator
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from gh_migration_inventory_manager.google import Credentials, Spreadsheet
from gh_migration_inventory_manager.inventory import InventoryRecord, MigrationStatus


@pytest.fixture
def sample_record() -> InventoryRecord:
    return InventoryRecord(
        name="acme/sample-repo",
        project="core",
        stack="python",
        last_commit=datetime(2026, 10, 10, tzinfo=timezone.utc),
        gh_migratation=None,
        origin_deactivation=None,
        migration_status=MigrationStatus.WAITTING,
    )


@pytest.fixture
def managed_resource() -> Generator[dict[str, bool], None, None]:
    state = {"connected": True}
    yield state
    state["connected"] = False


def test_given_managed_resource_when_active_then_reports_connected(
    managed_resource: dict[str, bool],
) -> None:
    assert managed_resource["connected"] is True


@pytest.fixture
def mock_spreadsheet() -> Spreadsheet:
    return Spreadsheet(
        id="test-sheet-id",
        credentials=Credentials(credentials_path="dummy.json"),
        sheet_name="Inventario",
        service=MagicMock(),
    )
```

### Pattern 3: Parameterized Tests

Use `@pytest.mark.parametrize` and `pytest.param(..., id=...)` with full type annotations on the test parameters.

```python
from __future__ import annotations

import pytest

from gh_migration_inventory_manager.scrap import NormalizedRole, normalize_role


@pytest.mark.parametrize(
    ("raw_role", "expected"),
    [
        pytest.param("admin", NormalizedRole.ADMIN, id="admin-lower"),
        pytest.param("REPO_WRITE", NormalizedRole.WRITE, id="repo-write-upper"),
        pytest.param("read", NormalizedRole.READ, id="read-lower"),
    ],
)
def test_given_valid_role_string_when_normalizing_then_returns_expected_enum(
    raw_role: str,
    expected: NormalizedRole,
) -> None:
    assert normalize_role(raw_role) is expected


@pytest.mark.parametrize("invalid_role", ["", "   ", "super-owner"])
def test_given_invalid_role_string_when_normalizing_then_raises_value_error(
    invalid_role: str,
) -> None:
    with pytest.raises(ValueError):
        normalize_role(invalid_role)
```

### Pattern 4: Dependency Injection with Typed `Protocol` Stubs

Because scrapers and inventories receive their collaborators (`SvnClient`, `JenkinsTransport`, `BitbucketTransport`, `SpreadsheetClient`) via constructor injection, lightweight typed stubs are often cleaner and safer than monkeypatching globals.

```python
from __future__ import annotations

from typing import Any

import pytest

from gh_migration_inventory_manager.scrap import ScraperConnectionError


class FakeTransport:
    """Lightweight typed stub satisfying a platform transport Protocol."""

    def __init__(
        self,
        payloads: dict[str, dict[str, Any]] | None = None,
        error: Exception | None = None,
    ) -> None:
        self._payloads = payloads or {}
        self._error = error
        self.requested_paths: list[str] = []

    def get_json(self, path: str) -> dict[str, Any]:
        self.requested_paths.append(path)
        if self._error is not None:
            raise self._error
        return self._payloads[path]


def test_given_failing_transport_when_fetching_then_propagates_connection_error() -> None:
    transport = FakeTransport(error=ScraperConnectionError("Connection timed out"))

    with pytest.raises(ScraperConnectionError, match="Connection timed out"):
        transport.get_json("/api/repos")

    assert transport.requested_paths == ["/api/repos"]
```

### Pattern 5: Mocking `urllib3` Transport Calls with `unittest.mock`

This repository uses `urllib3` for HTTP transport clients (`*_scrap.py`). Mock `urllib3.PoolManager.request` (or an injected pool/client) with `unittest.mock.MagicMock` and realistic status codes and byte payloads.

```python
from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest
import urllib3


def _make_urllib3_response(
    status: int,
    body: dict[str, object] | str,
) -> MagicMock:
    raw = json.dumps(body).encode("utf-8") if isinstance(body, dict) else body.encode("utf-8")
    response = MagicMock(spec=urllib3.HTTPResponse)
    response.status = status
    response.data = raw
    return response


def test_given_http_200_urllib3_response_when_decoding_then_returns_payload() -> None:
    pool = MagicMock(spec=urllib3.PoolManager)
    pool.request.return_value = _make_urllib3_response(
        200,
        {"slug": "payments-api", "project": {"key": "CORE"}},
    )

    resp = pool.request("GET", "https://bitbucket.example.com/rest/api/1.0/repos")
    payload = json.loads(resp.data.decode("utf-8"))

    assert resp.status == 200
    assert payload["slug"] == "payments-api"
    assert payload["project"]["key"] == "CORE"
    pool.request.assert_called_once()


def test_given_urllib3_timeout_when_requesting_then_raises_max_retry_error() -> None:
    pool = MagicMock(spec=urllib3.PoolManager)
    pool.request.side_effect = urllib3.exceptions.MaxRetryError(
        pool=None,  # type: ignore[arg-type]
        url="https://bitbucket.example.com",
        reason=urllib3.exceptions.ReadTimeoutError(
            pool=None,  # type: ignore[arg-type]
            url="https://bitbucket.example.com",
            message="Read timed out",
        ),
    )

    with pytest.raises(urllib3.exceptions.MaxRetryError):
        pool.request("GET", "https://bitbucket.example.com/rest/api/1.0/repos")
```

### Pattern 6: Testing Exceptions

Always verify both the exception type and meaningful message context when applicable.

```python
from __future__ import annotations

import pytest


def parse_positive_int(raw: str) -> int:
    value = int(raw)
    if value <= 0:
        raise ValueError(f"Expected positive integer, got {value}")
    return value


def test_given_non_positive_number_when_parsing_then_raises_value_error() -> None:
    with pytest.raises(ValueError, match="Expected positive integer"):
        parse_positive_int("0")


def test_given_non_numeric_text_when_parsing_then_raises_value_error_with_details() -> None:
    with pytest.raises(ValueError) as exc_info:
        parse_positive_int("abc")

    assert "invalid literal" in str(exc_info.value)
```

### Pattern 7: Environment & Attribute Patching with `monkeypatch`

Use `pytest.MonkeyPatch` for isolating environment variables or module attributes without leaking state across tests.

```python
from __future__ import annotations

import os

import pytest


def read_sheet_id() -> str:
    return os.environ.get("INVENTORY_SHEET_ID", "")


def test_given_sheet_id_env_var_when_reading_then_returns_configured_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("INVENTORY_SHEET_ID", "sheet-123")
    assert read_sheet_id() == "sheet-123"


def test_given_unset_sheet_id_env_var_when_reading_then_returns_empty_string(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("INVENTORY_SHEET_ID", raising=False)
    assert read_sheet_id() == ""
```

### Pattern 8: Temporary Files and Directories with `tmp_path`

Use `pathlib.Path` via `pytest`'s built-in `tmp_path` fixture for file-based tests (e.g., credentials files, SVN authz files, JSON exports).

```python
from __future__ import annotations

from pathlib import Path


def test_given_authz_file_in_tmp_path_when_reading_then_preserves_content(
    tmp_path: Path,
) -> None:
    authz_file = tmp_path / "authz"
    expected = "[groups]\ndevs = alice, bob\n"
    authz_file.write_text(expected, encoding="utf-8")

    assert authz_file.exists()
    assert authz_file.read_text(encoding="utf-8") == expected
```

---

## Testing Best Practices

### Test Organization (Actual Repository Layout)

```text
tests/
├── conftest.py                       # Shared unit-level fixtures (sample_record, mock_spreadsheet)
├── unit/                             # Fast, offline unit tests (public APIs only)
│   ├── test_bitbucket_cloud_scraper.py
│   ├── test_bitbucket_policy_scraper.py
│   ├── test_bitbucket_repository_scraper.py
│   ├── test_bitbucket_team_scraper.py
│   ├── test_cli.py
│   ├── test_google.py
│   ├── test_inventory.py
│   ├── test_jenkins_scraper.py
│   ├── test_repository_converter.py
│   ├── test_scrap_diff.py
│   └── test_svn_scraper.py
└── integration/                      # Live Dockerized platform & Google Sheets tests
    ├── conftest.py                   # Docker container fixtures (SVN, Jenkins, Bitbucket)
    ├── test_google_spreadsheet.py
    ├── test_jenkins_scraper.py
    └── test_svn_scraper.py
```

### Test Markers & `--strict-markers`

`pyproject.toml` configures `addopts = "-v --strict-markers"`. Only use built-in pytest markers (`@pytest.mark.parametrize`, `@pytest.mark.skip`, `@pytest.mark.skipif`, `@pytest.mark.xfail`) unless a custom marker is explicitly registered under `[tool.pytest.ini_options].markers` in `pyproject.toml`.

### Running Tests & Coverage via Poetry

```bash
# Run fast offline unit suite
poetry run pytest tests/unit

# Run a single test file or class
poetry run pytest tests/unit/test_scrap_diff.py -k TestRepositoryDiffer

# Run unit tests with coverage report
poetry run pytest --cov=gh_migration_inventory_manager --cov-report=term-missing tests/unit

# Run full quality gate
poetry run ruff check src tests
poetry run ruff format --check src tests
poetry run mypy src tests
poetry run bandit -r src
```

---

## Best Practices Summary

1. **Write tests alongside code** and cover all 4 mandatory behavioral scenarios (`AGENTS.md` §4).
2. **Test one behavior/scenario per test** and assert all relevant attributes of returned objects.
3. **Use BDD-style test names** (`test_given_<precondition>_when_<action>_then_<outcome>`).
4. **Mirror implementation classes** (`class Test<ClassName>:`) when testing class-based modules.
5. **Keep tests strictly typed** (`from __future__ import annotations`, `-> None`, typed fixtures/stubs).
6. **Keep unit tests offline and isolated** via `Protocol` stubs, `unittest.mock`, or `urllib3` mocks.
7. **Use `tmp_path` and `monkeypatch`** instead of mutating real files or process environment state.
8. **Parametrize repetitive edge cases** with `@pytest.mark.parametrize`.
9. **Run integration tests serially** when sharing Docker containers or live Google Sheets tabs.
10. **Verify with Poetry** (`pytest`, `mypy`, `ruff`, `bandit`) before completing changes.
