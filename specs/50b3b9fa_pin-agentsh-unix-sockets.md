# Pin agentsh build f04de696, which judges Unix sockets in ptrace mode

Guard run 50b3b9fa. Step 3a2 of the agy build in `docs/designs/agy-driver.md` ("The hook transport"). The build is recorded in `docs/designs/agentsh-local-sandbox.md`, "The Unix socket build, 2026-12-11".

## Summary

SSSF pins one agentsh binary by sha256. The pinned build, `05b3777f`, never reads a policy's `unix_socket_rules` in ptrace mode, so the `agy` hook relay can't connect to its call's `hook.sock`. Build `f04de696` on `export/ae304995` reads them, and also refuses every bind no network rule allows.

This run:

1. moves the pin to the new build;
2. makes `agy_hook_socket()` return a glob in the clean form the new handler needs, and refuse a home folder with a `..` component;
3. adds no bind rule, and says so in `config.md`;
4. shows a denied Unix socket's address in the trace row;
5. updates `config.md` and `docs/guide/install.md`.

| | |
|---|---|
| Commit | `f04de696` on `export/ae304995` in `~/github/agentsh` |
| Version | `0.20.6-dev.fork+f04de696` |
| sha256 | `4a47b236eb7b02558c081bd9222657d8a8c7bea57518198ec924ce64ccc3ab00` |

## What the planner found

- **The policies carry no pin line.** The request's bar says the Claude Code and pi policies are the same as on `main` "apart from the pin line in the header". `policy_text()` writes no pin. The pin line is the last line of the server config, written by `render_config()`. So the two policies must be the same as on `main` with no exception, and the server config must differ from `main`'s only in the sha256 on its last line. The tests below check both.
- **The policy baseline already exists.** `BASELINE_22E1AF0` in `.claude/skills/sssf/tests/test_agentsh_guard.py` holds the sha256 of both policies, for the default settings and for a `repo.yaml` with every setting. `test_the_other_two_policies_do_not_move_from_22e1af0` passed on `ec02603` in this planning run, so those hashes are also `main`'s text. That test and its table must stay untouched.
- **`Path.home()` already cleans most forms.** With `HOME` set to `/home/u/`, `/home//u` or `/home/./u`, `str(Path.home())` is `/home/u` on this machine's Python. Two forms get through: `//home/u` stays `//home/u` (pathlib and `os.path.normpath` both keep two leading slashes, and Go's `path.Clean` doesn't), and `/home/x/../u` stays as it is. So the clean must be by components, not `os.path.normpath`.
- **The `agy` policy's text doesn't move for a clean home.** For `/home/u` the rendered glob is the same string as on `main`.
- **The fork's source could not be read from this run** (`~/github/agentsh` isn't readable inside the agent's wrap). Every statement about the build comes from the request and the two design docs. One thing stays unchecked: whether the new build's policy loader accepts `listen` in a Unix rule's `operations` (`UNIX_OPS`). It is under "For the engineer".
- **The hub's own copy is protected.** `adws/adw_modules/agentsh_guard.py` is the copy the hub's runs load. It is under `adws/`, so the builder can't change it. Until the engineer restamps the hub, the hub's runs keep the old pin.

## Threat model

The agent runs as the engineer's own user, inside `agentsh wrap`, in ptrace mode.

What the agent can do that matters here:

- Call `connect`, `bind`, `sendto` and `sendmsg` on any Unix socket path or abstract name, and choose that address: up to 108 bytes, any bytes for an abstract name. The address reaches the trace row.
- Write `..`, `.`, `//` or a link into a socket path, to make a glob match a path the kernel resolves elsewhere.
- Bind a TCP or UDP port, to listen on the engineer's network.
- Under the `agy` policy, connect to any call's `hook.sock` from any process in the wrap.
- Edit `agentsh_guard.py` in the checkout, including `PINNED_SHA256`.

What this guard does about each:

