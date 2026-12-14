"""Registered project registry."""

from __future__ import annotations

import re
from pathlib import Path

from . import gitops
from .checks import normalize_checks
from .store import read_json, write_json_atomic
from .util import N1Error, now_iso

NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class ProjectStore:
    def __init__(self, config):
        self.config = config

    def _load(self) -> dict:
        data = read_json(self.config.projects_file, {"projects": {}})
        if not isinstance(data, dict) or not isinstance(data.get("projects"), dict):
            raise N1Error(f"invalid project registry at {self.config.projects_file}")
        return data

    def _save(self, data: dict):
        write_json_atomic(self.config.projects_file, data)

    def list(self) -> list[dict]:
        projects = self._load()["projects"]
        return [projects[key] for key in sorted(projects)]

    def get(self, name: str) -> dict:
        project = self._load()["projects"].get(name)
        if not project:
            raise N1Error(f"unknown project '{name}'; run n1 project list")
        return project

    def add(
        self,
        name: str,
        path: str,
        base_branch: str | None = None,
        delivery: str | None = None,
        checks=None,
    ) -> dict:
        name = name.strip()
        if not NAME_PATTERN.match(name):
            raise N1Error(
                "project name must be lowercase letters, digits, and dashes"
            )

        project_path = Path(path).expanduser().resolve()
        if not project_path.is_dir():
            raise N1Error(f"project path does not exist: {project_path}")
        if not gitops.is_git_repo(project_path):
            raise N1Error(f"project path is not a Git repository: {project_path}")

        base = (base_branch or self.config.get("baseBranch") or "main").strip()
        if not base or not gitops.branch_exists(project_path, base):
            raise N1Error(f"base branch '{base}' does not exist in {project_path}")

        chosen_delivery = delivery or self.config.get("delivery") or "local"
        if chosen_delivery not in ("local", "github-pr"):
            raise N1Error("delivery must be 'local' or 'github-pr'")

        data = self._load()
        projects = data["projects"]
        if name in projects:
            raise N1Error(f"project '{name}' is already registered")
        for existing in projects.values():
            if Path(existing["path"]).resolve() == project_path:
                raise N1Error(
                    f"path already registered as project '{existing['name']}'"
                )

        now = now_iso()
        project = {
            "name": name,
            "path": str(project_path),
            "baseBranch": base,
            "delivery": chosen_delivery,
            "checks": normalize_checks(checks),
            "createdAt": now,
            "updatedAt": now,
        }
        projects[name] = project
        self._save(data)
        return project
