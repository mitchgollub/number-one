"""Small helpers shared across Number One modules."""

from __future__ import annotations

import fnmatch
import os
import re
import subprocess
from datetime import datetime, timezone


class N1Error(Exception):
    """A user-facing framework error with an explicit process exit code."""

    def __init__(self, message: str, exit_code: int = 1):
        super().__init__(message)
        self.exit_code = exit_code


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:40].strip("-") or "task"


def normalize_relpath(value: str) -> str:
    path = str(value).strip().replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    path = path.lstrip("/")
    if not path:
        raise N1Error("path must not be empty")
    if path == ".." or path.startswith("../") or "/../" in path:
        raise N1Error(f"path must stay inside the project: {value}")
    return path


def match_path(path: str, patterns: list[str]) -> bool:
    candidate = str(path).replace(os.sep, "/")
    while candidate.startswith("./"):
        candidate = candidate[2:]
    for raw in patterns:
        pattern = str(raw).replace(os.sep, "/")
        while pattern.startswith("./"):
            pattern = pattern[2:]
        if fnmatch.fnmatch(candidate, pattern):
            return True
        if candidate == pattern or candidate.startswith(pattern.rstrip("/") + "/"):
            return True
    return False


def actor() -> str:
    return (
        os.environ.get("N1_ACTOR")
        or os.environ.get("USER")
        or os.environ.get("USERNAME")
        or "unknown"
    )


def format_duration(seconds: float | None) -> str:
    if seconds is None:
        return "unknown"
    seconds = float(seconds)
    if seconds < 1:
        return f"{seconds * 1000:.0f}ms"
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes, rest = divmod(seconds, 60)
    return f"{int(minutes)}m {rest:.0f}s"


def truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return f"...[{len(text) - limit} chars trimmed]...\n" + text[-limit:]


def run_command(command: str, cwd, timeout: int):
    return subprocess.run(
        ["bash", "-lc", command],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=timeout,
    )
