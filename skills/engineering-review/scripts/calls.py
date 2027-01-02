"""Index Python definitions once. Re-link symbolic sites when a different file changes."""

from __future__ import annotations

import ast
import builtins
from collections import Counter, defaultdict, deque
from fnmatch import fnmatchcase
from hashlib import sha256
from importlib.util import resolve_name


def dotted(node):
    """Only retain identifiers and paths, never arguments or literal keys."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and (base := dotted(node.value)):
        return f"{base}.{node.attr}"
    if isinstance(node, ast.Call) and (base := dotted(node.func)):
        return base + "()"
    if isinstance(node, ast.Subscript) and (base := dotted(node.value)):
        return indexed(base, node.slice)
    return ""


def indexed(base, key):
    if isinstance(key, ast.Constant) and isinstance(key.value, str):
        return base + "[" + sha256(key.value.encode("utf-8", "surrogatepass")).hexdigest()[:20] + "]"
    return ""


def registration(name):
    verb = name.rpartition(".")[2]
    return verb in {"register", "subscribe", "add_hook", "add_callback"} or (
        verb.startswith("register_") and verb.endswith("hook")
    )


class Sites(ast.NodeVisitor):
    """Facts are file-local and JSON-safe. No traversal executes a decorator or imports a target."""

    def __init__(self, name, package):
        self.name = name
        self.package = package
        self.owner = name
        self.definitions = {}
        self.bindings = {}
        self.bases = {}
        self.sites = defaultdict(list)

    def bind(self, name, target="", kind="alias", *, address=None):
        # Rebinding, including shadowing by a parameter, prevents a confident match.
        address = address or self.owner + "." + name
        value = [kind, self.owner, target] if target or kind == "definition" else None
        if address in self.bindings and self.bindings[address] != value:
            value = None
        self.bindings[address] = value

    def visit_Import(self, node):
        for item in node.names:
            name = item.asname or item.name.partition(".")[0]
            self.bind(name, item.name if item.asname else name, "import")

    def visit_ImportFrom(self, node):
        try:
            base = resolve_name("." * node.level + (node.module or ""), self.package)
        except ImportError:
            return
        for item in node.names:
            self.bind(item.asname or item.name, base + "." + item.name, "import")

    def visit_If(self, node):
        if dotted(node.test) in ("TYPE_CHECKING", "typing.TYPE_CHECKING"):
            for stmt in node.orelse:
                self.visit(stmt)
            return
        self.generic_visit(node)

    def define(self, node):
        self.bind(node.name, kind="definition")
        key = self.owner + "." + node.name
        if key in self.definitions:
            self.bindings[key] = None
        self.definitions[key] = node.lineno
        for decorator in node.decorator_list:
            func = decorator.func if isinstance(decorator, ast.Call) else decorator
            if registration(dotted(func)):
                self.sites[self.owner].append([node.name, decorator.lineno, "registers"])
                if isinstance(decorator, ast.Call):
                    self.register_key(decorator, node.name)
            self.visit(decorator)
        return key

    def visit_ClassDef(self, node):
        parent = self.owner
        self.owner = self.define(node)
        self.bases[self.owner] = [dotted(base) for base in node.bases]
        for stmt in node.body:
            self.visit(stmt)
        self.owner = parent

    def visit_FunctionDef(self, node):
        parent = self.owner
        self.owner = self.define(node)
        args = node.args
        for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg):
            if arg:
                self.bind(arg.arg, dotted(arg.annotation), "annotation")
        for stmt in node.body:
            self.visit(stmt)
        self.owner = parent

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Return(self, node):
        # Keep single-target factories. Two different exits invalidate the inference.
        self.bind("", dotted(node.value), "factory", address=self.owner + "()")
        self.generic_visit(node)

    def visit_Assign(self, node):
        self.visit(node.value)
        for dest in node.targets:
            if isinstance(dest, ast.Name) and isinstance(node.value, ast.Dict):
                for key, value in zip(node.value.keys, node.value.values, strict=True):
                    if name := indexed(dest.id, key):
                        self.bind(name, dotted(value))
            if isinstance(dest, (ast.Name, ast.Subscript)) and (name := dotted(dest)):
                self.bind(name, dotted(node.value))
            else:
                self.visit(dest)

    def visit_AnnAssign(self, node):
        if isinstance(node.target, ast.Name):
            if node.value:
                self.bind(node.target.id, dotted(node.value))
            else:
                self.bind(node.target.id, dotted(node.annotation), "annotation")
        if node.value:
            self.visit(node.value)

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.bind(node.id)

    def register_key(self, call, target):
        table, _, method = dotted(call.func).rpartition(".")
        if table and method == "register" and call.args and (key := indexed(table, call.args[0])):
            self.bind(key, target)

    def visit_Call(self, node):
        name = dotted(node.func)
        self.sites[self.owner].append([name, node.lineno, "calls"])
        # A computed receiver can still have an explicit hook, e.g. layers[-1].register_hook(fn).
        if registration(node.func.attr if isinstance(node.func, ast.Attribute) else name):
            callbacks = [k.value for k in node.keywords if k.arg in {"callback", "handler", "hook", "fn"}]
            for value in callbacks or node.args[-1:]:
                if isinstance(value, (ast.Name, ast.Attribute)):
                    self.sites[self.owner].append([dotted(value), node.lineno, "registers"])
                    self.register_key(node, dotted(value))
        self.generic_visit(node)


def collect(tree, name, path):
    package = name if path.endswith("/__init__.py") else name.rpartition(".")[0]
    records = Sites(name, package)
    records.visit(tree)
    return {key: value for key, value in vars(records).items() if key not in {"owner", "package"}}


def resolve_sibling(facts, spelling, module):
    """Use the import graph's existing decision about a script's search path."""
    for binding in facts["bindings"].values():
        if binding and binding[0] == "import":
            name = binding[2]
            if name == spelling or name.startswith(spelling + "."):
                binding[2] = module + name[len(spelling) :]


def head(name):
    return name.partition(".")[0].partition("(")[0].partition("[")[0]


def prefixes(name):
    while name:
        yield name
        name = name.rpartition(".")[0]


class Index:
    def __init__(self, facts):
        self.facts = facts
        self.nodes = {}
        self.ids = {}
        self.bindings = {}
        self.bases = {}
        self.classes = set()
        self.children = defaultdict(set)
        self.modules = Counter(row["name"] for row in facts.values())
        for path, row in sorted(facts.items()):
            self.add(path, row)
        for row in facts.values():
            if self.modules[row["name"]] > 1:
                continue
            for cls, names in row["bases"].items():
                scope = cls.rpartition(".")[0]
                bases = [self.resolve(scope, name)[0] for name in names]
                self.bases[cls] = bases
                for base in bases:
                    if base in self.classes:
                        self.children[base].add(cls)

    def add(self, path, row):
        module = row["name"]
        ids = {module: path + ":<module>"}
        self.nodes[ids[module]] = 1
        for name, line in row["definitions"].items():
            ids[name] = f"{path}:{name.removeprefix(module + '.')}"
            self.nodes[ids[name]] = line
        # Both definitions remain addressable by path, but import order is unknown.
        if self.modules[module] == 1:
            self.ids.update(ids)
            self.bindings.update(row["bindings"])
            self.classes.update(row["bases"])

    def lexical(self, scope, name):
        """Look up a name in enclosing functions, skipping intervening class namespaces."""
        first = head(name)
        if not first:
            return ""
        for parent in prefixes(scope):
            key = parent + "." + first
            if parent in self.classes and parent != scope:
                if name.startswith("super().") and len(self.bases.get(parent, ())) == 1:
                    return self.bases[parent][0] + name[7:]
                continue
            cls = parent.rpartition(".")[0]
            if cls in self.classes and first in ("self", "cls"):
                return cls + name[len(first) :]
            if key in self.bindings or parent in self.modules:
                return parent + "." + name
        return ""

    def resolve(self, scope, name):
        """Follow local aliases and re-exports without guessing a global match by method name."""
        target = self.lexical(scope, name)
        inferred = ""
        seen = set()
        while target and target not in seen and len(seen) < 32:
            seen.add(target)
            bound = self.binding(target)
            if not bound:
                return target, inferred
            if not self.bindings[bound]:
                return "", "unknown"
            kind, owner, value = self.bindings[bound]
            if kind == "definition":
                return target, inferred
            if kind != "import":
                inferred = kind
                value = self.lexical(owner, value)
            target = value + target[len(bound) :]
        return "", "unknown"

    def binding(self, target):
        for prefix in prefixes(target):
            if prefix in self.bindings:
                return prefix
            key = prefix.removesuffix("()").partition("[")[0]
            if key in self.bindings:
                return key
        return None

    def method(self, cls, method):
        for _ in range(32):
            target = cls + "." + method
            if target in self.ids:
                return target
            if len(self.bases.get(cls, ())) != 1:
                break
            cls = self.bases[cls][0]
        return ""

    def receivers(self, cls):
        seen = set()
        pending = [cls]
        while pending:
            name = pending.pop()
            if name not in seen:
                seen.add(name)
                yield name
                pending.extend(self.children.get(name, ()))

    def targets(self, owner, expr):
        target, inferred = self.resolve(owner, expr)
        cls, _, method = target.rpartition(".")
        cls = cls.removesuffix("()")
        if cls in self.classes:
            owners = self.receivers(cls) if inferred == "annotation" else [cls]
            options = {self.method(k, method) for k in owners} - {""}
            return options, "may call"
        if target in self.ids and target not in self.modules:
            return {target}, "may call" if inferred else "calls"
        if target and not any(p in self.modules for p in prefixes(target)):
            return set(), "external"
        return set(), "unresolved"

    def link(self, operators):
        edges, unresolved, external = set(), set(), 0
        for path, row in sorted(self.facts.items()):
            for owner, sites in row["sites"].items():
                if self.modules[row["name"]] > 1:
                    key = (
                        path + ":" + ("<module>" if owner == row["name"] else owner[len(row["name"]) + 1 :])
                    )
                    unresolved.update((key, expr or "<computed>", line, verb) for expr, line, verb in sites)
                    continue
                for expr, line, verb in sites:
                    targets, relation = self.targets(owner, expr)
                    if targets:
                        label = relation if verb == "calls" else verb
                        edges.update((self.ids[owner], label, self.ids[t], line) for t in targets)
                    elif relation == "external" or (expr in vars(builtins) and verb == "calls"):
                        external += 1
                    else:
                        unresolved.add((self.ids[owner], expr or "<computed>", line, verb))
            for op in operators.get(path, ()):
                a, b = (path + ":" + op[k] for k in ("source", "target"))
                if a in self.nodes and b in self.nodes:
                    edges.add((a, op["relation"], b, op["line"]))
        return {
            "nodes": self.nodes,
            "edges": sorted(edges),
            "unresolved": sorted(unresolved),
            "external": external,
        }


def changes(before, after):
    """Line numbers aid navigation but do not identify an architectural relationship."""
    old = {tuple(edge[:3]) for edge in before["edges"]}
    new = {tuple(edge[:3]) for edge in after["edges"]}
    return {"added": sorted(new - old), "removed": sorted(old - new)}


def direct_paths(edges, targets):
    """One shortest syntactic witness per source. Candidates and registrations cannot fail a review."""
    callers = defaultdict(list)
    for source, relation, target, line in edges:
        if relation == "calls":
            callers[target].append((source, line))
    queue = deque(sorted(targets))
    seen = set(queue)
    steps = {}
    while queue:
        target = queue.popleft()
        for source, line in callers[target]:
            if source not in seen:
                steps[source] = (target, line)
                seen.add(source)
                queue.append(source)
    return steps


def violations(index, facts, rules):
    if not rules:
        return
    names = {}
    for key in index["nodes"]:
        path, _, owner = key.rpartition(":")
        names[key] = facts[path]["name"] + "." + owner
    for rule in rules:
        for prefix in rule["targets"]:
            targets = {k for k, v in names.items() if v == prefix or v.startswith(prefix + ".")}
            steps = direct_paths(index["edges"], targets)
            for key, (_, line) in steps.items():
                if fnmatchcase(names[key], rule["source"]):
                    chain = [key]
                    while chain[-1] in steps:
                        chain.append(steps[chain[-1]][0])
                    yield key, line, rule["code"], rule["reason"] + " via " + " → ".join(chain)
