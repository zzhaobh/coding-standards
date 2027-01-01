"""Python import boundaries and reachability. Never import the project under review."""

from __future__ import annotations

import ast
from collections import defaultdict, deque
from dataclasses import dataclass
from fnmatch import fnmatchcase


def module(path: str) -> str:
    return path.removesuffix(".py").replace("/", ".").removesuffix(".__init__")


@dataclass(frozen=True)
class Import:
    target: str
    member: str
    line: int
    type_only: bool


def imports(path: str, tree: ast.Module, modules: dict[str, str]):
    """Resolve explicit imports, including local ones and constant dynamic module names."""
    guarded = {
        sub
        for node in ast.walk(tree)
        if isinstance(node, ast.If) and ast.unparse(node.test) in ("TYPE_CHECKING", "typing.TYPE_CHECKING")
        for stmt in node.body
        for sub in ast.walk(stmt)
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield Import(alias.name, "", node.lineno, node in guarded)
        elif isinstance(node, ast.ImportFrom):
            name = node.module or ""
            if node.level:
                parent = path[:-3].replace("/", ".").rsplit(".", node.level)[0]
                name = f"{parent}.{name}" if name else parent
            for alias in node.names:
                child = f"{name}.{alias.name}"
                target = child if child in modules else name
                yield Import(target, alias.name, node.lineno, node in guarded)
        elif isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant):
            name = node.args[0].value
            if isinstance(name, str) and ast.unparse(node.func) in (
                "importlib.import_module",
                "__import__",
            ):
                if name.startswith("."):
                    continue
                yield Import(name, "", node.lineno, node in guarded)


def valid_rule(rule):
    return (
        isinstance(rule, dict)
        and set(rule) == {"code", "reason", "source", "targets"}
        and all(isinstance(rule[k], str) and rule[k].strip() for k in ("code", "reason", "source"))
        and isinstance(rule["targets"], list)
        and bool(rule["targets"])
        and all(isinstance(target, str) and target.strip() for target in rule["targets"])
    )


@dataclass(frozen=True)
class Policy:
    production: str = ""
    acceptance: str = ""
    scripts: str = ""
    private_packages: tuple[str, ...] = ()
    boundary: tuple[dict, ...] = ()

    def __post_init__(self):
        for folder in (self.production, self.acceptance, self.scripts):
            if folder and not folder.endswith("/"):
                raise ValueError(f"directory requires a trailing slash: {folder}")
        if isinstance(self.private_packages, str):
            raise ValueError("private_packages must be a list")
        codes = {"ARCH06"}
        for rule in self.boundary:
            if not valid_rule(rule) or rule["code"] in codes:
                raise ValueError(f"invalid or repeated boundary rule: {rule}")
            codes.add(rule["code"])

    def violations(self, path: str, ref: Import, source_root: str):
        source = module(path.removeprefix(source_root))
        if source == ref.target:
            return
        if not ref.type_only:
            symbol = ref.target
            if ref.member and not ref.target.endswith("." + ref.member):
                symbol += "." + ref.member
            for rule in self.boundary:
                if fnmatchcase(source, rule["source"]) and any(
                    symbol == name or symbol.startswith(name + ".") for name in rule["targets"]
                ):
                    yield path, ref.line, rule["code"], f"{rule['reason']} → {symbol}"
        if ref.member.startswith("_") and not ref.member.startswith("__"):
            if self.crosses_boundary(source, ref.target):
                yield path, ref.line, "ARCH06", f"Cross-module private import {ref.target} → {ref.member}"

    def crosses_boundary(self, source, target):
        scripts = self.scripts.replace("/", ".")
        if scripts and source.startswith(scripts) and target.startswith(scripts):
            return True
        for package in self.private_packages:
            prefix = package + "."
            if source.startswith(prefix) and target.startswith(prefix):
                depth = len(prefix.split("."))
                return source.split(".")[:depth] != target.split(".")[:depth]
        return False


