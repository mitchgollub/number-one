# Number One

A local, text-first multi-agent orchestration framework for OpenCode.

Number One coordinates agents that work on registered Git projects. It scaffolds
isolated worktrees and tasks, routes risk, enforces fail-closed validation,
records append-only metrics, and keeps delivery and destructive cleanup behind
explicit approvals. It is plain Python 3 (standard library only) and Git.

> Provenance: this repository implements the recreation plan produced by an
> away-team inspection. The framework was built and tested locally; no external
> integrations were exercised during recreation.

## Principles

1. **The coordinator never implements.** It scopes, delegates, verifies, and
   reports. Workers edit code in isolated worktrees.
2. **Text-first and local.** Configuration, task records, evidence, and metrics
   are human-readable files. Runtime state is generated locally and never
   committed.
3. **Fail closed.** Completion without candidate-bound validation evidence is
   refused. Missing checks are an error, not a pass.
4. **Preserve work.** Unrelated changes, partial work, unmerged branches, and
   unpushed commits are never destroyed by recovery or cleanup.
5. **Executable safeguards where possible.** Path guards, validation gates,
   approval checks, drift detection, and locked metrics are enforced by code.
   The remaining policies are explicit agent rules.
6. **Routes are configurable.** Risk tiers resolve to model routes through one
   shared resolver; projects, base branches, and model routes are configurable.

## Repository layout

```
number-one/
├── README.md
├── AGENTS.md                 # operating rules for agents
├── RUNBOOK.md                # step-by-step procedures
├── opencode.jsonc            # OpenCode project configuration
├── .opencode/agents/         # coordinator, planner, reviewer, workers, away-team
├── bin/n1                    # CLI entrypoint
├── lib/n1/                   # framework implementation (Python stdlib only)
├── config/number-one.example.json
└── tests/                    # framework tests (unittest)
```

Runtime state lives under `runtime/` (ignored by Git) and is created lazily:

```
runtime/
├── projects.json             # registered projects
├── tasks/<task-id>/          # task.json, brief.md, events.jsonl, evidence
├── worktrees/<project>/<id>/ # isolated task worktrees
└── metrics/events.jsonl      # append-only, locked metrics
```

## Quickstart

```bash
./bin/n1 init
cp config/number-one.example.json config/number-one.json   # optional; defaults work

./bin/n1 project add my-app --path ~/Projects/my-app --base main \
  --check-command "python3 -m unittest" \
  --full-check-command "python3 -m unittest discover"

./bin/n1 task new --project my-app --title "Fix login redirect" --type repair \
  --target src/auth/login.py --target tests/test_login.py \
  --accept "Redirect uses the validated return URL" \
  --accept "Regression test covers the bad-host case" \
  --brief "Failure reproduced against main; preserve existing error mapping."
```

The command prints a task ID, worktree path, branch, and route. The coordinator
then delegates to a worker agent with that context. Workers edit only the
assigned targets and call the guard before writes:

```bash
./bin/n1 guard write --task <id> --path src/auth/login.py
```

After implementing and committing inside the worktree:

```bash
./bin/n1 validate <id>          # runs the resolved checks, binds evidence to HEAD
./bin/n1 review <id> --reviewer alex --approve   # only when review is required
./bin/n1 task finish <id> "done: redirect validated and tests pass"
./bin/n1 deliver <id> --approve
./bin/n1 cleanup <id> --approve-destructive      # only after the branch is merged
```

## Agents

| Agent | Mode | Responsibility | Default route |
| --- | --- | --- | --- |
| `coordinator` | primary | Scope, delegate, verify, report; no edits | `models.coordinator` |
| `planner` | subagent | Read-only decomposition, risks, acceptance criteria | `models.planner` |
| `reviewer` | subagent | Independent, read-only review evidence | `models.reviewer` |
| `worker-mechanical` | subagent | Small, low-risk implementation | `models.mechanical` |
| `worker-standard` | subagent | Normal implementation with tests | `models.standard` |
| `worker-high-risk` | subagent | Sensitive changes, explicit risk treatment | `models.high-risk` |
| `away-team` | subagent | Read-only investigation; opt-in sandbox writes | `models.away` |

OpenCode agent permissions deny edit tools to the coordinator, planner, and
reviewer. Workers may edit only under `runtime/worktrees/**`. Agent prompts add
the remaining policy: run the write guard before edits, stay in assigned paths,
record evidence, and never bypass the CLI.

## Task model

Every task records:

