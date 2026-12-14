from __future__ import annotations

import json
import unittest
from pathlib import Path

from helpers import N1TestCase


class AwayTeamTests(N1TestCase):
    def test_away_is_read_only_until_sandbox_authorized(self):
        self.add_project()
        task = self.new_task(task_type="away", targets=("docs/**",))

        denied = self.fails(
            "guard", "write", "--task", task["id"], "--path", "docs/findings.md",
            code=3,
        )
        self.assertIn("read-only", denied.stderr)

        self.ok(
            "sandbox",
            "authorize",
            task["id"],
            "--path",
            "docs/findings.md",
        )
        self.ok(
            "guard", "write", "--task", task["id"], "--path", "docs/findings.md"
        )
        outside_sandbox = self.fails(
            "guard", "write", "--task", task["id"], "--path", "docs/other.md",
            code=3,
        )
        self.assertIn("authorized sandbox", outside_sandbox.stderr)
        outside_targets = self.fails(
            "guard", "write", "--task", task["id"], "--path", "src/code.py",
            code=3,
        )
        self.assertIn("outside the assigned task targets", outside_targets.stderr)

    def test_sandbox_paths_must_stay_inside_targets(self):
        self.add_project()
        task = self.new_task(task_type="away", targets=("docs/**",))
        result = self.fails(
            "sandbox", "authorize", task["id"], "--path", "src/escape.py", code=2
        )
        self.assertIn("inside the assigned targets", result.stderr)

    def test_sandbox_drift_detection(self):
        self.commit_project("README.md", "second\n", "second baseline commit")
        self.add_project()
        task = self.new_task(task_type="away", targets=("docs/**",))
        self.ok(
            "sandbox", "authorize", task["id"], "--path", "docs/findings.md"
        )
        self.git(task["worktree"], "reset", "--hard", "HEAD~1")
        drifted = self.fails(
            "guard", "write", "--task", task["id"], "--path", "docs/findings.md",
            code=3,
        )
        self.assertIn("baseline is no longer an ancestor", drifted.stderr)

    def test_decision_questions(self):
        self.add_project()
        task = self.new_task(task_type="away", targets=("docs/**",))
        self.ok(
            "decision",
            "add",
            task["id"],
            "--question",
            "Which auth mode is intended?",
            "--depth",
            "2",
        )
        listed = json.loads(
            self.ok("decision", "list", task["id"], "--json").stdout
        )
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["status"], "open")
        self.assertEqual(listed[0]["depth"], 2)
        self.ok(
            "decision",
            "answer",
            task["id"],
            listed[0]["id"],
            "--answer",
            "OIDC only.",
        )
        listed = json.loads(
            self.ok("decision", "list", task["id"], "--json").stdout
        )
        self.assertEqual(listed[0]["status"], "answered")
        self.assertEqual(listed[0]["answers"][0]["answer"], "OIDC only.")

    def test_away_validation_requires_sandbox(self):
        self.add_project()
        task = self.new_task(task_type="away", targets=("docs/**",))
        self.ok("task", "start", task["id"])
        result = self.fails("validate", task["id"], code=2)
        self.assertIn("read-only", result.stderr)


if __name__ == "__main__":
    unittest.main()
