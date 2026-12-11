# M05 Orchestration: plan

## Approach

Build the happy path first with fakes for agents and the sandbox, then swap in the real modules. Order: ticket service → ledger and workspaces → graph skeleton with routing → task worker → merge queue (no bisect) → fix loop → delivery hand-off → alerts → strategies → worker process → bisect (flag).

## Files

```
factory/orchestration/state.py
factory/orchestration/graph.py         build_graph(strategy, deps) -> compiled graph
factory/orchestration/nodes/           intake, onboard_check, classify, locate_context, spec, plan,
                                       dispatch, task_worker, collect, merge, review, fix, preview, deliver
factory/orchestration/routing.py       conditional edge functions
factory/orchestration/tickets.py       TicketService + templates
factory/orchestration/ledger.py
factory/orchestration/workspaces.py    run/task copies, patch sets, snapshots
factory/orchestration/merge_queue.py   apply, check, bisect
factory/orchestration/fix_loop.py
factory/orchestration/alerts.py        raise, dedupe, deadlines, defaults, resume
factory/orchestration/strategies.py
factory/orchestration/deps.py          Deps container: gateway, sandbox, repos, agents, policy (injectable fakes)
factory/orchestration/worker.py
tests/unit/m05/, tests/workflow/       end-to-end on mock provider + fake or local sandbox
```

## Dependencies

`langgraph`, `langgraph-checkpoint-sqlite`. Nothing else new.

## Design notes

- Dependency injection through `Deps` so tests use `FakeSandbox` (returns scripted `TestReport`s) and the mock provider.
- Keep nodes thin: each calls one agent or one service and returns a state patch.
- Patch sets: store changed files (full content) per task; applying = writing those files; conflict = a file changed in `main/` since the task's start snapshot and also changed by the task, where a three-way text merge (`difflib`-based or `git merge-file` if git is available) fails.
- Snapshots: copy-on-merge of changed files only, plus a manifest, to keep bisect cheap.
- Alerts with `interrupt`: the web app posts answers to an endpoint that enqueues a `resume` command; the worker resumes the thread.
- Progress and usage events let the board update live without polling the graph.

## Test approach

Unit tests per service with an in-memory database. Workflow tests run full graphs on the mock provider with `FakeSandbox`; a docker-marked workflow test uses the real sandbox on the template app.
