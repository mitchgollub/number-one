"""Atomic JSON and append-only JSONL storage."""

from __future__ import annotations

import fcntl
import json
import os
import tempfile
from pathlib import Path

from .util import N1Error


def read_json(path, default=None):
    path = Path(path)
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return default
    except (json.JSONDecodeError, OSError) as exc:
        raise N1Error(f"cannot read JSON from {path}: {exc}")


def write_json_atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def append_jsonl(path, record, dedupe_field: str | None = "event_id") -> bool:
    """Append one JSON record, optionally deduplicating on a field.

    Returns True when the record was appended, False when it was a duplicate.
    The file is locked for the duration of the read-check-append cycle.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            key = record.get(dedupe_field) if dedupe_field else None
            if key is not None:
                existing = set()
                handle.seek(0)
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        existing.add(json.loads(line).get(dedupe_field))
                    except json.JSONDecodeError:
                        continue
                if key in existing:
                    return False
            handle.seek(0, os.SEEK_END)
            handle.write(json.dumps(record, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
            return True
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def read_jsonl(path) -> list[dict]:
    path = Path(path)
    records: list[dict] = []
    try:
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(item, dict):
                    records.append(item)
    except FileNotFoundError:
        return []
    return records
