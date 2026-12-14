"""Candidate-bound validation and independent review evidence."""

from __future__ import annotations

import hashlib
import json
import subprocess
import time
from pathlib import Path

from . import gitops
from .checks import resolve_checks
from .metrics import append_event
from .projects import ProjectStore
from .store import read_json, write_json_atomic
from .tasks import load_task, task_event
from .util import N1Error, actor, now_iso, run_command, truncate


def _check_worktree(config, task: dict) -> Path:
    project = ProjectStore(config).get(task["project"])
    worktree = Path(task["worktree"])
    if not worktree.exists():
        raise N1Error("task worktree is missing; run n1 task recover", 2)
    if not gitops.is_registered_worktree(project["path"], worktree):
        raise N1Error(
            "task path is not a registered worktree of the project; failing closed", 2
        )
    top = gitops.run_git(worktree, ["rev-parse", "--show-toplevel"], check=False)
    if top.returncode != 0 or Path(top.stdout.strip()).resolve() != worktree.resolve():
        raise N1Error("validation must run in the assigned task worktree", 2)
    return worktree


def validate_task(config, task_id: str) -> dict:
    task = load_task(config, task_id)
    project = ProjectStore(config).get(task["project"])
    worktree = _check_worktree(config, task)

    if task["type"] == "away":
        sandbox = read_json(config.task_dir(task_id) / "sandbox.json")
        if not sandbox or not sandbox.get("authorized"):
            raise N1Error(
                "away-team tasks are read-only; authorize a per-task sandbox first", 2
            )

    checks = resolve_checks(config, task, project)
    validation_settings = config.get("validation", {})
    affected_nx = str(validation_settings.get("affectedNxCommand") or "").strip()
    if affected_nx:
        checks = checks + [
            {
                "name": "affected-nx",
                "command": affected_nx.replace("{targets}", " ".join(task["targets"])),
                "full_suite": False,
            }
        ]
    timeout = int(validation_settings.get("timeoutSeconds", 600))
    output_limit = int(validation_settings.get("outputTailChars", 8000))

    commit = gitops.head_commit(worktree)
    dirty = gitops.is_dirty(worktree)
    started_at = now_iso()
    clock = time.monotonic()
    results: list[dict] = []
    reason = ""

    if not checks:
        reason = "no checks configured; validation fails closed"

    for check in checks:
        check_clock = time.monotonic()
        timed_out = False
        try:
            process = run_command(check["command"], worktree, timeout)
            exit_code = process.returncode
            output = (process.stdout or "") + (process.stderr or "")
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            exit_code = 124
            stdout = exc.stdout or ""
            stderr = exc.stderr or ""
            if isinstance(stdout, bytes):
                stdout = stdout.decode("utf-8", "replace")
            if isinstance(stderr, bytes):
                stderr = stderr.decode("utf-8", "replace")
            output = f"{stdout}{stderr}\n[timed out after {timeout}s]"
        results.append(
            {
                "name": check["name"],
                "command": check["command"],
                "full_suite": bool(check["full_suite"]),
                "exit_code": exit_code,
                "passed": exit_code == 0,
                "timed_out": timed_out,
                "duration_seconds": round(time.monotonic() - check_clock, 3),
                "output_tail": truncate(output.strip(), output_limit),
            }
        )

    after_commit = gitops.head_commit(worktree)
    after_dirty = gitops.is_dirty(worktree)
    if after_commit != commit:
        reason = reason or "checks changed HEAD; validation evidence is not candidate-bound"

    passed = bool(checks) and not reason and all(
        check["passed"] for check in results
    )
    full_suite_configured = any(check["full_suite"] for check in checks)
    full_suite_passed = full_suite_configured and all(
        result["passed"]
        for check, result in zip(checks, results)
        if check["full_suite"]
    )
    local_completion_ready = passed and not after_dirty and after_commit == commit
    merge_ready = local_completion_ready and full_suite_passed
    checks_sha = hashlib.sha256(
        json.dumps(checks, sort_keys=True).encode("utf-8")
    ).hexdigest()

    evidence = {
        "task": task_id,
        "project": task["project"],
        "branch": gitops.current_branch(worktree),
        "commit": commit,
        "head_after_checks": after_commit,
        "dirty": after_dirty,
        "checks_sha256": checks_sha,
        "checks": results,
        "passed": passed,
        "local_completion_ready": local_completion_ready,
        "merge_ready": merge_ready,
        "full_suite_configured": full_suite_configured,
        "reason": reason,
        "started_at": started_at,
        "finished_at": now_iso(),
        "duration_seconds": round(time.monotonic() - clock, 3),
        "validated_by": actor(),
    }
    write_json_atomic(config.task_dir(task_id) / "validation.json", evidence)
    task_event(
        config,
        task_id,
        "validation",
        {
            "commit": commit,
            "passed": passed,
            "local_completion_ready": local_completion_ready,
            "merge_ready": merge_ready,
            "reason": reason,
        },
    )
    append_event(
        config,
        "validation",
        task_id=task_id,
        project=task["project"],
        data={
            "commit": commit,
            "passed": passed,
            "local_completion_ready": local_completion_ready,
            "merge_ready": merge_ready,
            "checks": len(results),
            "reason": reason,
            "duration_seconds": evidence["duration_seconds"],
        },
    )
    if not checks:
        raise N1Error("validation failed closed: no checks configured", 2)
    return evidence


def record_review(
    config, task_id: str, reviewer: str, approved: bool, note: str = ""
) -> dict:
    task = load_task(config, task_id)
    reviewer = str(reviewer).strip()
    if not reviewer:
        raise N1Error("a reviewer identity is required")
    if reviewer == task.get("owner"):
        raise N1Error(
            "independent review requires a reviewer different from the task owner", 2
        )
    worktree = _check_worktree(config, task)
    commit = gitops.head_commit(worktree)
    review = {
        "task": task_id,
        "reviewer": reviewer,
        "approved": bool(approved),
        "note": str(note).strip(),
        "commit": commit,
        "reviewed_at": now_iso(),
    }
    write_json_atomic(config.task_dir(task_id) / "review.json", review)
    task_event(
        config,
        task_id,
        "review",
        {"reviewer": reviewer, "approved": bool(approved), "commit": commit},
    )
    append_event(
        config,
        "review",
        task_id=task_id,
        project=task["project"],
        data={
            "reviewer": reviewer,
            "approved": bool(approved),
            "commit": commit,
            "note": review["note"],
        },
        event_id=f"review:{task_id}:{commit}:{reviewer}",
    )
    return review
