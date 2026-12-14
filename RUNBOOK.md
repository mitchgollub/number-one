# Number One Runbook

Operational procedures for running Number One. Commands assume the framework
repository root and `./bin/n1` (or `n1` on `PATH`).

## 0. First-time setup

```bash
./bin/n1 init
./bin/n1 doctor
```

`init` creates empty runtime directories and copies the example config to
`config/number-one.json` if absent. It never copies existing runtime data,
checkouts, logs, secrets, or caches.

Review `config/number-one.json`:

- `models` routes for coordinator, planner, reviewer, and worker tiers;
- `sensitivePatterns`;
- default `checks`;
- `requireReview` rules.

## 1. Register a project

```bash
./bin/n1 project add <name> \
  --path /absolute/path/to/repo \
  --base main \
  --delivery local \
  --check-command "python3 -m unittest" \
  --full-check-command "python3 -m unittest discover"
```

The project must be a Git repository with the base branch present. Checks may
also be set framework-wide (`checks` in config). Task-level checks override
project checks, which override framework checks.

Verify:

```bash
./bin/n1 project list
./bin/n1 doctor
```

## 2. Scaffold an engagement

```bash
./bin/n1 task new \
  --project <name> \
  --title "Add retry to upload" \
  --type engage \
  --delivery local \
  --target src/upload.py \
  --target tests/test_upload.py \
  --accept "Transient failures retry with bounded backoff" \
  --accept "Permanent failures are not retried" \
  --brief "Use the existing retry helper; do not change public signatures."
```

Capture the task ID, route, worktree, and branch from the output. Explicit
`--risk mechanical|standard|high-risk` overrides the resolver; prefer `auto`.

For several tasks at once, prepare a batch JSON file:

```json
{
  "tasks": [
    {"key": "api", "title": "Add API retry", "type": "engage",
     "targets": ["src/upload.py", "tests/test_upload.py"],
     "acceptance": ["Retries are bounded"]},
    {"key": "docs", "title": "Document retries", "type": "engage",
     "targets": ["docs/upload.md"], "acceptance": ["Docs describe backoff"],
     "depends_on": ["api"]}
  ]
}
```

```bash
./bin/n1 task new --project <name> --batch tasks.json
```

Batch dependencies may reference existing task IDs or earlier batch keys only.
Starts fail closed until dependencies are done.

## 3. Dispatch work

Coordinator delegates with task context: task ID, worktree, branch, targets,
acceptance criteria, brief, and checks. Use the routed worker:

- `mechanical` → `worker-mechanical`
- `standard` → `worker-standard`
- `high-risk` → `worker-high-risk` plus `reviewer`
- `away` → `away-team`

Workers must run the guard before every write:

```bash
./bin/n1 guard write --task <id> --path <path>
```

A non-zero exit is a stop signal, not an obstacle to route around.

## 4. Validate and finish

From the task worktree:

```bash
./bin/n1 validate <id>
```

Interpretation:

- `passed=False` → fix failures, commit, repeat.
- `local_ready=True` → local completion evidence is valid at HEAD.
- `merge_ready=True` → full-suite check passed on a clean candidate.
- Any dirty state invalidates local completion readiness.

Finish:

```bash
./bin/n1 task finish <id> "done: retries covered by tests and validated at <commit>"
```

If blocked:

```bash
./bin/n1 task block <id> "blocked: waiting for credentials from platform team"
# later
./bin/n1 task resume <id>
```

If unrecoverable:

```bash
./bin/n1 task fail <id> "failed: approach conflicts with the storage contract"
```

Terminal tasks cannot be reopened; scaffold a new one.

## 5. Review

When the task is high-risk or uses GitHub PR delivery:

```bash
./bin/n1 review <id> --reviewer <independent-name> --approve --note "Checked error paths"
```

The reviewer must differ from the owner. Approval binds to the current HEAD;
new commits invalidate it. Rejections are recorded the same way.

## 6. Delivery

Local:

```bash
./bin/n1 deliver <id> --approve
```

GitHub PR:

```bash
./bin/n1 deliver <id> --dry-run --approve   # print commands
./bin/n1 deliver <id> --approve             # push if needed, create PR
```

PR delivery requires exact-head full-suite merge readiness, an `origin` remote,
and `gh`. Without `--approve` nothing is delivered. Push and PR creation are
external mutations under that approval.

