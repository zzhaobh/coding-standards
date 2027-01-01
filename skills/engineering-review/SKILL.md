---
name: engineering-review
description: Review Python changes for complexity, duplicate decisions, dependency cycles, and regressions. Use during development, refactoring, pull request review, and technical debt analysis to compare the working tree with a commit or a pre-edit snapshot.
---

# Engineering Review

Start with a behavior that must hold. Identify who makes the decision, which caller relies on it, and what assertion would fail if it changed. Keep reviews read-only unless the user asks for implementation. For a small change, use only the relevant checks.

## Establish a baseline

1. Read the repository's contribution guide and existing checks. Find a real caller, a valid input, and an input that should fail. Record observable contracts such as output, ordering, state transitions, and exceptions.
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

Keep the snapshot outside the repository. It includes paths, hashes, and diagnostics. Remove only the temporary file you created when the review ends. For TitanInfra, pass the same `--policy` on both runs. Reuse existing results when they cover the same revision, scope, and rules.

## Investigate the change

For a cross-module change, run `--deep --json` with the selected baseline. Read `candidates` first. Pick the affected decision with the greatest cost to its callers. Inspect the concrete lines in `duplicates.pairs`, `boundaries`, and `graph.forwarders`. Use `--impact path.py:LINE` at the definition to find its real callers, callees, and tests. Repeat the option for related definitions in one session.

For each candidate, name the domain term, its owner, the result consumers need, and the invariant behind that result. Sketch the current call path and the proposed shorter path. Mentally remove the module. If every caller would have to learn the same state transition, keep the operation together. If only a rename disappears, try a direct call. Check whether another supported implementation fits without changing unrelated callers.

| Signal | Check the evidence | Decide what to change |
| --- | --- | --- |
| Complexity or branch count increased | List the new decisions, their inputs, and their side effects. | Remove repeated checks and unreachable cases first. Extract a function only if it owns a coherent operation. |
| Two implementations look alike | Compare inputs, errors, ordering, commit points, precision, and serialized output. | Share the common operation when its contract matches. Keep independent test expectations and distinct state transitions separate. |
| A dependency crosses a boundary or closes a cycle | Use `--full --json` to find the new edge and any return path. Locate the imported symbol and its caller. | Try passing an existing result. Keep a module if removing it would force several callers to reimplement the decision. |
| Distant files often change together | Use `history.hotspots` and `history.pairs` to find candidates and read the relevant commits. | Identify the actual rule that forces two edits. A shared release schedule can also explain the pattern. |
| A public interface changed | Follow aliases, factories, serialization, recovery, and tests. | Reproduce the change through a real entry point. Retain compatible readers and independent failure cases. |

See the [report reference](references/evidence.md) for metric definitions, custom policy examples, and optional tools. Pick a tool only when its result could change the decision.

## Verify and report

Use [measured evidence](references/evidence.md#measure-a-change) when tests move or execution changes. For trusted test suites, run `--record-coverage` separately before and after the migration on identical production sources. Pass both files to `--coverage`. Use `--trace` for observed calls and the TitanInfra guide for matched benchmarks. Avoid executing target code during a read-only review.

- Run the project's own formatter checks, lint, type checks, and affected tests. Use `--full` to account for moved code and changes in dependency direction.
- Compare both successful results and expected failures. Check subclasses, dynamic registration, and runtime bindings before treating code as unused. Benchmark hot paths separately with matched inputs.
- Rank findings by impact. For each, give the file and line, caller, failure condition or maintenance cost, smallest useful fix, and verification result. Separate pre-existing findings, regressions, improvements, and unverified paths.
- Exit `0` means the requested checks found no regressions, `1` flags a regression for review, and `2` means the check was incomplete. Renaming or moving code, adding forwarding functions, suppressing rules, or weakening tests can hide a regression. Verify the behavior directly.
