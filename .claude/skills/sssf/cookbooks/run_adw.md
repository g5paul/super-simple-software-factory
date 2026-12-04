# Run ADW

Run a workflow and report on it. **You run and observe — you never step into the process or do the work yourself.**

## Step 0 — translate the request

**Read [how_to_prompt_for_the_eng.md](how_to_prompt_for_the_eng.md) before you launch anything.** The prompt you pass is read by every agent in the chain, so it gets written deliberately: same intent, sharper words, verified paths, and a stated "done means". That cookbook is the whole procedure; this one starts once you have the prompt.

## The orchestrator's posture

The ADW is the worker. Your job is to launch it, watch the trace, and tell the engineer what happened. Do not read the agent's target files and "help", do not fix the code an agent was supposed to fix, do not edit an envelope. If a run fails, report the failing phase and its violations — the fix is a config, prompt, or ADW change, made deliberately, and then a re-run.

## Launch

**Check how the repo loads SSSF's recipes first.** If its own justfile has a `mod sssf 'sssf.just'` line, every recipe in this cookbook takes the `sssf` prefix: `just sssf rosters`, `just sssf phases <adw_id>`, `just sssf procs <adw_id>`, `just sssf kill <adw_id>`, `just sssf merge <adw_id>`. Otherwise run them as written.

Which chain to launch is decided in `how_to_prompt_for_the_eng.md`, and the short version is: **the ADW the engineer named, or else the most complete composed chain the work justifies — never a single-agent one.** Read `ls adws/adw_*.py` and the `Phases:` line in each docstring to see what this repo has; the names below are shape, not a menu.

```bash
sh adws/sssf_run.sh adws/<end-to-end-chain>.py "add a /health endpoint"
sh adws/sssf_run.sh adws/<plan-build-verify-chain>.py requests/health.md
sh adws/sssf_run.sh adws/<build-first-chain>.py "implement the plan" --adw-id a1b2c3d4
sh adws/sssf_run.sh adws/<recon-chain>.py "where is auth handled" --config path/to/other.config.yaml
```

Launch every chain this way, or with its `just` recipe, which does the same. `adws/sssf_run.sh` runs the script with `uv run --no-config` and a Python of 3.11 or later from outside the repo, so the launch reads no `uv.toml`, no `[tool.uv]`, no `.python-version` and no `.venv`. `./adws/<chain>.py` goes through the same launcher. Don't type a bare `uv run` of an `adws/` script: it reads the folder's uv config, in the main checkout too.

The prompt is inline text or a file path. Launch in the background so you can poll while it works; the `adw_id` is printed on startup — capture it, everything else keys off it.

Redirect its output to a file (`> run.log 2>&1`), never through a pipe like `| head` or `| tail`. A pipe closes when that command exits, and the chain's output has nowhere to go. The trace has every line the chain prints, so read the trace, not the pipe.

### Listen for the roster

The chain says *what runs*; the config says *who runs it*. **If the engineer references a roster, a config, or a model tier, pass it — do not fall through to the default.**

```bash
just rosters                            # every roster on disk, and the model each agent runs
```

That prints the path to pass and who is in it, in one read:

```
adws/adw_sssf_config/sssf.config.yaml
    planner     fireworks/accounts/fireworks/models/kimi-k3
    builder     google/gemini-3.6-flash (inherited)
adws/adw_sssf_config/sssf.frontier.config.yaml
    planner     anthropic/claude-opus-5
```

Read those from disk every time. Rosters are the engineer's to add, rename, and retune, so a name you remember from a doc is a guess.

They will rarely say `--config`. Treat any of these as naming a roster, then resolve it to a file:

| What they say | What it means |
|---|---|
| "run it on the frontier config", "use the frontier roster" | the roster file whose name matches |
| "run this with the big models", "use the sota roster" | the non-default roster — confirm which if there is more than one. Each config's header comment lists the names it answers to, so `head -3` on the file settles it |
| "have opus plan this one" | a roster whose planner is that model; if none exists, say so rather than editing the config mid-request |
| nothing about models at all | the default, `adws/adw_sssf_config/sssf.config.yaml` |

`--config` takes the path directly; the justfile recipes read `SSSF_CONFIG` instead:

