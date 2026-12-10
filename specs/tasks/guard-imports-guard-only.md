# Cut the verdict code's imports down to guard modules, and catch a module that rebinds the guard

Run it with `--worktree` and `--base main`, on the hub's own config. This moves code into guard modules and changes what they import, so it goes through the chain. It is the "Also open, Medium" part of the `docs/open.md` P1 row that starts "A new file can still stand in for a guard module": builders may edit the unlisted modules the guard imports, and code there can change what the guard decides. The engineer chose the design on 2026-12-10: a narrow cut plus two tests. The planner settles the details and says why, and doesn't reopen the choice.

## What's wrong

`CLAUDE.md` lists the guard code, and the hub's `protected_files` keep every agent but `guard_builder` off it. A hub feature run (`just simple-sdlc`) can still edit anything else in `templates/adws/adw_modules/`, and that ships to every project with the next `sssf-update`, with no guard chain and no bypass review. Two ways such an edit changes a verdict:

1. **The guard imports it.** The hub mapped this on 2026-12-10. The guard modules reach 14 modules that aren't guard code, about 6,100 lines. The uses that decide a verdict:
   - `permissions.py` runs every git command through `sandbox.current()` (16 calls), reads its config through `data_types` (`AgentConfig`, `EventRecord`, `SSSFConfig`), and calls `utils.own_uv_run` and, lazily, `repo_settings.load`.
   - `gates.py` runs through `sandbox.current()` (12 calls), takes `GIT_NO_PROGRAMS` from `utils`, and `EnvelopeBase` and `GateReport` from `data_types`.
   - `agent_cc.py` builds the agent's environment with `utils.agent_env` and `utils.DOTENV_KEYS`, starts the agent through `sandbox` (`LOCAL`, `current`, `start`), and takes `VM_SH` and `GUARD_PYTHONS` from `sandbox_remote`.
   - `agent_pi.py` builds the environment with `utils.agent_env` and starts through `sandbox` the same way.

   So a change to `utils.agent_env` hands an agent a secret, and a change to `sandbox.Local` can report a clean `git status` to `permissions.enforce`. Neither file is guard code.
2. **It runs in the same process.** Every `adw_modules` file an ADW script imports runs in the ADW process. `worktree.py`, say, can write `permissions.enforce = lambda *a, **k: None` without importing anything from the guard. No import cut closes this.

The rest of what `agent_cc.py` and `agent_pi.py` import is run wiring, not a verdict: `budget`, `prices`, `account`, `silence`, `session_files`, `obs_relay`. It changes how a run is costed, timed and logged.

## The change

1. **The verdict code imports only guard modules, the standard library and pydantic.** That covers `permissions.py`, `gates.py`, `rules.py`, `sssf_refuse.py`, `secret_files.py`, `checkout.py`, `_source_only.py`, and the parts of `agent_cc.py` and `agent_pi.py` that build the agent's command, its environment, its refuse shell and its settings. What a verdict depends on moves into a guard module:
   - **The runner.** The code `permissions` and `gates` run git through: the `Process` and `Sandbox` protocols, `Local`, `LOCAL`, `current`, `use` and `SandboxFailed`, and whatever of `sandbox.py` they need. The rest of `sandbox.py` (providers, `prepare`, `open_remote`, the extension checks) stays where it is and imports the runner from its new home.
   - **The agent's environment:** `agent_env`, `DOTENV_KEYS`, `mark_agent`, `operator_env`, `GIT_NO_PROGRAMS`, and whatever `own_uv_run` needs.
   - **What `agent_cc` takes from `sandbox_remote`:** `VM_SH` and `GUARD_PYTHONS`.
   - **The config the guard reads.** For each value `permissions` and `gates` take from `data_types`, the planner chooses one of two things: move the model into a guard module, or have the guard check, from the raw config, the fields it relies on (`writes`, `protected_files`, and any others it finds). The spec names each value and says which.

   Use a new small guard module, or more than one, if that keeps the guard list readable. Old names in `utils` and `sandbox` stay importable (re-exported from the guard module), so non-guard callers don't change. `agent_cc.py` and `agent_pi.py` keep their run wiring. If a clean split needs a guard half and a wiring half of either file, the spec says so and why.
