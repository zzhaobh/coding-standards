---
name: architecture-design
description: Design software boundaries, review a refactor against C4, or maintain editable draw.io, Mermaid and C4-PlantUML views as code changes. Use for system landscapes, component ownership, type and call paths, deployment, and design drift.
---

# Architecture Design

Start with the decision the reader needs to make. Identify one real actor, entry point, outcome and failure. When a project already owns a model, board or notation, work within it. For a question, return the smallest useful view. For a requested edit, update only the affected artifacts.

## Establish the boundary

If the change crosses systems, start with the [system landscape walkthrough](references/c4.md#start-with-a-system-landscape). Identify the providers and consumers before assigning work. Use `--context SYSTEM` for a focused view. Stay local for an implementation-only edit.

For multiple views, reuse the project's model and derive the views from it. The [worked example](references/c4.md#verify-one-model-across-views) connects six views and a code-level check. Run the project's model validator, challenge the failure path and check what the renderer actually produced. Keep dependencies on optional modeling tools out of simple edits.

Read the [C4 field guide](references/c4.md) when choosing a view, drawing boundaries or evaluating a proposed split. Trace one scenario from the external contract to the operation that changes state. Check the deployment configuration, owning team, public types, tests and recovery path. Identify who owns each decision, who supplies the inputs, and who observes the result.

- Keep **current behavior**, **proposed design** and **observed execution** distinguishable. Attach a path and qualified symbol, contract, deployment manifest or recording to a claim. Mark unresolved dispatch or ownership as unknown and name the check that would resolve it.
- Reuse a shared set of stable IDs across views. Show one level of detail per question. Derive a closer view when a reader needs to see inside a boundary. File imports and language-server calls describe code. Establish system and component ownership separately.
- For a refactor, compare keeping the current owner, removing the indirection, and moving the decision behind an existing contract. Exercise a second implementation or failure case. A useful boundary hides a decision, state transition or dependency from its callers. Explain what code can disappear and what stays local.

## Coordinate concurrent work

When multiple agents share the design, use the [collaboration workflow](references/collaboration.md). Agree on the baseline, stable IDs, contract and write scopes before parallel edits. Assign one writer to each shared artifact. Send boundary changes to affected consumers before implementation depends on them. Integrate and recheck the combined result. This workflow also works as a single-agent checklist.

## Draw and maintain

Use [board.py](scripts/board.py) and the [board workflow](references/boards.md) for editable draw.io files, Mermaid output, incremental refresh and read-only drift checks. Use [C4-PlantUML](references/boards.md#render-c4-plantuml-locally) for typed elements, boundaries and legends. The [example model](references/checkout.json) works with Python alone. For a user's existing shared canvas, use the available editor on the specified page. Read its latest revision, preserve notes and layout, and update by object ID. Keep source and private diagrams local unless sharing was authorized.

Use [$engineering-review](../engineering-review/SKILL.md) when present to obtain source changes, Python imports, symbol relations and recorded calls. On other stacks, use existing compiler or project evidence. Compare the changed paths against the model's watches. Review incoming consumers and outgoing dependencies, including deleted paths. Keep unmatched paths visible. Update an upper-level view only when the contract, owner or runtime boundary actually changes.

## Verify the design

1. Read each arrow as a sentence. Check the direction, evidence and protocol. Compare adjacent levels for missing or contradictory relationships. Render the result and inspect labels, crossings and legibility. Run the [review checks](references/c4.md#review-a-shared-design) and [follow the change through the affected views](references/c4.md#decide-what-to-refresh).
2. Break the proposed contract mentally or in a focused test. Name the consumer that fails. Check success, error and recovery behavior, plus matched performance evidence for a hot path. A graph cannot prove coverage, throughput or safe deletion.
3. Report the decision, affected views, source evidence, remaining uncertainty and next verification. For implementation planning, give each change an owner, affected contract, removal or migration step, and observable acceptance test. Avoid creating a new module for each diagram box.
