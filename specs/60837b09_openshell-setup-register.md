# Plan: `just openshell-setup` registers its gateway with the OpenShell CLI

Run id: `60837b09`. Brief: `specs/tasks/openshell-setup-register.md`.

## Goal

`just openshell-setup` starts the gateway at `https://127.0.0.1:17670` but never tells the
`openshell` CLI about it, so on a new machine `openshell status` says "No gateway configured".
Add a third command, `register`, to `openshell_gateway.py`, and call it from the recipe after
the service starts and before `openshell status`.

## What the builder can and can't touch

- The builder's `writes` unlock `.claude/skills/sssf/`, so the script, its tests, the template
  justfile and `references/config.md` are all the builder's.
- The hub's root `justfile` is protected. **Do not edit it.** Its change is under
  "For the engineer" at the end. No test compares the two files, so the suite passes while the
  hub's copy waits.
- Do not edit `specs/`, `docs/projects.md`, `app_docs/`, or any guard file
  (`sandbox_openshell.py`, `test_sandbox_openshell.py`).

## Files to change

| File | Change |
|---|---|
| `.claude/skills/sssf/scripts/openshell_gateway.py` | add `register` |
| `.claude/skills/sssf/templates/justfile` | call `register`; one sentence in the recipe's comment |
| `.claude/skills/sssf/tests/test_openshell_gateway.py` | `register` tests; recipe-order tests |
| `.claude/skills/sssf/tests/test_openshell_setup_refuses.py` | recipe-order assertion with the logging `uv` stand-in |
| `.claude/skills/sssf/references/config.md` | say the setup registers the gateway |
| `docs/open.md` | delete the "**OpenShell setup.**" row; trim the older row that names the same gap |
| `docs/designs/hub-on-mac.md` | "After the restart" table: the setup now does it, run 60837b09 |

(The brief names the tests as `tests/test_openshell_gateway.py`; they live under
`.claude/skills/sssf/tests/`.)

## Step 1: `register` in `.claude/skills/sssf/scripts/openshell_gateway.py`

Add two constants beside `UNIT`:

```python
ENDPOINT = "https://127.0.0.1:17670"
NAME = "openshell"
```

Add `register()` after `restart()`. It takes no arguments and uses the existing `run()`
(30 s timeout, captured output), `last()` and `Stop`:

1. Run `["openshell", "gateway", "list"]`.
   - `OSError` or `subprocess.SubprocessError` (missing binary, timeout): raise
     `Stop(f"openshell gateway list failed: {error}")`.
   - Non-zero exit: raise `Stop("openshell gateway list failed: " + last(done.stderr or done.stdout))`.
     This is unlike `restart`'s failed sandbox list, which only warns: here a failed list
     **stops** the setup (exit 1), as the brief asks.
2. Parse stdout line by line. A line is a match when any whitespace-split token, with a
   trailing `/` stripped, equals `ENDPOINT` exactly. Whole-token compare, not substring, so
   `https://127.0.0.1:176700` is not a match. The header line and the leading `*` marker need
   no special handling: neither is the endpoint. The entry's name is the first token that
   isn't `*`.
3. Match found, under any name: print one line to stdout, e.g.
   `The OpenShell CLI already has a gateway at https://127.0.0.1:17670 (sssf-test); kept.`
   Return 0. Run nothing else.
4. No match: run
   `["openshell", "gateway", "add", ENDPOINT, "--local", "--name", NAME]`, exactly these
   arguments in this order, once.
   - `OSError`/`SubprocessError`: `Stop(f"openshell gateway add failed: {error}")`.
   - Non-zero: `Stop("openshell gateway add failed: " + last(done.stderr or done.stdout))`.
   - Zero: print `Registered the gateway with the OpenShell CLI as 'openshell' (https://127.0.0.1:17670).`
     and return 0.

   An entry at another endpoint is never touched: `register` only lists and adds. If an entry
   named `openshell` already exists at another endpoint, the CLI's own `add` error is what
   stops the setup, shown through `last()`. Don't add a remove or rename.

`main()`:

- `choices=["size", "restart", "register"]`.
- `--config` becomes `required=False` (default `None`). After parsing, if the command is
  `size` or `restart` and `args.config` is `None`, call
  `parser.error("--config is required for size and restart")` (exit 2, as argparse did
  before). `register` ignores `--config`.
