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
| Python definitions and execution | Symbol references, local operator bindings, test coverage, recorded function calls | Python AST, basedpyright, coverage.py and VizTracer as needed |
| C, C++, CUDA and HIP | Syntactic callers, callees, template launches and ambiguous targets | `--impact` uses the pinned Tree-sitter CUDA grammar. Check against the project build. |
| Device work | Recorded kernels grouped by device and stream, overlapping intervals merged per device | `--trace` with a single host's Kineto Chrome trace |

[Source discovery](../scripts/review.py) includes `py`, `pyi`, `js`, `jsx`, `mjs`, `cjs`, `ts`, `tsx`, `mts`, `cts`, `vue`, `svelte`, `astro`, `go`, `rs`, `java`, `kt`, `kts`, `scala`, `cs`, `swift`, `c`, `h`, `cc`, `cpp`, `cxx`, `hh`, `hpp`, `hxx`, `cu`, `cuh`, `hip`, `hiph`, `rb`, `php`, `lua`, `sql`, `sh`, `bash`, `dart`, `ex`, `exs` and `clj`. Repeat `--source-suffix .proto` or similar for project-specific text sources. This extends discovery, hashing, comparisons and history. Semantic analysis still needs a supported parser or a project tool. Inspect generated code, manifests and other inputs separately. SARIF findings can refer to any local source path.

`files` and `lines` count all supported sources in scope. `python_files` reports the subset with native Python analysis. The import graph covers only this subset and is omitted in a project without Python. For a web client and service, check the shared request schema and run both native test suites. A Python import graph cannot establish compatibility across an HTTP boundary.

## Interpret the suggested scope

The CLI reads evidence. The agent reads the task and decides which claims to verify. `scope.checks` offers independent suggestions. They have no effect on the exit code. Use the smallest check that would fail for the defect in question, then follow any consequence it cannot rule out.

| Evidence in this run | What to inspect |
| --- | --- |
| A changed source or queried symbol | `behavior` starts with one outcome and a counterexample. A comment-only edit may need only inspection. |
| `scope.operators` lists device files or local operator definitions in the selection and its visible direct dependencies | `operator` suggests a reference comparison. Confirm whether the edited operation actually affects computation, binding or dispatch. Recorded device kernels also suggest this check. |
| `scope.consumers` lists runtime importers of changed files or cross-file callers of queried symbols | `consumer` suggests checking the contract they use. Importers can include unrelated functions. A changed-only scan can miss unchanged consumers. Use `--impact` for a definition or `--full` to include unchanged importers. |
| A full graph reports a runtime import change, a local binding changed, or a requested route was found | `boundary` suggests checking the affected decision and failure path. Confirm who owns the contract before moving code or updating a diagram. |
| Matched benchmark input | `cost` asks whether the measurement covers the actual result promised to users. |