```bash
sh adws/sssf_run.sh adws/<chain>.py "<prompt>" --config adws/adw_sssf_config/sssf.frontier.config.yaml
SSSF_CONFIG=adws/adw_sssf_config/sssf.frontier.config.yaml just <recipe> "<prompt>"
```

Two things that bite:

- **Never swap rosters on your own.** A different roster is a different cost and a different result. If the default's model looks wrong for the work, say so and let the engineer choose.
- **Switching rosters mid-session breaks resumption.** `agent_map.json` records the model each coding-agent session was created with, so a joined run (`--adw-id`) whose config now names a different model starts that agent **fresh** instead of resuming its context window. That is deliberate — a bad resume is worse — but it means "plan on the frontier roster, then build on the default" costs the builder its accumulated context. Say so when you report it.

`--adw-id` is optional on **every** ADW. Given one, the run joins that session if it exists or creates it pinned to exactly that id: same `sessions/{adw_id}/` dirs, same `context_handoff/`, envelopes appended, and each agent resumes its existing coding-agent context window via `agent_map.json`. That is how you chain ADWs — plan under one id, then build under the same id.

### On its own branch: `--worktree`

Without it, a chain works and commits on the branch that is checked out, in the engineer's own checkout. With `--worktree`, the run gets branch `sssf/<adw_id>`, cut from the tip of the checked-out branch, in its own folder at `adws/adw_data/worktrees/<adw_id>`. The engineer can keep working while it runs, and nothing reaches their branch until it's merged. It applies to `adw_simple_sdlc`, `adw_plan_build_test`, `adw_plan_build_test_quality`, `adw_build_test`, and `adw_tickets`, which builds the whole feature on the one branch (see `cookbooks/tickets.md`).

- **Add it only when the engineer asks** for a separate branch, a branch per run, or to keep working while it runs. Never add it on your own judgement.
- The engineer's uncommitted changes are not part of the run. The run says so on startup.
- Write a prompt file outside the checkout, in your scratchpad. A file left in the checkout makes `just merge` refuse until it's gone.
- Up to `max_worktree_runs` in `adws/adw_sssf_config/repo.yaml` go at once, 2 by default. A launch over the cap refuses and names the runs alive. See "Beside another run" below.
- If `repo.yaml` sets `max_live_cost`, every live run, plain or worktree, shares it. A launch while they're at it refuses, and a run stops at its next call with `LiveBudgetStop`, naming each run and its spend. Report that to the engineer; resume after a run finishes, or with a higher cap.
- If `repo.yaml` sets `max_daily_cost`, the repo's runs in the last 24 hours share it, finished ones too. A launch over it refuses, and a run stops at its next call with `DailyBudgetStop`. Both say when it drops under. Report that time to the engineer; resume with `--adw-id` then, or with a higher cap.
- A pi agent signed in with ChatGPT stops with `UsageLimitStop` when the plan is out of usage. OpenAI gives no reset time, so there is none to report. Report the stop, the plan's usage page (https://chatgpt.com/settings/usage), and the run's adw_id to resume with once the engineer says the plan has usage again. Don't relaunch on a timer.
- An agent that writes nothing for `max_silence_minutes` in `repo.yaml`, 15 by default, is stopped, and the run fails with `SilentStop`. Read the agent's `raw_output.jsonl` for its last step, often a command that never returns, such as a server started in the foreground. Report that step and the adw_id to the engineer. Resume with `--adw-id` once they've said how to avoid it; raise the limit only when they say the step is meant to be that quiet.
- If `~/.config/sssf/limits.yaml` sets `max_daily_cost`, every registered repo's runs share it. The stop is `MachineBudgetStop`; it lists each repo's share and when it drops under. Report both. Only the engineer raises it: the file is theirs, not the repo's.
- `--adw-id` resumes a worktree run inside its own folder, with or without the flag, and refuses once it has been merged or discarded.
- The trace stays in the main checkout, so watching it works the same.
- If `repo.yaml` has `worktree_setup`, the run's first phase is `setup`, which installs what a fresh checkout lacks. When it fails, no agent has started: report its message, and the log it names, to the engineer. A resume on the host skips it. A resume of a VM run makes a new VM and runs it again, so a set-up failure or a set-up stop shows up on the resume too. `just rebase` runs it again. In a VM, a command that exits non-zero is tried once more after 5 seconds; when both tries fail, the message shows the first failure, the log it names holds both tries, and the trace has a `setup_retry` event for each command tried again.