- The build denies every Unix socket operation no rule allows. The only allow in any SSSF policy is `connect` on `<home>/.sssf/agy-calls/*/hook.sock`, in the `agy` policy.
- The build's handler refuses a path with `..` and a relative path, and cleans the rest, before the rule engine sees it. SSSF's glob is rendered in clean form so it can match.
- No SSSF policy names `bind` in a network rule, so the build refuses every TCP and UDP bind.
- `check_machine` compares the binary's sha256 with `PINNED_SHA256`, and the pin line in the installed, root-owned config makes an edited pin refuse as "differs".

What it can't stop at this level:

- The pin is a hash SSSF reads from its own checkout. The check trusts the root-owned config and binary, and it runs before the agent, not during.
- SSSF can't see what the kernel resolves. A link in the path below the home folder is the build's to judge. SSSF makes the call folders from outside the wrap, and no policy lets an agent write there.
- Any process in the wrap can still connect to a call's `hook.sock`.
- The trace row is advice. A denial event agentsh drops never reaches it.

## Baseline

`main` at `ec02603` ("Brief the guard run that pins agentsh build f04de696"). Every finding is judged against that commit.

At the baseline:

- `PINNED_SHA256` is `603dbf1495da87c28be301f607efd00c66fb250633334204a0b04c2f10df1747`, build `05b3777f` on `sssf/links-listing`.
- `agy_hook_socket()` refuses a relative home and returns `glob_escape(os.path.join(home, AGY_CALLS)) + "/*/hook.sock"` with `home = str(Path.home())`, not cleaned.
- `_take` builds an `other_denials` row's `path` from `event.path`, `fields.path`, `event.domain`, `fields.domain`, then the command text. A Unix socket denial has none, so its row has an empty path.
- The Claude Code and pi policies hash to the four values in `BASELINE_22E1AF0`.
- Only `ptrace_execve` denials with a rule name count toward the three-refusal stop.

## Bar

Must do:

1. **The pin.** `check_machine` accepts a binary whose sha256 is `PINNED_SHA256` and refuses any other, as now. `PINNED_SHA256` is the new sha256. No test asserts its value. Nothing else in `check_machine` changes.
2. **The Claude Code and pi policies are byte for byte the same as on `ec02603`.** `BASELINE_22E1AF0` and its test stay as they are. The rendered server config differs from `ec02603`'s only in the sha256 on the pin line.
3. **The `agy` policy's Unix rules,** in this order:
   - `sssf-no-agentsh-socket`: deny, `/run/agentsh` and `/run/agentsh/**`, operations `connect`, `bind`, `listen`, `sendto`;
   - `sssf-agy-hook-socket`: allow, `connect` only, `<home>/.sssf/agy-calls/*/hook.sock`;
   - `sssf-unix-connect-deny`: deny, `connect` and `sendto`, `/` and `/**`.
   The rendered `connect` glob is absolute, has no `.`, `..` or empty component, and holds no `${`.
4. **`agy_hook_socket()`** returns the same glob for `/home/u`, `/home/u/`, `/home//u`, `/home/./u` and `//home/u`, and raises `AgentshRefused` for `home/u` and `/home/x/../u`.
5. **The trace.** A `ptrace_network` deny event with `fields.family: unix` and `fields.address: /run/user/1000/bus` gives an `other_denials` row whose `path` is `/run/user/1000/bus`. It is not counted. A TCP deny event gives the same row as on `ec02603`.
6. **No bind rule** in any policy.
7. The hub suite passes.

Must never, against the baseline:

- Count a Unix socket denial, or any network denial, toward the three-refusal stop.
- Let any policy allow a Unix socket operation other than `connect` on the `agy` hook glob.
- Render a socket glob from a home folder with a `..` component, or a relative one.
- Change a byte of the Claude Code or pi policy.
- Keep an agent file, run agent code, or delete or overwrite an engineer file, where the baseline does otherwise. This change adds no file operation and starts no process.

## Out of scope

Old holes this change leaves open. A reviewer should file them as old.