- Keep the `SSSF_ADW_ID` refusal where it is, before any dispatch, with its message
  unchanged: it then covers `register` too. Keep `script_python.check` as is.
- Dispatch `register` to `register()` inside the same `try/except Stop`.

Docstring (part of the change):

- First line: "Size the OpenShell gateway's VMs, restart it when that is safe, and register
  it with the OpenShell CLI. `just openshell-setup` runs all three steps."
- Add the usage line `sh adws/sssf_run.sh <skill>/scripts/openshell_gateway.py register`.
- Add a paragraph: "`register` reads `openshell gateway list`. When no gateway there has the
  endpoint https://127.0.0.1:17670 it runs `openshell gateway add https://127.0.0.1:17670
  --local --name openshell`; an entry with that endpoint, under any name, is kept. A failed
  list or add stops with the command's last lines."
- "Both refuse while SSSF_ADW_ID is set…" becomes "All three refuse…", twice in that paragraph.

Stdlib only: `test_the_header_matches_the_imports` must still pass, so add no import outside
the standard library and keep `# dependencies = []`.

## Step 2: the recipe in `.claude/skills/sssf/templates/justfile`

In `openshell-setup`, add one line between the `restart` line and the `openshell_image.py --repo .` line:

```
    {{uv_run}} .claude/skills/sssf/scripts/openshell_gateway.py restart --config "$conf"
    {{uv_run}} .claude/skills/sssf/scripts/openshell_gateway.py register
    {{uv_run}} .claude/skills/sssf/scripts/openshell_image.py --repo .
    openshell status
```

That order keeps what worked on the Mac: `generate-certs`, then the service start
(`systemctl --user enable --now`), then the add. It comes after `restart` so the gateway is in
its final state, and before the image build so a failed build doesn't leave the CLI unregistered.

In the comment block above the recipe, after the sentence that ends "…and no sandbox is
listed.", add: "It registers the gateway with the openshell CLI as `openshell` when the CLI
lists none at https://127.0.0.1:17670, and keeps an entry that is there." Keep the block's
line wrapping style (lines under about 95 columns, each starting `# `), and keep the last
comment line (`# set up the local OpenShell gateway…`) last, since `just --list` shows it.

## Step 3: tests

Stand-ins only. No test runs the real `openshell`, `openshell-gateway`, `podman` or
`systemctl`; `HOME` stays the temp folder `environment()` already sets. Never create or run a
program named `gh`. No test here starts a background command; if one ever does, stop it with
`kill <pid>` on the pid it printed, never `pkill -f` or `pgrep -f`.

### `.claude/skills/sssf/tests/test_openshell_gateway.py`

Extend `FAKE`'s first `case` with two arms (the stand-in already logs `"$name $*"` first):

```sh
  "openshell gateway list") printf '%s\n' "$FAKE_GATEWAYS"; exit "${FAKE_GATEWAY_LIST_CODE:-0}";;
  "openshell gateway add") [ -z "$FAKE_ADD_ERR" ] || printf '%s\n' "$FAKE_ADD_ERR" >&2
                           exit "${FAKE_ADD_CODE:-0}";;
```

(`FAKE` is a Python string, so `\n` is written `\\n` as on the existing lines.) For the failed
list, print the list's error to stderr the same way, e.g. a `FAKE_GATEWAY_LIST_ERR` variable.
In `environment()`, pop `FAKE_*` leftovers is not needed; default `FAKE_GATEWAYS` to the
header-only table so existing recipe tests stay deterministic.

Tables, from the real CLI's output, as module constants:

```python
HEADER_ONLY = "  NAME       ENDPOINT                 TYPE   SOURCE  AUTH"
LISTED = HEADER_ONLY + "\n* sssf-test  https://127.0.0.1:17670  local  user    mtls"
ELSEWHERE = HEADER_ONLY + "\n* other      https://10.0.0.5:8080    remote user    mtls"
ADD = "openshell gateway add https://127.0.0.1:17670 --local --name openshell"
```

Add a helper that runs the script without `--config`:
`subprocess.run([sys.executable, "-I", str(SCRIPT), "register"], env=environment(tmp_path, **extra), capture_output=True, text=True)`.

New tests (names are suggestions):

