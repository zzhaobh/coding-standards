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

By default the analyzer reviews changed Python paths only. A policy with import boundaries, `--route`, `--impact`, `--history`, or `--deep` requires the full tree. This includes unchanged callers when a helper changes. `--deep` selects 300 historical commits unless a nonzero window is supplied. It skips symlinked files and does not descend into Git submodules. History uses the paths recorded at the time of each commit. It does not follow renames. If files changed, each reported pair includes at least one changed path. Otherwise the search covers the entire repository.

## Understand findings

Ruff checks temporary copies with `E9`, `F`, `B006`, `B023`, `B904`, `C901`, `PLR0912`, and `PLR0915`. Both sides use the same isolated configuration, a Python 3.12 syntax target, no cache, and no fixes. The comparison ignores `noqa` suppressions. Run the project's native lint, formatting, type, and test commands separately.

The analyzer matches findings by file, rule, lexical scope, and message, pairing repeated occurrences one at a time. Line shifts alone do not produce a new finding. For excessive complexity, branches, and statements, the comparison uses the measured value when Ruff reports it.

| Change with `--max-complexity 10` | Result | Exit code if this is the only change |
| --- | --- | --- |
| 9 to 12 | `new` | `1` |
| 12 to 16 | `worse` | `1` |
| 15 to 12 | `improved` | `0` |
| 12 to 9 | `removed` | `0` |

A rename or move can appear as removal and addition. Inspect the new location before counting a fix. Graph growth and historical co-changes do not affect the exit code. Exit `2` indicates an incomplete review. Schema 2 snapshots must be taken with the updated CLI. Refresh snapshots whenever the policy changes.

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

A boundary follows runtime import chains through the whole repository. The report preserves direct sites and gives one shortest witness per indirect source and target prefix. Broad configuration packages can connect unrelated symbols. Treat the path as a reason to inspect value flow. A symbol rule matches explicit imports and literal dynamic module names. It cannot resolve every attribute access or computed import.

## Structural rules

Use a structural pattern for a recurring decision that an import rule alone cannot identify. The same policy file can contain both kinds. Each pattern needs a valid and an invalid Python snippet. The analyzer verifies both with ast-grep before examining target files. A bad example or repeated rule ID fails the review.

```toml
[[pattern]]
code = "STORE02"
source = "store.domain.*"
reason = "Domain logic chooses a concrete database"
pattern = "isinstance($VALUE, SqlDatabase)"
invalid = "isinstance(db, SqlDatabase)"
valid = "isinstance(db, DatabaseProtocol)"
```

## Follow a decision

```bash
python -B "$REVIEW" --deep --json
python -B "$REVIEW" --route src/store/service.py src/store/cache.py
python -B "$REVIEW" --impact src/store/service.py:42 --json
```

- `candidates` groups files with multiple signals. Changed files come first. Match clone spans to the recorded symbol and check callers before deciding to merge.
- `duplicates` reports the files analyzed by jscpd and pairs of source spans. Its Python scan uses 60 tokens, six lines, identifier normalization, up to two gap lines, and structural similarity for eligible functions. Some files are too small or excluded by the detector. No source fragments are copied into the final report.
- `graph.forwarders` lists undecorated functions returning a single call with unchanged positional arguments and the file's runtime importer count. Check whether the name expresses a useful domain contract. `graph.cycle_breakers` contains Grimp's proposed edges for the runtime graph. These edges may not be safe or minimal to remove.
- `history.hotspots` ranks files by edits times the highest reported C901 complexity. The newer half of eligible commits supplies `recent`, the rest supply `older`. A missing `previous` means no prior above-threshold value for that path.
- `impact` uses a definition line, including the `def` or `class` keyword. Repeat the flag for multiple queries in one basedpyright session. The temporary workspace contains the Git-visible Python files. Generated code, custom source paths, dependencies, and dynamic dispatch may affect resolution. Test references are candidates for a run. Verify them on the project environment.

## Measure a change

Only run trusted tests with authorization. For test migrations, use a production subdirectory separate from tests. Run the command from the repository root in an environment containing coverage.py and the target project's test dependencies. Put this option last. Test output goes to stderr and the capture goes to stdout.

```bash
old="$(mktemp)"
new="$(mktemp)"
python -B "$REVIEW" --record-coverage src/store -m pytest tests/test_old.py > "$old"
python -B "$REVIEW" --record-coverage src/store -m pytest tests/test_new.py > "$new"
python -B "$REVIEW" --coverage "$old" "$new" --json
```

Each capture uses a fresh coverage.py database with branch measurement enabled and project coverage overrides disabled. Both captures and the current production tree must have the same source hashes. A test failure, an empty run, or mismatched inputs make the check incomplete. Any lost line or branch is a regression even if other files gained coverage. Inspect skipped and deselected cases independently.

For a trusted diagnostic run, capture a narrow scope using VizTracer. Use the physical checkout path. The report rejects an overflowed buffer or a trace with no local Python events. It reconstructs parent and child spans separately by process and thread. Inclusive durations overlap. Do not use them as throughput measurements.

```bash
trace="$(mktemp -d)/trace.json"
python -m viztracer -o "$trace" --include_files "$(pwd -P)/src/store" -- tests/reproduce.py
python -B "$REVIEW" --trace "$trace" --json
```

Keep captures local and remove them after use. The trace itself may contain sensitive data.

## Follow up on a finding

Start with tools already in the repository. Ask which evidence could change the decision before adding a tool. Keep source code local. Avoid installing tools, changing hooks, or contacting external services without authorization.

| Question | Useful evidence |
| --- | --- |
| Why do two files change together? | Use `git log --no-merges -- pathA pathB` and `git show <sha>`. Look for a shared rule or a routine release change. |
| Which import closes a cycle? | Inspect `graph.cycles_on_added_edges`. Grimp's `find_shortest_chain` and `get_import_details` can identify the path. Run `lint-imports` if the project already has Import Linter contracts. |
| Can two implementations share code? | Start with exact matches in `duplicates.pairs`. Inspect the renamed and similar candidates next. Compare precision, errors, and state transitions before extracting code. |
| Who calls this operation? | Follow definitions and references with basedpyright, Code Review Graph, `rg`, or `ast-grep run --lang python -p 'resolve($$$)' <dir>`. Inspect runtime registration and recovery paths. |
| How can we prevent a repeat? | Prefer an existing policy. Consider Ruff `TID251` for a specific symbol or `semgrep --test <rules>` for an existing structural rule. Include an invalid input, a valid lookalike, and an intentional exception. |
| When does this path run? | Use an existing tracer or VizTracer on an authorized reproducer. Separate startup, steady state, and recovery. Benchmark without tracing. |
