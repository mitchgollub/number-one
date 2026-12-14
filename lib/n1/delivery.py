"""Delivery and guarded cleanup."""

from __future__ import annotations

import shlex
import shutil
import subprocess
from pathlib import Path

from . import gitops
from .metrics import append_event
from .projects import ProjectStore
from .store import read_json, write_json_atomic
from .tasks import load_task, task_event
from .util import N1Error, now_iso


def _delivery_evidence(config, task: dict) -> dict:
    worktree = Path(task["worktree"])
    if not worktree.exists():
        raise N1Error("task worktree is missing; run n1 task recover", 2)
    if task["status"] != "done":
        raise N1Error("deliver only completed tasks; run n1 task finish first", 2)
    validation = read_json(config.task_dir(task["id"]) / "validation.json")
    if not validation or not validation.get("local_completion_ready"):
        raise N1Error("delivery requires passing candidate-bound validation", 2)
    head = gitops.head_commit(worktree)
    if validation.get("commit") != head:
        raise N1Error("validation is stale for the current HEAD; re-run n1 validate", 2)
    if gitops.is_dirty(worktree):
        raise N1Error("worktree is dirty; commit or discard changes before delivery", 2)
    if task.get("ticket"):
        ticket = read_json(config.task_dir(task["id"]) / "ticket.json")
        if not ticket or ticket.get("intake") != "complete":
            raise N1Error(
                "ticket intake is incomplete; run n1 ticket intake before delivery", 2
            )
        if not ticket.get("verified"):
            raise N1Error(
                "ticket acceptance verification is required; "
                "run n1 ticket verify --approve",
                2,
            )
    return validation


def deliver_task(config, task_id: str, approve=False, dry_run=False) -> dict:
    task = load_task(config, task_id)
    project = ProjectStore(config).get(task["project"])
    worktree = Path(task["worktree"])
    validation = _delivery_evidence(config, task)
    mode = task["delivery"]
    commit = gitops.head_commit(worktree)

    if mode == "local":
        if not approve and not dry_run:
            raise N1Error("delivery requires explicit approval: pass --approve", 2)
        record = {
            "task": task_id,
            "mode": "local",
            "branch": task["branch"],
            "commit": commit,
            "delivered_at": now_iso(),
            "delivery": "local-only; branch preserved in the project repository",
        }
        if dry_run:
            return record
        write_json_atomic(config.task_dir(task_id) / "delivery.json", record)
        task_event(config, task_id, "delivery", record)
        append_event(
            config,
            "delivery",
            task_id=task_id,
            project=task["project"],
            data={
                "mode": "local",
                "branch": task["branch"],
                "commit": commit,
            },
            event_id=f"delivery:{task_id}:{commit}:local",
        )
        return record

    if not validation.get("merge_ready"):
        raise N1Error(
            "github-pr delivery requires exact-head full-suite merge readiness; "
            "run the full-suite check on a clean worktree",
            2,
        )
    if not gitops.remote_exists(project["path"]):
        raise N1Error("project has no 'origin' remote for github-pr delivery", 2)
    if shutil.which("gh") is None:
        raise N1Error("gh CLI is not installed; install it or use local delivery", 2)
    if not approve and not dry_run:
        raise N1Error(
            "github-pr delivery mutates an external system; pass --approve", 2
        )

    push_command = ["git", "-C", str(worktree), "push", "-u", "origin", task["branch"]]
    pr_command = [
        "gh",
        "pr",
        "create",
        "--base",
        task["base_branch"],
        "--head",
        task["branch"],
        "--title",
        f"{task['title']} ({task['id']})",
        "--body",
        (
            f"Number One task: {task['id']}\n\n"
            f"Acceptance criteria:\n"
            + "\n".join(f"- {item}" for item in task["acceptance"])
            + f"\n\nValidation commit: {commit}\n"
        ),
    ]

    if dry_run:
        return {
            "task": task_id,
            "mode": "github-pr",
            "dry_run": True,
            "commit": commit,
            "commands": [
                shlex.join(push_command),
                shlex.join(pr_command),
            ],
        }

    if not gitops.has_upstream(worktree, task["branch"]):
        pushed = subprocess.run(
            push_command, capture_output=True, text=True, cwd=str(worktree)
        )
        if pushed.returncode != 0:
            raise N1Error(
                "git push failed: " + (pushed.stderr.strip() or pushed.stdout.strip())
            )

    created = subprocess.run(
        pr_command, capture_output=True, text=True, cwd=str(worktree)
    )
    if created.returncode != 0:
        raise N1Error(
            "gh pr create failed: " + (created.stderr.strip() or created.stdout.strip())
        )

    record = {
        "task": task_id,
        "mode": "github-pr",
        "branch": task["branch"],
        "commit": commit,
        "url": created.stdout.strip(),
        "delivered_at": now_iso(),
    }
    write_json_atomic(config.task_dir(task_id) / "delivery.json", record)
    task_event(config, task_id, "delivery", record)
    append_event(
        config,
        "delivery",
        task_id=task_id,
        project=task["project"],
        data={
            "mode": "github-pr",
            "branch": task["branch"],
            "commit": commit,
            "url": record["url"],
        },
        event_id=f"delivery:{task_id}:{commit}:github-pr",
    )
    return record


def cleanup_task(config, task_id: str, approve_destructive=False) -> dict:
    if not approve_destructive:
        raise N1Error(
            "cleanup is destructive; pass --approve-destructive to continue", 2
        )
    task = load_task(config, task_id)
    project = ProjectStore(config).get(task["project"])
    if task["status"] != "done":
        raise N1Error("only completed tasks can be cleaned up", 2)
    worktree = Path(task["worktree"])

    if worktree.exists() and gitops.is_dirty(worktree):
        raise N1Error(
            "worktree has uncommitted work; preserve or commit it before cleanup", 2
        )

    branch_exists = gitops.branch_exists(project["path"], task["branch"])
    if branch_exists and not gitops.branch_merged(
        project["path"], task["branch"], task["base_branch"]
    ):
        ahead = gitops.commit_count(
            project["path"], task["base_branch"], task["branch"]
        )
        raise N1Error(
            f"branch {task['branch']} has {ahead} unmerged commit(s); "
            "preserve unmerged work and merge it first",
            2,
        )

    if worktree.exists():
        if not gitops.is_registered_worktree(project["path"], worktree):
            raise N1Error(
                f"{worktree} is not a registered worktree; refusing to delete it", 2
            )
        gitops.worktree_remove(project["path"], worktree)
    if branch_exists:
        gitops.run_git(project["path"], ["branch", "-d", task["branch"]])

    record = {
        "task": task_id,
        "branch": task["branch"],
        "worktree": str(worktree),
        "cleaned_at": now_iso(),
    }
    write_json_atomic(config.task_dir(task_id) / "cleanup.json", record)
    task_event(config, task_id, "cleanup", record)
    append_event(
        config,
        "cleanup",
        task_id=task_id,
        project=task["project"],
        data=record,
        event_id=f"cleanup:{task_id}",
    )
    return record
