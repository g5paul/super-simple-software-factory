# Pin agentsh build f04de696, which judges Unix sockets in ptrace mode

Start from `main`. Step 3a2 of the agy build in `docs/designs/agy-driver.md`. The design's section "The hook transport" says why, and `docs/designs/agentsh-local-sandbox.md`'s section "The Unix socket build, 2026-12-11" has the build.

## The problem

SSSF runs agentsh in ptrace mode. On the pinned build, `05b3777f`, the tracer judges a connect, bind or datagram send to a Unix socket with the network rules, and never reads a policy's `unix_socket_rules`. No network rule matches a path, so every Unix socket gets the network default deny. The agy hook relay from guard runs d99ffd43 and fd91390e connects to `~/.sssf/agy-calls/<id>/hook.sock`, and the `agy` policy allows that connect with a Unix socket rule (`unix_socket_rules()` in `agentsh_guard.py`). On 05b3777f that rule is dead, so the relay can't connect and every `agy` tool call gets a deny. That fails closed, but agy can't work.

## Before this run: the fork build

| | |
|---|---|
| Commit | `f04de696` on `export/ae304995` in `~/github/agentsh`: `sssf/links-listing` (05b3777f), then the bind fix from run 3c724f0e (`73f29e22`, `e21fc6aa`), then run ae304995's change |
| Version | `0.20.6-dev.fork+f04de696` |
| sha256 | `4a47b236eb7b02558c081bd9222657d8a8c7bea57518198ec924ce64ccc3ab00` |

What it changes, from the fork's source and tests:

1. **Unix sockets, path and abstract, are judged by `unix_socket_rules`.** connect as `connect`, bind as `bind`, `sendto` and `sendmsg` as `sendto`. Any other operation is denied as `unix-op-unsupported`. Only an explicit allow passes. A policy with no Unix rules denies every one as `default-deny-unix`, which is what the Claude Code and pi policies get today under another rule name.
2. **The handler cleans the path before the engine sees it.** A path with a `..` component is refused as `unix-path-dotdot`, and a relative one as `unix-path-relative`. Other paths go through `path.Clean`, so `.` and `//` are removed. The engine's `*` matches `.`, `..` and an empty component, which is why the handler refuses `..` first. A rule whose glob isn't in clean form can never match.
3. **The event stays `ptrace_network`,** with `decision`, `rule`, `address` (the socket path or `@name`), `operation`, `family: unix` and `unix_operation` in its fields.
4. **Binds follow the network rules** (the bind fix). A network rule gets an `operations` list. A rule with no `operations` applies to connect only, so an allow rule no longer lets a bind through. A deny rule with no `operations` also applies to bind. A bind no rule allows is denied as `default-deny-bind`. SSSF's policies have no rule naming `bind`, so under this build every TCP and UDP bind is refused. Before, any allow rule matching the port let a bind through, `0.0.0.0` included.

## What should change

1. **The pin names the new build.** `PINNED_SHA256` becomes the sha256 above, and its comment names `f04de696` on `export/ae304995`. Nothing else in `check_machine` changes.
2. **The `agy` socket rule is in clean form.** `agy_hook_socket()` returns an absolute glob with no `.`, `..` or empty component. A home folder with a trailing `/`, `//` or `/./` is normalised. One with a `..` component is refused with `AgentshRefused`, as a relative one is now, because normalising `..` can name a different folder than the kernel reaches through a link. Its docstring and `unix_socket_rules()`'s say what this build does, in place of "unproven until run 3b's smoke test".
3. **No bind rule.** Every roster keeps binds refused. The engineer chose to let the smoke run in sssf-sandbox show whether any harness or check needs one before adding it. `config.md` says that under `local_guard: agentsh` an agent can't bind a TCP or UDP socket, so a test that starts a server on a port fails inside an agent's shell, and that the checks SSSF runs itself (`quality.py`) aren't wrapped.
4. **A Unix socket denial shows its socket in the trace.** `_take` in `agentsh_guard.py` builds `other_denials` from `path`, then `domain`, then the command. A Unix socket event has none of those, so its row shows no path. Use `fields.address` when the event's `fields.family` is `unix`. Nothing about what is counted changes: Unix socket denials, like other network denials, are traced, never counted toward the three-refusal stop.
5. **`config.md`, in "Running local agents under agentsh"**, names this build and why: earlier builds never read `unix_socket_rules`, so the `agy` hook couldn't reach SSSF, and let a bind through on any allowed port.
6. **`docs/guide/install.md`**'s two rows naming the build name the new one.

## The bar

- **The Claude Code and pi policies are byte for byte the same as on `main`, apart from the pin line in the header.** A test renders both for a fixed repo and compares them with the text on `main` with only the sha256 swapped.
- **The `agy` policy's Unix rules:** the first refuses `/run/agentsh` and everything under it for every operation; the second allows `connect` only, on `<home>/.sssf/agy-calls/*/hook.sock`; the last denies `connect` and `sendto` on `/` and `/**`. A test checks the rendered `connect` glob is absolute and clean, and that no `${` is left in it.
- **`agy_hook_socket()`** gives the same clean glob for `/home/u`, `/home/u/`, `/home//u` and `/home/./u`, and refuses `home/u` and `/home/x/../u`.
- **The trace:** a `ptrace_network` deny event with `fields.family: unix` and `fields.address: /run/user/1000/bus` gives an `other_denials` row whose path is `/run/user/1000/bus`. It isn't counted. A TCP deny event gives the same row as on `main`.
- **`check_machine`** refuses build 05b3777f's sha256 and accepts the new one. Tests monkeypatch `PINNED_SHA256`, as they do now. Don't test its value.
- The hub suite passes.

## For the engineer, after a merge

- **Install the build and the policies together, straight after the merge.** From the merge until then, `check_machine` refuses every agentsh-guarded run in the hub and sssf-sandbox, because the installed binary is 05b3777f.
- Then the smoke run in sssf-sandbox: a ticket chain under `local_guard: agentsh` with the Claude roster, watching the trace for `default-deny-bind` and `default-deny-unix` denials.
- `docs/open.md`'s bind row (installed, and what the smoke run showed) and the agy transport row move on.
