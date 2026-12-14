from __future__ import annotations

import json
import unittest

from helpers import N1TestCase


class TicketTests(N1TestCase):
    def test_ticket_parsing_github_and_ado(self):
        self.add_project()
        self.ok(
            "task",
            "new",
            "--project",
            "demo",
            "--title",
            "First task",
            "--target",
            "README.md",
            "--accept",
            "it works",
            "--ticket",
            "github:42",
        )
        self.ok(
            "task",
            "new",
            "--project",
            "demo",
            "--title",
            "Second task",
            "--target",
            "README.md",
            "--accept",
            "it works",
            "--ticket",
            "https://dev.azure.com/org/project/_workitems/edit/123",
        )
        by_title = {task["title"]: task for task in self.task_list()}
        self.assertEqual(
            by_title["First task"]["ticket"],
            {"system": "github", "id": "42", "url": ""},
        )
        ado = by_title["Second task"]["ticket"]
        self.assertEqual(ado["system"], "ado")
        self.assertEqual(ado["id"], "123")
        self.assertEqual(
            ado["url"], "https://dev.azure.com/org/project/_workitems/edit/123"
        )

    def test_invalid_ticket_reference_rejected(self):
        self.add_project()
        result = self.fails(
            "task",
            "new",
            "--project",
            "demo",
            "--title",
            "Bad ticket",
            "--target",
            "README.md",
            "--accept",
            "x",
            "--ticket",
            "not-a-ticket",
        )
        self.assertIn("ticket reference", result.stderr)
        self.assertEqual(self.task_list(), [])

    def test_ticket_gates_delivery_until_verified(self):
        self.add_project()
        task = self.new_task("--ticket", "ado:7")
        shown = json.loads(self.ok("ticket", "show", task["id"]).stdout)
        self.assertEqual(shown["intake"], "pending")
        self.assertFalse(shown["verified"])

        self.ok("task", "start", task["id"])
        self.commit_file(task["worktree"], "README.md", "changed\n", "change")
        self.ok("validate", task["id"])
        self.ok("task", "finish", task["id"], "done")

        blocked = self.fails("deliver", task["id"], "--approve", code=2)
        self.assertIn("ticket intake", blocked.stderr)

        self.ok(
            "ticket",
            "intake",
            task["id"],
            "--title",
            "Admin SSO",
            "--body",
            "Admins must use SSO.",
        )
        blocked = self.fails("deliver", task["id"], "--approve", code=2)
        self.assertIn("verification", blocked.stderr)

        self.ok("ticket", "verify", task["id"], "--approve", "--note", "UAT passed")
        verified = json.loads(self.ok("ticket", "show", task["id"]).stdout)
        self.assertTrue(verified["verified"])
        self.assertEqual(verified["verification_note"], "UAT passed")

        self.ok("deliver", task["id"], "--approve")

    def test_ticket_verify_requires_intake(self):
        self.add_project()
        task = self.new_task("--ticket", "github:5")
        result = self.fails(
            "ticket", "verify", task["id"], "--approve", code=2
        )
        self.assertIn("intake must be complete", result.stderr)

    def test_plain_ticket_id_infers_from_remote(self):
        self.git(
            self.project_path,
            "remote",
            "add",
            "origin",
            "https://github.com/example/repo.git",
        )
        self.add_project()
        task = self.new_task("--ticket", "99")
        self.assertEqual(task["ticket"]["system"], "github")
        self.assertEqual(task["ticket"]["id"], "99")


if __name__ == "__main__":
    unittest.main()
