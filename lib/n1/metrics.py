"""Append-only JSONL metrics with locking, idempotency, and usage accounting."""

from __future__ import annotations

import re
import sqlite3
import uuid
from collections import Counter
from datetime import datetime
from pathlib import Path

from .store import append_jsonl, read_jsonl
from .util import N1Error, actor, now_iso

TABLE_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def normalize_usage(usage) -> dict:
    usage = usage or {}
    values = {
        "input_tokens": usage.get("input_tokens"),
        "output_tokens": usage.get("output_tokens"),
        "cost_usd": usage.get("cost_usd"),
    }
    values["known"] = all(value is not None for value in values.values())
    return values


def append_event(
    config,
    event: str,
    *,
    task_id: str | None = None,
    project: str | None = None,
    data=None,
    usage=None,
    event_id: str | None = None,
) -> bool:
    record = {
        "event_id": event_id or uuid.uuid4().hex,
        "ts": now_iso(),
        "event": event,
        "actor": actor(),
        "data": data or {},
        "usage": normalize_usage(usage),
    }
    if task_id:
        record["task"] = task_id
    if project:
        record["project"] = project
    return append_jsonl(config.metrics_file, record)


def _parse_ts(value: str | None):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def summary(config) -> dict:
    events = read_jsonl(config.metrics_file)
    counts = Counter(event.get("event", "unknown") for event in events)

    dispatches: dict[str, datetime] = {}
    acceptances: dict[str, datetime] = {}
    for event in events:
        task_id = event.get("task")
        timestamp = _parse_ts(event.get("ts"))
        if not task_id or not timestamp:
            continue
        if event.get("event") == "dispatch" and task_id not in dispatches:
            dispatches[task_id] = timestamp
        if event.get("event") == "acceptance" and task_id not in acceptances:
            acceptances[task_id] = timestamp

    durations = []
    for task_id, started in dispatches.items():
        finished = acceptances.get(task_id)
        if finished:
            durations.append((finished - started).total_seconds())

    usage = {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}
    known_events = 0
    unknown_events = 0
    for event in events:
        event_usage = event.get("usage") or {}
        if event_usage.get("known"):
            known_events += 1
            for key in usage:
                value = event_usage.get(key)
                if value is not None:
                    usage[key] += value
        else:
            unknown_events += 1

    return {
        "events": len(events),
        "by_event": dict(sorted(counts.items())),
        "tasks": {
            "dispatched": len(dispatches),
            "accepted": len(acceptances),
            "duration_samples": len(durations),
            "average_dispatch_to_acceptance_seconds": (
                round(sum(durations) / len(durations), 3) if durations else None
            ),
            "dispatch_to_acceptance_seconds": [round(value, 3) for value in durations],
        },
        "usage": {
            **usage,
            "known_events": known_events,
            "unknown_events": unknown_events,
        },
    }


def import_usage_sqlite(config, database, table, session=None) -> dict:
    """Import selected finalized assistant usage rows from SQLite.

    The contract is intentionally narrow: only assistant rows marked finalized
    are read, and only the id/session/token/cost columns are selected. Missing
    token or cost fields are recorded as unknown rather than guessed.
    """
    database = Path(database).expanduser().resolve()
    if not database.exists():
        raise N1Error(f"SQLite database not found: {database}")
    if not TABLE_PATTERN.match(table):
        raise N1Error(f"invalid table name: {table}")

    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        columns = {
            row[1] for row in connection.execute(f"PRAGMA table_info({table})")
        }
        if not columns:
            raise N1Error(f"table '{table}' does not exist in {database}")
        for required in ("id", "role", "finalized"):
            if required not in columns:
                raise N1Error(f"table '{table}' is missing required column '{required}'")
        if session is not None and "session_id" not in columns:
            raise N1Error(f"table '{table}' has no session_id column")

        selectable = ["id"]
        for optional in ("session_id", "input_tokens", "output_tokens", "cost_usd"):
            if optional in columns:
                selectable.append(optional)

        query = f"SELECT {', '.join(selectable)} FROM {table}"
        conditions = ["role = 'assistant'", "finalized = 1"]
        parameters: list = []
        if session is not None:
            conditions.append("session_id = ?")
            parameters.append(session)
        query += " WHERE " + " AND ".join(conditions)

        rows = connection.execute(query, parameters).fetchall()
    finally:
        connection.close()

    indexed = {name: index for index, name in enumerate(selectable)}
    imported = 0
    skipped = 0
    for row in rows:
        message_id = row[indexed["id"]]
        usage = {
            "input_tokens": (
                row[indexed["input_tokens"]] if "input_tokens" in indexed else None
            ),
            "output_tokens": (
                row[indexed["output_tokens"]] if "output_tokens" in indexed else None
            ),
            "cost_usd": row[indexed["cost_usd"]] if "cost_usd" in indexed else None,
        }
        appended = append_event(
            config,
            "usage_import",
            data={
                "source": str(database),
                "table": table,
                "session_id": (
                    row[indexed["session_id"]] if "session_id" in indexed else None
                ),
            },
            usage=usage,
            event_id=f"sqlite:{table}:{message_id}",
        )
        if appended:
            imported += 1
        else:
            skipped += 1

    return {"rows": len(rows), "imported": imported, "skipped": skipped}
