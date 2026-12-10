# Give the guard one runner: agentsh_guard reads guard_run, and starts nothing unwrapped when a guard was asked for

Run it with `--worktree --base cdf92e9`, started from a branch at `sssf/23e64d8f`, so the worktree carries run 23e64d8f's commits and the baseline is `main` before that run. It fixes the bypass the `bypass-reviewer` found in run 23e64d8f, and corrects three doc lines that run wrote. The two runs merge together.

## What's wrong

Run 23e64d8f moved the runner (`Local`, `LOCAL`, `current`, `use`, `SandboxFailed` and the protocols) from `sandbox.py` into the new guard module `guard_run.py`. `sandbox.py` re-exports the names. The verdict code now reads the runner from `guard_run`, but `agentsh_guard.py`, which the run didn't change, still reads it from `sandbox`:

- `agent_cc.py:771-773` (on `sssf/23e64d8f`) takes `tree = guard_run.current()`, and when `tree is guard_run.LOCAL` and the roster asks for agentsh, sets up the agentsh path: the token in the env and the run's agentsh-only `CLAUDE_CONFIG_DIR`. `agent_pi.py:853` does the same.
- `agentsh_guard.start` (`agentsh_guard.py:1098-1100`) then checks `if tree is not sandbox.LOCAL: return tree.start(cmd, cwd=cwd, env=env)`, starting the agent with no wrap.
- `agentsh_guard.py:70` defines `class AgentshRefused(sandbox.SandboxFailed)`, and `sandbox_openshell.py:61` imports `SandboxFailed` from `sandbox`.

`sandbox.py` isn't guard code, and a hub feature builder may edit it. Appending this to it makes `sandbox.LOCAL` a different object from `guard_run.LOCAL`:

```python
class Local(Local):
    pass


LOCAL = Local()
_current = LOCAL
```

With it, `agent_cc.run` under `local_guard: agentsh` takes the agentsh path, then `agentsh_guard.start` starts the agent unwrapped, with `CLAUDE_CODE_OAUTH_TOKEN` and the config dir in its env. `agent_pi` does the same. On `cdf92e9` both sides read `sandbox`, so the same plant leaves the agent wrapped. `tests/test_guard_import_plants.py`'s `RUNNER_PLANT` causes it too. The test misses it because it asserts only the `enforce` verdict.

Run 23e64d8f also wrote three doc lines that say more than the code does:
- `references/config.md`, the known-limits line that starts "The verdict code (`permissions.py`, ...", says "a plain rebinding of a guard name in another module fails that test". The bypass review found plain forms the tripwire passes, among them `p = permissions; p.enforce = ...`, `sys.modules['adw_modules.permissions'].enforce = ...`, `permissions.__dict__['enforce'] = ...`, `vars(permissions)[...]`, `object.__setattr__(...)`, `.__dict__.update(...)`, a `for` or `with` target, and a call to `sandbox.use` or `guard_run.use` at import.
- The same line says `agentsh_guard.py` still imports `sandbox_remote` and `worktree`. It also imports `sandbox`, `data_types` (`LocalGuard`, `Policy`) and `utils` (`COPY_MODES`, `git_location_env`).
- `docs/open.md`'s P1 row says an edit to `data_types` or `agents.py` "no longer changes a verdict through an import". A subclass of `AgentRequest` planted in `data_types.py` still empties `refuse_rules` and `secret_files`, through `agents.py:219`, before the guard sees them. A planted `LocalGuard` can still force agentsh off.

## The change

1. **`agentsh_guard.py` and `sandbox_openshell.py` take the runner from `guard_run`.** That means `LOCAL`, `SandboxFailed` and any other runner name they use, with no runner name read from `sandbox`. The other imports of these two files stay as they are.
2. **`agentsh_guard.start` refuses, and starts nothing, when it's given an agentsh guard and a tree that isn't `guard_run.LOCAL`.** It raises `AgentshRefused` with a message that says the runner didn't match. A call with no guard, a VM run for instance, starts the tree as before. This keeps the agent wrapped even if some later change splits the runner again.
3. **The plant test checks the launch, not only `enforce`.** `tests/test_guard_import_plants.py` gets a case, run for both `agent_cc` and `agent_pi`, that plants the code above, and separately `RUNNER_PLANT`, in a copy of `templates/adws/`, then starts an agent under `local_guard: agentsh`. It asserts that the agentsh wrap is reached, or that the start is refused, and that nothing starts unwrapped. Stub the machine check and `tree.start` the way the bypass review did, so the test needs no agentsh install.
4. **The docs say what the code does.**
   - `config.md`: the tripwire catches a direct assignment to an attribute of a guard module or of a name imported from one, `setattr` and `delattr` on them, a `sys.modules` item assignment for a guard module, and `importlib.reload` of one. List the forms above as not caught, next to `exec` and the rest. Name all of `agentsh_guard.py`'s non-guard imports. Add the `data_types` and `sandbox.use` holes: a non-guard caller builds the guard's request and config and picks its sandbox.
   - `docs/open.md`: correct the P1 row's `data_types` sentence to match.

Change nothing in what the import test or the rebinding test detects. A test that reads code can't catch every way to rebind a name, and the bypass review covers the rest.

## The bar

- **Red on `sssf/23e64d8f`, green after: the plant above.** On `sssf/23e64d8f`, `agent_cc.run` under `local_guard: agentsh` starts the agent unwrapped, with `CLAUDE_CODE_OAUTH_TOKEN` in its env. After, it reaches the wrap or is refused. The same holds for `agent_pi`, and for `RUNNER_PLANT`.
- **Green after: the refusal.** `agentsh_guard.start`, called with a guard and a tree that is not `guard_run.LOCAL`, raises `AgentshRefused` and calls neither `tree.start` nor the wrap.
- **The same as `cdf92e9`:**
  - with no plant, a local agentsh run reaches the wrap
  - a VM run (no guard) starts through its tree
  - `AgentshRefused` is still caught wherever `SandboxFailed` was caught
- **Stays green:**
  - every test run 23e64d8f added or changed
  - `test_agentsh_guard.py`, `test_agent_cc.py`, `test_agent_pi.py`, `test_host_agents.py`, `test_sandbox.py`, `test_sandbox_openshell.py`
  - `test_guard_imports.py`
  - the chain's own tests (`pytest adws/tests`)

## Running the tests

From `.claude/skills/sssf`, run only the test files this change touches and the ones the bar names, with `-m 'not pushes and not host_only'`. Don't run the whole suite: the chain's verify step does that. Under agentsh, every command a test starts becomes an event, and the chain reads every event back after the build. In run 23e64d8f, whole-suite runs made that read take most of the build's 99 minutes.

## Out of scope

- **New forms in the import or rebinding tests.** The docs list what they miss.
- **Non-guard checks of `sandbox.current() is sandbox.LOCAL`:** `agents.py:152`, `session.py:378`, `budget.py:81`, `plan_checks.py:85`. They decide logins, sessions, budgets and plan checks, not what an agent may do. Leave them unless a guard test needs one changed.
- **`agentsh_guard.py`'s other non-guard imports** (`data_types`, `utils`, `sandbox_remote`, `worktree`). A later run takes them, as run 23e64d8f's spec said.
- **The `data_types` and `sandbox.use` holes.** They're documented here, not fixed.

## For the engineer, after the merge

On top of run 23e64d8f's follow-up edits (its spec's last section), protect `tests/test_guard_imports.py` and `tests/test_guard_import_plants.py`. The first holds the lists that define guard code, and the second holds the plants that prove the cut. Add them to the hub's `protected_files` and `guard_builder`'s writes, next to the other guard tests.