- Any process in the wrap can connect to a call's `hook.sock` and ask the judge (in `config.md`'s `agy` known limits).
- A denied connection's address is still missing from a TCP or UDP row (`docs/open.md`). Only `family: unix` events use `fields.address`.
- A trace row's `path` is agent-chosen text, not escaped. That holds for file paths at the baseline, and now for a socket address of up to 108 bytes.
- An abstract socket name (`@name`) matches no SSSF rule, so the build denies it as `default-deny-unix`. SSSF adds no rule for it and no test of the build's own matching.
- Whether a link in a socket path is judged where the kernel lands is the build's matter.
- The `agy` policy is per user: one rendered for one home doesn't fit another's.
- Tests that start a server on a port fail in an agent's shell under the new build. No policy rule is added for them. The smoke run decides.
- The hub's tests marked `host_only` still can't pass inside the wrap (`docs/open.md`).
- No roster can select `agy`, and no `agy` policy is installed. The driver is run 3b.
- `docs/designs/agentsh/deny-policy.py` and the comments at `agentsh_guard.py` lines 119 to 124 name build `05b3777f` as the build where a behaviour began. They stay, since they are still true.

## Files to change

All paths are from the repo root.

- `.claude/skills/sssf/templates/adws/adw_modules/agentsh_guard.py`
- `.claude/skills/sssf/tests/test_agentsh_guard.py`
- `.claude/skills/sssf/references/config.md`
- `docs/guide/install.md`
- `docs/designs/agentsh-local-sandbox.md`

No other file. Don't touch `adws/` (see "For the engineer"), `app_docs/`, `docs/open.md` or `specs/`.

## Steps

### 1. The pin, in `.claude/skills/sssf/templates/adws/adw_modules/agentsh_guard.py`

Line 47 becomes:

```python
PINNED_SHA256 = "4a47b236eb7b02558c081bd9222657d8a8c7bea57518198ec924ce64ccc3ab00"   # build f04de696 on export/ae304995
```

Change nothing in `check_machine` or `render_config`.

### 2. `agy_hook_socket()`, same file

Replace the body so it cleans by components. Keep the name, the signature and the return type (`list[str]`).

```python
def agy_hook_socket() -> list[str]:
    home = str(Path.home())
    if not home.startswith("/"):
        raise AgentshRefused(...)          # the message it has now
    parts = home.split("/")
    if ".." in parts:
        raise AgentshRefused(
            f"the home folder {home!r} has a `..` component, so the agy socket rule can't name it: "
            "the folder `..` reaches through a link can differ from the one the cleaned path names. "
            "Set HOME to the folder's real path")
    clean = "/" + "/".join(p for p in parts if p not in ("", "."))
    return [f"{glob_escape(os.path.join(clean, AGY_CALLS))}/*/hook.sock"]
```

- Don't use `os.path.normpath` or `Path`: both keep `//home/u`, and `normpath` folds `..`.
- A home of `/` gives `/.sssf/agy-calls/*/hook.sock`.
- `glob_escape` stays, after the clean.

Rewrite the comment above the function (lines 213 to 217) and its docstring. They say, in place of "run 3b's smoke test confirms it":

- from build `f04de696`, ptrace mode judges a Unix socket with `unix_socket_rules`: connect as `connect`, bind as `bind`, `sendto` and `sendmsg` as `sendto`, and only an explicit allow passes;
- the handler refuses a path with a `..` component (`unix-path-dotdot`) and a relative one (`unix-path-relative`), and cleans the rest, before the engine sees it;
- the engine's `*` matches `.`, `..` and an empty component, which is why the handler refuses and cleans first. A glob that isn't in clean form can never match, so this one is rendered clean;
- a home with `..` is refused, because cleaning `..` can name a different folder than the kernel reaches through a link;
- agentsh fills in `${HOME}` in file and network rules only (keep this sentence).

### 3. `unix_socket_rules()`, same file

The rules it returns don't change. Rewrite the docstring and the comment on the last rule:

