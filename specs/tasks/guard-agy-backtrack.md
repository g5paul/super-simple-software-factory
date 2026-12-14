# agy hook order, second follow-up: a command line that stalls the judge

Guard run 14e522c0 passed the chain. The hub's bypass-reviewer then found one High bypass, X1. This run fixes X1 and nothing else. The branch starts at 14e522c0's head (b44aec2). Review against `f117453`, so the review covers c5bb8fa7, 14e522c0 and this run together.

Read first:
- `specs/14e522c0_agy-deny-deadline.md`, the last spec
- `_command_refusal` and `judge` in `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py`, and `HookServer`, which runs `judge` on its own thread inside SSSF's process
- `.claude/skills/sssf/tests/test_rules_portable.py`, which says what a forbid pattern may contain

The engineer's goal is the Google roster running soon. These are filed in `docs/open.md` on main and are out of scope here:
- a subagent's call, which the driver never sees, so a frozen relay's read there runs unstopped
- an agent that kills its relay outright
- forged lines written to agy's stdout
- the reader thread hanging on an error other than `OSError` or `ValueError`
- judging in a subprocess or under a time limit, the fix for good against any slow pattern

## X1

The judge matches each `run_command` line against the repo's refuse rules in SSSF's own process. CPython's `re` holds the GIL for the whole match, so while it runs no other driver thread can act: not the verdict wait, not the deny deadline, not the silence watchdog. agy's 10 s hook timeout keeps running, so a read whose relay the agent froze runs.

The bypass-reviewer showed it with the `git push` refuse pattern that the hub's `repo.yaml` uses and the template `repo.yaml` gives as its example:

```
\bgit\b(\s+-[cC]\s+\S+|\s+--?[\w-]+(=\S+)?)*\s+push\b
```

Against `"git" + " --a" * n + " x"`, each extra flag doubles the match time, because `--a` splits two ways (`--?` then `[\w-]+`). On main the run stopped at 0.24 s with nothing run. On b44aec2 the frozen relay's `read_url` ran at 15 s, and the stop came at 30.6 s. The reviewer's probes are in `scratch/14e522c0-review/probe/` in the hub checkout.

There are two parts to it, and fixing the pattern alone doesn't cover both:
- **Exponential.** Each extra flag doubles the time: 0.33 s at 20 flags, about 5 minutes at 30.
- **Quadratic.** An unambiguous pattern still runs once from every place `git` starts. I measured one: `git -c git -c ... x` against the candidate below took 0.135 s at 8.7 KB and 13.4 s at 87 KB. The relay accepts up to 4 MB (`agy_hook.MAX_BYTES`).

## The change

**1. A push pattern that can't backtrack.** Replace the pattern in `adws/adw_sssf_config/repo.yaml`, the template `.claude/skills/sssf/templates/repo.yaml`, `references/config.md` and `docs/guide/customize.md` with one where each command line parses one way. It must stay portable: `test_rules_portable.py` rejects Python-only syntax such as possessive quantifiers and atomic groups. One candidate, which I timed at 0.05 s or less on 0.5 MB of the dashed, `-c -c` and `--a=b=c` families, and which agrees with the old pattern on the spellings I tried:

```
\bgit\b(?:\s+(?:-[cC]\s+[^\s-]\S*|-[\w-]+(?:=\S+)?))*\s+push\b
```

Pick a pattern and prove it with the bar. It must match every spelling the old pattern matched in the existing tests (`test_rules.py`, `test_agy_guard_review.py`, and any other test that uses it), and refuse nothing new that they show as allowed. A `-c` whose value starts with a dash is fine to read as two flags.

**2. The judge denies a command line too long to judge quickly.** Before any refuse rule runs, `judge` denies a `run_command` whose command line is longer than a cap, with a reason that says the line is longer than SSSF judges and that a file can be written with `write_file` instead. Apply the same cap wherever else the judge runs refuse rules on text from the call. Pick the cap so the worst family you can find, the quadratic `git -c git -c ...` included, judges in under 1 s at the cap, through `_command_refusal` with all its passes. 16 KiB is a likely size. The deny is an ordinary hook deny: it counts toward the three-refusal stop like any other.
- This cap is a new mechanism, and the engineer decided on 2026-12-14 to add it. It is in scope.

**3. Docs.**
- `references/config.md`'s agy known limits: the cap, and that a refuse rule a project writes itself can still be slow and stall the driver (the backtracking row in `open.md` on main).
- `docs/designs/agy-driver.md`: one line under the decision that covers the judge.
- Leave `docs/open.md` alone. Main has newer rows on this, and the merge brings them in.

Keep `agent_agy.py`, `agy_hook.py`, every policy, the server config and every other guard module byte for byte as on b44aec2. The text guard's patches are frozen: don't change how `sssf_refuse` or `rules.py` match, only the pattern text in config and docs.

## Tests

- **No test calls Google or runs the real binary.** Use `tests/fixtures/fake_agy.py`, or call `judge` directly.
- **Never run a program named `gh`** in a test, stand-in or not.
- **Stop a background command by the pid it printed** (`kill <pid>`). Never use `pkill -f` or `pgrep -f` with a pattern: the agent's own command line holds its prompt, this brief included.
- **Time bounds:** assert generous limits (for example, under 1 s for something that takes 0.05 s), so a busy machine doesn't flake them.

## The bar

**Red on b44aec2 and green after:**
- `judge` on a `run_command` of `"git" + " --a" * 24 + " x"`, with the hub's refuse rules, returns in under 1 s.
- `judge` on a `run_command` just under the cap, built from each family (`--a`, `-c -c`, `--a=b=c`, `git -c git -c ...`), returns in under 1 s.
- `judge` on a `run_command` over the cap denies it, with the reason above, without running a refuse rule.
- Through `agent_agy.run` with fake agy: a parent `run_command` with the 24-flag line, then a `read_url` whose relay is frozen for `HOOK_TIMEOUT`. The run ends in an `AgyRefused` before the read runs (the marker file stays empty). Build it on the frozen-relay step fake agy already has.

**Unchanged:**
- Every push spelling the existing tests show as refused is still refused, and every one they show as allowed is still allowed.
- `test_rules_portable.py` passes with the new pattern in the template.
- The 14e522c0 tests still pass: B1 at the real constants, B2 completed and failed, the queued call, the unchanged-behaviour list.
- Every policy and the server config render byte for byte as on b44aec2.

**Stays green:**
- The hub suite, `-m 'not pushes and not host_only'`.
- The chain's tests under `adws/tests/`.

## For the engineer

After the merge, restamp the hub, then run `just agy-smoke ~/github/sssf-install` (no sudo). Projects that copied the old push pattern into their own `repo.yaml` keep it until each one updates SSSF and replaces it.
