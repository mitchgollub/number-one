"""Thin, explicit wrappers around Git commands used by the framework."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from .util import N1Error


def run_git(cwd, args, check=True, timeout=300):
    try:
        process = subprocess.run(
            ["git", "-C", str(cwd), *args],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except FileNotFoundError:
        raise N1Error("git is not installed or not on PATH")
    except subprocess.TimeoutExpired:
        raise N1Error(f"git {' '.join(args)} timed out after {timeout}s")
    if check and process.returncode != 0:
        detail = process.stderr.strip() or process.stdout.strip() or "unknown error"
        raise N1Error(f"git {' '.join(args)} failed in {cwd}: {detail}")
    return process


def is_git_repo(path) -> bool:
    if not Path(path).exists():
        return False
    return run_git(path, ["rev-parse", "--is-inside-work-tree"], check=False).stdout.strip() == "true"


def is_registered_worktree(project_path, worktree_path) -> bool:
    process = run_git(project_path, ["worktree", "list", "--porcelain"], check=False)
    if process.returncode != 0:
        return False
    target = str(Path(worktree_path).resolve())
    for line in process.stdout.splitlines():
        if line.startswith("worktree "):
            candidate = line[len("worktree "):].strip()
            if str(Path(candidate).resolve()) == target:
                return True
    return False


def branch_exists(path, branch: str) -> bool:
    process = run_git(
        path, ["show-ref", "--verify", "--quiet", f"refs/heads/{branch}"], check=False
    )
    return process.returncode == 0


def current_branch(path) -> str:
    return run_git(path, ["rev-parse", "--abbrev-ref", "HEAD"]).stdout.strip()


def head_commit(path) -> str:
    return run_git(path, ["rev-parse", "HEAD"]).stdout.strip()


def rev_parse(path, rev: str) -> str:
    process = run_git(path, ["rev-parse", "--verify", f"{rev}^{{commit}}"], check=False)
    return process.stdout.strip() if process.returncode == 0 else ""


def is_ancestor(path, ancestor: str, descendant: str) -> bool:
    process = run_git(
        path, ["merge-base", "--is-ancestor", ancestor, descendant], check=False
    )
    return process.returncode == 0


def status_porcelain(path) -> str:
    return run_git(path, ["status", "--porcelain"], check=False).stdout


def is_dirty(path) -> bool:
    return bool(status_porcelain(path).strip())


def worktree_add(project_path, worktree_path, branch: str, base: str):
    worktree_path = Path(worktree_path)
    worktree_path.parent.mkdir(parents=True, exist_ok=True)
    run_git(
        project_path,
        ["worktree", "add", "-b", branch, str(worktree_path), base],
    )


def worktree_add_existing(project_path, worktree_path, branch: str):
    worktree_path = Path(worktree_path)
    worktree_path.parent.mkdir(parents=True, exist_ok=True)
    run_git(project_path, ["worktree", "add", str(worktree_path), branch])


def worktree_remove(project_path, worktree_path, force: bool = False):
    args = ["worktree", "remove"]
    if force:
        args.append("--force")
    args.append(str(worktree_path))
    run_git(project_path, args)


def worktree_prune(project_path):
    run_git(project_path, ["worktree", "prune"], check=False)


def diff_names(worktree_path, base: str) -> list[str]:
    names: set[str] = set()
    process = run_git(
        worktree_path, ["diff", "--name-only", f"{base}...HEAD"], check=False
    )
    if process.returncode == 0:
        for line in process.stdout.splitlines():
            if line.strip():
                names.add(line.strip())
    for line in status_porcelain(worktree_path).splitlines():
        if len(line) < 4:
            continue
        path = line[3:].strip()
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        if path:
            names.add(path)
    return sorted(names)


def diff_output(worktree_path, base: str, stat: bool = False) -> str:
    args = ["diff"]
    if stat:
        args.append("--stat")
    args.append(f"{base}...HEAD")
    committed = run_git(worktree_path, args, check=False).stdout
    working = run_git(worktree_path, ["diff"], check=False).stdout
    status = status_porcelain(worktree_path)
    pieces = []
    if committed:
        pieces.append("Committed changes vs base:\n" + committed)
    if working:
        pieces.append("Uncommitted changes:\n" + working)
    if status and not working:
        pieces.append("Working tree status:\n" + status)
    return "\n".join(pieces) or "No changes in the task worktree."


def has_upstream(path, branch: str) -> bool:
    process = run_git(
        path, ["rev-parse", "--abbrev-ref", f"{branch}@{{upstream}}"], check=False
    )
    return process.returncode == 0 and bool(process.stdout.strip())


def remote_exists(path, remote: str = "origin") -> bool:
    process = run_git(path, ["remote", "get-url", remote], check=False)
    return process.returncode == 0


def commit_count(path, base: str, branch: str) -> int:
    process = run_git(path, ["rev-list", "--count", f"{base}..{branch}"], check=False)
    try:
        return int(process.stdout.strip() or 0)
    except ValueError:
        return 0


def branch_merged(path, branch: str, base: str) -> bool:
    return is_ancestor(path, branch, base)
