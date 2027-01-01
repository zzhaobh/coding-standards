"""Run the installed entry point against disposable repositories containing synthetic Python."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILLS = Path(__file__).resolve().parents[1] / "skills"
TOOL = SKILLS / "engineering-review/scripts/review.py"
POLICY = SKILLS / "titaninfra-architecture-review/boundaries.toml"


def decisions(count):
    return "def decide(x):\n" + "".join(f"    if x == {n}:\n        return {n}\n" for n in range(count))


class ReviewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
        self.git("init", "-q")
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
        self.review("--since", saved, "--policy", POLICY, expected=2)

    def test_literal_dynamic_import_and_project_boundaries(self):
        self.write(
            "titaninfra/data/source.py",
            "import importlib\ndef load():\n    return importlib.import_module('titaninfra.rl.vision')\n",
        )
        self.write(
            "titaninfra/models/model_x/kernels.py",
            "from titaninfra.config import GRPOConfig as Alg\ncfg = Alg()\n",
        )
        self.write("titaninfra/engine/step.py", "from internal.scripts.train import run\nrun()\n")
        self.write("titaninfra/checkpointing/save.py", "from ..engine.step import save\nsave()\n")
        self.write(
            "titaninfra/models/model_y/weights.py", "from titaninfra.trainer import execute\nexecute()\n"
        )
        self.write(
            "titaninfra/models/model_y/routing.py", "from ..model_x.utils import _prepare as run\nrun()\n"
        )
        self.assertFalse(self.review()["boundaries"])
        found = self.review("--policy", POLICY, expected=1)["boundaries"]
        self.assertEqual(sorted(x["rule"] for x in found), [f"ARCH0{i}" for i in range(1, 7)])

    def test_cycles_including_lazy_imports_but_separating_types(self):
        self.write(
            "titaninfra/a.py",
            "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from . import c as c\n\ndef start():\n    from . import b\n    return b\n",
        )
        self.write("titaninfra/b.py", "from . import a as a\n")
        self.write("titaninfra/c.py", "from . import b as b\n")
        graph = self.review("--full", "--policy", POLICY)["graph"]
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

    def test_moved_support_code_counted_once(self):
        folder = "internal/scripts/gpu_tests/rl/"
        old = self.write(folder + "support.py", "v = 7\n")
        self.write(folder + "demo.py", "from .support import v\nprint(v)\n")
        self.write("tests/test_demo.py", "from internal.scripts.gpu_tests.rl import demo as demo\n")
        self.commit()
        old.rename(old.parent.parent / "support.py")
        self.write(folder + "demo.py", "from ..support import v\nprint(v)\n")
        graph = self.review("--full", "--policy", POLICY)["graph"]
        self.assertEqual(graph["acceptance"]["after"]["files"], 1)
        self.assertEqual(graph["combined"]["before"]["lines"], graph["combined"]["after"]["lines"])
        self.assertEqual(graph["combined"]["after"]["files"], 3)
        self.assertEqual((graph["added_internal"], graph["removed_internal"]), (1, 1))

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

    def test_invalid_inputs_do_not_yield_a_pass(self):
        self.review("--base", "unknown-reference", expected=2)
        self.write("bad.py", "if (\n")
        self.review(expected=2)
