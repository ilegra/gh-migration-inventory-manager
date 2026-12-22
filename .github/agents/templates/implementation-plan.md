<!-- impl-sub-issue-for: #<N> -->
# Technical Design Plan: #<N> — <Short Title>

## Current Architecture & Solution Fit
- **Goals & Boundaries:** <What changes, what explicitly does not, and alignment with `AGENTS.md` architecture boundaries>
- **Repository Structure Impact:** <Concise tree or table showing where new/modified paths sit in the current layout; state explicitly whether the existing structure stays as-is or adapts and why; cite reused precedents or justified divergences>

```mermaid
%% Choose the stable GitHub-supported diagram(s) that best communicate this change:
%% - flowchart (component boundaries / data flow)
%% - sequenceDiagram (runtime interactions / request or error flow)
%% - stateDiagram-v2 (lifecycle / state transitions)
%% - classDiagram / erDiagram (types, protocols, or data schemas)
```

## Proposed Architecture & Key Structures
- **Main Components (New vs. Reused):** <Responsibility of each component in one sentence; mark whether new or reused>
- **Data Structures, State & Lifecycle:** <Core models/payloads/stores, ownership, mutability, isolation scope, initialization and cleanup/teardown guarantees>
- **Design Rationale (Complexity & Depth):** <How modules stay deep with minimal leakage, avoiding unnecessary config knobs, pass-through layers, or temporal splits>

## Key Interfaces & Component Interactions
> Contract-level only (no implementation code). Omit for trivial single-function fixes where no boundary changes.

| Component / Interface | Primary Operations / Entrypoints | Inputs / Outputs & Key Errors | Collaborates With |
| :--- | :--- | :--- | :--- |
| `<Module / Protocol / Fixture / CLI>` | `<op(args) -> result>` | `<Key args, return shape, failure modes>` | `<Collaborators>` |

- **Interaction / Error Flow:** <Brief walkthrough (or companion `sequenceDiagram` above) of happy path, failure/rollback path, and state visibility across boundaries>

## Intent & Acceptance Coverage
| Intent Criterion / Frozen Acceptance Test | Satisfied By Component / Flow |
| :--- | :--- |
| `<criterion or test_given_..._when_..._then_...>` | `<Component / contract / interaction path>` |

## Design Tradeoffs & Deferred Tech Debt (Out of Scope)
- **Tradeoffs:** <Key technical decisions and rejected alternatives with rationale>
- **Deferred Tech Debt:** <Pre-existing issues noticed during design that remain explicitly out of scope>

## Risks, Validation & Rollback Notes
- **Risks & Edge Cases:** <API/permission/rate-limit/isolation/state caveats>
- **Validation Strategy:** <Unit, integration, AST guard, and live acceptance verification approach>
- **Rollback Notes:** <Revert/isolation impact>
