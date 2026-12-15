# Config reference

The full spec of the roster, `sssf.config.yaml`: every field, how defaults merge, and how the model, thinking level, tools and extensions map onto the coding agent. It also covers the repo's own settings in `repo.yaml`, and the guards they control.

The roster lives at `adws/adw_sssf_config/sssf.config.yaml`. That's the default path every ADW (AI developer workflow, an `adw_*.py` script) and the justfile resolve, and where `install.py` and `make_config.py` stamp it. To run against a different roster, pass `--config <path>` to any ADW, or set `SSSF_CONFIG` for the justfile.

## Shape

```yaml
defaults:
  coding_agent: pi
  model: google/gemini-3.6-flash        # ALWAYS provider/model-id
  thinking: medium
  harness_engineering: []
  tools: [read, bash, edit, write, grep, find, ls]
  data_dir: adws/adw_data

observability:
  db: adws/adw_data/sssf.db
  poll_ms: 500

agents:
  - name: planner
    coding_agent: pi
    model: google/gemini-3.6-flash        # ALWAYS provider/model-id
    thinking: high
    color: "#a78bfa"
    purpose: Turn a request into a plan the builder can implement without asking questions.
    prompt_engineering:
      system: adws/adw_data/prompt_engineering/planner/system.md
      user: adws/adw_data/prompt_engineering/planner/user.md
    harness_engineering:
      - json-enforcer
    tools:
      - read
      - bash
```

## Fields

### `defaults`