- Drop "Whether ptrace mode reads these rules at all is unproven until run 3b's smoke test; if it doesn't, ...".
- Say: build `f04de696` reads these rules in ptrace mode. A policy with no Unix rules, which is what Claude Code and pi get, denies every Unix socket operation as `default-deny-unix`. Under `agy`, an operation no rule names is denied the same way.
- The last rule's comment, now "Keeps every other connect and sendto denied if this build allows one that matches no rule", becomes: the build denies these by default; the rule stays so the denial names an SSSF rule and the policy text doesn't move.

### 4. `_take`, same file

In the `else` branch that appends to `other_denials`, use the socket's address for a Unix event. Put it after `domain` and before the command text, so no other event's row changes:

```python
address = fields.get("address") if fields.get("family") == "unix" else None
...
"path": str(event.get("path") or fields.get("path") or event.get("domain")
            or fields.get("domain")
            or (address if isinstance(address, str) else "")
            or command),
```

Update the branch's comment: file, network, Unix socket and unnamed exec denials are traced, never counted. Change nothing in the `if` above it, in `close()` or in `breach()`.

### 5. Tests, in `.claude/skills/sssf/tests/test_agentsh_guard.py`

Build every config from the shipped `sssf.config.yaml` (the `cfg` and `machine` fixtures already do). Add no test-only config. Don't edit `BASELINE_22E1AF0` or `test_the_other_two_policies_do_not_move_from_22e1af0`.

**a. The helper `unix_decision`** models the new build. Change it so that:

- a path with a `..` component returns `("unix-path-dotdot", "deny")`;
- a path that doesn't start with `/` returns `("unix-path-relative", "deny")`;
- any other path is cleaned by components (drop `""` and `.`) before matching;
- no matching rule returns `("default-deny-unix", "deny")` for every operation.

Its docstring says it follows build `f04de696` as the request describes it. Then update the assertions that relied on the old fallback:

- `test_the_agy_hook_socket_is_the_only_connect_allowed` and `test_the_agy_deny_rule_names_sendto`: `unix_decision(text, "/tmp/x.sock", "bind")` is `("default-deny-unix", "deny")`.
- `test_the_other_two_policies_have_no_unix_socket_rules`: the hook socket gets `("default-deny-unix", "deny")`, for `connect`, `bind` and `sendto`.

**b. New tests for the `agy` rules.**

- `test_the_agy_unix_rules_are_three_in_order`: the three rules by name, decision, operations and paths, as in the bar's item 3, with `HOME=/home/u`.
- `test_the_agy_connect_glob_is_absolute_and_clean`: the allow rule's one path starts with `/`, none of its components is `""`, `.` or `..`, and `"${"` isn't in it.
- `test_agy_hook_socket_is_the_same_for_every_spelling_of_home`, parametrized over `/home/u`, `/home/u/`, `/home//u`, `/home/./u` and `//home/u` with `monkeypatch.setenv("HOME", ...)`: `agentsh_guard.agy_hook_socket()` equals `["/home/u/.sssf/agy-calls/*/hook.sock"]`.
- `test_agy_hook_socket_refuses_a_home_it_cannot_clean`, parametrized over `home/u` and `/home/x/../u`: raises `AgentshRefused`. For each, the Claude Code and pi policies still render and hash to `BASELINE_22E1AF0[("default", harness)]`, as `test_a_relative_home_refuses_the_agy_policy_only` does now.
- `test_a_path_the_handler_refuses_or_cleans`: with the helper, `<call>/../sess-1/hook.sock` is `unix-path-dotdot`, a relative path is `unix-path-relative`, and `/home/u//.sssf/agy-calls/./sess-1/hook.sock` is allowed by `sssf-agy-hook-socket`.

**c. New tests for the pin and the unmoved text.** Each monkeypatches `PINNED_SHA256`. None asserts its real value.

- `test_the_pin_is_not_in_a_policy`, parametrized over `claude_code` and `pi`: render the policy with `PINNED_SHA256` set to `"ab" * 32`, then to `"cd" * 32`. The two texts are equal, and neither value is in the text.
- `test_a_new_pin_changes_only_the_sha_on_the_config_s_pin_line`: `render_config(template, ["a"])` under `"ab" * 32`, with that string replaced by `"cd" * 32`, equals `render_config` under `"cd" * 32`. The two differ in exactly one line, the last.
- The refusal of another build's sha256 and the acceptance of the pinned one are already covered by `test_each_machine_refusal_fires_before_an_agent_starts` and `test_an_edited_pin_constant_refuses`. Leave them as they are.

