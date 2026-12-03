# Plan: `openshell_image.py --tag` prints only the image tag

Source brief: `specs/tasks/openshell-image-tag.md`. It closes the `docs/open.md` row of 2026-12-02 on `--print`.

## Problem

`openshell_image.py --print` writes the tag on line 1 and then the whole Containerfile. Callers that want only the tag (two cookbooks, the visualizer) must know the unstated "first line" convention. A project session passed the whole output to `podman image exists` and got "invalid reference format".

## Constraints

- No guard file changes. In particular do not touch `.claude/skills/sssf/templates/adws/adw_modules/sandbox_openshell.py`, `.claude/skills/sssf/tests/test_sandbox_openshell.py`, or any `conftest.py` / `pytest.ini`. If the work seems to need one, stop and say why in the report.
- Do not touch `.claude/skills/sssf/templates/justfile` or the root `justfile` (out of scope, and the root one is protected). Their `openshell_image.py --repo . --print >/dev/null` line stays, and `tests/test_script_python.py::test_the_setup_recipe_checks_before_it_writes` pins it.
- `--print`'s stdout must stay byte for byte what it is now (`print(tag)` then `print(text)`).
- `image_tag()` and how the tag is hashed do not change.
- Do not edit `docs/sssf.md`, `README.md`, `docs/guide/*` or anything in `app_docs/`.

## Files to change

### 1. `.claude/skills/sssf/scripts/openshell_image.py`

Current `main()` has `--repo` and `--print` (dest `show`). Change it so:

