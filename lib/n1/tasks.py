"""Task scaffolding, lifecycle, recovery, escalation, and diff inspection."""

from __future__ import annotations

import re
import uuid
from pathlib import Path

from . import gitops
from .checks import normalize_checks
from .metrics import append_event
from .projects import ProjectStore
from .routing import TIERS, model_for, requires_review, resolve_tier
from .store import append_jsonl, read_json, write_json_atomic
from .util import N1Error, actor, match_path, now_iso, normalize_relpath, slugify

TASK_ID_PATTERN = re.compile(r"^n1-[a-z0-9][a-z0-9-]*$")
TYPES = ("engage", "repair", "away")
DELIVERIES = ("local", "github-pr")
STATES = ("todo", "in-progress", "done", "blocked", "failed")
TERMINAL = ("done", "failed")


def list_tasks(config, project=None, status=None) -> list[dict]:
    tasks: list[dict] = []
    root = config.tasks_dir
    if not root.exists():
        return tasks
    for entry in sorted(root.iterdir()):
        path = entry / "task.json"
        if not path.exists():
            continue
        try:
            task = read_json(path)
        except N1Error:
            continue
        if not isinstance(task, dict):
            continue
        if project and task.get("project") != project:
            continue
        if status and task.get("status") != status:
            continue
        tasks.append(task)
    tasks.sort(key=lambda item: (item.get("createdAt", ""), item.get("id", "")))
    return tasks


def load_task(config, task_id: str) -> dict:
    task_id = str(task_id).strip()
    if not TASK_ID_PATTERN.match(task_id):
        raise N1Error(f"invalid task id: {task_id}")
    task = read_json(config.task_dir(task_id) / "task.json")
    if not isinstance(task, dict):
        raise N1Error(f"unknown task: {task_id}")
    return task


def save_task(config, task: dict):
    task["updatedAt"] = now_iso()
    write_json_atomic(config.task_dir(task["id"]) / "task.json", task)


def task_event(config, task_id: str, event: str, data=None):
    record = {
        "ts": now_iso(),
        "task": task_id,
        "event": event,
        "actor": actor(),
        "data": data or {},
    }
    append_jsonl(config.task_dir(task_id) / "events.jsonl", record, dedupe_field=None)


def _new_task_id(config, title: str) -> str:
    for _ in range(50):
        task_id = f"n1-{slugify(title)}-{uuid.uuid4().hex[:6]}"
        if not config.task_dir(task_id).exists():
            return task_id
    raise N1Error("could not allocate a unique task id")


def _brief(task: dict) -> str:
    targets = "\n".join(f"- `{target}`" for target in task["targets"])
    acceptance = "\n".join(f"- [ ] {item}" for item in task["acceptance"])
    depends = ", ".join(task["depends_on"]) or "none"
    lines = [
        f"# {task['title']}",
        "",
        f"- **Task:** `{task['id']}`",
        f"- **Project:** `{task['project']}`",
        f"- **Type:** `{task['type']}`",
        f"- **Delivery:** `{task['delivery']}`",
        f"- **Risk tier:** `{task['route']['tier']}`",
        f"- **Model route:** `{task['route']['model']}`",
        f"- **Depends on:** {depends}",
        f"- **Owner:** `{task['owner']}`",
        "",
        "## Target",
        "",
        targets,
        "",
        "## Acceptance criteria",
        "",
        acceptance,
        "",
        "## Brief",
        "",
        task.get("brief") or "_Coordinator to fill in the task brief._",
        "",
        "## Constraints",
        "",
        "- Edit only the assigned targets. Run `n1 guard write --task "
        f"{task['id']} --path <path>` before changing a file.",
        "- Work only inside the isolated worktree for this task.",
        "- Away-team tasks are read-only unless a per-task sandbox is authorized.",
        "- Record status through `n1`, ending with `done:`, `blocked:`, or `failed:`.",
        "- Do not delete or rewrite unrelated work, logs, metrics, or state.",
        "",
        "## Route rationale",
        "",
        task["route"].get("rationale", ""),
        "",
    ]
    return "\n".join(lines)


