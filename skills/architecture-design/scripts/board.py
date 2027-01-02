"""Project a reviewed model or engineering-review evidence onto an editable draw.io page."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import sys
import tempfile
import xml.etree.ElementTree as ET
import zlib
from collections import Counter
from fnmatch import fnmatchcase
from pathlib import Path

PAGE = "architecture-design"
C4_KINDS = {
    "Person": "Person",
    "Person_Ext": "External person",
    "System": "Software system",
    "System_Ext": "External software system",
    "Container": "Container",
    "ContainerDb": "Data store",
    "ContainerQueue": "Queue or topic",
    "Component": "Component",
}
BOX = (
    "rounded=1;whiteSpace=wrap;html=0;fillColor=#e0f2fe;strokeColor=#0369a1;fontColor=#0c4a6e;fontSize=13;"
)
LINE = (
    "edgeStyle=orthogonalEdgeStyle;rounded=1;html=0;endArrow=block;strokeColor=#64748b;"
    "exitX=1;entryX=0;labelBackgroundColor=#ffffff;fontColor=#1e293b;fontSize=12;"
)
HEADER = (
    "rounded=1;html=0;align=left;fontSize=16;fontStyle=1;whiteSpace=wrap;spacingLeft=18;"
    "fillColor=#0f3445;strokeColor=none;fontColor=#ffffff;"
)


def calls(report):
    """Use lexical owners to distinguish methods. Lines are navigation hints, not identifiers."""
    nodes, edges = {}, set()

    def symbol(path, name):
        key = f"{path}:{name}"
        nodes[key] = f"{name}\n{path}"
        return key

    for item in report["impact"]:
        path = item["definition"].rsplit(":", 1)[0]
        here = symbol(path, item["qualified"])
        for site in item["callers"]:
            edges.add((symbol(site["path"], site["qualified"]), site.get("relation", "calls"), here))
        for site in item["callees"]:
            edges.add((here, site.get("relation", "calls"), symbol(site["path"], site["qualified"])))
        for link in item.get("bindings", []):
            edges.add((symbol(path, link["source"]), link["relation"], symbol(path, link["target"])))
    return nodes, edges


def node_label(node):
    if isinstance(node, str):
        return node
    kind = C4_KINDS[node["kind"]]
    if node["kind"].startswith(("Component", "Container")):
        if not node["technology"].strip():
            raise ValueError("Identify the technology for each container and component")
        kind += " · " + node["technology"]
    if not node["name"].strip() or not node["description"].strip():
        raise ValueError("Describe the name and responsibility of each C4 element")
    return f"{node['name']} [{kind}]\n{node['description']}"


def evidence(data):
    if "hashes" in data:
        types = set(map(tuple, data["typing"]))
        nodes = {p: p for p in data["hashes"] if p.endswith(".py")}
        edges = {(a, "imports types" if (a, b) in types else "imports", b) for a, b in data["edges"]}
        return "Python imports", nodes, edges
    if "impact" in data and "trace" in data:
        raise ValueError("Use separate reports for static calls and observed behavior")
    if "impact" in data:
        return "Static calls and bindings", *calls(data)
    if "trace" in data:
        trace = data["trace"]
        nodes = {f["function"]: f["function"] for f in trace["functions"]}
        edges = {(e["caller"], f"observed ×{e['calls']}", e["callee"]) for e in trace["edges"]}
        for kernel in trace.get("kernels", []):
            stream = f"device {kernel['device']} stream {kernel['stream']}"
            key = f"kernel:{kernel['name']}"
            nodes[stream], nodes[key] = stream, kernel["name"]
            edges.add((stream, f"ran ×{kernel['calls']}", key))
        return "Observed calls in one recording", nodes, edges
    if not isinstance(data.get("nodes"), dict) or not isinstance(data.get("edges"), list):
        raise ValueError("Use a model, a review snapshot, or a JSON report with --impact or --trace")
    if any(not isinstance(e, list) or len(e) != 3 for e in data["edges"]):
        raise ValueError("Expected [source, verb, target] for each model relationship")
    return (
        data["title"],
        {k: node_label(v) for k, v in data["nodes"].items()},
        set(map(tuple, data["edges"])),
    )


def system_context(data, focus):
    """Re-scope landscape peers relative to a single system. Keep only its real interactions."""
    model = data["nodes"]
    if model[focus]["kind"] not in ("System", "System_Ext"):
        raise ValueError("Select a software system for a context view")
    edges = [e for e in data["edges"] if focus in (e[0], e[2]) and e[0] != e[2]]
    nodes = {focus: {**model[focus], "kind": "System"}}
    for key in sorted({k for a, _, b in edges for k in (a, b)} - {focus}):
        peer = model[key]
        if peer["kind"] in ("Person", "Person_Ext"):
            nodes[key] = peer
        elif peer["kind"] in ("System", "System_Ext"):
            nodes[key] = {**peer, "kind": "System_Ext"}
        else:
            raise ValueError("Keep implementation details in the container or component view")
    return {"title": f"System context · {model[focus]['name']}", "nodes": nodes, "edges": edges}


def indexed_view(data, changes):
    """Keep call sites in the review. Moving a definition does not rename the board object."""
    index = data["call_graph"]
    if changes:
        edges = {
            (a, f"{status} {verb}", b)
            for status in ("added", "removed")
            for a, verb, b in index["changes"][status]
        }
        keys = {k for a, _, b in edges for k in (a, b)}
        title = "Changed Python relationships"
    else:
        edges = {(a, verb, b) for a, verb, b, _ in index["edges"]}
        keys = index["nodes"]
        title = "Static Python calls and candidate bindings"
    labels = {k: f"{k.rpartition(':')[2]}\n{k.rpartition(':')[0]}" for k in keys}
    return {"title": title, "nodes": labels, "edges": [list(e) for e in sorted(edges)]}


def neighborhood(keys, edges, focus, depth):
    if focus not in keys:
        raise ValueError(f"Unknown focus in this view: {focus}")
    found = {focus}
    for _ in range(depth):
        peers = {
            k for a, _, b in edges if a in keys and b in keys and (a in found or b in found) for k in (a, b)
        }
        if peers <= found:
            break
        found.update(peers)
    return found


def view(data, include, around, depth=1):
    title, nodes, edges = evidence(data)
    for s in (title, *nodes, *nodes.values()):
        if not isinstance(s, str) or not s.strip():
            raise ValueError("Expected nonempty text for titles, keys and labels")
    for a, verb, b in edges:
        if a not in nodes or b not in nodes or not isinstance(verb, str) or not verb.strip():
            raise ValueError(f"Invalid relationship {a!r} -> {b!r}")
    keys = {k for k in nodes if not include or any(fnmatchcase(k, p) for p in include)}
    if around:
        keys = neighborhood(keys, edges, around, depth)
        title += f" around {around}"
    if not keys:
        raise ValueError("Empty view. Check the evidence and filters before removing a board")
    return (
        title,
        {k: nodes[k] for k in sorted(keys)},
        sorted((a, verb, b) for a, verb, b in edges if a in keys and b in keys),
    )


def identity(*parts):
    return "cs-" + hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:20]


def affected(data, report):
    """Identify design decisions to revisit without inferring a boundary change from an edit."""
    changed = set(report["changed"])
    changes = report.get("call_graph", {}).get("changes", {})
    linked = {
        endpoint.rpartition(":")[0]
        for group in changes.values()
        for a, _, b in group
        for endpoint in (a, b)
    }
    changed.update(linked)
    unmatched = changed.copy()
    hits = {}
    for key, patterns in data.get("watch", {}).items():
        if key not in data["nodes"] or not isinstance(patterns, list) or not patterns:
            raise ValueError(f"Expected a model ID and path globs for {key}")
        paths = sorted(p for p in changed if any(fnmatchcase(p, g) for g in patterns))
        if paths:
            hits[key] = paths
            unmatched.difference_update(paths)
    neighbors = sorted([a, verb, b] for a, verb, b in data["edges"] if a in hits or b in hits)
    result = {"review": hits, "relationships": neighbors, "unmapped": sorted(unmatched)}
    if changes:
        result["linked_only"] = sorted(linked.difference(report["changed"]))
    return result


def mermaid(title, nodes, edges):
    def escape(text):
        return re.sub(r"[^\w ./:-]", lambda m: f"#{ord(m[0])};", text.replace("\n", " · "))

    yield "---"
    yield "title: " + json.dumps(title, ensure_ascii=False)
    yield "---"
    yield "flowchart LR"
    for key, label in nodes.items():
        yield f'    {identity(key)}["{escape(label)}"]'
    for a, verb, b in edges:
        yield f'    {identity(a)} -->|"{escape(verb)}"| {identity(b)}'


def plantuml(data, title, nodes, edges):
    """Project explicitly typed design elements through PlantUML's bundled C4 standard library."""
    model = data.get("nodes", {})
    if any(not isinstance(model.get(k), dict) or not re.fullmatch(r"[A-Za-z_]\w*", k) for k in nodes):
        raise ValueError("C4-PlantUML needs a typed design model with identifier keys")
    if any(
        re.search(r'[\x00-\x1f"\\!@$%<>\[\]]', s)
        for s in (
            title,
            data.get("boundary", ""),
            *(v for k in nodes for v in model[k].values()),
            *(label for _, label, _ in edges),
        )
    ):
        raise ValueError("Use plain single-line text without markup in C4-PlantUML")
    kinds = {model[k]["kind"] for k in nodes}
    level, boundary, inner = "Context", "Enterprise", {"Person", "System"}
    if "Component" in kinds:
        level, boundary, inner = "Component", "Container", {"Component"}
    elif any(kind.startswith("Container") for kind in kinds):
        level, boundary, inner = "Container", "System", {"Container", "ContainerQueue", "ContainerDb"}
    lines = ["@startuml", f"!include <C4/C4_{level}>", "LAYOUT_LEFT_RIGHT()", f"title {title}"]
    inside = []
    for k in nodes:
        node = model[k]
        kind = node["kind"]
        args = [node["name"]]
        if kind.startswith(("Component", "Container")):
            args.append(node["technology"])
        args.append(node["description"])
        call = f"{kind}(n_{k}, " + ", ".join(f'"{v}"' for v in args) + ")"
        if data.get("boundary") and kind in inner:
            inside.append("  " + call)
        else:
            lines.append(call)
    if inside:
        lines.extend([f'{boundary}_Boundary(scope, "{data["boundary"]}") {{', *inside, "}"])
    lines.extend(f'Rel(n_{a}, n_{b}, "{verb}")' for a, verb, b in edges)
    return [*lines, "SHOW_LEGEND()", "@enduml"]


