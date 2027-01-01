# Coding Standards

[![Check skills](https://github.com/zzhaobh/coding-standards/actions/workflows/review.yml/badge.svg)](https://github.com/zzhaobh/coding-standards/actions/workflows/review.yml)
[![License](https://img.shields.io/badge/license-BSD--3--Clause-blue)](LICENSE)

Review Python changes for growing complexity, dependency cycles, and misplaced responsibilities.
Two agent skills share a local command-line tool that compares your working tree with a Git commit or a snapshot taken before editing.

| Skill | When to use it |
| --- | --- |
| [`$engineering-review`](skills/engineering-review/SKILL.md) | Review a Python change, trace a new dependency, or decide whether two implementations should share code. |
| [`$titaninfra-architecture-review`](skills/titaninfra-architecture-review/SKILL.md) | Follow a training recipe through data loading, model construction, execution, and recovery. Check correctness and useful throughput. |

You can use the CLI on its own. The [TitanInfra policy](skills/titaninfra-architecture-review/boundaries.toml) is optional. Other projects can [define their own import rules](skills/engineering-review/references/evidence.md#write-a-project-policy) without changing the analyzer.

## Quick start

You need Git, Python 3.12 or later, and `ruff` on your `PATH`. The examples use `python3.12`. Substitute your Python executable if needed. CI runs Ruff 0.16.7.

```bash
git clone https://github.com/zzhaobh/coding-standards.git
cd coding-standards
export SKILLS="$PWD/skills"
export REVIEW="$SKILLS/engineering-review/scripts/review.py"
export POLICY="$SKILLS/titaninfra-architecture-review/boundaries.toml"

# If Ruff is missing, install it in your active virtual environment.
# python3.12 -m pip install ruff==0.16.7

# Inspect the skills repository itself.
python3.12 -B "$REVIEW" --full
```

In the same shell, change to the Git repository you want to review. Run the check that fits your change.

```bash
# Compare staged, unstaged, deleted, and new Python files with HEAD.
python3.12 -B "$REVIEW" --base HEAD

# Inspect a branch, including moved code, cycles, and files that often change together.
base="$(git merge-base HEAD origin/main)"
python3.12 -B "$REVIEW" --base "$base" --full --history 300 --json

# Apply the TitanInfra rules to a working tree.
python3.12 -B "$REVIEW" --base HEAD --policy "$POLICY" --full
```

The analyzer reads Git objects and local files. It runs Ruff on temporary copies without importing the target project, installing hooks, changing source files, or uploading code.

## Install the skills

For Codex on macOS or Linux, run this after the quick start. Existing entries are left in place.

```bash
dest="${CODEX_HOME:-$HOME/.codex}/skills"
mkdir -p "$dest"
for name in engineering-review titaninfra-architecture-review; do
  if [ ! -e "$dest/$name" ] && [ ! -L "$dest/$name" ]; then
    ln -s "$SKILLS/$name" "$dest/$name"
  fi
done
```

Keep the clone in place while using these links. Review changes before updating it. Other agents that support `SKILL.md` can use the same directories. Install `engineering-review` alone for general Python work, or keep both directories together for TitanInfra.

Try one of these prompts in your target repository.

> $engineering-review Trace the new import cycle in this branch. Which decision could move back to its caller?

> $titaninfra-architecture-review Check whether this model change requires edits to the training engine. Show how to test another compatible model.

## Review a working tree with existing edits

Take a snapshot **before** you start. This keeps unrelated work already in the checkout out of the change report.

```bash
before="$(mktemp)"
python3.12 -B "$REVIEW" --snapshot > "$before"
# Make your changes, then compare the same checkout.
python3.12 -B "$REVIEW" --since "$before" --full
rm -f -- "$before"
```

Use the same Ruff version, complexity threshold, and policy for both commands. If you use `--policy "$POLICY"`, pass it to both. Take a fresh snapshot before starting work after a policy update, even if only the diagnostic wording changed. Snapshots include paths, hashes, dependency edges, and diagnostics. Keep them local. Concurrent edits made after the snapshot appear in the same report.

## Read the report

| Exit code | Meaning |
| --- | --- |
| `0` | No new or worsened findings, or the snapshot was created successfully. |
| `1` | At least one finding is new or has worsened. Inspect the affected caller. |
| `2` | The review could not finish. Check the arguments, baseline, source files, and tool output. |

By default, Ruff reports cyclomatic complexity above 10. Adjust this with `--max-complexity`. A function that drops from 15 to 12 counts as an improvement even though it remains above the threshold. Graph size, cycle examples, and Git history provide context and do not change the exit code.

Suppose a model kernel starts importing `GRPOConfig` and its complexity rises from 12 to 16. The TitanInfra policy flags the import. To find out whether the kernel needs that dependency, vary the schedule while keeping tensor layout fixed, then vary the layout with the same schedule. If only layout matters, keep that constraint in the kernel and let the existing training plan own scheduling. Repeat the original success and failure cases on a second compatible model.

See the [report reference](skills/engineering-review/references/evidence.md) for metric definitions and limitations. Use the [TitanInfra validation guide](skills/titaninfra-architecture-review/references/acceptance.md) for coverage and performance checks. A clean static report alone cannot establish either.

## Contributing

Start with a reproducible failure and a similar case that should pass. The [contribution guide](CONTRIBUTING.md) covers local tests, project policies, and how to adapt ideas from other tools. Tests use temporary Git repositories and synthetic Python files. No GPU or private training code is required.

## License

This project's original code and skill instructions are available under the [BSD 3-Clause License](LICENSE). See [design sources](SOURCES.md) and [acknowledgments](NOTICE) for upstream credits and licenses.