def create_task(
    config,
    project_name: str,
    title: str,
    task_type: str,
    *,
    delivery=None,
    risk="auto",
    targets=None,
    acceptance=None,
    brief=None,
    depends_on=None,
    checks=None,
    ticket=None,
) -> dict:
    project = ProjectStore(config).get(project_name)
    title = str(title).strip()
    if not title:
        raise N1Error("task title is required")
    if task_type not in TYPES:
        raise N1Error(f"task type must be one of {', '.join(TYPES)}")

    target_list = [normalize_relpath(target) for target in (targets or [])]
    if not target_list:
        raise N1Error("at least one --target is required (a precise path or glob)")

    acceptance_list = [str(item).strip() for item in (acceptance or []) if str(item).strip()]
    if not acceptance_list:
        raise N1Error("at least one --accept criterion is required")

    if risk not in ("auto",) + TIERS:
        raise N1Error(f"risk must be auto or one of {', '.join(TIERS)}")

    dependency_ids = list(dict.fromkeys(str(dep) for dep in (depends_on or [])))
    for dependency in dependency_ids:
        dependency_task = load_task(config, dependency)
        if dependency_task["project"] != project_name:
            raise N1Error(
                f"dependency {dependency} belongs to project "
                f"{dependency_task['project']}, not {project_name}"
            )
        if dependency_task["status"] == "failed":
            raise N1Error(f"dependency {dependency} has failed; fix it first")

    chosen_delivery = delivery or project.get("delivery") or config.get("delivery")
    if chosen_delivery not in DELIVERIES:
        raise N1Error("delivery must be 'local' or 'github-pr'")

    ticket_data = None
    if ticket:
        from .tickets import parse_ticket

        ticket_data = parse_ticket(ticket, project["path"])

    tier, rationale = resolve_tier(task_type, target_list, config, risk)
    model = model_for(tier, task_type, config)
    check_list = normalize_checks(checks)
    review_required = requires_review(config, tier, chosen_delivery)
    task_id = _new_task_id(config, title)
    branch = f"n1/{task_id}"
    worktree = config.worktrees_root / project_name / task_id
    base_commit = gitops.rev_parse(project["path"], project["baseBranch"])
    if not base_commit:
        raise N1Error(
            f"base branch '{project['baseBranch']}' cannot be resolved in {project['path']}"
        )

    gitops.worktree_add(project["path"], worktree, branch, project["baseBranch"])

    now = now_iso()
    route = {
        "tier": tier,
        "model": model,
        "rationale": rationale,
        "planned": True,
        "plannedAt": now,
    }
    task = {
        "id": task_id,
        "project": project_name,
        "title": title,
        "type": task_type,
        "delivery": chosen_delivery,
        "status": "todo",
        "status_message": "scaffolded",
        "status_line": "todo: scaffolded",
        "targets": target_list,
        "acceptance": acceptance_list,
        "brief": str(brief or "").strip(),
        "depends_on": dependency_ids,
        "checks": check_list,
        "ticket": ticket_data,
        "owner": actor(),
        "route": route,
        "planned_route": {
            "tier": tier,
            "model": model,
            "rationale": rationale,
        },
        "route_history": [],
        "requires_review": review_required,
        "worktree": str(worktree),
        "branch": branch,
        "base_branch": project["baseBranch"],
        "base_commit": base_commit,
        "createdAt": now,
        "updatedAt": now,
    }

    task_dir = config.task_dir(task_id)
    write_json_atomic(task_dir / "task.json", task)
    (task_dir / "brief.md").write_text(_brief(task), encoding="utf-8")
    task_event(
        config,
        task_id,
        "dispatch",
        {
            "project": project_name,
            "type": task_type,
            "delivery": chosen_delivery,
            "tier": tier,
            "model": model,
            "targets": target_list,
        },
    )
    append_event(
        config,
        "dispatch",
        task_id=task_id,
        project=project_name,
        data={
            "type": task_type,
            "delivery": chosen_delivery,
            "tier": tier,
            "model": model,
            "targets": target_list,
            "depends_on": dependency_ids,
        },
        event_id=f"dispatch:{task_id}",
    )
    return task


