"""Exercise editable diagrams through the same CLI a skill user runs."""

import gzip
import json
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills/architecture-design"
BOARD = SKILL / "scripts/board.py"


class BoardTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.model = self.root / "source.json"
        self.board = self.root / "map.drawio"
        self.data = {
            "title": "Checkout containers",
            "nodes": {"api": "Orders", "db": "Storage"},
            "edges": [["api", "writes", "db"]],
        }

    def run_board(self, *args, expected=0):
        self.model.write_text(json.dumps(self.data))
        result = subprocess.run(
            [sys.executable, "-B", BOARD, self.model, *args],
            cwd=self.root,
            text=True,
            capture_output=True,
        )
        self.assertEqual(result.returncode, expected, result.stderr + result.stdout)
        if expected == 2:
            self.assertIn("Board incomplete", result.stderr)
        return result.stdout

    def test_index_neighborhood_and_changed_bindings_preserve_stable_ids(self):
        self.data = {
            "hashes": {"a.py": "123"},
            "typing": [],
            "edges": [],
            "call_graph": {
                "nodes": {"a.py:start": 2, "b.py:load": 3, "b.py:run": 7},
                "edges": [
                    ["a.py:start", "calls", "b.py:load", 2],
                    ["b.py:load", "may call", "b.py:run", 4],
                ],
            },
        }
        args = ["--calls", "--around", "a.py:start"]
        self.assertNotIn('["run ', self.run_board(*args, "--mermaid"))
        text = self.run_board(*args, "--depth", "2", "--mermaid")
        self.assertIn('["run ', text)
        self.assertIn("may call", text)
        self.run_board(self.board, *args)
        self.data["call_graph"]["edges"][0][-1] = 500
        self.run_board(self.board, *args, "--check")
        self.data["call_graph"]["changes"] = {
            "removed": [["old.py:go", "calls", "b.py:load"]],
            "added": [["a.py:start", "calls", "b.py:load"]],
        }
        diff = self.run_board("--changes", "--mermaid")
        self.assertIn("removed calls", diff)
        self.assertIn("added calls", diff)
        self.assertNotIn('["run ', diff)
        self.run_board("--calls", "--around", "missing", "--mermaid", expected=2)

    def test_calls_reach_a_watched_owner_without_edits_to_its_file(self):
        self.data["watch"] = {"api": ["api/*.py"], "db": ["sql/*.py"]}
        report = {
            "changed": ["wiring.py"],
            "call_graph": {
                "changes": {"added": [["api/view.py:show", "calls", "sql/store.py:fetch"]], "removed": []}
            },
        }
        path = self.root / "review.json.gz"
        path.write_bytes(gzip.compress(json.dumps(report).encode()))
        result = json.loads(self.run_board("--affected-by", path))
        self.assertEqual(result["linked_only"], ["api/view.py", "sql/store.py"])
        self.assertEqual(result["review"], {"api": ["api/view.py"], "db": ["sql/store.py"]})
        self.assertEqual(result["unmapped"], ["wiring.py"])

    def test_incremental_preserves_user_work_and_noop_does_not_write(self):
        self.run_board(self.board, "--check", expected=1)
        self.assertFalse(self.board.exists())
        self.run_board(self.board)
        doc = ET.parse(self.board)
        root = doc.find(".//root")
        api = root.find("./object[@label='Orders']")
        api.set("label", "Keep this name")
        api.find("mxCell").set("style", "fillColor=#ff0000")
        api.find(".//mxGeometry").set("x", "765")
        ET.SubElement(root, "mxCell", id="sticky", value="Open question", parent="1", vertex="1")
        ET.SubElement(doc.getroot(), "diagram", id="notes").text = "Unrelated page"
        doc.write(self.board)
        before = self.board.read_bytes()
        self.data["nodes"]["db"] = "SQL store"
        self.data["nodes"]["worker"] = "Worker"
        self.data["edges"] = [["worker", "drains", "db"]]
        self.run_board(self.board, "--check", expected=1)
        self.assertEqual(before, self.board.read_bytes())
        delta = json.loads(self.run_board(self.board))
        self.assertEqual(delta, {"added": 2, "removed": 1, "updated": 1})
        new = ET.parse(self.board)
        kept = new.find(".//object[@label='Keep this name']")
        self.assertEqual(kept.get("id"), api.get("id"))
        self.assertEqual(kept.find("mxCell").get("style"), "fillColor=#ff0000")
        self.assertEqual(kept.find(".//mxGeometry").get("x"), "765")
        self.assertIsNotNone(new.find(".//object[@label='SQL store']"))
        self.assertEqual(new.find(".//mxCell[@id='sticky']").get("value"), "Open question")
        self.assertEqual(new.find(".//diagram[@id='notes']").text, "Unrelated page")
        unchanged = self.board.stat().st_mtime_ns
        self.run_board(self.board)
        self.assertEqual(unchanged, self.board.stat().st_mtime_ns)

    def test_example_is_current_and_its_arrows_are_individually_editable(self):
        self.data = json.loads((SKILL / "references/checkout.json").read_bytes())
        example = SKILL.parents[1] / "examples/checkout.drawio"
        self.run_board(example, "--check")
        edges = ET.parse(example).findall(".//mxCell[@edge='1']")
        self.assertEqual(len(edges), len(self.data["edges"]))
        self.assertEqual(len({e.get("source") for e in edges}), 3)
        self.assertEqual(len({e.get("target") for e in edges}), 3)

    def test_disagreeing_human_and_model_renames_require_resolution(self):
        self.run_board(self.board)
        doc = ET.parse(self.board)
        doc.find(".//object[@label='Storage']").set("label", "New display name")
        doc.write(self.board)
        before = self.board.read_bytes()
        self.data["nodes"]["db"] = "Replaced store"
        self.run_board(self.board, expected=2)
        self.assertEqual(before, self.board.read_bytes())

    def test_manual_connector_prevents_removing_its_target(self):
        self.run_board(self.board)
        doc = ET.parse(self.board)
        target = doc.find(".//object[@label='Storage']").get("id")
        ET.SubElement(doc.find(".//root"), "mxCell", edge="1", target=target, id="note", parent="1")
        doc.write(self.board)
        before = self.board.read_bytes()
        del self.data["nodes"]["db"]
        self.data["edges"] = []
        self.run_board(self.board, expected=2)
        self.assertEqual(before, self.board.read_bytes())

    def test_snapshot_preserves_type_only_imports_and_filters_out_other_modules(self):
        self.data = {
            "hashes": {"a.py": "a", "b.py": "b", "c.py": "c", "d.py": "d"},
            "edges": [["a.py", "b.py"], ["b.py", "c.py"], ["c.py", "d.py"]],
            "typing": [["a.py", "b.py"]],
        }
        self.run_board(self.board, "--around", "b.py")
        doc = ET.parse(self.board)
        labels = {o.get("label") for o in doc.findall(".//object")}
        self.assertTrue({"a.py", "b.py", "c.py", "imports types", "imports"} <= labels)
        self.assertNotIn("d.py", labels)
        self.run_board(self.board, "--include", "missing/*", expected=2)

    def test_static_calls_merge_both_directions_and_keep_method_identity(self):
        self.data = {
            "impact": [
                {
                    "definition": "a.py:4",
                    "qualified": "A.run",
                    "callers": [],
                    "callees": [{"path": "a.py", "qualified": "B.run"}],
                },
                {
                    "definition": "a.py:11",
                    "qualified": "B.run",
                    "callers": [{"path": "a.py", "qualified": "A.run"}],
                    "callees": [],
                },
            ]
        }
        self.run_board(self.board)
        (edge,) = ET.parse(self.board).findall(".//mxCell[@edge='1']")
        self.assertNotEqual(edge.get("source"), edge.get("target"))
        self.data["impact"][0]["definition"] = "a.py:7"
        self.data["impact"].reverse()
        self.run_board(self.board, "--check")
        self.assertEqual(self.run_board("--mermaid").count("-->"), 1)

    def test_indirect_dispatch_and_device_execution_keep_their_evidence(self):
        self.data = {
            "impact": [
                {
                    "definition": "op.py:1",
                    "qualified": "run",
                    "callers": [],
                    "callees": [],
                    "bindings": [
                        {"source": "run", "target": "grad", "relation": "registers backward", "line": 5}
                    ],
                },
                {
                    "definition": "sum.cu:1",
                    "qualified": "step",
                    "callers": [],
                    "callees": [{"path": "sum.cuh", "qualified": "reduce", "relation": "may launch"}],
                },
            ]
        }
        diagram = self.run_board("--mermaid")
        self.assertIn("registers backward", diagram)
        self.assertIn("may launch", diagram)
        self.assertNotIn("|calls|", diagram)
        self.data = {
            "trace": {
                "functions": [],
                "edges": [],
                "kernels": [
                    {"device": 1, "stream": 2, "name": "reduce", "calls": 4},
                ],
            }
        }
        diagram = self.run_board("--mermaid")
        self.assertIn("device 1", diagram)
        self.assertIn("stream 2", diagram)
        self.assertIn("reduce", diagram)

    def test_watched_model_reports_unmapped_changes(self):
        self.data["watch"] = {"api": ["web/*.ts", "service/*.go"], "db": ["db/*.sql"]}
        changes = self.root / "revision.json"
        changes.write_text(json.dumps({"changed": ["web/api.ts", "worker.rs"]}))
        output = self.run_board("--affected-by", changes)
        self.assertEqual(
            json.loads(output),
            {
                "review": {"api": ["web/api.ts"]},
                "unmapped": ["worker.rs"],
                "relationships": [["api", "writes", "db"]],
            },
        )
        self.assertFalse(self.board.exists())

    def test_landscape_zooms_in_and_a_shared_contract_reaches_both_owners(self):
        self.data = json.loads((SKILL / "references/landscape.json").read_bytes())
        self.run_board(SKILL.parents[1] / "examples/landscape.drawio", "--check")
        context = self.run_board("--around", "checkout", "--plantuml")
        self.assertIn("System(n_tracking,", context)
        self.assertIn("Person_Ext(n_buyer,", context)
        self.assertNotIn("n_carrier", context)
        self.assertNotIn("n_support", context)
        changes = self.root / "revision.json"
        changes.write_text(json.dumps({"changed": ["contracts/order-v2.ts"]}))
        result = json.loads(self.run_board("--affected-by", changes))
        self.assertEqual(set(result["review"]), {"checkout", "tracking"})
        self.assertIn(["tracking", "Requests parcel status", "carrier"], result["relationships"])

    def test_c4_examples_are_reproducible_with_local_includes_only(self):
        for name, level in (("checkout", "Container"), ("landscape", "Context")):
            self.data = json.loads((SKILL / f"references/{name}.json").read_bytes())
            puml = self.run_board("--plantuml")
            self.assertIn(f"!include <C4/C4_{level}>", puml)
            self.assertEqual(puml.count("Rel("), len(self.data["edges"]))
            self.assertEqual(puml, (SKILL.parents[1] / f"examples/{name}.puml").read_text())
        self.data["nodes"]["buyer"]["name"] = "Buyer\n!include https://example.invalid"
        self.run_board("--plantuml", expected=2)

    def test_system_context_excludes_peer_traffic_and_keeps_both_directions(self):
        self.data = json.loads((SKILL / "references/landscape.json").read_bytes())
        self.data["edges"].append(["support", "Calls carrier", "carrier"])
        context = self.run_board("--context", "tracking", "--plantuml")
        self.assertIn("System(n_tracking,", context)
        self.assertIn("System_Ext(n_checkout,", context)
        self.assertIn("Rel(n_support, n_tracking,", context)
        self.assertIn("Rel(n_tracking, n_carrier,", context)
        self.assertNotIn("Rel(n_support, n_carrier,", context)
        self.assertNotIn("Enterprise_Boundary", context)
        self.assertNotIn("n_buyer", context)
        self.run_board("--context", "buyer", "--mermaid", expected=2)
        self.data["nodes"]["carrier"]["kind"] = "Component"
        self.run_board("--context", "tracking", self.board, expected=2)
        self.assertFalse(self.board.exists())

    def test_components_require_explicit_technology_and_a_real_model(self):
        self.run_board("--plantuml", expected=2)
        self.data["nodes"] = {
            "api": {"kind": "Component", "name": "Writer", "description": "Commits orders"},
            "db": {
                "kind": "ContainerDb",
                "name": "Orders",
                "description": "Stores IDs",
                "technology": "SQL",
            },
        }
        self.run_board("--plantuml", expected=2)
        self.data["nodes"]["api"]["technology"] = "Go"
        self.assertIn("!include <C4/C4_Component>", self.run_board("--plantuml"))

    def test_bad_inputs_do_not_clobber_anything(self):
        self.board.write_bytes(b"<mxfile/>")
        self.run_board(self.board, expected=2)
        self.assertEqual(self.board.read_bytes(), b"<mxfile/>")
        for invalid in [["wrong"], ["api", "writes", "unknown"], "not an edge"]:
            self.data["edges"] = [invalid]
            self.run_board("--mermaid", expected=2)
        self.data = {"trace": {}, "impact": []}
        self.run_board("--mermaid", expected=2)

    def test_runtime_evidence_and_special_labels(self):
        self.data = {
            "trace": {
                "functions": [{"function": "a.py:1 send"}, {"function": "b.py:2 read"}],
                "edges": [{"caller": "a.py:1 send", "callee": "b.py:2 read", "calls": 3}],
            }
        }
        self.run_board(self.board)
        self.assertIsNotNone(ET.parse(self.board).find(".//object[@label='observed ×3']"))
        self.data = {"title": "Example", "nodes": {"a": 'A"]\nclick a "unsafe"'}, "edges": []}
        output = self.run_board("--mermaid")
        self.assertNotIn("\nclick", output)
        self.assertNotIn('"unsafe"', output)
