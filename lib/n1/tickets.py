"""Host-aware ticket intake and acceptance verification.

Tickets are optional. When a task carries a ticket reference, delivery requires
completed intake and explicit acceptance verification. Intake can read metadata
through `gh`/`az` or be recorded manually; no live integration is required for
the framework tests.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess

from . import gitops
from .metrics import append_event
from .projects import ProjectStore
from .store import read_json, write_json_atomic
from .tasks import load_task, task_event
from .util import N1Error, actor, now_iso

GITHUB_URL = re.compile(r"github\.com/[^/\s]+/[^/\s]+/issues/(\d+)")
ADO_URL = re.compile(
    r"(?:dev\.azure\.com/[^/\s]+/[^/\s]+/_workitems/edit/"
    r"|\.visualstudio\.com/[^/\s]+/_workitems/edit/)(\d+)"
)


def parse_ticket(reference: str, project_path) -> dict:
    reference = str(reference).strip()
    if not reference:
        raise N1Error("ticket reference must not be empty")

    match = GITHUB_URL.search(reference)
    if match:
        return {"system": "github", "id": match.group(1), "url": reference}
    match = ADO_URL.search(reference)
    if match:
        return {"system": "ado", "id": match.group(1), "url": reference}

    if reference.lower().startswith("github:"):
        identifier = reference.split(":", 1)[1].strip()
        if identifier.isdigit():
            return {"system": "github", "id": identifier, "url": ""}
    if reference.lower().startswith("ado:"):
        identifier = reference.split(":", 1)[1].strip()
        if identifier.isdigit():
            return {"system": "ado", "id": identifier, "url": ""}

    if reference.isdigit():
        remote = gitops.run_git(
            project_path, ["remote", "get-url", "origin"], check=False
        ).stdout.lower()
        if "github.com" in remote:
            return {"system": "github", "id": reference, "url": ""}
        if "dev.azure.com" in remote or "visualstudio.com" in remote:
            return {"system": "ado", "id": reference, "url": ""}
        raise N1Error(
            "cannot infer the ticket host from the project remote; "
            "use github:<id> or ado:<id>"
        )

    raise N1Error(
        "ticket reference must be a GitHub issue URL, an ADO work item URL, "
        "github:<id>, ado:<id>, or a numeric id with a recognizable remote"
    )


def _ticket_path(config, task_id):
    return config.task_dir(task_id) / "ticket.json"


def get_ticket(config, task_id) -> dict:
    task = load_task(config, task_id)
    if not task.get("ticket"):
        raise N1Error(f"task {task_id} has no linked ticket", 2)
    document = read_json(_ticket_path(config, task_id))
    if not document:
        return {**task["ticket"], "intake": "pending", "verified": False}
    return document


def _fetch_with_gh(project_path, ticket_id) -> dict:
    process = subprocess.run(
        ["gh", "issue", "view", str(ticket_id), "--json", "title,body,state,url"],
        cwd=str(project_path),
        capture_output=True,
        text=True,
    )
    if process.returncode != 0:
        raise N1Error(
            "gh issue intake failed: "
            + (process.stderr.strip() or process.stdout.strip())
        )
    try:
        payload = json.loads(process.stdout)
    except json.JSONDecodeError as exc:
        raise N1Error(f"could not parse gh output: {exc}")
    return {
        "title": str(payload.get("title") or ""),
        "body": str(payload.get("body") or ""),
        "state": str(payload.get("state") or ""),
        "url": str(payload.get("url") or ""),
    }


def _fetch_with_az(project_path, ticket_id) -> dict:
    process = subprocess.run(
        [
            "az",
            "boards",
            "work-item",
            "show",
            "--id",
            str(ticket_id),
            "--output",
            "json",
        ],
        cwd=str(project_path),
        capture_output=True,
        text=True,
    )
    if process.returncode != 0:
        raise N1Error(
            "az boards intake failed: "
            + (process.stderr.strip() or process.stdout.strip())
        )
    try:
        payload = json.loads(process.stdout)
    except json.JSONDecodeError as exc:
        raise N1Error(f"could not parse az output: {exc}")
    fields = payload.get("fields") or {}
    return {
        "title": str(fields.get("System.Title") or ""),
        "body": str(fields.get("System.Description") or ""),
        "state": str(fields.get("System.State") or ""),
        "url": str(payload.get("url") or ""),
    }


def intake_ticket(
    config, task_id: str, title: str | None = None, body: str | None = None
) -> dict:
    task = load_task(config, task_id)
    ticket = task.get("ticket")
    if not ticket:
        raise N1Error(f"task {task_id} has no linked ticket", 2)
    project = ProjectStore(config).get(task["project"])

    if title is not None:
        title = title.strip()
        if not title:
            raise N1Error("manual ticket intake requires a title")
        metadata = {
            "title": title,
            "body": (body or "").strip(),
            "state": "recorded-manually",
            "url": ticket.get("url", ""),
        }
        source = "manual"
    else:
        if ticket["system"] == "github":
            if shutil.which("gh") is None:
                raise N1Error(
                    "gh is not installed; pass --title/--body for manual intake", 2
                )
            metadata = _fetch_with_gh(project["path"], ticket["id"])
        elif ticket["system"] == "ado":
            if shutil.which("az") is None:
                raise N1Error(
                    "az is not installed; pass --title/--body for manual intake", 2
                )
            metadata = _fetch_with_az(project["path"], ticket["id"])
        else:
            raise N1Error(f"unsupported ticket system: {ticket['system']}", 2)
        source = ticket["system"]

    document = {
        "task": task_id,
        "system": ticket["system"],
        "id": ticket["id"],
        "url": metadata.get("url") or ticket.get("url", ""),
        "title": metadata.get("title", ""),
        "body": metadata.get("body", ""),
        "state": metadata.get("state", ""),
        "intake": "complete",
        "intake_source": source,
        "intake_at": now_iso(),
        "intake_by": actor(),
        "verified": False,
    }
    write_json_atomic(_ticket_path(config, task_id), document)
    task_event(
        config,
        task_id,
        "ticket_intake",
        {
            "system": document["system"],
            "ticket": document["id"],
            "source": source,
        },
    )
    append_event(
        config,
        "ticket_intake",
        task_id=task_id,
        project=task["project"],
        data={
            "system": document["system"],
            "ticket": document["id"],
            "source": source,
        },
        event_id=f"ticket_intake:{task_id}",
    )
    return document


def verify_ticket(config, task_id: str, note: str = "") -> dict:
    task = load_task(config, task_id)
    document = get_ticket(config, task_id)
    if document.get("intake") != "complete":
        raise N1Error(
            "ticket intake must be complete before acceptance verification", 2
        )
    commit = ""
    worktree = task.get("worktree")
    if worktree:
        from pathlib import Path

        if Path(worktree).exists():
            commit = gitops.head_commit(worktree)
    document.update(
        {
            "verified": True,
            "verified_at": now_iso(),
            "verified_by": actor(),
            "verification_commit": commit,
            "verification_note": str(note).strip(),
        }
    )
    write_json_atomic(_ticket_path(config, task_id), document)
    task_event(
        config,
        task_id,
        "ticket_verification",
        {"ticket": document["id"], "commit": commit},
    )
    append_event(
        config,
        "ticket_verification",
        task_id=task_id,
        project=task["project"],
        data={
            "system": document["system"],
            "ticket": document["id"],
            "commit": commit,
            "note": document["verification_note"],
        },
    )
    return document
