# Review report reference

## Choose a baseline

| Option | Scope |
| --- | --- |
| `--base REF` | Compare a Git commit with the final working tree. Includes staged, unstaged, deleted, and untracked non-ignored Python files. The index is not reviewed separately. |
| `--snapshot` | Write a local JSON baseline with file hashes, paths, symbols, findings, and dependency edges. Treat it as private because diagnostics can reveal source details. |
| `--since FILE` | Compare against a snapshot from the same checkout. The stored schema, rule selection, policy hash, Ruff version, and complexity limit must match. All edits in the interval count, regardless of author. |
| `--full` | Analyze all Git-visible Python files and compare graph metrics. This also reports existing findings in unchanged files. |
| `--history N` | Inspect the last N non-merge commits from HEAD. Skip commits with more than 30 changed paths. Report up to 20 Python file pairs edited together at least twice, with the individual counts. |
| `--json` | Return the complete report, including the full diagnostic delta. The terminal summary shows selected findings. |

By default the analyzer reviews changed Python paths only. It skips symlinked files and does not descend into Git submodules. History uses the paths recorded at the time of each commit. It does not follow renames. If files changed, each reported pair includes at least one changed path. Otherwise the search covers the entire repository.

## Understand findings

Ruff checks temporary copies with `E9`, `F`, `B006`, `B023`, `B904`, `C901`, `PLR0912`, and `PLR0915`. Both sides use the same isolated configuration, a Python 3.12 syntax target, no cache, and no fixes. The comparison ignores `noqa` suppressions. Run the project's native lint, formatting, type, and test commands separately.

The analyzer matches findings by file, rule, lexical scope, and message, pairing repeated occurrences one at a time. Line shifts alone do not produce a new finding. For excessive complexity, branches, and statements, the comparison uses the measured value when Ruff reports it.

| Change with `--max-complexity 10` | Result | Exit code if this is the only change |
| --- | --- | --- |
| 9 to 12 | `new` | `1` |
| 12 to 16 | `worse` | `1` |
| 15 to 12 | `improved` | `0` |
| 12 to 9 | `removed` | `0` |

A rename or move can appear as removal and addition. Inspect the new location before counting a fix. Graph growth and historical co-changes do not affect the exit code. Exit `2` indicates an incomplete review.

## Read the dependency graph

Each node is a Python file. An edge points from the importer to the imported file. Repeated imports between the same files count once.

- `repository` covers the entire checkout. A policy can also define `production` and `acceptance` directories.
- `combined` uses the same path set on both sides. It includes changed paths, the acceptance directory, and files that directly import that directory in either revision. `added` and `removed` list edges touching this set.
- `internal` counts edges inside the scope. `incoming` and `outgoing` cross its boundary. `direct` is the sum of all three.
- `reachable` counts distinct ordered pairs of different files connected within the scope. `indirect_only` excludes direct edges. `largest_scc` gives the size of the largest strongly connected component. A lone node counts as one.
- `excluding_types` drops edges seen only in the positive branch of `if TYPE_CHECKING` or `if typing.TYPE_CHECKING`. It covers the production directory when configured and otherwise the repository.
- `cycles_on_added_edges` shows up to five return paths for newly added edges after excluding type-only imports. A new edge can join modules already in a cycle.

The parser recognizes relative imports, imports inside functions, and literal absolute names in `importlib.import_module` and `__import__`. It resolves modules from the repository root and supports a conventional `src/` tree when `src/__init__.py` is absent. For scripts with an `if __name__ == "__main__"` guard, it also checks the script directory for unresolved imports.

Static resolution has limits. Inspect re-exports, multiple source roots, platform checks, aliases, runtime injection, attribute access, test doubles, and subprocess calls separately. Confirm a real caller before deleting code.

## Write a project policy

Pass a TOML file with `--policy FILE`. Use repository-relative directory paths ending in `/`. Each rule needs a unique code, a reason, a source glob over dotted module names, and one or more target prefixes. A prefix matches a package, module, or explicitly imported symbol and its descendants.

```toml
production = "store/"
private_packages = ["store"]

[[boundary]]
code = "STORE01"
source = "store.domain.*"
targets = ["store.http", "store.persistence"]
reason = "Domain logic imports a transport or storage implementation"
```

This rule flags `from store.http import Client` inside `store.domain.orders`. The reverse import is allowed. Regular boundary rules skip type-only imports. The built-in `ARCH06` checks explicit private imports across immediate children of `private_packages` and between modules under `scripts`. It also checks type-only imports. List more specific packages first.

## Follow up on a finding

Start with tools already in the repository. Ask which evidence could change the decision before adding a tool. Keep source code local. Avoid installing tools, changing hooks, or contacting external services without authorization.

| Question | Useful evidence |
| --- | --- |
| Why do two files change together? | Use `git log --no-merges -- pathA pathB` and `git show <sha>`. Look for a shared rule or a routine release change. |
| Which import closes a cycle? | Inspect `graph.cycles_on_added_edges`. Grimp's `find_shortest_chain` and `get_import_details` can identify the path. Run `lint-imports` if the project already has Import Linter contracts. |
| Can two implementations share code? | Start with exact matches from jscpd. On versions that support them, use `--ignore-identifiers` or `--similarity` on a small candidate set. Compare precision, errors, and state transitions before extracting code. |
| Who calls this operation? | Follow definitions and references with basedpyright, Code Review Graph, `rg`, or `ast-grep run --lang python -p 'resolve($$$)' <dir>`. Inspect runtime registration and recovery paths. |
| How can we prevent a repeat? | Prefer an existing policy. Consider Ruff `TID251` for a specific symbol or `semgrep --test <rules>` for an existing structural rule. Include an invalid input, a valid lookalike, and an intentional exception. |
| When does this path run? | Use an existing tracer or VizTracer on an authorized reproducer. Separate startup, steady state, and recovery. Benchmark without tracing. |