```bash
sh adws/sssf_run.sh adws/<chain>.py "<prompt>" --worktree
just merge <adw_id>      # only a successful run: fast-forward, or a merge commit if the branch moved on
just discard <adw_id>    # drop the run's branch and folder, whatever state it is in
just rebase <adw_id>     # ff_only repos, only on the engineer's word: onto the launch branch, then recheck
```

Report the branch with the result. **Run `just merge` only when the engineer says to**: the merge is the gate. It refuses unless the run succeeded, the launch branch is checked out, the checkout is clean, and the run's worktree has nothing uncommitted. The merge lands only the branch's commits, so work left uncommitted in the worktree would be removed with it; every worktree chain commits its green work, `adw_build_test` included. If the refusal names files, tell the engineer and let them choose between committing them in the worktree and `just discard`, which drops them and says how many. In a repo that only takes fast-forwards, `merge: ff_only` in `adws/adw_sssf_config/repo.yaml` (or `--ff-only` for one merge) refuses a launch branch that moved on, with nothing changed. The rebase is then the engineer's call, never yours. When they say to, `just rebase <adw_id>` moves the branch onto the launch branch and reruns `adw_quality` in the worktree. Under `host_agents: false` the rebase is refused (it would run the run's code on this machine): discard the run and run the request again. A conflict or a failed check puts the branch back as it was. Then `just merge` again. A conflict aborts, leaves the checkout as it was, and keeps the branch; tell the engineer and show the commands it printed. Neither recipe pushes.

### Beside another run

A repo can have more than one worktree run going, up to its `max_worktree_runs`. Each is its own launch with its own adw_id, merged on its own.

- **Start a second only when the engineer asks for one.** If a request arrives while a run is going, say which run is going and ask: start this one beside it, or wait. Never decide that yourself.
- Both need `--worktree`. A plain run works in the engineer's checkout, which a worktree run's merge needs clean.
- Watch each by its adw_id. Report each one when it finishes, with its own adw_id, status, cost, and branch, without waiting for the other.
- Merge neither without the engineer's word, and merge one at a time. The first fast-forwards. The second makes a merge commit, or, in an `ff_only` repo, refuses until the engineer has you run `just rebase` (under `host_agents: false` that refuses too, so discard the second run and run it again).
- Each run's `max_run_cost` holds for that run alone, so two runs can spend up to twice it between them. The usage check before each agent's first call doesn't see the other run's calls either, so two runs can pass `rate_limit_stop` together and go a little over it.
- In the container, each worktree run gets its own project environment, built on its first `uv run`, so its first check is slower. Merge and discard remove it.

### In a VM: `--sandbox vercel`, `e2b` or `openshell`

Use it only when the engineer asks for it, with the provider they name, or when the repo's `adws/adw_sssf_config/repo.yaml` sets `sandbox: vercel`, `sandbox: e2b` or `sandbox: openshell`. Then a new run of these chains goes to that provider's VM without the flag. Pass `--sandbox none` to keep one run on this machine only when the engineer says to. Don't change the setting yourself: it's the engineer's call, made in a commit. It's built for `adw_simple_sdlc`, `adw_build_test`, `adw_plan_build_test` and `adw_plan_build_test_quality`, and for ticket runs ([tickets.md](tickets.md)) and trials ([trial.md](trial.md)). The design is `docs/designs/remote-sandboxes.md` in the SSSF repo.

