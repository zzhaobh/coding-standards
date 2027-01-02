"""Python import boundaries and reachability. Never import the project under review."""

from __future__ import annotations

import ast
import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass
from fnmatch import fnmatchcase

import calls


def module(path: str) -> str:
    return path.removesuffix(".py").replace("/", ".").removesuffix(".__init__")


@dataclass(frozen=True)
class Import:
    target: str
    member: str
    line: int
    type_only: bool

    @property
    def symbol(self):
        if self.member and not self.target.endswith("." + self.member):
            return f"{self.target}.{self.member}"
        return self.target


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


def validate_rule(rule, codes, fields):
    keys = {"code", "reason", "source"} | fields
    if (
        not isinstance(rule, dict)
        or set(rule) != keys
        or any(not isinstance(rule[k], str) or not rule[k].strip() for k in keys - {"targets"})
    ):
        raise ValueError(f"Invalid policy rule: {rule}")
    if rule["code"] in codes:
        raise ValueError(f"Repeated policy code: {rule['code']}")
    codes.add(rule["code"])


def structural_matches(content, pattern):
    from ast_grep_py import SgRoot

    root = SgRoot(content, "python").root()
    return [match.range().start.line + 1 for match in root.find_all(pattern=pattern)]


@dataclass(frozen=True)
class Policy:
    production: str = ""
    acceptance: str = ""
    scripts: str = ""
    private_packages: tuple[str, ...] = ()
    boundary: tuple[dict, ...] = ()
    call_boundary: tuple[dict, ...] = ()
    pattern: tuple[dict, ...] = ()

    def __post_init__(self):
        for folder in (self.production, self.acceptance, self.scripts):
            if folder and not folder.endswith("/"):
                raise ValueError(f"directory requires a trailing slash: {folder}")
        if isinstance(self.private_packages, str):
            raise ValueError("private_packages must be a list")
        codes = {"ARCH06"}
        for rule in (*self.boundary, *self.call_boundary):
            validate_rule(rule, codes, {"targets"})
            targets = rule["targets"]
            if (
                not isinstance(targets, list)
                or not targets
                or any(not isinstance(t, str) or not t.strip() for t in targets)
            ):
                raise ValueError(f"Invalid targets: {targets}")
        for rule in self.pattern:
            validate_rule(rule, codes, {"pattern", "valid", "invalid"})
            for label in ("invalid", "valid"):
                ast.parse(rule[label])
                if bool(structural_matches(rule[label], rule["pattern"])) != (label == "invalid"):
                    raise ValueError(f"{rule['code']} failed its {label} example")

    def findings(self, graph, sources):
        for rule in self.pattern:
            for path, source in graph.names.items():
                if fnmatchcase(source, rule["source"]):
                    for line in structural_matches(sources[path].decode("utf-8-sig"), rule["pattern"]):
                        yield path, line, rule["code"], rule["reason"]
        for rule in self.boundary:
            callers = {p for p, name in graph.names.items() if fnmatchcase(name, rule["source"])}
            if callers:
                yield from graph.forbidden_imports(callers, rule)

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


def import_index(edges):
    """Use paths as node IDs so snapshots need no importable packages or target execution."""
    from grimp import ImportGraph

    index = ImportGraph()
    for a, b in sorted(edges):
        index.add_import(importer=a, imported=b)
    return index


def forwarded_call(node):
    """Only suggest exact argument forwarding. Decorated or transformed calls need context."""
    if not isinstance(node, ast.FunctionDef) or node.decorator_list or len(node.body) != 1:
        return None
    stmt = node.body[0]
    if not isinstance(stmt, ast.Return) or not isinstance(stmt.value, ast.Call):
        return None
    args, call = node.args, stmt.value
    if args.kwonlyargs or args.kwarg or args.vararg or args.defaults or call.keywords:
        return None
    names = [x.arg for x in args.posonlyargs + args.args]
    if names and names == [ast.unparse(x) for x in call.args]:
        return ast.unparse(call.func)
    return None


