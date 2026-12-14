"""Validation check normalization and resolution."""

from __future__ import annotations

from .util import N1Error


def normalize_checks(raw) -> list[dict]:
    checks: list[dict] = []
    for index, item in enumerate(raw or []):
        if isinstance(item, str):
            command = item.strip()
            if command:
                checks.append(
                    {
                        "name": f"check-{index + 1}",
                        "command": command,
                        "full_suite": False,
                    }
                )
            continue
        if isinstance(item, dict):
            command = str(item.get("command", "")).strip()
            if not command:
                raise N1Error("each check requires a command")
            checks.append(
                {
                    "name": str(item.get("name") or f"check-{index + 1}").strip(),
                    "command": command,
                    "full_suite": bool(item.get("full_suite", False)),
                }
            )
            continue
        raise N1Error("checks must be strings or objects with name/command")
    return checks


def resolve_checks(config, task, project) -> list[dict]:
    """Task checks win, then project checks, then framework-wide checks.

    An explicitly empty task list does not mask project checks; checks are only
    used when a source actually defines at least one command.
    """
    sources = (
        task.get("checks"),
        (project or {}).get("checks"),
        config.get("checks"),
    )
    for source in sources:
        checks = normalize_checks(source)
        if checks:
            return checks
    return []
