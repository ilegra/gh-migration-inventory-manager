<!-- impl-sub-issue-for: #<N> -->
# Technical Design: #<N> — <Short Title>

## Context & Repository Structure
- **Goal & Non-Goals:** <1–2 sentences: what changes and what stays out of scope>
- **Structure Adaptation:** <`Unchanged` or `Adapts: <why>` — cite reused precedent vs. deliberate divergence>

```text
<short tree of new/modified paths vs. existing neighbors, marked [NEW] / [MODIFY]>
```

## Architecture & Entities
> Name concrete modules, classes, dataclasses, `Protocol`s, and fixtures. Prefer diagrams over prose; strict formal UML is not required.

```mermaid
%% Structural view: classDiagram (entities, fields, key methods, relationships)
%% or flowchart (component boundaries / data flow). Keep labels concise.
```

- **State & Lifecycle:** <1–2 bullets: ownership, mutability, isolation scope, init/teardown invariants>
- **Design Choices (Depth & Hiding):** <1–2 bullets: key boundary that hides complexity or prevents leakage>

## Key Interactions & Contracts

```mermaid
%% Interaction / lifecycle view (sequenceDiagram or stateDiagram-v2) when runtime
%% ordering, mutation/read-back, error paths, or startup/teardown matter. Omit if trivial.
```

### Representative Signatures & Snippets
> Typed stubs (`...`), payload/seed shapes, or ≤20-line snippets for non-obvious mechanics. Omit boilerplate and full implementations.

```python
# Key classes / Protocols / dataclasses / fixture or entrypoint signatures
```

| Contract / Type | Responsibility | Key Failure / Error Mode |
| :--- | :--- | :--- |
| `<ClassName / fixture / module>` | `<one-line purpose>` | `<exceptions / HTTP status / rollback>` |

## Intent & Acceptance Coverage
| Criterion / Frozen Acceptance Test | Satisfied By (`Class` / `Flow`) |
| :--- | :--- |
| `<criterion or test_given_..._when_..._then_...>` | `<Named class/interface + flow>` |

## Tradeoffs, Risks & Validation
- **Tradeoffs:** <1–2 crisp bullets: chosen approach vs. rejected alternative>
- **Deferred Tech Debt:** <Out-of-scope items only>
- **Risks & Edge Cases:** <Short bullets — no paragraphs>
- **Validation & Rollback:** <Test layers/gates to run after approval; revert scope>
