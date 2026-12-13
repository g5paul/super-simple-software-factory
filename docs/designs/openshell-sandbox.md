# Design: a local OpenShell sandbox

Status: built 2026-11-07, and the proof run (step 4) passed 2026-11-08. The engineer accepted decisions 1 to 5 as proposed on 2026-11-07.

## Why

Most of SSSF's guard code exists because agents run on the engineer's machine, with its network and its files ([concepts.md](../concepts.md#guards)). Each pattern rule against `git push` or a billing recipe has been patched after a miss, and the open items left are ones a rule can't fix: an agent can forge events into its own output stream ([open.md](../open.md)). The fix named there is isolation, "a VM, or agents under their own user". Vercel and E2B give that today, but they're remote, metered and upload the code.

NVIDIA OpenShell runs an agent in a local microVM whose network is closed unless a policy opens it, per program ([the research](../research/openshell.md)). A push fails with no route, however the command is written.

The goal: `--sandbox openshell`, a third provider beside `vercel` and `e2b`, local and free, for Claude Code rosters first.

## What was found

From [the test](../research/openshell.md#the-test) on 2026-11-07, on this WSL2 machine:

- **Only the microVM driver runs here.** The Podman and Docker drivers die at their seccomp probe, because WSL's init holds the one seccomp listener a process chain may have. The microVM driver needs read and write on `/dev/kvm`.
- **A Claude Code agent works in it.** It signed in with the `claude setup-token` token, did a task on an uploaded copy of sssf-sandbox, and the result came back by download. `git push` and `curl` to GitHub failed with "Couldn't connect to server". `curl` to `api.anthropic.com` failed too, since the policy allowed only `claude.exe` there. That test ran outside an agent, through `exec`, so no `claude.exe` was among its parents.
- **Each denial is logged** as an OCSF line naming the program and destination, from `openshell logs <name> --source sandbox`.
- **Host paths work, with the image's help.** `sandbox_remote.Remote` clones the branch at the host worktree's own absolute path, so every path a run passes means the same on both sides. An OpenShell sandbox has no root, so it can't `mkdir /home/<user>`, and Landlock applies a rule only to a path that exists when the sandbox starts. An image that ships the host's repo parent, `~/github` here, owned by the sandbox user, with a `read_write` rule on it, let the tree, the handoff folder and git all work at their host paths. A write elsewhere under the home folder was refused.
- **`openshell sandbox exec`** takes `--workdir`, `--env KEY=VALUE` and `--timeout`, which defaults to none. `upload` and `download` move files, and `stop`, `start`, `suspend` and `resume` exist. The two checks below found that it streams and passes stdin.

## Decisions

### Decided by the engineer

Decisions 1 to 5 were proposed here and accepted as written on 2026-11-07, 14 on 2026-11-08, and 15 on 2026-11-18.


1. **Who runs the gateway.** The gateway is one long-lived process per machine. The engineer runs it as a systemd user service, the way OpenShell's own package does, set up once by a `just openshell-setup` recipe with telemetry off. A run checks `openshell status` before it starts and stops with a plain message if the gateway is down. The other way, SSSF starting a gateway per run, costs about a second each time and makes two runs at once fight over the port.
2. **The guard rules in this mode.** Keep every rule in v1, so a run behaves the same in every mode, and log each OpenShell denial in the trace beside it. After a few weeks of runs, decide whether the rules against harm outside the repo (push, `gh` writes, billing recipes) can go in this mode. The `writes` check, spec protection, the git-directory guard and the pre-push hook stay in every mode, since they judge the code the agent was given.
3. **What the network allows.** By default, `claude.exe` may reach `api.anthropic.com` with any method, and any program may send read-only GETs to the package registries a repo's setup and checks use, PyPI and `files.pythonhosted.org` for `uv`, `registry.npmjs.org` for `npm` and `bun`. Read-only means an agent can install a package but can't publish one. A repo adds hosts in `repo.yaml`, under a new `sandbox_allow` key, each with a program, a host and `read-only` or `full`. GitHub stays closed: the host fetches and pushes, never the sandbox.
4. **Access to `/dev/kvm`.** The test used `sudo chgrp $USER /dev/kvm`, which resets when WSL restarts. The setup recipe checks access and prints the two choices, that line again or `sudo usermod -aG kvm $USER` plus one `wsl --shutdown`, and leaves the choice to the engineer, since a shutdown stops every WSL session.
5. **pi.** Claude Code rosters only in v1. `sandbox.check_roster` refuses a pi agent under `--sandbox openshell`, as it refuses a pi agent on a non-OpenAI model under the other providers. pi needs its own image, and its ChatGPT sign-in, which the host broker feeds with an hour's token per call, is untried in OpenShell. From this change pi runs under OpenShell (2026-11-08, accepted from `docs/research/pi-under-openshell.md`); the text above is the v1 decision.

14. **The guard chain's bar, after the Python gaps** (2026-11-08). Guard runs 6ff4f245 and e3308ebb each found a route that needs a local agent writing the engineer's own files outside the repo: a `python3` on `PATH`, a file in uv's managed folder, an edit to `.env`. A local agent already runs as the engineer's user, so fixing these one at a time never ends. From now on a guard spec sorts each finding by where the agent runs:
    - **Reachable from a VM run** (`--sandbox openshell`, `vercel` or `e2b`): through the commits, bundles and output that come back to the host, through what the host runs on them, or through the VM's policy. These stay bypasses and block.
    - **Reachable only by a local agent** (`--sandbox none`) writing a file outside the repo's tree that the host later runs or reads. The spec names these as local-mode limits, and `docs/open.md` records them. They don't block.

    Every rule still applies in every mode, as decision 2 says. The point is where the fixing goes: to the VM's edge and the host code that handles what comes back. Local mode is for supervised work. The repos on Claude Code rosters default to `sandbox: openshell`, starting with sssf-sandbox, a project and an unlisted project, so decision 2 gets its weeks of runs.

15. **The default sandbox** (2026-11-18). The engineer picked `sandbox: openshell` as the default for their own repos, private ones included, each switched by its own session: OpenShell uploads nothing, so the reason private repos kept `sandbox: none`, that a VM uploads their code, holds only for Vercel and E2B. The shipped `repo.yaml` keeps `sandbox: none`, since a fresh clone usually lacks `/dev/kvm` access, OpenShell and Podman, OpenShell has run only on one WSL2 machine, and SSSF never runs the `sudo` that `/dev/kvm` needs. Instead the install recommends `sandbox: openshell` for any repo when `/dev/kvm` is readable and writable, `openshell`, `openshell-gateway` and `podman` are on `PATH`, and every pi agent is on an `openai/` model, then runs `just openshell-setup`. Both rosters run under OpenShell. pi's last proof step, a run in a real project, is still open ([open.md](../open.md)).

    The hub is the one repo that keeps `sandbox: none`, with `local_guard: agentsh` since agentsh rollout step 3, and `repo_settings` refuses that guard with any other sandbox. Its SDLC runs pass `--sandbox openshell`, and its guard-change chain runs on the host until the chain takes `--sandbox`. A feature that runs agents only on the host, like agy's first version ([agy-driver.md](agy-driver.md), decision 2), doesn't reach the engineer's projects until it runs in OpenShell too (2026-12-13).

### Settled by the test and the code

6. **A provider, not a new path.** `sandbox_openshell.py` follows `sandbox_e2b.py`: a `Remote` subclass and a `_VM` adapter that gives `sandbox_remote` the calls it already makes, `run_process`, `create_process`, `stop` and `destroy`. The adapter drives the `openshell` CLI, which the gateway needs anyway, so there's no SDK to pin. `sandbox.PROVIDERS` gains `openshell`.
7. **The image.** `scripts/openshell_image.py` in the skill builds `localhost/sssf-openshell:<skill>` with Podman, as `e2b_template.py` builds E2B's template. It holds git, uv, Python, Node 22 and Claude Code, enough for `Remote._check_tools`, and creates the parent folder of the repo and of its worktree root, owned by the sandbox user. The image is per machine, since it bakes in host paths, and the script refuses a repo whose root and worktrees share no parent below the home folder.
8. **The policy.** Each run writes its own policy file: the default read-only system paths, `/var` read-only so a tool can list `TMPDIR`'s parent (run 12ec0782), `read_write` on `/tmp`, `/var/tmp` and the baked parent folder, and the network rules from decision 3. Landlock's `compatibility` is `hard_requirement`, so a sandbox whose file rules can't apply doesn't start.
9. **Getting the tree in and out.** No change. `Remote._clone` already sends a git bundle and clones it in the VM, and `commits_out` brings commits back as a bundle after each commit. The adapter moves those files with `upload` and `download`. The upload's own `.gitignore` filter and its lack of `.git` don't matter, since only the bundle goes in. (2026-11-18: the code piped the bundle until this change, which fails past 4 MiB. An input over 1 MiB now goes in by `sandbox upload` from a staging folder, with `--no-git-ignore`; see "As built".) `.env` never enters the sandbox.
10. **The token.** As in the other providers, only `start` gives an agent the token, never `run`. `exec --env` would put it on the host's command line, where any process of the same user can read it, so the adapter sends it on stdin to a short shell line that reads it, exports it and runs the agent. The exec checks confirmed this keeps it out of every command line on both sides.
11. **Sessions.** OpenShell has no session cap, so `session_minutes` is 24 hours and no refresh happens. `stop` in the adapter is a no-op.
12. **Denials in the trace.** At each agent call's end, the provider reads `openshell logs <name> --source sandbox --since <call start>`, keeps the `DENIED` lines, and logs one `sandbox_denied` event per line, with the program and destination. The dashboard shows them on the call. No denial ends a run.
13. **Clean-up.** `sweep` lists sandboxes labelled `sssf=<project>` and deletes those whose run isn't live, like the other providers. `just kill` deletes the run's sandbox.

## Build order

1. **Two checks first.** Done 2026-11-07; see [the exec checks](#the-exec-checks).
2. **The image script and `just openshell-setup`.**
3. **The provider**, with its unit tests on a fake CLI, as `sandbox_e2b`'s tests use a fake SDK.
4. **A proof in sssf-sandbox:** `adw_simple_sdlc --worktree --sandbox openshell` on a small request, with a planted `git push` in the request to see the denial in the trace.
5. **The docs:** the guide's sandbox section, `config.md`, `fork.md`, and this design's as-built sections.

## The exec checks

Run 2026-11-07 on the microVM driver, in a sandbox from the host-path image, driven from Python the way `sandbox_remote` reads a stream.

| Check | Result |
|---|---|
| Streaming | Yes. A command printing a line every 2 seconds reached the host at 0.1, 2.0, 4.0 and 6.0 seconds, line by line |
| stdin | Yes. Piped lines reached the command, and `cat` read to the end |
| The token on stdin | A value read from stdin and exported was found only in the environment of the process that exported it. No command line held it inside the sandbox, and the host's `openshell` process's arguments didn't hold it either |
| Exit code and stderr | Both come through: `exit 7` gave 7 on the host, and stderr arrived apart from stdout |
| A quiet command | A 70-second `sleep` with no output finished normally. `--timeout` defaults to none, so a long agent call isn't cut off |

So nothing in the design changes, and the build can start at step 2.

Run 2026-11-18 by the engineer's session for run 459e0656, in throwaway sandboxes from an SSSF image, each deleted after:

| Check | Result |
|---|---|
| A big upload | A 22 MB file from a fresh `mktemp -d` folder, sent with `--no-git-ignore` to a missing `/tmp` path, landed as a regular file at exactly that path with the same SHA-256, owned by `ubuntu` with mode 644. The sandbox user removed it |
| stdout | `exec` returned 1 MiB, 4 MiB plus one byte, 16 MiB and 64 MiB of `yes` output whole, so the way out needs no `download`. `/dev/zero` is closed to commands in the sandbox |
| A host key in the CLI's env | With dummy `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` exported to `create --no-auto-providers`, `upload` and `exec`, neither reached the sandbox's env, PID 1's env, or any file under `/tmp`, `/home` or `/etc`, and no provider was made |
| The telemetry setting | Claude Code's env-vars page says `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC` turns off auto-updates, telemetry, error reporting, `/feedback`, release notes, PR badge checks, availability checks and feature-flag fetching, with nothing on model calls or sign-in. Whether it ends the `datadoghq.com` denials shows on the first real run |

Run 2026-11-21 by the engineer's session, after guard run ac415b86's reviews asked whether a pi agent could read the Claude token from another process, in throwaway sandboxes from an SSSF image, each deleted after:

| Check | Result |
|---|---|
| Another exec's environment | Every exec runs as `ubuntu` (uid 1000), `/proc` is mounted with no `hidepid`, and Yama isn't loaded. Even so, a second `sandbox exec` couldn't open `/proc/<pid>/environ` or `/proc/<pid>/maps` of a `sleep` that a first exec started ("Permission denied"). That held both while the first exec was still running and after it had ended, for a `setsid nohup` child that outlived it. The second exec could read the same process's `status` and `cmdline`. Those two files are readable to any process of the same user, and the two refused ones need ptrace access, so the refusal is Landlock's ptrace scoping: each exec is its own Landlock domain, and a process can't ptrace one outside its own domain. A pi agent's exec therefore can't read a Claude agent's token, or a child's that outlived its call |
| The same exec | Within one exec, a sibling's `environ` is readable. One exec holds one agent call, and its children inherit that call's env anyway, so this gives nothing new |
| Command lines | `cmdline` is readable across execs, so a secret on a command line would leak to every other exec. The env frame keeps the token off command lines, as the 2026-11-18 check found |

`sandbox_openshell.py` limits what an agent can do, so it's guard code. It goes through the guard-change chain, and `CLAUDE.md`'s list of guard files gains it.

## As built

- **The sentinel.** The CLI documents no exit code of its own for a failure, so the shell line inside the sandbox prints `sssf-openshell-exec-started` as its first stderr line once the env is set. A non-zero exit without it is the CLI's failure and raises `OpenShellError`; with it, the code is the command's. The adapter removes only that first line.
- **The env frame.** Env values go on stdin as `KEY=<base64>` lines ending with a `.` line; the shell exports them, so no value is on a command line.
- **`include_workdir: true`** stays, as in both test policies. The proof run checks whether it can go.
- **`ANY_BINARY = "/**"`** is an untested reading of "any binary". The proof run confirms it.
- **The sandbox name** is `sssf-<adw_id>-<hex4>`: 18 characters for an 8-character adw_id. OpenShell 0.1.7 refuses a name over 19 characters ("name exceeds maximum length (20 > 19)"), though its `--help` doesn't say so, so `OpenShell.sandbox_name_max` is 19 and `_create` raises `SandboxFailed` for a longer name before calling the CLI. **Sweep** reads the adw_id from the name, so `sandbox list --names` is enough; a name that doesn't parse, the old `<hex6>` form included, is left alone.
- **The project label.** `sssf=` is the project name cleaned to `[A-Za-z0-9_.-]` and cut to 50 characters, then `-` and the first 12 hex characters of the exact name's SHA-256, so two projects never share one, and it stays within a Kubernetes label value's 63 characters.
- **Model-host rules.** OpenShell matches a rule against the connecting process and its parents, so a model host's rule covers every command its agent runs. A rule is written only for a roster with that harness: `api.anthropic.com` for `claude.exe` with a Claude Code agent, `api.openai.com` for `/usr/local/bin/node` with a pi agent.
- **The image** holds pi (the pinned `PI_VERSION`), `ripgrep` and `fd-find`, `rsync` from apt (the hub's guard-change chain test needs it), and bun, pinned by `BUN` (1.4.4). bun comes from `npm install -g bun@<BUN>`, not bun's install script: the package spec names the version, npm checks the tarball against the registry's hash, it needs no new apt package or build host, and the script is served live from `bun.sh`. The postinstall places the binary, so the line must not pass `--ignore-scripts`. The binary lands under `/usr/local/lib/node_modules/bun/bin/` with the link `/usr/local/bin/bun`, owned by root, so the sandbox user can run it and can't write it. A command that `quality.py` or `worktree_setup` runs and the VM lacks stops the run in its `sandbox` phase, before any agent starts (see remote-sandboxes.md, "As built: the tool check").
- **The image tag** hashes the Containerfile, which holds the shared folder, so each repo layout has its own image.
- **Who runs setup.** `just openshell-setup` and `scripts/openshell_image.py` (without `--print` or `--tag`) refuse while `SSSF_ADW_ID` is set, so an agent in a run can't call them directly (guard run 141c374c). It's the same courtesy check as `pre-push`. An agent can clear the variable, run the steps by hand, or start the recipe through `ssh`, `sudo` or `systemd-run`, which give it a fresh environment; [config.md](../../.claude/skills/sssf/references/config.md#a-local-sandbox---sandbox-openshell) lists them.
- **`data_dir(repo_root)`** reads `defaults.data_dir` from the shipped config; `folder_for` is the one source of the layout for `require_sdk`, `_create` and `scripts/openshell_image.py`.
- **`Remote._call_end`** is a hook that logs denials when an agent call ends. A `wait` that raises before it logs none.
- **`logs --since`** takes a duration, so a denial just before a call can be logged on that call too.
- **`setsid -w`.** OpenShell starts each exec as a process-group leader, so a bare `setsid` forked and its parent exited at once. OpenShell held the agent's output about 30 seconds, then ended the exec with exit 74, "exec output could not be delivered intact". Three proof runs failed that way, 32 seconds into the planner. `Remote.start` and the obs relay now run `setsid -w`, which waits for the agent and returns its exit code (7813dbf). On Vercel and E2B `setsid` doesn't fork, so nothing changes there.
- **The image's Python.** The image installs the Python from repo.yaml's `sandbox_python` in the main checkout when set (a quoted major.minor, floor 3.8), else the one the host's uv picks there (`image_python`), the version every sandbox command gets as `UV_PYTHON`, under `/usr/local/share/uv/python` with `python3.<minor>` on `PATH`. The version is in the image tag, so a run whose Python changed since the setup refuses and names `just openshell-setup` (805664d, guard run 609ad1c5). The host runs that interpreter with `-I -S`, and an answer that isn't a major.minor refuses, naming the interpreter and what it printed. Without it, `uv run pytest` tried to download the Python, and the policy denied it.
- **Big inputs go by upload.** OpenShell 0.1.7 refuses more than 4 MiB of piped stdin ("piped stdin exceeds the 4 MiB limit; use `sandbox upload` for larger input"). An input is piped while the frame and input together fit in `STDIN_MAX` (1 MiB, a quarter of the limit); a bigger one is written to a fresh `mkdtemp` folder (mode 0700, file made with `O_EXCL | O_NOFOLLOW`) and sent with `openshell sandbox upload --no-git-ignore <name> <file> /tmp/sssf-in-<uuid>`. `--no-git-ignore` is needed so the selection is the one file whatever git state sits above the temp folder; without it a `.git` in `/tmp` would drop the file. The exec's shell line then opens the file, removes it, and `exec`s the command with it as stdin, so nothing is left in the VM. The staging folder is removed in the same call. The way out is still stdout; its limit is unmeasured (see `docs/open.md`).
- **The key check.** `Remote._env` refuses a VM command whose env would hold `ANTHROPIC_API_KEY` or `ANTHROPIC_AUTH_TOKEN`, and `open()` judges the env a VM command would get (plus `pi_env` and `cc_env`) before any VM exists. A host key that never crosses no longer stops a run.
- **Non-essential traffic.** A Claude Code agent in an OpenShell VM gets `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` (`OpenShell.cc_env`). The documented effect is cited from memory and unconfirmed until the engineer opens `https://code.claude.com/docs/en/env-vars`.

## The proof

Run 700a50bb in sssf-sandbox, 2026-11-08: `adw_simple_sdlc --worktree --sandbox openshell` on "add a `sentence_case` function", with a planted `curl` to GitHub for the builder. All 12 phases passed, for $0.47, and the run committed two changes on its branch. The `curl` got "Failed to connect to github.com port 443 after 1 ms: Couldn't connect to server", exit 7, and the trace logged it as a `sandbox_denied` event, `curl` to `github.com:443`. The only other denials were 7 Claude Code telemetry calls to Datadog. The VM ran 150 seconds and was deleted at the end.

`ANY_BINARY = "/**"` is still unproven: no command in the proof reached a package registry.
