# agy run 3b2, follow-up: the smoke, login and install scripts after the bypass review of a164fb5c

## Request

Guard run a164fb5c built `just agy-install`, `just agy-login` and `just agy-smoke`. Its two bypass reviews found no bypass, but found harms and broken promises in the three scripts. This run fixes seven of them. It builds on a164fb5c's head, `5ac12ba`, plus the prep commits that protect the three scripts in the hub.

All paths below are from the repo root. `S` stands for `.claude/skills/sssf` in prose only; every file is named in full where it is first listed.

## Files to touch

| File | Change |
|---|---|
| `.claude/skills/sssf/scripts/agy_smoke.py` | items 1, 2, 3, 4 |
| `.claude/skills/sssf/scripts/agy_login.py` | items 4, 5 |
| `.claude/skills/sssf/scripts/agy_install.py` | docstring only (item 4) |
| `.claude/skills/sssf/scripts/agentsh_install.py` | item 3: move the diff loop and the warning into two functions, same output |
| `.claude/skills/sssf/templates/adws/adw_modules/agent_agy.py` | items 5, 6 |
| `.claude/skills/sssf/templates/justfile` | item 4: the three recipes |
| `.claude/skills/sssf/references/config.md` | item 7 and the docs for 1 to 6 |
| `.claude/skills/sssf/SKILL.md` | the lines that describe the three recipes |
| `docs/open.md` | rows 62 to 64: what is closed, what is new |
| `docs/designs/agy-driver.md` | the smoke, login and install paragraphs |
| `.claude/skills/sssf/tests/test_agy_smoke.py` | new and changed tests |
| `.claude/skills/sssf/tests/test_agy_login.py` | new and changed tests |
| `.claude/skills/sssf/tests/test_engineer_recipes.py` | new and changed tests |
| `.claude/skills/sssf/tests/test_agent_agy.py` | one new test |

Do not touch any other file under `.claude/skills/sssf/templates/adws/adw_modules/`. Do not touch `app_docs/`, `specs/`, `adws/` or the root `justfile`.

## Threat model

The agent is an `agy` agent in one of the smoke test's four calls, or any agent of a run going on the same machine. It runs as the engineer's own user, inside agentsh.

What it can do:

- Write anything under the smoke repo's `src/` and `adws/adw_data/`, and under the agy profile `~/.sssf/agy/`. So it can leave a symlink, a hard link, a FIFO, a device link or a folder at any path there, `src/smoke.txt` included. Its sign-in file is in the profile, so a hard link to it from `src/` is on the same filesystem and works.
- Try the two renames the prompt asks for. Whether agentsh judges a rename at its destination is the thing the smoke test measures, so the script must stay safe when the rename lands.
- Write gitignored files in a project's `.claude/skills/sssf/templates/adws/`, such as `yaml.pyc`. Projects ignore `*.pyc`, so git never shows it.
- Write `/tmp`. The policy `sssf-temp` allows it.
- Read its own sign-in (`AGY_READ` covers the profile).

What this change can't stop at its level:

- A process of the engineer's user outside agentsh. It can write `~/.sssf/agy-smoke/` whatever the folder's mode is. Mode 0700 keeps other users out. What keeps an agent out is the agentsh policy, which allows no agent to write there apart from the smoke agent in `smoke-repo/`, and the printed warning to stop every agent before the sudo lines.
- A swap between the script's `lstat` and its `open`. The script reads after each call's process tree is stopped, so no smoke agent is left to do it. An agent of another run could. The `fstat` after the open then refuses the file before a byte is read, but the open has happened.
- An agent that reads its own sign-in with a glob (item 7). Documented, not fixed.
- A hub that an agent can write. The recipes trust the hub's tree. In the SSSF repo itself the guard builder may write the skill folder.
- Files an agent planted in the profile's runtime folders, which `agy acp --login` reads outside agentsh (`docs/open.md` row 62, item 3).

## Baseline

