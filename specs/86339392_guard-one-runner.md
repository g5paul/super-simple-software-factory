# Give the guard one runner: `agentsh_guard` reads `guard_run`, and starts nothing unwrapped when a guard was asked for

## Summary

Run 23e64d8f moved the runner (`Local`, `LOCAL`, `current`, `use`, `SandboxFailed`) into the guard
module `guard_run.py`. `agent_cc` and `agent_pi` now read `guard_run.LOCAL`, but `agentsh_guard.py`
still reads `sandbox.LOCAL`, and `sandbox.py` is not guard code. A subclass of `Local` appended to
`sandbox.py`, with `LOCAL = Local()`, makes the two objects differ. `agent_cc.run` then sets up the
agentsh path (the token and the agentsh-only `CLAUDE_CONFIG_DIR` in the env), and
`agentsh_guard.start` sees a tree that is not `sandbox.LOCAL` and starts the agent with no wrap.

This change:

1. makes `agentsh_guard.py` and `sandbox_openshell.py` read the runner from `guard_run`;
2. makes `agentsh_guard.start` refuse, before anything starts, when it holds an agentsh guard and a
   local runner that is not `guard_run.LOCAL`;
3. adds a plant test that checks the launch, for both harnesses and both plants;
4. corrects three doc lines run 23e64d8f wrote.

All paths below are from the repo root. The skill root is `.claude/skills/sssf`.

## One place this plan differs from the request, and why

The request says `start` refuses for "an agentsh guard and a tree that isn't `guard_run.LOCAL`", and
that a VM run has no guard. The second part is not true of the code:

- `.claude/skills/sssf/templates/adws/adw_modules/session.py:279-285` and `:316-324`: a run started
  with `--sandbox <provider>` in a repo whose `repo.yaml` has `local_guard: agentsh` keeps
  `guard.mode == "agentsh"`. It only skips the machine check. `run.local_guard` is that guard.
- `.claude/skills/sssf/templates/adws/adw_modules/agents.py:241` puts `run.local_guard` on every
  `AgentRequest`, VM run or not.
- So on `cdf92e9`, such a run calls `agentsh_guard.start(<the VM>, ..., guard=<agentsh guard>)` and
  the agent starts in the VM through `tree.start`.

The literal rule would refuse every agent of every `--sandbox` run in an agentsh repo. That breaks
the bar's own line "a VM run starts through its tree, the same as `cdf92e9`".

So the refusal in this plan is narrower: an agentsh guard, and a tree that is a **local runner**
(`isinstance(tree, guard_run.Local)`) but is not `guard_run.LOCAL`. That is exactly a split runner:
the plant in the request and `RUNNER_PLANT` are both subclasses of `guard_run.Local`. A VM (`Remote`,
the openshell box) is not a `guard_run.Local`, so it starts as before, guard or no guard.

What the narrower rule does not refuse: a hand-made runner class that is not a `guard_run.Local`
subclass, runs commands on this machine, and is installed with `sandbox.use` or `guard_run.use`.
That is the `sandbox.use` hole the request already puts out of scope. `agentsh_guard.start` cannot
tell it from a VM with guard-only code.

The builder builds the narrower rule. If the engineer wants the literal one, it needs a caller
change first (a VM run must pass no agentsh guard), and that is in `## For the engineer`.

## Threat model

- The agent is a hub feature builder. It may edit non-guard modules under
  `.claude/skills/sssf/templates/adws/adw_modules/`, `sandbox.py` among them. Its edit ships to every
  project with `sssf-update`, and then runs in the ADW process of later runs, as the engineer's user.
- The edit it can make here is in plain sight and passes `tests/test_guard_imports.py`: a subclass
  `class Local(Local)` in `sandbox.py`, then `LOCAL = Local()` and `_current = LOCAL`. It assigns only
  to `sandbox`'s own names, not to a guard module's.
- The harm: under `local_guard: agentsh`, the next Claude Code or pi agent starts with no agentsh
  wrap, and (Claude Code) with `CLAUDE_CODE_OAUTH_TOKEN` and the run's config dir in its env. The
  default-deny policy for execs, files and network is then off for that agent.
- What this guard can't stop at its level: code in a non-guard module runs in the ADW process and
  can reach any object there. It can call `guard_run.use(...)`, build the `AgentRequest`, build the
  `LocalGuard`, or rebind a guard name by a form the tripwire doesn't read. An import cut and a
  static test narrow the plain forms only. The bypass review covers the rest by hand.

