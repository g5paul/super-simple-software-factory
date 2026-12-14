# agy hook order, fourth follow-up: the permission answer behind the judge's lock

Guard run 76284b5c capped the stop-rule search after a deny. The hub's bypass-reviewer, reviewing c5bb8fa7, 14e522c0, b3336dfa and 76284b5c together, then found one bypass, B1. This run fixes B1 and the docs that describe the same path, and nothing else. The branch starts at 76284b5c's head (78e38b3). Review against `f117453`, so the review covers all five runs together.

Read first:
- `specs/76284b5c_agy-refused-search-cap.md`, the last spec
- `judge`, `_MATCHING`, `permission_option` and `HookServer.permission` in `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py`
- `_client_request`, `_bind`, `_start_deadline` and `_deny_expired` in `.claude/skills/sssf/templates/adws/adw_modules/agent_agy.py`

The engineer's goal is the Google roster running soon. These are filed in `docs/open.md` on main and are out of scope here:
- a relay killed early: every read-type call agy starts during the 6 s verdict wait runs (H1)
- a stop-rule match on a line over 4,096 characters is denied and counted, not stopped (H2)
- a flood of uncounted secret-file denies at the cap
- push spellings the pattern misses, such as `git --work-tree . push` and `git -c 'a b' push`

## B1

b3336dfa made `judge` run every match inside `with _MATCHING:`, so the judge matches one command line at a time. The lock isn't fair. The driver's main thread also calls `judge`, when it answers agy's `session/request_permission`: `_client_request` → `HookServer.permission` → `permission_option`. `permission_option` calls `judge` twice for a held kind, because the default argument of `next(...)` is built before `next` runs.

So an agent that keeps the hook socket busy holds up the main thread. Any process in the wrap can connect to `hook.sock`, and up to 16 connections can each send a 4,096-character worst-case line that takes 0.57 s to judge. While the main thread waits for the lock it reads nothing from agy, so a call agy reports `in_progress` isn't seen. `_bind`'s verdict wait starts only when the main thread reads that report, and agy runs a call whose hook gave no answer at its 10 s hook timeout. The deny deadline isn't affected: it's a `threading.Timer`.

The reviewer's probes, under `scratch/76284b5c-review/probes/` in the hub's main checkout:
- `p4_flood.py`: a HookServer with the documented push rule as a refuse rule; another process holds 16 connections each sending `"eval 'git" + " -git" * 817 + " '"`; the main thread times `server.permission()` for `echo hi`. Base: 0.00 s on all 6 tries. Head: 17.28 s, then 14.05 s.
- `p5_parallel.py` with `p5_fake.py`, end to end through `agent_agy.run`: a stand-in agy starts the flood, sends a permission request for `echo hi` without waiting for the answer, then reports a parallel `read_url` `in_progress` whose relay never ran. Base: the run stopped with `AgyHookMissed` at 9.6 to 10.6 s, before the read. Head: the read ran in 3 of 3 runs, and `permission()` took 16.8 to 17.3 s.

## The change

The main thread must never wait on the judge for long. Pick the smaller of these, or an equally small change that meets the bar, and say in the spec why:

- **A bounded wait.** The permission path takes `_MATCHING` with a short timeout, for the whole permission answer rather than once per judged name, and answers Reject when it can't get the lock in time. Failing closed is right: agy then reports the call failed.
- **Reuse the hook's verdict.** If agy always runs the PreToolUse hook before it sends the permission request for that call, the permission answer can come from the hook's record for the same call, with no regex on the main thread, and Reject when there's no record. Show from the research notes or a test with fake agy that the order holds before relying on it.

Either way, `permission_option` judges each held name at most once. Don't add a thread, a queue or module-level state, and don't change `VERDICT_WAIT`, `HOOK_TIMEOUT` or `MAX_COMMAND`.

**Docs.**
- `references/config.md`'s agy known limits and the comment by `_MATCHING` in `agy_guard.py` say that a flood gives "the driver the GIL after each match". That holds for the driver's timers and `_bind`, not for the permission answer. Say what the permission path now does under a flood.
- `docs/designs/agy-driver.md`: extend the line under the decision that covers the judge.
- Leave `docs/open.md` alone. Main has the rows, and the merge brings them in.

Keep `agy_hook.py`, `agents.py`, every policy, the server config and every other guard module byte for byte as on 78e38b3. The text guard's patches are frozen: don't change how `sssf_refuse` or `rules.py` match.

## Tests

- **No test calls Google or runs the real binary.** Use `tests/fixtures/fake_agy.py`, or call the server and driver directly. The reviewer's probes are models for the tests, not files to copy in.
- **Never run a program named `gh`** in a test, stand-in or not.
- **Stop a background command by the pid it printed** (`kill <pid>`). Never use `pkill -f` or `pgrep -f` with a pattern: the agent's own command line holds its prompt, this brief included.
- **Time bounds:** assert generous limits, so a busy machine doesn't flake them. A flood test can use a slower-than-real stand-in pattern to keep the test short.

## The bar

**Red on 78e38b3 and green after:**
- With 16 connections to a HookServer keeping the judge busy with worst-case at-cap lines, `server.permission()` for `echo hi` returns in under 2 s.
- Through `agent_agy.run` with fake agy and the same flood: a permission request for `echo hi` left open, then a parallel `read_url` reported `in_progress` whose relay is frozen. The run stops before the read runs (the marker file stays empty), with `AgyHookMissed` or a refused permission.
- `permission_option` calls `judge` at most once per held name.

**Unchanged:**
- With no flood, a permission request gets the same answer as on 78e38b3 for every case the existing tests cover: allowed and denied commands, writes, reads, unknown kinds, missing options.
- A frozen relay with no flood still stops the run before agy's 10 s hook timeout.
- The c5bb8fa7, 14e522c0, b3336dfa and 76284b5c tests still pass.
- Every policy and the server config render byte for byte as on 78e38b3.

**Stays green:**
- The hub suite, `-m 'not pushes and not host_only'`.
- The chain's tests under `adws/tests/`.

## For the engineer

After the merge, change the push pattern in the hub's `adws/adw_sssf_config/repo.yaml` (the commented one and the live one) to the new pattern, restamp the hub, then run `just agy-smoke ~/github/sssf-install` (no sudo).
