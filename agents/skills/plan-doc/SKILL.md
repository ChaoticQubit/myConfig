---
name: plan-doc
description: >-
  Write the human-readable plan document for a multi-leaf tree plan: summary,
  architecture, low-level design, data flow, state machines, the tree, decisions,
  tests, rollout. Use when a tree plan is created, before any leaf starts, and
  whenever the plan changes.
---
# Plan document

The tree in `docs/plans/<slug>/tree.md` is for agents. `docs/plans/<slug>/overview.md` is for the human reviewer: intuitive to read, with every technical detail needed to understand what is built and how.

Read the pstack skills first and reuse them: `architect` (types, signatures, module structure), `how` and `why` (runtime flow and motivation), `teach` (one clear explanation), `technical-writing` (layered structure), `statechart` (Mermaid for state machines). Diagrams are Mermaid, which GitHub renders.

## Sections, in order

1. Summary, one page: problem, outcome, risks, who is affected, in plain words.
2. High-level architecture: a component diagram, boundaries, trust zones.
3. Low-level design: per module, types and signatures, class and sequence diagrams, error paths.
4. Data flow: a flowchart per major path, what is stored, what crosses a trust boundary.
5. State machines, wherever state exists.
6. The tree as a table: root, branches, leaves with files, check, forecast risk tier (skill `pr-gate`), parallel group, PR stack order.
7. Decisions and rejected alternatives, copied from `docs/agent-decisions.md`.
8. Test plan across unit, integration, end-to-end and smoke.
9. Rollout, rollback, open questions.

## Rules

- Write it before any leaf starts; consult the advisor on it before the tree is committed.
- Edit in place when the plan changes; delete superseded text.
- Every diagram is checked against the code or the tree, never drawn from memory.
- For a visual HTML version, run `html-explainer` on the finished document.