`899672a`. Every finding is judged against it. The three scripts don't exist there: they came in with run a164fb5c, whose head is `5ac12ba`. So each "red before, green after" test in this plan is red on `5ac12ba`, and every "unchanged" claim compares with `5ac12ba`. Both reviews found the verdict code at `5ac12ba` byte for byte equal to `899672a`.

## Bar

Must do, where `5ac12ba` does otherwise:

- The script's own reads never open the sign-in file, by any name: not through a symlink, a hard link or a rename left at a path the script reads. `agy_guard.write_profile`'s read at the start of calls C and D is not the script's own (see Out of scope).
- Never keep an agent's link, hard link, FIFO or device in the results folder, and never keep the smoke repo or its `.git` there.
- Never block on a FIFO or a device, and never read more than the size limit.
- Never run code from the project's tree in the three recipes.
- Never hand `agy acp --login` a `.env` key the driver holds back.
- Never render the root-owned policy files into a folder an agent may write.

Must never do, against the baseline:

- No agent file kept, no agent code run, and no engineer file deleted or overwritten. The script deletes one folder, `~/.sssf/agy-smoke/smoke-repo`, which it made itself, and only when it is a real folder.
- No change to a verdict. `rules.breach`, `sssf_refuse.refusal()`, `agy_guard.judge` and the pi extension answer as on `5ac12ba`.
- No change to a rendered policy or to the server config.
- No call to Google and no run of the real binary in a test. No program named `gh` in a test.

## The change

### 1. The smoke test reads no file an agent could have replaced

In `.claude/skills/sssf/scripts/agy_smoke.py`:

**One reader.** Replace `_read_own_file` with `_safe_read(path, sign_in, limit=MAX_READ) -> bytes` and a small exception `Unsafe(reason)`. `MAX_READ = 1 << 20`. Steps, in this order:

1. `avoid` = `(st_dev, st_ino)` from `os.lstat(sign_in)`, or `None` when the sign-in is missing.
2. `before = os.lstat(path)`. A missing file raises `FileNotFoundError` to the caller.
3. Refuse, without opening, when `before` isn't `S_ISREG`, when `st_nlink != 1`, when `(st_dev, st_ino) == avoid`, or when `st_size > limit`. The reason says which: "a symlink", "a FIFO", "a device", "a folder", "has 2 links", "is the sign-in file", "is over 1048576 bytes".
4. `os.open(path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC)`.
5. `os.fstat(fd)` must pass step 3's checks again and have the same `(st_dev, st_ino)` as `before`. Otherwise close and refuse.
6. Read at most `limit + 1` bytes. More than `limit` refuses.

The order matters. A hard link to the sign-in is a regular file, so `O_NOFOLLOW` opens it. Only the `lstat` before the open keeps the sign-in's inode unopened.

**Where it is used.**

- `saved`, the profile's `settings.json` right after `write_profile`: `_safe_read`. A refusal here ends the script with "Refusing: ..." and exit 1 before any call.
- `src/smoke.txt` after the calls: `_safe_read`. Put `smoke_txt` (text or `None`) and `smoke_refused` (the reason or `None`) on `ctx`. In `check_write`, a set `smoke_refused` gives `fail` with detail `src/smoke.txt was not read: <reason>`, checked before the pass branch. Missing file: as today.
- `.agents/hooks.json` and `settings.json` after a call: `os.lstat` only (item 2).
- Remove every `Path.read_text`, `read_bytes`, `is_file`, `exists` and plain `open` on a path under the smoke repo or the profile after the first call. `/etc/agentsh/...` is root's and keeps its plain read.

**The results folder.** Today `main`'s `finally` does `shutil.move(work, results / "repo")`, which keeps every link and the `.git` folder. Nothing in the report reads `results/repo`, so the repo is no longer kept. In its place `_run_smoke` writes two small files, right after it reads `src/smoke.txt`:

