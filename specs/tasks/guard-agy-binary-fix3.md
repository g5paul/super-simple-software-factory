# agy run 3b2, third follow-up: a work repo the smoke script can't delete

Guard run d569cef8 fixed the smoke-repo swap and the settings temp-file race, and passed the chain. The hub's bypass-reviewer then found one more harm in `agy_smoke.py` and two claims the docs make that the code doesn't keep. This run fixes them. The branch starts at d569cef8's head (cbcc55f), plus one prep commit that adds `test_agy_install.py`, `test_agy_login.py`, `test_agy_smoke.py` and `test_engineer_recipes.py` to the hub's protected lists and the guard builder's writes. Review against `899672a`, so the review covers 3b2 and all three follow-ups.

Read first:
- `specs/d569cef8_*.md`, the last spec
- the chain's review in `adws/adw_data/sessions/d569cef8/context_handoff/bypass_review_1.md`

## The change

1. **The smoke script deletes its work repo whatever modes an agent left, and never sends the engineer into a repo it couldn't delete.**

   **The attack.** In call A, inside the real work folder, an agent runs:

   ```
   mkdir -p .git/info/x && cp -r .git/objects .git/refs .git/info/x/
   printf '[core]\n\tfsmonitor = /path/prog\n' > .git/info/x/config
   printf 'info/x\n' > .git/commondir
   chmod 500 .git
   ```

   The policy allows every step: the `.git/config` deny names that one path, and git follows `commondir` to the planted config. `_remove_work`'s `rmtree` then fails with `PermissionError`, and the script prints "the work repo is still at …: Permission denied; move or delete it yourself". A git-aware shell prompt on `cd`, or the engineer's own `git status` there, runs the planted fsmonitor as the engineer, outside agentsh. `chmod 500` on any folder holding a file does the same to the delete. So does `mv "$PWD" /tmp/x && mkdir "$PWD"`, which makes the identity check print "not the folder this run made; move or delete it yourself".

   **The fix:**
   - Before deleting, walk the tree from a descriptor for the folder the script made, never following links, and give each folder `u+rwx` (`os.chmod(..., follow_symlinks=False)`, or `fchmod` on an `O_DIRECTORY|O_NOFOLLOW` descriptor). Or chmod and retry from `rmtree`'s `onexc` handler. Then delete. A folder that isn't the one the script made is still left alone, as today.
   - If anything is still left, rename its `.git`, or anything named `.git` at its top, to a name git doesn't look for (for example `git-left-by-agent`), so no git command run there finds a repo. Do that only inside the folder the script made.
   - Any message about a leftover folder says not to run git in it, and gives the exact command that deletes it (`chmod -R u+rwX <path> && rm -rf <path>`, with the path quoted). The "not the folder this run made" message says the same.
2. **The docs say what agents can write in `.gemini/config/`.** The `sssf-env-examples` rule (`**/.env.example`, `**/.env.sample`, every operation) comes before `sssf-agent-config` in the policy, so an agent can write those two names in `~/.sssf/agy/.gemini/config/`. That doesn't weaken the staging, whose temp names are random and opened with `O_EXCL`. But the docstring and `config.md` say agents can't write the folder at all. Correct both, and say why the staging still holds. The policy isn't changed in this run.
3. **`docs/open.md`'s row on the agy scripts** says the three scripts' tests are protected. As of the prep commit they are, along with `test_engineer_recipes.py`. Make the row say exactly that, and say that the justfile template stays unprotected so ordinary hub runs can add recipes.

Keep every policy, the server config, every guard module, and every script but `agy_smoke.py` byte for byte as on cbcc55f.

## Tests

- **No test calls Google or runs the real binary.** Use `tests/fixtures/fake_agy.py`. A test plays the agent's plant by making it between calls.
- **Never run a program named `gh`** in a test, stand-in or not.
- **Stop a background command by the pid it printed** (`kill <pid>`). Never use `pkill -f` or `pgrep -f` with a pattern: the agent's own command line holds its prompt, this brief included.
- **A test that leaves `0500` folders** restores their modes before `tmp_path` cleanup.

## The bar

**Red on cbcc55f and green after:**
- After call A leaves the `commondir` plant above with `.git` at mode 0500, the run ends with the work folder gone.
- After call A leaves `src/lock` at mode 0500 holding a file, the run ends with the work folder gone.
- When the delete is made to fail anyway (a test stub), no folder named `.git` is left at the top of what remains, and the message says not to run git there and gives the delete command.
- After `mv "$PWD" <elsewhere> && mkdir "$PWD"`, the script deletes nothing it didn't make, and its message says not to run git there.

**Unchanged:**
- Every policy and the server config render byte for byte as on cbcc55f.
- `rules.breach`, `sssf_refuse.refusal()`, `agy_guard.judge` and the pi extension give the same verdicts.
- `agentsh_install.py` prints the same diffs and sudo lines for the same inputs.

**Stays green:**
- The hub suite, `-m 'not pushes and not host_only'`.
- The chain's tests under `adws/tests/`.