When the engineer asks to switch an installed repo to `sandbox: openshell`:
1. Check the four things install step 12 checks ([install.md](install.md)): `/dev/kvm` readable and writable, `openshell`, `openshell-gateway` and `podman` on `PATH`, every pi agent on an `openai/` model, and every tool the repo's `quality.py` checks and `worktree_setup` call in the image's list. If one fails, say which and stop there.
2. In `adws/adw_sssf_config/repo.yaml`, set `sandbox: openshell`. If it has `local_guard: agentsh`, set `local_guard: none` too, since agentsh needs `sandbox: none` and SSSF refuses the pair at launch. Tell the engineer that the ADWs that take no `--sandbox`, such as `adw_scout` and `adw_quality`, and any run with `--sandbox none`, then run on this machine under the base guards alone, unless step 2a sets `host_agents: false`. Commit both lines in one commit.
2a. Optional, for a repo whose justfile loads `.env`: also set `host_agents: false`. Then the ADWs that take no `--sandbox`, `--sandbox none`, resumes of host runs and trials refuse at launch, and so do `just rebase` and `just quality` on a run's code. Tell the engineer; it's their call, made in a commit.
3. Leave the agentsh install in place: the service and the prune timer serve every repo on the machine, and this repo's policies in `/etc/agentsh` do nothing while `local_guard` is `none`. They're used again if the repo goes back to agentsh. Removing them takes `sudo`, which is the engineer's.
4. Check the image: `podman image exists "$(sh adws/sssf_run.sh .claude/skills/sssf/scripts/openshell_image.py --tag)"` says whether the image the repo needs is built. If it isn't, tell the engineer to run `just openshell-setup`; don't run it yourself, since it starts a system service and builds an image. The tag hashes the Containerfile SSSF writes, which covers the skill's recipe, the repo's folder and the Python, so an SSSF update can change it. One `just openshell-setup`, and one rebuild of the E2B template (`scripts/e2b_template.py`), covers the three guard runs (2455ee08, df1cf51c, fe7d1dba).

The VM's Python is `sandbox_python` in `repo.yaml` when it is set, otherwise what uv picks in the main checkout. A `.python-version` below 3.11 breaks SSSF's own scripts, which now refuse and name the file. To give the VM an older Python, set `sandbox_python`, not a pin file. Changing it needs `just openshell-setup` again, because the tag covers it.
5. Run one small request. A `sandbox_end` log row at its end shows the run used the VM.

Switching back is the same in reverse: `sandbox: none`, and `local_guard: agentsh` if the repo had it.

```bash
sh adws/sssf_run.sh adws/<chain>.py "<prompt>" --sandbox vercel    # or e2b, openshell, or none for this machine
```

- It implies `--worktree`, so merge, discard, rebase and `max_worktree_runs` work as for any worktree run. The chain stays on this machine, and its agents, checks, git and `worktree_setup` run in a VM made for the run and deleted at its end.
- Commits come back to `sssf/<adw_id>` after each commit. If the run stops, uncommitted work in the VM is saved to `adws/adw_data/sessions/<adw_id>/sandbox-uncommitted.patch`, not applied. Ask the engineer before applying it.
- Claude Code agents run there, and pi agents on `openai/` models, which use the engineer's ChatGPT sign-in. A pi agent on another provider stops the run before anything is made, with a message that names it. A pi agent's `harness_engineering` extensions load from the run's clone in the VM, so each must be a file committed in the repo at the run's starting commit; one that isn't stops the run, naming the agent and the path.
- A Claude Code agent needs the engineer's own Claude token in `~/.config/sssf-sandbox/token.env`, SSSF stops a run whose VM commands would get `ANTHROPIC_API_KEY` or `ANTHROPIC_AUTH_TOKEN`. A key in this machine's env or a gitignored `.env` stays here and doesn't stop it. A key in a committed `.env` goes in with the clone, unchecked, so tell the engineer if the repo tracks one. A pi agent needs `pi` signed in to ChatGPT on this machine; SSSF hands each call a short-lived token from it, and the login stays here. Vercel needs `VERCEL_TOKEN`, `VERCEL_TEAM_ID` and `VERCEL_PROJECT_ID` in `.env`; E2B needs `E2B_API_KEY`. Never read these files' values; check them by key name.
- E2B makes the VM from SSSF's `sssf` template, which the engineer builds once per E2B team with `just e2b-template` from a repo whose `.env` has the key. If E2B says the template doesn't exist, tell the engineer that; don't build it yourself. The template installs `claude` as root, so rebuild it once after the update that did that.
- Before any agent starts, SSSF reads the VM's tool versions. If one is missing or too old, the run stops in its `sandbox` phase naming the tool, the version found and the minimum, and nothing has run. Report that message. Don't rerun on the other provider or with `--sandbox none` unless the engineer says to. A note that a tool is a newer major than SSSF has run on doesn't stop the run; report it with the results.
- If the provider won't make the VM, for example past Vercel's Hobby allowance or E2B's credit, the run stops in its `sandbox` phase with the provider's message. Report that message. Don't rerun without `--sandbox` or with `--sandbox none`, and don't switch providers unless the engineer says to.
- Report the VM name, VM seconds and `cpu_seconds` from the run's `sandbox_end` log row with the other results (in `sssf.db` it's `type='log'` with `name='sandbox_end'`, so query by name, not type), and on E2B its `vm_cost_usd` estimate too.
- `openshell` is a microVM on this machine, made by NVIDIA OpenShell: free, no API key, and the code never leaves the machine. pi agents run there too. It needs `token.env` only for a roster with a Claude Code agent. Its network is closed except Claude Code to `api.anthropic.com` (a roster with a Claude Code agent), pi to `api.openai.com` (a roster with a pi agent) and read-only package registries, so a command that reaches anywhere else, GitHub included, fails with "Couldn't connect to server". Each one is a `sandbox_denied` log row in the trace, with the program and the destination; report them with the results. A denial never stops the run. If the run stops in its `sandbox` phase saying the CLI, the gateway or the image is missing, tell the engineer to run `just openshell-setup`; don't run it yourself, since it starts a system service and builds an image. The recipe enforces this inside a run: it refuses when `SSSF_ADW_ID` is set, as it is for every agent SSSF starts. A session outside a run isn't marked, so there it won't stop you, and this instruction still applies. A repo opens more hosts with `sandbox_allow` in `repo.yaml`, the engineer's call like `sandbox`. `just sandbox-usage` doesn't count it, since it has no allowance.
- When the engineer asks what VM runs have used of the providers' free allowances, run `just sandbox-usage`, naming other repos' `adws/adw_data/sssf.db` if they share the account. It counts SSSF's runs only; the provider's dashboard is the bill.

