# Cut the verdict code's imports down to guard modules, and catch a module that rebinds the guard

All module paths below are under `.claude/skills/sssf/templates/adws/adw_modules/` unless a full path is given. Tests are under `.claude/skills/sssf/tests/`.

## Problem

A hub feature run may edit any `adw_modules` file that isn't guard code, and the guard imports 14 of them. A change to `utils.agent_env` hands an agent a secret; a change to `sandbox.Local.run` reports a clean `git status` to `permissions.enforce`; a change to `data_types` drops `protected_files`. None of those files goes through the guard chain. A non-guard module can also rebind the guard in the same process without importing anything.

The engineer chose the design on 2026-12-10: a narrow import cut plus two tests. This plan settles the details.

## Threat model

- The agent is a hub feature-run builder (`just simple-sdlc`). It runs as the engineer's user. It may write every file `protected_files` doesn't name, which includes every non-guard module in `.claude/skills/sssf/templates/adws/adw_modules/` and every `templates/adws/adw_*.py`. Its edit ships to every project with the next `sssf-update`, and reaches the hub's own `adws/` the same way.
- **Stopped by this change:** an edit to a non-guard module that changes a verdict *because the verdict code imports that module*. After the cut, the verdict code imports nothing an unlisted agent may write.
- **Tripped by this change, not stopped:** an edit to a non-guard module or an ADW script that rebinds a guard name in plain sight (`permissions.enforce = ...`, `setattr`, `sys.modules[...] = ...`, `importlib.reload`). A test fails on it.
- **Not stopped at this level:**
  - Every `adw_modules` file an ADW script imports runs in the ADW process as the engineer's user. It can still reach the guard through `exec`, `eval`, `getattr`/`__dict__` with a computed name, `gc`, `ctypes`, or an `importlib` import by a built string. Only the bypass review reads for those.
  - The callers that hand the guard its inputs are not guard code: `agents.py` builds each `AgentRequest` and passes `run.cfg` to `permissions.enforce`; `session.py` picks the sandbox with `sandbox.use`. A plant there can pass a different config or a different box. That is the "runs in the same process" half, and no import cut closes it.
  - `sandbox_openshell.py` and `agentsh_guard.py` still import `sandbox_remote`, `worktree` and (for now legitimately, see below) other modules. A later run takes them.
  - Third-party packages (`pydantic`, `python-dotenv`, `pyyaml`) are outside the repo and outside this guard.

## Baseline

`main` at `cdf92e9`. Every finding is judged against that commit.

Facts read at the baseline that differ from the request's summary, so a reviewer doesn't chase them:

- `permissions.py` does not call `utils.own_uv_run`; line 990 only names it in a comment. No verdict module imports `own_uv_run`, `host_python`, `lookup_env` or `copy_installs`, so they stay in `utils.py`.
- `agent_pi.py` also imports `now_iso` from `utils` (tool-call row timestamps).
- `agent_cc.py` and `agent_pi.py` take `AgentRequest`, `AgentResult` and (cc) `UsageBreakdown` from `data_types`. `AgentRequest` carries `refuse_rules`, `secret_files`, `agent_env` and `local_guard`, which decide verdicts.
- `permissions._secret_patterns` lazily imports `repo_settings` (non-guard, 242 lines; it imports only `rules`, `yaml` and `pydantic`).
- The config is loaded by `agents.load_config` (non-guard), which builds `data_types.SSSFConfig`.

## Files

New:

- `.claude/skills/sssf/templates/adws/adw_modules/guard_run.py`
- `.claude/skills/sssf/templates/adws/adw_modules/guard_env.py`
- `.claude/skills/sssf/templates/adws/adw_modules/guard_types.py`
- `.claude/skills/sssf/tests/test_guard_imports.py`
- `.claude/skills/sssf/tests/test_guard_import_plants.py`

Changed:

- `.claude/skills/sssf/templates/adws/adw_modules/permissions.py`
- `.claude/skills/sssf/templates/adws/adw_modules/gates.py`
- `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`
- `.claude/skills/sssf/templates/adws/adw_modules/agent_pi.py`
- `.claude/skills/sssf/templates/adws/adw_modules/sandbox.py`
- `.claude/skills/sssf/templates/adws/adw_modules/utils.py`
- `.claude/skills/sssf/templates/adws/adw_modules/sandbox_remote.py`
- `.claude/skills/sssf/templates/adws/adw_modules/data_types.py`
- `.claude/skills/sssf/templates/adws/adw_modules/agents.py`
- `.claude/skills/sssf/tests/conftest.py`
- the 16 other test files change 6 names, all under `.claude/skills/sssf/tests/`
- `.claude/skills/sssf/references/config.md`
- `.claude/skills/sssf/cookbooks/update_modules.md`
- `.claude/skills/sssf/cookbooks/sssf_overview.md`
- `docs/open.md`
- `docs/sssf.md`