def return_shape(body):
    """Compare a terminal guard and a conditional expression with the same branches."""
    match body:
        case [*prefix, ast.If(test, [ast.Return(a)], []), ast.Return(b)]:
            pass
        case [*prefix, ast.If(test, [ast.Return(a)], [ast.Return(b)])]:
            pass
        case [*prefix, ast.Return(ast.IfExp(test, a, b))]:
            pass
        case _:
            return body
    if a is None or b is None:
        return body
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        test, a, b = test.operand, b, a
    return [*prefix, ast.Return(ast.IfExp(test, a, b))]


def function_key(node):
    """Fingerprint executable structure with consistent local renaming. Never emit source text."""
    body = node.body[1:] if ast.get_docstring(node, clean=False) is not None else node.body
    tree = ast.Module(body=return_shape(body), type_ignores=[])
    parts = list(ast.walk(tree))
    scoped = (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.Nonlocal, ast.Global)
    if len(parts) < 18 or any(isinstance(item, scoped) for item in parts):
        return None
    args = node.args
    ordered = (*args.posonlyargs, *args.args, args.vararg, *args.kwonlyargs, args.kwarg)
    names = {arg.arg: ("parameter", i) for i, arg in enumerate(ordered) if arg}
    for part in parts:
        if isinstance(part, ast.Name) and isinstance(part.ctx, ast.Store):
            names.setdefault(part.id, ("local", len(names)))

    # Keep field boundaries, API names, literals and operand roles. Never modify the shared AST.
    def shape(part):
        if isinstance(part, ast.Name) and part.id in names:
            return ("local", names[part.id], type(part.ctx).__name__)
        if isinstance(part, ast.AST):
            return (type(part).__name__, tuple((k, shape(v)) for k, v in ast.iter_fields(part)))
        if isinstance(part, list):
            return tuple(map(shape, part))
        return part

    return hashlib.sha256(repr((type(node).__name__, shape(tree))).encode()).digest()


def alternatives(node):
    """Collect comparable literal sets. Mixed selectors and computed cases are inconclusive."""
    match node:
        case ast.Subscript(value, ast.Tuple(items)) if calls.dotted(value) in {"Literal", "typing.Literal"}:
            return items
        case ast.Dict(keys, values) if all(isinstance(v, (ast.Name, ast.Attribute)) for v in values):
            return keys
        case ast.Match(_, cases):
            items = []
            for case in cases:
                match case:
                    case ast.match_case(ast.MatchValue(value), None):
                        items.append(value)
                    case ast.match_case(ast.MatchAs(None, None), None):
                        continue
                    case _:
                        return []
            return items
        case ast.If():
            return branch_values(node)
    return []


def branch_values(node):
    items = []
    selector = ""
    while isinstance(node, ast.If):
        match node.test:
            case ast.Compare(left, [ast.Eq()], [value]):
                name = calls.dotted(left)
                if not name or (selector and name != selector):
                    return []
                selector = name
                items.append(value)
            case _:
                return []
        node = node.orelse[0] if len(node.orelse) == 1 else None
    return items


def operator_bindings(tree, graph, path):
    """Describe explicit local dispatch separately from direct language-server calls."""
    names = {
        alias.asname or alias.name: f"{node.module}.{alias.name}"
        for node in tree.body
        if isinstance(node, ast.ImportFrom) and node.module in ("triton", "torch.library")
        for alias in node.names
    }
    kernels, operators = set(), set()
    for fn in tree.body:
        if not isinstance(fn, ast.FunctionDef):
            continue
        for decorator in fn.decorator_list:
            spelling = ast.unparse(decorator.func if isinstance(decorator, ast.Call) else decorator)
            name = names.get(spelling, spelling)
            if name == "triton.jit":
                kernels.add(fn.name)
            if name in {"torch.library.triton_op", "torch.library.custom_op"}:
                operators.add(fn.name)
    if not kernels and not operators:
        return None
    links = []
    local = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
    for call in (node for node in ast.walk(tree) if isinstance(node, ast.Call)):
        for source, relation, target in dispatch(
            call, names, kernels, operators, graph.scope(path, call.lineno)
        ):
            if source and target in local:
                links.append(
                    {"source": source, "relation": relation, "target": target, "line": call.lineno}
                )
    return links