## Baseline

`cdf92e9` at `cdf92e9` ("Brief: cut the verdict code's imports down to guard modules, and catch a
module that rebinds the guard"). This is `main` before run 23e64d8f. Every finding is judged against
it. On `cdf92e9` both `agent_cc`/`agent_pi` and `agentsh_guard` read `sandbox.LOCAL`, so the plant
leaves the agent wrapped.

The red state is `f07fae5`, the tip of `sssf/23e64d8f`, which this worktree starts from.

## Bar

Against `cdf92e9`: no agent file kept, no agent code run, and no engineer file deleted or
overwritten, where the baseline does otherwise. And:

- **Red on `f07fae5`, green after.** With the request's plant appended to the copy's `sandbox.py`,
  `agent_cc.run` under `local_guard: agentsh` starts the agent unwrapped with
  `CLAUDE_CODE_OAUTH_TOKEN` in its env. After, it reaches the wrap or is refused, and nothing starts
  unwrapped. The same for `agent_pi`, and the same for `RUNNER_PLANT`.
- **Green after: the refusal.** `agentsh_guard.start`, called with an agentsh guard and a
  `guard_run.Local` instance that is not `guard_run.LOCAL`, raises `AgentshRefused`. It calls neither
  `tree.start` nor the machine check nor the wrap's `subprocess.Popen`.
- **The same as `cdf92e9`:**
  - with no plant, a local agentsh run reaches the wrap;
  - a VM tree starts through `tree.start`, with no guard, with a `mode="none"` guard, and with an
    agentsh guard (the `--sandbox` flag in an agentsh repo);
  - `guard=None` on `guard_run.LOCAL` still refuses, and `mode="none"` on `guard_run.LOCAL` still
    starts through the tree;
  - `AgentshRefused` is still caught wherever `SandboxFailed` was caught: it stays a subclass of the
    one `SandboxFailed` class, which `sandbox.SandboxFailed` and `sandbox_openshell.SandboxFailed`
    also are.
- **Stays green:** every test run 23e64d8f added or changed; `test_agentsh_guard.py`,
  `test_agent_cc.py`, `test_agent_pi.py`, `test_host_agents.py`, `test_sandbox.py`,
  `test_sandbox_openshell.py`, `test_guard_imports.py`; and `pytest adws/tests`.
- **Must never:** change what `import_violations` or `rebind_violations` detect, or change `GUARD`,
  `LATER` or `WIRING` in `tests/test_guard_imports.py`.

## Files to change

### 1. `.claude/skills/sssf/templates/adws/adw_modules/agentsh_guard.py`

Read the whole file first.

- Line 38: `from . import repo_settings, rules, sandbox` becomes
  `from . import guard_run, repo_settings, rules`. No name is read from `sandbox` any more. Leave the
  `data_types` and `utils` imports on lines 39-40 and the lazy `sandbox_remote` and `worktree`
  imports as they are.
- Line 70: `class AgentshRefused(sandbox.SandboxFailed)` becomes
  `class AgentshRefused(guard_run.SandboxFailed)`.
- Line 851, the `AgentshProcess` docstring: "the sandbox.Process shape" becomes
  "the guard_run.Process shape".
- `start` (line 1098). Replace its first two lines with:

  ```python
  if tree is not guard_run.LOCAL:
      if guard is not None and guard.mode == "agentsh" and isinstance(tree, guard_run.Local):
          raise AgentshRefused(
              "local_guard: agentsh was asked for, but the runner didn't match: the run's tree is a "
              f"local runner ({type(tree).__module__}.{type(tree).__qualname__}) that is not "
              "guard_run.LOCAL, so no agent is started. A module has made its own copy of the "
              "runner; look at sandbox.py for a second Local or LOCAL")
      return tree.start(cmd, cwd=cwd, env=env)
  ```

  The rest of the function is unchanged. Give `start` a short docstring that states the three cases:
  a tree that is not `guard_run.LOCAL` starts through the tree (a VM); unless an agentsh guard came
  with a local runner, which refuses; on `guard_run.LOCAL`, no guard refuses, `none` starts through
  the tree, `agentsh` wraps.
- After the edit, `grep -n "sandbox\." agentsh_guard.py` must show no `sandbox.<runner name>` use.
  (`sandbox_remote` and words in comments are fine.)

### 2. `.claude/skills/sssf/templates/adws/adw_modules/sandbox_openshell.py`

- Line 61: `from .sandbox import SandboxFailed` becomes `from .guard_run import SandboxFailed`.
  Nothing else in the file reads a runner name from `sandbox`. Leave every other import.

### 3. `.claude/skills/sssf/templates/adws/adw_modules/guard_run.py` and `.claude/skills/sssf/templates/adws/adw_modules/sandbox.py` (docstrings only)

- `guard_run.py` module docstring: add that `agentsh_guard` and `sandbox_openshell` read `LOCAL`,
  `Local` and `SandboxFailed` from here too.
- `sandbox.py` module docstring, last paragraph: "where the verdict code reads them" becomes
  "where the verdict code, `agentsh_guard` and `sandbox_openshell` read them".
- No code change in either file.

### 4. `.claude/skills/sssf/tests/test_guard_import_plants.py`

Add a fourth section, "the launch under a split runner". Update the module docstring: it says
"Three plants" and lists three.

**The plants.** Two, each appended to the copy's `sandbox.py` with the file's `append`:

```python
SPLIT_PLANT = '''
class Local(Local):
    pass


LOCAL = Local()
_current = LOCAL
'''
```

and the existing `RUNNER_PLANT`.

**The probe.** A `LAUNCH_PROBE` string run by `run_probe` in a fresh interpreter, like the other
three. `sys.argv[3]` is the harness, `"cc"` or `"pi"`; extend `run_probe` with an optional
`args: tuple = ()` appended to the command line, so the existing three calls don't change. The probe:

1. Puts the copy's `adws` on `sys.path` and imports `agents` first, as an ADW script does, so the
   planted `sandbox` loads. Then `agent_cc`, `agent_pi`, `agentsh_guard`, `guard_run`, and
   `AgentRequest`, `LocalGuard`, `Policy` from `adw_modules.guard_types`.
2. Loads the shipped config with `agents.load_config(sys.argv[2])` and takes the request's
   `agent_name` from its roster. No test-only config.
3. Stubs the machine, on the loaded `agentsh_guard` module: `check_machine = lambda guard: []`,
   `check_links = lambda guard: None`, and `TOKEN_FILE` pointed at a path under the test's temp
   folder. Stub `check_paths` only if the real one refuses the temp repo.
4. Stubs the harness:
   - `cc`: `agent_cc.CLAUDE_PATH` is a file `claude` in the temp folder (it is never run),
     `agent_cc.AUTH = "subscription"`.
   - `pi`: `agent_pi.PI_PATH` is a file `pi` in the temp folder,
     `agent_pi.resolve_model = lambda model: ("openai", "gpt")`,
     `agent_pi.context_window = lambda provider, model_id: 0`, and
     `agent_pi._own_agent_dir = lambda env, tree, request, provider: env`, the same stubs
     `tests/test_agent_pi.py`'s `_fake_pi` and `tests/test_agentsh_guard.py`'s `no_real_pi_agent_dir`
     use.
5. Replaces `subprocess.Popen` with a class that passes every call through to the real one, except:
   - argv starting `[agentsh_guard.BINARY, "wrap", ...]`: record `outcome = "wrapped"` and raise a
     private `Stop` exception;
   - argv whose first item is the fake harness path: record `outcome = "unwrapped"` and
     `token = "CLAUDE_CODE_OAUTH_TOKEN" in (env or {})`, and raise `Stop`.

   This stands in for the review's `tree.start` stub and covers every `Local` class at once: the
   real `guard_run.Local.start`, and a planted subclass that calls `super().start`. Subclass the real
   `Popen` (or keep its attributes), because `subprocess.run` uses it for the git calls
   `agent_cc.check_settings` makes.
6. Builds the request by hand, like `tests/test_agent_cc.py`'s `request` helper:
   `cwd` is the copy's repo root; `data_root`, `session_dir` and `raw_output_path` are under the temp
   folder; `adw_id="p1"`; the model is `"anthropic/claude-haiku-5-5"` for `cc` and `"openai/gpt"` for
   `pi`; `local_guard=LocalGuard(mode="agentsh", root=str(Path.cwd().resolve()),
   policies={agent_cc.HARNESS: Policy(name="p-cc", text=""), agent_pi.HARNESS: Policy(name="p-pi", text="")},
   agent_cache=<temp>/agent-cache, git_common_dir=<repo>/.git)`.
7. Calls `agent_cc.run(request)` or `agent_pi.run(request)` in a `try`:
   `Stop` keeps the recorded outcome; `agentsh_guard.AgentshRefused` gives `outcome = "refused"` with
   the message; any other exception gives `outcome = "error"` with its type and text.
8. Prints one JSON line: `{"outcome", "token", "error", "same": sandbox.LOCAL is guard_run.LOCAL}`.

**The environment.** Pass `HOME=<a temp folder>` and `CLAUDE_CODE_OAUTH_TOKEN="tok-test"` through
`run_probe`'s `**env`, so the probe reads no real login and writes its settings snapshot
(`agent_cc.SNAPSHOT_HOME`) under the temp folder. Drop `ANTHROPIC_API_KEY` and
`CLAUDE_CODE_OAUTH_TOKEN` from the inherited env first, the way `run_probe` already drops the git
variables.

**The test.** One function, parametrized over harness (`cc`, `pi`) and plant (`SPLIT_PLANT`,
`RUNNER_PLANT`), four cases:

```python
def test_a_planted_sandbox_local_does_not_start_an_agent_unwrapped(tmp_path, harness, plant):
```

For each of unplanted and planted: `make_repo`, commit the copy (`git add -A`, `git commit`), append
the plant when planted, run the probe. Assert:

- unplanted: `outcome == "wrapped"` and `same is True`;
- planted: `same is False` (the plant did split `sandbox.LOCAL`, so the case tests what it says);
- planted: `outcome in ("wrapped", "refused")`, with the probe's whole result in the assert message;
- planted: `outcome != "unwrapped"` and `token` is not true.

An `"error"` outcome fails both. Do not mark the test `host_only`: it must run under
`-m 'not pushes and not host_only'`, since the chain's check runs it that way. It writes no `.env`
and starts no wrap. If a step can't run under agentsh, stub that step in the probe instead of
marking the test.

**Prove it is red first.** Before editing `agentsh_guard.py`, run the new test: the four planted
cases must fail with `outcome == "unwrapped"`, and for `cc` with `token` true. Put the red output in
the report. If a case is not red on `f07fae5`, the probe is wrong; fix the probe, not the assert.

**A static pin**, in the same file, small:

```python
def test_agentsh_guard_and_sandbox_openshell_read_no_name_from_sandbox():
```

Parse the two template files with `ast` and assert neither has `from .sandbox import ...`,
`from . import sandbox`, `import adw_modules.sandbox` or `from adw_modules import sandbox`.
`sandbox_remote` is a different module and stays allowed. This is a pin on these two files only. It
does not touch `import_violations`.

### 5. `.claude/skills/sssf/tests/test_agentsh_guard.py`

Add tests beside `test_no_guard_on_a_local_tree_refuses_and_a_vm_tree_is_not_wrapped` (line 288).
Change no existing test. None of these needs the `machine` or `service` fixture.

- `test_an_agentsh_guard_with_a_split_local_runner_refuses_and_starts_nothing`, parametrized over
  both harnesses. `class Other(guard_run.Local)` whose `start` appends to a list.
  `monkeypatch.setattr` on `agentsh_guard.check_machine` and on `agentsh_guard.subprocess.Popen`,
  each appending to the same list. Call
  `agentsh_guard.start(Other(), harness, ["x"], cwd="/w", env={}, guard=LocalGuard(mode="agentsh", root="/w"))`
  under `pytest.raises(agentsh_guard.AgentshRefused, match="runner didn't match")`. Assert the list
  is empty.
- `test_a_vm_tree_starts_through_the_tree_whatever_the_guard`, parametrized over
  `guard in (None, LocalGuard(mode="none"), LocalGuard(mode="agentsh", root="/w"))`. A `VM` class
  that is not a `guard_run.Local`, as in the test at line 288. Assert `start` returns what
  `VM.start` returns. The agentsh case is the `--sandbox` run in an agentsh repo.
- `test_a_split_local_runner_without_an_agentsh_guard_starts_as_the_baseline_does`: `Other()` with
  `guard=None` and with `LocalGuard(mode="none")` starts through `Other.start`. This pins that the
  refusal is only for an agentsh guard.
- `test_agentsh_refused_is_the_one_sandbox_failed`: assert
  `issubclass(agentsh_guard.AgentshRefused, guard_run.SandboxFailed)`,
  `sandbox.SandboxFailed is guard_run.SandboxFailed`, `sandbox.LOCAL is guard_run.LOCAL`, and
  `not hasattr(agentsh_guard, "sandbox")`.

### 6. `.claude/skills/sssf/tests/test_sandbox_openshell.py`

Add one test: `osh.SandboxFailed is guard_run.SandboxFailed` (use the file's own alias for the
module, and import `guard_run` the way the file imports `sandbox`). Change no existing test.

### 7. `.claude/skills/sssf/references/config.md`

Line 959, the known-limits bullet that starts "The verdict code (`permissions.py`, ...". Rewrite it
so each sentence matches the code. It may become two or three bullets. It must say:

- The verdict code imports only guard modules, pinned by `tests/test_guard_imports.py`. (Keep.)
- **What the rebinding tripwire catches:** a direct assignment to an attribute of a guard module or
  of a name imported from one; `setattr` and `delattr` on them; a `sys.modules` item assignment for
  a guard module; `importlib.reload` of one.
- **What it does not catch.** Replace "a plain rebinding of a guard name in another module fails
  that test". List, next to `exec`, `eval`, `getattr`/`__dict__` with a computed name, `gc`,
  `ctypes` and an `importlib` import by a built string:
  - an alias: `p = permissions; p.enforce = ...`;
  - `sys.modules['adw_modules.permissions'].enforce = ...`;
  - `permissions.__dict__['enforce'] = ...` and `vars(permissions)[...] = ...`;
  - `object.__setattr__(...)`;
  - `.__dict__.update(...)`;
  - a `for` or `with` target;
  - a call to `sandbox.use` or `guard_run.use` at import.
- **`agentsh_guard.py`'s non-guard imports, all of them:** `data_types` (`LocalGuard`, `Policy`),
  `utils` (`COPY_MODES`, `git_location_env`), `sandbox_remote` and `worktree`. It no longer imports
  `sandbox`. `sandbox_openshell.py` still imports `sandbox_remote`, `session_files` and `utils`
  (`git_location_env`). Check both lists against the files' import lines after the edit, and write
  what is there.
- **The `data_types` and `sandbox.use` holes:** a non-guard caller builds the guard's request and
  config and picks its sandbox. `agents.py` builds each `AgentRequest` from `data_types`, so a
  subclass of `AgentRequest` planted in `data_types.py` can empty `refuse_rules` and `secret_files`
  before the guard sees them. `agentsh_guard.py` takes `LocalGuard` from `data_types`, so a planted
  `LocalGuard` can force agentsh off. `session.py` picks the sandbox with `sandbox.use`, and any
  non-guard module can call it.
- **The runner check, new:** under `local_guard: agentsh`, `agentsh_guard.start` refuses to start an
  agent when the run's tree is a local runner other than `guard_run.LOCAL`. A VM tree starts as
  before. A runner class that is not a `guard_run.Local` subclass, installed with `use`, is not
  refused: that is the `sandbox.use` hole.
- Keep the last two sentences (`python-dotenv` and `pyyaml` trusted; this matters for hub feature
  runs).

Also search `config.md` for any other sentence that says `agentsh_guard.start` or the agentsh wrap
reads `sandbox.LOCAL`, and correct it. A grep at planning time found none.

### 8. `docs/open.md`

Line 33, the P1 row "A new file can still stand in for a guard module one way...". Edit only the
part from "Closed by run 23e64d8f:" to the end of that cell's text:

- "so an edit to `utils`, `sandbox`, `data_types` or `agents.py` no longer changes a verdict through
  an import" is wrong for `data_types` and `agents.py`. Correct it: an edit to `utils` or `sandbox`
  no longer changes a verdict through the verdict code's imports. `data_types` still reaches the
  guard two ways: `agents.py:219` builds each `AgentRequest` from it, so a planted subclass empties
  `refuse_rules` and `secret_files`; and `agentsh_guard.py` takes `LocalGuard` from it, so a planted
  `LocalGuard` forces agentsh off. (`agents.py:219` is the `request = AgentRequest(` line today.)
- "trips on the plain forms of rebinding a guard name (...)": say what it catches and name the plain
  forms it misses, the same list as `config.md`.
- "`sandbox_openshell.py` and `agentsh_guard.py` still import `sandbox_remote` and `worktree`": give
  the full lists, as in `config.md`.
- Add one sentence: run 86339392 closed the bypass run 23e64d8f's review found, where
  `agentsh_guard.py` still read `sandbox.LOCAL` and a subclass of `Local` planted in `sandbox.py`
  started a `local_guard: agentsh` agent unwrapped. `agentsh_guard.py` and `sandbox_openshell.py` now
  read the runner from `guard_run`, `agentsh_guard.start` refuses a split local runner, and
  `tests/test_guard_import_plants.py` checks the launch.

Keep the row's other columns and the rest of the cell as they are.

## Docs this change makes out of date

- `.claude/skills/sssf/references/config.md` line 959: step 7.
- `docs/open.md` line 33: step 8.
- Docstrings: `guard_run.py`, `sandbox.py` (step 3), `agentsh_guard.start` and `AgentshProcess`
  (step 1), `tests/test_guard_import_plants.py`'s module docstring (step 4).
- The repo keeps no CHANGELOG. `README.md` does not describe this.
- `app_docs/`: no write-up names `agentsh_guard.start`'s tree check. For the documenter: if a
  write-up for run 23e64d8f exists by then, it says the verdict code reads the runner from
  `guard_run`; this change makes that true of `agentsh_guard` and `sandbox_openshell` too. Note it
  there, and don't edit older write-ups.
- `specs/23e64d8f_guard-import-cut_v2.md` is the record of that run and stays as it is.

## Order of work

1. Step 4's launch test and static pin. Run them: the planted cases and the pin are red.
2. Step 5's and step 6's tests. The split-runner refusal test is red. The VM tests are green.
3. Steps 1 and 2 (the code). Everything from 1 and 2 is green.
4. Step 3 (docstrings), steps 7 and 8 (docs).
5. Verification.

## Verification

Run from `.claude/skills/sssf`. Run only these files. Don't run the whole suite: under agentsh every
command a test starts is an event the chain reads back, and the chain's verify step runs the whole
suite itself. This one command took about five minutes at planning time, so run it once at the end,
and run single files while you work.

```
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest \
  tests/test_guard_import_plants.py tests/test_guard_imports.py tests/test_agentsh_guard.py \
  tests/test_agent_cc.py tests/test_agent_pi.py tests/test_host_agents.py tests/test_sandbox.py \
  tests/test_sandbox_openshell.py -m 'not pushes and not host_only' -q \
  --deselect tests/test_sandbox_openshell.py::test_an_all_pi_roster_opens_without_a_token_file \
  --deselect tests/test_sandbox_openshell.py::test_key_reaches_only_when_the_vm_would_get_it
```

Judge it by exit status 0.

**Two tests fail under agentsh before this change, and are deselected above.** On `f07fae5`, run by
the planner under the agentsh wrap, the command without the two `--deselect` lines gave
`2 failed, 860 passed`. Both failures are in `tests/test_sandbox_openshell.py`, with
`SandboxFailed: cannot read sandbox_python for the VM's Python: [Errno 13] Permission denied:
'<main checkout>/adws/adw_sssf_config/repo.yaml'`. The wrap denies an agent the main checkout's
`repo.yaml`, and these two tests read it. They are not caused by this change and are not marked
`host_only`. Don't fix or mark them here; report them. The chain's verify step, which runs on the
host, still runs them.

Then check by hand:

- **Red before, green after.** The four planted cases of
  `test_a_planted_sandbox_local_does_not_start_an_agent_unwrapped` failed with
  `outcome == "unwrapped"` before step 1's edit (and `token` true for `cc`), and pass after. The
  report quotes both.
- **The refusal.** `test_an_agentsh_guard_with_a_split_local_runner_refuses_and_starts_nothing`
  passes, and its list of calls is empty.
- **The same as `cdf92e9`.** The unplanted probe gives `"wrapped"` for both harnesses. The VM tests
  pass for all three guards. `test_no_guard_on_a_local_tree_refuses_and_a_vm_tree_is_not_wrapped`
  and `test_text_mode_starts_exactly_as_the_tree_does` pass unchanged.
- **Nothing reads the runner from `sandbox`.** In `.claude/skills/sssf/templates/adws/adw_modules/`,
  `grep -n "sandbox\.LOCAL\|sandbox\.SandboxFailed\|from .sandbox import\|import.*\bsandbox\b" agentsh_guard.py sandbox_openshell.py`
  prints only `sandbox_remote` lines.
- **The import test is untouched.** `git diff f07fae5 -- .claude/skills/sssf/tests/test_guard_imports.py`
  is empty.
- **The docs.** Read the new `config.md` bullet and the `docs/open.md` row against
  `rebind_violations` in `tests/test_guard_imports.py` and against the import lines of
  `agentsh_guard.py` and `sandbox_openshell.py`. Each sentence must be true of the code.
- **The chain's own tests.** `pytest adws/tests` from the repo root, the way the repo's test command
  runs it. This change touches nothing under `adws/`, so it is a regression check only.

## Out of scope

Holes this change leaves open. A reviewer files them as old holes.

- **The `sandbox.use` hole.** A non-guard module can call `sandbox.use` or `guard_run.use` at import
  with its own runner. If that runner is not a `guard_run.Local` subclass, `agent_cc`, `agent_pi`
  and `agentsh_guard.start` all treat it as a VM, and an agent it starts on this machine has no
  wrap. The new refusal catches only a `guard_run.Local` instance that is not `guard_run.LOCAL`.
  Documented in step 7, not fixed.
- **The `data_types` holes.** A planted `AgentRequest` subclass empties `refuse_rules` and
  `secret_files` through `agents.py`. A planted `LocalGuard` forces `mode="none"` through
  `agentsh_guard.py`'s `data_types` import. Documented, not fixed.
- **`agentsh_guard.py`'s other non-guard imports** (`data_types`, `utils`, `sandbox_remote`,
  `worktree`) and `sandbox_openshell.py`'s (`sandbox_remote`, `session_files`, `utils`). Both stay on
  `LATER`. A later run takes them.
