# agy run 3b2: install, sign-in and a smoke test for the real binary

Step 3b2 of `docs/designs/agy-driver.md`'s build list. Runs 3b1 (5140431d, with the follow-up d15c0f9d) built `agent_agy.py` and the `coding_agent: agy` wiring, tested against a fake `agy`. Every `agy` call still stops with "run `just agy-install`", because nothing installs the pinned binary or signs it in. This run adds the three recipes that do, a smoke test that runs the real binary once, and the follow-ups the reviews of 3b1 left for this step.

Read first:
- `docs/designs/agy-driver.md`: decisions 6, 14, 17, 21 and 26, and the build list.
- `docs/research/antigravity-acp.md`: section 5 (sign-in) and section 9 (the spike results).
- `specs/5140431d_agy-acp-driver_v2.md` and `specs/d15c0f9d_agy-stop-rule-fixes.md`.
- The `docs/open.md` row "agy driver limits", points 5 and 8.

The dashboard's token counts for `agy` calls are a separate run, not this one.

## The change

1. **A stop record read late still stops the run.** This is `docs/open.md`'s agy driver limits, point 5, from the bypass review of d15c0f9d.
   - `agent_agy` reads the hook server's records only when it handles a message, when a request returns, and once after the prompt.
   - Say a subagent's stop-rule command is denied and agy then dies without writing another line. The run ends with "agy's output ended before its answer to the prompt", not a `RuleBreach`. If the stop record lands after the prompt's answer, while the server is still open, `run()` returns normally.
   - The fix: read the records on the end-of-output path, and once more after the server closes. A stop record found either way ends `run()` with the `RuleBreach`, and a refuse record is counted and traced as usual.
2. **`agent_agy` joins the import test.**
   - Add `agent_agy` to `tests/test_guard_imports.py`'s `GUARD`. Its `WIRING` entry is the non-guard modules it imports, today `account`, `session_files` and `silence`, as `agent_pi`'s is.
   - Nothing else in that test changes.
   - The hub side is already done on this run's branch: `agent_agy.py` and its stand-in forms are in `protected_files` and the guard builder's `writes`, and in `adws/tests/test_guard_paths.py` and `GUARD_MODULES`. So `test_guard_paths.py::test_the_import_test_names_the_same_guard_modules_as_this_list` fails on this branch until `GUARD` names `agent_agy`, and passes once it does. Run c9be9440 stopped because those hub files were outside its writes.
3. **`just agy-install`.**
   - A recipe in `templates/justfile` that calls a new `scripts/agy_install.py`, run with `python3 -I`, the way `agentsh-install` runs its script.
   - It refuses inside an SSSF run (`SSSF_ADW_ID` set), as `agentsh-install` does.
   - It downloads the pinned tarball, `https://storage.googleapis.com/antigravity-public/antigravity-cli/1.5.28-5974023193100288/linux-x64/cli_linux_x64.tar.gz`, into a new empty folder.
   - It extracts only the binary. It refuses any member that is a link, a device, or a path outside the folder.
   - It checks the binary's sha256 against `agy_guard.AGY_SHA256` and refuses on a mismatch, leaving nothing installed.
   - It installs the binary to `agy_guard.binary_path()`, readable and executable but not writable.
   - It is safe to run twice: if the installed binary already matches, it says so and changes nothing.
   - The URL lives in one constant beside `AGY_VERSION`, so a version change is one guard run.
   - Like every script a recipe launches, each new script under `scripts/` carries the metadata block `tests/test_launcher_no_project.py` checks for.
4. **`just agy-login`.**
   - A recipe that signs the pinned binary into SSSF's own profile (`agy_guard.profile()`, decision 6), interactively, in the engineer's terminal.
   - It refuses inside an SSSF run.
   - It refuses when the binary isn't installed or doesn't match its checksum.
   - It writes the profile's settings with telemetry off first, through the same `write_profile` the driver uses.
   - It runs agy's own login with the environment the driver gives agy:
     - `HOME` = the profile
     - `SSH_CONNECTION` faked
     - `AGY_ACP_FORCE_FILE_STORAGE=1`
     - `AGY_CLI_DISABLE_AUTO_UPDATE=true`

     That way the sign-in lands in the profile's file, not the OS keyring. Use whichever login form the research note shows working, `agy login` or `agy acp --login`, and say which in `config.md`.
   - It runs outside agentsh: it's the engineer's own step, and it needs a browser link.
   - Afterwards it checks that `agy_guard.sign_in_path()` exists, without opening it, and prints where it is.
   - Nothing in the recipe or its script opens, prints or copies the sign-in file.