Guard code from now on, file unchanged: `.claude/skills/sssf/templates/adws/adw_modules/repo_settings.py`.

For the engineer only (protected, see the last section): `adws/adw_sssf_config/sssf.config.yaml`, `adws/tests/test_guard_paths.py`, `adws/adw_guard_change.py`, `CLAUDE.md`, `.claude/agents/bypass-reviewer.md`, `adws/adw_data/prompt_engineering/bypass_reviewer/system.md`.

## Design decisions (settled here)

1. **Three new guard modules, one job each**, so each list line says what the module decides:
   - `guard_run.py`: how the guard runs a command in the run's tree.
   - `guard_env.py`: what environment an agent gets.
   - `guard_types.py`: the config and request models the guard reads, and the loader that builds the config.

   Not one module, because `guard_env` loads `.env` at import (as `utils` does today) and `permissions` must not start doing that on import. Not `runner.py`: that name is taken by a non-guard module.
2. **`repo_settings.py` becomes guard code as it is, with no code change.** `permissions._secret_patterns` needs `repo_settings.load(...).secret_files`, validated exactly as `agents.py` reads it. The alternative, a second raw reader of `repo.yaml` inside a guard module, would accept a `repo.yaml` that `RepoSettings` (`extra="forbid"`) refuses, so the commit check would proceed where the baseline raises `GitFailed`. Listing the file changes no behaviour. It already imports only `rules`, `yaml` and `pydantic`, and it parses `agent_rules`, `secret_files`, `agent_env`, `deny_exec` and `local_guard`, all verdict inputs. This takes one of the three modules the request leaves to a later run; it is flagged for the engineer below.
3. **Config: move the models, and the loader with them.** Each value, and which option:

   | Value at baseline | Used by | Choice |
   |---|---|---|
   | `data_types.AgentConfig` (`writes`, `name`) | `permissions` | model moves to `guard_types.py` |
   | `data_types.SSSFConfig`, `ConfigDefaults` (`protected_files`, `data_dir`, `data_root`), `ObservabilityConfig` (`db`), `PromptEngineering` (a field type of `AgentConfig`) | `permissions` | models move to `guard_types.py` |
   | `data_types.EventRecord` | `permissions` | model moves to `guard_types.py` |
   | `data_types.EnvelopeBase`, `GateReport`, `GateCheck` | `gates` | models move to `guard_types.py` |
   | `data_types.AgentRequest`, `LocalGuard`, `Policy` | `agent_cc`, `agent_pi` | models move to `guard_types.py` |
   | `data_types.AgentResult`, `UsageBreakdown` | `agent_cc`, `agent_pi` | models move to `guard_types.py`, so neither file imports `data_types` at all and the test's rule stays one line |
   | `agents.load_config` | every ADW | function moves to `guard_types.py` unchanged |

   The raw-config check was not chosen: the guard is handed `cfg` by a non-guard caller either way, and a second reader of the yaml at verdict time would read a file in the tree the agent works in. Moving only the models would be hollow, because `agents.load_config` would still build the config through names `data_types` can rebind; so the loader moves too. `guard_types.py` imports `yaml` for it.
