# When something goes wrong

Start with the trace. `just phases <adw_id>` shows which phase failed, and the run's last lines name the stop. Most stops come with a message that says what to do. This page adds why, and the fix.

## Install and sign-in

**`/sssf` doesn't show up in Claude Code.** Claude Code finds skills when a session starts. Restart the session, with `claude --continue` to keep the conversation.

**`claude has no login the agents can use`.** The agents run `claude` with your shell's environment, and `claude auth status` there found no sign-in. Sign in by running `claude`. In the operator container, or anywhere you sign in with a token, export `CLAUDE_CODE_OAUTH_TOKEN` in the shell that launches the ADW. A Claude Code session doesn't pass its own token to the shells it runs. To run the same check without starting a run, use `just login-check`.

**`claude would bill the API (apiKeySource=...) on a subscription run`.** A Claude Code agent started with an API key it found somewhere SSSF doesn't clear. SSSF kills the call at its first event, before the call does any work. Remove that key source. If you mean to bill the API, set `SSSF_CLAUDE_AUTH=api_key` instead. [install.md](install.md#4-check-that-it-works) shows how to check past runs.

**`model pattern ... is ambiguous`.** A pi roster names a model without its provider, and pi knows the model under several. Write it as `provider/model-id`, as `just rosters` shows.

**`model pattern ... not found in pi --list-models`.** The run stopped at launch, before any agent ran. pi lists a provider's models only once that provider has a key, so the cause is usually a missing key, such as `FIREWORKS_API_KEY` for the starter planner. `just demo` can pass while a larger ADW stops, because the demo uses only the scout. [install.md](install.md#2-run-the-installer) lists which model needs which key.

**A pi agent fails partway through a run.** A key that's set but wrong passes the launch check. The agent fails when it first calls the provider. Check the key for that agent's provider.

