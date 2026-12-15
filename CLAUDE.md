# SSSF hub

This repo is the source of the `sssf` skill (`.claude/skills/sssf/`). `sssf-update` copies only that folder into the repos where SSSF is installed. Everything else here, this file and `.claude/agents/` included, stays in the hub.

## Guard changes

Guard code is what limits an agent: `rules.py`, `sssf_refuse.py`, `sssf_rules.ts`, `secret_files.py`, `permissions.py`, `agent_cc.py`, `agent_pi.py`, `gates.py`, `sandbox_openshell.py`, `agentsh_guard.py`, `agy_guard.py`, `agy_hook.py`, `agent_agy.py`, `_source_only.py`, `repo_settings.py`, `guard_run.py`, `guard_env.py` and `guard_types.py` under `.claude/skills/sssf/templates/adws/adw_modules/`, and the agent prompts' lines on what an agent may do.

Make a guard change through the guard-change chain, `adws/adw_guard_change.py`, on a branch cut from `main`. `docs/sssf.md` says how to run it. The chain judges each finding against the spec's baseline and bar, and stops at three rounds or at a fix that adds a mechanism. A run that passes leaves its commits on the branch, and merging is the engineer's call. A run that stops goes to the engineer with `guard_report.md`. Say what the report found in the merge commit or the report to the engineer.

Before every guard merge, run the `bypass-reviewer` subagent on the branch, with the base and head refs. It's a fresh agent that hasn't read the spec's reasoning, so it finds gaps the chain's review, which judges against the spec's baseline and bar, can miss. Bring its findings to the engineer with the merge recommendation. A bypass it finds stops the merge, as one from the chain would. This step stays whatever the record of clean runs: the engineer decided so on 2026-11-15.

Why it stays. The engineer dropped the step on 2026-11-03 after three clean runs (f11ed7c0, d6fb947e, d071d025). On 2026-11-12 the subagent found five old holes rated High that run 37d69462's review missed, and on 2026-11-14 it found five bypasses in run d139b45a, which the chain had passed, so that run was set aside unmerged. Three later runs came back clean (294a3fcf, 0a803e52, 7bad1e2b), and the engineer kept the step anyway.

The review exists because a guard change once passed every test and still let `cat <<EOF | bash` past every agent rule. Two project sessions caught it after the update was sent.

What a finding stops. The local guards, agentsh and the hooks, will always have holes, and some are acceptable. A bypass, a High harm, or a harm that undoes what the change was for gets a follow-up run before the merge. Any other harm, and every old hole, becomes a row in `docs/open.md`, and the change merges with the rows named in the merge commit. The engineer decided so on 2026-12-13, with the goal of getting the Google roster running soon. The bypass-reviewer still runs before every merge; this changes only which of its findings hold a merge back.

The Google roster is paused (the engineer, 2026-12-14) until SSSF runs on the engineer's Mac: [hub-on-mac.md](docs/designs/hub-on-mac.md) is the plan, and [agy-driver.md](docs/designs/agy-driver.md) says where agy stopped. Start no agy work until the engineer resumes it.

The text guard's patches are frozen since 2026-11-08, because agentsh is replacing it under `sandbox: none` ([the design](docs/designs/agentsh-local-sandbox.md)). A new spelling that gets past the text checks becomes a case in `docs/designs/agentsh/corpus.sh`, not another regex.

## At every merge to main

Add a row to `docs/fork.md`'s log for the merge, and check that the README's "This fork changed or added" list still holds. Builders keep each change's own docs current, but these two summary pages are kept only by this step. Without it they went a month stale (2026-11-07 to 2026-12-14).

## Moving between machines

The hub, the agentsh fork and `sssf-private` move between the PC and the Mac's Lima VM in git bundles, with `./sssf-bundle.sh`. [moving-machines.md](docs/moving-machines.md) is the engineer's guide, and the engineer types its two prompts here.

- **Leaving.** Commit the engineer's finished work, save the local files into `sssf-private` as the guide's first leaving step says, run `./sssf-bundle.sh make`, and report each repo's `made` and `commit` lines and the files to copy. This needs no yes: `make` writes only in the bundle folder.
- **Arriving.** Run `./sssf-bundle.sh receive`. Before asking to merge, read the diff of every incoming commit in each repo. Then do a trial merge in a `--no-hardlinks` clone under `scratch/`, and run `tools/tests` and `adws/tests` there. Report each repo's commits, what they change and their effect on this machine, any `STOP` or conflict, and the test results. Then ask. Merge only after the engineer's yes, with the command `receive` prints, so each merge commit names its bundle. Then run the guide's tests, check `fork.md`, and delete the trial clone.

The engineer's cmux session follows the same routine for its repo; its session described it on 2026-12-14. On the Mac, this session runs in the VM from a cmux-tui pane, and the other sessions run on macOS.

## Where runs go

The engineer's repos run agents in an OpenShell microVM by default ([decision 15](docs/designs/openshell-sandbox.md#decided-by-the-engineer), 2026-11-18), and most also refuse host agent runs (`host_agents: false`). The hub is the exception: its `repo.yaml` keeps `sandbox: none` with `local_guard: agentsh` (agentsh rollout step 3), and `repo_settings` refuses `local_guard: agentsh` with any other sandbox. Leave the hub's `sandbox` as it is.

- **Hub SDLC runs pass `--sandbox openshell`.**
- **The guard-change chain has no `--sandbox` flag yet,** so guard runs go on the host under agentsh ([open.md](docs/open.md)).
- **A design that runs agents only on the host can't run in the engineer's projects.** agy's first version is one ([agy-driver.md](docs/designs/agy-driver.md), decision 2), so agy in a project needs agy in OpenShell first. Check a plan, and any first run you propose, against each repo's `repo.yaml`.

## Public and private repos

This repo is public. Some of the repos SSSF is installed in are private or unlisted, and nothing about them belongs here. Keep the two apart:

- Name a private repo nowhere this repo tracks or sends: files, commit messages, test fixtures, and output pasted into either. Call it "a project", and describe a fix it turned up without its name, its packages or its commands. Its records go in the private repo `CLAUDE.local.md` names.
- Treat command output as public before it's pasted. `adws/check_projects.py`, the trace and logs name every repo they touch; use `check_projects.py --listed` when the output goes anywhere public.
- `.git/sssf-private-names` lists the private names, and the pre-push hook refuses a push that adds one. That's the backstop, not the plan: a name caught there was already written down.

## Agent skills

### Issue tracker

Local markdown: each feature's spec and tickets live in `.scratch/<feature>/`, and `docs/open.md` stays the one backlog. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default roles, each label string equal to its name. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.
