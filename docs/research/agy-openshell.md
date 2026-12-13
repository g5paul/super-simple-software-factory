# agy in an OpenShell VM

Research for the design grill on "agy in OpenShell" ([agy-driver.md](../designs/agy-driver.md#agy-in-openshell), line 118). Done 2026-12-13, by reading only. No sandbox was started, no SSSF run, and no real sign-in file was opened. The agy binary ran only as `--version` and `--help`, from `scratch/antigravity-acp/agy-1.5.28/` with an empty HOME.

Sources and how they're cited:

- `M/` is `.claude/skills/sssf/templates/adws/adw_modules/`, `S/` is `.claude/skills/sssf/scripts/`. Lines are as of main at cc1fe1b, design docs included.
- "CL 1.5.x" is agy's own changelog, which the 1.5.28 binary carries as strings. "strings" means the binary's bytes, searched with a byte-context script. "help" means `agy --help`, `agy acp --help` or `agy login --help`.
- "OS help" is the OpenShell 0.1.7 CLI's own `--help` output and strings, at `~/.local/opt/openshell/bin/openshell`. "OS providers" is <https://docs.nvidia.com/openshell/latest/how-it-works/providers/overview> and "OS schema" is <https://docs.nvidia.com/openshell/latest/how-it-works/policies/schema>, both read 2026-12-13. No OpenShell source is on this machine, only its binaries.

## Short answer

agy can run in an OpenShell VM on paper, and nothing found rules it out. Three things are unknown, and a spike has to settle them before a design is worth writing:

1. Whether ACP, which needs a live two-way pipe for the whole call, works over `openshell sandbox exec`. SSSF closes the exec's stdin today right after the env frame, and OpenShell caps an exec's stdin at 4 MiB.
2. Whether a sign-in copied from the host works in the VM, and whether anything short of the long-lived refresh token can go in instead. agy takes no access token by env or flag.
3. Where the judge sits. Every exec in a VM runs as the same user under one Landlock policy, so the folder agentsh keeps unwritable on the host has no equal in the VM.

The binary, the network and the config files are smaller problems, each with a clear way through.

## 1. The binary

**What it is.** The pinned 1.5.28 binary is one file, `antigravity`, 327,418,880 bytes. Its sha256 matches `AGY_SHA256` (`M/agy_guard.py:58`). `file` and `readelf` show an x86-64 PIE ELF, dynamically linked against glibc only: `libc`, `libm`, `libpthread`, `libdl`, `librt` and `libresolv`, interpreter `/lib64/ld-linux-x86-64.so.2`. The highest symbol version it asks for is `GLIBC_2.26`. The image's base is Ubuntu 24.04 (`M/sandbox_openshell.py:162-198`), which ships glibc 2.39, so it loads there. It's a Go program built with cgo and BoringCrypto (strings: `go1.28-20261207-RC00 ... X:fieldtrack,boringcrypto`). No Node or other runtime is bundled beside it.

**Where it comes from.** `just agy-install` downloads `cli_linux_x64.tar.gz` from `storage.googleapis.com/antigravity-public/...`, takes the `antigravity` member, checks the sha256 and places it at `~/.sssf/agy-bin/1.5.28/antigravity`, mode 0555 (`S/agy_install.py` on branch `sssf/5066371a`; `M/agy_guard.py:59-62` there).

**Bake it into the image, don't upload it.** Two reasons:

- An upload lands owned by the sandbox user, mode 644 (openshell-sandbox.md:83, the 22 MB upload check). The agent could then replace the binary between calls. The image already handles this for `claude`, `pi`, `node` and `uv`: root owns everything under `/usr/local`, and the build and `Remote.open` both check that root owns every folder above them (`M/sandbox_openshell.py:10`, `:193`). agy would join that list.
- 327 MB is 15 times the largest upload anyone has tested here (openshell-sandbox.md:83). The image is built once per machine and skill, so the size is paid once.

The image tag hashes the Containerfile (openshell-sandbox.md:108), so the Containerfile line that copies the binary should carry the sha256. A new pin then makes a new tag. The build can copy the file `just agy-install` already checked rather than download it again. OpenShell adds its own check: it records a hash of each executable the first time it opens a connection, and denies later connections if the file changes (OS schema, "binaries").

Whether every image gets agy, or only those for rosters that use it, is a design choice. One image for all keeps one tag per repo layout. It also adds 327 MB to every VM's image.

**Nothing else from the host profile is needed, as far as is known.** On first start agy made `.gemini/antigravity-cli` and `.config/antigravity` itself (`M/agentsh_guard.py:198-202`). During calls it writes `conversations/`, `brain/`, `plugin_cli_shims/`, `cache/`, `cli.log`, the sign-in token and `credential-user-scope` (same lines). The built-in skills are paths in the binary (strings: `/builtin/skills/`, `builtin_skills`). In the spike's runs agy reached only four Google hosts, with no `storage.googleapis.com` (antigravity-acp.md:245-252), so first start downloaded nothing. The same comment says SSSF writes `bin/agentapi` in the profile. Whether agy needs that shim in a fresh VM profile is unknown, and the first spike step shows it.

## 2. The sign-in

**The files, by name.** agy's sign-in is `.gemini/antigravity-cli/antigravity-oauth-token` under its HOME (`M/agy_guard.py:60`). Beside it sit `cache/acp-auth-state.json` and `.config/antigravity/credential-user-scope` (specs/07a72a2b_agy-agentsh-policy_v2.md:68). The binary also names `acp_token.json`, `authstore.enc`, `remote_auth.json` and `mcp_oauth_tokens.json` (antigravity-acp.md:111). Without a D-Bus session bus agy uses file-backed storage instead of the keyring (antigravity-acp.md:110; CL 1.5.27). A VM has no D-Bus, and `agent_agy.child_env` also fakes `SSH_CONNECTION` to force the file store (`M/agent_agy.py:229-230`). The token file is probably JSON: strings show `failed to unmarshal token: %w` beside a sibling name, `jetski-standalone-oauth-token`. Whether it holds the refresh token and client id in clear, or encrypted (`authstore.enc`, strings: `authstore.encodeValue`), is unknown without opening one. Nobody should open the real one. A throwaway account's file can answer it in the spike.

**How refresh works.** The access token lasts an hour, and agy refreshes it ahead of expiry and retries a 401 once (CL 1.5.17). Refresh goes to `https://oauth2.googleapis.com/token` (strings). agy writes the token file back after a refresh, and 1.5.27 fixed "racing or writing non-atomically, which could leave a 0-byte token file" (CL 1.5.27). So it now probably writes by temp file and rename, which needs write access to the folder. How long the sign-in itself lasts is unknown (antigravity-acp.md:116).

**No way to hand agy an access token.** agy has no documented way to take one (antigravity-acp.md:161). The binary has no `GOOGLE_OAUTH_ACCESS_TOKEN` or `GOOGLE_CLOUD_ACCESS_TOKEN` (strings, zero hits). It does read `GEMINI_API_KEY`, `GOOGLE_APPLICATION_CREDENTIALS` and `AGY_ADC_AUTH` (strings), but those are other sign-ins with other billing (below). `agy login` has `--no-browser` and `--status`, and no command prints a token (help).

**The ways in, and what each costs.**

- **Copy the token file into the VM.** The simplest. The file goes in by the stdin frame or upload and lands in a VM profile. agy refreshes there and writes its own copy, and the host's copy is untouched. The agent can read the refresh token, which works from anywhere until revoked. Whether a copy works on another machine at all is unknown (antigravity-acp.md:115). A machine-bound key in `authstore.enc` would break it.
- **Write a file with an access token only.** This is pi's pattern: the host mints a one-hour token and only that crosses (`M/agent_pi.py:419-436`; docs/research/pi-chatgpt-in-vm.md). For agy, SSSF would have to read the refresh token and client id and call Google's token endpoint itself. That breaks SSSF's rule that it never opens the sign-in (decision 14, agy-driver.md:54). It probably also breaks Google's term against using "credentials (such as OAuth tokens) provided by the Antigravity service directly within third-party software" (antigravity-acp.md:96). Whether agy even accepts a file with no refresh token is unknown.
- **An OpenShell provider.** The VM gets a placeholder, and OpenShell's proxy swaps in the real value only in the declared request location, by default the `Authorization` header, only for the profile's endpoints and binaries. Anywhere else it fails closed with 403 `credential_endpoint_mismatch` (OS providers; docs/research/openshell.md:47-52). The gateway can refresh with `oauth2-refresh-token` and never puts the refresh token in the sandbox (OS providers, "Credential Refresh"; OS help, `provider refresh configure`). This is the only way found where no reusable credential enters the VM. It stacks four unknowns. First, agy reads its token from a file, and a placeholder in a file isn't documented. Second, the swap needs TLS inspection (OS providers: "Credential resolution requires HTTP inspection"), so agy must trust OpenShell's CA. Go honors `SSL_CERT_FILE`, which OpenShell sets (docs/research/openshell.md:112), and certificate pinning in agy is unknown. Third, agy sends the token to more than the `Authorization` header: strings show calls to `www.googleapis.com/oauth2/v3/tokeninfo` and `/oauth2/v2/userinfo`, and a token in a query string or body isn't swapped (OS providers: "The proxy does not rewrite ... unsupported bodies"). agy's own refresh posts a form body, so it would fail, and the file's expiry would have to keep agy from trying. Fourth, the gateway needs the refresh token and client id as secret material, which means opening the sign-in and raises the same terms question as the access-token-only file.
- **A Google Cloud sign-in (`AGY_ADC_AUTH`).** OpenShell supports this route directly: `provider create --from-gcloud-adc` and a `google-service-account-jwt` refresh strategy (OS help). It changes the deal: it's billed per token to a Cloud project, falls under the Cloud terms, and "Antigravity doesn't collect telemetry" for it (antigravity-acp.md:100; CL 1.4.1). It isn't the Google AI Pro quota the roster uses today. Whether agy's ADC path accepts a placeholder, or signs its own JWT from a key file, is unknown. This is a grill question more than a spike one, since it would also change decision 1's reason for public repos only (agy-driver.md:41).

**Compared with Claude Code in a VM.** Decision 10 puts `CLAUDE_CODE_OAUTH_TOKEN`, a long-lived `claude setup-token` token, in the agent's env through the stdin frame (openshell-sandbox.md:52; `M/sandbox_remote.py:1379`). The agent can read it. So copying agy's token file in matches the exposure already accepted for Claude Code. pi's access-token path is the better precedent, and agy has no equal to `pi auth print-bearer-token`.

**What an agent in the VM could read.** Everything agy reads, since agy's tool commands are its children in the same exec, user and Landlock domain. With a copied file, that's the refresh token. Another exec's `/proc/<pid>/environ` is closed, but command lines are open across execs (openshell-sandbox.md:92-94), so nothing secret may go on one.

**Better or worse than the host.** Better on two counts. The VM holds no other secret to steal: no `~/.claude`, `~/.ssh` or `.env` (openshell-sandbox.md:51), where the host relies on agentsh's deny rules. A stolen token can only leave through the hosts the policy allows. Worse on none of the exposure itself: on the host the agent can read the token too (specs/07a72a2b_agy-agentsh-policy_v2.md:48). Only the provider route makes it strictly better, by keeping the token out of the VM.

## 3. The network

**The hosts.** agy reached four hosts in the spike's fifth round: `daily-cloudcode-pa.googleapis.com` (75 connections), `aicode.googleapis.com` (30), `www.googleapis.com` (15) and `lh3.googleusercontent.com` (15) (antigravity-acp.md:245-252). The agentsh policy adds `oauth2.googleapis.com` and `accounts.google.com` for refresh (`M/agentsh_guard.py:295-305`). The spike saw no refresh, so those two are by reading only. The model endpoint is `--cloud_code_endpoint`, default `https://daily-cloudcode-pa.googleapis.com` (help).

**Telemetry.** SSSF runs agy with `--disable-telemetry` and `telemetryEnabled: false` (`M/agent_agy.py` `run`; `M/agy_guard.py:652`). Strings name a Clearcut log endpoint, `https://play.googleapis.com/log?format=json`, near `clearcut_proxy`. Leave it out of the policy. A denial for it in the trace would show telemetry wasn't off.

**How the policy would allow them.** OpenShell rules name a binary, and "a binary matches the executable that opens the connection or any of its parent processes" (OS schema). SSSF already writes one model-host rule per harness in the roster, `api.anthropic.com` for `claude.exe` and `api.openai.com` for `node` (`M/sandbox_openshell.py:205-230`; openshell-sandbox.md:106). An agy rule would name the baked binary's path with the hosts above. Two consequences:

- Every command agy runs inherits the rule, so the agent's own commands can reach the Google hosts. This matches the host, where agentsh allows them to the whole wrap.
- A Claude Code agent in the same VM can't reach Google's hosts, and agy can't reach `api.anthropic.com`, since neither is the other's parent.

OpenShell can do something agentsh can't here. With `protocol: rest`, a rule can limit methods and path globs (OS schema). `www.googleapis.com` also serves the Cloud Storage upload API, an open way out today (docs/open.md:62). Strings suggest agy uses it for `/oauth2/v2/userinfo` and `/oauth2/v3/tokeninfo`. If the spike's log shows only those paths, the rule can allow just `/oauth2/**` there and close the upload route. `lh3.googleusercontent.com` serves profile pictures, so GET-only should do. Both are unknown until the paths are logged.

Two network unknowns: whether agy's Go client, which speaks HTTP/2 (CL 1.5.8), works through OpenShell's inspecting proxy, and whether OpenShell inspects HTTP/2 at all (OS schema lists `rest` and others, not HTTP/2). agy also runs a local server on `127.0.0.1:4713` (strings). Loopback inside the VM is allowed (OS schema), and it doesn't leave the VM. Since 1.5.27 shell commands can't call its sign-in actions (CL 1.5.27).

## 4. Hooks and the judge

**Today on the host.** agy runs the PreToolUse hook, `/usr/bin/python3 -I <agy-bin>/hook/agy_hook.py`, a stdlib relay. It connects to `<calls>/<session>/hook.sock`, and SSSF's own process judges there with the refuse rules, `permissions`, `secret_files` and the tool table (decision 18, agy-driver.md:58; `M/agy_hook.py`; `M/agy_guard.py:390-420`). The client judges ACP permission requests with the same judge. A tool call with no hook record stops the run (decision 22, agy-driver.md:62). agentsh keeps the call folder unwritable inside the wrap (`M/agentsh_guard.py:200-202`). A broken hook fails open in agy (antigravity-acp.md:268), so the record check is the backstop.

**What's different in a VM.** Every exec runs as `ubuntu`, uid 1000 (openshell-sandbox.md:92), and one sandbox has one filesystem policy. The schema has no per-binary file paths (OS schema). Landlock grants only add up, so a read-only path inside a writable one can't be made. A folder the judge or a bridge can write, the agent can write too. That means the agent could unlink `hook.sock` and bind its own server that allows everything. Execs are separate Landlock domains, which closes another exec's `environ` (openshell-sandbox.md:92). Whether that scoping also stops signals across execs, which would keep an agent from killing a judge in another exec, is unknown.

**The Claude Code precedent.** Claude Code's refuse hook already runs inside the VM, from root-owned files under `/usr/local/share/sssf` that the policy reads and never writes (`M/sandbox_openshell.py:10`). So a judge in the VM is the existing pattern. It fails closed because Claude Code blocks on the hook's answer, and a dead hook is a refused call. agy fails open, which is why decision 18 moved the judge out to SSSF.

**Where the pieces could run.**

- **Judge in the VM.** A judge process in its own exec, from root-owned image code, with a relay socket the agent can also reach. It needs SSSF's real modules and their dependencies in the VM, not just the stdlib refuse script. Its records would be in the VM, where the agent can tamper with them. Weakest.
- **Relay out to the host, one exec.** The exec's main process is a small stdlib bridge from the image. It starts `agy acp` as a child and carries both ACP and hook messages over the one exec's stdin and stdout, framed. The judge and the record set stay in SSSF's host process, as today. If the agent kills the bridge, the call's stream ends, and the call fails closed. If the agent replaces `hook.sock`, agy's hooks go to the fake, but the host still sees every `tool_call` over ACP and finds no record, so decision 22 stops the run. The tool call that got through has already run by then, which is worse than the host. The bridge could narrow that window by checking the socket's inode before each answer. This option keeps decisions 18 and 22 nearly whole.
- **Relay out to the host, a second exec.** A bridge in its own exec, so the hook path doesn't share agy's pipe. It has the same socket exposure. It adds a second stream and its own 4 MiB stdin budget, and buys nothing over one exec except simpler framing.

OpenShell has no way for the VM to call a host service. `forward service` runs the other way, host port to VM loopback (OS help), and the policy "never authorizes an outbound endpoint whose destination is loopback, link-local, or unspecified" (OS schema). So any relay out goes over a stream the host opened: an exec, or SSH.

**What exec allows.** Output streams line by line, stdin reaches the command, and a quiet 70-second command is fine (openshell-sandbox.md:71-75). Nobody has tested a back-and-forth exchange: the stdin check piped lines to `cat` and read to the end. SSSF's `create_process` writes the env frame and closes stdin (`M/sandbox_openshell.py:436-442`), so the driver would need a new kind of process that keeps it open. The CLI caps an exec's stdin at 4 MiB in total, and its message for a streamed input says "the command may have processed partial input" (OS help strings). An ACP call's host-to-VM traffic is the prompt plus small replies, well under that, but the driver must count the bytes and fail closed before the cap. OS help strings also include "stdin sender is held until EOF", whose meaning for a live pipe is unknown. The fallback is SSH: `openshell sandbox ssh-config` and `openshell ssh-proxy` give an ordinary SSH session (OS help). Whether an SSH session gets the same Landlock and network policy as an exec is unknown.

## 5. The profile's unwritable files

On the host, agentsh denies writes to the profile's `.gemini/config/**` (`hooks.json`, `mcp_config.json`), `antigravity-cli/settings.json`, `bin/**`, `builtin/**` and the workspace's `.agents/**` (`AGY_CONFIG`, `M/agentsh_guard.py:208-212`). In the VM:

- **Root-owned image files beat policy paths.** The sandbox user can't write a root-owned file in a root-owned folder whatever the Landlock policy says. That's how the guard folder works today (`M/sandbox_openshell.py:10`). `write_profile` writes the same content on every machine apart from the calls path (`M/agy_guard.py:642-661`), so `hooks.json` can be baked. agy takes `--gemini-dir` and `--app-data-dir` (help), so the profile can live under `/usr/local/share/sssf/agy/` with `.gemini/config/` root-owned.
- **The catch is `settings.json`.** It lives in `antigravity-cli/`, the same folder agy writes its token, `conversations/` and `cache/` into. A root-owned `antigravity-cli/` stops agy writing its token, and a writable one lets the agent rewrite `settings.json`. A read-only file inside a writable folder can't be made with Landlock either, since grants add up. Three ways round it, each unknown: agy's `--settings` flag, "Settings for this session only, never saved" (help), if `agy acp` accepts it and it overrides the file; pointing `--app-data-dir` at a writable folder while `settings.json` comes from `--settings`; or no `settings.json` at all plus a check before each call that none appeared.
- **The check before each call is the proven fallback.** Claude Code agents in a VM already work this way. `session.ensure` snapshots the settings files at run start, and `run` compares them before every call, VM included (`M/agent_cc.py:325-350`). agy's `settings.json`, `hooks.json` and the clone's `.agents/` fit the same check. It catches a change between calls, not one made and used within a call. Whether agy rereads `settings.json` or `.agents/` during a session is unknown.
- **`.agents/` in the clone.** The clone sits in the writable workdir, so Landlock can't protect it. `permissions.FACTORY_FILES` still refuses a commit that touches it (`M/permissions.py:2110`), so nothing reaches the branch. The before-each-call check covers later calls in the same VM.

## 6. What changes in SSSF, roughly

Modules:

- `M/sandbox_openshell.py`: the Containerfile copies the agy binary root-owned, with its hash, adds it to `owner_check_line`, and bakes the profile's config. `policy()` gains an agy rule for its hosts, with path limits if the spike allows them. An `agy_env` sits beside `cc_env` and `pi_env`. `create_process`, or a new sibling, keeps stdin open for ACP.
- `M/sandbox_remote.py`: `AGENT_BINS` and `start()` learn agy, and how its sign-in crosses: a file written in the VM rather than an env var, which `_env`'s key check doesn't cover yet. `harnesses()` too.
- `M/agent_agy.py`: `check_run` and `run` stop refusing every sandbox (`HOST_ONLY`). The ACP transport runs over a VM stream instead of a local pipe under agentsh. `child_env` uses VM paths.
- `M/agy_guard.py`: `HOST_ONLY`, `refuse_roster`, `write_profile` and `install_hook` for a baked profile, and `HookServer` fed from a bridge stream instead of a Unix socket.
- `M/agy_hook.py` is unchanged if a bridge in the VM keeps the socket. A new stdlib bridge goes in the image and the guard folder.
- `M/sandbox.py` `check_roster` (line 100), `M/repo_settings.py` (which refuses `local_guard: agentsh` with any sandbox, openshell-sandbox.md:44), `S/openshell_image.py`, and `S/agy_login.py` if the VM gets its own sign-in.
- Every one of these is guard code (CLAUDE.md), so each goes through the guard-change chain.

Decisions in agy-driver.md that change:

- 2, host only (line 42): it gains an OpenShell mode.
- 6, the dedicated profile (line 46): a baked profile in the image, and a per-run copy of the sign-in, or none.
- 14, a lapsed sign-in stops the run (line 54): the check moves to whatever crosses into the VM.
- 15, the agentsh policy (line 55): an OpenShell rule takes its place in the VM.
- 18 and 22, where the relay and judge run (lines 58, 62): the transport changes, and the record check becomes the main defence against a replaced socket.
- 26, parallel calls share the profile (line 67): in a VM, the copies share one VM-side profile, and the local server's fixed port needs checking.
- 1, public repos only (line 41), only if the grill takes up the Cloud sign-in.

In openshell-sandbox.md: decision 3's network rules gain the agy rule, and decision 10's token passing gains a file case.

## 7. What a spike must settle, in order

Each step needs the one before it. Use a throwaway Google account for steps 3 on, never the engineer's sign-in.

1. **agy starts in the image.** In a throwaway sandbox from an image with the binary baked in: `--version`, then `agy acp` with an empty profile and `--gemini-dir`, sending one `initialize`. Watch `openshell logs --source sandbox` for each path and host it's denied. This shows whether `bin/agentapi` or anything else must be in the profile.
2. **ACP over exec.** A long exec with interleaved messages both ways, first with the fake agent from decision 21, then with agy. Measure the round trip and check what happens near the 4 MiB stdin cap. If exec can't carry it, try the same over `openshell sandbox ssh-config`, and check that SSH gets the same policy.
3. **The sign-in.** Copy the throwaway account's token file into a VM profile and run one prompt. Does it authenticate, or is it bound to the machine? Then: does agy write the file back, and by rename? Then the access-token-only variant, then a provider placeholder through TLS inspection: does agy trust the CA, and which requests carry the token outside `Authorization`?
4. **The network.** With `protocol: rest`, log every host, method and path agy uses, including a refresh past the hour and a `search_web`. Confirm no Clearcut call with telemetry off, and that HTTP/2 works through the proxy.
5. **The hook path.** Build the chosen relay. From an agent command, try to unlink and replace `hook.sock`, kill the bridge, and kill a process in another exec. Confirm decision 22 catches each one.
6. **The config.** Does `agy acp` take `--settings`, and does it override `settings.json`? Does agy write `settings.json` itself during a call? Does a root-owned `.gemini/config/` load?
7. **Parallel calls and long calls.** Two agy calls in one VM sharing the profile and port 4713. One call past the access token's hour.