def create_batch(config, project_name: str, specs) -> list[dict]:
    if not isinstance(specs, list) or not specs:
        raise N1Error("batch file must contain a non-empty JSON array")
    ProjectStore(config).get(project_name)
    known = {task["id"] for task in list_tasks(config, project=project_name)}
    keys: set[str] = set()
    available = set(known)
    prepared: list[tuple[str, dict]] = []

    for index, spec in enumerate(specs):
        if not isinstance(spec, dict):
            raise N1Error(f"batch item {index + 1} must be an object")
        key = str(spec.get("key") or f"batch-{index + 1}")
        if key in keys or key in known:
            raise N1Error(f"duplicate batch key '{key}'")
        dependencies = [str(dep) for dep in spec.get("depends_on", [])]
        for dependency in dependencies:
            if dependency not in available:
                raise N1Error(
                    f"batch item '{key}' depends on '{dependency}', which must be "
                    "an existing task or an earlier batch key"
                )
        keys.add(key)
        available.add(key)
        prepared.append((key, spec))

    created: dict[str, str] = {}
    results: list[dict] = []
    for key, spec in prepared:
        dependencies = [
            dependency if dependency in known else created[dependency]
            for dependency in spec.get("depends_on", [])
        ]
        task = create_task(
            config,
            project_name=project_name,
            title=spec.get("title", ""),
            task_type=spec.get("type", "engage"),
            delivery=spec.get("delivery"),
            risk=spec.get("risk", "auto"),
            targets=spec.get("targets", []),
            acceptance=spec.get("acceptance", []),
            brief=spec.get("brief"),
            depends_on=dependencies,
            checks=spec.get("checks"),
            ticket=spec.get("ticket"),
        )
        created[key] = task["id"]
        results.append(task)
    return results


def _dependencies(config, task: dict) -> list[dict]:
    return [load_task(config, dep) for dep in task.get("depends_on", [])]


def done_gate(config, task: dict) -> str | None:
    """Return a reason when completion must fail closed, else None."""
    worktree = Path(task["worktree"])
    if not worktree.exists():
        return "task worktree is missing; run n1 task recover"
    validation = read_json(config.task_dir(task["id"]) / "validation.json")
    if not validation:
        return "no validation evidence; run n1 validate"
    if not validation.get("passed"):
        return "validation did not pass; fix the failures and re-run n1 validate"
    head = gitops.head_commit(worktree)
    if validation.get("commit") != head:
        return (
            "validation evidence is bound to commit "
            f"{validation.get('commit')} but HEAD is {head}; re-run n1 validate"
        )
    if validation.get("dirty"):
        return "validation ran against a dirty worktree; commit changes and re-run"
    if not validation.get("local_completion_ready"):
        return "local completion is not ready per validation evidence"
    if task.get("requires_review"):
        review = read_json(config.task_dir(task["id"]) / "review.json")
        if not review or not review.get("approved"):
            return "independent review approval is required"
        if review.get("commit") != head:
            return "review approval is stale; request review of the current HEAD"
        if review.get("reviewer") == task.get("owner"):
            return "review must be independent from the task owner"
    return None


def set_status(config, task_id: str, state: str, message: str) -> dict:
    if state not in STATES:
        raise N1Error(f"status must be one of {', '.join(STATES)}")
    message = str(message).strip()
    if not message:
        raise N1Error("a status message is required")

    task = load_task(config, task_id)
    current = task["status"]
    if current in TERMINAL:
        if state == current:
            raise N1Error(f"task is already {current}", 2)
        raise N1Error(
            f"task is terminal ({current}); create a new task for further work", 2
        )
    if state == "todo":
        raise N1Error("todo is only the initial state", 2)

    if state == "in-progress":
        if current not in ("todo", "blocked"):
            raise N1Error(f"cannot start a task in state {current}", 2)
        unmet = [
            dependency["id"]
            for dependency in _dependencies(config, task)
            if dependency["status"] != "done"
        ]
        if unmet:
            raise N1Error(
                "dependencies are not done: " + ", ".join(unmet), 2
            )

    if state == "done":
        if current not in ("in-progress", "blocked"):
            raise N1Error("start the task before finishing it", 2)
        reason = done_gate(config, task)
        if reason:
            raise N1Error("cannot mark done: " + reason, 2)

    task["status"] = state
    task["status_message"] = message
    task["status_line"] = f"{state}: {message}"
    save_task(config, task)
    task_event(config, task_id, "status", {"from": current, "to": state, "message": message})

    project = task["project"]
    if state == "done":
        commit = gitops.head_commit(task["worktree"])
        append_event(
            config,
            "acceptance",
            task_id=task_id,
            project=project,
            data={"message": message, "commit": commit, "tier": task["route"]["tier"]},
            event_id=f"acceptance:{task_id}",
        )
    elif state == "blocked":
        append_event(
            config,
            "blocker",
            task_id=task_id,
            project=project,
            data={"message": message},
        )
    elif state == "failed":
        append_event(
            config,
            "failure",
            task_id=task_id,
            project=project,
            data={"message": message},
        )
    return task


