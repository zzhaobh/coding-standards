"""Review source changes against Git, a snapshot, or measured behavior."""

from __future__ import annotations

import argparse
import asyncio
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zlib
from collections import Counter, defaultdict
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from io import BytesIO
from itertools import combinations
from pathlib import Path
from urllib.parse import unquote, urlsplit

import calls
from architecture import Graph, Policy, compare_graphs, route
from evidence import benchmark, coverage_delta, record_coverage, trace_summary
from impact import duplicates, impact
from native import DEVICE_SUFFIXES, NATIVE_SUFFIXES

SOURCE_SUFFIXES = NATIVE_SUFFIXES + tuple(
    "." + ext
    for ext in (
        "py js jsx mjs cjs ts tsx mts cts vue svelte astro go rs java kt kts scala cs swift "
        "pyi rb php lua sql sh bash dart ex exs clj"
    ).split()
)
RULES = "E9,F,B006,B023,B904,C901,PLR0912,PLR0915"
MEASURE = re.compile(r" \((\d+) > \d+\)$")


def git(root: Path, *args: str, data: bytes | None = None) -> bytes:
    return subprocess.run(
        ["git", "--no-optional-locks", *args], cwd=root, input=data, stdout=subprocess.PIPE, check=True
    ).stdout


def committed_files(root: Path, revision: str, suffixes) -> dict[str, bytes]:
    files = {}
    for entry in git(root, "ls-tree", "-r", "-z", revision).split(b"\0"):
        if os.fsdecode(entry).endswith(suffixes) and entry.startswith(b"100"):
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


def visible_paths(root: Path, suffixes) -> set[str]:
    paths = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    paths = {os.fsdecode(p) for p in paths.split(b"\0") if p and os.fsdecode(p).endswith(suffixes)}
    return {p for p in paths if not (root / p).is_symlink() and (root / p).is_file()}


def snapshots(root: Path, revision: str, full: bool, suffixes):
    old = committed_files(root, revision, suffixes)
    current = visible_paths(root, suffixes)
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
        )
        scope = (current ^ old.keys()) | {os.fsdecode(p) for p in diff.split(b"\0") if p}
    before = read_blobs(root, old, scope)
    after = {p: (root / p).read_bytes() for p in sorted(current & scope)}
    return (before, old.keys()), (after, current)


@contextmanager
def source_tree(sources: dict[str, bytes]):
    with tempfile.TemporaryDirectory(prefix="engineering-review-") as temp:
        root = Path(temp).resolve()
        for name, content in sources.items():
            file = root / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(content)
        yield root


def run_ruff(root: Path, limit: int):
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
        label = re.sub(r"\.py:\d+(?= → )", ".py", label)
        return self.path, self.rule, self.scope, label


def sarif_location(root: Path, result: dict):
    locations = result["locations"]
    if not locations:
        raise ValueError("Expected a SARIF source location")
    physical = locations[0]["physicalLocation"]
    uri = urlsplit(physical["artifactLocation"]["uri"])
    if uri.scheme not in ("", "file") or uri.netloc or uri.query or uri.fragment or not uri.path:
        raise ValueError("Expected a local SARIF file URI")
    path = (root / unquote(uri.path)).resolve().relative_to(root)
    line = physical["region"]["startLine"]
    if type(line) is not int or line < 1 or not path.parts:
        raise ValueError("Expected a file and positive line number in SARIF")
    return path.as_posix(), line


def sarif_findings(root, run, driver):
    defaults = {
        r["id"]: r.get("defaultConfiguration", {}).get("level", "warning") for r in driver.get("rules", [])
    }
    for item in run["results"]:
        if item.get("kind", "fail") != "fail":
            continue
        rule = item["ruleId"]
        level = item.get("level", defaults.get(rule, "warning"))
        if level == "none" or any(s.get("status") == "accepted" for s in item.get("suppressions", [])):
            continue
        path, line = sarif_location(root, item)
        value = {"note": 1, "warning": 2, "error": 3}[level]
        message = item["message"]["text"]
        if not isinstance(message, str) or not message.strip() or not rule:
            raise ValueError("Expected a SARIF rule ID and plain text message")
        prefix = f"{driver['name']}/"
        yield Finding(path, line, prefix + rule.removeprefix(prefix), "", message, value)