def columns(nodes, edges):
    """Align shared targets, placing their direct callers one column to the left where possible."""
    outgoing = {k: set() for k in nodes}
    inbound = dict.fromkeys(nodes, 0)
    for a, _, b in edges:
        outgoing[a].add(b)
        inbound[b] += 1
    layers = []
    remaining = set(nodes)
    while remaining:
        ready = [k for k in remaining if not outgoing[k] & remaining] or [min(remaining)]
        layers.append(sorted(ready, key=lambda k: (-len(outgoing[k]), inbound[k], k)))
        remaining.difference_update(ready)
    for column, layer in enumerate(reversed(layers)):
        for key in layer:
            yield key, column


def diagram(content):
    if content is None:
        doc = ET.Element("mxfile")
        page = ET.SubElement(doc, "diagram", id=PAGE, name="Architecture")
        root = ET.SubElement(ET.SubElement(page, "mxGraphModel", page="0"), "root")
        ET.SubElement(root, "mxCell", id="0")
        ET.SubElement(root, "mxCell", id="1", parent="0")
        return doc, root
    doc = ET.fromstring(content, parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True)))
    roots = doc.findall(f"./diagram[@id='{PAGE}']/mxGraphModel/root")
    if doc.tag != "mxfile" or len(roots) != 1 or roots[0].find("./mxCell[@id='1']") is None:
        raise ValueError("Expected the original uncompressed architecture-design page. Save as XML")
    return doc, roots[0]