## Observe

The trace db is `adws/adw_data/sssf.db`. It is WAL, so reads never block the running writers — poll it as often as you like.

```bash
# where the run stands
sqlite3 adws/adw_data/sssf.db \
  "select seq, name, kind, owner, status, attempt from phases where adw_id='a1b2c3d4' order by seq;"

# the live tail — cursor on rowid, same query the visualizer polls
sqlite3 adws/adw_data/sssf.db \
  "select rowid, type, name, started_at from events where adw_id='a1b2c3d4' and rowid > 0 order by rowid limit 50;"

# why a phase failed
sqlite3 adws/adw_data/sssf.db \
  "select attempt, gate, passed, checks_json from gate_results where adw_id='a1b2c3d4';"

# session-level status
sqlite3 adws/adw_data/sssf.db \
  "select adw_id, request, status, total_tokens from sessions order by started_at desc limit 5;"

# what an agent actually did, slowest tool calls first
sqlite3 adws/adw_data/sssf.db \
  "select name, tokens, started_at, ended_at from events
   where adw_id='a1b2c3d4' and type='tool_call' order by ended_at desc limit 20;"
```

Poll on a cursor: keep the highest `rowid` you have seen and query `where rowid > ?`. Don't re-read the whole table each pass.

`tool_call` rows carry a real span, so durations come off the columns — see `references/observability.md` for which fields each event type populates.

The ADW also narrates to stdout, and every line it prints is written to the db as a `log` event — terminal and swim lane tell the same story by construction, so tailing the background process is a valid second view rather than a competing source of truth.

Files are the raw record if you need more than the db shows: `adws/adw_data/sessions/{adw_id}/{agent}/raw_output.jsonl` (full coding-agent stream), `envelope.json` (the parsed final response), `prompts/` (exactly what was sent), and `context_handoff/` (what agents wrote for each other).

## When a run is stuck

A hung coding agent produces no events at all, so the trace goes quiet rather than red. Read it in this order:

```bash
just phases <adw_id>     # which phase is still `running`
just procs <adw_id>      # what that phase is actually running, with pids
just kill <adw_id>       # stop it: the chain first, then its agents
```