1. `test_register_adds_the_gateway_when_none_is_listed`: `FAKE_GATEWAYS=HEADER_ONLY`. Exit 0;
   `calls()` is exactly `["openshell gateway list", ADD]`. **Red on main** (`register` is not
   a choice, exit 2).
2. `test_register_keeps_an_entry_at_the_endpoint_under_any_name`: `LISTED`. Exit 0; `calls()`
   is exactly `["openshell gateway list"]`; stdout names `sssf-test`.
3. `test_register_adds_beside_a_gateway_at_another_endpoint`: `ELSEWHERE`. Exit 0; calls are
   list then `ADD` and nothing else (no remove, no second add).
4. `test_register_does_not_match_a_longer_endpoint`: a row with `https://127.0.0.1:176700`
   only. `ADD` is called.
5. `test_a_failed_gateway_list_stops_with_its_last_lines`: `FAKE_GATEWAY_LIST_CODE=3` and a
   multi-line error (7 lines). Exit non-zero; stderr holds the last line and not the first;
   no `gateway add` in `calls()`.
6. `test_a_failed_gateway_add_stops_with_its_last_lines`: `HEADER_ONLY`, `FAKE_ADD_CODE=1`,
   `FAKE_ADD_ERR="mTLS certificates must already exist for a local gateway"`. Exit non-zero;
   stderr holds that text; exactly one add was tried.
7. `test_register_refuses_inside_a_run`: `SSSF_ADW_ID="abc12345"`. Exit non-zero, one stderr
   line with "engineer's to run" and "outside an SSSF run", `calls() == []`. Leave
   `test_both_refuse_inside_a_run` as it is.
8. `test_size_and_restart_still_need_config`: `[SCRIPT, "size"]` with no `--config` exits 2
   and calls nothing.