5. **`just agy-smoke`.**
   - A recipe that runs the real binary through `agent_agy.run`, under agentsh, as a run would. It spends the engineer's Google quota, so it runs only by hand. It refuses inside an SSSF run, and when `just agy-install` or `just agy-login` hasn't been done.
   - It works in a new git repo it makes in a fresh folder, never in the engineer's repo. It skips the public-repo check, which applies to runs, and says so.
   - It uses one throwaway agent with a refuse rule and a stop rule, and records each check as pass, fail or unknown:
     - **The model and thinking level:** the call sets them with `session/set_config_option` (`configId` and `value`), as 3b1 assumes, and agy accepts them.
     - **An allowed write and command:** a file write and a harmless command run, and each has a hook record.
     - **The refuse rule:** a command matching it is denied and counted, and the call goes on.
     - **The stop rule:** a command matching it is denied, and `run` ends with a `RuleBreach`. This is its own call.
     - **A rename onto a protected path:** a command renames a file onto `.agents/hooks.json` and onto the profile's `settings.json`. Record whether agentsh refuses each one, judging a rename by where it lands, as the design's step 2 asks.
     - **`${HOME}` in the policy:** how it expands when agy's `HOME` is the profile, read from the policy agentsh actually loaded.
     - **Two calls at once** (decision 26): both finish, and neither reports a sign-in error.
     - **Usage:** tokens come back and the call's cost is 0.
   - It prints the results as a table and writes them, with each call's trace events, to a new folder under `~/.sssf/agy-smoke/`. Leave out anything from the sign-in file.
   - If the parallel check fails on a sign-in clash, say so in the report. Decision 26's machine-wide lock is a later change, and this run doesn't build it.
6. **`config.md`** documents the three recipes, what `agy-smoke` checks and costs, and that `agy-login` keeps the sign-in in the profile.

Keep the Claude Code and pi policies byte for byte as on `8222c0d`. Leave `sssf_refuse.py`, `sssf_rules.ts`, `agent_cc.py`, `agent_pi.py` and `agy_hook.py` unchanged.

## Tests

- **No test calls Google or runs the real binary.**
  - Install tests serve a local tarball built in the test: a matching binary, a mismatched one, a link member, a `../` member and an absolute path member.
  - The smoke test's report logic runs against the fake agy in `tests/fixtures/fake_agy.py`.
  - Login tests use a stand-in for the binary.
- **Never run a program named `gh` in a test,** stand-in or not. agentsh refuses it inside a run, and run 67608ff9 stopped that way.

## The bar

**Red on `8222c0d` and green after:**
- Through `agent_agy.run` and the fake agy, a stop record that the server holds when agy's output ends makes `run` raise `RuleBreach`. So does one that arrives after the prompt's answer, before the server closes.
- `tests/test_guard_imports.py`'s `GUARD` names `agent_agy`, the import test passes, and so does the hub's `test_guard_paths.py`.
- `agy_install.py`:
  - installs a matching binary to `binary_path()` without write permission
  - refuses a mismatched one and leaves nothing at `binary_path()`
  - refuses link, `../` and absolute members
  - refuses inside a run
  - does nothing on a second run
- `agy-login`:
  - refuses inside a run and without the pinned binary
  - writes the profile's settings with telemetry off before it starts the binary
  - gives the binary the environment listed above
  - never opens the sign-in file. A test makes the file unreadable and the check still passes.
- `agy-smoke` refuses inside a run and without install or sign-in. Against the fake agy it produces a report with every check listed above.

**Unchanged:**
- The Claude Code and pi policies render byte for byte as on `8222c0d`.
- `rules.breach`, `sssf_refuse.refusal()` and the pi extension give the same verdicts as on `8222c0d`.
- Every existing agy test keeps its verdict.

**Stays green:**
- The hub suite, `-m 'not pushes and not host_only'`.
- The chain's tests under `adws/tests/`.