- a precise target (paths or globs) and acceptance criteria;
- type (`engage`, `repair`, `away`) and delivery (`local`, `github-pr`);
- risk tier, current model route, and a separate immutable planned route;
- dependencies, owner, checks, and review requirement;
- an optional host-aware ticket reference with intake and acceptance state;
- isolated branch `n1/<task-id>` and worktree;
- status as `done:`, `blocked:`, or `failed:` when terminal.

Status transitions:

```
todo ──> in-progress ──> done | blocked | failed
             ^              |
             └── resume ────┘ (blocked only)
```

`done` is gated by validation evidence bound to the current HEAD, a clean
worktree, and independent review when required. `failed` and `done` are
terminal; further work needs a new task.

Task scaffolding creates infrastructure only. It does not implement the change;
the coordinator dispatches agents and parallelizes independent work.

## Risk routing

One resolver (`lib/n1/routing.py`) maps task attributes to a tier:

1. An explicit `--risk` always wins.
2. Targets matching `sensitivePatterns` become `high-risk`.
3. Away-team investigations default to `standard` and the `away` model route.
4. Repairs default to `standard`.
5. Small non-sensitive engagements are `mechanical`; others are `standard`.

Planned routes are recorded at scaffold time. Escalations append to
`route_history`, update the observed route, and require a written justification.
The original planned tier is preserved and never replicated implicitly:

```bash
./bin/n1 task escalate <id> --tier high-risk \
  --justification "Change affects token refresh and cannot be isolated"
```

High-risk tasks always require review when `requireReview.highRisk` is true.

## Away-team operation

Away-team tasks are read-only by default. Record Decision Questions and the
investigation depth:

```bash
./bin/n1 decision add <id> --question "Is SSO mandatory for admin accounts?" --depth 2
./bin/n1 decision list <id>
```

Experimental writes need explicit, per-task sandbox authorization with
restricted paths. The sandbox pins a clean baseline commit; the guard rejects
paths outside the task targets or the sandbox, and rejects baseline drift:

```bash
./bin/n1 sandbox authorize <id> --path docs/investigation.md
./bin/n1 guard write --task <id> --path docs/investigation.md
```

Depth never grants write authority. Validation for away-team tasks also requires
an authorized sandbox.

## Validation, review, and merge readiness

Checks resolve in order: task checks, project checks, framework checks. A task
with no checks fails closed. Each check runs inside the assigned worktree and
evidence is written to `runtime/tasks/<id>/validation.json` containing:

- the commit, branch, and dirty state;
- every command, exit code, duration, and truncated output;
- `local_completion_ready` (checks pass on a clean committed candidate);
- `merge_ready` (local readiness plus a passing full-suite check).

`task finish` requires `local_completion_ready` and exact-head evidence.
`deliver` with `github-pr` requires `merge_ready`. This keeps local completion
distinct from CI/merge readiness.

When `requires_review` is true (high-risk or GitHub PR delivery by default), the
reviewer must differ from the task owner and approval must be bound to the same
commit. Use `n1 review <id> --reviewer <name> --approve|--reject`.

## Delivery, recovery, and cleanup

- **Local delivery** records the branch and commit; the branch is preserved.
- **GitHub PR delivery** requires `merge_ready`, an `origin` remote, and `gh`.
  It pushes only when needed and creates a PR. Both actions require
  `--approve`. Use `--dry-run` to print the exact commands first.
- **Recovery** (`task recover`) reattaches an existing branch. It refuses to
  overwrite an existing non-worktree directory or recover a missing branch.
- **Cleanup** requires `--approve-destructive`, a clean worktree, a completed
  task, and a branch already merged into the base branch. Unmerged commits are
  preserved.

### Tickets

Tasks may link a GitHub issue or Azure DevOps work item with `--ticket`.
Acceptance verification is a delivery gate for ticketed tasks:

```bash
./bin/n1 task new ... --ticket github:42
# or --ticket https://dev.azure.com/org/project/_workitems/edit/123

./bin/n1 ticket intake <id>                 # host-aware read via gh/az
./bin/n1 ticket intake <id> --title "..." --body "..."   # manual fallback
./bin/n1 ticket verify <id> --approve --note "UAT passed"
```

`ticket intake` reads metadata through `gh` for GitHub or `az boards` for ADO
when available, and supports manual intake otherwise. Plain numeric ids infer
the host from the project's `origin` remote; `github:<id>` and `ado:<id>` are
always explicit. Intake is read-only; acceptance verification requires an
explicit `--approve` and is required before delivery when a ticket is linked.