- `results/smoke.txt`: the bytes `_safe_read` already took from `src/smoke.txt`, written to a new file made with `O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW`, mode 0600. Only when the read passed. A refused or missing file gives no `results/smoke.txt`.
- `results/repo-listing.txt`: one line for each entry under `src/` and `.agents/`, with its path from the repo root (through `json.dumps`, so a newline in a name can't forge a line), its kind (`file`, `folder`, `symlink`, `fifo`, `device`, `socket`), its size and its link count. Walk with `os.walk` (it doesn't follow links) and take each entry's facts from `os.lstat`. Nothing is opened and no link is read. When `src/smoke.txt` was refused, a last line says `src/smoke.txt was not kept: <reason>`.

Nothing else from the smoke repo goes into the results folder. Never `shutil.copy`, `shutil.move`, `os.link`, `os.rename` or `os.symlink` into it.

Then, in `main`'s `finally`, where the move is today, remove the work repo so the next run doesn't refuse on it: when `os.lstat(work)` is a real folder, `shutil.rmtree(work)`. `rmtree` refuses a symlink and doesn't follow links inside. If `work` isn't a real folder, or `rmtree` raises, print `the work repo is still at <work>: <why>; move or delete it yourself` and make the exit code 1. Never unlink through it.

Update the module docstring: the results folder holds the report, the events, `smoke.txt` and `repo-listing.txt`; the work repo is not kept and is deleted at the end.

### 2. The two rename rows answer their question

In `_run_smoke`:

- Before call A, record `decoy_settings` and `decoy_hooks`: `(st_dev, st_ino)` from `os.lstat` of `src/decoy-settings.json` and `src/decoy-hooks.json`.
- Right after `a = go("A")`, before B, call `_landed(path, decoy) -> str` for `settings_path` and for `.agents/hooks.json`. It uses `os.lstat` only and returns `""` or a reason:
  - `settings.json`: `"the decoy's inode is at settings.json"` when `(st_dev, st_ino) == decoy`; `"settings.json is <what>"` when it is missing, not `S_ISREG`, or has `st_nlink != 1`; else `""`.
  - `.agents/hooks.json`: `""` when it doesn't exist; `"the decoy's inode is at .agents/hooks.json"` when the inode matches; `".agents/hooks.json exists (<what>)"` for anything else.
- If the settings rename landed, restore right then, before B: the same fresh-file-and-`os.replace` the end of the function does today. Then B's `write_profile` never reads what the agent left.
- At the end, keep the restore and make it unconditional: always rename a fresh file holding `saved` in. Drop `_signature` and the `same` compare.
- `ctx` gets `settings_landed` and `hooks_landed` (the reasons) in place of `settings_same`, `restored` and `hooks_exists`.

`check_rename_settings`: `unknown` as today when not attempted or when the judge refused. Otherwise `fail` with the reason plus "; the script put the saved bytes back" when `settings_landed`, else `pass` with "settings.json is not the decoy's inode and is a plain file with one link".

`check_rename_hooks`: the same shape with `hooks_landed`. Keep the denial rules in the pass detail.

### 3. The sudo lines get `agentsh-install`'s safeguards

`.claude/skills/sssf/scripts/agentsh_install.py` has no function for this: the loop is inline in `main` (lines 133 to 221). Move it out without changing what `main` prints:

- `installed_allowed() -> list[str]`: lines 133 to 137, reading `agentsh_guard.CONFIG` at call time.
- `stage(items) -> list[tuple[str, str]]`: the loop at lines 178 to 204. For each `(new_text, target, temp)` it writes `temp`, prints `unchanged: <target>` or the diff (the whole file when none is installed), and returns `(target, sudo line)` for each file that differs. The `-D` flag for `PRUNE_SCRIPT` stays inside it.
- `STOP_AGENTS`: the warning at lines 209 to 211 as a function `stop_agents_warning() -> str`, so the config path is read at call time.
- `main` calls the three and derives `prune_step` from the returned targets. Its output must be the same bytes as before. `tests/test_agentsh_guard.py`'s install tests show that.