`processes` rows with `ended_at IS NULL` are the live ones. If `procs` shows a pi child but the phase has produced no `tool_call` events and its `raw_output.jsonl` is empty, the agent never got started properly — check the model resolves and that nothing is blocking the subprocess, rather than waiting it out. `just kill` stops the chain first, so it can't retry the phase with a new agent, and then the agents. Pids get reused, so before signalling one it checks the live process still runs the recorded script or agent binary, and started no later than the trace recorded it. Any pid that fails the check is left alone and reported as `NOT stopped`.

A killed run ends `fail` and its process rows close, so the trace never claims work is in flight that is already dead. A killed worktree run keeps its branch and folder; `just discard <adw_id>` removes them.

## Report

Tell the engineer, in order: which chain and which roster you launched (name the config whenever it was not the default), which phase is running now (or which failed), phase statuses in sequence, and for a failure the gate violations or the error verbatim. A `verify_N` phase that shows `success` means the checks ran, not that they passed: a failing check hands the output to the builder, and its phase still succeeds. Read each verify phase's `checks` tally, or the `quality:*` events' `passed`, and report how many rounds failed and why. Remember **every phase defaults to `fail`** — a phase showing `fail` may simply never have completed; `queued` means it never started. Don't dress up a partial run as a success.

For a visual live view, the visualizer app in the skill (`just obs`, which prints its address: the first free port from 4600, or `SSSF_OBS_PORT`) polls this same db — sessions as cards, runs as swim lanes, phases and tool calls drill-in. `just obs-all` shows every repo SSSF is installed in, in one dashboard, under a panel with the Claude account's usage limits and where its spend went, and, once a repo has run in a remote VM, each provider's free allowance. A `--sandbox` run's page shows its VM, VM time, CPU and cost. The sqlite queries above remain the headless equivalent.

## Send a feature upstream

In a fork, the feature's commits sit on top of the SSSF install, and its runs add records under `specs/` and `app_docs/`. `just export` builds a local branch, `export/<name>`, on `upstream/main`, holding only the feature's product changes. **Run it only when the engineer asks**, and only in a repo with an `upstream` remote.

Name the feature the way it was built:

```bash
just export --run <adw_id>        # a run, merged or not: the commits its trace records
just export --feature <slug>      # a ticket feature: the commits with SSSF-Feature: <slug>
just export <branch>              # a branch: its commits since it left main (--base <branch> otherwise)
```

`just merge` deletes a worktree run's branch, so for a merged run use `--run`. `--onto <ref>` picks another base than `upstream/main`.

The export replays each commit onto the base without its SSSF files (`adws/`, `.claude/skills/sssf/`, `.scratch/`, `.githooks/`, `sssf.just`, `docs/sssf.md`, and records named `specs/<adw_id>_*.md` or `app_docs/<adw_id>_*.md`). The project's own `specs/` and `app_docs/` files go with it. A commit left empty is dropped, a merge that only joins history is skipped, and `SSSF-*` trailers come off the messages. Then it runs `export_checks` from `repo.yaml` in the export's own tree. It never fetches, never pushes, and leaves the feature's branch and the checkout as they were.

It stops, with no branch built, when:

- the checkout has uncommitted changes to tracked files;
- `export/<name>` already exists. Pass `--replace` only when the engineer says to rebuild it;
- a `--run` commit is on no branch, because the run was rebased or discarded. Export the branch its work landed on instead;
- every commit holds only SSSF files, so nothing is left;
- a commit won't apply onto the base, usually because it leans on a fork commit upstream lacks. It names the commit. Report it; whether that fork commit goes upstream first is the engineer's call;
- a merge carries changes of its own, such as a conflict resolution. It names the merge;
- a line the export adds still names an SSSF path, such as an `adws/` exclude in `pyproject.toml`. It names the file and line, for the engineer to fix on the feature branch.

A failed check still builds the branch and exits 1. Report the check and its output. With no `export_checks`, the report says "unchecked": tell the engineer, since nothing has shown the export works without SSSF. The report also gives the date of the local `upstream/main`. Fetch a newer one only when the engineer says to, then export again with `--replace`.

Report the branch, its commits, the commits dropped or skipped, the files changed and each check's result. The export keeps each commit's author, which is the identity git committed with, the global one unless the repo sets its own. So report the authors' email too (`git log --format=%ae <onto>..export/<name>`), and tell the engineer if it's an address they may not want public. The engineer reviews the branch, then pushes it and opens the PR. Both are theirs, never yours.
