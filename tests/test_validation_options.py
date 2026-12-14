from __future__ import annotations

import json
import unittest

from helpers import N1TestCase


class ValidationOptionTests(N1TestCase):
    def test_affected_nx_command_is_appended(self):
        self.write_config(
            {
                "checks": [],
                "validation": {
                    "affectedNxCommand": "test -f {targets}",
                },
            }
        )
        self.add_project()
        task = self.new_task()
        self.ok("task", "start", task["id"])
        self.commit_file(task["worktree"], "README.md", "changed\n", "change")
        self.ok("validate", task["id"])
        evidence = json.loads(
            (self.runtime / "tasks" / task["id"] / "validation.json").read_text()
        )
        self.assertTrue(evidence["passed"])
        self.assertEqual(evidence["checks"][0]["name"], "affected-nx")
        self.assertEqual(evidence["checks"][0]["command"], "test -f README.md")

    def test_delivery_requires_explicit_approval(self):
        self.add_project()
        task = self.new_task()
        self.ok("task", "start", task["id"])
        self.commit_file(task["worktree"], "README.md", "changed\n", "change")
        self.ok("validate", task["id"])
        self.ok("task", "finish", task["id"], "done")
        result = self.fails("deliver", task["id"], code=2)
        self.assertIn("--approve", result.stderr)
        self.ok("deliver", task["id"], "--approve")


if __name__ == "__main__":
    unittest.main()