def boxes(root):
    for g in root.iter("mxGeometry"):
        if g.get("relative") != "1":
            yield tuple(float(g.get(k, "0")) for k in ("x", "y", "width", "height"))


def add_box(occupied, obj, column, header=False):
    x, y = (40, 24) if header else (40 + column * 440, 120)
    w, h = (1140, 64) if header else (260, 96)
    for v, b in sorted((v, b) for u, v, a, b in occupied if x < u + a and u < x + w):
        if y < v + b and v < y + h:
            y = v + b + 64
    occupied.append((x, y, w, h))
    cell = ET.SubElement(obj, "mxCell", vertex="1", parent="1", style=HEADER if header else BOX)
    ET.SubElement(cell, "mxGeometry", x=str(x), y=str(y), width=str(w), height=str(h), **{"as": "geometry"})


def connectors(edges):
    """Give new arrows separate attachment points. Existing routing belongs to the editor."""
    exits = Counter(a for a, _, _ in edges)
    entries = Counter(b for _, _, b in edges)
    sent, received = Counter(), Counter()
    for a, verb, b in edges:
        sent[a] += 1
        received[b] += 1
        start, end = sent[a] / (exits[a] + 1), received[b] / (entries[b] + 1)
        style = f"{LINE}exitY={start:.3f};entryY={end:.3f};"
        yield identity(a, verb, b), (verb, (identity(a), identity(b), style))


