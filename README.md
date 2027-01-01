# Coding Standards

[![Check skills](https://github.com/zzhaobh/coding-standards/actions/workflows/review.yml/badge.svg)](https://github.com/zzhaobh/coding-standards/actions/workflows/review.yml)
[![License](https://img.shields.io/badge/license-BSD--3--Clause-blue)](LICENSE)

Two agent skills and one local CLI for Python code review and [TitanInfra](https://github.com/zzhaobh/titaninfra) development. Find the callers that a change affects, trace hidden dependencies, and verify that a refactor preserves behavior.

- [`$engineering-review`](skills/engineering-review/SKILL.md) works on Python Git repositories. Start with a diff, inspect a candidate, then verify it through its callers.
- [`$titaninfra-architecture-review`](skills/titaninfra-architecture-review/SKILL.md) applies [training-specific rules](skills/titaninfra-architecture-review/boundaries.toml) and follows a recipe through data loading, model construction, execution, and recovery.

## What you can check

| Question | CLI | Implementation and evidence |
| --- | --- | --- |
| Did a function get harder to maintain? | `--base HEAD` | [Ruff](skills/engineering-review/scripts/review.py) compares complexity, branches, statements, and other diagnostics by lexical scope. |
| Did a helper hide a forbidden dependency? | `--policy FILE`, `--route A.py B.py` | [Grimp and Python AST](skills/engineering-review/scripts/architecture.py) follow indirect imports, including local imports, and report the shortest path. |
| Where are the cycles and thin wrappers? | `--full` | Inspect strongly connected components, candidate edges to break cycles, and functions that simply forward their arguments. |
| Which implementations might be duplicates? | `--deep` | [jscpd](skills/engineering-review/scripts/impact.py) locates exact, renamed, and similar code. The review combines clone spans, forwarding functions, policy findings, and history by file. |
| Who depends on a symbol? | `--impact FILE:LINE` | [basedpyright](skills/engineering-review/scripts/impact.py) finds callers, callees, references, and test files in one language server session. |
| Which complex files change most often? | `--history 300` | Compare recent and older edit counts, co-changes, and above-threshold complexity on both revisions. |
| Can a recurring mistake become a rule? | `--policy FILE` | [ast-grep](skills/engineering-review/references/evidence.md#structural-rules) checks structural patterns and verifies a failing and a passing example before scanning. |
| Did a test migration lose behavior? | `--record-coverage`, `--coverage OLD NEW` | [coverage.py](skills/engineering-review/scripts/evidence.py) compares executed lines and branch pairs on identical production sources. |
| What actually ran? | `--trace TRACE.json` | [VizTracer](skills/engineering-review/scripts/evidence.py) provides observed call counts, nested paths by thread, and inclusive durations. |
| Did training get more expensive? | `--benchmark OLD NEW` | [Matched workload checks](skills/titaninfra-architecture-review/references/acceptance.md#compare-training-receipts) compare useful tokens/s, GPU-seconds per update, and peak memory. |

## Install

Use Git, Python 3.12 or later, and Node.js 22 or later with npm. The shell examples work on macOS and Linux. Only Git, Python, and Ruff are needed for a basic diff.

```bash
git clone https://github.com/zzhaobh/coding-standards.git
cd coding-standards
python3.12 -m venv .venv
. .venv/bin/activate
export SKILLS="$PWD/skills"
export REVIEW="$SKILLS/engineering-review/scripts/review.py"
export POLICY="$SKILLS/titaninfra-architecture-review/boundaries.toml"
python -m pip install -r "$SKILLS/engineering-review/requirements.txt"
npm install --prefix "$SKILLS/engineering-review" --ignore-scripts --no-package-lock --no-audit --no-fund
export PATH="$SKILLS/engineering-review/node_modules/.bin:$PATH"
python -B "$REVIEW" --deep
```

To install both skills for Codex, run the following in the same shell. The links preserve existing entries. Keep the clone in place. Other agents can use the directories containing `SKILL.md` directly.

```bash
dest="${CODEX_HOME:-$HOME/.codex}/skills"
mkdir -p "$dest"
for name in engineering-review titaninfra-architecture-review; do
  if [ ! -e "$dest/$name" ] && [ ! -L "$dest/$name" ]; then
    ln -s "$SKILLS/$name" "$dest/$name"
  fi
done
```

In a new shell, activate the environment and restore the exports above. For coverage runs, use a Python environment that also has your target project's test dependencies.

## Review a change

Switch to your target checkout. For a branch review, replace `origin/main` with the intended target. Omit `--policy` for general Python work or [write a project policy](skills/engineering-review/references/evidence.md#write-a-project-policy).

```bash
python -B "$REVIEW" --base HEAD
base="$(git merge-base HEAD origin/main)"
python -B "$REVIEW" --base "$base" --deep --policy "$POLICY" --json
```

For an existing dirty checkout, take a snapshot **before** editing. Snapshots include file paths, hashes, edges, and diagnostics. Keep them local. Concurrent edits count toward the same comparison. Start a new baseline when the policy, snapshot schema, threshold, or Ruff version changes.

```bash
before="$(mktemp)"
python -B "$REVIEW" --policy "$POLICY" --snapshot > "$before"
# Edit the target project, then compare against the snapshot.
python -B "$REVIEW" --policy "$POLICY" --since "$before" --deep
rm -f -- "$before"
```

For example, suppose a model kernel imports a helper that imports `GRPOConfig`. The policy can report `kernels.py → helper.py → titaninfra.config.GRPOConfig` even if the kernel did not change. Ask the agent to trace the configuration to the worker, vary scheduling with layout held fixed, and check whether the kernel needs the scheduling decision.

> $engineering-review Find the callers behind the top duplicate candidate. What would each caller need to know if we removed the helper?

> $titaninfra-architecture-review Trace this change through a second compatible model. Check independent failure cases, coverage, and matched training receipts.

## Interpret the result

| Exit | Meaning |
| --- | --- |
| `0` | No new or worsened rule findings, lost coverage, or measured regressions above tolerance. Capture commands also return zero on success. |
| `1` | Inspect a new or worsened finding, a lost line or branch, or a benchmark regression. |
| `2` | Incomplete check. Inspect the tool error, inputs, or mismatched baselines. |

Clone pairs, indirect paths, and frequent edits need human review. A static pass does not certify runtime performance. Static checks use temporary copies of Python files and do not execute the target code. Only `--record-coverage` explicitly runs a supplied test command. Use it only with trusted code.

See the [report reference](skills/engineering-review/references/evidence.md), [TitanInfra validation guide](skills/titaninfra-architecture-review/references/acceptance.md), and [executable regression tests](tests/test_review.py).

## Contributing and license

The [contribution guide](CONTRIBUTING.md) describes the checks and synthetic fixtures. Original code and skill instructions are licensed under [BSD-3-Clause](LICENSE). See [design sources](SOURCES.md) and [acknowledgments](NOTICE) for upstream credits.
