"""Find possible native calls without building or executing the checkout."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

DEVICE_SUFFIXES = (".cu", ".cuh", ".hip", ".hiph")
NATIVE_SUFFIXES = DEVICE_SUFFIXES + (".c", ".h", ".cc", ".cpp", ".cxx", ".hh", ".hpp", ".hxx")


@dataclass(frozen=True)
class Function:
    path: str
    line: int
    qualified: str

    @property
    def name(self):
        return self.qualified.split("::")[-1]

    def site(self, relation, lines):
        return {
            "name": self.name,
            "qualified": self.qualified,
            "path": self.path,
            "line": self.line,
            "relation": relation,
            "lines": sorted(lines),
        }


def native_name(node):
    if node is None:
        return ""
    if node.type in {"identifier", "field_identifier", "namespace_identifier", "type_identifier"}:
        return node.text.decode()
    if node.type == "qualified_identifier":
        name = native_name(node.child_by_field_name("name"))
        prefix = native_name(node.child_by_field_name("scope"))
        return f"{prefix}::{name}" if prefix and name else name
    if node.type == "field_expression":
        return native_name(node.child_by_field_name("field"))
    if node.type in {"template_function", "template_method", "template_type"}:
        return native_name(node.child_by_field_name("name"))
    return native_name(node.child_by_field_name("declarator"))


def function(path, node):
    decl = node.child_by_field_name("declarator")
    name = native_name(decl)
    if not name:
        return None
    parent = node.parent
    while parent:
        if parent.type in {"namespace_definition", "class_specifier", "struct_specifier"}:
            if owner := parent.child_by_field_name("name"):
                name = f"{owner.text.decode()}::{name}"
        parent = parent.parent
    return Function(path, decl.start_point.row + 1, name)


def call_target(call):
    target = native_name(call.child_by_field_name("function"))
    if target == "hipLaunchKernelGGL":
        args = call.child_by_field_name("arguments").named_children
        return native_name(args[0]) if args else "", "may launch"
    launch = any(c.type == "kernel_call_syntax" for c in call.named_children)
    return target, "may launch" if launch else "may call"


def enclosing_function(call, owners):
    parent = call.parent
    while parent and parent.type != "function_definition":
        parent = parent.parent
    return owners.get(parent)


def native_impact(root, paths, queries):
    """Parse C-family definitions once. Never pick an overload from spelling alone."""
    import tree_sitter_cuda
    from tree_sitter import Language, Parser, Query, QueryCursor

    language = Language(tree_sitter_cuda.language())
    parser = Parser(language)
    cursor = QueryCursor(Query(language, "(function_definition body: (_)) @def (call_expression) @call"))
    symbols, sites, partial = defaultdict(list), [], []
    for path in sorted(p for p in paths if p.endswith(NATIVE_SUFFIXES)):
        source = (root / path).read_bytes()
        tree = parser.parse(source)
        if tree.root_node.has_error:
            partial.append(path)
            # A standalone annotation macro can be mistaken for the kernel's name.
            # Keep line numbers and the partial-parse warning. Never expand macros.
            cleaned = re.sub(
                rb"(?m)^[ \t]*[A-Z_]\w*\([^\n()]*\)[ \t]*(?=\r?\n[ \t]*__global__\b)", b"", source
            )
            if cleaned != source:
                tree = parser.parse(cleaned)
        nodes = cursor.captures(tree.root_node)
        owners = {node: function(path, node) for node in nodes.get("def", [])}
        for owner in filter(None, owners.values()):
            symbols[owner.name].append(owner)
        for call in nodes.get("call", []):
            name, relation = call_target(call)
            if name and (owner := enclosing_function(call, owners)):
                sites.append((owner, name, relation, call.start_point.row + 1))
    sites.sort(key=lambda s: (s[0].path, s[3], s[1]))
    return {q: candidates(q, symbols, sites, partial) for q in queries}


def candidates(query, symbols, sites, partial):
    path, _, selector = query.partition(":")
    names = [s for group in symbols.values() for s in group if s.path == path]
    matches = [s for s in names if selector in (s.qualified, s.name, str(s.line))]
    if len(matches) != 1:
        raise ValueError(f"Expected one native definition for {query}, found {len(matches)}. Use FILE:LINE")
    target = matches[0]
    incoming, outgoing, ambiguous = defaultdict(set), defaultdict(set), []
    for caller, name, relation, line in sites:
        possible = [s for s in symbols.get(name.split("::")[-1], []) if name in (s.qualified, s.name)]
        if len(possible) == 1:
            if possible[0] == target:
                incoming[caller, relation].add(line)
            if caller == target:
                outgoing[possible[0], relation].add(line)
        elif len(possible) > 1 and (target in possible or caller == target):
            ambiguous.append({"path": caller.path, "line": line, "name": name})
    refs = [{"path": s.path, "line": line} for (s, _), lines in incoming.items() for line in sorted(lines)]
    return {
        "definition": f"{path}:{target.line}",
        "name": target.name,
        "qualified": target.qualified,
        "references": refs,
        "tests": sorted({r["path"] for r in refs if re.search(r"(^|/)(tests?/|test_)", r["path"])}),
        "callers": [s.site(k, lines) for (s, k), lines in incoming.items()],
        "callees": [s.site(k, lines) for (s, k), lines in outgoing.items()],
        "ambiguous": ambiguous,
        "parse_errors": partial,
        "evidence": "syntax",
    }
