# `just openshell-setup` registers its gateway with the OpenShell CLI

`just openshell-setup` starts the local gateway at `https://127.0.0.1:17670`, but never tells the `openshell` CLI about it. On a new machine the recipe's last check, `openshell status`, then says "No gateway configured", and every `--sandbox openshell` run fails to reach the gateway. The PC got its entry by hand in the first OpenShell test. The Mac's Lima VM got it by hand on 2026-12-15 with:

```bash
openshell gateway add https://127.0.0.1:17670 --local --name openshell
```

after which `openshell status` said Connected, mTLS, 0.1.7. This run makes the setup do it.

Read first:
- the `openshell-setup` recipe in the hub's `justfile` and in `.claude/skills/sssf/templates/justfile` (the two are the same text and stay so)
- `.claude/skills/sssf/scripts/openshell_gateway.py` and its tests, `tests/test_openshell_gateway.py`
- `tests/test_openshell_setup_refuses.py`, which runs the recipe with stand-in commands
- the `docs/open.md` row that starts "**OpenShell setup.**", and "OpenShell in the VM" in `docs/designs/hub-on-mac.md`

## The change

**1. A `register` step.** After the gateway service starts and before `openshell status`, the setup reads `openshell gateway list`. When no gateway listed there has the endpoint `https://127.0.0.1:17670`, it runs `openshell gateway add https://127.0.0.1:17670 --local --name openshell`. When one has it, under any name, it changes nothing: the PC's entry is named `sssf-test`, and it stays. Put the step in `openshell_gateway.py` as a third command, `register`, so it has the script's checks and tests, and call it from the recipe. It refuses while `SSSF_ADW_ID` is set, as the other two commands do.

**2. A clear failure.** When `openshell gateway list` or `openshell gateway add` exits non-zero, `register` stops the setup with the command's last lines, as `restart` does with a failed list. `openshell gateway add` says mTLS certificates must already exist for a local gateway; on the Mac it worked right after the setup's `generate-certs` and the service start, so keep the step in that order.

**3. Docs.** `references/config.md`, where it describes `just openshell-setup`, says the setup registers the gateway as `openshell` when the CLI has no entry for its endpoint, and keeps an entry that exists. In `docs/open.md`, delete the "**OpenShell setup.**" row. In `docs/designs/hub-on-mac.md`, in the "After the restart" table under "OpenShell in the VM", say the setup now does it, with the run's id.

Keep the hub's `justfile` recipe and the template's the same text.

## Tests

- **Stand-ins only.** The `openshell` the tests run is a stand-in script on `PATH` that logs its arguments and prints a canned `gateway list` table. No test runs the real `openshell`, `openshell-gateway`, `podman` or `systemctl`, or touches the real home: `HOME` is a temp folder.
- **The list's shape.** Use the real CLI's output for the stand-in's table:

  ```text
    NAME       ENDPOINT                 TYPE   SOURCE  AUTH
  * sssf-test  https://127.0.0.1:17670  local  user    mtls
  ```

  and, for a machine with none, an output with the header line only.
- **Never run a program named `gh`** in a test, stand-in or not.
- **Stop a background command by the pid it printed** (`kill <pid>`). Never use `pkill -f` or `pgrep -f` with a pattern: the agent's own command line holds its prompt, this brief included.

## The bar

**Red on main and green after:**
- With a list that has no gateway, `register` runs `openshell gateway add https://127.0.0.1:17670 --local --name openshell` once.
- `just openshell-setup`, with stand-ins for every command it runs, calls `register` after the service starts and before `openshell status`.

**Unchanged:**
- With the list above (`sssf-test` at `https://127.0.0.1:17670`), `register` runs no `gateway add`.
- With a gateway at another endpoint only, `register` adds `openshell` and leaves the other entry alone.
- A failed `gateway list` or `gateway add` stops with a non-zero exit and its last lines.
- `register` refuses while `SSSF_ADW_ID` is set, and the recipe still refuses inside a run.
- The existing `size` and `restart` tests pass as they are.