def read_sarif(root, path):
    """Accept local SARIF reports only. Never run the producer or retrieve external references."""
    data = json.loads(path.read_bytes())
    if data["version"] != "2.1.0" or not data.get("runs"):
        raise ValueError("Expected SARIF 2.1.0 with at least one run")
    tools, findings = [], []
    for run in data["runs"]:
        if run.get("externalPropertyFileReferences") or any(
            not x["executionSuccessful"] for x in run.get("invocations", [])
        ):
            raise ValueError("Expected a complete, successful, self-contained SARIF run")
        driver = run["tool"]["driver"]
        tools.append((driver["name"], driver.get("version") or driver.get("semanticVersion") or ""))
        findings.extend(sarif_findings(root, run, driver))
    return sorted(tools), findings


def inspect(snapshot, limit: int, policy: Policy, *, deep=False, queries=(), indexed=False):
    sources, paths = snapshot
    graph = Graph(sources, paths, policy, indexed=indexed, clones=deep)
    issues = []
    extra = {}
    findings = graph.findings
    if graph.names or queries or (sources and deep):
        with source_tree(sources) as root:
            if graph.names:
                findings.extend(run_ruff(root, limit))
            if deep:
                extra["duplicates"] = duplicates(root)
                for category, groups in (("functions", graph.clones), ("choices", graph.choices)):
                    extra["duplicates"][category] = [
                        sorted(group, key=lambda m: (m["symbol"], m["line"]))
                        for group in groups.values()
                        if len(group) > 1
                    ]
            if queries:
                extra["impact"] = asyncio.run(impact(root, queries, graph))
    for path, line, rule, message in findings:
        match = MEASURE.search(message) if rule in ("C901", "PLR0912", "PLR0915") else None
        issues.append(
            Finding(path, line, rule, graph.scope(path, line), message, int(match[1]) if match else 0)
        )
    return graph, issues, extra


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


def worktree(root: Path, settings):
    files = {p: (root / p).read_bytes() for p in sorted(visible_paths(root, tuple(settings["suffixes"])))}
    return files, {p: hashlib.sha256(content).hexdigest() for p, content in files.items()}


def snapshot_changes(saved, settings, hashes):
    if saved["settings"] != settings:
        raise ValueError(
            "snapshot mismatch: check the schema, worktree, suffixes, policy, directories, Ruff and threshold"
        )
    old = saved["hashes"]
    return {k for k in old.keys() | hashes.keys() if old.get(k) != hashes.get(k)}


def refresh_paths(sources, changed, entries):
    # A script can give its helpers an import root, even if only the entry point changed.
    folders = {p.rpartition("/")[0] for p in changed}
    scripts = set(entries) | {p for p in changed if p.endswith(".py") and b"__main__" in sources[p]}
    affected = folders & {p.rpartition("/")[0] for p in scripts}
    return changed | {p for p in sources if p.endswith(".py") and p.rpartition("/")[0] in affected}


def call_index(graph, policy, issues):
    index = calls.Index(graph.facts).link(graph.operators)
    for key, line, code, message in calls.violations(index, graph.facts, policy.call_boundary):
        path, _, owner = key.rpartition(":")
        issues.append(Finding(path, line, code, owner, message))
    return index


