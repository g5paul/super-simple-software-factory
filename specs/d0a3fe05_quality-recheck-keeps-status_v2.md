# A `just quality --adw-id` recheck leaves the run's status alone, and refuses a live run

Second version, after spec review 1. Changed from the first: the recheck tracer keeps no state of
its own (no list of process rows, no first-call-wins flag); it ends its row with the existing
`process_end`, and writes its result event on every finish. Test 2's failing stub and two Out of
scope lines are corrected.

## Problem

`adw_quality.py --adw-id <id>` joins the named run's session with
`session.ensure(cfg, adw_id, agentless=True)` and ends with `run.finish()`. Through the tracer that:

- sets the run's `sessions.status` to `running` at the start (`Tracer.session_start`, `ON CONFLICT ... SET status='running'`),
- sets it to `success` or `fail` at the end (`Tracer.session_finish`), and
- closes every open `processes` row of the run (`Tracer.processes_end_all`).

So a passing recheck turns a `fail` run into a `success` one that `just merge` lands, and a recheck
during a live run ends that run's process rows, so `worktree.live_runs` drops it.

## Baseline

`main` at `5e96538` ("Record guard run ecc36f8a's reviews, and brief a recheck that keeps the run's
status"). Every finding is judged against that commit.

## Threat model

- The agent runs as the engineer's own user. It can write `adws/adw_data/sssf.db` with `sqlite3`
  and set any run's status itself. This change does not stop that, and no code at this level can.
- What this change stops is the engineer's own honest command doing it for the agent: on the
  baseline, one `just quality --adw-id <id>` with green checks makes a run its reviewer, a gate or
  the bypass review failed mergeable, and a recheck at the wrong moment hides a live run from
  `live_runs`, `max_worktree_runs`, the VM sweep and `just kill`.
- The recheck still runs the run's code: in a new VM for a VM run, on this machine for a host run
  under `host_agents: true`. That is as on the baseline and is what `session.host_checks` already
  judges. This change adds no new place where agent code runs.

## Bar

Against `5e96538`:

- **Must:** after `adw_quality.py --adw-id <id>` on an existing run, the run's row in `sessions`
  (`status`, `ended_at`, `request`, `adw_name`) is what it was before, whether the checks pass or
  fail. `worktree.merge` still refuses a `fail` run.
- **Must:** the recheck ends no process row but its own (the `adw` row it wrote for its own pid).
- **Must:** a recheck of a run `worktree.live_runs` lists is refused before any VM opens, any check
  runs, or any trace row is written.
- **Must:** the recheck's result is in the trace under the run, and the process exits 0 on pass and
  non-zero on fail.
- **Must never:** change what `just quality` without `--adw-id` does, what `--adw-id` with an id no
  session holds does (it pins a new session, as on the baseline), or how a chain's own quality
  phase and a chain's finish set the run's status.
- **Must never** (the standing bar): keep an agent file, run agent code, or delete or overwrite an
  engineer file where the baseline does otherwise.

## The design

A **recheck** is: an agentless launch (`agentless=True`), with `--adw-id`, whose id already has a
row in `sessions`. Everything else is not a recheck and behaves as on the baseline.

The switch lives in one place, the `Tracer`, as one boolean. Every write of a run's status goes
through `Tracer.session_start` or `Tracer.session_finish`: `Run.finish`, a failed phase in
`Run.phase`, the SIGTERM/SIGINT handler in `session._finalize_when_killed`, and the three
`tracer.session_finish` calls inside `session.ensure`. A flag on the tracer covers all of them at
once, so `runner.py`, `worktree.py` and `kill.py` need no change.

### How the recheck's events sit under the run

- Its phases (`request`, `quality`, and for a VM run `sandbox` and `setup`) are rows in `phases`
  under the run's `adw_id`, with the next `seq`, as on the baseline. Each has its own status.
- Its result is an event: `type="log"`, `name="quality_recheck"`, `phase_id=""`,
  `payload={"passed": <bool>}`. The recheck tracer writes one on every `session_finish` call, in
  place of the session's finish. A recheck that fails or is killed can call it twice (the kill
  handler, then the failing phase); both say `passed: false`. A reader takes the last one.
- It writes one `processes` row of its own (kind `adw`, its own pid), as on the baseline, and ends
  that row with the existing `Tracer.process_end(adw_id, os.getpid())`, which ends the newest open
  row for that pid. An agentless launch starts no agent child, so that is its only row.
- It writes nothing to the run's `sessions` row.

### Why none of that reads as the run's finish

- `worktree._status` (which `_merge` and `_rebase` read) and `kill._closed` read only
  `sessions.status`. The recheck never writes that row.
