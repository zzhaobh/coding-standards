---
name: engineering-review
description: Review Python changes for complexity, duplicate decisions, dependency cycles, and regressions. Use during development, refactoring, pull request review, and technical debt analysis to compare the working tree with a commit or a pre-edit snapshot.
---

# Engineering Review

Start with a behavior that must hold. Identify who makes the decision, which caller relies on it, and what assertion would fail if it changed. Keep reviews read-only unless the user asks for implementation. For a small change, use only the relevant checks.

## Establish a baseline

1. Read the repository's contribution guide and existing checks. Find a real caller, a valid input, and an input that should fail. Record observable contracts such as output, ordering, state transitions, and exceptions.
2. Use `--base HEAD` for local edits or the merge base with the target branch for a pull request. If there are unrelated edits, capture a snapshot before starting. Leave existing work and the Git index intact.
3. Set `REVIEW` to the absolute path of [review.py](scripts/review.py) in this skill. Run it inside the target Git repository with Python 3.12+, Git, and Ruff on `PATH`. If a tool is unavailable, continue with the checks you can perform and identify the missing evidence.

```bash
before="$(mktemp)"
python3.12 -B "$REVIEW" --snapshot > "$before"
# After editing, compare this checkout with the saved baseline.
python3.12 -B "$REVIEW" --since "$before"
```

Keep the snapshot outside the repository. It includes paths, hashes, and diagnostics. Remove only the temporary file you created when the review ends. For TitanInfra, pass the same `--policy` on both runs. Reuse existing results when they cover the same revision, scope, and rules.

## Investigate the change

| Signal | Check the evidence | Decide what to change |
| --- | --- | --- |
| Complexity or branch count increased | List the new decisions, their inputs, and their side effects. | Remove repeated checks and unreachable cases first. Extract a function only if it owns a coherent operation. |
| Two implementations look alike | Compare inputs, errors, ordering, commit points, precision, and serialized output. | Share the common operation when its contract matches. Keep independent test expectations and distinct state transitions separate. |
| A dependency crosses a boundary or closes a cycle | Use `--full --json` to find the new edge and any return path. Locate the imported symbol and its caller. | Try passing an existing result. Keep a module if removing it would force several callers to reimplement the decision. |
| Distant files often change together | Use `--history 300` to find candidates and read the relevant commits. | Identify the actual rule that forces two edits. A shared release schedule can also explain the pattern. |
| A public interface changed | Follow aliases, factories, serialization, recovery, and tests. | Reproduce the change through a real entry point. Retain compatible readers and independent failure cases. |

See the [report reference](references/evidence.md) for metric definitions, custom policy examples, and optional tools. Pick a tool only when its result could change the decision.

## Verify and report

- Run the project's own formatter checks, lint, type checks, and affected tests. Use `--full` to account for moved code and changes in dependency direction.
- Compare both successful results and expected failures. Check subclasses, dynamic registration, and runtime bindings before treating code as unused. Benchmark hot paths separately with matched inputs.
- Rank findings by impact. For each, give the file and line, caller, failure condition or maintenance cost, smallest useful fix, and verification result. Separate pre-existing findings, regressions, improvements, and unverified paths.
- Exit `0` means no new or worsened findings, `1` flags a regression for review, and `2` means the check was incomplete. Renaming or moving code, adding forwarding functions, suppressing rules, or weakening tests can hide a regression. Verify the behavior directly.