def capture(root, settings, policy, saved):
    sources, hashes = worktree(root, settings)
    current = sources
    if saved is not None:
        changed = snapshot_changes(saved, settings, hashes)
        if not changed:
            return saved
        # A new module can resolve an old import. Transitive policy checks also need all callers.
        if sources.keys() == saved["hashes"].keys() and not policy.boundary:
            paths = refresh_paths(sources, changed, saved["entries"])
            current = {p: sources[p] for p in sorted(paths)}
    indexed = settings.get("calls", False)
    graph, issues, _ = inspect((current, sources.keys()), settings["threshold"], policy, indexed=indexed)
    if current is not sources:
        graph.lines = saved["lines"] | graph.lines
        graph.cli.update(set(saved["entries"]) - current.keys())
        graph.operators.update((p, links) for p, links in saved["operators"].items() if p not in current)
        graph.edges.update((a, b) for a, b in saved["edges"] if a not in current)
        graph.typing.update((a, b) for a, b in saved["typing"] if a not in current)
        graph.facts.update((p, row) for p, row in saved.get("call_facts", {}).items() if p not in current)
        graph.forwarders.extend(f for f in saved.get("forwarders", []) if f["path"] not in current)
        call_codes = {rule["code"] for rule in policy.call_boundary}
        issues.extend(
            Finding(**f)
            for f in saved["issues"]
            if f["path"] not in current and f["rule"] not in call_codes
        )
    index = {}
    if indexed:
        index["call_facts"] = graph.facts
        index["call_graph"] = call_index(graph, policy, issues)
        index["forwarders"] = sorted(graph.forwarders, key=lambda f: (f["path"], f["line"]))
    return {
        **index,
        "settings": settings,
        "hashes": hashes,
        "lines": graph.lines,
        "issues": [asdict(x) for x in sorted(issues, key=lambda f: (f.path, f.line, f.rule, f.message))],
        "entries": sorted(graph.cli),
        "operators": graph.operators,
        "edges": sorted(graph.edges),
        "typing": sorted(graph.typing),
    }


def restore(saved, policy, scope):
    old = Graph({}, set(), policy)
    old.operators = {p: links for p, links in saved["operators"].items() if p in scope}
    old.lines = {p: n for p, n in saved["lines"].items() if p in scope}
    old.edges = {(a, b) for a, b in saved["edges"] if a in scope}
    old.typing = {(a, b) for a, b in saved["typing"] if a in scope}
    old.cli = set(saved["entries"]).intersection(scope)
    old.forwarders = [f for f in saved.get("forwarders", []) if f["path"] in scope]
    prior = [Finding(**f) for f in saved["issues"] if f["path"] in scope]
    return old, prior


def since_capture(root, saved, settings, policy, full):
    sources, hashes = worktree(root, settings)
    changed = sorted(snapshot_changes(saved, settings, hashes))
    scope = saved["hashes"].keys() | hashes.keys() if full else set(changed)
    old, prior = restore(saved, policy, scope)
    current = {p: content for p, content in sources.items() if p in scope}
    return old, prior, (current, sources.keys()), changed


def hotspots(totals, recent, prior, current):
    def peaks(findings):
        values = Counter()
        for f in findings:
            if f.rule == "C901":
                values[f.path] = max(values[f.path], f.value)
        return values

    before, after = peaks(prior), peaks(current)
    paths = sorted(totals.keys() & after.keys(), key=lambda p: (-after[p] * totals[p], p))
    return [
        {
            "path": p,
            "complexity": after[p],
            "previous": before.get(p),
            "recent": recent[p],
            "older": totals[p] - recent[p],
        }
        for p in paths
    ]