- `worktree.live_runs` reads open `processes` rows of kind `adw`, the `worktree` event, and
  `sessions.status`. The recheck ends only its own process row and writes neither of the others.
- The dashboard takes a run's status from `sessions.status` (`apps/visualizer/server/db.ts`,
  `factory_runs.ts`) and liveness from open `adw` process rows (`live.ts`). Nothing derives a run's
  status from its phases or from an event named `quality_recheck`.

While a recheck runs, `live_runs` on this host lists the run, because the recheck's own `adw` row
is open with a live pid. That is intended and as on the baseline: it keeps `just discard` and
another launch's VM sweep off the worktree and VM the recheck is using, lets `just kill <id>` stop
the recheck, and makes a second recheck of the same run refuse. When the recheck ends, the run's
liveness is what it was before.

## Files to change

All are builder steps (`guard_builder`'s `writes` names every protected path under `.claude/skills/sssf/`).

### 1. `.claude/skills/sssf/templates/adws/adw_modules/tracer.py`

- `Tracer.__init__` takes `recheck: bool = False` (after `data_root`) and stores `self.recheck`.
  No other new state.
- `session_start`: when `self.recheck`, return at once. The row exists; neither `status` nor
  `adw_name` is written.
- `session_request`: when `self.recheck`, return at once. The recheck's reason stays in the
  `request` phase's log event.
- `session_finish`: when `self.recheck`, do only this and return:
  - `self.event(EventRecord(adw_id=adw_id, phase_id="", type="log", name="quality_recheck", payload={"passed": ok}))`
  - `self.process_end(adw_id, os.getpid())` (add `import os`).

  It must not run the `UPDATE sessions`, `phases_close_open` or `processes_end_all`.
- `process_start` and `process_end` are not changed.
- Docstrings: the class docstring says what `recheck` does in one or two sentences;
  `session_finish` says a recheck tracer records its result and ends only its own process row.
- `Tracer(db, os.devnull)` callers (`kill.py`, `worktree.py`, `trial.py`) keep the default and are
  not touched.

### 2. `.claude/skills/sssf/templates/adws/adw_modules/session.py`

- New `class RecheckRefused(SystemExit)`, beside `HostAgentsRefused`: "the run named by a recheck's
  `--adw-id` is still going".
- New helper `_refuse_live_recheck(db: str, adw_id: str) -> None`: if
  `adw_id in worktree.live_runs(db)`, raise `RecheckRefused` with a message that names the run and
  says to wait for it or stop it with `` `{just(f'kill {adw_id}')}` ``, and that no check ran and
  nothing of the run was changed.
- In `ensure`, inside the existing first `try` (so a `WorktreeError` from `_db_path` still becomes
  `SystemExit`), after the `host_checks` / `host_agents` call:
  - `recheck = agentless and bool(adw_id) and bool(worktree._query(_db_path(cfg.observability.db),
    "select 1 from sessions where adw_id=?", adw_id))`
  - `if recheck: _refuse_live_recheck(_db_path(cfg.observability.db), adw_id)`. This is before
    `sandbox.prepare`, the lock, `worktree.enter` and `_start`.
- Inside `with worktree.launching():`, before `budget.check_launch(cfg)`, call
  `_refuse_live_recheck(...)` again when `recheck`. The lock is held until this process's own row is
  written, so two rechecks started together can't both pass. `RecheckRefused` is a `SystemExit` and
  must pass through the `except` below untouched (that `except` names only `WorktreeError` and the
  budget stops; keep it so).
- `_start(cfg, adw_id, place, recheck=False)`: pass `recheck=recheck` to `Tracer(...)`. `ensure`
  passes its `recheck`.
- After `run.console.session_started(...)`, when `recheck`:
  `run.console.note(f"rechecking run {adw_id}: these checks report their own result, and the run's status stays {status}")`,
  with `status` from `worktree._status(cfg.observability.db, adw_id)` (the db path is anchored by then).
- Docstrings: the module docstring and `ensure`'s docstring gain one sentence each: an agentless
  launch that names an existing run is a recheck; it is refused while `live_runs` lists the run, and
  its tracer never writes the run's status or ends the run's process rows.

### 3. `.claude/skills/sssf/templates/adws/adw_quality.py`

- No logic change. `run.finish()` still returns 0 on pass, and a failed quality phase still raises,
  so the exit code is non-zero.
- Module docstring: replace "`--adw-id` naming a VM run reruns the checks in a new VM of that run."
  with text that also says the recheck records its own result (`quality_recheck` in the trace),
  leaves the run's status as it was, and is refused while the run is still going.
- `--adw-id` help text: "recheck an existing run (its status is left alone), or pin a new session's id".

### 4. `.claude/skills/sssf/tests/test_quality_recheck.py` (new)

Follow `tests/test_host_code.py`: import `rig`, `Rig`, `OFF`, `set_repo_yaml`, `host_run`, `git`,
`session`, `worktree`, `quality` from `test_host_agents`; `vm_run`, `checks`, `cfg_here` from
`test_host_code`; `Tracer` from `adw_modules.tracer`; `QualityResult` the way
`tests/test_adw_commit_messages.py` imports it. The rig builds its config from the shipped
`templates/sssf.config.yaml`; do not add a test-only config. The db is
`rig.root / "adws/adw_data/sssf.db"`. Give the file a docstring with the command that runs it, as
the other test files do.

Helpers: `row(db, adw_id)` returns the whole `sessions` row; `open_rows(db, adw_id)` returns the
run's `processes` rows with `ended_at IS NULL`; `recheck_events(db, adw_id)` returns the payloads
of events named `quality_recheck`, oldest first; `mark(db, adw_id, ok)` calls
`Tracer(db, os.devnull).session_finish(adw_id, ok=ok)` to record a status the way a chain does;
`failing(_run)` returns `QualityResult(passed=False, failures=["1 check failed"])`. Do not use
`suite(False)` for a failing recheck: `suite` puts a `True` in front for a chain's dry run, so the
recheck's only `run_quality` call would pass.

Tests (each named bar item is one test or one parametrized test):

1. **A failed run stays failed and unmergeable** — parametrized `("vm", OFF)` and
   `("host", "sandbox: openshell\nhost_agents: true\n")`. Make the run, `mark(..., ok=False)`, set
   the repo.yaml, launch `adw_quality` with `adw_id=<it>` from `rig.root` with passing checks.
   Assert it returns 0, the checks ran, the `sessions` row is equal to the row before,
   `worktree._status` is `fail`, and `worktree.merge(cfg_here(rig), adw_id)` raises `WorktreeError`
   matching "only a successful run". Red on `5e96538`.
2. **A successful run stays successful when the recheck fails** — run with status `success`;
   `monkeypatch.setattr(quality, "run_quality", failing)`; the launch raises `RuntimeError`
   matching "quality failed" (at the command line that is a non-zero exit); the `sessions` row is
   unchanged and `_status` is `success`. Red on `5e96538`.
3. **A live run is refused** — make a worktree run, then
   `Tracer(db, os.devnull).process_start(adw_id, "adw", "", os.getpid(), "adw_simple_sdlc.py")` so
   `worktree.live_runs(db)` lists it. Take `rig.trace_counts()`, `len(rig.vms)`, `open_rows`, the
   `sessions` row. The launch raises `session.RecheckRefused`; the message has the adw_id and
   `kill`. Assert trace counts, VMs, open rows and the `sessions` row are all unchanged, `checks` is
   empty, and `live_runs` still lists the run. Run it for a VM run under `OFF` and a host run under
   `host_agents: true`. Red on `5e96538`.
4. **The result is in the trace** — after a passing recheck of a run marked `fail`, the last of
   `recheck_events` is `{"passed": True}`; after a failing one, `{"passed": False}`. The recheck's
   `quality` phase row exists under the run with its own status.
5. **Only its own process row ends** — after a recheck of an ended run, `open_rows` is empty and
   the run's earlier rows keep their `ended_at`. With a stale open `adw` row from a dead pid
   (insert one with a pid that is not alive and is not this process's, so `live_runs` does not list
   the run), the recheck runs and that row is still open afterwards.
6. **A kill mid-recheck leaves the status alone** — build `Tracer(db, events_path, recheck=True)`
   for an existing run, `process_start` a row for `os.getpid()` and a second row for another pid,
   call `session_finish(adw_id, ok=False)` twice; the `sessions` row is unchanged, the last
   `quality_recheck` event says `passed: false`, the `os.getpid()` row is ended and the other row
   is still open.
7. **Not a recheck, as on the baseline** — `adw_quality` with no `adw_id`, and with an `adw_id` no
   session holds, ends with a `sessions` row of status `success`; with `failing` checks, `fail`.
8. **A chain still sets the status** — a run marked `fail`, resumed by its own chain
   (`rig.launch("adw_plan_build_test_quality", "again", adw_id=...)` as
   `test_a_chains_quality_phase_still_runs_in_its_vm` does), ends `success`; a chain whose quality
   phase fails ends `fail`.

### 5. `.claude/skills/sssf/tests/test_tracer.py`

Add one unit test beside the existing ones: a default `Tracer` behaves as before (`session_start`
on an existing row sets `running`, `session_finish` sets the status and ends every open row). The
recheck tracer is covered by test 6 above; don't copy it here.

### 6. Docs

- `.claude/skills/sssf/references/config.md`, section "Keeping every agent in the VM
  (`host_agents`)": after "opens a new VM and runs every check there." delete the sentence that
  starts "The recheck joins the run's session, so for now" and ends "read its own report before
  merging." Put in its place: a recheck reports its own result (the console, the exit code, and a
  `quality_recheck` event in the trace under the run) and does not change the run's status, so a
  failed run stays failed for `just merge`; and a recheck of a run that is still going is refused:
  wait for it or `just kill` it. This holds under `host_agents: true` as well.