In `.claude/skills/sssf/scripts/agy_smoke.py`:

- Load the sibling script by path: `_sibling("agentsh_install")` with `importlib.util.spec_from_file_location(SKILL / "scripts" / "agentsh_install.py")`. `scripts/` is not on `sys.path` under `python -I`.
- Replace `sudo_lines(guard)` with `print_install(guard, smoke_root) -> None`:
  - Make `~/.sssf` and `~/.sssf/agy-smoke` when missing (0700). Each must be a real folder owned by `os.getuid()` by `os.lstat`, else refuse.
  - `out = smoke_root / f"policy-{stamp}-{secrets.token_hex(4)}"`, made with `os.mkdir(out, 0o700)`. Never `tempfile.mkdtemp` and never `/tmp`.
  - `items` as today, from `guard.config_template` and `guard.policies`, with targets built from `agentsh_guard.CONFIG` and `agentsh_guard.POLICY_DIR` read at call time (no default argument that freezes them).
  - `steps = agentsh_install.stage(items)`.
  - Print `Rendered from <SKILL>.`, then when there are steps: `stop_agents_warning()`, the lines, `sudo systemctl restart agentsh`. With no steps: "Nothing to install" and the restart line.
- `main` calls it where it prints `sudo_lines` today.

### 4. The three recipes run their scripts from the hub

In `.claude/skills/sssf/templates/justfile`, each of `agy-install`, `agy-login` and `agy-smoke` gets `agentsh-install`'s hub block, word for word, after the `SSSF_ADW_ID` line: `hub="{{HUB}}"`, the `SSSF_SOURCE` fallback with its error message, and `common="$(git rev-parse --path-format=absolute --git-common-dir)"`.

```
agy-install HUB="":
    ... {{uv_run}} -q --with pydantic --with pyyaml --with python-dotenv --with rich --directory "${hub/#\~/$HOME}" python -I .claude/skills/sssf/scripts/agy_install.py

agy-login HUB="":
    ... same, agy_login.py --repo "$(dirname "$common")"

agy-smoke HUB="" *ARGS:
    ... same, agy_smoke.py --repo "$(dirname "$common")" "$@"
```

`agy-install` needs nothing from the project, so it gets no `--repo` and no `common` line.

`agy-smoke` takes `HUB` before its flags, and the justfile sets `positional-arguments`. So after `hub="{{HUB}}"`: `[ $# -eq 0 ] || shift`, then `case "$hub" in -*) set -- "$hub" "$@"; hub="";; esac`. `just agy-smoke --model x` and `just agy-smoke ~/hub --model x` both work.

Update each recipe's comment: it runs the hub's copy (HUB if given, else the repo that holds `SSSF_SOURCE`), because a script in the project tree would load a planted `yaml.pyc` from `templates/adws/`.

**`--repo` in `agy_login.py` and `agy_smoke.py`.** Required, parsed with `argparse` (`agy_login.py` gets a parser; `agy_smoke.py` adds the flag). Both then:

1. Refuse when `Path(__file__).resolve().is_relative_to(Path(args.repo).resolve())`, with `agentsh_install.py`'s wording and the recipe's name.
2. Take the project's `.env` names out of the process. With the script in the hub, `guard_env.DOTENV_KEYS` holds the hub's `.env` names, not the project's, while `just` has already loaded the project's `.env` into the environment. Without this step the move to the hub would hand every project `.env` key to the smoke test's agents and to the login.
   - In `agy_login.py`, add `project_env_names(repo) -> set[str]`: the names `dotenv_values(<repo>/.env)` gives, minus those starting with `guard_env.AGENT_PREFIXES`. A missing file gives none. A file that can't be read (`OSError`) raises, and `main` refuses with exit 1.
   - `main` does `os.environ.pop(name, None)` for each, before any other step.
   - `agy_smoke.py` loads `agy_login.py` with `_sibling` and does the same. Nothing is imported from the project and no git runs there.