def cochanges(root, focus, count, prior, current, suffixes):
    """Find frequently co-edited source paths. A large bulk change carries little signal."""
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
    edits = []
    included = 0
    for record in log.lstrip(b"\0").split(b"\0\0"):
        raw = record.partition(b"\0\n")[2].rstrip(b"\0")
        names = set(raw.split(b"\0"))
        if not raw or len(names) > 30:
            continue
        included += 1
        paths = sorted(os.fsdecode(p) for p in names if os.fsdecode(p).endswith(suffixes))
        edits.append(paths)
        totals.update(paths)
        pairs.update((a, b) for a, b in combinations(paths, 2) if not focus or a in focus or b in focus)
    recent = Counter(p for batch in edits[: (included + 1) // 2] for p in batch)
    return {
        "included": included,
        "hotspots": hotspots(totals, recent, prior, current),
        "pairs": [
            {"paths": [a, b], "shared": n, "revisions": [totals[a], totals[b]]}
            for (a, b), n in pairs.most_common(20)
            if n >= 2
        ],
    }


def review_settings(root, args):
    version = (
        subprocess.check_output(["ruff", "--version"], text=True).strip() if shutil.which("ruff") else None
    )
    config = args.policy.read_bytes() if args.policy else b""
    folders = {"acceptance": args.acceptance_dir, "scripts": args.scripts_dir}
    overrides = {key: folder for key, folder in folders.items() if folder}
    policy = Policy(**(tomllib.loads(config.decode()) | overrides))
    settings = {
        "schema": 4,
        "suffixes": sorted(set(SOURCE_SUFFIXES).union(args.source_suffix)),
        "folders": overrides,
        "ruff": version,
        "threshold": args.max_complexity,
        "rules": RULES,
        "policy": hashlib.sha256(config).hexdigest(),
        "checkout": hashlib.sha256(os.fsencode(root)).hexdigest(),
    }
    baseline = args.refresh or args.since
    saved = None
    if baseline:
        with gzip.open(baseline) if baseline.suffix == ".gz" else baseline.open("rb") as stream:
            saved = json.load(stream)
    if args.calls or policy.call_boundary or (saved is not None and "call_graph" in saved):
        settings["calls"] = 1
    return policy, settings, saved


def binding_changes(old, new):
    def links(graph):
        return {
            (path, row["source"], row["relation"], row["target"])
            for path, rows in graph.operators.items()
            for row in rows
        }

    before, after = links(old), links(new)
    return {"added": sorted(after - before), "removed": sorted(before - after)}


def review_scope(report, old, new):
    """Suggest evidence for the effects in view. A dependency is a lead, never a release gate."""
    targets = report.get("impact", [])
    changed = set(report["changed"])
    focus = changed | {item["definition"].rsplit(":", 1)[0] for item in targets}
    before, after = old.edges - old.typing, new.edges - new.typing
    consumers = {a for a, b in before | after if b in changed}
    dependencies = {b for a, b in before | after if a in changed}
    changed_calls = report.get("call_graph", {}).get("changes", {})
    for group in changed_calls.values():
        consumers.update(a.rpartition(":")[0] for a, _, _ in group)
        dependencies.update(b.rpartition(":")[0] for _, _, b in group)
    for item in targets:
        dependencies.update(c["path"] for c in item["callees"])
        consumers.update(
            c["path"] for c in item["callers"] if c["path"] != item["definition"].rsplit(":", 1)[0]
        )
    operators = {
        p
        for p in focus | dependencies
        if p.endswith(DEVICE_SUFFIXES) or p in old.operators or p in new.operators
    }
    checks = {}
    if focus:
        checks["behavior"] = "Check the affected outcome and a failing input at the closest real caller."
    if operators:
        checks["operator"] = (
            "Check reference results, supported layouts, applicable gradients and device dispatch."
        )
    if consumers:
        checks["consumer"] = "Inspect dependent contracts. Exercise a consumer if its behavior can change."
    graph = report.get("graph", {})
    if (
        "bindings" in report
        or any(changed_calls.values())
        or graph.get("route")
        or (graph and before != after)
    ):
        checks["boundary"] = (
            "Trace ownership and failure across the affected path. Verify changed bindings."
        )
    return {"checks": checks, "operators": sorted(operators), "consumers": sorted(consumers)}


def review_states(root, args, policy, settings, saved):
    """A call snapshot already contains the import graph and lint results needed for a comparison."""
    indexed = settings.get("calls", False)
    if args.since and indexed and not (args.deep or args.impact):
        latest = capture(root, settings, policy, saved)
        changed = sorted(snapshot_changes(saved, settings, latest["hashes"]))
        old, prior = restore(saved, policy, saved["hashes"])
        new, current = restore(latest, policy, latest["hashes"])
        return "snapshot", changed, (old, prior), (new, current, {"call_graph": latest["call_graph"]})
    if args.since:
        revision = "snapshot"
        old, prior, after, changed = since_capture(root, saved, settings, policy, args.full)
    else:
        revision = (
            git(root, "rev-parse", "--verify", "--end-of-options", args.base + "^{commit}").decode().strip()
        )
        before, after = snapshots(root, revision, args.full, tuple(settings["suffixes"]))
        changed = sorted(
            p for p in before[0].keys() | after[0].keys() if before[0].get(p) != after[0].get(p)
        )
        old, prior, _ = inspect(before, args.max_complexity, policy, indexed=indexed)
    new, current, detail = inspect(
        after, args.max_complexity, policy, deep=args.deep, queries=args.impact, indexed=indexed
    )
    if indexed:
        detail["call_graph"] = call_index(new, policy, current)
    return revision, changed, (old, prior), (new, current, detail)


def review(root, args):
    policy, settings, saved = review_settings(root, args)
    if args.snapshot:
        return capture(root, settings, policy, saved)
    args.history = args.history or (300 if args.deep else 0)
    args.full = any(
        (
            args.full,
            args.policy,
            args.acceptance_dir,
            args.scripts_dir,
            args.route,
            args.impact,
            settings.get("calls"),
            args.history,
        )
    )
    revision, changed, baseline, latest = review_states(root, args, policy, settings, saved)
    old, prior = baseline
    new, current, detail = latest
    if "call_graph" in detail:
        previous = saved["call_graph"] if saved is not None else call_index(old, policy, prior)
        index = detail["call_graph"]
        detail["call_graph"] = {**index, "changes": calls.changes(previous, index)}
    if args.sarif:
        (tools, before_issues), (new_tools, after_issues) = (read_sarif(root, p) for p in args.sarif)
        if tools != new_tools:
            raise ValueError("Compare SARIF reports from the same tools and versions")
        prior.extend(before_issues)
        current.extend(after_issues)
        detail["sarif"] = {"tools": tools, "findings": [len(before_issues), len(after_issues)]}
    delta = compare_findings(prior, current)
    boundary_codes = {r["code"] for r in (*policy.boundary, *policy.pattern, *policy.call_boundary)} | {
        "ARCH06"
    }
    report = {
        **detail,
        "base": revision,
        "ruff": settings["ruff"],
        "threshold": args.max_complexity,
        "mode": "full" if args.full else "changed",
        "changed": changed,
        "files": [len(old.lines), len(new.lines)],
        "python_files": [len(old.python_paths), len(new.python_paths)],
        "lines": [sum(old.lines.values()), sum(new.lines.values())],
        "findings": [len(prior), len(current)],
        "delta": delta,
        "complexity": [asdict(f) for f in sorted(current, key=lambda x: -x.value) if f.rule == "C901"],
        "boundaries": [asdict(f) for f in current if f.rule in boundary_codes],
    }
    if args.history:
        report["history"] = cochanges(
            root, set(changed), args.history, prior, current, tuple(settings["suffixes"])
        )
    if args.full and report["python_files"] != [0, 0]:
        report["graph"] = compare_graphs(old, new, set(changed), policy)
    if (args.policy or args.route or args.acceptance_dir or args.scripts_dir) and "graph" not in report:
        raise ValueError("Python import checks need Python files")
    if args.route:
        report["graph"]["route"] = route(new, *args.route)
    bindings = binding_changes(old, new)
    if any(bindings.values()):
        report["bindings"] = bindings
    report["scope"] = review_scope(report, old, new)
    return report


def review_candidates(report):
    """Connect evidence by path, prioritizing edited code with more than one signal."""
    focus = set(report["changed"])
    paths = defaultdict(Counter)
    for category, signal in (("functions", "similar_functions"), ("choices", "repeated_choices")):
        for group in report["duplicates"][category]:
            for path in {member["symbol"].rpartition(":")[0] for member in group}:
                paths[path][signal] += 1
    for pair in report["duplicates"]["pairs"]:
        for path in {span["name"] for span in pair["spans"]}:
            paths[path]["clones"] += 1
    for row in report["boundaries"]:
        paths[row["path"]]["boundary_hits"] += 1
    for item in report.get("graph", {}).get("forwarders", []):
        paths[item["path"]]["forwarders"] += 1
    for item in report["history"]["hotspots"]:
        paths[item["path"]]["peak_complexity"] = item["complexity"]
        paths[item["path"]]["revisions"] = item["recent"] + item["older"]
    candidates = [
        {"path": p, "changed": p in focus, **signals}
        for p, signals in paths.items()
        if len(signals.keys() - {"revisions"}) >= 2
    ]
    return sorted(candidates, key=lambda x: (not x["changed"], -len(x), -x.get("revisions", 0), x["path"]))


def run(args):
    root = Path(os.fsdecode(git(args.root, "rev-parse", "--show-toplevel").rstrip(b"\n")))
    if args.record_coverage:
        return record_coverage(root, *args.record_coverage)
    report = review(root, args)
    if args.deep and "duplicates" in report:
        report["candidates"] = review_candidates(report)
    if args.coverage:
        report["coverage"] = coverage_delta(root, *args.coverage)
    if args.trace:
        report["trace"] = trace_summary(root, args.trace)
        if report["trace"].get("kernels"):
            report["scope"]["checks"]["operator"] = (
                "Confirm device execution and compare outputs against a reference."
            )
    if args.benchmark:
        report["benchmark"] = benchmark(*args.benchmark, args.tolerance)
        report["scope"]["checks"]["cost"] = (
            "Verify the same useful result and workload before comparing cost."
        )
    return report


def summarize(report: dict):
    print(f"Review ({report['mode']}) against {report['base'][:12]}")
    print(
        f"Changed source paths {len(report['changed'])} | "
        f"Files {report['files'][0]} → {report['files'][1]} | Lines {report['lines'][0]} → {report['lines'][1]}"
    )
    if report["python_files"] == [0, 0]:
        print("No Python files in scope. Use the project's native tools for lint and type checks.")
    else:
        print(
            f"Python files {report['python_files'][0]} → {report['python_files'][1]} | {report['ruff']} | C901 > {report['threshold']}"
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
    for pick in report.get("candidates", [])[:5]:
        print("Review", pick["path"], " ".join(f"{k}={v}" for k, v in pick.items() if k != "path"))
    summarize_evidence(report)
    summarize_impact(report)
    summarize_measurements(report)
    for signal, check in report["scope"]["checks"].items():
        print("Consider", signal, "|", check)
    print("Use --json for all findings and paths.")


def summarize_evidence(report):
    for name, values in report.get("graph", {}).items():
        if isinstance(values, dict):
            print(name, " ".join(f"{k}={v}→{values['after'][k]}" for k, v in values["before"].items()))
        else:
            print(name, len(values) if isinstance(values, list) else values)
    for cycle in report.get("graph", {}).get("cycles_on_added_edges", []):
        print("Cycle", " → ".join(cycle))
    if "route" in report.get("graph", {}):
        print("Runtime import path", " → ".join(report["graph"]["route"]) or "absent")
    for pair in report.get("history", {}).get("pairs", [])[:5]:
        print("Co-changed", *pair["paths"], pair["shared"], pair["revisions"])
    for hot in report.get("history", {}).get("hotspots", [])[:5]:
        print(
            "Hotspot",
            hot["path"],
            "complexity",
            hot["complexity"],
            "edits",
            hot["older"],
            "→",
            hot["recent"],
        )
    if "duplicates" in report:
        print(
            "Duplicate candidates",
            report["duplicates"]["counts"],
            "matching Python bodies",
            len(report["duplicates"]["functions"]),
            "repeated choices",
            len(report["duplicates"]["choices"]),
        )
        for pair in report["duplicates"]["pairs"][:5]:
            print(pair["kind"], *[f"{s['name']}:{s['start']}" for s in pair["spans"]])


def summarize_impact(report):
    if index := report.get("call_graph"):
        print(
            "Python symbols",
            len(index["nodes"]),
            "links",
            len(index["edges"]),
            "unresolved",
            len(index["unresolved"]),
            "external",
            index["external"],
        )
        for action, links in index["changes"].items():
            print("Call graph", action, len(links))
            for link in links[:5]:
                print(*link)
    for change, bindings in report.get("bindings", {}).items():
        for path, owner, relation, target in bindings[:10]:
            print("Binding", change, path, owner, relation, target)
    for item in report.get("impact", []):
        print(
            "Impact",
            item["qualified"],
            len(item["callers"]),
            "caller candidates",
            len(item["tests"]),
            "test files",
        )
        if item.get("evidence") == "syntax":
            print(
                "Native candidates only | ambiguous sites",
                len(item["ambiguous"]),
                "| partial files",
                len(item["parse_errors"]),
            )
        for link in item.get("bindings", []):
            print(link["source"], link["relation"], link["target"], "at line", link["line"])


def summarize_measurements(report):
    if "sarif" in report:
        print("SARIF", report["sarif"]["tools"], "findings", report["sarif"]["findings"])
    if "coverage" in report:
        data = report["coverage"]
        print("Coverage", data["counts"], "modules losing coverage", len(data["lost"]))
    if "trace" in report:
        trace = report["trace"]
        print("Traced Python calls", trace["calls"], "edges", len(trace["edges"]))
        if "kernels" in trace:
            print("Recorded device kernel time (μs, union per device)", trace["device_active_us"])
        for row in trace["functions"][:5]:
            print(row["function"], row["calls"], "calls", round(row["inclusive_us"]), "μs inclusive")
    for metric, change in report.get("benchmark", {}).items():
        print(
            metric,
            f"{change['change_pct']:+.2f}%",
            "regression" if change["regression"] else "within budget",
        )


def project_directory(value: str) -> str:
    folder = Path(value)
    if not folder.parts or folder.is_absolute() or ".." in folder.parts:
        raise argparse.ArgumentTypeError("Use a directory relative to the repository root")
    return folder.as_posix() + "/"


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path, default=Path.cwd(), help="Any directory in the target Git checkout"
    )
    baseline = parser.add_mutually_exclusive_group()
    baseline.add_argument("--base", default="HEAD", help="Commit to compare with the working tree")
    baseline.add_argument(
        "--snapshot", action="store_true", help="Write a local pre-edit baseline to stdout"
    )
    baseline.add_argument("--refresh", type=Path, help="Incrementally update a local snapshot on stdout")
    baseline.add_argument(
        "--since", type=Path, help="Compare against a pre-edit baseline, including dirty files"
    )
    parser.add_argument(
        "--route", nargs=2, metavar=("FROM", "TO"), help="Find a shortest runtime import path"
    )
    parser.add_argument("--deep", action="store_true", help="Review clones, graph and history together")
    parser.add_argument(
        "--calls", action="store_true", help="Index Python calls and possible bindings across the checkout"
    )
    parser.add_argument(
        "--impact",
        action="append",
        default=[],
        metavar="FILE:LINE_OR_QUALNAME",
        help="Inspect Python calls and bindings or C/C++/CUDA/HIP candidates by definition line or name",
    )
    parser.add_argument(
        "--source-suffix",
        action="append",
        default=[],
        metavar=".EXT",
        help="Include another source suffix in comparisons, snapshots and history. Repeat as needed.",
    )
    parser.add_argument("--policy", type=Path, help="Project Python import boundaries (TOML)")
    parser.add_argument(
        "--acceptance-dir", type=project_directory, help="Override the Python acceptance test directory"
    )
    parser.add_argument(
        "--scripts-dir", type=project_directory, help="Override the Python script directory"
    )
    parser.add_argument(
        "--history", type=int, default=0, metavar="N", help="Explore the last N non-merge commits"
    )
    parser.add_argument("--max-complexity", type=int, default=10)
    parser.add_argument(
        "--full", action="store_true", help="Include all supported source files and Python graph metrics"
    )
    baseline.add_argument(
        "--record-coverage",
        nargs=argparse.REMAINDER,
        help="Run a trusted Python test under coverage.py: DIR SCRIPT or DIR -m MODULE ... (last option)",
    )
    parser.add_argument(
        "--coverage",
        type=Path,
        nargs=2,
        metavar=("BEFORE", "AFTER"),
        help="Compare captured line and branch hits",
    )
    parser.add_argument(
        "--sarif",
        type=Path,
        nargs=2,
        metavar=("BEFORE", "AFTER"),
        help="Compare local SARIF 2.1.0 reports from a project linter",
    )
    parser.add_argument(
        "--trace",
        type=Path,
        help="Summarize VizTracer calls or Kineto kernels in a local Chrome trace (.json or .json.gz)",
    )
    parser.add_argument(
        "--benchmark",
        type=Path,
        nargs=2,
        metavar=("BEFORE", "AFTER"),
        help="Compare matched workload receipts",
    )
    parser.add_argument(
        "--tolerance", type=float, default=1.0, help="Allowed benchmark regression in percent"
    )
    parser.add_argument("--json", action="store_true", help="Print complete machine-readable deltas")
    args = parser.parse_args()
    if any(not re.fullmatch(r"\.[\w][\w+.-]*", ext) for ext in args.source_suffix):
        parser.error("use a literal source suffix such as .proto")
    args.snapshot = args.snapshot or args.refresh is not None
    recording = args.record_coverage is not None
    if recording and len(args.record_coverage) < 2:
        parser.error("use --record-coverage DIR SCRIPT or DIR -m MODULE")
    if (args.snapshot or recording) and any(
        [
            args.full,
            args.history,
            args.deep,
            args.route,
            args.impact,
            args.coverage,
            args.sarif,
            args.benchmark,
            args.trace,
            recording and (args.calls or args.policy or args.acceptance_dir or args.scripts_dir),
        ]
    ):
        parser.error("capture a snapshot or coverage separately from analysis")
    if args.history < 0 or args.max_complexity < 1 or not 0 <= args.tolerance <= 100:
        parser.error("invalid history window, complexity threshold, or tolerance")
    return args


def main() -> int:
    args = parse_args()
    try:
        report = run(args)
    except (
        EOFError,
        ImportError,
        OSError,
        subprocess.SubprocessError,
        ValueError,
        SyntaxError,
        RuntimeError,
        OverflowError,
        AttributeError,
        KeyError,
        TypeError,
        zlib.error,
    ) as error:
        print(f"Review incomplete: {error}", file=sys.stderr)
        return 2
    if args.json or args.snapshot or args.record_coverage:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    else:
        summarize(report)
    if args.snapshot or args.record_coverage:
        return 0
    regression = any(x["regression"] for x in report.get("benchmark", {}).values())
    return int(
        bool(
            report["delta"]["new"]
            or report["delta"]["worse"]
            or report.get("coverage", {}).get("lost")
            or regression
        )
    )


if __name__ == "__main__":
    sys.exit(main())
