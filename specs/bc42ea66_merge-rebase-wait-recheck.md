# `just merge` and `just rebase` wait for a recheck, and a recheck is decided under the launch lock

## Summary

Spec d0a3fe05 made a `just quality --adw-id <id>` recheck leave the run's status alone. Three holes
followed (bypass-reviewer on that spec):

1. `just merge` and `just rebase` check only the status, so both run during a recheck.
2. `session.ensure` decides "is this a recheck" before the launch lock and never again, so a quality
   launch that starts before chain X writes its row counts as an ordinary run and can write X's status.
3. `worktree.live_runs` lists only worktree runs, so a recheck of a live plain run goes ahead.

This plan closes all three with one liveness test, one marker on an agentless launch's process row,
and decisions made under the launch lock. No schema change, no new tracer state.

All code paths below are under `.claude/skills/sssf/`, which `guard_builder`'s `writes` names.

## Design decisions (the brief asked the spec to choose)

**How a live recheck is recognised: its open process row with a live pid.** A recheck writes an `adw`
process row under the run's id in `session._start` (under the launch lock) and ends it in its own
finish. `just merge` / `just rebase` refuse a `success` run that has any open `kind='adw'` process row
that is alive by the same test `live_runs` uses (this host: the pid answers `os.kill(pid, 0)`; another
host: the session says `running`). Not an open `quality_recheck` event: that event is written only at
the finish, so it can't say "going".

**A dead recheck's leftovers don't block at all.** A recheck killed with SIGKILL leaves its row open,
but its pid is dead, so the row isn't alive and merge goes ahead with no further step. `just kill <id>`
also ends such rows now (it reported "already gone" and left them open when the run's status wasn't
`running`), so the trace is clean afterwards. Pinned: merge works with the dead row still open, and
`kill.kill` ends it without touching the status.

**An agentless `--adw-id` naming no run starts a new run of that id, as on `main`.** Refusing it would
break `just rebase`, whose `worktree._recheck` launches `adw_quality.py --adw-id <fresh id>`, and
`test_not_a_recheck_is_as_before`, which the brief says stays. To keep a later chain of the same id
from having its status written by that quality run, **a launch with agents is refused, under the launch
lock, while an agentless launch on its id is live.** The quality run's rows are written under the lock,
so the chain either sees them and is refused, or wrote its own row first, in which case the quality
launch sees that row under the lock (next decision). A chain can therefore never be running at the same
time as an ordinary quality run of its id, so the quality run's finish can only ever write its own status.

**A quality launch whose id came to exist between its first check and the lock is refused, not
converted.** Everything `ensure` does before the lock (`host_checks`, `sandbox.prepare` and its
re-exec, the agentsh machine check) was decided for "no such run". Running them again under the lock
is not possible (`sandbox.prepare` re-execs and must run before `worktree.enter`). So the launch stops
with `RecheckRefused`, says the run started meanwhile and to run the command again, and writes nothing.
It never writes the run's status or ends its process rows, which is what the brief requires of it.

**The marker.** An agentless launch's process row gets `name='agentless'` (a chain's stays `''`).
`kind` stays `adw`, so `live_runs`, `live_spend`, the VM sweep, the dashboard query
(`apps/visualizer/server/db.ts` reads only `kind`, `pid`, `host`) and `just kill` treat it as before.
`kill.kill`'s report label for it reads `adw agentless <pid>` instead of `adw <pid>`.

## Threat model

The agent runs as the engineer's own user. It can write `sssf.db` directly, signal processes, hold or
delete the lock files in the git dir, and run `git merge` itself. Nothing here stops any of that: this
guard only keeps SSSF's own recipes (`just merge`, `just rebase`, `just quality`, a chain launch)
honest with each other when the engineer runs them. An agent that forges a `success` status or ends a
process row in the trace defeats it, as it defeats the baseline's status check. What the change does
stop: an engineer's merge or rebase landing or moving a run while an engineer's recheck of it is
running; a quality launch racing a chain's start and writing `success` over the chain's `fail`; a
recheck of a live plain run.

## Baseline

`main` at `c0878d2` (c0878d25308fc7cd6523da16380ad3d230811fd1). Every finding is judged against it.
On that commit: `_merge` and `_rebase` check only `_status`; `ensure` computes `recheck` once before
`worktree.launching()`; `_refuse_live_recheck` uses `live_runs` (worktree runs only); `kill.kill`
leaves a gone process's row open unless the run is `running`.

## Bar

Must, where the baseline does not:

- `worktree.merge` refuses a `success` run that has a live `adw` process row, before any git change;
  the worktree, the branch and the launch branch are unchanged. The message names the run and says to
  wait for the recheck or `just kill <id>`. After the row ends, the merge works.
- `worktree.rebase` (under `host_agents: true`) does the same, before any git change, `worktree_setup`
  or check.