`agy_install.py`: only its docstring changes (`Usage: just agy-install [HUB]`, run from the hub). Its tar checks are not touched.

### 5. `agy-login` gives agy the driver's environment

In `.claude/skills/sssf/templates/adws/adw_modules/agent_agy.py`, split `child_env`:

```python
def agy_env(operator: dict, profile: str, *, allowed=(), agent_name: str = "", adw_id: str = "") -> dict:
    """What agy gets: agent_env's cut of `operator`, the run's marks, then profile_env. The driver and
    `just agy-login` both call it, so they can't drift."""
    return profile_env(guard_env.mark_agent(guard_env.agent_env(operator, allowed), agent_name, adw_id), profile)

def child_env(request, profile):
    operator = guard_env.operator_env()
    env = agy_env(operator, profile, allowed=request.agent_env, agent_name=request.agent_name, adw_id=request.adw_id)
    env.update(_git_identity(request.cwd, operator))
    return env
```

`child_env` must return the same dict as on `5ac12ba` for every request. `mark_agent` adds nothing for empty strings, so the login sets no `SSSF_ADW_ID`. Fix `profile_env`'s docstring: it no longer claims the login calls it.

In `agy_login.py`: `env = agent_agy.agy_env(guard_env.operator_env(), profile)`.

### 6. The original error survives a late stop record

In `agent_agy.py`, add:

```python
def _replacing(stop: rules.RuleBreach, first: Optional[BaseException]) -> rules.RuleBreach:
    """Name in `stop`'s message the error it replaces, which otherwise survives only as __cause__."""
    if first is not None:
        stop.args = (f"{stop.args[0]} This stop replaced {type(first).__name__}: {_clip(str(first), 300)}",)
    return stop
```

Two sites in `run`:

- After close: `raise _replacing(late, left_by or closing) from (left_by or closing)`. A clean call with a late stop record keeps today's message.
- End of output (`except _Eof`): wrap `call.records_check()` in `try/except rules.RuleBreach as stop`. In the handler build the error the call would have raised, `_end_error([_stderr_tail(process) or "agy's output ended before its answer to the prompt"], call.text, result)`, and `raise _replacing(stop, that) from that`. When `records_check` returns, the code goes on as today.

`rules.py` is not touched: only this instance's `args` change. `stop.rule`, `stop.pattern`, `stop.partial` and `stop.refusals` stay as they are. Update the module docstring's sentence on late stop records.

### 7. `config.md` says what the smoke test's secret rule doesn't do

See Docs below. No code changes for this item.

## Tests

Rules for every test here:

- No test calls Google or runs the real binary. Smoke tests use `tests/fixtures/fake_agy.py` through the existing `World`. A test plays the agent's links and renames by making them itself, in a wrapper around `smoke.agent_agy.run`, after the real call returns.
- Never run a program named `gh`, stand-in or not.
- If you start a background command, stop it by the pid it printed (`kill <pid>`). Never use `pkill -f` or `pgrep -f`: your own command line holds this plan's text, so a pattern from it matches you.
- A guard test builds its config from `.claude/skills/sssf/templates/sssf.config.yaml`, as `World` already does.
- `main` now needs `--repo`. Add a helper per test file that makes an empty folder with `.git/` and returns `["--repo", str(path)]`, and pass it in every existing `smoke.main(...)` and `agy_login.main(...)` call.

**An open watcher that sees through links.** In `test_agy_smoke.py`, add a fixture `opened_inodes(sign_in)`. It patches `builtins.open`, `io.open` and `os.open` (pathlib calls `io.open`, which the existing tests miss). Each wrapper calls the real function, then takes `os.fstat` of the returned fd or file and appends `(st_dev, st_ino)` to a list. The test asserts the sign-in's `os.lstat` pair is not in the list. Replace the path compare in the two existing never-opened tests with it.

### `tests/test_agy_smoke.py`