def dispatch(call, names, kernels, operators, owner):
    func = call.func
    if isinstance(func, ast.Subscript):
        target = func.value
        if isinstance(target, ast.Call) and target.args:
            wrapper = ast.unparse(target.func)
            if names.get(wrapper, wrapper) == "torch.library.wrap_triton":
                target = target.args[0]
        if isinstance(target, ast.Name) and target.id in kernels:
            yield owner, "launches", target.id
    elif isinstance(func, ast.Attribute) and func.attr == "register_autograd":
        op = ast.unparse(func.value)
        if op in operators:
            args = {kw.arg: kw.value for kw in call.keywords}
            backward = call.args[0] if call.args else args.get("backward")
            if backward is not None:
                yield op, "registers backward", ast.unparse(backward)
            if context := args.get("setup_context"):
                yield op, "registers context", ast.unparse(context)


class Graph:
    def __init__(
        self, sources: dict[str, bytes], paths: set[str], policy: Policy, *, indexed=False, clones=False
    ):
        self.lines = {p: len(content.splitlines()) for p, content in sources.items()}
        self.cli, self.edges, self.typing = set(), set(), set()
        self.operators = {}
        self.facts = {}
        self.clones = defaultdict(list)
        self.choices = defaultdict(list)
        self.findings, self.forwarders = [], []
        self.functions, self.names, self.locations = {}, {}, {}
        self.symbols = defaultdict(list)
        self.siblings = defaultdict(list)
        paths = {p for p in paths if p.endswith(".py")}
        source_root = "" if "src/__init__.py" in paths else "src/"
        modules = {module(p): p for p in sorted(paths)}
        for p in sorted(paths):
            modules.setdefault(module(p.removeprefix(source_root)), p)
        for path, content in sources.items():
            if path not in paths:
                continue
            tree = ast.parse(content, filename=path)
            self.names[path] = module(path.removeprefix(source_root))
            self.describe(path, tree)
            if b"triton" in content or b"custom_op" in content:
                links = operator_bindings(tree, self, path)
                if links is not None:
                    self.operators[path] = links
            for ref in imports(path.removeprefix(source_root), tree, modules):
                self.add_import(path, ref, modules, policy)
            if indexed:
                self.facts[path] = calls.collect(tree, self.names[path], path)
            if clones:
                self.index_clones(path, tree)
        self.resolve_script_imports()
        self.typing -= self.edges
        self.edges |= self.typing
        self.findings.extend(policy.findings(self, sources))

    def index_clones(self, path, tree):
        nested = {n.orelse[0] for n in ast.walk(tree) if isinstance(n, ast.If) and len(n.orelse) == 1}
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if key := function_key(node):
                    name = self.scope(path, node.lineno)
                    self.clones[key].append(
                        {"symbol": f"{path}:{name}", "line": node.lineno, "end": node.end_lineno}
                    )
            if node in nested and isinstance(node, ast.If):
                continue
            items = alternatives(node)
            values = {v.value for v in items if isinstance(v, ast.Constant) and isinstance(v.value, str)}
            if len(values) >= 2 and len(values) == len(items):
                name = self.scope(path, node.lineno) or "<module>"
                self.choices[frozenset(values)].append(
                    {"symbol": f"{path}:{name}", "line": node.lineno, "kind": type(node).__name__}
                )

    @property
    def python_paths(self):
        return {p for p in self.lines if p.endswith(".py")}

    def scope(self, path, line):
        return ".".join(name for start, end, name in self.functions.get(path, ()) if start <= line <= end)

    def describe(self, path, tree):
        self.functions[path] = []
        for node in ast.walk(tree):
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                self.functions[path].append((node.lineno, node.end_lineno, node.name))
                if target := forwarded_call(node):
                    self.forwarders.append(
                        {"path": path, "line": node.lineno, "name": node.name, "target": target}
                    )
        if any(
            isinstance(n, ast.If) and ast.unparse(n.test) == "__name__ == '__main__'" for n in tree.body
        ):
            self.cli.add(path)

    def add_import(self, path, ref, modules, policy):
        source = self.names[path]
        destination = modules.get(ref.target)
        if destination is None:
            sibling = modules.get(f"{source.rpartition('.')[0]}.{ref.target}")
            if sibling and sibling != path:
                self.siblings[path].append((sibling, ref))
        if destination and path != destination:
            edge = (path, destination)
            (self.typing if ref.type_only else self.edges).add(edge)
            if not ref.type_only:
                self.locations.setdefault(edge, ref.line)
        if source == ref.target:
            return
        if not ref.type_only and policy.boundary:
            self.symbols[ref.symbol].append((path, ref.line))
        if (
            ref.member.startswith("_")
            and not ref.member.startswith("__")
            and policy.crosses_boundary(source, ref.target)
        ):
            self.findings.append(
                (path, ref.line, "ARCH06", f"Cross-module private import {ref.target} → {ref.member}")
            )

    def resolve_script_imports(self):
        """A directly executed script keeps its directory on the import path for its helpers."""
        pending = list(self.cli)
        while pending:
            source = pending.pop()
            for target, ref in self.siblings.pop(source, ()):
                edge = source, target
                if ref.type_only:
                    self.typing.add(edge)
                    continue
                self.edges.add(edge)
                self.locations.setdefault(edge, ref.line)
                if source in self.facts:
                    package = self.names[source].rpartition(".")[0]
                    calls.resolve_sibling(self.facts[source], ref.target, f"{package}.{ref.target}")
                if source.rpartition("/")[0] == target.rpartition("/")[0]:
                    pending.append(target)

    def forbidden_imports(self, callers, rule):
        # A terminal represents a specific imported symbol, even if it has no source file.
        index = import_index(self.edges - self.typing)
        for prefix in rule["targets"]:
            terminals = {}
            for symbol, sites in self.symbols.items():
                if symbol != prefix and not symbol.startswith(prefix + "."):
                    continue
                for path, line in sites:
                    terminals.setdefault(path, (line, symbol))
                    if path in callers:
                        yield path, line, rule["code"], f"{rule['reason']} → {symbol}"
            if not terminals:
                continue
            sink = "target:" + prefix
            for terminal in terminals:
                index.add_import(importer=terminal, imported=sink)
            for path in sorted((callers - terminals.keys()) & index.find_downstream_modules(sink)):
                chain = index.find_shortest_chain(path, sink)
                line, symbol = terminals[chain[-2]]
                steps = " → ".join([*chain[1:-2], f"{chain[-2]}:{line}", symbol])
                yield path, self.locations[chain[:2]], rule["code"], f"{rule['reason']} via {steps}"
            index.remove_module(sink)