- A dead recheck's open row (dead pid) doesn't block merge; `kill.kill` ends it and leaves the status.
- A quality launch that passed its first check with no row for X, and finds X's row under the lock,
  stops with `RecheckRefused`: X's `sessions` row and process rows are unchanged, X's status stays
  what the chain wrote (`fail`), and `worktree.merge` of X refuses.
- A chain launch naming an id on which an agentless launch is live stops before `budget.check_launch`,
  a worktree or any row; the quality run's status and rows are unchanged.
- A recheck of a live run with no worktree is refused; status and process rows unchanged.

Must never, against the baseline: keep an agent file, run agent code, or delete or overwrite an
engineer file where the baseline doesn't. Refusals only get earlier; no new path runs a check or a git
write.

Unchanged: everything `tests/test_quality_recheck.py` pins today, a chain's own status, `just merge`
on a run with no recheck, `just quality` with no `--adw-id`, `just rebase`'s own recheck (a new id).
Every existing test passes.

## Steps

### 1. `.claude/skills/sssf/templates/adws/adw_modules/worktree.py`

- Add `AGENTLESS = "agentless"` near `BRANCH_PREFIX`, with a one-line comment: the `name` of an
  agentless launch's `adw` process row.
- Add `_row_alive(pid, host, status, here) -> bool` holding the existing expression
  `_alive(pid) if pid and (host or here) == here else status == "running"`, and use it in `live_runs`
  and `live_spend` (no behaviour change).
- Add `live_processes(db: str, adw_id: str, name: str | None = None) -> list[int]`: the pids of the
  run's open `kind='adw'` rows that are alive by `_row_alive`, with **no** join on the `worktree`
  event; `name` narrows to rows of that name. Call `Tracer(db, os.devnull).conn.close()` first, as
  `live_runs` does, and read with `_query` (left join `sessions` for the status).
- Add `_refuse_during_recheck(db, adw_id, doing)`: if `live_processes(db, adw_id)` is non-empty, raise
  `WorktreeError`: a recheck of run `<id>` (`just quality --adw-id`) is still going (pid list), so
  `<doing>` did not start and nothing was changed; wait for it, or stop it with
  `just('kill <id>')`. Use `utils.just` for the recipe name as the other messages do.
- `merge()`: hold the launch lock inside the land lock for the whole merge, so a recheck can't start
  between the check and the worktree's removal:
  `with locked("land", ...), locked("launch", f"the merge of {adw_id}"): return _merge(...)`.
  Lock order is land then launch everywhere (`rebase` holds land while its `_recheck` child takes
  launch; `ensure` never takes land), so there is no deadlock. Do not call `launching()` or `locked`
  again inside `_merge`: a second `flock` on a new handle in the same process blocks itself.
- `_merge()`: call `_refuse_during_recheck(db, adw_id, f"the merge of {adw_id}")` straight after the
  `status != "success"` refusal, before the `current != launch` check.
- `_rebase()`: straight after its `status != "success"` refusal, before `dirty(path)`:
  `with locked("launch", f"the rebase of {adw_id}"): _refuse_during_recheck(db, adw_id, f"the rebase of {adw_id}")`.
  The lock is released before the git work: `_recheck`'s child needs it.
- Module docstring: one sentence that merge and rebase refuse while a recheck of the run is live.

### 2. `.claude/skills/sssf/templates/adws/adw_modules/session.py`

- `_start(cfg, adw_id, place, recheck=False, agentless=False)`: pass
  `worktree.AGENTLESS if agentless else ""` as the `name` to `tracer.process_start`.
- `_refuse_live_recheck`: test `worktree.live_processes(db, adw_id)` instead of `live_runs`. Message:
  "run `<id>`, or a recheck of it, is still going, so it can't be rechecked now. Wait for it, or stop
  it with `just kill <id>`. No check ran and nothing of the run was changed." (keeps the id and `kill`,
  which `test_a_live_run_is_refused` asserts).
- Add `class LiveRunRefused(SystemExit)`: a launch with agents named a run an agentless launch is
  working on.
- `ensure`:
  - Before `adw_id = adw_id or new_id(8)`, keep `named = bool(adw_id)`.
  - The pre-lock block stays as it is (an early refusal before `sandbox.prepare`).
  - Under `worktree.launching()`, replace the `if recheck: _refuse_live_recheck(...)` with a call to a
    new `_decide_under_lock(db, adw_id, named, agentless, recheck)`, first thing under the lock, before
    `budget.check_launch`:
    - not `named`: return.
    - `exists` = a `sessions` row for `adw_id` now (`worktree._query`).
    - `agentless and exists and not recheck`: raise `RecheckRefused`: run `<id>` started while this
      check was starting, so this is now a recheck of it; nothing was changed and no check ran; run the
      same command again to recheck it.
    - `agentless and recheck`: `_refuse_live_recheck(db, adw_id)`.
    - `not agentless and worktree.live_processes(db, adw_id, worktree.AGENTLESS)`: raise
      `LiveRunRefused`: a `just quality` run or recheck of `<id>` is still going; wait for it or
      `just kill <id>`; nothing was changed.
  - `_start(cfg, adw_id, place, recheck=recheck, agentless=agentless)`.
  - `RecheckRefused` and `LiveRunRefused` are `SystemExit`s, so they pass the `except` clause after the
    `with` unchanged.
