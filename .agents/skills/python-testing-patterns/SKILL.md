---
name: python-testing-patterns
description: Implement comprehensive, strictly typed Python tests with pytest, fixtures, unittest.mock, urllib3 transport mocks, Protocol stubs, and BDD-style Given-When-Then naming aligned with AGENTS.md. Use when writing unit or integration tests, setting up test fixtures, or debugging failing tests.
---

# Python Testing Patterns

Comprehensive guide to implementing robust testing strategies in Python using `pytest`, fixtures, `unittest.mock`, `urllib3` transport mocks, lightweight `Protocol` stubs, parameterization, and BDD-style naming aligned with `AGENTS.md` §4.

> **Precedence**: Always follow `AGENTS.md` §4 as the authoritative testing contract. Combine with `python-pro` for `src/` changes and `mypy --strict`/`ruff` rules.

## Use this skill when

- Writing unit tests in `tests/unit/` or integration tests in `tests/integration/`
- Designing `pytest` fixtures, parameterization, `unittest.mock` / `urllib3` mocks, or typed `Protocol` stubs
- Implementing test-driven development (TDD) or adding regression tests for bug fixes
- Debugging failing tests or improving behavioral coverage

## Do not use this skill when

- The task is unrelated to Python testing
- You are asked to unit-test pure dataclasses/DTOs without custom validation, state transitions, or derived `@property` logic (excluded by `AGENTS.md` §4)
- You are only modifying production code in `src/` (use `python-pro`)

## Instructions

1. **Follow `AGENTS.md` §4 contract**:
   - Name every test strictly as `test_given_<precondition>_when_<action>_then_<outcome>`.
   - Exercise only public APIs (never invoke or inspect `_private` methods).
   - Cover all 4 mandatory behavioral scenarios for every behavioral class: successful collaboration, internal behavior & state mutations, dependency failure handling, and invalid input handling.
2. **Place tests in the right suite**:
   - `tests/unit/`: Fast, deterministic, completely offline tests (`tests/unit/test_<module>.py`) with all I/O and external dependencies mocked or injected.
   - `tests/integration/`: End-to-end protocol and persistence tests against Dockerized platforms (SVN, Jenkins, Bitbucket via `tests/integration/conftest.py`) and live Google Sheets API. Avoid parallel execution when tests share external state.
3. **Mirror implementation structure with test classes**: Split unit tests by class (`class Test<ClassName>:`) whenever testing class-based implementations (one test class per behavioral class; keep standalone module-level functions for function-only modules or group related helpers under a descriptive `Test<Feature>` class).
4. **Assert returned data structures thoroughly**: Validate all relevant attribute values of returned objects rather than stopping at a single assertion.
5. **Keep tests strictly typed (`mypy --strict`)**: Include `from __future__ import annotations`, annotate every test function with `-> None`, type fixture parameters and return values using `collections.abc.Generator`, and type helper/stub classes cleanly.
6. **Use only installed testing & mocking tools**:
   - Use stdlib `unittest.mock` (`Mock`, `MagicMock`, `patch`), `urllib3` response/transport mocks, or lightweight typed `Protocol` stubs (e.g., implementing `SvnClient`, `JenkinsTransport`, `BitbucketTransport`, `SpreadsheetClient`) injected via constructors.
   - Do not introduce uninstalled libraries (`responses`, `pytest-mock`, `hypothesis`, `pytest-asyncio`, `SQLAlchemy`).
   - Do not add unregistered `pytest` markers without declaring them in `pyproject.toml` (`--strict-markers` is enabled).
7. **Run tests via Poetry**:
   - `poetry run pytest tests/unit`
   - `poetry run pytest --cov=gh_migration_inventory_manager --cov-report=term-missing tests/unit`
   - `poetry run mypy src tests && poetry run ruff check src tests`
8. **Open detailed examples when needed**: Refer to `resources/implementation-playbook.md` for `mypy --strict`-compliant `pytest` patterns (fixtures, parameterization, `unittest.mock`, `urllib3` transport mocking, `Protocol` stubs, `monkeypatch`, `tmp_path`).

## Resources

- `resources/implementation-playbook.md` for detailed, repo-aligned `pytest` patterns and code examples.
