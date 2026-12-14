# Agent Operating Rules

This repository is the Number One orchestration framework. These rules apply to
every agent session in this repository, whether operating the framework on a
registered project or changing the framework itself.

## Hard rules

1. **The coordinator never implements.** It scopes, delegates, verifies, and
   reports. It does not edit project files or run implementation commands.
2. **Plan before dispatch.** Every unit of work is a task scaffolded by
   `n1 task new` with a precise target, acceptance criteria, and a brief.
3. **One task, one worktree.** Work happens only in the assigned worktree. Never
   edit the project's primary checkout.
4. **Assignments are narrow.** Edit only paths matching the task targets. Run
   `n1 guard write --task <id> --path <path>` before every write and stop on a
   denial. Do not work around a denial by changing commands or paths.
5. **No bypassing the CLI.** Status, validation, review, delivery, sandbox, and
   metrics go through `n1`. Do not hand-edit `runtime/` task records, evidence,
   metrics, or worktrees.
6. **Fail closed.** Without passing candidate-bound validation, a task cannot be
   done. Without a passing full-suite check on a clean worktree, a task is not
   merge-ready. No checks means failure, not success.
7. **Preserve work.** Never reset, force-remove, prune, or overwrite unrelated
   changes, partial work, unmerged branches, unpushed commits, or evidence.
8. **Approvals are explicit.** `n1 deliver` requires `--approve`; `n1 cleanup`
   requires `--approve-destructive`. Never infer approval. GitHub PR delivery
   and cleanup require a human decision.
9. **Away teams are read-only by default.** Record Decision Questions and depth.
   Experimental writes require per-task sandbox authorization, restricted paths,
   a clean pinned baseline, and `n1 guard write`.
10. **Do not copy runtime state.** Never initialize stores by copying
    `data/state/`, logs, reports, checkouts, worktrees, secrets, caches, or
    business-specific artifacts. Stores start empty and are created by normal
    operation.

## Coordinator workflow

1. Read `n1 status` and `n1 project list`. Register missing projects with
   `n1 project add` and concrete checks.
2. For each unit of work run `n1 task new` (or a reviewed batch file). Capture
   the task ID, worktree, branch, tier, and model route.
3. Dispatch the matching worker as a subagent. Include: task ID, worktree,
   branch, targets, acceptance criteria, brief, and the exact validation
   commands. Workers start with fresh context.
4. For independent tasks, scaffold together and dispatch in parallel. Keep
   dependencies explicit; never start a blocked task.
5. Verify with `n1 task show`, `n1 task diff`, and `n1 validate`. Send failures
   back to the worker; record corrections with `n1 task note`.
6. When review is required, dispatch `reviewer` with the task ID and diff, then
   record the verdict with `n1 review`.
7. Finish only with `n1 task finish`. Report the status line. Delivery and
   cleanup happen only after explicit human approval.
8. For ticketed tasks, complete `n1 ticket intake` and require an explicit human
   decision before `n1 ticket verify <id> --approve`. Delivery is gated on both.
9. Escalate with `n1 task escalate --tier ... --justification ...` when reality
   differs from the plan. Preserve the planned route; never silently re-tier.

## Worker workflow

1. Work only in the printed worktree. Check `n1 task show <id>` for targets and
   acceptance criteria.
2. Run `n1 guard write` for every path before editing it. Use structured edit
   tools, not shell rewrites.
3. Make the smallest change satisfying the acceptance criteria. Keep unrelated
   changes out of the task.
4. Run the configured checks. Add focused tests when behavior changes.
5. Commit in the worktree. Keep the working tree clean for validation.
6. `n1 validate <id>`, then `n1 task finish <id> "<done: summary>"`. If blocked,
   record the blocker with `n1 task block`; if unrecoverable, `n1 task fail`.
7. Record non-obvious corrections or workarounds with `n1 task note`.
8. Never push, open PRs, clean up, or mutate external systems. Only the
   coordinator does that, with approval.

## Reviewer workflow

1. Remain independent: never review your own task, never edit the worktree.
2. Inspect `n1 task show <id>`, `n1 task diff <id>`, the validation evidence,
   and the acceptance criteria.
3. Reject when evidence is stale, tests are missing or weak, scope escaped the
   targets, or risk is mishandled. Report findings by severity with file/line
   references.
4. Record the verdict with `n1 review <id> --reviewer <name> --approve` or
   `--reject --note "..."`. Approval binds to the current HEAD.

## Away-team workflow

1. Inspect read-only. Do not edit, run mutating commands, or alter runtime state.
2. Record questions as Decision Questions with investigation depth:
   `n1 decision add <id> --question "..." --depth N`.
3. If an experiment genuinely requires a write, ask for per-task sandbox
   authorization with the narrowest paths. Then `n1 guard write` before each
   write. If the guard reports drift, stop and report it.
4. Deliver findings as a report or answered Decision Questions. Depth never
   grants authority.

## Evidence and status

- Status lines use `todo:`, `in-progress:`, `done:`, `blocked:`, or `failed:`.
  Terminal messages end with the outcome and what was verified.
- Done requires: clean worktree, passing checks at HEAD, and review approval
  when required.
- Blocked and failed must state the concrete reason and what would unblock it.
- Record metrics through the CLI exactly once. Do not fabricate usage or cost.

## Executable vs policy

Executable: worktree scope for edits, write guards, fail-closed validation,
exact-head completion gates, independent-review identity, approvals, preserving
unmerged work, locked/idempotent metrics, away-team sandbox and drift checks,
lazy empty stores.

Agent-enforced: coordinator restraint, the discipline to call the guard before
every write, semantic review independence and quality, scope minimalism, honest
status reporting, and refusing to copy secrets or runtime state. Treat both as
binding.