## Metrics

Metrics are append-only JSONL under `runtime/metrics/events.jsonl`, written
under an exclusive file lock. Event IDs make dispatch, acceptance, review,
sandbox, delivery, cleanup, and SQLite imports idempotent. Recorded lifecycle
events include: `dispatch`, `blocker`, `failure`, `validation`, `correction`,
`review`, `acceptance`, `escalation`, `decision`, `decision_answer`,
`sandbox_authorization`, `guard_denied`, `recovery`, `delivery`, `cleanup`, and
`usage_import`.

Usage fields are `input_tokens`, `output_tokens`, and `cost_usd`. Missing values
are recorded as unknown instead of zero, and summaries report known vs unknown
events.

```bash
./bin/n1 metrics summary
./bin/n1 metrics tail -n 20
```

Optional SQLite import reads only selected finalized assistant metadata. The
table must have `id`, `role`, and `finalized`, and may have `session_id`,
`input_tokens`, `output_tokens`, and `cost_usd`:

```bash
./bin/n1 metrics import-usage --sqlite ~/.local/share/opencode/usage.db \
  --table usage_messages --session <session-id>
```

## Configuration

Copy `config/number-one.example.json` to `config/number-one.json`, or set
`N1_CONFIG`. Environment overrides: `N1_HOME`, `N1_RUNTIME`, `N1_CONFIG`,
`N1_ACTOR`.

| Key | Meaning | Default |
| --- | --- | --- |
| `baseBranch` | Default base branch | `main` |
| `delivery` | Default delivery mode | `local` |
| `worktreeRoot` | Worktree root, relative to runtime or absolute | `worktrees` |
| `checks` | Default validation checks (`name`, `command`, `full_suite`) | `[]` |
| `sensitivePatterns` | Globs that force `high-risk` | auth, secrets, migrations, workflows, infra |
| `models.*` | Model route per role or tier | see example |
| `requireReview.highRisk` | High-risk tasks require independent review | `true` |
| `requireReview.githubPr` | PR delivery requires independent review | `true` |
| `requireReview.away` | Away tasks require review | `false` |
| `validation.timeoutSeconds` | Per-check timeout | `600` |
| `validation.outputTailChars` | Output retained per check | `8000` |
| `validation.affectedNxCommand` | Optional command appended for tasks; `{targets}` substitutes the task targets | `""` |

For Nx workspaces, set `validation.affectedNxCommand` to a command such as
`npx nx affected -t test --files={targets}`. It is an ordinary check, so the
same fail-closed, candidate-bound rules apply.

Model routes are suggestions, not requirements. Set coordinator, planner,
reviewer, mechanical, standard, high-risk, and away routes to the models your
OpenCode installation exposes. All model values use `provider/model#variant`.

## Executable safeguards vs agent-enforced policy

| Safeguard | Enforced by |
| --- | --- |
| Coordinator/planner/reviewer cannot edit | OpenCode agent permissions (`edit` deny) |
| Worker edits limited to task worktrees | OpenCode agent permissions |
| Assigned-target path checks | `n1 guard write` (workers must call it) |
| Fail-closed validation in the assigned worktree | `n1 validate` |
| Exact-head completion evidence and review binding | `n1 task finish` |
| Review independence by identity | `n1 review` |
| Delivery and destructive cleanup approval | `n1 deliver`, `n1 cleanup` |
| Preserve unmerged/unpushed work | `n1 cleanup` merge check |
| Away-team sandbox paths and baseline drift | `n1 guard write`, `n1 sandbox` |
| Locked, idempotent, append-only metrics | `lib/n1/metrics.py` |
| Runtime stores start empty and grow lazily | `n1 init` and store code |
| Read-only investigation behavior | Agent prompt plus the write guard |
| Semantic review quality, scope discipline, no secret copying | Agent prompts and human supervision |

The last rows matter: a policy is only as strong as the agent following it. The
framework makes the important boundaries executable, but it does not claim to
sandbox arbitrary agent behavior.

## Development

```bash
./bin/n1 --version
PYTHONPATH=lib python3 -m unittest discover -s tests -v
```

The tests create disposable Git repositories and exercise project registration,
routing, scaffolding, guards, validation gates, reviews, away-team sandboxes,
recovery, cleanup preservation, ticket intake/verification gates, metrics
idempotency, and SQLite import filtering. No network or external integrations
are required.
