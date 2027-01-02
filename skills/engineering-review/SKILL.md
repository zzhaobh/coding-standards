---
name: engineering-review
description: Select and run checks during development, refactoring and review, from a numerical kernel to a shared framework or service. Trace callers, repeated choices, coupling, duplication and performance risk. Compare Git revisions, indexed Python calls, SARIF, coverage, traces and measurements.
---

# Engineering Review

## Primary architecture principle

> **Every recurring design decision should have one authoritative owner and one obvious place to extend it.**

Start with a behavior that must hold. Identify who makes the decision, which caller relies on it, and what assertion would fail if it changed. Keep reviews read-only unless the user asks for implementation.

| Long-term acceptance criterion | Evidence to check |
|---|---|
| Single Ownership | Trace a real caller to the symbol that decides the rule. Check whether another site independently decides the same outcome. |
| Single Choice | Locate the sole definition of a closed set or the discovery contract for an open set. Show how a second manual list could drift. |
| Locality of Change | Rehearse one more variant. Identify the extension point and explain any production edit outside its responsibility. |
| Open-Closed Principle | For a variant that fits the contract, verify the shared path works without new branches or edits to unrelated consumers. |

**Guardrails against overdesign**

- Allow one responsibility to span files. File counts cannot establish ownership.
- Look for an existing implementation before extracting another abstraction. Reject speculative interfaces and forwarding layers with no behavior.
- Preserve independent business constraints, boundary validation and test expectations. Check a failure that an unsafe merge would hide.

## Match verification to the claim

Choose checks from the task and the actual diff. Start where a defect would first be observable. Consider responsibility, contract, dependencies, behavior, cost and verification as questions to resolve. Skip irrelevant questions and paperwork. A small implementation can carry a large compatibility risk.

