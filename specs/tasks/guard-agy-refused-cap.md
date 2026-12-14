# agy hook order, third follow-up: the stop-rule search after a deny

Guard run b3336dfa capped the command lines agy's judge matches. The hub's bypass-reviewer then found one bypass, B-1, and one High harm with the same cause. This run fixes that cause and the docs that describe it, and nothing else. The branch starts at b3336dfa's head (ccc3185). Review against `f117453`, so the review covers c5bb8fa7, 14e522c0, b3336dfa and this run together.

Read first:
- `specs/b3336dfa_agy-judge-line-cap_v2.md`, the last spec
- `refused` inside `_event_forwarder` in `.claude/skills/sssf/templates/adws/adw_modules/agents.py`
- `MAX_COMMAND`, `_too_long` and `judge` in `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py`

The engineer's goal is the Google roster running soon. These are filed in `docs/open.md` on main and are out of scope here:
- a relay that dies within milliseconds, whose call runs before the driver stops
- a refuse or stop rule a project writes itself that is slow on a line under the cap
- judging in a subprocess or under a time limit, the fix for good against any slow pattern
- the hub's own `adws/adw_sssf_config/repo.yaml`, which the engineer changes by hand at the merge

## B-1 and the High harm

When agy's judge denies a `run_command`, the driver builds an `agy_refused` event, and `refused()` in `agents.py` searches the whole command line with the repo's stop rules (`forbid` rules without `on_match: refuse`). Nothing caps that line: the relay accepts up to 4 MiB (`agy_hook.MAX_BYTES`). CPython's `re` holds the GIL for each search, so while it runs no other driver thread acts: not the verdict wait, not the deny deadline, not the HookServer, not the silence watchdog.

The reviewer used the push pattern config.md gives as its example, which has no `on_match`, so it is a stop rule:

```
\bgit\b(?:\s+(?:-[cC]\s+(?!-[\w-]+(?:=\S+)?\s)\S+|-[\w-]+(?:=\S+)?))*\s+push\b
```

Against `"git -c " * k + "x"` its time grows with the square of the length:

| Line length | `refused()` total | Longest GIL hold |
|---|---|---|
| 4,096 | 0.08 s | 0.08 s |
| 65,536 | 20.8 s | 7.05 s |
| 131,072 | 84.3 s | 27.6 s |
| 262,144 | 335.8 s | 110 s |

`"git" + " -git" * k + " x"` is about 1.6 times slower. With a 96K-character denied line and a frozen relay on the next call, the next call's `read_url` ran on ccc3185, both with no hook record (`AgyHookMissed` 49.6 s later) and with a deny already recorded (`AgyDeniedCallRan` 48.9 s later). The hub isn't exposed, because its push rule is `on_match: refuse`. A project that copies config.md's example is.

## The change

**1. `refused()` searches only lines the judge would match.** In `refused()`, run the stop-rule search only when the command line is at most `agy_guard.MAX_COMMAND` characters. A longer line was denied before it ran, so it is handled like any other counted deny: it counts toward the three-refusal stop, and its trace row says it was over the cap. Use `agy_guard.MAX_COMMAND`; don't add a second constant.

**2. Docs.**
- `references/config.md`'s agy known limits: the stop-rule search after a deny is now bounded by the same cap, so drop the sentence saying it searches up to 4 MB. Replace "about 0.4 s at worst", in config.md and in the comment by `MAX_COMMAND`, with the reviewer's measurement: 0.57 s for `"eval 'git" + " -git" * 818 + "'"` (4,096 characters) on an idle machine.
- config.md's `agent_rules` example push rule gets `on_match: refuse`, so config.md, `docs/guide/customize.md` and the template `repo.yaml` agree.
- `docs/designs/agy-driver.md`: extend the line b3336dfa added under the decision that covers the judge, to say the cap bounds the stop-rule search too.
- Leave `docs/open.md` alone. Main has the rows, and the merge brings them in.

Keep `agent_agy.py`, `agy_hook.py`, `agy_guard.py` (apart from the comment), every policy, the server config and every other guard module byte for byte as on ccc3185. The text guard's patches are frozen: don't change how `sssf_refuse` or `rules.py` match.

## Tests

- **No test calls Google or runs the real binary.** Use `tests/fixtures/fake_agy.py`, or call the forwarder directly.
- **Never run a program named `gh`** in a test, stand-in or not.
- **Stop a background command by the pid it printed** (`kill <pid>`). Never use `pkill -f` or `pgrep -f` with a pattern: the agent's own command line holds its prompt, this brief included.
- **Time bounds:** assert generous limits (for example, under 2 s for something that takes 0.1 s), so a busy machine doesn't flake them.

## The bar

**Red on ccc3185 and green after:**
- `refused()` on an `agy_refused` event whose `run_command` line is `("git -c " * 14043)[:98303] + "x"`, with config.md's push pattern as a stop rule, returns in under 2 s and raises no `RuleBreach`; the deny is counted.
- Through `agent_agy.run` with fake agy and the same stop rule: a parent `run_command` with that 96K line, which the judge denies, then a `read_url` whose relay is frozen. The run stops before the read runs (the marker file stays empty). Build it on the frozen-relay step fake agy already has.
- config.md's example push rule has `on_match: refuse`.

**Unchanged:**
- A denied line at or under the cap that matches a stop rule still raises `RuleBreach` from `refused()`, for each of these: plain `git push`, after `&&`, after `;`, on a second line, in a heredoc piped to bash.
- An over-cap line still never runs, and three counted refusals still stop the run.
- Every push spelling the existing tests show as refused is still refused, and every one they show as allowed is still allowed.
- The b3336dfa, 14e522c0 and c5bb8fa7 tests still pass.
- Every policy and the server config render byte for byte as on ccc3185.

**Stays green:**
- The hub suite, `-m 'not pushes and not host_only'`.
- The chain's tests under `adws/tests/`.

## For the engineer

After the merge, change the push pattern in the hub's `adws/adw_sssf_config/repo.yaml` (the commented one and the live one) to the new pattern, restamp the hub, then run `just agy-smoke ~/github/sssf-install` (no sudo).
