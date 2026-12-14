from __future__ import annotations

import unittest

from helpers import N1TestCase


class ProjectTests(N1TestCase):
    def test_register_and_list(self):
        self.add_project()
        result = self.ok("project", "list", "--json")
        projects = __import__("json").loads(result.stdout)
        self.assertEqual(len(projects), 1)
        self.assertEqual(projects[0]["name"], "demo")
        self.assertEqual(projects[0]["baseBranch"], "main")

    def test_duplicate_name_and_path_rejected(self):
        self.add_project()
        self.fails(
            "project",
            "add",
            "demo",
            "--path",
            str(self.project_path),
            "--base",
            "main",
        )
        second = self.root / "second"
        second.mkdir()
        self.git(second, "init", "-b", "main")
        self.fails(
            "project",
            "add",
            "other",
            "--path",
            str(self.project_path),
            "--base",
            "main",
        )

    def test_missing_base_branch_rejected(self):
        result = self.fails(
            "project",
            "add",
            "demo",
            "--path",
            str(self.project_path),
            "--base",
            "does-not-exist",
        )
        self.assertIn("base branch", result.stderr)

    def test_unknown_project_rejected(self):
        result = self.fails(
            "task",
            "new",
            "--project",
            "missing",
            "--title",
            "x",
            "--target",
            "README.md",
            "--accept",
            "x",
        )
        self.assertIn("unknown project", result.stderr)

    def test_non_git_path_rejected(self):
        plain = self.root / "plain"
        plain.mkdir()
        result = self.fails(
            "project", "add", "plain", "--path", str(plain), "--base", "main"
        )
        self.assertIn("not a Git repository", result.stderr)


if __name__ == "__main__":
    unittest.main()