- Update the module docstring and `ensure`'s docstring: the recheck decision is made again under the
  launch lock; a recheck of any live run is refused; a chain is refused while an agentless launch on
  its id is live.

### 3. `.claude/skills/sssf/templates/adws/adw_modules/kill.py`

- In `kill()`, collect the pids of rows found `already gone` (positive pids only). After the existing
  final `session_finish` block, end each such row: `Tracer(db, os.devnull).process_end(adw_id, pid)`
  once per collected row (`process_end` ends one open row per call). The status is not touched.
- Docstring: a row whose process is gone is ended, so a dead recheck's row doesn't linger.

### 4. `.claude/skills/sssf/templates/adws/adw_modules/tracer.py`

- Comment only: the `processes.name` column comment becomes "'' for a chain, 'agentless' for a launch
  with no agent (adw_quality), the agent name for a child". No code change.

### 5. `.claude/skills/sssf/templates/adws/adw_quality.py`

- Docstring: the recheck is refused while the run, worktree or not, or another recheck of it is still
  going; `just merge` and `just rebase` refuse while the recheck runs; an `--adw-id` whose run starts
  while this launch is starting is refused, run it again.

### 6. Tests, in `.claude/skills/sssf/tests/test_quality_recheck.py`

Use the file's rig (the shipped `sssf.config.yaml`), `make`, `mark`, `row`, `open_rows`, `cfg_here`;
import `moved_main` from `test_host_code` and `kill` from `adw_modules`. A "live recheck" is
`Tracer(db, os.devnull).process_start(adw, "adw", worktree.AGENTLESS, os.getpid(), "adw_quality.py check")`;
it ends with `Tracer(db, os.devnull).process_end(adw, os.getpid())`. No sleeps anywhere.

- `test_merge_waits_for_a_live_recheck` (parametrized over `KINDS`): a successful worktree run, a live
  recheck row; `worktree.merge(cfg_here(rig), adw)` raises `WorktreeError` matching `recheck`, naming
  the id and `kill`; `rig.trace_counts()`, the run branch's tip and `main`'s tip are unchanged and the
  worktree folder exists. End the row; `worktree.merge` returns and the worktree is gone.
- `test_rebase_waits_for_a_live_recheck`: `host_run` under the rig's default yaml (`host_agents` true),
  `moved_main(rig)`, `worktree._recheck` patched to record and return `True`, a live recheck row;
  `worktree.rebase` raises matching `recheck`; the branch tip is unchanged and `_recheck` was not
  called. End the row; `worktree.rebase` succeeds and `_recheck` ran once.
- `test_a_dead_rechecks_row_does_not_block_and_kill_clears_it`: two runs. For each, a row with the pid
  of an exited `subprocess.Popen(["true"])` and name `agentless`. Run A: `worktree.merge` works with
  the row still open. Run B: `kill.kill(db, B)` returns a line ending `already gone`,
  `open_rows(db, B) == []`, `row(db, B)` is unchanged (`success`), then `worktree.merge` works.
- `test_a_run_that_starts_before_the_lock_is_not_overwritten` (the race, ordering by hook): patch
  `worktree.launching` with a context manager that, on its first entry only, runs
  `vm_run(rig, X)`, then `mark(db, X, ok=False)`, restores `os.chdir(rig.root)` and
  `sys.argv = ["adws/adw_quality.py"]`, and then enters the real `launching()`. With `OFF` set and
  `checks` recording, `rig.launch("adw_quality", "check", cwd=rig.root, adw_id=X)` raises
  `session.RecheckRefused`; `checks` is empty for the quality launch (clear it inside the hook after
  the chain), `row(db, X)` equals the row read inside the hook after `mark`, `worktree._status` is
  `fail`, no `quality_recheck` event, and `worktree.merge(cfg_here(rig), X)` raises
  `only a successful run`.
- `test_a_chain_cannot_join_a_live_quality_run`: `quality.run_quality` patched so that, during the
  quality run of a fresh id X, it launches `adw_simple_sdlc` with `adw_id=X, worktree=True,
  sandbox_name="openshell"` and records that it raised `session.LiveRunRefused` with unchanged
  `rig.trace_counts()`, restores cwd and `sys.argv`, then returns a passing result. After the quality
  launch returns 0: X's status is `success`, its `adw_name` is `adw_quality`, and
  `worktree.recorded(db, X)` is `None`.
