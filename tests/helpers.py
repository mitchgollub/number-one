from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "bin" / "n1"


class N1TestCase(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.runtime = self.root / "runtime"
        self.config_path = self.home / "config.json"
        self.project_path = self.root / "project"
        self.project_path.mkdir()

        self.git(self.project_path, "init", "-b", "main")
        self.git(self.project_path, "config", "user.email", "test@example.com")
        self.git(self.project_path, "config", "user.name", "Test")
        self.write("README.md", "initial\n")
        self.git(self.project_path, "add", ".")
        self.git(self.project_path, "commit", "-m", "initial")

        self.write_config(
            {
                "checks": [
                    {"name": "sanity", "command": "test -f README.md"},
                    {"name": "full-suite", "command": "true", "full_suite": True},
                ]
            }
        )

    # -- files -----------------------------------------------------------------

    def write(self, relative: str, content: str) -> Path:
        path = self.project_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def write_config(self, data: dict):
        self.config_path.write_text(json.dumps(data), encoding="utf-8")

    def commit_project(self, relative: str, content: str, message: str):
        self.write(relative, content)
        self.git(self.project_path, "add", ".")
        self.git(self.project_path, "commit", "-m", message)

    def commit_file(self, worktree, relative: str, content: str, message: str):
        path = Path(worktree) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        self.git(worktree, "add", ".")
        self.git(worktree, "commit", "-m", message)

    # -- processes -------------------------------------------------------------

    def git(self, cwd, *args):
        return subprocess.run(
            ["git", "-C", str(cwd), *args],
            check=True,
            capture_output=True,
            text=True,
        )

    def n1(self, *args, env=None):
        environment = os.environ.copy()
        environment.update(
            {
                "N1_CONFIG": str(self.config_path),
                "N1_RUNTIME": str(self.runtime),
                "N1_ACTOR": "owner",
            }
        )
        if env:
            environment.update(env)
        return subprocess.run(
            [str(BIN), *args],
            capture_output=True,
            text=True,
            env=environment,
        )

    def ok(self, *args, env=None):
        result = self.n1(*args, env=env)
        self.assertEqual(
            result.returncode,
            0,
            msg=f"command failed: {' '.join(args)}\nstdout={result.stdout}\nstderr={result.stderr}",
        )
        return result

    def fails(self, *args, code=None, env=None):
        result = self.n1(*args, env=env)
        self.assertNotEqual(
            result.returncode,
            0,
            msg=f"command unexpectedly succeeded: {' '.join(args)}\nstdout={result.stdout}",
        )
        if code is not None:
            self.assertEqual(
                result.returncode,
                code,
                msg=f"wrong exit code\nstdout={result.stdout}\nstderr={result.stderr}",
            )
        return result

    # -- fixtures --------------------------------------------------------------

    def add_project(self, name="demo", *extra):
        return self.ok(
            "project",
            "add",
            name,
            "--path",
            str(self.project_path),
            "--base",
            "main",
            *extra,
        )

    def task_list(self, project="demo"):
        result = self.ok("task", "list", "--project", project, "--json")
        return json.loads(result.stdout)

    def only_task(self):
        items = self.task_list()
        self.assertEqual(len(items), 1, msg=f"expected one task, got {items}")
        return items[0]

    def new_task(
        self,
        *extra,
        title="Test task",
        task_type="engage",
        targets=("README.md",),
        acceptance=("it works",),
        project="demo",
    ):
        args = [
            "task",
            "new",
            "--project",
            project,
            "--title",
            title,
            "--type",
            task_type,
        ]
        for target in targets:
            args += ["--target", target]
        for item in acceptance:
            args += ["--accept", item]
        args += list(extra)
        self.ok(*args)
        return self.only_task()