def update(root, title, nodes, edges):
    """Touch managed objects only. Draw.io owns positions, styles, routing and human annotations."""
    items = managed_items(root)
    wanted = {"cs-heading": (title, None)}
    layout = dict(columns(nodes, edges))
    for k, col in layout.items():
        wanted[identity(k)] = (nodes[k], col)
    order = {k: i for i, k in enumerate(layout)}
    wanted.update(connectors(sorted(edges, key=lambda e: (order[e[0]], order[e[2]]))))
    stale = items.keys() - wanted.keys()
    check_removals(root, stale)
    for key in stale:
        root.remove(items[key])
    occupied = list(boxes(root))
    changed = 0
    for key, (label, placement) in wanted.items():
        if key in items:
            changed += refresh(items[key], label, placement)
            continue
        obj = ET.Element("object", id=key, label=label, sourceLabel=label)
        if isinstance(placement, tuple):
            a, b, style = placement
            cell = ET.SubElement(obj, "mxCell", edge="1", source=a, target=b, parent="1", style=style)
            ET.SubElement(cell, "mxGeometry", relative="1", **{"as": "geometry"})
        else:
            add_box(occupied, obj, placement, header=placement is None)
        root.append(obj)
    return {"added": len(wanted.keys() - items.keys()), "removed": len(stale), "updated": changed}


def managed_items(root):
    items = {}
    for e in root:
        key = e.get("id", "")
        if key.startswith("cs-"):
            if "sourceLabel" not in e.attrib or key in items:
                raise ValueError("Conflicting managed ID. Keep the cs- prefix reserved")
            items[key] = e
    return items


def check_removals(root, stale):
    for e in root:
        if e.get("id") in stale:
            if e.get("label") != e.get("sourceLabel"):
                raise ValueError(f"Move the custom label to a note before removal: {e.get('label')}")
        elif any(c.get(attr) in stale for c in e.iter("mxCell") for attr in ("parent", "source", "target")):
            raise ValueError(
                "A retained annotation or connector references a removed item. Reattach it first"
            )


