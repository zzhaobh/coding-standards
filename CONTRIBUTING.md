# Contributing to Coding Standards

A useful check catches a specific failure and explains what a developer can do about it. A good contribution can also remove an unnecessary check or document a legitimate exception.

## Choose where a change belongs

| Change | Start here |
| --- | --- |
| Shared boundaries, C4 views, or parallel design work | [Architecture Design](skills/architecture-design/SKILL.md) |
| Editable boards, source projections, and drift checks | [Board CLI](skills/architecture-design/scripts/board.py) and [board tests](tests/test_board.py) |
| A review decision that applies across projects | [Engineering Review](skills/engineering-review/SKILL.md) |
| A reproducible change in source discovery, SARIF, diagnostics or baseline comparison | [CLI](skills/engineering-review/scripts/review.py) |
| Import resolution, graph metrics, or boundary matching | [Architecture analysis](skills/engineering-review/scripts/architecture.py) |
| Python call sites, possible bindings and call paths | [Call index](skills/engineering-review/scripts/calls.py) |
| Clone spans and symbol references | [Impact analysis](skills/engineering-review/scripts/impact.py) and [native candidates](skills/engineering-review/scripts/native.py) |
| Coverage, traces, and measurements | [Measured behavior](skills/engineering-review/scripts/evidence.py) |
| A rule specific to one project | Keep it in the target repository. See [project policy examples](skills/engineering-review/references/evidence.md#write-a-project-policy). |

Prefer the smallest extension to the existing workflow. Keep project-specific names and policy decisions out of the shared analyzer. Pair structural patterns with valid and invalid examples in the same policy file. When adapting an idea from another project, record the version, source, license, and the failure it helps prevent in [SOURCES.md](SOURCES.md). Preserve applicable notices.

## Run the checks

Follow the [installation guide](README.md#install) first. From the repository root, activate that environment and run the same checks as CI.

```bash
. .venv/bin/activate
export PATH="$PWD/skills/engineering-review/node_modules/.bin:$PATH"
ruff format --check .
ruff check .
python -B -m unittest discover -s tests -v
python -B skills/engineering-review/scripts/review.py --base HEAD --deep
```

The last command reviews local edits. For a committed branch, use `--base "$(git merge-base HEAD origin/main)"`. Tests invoke the CLI against disposable repositories. Keep fixtures synthetic and deterministic. Tests use Python, TypeScript, Go, C++, CUDA and HIP sources and small trace samples. They require no hardware accelerator, external services or application checkout.

## Submit a change

1. Describe the affected caller, expected outcome, and smallest reproducer. Include both a failure and a similar input that should pass.
2. Add a regression case to [the test suite](tests/test_review.py). Check the rule ID, severity change, or dependency edge that demonstrates the behavior. Keep test expectations independent of production logic.
3. Update the relevant skill, example, and report reference together. Write user-facing guidance and diagnostic messages in English. Preserve stable rule IDs and JSON fields, and explain any compatibility impact.
4. Share the commands you ran, the results, and any untested paths in the pull request. Separate static evidence from functional tests and performance measurements. Document which languages and tools a change covers.

Please omit private paths, credentials, internal URLs, real snapshots, and production data from issues, commits, and logs.
