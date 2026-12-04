# A set-up command that fails in a VM gets one more try

Run it with `just simple-sdlc specs/tasks/vm-setup-retry.md --worktree --sandbox openshell`, on the hub's own config. The baseline is `main` at the commit that adds this brief. It's the `docs/open.md` row that starts "A fresh VM is sometimes refused a connection". The code is `run_setup` in `templates/adws/adw_modules/worktree.py` and its two callers for a VM: `set_up` in the same file and `open_verify` in `sandbox_remote.py`. None of it is guard code. If the change seems to need a guard file that `CLAUDE.md` lists, stop and say why.

## What's wrong

`repo.yaml`'s `worktree_setup` runs in each new VM, at the start of the run and again for every verify round. Now and then a new OpenShell VM is refused one connection to a host its policy allows. `npm ci` then stops with `connect EACCES 198.18.0.3:443` on one package, and the run fails with no check run. One project's logs show it in five runs from 2026-11-19 to 2026-12-04. At verify it throws away the agents' finished work. The cause is unknown, and a relaunch has passed.

## The change

1. **In a VM, a set-up command that exits non-zero runs once more,** in the same VM, after 5 seconds. If it then passes, set-up goes on to the next command. Each command gets its own second try, and never a third.
2. **These get no second try:**
   - a command that timed out, which has already used its whole `worktree_setup_timeout`
   - an exception from the VM itself, which ends the run as it does now
   - any command on this machine, under `sandbox: none` or in `just rebase`
3. **The failure shown is the first one.** When both tries fail, the message and its last lines of output come from the first try, and it says the second try failed too. A command that can't run twice, such as a plain `mkdir`, would otherwise hide the real reason.
4. **The command's log holds both tries,** each with its exit code and its output. `NN.log` keeps its name and its first two lines.
5. **The trace says a command was tried again.** One `log` event, `setup_retry`, names the command, the phase (`setup` or `verify`), the first try's exit code and whether the second passed. A run whose commands all pass the first time writes none.
6. **The docs.** In `references/config.md`, the `worktree_setup` row says a command that fails in a VM runs once more, so it must be safe to run twice. The bullet "A `worktree_setup` the builder's change breaks stops the run" stays true. Leave `docs/open.md` to the engineer.

## The bar

- **Red on `main`, green after:** in a stand-in VM, a command that fails once and then passes lets the run go on, at set-up and at verify. Both write `setup_retry`.
- **Red on `main`, green after:** a command that fails twice with different output stops the run, and the message shows the first output. It ran exactly twice.
- **Stays green:** a timed-out command runs once, in a VM too. A failing command on this machine runs once, at set-up and in a rebase.
- **Stays green:** a later command doesn't run after an earlier one has failed for good.
- No test waits the real 5 seconds.
- **Every existing test passes.** A test that counts the commands a failing set-up runs in a VM may change, and the spec names each one.

## Running the tests

From `.claude/skills/sssf`, run `tests/test_worktree.py` and the tests of `open_verify` in `tests/test_sandbox_remote.py`, with `-m 'not pushes and not host_only'`. Leave the whole suite to verify.

## Out of scope

- Finding out why the VM refuses the connection.
- A setting for the number of tries, and a second try for checks or agents.
- `adws/`, the hub's own copy, which `just hub-update` changes later.
