"""Run the installed entry point against disposable repositories containing synthetic projects."""

import gzip
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILLS = Path(__file__).resolve().parents[1] / "skills"
TOOL = SKILLS / "engineering-review/scripts/review.py"


def decisions(count):
    return "def decide(x):\n" + "".join(f"    if x == {n}:\n        return {n}\n" for n in range(count))


class ReviewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
        self.git("init", "-q")
        self.policy = Path(__file__).with_name("store.toml")
        self.write("a.py", decisions(4))
        self.write("obsolete.py", "value = 2\n")
        self.commit()

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, env=self.env)

    def commit(self):
        self.git("add", ".")
        self.git(
            "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid", "commit", "-qm", "test"
        )

    def write(self, path, content):
        dest = self.root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
        return dest

    def review(self, *args, expected=0):
        result = subprocess.run(
            [sys.executable, "-B", str(TOOL), "--json", *args],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, expected, result.stderr + result.stdout[:650])
        if expected == 2:
            self.assertTrue(result.stderr)
            return None
        return json.loads(result.stdout)

    def test_clean_tree_and_explicit_base(self):
        self.assertEqual(self.review()["changed"], [])
        self.write("next.py", "val = 4\n")
        self.commit()
        self.assertEqual(self.review("--base", "HEAD~1")["changed"], ["next.py"])

    def test_call_index_relinks_unedited_callers_and_ignores_line_moves(self):
        self.write("src/pkg/a.py", "def send(): pass\ndef wait(): pass\n")
        self.write("src/pkg/__init__.py", "from .a import send as action\n__all__ = ['action']\n")
        self.write("src/use.py", "from pkg import action as go\ndef run(): go(); go()\n")
        self.commit()
        before = self.review("--calls", "--snapshot")
        saved = self.write("before.json", json.dumps(before))
        edge = ["src/use.py:run", "calls", "src/pkg/a.py:send"]
        self.assertIn([*edge, 2], before["call_graph"]["edges"])
        self.write("src/use.py", "\nfrom pkg import action as go\ndef run(): go(); go()\n")
        shift = self.review("--since", saved)
        self.assertEqual(shift["call_graph"]["changes"], {"added": [], "removed": []})
        self.write("src/pkg/__init__.py", "from .a import wait as action\n__all__ = ['action']\n")
        actual = self.review("--refresh", saved)
        self.assertEqual(actual, self.review("--calls", "--snapshot"))
        report = self.review("--since", saved)
        self.assertEqual(report["call_graph"]["changes"]["removed"], [edge])
        self.assertIn("src/use.py", report["scope"]["consumers"])
        zipped = self.root / "calls.json.gz"
        zipped.write_bytes(gzip.compress(saved.read_bytes()))
        self.assertEqual(self.review("--refresh", zipped), actual)
        self.assertEqual(self.review("--since", zipped), report)
        self.assertIn([*edge[:2], "src/pkg/a.py:wait", 3], actual["call_graph"]["edges"])
        (self.root / "src/pkg/a.py").unlink()
        deleted = self.review("--refresh", saved)
        self.assertEqual(deleted, self.review("--calls", "--snapshot"))
        self.assertNotIn(edge[2], deleted["call_graph"]["nodes"])
        self.assertEqual(json.loads(saved.read_bytes()), before)
        plain = self.write("plain.json", json.dumps(self.review("--snapshot")))
        self.review("--since", plain, "--calls", expected=2)

    def test_dispatch_evidence_is_distinct_and_shadows_do_not_become_direct_calls(self):
        self.write(
            "ops.py",
            "class Base:\n    def run(self): pass\nclass Fast(Base): pass\n"
            "class Slow(Base):\n    def run(self): pass\n"
            "def make(): return Fast()\ndef hook(): pass\n",
        )
        self.write(
            "run.py",
            """from ops import hook, make, Base
table = {"fast": hook}
def invoke(x: Base, hooks):
    hooks.register_hook(hook)
    table["fast"]()
    table[x]()
    make().run()
    x.run()
def shadow(hook):
    hook()
""",
        )
        self.commit()
        graph = self.review("--calls")["call_graph"]
        edges = graph["edges"]
        self.assertIn(["run.py:invoke", "registers", "ops.py:hook", 4], edges)
        self.assertIn(["run.py:invoke", "may call", "ops.py:hook", 5], edges)
        self.assertIn(["run.py:invoke", "calls", "ops.py:make", 7], edges)
        self.assertIn(["run.py:invoke", "may call", "ops.py:Base.run", 7], edges)
        self.assertIn(["run.py:invoke", "may call", "ops.py:Slow.run", 8], edges)
        self.assertFalse(
            any(e[0] == "run.py:shadow" or (e[0] == "run.py:invoke" and e[3] == 6) for e in edges)
        )
        self.assertTrue(any(e[0] == "run.py:shadow" for e in graph["unresolved"]))

    def test_keyed_and_computed_registrations_do_not_claim_execution(self):
        self.write(
            "install.py",
            """from external import plugins
@plugins.register("job")
def execute(): pass
def build(layers, key):
    def release(): pass
    layers[-1].register_forward_hook(release)
    plugins["job"]()
    plugins[key]()
""",
        )
        self.commit()
        result = self.review("--calls")["call_graph"]
        self.assertIn(["install.py:build", "registers", "install.py:build.release", 6], result["edges"])
        self.assertIn(["install.py:<module>", "registers", "install.py:execute", 2], result["edges"])
        self.assertIn(["install.py:build", "may call", "install.py:execute", 7], result["edges"])
        self.assertFalse(any(x[3] == 8 for x in result["edges"]))
        self.assertTrue(any(row[2] == 8 for row in result["unresolved"]))

    def test_call_policy_reports_a_witness_but_never_gates_on_registration(self):
        policy = self.write(
            "calls.toml",
            """[[call_boundary]]
code = "FLOW"
source = "api.submit"
targets = ["backend.write"]
reason = "Submit cannot write"
""",
        )
        self.write("backend.py", "def write(): pass\n")
        self.write("bridge.py", "from backend import write\ndef save(reg): reg.register(write)\n")
        self.write("api.py", "from bridge import save\ndef submit(reg): save(reg)\n")
        self.commit()
        before = self.review("--policy", policy, "--snapshot")
        self.assertFalse(before["issues"])
        saved = self.write("calls.json", json.dumps(before))
        self.write("bridge.py", "from backend import write\ndef save(reg): write()\n")
        report = self.review("--since", saved, "--policy", policy, expected=1)
        self.assertEqual(
            self.review("--policy", policy, "--refresh", saved),
            self.review("--policy", policy, "--snapshot"),
        )
        (violation,) = report["delta"]["new"]
        self.assertEqual((violation["path"], violation["line"], violation["rule"]), ("api.py", 2, "FLOW"))
        self.assertIn("bridge.py:save", violation["message"])
        self.assertIn("backend.py:write", violation["message"])

    def test_function_clones_keep_operation_constant_and_receiver_identity(self):
        self.write(
            "rules.py",
            """def small(items):
    total = 0
    for row in items:
        if row.active:
            total += row.price
    return total

def other(entries):
    cost = 0
    for x in entries:
        if x.active:
            cost += x.price
    return cost
""",
        )
        self.write(
            "variants.py",
            (self.root / "rules.py")
            .read_text()
            .replace("+= row.price", "-= row.price")
            .replace("cost = 0", "cost = 100"),
        )
        self.commit()
        report = self.review("--deep")
        groups = report["duplicates"]["functions"]
        self.assertEqual(len(groups), 1)
        self.assertEqual([m["symbol"] for m in groups[0]], ["rules.py:other", "rules.py:small"])
        self.assertNotIn("row.price", json.dumps(groups))

    def test_deep_review_locates_repeated_choices_without_treating_them_as_violations(self):
        self.write("config.py", 'from typing import Literal\nMode = Literal["fast_lane", "safe_lane"]\n')
        self.write(
            "dispatch.py",
            """def select(mode):
    match mode:
        case "safe_lane": return 1
        case "fast_lane": return 2
        case _: raise ValueError(mode)
def route(key):
    if key == "fast_lane": return 5
    elif key == "safe_lane": return 3
def independent(x, y):
    if x == "fast_lane": return 3
    elif y == "safe_lane": return 5
def partial():
    return {"fast_lane": int, "safe_lane": float, "extra": str}
def restricted(x):
    match x:
        case "safe_lane": return 1
        case "fast_lane": return 2
        case "extra" if x: return 3
def lookup():
    return {"safe_lane": float, "fast_lane": int}
""",
        )
        self.commit()
        report = self.review("--deep")
        (group,) = report["duplicates"]["choices"]
        self.assertEqual(
            {m["symbol"] for m in group},
            {"config.py:<module>", "dispatch.py:select", "dispatch.py:route", "dispatch.py:lookup"},
        )
        self.assertNotIn("fast_lane", json.dumps(group))
        self.assertTrue(all(m["line"] > 0 for m in group))

    def test_duplicate_candidates_recognize_alternative_return_forms(self):
        self.write(
            "cost.py",
            """def price(order, fee):
    if not order.open:
        return order.original - fee
    return order.total + fee
def quote(cart, tax):
    return cart.total + tax if cart.open else cart.original - tax
def wrong(cart, tax):
    return cart.total + tax if cart.open else tax - cart.original
""",
        )
        self.commit()
        (group,) = self.review("--deep")["duplicates"]["functions"]
        self.assertEqual({item["symbol"] for item in group}, {"cost.py:price", "cost.py:quote"})

    def test_package_relative_import_and_colliding_roots_do_not_cross_wire_calls(self):
        self.write("pkg/__init__.py", "from . import util as util\n")
        self.write("pkg/util.py", "def work(): pass\n")
        self.write("src/twin.py", "def action(): pass\n")
        self.write("twin.py", "def action(): pass\n")
        self.write(
            "run.py",
            "from pkg import util\nfrom twin import action\ndef do():\n    util.work()\n    action()\n",
        )
        self.commit()
        graph = self.review("--calls")["call_graph"]
        self.assertIn(["run.py:do", "calls", "pkg/util.py:work", 4], graph["edges"])
        self.assertFalse(any(e[2].endswith(":action") for e in graph["edges"]))
        self.assertIn(["run.py:do", "action", 5, "calls"], graph["unresolved"])

    def test_all_worktree_changes_and_no_writes(self):
        self.write("a.py", decisions(3))
        self.git("add", "a.py")
        (self.root / "obsolete.py").unlink()
        self.write("new file.py", "print(no_such_name)  # noqa: F821\n")
        self.write(".gitignore", "ignored.py\n")
        self.write("ignored.py", "not python (\n")
        before = self.git("status", "--porcelain")
        item = self.review(expected=1)
        self.assertEqual(item["changed"], ["a.py", "new file.py", "obsolete.py"])
        self.assertEqual(item["delta"]["new"][0]["rule"], "F821")
        self.assertEqual(before, self.git("status", "--porcelain"))
        self.assertFalse((self.root / ".ruff_cache").exists())

    def test_complexity_ratcheting_and_line_moves(self):
        self.write("a.py", "\n\n" + decisions(4))
        self.assertEqual(self.review("--max-complexity", "2")["delta"]["new"], [])
        self.write("a.py", decisions(3))
        report = self.review("--max-complexity", "2")
        self.assertEqual(report["delta"]["improved"][0]["value"], 4)
        self.write("a.py", decisions(5))
        report = self.review("--max-complexity", "2", expected=1)
        self.assertEqual(report["delta"]["worse"][0]["previous"], 5)

    def test_equal_names_do_not_cancel_across_classes(self):
        def method(owner, n):
            body = decisions(n).replace("decide(x)", "decide(self, x)")
            return f"class {owner}:\n" + "".join("    " + line for line in body.splitlines(True))

        self.write("a.py", method("A", 4) + method("B", 2))
        self.commit()
        self.write("a.py", method("A", 2) + method("B", 4))
        report = self.review("--max-complexity", "2", expected=1)["delta"]
        self.assertEqual(report["worse"][0]["scope"], "B.decide")
        self.assertEqual(report["improved"][0]["scope"], "A.decide")

    def test_before_edit_snapshot_with_existing_work(self):
        self.write("local.py", "print(old_error)\n")
        state = self.review("--snapshot")
        saved = self.write("baseline.json", json.dumps(state))
        self.assertEqual(self.review("--since", saved)["changed"], [])
        self.write("local.py", "print(old_error)\nprint(new_error)\n")
        report = self.review("--since", saved, "--full", expected=1)
        self.assertEqual(len(report["delta"]["new"]), 1)
        self.assertEqual(report["graph"]["repository"]["before"]["files"], 3)
        self.review("--since", saved, "--max-complexity", "8", expected=2)
        self.review("--since", saved, "--policy", self.policy, expected=2)

    def test_refresh_matches_fresh_snapshot_even_when_an_unchanged_import_resolves(self):
        self.write("caller.py", "from a import decide\nimport late\nprint(decide(late.x))\n")
        self.write("broken.py", "print(undefined)\n")
        state = self.review("--snapshot")
        saved = self.write("before.json", json.dumps(state))
        self.assertEqual(self.review("--refresh", saved), state)
        self.review("--refresh", saved, "--max-complexity", "9", expected=2)
        self.write("a.py", "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import obsolete\n")
        changed = self.review("--refresh", saved)
        self.assertIn(["a.py", "obsolete.py"], changed["typing"])
        self.assertEqual(changed, self.review("--snapshot"))
        self.write("late.py", "x = 1\n")
        added = self.review("--refresh", saved)
        self.assertIn(["caller.py", "late.py"], added["edges"])
        self.assertEqual(added, self.review("--snapshot"))
        (self.root / "a.py").unlink()
        self.assertEqual(self.review("--refresh", saved), self.review("--snapshot"))

    def test_literal_dynamic_import_and_project_boundaries(self):
        self.write(
            "store/data/source.py",
            "import importlib\ndef load():\n    return importlib.import_module('store.web.api')\n",
        )
        self.write(
            "store/plugins/alpha/pricing.py",
            "from store.config import TaxPolicy as Alg\ncfg = Alg()\n",
        )
        self.write("store/engine/step.py", "from checks.run import run\nrun()\n")
        self.write("store/storage/save.py", "from ..engine.step import save\nsave()\n")
        self.write("store/plugins/beta/billing.py", "from store.server import execute\nexecute()\n")
        self.write("store/plugins/beta/routing.py", "from ..alpha.utils import _prepare as run\nrun()\n")
        self.assertFalse(self.review()["boundaries"])
        found = self.review("--policy", self.policy, expected=1)["boundaries"]
        direct = [x["rule"] for x in found if " via " not in x["message"]]
        self.assertEqual(sorted(direct), ["APP01", "APP02", "APP03", "APP04", "APP05", "ARCH06"])
        self.assertEqual([x["rule"] for x in found if " via " in x["message"]], ["APP01"])

    def test_cycles_including_lazy_imports_but_separating_types(self):
        self.write(
            "store/a.py",
            "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from . import c as c\n\ndef start():\n    from . import b\n    return b\n",
        )
        self.write("store/b.py", "from . import a as a\n")
        self.write("store/c.py", "from . import b as b\n")
        graph = self.review("--full", "--policy", self.policy)["graph"]
        self.assertEqual(graph["production"]["after"]["largest_scc"], 3)
        self.assertEqual(graph["excluding_types"]["after"]["largest_scc"], 2)
        self.assertEqual(graph["production"]["after"]["reachable"], 6)
        self.assertEqual(graph["excluding_types"]["after"]["indirect_only"], 1)
        self.assertEqual(len(graph["cycles_on_added_edges"][0]), 3)

    def test_entry_siblings_and_src_package_do_not_match_unrelated_files(self):
        self.write("cli/task.py", "from helper import main\nif __name__ == '__main__':\n    main()\n")
        self.write("cli/helper.py", "def main(): pass\n")
        self.write("other/helper.py", "def main(): pass\n")
        self.write("other/library.py", "from helper import main as main\n")
        self.write("src/app/domain.py", "x = 1\n")
        self.write("src/app/api.py", "from .domain import x as x\n")
        self.write("caller.py", "from app import api as api\n")
        self.assertEqual(
            self.review("--full")["graph"]["added"],
            [
                ["caller.py", "src/app/api.py"],
                ["cli/task.py", "cli/helper.py"],
                ["src/app/api.py", "src/app/domain.py"],
            ],
        )

    def test_script_import_roots_follow_reachable_helpers_and_expire_on_refresh(self):
        entry = "from helper import run\nif __name__ == '__main__':\n    run()\n"
        self.write("cli/task.py", entry)
        self.write("cli/helper.py", "from compute import step\ndef run(): return step()\n")
        self.write("cli/compute.py", "def step(): return 3\n")
        self.write("cli/unrelated.py", "from compute import step as step\n")
        self.commit()
        indexed = self.review("--calls", "--snapshot")
        saved = self.write("indexed.json", json.dumps(indexed))
        self.assertEqual(
            indexed["call_graph"]["edges"],
            [
                ["cli/helper.py:run", "calls", "cli/compute.py:step", 2],
                ["cli/task.py:<module>", "calls", "cli/helper.py:run", 3],
            ],
        )
        snap = self.review("--snapshot")
        base = self.write("before.json", json.dumps(snap))
        self.assertEqual(
            snap["edges"], [["cli/helper.py", "cli/compute.py"], ["cli/task.py", "cli/helper.py"]]
        )
        route = self.review("--route", "cli/task.py", "cli/compute.py")["graph"]["route"]
        self.assertEqual(route, ["cli/task.py", "cli/helper.py", "cli/compute.py"])
        self.write("cli/helper.py", "from compute import step\ndef run(): return 2 * step()\n")
        self.assertEqual(self.review("--refresh", base), self.review("--snapshot"))
        self.assertEqual(self.review("--since", base)["scope"], self.review()["scope"])
        self.write("cli/task.py", "print(1)\n")
        self.assertEqual(self.review("--refresh", saved)["call_graph"]["edges"], [])
        removed = self.review("--refresh", base)
        self.assertEqual(removed["edges"], [])
        self.assertEqual(removed, self.review("--snapshot"))
        self.write("cli/task.py", entry)
        self.assertEqual(
            self.review("--refresh", self.write("none.json", json.dumps(removed))),
            self.review("--snapshot"),
        )

    def test_moved_support_code_counted_once(self):
        folder = "checks/scenarios/"
        old = self.write(folder + "support.py", "v = 7\n")
        self.write(folder + "demo.py", "from .support import v\nprint(v)\n")
        self.write("tests/test_demo.py", "from checks.scenarios import demo as demo\n")
        self.commit()
        old.rename(old.parent.parent / "support.py")
        self.write(folder + "demo.py", "from ..support import v\nprint(v)\n")
        graph = self.review("--full", "--policy", self.policy)["graph"]
        self.assertEqual(graph["acceptance"]["after"]["files"], 1)
        self.assertEqual(graph["combined"]["before"]["lines"], graph["combined"]["after"]["lines"])
        self.assertEqual(graph["combined"]["after"]["files"], 3)
        self.assertEqual((graph["added_internal"], graph["removed_internal"]), (1, 1))

    def test_folder_overrides_are_normalized_and_bound_to_snapshots(self):
        self.write("qa/cases/start.py", "from qa.shared import _name as name\nprint(name)\n")
        opts = ("--policy", self.policy, "--acceptance-dir", "qa/cases", "--scripts-dir", "qa")
        self.assertEqual(self.review("--policy", self.policy)["graph"]["acceptance"]["after"]["files"], 0)
        report = self.review(*opts, expected=1)
        self.assertEqual(report["graph"]["acceptance"]["after"]["files"], 1)
        self.assertEqual(report["boundaries"][0]["rule"], "ARCH06")
        snap = self.write("state.json", json.dumps(self.review(*opts, "--snapshot")))
        self.review("--since", snap, *opts[:-1], "qa/")
        self.review("--since", snap, *opts[:-1], "other/", expected=2)
        for folder in ("/etc", "../qa", ".", ""):
            self.review("--scripts-dir", folder, expected=2)

    def test_history_filters_mass_changes_and_retains_denominators(self):
        self.write("a.py", "n = 0\n")
        self.write("obsolete.py", "n = 0\n")
        self.commit()
        for n in range(31):
            self.write(f"batch{n}.py", "n = 1\n")
        self.write("a.py", "n = 3\n")
        self.commit()
        self.write("obsolete.py", "n = 4\n")
        self.commit()
        history = self.review("--history", "10")["history"]
        self.assertEqual(history["included"], 3)
        self.assertEqual(
            history["pairs"], [{"paths": ["a.py", "obsolete.py"], "revisions": [2, 3], "shared": 2}]
        )

    def test_policy_requires_unique_ids_even_in_a_clean_worktree(self):
        rule = '[[boundary]]\ncode="STORE01"\nsource="store.*"\ntargets=["db"]\nreason="storage"\n'
        policy = self.write("policy.toml", rule + rule)
        self.review("--policy", policy, expected=2)
        self.write("policy.toml", rule.replace('["db"]', '"db"'))
        self.review("--policy", policy, expected=2)
        self.write("policy.toml", rule)
        self.write("store/model.py", "from db import save\nsave()\n")
        report = self.review("--policy", policy, expected=1)
        self.assertEqual(report["boundaries"][0]["rule"], "STORE01")

    def test_unchanged_importer_cannot_hide_policy_behind_a_facade(self):
        src = "store/plugins/example/pricing.py"
        via = "store/bridge.py"
        self.write(src, "from store.bridge import mode as mode\n")
        self.write(via, "mode = 'flat'\n")
        self.commit()
        snap = self.write("old.json", json.dumps(self.review("--policy", self.policy, "--snapshot")))
        self.write(via, "from store.config import TaxPolicy\nmode = TaxPolicy\n")
        for base in (["--base", "HEAD"], ["--since", snap]):
            result = self.review("--policy", self.policy, *base, expected=1)
            violation = result["delta"]["new"][0]
            self.assertEqual((violation["path"], violation["rule"]), (src, "APP03"))
            self.assertIn("store/bridge.py", violation["message"])
            self.assertIn("store.config.TaxPolicy", violation["message"])
        self.write(
            via,
            "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from store.config import TaxPolicy\n    mode = TaxPolicy\n",
        )
        self.assertFalse(self.review("--policy", self.policy)["boundaries"])

    def test_routes_cycle_breakers_and_deletion_candidates(self):
        self.write("a.py", "from b import act\ndef passthrough(x):\n    return act(x)\n")
        self.write("b.py", "from c import act as act\n")
        self.write("c.py", "import b as b\ndef act(x):\n    return abs(x + 1)\n")
        graph = self.review("--route", "a.py", "c.py")["graph"]
        self.assertEqual(graph["route"], ["a.py", "b.py", "c.py"])
        self.assertEqual(len(graph["cycle_breakers"]), 1)
        self.assertEqual([v["name"] for v in graph["forwarders"]], ["passthrough"])
        self.review("--route", "a.py", "missing.py", expected=2)

    def test_structural_rule_checks_both_examples(self):
        text = """[[pattern]]
code="BRANCH"
source="domain.*"
reason="Use resolved policy"
pattern="isinstance($X, Strategy)"
invalid="isinstance(x, Strategy)"
valid="isinstance(x, Layout)"
"""
        rules = self.write("patterns.toml", text)
        self.write("domain/a.py", "class Strategy: pass\ndef accepts(x): return isinstance(x, Strategy)\n")
        result = self.review("--policy", rules, expected=1)
        self.assertEqual(result["delta"]["new"][0]["rule"], "BRANCH")
        self.write("patterns.toml", text.replace("x, Layout", "x, Strategy"))
        self.review("--policy", rules, expected=2)

    def test_symbol_impact_follows_import_aliases_and_tests(self):
        self.write("logic.py", "def compute(x): return x + 1\n")
        self.write("driver.py", "from logic import compute as step\ndef run(): return step(3)\n")
        self.write(
            "tests/test_logic.py", "from logic import compute\ndef test_small(): assert compute(1) == 2\n"
        )
        self.write("other.py", "def compute(x): return x\ndef unrelated(): return compute(1)\n")
        result = self.review("--impact", "logic.py:1")["impact"][0]
        self.assertEqual(result["name"], "compute")
        self.assertEqual({x["name"] for x in result["callers"]}, {"run", "test_small"})
        self.assertIn("tests/test_logic.py", result["tests"])

    def test_batch_impact_keeps_caller_files_visible_in_both_orders(self):
        self.write("logic.py", "def compute(x): return x + 1\n")
        self.write(
            "driver.py",
            "from logic import compute\ndef run(): return work()\ndef work(): return compute(3)\n",
        )
        targets = ["driver.py:2", "driver.py:3", "logic.py:1"]
        for order in (targets, targets[::-1]):
            batch = self.review(*(v for p in order for v in ("--impact", p)))["impact"]
            self.assertEqual([r["definition"] for r in batch], order)
            hits = {r["name"]: r for r in batch}
            self.assertEqual([c["name"] for c in hits["work"]["callees"]], ["compute"])
            self.assertEqual([c["name"] for c in hits["compute"]["callers"]], ["work"])
            self.assertIn({"path": "driver.py", "line": 3}, hits["compute"]["references"])
            self.assertEqual([c["name"] for c in hits["work"]["callers"]], ["run"])

    def test_stable_method_queries_and_ambiguous_definitions(self):
        source = "class A:\n    def run(self): return B().run()\nclass B:\n    def run(self): return 3\n"
        for prefix in ("", "\n\n"):
            self.write("methods.py", prefix + source)
            a, b = self.review("--impact", "methods.py:A.run", "--impact", "methods.py:B.run")["impact"]
            self.assertEqual(a["qualified"], "A.run")
            self.assertIn("B.run", [c["qualified"] for c in a["callees"]])
            self.assertEqual([c["qualified"] for c in b["callers"]], ["A.run"])
        self.write("methods.py", source + source)
        self.review("--impact", "methods.py:A.run", expected=2)

    def test_deep_review_connects_clones_and_hotspots_without_source_text(self):
        self.write("a.py", decisions(16))
        self.commit()
        self.write("a.py", decisions(17))
        self.write("copy.py", decisions(17).replace("decide", "choose").replace("x", "item"))
        result = self.review("--deep", expected=1)
        self.assertTrue(result["duplicates"]["pairs"])
        self.assertEqual(result["candidates"][0]["path"], "a.py")
        self.assertNotIn("return 15", json.dumps(result["duplicates"]))
        hot = result["history"]["hotspots"][0]
        self.assertEqual((hot["path"], hot["complexity"], hot["previous"]), ("a.py", 18, 17))
        self.assertEqual(hot["recent"] + hot["older"], 2)

    def test_mixed_sources_keep_python_analysis_separate(self):
        self.write("web/search.ts", "export const search = (text: string) => text;\n")
        self.write("api/search.go", "package api\n")
        self.write("a.py", "import obsolete as obsolete\n")
        report = self.review("--full")
        self.assertEqual(report["changed"], ["a.py", "api/search.go", "web/search.ts"])
        self.assertEqual(report["files"], [2, 4])
        self.assertEqual(report["python_files"], [2, 2])
        self.assertEqual(report["graph"]["repository"]["after"]["files"], 2)
        self.assertEqual(report["graph"]["combined"]["after"]["files"], 1)
        self.assertEqual(report["graph"]["added"], [["a.py", "obsolete.py"]])
        self.review("--route", "a.py", "api/search.go", expected=2)

    def test_scope_follows_contract_evidence_without_a_size_threshold(self):
        self.write("local.py", "def change(): return 1\n" + "# unrelated\n" * 1000)
        self.assertEqual(set(self.review()["scope"]["checks"]), {"behavior"})
        self.write("use.py", "from a import decide\ndef run(): return decide(3)\n")
        self.commit()
        self.write("a.py", "def decide(x): return x\n")
        report = self.review("--full")
        self.assertEqual(report["scope"]["consumers"], ["use.py"])
        self.assertEqual(set(report["scope"]["checks"]), {"behavior", "consumer"})
        self.write("a.py", "import use\ndef decide(x): return use.run()\n")
        self.assertIn("boundary", self.review("--full")["scope"]["checks"])
        self.assertIn("boundary", self.review("--route", "use.py", "a.py")["scope"]["checks"])

    def test_device_sources_and_project_extensions_follow_the_same_baseline(self):
        self.write("old.cuh", "__device__ float twice(float x) { return x + x; }\n")
        self.write("types.idl", "message Old {}\n")
        self.commit()
        options = ("--source-suffix", ".idl")
        baseline = self.write("saved.json", json.dumps(self.review(*options, "--snapshot")))
        (self.root / "old.cuh").unlink()
        self.write("step.cu", "void step() {}\n")
        self.write("types.idl", "message Next {}\n")
        self.write("run.hip", "void run() {}\n")
        device = ["old.cuh", "run.hip", "step.cu"]
        self.assertEqual(self.review()["changed"], device)
        for args in (("--base", "HEAD"), ("--since", baseline)):
            report = self.review(*options, *args)
            self.assertEqual(report["changed"], [*device, "types.idl"])
            self.assertEqual(report["scope"]["operators"], device)
            self.assertIn("operator", report["scope"]["checks"])
        self.assertEqual(self.review(*options, "--refresh", baseline), self.review(*options, "--snapshot"))
        self.review("--since", baseline, expected=2)
        self.review("--source-suffix", "*", expected=2)

    def test_triton_launch_and_registered_gradient_have_distinct_meanings(self):
        self.write(
            "op.py",
            "import triton\nfrom torch.library import triton_op, wrap_triton as wrap\n"
            "@triton.jit\ndef tile(x): pass\n"
            "@triton_op('example::add', mutates_args=())\n"
            "def apply(x): wrap(tile)[(1,)](x)\n"
            "def grad(ctx, g): tile[(2,)](g)\ndef save(ctx, inputs, out): pass\n"
            "apply.register_autograd(grad, setup_context=save)\n"
            "def unrelated(handlers, key): handlers[key]()\n",
        )
        self.assertEqual(self.review()["scope"]["operators"], ["op.py"])
        self.commit()
        targets = ("tile", "apply", "grad", "unrelated")
        report = self.review(*(v for name in targets for v in ("--impact", "op.py:" + name)))
        tile, apply, grad, unrelated = report["impact"]
        self.assertEqual({b["source"] for b in tile["bindings"]}, {"apply", "grad"})
        self.assertEqual(
            {(b["relation"], b["target"], b["line"]) for b in apply["bindings"]},
            {("launches", "tile", 6), ("registers backward", "grad", 9), ("registers context", "save", 9)},
        )
        self.assertIn("registers backward", {b["relation"] for b in grad["bindings"]})
        self.assertNotIn("apply", [x["name"] for x in grad["callers"]])
        self.assertFalse(unrelated.get("bindings"))
        self.assertIn("operator", report["scope"]["checks"])

    def test_native_impact_reports_candidates_and_ambiguous_names_separately(self):
        self.write("ops.cuh", "namespace math {\n__global__ void tile(int x) {}\n}\n")
        self.write("run.cu", "void step() { math::tile<<<1, 32>>>(4); /* other(); */ }\n")
        self.write("tests/example.hip", "void trial() { hipLaunchKernelGGL(math::tile,1,2,0,0,3); }\n")
        self.write("host.cpp", 'void start() { step(); const char* s = "tile(3)"; }\n')
        self.commit()
        args = ("--impact", "ops.cuh:math::tile", "--impact", "a.py:decide", "--impact", "run.cu:1")
        tile, python, step = self.review(*args)["impact"]
        self.assertEqual(python["qualified"], "decide")
        self.assertEqual(tile["definition"], "ops.cuh:2")
        self.assertEqual(tile["tests"], ["tests/example.hip"])
        self.assertEqual({c["name"] for c in tile["callers"]}, {"step", "trial"})
        self.assertEqual({c["relation"] for c in tile["callers"]}, {"may launch"})
        self.assertEqual(step["callees"][0]["qualified"], "math::tile")
        self.assertEqual(step["callers"][0]["relation"], "may call")
        self.write("ops.cuh", "namespace math {\n__global__ void tile(int x) {}\nvoid tile() {}\n}\n")
        self.review("--impact", "ops.cuh:math::tile", expected=2)
        target = self.review("--impact", "ops.cuh:2")["impact"][0]
        self.assertFalse(target["callers"])
        self.assertEqual({x["path"] for x in target["ambiguous"]}, {"run.cu", "tests/example.hip"})
        self.review("--impact", "run.cu:missing", expected=2)
        self.review("--impact", "../outside.cu:1", expected=2)

    def test_callback_removal_survives_incremental_review_and_line_moves_do_not_count(self):
        source = (
            "import torch\n@torch.library.custom_op('example::step', mutates_args=())\n"
            "def step(x): return x + 1\ndef grad(ctx, g): return g\n"
        )
        registration = "step.register_autograd(backward=grad)\n"
        self.write("ops.py", source + registration)
        self.write("client.py", "from ops import step\ndef run(x): return step(x)\n")
        self.write("unrelated.py", "from ops import grad as grad\n")
        self.commit()
        baseline = self.write("snapshot.json", json.dumps(self.review("--snapshot")))
        scope = self.review("--impact", "client.py:run")["scope"]
        self.assertEqual(scope["operators"], ["ops.py"])
        self.assertEqual(self.review("--impact", "ops.py:step")["scope"]["consumers"], ["client.py"])
        self.write("ops.py", "\n" + source + registration)
        self.assertNotIn("bindings", self.review("--since", baseline))
        self.write("ops.py", source)
        for args in (("--base", "HEAD"), ("--since", baseline)):
            result = self.review(*args)
            self.assertIn("boundary", result["scope"]["checks"])
            self.assertEqual(
                result["bindings"]["removed"], [["ops.py", "step", "registers backward", "grad"]]
            )
        self.assertEqual(self.review("--refresh", baseline), self.review("--snapshot"))

    def test_snapshot_scope_does_not_invent_an_import_change(self):
        self.write("client.py", "from a import decide\nprint(decide(1))\n")
        self.commit()
        snapshot = self.write("s.json", json.dumps(self.review("--snapshot")))
        self.write("client.py", "from a import decide\nprint(decide(2))\n")
        self.assertEqual(self.review()["scope"], self.review("--since", snapshot)["scope"])
        self.assertNotIn("boundary", self.review("--since", snapshot)["scope"]["checks"])

    def test_template_kernel_after_annotation_and_bodyless_method(self):
        self.write(
            "reduce.cuh",
            "struct Buffer { Buffer() = default; };\n"
            "template<typename T>\nLAUNCH_BOUNDS(128, 4)\n__global__ void reduce(T x) {}\n"
            "void dispatch(int x) { reduce<int><<<1, 2>>>(x); }\n",
        )
        target = self.review("--impact", "reduce.cuh:reduce")["impact"][0]
        self.assertEqual(target["definition"], "reduce.cuh:4")
        self.assertEqual(target["callers"][0]["lines"], [5])
        self.assertEqual(target["parse_errors"], ["reduce.cuh"])

    def test_typescript_clones_history_and_snapshots_without_python_sources(self):
        self.git("rm", "-q", "a.py", "obsolete.py")
        code = (
            "export function sum(x: number) {\n"
            + "".join(f"  x += {i} * x;\n" for i in range(20))
            + "  return x;\n}\n"
        )
        for version in (1, 2):
            self.write("app.ts", code + f"// v{version}\n")
            self.write("util.ts", code + f"// v{version}\n")
            self.commit()
        snap = self.write("snapshot.json", json.dumps(self.review("--snapshot")))
        self.write("app.ts", code)
        for opts in (("--base", "HEAD"), ("--since", snap)):
            report = self.review("--deep", *opts)
            self.assertEqual(report["changed"], ["app.ts"])
            self.assertEqual(report["python_files"], [0, 0])
            self.assertNotIn("graph", report)
            self.assertEqual(report["history"]["pairs"][0]["paths"], ["app.ts", "util.ts"])
            self.assertTrue(report["duplicates"]["pairs"])
            self.assertNotIn("export function", json.dumps(report))
        self.review("--policy", self.policy, expected=2)

    def test_coverage_compares_lines_and_branches_only_on_identical_source(self):
        source = "def calc(x):\n    if x:\n        return 1\n    return 0\n"
        self.write("pkg/__init__.py", source)
        self.write("exercise.py", "from pkg import calc\ncalc(0)\ncalc(1)\n")
        before = self.review("--record-coverage", "pkg", "exercise.py")
        old = self.write("before.json", json.dumps(before))
        self.assertFalse(self.review("--coverage", old, old)["coverage"]["lost"])
        self.write("exercise.py", "from pkg import calc\ncalc(1)\n")
        after = self.review("--record-coverage", "pkg", "exercise.py")
        new = self.write("after.json", json.dumps(after))
        diff = self.review("--coverage", old, new, expected=1)["coverage"]
        self.assertEqual(diff["lost"]["pkg/__init__.py"]["lines"], [4])
        self.assertEqual(diff["lost"]["pkg/__init__.py"]["branches"], [[2, 4]])
        self.write("pkg/__init__.py", "\n" + source)
        self.review("--coverage", old, new, expected=2)
        self.write("exercise.py", "raise RuntimeError('bad input')\n")
        self.review("--record-coverage", "pkg", "exercise.py", expected=2)

    def test_trace_keeps_threads_separate_and_rejects_overflow(self):
        def event(name, thread, start, duration):
            return {
                "name": f"{name} ({self.root}/a.py:1)",
                "pid": 1,
                "tid": thread,
                "ts": start,
                "dur": duration,
                "ph": "X",
            }

        trace = {"traceEvents": [event("child", 1, 2, 2), event("other", 2, 1, 3), event("start", 1, 0, 5)]}
        path = self.write("trace.json", json.dumps(trace))
        result = self.review("--trace", path)["trace"]
        self.assertEqual(result["calls"], 3)
        self.assertEqual(len(result["edges"]), 1)
        self.assertIn("child", result["edges"][0]["callee"])
        trace["metadata"] = {"viztracer_overflow": True}
        self.write("trace.json", json.dumps(trace))
        self.review("--trace", path, expected=2)

    def test_device_events_distinguish_overlap_from_elapsed_time_and_python_calls(self):
        def event(device, stream, start):
            return {
                "ph": "X",
                "cat": "kernel",
                "name": "reduce",
                "ts": start,
                "dur": 4,
                "args": {"device": device, "stream": stream, "noise": "private"},
            }

        events = [event(0, 1, 0), event(0, 2, 2), event(1, 1, 3), event(0, 1, 10)]
        events.append(dict(event(0, 1, 20), cat="cuda_runtime", name="cudaLaunchKernel"))
        path = self.write("trace.json", json.dumps({"traceEvents": events}))
        report = self.review("--trace", path)
        trace = report["trace"]
        self.assertEqual((trace["calls"], trace["edges"]), (0, []))
        self.assertEqual(trace["device_active_us"], {"0": 10, "1": 4})
        self.assertEqual(sum(row["total_us"] for row in trace["kernels"]), 16)
        self.assertEqual(len(trace["kernels"]), 3)
        self.assertNotIn("private", json.dumps(trace))
        self.assertIn("operator", report["scope"]["checks"])
        compressed = path.with_suffix(".json.gz")
        compressed.write_bytes(gzip.compress(path.read_bytes()))
        self.assertEqual(self.review("--trace", compressed)["trace"], trace)
        compressed.write_bytes(compressed.read_bytes()[:-5])
        self.review("--trace", compressed, expected=2)
        for broken in ({"dur": -1}, {"ts": float("nan")}, {"args": {"device": 1}}):
            self.write("trace.json", json.dumps({"traceEvents": [*events, dict(events[0], **broken)]}))
            self.review("--trace", path, expected=2)

    def test_sarif_compares_existing_tools_and_rejects_incomplete_runs(self):
        self.write("web/app file.ts", "const foo = 1;\n")
        loc = {"artifactLocation": {"uri": "web/app%20file.ts"}, "region": {"startLine": 8}}
        result = {
            "locations": [{"physicalLocation": loc}],
            "ruleId": "unused",
            "message": {"text": "Unused foo"},
        }
        driver = {"name": "web-lint", "version": "1"}
        run = {"tool": {"driver": driver}, "results": [result]}
        doc = {"version": "2.1.0", "runs": [run]}
        old = self.write("before.sarif", json.dumps(doc))

        def compare(expected):
            current = self.write("after.sarif", json.dumps(doc))
            return self.review("--sarif", old, current, expected=expected)

        loc["region"]["startLine"] = 9
        self.assertFalse(compare(0)["delta"]["new"])
        result["level"] = "error"
        issue = compare(1)["delta"]["worse"][0]
        self.assertEqual(
            (issue["path"], issue["rule"], issue["previous"], issue["value"]),
            ("web/app file.ts", "web-lint/unused", 2, 3),
        )
        run["results"].append(dict(result, level="note"))
        self.assertEqual(len(compare(1)["delta"]["new"]), 1)
        driver["version"] = "2"
        compare(2)
        driver["version"] = "1"
        run["invocations"] = [{"executionSuccessful": False}]
        compare(2)
        run.pop("invocations")
        for uri in ("../outside.ts", "https://example.invalid/main.ts", "file:///etc/passwd"):
            loc["artifactLocation"]["uri"] = uri
            compare(2)

    def test_benchmark_uses_each_projects_metrics_and_direction(self):
        run = dict(
            workload=dict(endpoint="/search", clients=8, fixture="small"),
            higher_is_better={"requests_per_second": 500},
            lower_is_better={"p95_ms": 20, "rss_mib": 100},
        )
        a = self.write("a.json", json.dumps(run))
        b = self.write(
            "b.json",
            json.dumps(
                dict(
                    run,
                    higher_is_better={"requests_per_second": 490},
                    lower_is_better={"p95_ms": 17, "rss_mib": 101},
                )
            ),
        )
        metrics = self.review("--benchmark", a, b, expected=1)["benchmark"]
        self.assertTrue(metrics["requests_per_second"]["regression"])
        self.assertFalse(metrics["p95_ms"]["regression"])
        self.assertFalse(metrics["rss_mib"]["regression"])
        self.review("--benchmark", a, b, "--tolerance", "2")
        self.write("b.json", json.dumps(dict(run, lower_is_better={"p95_ms": 24, "rss_mib": 100})))
        self.assertTrue(self.review("--benchmark", a, b, expected=1)["benchmark"]["p95_ms"]["regression"])

    def test_benchmark_rejects_incomparable_runs(self):
        run = dict(workload={"input": "demo"}, lower_is_better={"duration_ms": 40})
        a = self.write("a.json", json.dumps(run))
        for change in [
            dict(workload={"input": "other"}),
            dict(workload={}),
            dict(traced=True),
            dict(lower_is_better={}),
            dict(lower_is_better={"seconds": 1}),
            dict(higher_is_better={"duration_ms": 30}),
            dict(lower_is_better={}, higher_is_better={"duration_ms": 30}),
            *(dict(lower_is_better={"duration_ms": v}) for v in (float("nan"), -1, False, "1")),
        ]:
            b = self.write("b.json", json.dumps(dict(run, **change)))
            self.review("--benchmark", a, b, expected=2)
        b = self.write("b.json", json.dumps(dict(run, lower_is_better={"duration_ms": 0})))
        self.review("--benchmark", a, b)
        self.review("--benchmark", b, a, expected=2)

    def test_invalid_inputs_do_not_yield_a_pass(self):
        self.review("--base", "unknown-reference", expected=2)
        self.write("bad.py", "if (\n")
        self.review(expected=2)