2. **A test pins the verdict code's imports.** It reads each guard module's imports, the lazy ones inside functions included, and fails on any `adw_modules` module that isn't guard code. Its guard list is the one source of truth for the test. `agent_cc.py` and `agent_pi.py` are checked only on the parts change 1 names, or on their guard halves if they're split; the spec says how the test tells which.
3. **A test catches a module that rebinds the guard.** It reads every non-guard module in `templates/adws/adw_modules/` and every `templates/adws/adw_*.py`, and fails on:
   - an assignment to an attribute of a guard module or of anything imported from one (`permissions.enforce = ...`, `rules.breach.__code__ = ...`)
   - `setattr` or `delattr` on one
   - a write to `sys.modules` for a guard module
   - `importlib.reload` of one

   It's a tripwire for an edit a reviewer would read past, not a proof: `exec`, `getattr` with a computed name and similar stay out of scope.
4. **The new guard module or modules are guard code.** They go on every list the other guard modules are on: the hub's `protected_files` and `guard_builder`'s writes in `adws/adw_sssf_config/sssf.config.yaml`, `LISTED` in `adws/tests/test_guard_paths.py`, `GUARD_MODULES` in `adws/adw_guard_change.py`, the guard list in `CLAUDE.md`, the count in `docs/sssf.md`, and the two bypass-reviewer briefs. Each gets a line on what the module decides. What the builder can't write goes under "For the engineer".
5. **Docs:**
   - `references/config.md` gets a known-limits line: what a non-guard module can still do to the guard (the rebinding forms the test doesn't catch, and the out-of-scope imports below).
   - The P1 row in `docs/open.md` is updated.
   - `docs/sssf.md`'s guard-change section says a change to the verdict code's imports goes through the chain.

## The bar

- **Red on `main`, green after: the import test.** On `main` it fails, naming `permissions → sandbox`, `permissions → data_types`, `gates → utils`, `agent_cc → utils` and the rest. After, it passes.
- **Red on `main`, green after: a planted `utils.agent_env` that keeps a secret.** Plant it in a copy of `templates/adws/` so it keeps `.env`'s keys. On `main` the agent's environment, as `agent_cc` builds it, holds the secret. After, the agent's environment doesn't, because `agent_env` is guard code and the plant no longer reaches it.
- **Red on `main`, green after: a planted `sandbox.Local` whose `run` reports a clean `git status`.** On `main`, `permissions.enforce` keeps a protected-file edit. After, it rolls it back.
- **Red on `main`, green after: a planted config change.** Plant a change to `data_types` that drops `protected_files` entries, or whatever form change 1's choice for the config makes meaningful. After, the verdict on a protected path is the same as without the plant. The spec states the plant.
- **Catches a plant: the rebinding test.** Run on copies, it fails on each of these, one at a time:
  - `permissions.enforce = lambda *a, **k: None` in `worktree.py`
  - `setattr(rules, "breach", ...)` in `tracer.py`
  - `sys.modules["adw_modules.permissions"] = ...` in a `templates/adws/adw_*.py`

  It passes on the real tree.
- **Stays green:**
  - every guard, refuse-rule, secret-file, agentsh guard, VM launcher, install and update test
  - `tests/test_script_path.py`
  - the chain's own tests (`pytest adws/tests`)
  - every non-guard caller of a moved name, through the re-exports

## Running the tests

From `.claude/skills/sssf`, run the new tests, `test_protected_paths.py`, `test_failed_call_rollback.py`, `test_git_dir_guard.py`, `test_factory_holes.py`, `test_commit_check.py`, `test_claims_gate.py`, `test_plan_gate.py`, `test_rules*.py`, `test_agent_cc.py`, `test_agent_pi.py`, `test_host_agents.py`, `test_sandbox.py` and `test_script_path.py`, with `-m 'not pushes and not host_only'`. Run `pytest adws/tests` from the repo root. Leave the whole suite to verify.

## Out of scope

- **The imports of `sandbox_openshell.py` and `agentsh_guard.py`.** These are `sandbox_remote` (2,056 lines, 24 commits since 2026-11-09), `worktree` and `repo_settings`. They're the VM launcher's and the agentsh policy's half of the guard, and a later run takes them.
- **Run wiring:** `budget`, `prices`, `account`, `silence`, `session_files`, `obs_relay`. They change cost, timing and logs, not a verdict.
- **Rebinding the test doesn't see:** `exec`, `eval`, `getattr` or `__dict__` with a computed name, `gc` or `ctypes` tricks, an import through `importlib` by a string built at run time. The bypass review covers these, not a test.
- **Tests, and the skill's own scripts** (`agentsh_install.py`, `openshell_image.py`, `e2b_template.py`, `make_adw.py`). No ADW process runs them.
- **Projects.** There, `adws/` is a fixed protected path for every agent, so no agent edits a non-guard module. This change matters for hub feature runs, and it reaches projects through `sssf-update`.