class Graph:
    def __init__(self, sources: dict[str, bytes], paths: set[str], policy: Policy):
        self.lines = {p: len(content.splitlines()) for p, content in sources.items()}
        self.cli = set()
        self.edges = set()
        self.typing = set()
        self.findings = []
        self.functions = {}
        source_root = "" if "src/__init__.py" in paths else "src/"
        modules = {module(p): p for p in sorted(paths)}
        for p in sorted(paths):
            if p.startswith(source_root):
                modules.setdefault(module(p.removeprefix(source_root)), p)
        for path, content in sources.items():
            tree = ast.parse(content, filename=path)
            self.functions[path] = [
                (n.lineno, n.end_lineno, n.name)
                for n in ast.walk(tree)
                if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            ]
            if any(
                isinstance(n, ast.If) and ast.unparse(n.test) == "__name__ == '__main__'" for n in tree.body
            ):
                self.cli.add(path)
            local = path.removeprefix(source_root)
            for ref in imports(local, tree, modules):
                destination = modules.get(ref.target)
                if destination is None and path in self.cli:
                    folder = local.rpartition("/")[0].replace("/", ".")
                    destination = modules.get(f"{folder}.{ref.target}")
                if destination and path != destination:
                    (self.typing if ref.type_only else self.edges).add((path, destination))
                self.findings.extend(policy.violations(path, ref, source_root))
        self.typing -= self.edges
        self.edges |= self.typing


def reachability(edges: set[tuple[str, str]], nodes: set[str]) -> dict:
    """Count ordered distinct pairs and size of the largest mutually reachable group."""
    children = defaultdict(set)
    for source, target in edges:
        children[source].add(target)
    reachable = {}
    for source in nodes:
        seen = set()
        pending = [source]
        while pending:
            node = pending.pop()
            if node not in seen:
                seen.add(node)
                pending.extend(children[node] - seen)
        reachable[source] = seen - {source}
    pairs = sum(map(len, reachable.values()))
    largest = max(
        (sum(p in reachable[q] for q in targets) + 1 for p, targets in reachable.items()), default=0
    )
    return {"reachable": pairs, "indirect_only": pairs - len(edges), "largest_scc": largest}


def metrics(graph: Graph, scope: set[str], scripts: str, *, exclude_types: bool = False) -> dict:
    nodes = scope & graph.lines.keys()
    edges = graph.edges - graph.typing if exclude_types else graph.edges
    internal = {(a, b) for a, b in edges if a in nodes and b in nodes}
    inbound = sum(a not in nodes and b in nodes for a, b in edges)
    outbound = sum(a in nodes and b not in nodes for a, b in edges)
    script_edges = {(a, b) for a, b in internal if a.startswith(scripts) and b.startswith(scripts)}
    return {
        "files": len(nodes),
        "lines": sum(graph.lines[p] for p in nodes),
        "entries": len(graph.cli & nodes),
        "internal": len(internal),
        "incoming": inbound,
        "outgoing": outbound,
        "direct": len(internal) + inbound + outbound,
        "entry_to_entry": sum(a in graph.cli and b in graph.cli for a, b in script_edges),
        "support_to_entry": sum(a not in graph.cli and b in graph.cli for a, b in script_edges),
        **reachability(internal, nodes),
    }


def cycle_examples(edges, added, limit=5):
    """Give concrete return paths for added edges, including function-local imports."""
    children = defaultdict(list)
    for a, b in sorted(edges):
        children[a].append(b)
    cycles = []
    for a, b in added:
        paths = deque([[a, b]])
        seen = {b}
        while paths:
            chain = paths.popleft()
            if chain[-1] == a:
                cycles.append(chain)
                break
            for nxt in children[chain[-1]]:
                if nxt not in seen:
                    paths.append([*chain, nxt])
                    seen.add(nxt)
        if len(cycles) == limit:
            break
    return cycles


def compare_graphs(old: Graph, new: Graph, changed: set[str], policy: Policy) -> dict:
    paths = old.lines.keys() | new.lines.keys()
    scopes = {"repository": paths}
    if policy.production:
        scopes["production"] = {p for p in paths if p.startswith(policy.production)}
    affected = changed
    if policy.acceptance:
        scripts = {p for p in paths if p.startswith(policy.acceptance)}
        callers = {a for a, b in old.edges | new.edges if b in scripts}
        affected = scripts | changed | callers
        scopes["acceptance"] = scripts
    scopes["combined"] = affected
    report = {
        name: {"before": metrics(old, scope, policy.scripts), "after": metrics(new, scope, policy.scripts)}
        for name, scope in scopes.items()
    }
    scope = scopes.get("production", paths)
    report["excluding_types"] = {
        "before": metrics(old, scope, policy.scripts, exclude_types=True),
        "after": metrics(new, scope, policy.scripts, exclude_types=True),
    }
    for label, edges in (("added", new.edges - old.edges), ("removed", old.edges - new.edges)):
        report[label] = sorted((a, b) for a, b in edges if a in affected or b in affected)
        report[label + "_internal"] = sum(a in affected and b in affected for a, b in edges)
    report["cycles_on_added_edges"] = cycle_examples(
        new.edges - new.typing, sorted((new.edges - new.typing) - (old.edges - old.typing))
    )
    return report
