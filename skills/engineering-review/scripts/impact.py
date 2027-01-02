"""Find review candidates in the same isolated source tree used for linting."""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
from collections import Counter
from pathlib import Path
from urllib.parse import unquote, urlsplit

from native import NATIVE_SUFFIXES, native_impact


def duplicates(root: Path):
    """Keep spans and similarity scores. The upstream JSON can contain whole functions."""
    subprocess.run(
        [
            "jscpd",
            "--min-lines",
            "6",
            "--min-tokens",
            "60",
            "--max-lines",
            "100000",
            "--max-size",
            "10mb",
            "--workers",
            "4",
            "--ignore-identifiers",
            "--max-gap-lines",
            "2",
            "--similarity=0.88",
            "--silent",
            "--reporters",
            "json",
            "--output",
            ".",
            ".",
        ],
        cwd=root,
        stdout=subprocess.DEVNULL,
        timeout=180,
        check=True,
    )
    raw = json.loads((root / "jscpd-report.json").read_bytes())
    pairs = []
    for pair in raw["duplicates"]:
        spans = [
            {key: pair[side][key] for key in ("name", "start", "end")}
            for side in ("firstFile", "secondFile")
        ]
        pairs.append(
            {
                "kind": pair["kind"],
                "lines": pair["lines"],
                "similarity": pair.get("similarity"),
                "spans": spans,
            }
        )
    pairs.sort(key=lambda p: (-p["lines"], p["spans"][0]["name"], p["spans"][0]["start"]))
    return {
        "files": raw["statistics"]["total"]["sources"],
        "counts": dict(Counter(x["kind"] for x in pairs)),
        "pairs": pairs,
    }


def definition(root, location, graph):
    path, _, selector = location.rpartition(":")
    file = (root / path).resolve()
    if not file.is_relative_to(root) or file.suffix != ".py" or not file.is_file():
        raise ValueError(f"Unknown source file: {location}")
    text = file.read_text(encoding="utf-8-sig")
    lines = text.splitlines()
    path = file.relative_to(root).as_posix()
    if selector.isdecimal():
        line = int(selector)
    else:
        matches = [
            start
            for start, _, name in graph.functions.get(path, ())
            if name == selector.split(".")[-1] and graph.scope(path, start) == selector
        ]
        if len(matches) != 1:
            raise ValueError(f"Expected one definition for {location}, found {len(matches)}. Use FILE:LINE")
        line = matches[0]
    match = (
        re.match(r"\s*(?:async\s+def|def|class)\s+(\w+)", lines[line - 1])
        if 0 < line <= len(lines)
        else None
    )
    if not match:
        raise ValueError(f"Expected the line of a function or class definition: {location}")
    return file, text, line - 1, match.start(1)


async def references(client, root, doc, position):
    """Ask the language server about local aliases that have a distinct symbol identity."""
    from lsprotocol import types as t

    refs = list(
        await client.text_document_references_async(
            t.ReferenceParams(t.ReferenceContext(False), doc, position)
        )
        or ()
    )
    aliases = []
    for ref in tuple(refs):
        file = Path(unquote(urlsplit(ref.uri).path))
        if not file.is_relative_to(root):
            continue
        end = ref.range.end
        line = file.read_text("utf-8-sig").splitlines()[end.line]
        tail = line.encode("utf-16-le")[2 * end.character :].decode("utf-16-le")
        alias = re.match(r"\s+as\s+(\w+)", tail)
        if not alias:
            continue
        local = t.TextDocumentIdentifier(ref.uri)
        pos = t.Position(end.line, end.character + alias.start(1))
        refs.extend(
            await client.text_document_references_async(
                t.ReferenceParams(t.ReferenceContext(False), local, pos)
            )
            or ()
        )
        aliases.extend(
            await client.text_document_prepare_call_hierarchy_async(
                t.CallHierarchyPrepareParams(local, pos)
            )
            or ()
        )
    return refs, aliases