def start_task(config, task_id: str, message="work started") -> dict:
    return set_status(config, task_id, "in-progress", message)


def finish_task(config, task_id: str, message="completed") -> dict:
    return set_status(config, task_id, "done", message)


def block_task(config, task_id: str, message: str) -> dict:
    return set_status(config, task_id, "blocked", message)


def fail_task(config, task_id: str, message: str) -> dict:
    return set_status(config, task_id, "failed", message)


def resume_task(config, task_id: str, message="resumed") -> dict:
    return set_status(config, task_id, "in-progress", message)


def record_correction(config, task_id: str, note: str) -> dict:
    task = load_task(config, task_id)
    note = str(note).strip()
    if not note:
        raise N1Error("a correction note is required")
    task_event(config, task_id, "correction", {"note": note})
    append_event(
        config,
        "correction",
        task_id=task_id,
        project=task["project"],
        data={"note": note},
    )
    return task


def escalate_task(config, task_id: str, tier: str, justification: str) -> dict:
    if tier not in TIERS:
        raise N1Error(f"tier must be one of {', '.join(TIERS)}")
    justification = str(justification).strip()
    if not justification:
        raise N1Error("an escalation justification is required")
    task = load_task(config, task_id)
    current = task["route"]
    if current.get("tier") == tier:
        raise N1Error(f"task is already routed to {tier}", 2)

    now = now_iso()
    task.setdefault("route_history", []).append(
        {**current, "replacedAt": now}
    )
    task["route"] = {
        "tier": tier,
        "model": model_for(tier, task["type"], config),
        "rationale": "escalation",
        "planned": False,
        "escalatedAt": now,
        "justification": justification,
    }
    if tier == "high-risk" and config.get("requireReview", {}).get("highRisk", True):
        task["requires_review"] = True
    save_task(config, task)
    task_event(
        config,
        task_id,
        "escalation",
        {"from": current.get("tier"), "to": tier, "justification": justification},
    )
    append_event(
        config,
        "escalation",
        task_id=task_id,
        project=task["project"],
        data={
            "from_tier": current.get("tier"),
            "to_tier": tier,
            "planned_tier": (task.get("planned_route") or {}).get("tier"),
            "model": task["route"]["model"],
            "justification": justification,
        },
    )
    return task


def recover_task(config, task_id: str) -> tuple[dict, str]:
    task = load_task(config, task_id)
    project = ProjectStore(config).get(task["project"])
    worktree = Path(task["worktree"])

    if worktree.exists() and gitops.is_registered_worktree(project["path"], worktree):
        actual_branch = gitops.current_branch(worktree)
        if actual_branch != task["branch"]:
            raise N1Error(
                f"worktree is on branch {actual_branch}, expected {task['branch']}; "
                "refusing non-destructive recovery",
                2,
            )
        return task, "worktree already present"
    if worktree.exists():
        if worktree.is_dir() and not any(worktree.iterdir()):
            worktree.rmdir()
        else:
            raise N1Error(
                f"{worktree} exists but is not a registered worktree; "
                "refusing to modify it",
                2,
            )
    if not gitops.branch_exists(project["path"], task["branch"]):
        raise N1Error(
            f"task branch {task['branch']} is missing; recovery would risk data loss",
            2,
        )

    gitops.worktree_add_existing(project["path"], worktree, task["branch"])
    task_event(config, task_id, "recovered", {"worktree": str(worktree)})
    append_event(
        config,
        "recovery",
        task_id=task_id,
        project=task["project"],
        data={"worktree": str(worktree), "branch": task["branch"]},
    )
    return task, "worktree reattached to existing branch"


def diff_task(config, task: dict, stat=False) -> tuple[str, list[str]]:
    worktree = Path(task["worktree"])
    if not worktree.exists():
        raise N1Error("task worktree is missing; run n1 task recover", 2)
    base = task["base_branch"]
    text = gitops.diff_output(worktree, base, stat=stat)
    changed = gitops.diff_names(worktree, base)
    outside = [path for path in changed if not match_path(path, task["targets"])]
    if outside:
        text += "\nChanges outside assigned targets:\n" + "\n".join(
            f"- {path}" for path in outside
        )
    return text, outside
