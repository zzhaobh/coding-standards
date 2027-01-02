---
name: architecture-design
description: Choose a design and verification scope for a software change, from one operator or API to a framework or distributed system. Locate extension points, check who owns each choice and trace execution paths. Maintain C4, draw.io, Mermaid and C4-PlantUML views when useful.
---

# Architecture Design

Start with the decision the reader needs to make. Identify one real caller, outcome and credible failure. Work within the project's existing model, board or notation. For a requested edit, update only the affected artifacts.

## Choose the scope from the task

Choose automatically. Start at the operation that can change the outcome. Ask who owns it, what it promises, what depends on it, how it behaves on failure, what it costs and which test could disprove the claim. Use the [examples across scales](references/c4.md#follow-the-effect-of-a-change) if the answer crosses a boundary.

- For a local change, a formula, example or focused test often suffices. Skip a new diagram, abstraction or design document unless it helps resolve a question or the user requested it.
- Trace outward while a consumer could observe different values, state, errors, timing or resource use. Follow indirect bindings and recovery when relevant. Stop at a verified unchanged contract. For a large design, follow one representative path inward to check that the proposed ownership works in code.
- Choose the design detail and the reach of verification independently. A one-line ordering change can require restart evidence. A framework-wide rename can leave the runtime design intact. Reassess when the implementation or evidence changes. Explain a consequential scope decision in ordinary prose.

## Establish the boundary

If the change crosses systems, use the [system landscape walkthrough](references/c4.md#start-with-a-system-landscape) to identify providers and consumers. Use `--context SYSTEM` for a focused view. A library consumed by several programs can stay a library in the design.

For multiple views, reuse the project's model and derive the views from it. The [worked example](references/c4.md#verify-one-model-across-views) connects six views and a code-level check. Run the project's model validator, challenge the failure path and check what the renderer actually produced. Keep dependencies on optional modeling tools out of simple edits.

Read the [C4 field guide](references/c4.md) when choosing a view, drawing boundaries or evaluating a proposed split. Trace one scenario from the external contract to the operation that changes state. Check the deployment configuration, owning team, public types, tests and recovery path. Identify who owns each decision, who supplies the inputs, and who observes the result.

- Keep **current behavior**, **proposed design** and **observed execution** distinguishable. Attach a path and qualified symbol, contract, deployment manifest or recording to a claim. Mark unresolved dispatch or ownership as unknown and name the check that would resolve it.
- Reuse a shared set of stable IDs across views. Show one level of detail per question. Derive a closer view when a reader needs to see inside a boundary. File imports and language-server calls describe code. Establish system and component ownership separately.
- For a refactor, compare keeping the current owner, removing the indirection, and moving the decision behind an existing contract. Exercise a second implementation or failure case. A useful boundary hides a decision, state transition or dependency from its callers. Explain what code can disappear and what stays local.

## Rehearse the next extension

When a feature adds a variant of an existing capability, name the decision that varies and the **one place a maintainer would go to add the next variant**. Apply [Single Choice](https://bertrandmeyer.com/wp-content/upLoads/OOSC2.pdf#page=93) to each independent decision. Keep any exhaustive list with its owner. Consumers use the selected behavior or capability. An open collection of plugins can share one discovery contract without a central list.

1. Trace one current variant from selection through use and rejection. Locate the authoritative declaration, binding and consumers. Prefer an existing function, type or configuration. A small closed set can use one local switch. Introduce a hook only for a real need for independent implementations.
2. Try a plausible sibling with the same contract. Predict which production decisions change and which callers stay untouched. If the parser, scheduler and exporter must each learn another format name, find the repeated decision. Derive validation and help from the owner's data when their semantics agree.
3. Check a supported variant and an unknown or unsupported one at a real caller. Keep independent protocol, security and compatibility decisions explicit. A new capability or a changed contract can legitimately require coordinated edits. Count independent decisions, never files. Keep tests, migrations and documentation wherever their owners need them.

When a diagram helps, mark the owner, binding and stable consumers on the existing view. Use a [focused call view](references/boards.md#inspect-a-python-call-index) to compare the predicted and actual change. Skip new registries, wrappers and diagrams that add no decision or evidence.

## Coordinate concurrent work

When multiple agents share the design, use the [collaboration workflow](references/collaboration.md). Agree on the baseline, stable IDs, contract and write scopes before parallel edits. Assign one writer to each shared artifact. Send boundary changes to affected consumers before implementation depends on them. Integrate and recheck the combined result. This workflow also works as a single-agent checklist.

## Draw and maintain

Use [board.py](scripts/board.py) and the [board workflow](references/boards.md) for editable draw.io files, Mermaid output, incremental refresh and read-only drift checks. Use [C4-PlantUML](references/boards.md#render-c4-plantuml-locally) for typed elements, boundaries and legends. The [example model](references/checkout.json) works with Python alone. For a user's existing shared canvas, use the available editor on the specified page. Read its latest revision, preserve notes and layout, and update by object ID. Keep source and private diagrams local unless sharing was authorized.

Use [$engineering-review](../engineering-review/SKILL.md) when present to check `scope`, imports, calls, registrations, native candidates and recorded execution. Verify inferred relationships with compiler, test or runtime evidence. Compare changed paths with the model's watches, including deletions. Keep unmatched paths visible. Update an upper-level view only when the contract, owner or runtime boundary actually changes.

## Verify the design

1. When drawing, read each arrow as a sentence. Check the direction, evidence and protocol. Compare adjacent levels for missing or contradictory relationships. Render the result and inspect labels, crossings and legibility. Run the [review checks](references/c4.md#review-a-shared-design) and [follow the change through the affected views](references/c4.md#decide-what-to-refresh).
2. Break the proposed contract mentally or in a focused test. Name the consumer that fails. Check success, error and recovery behavior, plus matched performance evidence for a hot path. A graph cannot prove coverage, throughput or safe deletion.
3. Report the decision, affected views, source evidence, remaining uncertainty and next verification. For implementation planning, give each change an owner, affected contract, removal or migration step, and observable acceptance test. Avoid creating a new module for each diagram box.