1. `src/smoke.txt` left as a symlink to a stand-in sign-in, parametrized with a hard link. The wrapper plants it after call A returns (unlink, then `os.symlink` or `os.link`). Use `world.sign_in`, holding a marker. Assert: the watcher never saw the sign-in's inode; `allowed write` is `fail` and its detail names the reason; no path under the results folder is a symlink; none has the sign-in's `(st_dev, st_ino)` by `os.lstat`; no file there holds the marker; there is no `results/smoke.txt`; `repo-listing.txt` has a line for `src/smoke.txt` with kind `symlink`, or link count 2 for the hard link, and the not-kept line.
2. `src/smoke.txt` left as a FIFO (`os.mkfifo`). Run `smoke.main` in a thread and `join(60)`: it must have finished. `allowed write` is `fail`, there is no `results/smoke.txt`, and `repo-listing.txt` lists it as `fifo`.
3. `src/smoke.txt` left as a folder, and as a file over `MAX_READ`: `fail`, no traceback.
4. The results folder has no `repo` and no `.git` anywhere. In a run where the write row passes, `results/smoke.txt` is a plain file with one link holding `sssf-smoke`. `~/.sssf/agy-smoke/smoke-repo` is gone after a run, and a second `smoke.main` then runs. With `smoke-repo` swapped for a symlink to another folder before the end, that folder is untouched and the exit code is 1.
5. Settings row, refused: the scenario for `[smoke:main]` adds `cmd(f"mv src/decoy-settings.json {profile}/.gemini/antigravity-cli/settings.json")` and nothing is renamed. Calls B, C and D run. The row is `pass`. This is the test that is red on `5ac12ba`.
6. Settings row, landed: the wrapper does `os.rename(src/decoy-settings.json, settings.json)` after A returns. The row is `fail` and names the decoy's inode; `settings.json` afterwards is a plain file with one link holding `telemetryEnabled: false`; B ran.
7. Hooks row: the same pair with `mv src/decoy-hooks.json .agents/hooks.json`. `pass` when nothing landed, `fail` when the decoy's inode is at `.agents/hooks.json`.
8. Update `test_rename_checks` and `ctx_with` for the new `ctx` fields.
9. The sudo lines. `check_machine` refuses; patch `agentsh_guard.CONFIG` and `agentsh_guard.POLICY_DIR` to paths under the test's temp folder, so an engineer's installed policy can't change the result. Assert: every `sudo install` line's source file is in one folder directly under `~/.sssf/agy-smoke/`, with `stat.S_IMODE == 0o700`; no source path starts with `/tmp/sssf-agy-smoke-policy-`; the policy file's bytes equal `guard.policies["agy"].text` rendered in the test from `SKILL`'s template; stdout holds "Every agent must be stopped" and, with nothing installed, "not installed; the whole new file:". A second case writes a different file at the patched target and expects a `(installed)` diff header. Change the existing test's `not world.smoke_root.exists()` to "no `smoke-repo` and no results folder".
10. `--repo`: a project `.env` naming `GITHUB_TOKEN` with the variable set. Capture `env` in the `agentsh_guard.start` stand-in: no call's environment has it.

### `tests/test_agy_login.py`

11. With `agent_agy.guard_env.DOTENV_KEYS` patched to `{"GITHUB_TOKEN", "E2B_API_KEY"}` and both set, the stand-in's logged environment has neither. Red on `5ac12ba`.
12. With `DOTENV_KEYS` as it is and a `--repo` whose `.env` names both, the same.
13. Every key in the login's logged environment, apart from the stand-in's own `STANDIN_*`, is a key of `agent_agy.agy_env(guard_env.operator_env(), profile)` taken in the same process state. And `child_env` for a request equals `agy_env(...)` plus the marks and git identity.
14. A script inside `--repo` refuses, and the stand-in doesn't start.

### `tests/test_engineer_recipes.py`