## 6b. Ticket intake and acceptance

Link a ticket when scaffolding:

```bash
./bin/n1 task new ... --ticket github:42
./bin/n1 task new ... --ticket https://dev.azure.com/org/project/_workitems/edit/123
```

Intake through the host tools (read-only):

```bash
./bin/n1 ticket intake <id>
```

If `gh`/`az` is unavailable or offline, record the ticket metadata manually:

```bash
./bin/n1 ticket intake <id> --title "Admin SSO" --body "Admins must use SSO."
```

Verify acceptance before delivery:

```bash
./bin/n1 ticket verify <id> --approve --note "Product owner accepted on UAT"
./bin/n1 ticket show <id>
```

Delivery is refused for a ticketed task until intake is complete and acceptance
is explicitly verified. Verification is recorded with the actor, note, and the
current task commit.

## 7. Cleanup

Only after the branch is merged:

```bash
./bin/n1 cleanup <id> --approve-destructive
```

Refused when the worktree is dirty, the branch is unmerged, the task is not
done, or the worktree is not a registered worktree. Cleanup removes the
worktree and deletes the merged branch. Unmerged commits are preserved.

## 8. Recovery

```bash
./bin/n1 task recover <id>
```

Reattaches an existing task branch when the worktree directory is missing. It
never resets branches, deletes directories it does not recognize, or recreates a
missing branch. If recovery cannot be non-destructive, it stops.

## 9. Away-team investigations

```bash
./bin/n1 task new --project <name> --title "Investigate SSO" --type away \
  --target docs/ \
  --accept "Decision Questions answered and options compared" \
  --brief "Read-only investigation; no product code changes."

./bin/n1 decision add <id> --question "Is SSO mandatory for admins?" --depth 2
./bin/n1 decision list <id>
```

Default reads only. For an experiment that must write:

```bash
./bin/n1 sandbox authorize <id> --path docs/sso-experiment.md
./bin/n1 guard write --task <id> --path docs/sso-experiment.md
```

The sandbox must be inside the task targets, is authorized on a clean worktree,
and pins the baseline commit. The guard denies paths outside the sandbox and
denies drift when the baseline is no longer an ancestor of HEAD. Validation on
an away task also requires an authorized sandbox.

## 10. Escalation

```bash
./bin/n1 task escalate <id> --tier high-risk \
  --justification "Token refresh semantics affect every session"
```

The observed route changes; the planned route remains in `planned_route` and the
previous route moves to `route_history`. A justification is mandatory. High-risk
escalation enables review.

## 11. Metrics

```bash
./bin/n1 metrics summary
./bin/n1 metrics tail -n 20
```

Metrics are append-only JSONL, locked during writes, and idempotent by event ID.
Unknown usage is counted separately; it is never treated as zero.

SQLite import:

```bash
./bin/n1 metrics import-usage --sqlite <db> --table <table> [--session <id>]
```

The table must expose `id`, `role`, `finalized`; optional columns are
`session_id`, `input_tokens`, `output_tokens`, `cost_usd`. Only
`role='assistant' AND finalized=1` rows are read, and re-imports are skipped by
event ID.

## 12. Troubleshooting

- **`unknown project`** — run `n1 project list`; register with
  `n1 project add`.
- **Base branch missing** — fetch or create it in the project; registration and
  scaffold fail closed.
- **Guard denial** — read the reason. Outside targets, no sandbox, or baseline
  drift are stop conditions. Do not retry with a different path.
- **Validation fails with no checks** — configure `checks` at task, project, or
  framework level. Empty checks are never a pass.
- **Finish refused for stale evidence** — commit, then re-run `n1 validate`;
  review approvals must match the new HEAD.
- **Cleanup refuses** — merge the branch first or preserve it. Do not force
  removal.
- **`gh` missing** — install GitHub CLI or use local delivery.
- **Runtime directory lost** — task metadata and worktrees are local state.
  Never reconstruct by copying old state; recover branches with
  `n1 task recover` when branches still exist, or fail the task and preserve the
  repository.

## 13. Development checks

```bash
PYTHONPATH=lib python3 -m unittest discover -s tests -v
```

The suite covers registration and validation failures, routing and escalation,
scaffolding and batch dependencies, guards, fail-closed validation, review
gating, away-team sandbox drift, recovery, cleanup preservation, ticket intake
and verification gates, and metrics idempotency/import filtering.