async def symbol_impact(client, root, location, doc, position):
    from lsprotocol import types as t

    items = await client.text_document_prepare_call_hierarchy_async(
        t.CallHierarchyPrepareParams(doc, position)
    )
    if not items:
        raise ValueError(f"Cannot resolve definition: {location}")
    refs, aliases = await references(client, root, doc, position)
    callers = []
    for target in [items[0], *aliases]:
        callers.extend(
            await client.call_hierarchy_incoming_calls_async(t.CallHierarchyIncomingCallsParams(target))
            or ()
        )
    outgoing = await client.call_hierarchy_outgoing_calls_async(
        t.CallHierarchyOutgoingCallsParams(items[0])
    )

    def relative(uri):
        path = Path(unquote(urlsplit(uri).path))
        return path.relative_to(root).as_posix() if path.is_relative_to(root) else None

    sites = [{"path": p, "line": r.range.start.line + 1} for r in refs or () if (p := relative(r.uri))]
    tests = {r["path"] for r in sites if re.search(r"(?:^|/)(?:tests?/|test_|[^/]+_test\.py$)", r["path"])}
    return {
        "definition": location,
        "name": items[0].name,
        "references": sites,
        "tests": sorted(tests),
        "callers": [
            {
                "name": c.from_.name,
                "path": p,
                "line": c.from_.selection_range.start.line + 1,
                "lines": sorted(r.start.line + 1 for r in c.from_ranges),
            }
            for c in callers or ()
            if (p := relative(c.from_.uri))
        ],
        "callees": [
            {"name": c.to.name, "path": p, "line": c.to.selection_range.start.line + 1}
            for c in outgoing or ()
            if (p := relative(c.to.uri))
        ],
    }


async def impact(root: Path, queries, graph):
    native, python = [], []
    for query in queries:
        path = query.partition(":")[0]
        if path.endswith(NATIVE_SUFFIXES):
            if path not in graph.lines:
                raise ValueError(f"Unknown native source file: {path}")
            native.append(query)
        else:
            python.append(query)
    results = native_impact(root, graph.lines, native) if native else {}
    if python:
        items = await python_impact(root, python, graph)
        results.update(zip(python, items, strict=True))
    return [results[q] for q in queries]


async def python_impact(root: Path, queries, graph):
    """Use a single workspace session. Open-file mode misses references in other files."""
    from lsprotocol import types as t
    from pygls.lsp.client import BaseLanguageClient

    client = BaseLanguageClient("engineering-review", "1")
    for event in (
        "window/logMessage",
        "textDocument/publishDiagnostics",
        "pyright/beginProgress",
        "pyright/reportProgress",
        "pyright/endProgress",
    ):
        client.feature(event)(lambda event: None)
    await client.start_io("basedpyright-langserver", "--stdio", cwd=root)
    try:
        async with asyncio.timeout(150):
            await client.initialize_async(
                t.InitializeParams(
                    t.ClientCapabilities(),
                    root_uri=root.as_uri(),
                    process_id=os.getpid(),
                    workspace_folders=[t.WorkspaceFolder(root.as_uri(), root.name)],
                )
            )
            client.initialized(t.InitializedParams())
            analysis = {"diagnosticMode": "workspace", "typeCheckingMode": "off", "autoSearchPaths": True}
            client.workspace_did_change_configuration(
                t.DidChangeConfigurationParams({"basedpyright": {"analysis": analysis}})
            )
            # Closing a caller between queries can remove its references from basedpyright.
            # Open each document once for the lifetime of this short-lived session.
            documents, targets = {}, []
            for query in queries:
                path, text, line, column = definition(root, query, graph)
                documents[path.as_uri()] = text
                location = f"{path.relative_to(root).as_posix()}:{line + 1}"
                targets.append(
                    (location, t.TextDocumentIdentifier(path.as_uri()), t.Position(line, column))
                )
            for uri, text in sorted(documents.items()):
                client.text_document_did_open(
                    t.DidOpenTextDocumentParams(t.TextDocumentItem(uri, "python", 1, text))
                )
            results = [await symbol_impact(client, root, *target) for target in targets]
            annotate(results, graph)
            return results
    finally:
        async with asyncio.timeout(10):
            await client.shutdown_async(None)
            client.exit(None)
            await client.stop()


def annotate(results, graph):
    for item in results:
        path, _, number = item["definition"].rpartition(":")
        name = item["qualified"] = graph.scope(path, int(number))
        for site in item["callers"] + item["callees"]:
            site["qualified"] = graph.scope(site["path"], site["line"]) or site["name"]
        item["bindings"] = [b for b in graph.operators.get(path, ()) if name in {b["source"], b["target"]}]
