"""Configuration loading and runtime path resolution."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path

from .util import N1Error


DEFAULTS = {
    "baseBranch": "main",
    "delivery": "local",
    "worktreeRoot": "worktrees",
    "checks": [],
    "sensitivePatterns": [
        "auth/**",
        "**/auth/**",
        "secrets/**",
        "**/secrets/**",
        "**/*.pem",
        "**/*.key",
        "migrations/**",
        "**/migrations/**",
        ".github/workflows/**",
        "infra/**",
        "**/infra/**",
    ],
    "models": {
        "coordinator": "opencode/deepseek-v4.1-flash-free#high",
        "planner": "opencode/muse-ember-1.1-free#high",
        "reviewer": "opencode/subq-savant-1.4-free#high",
        "mechanical": "arc-gpu/qwen2.5-coder-7b-instruct-q4_k_m#high",
        "standard": "opencode/deepseek-v4.1-flash-free#high",
        "high-risk": "opencode/deepseek-v4.1-flash-free#max",
        "away": "opencode/nemotron-3.5-super-vl-free#xhigh",
    },
    "requireReview": {
        "highRisk": True,
        "githubPr": True,
        "away": False,
    },
    "validation": {
        "timeoutSeconds": 600,
        "outputTailChars": 8000,
        "affectedNxCommand": "",
    },
}


def deep_merge(base, override):
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


class Config:
    """Resolved configuration plus the runtime store locations."""

    def __init__(self, home=None, runtime=None, config_path=None):
        self.home = Path(
            home or os.environ.get("N1_HOME") or _repo_root()
        ).expanduser().resolve()
        self.runtime = Path(
            runtime or os.environ.get("N1_RUNTIME") or (self.home / "runtime")
        ).expanduser().resolve()

        configured = config_path or os.environ.get("N1_CONFIG")
        if configured:
            self.config_path = Path(configured).expanduser().resolve()
        else:
            self.config_path = self.home / "config" / "number-one.json"

        raw: dict = {}
        if self.config_path.exists():
            try:
                raw = json.loads(self.config_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError) as exc:
                raise N1Error(f"invalid configuration at {self.config_path}: {exc}")
            if not isinstance(raw, dict):
                raise N1Error(f"{self.config_path} must contain a JSON object")

        self.data = deep_merge(DEFAULTS, raw)
        worktree_root = Path(str(self.data["worktreeRoot"])).expanduser()
        if not worktree_root.is_absolute():
            worktree_root = self.runtime / worktree_root
        self.worktrees_root = worktree_root.resolve()

    def get(self, key, default=None):
        return self.data.get(key, default)

    @property
    def projects_file(self) -> Path:
        return self.runtime / "projects.json"

    @property
    def tasks_dir(self) -> Path:
        return self.runtime / "tasks"

    @property
    def metrics_file(self) -> Path:
        return self.runtime / "metrics" / "events.jsonl"

    def task_dir(self, task_id: str) -> Path:
        return self.tasks_dir / task_id
