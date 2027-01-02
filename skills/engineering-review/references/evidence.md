# Review report reference

## Language and tool coverage

The agent follows the target project's contribution guide, CI checks, and public interfaces. Use the CLI where it can answer a specific question.

| Scope | Evidence | Requirements |
| --- | --- | --- |
| Supported source files | Git changes, snapshots and co-changes | Git and Python 3.12+. Python files in scope also use Ruff. |
| Duplicate candidates | Exact and renamed spans, and structurally similar functions where the language supports them | `--deep` uses the local jscpd binary on temporary source copies. Check `duplicates.files` for the number scanned. |
| Reports from any language | Changes in linter findings and severity | Two [local SARIF reports](#compare-linter-reports) from the same toolchain |
| Any workload | Throughput, latency, resource costs, or other numeric metrics | Two [matching measurement files](#compare-performance) |
| Python files | Complexity, import paths, forwarding functions, cycles, and structural rules | Ruff, Python AST, Grimp for the graph and ast-grep for structural rules |
| Python definitions and execution | Symbol references, test coverage, recorded function calls | basedpyright, coverage.py and VizTracer as needed |

[Source discovery](../scripts/review.py) includes `py`, `js`, `jsx`, `mjs`, `cjs`, `ts`, `tsx`, `mts`, `cts`, `vue`, `svelte`, `astro`, `go`, `rs`, `java`, `kt`, `kts`, `scala`, `cs`, `swift`, `c`, `h`, `cc`, `cpp`, `cxx`, `hpp`, `rb`, `php`, `lua`, `sql`, `sh`, `bash`, `dart`, `ex`, `exs` and `clj`. Check other files, generated code, manifests and configuration with `git diff` and the repository's tools. SARIF findings can refer to any local source path.

`files` and `lines` count all supported sources in scope. `python_files` reports the subset with native Python analysis. The import graph covers only this subset and is omitted in a project without Python. For a web client and service, check the shared request schema and run both native test suites. A Python import graph cannot establish compatibility across an HTTP boundary.

## Choose a baseline

| Option | Scope |
| --- | --- |
| `--base REF` | Compare a Git commit with the final working tree. Includes staged, unstaged, deleted, and untracked non-ignored source files. The index is not reviewed separately. |
| `--snapshot` | Write a local JSON baseline with file hashes, paths, symbols, findings, and dependency edges. Treat it as private because diagnostics can reveal source details. |
| `--since FILE` | Compare against a snapshot from the same checkout. The stored schema, rule selection, policy hash, Ruff version, and complexity limit must match. All edits in the interval count, regardless of author. |
| `--full` | Count all Git-visible supported source files and compare Python graph metrics. This also reports existing findings in unchanged files. |
| `--history N` | Inspect the last N non-merge commits from HEAD. Skip commits with more than 30 changed paths. Report up to 20 source file pairs edited together at least twice, with the individual counts. |
| `--json` | Return the complete report, including the full diagnostic delta. The terminal summary shows selected findings. |

By default the analyzer reviews changed source paths only. A Python policy, a directory override, `--route`, `--impact`, `--history`, or `--deep` requires the full tree. This includes unchanged callers when a helper changes. `--deep` selects 300 historical commits unless a nonzero window is supplied. It skips symlinked files and does not descend into Git submodules. History uses the paths recorded at the time of each commit. It does not follow renames. If files changed, each reported pair includes at least one changed path. Otherwise the search covers the entire repository.

## Understand findings

Ruff checks temporary copies with `E9`, `F`, `B006`, `B023`, `B904`, `C901`, `PLR0912`, and `PLR0915`. Both sides use the same isolated configuration, a Python 3.12 syntax target, no cache, and no fixes. The comparison ignores `noqa` suppressions. Run the project's native lint, formatting, type, and test commands separately.

The analyzer matches findings by file, rule, lexical scope, and message, pairing repeated occurrences one at a time. Line shifts alone do not produce a new finding. For excessive complexity, branches, and statements, the comparison uses the measured value when Ruff reports it.

| Change with `--max-complexity 10` | Result | Exit code if this is the only change |
| --- | --- | --- |
| 9 to 12 | `new` | `1` |
| 12 to 16 | `worse` | `1` |
| 15 to 12 | `improved` | `0` |
| 12 to 9 | `removed` | `0` |

A rename or move can appear as removal and addition. Inspect the new location before counting a fix. Graph growth and historical co-changes do not affect the exit code. Exit `2` indicates an incomplete review. The current snapshot schema is 3. Take a new snapshot when upgrading from a Python-only snapshot or changing the policy or directory options.

## Compare linter reports

Export two self-contained [SARIF 2.1.0](https://docs.github.com/en/code-security/reference/code-scanning/sarif-files/sarif-support) reports with the same tool versions, rules, inputs and scope on the two revisions. Use the project's existing linter or CI artifacts. Keep the reports local because diagnostic messages can include source text.

```bash
python -B "$REVIEW" --sarif before.sarif after.sarif --json
```

This imports the reports as data. It never starts the producer or follows remote references. The CLI compares the tool names and available versions, rejects failed invocations, and uses the first physical location of each failing result. Use paths relative to the checkout root, or local file URIs resolving inside that checkout. Export with an explicit `ruleId`, `message.text`, file URI and positive `region.startLine`. Normalize other source roots before comparison. External property files and location-free findings require a different export.

The tool name qualifies the rule ID. Repeated findings match by path, rule and message. Values 1, 2 and 3 represent note, warning and error. A higher level counts as a regression. Accepted suppressions and level `none` are omitted. The report's `sarif` section identifies the imported runs. Their findings are included in `delta` alongside any built-in checks. Compare like with like. An imported report can repeat a check already run locally.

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

Maintain the policy in the repository that owns the code. Pass a TOML file with `--policy FILE`. The optional `--acceptance-dir DIR` and `--scripts-dir DIR` override the corresponding directory settings for another checkout layout. Keep them identical on snapshot and comparison runs. Use repository-relative directory paths ending in `/`. Each rule needs a unique code, a reason, a source glob over dotted module names, and one or more target prefixes. A prefix matches a package, module, or explicitly imported symbol and its descendants.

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
- `duplicates` reports the files analyzed by jscpd and pairs of source spans. The scan uses 60 tokens, six lines, identifier normalization, up to two gap lines, and structural similarity for eligible functions. Some files are too small or excluded by the detector. No source fragments are copied into the final report.
- `graph.forwarders` lists undecorated functions returning a single call with unchanged positional arguments and the file's runtime importer count. Check whether the name expresses a useful domain contract. `graph.cycle_breakers` contains Grimp's proposed edges for the runtime graph. These edges may not be safe or minimal to remove.
- `history.hotspots` ranks files by edits times the highest reported C901 complexity. The newer half of eligible commits supplies `recent`, the rest supply `older`. A missing `previous` means no prior above-threshold value for that path.
- `impact` accepts a definition line or an unambiguous qualified name such as `src/store/api.py:Checkout.submit`. Repeat the flag for multiple queries. The session keeps each requested document open throughout the batch so querying a caller first does not hide it from later queries. The resolved `definition` retains the line. Results add `qualified` for owners and sites, and callers distinguish the definition `line` from call-site `lines`. Generated code, custom source paths, dependencies, and dynamic dispatch may affect resolution. Test references are candidates for a run. Verify them on the project environment.

For a maintained [architecture board](../../architecture-design/references/boards.md), `--refresh OLD.json > NEXT.json` updates a local snapshot from the same checkout and settings. Hashes are recomputed. With stable membership and no transitive boundary policy, the analyzer replaces the changed files' outgoing edges, entry points, line counts and findings. A membership change or transitive rule triggers a full analysis when sources change. Use a fresh snapshot after changing the analyzer. Keep the original baseline for `--since`. The update is independent of call queries, which require fresh language-server evidence.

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

## Compare performance

Define the workload and metric names in the target project. Use descriptive units in the names. Preserve raw measurements and normalize each untraced run into a local JSON file. One direction group is sufficient. For example, the following result describes a search service.

```json
{
  "workload": {"endpoint": "/search", "fixture": "index-v2", "clients": 8, "window": "60s warm"},
  "higher_is_better": {"requests_per_second": 500},
  "lower_is_better": {"p95_ms": 20, "rss_mib": 100}
}
```

```bash
python -B "$REVIEW" --benchmark before.json after.json --tolerance 1 --json
```

The workload is a nonempty object and must match exactly. Include input identity, concurrency, environment and measurement window as appropriate. Keep the revision under test outside it. Both files need the same unique metric names, units and directions. A metric requires a positive baseline and a finite, nonnegative new value. Traced runs, changed directions and mismatched workloads return exit 2. Convert older project-specific measurements in their owning repository before comparing them.

The report includes both values, percentage change, direction, and a regression flag. The default tolerance is 1 percent. A drop from 500 to 490 requests/s triggers a review. An increase from 100 to 101 MiB falls within tolerance. Run a functional check as well. A faster service returning incomplete results still fails its contract.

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
