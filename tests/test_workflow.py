from __future__ import annotations

import json
import unittest
from pathlib import Path

from helpers import N1TestCase


class WorkflowTests(N1TestCase):
    def _ready_task(self, *extra, task_type="engage"):
        self.add_project()
        task = self.new_task(task_type=task_type, *extra)
        self.ok("task", "start", task["id"])
        self.commit_file(task["worktree"], "README.md", "changed\n", "implement")
        return task

    def test_happy_path_validate_finish_deliver(self):
        task = self._ready_task()
        validated = self.ok("validate", task["id"])
        self.assertIn("passed=True", validated.stdout)
        evidence = json.loads(
            (self.runtime / "tasks" / task["id"] / "validation.json").read_text()
        )
        self.assertTrue(evidence["passed"])
        self.assertTrue(evidence["local_completion_ready"])
        self.assertTrue(evidence["merge_ready"])

        finished = self.ok("task", "finish", task["id"], "implemented the change")
        self.assertIn("done: implemented the change", finished.stdout)
        task_after = self.only_task()
        self.assertEqual(task_after["status"], "done")

        delivered = self.ok("deliver", task["id"], "--approve")
        self.assertIn("local", delivered.stdout)
        delivery = json.loads(
            (self.runtime / "tasks" / task["id"] / "delivery.json").read_text()
        )
        self.assertEqual(delivery["mode"], "local")

        summary = json.loads(self.ok("metrics", "summary", "--json").stdout)
        self.assertEqual(summary["by_event"]["dispatch"], 1)
        self.assertEqual(summary["by_event"]["validation"], 1)
        self.assertEqual(summary["by_event"]["acceptance"], 1)
        self.assertEqual(summary["by_event"]["delivery"], 1)
        self.assertEqual(summary["usage"]["unknown_events"], summary["events"])

    def test_finish_fails_without_validation(self):
        task = self._ready_task()
        result = self.fails("task", "finish", task["id"], "done", code=2)
        self.assertIn("no validation evidence", result.stderr)

    def test_stale_validation_blocks_finish(self):
        task = self._ready_task()
        self.ok("validate", task["id"])
        self.commit_file(task["worktree"], "README.md", "second\n", "second commit")
        result = self.fails("task", "finish", task["id"], "done", code=2)
        self.assertIn("re-run n1 validate", result.stderr)

    def test_no_checks_fails_closed(self):
        self.write_config({"checks": []})
        task = self._ready_task()
        result = self.fails("validate", task["id"], code=2)
        self.assertIn("no checks configured", result.stderr)
        evidence = json.loads(
            (self.runtime / "tasks" / task["id"] / "validation.json").read_text()
        )
        self.assertFalse(evidence["passed"])
        self.fails("task", "finish", task["id"], "done", code=2)

    def test_review_gate_for_github_pr_delivery(self):
        task = self._ready_task("--delivery", "github-pr")
        self.ok("validate", task["id"])
        self.assertTrue(self.only_task()["requires_review"])

        result = self.fails("task", "finish", task["id"], "done", code=2)
        self.assertIn("review", result.stderr)
        same_owner = self.fails(
            "review", task["id"], "--reviewer", "owner", "--approve", code=2
        )
        self.assertIn("independent", same_owner.stderr)
        self.ok("review", task["id"], "--reviewer", "mitch", "--approve")
        self.ok("task", "finish", task["id"], "reviewed and done")

    def test_escalation_preserves_planned_route(self):
        self.add_project()
        task = self.new_task()
        self.assertEqual(task["route"]["tier"], "mechanical")
        self.ok(
            "task",
            "escalate",
            task["id"],
            "--tier",
            "high-risk",
            "--justification",
            "release-affecting behavior discovered",
        )
        updated = self.only_task()
        self.assertEqual(updated["route"]["tier"], "high-risk")
        self.assertFalse(updated["route"]["planned"])
        self.assertEqual(updated["planned_route"]["tier"], "mechanical")
        self.assertEqual(len(updated["route_history"]), 1)
        self.assertTrue(updated["requires_review"])

        summary = json.loads(self.ok("metrics", "summary", "--json").stdout)
        self.assertEqual(summary["by_event"]["escalation"], 1)

    def test_correction_records_metric(self):
        self.add_project()
        task = self.new_task()
        self.ok("task", "note", task["id"], "fixed a flaky expectation")
        summary = json.loads(self.ok("metrics", "summary", "--json").stdout)
        self.assertEqual(summary["by_event"]["correction"], 1)


if __name__ == "__main__":
    unittest.main()
