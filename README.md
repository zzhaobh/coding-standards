# Coding Standards

[![Check skills](https://github.com/zzhaobh/coding-standards/actions/workflows/review.yml/badge.svg)](https://github.com/zzhaobh/coding-standards/actions/workflows/review.yml)
[![License](https://img.shields.io/badge/license-BSD--3--Clause-blue)](LICENSE)

[`$engineering-review`](skills/engineering-review/SKILL.md) helps an agent review changes in a library, service, command-line tool, or mixed-language repository. Follow one decision from its caller to its observable effect, then verify the change with the project's existing checks.

The local CLI compares Git revisions, finds duplicate code and co-changes, reads reports from other linters, and compares performance measurements. It also includes Python import, complexity, call, and coverage analysis. Each project maintains its own rules and examples.

## What you can check

| Question | CLI | Implementation and evidence |
| --- | --- | --- |
| What changed across languages? | `--base REF`, `--snapshot`, `--since FILE` | [Git and source snapshots](skills/engineering-review/references/evidence.md#choose-a-baseline) cover supported source paths, including staged, unstaged, and untracked files. |
| Did the project's linter find a new problem? | `--sarif OLD NEW` | [SARIF 2.1.0](skills/engineering-review/references/evidence.md#compare-linter-reports) compares findings and severity across local reports from the same tools. |
| Did a Python function get harder to maintain? | `--base HEAD` | [Ruff](skills/engineering-review/scripts/review.py) compares complexity, branches, statements, and other diagnostics by lexical scope. |
| Did a helper hide a forbidden Python import? | `--policy FILE`, `--route A.py B.py` | [Grimp and Python AST](skills/engineering-review/scripts/architecture.py) follow indirect imports, including local imports, and report the shortest path. |
| Where are the Python cycles and thin wrappers? | `--full` | Inspect strongly connected components, candidate edges to break cycles, and functions that simply forward their arguments. |
| Which implementations might be duplicates? | `--deep` | [jscpd](skills/engineering-review/scripts/impact.py) locates exact, renamed, and similar code. The review combines clone spans, forwarding functions, policy findings, and history by file. |
| Who depends on a Python symbol? | `--impact FILE:LINE` | [basedpyright](skills/engineering-review/scripts/impact.py) finds callers, callees, references, and test files in one language server session. |
| Which files change together? | `--history 300` | Find files edited together across languages. For Python, check complexity and edit frequency together. |
| Can a recurring mistake become a rule? | `--policy FILE` | [ast-grep](skills/engineering-review/references/evidence.md#structural-rules) checks structural patterns and verifies a failing and a passing example before scanning. |
| Did a Python test migration lose coverage? | `--record-coverage`, `--coverage OLD NEW` | [coverage.py](skills/engineering-review/scripts/evidence.py) compares executed lines and branch pairs on identical production sources. |
| What Python calls actually ran? | `--trace TRACE.json` | [VizTracer](skills/engineering-review/scripts/evidence.py) provides observed call counts, nested paths by thread, and inclusive durations. |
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
python -m pip install -r "$SKILLS/engineering-review/requirements.txt"
npm install --prefix "$SKILLS/engineering-review" --ignore-scripts --no-package-lock --no-audit --no-fund
export PATH="$SKILLS/engineering-review/node_modules/.bin:$PATH"
python -B "$REVIEW" --deep
```

To install the skill for Codex, run the following in the same shell. This preserves existing entries. Keep the clone in place. Other agents can read the directory containing `SKILL.md` directly.

```bash
dest="${CODEX_HOME:-$HOME/.codex}/skills"
mkdir -p "$dest"
if [ ! -e "$dest/engineering-review" ] && [ ! -L "$dest/engineering-review" ]; then
  ln -s "$SKILLS/engineering-review" "$dest/engineering-review"
fi
```

In a new shell, activate the environment and restore the exports above. For coverage runs, use a Python environment that also has your target project's test dependencies.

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