- `test_a_live_plain_run_is_refused`: `rig.launch("adw_quality", "check", adw_id=X)` makes a plain
  run; add an `adw` row for `os.getpid()` with name `""`; assert `X not in worktree.live_runs(db)`;
  a second `adw_quality --adw-id X` raises `session.RecheckRefused`; `rig.trace_counts()`,
  `open_rows` and `row` are unchanged and `checks` is empty.
- In `test_only_its_own_process_row_ends` or a new small test: after a real `adw_quality` launch, its
  process row's `name` is `agentless`, and a chain's is `''`.

Each of the first four and the plain-run test must fail on `c0878d2` and pass after; say so in the
build notes after running them against the unchanged modules once (write the tests first).

Existing tests that may need a touch: `.claude/skills/sssf/tests/test_kill.py` (labels are unchanged
for rows named `''`; add one case that a gone row of a `success` run is ended and the status stays).
`.claude/skills/sssf/tests/test_worktree.py` should pass unchanged; run it to prove the extra launch
lock in `merge` breaks nothing.

### 7. Docs

- `.claude/skills/sssf/references/config.md`, in "Keeping every agent in the VM, `host_agents`":
  replace "a recheck of a worktree run that is still going is refused: wait for it or `just kill` it.
  For now a live run with no worktree is not refused (its status is still left alone), and
  `just merge` and `just rebase` don't wait for a recheck: run neither while one is going, or the merge
  removes the worktree under it." with: a recheck of a run that is still going, worktree or not, is
  refused: wait for it or `just kill` it. `just merge` and `just rebase` refuse while a recheck of the
  run is going: wait for it, or `just kill <adw_id>` stops it and leaves the run's status alone. A
  chain launched with a `just quality` run's id while that run is going is refused, and so is a
  `just quality --adw-id` whose run starts while it is starting: run it again. Keep the following
  "This holds under `host_agents: true` as well." sentence.
- `docs/open.md`: delete the P2 row that starts "A `just quality --adw-id` recheck no longer marks the
  run `running`". Add one P3 row for the hole left open (see Out of scope): a recheck that starts
  after `just rebase` has passed its check runs on a branch the rebase is moving.
- `docs/guide/run.md` and `.claude/skills/sssf/cookbooks/run_adw.md`: no recheck-status text to change
  (checked); leave them.
- No CHANGELOG in the repo.
- For the documenter: the `app_docs/` write-up of d0a3fe05 (quality recheck keeps the run's status)
  now describes old behaviour where it says merge and rebase don't wait for a recheck and a live plain
  run isn't refused. Note it in this change's write-up; don't edit the old one.

## Verification

From `.claude/skills/sssf`:

```
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_quality_recheck.py tests/test_host_code.py tests/test_host_agents.py tests/test_worktree.py tests/test_kill.py -m 'not pushes and not host_only' -q
```

- All pass after the change.
- Before changing any module, the new tests in `tests/test_quality_recheck.py` named in step 6 fail
  (red on `c0878d2`); record which.
- Leave the whole suite to the verify phase.
- Read the changed `config.md` paragraph and confirm the "For now ..." sentence is gone, and that the
  `docs/open.md` row is gone.

## Out of scope

Old holes this change leaves open; file them as such:

- A recheck on another machine sharing the trace (its row is alive only while the status says
  `running`, which a recheck never sets), and the VM sweep deleting a recheck's VM.
- A finished run whose recorded pid now belongs to an unrelated live process: merge, rebase and a
  recheck fail closed until the row is ended. `just kill` reports such a pid `NOT stopped` and leaves
  the row.
- A recheck that starts after `just rebase` has passed its check: the rebase can't hold the launch
  lock through its own checks, so that recheck's result may cover mixed code. Same on the baseline.
  Goes in `docs/open.md` (step 7).
- A chain resume of a run while a recheck from before this change (a row named `''`) is live; and a
  quality run started by the old code that is still live across the update.
- An agent that writes the trace, ends a process row, or merges with git itself (see Threat model).
- uv's `[tool.uv]` and a builder's `justfile` in a subfolder; `docs/open.md` has both.

## For the engineer

- The hub's installed copy under `adws/` (`adws/adw_modules/worktree.py`, `session.py`, `kill.py`,
  `tracer.py`, `adws/adw_quality.py`) is protected and is not edited by this run. After the merge,
  refresh it from the skill the usual way (`just sssf-update`), or the hub's own `just merge` / `just quality`
  keep the old behaviour.
- `specs/tasks/recheck-merge-rebase-and-race.md` (the brief) can be closed once this lands.