- Same file, the `host_agents` row of the settings table: after "its checks run in a new VM." add
  "The recheck reports its own result and leaves the run's status as it was."
- `docs/open.md`: delete the P2 row that starts "`just quality --adw-id <id>` joins the run's
  session". Touch no other row.
- No `CHANGELOG.md` exists. `docs/guide/`, the cookbooks and the template `justfile` do not
  describe `just quality --adw-id`, so they need no edit.

For the documenter: the `app_docs/` write-up of run ecc36f8a describes the old behaviour (a passing
recheck sets a failed run to `success`; a recheck marks a live run finished). The builder does not
edit `app_docs/`; the documenter notes it in this change's write-up.

## Verification

From the repo root, the way the repo's own build check runs pytest:

```
uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_quality_recheck.py tests/test_tracer.py tests/test_host_code.py tests/test_host_agents.py tests/test_worktree.py tests/test_session_files.py -q -p no:cacheprovider -m "not pushes and not host_only"
```

- Before the code change, tests 1 to 6 of `tests/test_quality_recheck.py` fail on `5e96538` (write
  the tests first and see them red); tests 7 and 8 pass on both.
- After it, the whole command exits 0. Leave the full suite to the verify phase.
- Read the changed `config.md` paragraph once more: the words "for now" are gone from it, and
  `grep -c "joins the run's session" docs/open.md` prints 0.