**d. New tests for the trace.**

- `test_a_unix_socket_denial_shows_its_socket_and_is_not_counted`. Not `host_only`: it calls `_take` and needs no service. Make the process as `bare` does (`bare(None)` works, since `bare` doesn't use its argument). Feed:

  ```python
  {"id": "u1", "type": "ptrace_network",
   "fields": {"decision": "deny", "rule": "default-deny-unix", "address": "/run/user/1000/bus",
              "operation": "connect", "family": "unix", "unix_operation": "connect"}}
  ```

  Assert `process.other_denials == [{"type": "ptrace_network", "path": "/run/user/1000/bus", "rule": "default-deny-unix"}]`, `process.counted == 0`, `process.tripped is False`, `process.tally.total == 0` and `agentsh_guard.breach(process) is None`. Feed four of them with different ids and assert the same: nothing counts.
- `test_a_tcp_denial_s_row_is_unchanged`. Same shape, not `host_only`. Two events: `fields` with `decision: deny`, `rule: default-deny-network`, `address: 10.0.0.1:443`, once with `family: inet` and once with no `family`. Each row's `path` is `""`, as on `ec02603`. A third event with `fields.domain: example.com` and `family: inet` gives `path == "example.com"`. A fourth, `family: unix` with an `address` that is not a string (a list), gives `path == ""`.
- `test_a_unix_socket_denial_reaches_the_traced_event`. Marked `host_only`, with the comment line the other `host_only` tests carry directly above the marker. Follow `test_drops_by_type_reach_the_event_and_the_traced_payload`: put the Unix event in `service.events`, call `_closed(machine, events)`, and assert the `agentsh_denials` event's `denials` holds `{"type": "ptrace_network", "path": "/run/user/1000/bus", "rule": "default-deny-unix", "count": 1}` and that `agentsh_guard.check_stopped(process, "b")` doesn't raise.

### 6. `.claude/skills/sssf/references/config.md`, in "Running local agents under agentsh, `local_guard`"

- **The build sentence** (the paragraph that starts "It's opt-in", at "It needs agentsh"). Name `0.20.6-dev.fork+f04de696`, the fork's commit `f04de696` on `export/ae304995`. Add to the list of what earlier builds did: they never read a policy's `unix_socket_rules` in ptrace mode, so the `agy` hook couldn't reach SSSF, and they let a bind through on any port an allow rule named, `0.0.0.0` included. Keep the rest of the list. Replace the two sentences about `/usr/bin` links under old policies with: the Claude Code and pi policies didn't change for this build, but the server config's pin line did, so install the build and run `just agentsh-install` together; a run refuses while either differs.
- **Binds, a new short paragraph after it.** Under `local_guard: agentsh` an agent can't bind a TCP or UDP socket: no SSSF policy has a rule naming `bind`, and the build refuses a bind no rule allows (`default-deny-bind` in the trace). So a test that starts a server on a port fails inside an agent's shell. The checks SSSF runs itself (`quality.py`) aren't wrapped, so they still pass there. Claude Code and pi agents can't connect, bind or send to any Unix socket either, as before; the trace now names the rule `default-deny-unix`.
- **The `agy` bullet "The socket rule".** Keep the first two sentences. Replace everything from "`*` stays for the session folder" to the end of the bullet with what the build does: it reads these rules in ptrace mode; only an explicit allow passes, and an operation no rule names is denied as `default-deny-unix`; the handler refuses a path with `..` or a relative path and cleans the rest before matching; so SSSF renders the glob in clean form, and normalises a home folder written with a trailing `/`, `//` or `/./`; a home folder with a `..` component refuses the `agy` policy, because the cleaned path can name a different folder than the kernel reaches through a link.
- **The trace sentence** ("Denied file and network access goes to the trace with its path and never counts."). Add: a denied Unix socket shows the socket's path, or `@name` for an abstract one.
- Leave the `agy` bullet "Known limits" as it is. Its two mentions of run 3b's smoke test are about other things.

### 7. `docs/guide/install.md`

- The agentsh row of the tools table: `0.20.6-dev.fork+f04de696`.
- The pins table's row "The agentsh build": sha256 `4a47b236…c3ab00`, commit `f04de696` on the fork's `export/ae304995`.

### 8. `docs/designs/agentsh-local-sandbox.md`

In "The Unix socket build, 2026-12-11", after the paragraph that starts "Not installed.", add one paragraph: guard run 50b3b9fa pinned the build, added no bind rule (the engineer chose to let the smoke run show whether a harness or a check needs one), and rendered the `agy` socket glob in clean form. The install and the smoke run are still to do. Change nothing else there.

## Docs this change makes out of date

- `.claude/skills/sssf/references/config.md`: step 6.
- `docs/guide/install.md`: step 7.
- `docs/designs/agentsh-local-sandbox.md`: step 8.
- Docstrings and comments in `agentsh_guard.py`: steps 2 to 4.
- The repo keeps no CHANGELOG.
- For the documenter: no `app_docs/` write-up is edited. Older write-ups that name build `05b3777f` as the pinned build, or say the `agy` socket rule is unproven, describe the behaviour before this run. Note that in this run's write-up.
- `docs/open.md` and `docs/designs/agy-driver.md` are the engineer's, after the install.

## Verification

Run from the repo root. Judge each by its exit status.

1. The targeted guard tests, inside or outside the wrap:

   ```
   uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agentsh_guard.py -q -p no:cacheprovider -m "not pushes and not host_only" -k "22e1af0 or agy or unix or pin or traced or tcp_denial"
   ```

   On `ec02603` this selects 46 tests and passes. After the build it must pass with the new tests among them.

2. The hub suite, which is the repo's own `test` block in `quality.py` and runs outside the wrap:

   ```
   uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests -q -p no:cacheprovider
   ```

   It runs the `host_only` test from step 5d too. Inside an agent's shell, add `-m "not pushes and not host_only"`.

3. By reading the diff:
   - `BASELINE_22E1AF0` and its test are untouched;
   - `check_machine`, `render_config`, `close` and `breach` are untouched;
   - no policy constant gained a `bind`;
   - no test asserts the value of `PINNED_SHA256`;
   - nothing under `adws/`, `app_docs/`, `specs/` or `docs/open.md` changed.

## For the engineer

After the merge, in this order:

1. **Restamp the hub from the skill.** `adws/adw_modules/agentsh_guard.py` is the copy the hub's runs load, and it is protected, so the builder left it. Until it is restamped the hub keeps pin `05b3777f` and keeps running; once it is, `check_machine` refuses every agentsh-guarded run in the hub until step 2 is done. sssf-sandbox gets the new pin with its next `sssf-update`.
2. **Install the build and the policies together, straight after.** The binary from `~/.local/share/agentsh-builds/unix-sockets/out1/`, then `just agentsh-install` and the sudo lines it prints, for the hub and for sssf-sandbox. The policies' text is the same, and the server config's pin line differs.
3. **The smoke run in sssf-sandbox:** a ticket chain under `local_guard: agentsh` with the Claude roster. Watch the trace for `default-deny-bind` and `default-deny-unix` rows. A Unix row now shows its socket.
4. **Check `listen`.** `sssf-no-agentsh-socket` names `connect`, `bind`, `listen` and `sendto`. The request says the build denies any operation other than connect, bind and sendto as `unix-op-unsupported`. This run couldn't read the fork, so it is unchecked whether the policy loader accepts `listen` in a rule's `operations`. No `agy` policy is installed, so nothing fails today. Check it in the fork, or load a rendered `agy` policy on the new build, before run 3b.
5. **`docs/open.md`:** the bind row (installed, and what the smoke run showed) and the agy transport row move on. `docs/designs/agy-driver.md`'s step 3 is done by this run.