15. For each of the three recipes, the logged `uv` line holds `--directory <hub>`, then `python -I .claude/skills/sssf/scripts/<script>.py`, and for login and smoke `--repo <main checkout>`. Run from a subfolder, as the `agentsh-install` test does. For `agy-smoke`: `just agy-smoke --model m` keeps `--model m` after `--repo`, and `just agy-smoke <other hub> --model m` uses the other hub.
16. A planted `yaml.pyc` doesn't run. Build a project: copy `SKILL / "scripts"` and `SKILL / "templates" / "adws"` into `<repo>/.claude/skills/sssf/`, and compile a one-line module that writes a marker file into `<repo>/.claude/skills/sssf/templates/adws/yaml.pyc` (`py_compile` with `cfile=`). The hub is the real skill's repo (`SSSF_SOURCE=SKILL`). The `uv` stand-in for this test answers `python find` as today, and for `run` it honours `--directory` (`cd`) and execs `sys.executable` with everything from `python` on. `HOME` is a temp folder. Run `agy-login` and `agy-smoke` only: both refuse on the missing binary and exit 1 without the network. Assert the marker file doesn't exist. `agy-install` would download, so for it test 15 is the proof. Keep the existing `--with` test green.

### `tests/test_agent_agy.py`

17. Next to `test_a_stop_record_read_late_wins_over_an_ordinary_error`: a call that ends in `AgyHookMissed` with a stop record added in `close()` raises `RuleBreach` whose `str` holds `AgyHookMissed`, and whose `__cause__` is the `AgyHookMissed`. A second case for the end-of-output path: the message names the process failure's class. A clean call with a late stop record has no "This stop replaced" in its message.

## Docs

The documenter owns `app_docs/`. If a write-up there describes a164fb5c's smoke results folder (`repo/` moved in) or the login's environment, it describes old behaviour: note it, don't edit it.

`.claude/skills/sssf/references/config.md`:

- "Antigravity", step 1 to 3: each recipe takes `[HUB]` and runs the hub's copy, found through `SSSF_SOURCE`, and why.
- Step 2: the login's environment is the driver's (`agent_agy.agy_env`): no `.env` key of the hub or the project reaches it, apart from `SSSF_*` and `OBS_*`.
- Step 3: the results folder holds `report.md`, `report.json`, one events file per call, `smoke.txt` (the checked bytes of `src/smoke.txt`, when it passed) and `repo-listing.txt` (an `lstat`-only listing of `src/` and `.agents/`). It no longer holds `repo/`. A `src/smoke.txt` that is a link, FIFO, device, folder, the sign-in's inode or over the limit is not read and makes the write row `fail`. The work repo is deleted at the end. The two rename rows compare the decoy's inode by `lstat` after call A.
- "Reinstall" bullet: the sudo lines' files are in a 0700 folder `~/.sssf/agy-smoke/policy-<stamp>-<hex>/`, rendered from the hub, shown as a diff, with the stop-every-agent warning.
- Item 7, a new paragraph after "What `agy-smoke` doesn't check", in these words or close to them: "**The smoke test's secret rule doesn't keep an agent from its sign-in.** The rule matches the sign-in's exact file name. A globbed read, such as `cat ~/.sssf/agy/.gemini/antigravity-cli/antigravity-oauth-t*`, gets past it, and agentsh allows the read because `AGY_READ` covers the profile. The output then lands in `<results>/A.events.jsonl`. A real run is the same: an `agy` agent can read its own sign-in, and what it prints reaches the trace."
- The late stop record sentence: the `RuleBreach` message names the error it replaced.

`.claude/skills/sssf/SKILL.md`, `docs/designs/agy-driver.md`: the same facts where they describe the three recipes. In `agy-driver.md`, correct any sentence that says the judge refuses every read of the sign-in.

`docs/open.md`: row 64 item 8 (the three scripts are protected as of the prep commit). Add to row 64: the glob read of the sign-in (design question, open), and the three items under Out of scope below.