## Out of scope

Old holes this change leaves open, and the two narrow things it gives up; a reviewer files them as such.

- An agent that writes `sssf.db` directly can set any status. See the threat model.
- An engineer-written agentless ADW (`session.ensure(..., agentless=True)`) that resumes an
  existing run is now a recheck too, so it never sets that run's status. `adw_quality` is the only
  agentless ADW SSSF ships (`test_only_quality_is_agentless`).
- A recheck never sets the run's status to `running`. `live_runs` on the other host (the operator
  container and the machine share the trace, not their pids) counts a run live only by that status,
  so it does not count a recheck going on this host, and a launch there may sweep the recheck's VM.
  On the baseline the recheck set `running` and was counted.
- A recheck of a live **plain** run (no worktree) is not refused: `live_runs` lists only worktree
  runs, and the brief ties "live" to `live_runs`. Its status and process rows are still left alone.
- `just merge` or `just rebase` started while a recheck of a `success` run is going is not refused
  by this change (`just discard` is, through `live_runs`).
- A recheck killed with `kill -9` leaves its own phase `running` and its own process row open with
  a dead pid. `live_runs` ignores a dead pid on this host; the run's next chain finish closes both.
- The dashboard shows a recheck's phases in the run's phase list without a label of their own. No
  visualizer change here.
- uv reading a worktree's `pyproject.toml` `[tool.uv]`, and a builder's `justfile` in a subfolder.
  `docs/open.md` has both.
- `setup` in a recheck's VM committing, and `close()` bringing that commit back. Not established by
  this plan: `Run.finish` still calls `box.close(stop=True)`, which calls `commits_out()`, in a
  recheck as on the baseline, and `worktree.set_up` still runs in the recheck's VM. Whether a
  commit made there passes the commit check and reaches the run's branch was not traced. The builder
  does nothing about it and adds no `open.md` row; see below.

## For the engineer

- The hub's installed copies under `adws/` (`adws/adw_modules/tracer.py`,
  `adws/adw_modules/session.py`, `adws/adw_quality.py`) are protected and outside the builder's
  `writes`. Until they are synced from the templates after this lands, the hub's own
  `just quality --adw-id` behaves as on `5e96538`.
- The setup-commit question above is open. If a recheck's VM `setup` can commit and `close()` brings
  it back to the run's branch, it wants a `docs/open.md` row; this plan did not find out either way.
