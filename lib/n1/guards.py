"""Executable write guards, including away-team sandboxes and drift checks."""

from __future__ import annotations

from pathlib import Path

from . import gitops
from .metrics import append_event
from .projects import ProjectStore
from .store import read_json, write_json_atomic
from .tasks import load_task, task_event
from .util import N1Error, actor, match_path, now_iso, normalize_relpath


def authorize_sandbox(config, task_id: str, paths) -> dict:
    task = load_task(config, task_id)
    if task["type"] != "away":
        raise N1Error("sandbox authorization applies to away-team tasks only", 2)
    worktree = Path(task["worktree"])
    if not worktree.exists():
        raise N1Error("task worktree is missing; run n1 task recover", 2)

    normalized = [normalize_relpath(path) for path in (paths or [])]
    if not normalized:
        raise N1Error("at least one sandbox path is required")
    outside = [
        path for path in normalized if not match_path(path, task["targets"])
    ]
    if outside:
        raise N1Error(
            "sandbox paths must stay inside the assigned targets: "
            + ", ".join(outside),
            2,
        )
    if gitops.is_dirty(worktree):
        raise N1Error(
            "sandbox authorization requires a clean worktree so the baseline is pinned",
            2,
        )

    baseline = gitops.head_commit(worktree)
    sandbox = {
        "task": task_id,
        "authorized": True,
        "paths": normalized,
        "baseline_commit": baseline,
        "branch": gitops.current_branch(worktree),
        "authorized_at": now_iso(),
        "authorized_by": actor(),
    }
    write_json_atomic(config.task_dir(task_id) / "sandbox.json", sandbox)
    task_event(config, task_id, "sandbox_authorization", sandbox)
    append_event(
        config,
        "sandbox_authorization",
        task_id=task_id,
        project=task["project"],
        data=sandbox,
        event_id=f"sandbox:{task_id}",
    )
    return sandbox


def check_write(config, task_id: str, path: str) -> tuple[bool, str]:
    task = load_task(config, task_id)
    path = normalize_relpath(path)
    project = ProjectStore(config).get(task["project"])
    worktree = Path(task["worktree"])

    def deny(reason: str):
        append_event(
            config,
            "guard_denied",
            task_id=task_id,
            project=task["project"],
            data={"path": path, "reason": reason},
        )
        return False, reason

    if not match_path(path, task["targets"]):
        return deny("path is outside the assigned task targets")
    if not worktree.exists():
        return deny("task worktree is missing")
    actual_branch = gitops.current_branch(worktree)
    if actual_branch != task["branch"]:
        return deny(
            f"worktree is on branch {actual_branch}, expected {task['branch']}"
        )

    if task["type"] == "away":
        sandbox = read_json(config.task_dir(task_id) / "sandbox.json")
        if not sandbox or not sandbox.get("authorized"):
            return deny(
                "away-team investigations are read-only; authorize a sandbox first"
            )
        if not match_path(path, sandbox.get("paths", [])):
            return deny("path is outside the authorized sandbox paths")
        baseline = sandbox.get("baseline_commit", "")
        head = gitops.head_commit(worktree)
        if head != baseline and not gitops.is_ancestor(
            project["path"], baseline, head
        ):
            return deny(
                "sandbox drift: the pinned baseline is no longer an ancestor of HEAD"
            )
    return True, "allowed"