- `--print` and `--tag` sit in one `parser.add_mutually_exclusive_group()`. That gives the usage error for `--tag --print` for free: argparse exits 2 and writes its usage message to stderr.
  - `--print`: `action="store_true", dest="show"`, with `help=` along the lines of "write the tag on the first line, then the Containerfile, for reading; runs no Podman".
  - `--tag`: `action="store_true", dest="tag_only"` (any dest that isn't `tag`, since `tag` is a local variable), with `help=` along the lines of "write only the image tag and a newline, for scripts; runs no Podman".
  - Give `--repo` a short `help=` too ("the repo to read, default `.`").
- The `SSSF_ADW_ID` refusal applies only when neither flag is given: `if os.environ.get("SSSF_ADW_ID") and not (args.show or args.tag_only)`. Keep the message one line, on stderr, still containing "engineer's to run" and "outside an SSSF run"; change its tail to "`--print` and `--tag` still work." Exit code stays 1.
- The `try` block that calls `folder_for` and `image_python` is unchanged and runs for both flags, so a bad `sandbox_python`, a bad host Python answer and a layout with no shared folder all fail under `--tag` exactly as under `--print`: exit 2, one `openshell_image: ...` line on stderr, nothing on stdout. The `script_python.check(Path(__file__))` call at import time is also unchanged, so a pinned Python below 3.11 refuses before argparse runs, whichever flag is given.
- After the tag is computed: if `args.tag_only`, `print(tag)` and `return 0` (no Containerfile text needed on that path, though computing it is harmless; prefer computing only the tag). The `args.show` branch stays exactly `print(tag); print(text); return 0`.
- No Podman call on either flag's path.

Module docstring: rewrite the usage paragraph so it says what each flag writes. Keep the first paragraph as is (it is `--help`'s description via `__doc__.split("\n\n")[0]`). Wording to land:

```
    sh adws/sssf_run.sh <skill>/scripts/openshell_image.py [--repo .] [--tag | --print]

--tag writes the image tag and a newline to stdout and nothing else. It is the form for
scripts: `podman image exists "$(... openshell_image.py --tag)"`.
--print writes the tag on the first line and then the Containerfile, for reading.
Neither runs Podman, and both work while SSSF_ADW_ID is set. Without either flag the
script builds the image, and refuses while SSSF_ADW_ID is set, as `just openshell-setup` does.
```

### 2. `.claude/skills/sssf/cookbooks/install.md` (step 7)

Replace only the sentence(s) about the first line. Current:

> check the image: the first line of `sh adws/sssf_run.sh .claude/skills/sssf/scripts/openshell_image.py --print` is the tag this skill needs; the rest is the Containerfile. `podman image exists <tag>` says whether it's built.

New: "check the image: `podman image exists "$(sh adws/sssf_run.sh .claude/skills/sssf/scripts/openshell_image.py --tag)"` says whether the image this skill needs is built; `--tag` prints only the tag." Keep the step's other sentences ("The tag hashes the Containerfile, so an update can change it. If the image isn't built, tell the engineer...") word for word.

### 3. `.claude/skills/sssf/cookbooks/run_adw.md` (step 4)

Same replacement, for "the tag the repo needs". Keep every other sentence in the step word for word (from "If it isn't, tell the engineer to run `just openshell-setup`..." to the end).

### 4. `.claude/skills/sssf/apps/visualizer/server/factory.ts` (`runScripts`, about line 154)

- Pass `"--tag"` in place of `"--print"` in the `attempt([...])` call. Leave the `"uv", "run", ...` launch as it is.
- `const name = tag.stdout.trim();` keeps the `trim()` and drops `.split("\n")[0]`.
- Nothing else in the loop changes.

### 5. `.claude/skills/sssf/references/config.md`

- Find the sentence ending "`openshell_image.py` does the same unless `--print` is given." (grep for ``unless `--print` is given``). Change that clause to "unless `--print` or `--tag` is given". One sentence, no new one.
- Leave the earlier sentence about `just openshell-setup` checking the scripts' Python with `openshell_image.py --print` alone; the recipe still does that.

### 6. `docs/designs/openshell-sandbox.md`

In "Who runs setup" (about line 107), "`scripts/openshell_image.py` (without `--print`)" becomes "(without `--print` or `--tag`)". Nothing else.

### 7. `docs/open.md`

Delete the row starting `` | `scripts/openshell_image.py --print` writes the image tag and then the whole Containerfile `` (dated 2026-12-02). The file's own rule is that a closed item's row is deleted. Touch no other row.

### 8. Tests

All Python tests run the script as the existing ones do: `[sys.executable, "-I", str(SCRIPT), ...]`, or `runpy` in `test_script_python.py`.

**`.claude/skills/sssf/tests/test_openshell_image.py`**

- Let `run_script(tmp_path, data_dir=None, *flags)` (or a `flags=("--print",)` keyword) choose the flags, defaulting to `--print`, and tolerate being called twice on the same `tmp_path` (`mkdir(..., exist_ok=True)`), or split it into a repo-making helper and a runner.
- `test_tag_prints_only_the_tag`: for one repo, run `--tag` and `--print`. Assert `--tag` exits 0, its stdout `== osh.image_tag(osh.folder_for(repo)) + "\n"` (compute it with `HOME` swapped as `test_the_script_and_provider_agree_on_the_tag` does, and pass the Python if that test's call needs it to agree), and `== print_stdout.splitlines()[0] + "\n"`. Assert its stderr is empty.
- `test_tag_refuses_a_layout_with_no_shared_folder`: with `data_dir` outside, `--tag` exits 2, stderr holds "share no folder below the home folder", stdout is `""`.
- `test_tag_with_print_is_a_usage_error`: `--tag --print` exits 2, stdout `""`, stderr starts with `usage:` and names both flags ("not allowed with").
- `test_print_output_is_unchanged`: `--print` stdout `== tag + "\n" + osh.containerfile(folder, python) + "\n"`, using the same `folder` and `python` the script derives (`osh.folder_for(repo)`, `osh.image_python(repo)` under the same `HOME`). This pins `--print` byte for byte and is green on `main`.
- `test_help_says_what_each_flag_writes`: `--help` exits 0 and its stdout names `--tag` and `--print`, and says `--tag` is for scripts.
- Update the module docstring's "`--print` runs no Podman" to cover `--tag`.

**`.claude/skills/sssf/tests/test_openshell_setup_refuses.py`**

- `test_script_tag_works_inside_a_run`: `run_script(tmp_path, ["podman"], "abc12345", "--tag")` exits 0, stdout fully matches `localhost/sssf-openshell:[0-9a-f]{12}\n` (`re.fullmatch`), and `calls(tmp_path) == []`.
- Also assert `calls(tmp_path) == []` for `--tag` with no `SSSF_ADW_ID` (`adw_id=None`), in the same test with a second tmp folder or in a second test.
- Leave the `host_only` recipe tests as they are.

**`.claude/skills/sssf/tests/test_host_python.py`**

- `test_the_script_exits_2_in_one_line` is parametrized on `show` in `[True, False]`. Change it to a flag parameter: `@pytest.mark.parametrize("flag", ["--print", "--tag", None])`, building `args` with `[flag] if flag else []`. The assertions stay: exit 2, `stdout == ""`, one stderr line starting `openshell_image:`, `bad_one_line`, no traceback, no podman call.
- Do not change `host()`; `test_script_python.py` imports it.

**`.claude/skills/sssf/tests/test_script_python.py`**

- Do not touch `test_the_setup_recipe_checks_before_it_writes` or the `NAMES` list.
- Give `argv_for` and `refused` an optional flag parameter defaulting to `"--print"` (used only for `openshell_image.py`), so the existing tests are unchanged.
- Add tests that run each `openshell_image.py` failure case with `--tag` and compare with `--print`. The cases the file runs today for that script: a `.python-version` of `3.10`; a `.python-versions` of `3.10\n3.13\n`; no pin file; a linked worktree with its own `.python-version`; a pin file with escape codes and long text. One parametrized test over case builders is enough: for each, run under `--print` and under `--tag` (each through `runpy` under the pretend 3.10, as `refused` does), and assert the `SystemExit` code is equal, stderr is equal, and stdout is `""` for both. A small helper that returns `(code, out, err)` beside `refused` keeps it short.

**`.claude/skills/sssf/apps/visualizer/server/factory.test.ts`**

- Extend `fixture()` with an option (say `openshell?: boolean`) that writes `adws/adw_sssf_config/repo.yaml` holding `sandbox: openshell\n` in the `alpha` repo (`readSandbox` in `factory_projects.ts` reads that path), and expose alpha's root on the `Fixture` if the test needs it for the call key.
- Extend the stub `runner`: a command naming `openshell_image.py` returns `{ code: 0, stdout: "localhost/sssf-openshell:0123456789ab\n", stderr: "" }` only when the command includes `--tag`, and `{ code: 2, stdout: "", stderr: "no --tag" }` otherwise; `podman image exists localhost/sssf-openshell:0123456789ab` returns code 0. Everything else keeps today's answers, so the existing tests are unaffected (their repos have no `repo.yaml`, so no image check runs).
- New test "the image check asks openshell_image.py for --tag": after one `get(f)`, `f.calls` has `uv run .claude/skills/sssf/scripts/openshell_image.py --repo <alpha> --tag` once, has no key containing `--print`, has `podman image exists localhost/sssf-openshell:0123456789ab` once, and alpha's project row notes contain "image built". Red on `main`, which passes `--print`.

## Docs this change makes out of date

Covered above: the script's docstring and `--help`, `cookbooks/install.md` step 7, `cookbooks/run_adw.md` step 4, `references/config.md`, `docs/designs/openshell-sandbox.md`, the `docs/open.md` row, and the docstring of `tests/test_openshell_image.py`. The repo keeps no CHANGELOG.

For the documenter: any `app_docs/` write-up that says the image tag is "the first line of `--print`" describes the old way to read the tag. `--print` still behaves that way, so those write-ups are still true; the new write-up should say `--tag` is now the form for scripts.

## Verification

Run from `.claude/skills/sssf`:

```
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_openshell_image.py tests/test_host_python.py tests/test_script_python.py tests/test_openshell_setup_refuses.py -m 'not pushes and not host_only'
```

Run from `.claude/skills/sssf/apps/visualizer`:

```
bun test server/factory.test.ts
```

Leave the whole suite to the verify step. Expected:

- New `--tag` tests pass; each was red on `main` (argparse rejects `--tag` there, exit 2 with "unrecognized arguments"; the visualizer test fails because `main` passes `--print`).
- `test_print_output_is_unchanged` and every existing test pass, including `test_the_setup_recipe_checks_before_it_writes`.
- By hand, from the repo root: `uv run --no-config --no-project .claude/skills/sssf/scripts/openshell_image.py --repo . --tag` prints one line, `localhost/sssf-openshell:<12 hex>`, equal to the first line of the same command with `--print`; `--tag --print` exits 2.
- `git diff --stat` shows no guard file, no justfile and nothing under `app_docs/`.

## For the engineer

- `.claude/skills/sssf/templates/justfile` and the root `justfile` carry the comment "scripts/openshell_image.py refuses the same way, except with --print" (line 215). It could name `--tag` too. The brief puts the template justfile out of scope and the root `justfile` is protected, so the builder leaves both.
- `docs/sssf.md`, `README.md` and `docs/guide/*` are the engineer's, per the brief. None launches `--print` today.