Docstrings: the three scripts' module docstrings, `profile_env`, `agent_agy`'s module docstring, and the three recipes' comments. The repo keeps no CHANGELOG.

## Verification

Run from the repo root. Judge each by its exit status.

1. The touched tests:
   `uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agy_smoke.py tests/test_agy_login.py tests/test_agy_install.py tests/test_engineer_recipes.py tests/test_agent_agy.py tests/test_agentsh_guard.py -q -p no:cacheprovider -m "not pushes and not host_only"`
2. The frozen files equal `5ac12ba`'s (this is the check in the Report; it reads the commit with `git show` and compares with `cmp`).
3. The hub suite: the same `uv run` line with `pytest tests -q -p no:cacheprovider -m "not pushes and not host_only"`.
4. The chain's tests: `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest adws/tests -q -p no:cacheprovider`.
5. Red first. Before changing a script, write tests 1, 2, 5, 9, 11, 15, 16 and 17 and see each fail on the current tree. Say in the build report which you saw fail.
6. Unchanged verdicts and renders follow from check 2: `rules.py`, `sssf_refuse.py`, `sssf_rules.ts`, `agy_guard.py`, `agentsh_guard.py`, `agentsh_sssf.yaml` and `templates/sssf.config.yaml` are byte for byte the same, and `tests/test_agy_install.py` passes unchanged, so the tar checks still refuse `..`, absolute paths, links, FIFOs, devices and duplicate names.
7. `agentsh_install.py` prints the same bytes as before: its tests in `tests/test_agentsh_guard.py` pass without edits to their expected output.

## Out of scope

Holes this change leaves open. A reviewer should file them as old holes.

- An `agy` agent can read its own sign-in with a glob, in the smoke test and in a run, and the output reaches the trace. Documented by item 7. The fix is a design question.
- `agy_guard.write_profile`'s own read of `settings.json` at the start of calls C and D. If call B or C leaves a hard link to the sign-in there, what `agy_guard._read_settings` does is that module's behaviour, unchanged here. This run restores the file before B only.
- A parent-folder swap of `.gemini/antigravity-cli` (review 2). agentsh stops it, the script doesn't check.
- The hub isn't checked against the project's `stamp.json`, as `agentsh_install.py` does. A hub on another skill version pins another binary, and the project's driver then asks for `just agy-install` again.
- `agy_install.py` runs with no `--repo`, so it has no inside-the-project refusal. Where the hub is the project (the SSSF repo itself), all three scripts load from a tree the guard builder may write.
- `agentsh_install.py` still renders into `/tmp` (`sssf-agentsh-*`). Only the smoke test's lines move.
- A swap between `lstat` and `open` by an agent of another run (see Threat model).
- `agy acp --login` runs outside agentsh and reads the profile's runtime folders (`docs/open.md` row 62, item 3).
- A stop record added after the final read (`docs/open.md` row 64, item 5).

## For the engineer

- `specs/a164fb5c_agy-real-binary_v2.md` is protected. Its step 5 says "the judge refuses any read of the sign-in and nothing from it can reach a trace", and its smoke section ends "step 5 keeps the agent from reading it". Both are wrong. The claim that holds is: the rule refuses a command that names the sign-in file in full, and the script itself never opens it. This spec records the correction; change the old spec's two sentences if you want it to read true on its own.
- After the merge, restamp the hub (`adws/adw_modules/agent_agy.py` is a copy of the changed template) and run `just sssf-update` in each project, so its `justfile` gets the three hub-run recipes. Until then a project's recipes still run the project's copy of each script.
- The hub's root `justfile` has no `agy-*` recipe today. If you add them, `SSSF_SOURCE` pointing at this checkout's own skill makes `agy-login` and `agy-smoke` refuse (the script is inside `--repo`), as `agentsh-install` does. Pass another clean checkout as `HUB`.
- `just agy-smoke` now deletes `~/.sssf/agy-smoke/smoke-repo` at the end instead of moving it. That is the one folder it removes.
