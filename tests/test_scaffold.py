from __future__ import annotations

import json
import unittest
from pathlib import Path

from helpers import N1TestCase


class ScaffoldTests(N1TestCase):
    def test_task_scaffolds_worktree_and_metadata(self):
        self.add_project()
        task = self.new_task(title="Touch readme")
        self.assertTrue(Path(task["worktree"]).exists())
        self.assertTrue(task["id"].startswith("n1-touch-readme-"))
        self.assertEqual(task["branch"], f"n1/{task['id']}")
        self.assertEqual(task["status"], "todo")
        self.assertEqual(task["status_line"], "todo: scaffolded")
        self.assertEqual(task["route"]["tier"], "mechanical")
        self.assertTrue(task["route"]["planned"])
        self.assertEqual(task["planned_route"]["tier"], "mechanical")
        self.assertIn("README.md", task["targets"])

        branch = self.git(self.project_path, "branch", "--list", task["branch"]).stdout
        self.assertIn(task["branch"], branch)

        task_json = self.runtime / "tasks" / task["id"] / "task.json"
        self.assertTrue(task_json.exists())
        self.assertTrue((self.runtime / "tasks" / task["id"] / "brief.md").exists())

    def test_guard_enforces_assigned_targets(self):
        self.add_project()
        task = self.new_task()
        self.ok(
            "guard", "write", "--task", task["id"], "--path", "README.md"
        )
        denied = self.fails(
            "guard", "write", "--task", task["id"], "--path", "src/other.py",
            code=3,
        )
        self.assertIn("outside the assigned task targets", denied.stderr)

    def test_guard_rejects_wrong_worktree_branch(self):
        self.add_project()
        task = self.new_task()
        self.git(task["worktree"], "checkout", "-b", "other-branch")
        denied = self.fails(
            "guard", "write", "--task", task["id"], "--path", "README.md", code=3
        )
        self.assertIn("worktree is on branch other-branch", denied.stderr)

    def test_status_lifecycle_and_prefixes(self):
        self.add_project()
        task = self.new_task()
        start = self.ok("task", "start", task["id"])
        self.assertIn("in-progress:", start.stdout)
        block = self.ok("task", "block", task["id"], "waiting on review")
        self.assertIn("blocked: waiting on review", block.stdout)
        resume = self.ok("task", "resume", task["id"])
        self.assertIn("in-progress:", resume.stdout)

    def test_batch_scaffolding_with_dependencies(self):
        self.add_project()
        batch_path = self.root / "batch.json"
        batch_path.write_text(
            json.dumps(
                {
                    "tasks": [
                        {
                            "key": "a",
                            "title": "First",
                            "type": "engage",
                            "targets": ["README.md"],
                            "acceptance": ["first done"],
                        },
                        {
                            "key": "b",
                            "title": "Second",
                            "type": "repair",
                            "targets": ["README.md"],
                            "acceptance": ["second done"],
                            "depends_on": ["a"],
                        },
                    ]
                }
            ),
            encoding="utf-8",
        )
        self.ok(
            "task", "new", "--project", "demo", "--batch", str(batch_path)
        )
        items = self.task_list()
        self.assertEqual(len(items), 2)
        first = next(item for item in items if item["title"] == "First")
        second = next(item for item in items if item["title"] == "Second")
        self.assertEqual(second["depends_on"], [first["id"]])

        blocked = self.fails("task", "start", second["id"], code=2)
        self.assertIn("dependencies are not done", blocked.stderr)

    def test_batch_rejects_forward_dependencies(self):
        self.add_project()
        batch_path = self.root / "batch.json"
        batch_path.write_text(
            json.dumps(
                [
                    {
                        "key": "a",
                        "title": "First",
                        "targets": ["README.md"],
                        "acceptance": ["a"],
                        "depends_on": ["b"],
                    },
                    {
                        "key": "b",
                        "title": "Second",
                        "targets": ["README.md"],
                        "acceptance": ["b"],
                    },
                ]
            ),
            encoding="utf-8",
        )
        result = self.fails(
            "task", "new", "--project", "demo", "--batch", str(batch_path)
        )
        self.assertIn("earlier batch key", result.stderr)
        self.assertEqual(self.task_list(), [])

    def test_diff_flags_changes_outside_targets(self):
        self.add_project()
        task = self.new_task()
        worktree = task["worktree"]
        self.commit_file(worktree, "README.md", "inside\n", "inside change")
        self.commit_file(worktree, "src/outside.py", "x = 1\n", "outside change")
        result = self.fails("task", "diff", task["id"], "--fail-on-outside", code=2)
        self.assertIn("src/outside.py", result.stdout)

    def test_unknown_task_fails(self):
        self.add_project()
        self.fails("task", "show", "n1-missing-000000")


if __name__ == "__main__":
    unittest.main()