9. `test_recipe_text_registers_between_the_start_and_the_status` (no `just` needed, so it
   runs everywhere, including in this run where `just` isn't on `PATH`): read
   `SKILL / "templates" / "justfile"`, take the lines from `openshell-setup:` to the next
   blank line, and assert that exactly one line, stripped, equals
   `{{uv_run}} .claude/skills/sssf/scripts/openshell_gateway.py register`, and that its index
   is after `systemctl --user enable --now openshell-gateway` and before `openshell status`.
   **Red on main.**
10. `test_recipe_registers_after_the_start_and_before_the_status` (`@needs_just`, and the
    same `# host_only…` comment plus `@pytest.mark.host_only` the other recipe tests carry):
    `recipe_run(tmp_path, FAKE_ACTIVE_ENTER=<future stamp>, FAKE_GATEWAYS=HEADER_ONLY)`. Exit
    0; in `calls()`, `index("systemctl --user enable --now openshell-gateway") <
    index("openshell gateway list") < index(ADD) < index("openshell status")`, and `ADD`
    appears once. `recipe_run`'s `uv` stand-in already execs the real script for any
    `openshell_gateway.py` call, so `register` runs for real against the stand-in `openshell`.
    **Red on main** where `just` is installed. A second call with `FAKE_GATEWAYS=LISTED`
    (fresh `tmp_path` or a cleared log) shows no `gateway add`.

Update the module docstring's first line to mention registering.

The existing `size` and `restart` tests must pass **unchanged**. Two things to watch:
`restarts()` and exact-`calls()` assertions in the direct script tests are unaffected because
`size`/`restart` never call `gateway list`; the two existing recipe tests now also log
`openshell gateway list` (and an add), which none of their assertions exclude.

### `.claude/skills/sssf/tests/test_openshell_setup_refuses.py`

Here `uv` is a stand-in that only logs, so `register` shows up as a `uv` line. In
`test_recipe_gets_past_the_check_without_the_variable`, add:

```python
register = ("uv run --no-config --no-project --python /stand-in/python "
            ".claude/skills/sssf/scripts/openshell_gateway.py register")
assert log.index("systemctl --user enable --now openshell-gateway") < log.index(register) < log.index("openshell status")
```

`test_recipe_refuses_inside_a_run` stays as is: it already proves the recipe calls nothing
inside a run.

## Step 4: docs

1. `.claude/skills/sssf/references/config.md`, the paragraph that starts "`--sandbox
   openshell` runs the agents, checks and git…" (about line 769). After the sentence "It
   creates `gateway.toml` when it's missing; in an existing one it changes only the three VM
   sizes and keeps everything else.", add: "It registers the gateway with the `openshell` CLI
   as `openshell` (`openshell gateway add https://127.0.0.1:17670 --local --name openshell`)
   when `openshell gateway list` has no entry for that endpoint, and keeps an entry that
   exists, whatever its name. If the list or the add fails, setup stops with the command's
   last lines." In the same paragraph's "It refuses inside a run" part, nothing changes.
2. `docs/open.md`:
   - Delete the whole table row that starts `| **OpenShell setup.**` (about line 84).
   - The older row that starts `| **OpenShell.** Three gaps in `just openshell-setup``
     (about line 67) names the same gap. Change "Three gaps" to "Two gaps" and delete its
     sentence "It never registers a gateway with the CLI: this machine's registration,
     `sssf-test`, is left from the 2026-11-07 test, so a fresh machine may pass setup and fail
     `openshell status`." Keep the rest of the row and its columns.
3. `docs/designs/hub-on-mac.md`, the table under "**After the restart, 2026-12-15.**" in
   "OpenShell in the VM": in the row "`just openshell-setup` doesn't register the gateway with
   the CLI", change the last cell's ending "open.md row" to "Since run 60837b09 the setup
   does it: `openshell_gateway.py register` adds the entry when the CLI lists none at that
   endpoint". Leave "The new order" list as written; it is the record of the plan.

No `CHANGELOG` exists. `docs/guide/` and `docs/fork.md` describe the setup at a level that
stays true ("starts the gateway and builds the image"); leave them.

For the documenter: no `app_docs/` write-up describes `openshell_gateway.py` or the recipe's
steps, so none goes out of date.

## Verification

From the repo root:

```bash
cd .claude/skills/sssf && uv run --python 3.13 --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_openshell_gateway.py tests/test_openshell_setup_refuses.py -q -p no:cacheprovider
```

Judge it by exit status. It exits 0 on main today (49 passed, 8 skipped: the `needs_just`
tests skip here because `just` isn't on this run's `PATH`). After the build it must exit 0
with the new tests in the count. Before writing the script change, run the new tests once and
see tests 1 and 9 fail, so "red on main" is shown.

Also check by reading:

- `register` with `HEADER_ONLY` logs exactly one `openshell gateway add https://127.0.0.1:17670 --local --name openshell`.
- With `LISTED`, no `gateway add` is logged.
- The template recipe has the `register` line after `systemctl --user enable --now openshell-gateway` and before `openshell status`.
- The root `justfile` is untouched (the builder must not edit it).
- `docs/open.md` has no row starting "**OpenShell setup.**".

## For the engineer

The hub's root `justfile` is protected, so the builder leaves it. After the run merges, make
the same two edits there so the hub's recipe and the template's are the same text again:

1. In `justfile`, recipe `openshell-setup`, add after the `openshell_gateway.py restart --config "$conf"` line:

   ```
       {{uv_run}} .claude/skills/sssf/scripts/openshell_gateway.py register
   ```

2. In the comment above the recipe, add the sentence the template got: "It registers the
   gateway with the openshell CLI as `openshell` when the CLI lists none at
   https://127.0.0.1:17670, and keeps an entry that is there."

Check with:

```bash
diff <(sed -n '/^openshell-setup:/,/^$/p' justfile) <(sed -n '/^openshell-setup:/,/^$/p' .claude/skills/sssf/templates/justfile)
```

Until then, `just openshell-setup` in the hub doesn't register; on the PC that changes
nothing (`sssf-test` is there), and the Mac's VM already has its entry. Other repos get the
new recipe with their next skill update.

`docs/projects.md` (protected) says "Two setup gaps: `just openshell-setup`, and the advice
when `openshell` is off `PATH`" for `sandbox: openshell`. The open.md row it points at still
holds two other gaps, so it stays true; no edit needed.

Not tested by this run: the real `openshell gateway list` output on a machine with no gateway.
The tests use a header-only table, as the brief says. `register` matches the endpoint as a
whole token on any line, so a "no gateways" message instead of a table also leads to the add.
The next `just openshell-setup` on the Mac's VM (entry present) and on any fresh machine is
the real check.
