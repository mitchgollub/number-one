from __future__ import annotations

import unittest
from pathlib import Path

from helpers import N1TestCase


class InitTests(N1TestCase):
    def test_init_creates_empty_stores(self):
        result = self.ok("init")
        self.assertIn("empty", result.stdout)
        self.assertTrue((self.runtime / "tasks").is_dir())
        self.assertTrue((self.runtime / "metrics").is_dir())
        self.assertFalse((self.runtime / "projects.json").exists())
        self.assertFalse((self.runtime / "metrics" / "events.jsonl").exists())
        self.assertEqual(list((self.runtime / "tasks").iterdir()), [])

    def test_stores_are_created_lazily(self):
        self.ok("init")
        self.add_project()
        self.assertTrue((self.runtime / "projects.json").exists())
        self.assertFalse((self.runtime / "metrics" / "events.jsonl").exists())
        self.new_task()
        self.assertTrue((self.runtime / "metrics" / "events.jsonl").exists())

    def test_status_works_on_empty_runtime(self):
        result = self.ok("status")
        self.assertIn("projects: 0", result.stdout)


if __name__ == "__main__":
    unittest.main()
