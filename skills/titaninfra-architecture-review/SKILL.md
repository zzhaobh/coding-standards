---
name: titaninfra-architecture-review
description: Review TitanInfra changes to data pipelines, models, kernels, parallelism, optimizers, RL, weight publication, recovery, and acceptance tests. Trace ownership from a training recipe to the worker, check dependency regressions, and verify correctness and useful throughput.
---

# TitanInfra Architecture Review

Read the target revision's `AGENTS.md`, public interfaces, and acceptance requirements. Follow one training scenario from its recipe to the worker that consumes the decision. Use a single engineering report across layers.

## Trace a real execution path

1. Choose the affected entry point and the closest compatible variant. Record the configuration field, resolved value, builder or worker, and observable result. Check which paths exist in this distribution.
2. Separate facts available at configuration time from bindings established at distributed startup and state available only on recovery. If two layers make the same decision with the same facts, look for an existing result they can share.
3. Set `SKILLS` to the parent directory of both skills. Run the [shared reviewer](../engineering-review/SKILL.md) in the target repository.

```bash
SKILLS="${SKILLS:-${CODEX_HOME:-$HOME/.codex}/skills}"
ENGINE="$(cd "$SKILLS/engineering-review" && pwd -P)"
export PATH="$ENGINE/../../.venv/bin:$ENGINE/node_modules/.bin:$PATH"
REVIEW="$ENGINE/scripts/review.py"
POLICY="$SKILLS/titaninfra-architecture-review/boundaries.toml"
python3.12 -B "$REVIEW" --policy "$POLICY" --base HEAD --deep --json
```

For a pull request, use the merge base with the target branch. With existing local edits, capture `--snapshot` before editing and use `--since FILE` in place of `--base HEAD` afterward. Pass the same policy both times. If the companion skill is unavailable, review the boundaries manually and identify which checks remain unverified.

Use the first relevant candidate to follow one decision. Read a shortest `--route` between its source and consumer, then use `--impact FILE:LINE` on the definition. Match static callers to observed `--trace` edges if available. Separate direct imports from indirect paths through shared configuration packages. A path shows reachability. Confirm the imported value affects the decision before proposing a move.

## Locate the owner of each decision

| Area | What it owns | What to investigate |
| --- | --- | --- |
| Grain and data loading | Samples, document boundaries, packing, valid tokens, budgets, cursors, and resume identity | Why does data preparation choose a device, optimizer, or RL algorithm? Can online and offline paths share the same data representation? |
| Model family | Structure, parameter roles, sharding constraints, vocabulary, and weight mapping | Why does a kernel need a schedule, service URL, or GPU count? Would another compatible size require trainer changes? |
| Planning and construction | Compatibility checks and resolved choices | Which facts first become available on a worker or during recovery? Can the existing typed plan carry the result? |
| Engine and optimizers | Bound operations, complete logical matrices, parameter ownership, and update semantics | Does the hot path dispatch by model name on every step? Why would adding an optimizer affect sampling or tokenization? |
| Recovery and weight publication | Committed state, cursors, manifests, and versions | Which component commits the update? Check empty updates, rollback, draft pairing, and reloads on the receiver. |
| Acceptance tests | Inputs, execution, and independent observations | Does the test reproduce the training algorithm or import an executable as a utility? |

Reuse model family definitions, existing operator bindings, plan outputs, and the training lifecycle. Keep family-specific behavior under `titaninfra/models/<family>/`. Before adding an interface, identify two real implementations, the difference the current interface cannot express, and the code the new interface would replace. Avoid per-model proxies, forwarding directories, and duplicate registries.

## Report the result

- Inspect each [policy finding](boundaries.toml) in context. Distinguish a necessary data contract from a dependency on execution policy. Preserve genuinely shared operations.
- Report production code, the acceptance directory, and the union of scripts, moved code, and affected callers. Explain which duplication each new internal edge removes or which invariant it protects. Check whether complexity migrated into a widely used module. Mark absent directories as inapplicable.
- Use the [validation guide](references/acceptance.md) to select affected checks. Keep negative cases and record actual results. For a test migration pass the two captures to `--coverage`. For a hot path compare two untraced receipts with `--benchmark`. Keep missing evidence explicit. Report static checks, functional behavior, and training efficiency separately.
- Name the files a developer would need to edit to add another compatible model, data source, or training strategy. Explain any remaining changes in unrelated layers.