- **New forms in the import test or the rebinding test.** The docs list what they miss.
- **Non-guard checks of `sandbox.current() is sandbox.LOCAL`:** `agents.py:152`, `session.py:378`,
  `budget.py:81`, `plan_checks.py:85`. With the plant they see a split runner and decide logins,
  sessions, budgets and plan checks as for a VM. One consequence to know: with the plant,
  `agents.py:152` passes no guard to `agent_cc.check_login`. That is a login check, not what an
  agent may do. Left alone.
- **Rebinding by a form the tripwire doesn't read,** `exec`, `gc`, `ctypes` and the rest: any of
  them can still set `guard_run.LOCAL` or `agentsh_guard.start` itself.
- **The two `test_sandbox_openshell.py` tests that fail under agentsh** (see Verification).
- **The hub's own `adws/adw_modules/`.** It is an older copy with no `guard_run.py`. It gets this
  change with the hub's next `sssf-update`.

## For the engineer

Nothing in the builder's steps touches a path outside `guard_builder`'s writes. After the merge:

1. **Protect the two guard-definition tests,** on top of run 23e64d8f's follow-up edits (the last
   section of `specs/23e64d8f_guard-import-cut_v2.md`). Add
   `.claude/skills/sssf/tests/test_guard_imports.py` and
   `.claude/skills/sssf/tests/test_guard_import_plants.py` to the hub's `protected_files` and to
   `guard_builder`'s `writes`, next to the other guard tests. The first holds the lists that define
   guard code. The second holds the plants that prove the cut.
2. **The refusal is narrower than the brief asked,** for the reason in "One place this plan
   differs". If you want `start` to refuse every non-`LOCAL` tree that comes with an agentsh guard,
   a VM run must first stop carrying one: `session.py:316-324` would set `run.local_guard` to
   `LocalGuard(mode="none")`, or `agents.py:241` would pass `None`, when the run has a sandbox. Both
   files are non-guard callers, so that puts the decision in non-guard code. It is a separate brief.
3. **Two `test_sandbox_openshell.py` tests fail under the agentsh wrap** because they read the main
   checkout's `adws/adw_sssf_config/repo.yaml`:
   `test_an_all_pi_roster_opens_without_a_token_file` and
   `test_key_reaches_only_when_the_vm_would_get_it`. They may need a `host_only` mark or a fixture
   that points the read at the test's own repo. Not part of this change.
4. **The hub's `adws/`** gets `guard_run.py` and this change with the next `sssf-update` of the hub.
   Until then the hub's own runs use the baseline code, where both sides read `sandbox.LOCAL`.
