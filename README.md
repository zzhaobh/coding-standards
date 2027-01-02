# Coding Standards

[![Check skills](https://github.com/zzhaobh/coding-standards/actions/workflows/review.yml/badge.svg)](https://github.com/zzhaobh/coding-standards/actions/workflows/review.yml)
[![License](https://img.shields.io/badge/license-BSD--3--Clause-blue)](LICENSE)

Two skills help developers and coding agents decide what a change affects and how to verify it, from a single operation to a distributed framework.

| Skill | Use it to |
| --- | --- |
| [`$architecture-design`](skills/architecture-design/SKILL.md) | Locate the decision and its owner. Choose a code example or [C4 view](skills/architecture-design/references/c4.md), maintain an [editable board](skills/architecture-design/references/boards.md), and [coordinate agents](skills/architecture-design/references/collaboration.md) around shared contracts. |
| [`$engineering-review`](skills/engineering-review/SKILL.md) | Follow a decision from a real caller to an observable effect. Compare changes, test the contract, and check performance with project evidence. |

The local CLI compares Git revisions, finds duplicate code and co-changes, reads reports from other linters, and compares performance measurements. It also includes Python import, complexity, call, and coverage analysis. Each project maintains its own rules and examples.

## Choose the scope from the change

Give the agent the outcome you need. It starts at the decision that can change that outcome and follows the effect until it reaches a verified unchanged contract. A local implementation and a broad verification can make sense together.

| Task | Design evidence | What could catch a mistake? |
| --- | --- | --- |
| Fix a boundary condition in a parser | One example at the public entry point | The smallest failing input and a neighboring valid input |
| Optimize a reduction | Formula, input layout, dispatch and backward binding | Independent values and gradients, actual device selection and matched timing |
| Change a shared framework hook | Existing owner, real callers and binding order | Default behavior, a second consumer or a rejection, and the actual entry point |
| Move a commit across workers | State transitions, ownership and the affected deployment | Failure before and after commit, recovery, and useful throughput at the claimed scale |

The [design guide](skills/architecture-design/references/c4.md#follow-the-effect-of-a-change) explains how to move between these questions. [Review suggestions](skills/engineering-review/references/evidence.md#interpret-the-suggested-scope) use available source and runtime evidence. No score, file count, diagram quota or fixed progression determines acceptance. Reuse the existing implementation, checks and documentation when they answer the question.

## What you can check

| Question | CLI | Implementation and evidence |
| --- | --- | --- |
| What changed across languages? | `--base REF`, `--snapshot`, `--since FILE` | [Git and source snapshots](skills/engineering-review/references/evidence.md#choose-a-baseline) cover supported source paths, including staged, unstaged, and untracked files. |
| Which checks are relevant? | `--json`, `--source-suffix .proto` | Inspect `scope.checks`, affected operator paths and candidate consumers. Include additional project sources when needed. |
| Which design decisions need review? | `board.py MODEL --affected-by REPORT` | Match changed paths to stable IDs and report unmapped files. Keep actual and proposed behavior separate. |
| Does a whiteboard reflect current evidence? | `--refresh SNAPSHOT`, `board.py INPUT VIEW.drawio --check` | Update a review snapshot, then compare editable shapes and relationships without writing. [Generate Mermaid](skills/architecture-design/references/boards.md) from the same evidence. |
| Did the project's linter find a new problem? | `--sarif OLD NEW` | [SARIF 2.1.0](skills/engineering-review/references/evidence.md#compare-linter-reports) compares findings and severity across local reports from the same tools. |
| Did a Python function get harder to maintain? | `--base HEAD` | [Ruff](skills/engineering-review/scripts/review.py) compares complexity, branches, statements, and other diagnostics by lexical scope. |
| Did a helper hide a forbidden Python import? | `--policy FILE`, `--route A.py B.py` | [Grimp and Python AST](skills/engineering-review/scripts/architecture.py) follow indirect imports, including local imports, and report the shortest path. |
| Where are the Python cycles and thin wrappers? | `--full` | Inspect strongly connected components, candidate edges to break cycles, and functions that simply forward their arguments. |
| Who has to learn about the next variant? | `--deep --json` | [Check Single Choice](skills/engineering-review/references/evidence.md#check-single-choice) by comparing repeated option sets, normalized Python bodies, callers and history. |
| Did a change redirect an unchanged caller? | `--calls --snapshot` then `--since FILE --json` | [Index Python calls](skills/engineering-review/references/evidence.md#index-python-calls), check call boundaries and [draw the changes](skills/architecture-design/references/boards.md#inspect-a-python-call-index) with `board.py --changes`. |
| Which implementations might be duplicates? | `--deep` | [jscpd](skills/engineering-review/scripts/impact.py) locates exact, renamed, and similar code. The review combines clone spans, forwarding functions, policy findings, and history by file. |
| Who depends on a Python symbol? | `--impact FILE:LINE` or `--impact FILE:Class.method` | [basedpyright](skills/engineering-review/scripts/impact.py) finds callers, callees, references and tests. [Python AST](skills/engineering-review/scripts/architecture.py) adds local Triton launches and registered autograd callbacks. |
| What might launch a native kernel? | `--impact src/reduce.cu:math::reduce` | [Tree-sitter](skills/engineering-review/scripts/native.py) finds C, C++, CUDA and HIP candidates. Check ambiguous sites and partial parses with the project compiler. |
| Which files change together? | `--history 300` | Find files edited together across languages. For Python, check complexity and edit frequency together. |
| Can a recurring mistake become a rule? | `--policy FILE` | [ast-grep](skills/engineering-review/references/evidence.md#structural-rules) checks structural patterns and verifies a failing and a passing example before scanning. |
| Did a Python test migration lose coverage? | `--record-coverage`, `--coverage OLD NEW` | [coverage.py](skills/engineering-review/scripts/evidence.py) compares executed lines and branch pairs on identical production sources. |
| What actually ran? | `--trace TRACE.json` | [Trace analysis](skills/engineering-review/scripts/evidence.py) separates VizTracer calls from Kineto device kernels and accounts for overlapping streams. |
| Did performance regress? | `--benchmark OLD NEW` | [Compare matched workloads](skills/engineering-review/references/evidence.md#compare-performance) using your own metrics, such as p95 latency, rows per second, memory, or build time. |

For an unfamiliar codebase, start with the project's own test and lint commands. See [language and tool coverage](skills/engineering-review/references/evidence.md#language-and-tool-coverage) before interpreting a clean result.

## Install

The [review instructions](skills/engineering-review/SKILL.md) work with an agent and the tools already in a project. The CLI uses Git and Python 3.12 or later. Install Ruff for Python changes. For the full setup below, include Node.js 22 or later with npm. The shell examples work on macOS and Linux.

```bash
git clone https://github.com/zzhaobh/coding-standards.git
cd coding-standards
python3.12 -m venv .venv
. .venv/bin/activate
export SKILLS="$PWD/skills"
export REVIEW="$SKILLS/engineering-review/scripts/review.py"
export BOARD="$SKILLS/architecture-design/scripts/board.py"
python -m pip install -r "$SKILLS/engineering-review/requirements.txt"
npm install --prefix "$SKILLS/engineering-review" --ignore-scripts --no-package-lock --no-audit --no-fund
export PATH="$SKILLS/engineering-review/node_modules/.bin:$PATH"
python -B "$REVIEW" --deep
```

To install both skills for Codex, run the following in the same shell. This preserves existing entries. Keep the clone in place. Other agents can read each directory containing `SKILL.md` directly.

```bash
dest="${CODEX_HOME:-$HOME/.codex}/skills"
mkdir -p "$dest"
for skill in engineering-review architecture-design; do
  if [ ! -e "$dest/$skill" ] && [ ! -L "$dest/$skill" ]; then
    ln -s "$SKILLS/$skill" "$dest/$skill"
  fi
done
```

In a new shell, activate the environment and restore the exports above. For coverage runs, use a Python environment that also has your target project's test dependencies. When upgrading, refresh the pinned dependencies and capture a new baseline for snapshot schema 4. Only native impact queries load the CUDA grammar. They work without a GPU or compiler.

## Try the architecture workflow

![Retail system landscape showing the order and delivery dependencies](examples/landscape.png)

Use this [system landscape](skills/architecture-design/references/landscape.json) to identify which systems share an order event. Zoom into Checkout to review its storage and publication boundaries. Both views are available as editable source.

| View | Whiteboard | C4-PlantUML |
| --- | --- | --- |
| Retail operations | [landscape.drawio](examples/landscape.drawio) | [landscape.puml](examples/landscape.puml) |
| Order placement | [checkout.drawio](examples/checkout.drawio) | [checkout.puml](examples/checkout.puml) |

For a change spanning several views, follow the [C4 walkthrough](skills/architecture-design/references/c4.md#verify-one-model-across-views). One [Structurizr workspace](skills/architecture-design/references/review.dsl) describes a sample review service through a system landscape, system context, containers, components, publication sequence and staging deployment. A separate on-demand check follows the actual review CLI into its source code.

Open the [editable checkout whiteboard](examples/checkout.drawio) in draw.io. Its [source model](skills/architecture-design/references/checkout.json) describes a synthetic system with an API, a database, a topic and a worker. The [board CLI](skills/architecture-design/scripts/board.py) uses Python 3.12+ alone for a reviewed model. From the clone, reproduce the example or render a real call path through this repository.

```bash
work="$(mktemp -d)"
model="$SKILLS/architecture-design/references/checkout.json"
python -B "$BOARD" "$SKILLS/architecture-design/references/landscape.json" --context checkout --mermaid
python -B "$BOARD" "$model" "$work/checkout.drawio"
python -B "$BOARD" "$model" --mermaid > "$work/checkout.mmd"
python -B "$BOARD" "$model" --plantuml > "$work/checkout.puml"
python -B "$REVIEW" --impact skills/engineering-review/scripts/review.py:inspect --json > "$work/review.json"
python -B "$BOARD" "$work/review.json" "$work/calls.drawio" --include 'skills/engineering-review/*'
```

Open the first file in draw.io, move a shape, add a note, and save uncompressed XML. Repeating the same command preserves the layout. Use `--check` for a dry run. [Render C4-PlantUML locally](skills/architecture-design/references/boards.md#render-c4-plantuml-locally) with the bundled C4 library. [Incremental updates](skills/architecture-design/references/boards.md) cover imports, calls, recorded behavior and design edits. A changed file is a reason to verify an assumption before revising a shared design.

> $architecture-design Trace a failed order through checkout and receipt delivery. Show who owns retries. Compare the current behavior with the proposed change. Give the provider and consumer agents independent tasks and one shared recovery test.

## Review a change

Switch to your target checkout. For a branch review, replace `origin/main` with the intended target. For a repository with [Python import or structural rules](skills/engineering-review/references/evidence.md#write-a-project-policy), add `--policy path/to/boundaries.toml` to both the baseline and review commands.

```bash
python -B "$REVIEW" --base HEAD
base="$(git merge-base HEAD origin/main)"
python -B "$REVIEW" --base "$base" --deep --json
```

For an existing dirty checkout, take a snapshot **before** editing. Snapshots include file paths, hashes, edges, and diagnostics. Keep them local. Concurrent edits count toward the same comparison. Start a new baseline when the policy, snapshot schema, threshold, or Ruff version changes.

```bash
before="$(mktemp)"
python -B "$REVIEW" --snapshot > "$before"
# Edit the target project, then compare against the snapshot.
python -B "$REVIEW" --since "$before" --deep
rm -f -- "$before"
```

### Example reviews

> $engineering-review Check the new reduction. Follow the forward and backward implementations, compare against the reference, and distinguish kernel timing from the cost seen by the caller.

> $architecture-design The worker now confirms progress before persistence. Find the first observable failure on restart and update only the affected design decisions.

> $engineering-review Review the TypeScript client and Go API together. Which callers depend on the old error response? Compare the linter reports and check the failure path.

> $engineering-review Trace the import from the order service into storage. Use the project's Python policy to check whether an intermediate helper hides the dependency.

> $engineering-review Compare two runs of the search benchmark. Check that the index, queries, and concurrency match before reporting p95 latency and throughput.

## Interpret the result

| Exit | Meaning |
| --- | --- |
| `0` | No new or worsened rule findings, lost coverage, or measured regressions above tolerance. Capture commands also return zero on success. |
| `1` | Inspect a new or worsened finding, a lost line or branch, or a benchmark regression. |
| `2` | Incomplete check. Inspect the tool error, inputs, or mismatched baselines. |

Clone pairs, indirect paths, and frequent edits need human review. A static pass does not certify runtime performance. Static checks use temporary source copies and do not execute the target code. Imported reports are data. The CLI never launches the linter that generated them. Only `--record-coverage` explicitly runs a supplied test command. Use it only with trusted code.

See the [report reference](skills/engineering-review/references/evidence.md) and [executable regression tests](tests/test_review.py).

## Contributing and license

The [contribution guide](CONTRIBUTING.md) describes the checks and synthetic fixtures. Original code and skill instructions are licensed under [BSD-3-Clause](LICENSE). See [design sources](SOURCES.md) and [acknowledgments](NOTICE) for upstream credits.
