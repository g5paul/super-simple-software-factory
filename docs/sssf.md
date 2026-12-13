# SSSF in the hub

The hub runs SSSF on itself, so guard changes can go through the guard-change chain (`docs/designs/hub-guard-chain.md`). The install sits on `main`. The installer stamped `adws/`, `justfile`, `.env.sample` and the settings under `adws/adw_sssf_config/` from the skill in `.claude/skills/sssf/`.

## What's here

Most of `adws/` is the install, the same files every repo gets. A few parts exist only in the hub, and `sssf-update` never copies them.

| Part | Hub only | What it is |
|---|---|---|
| `adws/adw_*.py`, `adws/adw_modules/` | no | the AI developer workflows (ADWs) and their modules, stamped from `templates/adws/` ([concepts.md](concepts.md)) |
| `adws/adw_data/prompt_engineering/` | no, except two | each agent's prompts. `guard_spec_reviewer/` and `bypass_reviewer/` belong to the guard-change chain ([Guard changes](#guard-changes)) |
| `adws/adw_data/harness_engineering/` | no | pi extensions: `subagents.ts` and its helper `themeMap.ts` |
| `adws/adw_guard_change.py` | yes | the ADW every change to guard code goes through; it builds as `guard_builder` ([Guard changes](#guard-changes)) |
| `adws/adw_sssf_config/sssf.config.yaml` | yes | the hub's roster. Its hub-only parts are the three guard-chain agents and the shipped guard paths in `protected_files` |
| `adws/check_projects.py` | yes | checks each project after an update ([Check the projects' updates](#check-the-projects-updates)) |
| `adws/levers.py` | yes | the four levers, week by week ([The four levers](#the-four-levers)) |
| `adws/phase_times.py` | yes | each chain's usual phase times, and the runs well past them ([Phase times](#phase-times)) |
| `adws/features.py` | yes | what each feature cost ([What each feature cost](#what-each-feature-cost)) |
| `adws/tests/` | yes | tests for the four hub scripts above |
| `local.just` | yes | the hub's recipes, which the justfile loads: `guard-change`, `projects`, `levers`, `features`, `phase-times` and `hub-update` |
| `.claude/agents/bypass-reviewer.md` | yes | the second bypass review before every guard merge ([Guard changes](#guard-changes)) |
| `.githooks/pre-push` | yes | the secret scan and private-name check on every push ([secret-scan.md](secret-scan.md)) |

## Ground rules

- `adws/` is main's guard. A run changes the skill in `.claude/skills/sssf/`, never `adws/`, and `adws/` is a protected path. The two meet only when an update lands on `main`.
- Runs cut their own branch from `main` and commit locally. The engineer runs every push. A `forbid` rule with `on_match: refuse` refuses `git push` and the `gh` commands that write to GitHub, and the pre-push hook refuses a push while `SSSF_ADW_ID` is set.
- Agents bill to the Claude subscription through its sign-in. `.env` holds no API key.

## Install

```bash
sh .claude/skills/sssf/scripts/sssf_run.sh .claude/skills/sssf/scripts/install.py --coding-agent claude_code
```

The hub's roster is the Claude Code starter ([config.md](../.claude/skills/sssf/references/config.md#starter-rosters) lists each starter's seats), with these changes:

| Agent | Model | Thinking | Why |
|---|---|---|---|
| planner, reviewer, standards_reviewer, spec_reviewer | Fable 5.2 | medium | The medium week, from 2026-11-20 to 11-27 13:00 UTC. The Fable week before it (efc25f9, at high) cost $4.28 a plan to Opus's $1.65 with no drop in review rounds; see the open.md row on the Fable planner. The starter has Opus 5.5 here |
| builder, ticket_builder | Sonnet 5.5 | medium | as shipped |
| scout, documenter | Haiku 5.5 | medium | as shipped |
| guard_spec_reviewer, bypass_reviewer | Opus 5.5 | high | the guard-change chain's reviewers, kept on Opus through the Fable week so the guard check doesn't change mid-trial |
| guard_builder | Sonnet 5.5 | medium | the builder plus the shipped guard paths, for the guard-change chain only |

The last three are hub-only. After the medium week, the planner stays on Fable at medium or goes back to Opus; see the open.md row on the Fable planner.

`protected_files` adds the hub's own rules and records to the shipped list: `.claude/agents/`, `CLAUDE.md`, `CLAUDE.local.md`, `docs/projects.md` and `adws/tests/`.

`repo.yaml` sets `max_worktree_runs: 1`, because the suite's process-kill tests are timing-sensitive. It sets `worktree_setup: []`, because the suite needs only `uv`.

Check the billing as in [install.md](guide/install.md#4-check-that-it-works).

## Quality

`adws/adw_modules/quality.py` has two blocks. The hub has no lint, format, typecheck or build step.

| Block | argv |
|---|---|
| test | `uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests -q -p no:cacheprovider` |
| chain_test | `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest adws/tests -q -p no:cacheprovider` |

The skill's suite takes about five and a half minutes, and `chain_test` a few seconds. Run cea6fe8d's verify, on 2026-11-10, took 320 and 2.4 seconds. The hub has no CI, so these two blocks are the whole check.

## Run and watch

`just simple-sdlc path/to/task.md` runs the usual ADW, `adw_simple_sdlc`. `just sessions`, `just phases <adw_id>` and `just obs` read the trace.

## Guard changes

Guard code fails quietly. A bug passes every test and lets an agent through. The chain exists because that happened twice. A rule change passed its tests and let `cat <<EOF | bash` past every agent rule, and two project sessions caught it only after the update went out. Then the git-directory guard took 17 bypass-review rounds by hand, each finding a way around the newest fix ([the post-mortem](postmortems/git-dir-guard.md)). The chain runs that review on every change, judges each finding against a baseline and a bar the spec sets, and stops after three rounds instead of seventeen. [concepts.md](concepts.md#guards) says what guard code is for.

<p align="center">
  <img src="../images/12_guard_chain.svg" alt="The guard-change chain: planner, spec reviewer, builder and verify, then the bypass reviewer; a blocking finding goes back to the builder for at most three rounds; the run passes and commits for the engineer to merge, or stops with guard_report.md" width="850">
</p>

Run a change to guard code through `adws/adw_guard_change.py`, on its own branch cut from `main`:

```bash
git checkout -b guard-<slug> main
just guard-change specs/tasks/<task>.md      # adws/adw_guard_change.py ..., through the launcher
```

The run goes through these steps:

1. The planner writes a spec with a threat model, a baseline, a bar and what's out of scope.
2. `guard_spec_reviewer` passes the spec before any code.
3. `guard_builder` changes the guard, and verify runs the hub suite and the chain's own tests.
4. `bypass_reviewer` judges a snapshot commit of the tree against the baseline, for at most three rounds.

The hub's `protected_files` list the shipped guard code: the fourteen modules `CLAUDE.md` names (the ten it named before, plus `repo_settings.py`, `guard_run.py`, `guard_env.py` and `guard_types.py`), `agentsh_guard.py`, `agentsh_sssf.yaml` and `scripts/agentsh_install.py`. The tests that pin them and the fixtures those tests read are listed in the config too. So is what Python would import in a guard module's place: a package folder, a link or a compiled module of the same name, and `adw_modules/__init__` in any form, which runs before every one of them. Only `guard_builder` names these paths in `writes`, so every other agent, `builder` and `ticket_builder` included, is refused on them and rolled back. The chain's plan and build briefs tell its planner and builder that those paths are `guard_builder`'s to change. A new guard module, test or fixture is unprotected until the engineer adds it to both lists in the config. A change to what the verdict code imports, or to `GUARD`, `LATER` or `WIRING` in `tests/test_guard_imports.py`, is a guard change and goes through the chain. Left out, because feature work changes them every week or they only provide plumbing: `data_types.py` (the guard's models moved to `guard_types.py`), `repo.yaml`, the sandbox modules, `agents.py`, `session.py`, the prompts, the starter rosters and `conftest.py`.

Both suites set `tmp_path_retention_policy = failed` in a `pytest.ini`: one at the repo root for `pytest adws/tests`, one in `.claude/skills/sssf/` for `pytest tests`. A passing run removes its `tmp_path` folders and a failing test keeps its own. The skill's `pytest.ini` ships with `sssf-update` and does the same in an installed repo, where it also keeps that suite's rootdir at `.claude/skills/sssf`. Both files are needed: a root `pytest.ini` alone would move the skill suite's rootdir to the repo root. A worktree of a branch cut before this change picks up the main checkout's root `pytest.ini` once it lands, which changes that worktree's rootdir.

Two pytest markers, registered in the skill's `tests/conftest.py`, name the tests that can't pass under agentsh. `pushes` marks a test that runs `git push`. `host_only` marks a test that passes outside agentsh and failed under it in every run of the base, whether its error names the sandbox or only follows from a denial. Each mark's comment says which. An agent's own run under agentsh leaves them out with `pytest tests -q -m 'not pushes and not host_only'`. Verify runs as code outside agentsh with no `-m`, so it runs every test, and its result is the one that counts.

Bypasses, harms and new false positives block. `--allow-false-positives` turns off the last for one run. `--base` names the baseline ref, `main` by default. `--worktree` runs on branch `sssf/<adw_id>` in its own worktree instead of the current branch. A fix that adds module-level state or a `global` to a guard module stops the run, and so does the reviewer's `adds_mechanism`.

The chain has no `--sandbox` flag, so it runs where the hub's `repo.yaml` says: on the host, under agentsh. An SDLC run in the hub passes `--sandbox openshell`.

Without `--worktree`, the run holds the hub's checkout on its branch until it ends, and `sssf-update` in every project refuses while the skill source has commits not on `main`. If a rollout may overlap the run, use `--worktree`.

Some findings need an agent on the host, in a run with `--sandbox none`, to write a file outside the repo that the host later runs. Such a finding is a local-mode limit, not a bypass. Decision 14 in [openshell-sandbox.md](designs/openshell-sandbox.md#decided-by-the-engineer) says why.

Every finding lands in `context_handoff/guard_report.md`. A run that passes commits the code. A run that stops leaves the code in the tree for the engineer. Nothing merges to `main` on its own.

Before a passing run merges, the `bypass-reviewer` subagent (`.claude/agents/bypass-reviewer.md`) reviews the branch a second time, from the base and head refs alone. It hasn't read the spec, so it isn't held to the spec's idea of what could go wrong. On 2026-11-14 it found five bypasses in a run the chain had passed.

The chain, its prompts, its three roster agents and its tests are hub-only (`guard_builder` uses the builder's prompts): `adws/adw_guard_change.py`, `adws/adw_data/prompt_engineering/` under `bypass_reviewer/` and `guard_spec_reviewer/`, and `adws/tests/`. An update never touches them. `max_run_cost` is $30 here, since a run can make three Opus bypass reviews at up to $5 each, and from 2026-11-13 its planner is Fable at up to $4 a call.

## Update SSSF

`just sssf-update` refuses here, because the skill source is this repo's own copy. The hub updates from the install clone instead, which the next section describes. After a skill change merges to `main`, move the clone forward, then update on a short branch:

```bash
just hub-update
```

`just hub-update` runs `git -C ~/github/sssf-install pull --ff-only`, then runs `.claude/skills/sssf/scripts/install.py --update` through the launcher with `SSSF_SOURCE=~/github/sssf-install/.claude/skills/sssf` exported. To use another clone, name it in `SSSF_INSTALL_CLONE` in `.env`.

Then run `just take` or `just keep` on each flagged file, as in the install cookbook, and fast-forward `main`. The stamp records the clone's `skill` commit, which the agentsh install checks.

## The install clone

`~/github/sssf-install` is a `git clone --no-local` of this repo, with its own `.git`. A plain local clone would share object files with the hub, which agents may write, and git doesn't check an object's hash when it reads it, so an agent's object would run as `agentsh_install.py` from the clone. No run uses it, so no agent can edit it, under the base guards alone or under agentsh. Every agentsh install, the hub's own included, runs from it:

```bash
just agentsh-install ~/github/sssf-install      # from the project, for its policy
```

The recipe runs `uv run --directory ~/github/sssf-install .claude/skills/sssf/scripts/agentsh_install.py --repo <project>`. Name the clone, because the recipe's default, the repo holding `SSSF_SOURCE`, is the hub itself here.

The install refuses to run from inside the project it installs for, so the hub can't use its own checkout. The clone isn't a worktree either, because a guard run's agents work in worktrees under this repo and share its `.git`.

After each merge, move the clone forward with `git -C ~/github/sssf-install pull --ff-only`. Keep the clone clean, because the install refuses a dirty source.

## The dashboard

Run the dashboard from here with the factory board:

```bash
just factory
```

The dashboard reads the machine-wide registry, so it shows every project from any repo. Run from here, it's built from the skill source, always the newest, and nothing runs in a project's repo. It only reads their traces.

`just obs-all` starts the same dashboard without the board. `just obs` in a project still shows that one repo.

## The factory board

`just factory` starts the dashboard with `--factory <hub>`, and its landing page gains a health board for every registered repo and this machine. The page runs in this order: the account panel, the board, then the project cards. A tile per section gives its red, amber and ok counts and its worst problem; click one to list only that section. Below the tiles, each item takes one line, red first, with the number that tripped it. Click a line to see what's wrong in full and the next step, a command or which session to ask. The red, amber and ok counts above the tiles open and close each level's lines: red and amber start open and ok closed, and the browser remembers the choice. The header keeps the red and amber counts in view; click them to go to the board. The tab title carries the red count.

- **Projects**, from `check_projects.py --json`: red for a dirty tree, a skill that doesn't match the hub's at its stamp, or a failed last quality run; amber for a skill behind the hub's latest, or no passing quality run since the update.
- **Machine**: free memory, leftover pytest processes, live VMs from the traces, agentsh's store size and the last prune, and each trace's slowest agentsh poll and dropped `ptrace_execve` events in the last day.
- **Runs**, from each trace and `phase_times.py --json`, for the last 24 hours: red for a failed or stopped run, a guard run with a blocking finding or a bypass, or a phase at three times its usual top; amber for a refusal, a blocked spec review, a phase at twice its usual top or a run at twice its usual cost.

The board only reads. It never kills a process or starts a prune; the row says how. The page polls every 10 seconds. Projects and runs are cached for 30 seconds, and "refresh now" reruns the two scripts. The thresholds are constants in `apps/visualizer/server/factory_limits.ts`.

The board names every repo. Before a screenshot or an export, tick "listed only": it hides every row of a repo in `.git/sssf-private-names` and says how many it hid. On 2026-11-11 the listed-only JSON named none of them. The server listens on `127.0.0.1` only, and `curl 'http://127.0.0.1:<port>/api/factory?listed=1'` gives the same board as JSON. Why it's built this way, and what was left out, is in [the design](designs/factory-page.md).

## Check the projects' updates

After the hub asks each project session to update, check their reports:

```bash
just projects      # adws/check_projects.py, through the launcher
```

The script reads every project in the install registry except the hub. It fails a project in any of these cases:

- its `stamp.json` names a different skill commit;
- its last stamp commit isn't "Update SSSF to skill <h>";
- its tree isn't clean;
- its committed `.claude/skills/sssf` differs from this repo's at that commit;
- no `adw_quality` run has passed since the update.

A stray or leftover skill file shows as `extra`. The script only reads git and each trace, so it's safe on a repo whose session owns it.

- `--skill <h>` expects an older commit.
- `--repo <name>` checks one repo.
- `--listed` leaves out the repos `.git/sssf-private-names` lists and says only how many. Its output is safe to paste into this public repo.
- `--json` prints one object for the factory page, with the same exit code. Each repo adds `stamped`, `behind` and `at_stamp`, so a repo that is only behind the hub can be told from one whose skill copy was changed.

The script and its tests are hub-only, like the guard-change chain.

## The four levers

`just levers` (`adws/levers.py` through the launcher) prints one row per ISO week, across every repo in the install registry. It counts the levers `docs/research/thinking-in-threads.md` describes:

- runs, and the most at once;
- minutes and agent tool calls per agent run;
- agents per run;
- touches, and agent tool calls per touch.

A touch is an agent run's engineer phase or a merge commit, so it measures the sessions' launches as much as the engineer's attention. The script's docstring says what each column counts. Three columns show yield. Accepted is the runs whose status is `success`, $/accepted is the week's spend per accepted run, and longest is the longest agent run.

- `--weeks N` sets the window.
- `--by-repo` adds a table per repo.
- `--listed` leaves out private repos, as `check_projects.py` does.
- `--real` leaves out quality-only runs and the repos `.git/sssf-test-beds` names, one per line. The file lives in `.git`, so no name is committed.

The script only reads, and it's hub-only.

## What each feature cost

`just features` (`adws/features.py` through the launcher) joins each repo's agent runs to the commits that reached its main line. The main line is the current branch, unless `--branch REPO=BRANCH` names another.

- Runs that landed at one point are one feature, with its cost, run count and lead time. The script matches a rebased commit by patch-id, then by subject.
- Runs that never landed are pending while a branch still holds them, and gone otherwise.
- The script counts runs with no commits apart.

`--repo NAME` picks one repo and can repeat. `--weeks`, `--listed` and `--real` work as in `levers.py`. `levers.py --by-type` gives one row per ADW. Both scripts only read, and both are hub-only.

## Phase times

`just phase-times` (`adws/phase_times.py` through the launcher) reads every repo's trace and prints, per chain, the median and 90th percentile of each phase, of the whole run and of its cost, from the chain's last 50 successful runs. Numbered phases share a row, so `bypass_review_N` covers every round. Phases under a minute are left out unless you pass `--all`.

It then lists everything in the last 14 days that took more than twice its 90th percentile: a phase, a phase still running, a whole run, or a run's cost. A chain needs 10 successful runs before anything is judged, and nothing under a minute counts as slow. `--days`, `--factor`, `--history` and `--min-runs` change those numbers, and `--listed` works as in `levers.py`. `--json` prints the rows in seconds and each slow item with its ratio to the p90, for the factory page.

A slow phase isn't a failure: `SilentStop` already stops an agent that writes nothing for 15 minutes. This finds the ones that kept writing and ran long. It also lists phases still marked running in a run that ended, which a restart left open before the tracer closed them at `session_finish` (2026-11-11).

## If the hub session goes to the background

On 2026-11-02 the hub session became a background job without the engineer meaning it to. The next day, `claude --continue` refused to open it, with "Your most recent conversation moved to a background session ... registered from another machine or container". `claude --resume 8236c0c7-361e-485d-966a-a6f30eaa813f` brought it back.

The likely cause is pressing the left arrow on an empty prompt, for example twice after clearing the line with Backspace. Claude Code's agent view takes that as "background this session". Nothing records which key it was.

To get the session back, use any one of these:

- `claude --resume <session id>`
- `claude attach <id>`
- `claude agents`, then Enter on its row

Don't use `--fork-session`. It makes a second hub session with the same history, which puts two writers in one repo.

The failed `--continue` left a stale socket in `/run/user/1000/cc-socks/` with no process behind it, and the restarted session registered as "super-simple-software-factory (2)". The engineer removed the socket. Replies from project sessions still arrived.

If it happens again, turn off `leftArrowOpensAgents` in `/config`. On 2026-11-03 the engineer left it on for now. Claude Code stores the setting in `~/.claude.json`, so change it through `/config`, not by hand.