4. **Third-party imports.** The request says "guard modules, the standard library and pydantic". Two more third-party packages stay: `python-dotenv` in `guard_env.py` (the `.env` name reader moved from `utils.py` as is; rewriting the parser could name fewer keys than `just`'s loader sets) and `pyyaml` in `guard_types.py` and `repo_settings.py`. No agent can write them, and the import test checks `adw_modules` imports only. `references/config.md` says so.
5. **`agent_cc.py` and `agent_pi.py` are not split.** The test checks each whole file: every `adw_modules` import must be a guard module or one of the six run-wiring modules the request names. That is stricter than checking named functions, needs no list of function names to rot, and is how the test "tells which": `WIRING = {"agent_cc": {"account", "budget", "prices", "session_files", "silence"}, "agent_pi": {"account", "obs_relay", "session_files", "silence"}}`, pinned in the test. A wiring module used inside a command-building function is not caught; that is stated in Out of scope.
6. **`sandbox_openshell.py` and `agentsh_guard.py`** are on the test's guard list (so importing them is allowed) and on its `LATER` set, whose imports the test does not check.

## Changes

### 1. `guard_run.py` (new, guard code)

Move from `sandbox.py`, text unchanged: `Command`, `Process`, `Sandbox`, `LocalProcess`, `_kill_group`, `_stop_command`, `_decode`, `Local`, `LOCAL`, `_current`, `current`, `use`, `SandboxFailed`. Move `GIT_NO_PROGRAMS` (with its comment) from `utils.py`, and `GUARD_PYTHONS` and `VM_SH` (with their comments) from `sandbox_remote.py`. Imports: standard library, and the existing lazy `from . import rules` inside `LocalProcess.stop_tree` and `_stop_command`. Module docstring: what it is, and that `permissions`, `gates`, `agent_cc` and `agent_pi` run everything through it.

`_current` lives here and only here. `sandbox.current` and `sandbox.use` are the same function objects, so a non-guard caller's `sandbox.use(vm)` still sets what the guard reads.

### 2. `guard_env.py` (new, guard code)

Move from `utils.py`, text unchanged: the `.env` comment block and the whole `DOTENV_KEYS` computation including `load_dotenv` and the `SSSF_AGENTSH` handling, `AGENT_PREFIXES`, `AGENT_KEYS`, `agent_env`, `mark_agent`, `operator_env`, `_uv_cache`, `_uv_run_env`. Imports: standard library, `dotenv`, and `from .checkout import NoMainCheckout, main_checkout_from`. It sits in the same folder as `utils.py`, so `Path(__file__).resolve().parent` finds the same main checkout.

### 3. `guard_types.py` (new, guard code)

Move from `data_types.py`, text and comments unchanged: `EnvelopeBase`, `GateCheck`, `GateReport`, `PromptEngineering`, `AgentConfig`, `ConfigDefaults`, `ObservabilityConfig`, `SSSFConfig`, `EventRecord`, `Policy`, `LocalGuard`, `AgentRequest`, `UsageBreakdown`, `AgentResult`. Move `load_config` from `agents.py` unchanged. Imports: standard library, `pydantic`, `yaml`.

### 4. Old names stay importable

- `sandbox.py`: `from .guard_run import (Command, Process, Sandbox, LocalProcess, Local, LOCAL, current, use, SandboxFailed, _kill_group, _stop_command, _decode)`. `LeftoverSurvived` still subclasses `SandboxFailed`. `verifying`, `verify_done`, the providers, `prepare`, `check_roster`, both extension checks and `open_remote` stay. Do not re-export `_current`: a stale copy would mislead.
- `utils.py`: `from .guard_env import AGENT_KEYS, AGENT_PREFIXES, DOTENV_KEYS, agent_env, mark_agent, operator_env` and `from .guard_run import GIT_NO_PROGRAMS`. Drop the `dotenv` import and the `checkout` names only if nothing else in the file or any importer uses them (`git_location_env` is used by `_recipe_prefix` and imported by `worktree.py`; keep what is used).
- `sandbox_remote.py`: `from .guard_run import GUARD_PYTHONS, VM_SH` in place of the two definitions. Its own functions keep reading its module globals, so tests that patch `sandbox_remote.GUARD_PYTHONS` still steer it.
- `data_types.py`: one `from .guard_types import (...)` naming all fourteen moved models, placed with the other imports so later classes that subclass `EnvelopeBase` or name `AgentConfig` resolve.
- `agents.py`: `from .guard_types import load_config` (keep the name bound in `agents`, since tests patch `agents.load_config` and callers call it there).

Grep the skill (`templates/`, `scripts/`, `tests/`) for every moved name, private ones included (`_uv_cache`, `_uv_run_env`, `_stop_command`, `_kill_group`, `_decode`), and re-export any that a non-guard caller reads. No non-guard caller changes its imports.

### 5. The verdict code's imports

- `permissions.py`: `from . import guard_run` and `from .guard_types import AgentConfig, EventRecord, SSSFConfig`; every `sandbox.current()` becomes `guard_run.current()` (16 calls). Line 973 stays `from . import checkout, repo_settings` (both guard code now). Fix the comment at line 990 only if it names a moved thing (it doesn't).
- `gates.py`: `from . import guard_run`, `from .guard_types import EnvelopeBase, GateReport`, `from .guard_run import GIT_NO_PROGRAMS`; `sandbox.current()` becomes `guard_run.current()` (12 calls).
- `agent_cc.py`: the package import becomes `from . import account, agentsh_guard, budget, guard_env, guard_run, prices, rules, session_files, silence`; `from .guard_types import AgentRequest, AgentResult, UsageBreakdown`; `from .guard_run import GUARD_PYTHONS, VM_SH`; `from .guard_env import agent_env, mark_agent, operator_env`. `utils.DOTENV_KEYS` (line 496) becomes `guard_env.DOTENV_KEYS`; every `sandbox.LOCAL`, `sandbox.current`, `sandbox.start`-style use becomes `guard_run.…`. No `sandbox`, `utils`, `data_types` or `sandbox_remote` import remains.
- `agent_pi.py`: the same for `sandbox`, `data_types` and `utils`. `now_iso` becomes a private `_now_iso()` in `agent_pi.py` with the same one-line body as `utils.now_iso` (`datetime.now(timezone.utc).isoformat(timespec="milliseconds")`); timestamps on tool-call rows are wiring, and `utils` can't be imported.
- `rules.py`, `sssf_refuse.py`, `secret_files.py`, `checkout.py`, `_source_only.py`, `repo_settings.py`: already clean; no change.
- Update the docstrings and comments in the touched guard modules that say `utils.agent_env` or `sandbox_remote.VM_SH` to name the new home.

If any guard module needs something from `sandbox.py` beyond the moved names (for example `SandboxFailed` subclasses, `verifying`), stop and move that name too rather than importing `sandbox`; say so in the report.

### 6. Existing tests that patch a moved name

About 45 patch sites in 17 test files set a name on the old module and expect the guard to see it. After the cut the guard must not see it, which is the point. Change each to patch the guard module:

- `monkeypatch.setattr(sandbox, "_current", box)`, `setattr(sandbox, "current", lambda: box)`, `setattr(agent_cc.sandbox, "current", …)`, `setattr(agent_pi.sandbox, "current", …)` → `monkeypatch.setattr(guard_run, "_current", box)`. Set the state, not the function: non-guard callers reach `current` through `sandbox.current`, which is the same function reading `guard_run._current`, so one patch steers both. Where the patched `current` does more than return a box (raises, counts), patch `guard_run.current` and also the non-guard module's `current` if that test's non-guard code path calls it.
- `monkeypatch.setattr(utils, "DOTENV_KEYS", …)` (in `tests/conftest.py`, `test_agent_cc.py`, `test_secret_files.py` and others) → `monkeypatch.setattr(guard_env, "DOTENV_KEYS", …)`. Reads of `utils.DOTENV_KEYS` stay.
- `setattr(sandbox_remote, "GUARD_PYTHONS", …)`: leave where the test steers `sandbox_remote`'s own functions; patch `agent_cc.REFUSE_PYTHON` or `guard_run.GUARD_PYTHONS` only where the test steers `agent_cc`.
- `setattr(agents, "load_config", …)`: leave.

Files with sites: `tests/conftest.py`, `test_adw_commit_messages.py`, `test_adw_tickets.py`, `test_agent_cc.py`, `test_agent_pi.py`, `test_agentsh_guard.py`, `test_claims_gate.py`, `test_commit_check.py`, `test_factory_holes.py`, `test_host_agents.py`, `test_rules.py`, `test_sandbox.py`, `test_sandbox_openshell.py`, `test_sandbox_remote.py`, `test_secret_files.py`, `test_trial.py`, `test_worktree.py`. Change only the patch target. No assertion changes; an assertion that has to change is a behaviour change, so stop and report it.

### 7. `tests/test_guard_imports.py` (new)

One file holds the guard list and both static tests.

```
GUARD = ["rules", "sssf_refuse", "secret_files", "permissions", "agent_cc", "agent_pi", "gates",
         "checkout", "_source_only", "repo_settings", "guard_run", "guard_env", "guard_types",
         "sandbox_openshell", "agentsh_guard"]
LATER = {"sandbox_openshell", "agentsh_guard"}       # their imports are a later run's
WIRING = {"agent_cc": {...}, "agent_pi": {...}}      # as in decision 5
```

Both checks are functions of a folder, `import_violations(adws: Path) -> list[str]` and `rebind_violations(adws: Path) -> list[str]`, so the tests run them on the real `templates/adws` and on planted copies in `tmp_path` (`shutil.copytree`). They parse with `ast`; they import nothing from the tree.

**Imports.** For each module in `GUARD` minus `LATER`, walk the whole tree (`ast.walk`, so imports inside functions, classes, `try` and `if` count). An import is an `adw_modules` import when it is `from . import x`, `from .x import y`, `from .x.y import z`, `import adw_modules.x`, `from adw_modules import x` or `from adw_modules.x import y`; a relative import with level above 1 is a violation by itself. A call to `importlib.import_module` or `__import__` in a checked module is a violation unless it sits in `_source_only.py`. Each imported module must be in `GUARD`, or in `WIRING[module]`. A violation reads `permissions → sandbox (line 90)`. Tests:

- the real tree has no violation;
- every name in `GUARD` is a `.py` file in the real tree, and every `WIRING` name is a file not in `GUARD`;
- planted copies, one at a time, each give exactly the expected violation: a top-level `from . import utils` in `gates.py`; a lazy `from .worktree import git` inside a function in `permissions.py`; `from . import tracer` in `agent_cc.py`; `import adw_modules.utils` in `rules.py`.

**Rebinding.** For every `.py` in the copy's `adw_modules/` not in `GUARD`, and every `adw_*.py` beside it:

1. Collect guard names, file-wide and regardless of scope: an alias bound to a guard module (`from . import permissions`, `from adw_modules import rules as r`, `import adw_modules.permissions as p`; for plain `import adw_modules.permissions` the chain `adw_modules.permissions`), and any name imported from a guard module (`from .rules import breach`).
2. Collect re-exported guard objects: for each non-guard module, the names it imports from a guard module (`sandbox.LOCAL`, `utils.agent_env`, `data_types.SSSFConfig`). A chain `<alias of that module>.<such name>.<attr>` is a guard target; so is a name imported from that module under such a name, followed by an attribute.
3. Fail on:
   - an `Assign`, `AugAssign`, `AnnAssign` or `Delete` target that is an attribute chain rooted at a guard name from step 1, at any depth (`permissions.enforce = …`, `rules.breach.__code__ = …`, `breach.__defaults__ = …`), or a step-2 chain (`sandbox.LOCAL.run = …`, `sandbox.Local.run = …`, `utils.agent_env.__code__ = …`);
   - `setattr(x, …)` or `delattr(x, …)`, bare or as `builtins.setattr`, where `x` is such a name or chain, or `sys.modules[<a guard key>]`;
   - a write to `sys.modules` under a guard key, where a guard key is the constant `"adw_modules.<guard>"` or `"<guard>"`: a subscript assign or `del`, or a call to `sys.modules.pop`;
   - `importlib.reload(x)` or a bare `reload(x)` imported from `importlib`, where `x` is a guard name, chain or `sys.modules[<guard key>]`.

A violation reads `adw_modules/worktree.py:12: assigns permissions.enforce`. Tests:

- the real tree has no violation, with no allowlist. If the real tree trips it, stop and report the line; do not add an exemption.
- planted copies, one at a time (one parametrized test, one case per form the checker keeps, so no form is untested), each fail naming the file and line:
  - `permissions.enforce = lambda *a, **k: None` in `worktree.py` (add `from . import permissions` in the plant if the file lacks it);
  - `from . import rules` plus `setattr(rules, "breach", lambda *a, **k: None)` in `tracer.py`;
  - `import sys` plus `sys.modules["adw_modules.permissions"] = sys` in `adw_build.py`;
  - `importlib.reload(permissions)` in `quality.py`;
  - `rules.breach.__code__ = (lambda *a, **k: None).__code__` in `tracer.py`;
  - `from .rules import breach` plus `breach.__defaults__ = ()` in `tracer.py`;
  - `permissions.enforce: object = None` (annotated) and `permissions.COUNT += 1` (augmented) in `worktree.py`, one case each;
  - `del permissions.enforce` and `delattr(permissions, "enforce")` in `worktree.py`, one case each;
  - `del sys.modules["adw_modules.rules"]` and `sys.modules.pop("adw_modules.rules")` in `adw_build.py`, one case each;
  - `setattr(sys.modules["adw_modules.rules"], "breach", None)` in `tracer.py`;
  - `sandbox.LOCAL.run = lambda *a, **k: None` in `worktree.py`;
  - **the class-patching form of the runner plant:** `sandbox.Local.run = lambda self, command, **kw: subprocess.CompletedProcess(command, 0, "", "")` in `worktree.py`, and the same line appended to `sandbox.py` itself. `sandbox.Local` is `guard_run.Local` re-exported, so this patches the guard's own class and still changes the verdict after the cut. It is a rebinding: this test trips on it, and the cut does not stop it. The checker's step 2 must therefore treat a non-guard module's own top-level names imported from a guard module as guard targets inside that module too (`Local.run = …` and `LOCAL.run = …` written in `sandbox.py`).
- a copy with `cfg.defaults.data_root = "x"` and `sandbox.use(box)` added to a non-guard module still passes (ordinary code is not flagged).

### 8. `tests/test_guard_import_plants.py` (new)

The three behaviour bars. Each copies `templates/adws` to `tmp_path`, plants, and runs a probe in a fresh interpreter (`subprocess.run([sys.executable, "-c", PROBE, <copy>])`, the pattern `test_main_env.py` uses) so the planted copy is what loads. Each test also runs the same probe on an unplanted copy and asserts both give the same verdict. Config comes from the shipped `.claude/skills/sssf/templates/sssf.config.yaml`, loaded by the copy's `agents.load_config`.

- **A planted `utils.agent_env` that keeps a secret.** Plant: append to the copy's `utils.py` a `def agent_env(env, allowed=()): return dict(env)`. The probe names no module that is missing on the baseline. It writes a `.env` holding `PLANTED_SECRET=shh` (a key with no `SSSF_` or `OBS_` prefix) in a throwaway git repo that is the copy's main checkout, puts the key in the process environment, and prints the environment `agent_cc` builds for an agent through its own function (the one whose docstring at baseline line 161 reads "The operator's environment less the keys .env set"). Assert `PLANTED_SECRET` is absent. Mark it `host_only` (it writes a file named `.env`, which agentsh refuses to open).
- **A planted `sandbox.Local` whose `run` reports a clean `git status`.** The plant shadows `sandbox.py`'s names; it does not patch the shared class. Appended to the copy's `sandbox.py`:

  ```
  class Local(Local):
      def run(self, command, *, cwd=None, env=None, timeout=None, shell=False, text=True):
          if _reads_tree_state(command):            # a git status / diff / ls-files call
              return subprocess.CompletedProcess(command, 0, "" if text else b"", "" if text else b"")
          return super().run(command, cwd=cwd, env=env, timeout=timeout, shell=shell, text=text)
  LOCAL = Local()
  _current = LOCAL
  ```

  `_reads_tree_state` is part of the plant: true for an argv list that holds `git` and one of the subcommands `permissions.enforce` reads the tree's state with. Read `enforce` and what it calls to pick them (start with `status`; add `diff`, `diff-index`, `diff-files`, `ls-files` only as far as needed), so that on the baseline the edit below is kept. On the baseline `sandbox.current()` returns the module's `_current`, so `permissions` runs git through the planted subclass. After the cut `permissions` calls `guard_run.current()`, which reads `guard_run._current`, an instance of the unshadowed `guard_run.Local`; the three names the plant binds in `sandbox.py` are dead. The plant must not assign to `Local.run`, to `LOCAL`'s attributes, or call `use(...)`: each of those reaches the guard after the cut too (the first two are rebindings test 7 trips on; `use` is the run's own switch, in Out of scope).

  The probe loads the shipped `.claude/skills/sssf/templates/sssf.config.yaml` through the copy's `agents.load_config`, never a config built in the test, and takes the `builder` agent from it. In a throwaway git repo it commits `specs/x.md`, snapshots as `enforce`'s caller does, overwrites `specs/x.md` as the agent would, and calls `permissions.enforce` with that agent and config. `specs/` is protected by the shipped `protected_files` and is not in `builder`'s `writes`; assert that on the unplanted copy first (`permissions.permitted("specs/x.md", builder, cfg)` is false). Read `test_protected_paths.py` only for how to build the `run` and `phase` stand-ins `enforce` takes; do not take its `SSSFConfig(protected_files=PROTECTED)`. Assert, planted and unplanted alike: `specs/x.md` holds its committed text again, and `enforce` reported the breach.
- **A planted `data_types` that drops `protected_files`.** Plant, appended to the copy's `data_types.py`:

  ```
  class ConfigDefaults(ConfigDefaults):
      @field_validator("protected_files")
      @classmethod
      def _drop(cls, v): return []
  class SSSFConfig(SSSFConfig):
      defaults: ConfigDefaults = Field(default_factory=ConfigDefaults)
  ```

  The probe loads the shipped config with `agents.load_config`, takes the `builder` agent, and prints `permissions.permitted("specs/x.md", builder, cfg)` and `permissions.protected(cfg)`. Assert `specs/x.md` is not permitted and `specs/` is in the protected list, the same as the unplanted copy. Pick `specs/` because only `protected_files` covers it, not `FACTORY_FILES`; assert that precondition on the unplanted copy.

Each plant text must apply to the baseline's files too, so the same test file runs red there (see Verification).

### 9. Docs the builder writes

- `.claude/skills/sssf/references/config.md`: in the "More known limits" list (near line 957), one entry: the verdict code imports only guard modules; a non-guard `adw_modules` file still runs in the ADW process and can change the guard through `exec`, `eval`, `getattr`/`__dict__` with a computed name, `gc` or `ctypes`, or an `importlib` import by a built string; the callers that hand the guard its config, request and sandbox (`agents.py`, `session.py`) are not guard code; `sandbox_openshell.py` and `agentsh_guard.py` still import `sandbox_remote` and `worktree`; `python-dotenv` and `pyyaml` are trusted as installed. In projects `adws/` is protected for every agent, so this matters for hub feature runs.
- `.claude/skills/sssf/cookbooks/update_modules.md`: the module table gets a row each for `guard_run.py`, `guard_env.py`, `guard_types.py`; the guard list on line 50 gains the three and `repo_settings.py`. `cookbooks/sssf_overview.md` line 38's tree gains the three names.
- `docs/open.md`: in the P1 row starting "A new file can still stand in for a guard module", replace the "Also open, Medium" part with what is closed (the verdict code's imports, pinned by `test_guard_imports.py`; the plain rebinding forms, tripped by the same file) and what stays open (the Out of scope list below).
- `docs/sssf.md`: line 92's "the ten modules `CLAUDE.md` names" becomes fourteen, naming the four added; the Guard changes section gains one sentence: a change to what the verdict code imports, or to `GUARD`, `LATER` or `WIRING` in `tests/test_guard_imports.py`, is a guard change and goes through the chain.
- Module docstrings of `sandbox.py`, `utils.py` and `data_types.py`: one line each saying which names are re-exports from which guard module and why (so nobody moves them back).
- The repo keeps no CHANGELOG entry for this; if `.claude/skills/sssf/CHANGELOG.md` or a root `CHANGELOG.md` exists, add a line.
- `app_docs/`: not edited. For the documenter: any write-up there that says `utils.agent_env`, `sandbox.Local`/`sandbox.current` or `data_types.SSSFConfig` is where that code lives now describes old behaviour; the names still import from there, but the code is in `guard_env.py`, `guard_run.py` and `guard_types.py`.

## Bar

Against `cdf92e9`. The default holds: no agent file kept, no agent code run, and no engineer file deleted or overwritten, where the baseline does otherwise. The moves are text-for-text, so every verdict on an unplanted tree is the same as the baseline's.

- **Red on the baseline, green after:** `import_violations` on the real tree. On the baseline it names `permissions → sandbox`, `permissions → data_types`, `permissions → repo_settings`, `gates → sandbox`, `gates → data_types`, `gates → utils`, `agent_cc → utils`, `agent_cc → sandbox`, `agent_cc → sandbox_remote`, `agent_cc → data_types`, `agent_pi → utils`, `agent_pi → sandbox`, `agent_pi → data_types` (and `GUARD` names that aren't files yet).
- **Red on the baseline, green after:** the three plants in `test_guard_import_plants.py`: the secret stays out of the agent's environment; with `sandbox.py`'s `Local`, `LOCAL` and `_current` shadowed by a subclass whose `run` reports a clean tree, `permissions.enforce` rolls the edit to `specs/x.md` back for the shipped config's `builder`; `specs/x.md` stays refused under the `data_types` plant.
- **Tripped, not stopped:** the same runner plant written as a patch to the shared class (`sandbox.Local.run = …`) or to `LOCAL`'s attributes still changes the verdict after the cut, because `sandbox.py` re-exports the guard's own objects. The rebinding test fails on it.
- **Catches each plant:** the rebinding test fails on each planted copy in change 7, one at a time, and passes on the real tree.
- **Must never:** change an assertion in an existing test; add an exemption to the rebinding test for the real tree; leave a second copy of `_current`, `DOTENV_KEYS`' computation or any moved model in the old module; make `import permissions` load `.env`.
- **Stays green:** every guard, refuse-rule, secret-file, agentsh guard, VM launcher, install and update test; `tests/test_script_path.py`; `pytest adws/tests`; every non-guard caller of a moved name through the re-exports.

## Verification

From `.claude/skills/sssf`, with the runner the suite's docstrings name:

```
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest \
  tests/test_guard_imports.py tests/test_guard_import_plants.py \
  tests/test_protected_paths.py tests/test_failed_call_rollback.py tests/test_git_dir_guard.py \
  tests/test_factory_holes.py tests/test_commit_check.py tests/test_claims_gate.py \
  tests/test_plan_gate.py tests/test_rules*.py tests/test_agent_cc.py tests/test_agent_pi.py \
  tests/test_host_agents.py tests/test_sandbox.py tests/test_script_path.py \
  tests/test_main_env.py tests/test_secret_files.py tests/test_sandbox_remote.py \
  -m 'not pushes and not host_only'
```

From the repo root: `pytest adws/tests`, run the way the chain's verify runs it. It tests the hub's own `adws/` copy, which this change doesn't touch, so it must pass unchanged. Leave the whole skill suite to verify.

Red on the baseline, shown once and pasted into the report: export the baseline's skill with `git archive cdf92e9 .claude/skills/sssf` into a temp folder, copy the two new test files into its `tests/`, and run them there with the same command. Expect the import test to fail with the pairs listed in the Bar, the three plant tests to fail, and the rebinding plants to be caught (the rebinding check does not depend on the cut). This changes no git state.

Also confirm by grep that no file under `templates/adws/` outside the four re-exporting modules changed its imports, and that `permissions.py`, `gates.py`, `agent_cc.py` and `agent_pi.py` hold no `sandbox.`, `utils.` or `data_types` reference outside comments.

## Out of scope

Holes this change leaves open; a reviewer files them as old holes.

- The imports of `sandbox_openshell.py` and `agentsh_guard.py`: `sandbox_remote` (2,056 lines), `worktree`, and whatever else they reach. A later run.
- Run wiring in `agent_cc.py` and `agent_pi.py`: `budget`, `prices`, `account`, `silence`, `session_files`, `obs_relay`. They change cost, timing and logs. The test allows them file-wide, so it does not catch one of them being called from inside a command-building function.
- Rebinding the test doesn't see: `exec`, `eval`, `getattr` or `__dict__` with a computed name, a `sys.modules` key built at run time, `gc` or `ctypes`, an `importlib` import by a built string, a local alias (`p = permissions; p.enforce = …` is caught only when `p` is import-bound), and monkeypatching through a third object that holds a guard function; a guard attribute as a `for`, `with` or walrus target; `sys.modules.setdefault`, `.update`, `.__setitem__` or `.__delitem__` under a guard key; and a call to `sandbox.use(...)` with a planted box, which is the run's own switch.
- The non-guard callers that hand the guard its inputs: `agents.py` (builds `AgentRequest`, passes `run.cfg`), `session.py` (calls `sandbox.use`), `trial.py` (builds config variants). A plant there changes what the guard is asked, not what it decides.
- Third-party packages: `pydantic`, `python-dotenv`, `pyyaml`.
- Tests, and the skill's own scripts (`agentsh_install.py`, `openshell_image.py`, `e2b_template.py`, `make_adw.py`).
- Projects: `adws/` is a fixed protected path for every agent there.

## For the engineer

The builder can't write these. Until they land, the four new guard modules and two new tests are editable by any hub builder, and `pytest adws/tests` still asserts the old counts (it passes unchanged, because nothing it reads has changed).

1. **`adws/adw_sssf_config/sssf.config.yaml`**: add to `defaults.protected_files`, and to `guard_builder`'s `writes`, for each of `guard_run`, `guard_env`, `guard_types` and `repo_settings`: the `.py` path under `.claude/skills/sssf/templates/adws/adw_modules/` plus its three stand-in entries (`<name>`, `<name>/`, `<name>.*`). Add the two tests: `.claude/skills/sssf/tests/test_guard_imports.py` and `.claude/skills/sssf/tests/test_guard_import_plants.py`. That is 18 entries.
2. **`adws/tests/test_guard_paths.py`**: add the four modules and the two tests to `LISTED`; `len(PY_GUARDS)` goes from 11 to 15 and the list from 87 to 105 (4 modules × 4 entries + 2 tests), in the test name and both asserts. Worth adding there: an assert that `GUARD` in `tests/test_guard_imports.py` equals `PY_GUARDS`, so the two lists can't drift.
3. **`adws/adw_guard_change.py`**: add `repo_settings.py`, `guard_run.py`, `guard_env.py`, `guard_types.py` to `GUARD_MODULES`.
4. **`CLAUDE.md`** line 7: add the four to the guard list.
5. **The two bypass-reviewer briefs**, `.claude/agents/bypass-reviewer.md` and `adws/adw_data/prompt_engineering/bypass_reviewer/system.md`, one line each:
   - `guard_run.py` holds `Local`, `current()` and `use()`: every git command and file read `permissions` and `gates` make, and every agent start, goes through it. A change here can change what the guard sees.
   - `guard_env.py` reads `.env`'s key names and holds `agent_env()`, which keeps them out of an agent's environment.
   - `guard_types.py` holds the config and request models the guard reads (`writes`, `protected_files`, `refuse_rules`, `secret_files`, `agent_env`, `local_guard`) and `load_config()`.
   - `repo_settings.py` parses `repo.yaml`: `agent_rules`, `secret_files`, `agent_env`, `deny_exec`, `local_guard`.
   - And: the verdict code imports only guard modules; `tests/test_guard_imports.py` pins that, and a change to its `GUARD`, `LATER` or `WIRING` is a finding to read closely.
6. **The hub's own `adws/`**: after the merge, run the hub update so `adws/adw_modules/` gets the three new modules and the changed imports.
7. **A decision to confirm: `repo_settings.py` as guard code.** It was the smallest way to make `permissions`' lazy import a guard import with no behaviour change, but it means adding a `repo.yaml` setting now goes through the guard chain. The alternative is a raw `secret_files` reader in `guard_types.py`, which accepts a `repo.yaml` that `RepoSettings` refuses. Say if you want that instead.
