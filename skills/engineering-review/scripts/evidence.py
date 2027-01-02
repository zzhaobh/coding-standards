"""Compare measured behavior independently of static findings."""

from __future__ import annotations

import gzip
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path


def source_hashes(root, source):
    folder = (root / source).resolve()
    if not folder.is_relative_to(root) or not folder.is_dir() or folder == root:
        raise ValueError("Coverage needs a production subdirectory inside the checkout")
    hashes = {}
    for path in sorted(folder.rglob("*.py")):
        if path.is_symlink():
            raise ValueError(f"Ambiguous coverage source: {path}")
        hashes[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    if not hashes:
        raise ValueError("No Python sources in coverage scope")
    return hashes


def record_coverage(root, source, *command):
    """Only this explicit mode runs target code. Bind each run to its production sources."""
    import coverage

    if not command:
        raise ValueError("Supply a script or -m MODULE after the production directory")
    hashes = source_hashes(root, source)
    with tempfile.TemporaryDirectory() as directory:
        env = dict(os.environ, COVERAGE_FILE=str(Path(directory) / "data"), COVERAGE_RCFILE=os.devnull)
        tool = [sys.executable, "-B", "-m", "coverage"]
        subprocess.run(
            [*tool, "run", "--branch", "--source", source, *command],
            cwd=root,
            env=env,
            stdout=sys.stderr,
            check=True,
        )
        result = subprocess.check_output([*tool, "json", "-o", "-"], cwd=root, env=env)
    report = json.loads(result)
    if hashes != source_hashes(root, source) or not report["meta"]["branch_coverage"]:
        raise ValueError("Sources changed during measurement or branches were not collected")
    files = report["files"]
    if not set(files) <= hashes.keys() or not any(x["executed_lines"] for x in files.values()):
        raise ValueError("No matching production coverage")
    return {
        "version": coverage.__version__,
        "source": source,
        "hashes": hashes,
        "hits": {
            p: {"lines": v["executed_lines"], "branches": v["executed_branches"]} for p, v in files.items()
        },
    }


def coverage_delta(root, before, after):
    old, new = (json.loads(path.read_bytes()) for path in (before, after))
    if any(old[k] != new[k] for k in ("version", "source", "hashes")) or old["hashes"] != source_hashes(
        root, old["source"]
    ):
        raise ValueError(
            "Compare coverage on identical production sources with the same coverage.py version"
        )
    lost, gained, counts = {}, {}, {}
    for label in ("lines", "branches"):

        def hits(data, kind=label):
            return {
                (p, tuple(n) if kind == "branches" else n)
                for p, row in data["hits"].items()
                for n in row[kind]
            }

        a, b = hits(old), hits(new)
        if label == "lines" and (not a or not b):
            raise ValueError("Empty coverage cannot establish behavior")
        counts[label] = [len(a), len(b)]
        for diff, store in ((a - b, lost), (b - a, gained)):
            for path, item in sorted(diff):
                store.setdefault(path, {"lines": [], "branches": []})[label].append(item)
    return {"counts": counts, "lost": lost, "gained": gained}


def trace_summary(root, path):
    """Keep Python nesting separate from asynchronous device work in a Chrome trace."""
    with gzip.open(path) if path.suffix == ".gz" else path.open("rb") as stream:
        trace = json.load(stream)
    if trace.get("metadata", {}).get("viztracer_overflow"):
        raise ValueError("Trace buffer overflowed. Capture a smaller window")
    events, kernels = defaultdict(list), []
    for row in trace["traceEvents"]:
        if row["ph"] != "X":
            continue
        if row.get("cat") == "kernel":
            kernels.append(row)
            continue
        match = re.fullmatch(r"(.+) \((.+\.py):(\d+)\)", row["name"])
        if not match:
            continue
        name, filename, line = match.groups()
        source = (root / filename).resolve()
        if source.is_relative_to(root):
            label = f"{source.relative_to(root)}:{line} {name}"
            events[row["pid"], row["tid"]].append((row["ts"], row["dur"], label))
    if not events and not kernels:
        raise ValueError(
            "No local Python calls or complete device kernels. Check trace capture and filters"
        )
    summary = nested_calls(events)
    if kernels:
        summary.update(device_work(kernels))
    return summary


def device_work(rows):
    """Union intervals on each device. Overlapping streams share time, never a Python call stack."""
    duration, count, active, ends = Counter(), Counter(), Counter(), {}
    for row in sorted(rows, key=lambda r: r["ts"]):
        device, stream = row["args"]["device"], row["args"]["stream"]
        name, start, elapsed = row["name"], row["ts"], row["dur"]
        if (
            not all(type(i) is int and i >= 0 for i in (device, stream))
            or not isinstance(name, str)
            or not name.strip()
        ):
            raise ValueError("Expected a kernel name and numeric device and stream IDs")
        if (
            not all(type(t) in (int, float) and math.isfinite(t) for t in (start, elapsed, start + elapsed))
            or elapsed < 0
        ):
            raise ValueError("Invalid device timing")
        key = device, stream, name
        duration[key] += elapsed
        count[key] += 1
        end, previous = start + elapsed, ends.get(device, start)
        active[device] += max(0, elapsed - max(0, previous - start))
        ends[device] = max(previous, end)
    return {
        "device_active_us": dict(active),
        "kernels": [
            {"device": d, "stream": s, "name": n, "calls": count[d, s, n], "total_us": us}
            for (d, s, n), us in duration.most_common()
        ],
    }


def nested_calls(events):
    calls, elapsed, edges = Counter(), Counter(), Counter()
    for rows in events.values():
        stack = []
        for start, duration, label in sorted(rows, key=lambda item: (item[0], -item[1])):
            end = start + duration
            if not math.isfinite(end) or duration < 0:
                raise ValueError("Invalid trace timing")
            while stack and (start >= stack[-1][0] or end > stack[-1][0]):
                stack.pop()
            if stack:
                edges[stack[-1][1], label] += 1
            calls[label] += 1
            elapsed[label] += duration
            stack.append((end, label))
    return {
        "calls": calls.total(),
        "functions": [
            {"function": f, "calls": calls[f], "inclusive_us": d} for f, d in elapsed.most_common()
        ],
        "edges": [{"caller": a, "callee": b, "calls": n} for (a, b), n in edges.most_common()],
    }


def measurements(receipt):
    """Each metric declares its direction. Projects choose the units and measurement procedure."""
    if not isinstance(receipt, dict) or receipt.get("traced", False) is not False:
        raise ValueError("Expected an untraced benchmark result")
    workload = receipt.get("workload")
    if not isinstance(workload, dict) or not workload or any(v in (None, "") for v in workload.values()):
        raise ValueError("Describe the workload with a nonempty object")
    metrics = {}
    for group in ("higher_is_better", "lower_is_better"):
        values = receipt.get(group, {})
        if not isinstance(values, dict):
            raise ValueError(f"Expected a mapping of metric names to values in {group}")
        for name, value in values.items():
            if not name.strip() or name in metrics:
                raise ValueError(f"Empty or repeated metric name: {name!r}")
            if type(value) not in (float, int) or not math.isfinite(value) or value < 0:
                raise ValueError(f"Expected a finite, nonnegative measurement for {name}")
            metrics[name] = (group, value)
    if not metrics:
        raise ValueError("Supply metrics under higher_is_better or lower_is_better")
    return json.dumps(workload, sort_keys=True, allow_nan=False), metrics


def benchmark(before, after, tolerance):
    old_work, old = measurements(json.loads(before.read_bytes()))
    new_work, new = measurements(json.loads(after.read_bytes()))
    if old_work != new_work or old.keys() != new.keys():
        raise ValueError("Use identical workload descriptors and metric names")
    report = {}
    for metric, (direction, value) in old.items():
        new_direction, current = new[metric]
        if direction != new_direction or value == 0:
            raise ValueError(f"Use the same direction and a positive baseline for {metric}")
        change = (current / value - 1) * 100
        if not math.isfinite(change):
            raise ValueError(f"Unrepresentable percentage change for {metric}")
        cost = -change if direction == "higher_is_better" else change
        report[metric] = {
            "before": value,
            "after": current,
            "direction": direction,
            "change_pct": change,
            "regression": cost > tolerance + 1e-9,
        }
    return report