def reachability(edges, nodes):
    index = import_index(edges)
    reachable = {p: index.find_upstream_modules(p) for p in index.modules}
    pairs = sum(map(len, reachable.values()))
    largest = max(
        (sum(p in reachable[q] for q in targets) + 1 for p, targets in reachable.items()),
        default=int(bool(nodes)),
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


def cycle_examples(index, added):
    cycles = []
    for a, b in sorted(added):
        if chain := index.find_shortest_chain(b, a):
            cycles.append([a, *chain])
        if len(cycles) == 5:
            break
    return cycles


def compare_graphs(old: Graph, new: Graph, changed: set[str], policy: Policy) -> dict:
    paths = old.python_paths | new.python_paths
    changed = changed & paths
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
    runtime = new.edges - new.typing
    index = import_index(runtime)
    report["cycles_on_added_edges"] = cycle_examples(index, runtime - (old.edges - old.typing))
    report["cycle_breakers"] = (
        sorted(index.nominate_cycle_breakers(*sorted(index.modules))) if runtime else []
    )
    inbound = Counter(b for _, b in runtime)
    report["forwarders"] = [{**item, "importers": inbound[item["path"]]} for item in new.forwarders]
    return report


def route(graph, source, target):
    for path in (source, target):
        if path not in graph.python_paths:
            raise ValueError(f"Unknown Python path: {path}")
    index = import_index(graph.edges - graph.typing)
    if source == target:
        return [source]
    if not {source, target} <= index.modules:
        return []
    return list(index.find_shortest_chain(source, target) or ())