These signals can coexist. A single changed return value can break an external contract without causing any graph change. Read published interfaces, state formats, worker configuration and callers outside the checkout when relevant. An empty list gives no assurance about code outside the scan. See [design examples across scales](../../architecture-design/references/c4.md#follow-the-effect-of-a-change).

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

A rename or move can appear as removal and addition. Inspect the new location before counting a fix. Graph growth and historical co-changes do not affect the exit code. Exit `2` indicates an incomplete review. Snapshot schema 4 records the suffix set and local operator bindings. Capture a fresh baseline after upgrading from schema 3. Keep suffixes and project settings consistent through `--refresh` and `--since`.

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

The parser recognizes relative imports, imports inside functions, and literal absolute names in `importlib.import_module` and `__import__`. It resolves modules from the repository root and supports a conventional `src/` tree when `src/__init__.py` is absent. For scripts with an `if __name__ == "__main__"` guard, the script directory can resolve a missing import. This search continues through reachable sibling helpers. An unrelated file in that directory does not inherit the search path.

Static resolution has limits. Inspect re-exports, multiple source roots, platform checks, aliases, runtime injection, attribute access, test doubles, and subprocess calls separately. Confirm a real caller before deleting code.

## Index Python calls

For one definition start with `--impact`. For changes to shared wiring or repeated reviews, index the checkout once. Use the [review environment](../SKILL.md#establish-a-baseline). Keep snapshots local. They include paths, identifiers, diagnostics and hashes. Treat them as sensitive even though the call index omits source bodies and hashes string keys.

```bash
set -o pipefail
work="$(mktemp -d)"
python -B "$REVIEW" --calls --snapshot | gzip -1 > "$work/before.json.gz"
# Edit the project. Keep the baseline intact.
python -B "$REVIEW" --since "$work/before.json.gz" --json > "$work/change.json"
python -B "$REVIEW" --refresh "$work/before.json.gz" | gzip -1 > "$work/current.json.gz"
```

Plain JSON works too. `--calls --base HEAD --json` compares against Git directly. `--since` and `--refresh` inherit the index from the saved snapshot. Start a new baseline when enabling indexing on an older snapshot or changing policy. Pass the same policy options every time. A comparison can exit 1 with a usable report. Exit 2 means incomplete evidence.

- `call_graph.nodes` maps `path.py:qualified.name` to a definition line. Module statements use `<module>`. Each edge has `[source, relation, target, site_line]`. Comparisons add `call_graph.changes.added` and `removed` with the first three fields. A line move, ordering change or repeated call can leave these sets unchanged.
- `calls` records a syntactically resolved target, including explicit imports and re-exports. `may call` marks possible dispatch through aliases, a typed receiver, single inheritance, a simple factory or a literal registry key. `registers` records a possible callback binding. Operator launches and backward bindings retain their own labels. None establish execution.
- Read `unresolved` as `[source, expression, line, relation]` and `external` as a count of sites classified outside the project or as builtins. Inspect dynamic keys, decorators, monkey patches, competing definitions, multiple inheritance and runtime discovery at the source. Constructors and callbacks may run code absent from this graph. Confirm sensitive paths with tests or traces. Missing edges cannot justify deleting code.
- Indexed snapshots keep file-local `call_facts`. Refresh checks file hashes, reparses changed files and affected script neighbors, then links calls across the checkout again. Adding or removing files or enforcing transitive import boundaries triggers a full parse after a change. A comparison with `--deep` or `--impact` also inspects the current sources in full. Keep these separate from quick refreshes.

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

To constrain a call path independently of imports, use a source glob over dotted, qualified names and target prefixes. This rule enables the index automatically.

```toml
[[call_boundary]]
code = "FLOW01"
source = "store.api.submit"
targets = ["store.backend.write"]
reason = "Submission must use the durable queue"
```

The report gives a shortest witness per matching source and target prefix through `calls` edges, including intermediate functions. It skips inferred methods, callbacks and other candidate links. A change in a helper can create a finding on an unchanged caller. Test a violating and an allowed path before enforcing the rule. Inspect dynamic dispatch separately.

## Check Single Choice

Identify which decision a new variant changes. Ask what would fail if the next addition were made only at the expected owner. For example, a command parser can reject a valid new exporter when it maintains a separate list of format names. Derive its choices from the existing export table if both represent the same public contract. A versioned wire protocol or an authorization policy can intentionally support a smaller set.

Use `--deep --json` to find leads alongside the existing clone detector and co-change history.

- `duplicates.choices` groups identical unordered sets of at least two distinct string literals in Python `Literal` types, simple `match` cases, same-selector `if/elif` equality chains and dictionaries of named references. Inspect each symbol and line. Names of alternatives stay out of these groups. Different sets, computed values, aliases and registry discovery need manual review. Search for a recent variant and check what changed alongside its declaration.
- `duplicates.functions` groups substantial Python bodies after local renaming and normalization of a terminal return guard or conditional expression. It keeps operator, operand order, member and literal distinctions. Nested scopes and short bodies are skipped. Check defaults, side effects, receiver semantics and independent reasons to change before sharing behavior.

Neither signal fails the review. Report a repeated decision only after confirming the contract and a real way for the sites to drift. Rehearse another variant and verify existing behavior, unknown inputs and the affected caller. Do not merge tests, independent policy or unrelated features to shrink a count.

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
- `--impact` accepts a definition line or an unambiguous qualified name such as `src/store/api.py:Checkout.submit`. Repeat it for related symbols. Python documents stay open throughout the batch. The resolved `definition` retains the line. Results include `qualified` names and distinguish the caller definition `line` from call-site `lines`. Dynamic dispatch may be absent. Test references are candidates for a run.
- Python `impact[].bindings` records explicit local relationships incident to a queried symbol. The AST recognizes top-level `@triton.jit` kernels invoked with a grid, direct or wrapped in `torch.library.wrap_triton`, and `register_autograd` callbacks on local `triton_op` or `custom_op` definitions. Each entry includes the source, relation, target and line. Check imported kernels, shadowed names, factories and computed registrations manually. A backward registration establishes a callback to verify when gradients are requested. Ordinary direct calls remain separate.
- When the wiring changes, top-level `bindings.added` and `bindings.removed` compare `[path, source, relation, target]` even without an impact query. Reordering or repeating the same relationship can leave this set unchanged. Check call counts and ordering with runtime evidence.
- For C, C++, CUDA or HIP, try `--impact src/reduce.cu:math::reduce` or `--impact src/reduce.cuh:42`. Tree-sitter parses isolated sources, including templates, `<<<...>>>` and simple `hipLaunchKernelGGL` sites. Native results carry `evidence: syntax`. The verbs `may call` and `may launch` mark possible matches. References cover matched call sites. `ambiguous` preserves competing matches without inventing edges. `parse_errors` identifies files with partial parsing, including recovered annotation macros. Confirm overloads, aliases, build flags, generated code and host bindings with the compiler or a trusted trace. No preprocessor or build command runs.

For a maintained [architecture board](../../architecture-design/references/boards.md), `--refresh OLD.json > NEXT.json` updates a local snapshot from the same checkout and settings. Hashes are recomputed. With stable membership and no transitive boundary policy, the analyzer replaces the changed files' outgoing edges, local bindings, entry points, line counts and findings. In a touched script directory it rechecks Python siblings because the entry point can change their import resolution. A membership change or transitive rule triggers a full analysis when sources change. Use a fresh snapshot after changing the analyzer. Keep the original baseline for `--since`. Rerun impact queries to refresh symbol evidence.

## Verify a numerical operation

Start with the mathematical result, its callers and the input restrictions. Use the project's existing test harness. Choose examples that can distinguish the proposed implementation from a plausible defect. For an operation without numerical output, use its observable invariant instead.

1. **Choose an independent oracle.** For a weighted reduction, compare against a simple sum or trusted contraction. Include an uneven tail, a shared or sliced input and an empty case if supported. Check shape, dtype, device, mutation, aliasing and the documented treatment of invalid inputs where relevant. Derive tolerances from the accumulation precision and the project's error budget.
2. **Check derivatives when promised.** Compare each input gradient with the reference using the same upstream gradient. Check the owners of broadcast views. Use [gradcheck](https://docs.pytorch.org/docs/2.16/generated/torch.autograd.gradcheck.gradcheck.html) on suitable differentiable inputs. For a restricted precision or overlapping layout, compare with an independent higher-precision implementation where feasible. [opcheck](https://docs.pytorch.org/docs/2.16/library.html#torch.library.opcheck) checks library registration and integration. It leaves numerical correctness to the reference and derivative tests.
3. **Trace the real selection.** Inspect eligibility, default behavior, dispatch and [registered backward execution](https://docs.pytorch.org/tutorials/recipes/torch_compile_user_defined_triton_kernel_tutorial.html). Verify the chosen callable on the worker before claiming it ran. Exercise compilation, recomputation, an unsupported layout or checkpoint restore only if affected. A CPU oracle can validate the reference and error handling. Retain a separate device check for device-only behavior.
4. **Measure the promised outcome.** Warm up compilation and allocation. For asynchronous work use [device events or synchronization](https://docs.pytorch.org/docs/2.16/notes/cuda.html#asynchronous-execution) at the measurement boundaries. Cover all relevant streams. Compare matching shapes, layouts, precision, runtime versions and hardware. For a workflow claim also compare the same useful output, elapsed work and peak memory through the normal entry point. Avoid adding synchronization to the production loop.

A change to the reduction formula may end at the reference test. Moving a backward registration requires a gradient through the consumer. Moving the operation across a worker boundary can change communication, retry behavior and end-to-end cost. Keep those claims separate.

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

For a device run, supply a single local [Kineto Chrome export](https://docs.pytorch.org/docs/2.16/profiler.html#torch.profiler.profile.export_chrome_trace) to the same `--trace` option. Both `.json` and `.json.gz` work. The reader accepts complete `X` events with `cat=kernel`, a name, numeric `args.device` and `args.stream` IDs, a timestamp and duration in microseconds. It excludes launch API events from device work. `trace.kernels` sums calls and durations per device, stream and name. `trace.device_active_us` merges overlapping kernel intervals on each device. Two four-microsecond kernels overlapping for two microseconds have eight microseconds of summed work and six of observed device time.

Keep one host and consistent device IDs per trace. The interval union omits gaps, unrecorded work and transfers. It cannot establish occupancy, end-to-end latency or which host function launched a kernel. Inspect profiler correlations separately. A kernel-only recording has zero Python calls. Keep captures local and remove them after use. Names and traces may contain sensitive data.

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