def refresh(obj, label, placement):
    cell = obj.find("mxCell")
    if cell is None or (
        isinstance(placement, tuple) and (cell.get("source"), cell.get("target")) != placement[:2]
    ):
        raise ValueError(f"Edited connector or damaged shape: {obj.get('label')}")
    if obj.get("sourceLabel") == label:
        return 0
    if obj.get("label") not in (obj.get("sourceLabel"), label):
        raise ValueError(f"Label changed in both the model and the board: {obj.get('label')}")
    obj.set("sourceLabel", label)
    obj.set("label", label)
    return 1


def sync(path, selected, check):
    if path.suffix != ".drawio" or path.is_symlink():
        raise ValueError("Choose a regular .drawio file")
    previous = path.read_bytes() if path.exists() else None
    doc, root = diagram(previous)
    delta = update(root, *selected)
    print(json.dumps(delta))
    if not any(delta.values()):
        return 0
    if check:
        return 1
    ET.indent(doc)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        ET.ElementTree(doc).write(tmp, encoding="utf-8", xml_declaration=True)
        ET.parse(tmp)
        if previous != (path.read_bytes() if path.exists() else None):
            raise ValueError("Board changed during sync. Re-read it before retrying")
        if previous is not None:
            tmp.chmod(path.stat().st_mode)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return 0


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path, help="Model or engineering-review JSON")
    output = parser.add_mutually_exclusive_group(required=True)
    output.add_argument("board", type=Path, nargs="?", help="Editable, uncompressed .drawio file")
    parser.add_argument("--include", action="append", help="Keep matching IDs (repeatable shell glob)")
    projection = parser.add_mutually_exclusive_group()
    projection.add_argument(
        "--calls", action="store_true", help="Use the Python index in a snapshot or report"
    )
    projection.add_argument(
        "--changes", action="store_true", help="Show added and removed call relationships"
    )
    focus = parser.add_mutually_exclusive_group()
    parser.add_argument("--depth", type=int, help="Hops from --around, default one")
    focus.add_argument("--around", help="Include one ID and its immediate neighbors")
    focus.add_argument("--context", help="Project one system and its direct interactions from a landscape")
    parser.add_argument("--check", action="store_true", help="Report drift without writing")
    output.add_argument("--mermaid", action="store_true", help="Print Mermaid instead of editing a board")
    output.add_argument("--plantuml", action="store_true", help="Print C4-PlantUML for a typed model")
    output.add_argument("--affected-by", type=Path, help="Match model watches to a review JSON change set")
    args = parser.parse_args()
    if args.check and not args.board:
        parser.error("--check needs a .drawio board")
    if args.depth is not None and (not args.around or args.depth < 1):
        parser.error("--depth needs --around and a positive integer")
    if (args.calls or args.changes) and (args.context or args.affected_by or args.plantuml):
        parser.error("Call projections require a code view")
    if args.affected_by and (args.include or args.around or args.context):
        parser.error("Check watches across the complete model without view filters")
    if args.context and args.include:
        parser.error("A system context includes all direct interactions. Use --around for a filtered view")
    return args


def load(path):
    with gzip.open(path) if path.suffix == ".gz" else path.open("rb") as stream:
        return json.load(stream)


def main():
    args = arguments()
    try:
        data = load(args.evidence)
        if args.calls or args.changes:
            data = indexed_view(data, args.changes)
        elif args.context:
            data = system_context(data, args.context)
        selected = view(data, args.include, args.around, args.depth or 1)
        if args.affected_by:
            print(json.dumps(affected(data, load(args.affected_by)), sort_keys=True))
            return 0
        if args.mermaid:
            print(*mermaid(*selected), sep="\n")
            return 0
        if args.plantuml:
            print(*plantuml(data, *selected), sep="\n")
            return 0
        return sync(args.board, selected, args.check)
    except (
        OSError,
        EOFError,
        zlib.error,
        ET.ParseError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        IndexError,
    ) as error:
        print(f"Board incomplete: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
