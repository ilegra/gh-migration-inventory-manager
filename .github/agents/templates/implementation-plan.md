<!-- impl-sub-issue-for: #<N> -->
# Implementation Plan: #<N> — <Short Title>

## Current Architecture & Solution Fit
- **Goals & Boundaries:** <How this change fits the repository's decoupled discovery/orchestration architecture in `AGENTS.md`>
- **Existing Components & Interfaces Reused:** <e.g., `scrap.py` protocols, `converter.py` converters, `scrap_diff.py` diff engine, `inventory.py`, `google.py`, `cli.py`>
- **New/Modified Modules:** <Brief overview of seams and layering>

## Design Tradeoffs & Deferred Tech Debt (Out of Scope)
- **Tradeoffs:** <Key technical decisions and alternatives considered>
- **Deferred Tech Debt:** <Pre-existing issues noticed during planning that remain explicitly out of scope>

## Acceptance-to-Task Traceability
| Frozen Acceptance Test | Satisfied By Task(s) |
| :--- | :--- |
| `<test_given_..._when_..._then_...>` | `T1`, `T2` |

## Final Task List & Wave Checkboxes
### Wave 1 — <Purpose> (serial | parallel: <why>)
- [ ] `T1` <Concise task summary> (`<allowed_files>`)

### Wave 2 — <Purpose> (serial | parallel: <why>)
- [ ] `T2` <Concise task summary> (`<allowed_files>`)
- [ ] `T3` <Concise task summary> (`<allowed_files>`)

### Fix-Up Tasks (appended only if a gate fails)
<!-- - [ ] `F1` <Targeted fix summary> (`<allowed_files>`) -->

## Risks, Validation & Rollback Notes
- **Risks & Edge Cases:** <API/permission/rate-limit caveats>
- **Validation Strategy:** <Unit, integration, AST guard, and live acceptance verification>
- **Rollback Notes:** <Revert/isolation impact>

<details>
<summary>Structured Task DAG</summary>

```json
{
  "issue_number": 0,
  "max_retries": 3,
  "acceptance_map": {
    "test_given_example_when_action_then_outcome": ["T1"]
  },
  "tasks": [
    {
      "id": "T1",
      "wave": 1,
      "depends_on": [],
      "allowed_files": [
        "src/gh_migration_inventory_manager/example.py",
        "tests/unit/test_example.py"
      ],
      "summary": "Replace with concrete bounded task summary",
      "verification": "PYTHONPATH=src poetry run pytest tests/unit/test_example.py -v"
    }
  ]
}
```

</details>
