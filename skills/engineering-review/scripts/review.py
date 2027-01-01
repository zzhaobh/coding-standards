"""Compare a Git commit and a working tree without checking out or executing either."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from io import BytesIO
from itertools import combinations
from pathlib import Path

from architecture import Graph, Policy, compare_graphs

RULES = "E9,F,B006,B023,B904,C901,PLR0912,PLR0915"
MEASURE = re.compile(r" \((\d+) > \d+\)$")


def git(root: Path, *args: str, data: bytes | None = None) -> bytes:
    return subprocess.run(
        ["git", "--no-optional-locks", *args], cwd=root, input=data, stdout=subprocess.PIPE, check=True
    ).stdout


def committed_files(root: Path, revision: str) -> dict[str, bytes]:
    files = {}
    for entry in git(root, "ls-tree", "-r", "-z", revision).split(b"\0"):
        if entry.endswith(b".py") and entry.startswith(b"100"):
            header, path = entry.split(b"\t", 1)
            files[os.fsdecode(path)] = header.split()[2]
    return files


def read_blobs(root: Path, ids: dict[str, bytes], scope: set[str]) -> dict[str, bytes]:
    names = sorted(scope & ids.keys())
    batch = b"".join(ids[name] + b"\n" for name in names)
    output = BytesIO(git(root, "cat-file", "--batch", data=batch))
    files = {}
    for name in names:
        oid, kind, length = output.readline().split()
        if oid != ids[name] or kind != b"blob":
            raise ValueError(f"invalid Git object for {name}")
        files[name] = output.read(int(length))
        if output.read(1) != b"\n":
            raise ValueError(f"truncated Git object for {name}")
    return files


def visible_paths(root: Path) -> set[str]:
    paths = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "*.py")
    paths = {os.fsdecode(p) for p in paths.split(b"\0") if p}
    return {p for p in paths if not (root / p).is_symlink() and (root / p).is_file()}


def snapshots(root: Path, revision: str, full: bool):
    old = committed_files(root, revision)
    current = visible_paths(root)
    scope = current | old.keys()
    if not full:
        diff = git(
            root,
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--no-renames",
            "--name-only",
            "-z",
            revision,
            "--",
            "*.py",
        )
        scope = (current ^ old.keys()) | {os.fsdecode(p) for p in diff.split(b"\0") if p}
    before = read_blobs(root, old, scope)
    after = {p: (root / p).read_bytes() for p in sorted(current & scope)}
    return (before, old.keys()), (after, current)


def run_ruff(sources: dict[str, bytes], limit: int):
    if not sources:
        return
    with tempfile.TemporaryDirectory(prefix="engineering-review-") as temp:
        root = Path(temp).resolve()
        for name, content in sources.items():
            file = root / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(content)
        result = subprocess.run(
            [
                "ruff",
                "check",
                "--isolated",
                "--no-cache",
                "--no-fix",
                "--ignore-noqa",
                "--no-respect-gitignore",
                "--target-version",
                "py312",
                "--output-format",
                "json",
                "--select",
                RULES,
                "--config",
                f"lint.mccabe.max-complexity={limit}",
                ".",
            ],
            cwd=root,
            stdout=subprocess.PIPE,
        )
        if result.returncode not in (0, 1):
            raise RuntimeError(f"Ruff exited with {result.returncode}")
        for row in json.loads(result.stdout):
            path = Path(row["filename"]).resolve().relative_to(root).as_posix()
            yield path, row["location"]["row"], row["code"], row["message"]


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    rule: str
    scope: str
    message: str
    value: int = 0

    def identity(self):
        label = MEASURE.sub("", self.message) if self.value else self.message
        return self.path, self.rule, self.scope, label


def inspect(snapshot, limit: int, policy: Policy):
    sources, paths = snapshot
    graph = Graph(sources, paths, policy)
    issues = []
    for path, line, rule, message in [*graph.findings, *run_ruff(sources, limit)]:
        parents = (name for start, end, name in graph.functions[path] if start <= line <= end)
        match = MEASURE.search(message) if rule in ("C901", "PLR0912", "PLR0915") else None
        issues.append(Finding(path, line, rule, ".".join(parents), message, int(match[1]) if match else 0))
    return graph, issues


def compare_findings(before: list[Finding], after: list[Finding]) -> dict:
    """Match repeated diagnostics one-to-one, ignoring line shifts but retaining qualified names."""
    previous = defaultdict(list)
    for item in sorted(before, key=lambda x: x.value):
        previous[item.identity()].append(item)
    delta = {"new": [], "worse": [], "improved": [], "removed": []}
    for item in sorted(after, key=lambda x: (-x.value, x.path, x.line)):
        matches = previous.get(item.identity())
        if not matches:
            delta["new"].append(asdict(item))
            continue
        old = matches.pop()
        if item.value != old.value:
            key = "worse" if item.value > old.value else "improved"
            delta[key].append({**asdict(item), "previous": old.value})
    delta["removed"] = [asdict(x) for group in previous.values() for x in group]
    return delta


def worktree(root: Path):
    files = {p: (root / p).read_bytes() for p in sorted(visible_paths(root))}
    return files, {p: hashlib.sha256(content).hexdigest() for p, content in files.items()}


def capture(root, settings, policy):
    sources, hashes = worktree(root)
    graph, issues = inspect((sources, sources.keys()), settings["threshold"], policy)
    return {
        "settings": settings,
        "hashes": hashes,
        "lines": graph.lines,
        "issues": [asdict(x) for x in issues],
        "entries": sorted(graph.cli),
        "edges": sorted(graph.edges),
        "typing": sorted(graph.typing),
    }


def since_capture(root, saved, settings, policy, full):
    if saved["settings"] != settings:
        raise ValueError("snapshot mismatch: use the same worktree, rules, Ruff and threshold")
    sources, hashes = worktree(root)
    changed = sorted(
        k for k in saved["hashes"].keys() | hashes.keys() if saved["hashes"].get(k) != hashes.get(k)
    )
    scope = saved["hashes"].keys() | hashes.keys() if full else set(changed)
    old = Graph({}, set(), policy)
    old.lines = {p: n for p, n in saved["lines"].items() if p in scope}
    if full:
        old.edges = set(map(tuple, saved["edges"]))
        old.typing = set(map(tuple, saved["typing"]))
        old.cli = set(saved["entries"])
    prior = [Finding(**f) for f in saved["issues"] if f["path"] in scope]
    current = {p: content for p, content in sources.items() if p in scope}
    return old, prior, (current, sources.keys()), changed


def cochanges(root, focus, count):
    """Find frequently co-edited Python paths. A large bulk change carries little signal."""
    log = git(
        root,
        "log",
        "--no-merges",
        "--no-renames",
        "-z",
        "--name-only",
        "--format=%x00%H",
        "-n",
        str(count),
        "HEAD",
    )
    totals, pairs = Counter(), Counter()
    included = 0
    for record in log.lstrip(b"\0").split(b"\0\0"):
        raw = record.partition(b"\0\n")[2].rstrip(b"\0")
        names = set(raw.split(b"\0"))
        if not raw or len(names) > 30:
            continue
        included += 1
        paths = sorted(os.fsdecode(p) for p in names if p.endswith(b".py"))
        totals.update(paths)
        pairs.update((a, b) for a, b in combinations(paths, 2) if not focus or a in focus or b in focus)
    return {
        "included": included,
        "pairs": [
            {"paths": [a, b], "shared": n, "revisions": [totals[a], totals[b]]}
            for (a, b), n in pairs.most_common(20)
            if n >= 2
        ],
    }


def review(args):
    root = Path(os.fsdecode(git(args.root, "rev-parse", "--show-toplevel").rstrip(b"\n")))
    version = subprocess.check_output(["ruff", "--version"], text=True).strip()
    config = args.policy.read_bytes() if args.policy else b""
    policy = Policy(**tomllib.loads(config.decode()))
    settings = {
        "schema": 1,
        "ruff": version,
        "threshold": args.max_complexity,
        "rules": RULES,
        "policy": hashlib.sha256(config).hexdigest(),
        "checkout": hashlib.sha256(os.fsencode(root)).hexdigest(),
    }
    if args.snapshot:
        return capture(root, settings, policy)
    if args.since:
        revision = "snapshot"
        saved = json.loads(args.since.read_bytes())
        old, prior, after, changed = since_capture(root, saved, settings, policy, args.full)
    else:
        revision = (
            git(root, "rev-parse", "--verify", "--end-of-options", args.base + "^{commit}").decode().strip()
        )
        before, after = snapshots(root, revision, args.full)
        changed = sorted(
            p for p in before[0].keys() | after[0].keys() if before[0].get(p) != after[0].get(p)
        )
        old, prior = inspect(before, args.max_complexity, policy)
    new, current = inspect(after, args.max_complexity, policy)
    delta = compare_findings(prior, current)
    boundary_codes = {r["code"] for r in policy.boundary} | {"ARCH06"}
    report = {
        "base": revision,
        "ruff": version,
        "threshold": args.max_complexity,
        "mode": "full" if args.full else "changed",
        "changed": changed,
        "files": [len(old.lines), len(new.lines)],
        "lines": [sum(old.lines.values()), sum(new.lines.values())],
        "findings": [len(prior), len(current)],
        "delta": delta,
        "complexity": [asdict(f) for f in sorted(current, key=lambda x: -x.value) if f.rule == "C901"],
        "boundaries": [asdict(f) for f in current if f.rule in boundary_codes],
    }
    if args.history:
        report["history"] = cochanges(root, set(changed), args.history)
    if args.full:
        report["graph"] = compare_graphs(old, new, set(changed), policy)
    return report


def summarize(report: dict):
    print(
        f"Review ({report['mode']}) against {report['base'][:12]} | {report['ruff']} | "
        f"C901 > {report['threshold']}"
    )
    print(
        f"Changed Python paths {len(report['changed'])} | "
        f"Files {report['files'][0]} → {report['files'][1]} | Lines {report['lines'][0]} → {report['lines'][1]}"
    )
    delta = report["delta"]
    counts = " | ".join(f"{len(items)} {key}" for key, items in delta.items())
    print(f"Findings {report['findings'][0]} → {report['findings'][1]} | {counts}")
    for issue in (delta["worse"] + delta["new"])[:20]:
        where = f" in {issue['scope']}" if issue["scope"] else ""
        print(f"{issue['path']}:{issue['line']} {issue['rule']}{where} | {issue['message']}")
    if report["complexity"]:
        print("Highest cyclomatic complexity above the threshold")
        for issue in report["complexity"][:5]:
            print(f"{issue['path']}:{issue['line']} {issue['scope']} {issue['value']}")
    for name, values in report.get("graph", {}).items():
        if isinstance(values, dict):
            print(name, " ".join(f"{k}={v}→{values['after'][k]}" for k, v in values["before"].items()))
        else:
            print(name, len(values) if isinstance(values, list) else values)
    for route in report.get("graph", {}).get("cycles_on_added_edges", []):
        print("Cycle", " → ".join(route))
    for pair in report.get("history", {}).get("pairs", [])[:5]:
        print("Co-changed", *pair["paths"], pair["shared"], pair["revisions"])
    print("Use --json for the full delta. Runtime performance and test coverage remain separate checks.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path, default=Path.cwd(), help="Any directory in the target Git checkout"
    )
    baseline = parser.add_mutually_exclusive_group()
    baseline.add_argument("--base", default="HEAD", help="Commit to compare with the working tree")
    baseline.add_argument(
        "--snapshot", action="store_true", help="Write a local pre-edit baseline to stdout"
    )
    baseline.add_argument(
        "--since", type=Path, help="Compare against a pre-edit baseline, including dirty files"
    )
    parser.add_argument("--policy", type=Path, help="Project import boundaries (TOML)")
    parser.add_argument(
        "--history", type=int, default=0, metavar="N", help="Explore the last N non-merge commits"
    )
    parser.add_argument("--max-complexity", type=int, default=10)
    parser.add_argument(
        "--full", action="store_true", help="Include all Git-visible Python files and graph metrics"
    )
    parser.add_argument("--json", action="store_true", help="Print complete machine-readable deltas")
    args = parser.parse_args()
    if args.history < 0 or (args.snapshot and (args.full or args.history)):
        parser.error("choose a nonnegative --history and use --snapshot separately")
    if args.max_complexity < 1:
        parser.error("--max-complexity must be positive")
    try:
        report = review(args)
    except (
        OSError,
        subprocess.CalledProcessError,
        ValueError,
        SyntaxError,
        RuntimeError,
        KeyError,
        TypeError,
    ) as error:
        print(f"Review incomplete: {error}", file=sys.stderr)
        return 2
    if args.json or args.snapshot:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    else:
        summarize(report)
    return int(not args.snapshot and bool(report["delta"]["new"] or report["delta"]["worse"]))


if __name__ == "__main__":
    sys.exit(main())