| Field | Type | Meaning |
|---|---|---|
| `coding_agent` | `pi` \| `claude_code` \| `agy` | Which coding agent runs the agent: pi through `agent_pi.py`, Claude Code through `agent_cc.py`, or Google's Antigravity CLI through `agent_agy.py`. See [Claude Code](#claude-code-coding_agent-claude_code) for how the other fields map onto `claude`, and [Antigravity](#antigravity-coding_agent-agy) for `agy`. |
| `model` | string | Model id. For pi, any id registered in `~/.pi/agent/models.json`. Default `google/gemini-3.6-flash`. |
| `thinking` | string | Reasoning effort, see [Thinking levels](#thinking-levels). SSSF does not check the value. Pi gets it as written, and Claude Code maps a value it doesn't know to `medium`. Default `medium`. |
| `color` | hex string | Lane color for every agent that does not set its own. Default empty, and the dashboard then uses its own palette. |
| `harness_engineering` | list[string] | Paths of pi extensions. Rejected on a `claude_code` agent. SSSF sets `OBS_NAME` to the agent's name for each pi call, so an observability extension that reads it labels the session `builder` or `reviewer`. It also puts each run in its own pool, `OBS_POOL=sssf-<adw_id>`, unless you set `OBS_POOL` yourself, and adds the tags `sssf` and `adw-<adw_id>` to any `OBS_TAG` you set. Under `--sandbox vercel|e2b|openshell`, see [pi extensions in a VM](#pi-extensions-in-a-vm). |
| `tools` | list[string] | Roster-wide tool allowlist. Every agent that omits its own `tools` inherits this. Unset means every tool is usable. |
| `protected_files` | list[string] | Paths no agent may modify unless it names them in its own `writes`: the same entry, or a path inside a protected directory. A broad glob such as `**/*.md` does not count. Default in code: `adws/adw_modules/`, `adws/adw_sssf_config/` and `adws/adw_*.py`, so an agent can't edit the machinery that decides whether its work passed, and `specs/`, which is on record once `commit_plan` lands. The starter `sssf.config.yaml` lists those four and adds what Matt Pocock's skills write with the engineer: `.scratch/` for specs and tickets, `GLOSSARY.md`, `GLOSSARY-MAP.md` and `docs/adr/`. A roster that sets the key replaces the code default, so list all of them. |
| `writes` | list[string] | The roster-wide default for each agent's `writes`. `load_config` copies it into every agent that doesn't set its own. Unset means each agent without `writes` is unrestricted, except for `protected_files`. |
| `data_dir` | path | Runtime home. Sessions land at `{data_dir}/sessions/{adw_id}/{agent_name}/`. Default `adws/adw_data`. |
| `rate_limit_stop` | fraction or `null` | Claude Code agents only. Before an agent starts, SSSF reads the account's last reported usage and stops the run if the 5-hour or 7-day window is at or over this fraction, with the time the window resets. A subscription without a 5-hour window, such as a verified Ultra account, is checked on its 7-day window alone. It also stops a run when the account has moved onto usage credits, which bill at API rates once a Pro, Max or Ultra subscription's limit is used up. It checks for credits before an agent starts, if the last report says so, and during a call, where it kills the agent the moment Claude Code reports the switch. Default `0.8`. `null` turns off both checks, and lets runs spend credits. Each `claude` send records the report in `rate_limits.json` beside the project registry, so every repo sees the same account, and `just obs-all` shows it. Interactive sessions add readings too once the engineer sets SSSF's statusline, `scripts/statusline.py` in the skill. Claude Code hands it the same windows after every reply, and it merges them into `rate_limits.json`. Without it, the sample is as fresh as the last SSSF send. |
| `max_run_cost` | dollars or `null` | Before every send, retries and corrections included, SSSF compares what the run has spent with this cap and stops the run at or over it. Spend comes from the coding agent's own cost reports, at list prices, so on a subscription it's an estimate of usage, not a bill. An `agy` call reports no dollars, so it costs $0 here and `max_run_cost` doesn't count it. A run can go over by one call. The stop is recorded as `budget_stop`, and the message says how to look at, keep, or drop any uncommitted work. Default `5.0`. `null` turns it off. |
| `max_call_cost` | dollars or `null` | The roster-wide default for each agent's `max_call_cost`. Default `null`. |

### `observability`

| Field | Type | Meaning |
|---|---|---|
| `db` | path | The trace, a SQLite database. `tracer.py` writes it directly, and the dashboard polls it. Default `adws/adw_data/sssf.db`. |
| `poll_ms` | int | Has no effect. Nothing reads it, and the dashboard polls every 500 ms. The field stays so older rosters still load. Default `500`. |

### `agents[]`

| Field | Required | Meaning |
|---|---|---|
| `name` | yes | The identifier ADW scripts use. ADWs name agents, never models. |
| `purpose` | yes | One sentence that says what the agent is for. It should match the Purpose in its `system.md`. |
| `prompt_engineering.system` | yes | Path to the system prompt, which says who the agent is, its one purpose and its output contract. |
| `prompt_engineering.user` | yes | Path to the default user prompt, the task template with `{{prompt}}`, `{{previous_envelope}}`, `{{context_handoff_dir}}`. Also available: `{{host_verify}}` and `{{verify_next}}`, written by a chain's code (see `handoff.md`). Rendering is one pass: a value is never read for placeholders. |
| `color` | no | Hex color, such as `"#a78bfa"`, for this agent's lane in the dashboard. It goes from the roster to `agent_sessions.color` to `/api/projects/:project/sessions/:adw_id`. The `agent_start` event carries it too, so a lane has its color while the agent is still running. Unset means the dashboard's fallback palette. |
| `coding_agent`, `model`, `thinking`, `color`, `harness_engineering` | no | Override the corresponding `defaults` key. |
| `tools` | no | Allowlist. Omitting the key makes every tool usable. The list grants capabilities and sets no boundary. `writes` sets the boundary. |
| `writes` | no | What this agent may modify in the repo, enforced after every call. Omitted means unrestricted, but still barred from `protected_files` and SSSF's factory files. `[]` means no repo writes at all. A list means only those paths: a trailing `/` is a directory prefix, `*` matches within one path segment, `**` crosses segments, and anything else is an exact path. Naming a `protected_files` path here is what unlocks it. The session runtime (`data_dir/sessions/`, `agent-cache/`) is always writable, so `writes: []` makes the agent read-only in the repo but still lets it write its own report. |
| `max_call_cost` | no | Claude Code only (an `agy` agent that sets it fails validation). The most one call may spend, in estimated dollars, passed to `claude -p --max-budget-usd`. Claude Code counts it per call, even on a resumed session, and checks it after each API request. A call that hits it stops the run with no retry, recorded as `call_budget_stop`, and its spend still counts toward `max_run_cost`. A call that keeps hitting it is doing too much, so split the task. |

The roster has no output types. The roster says who an agent is, and the ADW's call site says how it's used. One agent serves many calls, each with the same system prompt and its own user prompt and output type.

## Defaults merging

`agents.py` merges each entry over `defaults`, key by key. An entry states only what differs, and anything unset is inherited. `agents.validate(cfg, REQUIRED_AGENTS)` then confirms that every agent name an ADW declares exists, resolves to a usable coding agent and model, and has both prompt files on disk. Any miss fails the run at once, so no agent ever starts against a half-valid roster.

## Thinking levels

Pi's reasoning-effort levels, lowest to highest:

```
off | minimal | low | medium | high | xhigh | max
```

SSSF passes the level to pi's reasoning-effort control. Pi honors it when the model is registered with `reasoning: true` in `~/.pi/agent/models.json`. On a model without reasoning, the setting has no effect and raises no error. As a rough guide, use `high` or `xhigh` for planners and reviewers, `medium` for builders, and `low` for agents that only read and report. On Claude Code the field maps to `--effort`, as [Claude Code](#claude-code-coding_agent-claude_code) describes. An `agy` agent takes `low`, `medium`, `high`, `xhigh` or `max` (`off` and `minimal` fail validation), and the driver sets the session's `thought_level` option to that value, failing the call with the list the session offers when it isn't there.

## Model resolution

An `agy` agent's `model` is a value of its session's `model` option, written bare (`gemini-4-neon`), not `provider/model-id`; `agents.validate()` doesn't resolve it, and the call fails with the offered values when the session doesn't offer it.

Always write `model` as `provider/model-id`. `agents.py` hands the string to `agent_pi.py`, which resolves it against pi's merged catalog, the models in `~/.pi/agent/models.json` plus pi's built-in providers. The same model is usually carried by more than one provider. For example, `gemini-3.6-flash` is under `google`, and also under `openrouter` as `google/gemini-3.6-flash`. A bare id that matches several raises an error at resolution:

```
agent 'scout': model pattern 'gemini-3.6-flash' is ambiguous:
  [('google', 'gemini-3.6-flash'), ('openrouter', 'google/gemini-3.6-flash'), ...]
```

That's `agents.validate()` doing its job. It fails before anything starts, rather than quietly billing the wrong provider. But every agent in the roster that inherits that default can't run until the id names its provider. Naming the provider is the whole fix, for example `google/gemini-3.6-flash`, `openai/gpt-5.6-terra` or `fireworks/accounts/fireworks/models/kimi-k3`. The resolver matches the first segment against the provider list first, so the rest of the string can contain slashes.

Other things to know:

- **A subscription sign-in.** Pi can sign into some providers with a subscription instead of a key: `openai` with a ChatGPT sign-in, `anthropic` with a Claude sign-in. `pi auth check --provider openai --json` reports `"authType": "oauth"` when it has. Pi prefers that sign-in over a key in the environment, but falls back to the key when the sign-in lapses, and then bills the API. If you set `SSSF_PI_AUTH=subscription` in `.env`, `agent_pi` keeps `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` from pi agents, so a lapsed sign-in fails the call instead. Keys for other providers still reach pi. Pi agents get provider keys from `.env` only through SSSF's list of pi's provider keys (`PI_PROVIDER_KEYS`), plus `agent_env`. The cost pi reports is list price, not a charge, the same as on Claude Code. Under `local_guard: agentsh` the sign-in reaches a pi agent as a host-issued token, for `openai` and `anthropic`.
- A model must be in the catalog before any agent can name it. An unknown id fails at resolution, before the agent starts. `pi --list-models` prints the catalog the resolver reads. In the operator container, it reads the catalog with the broker's token.
- **Ambiguity can appear without a roster edit.** Registering a new provider that carries a model you already use makes a bare id that worked before ambiguous. If a roster stops validating and nobody edited it, that's why.
- Provider keys come from the environment, not the roster. Each provider takes its own key, for example `GEMINI_API_KEY` for `google/...` and `OPENROUTER_API_KEY` for `openrouter/...`.
- SSSF records the resolved model per session in `agent_map.json`, and copies it into the `agent_sessions` table. **Changing an agent's model invalidates its session.** A joined run starts that agent fresh instead of resuming a context window built by a different model.

## Tools

On an `agy` agent `tools` maps onto agy's tools: `read`→`read_file`, `bash`→`run_command`, `edit`→`edit_file`, `write`→`write_file`, and `grep`, `find` and `ls` to none, so an `agy` agent searches through `run_command`. Any other name fails validation. See [Antigravity](#antigravity-coding_agent-agy).

`tools` maps to `pi --tools`. Pi has seven built-in tools:

| Tool | Purpose | Pi's own default |
|---|---|---|
| `read` | read file contents | on |
| `bash` | run bash commands | on |
| `edit` | find/replace edits | on |
| `write` | create/overwrite files | on |
| `grep` | search file contents | off |
| `find` | find files by glob | off |
| `ls` | list directory contents | off |

`grep`, `find` and `ls` are off in bare pi, so an agent that doesn't name them shells out through `bash` for the same work. The starter roster sets `defaults.tools` to all seven, and each agent narrows the list from there.

An agent's own `tools` list wins. An agent that omits the key inherits `defaults.tools`. If neither is set, `tools` stays `None` and every tool is usable. An empty list isn't "all tools". It makes an agent with no tools, and that agent stalls.

## Write permissions, `writes` and `protected_files`

The host checks every commit against the agents' `writes` before it counts. A VM
run's commits come back as a bundle, and the host's own git unpacks it and judges
each commit (merges, a second root, a head that doesn't descend from the last sync
and more than 256 commits are refused). In local mode the chain's own commit is
judged right after `commit_all`. A path passes when an agent that ran since the
last full commit may write it, or it is under the run's session folder, or the chain
wrote it itself and the commit holds exactly the blob the chain hashed there (the ticket file `mark_done` changes; under `sandbox: none` a rewrite of the ticket before `mark_done` reads it still lands), or, locally, it holds exactly
the mode and blob that was already in the tree when the run began (the engineer's
uncommitted edits, a resumed run's earlier work). A path with a `.git` component
never passes. A refused VM bundle lands nothing: the host branch stays where it was
and the bundle is kept as `sandbox-refused.bundle` in the run's folder. A refused
local commit is undone, with the work tree kept. Either way the run stops with a
`PermissionBreach` naming each commit and path.

A plan commit (`commit_all` with `only`) is limited to the `only` entries, and a path
in it must be one an agent that ran may write. The host can't name the planner, so
`only` stands in for "only the planner": with the shipped rosters that is the planner.
An `only` commit that passes ends the grant of the agents that ran before it, for
the paths inside its `only` entries; what they may write elsewhere stays until the
next full commit passes, which clears `run.ran` and `run.taken`. So a builder change
to `specs/old.md` after the plan commit is refused. An agent that runs again before
that full commit does not get the ended part back, so a chain that has the planner
revise a spec after the plan commit is refused. The grant outside `only` stays
whatever the agent, so an agent with no `writes` list that ran before the plan commit
can still put any unprotected path in the next full commit. In a VM run, a commit that
exits 0 and leaves the VM's branch where it was stops the run (`sandbox_commit_not_landed`),
for a plan commit and a full one.

A protected path is matched in any case and in the spellings a case-insensitive disk
takes for it (Unicode case and normalization, ignorable code points, trailing dots and
spaces, `:stream`, `\`), and a name shaped like an 8.3 short name (`CLAUDE~1`,
`notes~1.txt`) counts as any protected name in its place. `writes` entries are matched
exactly, so `writes: [justfile]` does not unlock `Justfile`. A path with a component over
255 code points, measured between `/`, `\` and `:`, is refused for every agent whatever its
`writes`. Linux's ext4 and xfs, APFS and NTFS take no name that long; OpenZFS with its
`longname` feature on may, and no agent can write such a file there. A repo whose recipe
file is spelled `Justfile` cannot unlock it. A file named like an 8.3 alias is
protected wherever a protected entry has a component in that position. A glob entry's
8.3 name, and a filesystem that folds further than Unicode's canonical caseless match,
are not covered. `.justfile`, which `just` also reads, is not protected.

The local read turns off replace refs, grafts, hooks, external diff and textconv and
reads commits raw. It cannot stop an object the agent wrote into the object store
that serves other content under an id, a planted hook the chain's own `git commit`
runs before the check, or an agent that kills the chain before the check. A VM run
has none of these limits, but it can't stop a change inside the agents' `writes`.
The host's fast-forward merge runs your own `post-merge` hook and checkout filters
on content that passed. The note after a VM run names the paths in the saved patch
that no agent may write, so read the patch before you apply it. A pre-commit hook of your own that stages a protected file is refused too: the check judges the commit, not who staged the path.

`tools` cannot express a safety boundary, because two of the tools are general
purpose. `bash` runs anything, including `git checkout`, which discards an
engineer's uncommitted work. `write` reaches any path, not only the one report
file an agent was granted it for. So "this agent changes nothing" is a claim a
tool list can state but never keep.

`adw_modules/permissions.py` keeps that claim the way SSSF keeps every other
one, after the fact and against the repo. Before an agent's first prompt, it
fingerprints the working tree's change-set. After the agent's last send, JSON
retries and gate corrections included, it fingerprints the change-set again. It
attributes any path that appeared, vanished or changed to that agent.

It compares change-sets instead of watching writes on purpose. A path that was
modified before the agent ran and is clean afterwards has been reverted, and a
reversion is a modification. That's what catches `git checkout`.

A breach isn't a failed gate. Gates are for work an agent can be asked to redo.
A write has already happened, so prompting again fixes nothing. Instead, SSSF
does three things:

1. It rolls back every unauthorized change the agent introduced. It restores
   tracked files from `HEAD` with `git checkout HEAD --` and deletes untracked ones.
   Paths are taken literally, never as globs.
2. It leaves alone a path that was already dirty before the agent ran. The
   engineer had uncommitted work there, and discarding it to tidy up would be
   the same harm this module exists to prevent.
3. It fails the phase and names every path with what happened to it.

SSSF runs no agent in a repo with no commit, because there is no `HEAD` to
snapshot the tree against. Make a first commit before the run;
`git commit --allow-empty -m init` will do. The same goes for a repo that has
commits but whose `HEAD` is on an unborn branch (`git checkout --orphan`, a `HEAD` on a branch that doesn't
exist yet, or a `git worktree add --orphan` worktree): the
refusal reads the same, and the way out is a first commit on that branch or a
switch to a branch with history. If the agent deletes its branch ref, checks
out an orphan or another branch, detaches `HEAD` or rewinds it during a call,
the run stops with nothing undone or rolled back, and the agent's writes stay
in the tree; check `git status` by hand.

The rollback runs when an agent call fails too, by any route, an interrupt
included. It undoes the agent's commits and rolls back the same unauthorized
changes. Changes inside `writes` stay, and the original stop stays the run's
error. A `failed_call_rollback` trace event names each path and commit, and the
console says when the tree may still hold the agent's writes. It says SSSF
rolled back the writes only when every path was put back and every commit
undone, and otherwise names what it couldn't put back. A chain process
killed outright runs no Python, so check `git status` after a run that died
without a stop message.

The git directory is outside every agent's `writes`, and outside the
change-set too, since `git status` never shows it. So it gets its own check.
Before each agent, SSSF saves `hooks/`, `info/`, `config`, `config.worktree`,
`commondir` and `sssf-private-names` in the repo's git directory, and in a worktree run the shared
one's too. It also saves every git config file git loads in the repo, any file
an `include` names, the directory `core.hooksPath` points at, and
`~/.gitconfig`, `~/.config/git/config` and the global ignore files even
before they exist. It never
saves the credential store. The copy is held in the SSSF process, not on disk,
so the agent can't edit it.

After the agent, and before any gate runs git, a change to any of them is put
back and stops the run with a breach naming the paths. A hook would run on the
ADW's own commit, a `core.fsmonitor` or `filter` line runs on ordinary git
commands, `git config --global core.hooksPath` points every commit at the
agent's hooks, and a line in `info/exclude` would hide a new file from the
change-set. Emptying or deleting `sssf-private-names` would turn off the
pre-push hook's private-names check for your next push, and one the agent
creates is a change too. A breach here that was put back doesn't skip the other
checks. An agent's own commit is still undone and its other writes still rolled
back, and the breach names both. An agent that fails is put back the same way.

SSSF's own git for the snapshot, the commit undo and the rollback runs no hook,
fsmonitor, filter program, diff program or pager, in the repo or in a
submodule. It ignores grafts and replace refs, fetches nothing, and never
recurses into a submodule: it starts no git process inside one, so a submodule's
own config never runs. That includes your own hooks: a `post-index-change`
hook no longer runs on SSSF's reads.

A config folder the agent moved and linked back, with the same bytes through
every config path, is named as not put back, but SSSF still undoes the commit and
rolls the writes back, since git reads the same config. One whose bytes changed,
or that now sits in the work tree, counts as below.

The limit left is a file git reads as config (`.git/config`, an included file,
`~/.gitconfig`) that can't be put back. Then SSSF runs no git command at all,
on a call that succeeded or failed, because git would run what the agent left
there. It undoes no commit and rolls nothing back, stops the run, and says the
tree may still hold the agent's writes. Check `git status` and `git log` by
hand. Anything else left changed (`hooks/`, `info/`) is rolled back around, and
the run stops naming it. A changed ignore or attributes file that couldn't be
put back (`info/exclude`, `info/attributes`, `info/sparse-checkout`, your
`core.excludesFile` or `core.attributesFile` file) starts no program, but git
still reads it during the rollback: a new file it hides can stay, and a
rolled-back file can come back with other line endings. When the stop names one
of those paths, fix it, then check `git status` by hand. "Put back" means the
paths the check watches, so the limits this part lists, a submodule's git
directory and the rest, apply here too: SSSF's git still reads those files.
Programs they name are off; other keys take effect.

The rollback has limits on both paths, which live in `permissions.py`:

- Your own edits made while the call runs aren't told apart from the agent's.
- A file the engineer had gitignored is deleted if the agent un-ignores it.
- Undoing an agent's commit resets the index, so a partly staged file loses its
  staged version.
- When SSSF's own git fails (a corrupted `.git/index`, a command that can't
  start), it is never read as "no change". Before the agent the call doesn't
  start; after it the run stops naming the command and git's error, and says the
  tree may still hold the agent's writes, which SSSF couldn't check or roll back.
  Fix what git reports, then check `git status`. A git object the agent deleted
  is one such failure, and SSSF's snapshot reads no object beyond the ones
  `git diff HEAD` reads.
- An agent can rewrite a submodule's `.git` file to point at another git
  directory. SSSF's check skips every `.git` entry, so it doesn't see that, and
  git run in the submodule afterwards reads a config the agent chose. Check
  `cat <path>/.git` against `.git/modules/<name>` before you run git there.
  SSSF's own diff of the superproject follows that file to read the submodule's
  commit; it runs no program from the git directory it finds.
- A file under a nested `.git` inside a submodule, such as
  `vendor/lib/x/.git/hooks/post-checkout`, isn't seen.
- A staged change inside a submodule isn't seen. An agent can write a file
  there, stage it with `git -C <path> add` and put the file back;
  `git -C <path> rm --cached` and a staged `chmod +x` pass the same way. The call
  isn't stopped, and your next commit in the submodule takes what the agent
  staged. To check, first see that `<path>/.git` still points at
  `.git/modules/<name>` (`cat <path>/.git`), then run
  `git -C <path> diff --cached`.
- SSSF finds `git`, `python3`, `sh`, `env` and `tar` on `PATH`. An agent that
  puts its own `git` or `python3` in a folder first on `PATH`, such as a venv's
  `bin`, has SSSF run it.

SSSF also records
where every directory on the way to one of these paths resolves, walking the
path as git and the kernel do, `..` included. So it notices a symlink on the
way that now points somewhere else, such as a symlinked `~/.config`, `HOME`
or `.git`, or `lnk` in an include path `~/lnk/../x.inc`. It also notices a
real directory on the way that the agent swapped for a symlink, and a
directory a link points at that was swapped in turn. SSSF writes nothing
through a symlink that changed, or through a directory swapped for one. It
reports the change and stops the run, but never writes it back, since writing
there could land in a folder the agent chose. The breach says "NOT all put back"
and names the path, so check it by hand before your next git command in the
repo.

SSSF also notices a directory on the way that the agent removed, replaced
with a file, or made impossible to enter. Git would silently skip an include
through it, such as `~/d` in `~/d/../x.inc`. The run stops with "NOT all put
back" and names the directory. A watched file under it is still put back, and
if that remakes the directory, the breach says "put back as they were". No agent has a reason to write there, since SSSF does the
committing.

SSSF reads the watched paths through their symlinks too, so a write through
a linked `~/.gitconfig` shows, and it reads at most 16 MB. If they come to
more, it can't check them, so the run stops before the first agent with a
breach saying they're too large to check. That happens when a link among
them, such as `.git/hooks`, `.git/sssf-private-names` or a linked git config
file, points at a large file or tree. Point it at something smaller, or
replace it with the file it stands for. If they pass 16 MB during an agent
call, that's a change, and the run stops with "NOT all put back".

SSSF can't check an include path, or another git path it watches, that has
`..` in it and a directory on the way that doesn't exist yet, can't be
entered, or whose real path can't be read. For example, SSSF can't read the real path
of a path longer than the system limit under a directory you can't read. Once that directory is made or opened up, git resolves
`..` through the real directories, maybe through a symlink, and reads a
different file from the one SSSF watches. So the run stops before the next
agent with a breach naming the key, the config file and the path. That
includes a relative include such as `../team/x.inc` in `.git/config` while
`team/` doesn't exist. Write the path without `..`, or create the missing
directory first. A path with `..` whose directories all exist, and a path
with no `..` at all, are watched as before. If the agent makes a missing
directory in a path without `..` a symlink, the run stops with "NOT all put
back". A path without `..` under a directory whose real path can't be read is
watched as written. If the agent changes it, the run stops with "NOT all put
back" and SSSF doesn't write it back, since it can't check where the links on
the way lead.

**Refs other than HEAD.** An agent with HEAD on its run branch can still
write a commit on another ref with `git commit-tree` and `git update-ref
refs/heads/main`, a tag, another run's `sssf/*` branch or `refs/replace/*`,
and leave its own branch and tree clean. So SSSF records every ref
(`git for-each-ref`) before each agent call and lists them again after it,
once the git-directory restore, the commit undo and the tree rollback are done.
A run stops when a ref other than the run's own branch gained a commit that
changes a path the agent is barred from (a fixed factory path or one in
`protected_files`, unless the agent's own `writes` names it), when any
`refs/replace/` ref is created, moved or deleted, or when SSSF can't compare
the refs. The breach names the ref, its old and new sha, each commit and its
paths, and holds for `writes: []` agents too. A spec file isn't judged on
other refs: a regular `.md` file (mode 100644) directly in `specs/`, not
starting with `.` and not `CLAUDE.md`, `CLAUDE.local.md` or `AGENTS.md` in any
case. Every chain's plan phase commits its spec there on its own `sssf/*`
branch, so judging it would stop every other live run, and a spec runs
nothing. Anything else under `specs/` is judged: a subfolder, a link, an
executable file, a dotfile, a non-Markdown file, and an instruction file, which
a harness loads as instructions when an agent reads the folder. A `specs` entry
in place of the folder is judged as the folder. `.scratch/` is judged, since
`adw_tickets` hands a ticket under it straight to the builder.
A new commit is read as `git diff-tree -m --root` reads it: against every
parent, a root by its whole tree. The one exception is a commit of at most
three parents with a stash's untracked-files commit among them: a parent that
is not the first, is itself new and is a real root. It is judged against its
other parents, and the untracked-files commit by its own tree. A root is told
from its raw commit object (no `parent` line), not from `git rev-list`, which
honours `.git/shallow` and shows a commit listed there without its parents.
Git grafts are turned off for the check's reads. It doesn't stop for commits on the run's own branch (undone as above),
for commits that change only paths the agent may write, or for deleted refs,
rewinds, fast-forwards and new refs at commits that already existed.
SSSF only reads: it moves, deletes and fetches nothing, and runs no hook,
filter or external diff. The breach says how to move a branch back by hand.

The check has costs. It can't tell the agent's commit from yours, or from
another run's:

- **Concurrent runs stop each other on protected paths the chain commits.** In
  the hub that is any commit under `adws/`, `.claude/`, `docs/adr/`,
  `GLOSSARY.md`, `CLAUDE.md` or `docs/projects.md` on any ref, and a ticket
  run's commits under `.scratch/`. Plan commits under `specs/` don't count. The
  stopped run's breach names the other run's branch and commit; nothing needs
  undoing.
- **Protected edits, yours or the agent's.** A commit, merge, pull, fetch (it
  moves `refs/remotes/*`) or stash (`refs/stash`) that brings in a commit
  changing a protected path outside `specs/` during an agent call stops that
  run. A stash stops it only when it holds such a file, tracked or untracked.
  That includes the agent's own `git stash` then `git stash apply` over
  uncommitted protected work (the stash commit counts, though the tree ends
  unchanged; `stash pop` doesn't), and its own fetch of an upstream commit that
  changes a protected path. A true merge commit is judged against both
  parents, so it stops the run when either side changed a protected path since
  the fork, even if those commits were old. Run again.
- **Specs on any ref.** An agent can add, change or delete a spec file on
  another ref, `main` included, without a stop. A spec on `main` runs nothing,
  but a later run's planner may read it as it reads any spec. A spec that isn't
  a regular `.md` file directly in `specs/` still stops other runs: one in a
  subfolder, one with the executable bit, one named `X.MD`. In the hub that
  includes the engineer's own commit of a task brief under `specs/tasks/`
  during an agent call.
- **Octopus merges.** A commit with four parents or more that has a new root
  among them is judged against the root too, as before. An engineer's octopus
  merge of an unrelated new history during a call stops the run and names every
  file the root lacks.
- **A new root parent.** In a commit of at most three parents, a parent that
  is not the first, is a new commit and is a real root isn't diffed against.
  What this gives up is a path the merge
  carries unchanged from its first parent that the root lacks. That is the
  content of an existing commit when the first parent already existed: a merge
  of an existing commit with a new root, the same as re-parenting below.
- **No-fetch env.** Either of `GIT_ALLOW_PROTOCOL=` and `GIT_NO_LAZY_FETCH=1`
  alone stops a fetch, so the tests pin the pair, not each one.
- **Concurrent guard runs.** Their commits change guard code, so they stop a
  feature run whose agent is working.
- **Size.** One `for-each-ref` before and after each call, and more git only
  when a ref changed: one `rev-list`, and one `diff-tree` per new commit (or per
parent pair for a stash's commit). A call names at most 256 commits and two
parents each, whatever a commit holds. A repo
  with more refs than fit on one command line stops with "could not compare"
  when a ref moves.

Not covered: commits that change only unprotected paths on another ref, another
worktree's `HEAD` and per-worktree refs, pseudo-refs outside `refs/`, a ref
moved to a tree or blob, and a ref moved after the check or by an agent that
killed the chain first. A new commit is judged by its own diff against the
parent it names, so an agent can give `main` the protected content of any
existing commit (another run's unreviewed guard tip, or one that reverts a
guard fix) by committing that tree on top of `main`; likewise it can
fast-forward or rewind a ref to an existing commit. A `git symbolic-ref
refs/heads/main refs/heads/<run branch>` reports nothing at check time, and
afterwards every commit the chain makes on the run branch moves `main` too.
No ref report is made when the run stops for a switched
or rewound HEAD. A new commit listed in `.git/shallow` is read by its own tree only, so a tip
that only deletes protected paths, such as `main` moved to a commit holding
only `src/`, isn't stopped, and nothing restores `.git/shallow`. The check reads
with the commit-graph off, but checkout and merge read
`.git/objects/info/commit-graph`, so a forged graph may give them a different
tree for a new commit than the one the check judged; that is untested.

SSSF's own git never runs an fsmonitor, and its undo and rollback run no
hooks. Two gaps it shares with a run without this check: an ignore file the
agent changed through a link can hide one of its own new files from the
rollback, and an agent that stops git ignoring your `.env` or `node_modules`
makes them look like its own new files, which the rollback deletes. That
includes a file whose name isn't valid UTF-8, which used to crash the rollback
before it deleted anything.

The check has costs. An edit you make to your git config, or to
`.git/sssf-private-names`, while an agent runs is put back too, so edit them
between runs. A git config or ignore file outside the repo, meaning outside both its git
directory and its working tree, is shared with everything you run, so the
breach marks it as maybe not the agent's change. A file in the working
tree, such as one an `include.path` or `core.excludesFile` names there, is
the agent's to edit, so it gets no mark, however its path is written. In a
worktree run that's the run's own worktree. For a config
file it lists the keys added (`+`), removed (`-`) or given a new value
(`~`), at most 10 per file and 30 in all, and never a value. For an ignore
or attributes file it says how many lines were added and removed. If the
change is yours, make it again with the command you used, such as
`gh auth setup-git`. The run stopped either way. Key names are shown as written, apart from the userinfo of a
`://` URL, so a secret in any other part of a key name is shown. A tool that writes git config or hooks on install, such as husky's
`prepare` script on `npm install` or `pre-commit install`, stops a run if an
agent runs it. Run those in `worktree_setup`, which runs before the agents.

If git can't read the repo's git config at all, for example because an
include path runs into a symlink loop or a directory git can't enter, SSSF
can't ask git which files to watch. So the run stops before the next agent
with a breach that gives git's error. Fix the config file or path git names,
then run again. This applies whenever the repo root has a `.git`, and
whenever git fails for any reason other than "not a git repository", which
includes a broken `~/.gitconfig`. Before, SSSF treated such a repo as no
repo and ran the agent with no git-directory check. The breach quotes git's
error, and git quotes paths as written, so an include path the agent chose
can put text of its choosing there, even a false reason. Trust the stop, and
check the path git names by hand. The breach quotes at most 20 lines of
git's error, and cuts a line over 300 characters in the middle, keeping its
start and end. So a reason past line 20, in the middle of a long line, or
longer than about 148 characters can be lost. Run the git command again
yourself to see it.

If git can't name the hooks directory, for example because `core.hooksPath`
leads through symlinks to a real path longer than the system limit, SSSF can't
watch the hooks git will run. So the run stops before the next agent with a
breach that gives git's error. Point `core.hooksPath` at a shorter path, then
run again. Before, SSSF ran the agent without watching any hooks directory.

The check catches mistakes and casual attempts. An agent runs as your user, so
a determined one could still get past it, for example by killing the run
before the check runs, or by leaving a process behind that writes later. It
also doesn't watch a submodule's git directory, the index's
`--skip-worktree` flag, or the other name of a hard-linked `~/.gitconfig`.
It reads the config once before each agent, so a config that turns unreadable
partway through that read isn't caught.
It needs git 2.32 or later. To list a changed config's keys, it runs git with
`GIT_CONFIG_GLOBAL=/dev/null` so your `~/.gitconfig` isn't loaded. Older git
ignores that variable and loads it, `trace2` settings included, so an agent
that set `trace2.normalTarget` there could make that git write to a file of
its choosing.
It watches the config git loads on the current branch. A file an
`includeIf.onbranch:` for another branch names is watched, but an include or
a `core.hooksPath` set inside that file isn't. An agent can plant a hook
there, and it runs once someone switches to that branch.
If the agent moves one of your files onto a watched path that didn't exist
before the run, the put-back deletes it, as it deletes any new file there.
It also trusts `pwd -P`. A `pwd -P` that fails but still prints a path gives
SSSF the wrong directory. dash and bash don't do that.
A new file with a non-ASCII name, under git's default `core.quotePath`, is
named in the breach but not deleted.
`--sandbox` and `--container` isolate the run.

The run stops there, so the agent's permitted changes are never verified,
reviewed or committed. The breach message lists them as left uncommitted, for
the engineer to finish or discard.

The run ends with that message in full and exit code 1, not a Python
traceback. Gate failures, cost-cap and rate-limit stops, and a change set
that can't be taken end the same way. A change set can't be taken when there's
no git repo, no such `--base`, or nothing changed.
A traceback means SSSF crashed, which is a bug to report.

To keep a breach from happening at all, the planner and builder prompts get the
`protected_files` list as `{{protected_files}}`. The planner puts any change the
request needs on a protected path under a `## For the engineer` heading, out of
the builder's steps, and the builder leaves those steps alone. When you write a
task that needs a protected edit, such as a new check in `quality.py`, say in the
task that the engineer makes that edit. The agents then build everything around
it, and you add it by hand after the run.

```yaml
defaults:
  protected_files: [adws/adw_modules/, adws/adw_sssf_config/, "adws/adw_*.py", specs/]

agents:
  - name: builder      # no `writes` key -> unrestricted, minus protected_files
  - name: scout
    writes: []         # no repo writes; its findings still land in context_handoff/
  - name: planner
    writes: [specs/]   # names the protected specs/, so it may write there
  - name: documenter
    writes: [app_docs/, docs/, "**/*.md", "*.md"]   # any Markdown, except specs/
```

Only naming a protected path unlocks it. The planner's `specs/` names the
protected `specs/`, so the planner may write there. The documenter's `**/*.md`
matches every spec too, but a broad glob does not name a protected path, so the
documenter may not change one. That keeps a spec as `commit_plan` recorded it.
In one real run, the builder's repo-wide `ruff format .` rewrote the Python
examples inside a committed spec, and `git add -A` carried the change into the
code commit.

Only `data_dir/sessions/` and `data_dir/agent-cache/` are always writable, for every agent.
`context_handoff/` is how agents hand work to each other, and each agent's
prompts, `raw_output.jsonl` and `envelope.json` sit beside it. That grant comes
from `data_dir`, not from `.gitignore`. The runtime is normally ignored, so it
never appears in a snapshot. But an agent's ability to record its own work must
not depend on a gitignore line someone can delete. SSSF's own `worktrees/` and
the trace db are writable too, when the db is inside `data_dir`, so a rollback
never deletes them. `prompt_engineering/` and `harness_engineering/` are protected.
Data paths are normalised: `./adws/adw_data` and `adws//adw_data/` mean
`adws/adw_data`. The trace db is granted only as a file path inside `data_dir`,
never one ending in `/` or holding a glob.

**SSSF's fixed factory files.** On top of the roster's `protected_files`, SSSF
always protects: `<data_dir>/prompt_engineering/`, `<data_dir>/harness_engineering/`,
`.claude/`, `.pi/`, `.agents/`, `.mcp.json`, `justfile`, `sssf.just`, `local.just`,
`.githooks/` and `adws/`. A roster can't drop an entry. An
agent's own `writes` unlocks an entry by naming it: the same entry, or a path
inside a protected folder. A broad glob doesn't unlock it. A path inside two
fixed entries needs both named. A prompt under `data_dir` is inside
`<data_dir>/prompt_engineering/` and, when `data_dir` is inside `adws/`,
`.claude/` or `.agents/`, inside that folder too. `writes: ["**", adws/]`
doesn't unlock it. `writes: ["**", adws/adw_data/prompt_engineering/]` does,
since that entry is inside both. Fixed entries match at the repo root only:
`src/.agents/` isn't protected. A folder glob such as `.agents/**` names every
path in the folder, so it unlocks the whole folder, `.agents/hooks.json`
included, as `.claude/**` does for `.claude/`. A path that reaches a fixed
folder only in another spelling (another case, a name shaped like an 8.3 short
name, a trailing dot) can't be unlocked by any `writes`. So spell `data_dir` in
its folder's own case: with `data_dir: .AGENTS/sssf`, `Adws/adw_data` or
`.Claude/sssf`, no agent can edit the prompts or extensions under it, whatever
its `writes` names. And an agent whose `writes` names `adws/` can't write
`adws/adw_data/ab~1/x.py`, since that name can be the short name of a protected
folder there. Unlocking a fixed
folder doesn't unlock a roster entry inside it. Why: prompts are read at each
call and extensions are loaded by agents, so an agent that could edit them would
change what judges it. Claude Code settings hooks run on the host in the
engineer's next session. `agy` loads `.agents/hooks.json` at the start of each
session, and a hook there can approve a command without asking the client, so
the client's permission checks are off for that session. `local.just` is imported by the justfile, so its
`set shell` runs every recipe. No shipped ADW script has `adws/` on
`sys.path`. The launcher sets `PYTHONSAFEPATH=1` for an `adw_*.py`. The script's
header takes the folder off the front when the launcher wasn't used, removes the
variable so nothing a run starts inherits it, and runs `adw_modules/_source_only.py`.
That file loads the `adw_modules` package only from the folder's `.py` files,
compiled from source at each start. A `.pyc` in `__pycache__/`, a sourceless
`.pyc`, an extension module and a package folder there never load. A start writes
no `__pycache__/` in that folder, and an old one stays on disk, unread. It works
the same through `sssf_run.sh`, by the script's first line, by plain `uv run`, and
under `python -P`. So no file beside the script answers an import by name: not a
standard library name, a dependency's name, a name Python asks for only on another
system (`nt`, `_winapi`, `msvcrt`), a provider SDK's name, or a pydantic plugin
declared in a `.dist-info` folder there. What it doesn't do: the skill's own
scripts and tests import the package the standard way; a project's own script with
the older header still reads the cache; the header runs only when the script is
started, so a script
imported as a module uses whatever `adw_modules` its importer already has; a script
in `adws/` without the header, or one not named `adw_*.py`, still has its folder
first; the ADW's own interpreter and uv's cached environment belong to the user, so
a `.pth` file there still runs; a `PYTHONPATH` that names `adws/` puts it back.
Claude Code and pi load `.claude/`, `.pi/`
and `.mcp.json`, pi also loads skills from `.agents/skills/`, and `agy` loads `.agents/` (hooks, skills and rules). A repo whose own `justfile` holds product recipes
unlocks it by naming `justfile` in the builder's `writes`, beside `**`:
`writes: ["**", justfile]`. A `writes` list limits an agent to what it names, so
`writes: [justfile]` alone would leave the builder able to change only the
justfile. Otherwise a builder edit to it is refused.

A project file under a fixed path needs an unlock to edit: other skills under
`.claude/skills/`, `.claude/agents/` and `.claude/hooks/`, `.pi/`, `.agents/`,
`.mcp.json` and `local.just`. Name it in the builder's `writes`, beside `**` for a builder
that writes anywhere else, for example `writes: ["**", .claude/skills/myskill/]`.
A project that keeps its own skills in `.agents/` names them the same way,
`writes: ["**", .agents/skills/myskill/]`. That leaves `.agents/hooks.json` refused.

The check never sees gitignored files. Python's `__pycache__/` and the skill's
`node_modules/` are written during normal work, so a gitignored file in a fixed
path isn't checked. The shipped ADW scripts don't read `adw_modules/__pycache__/`.

How the check sees a change: a rename counts as a delete and an add; index flags
(`skip-worktree`, `assume-unchanged`) don't hide a change; a rewrite of an
already-dirty file counts. A refused change to a file that was clean is restored
from `HEAD`, while one that was already dirty is left as it is. The check
compares the index with `HEAD` as well as the work tree: staged content the work
tree doesn't show (a blob or mode only the index holds, a path taken out of the
index) counts as a change and is put back to `HEAD`'s. The index is compared
with `HEAD` entry by entry, through an index SSSF rebuilds from the entries, so
no index flag, stat data or cache-tree is trusted for it; the work-tree compare
trusts stat data as git does. The index compare needs `python3` where the work
tree is, as the submodule digest does. A file an agent stages under a folder
that was untracked before the call, such as your own nested repo, is unstaged
and left on disk, and the run stops naming it. An agent that stages its own
write isn't stopped. The plan commit commits the planner's `writes` paths and
leaves out what else is staged, and it holds both halves of a rename. A forged
cache-tree or an unsorted index is caught by the commit check (below).

Narrow `tools` by role, not by reflex. An agent that must produce a `context_handoff/` file needs `write`, or it falls back on a `bash` heredoc. Withhold `edit` and `write` only where the restriction is the guarantee. For example, a reviewer that can't edit can't quietly fix what it was asked to report.

### Repos that use git-lfs, git-crypt, another filter, or submodules

SSSF's rollback runs no filter program, because the filter named in your git
config could be one the agent rewrote. Two effects follow:

- A rolled-back file under a filter holds what git stores for it: the
  pointer (git-lfs) or the ciphertext (git-crypt), not its contents. A filtered
  file the agent touched without changing it, outside its `writes`, stops the run
  and is rewritten the same way.
- To recover, run `git lfs checkout <path>`, or delete the file and run
  `git checkout HEAD -- <path>`. For git-crypt, with the repo unlocked, delete
  the file and run `git checkout HEAD -- <path>`.

An agent's write to a filtered file is rolled back, with one case: in a repo
with a byte-rewriting filter, an agent's write to a filtered file the index sees
as changed is named in the stop and left as-is, not rolled back. SSSF can't tell
such a file from one holding your own uncommitted work without running the
filter. That happens when the file was touched since git last recorded it, or
the checkout was made moments ago, which covers most filtered files in a
`--worktree` run, protected files included. You see `left as-is` beside the
path. Run `git status` and `git diff` on the named paths, then
`git checkout HEAD -- <path>` to drop a write that isn't yours.

The stop can also name a filtered file as `REVERTED-BY-AGENT` when nothing was
lost. In a repo with a byte-rewriting filter, a file the index saw as changed
leaves the diff when the agent only refreshed the index, as `git status` does.
SSSF can't tell that from an agent that reverted your work or forged the index
without running the filter, so it stops. Run `git diff -- <path>` and
`git status`: if the file holds what you expect, nothing was lost, and you can
run again.

A staged file whose stored blob differs from its bytes is a decided exception.
Under a byte-rewriting filter, or a line-ending conversion that rewrites the
file, `git add` stores other bytes than the file holds, and SSSF hashes the file
with no filter and no conversion. So an agent's `git add` or `git add -A` over
your dirty file of that kind, outside its `writes` or protected, stops the run
with the path named and left as-is, and a note that its staged entry changed.
Nothing is lost. Check `git diff --cached -- <path>`; `git restore --staged --
<path>` drops what is staged.

Submodules: SSSF doesn't recurse into them during a rollback, even with
`submodule.recurse=true`. It puts the superproject's entry back and leaves the
submodule's own checkout where it was, so afterwards the checkout may not match
and `git status` shows the submodule as modified. `git submodule update` brings
it back; run it before the next commit.

The write check sees a submodule by its commit and by its files. SSSF hashes
every file under each submodule, before and after each agent call, with
`python3` run where the work tree is, and no git runs there. Any change stops an
agent whose `writes` doesn't cover the submodule's path. SSSF can't roll it back,
since that needs git to run inside the submodule, under a config the agent can
write. The run stops and says so; first check that `<path>/.git` still points
into this repo's git directory (`cat <path>/.git`, against
`.git/modules/<name>`), and only then look with `git -C <path> status` and
`git -C <path> diff`. A changed submodule commit is seen too, and
`ignore = all` in `.gitmodules` (or `diff.ignoreSubmodules=all`) no longer hides
it. What this costs and doesn't see:

- Each snapshot reads every byte under every submodule, about a second per
  gigabyte from a warm cache. A repo with no submodule pays nothing.
- Ignored and untracked files under a submodule count, such as `__pycache__`, so
  a read-only agent that runs its tests there stops. An index-only change inside
  the submodule isn't seen (see the limits above, "A staged change inside a
  submodule"), and neither is its git directory.
- A file SSSF can't read under a submodule counts as changed, and so does a
  folder chain under it too deep to walk: it counts as unread, not as a crash.
- A repo with a submodule needs `python3` where the work tree is: in the sandbox
  image for a sandbox run. Without it no agent runs, and the run stops with a
  message saying so. A submodule the agent adds during a call needs none: it's
  rolled back as a new path.

SSSF's git ignores replace refs and `info/grafts`. In a partial clone it fetches
nothing, so a rollback that needs a missing object fails for that path and
names it.

### Extension tools must be named explicitly

`pi --tools` is an allowlist over built-in, extension and custom tools alike, not only the built-in ones. So once an agent has a `tools` list at all, its own or one inherited from `defaults`, pi excludes any tool its `harness_engineering` extensions register unless the list names that tool.

This fails quietly. The extension still loads, the run still succeeds, and pi never offers the model the tool the extension exists to provide. You find out only by noticing the agent never called it.

```yaml
  - name: reviewer
    harness_engineering:
      - .pi/extensions/ast_query.ts     # registers tool: ast_query
    tools:
      - read
      - grep
      - find
      - ls
      - bash
      - ast_query                       # REQUIRED: the extension's tool, named or lost
```

Every entry in `harness_engineering` that registers a tool must have that tool's name in the agent's `tools` list. So adding an extension is a two-line change, never one. The other way is to drop the `tools` key and also leave `defaults.tools` unset, so the agent resolves to `None`, meaning all tools. With a roster-wide `defaults.tools` in place, that way is closed, and naming the tool is the only path.

## A local sandbox: `--sandbox openshell`

`--sandbox openshell` runs the agents, checks and git in a local microVM made with NVIDIA OpenShell. It is free and needs no API key. A roster's pi agents must be on `openai/` models, and a roster with no Claude Code agent needs no token file. Run `just openshell-setup` once, or `just sssf openshell-setup` where SSSF's recipes are a module. It checks `/dev/kvm` access, runs the OpenShell gateway as a systemd user service with telemetry off, and builds the sandbox image with Podman. The image holds the repo's Python, meaning the `sandbox_python` setting in the main checkout's `repo.yaml` when it is set, otherwise the major.minor version uv picks in the repo's main checkout. `just openshell-setup` first checks the scripts' own Python (`openshell_image.py --print`) and stops, naming the `.python-version` or `.python-versions` file, before it writes any certificate or `gateway.toml`. Every sandbox command gets that version as `UV_PYTHON`. uv installs it under `/usr/local` when the image is built, since the sandbox can't download one. When that version changes, the run stops before it starts and names `just openshell-setup`, which builds the image for it. It never runs `sudo`. It rewrites its own unit file, `~/.config/systemd/user/openshell-gateway.service`, on each run, so keep your own unit under another name. It creates TLS keys only when they're missing. It creates `gateway.toml` when it's missing; in an existing one it changes only the three VM sizes and keeps everything else. It registers the gateway with the `openshell` CLI as `openshell` (`openshell gateway add https://127.0.0.1:17670 --local --name openshell`) when `openshell gateway list` shows no entry for that endpoint, and keeps an entry that exists, under any name. **How big a VM is.** Every sandbox gets 4 vCPUs, 4096 MiB of RAM and a disk of up to 16384 MiB, from `[openshell.drivers.vm]` in `~/.config/openshell/gateway.toml` (`vcpus`, `mem_mib`, `overlay_disk_mib`), written by `scripts/openshell_gateway.py`. The size is the gateway's, so it is the same for every repo on the machine; `openshell sandbox create --cpu/--memory` changes nothing under the VM driver. Change one with `SSSF_OPENSHELL_VCPUS`, `SSSF_OPENSHELL_MEM_MIB` or `SSSF_OPENSHELL_OVERLAY_DISK_MIB` on `just openshell-setup`; one you don't set keeps the file's value. The gateway reads the file only when it starts, and a restart stops every sandbox. So setup restarts it only when `gateway.toml` is newer than the running gateway and no sandbox is listed; with a sandbox live it says so, and you rerun setup once the runs end. Your own edit to `gateway.toml` is picked up the same way. Each live VM can use that much RAM and up to that much host disk, so size for the two or three VMs you run at once. Every command in the VM gets `TMPDIR=/var/tmp`, which is on the VM's disk, because `/tmp` is a tmpfs taken from the VM's RAM. `/tmp` is still writable for tools that ignore `TMPDIR`. The policy also lets the VM's processes read `/var`, so a tool can list `TMPDIR`'s parent. pytest does that for a test file under `TMPDIR`, and failed there before (run 12ec0782). Only `/var/tmp` can be written in `/var`. It refuses inside a run. When `SSSF_ADW_ID` is set, as it is for every agent, the recipe prints one line and exits non-zero before it does anything else. `scripts/openshell_image.py` does the same unless `--print` or `--tag` is given. That stops an agent calling them directly. It doesn't stop one that clears the variable, runs the steps by hand, or starts the recipe through something that gives it a fresh environment without the variable, such as `ssh localhost`, `sudo`, `systemd-run --user` or a `tmux` server started before the run. A session outside a run isn't marked at all. A repo still on an older copy of the recipe gets only the script's refusal, after the recipe has already written its files and started the gateway. The same limit holds for a low Python pin: a repo on an older copy of the recipe gets only `openshell_gateway.py`'s refusal, after the recipe has written the certificates and `gateway.toml`. Nothing is built or registered, and the fix is the same.

**What the image holds.** (The tag moved again with `sssf_refuse.py`'s new first line, run 4d57d288: each repo's next `--sandbox openshell` run needs `just openshell-setup`, as above.) git, curl, python3, ripgrep, fd-find, rsync, node 24.11.1 (its build chosen by the host's machine: `linux-x64` on `x86_64`, `linux-arm64` on `aarch64` or `arm64`, and any other machine refuses; the `x86_64` Dockerfile and tag didn't change, so no rebuild is needed there), uv, the repo's Python, Claude Code, pi 1.5.0 and bun 1.4.4. Adding `rsync` changed the image's tag, so each repo's next `--sandbox openshell` run after it updates SSSF stops before it starts and names `just openshell-setup`, which builds the new image; the old image stays until removed by hand. A repo can't add a tool yet. Before any agent starts, on every remote provider, the tool check also looks up in the VM the command names that `quality.py`'s checks and `worktree_setup` run. A command missing from the VM stops the run in its `sandbox` phase and names the command. The image also holds SSSF's two refusal files, `sssf_refuse.py` and `sssf_rules.ts`, and the launcher `sssf_refuse` that Claude Code's prefix names, under `/usr/local/share/sssf`, which the policy makes read-only, and the tag covers their bytes. The build runs the launcher once. Root owns everything the image unpacks under `/usr/local`, and the build fails unless root owns every folder above `claude`, `pi`, `node`, `uv`, the launcher and the guard folder. The image changed once for the refusal files, the launcher and the root-owned binaries together (specs 2455ee08, df1cf51c and fe7d1dba), so each repo runs `just openshell-setup` once after this update; E2B's template is rebuilt once, and an older one stops the run with the rebuild message; its next run stops and says so. After an SSSF update that changes either file, update the repo's modules and then run `just openshell-setup`; a run that needs it stops before any VM exists and says so. The check reads `quality.py` as text and never runs it, and it looks up only a command's first word. It skips what it can't judge: placeholders, paths, computed or non-literal `argv` lists, shell strings that aren't plain (every `bash -c` string, since the lookup runs under sh), blocks defined under `if`, `try` or `for`, names `worktree_setup` may install, and blocks `run_quality` or `run_tests` don't name. Every skip is a row in the `sandbox_tools` event's `skipped` list.

**Installing OpenShell.** `just openshell-setup` needs `openshell`, `openshell-gateway` and `podman` on `PATH`, and installs none of them. OpenShell's release ships plain tarballs for the CLI, the gateway, the supervisor and the VM driver. Check each against the SHA-256 NVIDIA publishes for the release, then unpack them all into one folder on `PATH`, such as `~/.local/opt/openshell/bin`. That needs no root. The release's `install.sh` runs `sudo apt-get install` instead.

The sandbox's network is closed except for default rules written per coding agent. `claude.exe` may reach `api.anthropic.com:443` for a roster with a Claude Code agent, and `/usr/local/bin/node` may reach `api.openai.com:443` for a roster with a pi agent. Each rule covers every command that agent runs, since OpenShell matches a process's parents. Read-only requests, meaning `GET`, `HEAD` and `OPTIONS`, may reach `pypi.org`, `files.pythonhosted.org` and `registry.npmjs.org`. GitHub is closed. A repo opens more with `sandbox_allow` in `repo.yaml`. Each attempt a rule refuses is a `sandbox_denied` log row in the trace (`type='log'`, `name='sandbox_denied'`), and a run is never stopped for one. Env values go in on stdin and never on a command line, above all the Claude token and a pi agent's ChatGPT token, `OPENAI_API_KEY`. Here a pi agent also gets `PI_OFFLINE=1`, and a Claude Code agent gets `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`, which turns off Claude Code's non-essential traffic (updater, telemetry, error reporting) so it doesn't fill the log with `sandbox_denied` rows. OpenShell takes at most 4 MiB of piped stdin, so an input over 1 MiB (a big git bundle, a big handoff folder) goes in by `openshell sandbox upload` from a fresh temporary folder instead, and the VM removes it once read. An API key (`ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`) on the host stops a sandbox run only when it would reach the VM.

**Devices.** A VM's processes can read and write `/dev/null`, read `/dev/urandom`, `/dev/zero` and `/dev/random`, and open `/dev/fd/N`. `/dev/tty`, `/dev/ptmx` and `/dev/pts` are closed, since agents run with no terminal. `/dev/stdin`, `/dev/stdout` and `/dev/stderr` don't open either, so a script writes `echo msg >&2`, not `echo msg > /dev/stderr`. A policy change doesn't change the image, so no `just openshell-setup` is needed.

### Where verify runs under a VM

Under `--sandbox openshell`, `vercel` and `e2b`, each verify round (every quality block and every plan check) runs in a fresh VM of its own, not the one the agents work in. SSSF takes out of the build VM the patch a commit made now would hold (the build VM's index plus `git add -A`, so a force-added ignored file and a skip-worktree entry are in it; a git failure while taking it stops the run), judges it on the host as it judges a commit (a refused patch stops the run and is kept as `sandbox-refused-verify.patch`), starts a new VM from the same image, clones the branch at the last sync, applies the patch to the index, compares the tree id with the one the host built (a mismatch fails the round before any check runs), checks every file out from that index so the checks see a clean checkout of the verified tree under its own `.gitattributes` (`HEAD` and the index are then the last sync again), runs `worktree_setup`, runs the checks, and deletes the VM. Nothing the builder left outside its diff reaches the checks: a `conftest.py` in `/tmp`, a `.pth` in the user site, a uv cache, an ignored `.venv`. A process the builder left running can still change the build VM's tree or commit there, so every commit that comes back after a green round must equal the tree verify passed (except a path the chain wrote itself, which passes only with the blob the chain hashed on the host: `wrote` maps the path to that blob; under a VM the ticket's done mark starts from the ticket in the last green tree, not from the build VM's disk), or the whole bundle is refused and kept as `sandbox-refused.bundle`. From a chain's first verify round on, every commit that comes back must hold the tree of the last green round; a red or failed round doesn't lift that, and before the first green round nothing lands. The chain's own commit moves the binding to its tree, and the binding ends only when the chain calls `sandbox.verify_done()`. Two kinds of commit are not held to it: any commit made before the first round (the plan commit; nothing is verified yet), and the documenter's (verify did not check it; it is held to the documenter's `writes`, so a left process can still change any file under `app_docs/` or `docs/`, or any Markdown file, before it lands). The decision never uses what the build VM reports, an empty patch included, which binds the last sync's tree. The cost is a VM start and a `worktree_setup` per round (not yet measured; the `sandbox_verify` event records `create_seconds`, `clone_seconds` and `setup_seconds`). What changes for a repo:

- A check that needs a file outside the diff (an ignored file, the handoff folder) no longer finds it.
- A check that rewrites files (a formatter) no longer changes what is committed.
- A `worktree_setup` the builder's change breaks stops the run, with `SandboxFailed`.
- A `quality.py` block may read files through `sandbox.current()` (`exists`, `is_file`, `size`, `read_text`) in the round; they answer from the fresh VM.
- A chain that writes a file between verify and the commit must pass `wrote={path: git_helper.blob_id(text)}`, or the commit is refused; a list of paths is a `TypeError`. A ticket file whose bytes git's clean conversion changes on `git add` (CRLF under a `text` attribute, an expanded `$Id$`) gets another blob than the one hashed, so its commit is refused and names the path.
- A chain a repo wrote itself that commits again after its verified commit must call `sandbox.verify_done()` first, or that commit is refused.
- A chain a repo wrote itself should call `plan_checks.verify(run, plan)`; one that calls `quality.run_quality(run)` directly still verifies in the build VM.

### Keeping every agent in the VM, `host_agents`

An agent on this machine can write a script, or a `just` recipe, and run it under a name no text rule matches; a justfile with `set dotenv-load`, or the template's `set dotenv-command`, then hands that recipe the real keys from the main checkout's `.env`. No rule that reads the command line closes this. A VM does: its clone has no `.env`, its commands get only `SSSF_` and `OBS_` variables, and its network is closed. With `host_agents: false` in `repo.yaml` (it needs `sandbox: openshell`, `vercel` or `e2b`; `sandbox: none` is refused at load), SSSF refuses, before any run row, worktree or agent exists, every launch that would put an agent on this machine: `--sandbox none`, an ADW that takes no `--sandbox` (`adw_plan`, `adw_build`, `adw_scout` and the rest), a resume of a host run by any chain and any flag, and every trial, because the panel's reviewers work on this machine. A run is judged by where it started, not by the flag. SSSF reads the main checkout's `repo.yaml` before any agent starts, so a run's worktree, with its own copy of the file, can't change it. SSSF finds the main checkout without git's location variables (`GIT_DIR`, `GIT_WORK_TREE`, `GIT_CEILING_DIRECTORIES` and the rest), whether a `.env` or the shell set them, so a committed `.env` can't point the lookup at another repo. Only the main checkout's `.env` is loaded (found by `adws/adw_modules/checkout.py`, which `utils`, `worktree.py` and the template justfile share); a worktree's own `.env` is never read, and its names are still held back from agents when the file sits above the SSSF copy that runs. Plain clones, linked worktrees, a submodule (its own checkout) and a separate-git-dir repo's main worktree answer. Outside any git repo the walk of the baseline is kept. An engineer's own linked worktree with its own `.env` and its own copy of SSSF now gets the main checkout's keys, and a repo with no `.env` no longer loads one from a folder above the repo. An engineer who exports `GIT_CEILING_DIRECTORIES` to hide an outer repo will see SSSF's lookup find it anyway. If git can't answer inside a checkout (a bad `GIT_CONFIG_*` variable, an unreadable config file), SSSF stops when `utils` is imported, so every SSSF command stops, and the template's recipes stop too (exit 2). Two layouts have no main checkout to find, and stop with a message naming them: a bare repo with linked worktrees (clone it normally and run SSSF from the clone), and a linked worktree of a `git init --separate-git-dir` repo (run SSSF from the main checkout; `--worktree` is refused there at launch, before any branch or folder is made). A separate-git-dir repo's main worktree runs. The operator container counts as this machine. Still working: `merge`, `discard`, `kill`, `sessions`, `phases`, and `quality` in the main checkout on your own branch. Refused, because they would run a run's code on this machine with whatever the justfile loads: `just rebase`, always (it runs `worktree_setup` and the repo's checks on the run's code); and `just quality` in a run's worktree (a recorded one, or any folder under `adws/adw_data/worktrees/`), on a branch named `sssf/...`, at a detached HEAD at a commit only run branches hold, or with `--adw-id` naming a host run (one that worked on this machine). A VM run can be rechecked with `just quality --adw-id <id>` from the main checkout on a branch of your own: SSSF reads the run's sandbox from the trace, opens a new VM and runs every check there. A recheck reports its own result (the console, the exit code, and a `quality_recheck` event in the trace under the run) and does not change the run's status, so a failed run stays failed for `just merge`; and a recheck of a run that is still going, worktree or not, is refused: wait for it or `just kill` it. `just merge` and `just rebase` refuse while a recheck of the run is going: wait for it, or `just kill <adw_id>` stops it and leaves the run's status alone. They see only a recheck on this machine: one in the operator container, or on another machine sharing the trace, doesn't hold them back, and neither does a recheck whose process `ps` can't see when `just kill` runs. A chain launched with a `just quality` run's id while that run is going is refused, and so is a `just quality --adw-id` whose run starts while it is starting: run it again. This holds under `host_agents: true` as well. Launched from a run's worktree or branch it is still refused. Review the run's diff, then `just merge`, or discard and run the request again. Not recognised: a branch of your own made from a run's branch, and a run's files copied elsewhere. The refusal comes from SSSF's Python, so one thing in the worktree runs before it: `just` run from a subfolder uses the nearest `justfile`, which a builder may commit (`src/justfile`). SSSF's own `uv` calls read no uv config, `.python-version` or `.venv` there (see below); a bare `uv run` of an `adws/` script typed by hand still does, in any checkout (see below). So don't run SSSF's recipes inside a run's worktree at all. Two more holes. **A nested repo, or a submodule entered with the outer repo's scripts:** SSSF reads the inner repo's `repo.yaml`, which may be missing, and the outer main checkout's `.env`, so launch from the main checkout. A submodule that has SSSF installed is closed: its own checkout is the main checkout. **A `.git` file:** closed for a submodule and for a separate-git-dir repo's main worktree. A linked worktree of a separate-git-dir repo and a bare repo with worktrees now stop with a message (see above). **An ADW that claims to start no agent:** an engineer-written ADW that calls `session.ensure(..., agentless=True)` and then starts an agent skips the check, so pass `agentless=True` only from a chain that never calls one. Such a launch gets the `just quality` check (`session.host_checks`) instead. A host agent already running when the setting is turned on keeps running; `just kill` stops it. SSSF doesn't check that `host_agents: true` was committed.

A VM run's agent commits any file outside `adws/`, and those commits land in the run's worktree on this machine. Closed: SSSF's Python lookup for the VM runs with `--no-config --no-project --system` and a `PATH` of absolute entries only, so a committed `.python-version`, `uv.toml` or `.venv/` is never read for it, and a plain `.python-version` in the main checkout is read as text only, and `sandbox_python` is read from the main checkout's `repo.yaml` too, never a worktree's; the SDK fetch (`uv run --with`) of a resume without the flag runs before the process enters the worktree, and refuses when launched from inside any linked worktree, naming the main checkout to launch from; and SSSF's own git calls there (`merge`, `bundle`, `status`) run no hook and no fsmonitor, whatever `GIT_CONFIG_*` or a relative `core.hooksPath` says. That also skips your own hooks on those calls, a `reference-transaction` hook included, so a hook that refuses a ref update doesn't run on SSSF's host merge of a VM run. Changed: the VM's `UV_PYTHON` comes from the main checkout, so a run that changes its own `.python-version` or `requires-python` gets the new Python only after its branch merges. Still open, the engineer's own steps: `just rebase` runs `worktree_setup` and the quality checks on this machine in the worktree, and `just quality` run there does too (both hold under `host_agents: true` only, and are refused under `false`), `just export` runs the export checks on the run's code (its git runs no hook, so a committed `pre-commit` does not run), and `just merge` checks the run's files out into the main checkout. Each reads the run's `.npmrc`, `.env` (only through a repo's own justfile with `set dotenv-load`, when a `.env` got into the worktree uncommitted or through `carried`: the template justfile loads the main checkout's `.env` only, an agent's commit of a `.env` is refused, and the template's lookup step runs the system `python3 -I` with no `uv`, so it reads no worktree `uv.toml`, `.python-version` or `.venv`; the recipes' own `uv` lines pass `--no-config` and an absolute `--python`, so they read none either) and, under a relative `core.hooksPath`, its hooks (not in `just export`). They read a `uv.toml`, `.python-version` or `.venv` only when it sits uncommitted in the worktree, was `carried`, or is the engineer's own, since an agent's commit of one is refused. Read the diff first. When git rejects the checkout (for example dubious ownership), the launch stops with the working folder, the checkout folder and `git config --global --add safe.directory <folder>`. The operator container launches without that line, because `run.sh` starts it with `--userns=keep-id`.

## Repo settings in `repo.yaml`

`adws/adw_sssf_config/repo.yaml` holds the rules a repo keeps whatever roster runs, and every clone follows it. `repo_settings.py` rejects an unknown key, so a misspelled one fails the run. It also refuses a file whose top level isn't a mapping: a list, a string, a number or a boolean, `[]`, `false`, `0` and `''` included. A missing file, an empty one, one with only comments, and an explicit `null` or `~` all give the defaults.

| Key | Default | Meaning |
|---|---|---|
| `merge` | `any` | How `just merge` lands a `--worktree` run. `ff_only` refuses anything but a fast-forward. `SSSF_MERGE_FF_ONLY` in `.env` overrides it on one machine. |
| `max_worktree_runs` | `2` | How many `--worktree` runs may be alive at once. Set `1` if the checks bind a fixed port or share a database. |
| `max_live_cost` | off | Dollars every live run in the repo may spend together, checked at launch and before each agent call. |
| `max_daily_cost` | off | Dollars the repo's runs may spend in a rolling 24 hours, finished runs included. |
| `sandbox` | `none` | Where an ADW that takes `--sandbox` runs new work when the flag is left out: `none`, `vercel`, `e2b` or `openshell`. A resume stays where its run started; under `host_agents: false` a host run's resume refuses. |
| `sandbox_allow` | `[]` | The hosts `--sandbox openshell` opens beyond its defaults, each entry one network rule: `binary` (a real path in the sandbox, or `*`), `host`, `port` (default `443`) and `access` (`read-only` or `full`). The key only matters under `--sandbox openshell`. See the example below. |
| `sandbox_python` | unset | The Python of a VM run's checks, apart from the Python uv picks for SSSF's own scripts: a quoted major.minor such as `"3.10"` (unquoted `3.10` is the number 3.1 and fails). It sets the OpenShell image's Python and the `UV_PYTHON` of every VM command. Unset: a plain version in the main checkout's `.python-version`, else the host's first Python. Read from the main checkout's `repo.yaml` only, never a run's worktree, and a value that fails validation stops the run rather than falling back. A `repo.yaml` that isn't a regular file (a directory, a FIFO, a dangling link) reads as no `repo.yaml`, so the setting is unset, as for every other setting. An agent on this machine could write the main checkout's `repo.yaml` with a program of its own, which no commit check sees; that holds for every setting in it, and the pattern limits this one to a major.minor. The floor is 3.8, the oldest the VM's SSSF programs (`sssf_refuse.py` and the permission snippets) are checked against; there is no ceiling. SSSF's host scripts are not affected: they run on the first Python that is 3.11 or later, and `openshell_image.py`, `openshell_gateway.py` and `e2b_template.py` refuse a Python below 3.11, naming the `.python-version` that set it. Changing it needs `just openshell-setup` again. |
| `host_agents` | `true` | `false` refuses, at launch, any run whose agents would work on this machine: `--sandbox none`, an ADW that takes no `--sandbox`, a resume of a host run, and trials. It also refuses `just rebase`, and `just quality` in a run's worktree, on a run's branch (`sssf/...`, or a detached HEAD at a commit only run branches hold) or with `--adw-id` naming a host run. A VM run can be rechecked with `just quality "<why>" --adw-id <id>` from the main checkout on your own branch: its checks run in a new VM. The recheck reports its own result and leaves the run's status as it was. It needs `sandbox: openshell`, `vercel` or `e2b`. See [Keeping every agent in the VM](#keeping-every-agent-in-the-vm-host_agents). |
| `max_silence_minutes` | `15` | See [below](#agents-that-go-quiet-max_silence_minutes). |
| `worktree_setup` | `[]` | Shell commands run in order from a worktree's root before its first agent, such as `bun install --frozen-lockfile` (under agentsh, `bun install --frozen-lockfile --backend=copyfile`). In a VM, a command that exits non-zero runs once more after 5 seconds, so each must be safe to run twice; a command that times out, or runs on this machine, runs once. |
| `worktree_setup_timeout` | `600` | Seconds each setup command may take before the run stops. |
| `export_checks` | `[]` | In a fork, the repo's own checks, run in order by `just export` from the root of the branch it builds for upstream, which has no SSSF files and so no `quality.py`. Empty: the export reports "unchecked". See `cookbooks/run_adw.md`, "Send a feature upstream". |
| `agent_rules` | `[]` | See [Rules for every agent](#rules-for-every-agent-agent_rules). |
| `secret_files`, `agent_env` | `[]` | See [Secret files](#secret-files-secret_files-and-agent_env). |
| `local_guard` | `none` | The layer around SSSF's base guards on the host; the base guards run under both values. `none` adds nothing. `text` is the old name for `none` and still loads. `agentsh` keeps them and also runs each local agent under the agentsh service with a generated default-deny policy. It needs `sandbox: none` and a git checkout, so it can't be combined with `host_agents: false`, which needs a VM `sandbox`. See [Running local agents under agentsh](#running-local-agents-under-agentsh-local_guard). |
| `deny_exec` | `[]` | Under `local_guard: agentsh`, the commands the policy refuses to exec. Each has `name` (a slug), `command` (a bare name), optional `args` (a Go regex run over all of argv joined by spaces, `argv[0]` included) and a `reason`. |
| `network_allow` | `[]` | Under `local_guard: agentsh`, the bare host names agents may reach on port 443, such as `api.example.com` or `*.example.com`. |

Where systemd has a user session, each run moves itself into its own scope with a limit of 4000 processes, so a runaway run can't use up its terminal's task limit; the run keeps its pid, so `just kill` works as before. Elsewhere (macOS, a container, a VM, WSL without systemd) a run stays where it started, and the trace's `task_scope` event says which. A run that reaches its limit says so when it ends and records a `task_limit` event.

Example `sandbox_allow`:

```yaml
sandbox_allow:
  - binary: "*"
    host: api.example.com
    access: read-only
```

## Agents that go quiet, `max_silence_minutes`

`max_silence_minutes` in `repo.yaml` stops an agent that writes nothing for that long, and fails the run with `SilentStop` and an `agent_silent` event. A hung agent spends nothing, so no cost cap catches it, and it holds its run and its worktree slot. It's on at 15 by default, and `null` turns it off. Every line the agent writes resets the timer, on the host and in a VM.

- **Claude Code** sends a heartbeat about every 30 seconds while a tool runs, and its Bash calls end within 10 minutes on their own. A stop there means the CLI itself stalled.
- **pi** streams only what a command prints, with no time limit on a command. A pi agent stuck on a command that prints nothing, such as a server started in the foreground, is the usual stop.
- **After the result.** An agent that has sent its result but stays alive gets 30 seconds, then the watchdog kills what's left and the call keeps its result, with a `leftovers_stopped` event. A Claude Code result sent while a background command still runs isn't final: the CLI waits for the command, then opens a new turn. So that wait gets the full limit, and a stop after it keeps the latest result too. In a VM every call, whether it exits cleanly, fails or is stopped, ends with a sweep: SSSF kills every process alive then that was not running when the agent started (whatever its session, group, parent, environment or name), and a survivor, an unreadable pid (reported, never killed), or a sweep that can't run or be read, stops the run with `LeftoverSurvived`, naming each pid and its escaped `comm`; the VM's deletion at the run's close ends a survivor. Nothing is raised while a call ends: a call that ends in a stop or an error leaves as that, a leftover or a failed sweep is recorded and logged as `sandbox_leftovers`, a clean call's result is recorded, and then the run stops with `LeftoverSurvived`; no further agent starts in that VM. A process below one that ran before the agent is left alone, so an agent that gets such a service to start something for it keeps that process, as before this change. Kernel threads are skipped. A `node` that isn't root's turns the obs relay off unless a roster tool starts with `node`.
- **In a VM, a dead stream.** The agent's output comes over a connection that can drop with no error. After 2 minutes with no line, SSSF asks the VM whether the agent still runs, and asks again every 2 minutes after a yes. If the VM doesn't answer, or says the agent has exited while its stream never ended, the stream counts as dead. SSSF stops the agent once and fails the call with `SilentStop` and an `agent_stream_lost` event. With the VM gone, its SDK calls' own deadlines add a few minutes before the call fails. A check that can't tell counts as a yes, and the silence limit still applies. Nothing retries it, so resume the run. The sweep after the stop needs the VM to answer: a VM that can't be asked stops the run with `LeftoverSurvived`. A silence stop in a VM ends the read the same way. One limit is known. SSSF prices the call from the lines that arrived, so what the agent spent after the drop isn't counted, and an agent that finished while its stream was dead loses its result.
- **Raise it** when agents run quiet commands longer than 15 minutes, such as a long build that prints nothing. Keep it above 10.

## Rules for every agent, `agent_rules`

`agent_rules` in `adws/adw_sssf_config/repo.yaml`, not in the roster, lists rules every agent gets, whatever its role or roster. SSSF appends them to each agent's system prompt under `## This repo's rules`, so the saved `prompts/system.md` shows what the agent read. Putting a rule here instead of in each prompt file keeps the prompts unchanged, so updates don't flag every one for review.

A rule is a plain string, which only asks, or a mapping with `forbid`, which is also enforced:

```yaml
agent_rules:
  - Keep commit subjects under 72 characters.
  - rule: Never run `git push`. Commit locally only.
    forbid: ['\bgit\b(?:\s+(?:-[cC]\s+(?!-[\w-]+(?:=\S+)?\s)\S+|-[\w-]+(?:=\S+)?))*\s+push\b']
  - rule: Never run the fh-* or stack recipes, or `pi` itself. They bill API keys from .env.
    forbid: ['\bjust\s+(fh-|fusion|plan\d)', '(^|[;&|]\s*)pi\b']
```

Each `forbid` entry is a Python regex, searched in the command of every shell call an agent makes: Claude Code's `Bash`, a subagent's included, and pi's `bash`, and a starter subagent's `bash`. The check reads the stream when the call is announced. On a match, SSSF kills the agent and every process under it, records a `rule_breach` event with the agent, rule, pattern and command, and stops the run with `RuleBreach`. The dashboard shows "Stopped: an agent ran a command this repo forbids". The coding agent may have started the command before the kill, so the message says to check what it did. On `agy` the command is denied before it runs, so nothing ran and the message says so. What the killed call spent still counts toward the run, the caps and the dashboard. pi prices every turn, so its spend is exact. Claude Code prices a call only in its final result, which a killed call never sends, so SSSF prices its tokens at list price from `adws/adw_modules/prices.json`. It reads each message's final output count from the `message_delta` that `--include-partial-messages` streams, because the usage on an `assistant` event is a snapshot from the message's start, and the `rule_breach` event says `cost_reported: false`. The dashboard's account panel prices transcripts from the same file. A model the table doesn't list adds its tokens and no cost. So SSSF warns once per run when a Claude call's result names a model the table doesn't list, subagents' models included, and records an `unlisted_model` log event. The account panel names such a model too. Add its price from claude.com/pricing to the skill's `prices.json`, then update the repos. To catch a changed price, run `sh adws/sssf_run.sh .claude/skills/sssf/scripts/check_prices.py` in the hub, the skill's source repo, now and then. It compares the table with the page, field by field, and exits 1 on a difference. `--write` applies the page's prices. A model the page doesn't list goes under `elsewhere` in `prices.json`, with the page it came from, and the check skips it. A pattern that isn't a valid regex fails the settings, and with them the run.

The search covers the whole command, heredoc bodies and quoted strings included, so `bash -c 'just test live'` and `cat <<EOF | bash` both match. A plan written through the shell with `cat > plan.md <<'EOF'` that says "never run `just test live`" matches too. The writing agents' prompts tell them to write files with their file tool instead, which no rule reads. The builder and reviewer prompts also tell them to put a script or check whose text names a forbidden command or a secret file in a file and run that file. The text rules read only the command line, so under `local_guard: none` nothing reads what that file runs, as before the prompts said so. Under `local_guard: agentsh`, the policy still judges each exec and file open the script makes. Three attempts to skip heredoc bodies that only hold text each let real commands through, so the search no longer tries. The stream check and both refusers search the same text, line by line. `^` and `$` match at the start and end of every line, as a shell reads them, so `(^|[;&|]\s*)pi\b` above finds `pi` at the start of the second line of a command too. The search reads the text as written, and again with every backslash-newline removed, along with any backslashes right before it, so `ju\` then a newline then `st test live` and `just test \` then a newline then `live` both match. It reads the text a third time with the tabs right after each backslash-newline removed too, since a `<<-` heredoc strips a body line's leading tabs before the inner shell joins the lines: `bash <<-'EOF'` with `ju\` and `st test live` on tab-indented lines runs `just test live`. The second text keeps those tabs because outside a `<<-` body the shell reads one as a word break: `just test\`, a newline, a tab, then `live` runs `just test live`. A match in any of the three counts, and `^` and `$` match at every line in all three. The third text can over-match: `cat .e\`, a newline, a tab, then `nv` outside a heredoc runs `cat .e nv` and is still refused. Beyond that it doesn't read the command as the shell will run it, so these known limits get past it. The example `(^|[;&|]\s*)pi\b` misses pi after a wrapper word, such as `env pi`, `timeout 60 pi` or `bash -c 'pi'`. Under `local_guard: agentsh`, a `deny_exec` entry with `command: pi` refuses the exec whatever comes before it. Quotes inside a word: `j''ust test live` and `'just' test live` run `just test live` and match no check. A backslash before an ordinary character inside a word: `j\ust test live` does the same. A split command after a line the shell doesn't continue: the removal also joins a backslash-newline the shell keeps, as at the end of a comment or after an escaped backslash, so that line swallows the command's start and a `^` or `\b` anchor misses it. `# note\`, a newline, `ju\`, a newline, then `st test live` runs `just test live` and matches no check. Closing that would mean searching from each line after a continuation, which is quadratic. A `^` anchor on an indented line: a `<<-` body's leading tabs stay in the search, so `(^|[;&|]\s*)pi\b` misses `pi -p hi` on a tab-indented line of a `<<-` body, split or not, and a pattern anchored with `^` has to allow for them. Two shells reading one command: in an unquoted `<<-EOF` body the outer shell joins a single backslash-newline and keeps the tab, while a doubled backslash leaves a continuation the inner shell joins after it strips the tab. A body mixing the two, such as `ju\\` on one line and `st test\` on the next, runs `just test`, a tab, then `live`, and matches none of the three texts. Guard run cefd2f59 found it, and the engineer accepted it on 2026-11-08. A command word from a shell variable: `J=just; $J test live` runs `just test live` and matches no check, since the search reads `$J`, not what it expands to. Guard run 674a2b82 found it on 2026-11-30. A rule catches a mistake or a casual attempt, not an agent working around it.

`on_match: refuse` on a rule asks for the softer mode. On a pi agent, SSSF loads its own extension, `adws/adw_modules/sssf_rules.ts`, which refuses a matching `bash` call before it runs. The agent reads "SSSF refused this command" and the rule as the call's result, and the run goes on. Each refusal records a `rule_refused` log event and prints a line. The third refusal in one call stops the run with `rule_breach`, `refusals: 3`, so an agent can't loop on it. The extension is the repo's `adws/adw_modules/sssf_rules.ts` under `sandbox: none`. In every VM mode it loads from `/usr/local/share/sssf/`, which SSSF checks by SHA-256 against the host's file before each agent starts; a missing or different copy stops the run, and the message says what to run. On OpenShell no agent can write that folder. **Known limit:** on Vercel and E2B the files are root's, mode 755, which stops the file tool and plain shell writes, but the agents' user can most likely run `sudo`. An agent that does can rewrite them, and can also get past the hash check, by replacing `sha256sum` or by leaving a root process that rewrites the file after the check. So there the check catches a missing or stale copy, and a rewrite that left the checker alone, and nothing more. The extension reads the patterns as JavaScript regexes, so a pattern must read the same there as in Python. The settings fail to load, whatever the rule's `on_match`, on Python syntax JavaScript can't compile or reads differently: `\A`, `\Z`, `\z`, `\a`, `\U` and `\N{...}` escapes, named groups `(?P<name>...)` and backreferences `(?P=name)`, comment groups `(?#...)`, inline flag groups such as `(?i)` or `(?i:...)`, conditional `(?(1)...)` and atomic `(?>...)` groups, possessive quantifiers such as `++`, a quantifier with no minimum such as `{,3}`, and a character class opening with `]`, such as `[]x]`. The message names the construct and a portable spelling, such as `^` for `\A` or a plain group for a named one. Some differences no check catches. `\w`, `\d` and `\b` see non-ASCII letters and digits in Python but not in JavaScript. `\s` and `\S` split differently: Python's `\S` matches U+FEFF, which JavaScript counts as space, and Python's `\s` matches `\x1c` to `\x1f` and `\x85`, which JavaScript's doesn't. JavaScript's `.` doesn't match `\r`, U+2028 or U+2029. JavaScript's `^` and `$` also treat `\r` as a line end, and Python's don't, so `x=y`, `\r`, then `pi` is refused on pi but not by the stream check or Claude Code's prefix. Pi is the stricter side. JavaScript reads a character above U+FFFF, such as an emoji, as two, so `.`, `\S` or a negated class matches only half of it, and a quantifier after one applies to half of it. And a quantified lookbehind, such as `(?<=g)*`, loads but doesn't compile in JavaScript, so pi skips that pattern. A command that slips past pi through any of these runs, and the stream check stops the run on it. On pi it counts a refusal only when pi's result shows it never ran the call, and pi times every call it runs. So the command's output can't pass for a refusal. A refuse-rule call still waiting for its result when the agent's process ends, as when a command kills pi, stops the run with `rule_breach` too, on both coding agents. So keep a pattern to ASCII, spell whitespace as `[ \t]+` and a non-space as `[^ \t\n]`, use `[^\n]` rather than `.`, and keep a pattern meant to see past a character above U+FFFF from relying on one of those three.

Claude Code agents run with `--safe-mode`, which turns off every hook, including one passed with `--settings`. That was checked again on 2026-11-03. Safe mode keeps environment variables, and Claude Code runs every `Bash` call through `CLAUDE_CODE_SHELL_PREFIX` when it is set. So for a repo with refuse rules, `agent_cc` sets it to SSSF's own script, `adws/adw_modules/sssf_refuse.py`, which reads the patterns as Python. A matching command is refused with exit code 126, and the agent reads `Exit code 126` and then the same refusal as pi's. The script searches the agent's own command, which Claude Code wraps in a shell line ending `eval '<command>' < /dev/null && pwd -P`. A line in another shape is searched whole, and so is each `eval '...'` argument in it, unquoted, so a pattern anchored to the start of a command, like `(^|[;&|]\s*)gh\s+`, still finds it. A project's session found that gap on 2026-11-03. An engineer's own `CLAUDE_CODE_SHELL_PREFIX` still runs, after SSSF's. Under `sandbox: none` that is the repo's `sssf_refuse.py`, started by its own first line, `/usr/bin/python3 -IS`. Before each Claude Code agent whose repo has an `on_match: refuse` rule **or a protected secret file such as a `.env`** (SSSF's built-in secret-file rule is a refuse rule and runs in the same script), SSSF checks that root owns that file and every folder above it, with no group or other write bit; without such a Python those agents don't start, and the message names the fix (`sudo apt install python3` on Debian and Ubuntu, `xcode-select --install` on macOS, or a VM with `--sandbox`). `-I` keeps the script's folder, the working folder and the `PYTHON*` variables off the path; `-S` skips `site`, so no site-packages and no `.pth` file loads, the interpreter's own included. They don't keep out the system Python's own standard library, which root (or `sudo`) can change, or what the command itself does once it passes. Agentsh is the guard there. In every VM mode it is a launcher, `/usr/local/share/sssf/sssf_refuse`, a root-owned `/bin/sh` script that runs `sssf_refuse.py` beside it with `/usr/bin/python3 -I` or `/usr/local/bin/python3 -I`, so nothing in the agents' home or on `PATH` loads before the check. A VM with neither interpreter stops the run. The launcher and the script are checked by SHA-256 against the host's before each agent starts; a missing or different copy stops the run, and the message says what to run. What this closes, after the two runs that made the refusal files and the launcher (specs 2455ee08 and df1cf51c):

| Mode | Closed | Rests on |
|---|---|---|
| OpenShell | rewriting the files; user site-packages and `PATH` in front of the check; pi's `mcp.json`; replacing `claude` | the policy keeping `/usr` and `/bin` read-only, the agents' user having no root, and pi's `--no-extensions`. Proven in a real VM on 2026-11-29: an agent's planted `usercustomize.py` switched off Python's `re.search`, and the next forbidden command was still refused. The VM has no `sudo` |
| Vercel, E2B | the same routes, against an agent without `sudo` only | root gets the files' bytes in its own command's arguments and reads no file of the VM user's |
| E2B | `claude`, `pi` and `node` are root's under `/usr/local`, in folders root owns | the template, after a rebuild (`just e2b-template`); against an agent without `sudo` only |
| Vercel | SSSF runs the `claude` and `pi` Vercel's image has under the system folders, and stops if they aren't there or aren't root's | the owner check when the VM opens; against an agent without `sudo` only |

A third run (spec fe7d1dba) closes a `claude`, `pi`, `node`, `setsid` or `sh` earlier on the VM's `PATH`, and folders under `/usr/local` owned by uid 1001. In every VM mode SSSF looks up `claude`, `pi` and `node` once, under the system folders only (`/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin`), starts them by that absolute path, starts `setsid` and `sh` as `/usr/bin/setsid` and `/bin/sh` for every `sh` it starts in a VM, starts the obs relay with `/usr/bin/setsid` and the resolved `node`, resolves `bash` too and starts plan checks as `/bin/bash`, runs its own VM commands (`git`, `tar`, `cat`, `head`, `stat`, `rm`, `sha256sum`, `pkill`, `sed` and the rest) with `PATH` set to the system folders, gives an agent a `PATH` that starts with them (a caller's bare `git` gets them first and the VM's own `PATH` after), and checks when the VM opens, before any agent, that root owns each file, the launcher's Python, the guard folder and every folder above them. A failure stops the run and says what to rebuild. The image and the template unpack Node owned by root (`tar --no-same-owner`), and both builds fail unless root owns every folder above those files.

Settings files are checked. SSSF passes no `--setting-sources` or `--settings`, so every Claude Code settings source still loads and every deny, ask, anchored rule and `sandbox` key still applies. `session.ensure` takes a snapshot at run start, and `agent_cc.run` compares before every Claude Code agent call, a resume included, and stops the run before `claude` starts when a watched file changed, appeared or went away. Watched, by SHA-256 only (no contents are stored or printed): `.claude/settings.json` and `.claude/settings.local.json` in the agent's tree and, on the host, in the main checkout; the config dir's `settings.json` (not `remote-settings.json`, which Claude Code rewrites itself at every `-p` call); and the `env` keys only (top-level and every `projects[*].env`) of the global config `.claude.json`, its `.claude-staging-oauth.json`, `.claude-local-oauth.json` and `.claude-custom-oauth.json` siblings, and the legacy `.config.json`, so the rewrites Claude Code makes itself don't stop a run. An empty `CLAUDE_CONFIG_DIR` is dropped from the agent's environment (Claude Code then uses the home), and one that isn't an absolute path stops a host run at the snapshot, before the first agent, because Claude Code opens it from the agent's working folder, where an agent can write, and the check would read another folder. A relaunch stops once when its stored snapshot lacks a watched path in the run's tree (a snapshot taken before these paths were added does); the message names every such path, and a newer SSSF watching more files is one cause, and deleting the snapshot file takes a new one. The config dir is the one the agent's own environment names: the run's `sessions/<adw_id>/claude-config` under agentsh, else `CLAUDE_CONFIG_DIR` if the agent gets it, else `~/.claude`. A `CLAUDE_CONFIG_DIR` set in the repo's `.env` counts only when `agent_env` in `repo.yaml` passes it to agents; otherwise the agent's Claude Code uses `~/.claude`, and that is what's watched. In a VM it is read inside the VM, and the read starts `/bin/sh`, not a `sh` from the VM's `PATH`. The check catches a change an agent's own calls made, found before the next Claude Code call. It is a compare at one moment, not a lock. It doesn't catch a process an earlier agent left running that writes a watched file after the check and before `claude` reads it, then puts it back, in each mode. On the host, `agent_cc.run` stops no processes when a call ends normally, and `stop_tree`'s walk on an abnormal end misses a `setsid` double fork. In a VM, every call ends with the sweep (after a stop, `pkill -KILL -s <session>` runs first, then the sweep), so a process in a new session or left after a clean end is ended too; no sweep can promise to catch a process that forks and exits faster than it reads. An agent's `PATH` starts with the system folders, so a tool `worktree_setup` installs under a system tool's name is found by a check but not by a bare name in the agent's command, and that is accepted. Under `local_guard: agentsh`, SSSF deletes the call's agentsh session when the call ends; whether that ends the session's processes is unverified, because neither SSSF's code nor the notes in this repo show it. The snapshot is written once to `~/.config/sssf-sandbox/settings-watch/<checkout key>/<adw_id>.json`, which agents can't write under agentsh (`sssf-credentials`) or from a VM; under `sandbox: none` without agentsh an agent can rewrite it on disk before a relaunch (the ADW process keeps its own copy for a launch). The stored part (the files in the run's tree) is written once, at the first launch; on the host that is after `worktree_setup`, and every later launch compares against it. On a VM launch, first or resumed, every watched file (the clone's `.claude/settings.json` and `.claude/settings.local.json`, and the home's `~/.claude/` and `~/.claude.json`) is read right after the VM opens and before `worktree_setup`, then compared after set-up. At that read the clone holds only the run branch's committed files, and the handoff folder is outside the clone. A difference stops the launch before any agent starts and before a snapshot file is written, on a first launch and on a resume alike. The message names the file and says a set-up command wrote it, running the launch branch's code; on a resume it says the run branch's code, which includes earlier agents' commits. A stop about a VM home file names it as `~/.claude/...` or `~/.claude.json`, never by an internal marker. The home part is then kept in memory for the launch. A set-up command must not write a Claude Code settings file in the VM's home (put the setting in the image) or in the clone (commit it in `.claude/settings.json`). A first VM launch whose set-up writes `.claude/settings.local.json` in the clone used to be accepted and now stops. On the host nothing changes: a resume runs no set-up, and the home's files are in the stored part. The stop names the file and says to look at what wrote it. Your own edit mid-run stops the run the same way (an interactive Claude Code session in the main checkout that saves a permission writes `.claude/settings.local.json`; `/model` and `/config` write the user file). To accept a change, first check, by mode (host: every watched file on disk, with `git status --ignored` for a gitignored one, and the `env` keys of the global configs `.claude.json`, `.claude-staging-oauth.json`, `.claude-local-oauth.json`, `.claude-custom-oauth.json` and `.config.json`, which the stop message's check-first list names by path; VM: the run branch's commits, including what `worktree_setup` runs, because the host tree doesn't show what set-up writes in a VM); then delete the run's snapshot file and relaunch.

Still open: `env`, `git`, `python3` and `rm` in `permissions.head` and `permissions.snapshot`, found through the VM's `PATH`; `sudo` on Vercel and E2B (it rewrites the launcher, the script, the interpreter, `claude` or `sha256sum`, or changes an owner after the one check); a `CLAUDE_CODE_PATH` or `PI_PATH` whose file name isn't `claude` or `pi`, which is started by its bare name through the VM's `PATH`, unchecked, as before; login-shell startup files; an `sh` or `bash` written inside a command's own text (`worktree_setup`, a check); `python3 -I` and `env` in the permissions after-call check, which a planted one could answer for as a planted `git` can, and `mktemp` and `getconf`, found through `PATH`; an image that sets `CLAUDE_CONFIG_DIR` itself, whose home settings files the stop messages still show as `~/.claude/...` and `~/.claude.json`; the other programs SSSF's VM commands and scripts find through `PATH` when a caller runs them through `Remote.run` (quality checks, `worktree_setup`), except a bare `git`; on E2B, the shell E2B's own daemon uses to read each command line; pi's settings file (see `shellCommandPrefix` under pi's rules); folders root owns that a group or everyone may write; the site folders `python3 -I` reads (`.pth` files in `/usr/local/lib/python3.*/dist-packages` and `/usr/lib/python3/dist-packages`), which the image build leaves root's and no run checks; startup files in the agents' home (`~/.claude/`, `~/.bashrc`, `~/.profile`); under `~/.claude/` the settings check watches only `settings.json` and the `env` keys of the global config, and the Bash tool sources the shell snapshot under the config dir (`shell-snapshots/`), which no check watches; on E2B, the agent's `~/.profile` if E2B starts commands under a login shell, which the E2B rows above leave out; a write to a Claude Code settings file after the check and before `claude` reads it (a process an earlier agent left running, see the paragraph above, or an agent of a concurrent run, or, in a resumed VM, a process `worktree_setup` left running), a file an agent changes and Claude Code reloads within the same call, the stored snapshot under `sandbox: none` without agentsh before a relaunch, managed settings under `/etc/claude-code`, `policy-limits.json`, `remote-settings.json` (Claude Code writes it itself), a VM run's delete-and-relaunch takes a settings file the run branch commits as the new baseline (the stop message says to read the branch's commits first), and a `.claude.json` over 8 MiB (read as unparsable at both ends, so its env changes go unseen); a binary's `#!` line naming an interpreter other than the literal `/usr/bin/env`, and a symlink's middle folder, which the owner check doesn't follow; the starter `subagents.ts`, which starts its child `pi` by bare name; the launcher's fallback `/usr/local/bin/python3`, checked for `-x` only; `sandbox: none`. Claude Code takes the prefix as one path, not a command, and fails every call if it can't run it, so `agent_cc` makes sure the script is executable before each call. A matching `Bash` call that Claude Code denies itself, by its own permission rules, shows as its `permission_denied` event. It counts as refused the same way, three-refusal stop included. SSSF counts the prefix's refusal by its text, because Claude Code's stream gives it the same result as a command that printed it and exited 126. Forging one needs the prefix to miss a command the stream check matches. Both read the same command with Python `re`, so that takes a change in how Claude Code wraps a command, the shape above. `docs/open.md` in the SSSF hub watches for it. A `forbid` rule without `on_match: refuse` still stops the run on a match, denied or not.

A repo's own scripts can refuse a command before it starts, which `forbid` can't promise. Every agent's environment, Claude Code or pi, carries `SSSF_ADW_ID`, the run's id, and `SSSF_AGENT`, its roster name, and so does every command it runs. A recipe that must never run under an agent can check first:

```just
fh-stack:
    @[ -z "${SSSF_ADW_ID:-}" ] || { echo "Refusing: SSSF agents must not start pi. It bills .env's API keys."; exit 1; }
    pi --stack ...
```

The agent reads the refusal and carries on, and the run isn't stopped. An agent can unset the variable, so keep the `forbid` rule as the backstop.

These rules stop an agent's mistakes, not an agent set on getting past them. Agents run as the engineer's user, and the stream check reads what the coding agent writes to its stdout, which a command can write to as well: `printf '<event>' > /proc/$PPID/fd/1` adds a forged event to the stream, pi's or Claude Code's. SSSF reads only the running coding agent's own event types, so a forgery has to use those. A forged result can make a command that ran look refused, and a forged usage-limit error can end a run as `rate_limit_stop` instead of `rule_breach`. Two more limits. SSSF stops a call by killing the process tree it finds in one `ps` listing, so a process the agent forks between that listing and the kill is reparented and survives the stop; in run 361de0f2's review, a forbidden command's own shell that started 10 to 20 ms after its announcement outlived the stop. And bytes with no newline written to the harness's stdout join its next event line, which then fails to parse and is skipped, so a real announcement in it goes unchecked. Under `local_guard: agentsh`, agentsh's policy still denies the commands it lists. pi's loop skips a line that isn't a JSON object. It also skips a line it can't parse because of an integer past Python's 4,300-digit limit or nesting too deep, but only when the line doesn't start with `{`. pi's own events are objects, so a line that starts with `{` and is too deep or too long to read stops pi and ends the run with an error; a tool call whose arguments the model nests too deep is one such line. Under `local_guard: none`, a byte on pi's stdout that isn't valid UTF-8 stops pi and ends the run with an error, because SSSF reads the local pipe as text. A VM, `--sandbox`, is the boundary for an agent you don't trust.

The check reads shell commands only. A command another tool runs, such as a pi extension's own tool, isn't checked. A pattern matches text, so a loose one catches ordinary commands: `\bgit\b.*\bpush\b` also stops `git stash push` and `git log --grep push`. The push pattern above allows only git's own options between `git` and `push`. Test a pattern with `re.search` against the commands agents really run before you add it. What an agent may change is enforced by `writes` and `protected_files`. For files agents must not read, see [Secret files](#secret-files-secret_files-and-agent_env). The three-refusal stop described above applies to the repo's own rules.

## Running local agents under agentsh, `local_guard`

The run's `claude-config/` settings and global config are checked before each Claude Code call (see the settings-files paragraph under `agent_rules`).

With `local_guard: agentsh` in `repo.yaml`, every agent on the host runs as `agentsh wrap` under a policy SSSF generates from the repo's `secret_files`, `deny_exec` and `network_allow` settings. The base guards stay on, and agentsh is added around them, not swapped in. SSSF reads the setting once, when the run starts. A later edit reaches the next run only.

It's opt-in, and tested on Python repos with a Claude Code roster and on one TypeScript repo with Bun; a pi roster ran under it on 2026-11-14, in pi-agent-observability's run ef480069, the TypeScript repo with Bun. It needs `sandbox: none`, and an `x86_64` machine: on `aarch64` SSSF pins no agentsh build yet, so a host run refuses there and an OpenShell run is unaffected. A repo on `sandbox: openshell` keeps its chains, tickets and trials in a microVM, which `.env` and your home folder never enter, with a network closed except the model host and your `sandbox_allow` hosts, so agentsh adds nothing to those runs; the ADWs that take no `--sandbox`, and a run started with `--sandbox none`, run on the host under the text guard. The checkout's path, a worktree's path and your home folder may not hold any of `* ? [ ] { } \ $`. agentsh puts `${PROJECT_ROOT}` and `${HOME}` into its rules as raw text, where these are glob syntax, so a run refuses before any agent starts. uv, npm, bun and Corepack can read their config in the folders above the repo, for these names only: `uv.toml`, `pyproject.toml`, `.python-version`, `.python-versions`, `package.json` and `pnpm-workspace.yaml`, plus `~/.bunfig.toml`. The folders themselves can be opened and checked but not listed. `uv venv` works on a system Python in `/usr/bin`, and an existing venv on one of your uv-managed Pythons works too. Agents' caches live in `adws/adw_data/agent-cache/`, one per repo, used only by wrapped agents. SSSF sets `UV_CACHE_DIR`, `UV_PYTHON_INSTALL_DIR`, `UV_PYTHON_BIN_DIR`, `UV_TOOL_DIR`, `UV_TOOL_BIN_DIR`, `npm_config_cache`, `npm_config_userconfig`, `npm_config_init_module`, `BUN_INSTALL_CACHE_DIR`, `BUN_RUNTIME_TRANSPILER_CACHE_PATH`, `COREPACK_HOME`, `npm_config_store_dir`, `npm_config_cache_dir` and `CARGO_HOME` to point there, so a first install in a repo downloads again. Agents can't write `~/.cache/uv`, `~/.local/share/uv`, `~/.npm` or `~/.cargo` directly, and a hardlink from a cache refuses the next launch (see below). They read only the uv-managed Pythons and tools, and may link to a managed interpreter. npm reads its user config and `npm init`'s module from the agent cache, not `~/.npmrc` and `~/.npm-init.js`, so a registry setting or token in your `~/.npmrc` doesn't reach agents. It was denied before, too. Put a repo's registry settings in its own `.npmrc`, take tokens from the environment, and add the host to `network_allow`. It needs agentsh `0.20.6-dev.fork+f04de696`, the fork's commit `f04de696` on `export/ae304995`, which is the build SSSF pins. Earlier builds never read a policy's `unix_socket_rules` in ptrace mode, so the `agy` hook couldn't reach SSSF, let a bind through on any port an allow rule named, `0.0.0.0` included, fail `tar -x` on files in subfolders, let an agent read any file it could read outside the wrap through a namespace of its own, let it move a file it may not read into its workspace with `mv` and read it there, let it kill any process your user owns, the SSSF runner among them, let a DNS query carry data to a server the agent picked, let an agent list any folder it could open, and couldn't allow a venv on a uv-managed Python. The Claude Code and pi policies didn't change for this build, but the server config's pin line did, so install the build and run `just agentsh-install` together; a run refuses while either differs. After an SSSF update, reinstall with `just agentsh-install` and run the sudo lines it prints. Until you do, a run refuses, because the installed config and policies differ from what the checkout renders. `guard_for` renders one policy per coding agent in the roster, `sssf-<repo>-claude` and `sssf-<repo>-pi`, and the install writes each. Keep `local_guard: none` for a repo that needs any of what the earlier builds lacked.

Binds: under `local_guard: agentsh` an agent can't bind a TCP or UDP socket. No SSSF policy has a rule naming `bind`, and the build refuses a bind no rule allows (`default-deny-bind` in the trace). So a test that binds a server to a port fails inside an agent's shell. Not every listener is refused: `listen()` on a socket that was never bound makes the kernel bind it to `0.0.0.0` on a random port, and agentsh doesn't judge `listen`, so a program that skips `bind()` still listens on every interface. The checks SSSF runs itself (`quality.py`) aren't wrapped, so they still pass there. Claude Code and pi agents can't connect, bind or send to any Unix socket either, as before; the trace now names the rule `default-deny-unix`.

Install step, once per repo and again after those settings change:

1. Run `uv run --directory <hub> .claude/skills/sssf/scripts/agentsh_install.py --repo <project main checkout>`. The hub must be a clean checkout of the SSSF source on the host, at the skill version in the project's `stamp.json`. The script reads only `repo.yaml`, `sssf.config.yaml` and `stamp.json` from the project and runs nothing from it. It writes the policies and a merged server config into a fresh temp folder, shows a diff against `/etc/agentsh/`, or the whole file when nothing is installed, then prints the `sudo install` lines and `sudo systemctl restart agentsh`. The script also writes the event-store prune script and its two systemd units (see "The event store" below), and prints `sudo systemctl daemon-reload` and `sudo systemctl enable --now sssf-agentsh-prune.timer` before the restart. Read the diff. A new host or a missing `deny_exec` there is a change to look into. It always prints the restart line, "Nothing to install" included. It never runs sudo.
2. Stop every agent, then run those lines. `sudo install` follows a link, so an agent running during the install could swap a temp file for a link to a root-only file and get it copied to `/etc/agentsh/sssf.yaml` at mode 0644. The script prints the same warning.

**Claude Code agents under agentsh.** They don't use your Claude Code files:

- **Their own folder.** Each run's Claude Code agents run from their own config folder, `adws/adw_data/sessions/<adw_id>/claude-config/`, one per run, and a retry's `--resume` reuses it.
- **A token.** They sign in with a token from `claude setup-token`, read from `CLAUDE_CODE_OAUTH_TOKEN` in the launching shell, or else from `~/.config/sssf-sandbox/token.env` (`CLAUDE_CODE_OAUTH_TOKEN=<token>`, mode 600), the file `--sandbox` reads. A run with neither refuses before it starts. The token can only run inference, and it lasts about a year. Agents never get your sign-in's refresh token, and their Bash calls don't see the token.
- **What they can't touch.** They can't read or write `~/.claude` or `~/.claude.json`. They can read Claude Code's program in `~/.local/share/claude` but not change it, and SSSF sets `DISABLE_AUTOUPDATER=1` for them. `~/.local/state/claude`, for locks, and `~/.cache/claude-cli-nodejs`, for logs, stay writable.
- **Who can change the folder.** A run's agents, and those of the repo's other runs, can change that folder. Agents load it under `--safe-mode`, where a planted hook doesn't fire.
- **Runs under `local_guard: none`.** With the base guards alone, agents keep your sign-in and `~/.claude`.
- **Reinstall.** After this update, reinstall with `just agentsh-install` and run the sudo lines it prints. The pin line in the rendered config now names `BINARY`, `CONFIG`, `POLICY_DIR`, `SERVER`, `API` and the pinned hash, so until you reinstall, a run refuses as "differs".

**pi agents under agentsh.** They don't use `~/.pi/agent`:

- **Their own agent dir.** SSSF gives each run `~/.local/state/sssf-pi/<adw_id>`, with an empty `auth.json` and a copy of your `models.json`, both written before every call. The copy stays there between calls. Claude Code agents can't read the folder or move a folder above it. pi agents of any run can read and write it, as they could read your `models.json` before. You can delete the folder between runs.
- **What they can touch in `~/.pi`.** They can write nothing there and read only `~/.pi/agent/bin`. Your `settings.json`, global skills and global `AGENTS.md` don't reach them.
- **The sign-in.** For `openai` and `anthropic`, the agent gets a token from the host's `pi auth print-bearer-token`, in the environment only, never in a file. It lasts 35 minutes. With no host sign-in and no key in the environment, the call stops and names the provider. For another provider, a sign-in stored in pi stops the call, and a key goes in `.env`. `SSSF_PI_AUTH=subscription` still keeps API keys from the agent.
- **Discovery is off.** SSSF starts pi with `--no-extensions` everywhere: for the host's `pi --list-models` it also passes `--no-skills`, `--no-prompt-templates`, `--no-themes` and `--no-context-files`; for agents it passes `--no-extensions`, `--no-prompt-templates` and `--no-themes`. Skills and context files stay on for agents, because the project's `AGENTS.md`, `CLAUDE.md` and skills are the text a repo gives them, and pi has no flag for the agent dir's copies alone. Every pi SSSF starts on the host (the model list, `pi auth print-bearer-token`, `pi auth check`, the container's token broker) starts in `/`, never in the project, and the model list also gets `--no-approve`; so the host's pi reads no project `.pi/settings.json`, `.pi/` resource, `.agents/skills`, `AGENTS.md` or `CLAUDE.md`, and runs no migration on the project. Agents keep the repo as their `cwd` and get no `--no-approve`. `-e` extensions, including the refuse extension, still load. The agents' flags apply under every `local_guard` and in VMs too, so with `local_guard: none` a pi agent no longer loads your global pi extensions or pi's built-in ones; pass one with a roster's `extensions` to keep it. Every pi agent, and every starter subagent, also runs with `JITI_FS_CACHE=false`, so pi compiles each `-e` extension from its source on every start and never reads a compiled copy from `/tmp/jiti`, which any agent can write. It costs about 0.15 s per start for `sssf_rules.ts`; the host's own pi loads no extension, so it gets no `JITI_FS_CACHE`. Every pi SSSF starts, the host's four (the model list, `pi auth print-bearer-token`, `pi auth check`, the container's token broker) and the VM's `pi --version` check included, also runs with `NODE_DISABLE_COMPILE_CACHE=1`, because pi's bin turns on Node's compile cache and Node would read V8 code cache from `$TMPDIR/node-compile-cache`, which any agent can write. Any value of the variable keeps the cache off, so no value in your environment or `.env` turns it back on. Code already running in pi can still delete the variable and turn the cache on again, as a `NODE_OPTIONS` preload or an extension could, but such code needs no cache to run. The host's model list took a median 0.33 s with a warm cache and 0.38 s with it off (Node 24, under agentsh; the planner saw 0.35 s and 0.40 s). An agent's start loads more of pi and was not measured.
- **`shellCommandPrefix` in a VM (known limit).** pi 1.5.0 prepends `settings.shellCommandPrefix` to every bash command inside the tool's `execute` (`dist/core/tools/bash.js:173`, wired at `agent-session.js:2983-2992`), after SSSF's `tool_call` handler has judged `input.command` alone. In a VM pi's agent dir is the user's own `~/.pi/agent`, which agents can write, so one agent can set it and every later pi agent runs it unchecked. No code closes it.
- **What `--no-extensions` leaves running.** pi still resolves the `packages` in `settings.json` and installs a missing one with `npmCommand`. For the host's `pi --list-models` that is your own `~/.pi/agent/settings.json`, which agents can no longer write. For a wrapped agent it is the `settings.json` in its agent dir, which pi agents can write, so a command there runs in later wrapped agents, inside the wrap. The same goes for the agent dir's `bin`.
- **What a pi agent can leave for the next one.** Skills and context files stay on, so a `skills/` folder, `AGENTS.md` or `CLAUDE.md` in an agent dir is loaded by later wrapped pi agents. Any run's pi agent can write them.
- **A broken agent dir.** If something that isn't a file sits at the agent dir's `auth.json` or `models.json`, the call stops and names it.
- **Reinstall.** The pi policy changed, so rerun `just agentsh-install` and the sudo lines it prints.

**`agy` agents under agentsh.** The generator renders `sssf-<repo>-agy` for Google's Antigravity CLI, and a roster can select it with `coding_agent: agy`. Each `agy` call checks the pinned binary and the sign-in first; `just agy-install` and `just agy-login` set them up (see "Antigravity" below).

- **Three folders.** `~/.sssf/agy` is the agent's profile (its `HOME`, with the sign-in), `~/.sssf/agy-calls/<session id>/` holds a call's `hook.sock` only, and `~/.sssf/agy-bin/` holds the binary (`<version>/`) and the relay (`hook/agy_hook.py`).
- **What it can write.** The profile's `.gemini/antigravity-cli/` and `.config/antigravity/` (its runtime state) and the workspace. Nothing in a call folder. It can't write the profile's `.gemini/config`, apart from files named `.env.example` or `.env.sample`, which `sssf-env-examples` lets an agent write anywhere because that allow comes before `sssf-agent-config` (`agy` loads neither name). It can't write the profile's `settings.json`, `bin/` or `builtin/`, the relay, the binary, or the workspace's `.agents/`. It reads its own profile, the calls folder and the binary.
- **The hook.** `agy` runs `agy_hook.py` (a standard-library relay, started as `/usr/bin/python3 -I`) before each tool call. The relay sends the call to a judge in SSSF's own process, over the call's `hook.sock`, and prints the verdict. The judge (`agy_guard.py`) uses the repo's stop rules and refuse rules for commands, the secret-file list for reads, and `permissions.permitted` for writes, and denies every tool name and argument shape it doesn't know. The relay denies on every path where it has no verdict. A command is judged whole, since nothing in an `agy` command line is SSSF's wrapper. A command line over 4096 characters is denied before any rule runs, with a reason that tells the agent to write a file with `write_file` and run that. It counts toward the three-refusal stop like any other deny. A file path at or under `/proc` or `/dev`, or through a link to there, is denied. The judge serves at most 16 connections at once, each for at most five seconds, and denies past that. Three things follow:
  - A write or edit must have exactly these keys: `Path`, and optionally `Content`, `Overwrite` (a boolean) and `toolSummary`. That is the shape the spike's write requests and the smoke run of 2026-12-14 showed. A write in another shape (an edit with old and new text, most likely) is denied until the shape is recorded.
  - `read_url` and `execute_url` are denied for every agent, `WebFetch` in its `tools` or not, until their arguments are recorded.
  - `grep`, `find` and `ls` in a roster map to no `agy` tool, so an `agy` agent searches through `run_command`.
- **The socket rule.** The policy has a `unix_socket_rules` section: a connect to `<home>/.sssf/agy-calls/*/hook.sock` is allowed, every other connect and `sendto` is denied, and nothing may touch `/run/agentsh`. The allow names the absolute path, settled when the policy is rendered, because agentsh fills in `${HOME}` in file and network rules only. The file rules name the real home folder the same way, as a literal glob-escaped path, because agentsh fills `${HOME}` from the wrapped process's environment, where `agy`'s `HOME` is its profile: left to agentsh, `${HOME}/.sssf/agy` would name `<home>/.sssf/agy/.sssf/agy`. The rendered `agy` policy holds no `${HOME}`, and `${PROJECT_ROOT}` stays. A relative home, or one with a `..` component, refuses the whole `agy` policy. The build reads these rules in ptrace mode. Only an explicit allow passes, and an operation no rule names is denied as `default-deny-unix`. The handler refuses a path with `..` or a relative path and cleans the rest before matching, so SSSF renders the glob in clean form, and normalises a home folder written with a trailing `/`, `//` or `/./`. A home folder with a `..` component refuses the `agy` policy, because the cleaned path can name a different folder than the kernel reaches through a link.
- **Hosts.** Six Google hosts, by name: `daily-cloudcode-pa.googleapis.com`, `aicode.googleapis.com`, `www.googleapis.com`, `lh3.googleusercontent.com`, `oauth2.googleapis.com` and `accounts.google.com`, plus the registries and the repo's `network_allow`.
- **Known limits.** The judge matches a repo's `forbid` patterns in SSSF's own process, and a match can't be interrupted, so a slow one stops the driver's timers while `agy`'s 10-second hook timeout runs. The 4096-character cap bounds the documented push pattern: the worst line found, `"eval 'git" + " -git" * 817 + " '"` (4,096 characters), judges in 0.57 s on an idle machine. A pattern a project writes itself can still be slow on a line under the cap and stall the driver, and up to 16 connections to the judge can each send one (`docs/open.md`). The judge matches one command line at a time, so a flood of at-cap lines gives the driver's timers and its wait for a verdict the GIL after each match (0.57 s for that line) instead of leaving them one waiter among seventeen; a connection queued behind the flood can wait long enough that the relay gives up and denies it. The answer to a permission request uses the same judge on the driver's main thread, and the judge's lock isn't fair, so that answer waits at most 0.5 s for its turn: when the judge is still busy, the driver answers Reject without judging, `agy` reports the call failed, and the reject is counted like any other refusal. An agent that floods the judge gets its own commands, writes and edits rejected, and the third reject stops the run. The same cap bounds the stop-rule check that follows a deny: the repo's stop rules (`forbid` rules without `on_match: refuse`) search a denied call's command line only when it is at most 4096 characters. A longer line was denied before it ran, so it is counted like any other deny, and its `rule_refused` row has `over_cap: true`. Rules with `on_match: refuse` are not searched there. A project that copied the earlier push pattern (`...(\s+-[cC]\s+\S+|\s+--?[\w-]+(=\S+)?)*...`) should replace it with the one above: 24 flags made the earlier one take half a minute. The runtime state is writable by the agent's own commands. A hard link at an allowed path gets round a write-deny, since agentsh judges by path; a hard link made to the relay during a call, and written through, would run the agent's bytes as the hook for the rest of the session (`agy_guard.check_hook` detects it afterwards). Any process in the wrap can connect to a call's `hook.sock`, so it can ask the judge and add records that `agy` never made. A hook that fails makes `agy` go on without it, and reads and web searches then meet only agentsh. Whether a rename is judged at its destination is what `just agy-smoke`'s two rename rows record. A symlink swapped between the verdict and the write gets past the judge, as it would any judge that runs before the tool; run 3b's `.agents/` snapshot and rollback are what catch it. The permissions `ask` list holds `edit_file(*)`, so an edit behind a failed hook still sends a permission request; whether `agy` accepts that pattern is untested: `just agy-smoke` doesn't check it (`docs/open.md`). A policy rendered for one home doesn't fit another user's: the installed `agy` policy is per user. The smoke policy's literal rules name a folder that doesn't exist, and the real work folder is covered only by the `${PROJECT_ROOT}` rules; a process outside agentsh can still swap the work folder between a check and the git command after it. In the smoke test only (a run's git-directory check puts a changed `commondir` back and stops): an agent can plant git config through `.git/commondir` in the smoke repo, and there only the delete and the message stand between that config and the engineer's own git. A process still running during the delete can undo the mode fix or make a new `.git`. The lock on a leftover is a mode on a folder the agent's user owns, so a process still running can set it back, and root isn't stopped by it. A tree both deeper and wider than the process's open-file limit is not fully unlocked by the script (it holds one descriptor for each folder on the way down that still has entries to visit), and is left locked for the printed command; that command names `/usr/bin` and `/bin`, so on a machine with `find` or `chmod` elsewhere it fails without changing anything. A folder the agent moved elsewhere is not found.
- **Reinstall.** The `agy` policy's text changed (it names the real home folder): a repo with an installed `sssf-<repo>-agy`, and the smoke repo's `sssf-smoke-repo-agy`, need a reinstall. `just agy-smoke` prints the diff and the `sudo` lines on its next run. The Claude Code and pi policies didn't change. `just agy-smoke` needs its own policy, `sssf-smoke-repo-agy`, installed once: it prints the sudo lines the first time, with a diff of each file against `/etc/agentsh/` and the stop-every-agent warning. The files are rendered from the hub into a 0700 folder `~/.sssf/agy-smoke/policy-<stamp>-<hex>/`, never `/tmp`. No reinstall for the per-run work folder: the smoke policy's text is the same.

A run refuses to start, with a message, when:

- the service isn't active;
- the binary isn't the pinned build (the pin line in the rendered config names `BINARY`, `CONFIG`, `POLICY_DIR`, `SERVER`, `API` and the sha256 for this machine, so an edit to any of them in the checkout refuses as "differs"). The pin is chosen by `uname -m` (`agentsh_guard.pinned_sha256()`): `x86_64` `4a47b236eb7b02558c081bd9222657d8a8c7bea57518198ec924ce64ccc3ab00`; `aarch64` refuses with "SSSF pins no aarch64 agentsh build" until a working arm64 build is pinned (the one built on 2026-12-15 is held back), and any other machine refuses. An `x86_64` install needs no reinstall after this update, since the rendered config's bytes are unchanged;
- `BINARY` or `CONFIG` is a link. The install writes root-owned files there, never links;
- the installed config differs from what the checkout renders, apart from `policies.allowed`, where other repos' names may sit;
- an installed policy differs from the generated one;
- the service started before the binary or the config last changed, or its start time can't be read. The message gives `sudo systemctl restart agentsh`. The check counts whole seconds, so a restart in the same second as the install refuses once, and a second restart clears it;
- the checkout's or worktree's path, or your home folder, holds a glob character (see above);
- a link or a file is at the agent cache's path;
- a regular file in the workspace or the git common dir has a hard link outside them (see below), or a folder there can't be read, has a path of PATH_MAX or more, or stops being a folder during the check;
- SSSF can't render a config template; or
- the directory isn't a git checkout.

The run also reads `/var/lib/sssf-agentsh-prune/status.json`, and adds a trace note, without refusing, when the file is missing, the last prune is more than 3 hours old, or the store and audit log together reach 15 GB. That note gives each size it has. When the audit log is the bigger part, its advice is for the rotated `audit.jsonl.<N>` files. Otherwise it's to move `events.db` aside. Each note says what to run. Before the agent starts, the notes are printed to the run's console, in yellow and prefixed `agentsh:`, and traced as warnings in the phase's log. They are also kept in the end-of-call `agentsh_denials` event. They never refuse. Only SSSF's guard sends these notes and the end-of-call event: a line in the agent's own output whose `type` starts `agentsh_` is dropped before SSSF's checks and console see it, in every mode. The raw output log still keeps it.

The two "differs" refusals name `git status adws/` and `git diff adws/` first, then the hub install. A denied exec counts toward the three-refusal stop like a text refusal. Denied file and network access goes to the trace with its path and never counts; a denied Unix socket shows the socket's path, or `@name` for an abstract one. The wrap sets `JUST_NO_DOTENV=true`, so `just` recipes under `set dotenv-load` or the template's `set dotenv-command` don't load a `.env` the policy denies and fail on it. Three denials end the call as a breach even when it was leaving by another stop, such as a rate-limit stop. Below three, the other stop stands.

SSSF polls a session's events by session id alone and keeps the `ptrace_execve` denials. When agentsh's store can't keep up, agentsh drops events ("sqlite: event channel full"). A dropped denial isn't counted toward `MAX_REFUSALS`, though agentsh still enforces it.

- **Poll figures.** Each call's `agentsh_denials` event records `polls`, `pages` and `slowest_poll_seconds`, the slowest single poll request, failed ones included. A slowest poll over 1 s adds a note naming the time and the 5 s limit, a sign the store is growing.
- **Drop figures.** The same event records `drops`, the journal read's counts by event type, such as `{"ptrace_file": 12, "ptrace_execve": 1}`: the numbers the drop notes give, as a floor. `{}` means the journal was read and had no drop lines for the call. `null` means it wasn't counted: the read failed (a note says why) or the call has no start time. Like the notes, `drops` is advice and never refuses or stops a call.
- **The journal read.** At the end of each call, SSSF runs `journalctl -u agentsh` for the call's window as your user, with a 10 s timeout. It counts "event channel full" lines by event type and adds a note giving the counts as "at least". journald's rate limit can suppress lines, so the real number can be higher. Drops are counted for the whole service, so concurrent runs share them.
- **A dropped `ptrace_execve`** gets its own note: a denied exec may have gone uncounted toward the three-refusal stop, though agentsh enforced it.
- **When the read fails**, a note says so. That covers a journal your user can't read (not in `adm` or `systemd-journal`, or a runner itself inside a wrap), a timeout, and a failed `journalctl`. None of these refuse or stop.
- **The journal window can miss lines.** The read covers whole seconds, from the second the wrap started to the second after the call ends, and runs once, as the call closes. A line journald delivers late, or one agentsh logs after the read, isn't counted.
- **A drop line can be faked.** The read counts every line under the `agentsh` unit, and such a line can carry text the agent chose, such as a command's arguments. A line with "event channel full" and a `type=` value adds a count, and its type, any lowercase name of up to 64 letters, digits or underscores, is printed in the note. A faked `type=ptrace_execve` adds the dropped-exec note too.

The drop counts and their notes are advice. They never refuse or stop a call.

**The event store.** agentsh keeps every event in `/var/lib/agentsh/events.db` and has no retention setting for it. The install adds a root timer, `sssf-agentsh-prune.timer`. Every 10 minutes it checks whether a prune is due, and one is due once the last is at least 50 minutes old (an hour less one timer period, so a check that lands a second early still prunes); prunes come every 50 or 60 minutes. A due prune skips when the service lists a live session or doesn't answer, and tries again 10 minutes later. A session counts as live unless agentsh started it more than 2 hours ago and it has no event in the store from the last 2 hours; a stale one, such as one a cut-short `agentsh wrap` left, holds nothing the prune would delete that a read still needs. Otherwise it deletes events older than 2 hours, in batches of 5,000 rows, and runs `ANALYZE` once a week. It then deletes each rotated audit file, `audit.jsonl.1` and so on, last modified more than 2 hours ago; it never deletes the live `audit.jsonl`, a link or any other name, and it skips the same way the store does. It opens the audit folder without following a link at the folder itself (see the limits below for a link above it). If `/var/lib/agentsh` is a link, or missing, it deletes nothing, records the error in the status file, `audit_bytes` is empty, and the service exits 1. It writes `/var/lib/sssf-agentsh-prune/status.json`, which anyone can read. The file holds the store's size in bytes, the audit log's (`audit_bytes`, the live log and its rotated files together), the times of the last prune, the last `ANALYZE` and the last check, the rows deleted, and why the last attempt was skipped. It holds no event content. Deleting doesn't shrink the file: freed pages are reused, so it levels off at about 2 hours of events, plus up to an hour before the next prune. The hub measured 1.4 GB an hour two hours after the rollout, and 3.3 GB an hour with chains running back to back on 2026-11-11 (4.58 GB at 14:50 and 5.95 GB at 15:29 after a 13:26 reset), so the store levels off at about 2.8 to 4.2 GB, and 6.6 to 9.9 GB at that peak. Guard runs whose agents run the whole suite under ptrace write far more. On 2026-11-16 the hub's store was 17.2 GB a day after a reset, with the prune deleting rows every hour. At that size agentsh answered polls in up to 5 seconds, then stopped answering: three polls failed in a row and SSSF stopped a build, with a message suggesting a reinstall though the install was fine. Moving the store aside fixed it. So treat the 15 GB note as a reset before the next run. It doesn't stop the run it prints in. On 2026-11-18, about 3 hours after a reset and with two guard runs in that time, the store was 2.4 GB and the audit log 1.1 GB. One builder call logged 20,002 network denials, and the slowest poll of any call was 0.49 s. Nothing reads an event after its call ends; the longest call measured, a 31-minute review, fits well inside 2 hours. agentsh also writes every event to `/var/lib/agentsh/audit.jsonl` and rotates it by size only: the config sets `audit.rotation.max_size_mb: 200` and `max_backups: 5`, so the log is at most six files of about 200 MB, 1.2 GB. Its rate hasn't been measured on the hub yet; the cap holds it to 1.2 GB whatever the rate, and the prune keeps at most 2 hours of rotated files. agentsh's `max_age_days` and `compress` settings do nothing in this build. The 15 GB note counts the store and the audit files together. At the measured peak the two settle at about 11 GB, so the note means the prune isn't keeping up (a session held open, or a store that grew under the old 6-hour setting and hasn't been reclaimed: deleting rows doesn't shrink the file). The prune never runs `VACUUM`: agentsh drops a batch of events whose write meets a lock, and a run lists no session between its agent calls. To reclaim space, with no run going: stop the service, move `events.db` and its `-wal` and `-shm` files aside, start the service, and delete them once a run works. When the audit log is the bigger part, the space is in the rotated files. A prune deletes each one once it is more than 2 hours old, but skips while the service lists a session. To free it sooner, with no run going, run `sudo find /var/lib/agentsh -maxdepth 1 -type f -regex '.*/audit\.jsonl\.[0-9]+' -delete`, which deletes the same names the prune does and leaves the live `audit.jsonl`. Chains that keep a session open at every check prune nothing until they pause. A session left open holds the prune off for 2 hours after its last event. The stale-prune warning shows either one. The config sets `audit.storage.channel_size: 16384` and `batch_size: 256`, four times agentsh's defaults (4,096 and 64). A full channel holds an estimated 32 MB of events. A bigger channel makes drops rarer and can't rule them out. The prune service exits 1 when it records an error, so `systemctl --failed` lists `sssf-agentsh-prune.service`; a skip exits 0.

Limits that remain:

- a copied binary under a new name;
- a process that detaches from the run;
- quality checks, which run outside the wrap;
- the main checkout's `.claude/` secrets on a `--worktree` run;
- an `argv[0]` holding a space;
- a session a signal leaves open;
- the window between the printed lines and your sudo, when a running agent can swap the temp files;
- a diff that only helps if it's read;
- a surviving edit to other `adws/` code, which can change what the next run does. The `writes` check puts such an edit back after each phase;
- a link made by a process outside the wrap while an agent runs, which the next launch refuses;
- bun has no environment setting for its install backend, so a `bun install` without `--backend=copyfile` in `worktree_setup` or a check still links to `~/.bun/install/cache`, and the next launch refuses;
- a path of PATH_MAX (4,096 bytes on Linux) or more in the workspace or the git common dir. The walk can't read what's in it, so the launch refuses, names the path's length in bytes and its first 200 characters and says to remove it;
- a process that unlinks a file during the walk can hide that file's outside link, and one that swaps a folder for a link while the walk reads it can do the same. Only a process acting during the walk can, such as an agent of another run in a worktree under the checkout;
- temp folders aren't walked, and neither are `sessions/` and `agent-cache/` under an absolute `data_dir` outside the repo on a plain run, or under the main checkout on a `--worktree` run. A link there to a cache, made outside the wrap, isn't refused;
- a clone made with `--shared` or `--reference` reads another repo's objects through `objects/info/alternates`. That isn't a hardlink, so the walk can't see it. Make the install clone with `git clone --no-local` and neither flag.

**Hard links outside the workspace.** agentsh judges a file operation by its path, so a write to a workspace file that has a second link in `~/.cache/uv`, `~/.bun/install/cache` or another clone's `.git` changes that copy too, and it then runs, outside the wrap, in your other projects. At every launch SSSF walks the workspace and the git common dir, follows no link and skips nothing, and refuses while a regular file there has more links than the walk found inside those two trees. Cost: the walk's time grows with the number of entries in the workspace and the git common dir, old session folders included, at one `lstat` per entry and about 0.5 to 1.2 s per 100,000 entries. On 2026-11-11 the hub held 725,510 entries, 709,880 of them under `adws/adw_data/sessions/`, which is several seconds per launch; archiving old session folders, by moving them out of the workspace, cuts it. To rebuild: `UV_LINK_MODE=copy uv sync --reinstall` for a uv venv; `rm -rf node_modules && bun install --backend=copyfile` for `node_modules`; `git clone --no-local` for a clone that shares git objects. One-time steps for the hub and sssf-sandbox: first remove the folders the walk refuses, meaning folders it can't read and paths of PATH_MAX or more. Run both commands from the repo root as yourself, not with sudo. Folders the walk can't read: ``find "$(pwd -P)" "$(git rev-parse --path-format=absolute --git-common-dir)" -type d \( ! -readable -o \( ! -executable ! -empty \) \) -print 2>/dev/null | sort -u``. Paths too long for the check: ``find "$(pwd -P)" "$(git rev-parse --path-format=absolute --git-common-dir)" -print0 2>/dev/null | tr '\n\0' '?\n' | LC_ALL=C awk 'length >= 4096 { print substr($0, 1, 200) }' | sort -u``. `-readable` and `-executable` ask the kernel, through access(2), what you may do, as the walk's `scandir` and `lstat` find out, so they catch a folder another user owns or an ACL closes, and not only the mode bits. The walk refuses a folder it can't list, and a folder it can list but not search when it holds anything, since it has to `lstat` each entry. An empty folder it can list but not search passes, so `! -empty` leaves it out. The walk covers the workspace and the git common dir, and `pwd -P` gives the resolved root that the walk passes. `tr` keeps a newline in a name from splitting a path, and changes no byte count. `LC_ALL=C` makes `awk` count bytes, as `ENAMETOOLONG` does (GNU `find` walks paths past PATH_MAX, and the absolute path is what counts). Run both, and remove what they list. Look before you remove, then remove each with `chmod -R u+rwx <folder> && rm -rf <folder>`, picking the session folder that holds it. Then rebuild sssf-sandbox's `.venv`, rebuild both repos' `.claude/skills/sssf/apps/visualizer/node_modules`, and make `~/github/sssf-install` a `git clone --no-local`. Under agentsh, `worktree_setup`, quality checks, plan checks and `just rebase`'s setup get `UV_LINK_MODE=copy` and `npm_config_package_import_method=copy`; the cache folders stay yours. bun has no such setting, so write `bun install --backend=copyfile` in `worktree_setup` and checks. Wrapped agents get the same two settings with their own cache. Agents may still hardlink between workspace files; the check allows those. If you'd rather not, set `local_guard: none`.

The install refuses to run from a copy of the skill inside the project it installs for, so the SSSF hub installs its own policy from a separate clone of itself. See `docs/designs/agentsh-local-sandbox.md` in the SSSF hub.

More known limits, each with what still applies:

- The verdict code (`permissions.py`, `gates.py`, `agent_cc.py`, `agent_pi.py`) imports only guard modules, pinned by `tests/test_guard_imports.py`. That test's rebinding tripwire catches a direct assignment to an attribute of a guard module or of a name imported from one, `setattr` and `delattr` on them, a `sys.modules[...] = ...` assignment for a guard module, and `importlib.reload` of one. It does not catch an alias (`p = permissions; p.enforce = ...`), `sys.modules['adw_modules.permissions'].enforce = ...`, `permissions.__dict__['enforce'] = ...` or `vars(permissions)[...] = ...`, `object.__setattr__(...)`, `.__dict__.update(...)`, a `for` or `with` target, or a call to `sandbox.use` or `guard_run.use` at import. A non-guard `adw_modules` file still runs in the ADW process and can also change the guard through `exec`, `eval`, `getattr`/`__dict__` with a computed name, `gc` or `ctypes`, or an `importlib` import by a built string.
- `agentsh_guard.py`'s non-guard imports are `data_types` (`LocalGuard`, `Policy`), `utils` (`COPY_MODES`, `git_location_env`), and, inside one function, `worktree`. It no longer imports `sandbox`: it reads `LOCAL`, `Local` and `SandboxFailed` from `guard_run`. `sandbox_openshell.py` still imports `sandbox_remote`, `session_files` and `utils` (`git_location_env`), and reads `SandboxFailed` from `guard_run`.
- The callers that hand the guard its config, request and sandbox are not guard code. `agents.py` builds each `AgentRequest` from `data_types`, so a subclass of `AgentRequest` planted in `data_types.py` can empty `refuse_rules` and `secret_files` before the guard sees them. `agentsh_guard.py` takes `LocalGuard` from `data_types`, so a planted `LocalGuard` can force agentsh off. `session.py` picks the sandbox with `sandbox.use`, and any non-guard module can call it.
- The runner check: under `local_guard: agentsh`, `agentsh_guard.start` refuses to start an agent when the run's tree is a local runner other than `guard_run.LOCAL`, such as a second `Local` and `LOCAL` made in `sandbox.py`. A VM tree starts as before. A runner class that is not a `guard_run.Local` subclass, installed with `use`, is not refused: that is the `sandbox.use` hole above. `tests/test_guard_import_plants.py` checks the launch for both harnesses.
- `python-dotenv` and `pyyaml` are trusted as installed. In projects `adws/` is protected for every agent, so this matters for hub feature runs.

- The host's commit check still costs time in proportion to the paths a VM sends: no cap on paths per commit or on a path's total length. A plain `run` of `git commit`, not `Remote.commit`, keeps the early return for a commit that doesn't land. A VM that answers `git rev-parse HEAD` falsely gets the bundle that follows judged. A `git commit --dry-run`, or any `git commit` that exits 0 without making a commit, through `Remote.commit` stops the run.

- Once an agent stages anything inside your untracked nested repo, git lists your other files there as untracked, and the rollback deletes them. Open on `main` too; see `docs/open.md`.
- When the index half of the snapshot fails (`python3` missing, no temp folder outside the tree, or git can't read a tree of `HEAD` the cached diff needs, such as a deleted tree object of a folder the agent staged in), the run stops with `GitFailed` and the agent's other writes are kept as written, not rolled back. Left open for your decision; fixing it means rolling back what `diff HEAD` found before raising.
- A planner that points the index's cache-tree at a tree it wrote, or leaves the index unsorted, can still have the plan commit take a path it may not write. The commit check refuses that commit (`judge_commits` reads the commit's own tree against its parent, never the index), puts the branch back and keeps the tree. What stays is the local read's limits: an object the agent wrote in the object store that serves other content under an id, a planted hook the chain's own `git commit` runs before the check, and an agent that kills the chain first.
- A link whose target ends in a newline is read without it, so an agent's staged link to the same target without the newline isn't seen. It needs such a link in `HEAD`.
- `GIT_CONFIG_COUNT` with an alias, and `git send-pack`, reach exec without the word `push` where the rule looks. The network rules refuse GitHub.
- Any alias value naming `push`, in any case, is denied, such as `git -c 'alias.p=!f(){ git push; }; f' p`. The alias pattern's `.*push` also reaches past the alias value into later arguments. So an alias whose value only mentions push, such as `git -c alias.ci='commit -m push' ci`, is denied. So is a command after an alias option that names push anywhere, such as `git -c alias.st=status log --grep=push`. It fails closed, and each denial counts toward the three-refusal stop.
- The alias pattern reads the text, so it misses a quoted or escaped alias value that git joins before running it, such as `git -c 'alias.p=pu"sh"' p`. It also misses a verb git autocorrects with `help.autocorrect`, such as `git -c help.autocorrect=immediate puhs`, and an alias in a repo-local config the agent owns, such as `git -C /tmp/r p`. The network rules refuse GitHub.
- `mv .git .git2`, an edit and a move back, on a run without `--worktree`. The after-call guard undoes it.
- A `git -C` path, or any option value, holding `push` as a separate word after a space is denied. It fails closed.
- A stop with the run out of file descriptors, where neither `ps` nor `/proc` can be read, kills only the wrap. It has no parent-death signal, so the agent can run on until it exits.
- `git -c include.path=<file> p`, `git --config-env=alias.p=VAR p`, `GIT_CONFIG_GLOBAL=<file> git p` and `/usr/lib/git-core/git-push` also reach exec without the word where the rule looks. The network rules refuse GitHub.
- An `argv[0]` holding a newline or a tab gets past `sssf-no-push`, as one holding a space does. The network rules refuse GitHub.
- A multi-line commit message or `--grep` value naming `push` as its own word, after a leading option such as `git -C /x commit -m`, is denied. It fails closed, but each denial counts toward the three-refusal stop, so an agent retrying that message can end its run.
- A link's target is judged as the file it leads to, resolved from the link's folder through any links on the way, so a relative link in an allowed place works, as do `uv venv` and the links in npm's `node_modules/.bin`. A target that passes through `/proc` or `/dev/fd`, or holds `..` after a folder that doesn't exist, is denied. It fails closed. `worktree_setup` runs outside the wrap and isn't affected. Each denial counts as a file denial, not a refusal.
- A link is judged when it's made. A link moved later, or a folder on its path swapped for a link, can lead somewhere else. That matters only to a tool that follows it outside the wrap, such as your own editor or host git, since every read inside the wrap is judged at the file it reaches.
- On a folder that ignores case, such as `/mnt/c` under WSL, `.SSH` reaches `.ssh`, and a rule naming `.ssh` misses it.
- Under the wrap, a tool that needs a namespace gets `EPERM`: `unshare` and `clone` that ask for one, `setns`, `mount` and the new mount API, `chroot` and `pivot_root` are refused in every traced process. That stops bubblewrap, Chrome's and Electron's sandboxes and rootless podman. `clone3` gets `ENOSYS`, which glibc answers by falling back to `clone`, so threads and forks work as before. Claude Code and pi don't use a namespace in SSSF's runs.
- An agent may signal only processes in its own session. agentsh checks a signal before the kernel delivers it, so if the target exits and its pid is reused in between, the new process can be reached when your user may signal it. agentsh can't name signal 64 in a rule, so a program's signal 64, even to its own processes, is refused. A refused signal goes to the trace as a denial and doesn't count toward the three-refusal stop.
- The listed config files above the workspace are readable, so an index URL token in `uv.toml` or `pyproject.toml`, or a registry token in `~/.bunfig.toml`, reaches the agent. On a `--worktree` run that includes the main checkout's own `pyproject.toml` and `package.json`.
- A fresh venv needs a Python in `/usr/bin` that fits the repo's `requires-python`. Under the wrap, uv can't download a Python. An existing venv on one of your managed Pythons works. An existing `.venv`, or one `worktree_setup` makes, still works. Otherwise install the version into the repo's agent cache yourself, outside the wrap, from the main checkout: `F="$(git rev-parse --show-toplevel)/adws/adw_data/agent-cache"`, then `UV_PYTHON_INSTALL_DIR="$F/uv-python" UV_PYTHON_BIN_DIR="$F/bin" uv python install --no-bin 3.13`. `--no-bin` and `UV_PYTHON_BIN_DIR` keep uv from adding a `python3.x` to `~/.local/bin`. Agents may edit the Python this installs, so only wrapped agents' venvs and the workspace venvs quality checks run may use it. Never put `$F/bin` on your PATH, point your own uv at `$F/uv-python`, or base a venv of your own on it.
- An absolute link may point into a system folder only in `/usr/bin` or `/bin`, or at a uv-managed interpreter, `~/.local/share/uv/python/*/bin/python3.*`, so a Python under `/usr/local` or `/opt` can't be a venv's base. agentsh judges a link's own path and its target apart, so no agent can make a link inside your uv tree.
- Under agentsh an agent can list `/`, `/home`, its workspace, and on a plain run `adws/adw_data`, which is in the workspace. It can't list your home folder or `~/github`. Your other repos' names and files still reach it other ways. `/proc/<pid>/cwd` and `cmdline` show the folders your other processes run in. `stat` still says whether a name exists, and `inotify` and `fanotify` events can show names that change in a watched folder.
- One repo's wrapped runs share one agent cache, so one run's agent can plant a package that another run of the same repo installs.
- An agent can replace its workspace root with an absolute link to a folder it made. Host git, run in the workspace, would follow it. The after-call guard's swapped-directory check is expected to stop the run, but this hasn't been run under the service.
- On a `--worktree` run, agents may read and write the main checkout's `<data_dir>/sessions/`, which holds every run's handoff folder, and Claude Code agents may read `adws/adw_modules/sssf_refuse.py`. Secret files and git config stay denied inside the sessions folder. SSSF's own writes there never follow a link. It writes each file to a temp file in the same folder and renames it over the target, opens logs so a link, hard link or FIFO at the path is replaced, and replaces a link in place of a folder. This holds on plain runs too. On a plain run the data folder is in the workspace, so an agent that swaps `adws/adw_data` or a folder above it for a link still moves where SSSF writes, as before.
- Before each wrapped agent starts, SSSF makes `adws/adw_data/agent-cache` with a `mkdir` that doesn't follow a link at its path. If a link or a file is there, the launch refuses and SSSF leaves it in place for you to look at. On a plain run, a swap of `adws/adw_data` or a folder above it still moves the cache, as the line above says. SSSF makes the session folder's subfolders by path, so a folder link an agent put there is followed, and an empty folder can appear at its target. No file is written or deleted there. SSSF's reads under the session folder, such as `agent_map.json`, `plan.md` and the Claude Code cost ledger, follow links too. Both hold on plain runs and on `main` before the agentsh wrap.
- On a remote VM run, handoff files come back with the host's default mode, not their mode in the VM, and links in the handoff folder aren't copied back. A handoff script loses its execute bit, so run it with `sh x.sh`.
- An agent can write `.env.example` and `.env.sample` anywhere, outside its workspace too, because their allow sits ahead of every deny, as before.
- A denied exec names its command from argv when the event has no `command`, shortened to about 160 characters.
- An agent's edit to the project's `agentsh_sssf.yaml`, `agentsh_guard.py`'s pin constants or other `adws/` code never reaches the install, which renders from the hub. The next run refuses with the "differs" message. Discard the change, and don't reinstall. The `writes` check puts an edit to `adws/adw_modules/` back after each phase, and the running process doesn't reread it. A surviving edit to `adws/` code other than the pinned constants can change what the next run does.
- The install's version check reads the project's `stamp.json`, which an agent can edit, so it catches only an honest mismatch. A one-character `skill` value matches any hub version that starts with it. The diff before the sudo lines is the check that counts, so read it.
- `install.py --update` removes SSSF files a newer skill retired, going by `stamp.json`. An agent that forges a record there can have it delete a real `adws/adw_*.py` or `adws/adw_modules/` file, which it could delete directly anyway. Never anything outside those, a link's target, or a path with `..`. A forged record whose `sha256` matches a file the engineer customized, such as `quality.py`, makes `--update` overwrite that file with the template, as if it were untouched. A forged key under `container/` makes `--update` add the container templates the repo never asked for. A file already there that differs goes to review, marked `!`, and isn't overwritten. Run `git status` after an update.
- `install.py --update` checks every `stamp.json` record before it writes anything. A record with a null byte or non-UTF-8 key, a missing or non-hex `sha256`, a missing `source`, or a roster record that names no starter roster, makes it refuse with nothing written and name the record. So does a `stamp.json` that can't be read, isn't JSON, is nested too deeply to save, or has no `files` object. Restore it with `git checkout -- adws/adw_sssf_config/stamp.json`, check `git log` on it, and run the update again.
- A small `stamp.json` nested a few thousand levels deep can still stop `install.py --update`. Saving with `indent=2` writes about 2n² spaces for a value n deep, so the check can run out of memory before any write, or a 20 KB stamp can save as 200 MB. Restore it with `git checkout` as above.
- On a terminal that isn't UTF-8, a non-ASCII record key makes `--update` stop with a traceback after it saves the stamp, before its summary. The summary also prints record keys as they are, so a forged key's terminal escapes can hide lines of it. Run `git status` after an update.
- A FIFO or a very large file at `repo.yaml` or `sssf.config.yaml` makes the hub install hang or crawl. Stop it, and check those files with `git status`.
- A template that isn't valid UTF-8 gives a traceback when a run starts. It stops before any agent.
- A signal landing inside the walk can cut it short, and `_stopped` then blocks a second attempt. `rules.stop_tree` doesn't run again for that process, so what the walk missed can run on.
- The prune opens the audit folder with `O_NOFOLLOW`, which checks only the path's last part. A link above it, such as `/var/lib`, is still followed, and the prune lists and deletes rotated audit files in the folder it leads to. The paths are root's, and no agent can make the link.
- The store path, `/var/lib/agentsh/events.db`, follows a link: the prune opens it with `sqlite3.connect` and sizes it and its `-wal` file with `os.stat`. The path is root's, and no agent can make the link.
- Listing verify's commands for a builder's `verify_next` slot calls quality.py's blocks once before the build, with `quality._run` swapped for a recorder, so a block that goes through `_run` runs nothing. A custom block that runs its command another way runs it for real that once, before the build. It is the command verify runs later anyway, outside the wrap, and no agent's text picks it.
- The shipped `build` block makes its bundle's folder under `quality/` before it calls `_run`, so that dry run leaves an empty folder there under the previous phase's number. Nothing reads it.

## Secret files, `secret_files` and `agent_env`

Agents must not read the repo's secret files. The protected set is `.env` and every `.env.*` except `.env.sample` and `.env.example`, anywhere in the repo or a run's worktree. `secret_files` in `repo.yaml` adds more. An entry with no `/` is a glob matched against a file name anywhere, such as `'*.pem'`. An entry with a `/` is a path or glob from the repo root, such as `config/credentials.json`. The data dir and `.git`, `node_modules`, `.venv`, `venv` and `__pycache__` are not searched.

SSSF finds the files when each agent starts, so a file created later isn't covered. Three routes keep them out:

- **Claude Code.** One `--disallowedTools "Read(//<abs>)"` per file, with `[ ] * ? ! \` and space in the path escaped by a backslash, since Claude Code reads the rule as a gitignore-style pattern. Claude Code may deny a protected-file read itself, in any tool: Read, Grep, and a Bash `cat .env` too, before SSSF's shell prefix sees it. Each denial arrives as a `permission_denied` system event naming the call. SSSF counts that call as refused, as if its own refusal were the result, matching by the call's id and never the message. The agent reads the denial and goes on. A Bash call a refuse rule matched records `rule_refused`, and the trace records the call as a failed tool call.
- **pi.** `sssf_rules.ts`, loaded into every pi agent, refuses `read`, `grep`, `find` and `ls` on the file's path. The agent reads "SSSF refused this read call: .env is one of this repo's secret files…", with grep, find or ls in place of read for those tools, and nothing is read.
- **Shell.** A built-in refuse rule refuses any command that names one of the files by name or path. Its refusal reads "SSSF refused this command, by SSSF's secret-file rule: …", so the agent can tell it from a repo's own rule.

**Commits.** (A `git fetch` or `pull` during an agent call that brings a change to a tracked secret-named file, such as `.env.test`, on any ref stops the run the same way; the engineer reruns it.) An agent's commit that adds, changes or deletes a secret-named path is refused on any ref: `judge_commits` (a VM's commits and the chain's own), `ref_moves` (another branch), and the after-call check, which undoes the agent's own commits of one and stops the run with the changes left in the tree. No agent's `writes` or `only` lifts it. The one exception is a path that holds exactly the mode and blob of `carried`, the tree that was already in the local checkout when the process started; it is excused from this rule and from nothing else. `.env.template`, `.env.test` and `.env.dist` are common names this now refuses: rename them to `.env.example` or `.env.sample`, or commit them yourself. The engineer's own commits are never judged, so a repo that tracks a `.env` on purpose keeps it.

An agent's commit that adds, changes or deletes a file named `uv.toml`, `.python-version` or `.python-versions`, or any path under a `.venv`, at any depth, is refused by `judge_commits` (a VM's commits and the chain's own), because uv loads those files on the host. No `writes` or `only` lifts it, and the `carried` exception is the same as for a secret. The engineer's own commits are never judged. `ref_moves` applies the same rule to commits on other refs, with the same `carried` exception for uv files only (a secret is still refused). The after-call check doesn't apply it, and a refused file stays in the tree. SSSF's own `uv` calls (the recipes, the scripts' first line through `adws/sssf_run.sh`, `just rebase`'s recheck, a trial's launches, the SDK fetch) pass `--no-config`, `--no-project` and an absolute `--python` from `uv python find --no-config --no-project --system ">=3.11"`, so they read no `uv.toml`, no `[tool.uv]`, no `.python-version` or `.python-versions` and no `.venv`, in the folder or above it, and build no project (a script without inline metadata would otherwise make uv sync and build the repo's project: `.venv`, `uv.lock`, the build backend `pyproject.toml` names); `--no-config` skips the user-level `uv.toml` too. The repo's own checks still read them. A bare `uv run` of any SSSF script, `uv run adws/...` or `uv run .claude/skills/sssf/scripts/...`, reads the folder's uv config (`uv.toml`, `[tool.uv]`, `.python-version`, `.venv`) anywhere, in the main checkout too: after `just merge`, an agent's `[tool.uv]` in `pyproject.toml` is there. For a script with no `# /// script` block it also syncs and builds the folder's project, which runs the build backend `pyproject.toml` names. Launch an ADW with `sh adws/sssf_run.sh adws/<script>.py ...`, with `./adws/<script>.py ...`, or with the recipe. Launch a skill script with `sh adws/sssf_run.sh .claude/skills/sssf/scripts/<script>.py ...` or its recipe (`just take`, `just keep`, `just sssf-update`); before the first install, with the skill's own copy of the launcher, `sh .claude/skills/sssf/scripts/sssf_run.sh .claude/skills/sssf/scripts/install.py ...`. SSSF's scripts need Python 3.11 or later. For a script named `adw_*.py` the launcher also sets `PYTHONSAFEPATH=1`; the script's header removes it and keeps the script's folder off `sys.path`, so nothing a run starts inherits it. Every lookup cleans `PATH` first, keeping only entries that start with `/`, so a relative or empty entry (`bin`, `.`) doesn't make the lookup run an agent's `bin/python3`; the cleaning uses shell builtins only. Keep every `PATH` entry absolute all the same: other programs SSSF starts are found on `PATH` before or without that cleaning, and a relative entry runs an agent's copy of them. They are `dotenv-command`'s `python3` before every recipe, the `python3` that checks an agent's writes, the `bash` of a bash recipe, the `sh` of a script's first line, and `uv`, `just` and `git`. Write `$HOME/.local/bin`, not a literal `~/.local/bin`, which the lookup drops. A lookup that finds no Python 3.11 or later, or prints no absolute path, stops the script, recipe, `just rebase` or trial before it changes anything, and says `uv python install 3.12`. The VM's Python is `sandbox_python`, else a plain version in the main checkout's `.python-version` (such as `3.12`, read as text, never run), else the host's first Python; no other file in the checkout steers it. A machine that reaches PyPI only through a mirror named in a `uv.toml` must set it in the environment, which uv still reads and an agent's files can't change: `UV_DEFAULT_INDEX` for packages, `UV_PYTHON_INSTALL_MIRROR` for Python downloads, `UV_OFFLINE=1` for an offline machine with a warm cache. A repo must gitignore `.venv/`: a run whose setup makes one has its commit refused.

Refusals by the built-in rule never count toward the three-refusal stop, so a command that only mentions `.env` is refused and the run goes on. The cost caps bound a loop, and the stream check still backstops the rule. A matching call that neither SSSF nor Claude Code refused stops the run.

`.env` keys don't reach agents. An agent gets only `SSSF_*`, `OBS_*` and `CLAUDE_CODE_OAUTH_TOKEN` from `.env`, plus pi's provider keys for pi agents. List any other key under `agent_env` to keep it. This includes the engineer's own `CLAUDE_CODE_SHELL_PREFIX` or any other Claude Code setting kept in `.env`. A key counts as from `.env` when `.env` names it, however it reached the environment, so a `just` recipe's `set dotenv-load` changes nothing. The names are the main checkout's `.env`'s plus those of the first `.env` at or above the SSSF copy that runs; only the main checkout's file is loaded. A `.env` that can't be read (either file) stops SSSF at the start with `PermissionError`, since it could then name no key to hold back. The one exception is an agent's own process under `local_guard: agentsh`, which carries `SSSF_AGENTSH=1`, such as its test run: agentsh denies it the file, its environment was stripped before it started, so it loads nothing and goes on. A shell export, direnv's included, whose name `.env` doesn't set passes. One whose name `.env` also sets is held back too, since that name is a secret the repo keeps in `.env`. Quality checks, `worktree_setup` and git keep the full environment.

This stops accidental exposure, not an agent set on a secret. Agents run as the engineer's user, so one can build a path at runtime or read `/proc/<pid>/environ`. VMs are the boundary, since a gitignored `.env` never enters them. A committed `.env` does: the clone carries every tracked file (`docs/open.md`). The operator container mounts the repo and its `.env`, so it isn't one for `.env`. Also left open: obfuscated shell access, secrets exported in your shell that `.env` doesn't name, a grep over a whole folder, Edit and Write reading a file to edit it, and files under the pruned folders. The search also misses a secret file in a folder it can't read, one behind a symlinked folder, and a hard link to one. The names match case-sensitively, so on a case-insensitive filesystem, macOS's default, `.ENV` reads the protected `.env`. A deny path escapes `[ ] * ? ! \` and space. A path with other pattern characters, such as parentheses, `,` or `#`, may not be denied, which leaves that file as readable as before.

## Harness engineering

`harness_engineering` entries are file paths of pi extensions, passed through as `pi -e <path>`, one flag per entry, scoped to that agent only. Per-agent changes to the coding agent go here, for example an extension that tightens the output of an agent that keeps wrapping its report in prose. The starter roster's `planner` and `scout` load `adws/adw_data/harness_engineering/subagents.ts`. Claude Code cannot load pi extensions, so validation rejects the field on a `claude_code` agent.

If the extension registers a tool, name that tool in the agent's `tools` list too. `--tools` filters extension tools just like built-in ones, so an extension tool the list doesn't name is unavailable, with no warning, even though the extension loaded. See [Extension tools must be named explicitly](#extension-tools-must-be-named-explicitly) above. Extensions that only shape output or add flags, and register no tool, need no `tools` change.

`subagents.ts` imports its helper `themeMap.ts`, from the same folder, and calls `applyExtensionDefaults` when a session starts. In an interactive pi session, that sets the color theme named for the extension in `THEME_MAP`, from `.pi/themes/`, falling back to `synthwave`, and the terminal title. SSSF runs its agents without a UI, so in a run it changes nothing. An extension of your own can call it the same way.

### Starter subagents under SSSF

In a run, each subagent the starter `subagents.ts` starts is a child `pi` with `--no-extensions`, `--no-prompt-templates` and `--no-themes` (the same three as its parent, so a task starting with `/` loads no prompt template; a `/skill:<name>` task still expands the skill, since skills stay on) and SSSF's `sssf_rules.ts` as its only extension, so the `refuse` rules and the secret-file check apply to the child's tools. Every other `forbid` rule reaches it through the child's `tool_execution_start` and `_end` events, which the extension forwards to the parent's stdout, where SSSF's stream check reads them (a matching call stops the run, as for the parent). Under SSSF (`SSSF_ADW_ID` or `SSSF_REFUSE_EXTENSION` set), `subagent_create` and `subagent_continue` wait for the child and return its result as the tool result, so no child outlives its parent's call, and several subagents started in one turn may run one after another. The child's session goes in `<session dir>/subagents/`, not `~/.pi`. A task starting with `@` is refused, since pi would attach that file, and no child starts when the extension path or session dir is missing. In a VM `sssf_rules.ts` loads last from `/usr/local/share/sssf/`, and `SSSF_REFUSE_EXTENSION` names that path for subagents. The child runs the first `pi` on `PATH`, not `PI_PATH`, which may be another version. An interactive pi outside a run gets none of this, apart from the child's `--no-prompt-templates`, `--no-themes` and `JITI_FS_CACHE=false`, which apply in both. The parent of an interactive pi still reads compiled copies from `/tmp/jiti` (`docs/open.md`). Known limits: an extension or pi version loaded beside `subagents.ts` that replaces `write` on the stdout prototype with one that drops data without an error keeps the child's forwarded events from the stream check, and no kill fires; nothing SSSF ships does that, and pi 1.5.0's output guard replaces `write` on `process.stdout` itself, not on the prototype. The tests pin the kill on a failed stdout write, but not that the kill is SIGKILL, and not the callback kill if the write passes an encoding before the callback. Guard run 674a2b82 and its bypass review found these on 2026-11-30. Under SSSF the child inherits `NODE_DISABLE_COMPILE_CACHE=1` from its parent; an interactive pi and its child read Node's compile cache unless your shell sets the variable (`docs/open.md`).

### pi extensions in a VM

Under `--sandbox vercel|e2b|openshell`, each `harness_engineering` path must be a file inside the repo, committed at the commit the run starts from. A file committed on the run's branch afterwards doesn't count. SSSF checks this before the VM opens, and if a path fails, it stops the run, naming the agent and the path.

In the VM, pi loads the file from the run's clone, at the worktree path, so files it imports beside it come along. Imports aren't checked. A missing one fails when pi loads the extension, and the run stops with pi's error.

Under `--no-extensions` pi 1.5.0 loads no built-in extension, so it reads no `mcp.json` from the agents' dir; a test pins this to the pin.

On E2B, the template installs `claude` as root under `/usr/local`; rebuild it once after this update (`just e2b-template`), and again to update `claude`.

`sssf_rules.ts` still loads last, after every listed extension.

In the VM, no command gets `OBS_AUTH_TOKEN`, whether a check, git, setup, or an agent on either coding agent. A pi agent's obs events go through SSSF's relay to the host's obs server, at `OBS_SERVER_URL` or else `http://127.0.0.1:43190`, when the agent loads at least one `harness_engineering` extension, the host has `OBS_AUTH_TOKEN`, and `OBS_DISABLE` isn't `true`. The relay listens on the VM's loopback, and the host posts the events with its own token, so the token never enters the VM. The host sets each event's pool, agent name and tags to the call's own. The pool is `sssf-<adw_id>` unless the engineer sets `OBS_POOL`. To check that a run's events arrived, read `GET <obs server>/sessions?pool=sssf-<adw_id>` with `Authorization: Bearer $OBS_AUTH_TOKEN`, passing the token from the environment without printing it; obs answers a read without it with 401. Each session's event count should match the `posted` count of one of the run's `obs_relay` log rows. Otherwise obs is off, and the agent gets `OBS_DISABLE=true`. If the relay won't start, obs is off for that call, with one warning in SSSF's trace. SSSF's trace records the run either way, with one `obs_relay` event per relayed call. The relay has known limits. The extension flushes at most one batch of 50 as pi exits, and none if a post is already under way, so events still queued in pi then never reach the relay. A call's events past 20,000 or 20 MB aren't posted. A warning from the live posts, such as obs being down, lands in the trace when the call ends. Every other `OBS_*` and `SSSF_*` variable crosses, and a host run still passes `OBS_AUTH_TOKEN` as before.

**Known limits on secrets in a VM.** They hold for `--sandbox openshell` too. Only that one name is held back, so a secret under another `OBS_` or `SSSF_` name crosses. The Claude token reaches Claude Code agents and pi's ChatGPT token reaches pi agents, by design, and nothing scans the commits or handoff folder that come back for secrets, so an agent that writes a token into the clone brings it to the host branch. A secret committed in the repo is in the clone too. The pre-push secret scan, when the repo has it, is what stops such a token leaving the machine.

**Known limit.** An agent's edit to a committed extension under `<data_dir>/harness_engineering/` is now refused after the call, on the host and in a VM, and rolled back before the next agent call loads it. Before `JITI_FS_CACHE=false`, pi's compiled copy of an extension in `/tmp/jiti/` could be rewritten without touching the source, and the after-call check saw nothing; no pi SSSF starts reads that folder now, or `/tmp/node-compile-cache` either. Still open: an extension edited and loaded within one call, for a roster extension in every mode. For `sssf_rules.ts` edited and then loaded by a subagent the agent starts: closed on OpenShell, where the agent can't write the copy a subagent loads; still open on Vercel and E2B for an agent that runs `sudo`; and still open under `sandbox: none`, where the file is the repo's own. A worktree run loads extensions from the launch checkout, which is outside the tree its check covers.

### pi in the operator container

In the operator container, which `container/run.sh` starts, `SSSF_PI_TOKEN_SOCKET` names a socket to the host's `pi_token_broker.py`. Before each pi agent call on a local tree, SSSF asks it for a one-hour token and sets `OPENAI_API_KEY` to it. The host keeps the sign-in. If the broker errors or doesn't answer, the call stops before pi starts. Roster validation's model check, `pi --list-models`, and a trial's sign-in check for `openai` ask the broker the same way. So a broker error, or a stored `openai` sign-in, stops validation with its message before any agent starts, instead of showing up as a missing model. A Claude Code roster never asks. `run.sh` removes a socket left at the broker's path, waits until the new broker answers, and exits 1 if it doesn't.

Each `harness_engineering` path must be inside the repo, committed or not, or the run stops before it starts. An `openai` entry in the `auth.json` pi reads in the container (with `local_guard: agentsh`, the one in the run's own agent dir) also stops the run, because pi would use it instead of the host's sign-in. That file is `~/.pi/agent/auth.json`, or `$PI_CODING_AGENT_DIR/auth.json` when that's set. SSSF finds that dir as pi 1.4.0 does: `~` or a leading `~/` is the home dir, a `file://` URL is read as a path, and `.` and `..` fold as text, so a symlink before a `..` doesn't move it. Any other value is used as written, `~user/x` included. So does anything at that path that isn't a regular file, a `PI_CODING_AGENT_DIR` that comes out relative, such as `~user/x`, a `file://` URL with a host, a `%`-escape, a query, an empty segment or any character beyond letters, digits and `._~!$&'()*+,;=@-`, and a value or `HOME` that isn't UTF-8. The check also reads `models.json` in that same dir. A `providers.openai` entry there with an `apiKey`, whether a literal, `$NAME` or `!command`, or with any `headers`, at the provider, a model or a model override, stops the run, because pi would use it ahead of the broker's token. A non-regular or unreadable `models.json` stops the run too. Models and settings without a key pass. obs works as on the host, with no `OBS_DISABLE`, and `OBS_AUTH_TOKEN` is kept.

**Known limit.** Any process in the container can get a one-hour token from the socket while the session is open, because everything there runs as one user.

**Known limit.** The check reads `auth.json` for an `openai` entry and `models.json` for an openai `apiKey` or `headers`. Other stored sign-ins pi keeps aren't checked. With `local_guard: agentsh` the files checked are the ones in the run's own agent dir, which pi agents can write.

**Known limit.** A package that `settings.json` loads can register an openai key in code and isn't checked. SSSF passes `--no-extensions`, so a file in the agent dir's `extensions/` no longer loads (`resource-loader.js:409`), but a `settings.json` there with `packages` and `npmCommand` still runs a command at every pi start (`resource-loader.js:369`, `package-manager.js:1014`), after `check_stored_login`, and that command can plant an openai login.

**Known limit.** A `baseUrl`, `api` or `oauth` setting for openai in `models.json`, or SSSF's copy of it, passes. Each can send pi's calls, with the broker's token, to another endpoint, which can add a key of its own.

**Known limit.** SSSF reads key names only, so `"apiKey": "$OPENAI_API_KEY"` stops the run too.

**Known limit.** A `models.json` nested deeper than Python's JSON parser allows stops the run with a traceback instead of a message. It still stops before any pi agent starts.

**Known limit.** The check and pi read `auth.json` and `models.json` at different moments, so a file swapped between them can pass the check and still reach pi. With `local_guard: agentsh` the files are the ones in the run's own agent dir, which pi agents can write.

**Known limit.** An extension path inside the repo that is a symlink to a file outside it passes the launch check, and imports aren't followed.

**Known limit.** Each connection to the socket starts one host `pi` process, with no cap, so a process in the container can load the host.

**Known limit.** The check reads `auth.json` and `models.json` only when each is a regular file, but a regular file whose read never ends, such as one on a FUSE mount, still holds the operator. It has no size limit either.

**Known limit.** `run.sh` removes an old socket before the broker binds its path, and another host process could bind it in between. Only the host user can write in `$XDG_RUNTIME_DIR`.

**Known limit.** `--sandbox vercel|e2b|openshell` launched from inside the container mints its VM tokens with the container's own pi, not through the broker.

**Known limit.** As in a VM, an agent can edit an extension in the repo, and the edited one loads for the next agent call.

## Starter rosters

`install.py` stamps one of three rosters, and `make_config.py` takes the same flags. All three have the same eight agents, prompts and `writes`. They differ in the coding agent, the models, and how each agent signs in. Each cell gives the model, then `thinking`.

| Agent | Pi, the default | Claude Code, `--coding-agent claude_code` | ChatGPT, `--chatgpt` |
|---|---|---|---|
| planner | `fireworks/accounts/fireworks/models/kimi-k3`, high | `anthropic/claude-opus-5-5`, high | `openai/gpt-6.1-sol`, high |
| builder | `google/gemini-3.6-flash`, medium | `anthropic/claude-sonnet-5-5`, medium | `openai/gpt-6.1-sol`, medium |
| ticket_builder | `google/gemini-3.6-flash`, medium | `anthropic/claude-sonnet-5-5`, medium | `openai/gpt-6.1-sol`, medium |
| scout | `google/gemini-3.6-flash`, medium | `anthropic/claude-haiku-5-5`, medium | `openai/gpt-6.1-terra`, medium |
| reviewer | `openai/gpt-5.6-terra`, high | `anthropic/claude-opus-5-5`, high | `openai/gpt-6.1-sol`, high |
| standards_reviewer | `openai/gpt-5.6-terra`, high | `anthropic/claude-opus-5-5`, high | `openai/gpt-6.1-sol`, high |
| spec_reviewer | `openai/gpt-5.6-terra`, high | `anthropic/claude-opus-5-5`, high | `openai/gpt-6.1-sol`, high |
| documenter | `openai/gpt-5.6-luna`, medium | `anthropic/claude-haiku-5-5`, medium | `openai/gpt-6.1-terra`, medium |
| Template | `templates/sssf.config.yaml` | `templates/sssf.config.claude_code.yaml` | `templates/sssf.config.chatgpt.yaml` |
| Signs in with | an API key per provider in `.env` | the engineer's Claude subscription | the engineer's ChatGPT subscription, through pi |

A trial's referees aren't in any roster. `adw_trial` adds one per model family, from `prompt_engineering/referee/`. After an install, the repo's own `sssf.config.yaml` is the record, so read it before trusting this table.

## ChatGPT, pi on a ChatGPT subscription

`install.py --chatgpt`, or `make_config.py --chatgpt`, stamps `templates/sssf.config.chatgpt.yaml`. The coding agent stays pi, so every field above applies unchanged. Only the models differ: `openai/gpt-6.1-sol` for the planner, builders, and reviewers, and `openai/gpt-6.1-terra` for the scout and documenter, as tested on 2026-10-29. The reviewers share the builder's model, so they don't get a second model's view.

Pi signs into ChatGPT with `pi`, then `/login`, then `openai`. Set `SSSF_PI_AUTH=subscription` in `.env`, so `agent_pi.py` keeps `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` out of each agent and a lapsed sign-in fails instead of billing the API. That sign-in calls OpenAI's public API through token sharing, which sends no usage windows with its responses. That was checked on real responses on 2026-11-01. Only the Codex backend sends them. So `rate_limit_stop` doesn't apply, and the roster leaves it out. `max_run_cost`, and `max_live_cost` and `max_daily_cost` in `repo.yaml`, are its cost caps. At the subscription's limit, OpenAI refuses the call with `subscription_sharing_usage_limit_exceeded`, and the run stops with a `rate_limit_stop` event whose `provider` is `openai`. OpenAI gives no reset time, so SSSF guesses none and stops no run ahead of time. The next run asks again. Leave pi's `retry.provider.maxRetries` setting at its default, 0. Above 0, pi retries every HTTP 429, this one too, before the run can stop.

`--chatgpt` can't be combined with `--coding-agent claude_code`. `install.py --update` keeps the ChatGPT roster, because `stamp.json` records which template each repo was stamped from.

## Claude Code (`coding_agent: claude_code`)

Before each Claude Code call SSSF compares the Claude Code settings files with a snapshot taken at run start; see the settings-files paragraph under `agent_rules`.

`install.py --coding-agent claude_code`, or `make_config.py --coding-agent claude_code`, stamps a ready roster from `templates/sssf.config.claude_code.yaml`. It keeps the pi roster's prompts, purposes and `writes`, and changes only the coding agent, the models and the tool lists.

`adw_modules/agent_cc.py` runs the agent as `claude -p --output-format stream-json`. It has the same contract as `agent_pi.run()`, so prompts, envelopes, gates, `writes` enforcement, and the trace all work unchanged. Set it roster-wide in `defaults.coding_agent` or per agent. Pi and Claude Code agents can share one roster.

How the roster maps onto `claude`:

| Field | Becomes | Notes |
|---|---|---|
| `model` | `--model` | Write `anthropic/<id>`, for example `anthropic/claude-opus-5-5`. The prefix is stripped. Any other provider fails validation. A bare id or an alias like `opus` passes through. Claude has no offline catalog, so a misspelled id fails when that agent runs, not at validation. |
| `thinking` | `--effort` | `low` through `max` pass through. `off` and `minimal` become `low`, because `--effort` has no off switch. |
| `tools` | `--tools` | Pi names are translated: `read`→`Read`, `bash`→`Bash`, `edit`→`Edit`, `write`→`Write`, `grep`→`Grep`, `find` and `ls`→`Glob`. Claude has no LS tool and drops that name without an error, so `ls` lands on `Glob`. A capitalized name, such as `WebFetch`, is taken as a Claude tool name and passed through. Anything else fails validation. Unset means Claude's default set, which includes web, task, and scheduling tools. |
| `harness_engineering` | nothing | These are pi extensions. Validation rejects them on a `claude_code` agent. Remove them, and the `subagent_*` tools they register, before switching an agent over. |
| `system.md` | `--append-system-prompt` | Appended, not replaced. Claude Code keeps its own tool guidance and `system.md` adds the agent's identity. |

**Isolation.** Every run passes `--safe-mode` and `--disable-slash-commands`. The agent doesn't load the engineer's `CLAUDE.md`, skills, plugins, hooks, or MCP servers. Without `--safe-mode`, `--setting-sources project` still let the global `CLAUDE.md` through. The agent sees its `system.md` and the repo, nothing else.

**Permissions.** Runs use `--permission-mode bypassPermissions`, since nobody is there to answer a prompt. The boundary is `writes` and `protected_files`, enforced by `permissions.py` after the call, the same as on pi.

**Auth.** The default is the engineer's subscription sign-in. `agent_cc` removes `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` from the child's environment, because `.env` is loaded into every ADW and Claude prefers an API key when one is present. If the run's `init` event still reports an API key source, such as an `apiKeyHelper` in project settings, the run stops before the model is called. Set `SSSF_CLAUDE_AUTH=api_key` to bill the API instead. `.env` keys no longer reach Claude Code agents, so with `SSSF_CLAUDE_AUTH=api_key`, export `ANTHROPIC_API_KEY` in your shell and keep it out of `.env`, or list it under `agent_env`. `--bare` is never used, because it ignores OAuth.

**Sessions.** Claude needs a UUID session id, creates a session with `--session-id`, and continues one with `--resume`. `agent_cc` keeps a ledger file per session in `{agent}/claude_code_sessions/{uuid}.json`. If the file exists, the send resumes. That covers JSON retries, gate corrections, and a later phase rejoining the agent through `agent_map.json`. Claude stores the conversation itself under `~/.claude/projects/`, so factory sessions show up in `claude --resume` for that repo.

**Cost.** `total_cost_usd` in Claude's `result` event is a running total for the whole session, while its `usage` covers only the current send. The ledger keeps the last total, and each send is billed the difference. Only a total is reported, so the per-component cost columns in `agent_end` usage stay zero. On a subscription, cost is Claude's list-price figure for the tokens, not a charge.

**Billed API spend.** SSSF's cost is Claude Code's own figure, so a run on the subscription shows a list price and nothing reaches the Console. A run with `SSSF_CLAUDE_AUTH=api_key` is billed to the API account, and the Console's Cost page shows it a few hours later. SSSF doesn't read the Console yet (`docs/open.md`). To see a run's billed spend by API key, outside SSSF:

1. **Make the account an organization.** The Admin API isn't open to individual Console accounts. Set one up at `platform.claude.com/settings/organization`.
2. **Create an Admin API key** (`sk-ant-admin...`), as [Create an Admin API key](https://platform.claude.com/docs/en/manage-claude/admin-api-keys) says. It can manage the whole organization, so keep it out of every repo's `.env`: a justfile with `set dotenv-load` hands `.env` to the recipes that agent-written code can run. Keep it in a file of its own outside any repo, readable only by you.
3. **Give API-billed runs their own API key**, so `api_key_id` separates them from your other use. A workspace of their own does the same through `workspace_id`.
4. **Read the cost** with the [Usage and Cost Analytics API](https://platform.claude.com/docs/en/manage-claude/usage-cost-analytics-api), with the admin key in `ANTHROPIC_ADMIN_KEY`:

   ```bash
   curl --globoff "https://api.anthropic.com/v1/organizations/analytics/cost?starting_at=2026-11-01T00:00:00Z&group_by[]=api_key_id" \
     -H "anthropic-version: 2026-10-21" \
     -H "anthropic-beta: analytics-usage-cost-2026-08-24" \
     -H "x-api-key: $ANTHROPIC_ADMIN_KEY"
   ```

   Each row's `amount` is the cost after discounts and before credits, in cents. `list_amount` is the list price, which is what SSSF's own figure estimates.

Data usually lands within 4 hours, and can take up to 24, so the API shows a day's spend, not a run's while it's going. The credit balance, the Console's figure at top right, has no API: the Console is the only place to see it.

**Context.** `context_tokens` is the last top-level assistant turn's `input + cache_creation + cache_read + output`. `context_window` comes from the `result` event's `modelUsage`.

`CLAUDE_CODE_PATH` in `.env` points at the binary when `claude` is not on PATH. In a VM only the file name crosses, and a name other than `claude` is found through the VM's `PATH`, unchecked.

## Antigravity (`coding_agent: agy`)

`adw_modules/agent_agy.py` starts `agy acp` and talks ACP over its stdin and stdout, with the same contract as `agent_pi.run()`. It is tested against a fake `agy`, which reports each call `in_progress` before it runs the relay, in the order real `agy` does. The fake can also play a frozen relay (`frozen_relay`). A call stops with "run `just agy-install`" until the pinned binary is installed, and with "run `just agy-login`" until it is signed in. A stop record that the judge made is read when `agy`'s output ends and once after the call's server closes, so one that lands after `agy`'s last line still stops the run. The `RuleBreach`'s message names the error it replaced ("This stop replaced AgyHookMissed: ...").

**Setting it up.** Three recipes, each the engineer's to run by hand and each refusing inside a run. Each takes `[HUB]` and runs the hub's copy of its script (HUB if given, else the repo that holds `SSSF_SOURCE`), because a script in the project's tree would load a planted `yaml.pyc` from `templates/adws/`. `agy-login` and `agy-smoke` also get `--repo <the project's main checkout>`, refuse when the script lies inside it, and take the project's `.env` names out of their environment first:

1. `just agy-install [HUB]` downloads the pinned tarball for this machine (the URL from `agy_guard.pin()`: `x86_64` `https://storage.googleapis.com/antigravity-public/antigravity-cli/1.5.28-5974023193100288/linux-x64/cli_linux_x64.tar.gz`, `aarch64` `https://storage.googleapis.com/antigravity-public/antigravity-cli/1.5.28-5974023193100288/linux-arm/cli_linux_arm64.tar.gz`; any other machine refuses before it creates a folder), checks every member, copies the one named `AGY_MEMBER` into a file it makes itself, checks its sha256 against this machine's (`x86_64` `ac7c7ffdd49aad6a38cf7c71177782c29d2e8d6d7c7508951ba8674cca3dfb16`, `aarch64` `3939d744421f1dc2a201064330fc7b861d1647ea0ba6b76a8cb5641171b70932`) and installs it at `~/.sssf/agy-bin/<version>/antigravity` with mode `0555`. It is safe to run twice: it changes nothing when the pinned binary is there. `AGY_MEMBER` is unconfirmed; if the install refuses on it, it lists the archive's files.
2. `just agy-login [HUB]` writes the profile's settings (telemetry off), then runs `agy acp --login` in your terminal, outside agentsh, with the driver's environment (`agent_agy.agy_env`: no `.env` key of the hub or the project reaches it, apart from `SSSF_*` and `OBS_*`), `HOME` = the profile, `SSH_CONNECTION` faked, `AGY_ACP_FORCE_FILE_STORAGE=1` and `AGY_CLI_DISABLE_AUTO_UPDATE=true`. The sign-in lands in `~/.sssf/agy/.gemini/antigravity-cli/antigravity-oauth-token`, a file, not the OS keyring. SSSF never opens it. Sign in while no run is going.
3. `just agy-smoke [HUB] [--model m] [--thinking t]` makes four real `agy` calls in a throwaway repo (`~/.sssf/agy-smoke/work-<stamp>-<hex>/smoke-repo`, made new each run and deleted at the end only when it is still the folder the run made; the script first gives each folder in it `u+rwx`, through a descriptor of the folder it made and following no link, so a `chmod 500` an agent left doesn't keep the folder; the walk doesn't recurse, so a chain deeper than Python's recursion limit is unlocked to the bottom. When something is still left, or the folder at the path isn't the one it made, it prints a line that says not to run git there and gives the delete command, `PATH=/usr/bin:/bin find <path> -type d -execdir chmod u+rwx {} \; && rm -rf <path>` (it changes folders only, so a file an agent hard-linked in from outside keeps its mode; `-execdir` runs `chmod` from each folder's parent with a short name, so a tree with paths over PATH_MAX (4096) is deleted too, and `PATH` is set in the command because `find` refuses `-execdir` when `PATH` holds a relative entry); in a leftover of its own folder it first renames a top-level `.git` and `HEAD` to `git-left-by-agent-<hex>` and `HEAD-left-by-agent-<hex>`, then sets that folder to mode 000 through the descriptor, so a `cd` into it or into anything under it fails and a git directory below the top (a repo in a subfolder, a bare-shaped folder) can't be entered; the printed command still deletes it, because `find` gives the top `u+rwx` before reading it, and when the lock fails the line says so. Why: in the smoke repo an agent can point `.git/commondir` at a config it wrote, which the `.git/config` deny doesn't cover, and git would run that config's `core.fsmonitor`. The smoke script has no git-directory check like a run's, so it deletes the repo instead) and writes a table of ten rows: model and thinking level, allowed write, allowed command, refuse rule, stop rule, the two renames, `${HOME}` in the policy, two calls at once and usage. It spends Google quota. The policy `sssf-smoke-repo-agy` is installed once by the sudo lines it prints the first time; run them and run it again. The allowed-command row passes only when the result has no `isError` and holds `sssf-smoke-ok`. A row is `pass`, `fail` or `unknown`: the model is told what to do in a prompt, and a check it didn't carry out reads `unknown`. The public-repo check is skipped (the smoke repo holds only files the script wrote). A `fail` on "two calls at once" naming a sign-in clash means decision 26's machine-wide lock is needed, and isn't built. Results go to `~/.sssf/agy-smoke/<stamp>-<hex>/` (`report.md`, `report.json`, one events file per call, `smoke.txt` (the checked bytes of `src/smoke.txt`, when it passed) and `repo-listing.txt` (an `lstat`-only listing of `src/` and `.agents/`)). It no longer holds `repo/`. A `src/smoke.txt` that is a link, FIFO, device, folder, the sign-in's inode or over 64 bytes is not read and makes the write row `fail`. The two rename rows compare the decoy's inode by `lstat` after call A, and the script puts the saved `settings.json` back before call B. The policy `sssf-smoke-repo-agy` is rendered for `~/.sssf/agy-smoke/smoke-repo`, which the script never makes and refuses to run beside, so a process left by an earlier call can't name the new folder. The script's git runs with no hooks, no fsmonitor and no global or system config, and refuses when the folder or its `.git` isn't the one it made. `settings.json` is written as a new file in `.gemini/config/`, renamed across, then checked by `lstat`; a link on the path is refused. Agents can write only files named `.env.example` and `.env.sample` in `.gemini/config/`; the temp file is `.settings.json.<16 random hex>.tmp`, made with `O_EXCL` and `O_NOFOLLOW`, so an agent can't make it first, and it can't open a name it may not write. Whether a rename of one of the two names onto `hooks.json` is refused at the destination is the same question the smoke test's rename rows record.

**What `agy-smoke` doesn't check:** `edit_file(*)` in the permissions ask list, `read_url` and `execute_url`, an edit's argument shape, `.agent/` and a workspace `.gemini/`, a new hard link to a write-denied file, the Unix socket rule's matching and `sendto`, and `www.googleapis.com` in the policy. They stay open in `docs/open.md`.

**The smoke test's secret rule doesn't keep an agent from its sign-in.** The rule matches the sign-in's exact file name. A globbed read, such as `cat ~/.sssf/agy/.gemini/antigravity-cli/antigravity-oauth-t*`, gets past it, and agentsh allows the read because `AGY_READ` covers the profile. The output then lands in `<results>/A.events.jsonl`. A real run is the same: an `agy` agent can read its own sign-in, and what it prints reaches the trace.

**Only `antigravity-oauth-token` is checked by inode.** The smoke script refuses `src/smoke.txt` when it is that file's inode. Any other token file `agy` keeps in its profile (the binary names `acp_token.json`, `acp-auth-state.json`, `authstore.enc`, `remote_auth.json` and `mcp_oauth_tokens.json`), moved or linked to `src/smoke.txt`, is read and copied to `<results>/smoke.txt` when it is 64 bytes or less.

- **Public repos only.** Google's terms keep `agy` to public repos. At run start, `session.ensure` reads `origin`'s visibility with `gh repo view` and stops unless it is exactly `PUBLIC`. A private or internal repo, no `origin`, a failed `gh` or an unreadable answer all stop the run.
- **The host, under agentsh, only.** `sandbox: none` with `local_guard: agentsh`. `--sandbox <name>` and `local_guard: none` are refused, at run start, in `sandbox.check_roster` and by the driver itself.
- **Checked per roster.** The run-start check can't know which agents a chain will call, so a roster with any `agy` agent is checked: a private repo can't keep an unused `agy` agent in a roster it runs.
- **The pinned version.** The binary is `~/.sssf/agy-bin/<version>/antigravity`, and its sha256 must be the pinned one for this machine (`agy_guard.pin()`, values above; any other machine refuses). `agy`'s home is its own profile, `~/.sssf/agy`, where its sign-in is (`just agy-login`). SSSF only checks that the sign-in file exists; it never opens it. An `authenticate` error that doesn't read as a sign-in failure fails the call with agy's own message instead of "run `just agy-login`". No `ANTHROPIC_*`, `OPENAI_*`, `GEMINI_*` or `GOOGLE_*` variable, no pi provider key and no `CLAUDE_CODE_OAUTH_TOKEN` reaches `agy`, even one `agent_env` names.
- **One process and one session per call.** The system prompt is the first block of the prompt, since ACP has no separate slot for it. The call stops on a client method SSSF doesn't serve (it answers an error and goes on), and serves no file or terminal method.
- **Refusals.** A command, write or edit meets the same judge twice: the hook's relay, and the permission request. A refused call counts once toward the three-refusal stop. The driver answers a permission request with the `optionId` of the option whose `kind` is `allow_once` when the judge allows, and of the option whose `kind` is `reject_once` otherwise (real `agy`'s ids are `allow` and `deny`). It never picks an `allow_always` option. A request with no `reject_once` option gets an id it doesn't offer, which `agy` reads as a denial. A refusal by SSSF's secret-file rule is traced as `rule_refused` and not counted. A stop rule (a `forbid` rule without `on_match: refuse`) is denied by the judge before the command runs, at the hook and at the permission request, a subagent's commands included, and the run then stops with a `rule_breach` that says nothing ran. A tool call `agy` reports as running or finished (`in_progress`, `completed` or `failed`) with no hook verdict stops the run at the first one (the relay failed, and a read or web search has already run). `agy` reports a call `in_progress` before it runs its hook, and runs the call anyway when the hook runs past its 10-second timeout. So the driver waits 6 seconds from the report (the relay's own 5-second limit plus one) for the verdict, and stops the run before `agy` gives up on the hook. A call the hook denied must be reported `failed` within the same 6 seconds, or the driver stops `agy` and the run (`AgyDeniedCallNotEnded`): a frozen relay never prints its deny. A `toolCallId` reported again after it finished needs a verdict of its own. A call the hook denied that `agy` reports completed stops the run too.
- **Quota.** A 429 or `RESOURCE_EXHAUSTED` answer stops the run as a `rate_limit_stop` with agy's message, reset time included when `agy` gives one. SSSF doesn't parse it.
- **What validation refuses.** `max_call_cost`, `harness_engineering`, a `thinking` outside `low`..`max`, a `tools` name `agy` has no mapping for, and an empty `model`.
- **No guard-change chain.** The guard-change chain refuses an `agy` agent (design decision 12).
