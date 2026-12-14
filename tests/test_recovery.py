from __future__ import annotations

import shutil
import unittest
from pathlib import Path

from helpers import N1TestCase


class RecoveryAndCleanupTests(N1TestCase):
    def test_recover_reattaches_existing_branch(self):
        self.add_project()
        task = self.new_task()
        worktree = Path(task["worktree"])
        self.assertTrue(worktree.exists())

        shutil.rmtree(worktree)
        self.git(self.project_path, "worktree", "prune")
        self.assertFalse(worktree.exists())

        self.ok("task", "recover", task["id"])
        self.assertTrue(worktree.exists())
        branch = self.git(worktree, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        self.assertEqual(branch, task["branch"])

    def test_cleanup_requires_approval(self):
        self.add_project()
        task = self.new_task()
        self.ok("task", "start", task["id"])
        self.commit_file(task["worktree"], "README.md", "change\n", "change")
        self.ok("validate", task["id"])
        self.ok("task", "finish", task["id"], "done")
        result = self.fails("cleanup", task["id"], code=2)
        self.assertIn("approve-destructive", result.stderr)

    def test_cleanup_preserves_unmerged_then_removes_merged(self):
        self.add_project()
        task = self.new_task()
        self.ok("task", "start", task["id"])
        self.commit_file(task["worktree"], "README.md", "change\n", "change")
        self.ok("validate", task["id"])
        self.ok("task", "finish", task["id"], "done")

        result = self.fails(
            "cleanup", task["id"], "--approve-destructive", code=2
        )
        self.assertIn("unmerged", result.stderr)
        self.assertTrue(Path(task["worktree"]).exists())

        self.git(
            self.project_path,
            "merge",
            "--no-ff",
            task["branch"],
            "-m",
            "merge task",
        )
        self.ok("cleanup", task["id"], "--approve-destructive")
        self.assertFalse(Path(task["worktree"]).exists())
        branches = self.git(self.project_path, "branch", "--list").stdout
        self.assertNotIn(task["branch"], branches)


if __name__ == "__main__":
    unittest.main()