**Every test phase passes, whatever the builder wrote.** `quality.py` is still on its placeholders. `just quality "check"` reports each placeholder block as `not configured`. [customize.md](customize.md#your-checks) shows the fix.

## Stops

A stop ends the run before a call that would go over a limit. SSSF keeps the work done so far, and on a worktree run it keeps the branch too.

| Stop | What hit its limit | What to do |
|---|---|---|
| `RunBudgetStop` | the run's spend reached `defaults.max_run_cost` in the roster, $5 by default | split the task, or raise the cap for this repo |
| `CallBudgetStop` | one Claude Code call reached the agent's `max_call_cost` | split the task, because the call is doing too much |
| `LiveBudgetStop` | every live run together reached `max_live_cost` in `repo.yaml` | wait for a run to finish |
| `DailyBudgetStop` | the repo's last 24 hours reached `max_daily_cost` in `repo.yaml` | wait until the time the message gives, when enough spend ages out |
| `MachineBudgetStop` | every repo's last 24 hours reached `max_daily_cost` in `~/.config/sssf/limits.yaml` | wait, as for `DailyBudgetStop`. The message also lists each repo's share |
| `RateLimitStop` | a Claude usage window is at `defaults.rate_limit_stop`, 0.8 by default | wait for the reset the message names |
| `UsageLimitStop` | the ChatGPT subscription is out of usage | check the subscription's usage page, because OpenAI gives no reset time |
| `SilentStop` | an agent wrote nothing for `max_silence_minutes`, 15 by default | read the agent's `raw_output.jsonl` for its last step, often a server started in the foreground |

If Claude moves your account onto usage credits, which bill at API rates, SSSF stops instead of spending them. If you want runs to spend credits, set `defaults.rate_limit_stop: null`.

**A run stops with "SSSF checks each Bash call against this repo's refuse rules".** A Claude agent on this machine runs each Bash call through SSSF's refuse shell when the repo has refuse rules or a protected secret file; a `.env` is enough. The shell starts on `/usr/bin/python3`, and SSSF wouldn't start it there: the file is missing or isn't an executable file, it or a folder above it isn't root's or another user can write it, or the first line of `adws/adw_modules/sssf_refuse.py` isn't `#!/usr/bin/python3 -IS`. The message names the path. Install the system Python (Debian or Ubuntu: `sudo apt install python3`; macOS: `xcode-select --install`), or run in a VM with `--sandbox`. No agent started.

**Every recipe stops with "SSSF: uv found no Python 3.11 or later outside the repo".** SSSF's scripts need Python 3.11 or later, and the system Python on Ubuntu 22.04 and Debian 11 is 3.10. Run `uv python install 3.12`, then run the recipe again. A Python in the repo's `.venv` or named by its `.python-version` doesn't count.

**A script stops with "SSSF: can't read .../adw_modules/_source_only.py".** Each script's header runs that file to load `adw_modules` from `.py` source only. Either the file is missing or unreadable, or the script's header is newer than the install. Run `git checkout -- adws/adw_modules/_source_only.py`, or `just sssf-update`.

**A launch stops with "host_agents: false, and this launch would put its agents on this machine".** The repo keeps every agent in a VM. Use an ADW that takes `--sandbox`, or see [run.md](run.md#keeping-every-agent-in-a-vm) for what still runs.

**A run stops because a Claude Code settings file changed "since the run's first snapshot".** SSSF takes a snapshot of the Claude Code settings when a run starts: `.claude/settings.json` and `.claude/settings.local.json` in the run's folder and the main checkout, `settings.json` in the Claude config folder, and the `env` keys of the global config. Before each agent call it compares them, and any change stops the run, a change you made yourself included. Look at what wrote the file first. Once it's as you want it, delete the snapshot file the message names and relaunch. Leave these files alone while a run is going.

**A run ends with "This run reached its own limit of 4000 processes".** On Linux each run gets a systemd scope that holds it to 4000 processes, so a runaway agent can't exhaust the machine. Other terminals weren't affected. Look in the run's trace for what started so many. `SSSF_TASK_SCOPE=off` turns the scope off.

## A run that hangs

A hung agent writes no events, so the trace goes quiet instead of red. `SilentStop` catches the hang after 15 minutes. To look sooner:

```bash
just phases <adw_id>    # the phase still running
just procs <adw_id>     # what it's running, with pids
just kill <adw_id>      # stop the chain first, so it can't retry, then its agents
```

If `procs` shows a pi agent, but its `raw_output.jsonl` is empty and the phase has no tool calls, the agent never started. Check that its model resolves with `pi --list-models`.

Under `local_guard: agentsh`, a run that stops with "the agentsh service stopped answering event polls" means three polls in a row took over 5 seconds or failed. On 2026-11-11 the cause was a 32 GB event store, where one poll took 12.9 seconds. To check:

```bash
cat /var/lib/sssf-agentsh-prune/status.json                         # the store's size, last prune, last skip or error
systemctl list-timers sssf-agentsh-prune.timer                      # the prune timer's last and next check
journalctl -u agentsh --since today | grep -c 'event channel full'  # events agentsh dropped today
systemctl --failed                                                  # a prune that recorded an error
```

A store that keeps growing, or a last prune hours old, means the prune keeps skipping or failing; the status file says which. The prune keeps 2 hours of events and rotated audit files, and deletes nothing while the service lists a session with an event in the last 2 hours, so back-to-back runs keep more. The status file's `store_bytes` and `audit_bytes` are the two parts of the 15 GB note. See "The event store" in [config.md](../../.claude/skills/sssf/references/config.md). To reclaim the store's space, with no run going: stop the service, move `events.db` and its `-wal` and `-shm` files aside, and start it again. That leaves the audit log, whose old `audit.jsonl.<N>` files the prune deletes once they are 2 hours old. If the store is small and polls still stop, see the stall in [open.md](../open.md).

A big store also slows agentsh's writes. On 2026-11-11, on a 5.7 GB store, one planner's slowest poll took 3.9 seconds and agentsh dropped 1,015 events in a 14-second burst. After a reset, a planner on a 0.9 GB store polled in 0.33 seconds and dropped none. Slow polls and drop notes on a store of several GB are a reason to reset it.

`check_machine`'s warnings about the store print to the console when each agent starts. The end-of-call `agentsh_denials` event in the trace adds the slowest poll and at least the events agentsh dropped during the call. Look there when a run under agentsh seems slow.

## Worktree runs

**`worktree run ... is still going in this repo, and max_worktree_runs ... allows 2 at once`.** Wait for one run to finish, or stop it with `just kill`. If your checks are safe to run twice at once, you can raise `max_worktree_runs`.

**`just merge` refuses.** `just merge` changes nothing unless all of these hold:

- the run succeeded;
- the run's launch branch is checked out;
- your checkout is clean;
- the run's worktree has nothing uncommitted;
- no `just quality --adw-id` recheck of the run is going.

The message names the one that failed. [run.md](run.md#on-its-own-branch) shows an example.

**`just merge` hits a conflict.** SSSF aborts the merge and keeps the branch and folder. To finish by hand:

1. Run `git merge sssf/<adw_id>`.
2. Resolve the conflict, and commit.
3. Run `just discard <adw_id>`.

[run.md](run.md#two-runs-at-once) walks through one.

**A worktree run fails at its `setup` phase.** A command in `worktree_setup` failed before any agent started. Its log is in the run's session folder, which the message names.

**The checks fail in a worktree but pass in your checkout.** The worktree is a fresh checkout, so it has none of your untracked dependencies. List the commands that install them under `worktree_setup` in `repo.yaml`.

## Tickets

`just tickets` checks the folder before any agent spends, and refuses on:

- a spec with no `## Testing Decisions` section naming the test seams;
- uncommitted changes, or a feature folder that isn't committed;
- `main` or `master` without `--worktree`;
- a ticket blocked by one that doesn't exist, or a cycle.

The message names the file and what's missing. [tickets.md](../../.claude/skills/sssf/cookbooks/tickets.md) covers each.

## VM runs

**`--sandbox runs pi agents on the ChatGPT sign-in only`.** A pi agent in the roster uses a provider other than `openai/`, whose key would have to go into the VM. Use a Claude Code or ChatGPT roster for VM runs.

**`--sandbox openshell` says the CLI isn't on PATH, no gateway answers, or the sandbox image isn't built.** Run `just openshell-setup`, or `just sssf openshell-setup`. The recipe starts the gateway and builds the image. If it stops at `/dev/kvm`, run one of these:

- `sudo chgrp $USER /dev/kvm`, which lasts until WSL restarts;
- `sudo usermod -aG kvm $USER`, then `wsl --shutdown` from Windows, which stops every WSL session.

**A VM run stops with "can't start its agents from files only root can change".** When the VM opened, `claude`, `pi`, `node`, `/usr/bin/setsid`, `/bin/sh`, the launcher's `python3` or the guard folder was missing under the system folders, or it or a folder above it wasn't root's. The message names each path. On OpenShell run `just openshell-setup`; on E2B rebuild the template (`scripts/e2b_template.py`); on Vercel the image keeps `claude` or `pi` where the VM's user can write or outside the system folders, so use `--sandbox e2b` or `--sandbox openshell`. Nothing ran in the VM.

**A VM run stops with "wasn't checked when the VM opened".** SSSF won't start a `claude` or `pi` that `open` didn't resolve and check. The roster didn't name that agent when the VM opened; this is a bug in SSSF's run order, not in the VM.

**A VM run stops with "SSSF's refusal file … is missing or differs".** The VM's copy of `sssf_refuse.py` or `sssf_rules.ts` under `/usr/local/share/sssf` isn't the file this SSSF ships. On OpenShell the image is older than SSSF: run `just openshell-setup` (after updating the repo's modules), then start the run again. On Vercel and E2B, start the run again; if it stops there again, something in the VM is rewriting the file. The same stop names "SSSF's launcher" when `/usr/local/share/sssf/sssf_refuse` is the one that's missing or different.

**A VM run stops with "VM … has no python3 at /usr/bin/python3 or /usr/local/bin/python3".** SSSF's launcher runs the refusal check on one of those two interpreters and the VM has neither, so no agent starts. Install a `python3` at one of them in the VM's image or template. A Claude Code command that prints "SSSF can't check this command" is the launcher failing the same way at run time: it ran nothing.

**The run stops in its `sandbox` phase.** The message comes from the provider or from SSSF. It may name a tool in the VM that's missing or too old, a VM refused past Vercel's Hobby allowance or E2B's credit, or, on E2B, a template that doesn't exist. Nothing in the VM had run yet. If the template is missing, run `sh adws/sssf_run.sh .claude/skills/sssf/scripts/e2b_template.py`.

**A VM run stopped with work in it.** SSSF saves the run's uncommitted work in `adws/adw_data/sessions/<adw_id>/sandbox-uncommitted.patch` and doesn't apply it. Read the patch. If you want the work, `git apply` the patch in the run's worktree.

**A run stopped because its commits were refused.** A VM run says "The VM's commits were refused and did not land"; a local run says a commit "holds paths no agent that ran may write". Each names the commit and the path, and nothing reached your branch.

- **A VM run** leaves your branch where it was and keeps the commits in `adws/adw_data/sessions/<adw_id>/sandbox-refused.bundle`. To read them, run `git fetch <that bundle>` and `git show FETCH_HEAD`.
- **A local run** undoes the commit and leaves its files in your work tree. Before you resume, put each named path back with `git checkout HEAD -- <path>`, unless you made that change yourself: a resumed run takes the tree as it finds it, and its next commit would carry the agent's file.

If the path should be allowed, add it to that agent's `writes` in the roster.

## Updates

**`just sssf-update` refuses.** The update won't run in any of these cases:

- The tree has uncommitted changes. Commit them.
- A run is going. Wait for it to end.
- The skill source is on a branch with commits that aren't on its `main`. Check out `main` in the skill source, or set `SSSF_ALLOW_UNMERGED=1` to update from the branch anyway.

**An update flags a file.** You changed the file, and the skill changed it too. Run the `diff` the update prints. Then run `just take <path>` for the skill's version, or `just keep <path>` for yours.

**The installer prints `skill: unknown (no git source)`.** `SSSF_SOURCE` wasn't set when the installer ran, so it couldn't read the skill source's commit, and `stamp.json` has no `skill` key. Set `SSSF_SOURCE` in `.env`, then update.

## The dashboard

**`just obs` fails at once.** The dashboard needs bun. Install bun, or read the trace with the terminal recipes in [watch.md](watch.md).

**A repo is missing from `just obs-all`.** `just obs-all` reads `~/.config/sssf/projects.json`, which `install.py` writes. To record the repo, run `install.py --update` in it.
