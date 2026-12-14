"""Command-line interface for Number One."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

from . import (
    __version__,
    delivery,
    decisions,
    guards,
    metrics,
    routing,
    tasks,
    tickets,
    validation,
)
from .checks import normalize_checks
from .config import Config
from .projects import ProjectStore
from .store import read_json, read_jsonl
from .util import N1Error, format_duration, now_iso


def _checks_from_args(args) -> list[dict]:
    checks: list[dict] = []
    for index, command in enumerate(getattr(args, "check_command", None) or [], start=1):
        checks.append(
            {"name": f"task-check-{index}", "command": command, "full_suite": False}
        )
    for index, command in enumerate(
        getattr(args, "full_check_command", None) or [], start=1
    ):
        checks.append(
            {"name": f"full-suite-{index}", "command": command, "full_suite": True}
        )
    return checks


def _print_json(value):
    print(json.dumps(value, indent=2, sort_keys=True))


def cmd_init(config: Config, args) -> int:
    config.runtime.mkdir(parents=True, exist_ok=True)
    (config.runtime / "metrics").mkdir(parents=True, exist_ok=True)
    config.tasks_dir.mkdir(parents=True, exist_ok=True)
    config.worktrees_root.mkdir(parents=True, exist_ok=True)
    example = config.home / "config" / "number-one.example.json"
    target = config.home / "config" / "number-one.json"
    if example.exists() and not target.exists():
        target.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
        print(f"created {target}")
    print(f"runtime: {config.runtime}")
    print("runtime stores are empty; data is created lazily by normal operation")
    return 0


def cmd_project_add(config: Config, args) -> int:
    project = ProjectStore(config).add(
        args.name,
        args.path,
        base_branch=args.base,
        delivery=args.delivery,
        checks=_checks_from_args(args),
    )
    print(f"registered project '{project['name']}' at {project['path']}")
    print(f"  base branch: {project['baseBranch']}")
    print(f"  delivery: {project['delivery']}")
    if project["checks"]:
        print(f"  checks: {len(project['checks'])}")
    return 0


def cmd_project_list(config: Config, args) -> int:
    projects = ProjectStore(config).list()
    if args.json:
        _print_json(projects)
        return 0
    if not projects:
        print("no projects registered; run n1 project add")
        return 0
    print(f"{'NAME':16} {'BASE':12} {'DELIVERY':11} PATH")
    for project in projects:
        print(
            f"{project['name']:16} {project['baseBranch']:12} "
            f"{project['delivery']:11} {project['path']}"
        )
    return 0


def cmd_project_show(config: Config, args) -> int:
    project = ProjectStore(config).get(args.name)
    _print_json(project)
    return 0


def cmd_route(config: Config, args) -> int:
    targets = args.target or []
    tier, rationale = routing.resolve_tier(
        args.type, targets, config, args.risk
    )
    model = routing.model_for(tier, args.type, config)
    _print_json(
        {
            "type": args.type,
            "requested_risk": args.risk,
            "tier": tier,
            "model": model,
            "rationale": rationale,
        }
    )
    return 0


def cmd_task_new(config: Config, args) -> int:
    if args.batch:
        path = Path(args.batch).expanduser()
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise N1Error(f"batch file not found: {path}")
        except json.JSONDecodeError as exc:
            raise N1Error(f"invalid batch JSON: {exc}")
        specs = document.get("tasks", []) if isinstance(document, dict) else document
        created = tasks.create_batch(config, args.project, specs)
        if args.json:
            _print_json(created)
            return 0
        for task in created:
            print(
                f"created {task['id']} [{task['route']['tier']}] "
                f"{task['status_line']} -> {task['worktree']}"
            )
        return 0

    task = tasks.create_task(
        config,
        project_name=args.project,
        title=args.title,
        task_type=args.type,
        delivery=args.delivery,
        risk=args.risk,
        targets=args.target,
        acceptance=args.accept,
        brief=args.brief,
        depends_on=args.depends,
        checks=_checks_from_args(args),
        ticket=args.ticket,
    )
    if args.json:
        _print_json(task)
        return 0
    print(f"created {task['id']}")
    print(f"  status: {task['status_line']}")
    print(f"  route: {task['route']['tier']} -> {task['route']['model']}")
    print(f"  worktree: {task['worktree']}")
    print(f"  branch: {task['branch']}")
    return 0


def cmd_task_list(config: Config, args) -> int:
    items = tasks.list_tasks(config, project=args.project, status=args.status)
    if args.json:
        _print_json(items)
        return 0
    if not items:
        print("no tasks")
        return 0
    print(f"{'ID':40} {'PROJECT':12} {'TIER':11} {'STATUS':12} TITLE")
    for task in items:
        print(
            f"{task['id']:40} {task['project']:12} "
            f"{task['route']['tier']:11} {task['status']:12} {task['title'][:40]}"
        )
    return 0


def cmd_task_show(config: Config, args) -> int:
    task = tasks.load_task(config, args.id)
    task_dir = config.task_dir(task["id"])
    validation_doc = read_json(task_dir / "validation.json")
    review_doc = read_json(task_dir / "review.json")
    if args.json:
        _print_json(
            {"task": task, "validation": validation_doc, "review": review_doc}
        )
        return 0
    print(f"ID: {task['id']}")
    print(f"Title: {task['title']}")
    print(f"Project: {task['project']}")
    print(f"Type: {task['type']}  Delivery: {task['delivery']}")
    print(f"Status: {task['status_line']}")
    print(
        f"Route: {task['route']['tier']} -> {task['route']['model']} "
        f"(planned: {(task.get('planned_route') or {}).get('tier')})"
    )
    print(f"Owner: {task['owner']}")
    print("Targets: " + ", ".join(task["targets"]))
    print("Acceptance:")
    for item in task["acceptance"]:
        print(f"  - {item}")
    print("Depends on: " + (", ".join(task["depends_on"]) or "none"))
    if task.get("ticket"):
        print(f"Ticket: {task['ticket']['system']}:{task['ticket']['id']}")
    print(f"Worktree: {task['worktree']}")
    print(f"Branch: {task['branch']} (base {task['base_branch']})")
    if validation_doc:
        print(
            "Validation: "
            f"passed={validation_doc.get('passed')} "
            f"commit={validation_doc.get('commit')} "
            f"local_ready={validation_doc.get('local_completion_ready')} "
            f"merge_ready={validation_doc.get('merge_ready')}"
        )
        if validation_doc.get("reason"):
            print(f"  reason: {validation_doc['reason']}")
    else:
        print("Validation: none")
    if review_doc:
        print(
            f"Review: approved={review_doc.get('approved')} "
            f"reviewer={review_doc.get('reviewer')} commit={review_doc.get('commit')}"
        )
    else:
        print("Review: none")
    return 0


def cmd_task_start(config: Config, args) -> int:
    task = tasks.start_task(config, args.id, args.message or "work started")
    print(task["status_line"])
    return 0


def cmd_task_finish(config: Config, args) -> int:
    task = tasks.finish_task(config, args.id, args.message)
    print(task["status_line"])
    return 0


def cmd_task_block(config: Config, args) -> int:
    task = tasks.block_task(config, args.id, args.message)
    print(task["status_line"])
    return 0


def cmd_task_fail(config: Config, args) -> int:
    task = tasks.fail_task(config, args.id, args.message)
    print(task["status_line"])
    return 0


def cmd_task_resume(config: Config, args) -> int:
    task = tasks.resume_task(config, args.id, args.message or "resumed")
    print(task["status_line"])
    return 0


def cmd_task_recover(config: Config, args) -> int:
    task, message = tasks.recover_task(config, args.id)
    print(f"{task['id']}: {message}")
    print(f"worktree: {task['worktree']}")
    return 0


def cmd_task_diff(config: Config, args) -> int:
    task = tasks.load_task(config, args.id)
    text, outside = tasks.diff_task(config, task, stat=args.stat)
    print(text)
    if outside:
        print(f"\n{len(outside)} changed path(s) outside assigned targets", file=sys.stderr)
        if args.fail_on_outside:
            return 2
    return 0


def cmd_task_note(config: Config, args) -> int:
    task = tasks.record_correction(config, args.id, args.message)
    print(f"recorded correction for {task['id']}")
    return 0


def cmd_task_escalate(config: Config, args) -> int:
    task = tasks.escalate_task(config, args.id, args.tier, args.justification)
    print(
        f"{task['id']}: routed to {task['route']['tier']} "
        f"({task['route']['model']}); planned tier preserved as "
        f"{(task.get('planned_route') or {}).get('tier')}"
    )
    return 0


def cmd_validate(config: Config, args) -> int:
    evidence = validation.validate_task(config, args.id)
    for check in evidence["checks"]:
        state = "PASS" if check["passed"] else "FAIL"
        print(
            f"{state} {check['name']} ({format_duration(check['duration_seconds'])})"
        )
    print(
        "validation: "
        f"passed={evidence['passed']} "
        f"commit={evidence['commit']} "
        f"dirty={evidence['dirty']} "
        f"local_ready={evidence['local_completion_ready']} "
        f"merge_ready={evidence['merge_ready']}"
    )
    if evidence.get("reason"):
        print(f"reason: {evidence['reason']}")
    return 0 if evidence["passed"] else 1


def cmd_review(config: Config, args) -> int:
    review = validation.record_review(
        config, args.id, args.reviewer, args.approve, args.note or ""
    )
    verdict = "approved" if review["approved"] else "rejected"
    print(f"review {verdict} by {review['reviewer']} at {review['commit']}")
    return 0


def cmd_decision_add(config: Config, args) -> int:
    record = decisions.add_decision(config, args.id, args.question, args.depth)
    print(f"recorded Decision Question {record['id']} (depth {record['depth']})")
    return 0


def cmd_decision_list(config: Config, args) -> int:
    items = decisions.list_decisions(config, args.id)
    if args.json:
        _print_json(items)
        return 0
    if not items:
        print("no Decision Questions")
        return 0
    for item in items:
        print(f"[{item['id']}] depth={item['depth']} status={item['status']}")
        print(f"  Q: {item['question']}")
        for answer in item["answers"]:
            print(f"  A: {answer['answer']}")
    return 0


def cmd_decision_answer(config: Config, args) -> int:
    decisions.answer_decision(config, args.id, args.question_id, args.answer)
    print(f"answered Decision Question {args.question_id}")
    return 0


def cmd_sandbox_authorize(config: Config, args) -> int:
    sandbox = guards.authorize_sandbox(config, args.id, args.path)
    print(f"sandbox authorized for {sandbox['task']}")
    print(f"  baseline: {sandbox['baseline_commit']}")
    print("  paths: " + ", ".join(sandbox["paths"]))
    return 0


def cmd_sandbox_show(config: Config, args) -> int:
    task = tasks.load_task(config, args.id)
    sandbox = read_json(config.task_dir(task["id"]) / "sandbox.json")
    if not sandbox:
        print("no sandbox authorization")
        return 0
    _print_json(sandbox)
    return 0


def cmd_guard_write(config: Config, args) -> int:
    allowed, reason = guards.check_write(config, args.task, args.path)
    if allowed:
        print(f"allow: {args.path}")
        return 0
    print(f"deny: {reason}", file=sys.stderr)
    return 3


def cmd_ticket_show(config: Config, args) -> int:
    document = tickets.get_ticket(config, args.id)
    _print_json(document)
    return 0


def cmd_ticket_intake(config: Config, args) -> int:
    document = tickets.intake_ticket(
        config, args.id, title=args.title, body=args.body
    )
    print(
        f"ticket intake complete: {document['system']}:{document['id']} "
        f"({document['intake_source']})"
    )
    if document.get("title"):
        print(f"  {document['title']}")
    return 0


def cmd_ticket_verify(config: Config, args) -> int:
    document = tickets.verify_ticket(config, args.id, note=args.note or "")
    print(
        f"ticket acceptance verified: {document['system']}:{document['id']} "
        f"by {document['verified_by']}"
    )
    return 0


def cmd_deliver(config: Config, args) -> int:
    record = delivery.deliver_task(
        config, args.id, approve=args.approve, dry_run=args.dry_run
    )
    if record.get("dry_run"):
        print("delivery dry run; no external mutation")
        for command in record["commands"]:
            print(f"  {command}")
        return 0
    print(f"delivered {record['task']} via {record['mode']}")
    if record.get("url"):
        print(f"  {record['url']}")
    if record.get("branch"):
        print(f"  branch: {record['branch']} at {record.get('commit')}")
    return 0


def cmd_cleanup(config: Config, args) -> int:
    record = delivery.cleanup_task(
        config, args.id, approve_destructive=args.approve_destructive
    )
    print(f"cleaned up {record['task']} (branch {record['branch']})")
    return 0


def cmd_metrics_summary(config: Config, args) -> int:
    document = metrics.summary(config)
    if args.json:
        _print_json(document)
        return 0
    print(f"events: {document['events']}")
    print("tasks: " + json.dumps(document["tasks"], sort_keys=True))
    print("by event:")
    for event, count in document["by_event"].items():
        print(f"  {event:24} {count}")
    usage = document["usage"]
    print(
        "usage: "
        f"input={usage['input_tokens']} output={usage['output_tokens']} "
        f"cost=${usage['cost_usd']:.4f} known_events={usage['known_events']} "
        f"unknown_events={usage['unknown_events']}"
    )
    return 0


def cmd_metrics_tail(config: Config, args) -> int:
    records = read_jsonl(config.metrics_file)
    for record in records[-args.lines:]:
        print(json.dumps(record, sort_keys=True))
    return 0


def cmd_metrics_import(config: Config, args) -> int:
    result = metrics.import_usage_sqlite(
        config, args.sqlite, args.table, session=args.session
    )
    print(
        f"rows={result['rows']} imported={result['imported']} "
        f"skipped={result['skipped']}"
    )
    return 0


def cmd_status(config: Config, args) -> int:
    project_list = ProjectStore(config).list()
    task_list = tasks.list_tasks(config)
    counts = Counter(task["status"] for task in task_list)
    print(f"projects: {len(project_list)}")
    task_summary = ", ".join(f"{key}={value}" for key, value in sorted(counts.items()))
    print("tasks: " + (task_summary or "none"))
    blocked = [task for task in task_list if task["status"] == "blocked"]
    if blocked:
        print("blocked:")
        for task in blocked:
            print(f"  {task['id']}: {task['status_message']}")
    document = metrics.summary(config)
    print(
        f"metrics: {document['events']} events, "
        f"{document['usage']['unknown_events']} unknown usage events"
    )
    return 0


def cmd_doctor(config: Config, args) -> int:
    errors: list[str] = []
    warnings: list[str] = []
    try:
        version = subprocess.run(
            ["git", "--version"], capture_output=True, text=True, check=True
        ).stdout.strip()
        print(f"git: {version}")
    except (FileNotFoundError, subprocess.CalledProcessError):
        errors.append("git is not available")

    print(f"home: {config.home}")
    print(
        f"config: {config.config_path} "
        f"({'found' if config.config_path.exists() else 'defaults'})"
    )
    print(f"runtime: {config.runtime}")

    project_store = ProjectStore(config)
    for project in project_store.list():
        path = Path(project["path"])
        if not path.exists():
            errors.append(f"project {project['name']} path is missing: {path}")
            continue
        from . import gitops

        if not gitops.is_git_repo(path):
            errors.append(f"project {project['name']} is not a Git repository")
        elif not gitops.branch_exists(path, project["baseBranch"]):
            errors.append(
                f"project {project['name']} base branch is missing: "
                f"{project['baseBranch']}"
            )
        print(f"project {project['name']}: ok")

    if not config.get("checks"):
        warnings.append(
            "no framework-wide checks configured; tasks without checks will fail closed"
        )
    for warning in warnings:
        print(f"warning: {warning}")
    for error in errors:
        print(f"error: {error}", file=sys.stderr)
    return 1 if errors else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="n1",
        description="Number One: local, text-first multi-agent orchestration for OpenCode",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    init = subparsers.add_parser("init", help="initialize empty runtime stores")
    init.set_defaults(handler=cmd_init)

    project = subparsers.add_parser("project", help="manage registered projects")
    project_sub = project.add_subparsers(dest="project_command", required=True)

    project_add = project_sub.add_parser("add", help="register a Git project")
    project_add.add_argument("name")
    project_add.add_argument("--path", required=True)
    project_add.add_argument("--base", default=None)
    project_add.add_argument("--delivery", choices=("local", "github-pr"), default=None)
    project_add.add_argument("--check-command", action="append", default=[])
    project_add.add_argument("--full-check-command", action="append", default=[])
    project_add.set_defaults(handler=cmd_project_add)

    project_list = project_sub.add_parser("list", help="list registered projects")
    project_list.add_argument("--json", action="store_true")
    project_list.set_defaults(handler=cmd_project_list)

    project_show = project_sub.add_parser("show", help="show a registered project")
    project_show.add_argument("name")
    project_show.set_defaults(handler=cmd_project_show)

    route = subparsers.add_parser("route", help="resolve the shared risk router")
    route.add_argument("--type", choices=tasks.TYPES, required=True)
    route.add_argument("--risk", default="auto", choices=("auto",) + routing.TIERS)
    route.add_argument("--target", action="append", default=[])
    route.set_defaults(handler=cmd_route)

    task = subparsers.add_parser("task", help="scaffold and manage tasks")
    task_sub = task.add_subparsers(dest="task_command", required=True)

    task_new = task_sub.add_parser("new", help="scaffold a task and worktree")
    task_new.add_argument("--project", required=True)
    task_new.add_argument("--title", default="")
    task_new.add_argument("--type", choices=tasks.TYPES, default="engage")
    task_new.add_argument("--risk", default="auto", choices=("auto",) + routing.TIERS)
    task_new.add_argument("--delivery", choices=tasks.DELIVERIES, default=None)
    task_new.add_argument("--target", action="append", default=[])
    task_new.add_argument("--accept", action="append", default=[])
    task_new.add_argument("--brief", default=None)
    task_new.add_argument("--depends", action="append", default=[])
    task_new.add_argument("--ticket", default=None)
    task_new.add_argument("--check-command", action="append", default=[])
    task_new.add_argument("--full-check-command", action="append", default=[])
    task_new.add_argument("--batch", default=None)
    task_new.add_argument("--json", action="store_true")
    task_new.set_defaults(handler=cmd_task_new)

    task_list = task_sub.add_parser("list", help="list tasks")
    task_list.add_argument("--project", default=None)
    task_list.add_argument("--status", choices=tasks.STATES, default=None)
    task_list.add_argument("--json", action="store_true")
    task_list.set_defaults(handler=cmd_task_list)

    task_show = task_sub.add_parser("show", help="show a task")
    task_show.add_argument("id")
    task_show.add_argument("--json", action="store_true")
    task_show.set_defaults(handler=cmd_task_show)

    for name, handler, help_text in (
        ("start", cmd_task_start, "mark a task in progress"),
        ("resume", cmd_task_resume, "resume a blocked task"),
    ):
        command = task_sub.add_parser(name, help=help_text)
        command.add_argument("id")
        command.add_argument("--message", default=None)
        command.set_defaults(handler=handler)

    for name, handler, help_text in (
        ("finish", cmd_task_finish, "mark a task done (gated)"),
        ("block", cmd_task_block, "mark a task blocked"),
        ("fail", cmd_task_fail, "mark a task failed"),
    ):
        command = task_sub.add_parser(name, help=help_text)
        command.add_argument("id")
        command.add_argument("message")
        command.set_defaults(handler=handler)

    task_recover = task_sub.add_parser("recover", help="non-destructively recover a worktree")
    task_recover.add_argument("id")
    task_recover.set_defaults(handler=cmd_task_recover)

    task_diff = task_sub.add_parser("diff", help="inspect task changes")
    task_diff.add_argument("id")
    task_diff.add_argument("--stat", action="store_true")
    task_diff.add_argument("--fail-on-outside", action="store_true")
    task_diff.set_defaults(handler=cmd_task_diff)

    task_note = task_sub.add_parser("note", help="record a correction note")
    task_note.add_argument("id")
    task_note.add_argument("message")
    task_note.set_defaults(handler=cmd_task_note)

    task_escalate = task_sub.add_parser("escalate", help="escalate the risk route")
    task_escalate.add_argument("id")
    task_escalate.add_argument("--tier", choices=routing.TIERS, required=True)
    task_escalate.add_argument("--justification", required=True)
    task_escalate.set_defaults(handler=cmd_task_escalate)

    validate = subparsers.add_parser("validate", help="run candidate-bound checks")
    validate.add_argument("id")
    validate.set_defaults(handler=cmd_validate)

    review = subparsers.add_parser("review", help="record an independent review")
    review.add_argument("id")
    review.add_argument("--reviewer", required=True)
    decision_group = review.add_mutually_exclusive_group(required=True)
    decision_group.add_argument("--approve", action="store_true")
    decision_group.add_argument("--reject", dest="approve", action="store_false")
    review.add_argument("--note", default="")
    review.set_defaults(handler=cmd_review)

    decision = subparsers.add_parser("decision", help="record away-team Decision Questions")
    decision_sub = decision.add_subparsers(dest="decision_command", required=True)
    decision_add = decision_sub.add_parser("add")
    decision_add.add_argument("id")
    decision_add.add_argument("--question", required=True)
    decision_add.add_argument("--depth", type=int, default=0)
    decision_add.set_defaults(handler=cmd_decision_add)
    decision_list = decision_sub.add_parser("list")
    decision_list.add_argument("id")
    decision_list.add_argument("--json", action="store_true")
    decision_list.set_defaults(handler=cmd_decision_list)
    decision_answer = decision_sub.add_parser("answer")
    decision_answer.add_argument("id")
    decision_answer.add_argument("question_id")
    decision_answer.add_argument("--answer", required=True)
    decision_answer.set_defaults(handler=cmd_decision_answer)

    sandbox = subparsers.add_parser("sandbox", help="manage away-team write sandboxes")
    sandbox_sub = sandbox.add_subparsers(dest="sandbox_command", required=True)
    sandbox_authorize = sandbox_sub.add_parser("authorize")
    sandbox_authorize.add_argument("id")
    sandbox_authorize.add_argument("--path", action="append", required=True)
    sandbox_authorize.set_defaults(handler=cmd_sandbox_authorize)
    sandbox_show = sandbox_sub.add_parser("show")
    sandbox_show.add_argument("id")
    sandbox_show.set_defaults(handler=cmd_sandbox_show)

    guard = subparsers.add_parser("guard", help="executable write guards")
    guard_sub = guard.add_subparsers(dest="guard_command", required=True)
    guard_write = guard_sub.add_parser("write")
    guard_write.add_argument("--task", required=True)
    guard_write.add_argument("--path", required=True)
    guard_write.set_defaults(handler=cmd_guard_write)

    ticket = subparsers.add_parser("ticket", help="ticket intake and acceptance")
    ticket_sub = ticket.add_subparsers(dest="ticket_command", required=True)
    ticket_show = ticket_sub.add_parser("show")
    ticket_show.add_argument("id")
    ticket_show.set_defaults(handler=cmd_ticket_show)
    ticket_intake = ticket_sub.add_parser("intake")
    ticket_intake.add_argument("id")
    ticket_intake.add_argument("--title", default=None)
    ticket_intake.add_argument("--body", default=None)
    ticket_intake.set_defaults(handler=cmd_ticket_intake)
    ticket_verify = ticket_sub.add_parser("verify")
    ticket_verify.add_argument("id")
    ticket_verify.add_argument("--approve", action="store_true", required=True)
    ticket_verify.add_argument("--note", default="")
    ticket_verify.set_defaults(handler=cmd_ticket_verify)

    deliver = subparsers.add_parser("deliver", help="deliver a completed task")
    deliver.add_argument("id")
    deliver.add_argument("--approve", action="store_true")
    deliver.add_argument("--dry-run", action="store_true")
    deliver.set_defaults(handler=cmd_deliver)

    cleanup = subparsers.add_parser("cleanup", help="remove merged task infrastructure")
    cleanup.add_argument("id")
    cleanup.add_argument("--approve-destructive", action="store_true")
    cleanup.set_defaults(handler=cmd_cleanup)

    metrics_parser = subparsers.add_parser("metrics", help="inspect metrics")
    metrics_sub = metrics_parser.add_subparsers(dest="metrics_command", required=True)
    metrics_summary = metrics_sub.add_parser("summary")
    metrics_summary.add_argument("--json", action="store_true")
    metrics_summary.set_defaults(handler=cmd_metrics_summary)
    metrics_tail = metrics_sub.add_parser("tail")
    metrics_tail.add_argument("-n", "--lines", type=int, default=20)
    metrics_tail.set_defaults(handler=cmd_metrics_tail)
    metrics_import = metrics_sub.add_parser("import-usage")
    metrics_import.add_argument("--sqlite", required=True)
    metrics_import.add_argument("--table", required=True)
    metrics_import.add_argument("--session", default=None)
    metrics_import.set_defaults(handler=cmd_metrics_import)

    status = subparsers.add_parser("status", help="summary dashboard")
    status.set_defaults(handler=cmd_status)

    doctor = subparsers.add_parser("doctor", help="check environment and registry health")
    doctor.set_defaults(handler=cmd_doctor)

    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        config = Config()
        return args.handler(config, args)
    except N1Error as exc:
        print(f"n1: error: {exc}", file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
