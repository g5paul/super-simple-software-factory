# `openshell_image.py --tag` prints only the image tag

Run it with `just simple-sdlc specs/tasks/openshell-image-tag.md --worktree --sandbox openshell`, on the hub's own config. The baseline is `main` at the commit that adds this brief. It's the `docs/open.md` row of 2026-12-02 on `--print`. The code is `scripts/openshell_image.py`, which is not guard code. The change stays out of `templates/adws/adw_modules/sandbox_openshell.py` and every other guard file that `CLAUDE.md` lists. If the fix seems to need one of them, stop and say why.

## What's wrong

`openshell_image.py --print` writes the image tag on its first line and then the whole Containerfile. A project session updating to skill d24b383 captured that output, passed it to `podman image exists`, and got "invalid reference format". Taking the first line works. `cookbooks/install.md` step 7 and `cookbooks/run_adw.md` step 4 both say the tag is the first line. The script's own docstring and `--help` say only that `--print` "shows the tag and the Containerfile". The visualizer, in `apps/visualizer/server/factory.ts`, cuts the first line off `--print` output itself.

So every caller that wants the tag needs to know a convention the script doesn't state, and has to parse output meant for reading.

## The change

1. **A `--tag` flag.** `openshell_image.py --tag` writes the tag and a newline to stdout, nothing else, and exits 0. It runs no Podman. Like `--print`, it works while `SSSF_ADW_ID` is set, and it fails the way `--print` does: same exit code, the message on stderr, nothing on stdout. That covers a bad `sandbox_python` and a pinned Python below 3.11. `--tag` together with `--print` is a usage error. `--print` itself doesn't change.
2. **The docstring and `--help`** say what each flag writes, and that `--tag` is the form for scripts.
3. **The callers that want the tag use `--tag`:**
   - `cookbooks/install.md` step 7 and `cookbooks/run_adw.md` step 4. They check `podman image exists "$(sh adws/sssf_run.sh .claude/skills/sssf/scripts/openshell_image.py --tag)"` or an equivalent, and drop the "first line" wording. Keep each step's other sentences as they are.
   - `apps/visualizer/server/factory.ts`. Pass `--tag` and keep the `trim()`. How it launches `uv` is out of scope.
4. **`references/config.md`.** The sentence saying `openshell_image.py` refuses under `SSSF_ADW_ID` "unless `--print` is given" also names `--tag`. Merge it into that sentence; don't add a second one.

## The bar

- **Red on `main`, green after:** for a repo with `sandbox: openshell`, the stdout of `openshell_image.py --repo <repo> --tag` is exactly `image_tag(...)` plus `"\n"`, and equals the first line of `--print`'s stdout.
- **Red on `main`, green after:** `--tag` with `SSSF_ADW_ID` set exits 0 and prints the tag. With a stub `podman` first on `PATH` that records its calls, as in `tests/test_openshell_setup_refuses.py`, `--tag` makes no call.
- **Red on `main`, green after:** each failure case that `tests/test_host_python.py` and `tests/test_script_python.py` run with `--print` gives the same exit code and stderr message with `--tag`, and empty stdout.
- **Red on `main`, green after:** `--tag --print` exits 2 with argparse's usage message.
- **Stays green:** `--print`'s stdout is byte for byte what `main` prints for the same repo.
- **Red on `main`, green after:** a visualizer test in `factory.test.ts`, with its stub runner, checks that the image check passes `--tag`.
- **Every existing test passes.** That includes `tests/test_script_python.py`, which pins the template justfile's `openshell_image.py --repo . --print >/dev/null` line.

## Running the tests

From `.claude/skills/sssf`, run `tests/test_openshell_image.py`, `tests/test_host_python.py`, `tests/test_script_python.py` and `tests/test_openshell_setup_refuses.py` with `-m 'not pushes and not host_only'`, and `bun test apps/visualizer/server/factory.test.ts`. Leave the whole suite to verify.

## Out of scope

- The template justfile's `openshell-setup` recipe. Its `--print >/dev/null` line checks the Python and discards the output, so the extra lines do no harm, and changing it changes every project's stamped justfile.
- `sandbox_openshell.py`, `image_tag()` and how the tag is hashed.
- The hub's `docs/sssf.md`, `README.md` and `docs/guide/*`, which the engineer changes. None of them launches `--print` today.