- For a local rule, check a representative value and the boundary that could fail. For a [numerical operation](references/evidence.md#verify-a-numerical-operation), use an independent oracle, including applicable derivatives, layout constraints and execution backend.
- Expand to a real consumer when an interface, binding or state transition can change. For shared behavior, check another supported implementation or an intentional rejection. Exercise the real entry point, restart, distributed layout or external consumer only for claims that depend on them.
- Verify efficiency at the scope of the claim. Keep hot-path measurements independent of tracing. A faster kernel supports a kernel claim. A faster workflow needs matched end-to-end evidence.
- Reassess after editing. Stop where the contract and cost relevant to the caller are demonstrably preserved. Reuse applicable results. State remaining uncertainty if evidence is missing. Avoid new layers, duplicated tests and numeric code-size targets.

## Choose the evidence

- Read the contribution guide, CI configuration, package manifests and test commands for the affected components. Identify generated code, external dependencies, and the project's public interfaces. Use existing repository rules before suggesting a new check.
- For a library, check the public API, callers and compatibility. For a service, follow a request through validation, persistence and an error response. For a command-line tool, check arguments, output, exit codes and effects on disk. For a data pipeline, compare ordering, missing inputs and restart behavior. Pick the cases the change can affect.
- Start with the native tools used by each component. Use an existing type checker, compiler, test runner or language server to verify behavior. For a mixed project, trace the contract across the language boundary and test both sides. Use `--sarif OLD NEW` for compatible linter reports. Keep project-specific decisions in the target checkout.
- The review can proceed without the CLI. Inspect the diff, search for callers and reproduce the failure with the available tools. State any missing evidence explicitly. Never install a tool or execute project scripts just because a report or policy mentions them.

## Establish a baseline

1. Find a real caller, a valid input, and an input that should fail. Record observable contracts such as output, ordering, state transitions, and exceptions.
2. Use `--base HEAD` for local edits or the merge base with the target branch for a pull request. If there are unrelated edits, capture a snapshot before starting. Leave existing work and the Git index intact.
3. Locate [review.py](scripts/review.py) relative to this file. For a linked installation, resolve the real path first. Use the installed environment and local binaries. The example assumes the default Codex location. For a different installation set `SKILLS` to the actual parent directory. Run checks inside the target repository. If a requested tool is unavailable, report that check as incomplete.

```bash
SKILLS="${SKILLS:-${CODEX_HOME:-$HOME/.codex}/skills}"
ENGINE="$(cd "$SKILLS/engineering-review" && pwd -P)"
REVIEW="$ENGINE/scripts/review.py"
export PATH="$ENGINE/../../.venv/bin:$ENGINE/node_modules/.bin:$PATH"
python3.12 -B "$REVIEW" --base HEAD
```

```bash
before="$(mktemp)"
python3.12 -B "$REVIEW" --snapshot > "$before"
# After editing, compare this checkout with the saved baseline.
python3.12 -B "$REVIEW" --since "$before"
```

Keep the snapshot outside the repository. It includes paths, hashes, and diagnostics. Remove only the temporary file you created when the review ends. When the repository documents a Python policy, pass the same `--policy FILE` and directory options on both runs. Reuse existing results when they cover the same revision, scope, and rules.

## Investigate the change

Read `scope.checks` as suggestions from the available evidence. Reconcile them with the user's goal and actual contracts. The default scan covers changed sources only. Use `--full` for unchanged Python importers and `--deep --json` when clones or history could change the decision. Inspect `duplicates.pairs`, `history.pairs` and `candidates` with actual callers. Check [language and tool coverage](references/evidence.md#language-and-tool-coverage) before interpreting the result.

Use `--impact path.py:Owner.method` or `--impact op.cu:LINE` for [calls and bindings](references/evidence.md#follow-a-decision). Repeat for related definitions. Distinguish Python calls, registered callbacks and native candidates. Check ambiguity and incomplete parses. Use the project's compiler, build graph or language server for missing evidence. Inspect `boundaries` and `graph.forwarders` for Python design changes.

For repeated Python reviews, [index calls](references/evidence.md#index-python-calls) with `--calls --snapshot` before editing. Compare `--since FILE --json` and inspect added and removed paths, registrations, candidates and unresolved sites. Use `--policy FILE` for agreed import or call boundaries. Verify a critical edge with `--impact` or a focused test.

When a shared design or whiteboard is in scope, pass the JSON report to [Architecture Design](../architecture-design/SKILL.md) if available. Use `--refresh FILE` to update a local snapshot on stdout, keeping the original baseline intact. Check changed relationships against an actual caller and its failure case. In a parallel change, review the merged result against the common baseline so a dependency cycle or duplicated policy spanning two patches stays visible.

For [Single Choice](references/evidence.md#check-single-choice), compare `--deep` results in `duplicates.choices` and `duplicates.functions` with callers and history. Apply the [four criteria](#primary-architecture-principle) to the decision behind a match. Report the failure a stale copy would cause or the independent contract that justifies keeping both sites. A candidate match alone cannot fail a review.

For each candidate, name the domain term, its owner, the result consumers need, and the invariant behind that result. Sketch the current call path and the proposed shorter path. Mentally remove the module. If every caller would have to learn the same state transition, keep the operation together. If only a rename disappears, try a direct call. Check whether another supported implementation fits without changing unrelated callers.

| Signal | Check the evidence | Decide what to change |
| --- | --- | --- |
| Complexity or branch count increased | List the new decisions, their inputs, and their side effects. | Remove repeated checks and unreachable cases first. Extract a function only if it owns a coherent operation. |
| Two implementations look alike | Compare inputs, errors, ordering, commit points, precision, and serialized output. | Share the common operation when its contract matches. Keep independent test expectations and distinct state transitions separate. |
| A dependency crosses a boundary or closes a cycle | Inspect the native dependency graph. For Python, use `--full --json` to find the new edge and any return path. Locate the imported symbol and its caller. | Try passing an existing result. Keep a module if removing it would force several callers to reimplement the decision. |
| Distant files often change together | Use `history.hotspots` and `history.pairs` to find candidates and read the relevant commits. | Identify the actual rule that forces two edits. A shared release schedule can also explain the pattern. |
| A public interface changed | Follow aliases, factories, serialization, recovery, and tests. | Reproduce the change through a real entry point. Retain compatible readers and independent failure cases. |

See the [report reference](references/evidence.md) for metric definitions, custom policy examples, and optional tools. Pick a tool only when its result could change the decision.

## Verify and report

Use [measured evidence](references/evidence.md#measure-a-change) when tests move or execution changes. Compare coverage before and after on identical production sources, including lost branches. For trusted Python test suites, use `--record-coverage` and `--coverage`. Use `--trace` for Python calls or recorded device kernels. Compare untraced performance measurements with `--benchmark` using the project's workload and metric definitions. Avoid executing target code during a read-only review.

- Follow applicable project checks for formatting, lint, types and affected tests. Account for moved code and changes in dependency direction.
- Compare both successful results and expected failures. Check subclasses, dynamic registration, and runtime bindings before treating code as unused. Benchmark hot paths separately with matched inputs.
- Rank findings by impact. For each, give the file and line, caller, failure condition or maintenance cost, smallest useful fix, and verification result. Separate pre-existing findings, regressions, improvements, and unverified paths.
- Exit `0` means the requested checks found no regressions, `1` flags a regression for review, and `2` means the check was incomplete. Renaming or moving code, adding forwarding functions, suppressing rules, or weakening tests can hide a regression. Verify the behavior directly.
